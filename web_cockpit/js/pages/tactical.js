import "../components.js";
import { ShipClient, el } from "../ship_client.js";
import { mountShell } from "../shell.js";
import { createToggletip } from "../tooltips.js";
import { createTacticalWatch, ownsWatch } from "../tactical_watch.js";

const client = new ShipClient(["summary", "tracks", "navigation", "weapons", "tactical"]);
const shell = mountShell(client, "tactical");
const root = document.getElementById("workspace");
const watch = createTacticalWatch(client, "tactical", shell);
const plot = el("expanse-radar-plot", { tactical: true });
const roster = el("div", { className: "tactical-roster" });
const pins = el("ul", { className: "tactical-pin-list" });
const pinButton = el("button", { type: "button", className: "btn teal", textContent: "Pin contact", onClick: pinContact });
const trackStatus = el("p", { className: "tactical-secondary", role: "status" });
const heading = el("dd", { textContent: "—" });
const travel = el("dd", { textContent: "—" });
const speed = el("dd", { textContent: "—" });
const motion = el("p", { className: "tactical-motion-status" });
const identity = el("p", { className: "tactical-kicker" });
const map = el("section", { className: "panel tactical-map" },
  el("div", { className: "panel-head" },
    el("div", { className: "panel-title-wrap" },
      el("h2", { className: "panel-title", textContent: "CIC Plot" }),
      createToggletip("tactical_motion")),
    identity),
  plot,
  el("dl", { className: "tactical-vectors" },
    el("div", { className: "tactical-heading" }, el("dt", {}, "› Heading"), heading),
    el("div", { className: "tactical-travel" }, el("dt", {}, "⇢ Travel"), travel),
    el("div", {}, el("dt", {}, "Speed"), speed)),
  motion);
const contacts = el("section", { className: "panel tactical-contacts" },
  el("div", { className: "panel-head" },
    el("h2", { className: "panel-title", textContent: "Contacts" }),
    pinButton),
  trackStatus, roster);
const pinPanel = el("section", { className: "panel tactical-pins" },
  el("div", { className: "panel-head" },
    el("div", { className: "panel-title-wrap" },
      el("h2", { className: "panel-title", textContent: "Shared pins" }),
      createToggletip("tactical_pins"))),
  pins);
const sensors = el("div", { className: "tactical-sensors" }, map,
  el("div", { className: "tactical-readouts" }, contacts, pinPanel));
root.append(el("div", { className: "tactical-grid" }, watch, sensors));

let authority = null;
let authorityAt = -Infinity;
let selectedId = "";
let rosterKey = "";
let pinKey = "";
let pinPending = false;
let pinError = "";
let paintRequested = false;

const positiveDegrees = (degrees) => ((degrees % 360) + 360) % 360;
const compass = (degrees) => Number.isFinite(degrees) ?
  `${String(Math.round(positiveDegrees(degrees)) % 360).padStart(3, "0")}°` : "—";

function canPin() {
  const snapshot = client.state;
  const track = snapshot.tracks?.[selectedId];
  const fresh = client.connected && authority?.ship_id === client.activeShipId &&
    performance.now() - authorityAt <= 3500;
  return fresh && !pinPending && Boolean(track) && !track.lost && !track.occluded && !track.bearing_only &&
    (authority.enabled_seats || []).some((seat) => ownsWatch(authority, seat));
}

async function pinContact() {
  if (!canPin()) return;
  const shipId = client.activeShipId;
  pinPending = true;
  pinError = "";
  render(client.state);
  try {
    const result = await client.sendAction("cic_pin", {
      action: "add",
      kind: "WAYPOINT",
      label: selectedId.slice(0, 24),
      target_id: selectedId,
    });
    if (!result.ok && client.activeShipId === shipId) {
      pinError = `Pin declined · ${result.ack?.reason || result.error || "unavailable"}`;
    }
  } catch {
    if (client.activeShipId === shipId) pinError = "Pin request interrupted.";
  } finally {
    pinPending = false;
    render(client.state);
  }
}

function select(id) {
  selectedId = id;
  pinError = "";
  render(client.state);
}

plot.addEventListener("target-select", (ev) => {
  if (Object.hasOwn(client.state.tracks || {}, ev.detail.id)) select(ev.detail.id);
});
plot.addEventListener("pin-drop", (ev) => {
  if (!Object.hasOwn(client.state.tracks || {}, ev.detail.target_id)) return;
  select(ev.detail.target_id);
  pinContact();
});

