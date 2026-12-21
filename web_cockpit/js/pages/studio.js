// /studio — Drag-and-Drop Custom MFD & Telemetry Wallboard Composer (ADR-049 / Sprint 77 Combat Parity)
import "../components.js";
import { ShipClient, el } from "../ship_client.js";
import { bridgeClassLabel, camWallLabel, contactLabel, formatMissionClock } from "../labels.js";
import { mountShell } from "../shell.js";
import { createToggletip } from "../tooltips.js";

const STORAGE_PROFILE = "ssv3_studio_profile_v1";

const WIDGET_CATALOG = {
  navball: { title: "ATTITUDE NAVBALL", defaultCols: 4, accent: "accent-teal", tip: "navball" },
  braking: { title: "BRAKING-MARGIN LADDER", defaultCols: 6, accent: "accent-amber", tip: "braking_ladder" },
  gauges: { title: "PROPELLANT & THERMAL GAUGES", defaultCols: 8, accent: "accent-amber", tip: "sparklines" },
  decks: { title: "6-DECK CUTAWAY SCHEMATIC", defaultCols: 8, accent: "accent-teal", tip: "deck_cutaway" },
  radar: { title: "LIVE TRACK TACTICAL RADAR", defaultCols: 6, accent: "accent-danger", tip: "holomap" },
  fire_control: { title: "FIRE CONTROL & INCOMING THREATS", defaultCols: 6, accent: "accent-danger", tip: "fire_control" },
  bridge: { title: "BRIDGE SHUTTERS & CAM WALL", defaultCols: 6, accent: "accent-teal", tip: "bridge_wall" },
  pins: { title: "SHARED CIC TACTICAL PINS", defaultCols: 6, accent: "accent-lavender", tip: "cic_pins" },
  miniterm: { title: "SHIPOS MINI-TERMINAL", defaultCols: 6, accent: "accent-teal" },
  annunciator: { title: "MASTER ANNUNCIATOR MATRIX", defaultCols: 4, accent: "accent-amber" },
  ticker: { title: "LIVE EVENT & ALERT TICKER", defaultCols: 6, accent: "accent-lavender" },
  switches: { title: "GUARDED PUSHBUTTON ROW", defaultCols: 6, accent: "accent-danger", tip: "master_cut" },
};

function pickCombatTargetId(c) {
  const s = c.state || {};
  const tracks = s.tracks && typeof s.tracks === "object" ? Object.values(s.tracks) : [];
  const hostiles = tracks
    .filter((t) => t && t.hostile && !t.lost && t.id)
    .sort((a, b) => Number(a.range_m ?? 1e9) - Number(b.range_m ?? 1e9));
  if (s.fire_control?.target_id && hostiles.some((t) => t.id === s.fire_control.target_id)) {
    return s.fire_control.target_id;
  }
  return hostiles[0]?.id || undefined;
}

const ACTION_BINDINGS = {
  cut: { label: "MASTER CUT", variant: "danger", run: (c) => c.sendAction("cut", {}) },
  designate: { label: "LOCK TGT", variant: "teal", run: (c) => c.sendAction("ops", { action: "designate", params: { target_id: pickCombatTargetId(c) } }) },
  salvo_2: { label: "RIPPLE ×2", variant: "danger", run: (c) => c.sendAction("ops", { action: "launch_salvo", params: { count: 2, target_id: pickCombatTargetId(c) } }) },
  pdc_burst: { label: "PDC BURST", variant: "danger", run: (c) => c.sendAction("ops", { action: "pdc_burst", params: {} }) },
  pdc_both: { label: "PDC AUTO", variant: "teal", run: (c) => c.sendAction("ops", { action: "set_pdc_mode", params: { mode: "BOTH" } }) },
  ping: { label: "LIDAR PING", variant: "teal", run: (c) => c.sendAction("ops", { action: "sensor_ping", params: {} }) },
  juice: { label: "G-JUICE", variant: "teal", run: (c) => c.sendAction("engineering", { action: "inject_juice", params: {} }) },
  rad_ret: { label: "RAD RETRACT", variant: "danger", run: (c) => c.sendAction("engineering", { action: "radiator_deploy", params: { deployed: false } }) },
  rad_ext: { label: "RAD DEPLOY", variant: "teal", run: (c) => c.sendAction("engineering", { action: "radiator_deploy", params: { deployed: true } }) },
  cond_red: { label: "COND RED", variant: "danger", run: (c) => c.sendAction("command", { action: "battle_stations", params: { condition: "RED" } }) },
  vent_all: { label: "VENT ALL", variant: "danger", run: (c) => c.sendAction("engineering", { action: "vent_comp", params: { target: "all", vent: true } }) },
  chaff: { label: "LAUNCH CM", variant: "teal", run: (c) => c.sendAction("ops", { action: "launch_countermeasure", params: {} }) },
  shutter_toggle: { label: "SHUTTERS", variant: "teal", run: (c) => c.sendAction("engineering", { action: "bridge_shutter", params: { closed: null } }) },
  wall_aft: { label: "WALL: AFT RETRO", variant: "teal", run: (c) => c.sendAction("engineering", { action: "cam_wall_mode", params: { mode: "AFT_RETRO" } }) },
  wall_fwd: { label: "WALL: FWD OPT", variant: "teal", run: (c) => c.sendAction("engineering", { action: "cam_wall_mode", params: { mode: "FWD_OPTICAL" } }) },
  pin_beacon: { label: "PIN BEACON", variant: "teal", run: (c) => c.sendAction("cic_pin", { action: "add", kind: "RENDEZVOUS", target_id: c.state?.beacon_id || "beacon", label: "RDV" }) },
};

