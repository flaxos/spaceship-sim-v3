// /helm — Auxiliary Helm Astrogation, Navball, Braking Ladder, Bridge/Wall, Course Plotter, CIC Pins & Guarded MASTER CUT
import "../components.js";
import { ShipClient, el } from "../ship_client.js";
import { bridgeClassLabel, camWallLabel, contactLabel, reasonLabel } from "../labels.js";
import { mountShell } from "../shell.js";
import { createTacticalWatch } from "../tactical_watch.js";
import { createToggletip } from "../tooltips.js";

const assistNames = {
  MANUAL: "Manual flight", ALIGN_PROGRADE: "Facing travel", FLIP_RETROGRADE: "Turning to brake",
  HARD_FLIP_BURN: "Hard flip & burn",
  HOLD_ATTITUDE: "Holding heading", KILL_VELOCITY: "Cancelling drift",
  GOTO_TARGET: "Approaching destination", DOCK_ALIGN: "Aligning for docking", PLOT_COURSE: "Following course",
};
const assistPhaseNames = {
  BRACE: "Brace", HARD_FLIP: "Combat flip", HARD_BURN: "Hard burn", RCS_TRIM: "RCS trim",
};
const assistLabel = (mode) => assistNames[mode || "MANUAL"] ?? String(mode).toLowerCase().replaceAll("_", " ");
function assistReadoutText(s) {
  const mode = String(s?.assist_mode || "MANUAL").toUpperCase();
  if (mode === "HARD_FLIP_BURN") {
    const phase = String(s?.assist_phase || "").toUpperCase();
    const cd = Number(s?.hard_flip_countdown_s || 0);
    if (phase === "BRACE" && cd > 0) return `Hard flip · Brace ${cd.toFixed(1)}s`;
    const pLbl = assistPhaseNames[phase] || phase.toLowerCase().replaceAll("_", " ");
    return pLbl ? `Hard flip · ${pLbl}` : "Hard flip & burn";
  }
  return assistLabel(mode);
}

function finiteVec3(v) {
  return Array.isArray(v) && v.length === 3 && v.every((n) => Number.isFinite(Number(n))) ? v.map(Number) : null;
}

function dockLatchHint(s, fresh) {
  if (!fresh) return { ready: false, docked: false, headline: "[L] LATCH · TELEMETRY STALE", detail: "Await fresh docking readings" };
  if (s.dock_state === "HARD_LATCH") return { ready: false, docked: true, headline: "DOCKED · [U] UNDOCK", detail: "Hard-latched at berth — drive zeroed" };
  const dm = s.dock_metrics;
  if (!dm || typeof dm !== "object") return { ready: false, docked: false, headline: "[L] LATCH · WHEN READY", detail: "Await docking readings" };
  if (dm.corridor_ok) return { ready: true, docked: false, headline: "[L] LATCH · PRESS L TO DOCK", detail: "Corridor locked — press L or click HARD LATCH" };
  for (const k of ["axial_m", "lateral_m", "angle_deg", "roll_deg", "closing_mps", "lateral_mps"]) {
    if (dm[k] === undefined || dm[k] === null || !Number.isFinite(Number(dm[k]))) {
      return { ready: false, docked: false, headline: "[L] LATCH · WHEN READY", detail: "Await docking readings" };
    }
  }
  if (Math.abs(Number(dm.closing_mps)) > 0.35) return { ready: false, docked: false, headline: "[L] LATCH · BLOCKED", detail: "Match speed · max 0.35 m/s" };
  if (Number(dm.lateral_mps) > 0.15) return { ready: false, docked: false, headline: "[L] LATCH · BLOCKED", detail: "Stop drift · limit 0.15 m/s" };
  if (Number(dm.angle_deg) > 8.0) return { ready: false, docked: false, headline: "[L] LATCH · BLOCKED", detail: "Align nose · within 8 deg" };
  if (Number(dm.roll_deg) > 15.0) return { ready: false, docked: false, headline: "[L] LATCH · BLOCKED", detail: "Level roll · within 15 deg" };
  if (Number(dm.lateral_m) > 0.75) return { ready: false, docked: false, headline: "[L] LATCH · BLOCKED", detail: "Center pip · within 0.75 m" };
  if (Math.hypot(Number(dm.axial_m), Number(dm.lateral_m)) > 5.0) return { ready: false, docked: false, headline: "[L] LATCH · BLOCKED", detail: "Approach · within 5 m" };
  return { ready: false, docked: false, headline: "[L] LATCH · WHEN READY", detail: "Wait for latch clearance" };
}

