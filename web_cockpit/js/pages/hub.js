// Station Hub (/) — Fleet Roster, Station Launchers, Live Telemetry & Pairing Quick-Access
import "../components.js";
import { ShipClient, el } from "../ship_client.js";
import { bridgeClassLabel, contactLabel, hullLabel, scopeLabel } from "../labels.js";
import { mountShell } from "../shell.js";

const client = new ShipClient(["summary", "propulsion", "thermal", "power", "compartments", "weapons", "alerts"]);
const shell = mountShell(client, "hub");
const root = document.getElementById("workspace");

const cards = [
  { href: "/term", title: "ShipOS terminal", tag: "/term", icon: "bus_power", accent: "accent-teal", desc: "ShipOS command console, Tab verb completion, crew-confirmed plans, bridge chat, and alert log." },
  { href: "/engineering", title: "Engineering & 6-deck damage control", tag: "/engineering", icon: "reactor", accent: "accent-amber", desc: "Interactive 6-deck cutaway, hatch seals, damage control dispatch, telemetry sparklines, Bus A/B splits, guarded radiators, and acceleration aid." },
  { href: "/ops", title: "Ops holomap & fire control", tag: "/ops", icon: "target_lock", accent: "accent-danger", desc: "Tactical radar with 900 m PDC envelope, fire-control lock progression, ripple salvos, threat priority, manual PDC burst, and shared CIC pins." },
  { href: "/tactical", title: "Tactical watch", tag: "/tactical", icon: "pdc_arc", accent: "accent-teal", desc: "Run the Tactical Lesson: read the radar picture, lock cold tracks with LIDAR, verify 40 mm PDC and capacitor readiness, and counter inbound threats." },
  { href: "/helm", title: "Helm astrogation & drive cut", tag: "/helm", icon: "helm_nav", accent: "accent-teal", desc: "Prograde/Retrograde navball with lock ring, braking-margin ladder, docking latch readiness, bridge shutters, and guarded drive cut." },
  { href: "/command", title: "Captain's pad & C2", tag: "/command", icon: "command_c2", accent: "accent-lavender", desc: "Live status strip, Condition Green/Yellow/Red, shared CIC pins, interactive comms hails ([1]..[3]), Watch-Officers, and Squadron C2." },
  { href: "/studio", title: "Custom MFD studio", tag: "/studio", icon: "boresight", accent: "accent-amber", desc: "Drag-and-drop MFD composer with 12 widgets (Fire Control, Braking Ladder, Cameras, Navball, Radar), preset walls, and JSON export." },
  { href: "/creator", title: "Creation studio · Shipyard", tag: "/creator", icon: "reactor", accent: "accent-teal", desc: "Non-destructive Shipyard Studio (isolated simulation): author custom hulls, longburn/fusion/NTR drives, railguns, ordnance, and rotary PDCs with Δv and thermal checks." },
  { href: window.location.port === "8770" ? "/universe" : `http://${window.location.hostname || "127.0.0.1"}:8770/universe`, external: window.location.port !== "8770", title: "Persistent universe · Sol", tag: window.location.port === "8770" ? "/universe" : ":8770/universe", icon: "helm_nav", accent: "accent-teal", desc: "Real-time persistent Sol orbital operations on port 8770: finite-burn route planner, explicit offline approval, return brief, and finite station services." },
];

const telemetryBar = el("div", { className: "kv-grid" });
const fleetList = el("div", { className: "roster-list" });
const principalMeta = el("div", { className: "mono", style: "font-size:12px;color:var(--muted);" }, "Awaiting authentication...");

const heroPanel = el("section", { className: "panel accent-teal" },
  el("div", { className: "panel-head" },
    el("h2", { className: "panel-title", textContent: "Active ship telemetry" }),
    el("div", { className: "btn-row" },
      el("button", { type: "button", className: "btn amber", textContent: "Pair device (QR / PIN)", onClick: () => shell.openPairDialog() }),
      el("a", { href: "/api/v1/openapi.json", className: "btn teal", target: "_blank", textContent: "OpenAPI 3.1" }),
      el("a", { href: "/api/v1/asyncapi.json", className: "btn teal", target: "_blank", textContent: "AsyncAPI 3.0" })
    )
  ),
  principalMeta,
  el("div", { style: "margin-top:10px;" }, telemetryBar)
);

