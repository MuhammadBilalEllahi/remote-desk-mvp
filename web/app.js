// app.js - Remote Desk MVP - Browser Viewer

// ---------------------------------------------------------------------------
// State
// ---------------------------------------------------------------------------
const MY_DEVICE_KEY = "remoteDeskMyDeviceId";

const state = {
  ws: null,
  viewerId: null,
  sessionId: null,
  selectedDeviceId: null,
  myDeviceId: null,
  pendingRemoteId: null,
  controlMode: "control", // control | view
  status: "disconnected",
  devices: [],
  lastMouseMoveAt: 0,
  remoteWidth: 1920,
  remoteHeight: 1080,
  frameCount: 0,
  fpsTimer: null,
  lastFPS: 0,
};

function normalizeDeskId(id) {
  let s = (id || "").trim().toLowerCase().replace(/\s+/g, "");
  if (s.includes("-")) {
    s = s.split("-")[0];
  }
  return s.slice(0, 8);
}

/** Always show 8-char desk ID in the UI (never the full tunnel UUID). */
function displayDeskId(id) {
  const n = normalizeDeskId(id);
  if (!n || n.length < 4) return "????";
  return n;
}

function isValidDeskId(id) {
  return normalizeDeskId(id).length >= 4;
}

function getValidDevices() {
  return (state.devices || []).filter((d) => isValidDeskId(d.device_id));
}

function looksLikeTunnelUuid(id) {
  const s = (id || "").trim();
  return s.length > 12 && s.includes("-") && s.split("-").length >= 4;
}

function initFromUrl() {
  const params = new URLSearchParams(location.search);
  const fromUrl = params.get("mine") || params.get("device_id");
  const raw = fromUrl || localStorage.getItem(MY_DEVICE_KEY) || "";
  if (raw) {
    const lowered = String(raw).trim().toLowerCase();
    if (lowered === "null" || lowered === "none" || lowered === "undefined") {
      localStorage.removeItem(MY_DEVICE_KEY);
      state.myDeviceId = null;
    } else if (looksLikeTunnelUuid(raw)) {
      localStorage.removeItem(MY_DEVICE_KEY);
      state.myDeviceId = null;
      showTunnelUuidWarning();
    } else {
      const nid = normalizeDeskId(raw);
      if (isValidDeskId(nid)) {
        state.myDeviceId = nid;
        localStorage.setItem(MY_DEVICE_KEY, state.myDeviceId);
      } else {
        localStorage.removeItem(MY_DEVICE_KEY);
        state.myDeviceId = null;
      }
    }
  }
  const remote = params.get("remote") || params.get("connect");
  if (remote) {
    state.pendingRemoteId = normalizeDeskId(remote);
    const input = document.getElementById("remoteIdInput");
    if (input) input.value = state.pendingRemoteId;
  }
  updateMyIdDisplay();
}

function copyDeskId(id, btn) {
  const text = normalizeDeskId(id);
  if (!text) return;
  navigator.clipboard.writeText(text).then(() => {
    if (btn) {
      const prev = btn.textContent;
      btn.textContent = "Copied!";
      setTimeout(() => { btn.textContent = prev; }, 1500);
    }
  }).catch(() => {
    prompt("Copy this desk ID:", text);
  });
}

function setMyDeviceId(id) {
  const nid = normalizeDeskId(id);
  state.myDeviceId = isValidDeskId(nid) ? nid : null;
  if (state.myDeviceId) {
    localStorage.setItem(MY_DEVICE_KEY, state.myDeviceId);
  } else {
    localStorage.removeItem(MY_DEVICE_KEY);
  }
  updateMyIdDisplay();
  renderDeviceList();
}

function showTunnelUuidWarning() {
  const note = document.getElementById("myIdNote");
  if (note) {
    note.innerHTML =
      '<strong class="id-warn">That long UUID is your Cloudflare tunnel ID, not a desk ID.</strong> ' +
      "Desk IDs are 8 characters from the yellow box in Remote Desk (e.g. <code>cadafee8</code>).";
  }
}

