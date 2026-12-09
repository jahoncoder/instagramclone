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
import json
import logging
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import time
import warnings
from collections import deque
from pathlib import Path

import numpy as np
import sounddevice as sd

# ─────────────────────────── SOZLAMALAR ───────────────────────────
MODE = "code"                # "app" (Claude ilovasiga yozish) yoki "code" (Claude Code + ovozli javob)
LANGUAGE = "uz"              # "uz", "ru", "en" yoki None (avtomatik aniqlash)
WHISPER_MODEL = "small"      # "base" (tez) | "small" | "medium" (aniqroq, sekinroq)
WAKE_THRESHOLD = 0.5         # 0..1 — tez-tez o'zi yonib ketsa oshiring, eshitmasa kamaytiring
CLAUDE_WINDOW_TITLE = "Claude"
CODE_WORKDIR = Path.home() / "Jarvis"   # "code" rejimida Claude Code ishlaydigan papka
# Claude Code ruxsati: "acceptEdits" — CODE_WORKDIR ichida fayl yaratish/o'zgartirishni so'ramasdan bajaradi
#                      "default"     — faqat javob beradi, fayllarga tegmaydi
CODE_PERMISSION_MODE = "acceptEdits"

# "code" rejimida ochish mumkin bo'lgan dasturlar va papkalar (faqat shu ro'yxatdagilar ochiladi).
# O'zingiznikini qo'shing: "nom": "dastur.exe" yoki to'liq yo'l, masalan
#   "steam": r"C:\Program Files (x86)\Steam\steam.exe",
OPEN_APPS = {
    "notepad": "notepad.exe",
    "kalkulyator": "calc.exe",
    "paint": "mspaint.exe",
    "chrome": "chrome.exe",
    "edge": "msedge.exe",
    "word": "winword.exe",
    "excel": "excel.exe",
    "sozlamalar": "ms-settings:",
    "vazifalar menejeri": "taskmgr.exe",
}
OPEN_FOLDERS = {
    "ish stoli": Path.home() / "Desktop",
    "yuklamalar": Path.home() / "Downloads",
    "hujjatlar": Path.home() / "Documents",
    "rasmlar": Path.home() / "Pictures",
    "musiqa": Path.home() / "Music",
    "videolar": Path.home() / "Videos",
    "jarvis": CODE_WORKDIR,
}
# Saytlar. Bundan tashqari Claude istalgan https:// havolani (masalan YouTube qidiruvi) ochishi mumkin.
OPEN_SITES = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "instagram": "https://www.instagram.com",
    "gmail": "https://mail.google.com",
    "telegram web": "https://web.telegram.org",
}
# Kompyuterdagi barcha dasturlar (Start menyusidan) avtomatik qo'shiladi — Premiere Pro,
# After Effects, Telegram va h.k. Shu so'zlar bor yorliqlar e'tiborga olinmaydi:
SKIP_APP_WORDS = ("uninstall", "удал", "readme", "read me", "help", "documentation", "license", "website")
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
# Model yuklashdagi ortiqcha yozuv va ogohlantirishlarni yashirish
for noisy in ("httpx", "httpcore", "huggingface_hub", "urllib3", "faster_whisper"):
    logging.getLogger(noisy).setLevel(logging.WARNING)
logging.getLogger("huggingface_hub").setLevel(logging.ERROR)
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
warnings.filterwarnings("ignore", message=".*unauthenticated requests.*")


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
def list_mics() -> None:
    default_in = sd.default.device[0]
    print("\nMikrofonlar (--mic RAQAM bilan tanlang):")
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] > 0:
            mark = "  <- hozirgi (standart)" if i == default_in else ""
            print(f"  {i:3}: {d['name']}  [{sd.query_hostapis(d['hostapi'])['name']}]{mark}")
    print()


class Mic:
    def __init__(self, device: int | None = None) -> None:
        self.q: queue.Queue[np.ndarray] = queue.Queue()
        self.stream = sd.InputStream(
            samplerate=SAMPLE_RATE, channels=1, dtype="int16", blocksize=CHUNK, callback=self._cb,
            device=device,
        )
        info = sd.query_devices(device if device is not None else sd.default.device[0])
        log.info("Mikrofon: %s", info["name"])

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
def find_claude() -> str | None:
    """`claude` ni PATH'dan, topilmasa odatiy o'rnatish joylaridan qidiradi."""
    found = shutil.which("claude")
    if found:
        return found
    home = Path.home()
    appdata = Path(os.environ.get("APPDATA", home / "AppData" / "Roaming"))
    for candidate in (
        home / ".local" / "bin" / "claude.exe",   # rasmiy o'rnatuvchi
        appdata / "npm" / "claude.cmd",           # npm orqali o'rnatilgan
    ):
        if candidate.exists():
            return str(candidate)
    return None


