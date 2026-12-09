@echo off
chcp 65001 >nul
cd /d "%~dp0"
.venv\Scripts\python jarvis.py --list-mics
echo Endi gapiring va "Hey Jarvis" deng. "Ovoz" ustuni o'zgarishi kerak. To'xtatish: Ctrl+C
echo.
.venv\Scripts\python jarvis.py --mode app --debug
pause
