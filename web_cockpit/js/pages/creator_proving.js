// Spaceship Sim V3 — CS-08 Proving Grounds, Replay Director, Theme/HOTAS & .ssv3pack Mod Manager (/creator#suite=cs08 · ADR-103)
// Zero-build ES module talking to /api/v2/creator/{proving,packs,themes,hotas}/*.
import { setSafeMarkup } from "../safe_dom.js";

const $ = (id) => document.getElementById(id);
const bridge = () => window.__ssv3CreatorBridge;

let activePgTab = "duel";
let lastDuelReport = null;
let currentSpline = { replay_id: "proving_duel_01", keyframes: [] };
let savedReplays = [];
let packsStatus = { installed_packs: [], quarantined_packs: [], content_hash: "" };

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function setPgToast(msg, isError = false) {
  const el = $("pgStatusToast");
  if (!el) return;
  el.textContent = msg;
  el.classList.toggle("error", Boolean(isError));
}

function syncRangeSliderCss(slider, formattedText = "") {
  if (!slider) return;
  const minV = Number(slider.min || 0);
  const maxV = Number(slider.max || 100);
  const curV = Number(slider.value || 0);
  slider.style.setProperty("--attr-min", String(minV));
  slider.style.setProperty("--attr-max", String(maxV));
  slider.style.setProperty("--control-value", String(curV));
  if (formattedText) slider.setAttribute("aria-valuetext", formattedText);
}

