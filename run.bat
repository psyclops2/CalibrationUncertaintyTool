@echo off
setlocal EnableExtensions
cd /d "%~dp0"

set "VENV_PYTHON=%CD%\venv\Scripts\python.exe"
set "VENV_PYTHONW=%CD%\venv\Scripts\pythonw.exe"
set "PATH=%CD%\venv\Scripts;%PATH%"

if not exist "%VENV_PYTHON%" (
    echo [ERROR] Virtual environment not found. Please run setup.bat first.
    pause
    exit /b 1
)

echo Generating and compiling translation files...
"%VENV_PYTHON%" -m src.i18n.generate_translations
if errorlevel 1 (
    echo [WARN] Failed to update compiled translation files. Continuing with built-in translations...
)

echo Starting the application...
if exist "%VENV_PYTHONW%" (
    start "" "%VENV_PYTHONW%" -m src
) else (
    start "" "%VENV_PYTHON%" -m src
)
exit /b 0
