@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo [1/3] Virtual muhit yaratilmoqda...
py -3.12 -m venv .venv 2>nul || python -m venv .venv
echo [2/3] Kutubxonalar o'rnatilmoqda - bir necha daqiqa...
.venv\Scripts\python -m pip install --upgrade pip
.venv\Scripts\python -m pip install -r requirements.txt
echo [3/3] "Hey Jarvis" modeli yuklanmoqda...
.venv\Scripts\python -c "import openwakeword.utils as u; u.download_models(['hey_jarvis'])"
echo.
echo Tayyor! Endi start_jarvis.bat ni ishga tushiring.
pause
