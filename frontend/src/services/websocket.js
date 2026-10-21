import { WS_URL } from "../utils/constants";

// One shared socket for the whole app: every component subscribes to the same
// connection instead of opening its own, and reconnect is handled centrally.
let socket = null;
let reconnectTimer = null;
let shouldReconnect = true;
const listeners = new Set();

function emit(event, payload) {
  listeners.forEach((listener) => {
    try {
      listener(event, payload);
    } catch (error) {
      console.error("WebSocket listener failed", error);
    }
  });
}

function scheduleReconnect() {
  if (!shouldReconnect || reconnectTimer) return;
  reconnectTimer = setTimeout(() => {
    reconnectTimer = null;
    connectWebSocket();
  }, 3000);
}

export function connectWebSocket() {
  if (socket && (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING)) {
    return socket;
  }

  shouldReconnect = true;
  try {
    socket = new WebSocket(WS_URL);
  } catch (error) {
    emit("connection", { status: "disconnected" });
    scheduleReconnect();
    return null;
  }

  socket.onopen = () => emit("connection", { status: "connected" });
  socket.onclose = () => {
    emit("connection", { status: "disconnected" });
    scheduleReconnect();
  };
  socket.onerror = () => emit("connection", { status: "error" });
  socket.onmessage = (raw) => {
    try {
      const payload = JSON.parse(raw.data);
      emit("message", payload);
    } catch {
      /* ignore malformed frames */
    }
  };

  return socket;
}

export function disconnectWebSocket() {
  shouldReconnect = false;
  if (reconnectTimer) {
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }
  if (socket) {
    socket.close();
    socket = null;
  }
}

export function subscribeToWebSocket(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}
