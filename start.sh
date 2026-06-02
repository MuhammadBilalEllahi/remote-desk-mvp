#!/usr/bin/env bash
# start.sh — Start the Remote Desk server + cloudflared tunnel
# Usage: ./start.sh
# Run this on the machine hosting the server (your main machine)

set -e
cd "$(dirname "$0")"

echo "========================================"
echo "  Remote Desk MVP — Server Startup"
echo "========================================"

# Activate virtual environment
if [ -f ".venv/bin/activate" ]; then
  source .venv/bin/activate
  echo "[OK] Virtual environment activated"
else
  echo "[ERROR] .venv not found. Run: python3 -m venv .venv && pip install -r requirements.txt"
  exit 1
fi

# Check cloudflared is installed
if ! command -v cloudflared &> /dev/null; then
  echo ""
  echo "[ERROR] cloudflared not found."
  echo "  macOS:  brew install cloudflare/cloudflare/cloudflared"
  echo "  Linux:  See https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/"
  exit 1
fi

echo "[OK] cloudflared found: $(cloudflared --version)"
echo ""
echo "Starting FastAPI server on http://localhost:8000 ..."
# Run server in background
python server/main.py &
SERVER_PID=$!
echo "[OK] Server started (PID $SERVER_PID)"

# Wait for server to be ready
sleep 2

echo ""
echo "Starting cloudflared tunnel..."
echo "Public URL: https://pg.bilalellahi.com"
echo ""
cloudflared tunnel --config cloudflared/config.yml run &
TUNNEL_PID=$!
echo "[OK] Tunnel started (PID $TUNNEL_PID)"

echo ""
echo "========================================"
echo "  Server  : http://localhost:8000"
echo "  Public  : https://pg.bilalellahi.com"
echo "========================================"
echo ""
echo "Press Ctrl+C to stop both processes."

# Trap Ctrl+C and kill both processes
trap "echo ''; echo 'Stopping...'; kill $SERVER_PID $TUNNEL_PID 2>/dev/null; exit 0" INT TERM

# Wait for either process to exit
wait $SERVER_PID $TUNNEL_PID
