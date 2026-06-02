# host/config.py
# Configurable settings for the host agent

FPS = 18                 # Target frames per second (raise if LAN is fast)
JPEG_QUALITY = 58        # JPEG compression quality (1-95)
STREAM_SCALE = 0.85      # Capture scale 0.5–1.0 (smaller = faster over internet)
MOUSE_MOVE_MIN_MS = 25   # Throttle mouse-move events from viewer
HEARTBEAT_INTERVAL = 5   # Seconds between heartbeat messages
RECONNECT_DELAY = 3      # Seconds to wait before reconnecting
CONFIG_FILE = "host/device_config.json"  # Where device_id is persisted

# Optional friendly label shown in the viewer device list (e.g. "Bilal Windows")
DISPLAY_NAME = ""

# Default relay (your cloudflared tunnel). Peers only need this — no separate server setup.
DEFAULT_SERVER_URL = "wss://pg.bilalellahi.com"
VIEWER_URL = "https://pg.bilalellahi.com"

# Open the control page in a browser when the desk comes online (AnyDesk-style).
AUTO_OPEN_VIEWER = True
