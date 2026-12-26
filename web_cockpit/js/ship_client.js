// Spaceship Sim V3 — Shared Realtime Ship API Client (ADR-047 / ADR-048)
// Zero external dependencies; first-message WebSocket auth; sparse delta reconstruction.
import { reasonLabel } from "./labels.js";
export { reasonLabel };

const STORAGE_TOKEN = "ssv3_api_token";
const STORAGE_SHIP = "ssv3_active_ship";
const STORAGE_PALETTE = "ssv3_palette";
const STORAGE_TEXT_SCALE = "ssv3_text_scale";
const VALID_SCALES = ["0.95", "1", "1.15", "1.2", "1.3", "1.35", "1.45"];

export function setTextScale(scale) {
  const rawStr = String(scale ?? "1").trim();
  if (VALID_SCALES.includes(rawStr)) {
    localStorage.setItem(STORAGE_TEXT_SCALE, rawStr);
    document.documentElement.style.setProperty("--ui-scale", rawStr);
    document.documentElement.dataset.textScale = rawStr;
    window.dispatchEvent(new CustomEvent("ssv3-text-scale", { detail: rawStr }));
    return rawStr;
  }
  const num = Number(scale);
  let val = "1";
  if (Number.isFinite(num)) {
    if (num >= 1.40) val = "1.45";
    else if (num >= 1.33) val = "1.35";
    else if (num >= 1.25) val = "1.3";
    else if (num >= 1.18) val = "1.2";
    else if (num >= 1.08) val = "1.15";
    else if (num <= 0.97) val = "0.95";
  }
  localStorage.setItem(STORAGE_TEXT_SCALE, val);
  document.documentElement.style.setProperty("--ui-scale", val);
  document.documentElement.dataset.textScale = val;
  window.dispatchEvent(new CustomEvent("ssv3-text-scale", { detail: val }));
  return val;
}

export function getTextScale() {
  const raw = localStorage.getItem(STORAGE_TEXT_SCALE) || "1";
  return VALID_SCALES.includes(raw) ? raw : "1";
}

export function applyDelta(base, changed) {
  if (!base || typeof base !== "object" || Array.isArray(base)) {
    return structuredClone(changed);
  }
  const out = { ...base };
  const dels = Array.isArray(changed?.__del__) ? changed.__del__ : [];
  for (const dk of dels) {
    delete out[dk];
  }
  for (const [k, dv] of Object.entries(changed || {})) {
    if (k === "__del__") continue;
    if (
      dv && typeof dv === "object" && !Array.isArray(dv) &&
      out[k] && typeof out[k] === "object" && !Array.isArray(out[k])
    ) {
      out[k] = applyDelta(out[k], dv);
    } else {
      out[k] = structuredClone(dv);
    }
  }
  return out;
}

export async function loadThemeTokens() {
  setTextScale(getTextScale());
  const saved = localStorage.getItem(STORAGE_PALETTE) || "DEFAULT";
  setPalette(saved);
  try {
    const resp = await fetch("/api/v1/theme/tokens.json", { cache: "no-store" });
    if (!resp.ok) return null;
    const data = await resp.json();
    window.__SSV3_TOKENS__ = data;
    applyPaletteTokens(saved);
    return data;
  } catch {
    return null;
  }
}

export function applyPaletteTokens(mode) {
  const m = ["DEFAULT", "HIGH_CONTRAST", "TRITANOPIA"].includes(mode) ? mode : "DEFAULT";
  document.documentElement.dataset.palette = m;
  const pal = window.__SSV3_TOKENS__?.palettes?.[m];
  if (!pal) return;
  const root = document.documentElement.style;
  const map = {
    bg_void: "--bg-void",
    bg_panel: "--bg-panel",
    bg_elevated: "--bg-elevated",
    bg_button: "--bg-button",
    bg_button_hover: "--bg-button-hover",
    bg_button_pressed: "--bg-button-pressed",
    bg_button_disabled: "--bg-button-disabled",
    border_muted: "--border-muted",
    border_focus: "--border-focus",
    ink: "--ink",
    muted: "--muted",
    accent_teal: "--accent-teal",
    accent_cyan: "--accent-cyan",
    accent_amber: "--accent-amber",
    accent_lavender: "--accent-lavender",
    accent_green: "--accent-green",
    danger: "--danger",
    alert_red: "--alert-red",
  };
  for (const [k, cssVar] of Object.entries(map)) {
    if (pal[k]) root.setProperty(cssVar, pal[k]);
  }
}

