@echo off
cd /d "%~dp0"
.venv\Scripts\python.exe scripts\refresh_daily_data.py >> logs\refresh_daily_data.log 2>&1
