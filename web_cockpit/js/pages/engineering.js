// /engineering — Engineering CIC: Incident & Tradeoff Guidance, Reactor/Thermal/Bus Controls, 6-Deck Cutaway & Services
import "../components.js";
import { ShipClient, el } from "../ship_client.js";
import { camWallLabel, reasonLabel, subsystemLabel } from "../labels.js";
import { mountShell } from "../shell.js";
import { createTacticalWatch } from "../tactical_watch.js";
import { createToggletip } from "../tooltips.js";

const client = new ShipClient(["summary", "power", "thermal", "compartments", "subsystems", "propulsion", "alerts", "tactical"]);
const shell = mountShell(client, "engineering");
const root = document.getElementById("workspace");
root.append(createTacticalWatch(client, "engineering", shell));

const claimBtn = el("button", { type: "button", className: "btn green", textContent: "CLAIM ENG", onClick: () => client.claimSeat("engineering", true) });
const releaseBtn = el("button", { type: "button", className: "btn", textContent: "RELEASE", onClick: () => client.claimSeat("engineering", false) });
const seatBadge = el("span", { className: "pill muted", textContent: "ENG: OPEN" });
const atmoBadge = el("span", { className: "pill ok", textContent: "PRESSURIZED" });

const incidentTitleEl = el("div", { className: "status-banner-title", textContent: "ENGINEERING WATCH READY" });
const incidentDetailEl = el("div", { className: "status-banner-detail", textContent: "Claim Engineering to manage drive heat, power buses, drive banks, and damage control." });
const incidentBanner = el("div", { className: "status-banner", role: "status", "aria-live": "polite" }, incidentTitleEl, incidentDetailEl);

const feedbackEl = el("div", {
  className: "term-line sys",
  role: "status",
  "aria-live": "polite",
  style: "margin-bottom:8px;min-block-size:18px;",
  textContent: "Order status: standing by.",
});

async function runEng(label, action, params = {}) {
  const res = await client.sendAction("engineering", { action, params });
  if (res?.ok && res.ack?.status === "accepted") {
    feedbackEl.className = "term-line ok";
    feedbackEl.textContent = `Confirmed: ${label}`;
  } else {
    const why = reasonLabel(res?.ack?.reason || res?.error || "denied");
    feedbackEl.className = "term-line err";
    feedbackEl.textContent = `Rejected (${label}): ${why}`;
    shell.showToast(`${label}: ${why}`, "err");
  }
  return res;
}

const cutaway = document.createElement("expanse-deck-cutaway");
cutaway.addEventListener("deck-select", (ev) => {
  const did = ev.detail.deckId;
  const hasDc = Boolean(ev.detail.state?.dc_team);
  runEng(hasDc ? "Recall DC team" : `Dispatch DC to ${did}`, "dc_send", { target: hasDc ? "none" : did });
});

const sparkline = document.createElement("expanse-sparkline");
const kpiGrid = el("div", { className: "kv-grid" });
const deckCards = el("div", { className: "deck-grid" });
const subsysGrid = el("div", { className: "btn-row" });

const radRetractGuard = document.createElement("expanse-guarded-switch");
radRetractGuard.setAttribute("label", "RETRACT RAD");
radRetractGuard.setAttribute("variant", "danger");
radRetractGuard.addEventListener("trigger", () => {
  runEng("Retract radiators (stealth soak)", "radiator_deploy", { deployed: false });
});

const ventAllGuard = document.createElement("expanse-guarded-switch");
ventAllGuard.setAttribute("label", "VENT ALL DECKS");
ventAllGuard.setAttribute("variant", "danger");
ventAllGuard.addEventListener("trigger", () => {
  runEng("Vent all decks", "vent_comp", { target: "all", vent: true });
});

let curReactorCap = 1.0;
let curOverdrive = false;
const overBtn = el("button", {
  type: "button",
  className: "btn amber",
  textContent: "OVERDRIVE: OFF",
  onClick: () => runEng(curOverdrive ? "Disable overdrive" : "Enable overdrive", "overdrive", { enabled: !curOverdrive }),
});