const PRESETS = {
  valkyrie_combat_wall: {
    name: "Valkyrie Knife-Fight Wall",
    widgets: [
      { id: "vk1", kind: "fire_control", cols: 6 },
      { id: "vk2", kind: "radar", cols: 6 },
      { id: "vk3", kind: "navball", cols: 4 },
      { id: "vk4", kind: "gauges", cols: 8 },
      { id: "vk5", kind: "switches", cols: 6, bindings: ["cut", "designate", "pdc_burst", "chaff"] },
      { id: "vk6", kind: "ticker", cols: 6 },
    ],
  },
  combat_wall: {
    name: "Corvette Combat Wall",
    widgets: [
      { id: "w1", kind: "navball", cols: 4 },
      { id: "w2", kind: "gauges", cols: 8 },
      { id: "w3", kind: "radar", cols: 6 },
      { id: "w4", kind: "fire_control", cols: 6 },
      { id: "w5", kind: "decks", cols: 8 },
      { id: "w6", kind: "annunciator", cols: 4 },
    ],
  },
  cic_command_wall: {
    name: "Large CIC Command Wall",
    widgets: [
      { id: "c1", kind: "navball", cols: 4 },
      { id: "c2", kind: "braking", cols: 8 },
      { id: "c3", kind: "radar", cols: 6 },
      { id: "c4", kind: "bridge", cols: 6 },
      { id: "c5", kind: "pins", cols: 6 },
      { id: "c6", kind: "switches", cols: 6, bindings: ["cut", "wall_aft", "wall_fwd", "pin_beacon"] },
    ],
  },
  eng_tablet: {
    name: "Engineering Tablet",
    widgets: [
      { id: "e1", kind: "decks", cols: 12 },
      { id: "e2", kind: "gauges", cols: 8 },
      { id: "e3", kind: "annunciator", cols: 4 },
      { id: "e4", kind: "switches", cols: 6, bindings: ["rad_ret", "rad_ext", "juice", "vent_all"] },
      { id: "e5", kind: "miniterm", cols: 6 },
    ],
  },
  streamer_strip: {
    name: "Streamer Telemetry Strip",
    widgets: [
      { id: "s1", kind: "annunciator", cols: 4 },
      { id: "s2", kind: "braking", cols: 8 },
      { id: "s3", kind: "radar", cols: 6 },
      { id: "s4", kind: "ticker", cols: 6 },
    ],
  },
};

const client = new ShipClient(["summary", "propulsion", "power", "thermal", "compartments", "tracks", "subsystems", "alerts", "navigation", "weapons", "command"]);
const shell = mountShell(client, "studio");
const root = document.getElementById("workspace");

let editMode = true;
let dragId = null;
let profile = loadProfile();
const liveUpdaters = new Map();

function loadProfile() {
  try {
    const raw = localStorage.getItem(STORAGE_PROFILE);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (parsed && Array.isArray(parsed.widgets) && parsed.widgets.length) return parsed;
    }
  } catch {}
  return structuredClone(PRESETS.combat_wall);
}

function saveProfile() {
  try { localStorage.setItem(STORAGE_PROFILE, JSON.stringify(profile)); } catch {}
}

// Toolbar controls
const presetSel = el("select", { className: "field", "aria-label": "Wallboard preset" },
  ...Object.entries(PRESETS).map(([k, p]) => el("option", { value: k, textContent: p.name }))
);
const addSel = el("select", { className: "field", "aria-label": "Widget type to add" },
  ...Object.entries(WIDGET_CATALOG).map(([k, w]) => el("option", { value: k, textContent: w.title }))
);
const modeBtn = el("button", {
  type: "button",
  className: "btn amber",
  textContent: "LOCK WALLBOARD (RUN)",
  onClick: () => {
    editMode = !editMode;
    modeBtn.textContent = editMode ? "LOCK WALLBOARD (RUN)" : "UNLOCK (EDIT LAYOUT)";
    modeBtn.className = editMode ? "btn amber" : "btn green";
    renderWallboard();
  },
});