const stationGrid = el("section", { className: "grid-3" },
  ...cards.map((c) => el("article", { className: `panel ${c.accent}` },
    el("div", { className: "panel-head" },
      el("h3", { className: "panel-title" },
        el("img", { src: `/icons/${c.icon}.svg`, alt: "", style: "inline-size:16px;block-size:16px;" }),
        c.title
      ),
      el("span", { className: "pill muted", textContent: c.tag })
    ),
    el("p", { style: "margin:0 0 12px;color:var(--muted);font-size:14px;", textContent: c.desc }),
    el("a", {
      href: c.href,
      className: "btn teal",
      ...(c.external ? { target: "_blank", rel: "noopener noreferrer" } : {}),
      textContent: `Open ${c.tag}`,
    })
  ))
);

const fleetPanel = el("section", { className: "panel" },
  el("div", { className: "panel-head" },
    el("h3", { className: "panel-title lavender", textContent: "Active vessel roster" })
  ),
  fleetList
);

root.append(heroPanel, stationGrid, fleetPanel);

function renderMetrics(s) {
  const threats = Array.isArray(s.threats) ? s.threats : [];
  const fc = s.fire_control || {};
  const lstate = String(fc.state || "IDLE").toUpperCase();
  const minTti = threats.reduce((acc, t) => Math.min(acc, Number(t.tti_s ?? 999)), 999);
  const combatVal = threats.length
    ? `${threats.length} INBOUND (${minTti < 900 ? `${minTti.toFixed(1)}s` : "LIVE"})`
    : (lstate === "LOCKED" ? `LOCK: ${contactLabel(fc.target_id || "")}` : (lstate === "ACQUIRING" ? "ACQUIRING LOCK" : "CLEAR · IDLE"));
  const combatCls = threats.length ? "danger" : (lstate === "LOCKED" ? "green" : (lstate === "ACQUIRING" ? "amber" : "teal"));

  const kvs = [
    ["SHIP", `${contactLabel(s.ship_id || "")} · ${hullLabel(s.hull_id)}`, "teal"],
    ["COMBAT / LOCK", combatVal, combatCls],
    ["MAIN DRIVE", `${Math.round((s.delivered || 0) * 100)}% (${Number(s.accel_g || 0).toFixed(2)} G)`, "amber"],
    ["DELTA-V", `${Math.round(s.remaining_dv_mps || 0)} m/s`, "green"],
    ["DRIVE TEMP", `${Math.round(s.drive_temp_k || 300)} K`, (s.drive_temp_k || 300) > (s.t_warn_k || 650) ? "danger" : "teal"],
    ["REACTOR", `${Number(s.reactor_mw || 0).toFixed(1)} MW`, "teal"],
    ["BRIDGE / OPTICS", `${bridgeClassLabel(s.bridge_class || "MEDIUM_DECK")} · ${String(s.optics_status || "NOMINAL")}`, s.optics_status && s.optics_status !== "NOMINAL" ? "amber" : "green"],
    ["ATMO", String(s.compartments?.atmo_status || "PRESSURIZED"), s.compartments?.breach_count ? "danger" : "green"],
  ];
  telemetryBar.replaceChildren(...kvs.map(([k, v, cls]) =>
    el("div", { className: "kv-card" },
      el("div", { className: "kv-label", textContent: k }),
      el("div", { className: `kv-val ${cls}`, textContent: v })
    )
  ));
}

client.addEventListener("principal", (ev) => {
  const p = ev.detail || {};
  const stations = (p.scopes || []).map(scopeLabel).join(", ");
  const shipNames = (p.ships || []).map((sid) => contactLabel(sid)).join(", ");
  principalMeta.textContent = `CREW: ${p.label || p.principal_id}  ·  SHIPS: ${shipNames}  ·  STATIONS: ${stations}`;
});

client.addEventListener("ships", (ev) => {
  fleetList.replaceChildren(...(ev.detail || []).map((sh) => {
    const seats = Object.entries(sh.seat_owners || {}).map(([k, v]) => `${k.toUpperCase()}:${v ? "HELD" : "OPEN"}`).join("  ");
    return el("button", {
      type: "button",
      className: `roster-row ${sh.ship_id === client.activeShipId ? "selected" : ""}`,
      onClick: () => client.selectShip(sh.ship_id),
    },
      el("span", { textContent: `${contactLabel(sh.ship_id)} · ${hullLabel(sh.hull_id)} (${sh.faction || ""})` }),
      el("span", { style: "color:var(--accent-teal);", textContent: seats || "READY" })
    );
  }));
});

client.addEventListener("state", (ev) => renderMetrics(ev.detail));
renderMetrics({});
client.init();
