# Remote Desk MVP

A personal remote desktop tool — LAN **and** internet-accessible via your cloudflared tunnel at `pg.bilalellahi.com`.  
Works on **Windows**, **Linux (X11)**, and **macOS**.

```
[Browser / Host Agent]  ←──wss://pg.bilalellahi.com──→  [cloudflared]  →  [FastAPI :8000]
```

---

## Quick URLs

| | |
|---|---|
| **Public viewer** | https://pg.bilalellahi.com |
| **Host agent (public)** | `--server wss://pg.bilalellahi.com` |
| **Host agent (LAN)** | `--server ws://SERVER_LAN_IP:8000` |

---

## Use it like AnyDesk

### For you (tunnel owner — one PC only)

1. Run **`start.bat`** once (keeps `https://pg.bilalellahi.com` online).
2. Run **`RemoteDesk.exe`** (or `RemoteDesk.bat` while developing).

### For everyone else (Ubuntu, Mac, friends)

**They do not clone GitHub or run terminal commands.**

1. You send them **`RemoteDesk.exe`** (Windows) or **`RemoteDesk`** (Linux) from [GitHub Releases](https://github.com/YOUR_USER/remote-desk-mvp/releases) — or build it once (below) and share the file on chat/USB.
2. They **double-click** the app → yellow **desk ID** appears.
3. To control you: they enter **your ID** in the app → **Connect** → you click **Allow**.

| Role | What they install | Commands? |
|------|-------------------|-----------|
| **You** | `start.bat` + `RemoteDesk.exe` | Only on your tunnel PC |
| **Friend** | `RemoteDesk.exe` / Linux binary only | **None** — like AnyDesk |

- Opening **only** the website does **not** put their PC online — they need the **app**.
- **One direction at a time** — disconnect, then connect the other way.

### Build the app once (you, developer)

**Windows installer file for friends:**
```bat
packaging\build_windows.bat
```
→ `dist\RemoteDesk.exe` — upload to GitHub Releases or send directly.

**Automated builds:** push a tag `v1.0.0` — GitHub Actions builds Windows + Linux binaries (see `.github/workflows/release.yml`).

---

## Developer setup (optional — not for end users)

---

## Requirements

- Python 3.9+
- `cloudflared` (only on the server machine)
- macOS: Python from python.org or Homebrew (has tkinter); system Python lacks it

---

## 1. Install dependencies (all machines)

**macOS / Linux:**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

**Windows:**
```bat
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

**Linux extra packages** (if pyautogui fails):
```bash
sudo apt install python3-tk python3-dev scrot xdotool
```

**macOS extra** (if tkinter is missing):
```bash
brew install python-tk
# or install Python from https://python.org which includes tkinter
```

---

## 2. Set up cloudflared (server machine only)

### A. Install cloudflared

**macOS:**
```bash
brew install cloudflare/cloudflare/cloudflared
```

**Linux (Debian/Ubuntu):**
```bash
curl -L https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64.deb -o cloudflared.deb
sudo dpkg -i cloudflared.deb
```

**Windows:** Download `cloudflared.exe` from  
https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/  
Put it in a folder that's in your PATH.

### B. Log in to Cloudflare
```bash
cloudflared tunnel login
# Opens browser → authorize your domain
```

### C. Create the tunnel
```bash
cloudflared tunnel create remote-desk
# Note the Tunnel ID (UUID) printed — you need it next
```

### D. Route DNS to the tunnel
```bash
cloudflared tunnel route dns remote-desk pg.bilalellahi.com
```

### E. Update cloudflared/config.yml
Open `cloudflared/config.yml` and replace `<TUNNEL_ID>` with the UUID from step C:
```yaml
tunnel: abc12345-xxxx-xxxx-xxxx-xxxxxxxxxxxx
credentials-file: ~/.cloudflared/abc12345-xxxx-xxxx-xxxx-xxxxxxxxxxxx.json
```

---

## 3. Start the server

### Option A — One command (macOS/Linux)
```bash
chmod +x start.sh
./start.sh
```

### Option B — One command (Windows)
```bat
start.bat
```

### Option C — Manual (any OS)

Terminal 1 — FastAPI server:
```bash
source .venv/bin/activate       # or .venv\Scripts\activate on Windows
python server/main.py
```

Terminal 2 — cloudflared tunnel:
```bash
cloudflared tunnel --config cloudflared/config.yml run
```

---

## 4. Start a host agent

### Connect via the public internet (from anywhere):
```bash
# macOS / Linux
source .venv/bin/activate
python host/host_agent.py --server wss://pg.bilalellahi.com

# Windows
.venv\Scripts\activate
python host\host_agent.py --server wss://pg.bilalellahi.com
```

### Connect via LAN (faster, lower latency):
```bash
python host/host_agent.py --server ws://192.168.1.100:8000
```

---

## 5. Open the viewer

| Method | URL |
|---|---|
| Public (internet) | https://pg.bilalellahi.com |
| LAN | http://SERVER_LAN_IP:8000 |

---

## macOS Setup Notes

macOS requires two permissions — grant them in  
**System Settings → Privacy & Security**:

| Permission | Required for |
|---|---|
| **Screen Recording** | Capturing your screen to stream |
| **Accessibility** | Moving the mouse and typing |

**How to grant:**
1. Open System Settings → Privacy & Security → Screen Recording
2. Click `+` → navigate to `/usr/bin/python3` or your terminal app (Terminal, iTerm2)
3. Repeat for Accessibility
4. Restart the host agent

The first time the host agent runs, macOS will show a permission prompt automatically.

**tkinter on macOS:**  
If you get `No module named tkinter`, install Python from https://python.org  
(the Homebrew version also works: `brew install python-tk@3.12`)

---

## Configuration

Edit `host/config.py`:

| Setting | Default | Notes |
|---|---|---|
| `FPS` | `8` | 5–10 is good over internet, 10–15 for LAN |
| `JPEG_QUALITY` | `50` | Lower = smaller frames, faster over internet |
| `HEARTBEAT_INTERVAL` | `5` | Keep-alive ping interval |
| `RECONNECT_DELAY` | `3` | Seconds before reconnect after disconnect |

For internet use, consider lowering FPS to 5 and quality to 40 for smoother experience.

---

## Testing

1. Start server + cloudflared on the coordinator PC (`start.bat`)
2. Start host agent on **each** peer machine (Windows, Ubuntu, Mac):
   `python host/host_agent.py --server wss://pg.bilalellahi.com --name "My Label"`
3. Open the viewer URL on the machine that will control the other (use `/?mine=YOUR_DEVICE_ID` on your own PC — printed by the host agent)
4. Both peers should appear in the sidebar → Connect to the **other** person → approve on their PC
5. Disconnect, then reverse roles to test Linux → Windows (or Mac)

---

## Troubleshooting

**"Cannot connect to server"**  
→ Check cloudflared tunnel is running: `cloudflared tunnel info remote-desk`  
→ DNS may take a few minutes to propagate the first time

**"Tunnel not found" or 404**  
→ Make sure the tunnel ID in `config.yml` matches what `cloudflared tunnel list` shows

**macOS: Screen is black / capture fails**  
→ Grant Screen Recording permission (System Settings → Privacy & Security → Screen Recording)  
→ Add your terminal app or python binary to the allowed list  
→ Restart the host agent after granting

**macOS: Mouse/keyboard not working**  
→ Grant Accessibility permission (System Settings → Privacy & Security → Accessibility)  
→ You may need to add Terminal, iTerm2, or the Python binary explicitly

**macOS: "No module named tkinter"**  
→ `brew install python-tk` or reinstall Python from python.org

**Linux: Black screen**  
→ `echo $XDG_SESSION_TYPE` — must be `x11`, not `wayland`  
→ Log out and choose "GNOME on Xorg" at login screen

**WebSocket disconnects frequently**  
→ cloudflared has a default idle timeout; the server sends WS pings every 20s to keep alive  
→ If still dropping, increase `ws_ping_interval` in `server/main.py`

**pyautogui FailSafeException**  
→ Mouse moved to top-left corner (intentional safety feature)  
→ Simply move the mouse away from the corner and retry

---

## Limitations (MVP)

- 1 active session per host at a time
- No end-to-end encryption (traffic is encrypted by cloudflare TLS, but not additionally)
- No authentication beyond manual host approval
- No audio, file transfer, or clipboard sync
- Wayland not supported
