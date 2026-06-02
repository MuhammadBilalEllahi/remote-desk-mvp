#!/usr/bin/env bash
# Remote Desk — run on Linux/Mac. Tunnel PC must run start.bat first.

set -euo pipefail
cd "$(dirname "$0")"

if [[ ! -d .venv ]]; then
  echo "Create venv first:"
  echo "  python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt"
  exit 1
fi
# shellcheck disable=SC1091
source .venv/bin/activate

SERVER="${REMOTE_DESK_SERVER:-wss://pg.bilalellahi.com}"

if [[ -z "${DISPLAY:-}" ]]; then
  echo ""
  echo "NOTE: No graphical display (SSH?). Running in CONSOLE mode."
  echo "      Your desk ID prints below. Approve connections with y/n in this terminal."
  echo ""
fi

echo ""
echo "Starting Remote Desk..."
echo "  Server: ${SERVER}"
echo "  Your desk ID prints below — share it with the other person."
echo "  They must run RemoteDesk too, not only the website."
echo ""

python host/host_agent.py --server "$SERVER" "$@"
