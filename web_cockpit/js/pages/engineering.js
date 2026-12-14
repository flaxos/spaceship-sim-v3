// /engineering — Engineering CIC, Interactive 6-Deck Cutaway, Sparklines, Bus Splits, Optics Breakers & Services
import "../components.js";
import { ShipClient, el } from "../ship_client.js";
import { camWallLabel, subsystemLabel } from "../labels.js";
import { mountShell } from "../shell.js";
import { createTacticalWatch } from "../tactical_watch.js";
import { createToggletip } from "../tooltips.js";

const client = new ShipClient(["summary", "power", "thermal", "compartments", "subsystems", "propulsion", "tactical"]);
const shell = mountShell(client, "engineering");
const root = document.getElementById("workspace");
root.append(createTacticalWatch(client, "engineering", shell));

const claimBtn = el("button", { type: "button", className: "btn green", textContent: "CLAIM ENG", onClick: () => client.claimSeat("engineering", true) });
const releaseBtn = el("button", { type: "button", className: "btn", textContent: "RELEASE", onClick: () => client.claimSeat("engineering", false) });
const seatBadge = el("span", { className: "pill muted", textContent: "SEAT: OPEN" });
const atmoBadge = el("span", { className: "pill ok", textContent: "PRESSURIZED" });

const cutaway = document.createElement("expanse-deck-cutaway");
cutaway.addEventListener("deck-select", (ev) => {
  const did = ev.detail.deckId;
  const hasDc = Boolean(ev.detail.state?.dc_team);
  client.sendAction("engineering", { action: "dc_send", params: { target: hasDc ? "none" : did } });
});

const sparkline = document.createElement("expanse-sparkline");
const kpiGrid = el("div", { className: "kv-grid" });
const deckCards = el("div", { className: "deck-grid" });
const subsysGrid = el("div", { className: "btn-row" });

const radRetractGuard = document.createElement("expanse-guarded-switch");
radRetractGuard.setAttribute("label", "RETRACT RAD");
radRetractGuard.setAttribute("variant", "danger");
radRetractGuard.addEventListener("trigger", () => {
  client.sendAction("engineering", { action: "radiator_deploy", params: { deployed: false } });
});

const ventAllGuard = document.createElement("expanse-guarded-switch");
ventAllGuard.setAttribute("label", "VENT ALL DECKS");
ventAllGuard.setAttribute("variant", "danger");
ventAllGuard.addEventListener("trigger", () => {
  client.sendAction("engineering", { action: "vent_comp", params: { target: "all", vent: true } });
});

let curReactorCap = 1.0;
let curOverdrive = false;
const overBtn = el("button", {
  type: "button",
  className: "btn amber",
  textContent: "OVERDRIVE: OFF",
  onClick: () => client.sendAction("engineering", { action: "overdrive", params: { enabled: !curOverdrive } }),
});

const engAction = (action, params = {}) => client.sendAction("engineering", { action, params });

const winchStatusEl = el("div", {
  className: "term-line muted",
  role: "status",
  "aria-live": "polite",
  style: "margin-bottom:6px;",
  textContent: "WINCH DRUM: FREE",
});
let lastWinchStatus = "";
const winchBtns = {};
const winchRow = el("div", { className: "btn-row", style: "margin-bottom:10px;" },
  ...[["REEL IN", "reel"], ["HOLD DRUM", "hold"], ["PAYOUT", "payout"]].map(([lbl, mode]) => {
    const b = el("button", {
      type: "button",
      className: "btn teal",
      "aria-pressed": "false",
      textContent: lbl,
      onClick: () => engAction("winch_spool", { mode }),
    });
    winchBtns[mode.toUpperCase()] = b;
    return b;
  })
);

const topDeckPanel = el("section", { className: "panel accent-teal" },
  el("div", { className: "panel-head" },
    el("div", { className: "panel-title-wrap" },
      el("h2", { className: "panel-title", textContent: "6-DECK CROSS-SECTION CUTAWAY & DAMAGE CONTROL (CLICK DECK TO DISPATCH DC)" }),
      createToggletip("deck_cutaway")
    ),
    el("div", { className: "btn-row" }, atmoBadge, seatBadge, claimBtn, releaseBtn)
  ),
  cutaway,
  el("div", { className: "btn-row", style: "margin:10px 0;" },
    ventAllGuard,
    el("button", { type: "button", className: "btn green", textContent: "PRESSURIZE ALL", onClick: () => engAction("vent_comp", { target: "all", vent: false }) }),
    el("button", { type: "button", className: "btn amber", textContent: "INJECT G-JUICE", onClick: () => engAction("inject_juice", {}) })
  ),
  deckCards
);

