# PyInstaller spec — build standalone Remote Desk app (no Python install on target PC)
# Run: packaging\build_windows.bat  (from project root)

import os
from pathlib import Path

block_cipher = None
# SPEC = path to this .spec file (packaging/remotedesk.spec)
root = Path(os.path.dirname(os.path.abspath(SPEC))).resolve().parent

a = Analysis(
    [str(root / "remotedesk.py")],
    pathex=[str(root)],
    binaries=[],
    datas=[
        (str(root / "host" / "config.py"), "host"),
    ],
    hiddenimports=[
        "websockets",
        "websockets.legacy",
        "websockets.legacy.client",
        "PIL",
        "PIL.Image",
        "mss",
        "mss.windows",
        "mss.linux",
        "mss.darwin",
        "pyautogui",
        "pyscreeze",
        "pygetwindow",
        "pymsgbox",
        "mouseinfo",
        "tkinter",
        "asyncio",
        "ssl",
        "certifi",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="RemoteDesk",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=None,
)