// CS-07 · ADR-102: Per-hull linked MFD layout button (visible whenever active ship carries kitbash.mfd_layout)
let activeHullMfdLayout = null;
let autoLoadedHullMfd = false;
const shouldAutoloadHullMfd =
  new URLSearchParams(window.location.search).get("autoload_hull_mfd") === "1" ||
  new URLSearchParams(window.location.hash ? window.location.hash.slice(1) : "").get("autoload_hull_mfd") === "1";

export function applyHullLinkedMfdLayout(mfdLayout, hullTitle = "") {
  if (!mfdLayout || typeof mfdLayout !== "object") return false;
  const customWidgets = Array.isArray(mfdLayout.custom_widgets)
    ? mfdLayout.custom_widgets.filter((w) => w && WIDGET_CATALOG[w.kind])
    : [];
  if (customWidgets.length > 0) {
    profile = {
      name: hullTitle ? `${hullTitle} MFD` : "Hull-Linked Custom MFD",
      widgets: customWidgets.map((w, idx) => ({
        id: String(w.id || `hull_w_${idx + 1}`),
        kind: w.kind,
        cols: [2, 3, 4, 6, 8, 12].includes(Number(w.cols)) ? Number(w.cols) : WIDGET_CATALOG[w.kind].defaultCols,
        bindings: Array.isArray(w.bindings) ? w.bindings.filter((b) => ACTION_BINDINGS[b]) : undefined,
      })),
    };
  } else {
    const pid = String(mfdLayout.preset_id || "combat_wall");
    profile = structuredClone(PRESETS[pid] || PRESETS.combat_wall);
    if (PRESETS[pid]) presetSel.value = pid;
  }
  saveProfile();
  renderWallboard();
  shell.showToast(`Applied hull-linked MFD layout (${profile.name})`, "ok");
  return true;
}

const hullMfdBtn = el("button", {
  id: "loadHullMfdBtn",
  type: "button",
  className: "btn amber hidden",
  textContent: "LOAD HULL MFD",
  onClick: () => {
    if (activeHullMfdLayout) {
      applyHullLinkedMfdLayout(activeHullMfdLayout, String(client.state?.ship_name || client.state?.hull_id || ""));
    }
  },
});

// Native <dialog> JSON Import / Export Modal (Modern Web Guidance compliant)
const ioDlg = el("dialog", { id: "studio-io-dialog", "aria-labelledby": "studio-io-title" });
const ioText = el("textarea", { className: "field", rows: "12", style: "inline-size:100%;font-size:11px;" });
const ioApplyBtn = el("button", {
  type: "button",
  className: "btn green",
  textContent: "IMPORT PROFILE JSON",
  onClick: () => {
    try {
      const parsed = JSON.parse(ioText.value);
      if (!parsed || !Array.isArray(parsed.widgets)) throw new Error("widgets array required");
      profile = {
        name: String(parsed.name || "Imported Profile").slice(0, 64),
        widgets: parsed.widgets
          .filter((w) => w && WIDGET_CATALOG[w.kind])
          .map((w, idx) => ({
            id: String(w.id || `w${Date.now()}_${idx}`),
            kind: w.kind,
            cols: [4, 6, 8, 12].includes(Number(w.cols)) ? Number(w.cols) : WIDGET_CATALOG[w.kind].defaultCols,
            bindings: Array.isArray(w.bindings) ? w.bindings.filter((b) => ACTION_BINDINGS[b]) : undefined,
          })),
      };
      saveProfile();
      renderWallboard();
      ioDlg.close();
      shell.showToast(`Loaded profile: ${profile.name}`, "ok");
    } catch (err) {
      shell.showToast(`Invalid JSON: ${err.message}`, "err");
    }
  },
});
ioDlg.append(
  el("h1", { id: "studio-io-title", className: "panel-title", style: "font-size:15px;margin-bottom:8px;", textContent: "CUSTOM MFD PROFILE — PORTABLE JSON EXPORT / IMPORT" }),
  ioText,
  el("div", { className: "btn-row", style: "margin-top:10px;justify-content:flex-end;" },
    ioApplyBtn,
    el("form", { method: "dialog" }, el("button", { className: "btn", value: "close", textContent: "CLOSE" }))
  )
);
document.body.appendChild(ioDlg);

