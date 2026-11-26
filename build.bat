@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Missing .venv. Follow PROJECT.md to create the build environment.
    exit /b 1
)
".venv\Scripts\python.exe" -m PyInstaller --clean --noconfirm main.spec
if errorlevel 1 exit /b 1
echo Output: %CD%\dist\spara_portcut_sigrity-v2.0.7\spara_portcut_sigrity-v2.0.7.exe
exit /b 0