function updateMyIdDisplay() {
  const display = displayDeskId(state.myDeviceId);
  const els = [
    document.getElementById("myIdDisplay"),
    document.getElementById("headerMyId"),
  ];
  els.forEach((el) => {
    if (el) {
      el.textContent = display;
      el.title = state.myDeviceId && looksLikeTunnelUuid(state.myDeviceId)
        ? "Showing 8-char desk ID only (tunnel UUID is not used here)"
        : "Your 8-character desk ID";
    }
  });

  const note = document.getElementById("myIdNote");
  const setBlock = document.getElementById("setMyIdBlock");
  const valid = getValidDevices();
  if (state.myDeviceId && isValidDeskId(state.myDeviceId)) {
    const mineOnline = valid.some((d) => d.device_id === state.myDeviceId);
    if (note) {
      note.textContent = mineOnline
        ? `Your desk ${state.myDeviceId} is online — others can connect to you.`
        : `Desk ${state.myDeviceId} is NOT online — run RemoteDesk on this PC (browser alone is not enough).`;
      note.classList.toggle("id-warn", !mineOnline);
    }
    if (setBlock) setBlock.classList.add("hidden");
  } else {
    if (note && !note.querySelector(".id-warn")) {
      note.textContent = valid.length
        ? "Pick “This is me” on your desk below, or run RemoteDesk and open the link it prints."
        : "Run ./RemoteDesk.sh (Linux) or RemoteDesk.bat — then your ID appears here.";
    }
    renderSetMyIdPicker();
  }
}

function renderSetMyIdPicker() {
  const block = document.getElementById("setMyIdBlock");
  const btns = document.getElementById("setMyIdBtns");
  if (!block || !btns) return;
  const valid = getValidDevices();
  if (state.myDeviceId || !valid.length) {
    block.classList.add("hidden");
    return;
  }
  block.classList.remove("hidden");
  btns.innerHTML = "";
  valid.forEach((d) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "btn btn--ghost btn--sm set-my-id-btn";
    b.textContent = displayDeskId(d.device_id);
    b.title = d.name;
    b.addEventListener("click", () => setMyDeviceId(d.device_id));
    btns.appendChild(b);
  });
}

function showConnectError(msg) {
  const el = document.getElementById("connectError");
  if (!el) return;
  if (msg) {
    el.textContent = msg;
    el.classList.remove("hidden");
  } else {
    el.classList.add("hidden");
  }
}

function tryAutoConnect() {
  if (!state.pendingRemoteId || state.status === "connected" || state.status === "waiting") return;
  if (!state.ws || state.ws.readyState !== WebSocket.OPEN) return;

  const id = normalizeDeskId(state.pendingRemoteId);
  if (!isValidDeskId(id)) {
    if (looksLikeTunnelUuid(dom.remoteIdInput?.value || id)) {
      showConnectError(
        "That is a Cloudflare tunnel UUID, not a desk ID. " +
        "Use the 8-character code from the other person's Remote Desk window."
      );
    }
    return;
  }
  if (id === state.myDeviceId) {
    showConnectError("That is your own desk ID.");
    state.pendingRemoteId = null;
    return;
  }
  const device = getValidDevices().find((d) => d.device_id === id);
  if (device?.busy) {
    showConnectError(`Desk "${id}" is busy in another session.`);
    return;
  }
  state.pendingRemoteId = null;
  showConnectError("");
  connectToDevice(id);
}

// ---------------------------------------------------------------------------
// DOM refs
// ---------------------------------------------------------------------------
const $ = (id) => document.getElementById(id);
const connStatusEl = $("connStatus");
const dom = {
  connStatus: connStatusEl,
  connStatusText: $("connStatusText"),
  connDot: connStatusEl ? connStatusEl.querySelector(".dot") : null,
  onlineIdsList: $("onlineIdsList") || $("deviceList"),
  idleIdsContent: $("idleIdsContent"),
  refreshBtn: $("refreshBtn"),
  remoteIdInput: $("remoteIdInput"),
  connectByIdBtn: $("connectByIdBtn"),
  copyMyIdBtn: $("copyMyIdBtn"),
  headerCopyMyId: $("headerCopyMyId"),
  sidebar: $("sidebar"),

  idleState: $("idleState"),
  waitingState: $("waitingState"),
  waitingText: $("waitingText"),
  waitingTargetId: $("waitingTargetId"),
  activeState: $("activeState"),
  messageState: $("messageState"),

  sessionLabel: $("sessionLabel"),
  fpsDisplay: $("fpsDisplay"),
  disconnectBtn: $("disconnectBtn"),
  canvasWrap: $("canvasWrap"),
  remoteCanvas: $("remoteCanvas"),

  msgIcon: $("msgIcon"),
  messageText: $("messageText"),
  msgBackBtn: $("msgBackBtn"),
};