const toolbar = el("section", { className: "panel accent-amber" },
  el("div", { className: "panel-head", style: "margin-bottom:0;border-bottom:none;padding-bottom:0;" },
    el("h2", { className: "panel-title amber", textContent: "CUSTOM MFD WALLBOARD STUDIO (/STUDIO)" }),
    el("div", { className: "btn-row" },
      presetSel,
      el("button", {
        type: "button",
        className: "btn teal",
        textContent: "LOAD PRESET",
        onClick: () => {
          profile = structuredClone(PRESETS[presetSel.value] || PRESETS.combat_wall);
          saveProfile();
          renderWallboard();
        },
      }),
      hullMfdBtn,
      addSel,
      el("button", {
        type: "button",
        className: "btn green",
        textContent: "+ ADD WIDGET",
        onClick: () => {
          const kind = addSel.value;
          const spec = WIDGET_CATALOG[kind];
          if (!spec) return;
          profile.widgets.push({
            id: `w${Date.now()}_${Math.floor(Math.random() * 999)}`,
            kind,
            cols: spec.defaultCols,
            bindings: kind === "switches" ? ["cut", "ping", "juice", "chaff"] : undefined,
          });
          saveProfile();
          renderWallboard();
        },
      }),
      el("button", {
        type: "button",
        className: "btn",
        textContent: "JSON EXPORT / IMPORT",
        onClick: () => {
          ioText.value = JSON.stringify(profile, null, 2);
          ioDlg.showModal();
        },
      }),
      modeBtn
    )
  )
);

const gridEl = el("section", { className: "studio-grid" });
root.append(toolbar, gridEl);

