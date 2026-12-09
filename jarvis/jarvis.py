"""
Jarvis — "Hey Jarvis" deb chaqiriladigan bepul ovozli yordamchi (Windows).

Ishlash tartibi:
  1. Mikrofonni fonda doim tinglaydi (openWakeWord, internet kerak emas).
  2. "Hey Jarvis" eshitilsa — "ding" chalinadi va keyingi gapingiz yozib olinadi.
  3. Gap matnga aylantiriladi (faster-whisper, kompyuterning o'zida, bepul).
  4. Matn tanlangan rejimga yuboriladi:
       app  — Claude Desktop oynasiga yozib, Enter bosadi.
       code — Claude Code'ga (`claude -p`) yuboradi va javobni ovoz chiqarib o'qiydi.

Ishga tushirish:  python jarvis.py            (sozlamalar quyida)
                  python jarvis.py --mode code --lang uz
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import deque
from pathlib import Path

import numpy as np
import sounddevice as sd

# ─────────────────────────── SOZLAMALAR ───────────────────────────
MODE = "app"                 # "app" (Claude ilovasiga yozish) yoki "code" (Claude Code + ovozli javob)
LANGUAGE = "uz"              # "uz", "ru", "en" yoki None (avtomatik aniqlash)
WHISPER_MODEL = "small"      # "base" (tez) | "small" | "medium" (aniqroq, sekinroq)
WAKE_THRESHOLD = 0.5         # 0..1 — tez-tez o'zi yonib ketsa oshiring, eshitmasa kamaytiring
CLAUDE_WINDOW_TITLE = "Claude"
CODE_WORKDIR = Path.home() / "Jarvis"   # "code" rejimida Claude Code ishlaydigan papka
# Claude Code ruxsati: "acceptEdits" — CODE_WORKDIR ichida fayl yaratish/o'zgartirishni so'ramasdan bajaradi
#                      "default"     — faqat javob beradi, fayllarga tegmaydi
CODE_PERMISSION_MODE = "acceptEdits"
SILENCE_SECONDS = 1.2        # shuncha jim turilsa — gap tugadi deb hisoblanadi
MAX_COMMAND_SECONDS = 20     # bitta buyruqning eng uzun davomiyligi
WAIT_FOR_SPEECH_SECONDS = 5  # "ding"dan keyin gap boshlanishini kutish vaqti

TTS_VOICES = {               # bepul Microsoft Edge ovozlari
    "uz": "uz-UZ-SardorNeural",
    "ru": "ru-RU-DmitryNeural",
    "en": "en-GB-RyanNeural",
}
# Whisper'ni o'zbek lotin yozuviga yo'naltirish uchun namunaviy matn
WHISPER_HINTS = {
    "uz": "Salom, Jarvis. Bugun ob-havo qanday? Menga yordam ber.",
    "ru": "Привет, Джарвис. Какая сегодня погода?",
    "en": "Hello, Jarvis. What's the weather like today?",
}
CANCEL_WORDS = {"stop", "bekor", "bekor qil", "to'xta", "kerak emas", "отмена", "стоп", "cancel"}
# ──────────────────────────────────────────────────────────────────

SAMPLE_RATE = 16000
CHUNK = 1280  # 80 ms — openWakeWord shu o'lchamni kutadi
BASE_DIR = Path(__file__).resolve().parent

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(message)s",
    datefmt="%H:%M:%S",
    handlers=[
        logging.FileHandler(BASE_DIR / "jarvis.log", encoding="utf-8"),
        logging.StreamHandler(sys.stdout) if sys.stdout else logging.NullHandler(),
    ],
)
log = logging.getLogger("jarvis")


# ─────────────────────────── Ovozli signallar ───────────────────────────
def beep(kind: str) -> None:
    try:
        import winsound
    except ImportError:  # Windows emas
        return
    tones = {"wake": [(880, 90), (1320, 120)], "done": [(1320, 80), (880, 100)], "error": [(300, 250)]}
    for freq, ms in tones.get(kind, []):
        winsound.Beep(freq, ms)


# ─────────────────────────── Mikrofon ───────────────────────────
class Mic:
    def __init__(self) -> None:
        self.q: queue.Queue[np.ndarray] = queue.Queue()
        self.stream = sd.InputStream(
            samplerate=SAMPLE_RATE, channels=1, dtype="int16", blocksize=CHUNK, callback=self._cb
        )

    def _cb(self, indata, frames, time_info, status) -> None:
        self.q.put(indata[:, 0].copy())

    def read(self) -> np.ndarray:
        return self.q.get()

    def flush(self) -> None:
        while not self.q.empty():
            try:
                self.q.get_nowait()
            except queue.Empty:
                break

    def __enter__(self):
        self.stream.start()
        return self

    def __exit__(self, *exc):
        self.stream.stop()
        self.stream.close()


def rms(chunk: np.ndarray) -> float:
    return float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2)))


def record_command(mic: Mic, noise_level: float) -> np.ndarray | None:
    """'Ding'dan keyingi gapni jimlik bo'lguncha yozib oladi."""
    threshold = max(500.0, noise_level * 3.0)
    chunk_sec = CHUNK / SAMPLE_RATE
    frames: list[np.ndarray] = []
    started = False
    silent_for = 0.0
    waited = 0.0

    while True:
        chunk = mic.read()
        loud = rms(chunk) > threshold
        if not started:
            waited += chunk_sec
            frames = (frames + [chunk])[-4:]  # gap boshini yo'qotmaslik uchun ozgina oldingi audio
            if loud:
                started = True
            elif waited > WAIT_FOR_SPEECH_SECONDS:
                return None
            continue

        frames.append(chunk)
        silent_for = 0.0 if loud else silent_for + chunk_sec
        if silent_for >= SILENCE_SECONDS or len(frames) * chunk_sec >= MAX_COMMAND_SECONDS:
            return np.concatenate(frames)


