# host/host_agent.py
# Remote Desk MVP - Host Agent
# Works on Windows, Linux (X11), and macOS.
# Connects to the server via ws:// (LAN) or wss:// (cloudflared / public URL).

import argparse
import asyncio
import base64
import io
import json
import os
import platform
import ssl
import sys
import threading
import time
import traceback
import uuid
import webbrowser
from pathlib import Path
from typing import Optional

# ---------------------------------------------------------------------------
# Tkinter UI — available on Windows, Linux, macOS (with Python.org build or
# 'brew install python-tk')
# ---------------------------------------------------------------------------
import tkinter as tk
from tkinter import messagebox

# ---------------------------------------------------------------------------
# Screen capture — mss works on Windows, Linux/X11, macOS
# ---------------------------------------------------------------------------
try:
    import mss
    MSS_AVAILABLE = True
except ImportError:
    MSS_AVAILABLE = False
    print("[WARN] mss not installed. Screen capture unavailable.")

# ---------------------------------------------------------------------------
# Image processing
# ---------------------------------------------------------------------------
try:
    from PIL import Image
    PIL_AVAILABLE = True
except ImportError:
    PIL_AVAILABLE = False
    print("[WARN] Pillow not installed. Frame encoding unavailable.")

# ---------------------------------------------------------------------------
# Input injection
# On macOS, pyautogui requires Accessibility permission in System Settings →
# Privacy & Security → Accessibility → add your terminal app.
# ---------------------------------------------------------------------------
try:
    import pyautogui
    pyautogui.FAILSAFE = True
    # macOS: pyautogui needs this to not pause between every call
    pyautogui.PAUSE = 0
    PYAUTOGUI_AVAILABLE = True
except Exception as e:
    PYAUTOGUI_AVAILABLE = False
    print(f"[WARN] pyautogui not available: {e}. Input injection disabled.")

import websockets
import websockets.exceptions

# Load sibling config
sys.path.insert(0, str(Path(__file__).parent))
import config as cfg
from paths import config_path as _config_path

PLATFORM = platform.system()  # "Darwin" | "Windows" | "Linux"


def format_connect_error(exc: BaseException) -> str:
    """Readable error (websockets on Windows often yields an empty str())."""
    name = type(exc).__name__
    msg = str(exc).strip()
    extra = getattr(exc, "status_code", None)
    if extra is not None:
        return f"{name} HTTP {extra}" + (f": {msg}" if msg else "")
    if msg:
        return f"{name}: {msg}"
    return f"{name} (no message — is start.bat + cloudflared running?)"


def use_windows_selector_event_loop():
    """Tkinter + asyncio + websockets on Windows needs SelectorEventLoop."""
    if PLATFORM == "Windows":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

# ---------------------------------------------------------------------------
# Device ID persistence
# ---------------------------------------------------------------------------
CONFIG_PATH = _config_path()


def load_device_config() -> dict:
    if CONFIG_PATH.exists():
        try:
            return json.loads(CONFIG_PATH.read_text())
        except Exception:
            pass
    return {}


def save_device_config(data: dict) -> None:
    CONFIG_PATH.write_text(json.dumps(data, indent=2))


def sanitize_desk_id(raw) -> str:
    """Desk IDs are exactly 8 characters. Tunnel UUIDs are not valid desk IDs."""
    if raw is None:
        return ""
    s = str(raw).strip().lower().replace(" ", "")
    if not s or s == "null" or s == "none":
        return ""
    if "-" in s:
        s = s.split("-")[0]
    return s[:8]


def is_tunnel_uuid(raw: str) -> bool:
    s = str(raw).strip()
    return "-" in s and len(s) > 12 and s.count("-") >= 4


def load_or_create_device_id() -> str:
    data = load_device_config()
    stored = data.get("device_id")
    if stored is not None and str(stored).strip():
        stored = str(stored).strip()
    else:
        stored = ""
    if stored:
        clean = sanitize_desk_id(stored)
        if len(clean) < 4:
            clean = ""
        if is_tunnel_uuid(stored) or stored != clean:
            print(
                f"[HOST] Invalid desk ID in config ({stored!r}). "
                f"Cloudflare tunnel IDs are not desk IDs."
            )
            if clean and len(clean) == 8:
                print(f"[HOST] Using first 8 characters as desk ID: {clean}")
            else:
                clean = str(uuid.uuid4())[:8]
                print(f"[HOST] Generated new desk ID: {clean}")
            data["device_id"] = clean
            save_device_config(data)
            return clean
        return clean
    device_id = str(uuid.uuid4())[:8]
    data["device_id"] = device_id
    save_device_config(data)
    return device_id


