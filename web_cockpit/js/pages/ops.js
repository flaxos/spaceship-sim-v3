// /ops — CIC Tactical Holomap, ROE Engagement Policy, Live Threat/PDC Readiness, Contact Subsystems & Fire Control
import "../components.js";
import { ShipClient, el } from "../ship_client.js";
import { contactLabel, outcomeLabel, policyLabel, reasonLabel, subsystemLabel } from "../labels.js";
import { mountShell } from "../shell.js";
import { createTacticalWatch } from "../tactical_watch.js";
import { createToggletip } from "../tooltips.js";

const client = new ShipClient(["summary", "tracks", "weapons", "power", "thermal", "propulsion", "alerts", "navigation", "tactical"]);
const shell = mountShell(client, "ops");
const root = document.getElementById("workspace");
root.append(createTacticalWatch(client, "ops", shell));

let selectedTarget = "";
let curSensorMode = "PASSIVE";
let curJammer = false;
let salvoCount = 2;
let curFcState = "IDLE";
let curFcTarget = "";
let lastTurretSig = "";
let lastThreatSig = "";
let lastPinSig = "";
let lastRosterSig = "";
let lastDetailSig = "";

async function opsDirectAction(kind, payload, desc) {
  const res = await client.sendAction(kind, payload);
  if (res?.ok && (!res.ack || res.ack.status === "accepted")) {
    opsFeedbackEl.className = "term-line ok";
    opsFeedbackEl.textContent = `Confirmed: ${desc}`;
  } else {
    const why = reasonLabel(res?.ack?.reason || res?.error || "denied");
    opsFeedbackEl.className = "term-line err";
    opsFeedbackEl.textContent = `Rejected (${desc}): ${why}`;
    shell.showToast(`${desc}: ${why}`, "err");
  }
  return res;
}

function wireToolbarRoving(toolbar) {
  if ("focusGroup" in HTMLElement.prototype) return;
  const items = () => Array.from(toolbar.querySelectorAll("button:not([disabled])"));
  const setActive = (target) => {
    for (const btn of items()) btn.tabIndex = btn === target ? 0 : -1;
  };
  const initItems = items();
  if (initItems.length) setActive(initItems[0]);
  toolbar.addEventListener("keydown", (ev) => {
    const list = items();
    if (!list.length) return;
    const idx = list.indexOf(document.activeElement);
    if (idx < 0) return;
    let next = -1;
    if (ev.key === "ArrowRight") next = (idx + 1) % list.length;
    else if (ev.key === "ArrowLeft") next = (idx - 1 + list.length) % list.length;
    else if (ev.key === "Home") next = 0;
    else if (ev.key === "End") next = list.length - 1;
    if (next >= 0) {
      ev.preventDefault();
      setActive(list[next]);
      list[next].focus();
    }
  });
}

const radar = document.createElement("expanse-radar-plot");
radar.addEventListener("target-select", (ev) => {
  selectedTarget = ev.detail.id;
  renderState(client.state || {});
});
radar.addEventListener("pin-drop", (ev) => {
  const d = ev.detail || {};
  opsDirectAction("cic_pin", {
    action: "add",
    kind: d.kind || "WAYPOINT",
    target_id: d.target_id || undefined,
    position_m: d.position_m || undefined,
    label: d.label ? String(d.label).slice(0, 24) : undefined,
  }, "Drop CIC Pin");
});

const seatBadge = el("span", { className: "pill muted", textContent: "OPS: OPEN" });
const boreBadge = el("span", { className: "pill muted", textContent: "BORESIGHT: STANDBY" });
const rosterEl = el("div", { className: "roster-list" });
const contactDetailEl = el("div", { className: "bridge-strip", style: "margin-top:8px;" }, "Select a contact to inspect range, lock state, and subsystems.");
const ammoGrid = el("div", { className: "kv-grid" });
const threatListEl = el("div", { className: "threat-list", role: "status", "aria-live": "polite" });
const cpaBanner = el("div", { className: "cpa-banner nominal" }, "CPA MONITOR: CLEAR — NO CONVERGING COLLISION THREATS");
const pinBar = el("div", { className: "pin-bar", style: "margin-top:8px;" });

const postureTitleEl = el("div", { className: "status-banner-title", textContent: "CIC TACTICAL POSTURE · TRACK ONLY" });
const postureDetailEl = el("div", { className: "status-banner-detail", textContent: "Claim Ops to authorize Point Defense (hold), Evade (disengage), or Weapons Free (commit)." });
const opsNextActionEl = el("div", {
  className: "mono",
  style: "font-size:calc(0.84rem * var(--ui-scale, 1));color:var(--ink);margin-top:4px;",
  textContent: "NEXT: Claim Ops to manage sensors, designate weapon lock, and set engagement ROE.",
});
const postureBanner = el("div", { className: "status-banner", role: "status", "aria-live": "polite" }, postureTitleEl, postureDetailEl, opsNextActionEl);

const opsFeedbackEl = el("div", {
  className: "term-line sys",
  role: "status",
  "aria-live": "polite",
  style: "margin-bottom:8px;min-block-size:18px;",
  textContent: "Fire control: standing by.",
});

async function opsAction(action, params = {}, label = "") {
  const desc = label || action.replaceAll("_", " ");
  const res = await client.sendAction("ops", { action, params });
  if (res?.ok && res.ack?.status === "accepted") {
    opsFeedbackEl.className = "term-line ok";
    opsFeedbackEl.textContent = `Confirmed: ${desc}`;
  } else {
    const why = reasonLabel(res?.ack?.reason || res?.error || "denied");
    opsFeedbackEl.className = "term-line err";
    opsFeedbackEl.textContent = `Rejected (${desc}): ${why}`;
    shell.showToast(`${desc}: ${why}`, "err");
  }
  return res;
}