function arrivalTimingReadings(s, fresh) {
  const out = {
    coast: "Closing estimate unavailable",
    plan: "Rendezvous plan unavailable",
    flip: "Flip timing unavailable · Max-thrust estimate unavailable",
  };
  const target = String(s.beacon_id || s.berth_id || "");
  const track = s.tracks?.[target];
  if (!fresh || (track && (track.lost || track.bearing_only))) {
    out.coast = "Closing estimate unavailable · stale readings";
    return out;
  }
  const pos = finiteVec3(s.position_m);
  const vel = finiteVec3(s.velocity_mps);
  const dst = finiteVec3(s.beacon_position_m || s.berth_position_m);
  const tvel = finiteVec3(s.beacon_velocity_mps) || [0, 0, 0];
  if (pos && vel && dst) {
    const off = [dst[0] - pos[0], dst[1] - pos[1], dst[2] - pos[2]];
    const dist = Math.hypot(off[0], off[1], off[2]);
    const rel = [vel[0] - tvel[0], vel[1] - tvel[1], vel[2] - tvel[2]];
    const dir = dist > 0.01 ? [off[0] / dist, off[1] / dist, off[2] / dist] : [1, 0, 0];
    const closing = dist > 0.01 ? (rel[0] * dir[0] + rel[1] * dir[1] + rel[2] * dir[2]) : 0;
    const sw = [rel[0] - dir[0] * closing, rel[1] - dir[1] * closing, rel[2] - dir[2] * closing];
    const sideways = Math.hypot(sw[0], sw[1], sw[2]);
    if (closing <= 0.05) {
      out.coast = `Closing ${closing >= 0 ? "+" : ""}${closing.toFixed(2)} m/s [ACTUAL] · no closing estimate`;
    } else if (sideways > Math.max(0.05, closing * 0.02)) {
      out.coast = `Closing +${closing.toFixed(2)} m/s [ACTUAL] · sideways drift; no estimate`;
    } else {
      out.coast = `Coast ~${Math.round(dist / closing)}s [EST.] at +${closing.toFixed(2)} m/s [ACTUAL] · no stop`;
    }
  }
  const pc = s.plotted_course;
  if (pc && typeof pc === "object" && pc.feasible && pc.arrival_mode === "RENDEZVOUS" &&
      !pc.hazard_body && pc.feasibility_note === "NOMINAL" &&
      (!target || !pc.target_id || pc.target_id === target) &&
      Number.isFinite(Number(pc.eta_s)) && Number(pc.eta_s) > 0) {
    out.plan = `Rendezvous plan total ~${Math.round(Number(pc.eta_s))}s [EST.] · at staging`;
    const legs = Number(pc.leg_count ?? 1);
    const via = Array.isArray(pc.via_waypoints_m) ? pc.via_waypoints_m : [];
    const flipS = Number(pc.flip_time_s);
    if (legs === 1 && via.length === 0 && Number.isFinite(flipS) && flipS >= 0 && flipS <= Number(pc.eta_s)) {
      out.flip = `Plan flip +${Math.round(flipS)}s [EST.] (at staging) · Max-thrust estimate unavailable`;
    }
  }
  return out;
}

const client = new ShipClient(["summary", "navigation", "propulsion", "tracks", "command", "alerts", "tactical"]);
const shell = mountShell(client, "helm");
const root = document.getElementById("workspace");
root.append(createTacticalWatch(client, "helm", shell));

// PU-18 — Authoritative Mission Objectives & Live Ship Situation Card
const missionBadgeEl = el("span", { className: "pill teal", textContent: "ACTIVE" });
const missionTitleEl = el("span", { className: "panel-title", textContent: "MISSION OBJECTIVES" });
const missionDeadlineEl = el("span", { className: "pill amber mono", hidden: true });
const missionStepEl = el("div", { className: "mono", style: "color:var(--ink);font-weight:700;" }, "Awaiting mission telemetry...");
const missionSitEl = el("div", { className: "mono", style: "color:var(--accent-teal);margin-top:2px;" }, "");
const missionDetailsEl = el("div", { className: "details-body", style: "color:var(--muted);display:grid;gap:4px;" });
const missionDisclosureEl = el("details", { className: "expanse-details", id: "helmMissionDetails" },
  el("summary", { textContent: "Mission Briefing, Win & Loss Conditions Detail" }),
  missionDetailsEl
);
const missionToggleBtn = el("button", {
  type: "button",
  className: "btn",
  textContent: "BRIEFING / WIN-LOSS",
  onClick: () => {
    missionDisclosureEl.open = !missionDisclosureEl.open;
    missionToggleBtn.textContent = missionDisclosureEl.open ? "HIDE BRIEFING" : "BRIEFING / WIN-LOSS";
  },
});
missionDisclosureEl.addEventListener("toggle", () => {
  missionToggleBtn.textContent = missionDisclosureEl.open ? "HIDE BRIEFING" : "BRIEFING / WIN-LOSS";
});
const missionPanel = el(
  "section",
  { id: "helmMissionCard", className: "panel accent-teal", style: "margin-bottom:12px;" },
  el("div", { className: "panel-head" },
    el("div", { style: "display:flex;align-items:center;gap:8px;flex-wrap:wrap;" }, missionTitleEl, missionBadgeEl, missionDeadlineEl),
    missionToggleBtn
  ),
  missionStepEl,
  missionSitEl,
  missionDisclosureEl
);
root.append(missionPanel);

function renderMissionCard(s) {
  const mb = s.mission_brief && typeof s.mission_brief === "object" ? s.mission_brief : null;
  const ms = s.mission_status && typeof s.mission_status === "object" ? s.mission_status : null;
  if (!mb && !ms) {
    missionPanel.hidden = true;
    return;
  }
  missionPanel.hidden = false;
  if (mb?.title) missionTitleEl.textContent = `MISSION · ${String(mb.title).toUpperCase()}`;
  const warns = Array.isArray(ms?.warn) ? ms.warn : [];
  const urgent = warns.some((w) => ["BREACH", "INCOMING", "THERMAL_TRIP", "NO_FUEL", "DEADLINE", "BRAKE_NEG"].includes(String(w)));
  missionBadgeEl.textContent = s.finished ? String(s.outcome || "COMPLETE").replaceAll("_", " ") : (urgent ? "ALERT" : (warns.length ? "CAUTION" : "NOMINAL"));
  missionBadgeEl.className = `pill ${s.finished ? "ok" : (urgent ? "err" : (warns.length ? "warn" : "teal"))}`;
  if (ms && Number.isFinite(Number(ms.dl_s))) {
    const rem = Math.max(0, Math.round(Number(ms.dl_s)));
    const mm = Math.floor(rem / 60);
    const ss = String(rem % 60).padStart(2, "0");
    missionDeadlineEl.textContent = `T-${mm}:${ss}`;
    missionDeadlineEl.hidden = false;
  } else {
    missionDeadlineEl.hidden = true;
  }
  missionStepEl.textContent = ms?.step ? `OBJECTIVE: ${ms.step}` : (mb?.win_conditions?.[0] || "Mission active");
  missionSitEl.textContent = ms?.sit ? `SITUATION: ${ms.sit}` : "";
  missionSitEl.style.color = urgent ? "var(--coral, #ff7066)" : (warns.length ? "var(--amber, #ffb84d)" : "var(--teal, #8de4dd)");
  const rows = [];
  if (mb?.summary) rows.push(el("div", { style: "color:var(--ink);" }, mb.summary));
  if (mb?.role_hint) rows.push(el("div", { style: "color:var(--amber, #ffb84d);" }, `CREW: ${mb.role_hint}`));
  const chk = Array.isArray(ms?.chk) ? ms.chk : [];
  if (Array.isArray(mb?.win_conditions) && mb.win_conditions.length) {
    rows.push(el("div", { style: "color:var(--green, #62f5a8);font-weight:700;margin-top:4px;" }, "WIN CONDITIONS"));
    mb.win_conditions.forEach((w, idx) => {
      const mark = chk[idx] === 1 ? "[x]" : "[ ]";
      rows.push(el("div", { className: "mono", style: "color:var(--ink);" }, `${mark} ${w}`));
    });
  }
  if (Array.isArray(mb?.loss_conditions) && mb.loss_conditions.length) {
    rows.push(el("div", { style: "color:var(--coral, #ff7066);font-weight:700;margin-top:4px;" }, "LOSS CONDITIONS"));
    mb.loss_conditions.forEach((l) => {
      rows.push(el("div", { className: "mono", style: "color:#ffd0cc;" }, `! ${l}`));
    });
  }
  missionDetailsEl.replaceChildren(...rows);
}

