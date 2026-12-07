@echo off
title IELTS Eats - Local Desktop App Launcher
echo ===================================================
echo   Starting IELTS Eats (100%% Free Offline Prep App)
echo ===================================================

:: Start Ollama silently if installed and not already listening
curl -s http://127.0.0.1:11434/api/tags >nul 2>&1
if errorlevel 1 (
    echo [1/3] Starting local Ollama server...
    start "" /min cmd /c "ollama serve"
    timeout /t 2 /nobreak >nul
) else (
    echo [1/3] Ollama is already running.
)

:: Start FastAPI Backend
echo [2/3] Starting FastAPI Backend on http://127.0.0.1:8000 ...
start "IELTS Eats API" /min cmd /k "cd /d %~dp0apps\api && .venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000"

:: Start Next.js Frontend
echo [3/3] Starting Next.js Desktop UI on http://127.0.0.1:3000 ...
start "IELTS Eats UI" /min cmd /k "cd /d %~dp0apps\web && npm run start"

:: Wait briefly for servers to boot
timeout /t 4 /nobreak >nul

:: Open in standalone Desktop App Window Mode (Edge or Chrome)
if exist "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe" (
    start "" "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe" --app=http://127.0.0.1:3000
) else if exist "%ProgramFiles%\Google\Chrome\Application\chrome.exe" (
    start "" "%ProgramFiles%\Google\Chrome\Application\chrome.exe" --app=http://127.0.0.1:3000
) else (
    start "" http://127.0.0.1:3000
)

echo.
echo IELTS Eats is open! Keep the minimized API/UI windows running while studying.
exit