# ─────────────────────────── Nutqni matnga ───────────────────────────
class Transcriber:
    def __init__(self, model_name: str, language: str | None) -> None:
        from faster_whisper import WhisperModel

        log.info("Whisper '%s' modeli yuklanmoqda (birinchi marta yuklab olinadi)...", model_name)
        self.model = WhisperModel(model_name, device="cpu", compute_type="int8")
        self.language = language

    def __call__(self, audio: np.ndarray) -> str:
        samples = audio.astype(np.float32) / 32768.0
        segments, _ = self.model.transcribe(
            samples,
            language=self.language,
            beam_size=5,
            vad_filter=True,
            initial_prompt=WHISPER_HINTS.get(self.language or "", None),
        )
        return " ".join(s.text.strip() for s in segments).strip()


# ─────────────────────────── "app" rejimi ───────────────────────────
def send_to_claude_app(text: str) -> None:
    import pyautogui
    import pygetwindow as gw
    import pyperclip

    wins = gw.getWindowsWithTitle(CLAUDE_WINDOW_TITLE)
    exact = [w for w in wins if w.title.strip() == CLAUDE_WINDOW_TITLE]
    target = (exact or wins or [None])[0]
    if target is None:
        log.warning("Claude oynasi topilmadi. Claude Desktop ilovasi ochiqmi?")
        beep("error")
        return

    try:
        if target.isMinimized:
            target.restore()
        pyautogui.press("alt")  # Windows boshqa oynani oldinga chiqarishga ruxsat berishi uchun
        target.activate()
    except Exception:  # pygetwindow ba'zan muvaffaqiyatda ham xato qaytaradi
        pass
    time.sleep(0.5)

    try:
        old_clipboard = pyperclip.paste()
    except Exception:
        old_clipboard = ""
    pyperclip.copy(text)
    pyautogui.hotkey("ctrl", "v")
    time.sleep(0.2)
    pyautogui.press("enter")
    time.sleep(0.3)
    pyperclip.copy(old_clipboard)