// Sprint 73 — Salvage Job & Industrial Winch Console (auto-hidden when scenario has no salvage job)
let activeSalvageContractId = "";
let activeSalvageTargetId = "";
let lastHelmPinSig = "";

async function helmCmd(kind, payload, label) {
  const res = await client.sendAction(kind, payload);
  if (!res?.ok || (res.ack && res.ack.status !== "accepted")) {
    shell.showToast(`${label || kind}: ${reasonLabel(res?.ack?.reason || res?.error || "denied")}`, "err");
  }
  return res;
}
const salvageCreditsPill = el("span", { className: "pill ok", textContent: "CREDITS: 0 cr" });
const salvageCustodyPill = el("span", { className: "pill muted", textContent: "CUSTODY: ADRIFT" });
const salvageManifestEl = el("div", { className: "mono", style: "font-size:12px;color:var(--ink);" }, "Waiting for salvage manifest...");
const salvageSteps = [
  el("li", { className: "milestone-step", textContent: "1. ACCEPT JOB" }),
  el("li", { className: "milestone-step", textContent: "2. ATTACH GRAPPLE" }),
  el("li", { className: "milestone-step", textContent: "3. HAUL & DELIVER" }),
  el("li", { className: "milestone-step", textContent: "4. RECEIPT & PAYOUT" }),
];
const salvageStepList = el("ol", { className: "milestone-steps", role: "list", "aria-label": "Salvage job milestones" }, ...salvageSteps);
const salvageFeedbackEl = el("div", {
  className: "term-line sys",
  role: "status",
  "aria-live": "polite",
  textContent: "Salvage desk ready.",
});
const salvageRejectTitle = el("div", { className: "status-banner-title" });
const salvageRejectDetail = el("div", { className: "status-banner-detail" });
const salvageRejectBanner = el("div", { className: "salvage-alert", role: "alert", hidden: true }, salvageRejectTitle, salvageRejectDetail);
const salvageReceiptTitle = el("div", { className: "status-banner-title" });
const salvageReceiptDetail = el("div", { className: "status-banner-detail" });
const salvageReceiptCard = el("div", { className: "salvage-receipt-card", hidden: true }, salvageReceiptTitle, salvageReceiptDetail);
const salvageMetricsGrid = el("div", { className: "kv-grid" });

async function salvageCmd(kind, payload, label) {
  const res = await client.sendAction(kind, payload);
  if (res?.ok && res.ack?.status === "accepted") {
    salvageFeedbackEl.className = "term-line ok";
    salvageFeedbackEl.textContent = `Confirmed: ${label}`;
  } else {
    const why = reasonLabel(res?.ack?.reason || res?.error || "denied");
    salvageFeedbackEl.className = "term-line err";
    salvageFeedbackEl.textContent = `Rejected (${label}): ${why}`;
    shell.showToast(`${label}: ${why}`, "err");
  }
  return res;
}

const acceptJobBtn = el("button", {
  type: "button",
  className: "btn green",
  textContent: "ACCEPT SALVAGE JOB",
  onClick: () => {
    if (activeSalvageContractId) salvageCmd("contract", { contract_id: activeSalvageContractId }, "Accept salvage job");
  },
});
const grappleBtn = el("button", {
  type: "button",
  className: "btn teal",
  textContent: "[T] ATTACH GRAPPLE",
  onClick: () => {
    const attached = String(client.state?.tether_state || "FREE").toUpperCase() === "ATTACHED";
    if (attached) {
      salvageCmd("tether", { action: "detach", target_id: null }, "Detach grapple");
    } else {
      salvageCmd("tether", { action: "attach", target_id: activeSalvageTargetId || null }, `Attach grapple -> ${contactLabel(activeSalvageTargetId)}`);
    }
  },
});
const winchReelBtn = el("button", {
  type: "button",
  className: "btn amber",
  textContent: "REEL IN",
  onClick: () => salvageCmd("tether", { action: "reel", target_id: null }, "Winch reel in"),
});
const winchHoldBtn = el("button", {
  type: "button",
  className: "btn",
  textContent: "HOLD DRUM",
  onClick: () => salvageCmd("tether", { action: "hold", target_id: null }, "Winch hold drum"),
});
const winchPayoutBtn = el("button", {
  type: "button",
  className: "btn",
  textContent: "PAY OUT",
  onClick: () => salvageCmd("tether", { action: "payout", target_id: null }, "Winch pay out"),
});
const deliverJobBtn = el("button", {
  type: "button",
  className: "btn green",
  textContent: "DELIVER SALVAGE",
  onClick: () => salvageCmd("ops", { action: "deliver_salvage", params: {} }, "Deliver salvage at berth"),
});
const saveJobBtn = el("button", {
  type: "button",
  className: "btn teal",
  textContent: "[F9] SAVE CHECKPOINT",
  onClick: () => salvageCmd("sector_save", {}, "Save sector checkpoint"),
});

