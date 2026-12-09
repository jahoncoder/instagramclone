@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Jarvis GitHubdan yangilanmoqda...
git pull
.venv\Scripts\python -m pip install -q -r requirements.txt
echo.
echo Tayyor! Jarvisni qayta ishga tushiring.
pause
