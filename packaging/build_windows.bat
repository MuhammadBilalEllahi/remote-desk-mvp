@echo off
REM Build RemoteDesk.exe — send this file to friends (no Python / git on their PC)
cd /d "%~dp0\.."

if not exist ".venv\Scripts\activate.bat" (
    echo Create dev venv first:
    echo   python -m venv .venv
    echo   .venv\Scripts\activate
    echo   pip install -r requirements.txt
    pause
    exit /b 1
)
call .venv\Scripts\activate.bat

echo Installing PyInstaller...
pip install -q pyinstaller

echo Building RemoteDesk.exe...
pyinstaller packaging\remotedesk.spec --noconfirm --clean

if exist "dist\RemoteDesk.exe" (
    echo.
    echo ========================================
    echo   SUCCESS: dist\RemoteDesk.exe
    echo ========================================
    echo Upload to GitHub Releases. Friends double-click it — no commands.
    echo You still run start.bat on the tunnel PC once.
    echo.
) else (
    echo Build failed.
    exit /b 1
)
pause