const powerPanel = el("section", { className: "panel accent-amber" },
  el("div", { className: "panel-head" },
    el("div", { className: "panel-title-wrap" },
      el("h3", { className: "panel-title amber", textContent: "REACTOR, THERMAL & BUS ALLOCATION" }),
      createToggletip("sparklines")
    )
  ),
  kpiGrid,
  el("div", { style: "margin:10px 0;" }, sparkline),
  el("div", { className: "kv-label", style: "margin-bottom:4px;", textContent: "REACTOR CAP & OVERDRIVE" }),
  el("div", { className: "btn-row", style: "margin-bottom:10px;" },
    el("button", { type: "button", className: "btn teal", textContent: "-10%", onClick: () => engAction("reactor_cap", { fraction: Math.max(0, Math.round((curReactorCap - 0.1) * 20) / 20) }) }),
    el("button", { type: "button", className: "btn teal", textContent: "+10%", onClick: () => engAction("reactor_cap", { fraction: Math.min(1, Math.round((curReactorCap + 0.1) * 20) / 20) }) }),
    el("button", { type: "button", className: "btn green", textContent: "100%", onClick: () => engAction("reactor_cap", { fraction: 1.0 }) }),
    overBtn
  ),
  el("div", { className: "kv-label", style: "margin-bottom:4px;", textContent: "RADIATORS & COOLANT LOOP" }),
  el("div", { className: "btn-row", style: "margin-bottom:10px;" },
    el("button", { type: "button", className: "btn teal", textContent: "BALANCED", onClick: () => engAction("radiator_mode", { mode: "BALANCED" }) }),
    el("button", { type: "button", className: "btn teal", textContent: "DRIVE PRIORITY", onClick: () => engAction("radiator_mode", { mode: "DRIVE_PRIORITY" }) }),
    el("button", { type: "button", className: "btn teal", textContent: "COOL PURGE", onClick: () => engAction("radiator_mode", { mode: "COOL_PURGE" }) }),
    el("button", { type: "button", className: "btn green", textContent: "DEPLOY RAD", onClick: () => engAction("radiator_deploy", { deployed: true }) }),
    radRetractGuard
  ),
  el("div", { className: "kv-label", style: "margin-bottom:4px;", textContent: "POWER BUS PRESETS, BANKS A/B & CIRCUIT BREAKERS" }),
  el("div", { className: "btn-row" },
    el("button", { type: "button", className: "btn teal", textContent: "DRIVE+", onClick: () => engAction("bus_split", { drive: 0.72, rcs: 0.12, coolant: 0.12, sensors: 0.04, pd: 0.0 }) }),
    el("button", { type: "button", className: "btn teal", textContent: "COOL+", onClick: () => engAction("bus_split", { drive: 0.50, rcs: 0.12, coolant: 0.34, sensors: 0.04, pd: 0.0 }) }),
    el("button", { type: "button", className: "btn teal", textContent: "COMBAT", onClick: () => engAction("bus_split", { drive: 0.50, rcs: 0.14, coolant: 0.14, sensors: 0.10, pd: 0.12 }) }),
    el("button", { type: "button", className: "btn amber", textContent: "ISO A", onClick: () => engAction("bank_state", { bank: "a", state: "isolate" }) }),
    el("button", { type: "button", className: "btn green", textContent: "RST A", onClick: () => engAction("bank_state", { bank: "a", state: "restore" }) }),
    el("button", { type: "button", className: "btn amber", textContent: "ISO B", onClick: () => engAction("bank_state", { bank: "b", state: "isolate" }) }),
    el("button", { type: "button", className: "btn green", textContent: "RST B", onClick: () => engAction("bank_state", { bank: "b", state: "restore" }) }),
    el("button", { type: "button", className: "btn danger", textContent: "OPTICS TRIP", onClick: () => engAction("breaker", { target: "optics", state: "trip" }) }),
    el("button", { type: "button", className: "btn green", textContent: "OPTICS RST", onClick: () => engAction("breaker", { target: "optics", state: "reset" }) }),
    el("button", { type: "button", className: "btn green", textContent: "HUD RST", onClick: () => engAction("breaker", { target: "hud", state: "reset" }) }),
    el("button", { type: "button", className: "btn green", textContent: "SEN RST", onClick: () => engAction("breaker", { target: "sensors", state: "reset" }) })
  )
);

