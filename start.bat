@echo off
REM start.bat — Start the Remote Desk server + cloudflared tunnel on Windows

echo ========================================
echo   Remote Desk MVP — Server Startup
echo ========================================

cd /d "%~dp0"

REM Activate virtual environment
if exist ".venv\Scripts\activate.bat" (
    call .venv\Scripts\activate.bat
    echo [OK] Virtual environment activated
) else (
    echo [ERROR] .venv not found.
    echo Run: python -m venv .venv
    echo      .venv\Scripts\activate
    echo      pip install -r requirements.txt
    pause
    exit /b 1
)

REM Check cloudflared
where cloudflared >nul 2>nul
if %errorlevel% neq 0 (
    echo.
    echo [ERROR] cloudflared not found.
    echo Download from: https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/
    echo Place cloudflared.exe somewhere in your PATH.
    pause
    exit /b 1
)

echo [OK] cloudflared found.
echo.
echo Starting FastAPI server on http://localhost:8000 ...
start "RemoteDesk Server" python server\main.py

echo Waiting for server to start...
timeout /t 3 /nobreak >nul

echo.
echo Starting cloudflared tunnel...
echo Public URL: https://pg.bilalellahi.com
echo.
start "RemoteDesk Tunnel" cloudflared tunnel --config cloudflared\config.yml run

echo.
echo ========================================
echo   Server  : http://localhost:8000
echo   Public  : https://pg.bilalellahi.com
echo ========================================
echo.
echo Two windows opened. Close them to stop.
pause
