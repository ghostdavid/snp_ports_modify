@echo off
setlocal
if /i "%~1"=="--public" goto public
if not "%~1"=="" if /i not "%~1"=="--local" goto usage
pwsh -NoProfile -File "%~dp0build.ps1"
exit /b %errorlevel%
:public
pwsh -NoProfile -File "%~dp0build.ps1" -Public
exit /b %errorlevel%
:usage
echo Usage: build.bat [--local ^| --public]
exit /b 2