const ctx = dom.remoteCanvas ? dom.remoteCanvas.getContext("2d") : null;

// ---------------------------------------------------------------------------
// WebSocket connection
// ---------------------------------------------------------------------------
function connectWebSocket() {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  const url = `${proto}//${location.host}/ws/viewer`;
  setStatus("connecting");

  const ws = new WebSocket(url);
  state.ws = ws;

  ws.onopen = () => {
    console.log("[WS] Connected to server");
    setStatus("connected-idle"); // connected to server, no remote session yet
  };

  ws.onmessage = (evt) => {
    let msg;
    try { msg = JSON.parse(evt.data); }
    catch { console.warn("[WS] Bad JSON"); return; }
    handleMessage(msg);
  };

  ws.onclose = () => {
    console.log("[WS] Disconnected from server. Reconnecting in 3s...");
    state.ws = null;
    setStatus("disconnected");
    state.devices = [];
    renderDeviceList();
    setTimeout(connectWebSocket, 3000);
  };

  ws.onerror = (e) => {
    console.error("[WS] Error:", e);
    setStatus("error");
  };
}

function wsSend(payload) {
  if (state.ws && state.ws.readyState === WebSocket.OPEN) {
    state.ws.send(JSON.stringify(payload));
  }
}

// ---------------------------------------------------------------------------
// Message handler
// ---------------------------------------------------------------------------
function handleMessage(msg) {
  switch (msg.type) {
    case "viewer_id":
      state.viewerId = msg.viewer_id;
      console.log("[WS] My viewer ID:", state.viewerId);
      break;

    case "device_list":
      state.devices = msg.devices || [];
      renderDeviceList();
      updateMyIdDisplay();
      tryAutoConnect();
      break;

    case "waiting_approval":
      state.sessionId = msg.session_id;
      if (msg.target_device_id) {
        state.selectedDeviceId = msg.target_device_id;
      }
      if (dom.waitingTargetId) {
        const tid = displayDeskId(msg.target_device_id || state.selectedDeviceId);
        dom.waitingTargetId.textContent =
          `Request sent to desk ${tid}. They must click Allow on the Remote Desk window on that PC.`;
      }
      if (dom.waitingText) {
        dom.waitingText.textContent = "Waiting for them to click Allow…";
      }
      setStatus("waiting");
      break;

    case "session_approved":
      state.sessionId = msg.session_id;
      state.remoteWidth = msg.screen_width || 1920;
      state.remoteHeight = msg.screen_height || 1080;
      setStatus("connected");
      startFPSCounter();
      enableInputCapture(true);
      dom.remoteCanvas?.focus();
      updateInputModeBadge();
      break;

    case "session_rejected":
      setStatus("rejected");
      break;

    case "session_ended":
      enableInputCapture(false);
      setStatus("ended");
      stopFPSCounter();
      break;

    case "frame":
      if (state.status === "connected") {
        renderFrame(msg);
      }
      break;

    case "error":
      console.warn("[WS] Server error:", msg.message);
      if (state.status === "waiting" || state.status === "connected-idle") {
        showConnectError(msg.message || "Connection failed");
        setStatus("connected-idle");
      } else {
        showMessage("⚠️", `Error: ${msg.message}`);
      }
      break;

    default:
      // Ignore unknown types
      break;
  }
}

// ---------------------------------------------------------------------------
// Frame rendering
// ---------------------------------------------------------------------------
function renderFrame(msg) {
  if (!ctx || !dom.remoteCanvas) return;
  const img = new Image();
  img.onload = () => {
    // Fit canvas to available space while preserving aspect ratio
    const wrap = dom.canvasWrap;
    if (!wrap) return;
    const ww = wrap.clientWidth;
    const wh = wrap.clientHeight;
    const scale = Math.min(ww / msg.width, wh / msg.height, 1);
    const dw = Math.floor(msg.width * scale);
    const dh = Math.floor(msg.height * scale);

    if (dom.remoteCanvas.width !== dw || dom.remoteCanvas.height !== dh) {
      dom.remoteCanvas.width = dw;
      dom.remoteCanvas.height = dh;
    }
    ctx.drawImage(img, 0, 0, dw, dh);
    state.frameCount++;
  };
  img.src = "data:image/jpeg;base64," + msg.image;
}

