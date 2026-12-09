@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem Rejimni o'zgartirish: --mode app  yoki  --mode code
.venv\Scripts\python jarvis.py --mode app --lang uz
pause
