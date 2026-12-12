@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" goto missing
".venv\Scripts\python.exe" -B -X faulthandler -m pyclaw desktop --ui tauri --home "%~dp0.pyclaw-desktop-dev"
if errorlevel 1 pause
exit /b
:missing
echo Missing Python virtual environment. See workbench\README.md
pause
exit /b 1