const salvagePanel = el("section", { className: "panel accent-amber salvage-panel", hidden: true },
  el("div", { className: "panel-head" },
    el("h2", { className: "panel-title amber", textContent: "SALVAGE JOB & INDUSTRIAL WINCH" }),
    el("div", { className: "btn-row" }, salvageCustodyPill, salvageCreditsPill)
  ),
  salvageManifestEl,
  salvageStepList,
  salvageRejectBanner,
  salvageReceiptCard,
  salvageMetricsGrid,
  el("div", { className: "btn-row" }, acceptJobBtn, grappleBtn, winchReelBtn, winchHoldBtn, winchPayoutBtn, deliverJobBtn, saveJobBtn),
  salvageFeedbackEl
);
root.append(salvagePanel);

const navball = document.createElement("expanse-navball");
const brakingBar = document.createElement("expanse-braking-bar");
const seatBadge = el("span", { className: "pill muted", textContent: "HELM: OPEN" });
const kpiGrid = el("div", { className: "kv-grid" });

const hdgIn = el("input", { className: "field", type: "number", value: "0", min: "0", max: "359", style: "inline-size:78px;" });
const pitIn = el("input", { className: "field", type: "number", value: "0", min: "-89", max: "89", style: "inline-size:72px;" });
const rolIn = el("input", { className: "field", type: "number", value: "0", min: "-180", max: "180", style: "inline-size:72px;" });

const destIn = el("input", { className: "field", placeholder: "Destination or x, y, z coordinates", style: "flex:1 1 180px;" });
const modeSel = el("select", { className: "field" },
  ...Object.entries({ RENDEZVOUS: "Match velocity", FLYBY: "Fly past", ORBIT: "Enter orbit", DOCK: "Dock" })
    .map(([value, textContent]) => el("option", { value, textContent }))
);
const thrSel = el("select", { className: "field" },
  ...[["100%", "1.0"], ["75%", "0.75"], ["50%", "0.5"], ["25%", "0.25"]].map(([l, v]) => el("option", { value: v, textContent: `THR ${l}` }))
);
const plotInfo = el("div", { className: "mono", style: "font-size:12px;color:var(--accent-teal);margin-top:8px;" }, "NO COURSE PLOTTED");
const timingCoastEl = el("span", { textContent: "Closing estimate unavailable" });
const timingPlanEl = el("span", { textContent: "Rendezvous plan unavailable" });
const timingFlipEl = el("span", { textContent: "Flip timing unavailable · Max-thrust estimate unavailable" });
const timingBox = el("div", { className: "timing-box" },
  el("div", { className: "timing-row" }, el("span", { className: "kv-label", textContent: "COAST ETA" }), timingCoastEl),
  el("div", { className: "timing-row" }, el("span", { className: "kv-label", textContent: "PLANNED RENDEZVOUS" }), timingPlanEl),
  el("div", { className: "timing-row" }, el("span", { className: "kv-label", textContent: "WHEN TO FLIP" }), timingFlipEl)
);

const dockReadyBanner = el("div", { className: "dock-ready-banner", role: "status", "aria-live": "polite", textContent: "[L] LATCH · WHEN READY" });
const dockCanvas = el("canvas", { className: "hud-canvas", width: "260", height: "210", style: "max-inline-size:260px;margin-inline:auto;" });
const dockInfo = el("div", { className: "mono", style: "font-size:12px;color:var(--muted);text-align:center;margin-top:6px;" }, "Await docking readings");

const bridgeStatus = el("div", { className: "mono", style: "font-size:11px;color:var(--accent-teal);" }, "Flight Deck · Optics nominal");
const shutterBtn = el("button", {
  type: "button",
  className: "btn amber",
  textContent: "TOGGLE SHUTTERS",
  onClick: () => client.sendAction("engineering", { action: "bridge_shutter", params: { closed: null } }),
});
const wallBtns = {};
const wallRow = el("div", { className: "btn-row" },
  shutterBtn,
  ...[["FWD", "FWD_OPTICAL"], ["AFT RETRO", "AFT_RETRO"], ["DOCK", "DOCK_CAM"], ["WIRE", "SYNTHETIC_WIRE"]].map(([lbl, mode]) => {
    const b = el("button", {
      type: "button",
      className: "btn teal",
      textContent: lbl,
      onClick: () => client.sendAction("engineering", { action: "cam_wall_mode", params: { mode } }),
    });
    wallBtns[mode] = b;
    return b;
  })
);

const pinBar = el("div", { className: "pin-bar" });

const masterCut = document.createElement("expanse-guarded-switch");
masterCut.setAttribute("label", "MASTER CUT (ALL DRIVE ZERO)");
masterCut.setAttribute("variant", "danger");
masterCut.addEventListener("trigger", () => client.sendAction("cut", {}));

const hardFlipBtn = el("button", {
  id: "helmHardFlipBtn",
  type: "button",
  className: "btn danger",
  textContent: "Hard flip & burn",
  "aria-label": "Execute immediate hard Expanse flip and burn maneuver",
  onClick: () => client.sendAction("assist", { mode: "HARD_FLIP_BURN", target_id: null }),
});
const armFlipBtn = el("button", {
  id: "helmArmFlipBtn",
  type: "button",
  className: "btn amber",
  textContent: "Arm flip (3s)",
  "aria-label": "Arm 3 second crew brace countdown for hard flip and burn",
  onClick: () => client.sendAction("assist", { mode: "HARD_FLIP_BURN", target_id: null, countdown_s: 3.0 }),
});