// ---------------------------------------------------------------------------
// FPS counter
// ---------------------------------------------------------------------------
function startFPSCounter() {
  state.frameCount = 0;
  state.fpsTimer = setInterval(() => {
    dom.fpsDisplay.textContent = `${state.frameCount} fps`;
    state.frameCount = 0;
  }, 1000);
}

function stopFPSCounter() {
  if (state.fpsTimer) {
    clearInterval(state.fpsTimer);
    state.fpsTimer = null;
  }
  dom.fpsDisplay.textContent = "-- fps";
}

// ---------------------------------------------------------------------------
// Status management
// ---------------------------------------------------------------------------
function setStatus(status) {
  state.status = status;
  const dot = dom.connDot;

  // Header status indicator
  const statusLabels = {
    "disconnected": ["Disconnected", "dot--disconnected"],
    "connecting": ["Connecting…", "dot--waiting"],
    "connected-idle": ["Server connected", "dot--connected"],
    "waiting": ["Waiting for approval…", "dot--waiting"],
    "connected": ["Session active", "dot--connected"],
    "ended": ["Session ended", "dot--disconnected"],
    "rejected": ["Session rejected", "dot--error"],
    "error": ["Error", "dot--error"],
  };

  const [label, dotClass] = statusLabels[status] || ["Unknown", "dot--disconnected"];
  if (dom.connStatusText) dom.connStatusText.textContent = label;
  if (dot) dot.className = `dot ${dotClass}`;

  // Show correct panel
  hideAllPanels();
  if (status === "disconnected" || status === "connecting" || status === "connected-idle") {
    show(dom.idleState);
  } else if (status === "waiting") {
    show(dom.waitingState);
    if (dom.waitingText) dom.waitingText.textContent = "Waiting for host approval…";
  } else if (status === "connected") {
    show(dom.activeState);
    dom.remoteCanvas?.focus();
  } else if (status === "ended") {
    showMessage("⏹", "The remote session has ended.");
  } else if (status === "rejected") {
    showMessage("✕", "Host rejected the connection request.");
  } else if (status === "error") {
    showMessage("⚠️", "A connection error occurred.");
  }
}

function hideAllPanels() {
  dom.idleState?.classList.add("hidden");
  dom.waitingState?.classList.add("hidden");
  dom.activeState?.classList.add("hidden");
  dom.messageState?.classList.add("hidden");
}

function show(el) {
  el?.classList.remove("hidden");
}

function showMessage(icon, text) {
  hideAllPanels();
  dom.msgIcon.textContent = icon;
  dom.messageText.textContent = text;
  show(dom.messageState);
}

// ---------------------------------------------------------------------------
// Device list rendering
// ---------------------------------------------------------------------------
function platformIcon(platform) {
  if (platform === "Windows") return "🪟";
  if (platform === "Linux") return "🐧";
  if (platform === "macOS" || platform === "Darwin") return "🍎";
  return "🖥";
}

function renderDeviceList() {
  if (!dom.onlineIdsList && !dom.idleIdsContent) {
    console.warn("[RemoteDesk] Page UI out of date — press Ctrl+F5 to hard refresh.");
    return;
  }
  renderOnlineIdsList();
  renderIdleIdsPanel();
  renderSetMyIdPicker();
  updateMyIdDisplay();
}

function renderOnlineIdsList() {
  const list = dom.onlineIdsList || $("deviceList");
  if (!list) return;
  list.innerHTML = "";
  const valid = getValidDevices();

  if (valid.length === 0) {
    list.innerHTML = `
      <li class="device-empty">
        <p>No desks online.</p>
        <p class="device-hint">Each person runs <strong>Remote Desk</strong> — their ID appears here.</p>
      </li>`;
    return;
  }

  valid.forEach((device) => {
    list.appendChild(buildOnlineIdCard(device, device.device_id === state.myDeviceId));
  });
}

