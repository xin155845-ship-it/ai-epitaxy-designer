@echo off
setlocal
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
chcp 65001 >nul
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" %*
set "EPITAXY_EXIT=%ERRORLEVEL%"
if not "%EPITAXY_EXIT%"=="0" (
  if not defined EPITAXY_NO_PAUSE pause
)
exit /b %EPITAXY_EXIT%