function arrayBufferToBase64(buf) {
  const bytes = new Uint8Array(buf);
  const chunk = 0x8000;
  let bin = "";
  for (let i = 0; i < bytes.length; i += chunk) {
    bin += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return window.btoa(bin);
}

function base64ToUint8Array(b64) {
  const bin = window.atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

function switchPgSubTab(tabKey) {
  activePgTab = tabKey;
  const map = {
    duel: ["pgTabDuel", "pgPaneDuel"],
    replay: ["pgTabReplay", "pgPaneReplay"],
    packs: ["pgTabPacks", "pgPanePacks"],
    theme: ["pgTabTheme", "pgPaneTheme"],
  };
  for (const [k, [btnId, paneId]] of Object.entries(map)) {
    const active = k === tabKey;
    const btn = $(btnId);
    const pane = $(paneId);
    if (btn) {
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
      if (active) btn.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
    if (pane) {
      pane.hidden = !active;
    }
  }
  if (tabKey === "replay") drawSplineCanvas();
  if (tabKey === "theme") drawHotasCurveSvg();
}

// --- Populate Selectors & Custom Pack Checklist from Catalogue ---

function populateProvingFromCatalogue(cat) {
  if (!cat) return;
  const fillMapSelect = (selId, mapObj, preferred) => {
    const sel = $(selId);
    if (!sel) return;
    const prev = preferred || sel.value;
    sel.replaceChildren();
    const keys = Object.keys(mapObj || {}).sort((a, b) => {
      const sa = Boolean(mapObj[a]?.is_stock);
      const sb = Boolean(mapObj[b]?.is_stock);
      if (sa !== sb) return sa ? 1 : -1;
      return a.localeCompare(b);
    });
    for (const k of keys) {
      const it = mapObj[k];
      const tag = it?.is_stock ? "STOCK" : "CUSTOM";
      const opt = document.createElement("option");
      opt.value = k;
      opt.textContent = `[${tag}] ${it?.title || k} (${k})`;
      sel.appendChild(opt);
    }
    if (prev && keys.includes(prev)) sel.value = prev;
    else if (keys.includes("corvette_escort")) sel.value = "corvette_escort";
  };

  fillMapSelect("pgAlphaHull", cat.hulls, $("pgAlphaHull")?.value || "corvette_escort");
  fillMapSelect("pgBetaHull", cat.hulls, $("pgBetaHull")?.value || "corvette_escort");
  fillMapSelect("pgAlphaWingHull", cat.hulls, $("pgAlphaWingHull")?.value || "morrigan_patrol");
  fillMapSelect("pgBetaWingHull", cat.hulls, $("pgBetaWingHull")?.value || "morrigan_patrol");
  fillMapSelect("pgAlphaLoadout", cat.loadouts, $("pgAlphaLoadout")?.value || "standard");
  fillMapSelect("pgBetaLoadout", cat.loadouts, $("pgBetaLoadout")?.value || "standard");
  fillMapSelect("pgAttrPack", cat.attributes, $("pgAttrPack")?.value || "stock_canonical");

  if (cat.pack_sync) {
    $("pgMetricPacks").textContent = `${cat.pack_sync.active_pack_count} ACTIVE`;
    $("pgMetricSyncHash").textContent = String(cat.content_hash || "--");
  }

  renderPackChecklist(cat);
}

function renderPackChecklist(cat) {
  const box = $("pkChecklistBox");
  if (!box || !cat) return;
  const groups = [
    ["hulls", cat.hulls],
    ["engines", cat.engines],
    ["weapons", cat.weapons],
    ["pdcs", cat.pdcs],
    ["loadouts", cat.loadouts],
    ["scenarios", cat.scenarios],
    ["campaigns", cat.campaigns],
    ["attributes", cat.attributes],
    ["catalogues", cat.catalogues],
    ["kitbash", cat.kitbash],
    ["themes", cat.themes],
    ["hotas", cat.hotas],
  ];

  const items = [];
  for (const [catKey, mapObj] of groups) {
    for (const [itemId, doc] of Object.entries(mapObj || {})) {
      if (doc?.is_stock) continue;
      items.push({ catKey, itemId, title: doc?.title || doc?.name || itemId });
    }
  }

  box.replaceChildren();
  if (items.length === 0) {
    setSafeMarkup(box, `<div style="color:var(--muted);font-family:var(--font-mono);font-size:11px;">No custom overlay items saved yet — create a custom ship, mission, star system, kitbash, or theme to package into a .ssv3pack!</div>`);
    return;
  }

  for (const it of items) {
    const lbl = document.createElement("label");
    lbl.className = "pk-check-item";
    setSafeMarkup(lbl, `
      <input type="checkbox" class="pk-item-cb" data-cat="${escapeHtml(it.catKey)}" data-id="${escapeHtml(it.itemId)}" checked>
      <span>[${escapeHtml(it.catKey.toUpperCase())}] ${escapeHtml(it.title)} (<code>${escapeHtml(it.itemId)}</code>)</span>
    `);
    box.appendChild(lbl);
  }
}

// --- 1. Proving Grounds Execution & SVG Telemetry Rendering ---

function applyDuelPreset(preset) {
  if (!preset) return;
  $("pgMode").value = preset.mode || "1v1";
  $("pgRangeM").value = String(preset.range_m || 3800);
  $("pgSeeds").value = String(preset.seeds || 8);
  $("pgMaxTicks").value = String(preset.max_ticks || 2400);
  $("pgDifficulty").value = preset.difficulty || "spacer";
  if ($("pgAlphaHull")) $("pgAlphaHull").value = preset.alpha_hull_id || "corvette_escort";
  if ($("pgAlphaWingHull")) $("pgAlphaWingHull").value = preset.alpha_wing_hull_id || "morrigan_patrol";
  if ($("pgAlphaLoadout")) $("pgAlphaLoadout").value = preset.alpha_loadout_id || "standard";
  if ($("pgAlphaDoctrine")) $("pgAlphaDoctrine").value = preset.alpha_doctrine || "AGGRESSIVE";
  if ($("pgBetaHull")) $("pgBetaHull").value = preset.beta_hull_id || "corvette_escort";
  if ($("pgBetaWingHull")) $("pgBetaWingHull").value = preset.beta_wing_hull_id || "morrigan_patrol";
  if ($("pgBetaLoadout")) $("pgBetaLoadout").value = preset.beta_loadout_id || "standard";
  if ($("pgBetaDoctrine")) $("pgBetaDoctrine").value = preset.beta_doctrine || "AGGRESSIVE";
  if ($("pgReplayId")) $("pgReplayId").value = preset.replay_id || "proving_duel_01";
}

async function loadAndApplyProvingPreset(presetKey) {
  if (!bridge()) return;
  const res = await bridge().apiCall("GET", "/api/v2/creator/proving/presets");
  const p = res.data?.presets?.[presetKey];
  if (p) {
    applyDuelPreset(p);
    setPgToast(`Loaded Proving Grounds preset: ${p.title}`);
  }
}

async function runProvingDuel() {
  if (!bridge()) return;
  const prog = $("pgWinProgress");
  if (prog) prog.removeAttribute("value"); // Indeterminate state while Monte Carlo pool runs
  $("pgWinProgressLbl").textContent = "SIMULATING 60 Hz SEEDS...";
  $("pgRunDuelBtn").disabled = true;

  const cfg = {
    mode: $("pgMode").value,
    range_m: Number($("pgRangeM").value || 3800),
    seeds: Number($("pgSeeds").value || 8),
    max_ticks: Number($("pgMaxTicks").value || 2400),
    difficulty: $("pgDifficulty").value,
    attribute_pack_id: $("pgAttrPack")?.value === "stock_canonical" ? "" : ($("pgAttrPack")?.value || ""),
    alpha_hull_id: $("pgAlphaHull").value,
    alpha_wing_hull_id: $("pgAlphaWingHull").value,
    alpha_loadout_id: $("pgAlphaLoadout").value,
    alpha_doctrine: $("pgAlphaDoctrine").value,
    beta_hull_id: $("pgBetaHull").value,
    beta_wing_hull_id: $("pgBetaWingHull").value,
    beta_loadout_id: $("pgBetaLoadout").value,
    beta_doctrine: $("pgBetaDoctrine").value,
    save_replay: Boolean($("pgSaveReplayCb").checked),
    replay_id: $("pgReplayId").value.trim().toLowerCase() || "proving_duel_01",
  };

  const res = await bridge().apiCall("POST", "/api/v2/creator/proving/run", { config: cfg });
  $("pgRunDuelBtn").disabled = false;

  if (!res.ok) {
    if (prog) prog.value = 0;
    $("pgWinProgressLbl").textContent = "SIMULATION REJECTED";
    $("pgCertBanner").textContent = `PROVING ERROR · ${res.data?.error || res.status}`;
    $("pgCertBanner").classList.add("invalid");
    setPgToast(`Proving Grounds failed: ${res.data?.error || res.status}`, true);
    return;
  }

  lastDuelReport = res.data;
  renderDuelReport(lastDuelReport);
  await refreshSavedReplays(lastDuelReport.replay?.replay_id);
  setPgToast(
    `Completed ${lastDuelReport.seeds_run}-seed Monte Carlo duel in ${lastDuelReport.elapsed_s}s — Alpha ${lastDuelReport.alpha_win_rate_pct}% vs Beta ${lastDuelReport.beta_win_rate_pct}% (Median TTK ${lastDuelReport.median_ttk_s}s).`
  );
}

function renderDuelReport(rep) {
  if (!rep) return;
  const prog = $("pgWinProgress");
  if (prog) prog.value = Number(rep.alpha_win_rate_pct || 0);
  $("pgWinProgressLbl").textContent =
    `ALPHA ${rep.alpha_win_rate_pct}% · BETA ${rep.beta_win_rate_pct}% · DRAW ${rep.draw_rate_pct}% (${rep.elapsed_s}s)`;

  $("pgCertBanner").textContent =
    `VERIFIED · ${rep.seeds_run} SEEDS · REP SEED #${rep.representative_seed} · MEDIAN TTK ${rep.median_ttk_s}s`;
  $("pgCertBanner").classList.remove("invalid");

  $("pgMetricWinSplit").textContent = `${rep.alpha_win_rate_pct}% / ${rep.beta_win_rate_pct}%`;
  $("pgMetricTtk").textContent = `${rep.median_ttk_s}s / ${rep.p95_ttk_s}s`;
  const aS = rep.alpha_summary || {};
  const bS = rep.beta_summary || {};
  $("pgMetricWeapons").textContent = `A:${aS.railgun_hit_pct}% R · ${aS.pdc_intercept_pct}% PDC`;
  $("pgMetricThermal").textContent = `A:${aS.peak_heatsink_k}K / B:${bS.peak_heatsink_k}K`;

  const compTbody = $("pgComparisonTbody");
  const rows = [
    ["Win Rate (%)", `${rep.alpha_win_rate_pct}% (${rep.alpha_wins}/${rep.seeds_run})`, `${rep.beta_win_rate_pct}% (${rep.beta_wins}/${rep.seeds_run})`],
    ["Railgun Hits / Fired", `${aS.railgun_hits}/${aS.railgun_fired} (${aS.railgun_hit_pct}%)`, `${bS.railgun_hits}/${bS.railgun_fired} (${bS.railgun_hit_pct}%)`],
    ["Torpedoes Launched", `${aS.torpedoes_launched}`, `${bS.torpedoes_launched}`],
    ["PDC Torp Intercepts", `${aS.pdc_intercepts}/${aS.incoming_salvos} (${aS.pdc_intercept_pct}%)`, `${bS.pdc_intercepts}/${bS.incoming_salvos} (${bS.pdc_intercept_pct}%)`],
    ["Peak Heatsink / Thermal Trips", `${aS.peak_heatsink_k} K (${aS.thermal_trip_rate_pct}% trips)`, `${bS.peak_heatsink_k} K (${bS.thermal_trip_rate_pct}% trips)`],
    ["Mean Propellant Burned", `${aS.mean_fuel_used_kg} kg`, `${bS.mean_fuel_used_kg} kg`],
    ["Min Flip-and-Burn Margin", `${aS.mean_min_flip_margin_m} m`, `${bS.mean_min_flip_margin_m} m`],
    ["Mean Surviving Subsystem HP", `${aS.mean_surviving_health_pct}%`, `${bS.mean_surviving_health_pct}%`],
  ];
  setSafeMarkup(compTbody, rows
    .map(
      ([lbl, av, bv]) =>
        `<tr><th scope="row">${escapeHtml(lbl)}</th><td style="color:var(--accent-teal);">${escapeHtml(av)}</td><td style="color:var(--accent-amber);">${escapeHtml(bv)}</td></tr>`
    )
    .join(""));

  const seedTbody = $("pgSeedsTbody");
  setSafeMarkup(seedTbody, (rep.seed_results || [])
    .map((sr) => {
      const wCol = sr.winner === "alpha" ? "var(--accent-green)" : sr.winner === "beta" ? "var(--accent-amber)" : "var(--muted)";
      const repBadge = sr.seed === rep.representative_seed ? " ★ REP" : "";
      return `<tr>
        <th scope="row">#${sr.seed}${escapeHtml(repBadge)}</th>
        <td style="color:${wCol};font-weight:700;">${escapeHtml(sr.winner.toUpperCase())}</td>
        <td>${sr.duration_s}s (${sr.ticks}t)</td>
        <td>${sr.min_range_m}m / ${sr.min_flip_margin_alpha_m}m</td>
        <td>${sr.alpha_health_pct}% / ${sr.beta_health_pct}%</td>
      </tr>`;
    })
    .join(""));

  drawTelemetrySvg(rep.representative_curve);
}

function drawTelemetrySvg(curve) {
  const svg = $("pgTelemetrySvg");
  if (!svg) return;
  const ticks = curve?.ticks || [];
  const ranges = curve?.range_m || [];
  const aHeat = curve?.alpha_heat_k || [];
  const bHeat = curve?.beta_heat_k || [];
  if (ticks.length < 2) {
    setSafeMarkup(svg, `<text x="20" y="92" fill="#8aa4c2" font-family="monospace" font-size="12">Click RUN MONTE CARLO PROVING DUEL to plot 60 Hz range &amp; heatsink trajectories.</text>`);
    return;
  }

  const W = 680;
  const H = 175;
  const padL = 48;
  const padR = 46;
  const padT = 22;
  const padB = 24;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;

  const maxT = Math.max(1, ...ticks);
  const maxR = Math.max(500, ...ranges);
  const minK = 280;
  const maxK = Math.max(500, ...aHeat, ...bHeat);

  const poly = (vals, lo, hi) =>
    vals
      .map((v, i) => {
        const x = padL + (ticks[i] / maxT) * plotW;
        const y = padT + plotH - ((v - lo) / Math.max(1, hi - lo)) * plotH;
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .join(" ");

  const rPts = poly(ranges, 0, maxR);
  const aPts = poly(aHeat, minK, maxK);
  const bPts = poly(bHeat, minK, maxK);

  setSafeMarkup(svg, `
    <rect x="${padL}" y="${padT}" width="${plotW}" height="${plotH}" fill="#050b16" stroke="#24354f"/>
    <polyline fill="none" stroke="#62f5a8" stroke-width="2" points="${rPts}"/>
    <polyline fill="none" stroke="#7ce8ff" stroke-width="1.8" stroke-dasharray="4 2" points="${aPts}"/>
    <polyline fill="none" stroke="#ffb275" stroke-width="1.8" stroke-dasharray="4 2" points="${bPts}"/>
    <text x="${padL}" y="14" fill="#62f5a8" font-family="monospace" font-size="10">RANGE (0–${Math.round(maxR)} m)</text>
    <text x="${padL + 175}" y="14" fill="#7ce8ff" font-family="monospace" font-size="10">ALPHA HEATSINK K</text>
    <text x="${padL + 325}" y="14" fill="#ffb275" font-family="monospace" font-size="10">BETA HEATSINK K (max ${Math.round(maxK)} K)</text>
    <text x="${padL}" y="${H - 6}" fill="#8aa4c2" font-family="monospace" font-size="10">t = 0s</text>
    <text x="${W - padR - 58}" y="${H - 6}" fill="#8aa4c2" font-family="monospace" font-size="10">t = ${(maxT / 60).toFixed(1)}s</text>
  `);
}

// --- 2. Replay Director & Catmull-Rom Spline Composer ---

function catmullScalar(p0, p1, p2, p3, u) {
  const u2 = u * u;
  const u3 = u2 * u;
  return 0.5 * (2 * p1 + (-p0 + p2) * u + (2 * p0 - 5 * p1 + 4 * p2 - p3) * u2 + (-p0 + 3 * p1 - 3 * p2 + p3) * u3);
}

function evaluateSplineJs(kfs, tick) {
  if (!kfs || kfs.length === 0) return { offset_m: [-38, 16, 44], look_offset_m: [0, 0, -6], fov_deg: 62 };
  const sorted = [...kfs].sort((a, b) => a.tick - b.tick);
  if (sorted.length === 1 || tick <= sorted[0].tick) return sorted[0];
  if (tick >= sorted[sorted.length - 1].tick) return sorted[sorted.length - 1];
  let seg = 0;
  for (let i = 0; i < sorted.length - 1; i++) {
    if (sorted[i].tick <= tick && tick <= sorted[i + 1].tick) {
      seg = i;
      break;
    }
  }
  const k1 = sorted[seg];
  const k2 = sorted[seg + 1];
  const k0 = sorted[Math.max(0, seg - 1)];
  const k3 = sorted[Math.min(sorted.length - 1, seg + 2)];
  const u = (tick - k1.tick) / Math.max(1e-4, k2.tick - k1.tick);
  return {
    offset_m: [0, 1, 2].map((a) => catmullScalar(k0.offset_m[a], k1.offset_m[a], k2.offset_m[a], k3.offset_m[a], u)),
    look_offset_m: [0, 1, 2].map((a) => catmullScalar(k0.look_offset_m[a], k1.look_offset_m[a], k2.look_offset_m[a], k3.look_offset_m[a], u)),
    fov_deg: catmullScalar(k0.fov_deg, k1.fov_deg, k2.fov_deg, k3.fov_deg, u),
  };
}

async function refreshSavedReplays(preferredId = "") {
  if (!bridge()) return;
  const res = await bridge().apiCall("GET", "/api/v2/creator/proving/replays");
  savedReplays = res.data?.replays || [];
  const sel = $("pgReplaySelect");
  if (!sel) return;
  const prev = preferredId || sel.value;
  sel.replaceChildren();
  if (savedReplays.length === 0) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "(No saved .jsonl replays yet — run a Proving Duel with Save Replay checked)";
    sel.appendChild(opt);
    drawSplineCanvas();
    return;
  }
  for (const r of savedReplays) {
    const opt = document.createElement("option");
    opt.value = r.replay_id;
    opt.textContent = `${r.title} (${r.replay_id} · ${r.duration_s}s · ${r.keyframe_count} KFs)`;
    sel.appendChild(opt);
  }
  sel.value = savedReplays.some((r) => r.replay_id === prev) ? prev : savedReplays[0].replay_id;
  await loadSelectedReplaySpline();
}

async function loadSelectedReplaySpline() {
  const rid = $("pgReplaySelect")?.value;
  if (!rid || !bridge()) return;
  const res = await bridge().apiCall("GET", `/api/v2/creator/proving/spline/${encodeURIComponent(rid)}`);
  if (res.ok && res.data?.spline) {
    currentSpline = res.data.spline;
    renderKeyframesTable();
    drawSplineCanvas();
  }
}

function renderKeyframesTable() {
  const tbody = $("pgKeyframesTbody");
  if (!tbody) return;
  const kfs = currentSpline?.keyframes || [];
  tbody.replaceChildren();
  if (kfs.length === 0) {
    setSafeMarkup(tbody, `<tr><td colspan="5" style="color:var(--muted);">No keyframes — click AUTO-GENERATE 4-SHOT FLYBY or + ADD CAMERA KEYFRAME.</td></tr>`);
    return;
  }
  kfs.forEach((kf, idx) => {
    const tr = document.createElement("tr");
    setSafeMarkup(tr, `
      <td>
        <input type="number" min="0" step="15" class="attr-num compact pg-kf-tick" data-idx="${idx}" value="${Number(kf.tick)}" aria-label="Keyframe ${idx + 1} tick">
        <span class="stock-ref">${escapeHtml(kf.label || `KF_${idx + 1}`)}</span>
      </td>
      <td>
        <div class="kb-vec3-inline">
          <input type="number" step="1" class="attr-num compact pg-kf-ox" data-idx="${idx}" value="${Number(kf.offset_m[0]).toFixed(1)}" aria-label="Keyframe ${idx + 1} offset X">
          <input type="number" step="1" class="attr-num compact pg-kf-oy" data-idx="${idx}" value="${Number(kf.offset_m[1]).toFixed(1)}" aria-label="Keyframe ${idx + 1} offset Y">
          <input type="number" step="1" class="attr-num compact pg-kf-oz" data-idx="${idx}" value="${Number(kf.offset_m[2]).toFixed(1)}" aria-label="Keyframe ${idx + 1} offset Z">
        </div>
      </td>
      <td>
        <div class="kb-vec3-inline">
          <input type="number" step="1" class="attr-num compact pg-kf-lx" data-idx="${idx}" value="${Number(kf.look_offset_m[0]).toFixed(1)}" aria-label="Keyframe ${idx + 1} look X">
          <input type="number" step="1" class="attr-num compact pg-kf-ly" data-idx="${idx}" value="${Number(kf.look_offset_m[1]).toFixed(1)}" aria-label="Keyframe ${idx + 1} look Y">
          <input type="number" step="1" class="attr-num compact pg-kf-lz" data-idx="${idx}" value="${Number(kf.look_offset_m[2]).toFixed(1)}" aria-label="Keyframe ${idx + 1} look Z">
        </div>
      </td>
      <td>
        <input type="number" min="25" max="110" step="1" class="attr-num compact pg-kf-fov" data-idx="${idx}" value="${Number(kf.fov_deg).toFixed(0)}" aria-label="Keyframe ${idx + 1} FOV">
      </td>
      <td>
        <button type="button" class="btn danger pg-kf-del" data-idx="${idx}" style="padding:3px 7px;font-size:10px;">DEL</button>
      </td>
    `);
    tbody.appendChild(tr);
  });

  tbody.querySelectorAll("input").forEach((inp) => {
    inp.addEventListener("input", () => {
      const i = Number(inp.dataset.idx);
      const row = inp.closest("tr");
      currentSpline.keyframes[i] = {
        ...currentSpline.keyframes[i],
        tick: Number(row.querySelector(".pg-kf-tick").value || 0),
        offset_m: [
          Number(row.querySelector(".pg-kf-ox").value || 0),
          Number(row.querySelector(".pg-kf-oy").value || 0),
          Number(row.querySelector(".pg-kf-oz").value || 0),
        ],
        look_offset_m: [
          Number(row.querySelector(".pg-kf-lx").value || 0),
          Number(row.querySelector(".pg-kf-ly").value || 0),
          Number(row.querySelector(".pg-kf-lz").value || 0),
        ],
        fov_deg: Number(row.querySelector(".pg-kf-fov").value || 62),
      };
      drawSplineCanvas();
    });
  });

  tbody.querySelectorAll(".pg-kf-del").forEach((btn) => {
    btn.addEventListener("click", () => {
      currentSpline.keyframes.splice(Number(btn.dataset.idx), 1);
      renderKeyframesTable();
      drawSplineCanvas();
    });
  });
}

function drawSplineCanvas() {
  const cv = $("pgSplineCanvas");
  if (!cv) return;
  const ctx = cv.getContext("2d");
  const W = cv.width;
  const H = cv.height;
  ctx.fillStyle = "#030711";
  ctx.fillRect(0, 0, W, H);

  const cx = W * 0.5;
  const cy = H * 0.5;
  const kfs = [...(currentSpline?.keyframes || [])].sort((a, b) => a.tick - b.tick);
  let maxSpan = 60;
  for (const k of kfs) {
    maxSpan = Math.max(maxSpan, Math.abs(k.offset_m[0]) * 1.25, Math.abs(k.offset_m[2]) * 1.25);
  }
  const ppm = Math.min((W * 0.44) / maxSpan, (H * 0.42) / maxSpan);
  const toPx = (x, z) => ({ x: cx + x * ppm, y: cy + z * ppm });

  // Ship silhouette at origin (facing -Z up on canvas)
  ctx.strokeStyle = "rgba(124,232,255,0.22)";
  ctx.beginPath();
  ctx.arc(cx, cy, 40 * ppm, 0, Math.PI * 2);
  ctx.stroke();

  ctx.fillStyle = "rgba(124,232,255,0.35)";
  ctx.strokeStyle = "#7ce8ff";
  ctx.beginPath();
  ctx.moveTo(cx, cy - 18);
  ctx.lineTo(cx + 8, cy + 14);
  ctx.lineTo(cx - 8, cy + 14);
  ctx.closePath();
  ctx.fill();
  ctx.stroke();

  if (kfs.length >= 2) {
    const t0 = kfs[0].tick;
    const t1 = kfs[kfs.length - 1].tick;
    ctx.strokeStyle = "#d6a4ff";
    ctx.lineWidth = 2;
    ctx.beginPath();
    for (let s = 0; s <= 64; s++) {
      const t = t0 + ((t1 - t0) * s) / 64;
      const pose = evaluateSplineJs(kfs, t);
      const pt = toPx(pose.offset_m[0], pose.offset_m[2]);
      if (s === 0) ctx.moveTo(pt.x, pt.y);
      else ctx.lineTo(pt.x, pt.y);
    }
    ctx.stroke();
  }

  ctx.font = "700 10px 'JetBrains Mono', monospace";
  kfs.forEach((k, idx) => {
    const pt = toPx(k.offset_m[0], k.offset_m[2]);
    const lk = toPx(k.look_offset_m[0], k.look_offset_m[2]);
    ctx.strokeStyle = "rgba(255,178,117,0.45)";
    ctx.setLineDash([3, 3]);
    ctx.beginPath();
    ctx.moveTo(pt.x, pt.y);
    ctx.lineTo(lk.x, lk.y);
    ctx.stroke();
    ctx.setLineDash([]);

    ctx.fillStyle = "#ffb275";
    ctx.beginPath();
    ctx.moveTo(pt.x, pt.y - 6);
    ctx.lineTo(pt.x + 6, pt.y);
    ctx.lineTo(pt.x, pt.y + 6);
    ctx.lineTo(pt.x - 6, pt.y);
    ctx.closePath();
    ctx.fill();
    ctx.fillText(`#${idx + 1} t=${k.tick} (${k.fov_deg}°)`, pt.x + 8, pt.y - 4);
  });

  ctx.fillStyle = "#8aa4c2";
  ctx.fillText(`REPLAY DIRECTOR · CATMULL-ROM SPLINE (TOP X–Z) · ${kfs.length} KEYFRAMES`, 10, 16);
}

// --- 3. .ssv3pack Mod Bundle Builder & Quarantine Manager ---

async function refreshPacksStatus() {
  if (!bridge()) return;
  const res = await bridge().apiCall("GET", "/api/v2/creator/packs/list");
  if (!res.ok) return;
  packsStatus = res.data;
  const activeCount = (packsStatus.installed_packs || []).filter((p) => p.enabled !== false).length;
  $("pgMetricPacks").textContent = `${activeCount} ACTIVE / ${(packsStatus.quarantined_packs || []).length} QUAR`;
  $("pgMetricSyncHash").textContent = String(packsStatus.content_hash || "--");

  const instTbody = $("pkInstalledTbody");
  const packs = packsStatus.installed_packs || [];
  if (packs.length === 0) {
    setSafeMarkup(instTbody, `<tr><td colspan="5" style="color:var(--muted);">No .ssv3pack bundles installed yet.</td></tr>`);
  } else {
    setSafeMarkup(instTbody, packs
      .map((p) => {
        const en = p.enabled !== false;
        const sha = String(p.archive_sha256 || "").slice(0, 12);
        return `<tr>
          <th scope="row">${escapeHtml(p.title || p.pack_id)}<span class="stock-ref">${escapeHtml(p.pack_id)} · by ${escapeHtml(p.author || "Commander")}</span></th>
          <td>v${escapeHtml(p.version)} · ${Number(p.file_count || 0)} files</td>
          <td><code>${escapeHtml(sha)}…</code></td>
          <td style="color:${en ? "var(--accent-green)" : "var(--accent-amber)"};font-weight:700;">${en ? "ENABLED" : "DISABLED"}</td>
          <td>
            <div class="btn-row">
              <button type="button" class="btn pk-toggle-btn" data-id="${escapeHtml(p.pack_id)}" data-en="${en ? "0" : "1"}" style="padding:3px 7px;font-size:10px;">${en ? "DISABLE" : "ENABLE"}</button>
              <button type="button" class="btn teal pk-dl-btn" data-id="${escapeHtml(p.pack_id)}" style="padding:3px 7px;font-size:10px;">DOWNLOAD</button>
              <button type="button" class="btn danger pk-uninst-btn" data-id="${escapeHtml(p.pack_id)}" style="padding:3px 7px;font-size:10px;">UNINSTALL</button>
            </div>
          </td>
        </tr>`;
      })
      .join(""));

    instTbody.querySelectorAll(".pk-toggle-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const pid = btn.dataset.id;
        const nextEn = btn.dataset.en === "1";
        const r = await bridge().apiCall("POST", "/api/v2/creator/packs/toggle", { pack_id: pid, enabled: nextEn });
        if (!r.ok) {
          setPgToast(`Toggle failed: ${r.data?.error || r.status}`, true);
          return;
        }
        await bridge().reloadCatalogue();
        await refreshPacksStatus();
        setPgToast(`${nextEn ? "Enabled" : "Disabled"} pack '${pid}' (HASH ${r.data.content_hash}).`);
      });
    });

    instTbody.querySelectorAll(".pk-dl-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const pid = btn.dataset.id;
        const r = await bridge().apiCall("GET", `/api/v2/creator/packs/download/${encodeURIComponent(pid)}`);
        if (!r.ok || !r.data?.content_b64) {
          setPgToast(`Download failed: ${r.data?.error || r.status}`, true);
          return;
        }
        const bytes = base64ToUint8Array(r.data.content_b64);
        const blob = new Blob([bytes], { type: "application/octet-stream" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = r.data.filename || `${pid}.ssv3pack`;
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(url);
        setPgToast(`Downloaded '${r.data.filename}' (SHA-256 ${r.data.archive_sha256.slice(0, 16)}…).`);
      });
    });

    instTbody.querySelectorAll(".pk-uninst-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const pid = btn.dataset.id;
        const r = await bridge().apiCall("DELETE", `/api/v2/creator/packs/${encodeURIComponent(pid)}`);
        if (!r.ok) {
          setPgToast(`Uninstall failed: ${r.data?.error || r.status}`, true);
          return;
        }
        await bridge().reloadCatalogue();
        await refreshPacksStatus();
        setPgToast(`Uninstalled pack '${pid}'.`);
      });
    });
  }

  const qTbody = $("pkQuarantineTbody");
  const quars = packsStatus.quarantined_packs || [];
  if (quars.length === 0) {
    setSafeMarkup(qTbody, `<tr><td colspan="3" style="color:var(--accent-green);">0 quarantined archives — zero malicious or corrupt imports detected.</td></tr>`);
  } else {
    setSafeMarkup(qTbody, quars
      .map(
        (q) =>
          `<tr><th scope="row">${escapeHtml(q.source_filename)}</th><td style="color:var(--danger);">${escapeHtml(q.reason)}</td><td>${Number(q.archive_bytes || 0)} B</td></tr>`
      )
      .join(""));
  }
}

