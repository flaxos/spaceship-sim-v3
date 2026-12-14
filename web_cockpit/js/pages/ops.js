// /ops — Ops Tactical Holomap, Contact Roster, Called-Shot Subsystems, Shared CIC Pins, CPA Monitor & Fire Control
import "../components.js";
import { ShipClient, el } from "../ship_client.js";
import { contactLabel, subsystemLabel } from "../labels.js";
import { mountShell } from "../shell.js";
import { createTacticalWatch } from "../tactical_watch.js";
import { createToggletip } from "../tooltips.js";

const client = new ShipClient(["summary", "tracks", "weapons", "alerts", "navigation", "tactical"]);
const shell = mountShell(client, "ops");
const root = document.getElementById("workspace");
root.append(createTacticalWatch(client, "ops", shell));

let selectedTarget = "";
let curSensorMode = "PASSIVE";
let curJammer = false;

const radar = document.createElement("expanse-radar-plot");
radar.addEventListener("target-select", (ev) => {
  selectedTarget = ev.detail.id;
  renderState(client.state || {});
});
radar.addEventListener("pin-drop", (ev) => {
  const d = ev.detail || {};
  client.sendAction("cic_pin", {
    action: "add",
    kind: d.kind || "WAYPOINT",
    target_id: d.target_id || undefined,
    position_m: d.position_m || undefined,
    label: d.label || undefined,
  });
});

const seatBadge = el("span", { className: "pill muted", textContent: "OPS: OPEN" });
const boreBadge = el("span", { className: "pill muted", textContent: "BORESIGHT: STANDBY" });
const rosterEl = el("div", { className: "roster-list" });
const ammoGrid = el("div", { className: "kv-grid" });
const cpaBanner = el("div", { className: "cpa-banner nominal" }, "CPA MONITOR: CLEAR — NO CONVERGING COLLISION THREATS");
const pinBar = el("div", { className: "pin-bar", style: "margin-top:8px;" });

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
railGuard.addEventListener("trigger", () => opsAction("fire_forward", {}));

const ordGuard = document.createElement("expanse-guarded-switch");
ordGuard.setAttribute("label", "LAUNCH ORDNANCE");
ordGuard.setAttribute("variant", "amber");
ordGuard.hidden = true;
ordGuard.addEventListener("trigger", () => opsAction("launch_ordnance", { target_id: selectedTarget || null }));

const torpGuard = document.createElement("expanse-guarded-switch");
torpGuard.setAttribute("label", "LAUNCH TORP");
torpGuard.setAttribute("variant", "danger");
torpGuard.addEventListener("trigger", () => opsAction("launch_torpedo", { target_id: selectedTarget || null }));

const cmGuard = document.createElement("expanse-guarded-switch");
cmGuard.setAttribute("label", "LAUNCH CHAFF/CM");
cmGuard.setAttribute("variant", "teal");
cmGuard.addEventListener("trigger", () => opsAction("launch_countermeasure", {}));

const deliverBtn = el("button", {
  type: "button",
  className: "btn green",
  textContent: "DELIVER SALVAGE",
  onClick: () => opsAction("deliver_salvage", {}),
});
const custodyStatus = el("div", {
  className: "term-line muted",
  role: "status",
  "aria-live": "polite",
  style: "margin-top:8px;",
  textContent: "SALVAGE CUSTODY: NO RECEIPT LOGGED",
});
let lastCustodyText = "";

