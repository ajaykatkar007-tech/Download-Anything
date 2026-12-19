@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

echo ==================================================
echo   Download Anything - Windows EXE Builder
echo ==================================================
echo.

set "PYTHON_CMD="
where python >nul 2>&1
if %errorlevel%==0 (
    set "PYTHON_CMD=python"
) else (
    where py >nul 2>&1
    if %errorlevel%==0 (
        set "PYTHON_CMD=py -3"
    )
)

if "%PYTHON_CMD%"=="" (
    echo [ERROR] Python 3.11+ not found in PATH.
    echo Install Python from https://www.python.org/downloads/ and check "Add Python to PATH".
    pause
    exit /b 1
)

echo [1/4] Preparing virtual environment...
if not exist ".venv\Scripts\python.exe" (
    %PYTHON_CMD% -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Failed to create virtual environment.
        pause
        exit /b 1
    )
)

call ".venv\Scripts\activate.bat"

echo [2/4] Installing dependencies and PyInstaller...
python -m pip install --upgrade pip
pip install -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Dependency installation failed.
    pause
    exit /b 1
)

echo [3/4] Generating application icon...
python -c "from pathlib import Path; from utils import create_brand_icon; Path('assets').mkdir(exist_ok=True); create_brand_icon(256).save('assets/icon.ico', format='ICO', sizes=[(16,16),(32,32),(48,48),(64,64),(128,128),(256,256)])"
if errorlevel 1 (
    echo [ERROR] Failed to generate assets\icon.ico.
    pause
    exit /b 1
)

echo [4/4] Building DownloadAnything.exe with PyInstaller...
pyinstaller --noconfirm --clean --onefile --windowed --name "DownloadAnything" --icon "assets/icon.ico" --collect-all customtkinter --collect-all yt_dlp --hidden-import pystray._win32 main.py
if errorlevel 1 (
    echo [ERROR] PyInstaller build failed.
    pause
    exit /b 1
)

echo.
if exist "dist\DownloadAnything.exe" (
    echo [SUCCESS] Built: %~dp0dist\DownloadAnything.exe
) else (
    echo [ERROR] dist\DownloadAnything.exe was not found after build.
)
pause