export function setPalette(mode) {
  const m = ["DEFAULT", "HIGH_CONTRAST", "TRITANOPIA"].includes(mode) ? mode : "DEFAULT";
  localStorage.setItem(STORAGE_PALETTE, m);
  applyPaletteTokens(m);
  window.dispatchEvent(new CustomEvent("ssv3-palette", { detail: m }));
  return m;
}

export function getPalette() {
  return localStorage.getItem(STORAGE_PALETTE) || "DEFAULT";
}

export class ShipClient extends EventTarget {
  constructor(topics = ["summary"]) {
    super();
    this.topics = [...topics];
    this.token = (
      sessionStorage.getItem(STORAGE_TOKEN) ||
      localStorage.getItem(STORAGE_TOKEN) ||
      localStorage.getItem("pu_ceres_bearer_token") ||
      ""
    );
    this.principal = null;
    this.ships = [];
    this.activeShipId = localStorage.getItem(STORAGE_SHIP) || localStorage.getItem("pu_ceres_ship_id") || "";
    this.state = {};
    this.topicState = new Map();
    this.events = [];
    this.connected = false;
    this.simOnline = true;
    this.epoch = null;
    this.lastRxAt = 0;
    this.ws = null;
    this.mySimSessions = {};
    this._cmdSeq = 0;
    this._pendingCmds = new Map();
    this._reconnectDelay = 400;
    this._reconnectTimer = null;
    this._hbTimer = null;
    this._authBlocked = false;
    this.hz = 15;
  }

  async init() {
    await loadThemeTokens();
    const params = new URLSearchParams(window.location.search);
    const hashParams = new URLSearchParams(window.location.hash ? window.location.hash.slice(1) : "");
    const urlPalette = hashParams.get("palette") || params.get("palette");
    if (urlPalette) setPalette(urlPalette.toUpperCase());
    const urlScale = hashParams.get("scale") || params.get("scale");
    if (urlScale) setTextScale(urlScale);
    const urlShip = hashParams.get("ship") || params.get("ship");
    if (urlShip) {
      this.activeShipId = urlShip;
      localStorage.setItem(STORAGE_SHIP, urlShip);
    }
    const pin = hashParams.get("pin") || params.get("pin");
    const urlToken = hashParams.get("token") || params.get("token");
    if (pin || urlToken || hashParams.has("token") || hashParams.has("pin")) {
      // Immediately scrub sensitive query/hash params from browser URL bar
      const cleanUrl = window.location.pathname;
      window.history.replaceState({}, "", cleanUrl);
    }
    const isolatedPin = Boolean(pin && window.location.pathname !== "/");
    if (pin) {
      await this.claimPin(pin, { sessionOnly: isolatedPin });
    } else if (urlToken) {
      this.setToken(urlToken, { sessionOnly: window.location.pathname !== "/" });
    }

    if (this.token) {
      await this.bootstrapAuth();
    } else {
      this.dispatchEvent(new CustomEvent("auth-needed"));
    }
  }

  setToken(token, { sessionOnly = false } = {}) {
    this.token = String(token || "").trim();
    this._authBlocked = false;
    if (this.token) {
      sessionStorage.setItem(STORAGE_TOKEN, this.token);
      if (!sessionOnly) {
        localStorage.setItem(STORAGE_TOKEN, this.token);
      }
    } else {
      sessionStorage.removeItem(STORAGE_TOKEN);
      localStorage.removeItem(STORAGE_TOKEN);
    }
  }

  async apiFetch(path, { method = "GET", body = null, auth = true } = {}) {
    const headers = { Accept: "application/json" };
    if (body !== null) headers["Content-Type"] = "application/json";
    if (auth && this.token) headers["Authorization"] = `Bearer ${this.token}`;
    const resp = await fetch(path, {
      method,
      headers,
      body: body !== null ? JSON.stringify(body) : undefined,
      cache: "no-store",
    });
    const data = await resp.json().catch(() => ({}));
    return { ok: resp.ok, status: resp.status, data };
  }