# ─────────────────────────── "code" rejimi ───────────────────────────
class ClaudeCode:
    def __init__(self, language: str | None) -> None:
        self.exe = shutil.which("claude")
        if not self.exe:
            raise SystemExit("`claude` buyrug'i topilmadi. Claude Code o'rnatilganini tekshiring (README).")
        CODE_WORKDIR.mkdir(parents=True, exist_ok=True)
        self.has_session = False
        lang_name = {"uz": "o'zbek (lotin yozuvida)", "ru": "rus", "en": "ingliz"}.get(language or "", "foydalanuvchi tilida")
        self.system = (
            "Sen Jarvis — ovozli yordamchisan. Javobing ovoz chiqarib o'qiladi: "
            f"qisqa (1-3 gap), markdown, ro'yxat va kodsiz, {lang_name} tilida javob ber. "
            "Fayl yaratishni so'rashsa, joriy papkada yarat va qaysi nom bilan saqlaganingni ayt."
        )

    def ask(self, text: str) -> str:
        args = [self.exe, "-p", "--permission-mode", CODE_PERMISSION_MODE,
                "--append-system-prompt", self.system]
        if self.has_session:
            args.append("--continue")  # oldingi suhbatni davom ettirish
        # Savol stdin orqali beriladi — maxsus belgilar buyruq qatorini buzmaydi
        result = subprocess.run(
            args, input=text, capture_output=True, text=True, encoding="utf-8",
            cwd=CODE_WORKDIR, timeout=300,
        )
        if result.returncode != 0:
            log.error("Claude Code xatosi: %s", result.stderr.strip())
            return "Kechirasiz, xatolik yuz berdi."
        self.has_session = True
        return result.stdout.strip()


def clean_for_speech(text: str) -> str:
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"[*_#`>|]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def speak(text: str, language: str | None) -> None:
    import edge_tts
    import pygame

    text = clean_for_speech(text)
    if not text:
        return
    voice = TTS_VOICES.get(language or "", TTS_VOICES["en"])
    path = Path(tempfile.gettempdir()) / "jarvis_reply.mp3"
    try:
        asyncio.run(edge_tts.Communicate(text, voice).save(str(path)))
    except Exception as e:  # internet yo'q bo'lsa
        log.warning("Ovozga aylantirib bo'lmadi: %s", e)
        return
    if not pygame.mixer.get_init():
        pygame.mixer.init()
    pygame.mixer.music.load(str(path))
    pygame.mixer.music.play()
    while pygame.mixer.music.get_busy():
        time.sleep(0.1)
    pygame.mixer.music.unload()


# ─────────────────────────── Asosiy tsikl ───────────────────────────
def load_wakeword():
    import openwakeword
    from openwakeword.model import Model

    openwakeword.utils.download_models(["hey_jarvis"])
    return Model(wakeword_models=["hey_jarvis"], inference_framework="onnx")


def main() -> None:
    p = argparse.ArgumentParser(description="Hey Jarvis ovozli yordamchi")
    p.add_argument("--mode", choices=["app", "code"], default=MODE)
    p.add_argument("--lang", default=LANGUAGE, help="uz | ru | en | auto")
    p.add_argument("--model", default=WHISPER_MODEL, help="base | small | medium")
    p.add_argument("--threshold", type=float, default=WAKE_THRESHOLD)
    args = p.parse_args()
    language = None if args.lang in (None, "auto") else args.lang

    wake = load_wakeword()
    stt = Transcriber(args.model, language)
    claude = ClaudeCode(language) if args.mode == "code" else None

    with Mic() as mic:
        log.info("Tayyor! Rejim: %s. 'Hey Jarvis' deng...", args.mode)
        levels: deque[float] = deque(maxlen=40)  # oxirgi ~3 soniya ovoz balandligi
        while True:
            chunk = mic.read()
            levels.append(rms(chunk))
            noise = float(np.percentile(levels, 20))  # fon shovqini (gap emas) darajasi
            score = max(wake.predict(chunk).values())
            if score < args.threshold:
                continue

            log.info("Uyg'ondim (%.2f). Eshityapman...", score)
            beep("wake")
            mic.flush()
            audio = record_command(mic, noise)
            if audio is None:
                log.info("Hech narsa eshitilmadi.")
                beep("done")
            else:
                text = stt(audio)
                log.info("Siz: %s", text)
                if text and text.lower().strip(" .!?,") not in CANCEL_WORDS:
                    beep("done")
                    try:
                        if claude:
                            reply = claude.ask(text)
                            log.info("Jarvis: %s", reply)
                            speak(reply, language)
                        else:
                            send_to_claude_app(text)
                    except Exception:
                        log.exception("Buyruqni bajarishda xato")
                        beep("error")

            # Javob paytida yig'ilgan audio va o'z ovozidan qayta yonib ketmasligi uchun
            mic.flush()
            wake.reset()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        log.info("Xayr!")
