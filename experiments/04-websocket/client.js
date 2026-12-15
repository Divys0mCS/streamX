"use strict";
const el = id => document.getElementById(id);
let socket, timer, watchdog, intentional = true, attempts = 0;

const pending = new Map();

function append(id, item) {
  const list = el(id);
  list.prepend(item);
  if (list.children.length > 80) list.lastChild.remove();
}

function timeline(message) {
  const item = document.createElement("li");
  item.textContent = message;
  item.append(clock());
  append("timeline", item);
}

function clock() {
  const stamp = document.createElement("time");
  stamp.textContent = new Date().toTimeString().slice(0, 8);
  return stamp;
}

function log(id, event) {
  const item = document.createElement("li");
  const button = document.createElement("button");
  button.className = "entry";
  button.append(clock(), event.type);
  const detail = document.createElement("div");
  detail.textContent = event.payload.text ?? event.payload.code ?? event.sender_id ?? event.payload.ping_id;
  button.append(detail);
  button.onclick = () => {
    document.querySelector(".entry[aria-pressed=true]")?.setAttribute("aria-pressed","false");
    button.setAttribute("aria-pressed","true");
    el("json").textContent = JSON.stringify(event, null, 2);
  };
  item.append(button);
  append(id, item);
  if (el("json").textContent === "Select an event") button.click();
}

el("clear").onclick = () => {
  for (const id of ["incoming", "outgoing", "timeline"]) el(id).replaceChildren();
  el("json").textContent = "Select an event";
};

function receive(raw) {
  let event;
  try {
    event = JSON.parse(raw);
  } catch {
    return null;
  }
  if (event?.v !== 1 || typeof event.type !== "string" ||
      typeof event.event_id !== "string" || typeof event.sender_id !== "string" ||
      typeof event.server_time !== "string" || !event.payload || typeof event.payload !== "object") return null;
  const p = event.payload;
  switch (event.type) {
    case "connection.accepted":
      if (!Number.isInteger(p.interval_ms) || p.interval_ms < 100 || p.interval_ms > 60000) return null;
      return Number.isInteger(p.count) ? event : null;
    case "connection.left":
    case "connection.joined":
      return Number.isInteger(p.count) ? event : null;
    case "message.received":
      return typeof p.text === "string" && typeof p.request_id === "string" ? event : null;
    case "heartbeat.ping":
      return event;
    case "error":
      return typeof p.code === "string" ? event : null;
    default:
      return null;
  }
}
function send(type, payload) {
  if (socket?.readyState !== WebSocket.OPEN || socket.bufferedAmount > 16384) {
    el("error").textContent = "Socket unavailable or busy.";
    return false;
  }
  const event = {v:1, type, event_id:crypto.randomUUID(), payload};
  const wire = JSON.stringify(event);
  if (type === "message.send") {
    if (pending.size >= 32) pending.delete(pending.keys().next().value);
    pending.set(event.event_id, performance.now());
  }
  socket.send(wire);
  log("outgoing", event);
  return true;
}

function watch(ws, interval) {
  clearTimeout(watchdog);
  watchdog = setTimeout(() => {
    if (socket === ws) ws.close(4001, "Heartbeat timeout");
  }, interval * 3);
}

function connect() {
  if (intentional || socket) return;
  el("connect").disabled = true;
  el("disconnect").disabled = false;
  el("status").textContent = "Connecting";
  el("error").textContent = "";
  timeline("Opening connection");
  const ws = new WebSocket("ws://" + location.host + "/ws");
  socket = ws;
  let interval;
  ws.onmessage = ({data}) => {
    if (intentional || socket !== ws) return;
    const arrived = performance.now();
    const event = receive(data);
    if (!event) {
      el("error").textContent = "Invalid server event";
      return;
    }
    if (event.type === "message.received" && event.sender_id === el("identity").textContent) {
      const sent = pending.get(event.payload.request_id);
      if (sent !== undefined) {
        el("latency").textContent = (arrived - sent).toFixed(2) + " ms";
        pending.delete(event.payload.request_id);
      }
    }
    if (event.type.startsWith("connection.")) {
      timeline(event.type + " · " + event.sender_id.slice(0,8) + " · clients " + event.payload.count);
    }
    log("incoming", event);
    const {type,payload} = event;
    if (type.startsWith("connection.")) el("count").textContent = payload.count;
    if (type === "connection.accepted") {
      el("identity").textContent = event.sender_id;
      el("status").textContent = "Connected";
      el("status").classList.add("online");
      el("send").disabled = false;
      el("retry").textContent = attempts ? "Reconnected" : "Idle";
      interval = payload.interval_ms;
      el("beat").textContent = "Awaiting ping";
      watch(ws, interval);
    } else if (type === "heartbeat.ping") {
      if (send("heartbeat.pong", {ping_id:event.event_id})) {
        el("beat").textContent = "Pong sent " + new Date().toLocaleTimeString();
        attempts = 0;
        watch(ws, interval);
      }
    } else if (type === "error") {
      el("error").textContent = payload.code;
    }
  };
  ws.onerror = () => { el("error").textContent = "Connection error. Check the local server."; };
  ws.onclose = event => {
    clearTimeout(watchdog);
    socket = null;
    el("send").disabled = true;
    el("identity").textContent = "—";
    el("beat").textContent = "Idle";
    el("count").textContent = "0";
    el("status").textContent = "Disconnected";
    el("status").classList.remove("online");
    pending.clear();
    el("latency").textContent = "—";
    timeline("Close " + event.code);
    if (!intentional) el("error").textContent = "Unexpected disconnect (" + event.code + ")";
    if (intentional || attempts >= 6) {
      el("retry").textContent = intentional ? "Idle" : "Stopped after 6 retries";
      el("connect").disabled = false;
      el("disconnect").disabled = true;
      return;
    }
    const ceiling = Math.min(8000, 500 * 2 ** attempts++);
    const delay = Math.round(ceiling * (0.5 + Math.random() * 0.5));
    el("retry").textContent = "Retry " + attempts + " in " + delay + " ms";
    timeline(el("retry").textContent);
    timer = setTimeout(connect, delay);
  };
}

el("connect").onclick = () => { intentional = false; attempts = 0; connect(); };
el("disconnect").onclick = () => {
  intentional = true;
  clearTimeout(timer);
  clearTimeout(watchdog);
  el("retry").textContent = "Idle";
  el("disconnect").disabled = true;
  if (socket) socket.close(1000, "User disconnect");
  else el("connect").disabled = false;
};
document.querySelector("form").onsubmit = event => {
  event.preventDefault();
  const text = el("text").value.trim();
  if (text && send("message.send", {text})) el("text").value = "";
};