def load_or_set_display_name(cli_name: Optional[str]) -> str:
    data = load_device_config()
    if cli_name:
        data["display_name"] = cli_name.strip()
        save_device_config(data)
        return data["display_name"]
    if data.get("display_name"):
        return str(data["display_name"]).strip()
    if getattr(cfg, "DISPLAY_NAME", ""):
        return str(cfg.DISPLAY_NAME).strip()
    return platform.node()


def platform_label() -> str:
    if PLATFORM == "Darwin":
        return "macOS"
    return PLATFORM


# ---------------------------------------------------------------------------
# macOS: request Screen Recording permission (shows system prompt on first run)
# ---------------------------------------------------------------------------
def request_macos_permissions():
    if PLATFORM != "Darwin":
        return
    print("[macOS] Checking Screen Recording permission...")
    try:
        # This import only works on macOS with PyObjC; skip gracefully if absent
        import Quartz
        # CGWindowListCreateImage triggers the Screen Recording permission prompt
        Quartz.CGWindowListCreateImage(
            Quartz.CGRectNull,
            Quartz.kCGWindowListOptionOnScreenOnly,
            Quartz.kCGNullWindowID,
            Quartz.kCGWindowImageDefault,
        )
        print("[macOS] Screen Recording permission OK.")
    except ImportError:
        # PyObjC not installed — mss will still raise a clear error if blocked
        print("[macOS] PyObjC not available — mss will request permission on first capture.")
    except Exception as e:
        print(f"[macOS] Permission check: {e}")


# ---------------------------------------------------------------------------
# Screen Capture Service
# ---------------------------------------------------------------------------
class ScreenCaptureService:
    def __init__(self):
        self._sct = None

    def get_screen_size(self):
        if MSS_AVAILABLE:
            try:
                with mss.mss() as sct:
                    mon = sct.monitors[1]
                    return mon["width"], mon["height"]
            except Exception as e:
                print(f"[WARN] Could not read screen size: {e}")
        return 1920, 1080

    def capture_frame(self, quality: int = cfg.JPEG_QUALITY) -> Optional[tuple]:
        """Capture screen → (base64 JPEG, width, height) or None on failure."""
        if not MSS_AVAILABLE or not PIL_AVAILABLE:
            return None
        try:
            if self._sct is None:
                self._sct = mss.mss()
            monitor = self._sct.monitors[1]
            screenshot = self._sct.grab(monitor)
            # mss returns BGRA bytes; convert to RGB for JPEG
            img = Image.frombytes("RGB", screenshot.size, screenshot.bgra, "raw", "BGRX")
            scale = float(getattr(cfg, "STREAM_SCALE", 1.0) or 1.0)
            if 0.25 <= scale < 1.0:
                nw = max(1, int(img.width * scale))
                nh = max(1, int(img.height * scale))
                img = img.resize((nw, nh), Image.Resampling.BILINEAR)
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=quality, optimize=False)
            b64 = base64.b64encode(buf.getvalue()).decode("utf-8")
            return b64, img.width, img.height
        except Exception as e:
            print(f"[ERROR] Screen capture failed: {e}")
            if PLATFORM == "Darwin":
                print("[macOS] Make sure Screen Recording permission is granted in:")
                print("        System Settings → Privacy & Security → Screen Recording")
            elif PLATFORM == "Linux":
                print("[Linux] If on Wayland, switch to an X11 session.")
            return None

    def cleanup(self):
        if self._sct:
            try:
                self._sct.close()
            except Exception:
                pass
            self._sct = None


# ---------------------------------------------------------------------------
# Input Controller
# ---------------------------------------------------------------------------
class InputController:
    def __init__(self, screen_width: int, screen_height: int):
        self.screen_width = screen_width
        self.screen_height = screen_height

    def handle_event(self, event: dict):
        if not PYAUTOGUI_AVAILABLE:
            return
        try:
            etype = event.get("event_type")
            nx = event.get("x", 0.0)
            ny = event.get("y", 0.0)
            px = int(nx * self.screen_width)
            py = int(ny * self.screen_height)

            if etype == "mouse_move":
                pyautogui.moveTo(px, py, duration=0)
            elif etype == "mouse_click":
                btn = event.get("button", "left")
                pyautogui.click(px, py, button=btn)
            elif etype == "mouse_down":
                btn = event.get("button", "left")
                pyautogui.mouseDown(px, py, button=btn)
            elif etype == "mouse_up":
                btn = event.get("button", "left")
                pyautogui.mouseUp(px, py, button=btn)
            elif etype == "scroll":
                dy = event.get("dy", 0)
                pyautogui.scroll(int(dy), x=px, y=py)
            elif etype == "key_down":
                key = event.get("key", "")
                if key:
                    pyautogui.keyDown(key)
            elif etype == "key_up":
                key = event.get("key", "")
                if key:
                    pyautogui.keyUp(key)
            elif etype == "hotkey":
                keys = event.get("keys") or []
                if keys:
                    pyautogui.hotkey(*keys)
            elif etype == "text":
                text = event.get("text", "")
                if text:
                    pyautogui.write(text, interval=0)
        except pyautogui.FailSafeException:
            print("[WARN] pyautogui FailSafe triggered (mouse in corner). Move mouse away.")
        except Exception as e:
            print(f"[WARN] Input injection error ({event.get('event_type')}): {e}")
            if PLATFORM == "Darwin":
                print("[macOS] Make sure Accessibility permission is granted in:")
                print("        System Settings → Privacy & Security → Accessibility")


