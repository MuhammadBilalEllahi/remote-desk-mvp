@echo off
REM Remote Desk — run this on EVERY computer (like AnyDesk).
REM On the PC that hosts the tunnel, run start.bat FIRST (once), then this.

cd /d "%~dp0"

if exist ".venv\Scripts\activate.bat" (
    call .venv\Scripts\activate.bat
) else (
    echo Create venv first: python -m venv .venv
    echo Then: .venv\Scripts\activate
    echo       pip install -r requirements.txt
    pause
    exit /b 1
)

echo.
echo Starting Remote Desk...
echo   1. A window shows YOUR desk ID — share it with others.
echo   2. Enter THEIR desk ID and click Connect to control them.
echo   3. On first run, keep start.bat running on the tunnel PC.
echo.

python host\host_agent.py
pause