function render(snapshot) {
  sensors.hidden = !snapshot.ship_id || !authority?.tactical;
  if (sensors.hidden) return;
  const tracks = Object.entries(snapshot.tracks || {}).filter(([, item]) => !item.lost);
  if (selectedId && !tracks.some(([id]) => id === selectedId)) selectedId = "";
  plot.updateSnapshot(snapshot, selectedId);
  identity.textContent = (snapshot.ship_id || "").replaceAll("_", " ");
  const v = snapshot.velocity_mps;
  const headingDeg = snapshot.heading_deg;
  const pitchDeg = snapshot.pitch_deg;
  const horizontalSpeed = Array.isArray(v) ? Math.hypot(v[0], v[1]) : NaN;
  const scalarSpeed = Array.isArray(v) ? Math.hypot(...v) : NaN;
  const travelDeg = horizontalSpeed >= 0.05 && scalarSpeed >= 0.5 ? Math.atan2(-v[1], v[0]) * 180 / Math.PI : NaN;
  const pitchText = Number.isFinite(pitchDeg) && Math.abs(pitchDeg) >= 1 ?
    ` · ${Math.round(pitchDeg)}° pitch` : "";
  heading.textContent = `${compass(headingDeg)}${pitchText}`;
  travel.textContent = Number.isFinite(travelDeg) ? compass(travelDeg) :
    scalarSpeed >= 0.5 ? (v[2] > 0 ? "Up" : "Down") : "—";
  speed.textContent = Number.isFinite(scalarSpeed) ? `${scalarSpeed.toFixed(1)} m/s` : "—";
  const radians = Math.PI / 180;
  const pitch = pitchDeg * radians;
  const yaw = headingDeg * radians;
  const alignment = scalarSpeed >= 0.5 ?
    (Math.cos(pitch) * (Math.cos(yaw) * v[0] - Math.sin(yaw) * v[1]) + Math.sin(pitch) * v[2]) / scalarSpeed : NaN;
  const aftView = snapshot.cam_wall_mode === "AFT_RETRO";
  motion.textContent = [
    alignment <= -0.7 ? "Travelling tail-first · Heading points against the drift" :
      scalarSpeed >= 0.5 ? "Travel arrow shows the drift" : "No clear travel vector at this speed",
    aftView ? "Bridge aft camera" : "",
  ].filter(Boolean).join(" · ");

  const tracked = tracks.map(([id, t]) => {
    const quality = t.bearing_only ? "Bearing only" : t.occluded ? "Occluded" : "Tracked";
    const elevation = Math.round(Number(t.position_m?.[2]) - Number(snapshot.position_m?.[2]));
    const added = Number.isFinite(elevation) && Math.abs(elevation) >= 1 ?
      (elevation > 0 ? ` · △ ${elevation} m` : ` · ▽ ${-elevation} m`) : "";
    const range = !t.bearing_only && Number.isFinite(t.range_m) ? ` · ${Math.round(t.range_m)} m` : "";
    return [id, quality, range, added];
  });
  const nextRosterKey = JSON.stringify(tracked.map(([id, quality]) => [id, quality]));
  if (nextRosterKey !== rosterKey) {
    rosterKey = nextRosterKey;
    const focusedContact = roster.contains(document.activeElement) ? document.activeElement.dataset.contact : null;
    roster.replaceChildren(...tracked.map(([id, quality]) => el("button", {
      type: "button", className: "roster-row", dataset: { contact: id },
      onClick: () => select(id),
    }, el("span", { textContent: id.replaceAll("_", " ") }), el("span", { textContent: quality }))));
    if (focusedContact) {
      const next = [...roster.children].find((row) => row.dataset.contact === focusedContact);
      (next || pinButton).focus();
    }
  }
  tracked.forEach(([id, quality, range, elevation], index) => {
    const row = roster.children[index];
    row.setAttribute("aria-pressed", String(id === selectedId));
    row.classList.toggle("selected", id === selectedId);
    row.lastChild.textContent = `${quality}${range}${elevation}`;
  });
  const statusText = pinError || (selectedId ? `Selected · ${selectedId.replaceAll("_", " ")}` :
    tracks.length ? "Select a contact to inspect it." : "No tracked contacts.");
  if (trackStatus.textContent !== statusText) trackStatus.textContent = statusText;
  pinButton.setAttribute("aria-disabled", String(!canPin()));
  const markers = snapshot.cic_pins || [];
  const nextPinKey = JSON.stringify(markers);
  if (nextPinKey !== pinKey) {
    pinKey = nextPinKey;
    const items = markers.map((pin) => el("li", {},
      el("strong", { textContent: pin.label || pin.id }),
      el("span", {
        className: "tactical-secondary",
        textContent: [pin.target_id?.replaceAll("_", " ").toUpperCase(), pin.kind || "WAYPOINT", pin.seat || "CIC"]
          .filter(Boolean).join(" · "),
      })));
    pins.replaceChildren(...(items.length ? items : [el("li", { className: "tactical-secondary", textContent: "No shared pins." })]));
  }
}

function queueRender() {
  if (paintRequested) return;
  paintRequested = true;
  requestAnimationFrame(() => {
    paintRequested = false;
    render(client.state);
  });
}

watch.addEventListener("watch-state", (ev) => {
  authority = ev.detail;
  authorityAt = performance.now();
  if (!authority) {
    selectedId = "";
    pinError = "";
  }
  queueRender();
});
client.addEventListener("state", queueRender);
client.addEventListener("connection", () => {
  authorityAt = -Infinity;
  queueRender();
});
window.setInterval(() => pinButton.setAttribute("aria-disabled", String(!canPin())), 250);
render({});
client.init();
