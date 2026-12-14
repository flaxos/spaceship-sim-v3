// /helm — Auxiliary Helm Astrogation, Navball, Braking Ladder, Bridge/Wall, Course Plotter, CIC Pins & Guarded MASTER CUT
import "../components.js";
import { ShipClient, el } from "../ship_client.js";
import { bridgeClassLabel, camWallLabel, contactLabel } from "../labels.js";
import { mountShell } from "../shell.js";
import { createTacticalWatch } from "../tactical_watch.js";
import { createToggletip } from "../tooltips.js";

const assistNames = {
  MANUAL: "Manual flight", ALIGN_PROGRADE: "Facing travel", FLIP_RETROGRADE: "Turning to brake",
  HOLD_ATTITUDE: "Holding heading", KILL_VELOCITY: "Cancelling drift",
  GOTO_TARGET: "Approaching destination", DOCK_ALIGN: "Aligning for docking", PLOT_COURSE: "Following course",
};
const assistLabel = (mode) => assistNames[mode || "MANUAL"] ?? String(mode).toLowerCase().replaceAll("_", " ");

const client = new ShipClient(["summary", "navigation", "propulsion", "command", "tactical"]);
const shell = mountShell(client, "helm");
const root = document.getElementById("workspace");
root.append(createTacticalWatch(client, "helm", shell));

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
const plotInfo = el("div", { className: "mono", style: "font-size:11px;color:var(--accent-teal);margin-top:8px;" }, "NO COURSE PLOTTED");

const dockCanvas = el("canvas", { className: "hud-canvas", width: "260", height: "210", style: "max-inline-size:260px;margin-inline:auto;" });
const dockInfo = el("div", { className: "mono", style: "font-size:11px;color:var(--muted);text-align:center;margin-top:6px;" }, "Docking readings pending");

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
  client.sendAction("plot_course", {
    destination,
    target_id,
    max_throttle: Number(thrSel.value) || 1.0,
    arrival_mode: modeSel.value,
    execute: Boolean(execute),
  });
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
          client.sendAction("cic_pin", { action: "add", kind: "BRAKE", position_m: pos, label: "BRAKE PT" });
        },
      })
    ),
    el("div", { className: "btn-row" }, destIn, modeSel, thrSel),
    el("div", { className: "btn-row", style: "margin-top:8px;" },
      el("button", { type: "button", className: "btn teal", textContent: "COMPUTE PLOT", onClick: () => submitPlot(false) }),
      el("button", { type: "button", className: "btn green", textContent: "EXECUTE BURN", onClick: () => submitPlot(true) }),
      el("button", { type: "button", className: "btn", textContent: "ORBIT HOLD", onClick: () => client.sendAction("assist", { mode: "ORBIT_HOLD", target_id: null }) })
    ),
    plotInfo,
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
    dockCanvas,
    dockInfo,
    el("div", { className: "btn-row", style: "justify-content:center;margin-top:8px;" },
      el("button", { type: "button", className: "btn teal", textContent: "Align for docking", onClick: () => client.sendAction("assist", { mode: "DOCK_ALIGN", target_id: client.state?.berth_id || null }) }),
      el("button", { type: "button", className: "btn green", textContent: "HARD LATCH", onClick: () => client.sendAction("dock_latch", {}) }),
      el("button", { type: "button", className: "btn amber", textContent: "UNDOCK", onClick: () => client.sendAction("undock", {}) })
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
  const docking = s.dock_state === "HARD_LATCH" ? "Docked" : ok ? "Ready to latch" : "Waiting for alignment and speed";
  dockInfo.textContent = `${docking} · Side offset ${Number(dm.lateral_m || 0).toFixed(2)} m · Nose angle ${Number(dm.angle_deg || 0).toFixed(1)}°`;
}

function renderState(s) {
  navball.updateAttitude(Number(s.heading_deg || 0), Number(s.pitch_deg || 0), Number(s.roll_deg || 0), s);
  brakingBar.updateGuidance(s.nav_guidance || {}, Number(s.range_m || 0));

  const helmOwner = s.seat_owners?.helm;
  seatBadge.textContent = helmOwner ? (s.armed ? "HELM: ARMED" : "HELM: CUT") : "HELM: OPEN";
  seatBadge.className = helmOwner ? (s.armed ? "pill ok" : "pill warn") : "pill muted";

  kpiGrid.replaceChildren(...[
    ["RANGE", `${Number(s.range_m || 0).toFixed(1)} m`, "teal"],
    ["REL SPEED", `${Number(s.speed_mps || 0).toFixed(2)} m/s`, "teal"],
    ["CLOSING", `${Number(s.closing_mps || 0) >= 0 ? "+" : ""}${Number(s.closing_mps || 0).toFixed(2)} m/s`, "amber"],
    ["ASSIST", `${assistLabel(s.assist_mode)}`, s.assist_mode && s.assist_mode !== "MANUAL" ? "green" : "muted"],
  ].map(([k, v, cls]) => el("div", { className: "kv-card" },
    el("div", { className: "kv-label", textContent: k }),
    el("div", { className: `kv-val ${cls}`, style: "font-size:14px;", textContent: v })
  )));

  const pc = s.plotted_course;
  if (pc && pc.valid) {
    plotInfo.textContent = `PLOT READY -> ${pc.target_id ? contactLabel(pc.target_id) : "COORD"} · dV ${Math.round(pc.est_dv_mps || 0)} m/s · ETA ${Math.round(pc.est_time_s || 0)}s · FUEL ${Number(pc.est_fuel_kg || 0).toFixed(1)} kg`;
  } else {
    plotInfo.textContent = `REMAINING dV: ${Math.round(s.remaining_dv_mps || 0)} m/s · ETA: ${s.eta_s != null ? `${Math.round(s.eta_s)}s` : "—"}`;
  }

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

  // Shared Multi-Crew CIC Pins
  const pins = Array.isArray(s.cic_pins) ? s.cic_pins : [];
  pinBar.replaceChildren(...(pins.length ? pins.map((p) => {
    const kindCls = String(p.kind || "WAYPOINT").toLowerCase();
    return el("span", { className: `pin-chip ${kindCls}` },
      el("button", {
        type: "button",
        className: "pin-chip-btn",
        textContent: `${String(p.label || p.id).toUpperCase()} [${String(p.seat || "CIC").toUpperCase()}]`,
        onClick: () => {
          destIn.value = p.target_id ? p.target_id : (Array.isArray(p.position_m) ? p.position_m.map((n) => Math.round(n)).join(",") : "");
        },
      }),
      el("button", {
        type: "button",
        className: "pin-chip-del",
        "aria-label": `Remove pin ${p.id}`,
        textContent: "×",
        onClick: () => client.sendAction("cic_pin", { action: "remove", pin_id: p.id }),
      })
    );
  }) : [el("span", { className: "term-line muted", textContent: "NO ACTIVE CIC PINS — DROP FROM OPS, COMMAND, HELM OR 3D HOLOTABLE" })]));

  drawDockScope(s);
}

client.addEventListener("state", (ev) => renderState(ev.detail || {}));
client.init();