async function buildCurrentPack() {
  if (!bridge()) return;
  const include = {};
  document.querySelectorAll(".pk-item-cb:checked").forEach((cb) => {
    const cat = cb.dataset.cat;
    const id = cb.dataset.id;
    if (!include[cat]) include[cat] = [];
    include[cat].push(id);
  });

  const spec = {
    pack_id: $("pkId").value.trim().toLowerCase(),
    title: $("pkTitle").value.trim(),
    version: $("pkVersion").value.trim(),
    author: $("pkAuthor").value.trim(),
    description: $("pkDesc").value.trim(),
    include,
  };
  const res = await bridge().apiCall("POST", "/api/v2/creator/packs/build", { pack: spec });
  if (!res.ok) {
    setPgToast(`Pack build rejected: ${res.data?.error_friendly || res.data?.error || res.status}`, true);
    return;
  }
  await bridge().reloadCatalogue();
  await refreshPacksStatus();
  setPgToast(
    `Built & registered '${res.data.pack_id}.ssv3pack' v${res.data.version} (${res.data.archive_bytes} B · SHA-256 ${res.data.archive_sha256.slice(0, 16)}…)!`
  );
}

async function installUploadedPack() {
  if (!bridge()) return;
  const file = $("pkFileInput")?.files?.[0];
  if (!file) {
    setPgToast("Choose a .ssv3pack archive file first.", true);
    return;
  }
  const buf = await file.arrayBuffer();
  const b64 = arrayBufferToBase64(buf);
  const res = await bridge().apiCall("POST", "/api/v2/creator/packs/install", {
    filename: file.name,
    content_b64: b64,
  });
  await refreshPacksStatus();
  if (!res.ok) {
    setPgToast(`QUARANTINED '${file.name}': ${res.data?.error_friendly || res.data?.error || res.status}`, true);
    return;
  }
  await bridge().reloadCatalogue();
  setPgToast(`Verified & installed '${res.data.pack_id}' v${res.data.version} (${res.data.file_count} files · HASH ${res.data.content_hash})!`);
}