const helmPanel = el("section", { className: "panel accent-teal" },
  el("div", { className: "panel-head" },
    el("div", { className: "panel-title-wrap" },
      el("h2", { className: "panel-title", textContent: "HELM ATTITUDE, BRAKING & MASTER CUT" }),
      createToggletip("navball"),
      createToggletip("braking_ladder")
    ),
    el("div", { className: "btn-row" },
      seatBadge,
      el("button", { type: "button", className: "btn green", textContent: "CLAIM HELM", onClick: () => client.claimSeat("helm", true) }),
      el("button", { type: "button", className: "btn", textContent: "RELEASE", onClick: () => client.claimSeat("helm", false) })
    )
  ),
  navball,
  el("div", { style: "margin:10px 0;" }, brakingBar),
  el("div", { style: "margin:10px 0;" }, kpiGrid),
  el("div", { className: "kv-label", style: "margin-bottom:4px;", textContent: "SLEW HEADING / PITCH / ROLL (DEG)" }),
  el("div", { className: "btn-row", style: "margin-bottom:10px;" },
    hdgIn, pitIn, rolIn,
    el("button", {
      type: "button",
      className: "btn teal",
      textContent: "SLEW",
      onClick: () => client.sendAction("set_heading", { heading_deg: Number(hdgIn.value) || 0, pitch_deg: Number(pitIn.value) || 0, roll_deg: Number(rolIn.value) || 0 }),
    })
  ),
  el("div", { className: "kv-label", style: "margin-bottom:4px;", textContent: "RCS ATTITUDE & ASSIST MODES" }),
  el("div", { className: "btn-row", style: "margin-bottom:12px;" },
    el("button", { type: "button", className: "btn teal", textContent: "Face travel", onClick: () => client.sendAction("assist", { mode: "ALIGN_PROGRADE", target_id: null }) }),
    el("button", { type: "button", className: "btn amber", textContent: "Turn to brake", onClick: () => client.sendAction("assist", { mode: "FLIP_RETROGRADE", target_id: null }) }),
    hardFlipBtn,
    armFlipBtn,
    el("button", { type: "button", className: "btn teal", textContent: "Hold heading", onClick: () => client.sendAction("assist", { mode: "HOLD_ATTITUDE", target_id: null }) }),
    el("button", { type: "button", className: "btn amber", textContent: "Cancel drift", onClick: () => client.sendAction("assist", { mode: "KILL_VELOCITY", target_id: null }) }),
    el("button", { type: "button", className: "btn green", textContent: "ARM NEUTRAL", onClick: () => client.sendAction("arm", { throttle: 0.0, translation: [0, 0, 0], rate: [0, 0, 0] }) }),
    el("button", { type: "button", className: "btn danger", textContent: "Take manual control", onClick: () => client.sendAction("abort_assist", {}) })
  ),
  el("div", { style: "padding-top:10px;border-top:1px solid var(--border-muted);display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;" },
    el("div", { className: "panel-title-wrap" }, masterCut, createToggletip("master_cut")),
    el("button", {
      type: "button",
      className: "btn",
      textContent: "TOGGLE HELM WATCH-OFFICER",
      onClick: () => {
        const cur = Boolean(client.state?.watch_officers?.helm?.active);
        client.sendAction("watch_officer", { seat: "helm", enabled: !cur, doctrine: "CONSERVATIVE" });
      },
    })
  )
);

function submitPlot(execute) {
  const raw = destIn.value.trim();
  let destination = null;
  let target_id = null;
  if (raw.includes(",")) {
    const parts = raw.split(",").map((v) => Number(v.trim()));
    if (parts.length === 3 && parts.every(Number.isFinite)) destination = parts;
  } else if (raw) {
    target_id = raw;
  } else if (client.state?.beacon_id) {
    target_id = client.state.beacon_id;
  }
  helmCmd("plot_course", {
    destination,
    target_id,
    max_throttle: Number(thrSel.value) || 1.0,
    arrival_mode: modeSel.value,
    execute: Boolean(execute),
  }, execute ? "Execute Burn" : "Compute Plot");
}

const astrogationPanel = el("div", { style: "display:grid;gap:12px;" },
  el("section", { className: "panel accent-amber" },
    el("div", { className: "panel-head" },
      el("div", { className: "panel-title-wrap" },
        el("h3", { className: "panel-title amber", textContent: "ASTROGATION COURSE PLOTTER & SHARED CIC PINS" }),
        createToggletip("cic_pins")
      ),
      el("button", {
        type: "button",
        className: "btn amber",
        textContent: "PIN STOP PT",
        onClick: () => {
          const stp = client.state?.nav_guidance?.stop_point_m;
          const pos = Array.isArray(stp) && stp.length === 3 ? stp : (client.state?.position_m || [0, 0, 0]);
          helmCmd("cic_pin", { action: "add", kind: "BRAKE", position_m: pos, label: "BRAKE PT" }, "Pin Stop Pt");
        },
      })
    ),
    el("div", { className: "btn-row" }, destIn, modeSel, thrSel),
    el("div", { className: "btn-row", style: "margin-top:8px;" },
      el("button", { type: "button", className: "btn teal", textContent: "COMPUTE PLOT", onClick: () => submitPlot(false) }),
      el("button", { type: "button", className: "btn green", textContent: "EXECUTE BURN", onClick: () => submitPlot(true) }),
      el("button", { type: "button", className: "btn", textContent: "ORBIT HOLD", onClick: () => helmCmd("assist", { mode: "ORBIT_HOLD", target_id: null }, "Orbit Hold") })
    ),
    plotInfo,
    timingBox,
    el("div", { className: "kv-label", style: "margin:10px 0 4px;", textContent: "SHARED CIC TACTICAL PINS (CLICK TO LOAD DESTINATION)" }),
    pinBar
  ),
  el("section", { className: "panel accent-teal" },
    el("div", { className: "panel-head" },
      el("div", { className: "panel-title-wrap" },
        el("h3", { className: "panel-title", textContent: "BRIDGE SHUTTERS & EXTERNAL CAMERAS" }),
        createToggletip("bridge_wall")
      )
    ),
    el("div", { className: "bridge-strip" }, bridgeStatus, wallRow)
  ),
  el("section", { className: "panel" },
    el("div", { className: "panel-head" },
      el("div", { className: "panel-title-wrap" },
        el("h3", { className: "panel-title", textContent: "TERMINAL DOCKING SCOPE" }),
        createToggletip("docking_scope")
      )
    ),
    dockReadyBanner,
    dockCanvas,
    dockInfo,
    el("div", { className: "btn-row", style: "justify-content:center;margin-top:8px;" },
      el("button", { type: "button", className: "btn teal", textContent: "Align for docking", onClick: () => client.sendAction("assist", { mode: "DOCK_ALIGN", target_id: client.state?.berth_id || null }) }),
      el("button", { type: "button", className: "btn green", textContent: "[L] HARD LATCH", onClick: () => client.sendAction("dock_latch", {}) }),
      el("button", { type: "button", className: "btn amber", textContent: "[U] UNDOCK", onClick: () => client.sendAction("undock", {}) })
    )
  )
);