function buildWidgetBody(w) {
  if (w.kind === "navball") {
    const nb = document.createElement("expanse-navball");
    return { node: nb, update: (s) => nb.updateAttitude(Number(s.heading_deg || 0), Number(s.pitch_deg || 0), Number(s.roll_deg || 0), s) };
  }
  if (w.kind === "braking") {
    const bb = document.createElement("expanse-braking-bar");
    return { node: bb, update: (s) => bb.updateGuidance(s.nav_guidance || {}, Number(s.range_m || 0)) };
  }
  if (w.kind === "gauges") {
    const kvs = el("div", { className: "kv-grid", style: "margin-bottom:8px;" });
    const sp = document.createElement("expanse-sparkline");
    const box = el("div", {}, kvs, sp);
    return {
      node: box,
      update: (s) => {
        sp.pushSnapshot(s);
        kvs.replaceChildren(...[
          ["DRIVE", `${Math.round((s.delivered || 0) * 100)}%`, "amber"],
          ["FUEL", `${Number(s.main_fuel_kg || 0).toFixed(1)} kg`, "green"],
          ["DELTA-V", `${Math.round(s.remaining_dv_mps || 0)} m/s`, "teal"],
          ["TEMP", `${Math.round(s.drive_temp_k || 300)} K`, (s.drive_temp_k || 300) > (s.t_warn_k || 650) ? "danger" : "amber"],
        ].map(([k, v, cls]) => el("div", { className: "kv-card" }, el("div", { className: "kv-label", textContent: k }), el("div", { className: `kv-val ${cls}`, style: "font-size:15px;", textContent: v }))));
      },
    };
  }
  if (w.kind === "decks") {
    const cut = document.createElement("expanse-deck-cutaway");
    cut.addEventListener("deck-select", (ev) => {
      const did = ev.detail.deckId;
      client.sendAction("engineering", { action: "dc_send", params: { target: ev.detail.state?.dc_team ? "none" : did } });
    });
    return { node: cut, update: (s) => cut.updateCompartments(s.compartments || {}) };
  }
  if (w.kind === "radar") {
    const r = document.createElement("expanse-radar-plot");
    r.addEventListener("pin-drop", async (ev) => {
      const d = ev.detail || {};
      const res = await client.sendAction("cic_pin", {
        action: "add",
        kind: d.kind || "WAYPOINT",
        target_id: d.target_id || undefined,
        position_m: d.position_m || undefined,
        label: d.label ? String(d.label).slice(0, 24) : undefined,
      });
      if (!res?.ok || (res.ack && res.ack.status !== "accepted")) {
        shell.showToast(`Pin: ${res?.ack?.reason || res?.error || "denied"}`, "err");
      }
    });
    return { node: r, update: (s) => r.updateSnapshot(s) };
  }
  if (w.kind === "fire_control") {
    const lblId = `studio-fc-lbl-${w.id}`;
    const opsBadge = el("span", { className: "pill muted", textContent: "OPS: OPEN" });
    const claimBtn = el("button", {
      type: "button",
      className: "btn green",
      textContent: "CLAIM OPS",
      onClick: () => client.claimSeat("ops", true),
    });
    const tgtSel = el("select", { className: "field", "aria-label": "Fire-control target" });
    const topBar = el("div", { className: "btn-row", style: "margin-bottom:6px;justify-content:space-between;" },
      el("div", { className: "btn-row" }, opsBadge, claimBtn),
      tgtSel
    );
    const lockLbl = el("div", { id: lblId, className: "mono", style: "font-size:12px;color:var(--accent-teal);margin-bottom:4px;" }, "LOCK: IDLE");
    const prog = el("progress", { className: "fc-progress", max: "100", value: "0", "aria-labelledby": lblId });
    const ammoLine = el("div", { className: "mono", style: "font-size:11px;color:var(--muted);margin:6px 0;" }, "ORDNANCE: — · PDC: —");
    const threatList = el("div", { className: "btn-row", style: "margin:6px 0;" });
    const selectedTarget = () => tgtSel.value || pickCombatTargetId(client);
    const salvoSw = document.createElement("expanse-guarded-switch");
    salvoSw.setAttribute("label", "RIPPLE ×2");
    salvoSw.setAttribute("variant", "danger");
    salvoSw.addEventListener("trigger", () => client.sendAction("ops", { action: "launch_salvo", params: { count: 2, target_id: selectedTarget() } }));
    const ctrlRow = el("div", { className: "btn-row", style: "margin-top:6px;" },
      el("button", { type: "button", className: "btn teal", textContent: "LOCK TGT", onClick: () => client.sendAction("ops", { action: "designate", params: { target_id: selectedTarget() } }) }),
      el("button", { type: "button", className: "btn amber", textContent: "PDC BURST", onClick: () => client.sendAction("ops", { action: "pdc_burst", params: {} }) }),
      el("button", { type: "button", className: "btn", textContent: "LAUNCH CM", onClick: () => client.sendAction("ops", { action: "launch_countermeasure", params: {} }) }),
      salvoSw
    );
    const wrap = el("div", {}, topBar, lockLbl, prog, ammoLine, threatList, ctrlRow);
    return {
      node: wrap,
      update: (s) => {
        const opsOwner = s.seat_owners?.ops;
        const heldByMe = client.holdsSeat("ops", s);
        if (heldByMe) {
          opsBadge.textContent = "OPS: YOUR STATION";
          opsBadge.className = "pill ok";
          claimBtn.hidden = true;
        } else if (opsOwner) {
          opsBadge.textContent = "OPS: HELD BY OTHER";
          opsBadge.className = "pill warn";
          claimBtn.hidden = true;
        } else {
          opsBadge.textContent = "OPS: OPEN";
          opsBadge.className = "pill muted";
          claimBtn.hidden = false;
        }
        const tracks = s.tracks && typeof s.tracks === "object" ? Object.values(s.tracks) : [];
        const hostiles = tracks
          .filter((t) => t && t.hostile && !t.lost && t.id)
          .sort((a, b) => Number(a.range_m ?? 1e9) - Number(b.range_m ?? 1e9));
        const prevTgt = tgtSel.value;
        const optIds = hostiles.map((t) => String(t.id));
        const curIds = [...tgtSel.options].map((o) => o.value);
        if (optIds.join(",") !== curIds.join(",")) {
          tgtSel.replaceChildren(...(hostiles.length
            ? hostiles.map((t) => el("option", { value: t.id, textContent: `${contactLabel(t.id)} (${(Number(t.range_m || 0) / 1000).toFixed(1)} km)` }))
            : [el("option", { value: "", textContent: "No hostile tracks" })]));
          if (prevTgt && optIds.includes(prevTgt)) tgtSel.value = prevTgt;
        }
        const fc = s.fire_control || {};
        const st = String(fc.state || "IDLE").toUpperCase();
        const pct = Math.round(Math.max(0, Math.min(1, Number(fc.progress || 0))) * 100);
        const tgt = fc.target_id ? contactLabel(fc.target_id) : (tgtSel.value ? contactLabel(tgtSel.value) : "No target");
        prog.value = pct;
        prog.className = `fc-progress ${st === "LOCKED" ? "locked" : (st === "ACQUIRING" ? "acquiring" : (st === "BROKEN" ? "broken" : ""))}`;
        lockLbl.textContent = st === "LOCKED" ? `SOLID LOCK · ${tgt} (ECCM READY)` : (st === "ACQUIRING" ? `ACQUIRING LOCK · ${tgt} (${pct}%)` : (st === "BROKEN" ? `LOCK BROKEN · RE-DESIGNATE` : `FIRE-CONTROL IDLE · ${tgt}`));
        lockLbl.style.color = st === "LOCKED" ? "var(--accent-green)" : (st === "ACQUIRING" ? "var(--accent-amber)" : (st === "BROKEN" ? "var(--alert-red)" : "var(--accent-teal)"));
        const ordN = Number(s.ordnance_ammo || 0);
        const torpN = Number(s.torpedo_ammo || 0);
        const pdcN = Number(s.pd_ammo || 0);
        const capMj = Number(s.pd_capacitor_mj ?? 12.0);
        ammoLine.textContent = `MISSILES ${ordN} · TORPS ${torpN} · PDC ${pdcN} rds (${capMj.toFixed(1)} MJ) · CM ${Number(s.cm_ammo || 0)}`;
        const threats = Array.isArray(s.threats) ? s.threats : [];
        const prioId = String(s.pdc_priority_target || "");
        const thSig = JSON.stringify([prioId, threats.slice(0, 4).map((t) => [t.id, t.kind, Number(t.tti_s || 0).toFixed(1)])]);
        if (thSig !== ammoLine._lastThSig) {
          ammoLine._lastThSig = thSig;
          threatList.replaceChildren(...(threats.length ? threats.slice(0, 4).map((t) => {
            const tid = String(t.id || "");
            const isPrio = prioId && prioId === tid;
            return el("button", {
              type: "button",
              className: `btn ${isPrio ? "amber" : "danger"}`,
              "data-threat-priority": tid,
              textContent: `${isPrio ? "★ " : "⚠ "}${String(t.kind || "SALVO").toUpperCase()} ${Number(t.tti_s || 0).toFixed(1)}s`,
              onClick: async () => {
                const res = await client.sendAction("ops", { action: "pdc_priority", params: { target_id: tid } });
                if (!res?.ok || (res.ack && res.ack.status !== "accepted")) shell.showToast(`PDC Priority: ${res?.ack?.reason || res?.error || "denied"}`, "err");
              },
            });
          }) : [el("span", { className: "pill ok", textContent: "NO INCOMING THREATS" })]));
        }
      },
    };
  }
  if (w.kind === "bridge") {
    const statusLine = el("div", { className: "mono", style: "font-size:11px;color:var(--accent-teal);" }, "Flight Deck · Optics nominal");
    const shutBtn = el("button", {
      type: "button",
      className: "btn amber",
      textContent: "TOGGLE SHUTTERS",
      onClick: () => client.sendAction("engineering", { action: "bridge_shutter", params: { closed: null } }),
    });
    const modeBtns = {};
    const row = el("div", { className: "btn-row" },
      shutBtn,
      ...[["FWD", "FWD_OPTICAL"], ["AFT RETRO", "AFT_RETRO"], ["DOCK", "DOCK_CAM"], ["WIRE", "SYNTHETIC_WIRE"]].map(([lbl, mode]) => {
        const b = el("button", {
          type: "button",
          className: "btn teal",
          textContent: lbl,
          onClick: () => client.sendAction("engineering", { action: "cam_wall_mode", params: { mode } }),
        });
        modeBtns[mode] = b;
        return b;
      })
    );
    const wrap = el("div", { className: "bridge-strip" }, statusLine, row);
    return {
      node: wrap,
      update: (s) => {
        const bcls = String(s.bridge_class || "MEDIUM_DECK").toUpperCase();
        const shut = Boolean(s.bridge_shutter_closed);
        const opt = String(s.optics_status || "NOMINAL").toUpperCase();
        const wm = String(s.cam_wall_mode || "FWD_OPTICAL").toUpperCase();
        statusLine.textContent = `${bridgeClassLabel(bcls)} · Shutters ${bcls === "LARGE_CIC" ? "Windowless" : (shut ? "Closed" : "Open")} · Optics ${opt} · ${camWallLabel(wm)}`;
        shutBtn.disabled = bcls !== "MEDIUM_DECK";
        shutBtn.textContent = shut ? "OPEN SHUTTERS" : "CLOSE SHUTTERS";
        for (const [m, b] of Object.entries(modeBtns)) {
          b.disabled = bcls === "SMALL_CANOPY";
          b.classList.toggle("active", m === wm);
        }
      },
    };
  }
  if (w.kind === "pins") {
    const bar = el("div", { className: "pin-bar" });
    const ctrls = el("div", { className: "btn-row", style: "margin-bottom:8px;" },
      el("button", {
        type: "button",
        className: "btn amber",
        textContent: "PIN STOP PT",
        onClick: () => {
          const pos = client.state?.nav_guidance?.stop_point_m || client.state?.position_m || [0, 0, 0];
          client.sendAction("cic_pin", { action: "add", kind: "BRAKE", position_m: pos, label: "STOP PT" });
        },
      }),
      el("button", {
        type: "button",
        className: "btn teal",
        textContent: "PIN BEACON",
        onClick: () => client.sendAction("cic_pin", { action: "add", kind: "RENDEZVOUS", target_id: client.state?.beacon_id || "beacon", label: "RDV" }),
      }),
      el("button", {
        type: "button",
        className: "btn",
        textContent: "CLR PINS",
        onClick: () => client.sendAction("cic_pin", { action: "clear" }),
      })
    );
    const wrap = el("div", {}, ctrls, bar);
    let lastStudioPinSig = "";
    return {
      node: wrap,
      update: (s) => {
        const pins = Array.isArray(s.cic_pins) ? s.cic_pins : [];
        const pSig = JSON.stringify(pins);
        if (pSig === lastStudioPinSig) return;
        lastStudioPinSig = pSig;
        bar.replaceChildren(...(pins.length ? pins.map((p) =>
          el("span", { className: `pin-chip ${String(p.kind || "WAYPOINT").toLowerCase()}` },
            el("span", { textContent: `${String(p.kind || "WPT")} · ${String(p.label || p.id).slice(0, 24).toUpperCase()} (${String(p.seat || "CIC").toUpperCase()})` }),
            el("button", {
              type: "button",
              className: "pin-chip-del",
              "aria-label": `Remove pin ${p.id}`,
              textContent: "×",
              onClick: () => client.sendAction("cic_pin", { action: "remove", pin_id: p.id }),
            })
          )
        ) : [el("span", { className: "term-line muted", textContent: "NO SHARED CIC PINS ACTIVE" })]));
      },
    };
  }
  if (w.kind === "miniterm") {
    const log = el("div", { className: "term-log", style: "block-size:150px;" });
    const inp = el("input", { className: "field", "aria-label": "ShipOS mini-terminal command", placeholder: "shipos> status | lock | salvo 2 | pdcburst", style: "flex:1;" });
    const frm = el("form", {
      className: "btn-row",
      style: "margin-top:6px;",
      onSubmit: async (ev) => {
        ev.preventDefault();
        const line = inp.value.trim();
        if (!line) return;
        inp.value = "";
        log.appendChild(el("div", { className: "term-line cmd", textContent: `> ${line}` }));
        const res = await client.sendShipOS(line);
        log.appendChild(el("div", { className: res.ok ? "term-line ok" : "term-line err", textContent: res.reply?.text || res.ack?.reason || res.error || "OK" }));
        log.scrollTop = log.scrollHeight;
      },
    }, inp, el("button", { type: "submit", className: "btn teal", textContent: "RUN" }));
    return { node: el("div", {}, log, frm), update: () => {} };
  }
  if (w.kind === "annunciator") {
    const grid = el("div", { className: "ann-grid" });
    let lastAnnSig = "";
    return {
      node: grid,
      update: (s) => {
        const comp = s.compartments || {};
        const lamps = [
          ["DRIVE", s.thermal_trip ? "TRIP" : (s.armed ? "ARMED" : "CUT"), s.thermal_trip ? "danger" : (s.armed ? "ok" : "warn")],
          ["THERMAL", `${Math.round(s.drive_temp_k || 300)}K`, (s.drive_temp_k || 300) > (s.t_warn_k || 650) ? "danger" : "ok"],
          ["ATMO", comp.breach_count ? "BREACH" : (comp.fire_count ? "FIRE" : "NOM"), (comp.breach_count || comp.fire_count) ? "danger" : "ok"],
          ["G-LOAD", `${Number(s.accel_g || 0).toFixed(1)}G`, s.g_loc_active ? "danger" : ((s.accel_g || 0) >= 2.5 ? "warn" : "ok")],
          ["RADIATOR", s.radiator_deployed === false ? "RETRACT" : "EXT", s.radiator_deployed === false ? "warn" : "ok"],
          ["ALERT", String(s.alert_condition || "GREEN"), s.alert_condition === "RED" ? "danger" : (s.alert_condition === "YELLOW" ? "warn" : "ok")],
        ];
        const sig = JSON.stringify(lamps);
        if (sig === lastAnnSig) return;
        lastAnnSig = sig;
        grid.replaceChildren(...lamps.map(([k, v, cls]) => el("div", { className: `ann-lamp ${cls}`, textContent: `${k}: ${v}` })));
      },
    };
  }
  if (w.kind === "ticker") {
    const box = el("div", { className: "term-log", style: "block-size:180px;" });
    let lastTickSig = "";
    return {
      node: box,
      update: (s) => {
        const items = (s.alerts || []).slice(-12).reverse();
        const sig = JSON.stringify(items.map((a) => [a.tick, a.acked, a.code, a.message || a.text || ""]));
        if (sig === lastTickSig) return;
        lastTickSig = sig;
        box.replaceChildren(...(items.length ? items.map((a) =>
          el("div", { className: `term-line ${a.acked ? "muted" : "cmd"}`, textContent: `${formatMissionClock(a.tick)} ${a.code || ""} ${a.message || a.text || ""}` })
        ) : [el("div", { className: "term-line muted", textContent: "TELEMETRY STREAM NOMINAL" })]));
      },
    };
  }
  // Guarded Pushbutton Row (customizable bindings)
  const binds = Array.isArray(w.bindings) && w.bindings.length ? w.bindings : ["cut", "ping", "juice", "cond_red"];
  const row = el("div", { className: "btn-row", style: "gap:10px;" });
  for (const bk of binds) {
    const spec = ACTION_BINDINGS[bk];
    if (!spec) continue;
    const sw = document.createElement("expanse-guarded-switch");
    sw.setAttribute("label", spec.label);
    sw.setAttribute("variant", spec.variant);
    sw.addEventListener("trigger", () => spec.run(client));
    row.appendChild(sw);
  }
  const wrap = el("div", {}, row);
  if (editMode) {
    const addBindSel = el("select", { className: "field", "aria-label": "Action binding to add", style: "margin-top:8px;" },
      ...Object.entries(ACTION_BINDINGS).map(([k, b]) => el("option", { value: k, textContent: b.label }))
    );
    wrap.appendChild(el("div", { className: "btn-row", style: "margin-top:8px;" },
      addBindSel,
      el("button", {
        type: "button",
        className: "btn",
        textContent: "+ BIND SWITCH",
        onClick: () => {
          w.bindings = [...binds, addBindSel.value];
          saveProfile();
          renderWallboard();
        },
      })
    ));
  }
  return { node: wrap, update: () => {} };
}