function renderIdleIdsPanel() {
  const box = dom.idleIdsContent;
  if (!box) return;
  const valid = getValidDevices();

  if (valid.length === 0) {
    box.innerHTML = `<p class="idle-ids-empty">No desks online — each PC must run RemoteDesk (not just this website).</p>`;
    return;
  }

  box.innerHTML = "";
  valid.forEach((device) => {
    const isSelf = device.device_id === state.myDeviceId;
    const card = document.createElement("div");
    card.className = `idle-id-card${isSelf ? " idle-id-card--self" : ""}`;
    card.innerHTML = `
      <code class="idle-id-code">${escHtml(displayDeskId(device.device_id))}</code>
      <span class="idle-id-meta">${escHtml(device.name)} · ${escHtml(device.platform)}${isSelf ? " · you" : ""}</span>
    `;
    if (!isSelf && !device.busy) {
      const connect = document.createElement("button");
      connect.type = "button";
      connect.className = "btn btn--primary btn--sm";
      connect.textContent = "Connect";
      connect.addEventListener("click", () => connectToDevice(device.device_id));
      card.appendChild(connect);
    }
    const copy = document.createElement("button");
    copy.type = "button";
    copy.className = "btn btn--ghost btn--sm";
    copy.textContent = "Copy ID";
    copy.addEventListener("click", () => copyDeskId(device.device_id, copy));
    card.appendChild(copy);
    box.appendChild(card);
  });
}

function buildOnlineIdCard(device, isSelf) {
  const li = document.createElement("li");
  const platIcon = platformIcon(device.platform);
  const statusText = isSelf ? "your PC" : device.busy ? "busy" : "online";
  const statusClass = isSelf ? "self" : device.busy ? "busy" : "";
  const canConnect = !isSelf && !device.busy;

  li.className = `online-id-card${device.busy ? " busy" : ""}${isSelf ? " online-id-card--self" : ""}${state.selectedDeviceId === device.device_id ? " selected" : ""}`;
  li.dataset.deviceId = device.device_id;

  li.innerHTML = `
    <div class="online-id-primary">
      <code class="online-id-code">${escHtml(displayDeskId(device.device_id))}</code>
      <button type="button" class="btn btn--ghost btn--xs btn-copy-id" title="Copy desk ID">Copy</button>
    </div>
    <div class="online-id-secondary">
      <span>${escHtml(device.name)}</span>
      <span class="online-id-platform">${platIcon} ${escHtml(device.platform)}</span>
      <span class="device-status ${statusClass}">${statusText}</span>
    </div>
    <div class="online-id-actions">
      ${canConnect ? `<button type="button" class="btn btn--connect btn--sm">Connect</button>` : ""}
      ${isSelf ? `<button type="button" class="btn btn--ghost btn--xs btn-set-mine">This is me</button>` : ""}
    </div>
  `;

  li.querySelector(".btn-copy-id")?.addEventListener("click", (e) => {
    e.stopPropagation();
    copyDeskId(device.device_id, e.currentTarget);
  });
  li.querySelector(".btn--connect")?.addEventListener("click", (e) => {
    e.stopPropagation();
    connectToDevice(device.device_id);
  });
  li.querySelector(".btn-set-mine")?.addEventListener("click", (e) => {
    e.stopPropagation();
    setMyDeviceId(device.device_id);
  });

  return li;
}

function selectDevice(deviceId) {
  state.selectedDeviceId = deviceId;
  if (dom.remoteIdInput) dom.remoteIdInput.value = deviceId;
  renderDeviceList();
}

function connectToDevice(deviceId) {
  deviceId = normalizeDeskId(deviceId);
  if (!isValidDeskId(deviceId)) {
    if (looksLikeTunnelUuid(deviceId) || looksLikeTunnelUuid(dom.remoteIdInput?.value)) {
      showConnectError(
        "That is a Cloudflare tunnel UUID, not a desk ID. " +
        "Use the 8-character ID from Remote Desk on the other PC."
      );
    } else {
      showConnectError("Enter a valid 8-character desk ID from the other person's Remote Desk window.");
    }
    return;
  }
  if (deviceId === state.myDeviceId) {
    showConnectError("That is your own desk ID.");
    return;
  }
  if (state.status === "connected" || state.status === "waiting") {
    showConnectError("Disconnect the current session first.");
    return;
  }
  if (!state.ws || state.ws.readyState !== WebSocket.OPEN) {
    showConnectError("Not connected to relay. On the tunnel PC, run start.bat first.");
    return;
  }
  const device = getValidDevices().find((d) => d.device_id === deviceId);
  if (device?.busy) {
    showConnectError(`Desk "${deviceId}" is busy.`);
    return;
  }
  showConnectError("");
  state.selectedDeviceId = deviceId;
  state.controlMode = getControlMode();
  wsSend({
    type: "session_request",
    device_id: deviceId,
    control_mode: state.controlMode,
  });
  setStatus("waiting");
}