root.append(el("div", { className: "grid-2" }, helmPanel, astrogationPanel));

function drawDockScope(s) {
  const ctx = dockCanvas.getContext("2d");
  const w = dockCanvas.width, h = dockCanvas.height;
  const cx = w / 2, cy = h / 2;
  ctx.clearRect(0, 0, w, h);

  ctx.strokeStyle = "rgba(95, 212, 232, 0.25)";
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(cx, 12); ctx.lineTo(cx, h - 12);
  ctx.moveTo(12, cy); ctx.lineTo(w - 12, cy);
  ctx.stroke();

  const dm = s.dock_metrics || {};
  const ok = Boolean(dm.corridor_ok);
  ctx.strokeStyle = ok ? "#62f5a8" : "#ffb275";
  ctx.lineWidth = 1.6;
  ctx.strokeRect(cx - 28, cy - 28, 56, 56);
  ctx.beginPath();
  ctx.arc(cx, cy, 72, 0, Math.PI * 2);
  ctx.stroke();

  const lat = Math.max(-10, Math.min(10, Number(dm.lateral_m || 0)));
  const ang = Math.max(-45, Math.min(45, Number(dm.angle_deg || 0)));
  const px = cx + (lat / 10) * 65;
  const py = cy + (ang / 45) * 65;
  ctx.fillStyle = ok ? "#62f5a8" : "#fd826b";
  ctx.beginPath();
  ctx.arc(px, py, 5, 0, Math.PI * 2);
  ctx.fill();
  const hint = dockLatchHint(s, client.connected);
  dockReadyBanner.textContent = hint.headline;
  dockReadyBanner.className = hint.ready ? "dock-ready-banner ready" : (hint.docked ? "dock-ready-banner docked" : "dock-ready-banner");
  dockInfo.textContent = `${hint.detail} · Side ${Number(dm.lateral_m || 0).toFixed(2)} m · Nose ${Number(dm.angle_deg || 0).toFixed(1)}° · Roll ${Number(dm.roll_deg || 0).toFixed(0)}°`;
  dockInfo.style.color = hint.ready ? "var(--accent-green)" : (hint.docked ? "var(--accent-teal)" : "var(--accent-amber)");
}

function findSalvageJob(s) {
  const cons = s.contracts && typeof s.contracts === "object" ? s.contracts : {};
  const aid = s.active_contract_id || "";
  if (aid && cons[aid] && ["haul_salvage", "gravity_salvage"].includes(cons[aid].kind)) return cons[aid];
  for (const c of Object.values(cons)) {
    if (c && ["haul_salvage", "gravity_salvage"].includes(c.kind)) return c;
  }
  return null;
}

function relDistanceSpeed(posA, velA, posB, velB) {
  if (!posA || !posB) return { dist: null, speed: null };
  const dx = posB[0] - posA[0], dy = posB[1] - posA[1], dz = posB[2] - posA[2];
  const dist = Math.hypot(dx, dy, dz);
  const vx = (velB?.[0] || 0) - (velA?.[0] || 0);
  const vy = (velB?.[1] || 0) - (velA?.[1] || 0);
  const vz = (velB?.[2] || 0) - (velA?.[2] || 0);
  return { dist, speed: Math.hypot(vx, vy, vz) };
}

