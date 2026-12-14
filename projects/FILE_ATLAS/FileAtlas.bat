@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  python -B app.py
) else (
  py -3 -B app.py
)
if errorlevel 1 pause
