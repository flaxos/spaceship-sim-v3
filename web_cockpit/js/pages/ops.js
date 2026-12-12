// /ops — Ops Tactical Holomap, Contact Roster, Called-Shot Subsystems, EW/IFF & Guarded Fire Control
import "../components.js";
import { ShipClient, el } from "../ship_client.js";
import { mountShell } from "../shell.js";

const client = new ShipClient(["summary", "tracks", "weapons", "alerts"]);
mountShell(client, "ops");
const root = document.getElementById("workspace");

let selectedTarget = "";
let curSensorMode = "PASSIVE";
let curJammer = false;

const radar = document.createElement("expanse-radar-plot");
radar.addEventListener("target-select", (ev) => {
  selectedTarget = ev.detail.id;
  renderState(client.state || {});
});

const seatBadge = el("span", { className: "pill muted", textContent: "OPS: OPEN" });
const boreBadge = el("span", { className: "pill muted", textContent: "BORESIGHT: STANDBY" });
const rosterEl = el("div", { className: "roster-list" });
const ammoGrid = el("div", { className: "kv-grid" });

const opsAction = (action, params = {}) => client.sendAction("ops", { action, params });

const sensorBtn = el("button", {
  type: "button",
  className: "btn teal",
  textContent: "SENSOR: PASSIVE",
  onClick: () => opsAction("sensor_mode", { mode: curSensorMode === "PASSIVE" ? "ACTIVE" : "PASSIVE" }),
});
const jamBtn = el("button", {
  type: "button",
  className: "btn amber",
  textContent: "JAMMER: OFF",
  onClick: () => opsAction("set_jammer", { enabled: !curJammer }),
});

const railGuard = document.createElement("expanse-guarded-switch");
railGuard.setAttribute("label", "FIRE RAIL (0°)");
railGuard.setAttribute("variant", "danger");
railGuard.addEventListener("trigger", () => client.sendAction("fire", {}));

const torpGuard = document.createElement("expanse-guarded-switch");
torpGuard.setAttribute("label", "LAUNCH TORP");
torpGuard.setAttribute("variant", "danger");
torpGuard.addEventListener("trigger", () => opsAction("launch_torpedo", { target_id: selectedTarget || null }));

const cmGuard = document.createElement("expanse-guarded-switch");
cmGuard.setAttribute("label", "LAUNCH CHAFF/CM");
cmGuard.setAttribute("variant", "teal");
cmGuard.addEventListener("trigger", () => opsAction("launch_countermeasure", {}));

const leftPanel = el("section", { className: "panel accent-teal" },
  el("div", { className: "panel-head" },
    el("h2", { className: "panel-title", textContent: "OPS TACTICAL HOLOMAP (DRAG PAN · WHEEL ZOOM · CLICK TARGET)" }),
    el("div", { className: "btn-row" },
      seatBadge,
      el("button", { type: "button", className: "btn green", textContent: "CLAIM OPS", onClick: () => client.claimSeat("ops", true) }),
      el("button", { type: "button", className: "btn", textContent: "RELEASE", onClick: () => client.claimSeat("ops", false) })
    )
  ),
  radar,
  el("div", { className: "btn-row", style: "margin-top:10px;" },
    el("button", { type: "button", className: "btn teal", textContent: "ACTIVE LIDAR PING (1 MJ)", onClick: () => opsAction("sensor_ping", {}) }),
    sensorBtn,
    jamBtn,
    ...["DARK", "MERCHANT", "COALITION"].map((m) =>
      el("button", { type: "button", className: "btn", textContent: `IFF ${m}`, onClick: () => opsAction("set_iff", { mode: m }) })
    )
  )
);

const subTargets = ["auto", "drive_a", "drive_b", "reactor", "radiators", "sensors", "pd_turret", "rcs_quad"];
const subBtns = {};
const subRow = el("div", { className: "btn-row" }, ...subTargets.map((st) => {
  const b = el("button", {
    type: "button",
    className: "btn",
    textContent: st.toUpperCase(),
    onClick: () => opsAction("target_subsystem", { subsystem: st }),
  });
  subBtns[st] = b;
  return b;
}));

const pdcRow = el("div", { className: "btn-row" },
  ...["HOLD", "INTERCEPT", "STRAFE", "BOTH"].map((m) =>
    el("button", { type: "button", className: "btn teal", textContent: `PDC ${m}`, onClick: () => opsAction("set_pdc_mode", { mode: m }) })
  )
);

