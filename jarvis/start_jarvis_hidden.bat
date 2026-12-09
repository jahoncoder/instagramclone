@echo off
rem Oynasiz, fonda ishga tushirish (avtozapusk uchun). Jurnal: jarvis.log
cd /d "%~dp0"
start "" .venv\Scripts\pythonw.exe jarvis.py --mode app --lang uz