const sensorBtn = el("button", {
  type: "button",
  className: "btn teal",
  textContent: "SENSOR: PASSIVE",
  onClick: () => opsAction("sensor_mode", { mode: curSensorMode === "PASSIVE" ? "ACTIVE" : "PASSIVE" }, curSensorMode === "PASSIVE" ? "Sensors Active" : "Sensors Passive"),
});
const jamBtn = el("button", {
  type: "button",
  className: "btn amber",
  textContent: "JAMMER: OFF",
  onClick: () => opsAction("set_jammer", { enabled: !curJammer }, curJammer ? "Jammer Off" : "Jammer On"),
});
const probeBtn = el("button", {
  type: "button",
  className: "btn green",
  "data-fc-action": "launch_probe",
  textContent: "LAUNCH PROBE (4)",
  onClick: () => opsAction("launch_probe", selectedTarget ? { target_id: selectedTarget } : {}, "Launch Recon Probe"),
});
const pulseProbeBtn = el("button", {
  type: "button",
  className: "btn teal",
  "data-fc-action": "pulse_probe",
  textContent: "PULSE PROBE",
  disabled: true,
  onClick: () => opsAction("pulse_probe", {}, "Pulse Recon Probe (5.5 km)"),
});
let curRailAlignActive = false;
const railAlignBtn = el("button", {
  type: "button",
  className: "btn amber",
  "data-fc-action": "request_rail_align",
  textContent: "REQ HELM RAIL ALIGN",
  onClick: () => {
    if (curRailAlignActive) {
      opsAction("cancel_rail_align", {}, "Cancel Rail Align");
    } else {
      opsAction("request_rail_align", { target_id: selectedTarget || null }, `Rail Align -> ${contactLabel(selectedTarget)}`);
    }
  },
});

const railGuard = document.createElement("expanse-guarded-switch");
railGuard.setAttribute("label", "FIRE RAIL (0°)");
railGuard.setAttribute("variant", "danger");
railGuard.addEventListener("trigger", () => opsAction("fire_forward", {}, "Fire Railgun"));

const ordGuard = document.createElement("expanse-guarded-switch");
ordGuard.setAttribute("label", "LAUNCH ORDNANCE");
ordGuard.setAttribute("variant", "amber");
ordGuard.hidden = true;
ordGuard.addEventListener("trigger", () => opsAction("launch_ordnance", { target_id: selectedTarget || null }, "Launch Ordnance"));

const torpGuard = document.createElement("expanse-guarded-switch");
torpGuard.setAttribute("label", "LAUNCH TORP");
torpGuard.setAttribute("variant", "danger");
torpGuard.addEventListener("trigger", () => opsAction("launch_torpedo", { target_id: selectedTarget || null }, `Launch Torpedo -> ${contactLabel(selectedTarget)}`));

const cmGuard = document.createElement("expanse-guarded-switch");
cmGuard.setAttribute("label", "LAUNCH CHAFF/CM");
cmGuard.setAttribute("variant", "teal");
cmGuard.addEventListener("trigger", () => opsAction("launch_countermeasure", {}, "Launch Countermeasure"));

let pendingSalvageJobId = "";
const acceptSalvageBtn = el("button", {
  type: "button",
  className: "btn teal",
  hidden: true,
  textContent: "ACCEPT SALVAGE JOB",
  onClick: async () => {
    if (!pendingSalvageJobId) return;
    const res = await client.sendAction("contract", { contract_id: pendingSalvageJobId });
    if (res?.ok && res.ack?.status === "accepted") {
      opsFeedbackEl.className = "term-line ok";
      opsFeedbackEl.textContent = `Confirmed: Accepted salvage job ${pendingSalvageJobId}`;
    } else {
      const why = reasonLabel(res?.ack?.reason || res?.error || "denied");
      opsFeedbackEl.className = "term-line err";
      opsFeedbackEl.textContent = `Rejected (Accept salvage job): ${why}`;
      shell.showToast(`Accept salvage job: ${why}`, "err");
    }
  },
});
const deliverBtn = el("button", {
  type: "button",
  className: "btn green",
  textContent: "DELIVER SALVAGE",
  onClick: () => opsAction("deliver_salvage", {}, "Deliver Salvage"),
});
const saveSectorBtn = el("button", {
  type: "button",
  className: "btn",
  hidden: true,
  textContent: "SAVE CHECKPOINT",
  onClick: async () => {
    const res = await client.sendAction("sector_save", {});
    if (res?.ok && res.ack?.status === "accepted") {
      opsFeedbackEl.className = "term-line ok";
      opsFeedbackEl.textContent = "Confirmed: Sector checkpoint saved to disk";
    } else {
      const why = reasonLabel(res?.ack?.reason || res?.error || "denied");
      opsFeedbackEl.className = "term-line err";
      opsFeedbackEl.textContent = `Rejected (Save checkpoint): ${why}`;
    }
  },
});
const salvageRejAlert = el("div", {
  className: "salvage-alert",
  role: "alert",
  hidden: true,
  style: "margin-top:8px;",
});
const custodyStatus = el("div", {
  className: "term-line muted",
  role: "status",
  "aria-live": "polite",
  style: "margin-top:8px;",
  textContent: "SALVAGE HANDOVER: NONE LOGGED",
});
let lastCustodyText = "";

const ROE_BTNS = [
  ["SILENT HOLD", "SILENT_COAST", "btn"],
  ["TRACK", "TRACK_ONLY", "btn"],
  ["EVADE", "EVADE_INCOMING", "btn amber"],
  ["DEFEND PD", "DEFEND_POINT", "btn teal"],
  ["COMMIT ENGAGE", "ENGAGE_AUTHORIZED", "btn danger"],
];
const roeBtns = {};
const roeRow = el("div", { className: "btn-row", style: "margin-bottom:8px;" },
  ...ROE_BTNS.map(([lbl, pol, cls]) => {
    const b = el("button", {
      type: "button",
      className: cls,
      "aria-pressed": "false",
      textContent: lbl,
      onClick: () => {
        const params = { policy: pol };
        if (pol === "ENGAGE_AUTHORIZED" && selectedTarget) params.target_id = selectedTarget;
        opsAction("set_policy", params, `ROE: ${lbl}`);
      },
    });
    roeBtns[pol] = b;
    return b;
  })
);

