@echo off
title Smart Home Fog EMS - Server
echo ====================================================
echo   Smart Home Energy Management System (Fog Node)
echo ====================================================
echo.

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] Creating local Python virtual environment...
    py -m venv .venv
)

echo [2/3] Installing required packages...
.venv\Scripts\python.exe -m pip install -q -r requirements.txt

echo [3/3] Starting Fog EMS Server at http://127.0.0.1:8000 ...
start "" http://127.0.0.1:8000
.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
pause