const servicePanel = el("section", { className: "panel" },
  el("div", { className: "panel-head" },
    el("div", { className: "panel-title-wrap" },
      el("h3", { className: "panel-title", textContent: "FIELD PATCH, STANDBY POLICIES & BERTH SERVICES" }),
      createToggletip("subsystems"),
      createToggletip("optics_cam")
    )
  ),
  el("div", { className: "kv-label", style: "margin-bottom:4px;", textContent: "SUBSYSTEM HEALTH (CLICK NODE FOR UNDERWAY FIELD PATCH · 75% CAP)" }),
  subsysGrid,
  el("div", { className: "kv-label", style: "margin:12px 0 4px;", textContent: "INDUSTRIAL TOW WINCH DRUM (REEL / HOLD / PAYOUT)" }),
  winchStatusEl,
  winchRow,
  el("div", { className: "kv-label", style: "margin:12px 0 4px;", textContent: "ENGINEERING STANDBY AUTOMATION" }),
  el("div", { className: "btn-row", style: "margin-bottom:10px;" },
    ...[["MANUAL", "MANUAL"], ["THERM SAFE", "THERMAL_SAFE"], ["COMBAT PWR", "COMBAT_POWER"], ["SILENT SOAK", "SILENT_SOAK"], ["SAFE LIMP", "SAFE_LIMP"]].map(([lbl, pol]) =>
      el("button", { type: "button", className: "btn", textContent: lbl, onClick: () => client.sendAction("eng_policy", { policy: pol }) })
    )
  ),
  el("div", { className: "kv-label", style: "margin-bottom:4px;", textContent: "BERTH DOCK SERVICES (HARD LATCH REQUIRED)" }),
  el("div", { className: "btn-row" },
    ...[["REFUEL", "refuel"], ["COOLANT", "coolant"], ["REPAIR", "repair"], ["REARM", "rearm"]].map(([lbl, act]) =>
      el("button", { type: "button", className: "btn green", textContent: lbl, onClick: () => client.sendAction("service", { action: act, params: {} }) })
    )
  )
);

root.append(topDeckPanel, el("div", { className: "grid-2" }, powerPanel, servicePanel));