const radModeBtns = {};
const radRow = el("div", { className: "btn-row", style: "margin-bottom:10px;" },
  ...[["BALANCED", "BALANCED"], ["DRIVE PRIORITY", "DRIVE_PRIORITY"], ["COOL PURGE", "COOL_PURGE"]].map(([lbl, mode]) => {
    const b = el("button", {
      type: "button",
      className: "btn teal",
      "aria-pressed": "false",
      textContent: lbl,
      onClick: () => runEng(`Coolant mode: ${lbl}`, "radiator_mode", { mode }),
    });
    radModeBtns[mode] = b;
    return b;
  }),
  el("button", { type: "button", className: "btn green", textContent: "DEPLOY RAD", onClick: () => runEng("Deploy radiators", "radiator_deploy", { deployed: true }) }),
  radRetractGuard
);

const BUS_PRESETS = [
  ["PUSH DRIVE (98% THR / LOW COOL)", "push", { drive: 0.62, rcs: 0.12, coolant: 0.10, sensors: 0.06, pd: 0.10 }],
  ["COOL + PD (57% THR / FAST COOL)", "cool", { drive: 0.36, rcs: 0.12, coolant: 0.30, sensors: 0.08, pd: 0.14 }],
  ["COMBAT BAL (79% THR / STEADY)", "combat", { drive: 0.50, rcs: 0.14, coolant: 0.16, sensors: 0.08, pd: 0.12 }],
];
const busBtns = {};
const busRow = el("div", { className: "btn-row", style: "margin-bottom:10px;" },
  ...BUS_PRESETS.map(([lbl, key, split]) => {
    const b = el("button", {
      type: "button",
      className: "btn teal",
      "aria-pressed": "false",
      textContent: lbl,
      onClick: () => runEng(`Bus split: ${lbl}`, "bus_split", split),
    });
    busBtns[key] = b;
    return b;
  })
);

const winchStatusEl = el("div", {
  className: "term-line muted",
  role: "status",
  "aria-live": "polite",
  style: "margin-bottom:6px;",
  textContent: "WINCH DRUM: FREE",
});
let lastWinchStatus = "";
let lastDeckSig = "";
let lastSubsysSig = "";
const winchBtns = {};
const winchRow = el("div", { className: "btn-row", style: "margin-bottom:10px;" },
  ...[["REEL IN", "reel"], ["HOLD DRUM", "hold"], ["PAYOUT", "payout"]].map(([lbl, mode]) => {
    const b = el("button", {
      type: "button",
      className: "btn teal",
      "aria-pressed": "false",
      textContent: lbl,
      onClick: () => runEng(`Winch ${lbl}`, "winch_spool", { mode }),
    });
    winchBtns[mode.toUpperCase()] = b;
    return b;
  })
);