const leftPanel = el("section", { className: "panel accent-teal" },
  el("div", { className: "panel-head" },
    el("div", { className: "panel-title-wrap" },
      el("h2", { className: "panel-title", textContent: "OPS TACTICAL HOLOMAP" }),
      createToggletip("holomap"),
      createToggletip("cpa_threat"),
      createToggletip("cic_pins")
    ),
    el("div", { className: "btn-row" },
      seatBadge,
      el("button", { type: "button", className: "btn green", textContent: "CLAIM OPS", onClick: () => client.claimSeat("ops", true) }),
      el("button", { type: "button", className: "btn", textContent: "RELEASE", onClick: () => client.claimSeat("ops", false) })
    )
  ),
  radar,
  cpaBanner,
  el("div", { className: "btn-row", style: "margin-top:10px;" },
    el("button", { type: "button", className: "btn teal", textContent: "ACTIVE LIDAR PING (1 MJ)", onClick: () => opsAction("sensor_ping", {}) }),
    sensorBtn,
    jamBtn,
    ...["DARK", "MERCHANT", "COALITION"].map((m) =>
      el("button", { type: "button", className: "btn", textContent: `IFF ${m}`, onClick: () => opsAction("set_iff", { mode: m }) })
    )
  ),
  el("div", { className: "btn-row", style: "margin-top:8px;" },
    el("button", {
      type: "button",
      className: "btn danger",
      textContent: "PIN THREAT",
      onClick: () => {
        if (selectedTarget) client.sendAction("cic_pin", { action: "add", kind: "THREAT", target_id: selectedTarget, label: selectedTarget.toUpperCase() });
      },
    }),
    el("button", {
      type: "button",
      className: "btn teal",
      textContent: "PIN WAYPOINT",
      onClick: () => {
        if (selectedTarget) client.sendAction("cic_pin", { action: "add", kind: "WAYPOINT", target_id: selectedTarget, label: selectedTarget.toUpperCase() });
        else client.sendAction("cic_pin", { action: "add", kind: "WAYPOINT", position_m: client.state?.position_m || [0, 0, 0], label: "OPS MARK" });
      },
    }),
    el("button", {
      type: "button",
      className: "btn",
      textContent: "CLR PINS",
      onClick: () => client.sendAction("cic_pin", { action: "clear" }),
    })
  ),
  pinBar
);

