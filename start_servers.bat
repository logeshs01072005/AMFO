@echo off
echo ========================================================
echo       Starting AMFO Backend and Frontend
echo ========================================================



start "AMFO Backend (FastAPI)" cmd /k "cd /d %~dp0backend && set COOKIE_SECURE=false && powershell.exe -NoProfile -ExecutionPolicy Bypass -File start_backend.ps1"
timeout /t 2 /nobreak >nul

start "AMFO Frontend (Vite)" cmd /k "cd /d %~dp0frontend && npm run dev"

echo.
echo Both servers have been launched!
echo - Frontend: http://127.0.0.1:5173
echo - Backend:  http://127.0.0.1:8000
echo.
pause