function renderSalvagePanel(s) {
  const job = findSalvageJob(s);
  const rcp = s.salvage_receipt && typeof s.salvage_receipt === "object" ? s.salvage_receipt : null;
  const rej = s.salvage_rejection && typeof s.salvage_rejection === "object" ? s.salvage_rejection : null;
  if (!job && !rcp && !rej) {
    salvagePanel.hidden = true;
    return;
  }
  salvagePanel.hidden = false;
  activeSalvageContractId = job?.id || "";
  activeSalvageTargetId = job?.target_id || rcp?.target_id || "";
  const destId = job?.dest_berth || rcp?.berth_id || "";
  const cargoText = job?.cargo_label || rcp?.cargo_label || contactLabel(activeSalvageTargetId);
  const customerText = job?.customer || rcp?.customer || contactLabel(destId);
  const reward = Number(job?.reward_credits ?? rcp?.reward_credits ?? 500);
  const credits = Number(s.credits || 0);
  const isActive = Boolean(job && s.active_contract_id === job.id && job.status === "ACTIVE");
  const isCompleted = Boolean((job && job.status === "COMPLETED") || (rcp && !isActive));
  const tethered = String(s.tether_state || "FREE").toUpperCase() === "ATTACHED" && (!activeSalvageTargetId || s.tether_target === activeSalvageTargetId);
  const shipPos = finiteVec3(s.position_m);
  const shipVel = finiteVec3(s.velocity_mps) || [0, 0, 0];
  const tracks = s.tracks || {};
  const podTr = activeSalvageTargetId ? tracks[activeSalvageTargetId] : null;
  const berthTr = destId ? tracks[destId] : null;
  const podPos = finiteVec3(podTr?.position_m);
  const podVel = finiteVec3(podTr?.velocity_mps) || [0, 0, 0];
  const berthPos = finiteVec3(berthTr?.position_m);
  const berthVel = finiteVec3(berthTr?.velocity_mps) || [0, 0, 0];
  const toPod = relDistanceSpeed(shipPos, shipVel, podPos, podVel);
  const podToBerth = relDistanceSpeed(podPos || shipPos, podPos ? podVel : shipVel, berthPos, berthVel);

  salvageCreditsPill.textContent = `CREDITS: ${credits} cr`;
  const custodyText = isCompleted && rcp
    ? `CUSTODY: ${contactLabel(rcp.custodian).toUpperCase()}`
    : (tethered ? `CUSTODY: ${contactLabel(s.ship_id || "SHIP").toUpperCase()} (TOW)` : "CUSTODY: ADRIFT");
  salvageCustodyPill.textContent = custodyText;
  salvageCustodyPill.className = isCompleted ? "pill ok" : (rej ? "pill danger" : (tethered ? "pill warn" : "pill muted"));

  salvageManifestEl.textContent = `CARGO: ${cargoText}  ·  RECEIVER: ${customerText} (${contactLabel(destId)})  ·  PAYOUT: ${reward} cr`;

  const stepIdx = isCompleted ? 3 : (!isActive ? 0 : (tethered ? 2 : 1));
  salvageSteps.forEach((li, idx) => {
    li.classList.toggle("done", idx < stepIdx || isCompleted);
    if (!isCompleted && idx === stepIdx) li.setAttribute("aria-current", "step");
    else li.removeAttribute("aria-current");
  });

  if (rej) {
    salvageRejectBanner.hidden = false;
    salvageRejectTitle.textContent = `HANDOVER REFUSED AT ${contactLabel(rej.berth_id).toUpperCase()} — CUSTODY REMAINS ON ${contactLabel(rej.custodian).toUpperCase()}`;
    salvageRejectDetail.textContent = `${contactLabel(rej.target_id)} is booked for ${contactLabel(rej.expected_berth)}. Keep cargo under tow and divert to ${contactLabel(rej.expected_berth)} (<= 120 m, <= 1.5 m/s).`;
  } else {
    salvageRejectBanner.hidden = true;
  }

  if (isCompleted && rcp) {
    salvageReceiptCard.hidden = false;
    salvageReceiptTitle.textContent = `CUSTODY RECEIPT ${rcp.id} · +${Number(rcp.reward_credits ?? reward)} cr CREDITED (TOTAL ${credits} cr)`;
    salvageReceiptDetail.textContent = `Cargo: ${rcp.cargo_label || contactLabel(rcp.target_id)} · Received by: ${rcp.customer || contactLabel(rcp.custodian)} at ${contactLabel(rcp.berth_id || rcp.custodian)} · Peak tow load: ${Math.round(Number(rcp.peak_load_n || 0))} N · Receipt issued once (press F9 to save checkpoint).`;
  } else {
    salvageReceiptCard.hidden = true;
  }

  const grappleReady = toPod.dist != null && toPod.dist <= 85.0 && toPod.speed <= 0.85;
  const collarReady = podToBerth.dist != null && podToBerth.dist <= 120.0 && podToBerth.speed <= 1.5;
  const tens = Number(s.tether_tension_n || 0);
  const maxN = Number(s.tether_max_n || 450);
  salvageMetricsGrid.replaceChildren(...[
    ["POD RANGE / VREL", toPod.dist != null ? `${toPod.dist.toFixed(1)} m · ${toPod.speed.toFixed(2)} m/s` : "—", grappleReady ? "green" : "teal"],
    ["GRAPPLE ENVELOPE", tethered ? `ATTACHED (${Number(s.tether_rest_m || 12).toFixed(1)} m)` : (grappleReady ? "READY — PRESS [T]" : "<= 85 m & <= 0.85 m/s"), tethered || grappleReady ? "green" : "amber"],
    ["TOW LOAD / WINCH", `${Math.round(tens)} / ${Math.round(maxN)} N · ${String(s.tether_spool || "HOLD").toUpperCase()}`, tens >= maxN * 0.75 ? "danger" : (tethered ? "amber" : "muted")],
    ["BOOKED COLLAR", podToBerth.dist != null ? `${podToBerth.dist.toFixed(0)} m · ${podToBerth.speed.toFixed(2)} m/s` : "—", collarReady ? "green" : "teal"],
  ].map(([k, v, cls]) => el("div", { className: "kv-card" },
    el("div", { className: "kv-label", textContent: k }),
    el("div", { className: `kv-val ${cls}`, textContent: v })
  )));

  acceptJobBtn.disabled = !job || isActive || isCompleted;
  acceptJobBtn.textContent = isCompleted ? "JOB COMPLETED & PAID" : (isActive ? "JOB ACTIVE" : `ACCEPT JOB (+${reward} cr)`);
  grappleBtn.textContent = tethered ? "[T] DETACH GRAPPLE" : "[T] ATTACH GRAPPLE";
  grappleBtn.className = tethered ? "btn amber" : (grappleReady ? "btn green" : "btn teal");
  winchReelBtn.disabled = !tethered;
  winchHoldBtn.disabled = !tethered;
  winchPayoutBtn.disabled = !tethered;
  deliverJobBtn.disabled = !isActive;
}

