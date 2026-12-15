@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set "PYTHONUTF8=1"
py -3.12 -B -m scripts.setup %*
if errorlevel 1 (
  pause
  exit /b 1
)