function renderState(s) {
  curReactorCap = Number(s.reactor_cap ?? 1.0);
  curOverdrive = Boolean(s.overdrive);
  overBtn.textContent = curOverdrive ? "OVERDRIVE: ON" : "OVERDRIVE: OFF";
  overBtn.className = curOverdrive ? "btn danger" : "btn amber";

  const engOwner = s.seat_owners?.engineering;
  seatBadge.textContent = engOwner ? "ENG: OCCUPIED" : "ENG: OPEN";
  seatBadge.className = engOwner ? "pill ok" : "pill muted";

  const comp = s.compartments || {};
  atmoBadge.textContent = `${comp.atmo_status || "PRESSURIZED"} · ${Math.round(comp.mean_pressure_kpa ?? 101)} kPa`;
  atmoBadge.className = (comp.breach_count || comp.fire_count) ? "pill danger" : (comp.vacuum_count ? "pill warn" : "pill ok");
  cutaway.updateCompartments(comp);
  sparkline.pushSnapshot(s);

  const optSt = String(s.optics_status || "NOMINAL").toUpperCase();
  const optCls = optSt === "NOMINAL" ? "green" : (optSt === "DEGRADED" ? "amber" : "danger");

  kpiGrid.replaceChildren(
    ...[
      ["REACTOR", `${Math.round(curReactorCap * 100)}% (${Number(s.reactor_mw || 0).toFixed(1)} MW)`, "teal"],
      ["DRIVE TEMP", `${Math.round(s.drive_temp_k || 300)} K`, (s.drive_temp_k || 300) > (s.t_warn_k || 650) ? "danger" : "amber"],
      ["RADIATORS", s.radiator_deployed === false ? `RET (${Math.round(s.heatsink_temp_k || 295)}K)` : `EXT · ${s.radiator_mode || "BAL"}`, "teal"],
      ["OPTICS / FEED", `${optSt} · ${camWallLabel(s.cam_wall_mode || "FWD_OPTICAL")}`, optCls],
    ].map(([k, v, cls]) => el("div", { className: "kv-card" },
      el("div", { className: "kv-label", textContent: k }),
      el("div", { className: `kv-val ${cls}`, style: "font-size:13px;", textContent: v })
    ))
  );

  // Per-deck controls
  const decks = Array.isArray(comp.decks) ? comp.decks : [];
  deckCards.replaceChildren(...decks.map((d) => {
    const fire = Number(d.fire_level || 0) > 0.02;
    const breach = Number(d.breach_rate || 0) > 0.02;
    const vac = Boolean(d.vacuum) || Number(d.pressure_kpa ?? 101) < 5;
    const cls = breach ? "breach" : fire ? "fire" : vac ? "vac" : "";
    return el("div", { className: `deck-card ${cls}` },
      el("div", { className: "mono", style: "font-size:11px;font-weight:700;color:var(--accent-teal);", textContent: `${String(d.label || d.id).toUpperCase()} · ${d.state || "NOMINAL"}${d.dc_team ? " [DC]" : ""}` }),
      el("div", { className: "mono", style: "font-size:11px;color:var(--ink);", textContent: `${Math.round(d.pressure_kpa ?? 101)} kPa · ${Math.round(d.o2_pct ?? 21)}% O2 · ${Math.round(d.temp_k ?? 295)} K` }),
      el("div", { className: "btn-row" },
        el("button", { type: "button", className: "btn teal", textContent: vac ? "PRESS" : "VENT", onClick: () => engAction("vent_comp", { target: d.id, vent: !vac }) }),
        el("button", { type: "button", className: "btn", textContent: d.hatch_sealed ? "OPEN" : "SEAL", onClick: () => engAction("hatch_seal", { target: d.id, sealed: !d.hatch_sealed }) }),
        el("button", { type: "button", className: "btn green", textContent: d.dc_team ? "RECALL" : "DC", onClick: () => engAction("dc_send", { target: d.dc_team ? "none" : d.id }) })
      )
    );
  }));

  // Subsystems click-to-patch
  const subs = s.subsystems || {};
  subsysGrid.replaceChildren(...Object.entries(subs).map(([sid, st]) => {
    const hp = Math.round(Number(st.health ?? 1) * 100);
    const cls = hp >= 85 ? "btn green" : hp >= 35 ? "btn amber" : "btn danger";
    return el("button", {
      type: "button",
      className: cls,
      textContent: `${subsystemLabel(sid)} ${hp}%`,
      onClick: () => engAction("field_patch", { target: sid }),
    });
  }));

  const tState = String(s.tether_state || "FREE").toUpperCase();
  const tSpool = String(s.tether_spool || "HOLD").toUpperCase();
  const tRest = Number(s.tether_rest_m ?? 12).toFixed(1);
  const tTen = Math.round(Number(s.tether_tension_n ?? 0));
  const tPeak = Math.round(Number(s.tether_peak_n ?? 0));
  const nextWinchText = tState === "ATTACHED"
    ? `WINCH ATTACHED -> ${String(s.tether_target || "CARGO").toUpperCase()} · ${tRest} m · ${tSpool} · ${tTen} N (PEAK ${tPeak} N)`
    : `WINCH ${tState} · REST ${tRest} m · LIMIT ${Math.round(Number(s.tether_max_n ?? 450))} N`;
  if (nextWinchText !== lastWinchStatus) {
    lastWinchStatus = nextWinchText;
    winchStatusEl.textContent = nextWinchText;
  }
  for (const [mKey, btn] of Object.entries(winchBtns)) {
    const active = tState === "ATTACHED" && mKey === tSpool;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-pressed", String(active));
  }
}

client.addEventListener("state", (ev) => renderState(ev.detail || {}));
client.init();