  async claimPin(pin, opts = {}) {
    const res = await this.apiFetch("/api/v1/pair/claim", {
      method: "POST",
      body: { pin: String(pin).trim() },
      auth: false,
    });
    if (!res.ok || !res.data?.token) {
      this.dispatchEvent(new CustomEvent("toast", { detail: { text: `Pairing failed: ${reasonLabel(res.data?.error || res.status)}`, kind: "err" } }));
      return false;
    }
    this.setToken(res.data.token, opts);
    this.dispatchEvent(new CustomEvent("toast", { detail: { text: `Paired as ${res.data.label}`, kind: "ok" } }));
    return true;
  }

  async createPin(opts) {
    return this.apiFetch("/api/v1/pair/create", { method: "POST", body: opts });
  }

  async bootstrapAuth() {
    const me = await this.apiFetch("/api/v1/me");
    if (!me.ok) {
      this.principal = null;
      this.dispatchEvent(new CustomEvent("auth-needed"));
      return false;
    }
    this.principal = me.data;
    this.mySimSessions = { ...(me.data?.sim_sessions || {}) };
    const sh = await this.apiFetch("/api/v1/ships");
    if (sh.ok && Array.isArray(sh.data?.ships)) {
      this.ships = sh.data.ships;
      const ids = this.ships.map((s) => s.ship_id);
      if (!ids.includes(this.activeShipId) && ids.length > 0) {
        this.activeShipId = ids[0];
        localStorage.setItem(STORAGE_SHIP, this.activeShipId);
      }
      const activeMeta = this.ships.find((s) => s.ship_id === this.activeShipId);
      if (activeMeta && typeof activeMeta.sim_online === "boolean") {
        this.simOnline = activeMeta.sim_online;
      }
    }
    this.dispatchEvent(new CustomEvent("principal", { detail: this.principal }));
    this.dispatchEvent(new CustomEvent("ships", { detail: this.ships }));
    // Fetch immediate snapshot so first paint is instant even before WS finishes handshake
    if (this.activeShipId) {
      const snapRes = await this.apiFetch(`/api/v1/ships/${encodeURIComponent(this.activeShipId)}/snapshot`);
      if (snapRes.ok && snapRes.data) {
        this.state = snapRes.data;
        if (snapRes.data.epoch) this.epoch = snapRes.data.epoch;
        this._syncAlertClass();
        this.dispatchEvent(new CustomEvent("state", { detail: this.state }));
      }
    }
    this.connectWs();
    return true;
  }