async function installStarterPack() {
  if (!bridge()) return;
  const res = await bridge().apiCall("POST", "/api/v2/creator/starter-pack/install", { overwrite: true });
  if (!res.ok) {
    setPgToast(`Starter pack install failed: ${res.data?.error || res.status}`, true);
    return;
  }
  await bridge().reloadCatalogue();
  await refreshPacksStatus();
  const hulls = (res.data.installed_hulls || []).length;
  const scens = (res.data.installed_scenarios || []).length;
  setPgToast(`Installed Outer Frontier Starter Pack (${hulls} hulls, ${scens} missions · HASH ${res.data.content_hash})!`);
}

// --- 4. Theme & HOTAS Curve Studio ---

function drawHotasCurveSvg() {
  const svg = $("htCurveSvg");
  if (!svg) return;
  const dz = Number($("htDeadzoneSlider")?.value || 0.04);
  const expo = Number($("htExpoSlider")?.value || 0.42);
  const W = 680;
  const H = 140;
  const padL = 44;
  const padR = 24;
  const padT = 16;
  const padB = 22;
  const pW = W - padL - padR;
  const pH = H - padT - padB;

  const pts = [];
  for (let i = 0; i <= 50; i++) {
    const x = i / 50;
    let y = 0;
    if (x > dz) {
      const u = (x - dz) / Math.max(1e-4, 1 - dz);
      y = (1 - expo) * u + expo * u * u * u;
    }
    const px = padL + x * pW;
    const py = padT + pH - y * pH;
    pts.push(`${px.toFixed(1)},${py.toFixed(1)}`);
  }
  const dzX = padL + dz * pW;
  setSafeMarkup(svg, `
    <rect x="${padL}" y="${padT}" width="${pW}" height="${pH}" fill="#050b16" stroke="#24354f"/>
    <line x1="${dzX.toFixed(1)}" y1="${padT}" x2="${dzX.toFixed(1)}" y2="${padT + pH}" stroke="#ffb275" stroke-dasharray="3 3"/>
    <polyline fill="none" stroke="#7ce8ff" stroke-width="2.2" points="${pts.join(" ")}"/>
    <text x="${padL + 6}" y="${padT + 14}" fill="#7ce8ff" font-family="monospace" font-size="10">DEADZONE ${(dz * 100).toFixed(0)}% · EXPO ${expo.toFixed(2)}</text>
    <text x="${padL}" y="${H - 5}" fill="#8aa4c2" font-family="monospace" font-size="10">STICK DEFLECTION 0% → 100%</text>
  `);
}

