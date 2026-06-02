@echo off
REM Remote Desk — like AnyDesk: double-click the app on each PC.
REM Tunnel owner: run start.bat once on that PC, then RemoteDesk on everyone.

cd /d "%~dp0"

if exist "dist\RemoteDesk.exe" (
    start "" "dist\RemoteDesk.exe"
    exit /b 0
)
if exist "RemoteDesk.exe" (
    start "" "RemoteDesk.exe"
    exit /b 0
)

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
