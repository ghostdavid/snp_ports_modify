@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Missing .venv. Follow README.md to create the build environment.
    exit /b 1
)
".venv\Scripts\python.exe" -m PyInstaller --clean --noconfirm main.spec
if errorlevel 1 exit /b 1
echo Output: %CD%\dist\snp_ports_modify-v3.3.0\snp_ports_modify-v3.3.0.exe
exit /b 0
