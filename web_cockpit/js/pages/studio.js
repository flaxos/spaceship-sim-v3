// /studio — Drag-and-Drop Custom MFD & Telemetry Wallboard Composer (Sprint 45 / ADR-049)
import "../components.js";
import { ShipClient, el } from "../ship_client.js";
import { mountShell } from "../shell.js";

const STORAGE_PROFILE = "ssv3_studio_profile_v1";

const WIDGET_CATALOG = {
  navball: { title: "ATTITUDE NAVBALL", defaultCols: 4, accent: "accent-teal" },
  gauges: { title: "PROPELLANT & THERMAL GAUGES", defaultCols: 8, accent: "accent-amber" },
  decks: { title: "6-DECK CUTAWAY SCHEMATIC", defaultCols: 8, accent: "accent-teal" },
  radar: { title: "LIVE TRACK TACTICAL RADAR", defaultCols: 6, accent: "accent-danger" },
  miniterm: { title: "SHIPOS MINI-TERMINAL", defaultCols: 6, accent: "accent-teal" },
  annunciator: { title: "MASTER ANNUNCIATOR MATRIX", defaultCols: 4, accent: "accent-amber" },
  ticker: { title: "LIVE EVENT & ALERT TICKER", defaultCols: 6, accent: "accent-lavender" },
  switches: { title: "GUARDED PUSHBUTTON ROW", defaultCols: 6, accent: "accent-danger" },
};

const ACTION_BINDINGS = {
  cut: { label: "MASTER CUT", variant: "danger", run: (c) => c.sendAction("cut", {}) },
  ping: { label: "LIDAR PING", variant: "teal", run: (c) => c.sendAction("ops", { action: "sensor_ping", params: {} }) },
  juice: { label: "G-JUICE", variant: "teal", run: (c) => c.sendAction("engineering", { action: "inject_juice", params: {} }) },
  rad_ret: { label: "RAD RETRACT", variant: "danger", run: (c) => c.sendAction("engineering", { action: "radiator_deploy", params: { deployed: false } }) },
  rad_ext: { label: "RAD DEPLOY", variant: "teal", run: (c) => c.sendAction("engineering", { action: "radiator_deploy", params: { deployed: true } }) },
  cond_red: { label: "COND RED", variant: "danger", run: (c) => c.sendAction("command", { action: "battle_stations", params: { condition: "RED" } }) },
  vent_all: { label: "VENT ALL", variant: "danger", run: (c) => c.sendAction("engineering", { action: "vent_comp", params: { target: "all", vent: true } }) },
  chaff: { label: "LAUNCH CM", variant: "teal", run: (c) => c.sendAction("ops", { action: "launch_countermeasure", params: {} }) },
};

const PRESETS = {
  combat_wall: {
    name: "Rocinante Combat Wall",
    widgets: [
      { id: "w1", kind: "navball", cols: 4 },
      { id: "w2", kind: "gauges", cols: 8 },
      { id: "w3", kind: "radar", cols: 6 },
      { id: "w4", kind: "switches", cols: 6, bindings: ["cut", "ping", "juice", "cond_red"] },
      { id: "w5", kind: "decks", cols: 8 },
      { id: "w6", kind: "annunciator", cols: 4 },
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
      { id: "s2", kind: "gauges", cols: 8 },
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
    return { node: nb, update: (s) => nb.updateAttitude(Number(s.heading_deg || 0), Number(s.pitch_deg || 0), Number(s.roll_deg || 0)) };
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
    return { node: r, update: (s) => r.updateSnapshot(s) };
  }
  if (w.kind === "miniterm") {
    const log = el("div", { className: "term-log", style: "block-size:150px;" });
    const inp = el("input", { className: "field", placeholder: "shipos> status | ping | juice", style: "flex:1;" });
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
        grid.replaceChildren(...lamps.map(([k, v, cls]) => el("div", { className: `ann-lamp ${cls}`, textContent: `${k}: ${v}` })));
      },
    };
  }
  if (w.kind === "ticker") {
    const box = el("div", { className: "term-log", style: "block-size:180px;" });
    return {
      node: box,
      update: (s) => {
        const items = (s.alerts || []).slice(-12).reverse();
        box.replaceChildren(...(items.length ? items.map((a) =>
          el("div", { className: `term-line ${a.acked ? "muted" : "cmd"}`, textContent: `T${a.tick || 0} ${a.code || ""} ${a.message || a.text || ""}` })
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
    const addBindSel = el("select", { className: "field", style: "margin-top:8px;" },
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

    const tile = el("article", {
      className: `panel studio-tile ${meta.accent}`,
      draggable: editMode ? "true" : "false",
    },
      el("div", { className: "panel-head" },
        el("h3", { className: "panel-title", textContent: editMode ? `⋮⋮ ${meta.title}` : meta.title }),
        el("div", { className: "btn-row" }, ...ctrlBtns)
      ),
      built.node
    );
    tile.style.setProperty("--cols", String(w.cols || meta.defaultCols));

    if (editMode) {
      tile.addEventListener("dragstart", () => { dragId = w.id; tile.classList.add("dragging"); });
      tile.addEventListener("dragend", () => { dragId = null; tile.classList.remove("dragging"); });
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
  for (const fn of liveUpdaters.values()) fn(s);
});

renderWallboard();
client.init();
