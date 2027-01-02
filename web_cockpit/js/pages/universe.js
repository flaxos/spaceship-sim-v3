// Persistent Universe Web Station (/universe) — REST /api/v2 + RFC-6455 /ws/v2/stream (A10.3a STE-300)
import { formatMassKg, formatSpeed, formatCredits, formatDuration, formatAuthority } from "../shipos_format.js";

const STORAGE_TOKEN_KEY = "pu_ceres_bearer_token";
const STORAGE_ADMIN_KEY = "pu_ceres_admin_token";
const STORAGE_SHIP_KEY = "pu_ceres_ship_id";
const STORAGE_ROLES_KEY = "pu_ceres_role_accounts";
const STORAGE_PALETTE_KEY = "ssv3_palette";
const STORAGE_TEXT_SCALE_KEY = "ssv3_text_scale";
const STORAGE_PU_VIEW_MODE = "pu_workspace_view_mode";
const STORAGE_PU_UI_MODE = "pu_ceres_ui_mode";
const STORAGE_SOUND_KEY = "pu_sound_enabled";
const STORAGE_WEB_ALERTS_KEY = "ssv3_pu_web_alerts";
const VALID_PALETTES = ["DEFAULT", "HIGH_CONTRAST", "TRITANOPIA"];
const VALID_TEXT_SCALES = ["0.95", "1", "1.15", "1.2", "1.3", "1.35", "1.45", "1.75", "2"];

function applyPuPalette(mode) {
  const m = VALID_PALETTES.includes(String(mode || "").toUpperCase()) ? String(mode).toUpperCase() : "DEFAULT";
  document.documentElement.dataset.palette = m;
  try { window.localStorage.setItem(STORAGE_PALETTE_KEY, m); } catch (_e) {}
  const sel = document.getElementById("puPaletteSelect");
  if (sel && sel.value !== m) sel.value = m;
  return m;
}

function applyPuTextScale(raw) {
  let val = String(raw || "1").trim();
  if (!VALID_TEXT_SCALES.includes(val)) {
    const n = Number(raw);
    if (Number.isFinite(n)) {
      if (n >= 1.40) val = "1.45";
      else if (n >= 1.25) val = "1.3";
      else if (n >= 1.08) val = "1.15";
      else if (n <= 0.97) val = "0.95";
      else val = "1";
    } else {
      val = "1";
    }
  }
  document.documentElement.style.setProperty("--ui-scale", val);
  document.documentElement.dataset.textScale = val;
  try { window.localStorage.setItem(STORAGE_TEXT_SCALE_KEY, val); } catch (_e) {}
  const sel = document.getElementById("puTextScaleSelect");
  if (sel) {
    if (!Array.from(sel.options).some((o) => o.value === val)) {
      const opt = document.createElement("option");
      opt.value = val;
      opt.textContent = `TEXT ${Math.round(Number(val) * 100)}%`;
      sel.appendChild(opt);
    }
    sel.value = val;
  }
  return val;
}

function applyPuViewMode(mode) {
  const m = ["split", "planner", "market"].includes(mode) ? mode : "split";
  const grid = document.getElementById("puWorkspaceGrid");
  if (grid) {
    grid.dataset.puView = m;
    grid.dataset.puDeckFilter = "all";
  }
  document.querySelectorAll("[data-pu-deck-btn]").forEach((btn) => {
    const active = btn.dataset.puDeckBtn === "all";
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-pressed", active ? "true" : "false");
  });
  try { window.localStorage.setItem(STORAGE_PU_VIEW_MODE, m); } catch (_e) {}
  const pairs = [
    ["puModeSplitBtn", "split"],
    ["puModePlannerBtn", "planner"],
    ["puModeMarketBtn", "market"],
  ];
  for (const [btnId, key] of pairs) {
    const btn = document.getElementById(btnId);
    if (btn) {
      const active = key === m;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    }
  }
  return m;
}

function applyPuUiMode(mode) {
  const m = ["simple", "advanced"].includes(String(mode || "").toLowerCase())
    ? String(mode).toLowerCase()
    : "simple";
  document.documentElement.dataset.puUiMode = m;
  try { window.localStorage.setItem(STORAGE_PU_UI_MODE, m); } catch (_e) {}
  document.querySelectorAll("[data-pu-ui-btn]").forEach((btn) => {
    const active = btn.dataset.puUiBtn === m;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-pressed", active ? "true" : "false");
  });
  const grid = document.getElementById("puWorkspaceGrid");
  if (m === "simple" && grid && grid.dataset.puDeckFilter === "admin") {
    applyPuDeckFilter("all");
  }
  try {
    const fp = document.getElementById("puFramePill");
    if (fp && typeof frameLabel === "function") {
      const rawFrame = latestState?.orbital_state?.frame_id || latestState?.frame?.id || "BCI:ceres";
      fp.textContent = frameLabel(rawFrame, m === "advanced");
    }
  } catch (_e) {}
  try { if (typeof drawCeresMap === "function") drawCeresMap(); } catch (_e) {}
  return m;
}

const PuBridgeAudio = (() => {
  let ctx = null;
  let enabled = true;
  let seeded = false;
  let lastDock = "";
  let lastPlan = "";
  let lastXferCnt = 0;
  let lastHail = "";
  let lastAttn = "OK";
  try {
    const saved = window.localStorage.getItem(STORAGE_SOUND_KEY);
    if (saved === "off" || saved === "false") enabled = false;
  } catch (_e) {}

  function ensureCtx() {
    if (!enabled) return null;
    try {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return null;
      if (!ctx) ctx = new AC();
      if (ctx.state === "suspended") ctx.resume().catch(() => {});
      return ctx;
    } catch (_e) {
      return null;
    }
  }

  function tone(freq, dur, type = "sine", vol = 0.04, delay = 0) {
    const ac = ensureCtx();
    if (!ac) return;
    try {
      const t0 = ac.currentTime + delay;
      const osc = ac.createOscillator();
      const gain = ac.createGain();
      osc.type = type;
      osc.frequency.setValueAtTime(freq, t0);
      gain.gain.setValueAtTime(0.0001, t0);
      gain.gain.exponentialRampToValueAtTime(vol, t0 + 0.015);
      gain.gain.exponentialRampToValueAtTime(0.0001, t0 + dur);
      osc.connect(gain);
      gain.connect(ac.destination);
      osc.start(t0);
      osc.stop(t0 + dur + 0.02);
    } catch (_e) {}
  }

  function playCue(kind) {
    if (!enabled) return;
    if (kind === "dock") { tone(196, 0.12, "triangle", 0.05, 0); tone(330, 0.18, "sine", 0.045, 0.09); }
    else if (kind === "undock") { tone(330, 0.10, "sine", 0.04, 0); tone(220, 0.14, "triangle", 0.04, 0.08); }
    else if (kind === "burn") { tone(523.25, 0.10, "sine", 0.04, 0); tone(659.25, 0.14, "sine", 0.045, 0.09); }
    else if (kind === "cargo") { tone(440, 0.08, "sine", 0.035, 0); tone(554.37, 0.12, "sine", 0.04, 0.07); }
    else if (kind === "hail") { tone(660, 0.10, "sine", 0.045, 0); tone(880, 0.12, "sine", 0.045, 0.12); }
    else if (kind === "alert") { tone(280, 0.14, "sawtooth", 0.03, 0); tone(240, 0.16, "sawtooth", 0.03, 0.15); }
    else if (kind === "payday") { tone(523.25, 0.09, "sine", 0.045, 0); tone(659.25, 0.09, "sine", 0.045, 0.08); tone(783.99, 0.11, "sine", 0.045, 0.16); tone(1046.5, 0.18, "triangle", 0.05, 0.24); }
    else if (kind === "chatter") { tone(740, 0.045, "sine", 0.025, 0); tone(920, 0.05, "sine", 0.022, 0.055); }
    else if (kind === "debrief") { tone(392, 0.08, "triangle", 0.045, 0); tone(523.25, 0.10, "sine", 0.045, 0.09); tone(659.25, 0.15, "sine", 0.045, 0.18); }
  }

  function syncUi() {
    const btn = document.getElementById("puSoundToggleBtn");
    if (btn) {
      btn.textContent = enabled ? "SOUND: ON" : "SOUND: OFF";
      btn.setAttribute("aria-pressed", enabled ? "true" : "false");
      btn.classList.toggle("teal", enabled);
    }
  }

  function setEnabled(v) {
    enabled = Boolean(v);
    try { window.localStorage.setItem(STORAGE_SOUND_KEY, enabled ? "on" : "off"); } catch (_e) {}
    syncUi();
    if (enabled) playCue("cargo");
    return enabled;
  }

  function observeState(st, xferCount, hailId) {
    const dockId = String(st?.orbital_state?.docked_station_id || "");
    const planSt = String(st?.active_plan?.status || "IDLE").toUpperCase();
    const attn = String(st?.pilot_summary?.attention_level || "OK").toUpperCase();
    if (!seeded) {
      seeded = true;
      lastDock = dockId;
      lastPlan = planSt;
      lastXferCnt = xferCount;
      lastHail = hailId || "";
      lastAttn = attn;
      return;
    }
    if (dockId && !lastDock) playCue("dock");
    else if (!dockId && lastDock) playCue("undock");
    if (planSt === "EXECUTING" && lastPlan !== "EXECUTING") playCue("burn");
    if (lastXferCnt > 0 && xferCount === 0) playCue("cargo");
    if (hailId && hailId !== lastHail) playCue("hail");
    if (attn === "ALERT" && lastAttn !== "ALERT") playCue("alert");
    lastDock = dockId;
    lastPlan = planSt;
    lastXferCnt = xferCount;
    lastHail = hailId || "";
    lastAttn = attn;
  }

  return { playCue, setEnabled, isEnabled: () => enabled, syncUi, observeState };
})();

function renderBurnTimeline(ap, abs, planStatus, planPhase, bt) {
  const card = $("puBurnTimelineCard");
  if (!card) return;
  const hasActive = Boolean(ap && !["IDLE", "COMPLETED", "ABORTED", "FAILED"].includes(planStatus));
  card.hidden = !hasActive;
  if (!hasActive) return;

  const ph = String(bt?.burn_phase || planPhase || "ACCEL").toUpperCase();
  const flipDone = Boolean(bt?.flip_passed) || ["BRAKE", "APPROACH", "DOCKING", "HOLD", "ARRIVED"].includes(ph);
  const segA = $("puBurnSegAccel");
  const segF = $("puBurnSegFlip");
  const segB = $("puBurnSegBrake");
  const setSeg = (el, s) => { if (el) el.dataset.segState = s; };
  if (ph === "FLIP") {
    setSeg(segA, "done"); setSeg(segF, "active"); setSeg(segB, "todo");
  } else if (flipDone) {
    setSeg(segA, "done"); setSeg(segF, "done"); setSeg(segB, "active");
  } else {
    setSeg(segA, "active"); setSeg(segF, "todo"); setSeg(segB, "todo");
  }

  const etaEl = $("puBurnEtaReadout");
  if (etaEl) {
    const clk = latestState?.clock || latestUniverse?.clock;
    const { paused, rateNum, effRate } = effectiveClockRate(clk);
    const etaS = abs?.eta_s != null ? Math.max(0, Number(abs.eta_s)) : null;
    const simTxt = etaS != null ? fmtTime(etaS) : "--";
    const wallTxt = etaS == null
      ? "--"
      : (paused || effRate <= 0
        ? "PAUSED"
        : (Math.abs(effRate - 1) < 0.01 ? simTxt : `${fmtTime(etaS / effRate)} (at ${rateNum}x)`));
    const gTxt = `${Number(bt?.accel_g ?? ap?.accel_g ?? 0.3).toFixed(2)}G`;
    const flipIn = (bt?.flip_in_s != null && !flipDone) ? ` · Flip in ${fmtTime(Math.max(0, Number(bt.flip_in_s)))}` : "";
    etaEl.textContent = `Drive ${gTxt}${flipIn} · Sim ETA ${simTxt} · Real-world wait ${wallTxt}`;
  }
}

// Support BOTH secure URL fragment (#token=...&ship=...&admin_token=...) AND legacy query (?token=...)
const hashParams = new URLSearchParams(window.location.hash ? window.location.hash.slice(1) : "");
const queryParams = new URLSearchParams(window.location.search);

function readSavedJson(key, fallback) {
  try {
    const raw = window.localStorage.getItem(key);
    return raw ? JSON.parse(raw) : fallback;
  } catch (_e) {
    return fallback;
  }
}

function saveStorage(key, val) {
  try {
    if (val) window.localStorage.setItem(key, val);
    else window.localStorage.removeItem(key);
  } catch (_e) {}
}

let savedRoles = readSavedJson(STORAGE_ROLES_KEY, {});
const incomingToken = hashParams.get("token") || queryParams.get("token") || "";
const incomingAdmin = hashParams.get("admin_token") || queryParams.get("admin_token") || "";
const incomingShip = hashParams.get("ship") || queryParams.get("ship") || "";

let token = incomingToken || window.localStorage.getItem(STORAGE_TOKEN_KEY) || "";
let adminToken = incomingAdmin || window.localStorage.getItem(STORAGE_ADMIN_KEY) || "";
let activeShipId = incomingShip || window.localStorage.getItem(STORAGE_SHIP_KEY) || "";
const incomingPalette = hashParams.get("palette") || queryParams.get("palette") || window.localStorage.getItem(STORAGE_PALETTE_KEY) || "DEFAULT";
const incomingScale = hashParams.get("scale") || queryParams.get("scale") || window.localStorage.getItem(STORAGE_TEXT_SCALE_KEY) || "1";
const incomingViewMode = hashParams.get("view") || queryParams.get("view") || window.localStorage.getItem(STORAGE_PU_VIEW_MODE) || "split";
const incomingUiMode = hashParams.get("ui") || queryParams.get("ui") || window.localStorage.getItem(STORAGE_PU_UI_MODE) || "simple";
applyPuPalette(incomingPalette);
applyPuTextScale(incomingScale);
applyPuViewMode(incomingViewMode);
applyPuUiMode(incomingUiMode);
const _simpleClkRowInit = document.getElementById("puSimpleClockRow");
if (_simpleClkRowInit) _simpleClkRowInit.hidden = !Boolean(adminToken);

document.querySelectorAll("[data-pu-ui-btn]").forEach((btn) => {
  btn.addEventListener("click", () => applyPuUiMode(btn.dataset.puUiBtn || "simple"));
});
document.getElementById("puFooterAdvancedBtn")?.addEventListener("click", () => {
  applyPuUiMode("advanced");
  window.scrollTo({ top: 0, behavior: "smooth" });
});

// Zero-dependency fallback for browsers without native Popover API
if (!Object.hasOwn(HTMLElement.prototype, "popover")) {
  const _pop = document.getElementById("puSettingsPopover");
  const _openBtn = document.getElementById("puSettingsBtn");
  const _closeBtn = document.getElementById("puSettingsCloseBtn");
  const _setOpen = (open) => {
    if (!_pop) return;
    _pop.classList.toggle(":popover-open", open);
    _openBtn?.setAttribute("aria-expanded", open ? "true" : "false");
  };
  _openBtn?.addEventListener("click", () => _setOpen(!_pop?.classList.contains(":popover-open")));
  _closeBtn?.addEventListener("click", () => { _setOpen(false); _openBtn?.focus(); });
  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape" && _pop?.classList.contains(":popover-open")) {
      _setOpen(false);
      _openBtn?.focus();
    }
  });
  document.addEventListener("click", (ev) => {
    if (_pop?.classList.contains(":popover-open") && !_pop.contains(ev.target) && ev.target !== _openBtn) {
      _setOpen(false);
    }
  });
}

const _puPalEl = document.getElementById("puPaletteSelect");
if (_puPalEl) _puPalEl.addEventListener("change", () => { applyPuPalette(_puPalEl.value); drawCeresMap(); });
const _puScaleEl = document.getElementById("puTextScaleSelect");
if (_puScaleEl) _puScaleEl.addEventListener("change", () => { applyPuTextScale(_puScaleEl.value); drawCeresMap(); });
const _puSoundBtn = document.getElementById("puSoundToggleBtn");
if (_puSoundBtn) {
  PuBridgeAudio.syncUi();
  _puSoundBtn.addEventListener("click", () => { PuBridgeAudio.setEnabled(!PuBridgeAudio.isEnabled()); });
}
const PuWebAlerts = (() => {
  let enabled = false;
  try { enabled = window.localStorage.getItem(STORAGE_WEB_ALERTS_KEY) === "1"; } catch (_e) {}
  let seeded = false;
  const seenKeys = new Set();
  const prevCharterStatusByShip = new Map();
  const prevCharterRunsByShip = new Map();
  let activeAlertTarget = "";

  function syncUi() {
    const btn = document.getElementById("puWebAlertsToggleBtn");
    if (!btn) return;
    btn.textContent = enabled ? "ALERTS: ON" : "ALERTS: OFF";
    btn.setAttribute("aria-pressed", enabled ? "true" : "false");
    btn.classList.toggle("teal", enabled);
  }
  function setEnabled(next) {
    enabled = Boolean(next);
    try { window.localStorage.setItem(STORAGE_WEB_ALERTS_KEY, enabled ? "1" : "0"); } catch (_e) {}
    if (enabled && typeof Notification !== "undefined" && Notification.permission === "default") {
      try { Notification.requestPermission(); } catch (_e) {}
    }
    if (!enabled) dismiss();
    syncUi();
    if (enabled) evaluate({ allowSeedHail: true });
  }
  function dismiss() {
    const bar = document.getElementById("puRemoteAlertBanner");
    if (bar) bar.hidden = true;
    activeAlertTarget = "";
  }
  function showAlert(key, text, targetKind) {
    if (seenKeys.has(key)) return;
    seenKeys.add(key);
    activeAlertTarget = targetKind || "";
    const bar = document.getElementById("puRemoteAlertBanner");
    const txt = document.getElementById("puRemoteAlertText");
    if (txt) txt.textContent = text;
    if (bar) bar.hidden = false;
    try { PuBridgeAudio.playCue("chatter"); } catch (_e) {}
    if (typeof Notification !== "undefined" && Notification.permission === "granted") {
      try { new Notification("Spaceship Sim V3", { body: text }); } catch (_e) {}
    }
  }
  function openTarget() {
    const kind = activeAlertTarget;
    if (kind === "hail") {
      if (typeof applyPuDeckFilter === "function") applyPuDeckFilter("combat");
      const el = document.getElementById("puCommsDeckDetails");
      if (el) { el.open = true; el.scrollIntoView({ behavior: "smooth", block: "center" }); }
    } else if (kind === "crisis") {
      if (typeof applyPuDeckFilter === "function") applyPuDeckFilter("fleet");
      const el = document.getElementById("puCrisesDetails");
      if (el) { el.open = true; el.scrollIntoView({ behavior: "smooth", block: "center" }); }
    } else if (kind === "charter") {
      if (typeof applyPuDeckFilter === "function") applyPuDeckFilter("fleet");
      const el = document.getElementById("puCareerDetails");
      if (el) { el.open = true; el.scrollIntoView({ behavior: "smooth", block: "center" }); }
    }
    dismiss();
  }
  function reset() {
    seeded = false;
    seenKeys.clear();
    prevCharterStatusByShip.clear();
    prevCharterRunsByShip.clear();
    dismiss();
  }
  function evaluate({ allowSeedHail = false } = {}) {
    if (!enabled) return;
    const bv = latestState?.bridge_view || {};
    const deck = (bv.comms_deck && typeof bv.comms_deck === "object") ? bv.comms_deck : (latestComms || {});
    const ah = deck?.active_hail || null;
    const crises = Array.isArray(latestCrises?.active_crises) ? latestCrises.active_crises : [];
    const fleetShips = Array.isArray(latestSquadron?.ships) ? latestSquadron.ships : [];
    const activeCh = latestCharter?.charter || null;

    const charterEntries = [];
    if (activeCh && activeShipId) charterEntries.push([activeShipId, activeCh]);
    for (const fs of fleetShips) {
      if (fs && fs.ship_id && fs.charter && fs.ship_id !== activeShipId) {
        charterEntries.push([String(fs.ship_id), fs.charter]);
      }
    }

    if (!seeded) {
      seeded = true;
      for (const c of crises) {
        if (c && c.crisis_id) seenKeys.add(`crisis:${c.crisis_id}`);
      }
      for (const [sid, ch] of charterEntries) {
        prevCharterStatusByShip.set(sid, String(ch.status || "").toUpperCase());
        prevCharterRunsByShip.set(sid, Number(ch.runs_completed || 0));
      }
      if (ah && ah.id && allowSeedHail) {
        showAlert(`hail:${ah.id}`, `INCOMING HAIL · ${ah.sender || "UNKNOWN"}: ${String(ah.text || "").slice(0, 90)}`, "hail");
      }
      return;
    }

    if (ah && ah.id) {
      showAlert(`hail:${ah.id}`, `INCOMING HAIL · ${ah.sender || "UNKNOWN"}: ${String(ah.text || "").slice(0, 90)}`, "hail");
    }
    for (const c of crises) {
      if (c && c.crisis_id) {
        showAlert(`crisis:${c.crisis_id}`, `SECTOR EVENT · ${c.title || c.kind || c.crisis_id} (${Number(c.reward_cr || 0).toFixed(0)} Cr escrow)`, "crisis");
      }
    }
    for (const [sid, ch] of charterEntries) {
      const st = String(ch.status || "").toUpperCase();
      const runs = Number(ch.runs_completed || 0);
      const prevSt = prevCharterStatusByShip.get(sid);
      const prevRuns = prevCharterRunsByShip.get(sid);
      prevCharterStatusByShip.set(sid, st);
      prevCharterRunsByShip.set(sid, runs);
      if (prevSt && st !== prevSt && ["PAUSED", "YIELDED", "STOPPED", "COMPLETED"].includes(st)) {
        const why = ch.pause_reason || ch.last_error || "";
        showAlert(`charter:${sid}:st:${st}:${runs}`, `CHARTER ${st} · ${sid.toUpperCase()}${why ? ` (${why})` : ""}`, "charter");
      } else if (prevRuns != null && runs > prevRuns) {
        showAlert(`charter:${sid}:run:${runs}`, `CHARTER RUN COMPLETE · ${sid.toUpperCase()} (${runs}/${ch.max_runs || runs})`, "charter");
      }
    }
  }
  return { syncUi, setEnabled, isEnabled: () => enabled, evaluate, dismiss, openTarget, reset };
})();
const _puAlertsBtn = document.getElementById("puWebAlertsToggleBtn");
if (_puAlertsBtn) {
  PuWebAlerts.syncUi();
  _puAlertsBtn.addEventListener("click", () => { PuWebAlerts.setEnabled(!PuWebAlerts.isEnabled()); });
}
document.getElementById("puRemoteAlertOpenBtn")?.addEventListener("click", () => PuWebAlerts.openTarget());
document.getElementById("puRemoteAlertDismissBtn")?.addEventListener("click", () => PuWebAlerts.dismiss());
document.getElementById("puModeSplitBtn")?.addEventListener("click", () => { applyPuViewMode("split"); drawCeresMap(); });
document.getElementById("puModePlannerBtn")?.addEventListener("click", () => { applyPuViewMode("planner"); drawCeresMap(); });
document.getElementById("puModeMarketBtn")?.addEventListener("click", () => { applyPuViewMode("market"); });

function applyPuDeckFilter(deck) {
  const allowed = ["all", "flight", "industry", "combat", "fleet", "admin"];
  const d = allowed.includes(deck) ? deck : "all";
  const grid = document.getElementById("puWorkspaceGrid");
  if (grid) grid.dataset.puDeckFilter = d;
  document.querySelectorAll("[data-pu-deck-btn]").forEach((btn) => {
    const active = btn.dataset.puDeckBtn === d;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-pressed", active ? "true" : "false");
  });
  const autoOpenMap = {
    industry: ["puMiningDetails", "puShipyardVisualDetails", "puHangarDetails", "puArbitrageDetails"],
    combat: ["puCommsDeckDetails", "puEngDcDetails"],
    fleet: ["puStoryArcsDetails", "puFleetOverviewDetails", "puCrisesDetails", "puArbitrageDetails", "puCareerDetails", "puEventsDetails"],
  };
  const openIds = autoOpenMap[d] || [];
  for (const id of openIds) {
    const el = document.getElementById(id);
    if (el && el.tagName === "DETAILS") el.open = true;
  }
  if (d === "flight" || d === "all") {
    try { drawCeresMap(); } catch (_e) {}
  }
}

document.querySelectorAll("[data-pu-deck-btn]").forEach((btn) => {
  btn.addEventListener("click", () => {
    applyPuDeckFilter(btn.dataset.puDeckBtn || "all");
  });
});

if (incomingToken || incomingAdmin || incomingShip) {
  if (incomingToken) saveStorage(STORAGE_TOKEN_KEY, incomingToken);
  if (incomingAdmin) saveStorage(STORAGE_ADMIN_KEY, incomingAdmin);
  if (incomingShip) saveStorage(STORAGE_SHIP_KEY, incomingShip);
  try {
    window.history.replaceState({}, "", window.location.pathname);
  } catch (_e) {}
}

let latestUniverse = null;
let freightCoachingManualOverride = false;
let latestState = null;
let availableShips = [];
let lastShipListSig = "";
let latestStandingOrders = null;
let latestComms = null;
let latestSquadron = null;
let latestMining = null;
let latestHangar = null;
let latestCareer = null;
let latestCharter = null;
let latestAmbientEvents = null;
let latestCrises = null;
let latestSolMarkets = null;
let lastAutoOpenedHailId = "";
let lastCommsDeckSig = "";
let lastLobbySig = "";
let lastMiningSig = "";
let lastHangarSig = "";
let lastCareerSig = "";
let lastEventsSig = "";
let lastCrisesSig = "";
let lastStoryArcsSig = "";
let latestStoryArcs = null;
let latestCareerOpener = null;
let lastCareerOpenerSig = "";
let latestAtmosphere = null;
let lastSeenChatterId = "";
let lastSeenPayoffId = "";
let latestStealth = null;
let lastSolMarketsSig = "";
let candidates = [];
let selectedCandidate = null;
let activeTrajPlanId = "";
let activeTrajSamples = [];
let currentMapView = "AUTO";
let currentMoonFilter = "MAJOR";
let systemViewPlanetId = "";
let inspectedMoonId = "";
let lastPreviewHash = null;
let pollTimer = null;
let wsConn = null;
let wsPollTimer = null;
let wsLive = false;
const pendingWsCmds = new Map();
let authRejected = false;
let lastAutoDockId = null;
let standingOrdersDirty = false;
let sessionSeq = 0;
let refreshController = null;
let latestRev = -1;
let latestLifecycle = "";
let pollTickCount = 0;
let lastEventSig = "";
let lastCandSig = "";
let catalogueHash = "";
let catalogueVersion = "";
let catalogueLoaded = false;
let catalogueBodies = {};
let catalogueStations = {};
let stationServicesById = {};
let latestCargo = null;
let latestDrydock = null;
let latestCrewOps = null;
let latestCrewPool = null;
let latestCompanies = [];
let latestPassengers = null;
let latestFleetOps = null;
let latestContracts = [];
let acceptingFreight = false;
let latestBounties = [];
let latestStandingSeries = [];
let latestLogistics = null;
let stationMarketById = {};
let lastContractsSig = "";
let contractScope = "local";
let lastStandingSig = "";
let lastDestListSig = "";
let currentMapGeometry = { primaryBodyId: "ceres", bodyRadiusM: 0, bodyGm: 0, bodyName: "CERES", scale: 0.0001, cx: 380, cy: 215, drawSol: false };
let mapPanX = 0;
let mapPanY = 0;
let mapZoom = 1.0;
const MAP_MIN_ZOOM = 0.5;
const MAP_MAX_ZOOM = 12.0;
let mapHitTargets = [];
let mapHoverId = "";
let mapHoverLabel = "";

function bodyAncestorsHas(bid, candAnc) {
  let cur = bid;
  for (let i = 0; i < 8 && cur && catalogueBodies[cur]; i += 1) {
    if (cur === candAnc) return true;
    cur = catalogueBodies[cur].parent_id || "";
  }
  return false;
}

function planetRootForBody(bid) {
  let cur = String(bid || "");
  for (let i = 0; i < 8 && cur && catalogueBodies[cur]; i += 1) {
    const pid = catalogueBodies[cur].parent_id || "";
    if (!pid || pid === "sol") return cur;
    cur = pid;
  }
  return cur;
}

function moonsUnderPlanet(planetId) {
  const pid = String(planetId || "");
  if (!pid) return [];
  return Object.values(catalogueBodies)
    .filter((b) => b && b.kind === "MOON" && b.parent_id === pid)
    .sort((a, b) => Number(a.elements?.a_m || 0) - Number(b.elements?.a_m || 0));
}

function moonMatchesFilter(bd, filterMode, activeBodyId, destBodyId, hasStation) {
  if (!bd) return false;
  if (bd.body_id === activeBodyId || bd.body_id === destBodyId || hasStation) return true;
  const mf = String(filterMode || "MAJOR").toUpperCase();
  const mc = String(bd.moon_class || "MAJOR").toUpperCase();
  if (mf === "ALL") return true;
  if (mf === "NAMED") return mc !== "PROVISIONAL";
  return mc === "MAJOR";
}

function sysProjPx(rx, ry, cx, cy, radPx, maxRM) {
  const mag = Math.hypot(rx, ry);
  if (mag <= 1e-3 || maxRM <= 1e-3) return [cx, cy];
  const frac = Math.pow(Math.min(maxRM, mag) / maxRM, 0.36);
  return [cx + (rx / mag) * frac * radPx, cy - (ry / mag) * frac * radPx];
}

function formatMoonInspection(bd, simS) {
  if (!bd) return "";
  const parent = catalogueBodies[bd.parent_id] || null;
  const pmu = Number(parent?.gm_m3_s2 || 0);
  const aM = Number(bd.elements?.a_m || 0);
  const ecc = Number(bd.elements?.e || 0);
  const incDeg = (Number(bd.elements?.i_rad || 0) * 180) / Math.PI;
  const periodD = (pmu > 0 && aM > 0) ? ((2 * Math.PI * Math.sqrt((aM ** 3) / pmu)) / 86400.0) : 0;
  const [mx, my] = pmu > 0 ? stationOrbitPos2d(bd, pmu, simS) : [0, 0];
  const distKm = Math.hypot(mx, my) / 1000.0;
  const desig = bd.designation ? ` (${bd.designation})` : "";
  const mcls = prettyToken(bd.moon_class || "MAJOR").toUpperCase();
  const prov = bd.provenance || bd.citation || "JPL/IAU";
  const unc = prettyToken(bd.uncertainty || "WELL_DETERMINED").toUpperCase();
  const retro = incDeg > 90 ? " RETRO" : "";
  return `MOON ${bd.name}${desig} · ${mcls}${retro} · R ${(Number(bd.radius_m || 0) / 1000).toFixed(1)} km · r ${distKm.toFixed(0)} km (e=${ecc.toFixed(3)}, i=${incDeg.toFixed(1)}°) · T ${periodD.toFixed(2)} d · Source: ${prov} · Data: ${unc}`;
}

function bodySolPos2d(bodyId, simS) {
  let x = 0;
  let y = 0;
  let cur = bodyId;
  for (let i = 0; i < 8 && cur && cur !== "sol" && catalogueBodies[cur]; i += 1) {
    const bd = catalogueBodies[cur];
    const pid = bd.parent_id;
    if (!pid) break;
    const pmu = Number(catalogueBodies[pid]?.gm_m3_s2 || 0);
    if (pmu > 0) {
      const [dx, dy] = stationOrbitPos2d(bd, pmu, simS);
      x += dx;
      y += dy;
    }
    cur = pid;
  }
  return [x, y];
}

function solProjPx(rx, ry, cx, cy, radPx, maxAu = 42.0) {
  const auM = 149597870700.0;
  const mag = Math.hypot(rx, ry);
  if (mag <= 1e-3) return [cx, cy];
  const frac = Math.pow(Math.min(maxAu, mag / auM) / maxAu, 0.42);
  const px = cx + (rx / mag) * frac * radPx;
  const py = cy - (ry / mag) * frac * radPx;
  return [px, py];
}

function framePrimaryBodyId(frameStr) {
  const parts = String(frameStr || "BCI:ceres").split(":");
  return parts.length >= 2 && parts[1] ? parts[1] : "ceres";
}

function solveKeplerElliptic(meanAnom, ecc) {
  let m = meanAnom % (2 * Math.PI);
  if (m > Math.PI) m -= 2 * Math.PI;
  if (m < -Math.PI) m += 2 * Math.PI;
  if (ecc < 1e-12 || Math.abs(m) < 1e-12) return m;
  let E = m + ecc * Math.sin(m) + 0.5 * ecc * ecc * Math.sin(2 * m);
  for (let i = 0; i < 16; i += 1) {
    const f = E - ecc * Math.sin(E) - m;
    const fp = 1 - ecc * Math.cos(E);
    const step = f / Math.max(1e-9, fp);
    E -= step;
    if (Math.abs(step) < 1e-10) break;
  }
  return E;
}

function stationOrbitPos2d(st, mu, simS) {
  const el = st?.elements || {};
  const aM = Number(el.a_m || 0);
  if (aM <= 0 || mu <= 0) return [0, 0];
  const ecc = Math.max(0, Math.min(0.99, Number(el.e || 0)));
  const inc = Number(el.i_rad || 0);
  const raan = Number(el.raan_rad || 0);
  const argp = Number(el.argp_rad || 0);
  const m0 = Number(el.m0_rad || 0);
  const epS = Number(el.epoch_ns || 0) / 1e9;
  const n = Math.sqrt(mu / (aM ** 3));
  const m = m0 + n * (simS - epS);
  const E = solveKeplerElliptic(m, ecc);
  const xp = aM * (Math.cos(E) - ecc);
  const yp = aM * Math.sqrt(Math.max(0, 1 - ecc * ecc)) * Math.sin(E);
  const cO = Math.cos(raan);
  const sO = Math.sin(raan);
  const co = Math.cos(argp);
  const so = Math.sin(argp);
  const ci = Math.cos(inc);
  const p1 = cO * co - sO * so * ci;
  const p2 = sO * co + cO * so * ci;
  const q1 = -cO * so - sO * co * ci;
  const q2 = -sO * so + cO * co * ci;
  return [p1 * xp + q1 * yp, p2 * xp + q2 * yp];
}

function resolveStationPose2d(st, mu, simS) {
  const srvPose = latestState?.station_poses?.[st.station_id]?.position_m;
  if (Array.isArray(srvPose) && srvPose.length >= 2) {
    return [Number(srvPose[0]), Number(srvPose[1]), true];
  }
  const [kx, ky] = stationOrbitPos2d(st, mu, simS);
  return [kx, ky, false];
}

async function ensureCatalogueLoaded(expectedHash, signal) {
  if (!expectedHash) return;
  if (catalogueLoaded && catalogueHash === expectedHash) return;
  const bodies = {};
  const stations = {};
  let page = 0;
  let ver = "";
  let resHash = expectedHash;
  while (page < 256) {
    const res = await api(`/api/v2/catalogue/bodies?page=${page}`, { signal });
    if (res.aborted || res.status !== 200 || !res.data) return;
    ver = String(res.data.version || ver);
    resHash = String(res.data.catalogue_hash || resHash);
    for (const item of (res.data.items || [])) {
      if (item.item_kind === "BODY" && item.body_id) {
        bodies[item.body_id] = item;
      } else if (item.item_kind === "STATION" && item.station_id) {
        stations[item.station_id] = item;
      }
    }
    if (!res.data.has_more) break;
    page += 1;
  }
  catalogueBodies = bodies;
  catalogueStations = stations;
  catalogueVersion = ver;
  catalogueHash = resHash;
  catalogueLoaded = true;
  lastDestListSig = "";
  syncDestinationSelectors();
}

const $ = (id) => document.getElementById(id);

function mkEl(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "className") node.className = v;
    else if (k === "textContent") node.textContent = v;
    else if (k === "style") node.setAttribute("style", v);
    else if (k === "onClick") node.addEventListener("click", v);
    else if (typeof v === "boolean") {
      if (k in node) node[k] = v;
      else if (v) node.setAttribute(k, "");
    }
    else node.setAttribute(k, v);
  }
  for (const ch of children) {
    node.append(typeof ch === "string" ? document.createTextNode(ch) : ch);
  }
  return node;
}

function showAuthBanner(title, text, { isError = false, visible = true } = {}) {
  const box = $("puAuthAlert");
  if (!box) return;
  box.hidden = !visible;
  box.className = isError ? "pu-auth-alert" : "pu-auth-alert info";
  $("puAuthAlertTitle").textContent = title;
  $("puAuthAlertText").textContent = text;
  $("puTokenInput").setAttribute("aria-invalid", isError ? "true" : "false");
}

function outdatedServerWarning(uniData) {
  if (!uniData || typeof uniData !== "object") return "";
  const caps = uniData.server_capabilities;
  const rates = Array.isArray(caps?.allowed_rates) ? caps.allowed_rates.map(Number) : [];
  if (!caps || !caps.refit_drive || !caps.epstein_torch || !rates.some((r) => r >= 64)) {
    return "Your running Persistent Universe server is from an older build. Restart it (Ctrl+C -> make universe-serve) to enable Longburn drive refit, 16x/64x/256x clock speeds, and live multi-ship spawn.";
  }
  return "";
}

function setStatusMsg(msg, isError = false) {
  const el = $("puAdminMsg");
  if (!el) return;
  el.textContent = msg;
  el.style.color = isError ? "#ff8066" : "#62f5a8";
}

let customWipeCataloguesLoaded = false;

async function syncCustomWipeCatalogues() {
  const sel = $("puWipeCatSelect");
  if (!sel || customWipeCataloguesLoaded) return;
  customWipeCataloguesLoaded = true;
  try {
    const res = await api("/api/v2/creator/catalogue", { useAdmin: true });
    if (res.status !== 200 || !res.data?.catalogues) return;
    const existing = new Set(Array.from(sel.options).map((o) => o.value));
    for (const [cid, info] of Object.entries(res.data.catalogues)) {
      if (info?.is_stock || existing.has(cid)) continue;
      const opt = document.createElement("option");
      opt.value = cid;
      opt.textContent = `[CUSTOM] ${info.title || cid} (${info.station_count ?? 0} stn)`;
      sel.appendChild(opt);
      existing.add(cid);
    }
  } catch (_e) {}
}

function refreshAdminCapPill() {
  const pill = $("puAdminCapPill");
  if (!pill) return;
  const hasAdm = Boolean(adminToken || latestUniverse?.principal?.role === "ADMIN");
  pill.textContent = hasAdm ? "ADMIN READY" : "CAPTAIN ONLY";
  pill.className = `pill mono ${hasAdm ? "green" : "muted"}`;
  const cpSel = $("puCareerProfileSelect");
  const cpNote = $("puCareerProfileNote");
  const cp = latestUniverse?.career_profile || null;
  if (cpSel) {
    if (cp?.profile_id) cpSel.value = String(cp.profile_id).toUpperCase();
    cpSel.disabled = !hasAdm;
  }
  if (cpNote && cp) {
    cpNote.textContent = `${cp.label || cp.profile_id} · Windows x${Number(cp.window_mult || 1).toFixed(2)} · Cooldowns x${Number(cp.cooldown_mult || 1).toFixed(2)}`;
  }
  if (cp?.default_coaching && !freightCoachingManualOverride && $("puFreightCoaching")) {
    $("puFreightCoaching").value = String(cp.default_coaching);
  }
  const mEl = $("puAdminMetricsReadout");
  if (mEl && !hasAdm) mEl.hidden = true;
  const wipeBox = $("puAdminWipeBox");
  if (wipeBox) {
    const isAdminSession = latestUniverse?.principal?.role === "ADMIN";
    wipeBox.hidden = !isAdminSession;
    if (isAdminSession && $("puWipeCatSelect")) {
      syncCustomWipeCatalogues();
      if (catalogueVersion) {
        const sel = $("puWipeCatSelect");
        const hasExact = Array.from(sel.options).some((o) => o.value === catalogueVersion);
        if (hasExact) {
          sel.value = catalogueVersion;
        } else {
          sel.value = catalogueVersion.includes("sol") && !catalogueVersion.includes("ceres") ? "sol" : "ceres";
        }
      }
    }
  }
}

function renderAdminMetrics(m) {
  const el = $("puAdminMetricsReadout");
  if (!el) return;
  if (!m) {
    el.hidden = true;
    return;
  }
  const st = m.storage || {};
  const dbMb = (Number(st.db_bytes || 0) / 1048576).toFixed(2);
  const walMb = (Number(st.wal_bytes || 0) / 1048576).toFixed(2);
  const ws = Number(m.sessions?.ws_connected || 0);
  const ledOk = m.ledger?.ok ? "LEDGER OK" : "LEDGER ALERT";
  const al = Array.isArray(m.alerts) ? m.alerts : [];
  el.textContent = `OPS: DB ${dbMb} MiB · WAL ${walMb} MiB · WS ${ws} · ${ledOk} · ALERTS ${al.length}${al.length ? ` (${al.join(",")})` : ""}`;
  el.style.color = (al.length || !m.ledger?.ok) ? "#ff9e64" : "#9ab6d1";
  el.hidden = false;
}

function renderRoleButtons() {
  const bar = $("puRoleBar");
  if (!bar) return;
  const keys = Object.keys(savedRoles || {}).filter((k) => savedRoles[k]?.token);
  if (!keys.length) {
    bar.hidden = true;
    bar.replaceChildren();
    return;
  }
  bar.hidden = false;
  bar.replaceChildren(...keys.map((roleKey) => {
    const acc = savedRoles[roleKey];
    const isActive = token && acc.token === token;
    return mkEl("button", {
      type: "button",
      className: `btn ${isActive ? "active-rate" : ""}`,
      textContent: roleKey.toUpperCase(),
      onClick: async () => {
        token = acc.token;
        adminToken = roleKey === "admin" ? acc.token : "";
        activeShipId = "";
        authRejected = false;
        saveStorage(STORAGE_TOKEN_KEY, token);
        saveStorage(STORAGE_ADMIN_KEY, adminToken);
        $("puTokenInput").value = token;
        $("puSignOutBtn").hidden = false;
        renderRoleButtons();
        refreshAdminCapPill();
        setStatusMsg(`Switched to ${roleKey.toUpperCase()} (${acc.account_id || roleKey})`);
        await startSession();
      },
    });
  }));
}

if (token) {
  $("puTokenInput").value = token;
  $("puSignOutBtn").hidden = false;
}
renderRoleButtons();
refreshAdminCapPill();

async function api(path, { method = "GET", body = null, useAdmin = false, signal = undefined, timeoutMs = 8000 } = {}) {
  const headers = {};
  const tok = useAdmin && adminToken ? adminToken : token;
  if (tok) headers["Authorization"] = `Bearer ${tok}`;
  if (body !== null) headers["Content-Type"] = "application/json";
  let timerId = null;
  let internalCtrl = null;
  let useSignal = signal;
  let timedOut = false;
  if (!signal && timeoutMs > 0) {
    internalCtrl = new AbortController();
    useSignal = internalCtrl.signal;
    timerId = setTimeout(() => {
      timedOut = true;
      try { internalCtrl.abort("timeout"); } catch (_e) {}
    }, timeoutMs);
  }
  try {
    const resp = await fetch(path, { method, headers, signal: useSignal, body: body !== null ? JSON.stringify(body) : undefined });
    const data = await resp.json().catch(() => ({}));
    return { status: resp.status, data };
  } catch (err) {
    if (timedOut) {
      return { status: 0, timeout: true, data: { error: "network_timeout", message: "Request timed out — check ZeroTier/network link." } };
    }
    if (err?.name === "AbortError") {
      return { status: 0, aborted: true, data: {} };
    }
    return { status: 0, data: { error: "network_error", message: String(err?.message || err) } };
  } finally {
    if (timerId !== null) clearTimeout(timerId);
  }
}

async function runGuardedBtn(btn, fn, { timeoutMs = 10000 } = {}) {
  if (!btn) return await fn();
  if (btn.dataset.puBusy === "1") return undefined;
  btn.disabled = true;
  btn.dataset.puBusy = "1";
  btn.dataset.puBusySince = String(Date.now());
  btn.dataset.puBusyTimeout = String(Math.max(2000, Number(timeoutMs || 10000)));
  try {
    return await fn();
  } finally {
    delete btn.dataset.puBusy;
    delete btn.dataset.puBusySince;
    delete btn.dataset.puBusyTimeout;
    btn.disabled = false;
    try { renderState(); } catch (_e) {}
    try { renderBridgeControls(); } catch (_e) {}
  }
}

function sweepStaleBusyButtons() {
  const now = Date.now();
  document.querySelectorAll("[data-pu-busy='1']").forEach((el) => {
    const since = Number(el.dataset.puBusySince || 0);
    const maxMs = Math.max(2000, Number(el.dataset.puBusyTimeout || 10000));
    if (since > 0 && (now - since) > maxMs) {
      delete el.dataset.puBusy;
      delete el.dataset.puBusySince;
      delete el.dataset.puBusyTimeout;
      el.disabled = false;
    }
  });
}

function fmtTime(s) {
  const n = Math.max(0, Number(s || 0));
  const h = Math.floor(n / 3600);
  const m = Math.floor((n % 3600) / 60);
  const sec = Math.floor(n % 60);
  return h > 0 ? `${h}h ${m}m ${sec}s` : `${m}m ${sec}s`;
}

function phaseProgressPct(phase, status, explicitPct = null) {
  if (explicitPct != null && Number.isFinite(Number(explicitPct))) {
    return Math.max(0, Math.min(100, Number(explicitPct)));
  }
  const st = String(status || "").toUpperCase();
  if (st === "COMPLETED") return 100;
  switch (String(phase || "").toUpperCase()) {
    case "UNDOCK":
    case "ALIGN":
    case "BURN_1":
    case "DEPART":
    case "DEPART_BURN":
      return 22;
    case "COAST":
    case "TRANSIT":
      return 55;
    case "INSERT":
    case "BURN_2":
    case "ARRIVE":
    case "INSERT_BURN":
      return 80;
    case "RENDEZVOUS":
    case "DOCK":
    case "FINAL_APPROACH":
      return 92;
    case "DOCKED":
    case "COMPLETE":
    case "COMPLETED":
      return 100;
    default:
      return 0;
  }
}

let activeConfirmCleanup = null;

function confirmDestructiveAction(title, message, { safeLabel = "Keep current state", confirmLabel = "Confirm" } = {}) {
  const dlg = $("puConfirmDialog");
  if (!dlg || typeof dlg.showModal !== "function") {
    return Promise.resolve(true);
  }
  if (typeof activeConfirmCleanup === "function") {
    activeConfirmCleanup();
  }
  $("puConfirmTitle").textContent = title;
  $("puConfirmMsg").textContent = message;
  const cancelBtn = $("puConfirmCancelBtn");
  const okBtn = $("puConfirmOkBtn");
  if (cancelBtn) cancelBtn.textContent = safeLabel;
  if (okBtn) okBtn.textContent = confirmLabel;
  const form = dlg.querySelector("form[method='dialog']");
  return new Promise((resolve) => {
    let settled = false;
    const finish = (ok) => {
      if (settled) return;
      settled = true;
      form?.removeEventListener("submit", onSubmit);
      dlg.removeEventListener("cancel", onCancel);
      dlg.removeEventListener("close", onClose);
      if (activeConfirmCleanup === cleanup) activeConfirmCleanup = null;
      resolve(Boolean(ok));
    };
    const cleanup = () => finish(false);
    const onSubmit = (ev) => {
      const val = ev?.submitter?.value ?? dlg.returnValue;
      finish(val === "confirm");
    };
    const onCancel = () => {
      finish(false);
    };
    const onClose = () => {
      // Ignore stale queued close events if a newer showModal() already reopened the dialog
      if (dlg.open) return;
      const ok = dlg.returnValue === "confirm";
      dlg.returnValue = "";
      finish(ok);
    };
    activeConfirmCleanup = cleanup;
    form?.addEventListener("submit", onSubmit);
    dlg.addEventListener("cancel", onCancel);
    dlg.addEventListener("close", onClose);
    if (dlg.open) dlg.close("");
    dlg.returnValue = "";
    dlg.showModal();
  });
}

function setupCanvasHiDpi(canvas) {
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const rect = canvas.getBoundingClientRect();
  const cssW = Math.max(320, Math.round(rect.width || 760));
  const cssH = Math.max(280, Math.round(rect.height || 430));
  const targetW = Math.round(cssW * dpr);
  const targetH = Math.round(cssH * dpr);
  if (canvas.width !== targetW || canvas.height !== targetH) {
    canvas.width = targetW;
    canvas.height = targetH;
  }
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  return { ctx, W: cssW, H: cssH };
}

function prettyToken(raw) {
  let s = String(raw ?? "").trim();
  if (!s) return "";
  let low = s.toLowerCase();
  if (low.endsWith("_kg")) {
    s = s.slice(0, -3);
    low = s.toLowerCase();
  }
  for (const pref of ["wallet_player_", "wallet_", "acct_", "acc_"]) {
    if (low.startsWith(pref) && s.length > pref.length) {
      s = s.slice(pref.length);
      low = s.toLowerCase();
      break;
    }
  }
  const overrides = {
    coast_numeric: "Coasting",
    coast_analytic: "Coasting",
    powered: "Powered Burn",
    intra_soi: "Local Orbit",
    burn_1: "Departure Burn",
    burn_2: "Insertion Burn",
    final_approach: "Final Approach",
    in_progress: "In Progress",
    loss_replacement: "Loss Replacement",
    sol_icrf: "Sol Inertial",
    brachistochrone: "Flip-and-burn",
    epstein_torch: "Longburn drive",
    fusion_torch: "D-He3 Torch",
    ceres_courier_ntr: "Dawn NTR",
    tycho_union: "Belt Yard Union",
    tycho_dock: "Wick Yard Dock",
    tycho_south_collar: "Wick Yard South Collar",
  };
  if (overrides[low]) return overrides[low];
  const acronyms = new Set(["rcs", "pdc", "o2", "npc", "au", "l4", "l5", "sol", "hq", "soi"]);
  return s
    .replace(/-/g, "_")
    .split("_")
    .filter(Boolean)
    .map((p) => {
      const pl = p.toLowerCase();
      if (acronyms.has(pl)) return p.toUpperCase();
      if (/^\d+$/.test(p)) return p;
      return p.charAt(0).toUpperCase() + p.slice(1).toLowerCase();
    })
    .join(" ");
}

function sanitizeDisplayName(raw) {
  return String(raw || "")
    .replaceAll("Tycho-Hygiea", "Wick-Hygiea")
    .replaceAll("Tycho Station", "Wick Yard")
    .replaceAll("Tycho Union", "Belt Yard Union")
    .replaceAll("Epstein", "Longburn");
}

function stationLabel(stationId) {
  const sid = String(stationId || "").trim();
  if (!sid) return "";
  if (sid === "tycho_station") return "Wick Yard";
  if (sid === "hygiea_shipyard") return "Wick-Hygiea Shipyard";
  const st = catalogueStations[sid];
  if (st?.name) {
    return sanitizeDisplayName(st.name);
  }
  return prettyToken(sid);
}

function frameLabel(frameId, includeTech = false) {
  const f = String(frameId || "").trim();
  if (!f) return "Local Orbit";
  if (f.toUpperCase() === "SOL_ICRF") return includeTech ? "Sol Inertial (SOL_ICRF)" : "Deep Sol Transit";
  if (f.startsWith("BCI:")) {
    const bid = f.slice(4);
    const bname = catalogueBodies[bid]?.name || prettyToken(bid);
    return includeTech ? `${bname} Orbit (BCI:${bid})` : `${bname} Local Orbit`;
  }
  return prettyToken(f);
}

function effectiveClockRate(clk) {
  const c = clk || latestState?.clock || latestUniverse?.clock || {};
  const num = Number(c.rate?.num ?? c.rate_num ?? 1);
  const den = Math.max(1, Number(c.rate?.den ?? c.rate_den ?? 1));
  const paused = Boolean(c.paused) || num === 0;
  return { paused, rateNum: paused ? 0 : num, effRate: paused ? 0 : num / den };
}

function fmtEtaWithRate(etaSimS, clk, planStatus) {
  if (etaSimS == null) return "";
  const simTxt = fmtTime(etaSimS);
  if (String(planStatus || "").toUpperCase() === "HOLDING") {
    return ` · ETA Held (${simTxt} sim)`;
  }
  const { paused, rateNum, effRate } = effectiveClockRate(clk);
  if (paused || effRate <= 0) {
    return ` · ETA Paused (${simTxt} sim)`;
  }
  if (Math.abs(effRate - 1) < 0.01) {
    return ` · ETA ${simTxt}`;
  }
  return ` · ETA ${fmtTime(etaSimS / effRate)} real (${simTxt} sim @ ${rateNum}x)`;
}

function syncBerthOptions(preferredBerth = "") {
  const destSel = $("puDestSelect");
  const berthSel = $("puBerthSelect");
  if (!destSel || !berthSel) return;
  const st = catalogueStations[destSel.value];
  const ports = Array.isArray(st?.ports) ? st.ports : [];
  const prev = preferredBerth || berthSel.value;
  berthSel.replaceChildren(
    ...ports.map((p) => mkEl("option", { value: p.berth_id, textContent: prettyToken(p.berth_id) }))
  );
  if (prev && ports.some((p) => p.berth_id === prev)) {
    berthSel.value = prev;
  } else if (ports.length) {
    berthSel.value = ports[0].berth_id;
  }
  berthSel.disabled = ports.length === 0;
}

function updateCrossBodyNoticeAndReadout() {
  const destSel = $("puDestSelect");
  const berthSel = $("puBerthSelect");
  const notice = $("puCrossBodyNotice");
  const planBtn = $("puPlanBtn");
  const readout = $("puDestPoseReadout");
  if (!destSel) return;
  const st = catalogueStations[destSel.value];
  const shipBody = framePrimaryBodyId(latestState?.orbital_state?.frame_id || latestState?.frame?.id || "BCI:ceres");
  const crossBody = Boolean(st && st.parent_body_id !== shipBody);
  if (notice) {
    if (crossBody) {
      const mode = $("puArrivalModeSelect")?.value || "DOCK";
      const cs = latestState?.comms_summary;
      const ltTxt = cs?.one_way_delay_s != null && cs?.target_id === st.station_id
        ? ` · 1-way LT ${Number(cs.one_way_delay_s).toFixed(1)}s`
        : "";
      notice.hidden = false;
      notice.textContent = `INTERPLANETARY (${mode}): ${shipBody.toUpperCase()} → ${sanitizeDisplayName(st.name)} (${String(st.parent_body_id || "").toUpperCase()})${ltTxt}`;
    } else {
      notice.hidden = true;
      notice.textContent = "";
    }
  }
  if (planBtn) {
    planBtn.disabled = !st;
  }
  if (readout) {
    if (!st) {
      readout.textContent = catalogueLoaded ? "" : "Loading paged celestial catalogue…";
    } else {
      const pBody = catalogueBodies[st.parent_body_id] || {};
      const mu = Number(pBody.gm_m3_s2 || 0);
      const simS = Number(latestState?.clock?.sim_time_ns || latestUniverse?.clock?.sim_time_ns || 0) / 1e9;
      const [px, py, isSrv] = resolveStationPose2d(st, mu, simS);
      const berth = berthSel?.value || (st.ports?.[0]?.berth_id || "");
      const aKm = Number(st.elements?.a_m || 0) / 1000;
      const rKm = Math.hypot(px, py) / 1000;
      const srvPort = latestState?.station_poses?.[st.station_id]?.ports?.[berth];
      const portTxt = Array.isArray(srvPort) ? ` · Port [${(srvPort[0] / 1000).toFixed(2)}, ${(srvPort[1] / 1000).toFixed(2)}] km` : "";
      readout.textContent =
        `TARGET ${stationLabel(st.station_id)} (${prettyToken(berth)}) · ${prettyToken(st.parent_body_id)} · a=${aKm.toFixed(1)} km · Pos ${rKm.toFixed(2)} km ` +
        `(${(px / 1000).toFixed(2)}, ${(py / 1000).toFixed(2)} km${isSrv ? " [SERVER POSE]" : ""})${portTxt}`;
    }
  }
  renderStationServicesSummary();
}

function renderStationServicesSummary() {
  const box = $("puStationStock");
  if (!box) return;
  const dockSt = latestState?.orbital_state?.docked_station_id || "";
  const destId = $("puDestSelect")?.value || "";
  const berthId = $("puBerthSelect")?.value || "";
  const dockSvc = dockSt ? stationServicesById[dockSt] : null;
  const destSvc = destId ? stationServicesById[destId] : null;
  const projectNotice = $("puStationProjects");
  if (projectNotice) {
    const projects = new Map();
    for (const svc of [destSvc, dockSvc]) {
      for (const project of svc?.station_projects || []) projects.set(project.project_id, project);
    }
    const notice = Array.from(projects.values(), ({ title, summary }) => `${title} — ${summary}`).join("\n");
    if (projectNotice.textContent !== notice) projectNotice.textContent = notice;
    projectNotice.hidden = !notice;
  }
  const hubBox = $("puHubBulletin");
  if (hubBox) {
    const focusSvc = (dockSvc?.hub_bulletin?.ok ? dockSvc : (destSvc?.hub_bulletin?.ok ? destSvc : null));
    const hub = focusSvc?.hub_bulletin;
    hubBox.hidden = !hub;
    if (hub) {
      const tr = hub.traffic || {};
      const accent = hub.visual_profile?.accent_hex || "#8de4dd";
      hubBox.style.borderColor = hub.shortage_alert ? "rgba(255, 130, 102, 0.72)" : accent;
      const nodes = [
        mkEl("h4", {
          textContent: `${sanitizeDisplayName(hub.station_name)} · ${sanitizeDisplayName(hub.hub_name)} · Traffic ${tr.traffic_level || "QUIET"} (${tr.docked_count || 0} docked, ${tr.inbound_count || 0} inbound)`,
          style: `color:${hub.shortage_alert ? "#ff9e80" : accent};`,
        }),
        mkEl("p", { textContent: hub.character_greeting || hub.tagline || "" }),
      ];
      const news = Array.isArray(hub.news_items) ? hub.news_items.slice(0, 3) : [];
      if (news.length) {
        const ul = mkEl("ul");
        for (const item of news) {
          ul.appendChild(mkEl("li", { textContent: `[${item.kind}] ${item.headline} ${item.detail}` }));
        }
        nodes.push(ul);
      }
      hubBox.replaceChildren(...nodes);
    }
  }
  const parts = [];
  if (dockSt) {
    if (dockSvc?.stock) {
      const s = dockSvc.stock;
      const roleTxt = dockSvc.economic_role ? ` [${dockSvc.economic_role}]` : "";
      const haltedSvc = dockSvc.industry_status?.halted_services || [];
      const blockedIn = dockSvc.industry_status?.blocked_inputs || [];
      const warnBits = [];
      if (haltedSvc.length) warnBits.push(`Services halted: ${haltedSvc.map((x) => prettyToken(x)).join(", ")}`);
      if (blockedIn.length) warnBits.push(`Production waiting on: ${blockedIn.map((x) => prettyToken(x)).join(", ")}`);
      const warnTxt = warnBits.length ? ` · ${warnBits.join(" · ")}` : "";
      parts.push(`DOCKED ${stationLabel(dockSt)}${roleTxt}: Fuel ${Number(s.main_fuel_kg || 0).toFixed(1)} kg · RCS ${Number(s.rcs_fuel_kg || 0).toFixed(1)} kg · Parts ${Number(s.repair_units || 0).toFixed(1)}${warnTxt}`);
    } else {
      parts.push(`DOCKED ${stationLabel(dockSt)}: loading services…`);
    }
  }
  if (destId && destId !== dockSt) {
    if (destSvc?.stock) {
      const ds = destSvc.stock;
      const dRole = destSvc.economic_role ? ` [${destSvc.economic_role}]` : "";
      const dBlocked = destSvc.industry_status?.blocked_inputs || [];
      const dWarn = dBlocked.length ? ` · Waiting on ${dBlocked.map((x) => prettyToken(x)).join(", ")}` : "";
      parts.push(`SELECTED ${stationLabel(destId)} (${prettyToken(berthId)})${dRole}: Fuel ${Number(ds.main_fuel_kg || 0).toFixed(1)} kg · RCS ${Number(ds.rcs_fuel_kg || 0).toFixed(1)} kg · Parts ${Number(ds.repair_units || 0).toFixed(1)}${dWarn}`);
    } else if (catalogueLoaded) {
      parts.push(`SELECTED ${stationLabel(destId)} (${prettyToken(berthId)}): fetching station services…`);
    }
  }
  if (!parts.length) {
    box.textContent = "In orbit — select a station from the catalogue to inspect finite service stocks; dock to refuel or repair.";
  } else {
    box.textContent = parts.join("  |  ");
  }
}

async function fetchServicesForStation(stationId, signal) {
  if (!stationId || !token) return;
  const res = await api(`/api/v2/stations/${encodeURIComponent(stationId)}/services`, { signal });
  if (res.aborted) return;
  if (res.status === 200 && res.data?.stock) {
    stationServicesById[stationId] = res.data;
    renderStationServicesSummary();
  }
}

async function fetchMarketForStation(stationId, signal) {
  if (!stationId || !token) return;
  const res = await api(`/api/v2/stations/${encodeURIComponent(stationId)}/market`, { signal });
  if (res.aborted) return;
  if (res.status === 200 && res.data?.ok) {
    stationMarketById[stationId] = res.data;
    renderTradeSummary();
  }
}

function stationParentBody(stationId) {
  return String(catalogueStations[stationId]?.parent_body_id || "").toLowerCase();
}

function setContractScope(scope) {
  contractScope = scope === "all" ? "all" : "local";
  const localBtn = $("puContractScopeLocalBtn");
  const allBtn = $("puContractScopeAllBtn");
  if (localBtn) {
    const active = contractScope === "local";
    localBtn.classList.toggle("active", active);
    localBtn.setAttribute("aria-pressed", active ? "true" : "false");
  }
  if (allBtn) {
    const active = contractScope === "all";
    allBtn.classList.toggle("active", active);
    allBtn.setAttribute("aria-pressed", active ? "true" : "false");
  }
  lastContractsSig = "";
}

function isContractMine(c, myShip) {
  return Boolean(c && myShip && c.assigned_ship_id === myShip && ["RESERVED", "ACCEPTED", "IN_PROGRESS"].includes(c.status));
}

function isContractLocalToBody(c, shipBody) {
  if (!c || !shipBody) return true;
  const srcBody = stationParentBody(c.source_station_id);
  const dstBody = stationParentBody(c.dest_station_id);
  if (!srcBody && !dstBody) return true;
  return srcBody === shipBody || dstBody === shipBody;
}

function filterAndSortContracts(contracts, { myShip, shipBody, dockSt }) {
  const list = Array.isArray(contracts) ? contracts.slice() : [];
  const localMatches = list.filter((c) => isContractMine(c, myShip) || isContractLocalToBody(c, shipBody));
  const useAll = contractScope === "all" || localMatches.length === 0;
  const visible = useAll ? list : localMatches;
  const rank = (c) => {
    if (isContractMine(c, myShip)) return 0;
    if (dockSt && c.source_station_id === dockSt) return 1;
    if (stationParentBody(c.source_station_id) === shipBody) return 2;
    if (stationParentBody(c.dest_station_id) === shipBody) return 3;
    return 4;
  };
  visible.sort((a, b) => rank(a) - rank(b));
  return { visible, localCount: localMatches.length, totalCount: list.length, showingFallbackAll: contractScope === "local" && localMatches.length === 0 && list.length > 0 };
}

function plotCourseToStation(stationId, berthId, noteText) {
  const destSel = $("puDestSelect");
  if (!destSel || !stationId || !catalogueStations[stationId]) {
    setStatusMsg("Destination station is not available in the current map catalogue.", true);
    return false;
  }
  destSel.value = stationId;
  syncBerthOptions(berthId || "");
  updateCrossBodyNoticeAndReadout();
  applyPuViewMode("split");
  drawCeresMap();
  setStatusMsg(noteText || `Course set to ${stationLabel(stationId)} (${prettyToken(berthId || "berth_alpha")}).`);
  destSel.scrollIntoView({ behavior: "smooth", block: "nearest" });
  return true;
}

function renderReturnFreight(shipId, dockStationId, hasActiveContract) {
  const row = $("puMissionReturn");
  const btn = $("puMissionReturnBtn");
  const nowNs = Number(latestState?.clock?.sim_time_ns || 0);
  const directOffers = new Set();
  if (dockStationId && !hasActiveContract) {
    for (const contract of latestContracts) {
      if (contract.assigned_ship_id !== shipId || contract.status !== "COMPLETED" ||
          contract.dest_station_id !== dockStationId) continue;
      for (const offer of contract.card?.return_loads || []) {
        if (offer.direct_backhaul) directOffers.add(offer.contract_id);
      }
    }
  }
  const offer = latestContracts.find((c) =>
    directOffers.has(c.contract_id) && c.status === "OFFERED" && Number(c.deadline_ns) > nowNs);
  row.hidden = !offer;
  btn.disabled = !offer || acceptingFreight;
  btn.dataset.contractId = offer?.contract_id || "";
  if (offer) {
    const mass = offer.card?.cargo?.quantity_kg ?? offer.mass_kg;
    const cargo = offer.card?.cargo?.commodity_name || prettyToken(offer.commodity_id);
    const reward = Number(offer.reward_cr).toLocaleString("en", { maximumFractionDigits: 2 });
    $("puMissionReturnText").textContent =
      `Return load to ${stationLabel(offer.dest_station_id)} · ${mass} kg ${cargo} · ${reward} Cr gross`;
  }
}

function renderCeresCareer() {
  const panel = $("puCeresCareer");
  if (!panel) return;
  const opener = latestCareerOpener;
  const guide = opener?.ship_id === activeShipId && !opener.dismissed ? opener.career_guide : null;
  panel.hidden = !guide?.message;
  if (panel.hidden) return;
  $("puCeresCareerMessage").textContent = guide.message;
  const actions = $("puCeresCareerActions");
  const offers = guide.offers || [];
  const signature = JSON.stringify([activeShipId, offers]);
  if (actions.dataset.signature === signature) return;
  actions.dataset.signature = signature;
  actions.replaceChildren(...offers.map((offer) => {
    const button = mkEl("button", {
      type: "button", className: "btn teal", textContent: offer.label, "data-career-offer": offer.kind,
    });
    button.addEventListener("click", () => runGuardedBtn(button, async () => {
      if (actions.dataset.signature !== signature || opener.ship_id !== activeShipId) return;
      if (offer.kind === "freight") {
        await acceptFreightContract(offer.id);
      } else if (offer.kind === "passengers") {
        await sendPassengerAction({action: "accept", manifest_id: offer.id, expected_revision: offer.revision}, "PASSENGER ROTATION ACCEPTED");
      } else if (offer.kind === "refuel") {
        await requestStationService("refuel_main", offer.amount_kg);
      } else if (offer.kind === "return_freight") {
        await submitTradeAction("return_closed_freight", {contract_id: offer.id});
      } else if (offer.kind === "services") {
        const drydock = $("puDrydockDetails");
        if (drydock) {
          applyPuUiMode("advanced");
          applyPuDeckFilter("industry");
          drydock.open = true;
          drydock.scrollIntoView({behavior: "smooth", block: "nearest"});
        }
        return;
      }
      await refreshAll({forceState: true, includeSecondary: true});
    }));
    return button;
  }));
}

function renderCivilianJourney() {
  const card = $("puJourneyCard");
  if (!card) return;
  const story = latestStoryArcs?.ship_id === activeShipId ? latestStoryArcs : null;
  const journeys = story?.journeys ?? (story?.journey ? [story.journey] : []);
  card.hidden = !journeys.length;
  const entries = journeys.map((journey) => {
    const minutes = (seconds) => Math.ceil(seconds / 60);
    const timing = [
      journey.remaining_s == null ? "" : `Next journal window · ${minutes(journey.remaining_s)} sim min`,
      journey.rescue_remaining_s == null ? "" : `Rescue grant · ${minutes(journey.rescue_remaining_s)} sim min`,
      journey.freight_status ? `Yard freight · ${prettyToken(journey.freight_status)}` : "",
    ].filter(Boolean).join("   ·   ");
    return {journey, timing};
  });
  const signature = JSON.stringify(entries.map(({journey, timing}) => [
    journey.arc_id, journey.title, journey.task, journey.note, timing, journey.can_start,
    journey.can_resume, journey.start_label, journey.action,
  ]));
  if (card.dataset.signature === signature) return;
  card.dataset.signature = signature;
  card.replaceChildren(...entries.map(({journey, timing}) => renderJourneyEntry(journey, timing)));
}

function renderJourneyEntry(journey, timing) {
  const content = [mkEl("strong", {textContent: journey.title})];
  for (const value of [journey.task, journey.note, timing]) {
    if (value) content.push(mkEl("div", {textContent: value}));
  }
  if (journey.can_start || journey.can_resume) {
    const button = mkEl("button", {
      type: "button", className: "btn teal",
      textContent: journey.can_resume ? "Resume journey" : (journey.start_label || "Open dispatch"),
    });
    button.addEventListener("click", () => runGuardedBtn(button, async () => {
      const res = await api(`/api/v2/story-arcs/${encodeURIComponent(journey.arc_id)}/start`, {
        method: "POST", body: {ship_id: activeShipId},
      });
      if (!res.data?.ok) {
        setStatusMsg(prettyToken(res.data?.reason || "dispatch_unavailable"), true);
        return;
      }
      latestStoryArcs = res.data;
      renderCivilianJourney();
      await refreshAll({forceState: true, includeSecondary: true});
    }));
    content.push(button);
  }
  const decks = {
    comms: ["Open Comms", "combat", "puCommsDeckDetails"],
    rescue: ["Open Sector Events", "fleet", "puCrisesDetails"],
    salvage: ["Open Salvage", "combat", "puTetherDetails"],
    freight: ["Open Freight", "industry", "puTradeBox"],
    science: ["Open Science", "industry", "puFleetOpsDetails"],
    charter: ["Open Fleet Charter", "fleet", "puCareerDetails"],
  };
  if (Object.hasOwn(decks, journey.action)) {
    const [label, deck, target] = decks[journey.action];
    content.push(mkEl("button", {type: "button", className: "btn teal", textContent: label, onClick: () => {
      applyPuUiMode("advanced");
      applyPuViewMode(["freight", "science"].includes(journey.action) ? "market" : "split");
      applyPuDeckFilter(deck);
      const section = $(target);
      if (section instanceof HTMLDetailsElement) section.open = true;
      section?.scrollIntoView({block: "start"});
    }}));
  }
  const entry = mkEl("article", {className: "pu-fleet-card"});
  entry.dataset.journeyId = journey.arc_id;
  entry.append(...content);
  return entry;
}

function renderActiveMissionCard() {
  const cardEl = $("puActiveMissionCard");
  if (!cardEl) return;
  renderCeresCareer();
  renderCivilianJourney();
  const badgeEl = $("puMissionBadge");
  const costPill = $("puMissionCostPill");
  const payPill = $("puMissionPayPill");
  const titleEl = $("puMissionTitle");
  if (titleEl) titleEl.hidden = false;
  const warnEl = $("puMissionRemoteWarn");
  const stepsEl = $("puMissionSteps");
  const primaryBtn = $("puMissionPrimaryBtn");
  const cancelBtn = $("puMissionCancelBtn");
  const crisisHint = $("puMissionCrisisHint");
  const crisisText = $("puMissionCrisisText");

  const dockSt = latestState?.orbital_state?.docked_station_id || "";
  const shipBody = framePrimaryBodyId(latestState?.orbital_state?.frame_id || latestState?.frame?.id || "BCI:ceres").toLowerCase();
  const myShip = latestState?.ship_id || activeShipId || "";
  const activeCtr = latestContracts
    .filter((c) => isContractMine(c, myShip))
    .sort((a, b) => Number(a.deadline_ns || 0) - Number(b.deadline_ns || 0))[0] || null;
  renderReturnFreight(myShip, dockSt, Boolean(activeCtr));

  const activeCrises = Array.isArray(latestCrises?.active_crises) ? latestCrises.active_crises : [];
  const topCrisis = activeCrises[0] || null;
  if (crisisHint && crisisText) {
    if (!activeCtr && topCrisis) {
      const cRew = Number(topCrisis.reward_cr || 0).toFixed(0);
      crisisText.textContent = `Nearby event: ${topCrisis.title || "Sector Event"} · ${cRew} Cr reward`;
      crisisHint.hidden = false;
    } else {
      crisisHint.hidden = true;
    }
  }

  if (!activeCtr) {
    const activePaxList = Array.isArray(latestPassengers?.active_manifests) ? latestPassengers.active_manifests : [];
    const activePax = activePaxList[0] || null;
    if (activePax) {
      const paxStatus = String(activePax.status || "ACCEPTED").toUpperCase();
      const paxOrigin = activePax.current_station_id || activePax.origin_station_id || "";
      const paxDest = activePax.dest_station_id || "";
      const paxCount = Number(activePax.pax_count || 0);
      const paxFare = Number(activePax.fare_cr || 0);
      const paxTitle = activePax.title || "Passenger Rotation";
      cardEl.dataset.missionState = "active";
      if (badgeEl) {
        badgeEl.textContent = "ACTIVE MISSION · PASSENGER ROTATION";
        badgeEl.className = "pill ok";
      }
      if (costPill) {
        costPill.textContent = `${paxCount} PAX · ${paxStatus}`;
        costPill.hidden = false;
      }
      if (payPill) {
        payPill.textContent = `+${paxFare.toFixed(0)} Cr`;
        payPill.hidden = false;
      }
      if (warnEl) warnEl.hidden = true;
      if (stepsEl) stepsEl.hidden = true;
      if (cancelBtn) { cancelBtn.hidden = true; cancelBtn.dataset.contractId = ""; }
      if (titleEl) {
        titleEl.textContent = `${paxTitle}: ${stationLabel(paxOrigin)} → ${stationLabel(paxDest)}`;
      }
      if (primaryBtn) {
        primaryBtn.disabled = false;
        primaryBtn.dataset.contractId = "";
        primaryBtn.dataset.manifestId = activePax.manifest_id || "";
        primaryBtn.dataset.manifestRev = String(activePax.revision || 0);
        if (paxStatus === "ACCEPTED" && dockSt && dockSt === paxOrigin) {
          primaryBtn.dataset.missionAction = "pax_board";
          primaryBtn.dataset.destSid = "";
          primaryBtn.textContent = `Board passengers (${paxCount})`;
        } else if (paxStatus === "ACCEPTED") {
          primaryBtn.dataset.missionAction = "pax_plot";
          primaryBtn.dataset.destSid = paxOrigin;
          primaryBtn.textContent = "Plot route to embark";
        } else if (paxStatus === "BOARDED" && dockSt && dockSt === paxDest) {
          primaryBtn.dataset.missionAction = "pax_disembark";
          primaryBtn.dataset.destSid = "";
          primaryBtn.textContent = `Disembark passengers (${formatCredits(paxFare)})`;
        } else if (latestCareerOpener?.ship_id === myShip && latestCareerOpener?.career_guide?.en_route
                   && latestState?.active_plan?.dest_station_id === paxDest) {
          primaryBtn.dataset.missionAction = "none";
          primaryBtn.textContent = "Underway to destination";
          primaryBtn.disabled = true;
        } else {
          primaryBtn.dataset.missionAction = "pax_plot";
          primaryBtn.dataset.destSid = paxDest;
          primaryBtn.textContent = "Plot route to destination";
        }
      }
      return;
    }

    // Track J: Active Phase-B Role Mission (Slingshot Race, Science Survey, Convoy Escort)
    const foSum = latestState?.fleet_ops || {};
    const actRace = latestFleetOps?.active_race || (foSum.active_race_run_id ? {
      run_id: foSum.active_race_run_id,
      circuit_id: foSum.active_race,
      circuit_title: foSum.active_race_title || foSum.active_race,
      next_gate_index: foSum.active_race_next_gate_idx || 0,
      gate_count: foSum.active_race_gate_count || 3,
      next_gate_label: foSum.active_race_next_gate_label || "Next Gate",
      next_gate_target_id: foSum.active_race_next_gate_target_id || "",
      body_id: foSum.active_race_body_id || "",
    } : null);
    if (actRace && actRace.next_gate_target_id) {
      const gIdx = Number(actRace.next_gate_index || 0);
      const gTot = Math.max(1, Number(actRace.gate_count || 3));
      const gLbl = actRace.next_gate_label || `Gate ${gIdx + 1}`;
      cardEl.dataset.missionState = "active";
      if (badgeEl) { badgeEl.textContent = "ACTIVE MISSION · SLINGSHOT RACE"; badgeEl.className = "pill ok"; }
      if (costPill) { costPill.textContent = `GATE ${gIdx + 1}/${gTot}`; costPill.hidden = false; }
      if (payPill) { payPill.textContent = gLbl; payPill.hidden = false; }
      if (warnEl) warnEl.hidden = true;
      if (stepsEl) stepsEl.hidden = true;
      if (cancelBtn) { cancelBtn.hidden = true; cancelBtn.dataset.contractId = ""; }
      if (titleEl) titleEl.textContent = `${actRace.circuit_title || prettyToken(actRace.circuit_id)} — Fly through ${gLbl}`;
      if (primaryBtn) {
        primaryBtn.disabled = false;
        primaryBtn.dataset.contractId = "";
        primaryBtn.dataset.missionAction = "phase_b_rendezvous";
        primaryBtn.dataset.rendezvousTarget = actRace.next_gate_target_id;
        primaryBtn.textContent = "FLY TO NEXT GATE";
      }
      return;
    }

    const foSurveys = Array.isArray(latestFleetOps?.surveys) ? latestFleetOps.surveys : [];
    const actSurvey = foSurveys.find((s) => s.assigned_ship_id === myShip && (s.status === "ACTIVE" || s.status === "SAMPLED"))
      || (foSum.active_survey_id ? {
        survey_id: foSum.active_survey_id,
        title: foSum.active_survey,
        status: foSum.active_survey_status,
        sponsor_station_id: foSum.active_survey_sponsor_station_id,
        bounty_cr: foSum.active_survey_bounty_cr || 0,
        transmit_payout_cr: Number(foSum.active_survey_bounty_cr || 0) * 0.65,
        rendezvous_target_id: foSum.active_survey_target_id,
      } : null);
    if (actSurvey) {
      const svStatus = String(actSurvey.status || "ACTIVE").toUpperCase();
      const svCr = Number(actSurvey.bounty_cr || 0);
      const txCr = Number(actSurvey.transmit_payout_cr || svCr * 0.65);
      cardEl.dataset.missionState = "active";
      if (badgeEl) { badgeEl.textContent = "ACTIVE MISSION · SCIENCE SURVEY"; badgeEl.className = "pill ok"; }
      if (costPill) { costPill.textContent = svStatus; costPill.hidden = false; }
      if (payPill) { payPill.textContent = `+${svCr.toFixed(0)} Cr`; payPill.hidden = false; }
      if (warnEl) warnEl.hidden = true;
      if (stepsEl) stepsEl.hidden = true;
      if (cancelBtn) { cancelBtn.hidden = true; cancelBtn.dataset.contractId = ""; }
      if (titleEl) titleEl.textContent = `${actSurvey.title || "Science Survey"} · Sponsor ${stationLabel(actSurvey.sponsor_station_id)}`;
      if (primaryBtn) {
        primaryBtn.disabled = false;
        primaryBtn.dataset.contractId = "";
        if (svStatus === "ACTIVE") {
          primaryBtn.dataset.missionAction = "phase_b_rendezvous";
          primaryBtn.dataset.rendezvousTarget = actSurvey.rendezvous_target_id || `survey:${actSurvey.survey_id}`;
          primaryBtn.textContent = "FLY TO SURVEY SITE";
        } else if (dockSt && dockSt === actSurvey.sponsor_station_id) {
          primaryBtn.dataset.missionAction = "phase_b_action";
          primaryBtn.dataset.phaseBAction = "deliver_sample";
          primaryBtn.dataset.phaseBId = actSurvey.survey_id;
          primaryBtn.textContent = `DELIVER SAMPLE (+${svCr.toFixed(0)} Cr)`;
        } else {
          primaryBtn.dataset.missionAction = "phase_b_action";
          primaryBtn.dataset.phaseBAction = "transmit_data";
          primaryBtn.dataset.phaseBId = actSurvey.survey_id;
          primaryBtn.textContent = `TRANSMIT DATA (+${txCr.toFixed(0)} Cr)`;
        }
      }
      return;
    }

    const foEscorts = Array.isArray(latestFleetOps?.escorts) ? latestFleetOps.escorts : [];
    const actEscort = foEscorts.find((e) => e.escort_ship_id === myShip && e.status === "ACTIVE")
      || (foSum.active_escort_id ? {
        escort_id: foSum.active_escort_id,
        title: foSum.active_escort,
        convoy_ship_id: foSum.active_escort_convoy_id,
        dest_station_id: foSum.active_escort_dest_station_id,
        reward_cr: foSum.active_escort_reward_cr || 0,
        rendezvous_target_id: foSum.active_escort_target_id,
      } : null);
    if (actEscort) {
      const escCr = Number(actEscort.reward_cr || 0);
      cardEl.dataset.missionState = "active";
      if (badgeEl) { badgeEl.textContent = "ACTIVE MISSION · CONVOY ESCORT"; badgeEl.className = "pill ok"; }
      if (costPill) { costPill.textContent = "15 KM FORMATION"; costPill.hidden = false; }
      if (payPill) { payPill.textContent = `+${escCr.toFixed(0)} Cr`; payPill.hidden = false; }
      if (warnEl) warnEl.hidden = true;
      if (stepsEl) stepsEl.hidden = true;
      if (cancelBtn) { cancelBtn.hidden = true; cancelBtn.dataset.contractId = ""; }
      if (titleEl) titleEl.textContent = `${actEscort.title || "Convoy Escort"} -> ${stationLabel(actEscort.dest_station_id)}`;
      if (primaryBtn) {
        primaryBtn.disabled = false;
        primaryBtn.dataset.contractId = "";
        primaryBtn.dataset.missionAction = "phase_b_rendezvous";
        primaryBtn.dataset.rendezvousTarget = actEscort.rendezvous_target_id || `escort:${actEscort.escort_id}`;
        primaryBtn.textContent = "FLY TO CONVOY";
      }
      return;
    }

    const activeArc = latestStoryArcs?.active_arc || null;
    if (activeArc && activeArc.current_chapter) {
      const ch = activeArc.current_chapter;
      cardEl.dataset.missionState = "active";
      if (badgeEl) {
        badgeEl.textContent = `STORY ARC · ${activeArc.faction_name.toUpperCase()} (${activeArc.chapter_index + 1}/${activeArc.total_chapters})`;
        badgeEl.className = "pill ok";
      }
      if (costPill) {
        costPill.textContent = ch.objective_met ? "OBJECTIVE READY TO CLAIM" : "STORY OBJECTIVE";
        costPill.hidden = false;
      }
      if (payPill) payPill.hidden = true;
      if (warnEl) warnEl.hidden = true;
      if (stepsEl) stepsEl.hidden = true;
      if (cancelBtn) { cancelBtn.hidden = true; cancelBtn.dataset.contractId = ""; }
      if (titleEl) titleEl.textContent = `${activeArc.title} — ${ch.title}: ${ch.objective_hint}`;
      if (primaryBtn) {
        primaryBtn.disabled = false;
        primaryBtn.dataset.missionAction = ch.objective_met ? "claim_story" : "open_story";
        primaryBtn.dataset.contractId = activeArc.arc_id;
        primaryBtn.textContent = ch.objective_met ? "CLAIM CHAPTER REWARD" : "OPEN STORY ARCS";
      }
      return;
    }
    cardEl.dataset.missionState = "idle";
    if (badgeEl) { badgeEl.textContent = "No active mission"; badgeEl.className = "pill muted"; }
    if (costPill) costPill.hidden = true;
    if (payPill) payPill.hidden = true;
    if (warnEl) warnEl.hidden = true;
    if (stepsEl) stepsEl.hidden = true;
    if (cancelBtn) { cancelBtn.hidden = true; cancelBtn.dataset.contractId = ""; }
    if (titleEl) {
      const hasGuide = !$("puCeresCareer")?.hidden;
      titleEl.hidden = hasGuide;
      titleEl.textContent = "Choose local work (contract cargo is supplied free at the dock), or open Spot Market to trade with your own credits.";
    }
    if (primaryBtn) {
      primaryBtn.disabled = false;
      primaryBtn.dataset.missionAction = "browse_jobs";
      primaryBtn.dataset.contractId = "";
      primaryBtn.textContent = "Browse local jobs";
    }
    return;
  }

  const card = activeCtr.card || {};
  const crg = card.cargo || {};
  const rt = card.route || {};
  const dw = card.delivery_window || {};
  const srcSid = activeCtr.source_station_id || "";
  const dstSid = activeCtr.dest_station_id || "";
  const srcName = sanitizeDisplayName(rt.source_station_name) || stationLabel(srcSid);
  const dstName = sanitizeDisplayName(rt.dest_station_name) || stationLabel(dstSid);
  const commName = crg.commodity_name || prettyToken(activeCtr.commodity_id);
  const qtyKg = Number(crg.quantity_kg ?? activeCtr.mass_kg ?? activeCtr.quantity_kg ?? 0);
  const loadedKg = Number(activeCtr.loaded_kg || crg.loaded_kg || 0);
  const loaded = loadedKg >= qtyKg - 1e-6;
  const atPickup = Boolean(dockSt && dockSt === srcSid);
  const atDropoff = Boolean(dockSt && dockSt === dstSid);
  const rewardCr = Number(card.financials?.gross_reward_cr ?? activeCtr.reward_cr ?? 0);
  const remS = Number(dw.remaining_s ?? Math.max(0, Number(activeCtr.deadline_ns || 0) / 1e9));
  const remTxt = remS >= 172800 ? `${(remS / 86400).toFixed(1)}d` : fmtTime(remS);

  const nextSid = loaded ? dstSid : srcSid;
  const nextBody = stationParentBody(nextSid);
  const isRemote = Boolean(nextBody && shipBody && nextBody !== shipBody);

  cardEl.dataset.missionState = isRemote ? "warn" : "active";
  if (badgeEl) {
    badgeEl.textContent = "ACTIVE MISSION · FREIGHT CONTRACT";
    badgeEl.className = isRemote ? "pill warn" : "pill ok";
  }
  if (costPill) {
    costPill.textContent = "CARGO PROVIDED ($0 — DO NOT BUY)";
    costPill.hidden = false;
  }
  if (payPill) {
    payPill.textContent = `+${rewardCr.toFixed(0)} Cr · Due in ${remTxt}`;
    payPill.hidden = false;
  }
  if (titleEl) {
    titleEl.textContent = `Haul ${qtyKg.toFixed(0)} kg ${commName}: ${srcName} → ${dstName}`;
  }
  if (warnEl) {
    if (isRemote) {
      warnEl.textContent = `⚠ Different system: Next stop (${stationLabel(nextSid)}) is in ${nextBody.toUpperCase()} — you are currently at ${shipBody.toUpperCase()}. Cancel this job to pick a local ${shipBody.toUpperCase()} job instead.`;
      warnEl.hidden = false;
    } else {
      warnEl.hidden = true;
    }
  }

  const ap = latestState?.active_plan || {};
  const apStatus = String(ap.status || "IDLE").toUpperCase();
  const apActiveTo = (sid) => Boolean(ap.dest_station_id === sid && !["IDLE", "COMPLETED", "ABORTED", "FAILED"].includes(apStatus));
  const xfers = Array.isArray(latestCargo?.transfers) ? latestCargo.transfers : (latestState?.cargo_summary?.active_transfers || []);
  const activeXfer = xfers.some((t) => (t.status || "ACTIVE") === "ACTIVE");

  const s1State = "done";
  const s2State = (loaded || atPickup) ? "done" : "active";
  const s3State = loaded ? "done" : (atPickup ? "active" : "todo");
  const s4State = loaded ? "active" : "todo";
  const stepText = (state, num, text) => `${state === "done" ? "✓" : (state === "active" ? "▶" : "○")} ${num}. ${text}`;
  if (stepsEl) {
    stepsEl.hidden = false;
    const setStep = (id, state, num, text) => {
      const li = $(id);
      if (!li) return;
      li.dataset.stepState = state;
      li.textContent = stepText(state, num, text);
    };
    setStep("puMissionStep1", s1State, 1, "Job accepted");
    setStep("puMissionStep2", s2State, 2, `Dock at ${srcName}`);
    setStep("puMissionStep3", s3State, 3, `Load ${qtyKg.toFixed(0)} kg ${commName} ($0)`);
    setStep("puMissionStep4", s4State, 4, `Deliver at ${dstName} (+${rewardCr.toFixed(0)} Cr)`);
  }

  if (cancelBtn) {
    cancelBtn.hidden = false;
    cancelBtn.dataset.contractId = activeCtr.contract_id;
    cancelBtn.disabled = false;
  }

  if (primaryBtn) {
    primaryBtn.dataset.contractId = activeCtr.contract_id;
    if (activeXfer) {
      primaryBtn.dataset.missionAction = "none";
      primaryBtn.textContent = `Loading · ${formatMassKg(loadedKg)} of ${formatMassKg(qtyKg)}`;
      primaryBtn.disabled = true;
    } else if (!loaded && atPickup) {
      primaryBtn.dataset.missionAction = "load";
      primaryBtn.textContent = `Load cargo (${formatMassKg(qtyKg)})`;
      primaryBtn.disabled = false;
    } else if (!loaded && apActiveTo(srcSid)) {
      primaryBtn.dataset.missionAction = "none";
      primaryBtn.textContent = "Underway to pickup";
      primaryBtn.disabled = true;
    } else if (!loaded) {
      primaryBtn.dataset.missionAction = "plot_pickup";
      primaryBtn.textContent = "Plot route to pickup";
      primaryBtn.disabled = false;
    } else if (atDropoff) {
      primaryBtn.dataset.missionAction = "deliver";
      primaryBtn.textContent = `Deliver cargo (${formatCredits(rewardCr)})`;
      primaryBtn.disabled = false;
    } else if (apActiveTo(dstSid)) {
      primaryBtn.dataset.missionAction = "none";
      primaryBtn.textContent = "Underway to dropoff";
      primaryBtn.disabled = true;
    } else {
      primaryBtn.dataset.missionAction = "plot_dropoff";
      primaryBtn.textContent = "Plot route to dropoff";
      primaryBtn.disabled = false;
    }
  }
}

function renderTradeSummary() {
  const pill = $("puCargoPill");
  const statusEl = $("puCargoStatus");
  const ctrSel = $("puContractSelect");
  const mktEl = $("puMarketReadout");
  if (!pill || !statusEl || !ctrSel) return;

  const dockSt = latestState?.orbital_state?.docked_station_id || "";
  const shipBody = framePrimaryBodyId(latestState?.orbital_state?.frame_id || latestState?.frame?.id || "BCI:ceres").toLowerCase();
  const myShip = latestState?.ship_id || activeShipId || "";
  const selDest = $("puDestSelect")?.value || "";
  const inspSt = dockSt || selDest;
  const csum = latestState?.cargo_summary || {};
  const cargoKg = Number(latestCargo?.cargo_mass_kg ?? csum.cargo_mass_kg ?? 0);
  const capKg = Number(latestCargo?.cargo_cap_kg ?? csum.cargo_cap_kg ?? 2000);
  const walletCr = Number(latestCargo?.wallet_cr ?? csum.wallet_cr ?? 0);
  pill.textContent = `${cargoKg.toFixed(1)} / ${capKg.toFixed(0)} kg · ${walletCr.toFixed(2)} Cr`;

  const scoped = filterAndSortContracts(latestContracts, { myShip, shipBody, dockSt });
  const localBtn = $("puContractScopeLocalBtn");
  const allBtn = $("puContractScopeAllBtn");
  const scopeNote = $("puContractScopeNote");
  if (localBtn) {
    localBtn.textContent = `Local jobs (${scoped.localCount})`;
    const active = contractScope === "local";
    localBtn.classList.toggle("active", active);
    localBtn.setAttribute("aria-pressed", active ? "true" : "false");
  }
  if (allBtn) {
    allBtn.textContent = `All Sol (${scoped.totalCount})`;
    const active = contractScope === "all";
    allBtn.classList.toggle("active", active);
    allBtn.setAttribute("aria-pressed", active ? "true" : "false");
  }
  if (scopeNote) {
    const bodyLabel = shipBody ? prettyToken(shipBody) : "local";
    scopeNote.textContent = scoped.showingFallbackAll
      ? `No ${bodyLabel} jobs — showing all Sol`
      : (contractScope === "local" ? `Showing ${bodyLabel} jobs` : "Showing all Sol jobs");
  }

  const sig = `${contractScope}|${shipBody}|${dockSt}|${scoped.visible.map((c) => `${c.contract_id}:${c.status}:${c.loaded_kg}:${c.delivered_kg}:${c.deadline_ns}:${c.contract_type || ""}:${c.standing_run_index || 0}`).join("|")}`;
  if (sig !== lastContractsSig) {
    lastContractsSig = sig;
    const prev = ctrSel.value;
    ctrSel.replaceChildren(...(scoped.visible.length
      ? scoped.visible.map((c) => {
          const deadline = Number(c.deadline_ns || 0) / 1e9;
          const deadlineText = deadline >= 86400 ? `${(deadline / 86400).toFixed(1)}d` : fmtTime(deadline);
          const due = deadline > 0 ? ` · Due ${deadlineText}` : "";
          const cType = String(c.contract_type || "FREIGHT").toUpperCase();
          const mine = isContractMine(c, myShip);
          const srcBody = stationParentBody(c.source_station_id);
          const locTag = mine
            ? "ACTIVE"
            : (dockSt && c.source_station_id === dockSt
              ? "HERE"
              : (srcBody === shipBody ? "LOCAL" : (srcBody ? srcBody.toUpperCase() : "SOL")));
          const typeTag = cType === "STANDING" && Number(c.standing_total_runs || 0) > 0
            ? `STANDING ${Number(c.standing_run_index || 1)}/${Number(c.standing_total_runs)}`
            : (cType === "SHORTAGE_RUN" ? "SHORTAGE" : (cType === "RETURN_LOAD" ? "RETURN" : locTag));
          const commName = c.card?.cargo?.commodity_name || prettyToken(c.commodity_id);
          const qty = Number(c.mass_kg ?? c.quantity_kg ?? 0).toFixed(0);
          const rew = Number(c.reward_cr || 0).toFixed(0);
          return mkEl("option", {
            value: c.contract_id,
            textContent: `[${typeTag}] ${qty} kg ${commName} · ${stationLabel(c.source_station_id)} → ${stationLabel(c.dest_station_id)} · +${rew} Cr${due}`,
          });
        })
      : [mkEl("option", { value: "", textContent: "No freight jobs available" })]
    ));
    if (prev && scoped.visible.some((c) => c.contract_id === prev)) {
      ctrSel.value = prev;
    } else if (scoped.visible.length) {
      const mineFirst = scoped.visible.find((c) => isContractMine(c, myShip));
      ctrSel.value = (mineFirst || scoped.visible[0]).contract_id;
    }
  }

  const stdSel = $("puStandingSelect");
  const stdBtn = $("puStandingEnrollBtn");
  if (stdSel) {
    const sSig = latestStandingSeries.map((s) => `${s.series_id}:${s.status}:${s.completed_runs}:${s.total_runs}:${s.ship_enrolled}:${s.source_stock_ready}`).join("|");
    if (sSig !== lastStandingSig) {
      lastStandingSig = sSig;
      const prevSid = stdSel.value;
      stdSel.replaceChildren(...(latestStandingSeries.length
        ? latestStandingSeries.map((s) => {
            const stTxt = s.ship_enrolled ? `ENROLLED ${s.completed_runs}/${s.total_runs}` : `${prettyToken(s.status).toUpperCase()} (${s.total_runs} runs)`;
            const stkTag = (s.source_stock_ready === false || s.dest_capacity_ready === false) ? " · STOCK WAIT" : "";
            return mkEl("option", {
              value: s.series_id,
              textContent: `[STANDING · ${stTxt}] ${s.title} (${Number(s.mass_kg || 0).toFixed(0)} kg · ${Number(s.next_run_reward_cr || s.base_reward_cr || 0).toFixed(0)} Cr/run${stkTag})`,
            });
          })
        : [mkEl("option", { value: "", textContent: "No standing contract series posted" })]
      ));
      if (prevSid && latestStandingSeries.some((s) => s.series_id === prevSid)) stdSel.value = prevSid;
    }
    const selSeries = latestStandingSeries.find((s) => s.series_id === stdSel.value) || null;
    if (stdBtn) {
      const canEnroll = Boolean(selSeries && selSeries.status === "AVAILABLE" && selSeries.source_stock_ready !== false && selSeries.dest_capacity_ready !== false);
      stdBtn.disabled = !canEnroll;
      stdBtn.textContent = selSeries?.ship_enrolled
        ? `ENROLLED (${selSeries.completed_runs}/${selSeries.total_runs})`
        : "ENROLL STANDING";
    }
  }

  const selCid = ctrSel.value;
  const selCtr = latestContracts.find((c) => c.contract_id === selCid) || null;
  const isMine = isContractMine(selCtr, myShip);
  const targetKg = Number(selCtr?.mass_kg ?? selCtr?.quantity_kg ?? 0);
  const loadedKg = Number(selCtr?.loaded_kg || 0);
  const xfers = Array.isArray(latestCargo?.transfers) ? latestCargo.transfers : (csum.active_transfers || []);
  const activeXfers = xfers.filter((t) => (t.status || "ACTIVE") === "ACTIVE");
  const xferMsg = activeXfers.length
    ? `Active transfer: ${prettyToken(activeXfers[0].direction)} ${prettyToken(activeXfers[0].commodity_id)} ${(Number(activeXfers[0].moved_minor || 0) / 1000).toFixed(1)}/${(Number(activeXfers[0].target_minor || 0) / 1000).toFixed(1)} kg`
    : (selCtr
      ? `${stationLabel(selCtr.source_station_id)} → ${stationLabel(selCtr.dest_station_id)} (${prettyToken(selCtr.status).toUpperCase()}): Loaded ${loadedKg.toFixed(0)}/${targetKg.toFixed(0)} kg · Delivered ${Number(selCtr.delivered_kg || 0).toFixed(0)} kg`
      : "Contract cargo is provided free at pickup — select a job below or open Spot Market to buy/sell.");
  statusEl.textContent = xferMsg;
  const xWrap = $("puCargoTransferWrap");
  const xBar = $("puCargoTransferBar");
  const xLbl = $("puCargoTransferLabel");
  if (xWrap && xBar && xLbl) {
    if (activeXfers.length > 0) {
      const xf = activeXfers[0];
      const mvKg = Number(xf.moved_minor || 0) / 1000;
      const tgKg = Math.max(0.1, Number(xf.target_minor || 0) / 1000);
      const pct = Math.max(0, Math.min(100, Math.round((mvKg / tgKg) * 100)));
      xBar.value = pct;
      xLbl.textContent = `${prettyToken(xf.direction)} ${prettyToken(xf.commodity_id)}: ${mvKg.toFixed(1)} / ${tgKg.toFixed(1)} kg (${pct}%)`;
      xWrap.hidden = false;
    } else {
      xWrap.hidden = true;
    }
  }

  if ($("puCtrAcceptBtn")) $("puCtrAcceptBtn").disabled = acceptingFreight || !selCtr || selCtr.status !== "OFFERED";
  if ($("puCtrLoadBtn")) $("puCtrLoadBtn").disabled = !dockSt || !isMine || dockSt !== selCtr?.source_station_id || loadedKg >= targetKg - 1e-6;
  if ($("puCtrDeliverBtn")) $("puCtrDeliverBtn").disabled = !dockSt || !isMine || dockSt !== selCtr?.dest_station_id || Number(selCtr?.loaded_kg || 0) <= 0;
  if ($("puCtrCancelBtn")) $("puCtrCancelBtn").disabled = !isMine;
  if ($("puCtrPlotRouteBtn")) $("puCtrPlotRouteBtn").disabled = !selCtr;
  if ($("puSpotBuyBtn")) $("puSpotBuyBtn").disabled = !dockSt;
  if ($("puSpotSellBtn")) $("puSpotSellBtn").disabled = !dockSt || cargoKg <= 0;
  if ($("puXferStopBtn")) $("puXferStopBtn").disabled = activeXfers.length === 0;

  renderContractCard(selCtr);

  if (mktEl) {
    const mkt = inspSt ? stationMarketById[inspSt] : null;
    const modeNoteEl = $("puTradeModeNote");
    const driversEl = $("puMarketDrivers");
    const tbody = $("puMarketTbody");
    if (mkt?.commodities?.length) {
      const selComm = $("puCommSelect")?.value || "water_ice_kg";
      const row = mkt.commodities.find((r) => r.commodity_id === selComm) || mkt.commodities[0];
      const leadDriver = Array.isArray(row.price_drivers) && row.price_drivers.length ? ` · ${row.price_drivers[0]}` : "";
      mktEl.textContent =
        `${stationLabel(mkt.station_id)} Market · ${row.name} [${row.grade || "RAW"}/${row.demand_tier || "PRODUCTIVE"}]: ` +
        `Stock ${Number(row.available_units || 0).toFixed(0)} ${row.unit} · Buy ${(Number(row.buy_price_minor || 0) / 100).toFixed(2)} / Sell ${(Number(row.sell_price_minor || 0) / 100).toFixed(2)} Cr/${row.unit}${leadDriver}`;
      if (modeNoteEl) {
        const survWarn = mkt.survival_deficit_active
          ? ` · SURVIVAL DEFICIT ACTIVE (${(mkt.survival_deficit_commodities || []).map((c) => prettyToken(c)).join(", ")}): OPTIONAL upgrades deferred.`
          : "";
        modeNoteEl.textContent =
          `MERCHANT SPECULATION (YOUR CAPITAL): ${mkt.trade_mode_note || "Spot buy/sell puts your own credits and hold space at risk. Sell price stays strictly below buy price to prevent zero-travel loops."} ` +
          `FREIGHT CONTRACTS (ZERO CAPITAL OUTLAY): Escrowed station payouts reimburse haulage without buying stock.${survWarn}`;
      }
      if (driversEl) {
        const drvList = Array.isArray(row.price_drivers) && row.price_drivers.length ? row.price_drivers.join(" · ") : "Steady local reserve";
        const coolTxt = Number(row.arrival_cooling_pct || 0) > 0 ? ` · Arrival cooling -${Number(row.arrival_cooling_pct).toFixed(0)}%` : "";
        const defTxt = row.optional_deferred ? " · OPTIONAL DEFERRED" : "";
        const ind = mkt.industry_status || null;
        const indBits = [];
        if (ind?.economic_role) indBits.push(`Role: ${ind.economic_role}`);
        if (Array.isArray(ind?.recipes) && ind.recipes.length) {
          const rSum = ind.recipes.map((r) => {
            const miss = Array.isArray(r.missing_inputs) && r.missing_inputs.length
              ? ` (needs ${r.missing_inputs.map((m) => prettyToken(m)).join(", ")})`
              : "";
            return `${prettyToken(r.recipe_id)}: ${prettyToken(r.status)}${miss}`;
          }).join("; ");
          indBits.push(`Industry: ${rSum}`);
        }
        if (Array.isArray(ind?.reserves) && ind.reserves.length) {
          const resSum = ind.reserves.map((rv) => `${prettyToken(rv.source)} ${(Number(rv.remaining_kg || 0) / 1000).toFixed(1)} t (${Number(rv.pct_remaining || 0).toFixed(0)}%)`).join(", ");
          indBits.push(`Reserves: ${resSum}`);
        }
        const indTail = indBits.length ? `  |  ${indBits.join(" · ")}` : "";
        driversEl.textContent =
          `SELECTED ${row.name.toUpperCase()} (${row.grade || "RAW"} · ${row.demand_tier || "PRODUCTIVE"} · ${prettyToken(row.handling_profile || "BULK_DRY")}${coolTxt}${defTxt}) — Why rate changed: ${drvList}${indTail}`;
      }
      if (tbody) {
        tbody.replaceChildren(...mkt.commodities.map((r) => {
          const isSel = r.commodity_id === row.commodity_id;
          const dTxt = Array.isArray(r.price_drivers) && r.price_drivers.length ? r.price_drivers.join("; ") : "Steady";
          return mkEl("tr", { className: isSel ? "selected-comm" : "" },
            mkEl("th", { scope: "row", "data-label": "Commodity", textContent: `${r.name}${r.is_propellant ? " [PROP]" : ""}` }),
            mkEl("td", { "data-label": "Grade / Tier", textContent: `${r.grade || "RAW"} · ${r.demand_tier || "PRODUCTIVE"}` }),
            mkEl("td", { "data-label": "Handling", textContent: prettyToken(r.handling_profile || "BULK_DRY") }),
            mkEl("td", { "data-label": "Stock", textContent: `${Number(r.available_units || 0).toFixed(0)} ${r.unit} (${Number(r.stock_pct_of_target ?? 0).toFixed(0)}%)` }),
            mkEl("td", { "data-label": "Buy / Sell", textContent: `${(Number(r.buy_price_minor || 0) / 100).toFixed(2)} / ${(Number(r.sell_price_minor || 0) / 100).toFixed(2)} Cr` }),
            mkEl("td", { "data-label": "Why Rate Changed", textContent: dTxt })
          );
        }));
      }
    } else {
      mktEl.textContent = "";
      if (modeNoteEl) modeNoteEl.textContent = "MERCHANT SPECULATION (YOUR CAPITAL) vs FREIGHT CONTRACT (ZERO OUTLAY) — Select or dock at a station to inspect live market grades and price drivers.";
      if (driversEl) driversEl.textContent = "";
      if (tbody) tbody.replaceChildren();
    }
  }
  const logEl = $("puLogisticsReadout");
  if (logEl) {
    if (latestLogistics?.ok) {
      const regCnt = Array.isArray(latestLogistics.regions) ? latestLogistics.regions.length : 0;
      const rfOk = latestLogistics.refuelling_chains_ok !== false ? "REFUEL OK" : "REFUEL GAP";
      logEl.textContent =
        `SOL TRAFFIC (${regCnt} regions · ${rfOk}): Active NPC ships ${Number(latestLogistics.active_npc_vessels || 0)}/${Number(latestLogistics.total_npc_vessels || 0)} · ` +
        `Trips ${Number(latestLogistics.trips_completed || 0)}`;
    } else {
      logEl.textContent = "SOL TRAFFIC: idle";
    }
  }
  renderActiveMissionCard();
  renderPilotSummary();
}

function renderContractCard(selCtr) {
  const box = $("puContractCard");
  if (!box) return;
  const prevDetails = $("puContractPayDetails");
  const keepPayOpen = Boolean(prevDetails && prevDetails.open);
  if (!selCtr) {
    box.replaceChildren(
      mkEl("div", { className: "contract-card-row" },
        mkEl("span", { className: "contract-card-key", textContent: "Cargo & Qty" }),
        mkEl("span", { className: "contract-card-val", textContent: "No freight contract selected." })
      )
    );
    return;
  }
  const card = selCtr.card || {};
  const crg = card.cargo || {};
  const rt = card.route || {};
  const dw = card.delivery_window || {};
  const fin = card.financials || {};
  const lim = card.limits || {};
  const retLoads = Array.isArray(card.return_loads) ? card.return_loads : [];

  const commName = crg.commodity_name || prettyToken(selCtr.commodity_id);
  const commGrade = String(crg.grade || selCtr.grade || "RAW").toUpperCase();
  const commTier = String(crg.demand_tier || card.demand_tier || selCtr.demand_tier || "PRODUCTIVE").toUpperCase();
  const commHandling = prettyToken(crg.handling_profile || selCtr.handling_profile || "BULK_DRY");
  const qtyKg = Number(crg.quantity_kg ?? selCtr.mass_kg ?? selCtr.quantity_kg ?? 0);
  const lKg = Number(crg.loaded_kg ?? selCtr.loaded_kg ?? 0);
  const dKg = Number(crg.delivered_kg ?? selCtr.delivered_kg ?? 0);
  const stBadge = prettyToken(selCtr.status || "OFFERED").toUpperCase();

  const cTypeRaw = String(card.contract_type || selCtr.contract_type || "FREIGHT").toUpperCase();
  const cTypeLabel = cTypeRaw === "STANDING" && Number(card.standing_total_runs || selCtr.standing_total_runs || 0) > 0
    ? `STANDING RUN ${Number(card.standing_run_index || selCtr.standing_run_index || 1)}/${Number(card.standing_total_runs || selCtr.standing_total_runs)}`
    : prettyToken(cTypeRaw).toUpperCase();
  const cTypeCls = cTypeRaw === "SHORTAGE_RUN" ? "shortage" : (cTypeRaw === "RETURN_LOAD" ? "return" : (cTypeRaw === "STANDING" ? "standing" : ""));

  const srcName = sanitizeDisplayName(rt.source_station_name) || stationLabel(selCtr.source_station_id);
  const srcBerth = rt.source_berth_name || "Berth Alpha";
  const dstName = sanitizeDisplayName(rt.dest_station_name) || stationLabel(selCtr.dest_station_id);
  const dstBerth = rt.dest_berth_name || "Berth Alpha";

  const remS = Number(dw.remaining_s ?? Math.max(0, (Number(selCtr.deadline_ns || 0) / 1e9)));
  const remTxt = remS >= 172800 ? `${(remS / 86400).toFixed(1)}d` : fmtTime(remS);
  const dueDays = Number(dw.deadline_sim_days ?? (Number(selCtr.deadline_ns || 0) / (86400 * 1e9)));
  const winStatus = String(dw.window_status || "ON_TIME").replace("_", " ");
  const pace = dw.route_pace ? `${dw.route_pace} · ` : "";
  const { paused, effRate } = effectiveClockRate();
  const realWindow = paused ? "shared clock paused" : `~${fmtTime(remS / effRate)} real at current shared rate`;
  const coachMode = $("puFreightCoaching")?.value || "conservative";
  const estimate = Number(dw.estimated_job_s || 0);
  let coaching = "";
  if (estimate > 0 && coachMode !== "off" && remS > 0) {
    const buffer = coachMode === "conservative" ? Number(dw.conservative_buffer_s || 0) : 0;
    const advice = remS >= estimate + buffer
      ? "Compare your plotted ETA before accepting."
      : "The estimate exceeds your planning window. Look for a different job or verify a faster plotted route.";
    coaching = ` Loaded leg and queues ~${fmtTime(estimate)} sim${buffer ? ` + ${fmtTime(buffer)} reserve` : ""}. ${advice}`;
  }

  const grossCr = Number(fin.gross_reward_cr ?? selCtr.reward_cr ?? 0);
  const estCostCr = Number(fin.estimated_total_cost_cr ?? 0);
  const estFuelKg = Number(fin.estimated_fuel_kg ?? 0);
  const loadDeltaKg = Number(fin.cargo_mass_fuel_delta_kg ?? 0);
  const estNetCr = Number(fin.estimated_net_pay_cr ?? (grossCr - estCostCr));
  const rtNetCr = Number(fin.round_trip_est_net_cr ?? estNetCr);
  const payExplanation = String(fin.pay_explanation || "");
  const payDrivers = Array.isArray(fin.price_drivers) ? fin.price_drivers : [];

  const fits = lim.fits_ship_hold !== false;
  const freeKg = Number(lim.ship_free_hold_kg ?? latestCargo?.free_hold_kg ?? 2000);
  const warnings = Array.isArray(lim.limit_warnings) ? lim.limit_warnings : [];

  const mkRow = (key, ...valNodes) => mkEl("div", { className: "contract-card-row" },
    mkEl("span", { className: "contract-card-key", textContent: key }),
    mkEl("span", { className: "contract-card-val" }, ...valNodes)
  );

  const payDetails = mkEl("details", { id: "puContractPayDetails", className: "expanse-details" },
    mkEl("summary", { textContent: "Why this pay? (Handling, loaded burn, berth & risk)" }),
    mkEl("div", { className: "details-body mono", style: "font-size:calc(0.75rem * var(--ui-scale, 1));line-height:1.45;" },
      mkEl("div", { textContent: payExplanation || "Escrowed freight pay reflects handling profile, loaded burn, berth delay, return-load availability, and local demand." }),
      ...(payDrivers.length
        ? [mkEl("div", { style: "color:var(--muted);margin-top:4px;", textContent: `Drivers: ${payDrivers.join(" · ")}` })]
        : [])
    )
  );
  if (keepPayOpen) payDetails.open = true;

  const rows = [
    mkRow(
      "1. Cargo & Qty",
      mkEl("span", { className: `contract-type-badge ${cTypeCls}`.trim(), textContent: cTypeLabel }),
      " ",
      `${commName} · ${qtyKg.toFixed(0)} ${crg.unit || "kg"} · Grade: ${commGrade} · Status: ${stBadge} · Loaded ${lKg.toFixed(0)}/${qtyKg.toFixed(0)} kg${dKg > 0 ? ` · Delivered ${dKg.toFixed(0)} kg` : ""}`
    ),
    mkRow("2. Job Reason", card.job_reason || selCtr.title || "Scheduled station resupply"),
    mkRow("3. Route & Berth", `${srcName} (${srcBerth}) → ${dstName} (${dstBerth})`),
    mkRow("4. Window", `${pace}Due T+${dueDays.toFixed(2)}d · ${remTxt} sim remaining (${realWindow}) [${winStatus}]. ${dw.reason || ""}${coaching}`),
    mkRow(
      "5. Pay & Costs",
      `Gross ${grossCr.toFixed(2)} Cr `,
      mkEl("span", { className: "actual-tag", textContent: "ACTUAL" }),
      ` · Est. operating cost ~${estCostCr.toFixed(2)} Cr (~${estFuelKg.toFixed(1)} kg${loadDeltaKg > 0.01 ? `, +${loadDeltaKg.toFixed(2)} kg loaded` : ""}) · Net ~${estNetCr.toFixed(2)} Cr `,
      mkEl("span", { className: "est-tag", textContent: "EST." }),
      " · Cargo provided by the issuer. Estimate excludes wages and upkeep.",
      payDetails
    ),
    mkRow(
      "6. Ship Limits",
      mkEl("span", {
        style: `font-weight:700;color:${fits ? "var(--accent-green)" : "var(--danger)"};`,
        textContent: fits ? `HOLD OK (${freeKg.toFixed(0)} kg free) · ` : `HOLD LIMIT EXCEEDED (${freeKg.toFixed(0)} kg free) · `,
      }),
      `${lim.partial_policy_label || "Full lot required"} · ${lim.berth_requirement || "Hard latch required"}`,
      ...(warnings.length ? [` · ⚠ ${warnings.join(" | ")}`] : [])
    ),
  ];

  if (retLoads.length) {
    const topRet = retLoads[0];
    const retTxt = `${topRet.commodity_name} (${Number(topRet.mass_kg || 0).toFixed(0)} kg → ${sanitizeDisplayName(topRet.dest_station_name)}, ${Number(topRet.reward_cr || 0).toFixed(0)} Cr) · Round-Trip Net ~${rtNetCr.toFixed(2)} Cr `;
    rows.push(
      mkEl("div", { className: "contract-return-box" },
        mkEl("span", { className: "contract-card-key", textContent: "Return Load" }),
        mkEl("div", { className: "contract-return-row" },
          mkEl("span", { className: "contract-card-val" },
            retTxt,
            mkEl("span", { className: "est-tag", textContent: "EST." })
          ),
          mkEl("button", {
            id: "puSelectReturnBtn",
            className: "btn green",
            type: "button",
            textContent: "Select return",
            onClick: () => {
              const sel = $("puContractSelect");
              if (sel && latestContracts.some((c) => c.contract_id === topRet.contract_id)) {
                if (!Array.from(sel.options).some((o) => o.value === topRet.contract_id)) {
                  setContractScope("all");
                  renderTradeSummary();
                }
                sel.value = topRet.contract_id;
                renderTradeSummary();
                setStatusMsg(`Selected matching return load: ${topRet.commodity_name} → ${sanitizeDisplayName(topRet.dest_station_name)} (${Number(topRet.reward_cr || 0).toFixed(0)} Cr).`);
              }
            },
          })
        )
      )
    );
  }

  box.replaceChildren(...rows);
}

function renderPilotSummary() {
  const bar = $("puPilotSummaryBar");
  if (!bar) return;
  const ps = latestState?.pilot_summary;
  const selCid = $("puContractSelect")?.value || "";
  const selCtr = latestContracts.find((c) => c.contract_id === selCid) || null;
  if (!ps) {
    return;
  }
  const lvl = String(ps.attention_level || "OK").toUpperCase();
  bar.className = `pilot-action-strip ${lvl === "ALERT" ? "alert" : (lvl === "WARN" ? "warn" : "")}`.trim();
  const badge = $("puAttnBadge");
  if (badge) {
    badge.textContent = lvl === "ALERT" ? "Critical · Action needed" : (lvl === "WARN" ? "Caution · Check margins" : "Nominal");
    badge.className = `pill ${lvl === "ALERT" ? "danger" : (lvl === "WARN" ? "warn" : "ok")}`;
  }
  if ($("puSitText")) $("puSitText").textContent = ps.situation || "Standing by";
  if ($("puAttnText")) $("puAttnText").textContent = ps.attention || "";
  if ($("puNextActText")) {
    const rawNext = String(ps.next_action || "")
      .replaceAll("click COMPUTE TRANSFER PLANS", "select Calculate route")
      .replaceAll("COMPUTE TRANSFER PLANS", "Calculate route")
      .replaceAll("APPROVE AUTONOMOUS PLAN", "Approve flight plan")
      .replaceAll("Epstein", "Longburn");
    $("puNextActText").textContent = rawNext;
  }

  const nb = ps.next_burn || {};
  const burnEl = $("puCueBurn");
  if (burnEl) {
    burnEl.replaceChildren(
      nb.label || "No burn scheduled",
      " ",
      mkEl("span", { className: nb.is_estimate ? "est-tag" : "actual-tag", textContent: nb.is_estimate ? "EST." : "ACTUAL" })
    );
  }
  const rb = ps.required_berth || {};
  const berthEl = $("puCueBerth");
  if (berthEl) {
    if (rb.role === "NONE" && selCtr?.card?.route) {
      const r = selCtr.card.route;
      berthEl.textContent = `${sanitizeDisplayName(r.source_station_name)} · ${r.source_berth_name} (Selected Offer Pickup)`;
    } else {
      berthEl.textContent = rb.label || "Select destination station & berth";
    }
  }
  const cd = ps.cargo_deadline || {};
  const dlEl = $("puCueDeadline");
  if (dlEl) {
    if (!cd.has_active_contract && selCtr?.card?.delivery_window) {
      const remS = Number(selCtr.card.delivery_window.remaining_s || 0);
      const remTxt = remS >= 172800 ? `${(remS / 86400).toFixed(1)}d` : fmtTime(remS);
      dlEl.textContent = `${cd.label} · Selected offer due in ${remTxt}`;
    } else {
      dlEl.textContent = cd.label || "No active cargo deadline";
    }
  }
  renderActiveMissionCard();
}

function syncDestinationSelectors() {
  const destSel = $("puDestSelect");
  const berthSel = $("puBerthSelect");
  if (!destSel || !berthSel) return;
  const shipBody = framePrimaryBodyId(latestState?.orbital_state?.frame_id || latestState?.frame?.id || "BCI:ceres");
  const dockId = latestState?.orbital_state?.docked_station_id || "";
  const allPublic = Object.values(catalogueStations).filter((s) => s.public_visible !== false);
  const localSts = allPublic.filter((s) => s.parent_body_id === shipBody).sort((a, b) => a.station_id.localeCompare(b.station_id));
  const remoteSts = allPublic.filter((s) => s.parent_body_id !== shipBody).sort((a, b) => a.station_id.localeCompare(b.station_id));
  const sig = `${catalogueHash}|${shipBody}|${localSts.map((s) => s.station_id).join(",")}|${remoteSts.map((s) => s.station_id).join(",")}`;
  if (sig !== lastDestListSig) {
    lastDestListSig = sig;
    const prevDest = destSel.value;
    const prevBerth = berthSel.value;
    const nodes = [];
    if (localSts.length) {
      nodes.push(mkEl("optgroup", { label: `Local Orbit — ${shipBody.toUpperCase()}` },
        ...localSts.map((s) => mkEl("option", {
          value: s.station_id,
          textContent: `${sanitizeDisplayName(s.name)} (${(Number(s.elements?.a_m || 0) / 1000).toFixed(0)} km)`,
        }))
      ));
    }
    if (remoteSts.length) {
      nodes.push(mkEl("optgroup", { label: "Interplanetary & Remote Sol Stations" },
        ...remoteSts.map((s) => mkEl("option", {
          value: s.station_id,
          textContent: `[${String(s.parent_body_id || "").toUpperCase()}] ${sanitizeDisplayName(s.name)}`,
        }))
      ));
    }
    destSel.replaceChildren(...nodes);
    if (prevDest && catalogueStations[prevDest]) {
      destSel.value = prevDest;
      syncBerthOptions(prevBerth);
    } else if (localSts.length) {
      const alt = localSts.find((s) => s.station_id !== dockId) || localSts[0];
      destSel.value = alt.station_id;
      syncBerthOptions("");
    } else if (remoteSts.length) {
      destSel.value = remoteSts[0].station_id;
      syncBerthOptions("");
    }
  } else {
    syncBerthOptions();
  }
  updateCrossBodyNoticeAndReadout();
}

function stationsUnderBody(rootBodyId) {
  const direct = [];
  const moons = [];
  for (const s of Object.values(catalogueStations)) {
    if (s.public_visible === false) continue;
    if (s.parent_body_id === rootBodyId) direct.push(s.station_id);
    else if (bodyAncestorsHas(s.parent_body_id, rootBodyId)) moons.push(s.station_id);
  }
  direct.sort((a, b) => a.localeCompare(b));
  moons.sort((a, b) => a.localeCompare(b));
  return direct.concat(moons);
}

function zoomMap2d(factor, anchorX = null, anchorY = null) {
  const canvas = $("ceresCanvas");
  const rect = canvas ? canvas.getBoundingClientRect() : null;
  const oldZ = mapZoom;
  const newZ = Math.max(MAP_MIN_ZOOM, Math.min(MAP_MAX_ZOOM, oldZ * factor));
  if (Math.abs(newZ - oldZ) < 1e-4) return;
  if (anchorX != null && anchorY != null && rect && rect.width > 1) {
    const baseCx = rect.width * 0.5;
    const baseCy = rect.height * 0.5;
    const relX = anchorX - (baseCx + mapPanX);
    const relY = anchorY - (baseCy + mapPanY);
    const ratio = newZ / oldZ;
    mapPanX = anchorX - baseCx - relX * ratio;
    mapPanY = anchorY - baseCy - relY * ratio;
  } else {
    const ratio = newZ / oldZ;
    mapPanX *= ratio;
    mapPanY *= ratio;
  }
  mapZoom = newZ;
  drawCeresMap();
}

function recenterMap2d() {
  mapPanX = 0;
  mapPanY = 0;
  mapZoom = 1.0;
  drawCeresMap();
}

function hitTestMap2d(mx, my) {
  let best = null;
  let bestDist = Infinity;
  for (const t of mapHitTargets) {
    const d = Math.hypot(mx - t.x, my - t.y);
    const r = Math.max(18, Number(t.radius || 14));
    if (d <= r && d < bestDist) {
      bestDist = d;
      best = t;
    }
  }
  return best;
}

async function selectMapTarget2d(hit) {
  if (!hit) return;
  const destSel = $("puDestSelect");
  if (!destSel) return;
  let chosenSid = "";
  let msg = "";
  if (hit.kind === "ship" && hit.shipId) {
    setStatusMsg(hit.detail || `CONTACT: ${hit.label}`);
    return;
  }
  if (hit.kind === "moon" && hit.bodyId) {
    inspectedMoonId = hit.bodyId;
    const bd = catalogueBodies[hit.bodyId];
    const simS = Number(latestState?.clock?.sim_time_ns || latestUniverse?.clock?.sim_time_ns || 0) / 1e9;
    const infoTxt = formatMoonInspection(bd, simS);
    if ($("puMoonInspectReadout")) {
      $("puMoonInspectReadout").hidden = false;
      $("puMoonInspectReadout").textContent = infoTxt;
    }
    if ($("puHoverReadout")) $("puHoverReadout").textContent = infoTxt;
    if (Array.isArray(hit.stationIds) && hit.stationIds.length) {
      const curSid = destSel.value;
      const curIdx = hit.stationIds.indexOf(curSid);
      const nextIdx = curIdx >= 0 ? (curIdx + 1) % hit.stationIds.length : 0;
      chosenSid = hit.stationIds[nextIdx];
      const stName = catalogueStations[chosenSid]?.name || chosenSid;
      msg = `MOON ${String(bd?.name || hit.bodyId).toUpperCase()} -> ${stName.toUpperCase()}`;
    } else {
      drawCeresMap();
      setStatusMsg(infoTxt || `INSPECTED MOON: ${hit.label}`);
      return;
    }
  } else if (hit.kind === "station" && hit.stationId) {
    chosenSid = hit.stationId;
    msg = `MAP SELECTED: ${hit.label}`;
  } else if (hit.kind === "body" && Array.isArray(hit.stationIds) && hit.stationIds.length) {
    if (hit.bodyId) systemViewPlanetId = hit.bodyId;
    const curSid = destSel.value;
    const curIdx = hit.stationIds.indexOf(curSid);
    const nextIdx = curIdx >= 0 ? (curIdx + 1) % hit.stationIds.length : 0;
    chosenSid = hit.stationIds[nextIdx];
    const stName = catalogueStations[chosenSid]?.name || chosenSid;
    msg = hit.stationIds.length > 1
      ? `MAP SELECTED ${String(hit.bodyId || "").toUpperCase()} -> ${stName.toUpperCase()} (${nextIdx + 1}/${hit.stationIds.length} · click again to cycle)`
      : `MAP SELECTED ${String(hit.bodyId || "").toUpperCase()} -> ${stName.toUpperCase()}`;
  }
  if (!chosenSid || !catalogueStations[chosenSid]) return;
  destSel.value = chosenSid;
  syncBerthOptions("");
  updateCrossBodyNoticeAndReadout();
  drawCeresMap();
  setStatusMsg(msg);
  await fetchServicesForStation(chosenSid);
  await fetchMarketForStation(chosenSid);
}

function drawCeresMap() {
  const canvas = $("ceresCanvas");
  const { ctx, W, H } = setupCanvasHiDpi(canvas);
  ctx.clearRect(0, 0, W, H);

  const cx = W * 0.5 + mapPanX;
  const cy = H * 0.5 + mapPanY;
  const hitList = [];
  window.__puMapState = { panX: mapPanX, panY: mapPanY, zoom: mapZoom, hitTargets: hitList };
  const primaryBodyId = framePrimaryBodyId(latestState?.orbital_state?.frame_id || latestState?.frame?.id || "BCI:ceres");
  const body = catalogueBodies[primaryBodyId] || null;
  const bodyRadiusM = body ? Number(body.radius_m || 0) : 0;
  const bodyGm = body ? Number(body.gm_m3_s2 || 0) : 0;
  const bodyName = (body?.name || primaryBodyId || "SOL").toUpperCase();
  const samples = (selectedCandidate?.trajectory_samples?.length ? selectedCandidate.trajectory_samples : activeTrajSamples) || [];
  const trajFrame = String(samples?.[0]?.frame_id || "");
  const selectedDestId = $("puDestSelect")?.value || "";
  const destSt = catalogueStations[selectedDestId] || null;
  const destBodyId = String(destSt?.parent_body_id || primaryBodyId);
  const simS = Number(latestState?.clock?.sim_time_ns || latestUniverse?.clock?.sim_time_ns || 0) / 1e9;
  const orb = latestState?.orbital_state;
  const viewMode = $("puMapScaleSelect")?.value || currentMapView || "AUTO";
  const moonFilter = $("puMoonFilterSelect")?.value || currentMoonFilter || "MAJOR";
  currentMoonFilter = moonFilter;
  const srcRootPlanet = planetRootForBody(primaryBodyId);
  const dstRootPlanet = planetRootForBody(destBodyId);
  const samePlanetDiffMoon = Boolean(
    srcRootPlanet && srcRootPlanet !== "sol" && srcRootPlanet === dstRootPlanet && primaryBodyId !== destBodyId
  );
  const drawSol = (viewMode === "SOL") || (viewMode === "AUTO" && (primaryBodyId === "sol" || trajFrame === "SOL_ICRF" || (destBodyId !== primaryBodyId && trajFrame.startsWith("SOL"))));
  const drawSystem = !drawSol && (
    viewMode === "SYSTEM"
    || (viewMode === "AUTO" && (samePlanetDiffMoon || (trajFrame === `BCI:${srcRootPlanet}` && primaryBodyId !== srcRootPlanet)))
  );

  if (drawSol && Object.keys(catalogueBodies).length > 0) {
    const radPx = Math.min(W, H) * 0.43 * mapZoom;
    const auM = 149597870700.0;
    const solBodyPositions = {};
    currentMapGeometry = { primaryBodyId: "sol", bodyRadiusM: 696340000, bodyGm: 1.3271244e20, bodyName: "SOL SYSTEM", scale: radPx / (42.0 * auM), cx, cy, drawSol: true };
    ctx.strokeStyle = "rgba(114, 212, 232, 0.18)";
    ctx.lineWidth = 1;
    for (const auRing of [1, 5.2, 10, 30]) {
      const rr = Math.pow(auRing / 42.0, 0.42) * radPx;
      ctx.beginPath();
      ctx.arc(cx, cy, rr, 0, Math.PI * 2);
      ctx.stroke();
      ctx.fillStyle = "rgba(141, 228, 221, 0.55)";
      ctx.font = "9px monospace";
      ctx.fillText(`${auRing}AU`, cx + 4, cy - rr + 10);
    }
    ctx.fillStyle = "#ffd95a";
    ctx.beginPath();
    ctx.arc(cx, cy, 6, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillText("SOL", cx + 8, cy + 4);

    for (const bd of Object.values(catalogueBodies)) {
      if (bd.parent_id !== "sol") continue;
      const [bx, by] = bodySolPos2d(bd.body_id, simS);
      solBodyPositions[bd.body_id] = [bx, by];
      const rAu = Math.hypot(bx, by) / auM;
      const ringPx = Math.pow(Math.min(42.0, rAu) / 42.0, 0.42) * radPx;
      ctx.strokeStyle = "rgba(114, 212, 232, 0.15)";
      ctx.beginPath();
      ctx.arc(cx, cy, ringPx, 0, Math.PI * 2);
      ctx.stroke();
      const [px, py] = solProjPx(bx, by, cx, cy, radPx);
      const isSrc = bd.body_id === primaryBodyId || bodyAncestorsHas(primaryBodyId, bd.body_id);
      const isDst = bd.body_id === destBodyId || bodyAncestorsHas(destBodyId, bd.body_id);
      const isHov = mapHoverId === `body:${bd.body_id}`;
      const col = isSrc ? "#62f5a8" : (isDst ? "#ffb84d" : "#8fbce0");
      const dotR = isSrc || isDst || isHov ? 5.2 : 3.4;
      ctx.fillStyle = col;
      ctx.beginPath();
      ctx.arc(px, py, dotR, 0, Math.PI * 2);
      ctx.fill();
      if (isDst || isHov) {
        ctx.strokeStyle = isDst ? "rgba(255, 198, 92, 0.92)" : "rgba(125, 232, 255, 0.88)";
        ctx.lineWidth = 1.6;
        ctx.beginPath();
        ctx.arc(px, py, dotR + 5, 0, Math.PI * 2);
        ctx.stroke();
      }
      const bSts = stationsUnderBody(bd.body_id);
      const bMoons = moonsUnderPlanet(bd.body_id);
      if (bSts.length || bMoons.length) {
        const mTag = bMoons.length ? `${bMoons.length} MOONS · ` : "";
        hitList.push({
          kind: "body",
          id: `body:${bd.body_id}`,
          bodyId: bd.body_id,
          stationIds: bSts,
          x: px,
          y: py,
          radius: 15,
          label: `${String(bd.name || bd.body_id).toUpperCase()} (${mTag}${bSts.length} STATIONS)`,
        });
      }
      if (isSrc || isDst || isHov || mapZoom >= 1.6 || ["mercury", "venus", "earth", "mars", "ceres", "jupiter", "saturn", "uranus", "neptune", "pluto"].includes(bd.body_id)) {
        ctx.font = "bold 10px monospace";
        ctx.fillStyle = col;
        const lbl = mapZoom >= 2.2 && bMoons.length
          ? `${String(bd.name || bd.body_id).toUpperCase()} (${bMoons.length}m)`
          : (mapZoom >= 2.2 && bSts.length ? `${String(bd.name || bd.body_id).toUpperCase()} [${bSts.length}]` : String(bd.body_id).toUpperCase());
        ctx.fillText(lbl, px + 7, py + 3);
      }
    }

    let flipDrawnSol = false;
    if (samples.length > 1) {
      const hasPhases = Boolean(samples[0]?.phase);
      let flipPtSol = null;
      const sPts = samples.map((pt) => {
        const [px, py] = solProjPx(pt.r_m[0], pt.r_m[1], cx, cy, radPx);
        const ph = String(pt.phase || "").toUpperCase();
        if (!flipPtSol && (ph === "FLIP" || ph === "BRAKE")) {
          flipPtSol = [px, py];
        }
        return { px, py, ph };
      });
      if (hasPhases) {
        for (let i = 0; i < sPts.length - 1; i += 1) {
          const ph = sPts[i].ph;
          ctx.strokeStyle = ph === "ACCEL" ? "#4fe3ff" : (ph === "BRAKE" ? "#ff904f" : "#7ca8c4");
          ctx.setLineDash(ph === "COAST" ? [5, 4] : []);
          ctx.lineWidth = ph === "COAST" ? 1.8 : 2.4;
          ctx.beginPath();
          ctx.moveTo(sPts[i].px, sPts[i].py);
          ctx.lineTo(sPts[i + 1].px, sPts[i + 1].py);
          ctx.stroke();
        }
        ctx.setLineDash([]);
      } else {
        ctx.strokeStyle = "#62f5a8";
        ctx.setLineDash([6, 4]);
        ctx.lineWidth = 2.2;
        ctx.beginPath();
        sPts.forEach((p, idx) => {
          if (idx === 0) ctx.moveTo(p.px, p.py);
          else ctx.lineTo(p.px, p.py);
        });
        ctx.stroke();
        ctx.setLineDash([]);
      }
      if (flipPtSol) {
        const [fx, fy] = flipPtSol;
        const dSz = 6;
        ctx.fillStyle = "#ffc440";
        ctx.beginPath();
        ctx.moveTo(fx, fy - dSz);
        ctx.lineTo(fx + dSz, fy);
        ctx.lineTo(fx, fy + dSz);
        ctx.lineTo(fx - dSz, fy);
        ctx.closePath();
        ctx.fill();
        ctx.font = "bold 10px monospace";
        ctx.fillStyle = "#ffd15c";
        ctx.fillText("◆ FLIP", fx + 9, fy - 4);
        flipDrawnSol = true;
      }
    }

    const bvSol = latestState?.bridge_view || {};
    const nearShipsSol = Array.isArray(bvSol.nearby_ships) ? bvSol.nearby_ships : [];
    const oorShipsSol = Array.isArray(bvSol.fleet_contacts_out_of_range) ? bvSol.fleet_contacts_out_of_range : [];
    const truncSol = Number(bvSol.nearby_ships_truncated || 0);
    const drawnNearSol = [];
    const drawnOorSol = [];
    if (orb && Array.isArray(orb.position_m)) {
      const [bx, by] = bodySolPos2d(primaryBodyId, simS);
      for (const ns of nearShipsSol) {
        if (!ns || !Array.isArray(ns.rel_position_m)) continue;
        const [nx, ny] = solProjPx(
          bx + Number(orb.position_m[0] || 0) + Number(ns.rel_position_m[0] || 0),
          by + Number(orb.position_m[1] || 0) + Number(ns.rel_position_m[1] || 0),
          cx, cy, radPx,
        );
        const occ = Boolean(ns.occluded);
        ctx.fillStyle = occ ? "#ffb84d" : "#62f5a8";
        ctx.beginPath();
        ctx.moveTo(nx, ny - 4.5);
        ctx.lineTo(nx + 4.5, ny);
        ctx.lineTo(nx, ny + 4.5);
        ctx.lineTo(nx - 4.5, ny);
        ctx.closePath();
        ctx.fill();
        drawnNearSol.push(String(ns.ship_id || ""));
      }
      for (const fs of oorShipsSol) {
        if (!fs || !Array.isArray(fs.position_m)) continue;
        const [fx, fy] = solProjPx(bx + Number(fs.position_m[0] || 0), by + Number(fs.position_m[1] || 0), cx, cy, radPx);
        ctx.strokeStyle = "#8de4dd";
        ctx.lineWidth = 1.3;
        ctx.beginPath();
        ctx.moveTo(fx, fy - 4.5);
        ctx.lineTo(fx + 4.5, fy);
        ctx.lineTo(fx, fy + 4.5);
        ctx.lineTo(fx - 4.5, fy);
        ctx.closePath();
        ctx.stroke();
        drawnOorSol.push(String(fs.ship_id || ""));
      }
      const [spx, spy] = solProjPx(bx + Number(orb.position_m[0] || 0), by + Number(orb.position_m[1] || 0), cx, cy, radPx);
      ctx.fillStyle = "#ffffff";
      ctx.beginPath();
      ctx.arc(spx, spy, 5, 0, Math.PI * 2);
      ctx.fill();
      ctx.strokeStyle = "#4fe3ff";
      ctx.lineWidth = 1.6;
      ctx.beginPath();
      ctx.arc(spx, spy, 8.5, 0, Math.PI * 2);
      ctx.stroke();
      ctx.fillStyle = "#eef4ff";
      ctx.font = "bold 11px monospace";
      ctx.fillText(String(orb.ship_id || activeShipId || "HESPER_01").toUpperCase(), spx + 11, spy - 6);
    }
    mapHitTargets = hitList;
    window.__puMapState = {
      viewMode: "SOL",
      moonFilter,
      panX: mapPanX,
      panY: mapPanY,
      zoom: mapZoom,
      hitTargets: hitList,
      flipMarkerDrawn: flipDrawnSol,
      nearbyShipsDrawn: drawnNearSol,
      outOfRangeShipsDrawn: drawnOorSol,
      nearbyShipsTruncated: truncSol,
      bodyPositions: solBodyPositions,
    };
    ctx.fillStyle = "rgba(141, 228, 221, 0.78)";
    ctx.font = "10px monospace";
    ctx.fillText(`2D SOL · ${mapZoom.toFixed(1)}x · CLICK PLANET SELECT · SWITCH TO PLANET SYSTEM FOR MOONS`, 10, H - 8);
    return;
  }

  // Planet-Moon System View (moving moons orbiting parent planet on shared simulation clock!)
  if (drawSystem && Object.keys(catalogueBodies).length > 0) {
    let sysPlanetId = systemViewPlanetId;
    if (!sysPlanetId || !catalogueBodies[sysPlanetId] || moonsUnderPlanet(sysPlanetId).length === 0) {
      if (moonsUnderPlanet(dstRootPlanet).length > 0) sysPlanetId = dstRootPlanet;
      else if (moonsUnderPlanet(srcRootPlanet).length > 0) sysPlanetId = srcRootPlanet;
      else if (moonsUnderPlanet("saturn").length > 0) sysPlanetId = "saturn";
      else sysPlanetId = primaryBodyId;
    }
    const pSpec = catalogueBodies[sysPlanetId] || body || {};
    const pGm = Number(pSpec.gm_m3_s2 || 0);
    const pRad = Number(pSpec.radius_m || 0);
    const pName = String(pSpec.name || sysPlanetId).toUpperCase();
    const allMoons = moonsUnderPlanet(sysPlanetId);
    const shownMoons = allMoons.filter((m) =>
      moonMatchesFilter(m, moonFilter, primaryBodyId, destBodyId, stationsUnderBody(m.body_id).length > 0)
    );
    let maxRM = Math.max(pRad * 4.0, 1.0e8);
    for (const m of shownMoons) {
      const aM = Number(m.elements?.a_m || 0);
      const e = Number(m.elements?.e || 0);
      maxRM = Math.max(maxRM, aM * (1 + e) * 1.08);
    }
    const radPx = Math.min(W, H) * 0.43 * mapZoom;
    currentMapGeometry = { primaryBodyId: sysPlanetId, bodyRadiusM: pRad, bodyGm: pGm, bodyName: `${pName} SYSTEM`, scale: radPx / maxRM, cx, cy, drawSol: false, drawSystem: true };

    // Reference radial rings
    ctx.strokeStyle = "rgba(114, 212, 232, 0.16)";
    ctx.lineWidth = 1;
    const ringSteps = [0.05, 0.25, 0.60, 1.0];
    for (const fracR of ringSteps) {
      const distM = maxRM * fracR;
      const rr = Math.pow(fracR, 0.36) * radPx;
      ctx.beginPath();
      ctx.arc(cx, cy, rr, 0, Math.PI * 2);
      ctx.stroke();
      ctx.fillStyle = "rgba(141, 228, 221, 0.50)";
      ctx.font = "9px monospace";
      const lblR = distM >= 1e9 ? `${(distM / 1e9).toFixed(1)}M km` : `${(distM / 1e6).toFixed(0)}k km`;
      ctx.fillText(lblR, cx + 4, cy - rr + 10);
    }

    // Central parent planet
    ctx.fillStyle = "#486888";
    ctx.beginPath();
    ctx.arc(cx, cy, 8, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = "rgba(141, 228, 221, 0.85)";
    ctx.lineWidth = 1.6;
    ctx.stroke();
    ctx.fillStyle = "#eef4ff";
    ctx.font = "bold 11px monospace";
    ctx.fillText(pName, cx + 11, cy + 4);

    const moonsDrawn = [];
    const moonPositions = {};
    for (const m of shownMoons) {
      const [mx, my] = stationOrbitPos2d(m, pGm, simS);
      moonPositions[m.body_id] = [mx, my];
      moonsDrawn.push(m.body_id);
      const [px, py] = sysProjPx(mx, my, cx, cy, radPx, maxRM);
      const mSts = stationsUnderBody(m.body_id);
      const mCls = String(m.moon_class || "MAJOR").toUpperCase();
      const isMaj = mCls === "MAJOR" || mSts.length > 0;
      const isProv = mCls === "PROVISIONAL";
      const isRetro = Number(m.elements?.i_rad || 0) > Math.PI * 0.5;
      const isSrc = m.body_id === primaryBodyId;
      const isDst = m.body_id === destBodyId;
      const isInsp = m.body_id === inspectedMoonId;
      const isHov = mapHoverId === `moon:${m.body_id}`;

      // Draw orbit ring for major/active/destination/inspected/hovered moons (avoid 100-line spaghetti)
      if (isMaj || isSrc || isDst || isInsp || isHov) {
        const orbR = Math.hypot(mx, my);
        const rRing = Math.pow(Math.min(maxRM, orbR) / maxRM, 0.36) * radPx;
        ctx.strokeStyle = isDst ? "rgba(255, 184, 77, 0.42)" : (isSrc ? "rgba(98, 245, 168, 0.45)" : (isProv ? "rgba(212, 158, 255, 0.35)" : "rgba(114, 212, 232, 0.20)"));
        ctx.lineWidth = (isSrc || isDst || isInsp || isHov) ? 1.5 : 1.0;
        ctx.setLineDash(isRetro || isProv ? [4, 4] : []);
        ctx.beginPath();
        ctx.arc(cx, cy, rRing, 0, Math.PI * 2);
        ctx.stroke();
        ctx.setLineDash([]);
      }

      const col = isSrc ? "#62f5a8" : (isDst ? "#ffb84d" : (isProv ? "#d49eff" : (isRetro ? "#ff9070" : (isMaj ? "#8de4dd" : "#6f98b8"))));
      const dotR = (isSrc || isDst || isInsp || isHov) ? 5.2 : (isMaj ? 3.8 : 2.3);
      if (isProv || isRetro) {
        ctx.strokeStyle = col;
        ctx.lineWidth = (isInsp || isHov) ? 1.8 : 1.1;
        ctx.beginPath();
        ctx.arc(px, py, dotR, 0, Math.PI * 2);
        ctx.stroke();
      } else {
        ctx.fillStyle = col;
        ctx.beginPath();
        ctx.arc(px, py, dotR, 0, Math.PI * 2);
        ctx.fill();
      }
      if (isDst || isInsp || isHov) {
        ctx.strokeStyle = isDst ? "rgba(255, 198, 92, 0.92)" : "rgba(125, 232, 255, 0.9)";
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.arc(px, py, dotR + 4.5, 0, Math.PI * 2);
        ctx.stroke();
      }

      const showLbl = isMaj || isSrc || isDst || isInsp || isHov || (mapZoom >= 2.2 && !isProv) || (mapZoom >= 3.4);
      if (showLbl) {
        ctx.fillStyle = col;
        ctx.font = isMaj ? "bold 10px monospace" : "9px monospace";
        const tag = mSts.length ? `${String(m.name || m.body_id).toUpperCase()} [${mSts.length}]` : String(m.name || m.body_id).toUpperCase();
        ctx.fillText(tag, px + dotR + 4, py + 3);
      }

      hitList.push({
        kind: "moon",
        id: `moon:${m.body_id}`,
        bodyId: m.body_id,
        stationIds: mSts,
        x: px,
        y: py,
        radius: isMaj ? 14 : 10,
        label: `${String(m.name || m.body_id).toUpperCase()} (${m.designation || mCls}${mSts.length ? ` · ${mSts.length} STN` : ""})`,
      });
    }

    // Draw trajectory in BCI:<sysPlanetId> if present (e.g. Enceladus -> Titan -> Rhea in BCI:saturn!)
    let flipDrawnSys = false;
    if (samples.length > 1 && trajFrame === `BCI:${sysPlanetId}`) {
      const hasPhases = Boolean(samples[0]?.phase);
      let flipPtSys = null;
      const sPts = samples.map((pt) => {
        const [px, py] = sysProjPx(pt.r_m[0], pt.r_m[1], cx, cy, radPx, maxRM);
        const ph = String(pt.phase || "").toUpperCase();
        if (!flipPtSys && (ph === "FLIP" || ph === "BRAKE")) flipPtSys = [px, py];
        return { px, py, ph };
      });
      if (hasPhases) {
        for (let i = 0; i < sPts.length - 1; i += 1) {
          const ph = sPts[i].ph;
          ctx.strokeStyle = ph === "ACCEL" ? "#4fe3ff" : (ph === "BRAKE" ? "#ff904f" : "#7ca8c4");
          ctx.lineWidth = 2.3;
          ctx.beginPath();
          ctx.moveTo(sPts[i].px, sPts[i].py);
          ctx.lineTo(sPts[i + 1].px, sPts[i + 1].py);
          ctx.stroke();
        }
      } else {
        ctx.strokeStyle = "#62f5a8";
        ctx.lineWidth = 2.0;
        ctx.beginPath();
        sPts.forEach((p, idx) => {
          if (idx === 0) ctx.moveTo(p.px, p.py);
          else ctx.lineTo(p.px, p.py);
        });
        ctx.stroke();
      }
      if (flipPtSys) {
        const [fx, fy] = flipPtSys;
        ctx.fillStyle = "#ffc440";
        ctx.beginPath();
        ctx.moveTo(fx, fy - 6);
        ctx.lineTo(fx + 6, fy);
        ctx.lineTo(fx, fy + 6);
        ctx.lineTo(fx - 6, fy);
        ctx.closePath();
        ctx.fill();
        ctx.fillStyle = "#ffd15c";
        ctx.font = "bold 10px monospace";
        ctx.fillText("◆ FLIP", fx + 9, fy - 4);
        flipDrawnSys = true;
      }
    }

    // Draw player ship if inside this planet system
    if (orb && Array.isArray(orb.position_m) && (primaryBodyId === sysPlanetId || bodyAncestorsHas(primaryBodyId, sysPlanetId))) {
      let rxS = Number(orb.position_m[0] || 0);
      let ryS = Number(orb.position_m[1] || 0);
      if (primaryBodyId !== sysPlanetId && catalogueBodies[primaryBodyId]) {
        const [mx, my] = stationOrbitPos2d(catalogueBodies[primaryBodyId], pGm, simS);
        rxS += mx;
        ryS += my;
      }
      const [spx, spy] = sysProjPx(rxS, ryS, cx, cy, radPx, maxRM);
      ctx.fillStyle = "#ffffff";
      ctx.beginPath();
      ctx.arc(spx, spy, 5, 0, Math.PI * 2);
      ctx.fill();
      ctx.strokeStyle = "#4fe3ff";
      ctx.lineWidth = 1.6;
      ctx.beginPath();
      ctx.arc(spx, spy, 8.5, 0, Math.PI * 2);
      ctx.stroke();
      ctx.fillStyle = "#eef4ff";
      ctx.font = "bold 11px monospace";
      ctx.fillText(String(orb.ship_id || activeShipId || "HESPER_01").toUpperCase(), spx + 11, spy - 6);
    }

    const inspEl = $("puMoonInspectReadout");
    if (inspEl) {
      inspEl.hidden = false;
      const inspBd = inspectedMoonId && catalogueBodies[inspectedMoonId]?.parent_id === sysPlanetId ? catalogueBodies[inspectedMoonId] : null;
      inspEl.textContent = inspBd
        ? formatMoonInspection(inspBd, simS)
        : `${pName} SYSTEM · Showing ${shownMoons.length} / ${allMoons.length} natural moons (${moonFilter}) · Click any moon to inspect provenance & orbital elements`;
    }

    mapHitTargets = hitList;
    window.__puMapState = {
      viewMode: "SYSTEM",
      systemPlanetId: sysPlanetId,
      moonFilter,
      totalPlanetMoons: allMoons.length,
      moonsDrawn,
      moonPositions,
      panX: mapPanX,
      panY: mapPanY,
      zoom: mapZoom,
      hitTargets: hitList,
      flipMarkerDrawn: flipDrawnSys,
    };
    ctx.fillStyle = "rgba(141, 228, 221, 0.82)";
    ctx.font = "10px monospace";
    ctx.fillText(`2D ${pName} SYSTEM · ${shownMoons.length}/${allMoons.length} MOONS (${moonFilter}) · ${mapZoom.toFixed(1)}x`, 10, H - 8);
    return;
  }

  if ($("puMoonInspectReadout") && !inspectedMoonId) {
    $("puMoonInspectReadout").hidden = true;
  }

  const localStations = Object.values(catalogueStations)
    .filter((s) => s.public_visible !== false && s.parent_body_id === primaryBodyId)
    .sort((a, b) => a.station_id.localeCompare(b.station_id));

  let extentM = Math.max(bodyRadiusM * 1.8, 1);
  for (const s of localStations) {
    const el = s.elements || {};
    extentM = Math.max(extentM, Number(el.a_m || 0) * (1 + Number(el.e || 0)));
  }
  const rShip = orb && Array.isArray(orb.position_m) ? Math.hypot(orb.position_m[0], orb.position_m[1]) : 0;
  if (rShip > 0) extentM = Math.max(extentM, rShip);
  if (extentM <= 10) extentM = 1_150_000.0;

  const scale = ((Math.min(W, H) * (W < 480 ? 0.34 : 0.41)) / (extentM * 1.12)) * mapZoom;
  currentMapGeometry = { primaryBodyId, bodyRadiusM, bodyGm, bodyName, scale, cx, cy, drawSol: false };

  // Polar reference axes
  ctx.strokeStyle = "rgba(114, 212, 232, 0.12)";
  ctx.lineWidth = 1;
  const maxR = extentM * scale * 1.06;
  ctx.beginPath();
  ctx.moveTo(cx - maxR, cy);
  ctx.lineTo(cx + maxR, cy);
  ctx.moveTo(cx, cy - maxR);
  ctx.lineTo(cx, cy + maxR);
  ctx.stroke();

  const palette = ["#62f5a8", "#ffb84d", "#4fe3ff", "#d49eff"];

  // Dynamic orbital ellipses/tracks from paged catalogue elements
  localStations.forEach((st, idx) => {
    const el = st.elements || {};
    const aM = Number(el.a_m || 0);
    if (aM <= 0) return;
    const ecc = Math.max(0, Math.min(0.99, Number(el.e || 0)));
    const inc = Number(el.i_rad || 0);
    const raan = Number(el.raan_rad || 0);
    const argp = Number(el.argp_rad || 0);
    const cO = Math.cos(raan);
    const sO = Math.sin(raan);
    const co = Math.cos(argp);
    const so = Math.sin(argp);
    const ci = Math.cos(inc);
    const p1 = cO * co - sO * so * ci;
    const p2 = sO * co + cO * so * ci;
    const q1 = -cO * so - sO * co * ci;
    const q2 = -sO * so + cO * co * ci;
    const sq = Math.sqrt(Math.max(0, 1 - ecc * ecc));
    const col = palette[idx % palette.length];
    const isSel = st.station_id === selectedDestId;
    ctx.strokeStyle = col;
    ctx.globalAlpha = isSel ? 0.72 : 0.30;
    ctx.lineWidth = isSel ? 2.1 : 1.3;
    ctx.beginPath();
    const steps = 72;
    for (let k = 0; k <= steps; k += 1) {
      const E = (k / steps) * 2 * Math.PI;
      const xp = aM * (Math.cos(E) - ecc);
      const yp = aM * sq * Math.sin(E);
      const px = cx + (p1 * xp + q1 * yp) * scale;
      const py = cy - (p2 * xp + q2 * yp) * scale;
      if (k === 0) ctx.moveTo(px, py);
      else ctx.lineTo(px, py);
    }
    ctx.stroke();
    ctx.globalAlpha = 1.0;
  });

  // Central primary body from catalogue
  const placedLabels = [];
  const placedObstacles = [];
  window.__puCanvasLabelBoxes = placedLabels;
  function placeCanvasLabel(text, anchorX, anchorY, font, color, preferAlign = "left", dx = 11, dy = 4) {
    ctx.font = font;
    const tw = Math.ceil(ctx.measureText(text).width);
    const th = font.includes("10px") ? 12 : 14;
    const pad = 4;
    const candidates = [
      [preferAlign === "right" ? anchorX - dx - tw : anchorX + dx, anchorY + dy - th + 2],
      [preferAlign === "right" ? anchorX + dx : anchorX - dx - tw, anchorY + dy - th + 2],
      [anchorX - tw * 0.5, anchorY - 22 - th * 0.5],
      [anchorX - tw * 0.5, anchorY + 20],
      [anchorX - tw * 0.5, anchorY - 38 - th * 0.5],
      [anchorX - tw * 0.5, anchorY + 36],
      [anchorX + dx, anchorY - 24],
      [anchorX - dx - tw, anchorY + 24],
      [anchorX - tw * 0.5, anchorY - 54],
      [anchorX - tw * 0.5, anchorY + 52],
      [anchorX + dx, anchorY + 38],
      [anchorX - dx - tw, anchorY - 38],
      [anchorX - tw * 0.5, anchorY - 72],
      [anchorX - tw * 0.5, anchorY + 70],
      [6, anchorY - 24],
      [Math.max(6, W - tw - 6), anchorY - 24],
      [6, anchorY + 26],
      [Math.max(6, W - tw - 6), anchorY + 26],
      [anchorX - tw * 0.5, anchorY - 94],
      [anchorX - tw * 0.5, anchorY + 90],
      [6, 10],
      [Math.max(6, W - tw - 6), 10],
      [6, Math.max(8, H - th - 20)],
      [Math.max(6, W - tw - 6), Math.max(8, H - th - 20)],
    ];
    let best = null;
    for (const [rxRaw, ryRaw] of candidates) {
      const rx = Math.max(6, Math.min(Math.max(6, W - tw - 6), rxRaw));
      const ry = Math.max(8, Math.min(Math.max(8, H - th - 6), ryRaw));
      const box = { text, x: rx, y: ry, w: tw, h: th };
      const hitsLabel = placedLabels.some(
        (b) => !(box.x + box.w + pad <= b.x || b.x + b.w + pad <= box.x || box.y + box.h + pad <= b.y || b.y + b.h + pad <= box.y)
      );
      const hitsObs = placedObstacles.some(
        (b) => !(box.x + box.w + 2 <= b.x || b.x + b.w + 2 <= box.x || box.y + box.h + 2 <= b.y || b.y + b.h + 2 <= box.y)
      );
      if (!hitsLabel && !hitsObs) {
        best = box;
        break;
      }
      if (!hitsLabel && !best) best = box;
    }
    if (!best) {
      const rx = Math.max(6, Math.min(Math.max(6, W - tw - 6), candidates[0][0]));
      const ry = Math.max(8, Math.min(Math.max(8, H - th - 6), candidates[0][1]));
      best = { text, x: rx, y: ry, w: tw, h: th };
    }
    placedLabels.push(best);
    ctx.fillStyle = color;
    ctx.textAlign = "left";
    ctx.fillText(text, best.x, best.y + th - 2);
  }

  if (bodyRadiusM > 0) {
    const rPx = Math.max(8, bodyRadiusM * scale);
    const grad = ctx.createRadialGradient(cx - rPx * 0.3, cy - rPx * 0.3, rPx * 0.1, cx, cy, rPx);
    grad.addColorStop(0, "#7f8c9b");
    grad.addColorStop(0.7, "#3a4554");
    grad.addColorStop(1, "#18202c");
    ctx.fillStyle = grad;
    ctx.beginPath();
    ctx.arc(cx, cy, rPx, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = "rgba(180, 210, 235, 0.55)";
    ctx.lineWidth = 1.6;
    ctx.stroke();
    ctx.fillStyle = "#eef4ff";
    ctx.font = "bold 12px monospace";
    const bodyW = Math.ceil(ctx.measureText(bodyName).width);
    ctx.textAlign = "center";
    ctx.fillText(bodyName, cx, cy - 3);
    ctx.fillStyle = "#9ab6d1";
    ctx.font = "11px monospace";
    const radText = `R = ${(bodyRadiusM / 1000).toFixed(1)} km`;
    const radW = Math.ceil(ctx.measureText(radText).width);
    ctx.fillText(radText, cx, cy + 12);
    ctx.textAlign = "left";
    const capW = Math.max(bodyW, radW);
    placedLabels.push({ text: bodyName, x: cx - capW * 0.5, y: cy - 16, w: capW, h: 32 });
  } else if (!localStations.length) {
    ctx.fillStyle = "#8de4dd";
    ctx.font = "bold 12px monospace";
    ctx.textAlign = "center";
    ctx.fillText("LOADING CATALOGUE…", cx, cy);
    ctx.textAlign = "left";
  }



  // Moving stations positioned by authoritative server pose or catalogue Kepler orbit
  const berthRankMap = { SMALL: 1, MEDIUM: 2, LARGE: 3, CAPITAL: 4 };
  const berthShortMap = { SMALL: "SML", MEDIUM: "MED", LARGE: "LRG", CAPITAL: "CAP" };
  const foMapSnap = latestState?.fleet_ops || {};
  const shipBerthCls = String(latestFleetOps?.hull_berth_size || foMapSnap.hull_berth_size || "MEDIUM").toUpperCase();
  const shipBerthRank = berthRankMap[shipBerthCls] || 2;
  const stBerthClasses = Object.assign({}, foMapSnap.station_berth_classes || {});
  if (Array.isArray(latestFleetOps?.station_berths)) {
    for (const sb of latestFleetOps.station_berths) {
      if (sb?.station_id && sb?.max_berth_size) stBerthClasses[sb.station_id] = sb.max_berth_size;
    }
  }
  const tenderReadySid = String(latestFleetOps?.tender_ready_station?.station_id || "");

  localStations.forEach((st, idx) => {
    const hubVis = stationServicesById[st.station_id]?.hub_visual;
    const col = hubVis?.accent_hex || palette[idx % palette.length];
    const isSel = st.station_id === selectedDestId;
    const isHov = mapHoverId === `station:${st.station_id}`;
    const [sxM, syM] = resolveStationPose2d(st, bodyGm, simS);
    const px = cx + sxM * scale;
    const py = cy - syM * scale;
    if (hubVis?.shortage_alert) {
      ctx.save();
      ctx.strokeStyle = "rgba(255, 93, 93, 0.85)";
      ctx.lineWidth = 1.6;
      ctx.setLineDash([3, 3]);
      ctx.beginPath();
      ctx.arc(px, py, 13, 0, Math.PI * 2);
      ctx.stroke();
      ctx.restore();
    } else if (Array.isArray(hubVis?.commissioned_modules) && hubVis.commissioned_modules.length > 0) {
      ctx.save();
      ctx.strokeStyle = col;
      ctx.lineWidth = 1.3;
      ctx.beginPath();
      ctx.moveTo(px, py - 11);
      ctx.lineTo(px + 11, py);
      ctx.lineTo(px, py + 11);
      ctx.lineTo(px - 11, py);
      ctx.closePath();
      ctx.stroke();
      ctx.restore();
    }
    const stBCls = String(stBerthClasses[st.station_id] || "").toUpperCase();
    const stBRank = berthRankMap[stBCls] || 4;
    const needsTender = Boolean(stBCls) && shipBerthRank > stBRank;
    const showTenderRing = needsTender || (tenderReadySid && tenderReadySid === st.station_id);
    if (showTenderRing) {
      const tRadPx = Math.max(15, 2500 * scale);
      ctx.save();
      ctx.strokeStyle = needsTender ? "rgba(255, 184, 77, 0.72)" : "rgba(98, 245, 168, 0.65)";
      ctx.lineWidth = 1.4;
      ctx.setLineDash([4, 3]);
      ctx.beginPath();
      ctx.arc(px, py, tRadPx, 0, Math.PI * 2);
      ctx.stroke();
      ctx.restore();
    }
    const half = isSel || isHov ? 6 : 5;
    ctx.fillStyle = needsTender ? "#ffb84d" : col;
    ctx.fillRect(px - half, py - half, half * 2, half * 2);
    ctx.strokeStyle = needsTender ? "#ffb84d" : col;
    ctx.globalAlpha = isSel || isHov ? 0.95 : 0.45;
    ctx.lineWidth = isSel || isHov ? 1.9 : 1.2;
    ctx.beginPath();
    ctx.arc(px, py, isSel || isHov ? 11.5 : 9, 0, Math.PI * 2);
    ctx.stroke();
    ctx.globalAlpha = 1.0;
    placedObstacles.push({ x: px - 12, y: py - 12, w: 24, h: 24 });
    const stLbl = sanitizeDisplayName(st.name || st.station_id).toUpperCase();
    const stDispLbl = stBCls ? `${stLbl} [${berthShortMap[stBCls] || stBCls}]` : stLbl;
    hitList.push({
      kind: "station",
      id: `station:${st.station_id}`,
      stationId: st.station_id,
      x: px,
      y: py,
      radius: 16,
      label: stLbl,
    });
    const flipLbl = px > W * 0.62;
    placeCanvasLabel(stDispLbl, px, py, "bold 11px monospace", needsTender ? "#ffb84d" : col, flipLbl ? "right" : "left", 11, 4);
  });

  // Track J: Phase-B 2D Orbital Overlays (Slingshot Race Gates, Convoy Escort 15 km Umbrella, Science Survey Site)
  let raceGatesDrawn = 0;
  let escortUmbrellaDrawn = false;
  const raceBodyId = String(latestFleetOps?.active_race?.body_id || foMapSnap.active_race_body_id || "").toLowerCase();
  const raceGates = Array.isArray(latestFleetOps?.active_race?.gates)
    ? latestFleetOps.active_race.gates
    : (Array.isArray(foMapSnap.active_race_gates) ? foMapSnap.active_race_gates : []);
  const raceNextIdx = Number(latestFleetOps?.active_race?.next_gate_index ?? foMapSnap.active_race_next_gate_idx ?? 0);
  if (raceGates.length > 0 && (!raceBodyId || raceBodyId === primaryBodyId)) {
    ctx.save();
    ctx.strokeStyle = "rgba(255, 209, 92, 0.55)";
    ctx.lineWidth = 1.6;
    ctx.setLineDash([6, 4]);
    ctx.beginPath();
    raceGates.forEach((g, idx) => {
      const pos = Array.isArray(g.position_bci_m) ? g.position_bci_m : [0, 0, 0];
      const gx = cx + Number(pos[0] || 0) * scale;
      const gy = cy - Number(pos[1] || 0) * scale;
      if (idx === 0) ctx.moveTo(gx, gy);
      else ctx.lineTo(gx, gy);
    });
    ctx.stroke();
    ctx.restore();
    raceGates.forEach((g, idx) => {
      const pos = Array.isArray(g.position_bci_m) ? g.position_bci_m : [0, 0, 0];
      const gx = cx + Number(pos[0] || 0) * scale;
      const gy = cy - Number(pos[1] || 0) * scale;
      const gr = Math.max(7.5, Math.min(22, Number(g.radius_m || 1800) * scale));
      const isNext = idx === raceNextIdx;
      const isDone = idx < raceNextIdx;
      const gCol = isNext ? "#ffd15c" : (isDone ? "#62f5a8" : "rgba(255, 209, 92, 0.65)");
      ctx.strokeStyle = gCol;
      ctx.lineWidth = isNext ? 2.4 : 1.5;
      ctx.beginPath();
      ctx.arc(gx, gy, gr, 0, Math.PI * 2);
      ctx.stroke();
      if (isNext) {
        ctx.strokeStyle = "rgba(255, 209, 92, 0.45)";
        ctx.lineWidth = 1.2;
        ctx.beginPath();
        ctx.arc(gx, gy, gr + 5, 0, Math.PI * 2);
        ctx.stroke();
      }
      placeCanvasLabel(`G${idx + 1}${isNext ? " NEXT" : ""}`, gx, gy, "bold 10px monospace", gCol, gx > W * 0.65 ? "right" : "left", gr + 5, 3);
      raceGatesDrawn += 1;
    });
  }

  const escBodyId = String(foMapSnap.active_escort_body_id || "").toLowerCase();
  const escConvPos = Array.isArray(foMapSnap.active_escort_convoy_pos_m) ? foMapSnap.active_escort_convoy_pos_m : null;
  if (escConvPos && (!escBodyId || escBodyId === primaryBodyId)) {
    const ex = cx + Number(escConvPos[0] || 0) * scale;
    const ey = cy - Number(escConvPos[1] || 0) * scale;
    const er = Math.max(16, 15000 * scale);
    ctx.save();
    ctx.strokeStyle = "rgba(98, 245, 168, 0.72)";
    ctx.fillStyle = "rgba(98, 245, 168, 0.08)";
    ctx.lineWidth = 1.6;
    ctx.setLineDash([5, 4]);
    ctx.beginPath();
    ctx.arc(ex, ey, er, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();
    ctx.restore();
    placeCanvasLabel("ESCORT 15KM", ex, ey, "bold 10px monospace", "#62f5a8", ex > W * 0.65 ? "right" : "left", er + 4, -4);
    escortUmbrellaDrawn = true;
  }

  const svBodyId = String(foMapSnap.active_survey_body_id || "").toLowerCase();
  const svPos = Array.isArray(foMapSnap.active_survey_pos_m) ? foMapSnap.active_survey_pos_m : null;
  if (svPos && (!svBodyId || svBodyId === primaryBodyId)) {
    const vx = cx + Number(svPos[0] || 0) * scale;
    const vy = cy - Number(svPos[1] || 0) * scale;
    ctx.strokeStyle = "#d49eff";
    ctx.lineWidth = 1.8;
    ctx.beginPath();
    ctx.moveTo(vx, vy - 7);
    ctx.lineTo(vx + 7, vy);
    ctx.lineTo(vx, vy + 7);
    ctx.lineTo(vx - 7, vy);
    ctx.closePath();
    ctx.stroke();
    placeCanvasLabel("SURVEY", vx, vy, "bold 10px monospace", "#d49eff", vx > W * 0.65 ? "right" : "left", 10, 4);
  }

  // Active or selected trajectory arc in active local frame
  let flipDrawnLocal = false;
  if (samples.length > 1 && (!trajFrame || trajFrame === `BCI:${primaryBodyId}`)) {
    const hasPhases = Boolean(samples[0]?.phase);
    let flipPtLoc = null;
    const lPts = samples.map((pt) => {
      const px = cx + pt.r_m[0] * scale;
      const py = cy - pt.r_m[1] * scale;
      const ph = String(pt.phase || "").toUpperCase();
      if (!flipPtLoc && (ph === "FLIP" || ph === "BRAKE")) {
        flipPtLoc = [px, py];
      }
      return { px, py, ph };
    });
    if (hasPhases) {
      for (let i = 0; i < lPts.length - 1; i += 1) {
        const ph = lPts[i].ph;
        ctx.strokeStyle = ph === "ACCEL" ? "#4fe3ff" : (ph === "BRAKE" ? "#ff904f" : "#7ca8c4");
        ctx.setLineDash(ph === "COAST" ? [5, 4] : []);
        ctx.lineWidth = ph === "COAST" ? 1.8 : 2.5;
        ctx.beginPath();
        ctx.moveTo(lPts[i].px, lPts[i].py);
        ctx.lineTo(lPts[i + 1].px, lPts[i + 1].py);
        ctx.stroke();
      }
      ctx.setLineDash([]);
    } else {
      ctx.strokeStyle = "#62f5a8";
      ctx.setLineDash([6, 4]);
      ctx.lineWidth = 2.2;
      ctx.beginPath();
      lPts.forEach((p, idx) => {
        if (idx === 0) ctx.moveTo(p.px, p.py);
        else ctx.lineTo(p.px, p.py);
      });
      ctx.stroke();
      ctx.setLineDash([]);
    }

    const b1 = samples[0];
    const b2 = samples[samples.length - 1];
    for (const [pt, lbl, col] of [[b1, hasPhases ? "ACCEL" : "B1", hasPhases ? "#4fe3ff" : "#62f5a8"], [b2, hasPhases ? "ARRIVE" : "B2", "#ffb84d"]]) {
      const bx = cx + pt.r_m[0] * scale;
      const by = cy - pt.r_m[1] * scale;
      ctx.fillStyle = col;
      ctx.beginPath();
      ctx.arc(bx, by, 4.5, 0, Math.PI * 2);
      ctx.fill();
      placeCanvasLabel(lbl, bx, by, "bold 10px monospace", col, bx > W * 0.72 ? "right" : "left", 7, -5);
    }
    if (flipPtLoc) {
      const [fx, fy] = flipPtLoc;
      const dSz = 6.5;
      ctx.fillStyle = "#ffc440";
      ctx.beginPath();
      ctx.moveTo(fx, fy - dSz);
      ctx.lineTo(fx + dSz, fy);
      ctx.lineTo(fx, fy + dSz);
      ctx.lineTo(fx - dSz, fy);
      ctx.closePath();
      ctx.fill();
      placedObstacles.push({ x: fx - 9, y: fy - 9, w: 18, h: 18 });
      placeCanvasLabel("◆ FLIP", fx, fy, "bold 10px monospace", "#ffd15c", fx > W * 0.68 ? "right" : "left", 10, -5);
      flipDrawnLocal = true;
    }
  }

  // Player ship position, current altitude circle & velocity vector
  if (orb && Array.isArray(orb.position_m)) {
    if (rShip > bodyRadiusM) {
      ctx.strokeStyle = "rgba(79, 227, 255, 0.18)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.arc(cx, cy, rShip * scale, 0, Math.PI * 2);
      ctx.stroke();
    }
    const sx = cx + orb.position_m[0] * scale;
    const sy = cy - orb.position_m[1] * scale;
    const vx = orb.velocity_mps[0] || 0;
    const vy = orb.velocity_mps[1] || 0;
    const vmag = Math.hypot(vx, vy) || 1;
    ctx.strokeStyle = "#4fe3ff";
    ctx.lineWidth = 2.2;
    ctx.beginPath();
    ctx.moveTo(sx, sy);
    ctx.lineTo(sx + (vx / vmag) * 30, sy - (vy / vmag) * 30);
    ctx.stroke();

    ctx.fillStyle = "#ffffff";
    ctx.beginPath();
    ctx.arc(sx, sy, 5.5, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = "#4fe3ff";
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    ctx.arc(sx, sy, 9, 0, Math.PI * 2);
    ctx.stroke();
    placedObstacles.push({ x: sx - 12, y: sy - 12, w: 24, h: 24 });
    const shLbl = prettyToken(orb.ship_id || activeShipId || "hesper_01").toUpperCase();
    const flipSh = sx > W * 0.65;
    placeCanvasLabel(shLbl, sx, sy, "bold 12px monospace", "#eef4ff", flipSh ? "right" : "left", 12, -8);
  }

  // Permitted ships from authoritative bridge_view (strict A21 FoW preserved by server)
  const bvLoc = latestState?.bridge_view || {};
  const nearShipsLoc = Array.isArray(bvLoc.nearby_ships) ? bvLoc.nearby_ships : [];
  const oorShipsLoc = Array.isArray(bvLoc.fleet_contacts_out_of_range) ? bvLoc.fleet_contacts_out_of_range : [];
  const truncLoc = Number(bvLoc.nearby_ships_truncated || 0);
  const rangeKmLoc = Math.round(Number(bvLoc.nearby_ships_range_m || 100000) / 1000);
  const drawnNearLoc = [];
  const drawnOorLoc = [];

  if (orb && Array.isArray(orb.position_m)) {
    for (const ns of nearShipsLoc) {
      if (!ns || !Array.isArray(ns.rel_position_m)) continue;
      const nsid = String(ns.ship_id || "");
      if (!nsid) continue;
      const nxM = Number(orb.position_m[0] || 0) + Number(ns.rel_position_m[0] || 0);
      const nyM = Number(orb.position_m[1] || 0) + Number(ns.rel_position_m[1] || 0);
      const npx = cx + nxM * scale;
      const npy = cy - nyM * scale;
      const occ = Boolean(ns.occluded);
      const col = occ ? "#ffb84d" : "#62f5a8";
      const dSz = 5.5;
      ctx.fillStyle = col;
      ctx.beginPath();
      ctx.moveTo(npx, npy - dSz);
      ctx.lineTo(npx + dSz, npy);
      ctx.lineTo(npx, npy + dSz);
      ctx.lineTo(npx - dSz, npy);
      ctx.closePath();
      ctx.fill();
      if (occ) {
        ctx.strokeStyle = "rgba(255, 184, 77, 0.85)";
        ctx.setLineDash([3, 2]);
        ctx.lineWidth = 1.4;
        ctx.beginPath();
        ctx.arc(npx, npy, 9.5, 0, Math.PI * 2);
        ctx.stroke();
        ctx.setLineDash([]);
      }
      placedObstacles.push({ x: npx - 9, y: npy - 9, w: 18, h: 18 });
      const nm = prettyToken(nsid).toUpperCase();
      const distTxt = Number(ns.range_m || 0) >= 1000
        ? `${(Number(ns.range_m || 0) / 1000).toFixed(1)} km`
        : `${Number(ns.range_m || 0).toFixed(0)} m`;
      const occNote = occ ? ` [OCC:${prettyToken(String(ns.occluded_by || "").replace(/^(station|body):/, "")).toUpperCase()}]` : "";
      const lbl = occ ? `${nm} [OCC]` : nm;
      placeCanvasLabel(lbl, npx, npy, "bold 10px monospace", col, npx > W * 0.65 ? "right" : "left", 11, 14);
      hitList.push({
        kind: "ship",
        id: `ship:${nsid}`,
        shipId: nsid,
        x: npx,
        y: npy,
        radius: 14,
        label: `${nm} (${distTxt})`,
        detail: `CONTACT ${nm} · ${distTxt} · ${prettyToken(ns.fidelity || "ACTIVE").toUpperCase()}${occNote}`,
      });
      drawnNearLoc.push(nsid);
    }
  }

  for (const fs of oorShipsLoc) {
    if (!fs || !Array.isArray(fs.position_m)) continue;
    const fsid = String(fs.ship_id || "");
    if (!fsid) continue;
    const fx = cx + Number(fs.position_m[0] || 0) * scale;
    const fy = cy - Number(fs.position_m[1] || 0) * scale;
    const col = "#8de4dd";
    const dSz = 5.0;
    ctx.strokeStyle = col;
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    ctx.moveTo(fx, fy - dSz);
    ctx.lineTo(fx + dSz, fy);
    ctx.lineTo(fx, fy + dSz);
    ctx.lineTo(fx - dSz, fy);
    ctx.closePath();
    ctx.stroke();
    placedObstacles.push({ x: fx - 8, y: fy - 8, w: 16, h: 16 });
    const nm = prettyToken(fsid).toUpperCase();
    const distKm = (Number(fs.range_m || 0) / 1000).toFixed(1);
    const lbl = W < 480 ? `${nm} (>${rangeKmLoc}k)` : `${nm} (>${rangeKmLoc}km)`;
    placeCanvasLabel(lbl, fx, fy, "bold 10px monospace", col, fx > W * 0.62 ? "right" : "left", 10, 14);
    hitList.push({
      kind: "ship",
      id: `ship:${fsid}`,
      shipId: fsid,
      x: fx,
      y: fy,
      radius: 14,
      label: `${nm} (${distKm} km · OUT OF RANGE)`,
      detail: `FLEET CONTACT ${nm} · ${distKm} km (OUT OF ${rangeKmLoc} km TACTICAL RANGE)`,
    });
    drawnOorLoc.push(fsid);
  }

  mapHitTargets = hitList;
  window.__puMapState = {
    panX: mapPanX,
    panY: mapPanY,
    zoom: mapZoom,
    hitTargets: hitList,
    flipMarkerDrawn: flipDrawnLocal,
    nearbyShipsDrawn: drawnNearLoc,
    outOfRangeShipsDrawn: drawnOorLoc,
    nearbyShipsTruncated: truncLoc,
    raceGatesDrawn,
    escortUmbrellaDrawn,
  };
  if (Math.abs(mapZoom - 1.0) > 0.02 || Math.hypot(mapPanX, mapPanY) > 2 || truncLoc > 0) {
    ctx.fillStyle = truncLoc > 0 ? "#ffb84d" : "rgba(141, 228, 221, 0.78)";
    ctx.font = "10px monospace";
    const truncTag = truncLoc > 0 ? ` · TRUNCATED (+${truncLoc} WIRE)` : "";
    ctx.fillText(`2D LOCAL · ${mapZoom.toFixed(1)}x${truncTag}`, 10, H - 8);
  }
}

function updateClockUi(clk) {
  if (!clk) return;
  const simS = Number(clk.sim_time_ns || 0) / 1e9;
  const rawRate = Number(clk.rate?.num ?? clk.rate_num ?? 1);
  const paused = Boolean(clk.paused) || rawRate === 0;
  const rateNum = paused ? 0 : rawRate;
  $("puClockPill").textContent = `T+${fmtTime(simS)} · ${paused ? "PAUSED" : `${rateNum}x`}`;
  document.querySelectorAll("[data-rate]").forEach((btn) => {
    const r = Number(btn.dataset.rate);
    btn.classList.toggle("active-rate", r === rateNum);
  });
  document.querySelectorAll("[data-simple-rate]").forEach((btn) => {
    const r = Number(btn.dataset.simpleRate);
    btn.classList.toggle("active-rate", r === rateNum);
  });
  const sClkRow = $("puSimpleClockRow");
  if (sClkRow) sClkRow.hidden = !Boolean(adminToken);
}

function isObserverReadOnly() {
  const shipEntry = (availableShips || []).find((s) => s && s.ship_id === activeShipId);
  if (shipEntry && shipEntry.controllable === false) return true;
  const role = String(latestState?.access_role || latestState?.ship_role || "").toUpperCase();
  return role === "OBSERVER";
}

function renderSeats(seatOwners) {
  const row = $("puSeatsRow");
  if (!row) return;
  const seats = ["helm", "engineering", "ops", "tactical"];
  row.replaceChildren(...seats.map((seat) => {
    const owner = seatOwners?.[seat];
    return mkEl("span", {
      className: `pill mono ${owner ? "green" : "muted"}`,
      textContent: `${prettyToken(seat)}: ${owner ? prettyToken(String(owner).split(":")[0]) : "Open"}`,
    });
  }));
  const myAcct = String(latestUniverse?.principal?.account_id || "");
  const helmOwner = String(seatOwners?.helm || "");
  const mine = Boolean(myAcct && helmOwner && (helmOwner === myAcct || helmOwner.startsWith(`${myAcct}:`)));
  const obsRo = isObserverReadOnly();
  $("puClaimHelmBtn").disabled = mine || obsRo;
  $("puClaimHelmBtn").textContent = mine ? "Helm · Held" : "Claim Helm";
  $("puReleaseHelmBtn").disabled = !mine || obsRo;
  const roleReason = $("puHelmRoleReason");
  if (roleReason) {
    if (obsRo) {
      roleReason.textContent = "View only. Only authorized crew can claim Helm.";
      roleReason.hidden = false;
    } else if (helmOwner && !mine) {
      roleReason.textContent = `Helm currently held by ${prettyToken(helmOwner.split(":")[0])}.`;
      roleReason.hidden = false;
    } else {
      roleReason.textContent = "";
      roleReason.hidden = true;
    }
  }
}

function renderGrants(data) {
  const box = $("puGrantsBox");
  const listEl = $("puGrantsList");
  const acctSel = $("puGrantAcctInput");
  if (!box || !listEl || !acctSel) return;
  if (!data?.can_manage) {
    box.hidden = true;
    listEl.dataset.sig = "";
    acctSel.dataset.sig = "";
    return;
  }
  box.hidden = false;
  const grants = Array.isArray(data.grants) ? data.grants : [];
  const gSig = `${activeShipId}|${grants.map((g) => `${g.grant_id || ""}:${g.account_id}:${g.role}`).join(",")}`;
  if (listEl.dataset.sig !== gSig) {
    listEl.dataset.sig = gSig;
    listEl.replaceChildren(...(grants.length
      ? grants.map((g) => mkEl("span", { className: "pill mono" },
          `${g.account_id} (${g.role}) `,
          g.role === "OWNER" ? "" : mkEl("button", {
            type: "button",
            className: "btn danger",
            style: "padding:4px 8px;min-inline-size:2.25rem;min-block-size:2.25rem;",
            "aria-label": `Revoke grant for ${g.account_id}`,
            textContent: "×",
            onClick: async () => {
              const res = await api(`/api/v2/ships/${activeShipId}/grants/${encodeURIComponent(g.grant_id)}`, { method: "DELETE" });
              setStatusMsg(res.status === 200 ? `Revoked ${g.account_id}` : `Revoke failed (${res.status})`, res.status !== 200);
              await refreshAll({ forceState: true, includeSecondary: true });
            },
          })
        ))
      : [mkEl("span", { className: "pill muted", textContent: "OWNER ONLY" })]
    ));
  }
  const members = Array.isArray(data.members) ? data.members : [];
  const memSig = `${activeShipId}|${members.map((m) => `${m.account_id}:${m.display_name || ""}`).join(",")}`;
  if (acctSel.dataset.sig !== memSig) {
    acctSel.dataset.sig = memSig;
    const prevVal = acctSel.value;
    acctSel.replaceChildren(...members.map((m) =>
      mkEl("option", { value: m.account_id, textContent: `${m.display_name || m.account_id} (${m.account_id})` })
    ));
    if (prevVal && [...acctSel.options].some((o) => o.value === prevVal)) {
      acctSel.value = prevVal;
    }
  }
}

function renderState() {
  if (!latestState) return;
  updateClockUi(latestState.clock);
  const isAdvUi = document.documentElement.dataset.puUiMode === "advanced";
  $("puFramePill").textContent = frameLabel(latestState.orbital_state?.frame_id || latestState.frame?.id || "BCI:ceres", isAdvUi);
  $("puShipPill").textContent = prettyToken(latestState.ship_id || activeShipId || "hesper_01").toUpperCase();

  const orb = latestState.orbital_state || {};
  const eng = orb.engineering || {};
  const abs = latestState.absence_summary || {};
  const ap = latestState.active_plan;

  const primaryBodyId = framePrimaryBodyId(orb.frame_id || latestState.frame?.id || "BCI:ceres");
  const bodySpec = catalogueBodies[primaryBodyId] || null;
  const bodyRadiusM = bodySpec ? Number(bodySpec.radius_m || 0) : 0;
  const bodyGm = bodySpec ? Number(bodySpec.gm_m3_s2 || 0) : 0;
  const mapTitle = $("puMapTitle");
  if (mapTitle && bodySpec) {
    const isAdv = document.documentElement.dataset.puUiMode === "advanced";
    const bName = String(bodySpec.name || prettyToken(primaryBodyId));
    mapTitle.textContent = isAdv
      ? `Sol navigation · ${bName} (${catalogueVersion || "Catalogue"})`
      : `Sol navigation · ${bName}`;
  }

  const rMag = orb.position_m ? Math.hypot(...orb.position_m) : 0;
  const vMag = orb.velocity_mps ? Math.hypot(...orb.velocity_mps) : 0;
  const altKm = bodyRadiusM > 0 ? Math.max(0, (rMag - bodyRadiusM) / 1000) : null;
  const periodMin = (bodyGm > 0 && rMag > bodyRadiusM) ? ((2 * Math.PI * Math.sqrt((rMag ** 3) / bodyGm)) / 60) : null;

  const planStatus = String(ap?.status || abs.plan_status || "IDLE").toUpperCase();
  const planPhase = String(ap?.progress?.phase || abs.plan_phase || (orb.docked_station_id ? "DOCKED" : "IN_ORBIT")).toUpperCase();

  $("puAbsenceHeadline").textContent =
    `SHIP ${prettyToken(latestState.ship_id || "").toUpperCase()} · MODE ${prettyToken(orb.fidelity || "ACTIVE")} · PLAN ${prettyToken(planStatus)} (${prettyToken(planPhase)})` +
    (orb.docked_station_id ? ` · DOCKED AT ${stationLabel(orb.docked_station_id)}` : (altKm != null ? ` · ALT ${altKm.toFixed(1)} km` : ""));
  $("puAbsenceStats").textContent =
    `IMPULSE ${(abs.delivered_impulse_n_s || 0).toFixed(0)} N·s · FUEL USED ${(abs.consumed_propellant_kg || 0).toFixed(1)} kg` +
    fmtEtaWithRate(abs.eta_s, latestState.clock || latestUniverse?.clock, planStatus);

  const bt = ap?.brachistochrone_telemetry || null;
  if (bt) {
    const bPh = String(bt.burn_phase || planPhase).toUpperCase();
    const bG = Number(bt.accel_g ?? ap?.accel_g ?? 0.3).toFixed(1);
    let flipTag = "";
    if (bt.flip_in_s != null && !bt.flip_passed) {
      flipTag = ` · FLIP IN ${fmtTime(Math.max(0, Number(bt.flip_in_s)))}`;
    } else if (bPh === "FLIP") {
      flipTag = " · 180° FLIP TURNAROUND";
    } else if (bPh === "BRAKE") {
      flipTag = " · BRAKING";
    }
    $("puPhaseLabel").textContent = `Longburn ${bG} g · ${prettyToken(bPh)} (${prettyToken(planStatus)})${flipTag}`;
  } else {
    $("puPhaseLabel").textContent = `Phase: ${prettyToken(planPhase)} (${prettyToken(planStatus)})`;
  }
  $("puPhaseProgress").value = phaseProgressPct(planPhase, planStatus, ap?.progress?.pct ?? null);
  renderBurnTimeline(ap, abs, planStatus, planPhase, bt);
  const xfersNow = Array.isArray(latestCargo?.transfers) ? latestCargo.transfers : (latestState?.cargo_summary?.active_transfers || []);
  const activeXfNow = xfersNow.filter((t) => (t.status || "ACTIVE") === "ACTIVE").length;
  PuBridgeAudio.observeState(latestState, activeXfNow, latestState?.bridge_view?.comms_deck?.active_hail?.id || "");

  $("puPlanStatusPill").textContent = `${prettyToken(planStatus)} · ${prettyToken(planPhase)}`;
  $("puPlanStatusPill").className = `pill ${planStatus === "EXECUTING" ? "green" : (planStatus === "HOLDING" ? "amber" : "muted")}`;

  const obsRo = isObserverReadOnly();
  const hasActive = Boolean(ap && !["IDLE", "COMPLETED", "ABORTED"].includes(planStatus));
  const isHolding = planStatus === "HOLDING" || planStatus === "PAUSED";
  $("puHoldBtn").disabled = obsRo || !hasActive || isHolding;
  $("puResumeBtn").disabled = obsRo || !hasActive || !isHolding;
  $("puCutBtn").disabled = obsRo;
  $("puAbortBtn").disabled = obsRo || !hasActive;
  if ($("puBridgeCutBtn")) $("puBridgeCutBtn").disabled = obsRo;
  if ($("puSkipFlipBtn")) {
    const canFlip = !obsRo && hasActive && !isHolding && (ap?.transfer_kind === "BRACHISTOCHRONE" || ap?.flip_epoch_ns != null) && !bt?.flip_passed;
    $("puSkipFlipBtn").disabled = !canFlip;
  }
  if ($("puSkipApproachBtn")) {
    $("puSkipApproachBtn").disabled = obsRo || !hasActive || isHolding;
  }

  // Clear stale trajectory preview once plan finishes or aborts and user has no candidate selected
  if (!hasActive && !selectedCandidate && activeTrajSamples.length) {
    activeTrajPlanId = "";
    activeTrajSamples = [];
  }

  const dockId = orb.docked_station_id || "";
  $("puDockPill").textContent = dockId ? `Docked at ${stationLabel(dockId)}` : "In orbit";
  $("puDockPill").className = `pill ${dockId ? "green" : "muted"}`;
  const svcBlocked = obsRo || !dockId;
  $("puRefuelBtn").disabled = svcBlocked;
  if ($("puRefuelFullBtn")) $("puRefuelFullBtn").disabled = svcBlocked;
  $("puRcsBtn").disabled = svcBlocked;
  $("puRepairBtn").disabled = svcBlocked;
  if ($("puRefitDriveBtn")) {
    $("puRefitDriveBtn").disabled = svcBlocked;
  }
  const svcReason = $("puServiceDisabledReason");
  if (svcReason) {
    if (obsRo) {
      svcReason.textContent = "View only. Only authorized crew can order port services.";
      svcReason.hidden = false;
    } else if (!dockId) {
      svcReason.textContent = "Port services require docking at a station berth.";
      svcReason.hidden = false;
    } else {
      svcReason.textContent = "";
      svcReason.hidden = true;
    }
  }
  const refitSel = $("puDriveRefitSelect");
  const curDriveId = String(orb.profile_id || latestState?.drive_profile || "");
  if (refitSel && curDriveId && refitSel.dataset.syncedDrive !== curDriveId) {
    if ([...refitSel.options].some((o) => o.value === curDriveId)) {
      refitSel.value = curDriveId;
      refitSel.dataset.syncedDrive = curDriveId;
    }
  }

  // Smart destination auto-flip only on genuine dock arrival when the currently selected target is this dock
  if (lastAutoDockId === null) {
    lastAutoDockId = dockId;
  } else if (dockId && dockId !== lastAutoDockId) {
    lastAutoDockId = dockId;
    if ($("puDestSelect").value === dockId) {
      const alt = Object.values(catalogueStations).find((s) => s.public_visible !== false && s.parent_body_id === primaryBodyId && s.station_id !== dockId);
      if (alt) {
        $("puDestSelect").value = alt.station_id;
        syncBerthOptions("");
      }
    }
  } else if (!dockId) {
    lastAutoDockId = "";
  }
  syncDestinationSelectors();

  renderSeats(latestState.seat_owners || {});
  renderBridgeControls();

  const kvs = [
    ["SHIP / DRIVE", `${prettyToken(latestState.ship_id)} · ${prettyToken(orb.profile_id || latestState.drive_profile || orb.fidelity || "?")}`, "teal"],
    ["ORBITAL RADIUS", `${(rMag / 1000).toFixed(2)} km (${altKm != null ? `ALT ${altKm.toFixed(1)} km` : "ALT --"})`, "teal"],
    ["SPEED / PERIOD", `${vMag.toFixed(1)} m/s · ${periodMin != null ? `T ${periodMin.toFixed(0)}m` : "T --"}`, "amber"],
    ["MAIN FUEL", `${Number(eng.main_fuel_kg ?? latestState.main_fuel_kg ?? 0).toFixed(1)} / ${Number(eng.main_fuel_cap_kg ?? 1200).toFixed(0)} kg`, "green"],
    ["RCS FUEL (FINITE)", `${Number(eng.rcs_fuel_kg ?? latestState.rcs_fuel_kg ?? 0).toFixed(1)} kg`, "teal"],
    ["DRIVE TEMP", `${Number(eng.temp_k ?? latestState.drive_temp_k ?? 300).toFixed(1)} K`, Number(eng.temp_k || 300) > 780 ? "danger" : "teal"],
    ["O2 RESERVE", `${Number(eng.o2_kg ?? 80).toFixed(2)} kg`, "green"],
    ["HULL INTEGRITY", `${Math.round(Number(eng.hull_integrity ?? 1) * 100)}%`, Number(eng.hull_integrity ?? 1) < 0.7 ? "danger" : "green"],
  ];
  $("puTelemetryGrid").replaceChildren(...kvs.map(([k, v, cls]) =>
    mkEl("div", { className: "kv-card" },
      mkEl("div", { className: "kv-label", textContent: k }),
      mkEl("div", { className: `kv-val ${cls}`, textContent: v })
    )
  ));

  const evs = abs.events_since || [];
  $("puEventCount").textContent = `${evs.length} EVENTS`;
  const evSig = evs.length ? `${evs.length}:${evs[evs.length - 1].event_seq ?? evs[evs.length - 1].epoch_ns ?? ""}:${evs[evs.length - 1].kind ?? ""}` : "empty";
  if (evSig !== lastEventSig) {
    lastEventSig = evSig;
    $("puEventLog").replaceChildren(...(evs.length
      ? evs.slice().reverse().map((e) =>
          mkEl("div", {},
            `[T+${fmtTime(Number(e.epoch_ns || 0) / 1e9)}] `,
            mkEl("strong", { textContent: prettyToken(e.kind || "") }),
            ` ${JSON.stringify(e.payload || {})}`
          )
        )
      : [mkEl("div", { textContent: "No voyage events recorded yet. Compute and approve an orbital or interplanetary transfer plan to depart." })]
    ));
  }

  const cs = latestComms || latestState.comms_summary || {};
  const commsEl = $("puCommsReadout");
  if (commsEl) {
    if (cs.target_id) {
      const msgs = Array.isArray(latestComms?.messages) ? latestComms.messages : (cs.recent_messages || []);
      const lastMsg = msgs.length ? msgs[msgs.length - 1] : null;
      const lastTxt = lastMsg ? ` · Last: ${lastMsg.status} (${lastMsg.kind})` : "";
      commsEl.textContent = `Target ${stationLabel(cs.target_id)} · 1-way LT ${Number(cs.one_way_delay_s || 0).toFixed(2)}s · Transit ${Number(cs.in_transit_count || 0)} · Delivered ${Number(cs.delivered_count || 0)}${lastTxt}`;
    } else {
      commsEl.textContent = "Select a destination station or body to inspect physical light delay.";
    }
  }

  renderCommsDeck();
  renderSquadronLobby();
  renderBeltMining();
  renderHangarRefinery();
  renderCareerAndCharter();
  renderAmbientEvents();
  renderSectorCrises();
  renderSolArbitrage();
  renderTradeSummary();
  renderPilotSummary();
  renderCandidates();
  renderHullSchematic();
  drawCeresMap();
}

function renderCommsDeck() {
  const detailsEl = $("puCommsDeckDetails");
  if (!detailsEl) return;
  const bv = latestState?.bridge_view || {};
  const deck = (bv.comms_deck && typeof bv.comms_deck === "object")
    ? bv.comms_deck
    : (latestComms && typeof latestComms === "object" ? latestComms : {});
  const ah = deck.active_hail || null;
  const boxes = Array.isArray(deck.black_boxes) ? deck.black_boxes : [];
  const hist = Array.isArray(deck.comms_history) ? deck.comms_history : [];
  const canDecode = Boolean(deck.can_decode_docked);
  const watch = $("puCivilianWatch");
  if (watch) {
    watch.textContent = deck.civilian_watch || "";
    watch.hidden = !watch.textContent;
  }

  const sumEl = $("puCommsDeckSummary");
  if (sumEl) {
    if (ah && ah.id) {
      sumEl.textContent = `Incoming Hails · ${ah.sender || "UNKNOWN"} [F2]`;
    } else if (boxes.length) {
      sumEl.textContent = `Incoming Hails & Black Boxes (${boxes.length}) [F2]`;
    } else {
      sumEl.textContent = "Incoming Hails & Black Boxes [F2]";
    }
  }
  try { PuWebAlerts.evaluate(); } catch (_e) {}

  if (ah && ah.id && ah.id !== lastAutoOpenedHailId) {
    lastAutoOpenedHailId = ah.id;
    detailsEl.open = true;
  }

  const ahBox = $("puActiveHailBox");
  const commsBoxEl = $("puCommsBox");
  const undecodedCount = boxes.filter((b) => !b.decoded).length;
  if (commsBoxEl) {
    commsBoxEl.classList.toggle("pu-urgent-visible", Boolean(ah && ah.id) || undecodedCount > 0);
  }
  const combatDeckBtn = $("puDeckCombatBtn");
  if (combatDeckBtn) {
    combatDeckBtn.textContent = ah ? "Ship & ops (Hail)" : "Ship & ops";
  }
  const ahSender = $("puActiveHailSender");
  const ahText = $("puActiveHailText");
  const timerBar = $("puHailTimerBar");
  const chBox = $("puHailChoices");
  if (ahBox && ahSender && ahText && timerBar && chBox) {
    if (ah && ah.id) {
      ahBox.hidden = false;
      const remS = Number(ah.remaining_s ?? (Number(ah.ticks_left || 0) / 60));
      const maxS = Math.max(1, Number(ah.timeout_s ?? (Number(ah.timeout_ticks || 10800) / 60)));
      const prefix = ah.encounter_kind?.startsWith("RATIONS_WATCH_") ? "OPTIONAL HAIL" : "INCOMING HAIL";
      ahSender.textContent = `${prefix} · ${ah.sender || "UNKNOWN"} (${remS.toFixed(0)}s remaining)`;
      ahText.textContent = String(ah.text || "");
      timerBar.max = maxS;
      timerBar.value = Math.max(0, Math.min(maxS, remS));
      const choices = Array.isArray(ah.choices) ? ah.choices : [];
      const chSig = `${ah.id}:${choices.map((c) => c.id).join(",")}`;
      if (chBox.dataset.hailSig !== chSig) {
        chBox.dataset.hailSig = chSig;
        chBox.replaceChildren();
        choices.forEach((ch, idx) => {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = idx === 0 ? "btn amber" : "btn teal";
          btn.dataset.hailId = String(ah.id);
          btn.dataset.choiceId = String(ch.id || "");
          btn.textContent = `[${idx + 1}] ${ch.label || ch.id || ""}`;
          btn.addEventListener("click", async () => {
            if (!activeShipId) return;
            const res = await api(`/api/v2/ships/${activeShipId}/comms/reply`, {
              method: "POST",
              body: { hail_id: String(ah.id), choice_id: String(ch.id || "") },
            });
            if (res.status === 200 && res.data?.ok) {
              setStatusMsg(`COMMS: ${res.data.outcome_note || "Hail resolved."}`, res.data.iff_matched === false);
            } else {
              setStatusMsg(`COMMS REPLY ERROR: ${res.data?.reason || res.data?.error || res.status}`, true);
            }
            await refreshAll({ forceState: true });
          });
          chBox.appendChild(btn);
        });
      }
    } else {
      ahBox.hidden = true;
      chBox.dataset.hailSig = "";
      chBox.replaceChildren();
    }
  }

  const deckSig = JSON.stringify({
    canDecode,
    boxes: boxes.map((b) => [b.box_id || b.id, b.decoded, b.decoded_station_id, b.can_decode]),
    hist: hist.map((h) => [h.id, h.status, h.choice]),
  });
  if (deckSig === lastCommsDeckSig) return;
  lastCommsDeckSig = deckSig;

  const bbEl = $("puBlackBoxList");
  if (bbEl) {
    bbEl.replaceChildren();
    if (!boxes.length) {
      const p = document.createElement("div");
      p.textContent = "No black-box flight recorders recovered yet (salvage or tow-deliver a wreck).";
      bbEl.appendChild(p);
    } else {
      boxes.forEach((b) => {
        const row = document.createElement("div");
        row.style.display = "flex";
        row.style.flexWrap = "wrap";
        row.style.alignItems = "center";
        row.style.justifyContent = "space-between";
        row.style.gap = "6px";
        row.style.marginBottom = "4px";
        const info = document.createElement("span");
        const decTag = b.decoded ? ` [DECODED @ ${stationLabel(b.decoded_station_id || "")}]` : " [UNDECODED]";
        info.textContent = `[${String(b.method || "salvage").toUpperCase()}] ${b.title || b.box_id}${decTag} — ${b.summary || ""}`;
        row.appendChild(info);
        if (!b.decoded && canDecode && b.can_decode !== false) {
          const dbtn = document.createElement("button");
          dbtn.type = "button";
          dbtn.className = "btn green";
          dbtn.dataset.decodeBoxId = String(b.box_id || b.id || "");
          dbtn.textContent = "DECODE (+2 REP)";
          dbtn.addEventListener("click", async () => {
            if (!activeShipId) return;
            const res = await api(`/api/v2/ships/${activeShipId}/comms/blackbox-decode`, {
              method: "POST",
              body: { box_id: String(b.box_id || b.id || "") },
            });
            if (res.status === 200 && res.data?.ok) {
              setStatusMsg(`BLACK BOX DECODED: +${res.data.standing_delta || 2} ${res.data.faction_name || "faction"} standing (${res.data.standing_points || 0} pts).`);
            } else {
              setStatusMsg(`DECODE ERROR: ${res.data?.reason || res.data?.error || res.status}`, true);
            }
            await refreshAll({ forceState: true });
          });
          row.appendChild(dbtn);
        }
        bbEl.appendChild(row);
      });
    }
  }

  const hEl = $("puHailHistoryLog");
  if (hEl) {
    hEl.replaceChildren();
    if (!hist.length) {
      const p = document.createElement("div");
      p.textContent = "Channel quiet. Monitoring wideband & distress channels.";
      hEl.appendChild(p);
    } else {
      hist.slice().reverse().forEach((h) => {
        const line = document.createElement("div");
        line.style.marginBottom = "3px";
        const tail = h.outcome_note ? ` — ${h.outcome_note}` : (h.choice ? ` -> ${h.choice}` : ` [${h.status || "OPEN"}]`);
        line.textContent = `${h.sender || "COMMS"}: ${h.text || ""}${tail}`;
        hEl.appendChild(line);
      });
    }
  }
}

function renderSquadronLobby() {
  const detEl = $("puLobbyDetails");
  if (!detEl) return;
  const sq = latestSquadron || { ships: [], ready_count: 0, you_ready: false };
  const bv = latestState?.bridge_view || {};
  const myAcct = String(latestUniverse?.principal?.account_id || "");
  const lr = bv.lobby_ready || null;
  const youReady = lr ? Boolean(lr.you_ready) : Boolean(sq.you_ready);
  const readyCount = lr ? Number(lr.ready_count || 0) : Number(sq.ready_count || 0);
  const curOffers = (bv.handoff_offers && typeof bv.handoff_offers === "object")
    ? bv.handoff_offers
    : ((sq.ships || []).find((s) => s.ship_id === activeShipId)?.handoff_offers || {});
  const offerKeys = Object.keys(curOffers);

  const sumEl = $("puLobbySummary");
  if (sumEl) {
    sumEl.textContent = offerKeys.length
      ? `Squadron Lobby · ${offerKeys.length} PENDING HANDOFF · READY ${readyCount} [Shift+F10]`
      : `Squadron Lobby & Seat Handoffs (READY ${readyCount}) [Shift+F10]`;
  }

  const rdyLbl = $("puLobbyReadyStatus");
  const rdyBtn = $("puLobbyReadyBtn");
  const guideEl = $("puLobbyGuideBanner");
  if (rdyLbl) rdyLbl.textContent = `READY CREW: ${readyCount} · STATUS: ${youReady ? "READY" : "NOT READY"}`;
  if (rdyBtn) {
    rdyBtn.setAttribute("aria-pressed", youReady ? "true" : "false");
    rdyBtn.textContent = youReady ? "CLEAR READY" : "MARK READY";
  }
  if (guideEl) {
    const incomingOffers = offerKeys.filter((seat) => {
      const info = curOffers[seat] || {};
      const fromAcct = String(info.from_account || "");
      const fromSess = String(info.from || "");
      return !(myAcct && (fromAcct === myAcct || fromSess.startsWith(`${myAcct}:`)));
    });
    if (incomingOffers.length > 0) {
      guideEl.textContent = `INCOMING HANDOFF OFFER (${incomingOffers.map((s) => s.toUpperCase()).join(", ")}): Click ACCEPT below to take the seat cleanly.`;
      guideEl.style.color = "#62f5a8";
    } else if (offerKeys.length > 0) {
      guideEl.textContent = `OUTGOING HANDOFF (${offerKeys.map((s) => s.toUpperCase()).join(", ")}): Waiting for crewmate to accept (or click CANCEL).`;
      guideEl.style.color = "#ffb275";
    } else {
      guideEl.textContent = "Co-op Crew Watch: Mark READY below when manned, or offer an atomic Seat Handoff to pass HELM/ENG/OPS/CMD without dropping control.";
      guideEl.style.color = "#8de4dd";
    }
  }

  const sig = JSON.stringify({ activeShipId, myAcct, youReady, readyCount, curOffers, ships: sq.ships || [] });
  if (sig === lastLobbySig) return;
  lastLobbySig = sig;

  const hofEl = $("puPendingHandoffsList");
  if (hofEl) {
    hofEl.replaceChildren();
    if (!offerKeys.length) {
      const d = document.createElement("div");
      d.textContent = "No pending seat handoff offers on this ship.";
      hofEl.appendChild(d);
    } else {
      offerKeys.forEach((seat) => {
        const info = curOffers[seat] || {};
        const fromAcct = String(info.from_account || "");
        const fromSess = String(info.from || "");
        const toTarget = String(info.to || "ANY");
        const isMine = Boolean(myAcct && (fromAcct === myAcct || fromSess.startsWith(`${myAcct}:`)));
        const row = document.createElement("div");
        row.style.display = "flex";
        row.style.flexWrap = "wrap";
        row.style.alignItems = "center";
        row.style.justifyContent = "space-between";
        row.style.gap = "6px";
        row.style.marginBottom = "4px";
        const span = document.createElement("span");
        span.textContent = `${seat.toUpperCase()} offered by ${fromSess} -> ${toTarget}`;
        row.appendChild(span);
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = isMine ? "btn danger" : "btn green";
        btn.dataset.handoffAction = isMine ? "cancel" : "accept";
        btn.dataset.handoffSeat = seat;
        btn.setAttribute("aria-label", isMine ? `Cancel ${seat} handoff` : `Accept ${seat} handoff`);
        btn.textContent = isMine ? `CANCEL ${seat.toUpperCase()}` : `ACCEPT ${seat.toUpperCase()}`;
        btn.addEventListener("click", async () => {
          if (!activeShipId) return;
          const cmdType = isMine ? "handoff_cancel" : "handoff_accept";
          const res = await sendShipCommand({ type: cmdType, seat });
          if (res?.ok) {
            setStatusMsg(`HANDOFF ${seat.toUpperCase()}: ${res.data?.reason || cmdType}`);
          } else {
            setStatusMsg(`HANDOFF ERROR: ${res?.data?.reason || res?.data?.error || res?.status || "denied"}`, true);
          }
          await refreshAll({ forceState: true });
        });
        row.appendChild(btn);
        hofEl.appendChild(row);
      });
    }
  }

  const rosEl = $("puSquadronRoster");
  if (rosEl) {
    rosEl.replaceChildren();
    const ships = Array.isArray(sq.ships) ? sq.ships : [];
    if (!ships.length) {
      const d = document.createElement("div");
      d.textContent = "No accessible squadron ships.";
      rosEl.appendChild(d);
    } else {
      ships.forEach((s) => {
        const row = document.createElement("div");
        row.style.display = "flex";
        row.style.flexWrap = "wrap";
        row.style.alignItems = "center";
        row.style.justifyContent = "space-between";
        row.style.gap = "6px";
        row.style.marginBottom = "4px";
        const seatsObj = s.seats || {};
        const seatTxt = Object.keys(seatsObj).map((k) => `${k.slice(0, 3).toUpperCase()}:${seatsObj[k]}`).join(" ");
        const lbl = document.createElement("span");
        lbl.textContent = `${s.ship_id} (${s.hull_id}, ${s.fidelity}) · ${seatTxt}`;
        row.appendChild(lbl);
        if (s.ship_id !== activeShipId) {
          const bbtn = document.createElement("button");
          bbtn.type = "button";
          bbtn.className = "btn teal";
          bbtn.textContent = `BOARD ${s.ship_id}`;
          bbtn.addEventListener("click", () => switchActiveShip(s.ship_id));
          row.appendChild(bbtn);
        }
        rosEl.appendChild(row);
      });
    }
  }
}

function renderBeltMining() {
  const detEl = $("puMiningDetails");
  if (!detEl) return;
  const bv = latestState?.bridge_view || {};
  const m = latestMining || null;
  const deposits = Array.isArray(m?.deposits)
    ? m.deposits
    : (Array.isArray(bv.nearby_deposits) ? bv.nearby_deposits : []);
  const readyCount = deposits.filter((d) => Boolean(d.extract_ready)).length;
  const survCount = deposits.filter((d) => Boolean(d.surveyed)).length;
  const sumEl = $("puMiningSummary");
  if (sumEl) {
    sumEl.textContent = readyCount
      ? `Asteroid Mining · ${readyCount} READY · ${survCount}/${deposits.length} SURVEYED [J / Shift+J]`
      : `Asteroid Mining (${survCount}/${deposits.length} SURVEYED) [J / Shift+J]`;
  }
  const rdEl = $("puMiningReadout");
  if (rdEl) {
    if (m && m.ok) {
      const indTag = m.industrial_bonus ? " · INDUSTRIAL +50%" : "";
      rdEl.textContent =
        `BODY ${String(m.primary_body_id || "ceres").toUpperCase()} · HOLD ${Number(m.cargo_mass_kg || 0).toFixed(0)}/${Number(m.cargo_cap_kg || 0).toFixed(0)} kg · ` +
        `CAP ${Number(m.pd_capacitor_mj || 0).toFixed(1)}/${Number(m.pd_capacitor_max_mj || 12).toFixed(0)} MJ · ` +
        `TEMP ${Number(m.temp_k || 300).toFixed(0)} K · MAX PULSE ${Number(m.max_pulse_kg || 120).toFixed(0)} kg${indTag}`;
    } else {
      rdEl.textContent = `BELT SCANNER: ${deposits.length} NEARBY · PROSPECT <=5 km [J] · EXTRACT <=250 m & <=3 m/s [Shift+J]`;
    }
  }
  const amtIn = $("puMiningAmountInput");
  if (amtIn && m && m.max_pulse_kg) {
    amtIn.max = String(Math.round(Number(m.max_pulse_kg)));
  }

  const sig = JSON.stringify({ activeShipId, deposits, docked: Boolean(m?.docked) });
  if (sig === lastMiningSig) return;
  lastMiningSig = sig;

  const selEl = $("puMiningTargetSelect");
  if (selEl) {
    const prevVal = selEl.value;
    selEl.replaceChildren();
    const opt0 = document.createElement("option");
    opt0.value = "";
    opt0.textContent = "Nearest Belt Asteroid";
    selEl.appendChild(opt0);
    deposits.forEach((d) => {
      const opt = document.createElement("option");
      opt.value = String(d.deposit_id || "");
      const compTxt = d.surveyed ? `${d.commodity_id} (${Number(d.remaining_kg || 0).toFixed(0)} kg)` : "UNSURVEYED";
      opt.textContent = `${d.name || d.deposit_id} · ${Number(d.range_m || 0).toFixed(0)} m · ${compTxt}`;
      selEl.appendChild(opt);
    });
    if (prevVal && deposits.some((d) => String(d.deposit_id) === prevVal)) {
      selEl.value = prevVal;
    } else if (deposits.length) {
      selEl.value = String(deposits[0].deposit_id || "");
    }
  }

  const listEl = $("puMiningDepositsList");
  if (listEl) {
    listEl.replaceChildren();
    if (!deposits.length) {
      const d = document.createElement("div");
      d.textContent = "No orbital belt deposits detected around current body.";
      listEl.appendChild(d);
    } else {
      deposits.forEach((dep) => {
        const row = document.createElement("div");
        row.style.display = "flex";
        row.style.flexWrap = "wrap";
        row.style.alignItems = "center";
        row.style.justifyContent = "space-between";
        row.style.gap = "6px";
        row.style.marginBottom = "4px";
        const span = document.createElement("span");
        const comp = dep.surveyed
          ? `${dep.commodity_id} [${dep.composition_grade}] · ${Number(dep.remaining_kg || 0).toFixed(0)} kg rem`
          : "UNSURVEYED (<=5 km LIDAR)";
        const stTag = dep.depleted
          ? "DEPLETED"
          : (dep.extract_ready ? "EXTRACT READY" : (dep.prospect_ready ? "PROSPECT READY" : (dep.occluded ? "OCCLUDED" : "CLOSING")));
        span.textContent = `${dep.deposit_id} · ${Number(dep.range_m || 0).toFixed(0)} m · ${Number(dep.rel_speed_mps || 0).toFixed(1)} m/s · ${comp} · [${stTag}]`;
        row.appendChild(span);
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "btn teal";
        btn.dataset.miningSelect = String(dep.deposit_id || "");
        btn.textContent = "LOCK TARGET";
        btn.addEventListener("click", async () => {
          if (!activeShipId || !dep.deposit_id) return;
          if ($("puMiningTargetSelect")) $("puMiningTargetSelect").value = String(dep.deposit_id);
          const res = await sendShipCommand({ type: "select_target", target_id: String(dep.deposit_id) });
          if (res?.ok) {
            setStatusMsg(`TARGET LOCKED: ${dep.name || dep.deposit_id}`);
          } else {
            setStatusMsg(`TARGET LOCK: ${res?.data?.reason || "unavailable"}`, true);
          }
          await refreshAll({ forceState: true });
        });
        row.appendChild(btn);
        const rvBtn = document.createElement("button");
        rvBtn.type = "button";
        rvBtn.className = "btn green";
        rvBtn.dataset.miningRendezvous = String(dep.deposit_id || "");
        rvBtn.textContent = "FLY TO";
        rvBtn.setAttribute("aria-label", `Autopilot rendezvous to ${dep.name || dep.deposit_id}`);
        rvBtn.addEventListener("click", () => runShipRendezvous(String(dep.deposit_id || ""), { advance: true }));
        row.appendChild(rvBtn);
        listEl.appendChild(row);
      });
    }
  }
}

function renderHangarRefinery() {
  const detEl = $("puHangarDetails");
  if (!detEl) return;
  const h = latestHangar || null;
  const items = Array.isArray(h?.items) ? h.items : [];
  const jobs = Array.isArray(h?.jobs) ? h.jobs : [];
  const recipes = Array.isArray(h?.recipes) ? h.recipes : [];
  const activeCount = Number(h?.active_job_count || 0);

  const sumEl = $("puHangarSummary");
  if (sumEl) {
    if (h && h.ok) {
      sumEl.textContent = activeCount > 0
        ? `Station Storage & Refinery · ${Number(h.used_kg || 0).toFixed(0)}/${Number(h.capacity_kg || 5000).toFixed(0)} kg · ${activeCount} REFINING`
        : `Station Storage & Refinery (${Number(h.used_kg || 0).toFixed(0)}/${Number(h.capacity_kg || 5000).toFixed(0)} kg)`;
    } else {
      sumEl.textContent = "Station Storage & Refinery";
    }
  }

  const rdEl = $("puHangarReadout");
  if (rdEl) {
    if (h && h.ok) {
      rdEl.textContent =
        `${sanitizeDisplayName(h.station_name || h.station_id)} (${h.docked ? "DOCKED" : "REMOTE"}) · ` +
        `LOCKER ${Number(h.used_kg || 0).toFixed(0)}/${Number(h.capacity_kg || 5000).toFixed(0)} kg · ` +
        `SHIP HOLD ${Number(h.ship_cargo_mass_kg || 0).toFixed(0)}/${Number(h.ship_cargo_cap_kg || 0).toFixed(0)} kg · ` +
        `FEE DISC -${Number(h.discount_pct || 0)}%`;
    } else {
      rdEl.textContent = "HANGAR LOCKER: 0/5000 kg · REFINERY IDLE";
    }
  }
  const refWrap = $("puRefineryProgressWrap");
  const refBar = $("puRefineryProgressBar");
  const refLbl = $("puRefineryProgressLabel");
  if (refWrap && refBar && refLbl) {
    const activeJob = jobs.find((j) => j.status === "IN_PROGRESS") || null;
    if (activeJob) {
      const pct = Math.max(0, Math.min(100, Math.round(Number(activeJob.progress || 0) * 100)));
      refBar.value = pct;
      refLbl.textContent = `Refining ${activeJob.title || activeJob.recipe_id} x${activeJob.batches}: ${pct}% (${Number(activeJob.remaining_s || 0).toFixed(0)}s left)`;
      refWrap.hidden = false;
    } else {
      refWrap.hidden = true;
    }
  }

  const sig = JSON.stringify({ activeShipId, rev: h?.revision || 0, docked: Boolean(h?.docked), items, jobs, recipes });
  if (sig === lastHangarSig) return;
  lastHangarSig = sig;

  const itemsEl = $("puHangarItemsList");
  if (itemsEl) {
    itemsEl.replaceChildren();
    if (!items.length) {
      const d = document.createElement("div");
      d.textContent = "Personal station locker empty. Deposit mined ice/ore or start a refinery batch.";
      itemsEl.appendChild(d);
    } else {
      items.forEach((it) => {
        const row = document.createElement("div");
        row.textContent = `${it.name || it.commodity_id}: ${Number(it.mass_kg || 0).toFixed(1)} kg${it.pumpable ? " [PUMPABLE TO TANKS]" : ""}`;
        itemsEl.appendChild(row);
      });
    }
  }

  const recSel = $("puRefineryRecipeSelect");
  if (recSel && recipes.length) {
    const prevR = recSel.value;
    recSel.replaceChildren();
    recipes.forEach((r) => {
      const opt = document.createElement("option");
      opt.value = String(r.recipe_id || "");
      const inTxt = Object.entries(r.inputs || {}).map(([k, v]) => `${v} ${k.replace(/_kg$/, "kg")}`).join("+");
      const outTxt = Object.entries(r.outputs || {}).map(([k, v]) => `${v} ${k.replace(/_kg$/, "kg")}`).join("+");
      opt.textContent = `${r.title} (${inTxt} -> ${outTxt} · ${Number(r.fee_cr || 0).toFixed(0)} Cr · ${Number(r.duration_s || 0).toFixed(0)}s)`;
      recSel.appendChild(opt);
    });
    if (prevR && recipes.some((r) => String(r.recipe_id) === prevR)) {
      recSel.value = prevR;
    }
  }

  const jobsEl = $("puRefineryJobsList");
  if (jobsEl) {
    jobsEl.replaceChildren();
    if (!jobs.length) {
      const d = document.createElement("div");
      d.textContent = "No refinery work orders at this station.";
      jobsEl.appendChild(d);
    } else {
      jobs.forEach((j) => {
        const row = document.createElement("div");
        row.style.display = "flex";
        row.style.flexWrap = "wrap";
        row.style.alignItems = "center";
        row.style.justifyContent = "space-between";
        row.style.gap = "6px";
        row.style.marginBottom = "6px";
        const left = document.createElement("div");
        left.style.flex = "1 1 180px";
        left.style.minWidth = "0";
        const lbl = document.createElement("div");
        lbl.textContent = `${j.title || j.recipe_id} x${j.batches} · ${j.status}${j.status === "IN_PROGRESS" ? ` (${Number(j.remaining_s || 0).toFixed(0)}s rem)` : ""}`;
        left.appendChild(lbl);
        if (j.status === "IN_PROGRESS") {
          const prog = document.createElement("progress");
          prog.max = 100;
          prog.value = Math.round(Number(j.progress || 0) * 100);
          prog.setAttribute("aria-label", `${j.title || j.recipe_id} refinery batch progress`);
          prog.style.width = "100%";
          prog.style.height = "8px";
          left.appendChild(prog);
        }
        row.appendChild(left);
        if (j.status === "IN_PROGRESS") {
          const cbtn = document.createElement("button");
          cbtn.type = "button";
          cbtn.className = "btn danger";
          cbtn.dataset.cancelRefineryJob = String(j.job_id || "");
          cbtn.setAttribute("aria-label", `Cancel refinery job ${j.job_id}`);
          cbtn.textContent = "CANCEL";
          cbtn.addEventListener("click", async () => {
            if (!activeShipId || !j.job_id) return;
            const res = await api(`/api/v2/ships/${activeShipId}/refinery/cancel`, {
              method: "POST",
              body: { job_id: String(j.job_id) },
            });
            if (res.status === 200 && res.data?.ok) {
              setStatusMsg(`REFINERY CANCELLED: ${j.job_id} inputs returned to hangar.`);
            } else {
              setStatusMsg(`REFINERY CANCEL ERROR: ${res.data?.reason || res.data?.error || res.status}`, true);
            }
            await refreshAll({ forceState: true });
          });
          row.appendChild(cbtn);
        }
        jobsEl.appendChild(row);
      });
    }
  }
}

function renderCareerAndCharter() {
  const detEl = $("puCareerDetails");
  if (!detEl) return;
  const car = latestCareer || null;
  const chWrap = latestCharter || null;
  const ch = chWrap?.charter || null;

  const sumEl = $("puCareerSummary");
  if (sumEl) {
    if (car && car.ok) {
      sumEl.textContent = ch && ch.status === "ACTIVE"
        ? `Career · ${car.rank} · CHARTER ACTIVE (${ch.runs_completed}/${ch.max_runs})`
        : `Career & Fleet Charters · ${car.rank} (${Number(car.wallet_cr || 0).toFixed(0)} Cr)`;
    } else {
      sumEl.textContent = "Career, Crew Pay & Fleet Charters";
    }
  }

  const rdEl = $("puCareerReadout");
  if (rdEl) {
    if (car && car.ok) {
      const st = car.stats || {};
      rdEl.textContent =
        `${car.rank} (Score ${car.career_score}/${car.next_rank_score}) · WALLET ${Number(car.wallet_cr || 0).toFixed(0)} Cr · ` +
        `NET ${Number(car.net_profit_cr || 0) >= 0 ? "+" : ""}${Number(car.net_profit_cr || 0).toFixed(0)} Cr · ` +
        `MINED ${Number(st.asteroids_mined_kg || 0).toFixed(0)} kg · REFINERY ${st.refinery_batches_completed || 0} · ` +
        `SHIPS ${st.owned_ship_count || 0} · HANGARS ${Number(st.hangar_total_kg || 0).toFixed(0)} kg`;
    } else {
      rdEl.textContent = "CAREER: CADET COURIER · NET +0 Cr · CHARTER: IDLE";
    }
  }

  const chEl = $("puCharterStatus");
  if (chEl) {
    if (ch) {
      const pr = ch.pause_reason ? ` · REASON: ${ch.pause_reason}` : "";
      chEl.textContent = `CHARTER ${ch.status} [${ch.mode}] · ${ch.source_station_id} <-> ${ch.dest_station_id} · ${ch.commodity_id} · RUNS ${ch.runs_completed}/${ch.max_runs} (${Number(ch.total_moved_kg || 0).toFixed(0)} kg)${pr}`;
    } else {
      chEl.textContent = "No active fleet charter on this ship.";
    }
  }
  try { PuWebAlerts.evaluate(); } catch (_e) {}

  const sig = JSON.stringify({ activeShipId, carScore: car?.career_score, wal: car?.wallet_cr, rcpts: (car?.recent_receipts || []).length, ch });
  if (sig === lastCareerSig) return;
  lastCareerSig = sig;

  const dstSel = $("puCharterDestSelect");
  if (dstSel && Object.keys(catalogueStations).length > 0) {
    const prevD = dstSel.value;
    dstSel.replaceChildren();
    Object.values(catalogueStations)
      .filter((s) => s && s.public_visible !== false)
      .sort((a, b) => String(a.station_id).localeCompare(String(b.station_id)))
      .forEach((s) => {
        const opt = document.createElement("option");
        opt.value = String(s.station_id);
        opt.textContent = sanitizeDisplayName(s.name || s.station_id);
        dstSel.appendChild(opt);
      });
    if (prevD && catalogueStations[prevD]) dstSel.value = prevD;
  }

  const rList = $("puCareerReceiptsList");
  if (rList) {
    rList.replaceChildren();
    const rcpts = Array.isArray(car?.recent_receipts) ? car.recent_receipts : [];
    if (!rcpts.length) {
      const d = document.createElement("div");
      d.textContent = "No career custody receipts recorded yet.";
      rList.appendChild(d);
    } else {
      rcpts.slice(0, 8).forEach((r) => {
        const row = document.createElement("div");
        const detail = r.amount_cr != null
          ? `${Number(r.amount_cr).toFixed(0)} Cr (${r.from_account_id || ""} -> ${r.to_account_id || ""})`
          : (r.mass_kg != null ? `${Number(r.mass_kg).toFixed(0)} kg ${r.commodity_id || ""}` : (r.recipe_id || r.hull_id || r.station_id || ""));
        row.textContent = `${r.receipt_id || ""} · ${r.kind || "RECEIPT"}${detail ? ` · ${detail}` : ""}`;
        rList.appendChild(row);
      });
    }
  }
}

function renderAmbientEvents() {
  const detEl = $("puEventsDetails");
  if (!detEl) return;
  const ev = latestAmbientEvents || null;
  const sumEl = $("puEventsSummary");
  const rdEl = $("puEventsReadout");
  const togBtn = $("puEventsToggleBtn");
  const cadSel = $("puEventsCadenceSelect");
  const listEl = $("puEventsLogList");
  const isEn = ev ? Boolean(ev.enabled) : true;
  const cadS = Number(ev?.cadence_s || 900);
  const etaTxt = ev && ev.next_event_eta_s != null ? `NEXT IN ${Math.round(Number(ev.next_event_eta_s))}s` : "PAUSED";
  const totN = Number(ev?.total_triggered || 0);
  if (sumEl) {
    sumEl.textContent = isEn
      ? `World Events · ACTIVE (${totN})`
      : `World Events · PAUSED (${totN})`;
  }
  if (rdEl) {
    rdEl.textContent = `WORLD EVENTS: ${isEn ? "ACTIVE" : "PAUSED"} · CADENCE ${Math.round(cadS)}s · ${etaTxt} · TOTAL ${totN}`;
  }
  if (togBtn) {
    togBtn.setAttribute("aria-pressed", isEn ? "true" : "false");
    togBtn.textContent = isEn ? "PAUSE EVENTS" : "RESUME EVENTS";
  }
  if (cadSel && document.activeElement !== cadSel) {
    const valStr = String(Math.round(cadS));
    if ([...cadSel.options].some((o) => o.value === valStr)) {
      cadSel.value = valStr;
    }
  }
  const rvSkip = $("puSkipRendezvousBtn");
  if (rvSkip) {
    const am = String(latestState?.bridge_view?.assist?.mode || latestState?.assist_mode || "MANUAL").toUpperCase();
    rvSkip.hidden = am !== "RENDEZVOUS_TARGET";
  }
  const btyRv = $("puBountyRendezvousBtn");
  if (btyRv) {
    const actB = (latestBounties || []).find((b) => b && b.status === "ACTIVE" && b.owned_by_ship && b.target_ship_id);
    btyRv.disabled = !actB;
    btyRv.dataset.bountyTarget = actB ? String(actB.target_ship_id) : "";
  }
  const sig = JSON.stringify({ isEn, cadS, rev: ev?.revision || 0, n: (ev?.events || []).length });
  if (sig === lastEventsSig) return;
  lastEventsSig = sig;
  if (listEl) {
    listEl.replaceChildren();
    const rows = Array.isArray(ev?.events) ? ev.events : [];
    if (!rows.length) {
      const d = document.createElement("div");
      d.textContent = "No world events yet.";
      listEl.appendChild(d);
    } else {
      rows.slice(0, 8).forEach((item) => {
        const d = document.createElement("div");
        d.style.marginBottom = "3px";
        d.textContent = `[${item.kind || "EVENT"}] ${item.title || ""} — ${item.summary || ""}`;
        listEl.appendChild(d);
      });
    }
  }
}

function syncCharterDepositVisibility() {
  const modeSel = $("puCharterModeSelect");
  const depSel = $("puCharterDepositSelect");
  const depLbl = $("puCharterDepositLabel");
  if (!modeSel || !depSel) return;
  const isMine = String(modeSel.value || "").toUpperCase() === "BELT_MINING";
  depSel.hidden = !isMine;
  if (depLbl) depLbl.hidden = !isMine;
  const deps = Array.isArray(latestMining?.deposits) ? latestMining.deposits : [];
  if (deps.length && document.activeElement !== depSel) {
    const prev = depSel.value;
    depSel.replaceChildren();
    deps.forEach((d) => {
      const opt = document.createElement("option");
      opt.value = String(d.deposit_id || "");
      opt.textContent = `${d.name || d.deposit_id} (${Number(d.remaining_kg || 0).toFixed(0)} kg)`;
      depSel.appendChild(opt);
    });
    if (prev && [...depSel.options].some((o) => o.value === prev)) depSel.value = prev;
  }
}

function renderStealthAndPort() {
  const badge = $("puStealthPortBadge");
  const btn = $("puPayAmnestyBtn");
  const st = latestStealth;
  if (!badge || !st || !st.ok) return;
  const sigLbl = String(st.signature_level || "LOW").replace("_", " ");
  const port = st.port || {};
  const pSt = String(port.port_status || "CLEAR").toUpperCase();
  const heat = Number(port.heat || 0);
  const sur = Number(port.tariff_surcharge_pct || 0);
  const surTxt = sur > 0 ? ` (+${sur}% tariff)` : "";
  badge.textContent = `SIGNATURE: ${sigLbl} · PORT: ${pSt}${surTxt}${heat > 0 ? ` · HEAT ${heat}` : ""}`;
  badge.className = `pill mono ${pSt === "DENIED" ? "danger" : (pSt === "WATCHLIST" ? "warn" : (sigLbl === "COLD" ? "teal" : "muted"))}`;
  if (btn) {
    btn.hidden = heat < 20;
    btn.dataset.factionId = String(port.faction_id || "ceres_combine");
    btn.textContent = `PAY AMNESTY (${Number(port.amnesty_cr || 0).toFixed(0)} Cr)`;
  }
}

function renderAtmosphere() {
  const ticker = $("puRadioTicker");
  const card = $("puPayoffCard");
  const at = latestAtmosphere;
  if (!at || !at.ok) return;
  if (ticker && at.ticker) {
    ticker.textContent = at.ticker;
  }
  const latestCh = Array.isArray(at.chatter) && at.chatter.length ? at.chatter[0] : null;
  if (latestCh && latestCh.id && latestCh.id !== lastSeenChatterId) {
    if (lastSeenChatterId) PuBridgeAudio.playCue("chatter");
    lastSeenChatterId = latestCh.id;
  }
  const pf = at.latest_payoff || null;
  if (!card) return;
  if (!pf || !pf.card_id) {
    card.hidden = true;
    card.dataset.cardId = "";
    return;
  }
  card.hidden = false;
  card.dataset.accent = pf.accent || "green";
  card.dataset.cardId = pf.card_id;
  const kEl = $("puPayoffKind");
  if (kEl) {
    kEl.textContent = String(pf.kind || "PAYDAY").replace("_", " ");
    kEl.className = `pill ${pf.accent === "amber" ? "warn" : (pf.accent === "teal" ? "teal" : "ok")}`;
  }
  if ($("puPayoffTitle")) $("puPayoffTitle").textContent = pf.title || "";
  if ($("puPayoffSubtitle")) $("puPayoffSubtitle").textContent = pf.subtitle || "";
  const mEl = $("puPayoffMetrics");
  if (mEl) {
    mEl.replaceChildren(...(Array.isArray(pf.metrics) ? pf.metrics : []).map((m) =>
      mkEl("span", { className: "pill muted mono", textContent: `${m.label}: ${m.value}` })
    ));
  }
  if (pf.card_id !== lastSeenPayoffId) {
    lastSeenPayoffId = pf.card_id;
    PuBridgeAudio.playCue(pf.kind === "COMBAT_DEBRIEF" ? "debrief" : (pf.kind === "ARRIVAL" ? "dock" : "payday"));
  }
}

function renderCareerOpener() {
  renderActiveMissionCard();
  const bar = $("puCareerOpenerBar");
  const resumeBtn = $("puResumeOpenerBtn");
  const co = latestCareerOpener;
  if (!bar) return;
  if (!co || !co.ok || !Array.isArray(co.steps)) {
    bar.hidden = true;
    if (resumeBtn) resumeBtn.hidden = true;
    return;
  }
  const doneClaimed = Boolean(co.completed && co.bonus_claimed);
  if (resumeBtn) resumeBtn.hidden = !(co.dismissed && !doneClaimed);
  if (co.dismissed || doneClaimed) {
    bar.hidden = true;
    return;
  }
  bar.hidden = false;
  const hasGuide = Boolean(co.career_guide?.message);
  const hasOutcome = Boolean(co.career_guide?.outcome?.paid_cr);
  const sig = JSON.stringify({ r: co.revision || 0, c: co.completed_count, b: co.bonus_claimed,
    s: co.ship_id || "", hasGuide, hasOutcome });
  if (sig === lastCareerOpenerSig && $("puOpenerBeats")?.children.length) return;
  lastCareerOpenerSig = sig;
  const badge = $("puOpenerBadge");
  if (badge) {
    badge.textContent = co.completed
      ? `OPENER COMPLETE · ${co.completed_count}/${co.total_steps}`
      : `CAREER OPENER · ${co.completed_count}/${co.total_steps}`;
    badge.className = co.completed ? "pill ok" : "pill teal";
  }
  const rew = $("puOpenerRewardPill");
  if (rew) {
    rew.textContent = `GRADUATION: +${Number(co.graduation_reward_cr || 500).toFixed(0)} Cr · +${co.graduation_standing_pts || 5} STANDING`;
  }
  const beatsEl = $("puOpenerBeats");
  if (beatsEl) {
    beatsEl.replaceChildren(...co.steps.map((st) => mkEl("span", {
      className: "pu-opener-beat",
      "data-done": st.done ? "true" : "false",
      "data-active": st.active ? "true" : "false",
      textContent: `${st.done ? "✓" : (st.active ? "▶" : "○")} ${st.index}. ${st.title}`,
    })));
  }
  const promptEl = $("puOpenerPrompt");
  const actBtn = $("puOpenerActionBtn");
  if (co.completed && !co.bonus_claimed) {
    if (promptEl) promptEl.textContent = "All 5 flight beats complete — claim your starter graduation bonus from Ceres Combine.";
    if (actBtn) {
      actBtn.disabled = false;
      actBtn.dataset.openerAction = "claim_bonus";
      actBtn.textContent = `CLAIM +${Number(co.graduation_reward_cr || 500).toFixed(0)} Cr BONUS`;
    }
  } else if (co.current_step) {
    if (promptEl) promptEl.textContent = `${co.current_step.index}. ${co.current_step.title}: ${co.current_step.prompt}`;
    if (actBtn) {
      actBtn.disabled = false;
      actBtn.dataset.openerAction = co.current_step.action_id || "plot_first_hop";
      if (hasGuide && ["undock", "flip_burn"].includes(co.current_step.step_id)) {
        actBtn.textContent = "Review Ceres work";
      } else if (hasOutcome && co.current_step.step_id === "refuel") {
        actBtn.textContent = "REVIEW FUEL TOP-UP";
      } else {
        actBtn.textContent = co.current_step.action_label || "NEXT STEP";
      }
    }
  }
}

function renderStoryArcs() {
  const sumEl = $("puStoryArcsSummary");
  const rdEl = $("puStoryArcsReadout");
  const listEl = $("puStoryArcsList");
  const sa = latestStoryArcs;
  if (!sa || !Array.isArray(sa.arcs)) {
    if (rdEl) rdEl.textContent = "Sign in to start faction story arcs.";
    return;
  }
  const act = sa.active_arc || null;
  if (sumEl) {
    sumEl.textContent = act
      ? `Faction Story Arcs · ACTIVE (${act.title} Ch ${act.chapter_index + 1}/${act.total_chapters})`
      : "Faction Story Arcs & Career Chapters";
  }
  if (rdEl) {
    const doneCnt = sa.arcs.filter((a) => a.status === "COMPLETED").length;
    const uList = Array.isArray(sa.unlocks) ? sa.unlocks : [];
    const uSuffix = uList.length ? ` · Unlocks: ${uList.map((u) => u.title).join(", ")}` : "";
    rdEl.textContent = act
      ? `Active: ${act.title} (${act.faction_name}) — Chapter ${act.chapter_index + 1}/${act.total_chapters}${uSuffix}`
      : `${sa.arcs.length} Story Arcs (${doneCnt} completed) — start an arc to unlock multi-chapter objectives & payouts.${uSuffix}`;
    for (const note of sa.civilian_contacts || []) {
      const line = document.createElement("div");
      line.textContent = note;
      rdEl.appendChild(line);
    }
  }
  if (!listEl) return;
  const sig = JSON.stringify({ rev: sa.revision || 0, ship: sa.ship_id || "", unlocks: sa.unlock_ids || [] });
  if (sig === lastStoryArcsSig && listEl.children.length) return;
  lastStoryArcsSig = sig;
  const unlockItems = Array.isArray(sa.unlocks) ? sa.unlocks : [];
  const topNodes = [];
  if (unlockItems.length) {
    topNodes.push(mkEl("div", { id: "puStoryArcsUnlocksRow", style: "display:flex;gap:6px;flex-wrap:wrap;margin-bottom:6px;" },
      ...unlockItems.map((u) => mkEl("span", { className: "pill ok", textContent: `UNLOCK · ${u.title} (${u.effect})` }))
    ));
  }
  listEl.replaceChildren(...topNodes, ...sa.arcs.map((arc) => {
    const ch = arc.current_chapter || null;
    const isAct = arc.status === "ACTIVE" && ch;
    const card = mkEl("div", { className: `pu-fleet-card${isAct ? " active-ship" : ""}` },
      mkEl("div", { style: "display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;" },
        mkEl("strong", { textContent: `${arc.title} (${arc.faction_name})`, style: "font-size:12px;color:#eef4ff;" }),
        mkEl("span", { className: `pill ${arc.status === "COMPLETED" ? "ok" : (isAct ? "teal" : "muted")}`, textContent: `${arc.status} ${arc.completed_chapters.length}/${arc.total_chapters}` })
      ),
      mkEl("div", { style: "font-size:11px;color:#b8d7ee;", textContent: arc.summary })
    );
    if (arc.completion_unlock_label) {
      card.appendChild(mkEl("div", { className: "mono", style: "font-size:10px;color:#8de4dd;", textContent: `COMPLETION UNLOCK: ${arc.completion_unlock_label}` }));
    }
    if (isAct) {
      card.appendChild(mkEl("div", { className: "mono", style: "font-size:11px;color:#62f5a8;", textContent: `${ch.title}: ${ch.objective_hint}` }));
      card.appendChild(mkEl("div", { className: "mono", style: `font-size:11px;color:${ch.objective_met ? "#62f5a8" : "#ffb84d"};`, textContent: ch.objective_status || "" }));
      const chRow = mkEl("div", { className: "pu-input-row", style: "gap:6px;flex-wrap:wrap;" });
      for (const opt of ch.choices || []) {
        const picked = arc.selected_choice_id === opt.choice_id;
        chRow.appendChild(mkEl("button", {
          type: "button",
          className: `btn ${picked ? "teal" : ""}`.trim(),
          "aria-pressed": picked ? "true" : "false",
          textContent: opt.label,
          onClick: async () => {
            const res = await api(`/api/v2/story-arcs/${encodeURIComponent(arc.arc_id)}/choose`, {
              method: "POST",
              body: { ship_id: activeShipId, choice_id: opt.choice_id },
            });
            if (res.status === 200 && res.data?.ok) {
              latestStoryArcs = res.data;
              lastStoryArcsSig = "";
              renderStoryArcs();
              renderActiveMissionCard();
            }
          },
        }));
      }
      card.appendChild(chRow);
      card.appendChild(mkEl("button", {
        type: "button",
        className: "btn green",
        disabled: !ch.objective_met,
        textContent: ch.objective_met ? "CLAIM CHAPTER REWARD" : "OBJECTIVE INCOMPLETE",
        onClick: async () => {
          const res = await api(`/api/v2/story-arcs/${encodeURIComponent(arc.arc_id)}/claim`, {
            method: "POST",
            body: { ship_id: activeShipId, choice_id: arc.selected_choice_id },
          });
          if (res.status === 200 && res.data?.ok) {
            latestStoryArcs = res.data;
            lastStoryArcsSig = "";
            setStatusMsg(`Chapter claimed! +${Number(res.data.paid_cr || 0).toFixed(0)} Cr, +${res.data.standing_pts || 0} standing.`);
            await refreshAll({ forceState: true, includeSecondary: true });
          } else {
            setStatusMsg(`Claim blocked: ${res.data?.detail || res.data?.reason || res.status}`, true);
          }
        },
      }));
    } else if (arc.status !== "COMPLETED") {
      card.appendChild(mkEl("button", {
        type: "button",
        className: "btn green",
        textContent: "START STORY ARC",
        onClick: async () => {
          const res = await api(`/api/v2/story-arcs/${encodeURIComponent(arc.arc_id)}/start`, {
            method: "POST",
            body: { ship_id: activeShipId },
          });
          if (res.status === 200 && res.data?.ok) {
            latestStoryArcs = res.data;
            lastStoryArcsSig = "";
            setStatusMsg(`Started story arc: ${arc.title}`);
            renderStoryArcs();
            renderActiveMissionCard();
          }
        },
      }));
    }
    return card;
  }));
}

function renderSectorCrises() {
  syncCharterDepositVisibility();
  const detEl = $("puCrisesDetails");
  if (!detEl) return;
  const cr = latestCrises || null;
  const active = Array.isArray(cr?.active_crises) ? cr.active_crises : [];
  const sumEl = $("puCrisesSummary");
  const rdEl = $("puCrisisReadout");
  const barEl = $("puCrisisProgressBar");
  const listEl = $("puCrisesActiveList");
  if (sumEl) {
    sumEl.textContent = active.length
      ? `Sector Events · ${active.length} ACTIVE`
      : "Sector Events & Bounties";
  }
  const fleetDeckBtn = $("puDeckFleetBtn");
  if (fleetDeckBtn) {
    fleetDeckBtn.textContent = active.length ? `Company & fleet (${active.length})` : "Company & fleet";
  }
  const primary = active[0] || null;
  if (barEl) {
    barEl.value = primary ? Math.max(0, Math.min(100, Number(primary.progress_pct || 0))) : 0;
  }
  if (rdEl) {
    if (primary) {
      const remMin = primary.remaining_s != null ? `${Math.max(1, Math.round(Number(primary.remaining_s) / 60))}m left` : "";
      rdEl.textContent = `ACTIVE: ${primary.title} · ${Number(primary.progress_pct || 0).toFixed(0)}% · ${Number(primary.reward_cr || 0).toFixed(0)} Cr ESCROW ${remMin}`;
    } else {
      const histN = Array.isArray(cr?.history) ? cr.history.length : 0;
      rdEl.textContent = `SECTOR EVENTS: 0 ACTIVE · ${histN} past · Trigger one below or wait for the next dispatch.`;
    }
  }
  renderActiveMissionCard();
  try { PuWebAlerts.evaluate(); } catch (_e) {}
  const sig = JSON.stringify({ rev: cr?.revision || 0, n: active.length, p: active.map((x) => [x.crisis_id, x.progress_kg, x.status]) });
  if (sig === lastCrisesSig) return;
  lastCrisesSig = sig;
  if (listEl) {
    listEl.replaceChildren();
    if (!active.length) {
      const d = document.createElement("div");
      d.textContent = "No active sector events.";
      listEl.appendChild(d);
    } else {
      active.forEach((item) => {
        const card = document.createElement("div");
        card.style.border = "1px solid rgba(255,178,117,0.34)";
        card.style.borderRadius = "6px";
        card.style.padding = "6px 8px";
        card.style.marginBottom = "6px";
        card.style.background = "rgba(32,20,12,0.52)";

        const head = document.createElement("div");
        head.style.fontWeight = "700";
        head.style.color = "#ffd166";
        head.textContent = `[${item.kind}] ${item.title} · ${Number(item.reward_cr || 0).toFixed(0)} Cr (+${Number(item.standing_bonus || 0)} rep)`;
        card.appendChild(head);

        const body = document.createElement("div");
        body.style.color = "#d6ecff";
        body.style.margin = "3px 0 5px";
        body.textContent = `${item.summary || ""} (${Number(item.progress_kg || 0).toFixed(0)} / ${Number(item.goal_kg || 0).toFixed(0)})`;
        card.appendChild(body);

        const actions = document.createElement("div");
        actions.style.display = "flex";
        actions.style.flexWrap = "wrap";
        actions.style.gap = "6px";
        if (item.target_entity_id && (item.kind === "BELT_MINERAL_RUSH" || item.kind === "SOL_RESCUE_EXPEDITION" || item.kind === "PIRATE_BLOCKADE")) {
          const flyBtn = document.createElement("button");
          flyBtn.type = "button";
          flyBtn.className = "btn green";
          flyBtn.textContent = item.kind === "PIRATE_BLOCKADE" ? "INTERCEPT RAIDER" : "FLY TO SITE";
          flyBtn.setAttribute("aria-label", `Autopilot rendezvous to ${item.target_entity_id}`);
          flyBtn.addEventListener("click", () => runShipRendezvous(String(item.target_entity_id), { advance: true }));
          actions.appendChild(flyBtn);
          if (item.kind === "PIRATE_BLOCKADE") {
            const lockBtn = document.createElement("button");
            lockBtn.type = "button";
            lockBtn.className = "btn amber";
            lockBtn.textContent = "LOCK RAIDER";
            lockBtn.addEventListener("click", async () => {
              const tid = String(item.target_entity_id);
              const sel = $("puCombatTargetSelect");
              if (sel) {
                if (!Array.from(sel.options).some((o) => o.value === tid)) {
                  sel.append(mkEl("option", { value: tid, textContent: tid.toUpperCase() }));
                }
                sel.value = tid;
              }
              await sendShipCommand({ type: "select_target", target_id: tid });
              applyPuDeckFilter("combat");
              await refreshAll({ forceState: true });
            });
            actions.appendChild(lockBtn);
          }
        } else if (item.kind === "STATION_SHORTAGE_CRISIS" && item.station_id) {
          const plotBtn = document.createElement("button");
          plotBtn.type = "button";
          plotBtn.className = "btn teal";
          plotBtn.textContent = `PLOT TO ${stationLabel(item.station_id)}`;
          plotBtn.addEventListener("click", () => {
            const dstSel = $("puDestSelect");
            if (dstSel && Array.from(dstSel.options).some((o) => o.value === item.station_id)) {
              dstSel.value = item.station_id;
            }
            applyPuDeckFilter("flight");
          });
          actions.appendChild(plotBtn);
        }
        if (item.station_id) {
          const dstBtn = document.createElement("button");
          dstBtn.type = "button";
          dstBtn.className = "btn teal";
          dstBtn.textContent = "SET RELIEF DEST";
          dstBtn.addEventListener("click", () => {
            const dSel = $("puDestSelect");
            if (dSel && [...dSel.options].some((o) => o.value === item.station_id)) {
              dSel.value = item.station_id;
              dSel.dispatchEvent(new Event("change"));
            }
            setStatusMsg(`DESTINATION SET TO CRISIS HUB: ${item.station_id}`);
          });
          actions.appendChild(dstBtn);
        }
        card.appendChild(actions);
        listEl.appendChild(card);
      });
    }
  }
}

function renderSolArbitrage() {
  const detEl = $("puArbitrageDetails");
  if (!detEl) return;
  const mi = latestSolMarkets || null;
  const routes = Array.isArray(mi?.arbitrage_routes) ? mi.arbitrage_routes : [];
  const shorts = Array.isArray(mi?.shortages) ? mi.shortages : [];
  const sumEl = $("puArbitrageSummary");
  const rdEl = $("puArbReadout");
  const tbody = $("puArbTableBody");
  if (sumEl) {
    sumEl.textContent = mi
      ? `Profitable Trade Routes (${routes.length} routes · ${shorts.length} shortages)`
      : "Profitable Trade Routes";
  }
  if (rdEl) {
    rdEl.textContent = mi
      ? `Scanned ${Number(mi.stations_scanned || 0)} stations · ${shorts.length} shortages · ${routes.length} profitable trade routes`
      : "Scanning Sol station markets…";
  }
  const sig = JSON.stringify(routes.slice(0, 10).map((r) => [r.source_station_id, r.dest_station_id, r.commodity_id, r.est_100kg_profit_cr, r.crisis_boost]));
  if (sig === lastSolMarketsSig) return;
  lastSolMarketsSig = sig;
  if (tbody) {
    tbody.replaceChildren();
    if (!routes.length) {
      const tr = document.createElement("tr");
      const th = document.createElement("th");
      th.scope = "row";
      th.textContent = "—";
      const td1 = document.createElement("td");
      td1.textContent = "No positive-margin routes matched filter.";
      const td2 = document.createElement("td");
      td2.textContent = "—";
      const td3 = document.createElement("td");
      td3.textContent = "—";
      tr.append(th, td1, td2, td3);
      tbody.appendChild(tr);
    } else {
      routes.slice(0, 10).forEach((r) => {
        const tr = document.createElement("tr");
        const th = document.createElement("th");
        th.scope = "row";
        th.textContent = `${r.commodity_name || r.commodity_id}${r.crisis_boost ? " [CRISIS]" : ""}`;

        const tdRoute = document.createElement("td");
        tdRoute.textContent = `${sanitizeDisplayName(r.source_name || r.source_station_id)} (${Number(r.buy_cr_per_unit || 0).toFixed(2)}) -> ${sanitizeDisplayName(r.dest_name || r.dest_station_id)} (${Number(r.sell_cr_per_unit || 0).toFixed(2)})`;

        const tdProf = document.createElement("td");
        tdProf.style.color = "#62f5a8";
        tdProf.textContent = `+${Number(r.est_100kg_profit_cr || 0).toFixed(0)} Cr`;

        const tdAct = document.createElement("td");
        const chBtn = document.createElement("button");
        chBtn.type = "button";
        chBtn.className = "btn teal";
        chBtn.textContent = "CHARTER";
        chBtn.setAttribute("aria-label", `Configure SPOT_TRADE charter for ${r.commodity_id} to ${r.dest_station_id}`);
        chBtn.addEventListener("click", () => {
          const cDet = $("puCareerDetails");
          if (cDet) cDet.open = true;
          const mSel = $("puCharterModeSelect");
          const dSel = $("puCharterDestSelect");
          const cSel = $("puCharterCommSelect");
          if (mSel) mSel.value = "SPOT_TRADE";
          if (dSel) {
            if (![...dSel.options].some((o) => o.value === r.dest_station_id)) {
              const opt = document.createElement("option");
              opt.value = String(r.dest_station_id);
              opt.textContent = sanitizeDisplayName(r.dest_name || r.dest_station_id);
              dSel.appendChild(opt);
            }
            dSel.value = String(r.dest_station_id);
          }
          if (cSel && [...cSel.options].some((o) => o.value === r.commodity_id)) {
            cSel.value = String(r.commodity_id);
          }
          syncCharterDepositVisibility();
          setStatusMsg(`CHARTER PREFILLED: SPOT_TRADE ${r.commodity_id} -> ${r.dest_station_id}`);
        });
        tdAct.appendChild(chBtn);

        tr.append(th, tdRoute, tdProf, tdAct);
        tbody.appendChild(tr);
      });
    }
  }
}

function updateApproveConsequenceBox() {
  const box = $("puApproveConsequence");
  const planBtn = $("puPlanBtn");
  if (planBtn) {
    planBtn.textContent = candidates.length > 0 ? "Recalculate route" : "Calculate route";
  }
  if (!box) return;
  if (!selectedCandidate) {
    box.hidden = true;
    box.textContent = "";
    return;
  }
  const dstName = stationLabel(selectedCandidate.dest_station_id || $("puDestSelect")?.value || "");
  const prof = prettyToken(selectedCandidate.profile_name || "Balanced");
  const estFuel = formatMassKg(Number(selectedCandidate.estimated_propellant_kg || 0), { decimals: 1 });
  const actualFuelVal = Number(latestState?.engineering?.main_fuel_kg ?? latestState?.main_fuel_kg ?? NaN);
  const tankNote = Number.isFinite(actualFuelVal) ? ` · Tank ${formatMassKg(actualFuelVal, { decimals: 0 })} [ACTUAL]` : "";
  const apStatus = String(latestState?.active_plan?.status || "IDLE").toUpperCase();
  const hasActivePlan = Boolean(latestState?.active_plan && !["IDLE", "COMPLETED", "ABORTED"].includes(apStatus));
  const lines = [
    `${dstName} · ${prof} · Estimated fuel use: ${estFuel} [EST.]${tankNote}`,
    hasActivePlan ? "This replaces the active plan." : "",
    "The ship can continue after you disconnect.",
  ].filter(Boolean);
  box.textContent = lines.join(" ");
  box.hidden = false;
}

function renderCandidates() {
  const box = $("puCandList");
  const { paused: clkPaused, rateNum: clkRateNum, effRate: clkEffRate } = effectiveClockRate(latestState?.clock || latestUniverse?.clock);
  const sig = `${candidates.map((c) => c.plan_id).join(",")}|${selectedCandidate?.plan_id || ""}|${clkPaused ? "P" : clkRateNum}`;
  if (sig === lastCandSig && box.childElementCount > 0) {
    $("puApproveBtn").disabled = isObserverReadOnly() || !selectedCandidate;
    updateApproveConsequenceBox();
    return;
  }
  lastCandSig = sig;
  const metaEl = $("puCandMeta");
  if (!candidates.length) {
    if (metaEl) {
      metaEl.hidden = true;
      metaEl.textContent = "";
    }
    box.replaceChildren(
      mkEl("div", {
        className: "mono",
        style: "font-size:14px;color:var(--muted);",
        textContent: "Select a destination and select Calculate route to compute transfer options.",
      })
    );
    $("puApproveBtn").disabled = true;
    updateApproveConsequenceBox();
    return;
  }
  box.replaceChildren(...candidates.map((c, idx) => {
    const tofTxt = (!clkPaused && clkEffRate > 1.01)
      ? `${formatDuration(c.tof_s)} (~${formatDuration(Number(c.tof_s || 0) / clkEffRate)} @ ${clkRateNum}x)`
      : formatDuration(c.tof_s);
    const isBr = String(c.transfer_kind || "") === "BRACHISTOCHRONE";
    const gTag = isBr ? ` · ${Number(c.accel_g || 0.3).toFixed(1)} g flip` : "";
    const dvVal = Number(c.total_dv_mps || 0);
    const dvTxt = dvVal >= 2000 ? formatSpeed(dvVal / 1000, "km/s", { decimals: 1 }) : formatSpeed(dvVal, "m/s", { decimals: 1 });
    const burnLine = isBr && c.burn_profile ? ` · ${c.burn_profile}` : "";
    return mkEl("div", { className: `pu-cand-card ${selectedCandidate?.plan_id === c.plan_id ? "selected" : ""}` },
      mkEl("div", {},
        mkEl("div", { style: "font-weight:700;color:var(--ink);", textContent: `${prettyToken(c.profile_name)}${gTag} · ${prettyToken(c.arrival_mode || "Dock")} · Travel ${tofTxt} [EST.]` }),
        mkEl("div", {
          className: "mono",
          style: "font-size:13px;color:var(--muted);",
          textContent: `Fuel ${formatMassKg(Number(c.estimated_propellant_kg || 0), { decimals: 1 })} [EST.] · Reach ${dvTxt}${burnLine} · Light delay ${Number(c.light_delay_s || 0).toFixed(1)}\u00a0s`,
        })
      ),
      mkEl("button", {
        className: "btn teal",
        type: "button",
        textContent: selectedCandidate?.plan_id === c.plan_id ? "Selected" : "Select",
        onClick: async () => {
          selectedCandidate = candidates[idx];
          selectedCandidate.trajectory_samples = await fetchAllTrajectoryPages(selectedCandidate.plan_id);
          renderCandidates();
          drawCeresMap();
        },
      })
    );
  }));
  if (metaEl) {
    const sel = selectedCandidate || candidates[0];
    const alts = Array.isArray(sel?.alternate_stations) ? sel.alternate_stations.map((a) => stationLabel(a.station_id)) : [];
    let flipNote = "";
    if (sel?.transfer_kind === "BRACHISTOCHRONE" && sel?.flip_epoch_ns != null) {
      const flDt = Math.max(0, (Number(sel.flip_epoch_ns) - Number(sel.depart_epoch_ns || 0)) / 1e9);
      flipNote = ` · ${Number(sel.accel_g || 0.3).toFixed(2)} g · Flip in ${formatDuration(flDt)} [EST.]`;
    }
    metaEl.hidden = false;
    metaEl.textContent = `Frame: ${frameLabel(sel?.trajectory_frame || "", document.documentElement.dataset.puUiMode === "advanced")} · Drive: ${prettyToken(sel?.drive_profile_id || "?")}${flipNote}${alts.length ? ` · Alternates: ${alts.join(", ")}` : ""}`;
  }
  $("puApproveBtn").disabled = isObserverReadOnly() || !selectedCandidate;
  updateApproveConsequenceBox();
}

function renderBridgeControls() {
  const pill = $("puAssistPill");
  const readout = $("puBridgeReadout");
  if (!pill || !readout) return;
  const bv = latestState?.bridge_view || {};
  const refSt = bv.reference_station || {};
  const dm = refSt.dock_metrics || {};
  const la = bv.local_assist || {};
  const tel = bv.telemetry || {};
  const mode = String(la.mode || latestState?.assist_mode || "MANUAL").toUpperCase();
  const phase = String(la.phase || latestState?.assist_phase || "IDLE").toUpperCase();
  const active = mode !== "MANUAL";
  const cdRem = Number(la.countdown_s ?? latestState?.hard_flip_countdown_s ?? 0);
  const isHardBrace = mode === "HARD_FLIP_BURN" && phase === "BRACE";
  const dockState = String(refSt.dock_state || (latestState?.orbital_state?.docked_station_id ? "HARD_LATCH" : "FREE"));
  const corrOk = Boolean(dm.corridor_ok);
  pill.textContent = isHardBrace
    ? `HARD FLIP & BURN · BRACE ${cdRem > 0 ? `${cdRem.toFixed(1)}s` : ""}`.trim()
    : (active ? `${mode === "HARD_FLIP_BURN" ? "HARD FLIP & BURN" : mode} · ${phase}` : (latestState?.armed ? "HELM ARMED" : "MANUAL"));
  pill.className = `pill mono ${corrOk ? "green" : (isHardBrace ? "amber" : (active ? "teal" : (latestState?.armed ? "amber" : "muted")))}`;
  const hardBtn = $("puAssistHardFlipBtn");
  if (hardBtn) {
    hardBtn.textContent = isHardBrace ? "MARK NOW! [SHF+B]" : "HARD FLIP [SHF+B]";
    hardBtn.className = `btn ${isHardBrace ? "green" : "danger"}`;
  }
  const rng = tel.range_m != null ? `${Number(tel.range_m).toFixed(1)} m` : "--";
  const spd = tel.speed_mps != null ? `${Number(tel.speed_mps).toFixed(2)} m/s` : "--";
  const stName = refSt.station_id ? `${refSt.station_id}/${refSt.berth_id || "berth"}` : "OPEN SPACE";
  readout.textContent = `${dockState} · ${stName} · RNG ${rng} · VREL ${spd} · CORRIDOR ${corrOk ? "READY [L]" : "OPEN"}`;
  const latchBtn = $("puDockLatchBtn");
  if (latchBtn) {
    latchBtn.className = `btn ${corrOk ? "green" : "amber"}`;
  }
  const cbt = bv.combat || {};
  const wrecks = Array.isArray(bv.nearby_wrecks) ? bv.nearby_wrecks : [];
  const salvReadyCount = wrecks.filter((w) => Boolean(w.salvage_ready)).length;
  const pdcMode = String(cbt.pdc_mode || "HOLD").toUpperCase();
  const pdcPill = $("puPdcPill");
  if (pdcPill) {
    pdcPill.textContent = cbt.pdc_blind_arc ? `PDC: ${pdcMode} (BLIND)` : `PDC: ${pdcMode}`;
    pdcPill.className = `pill mono ${cbt.pdc_blind_arc ? "amber" : (pdcMode === "HOLD" ? "muted" : "teal")}`;
  }
  const pdcSel = $("puPdcModeSelect");
  if (pdcSel && document.activeElement !== pdcSel && Array.from(pdcSel.options).some((o) => o.value === pdcMode)) {
    pdcSel.value = pdcMode;
  }
  const cbtEl = $("puCombatReadout");
  const solEl = $("puFireSolutionBanner");
  const salvosArr = Array.isArray(bv.salvos) ? bv.salvos : [];
  const incomingSalvos = salvosArr.filter((s) => Boolean(s.incoming));
  if (solEl) {
    const fs = cbt.fire_solution;
    if (incomingSalvos.length > 0) {
      const nearestTti = incomingSalvos
        .map((s) => (s.tti_s != null ? Number(s.tti_s) : 999))
        .sort((a, b) => a - b)[0];
      solEl.textContent = `INCOMING TORPEDO (${incomingSalvos.length} · Impact in ${nearestTti < 900 ? `${nearestTti.toFixed(1)}s` : "?"}) — Set PDC: INTERCEPT & deploy CHAFF [G]!`;
      solEl.style.color = "#ff8066";
      solEl.style.borderColor = "rgba(255,128,102,0.55)";
    } else if (fs && typeof fs === "object") {
      solEl.textContent = `${fs.locked ? "LOCKED" : "CONTACT"} ${String(fs.target_id || "").toUpperCase()} · ${Number(fs.range_km ?? 0).toFixed(1)} km · Closing ${Number(fs.closing_mps ?? 0).toFixed(0)} m/s — ${fs.advice || "Ready"}`;
      solEl.style.color = (fs.locked && fs.boresight_aligned && fs.rail_in_range) ? "#62f5a8" : (fs.locked ? "#ffb275" : "#8de4dd");
      solEl.style.borderColor = (fs.locked && fs.boresight_aligned && fs.rail_in_range) ? "rgba(98,245,168,0.45)" : "rgba(141,228,221,0.28)";
    } else {
      solEl.textContent = "No active tactical target — use LIDAR PING or pick a target below.";
      solEl.style.color = "#9fb6d0";
      solEl.style.borderColor = "rgba(141,228,221,0.22)";
    }
  }
  const probesArr = Array.isArray(bv.probes) ? bv.probes : [];
  if (cbtEl) {
    const railTxt = `RAIL ${Number(cbt.railgun_ammo ?? 0)}/${Number(cbt.railgun_ammo_cap ?? 0)}`;
    const torpTxt = `TORP ${Number(cbt.torpedo_ammo ?? 0)}/${Number(cbt.torpedo_ammo_cap ?? 0)}`;
    const cmTxt = `CM ${Number(cbt.cm_ammo ?? 0)}`;
    const prbTxt = `PRB ${Number(cbt.probe_ammo ?? 0)}/${Number(cbt.probe_ammo_cap ?? 0)}${probesArr.length ? ` (${probesArr.length} LIVE)` : ""}`;
    const pdTxt = `PDC ${Number(cbt.pd_ammo ?? 0)} · CAP ${Number(cbt.pd_capacitor_mj ?? 0).toFixed(1)}/${Number(cbt.pd_capacitor_max_mj ?? 12).toFixed(0)}MJ`;
    const pingTxt = cbt.ping_active ? ` · PING ${Number(cbt.ping_remaining_s ?? 0).toFixed(0)}s` : "";
    const wkTxt = wrecks.length ? ` · WRECKS ${wrecks.length}${salvReadyCount ? ` (${salvReadyCount} READY)` : ""}` : "";
    const boreTxt = cbt.boresight_err_deg != null ? ` · BORE ${Number(cbt.boresight_err_deg).toFixed(1)}deg` : "";
    cbtEl.textContent = `${railTxt} · ${torpTxt} · ${cmTxt} · ${prbTxt} · ${pdTxt}${boreTxt}${pingTxt}${wkTxt}`;
  }
  const lpBtn = $("puLaunchProbeBtn");
  if (lpBtn) {
    const pa = Number(cbt.probe_ammo ?? 0);
    const pc = Number(cbt.probe_ammo_cap ?? 0);
    lpBtn.textContent = `PROBE (${pa}/${pc})`;
    lpBtn.disabled = pa <= 0;
  }
  const ppBtn = $("puPulseProbeBtn");
  if (ppBtn) {
    const canPulse = probesArr.some((p) => !p.pulse_used);
    const pulsing = probesArr.some((p) => Boolean(p.pulsing));
    ppBtn.disabled = !canPulse;
    ppBtn.textContent = pulsing ? "PROBE PULSING" : "PULSE PROBE";
  }
  const salvBtn = $("puSalvageWreckBtn");
  if (salvBtn) {
    salvBtn.className = `btn ${salvReadyCount > 0 ? "green" : "teal"}`;
    salvBtn.textContent = salvReadyCount > 0 ? `SALVAGE READY (${salvReadyCount}) [T]` : "SALVAGE WRECK [T]";
  }
  const commBtn = $("puCommissionBtn");
  if (commBtn) {
    const isDest = String(latestState?.orbital_state?.fidelity || latestState?.fidelity || "").toUpperCase() === "DESTROYED";
    commBtn.hidden = !isDest;
  }
  const bSel = $("puBountySelect");
  if (bSel) {
    const prevVal = bSel.value;
    const sig = latestBounties.map((b) => `${b.bounty_id}:${b.status}:${b.assigned_ship_id || ""}`).join("|");
    if (bSel.dataset.sig !== sig) {
      bSel.dataset.sig = sig;
      bSel.replaceChildren();
      if (!latestBounties.length) {
        bSel.append(mkEl("option", { value: "", textContent: "No pirate bounties posted" }));
      } else {
        for (const b of latestBounties) {
          const stTag = b.status === "ACTIVE" ? "[ACTIVE] " : (b.status === "SETTLED" ? "[PAID] " : "");
          const lbl = `${stTag}${b.title} · ${Number(b.reward_cr || 0).toFixed(0)} Cr (${b.patrol_radius_km} km)`;
          bSel.append(mkEl("option", { value: b.bounty_id, textContent: lbl }));
        }
        if (prevVal && latestBounties.some((b) => b.bounty_id === prevVal)) {
          bSel.value = prevVal;
        }
      }
    }
    const selB = latestBounties.find((b) => b.bounty_id === bSel.value);
    if ($("puBountyAcceptBtn")) $("puBountyAcceptBtn").disabled = !selB || selB.status !== "OFFERED";
    if ($("puBountyCancelBtn")) $("puBountyCancelBtn").disabled = !selB || selB.status !== "ACTIVE";
  }
  const engDcEl = $("puEngDcReadout");
  if (engDcEl) {
    const comps = cbt.compartments || {};
    const atmoTxt = comps.atmo_status ? `${comps.atmo_status} (${Number(comps.mean_pressure_kpa ?? 101.3).toFixed(0)} kPa)` : "PRESSURIZED";
    const radDep = cbt.radiator_deployed !== false;
    const jamOn = Boolean(cbt.jammer_active);
    const jDoses = Number(cbt.juice_doses ?? 3);
    const jCap = Number(cbt.juice_doses_cap ?? 3);
    const jAct = Boolean(cbt.juice_active);
    const tgtSub = cbt.target_subsystem ? String(cbt.target_subsystem).toUpperCase() : "AUTO";
    engDcEl.textContent = `Atmo ${atmoTxt} · Radiators ${radDep ? "Extended" : "Retracted (stealth)"} · IR ${Number(cbt.ir_signature_kw ?? 0).toFixed(1)}\u00a0kW · Acceleration aid ${jDoses}/${jCap}${jAct ? ` (${Number(cbt.juice_timer_s ?? 0).toFixed(0)}\u00a0s)` : ""} · EW ${jamOn ? "Jamming" : "Off"} · Target ${tgtSub}`;
    const seatOwners = (latestState && latestState.seat_owners) ? latestState.seat_owners : {};
    const myAcct = String(latestUniverse?.principal?.account_id || "");
    const ownsSeat = (s) => {
      const o = String(seatOwners?.[s] || "");
      return Boolean(myAcct && o && (o === myAcct || o.startsWith(`${myAcct}:`)));
    };
    const engBtn = $("puClaimEngBtn");
    if (engBtn) {
      const heldE = ownsSeat("engineering");
      engBtn.setAttribute("aria-pressed", heldE ? "true" : "false");
      engBtn.textContent = heldE ? "RELEASE ENG" : (seatOwners.engineering ? "ENG OCCUPIED" : "CLAIM ENG");
      engBtn.className = `btn ${heldE ? "green" : "teal"}`;
    }
    const opsBtn = $("puClaimOpsBtn");
    if (opsBtn) {
      const heldO = ownsSeat("ops");
      opsBtn.setAttribute("aria-pressed", heldO ? "true" : "false");
      opsBtn.textContent = heldO ? "RELEASE OPS" : (seatOwners.ops ? "OPS OCCUPIED" : "CLAIM OPS");
      opsBtn.className = `btn ${heldO ? "green" : "teal"}`;
    }
    const radBtn = $("puRadiatorToggleBtn");
    if (radBtn) {
      radBtn.setAttribute("aria-pressed", radDep ? "true" : "false");
      radBtn.textContent = radDep ? "RADIATORS: EXT" : "RADIATORS: STEALTH";
      radBtn.className = `btn ${radDep ? "teal" : "amber"}`;
    }
    const jBtn = $("puJuiceBtn");
    if (jBtn) {
      jBtn.textContent = jAct ? `Acceleration aid active (${jDoses})` : `Use acceleration aid (${jDoses})`;
      jBtn.className = `btn ${jAct ? "green" : "amber"}`;
      jBtn.disabled = jDoses <= 0;
    }
    const jamBtn = $("puJammerToggleBtn");
    if (jamBtn) {
      jamBtn.setAttribute("aria-pressed", jamOn ? "true" : "false");
      jamBtn.textContent = jamOn ? "EW JAMMER: ON" : "EW JAMMER: OFF";
      jamBtn.className = `btn ${jamOn ? "danger" : "amber"}`;
    }
    const subSel = $("puTargetSubsysSelect");
    if (subSel && document.activeElement !== subSel) {
      subSel.value = cbt.target_subsystem ? String(cbt.target_subsystem).toLowerCase() : "auto";
    }
    const deckGrid = $("puDeckDcGrid");
    if (deckGrid && Array.isArray(comps.decks)) {
      const deckSig = comps.decks.map((d) => `${d.id}:${d.state}:${Math.round(Number(d.pressure_kpa ?? 101))}:${d.hatch_sealed ? 1 : 0}:${d.vent_open ? 1 : 0}:${d.dc_team ? 1 : 0}`).join("|");
      if (deckGrid.dataset.sig !== deckSig) {
        deckGrid.dataset.sig = deckSig;
        deckGrid.replaceChildren();
        for (const d of comps.decks) {
          const cid = String(d.id || "");
          const lbl = String(d.label || cid);
          const card = mkEl("div", {
            className: "mono",
            style: "border:1px solid rgba(141,228,221,0.22);border-radius:4px;padding:6px;font-size:11px;background:rgba(10,18,28,0.65);",
          });
          card.append(mkEl("div", {
            style: `font-weight:700;color:${(d.state === "FIRE" || d.state === "BREACH") ? "#fd826b" : (d.dc_team ? "#62f5a8" : "#8de4dd")};`,
            textContent: `${lbl.toUpperCase()} · ${d.state || "NOMINAL"}${d.dc_team ? " [DC]" : ""}`,
          }));
          card.append(mkEl("div", {
            style: "color:#b8d7ee;margin:2px 0 4px;",
            textContent: `${Number(d.pressure_kpa ?? 101.3).toFixed(0)} kPa · F ${Math.round(Number(d.fire_level ?? 0) * 100)}% · B ${Math.round(Number(d.breach_rate ?? 0) * 100)}%`,
          }));
          const row = mkEl("div", { style: "display:flex;flex-wrap:wrap;gap:4px;" });
          const sealBtn = mkEl("button", {
            type: "button",
            className: `btn ${d.hatch_sealed ? "amber" : "teal"}`,
            textContent: d.hatch_sealed ? "OPEN" : "SEAL",
          });
          sealBtn.setAttribute("aria-label", `${d.hatch_sealed ? "Open" : "Seal"} ${lbl} hatch`);
          sealBtn.setAttribute("aria-pressed", d.hatch_sealed ? "true" : "false");
          sealBtn.dataset.deckAction = "hatch_seal";
          sealBtn.dataset.deckId = cid;
          sealBtn.dataset.deckVal = d.hatch_sealed ? "0" : "1";
          const isVac = Boolean(d.vacuum) || Boolean(d.vent_open);
          const ventBtn = mkEl("button", {
            type: "button",
            className: `btn ${isVac ? "green" : "amber"}`,
            textContent: isVac ? "PRESS" : "VENT",
          });
          ventBtn.setAttribute("aria-label", `${isVac ? "Pressurize" : "Vent"} ${lbl} deck`);
          ventBtn.dataset.deckAction = "vent_comp";
          ventBtn.dataset.deckId = cid;
          ventBtn.dataset.deckVal = isVac ? "0" : "1";
          const dcBtn = mkEl("button", {
            type: "button",
            className: `btn ${d.dc_team ? "green" : "teal"}`,
            textContent: d.dc_team ? "RECALL" : "DC",
          });
          dcBtn.setAttribute("aria-label", `${d.dc_team ? "Recall DC team from" : "Dispatch DC team to"} ${lbl}`);
          dcBtn.dataset.deckAction = "dc_send";
          dcBtn.dataset.deckId = d.dc_team ? "recall" : cid;
          row.append(sealBtn, ventBtn, dcBtn);
          card.append(row);
          deckGrid.append(card);
        }
      }
    }
  }
  const shipOsLog = $("puShipOsLog");
  if (shipOsLog && Array.isArray(bv.chat)) {
    let lastId = Number(shipOsLog.dataset.lastChatId || "0");
    for (const m of bv.chat) {
      const mid = Number(m?.id || 0);
      if (mid > lastId) {
        lastId = mid;
        const row = mkEl("div", {
          style: "color:#b3a1de;",
          textContent: `[${String(m.seat || "crew").toUpperCase()} · ${String(m.sender || "crew")}] ${String(m.text || "")}`,
        });
        shipOsLog.append(row);
      }
    }
    shipOsLog.dataset.lastChatId = String(lastId);
    while (shipOsLog.children.length > 48) {
      shipOsLog.removeChild(shipOsLog.firstChild);
    }
    shipOsLog.scrollTop = shipOsLog.scrollHeight;
  }
  if (cbt.hud_bus_online === false) {
    const det = $("puShipOsDetails");
    if (det && !det.dataset.autoOpenedHud) {
      det.dataset.autoOpenedHud = "1";
      det.open = true;
    }
  }
  const cmdReadout = $("puCommandReadout");
  if (cmdReadout) {
    const cond = String(cbt.alert_condition || "GREEN").toUpperCase();
    const dcPrio = cbt.dc_priority_deck ? String(cbt.dc_priority_deck) : "auto";
    const iffMode = String(cbt.iff_mode || "COALITION").toUpperCase();
    const wos = (cbt.watch_officers && typeof cbt.watch_officers === "object") ? cbt.watch_officers : {};
    const engWo = wos.engineering || {};
    const opsWo = wos.ops || {};
    const actCnt = (engWo.active ? 1 : 0) + (opsWo.active ? 1 : 0);
    cmdReadout.textContent = `COND ${cond} · DC ${dcPrio === "auto" ? "AUTO" : prettyToken(dcPrio).toUpperCase()} · IFF ${iffMode} · AI WATCH: ${actCnt} ACTIVE`;
    cmdReadout.style.color = cond === "RED" ? "#fd826b" : (cond === "YELLOW" ? "#ffb275" : "#62f5a8");
    const cmdOwner = (latestState?.seat_owners && typeof latestState.seat_owners === "object") ? latestState.seat_owners.command : null;
    const myAcct = String(latestUniverse?.principal?.account_id || "");
    const holdsCmd = Boolean(cmdOwner && myAcct && (cmdOwner === myAcct || String(cmdOwner).startsWith(`${myAcct}:`)));
    const claimCmdBtn = $("puClaimCmdBtn");
    if (claimCmdBtn) {
      claimCmdBtn.textContent = holdsCmd ? "RELEASE CMD" : (cmdOwner ? "CMD OCCUPIED" : "CLAIM CMD");
      claimCmdBtn.setAttribute("aria-pressed", holdsCmd ? "true" : "false");
      claimCmdBtn.classList.toggle("green", holdsCmd);
    }
    for (const [bid, cval] of [["puCondGreenBtn", "GREEN"], ["puCondYellowBtn", "YELLOW"], ["puCondRedBtn", "RED"]]) {
      const b = $(bid);
      if (b) b.setAttribute("aria-pressed", cond === cval ? "true" : "false");
    }
    const dcSel = $("puDcPrioritySelect");
    if (dcSel && document.activeElement !== dcSel) dcSel.value = dcPrio;
    const iffSel = $("puIffSelect");
    if (iffSel && document.activeElement !== iffSel) iffSel.value = iffMode;
    for (const [seatKey, btnId, docId, stId, lbl] of [
      ["engineering", "puWoEngBtn", "puWoEngDocSelect", "puWoEngStatus", "ENG AI"],
      ["ops", "puWoOpsBtn", "puWoOpsDocSelect", "puWoOpsStatus", "OPS AI"],
    ]) {
      const info = wos[seatKey] || {};
      const en = Boolean(info.enabled);
      const act = Boolean(info.active);
      const doc = String(info.doctrine || "CONSERVATIVE").toUpperCase();
      const sOwner = (latestState?.seat_owners && typeof latestState.seat_owners === "object") ? latestState.seat_owners[seatKey] : null;
      const b = $(btnId);
      if (b) {
        b.textContent = `${lbl}: ${en ? "ON" : "OFF"}`;
        b.setAttribute("aria-pressed", en ? "true" : "false");
        b.classList.toggle("green", act);
        b.classList.toggle("amber", en && !act);
      }
      const ds = $(docId);
      if (ds && document.activeElement !== ds) ds.value = doc;
      const stEl = $(stId);
      if (stEl) {
        if (sOwner) {
          stEl.textContent = "HUMAN";
          stEl.style.color = "#8de4dd";
        } else if (act) {
          stEl.textContent = String(info.last_action || "ACTIVE").toUpperCase();
          stEl.style.color = "#62f5a8";
        } else if (en) {
          stEl.textContent = `ARMED (${doc.slice(0, 4)})`;
          stEl.style.color = "#ffb275";
        } else {
          stEl.textContent = "OPEN";
          stEl.style.color = "#9ab6d1";
        }
      }
    }
    const pinsArr = Array.isArray(bv.cic_pins) ? bv.cic_pins : [];
    const pinLeg = $("puCicPinLegend");
    if (pinLeg) pinLeg.textContent = `Shared CIC Tactical Pins (${pinsArr.length}/6)`;
    const pinsRo = $("puPinsReadout");
    if (pinsRo) {
      if (!pinsArr.length) {
        pinsRo.textContent = "No active CIC pins.";
      } else {
        pinsRo.textContent = pinsArr.slice(0, 4).map((p) => {
          const rp = Array.isArray(p.rel_position_m) ? p.rel_position_m : [0, 0, 0];
          const km = Math.hypot(Number(rp[0] || 0), Number(rp[1] || 0), Number(rp[2] || 0)) / 1000;
          return `[${String(p.kind || "WPT").slice(0, 3)}] ${String(p.label || p.id)} (${km.toFixed(1)}km)`;
        }).join(" · ");
      }
    }
    const alliesMap = (bv.datalink_allies && typeof bv.datalink_allies === "object") ? bv.datalink_allies : {};
    const allyKeys = Object.keys(alliesMap).sort();
    let optCnt = 0, rlyCnt = 0, occCnt = 0;
    for (const ak of allyKeys) {
      const lm = String(alliesMap[ak]?.link_mode || "OCCLUDED").toUpperCase();
      if (lm === "OPTICAL_LASER") optCnt += 1;
      else if (lm === "RADIO_RELAY") rlyCnt += 1;
      else occCnt += 1;
    }
    const c2Ords = Array.isArray(bv.c2_orders) ? bv.c2_orders : [];
    const c2Ro = $("puC2Readout");
    if (c2Ro) {
      const lastOrd = c2Ords.length ? c2Ords[c2Ords.length - 1] : null;
      const tail = lastOrd ? ` · LAST: ${String(lastOrd.kind || "")} -> ${prettyToken(lastOrd.target_ship || "")} [${String(lastOrd.status || "")}]` : "";
      c2Ro.textContent = `LINKS OPT:${optCnt} RLY:${rlyCnt} OCC:${occCnt} · ORD ${c2Ords.length}${tail}`;
    }
    const allySel = $("puC2AllySelect");
    if (allySel && document.activeElement !== allySel) {
      const prevVal = allySel.value;
      const sig = allyKeys.map((k) => `${k}:${alliesMap[k]?.link_mode || ""}:${alliesMap[k]?.docked ? 1 : 0}`).join("|");
      if (allySel.dataset.allySig !== sig) {
        allySel.dataset.allySig = sig;
        allySel.replaceChildren();
        if (!allyKeys.length) {
          const opt = document.createElement("option");
          opt.value = "";
          opt.textContent = "(no ally on body)";
          allySel.appendChild(opt);
        } else {
          for (const ak of allyKeys) {
            const info = alliesMap[ak] || {};
            const opt = document.createElement("option");
            opt.value = ak;
            const ltag = String(info.link_mode || "OCC").replace("OPTICAL_LASER", "OPT").replace("RADIO_RELAY", "RLY").replace("OCCLUDED", "OCC");
            opt.textContent = `${prettyToken(ak)} [${ltag}${info.docked ? " · DOCKED" : ""}]`;
            allySel.appendChild(opt);
          }
          if (prevVal && allyKeys.includes(prevVal)) allySel.value = prevVal;
        }
      }
    }
    const pendArr = Array.isArray(bv.c2_pending_for_me) ? bv.c2_pending_for_me : [];
    const pendBox = $("puC2PendingBox");
    const pendTxt = $("puC2PendingText");
    if (pendBox && pendTxt) {
      if (pendArr.length) {
        const p0 = pendArr[0];
        pendBox.hidden = false;
        pendBox.dataset.orderId = String(p0.order_id || "");
        pendTxt.textContent = `PROPOSAL [${p0.order_id}]: ${p0.kind} from ${prettyToken(p0.issuer_ship || "")}`;
      } else {
        pendBox.hidden = true;
        pendBox.dataset.orderId = "";
        pendTxt.textContent = "";
      }
    }
  }
  const resupReadout = $("puResupplyReadout");
  const resupSel = $("puResupplyTargetSelect");
  if (resupReadout && resupSel) {
    const manifold = (cbt.transfer_manifold && typeof cbt.transfer_manifold === "object" && cbt.transfer_manifold.connected_ship)
      ? cbt.transfer_manifold
      : null;
    const friendlyNear = (Array.isArray(bv.nearby_ships) ? bv.nearby_ships : []).filter((s) => !s.hostile);
    if (manifold) {
      resupReadout.textContent = `UMBILICAL READY -> ${prettyToken(String(manifold.connected_ship)).toUpperCase()} (${Number(manifold.distance_m || 0).toFixed(1)} m · ${Number(manifold.rel_speed_mps || 0).toFixed(2)} m/s) · EXACT MASS/AMMO CONSERVATION`;
      resupReadout.style.color = "#62f5a8";
    } else if (friendlyNear.length > 0) {
      const f0 = friendlyNear[0];
      resupReadout.textContent = `NEAREST FRIENDLY: ${prettyToken(String(f0.ship_id || "")).toUpperCase()} (${Number(f0.range_m || 0).toFixed(0)} m) · Close to <= 150 m & <= 2.5 m/s to connect umbilical.`;
      resupReadout.style.color = "#ffb275";
    } else {
      resupReadout.textContent = "No friendly ships in local sensor range — close within 150 m & <= 2.5 m/s to transfer supplies.";
      resupReadout.style.color = "#9ab6d1";
    }
    const prevVal = resupSel.value;
    const optKey = friendlyNear.map((s) => `${s.ship_id}:${s.umbilical_ready ? 1 : 0}`).join("|");
    if (resupSel.dataset.optKey !== optKey) {
      resupSel.dataset.optKey = optKey;
      resupSel.replaceChildren();
      if (friendlyNear.length === 0) {
        resupSel.append(mkEl("option", { value: "", textContent: "No friendly ship nearby" }));
      } else {
        for (const fs of friendlyNear) {
          const sidF = String(fs.ship_id || "");
          const rdyTag = fs.umbilical_ready ? " [READY]" : ` (${Number(fs.range_m || 0).toFixed(0)}m)`;
          resupSel.append(mkEl("option", { value: sidF, textContent: `${prettyToken(sidF).toUpperCase()}${rdyTag}` }));
        }
        if (prevVal && friendlyNear.some((s) => s.ship_id === prevVal)) {
          resupSel.value = prevVal;
        } else if (manifold?.connected_ship) {
          resupSel.value = String(manifold.connected_ship);
        }
      }
    }
  }
  const tethReadout = $("puTetherReadout");
  const tethBar = $("puTetherTensionBar");
  const tethSel = $("puTetherTargetSelect");
  const trimReadout = $("puTrimReadout");
  if (trimReadout) {
    const tethObj = (cbt.tether && typeof cbt.tether === "object") ? cbt.tether : { state: "FREE" };
    const tAtt = String(tethObj.state || "FREE").toUpperCase() === "ATTACHED";
    const tPct = tAtt ? Math.min(100, Math.round((Math.max(0, Number(tethObj.tension_n || 0)) / Math.max(1, Number(tethObj.max_tension_n || 12000))) * 100)) : 0;
    const rngTxt = tel.range_m != null ? `${Number(tel.range_m).toFixed(1)}m` : "--";
    const vrelTxt = tel.speed_mps != null ? `${Number(tel.speed_mps).toFixed(2)} m/s` : "--";
    const clsTxt = tel.closing_mps != null ? `${Number(tel.closing_mps) >= 0 ? "+" : ""}${Number(tel.closing_mps).toFixed(2)} m/s` : "--";
    const thrPct = Math.round(Math.max(0, Math.min(1, Number(latestState?.orbital_state?.throttle ?? currentTrimThrottle))) * 100);
    trimReadout.textContent = `TRIM · RNG ${rngTxt} · VREL ${vrelTxt} · CLS ${clsTxt} · THR ${thrPct}% · TENS ${tPct}%${tAtt && tPct > 75 ? " [HIGH TENSION]" : ""}`;
    trimReadout.style.color = (tAtt && tPct > 75) ? "#ffb275" : "#b8d7ee";
  }
  if (tethReadout && tethBar && tethSel) {
    const teth = (cbt.tether && typeof cbt.tether === "object") ? cbt.tether : { state: "FREE" };
    const tState = String(teth.state || "FREE").toUpperCase();
    const isAtt = tState === "ATTACHED";
    const tMax = Math.max(1, Number(teth.max_tension_n || 12000));
    const tTens = Math.max(0, Number(teth.tension_n || 0));
    const pct = isAtt ? Math.min(100, Math.round((tTens / tMax) * 100)) : 0;
    tethBar.value = pct;
    tethBar.classList.toggle("warn", isAtt && pct >= 60 && pct < 85);
    tethBar.classList.toggle("crit", isAtt && pct >= 85);
    if (isAtt) {
      const spMode = String(teth.spool_mode || "HOLD").toUpperCase();
      const delivNote = teth.deliver_ready
        ? ` · DELIVERY READY @ ${stationLabel(teth.deliver_station_id || "")}`
        : (teth.deliver_station_id ? ` · ${stationLabel(teth.deliver_station_id)} ${Number(teth.deliver_range_m ?? teth.deliver_distance_m ?? 0).toFixed(0)}m` : "");
      tethReadout.textContent = `ATTACHED -> ${prettyToken(String(teth.target_id || "")).toUpperCase()} (${String(teth.target_kind || "target").toUpperCase()}) · REST ${Number(teth.rest_length_m || 0).toFixed(1)}m · TENS ${tTens.toFixed(0)}/${tMax.toFixed(0)}N · WINCH ${spMode}${delivNote}`;
      tethReadout.style.color = teth.deliver_ready ? "#62f5a8" : (pct >= 85 ? "#fd826b" : "#8de4dd");
    } else if (tState === "SNAPPED") {
      tethReadout.textContent = `CABLE SNAPPED (PEAK ${Number(teth.peak_tension_n || 0).toFixed(0)} N) · Match velocity & re-attach tow tether.`;
      tethReadout.style.color = "#fd826b";
    } else {
      tethReadout.textContent = "TETHER FREE · Match speed (<= 1.25 m/s) near an undelivered wreck or friendly undocked ship to grapple.";
      tethReadout.style.color = "#b8d7ee";
    }
    const attachBtn = $("puTetherAttachBtn");
    const detachBtn = $("puTetherDetachBtn");
    const reelBtn = $("puTetherReelBtn");
    const holdBtn = $("puTetherHoldBtn");
    const payoutBtn = $("puTetherPayoutBtn");
    const deliverBtn = $("puTetherDeliverBtn");
    if (attachBtn) attachBtn.disabled = isAtt;
    if (detachBtn) detachBtn.disabled = !isAtt;
    if (reelBtn) reelBtn.disabled = !isAtt;
    if (holdBtn) holdBtn.disabled = !isAtt;
    if (payoutBtn) payoutBtn.disabled = !isAtt;
    if (deliverBtn) deliverBtn.disabled = !(isAtt && Boolean(teth.deliver_ready));
    const towCandidates = [];
    for (const w of wrecks) {
      if (!w || !w.wreck_id) continue;
      towCandidates.push({
        id: String(w.wreck_id),
        label: `WRECK ${prettyToken(String(w.origin_entity_id || w.wreck_id)).toUpperCase()} (${Number(w.range_m || 0).toFixed(0)}m${w.grapple_ready ? " · READY" : ""})`,
      });
    }
    const nearFriendly = (Array.isArray(bv.nearby_ships) ? bv.nearby_ships : []).filter((s) => s && !s.hostile && String(s.fidelity || "").toUpperCase() !== "DOCKED");
    for (const fs of nearFriendly) {
      const fsid = String(fs.ship_id || "");
      if (!fsid) continue;
      towCandidates.push({
        id: fsid,
        label: `SHIP ${prettyToken(fsid).toUpperCase()} (${Number(fs.range_m || 0).toFixed(0)}m)`,
      });
    }
    const tKey = towCandidates.map((c) => `${c.id}:${c.label}`).join("|");
    if (tethSel.dataset.optKey !== tKey && document.activeElement !== tethSel) {
      const prevT = tethSel.value;
      tethSel.dataset.optKey = tKey;
      tethSel.replaceChildren();
      if (!towCandidates.length) {
        tethSel.append(mkEl("option", { value: "", textContent: "(no towable wreck or ship nearby)" }));
      } else {
        for (const tc of towCandidates) {
          tethSel.append(mkEl("option", { value: tc.id, textContent: tc.label }));
        }
        if (prevT && towCandidates.some((c) => c.id === prevT)) {
          tethSel.value = prevT;
        }
      }
    }
    const rvWreckBtn = $("puTetherRendezvousBtn");
    if (rvWreckBtn) rvWreckBtn.disabled = isAtt || !tethSel.value;
    const stepsEl = $("puTetherStepsBanner");
    if (stepsEl) {
      const selWreck = wrecks.find((w) => w && w.wreck_id === tethSel.value) || wrecks[0] || null;
      if (isAtt && teth.deliver_ready) {
        stepsEl.textContent = `Step 3 READY · Click DELIVER TO BERTH (${stationLabel(teth.deliver_station_id || "")}) to collect salvage payout!`;
        stepsEl.style.color = "#62f5a8";
      } else if (isAtt) {
        stepsEl.textContent = "Step 3 · Keep tension under limit (HOLD or REEL), fly within delivery range of a station, then click DELIVER TO BERTH.";
        stepsEl.style.color = "#ffb275";
      } else if (selWreck && selWreck.grapple_ready) {
        stepsEl.textContent = "Step 1 OK · Inside grapple envelope! Step 2: Click ATTACH TETHER now -> Step 3: Tow to station & DELIVER TO BERTH.";
        stepsEl.style.color = "#62f5a8";
      } else if (selWreck) {
        stepsEl.textContent = `Step 1 · Click FLY TO WRECK or close to <=120m & <=1.25 m/s (now ${Number(selWreck.range_m || 0).toFixed(0)}m @ ${Number(selWreck.rel_speed_mps || 0).toFixed(2)} m/s) -> Step 2: ATTACH TETHER.`;
        stepsEl.style.color = "#8de4dd";
      } else {
        stepsEl.textContent = "Step 1: Approach <= 120 m & <= 1.25 m/s -> Step 2: ATTACH TETHER -> Step 3: Tow to station & DELIVER TO BERTH";
        stepsEl.style.color = "#8de4dd";
      }
    }
  }
  const contactsEl = $("puContactsReadout");
  if (contactsEl) {
    const nearArr = Array.isArray(bv.nearby_ships) ? bv.nearby_ships : [];
    const oorArr = Array.isArray(bv.fleet_contacts_out_of_range) ? bv.fleet_contacts_out_of_range : [];
    const truncN = Number(bv.nearby_ships_truncated || 0);
    const oorCount = Math.max(oorArr.length, Number(bv.out_of_range_ship_count || 0));
    const rngKm = Math.round(Number(bv.nearby_ships_range_m || 100000) / 1000);
    const fmtShip = (s, isOor = false) => {
      const nm = prettyToken(String(s.ship_id || "")).toUpperCase();
      const rm = Number(s.range_m || 0);
      const rTxt = rm >= 1000 ? `${(rm / 1000).toFixed(1)} km` : `${rm.toFixed(0)} m`;
      if (isOor) return `${nm} ${rTxt}`;
      if (s.occluded) {
        const occBy = prettyToken(String(s.occluded_by || "").replace(/^(station|body):/, "")).toUpperCase();
        return `${nm} ${rTxt} [OCCLUDED${occBy ? `: ${occBy}` : ""}]`;
      }
      if (s.hostile) {
        return `${nm} ${rTxt} [HOSTILE${s.detection ? `: ${s.detection}` : ""}]`;
      }
      return `${nm} ${rTxt} [CLEAR]`;
    };
    const parts = [];
    if (nearArr.length) {
      parts.push(`CONTACTS (<=${rngKm}km): ${nearArr.map((s) => fmtShip(s, false)).join(", ")}`);
    } else {
      parts.push(`CONTACTS (<=${rngKm}km): NONE IN RANGE`);
    }
    if (wrecks.length) {
      const wkLabels = wrecks.map((w) => {
        const rm = Number(w.range_m || 0);
        const rTxt = rm >= 1000 ? `${(rm / 1000).toFixed(1)} km` : `${rm.toFixed(0)} m`;
        const kg = (Number(w.alloy_kg || 0) + Number(w.cargo_kg || 0)).toFixed(0);
        return `${prettyToken(String(w.origin_entity_id || w.wreck_id || "")).toUpperCase()} ${rTxt} (${kg}kg${w.salvage_ready ? " READY" : ""})`;
      });
      parts.push(`WRECKS: ${wkLabels.join(", ")}`);
    }
    if (oorCount > 0) {
      const oorTxt = oorArr.length ? oorArr.map((s) => fmtShip(s, true)).join(", ") : `${oorCount} SHIP${oorCount === 1 ? "" : "S"}`;
      parts.push(`OUT OF RANGE (>${rngKm}km): ${oorTxt}`);
    }
    if (truncN > 0 || bv.wire_truncated) {
      parts.push(`WIRE TRUNCATED (+${truncN})`);
    }
    contactsEl.textContent = parts.join(" · ");
    contactsEl.style.color = (truncN > 0 || nearArr.some((s) => s.occluded)) ? "#ffb84d" : "#8de4dd";
  }
  const cbtSel = $("puCombatTargetSelect");
  if (cbtSel) {
    const cbtOpts = [];
    const seenTgt = new Set();
    const pushTgt = (id, label) => {
      const tid = String(id || "").trim();
      if (!tid || seenTgt.has(tid)) return;
      seenTgt.add(tid);
      cbtOpts.push({ id: tid, label });
    };
    const selNow = String(bv.selected_target_id || "").trim();
    for (const b of (latestBounties || [])) {
      if (b && b.status === "ACTIVE" && b.owned_by_ship && b.target_ship_id) {
        pushTgt(b.target_ship_id, `BOUNTY ${prettyToken(String(b.target_ship_id)).toUpperCase()}${selNow === b.target_ship_id ? " [LOCKED]" : ""}`);
      }
    }
    const nearAll = Array.isArray(bv.nearby_ships) ? bv.nearby_ships : [];
    for (const s of nearAll) {
      if (!s || !s.ship_id) continue;
      const rm = Number(s.range_m || 0);
      const rTxt = rm >= 1000 ? `${(rm / 1000).toFixed(1)}km` : `${rm.toFixed(0)}m`;
      const tag = s.hostile ? "HOSTILE" : "CONTACT";
      pushTgt(s.ship_id, `${tag} ${prettyToken(String(s.ship_id)).toUpperCase()} (${rTxt})${selNow === s.ship_id ? " [LOCKED]" : ""}`);
    }
    for (const w of wrecks) {
      if (!w || !w.wreck_id) continue;
      const rm = Number(w.range_m || 0);
      const rTxt = rm >= 1000 ? `${(rm / 1000).toFixed(1)}km` : `${rm.toFixed(0)}m`;
      pushTgt(w.wreck_id, `WRECK ${prettyToken(String(w.origin_entity_id || w.wreck_id)).toUpperCase()} (${rTxt})${selNow === w.wreck_id ? " [LOCKED]" : ""}`);
    }
    const activeCr = Array.isArray(latestCrises?.active_crises) ? latestCrises.active_crises : [];
    for (const cr of activeCr) {
      if (cr && cr.target_entity_id) {
        pushTgt(cr.target_entity_id, `CRISIS ${prettyToken(String(cr.target_entity_id)).toUpperCase()}${selNow === cr.target_entity_id ? " [LOCKED]" : ""}`);
      }
    }
    const cbtKey = `${selNow}|${cbtOpts.map((c) => `${c.id}:${c.label}`).join("|")}`;
    if (cbtSel.dataset.optKey !== cbtKey && document.activeElement !== cbtSel) {
      const prevC = cbtSel.value;
      cbtSel.dataset.optKey = cbtKey;
      cbtSel.replaceChildren();
      cbtSel.append(mkEl("option", { value: "", textContent: "(auto / nearest contact)" }));
      for (const opt of cbtOpts) {
        cbtSel.append(mkEl("option", { value: opt.id, textContent: opt.label }));
      }
      if (prevC && cbtOpts.some((c) => c.id === prevC)) {
        cbtSel.value = prevC;
      } else if (selNow && cbtOpts.some((c) => c.id === selNow)) {
        cbtSel.value = selNow;
      }
    }
  }
}

function webShipSession() {
  return `${latestUniverse?.principal?.account_id || "captain"}:web`;
}

async function sendShipCommand(command, { preferWs = true } = {}) {
  if (!activeShipId) {
    return { status: 0, data: { status: "denied", reason: "no_active_ship" } };
  }
  const sess = webShipSession();
  const cmdId = `web-${command.type || "cmd"}-${Date.now()}-${Math.floor(Math.random() * 1e5)}`;
  if (preferWs && wsLive && wsConn && wsConn.readyState === WebSocket.OPEN) {
    try {
      const ack = await new Promise((resolve) => {
        const timer = setTimeout(() => {
          pendingWsCmds.delete(cmdId);
          resolve(null);
        }, 3000);
        pendingWsCmds.set(cmdId, (res) => {
          clearTimeout(timer);
          resolve(res);
        });
        wsConn.send(JSON.stringify({
          type: "command",
          ship_id: activeShipId,
          command_id: cmdId,
          session: sess,
          command,
        }));
      });
      if (ack) {
        return { status: ack.status === "accepted" ? 200 : 400, data: ack, transport: "ws" };
      }
    } catch (_e) {}
  }
  const res = await api(`/api/v2/ships/${activeShipId}/commands`, {
    method: "POST",
    body: { command_id: cmdId, session: sess, command },
  });
  return { status: res.status, data: res.data || {}, transport: "rest" };
}

let wsReconnectTimer = null;
let wsRetryAttempt = 0;
let wsRecovering = false;
let wsIntentionalClose = false;

let lastFreshSnapshotMs = 0;

function updateStreamFreshnessPill(state = null) {
  const sp = $("puStreamPill");
  if (!sp) return;
  if (state === "auth_required") {
    sp.textContent = "Auth required";
    sp.className = "pill danger mono";
    sp.dataset.streamState = "auth_required";
    return;
  }
  if (state === "reconnecting") {
    sp.textContent = "Reconnecting";
    sp.className = "pill amber mono";
    sp.dataset.streamState = "reconnecting";
    return;
  }
  if (state === "backoff") {
    sp.textContent = "Backoff";
    sp.className = "pill amber mono";
    sp.dataset.streamState = "backoff";
    return;
  }
  if (state === "offline" || !wsLive) {
    sp.textContent = token ? "Connection lost" : "Signed out";
    sp.className = "pill muted mono";
    sp.dataset.streamState = "offline";
    return;
  }
  const ageS = lastFreshSnapshotMs > 0 ? Math.floor((Date.now() - lastFreshSnapshotMs) / 1000) : 0;
  if (ageS > 6) {
    const stale = formatAuthority("stale", ageS);
    sp.textContent = stale.text;
    sp.className = "pill amber mono";
    sp.dataset.streamState = "stale";
    return;
  }
  sp.textContent = "Live";
  sp.className = "pill green mono";
  sp.dataset.streamState = "live";
}

setInterval(() => {
  if (wsLive && lastFreshSnapshotMs > 0) {
    updateStreamFreshnessPill();
  }
}, 1000);

function scheduleWsReconnect(shipId, { closeCode = 0 } = {}) {
  if (wsReconnectTimer || wsIntentionalClose || !token || !shipId || authRejected) return;
  if (closeCode === 4401 || closeCode === 4403) {
    wsRecovering = false;
    setStatusMsg("Stream authentication rejected. Check Connection settings.", true);
    if (typeof updateStreamFreshnessPill === "function") {
      updateStreamFreshnessPill("auth_required");
    } else {
      const spAuth = $("puStreamPill");
      if (spAuth) {
        spAuth.textContent = "Auth required";
        spAuth.className = "pill danger mono";
      }
    }
    syncAuthModalStatus();
    return;
  }
  const rateLimited = closeCode === 4429 || closeCode === 429;
  const delays = rateLimited ? [10000, 15000, 22000, 30000] : [1000, 2000, 4000, 8000, 15000];
  const baseMs = delays[Math.min(wsRetryAttempt, delays.length - 1)];
  const jitterFactor = 0.8 + (Math.random() * 0.4);
  const delayMs = Math.round(baseMs * jitterFactor);
  wsRetryAttempt += 1;
  wsRecovering = true;
  if (typeof updateStreamFreshnessPill === "function") {
    updateStreamFreshnessPill(rateLimited ? "backoff" : "reconnecting");
  } else {
    const sp = $("puStreamPill");
    if (sp) {
      sp.textContent = rateLimited ? "Backoff" : "Reconnecting";
      sp.className = "pill amber mono";
    }
  }
  syncAuthModalStatus();
  wsReconnectTimer = setTimeout(() => {
    wsReconnectTimer = null;
    if (!wsIntentionalClose && token && activeShipId && !authRejected) {
      connectWs(activeShipId);
    }
  }, delayMs);
}

function closeWs({ resetRetry = true } = {}) {
  if (resetRetry) {
    wsIntentionalClose = true;
    wsRetryAttempt = 0;
    wsRecovering = false;
  }
  if (wsReconnectTimer) {
    clearTimeout(wsReconnectTimer);
    wsReconnectTimer = null;
  }
  for (const [, fn] of pendingWsCmds.entries()) {
    try { fn(null); } catch (_e) {}
  }
  pendingWsCmds.clear();
  if (wsPollTimer) {
    clearInterval(wsPollTimer);
    wsPollTimer = null;
  }
  if (wsConn) {
    try { wsConn.close(); } catch (_e) {}
    wsConn = null;
  }
  wsLive = false;
  updateStreamFreshnessPill("offline");
  syncAuthModalStatus();
}

function connectWs(shipId) {
  if (!token || !shipId || wsConn) return;
  wsIntentionalClose = false;
  if (wsReconnectTimer) {
    clearTimeout(wsReconnectTimer);
    wsReconnectTimer = null;
  }
  const seq = sessionSeq;
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  try {
    const ws = new WebSocket(`${proto}//${window.location.host}/ws/v2/stream`);
    wsConn = ws;
    ws.addEventListener("open", () => {
      if (seq !== sessionSeq) {
        ws.close();
        return;
      }
      ws.send(JSON.stringify({ type: "auth", token }));
    });
    ws.addEventListener("message", (ev) => {
      if (seq !== sessionSeq || ws !== wsConn) return;
      try {
        const msg = JSON.parse(ev.data);
        if (msg.type === "auth_ok") {
          const recovered = wsRecovering;
          wsLive = true;
          lastFreshSnapshotMs = Date.now();
          wsRetryAttempt = 0;
          wsRecovering = false;
          updateStreamFreshnessPill();
          syncAuthModalStatus();
          ws.send(JSON.stringify({ type: "subscribe", ship_id: shipId }));
          wsPollTimer = setInterval(() => {
            if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: "poll" }));
          }, 1200);
          if (recovered) {
            refreshAll({ forceState: true });
          }
        } else if (msg.type === "keyframe" && msg.state) {
          lastFreshSnapshotMs = Date.now();
          updateStreamFreshnessPill();
          const msgRev = Number(msg.revision ?? msg.state.entity_revision ?? msg.state.revision ?? -1);
          if (msgRev >= 0 && msgRev < latestRev) return;
          if (msgRev >= 0) latestRev = msgRev;
          latestState = msg.state;
          renderState();
        } else if (msg.type === "delta" && msg.changes && latestState) {
          lastFreshSnapshotMs = Date.now();
          updateStreamFreshnessPill();
          const msgRev = Number(msg.revision ?? -1);
          if (msgRev >= 0 && msgRev < latestRev) return;
          if (msgRev >= 0) latestRev = msgRev;
          const next = { ...latestState, ...msg.changes };
          if (Array.isArray(msg.removals)) {
            for (const rk of msg.removals) {
              delete next[rk];
            }
          }
          latestState = next;
          renderState();
        } else if (msg.type === "pong") {
          lastFreshSnapshotMs = Date.now();
          updateStreamFreshnessPill();
        } else if (msg.type === "command_ack") {
          lastFreshSnapshotMs = Date.now();
          const cid = String(msg.command_id || "");
          if (cid && pendingWsCmds.has(cid)) {
            const cb = pendingWsCmds.get(cid);
            pendingWsCmds.delete(cid);
            cb(msg.result || {});
          }
        } else if (msg.type === "auth_error" || msg.type === "session_revoked" || msg.type === "subscription_revoked") {
          setStatusMsg(`Stream disconnected (${msg.reason || msg.error || msg.type})`, true);
          closeWs({ resetRetry: true });
          refreshAll({ forceState: true });
        }
      } catch (_e) {}
    });
    ws.addEventListener("close", (ev) => {
      if (wsConn === ws) wsConn = null;
      if (wsPollTimer) {
        clearInterval(wsPollTimer);
        wsPollTimer = null;
      }
      wsLive = false;
      if (!wsIntentionalClose && token && activeShipId && !authRejected) {
        scheduleWsReconnect(activeShipId, { closeCode: Number(ev?.code || 0) });
      } else {
        updateStreamFreshnessPill("offline");
        syncAuthModalStatus();
      }
    });
    ws.addEventListener("error", () => {
      if (wsConn === ws) {
        try { ws.close(); } catch (_e) {}
      }
    });
  } catch (_e) {
    scheduleWsReconnect(shipId);
  }
}

async function fetchAllTrajectoryPages(planId) {
  const all = [];
  for (let pg = 0; pg < 32; pg += 1) {
    const tr = await api(`/api/v2/plans/${planId}/trajectory?page=${pg}`);
    if (tr.status !== 200 || !Array.isArray(tr.data?.samples)) break;
    all.push(...tr.data.samples);
    if (!tr.data.has_more) break;
  }
  return all;
}

async function ensureActiveTrajectory(planId) {
  if (!planId || planId === activeTrajPlanId) return;
  activeTrajPlanId = planId;
  activeTrajSamples = await fetchAllTrajectoryPages(planId);
  renderTradeSummary();
  drawCeresMap();
}

async function syncStandingOrders() {
  if (!activeShipId || standingOrdersDirty) return;
  const res = await api(`/api/v2/ships/${activeShipId}/standing-orders`);
  if (res.status === 200 && res.data) {
    latestStandingOrders = res.data.standing_orders || res.data;
    if (latestStandingOrders.min_fuel_reserve_kg != null) $("puMinFuelInput").value = String(latestStandingOrders.min_fuel_reserve_kg);
    if (latestStandingOrders.max_temp_k != null) $("puMaxTempInput").value = String(latestStandingOrders.max_temp_k);
    if (latestStandingOrders.auto_dock_authorized != null) $("puOfflineExecChk").checked = Boolean(latestStandingOrders.auto_dock_authorized);
  }
}

async function refreshAll({ forceState = true, includeSecondary = false } = {}) {
  pollTickCount += 1;
  if (!forceState && refreshController && !refreshController.signal.aborted) {
    return;
  }
  if (!forceState && wsLive && latestLifecycle === "RUNNING" && (pollTickCount % 4) !== 0) {
    return;
  }
  const seq = sessionSeq;
  if (refreshController) {
    refreshController.abort();
  }
  const myCtrl = new AbortController();
  refreshController = myCtrl;
  const signal = myCtrl.signal;
  try {
    await _runRefreshAll(forceState, seq, signal, includeSecondary);
  } finally {
    if (refreshController === myCtrl) {
      refreshController = null;
    }
  }
}

async function _runRefreshAll(forceState, seq, signal, includeSecondary = false) {
  sweepStaleBusyButtons();
  const canFastPath = Boolean(token && !authRejected);
  const shouldFetchState = Boolean(activeShipId) && (forceState || !wsLive || !latestState || (pollTickCount % 4) === 0);
  const needShipsList = canFastPath && (!activeShipId || !availableShips.length || !lastShipListSig || includeSecondary || (pollTickCount % 6) === 0);

  // Wave 1 (strictly <= 3 parallel HTTP/1.1 sockets): fetch /ready, /universe, and /state (or /ships) in 1 round trip!
  let ready;
  let uni = null;
  let prefetchedState = null;
  let prefetchedShips = null;
  if (!canFastPath) {
    ready = await api("/ready", { signal });
  } else if (shouldFetchState) {
    [ready, uni, prefetchedState] = await Promise.all([
      api("/ready", { signal }),
      api("/api/v2/universe", { signal }),
      api(`/api/v2/ships/${activeShipId}/state`, { signal }),
    ]);
  } else if (needShipsList) {
    [ready, uni, prefetchedShips] = await Promise.all([
      api("/ready", { signal }),
      api("/api/v2/universe", { signal }),
      api("/api/v2/ships", { signal }),
    ]);
  } else {
    [ready, uni] = await Promise.all([
      api("/ready", { signal }),
      api("/api/v2/universe", { signal }),
    ]);
  }
  if (ready.aborted || uni?.aborted || prefetchedState?.aborted || prefetchedShips?.aborted || seq !== sessionSeq) return;
  if (ready.status === 0) {
    $("puReadyPill").textContent = "Offline";
    $("puReadyPill").className = "pill danger";
    showAuthBanner(
      "Server unreachable",
      "Cannot reach the Sol server. Check Connection settings or start the server.",
      { isError: true, visible: true }
    );
    return;
  }

  const lc = String(ready.data.lifecycle || "");
  latestLifecycle = lc;
  if (ready.data.ready) {
    $("puReadyPill").textContent = lc === "RUNNING" ? "Running" : prettyToken(lc || "Ready");
    $("puReadyPill").className = "pill green";
  } else if (lc === "PAUSED") {
    $("puReadyPill").textContent = "Paused · 0x";
    $("puReadyPill").className = "pill amber";
  } else {
    $("puReadyPill").textContent = `Recovery · ${prettyToken(lc || String(ready.status))}`;
    $("puReadyPill").className = "pill danger";
    showAuthBanner(
      `Server recovery required`,
      "Outage recovery is required before flight resumes. Preview Freeze or Advance, then commit recovery.",
      { isError: true, visible: true }
    );
  }

  if (!token) {
    $("puPrincipalPill").hidden = true;
    showAuthBanner(
      "CONNECT TO PERSISTENT UNIVERSE",
      "Click OPEN WEB UI in Godot, click LOAD ceres_tokens.json, or paste your Account Bearer Token in the header.",
      { isError: false, visible: true }
    );
    drawCeresMap();
    return;
  }

  if (authRejected) return;

  // When WS live or paused in RECOVERY_REQUIRED with existing state, avoid spamming heavy metadata unless periodic or forced
  if (!forceState && lc === "RECOVERY_REQUIRED" && latestUniverse && latestState && (pollTickCount % 4) !== 0) {
    return;
  }

  // 1. Verify principal & live universe metadata (already fetched in Wave 1!)
  if (!uni) {
    uni = await api("/api/v2/universe", { signal });
    if (uni.aborted || seq !== sessionSeq) return;
  }
  if (uni.status === 401) {
    authRejected = true;
    closeWs();
    if (pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
    // Clear stale rejected token from localStorage so page reloads do not get stuck in a 401 loop!
    saveStorage(STORAGE_TOKEN_KEY, "");
    $("puPrincipalPill").textContent = "401 REJECTED";
    $("puPrincipalPill").className = "pill danger mono";
    $("puPrincipalPill").hidden = false;
    showAuthBanner(
      "AUTHENTICATION REJECTED (HTTP 401)",
      "Your bearer token does not match the running Persistent Universe database (for example, a different ceres_pu.db is running on this port). Click LOAD ceres_tokens.json to select the matching token file, or click OPEN WEB UI from Godot.",
      { isError: true, visible: true }
    );
    $("puAbsenceHeadline").textContent = "Authentication failed (401) — load matching ceres_tokens.json or reopen from Godot OPEN WEB UI.";
    $("puAbsenceStats").textContent = "";
    setStatusMsg("401 Unauthorized — stale or mismatched token cleared.", true);
    return;
  }

  if (uni.status === 200) {
    latestUniverse = uni.data;
    updateClockUi(uni.data.clock);
    const p = uni.data.principal || {};
    const dispName = String(p.display_name || p.account_id || "Pilot").trim();
    const roleLbl = p.role === "ADMIN" ? "Admin" : (isObserverReadOnly() ? "Observer · View only" : "Crew");
    $("puPrincipalPill").textContent = `${dispName} · ${roleLbl}`;
    $("puPrincipalPill").className = `pill ${isObserverReadOnly() ? "amber" : "green"} mono`;
    $("puPrincipalPill").hidden = false;
    refreshAdminCapPill();
    await ensureCatalogueLoaded(uni.data.catalogue_hash, signal);
    if (signal.aborted || seq !== sessionSeq) return;
  }

  // 2. Discover visible & controllable ships when needed (using Wave 1 prefetch if available)
  if (needShipsList) {
    const sh = prefetchedShips || await api("/api/v2/ships", { signal });
    if (sh.aborted || seq !== sessionSeq) return;
    if (sh.status === 200 && Array.isArray(sh.data?.ships)) {
      availableShips = sh.data.ships;
      renderShipSelect();
      const ctrlShips = availableShips.filter((s) => s && s.controllable !== false);
      const validIds = new Set(availableShips.map((s) => s.ship_id));
      if (!activeShipId || (validIds.size > 0 && !validIds.has(activeShipId))) {
        const pick = ctrlShips[0] || availableShips[0] || null;
        if (pick) {
          activeShipId = pick.ship_id;
          saveStorage(STORAGE_SHIP_KEY, activeShipId);
          renderShipSelect();
          prefetchedState = null;
        }
      }
    }
  }

  if (!activeShipId) {
    if ($("puGrantsBox")) $("puGrantsBox").hidden = true;
    if (latestUniverse?.principal?.role === "ADMIN") {
      showAuthBanner(
        "HOST ADMIN SESSION (FOG-OF-WAR ACTIVE)",
        "Admin accounts control shared clock speed and outage recovery, while Fog-of-War hides crew ships. Load ceres_tokens.json and click CAPTAIN or CREW to fly hesper_01.",
        { isError: false, visible: true }
      );
      $("puAbsenceHeadline").textContent = "Signed in as HOST ADMIN · Shared clock & outage recovery controls are live below.";
      $("puAbsenceStats").textContent = `UNIVERSE ${latestUniverse.universe_id}`;
    } else {
      showAuthBanner(
        "NO VISIBLE SHIPS ON THIS ACCOUNT",
        "Your account authenticated cleanly, but has no granted ships in this universe yet.",
        { isError: false, visible: true }
      );
    }
    if (uni.status === 200 && (adminToken || latestUniverse?.principal?.role === "ADMIN")) {
      const mRes = await api("/api/v2/admin/metrics", { useAdmin: true, signal });
      if (!mRes.aborted && seq === sessionSeq && mRes.status === 200) renderAdminMetrics(mRes.data);
    }
    drawCeresMap();
    return;
  }

  // 3. Apply live ship state immediately (prefetched in Wave 1 whenever activeShipId was known!)
  let st = prefetchedState || { status: latestState ? 200 : 0, data: latestState };
  if (!prefetchedState && (forceState || !wsLive || !latestState || (pollTickCount % 4) === 0)) {
    st = await api(`/api/v2/ships/${activeShipId}/state`, { signal });
    if (st.aborted || seq !== sessionSeq) return;
  }
  if (st.status === 200 && st.data) {
    if (ready.data.ready || lc === "PAUSED") {
      const staleMsg = outdatedServerWarning(latestUniverse);
      if (staleMsg) {
        showAuthBanner("OLDER PU SERVER DETECTED — RESTART RECOMMENDED", staleMsg, { isError: false, visible: true });
      } else {
        showAuthBanner("", "", { visible: false });
      }
    }
    const stRev = Number(st.data.entity_revision ?? st.data.universe_revision ?? st.data.revision ?? -1);
    if (forceState || stRev < 0 || stRev >= latestRev) {
      if (stRev >= 0) latestRev = stRev;
      latestState = st.data;
    }
    renderState();
    connectWs(activeShipId);

    // Wave 2 (Active/Unloaded Drawers FIRST — <= 3 concurrent sockets, sub-40ms drawer updates!)
    const wantBatchA =
      !latestSquadron
      || !latestMining
      || includeSecondary
      || (pollTickCount % 4) === 0
      || (forceState && Boolean($("puLobbyDetails")?.open || $("puMiningDetails")?.open));
    if (wantBatchA) {
      const [gr, sqr, minr] = await Promise.all([
        api(`/api/v2/ships/${activeShipId}/grants`, { signal }),
        api("/api/v2/squadron", { signal }),
        api(`/api/v2/ships/${activeShipId}/mining`, { signal }),
      ]);
      if (gr.aborted || sqr.aborted || minr.aborted || seq !== sessionSeq || !latestState) return;
      if (gr.status === 200) renderGrants(gr.data);
      else if ($("puGrantsBox")) $("puGrantsBox").hidden = true;
      if (sqr.status === 200 && sqr.data?.ok) {
        latestSquadron = sqr.data;
        renderSquadronLobby();
      }
      if (minr.status === 200 && minr.data?.ok) {
        latestMining = minr.data;
        renderBeltMining();
      }
    }

    const wantBatchB =
      !latestHangar
      || !latestCareer
      || !latestCharter
      || includeSecondary
      || (pollTickCount % 4) === 0
      || (forceState && Boolean($("puHangarDetails")?.open || $("puCareerDetails")?.open || $("puCompanyDetails")?.open));
    if (wantBatchB) {
      const [hgr, carr, chr, compRes] = await Promise.all([
        api(`/api/v2/ships/${activeShipId}/hangar`, { signal }),
        api("/api/v2/career", { signal }),
        api(`/api/v2/ships/${activeShipId}/charter`, { signal }),
        api("/api/v2/companies", { signal }),
      ]);
      if (hgr.aborted || carr.aborted || chr.aborted || compRes.aborted || seq !== sessionSeq || !latestState) return;
      if (hgr.status === 200 && hgr.data?.ok) {
        latestHangar = hgr.data;
        renderHangarRefinery();
      }
      if (carr.status === 200 && carr.data?.ok) {
        latestCareer = carr.data;
      }
      if (chr.status === 200 && chr.data?.ok) {
        latestCharter = chr.data;
      }
      if (compRes.status === 200 && compRes.data?.ok && Array.isArray(compRes.data.companies)) {
        latestCompanies = compRes.data.companies;
      }
      renderCareerAndCharter();
      renderCompanies();
    }

    // Wave 3 (Station markets, cargo, drydock, contracts, comms, admin metrics — <= 3 concurrent sockets)
    const dockSt = latestState?.orbital_state?.docked_station_id;
    const selDest = $("puDestSelect")?.value || "";
    const stTasks = [];
    if (dockSt) {
      stTasks.push(() => fetchServicesForStation(dockSt, signal));
      stTasks.push(() => fetchMarketForStation(dockSt, signal));
    }
    if (selDest && selDest !== dockSt) {
      stTasks.push(() => fetchServicesForStation(selDest, signal));
      stTasks.push(() => fetchMarketForStation(selDest, signal));
    }
    for (let i = 0; i < stTasks.length; i += 2) {
      await Promise.all(stTasks.slice(i, i + 2).map((fn) => fn()));
      if (signal.aborted || seq !== sessionSeq || !latestState) return;
    }
    renderStationServicesSummary();
    if (!latestCargo || !latestDrydock || !latestContracts.length || !latestStandingSeries.length || !latestLogistics || (pollTickCount % 2) === 0 || forceState) {
      const [crgRes, ddRes, ctrRes, crewRes] = await Promise.all([
        api(`/api/v2/ships/${activeShipId}/cargo`, { signal }),
        api(`/api/v2/ships/${activeShipId}/drydock`, { signal }),
        api(`/api/v2/contracts?ship_id=${encodeURIComponent(activeShipId)}`, { signal }),
        api(`/api/v2/ships/${activeShipId}/crew-ops`, { signal }),
      ]);
      if (signal.aborted || seq !== sessionSeq || !latestState) return;
      const [stdRes, logRes, btyRes, poolRes, paxRes, fltOpsRes] = await Promise.all([
        api(`/api/v2/standing-contracts?ship_id=${encodeURIComponent(activeShipId)}`, { signal }),
        api("/api/v2/logistics/summary", { signal }),
        api(`/api/v2/bounties?ship_id=${encodeURIComponent(activeShipId)}`, { signal }),
        dockSt ? api(`/api/v2/stations/${encodeURIComponent(dockSt)}/crew-pool`, { signal }) : Promise.resolve({ status: 0, data: null }),
        api(`/api/v2/ships/${activeShipId}/passengers`, { signal }),
        api(`/api/v2/ships/${activeShipId}/fleet-ops`, { signal }),
      ]);
      if (signal.aborted || seq !== sessionSeq || !latestState) return;
      if (crgRes.status === 200 && crgRes.data?.ok) latestCargo = crgRes.data;
      if (ctrRes.status === 200 && Array.isArray(ctrRes.data?.contracts)) latestContracts = ctrRes.data.contracts;
      if (stdRes.status === 200 && Array.isArray(stdRes.data?.standing_contracts)) latestStandingSeries = stdRes.data.standing_contracts;
      if (logRes.status === 200 && logRes.data?.ok) latestLogistics = logRes.data;
      if (btyRes.status === 200 && Array.isArray(btyRes.data?.bounties)) latestBounties = btyRes.data.bounties;
      if (ddRes.status === 200 && ddRes.data?.ok) latestDrydock = ddRes.data;
      if (crewRes.status === 200 && crewRes.data?.ok) latestCrewOps = crewRes.data;
      latestCrewPool = (poolRes.status === 200 && poolRes.data?.ok) ? poolRes.data : null;
      if (paxRes.status === 200 && paxRes.data?.ok) latestPassengers = paxRes.data;
      if (fltOpsRes.status === 200 && fltOpsRes.data?.ok) latestFleetOps = fltOpsRes.data;
      renderDrydock();
      renderCrewMaint();
      renderPassengers();
      renderFleetOps();
      renderBridgeControls();
    }
    renderTradeSummary();

    const apId = latestState?.active_plan?.plan_id;
    if (apId) await ensureActiveTrajectory(apId);
    if (signal.aborted || seq !== sessionSeq || !latestState) return;
    const tailTasks = [];
    if (!latestStandingOrders || (pollTickCount % 4) === 0 || forceState) {
      tailTasks.push(syncStandingOrders());
    }
    if (!latestComms || (pollTickCount % 3) === 0 || forceState) {
      const qTgt = selDest ? `?target_id=${encodeURIComponent(selDest)}` : "";
      tailTasks.push(
        api(`/api/v2/ships/${activeShipId}/comms${qTgt}`, { signal }).then((cm) => {
          if (!cm.aborted && seq === sessionSeq && latestState && cm.status === 200 && cm.data?.ok) {
            latestComms = cm.data;
            renderState();
          }
        })
      );
    }
    if (uni.status === 200 && (forceState || (pollTickCount % 3) === 0)) {
      if (adminToken || latestUniverse?.principal?.role === "ADMIN") {
        tailTasks.push(
          api("/api/v2/admin/metrics", { useAdmin: true, signal }).then((mRes) => {
            if (!mRes.aborted && seq === sessionSeq && mRes.status === 200) renderAdminMetrics(mRes.data);
          })
        );
      } else {
        renderAdminMetrics(null);
      }
    }
    if (tailTasks.length) {
      await Promise.all(tailTasks);
      if (signal.aborted || seq !== sessionSeq || !latestState) return;
    }
    const wantEvents =
      !latestAmbientEvents
      || includeSecondary
      || (pollTickCount % 6) === 0
      || (forceState && Boolean($("puEventsDetails")?.open));
    const wantCrises =
      !latestCrises
      || includeSecondary
      || (pollTickCount % 6) === 0
      || (forceState && Boolean($("puCrisesDetails")?.open));
    const wantStoryArcs =
      !latestStoryArcs
      || includeSecondary
      || (pollTickCount % 4) === 0
      || (forceState && Boolean($("puStoryArcsDetails")?.open));
    const wantSolMarkets =
      !latestSolMarkets
      || includeSecondary
      || (pollTickCount % 8) === 0
      || (forceState && Boolean($("puArbitrageDetails")?.open));
    const wantCareerOpener =
      !latestCareerOpener
      || includeSecondary
      || (pollTickCount % 4) === 0;
    const worldTail = [];
    if (wantCareerOpener && activeShipId) {
      worldTail.push(
        api(`/api/v2/career-opener?ship_id=${encodeURIComponent(activeShipId)}`, { signal }).then((cor) => {
          if (!cor.aborted && seq === sessionSeq && latestState && cor.status === 200 && cor.data?.ok) {
            latestCareerOpener = cor.data;
            renderCareerOpener();
          }
        })
      );
    }
    if (activeShipId && (!latestAtmosphere || includeSecondary || (pollTickCount % 4) === 0)) {
      worldTail.push(
        api(`/api/v2/ships/${encodeURIComponent(activeShipId)}/atmosphere`, { signal }).then((atr) => {
          if (!atr.aborted && seq === sessionSeq && latestState && atr.status === 200 && atr.data?.ok) {
            latestAtmosphere = atr.data;
            renderAtmosphere();
          }
        })
      );
    }
    if (activeShipId && (!latestStealth || includeSecondary || (pollTickCount % 4) === 0)) {
      worldTail.push(
        api(`/api/v2/ships/${encodeURIComponent(activeShipId)}/stealth`, { signal }).then((str) => {
          if (!str.aborted && seq === sessionSeq && latestState && str.status === 200 && str.data?.ok) {
            latestStealth = str.data;
            renderStealthAndPort();
          }
        })
      );
    }
    if (wantStoryArcs && activeShipId) {
      worldTail.push(
        api(`/api/v2/story-arcs?ship_id=${encodeURIComponent(activeShipId)}`, { signal }).then((sar) => {
          if (!sar.aborted && seq === sessionSeq && latestState && sar.status === 200 && sar.data?.ok) {
            latestStoryArcs = sar.data;
            renderStoryArcs();
            renderActiveMissionCard();
          }
        })
      );
    }
    if (wantEvents) {
      worldTail.push(
        api("/api/v2/events", { signal }).then((evr) => {
          if (!evr.aborted && seq === sessionSeq && latestState && evr.status === 200 && evr.data?.ok) {
            latestAmbientEvents = evr.data;
            renderAmbientEvents();
          }
        })
      );
    }
    if (wantCrises) {
      worldTail.push(
        api("/api/v2/crises", { signal }).then((crr) => {
          if (!crr.aborted && seq === sessionSeq && latestState && crr.status === 200 && crr.data?.ok) {
            latestCrises = crr.data;
            renderSectorCrises();
          }
        })
      );
    }
    if (wantSolMarkets) {
      const commQ = ($("puArbCommoditySelect")?.value || "").trim();
      const qStr = commQ ? `?commodity_id=${encodeURIComponent(commQ)}` : "";
      worldTail.push(
        api(`/api/v2/markets/sol${qStr}`, { signal }).then((smr) => {
          if (!smr.aborted && seq === sessionSeq && latestState && smr.status === 200 && smr.data?.ok) {
            latestSolMarkets = smr.data;
            renderSolArbitrage();
          }
        })
      );
    }
    if (worldTail.length) {
      await Promise.all(worldTail);
      if (signal.aborted || seq !== sessionSeq || !latestState) return;
    }
  } else if (st.status === 404) {
    if ($("puGrantsBox")) $("puGrantsBox").hidden = true;
    if (latestUniverse?.principal?.role === "ADMIN") {
      showAuthBanner(
        "HOST ADMIN SESSION (FOG-OF-WAR ACTIVE)",
        `Ship '${activeShipId}' is hidden from Admin accounts by Fog-of-War. Clock & outage recovery work below; switch to CAPTAIN or CREW to fly.`,
        { isError: false, visible: true }
      );
    } else {
      showAuthBanner(
        `SHIP '${activeShipId}' NOT VISIBLE (404)`,
        "This account does not have a crew grant for that ship ID. Trying auto-discovery…",
        { isError: true, visible: true }
      );
      activeShipId = "";
      saveStorage(STORAGE_SHIP_KEY, "");
    }
  }
}

async function startSession() {
  sessionSeq += 1;
  if (refreshController) {
    refreshController.abort();
    refreshController = null;
  }
  closeWs();
  authRejected = false;
  latestUniverse = null;
  latestState = null;
  latestStoryArcs = null;
  latestCareerOpener = null;
  lastCareerOpenerSig = "";
  latestAtmosphere = null;
  latestStealth = null;
  lastSeenChatterId = "";
  lastSeenPayoffId = "";
  try { PuWebAlerts.reset(); } catch (_e) {}
  if (typeof stopTrimHold === "function") stopTrimHold(false);
  if ($("puPayAmnestyBtn")) $("puPayAmnestyBtn").hidden = true;
  if ($("puStealthPortBadge")) $("puStealthPortBadge").textContent = "SIGNATURE: — · PORT ACCESS: CLEAR";
  if ($("puPayoffCard")) $("puPayoffCard").hidden = true;
  if ($("puRadioTicker")) $("puRadioTicker").textContent = "BRIDGE RADIO: Standing by on local traffic band.";
  latestStandingOrders = null;
  latestStandingSeries = [];
  lastStandingSig = "";
  latestComms = null;
  latestSquadron = null;
  latestMining = null;
  latestHangar = null;
  latestCareer = null;
  latestCharter = null;
  lastCommsDeckSig = "";
  lastAutoOpenedHailId = "";
  lastLobbySig = "";
  lastMiningSig = "";
  lastHangarSig = "";
  lastCareerSig = "";
  latestLogistics = null;
  latestRev = -1;
  lastEventSig = "";
  lastCandSig = "";
  catalogueHash = "";
  catalogueVersion = "";
  catalogueLoaded = false;
  catalogueBodies = {};
  catalogueStations = {};
  stationServicesById = {};
  lastAutoDockId = null;
  lastDestListSig = "";
  candidates = [];
  selectedCandidate = null;
  activeTrajPlanId = "";
  activeTrajSamples = [];
  if ($("puGrantsBox")) $("puGrantsBox").hidden = true;
  renderCandidates();
  await refreshAll({ forceState: true });
  if (!pollTimer && token && !authRejected) {
    pollTimer = setInterval(() => refreshAll({ forceState: false }), 1000);
  }
}

// Accessible form submit (Enter key or CONNECT click)
$("puAuthForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  token = $("puTokenInput").value.trim();
  if (!token) {
    showAuthBanner("TOKEN REQUIRED", "Paste an Account Bearer Token or click LOAD TOKENS to select ceres_tokens.json.", { isError: true, visible: true });
    $("puTokenInput").focus();
    return;
  }
  activeShipId = "";
  saveStorage(STORAGE_TOKEN_KEY, token);
  $("puSignOutBtn").hidden = false;
  renderRoleButtons();
  await startSession();
});

// Accessible Show / Hide bearer token toggle
$("puToggleTokBtn").addEventListener("click", () => {
  const inp = $("puTokenInput");
  const showing = inp.type === "text";
  inp.type = showing ? "password" : "text";
  $("puToggleTokBtn").setAttribute("aria-pressed", String(!showing));
  $("puToggleTokBtn").textContent = showing ? "SHOW" : "HIDE";
});

// Client-side ceres_tokens.json file loader (zero server bypass, loads Captain/Crew/Admin cleanly!)
function triggerTokenFilePicker() {
  $("puTokenFile").value = "";
  $("puTokenFile").click();
}
$("puLoadFileBtn").addEventListener("click", triggerTokenFilePicker);
$("puBannerLoadFileBtn").addEventListener("click", triggerTokenFilePicker);

$("puTokenFile").addEventListener("change", async (e) => {
  const file = e.target.files?.[0];
  if (!file) return;
  try {
    const raw = await file.text();
    const doc = JSON.parse(raw);
    const accs = doc?.accounts;
    if (!accs || typeof accs !== "object") {
      showAuthBanner("INVALID TOKENS FILE", "Expected a ceres_tokens.json file with an 'accounts' object.", { isError: true, visible: true });
      return;
    }
    savedRoles = accs;
    saveStorage(STORAGE_ROLES_KEY, JSON.stringify(savedRoles));
    const capTok = accs.captain?.token || accs.crew?.token || accs.admin?.token || "";
    const admTok = accs.admin?.token || "";
    if (!capTok) {
      showAuthBanner("NO ACCOUNT TOKENS FOUND", "Selected JSON had no usable account tokens.", { isError: true, visible: true });
      return;
    }
    token = capTok;
    adminToken = admTok;
    activeShipId = doc.ship_id || "";
    saveStorage(STORAGE_TOKEN_KEY, token);
    saveStorage(STORAGE_ADMIN_KEY, adminToken);
    saveStorage(STORAGE_SHIP_KEY, activeShipId);
    $("puTokenInput").value = token;
    $("puSignOutBtn").hidden = false;
    renderRoleButtons();
    refreshAdminCapPill();
    setStatusMsg(`Loaded ${Object.keys(accs).length} role tokens from ${file.name}`);
    await startSession();
  } catch (err) {
    showAuthBanner("COULD NOT READ TOKENS FILE", String(err?.message || err), { isError: true, visible: true });
  }
});

function scrubAuthTokensFromUrl() {
  try {
    const u = new URL(window.location.href);
    let changed = false;
    for (const k of ["token", "admin_token"]) {
      if (u.searchParams.has(k)) {
        u.searchParams.delete(k);
        changed = true;
      }
    }
    if (u.hash && u.hash.length > 1) {
      const hp = new URLSearchParams(u.hash.slice(1));
      let hashChanged = false;
      for (const k of ["token", "admin_token"]) {
        if (hp.has(k)) {
          hp.delete(k);
          hashChanged = true;
        }
      }
      if (hashChanged) {
        const nextHash = hp.toString();
        u.hash = nextHash ? `#${nextHash}` : "";
        changed = true;
      }
    }
    if (changed) {
      window.history.replaceState(null, "", `${u.pathname}${u.search}${u.hash}`);
    }
  } catch (_e) {}
}

function syncAuthModalStatus() {
  const stEl = $("puModalSessionStatus");
  if (!stEl) return;
  const p = latestUniverse?.principal;
  const streamTxt = $("puStreamPill")?.textContent || (wsLive ? "WS v4 LIVE" : "REST");
  if (token && !authRejected && p) {
    stEl.textContent = `Signed in as ${String(p.display_name || p.account_id || "USER").toUpperCase()} (${p.role || "MEMBER"}) · Ship: ${activeShipId || "none"} · Stream: ${streamTxt}`;
    stEl.style.color = wsLive ? "#62f5a8" : "#ffb84d";
  } else if (authRejected) {
    stEl.textContent = "Authentication rejected (401) — sign in with a valid token, load ceres_tokens.json, or redeem an invite code.";
    stEl.style.color = "#ff8066";
  } else if (token) {
    stEl.textContent = `Token loaded · Connecting… · Stream: ${streamTxt}`;
    stEl.style.color = "#8de4dd";
  } else {
    stEl.textContent = "Signed out — paste a bearer token, load ceres_tokens.json, or redeem a single-use invite code.";
    stEl.style.color = "#9fb6d0";
  }
  const mBar = $("puModalRoleBar");
  if (mBar) {
    const keys = Object.keys(savedRoles || {});
    if (!keys.length) {
      mBar.hidden = true;
      mBar.replaceChildren();
    } else {
      mBar.hidden = false;
      mBar.replaceChildren(...keys.map((roleKey) => {
        const acc = savedRoles[roleKey];
        const isActive = token && acc.token === token;
        return mkEl("button", {
          type: "button",
          className: `btn ${isActive ? "active-rate" : ""}`,
          textContent: roleKey.toUpperCase(),
          onClick: async () => {
            token = acc.token;
            adminToken = roleKey === "admin" ? acc.token : "";
            activeShipId = "";
            authRejected = false;
            saveStorage(STORAGE_TOKEN_KEY, token);
            saveStorage(STORAGE_ADMIN_KEY, adminToken);
            $("puTokenInput").value = token;
            $("puModalTokenInput").value = token;
            $("puSignOutBtn").hidden = false;
            renderRoleButtons();
            refreshAdminCapPill();
            syncAuthModalStatus();
            await startSession();
          },
        });
      }));
    }
  }
}

function openAuthModal() {
  const dlg = $("puAuthModal");
  if (!dlg) return;
  const pop = $("puSettingsPopover");
  if (pop && typeof pop.hidePopover === "function") {
    try { pop.hidePopover(); } catch (_e) {}
  }
  if ($("puModalTokenInput")) $("puModalTokenInput").value = token || "";
  if ($("puInviteStatusMsg")) $("puInviteStatusMsg").textContent = "";
  syncAuthModalStatus();
  if (!dlg.open && typeof dlg.showModal === "function") {
    dlg.showModal();
  }
}

function performSignOut() {
  closeWs({ resetRetry: true });
  if (pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
  token = "";
  adminToken = "";
  activeShipId = "";
  latestState = null;
  latestUniverse = null;
  latestStoryArcs = null;
  latestCareerOpener = null;
  lastCareerOpenerSig = "";
  latestAtmosphere = null;
  latestStealth = null;
  lastSeenChatterId = "";
  lastSeenPayoffId = "";
  try { PuWebAlerts.reset(); } catch (_e) {}
  if (typeof stopTrimHold === "function") stopTrimHold(false);
  if ($("puPayAmnestyBtn")) $("puPayAmnestyBtn").hidden = true;
  if ($("puStealthPortBadge")) $("puStealthPortBadge").textContent = "SIGNATURE: — · PORT ACCESS: CLEAR";
  if ($("puPayoffCard")) $("puPayoffCard").hidden = true;
  if ($("puRadioTicker")) $("puRadioTicker").textContent = "BRIDGE RADIO: Standing by on local traffic band.";
  latestStandingOrders = null;
  candidates = [];
  selectedCandidate = null;
  activeTrajPlanId = "";
  activeTrajSamples = [];
  savedRoles = {};
  authRejected = false;
  saveStorage(STORAGE_TOKEN_KEY, "");
  saveStorage(STORAGE_ADMIN_KEY, "");
  saveStorage(STORAGE_SHIP_KEY, "");
  saveStorage(STORAGE_ROLES_KEY, "");
  scrubAuthTokensFromUrl();
  $("puTokenInput").value = "";
  if ($("puModalTokenInput")) $("puModalTokenInput").value = "";
  if ($("puInviteCodeInput")) $("puInviteCodeInput").value = "";
  if ($("puInviteNameInput")) $("puInviteNameInput").value = "";
  if ($("puInviteStatusMsg")) $("puInviteStatusMsg").textContent = "";
  $("puSignOutBtn").hidden = true;
  $("puPrincipalPill").hidden = true;
  renderRoleButtons();
  refreshAdminCapPill();
  renderAdminMetrics(null);
  syncAuthModalStatus();
  showAuthBanner(
    "SIGNED OUT",
    "Credentials cleared from browser storage and URL. Sign in with a token, invite code, or ceres_tokens.json.",
    { isError: false, visible: true }
  );
  $("puAbsenceHeadline").textContent = "Signed out. Connect above to resume viewing your persistent ship.";
  $("puAbsenceStats").textContent = "";
  renderCandidates();
  renderTradeSummary();
  drawCeresMap();
}

$("puSignOutBtn").addEventListener("click", performSignOut);
$("puModalSignOutBtn")?.addEventListener("click", () => {
  performSignOut();
  $("puAuthModal")?.close();
});
$("puOpenAuthModalBtn")?.addEventListener("click", openAuthModal);
$("puBannerSignInBtn")?.addEventListener("click", openAuthModal);
$("puAuthModalCloseBtn")?.addEventListener("click", () => $("puAuthModal")?.close());
$("puPrincipalPill")?.addEventListener("click", openAuthModal);
$("puPrincipalPill")?.addEventListener("keydown", (ev) => {
  if (ev.key === "Enter" || ev.key === " ") {
    ev.preventDefault();
    openAuthModal();
  }
});
$("puModalLoadFileBtn")?.addEventListener("click", triggerTokenFilePicker);
$("puModalToggleTokBtn")?.addEventListener("click", () => {
  const inp = $("puModalTokenInput");
  const btn = $("puModalToggleTokBtn");
  if (!inp || !btn) return;
  const showing = inp.type === "text";
  inp.type = showing ? "password" : "text";
  btn.setAttribute("aria-pressed", String(!showing));
  btn.textContent = showing ? "SHOW" : "HIDE";
});
$("puModalConnectBtn")?.addEventListener("click", () => runGuardedBtn($("puModalConnectBtn"), async () => {
  const v = String($("puModalTokenInput")?.value || "").trim();
  if (!v) {
    $("puModalSessionStatus").textContent = "Paste a bearer token first, or click LOAD TOKENS.";
    $("puModalSessionStatus").style.color = "#ff8066";
    return;
  }
  token = v;
  adminToken = "";
  activeShipId = "";
  authRejected = false;
  saveStorage(STORAGE_TOKEN_KEY, token);
  saveStorage(STORAGE_ADMIN_KEY, "");
  $("puTokenInput").value = token;
  $("puSignOutBtn").hidden = false;
  refreshAdminCapPill();
  renderRoleButtons();
  await startSession();
  syncAuthModalStatus();
  if (!authRejected) $("puAuthModal")?.close();
}));
$("puModalReconnectBtn")?.addEventListener("click", () => runGuardedBtn($("puModalReconnectBtn"), async () => {
  closeWs({ resetRetry: true });
  await refreshAll({ forceState: true });
  if (token && activeShipId && !authRejected) {
    connectWs(activeShipId);
  }
  syncAuthModalStatus();
}));
$("puRedeemInviteBtn")?.addEventListener("click", () => runGuardedBtn($("puRedeemInviteBtn"), async () => {
  const code = String($("puInviteCodeInput")?.value || "").trim();
  const displayName = String($("puInviteNameInput")?.value || "").trim() || "Visiting Pilot";
  const msgEl = $("puInviteStatusMsg");
  if (!code) {
    if (msgEl) {
      msgEl.textContent = "Enter an invite code (INV-...).";
      msgEl.style.color = "#ff8066";
    }
    return;
  }
  if (msgEl) {
    msgEl.textContent = "Redeeming invite code…";
    msgEl.style.color = "#8de4dd";
  }
  const res = await api("/api/v2/auth/redeem-invite", {
    method: "POST",
    body: { invite_code: code, display_name: displayName },
  });
  if (res.status === 200 && res.data?.token) {
    token = String(res.data.token);
    adminToken = "";
    savedRoles = {};
    activeShipId = String(res.data.ship_id || "");
    authRejected = false;
    saveStorage(STORAGE_TOKEN_KEY, token);
    saveStorage(STORAGE_ADMIN_KEY, "");
    saveStorage(STORAGE_ROLES_KEY, "");
    if (activeShipId) saveStorage(STORAGE_SHIP_KEY, activeShipId);
    $("puTokenInput").value = token;
    if ($("puModalTokenInput")) $("puModalTokenInput").value = token;
    $("puSignOutBtn").hidden = false;
    if ($("puInviteCodeInput")) $("puInviteCodeInput").value = "";
    refreshAdminCapPill();
    if (msgEl) {
      msgEl.textContent = `Invite accepted — signed in as ${res.data.display_name || displayName}.`;
      msgEl.style.color = "#62f5a8";
    }
    await startSession();
    syncAuthModalStatus();
    if (!authRejected) $("puAuthModal")?.close();
  } else if (msgEl) {
    const errTxt = res.data?.message || res.data?.reason || res.data?.error || `HTTP ${res.status}`;
    msgEl.textContent = `Invite rejected: ${errTxt}`;
    msgEl.style.color = "#ff8066";
  }
}));

// Interactive pure-2D orbital map: click select, pointer drag pan, wheel zoom & double-click recenter
(() => {
  const canvas = $("ceresCanvas");
  if (!canvas) return;
  let dragging = false;
  let dragMoved = false;
  let dragPtrId = null;
  let startX = 0;
  let startY = 0;
  let lastX = 0;
  let lastY = 0;

  canvas.addEventListener("pointerdown", (ev) => {
    if (ev.button !== 0 && ev.button !== 1 && ev.button !== 2) return;
    dragging = true;
    dragMoved = false;
    dragPtrId = ev.pointerId;
    startX = ev.clientX;
    startY = ev.clientY;
    lastX = ev.clientX;
    lastY = ev.clientY;
    try { canvas.setPointerCapture(ev.pointerId); } catch (_e) {}
    canvas.classList.add("is-panning");
  });

  canvas.addEventListener("pointermove", (ev) => {
    const rect = canvas.getBoundingClientRect();
    const mx = ev.clientX - rect.left;
    const my = ev.clientY - rect.top;
    if (dragging && ev.pointerId === dragPtrId) {
      const dx = ev.clientX - lastX;
      const dy = ev.clientY - lastY;
      lastX = ev.clientX;
      lastY = ev.clientY;
      if (!dragMoved && Math.hypot(ev.clientX - startX, ev.clientY - startY) > 5) {
        dragMoved = true;
      }
      if (dragMoved) {
        mapPanX += dx;
        mapPanY += dy;
        drawCeresMap();
        return;
      }
    }
    const hit = hitTestMap2d(mx, my);
    const nid = hit ? hit.id : "";
    const nlbl = hit ? hit.label : "";
    if (nid !== mapHoverId || nlbl !== mapHoverLabel) {
      mapHoverId = nid;
      mapHoverLabel = nlbl;
      drawCeresMap();
    }
    if (hit) {
      $("puHoverReadout").textContent = `Click to select: ${hit.label} (${mapZoom.toFixed(1)}x)`;
      return;
    }
    const { bodyRadiusM, bodyGm, bodyName, scale, cx, cy, drawSol, drawSystem } = currentMapGeometry;
    if (drawSol) {
      $("puHoverReadout").textContent = `2D Sol Map (${mapZoom.toFixed(1)}x) · Click planet to select destination · Drag pan · Wheel zoom`;
      return;
    }
    if (drawSystem) {
      $("puHoverReadout").textContent = `2D ${bodyName} (${mapZoom.toFixed(1)}x) · Click any moon to inspect provenance & orbit · Drag pan · Wheel zoom`;
      return;
    }
    if (!scale || !bodyGm || !bodyRadiusM) {
      $("puHoverReadout").textContent = "Waiting for body catalogue parameters…";
      return;
    }
    const rM = Math.hypot(mx - cx, my - cy) / scale;
    if (rM < bodyRadiusM) {
      $("puHoverReadout").textContent = `${bodyName} interior (R = ${(rM / 1000).toFixed(1)} km < ${(bodyRadiusM / 1000).toFixed(1)} km)`;
    } else {
      const altKm = (rM - bodyRadiusM) / 1000;
      const vCirc = Math.sqrt(bodyGm / rM);
      const tMin = (2 * Math.PI * Math.sqrt((rM ** 3) / bodyGm)) / 60;
      $("puHoverReadout").textContent = `Cursor: R ${(rM / 1000).toFixed(1)} km · ALT ${altKm.toFixed(1)} km · V_circ ${vCirc.toFixed(1)} m/s · T ${tMin.toFixed(0)}m`;
    }
  });

  const finishDrag = async (ev, allowClick) => {
    if (!dragging || ev.pointerId !== dragPtrId) return;
    const wasClick = allowClick && !dragMoved && ev.button === 0;
    dragging = false;
    dragMoved = false;
    dragPtrId = null;
    canvas.classList.remove("is-panning");
    try { canvas.releasePointerCapture(ev.pointerId); } catch (_e) {}
    if (wasClick) {
      const rect = canvas.getBoundingClientRect();
      const hit = hitTestMap2d(ev.clientX - rect.left, ev.clientY - rect.top);
      if (hit) await selectMapTarget2d(hit);
    }
  };
  canvas.addEventListener("pointerup", (ev) => { finishDrag(ev, true); });
  canvas.addEventListener("pointercancel", (ev) => { finishDrag(ev, false); });

  canvas.addEventListener("wheel", (ev) => {
    ev.preventDefault();
    const rect = canvas.getBoundingClientRect();
    const factor = ev.deltaY < 0 ? 1.22 : (1.0 / 1.22);
    zoomMap2d(factor, ev.clientX - rect.left, ev.clientY - rect.top);
  }, { passive: false });

  canvas.addEventListener("dblclick", (ev) => {
    const rect = canvas.getBoundingClientRect();
    const hit = hitTestMap2d(ev.clientX - rect.left, ev.clientY - rect.top);
    if (!hit) {
      recenterMap2d();
      setStatusMsg("2D orbital map recentered (1.0x).");
    }
  });
})();

if ($("puMapZoomOutBtn")) {
  $("puMapZoomOutBtn").addEventListener("click", () => zoomMap2d(1.0 / 1.35));
}
if ($("puMapZoomInBtn")) {
  $("puMapZoomInBtn").addEventListener("click", () => zoomMap2d(1.35));
}
if ($("puMapRecenterBtn")) {
  $("puMapRecenterBtn").addEventListener("click", () => {
    recenterMap2d();
    setStatusMsg("2D orbital map recentered (1.0x).");
  });
}

if ($("puDestSelect")) {
  $("puDestSelect").addEventListener("change", async () => {
    syncBerthOptions("");
    updateCrossBodyNoticeAndReadout();
    drawCeresMap();
    const sid = $("puDestSelect").value;
    if (sid) {
      await fetchServicesForStation(sid);
      await fetchMarketForStation(sid);
    }
  });
}

if ($("puBerthSelect")) {
  $("puBerthSelect").addEventListener("change", () => {
    updateCrossBodyNoticeAndReadout();
    drawCeresMap();
  });
}

// Navigation & Map View Controls
if ($("puMapScaleSelect")) {
  $("puMapScaleSelect").addEventListener("change", () => {
    currentMapView = $("puMapScaleSelect").value;
    recenterMap2d();
  });
}
if ($("puMoonFilterSelect")) {
  $("puMoonFilterSelect").addEventListener("change", () => {
    currentMoonFilter = $("puMoonFilterSelect").value || "MAJOR";
    drawCeresMap();
  });
}
if ($("puArrivalModeSelect")) {
  $("puArrivalModeSelect").addEventListener("change", () => {
    updateCrossBodyNoticeAndReadout();
  });
}
if ($("puCommsBtn")) {
  $("puCommsBtn").addEventListener("click", async () => {
    if (!activeShipId) {
      setStatusMsg("Sign in first to transmit comms.", true);
      return;
    }
    const tgt = $("puDestSelect")?.value || "";
    const msg = ($("puCommsInput")?.value || "STATUS HAIL").trim();
    if (!tgt || !msg) {
      setStatusMsg("Select target station and enter a message.", true);
      return;
    }
    const res = await api(`/api/v2/ships/${activeShipId}/comms`, {
      method: "POST",
      body: { target_id: tgt, body: msg, kind: "HAIL" },
    });
    if (res.status === 200 && res.data?.ok) {
      const m = res.data.message || {};
      setStatusMsg(`COMMS QUEUED -> ${tgt} (1-way c delay ${Number(m.one_way_delay_s || 0).toFixed(2)}s)`);
    } else {
      setStatusMsg(`COMMS ERROR: ${res.data?.reason || res.data?.error || res.status}`, true);
    }
    await refreshAll({ forceState: true });
  });
}

if ($("puLobbyReadyBtn")) {
  $("puLobbyReadyBtn").addEventListener("click", async () => {
    if (!activeShipId) {
      setStatusMsg("Sign in first to toggle sortie readiness.", true);
      return;
    }
    const curPressed = $("puLobbyReadyBtn").getAttribute("aria-pressed") === "true";
    const res = await sendShipCommand({ type: "lobby_ready", ready: !curPressed });
    if (res?.ok) {
      setStatusMsg(`SORTIE READINESS: ${!curPressed ? "READY" : "NOT READY"}`);
    } else {
      setStatusMsg(`READY ERROR: ${res?.data?.reason || res?.data?.error || res?.status || "denied"}`, true);
    }
    await refreshAll({ forceState: true });
  });
}

if ($("puHandoffForm")) {
  $("puHandoffForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (!activeShipId) {
      setStatusMsg("Sign in first to offer a seat handoff.", true);
      return;
    }
    const seat = ($("puHandoffSeatSelect")?.value || "helm").toLowerCase();
    const tgt = ($("puHandoffTargetInput")?.value || "").trim();
    const cmd = { type: "handoff_offer", seat };
    if (tgt) cmd.target_account = tgt;
    const res = await sendShipCommand(cmd);
    if (res?.ok) {
      setStatusMsg(`HANDOFF OFFERED: ${seat.toUpperCase()} -> ${tgt || "ANY"}`);
    } else {
      setStatusMsg(`HANDOFF ERROR: ${res?.data?.reason || res?.data?.error || res?.status || "denied"}`, true);
    }
    await refreshAll({ forceState: true });
  });
}

async function runShipRendezvous(targetId, { advance = true } = {}) {
  if (!activeShipId || !targetId) {
    setStatusMsg("Select a valid target to engage orbital rendezvous.", true);
    return;
  }
  setStatusMsg(`Engaging orbital rendezvous to ${targetId}…`);
  const res = await api(`/api/v2/ships/${activeShipId}/rendezvous`, {
    method: "POST",
    body: { target_id: String(targetId), auto_undock: true, advance: Boolean(advance), session: webShipSession() },
  });
  if (res.status === 200 && res.data?.ok) {
    const adv = res.data.advance_result || {};
    const rng = adv.range_m != null ? ` (${Number(adv.range_m).toFixed(0)} m)` : "";
    setStatusMsg(`RENDEZVOUS ${res.data.assist_phase || "ENGAGED"} -> ${res.data.target_id}${rng}`);
  } else {
    setStatusMsg(`RENDEZVOUS DENIED: ${res.data?.reason || res.data?.error || res.status}`, true);
  }
  await refreshAll({ forceState: true, includeSecondary: true });
}

if ($("puMiningRendezvousBtn")) {
  $("puMiningRendezvousBtn").addEventListener("click", async () => {
    const depId = ($("puMiningTargetSelect")?.value || "").trim()
      || String((latestMining?.deposits || [])[0]?.deposit_id || "");
    await runShipRendezvous(depId, { advance: true });
  });
}

if ($("puBountyRendezvousBtn")) {
  $("puBountyRendezvousBtn").addEventListener("click", async () => {
    const tid = String($("puBountyRendezvousBtn").dataset.bountyTarget || "").trim();
    if (!tid) {
      setStatusMsg("Accept a pirate bounty first to intercept its target.", true);
      return;
    }
    await runShipRendezvous(tid, { advance: true });
  });
}

if ($("puSkipRendezvousBtn")) {
  $("puSkipRendezvousBtn").addEventListener("click", async () => {
    if (!activeShipId) return;
    setStatusMsg("Advancing orbital rendezvous to ON_STATION…");
    const res = await api(`/api/v2/ships/${activeShipId}/plans/advance-to-milestone`, {
      method: "POST",
      body: { milestone: "RENDEZVOUS" },
    });
    if (res.status === 200 && res.data?.ok) {
      setStatusMsg(`RENDEZVOUS ${res.data.assist_phase || "ADVANCED"} (${Number(res.data.range_m || 0).toFixed(0)} m)`);
    } else {
      setStatusMsg(`SKIP RENDEZVOUS: ${res.data?.reason || res.data?.error || res.status}`, true);
    }
    await refreshAll({ forceState: true, includeSecondary: true });
  });
}

if ($("puEventsToggleBtn")) {
  $("puEventsToggleBtn").addEventListener("click", async () => {
    const curEn = $("puEventsToggleBtn").getAttribute("aria-pressed") === "true";
    const cad = Number($("puEventsCadenceSelect")?.value || 900);
    const res = await api("/api/v2/events/config", {
      method: "POST",
      body: { enabled: !curEn, cadence_s: cad },
    });
    if (res.status === 200 && res.data?.ok) {
      latestAmbientEvents = res.data;
      renderAmbientEvents();
      setStatusMsg(`WORLD EVENTS ${res.data.enabled ? "ACTIVE" : "PAUSED"} (${Math.round(res.data.cadence_s || cad)}s)`);
    } else {
      setStatusMsg(`EVENTS CONFIG DENIED: ${res.data?.reason || res.data?.error || res.status}`, true);
    }
  });
}

if ($("puEventsCadenceSelect")) {
  $("puEventsCadenceSelect").addEventListener("change", async () => {
    const cad = Number($("puEventsCadenceSelect").value || 900);
    const res = await api("/api/v2/events/config", {
      method: "POST",
      body: { cadence_s: cad },
    });
    if (res.status === 200 && res.data?.ok) {
      latestAmbientEvents = res.data;
      renderAmbientEvents();
      setStatusMsg(`WORLD EVENT CADENCE SET TO ${Math.round(cad)}s`);
    }
  });
}

if ($("puEventsForm")) {
  $("puEventsForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const cad = Number($("puEventsCadenceSelect")?.value || 900);
    const res = await api("/api/v2/events/config", {
      method: "POST",
      body: { cadence_s: cad, trigger_now: true, ship_id: activeShipId || "" },
    });
    if (res.status === 200 && res.data?.ok) {
      latestAmbientEvents = res.data;
      renderAmbientEvents();
      const te = res.data.triggered_event || {};
      setStatusMsg(`WORLD EVENT: ${te.title || te.kind || "TRIGGERED"}`);
    } else {
      setStatusMsg(`EVENT TRIGGER DENIED: ${res.data?.reason || res.data?.error || res.status}`, true);
    }
    await refreshAll({ forceState: true, includeSecondary: true });
  });
}

if ($("puCrisisTriggerForm")) {
  $("puCrisisTriggerForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const kind = ($("puCrisisKindSelect")?.value || "STATION_SHORTAGE_CRISIS").trim();
    const res = await api("/api/v2/crises/trigger", {
      method: "POST",
      body: { kind },
    });
    if (res.status === 200 && res.data?.ok) {
      const cr = res.data.crisis || {};
      setStatusMsg(`CRISIS LAUNCHED: ${cr.title || cr.kind} (${Number(cr.reward_cr || 0).toFixed(0)} Cr Escrow)`);
    } else {
      setStatusMsg(`CRISIS LAUNCH DENIED: ${res.data?.reason || res.data?.error || res.status}`, true);
    }
    await refreshAll({ forceState: true, includeSecondary: true });
  });
}

async function fetchSolArbitrageNow() {
  const commQ = ($("puArbCommoditySelect")?.value || "").trim();
  const qStr = commQ ? `?commodity_id=${encodeURIComponent(commQ)}` : "";
  const smr = await api(`/api/v2/markets/sol${qStr}`);
  if (smr.status === 200 && smr.data?.ok) {
    latestSolMarkets = smr.data;
    lastSolMarketsSig = "";
    renderSolArbitrage();
  }
}

if ($("puArbRefreshBtn")) {
  $("puArbRefreshBtn").addEventListener("click", fetchSolArbitrageNow);
}
if ($("puArbCommoditySelect")) {
  $("puArbCommoditySelect").addEventListener("change", fetchSolArbitrageNow);
}
if ($("puCharterModeSelect")) {
  $("puCharterModeSelect").addEventListener("change", syncCharterDepositVisibility);
}

if ($("puProspectBtn")) {
  $("puProspectBtn").addEventListener("click", async () => {
    if (!activeShipId) {
      setStatusMsg("Sign in first to run a belt prospecting scan.", true);
      return;
    }
    const depId = ($("puMiningTargetSelect")?.value || "").trim();
    const body = { session: "web" };
    if (depId) body.deposit_id = depId;
    const res = await api(`/api/v2/ships/${activeShipId}/mining/prospect`, {
      method: "POST",
      body,
    });
    if (res.status === 200 && res.data?.ok) {
      setStatusMsg(`PROSPECT SCAN: ${res.data.name || res.data.deposit_id} -> ${res.data.commodity_id} (${Number(res.data.remaining_kg || 0).toFixed(0)} kg)`);
    } else {
      setStatusMsg(`PROSPECT DENIED: ${res.data?.reason || res.data?.error || res.status}`, true);
    }
    await refreshAll({ forceState: true });
  });
}

if ($("puMiningForm")) {
  $("puMiningForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (!activeShipId) {
      setStatusMsg("Sign in first to fire the mining laser.", true);
      return;
    }
    const depId = ($("puMiningTargetSelect")?.value || "").trim();
    const amtKg = Number($("puMiningAmountInput")?.value || 60);
    const body = { amount_kg: amtKg, session: "web" };
    if (depId) body.deposit_id = depId;
    const res = await api(`/api/v2/ships/${activeShipId}/mining/extract`, {
      method: "POST",
      body,
    });
    if (res.status === 200 && res.data?.ok) {
      setStatusMsg(`MINED ${Number(res.data.extracted_kg || 0).toFixed(1)} kg ${res.data.commodity_id} · HOLD ${Number(res.data.cargo_mass_kg || 0).toFixed(0)}/${Number(res.data.cargo_cap_kg || 0).toFixed(0)} kg`);
    } else {
      setStatusMsg(`MINING LASER DENIED: ${res.data?.reason || res.data?.error || res.status}`, true);
    }
    await refreshAll({ forceState: true });
  });
}

async function runHangarTransferAction(action) {
  if (!activeShipId) {
    setStatusMsg("Sign in first to transfer station hangar cargo.", true);
    return;
  }
  const cid = ($("puHangarCommoditySelect")?.value || "water_ice_kg").trim();
  const amt = Number($("puHangarAmountInput")?.value || 100);
  const res = await api(`/api/v2/ships/${activeShipId}/hangar/transfer`, {
    method: "POST",
    body: { action, commodity_id: cid, amount_kg: amt, command_id: `web-hg-${action}-${Date.now()}` },
  });
  if (res.status === 200 && res.data?.ok) {
    setStatusMsg(`HANGAR ${action.toUpperCase()}: ${Number(res.data.moved_kg || 0).toFixed(1)} kg ${cid}`);
  } else {
    setStatusMsg(`HANGAR ERROR: ${res.data?.reason || res.data?.error || res.status}`, true);
  }
  await refreshAll({ forceState: true });
}

if ($("puHangarDepositBtn")) {
  $("puHangarDepositBtn").addEventListener("click", () => runHangarTransferAction("deposit"));
}
if ($("puHangarWithdrawBtn")) {
  $("puHangarWithdrawBtn").addEventListener("click", () => runHangarTransferAction("withdraw"));
}
if ($("puHangarPumpBtn")) {
  $("puHangarPumpBtn").addEventListener("click", () => runHangarTransferAction("pump"));
}

if ($("puRefineryForm")) {
  $("puRefineryForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (!activeShipId) {
      setStatusMsg("Sign in first to start a refinery batch.", true);
      return;
    }
    const rid = ($("puRefineryRecipeSelect")?.value || "ice_electrolysis").trim();
    const batches = Math.max(1, Math.min(10, Number($("puRefineryBatchesInput")?.value || 1)));
    const res = await api(`/api/v2/ships/${activeShipId}/refinery/start`, {
      method: "POST",
      body: { recipe_id: rid, batches, command_id: `web-ref-${rid}-${Date.now()}` },
    });
    if (res.status === 200 && res.data?.ok) {
      const job = res.data.job || {};
      setStatusMsg(`REFINERY STARTED: ${job.title || rid} x${batches} (${Number(res.data.fee_cr || 0).toFixed(0)} Cr)`);
    } else {
      setStatusMsg(`REFINERY DENIED: ${res.data?.reason || res.data?.error || res.status}`, true);
    }
    await refreshAll({ forceState: true });
  });
}

if ($("puPayCrewForm")) {
  $("puPayCrewForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const toAcct = ($("puPayTargetInput")?.value || "").trim();
    const amtCr = Number($("puPayAmountInput")?.value || 0);
    const memo = ($("puPayMemoInput")?.value || "").trim();
    if (!toAcct || amtCr < 1) {
      setStatusMsg("Enter a valid recipient account and credit amount (>= 1 Cr).", true);
      return;
    }
    const res = await api("/api/v2/wallet/transfer", {
      method: "POST",
      body: { to_account_id: toAcct, amount_cr: amtCr, memo, command_id: `web-pay-${Date.now()}` },
    });
    if (res.status === 200 && res.data?.ok) {
      setStatusMsg(`CREW PAYMENT SENT: ${Number(res.data.amount_cr || 0).toFixed(0)} Cr -> ${res.data.to_account_id}`);
    } else {
      setStatusMsg(`PAYMENT DENIED: ${res.data?.reason || res.data?.error || res.status}`, true);
    }
    await refreshAll({ forceState: true });
  });
}

if ($("puCharterForm")) {
  $("puCharterForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (!activeShipId) {
      setStatusMsg("Sign in first to start a fleet charter.", true);
      return;
    }
    const mode = ($("puCharterModeSelect")?.value || "HANGAR_SHUTTLE").toUpperCase();
    const dest = ($("puCharterDestSelect")?.value || "").trim();
    const comm = ($("puCharterCommSelect")?.value || "water_ice_kg").trim();
    const depId = ($("puCharterDepositSelect")?.value || "").trim();
    const runs = Math.max(1, Math.min(20, Number($("puCharterRunsInput")?.value || 5)));
    const body = { action: "start", mode, dest_station_id: dest, commodity_id: comm, max_runs: runs };
    const amount = $("puCharterKgInput")?.value;
    if (amount) body.amount_kg = Number(amount);
    if (mode === "BELT_MINING" && depId) body.deposit_id = depId;
    const res = await api(`/api/v2/ships/${activeShipId}/charter`, {
      method: "POST",
      body,
    });
    if (res.status === 200 && res.data?.ok) {
      const ch = res.data.charter || {};
      setStatusMsg(`CHARTER ${ch.status}: ${activeShipId} [${ch.mode}] -> ${ch.dest_station_id}`);
    } else {
      setStatusMsg(`CHARTER DENIED: ${res.data?.reason || res.data?.error || res.status}`, true);
    }
    await refreshAll({ forceState: true });
  });
}

if ($("puCharterStopBtn")) {
  $("puCharterStopBtn").addEventListener("click", async () => {
    if (!activeShipId) return;
    const res = await api(`/api/v2/ships/${activeShipId}/charter`, {
      method: "POST",
      body: { action: "cancel" },
    });
    if (res.status === 200 && res.data?.ok) {
      setStatusMsg(`CHARTER CANCELLED on ${activeShipId}.`);
    } else {
      setStatusMsg(`CHARTER STOP: ${res.data?.reason || res.data?.error || res.status}`, true);
    }
    await refreshAll({ forceState: true });
  });
}

$("puPlanBtn").addEventListener("click", async () => {
  if (!activeShipId) {
    setStatusMsg("Sign in as Captain or Crew first to compute transfer plans.", true);
    return;
  }
  const dest = $("puDestSelect").value;
  const stSpec = catalogueStations[dest];
  const arrMode = ($("puArrivalModeSelect")?.value || "DOCK").toUpperCase();
  const berth = $("puBerthSelect")?.value || stSpec?.ports?.[0]?.berth_id || "";
  if (!dest || (!berth && arrMode === "DOCK")) {
    setStatusMsg("Select a catalogue destination station and docking berth first.", true);
    return;
  }
  setStatusMsg(`Solving ${arrMode} N-body/Lambert routes to ${dest} (${berth || "-"})…`);
  const res = await api(`/api/v2/ships/${activeShipId}/plans`, {
    method: "POST",
    body: { dest_station_id: dest, dest_berth_id: berth, arrival_mode: arrMode },
  });
  if (res.status === 200 && res.data.candidates) {
    candidates = res.data.candidates;
    selectedCandidate = candidates.find((c) => c.profile_name === "BALANCED") || candidates[0];
    if (selectedCandidate) {
      selectedCandidate.trajectory_samples = await fetchAllTrajectoryPages(selectedCandidate.plan_id);
    }
    setStatusMsg(`Calculated ${candidates.length} route options to ${stationLabel(dest)}. Select a route, then select Approve flight plan.`);
    renderCandidates();
    drawCeresMap();
  } else if (res.status === 0) {
    setStatusMsg("Route calculation status unknown. Check connection and try again.", true);
  } else {
    setStatusMsg(`Route calculation unavailable · ${prettyToken(res.data.reason || res.data.error || String(res.status))}`, true);
  }
});

$("puApproveBtn").addEventListener("click", () => runGuardedBtn($("puApproveBtn"), async () => {
  if (!selectedCandidate) return;
  setStatusMsg("Approval pending…");
  const chosenProfile = prettyToken(selectedCandidate.profile_name || "Balanced");
  const res = await api(`/api/v2/plans/${selectedCandidate.plan_id}/approve`, {
    method: "POST",
    body: {
      candidate_hash: selectedCandidate.candidate_hash,
      allow_offline_execution: true,
      supersede_existing: true,
    },
  });
  if (res.status === 200) {
    setStatusMsg(`Flight plan approved (${chosenProfile}).`);
    activeTrajPlanId = selectedCandidate.plan_id;
    activeTrajSamples = selectedCandidate.trajectory_samples || [];
    candidates = [];
    selectedCandidate = null;
    renderCandidates();
  } else if (res.status === 0) {
    setStatusMsg("Approval status unknown. Check flight plan.", true);
  } else {
    setStatusMsg(`Flight plan approval unavailable · ${prettyToken(res.data.reason || res.data.error || String(res.status))}`, true);
  }
  await refreshAll({ forceState: true });
}));

// Immediate bridge Cut thrust on #puCutBtn (replaces misleading 'HARD CUT / TAKE HELM' plan-pause alias)
$("puCutBtn").addEventListener("click", async () => {
  if (!activeShipId) return;
  const res = await sendShipCommand({ type: "cut" });
  const ok = res.status === 200 && res.data?.status === "accepted";
  if (ok) {
    setStatusMsg("Thrust cut. Drive cut locked. Return controls to neutral. Re-arm Helm.");
  } else if (res.status === 0) {
    setStatusMsg("Cut thrust status unknown. Check ship thrust telemetry.", true);
  } else {
    setStatusMsg(`Cut thrust unavailable · ${prettyToken(res.data?.reason || res.data?.error || String(res.status))}`, true);
  }
  await refreshAll({ forceState: true });
});

for (const [id, action, needConfirm] of [
  ["puHoldBtn", "hold", false],
  ["puResumeBtn", "resume", false],
  ["puAbortBtn", "abort", true],
]) {
  $(id).addEventListener("click", async () => {
    const pid = latestState?.active_plan?.plan_id || selectedCandidate?.plan_id;
    if (!pid) {
      setStatusMsg("No active flight plan.", true);
      return;
    }
    if (needConfirm) {
      const ok = await confirmDestructiveAction(
        "Abort flight plan?",
        "The ship will coast on its current orbit.",
        { safeLabel: "Keep flight plan", confirmLabel: "Abort flight plan" },
      );
      if (!ok) return;
    }
    const res = await api(`/api/v2/plans/${pid}/actions`, { method: "POST", body: { action } });
    if (res.status === 200 && action === "abort") {
      activeTrajPlanId = "";
      activeTrajSamples = [];
      setStatusMsg("Flight plan aborted.");
    } else if (res.status === 200 && action === "hold") {
      setStatusMsg("Flight plan paused.");
    } else if (res.status === 200 && action === "resume") {
      setStatusMsg("Flight plan resumed.");
    } else if (res.status === 0) {
      setStatusMsg("Flight plan status unknown. Check flight plan.", true);
    } else {
      setStatusMsg(`Flight plan action unavailable · ${prettyToken(res.data.reason || res.data.error || String(res.status))}`, true);
    }
    await refreshAll({ forceState: true });
  });
}

if ($("puGrantAddBtn")) {
  $("puGrantAddBtn").addEventListener("click", async () => {
    if (!activeShipId) return;
    const account_id = $("puGrantAcctInput").value;
    const role = $("puGrantRoleSelect").value;
    if (!account_id) return;
    const res = await api(`/api/v2/ships/${activeShipId}/grants`, {
      method: "POST",
      body: { account_id, role },
    });
    setStatusMsg(res.status === 200 ? `Granted ${role} access to ${account_id}` : `Grant denied: ${res.data.reason || res.status}`, res.status !== 200);
    await refreshAll({ forceState: true, includeSecondary: true });
  });
}

for (const [btnId, msName] of [["puSkipFlipBtn", "NEXT_FLIP"], ["puSkipApproachBtn", "APPROACH_25KM"]]) {
  const el = $(btnId);
  if (el) {
    el.addEventListener("click", async () => {
      if (!activeShipId) return;
      setStatusMsg(`Advancing shared universe deterministically to ${prettyToken(msName)}…`);
      const res = await api(`/api/v2/ships/${activeShipId}/plans/advance-to-milestone`, {
        method: "POST",
        body: { milestone: msName },
      });
      if (res.status === 200 && res.data?.ok) {
        const advTxt = fmtTime(Number(res.data.sim_advanced_s || 0));
        const rsnTxt = prettyToken(res.data.stop_reason || "reached");
        setStatusMsg(
          `ADVANCED +${advTxt} · ${rsnTxt}${res.data.stopped_early ? " (HALTED EARLY FOR SAFETY)" : ""}`,
          Boolean(res.data.stopped_early)
        );
      } else if (res.status === 409) {
        setStatusMsg("SKIP BLOCKED (409): Another player holds an armed manual helm.", true);
      } else {
        setStatusMsg(`SKIP FAILED: ${res.data?.reason || res.data?.error || res.status}`, true);
      }
      await refreshAll({ forceState: true });
    });
  }
}

if ($("puRefitDriveBtn")) {
  $("puRefitDriveBtn").addEventListener("click", async () => {
    if (!activeShipId) return;
    const drv = $("puDriveRefitSelect")?.value || "epstein_torch";
    const res = await api(`/api/v2/ships/${activeShipId}/services`, {
      method: "POST",
      body: { service: "refit_drive", drive_profile: drv, command_id: `web-refit-${drv}-${Date.now()}` },
    });
    if (res.status === 200 && res.data?.ok) {
      if ($("puDriveRefitSelect")) $("puDriveRefitSelect").dataset.syncedDrive = drv;
      setStatusMsg(
        res.data.already_equipped
          ? `${prettyToken(drv)} already installed.`
          : `DRIVE REFITTED -> ${prettyToken(drv)} (-${(Number(res.data.cost_minor || 0) / 100).toFixed(2)} Cr, Tank ${Number(res.data.ship_main_fuel_kg || 0).toFixed(0)} / ${Number(res.data.ship_main_fuel_cap_kg || 0).toFixed(0)} kg) — click FILL TANK (FULL) to top up!`
      );
      candidates = [];
      selectedCandidate = null;
      renderCandidates();
    } else {
      const rsn = String(res.data?.reason || res.data?.error || res.status);
      if (rsn.toLowerCase().includes("unsupported_service")) {
        setStatusMsg("DRIVE REFIT FAILED (unsupported_service) — Your PU server is from an older build. Restart it (Ctrl+C -> make universe-serve).", true);
      } else {
        setStatusMsg(`DRIVE REFIT DENIED: ${rsn}`, true);
      }
    }
    await refreshAll({ forceState: true });
  });
}

function renderDrydock() {
  const ro = $("puStandingReadout");
  const loSel = $("puLoadoutSelect");
  const huSel = $("puBuyHullSelect");
  const loBtn = $("puRefitLoadoutBtn");
  const huBtn = $("puBuyShipBtn");
  if (!ro || !loSel || !huSel) return;
  const dd = latestDrydock;
  if (!dd || !dd.ok) {
    ro.textContent = "STANDING: dock at a station to inspect Drydock 3.0 refits & shipyard hulls.";
    if (loBtn) loBtn.disabled = true;
    if (huBtn) huBtn.disabled = true;
    return;
  }
  const stF = dd.station_standing || {};
  const accMap = dd.account_standing || {};
  const facParts = Object.values(accMap).map((f) => `${String(f.name || f.faction_id)}: ${Number(f.points || 0)} (${String(f.tier || "NEUTRAL")})`);
  const dockTag = dd.docked_station_id ? `DOCKED @ ${stationLabel(dd.docked_station_id)} (${dd.open_berths} open berth${dd.open_berths === 1 ? "" : "s"})` : "UNDOCKED";
  ro.textContent = `FIT ${prettyToken(dd.loadout_id || "standard").toUpperCase()} (${prettyToken(dd.weapon_mount || "FIXED_FORWARD")}) · ${dockTag} · ${Number(stF.discount_pct || 0)}% OFF · ${facParts.join(" · ")}`;
  ro.style.color = dd.docked_station_id ? "#8de4dd" : "#ffb275";

  const loadouts = Array.isArray(dd.loadouts) ? dd.loadouts : [];
  const loSig = `${dd.ship_id}|${dd.loadout_id}|${dd.quote_revision}|${loadouts.map((r) => `${r.loadout_id}:${r.eligible ? 1 : 0}:${r.refusal_reason || ""}`).join(",")}`;
  if (loSel.dataset.sig !== loSig && document.activeElement !== loSel) {
    const prevL = loSel.value;
    loSel.dataset.sig = loSig;
    loSel.replaceChildren(...loadouts.map((r) => {
      const tag = r.equipped ? " [EQUIPPED]" : (r.eligible ? "" : ` [${prettyToken(r.refusal_reason || "locked").toUpperCase()}]`);
      return mkEl("option", { value: String(r.loadout_id), textContent: `${String(r.title || r.loadout_id)} · ${Number(r.cost_cr || 0).toFixed(0)} Cr${tag}` });
    }));
    if (prevL && loadouts.some((r) => r.loadout_id === prevL)) {
      loSel.value = prevL;
    } else {
      const firstElig = loadouts.find((r) => r.eligible);
      if (firstElig) loSel.value = String(firstElig.loadout_id);
    }
  }
  const hulls = Array.isArray(dd.shipyard_hulls) ? dd.shipyard_hulls : [];
  const huSig = `${dd.ship_id}|${dd.docked_station_id || ""}|${dd.quote_revision}|${hulls.map((h) => `${h.hull_id}:${h.eligible ? 1 : 0}:${h.refusal_reason || ""}`).join(",")}`;
  if (huSel.dataset.sig !== huSig && document.activeElement !== huSel) {
    const prevH = huSel.value;
    huSel.dataset.sig = huSig;
    huSel.replaceChildren(...hulls.map((h) => {
      const tag = h.eligible ? "" : ` [${prettyToken(h.refusal_reason || "locked").toUpperCase()}]`;
      return mkEl("option", { value: String(h.hull_id), textContent: `${String(h.name || h.hull_id)} · ${Number(h.cost_cr || 0).toFixed(0)} Cr${tag}` });
    }));
    if (prevH && hulls.some((h) => h.hull_id === prevH)) {
      huSel.value = prevH;
    } else {
      const firstH = hulls.find((h) => h.eligible);
      if (firstH) huSel.value = String(firstH.hull_id);
    }
  }
  const docked = Boolean(dd.docked_station_id);
  if (loBtn) loBtn.disabled = !docked || !loadouts.length;
  if (huBtn) huBtn.disabled = !docked || !hulls.length;
  renderVisualShipyardAndRange(dd);
}

function renderVisualShipyardAndRange(dd) {
  const rdEl = $("puRangeReadout");
  const prevSel = $("puRangeDrivePreviewSelect");
  const refitBtn = $("puRangeRefitBtn");
  const rangeGrid = $("puRangeCalcGrid");
  const shipGrid = $("puShipyardCardsGrid");
  if (!rdEl || !rangeGrid || !shipGrid) return;
  const rc = dd?.range_calculator;
  if (!dd || !dd.ok || !rc) {
    rdEl.textContent = "Sign in and select a ship to calculate Sol range & compare hulls.";
    if (refitBtn) refitBtn.disabled = true;
    rangeGrid.replaceChildren();
    shipGrid.replaceChildren();
    return;
  }
  const dps = Array.isArray(rc.drive_profiles) ? rc.drive_profiles : [];
  if (prevSel && dps.length) {
    const dpSig = dps.map((d) => `${d.profile_id}:${d.equipped ? 1 : 0}:${d.current_dv_km_s}`).join("|");
    if (prevSel.dataset.sig !== dpSig && document.activeElement !== prevSel) {
      const keep = prevSel.value;
      prevSel.dataset.sig = dpSig;
      prevSel.replaceChildren(...dps.map((d) => mkEl("option", {
        value: String(d.profile_id),
        textContent: `${d.name}${d.equipped ? " [INSTALLED]" : ` (${Number(d.cost_cr || 0).toFixed(0)} Cr)`} · ${Number(d.full_tank_dv_km_s || 0).toFixed(1)} km/s max`,
      })));
      prevSel.value = (keep && dps.some((d) => d.profile_id === keep))
        ? keep
        : String(rc.current_drive_profile || dps[0].profile_id);
    }
  }
  const selProfId = prevSel?.value || rc.current_drive_profile;
  const selProf = dps.find((d) => d.profile_id === selProfId) || null;
  const curDv = Number(selProf?.current_dv_km_s ?? rc.current_dv_km_s ?? 0);
  const fullDv = Number(selProf?.full_tank_dv_km_s ?? rc.full_tank_dv_km_s ?? 0);
  rdEl.textContent = `Fuel tank: ${Number(rc.main_fuel_kg || 0).toFixed(0)}/${Number(rc.main_fuel_cap_kg || 0).toFixed(0)} kg · Reach: ${curDv.toFixed(1)} km/s (${fullDv.toFixed(1)} km/s full tank)`;
  const docked = Boolean(dd.docked_station_id);
  if (refitBtn) {
    refitBtn.disabled = !docked || !selProf || Boolean(selProf.equipped);
    refitBtn.textContent = selProf?.equipped
      ? "DRIVE INSTALLED"
      : `REFIT DRIVE (${Number(selProf?.cost_cr || 250).toFixed(0)} Cr)`;
  }
  const reachMap = selProf?.reachability || rc.reachability || {};
  rangeGrid.replaceChildren(...Object.entries(reachMap).map(([_k, info]) => mkEl("div", {
    className: `pu-range-chip ${info.reachable ? "ok" : "no"}`,
  },
    mkEl("div", { style: "font-weight:700;", textContent: `${info.reachable ? "✓" : "✕"} ${info.label}` }),
    mkEl("div", { textContent: String(info.note || "") })
  )));

  const hulls = Array.isArray(dd.shipyard_hulls) ? dd.shipyard_hulls : [];
  const cabinShortMap = {
    THIRD_CLASS: "3rd Class",
    SECOND_CLASS: "2nd Class",
    FIRST_CLASS: "1st Class",
  };
  shipGrid.replaceChildren(...hulls.map((h) => {
    const elig = Boolean(h.eligible);
    const lockTxt = h.refusal_reason ? prettyToken(h.refusal_reason) : "";
    const cabinTag = cabinShortMap[String(h.cabin_class || "SECOND_CLASS")] || "2nd Class";
    const traitParts = [
      `Berths ${Number(h.hab_berths || 0)} (${cabinTag})`,
      `Min Crew ${Number(h.min_crew || 1)}`,
    ];
    if (Number(h.mining_yield_multiplier || 1) > 1.05) traitParts.push(`Mining ${Number(h.mining_yield_multiplier).toFixed(1)}x`);
    if (Number(h.signature_multiplier || 1) < 0.95) traitParts.push(`Stealth ${Number(h.signature_multiplier).toFixed(2)}x IR`);
    if (Number(h.sensor_range_multiplier || 1) > 1.05) traitParts.push(`Sensors ${Number(h.sensor_range_multiplier).toFixed(2)}x`);
    if (Number(h.science_lab_tier || 0) > 0) traitParts.push(`Science Lab T${Number(h.science_lab_tier)}`);
    const cardKids = [
      mkEl("div", { style: "display:flex;justify-content:space-between;align-items:center;gap:6px;" },
        mkEl("strong", { textContent: String(h.name || h.hull_id), style: "font-size:12px;color:#eef4ff;" }),
        mkEl("span", { className: `pill ${elig ? "ok" : "muted"}`, textContent: `${Number(h.cost_cr || 0).toFixed(0)} Cr` })
      ),
      mkEl("div", { className: "mono", style: "font-size:11px;color:#8de4dd;", textContent: String(h.recommended_role || prettyToken(h.role_class)) }),
      mkEl("div", { className: "mono", style: "font-size:11px;color:#b8d7ee;", textContent: `Cargo ${Number(h.cargo_cap_kg || 0).toFixed(0)} kg · Fuel ${Number(h.fuel_cap_kg || 0).toFixed(0)} kg · Mass ${Number(h.dry_mass_kg || 0).toFixed(0)} kg` }),
      mkEl("div", { className: "mono", style: "font-size:11px;color:#a9d8c4;", textContent: traitParts.join(" · ") }),
      mkEl("div", { className: "mono", style: "font-size:11px;color:#9ab6d1;", textContent: `Weapons: ${h.weapons_summary || "Standard"}` }),
    ];
    if (h.lore_summary) {
      cardKids.push(mkEl("div", { style: "font-size:11px;color:#96adc7;line-height:1.3;", textContent: String(h.lore_summary) }));
    }
    cardKids.push(mkEl("button", {
      className: "btn green",
      type: "button",
      disabled: !elig,
      textContent: elig ? `BUY ${String(h.name || h.hull_id).toUpperCase()}` : `LOCKED (${lockTxt})`,
      onClick: async () => {
        if (!activeShipId) return;
        const drv = $("puBuyDriveSelect")?.value || selProfId || "epstein_torch";
        const res = await api(`/api/v2/ships/${activeShipId}/drydock/purchase-ship`, {
          method: "POST",
          body: { hull_id: String(h.hull_id), drive_profile: String(drv), command_id: `web-visbuy-${h.hull_id}-${Date.now()}` },
        });
        if (res.status === 200 && res.data?.ok) {
          setStatusMsg(`Purchased ${prettyToken(res.data.new_ship_id)} docked at ${stationLabel(res.data.station_id)}!`);
          await refreshFleetShipsList();
        } else {
          setStatusMsg(`Purchase failed: ${prettyToken(res.data?.reason || res.status)}`, true);
        }
        await refreshAll({ forceState: true });
      },
    }));
    return mkEl("div", { className: "pu-shipyard-card" }, ...cardKids);
  }));
}

if ($("puRangeDrivePreviewSelect")) {
  $("puRangeDrivePreviewSelect").addEventListener("change", () => renderVisualShipyardAndRange(latestDrydock));
}
if ($("puRangeRefitBtn")) {
  $("puRangeRefitBtn").addEventListener("click", async () => {
    const prof = $("puRangeDrivePreviewSelect")?.value;
    if (!activeShipId || !prof) return;
    const res = await api(`/api/v2/ships/${activeShipId}/services`, {
      method: "POST",
      body: { action: "refit_drive", drive_profile: prof, command_id: `web-rangerefit-${prof}-${Date.now()}` },
    });
    if (res.status === 200 && res.data?.ok) {
      setStatusMsg(`Drive refitted to ${prettyToken(prof)} (-${Number(res.data.cost_cr || 250).toFixed(0)} Cr).`);
    } else {
      setStatusMsg(`Drive refit denied: ${prettyToken(res.data?.reason || res.status)}`, true);
    }
    await refreshAll({ forceState: true });
  });
}

async function sendCrewMaintAction(payload, label) {
  if (!activeShipId) return;
  const res = await api(`/api/v2/ships/${activeShipId}/crew-ops/action`, {
    method: "POST",
    body: { ...payload, command_id: `web-crew-${payload.action || "act"}-${Date.now()}` },
  });
  if (res.status === 200 && res.data?.ok) {
    setStatusMsg(`${label || "CREW & MAINTENANCE UPDATED"}`);
  } else {
    setStatusMsg(`${label || "CREW ACTION"} DENIED: ${res.data?.reason || res.data?.error || `HTTP ${res.status}`}`, true);
  }
  await refreshAll({ forceState: true });
}

function renderCrewMaint() {
  const sumEl = $("puCrewMaintSummary");
  if (!sumEl) return;
  const dockSt = latestState?.orbital_state?.docked_station_id || "";
  const co = latestCrewOps;
  if (!co || !co.ok) {
    sumEl.textContent = "Awaiting crew roster and ship maintenance telemetry...";
    return;
  }
  const prov = co.provisions || {};
  const wear = co.wear || {};
  const pay = co.payroll || {};
  const findings = Array.isArray(co.inspection?.findings) ? co.inspection.findings.join(" · ") : "Inspection current.";
  sumEl.textContent =
    `SOULS ${Number(co.souls_aboard || 1)} · PAYROLL ${Number(pay.daily_wage_cr || 0).toFixed(0)} Cr/day · ` +
    `WATER ${Number(prov.water_kg || 0).toFixed(0)}/${Number(prov.water_cap_kg || 150).toFixed(0)} kg (${Number(prov.days_water_remaining || 0).toFixed(1)}d) · ` +
    `RATIONS ${Number(prov.food_kg || 0).toFixed(0)}/${Number(prov.food_cap_kg || 120).toFixed(0)} kg · MED ${Number(prov.medical_kg || 0).toFixed(0)} kg  |  ` +
    `WEAR: Drive ${(Number(wear.drive || 0) * 100).toFixed(0)}% · Reactor ${(Number(wear.reactor || 0) * 100).toFixed(0)}% · ` +
    `RCS ${(Number(wear.rcs || 0) * 100).toFixed(0)}% · Life Support ${(Number(wear.life_support || 0) * 100).toFixed(0)}% · ` +
    `Hours ${Number(wear.operating_hours || 0).toFixed(1)}h  |  ${findings}`;

  const pracSel = $("puPracticeSelect");
  if (pracSel && co.engineering_practice && pracSel.value !== co.engineering_practice) {
    pracSel.value = co.engineering_practice;
  }
  if ($("puResupplyProvBtn")) $("puResupplyProvBtn").disabled = !dockSt;
  if ($("puStartOverhaulBtn")) $("puStartOverhaulBtn").disabled = !dockSt;

  const ordersEl = $("puCrewMaintOrders");
  if (ordersEl) {
    const activeOrders = (co.work_orders || []).filter((w) => w.status === "IN_PROGRESS" || w.status === "PAUSED");
    if (!activeOrders.length) {
      ordersEl.replaceChildren(mkEl("div", { textContent: "ACTIVE WORK ORDERS: None scheduled." }));
    } else {
      ordersEl.replaceChildren(...activeOrders.map((wo) => {
        const row = mkEl("div", { style: "display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-bottom:4px;" });
        row.appendChild(mkEl("span", {
          textContent: `[${wo.status}] ${wo.subsystem_label} @ ${stationLabel(wo.station_id)} · ${Number(wo.progress_pct || 0).toFixed(0)}% (owner ${wo.created_by_account_id})`,
        }));
        if (wo.status === "PAUSED" && dockSt === wo.station_id) {
          const resBtn = mkEl("button", { className: "btn green", type: "button", textContent: "RESUME" });
          resBtn.addEventListener("click", () => sendCrewMaintAction({ action: "resume_maintenance", order_id: wo.order_id }, "OVERHAUL RESUMED"));
          row.appendChild(resBtn);
        }
        const canBtn = mkEl("button", { className: "btn amber", type: "button", textContent: "CANCEL" });
        canBtn.addEventListener("click", () => sendCrewMaintAction({ action: "cancel_maintenance", order_id: wo.order_id }, "OVERHAUL CANCELLED"));
        row.appendChild(canBtn);
        return row;
      }));
    }
  }

  const rosterEl = $("puCrewRosterList");
  if (rosterEl) {
    const members = co.crew || [];
    if (!members.length) {
      rosterEl.replaceChildren(mkEl("div", { textContent: "CREW ROSTER: Running solo (hire relief crew at any berth)." }));
    } else {
      rosterEl.replaceChildren(...members.map((cm) => {
        const row = mkEl("div", { style: "display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-bottom:4px;" });
        const tasks = Array.isArray(cm.delegated_tasks) && cm.delegated_tasks.length ? ` · Tasks: ${cm.delegated_tasks.map((t) => prettyToken(t)).join(", ")}` : "";
        row.appendChild(mkEl("span", {
          textContent: `${cm.name} (${prettyToken(cm.role)}, Skill ${(Number(cm.skill || 0) * 100).toFixed(0)}%) · Watch ${cm.watch_slot} (${prettyToken(cm.status)}) · Fatigue ${(Number(cm.fatigue || 0) * 100).toFixed(0)}% · Health ${(Number(cm.health || 1) * 100).toFixed(0)}%${tasks}`,
        }));
        const nextSlot = cm.watch_slot === "REST" ? "ALPHA" : "REST";
        const wBtn = mkEl("button", { className: "btn teal", type: "button", textContent: cm.watch_slot === "REST" ? "SET WATCH" : "SEND TO REST" });
        wBtn.addEventListener("click", () => sendCrewMaintAction({ action: "set_watch", crew_id: cm.crew_id, watch_slot: nextSlot }, `${cm.name} -> ${nextSlot}`));
        row.appendChild(wBtn);
        if (Number(cm.health || 1) < 0.95 || Number(cm.fatigue || 0) > 0.65) {
          const mBtn = mkEl("button", { className: "btn green", type: "button", textContent: "TREAT" });
          mBtn.addEventListener("click", () => sendCrewMaintAction({ action: "treat_crew", crew_id: cm.crew_id }, `TREATED ${cm.name}`));
          row.appendChild(mBtn);
        }
        return row;
      }));
    }
  }

  const poolSel = $("puCrewPoolSelect");
  const hireBtn = $("puHireCrewBtn");
  if (poolSel && hireBtn) {
    const cands = (latestCrewPool?.candidates || []).filter((c) => c.available);
    const prevVal = poolSel.value;
    poolSel.replaceChildren(...(dockSt && cands.length
      ? cands.map((c) => mkEl("option", {
          value: c.candidate_id,
          textContent: `${c.name} · ${prettyToken(c.role)} (Skill ${(Number(c.skill || 0) * 100).toFixed(0)}% · ${Number(c.daily_wage_cr || 0).toFixed(0)} Cr/day)`,
        }))
      : [mkEl("option", { value: "", textContent: dockSt ? "No available relief crew at this berth" : "Dock to view available relief crew" })]
    ));
    if (prevVal && cands.some((c) => c.candidate_id === prevVal)) poolSel.value = prevVal;
    hireBtn.disabled = !dockSt || !cands.length;
  }
  renderHullSchematic();
}

const HULL_SUBSYS_META = [
  ["drive_a", "Drive A", "drive"],
  ["drive_b", "Drive B", "drive"],
  ["reactor", "Reactor", "reactor"],
  ["radiators", "Radiators", ""],
  ["sensors", "Sensors", ""],
  ["pd_turret", "PDC turret", ""],
  ["rcs_quad", "RCS quad", "rcs"],
];

function renderHullSchematic() {
  const pillEl = $("puHullSchematicPill");
  const svgWrap = $("puHullSchematicSvgWrap");
  const subGrid = $("puHullSubsysGrid");
  const deckStrip = $("puHullDeckStrip");
  if (!pillEl || !svgWrap || !subGrid || !deckStrip) return;

  const st = latestState || {};
  const orb = st.orbital_state || {};
  const eng = orb.engineering || st.engineering || {};
  const bv = st.bridge_view || {};
  const cbt = bv.combat || st.combat || {};
  const subs = (cbt.subsystems && typeof cbt.subsystems === "object") ? cbt.subsystems : {};
  const comps = (cbt.compartments && typeof cbt.compartments === "object") ? cbt.compartments : {};
  const decks = Array.isArray(comps.decks) ? comps.decks : [];
  const co = (latestCrewOps && latestCrewOps.ok) ? latestCrewOps : null;
  const wear = (co && co.wear && typeof co.wear === "object") ? co.wear : {};
  const activeOrders = Array.isArray(co?.work_orders)
    ? co.work_orders.filter((w) => w.status === "IN_PROGRESS" || w.status === "PAUSED")
    : [];

  const hullPct = Math.round(Math.max(0, Math.min(1, Number(eng.hull_integrity ?? st.hull_integrity ?? 1))) * 100);
  const radExt = cbt.radiator_deployed !== false;
  const tempK = Math.round(Number(eng.temp_k ?? st.drive_temp_k ?? 300));
  const overhaulTag = activeOrders.length ? ` · Overhaul ${activeOrders.length}` : "";
  pillEl.textContent = `Hull ${hullPct}% · ${tempK}\u00a0K${overhaulTag} · [ACTUAL]`;
  pillEl.className = `pill mono ${hullPct < 60 ? "danger" : (hullPct < 85 || activeOrders.length ? "warn" : "ok")}`;

  // Build pure-DOM schematic SVG representing real hull, radiator deployment, and live subsystem health.
  const ns = "http://www.w3.org/2000/svg";
  const svgEl = (tag, attrs = {}) => {
    const node = document.createElementNS(ns, tag);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, String(v));
    return node;
  };
  const healthColor = (h, status) => {
    const s = String(status || "NOMINAL").toUpperCase();
    if (s === "DESTROYED" || s === "OFFLINE" || h < 0.5) return "#ef4444";
    if (s === "DEGRADED" || h < 0.85) return "#f59e0b";
    return "#2dd4bf";
  };
  const subHealth = (k) => Number(subs[k]?.health ?? 1.0);
  const subStatus = (k) => String(subs[k]?.status || "NOMINAL");

  const svg = svgEl("svg", { viewBox: "0 0 360 72", width: "100%", height: "64", role: "img", "aria-label": "Ship hull and subsystem schematic" });
  // Tapered spacecraft profile (bow left -> drive bell right)
  svg.append(
    svgEl("polygon", {
      points: "18,36 74,18 286,18 308,26 308,46 286,54 74,54",
      fill: "rgba(38, 198, 218, 0.08)",
      stroke: hullPct < 60 ? "#ef4444" : (hullPct < 85 ? "#f59e0b" : "#26c6da"),
      "stroke-width": "1.6",
    }),
    // Main drive bell
    svgEl("polygon", {
      points: "308,24 342,16 342,56 308,48",
      fill: "rgba(245, 158, 11, 0.14)",
      stroke: healthColor(Math.min(subHealth("drive_a"), subHealth("drive_b")), subStatus("drive_a")),
      "stroke-width": "1.6",
    }),
    // Radiators (extended vs retracted stealth)
    svgEl("rect", {
      x: "176", y: radExt ? "4" : "15", width: "74", height: radExt ? "10" : "3", rx: "1",
      fill: radExt ? "rgba(38, 198, 218, 0.28)" : "rgba(148, 163, 184, 0.25)",
      stroke: healthColor(subHealth("radiators"), subStatus("radiators")),
      "stroke-width": "1.2",
    }),
    svgEl("rect", {
      x: "176", y: radExt ? "58" : "54", width: "74", height: radExt ? "10" : "3", rx: "1",
      fill: radExt ? "rgba(38, 198, 218, 0.28)" : "rgba(148, 163, 184, 0.25)",
      stroke: healthColor(subHealth("radiators"), subStatus("radiators")),
      "stroke-width": "1.2",
    })
  );
  // Real subsystem node markers along the spine
  const nodeCoords = [
    ["sensors", 54, 36, "SNS"],
    ["rcs_quad", 98, 36, "RCS"],
    ["pd_turret", 148, 36, "PDC"],
    ["reactor", 204, 36, "RCT"],
    ["drive_a", 256, 29, "DA"],
    ["drive_b", 256, 43, "DB"],
  ];
  for (const [k, cx, cy, shortLbl] of nodeCoords) {
    const col = healthColor(subHealth(k), subStatus(k));
    svg.append(
      svgEl("circle", { cx, cy, r: "6", fill: "rgba(10, 12, 16, 0.9)", stroke: col, "stroke-width": "1.8" })
    );
    const t = svgEl("text", { x: cx, y: cy + 16, "text-anchor": "middle", fill: "#94a3b8", "font-size": "8", "font-family": "monospace" });
    t.textContent = shortLbl;
    svg.append(t);
  }
  svgWrap.replaceChildren(svg);

  // Subsystem + wear cards driven strictly by server telemetry
  const cards = [];
  for (const [key, label, wearKey] of HULL_SUBSYS_META) {
    const sNode = subs[key];
    const hVal = sNode ? Number(sNode.health ?? 1) : 1;
    const hPct = Math.round(Math.max(0, Math.min(1, hVal)) * 100);
    const sStat = sNode ? prettyToken(sNode.status || "NOMINAL") : "Ready";
    const wPct = wearKey && wear[wearKey] != null ? Math.round(Number(wear[wearKey]) * 100) : null;
    const cls = hPct < 50 ? "danger" : (hPct < 85 || (wPct != null && wPct >= 50) ? "warn" : "");
    const wearTxt = wPct != null ? ` · Wear ${wPct}%` : "";
    const card = mkEl("div", { className: "pu-subsys-chip" },
      mkEl("div", { style: "display:flex;justify-content:space-between;gap:4px;" },
        mkEl("strong", { textContent: label }),
        mkEl("span", { textContent: `${hPct}%` })
      ),
      mkEl("div", { style: "font-size:11px;color:var(--muted);", textContent: `${sStat}${wearTxt}` }),
      mkEl("div", { className: "pu-subsys-bar" },
        mkEl("div", { className: `pu-subsys-fill ${cls}`, style: `width:${hPct}%;` })
      )
    );
    cards.push(card);
  }
  if (wear.life_support != null) {
    const lsWear = Math.round(Number(wear.life_support) * 100);
    const lsHealth = Math.max(0, 100 - lsWear);
    const cls = lsWear >= 60 ? "danger" : (lsWear >= 30 ? "warn" : "");
    cards.push(mkEl("div", { className: "pu-subsys-chip" },
      mkEl("div", { style: "display:flex;justify-content:space-between;gap:4px;" },
        mkEl("strong", { textContent: "Life support" }),
        mkEl("span", { textContent: `Wear ${lsWear}%` })
      ),
      mkEl("div", { style: "font-size:11px;color:var(--muted);", textContent: `O2 ${Number(eng.o2_kg ?? 80).toFixed(1)}\u00a0kg` }),
      mkEl("div", { className: "pu-subsys-bar" },
        mkEl("div", { className: `pu-subsys-fill ${cls}`, style: `width:${lsHealth}%;` })
      )
    ));
  }
  subGrid.replaceChildren(...cards);

  // Real 6-deck atmospheric & damage strip
  if (decks.length) {
    deckStrip.replaceChildren(...decks.map((d) => {
      const stName = String(d.state || "NOMINAL").toUpperCase();
      const tone = (stName === "FIRE" || stName === "BREACH") ? "danger" : ((stName === "VACUUM" || d.hatch_sealed || d.dc_team) ? "warn" : "ok");
      const dcTag = d.dc_team ? " · DC" : "";
      return mkEl("span", {
        className: `pu-deck-badge ${tone}`,
        textContent: `${prettyToken(d.label || d.id)}: ${Math.round(Number(d.pressure_kpa ?? 101))}\u00a0kPa${dcTag}`,
      });
    }));
  } else {
    deckStrip.replaceChildren(mkEl("span", {
      className: "pu-deck-badge ok",
      textContent: `Atmosphere: ${prettyToken(comps.atmo_status || "PRESSURIZED")} · ${Math.round(Number(comps.mean_pressure_kpa ?? 101))}\u00a0kPa`,
    }));
  }
}

if ($("puPracticeSelect")) {
  $("puPracticeSelect").addEventListener("change", () => {
    sendCrewMaintAction({ action: "set_practice", practice: $("puPracticeSelect").value }, `PRACTICE ${$("puPracticeSelect").value}`);
  });
}
if ($("puInspectShipBtn")) {
  $("puInspectShipBtn").addEventListener("click", () => sendCrewMaintAction({ action: "inspect" }, "SYSTEMS INSPECTED"));
}
if ($("puResupplyProvBtn")) {
  $("puResupplyProvBtn").addEventListener("click", () => sendCrewMaintAction({ action: "resupply_provisions" }, "PROVISIONS RESUPPLIED"));
}
if ($("puStartOverhaulBtn")) {
  $("puStartOverhaulBtn").addEventListener("click", () => {
    const sub = String($("puOverhaulSubSelect")?.value || "drive");
    sendCrewMaintAction({ action: "start_maintenance", subsystem: sub }, `OVERHAUL STARTED (${prettyToken(sub)})`);
  });
}
if ($("puHireCrewBtn")) {
  $("puHireCrewBtn").addEventListener("click", () => {
    const cid = String($("puCrewPoolSelect")?.value || "").trim();
    if (cid) sendCrewMaintAction({ action: "hire_crew", candidate_id: cid }, "RELIEF CREW HIRED");
  });
}

async function sendCompanyAction(companyId, payload, label) {
  if (!companyId) return;
  const res = await api(`/api/v2/companies/${encodeURIComponent(companyId)}/action`, {
    method: "POST",
    body: { ...payload, command_id: `web-co-${payload.action || "act"}-${Date.now()}` },
  });
  if (res.status === 200 && res.data?.ok) {
    setStatusMsg(`${label || "COMPANY UPDATED"}`);
  } else {
    setStatusMsg(`${label || "COMPANY ACTION"} DENIED: ${res.data?.reason || res.data?.error || `HTTP ${res.status}`}`, true);
  }
  await refreshAll({ forceState: true });
}

function renderCompanies() {
  const rdEl = $("puCompanyReadout");
  if (!rdEl) return;
  const assignBtn = $("puCoAssignShipBtn");
  const routeForm = $("puCompanyRouteForm");
  const routesEl = $("puCompanyRoutesList");
  const alertsEl = $("puCompanyAlertsList");
  const co = (latestCompanies && latestCompanies.length) ? latestCompanies[0] : null;
  if (!co) {
    rdEl.textContent = "COMPANY: Independent Captain (found a transport line to pool capital, fleet stock & multi-ship routes)";
    if (assignBtn) assignBtn.hidden = true;
    if (routeForm) routeForm.hidden = true;
    if (routesEl) routesEl.replaceChildren(mkEl("div", { textContent: "No active company routes." }));
    if (alertsEl) alertsEl.replaceChildren(mkEl("div", { textContent: "No fleet alerts." }));
    return;
  }
  const pnl = co.pnl || {};
  const shipList = Array.isArray(co.ship_ids) ? co.ship_ids : [];
  const capCr = Number(pnl.working_capital_cr || 0).toFixed(0);
  const netCr = Number(pnl.net_operating_profit_cr || 0).toFixed(0);
  const revCr = Number(pnl.revenue_cr || 0).toFixed(0);
  const expCr = Number(pnl.operating_expenses_cr || 0).toFixed(0);
  const booksTag = pnl.books_reconciled ? "BOOKS OK" : "BOOKS CHECK";
  rdEl.textContent =
    `COMPANY: ${co.name} (${co.your_role || "MEMBER"}) · CAPITAL ${capCr} Cr · REV +${revCr} / EXP -${expCr} · NET ${Number(netCr) >= 0 ? "+" : ""}${netCr} Cr · ${booksTag} · FLEET (${shipList.length}): ${shipList.length ? shipList.join(", ") : "None"}`;
  if (assignBtn) {
    assignBtn.hidden = !activeShipId || shipList.includes(activeShipId);
  }
  if (routeForm) {
    routeForm.hidden = shipList.length === 0;
  }
  if (routesEl) {
    const rts = Array.isArray(co.routes) ? co.routes : [];
    if (!rts.length) {
      routesEl.replaceChildren(mkEl("div", { textContent: "ROUTES: None dispatched yet." }));
    } else {
      routesEl.replaceChildren(...rts.slice(-6).map((rt) => {
        const row = mkEl("div", { style: "display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-bottom:4px;" });
        const vessels = (rt.assignments || []).map((a) => `${a.ship_id}:${a.status}${a.pause_reason ? `(${a.pause_reason})` : ""}`).join(", ");
        row.appendChild(mkEl("span", {
          textContent: `[${rt.status}] ${rt.title} · Runs ${rt.runs_completed}/${rt.target_runs} · ${Number(rt.total_moved_kg || 0).toFixed(0)} kg · ${vessels}`,
        }));
        if (rt.status === "ACTIVE") {
          const pBtn = mkEl("button", { className: "btn amber", type: "button", textContent: "PAUSE" });
          pBtn.addEventListener("click", () => sendCompanyAction(co.company_id, { action: "pause_route", route_id: rt.route_id }, "ROUTE PAUSED"));
          row.appendChild(pBtn);
        } else if (rt.status === "PAUSED") {
          const rBtn = mkEl("button", { className: "btn green", type: "button", textContent: "RESUME" });
          rBtn.addEventListener("click", () => sendCompanyAction(co.company_id, { action: "resume_route", route_id: rt.route_id }, "ROUTE RESUMED"));
          row.appendChild(rBtn);
        }
        return row;
      }));
    }
  }
  if (alertsEl) {
    const al = Array.isArray(co.alerts) ? co.alerts : [];
    if (!al.length) {
      alertsEl.replaceChildren(mkEl("div", { textContent: "ALERTS: All company vessels nominal." }));
    } else {
      alertsEl.replaceChildren(...al.slice(-4).reverse().map((a) => mkEl("div", {
        textContent: `[${a.severity || "INFO"}] ${a.message || a.kind}`,
      })));
    }
  }
}

if ($("puCompanyCreateForm")) {
  $("puCompanyCreateForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const nm = String($("puCoNameInput")?.value || "").trim();
    const capCr = Math.max(0, Number($("puCoCapInput")?.value || 0));
    if (!nm) return;
    const body = {
      name: nm,
      initial_capital_cr: capCr,
      ship_ids: activeShipId ? [activeShipId] : [],
      command_id: `web-co-create-${Date.now()}`,
    };
    const res = await api("/api/v2/companies", { method: "POST", body });
    if (res.status === 200 && res.data?.ok) {
      setStatusMsg(`COMPANY FOUNDED: ${res.data.company?.name || nm}`);
      if ($("puCoNameInput")) $("puCoNameInput").value = "";
    } else {
      setStatusMsg(`FOUND COMPANY DENIED: ${res.data?.reason || res.data?.error || `HTTP ${res.status}`}`, true);
    }
    await refreshAll({ forceState: true });
  });
}
if ($("puCoAssignShipBtn")) {
  $("puCoAssignShipBtn").addEventListener("click", () => {
    const co = latestCompanies?.[0];
    if (co && activeShipId) {
      sendCompanyAction(co.company_id, { action: "assign_ship", ship_id: activeShipId }, `ASSIGNED ${activeShipId}`);
    }
  });
}
if ($("puCompanyRouteForm")) {
  $("puCompanyRouteForm").addEventListener("submit", (e) => {
    e.preventDefault();
    const co = latestCompanies?.[0];
    if (!co || !(co.ship_ids || []).length) return;
    const src = String($("puCoRouteSrc")?.value || "ceres_low_depot");
    const dst = String($("puCoRouteDst")?.value || "ceres_high_depot");
    const comm = String($("puCoRouteComm")?.value || "water_ice_kg");
    const kg = Math.max(10, Number($("puCoRouteKg")?.value || 150));
    sendCompanyAction(
      co.company_id,
      {
        action: "create_route",
        source_station_id: src,
        dest_station_id: dst,
        commodity_id: comm,
        amount_kg: kg,
        ship_ids: co.ship_ids.slice(0, 4),
        target_runs: 4,
      },
      "FLEET ROUTE STARTED"
    );
  });
}

async function sendPassengerAction(payload, label) {
  if (!activeShipId) return;
  const res = await api(`/api/v2/ships/${activeShipId}/passengers/action`, {
    method: "POST",
    body: { ...payload, command_id: `web-pax-${payload.action || "act"}-${Date.now()}` },
  });
  if (res.status === 200 && res.data?.ok) {
    setStatusMsg(`${label || "PASSENGERS UPDATED"}`);
  } else {
    setStatusMsg(`${label || "PASSENGER ACTION"} DENIED: ${res.data?.reason || res.data?.error || `HTTP ${res.status}`}`, true);
  }
  await refreshAll({ forceState: true });
}

let lastWatchActionSig = "";

function renderPassengerWatch(px) {
  const panel = $("puPassengerWatch");
  if (!panel) return;
  const brief = px?.watch_brief;
  const candidate = px?.can_manage_watch ? px.watch_candidate : null;
  panel.hidden = !(brief || candidate);
  if (panel.hidden) {
    panel.open = false;
    lastWatchActionSig = "";
    return;
  }
  const manifest = brief || candidate;
  $("puPassengerWatchTitle").textContent = `Watch officer brief · ${manifest.title}`;

  // Contextual watch audio cue when new actionable decision opens (respects Quiet Mode & sound toggle)
  if (brief) {
    const actIds = (brief.grouped_notices?.actionable || []).map((n) => n.id).join("|");
    const sig = `${brief.manifest_id}:${actIds}`;
    if (lastWatchActionSig && actIds && sig !== lastWatchActionSig && !brief.quiet_mode) {
      try { PuBridgeAudio.playCue("hail"); } catch (_e) {}
    }
    lastWatchActionSig = sig;
  } else {
    lastWatchActionSig = "";
  }

  // Return brief summary
  const retEl = $("puPassengerWatchReturn");
  if (retEl) {
    const rb = brief?.return_brief;
    retEl.hidden = !rb;
    if (rb) {
      const badgeTxt = rb.badge_count > 0 ? `${rb.badge_count} notice(s)` : "All clear";
      const quietTxt = rb.quiet_mode ? " · Quiet mode on" : "";
      const nodes = [
        mkEl("h4", { textContent: `Return brief · ${badgeTxt}${quietTxt}` }),
        mkEl("p", { textContent: `Position: ${rb.current_position}` }),
        mkEl("p", { textContent: `Voyage leg: ${rb.completed_leg}` }),
        mkEl("p", { textContent: `Next step: ${rb.next_action} — ${rb.next_action_reason}` }),
      ];
      if (Array.isArray(rb.pending_choices) && rb.pending_choices.length) {
        nodes.push(mkEl("p", { textContent: `Pending decisions: ${rb.pending_choices.join("; ")}` }));
      }
      if (Array.isArray(rb.expired_choices) && rb.expired_choices.length) {
        nodes.push(mkEl("p", { textContent: `Closed while away: ${rb.expired_choices.join("; ")}` }));
      }
      retEl.replaceChildren(...nodes);
    }
  }

  // Grouped notifications by significance (Actionable / Advisory / Routine chatter)
  const noticesEl = $("puPassengerWatchNotices");
  if (noticesEl) {
    const gn = brief?.grouped_notices;
    noticesEl.hidden = !gn;
    if (gn) {
      const blocks = [];
      const addGroup = (key, title, items) => {
        if (!Array.isArray(items) || !items.length) return;
        const box = mkEl("div", { className: "pu-watch-section" });
        box.dataset.watchGroup = key;
        box.appendChild(mkEl("h4", { textContent: `${title} (${items.length})` }));
        const ul = mkEl("ul");
        for (const it of items) {
          ul.appendChild(mkEl("li", { textContent: `${it.title} — ${it.detail}` }));
        }
        box.appendChild(ul);
        blocks.push(box);
      };
      addGroup("actionable", "Action required", gn.actionable);
      addGroup("advisory", "Port & voyage advisories", gn.advisory);
      if (!brief.quiet_mode) {
        addGroup("chatter", "Routine watch notes", gn.chatter);
      } else if (Array.isArray(gn.chatter) && gn.chatter.length) {
        blocks.push(mkEl("div", {
          className: "pu-watch-section",
          textContent: `Quiet mode active: ${gn.chatter.length} routine watch note(s) muted. Actionable choices remain visible.`,
        }));
      }
      noticesEl.replaceChildren(...blocks);
    }
  }

  // Destination conditions & opt-in service preparation offers
  const destEl = $("puPassengerWatchDestination");
  if (destEl) {
    const da = brief?.destination_advice;
    destEl.hidden = !(brief && da && brief.status === "active");
    if (!destEl.hidden) {
      const nodes = [
        mkEl("h4", { textContent: `Destination port · ${sanitizeDisplayName(da.station_name)}` }),
        mkEl("p", { textContent: da.port_condition_summary }),
      ];
      for (const rl of (da.ship_readiness_lines || [])) {
        nodes.push(mkEl("p", { textContent: rl }));
      }
      const existingKinds = new Set(
        (brief.bookings || [])
          .filter((b) => b.status === "BOOKED" || b.status === "READY_AT_BERTH")
          .map((b) => b.service_kind),
      );
      for (const off of (da.service_offers || [])) {
        const row = mkEl("div", { className: "pu-watch-row" });
        const costTxt = Number(off.estimated_cost_cr || 0) > 0 ? `~${Number(off.estimated_cost_cr).toFixed(2)} Cr` : "0 Cr";
        const detailTxt = off.available
          ? `${off.label} (${costTxt} · ${off.timing_label})`
          : `${off.label} — Unavailable: ${off.unavailable_reason}`;
        row.appendChild(mkEl("span", { textContent: detailTxt }));
        if (px.can_manage_watch && off.available && !existingKinds.has(off.service_kind)) {
          const btn = mkEl("button", {
            className: off.recommended ? "btn teal" : "btn",
            type: "button",
            textContent: `Book ${off.service_kind === "refuel_main" ? "refuel" : (off.service_kind === "resupply_provisions" ? "provisions" : "inspection")}`,
          });
          btn.dataset.watchBookService = off.service_kind;
          btn.onclick = () => sendPassengerAction(
            { action: "watch_book_service", manifest_id: manifest.manifest_id, service_kind: off.service_kind },
            `PREPARED ${off.label.toUpperCase()}`,
          );
          row.appendChild(btn);
        }
        nodes.push(row);
      }
      destEl.replaceChildren(...nodes);
    }
  }

  // Active & past service preparation bookings (captain confirmation on berth; zero offline spend)
  const bkEl = $("puPassengerWatchBookings");
  if (bkEl) {
    const bks = Array.isArray(brief?.bookings) ? brief.bookings : [];
    bkEl.hidden = !bks.length;
    if (bks.length) {
      const nodes = [mkEl("h4", { textContent: "Prepared port services (billed only on berth confirmation)" })];
      for (const bk of bks) {
        const row = mkEl("div", { className: "pu-watch-row" });
        const statusTxt = String(bk.status || "").replace(/_/g, " ");
        row.appendChild(mkEl("span", {
          textContent: `[${statusTxt}] ${bk.label} @ ${sanitizeDisplayName(bk.station_name)} — ${bk.note || ""}`,
        }));
        if (px.can_manage_watch && bk.status === "READY_AT_BERTH") {
          const fBtn = mkEl("button", { className: "btn green", type: "button", textContent: "Confirm at berth" });
          fBtn.dataset.watchFulfill = bk.booking_id;
          fBtn.onclick = () => sendPassengerAction(
            { action: "watch_fulfill_booking", manifest_id: manifest.manifest_id, booking_id: bk.booking_id },
            "BOOKED SERVICE CONFIRMED",
          );
          row.appendChild(fBtn);
        }
        if (px.can_manage_watch && (bk.status === "BOOKED" || bk.status === "READY_AT_BERTH")) {
          const cBtn = mkEl("button", { className: "btn", type: "button", textContent: "Cancel booking" });
          cBtn.dataset.watchCancel = bk.booking_id;
          cBtn.onclick = () => sendPassengerAction(
            { action: "watch_cancel_booking", manifest_id: manifest.manifest_id, booking_id: bk.booking_id },
            "SERVICE BOOKING CANCELLED",
          );
          row.appendChild(cBtn);
        }
        nodes.push(row);
      }
      bkEl.replaceChildren(...nodes);
    }
  }

  // Optional mid-voyage work (ease drive wear / rest fatigued watch crew)
  const workEl = $("puPassengerWatchWork");
  if (workEl) {
    const work = Array.isArray(brief?.optional_work) ? brief.optional_work : [];
    workEl.hidden = !(px.can_manage_watch && brief?.status === "active" && work.length);
    if (!workEl.hidden) {
      const nodes = [mkEl("h4", { textContent: "Optional coast work" })];
      for (const item of work) {
        const row = mkEl("div", { className: "pu-watch-row" });
        row.appendChild(mkEl("span", { textContent: item.detail }));
        const wBtn = mkEl("button", { className: "btn teal", type: "button", textContent: item.label });
        wBtn.dataset.watchWork = item.action;
        wBtn.onclick = () => sendPassengerAction(
          {
            action: item.action,
            manifest_id: manifest.manifest_id,
            ...(item.practice ? { practice: item.practice } : {}),
            ...(item.crew_id ? { crew_id: item.crew_id } : {}),
          },
          item.label.toUpperCase(),
        );
        row.appendChild(wBtn);
        nodes.push(row);
      }
      workEl.replaceChildren(...nodes);
    }
  }

  const log = $("puPassengerWatchLog");
  log.hidden = !brief;
  const logText = (brief?.entries || []).map((entry) => entry.text);
  if (logText.join("\n") !== Array.from(log.children, (row) => row.textContent).join("\n")) {
    log.replaceChildren(...logText.map((textContent) => mkEl("li", { textContent })));
  }
  const lines = brief ? [...brief.lines, brief.next_step] : ["Follow the changes aboard during this voyage."];
  const readout = $("puPassengerWatchReadout");
  if (lines.join("\n") !== Array.from(readout.children, (row) => row.textContent).join("\n")) {
    readout.replaceChildren(...lines.map((textContent) => mkEl("p", { textContent })));
  }
  const quietBtn = $("puWatchQuiet");
  if (quietBtn) {
    quietBtn.hidden = !(brief && px.can_manage_watch);
    const isQ = Boolean(brief?.quiet_mode);
    quietBtn.textContent = isQ ? "Quiet mode: On" : "Quiet mode: Off";
    quietBtn.setAttribute("aria-pressed", isQ ? "true" : "false");
    quietBtn.classList.toggle("teal", isQ);
    quietBtn.onclick = () => sendPassengerAction(
      { action: "watch_set_quiet_mode", manifest_id: manifest.manifest_id, quiet_mode: !isQ },
      !isQ ? "WATCH QUIET MODE ON" : "WATCH QUIET MODE OFF",
    );
  }
  const watchReason = $("puWatchRoleReason");
  if (watchReason) {
    watchReason.hidden = !(brief && brief.meal_pending && !px.can_manage_watch);
  }
  for (const [id, show, action, label] of [
    ["puWatchOpen", candidate, "watch_open", "Watch brief opened"],
    ["puWatchServe", brief?.meal_pending, "watch_serve_meal", "Meal served"],
    ["puWatchKeep", brief?.meal_pending, "watch_keep_stores", "Stores kept in reserve"],
    ["puWatchDismiss", brief, "watch_dismiss", "Watch brief dismissed"],
  ]) {
    const button = $(id);
    button.hidden = !show || !px.can_manage_watch;
    button.disabled = id === "puWatchServe" && !brief?.can_serve_meal;
    button.onclick = () => sendPassengerAction({ action, manifest_id: manifest.manifest_id }, label);
  }
}

function renderPassengers() {
  const rdEl = $("puPaxReadout");
  if (!rdEl) return;
  const boardedEl = $("puPaxBoardedList");
  const svcEl = $("puPaxServicesList");
  const arrEl = $("puPaxArrivalsList");
  const px = latestPassengers;
  renderPassengerWatch(px);
  if (!px || !px.ok) {
    rdEl.textContent = "CABIN BERTHS: Syncing passenger services...";
    return;
  }
  const dockSt = px.docked_station_id || "";
  const cabinRankMap = { THIRD_CLASS: 1, SECOND_CLASS: 2, FIRST_CLASS: 3 };
  const shipCabinCls = String(px.cabin_class || "SECOND_CLASS");
  const shipCabinRank = cabinRankMap[shipCabinCls] || 2;
  const shipCabinLbl = String(px.cabin_class_label || "2nd Class (Standard)");
  const shipComfortG = Number(px.comfort_g_limit || 1.1);
  rdEl.textContent =
    `CABIN BERTHS: ${px.boarded_pax}/${px.hab_berths} occupied (${px.free_berths} free) · ` +
    `${shipCabinLbl} (<= ${shipComfortG.toFixed(2)}G) · ` +
    `PAX MASS ${Number(px.passenger_mass_kg || 0).toFixed(0)} kg · ` +
    `${dockSt ? `Docked at ${stationLabel(dockSt)}` : "In flight"}`;

  if (boardedEl) {
    const act = Array.isArray(px.active_manifests) ? px.active_manifests : [];
    if (!act.length) {
      boardedEl.replaceChildren(mkEl("div", { textContent: "ACTIVE MANIFESTS: None assigned to this vessel." }));
    } else {
      boardedEl.replaceChildren(...act.map((m) => {
        const row = mkEl("div", { style: "display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-bottom:4px;" });
        const clsLbl = String(m.cabin_class_label || "2nd Class");
        row.appendChild(mkEl("span", {
          textContent: `[${m.status} · ${clsLbl}] ${m.title} · ${m.pax_count} pax (${stationLabel(m.origin_station_id)} -> ${stationLabel(m.dest_station_id)}) · ${Number(m.fare_cr || 0).toFixed(0)} Cr`,
        }));
        if (m.status === "ACCEPTED" && dockSt === (m.current_station_id || m.origin_station_id)) {
          const bBtn = mkEl("button", { className: "btn green", type: "button", textContent: "BOARD" });
          bBtn.addEventListener("click", () => sendPassengerAction({ action: "board", manifest_id: m.manifest_id, expected_revision: m.revision }, "PASSENGERS BOARDED"));
          row.appendChild(bBtn);
        }
        if (m.status === "BOARDED" && dockSt === m.dest_station_id) {
          const dBtn = mkEl("button", { className: "btn green", type: "button", textContent: "DISEMBARK" });
          dBtn.addEventListener("click", () => sendPassengerAction({ action: "disembark", manifest_id: m.manifest_id, expected_revision: m.revision }, "PASSENGERS DISEMBARKED"));
          row.appendChild(dBtn);
        } else if (m.status === "BOARDED" && dockSt && dockSt !== m.dest_station_id) {
          const dvBtn = mkEl("button", { className: "btn amber", type: "button", textContent: "DIVERT HERE" });
          dvBtn.addEventListener("click", () => sendPassengerAction({ action: "divert", manifest_id: m.manifest_id, expected_revision: m.revision }, "PASSENGERS DIVERTED"));
          row.appendChild(dvBtn);
        }
        if (m.status === "ACCEPTED" || (m.status === "BOARDED" && dockSt)) {
          const cBtn = mkEl("button", { className: "btn danger", type: "button", textContent: "CANCEL" });
          cBtn.addEventListener("click", () => sendPassengerAction({ action: "cancel", manifest_id: m.manifest_id, expected_revision: m.revision }, "MANIFEST REFUNDED"));
          row.appendChild(cBtn);
        }
        return row;
      }));
    }
  }

  if (svcEl) {
    const rescues = Array.isArray(px.diverted_rescues) ? px.diverted_rescues : [];
    const avail = Array.isArray(px.available_services) ? px.available_services : [];
    const rows = [];
    for (const m of rescues) {
      const row = mkEl("div", { style: "display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-bottom:4px;color:#ffd0a6;" });
      row.appendChild(mkEl("span", {
        textContent: `[RESCUE] ${m.title} · ${m.pax_count} pax stranded @ ${stationLabel(m.diverted_station_id)} -> ${stationLabel(m.dest_station_id)} (escrow ${Number(m.escrow_cr || 0).toFixed(0)} Cr)`,
      }));
      if (dockSt === m.diverted_station_id) {
        const rBtn = mkEl("button", { className: "btn green", type: "button", textContent: "RESCUE BOARD" });
        rBtn.addEventListener("click", () => sendPassengerAction({ action: "rescue", manifest_id: m.manifest_id, expected_revision: m.revision }, "RESCUE TRANSFER BOARDED"));
        row.appendChild(rBtn);
      }
      rows.push(row);
    }
    for (const m of avail.slice(0, 8)) {
      const row = mkEl("div", { style: "display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-bottom:4px;" });
      const reqCls = String(m.cabin_class || "SECOND_CLASS");
      const reqRank = cabinRankMap[reqCls] || 2;
      const clsLbl = String(m.cabin_class_label || "2nd Class");
      const gLim = Number(m.comfort_g_limit || 1.1);
      row.appendChild(mkEl("span", {
        textContent: `[${clsLbl} · <=${gLim.toFixed(2)}G] ${m.title} · ${m.pax_count} pax (${stationLabel(m.origin_station_id)} -> ${stationLabel(m.dest_station_id)}) · ${Number(m.fare_cr || 0).toFixed(0)} Cr gross${m.route_pace ? ` · ${m.route_pace} · ${fmtTime(Number(m.window_remaining_s || 0))} sim to scheduled arrival. ${m.window_reason}` : ""}`,
      }));
      const berthOk = Number(px.free_berths || 0) >= Number(m.pax_count || 1);
      const clsOk = shipCabinRank >= reqRank;
      const aBtn = mkEl("button", {
        className: "btn teal",
        type: "button",
        textContent: !clsOk ? (reqCls === "FIRST_CLASS" ? "NEED 1ST CLASS" : "NEED 2ND CLASS") : (!berthOk ? `NEED ${Number(m.pax_count || 1)} BERTHS` : "ACCEPT"),
      });
      aBtn.disabled = !berthOk || !clsOk;
      aBtn.addEventListener("click", () => sendPassengerAction({ action: "accept", manifest_id: m.manifest_id, expected_revision: m.revision }, "PASSENGER SERVICE ACCEPTED"));
      row.appendChild(aBtn);
      rows.push(row);
    }
    if (!rows.length) {
      svcEl.replaceChildren(mkEl("div", { textContent: "SCHEDULED SERVICES: Dock at a public hub to view local departures." }));
    } else {
      svcEl.replaceChildren(...rows);
    }
  }

  if (arrEl) {
    const arrs = Array.isArray(px.station_arrivals) ? px.station_arrivals : [];
    if (!arrs.length) {
      arrEl.replaceChildren();
    } else {
      arrEl.replaceChildren(
        mkEl("div", { textContent: `RECENT STATION ARRIVALS (${arrs.length}): ` + arrs.slice(-3).map((a) => `${a.title} (${a.pax_count} pax via ${a.ship_id})`).join(" · ") }),
      );
    }
  }
  renderActiveMissionCard();
}

async function sendFleetOpsAction(payload, label) {
  if (!activeShipId) return;
  const res = await api(`/api/v2/ships/${activeShipId}/fleet-ops/action`, {
    method: "POST",
    body: { ...payload, command_id: `web-fops-${payload.action || "act"}-${Date.now()}` },
  });
  if (res.status === 200 && res.data?.ok) {
    setStatusMsg(`${label || "FLEET OPS UPDATED"}`);
  } else {
    setStatusMsg(`${label || "FLEET OPS"} DENIED: ${prettyToken(res.data?.reason || res.data?.error || `HTTP ${res.status}`)}`, true);
  }
  await refreshAll({ forceState: true, includeSecondary: true });
}

if ($("puRefuelHe3Btn")) {
  $("puRefuelHe3Btn").addEventListener("click", () => sendFleetOpsAction({ action: "refuel_fusion_pellets", amount_kg: 4.0 }, "HE-3 PELLETS REFUELED"));
}
if ($("puDeconCrewBtn")) {
  $("puDeconCrewBtn").addEventListener("click", () => sendFleetOpsAction({ action: "decontaminate_crew" }, "CREW RADIATION TREATMENT"));
}
if ($("puTenderRefuelBtn")) {
  $("puTenderRefuelBtn").addEventListener("click", () => {
    const st = latestFleetOps?.tender_ready_station?.station_id || "";
    sendFleetOpsAction({ action: "tender_service", service: "refuel_main", station_id: st, amount_kg: 250.0 }, "ORBITAL TENDER REFUEL");
  });
}
if ($("puTenderOffloadBtn")) {
  $("puTenderOffloadBtn").addEventListener("click", () => {
    const st = latestFleetOps?.tender_ready_station?.station_id || "";
    sendFleetOpsAction({ action: "tender_service", service: "offload_cargo", station_id: st }, "ORBITAL TENDER OFFLOAD");
  });
}

function renderFleetOps() {
  const rdEl = $("puFleetOpsReadout");
  if (!rdEl) return;
  const fo = latestFleetOps;
  if (!fo || !fo.ok) {
    rdEl.textContent = "Syncing berth sizes, He-3 pellets, science surveys, racing & escorts...";
    return;
  }
  const pr = fo.propellant || {};
  const env = fo.environment || {};
  const cr = fo.crew_readiness || {};
  const tSt = fo.tender_ready_station;
  rdEl.textContent =
    `BERTH CLASS ${fo.hull_berth_size || "MEDIUM"} · LAB TIER ${Number(fo.science_lab_tier || 0)} · ` +
    `CREW ${Number(cr.active_crew || 1)}/${Number(cr.min_crew || 2)} (${prettyToken(cr.status || "FULL_COMPLEMENT")}) · ` +
    `HE-3 ${Number(pr.fusion_pellets_kg || 0).toFixed(2)}/${Number(pr.fusion_pellets_cap_kg || 12).toFixed(0)} kg · ` +
    `RAD ${Number(env.radiation_dose_msv || 0).toFixed(1)} mSv (${Number(env.ambient_radiation_msv_hr || 0).toFixed(2)}/h) · ` +
    `FATIGUE ${(Number(env.structural_fatigue || 0) * 100).toFixed(0)}%` +
    (tSt ? ` · TENDER READY @ ${stationLabel(tSt.station_id)} (${Number(tSt.distance_m || 0).toFixed(0)} m)` : "");
  if ($("puTenderRefuelBtn")) $("puTenderRefuelBtn").disabled = !tSt;
  if ($("puTenderOffloadBtn")) $("puTenderOffloadBtn").disabled = !tSt;

  const sciEl = $("puScienceList");
  if (sciEl) {
    const svs = Array.isArray(fo.surveys) ? fo.surveys : [];
    const labT = Number(fo.science_lab_tier || 0);
    if (!svs.length) {
      sciEl.replaceChildren(mkEl("div", { textContent: "No surveys available. Public sponsors wait for a fresh observation window before reposting." }));
    } else {
      sciEl.replaceChildren(...svs.slice(0, 5).map((sv) => {
        const row = mkEl("div", { style: "display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-bottom:4px;" });
        row.appendChild(mkEl("span", {
          textContent: `[SCIENCE · ${sv.status} · T${sv.required_lab_tier}] ${sv.title} -> ${stationLabel(sv.sponsor_station_id)} · +${Number(sv.bounty_cr || 0).toFixed(0)} Cr`,
        }));
        if (sv.status === "OFFERED") {
          const b = mkEl("button", { className: "btn teal", type: "button", disabled: labT < Number(sv.required_lab_tier || 0), textContent: labT < Number(sv.required_lab_tier || 0) ? `NEED LAB T${sv.required_lab_tier}` : "ACCEPT SURVEY" });
          b.addEventListener("click", () => sendFleetOpsAction({ action: "accept_survey", survey_id: sv.survey_id }, "SURVEY ACCEPTED"));
          row.appendChild(b);
        } else if (sv.status === "ACTIVE" && sv.assigned_ship_id === activeShipId) {
          if (sv.rendezvous_target_id) {
            const navB = mkEl("button", { className: "btn teal", type: "button", textContent: "FLY TO SITE" });
            navB.addEventListener("click", () => runShipRendezvous(sv.rendezvous_target_id, { advance: true }));
            row.appendChild(navB);
          }
          const b = mkEl("button", { className: "btn green", type: "button", textContent: "COLLECT SAMPLE" });
          b.addEventListener("click", () => sendFleetOpsAction({ action: "collect_sample", survey_id: sv.survey_id }, "SAMPLE COLLECTED"));
          row.appendChild(b);
        } else if (sv.status === "SAMPLED" && sv.assigned_ship_id === activeShipId) {
          const bt = mkEl("button", { className: "btn amber", type: "button", textContent: `TRANSMIT (${Number(sv.transmit_payout_cr || 0).toFixed(0)} Cr)` });
          bt.addEventListener("click", () => sendFleetOpsAction({ action: "transmit_data", survey_id: sv.survey_id }, "DATA TRANSMITTED"));
          const bd = mkEl("button", { className: "btn green", type: "button", textContent: `DELIVER (${Number(sv.bounty_cr || 0).toFixed(0)} Cr)` });
          bd.addEventListener("click", () => sendFleetOpsAction({ action: "deliver_sample", survey_id: sv.survey_id }, "SAMPLE DELIVERED"));
          row.appendChild(bt);
          row.appendChild(bd);
        }
        return row;
      }));
    }
  }

  const raceEl = $("puRacingList");
  if (raceEl) {
    const circs = Array.isArray(fo.circuits) ? fo.circuits : [];
    const ar = fo.active_race;
    const lb = Array.isArray(fo.race_leaderboard) ? fo.race_leaderboard : [];
    const rows = [];
    if (ar) {
      const rRow = mkEl("div", { style: "display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-bottom:4px;color:#62f5a8;" });
      rRow.appendChild(mkEl("span", { textContent: `[ACTIVE RACE] ${ar.circuit_id} · Gate ${ar.next_gate_index} · ${Number(ar.elapsed_s || 0).toFixed(1)}s · Peak ${Number(ar.peak_g || 0).toFixed(2)}G` }));
      if (ar.next_gate_target_id) {
        const flyG = mkEl("button", { className: "btn green", type: "button", textContent: "FLY TO NEXT GATE" });
        flyG.addEventListener("click", () => runShipRendezvous(ar.next_gate_target_id, { advance: true }));
        rRow.appendChild(flyG);
      }
      const ab = mkEl("button", { className: "btn danger", type: "button", textContent: "ABANDON RACE" });
      ab.addEventListener("click", () => sendFleetOpsAction({ action: "abandon_race", run_id: ar.run_id }, "RACE ABANDONED"));
      rRow.appendChild(ab);
      rows.push(rRow);
    }
    for (const c of circs.slice(0, 4)) {
      const entry = Number(c.entry_fee_cr || 0);
      const prizeNet = (payout) => `${(Number(payout || 0) - entry).toFixed(0)} Cr`;
      const row = mkEl("div", { style: "display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-bottom:4px;" });
      row.appendChild(mkEl("span", { textContent: `[RACE · ${prettyToken(c.race_class)}] ${c.title} · Entry ${entry.toFixed(0)} Cr · Prize less entry: gold ${prizeNet(c.gold_payout_cr)}, silver ${prizeNet(c.silver_payout_cr)}, bronze ${prizeNet(c.bronze_payout_cr)} before fuel and upkeep${c.purse_cooldown_s ? ` · ${fmtTime(c.purse_cooldown_s)} sim between paid finishes per captain or ship` : ""}` }));
      const eb = mkEl("button", { className: "btn teal", type: "button", disabled: Boolean(ar), textContent: "ENTER RACE" });
      eb.addEventListener("click", () => sendFleetOpsAction({ action: "enter_race", circuit_id: c.circuit_id }, "RACE ENTERED"));
      row.appendChild(eb);
      rows.push(row);
    }
    if (lb.length) {
      rows.push(mkEl("div", { style: "color:#9ab6d1;", textContent: "LEADERBOARD: " + lb.slice(0, 3).map((e) => `${e.ship_id} ${e.medal} ${Number(e.elapsed_s || 0).toFixed(1)}s`).join(" · ") }));
    }
    raceEl.replaceChildren(...rows);
  }

  const escEl = $("puEscortList");
  if (escEl) {
    const escs = Array.isArray(fo.escorts) ? fo.escorts : [];
    const rows = escs.slice(0, 5).map((e) => {
      const row = mkEl("div", { style: "display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-bottom:4px;" });
      row.appendChild(mkEl("span", { textContent: `[ESCORT · ${e.status}] ${e.title} (${e.convoy_ship_id} -> ${stationLabel(e.dest_station_id)}) · +${Number(e.reward_cr || 0).toFixed(0)} Cr` }));
      if (e.status === "OFFERED" && e.convoy_ship_id !== activeShipId) {
        const b = mkEl("button", { className: "btn green", type: "button", textContent: "ACCEPT ESCORT" });
        b.addEventListener("click", () => sendFleetOpsAction({ action: "accept_escort", escort_id: e.escort_id }, "ESCORT ACCEPTED"));
        row.appendChild(b);
      } else if (e.status === "ACTIVE" || e.status === "OFFERED") {
        if (e.status === "ACTIVE" && e.rendezvous_target_id) {
          const flyE = mkEl("button", { className: "btn teal", type: "button", textContent: "FLY TO CONVOY" });
          flyE.addEventListener("click", () => runShipRendezvous(e.rendezvous_target_id, { advance: true }));
          row.appendChild(flyE);
        }
        const b = mkEl("button", { className: "btn danger", type: "button", textContent: "CANCEL" });
        b.addEventListener("click", () => sendFleetOpsAction({ action: "cancel_escort", escort_id: e.escort_id }, "ESCORT CANCELLED"));
        row.appendChild(b);
      }
      return row;
    });
    const postBtn = mkEl("button", { className: "btn amber", type: "button", textContent: "POST ESCORT FOR MY SHIP (300 Cr -> CERES HIGH)" });
    postBtn.addEventListener("click", () => sendFleetOpsAction({ action: "post_escort", dest_station_id: "ceres_high_depot", reward_cr: 300.0 }, "ESCORT POSTED"));
    rows.push(postBtn);
    escEl.replaceChildren(...rows);
  }
  renderActiveMissionCard();
  drawCeresMap();
}

if ($("puLoadoutRefitForm")) {
  $("puLoadoutRefitForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!activeShipId) return;
    const lid = String($("puLoadoutSelect")?.value || "").trim().toLowerCase();
    if (!lid) return;
    const res = await api(`/api/v2/ships/${activeShipId}/drydock/refit`, {
      method: "POST",
      body: { loadout_id: lid, command_id: `web-ddrefit-${lid}-${Date.now()}` },
    });
    if (res.status === 200 && res.data?.ok) {
      setStatusMsg(`DRYDOCK REFIT: ${prettyToken(activeShipId).toUpperCase()} -> ${prettyToken(res.data.loadout_id).toUpperCase()} (-${Number(res.data.cost_cr || 0).toFixed(0)} Cr)`);
    } else {
      setStatusMsg(`DRYDOCK REFIT DENIED: ${res.data?.reason || res.data?.error || `HTTP ${res.status}`}`, true);
    }
    await refreshAll({ forceState: true });
  });
}

if ($("puShipyardBuyForm")) {
  $("puShipyardBuyForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!activeShipId) return;
    const hid = String($("puBuyHullSelect")?.value || "").trim().toLowerCase();
    const drv = String($("puBuyDriveSelect")?.value || "epstein_torch").trim();
    if (!hid) return;
    const res = await api(`/api/v2/ships/${activeShipId}/drydock/purchase-ship`, {
      method: "POST",
      body: { hull_id: hid, drive_profile: drv, command_id: `web-buyship-${hid}-${Date.now()}` },
    });
    if (res.status === 200 && res.data?.ok) {
      lastShipListSig = "";
      setStatusMsg(`SHIPYARD PURCHASED ${prettyToken(res.data.new_ship_id).toUpperCase()} (${prettyToken(res.data.hull_id)}) DOCKED @ ${stationLabel(res.data.station_id)} (${prettyToken(res.data.berth_id)}) · -${Number(res.data.cost_cr || 0).toFixed(0)} Cr!`);
      const shNow = await api("/api/v2/ships");
      if (shNow.status === 200 && Array.isArray(shNow.data?.ships)) {
        availableShips = shNow.data.ships;
        renderShipSelect();
      }
    } else {
      setStatusMsg(`SHIPYARD PURCHASE DENIED: ${res.data?.reason || res.data?.error || `HTTP ${res.status}`}`, true);
    }
    await refreshAll({ forceState: true, includeSecondary: true });
  });
}

async function requestStationService(service, amount) {
  if (!activeShipId) return;
  const res = await api(`/api/v2/ships/${activeShipId}/services`, { method: "POST", body: { service, amount_kg: amount } });
  if (res.status === 200) {
    if (service === "refuel_main" && res.data?.transferred_kg != null) {
      const xfer = Number(res.data.transferred_kg || 0);
      const cur = Number(res.data.ship_main_fuel_kg || 0);
      const cap = Number(res.data.ship_main_fuel_cap_kg || 0);
      setStatusMsg(
        xfer <= 0.01
          ? `MAIN TANK ALREADY FULL (${cur.toFixed(0)} / ${cap.toFixed(0)} kg)`
          : `REFUELED +${xfer.toFixed(1)} kg MAIN PROPELLANT · ${(Number(res.data.cost_minor || 0) / 100).toFixed(2)} Cr (TANK ${cur.toFixed(0)} / ${cap.toFixed(0)} kg)`
      );
    } else if (service === "rearm_weapons") {
      setStatusMsg(
        res.data?.already_armed
          ? "WEAPONS MAGAZINES ALREADY FULL"
          : `REARMED MAGAZINES (RAIL ${res.data?.railgun_ammo ?? 0} · TORP ${res.data?.torpedo_ammo ?? 0} · CM ${res.data?.cm_ammo ?? 0} · PDC ${res.data?.pd_ammo ?? 0})`
      );
    } else if (service === "repair_hull") {
      const sr = Array.isArray(res.data?.subsystems_repaired) ? res.data.subsystems_repaired.length : 0;
      setStatusMsg(`HULL ${(Number(res.data?.hull_integrity ?? 1) * 100).toFixed(0)}% REPAIRED${sr ? ` · ${sr} SUBSYSTEMS RESTORED` : ""}`);
    } else {
      setStatusMsg(`Service completed: ${prettyToken(service)}.`);
    }
  } else if (res.status === 0) {
    setStatusMsg("Result unknown. Check receipts.", true);
  } else {
    setStatusMsg(`Service unavailable · ${prettyToken(res.data.reason || res.data.error || String(res.status))}`, true);
  }
  await refreshAll({ forceState: true });
}

for (const [id, service, amount] of [
  ["puRefuelBtn", "refuel_main", 150],
  ["puRefuelFullBtn", "refuel_main", 10000],
  ["puRcsBtn", "refuel_rcs", 30],
  ["puRepairBtn", "repair_hull", 0],
  ["puRearmBtn", "rearm_weapons", 0],
]) {
  const btn = $(id);
  if (!btn) continue;
  btn.addEventListener("click", () => requestStationService(service, amount));
}

async function submitTradeAction(action, extra = {}) {
  if (!activeShipId) return;
  const cmdId = `web-trade-${action}-${Date.now()}`;
  const res = await api(`/api/v2/ships/${activeShipId}/trade`, {
    method: "POST",
    body: { action, command_id: cmdId, ...extra },
  });
  if (res.status === 200) {
    setStatusMsg(`Trade action accepted: ${prettyToken(action)}.`);
  } else if (res.status === 0) {
    setStatusMsg("Result unknown. Check receipts.", true);
  } else {
    setStatusMsg(`Trade unavailable · ${prettyToken(res.data.reason || res.data.error || String(res.status))}`, true);
  }
  await refreshAll({ forceState: true });
}

$("puFreightCoaching")?.addEventListener("change", () => {
  freightCoachingManualOverride = true;
  renderTradeSummary();
});
$("puCareerProfileSelect")?.addEventListener("change", async () => {
  const sel = $("puCareerProfileSelect");
  if (!sel) return;
  const prof = String(sel.value || "STANDARD").toUpperCase();
  const res = await api("/api/v2/admin/career-profile", { method: "POST", body: { profile: prof }, useAdmin: true });
  if (res.status === 200 && res.data?.career_profile) {
    if (latestUniverse) latestUniverse.career_profile = res.data.career_profile;
    freightCoachingManualOverride = false;
    refreshAdminCapPill();
    renderTradeSummary();
    setStatusMsg(`CAREER PROFILE SET TO ${res.data.career_profile.profile_id}`);
  } else {
    setStatusMsg(`CAREER PROFILE ERROR: ${res.data?.reason || res.data?.error || res.status}`, true);
    refreshAdminCapPill();
  }
});

if ($("puContractScopeLocalBtn")) {
  $("puContractScopeLocalBtn").addEventListener("click", () => {
    setContractScope("local");
    renderTradeSummary();
  });
}
if ($("puContractScopeAllBtn")) {
  $("puContractScopeAllBtn").addEventListener("click", () => {
    setContractScope("all");
    renderTradeSummary();
  });
}
if ($("puPayAmnestyBtn")) {
  $("puPayAmnestyBtn").addEventListener("click", () => runGuardedBtn($("puPayAmnestyBtn"), async () => {
    const fid = $("puPayAmnestyBtn")?.dataset.factionId || "ceres_combine";
    const res = await api(`/api/v2/factions/${encodeURIComponent(fid)}/amnesty`, {
      method: "POST",
      body: {},
    });
    if (res.status === 200 && res.data?.ok) {
      setStatusMsg(`Amnesty settled (${Number(res.data.paid_cr || 0).toFixed(0)} Cr) — ${res.data.faction_name || fid} port access restored.`);
      await refreshAll({ forceState: true, includeSecondary: true });
    } else {
      setStatusMsg(`Amnesty denied: ${res.data?.reason || res.status}`, true);
    }
  }));
}
if ($("puPayoffDismissBtn")) {
  $("puPayoffDismissBtn").addEventListener("click", () => runGuardedBtn($("puPayoffDismissBtn"), async () => {
    const cid = $("puPayoffCard")?.dataset.cardId || "";
    if ($("puPayoffCard")) $("puPayoffCard").hidden = true;
    if (!activeShipId || !cid) return;
    const res = await api(`/api/v2/ships/${encodeURIComponent(activeShipId)}/atmosphere/ack`, {
      method: "POST",
      body: { card_id: cid },
    });
    if (res.status === 200 && latestAtmosphere) {
      latestAtmosphere.latest_payoff = null;
      latestAtmosphere.payoff_cards = (latestAtmosphere.payoff_cards || []).filter((c) => c.card_id !== cid);
    }
  }));
}
if ($("puOpenerSkipBtn")) {
  $("puOpenerSkipBtn").addEventListener("click", () => runGuardedBtn($("puOpenerSkipBtn"), async () => {
    if (!activeShipId) return;
    const res = await api("/api/v2/career-opener/action", {
      method: "POST",
      body: { action: "dismiss", ship_id: activeShipId },
    });
    if (res.status === 200 && res.data?.ok) {
      latestCareerOpener = res.data;
      lastCareerOpenerSig = "";
      renderCareerOpener();
      setStatusMsg("Career opener hidden — resume anytime from ⚙ MENU.");
    }
  }));
}
if ($("puResumeOpenerBtn")) {
  $("puResumeOpenerBtn").addEventListener("click", () => runGuardedBtn($("puResumeOpenerBtn"), async () => {
    if (!activeShipId) return;
    const res = await api("/api/v2/career-opener/action", {
      method: "POST",
      body: { action: "resume", ship_id: activeShipId },
    });
    if (res.status === 200 && res.data?.ok) {
      latestCareerOpener = res.data;
      lastCareerOpenerSig = "";
      renderCareerOpener();
    }
  }));
}
if ($("puOpenerActionBtn")) {
  $("puOpenerActionBtn").addEventListener("click", () => runGuardedBtn($("puOpenerActionBtn"), async () => {
    const act = $("puOpenerActionBtn")?.dataset.openerAction || "plot_first_hop";
    const dockSt = latestState?.orbital_state?.docked_station_id || "";
    if (act === "claim_bonus") {
      if (!activeShipId) return;
      const res = await api("/api/v2/career-opener/action", {
        method: "POST",
        body: { action: "claim_bonus", ship_id: activeShipId },
      });
      if (res.status === 200 && res.data?.ok) {
        latestCareerOpener = res.data;
        lastCareerOpenerSig = "";
        renderCareerOpener();
        setStatusMsg(`Career opener complete! +${Number(res.data.paid_cr || 0).toFixed(0)} Cr, +${res.data.standing_pts || 0} Ceres Combine standing.`);
        await refreshAll({ forceState: true, includeSecondary: true });
      } else {
        setStatusMsg(`Opener bonus blocked: ${res.data?.detail || res.data?.reason || res.status}`, true);
      }
      return;
    }
    const guide = latestCareerOpener?.career_guide;
    if (guide?.message && ["plot_first_hop", "plot_flip_burn"].includes(act)) {
      $("puActiveMissionCard")?.scrollIntoView({behavior: "smooth", block: "nearest"});
      const next = $("puCeresCareerActions")?.querySelector("button") || $("puMissionPrimaryBtn");
      next?.focus({preventScroll: true});
      return;
    }
    if (act === "plot_first_hop" || act === "plot_flip_burn") {
      const targetSt = dockSt === "ceres_high_depot" ? "ceres_low_depot" : "ceres_high_depot";
      plotCourseToStation(targetSt, "berth_alpha", `Course set to ${stationLabel(targetSt)} for your first flip-and-burn.`);
      return;
    }
    if (act === "browse_jobs") {
      setContractScope("local");
      renderTradeSummary();
      $("puTradeBox")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
      return;
    }
    if (act === "refuel_ship") {
      if (!dockSt) {
        setStatusMsg("Dock at any station berth first to refuel main propellant.", true);
        return;
      }
      if (guide?.outcome?.paid_cr) {
        const topUp = $("puCeresCareerActions")?.querySelector("[data-career-offer='refuel']");
        if (topUp) {
          topUp.scrollIntoView({behavior: "smooth", block: "nearest"});
          topUp.focus({preventScroll: true});
        } else {
          applyPuDeckFilter("industry");
          $("puStationStock")?.scrollIntoView({behavior: "smooth", block: "nearest"});
        }
        return;
      }
      await requestStationService("refuel_main", 10000);
      return;
    }
    if (act === "open_mining") {
      const det = $("puMiningDetails");
      if (det) { det.open = true; det.scrollIntoView({ behavior: "smooth", block: "nearest" }); }
    }
  }));
}
if ($("puMissionPrimaryBtn")) {
  $("puMissionPrimaryBtn").addEventListener("click", async () => {
    const btn = $("puMissionPrimaryBtn");
    const action = btn.dataset.missionAction || "browse_jobs";
    const cid = btn.dataset.contractId || "";
    if (action === "browse_jobs") {
      setContractScope("local");
      renderTradeSummary();
      const box = $("puTradeBox");
      if (box) box.scrollIntoView({ behavior: "smooth", block: "nearest" });
      if ($("puContractSelect")) $("puContractSelect").focus({ preventScroll: true });
      return;
    }
    if (action === "open_story") {
      const det = $("puStoryArcsDetails");
      if (det) { det.open = true; det.scrollIntoView({ behavior: "smooth", block: "nearest" }); }
      return;
    }
    if (action === "pax_board" || action === "pax_disembark") {
      const mid = btn.dataset.manifestId || "";
      const mrev = Number(btn.dataset.manifestRev || 0);
      if (mid) {
        const pAct = action === "pax_board" ? "board" : "disembark";
        const pLbl = action === "pax_board" ? "PASSENGERS BOARDED" : "PASSENGERS DISEMBARKED";
        await sendPassengerAction({ action: pAct, manifest_id: mid, expected_revision: mrev }, pLbl);
      }
      return;
    }
    if (action === "pax_plot") {
      const destSid = btn.dataset.destSid || "";
      if (destSid) {
        plotCourseToStation(destSid, "", `Course set for passenger transfer: ${stationLabel(destSid)}.`);
      }
      return;
    }
    if (action === "phase_b_rendezvous") {
      const rvTarget = btn.dataset.rendezvousTarget || "";
      if (rvTarget) {
        await runShipRendezvous(rvTarget, { advance: true });
      }
      return;
    }
    if (action === "phase_b_action") {
      const pbAct = btn.dataset.phaseBAction || "";
      const pbId = btn.dataset.phaseBId || "";
      if (pbAct && pbId) {
        await sendFleetOpsAction({ action: pbAct, survey_id: pbId }, prettyToken(pbAct).toUpperCase());
      }
      return;
    }
    if (action === "claim_story" && cid) {
      const res = await api(`/api/v2/story-arcs/${encodeURIComponent(cid)}/claim`, {
        method: "POST",
        body: { ship_id: activeShipId },
      });
      if (res.status === 200 && res.data?.ok) {
        latestStoryArcs = res.data;
        lastStoryArcsSig = "";
        setStatusMsg(`Chapter claimed! +${Number(res.data.paid_cr || 0).toFixed(0)} Cr.`);
        await refreshAll({ forceState: true, includeSecondary: true });
      } else {
        setStatusMsg(`Claim blocked: ${res.data?.detail || res.data?.reason || res.status}`, true);
      }
      return;
    }
    const selCtr = latestContracts.find((c) => c.contract_id === cid);
    if (!selCtr) return;
    const rt = selCtr.card?.route || {};
    if (action === "load") {
      await submitTradeAction("load_contract", { contract_id: cid });
    } else if (action === "deliver") {
      await submitTradeAction("deliver_contract", { contract_id: cid });
    } else if (action === "plot_pickup") {
      plotCourseToStation(selCtr.source_station_id, rt.source_berth_id, `Course set to pickup: ${stationLabel(selCtr.source_station_id)}.`);
    } else if (action === "plot_dropoff") {
      plotCourseToStation(selCtr.dest_station_id, rt.dest_berth_id, `Course set to dropoff: ${stationLabel(selCtr.dest_station_id)}.`);
    }
  });
}
if ($("puMissionCancelBtn")) {
  $("puMissionCancelBtn").addEventListener("click", async () => {
    const cid = $("puMissionCancelBtn").dataset.contractId || "";
    if (!activeShipId || !cid) return;
    const res = await api(`/api/v2/contracts/${encodeURIComponent(cid)}/cancel`, {
      method: "POST",
      body: { ship_id: activeShipId, command_id: `web-mission-can-${cid}-${Date.now()}` },
    });
    setStatusMsg(
      res.status === 200 ? `JOB ${cid} CANCELLED` : `CANCEL DENIED: ${res.data.reason || res.data.error || res.status}`,
      res.status !== 200
    );
    await refreshAll({ forceState: true });
  });
}
if ($("puMissionViewCrisisBtn")) {
  $("puMissionViewCrisisBtn").addEventListener("click", () => {
    const det = $("puCrisesDetails");
    if (det) {
      det.open = true;
      det.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  });
}
if ($("puContractSelect")) {
  $("puContractSelect").addEventListener("change", () => renderTradeSummary());
}
if ($("puCommSelect")) {
  $("puCommSelect").addEventListener("change", () => renderTradeSummary());
}
if ($("puStandingSelect")) {
  $("puStandingSelect").addEventListener("change", () => renderTradeSummary());
}
if ($("puStandingEnrollBtn")) {
  $("puStandingEnrollBtn").addEventListener("click", async () => {
    const sid = $("puStandingSelect")?.value;
    if (!activeShipId || !sid) return;
    const res = await api(`/api/v2/standing-contracts/${encodeURIComponent(sid)}/enroll`, {
      method: "POST",
      body: { ship_id: activeShipId, command_id: `web-std-enroll-${sid}-${Date.now()}` },
    });
    if (res.status === 200 && res.data?.ok) {
      const issuedCid = res.data?.contract?.contract_id || "";
      setStatusMsg(`STANDING CONTRACT ENROLLED: ${res.data?.series?.title || sid} (Run 1/${res.data?.series?.total_runs || 3} issued)`);
      await refreshAll({ forceState: true });
      if (issuedCid && $("puContractSelect") && latestContracts.some((c) => c.contract_id === issuedCid)) {
        if (!Array.from($("puContractSelect").options).some((o) => o.value === issuedCid)) {
          setContractScope("all");
          renderTradeSummary();
        }
        $("puContractSelect").value = issuedCid;
        renderTradeSummary();
      }
    } else {
      setStatusMsg(`STANDING ENROLL DENIED: ${res.data?.reason || res.data?.error || res.status}`, true);
      await refreshAll({ forceState: true });
    }
  });
}
if ($("puCtrPlotRouteBtn")) {
  $("puCtrPlotRouteBtn").addEventListener("click", () => {
    const cid = $("puContractSelect")?.value;
    const selCtr = latestContracts.find((c) => c.contract_id === cid);
    if (!selCtr) return;
    const dockSt = latestState?.orbital_state?.docked_station_id || "";
    const loadedKg = Number(selCtr.loaded_kg || 0);
    const qtyKg = Number(selCtr.mass_kg ?? selCtr.quantity_kg ?? 0);
    const rt = selCtr.card?.route || {};
    const needPickup = loadedKg < qtyKg - 1e-6 && dockSt !== selCtr.source_station_id;
    const targetSid = needPickup ? selCtr.source_station_id : selCtr.dest_station_id;
    const targetBid = needPickup ? (rt.source_berth_id || "") : (rt.dest_berth_id || "");
    plotCourseToStation(targetSid, targetBid, `Navigation set to ${stationLabel(targetSid)} (${prettyToken(targetBid || "berth_alpha")}) from job ${cid}.`);
  });
}
async function acceptFreightContract(cid) {
  if (!activeShipId || !cid || acceptingFreight) return;
  acceptingFreight = true;
  renderTradeSummary();
  try {
    const res = await api(`/api/v2/contracts/${encodeURIComponent(cid)}/accept`, {
      method: "POST",
      body: { ship_id: activeShipId, command_id: `web-ctr-acc-${cid}-${Date.now()}` },
    });
    setStatusMsg(
      res.status === 200 ? `CONTRACT ${cid} ACCEPTED` : `CONTRACT DENIED: ${res.data.reason || res.data.error || res.status}`,
      res.status !== 200
    );
    await refreshAll({ forceState: true });
  } finally {
    acceptingFreight = false;
    renderTradeSummary();
  }
}

$("puMissionReturnBtn")?.addEventListener("click", (event) => {
  return acceptFreightContract(event.currentTarget.dataset.contractId);
});
$("puCtrAcceptBtn")?.addEventListener("click", () => {
  return acceptFreightContract($("puContractSelect")?.value);
});
if ($("puCtrCancelBtn")) {
  $("puCtrCancelBtn").addEventListener("click", async () => {
    const cid = $("puContractSelect")?.value;
    if (!activeShipId || !cid) return;
    const res = await api(`/api/v2/contracts/${encodeURIComponent(cid)}/cancel`, {
      method: "POST",
      body: { ship_id: activeShipId, command_id: `web-ctr-can-${cid}-${Date.now()}` },
    });
    setStatusMsg(
      res.status === 200 ? `CONTRACT ${cid} CANCELLED` : `CANCEL DENIED: ${res.data.reason || res.data.error || res.status}`,
      res.status !== 200
    );
    await refreshAll({ forceState: true });
  });
}
if ($("puCtrLoadBtn")) {
  $("puCtrLoadBtn").addEventListener("click", async () => {
    const cid = $("puContractSelect")?.value;
    if (cid) await submitTradeAction("load_contract", { contract_id: cid });
  });
}
if ($("puCtrDeliverBtn")) {
  $("puCtrDeliverBtn").addEventListener("click", async () => {
    const cid = $("puContractSelect")?.value;
    if (cid) await submitTradeAction("deliver_contract", { contract_id: cid });
  });
}
if ($("puSpotBuyBtn")) {
  $("puSpotBuyBtn").addEventListener("click", async () => {
    const cid = $("puCommSelect")?.value || "water_ice_kg";
    const amt = Number($("puSpotAmtInput")?.value || 50);
    await submitTradeAction("buy", { commodity_id: cid, amount_kg: amt });
  });
}
if ($("puSpotSellBtn")) {
  $("puSpotSellBtn").addEventListener("click", async () => {
    const cid = $("puCommSelect")?.value || "water_ice_kg";
    const amt = Number($("puSpotAmtInput")?.value || 50);
    await submitTradeAction("sell", { commodity_id: cid, amount_kg: amt });
  });
}
if ($("puXferStopBtn")) {
  $("puXferStopBtn").addEventListener("click", async () => submitTradeAction("cancel_transfer"));
}

// Live Bridge Seat, Arm, Proximity Assists & Hard Cut (WS v4 first, REST fallback)
$("puClaimHelmBtn").addEventListener("click", async () => {
  if (!activeShipId) return;
  const res = await sendShipCommand({ type: "claim", seat: "helm" });
  setStatusMsg(`CLAIM HELM (${res.transport || "http"}): ${res.data.status || res.data.error || res.status}`, res.status !== 200);
  await refreshAll({ forceState: true });
});

$("puReleaseHelmBtn").addEventListener("click", async () => {
  if (!activeShipId) return;
  const res = await sendShipCommand({ type: "release", seat: "helm" });
  setStatusMsg(`RELEASE HELM (${res.transport || "http"}): ${res.data.status || res.data.error || res.status}`, res.status !== 200);
  await refreshAll({ forceState: true });
});

for (const [btnId, label, cmdFn] of [
  ["puUndockBtn", "UNDOCK", () => ({ type: "undock" })],
  ["puArmHelmBtn", "ARM HELM", () => ({ type: "arm", throttle: 0, translation: [0, 0, 0], rate: [0, 0, 0] })],
  ["puAssistKillBtn", "KILL VEL", () => ({ type: "assist", mode: "KILL_VELOCITY" })],
  ["puAssistAlignBtn", "ALIGN TARGET", () => {
    const tid = String($("puCombatTargetSelect")?.value || "").trim();
    return tid ? { type: "assist", mode: "ALIGN_TARGET", target_id: tid } : { type: "assist", mode: "ALIGN_TARGET" };
  }],
  ["puAssistHardFlipBtn", "HARD FLIP & BURN", () => ({ type: "assist", mode: "HARD_FLIP_BURN" })],
  ["puAssistHardFlipArmBtn", "ARM HARD FLIP (3s)", () => ({ type: "assist", mode: "HARD_FLIP_BURN", countdown_s: 3.0 })],
  ["puAssistDockBtn", "DOCK ALIGN", () => ({ type: "assist", mode: "DOCK_ALIGN" })],
  ["puDockLatchBtn", "DOCK LATCH", () => ({ type: "dock" })],
  ["puAssistAbortBtn", "ABORT ASSIST", () => ({ type: "abort_assist" })],
  ["puBridgeCutBtn", "HARD CUT", () => ({ type: "cut" })],
  ["puSensorPingBtn", "LIDAR PING", () => ({ type: "sensor_ping" })],
  ["puFireRailBtn", "FIRE RAILGUN", () => {
    const tid = String($("puCombatTargetSelect")?.value || "").trim();
    return tid ? { type: "fire", target_id: tid } : { type: "fire" };
  }],
  ["puFireTorpBtn", "LAUNCH TORPEDO", () => {
    const tid = String($("puCombatTargetSelect")?.value || "").trim();
    return tid ? { type: "launch_ordnance", ordnance_kind: "auto", target_id: tid } : { type: "launch_ordnance", ordnance_kind: "auto" };
  }],
  ["puLaunchCmBtn", "LAUNCH CHAFF", () => ({ type: "launch_countermeasure" })],
  ["puSalvageWreckBtn", "SALVAGE WRECK", () => ({ type: "salvage_wreck" })],
]) {
  const el = $(btnId);
  if (el) {
    el.addEventListener("click", async () => {
      if (!activeShipId) return;
      const res = await sendShipCommand(cmdFn());
      const ok = res.status === 200 && res.data?.status === "accepted";
      const detail = res.data?.reason || res.data?.error || res.data?.status || res.status;
      setStatusMsg(`${label} (${res.transport || "http"}): ${ok ? detail : `DENIED (${detail})`}`, !ok);
      await refreshAll({ forceState: true });
    });
  }
}

if ($("puCombatLockBtn")) {
  $("puCombatLockBtn").addEventListener("click", async () => {
    if (!activeShipId) return;
    const tid = String($("puCombatTargetSelect")?.value || "").trim();
    if (!tid) {
      setStatusMsg("Select a contact, bounty, wreck, or crisis target to lock.", true);
      return;
    }
    const res = await sendShipCommand({ type: "select_target", target_id: tid });
    const ok = res.status === 200 && res.data?.status === "accepted";
    setStatusMsg(ok ? `TARGET LOCKED: ${tid}` : `TARGET LOCK DENIED: ${res.data?.reason || res.data?.error || res.status}`, !ok);
    await refreshAll({ forceState: true });
  });
}

if ($("puPdcModeSelect")) {
  $("puPdcModeSelect").addEventListener("change", async (e) => {
    if (!activeShipId) return;
    const mode = String(e.target.value || "HOLD").toUpperCase();
    const res = await sendShipCommand({ type: "set_pdc_mode", mode });
    const ok = res.status === 200 && res.data?.status === "accepted";
    const detail = res.data?.pdc_mode || res.data?.reason || res.data?.error || res.status;
    setStatusMsg(`PDC MODE (${res.transport || "http"}): ${ok ? detail : `DENIED (${detail})`}`, !ok);
    await refreshAll({ forceState: true });
  });
}

if ($("puBountySelect")) {
  $("puBountySelect").addEventListener("change", () => renderBridgeControls());
}
if ($("puBountyAcceptBtn")) {
  $("puBountyAcceptBtn").addEventListener("click", async () => {
    const bid = $("puBountySelect")?.value;
    if (!activeShipId || !bid) return;
    const res = await api(`/api/v2/bounties/${encodeURIComponent(bid)}/accept`, {
      method: "POST",
      body: { ship_id: activeShipId, command_id: `web-bty-acc-${bid}-${Date.now()}` },
    });
    const ok = res.status === 200 && res.data?.ok;
    setStatusMsg(ok ? `BOUNTY ACCEPTED: ${res.data?.bounty?.title || bid} — Use LIDAR PING [SHF+P] to hunt target!` : `BOUNTY DENIED: ${res.data?.reason || res.data?.error || res.status}`, !ok);
    await refreshAll({ forceState: true });
  });
}
if ($("puBountyCancelBtn")) {
  $("puBountyCancelBtn").addEventListener("click", async () => {
    const bid = $("puBountySelect")?.value;
    if (!bid) return;
    const res = await api(`/api/v2/bounties/${encodeURIComponent(bid)}/cancel`, {
      method: "POST",
      body: { command_id: `web-bty-can-${bid}-${Date.now()}` },
    });
    const ok = res.status === 200 && res.data?.ok;
    setStatusMsg(ok ? `BOUNTY CANCELLED & ESCROW REFUNDED: ${bid}` : `BOUNTY CANCEL DENIED: ${res.data?.reason || res.data?.error || res.status}`, !ok);
    await refreshAll({ forceState: true });
  });
}
if ($("puCommissionBtn")) {
  $("puCommissionBtn").addEventListener("click", async () => {
    if (!activeShipId) return;
    const res = await api(`/api/v2/ships/${activeShipId}/commission-replacement`, { method: "POST", body: {} });
    const ok = res.status === 200 && res.data?.ok;
    if (ok && res.data?.new_ship_id) {
      activeShipId = String(res.data.new_ship_id);
      setStatusMsg(`COMMISSIONED REPLACEMENT HULL: ${activeShipId} (docked at ${res.data.station_id})`);
    } else {
      setStatusMsg(`COMMISSION DENIED: ${res.data?.reason || res.data?.error || res.status}`, true);
    }
    await refreshAll({ forceState: true });
  });
}

async function runPuSeatAction(type, action, params, label) {
  if (!activeShipId) return;
  const res = await sendShipCommand({ type, action, params });
  const ok = res.status === 200 && res.data?.status === "accepted";
  const detail = res.data?.reason || res.data?.error || res.data?.status || res.status;
  setStatusMsg(`${label} (${res.transport || "http"}): ${ok ? detail : `DENIED (${detail})`}`, !ok);
  await refreshAll({ forceState: true });
}

if ($("puClaimEngBtn")) {
  $("puClaimEngBtn").addEventListener("click", async () => {
    const held = $("puClaimEngBtn").getAttribute("aria-pressed") === "true";
    const res = await sendShipCommand({ type: held ? "release" : "claim", seat: "engineering" });
    const ok = res.status === 200 && res.data?.status === "accepted";
    setStatusMsg(`ENGINEERING SEAT: ${ok ? (held ? "RELEASED" : "CLAIMED") : `DENIED (${res.data?.reason || res.data?.error || res.status})`}`, !ok);
    await refreshAll({ forceState: true });
  });
}
if ($("puClaimOpsBtn")) {
  $("puClaimOpsBtn").addEventListener("click", async () => {
    const held = $("puClaimOpsBtn").getAttribute("aria-pressed") === "true";
    const res = await sendShipCommand({ type: held ? "release" : "claim", seat: "ops" });
    const ok = res.status === 200 && res.data?.status === "accepted";
    setStatusMsg(`OPS SEAT: ${ok ? (held ? "RELEASED" : "CLAIMED") : `DENIED (${res.data?.reason || res.data?.error || res.status})`}`, !ok);
    await refreshAll({ forceState: true });
  });
}
if ($("puRadiatorToggleBtn")) {
  $("puRadiatorToggleBtn").addEventListener("click", async () => {
    const curExt = $("puRadiatorToggleBtn").getAttribute("aria-pressed") === "true";
    await runPuSeatAction("engineering", "radiator_deploy", { deployed: !curExt }, "RADIATORS");
  });
}
if ($("puJuiceBtn")) {
  $("puJuiceBtn").addEventListener("click", async () => {
    await runPuSeatAction("engineering", "inject_juice", {}, "G-JUICE");
  });
}
if ($("puJammerToggleBtn")) {
  $("puJammerToggleBtn").addEventListener("click", async () => {
    const curOn = $("puJammerToggleBtn").getAttribute("aria-pressed") === "true";
    await runPuSeatAction("ops", "set_jammer", { enabled: !curOn }, "EW JAMMER");
  });
}
if ($("puTargetSubsysSelect")) {
  $("puTargetSubsysSelect").addEventListener("change", async (e) => {
    const sub = String(e.target.value || "auto").toLowerCase();
    await runPuSeatAction("ops", "target_subsystem", { subsystem: sub }, "CALLED SHOT");
  });
}
if ($("puFieldPatchBtn")) {
  $("puFieldPatchBtn").addEventListener("click", async () => {
    const tgt = String($("puPatchSubsysSelect")?.value || "drive_a").toLowerCase();
    await runPuSeatAction("engineering", "field_patch", { target: tgt }, `FIELD PATCH ${tgt.toUpperCase()}`);
  });
}
if ($("puDeckDcGrid")) {
  $("puDeckDcGrid").addEventListener("click", async (e) => {
    const btn = e.target.closest("button[data-deck-action]");
    if (!btn) return;
    const act = btn.dataset.deckAction;
    const deckId = btn.dataset.deckId || "";
    const val = btn.dataset.deckVal === "1";
    if (act === "hatch_seal") {
      await runPuSeatAction("engineering", "hatch_seal", { target: deckId, sealed: val }, `HATCH ${deckId.toUpperCase()}`);
    } else if (act === "vent_comp") {
      await runPuSeatAction("engineering", "vent_comp", { target: deckId, vent: val }, `DECK ${deckId.toUpperCase()}`);
    } else if (act === "dc_send") {
      await runPuSeatAction("engineering", "dc_send", { target: deckId }, `DC TEAM ${deckId.toUpperCase()}`);
    }
  });
}

function appendShipOsLog(text, color = "#8de4dd") {
  const log = $("puShipOsLog");
  if (!log) return;
  log.append(mkEl("div", { style: `color:${color};`, textContent: String(text || "") }));
  while (log.children.length > 48) log.removeChild(log.firstChild);
  log.scrollTop = log.scrollHeight;
}

async function runPuShipOsLine(rawLine) {
  const line = String(rawLine || "").trim();
  if (!activeShipId || !line) return;
  appendShipOsLog(`> ${line}`, "#f2ecdf");
  const res = await api(`/api/v2/ships/${activeShipId}/shipos`, {
    method: "POST",
    body: { line, command_id: `web-sos-${Date.now()}`, session: webShipSession() },
  });
  const ok = res.status === 200 && Boolean(res.data?.ok);
  const lines = Array.isArray(res.data?.lines) ? res.data.lines : [res.data?.reason || res.data?.error || `HTTP ${res.status}`];
  for (const ln of lines) {
    appendShipOsLog(ln, ok ? "#8de4dd" : "#fd826b");
  }
  if (res.data?.message?.id && $("puShipOsLog")) {
    const curMax = Number($("puShipOsLog").dataset.lastChatId || "0");
    $("puShipOsLog").dataset.lastChatId = String(Math.max(curMax, Number(res.data.message.id)));
  }
  setStatusMsg(`SHIPOS: ${ok ? lines[0] : `DENIED (${res.data?.reason || res.data?.error || res.status})`}`, !ok);
  await refreshAll({ forceState: true });
}

if ($("puShipOsForm")) {
  $("puShipOsForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const inp = $("puShipOsInput");
    if (!inp) return;
    const val = inp.value;
    inp.value = "";
    await runPuShipOsLine(val);
  });
}
document.querySelectorAll("[data-shipos-cmd]").forEach((btn) => {
  btn.addEventListener("click", async () => {
    const det = $("puShipOsDetails");
    if (det) det.open = true;
    await runPuShipOsLine(btn.dataset.shiposCmd || "");
  });
});

if ($("puClaimCmdBtn")) {
  $("puClaimCmdBtn").addEventListener("click", async () => {
    const held = $("puClaimCmdBtn").getAttribute("aria-pressed") === "true";
    const res = await sendShipCommand({ type: held ? "release" : "claim", seat: "command" });
    const ok = res.status === 200 && res.data?.status === "accepted";
    setStatusMsg(`COMMAND SEAT: ${ok ? (held ? "RELEASED" : "CLAIMED") : `DENIED (${res.data?.reason || res.data?.error || res.status})`}`, !ok);
    await refreshAll({ forceState: true });
  });
}
document.querySelectorAll("[data-cmd-cond]").forEach((btn) => {
  btn.addEventListener("click", async () => {
    const cond = String(btn.dataset.cmdCond || "GREEN").toUpperCase();
    await runPuSeatAction("command", "battle_stations", { condition: cond }, `CONDITION ${cond}`);
  });
});
if ($("puDcPrioritySelect")) {
  $("puDcPrioritySelect").addEventListener("change", async (e) => {
    const dk = String(e.target.value || "auto").toLowerCase();
    await runPuSeatAction("command", "dc_priority", { deck: dk === "auto" ? null : dk }, `DC PRIO ${dk.toUpperCase()}`);
  });
}
if ($("puIffSelect")) {
  $("puIffSelect").addEventListener("change", async (e) => {
    const mode = String(e.target.value || "COALITION").toUpperCase();
    await runPuSeatAction("command", "set_iff", { mode }, `IFF ${mode}`);
  });
}
for (const [seatKey, btnId, docId, lbl] of [
  ["engineering", "puWoEngBtn", "puWoEngDocSelect", "ENG WATCH"],
  ["ops", "puWoOpsBtn", "puWoOpsDocSelect", "OPS WATCH"],
]) {
  if ($(btnId)) {
    $(btnId).addEventListener("click", async () => {
      const curOn = $(btnId).getAttribute("aria-pressed") === "true";
      const doc = String($(docId)?.value || "CONSERVATIVE").toUpperCase();
      await runPuSeatAction("command", "watch_officer", { seat: seatKey, enabled: !curOn, doctrine: doc }, `${lbl} ${!curOn ? "ON" : "OFF"}`);
    });
  }
  if ($(docId)) {
    $(docId).addEventListener("change", async (e) => {
      const curOn = $(btnId)?.getAttribute("aria-pressed") === "true";
      const doc = String(e.target.value || "CONSERVATIVE").toUpperCase();
      await runPuSeatAction("command", "watch_officer", { seat: seatKey, enabled: curOn, doctrine: doc }, `${lbl} ${doc}`);
    });
  }
}

if ($("puLaunchProbeBtn")) {
  $("puLaunchProbeBtn").addEventListener("click", async () => {
    await runPuSeatAction("ops", "launch_probe", {}, "LAUNCH RECON PROBE");
  });
}
if ($("puPulseProbeBtn")) {
  $("puPulseProbeBtn").addEventListener("click", async () => {
    await runPuSeatAction("ops", "pulse_probe", {}, "PULSE RECON PROBE");
  });
}
if ($("puCicPinForm")) {
  $("puCicPinForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!activeShipId) return;
    const kind = String($("puPinKindSelect")?.value || "WAYPOINT").toUpperCase();
    const rawLbl = String($("puPinLabelInput")?.value || "").trim();
    const selTgt = String(latestState?.bridge_view?.selected_target_id || "").trim();
    const body = { action: "add", kind, command_id: `web-pin-${Date.now()}` };
    if (rawLbl) body.label = rawLbl.slice(0, 24);
    if (selTgt) body.target_id = selTgt;
    else body.position_m = [0.0, 0.0, 0.0];
    const res = await api(`/api/v2/ships/${activeShipId}/cic-pins`, { method: "POST", body });
    const ok = res.status === 200 && res.data?.status === "accepted";
    if (ok && $("puPinLabelInput")) $("puPinLabelInput").value = "";
    setStatusMsg(`CIC PIN: ${ok ? `DROPPED ${res.data?.pin?.label || kind}` : `DENIED (${res.data?.reason || res.data?.error || res.status})`}`, !ok);
    await refreshAll({ forceState: true });
  });
}
if ($("puClearPinsBtn")) {
  $("puClearPinsBtn").addEventListener("click", async () => {
    if (!activeShipId) return;
    const res = await api(`/api/v2/ships/${activeShipId}/cic-pins`, {
      method: "POST",
      body: { action: "clear", command_id: `web-pin-clr-${Date.now()}` },
    });
    const ok = res.status === 200 && res.data?.status === "accepted";
    setStatusMsg(`CIC PINS: ${ok ? "CLEARED" : `DENIED (${res.data?.reason || res.data?.error || res.status})`}`, !ok);
    await refreshAll({ forceState: true });
  });
}
if ($("puC2OrderForm")) {
  $("puC2OrderForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!activeShipId) return;
    const ally = String($("puC2AllySelect")?.value || "").trim();
    const kind = String($("puC2KindSelect")?.value || "WAYPOINT").toUpperCase();
    if (!ally) {
      setStatusMsg("SQUADRON C2: No allied ship available on this body.", true);
      return;
    }
    const selTgt = String(latestState?.bridge_view?.selected_target_id || "").trim();
    const body = { target_ship: ally, kind, command_id: `web-c2-${Date.now()}` };
    if (kind === "WAYPOINT" || kind === "FLANK_ARC" || kind === "HOLD_ELLIPSE") {
      body.position_m = [1200.0, 0.0, 0.0];
      if (kind === "FLANK_ARC") body.radius_m = 250.0;
    } else {
      if (selTgt) body.target_id = selTgt;
      if (kind === "TOT_SALVO") body.tot_s = 12.0;
    }
    const res = await api(`/api/v2/ships/${activeShipId}/c2/orders`, { method: "POST", body });
    const ok = res.status === 200 && res.data?.status === "accepted";
    setStatusMsg(`SQUADRON C2 (${kind} -> ${prettyToken(ally)}): ${ok ? String(res.data?.order?.status || "ISSUED") : `DENIED (${res.data?.reason || res.data?.error || res.status})`}`, !ok);
    await refreshAll({ forceState: true });
  });
}
for (const [bid, dec] of [["puC2AcceptBtn", "ACCEPT"], ["puC2OverrideBtn", "OVERRIDE"]]) {
  if ($(bid)) {
    $(bid).addEventListener("click", async () => {
      const oid = String($("puC2PendingBox")?.dataset.orderId || "").trim();
      if (!activeShipId || !oid) return;
      const res = await api(`/api/v2/ships/${activeShipId}/c2/respond`, {
        method: "POST",
        body: { order_id: oid, decision: dec, command_id: `web-c2r-${Date.now()}` },
      });
      const ok = res.status === 200 && res.data?.status === "accepted";
      setStatusMsg(`C2 RESPONSE (${oid}): ${ok ? dec : `DENIED (${res.data?.reason || res.data?.error || res.status})`}`, !ok);
      await refreshAll({ forceState: true });
    });
  }
}
if ($("puResupplyForm")) {
  $("puResupplyForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!activeShipId) return;
    const tgt = String($("puResupplyTargetSelect")?.value || "").trim();
    const resName = String($("puResupplyResourceSelect")?.value || "main_fuel").trim();
    const amt = Number($("puResupplyAmountInput")?.value || 0);
    if (!tgt) {
      setStatusMsg("UMBILICAL: No friendly target ship selected.", true);
      return;
    }
    const res = await api(`/api/v2/ships/${activeShipId}/resupply`, {
      method: "POST",
      body: {
        target_ship_id: tgt,
        resource: resName,
        amount: Number.isFinite(amt) && amt > 0 ? amt : undefined,
        command_id: `web-resup-${Date.now()}`,
      },
    });
    const ok = res.status === 200 && res.data?.status === "accepted";
    if (ok) {
      setStatusMsg(`UMBILICAL: Transferred ${res.data.transferred} ${res.data.unit || ""} -> ${prettyToken(tgt).toUpperCase()}`, false);
    } else {
      setStatusMsg(`UMBILICAL DENIED: ${res.data?.reason || res.data?.error || `HTTP ${res.status}`}`, true);
    }
    await refreshAll({ forceState: true });
  });
}

async function runPuTetherAction(action, extra = {}) {
  if (!activeShipId) return;
  const body = { action, command_id: `web-teth-${action}-${Date.now()}`, session: webShipSession(), ...extra };
  const res = await api(`/api/v2/ships/${activeShipId}/tether`, { method: "POST", body });
  const ok = res.status === 200 && (res.data?.status === "accepted" || res.data?.ok === true);
  if (ok) {
    setStatusMsg(`TOW TETHER (${action.toUpperCase()}): ${res.data?.reason || "OK"}`, false);
  } else {
    setStatusMsg(`TOW TETHER DENIED: ${res.data?.reason || res.data?.error || `HTTP ${res.status}`}`, true);
  }
  await refreshAll({ forceState: true });
}
if ($("puTetherForm")) {
  $("puTetherForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const tid = String($("puTetherTargetSelect")?.value || "").trim();
    await runPuTetherAction("attach", tid ? { target_id: tid } : {});
  });
}
if ($("puTetherDetachBtn")) {
  $("puTetherDetachBtn").addEventListener("click", async () => {
    await runPuTetherAction("detach");
  });
}
document.querySelectorAll("[data-tether-spool]").forEach((btn) => {
  btn.addEventListener("click", async () => {
    const mode = String(btn.dataset.tetherSpool || "HOLD").toUpperCase();
    await runPuTetherAction("spool", { mode });
  });
});
if ($("puTetherDeliverBtn")) {
  $("puTetherDeliverBtn").addEventListener("click", async () => {
    await runPuTetherAction("deliver");
  });
}
if ($("puTetherRendezvousBtn")) {
  $("puTetherRendezvousBtn").addEventListener("click", async () => {
    const tid = String($("puTetherTargetSelect")?.value || "").trim();
    if (!tid) {
      setStatusMsg("Select a wreck or ship target to fly to.", true);
      return;
    }
    await runShipRendezvous(tid, { advance: true });
  });
}
if ($("puTetherOpenTrimBtn")) {
  $("puTetherOpenTrimBtn").addEventListener("click", () => {
    const trimDet = $("puTrimDetails");
    if (!trimDet) return;
    trimDet.open = true;
    trimDet.scrollIntoView({ behavior: "smooth", block: "center" });
  });
}

// Track H · G-01: Manual 6-DOF RCS & Tow Trim pad (single-click timed pulse + press-and-hold)
let currentTrimThrottle = 0;
let trimHoldInterval = null;
let trimPulseTimeout = null;
let trimActiveInput = false;

function getTrimPulseConfig() {
  const mode = String($("puTrimPulseSelect")?.value || "fine").toLowerCase();
  if (mode === "coarse") return { durationMs: 1000, gain: 1.0 };
  if (mode === "standard") return { durationMs: 500, gain: 0.7 };
  return { durationMs: 250, gain: 0.35 };
}

async function ensureHelmArmedForTrim() {
  if (!activeShipId) return false;
  const seats = latestState?.seats || latestState?.seat_owners || {};
  if (!seats.helm) {
    await sendShipCommand({ type: "claim", seat: "helm" });
  }
  if (!latestState?.armed) {
    await sendShipCommand({ type: "arm", throttle: currentTrimThrottle, translation: [0, 0, 0], rate: [0, 0, 0] });
  }
  return true;
}

function stopTrimHold(sendNeutral = true) {
  if (trimHoldInterval) {
    clearInterval(trimHoldInterval);
    trimHoldInterval = null;
  }
  if (trimPulseTimeout) {
    clearTimeout(trimPulseTimeout);
    trimPulseTimeout = null;
  }
  if (sendNeutral && trimActiveInput && activeShipId) {
    trimActiveInput = false;
    void sendShipCommand({ type: "input", throttle: currentTrimThrottle, translation: [0, 0, 0], rate: [0, 0, 0] });
  } else {
    trimActiveInput = false;
  }
}

function parseVec3Attr(raw, gain) {
  const parts = String(raw || "0,0,0").split(",").map((x) => Number(x) || 0);
  return [
    Number(((parts[0] || 0) * gain).toFixed(3)),
    Number(((parts[1] || 0) * gain).toFixed(3)),
    Number(((parts[2] || 0) * gain).toFixed(3)),
  ];
}

document.querySelectorAll("[data-trim-trans], [data-trim-rate]").forEach((btn) => {
  let pointerHeld = false;
  const isTrans = btn.hasAttribute("data-trim-trans");
  const getVec = (gain) => (
    isTrans
      ? { translation: parseVec3Attr(btn.dataset.trimTrans, gain), rate: [0, 0, 0] }
      : { translation: [0, 0, 0], rate: parseVec3Attr(btn.dataset.trimRate, gain) }
  );
  btn.addEventListener("pointerdown", async (ev) => {
    if (ev.button !== 0 && ev.pointerType === "mouse") return;
    ev.preventDefault();
    pointerHeld = true;
    stopTrimHold(false);
    const { gain } = getTrimPulseConfig();
    if (!(await ensureHelmArmedForTrim())) return;
    if (!pointerHeld) return;
    trimActiveInput = true;
    const vec = getVec(gain);
    await sendShipCommand({ type: "input", throttle: currentTrimThrottle, ...vec });
    trimHoldInterval = setInterval(() => {
      if (!pointerHeld || !activeShipId) return;
      void sendShipCommand({ type: "input", throttle: currentTrimThrottle, ...vec });
    }, 150);
  });
  const endHold = () => {
    if (!pointerHeld) return;
    pointerHeld = false;
    stopTrimHold(true);
  };
  btn.addEventListener("pointerup", endHold);
  btn.addEventListener("pointercancel", endHold);
  btn.addEventListener("pointerleave", endHold);
  btn.addEventListener("click", async (ev) => {
    // Support programmatic/keyboard click() pulse without leaking stuck thrust
    if (ev.detail !== 0 && !btn.dataset.forcePulse) return;
    stopTrimHold(false);
    const { durationMs, gain } = getTrimPulseConfig();
    if (!(await ensureHelmArmedForTrim())) return;
    trimActiveInput = true;
    const vec = getVec(gain);
    const res = await sendShipCommand({ type: "input", throttle: currentTrimThrottle, ...vec });
    setStatusMsg(`TRIM ${btn.textContent.trim()}: ${res.data?.status || res.data?.reason || res.status}`, res.status !== 200);
    trimPulseTimeout = setTimeout(() => {
      stopTrimHold(true);
    }, durationMs);
  });
});

document.querySelectorAll("[data-trim-throttle]").forEach((btn) => {
  btn.addEventListener("click", async () => {
    const thr = Math.max(0, Math.min(1, Number(btn.dataset.trimThrottle || 0)));
    currentTrimThrottle = thr;
    stopTrimHold(false);
    if (!(await ensureHelmArmedForTrim())) return;
    const res = await sendShipCommand({ type: "input", throttle: thr, translation: [0, 0, 0], rate: [0, 0, 0] });
    setStatusMsg(`TOW PACE ${Math.round(thr * 100)}%: ${res.data?.status || res.data?.reason || res.status}`, res.status !== 200);
    await refreshAll({ forceState: true });
  });
});

if ($("puTrimArmBtn")) {
  $("puTrimArmBtn").addEventListener("click", async () => {
    currentTrimThrottle = 0;
    stopTrimHold(false);
    if (!activeShipId) return;
    await sendShipCommand({ type: "claim", seat: "helm" });
    const res = await sendShipCommand({ type: "arm", throttle: 0, translation: [0, 0, 0], rate: [0, 0, 0] });
    setStatusMsg(`HELM ARM NEUTRAL: ${res.data?.status || res.data?.reason || res.status}`, res.status !== 200);
    await refreshAll({ forceState: true });
  });
}

if ($("puTrimDampBtn")) {
  $("puTrimDampBtn").addEventListener("click", async () => {
    currentTrimThrottle = 0;
    stopTrimHold(false);
    if (!activeShipId) return;
    const res = await sendShipCommand({ type: "assist", mode: "KILL_VELOCITY" });
    setStatusMsg(`HOLD / DAMP: ${res.data?.status || res.data?.reason || res.status}`, res.status !== 200);
    await refreshAll({ forceState: true });
  });
}

// Standing Orders form
for (const fid of ["puMinFuelInput", "puMaxTempInput", "puOfflineExecChk"]) {
  $(fid).addEventListener("input", () => { standingOrdersDirty = true; });
  $(fid).addEventListener("change", () => { standingOrdersDirty = true; });
}

$("puStandingForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!activeShipId) return;
  const payload = {
    min_fuel_reserve_kg: Number($("puMinFuelInput").value),
    max_temp_k: Number($("puMaxTempInput").value),
    auto_dock_authorized: Boolean($("puOfflineExecChk").checked),
  };
  const res = await api(`/api/v2/ships/${activeShipId}/standing-orders`, { method: "PUT", body: payload });
  if (res.status === 200) {
    standingOrdersDirty = false;
    latestStandingOrders = res.data.standing_orders || res.data;
    setStatusMsg("Standing orders saved to persistent server.");
  } else {
    setStatusMsg(`STANDING ORDERS ERROR: ${res.data.reason || res.data.error || res.status}`, true);
  }
});

// Host Clock & Outage Recovery (automatically uses adminToken when loaded!)
async function setAdminClockRate(r) {
  const body = r === 0 ? { action: "pause" } : { action: "resume", rate_num: r, rate_den: 1 };
  const res = await api("/api/v2/admin/clock", { method: "POST", body, useAdmin: true });
  if (res.status === 200) {
    if (res.data?.clock) {
      if (latestState) latestState.clock = res.data.clock;
      if (latestUniverse) latestUniverse.clock = res.data.clock;
      updateClockUi(res.data.clock);
      renderState();
    }
    setStatusMsg(`SHARED CLOCK SET TO ${r === 0 ? "PAUSED (0x)" : `${r}x`}`);
  } else if (res.status === 403) {
    setStatusMsg("Host Clock requires Admin token — load ceres_tokens.json or open via Godot OPEN WEB UI.", true);
  } else {
    const rsn = String(res.data?.reason || res.data?.error || res.status);
    if (rsn === "rate_not_qualified") {
      setStatusMsg(`CLOCK ${r}x REJECTED (rate_not_qualified) — Your PU server predates 16x/64x/256x. Restart it (Ctrl+C -> make universe-serve).`, true);
    } else if (rsn === "unsafe_rate_manual_or_hazard_active") {
      setStatusMsg(`CLOCK ${r}x BLOCKED: Disarm manual helm (HARD CUT) or clear proximity hazard before exceeding 4x.`, true);
    } else {
      setStatusMsg(`CLOCK ${r}x FAILED: ${rsn}`, true);
    }
  }
  await refreshAll({ forceState: true });
}

document.querySelectorAll("[data-simple-rate]").forEach((btn) => {
  btn.addEventListener("click", () => setAdminClockRate(Number(btn.dataset.simpleRate)));
});

document.querySelectorAll("[data-rate]").forEach((btn) => {
  btn.addEventListener("click", () => setAdminClockRate(Number(btn.dataset.rate)));
});

$("puPrevFreezeBtn").addEventListener("click", async () => {
  const res = await api("/api/v2/admin/recovery/preview", { method: "POST", body: { mode: "FREEZE" }, useAdmin: true });
  lastPreviewHash = res.data.preview_hash || null;
  $("puCommitRecBtn").disabled = !lastPreviewHash;
  setStatusMsg(lastPreviewHash ? `PREVIEW FREEZE READY (${lastPreviewHash.slice(0, 12)})` : `PREVIEW ERR: ${res.data.reason || res.data.error || res.status}`, !lastPreviewHash);
});

$("puPrevAdvBtn").addEventListener("click", async () => {
  const res = await api("/api/v2/admin/recovery/preview", { method: "POST", body: { mode: "ADVANCE", duration_ns: 60 * 1e9 }, useAdmin: true });
  lastPreviewHash = res.data.preview_hash || null;
  $("puCommitRecBtn").disabled = !lastPreviewHash;
  setStatusMsg(lastPreviewHash ? `PREVIEW ADVANCE 60s READY (${lastPreviewHash.slice(0, 12)})` : `PREVIEW ERR: ${res.data.reason || res.data.error || res.status}`, !lastPreviewHash);
});

$("puCommitRecBtn").addEventListener("click", async () => {
  if (!lastPreviewHash) return;
  const res = await api("/api/v2/admin/recovery/commit", { method: "POST", body: { preview_hash: lastPreviewHash }, useAdmin: true });
  setStatusMsg(res.status === 200 ? `RECOVERY COMMITTED (GEN ${res.data.generation})` : `COMMIT ERR: ${res.data.reason || res.data.error || res.status}`, res.status !== 200);
  lastPreviewHash = null;
  $("puCommitRecBtn").disabled = true;
  await refreshAll({ forceState: true });
});

if ($("puWipeServerBtn")) {
  $("puWipeServerBtn").addEventListener("click", async () => {
    const targetCat = $("puWipeCatSelect")?.value || "sol";
    const targetDrive = $("puWipeDriveSelect")?.value || "epstein_torch";
    const targetShips = Math.max(1, Math.min(8, Number($("puWipeShipsSelect")?.value || 3)));
    const ok = await confirmDestructiveAction(
      "Confirm Boss Mode Server Wipe (UAT Reset)",
      `This backs up the current SQLite DB, wipes all flights, cargo, and voyage history, and respawns ${targetShips} starter player ship(s) DOCKED at T+0s in ${targetCat.toUpperCase()} mode (${prettyToken(targetDrive)}) while preserving existing login tokens.`
    );
    if (!ok) return;
    setStatusMsg(`Wiping persistent universe and resetting to docked ${targetCat.toUpperCase()} (${prettyToken(targetDrive)}, ${targetShips} ship(s))…`);
    const res = await api("/api/v2/admin/wipe", {
      method: "POST",
      body: { confirm: "WIPE_UNIVERSE", catalogue: targetCat, drive_profile: targetDrive, player_ships: targetShips, preserve_credentials: true },
      useAdmin: true,
    });
    if (res.status === 200 && res.data?.ok) {
      closeWs();
      latestRev = -1;
      latestState = null;
      availableShips = [];
      lastShipListSig = "";
      candidates = [];
      selectedCandidate = null;
      activeTrajPlanId = "";
      activeTrajSamples = [];
      catalogueLoaded = false;
      catalogueHash = "";
      lastDestListSig = "";
      recenterMap2d();
      const shipCnt = Array.isArray(res.data.player_ships) ? res.data.player_ships.length : targetShips;
      setStatusMsg(`SERVER WIPED -> ${shipCnt} SHIP(S) DOCKED (${res.data.catalogue_version}, ${res.data.npc_count} NPCs). Backup saved.`);
      await startSession();
    } else if (res.status === 403) {
      setStatusMsg("Server wipe denied: ADMIN privileges required.", true);
    } else {
      setStatusMsg(`SERVER WIPE FAILED: ${res.data?.error || res.data?.reason || res.status}`, true);
    }
  });
}

if ($("puSpawnShipBtn")) {
  $("puSpawnShipBtn").addEventListener("click", async () => {
    const hullId = $("puSpawnHullSelect")?.value || "corvette_escort";
    const stationId = $("puSpawnStationSelect")?.value || "ceres_low_depot";
    const driveProfile = $("puSpawnDriveSelect")?.value || "epstein_torch";
    setStatusMsg(`Spawning ${prettyToken(hullId)} (${prettyToken(driveProfile)}) at ${stationLabel(stationId)}…`);
    const res = await api("/api/v2/admin/ships", {
      method: "POST",
      body: { hull_id: hullId, station_id: stationId, drive_profile: driveProfile },
      useAdmin: true,
    });
    if (res.status === 200 && res.data?.ok) {
      lastShipListSig = "";
      setStatusMsg(
        `SPAWNED ${prettyToken(res.data.ship_id).toUpperCase()} (${prettyToken(res.data.hull_id)}) DOCKED @ ${stationLabel(res.data.station_id)} (${prettyToken(res.data.berth_id)}) · Fuel ${Number(res.data.main_fuel_kg || 0).toFixed(0)} kg!`
      );
      await refreshAll({ forceState: true, includeSecondary: true });
    } else if (res.status === 403) {
      setStatusMsg("Spawn ship denied: ADMIN privileges required.", true);
    } else if (res.status === 404) {
      setStatusMsg("Spawn ship endpoint unavailable (404) — restart your PU server to enable PU-20 live multi-ship spawn.", true);
    } else {
      setStatusMsg(`SPAWN SHIP FAILED: ${res.data?.error || res.data?.reason || res.status}`, true);
    }
  });
}

window.addEventListener("hashchange", async () => {
  const hp = new URLSearchParams(window.location.hash ? window.location.hash.slice(1) : "");
  const hTok = hp.get("token") || "";
  const hAdm = hp.get("admin_token") || "";
  const hShip = hp.get("ship") || "";
  if (!hTok && !hAdm && !hShip) return;
  if (hTok) {
    token = hTok;
    saveStorage(STORAGE_TOKEN_KEY, token);
    $("puTokenInput").value = token;
    $("puSignOutBtn").hidden = false;
    if (!hShip) {
      activeShipId = "";
      saveStorage(STORAGE_SHIP_KEY, "");
    }
  }
  if (hAdm) {
    adminToken = hAdm;
    saveStorage(STORAGE_ADMIN_KEY, adminToken);
  }
  if (hShip) {
    activeShipId = hShip;
    saveStorage(STORAGE_SHIP_KEY, activeShipId);
  }
  try {
    window.history.replaceState({}, "", window.location.pathname);
  } catch (_e) {}
  renderRoleButtons();
  refreshAdminCapPill();
  renderAdminMetrics(null);
  await startSession();
});

function renderShipSelect() {
  const hubLink = $("puOpenStationHubBtn");
  if (hubLink) {
    hubLink.href = activeShipId ? `/hub?ship=${encodeURIComponent(activeShipId)}` : "/hub";
  }
  const sel = $("puShipSelect");
  if (!sel) return;
  const ctrl = (availableShips || []).filter((s) => s && s.controllable !== false);
  const rows = ctrl.length ? ctrl : (availableShips || []);
  renderFleetOverview(rows);
  if (!rows.length) {
    sel.hidden = true;
    lastShipListSig = "";
    return;
  }
  const sig = rows.map((r) => `${r.ship_id}|${r.hull_id || ""}|${r.fidelity || ""}|${r.controllable}`).join(";");
  if (sig !== lastShipListSig) {
    lastShipListSig = sig;
    sel.replaceChildren(
      ...rows.map((r) => {
        const opt = document.createElement("option");
        opt.value = r.ship_id;
        const disp = r.display_name || prettyToken(r.ship_id);
        const fid = r.fidelity ? ` · ${prettyToken(r.fidelity)}` : "";
        const ro = r.controllable === false ? " · View only" : "";
        opt.textContent = `${disp}${fid}${ro}`;
        return opt;
      })
    );
  }
  sel.hidden = false;
  if (activeShipId && [...sel.options].some((o) => o.value === activeShipId)) {
    sel.value = activeShipId;
  }
}

async function switchActiveShip(nextId, { openCharter = false } = {}) {
  const cleanId = String(nextId || "").trim();
  if (!cleanId) return;
  if (cleanId !== activeShipId) {
    activeShipId = cleanId;
    saveStorage(STORAGE_SHIP_KEY, activeShipId);
    closeWs();
    latestRev = -1;
    latestState = null;
    latestCargo = null;
    latestDrydock = null;
    latestStoryArcs = null;
  latestCareerOpener = null;
  lastCareerOpenerSig = "";
  latestAtmosphere = null;
  latestStealth = null;
  lastSeenChatterId = "";
  lastSeenPayoffId = "";
  try { PuWebAlerts.reset(); } catch (_e) {}
  if (typeof stopTrimHold === "function") stopTrimHold(false);
  if ($("puPayAmnestyBtn")) $("puPayAmnestyBtn").hidden = true;
  if ($("puStealthPortBadge")) $("puStealthPortBadge").textContent = "SIGNATURE: — · PORT ACCESS: CLEAR";
  if ($("puPayoffCard")) $("puPayoffCard").hidden = true;
  if ($("puRadioTicker")) $("puRadioTicker").textContent = "BRIDGE RADIO: Standing by on local traffic band.";
  latestStandingOrders = null;
    latestSquadron = null;
    latestMining = null;
    latestHangar = null;
    latestCareer = null;
    latestCharter = null;
    candidates = [];
    selectedCandidate = null;
    activeTrajPlanId = "";
    activeTrajSamples = [];
    const sel = $("puShipSelect");
    if (sel && [...sel.options].some((o) => o.value === activeShipId)) sel.value = activeShipId;
    setStatusMsg(`Switched active ship to ${prettyToken(activeShipId)}…`);
    await refreshAll({ forceState: true });
  }
  if (openCharter) {
    const carDet = $("puCareerDetails");
    if (carDet) {
      carDet.open = true;
      const chForm = $("puCharterForm");
      if (chForm) chForm.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }
}

function renderFleetOverview(shipRows) {
  const grid = $("puFleetCardsGrid");
  const sumEl = $("puFleetSummary");
  const rdEl = $("puFleetReadout");
  if (!grid) return;
  const rows = Array.isArray(shipRows) ? shipRows.filter((s) => s && !s.is_npc) : [];
  if (sumEl) {
    sumEl.textContent = rows.length ? `My Fleet Overview (${rows.length} ship${rows.length === 1 ? "" : "s"})` : "My Fleet Overview";
  }
  if (rdEl) {
    const activeCh = rows.filter((s) => s.active_charter_status === "ACTIVE").length;
    const alertCnt = rows.filter((s) => s.attention_level && s.attention_level !== "OK").length;
    rdEl.textContent = rows.length
      ? `${rows.length} controllable ship${rows.length === 1 ? "" : "s"} · ${activeCh} charter active${alertCnt ? ` · ${alertCnt} need attention` : ""}`
      : "Sign in to view your ships.";
  }
  grid.replaceChildren(...rows.map((s) => {
    const isCur = s.ship_id === activeShipId;
    const fuelKg = Number(s.main_fuel_kg || 0);
    const fuelCap = Math.max(1, Number(s.main_fuel_cap_kg || 600));
    const fuelPct = Math.max(0, Math.min(100, Math.round((fuelKg / fuelCap) * 100)));
    const hullPct = Math.round(Number(s.hull_integrity ?? 1) * 100);
    const cargoKg = Number(s.cargo_mass_kg || 0);
    const cargoCap = Number(s.cargo_cap_kg || 2000);
    const loc = s.docked_station_name
      ? `Docked @ ${sanitizeDisplayName(s.docked_station_name)}`
      : (s.active_plan_dest_name && s.active_plan_status && s.active_plan_status !== "IDLE"
        ? `En route → ${sanitizeDisplayName(s.active_plan_dest_name)}`
        : `Orbiting ${prettyToken(s.primary_body_id || "ceres")}`);
    const jobTxt = s.active_contract_title
      ? `Job: ${s.active_contract_title}`
      : (s.active_charter_status === "ACTIVE" ? `Charter: ${prettyToken(s.active_charter_mode || "ACTIVE")}` : "Idle — no active job");
    const card = mkEl("div", { className: `pu-fleet-card${isCur ? " active-ship" : ""}` },
      mkEl("div", { style: "display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;" },
        mkEl("strong", { textContent: `${s.display_name || prettyToken(s.ship_id)} · ${prettyToken(s.hull_id || "ship")}`, style: "font-size:12px;color:#eef4ff;" }),
        mkEl("span", {
          className: `pill ${isCur ? "ok" : (s.attention_level === "ALERT" ? "danger" : (s.attention_level === "WARN" ? "warn" : "muted"))}`,
          textContent: isCur ? "ACTIVE BRIDGE" : (s.attention_level || "OK"),
        })
      ),
      mkEl("div", { className: "mono", style: "font-size:11px;color:#8de4dd;", textContent: loc }),
      mkEl("div", { className: "mono", style: "font-size:11px;color:#b8d7ee;", textContent: `Fuel ${fuelKg.toFixed(0)}/${fuelCap.toFixed(0)} kg (${fuelPct}%) · Cargo ${cargoKg.toFixed(0)}/${cargoCap.toFixed(0)} kg · Hull ${hullPct}%` }),
      mkEl("div", { className: "mono", style: "font-size:11px;color:#9ab6d1;", textContent: jobTxt }),
      mkEl("div", { className: "pu-input-row", style: "gap:6px;margin-top:2px;" },
        mkEl("button", {
          className: `btn ${isCur ? "teal" : "green"}`,
          type: "button",
          textContent: isCur ? "ON BRIDGE" : "TAKE BRIDGE",
          disabled: isCur,
          onClick: () => switchActiveShip(s.ship_id),
        }),
        mkEl("button", {
          className: "btn amber",
          type: "button",
          textContent: "CHARTER",
          onClick: () => switchActiveShip(s.ship_id, { openCharter: true }),
        })
      )
    );
    return card;
  }));
}

async function refreshFleetShipsList() {
  if (!token) return;
  const sh = await api("/api/v2/ships");
  if (sh.status === 200 && Array.isArray(sh.data?.ships)) {
    availableShips = sh.data.ships;
    renderShipSelect();
  }
}

if ($("puFleetRefreshBtn")) {
  $("puFleetRefreshBtn").addEventListener("click", refreshFleetShipsList);
}
if ($("puFleetOverviewDetails")) {
  $("puFleetOverviewDetails").addEventListener("toggle", () => {
    if ($("puFleetOverviewDetails").open) refreshFleetShipsList();
  });
}

if ($("puShipSelect")) {
  $("puShipSelect").addEventListener("change", async () => {
    const nextId = String($("puShipSelect").value || "").trim();
    if (!nextId || nextId === activeShipId) return;
    await switchActiveShip(nextId);
  });
}

if ($("puOpenDirectorBtn")) {
  $("puOpenDirectorBtn").addEventListener("click", () => {
    const useAdm = String(adminToken || token || "").trim();
    const frag = useAdm ? `#admin_token=${encodeURIComponent(useAdm)}&suite=cs04` : "#suite=cs04";
    window.location.href = `/creator${frag}`;
  });
}

window.addEventListener("resize", () => drawCeresMap());

if (window.__ssv3UatFeedback) {
  window.__ssv3UatFeedback.setTokenProvider(() => String(token || adminToken || "").trim());
  window.__ssv3UatFeedback.setContextProvider(() => ({
    surface: "web_universe",
    signed_in: Boolean(token),
    ship_id: activeShipId || "",
    ui_mode: document.documentElement.dataset.puUiMode || "simple",
    frame_id: latestState?.orbital_state?.frame_id || latestState?.frame?.id || "",
    docked_station_id: latestState?.docked_station_id || "",
    sim_time_s: latestState?.sim_time_s ?? null,
    has_candidates: Array.isArray(candidates) && candidates.length > 0,
    has_active_plan: Boolean(latestState?.active_plan && !["IDLE", "COMPLETED", "ABORTED"].includes(String(latestState.active_plan.status || "").toUpperCase())),
    has_active_contract: Array.isArray(latestContracts) && latestContracts.some((c) => c.assigned_ship_id === activeShipId && ["RESERVED", "ACCEPTED", "IN_PROGRESS"].includes(String(c.status || ""))),
    has_active_story: Boolean(latestStoryArcs?.active_arc),
    fleet_count: Array.isArray(availableShips) ? availableShips.filter((s) => !String(s.ship_id || "").startsWith("npc_")).length : 0,
    shipyard_open: Boolean(document.getElementById("puVisualShipyardDetails")?.open || document.getElementById("puDrydockDetails")?.open),
    fleet_open: Boolean(document.getElementById("puFleetOverviewDetails")?.open),
    crises_open: Boolean(document.getElementById("puCrisesDetails")?.open),
  }));
}

renderCandidates();
drawCeresMap();
refreshAll({ forceState: true });
if (token) {
  pollTimer = setInterval(() => refreshAll({ forceState: false }), 1000);
}
