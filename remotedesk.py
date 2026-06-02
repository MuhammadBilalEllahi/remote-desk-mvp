#!/usr/bin/env python3
"""
Remote Desk — desktop app entry (double-click / packaged .exe).

End users: install RemoteDesk.exe (Windows) or RemoteDesk.AppImage (Linux).
No git, venv, or terminal. Connects to your relay at pg.bilalellahi.com by default.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from host.host_agent import main

if __name__ == "__main__":
    main()