class ClaudeCode:
    def __init__(self, language: str | None) -> None:
        self.exe = find_claude()
        if not self.exe:
            raise SystemExit(
                "`claude` buyrug'i topilmadi. Claude Code'ni o'rnating — PowerShell'da:\n"
                "    irm https://claude.ai/install.ps1 | iex\n"
                "so'ng yangi oynada `claude` deb yozib, hisobingizga kiring."
            )
        CODE_WORKDIR.mkdir(parents=True, exist_ok=True)
        self.has_session = False
        lang_name = {"uz": "o'zbek (lotin yozuvida)", "ru": "rus", "en": "ingliz"}.get(language or "", "foydalanuvchi tilida")
        self.system = (
            "Sen Jarvis — ovozli yordamchisan. Javobing ovoz chiqarib o'qiladi: "
            f"qisqa (1-3 gap), markdown, ro'yxat va kodsiz, {lang_name} tilida javob ber. "
            "Fayl yaratishni so'rashsa, joriy papkada yarat va qaysi nom bilan saqlaganingni ayt. "
            "Dastur, papka yoki joriy papkadagi faylni ochishni so'rashsa, buyruq bajarma — "
            "javobing oxiriga alohida qatorda [OCH: nom] yoz (bir nechta bo'lsa, har biri alohida qatorda). "
            f"Kompyuterdagi dasturlar: {', '.join(APPS)}. "
            f"Papkalar: {', '.join(OPEN_FOLDERS)}; ichidagi papka uchun masalan [OCH: ish stoli/Loyihalar] "
            "yoki to'liq yo'l [OCH: D:\\Montaj]. "
            f"Saytlar: {', '.join(OPEN_SITES)}; boshqa sayt yoki qidiruv uchun to'liq https havola yoz, "
            "masalan [OCH: https://www.youtube.com/results?search_query=uzbek+music]. "
            "Fayl uchun uning nomini yoz, masalan [OCH: xarid.txt]. "
            "Dastur nomini ro'yxatdagidek aniq yoz. Ro'yxatda yo'q narsani ocholmasligingni ayt."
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


WAKE_PHRASE = re.compile(r"^\W*(hey|hi|xay|hay|эй|хей)?[\s,]*(jarvis|djarvis|jarvi[sz]|джарвис)\W*", re.I)
OPEN_TAG = re.compile(r"\[\s*OCH\s*:\s*([^\]]+?)\s*\]", re.I)


BLOCKED_EXTENSIONS = {".exe", ".bat", ".cmd", ".com", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse",
                      ".wsf", ".wsh", ".hta", ".msi", ".msc", ".scr", ".lnk", ".url", ".reg", ".py", ".pyw",
                      ".jar", ".cpl", ".pif", ".appref-ms", ".settingcontent-ms"}
APPS: dict[str, str] = {}  # ishga tushganda to'ldiriladi: discover_apps() + OPEN_APPS


def discover_apps() -> dict[str, str]:
    """Start menyusidagi barcha dasturlarni topadi (oddiy va Microsoft Store dasturlari)."""
    found: dict[str, str] = {}
    if os.name != "nt":
        return found

    def ok(name: str) -> bool:
        return bool(name) and not any(w in name for w in SKIP_APP_WORDS)

    # 1) Store dasturlari ham kiradigan to'liq ro'yxat
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json -Compress"],
            capture_output=True, text=True, encoding="utf-8", timeout=60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        data = json.loads(out.stdout or "[]")
        for app in [data] if isinstance(data, dict) else data:
            name = str(app.get("Name", "")).strip().lower()
            if ok(name) and app.get("AppID"):
                found.setdefault(name, "shell:AppsFolder\\" + app["AppID"])
    except Exception as e:
        log.warning("Get-StartApps ishlamadi: %s", e)

    # 2) Start menyusidagi yorliqlar (.lnk)
    for base in (os.environ.get("PROGRAMDATA"), os.environ.get("APPDATA")):
        if not base:
            continue
        for lnk in (Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs").rglob("*.lnk"):
            name = lnk.stem.strip().lower()
            if ok(name):
                found.setdefault(name, str(lnk))
    return found


def _known_folder(key: str) -> Path | None:
    if key not in OPEN_FOLDERS:
        return None
    folder = Path(OPEN_FOLDERS[key])
    if not folder.exists():  # OneDrive ichiga ko'chirilgan bo'lishi mumkin
        folder = Path.home() / "OneDrive" / folder.name
    return folder if folder.exists() else None


def resolve_open_target(name: str) -> str | None:
    """Ochish mumkin bo'lgan narsani qaytaradi: dastur, sayt, papka yoki Jarvis papkasidagi fayl.
    Ixtiyoriy .exe/.bat fayllar ochilmaydi — faqat ro'yxatdagi dasturlar."""
    raw = name.strip().strip("'\"")
    key = raw.lower()

    if key.startswith(("https://", "http://")):
        return raw
    if key in OPEN_SITES:
        return OPEN_SITES[key]
    if key in APPS:
        return APPS[key]
    if (folder := _known_folder(key)) is not None:
        return str(folder)

    # Papka: to'liq yo'l (C:\...) yoki "ish stoli/Loyihalar" kabi
    parts = re.split(r"[\\/]", raw, maxsplit=1)
    base = _known_folder(parts[0].lower()) if len(parts) == 2 else None
    candidate = (base / parts[1]) if base else Path(raw)
    if candidate.is_absolute() and candidate.is_dir():
        return str(candidate)

    # Dastur nomining bir qismi: "premiere" -> "adobe premiere pro 2025"
    matches = sorted((n for n in APPS if key in n), key=len) if len(key) >= 3 else []
    if matches:
        return APPS[matches[0]]

    # Jarvis papkasidagi fayl — lekin ishga tushadigan fayllar emas (Claude o'zi yozgan .bat va h.k.)
    workdir = CODE_WORKDIR.resolve()
    file = (workdir / raw).resolve()
    if file.is_relative_to(workdir) and file.is_file() and file.suffix.lower() not in BLOCKED_EXTENSIONS:
        return str(file)
    return None


def run_open_tags(reply: str) -> str:
    """Javobdagi [OCH: ...] belgilarini bajaradi va ularni matndan olib tashlaydi."""
    for name in OPEN_TAG.findall(reply):
        target = resolve_open_target(name)
        if target is None:
            log.warning("Ochib bo'lmadi (ro'yxatda yo'q yoki topilmadi): %s", name)
            continue
        log.info("Ochilmoqda: %s -> %s", name, target)
        try:
            os.startfile(target)  # type: ignore[attr-defined]  # faqat Windows'da bor
        except Exception as e:
            log.warning("Ochishda xato (%s): %s", name, e)
    return OPEN_TAG.sub("", reply).strip()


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
    p.add_argument("--mic", type=int, default=None, help="mikrofon raqami (--list-mics ko'rsatadi)")
    p.add_argument("--list-mics", action="store_true", help="mikrofonlar ro'yxatini ko'rsatish")
    p.add_argument("--debug", action="store_true", help="ovoz balandligi va 'Hey Jarvis' ehtimolini ko'rsatish")
    args = p.parse_args()
    if args.list_mics:
        list_mics()
        return
    language = None if args.lang in (None, "auto") else args.lang

    wake = load_wakeword()
    stt = Transcriber(args.model, language)
    APPS.update(discover_apps())
    APPS.update(OPEN_APPS)  # qo'lda yozilganlar ustun
    if not any("telegram" in n for n in APPS):  # Start menyusida topilmasa — tg:// havolasi orqali
        APPS["telegram"] = "tg://"
    log.info("Topilgan dasturlar: %d ta", len(APPS))
    claude = ClaudeCode(language) if args.mode == "code" else None

    with Mic(args.mic) as mic:
        log.info("Tayyor! Rejim: %s. 'Hey Jarvis' deng...", args.mode)
        levels: deque[float] = deque(maxlen=40)  # oxirgi ~3 soniya ovoz balandligi
        dbg_level, dbg_score, dbg_n = 0.0, 0.0, 0
        while True:
            chunk = mic.read()
            levels.append(rms(chunk))
            noise = float(np.percentile(levels, 20))  # fon shovqini (gap emas) darajasi
            score = max(wake.predict(chunk).values())
            if args.debug:  # har ~1 soniyada: ovoz balandligi va eng yuqori "Hey Jarvis" ehtimoli
                dbg_level, dbg_score, dbg_n = max(dbg_level, levels[-1]), max(dbg_score, score), dbg_n + 1
                if dbg_n >= 12:
                    bar = "#" * min(30, int(dbg_level / 300))
                    print(f"Ovoz: {bar:<30} {int(dbg_level):6}   Hey Jarvis: {dbg_score:.2f}"
                          f"{'  <- mikrofon jim! boshqasini tanlang' if dbg_level < 50 else ''}")
                    dbg_level, dbg_score, dbg_n = 0.0, 0.0, 0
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
                # "Hey Jarvis" so'zining o'zi ham yozib olingan bo'lsa, uni olib tashlaymiz
                text = WAKE_PHRASE.sub("", stt(audio)).strip()
                log.info("Siz: %s", text)
                if args.debug:  # test rejimi: faqat eshitganini ko'rsatadi, hech qayerga yubormaydi
                    beep("done")
                    print(f"\n>>> Eshitildi: {text}\n")
                elif text and text.lower().strip(" .!?,") not in CANCEL_WORDS:
                    beep("done")
                    try:
                        if claude:
                            reply = run_open_tags(claude.ask(text))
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