  async selectShip(shipId) {
    if (!shipId || shipId === this.activeShipId) return;
    const prev = this.activeShipId;
    this.activeShipId = shipId;
    localStorage.setItem(STORAGE_SHIP, shipId);
    this.state = {};
    this.epoch = null;
    this.topicState.clear();
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      if (prev) this.ws.send(JSON.stringify({ type: "unsubscribe", ship_id: prev }));
      this._subscribeActive();
    }
    this.dispatchEvent(new CustomEvent("ship-changed", { detail: shipId }));
    if (this.token) {
      const snapRes = await this.apiFetch(`/api/v1/ships/${encodeURIComponent(shipId)}/snapshot`);
      if (snapRes.ok && snapRes.data && this.activeShipId === shipId) {
        this.state = snapRes.data;
        if (snapRes.data.epoch) this.epoch = snapRes.data.epoch;
        this._syncAlertClass();
        this.dispatchEvent(new CustomEvent("state", { detail: this.state }));
      }
    }
  }

  _stopHeartbeat() {
    if (this._hbTimer) {
      clearInterval(this._hbTimer);
      this._hbTimer = null;
    }
  }

  _startHeartbeat(ws) {
    this._stopHeartbeat();
    this.lastRxAt = performance.now();
    this._hbTimer = setInterval(() => {
      if (this.ws !== ws || ws.readyState !== WebSocket.OPEN) {
        this._stopHeartbeat();
        return;
      }
      if (performance.now() - this.lastRxAt > 4500) {
        try { ws.close(); } catch {}
        return;
      }
      try {
        ws.send(JSON.stringify({ type: "ping", ts: Date.now() }));
      } catch {}
    }, 2000);
  }

  _syncControlSession(shipId, sessionVal) {
    if (!shipId) return;
    if (sessionVal) {
      this.mySimSessions[shipId] = sessionVal;
      if (this.principal?.sim_sessions) this.principal.sim_sessions[shipId] = sessionVal;
    } else {
      delete this.mySimSessions[shipId];
      if (this.principal?.sim_sessions) delete this.principal.sim_sessions[shipId];
    }
  }

  connectWs() {
    if (this._reconnectTimer) {
      clearTimeout(this._reconnectTimer);
      this._reconnectTimer = null;
    }
    this._stopHeartbeat();
    if (this.ws) {
      try { this.ws.close(); } catch {}
    }
    this._markDisconnected();
    if (!this.token) return;
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const ws = new WebSocket(`${proto}//${window.location.host}/ws/v1/stream`);
    this.ws = ws;

    ws.addEventListener("open", () => {
      if (this.ws !== ws) return;
      // First-message token auth (never passing secrets in WS URL)
      ws.send(JSON.stringify({ type: "auth", token: this.token }));
    });

    ws.addEventListener("message", (ev) => {
      if (this.ws !== ws) return;
      this.lastRxAt = performance.now();
      let msg;
      try { msg = JSON.parse(ev.data); } catch { return; }
      if (msg.type === "pong") {
        return;
      }
      if (msg.type === "auth_ok") {
        this.connected = true;
        this._reconnectDelay = 400;
        if (msg.sim_sessions && typeof msg.sim_sessions === "object") {
          this.mySimSessions = { ...msg.sim_sessions };
          if (this.principal) this.principal.sim_sessions = { ...msg.sim_sessions };
        }
        if (msg.sim_online && typeof msg.sim_online === "object" && this.activeShipId) {
          if (typeof msg.sim_online[this.activeShipId] === "boolean") {
            this.simOnline = msg.sim_online[this.activeShipId];
          }
        }
        this._startHeartbeat(ws);
        this.dispatchEvent(new CustomEvent("connection", { detail: true }));
        this.dispatchEvent(new CustomEvent("sim-link", { detail: { shipId: this.activeShipId, online: this.simOnline, epoch: this.epoch } }));
        this._subscribeActive();
      } else if (msg.type === "auth_error") {
        this.connected = false;
        this._authBlocked = true;
        this._stopHeartbeat();
        try { ws.close(); } catch {}
        this.dispatchEvent(new CustomEvent("connection", { detail: false }));
        this.dispatchEvent(new CustomEvent("auth-needed"));
      } else if (msg.type === "sim_link" && (!this.activeShipId || msg.ship_id === this.activeShipId)) {
        const online = Boolean(msg.online);
        const prevOnline = this.simOnline;
        this.simOnline = online;
        if (!online) {
          if (prevOnline) {
            this.dispatchEvent(new CustomEvent("toast", { detail: { text: "Simulation bridge offline — waiting for reconnect", kind: "err" } }));
          }
        } else {
          if (msg.epoch && this.epoch && msg.epoch !== this.epoch) {
            this.state = {};
            this.topicState.clear();
            this._syncControlSession(msg.ship_id, null);
            this.epoch = msg.epoch;
            this.dispatchEvent(new CustomEvent("toast", { detail: { text: "Simulation restarted — resynced to new epoch", kind: "ok" } }));
          } else if (!prevOnline) {
            this.dispatchEvent(new CustomEvent("toast", { detail: { text: "Simulation bridge reconnected", kind: "ok" } }));
          }
        }
        this.dispatchEvent(new CustomEvent("sim-link", { detail: { shipId: msg.ship_id, online, epoch: msg.epoch || this.epoch, reason: msg.reason } }));
        if (this.state && Object.keys(this.state).length) {
          this.dispatchEvent(new CustomEvent("state", { detail: this.state }));
        }
      } else if (msg.type === "handoff_notice" && (!this.activeShipId || msg.ship_id === this.activeShipId)) {
        if (msg.to_session) this._syncControlSession(msg.ship_id, msg.to_session);
        const seatName = String(msg.seat || "").toUpperCase();
        const fromWho = msg.from_label || msg.from_session || "crew";
        this.dispatchEvent(new CustomEvent("toast", { detail: { text: `Incoming ${seatName} handoff offered by ${fromWho}`, kind: "ok" } }));
        this.dispatchEvent(new CustomEvent("handoff-notice", { detail: msg }));
        if (this.state && Object.keys(this.state).length) {
          this.dispatchEvent(new CustomEvent("state", { detail: this.state }));
        }
      } else if (msg.type === "telemetry" && msg.ship_id === this.activeShipId) {
        if (msg.epoch) {
          if (this.epoch && msg.epoch !== this.epoch) {
            this.state = {};
            this.topicState.clear();
            this._syncControlSession(msg.ship_id, null);
            this.dispatchEvent(new CustomEvent("toast", { detail: { text: "Simulation epoch changed — resynced", kind: "ok" } }));
          }
          this.epoch = msg.epoch;
        }
        const payload = msg.mode === "full" ? msg.data : msg.changed;
        if (payload && typeof payload === "object") {
          const nextOnline = Object.prototype.hasOwnProperty.call(payload, "sim_online")
            ? Boolean(payload.sim_online)
            : this.simOnline;
          if (Object.prototype.hasOwnProperty.call(payload, "control_session")) {
            if (payload.control_session || nextOnline) {
              this._syncControlSession(msg.ship_id, payload.control_session);
            }
          }
          if (Object.prototype.hasOwnProperty.call(payload, "sim_online")) {
            if (nextOnline !== this.simOnline) {
              this.simOnline = nextOnline;
              this.dispatchEvent(new CustomEvent("sim-link", { detail: { shipId: msg.ship_id, online: nextOnline, epoch: this.epoch } }));
            }
          }
        }
        if (msg.mode === "full" && msg.data) {
          this.topicState.set(msg.topic, msg.data);
          this.state = { ...this.state, ...msg.data };
        } else if (msg.mode === "delta" && msg.changed) {
          this.topicState.set(msg.topic, applyDelta(this.topicState.get(msg.topic) || {}, msg.changed));
          this.state = applyDelta(this.state, msg.changed);
        }
        this._syncAlertClass();
        this.dispatchEvent(new CustomEvent("state", { detail: this.state }));
        this.dispatchEvent(new CustomEvent("topic", { detail: {
          topic: msg.topic, shipId: msg.ship_id, state: this.topicState.get(msg.topic),
        }}));
      } else if (msg.type === "event" && msg.ship_id === this.activeShipId) {
        this.events.push(msg.event);
        if (this.events.length > 120) this.events.shift();
        this.dispatchEvent(new CustomEvent("ship-event", { detail: msg.event }));
      } else if (msg.type === "cmd_ack") {
        if (msg.session && this.activeShipId) {
          this._syncControlSession(this.activeShipId, msg.session);
        }
        const p = this._pendingCmds.get(msg.cmd_id);
        if (p) {
          this._pendingCmds.delete(msg.cmd_id);
          p.resolve(msg);
        }
      }
    });

    ws.addEventListener("close", (ev) => {
      if (this.ws !== ws) return;
      this._stopHeartbeat();
      this._markDisconnected();
      if (ev?.code === 4401 || this._authBlocked) {
        this._authBlocked = true;
        this.token = "";
        sessionStorage.removeItem(STORAGE_TOKEN);
        this.dispatchEvent(new CustomEvent("auth-needed"));
        return;
      }
      if (this.token) {
        this._reconnectTimer = setTimeout(() => {
          this._reconnectDelay = Math.min(4000, this._reconnectDelay * 1.5);
          this.connectWs();
        }, this._reconnectDelay);
      }
    });
  }

  _markDisconnected() {
    const wasConnected = this.connected;
    this.connected = false;
    this._stopHeartbeat();
    this.topicState.clear();
    for (const [, pending] of this._pendingCmds) {
      pending.resolve({ ok: false, error: "ws_closed" });
    }
    this._pendingCmds.clear();
    if (wasConnected) this.dispatchEvent(new CustomEvent("connection", { detail: false }));
  }

  _subscribeActive() {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN || !this.activeShipId) return;
    this.ws.send(JSON.stringify({
      type: "subscribe",
      ship_id: this.activeShipId,
      topics: this.topics,
      hz: this.hz,
    }));
  }

  _syncAlertClass() {
    const cond = String(this.state?.alert_condition || "GREEN").toUpperCase();
    document.body.classList.toggle("alert-red", cond === "RED");
  }

  async sendAction(action, payload = {}) {
    if (!this.activeShipId) return { ok: false, error: "no_ship" };
    if (this.ws && this.ws.readyState === WebSocket.OPEN && this.connected) {
      const cmd_id = `c${++this._cmdSeq}`;
      return new Promise((resolve) => {
        const timer = setTimeout(() => {
          this._pendingCmds.delete(cmd_id);
          resolve({ ok: false, error: "timeout" });
        }, 3500);
        this._pendingCmds.set(cmd_id, {
          resolve: (res) => { clearTimeout(timer); resolve(res); },
        });
        this.ws.send(JSON.stringify({
          type: "cmd",
          cmd_id,
          ship_id: this.activeShipId,
          action,
          payload,
        }));
      });
    }
    const res = await this.apiFetch(`/api/v1/ships/${encodeURIComponent(this.activeShipId)}/actions`, {
      method: "POST",
      body: { type: action, ...payload },
    });
    return res.data || { ok: false, error: `http_${res.status}` };
  }

  async claimSeat(seat, claim = true) {
    if (!this.activeShipId) return { ok: false, error: "no_ship" };
    const op = claim ? "claim" : "release";
    const res = await this.apiFetch(`/api/v1/ships/${encodeURIComponent(this.activeShipId)}/seats/${encodeURIComponent(seat)}/${op}`, {
      method: "POST",
      body: {},
    });
    const out = res.data || { ok: false, error: `http_${res.status}` };
    const simSess = out.ack?.session || out.session;
    if (simSess) this._syncControlSession(this.activeShipId, simSess);
    if (!out.ok) {
      const why = reasonLabel(out.ack?.reason || out.error || "denied");
      this.dispatchEvent(new CustomEvent("toast", { detail: { text: `${seat.toUpperCase()}: ${why}`, kind: "err" } }));
    } else {
      this.dispatchEvent(new CustomEvent("toast", { detail: { text: `${seat.toUpperCase()} ${claim ? "ACTIVE (YOUR STATION)" : "RELEASED"}`, kind: "ok" } }));
    }
    return out;
  }

  mySessionId(shipId = this.activeShipId) {
    if (!shipId) return null;
    return this.mySimSessions[shipId] || null;
  }

  holdsSeat(seat, snapshot = null) {
    const s = snapshot || this.state || {};
    const owner = s.seat_owners?.[seat];
    if (!owner) return false;
    const mySess = this.mySessionId(this.activeShipId);
    return Boolean(mySess && owner === mySess);
  }

  incomingHandoffs(snapshot = null) {
    const s = snapshot || this.state || {};
    const offers = s.handoff_offers || {};
    const mySess = this.mySessionId(this.activeShipId);
    if (!mySess) return [];
    const out = [];
    for (const [seat, pair] of Object.entries(offers)) {
      if (pair && pair.to === mySess) {
        out.push({ seat, from: pair.from, to: pair.to });
      }
    }
    return out;
  }

  outgoingHandoffs(snapshot = null) {
    const s = snapshot || this.state || {};
    const offers = s.handoff_offers || {};
    const mySess = this.mySessionId(this.activeShipId);
    if (!mySess) return [];
    const out = [];
    for (const [seat, pair] of Object.entries(offers)) {
      if (pair && pair.from === mySess) {
        out.push({ seat, from: pair.from, to: pair.to });
      }
    }
    return out;
  }

  async fetchCrew() {
    if (!this.activeShipId) return { ok: false, data: null };
    const res = await this.apiFetch(`/api/v1/ships/${encodeURIComponent(this.activeShipId)}/crew`);
    if (res.ok && res.data) {
      if (Object.prototype.hasOwnProperty.call(res.data, "my_session")) {
        this._syncControlSession(this.activeShipId, res.data.my_session);
      }
      if (typeof res.data.sim_online === "boolean") {
        this.simOnline = res.data.sim_online;
      }
    }
    return res;
  }

  async offerHandoff(seat, { toPrincipalId = null, toSession = null } = {}) {
    if (!this.activeShipId) return { ok: false, error: "no_ship" };
    const body = {};
    if (toPrincipalId) body.to_principal_id = toPrincipalId;
    if (toSession) body.to_session = toSession;
    const res = await this.apiFetch(
      `/api/v1/ships/${encodeURIComponent(this.activeShipId)}/seats/${encodeURIComponent(seat)}/handoff`,
      { method: "POST", body }
    );
    const out = res.data || { ok: false, error: `http_${res.status}` };
    const simSess = out.ack?.session || out.session;
    if (simSess) this._syncControlSession(this.activeShipId, simSess);
    if (!out.ok) {
      const why = reasonLabel(out.ack?.reason || out.error || "denied");
      this.dispatchEvent(new CustomEvent("toast", { detail: { text: `${seat.toUpperCase()} HANDOFF: ${why}`, kind: "err" } }));
    } else {
      this.dispatchEvent(new CustomEvent("toast", { detail: { text: `${seat.toUpperCase()} handoff offered — awaiting relief`, kind: "ok" } }));
    }
    return out;
  }

  async acceptHandoff(seat) {
    if (!this.activeShipId) return { ok: false, error: "no_ship" };
    const res = await this.apiFetch(
      `/api/v1/ships/${encodeURIComponent(this.activeShipId)}/seats/${encodeURIComponent(seat)}/handoff/accept`,
      { method: "POST", body: {} }
    );
    const out = res.data || { ok: false, error: `http_${res.status}` };
    const simSess = out.ack?.session || out.session;
    if (simSess) this._syncControlSession(this.activeShipId, simSess);
    if (!out.ok) {
      const why = reasonLabel(out.ack?.reason || out.error || "denied");
      this.dispatchEvent(new CustomEvent("toast", { detail: { text: `${seat.toUpperCase()} ACCEPT: ${why}`, kind: "err" } }));
    } else {
      this.dispatchEvent(new CustomEvent("toast", { detail: { text: `${seat.toUpperCase()} HANDOFF ACCEPTED — YOUR STATION`, kind: "ok" } }));
    }
    return out;
  }

  async resyncNow() {
    if (this.ws && this.ws.readyState === WebSocket.OPEN && this.connected) {
      this.ws.send(JSON.stringify({ type: "resync", ship_id: this.activeShipId || "" }));
    } else if (this.token) {
      this.connectWs();
    }
    if (this.activeShipId) {
      const snapRes = await this.apiFetch(`/api/v1/ships/${encodeURIComponent(this.activeShipId)}/snapshot`);
      if (snapRes.ok && snapRes.data) {
        this.state = snapRes.data;
        if (snapRes.data.epoch) this.epoch = snapRes.data.epoch;
        this._syncAlertClass();
        this.dispatchEvent(new CustomEvent("state", { detail: this.state }));
      }
    }
  }

  async sendShipOS(line) {
    if (!this.activeShipId) return { ok: false, error: "no_ship" };
    if (this.ws && this.ws.readyState === WebSocket.OPEN && this.connected) {
      const cmd_id = `s${++this._cmdSeq}`;
      return new Promise((resolve) => {
        const timer = setTimeout(() => {
          this._pendingCmds.delete(cmd_id);
          resolve({ ok: false, error: "timeout" });
        }, 3500);
        this._pendingCmds.set(cmd_id, {
          resolve: (res) => { clearTimeout(timer); resolve(res); },
        });
        this.ws.send(JSON.stringify({
          type: "shipos",
          cmd_id,
          ship_id: this.activeShipId,
          line,
        }));
      });
    }
    const res = await this.apiFetch(`/api/v1/ships/${encodeURIComponent(this.activeShipId)}/shipos`, {
      method: "POST",
      body: { line },
    });
    return res.data || { ok: false, error: `http_${res.status}` };
  }
}

export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "className") node.className = v;
    else if (k === "textContent") node.textContent = String(v);
    else if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2).toLowerCase(), v);
    else if (k === "dataset" && typeof v === "object") {
      for (const [dk, dv] of Object.entries(v)) node.dataset[dk] = String(dv);
    } else node.setAttribute(k, v === true ? "" : String(v));
  }
  for (const ch of children.flat()) {
    if (ch === null || ch === undefined || ch === false) continue;
    node.appendChild(typeof ch === "string" || typeof ch === "number" ? document.createTextNode(String(ch)) : ch);
  }
  return node;
}