function renderWallboard() {
  liveUpdaters.clear();
  gridEl.replaceChildren();
  profile.widgets.forEach((w, index) => {
    const meta = WIDGET_CATALOG[w.kind] || { title: w.kind, defaultCols: 6, accent: "" };
    const built = buildWidgetBody(w);
    liveUpdaters.set(w.id, built.update);

    const ctrlBtns = [];
    if (editMode) {
      ctrlBtns.push(
        el("button", {
          type: "button",
          className: "btn",
          textContent: `${w.cols || 6}C`,
          title: "Cycle column width (4/6/8/12)",
          onClick: () => {
            const sizes = [4, 6, 8, 12];
            w.cols = sizes[(sizes.indexOf(w.cols || 6) + 1) % sizes.length];
            saveProfile();
            renderWallboard();
          },
        }),
        el("button", {
          type: "button",
          className: "btn danger",
          textContent: "×",
          title: "Remove widget",
          onClick: () => {
            profile.widgets.splice(index, 1);
            saveProfile();
            renderWallboard();
          },
        })
      );
    }

    const headEl = el("div", {
      className: "panel-head",
      draggable: editMode ? "true" : "false",
      style: editMode ? "cursor:grab;" : "",
    },
      el("div", { className: "panel-title-wrap" },
        el("h3", { className: "panel-title", textContent: editMode ? `⋮⋮ ${meta.title}` : meta.title }),
        meta.tip ? createToggletip(meta.tip) : null
      ),
      el("div", { className: "btn-row" }, ...ctrlBtns)
    );

    const tile = el("article", {
      className: `panel studio-tile ${meta.accent}`,
    },
      headEl,
      built.node
    );
    tile.style.setProperty("--cols", String(w.cols || meta.defaultCols));

    if (editMode) {
      headEl.addEventListener("dragstart", (ev) => {
        dragId = w.id;
        tile.classList.add("dragging");
        if (ev.dataTransfer) {
          ev.dataTransfer.effectAllowed = "move";
          ev.dataTransfer.setData("text/plain", w.id);
        }
      });
      headEl.addEventListener("dragend", () => { dragId = null; tile.classList.remove("dragging"); });
      tile.addEventListener("dragover", (ev) => { ev.preventDefault(); tile.classList.add("drop-target"); });
      tile.addEventListener("dragleave", () => tile.classList.remove("drop-target"));
      tile.addEventListener("drop", (ev) => {
        ev.preventDefault();
        tile.classList.remove("drop-target");
        if (!dragId || dragId === w.id) return;
        const from = profile.widgets.findIndex((x) => x.id === dragId);
        const to = profile.widgets.findIndex((x) => x.id === w.id);
        if (from >= 0 && to >= 0) {
          const [moved] = profile.widgets.splice(from, 1);
          profile.widgets.splice(to, 0, moved);
          saveProfile();
          renderWallboard();
        }
      });
    }
    gridEl.appendChild(tile);
  });
  if (client.state && Object.keys(client.state).length) {
    for (const fn of liveUpdaters.values()) fn(client.state);
  }
}

client.addEventListener("state", (ev) => {
  const s = ev.detail || {};
  const linked = s?.hull_geometry?.kitbash?.mfd_layout;
  if (linked && typeof linked === "object") {
    activeHullMfdLayout = linked;
    const tag = Array.isArray(linked.custom_widgets) && linked.custom_widgets.length > 0
      ? `CUSTOM ×${linked.custom_widgets.length}`
      : String(linked.preset_id || "combat_wall").toUpperCase();
    hullMfdBtn.textContent = `LOAD HULL MFD (${tag})`;
    hullMfdBtn.classList.remove("hidden");
    if (shouldAutoloadHullMfd && !autoLoadedHullMfd) {
      autoLoadedHullMfd = true;
      applyHullLinkedMfdLayout(linked, String(s.ship_name || s.hull_id || ""));
    }
  } else {
    activeHullMfdLayout = null;
    hullMfdBtn.classList.add("hidden");
  }
  for (const fn of liveUpdaters.values()) fn(s);
});

renderWallboard();
client.init();
