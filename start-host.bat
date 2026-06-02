@echo off
REM start-host.bat — Expose THIS Windows PC as a peer (run start.bat separately for the coordinator)

cd /d "%~dp0"

if exist ".venv\Scripts\activate.bat" (
    call .venv\Scripts\activate.bat
) else (
    echo [ERROR] .venv not found. Run: python -m venv .venv ^&^& pip install -r requirements.txt
    pause
    exit /b 1
)

set /p HOST_NAME="Display name for this PC (e.g. Bilal Windows): "
if "%HOST_NAME%"=="" set HOST_NAME=%COMPUTERNAME%

echo.
echo Connecting host agent to wss://pg.bilalellahi.com ...
echo Keep this window open. Use the viewer URL printed after "Registered".
echo.

python host\host_agent.py --server wss://pg.bilalellahi.com --name "%HOST_NAME%"
pause