function getControlMode() {
  const el = document.querySelector('input[name="controlMode"]:checked');
  return el?.value === "view" ? "view" : "control";
}

function updateInputModeBadge() {
  const badge = document.getElementById("inputModeBadge");
  const hint = document.getElementById("keyboardHint");
  if (badge) {
    badge.textContent = state.controlMode === "view" ? "View only" : "Control";
    badge.className = `mode-badge mode-badge--${state.controlMode}`;
  }
  if (hint) {
    hint.classList.toggle("hidden", state.controlMode === "view");
  }
}

function canSendInput() {
  return state.status === "connected" && state.controlMode === "control";
}

function sendInput(payload) {
  if (!canSendInput()) return;
  wsSend({ type: "input_event", ...payload });
}

function connectByIdFromInput() {
  connectToDevice(normalizeDeskId(dom.remoteIdInput?.value));
}

function escHtml(str) {
  return str.replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  }[c]));
}

// ---------------------------------------------------------------------------
// Input event forwarding
// ---------------------------------------------------------------------------
function getNormalizedCoords(canvas, event) {
  const rect = canvas.getBoundingClientRect();
  const x = (event.clientX - rect.left) / rect.width;
  const y = (event.clientY - rect.top) / rect.height;
  return { x: Math.max(0, Math.min(1, x)), y: Math.max(0, Math.min(1, y)) };
}

function buttonName(btn) {
  return ["left", "middle", "right"][btn] || "left";
}

// Mouse
const MOUSE_MOVE_MIN_MS = 25;

dom.remoteCanvas.addEventListener("mousemove", (e) => {
  if (!canSendInput()) return;
  const now = performance.now();
  if (now - state.lastMouseMoveAt < MOUSE_MOVE_MIN_MS) return;
  state.lastMouseMoveAt = now;
  const { x, y } = getNormalizedCoords(dom.remoteCanvas, e);
  sendInput({ event_type: "mouse_move", x, y });
});

dom.remoteCanvas.addEventListener("mousedown", (e) => {
  e.preventDefault();
  if (!canSendInput()) return;
  dom.remoteCanvas.focus();
  const { x, y } = getNormalizedCoords(dom.remoteCanvas, e);
  sendInput({ event_type: "mouse_down", x, y, button: buttonName(e.button) });
});

dom.remoteCanvas.addEventListener("mouseup", (e) => {
  if (!canSendInput()) return;
  const { x, y } = getNormalizedCoords(dom.remoteCanvas, e);
  sendInput({ event_type: "mouse_up", x, y, button: buttonName(e.button) });
});

dom.remoteCanvas.addEventListener("click", (e) => {
  if (state.status === "connected") dom.remoteCanvas.focus();
  if (!canSendInput()) return;
  const { x, y } = getNormalizedCoords(dom.remoteCanvas, e);
  sendInput({ event_type: "mouse_click", x, y, button: buttonName(e.button) });
});

dom.remoteCanvas.addEventListener("contextmenu", (e) => {
  e.preventDefault();
  if (!canSendInput()) return;
  const { x, y } = getNormalizedCoords(dom.remoteCanvas, e);
  sendInput({ event_type: "mouse_click", x, y, button: "right" });
});

dom.remoteCanvas.addEventListener("wheel", (e) => {
  e.preventDefault();
  if (!canSendInput()) return;
  const { x, y } = getNormalizedCoords(dom.remoteCanvas, e);
  sendInput({ event_type: "scroll", x, y, dx: e.deltaX, dy: -e.deltaY });
}, { passive: false });

