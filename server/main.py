# server/main.py
# Remote Desk MVP - FastAPI Backend
# Supports cloudflared tunnel (HTTPS/WSS) and direct LAN (HTTP/WS).
# Trusts X-Forwarded-Proto from cloudflared so WebSocket upgrades work correctly.

import asyncio
import json
import logging
import time
import uuid
from pathlib import Path
from typing import Optional, Tuple

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("remote-desk")

app = FastAPI(title="Remote Desk MVP")

# ---------------------------------------------------------------------------
# Trust cloudflared / reverse-proxy forwarded headers
# This lets FastAPI/uvicorn see the real scheme (https) so WSS upgrades work.
# ---------------------------------------------------------------------------
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

class ProxyHeaderMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        # cloudflared sets X-Forwarded-Proto: https
        proto = request.headers.get("x-forwarded-proto")
        if proto:
            request.scope["scheme"] = proto
        return await call_next(request)

app.add_middleware(ProxyHeaderMiddleware)

# ---------------------------------------------------------------------------
# Static file serving – web/ folder next to server/
# ---------------------------------------------------------------------------
WEB_DIR = Path(__file__).parent.parent / "web"
app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")


@app.get("/")
async def index():
    return FileResponse(
        str(WEB_DIR / "index.html"),
        headers={"Cache-Control": "no-cache, must-revalidate"},
    )


@app.get("/connect/{device_id}")
async def connect_to_device(device_id: str):
    """AnyDesk-style deep link: open viewer and connect to this desk ID."""
    return RedirectResponse(url=f"/?remote={normalize_desk_id(device_id)}")


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "devices": len(registry.devices),
        "viewers": len(manager.viewers),
        "desks": registry.public_list(),
    }


# ---------------------------------------------------------------------------
# In-memory device registry
# ---------------------------------------------------------------------------
class DeviceRegistry:
    """Tracks connected host agents and their session state."""

    def __init__(self):
        self.devices: dict = {}

    def register(self, device_id: str, info: dict, ws: WebSocket):
        device_id = normalize_desk_id(device_id)
        if len(device_id) < 4:
            log.error(f"Rejected host register: invalid device_id {device_id!r}")
            return
        hello_id = normalize_desk_id(info.get("device_id", ""))
        if len(hello_id) >= 4 and hello_id != device_id:
            log.warning(f"Host path id {device_id} != hello id {hello_id}; using hello id")
            device_id = hello_id
        display = (info.get("display_name") or "").strip()
        self.devices[device_id] = {
            "device_id": device_id,
            "name": display or info.get("hostname", device_id),
            "platform": info.get("platform", "unknown"),
            "screen_width": info.get("screen_width", 1920),
            "screen_height": info.get("screen_height", 1080),
            "online": True,
            "last_seen": time.time(),
            "websocket": ws,
            "active_session_id": None,
            "approved_viewer_ws": None,
        }
        log.info(f"Host registered: {device_id} ({info.get('hostname')} / {info.get('platform')})")

    def update_seen(self, device_id: str):
        if device_id in self.devices:
            self.devices[device_id]["last_seen"] = time.time()

    def remove(self, device_id: str):
        if device_id in self.devices:
            del self.devices[device_id]
            log.info(f"Host removed: {device_id}")

    def get(self, device_id: str) -> Optional[dict]:
        return self.devices.get(device_id)

    def public_list(self) -> list:
        result = []
        for d in self.devices.values():
            did = normalize_desk_id(d.get("device_id", ""))
            if len(did) < 4:
                continue
            result.append({
                "device_id": did,
                "name": d["name"],
                "platform": d["platform"],
                "screen_width": d["screen_width"],
                "screen_height": d["screen_height"],
                "online": d["online"],
                "busy": d["active_session_id"] is not None,
            })
        return result


registry = DeviceRegistry()


def normalize_desk_id(raw: str) -> str:
    """Desk IDs are 8 chars. If user pastes a Cloudflare tunnel UUID, use the first segment."""
    if not raw:
        return ""
    s = str(raw).strip().lower()
    if "-" in s:
        s = s.split("-")[0]
    return s[:8]


def resolve_device(raw: str) -> Tuple[Optional[dict], Optional[str]]:
    """Resolve desk id to a registered host. Returns (device, error_message)."""
    needle = normalize_desk_id(raw)
    if not needle:
        return None, "Enter a desk ID (8 characters, shown in the Remote Desk window)."

    device = registry.get(needle)
    if device:
        return device, None

    if len(needle) >= 4:
        matches = [registry.devices[did] for did in registry.devices if did.startswith(needle)]
        if len(matches) == 1:
            return matches[0], None

    if "-" in str(raw) and len(str(raw)) > 12:
        return None, (
            "That looks like a Cloudflare tunnel UUID, not a desk ID. "
            "Use the 8-character ID from the Remote Desk window (not cloudflared config)."
        )
    return None, (
        f"Desk \"{needle}\" is not online. "
        "Run RemoteDesk on that PC and use the 8-character ID it prints."
    )