const rightPanel = el("div", { style: "display:grid;gap:12px;" },
  el("section", { className: "panel accent-amber" },
    el("div", { className: "panel-head" },
      el("h3", { className: "panel-title amber", textContent: "SENSOR CONTACT ROSTER" }),
      boreBadge
    ),
    rosterEl
  ),
  el("section", { className: "panel accent-danger" },
    el("div", { className: "panel-head" },
      el("h3", { className: "panel-title danger", textContent: "FIRE CONTROL, CALLED SHOTS & PDC" })
    ),
    ammoGrid,
    el("div", { className: "kv-label", style: "margin:10px 0 4px;", textContent: "CALLED-SHOT SUBSYSTEM TARGET" }),
    subRow,
    el("div", { className: "kv-label", style: "margin:10px 0 4px;", textContent: "40MM ROTARY PDC MODE" }),
    pdcRow,
    el("div", { className: "kv-label", style: "margin:10px 0 4px;", textContent: "GUARDED ORDNANCE RELEASE" }),
    el("div", { className: "btn-row" }, railGuard, torpGuard, cmGuard)
  )
);

root.append(el("div", { className: "grid-ops" }, leftPanel, rightPanel));

function renderState(s) {
  curSensorMode = String(s.sensor_mode || "PASSIVE").toUpperCase();
  curJammer = Boolean(s.jammer_enabled);
  sensorBtn.textContent = `SENSOR: ${curSensorMode}`;
  jamBtn.textContent = curJammer ? "JAMMER: ON" : "JAMMER: OFF";
  jamBtn.className = curJammer ? "btn danger" : "btn amber";

  const opsOwner = s.seat_owners?.ops;
  seatBadge.textContent = opsOwner ? "OPS: OCCUPIED" : "OPS: OPEN";
  seatBadge.className = opsOwner ? "pill ok" : "pill muted";

  if (s.boresight_target_id) {
    boreBadge.textContent = `${s.boresight_aligned ? "BORE LOCK" : "RCS AIM"} ${Number(s.boresight_err_deg || 0).toFixed(1)}°`;
    boreBadge.className = s.boresight_aligned ? "pill ok" : "pill warn";
  } else {
    boreBadge.textContent = "BORESIGHT: FREE";
    boreBadge.className = "pill muted";
  }

  radar.updateSnapshot(s, selectedTarget);

  const curSub = String(s.target_subsystem || "auto").toLowerCase();
  for (const [k, btn] of Object.entries(subBtns)) {
    btn.classList.toggle("active", k === curSub);
  }

  ammoGrid.replaceChildren(...[
    ["RAIL SLUGS", `${s.railgun_ammo ?? 0}/${s.railgun_ammo_cap ?? 0}`, "amber"],
    ["TORPEDOES", `${s.torpedo_ammo ?? 0}/${s.torpedo_ammo_cap ?? 0}`, "danger"],
    ["PDC 40MM", `${s.pd_ammo ?? 0} · ${s.pdc_mode || "HOLD"}`, "teal"],
    ["CM / IFF", `${s.cm_ammo ?? 0} · ${s.iff_mode || "COALITION"}`, "green"],
  ].map(([k, v, cls]) => el("div", { className: "kv-card" },
    el("div", { className: "kv-label", textContent: k }),
    el("div", { className: `kv-val ${cls}`, style: "font-size:14px;", textContent: v })
  )));

  const tracks = s.tracks || {};
  const entries = Object.entries(tracks).filter(([, t]) => !t.lost);
  if (!selectedTarget && entries.length) selectedTarget = entries[0][0];
  rosterEl.replaceChildren(...(entries.length ? entries.map(([tid, tr]) => {
    const qual = tr.bearing_only ? "BEARING_ONLY" : tr.occluded ? "OCCLUDED" : (tr.lock_quality || "TRACK");
    const rng = tr.bearing_only ? "BRG RAY" : `${Math.round(Number(tr.range_m || 0))} m`;
    return el("button", {
      type: "button",
      className: `roster-row ${tid === selectedTarget ? "selected" : ""}`,
      onClick: () => { selectedTarget = tid; renderState(client.state || {}); },
    },
      el("span", { style: `color:${tr.hostile ? "var(--danger)" : "var(--accent-green)"};font-weight:700;`, textContent: `${tid.toUpperCase()} [${qual}]` }),
      el("span", { textContent: rng })
    );
  }) : [el("div", { className: "term-line muted", style: "padding:8px;", textContent: "NO CONTACTS IN SENSOR VOLUME — TRIGGER LIDAR PING" })]));
}

client.addEventListener("state", (ev) => renderState(ev.detail || {}));
client.init();