# ---------------------------------------------------------------------------
# Tkinter UI
# ---------------------------------------------------------------------------
class HostUI:
    """AnyDesk-style desk window: your ID, connect to remote ID, session approval."""

    def __init__(self):
        self._root = None
        self._status_win = None
        self._stop_callback = None
        self._thread = None
        self._queue = []
        self._lock = threading.Lock()
        self._device_id = ""
        self._display_name = ""
        self._viewer_base = "http://localhost:8000"
        self._id_value_label = None
        self._status_line = None
        self._remote_entry = None
        self._online_ids_label = None
        self._approval_win = None
        self._scroll_canvas = None
        self._online_frame = None
        self._approval_callback = None
        self._browser_opened = False
        self._headless = False
        self._tk_ready = threading.Event()

    def setup_desk(self, device_id: str, display_name: str, viewer_base: str):
        self._device_id = device_id
        self._display_name = display_name
        self._viewer_base = viewer_base.rstrip("/")

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _use_headless(self, reason: str):
        self._headless = True
        desk = sanitize_desk_id(self._device_id)
        print(f"[UI] {reason}")
        print(f"[UI] CONSOLE MODE — your desk ID: {desk}")
        print(f"[UI] Share that ID. Approve connections by typing y or n in this terminal.")
        self._tk_ready.set()

    def _run(self):
        if PLATFORM == "Linux" and not os.environ.get("DISPLAY"):
            self._use_headless("No DISPLAY (SSH/headless).")
            return
        try:
            self._root = tk.Tk()
        except Exception as e:
            self._use_headless(f"Cannot open window ({e}).")
            return
        self._root.title("Remote Desk")
        self._root.geometry("460x520")
        self._root.minsize(380, 320)
        self._root.resizable(True, True)
        if PLATFORM == "Darwin":
            try:
                self._root.createcommand("tk::mac::Quit", self._root.quit)
            except Exception:
                pass
        self._build_main_window()
        self._tk_ready.set()
        self._process_queue()
        self._root.mainloop()

    def _center_window(self, win: tk.Toplevel, width: int, height: int):
        win.update_idletasks()
        sw = win.winfo_screenwidth()
        sh = win.winfo_screenheight()
        x = max(0, (sw - width) // 2)
        y = max(0, (sh - height) // 2)
        win.geometry(f"{width}x{height}+{x}+{y}")

    def _build_main_window(self):
        self._scroll_canvas = tk.Canvas(self._root, highlightthickness=0)
        scrollbar = tk.Scrollbar(self._root, orient="vertical", command=self._scroll_canvas.yview)
        body = tk.Frame(self._scroll_canvas)
        body.bind(
            "<Configure>",
            lambda e: self._scroll_canvas.configure(scrollregion=self._scroll_canvas.bbox("all")),
        )
        self._scroll_canvas.create_window((0, 0), window=body, anchor="nw")
        self._scroll_canvas.configure(yscrollcommand=scrollbar.set)
        self._scroll_canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        def _on_mousewheel(event):
            self._scroll_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

        self._scroll_canvas.bind("<MouseWheel>", _on_mousewheel)

        pad = {"padx": 16, "pady": 4}
        tk.Label(
            body,
            text="Like AnyDesk — install the app, share your ID, approve connections.",
            font=("Helvetica", 10),
            fg="#0a7a52",
            wraplength=400,
        ).pack(anchor="w", **pad)
        tk.Label(
            body,
            text="Your desk ID (8 characters — NOT the Cloudflare tunnel UUID)",
            font=("Helvetica", 10),
            fg="#333",
        ).pack(anchor="w", **pad)

        id_frame = tk.Frame(body)
        id_frame.pack(fill="x", padx=16, pady=(0, 4))
        display_id = sanitize_desk_id(self._device_id) or "…"
        self._id_value_label = tk.Label(
            id_frame,
            text=display_id,
            font=("Consolas", 28, "bold"),
            fg="#000000",
            bg="#FFEB3B",
            padx=12,
            pady=6,
        )
        self._id_value_label.pack(side="left")
        tk.Button(
            id_frame,
            text="Copy",
            command=self._copy_my_id,
            font=("Helvetica", 10),
        ).pack(side="left", padx=8)

        tk.Label(
            body,
            text="Give this ID to anyone who should control THIS computer.",
            font=("Helvetica", 9),
            fg="#888",
            wraplength=400,
        ).pack(anchor="w", padx=16)

        self._status_line = tk.Label(
            body,
            text="Connecting to relay…",
            font=("Helvetica", 10, "bold"),
            fg="#c60",
        )
        self._status_line.pack(anchor="w", padx=16, pady=(12, 8))

        tk.Label(
            body,
            text="If someone connects TO you: a separate popup opens — click ALLOW there (not in the browser).",
            font=("Helvetica", 9, "bold"),
            fg="#a00",
            wraplength=400,
        ).pack(anchor="w", padx=16, pady=(0, 6))

        tk.Frame(body, height=1, bg="#ddd").pack(fill="x", padx=16, pady=8)

        tk.Label(
            body,
            text="Control another computer — enter their desk ID:",
            font=("Helvetica", 10),
            fg="#444",
        ).pack(anchor="w", padx=16)

        row = tk.Frame(body)
        row.pack(fill="x", padx=16, pady=8)
        self._remote_entry = tk.Entry(row, font=("Consolas", 14), width=16)
        self._remote_entry.pack(side="left", ipady=4)
        self._remote_entry.bind("<Return>", lambda e: self._connect_to_remote())
        tk.Button(
            row,
            text="Connect",
            font=("Helvetica", 11, "bold"),
            bg="#0a7a52",
            fg="white",
            padx=12,
            command=self._connect_to_remote,
        ).pack(side="left", padx=8)

        tk.Label(
            body,
            text="Opens your browser to view and control the remote screen.\n"
            "They must run Remote Desk on their PC and share their ID with you.",
            font=("Helvetica", 9),
            fg="#888",
            justify="left",
            wraplength=400,
        ).pack(anchor="w", padx=16, pady=4)

        tk.Button(
            body,
            text="Open control page (this PC)",
            font=("Helvetica", 9),
            command=self._open_my_viewer,
        ).pack(pady=(8, 4))

        self._online_frame = tk.LabelFrame(
            body,
            text="Online desk IDs on relay",
            font=("Helvetica", 9, "bold"),
            padx=12,
            pady=8,
        )
        self._online_frame.pack(fill="x", padx=16, pady=(4, 16))
        online_frame = self._online_frame
        self._online_ids_label = tk.Label(
            online_frame,
            text="Waiting for relay…",
            font=("Consolas", 10),
            fg="#333",
            justify="left",
            anchor="nw",
            wraplength=380,
        )
        self._online_ids_label.pack(fill="both", anchor="w")

    def update_online_desks(self, desks: list, my_device_id: str):
        def update():
            if not self._online_ids_label:
                return
            if not desks:
                self._online_ids_label.config(text="No desks online yet.")
                return
            lines = []
            for d in desks:
                did = sanitize_desk_id(d.get("device_id", ""))
                if len(did) < 4:
                    continue
                name = d.get("name", "")
                plat = d.get("platform", "")
                busy = " [busy]" if d.get("busy") else ""
                you = "  ← YOU" if sanitize_desk_id(my_device_id) == did else ""
                lines.append(f"{did}   {name} ({plat}){busy}{you}")
            self._online_ids_label.config(text="\n".join(lines))

        self._enqueue(update)

    def _copy_my_id(self):
        desk_id = sanitize_desk_id(self._device_id)
        self._root.clipboard_clear()
        self._root.clipboard_append(desk_id)
        self._root.update()
        self.set_status(f"Copied desk ID: {desk_id}")

    def _open_my_viewer(self):
        did = sanitize_desk_id(self._device_id)
        if len(did) >= 4:
            webbrowser.open(f"{self._viewer_base}/?mine={did}")

    @staticmethod
    def _normalize_remote_id(raw: str) -> str:
        s = raw.strip().lower()
        if "-" in s:
            s = s.split("-")[0]
        return s[:8]

    def _connect_to_remote(self):
        remote = self._normalize_remote_id(self._remote_entry.get() if self._remote_entry else "")
        if not remote:
            messagebox.showwarning("Remote Desk", "Enter the other person's desk ID.")
            return
        if remote == self._device_id:
            messagebox.showwarning("Remote Desk", "That is your own ID. Enter the other computer's ID.")
            return
        raw = (self._remote_entry.get() if self._remote_entry else "").strip()
        if "-" in raw and len(raw) > 12:
            messagebox.showwarning(
                "Remote Desk",
                "That looks like a Cloudflare tunnel UUID.\n\n"
                "Desk IDs are 8 characters shown in the other person's Remote Desk window "
                "(e.g. cadafee8), not the tunnel ID in cloudflared config.",
            )
            return
        mine = sanitize_desk_id(self._device_id)
        url = f"{self._viewer_base}/connect/{remote}?mine={mine}"
        webbrowser.open(url)

    def set_status(self, text: str, color: str = "#333"):
        def update():
            if self._status_line:
                self._status_line.config(text=text, fg=color)
        self._enqueue(update)

    def set_online(self):
        self.set_status(f"Online — ready  ({self._display_name})", "#0a7a52")

    def set_offline(self):
        self.set_status("Offline — reconnecting…", "#c60")

    def set_in_session(self):
        self.set_status("Session active — your screen is shared", "#c00")

    def maybe_open_viewer_once(self):
        if self._browser_opened:
            return
        self._browser_opened = True

        def open_it():
            if getattr(cfg, "AUTO_OPEN_VIEWER", True):
                did = sanitize_desk_id(self._device_id)
                if len(did) >= 4:
                    webbrowser.open(f"{self._viewer_base}/?mine={did}")
        self._enqueue(open_it)

    def _process_queue(self):
        with self._lock:
            tasks = list(self._queue)
            self._queue.clear()
        for task in tasks:
            try:
                task()
            except Exception as e:
                print(f"[UI] Task error: {e}")
        if self._root:
            self._root.after(100, self._process_queue)

    def _enqueue(self, fn):
        with self._lock:
            self._queue.append(fn)

    def _close_approval_window(self):
        if self._approval_win:
            try:
                self._approval_win.grab_release()
            except Exception:
                pass
            try:
                self._approval_win.destroy()
            except Exception:
                pass
            self._approval_win = None

    def _finish_approval(self, approved: bool):
        cb = self._approval_callback
        self._approval_callback = None
        self._close_approval_window()
        if cb:
            cb(approved)

    def show_approval_prompt(self, session_info: dict, callback):
        """Separate centered popup — always visible (not clipped by main window)."""
        self._approval_callback = callback

        if self._headless:
            def console_approve():
                sid = (session_info.get("session_id") or "?")[:8]
                desk = sanitize_desk_id(self._device_id)
                print("")
                print("=" * 50)
                print(f"INCOMING CONNECTION to desk {desk} (session {sid})")
                try:
                    ans = input("Allow remote control? [y/N]: ").strip().lower()
                except EOFError:
                    ans = "n"
                print("=" * 50)
                callback(ans in ("y", "yes"))
            threading.Thread(target=console_approve, daemon=True).start()
            return

        def show():
            if not self._root:
                callback(False)
                return
            sid = (session_info.get("session_id") or "?")[:8]
            desk = sanitize_desk_id(self._device_id)

            self._close_approval_window()
            win = tk.Toplevel(self._root)
            self._approval_win = win
            win.title("Remote Desk — Allow connection?")
            win.configure(bg="#ffe8e8")
            win.resizable(True, True)
            win.minsize(420, 240)

            tk.Label(
                win,
                text="Someone wants to control this PC",
                font=("Helvetica", 16, "bold"),
                fg="#900",
                bg="#ffe8e8",
            ).pack(pady=(20, 8))
            tk.Label(
                win,
                text=f"Desk ID: {desk}\nSession: {sid}\n\nClick ALLOW to share your screen,\nor DENY to reject.",
                font=("Helvetica", 11),
                fg="#222",
                bg="#ffe8e8",
                justify="center",
            ).pack(pady=(0, 16))

            btn_row = tk.Frame(win, bg="#ffe8e8")
            btn_row.pack(pady=(0, 20))

            tk.Button(
                btn_row,
                text="  ALLOW  ",
                font=("Helvetica", 14, "bold"),
                bg="#0a7a52",
                fg="white",
                padx=24,
                pady=12,
                command=lambda: self._finish_approval(True),
            ).pack(side="left", padx=16)

            tk.Button(
                btn_row,
                text="  DENY  ",
                font=("Helvetica", 14, "bold"),
                bg="#cc0000",
                fg="white",
                padx=24,
                pady=12,
                command=lambda: self._finish_approval(False),
            ).pack(side="left", padx=16)

            win.protocol("WM_DELETE_WINDOW", lambda: self._finish_approval(False))

            self._center_window(win, 480, 280)
            try:
                win.attributes("-topmost", True)
                win.lift()
                win.focus_force()
                win.grab_set()
                self._root.bell()
                self._root.lift()
            except Exception as e:
                print(f"[UI] Approval window focus: {e}")

            self.set_status("ALLOW / DENY popup is open — check center of screen", "#c00")
            print("[HOST] >>> Approval popup opened — click ALLOW or DENY <<<")

        self._enqueue(show)

    def ask_approval(self, session_info: dict, callback):
        self.show_approval_prompt(session_info, callback)

    def notify_incoming_request(self):
        self.set_status("Incoming connection — ALLOW/DENY popup should appear", "#c00")

    def show_session_active(self, stop_callback):
        self._stop_callback = stop_callback

        def show():
            if self._status_win and tk.Toplevel.winfo_exists(self._status_win):
                return
            win = tk.Toplevel(self._root)
            self._status_win = win
            win.title("Remote Session Active")
            win.geometry("340x130")
            win.resizable(False, False)
            win.attributes("-topmost", True)
            win.protocol("WM_DELETE_WINDOW", lambda: None)  # Block window close

            tk.Label(
                win,
                text="🔴  Remote session is ACTIVE",
                font=("Helvetica", 13, "bold"),
                fg="red",
                pady=10,
            ).pack(fill="x")

            tk.Label(
                win,
                text="Your screen is being viewed and controlled.",
                font=("Helvetica", 9),
                fg="#555",
            ).pack()

            tk.Button(
                win,
                text="⏹  Stop Session",
                font=("Helvetica", 11, "bold"),
                bg="#cc0000",
                fg="white",
                pady=6,
                command=self._on_stop_clicked,
            ).pack(pady=14, ipadx=20)

        self._enqueue(show)

    def _on_stop_clicked(self):
        self.hide_session_active()
        if self._stop_callback:
            threading.Thread(target=self._stop_callback, daemon=True).start()

    def hide_session_active(self):
        def hide():
            if self._status_win:
                try:
                    self._status_win.destroy()
                except Exception:
                    pass
                self._status_win = None
        self._enqueue(hide)


# ---------------------------------------------------------------------------
# Host Agent
# ---------------------------------------------------------------------------
class HostAgent:
    def __init__(self, server_url: str, display_name: str = ""):
        self.server_url = server_url.rstrip("/")
        self.device_id = load_or_create_device_id()
        self.display_name = load_or_set_display_name(display_name or None)
        self.platform_name = platform_label()
        self.capture = ScreenCaptureService()
        self.screen_width, self.screen_height = self.capture.get_screen_size()
        self.input_ctrl = InputController(self.screen_width, self.screen_height)
        self.ui = HostUI()
        viewer_base = self.server_url.replace("wss://", "https://").replace("ws://", "http://")
        if getattr(cfg, "VIEWER_URL", ""):
            viewer_base = str(cfg.VIEWER_URL).rstrip("/")
        self.ui.setup_desk(self.device_id, self.display_name, viewer_base)

        self._ws = None
        self._streaming = False
        self._current_session_id: Optional[str] = None
        self._current_viewer_id: Optional[str] = None
        self._stream_task = None
        self._poll_desks_task = None

        print(f"[HOST] DESK ID (8 chars, share this): {sanitize_desk_id(self.device_id)}")
        print(f"[HOST] (Not your Cloudflare tunnel UUID from cloudflared config)")
        print(f"[HOST] Name       : {self.display_name}")
        print(f"[HOST] Platform   : {self.platform_name}")
        print(f"[HOST] Screen     : {self.screen_width}x{self.screen_height}")
        print(f"[HOST] Server URL : {self.server_url}")
        print(f"[HOST] pyautogui  : {'available' if PYAUTOGUI_AVAILABLE else 'NOT available'}")
        print(f"[HOST] mss        : {'available' if MSS_AVAILABLE else 'NOT available'}")

        # Platform-specific warnings
        if PLATFORM == "Darwin":
            print("[macOS] Required permissions (grant in System Settings → Privacy & Security):")
            print("        ✦ Screen Recording  — for screen capture")
            print("        ✦ Accessibility     — for mouse/keyboard control")
            request_macos_permissions()
        elif PLATFORM == "Linux":
            session_type = os.environ.get("XDG_SESSION_TYPE", "").lower()
            if session_type == "wayland":
                print("[WARN] Wayland detected. Screen capture / input may not work.")
                print("[WARN] Log out and choose an X11 session.")

    def _build_ssl_context(self) -> Optional[ssl.SSLContext]:
        """Return an SSL context for wss:// connections (uses system CA store)."""
        if self.server_url.startswith("wss://"):
            ctx = ssl.create_default_context()
            return ctx
        return None

    def _ws_url(self) -> str:
        return f"{self.server_url}/ws/host/{self.device_id}"

    def _maybe_switch_to_local_server(self) -> bool:
        """If relay is down but FastAPI runs on this PC, use ws://127.0.0.1:8000."""
        if "127.0.0.1" in self.server_url or "localhost" in self.server_url:
            return False
        try:
            import urllib.request

            urllib.request.urlopen("http://127.0.0.1:8000/health", timeout=2)
        except Exception:
            return False
        print("[HOST] Relay unreachable — using local server ws://127.0.0.1:8000")
        print("[HOST] (Ubuntu still uses https://pg.bilalellahi.com if cloudflared is up)")
        self.server_url = "ws://127.0.0.1:8000"
        viewer_base = "http://127.0.0.1:8000"
        if getattr(cfg, "VIEWER_URL", ""):
            viewer_base = str(cfg.VIEWER_URL).rstrip("/")
        self.ui.setup_desk(self.device_id, self.display_name, viewer_base)
        return True

    async def connect_and_run(self):
        self.ui.start()
        await asyncio.sleep(0.8)
        if not self.ui._tk_ready.wait(timeout=3.0) and not self.ui._headless:
            print("[HOST] UI slow to start — continuing anyway.")
        desk = sanitize_desk_id(self.device_id)
        if len(desk) < 4:
            self.device_id = load_or_create_device_id()
            desk = sanitize_desk_id(self.device_id)
            print(f"[HOST] Regenerated desk ID: {desk}")
        print(f"[HOST] >>> Share desk ID: {desk} <<<")
        ssl_ctx = self._build_ssl_context()
        fail_count = 0
        logged_traceback = False

        while True:
            url = self._ws_url()
            print(f"[HOST] Connecting to {url} ...")
            try:
                connect_kwargs = dict(
                    open_timeout=30,
                    ping_interval=20,
                    ping_timeout=30,
                    close_timeout=5,
                    max_size=10 * 1024 * 1024,  # 10 MB — large JPEG frames
                )
                if ssl_ctx:
                    connect_kwargs["ssl"] = ssl_ctx

                async with websockets.connect(url, **connect_kwargs) as ws:
                    self._ws = ws
                    fail_count = 0
                    logged_traceback = False
                    print("[HOST] Connected.")
                    await self._send_hello()
                    await self._message_loop(ws)

            except websockets.exceptions.ConnectionClosed as e:
                print(f"[HOST] Connection closed: {format_connect_error(e)}. Reconnecting in {cfg.RECONNECT_DELAY}s...")
            except (OSError, ConnectionRefusedError) as e:
                print(f"[HOST] Network error: {format_connect_error(e)}. Reconnecting in {cfg.RECONNECT_DELAY}s...")
            except Exception as e:
                fail_count += 1
                print(f"[HOST] Error: {format_connect_error(e)}. Reconnecting in {cfg.RECONNECT_DELAY}s...")
                if fail_count == 1:
                    print("[HOST] Check: start.bat running? cloudflared tunnel up?")
                if fail_count >= 3 and self._maybe_switch_to_local_server():
                    ssl_ctx = self._build_ssl_context()
                    fail_count = 0
                    continue
                if not logged_traceback:
                    traceback.print_exc()
                    logged_traceback = True
            finally:
                self._ws = None
                self._streaming = False
                if self._stream_task:
                    self._stream_task.cancel()
                    self._stream_task = None
                if self._poll_desks_task:
                    self._poll_desks_task.cancel()
                    self._poll_desks_task = None
                self.capture.cleanup()
                self.ui.hide_session_active()
                self.ui.set_offline()
                self.ui.update_online_desks([], self.device_id)

            await asyncio.sleep(cfg.RECONNECT_DELAY)

    async def _send_hello(self):
        desk_id = sanitize_desk_id(self.device_id)
        await self._send({
            "type": "host_hello",
            "device_id": desk_id,
            "hostname": platform.node(),
            "display_name": self.display_name,
            "platform": self.platform_name,
            "screen_width": self.screen_width,
            "screen_height": self.screen_height,
        })

    async def _message_loop(self, ws):
        heartbeat_task = asyncio.create_task(self._heartbeat_loop())
        try:
            async for raw in ws:
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    print("[HOST] Malformed message.")
                    continue
                await self._handle_message(msg)
        finally:
            heartbeat_task.cancel()

    async def _heartbeat_loop(self):
        while True:
            await asyncio.sleep(cfg.HEARTBEAT_INTERVAL)
            await self._send({"type": "heartbeat"})

    async def _poll_online_desks(self):
        import urllib.request

        health_url = f"{self.ui._viewer_base}/health"
        while self._ws:
            try:
                with urllib.request.urlopen(health_url, timeout=8) as resp:
                    data = json.loads(resp.read().decode())
                self.ui.update_online_desks(data.get("desks", []), self.device_id)
            except Exception:
                self.ui.update_online_desks([], self.device_id)
            await asyncio.sleep(5)

    async def _handle_message(self, msg: dict):
        mtype = msg.get("type")

        if mtype == "registered":
            reg_id = sanitize_desk_id(msg.get("device_id", ""))
            if len(reg_id) >= 4 and reg_id != self.device_id:
                self.device_id = reg_id
                data = load_device_config()
                data["device_id"] = reg_id
                save_device_config(data)
                self.ui.setup_desk(
                    self.device_id,
                    self.display_name,
                    self.ui._viewer_base,
                )
            print(f"[HOST] Registered as {reg_id or self.device_id}")
            print(f"[HOST] Your desk ID: {sanitize_desk_id(self.device_id)}")
            self.ui.set_online()
            self.ui.maybe_open_viewer_once()
            if not self._poll_desks_task or self._poll_desks_task.done():
                self._poll_desks_task = asyncio.create_task(self._poll_online_desks())

        elif mtype == "session_request":
            session_id = msg.get("session_id")
            viewer_id = msg.get("viewer_id")
            print("")
            print("=" * 50)
            print(f"[HOST] *** INCOMING CONNECTION REQUEST ***")
            print(f"[HOST] Session {session_id[:8]} — check the Allow/Deny popup!")
            print("=" * 50)
            print("")
            self.ui.notify_incoming_request()

            loop = asyncio.get_event_loop()
            future = loop.create_future()

            def approval_callback(approved: bool):
                loop.call_soon_threadsafe(future.set_result, approved)

            self.ui.ask_approval(msg, approval_callback)
            approved = await future

            if approved:
                self._current_session_id = session_id
                self._current_viewer_id = viewer_id
                print(f"[HOST] Session approved: {session_id[:8]}")
                await self._send({
                    "type": "session_approved",
                    "session_id": session_id,
                    "viewer_id": viewer_id,
                })
                self.ui.set_in_session()
                self.ui.show_session_active(stop_callback=self._stop_session_sync)
                self._streaming = True
                self._stream_task = asyncio.create_task(self._stream_loop(session_id))
            else:
                print("[HOST] Session rejected by user.")
                await self._send({
                    "type": "session_rejected",
                    "session_id": session_id,
                    "viewer_id": viewer_id,
                })

        elif mtype == "input_event":
            if self._streaming:
                self.input_ctrl.handle_event(msg)

        elif mtype == "viewer_disconnected":
            print("[HOST] Viewer disconnected — stopping stream.")
            await self._stop_session()

    def _stop_session_sync(self):
        """Called from the tkinter thread — schedule coroutine on the event loop."""
        try:
            loop = asyncio.get_event_loop()
            asyncio.run_coroutine_threadsafe(self._stop_session(), loop)
        except Exception as e:
            print(f"[HOST] Stop session scheduling error: {e}")

    async def _stop_session(self):
        if not self._streaming and not self._current_session_id:
            return
        print("[HOST] Stopping session.")
        self._streaming = False
        if self._stream_task:
            self._stream_task.cancel()
            self._stream_task = None
        self.capture.cleanup()
        self.ui.hide_session_active()
        self.ui.set_online()
        if self._current_session_id:
            await self._send({
                "type": "session_ended",
                "session_id": self._current_session_id,
            })
        self._current_session_id = None
        self._current_viewer_id = None

    async def _stream_loop(self, session_id: str):
        interval = 1.0 / cfg.FPS
        scale = getattr(cfg, "STREAM_SCALE", 1.0)
        print(
            f"[HOST] Streaming at {cfg.FPS} FPS, quality={cfg.JPEG_QUALITY}, "
            f"scale={scale}"
        )
        while self._streaming:
            t0 = time.monotonic()
            captured = self.capture.capture_frame(quality=cfg.JPEG_QUALITY)
            if captured and self._streaming:
                frame_b64, fw, fh = captured
                try:
                    await self._send({
                        "type": "frame",
                        "session_id": session_id,
                        "width": fw,
                        "height": fh,
                        "image": frame_b64,
                    })
                except Exception as e:
                    print(f"[HOST] Frame send error: {e}")
                    break
            elapsed = time.monotonic() - t0
            await asyncio.sleep(max(0.0, interval - elapsed))
        print("[HOST] Streaming stopped.")

    async def _send(self, payload: dict):
        if self._ws:
            try:
                await self._ws.send(json.dumps(payload))
            except Exception as e:
                print(f"[HOST] Send error: {e}")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description="Remote Desk MVP — Host Agent")
    default_server = getattr(cfg, "DEFAULT_SERVER_URL", "ws://localhost:8000")
    parser.add_argument(
        "--server",
        default=default_server,
        help="Relay WebSocket URL (default from host/config.py)",
    )
    parser.add_argument(
        "--name",
        default="",
        help="Friendly name shown in the viewer (e.g. 'Alice Ubuntu'). Saved to device_config.json.",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not auto-open the control page in a browser",
    )
    args = parser.parse_args()

    if args.no_browser:
        cfg.AUTO_OPEN_VIEWER = False

    use_windows_selector_event_loop()
    agent = HostAgent(server_url=args.server, display_name=args.name)
    try:
        asyncio.run(agent.connect_and_run())
    except KeyboardInterrupt:
        print("\n[HOST] Stopped.")


if __name__ == "__main__":
    main()
