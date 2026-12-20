@echo off
title MarketMind MT5 connector (read-only)
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel% neq 0 (
  echo Python is not installed. Install Python 3.12 64-bit from https://www.python.org/downloads/windows/
  echo Tick "Add python.exe to PATH" during install, then run this file again.
  pause
  exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
  echo First run: setting up ^(takes about a minute^)...
  py -3 -m venv .venv || (echo Could not create the Python environment. & pause & exit /b 1)
  ".venv\Scripts\python.exe" -m pip install --quiet --upgrade pip
  ".venv\Scripts\python.exe" -m pip install --quiet MetaTrader5 || (echo Could not install MetaTrader5. Use 64-bit Python 3.11 or 3.12. & pause & exit /b 1)
)
".venv\Scripts\python.exe" marketmind_mt5_connector.py
pause
