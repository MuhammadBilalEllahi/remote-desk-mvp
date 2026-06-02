#!/usr/bin/env bash
# start-host.sh — Expose THIS machine as a peer (coordinator runs elsewhere)

set -euo pipefail
cd "$(dirname "$0")"

if [[ ! -d .venv ]]; then
  echo "[ERROR] .venv not found. Run: python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt"
  exit 1
fi

# shellcheck disable=SC1091
source .venv/bin/activate

read -r -p "Display name for this PC (e.g. Friend Ubuntu): " HOST_NAME
HOST_NAME="${HOST_NAME:-$(hostname)}"

SERVER="${REMOTE_DESK_SERVER:-wss://pg.bilalellahi.com}"

echo
echo "Connecting host agent to ${SERVER} ..."
echo "Keep this terminal open. Use the viewer URL printed after Registered."
echo

python host/host_agent.py --server "$SERVER" --name "$HOST_NAME"