const subTargets = ["auto", "drive_a", "drive_b", "reactor", "radiators", "sensors", "pd_turret", "rcs_quad", "optics_cam"];
const subBtns = {};
const subRow = el("div", { className: "btn-row" }, ...subTargets.map((st) => {
  const b = el("button", {
    type: "button",
    className: "btn",
    textContent: subsystemLabel(st),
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
      el("div", { className: "panel-title-wrap" },
        el("h3", { className: "panel-title danger", textContent: "FIRE CONTROL, CALLED SHOTS & PDC" }),
        createToggletip("optics_cam")
      )
    ),
    ammoGrid,
    el("div", { className: "kv-label", style: "margin:10px 0 4px;", textContent: "CALLED-SHOT SUBSYSTEM TARGET" }),
    subRow,
    el("div", { className: "kv-label", style: "margin:10px 0 4px;", textContent: "40MM ROTARY PDC MODE" }),
    pdcRow,
    el("div", { className: "kv-label", style: "margin:10px 0 4px;", textContent: "GUARDED ORDNANCE & SALVAGE COLLAR RELEASE" }),
    el("div", { className: "btn-row" }, railGuard, ordGuard, torpGuard, cmGuard, deliverBtn),
    custodyStatus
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

  const cpas = Array.isArray(s.nav_guidance?.cpa_threats) ? s.nav_guidance.cpa_threats : [];
  if (cpas.length) {
    const top = cpas[0];
    cpaBanner.className = "cpa-banner";
    cpaBanner.textContent = `◈ CPA ${top.risk}: ${contactLabel(top.id)} · MISS ${Math.round(top.cpa_m || 0)} m IN ${Number(top.t_cpa_s || 0).toFixed(1)} s · CLOSING +${Number(top.closing_mps || 0).toFixed(1)} m/s`;
  } else {
    cpaBanner.className = "cpa-banner nominal";
    cpaBanner.textContent = "CPA MONITOR: CLEAR — NO CONVERGING COLLISION THREATS";
  }

  const pins = Array.isArray(s.cic_pins) ? s.cic_pins : [];
  pinBar.replaceChildren(...(pins.length ? pins.map((p) => {
    const kindCls = String(p.kind || "WAYPOINT").toLowerCase();
    return el("span", { className: `pin-chip ${kindCls}` },
      el("span", { textContent: `${String(p.kind || "WPT")} · ${String(p.label || p.id).toUpperCase()} (${String(p.seat || "CIC").toUpperCase()})` }),
      el("button", {
        type: "button",
        className: "pin-chip-del",
        "aria-label": `Remove pin ${p.id}`,
        textContent: "×",
        onClick: () => client.sendAction("cic_pin", { action: "remove", pin_id: p.id }),
      })
    );
  }) : [el("span", { className: "term-line muted", textContent: "NO SHARED CIC PINS — SHIFT+CLICK RADAR OR PIN SELECTED TARGET" })]));

  const curSub = String(s.target_subsystem || "auto").toLowerCase();
  for (const [k, btn] of Object.entries(subBtns)) {
    const isSel = k === curSub;
    btn.classList.toggle("active", isSel);
    btn.setAttribute("aria-pressed", String(isSel));
  }

  const gmbDeg = Number(s.weapon_gimbal_deg || 0);
  railGuard.setAttribute("label", gmbDeg > 0 ? `FIRE RAIL (±${gmbDeg}° GMB)` : "FIRE RAIL (0°)");
  const ordFam = String(s.ordnance_family || "");
  const ordVar = String(s.ordnance_variant || "");
  const ordAmmo = Number(s.ordnance_ammo ?? 0);
  const ordCap = Number(s.ordnance_ammo_cap ?? 0);
  torpGuard.setAttribute("label", ordVar === "smart" ? "LAUNCH SMART TORP" : "LAUNCH TORP");
  if (ordFam === "rocket") {
    ordGuard.hidden = false;
    ordGuard.setAttribute("label", `FIRE ROCKET (${ordAmmo})`);
  } else if (ordFam === "missile") {
    ordGuard.hidden = false;
    ordGuard.setAttribute("label", `LAUNCH MISSILE (${ordAmmo})`);
  } else {
    ordGuard.hidden = true;
  }

  const rcp = s.salvage_receipt;
  const nextCustodyText = rcp
    ? `SALVAGE RECEIPT ${rcp.id}: ${String(rcp.target_id || "").toUpperCase()} -> CUSTODIAN ${String(rcp.custodian || "").toUpperCase()} (PEAK ${Math.round(rcp.peak_load_n || 0)} N)`
    : "SALVAGE CUSTODY: NO RECEIPT LOGGED";
  if (nextCustodyText !== lastCustodyText) {
    lastCustodyText = nextCustodyText;
    custodyStatus.textContent = nextCustodyText;
  }

  const ammoRows = [
    [gmbDeg > 0 ? `GIMBAL RAIL (±${gmbDeg}°)` : "RAIL SLUGS (0°)", `${s.railgun_ammo ?? 0}/${s.railgun_ammo_cap ?? 0}`, "amber"],
    [ordVar === "smart" ? "SMART TORPEDOES" : "TORPEDOES", `${s.torpedo_ammo ?? 0}/${s.torpedo_ammo_cap ?? 0}`, "danger"],
    ["PDC 40MM", `${s.pd_ammo ?? 0} · ${s.pdc_mode || "HOLD"}`, "teal"],
    ["CM / IFF", `${s.cm_ammo ?? 0} · ${s.iff_mode || "COALITION"}`, "green"],
  ];
  if (ordFam === "rocket" || ordFam === "missile") {
    ammoRows.push([ordFam === "rocket" ? "70MM ROCKETS" : "GUIDED MISSILES", `${ordAmmo}/${ordCap}`, "amber"]);
  }
  ammoGrid.replaceChildren(...ammoRows.map(([k, v, cls]) => el("div", { className: "kv-card" },
    el("div", { className: "kv-label", textContent: k }),
    el("div", { className: `kv-val ${cls}`, style: "font-size:14px;", textContent: v })
  )));

  const tracks = s.tracks || {};
  const entries = Object.entries(tracks).filter(([, t]) => !t.lost);
  if (!selectedTarget && entries.length) selectedTarget = entries[0][0];
  const spz = Number(s.position_m?.[2] || 0);
  rosterEl.replaceChildren(...(entries.length ? entries.map(([tid, tr]) => {
    const qual = tr.bearing_only ? "BEARING ONLY" : tr.occluded ? "OUT OF SIGHT" : (tr.lock_quality || "TRACK");
    const dz = Array.isArray(tr.position_m) ? Math.round(Number(tr.position_m[2] || 0) - spz) : 0;
    const zTag = Math.abs(dz) >= 15 ? (dz > 0 ? ` △+${dz}m` : ` ▽${dz}m`) : "";
    const rng = tr.bearing_only ? "Bearing ray" : `${Math.round(Number(tr.range_m || 0))} m${zTag}`;
    const isSel = tid === selectedTarget;
    return el("button", {
      type: "button",
      className: `roster-row ${isSel ? "selected" : ""}`,
      "aria-pressed": String(isSel),
      onClick: () => { selectedTarget = tid; renderState(client.state || {}); },
    },
      el("span", { style: `color:${tr.hostile ? "var(--danger)" : "var(--accent-green)"};font-weight:700;`, textContent: `${isSel ? "▶ " : ""}${contactLabel(tid)} [${qual}]` }),
      el("span", { textContent: rng })
    );
  }) : [el("div", { className: "term-line muted", style: "padding:8px;", textContent: "NO CONTACTS IN SENSOR VOLUME — TRIGGER LIDAR PING" })]));
}

client.addEventListener("state", (ev) => renderState(ev.detail || {}));
client.init();
