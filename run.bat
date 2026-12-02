@echo off
REM MediTrack - Windows launcher: creates .venv if missing, installs Flask, starts the app.
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment in .venv ...
    python -m venv .venv
    if errorlevel 1 (
        py -3 -m venv .venv
        if errorlevel 1 (
            echo Could not create a virtual environment. Install Python 3.10+ from python.org
            echo and tick "Add python.exe to PATH" during setup.
            pause
            exit /b 1
        )
    )
)

echo Installing requirements ...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 (
    echo pip install failed - check your internet connection.
    pause
    exit /b 1
)

if not exist "meditrack.db" ".venv\Scripts\python.exe" seed.py

echo.
echo MediTrack is starting at http://127.0.0.1:5000   (press Ctrl+C to stop)
echo.
".venv\Scripts\python.exe" app.py
pause