const powerPanel = el("section", { className: "panel accent-amber" },
  el("div", { className: "panel-head" },
    el("div", { className: "panel-title-wrap" },
      el("h2", { className: "panel-title amber", textContent: "ENGINEERING · REACTOR, THERMAL & CREW POWER" }),
      createToggletip("sparklines")
    ),
    el("div", { className: "btn-row" }, atmoBadge, seatBadge, claimBtn, releaseBtn)
  ),
  incidentBanner,
  feedbackEl,
  kpiGrid,
  el("div", { className: "kv-label", style: "margin-top:8px;margin-bottom:4px;", textContent: "POWER BUS TRADEOFFS (HELM THRUST VS COOLING & CIC PD)" }),
  busRow,
  el("div", { className: "kv-label", style: "margin-bottom:4px;", textContent: "DRIVE BANKS A/B & CIRCUIT BREAKERS (ISOLATE HOT BANK OR RESET <550 K)" }),
  el("div", { className: "btn-row", style: "margin-bottom:8px;" },
    el("button", { type: "button", className: "btn amber", textContent: "ISO BANK A", onClick: () => runEng("Isolate Bank A", "bank_state", { bank: "a", state: "isolate" }) }),
    el("button", { type: "button", className: "btn green", textContent: "RST BANK A", onClick: () => runEng("Restore Bank A", "bank_state", { bank: "a", state: "restore" }) }),
    el("button", { type: "button", className: "btn amber", textContent: "ISO BANK B", onClick: () => runEng("Isolate Bank B (50% cap, fast cool)", "bank_state", { bank: "b", state: "isolate" }) }),
    el("button", { type: "button", className: "btn green", textContent: "RST BANK B", onClick: () => runEng("Restore Bank B", "bank_state", { bank: "b", state: "restore" }) }),
    el("button", { type: "button", className: "btn green", textContent: "RST DRIVE", onClick: () => runEng("Reset Drive Thermal Breaker", "breaker", { target: "drive", state: "reset" }) }),
    el("button", { type: "button", className: "btn green", textContent: "HUD RST", onClick: () => runEng("Reset HUD Breaker", "breaker", { target: "hud", state: "reset" }) }),
    el("button", { type: "button", className: "btn green", textContent: "SEN RST", onClick: () => runEng("Reset Sensor Breaker", "breaker", { target: "sensors", state: "reset" }) }),
    el("button", { type: "button", className: "btn green", textContent: "OPTICS RST", onClick: () => runEng("Reset Optics Breaker", "breaker", { target: "optics", state: "reset" }) }),
    el("button", { type: "button", className: "btn danger", textContent: "OPTICS TRIP", onClick: () => runEng("Trip Optics Breaker", "breaker", { target: "optics", state: "trip" }) })
  ),
  el("div", { className: "kv-label", style: "margin-bottom:4px;", textContent: "RADIATORS & COOLANT LOOP" }),
  radRow,
  el("div", { className: "kv-label", style: "margin-bottom:4px;", textContent: "REACTOR CAP & OVERDRIVE" }),
  el("div", { className: "btn-row" },
    el("button", { type: "button", className: "btn teal", textContent: "-10%", onClick: () => runEng("Reactor -10%", "reactor_cap", { fraction: Math.max(0, Math.round((curReactorCap - 0.1) * 20) / 20) }) }),
    el("button", { type: "button", className: "btn teal", textContent: "+10%", onClick: () => runEng("Reactor +10%", "reactor_cap", { fraction: Math.min(1, Math.round((curReactorCap + 0.1) * 20) / 20) }) }),
    el("button", { type: "button", className: "btn green", textContent: "100%", onClick: () => runEng("Reactor 100%", "reactor_cap", { fraction: 1.0 }) }),
    overBtn
  ),
  el("details", { className: "expanse-details", id: "engThermalSparkDetails" },
    el("summary", { textContent: "Thermal & Power Trend History Detail" }),
    el("div", { className: "details-body" }, sparkline)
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
      el("button", { type: "button", className: "btn green", textContent: lbl, onClick: () => runEng(`Dock service: ${lbl}`, "service", { action: act, params: {} }) })
    )
  )
);

const topDeckPanel = el("section", { className: "panel accent-teal" },
  el("div", { className: "panel-head" },
    el("div", { className: "panel-title-wrap" },
      el("h3", { className: "panel-title", textContent: "6-DECK CROSS-SECTION CUTAWAY & DAMAGE CONTROL (CLICK DECK TO DISPATCH DC)" }),
      createToggletip("deck_cutaway")
    )
  ),
  cutaway,
  el("div", { className: "btn-row", style: "margin:10px 0;" },
    ventAllGuard,
    el("button", { type: "button", className: "btn green", textContent: "Pressurize all", onClick: () => runEng("Pressurize all decks", "vent_comp", { target: "all", vent: false }) }),
    el("button", { type: "button", className: "btn amber", textContent: "Use acceleration aid", onClick: () => runEng("Use acceleration aid", "inject_juice", {}) })
  ),
  deckCards
);

root.append(el("div", { className: "grid-2" }, powerPanel, servicePanel), topDeckPanel);

