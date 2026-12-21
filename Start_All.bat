@echo off
cd /d "%~dp0"
start "Toothless Backend" cmd /k "Run_Backend.bat"
timeout /t 2 >nul
start "" python avatar\toothless_app.py