function renderState(s) {
  renderMissionCard(s);
  renderSalvagePanel(s);
  navball.updateAttitude(Number(s.heading_deg || 0), Number(s.pitch_deg || 0), Number(s.roll_deg || 0), s);
  brakingBar.updateGuidance(s.nav_guidance || {}, Number(s.range_m || 0));

  const helmOwner = s.seat_owners?.helm;
  const mine = client.holdsSeat("helm", s);
  seatBadge.textContent = !helmOwner ? "HELM: OPEN" : (mine ? (s.armed ? "HELM: YOURS · ARMED" : "HELM: YOURS · CUT") : (s.armed ? "HELM: HELD · ARMED" : "HELM: HELD · CUT"));
  seatBadge.className = !helmOwner ? "pill muted" : (s.armed ? "pill ok" : "pill warn");

  const isHardBrace = String(s.assist_mode || "").toUpperCase() === "HARD_FLIP_BURN" && String(s.assist_phase || "").toUpperCase() === "BRACE";
  hardFlipBtn.textContent = isHardBrace ? "Execute Mark!" : "Hard flip & burn";
  hardFlipBtn.className = isHardBrace ? "btn green" : "btn danger";

  kpiGrid.replaceChildren(...[
    ["RANGE [ACTUAL]", `${Number(s.range_m || 0).toFixed(1)} m`, "teal"],
    ["REL SPEED [ACTUAL]", `${Number(s.speed_mps || 0).toFixed(2)} m/s`, "teal"],
    ["CLOSING [ACTUAL]", `${Number(s.closing_mps || 0) >= 0 ? "+" : ""}${Number(s.closing_mps || 0).toFixed(2)} m/s`, "amber"],
    ["ASSIST", assistReadoutText(s), s.assist_mode && s.assist_mode !== "MANUAL" ? (isHardBrace ? "amber" : "green") : "muted"],
  ].map(([k, v, cls]) => el("div", { className: "kv-card" },
    el("div", { className: "kv-label", textContent: k }),
    el("div", { className: `kv-val ${cls}`, textContent: v })
  )));

  const pc = s.plotted_course;
  if (pc && pc.feasible) {
    const destName = pc.target_id ? contactLabel(pc.target_id) : "COORD";
    plotInfo.textContent = `STAGED PLOT -> ${destName} · dV ${Math.round(pc.est_dv_mps || pc.dv_mps || 0)} m/s [EST.] · FUEL ${Number(pc.est_fuel_kg || pc.fuel_kg || 0).toFixed(1)} kg [EST.]`;
  } else {
    plotInfo.textContent = `REMAINING dV [EST.]: ${Math.round(s.remaining_dv_mps || 0)} m/s · DRIVE CAP [ACTUAL]: ${Math.round(Number(s.available ?? 1) * 100)}%`;
  }
  const timing = arrivalTimingReadings(s, client.connected);
  timingCoastEl.textContent = timing.coast;
  timingPlanEl.textContent = timing.plan;
  timingFlipEl.textContent = timing.flip;

  // Three-Class Bridge / Shutter / Cam Wall status
  const bcls = String(s.bridge_class || "MEDIUM_DECK").toUpperCase();
  const shut = Boolean(s.bridge_shutter_closed);
  const opt = String(s.optics_status || "NOMINAL").toUpperCase();
  const wmode = String(s.cam_wall_mode || "FWD_OPTICAL").toUpperCase();
  const shutterState = bcls === "LARGE_CIC" ? "Windowless CIC" : (bcls === "SMALL_CANOPY" ? "No shutters" : (shut ? "Closed (Cam Wall)" : "Open"));
  bridgeStatus.textContent = `${bridgeClassLabel(bcls)} · Shutters: ${shutterState} · Optics: ${opt} · Feed: ${camWallLabel(wmode)}`;
  shutterBtn.disabled = bcls !== "MEDIUM_DECK";
  shutterBtn.textContent = shut ? "OPEN SHUTTERS" : "CLOSE SHUTTERS";
  for (const [mode, btn] of Object.entries(wallBtns)) {
    btn.disabled = bcls === "SMALL_CANOPY";
    btn.classList.toggle("active", mode === wmode);
  }

  // Shared Multi-Crew CIC Pins (diffed cleanly)
  const pins = Array.isArray(s.cic_pins) ? s.cic_pins : [];
  const pinSig = JSON.stringify(pins);
  if (pinSig !== lastHelmPinSig) {
    lastHelmPinSig = pinSig;
    pinBar.replaceChildren(...(pins.length ? pins.map((p) => {
      const kindCls = String(p.kind || "WAYPOINT").toLowerCase();
      return el("span", { className: `pin-chip ${kindCls}` },
        el("button", {
          type: "button",
          className: "pin-chip-btn",
          textContent: `${String(p.label || p.id).slice(0, 24).toUpperCase()} [${String(p.seat || "CIC").toUpperCase()}]`,
          onClick: () => {
            destIn.value = p.target_id ? p.target_id : (Array.isArray(p.position_m) ? p.position_m.map((n) => Math.round(n)).join(",") : "");
          },
        }),
        el("button", {
          type: "button",
          className: "pin-chip-del",
          "aria-label": `Remove pin ${p.id}`,
          textContent: "×",
          onClick: () => helmCmd("cic_pin", { action: "remove", pin_id: p.id }, "Remove Pin"),
        })
      );
    }) : [el("span", { className: "term-line muted", textContent: "NO ACTIVE CIC PINS — DROP FROM OPS, COMMAND, HELM OR 3D HOLOTABLE" })]));
  }

  drawDockScope(s);
}

client.addEventListener("state", (ev) => renderState(ev.detail || {}));
window.addEventListener("keydown", (ev) => {
  if (ev.altKey || ev.ctrlKey || ev.metaKey) return;
  if (document.querySelector("dialog[open]")) return;
  const tag = String(document.activeElement?.tagName || "").toUpperCase();
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
  if (ev.key === "l" || ev.key === "L") {
    helmCmd("dock_latch", {}, "Dock Latch");
  } else if (ev.key === "u" || ev.key === "U") {
    helmCmd("undock", {}, "Undock");
  } else if ((ev.key === "t" || ev.key === "T") && !salvagePanel.hidden) {
    grappleBtn.click();
  } else if (ev.key === "F9") {
    ev.preventDefault();
    saveJobBtn.click();
  }
});
client.init();