function renderState(s) {
  curReactorCap = Number(s.reactor_cap ?? 1.0);
  curOverdrive = Boolean(s.overdrive);
  overBtn.textContent = curOverdrive ? "OVERDRIVE: ON" : "OVERDRIVE: OFF";
  overBtn.className = curOverdrive ? "btn danger" : "btn amber";

  const engOwner = s.seat_owners?.engineering;
  const mine = client.holdsSeat("engineering", s);
  seatBadge.textContent = !engOwner ? "ENG: OPEN" : (mine ? "ENG: YOUR STATION" : "ENG: HELD BY OTHER");
  seatBadge.className = !engOwner ? "pill muted" : (mine ? "pill ok" : "pill warn");

  const comp = s.compartments || {};
  atmoBadge.textContent = `${comp.atmo_status || "PRESSURIZED"} · ${Math.round(comp.mean_pressure_kpa ?? 101)} kPa`;
  atmoBadge.className = (comp.breach_count || comp.fire_count) ? "pill danger" : (comp.vacuum_count ? "pill warn" : "pill ok");
  cutaway.updateCompartments(comp);
  sparkline.pushSnapshot(s);

  const banks = s.banks || {};
  const bankA = String(banks.a?.status || "NOMINAL").toUpperCase();
  const bankB = String(banks.b?.status || "NOMINAL").toUpperCase();
  const bankBMult = Number(banks.b?.heat_multiplier ?? 1.0);
  const tempK = Number(s.drive_temp_k || 300);
  const tWarn = Number(s.t_warn_k || 650);
  const tTrip = Number(s.t_trip_k || 850);
  const rateKs = Number(s.drive_temp_rate_ks || 0);
  const trendTxt = Math.abs(rateKs) < 0.05 ? "Steady" : (rateKs > 0 ? `▲ +${rateKs.toFixed(1)} K/s` : `▼ ${rateKs.toFixed(1)} K/s`);
  const availPct = Math.round(Number(s.available ?? 1.0) * 100);
  const delivPct = Math.round(Number(s.delivered ?? 0.0) * 100);
  const pdCap = Number(s.pd_capacitor_mj ?? 12.0);
  const pdMw = Number(s.bus_pd_mw ?? 0.0);
  const coolMw = Number(s.bus_coolant_mw ?? 0.0);
  const trip = Boolean(s.thermal_trip);
  const radDep = s.radiator_deployed !== false;
  const radMode = String(s.radiator_mode || "BALANCED").toUpperCase();

  for (const [m, b] of Object.entries(radModeBtns)) {
    const active = m === radMode;
    b.classList.toggle("active", active);
    b.setAttribute("aria-pressed", String(active));
  }
  const bs = s.bus_split || {};
  const curDrv = Number(bs.drive ?? 0.52);
  const curCool = Number(bs.coolant ?? 0.14);
  for (const [k, b] of Object.entries(busBtns)) {
    const active = (k === "push" && curDrv >= 0.58) || (k === "cool" && curCool >= 0.24) || (k === "combat" && curDrv >= 0.45 && curDrv < 0.58 && curCool < 0.24);
    b.classList.toggle("active", active);
    b.setAttribute("aria-pressed", String(active));
  }

  // Readable under-load incident & two-choice guidance banner
  if (trip) {
    incidentBanner.className = "status-banner danger";
    incidentTitleEl.textContent = `THERMAL TRIP ACTIVE (${Math.round(tempK)} K · ${trendTxt}) — HELM DRIVE LOCKED AT 0%`;
    incidentDetailEl.textContent = tempK > 550
      ? `Deploy radiators + COOL PURGE + COOL+PD bus. Wait until below 550 K (${Math.ceil(tempK - 550)} K to go), then click RST DRIVE.`
      : "Drive cooled below 550 K — click RST DRIVE (or RST BANK B) now to restore Helm propulsion!";
  } else if (tempK >= tWarn) {
    incidentBanner.className = "status-banner danger";
    incidentTitleEl.textContent = `DRIVE OVERHEATING (${Math.round(tempK)}/${Math.round(tTrip)} K · ${trendTxt}) — HELM CAP ${availPct}%`;
    incidentDetailEl.textContent = bankB !== "ISOLATED"
      ? "Choice A: Keep Bank B online + COOL PURGE for thrust (slower recovery, trip risk). Choice B: ISO BANK B + COOL+PD to cool fast (50% Helm cap, full PD)."
      : "Bank B isolated — cooling aggressively while preserving CIC PD capacitor. Restore Bank B below 550 K when clear.";
  } else if (bankB === "ISOLATED") {
    incidentBanner.className = "status-banner ok";
    incidentTitleEl.textContent = `BANK B ISOLATED — STABILIZING (${Math.round(tempK)} K · ${trendTxt}) · HELM CAP ${availPct}%`;
    incidentDetailEl.textContent = `Hot Bank B offline: cooling fast (${coolMw.toFixed(2)} MW) and CIC PD powered (+${pdMw.toFixed(2)} MW). Click RST BANK B when Helm needs >50% thrust.`;
  } else if (bankB === "DEGRADED" || bankBMult > 1.1) {
    incidentBanner.className = "status-banner warn";
    incidentTitleEl.textContent = `BANK B DEGRADED (${bankBMult.toFixed(2)}× HEAT LOAD) · HELM CAP ${availPct}% · ${Math.round(tempK)} K (${trendTxt})`;
    incidentDetailEl.textContent = "Tradeoff under burn: Keep Bank B online + PUSH DRIVE / COMBAT BAL for speed (hotter, slower recovery) OR ISO BANK B + COOL PURGE + COOL+PD (50% Helm cap, rapid cooling & max PD).";
  } else {
    incidentBanner.className = "status-banner ok";
    incidentTitleEl.textContent = `SYSTEMS NOMINAL · HELM CAP ${availPct}% (LIVE ${delivPct}%) · ${Math.round(tempK)} K (${trendTxt})`;
    incidentDetailEl.textContent = `CIC PD Capacitor ${pdCap.toFixed(1)}/12.0 MJ (+${pdMw.toFixed(2)} MW) · Coolant ${coolMw.toFixed(2)} MW · Radiators ${radDep ? radMode : "RETRACTED"}.`;
  }

  const helmReason = (s.reasons || []).filter((r) => ["thermal_trip", "heat_soak_trip", "thermal_derate", "bank_limited", "power_limited"].includes(r))[0];
  const optSt = String(s.optics_status || "NOMINAL").toUpperCase();
  const optCls = optSt === "NOMINAL" ? "green" : (optSt === "DEGRADED" ? "amber" : "danger");

  kpiGrid.replaceChildren(
    ...[
      ["HELM DRIVE CAP [ACTUAL]", `${availPct}% (Burn ${delivPct}%)${helmReason ? ` · ${helmReason.replace("_", " ")}` : ""}`, availPct <= 0 ? "danger" : (availPct <= 55 ? "amber" : "green")],
      ["DRIVE TEMP [ACTUAL]", `${Math.round(tempK)} K · ${trendTxt}`, trip || tempK >= tWarn ? "danger" : (rateKs > 3 ? "amber" : "teal")],
      ["CIC PD CAPACITOR", `${pdCap.toFixed(1)} / 12.0 MJ (+${pdMw.toFixed(2)} MW)`, pdCap < 4.0 || pdMw < 0.4 ? "danger" : "teal"],
      ["BANKS A / B", `A:${bankA} · B:${bankB}${bankBMult > 1.1 && bankB !== "ISOLATED" ? ` (${bankBMult.toFixed(1)}×)` : ""}`, bankB === "TRIPPED" ? "danger" : (bankB !== "NOMINAL" ? "amber" : "green")],
      ["REACTOR & COOLANT", `${Math.round(curReactorCap * 100)}% (${Number(s.reactor_mw || 0).toFixed(1)} MW) · Cool ${coolMw.toFixed(1)} MW`, "teal"],
      ["RADIATORS & OPTICS", `${radDep ? `EXT ${radMode}` : `RET ${Math.round(s.heatsink_temp_k || 295)}K`} · ${optSt} (${camWallLabel(s.cam_wall_mode || "FWD_OPTICAL")})`, optCls],
    ].map(([k, v, cls]) => el("div", { className: "kv-card" },
      el("div", { className: "kv-label", textContent: k }),
      el("div", { className: `kv-val ${cls}`, textContent: v })
    ))
  );

  // Per-deck controls (diffed so VENT/SEAL/DC clicks never lose target mid-tick)
  const decks = Array.isArray(comp.decks) ? comp.decks : [];
  const deckSig = JSON.stringify(decks.map((d) => [d.id, d.state, d.dc_team, Math.round(d.pressure_kpa ?? 101), Math.round(d.o2_pct ?? 21), Math.round(d.temp_k ?? 295), d.hatch_sealed, Number(d.fire_level || 0) > 0.02, Number(d.breach_rate || 0) > 0.02]));
  if (deckSig !== lastDeckSig) {
    lastDeckSig = deckSig;
    deckCards.replaceChildren(...decks.map((d) => {
      const fire = Number(d.fire_level || 0) > 0.02;
      const breach = Number(d.breach_rate || 0) > 0.02;
      const vac = Boolean(d.vacuum) || Number(d.pressure_kpa ?? 101) < 5;
      const cls = breach ? "breach" : fire ? "fire" : vac ? "vac" : "";
      return el("div", { className: `deck-card ${cls}` },
        el("div", { className: "mono", style: "font-weight:700;color:var(--accent-teal);", textContent: `${String(d.label || d.id).toUpperCase()} · ${d.state || "NOMINAL"}${d.dc_team ? " [DC]" : ""}` }),
        el("div", { className: "mono", style: "color:var(--ink);", textContent: `${Math.round(d.pressure_kpa ?? 101)} kPa · ${Math.round(d.o2_pct ?? 21)}% O2 · ${Math.round(d.temp_k ?? 295)} K` }),
        el("div", { className: "btn-row" },
          el("button", { type: "button", className: "btn teal", textContent: vac ? "PRESS" : "VENT", onClick: () => runEng(`${vac ? "Pressurize" : "Vent"} ${d.label || d.id}`, "vent_comp", { target: d.id, vent: !vac }) }),
          el("button", { type: "button", className: "btn", textContent: d.hatch_sealed ? "OPEN" : "SEAL", onClick: () => runEng(`${d.hatch_sealed ? "Open" : "Seal"} ${d.label || d.id} hatch`, "hatch_seal", { target: d.id, sealed: !d.hatch_sealed }) }),
          el("button", { type: "button", className: "btn green", textContent: d.dc_team ? "RECALL" : "DC", onClick: () => runEng(d.dc_team ? "Recall DC" : `DC -> ${d.label || d.id}`, "dc_send", { target: d.dc_team ? "none" : d.id }) })
        )
      );
    }));
  }

  // Subsystems click-to-patch (diffed)
  const subs = s.subsystems || {};
  const subsysSig = JSON.stringify(Object.entries(subs).map(([sid, st]) => [sid, Math.round(Number(st.health ?? 1) * 100)]));
  if (subsysSig !== lastSubsysSig) {
    lastSubsysSig = subsysSig;
    subsysGrid.replaceChildren(...Object.entries(subs).map(([sid, st]) => {
      const hp = Math.round(Number(st.health ?? 1) * 100);
      const cls = hp >= 85 ? "btn green" : hp >= 35 ? "btn amber" : "btn danger";
      return el("button", {
        type: "button",
        className: cls,
        textContent: `${subsystemLabel(sid)} ${hp}%`,
        onClick: () => runEng(`Field patch ${subsystemLabel(sid)}`, "field_patch", { target: sid }),
      });
    }));
  }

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
