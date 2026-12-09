# Jarvis — "Hey Jarvis" ovozli yordamchi (Windows, bepul)

Kompyuter yoniq turganda fonda ishlaydi. **"Hey Jarvis"** deysiz, "ding" eshitiladi, keyin buyrug'ingizni aytasiz. Hech qanday tugma bosish shart emas.

| Qism | Nima ishlatiladi | Narxi |
|---|---|---|
| "Hey Jarvis"ni eshitish | openWakeWord (kompyuterda, internetsiz) | Bepul |
| Ovozni matnga aylantirish | faster-whisper (kompyuterda, internetsiz) | Bepul |
| Ovozli javob (`code` rejimi) | Microsoft Edge TTS (internet kerak) | Bepul |
| Claude | Claude Desktop ilovasi yoki Claude Code (sizdagi obuna) | Qo'shimcha to'lov yo'q |

## Ikki rejim

- **`app`** (standart): gapingiz **Claude Desktop** oynasiga yoziladi va Enter bosiladi. Javobni ekranda o'qiysiz.
- **`code`**: gapingiz **Claude Code**'ga yuboriladi, javob **ovoz chiqarib o'qiladi**. Bu haqiqiy "Jarvis"ga yaqin variant. Suhbat davom etadi, ya'ni oldingi gaplaringizni eslab qoladi.

## O'rnatish

1. **Python 3.12** o'rnating: <https://www.python.org/downloads/>. O'rnatishda **"Add python.exe to PATH"** belgisini qo'ying.
2. `jarvis` papkasini kompyuterga ko'chiring.
3. `install.bat` ustiga ikki marta bosing va kuting (5–10 daqiqa).
4. `start_jarvis.bat` ni ishga tushiring. Birinchi marta Whisper modeli yuklab olinadi (~500 MB).
5. *"Tayyor! 'Hey Jarvis' deng..."* yozuvi chiqqach, sinab ko'ring.

**`app` rejimi uchun:** Claude Desktop ilovasi ochiq turishi kerak (minimallashtirilgan bo'lsa ham bo'ladi).

**`code` rejimi uchun:** Claude Code o'rnatilgan va hisobingizga kirilgan bo'lishi kerak. Uni bir marta `claude` buyrug'i bilan ishga tushirib, login qiling. Keyin `start_jarvis.bat` ichidagi `--mode app` ni `--mode code` ga almashtiring.

**Fayl yaratish (`code` rejimi):** Jarvis `C:\Users\<ismingiz>\Jarvis` papkasida fayl yaratadi va o'zgartiradi, sizdan so'ramasdan. Masalan: *"Hey Jarvis... xarid.txt fayl yarat, ichiga non, sut, tuxum deb yoz"*. Boshqa papkalarga tegmaydi va buyruqlar (dastur ishga tushirish) bajarmaydi. Buni o'chirish uchun `jarvis.py` dagi `CODE_PERMISSION_MODE` ni `"default"` qiling.

**Dastur, sayt va papka ochish (`code` rejimi):** *"Hey Jarvis... Premiere Pro'ni och"*, *"Telegramni och"*, *"YouTube'da o'zbek musiqasini qidir"*, *"ish stolidagi Montaj papkasini och"*.

- **Dasturlar:** Jarvis ishga tushganda **Start menyusidagi barcha dasturlarni** o'zi topadi: Premiere Pro, After Effects, Telegram, Chrome, Store dasturlari va h.k. Nechta topilgani oynada `Topilgan dasturlar: N ta` deb chiqadi. Yangi dastur o'rnatsangiz, Jarvis'ni qayta ishga tushiring.
- **Saytlar:** YouTube, Google, Instagram, Gmail, Telegram Web va istalgan `https://` havola (masalan YouTube qidiruvi). Brauzerda ochiladi.
- **Papkalar:** ish stoli, yuklamalar, hujjatlar, rasmlar, musiqa, videolar, jarvis; ularning ichidagi papkalar (*"ish stolidagi Loyihalar papkasi"*) va to'liq yo'l (*"D diskdagi Montaj papkasi"*).
- **Fayllar:** faqat `Jarvis` papkasidagi fayllar ochiladi, `.exe`, `.bat` kabi ishga tushadigan fayllar esa ochilmaydi.
- Start menyusida yo'q dasturni qo'lda qo'shish: `jarvis.py` dagi `OPEN_APPS` ga `"steam": r"C:\Program Files (x86)\Steam\steam.exe",` kabi qator qo'shing. To'liq yo'lni dastur yorlig'i ustida o'ng tugma → **Properties** → **Target** dan olasiz.

Claude kompyuterda buyruq bajarmaydi: u faqat nimani ochishni aytadi, ochishni esa Jarvis o'zi, yuqoridagi qoidalar bo'yicha qiladi.

## Kompyuter yonganda avtomatik ishga tushirish

1. `Win + R` bosing, `shell:startup` deb yozing va Enter bosing.
2. Ochilgan papkaga **`start_jarvis_hidden.bat`** uchun yorliq (shortcut) qo'ying.

Shunda Jarvis oynasiz, fonda ishlaydi. Nima bo'layotganini `jarvis.log` faylidan ko'rasiz. To'xtatish uchun Task Manager'da `pythonw.exe` jarayonini yoping.

## Sozlash

`jarvis.py` faylining boshidagi **SOZLAMALAR** bo'limini o'zgartiring yoki buyruq qatorida bering:

```
python jarvis.py --mode code --lang uz --model medium --threshold 0.6
```

- **`--lang`**: `uz`, `ru`, `en` yoki `auto`.
- **`--model`**: `base` tez lekin xatoroq, `small` o'rtacha, `medium` aniqroq lekin sekinroq.
- **`--threshold`**: o'zi yonib ketaversa oshiring (0.6–0.7), eshitmasa kamaytiring (0.3–0.4).

"Ding"dan keyin **"bekor"** yoki **"stop"** desangiz, buyruq bekor qilinadi.

## Muammolar va yechimlar

- **O'zbekcha noto'g'ri yozilyapti.** `--model medium` ni sinab ko'ring. Whisper o'zbek tilini ingliz yoki rus tilichalik yaxshi bilmaydi.
- **"Hey Jarvis"ni eshitmayapti.** Windows sozlamalarida (Sound → Input) to'g'ri mikrofon tanlanganini tekshiring. "Hey Jarvis"ni ingliz talaffuzida ayting ("hey jar-vis").
- **Claude oynasi oldinga chiqmayapti.** Claude ilovasi ochiqligini tekshiring. Oyna nomi "Claude" bo'lishi kerak.
- **Ovozli javob yo'q (`code`).** Edge TTS internet talab qiladi. Javob baribir `jarvis.log` ga yoziladi.
