#!/usr/bin/env bash
# MediTrack - Mac/Linux launcher: creates .venv if missing, installs Flask, starts the app.
set -e
cd "$(dirname "$0")"

venv_python() {
    if [ -x .venv/bin/python ]; then echo .venv/bin/python;            # Mac / Linux
    elif [ -x .venv/Scripts/python.exe ]; then echo .venv/Scripts/python.exe;  # Git Bash on Windows
    fi
}

if [ -z "$(venv_python)" ]; then
    PY=python3
    command -v python3 >/dev/null 2>&1 || PY=python
    echo "Creating virtual environment in .venv ..."
    "$PY" -m venv .venv
fi
VPY="$(venv_python)"

echo "Installing requirements ..."
"$VPY" -m pip install --disable-pip-version-check -q -r requirements.txt

[ -f meditrack.db ] || "$VPY" seed.py

echo
echo "MediTrack is starting at http://127.0.0.1:5000   (press Ctrl+C to stop)"
echo
exec "$VPY" app.py