// Keyboard — special keys + printable text (letters were broken: mapKey returned null for a-z)
const PYAUTOGUI_KEYS = {
  " ": "space", "Enter": "enter", "Escape": "esc", "Tab": "tab",
  "Backspace": "backspace", "Delete": "delete", "ArrowUp": "up",
  "ArrowDown": "down", "ArrowLeft": "left", "ArrowRight": "right",
  "Home": "home", "End": "end", "PageUp": "pageup", "PageDown": "pagedown",
  "Control": "ctrl", "Shift": "shift", "Alt": "alt", "Meta": "win",
  "F1": "f1", "F2": "f2", "F3": "f3", "F4": "f4", "F5": "f5",
  "F6": "f6", "F7": "f7", "F8": "f8", "F9": "f9", "F10": "f10",
  "F11": "f11", "F12": "f12",
};

function mapSpecialKey(key) {
  if (PYAUTOGUI_KEYS[key]) return PYAUTOGUI_KEYS[key];
  if (key.length > 1) return key.toLowerCase();
  return null;
}

function isTypingTarget(el) {
  if (!el) return false;
  const tag = el.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || el.isContentEditable;
}

function handleKeyDown(e) {
  if (!canSendInput()) return;
  if (isTypingTarget(e.target) && e.target !== dom.remoteCanvas) return;

  if (e.key === "Dead" || e.key === "Process" || e.key === "Unidentified") return;

  e.preventDefault();
  e.stopPropagation();

  const special = mapSpecialKey(e.key);
  const mod = e.ctrlKey || e.metaKey || e.altKey;

  if (mod) {
    const keys = [];
    if (e.ctrlKey || e.metaKey) keys.push("ctrl");
    if (e.shiftKey) keys.push("shift");
    if (e.altKey) keys.push("alt");
    if (e.key.length === 1) {
      keys.push(e.key.toLowerCase());
      sendInput({ event_type: "hotkey", keys });
      return;
    }
    if (special) {
      sendInput({ event_type: "key_down", key: special });
      return;
    }
  }

  if (special) {
    sendInput({ event_type: "key_down", key: special });
    return;
  }

  if (e.key.length === 1) {
    sendInput({ event_type: "text", text: e.key });
  }
}

function handleKeyUp(e) {
  if (!canSendInput()) return;
  if (isTypingTarget(e.target) && e.target !== dom.remoteCanvas) return;

  const special = mapSpecialKey(e.key);
  if (special) {
    e.preventDefault();
    sendInput({ event_type: "key_up", key: special });
  }
}

function enableInputCapture(on) {
  if (on) {
    document.addEventListener("keydown", handleKeyDown, true);
    document.addEventListener("keyup", handleKeyUp, true);
  } else {
    document.removeEventListener("keydown", handleKeyDown, true);
    document.removeEventListener("keyup", handleKeyUp, true);
  }
}

document.querySelectorAll('input[name="controlMode"]').forEach((radio) => {
  radio.addEventListener("change", () => {
    state.controlMode = getControlMode();
    updateInputModeBadge();
  });
});

// ---------------------------------------------------------------------------
// UI controls
// ---------------------------------------------------------------------------
dom.disconnectBtn.addEventListener("click", () => {
  wsSend({ type: "stop_session" });
  stopFPSCounter();
  enableInputCapture(false);
  setStatus("ended");
  state.sessionId = null;
});

dom.refreshBtn.addEventListener("click", () => {
  wsSend({ type: "get_devices" });
});

dom.connectByIdBtn?.addEventListener("click", connectByIdFromInput);
dom.remoteIdInput?.addEventListener("keydown", (e) => {
  if (e.key === "Enter") connectByIdFromInput();
});
dom.copyMyIdBtn?.addEventListener("click", () => copyDeskId(state.myDeviceId, dom.copyMyIdBtn));
dom.headerCopyMyId?.addEventListener("click", () => copyDeskId(state.myDeviceId, dom.headerCopyMyId));

dom.msgBackBtn.addEventListener("click", () => {
  state.sessionId = null;
  state.selectedDeviceId = null;
  enableInputCapture(false);
  setStatus("connected-idle");
  renderDeviceList();
});

// ---------------------------------------------------------------------------
// Boot
// ---------------------------------------------------------------------------
initFromUrl();
setStatus("disconnected");
connectWebSocket();

console.log("[RemoteDesk] Viewer loaded.");
