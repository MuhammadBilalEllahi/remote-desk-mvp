#!/usr/bin/env bash
# Remote Desk — run on Linux/Mac (like AnyDesk). Tunnel PC must run start.bat first.

set -euo pipefail
cd "$(dirname "$0")"

if [[ ! -d .venv ]]; then
  echo "Create venv: python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt"
  exit 1
fi
# shellcheck disable=SC1091
source .venv/bin/activate

echo
echo "Starting Remote Desk..."
echo "  Your desk ID appears in the window — share it."
echo "  Enter their ID and Connect to control their PC."
echo

python host/host_agent.py