function wireColorPairSimple(pickerId, textId) {
  const p = $(pickerId);
  const t = $(textId);
  p?.addEventListener("input", () => {
    if (t) t.value = p.value;
  });
  t?.addEventListener("change", () => {
    if (/^#[0-9a-fA-F]{6}$/.test(t.value.trim()) && p) p.value = t.value.trim();
  });
}

function wireProvingEvents() {
  const tabBtns = Array.from(document.querySelectorAll("#provingMain .sub-tab"));
  tabBtns.forEach((btn, idx) => {
    btn.addEventListener("click", () => switchPgSubTab(btn.dataset.pgtab));
    btn.addEventListener("keydown", (ev) => {
      if (ev.key === "ArrowRight" || ev.key === "ArrowLeft") {
        ev.preventDefault();
        const nextIdx = (idx + (ev.key === "ArrowRight" ? 1 : tabBtns.length - 1)) % tabBtns.length;
        tabBtns[nextIdx].focus();
        switchPgSubTab(tabBtns[nextIdx].dataset.pgtab);
      }
    });
  });

  $("pgPresetMirrorBtn")?.addEventListener("click", () => loadAndApplyProvingPreset("corvette_mirror_1v1"));
  $("pgPresetBastionBtn")?.addEventListener("click", () => loadAndApplyProvingPreset("bastion_vs_corvette_1v1"));
  $("pgPresetStealthBtn")?.addEventListener("click", () => loadAndApplyProvingPreset("stealth_ambush_1v1"));
  $("pgPreset2v2Btn")?.addEventListener("click", () => loadAndApplyProvingPreset("squadron_2v2_brawl"));

  $("pgRunDuelBtn")?.addEventListener("click", runProvingDuel);
  $("pgQuickRunBtn")?.addEventListener("click", runProvingDuel);

  // Replay Director events
  $("pgReplaySelect")?.addEventListener("change", loadSelectedReplaySpline);
  $("pgReloadReplaysBtn")?.addEventListener("click", () => refreshSavedReplays());
  $("pgAddKfBtn")?.addEventListener("click", () => {
    const kfs = currentSpline.keyframes || [];
    const lastT = kfs.length > 0 ? Number(kfs[kfs.length - 1].tick) + 120 : 60;
    const ang = kfs.length * 1.1;
    kfs.push({
      tick: lastT,
      offset_m: [Number((Math.sin(ang) * 48).toFixed(1)), 18, Number((Math.cos(ang) * 48).toFixed(1))],
      look_offset_m: [0, 0, -6],
      fov_deg: 58,
      label: `SHOT_${kfs.length + 1}`,
    });
    currentSpline.keyframes = kfs;
    renderKeyframesTable();
    drawSplineCanvas();
  });
  $("pgAutoSplineBtn")?.addEventListener("click", () => {
    const rid = $("pgReplaySelect")?.value || "proving_duel_01";
    const meta = savedReplays.find((r) => r.replay_id === rid);
    const endT = Math.max(120, Number(meta?.ticks || 600));
    currentSpline = {
      replay_id: rid,
      keyframes: [
        { tick: 1, offset_m: [-42, 16, 52], look_offset_m: [0, 0, -12], fov_deg: 66, label: "BOW_ESTABLISH" },
        { tick: Math.round(endT * 0.32), offset_m: [55, 24, -12], look_offset_m: [0, 1.5, -16], fov_deg: 54, label: "FLANK_SALVO" },
        { tick: Math.round(endT * 0.68), offset_m: [22, -12, -50], look_offset_m: [0, 0, 8], fov_deg: 48, label: "PROW_RAIL_CLOSE" },
        { tick: endT, offset_m: [-64, 48, 60], look_offset_m: [0, 0, 0], fov_deg: 64, label: "TACTICAL_OUTRO" },
      ],
    };
    renderKeyframesTable();
    drawSplineCanvas();
  });
  $("pgSaveSplineBtn")?.addEventListener("click", async () => {
    const rid = $("pgReplaySelect")?.value || currentSpline.replay_id;
    if (!rid || !bridge()) {
      setPgToast("Run a Proving Duel with Save Replay first.", true);
      return;
    }
    const res = await bridge().apiCall("POST", `/api/v2/creator/proving/spline/${encodeURIComponent(rid)}`, {
      spline: currentSpline,
    });
    if (!res.ok) {
      setPgToast(`Spline save failed: ${res.data?.error || res.status}`, true);
      return;
    }
    await refreshSavedReplays(rid);
    setPgToast(`Saved Catmull-Rom camera spline (${res.data.spline.keyframes.length} keyframes) to ${rid}.cam.json!`);
  });
  $("pgLaunchReplayBtn")?.addEventListener("click", async () => {
    const rid = $("pgReplaySelect")?.value;
    if (!rid || !bridge()) {
      setPgToast("Select a saved .jsonl replay first.", true);
      return;
    }
    const res = await bridge().apiCall("POST", "/api/v2/creator/proving/launch-replay", { replay_id: rid });
    if (!res.ok) {
      setPgToast(`Replay launch failed: ${res.data?.error || res.status}`, true);
      return;
    }
    setPgToast(`Launched Godot 3D Replay Director (PID ${res.data.launched_pid}) for '${rid}'!`);
  });

  // Pack Manager events
  $("pkSelectAllBtn")?.addEventListener("click", () => {
    document.querySelectorAll(".pk-item-cb").forEach((cb) => {
      cb.checked = true;
    });
  });
  $("pkSelectNoneBtn")?.addEventListener("click", () => {
    document.querySelectorAll(".pk-item-cb").forEach((cb) => {
      cb.checked = false;
    });
  });
  $("pkBuildBtn")?.addEventListener("click", buildCurrentPack);
  $("pkInstallBtn")?.addEventListener("click", installUploadedPack);
  $("pkInstallStarterBtn")?.addEventListener("click", installStarterPack);

  // Theme & HOTAS Studio events
  wireColorPairSimple("thBgPanelPicker", "thBgPanelHex");
  wireColorPairSimple("thInkPicker", "thInkHex");
  wireColorPairSimple("thTealPicker", "thTealHex");
  wireColorPairSimple("thAmberPicker", "thAmberHex");

  const loadThemePreset = async (kind) => {
    const res = await bridge()?.apiCall("GET", `/api/v2/creator/themes/preset/${kind}`);
    const t = res?.data?.theme;
    if (!t) return;
    $("thId").value = t.theme_id;
    $("thTitle").value = t.title;
    $("thBgPanelHex").value = t.bg_panel;
    $("thBgPanelPicker").value = t.bg_panel;
    $("thInkHex").value = t.ink;
    $("thInkPicker").value = t.ink;
    $("thTealHex").value = t.accent_teal;
    $("thTealPicker").value = t.accent_teal;
    $("thAmberHex").value = t.accent_amber;
    $("thAmberPicker").value = t.accent_amber;
  };
  $("thPresetMcrnBtn")?.addEventListener("click", () => loadThemePreset("mcrn_amber_glass"));
  $("thPresetBelterBtn")?.addEventListener("click", () => loadThemePreset("belter_high_contrast"));
  $("thPresetUnnBtn")?.addEventListener("click", () => loadThemePreset("unn_cobalt"));

  $("thPreviewBtn")?.addEventListener("click", () => {
    const rootStyle = document.documentElement.style;
    rootStyle.setProperty("--bg-panel", $("thBgPanelHex").value);
    rootStyle.setProperty("--ink", $("thInkHex").value);
    rootStyle.setProperty("--accent-teal", $("thTealHex").value);
    rootStyle.setProperty("--accent-amber", $("thAmberHex").value);
    setPgToast(`Applied live CSS preview for '${$("thTitle").value}'.`);
  });
  $("thResetCssBtn")?.addEventListener("click", () => {
    const rootStyle = document.documentElement.style;
    ["--bg-panel", "--ink", "--accent-teal", "--accent-amber"].forEach((k) => rootStyle.removeProperty(k));
    setPgToast("Restored stock Expanse Glass CSS tokens.");
  });
  $("thSaveBtn")?.addEventListener("click", async () => {
    const res = await bridge()?.apiCall("POST", "/api/v2/creator/themes/save", {
      theme: {
        theme_id: $("thId").value.trim().toLowerCase(),
        title: $("thTitle").value.trim(),
        bg_panel: $("thBgPanelHex").value.trim(),
        ink: $("thInkHex").value.trim(),
        accent_teal: $("thTealHex").value.trim(),
        accent_amber: $("thAmberHex").value.trim(),
      },
    });
    if (!res?.ok) {
      setPgToast(`Theme save rejected: ${res?.data?.error || res?.status}`, true);
      return;
    }
    await bridge().reloadCatalogue();
    setPgToast(`Saved WCAG-verified theme '${res.data.item_id}' (ink contrast ${res.data.metrics?.ink_contrast_ratio}:1)!`);
  });

  ["htDeadzoneSlider", "htExpoSlider"].forEach((id) => {
    const sl = $(id);
    sl?.addEventListener("input", () => {
      const txt = Number(sl.value).toFixed(2);
      if (id === "htDeadzoneSlider") $("htDeadzoneVal").textContent = txt;
      else $("htExpoVal").textContent = txt;
      syncRangeSliderCss(sl, txt);
      drawHotasCurveSvg();
    });
  });

  $("htSaveBtn")?.addEventListener("click", async () => {
    const res = await bridge()?.apiCall("POST", "/api/v2/creator/hotas/save", {
      hotas: {
        profile_id: $("htId").value.trim().toLowerCase(),
        title: $("htTitle").value.trim(),
        layout: $("htLayout").value,
        pitch_deadzone: Number($("htDeadzoneSlider").value || 0.04),
        yaw_deadzone: Number($("htDeadzoneSlider").value || 0.04),
        attitude_expo: Number($("htExpoSlider").value || 0.42),
      },
    });
    if (!res?.ok) {
      setPgToast(`HOTAS profile rejected: ${res?.data?.error || res?.status}`, true);
      return;
    }
    await bridge().reloadCatalogue();
    setPgToast(`Saved HOTAS profile '${res.data.item_id}' to content/hotas/${res.data.item_id}.json!`);
  });

  // Right-hand exports
  $("pgViewSyncBtn")?.addEventListener("click", async () => {
    const res = await bridge()?.apiCall("GET", "/api/v2/creator/packs/sync-manifest");
    if (res?.ok) bridge().openJsonModal(res.data);
  });
  $("pgExportReportBtn")?.addEventListener("click", () => {
    if (lastDuelReport && bridge()) bridge().openJsonModal(lastDuelReport);
    else setPgToast("Run a Proving Grounds duel first to export its JSON telemetry.", true);
  });
}

window.__ssv3ProvingStudio = {
  async onActivated() {
    const cat = bridge()?.getCatalogue();
    if (cat) populateProvingFromCatalogue(cat);
    syncRangeSliderCss($("htDeadzoneSlider"), $("htDeadzoneVal")?.textContent || "0.04");
    syncRangeSliderCss($("htExpoSlider"), $("htExpoVal")?.textContent || "0.42");
    drawTelemetrySvg(lastDuelReport?.representative_curve || null);
    drawHotasCurveSvg();
    await refreshSavedReplays();
    await refreshPacksStatus();
  },
  onCatalogueUpdated(cat) {
    populateProvingFromCatalogue(cat);
  },
};

wireProvingEvents();
const initHashCs08 = new URLSearchParams(window.location.hash ? window.location.hash.slice(1) : "");
const initQueryCs08 = new URLSearchParams(window.location.search);
if ((initHashCs08.get("suite") || initQueryCs08.get("suite")) === "cs08") {
  setTimeout(() => $("suiteTabCs08")?.click(), 80);
}