# ---------------------------------------------------------------------------
# Connection manager for viewer WebSockets
# ---------------------------------------------------------------------------
class ConnectionManager:
    def __init__(self):
        self.viewers: dict = {}

    def add(self, viewer_id: str, ws: WebSocket):
        self.viewers[viewer_id] = ws

    def remove(self, viewer_id: str):
        self.viewers.pop(viewer_id, None)

    def get(self, viewer_id: str) -> Optional[WebSocket]:
        return self.viewers.get(viewer_id)


manager = ConnectionManager()


# ---------------------------------------------------------------------------
# Helper: safe send
# ---------------------------------------------------------------------------
async def safe_send(ws: WebSocket, payload: dict) -> bool:
    try:
        await ws.send_text(json.dumps(payload))
        return True
    except Exception as e:
        log.warning(f"WS send failed ({payload.get('type')}): {e}")
        return False


# ---------------------------------------------------------------------------
# Host agent WebSocket endpoint
# /ws/host/{device_id}  — works over ws:// and wss:// (via cloudflared)
# ---------------------------------------------------------------------------
@app.websocket("/ws/host/{device_id}")
async def host_ws(websocket: WebSocket, device_id: str):
    device_id = normalize_desk_id(device_id)
    if len(device_id) < 4:
        await websocket.close(code=1008, reason="Invalid desk ID")
        return
    await websocket.accept()
    log.info(f"Host WS connected: {device_id}")
    registered_id = device_id

    try:
        async for raw in websocket.iter_text():
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                log.warning(f"Bad JSON from host {device_id}")
                continue

            mtype = msg.get("type")

            if mtype == "host_hello":
                hello_id = normalize_desk_id(msg.get("device_id", ""))
                reg_id = hello_id if len(hello_id) >= 4 else device_id
                registered_id = reg_id
                registry.register(reg_id, msg, websocket)
                if reg_id not in registry.devices:
                    continue
                await safe_send(websocket, {"type": "registered", "device_id": reg_id})
                log.info(
                    f"Host online: {reg_id} ({msg.get('platform')} / "
                    f"{msg.get('display_name') or msg.get('hostname')})"
                )

            elif mtype == "heartbeat":
                registry.update_seen(registered_id)

            elif mtype == "session_approved":
                session_id = msg.get("session_id")
                viewer_id = msg.get("viewer_id")
                device = registry.get(registered_id)
                if not device:
                    continue
                viewer_ws = manager.get(viewer_id)
                if not viewer_ws:
                    log.warning(f"Viewer {viewer_id} gone before approval")
                    continue
                device["active_session_id"] = session_id
                device["approved_viewer_ws"] = viewer_ws
                log.info(f"Session approved: {session_id[:8]} ({registered_id} -> {viewer_id[:8]})")
                await safe_send(viewer_ws, {
                    "type": "session_approved",
                    "session_id": session_id,
                    "screen_width": device["screen_width"],
                    "screen_height": device["screen_height"],
                })

            elif mtype == "session_rejected":
                viewer_id = msg.get("viewer_id")
                viewer_ws = manager.get(viewer_id)
                if viewer_ws:
                    await safe_send(viewer_ws, {"type": "session_rejected"})
                log.info(f"Session rejected by {registered_id}")

            elif mtype == "frame":
                device = registry.get(registered_id)
                if not device:
                    continue
                viewer_ws = device.get("approved_viewer_ws")
                if viewer_ws:
                    try:
                        await viewer_ws.send_text(raw)
                    except Exception:
                        device["active_session_id"] = None
                        device["approved_viewer_ws"] = None

            elif mtype == "session_ended":
                device = registry.get(registered_id)
                if device:
                    viewer_ws = device.get("approved_viewer_ws")
                    if viewer_ws:
                        await safe_send(viewer_ws, {"type": "session_ended"})
                    device["active_session_id"] = None
                    device["approved_viewer_ws"] = None
                log.info(f"Session ended by host {registered_id}")

            else:
                log.debug(f"Unknown msg type from host: {mtype}")

    except WebSocketDisconnect:
        log.info(f"Host disconnected: {device_id}")
    except Exception as e:
        log.error(f"Host WS error ({device_id}): {e}")
    finally:
        device = registry.get(registered_id)
        if device:
            viewer_ws = device.get("approved_viewer_ws")
            if viewer_ws:
                await safe_send(viewer_ws, {"type": "session_ended"})
        registry.remove(registered_id)


