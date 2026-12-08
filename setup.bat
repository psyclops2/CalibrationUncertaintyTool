@echo off
setlocal EnableExtensions
cd /d "%~dp0"

set "NO_PAUSE=0"
if /i "%~1"=="--no-pause" set "NO_PAUSE=1"

set "BASE_PYTHON="

REM 1. Prefer project-local Python if present and >= 3.10.
if exist ".python\3.15.2\python.exe" (
    call :try_python "%CD%\.python\3.15.2\python.exe"
)

REM 2. Try Windows Python Launcher (py -3).
if not defined BASE_PYTHON (
    where py >nul 2>&1
    if not errorlevel 1 (
        call :try_python py -3
    )
)

REM 3. Fall back to python on PATH (skipping Microsoft Store alias if it fails).
if not defined BASE_PYTHON (
    where python >nul 2>&1
    if not errorlevel 1 (
        call :try_python python
    )
)

if not defined BASE_PYTHON (
    echo [ERROR] Python 3.10 or newer is required.
    echo Please install Python 3.10+ from https://www.python.org/downloads/ and check "Add python.exe to PATH".
    goto :fail
)

echo Using base Python: "%BASE_PYTHON%"
"%BASE_PYTHON%" --version
if errorlevel 1 (
    echo [ERROR] Failed to run base Python.
    goto :fail
)

set "VENV_DIR=venv"
set "VENV_PYTHON=%VENV_DIR%\Scripts\python.exe"

REM Check both interpreter version and pip availability in existing venv.
if exist "%VENV_PYTHON%" (
    "%VENV_PYTHON%" -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
    if errorlevel 1 (
        echo Existing virtual environment uses an unsupported Python version. Recreating it...
        "%BASE_PYTHON%" -m venv --clear "%VENV_DIR%"
        if errorlevel 1 (
            echo [ERROR] Failed to recreate virtual environment.
            goto :fail
        )
    ) else (
        "%VENV_PYTHON%" -m pip --version >nul 2>&1
        if errorlevel 1 (
            echo Existing virtual environment is missing pip. Recreating it...
            "%BASE_PYTHON%" -m venv --clear "%VENV_DIR%"
            if errorlevel 1 (
                echo [ERROR] Failed to recreate virtual environment.
                goto :fail
            )
        )
    )
) else (
    echo Creating virtual environment...
    "%BASE_PYTHON%" -m venv "%VENV_DIR%"
    if errorlevel 1 (
        echo [ERROR] Failed to create virtual environment.
        goto :fail
    )
)

"%VENV_PYTHON%" --version
if errorlevel 1 (
    echo [ERROR] Virtual environment Python failed to run.
    goto :fail
)

echo Upgrading pip...
"%VENV_PYTHON%" -m pip install --upgrade pip >nul 2>&1
if errorlevel 1 (
    "%VENV_PYTHON%" -m pip install --use-feature=truststore --upgrade pip >nul 2>&1
    if errorlevel 1 (
        echo [WARN] Could not upgrade pip. Continuing with the existing pip version...
    )
)

echo Installing dependencies from requirements.txt...
"%VENV_PYTHON%" -m pip install -r requirements.txt
if errorlevel 1 (
    echo Standard pip install failed. Retrying with Windows certificate store...
    "%VENV_PYTHON%" -m pip install --use-feature=truststore -r requirements.txt
    if errorlevel 1 (
        echo [ERROR] Failed to install dependencies from requirements.txt.
        echo Check your internet connection or proxy/SSL settings.
        goto :fail
    )
)

echo Generating and compiling translation files...
"%VENV_PYTHON%" -m src.i18n.generate_translations
if errorlevel 1 (
    echo [WARN] Failed to update compiled translation files. Built-in translations will still be used.
)

echo.
echo ==============================
echo Setup complete!
echo You can now run the application using run.bat
echo ==============================
if "%NO_PAUSE%"=="0" pause
endlocal
exit /b 0

:try_python
set "CANDIDATE="
for /f "usebackq delims=" %%I in (`%* -c "import sys; print(sys.executable) if sys.version_info >= (3, 10) else sys.exit(1)" 2^>nul`) do (
    set "CANDIDATE=%%~fI"
)
if defined CANDIDATE (
    if exist "%CANDIDATE%" set "BASE_PYTHON=%CANDIDATE%"
)
exit /b 0

:fail
echo.
echo ==============================
echo Setup failed.
echo ==============================
if "%NO_PAUSE%"=="0" pause
endlocal
exit /b 1