const leftPanel = el("section", { className: "panel accent-teal" },
  el("div", { className: "panel-head" },
    el("div", { className: "panel-title-wrap" },
      el("h2", { className: "panel-title", textContent: "CIC · OPS TACTICAL HOLOMAP" }),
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
  postureBanner,
  radar,
  cpaBanner,
  el("div", { className: "btn-row", style: "margin-top:10px;" },
    el("button", { type: "button", className: "btn teal", textContent: "ACTIVE LIDAR PING (1 MJ)", onClick: () => opsAction("sensor_ping", {}, "LIDAR Ping") }),
    probeBtn,
    pulseProbeBtn,
    sensorBtn,
    jamBtn,
    ...["DARK", "MERCHANT", "COALITION"].map((m) =>
      el("button", { type: "button", className: "btn", textContent: `IFF ${m}`, onClick: () => opsAction("set_iff", { mode: m }, `Transponder ${m}`) })
    )
  ),
  el("div", { className: "btn-row", style: "margin-top:8px;" },
    el("button", {
      type: "button",
      className: "btn danger",
      textContent: "PIN THREAT",
      onClick: () => {
        if (selectedTarget) opsDirectAction("cic_pin", { action: "add", kind: "THREAT", target_id: selectedTarget, label: selectedTarget.toUpperCase().slice(0, 24) }, "Pin Threat");
      },
    }),
    el("button", {
      type: "button",
      className: "btn teal",
      textContent: "PIN WAYPOINT",
      onClick: () => {
        if (selectedTarget) opsDirectAction("cic_pin", { action: "add", kind: "WAYPOINT", target_id: selectedTarget, label: selectedTarget.toUpperCase().slice(0, 24) }, "Pin Waypoint");
        else opsDirectAction("cic_pin", { action: "add", kind: "WAYPOINT", position_m: client.state?.position_m || [0, 0, 0], label: "OPS MARK" }, "Pin Waypoint");
      },
    }),
    el("button", {
      type: "button",
      className: "btn",
      textContent: "CLR PINS",
      onClick: () => opsDirectAction("cic_pin", { action: "clear" }, "Clear CIC Pins"),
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
    onClick: () => opsAction("target_subsystem", { subsystem: st }, `Target subsystem: ${subsystemLabel(st)}`),
  });
  subBtns[st] = b;
  return b;
}));

const pdcBtns = {};
const pdcRow = el("div", {
  className: "fc-toolbar",
  role: "toolbar",
  "aria-label": "40mm rotary PDC operating mode",
  focusgroup: "toolbar wrap",
},
  ...["HOLD", "INTERCEPT", "STRAFE", "BOTH"].map((m) => {
    const b = el("button", {
      type: "button",
      className: "btn teal",
      "aria-pressed": "false",
      textContent: `PDC ${m}`,
      onClick: () => opsAction("set_pdc_mode", { mode: m }, `PDC Mode: ${m}`),
    });
    pdcBtns[m] = b;
    return b;
  }),
  el("button", {
    type: "button",
    className: "btn amber",
    "data-fc-action": "pdc_burst",
    textContent: "PDC BURST (FLAK / CQB)",
    onClick: () => opsAction("pdc_burst", { target_id: selectedTarget || null }, "Manual 40mm PDC Burst"),
  })
);
wireToolbarRoving(pdcRow);

const pdcTurretRow = el("div", { className: "pdc-turrets-row" });
const turretDetailDisclosure = el("details", { className: "expanse-details", style: "margin-top:8px;" },
  el("summary", { textContent: "40mm PDC Turret Ring & Hit-Solution Diagnostics" }),
  el("div", { className: "details-body" }, pdcTurretRow)
);

const fcLockLabel = el("span", { id: "fc-lock-label", style: "font-weight:700;color:var(--accent-teal);", textContent: "FIRE-CONTROL LOCK: IDLE" });
const fcLockDetail = el("span", { role: "status", "aria-live": "polite", style: "color:var(--muted);", textContent: "Select a hostile contact and designate lock for ECCM ripple salvos." });
const fcProgress = el("progress", {
  className: "fc-progress",
  value: 0,
  max: 100,
  "aria-labelledby": "fc-lock-label",
});
const fcLockBtn = el("button", {
  type: "button",
  className: "btn teal",
  "data-fc-action": "designate",
  textContent: "DESIGNATE LOCK",
  onClick: () => {
    const unlock = (curFcState === "LOCKED" || curFcState === "ACQUIRING") && curFcTarget === selectedTarget;
    opsAction(
      "designate",
      { target_id: unlock ? null : (selectedTarget || null) },
      unlock ? "Break Fire-Control Lock" : `Designate Lock -> ${contactLabel(selectedTarget)}`
    );
  },
});

const salvoCountBtns = {};
const salvoGuard = document.createElement("expanse-guarded-switch");
salvoGuard.setAttribute("label", "FIRE RIPPLE SALVO ×2");
salvoGuard.setAttribute("variant", "danger");
salvoGuard.dataset.fcAction = "launch_salvo";
salvoGuard.addEventListener("trigger", () => opsAction(
  "launch_salvo",
  { target_id: selectedTarget || null, count: salvoCount },
  `Ripple Salvo ×${salvoCount} -> ${contactLabel(selectedTarget)}`
));

function refreshSalvoToolbar() {
  for (const [k, btn] of Object.entries(salvoCountBtns)) {
    const active = Number(k) === salvoCount;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-pressed", String(active));
  }
  salvoGuard.setAttribute("label", `FIRE RIPPLE SALVO ×${salvoCount}`);
}

const salvoToolbar = el("div", {
  className: "fc-toolbar",
  role: "toolbar",
  "aria-label": "Ripple salvo tube count",
  focusgroup: "toolbar wrap",
},
  fcLockBtn,
  ...[1, 2, 3, 4].map((n) => {
    const b = el("button", {
      type: "button",
      className: "btn",
      "data-salvo-count": String(n),
      "aria-pressed": String(n === salvoCount),
      textContent: `×${n}`,
      onClick: () => {
        salvoCount = n;
        refreshSalvoToolbar();
      },
    });
    salvoCountBtns[n] = b;
    return b;
  })
);
wireToolbarRoving(salvoToolbar);
refreshSalvoToolbar();

const fcLockBox = el("div", { className: "fc-lock-box" },
  el("div", { className: "fc-lock-head" }, fcLockLabel, fcLockDetail),
  fcProgress,
  el("div", { className: "btn-row" }, salvoToolbar, salvoGuard)
);

const rightPanel = el("div", { style: "display:grid;gap:12px;" },
  el("section", { className: "panel accent-danger" },
    el("div", { className: "panel-head" },
      el("div", { className: "panel-title-wrap" },
        el("h3", { className: "panel-title danger", textContent: "ENGAGEMENT ROE, LOCK-ON & FIRE CONTROL" }),
        createToggletip("optics_cam")
      )
    ),
    opsFeedbackEl,
    fcLockBox,
    el("div", { className: "kv-label", style: "margin-bottom:4px;", textContent: "CREW ENGAGEMENT POSTURE (HOLD = DEFEND PD · DISENGAGE = EVADE · COMMIT = ENGAGE)" }),
    roeRow,
    threatListEl,
    ammoGrid,
    el("div", { className: "kv-label", style: "margin:10px 0 4px;", textContent: "40MM ROTARY PDC MODE & TURRET RING" }),
    pdcRow,
    turretDetailDisclosure,
    el("div", { className: "kv-label", style: "margin:10px 0 4px;", textContent: "CALLED-SHOT SUBSYSTEM TARGET" }),
    subRow,
    el("div", { className: "kv-label", style: "margin:10px 0 4px;", textContent: "GUARDED ORDNANCE & SALVAGE HANDOVER" }),
    el("div", { className: "btn-row" }, railAlignBtn, railGuard, ordGuard, torpGuard, cmGuard, acceptSalvageBtn, deliverBtn, saveSectorBtn),
    salvageRejAlert,
    custodyStatus
  ),
  el("section", { className: "panel accent-amber" },
    el("div", { className: "panel-head" },
      el("h3", { className: "panel-title amber", textContent: "SENSOR CONTACT ROSTER & SUBSYSTEMS" }),
      boreBadge
    ),
    rosterEl,
    contactDetailEl
  )
);

root.append(el("div", { className: "grid-ops" }, leftPanel, rightPanel));

function pdcStateLabel(st) {
  switch (st) {
    case "ENGAGING": return "PDC INTERCEPTING";
    case "TRACKING": return "INBOUND · PDC READY <900m";
    case "ROE_STANDBY": return "PDC STANDBY — CLICK DEFEND PD OR COMMIT";
    case "PDC_HOLD": return "PDC ON HOLD — SWITCH TO INTERCEPT/BOTH";
    case "SILENT_HOLD": return "SILENT HOLD — PDC INHIBITED";
    case "LOW_CAP": return "LOW PD CAP (<2 MJ) — ASK ENGINEERING";
    case "BLIND_ARC": return "BLIND ARC — ASK HELM TO ROLL";
    case "DRY": return "PDC AMMO EMPTY";
    case "OFFLINE": return "PDC TURRET OFFLINE";
    default: return st || "TRACKING";
  }
}

function renderState(s) {
  curSensorMode = String(s.sensor_mode || "PASSIVE").toUpperCase();
  curJammer = Boolean(s.jammer_enabled);
  sensorBtn.textContent = `SENSOR: ${curSensorMode}`;
  jamBtn.textContent = curJammer ? "JAMMER: ON" : "JAMMER: OFF";
  jamBtn.className = curJammer ? "btn danger" : "btn amber";

  const opsOwner = s.seat_owners?.ops;
  const mine = client.holdsSeat("ops", s);
  seatBadge.textContent = !opsOwner ? "OPS: OPEN" : (mine ? "OPS: YOUR STATION" : "OPS: HELD BY OTHER");
  seatBadge.className = !opsOwner ? "pill muted" : (mine ? "pill ok" : "pill warn");

  if (s.boresight_target_id) {
    boreBadge.textContent = `${s.boresight_aligned ? "BORE LOCK" : "RCS AIM"} ${Number(s.boresight_err_deg || 0).toFixed(1)}°`;
    boreBadge.className = s.boresight_aligned ? "pill ok" : "pill warn";
  } else {
    boreBadge.textContent = "BORESIGHT: FREE";
    boreBadge.className = "pill muted";
  }

  // ROE + Engineering consequence + Mission Outcome banner
  const curPol = String(s.policy || "TRACK_ONLY").toUpperCase();
  const curPdc = String(s.pdc_mode || "INTERCEPT").toUpperCase();
  for (const [p, b] of Object.entries(roeBtns)) {
    const active = p === curPol;
    b.classList.toggle("active", active);
    b.setAttribute("aria-pressed", String(active));
  }
  for (const [m, b] of Object.entries(pdcBtns)) {
    const active = m === curPdc;
    b.classList.toggle("active", active);
    b.setAttribute("aria-pressed", String(active));
  }

  const availPct = Math.round(Number(s.available ?? 1.0) * 100);
  const pdCap = Number(s.pd_capacitor_mj ?? 12.0);
  const pdMw = Number(s.bus_pd_mw ?? 0.0);
  const tempK = Math.round(Number(s.drive_temp_k || 300));
  const rateKs = Number(s.drive_temp_rate_ks || 0);
  const rateStr = Math.abs(rateKs) < 0.05 ? "" : ` (${rateKs > 0 ? "+" : ""}${rateKs.toFixed(1)} K/s)`;
  const engNote = s.thermal_trip
    ? "ENG: THERMAL TRIP (HELM 0%)"
    : (String(s.banks?.b?.status || "").toUpperCase() === "ISOLATED" ? `ENG: BANK B ISOLATED (HELM ${availPct}%)` : `HELM CAP ${availPct}% · ${tempK} K${rateStr}`);

  const threats = Array.isArray(s.threats) ? s.threats : [];
  if (s.finished) {
    const isFail = ["DEFEAT", "FAILED", "FAILED_DEADLINE", "VICTORY_BETA"].includes(String(s.outcome || "").toUpperCase());
    postureBanner.className = isFail ? "status-banner danger" : "status-banner ok";
    postureTitleEl.textContent = outcomeLabel(s.outcome);
    postureDetailEl.textContent = `Intercepts: ${s.policy_intercepts ?? 0} [ACTUAL] · Shots: ${s.policy_shots ?? 0} [ACTUAL] · ${engNote}`;
    opsNextActionEl.textContent = "NEXT: Review sortie outcome or return to lobby.";
  } else if (threats.length && threats[0].pdc_state === "ROE_STANDBY") {
    postureBanner.className = "status-banner danger";
    postureTitleEl.textContent = `INCOMING SALVO (${Math.round(threats[0].range_m)} m [ACTUAL]) — PDC STANDBY UNDER ${policyLabel(curPol).toUpperCase()}`;
    postureDetailEl.textContent = `Click DEFEND PD to intercept, EVADE to jink/disengage, or COMMIT ENGAGE to return fire · ${engNote} · PD ${pdCap.toFixed(1)} MJ [ACTUAL] (+${pdMw.toFixed(1)} MW).`;
    opsNextActionEl.textContent = "NEXT: Click DEFEND PD or COMMIT ENGAGE immediately so 40mm PDCs engage incoming ordnance.";
  } else if (threats.length) {
    postureBanner.className = "status-banner warn";
    postureTitleEl.textContent = `ACTIVE THREATS (${threats.length}) · ROE: ${policyLabel(curPol)}`;
    postureDetailEl.textContent = `${engNote} · PD Cap ${pdCap.toFixed(1)}/12.0 MJ [ACTUAL] (+${pdMw.toFixed(1)} MW) · Intercepts ${s.policy_intercepts ?? 0}`;
    opsNextActionEl.textContent = "NEXT: Monitor PDC ammo/capacitor or click ★ PRIORITY on the closest threat.";
  } else {
    postureBanner.className = curPol === "DEFEND_POINT" || curPol === "ENGAGE_AUTHORIZED" ? "status-banner ok" : "status-banner";
    postureTitleEl.textContent = `ROE: ${policyLabel(curPol)} · PDC ${curPdc}`;
    postureDetailEl.textContent = `${engNote} · PD Cap ${pdCap.toFixed(1)}/12.0 MJ [ACTUAL] (+${pdMw.toFixed(1)} MW) · Helm ${s.armed ? "ARMED" : "CUT"}`;
    opsNextActionEl.textContent = !mine
      ? "NEXT: Click CLAIM OPS to authorize sensor sweeps, target lock, and defensive ROE."
      : (selectedTarget ? `NEXT: Click DESIGNATE LOCK on ${contactLabel(selectedTarget)} or pulse LIDAR PING.` : "NEXT: Trigger ACTIVE LIDAR PING to resolve contacts.");
  }

  // Live Fire-Control Target Lock Meter & Per-Turret PDC Ring Status
  const fc = s.fire_control && typeof s.fire_control === "object" ? s.fire_control : null;
  curFcState = fc ? String(fc.state || "IDLE").toUpperCase() : "IDLE";
  curFcTarget = fc ? String(fc.target_id || "") : "";
  const fcPct = fc ? Math.round(Math.max(0, Math.min(1, Number(fc.progress || 0))) * 100) : 0;
  const fcQueued = fc ? Number(fc.queued_count || 0) : 0;
  fcProgress.value = fcPct;
  fcProgress.className = `fc-progress ${curFcState.toLowerCase()}`;
  fcLockBox.className = `fc-lock-box${curFcState === "LOCKED" ? " locked" : (curFcState === "BROKEN" ? " broken" : "")}`;
  if (curFcState === "LOCKED") {
    fcLockLabel.style.color = "var(--accent-green)";
    fcLockLabel.textContent = `SOLID LOCK · ${contactLabel(curFcTarget)} (100% ECCM)`;
    fcLockDetail.textContent = fcQueued > 0 ? `Ripple tubes firing (${fcQueued} queued)…` : "ECCM seeker synced — ripple salvo cleared.";
  } else if (curFcState === "ACQUIRING") {
    fcLockLabel.style.color = "var(--accent-amber)";
    fcLockLabel.textContent = `ACQUIRING LOCK · ${contactLabel(curFcTarget)} (${fcPct}%)`;
    fcLockDetail.textContent = "Hold sensor track steady (ACTIVE / LIDAR PING accelerates lock).";
  } else if (curFcState === "BROKEN") {
    fcLockLabel.style.color = "var(--danger)";
    fcLockLabel.textContent = `LOCK BROKEN · ${contactLabel(curFcTarget)}`;
    fcLockDetail.textContent = `Broken by ${reasonLabel(fc?.break_reason || "track_lost")} — re-designate or ping LIDAR.`;
  } else {
    fcLockLabel.style.color = "var(--accent-teal)";
    fcLockLabel.textContent = `FIRE-CONTROL LOCK: IDLE`;
    fcLockDetail.textContent = selectedTarget ? `Click DESIGNATE LOCK to acquire ${contactLabel(selectedTarget)}.` : "Select a hostile contact to designate weapon lock.";
  }
  const lockedOnSelected = (curFcState === "LOCKED" || curFcState === "ACQUIRING") && curFcTarget === selectedTarget && Boolean(selectedTarget);
  fcLockBtn.textContent = lockedOnSelected ? "BREAK LOCK" : (curFcState === "BROKEN" ? "RE-LOCK TGT" : "DESIGNATE LOCK");
  fcLockBtn.className = lockedOnSelected ? "btn green" : (curFcState === "BROKEN" ? "btn danger" : "btn teal");

  const turrets = Array.isArray(s.pdc_turrets) ? s.pdc_turrets : [];
  const turretSig = JSON.stringify([turrets.map((t) => [t.mount_id, t.status]), s.pdc_intercept_prob ?? null]);
  if (turretSig !== lastTurretSig) {
    lastTurretSig = turretSig;
    const turretChips = turrets.map((t) => {
      const st = String(t.status || "READY").toUpperCase();
      const cls = st === "FIRING" ? "pill ok" : (["BLIND_ARC", "OFFLINE", "DRY", "LOW_CAP"].includes(st) ? "pill danger" : (st === "SLEWING" ? "pill warn" : "pill muted"));
      return el("span", { className: cls, textContent: `${String(t.mount_id || "PDC").toUpperCase()}: ${st}` });
    });
    if (s.pdc_intercept_prob != null) {
      const solnPct = Math.round(Number(s.pdc_intercept_prob) * 100);
      turretChips.push(el("span", { className: solnPct >= 65 ? "pill ok" : "pill warn", textContent: `HIT SOLN ~${solnPct}% [EST.]` }));
    }
    pdcTurretRow.replaceChildren(...turretChips);
  }

  // Live incoming threat rows with clickable PDC priority & intercept probability (diffed!)
  const pdcReady = (curPol === "DEFEND_POINT" || curPol === "ENGAGE_AUTHORIZED") && curPdc !== "HOLD";
  const threatSig = threats.length
    ? JSON.stringify(threats.map((th) => [th.id, th.priority, Math.round(Number(th.range_m || 0)), th.tti_s, Math.round(Number(th.bearing_deg || 0)), th.pdc_state, th.pdc_prob, th.pdc_hp]))
    : `NONE:${pdcReady}:${curPdc}:${pdCap.toFixed(1)}`;
  if (threatSig !== lastThreatSig) {
    lastThreatSig = threatSig;
    if (threats.length) {
      threatListEl.replaceChildren(...threats.map((th) => {
        const isPrio = Boolean(th.priority);
        const probPct = th.pdc_prob != null ? ` · ${Math.round(Number(th.pdc_prob) * 100)}%` : "";
        const hpTag = Number(th.pdc_hp || 1) > 1 ? ` · HP ${th.pdc_hp}` : "";
        return el("div", { className: `threat-row${isPrio ? " priority" : ""}` },
          el("span", {
            style: "font-weight:700;color:var(--danger);",
            textContent: `${isPrio ? "★ " : "⚠ "}${String(th.kind || "salvo").toUpperCase()} ${th.id} · ${Math.round(th.range_m)} m · TTI ${th.tti_s != null ? `${th.tti_s}s` : "—"} · BRG ${Math.round(th.bearing_deg)}°${hpTag}`,
          }),
          el("div", { className: "btn-row" },
            el("span", {
              style: `color:${th.pdc_state === "ENGAGING" ? "var(--accent-green)" : "var(--accent-amber)"};font-weight:700;`,
              textContent: `${pdcStateLabel(th.pdc_state)}${probPct}`,
            }),
            el("button", {
              type: "button",
              className: isPrio ? "btn danger" : "btn",
              "data-threat-priority": String(th.id),
              textContent: isPrio ? "★ PRIORITY" : "SET PRIORITY",
              onClick: () => opsAction("pdc_priority", { target_id: isPrio ? "clear" : th.id }, isPrio ? "Clear PDC Priority" : `PDC Priority -> ${th.id}`),
            })
          )
        );
      }));
    } else {
      threatListEl.replaceChildren(el("div", { className: "threat-row nominal" },
        el("span", { textContent: "INCOMING THREATS: NONE" }),
        el("span", { textContent: pdcReady ? `PDC ARMED (${curPdc} · ${pdCap.toFixed(1)} MJ)` : "PDC STANDBY (SELECT DEFEND PD OR COMMIT)" })
      ));
    }
  }

  radar.updateSnapshot(s, selectedTarget);

  const cpas = Array.isArray(s.nav_guidance?.cpa_threats) ? s.nav_guidance.cpa_threats : [];
  if (cpas.length) {
    const top = cpas[0];
    cpaBanner.className = "cpa-banner";
    cpaBanner.textContent = `◈ CPA ${top.risk}: ${contactLabel(top.id)} · MISS ~${Math.round(top.cpa_m || 0)} m IN ~${Number(top.t_cpa_s || 0).toFixed(1)} s [EST.] · CLOSING +${Number(top.closing_mps || 0).toFixed(1)} m/s [ACTUAL]`;
  } else {
    cpaBanner.className = "cpa-banner nominal";
    cpaBanner.textContent = "CPA MONITOR: CLEAR — NO CONVERGING COLLISION THREATS";
  }

  const pins = Array.isArray(s.cic_pins) ? s.cic_pins : [];
  const pinSig = JSON.stringify(pins);
  if (pinSig !== lastPinSig) {
    lastPinSig = pinSig;
    pinBar.replaceChildren(...(pins.length ? pins.map((p) => {
      const kindCls = String(p.kind || "WAYPOINT").toLowerCase();
      return el("span", { className: `pin-chip ${kindCls}` },
        el("span", { textContent: `${String(p.kind || "WPT")} · ${String(p.label || p.id).slice(0, 24).toUpperCase()} (${String(p.seat || "CIC").toUpperCase()})` }),
        el("button", {
          type: "button",
          className: "pin-chip-del",
          "aria-label": `Remove pin ${p.id}`,
          textContent: "×",
          onClick: () => opsDirectAction("cic_pin", { action: "remove", pin_id: p.id }, "Remove Pin"),
        })
      );
    }) : [el("span", { className: "term-line muted", textContent: "NO SHARED CIC PINS — SHIFT+CLICK RADAR OR PIN SELECTED TARGET" })]));
  }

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

  const consObj = s.contracts && typeof s.contracts === "object" ? s.contracts : {};
  const salvageJob = Object.values(consObj).find((c) => c && ["haul_salvage", "gravity_salvage"].includes(c.kind)) || null;
  pendingSalvageJobId = salvageJob?.id || "";
  const jobAvailable = Boolean(salvageJob && salvageJob.status === "AVAILABLE" && !s.active_contract_id);
  acceptSalvageBtn.hidden = !salvageJob;
  acceptSalvageBtn.disabled = !jobAvailable;
  acceptSalvageBtn.textContent = salvageJob?.status === "COMPLETED"
    ? "JOB PAID"
    : (s.active_contract_id === pendingSalvageJobId ? "JOB ACTIVE" : `ACCEPT JOB (+${Number(salvageJob?.reward_credits ?? 500)} cr)`);
  saveSectorBtn.hidden = !salvageJob && !s.salvage_receipt;

  const rej = s.salvage_rejection && typeof s.salvage_rejection === "object" ? s.salvage_rejection : null;
  if (rej) {
    salvageRejAlert.hidden = false;
    salvageRejAlert.textContent = `WRONG RECEIVING BERTH: ${contactLabel(rej.berth_id)} refused ${contactLabel(rej.target_id)}. Custody remains on ${contactLabel(rej.custodian)} — divert to ${contactLabel(rej.expected_berth)}.`;
  } else {
    salvageRejAlert.hidden = true;
  }

  const rcp = s.salvage_receipt;
  const crTotal = Number(s.credits || 0);
  const nextCustodyText = rcp
    ? `RECEIPT ${rcp.id}: ${rcp.cargo_label || contactLabel(rcp.target_id)} -> ${rcp.customer || contactLabel(rcp.custodian)} (${contactLabel(rcp.berth_id || rcp.custodian)}) · +${Number(rcp.reward_credits ?? 0)} cr (TOTAL ${crTotal} cr · PEAK ${Math.round(rcp.peak_load_n || 0)} N)`
    : (salvageJob
      ? `SALVAGE JOB (${salvageJob.status || "AVAILABLE"}): ${salvageJob.cargo_label || contactLabel(salvageJob.target_id)} -> ${contactLabel(salvageJob.dest_berth)} (+${Number(salvageJob.reward_credits ?? 500)} cr · CREDITS ${crTotal} cr)`
      : "SALVAGE HANDOVER: NONE LOGGED");
  if (nextCustodyText !== lastCustodyText) {
    lastCustodyText = nextCustodyText;
    custodyStatus.textContent = nextCustodyText;
    custodyStatus.className = rcp ? "term-line ok" : "term-line muted";
  }

  const ammoRows = [
    [gmbDeg > 0 ? `GIMBAL RAIL (±${gmbDeg}°)` : "RAIL SLUGS (0°)", `${s.railgun_ammo ?? 0}/${s.railgun_ammo_cap ?? 0}`, "amber"],
    [ordVar === "smart" ? "SMART TORPEDOES" : "TORPEDOES", `${s.torpedo_ammo ?? 0}/${s.torpedo_ammo_cap ?? 0}`, "danger"],
    ["PDC 40MM & CAP", `${s.pd_ammo ?? 0} rds · ${pdCap.toFixed(1)} MJ`, pdCap < 2.5 ? "danger" : "teal"],
    ["CM / PROBES", `${s.cm_ammo ?? 0} CM · ${s.probe_ammo ?? 0}/${s.probe_ammo_cap ?? 0} PRB`, "green"],
  ];
  const activeProbes = Array.isArray(s.probes) ? s.probes : [];
  probeBtn.textContent = `LAUNCH PROBE (${s.probe_ammo ?? 0})`;
  probeBtn.disabled = !mine || (s.probe_ammo ?? 0) <= 0 || pdCap < 0.4;
  const pulseReady = activeProbes.some((p) => p && !p.pulse_used);
  pulseProbeBtn.textContent = activeProbes.length ? `PULSE PROBE (${activeProbes.length})` : "PULSE PROBE";
  pulseProbeBtn.disabled = !mine || !pulseReady;
  const rar = s.rail_align_request && typeof s.rail_align_request === "object" ? s.rail_align_request : null;
  curRailAlignActive = Boolean(rar);
  const helmOwn = s.seat_owners?.helm || "";
  const otherHelm = Boolean(helmOwn) && !client.holdsSeat("helm", s);
  railAlignBtn.textContent = curRailAlignActive ? "CANCEL RAIL ALIGN" : (otherHelm ? "REQ HELM RAIL ALIGN" : "ALIGN & FIRE RAIL");
  railAlignBtn.disabled = !mine || ((s.railgun_ammo ?? 0) <= 0 && !curRailAlignActive);
  if (ordFam === "rocket" || ordFam === "missile") {
    ammoRows.push([ordFam === "rocket" ? "70MM ROCKETS" : "GUIDED MISSILES", `${ordAmmo}/${ordCap}`, "amber"]);
  }
  ammoGrid.replaceChildren(...ammoRows.map(([k, v, cls]) => el("div", { className: "kv-card" },
    el("div", { className: "kv-label", textContent: k }),
    el("div", { className: `kv-val ${cls}`, textContent: v })
  )));

  const tracks = s.tracks || {};
  const entries = Object.entries(tracks).filter(([, t]) => !t.lost);
  if ((!selectedTarget || !tracks[selectedTarget] || tracks[selectedTarget].lost) && entries.length) {
    const firstHostile = entries.find(([, t]) => Boolean(t.hostile));
    selectedTarget = firstHostile ? firstHostile[0] : entries[0][0];
  }
  const spz = Number(s.position_m?.[2] || 0);
  const rosterRows = entries.map(([tid, tr]) => {
    const qual = tr.bearing_only ? "BEARING ONLY" : tr.occluded ? "OUT OF SIGHT" : (tr.lock_quality || "TRACK");
    const dz = Array.isArray(tr.position_m) ? Math.round(Number(tr.position_m[2] || 0) - spz) : 0;
    const zTag = Math.abs(dz) >= 15 ? (dz > 0 ? ` △+${dz}m` : ` ▽${dz}m`) : "";
    const rng = tr.bearing_only ? "Bearing ray" : `${Math.round(Number(tr.range_m || 0))} m${zTag}`;
    return { tid, tr, qual, rng, isSel: tid === selectedTarget };
  });
  const rosterSig = JSON.stringify(rosterRows.map((r) => [r.tid, r.qual, r.rng, r.isSel]));
  if (rosterSig !== lastRosterSig) {
    lastRosterSig = rosterSig;
    rosterEl.replaceChildren(...(rosterRows.length ? rosterRows.map((r) =>
      el("button", {
        type: "button",
        className: `roster-row ${r.isSel ? "selected" : ""}`,
        "aria-pressed": String(r.isSel),
        onClick: () => { selectedTarget = r.tid; renderState(client.state || {}); },
      },
        el("span", { style: `color:${r.tr.hostile ? "var(--danger)" : "var(--accent-green)"};font-weight:700;`, textContent: `${r.isSel ? "▶ " : ""}${contactLabel(r.tid)} [${r.qual}]` }),
        el("span", { textContent: r.rng })
      )
    ) : [el("div", { className: "term-line muted", style: "padding:8px;", textContent: "NO CONTACTS IN SENSOR VOLUME — TRIGGER LIDAR PING" })]));
  }

  // Selected contact detail + hostile subsystem telemetry when LOCKED (diffed!)
  const selTr = selectedTarget ? tracks[selectedTarget] : null;
  const detailSig = selTr
    ? JSON.stringify([selectedTarget, selTr.lost, selTr.bearing_only, selTr.lock_quality, Math.round(Number(selTr.range_m || 0)), selTr.subsystems || null])
    : "none";
  if (detailSig !== lastDetailSig) {
    lastDetailSig = detailSig;
    if (selTr) {
      const qual = selTr.lost ? "LOST" : selTr.bearing_only ? "BEARING ONLY" : (selTr.lock_quality || "TRACK");
      const rngStr = selTr.bearing_only || selTr.range_m == null ? "Unknown" : `${Math.round(Number(selTr.range_m))} m`;
      const subChips = selTr.subsystems && typeof selTr.subsystems === "object"
        ? Object.entries(selTr.subsystems).map(([sk, sv]) => {
          const hp = Math.round(Number(sv?.health ?? 1) * 100);
          const st = String(sv?.status || "NOMINAL").toUpperCase();
          const cls = st === "NOMINAL" ? "pill ok" : (st === "DEGRADED" ? "pill warn" : "pill danger");
          return el("span", { className: cls, textContent: `${subsystemLabel(sk)} ${hp}%` });
        })
        : [el("span", { className: "term-line muted", textContent: selTr.hostile ? "Acquire LOCKED track to resolve enemy subsystems." : "Friendly / navigation contact." })];
      contactDetailEl.replaceChildren(
        el("div", { className: "mono", style: "font-weight:700;color:var(--accent-amber);", textContent: `▶ ${contactLabel(selectedTarget)} · ${qual} · Range ${rngStr}` }),
        el("div", { className: "btn-row" }, ...subChips)
      );
    } else {
      contactDetailEl.replaceChildren(el("div", { className: "term-line muted", textContent: "Select a contact to inspect range, lock state, and subsystems." }));
    }
  }
}

client.addEventListener("state", (ev) => renderState(ev.detail || {}));
client.addEventListener("ship-event", (ev) => {
  const e = ev.detail || {};
  const r = String(e.reason || "");
  if (r === "pd_intercept") {
    opsFeedbackEl.className = "term-line ok";
    opsFeedbackEl.textContent = `PDC destroyed incoming threat (${e.salvo_id || ""})!`;
  } else if (r === "pdc_flak_hit") {
    opsFeedbackEl.className = "term-line sys";
    opsFeedbackEl.textContent = `PDC flak hit ${e.salvo_id || ""} (${e.hp_left ?? 1} HP remaining) — firing follow-up burst!`;
  } else if (r === "pdc_manual_burst") {
    opsFeedbackEl.className = "term-line ok";
    opsFeedbackEl.textContent = `Manual 40mm PDC ${e.mode || "flak"} burst fired!`;
  } else if (r === "lock_acquired") {
    opsFeedbackEl.className = "term-line ok";
    opsFeedbackEl.textContent = `Solid fire-control lock achieved on ${contactLabel(e.target_id)} — ECCM ready!`;
  } else if (r === "lock_broken") {
    opsFeedbackEl.className = "term-line err";
    opsFeedbackEl.textContent = `Fire-control lock broken on ${contactLabel(e.target_id)} (${reasonLabel(e.detail || "track_lost")})!`;
  } else if (r === "salvo_ripple_queued") {
    opsFeedbackEl.className = "term-line ok";
    opsFeedbackEl.textContent = `Ripple salvo ×${e.count || 1} away toward ${contactLabel(e.target_id)}!`;
  } else if (r === "cm_spoof") {
    opsFeedbackEl.className = "term-line ok";
    opsFeedbackEl.textContent = `Countermeasure decoy spoofed incoming salvo!`;
  } else if (r === "target_subsystem_hit") {
    opsFeedbackEl.className = "term-line ok";
    const subTxt = subsystemLabel(e.subsystem || "") || "Hull";
    const statusTxt = e.status === "OFFLINE" || e.status === "DESTROYED" ? ` (${e.status})` : "";
    const prefix = e.precision ? "PRECISION HIT" : "Hit confirmed";
    opsFeedbackEl.textContent = `${prefix} on ${contactLabel(e.target_id)} · ${subTxt}${statusTxt}!`;
  } else if (r === "target_neutralized") {
    opsFeedbackEl.className = "term-line ok";
    const killMap = {
      reactor_breach: "REACTOR BREACH",
      mobility_kill: "MOBILITY KILL",
      hull_shatter: "HULL SHATTER",
    };
    const kTxt = killMap[String(e.kill_kind || "").toLowerCase()] || "DESTROYED";
    opsFeedbackEl.textContent = `${contactLabel(e.target_id)} destroyed — ${kTxt}!`;
  } else if (r === "incoming_salvo") {
    opsFeedbackEl.className = "term-line err";
    opsFeedbackEl.textContent = `Warning: Incoming hostile salvo detected (${e.salvo_id || ""})!`;
  } else if (r === "salvo_impact") {
    opsFeedbackEl.className = "term-line err";
    opsFeedbackEl.textContent = `Hull impact taken — coordinate with Engineering!`;
  }
});
client.init();
