@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Missing .venv. Follow README.md to create the build environment.
    exit /b 1
)
".venv\Scripts\python.exe" -m PyInstaller --clean --noconfirm main.spec
if errorlevel 1 exit /b 1
echo Output: %CD%\dist\spara_port_sigrity-v3.2.0\spara_port_sigrity-v3.2.0.exe
exit /b 0
