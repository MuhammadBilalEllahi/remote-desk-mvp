#!/usr/bin/env bash
# Build RemoteDesk binary on Ubuntu (for GitHub Releases). Run on Linux only.
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ ! -d .venv ]]; then
  python3 -m venv .venv
fi
# shellcheck disable=SC1091
source .venv/bin/activate
pip install -q -r requirements.txt pyinstaller

pyinstaller packaging/remotedesk.spec --noconfirm --clean

if [[ -f dist/RemoteDesk ]]; then
  chmod +x dist/RemoteDesk
  echo ""
  echo "Built: dist/RemoteDesk"
  echo "Optional: appimagetool to wrap as AppImage for double-click install."
fi