# ---------------------------------------------------------------------------
# Browser viewer WebSocket endpoint  /ws/viewer
# ---------------------------------------------------------------------------
@app.websocket("/ws/viewer")
async def viewer_ws(websocket: WebSocket):
    await websocket.accept()
    viewer_id = str(uuid.uuid4())
    manager.add(viewer_id, websocket)
    log.info(f"Viewer connected: {viewer_id[:8]}")

    await safe_send(websocket, {"type": "viewer_id", "viewer_id": viewer_id})
    await safe_send(websocket, {"type": "device_list", "devices": registry.public_list()})

    current_device_id: Optional[str] = None

    try:
        async for raw in websocket.iter_text():
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                log.warning(f"Bad JSON from viewer {viewer_id[:8]}")
                continue

            mtype = msg.get("type")

            if mtype == "get_devices":
                await safe_send(websocket, {
                    "type": "device_list",
                    "devices": registry.public_list(),
                })

            elif mtype == "session_request":
                raw_target = msg.get("device_id", "")
                device, err = resolve_device(raw_target)
                if err:
                    await safe_send(websocket, {"type": "error", "message": err})
                    continue
                target_device_id = device["device_id"]
                if device["active_session_id"] is not None:
                    await safe_send(websocket, {"type": "error", "message": "Device is busy"})
                    continue
                session_id = str(uuid.uuid4())
                current_device_id = target_device_id
                mode = msg.get("control_mode", "control")
                log.info(
                    f"Session request: viewer={viewer_id[:8]} -> host={target_device_id} "
                    f"mode={mode}"
                )
                host_ok = await safe_send(device["websocket"], {
                    "type": "session_request",
                    "session_id": session_id,
                    "viewer_id": viewer_id,
                })
                if not host_ok:
                    log.error(f"Could not reach host {target_device_id} — stale connection?")
                    registry.remove(target_device_id)
                    current_device_id = None
                    await safe_send(websocket, {
                        "type": "error",
                        "message": (
                            f"Desk {target_device_id} dropped offline. "
                            "On that PC, open Remote Desk and wait for Online — ready."
                        ),
                    })
                    continue
                await safe_send(websocket, {
                    "type": "waiting_approval",
                    "session_id": session_id,
                    "target_device_id": target_device_id,
                })

            elif mtype == "input_event":
                if not current_device_id:
                    continue
                device = registry.get(current_device_id)
                if not device:
                    continue
                approved_ws = device.get("approved_viewer_ws")
                if approved_ws is not websocket:
                    await safe_send(websocket, {"type": "error", "message": "Not authorized"})
                    continue
                host_ws_conn = device.get("websocket")
                if host_ws_conn:
                    try:
                        await host_ws_conn.send_text(raw)
                    except Exception:
                        pass

            elif mtype == "stop_session":
                if current_device_id:
                    device = registry.get(current_device_id)
                    if device and device.get("approved_viewer_ws") is websocket:
                        host_ws_conn = device.get("websocket")
                        if host_ws_conn:
                            await safe_send(host_ws_conn, {"type": "viewer_disconnected"})
                        device["active_session_id"] = None
                        device["approved_viewer_ws"] = None
                        current_device_id = None
                        log.info(f"Viewer {viewer_id[:8]} stopped session")

            else:
                log.debug(f"Unknown msg type from viewer: {mtype}")

    except WebSocketDisconnect:
        log.info(f"Viewer disconnected: {viewer_id[:8]}")
    except Exception as e:
        log.error(f"Viewer WS error ({viewer_id[:8]}): {e}")
    finally:
        if current_device_id:
            device = registry.get(current_device_id)
            if device and device.get("approved_viewer_ws") is websocket:
                host_ws_conn = device.get("websocket")
                if host_ws_conn:
                    await safe_send(host_ws_conn, {"type": "viewer_disconnected"})
                device["active_session_id"] = None
                device["approved_viewer_ws"] = None
        manager.remove(viewer_id)


# ---------------------------------------------------------------------------
# Periodic device list broadcast (every 5s)
# ---------------------------------------------------------------------------
async def broadcast_device_list():
    while True:
        await asyncio.sleep(5)
        device_list = registry.public_list()
        dead = []
        for vid, ws in list(manager.viewers.items()):
            try:
                await ws.send_text(json.dumps({"type": "device_list", "devices": device_list}))
            except Exception:
                dead.append(vid)
        for vid in dead:
            manager.remove(vid)


@app.on_event("startup")
async def startup():
    asyncio.create_task(broadcast_device_list())
    log.info("Remote Desk server started — http://0.0.0.0:8000")
    log.info("Public URL (cloudflared): wss://pg.bilalellahi.com")


# ---------------------------------------------------------------------------
# Entry point
# uvicorn is run with --proxy-headers so it reads X-Forwarded-* from cloudflared
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8000,
        reload=False,
        proxy_headers=True,       # Trust X-Forwarded-Proto / X-Forwarded-For
        forwarded_allow_ips="*",  # cloudflared runs on localhost → trust all
        ws_ping_interval=20,      # Keep WS alive through cloudflared's idle timeout
        ws_ping_timeout=30,
    )
