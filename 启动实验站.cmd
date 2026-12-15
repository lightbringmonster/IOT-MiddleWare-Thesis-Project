@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set "PYTHONUTF8=1"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing. Run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -B -m scripts.station start --open
if errorlevel 1 pause
