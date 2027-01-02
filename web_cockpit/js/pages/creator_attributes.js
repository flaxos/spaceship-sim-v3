// Spaceship Sim V3 — CS-05 Attribute, AI & Economy Data Studio (/creator#suite=cs05 · ADR-100)
// Zero-build ES module talking to /api/v2/creator/attributes/* and /api/v2/creator/economy/simulate.
import { setSafeMarkup } from "../safe_dom.js";

const $ = (id) => document.getElementById(id);
const bridge = () => window.__ssv3CreatorBridge;

const CANONICAL_FACTIONS = ["tycho_union", "ceres_combine", "pallas_syndicate", "coalition_navy"];
const DIFFICULTY_KEYS = ["rookie", "spacer", "belter_hardcore"];
const REGION_COLORS = {
  mercury_venus: "#ffb275",
  earth_moon: "#7ce8ff",
  mars: "#fd826b",
  belt: "#62f5a8",
  jupiter: "#d6a4ff",
  saturn: "#ffe082",
  uranus: "#80deea",
  neptune: "#90caf9",
  pluto_outer: "#b0bec5",
};

let stockBaseline = null;
let currentPack = null;
let lastDiffs = [];
let lastMetrics = null;
let lastEconSim = null;
let activeAttrTab = "factions";
let validateDebounce = null;

function setAttrToast(msg, isError = false) {
  const el = $("attrStatusToast");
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
  const pct = maxV > minV ? ((curV - minV) / (maxV - minV)) * 100 : 0;
  slider.style.setProperty("--progress", `${Math.max(0, Math.min(100, pct)).toFixed(2)}%`);
  if (formattedText) {
    slider.setAttribute("aria-valuetext", formattedText);
  }
}

function deepClone(obj) {
  return JSON.parse(JSON.stringify(obj));
}

function switchAttrSubTab(tabKey) {
  activeAttrTab = tabKey;
  const map = {
    factions: "attrPaneFactions",
    balance: "attrPaneBalance",
    ai: "attrPaneAi",
    economy: "attrPaneEconomy",
    simulator: "attrPaneSimulator",
  };
  document.querySelectorAll("#attributesMain .sub-tab").forEach((btn) => {
    const active = btn.dataset.attrTab === tabKey;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", active ? "true" : "false");
  });
  for (const [k, paneId] of Object.entries(map)) {
    $(paneId)?.classList.toggle("hidden", k !== tabKey);
  }
  if (tabKey === "simulator" && lastEconSim) {
    renderEconomySparklines(lastEconSim);
  }
}

function populatePackSelector(cat) {
  const sel = $("attrPackSelect");
  if (!sel) return;
  const packs = cat?.attributes || {};
  const prev = sel.value;
  sel.replaceChildren();
  const ids = Object.keys(packs).sort((a, b) => {
    const sa = Boolean(packs[a]?.is_stock);
    const sb = Boolean(packs[b]?.is_stock);
    if (sa !== sb) return sa ? 1 : -1;
    return a.localeCompare(b);
  });
  for (const pid of ids) {
    const info = packs[pid];
    const opt = document.createElement("option");
    opt.value = pid;
    const badge = info?.is_stock ? "STOCK" : `CUSTOM · ${info?.modified_count ?? 0} Δ`;
    opt.textContent = `[${badge}] ${info?.title || pid} (${pid})`;
    sel.appendChild(opt);
  }
  if (prev && packs[prev]) {
    sel.value = prev;
  }
}

// --- Render Authoring Panes from currentPack ---

function renderFactionsPane() {
  if (!currentPack || !stockBaseline) return;
  const tbody = $("attrFactionsTbody");
  const matrixBody = $("attrStandingMatrixTbody");
  const matrixHead = $("attrStandingMatrixThead");
  if (!tbody || !matrixBody || !matrixHead) return;

  const factions = currentPack.factions || {};
  const fids = Object.keys(factions).sort();

  tbody.replaceChildren();
  for (const fid of fids) {
    const f = factions[fid];
    const s = stockBaseline.factions?.[fid] || {};
    const tr = document.createElement("tr");
    setSafeMarkup(tr, `
      <th scope="row">${escapeHtml(f.title || fid)}<div class="cell-sub">${escapeHtml(fid)}</div></th>
      <td>
        <input type="number" class="attr-num" data-fpath="${fid}.initial_reputation" min="-100" max="100" step="5" value="${Number(f.initial_reputation ?? 0)}" aria-label="${escapeHtml(fid)} initial reputation">
        <span class="stock-ref">stock: ${s.initial_reputation ?? 0}</span>
      </td>
      <td>
        <input type="number" class="attr-num" data-fpath="${fid}.dock_access_min_rep" min="-100" max="50" step="5" value="${Number(f.dock_access_min_rep ?? -25)}" aria-label="${escapeHtml(fid)} dock access minimum reputation">
        <span class="stock-ref">stock: ${s.dock_access_min_rep ?? -25}</span>
      </td>
      <td>
        <input type="number" class="attr-num" data-fpath="${fid}.tariff_multiplier" min="0.50" max="2.50" step="0.05" value="${Number(f.tariff_multiplier ?? 1).toFixed(2)}" aria-label="${escapeHtml(fid)} tariff multiplier">
        <span class="stock-ref">stock: ${Number(s.tariff_multiplier ?? 1).toFixed(2)}×</span>
      </td>
    `);
    tbody.appendChild(tr);
  }

  // Standing Matrix Header
  setSafeMarkup(matrixHead, `<tr><th scope="col">FACTION</th>${fids
    .map((id) => `<th scope="col">${escapeHtml(id.replace("_", " ").toUpperCase())}</th>`)
    .join("")}</tr>`);

  const tableEl = matrixBody.closest("table");
  if (tableEl) {
    fids.forEach((id, idx) => {
      tableEl.style.setProperty(`--col-m-${idx + 2}`, `"${id.toUpperCase()}"`);
    });
  }

  matrixBody.replaceChildren();
  for (const rowId of fids) {
    const tr = document.createElement("tr");
    let cells = `<th scope="row">${escapeHtml(rowId)}</th>`;
    for (const colId of fids) {
      const val = Number(factions[rowId]?.relations?.[colId] ?? (rowId === colId ? 100 : 0));
      const tier = relationTier(val);
      if (rowId === colId) {
        cells += `<td><span class="pill teal">SELF (+100)</span></td>`;
      } else {
        cells += `<td>
          <input type="number" class="attr-num compact" data-rel="${rowId}:${colId}" min="-100" max="100" step="5" value="${val}" aria-label="Standing ${escapeHtml(rowId)} toward ${escapeHtml(colId)}">
          <span class="tier-badge tier-${tier.toLowerCase()}">${tier}</span>
        </td>`;
      }
    }
    setSafeMarkup(tr, cells);
    matrixBody.appendChild(tr);
  }

  tbody.querySelectorAll("input[data-fpath]").forEach((inp) => {
    inp.addEventListener("input", () => {
      const [fid, field] = inp.dataset.fpath.split(".");
      if (!currentPack.factions?.[fid]) return;
      currentPack.factions[fid][field] =
        field === "tariff_multiplier" ? Number(inp.value) : Math.round(Number(inp.value));
      scheduleAttrValidation();
    });
  });

  matrixBody.querySelectorAll("input[data-rel]").forEach((inp) => {
    inp.addEventListener("input", () => {
      const [rId, cId] = inp.dataset.rel.split(":");
      const v = Math.max(-100, Math.min(100, Math.round(Number(inp.value || 0))));
      if (currentPack.factions?.[rId]?.relations) {
        currentPack.factions[rId].relations[cId] = v;
      }
      const badge = inp.parentElement?.querySelector(".tier-badge");
      if (badge) {
        const t = relationTier(v);
        badge.textContent = t;
        badge.className = `tier-badge tier-${t.toLowerCase()}`;
      }
      scheduleAttrValidation();
    });
  });
}

function relationTier(score) {
  if (score >= 60) return "ALLIED";
  if (score >= 20) return "FRIENDLY";
  if (score > -20) return "NEUTRAL";
  if (score > -60) return "RIVAL";
  return "HOSTILE";
}

function renderBalancePane() {
  if (!currentPack || !stockBaseline) return;
  const dKey = $("attrDiffTierSelect")?.value || "spacer";
  const dObj = currentPack.difficulty_presets?.[dKey] || {};
  const sObj = stockBaseline.difficulty_presets?.[dKey] || {};
  const container = $("attrDiffSlidersBox");
  if (container) {
    const specs = [
      ["incoming_damage_scale", "Incoming Damage Scale", 0.25, 3.0, 0.05, "×"],
      ["outgoing_damage_scale", "Outgoing Damage Scale", 0.25, 3.0, 0.05, "×"],
      ["hostile_cooldown_scale", "Hostile Reload Cooldown", 0.4, 2.5, 0.05, "×"],
      ["sensor_range_scale", "Passive/Active Sensor Range", 0.5, 2.0, 0.05, "×"],
      ["payout_scale", "Contract & Salvage Payout", 0.25, 3.0, 0.05, "×"],
      ["g_stress_scale", "High-G Crew Stress Rate", 0.25, 2.5, 0.05, "×"],
    ];
    container.replaceChildren();
    for (const [field, label, minV, maxV, stepV, unit] of specs) {
      const val = Number(dObj[field] ?? 1.0);
      const stV = Number(sObj[field] ?? 1.0);
      const id = `attrSlider_${dKey}_${field}`;
      const row = document.createElement("div");
      row.className = "slider-card";
      setSafeMarkup(row, `
        <div class="slider-head">
          <label for="${id}">${escapeHtml(label)}</label>
          <span class="slider-readout"><strong id="${id}_val">${val.toFixed(2)}${unit}</strong> <span class="stock-ref">(stock ${stV.toFixed(2)}${unit})</span></span>
        </div>
        <input id="${id}" type="range" class="expanse-range" min="${minV}" max="${maxV}" step="${stepV}" value="${val}">
      `);
      container.appendChild(row);
      const sl = row.querySelector("input");
      syncRangeSliderCss(sl, `${val.toFixed(2)}${unit}`);
      sl.addEventListener("input", () => {
        const nv = Number(sl.value);
        currentPack.difficulty_presets[dKey][field] = Number(nv.toFixed(3));
        row.querySelector(`#${id}_val`).textContent = `${nv.toFixed(2)}${unit}`;
        syncRangeSliderCss(sl, `${nv.toFixed(2)}${unit}`);
        scheduleAttrValidation();
      });
    }
  }

  // Physiology & EW Sliders
  const physBox = $("attrPhysSlidersBox");
  if (physBox) {
    const pObj = currentPack.physiology_and_ew || {};
    const psObj = stockBaseline.physiology_and_ew || {};
    const pSpecs = [
      ["g_juice_tolerance_mult", "Acceleration Aid G-Tolerance Multiplier", 1.1, 2.5, 0.05, "×"],
      ["jammer_power_mw", "Active EM/IR Jammer Bus Draw", 0.4, 4.0, 0.05, " MW"],
      ["lidar_ping_energy_mj", "Active LIDAR Ping Capacitor Draw", 0.25, 5.0, 0.05, " MJ"],
      ["heatsink_margin_warn_k", "Heatsink Saturation Caution Margin", 10, 120, 5, " K"],
      ["spall_breach_chance_scale", "Kinetic Spall & Vac-Breach Scale", 0.25, 2.5, 0.05, "×"],
    ];
    physBox.replaceChildren();
    for (const [field, label, minV, maxV, stepV, unit] of pSpecs) {
      const val = Number(pObj[field] ?? psObj[field] ?? 1);
      const stV = Number(psObj[field] ?? 1);
      const id = `attrPhys_${field}`;
      const fmt = stepV >= 1 ? `${Math.round(val)}${unit}` : `${val.toFixed(2)}${unit}`;
      const stFmt = stepV >= 1 ? `${Math.round(stV)}${unit}` : `${stV.toFixed(2)}${unit}`;
      const row = document.createElement("div");
      row.className = "slider-card";
      setSafeMarkup(row, `
        <div class="slider-head">
          <label for="${id}">${escapeHtml(label)}</label>
          <span class="slider-readout"><strong id="${id}_val">${fmt}</strong> <span class="stock-ref">(stock ${stFmt})</span></span>
        </div>
        <input id="${id}" type="range" class="expanse-range" min="${minV}" max="${maxV}" step="${stepV}" value="${val}">
      `);
      physBox.appendChild(row);
      const sl = row.querySelector("input");
      syncRangeSliderCss(sl, fmt);
      sl.addEventListener("input", () => {
        const nv = Number(sl.value);
        currentPack.physiology_and_ew[field] = stepV >= 1 ? Math.round(nv) : Number(nv.toFixed(3));
        const txt = stepV >= 1 ? `${Math.round(nv)}${unit}` : `${nv.toFixed(2)}${unit}`;
        row.querySelector(`#${id}_val`).textContent = txt;
        syncRangeSliderCss(sl, txt);
        scheduleAttrValidation();
      });
    }
  }

  // Hull Dark-IR Targets
  const hullBody = $("attrHullIrTbody");
  if (hullBody) {
    hullBody.replaceChildren();
    for (const [hid, hObj] of Object.entries(currentPack.hull_balance_targets || {})) {
      const sH = stockBaseline.hull_balance_targets?.[hid] || {};
      const tr = document.createElement("tr");
      setSafeMarkup(tr, `
        <th scope="row">${escapeHtml(hid)}</th>
        <td>${escapeHtml(hObj.role || sH.role || "")}</td>
        <td>
          <input type="number" class="attr-num" data-hull-ir="${hid}" min="600" max="6000" step="50" value="${Number(hObj.dark_ir_max_m ?? 1900)}" aria-label="${escapeHtml(hid)} dark IR ceiling meters">
          <span class="stock-ref">stock: ${sH.dark_ir_max_m ?? 1900} m</span>
        </td>
      `);
      hullBody.appendChild(tr);
    }
    hullBody.querySelectorAll("input[data-hull-ir]").forEach((inp) => {
      inp.addEventListener("input", () => {
        const hid = inp.dataset.hullIr;
        if (currentPack.hull_balance_targets?.[hid]) {
          currentPack.hull_balance_targets[hid].dark_ir_max_m = Number(inp.value);
          scheduleAttrValidation();
        }
      });
    });
  }
}

function renderAiPane() {
  if (!currentPack || !stockBaseline) return;
  const wo = currentPack.watch_officer || {};
  const swo = stockBaseline.watch_officer || {};
  const woBox = $("attrWatchOfficerBox");
  if (woBox) {
    const specs = [
      ["decision_cadence_ticks", "Decision Cadence (60 Hz Ticks)", 5, 60, 1, " t"],
      ["stealth_reactor_cap", "STEALTH Doctrine Reactor Cap", 0.35, 0.9, 0.05, ""],
      ["stealth_heatsink_vent_margin_k", "STEALTH Emergency Vent Margin", 10, 100, 5, " K"],
      ["pdc_close_defence_m", "PDC Close-In Point-Defence Bubble", 600, 3500, 50, " m"],
      ["salvo_engage_range_m", "AGGRESSIVE Guided Salvo Range", 1500, 12000, 250, " m"],
      ["rocket_salvo_range_m", "AGGRESSIVE Unguided Rocket Range", 800, 5000, 100, " m"],
      ["helm_aggressive_close_m", "Helm AGGRESSIVE Boresight Close-In", 900, 6000, 100, " m"],
      ["command_juice_stress_threshold", "Command Auto-Acceleration-Aid Crew Stress Gate", 0.45, 0.95, 0.02, ""],
    ];
    woBox.replaceChildren();
    for (const [field, label, minV, maxV, stepV, unit] of specs) {
      const val = Number(wo[field] ?? swo[field] ?? 0);
      const stV = Number(swo[field] ?? 0);
      const id = `attrWo_${field}`;
      const fmt = stepV >= 1 ? `${Math.round(val)}${unit}` : `${val.toFixed(2)}${unit}`;
      const stFmt = stepV >= 1 ? `${Math.round(stV)}${unit}` : `${stV.toFixed(2)}${unit}`;
      const row = document.createElement("div");
      row.className = "slider-card";
      setSafeMarkup(row, `
        <div class="slider-head">
          <label for="${id}">${escapeHtml(label)}</label>
          <span class="slider-readout"><strong id="${id}_val">${fmt}</strong> <span class="stock-ref">(stock ${stFmt})</span></span>
        </div>
        <input id="${id}" type="range" class="expanse-range" min="${minV}" max="${maxV}" step="${stepV}" value="${val}">
      `);
      woBox.appendChild(row);
      const sl = row.querySelector("input");
      syncRangeSliderCss(sl, fmt);
      sl.addEventListener("input", () => {
        const nv = Number(sl.value);
        currentPack.watch_officer[field] =
          field === "decision_cadence_ticks" ? Math.round(nv) : Number(nv.toFixed(3));
        const txt = stepV >= 1 ? `${Math.round(nv)}${unit}` : `${nv.toFixed(2)}${unit}`;
        row.querySelector(`#${id}_val`).textContent = txt;
        syncRangeSliderCss(sl, txt);
        scheduleAttrValidation();
      });
    }
  }

  // NPC Profiles inputs
  const raider = currentPack.npc_profiles?.raider_expanse || {};
  const escort = currentPack.npc_profiles?.escort_friendly || {};
  const form = escort.formation_offset_m || [-220, 180, 0];
  if ($("aiRaiderStandoff")) $("aiRaiderStandoff").value = String(raider.standoff_m ?? 1800);
  if ($("aiRaiderEvadeAcc")) $("aiRaiderEvadeAcc").value = String(raider.max_evade_accel_mps2 ?? 5.5);
  if ($("aiRaiderPdRange")) $("aiRaiderPdRange").value = String(raider.pd_intercept_range_m ?? 900);
  if ($("aiRaiderJinkTicks")) $("aiRaiderJinkTicks").value = String(raider.jink_period_ticks ?? 90);
  if ($("aiEscortPdRange")) $("aiEscortPdRange").value = String(escort.pd_intercept_range_m ?? 950);
  if ($("aiEscortFormX")) $("aiEscortFormX").value = String(form[0] ?? -220);
  if ($("aiEscortFormY")) $("aiEscortFormY").value = String(form[1] ?? 180);
  if ($("aiEscortFormZ")) $("aiEscortFormZ").value = String(form[2] ?? 0);
}

function renderEconomyPane() {
  if (!currentPack || !stockBaseline) return;
  const econ = currentPack.economy || {};
  const secon = stockBaseline.economy || {};

  // 1. 6h Upkeep inputs
  const up = econ.station_upkeep_6h || {};
  if ($("econUpkeepRations")) $("econUpkeepRations").value = String(up.rations_kg ?? 0.9);
  if ($("econUpkeepO2")) $("econUpkeepO2").value = String(up.o2_kg ?? 3.0);
  if ($("econUpkeepMedical")) $("econUpkeepMedical").value = String(up.medical_kg ?? 0.36);
  if ($("econUpkeepRepair")) $("econUpkeepRepair").value = String(up.repair_units ?? 0.15);

  // 2. Commodities Table
  const commBody = $("attrCommoditiesTbody");
  if (commBody) {
    commBody.replaceChildren();
    for (const [cid, cObj] of Object.entries(econ.commodities || {})) {
      const sC = secon.commodities?.[cid] || {};
      const tr = document.createElement("tr");
      setSafeMarkup(tr, `
        <th scope="row">${escapeHtml(cObj.name || cid)}<div class="cell-sub">${escapeHtml(cid)} (${escapeHtml(cObj.unit || "kg")})</div></th>
        <td>
          <input type="number" class="attr-num compact" data-comm="${cid}:min_price_minor" min="10" max="150000" step="10" value="${Number(cObj.min_price_minor)}" aria-label="${escapeHtml(cid)} min price minor">
          <span class="stock-ref">${sC.min_price_minor}</span>
        </td>
        <td>
          <input type="number" class="attr-num compact" data-comm="${cid}:base_price_minor" min="10" max="150000" step="10" value="${Number(cObj.base_price_minor)}" aria-label="${escapeHtml(cid)} base price minor">
          <span class="stock-ref">${sC.base_price_minor}</span>
        </td>
        <td>
          <input type="number" class="attr-num compact" data-comm="${cid}:max_price_minor" min="10" max="250000" step="10" value="${Number(cObj.max_price_minor)}" aria-label="${escapeHtml(cid)} max price minor">
          <span class="stock-ref">${sC.max_price_minor}</span>
        </td>
        <td>
          <input type="number" class="attr-num" data-comm="${cid}:target_stock_minor" min="10000" max="50000000" step="10000" value="${Number(cObj.target_stock_minor)}" aria-label="${escapeHtml(cid)} target stock minor">
        </td>
      `);
      commBody.appendChild(tr);
    }
    commBody.querySelectorAll("input[data-comm]").forEach((inp) => {
      inp.addEventListener("input", () => {
        const [cid, field] = inp.dataset.comm.split(":");
        if (currentPack.economy?.commodities?.[cid]) {
          currentPack.economy.commodities[cid][field] = Math.round(Number(inp.value || 0));
          scheduleAttrValidation();
        }
      });
    });
  }

  // 3. Station Archetype Recipes Table
  const recBody = $("attrRecipesTbody");
  if (recBody) {
    recBody.replaceChildren();
    for (const [arch, rObj] of Object.entries(econ.archetype_recipes || {})) {
      const sR = secon.archetype_recipes?.[arch] || {};
      const inSummary = Object.entries(rObj.inputs || {})
        .map(([k, v]) => `${k}: ${v}`)
        .join(", ");
      const outKeys = Object.keys(rObj.outputs || {});
      const primaryOut = outKeys[0] || "";
      const primaryOutQty = primaryOut ? Number(rObj.outputs[primaryOut]) : 1;
      const tr = document.createElement("tr");
      setSafeMarkup(tr, `
        <th scope="row">${escapeHtml(arch)}<div class="cell-sub">${escapeHtml(rObj.recipe_id || "")}</div></th>
        <td><code class="recipe-io">${escapeHtml(inSummary)}</code></td>
        <td>
          <input type="number" class="attr-num compact" data-rec-cycle="${arch}" min="0.5" max="48" step="0.5" value="${Number(rObj.cycle_hours)}" aria-label="${escapeHtml(arch)} cycle hours">
          <span class="stock-ref">stock: ${sR.cycle_hours}h</span>
        </td>
        <td>
          <div class="recipe-out-cell">
            <span>${escapeHtml(primaryOut)}:</span>
            <input type="number" class="attr-num compact" data-rec-out="${arch}:${primaryOut}" min="0.5" max="2500" step="1" value="${primaryOutQty}" aria-label="${escapeHtml(arch)} ${escapeHtml(primaryOut)} output">
          </div>
        </td>
      `);
      recBody.appendChild(tr);
    }
    recBody.querySelectorAll("input[data-rec-cycle]").forEach((inp) => {
      inp.addEventListener("input", () => {
        const arch = inp.dataset.recCycle;
        if (currentPack.economy?.archetype_recipes?.[arch]) {
          currentPack.economy.archetype_recipes[arch].cycle_hours = Number(inp.value || 6);
          scheduleAttrValidation();
        }
      });
    });
    recBody.querySelectorAll("input[data-rec-out]").forEach((inp) => {
      inp.addEventListener("input", () => {
        const [arch, outCid] = inp.dataset.recOut.split(":");
        if (outCid && currentPack.economy?.archetype_recipes?.[arch]?.outputs) {
          currentPack.economy.archetype_recipes[arch].outputs[outCid] = Number(inp.value || 1);
          scheduleAttrValidation();
        }
      });
    });
  }
}

function renderAllAttrPanes() {
  if (!currentPack) return;
  if ($("attrPackId")) $("attrPackId").value = currentPack.pack_id || "custom_balanced_pack_01";
  if ($("attrPackTitle")) $("attrPackTitle").value = currentPack.title || "";
  if ($("attrPackDesc")) $("attrPackDesc").value = currentPack.description || "";
  renderFactionsPane();
  renderBalancePane();
  renderAiPane();
  renderEconomyPane();
}

function renderDiffInspector(valid, errorMsg, diffs, metrics, warnings) {
  const banner = $("attrCertBanner");
  const warnList = $("attrWarnList");
  if (banner) {
    if (!valid) {
      banner.textContent = `VALIDATION FAILED · ${errorMsg || "INVALID ATTRIBUTE PACK"}`;
      banner.classList.add("invalid");
    } else {
      const modCount = diffs?.length || 0;
      banner.textContent = `CERTIFIED · ZERO-CHEAT CONSERVATION SATISFIED (${modCount} OVERRIDE${modCount === 1 ? "" : "S"} VS STOCK)`;
      banner.classList.remove("invalid");
    }
  }
  if (warnList) {
    const ws = warnings || [];
    setSafeMarkup(warnList, ws.map((w) => `<li>${escapeHtml(w)}</li>`).join(""));
    warnList.classList.toggle("hidden", ws.length === 0);
  }

  if ($("attrMetricDiffs")) {
    $("attrMetricDiffs").textContent = valid ? `${diffs?.length || 0} Δ` : "ERR";
  }
  if ($("attrMetricFactions") && metrics) {
    $("attrMetricFactions").textContent = `${metrics.faction_count} FACTIONS`;
  }
  if ($("attrMetricComms") && metrics) {
    $("attrMetricComms").textContent = `${metrics.commodity_count} GOODS / ${metrics.archetype_recipe_count} RECIPES`;
  }
  if ($("attrMetricUpkeep") && metrics?.sol_6h_upkeep_estimate) {
    const u = metrics.sol_6h_upkeep_estimate;
    $("attrMetricUpkeep").textContent = `${u.rations_kg ?? 0} rat / ${u.o2_kg ?? 0} O2`;
  }

  const diffBody = $("attrDiffTbody");
  if (!diffBody) return;
  diffBody.replaceChildren();
  if (!diffs || diffs.length === 0) {
    setSafeMarkup(diffBody, `<tr><th scope="row">stock_canonical</th><td colspan="3">0 overrides — matches canonical stock baseline 100%.</td></tr>`);
    return;
  }
  for (const d of diffs.slice(0, 80)) {
    const tr = document.createElement("tr");
    const pctStr =
      d.delta_pct !== null && d.delta_pct !== undefined
        ? `${d.delta_pct > 0 ? "+" : ""}${d.delta_pct.toFixed(1)}%`
        : d.change || "MOD";
    setSafeMarkup(tr, `
      <th scope="row"><code>${escapeHtml(d.path)}</code></th>
      <td>${escapeHtml(formatVal(d.stock_value))}</td>
      <td><strong>${escapeHtml(formatVal(d.custom_value))}</strong></td>
      <td><span class="pill ${d.delta_pct > 0 ? "amber" : "teal"}">${escapeHtml(pctStr)}</span></td>
    `);
    diffBody.appendChild(tr);
  }
}

function formatVal(v) {
  if (v === null || v === undefined) return "—";
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}

function escapeHtml(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function collectPackFromTopFields() {
  if (!currentPack) return null;
  currentPack.pack_id = ($("attrPackId")?.value || "").trim().toLowerCase();
  currentPack.title = ($("attrPackTitle")?.value || "").trim();
  currentPack.description = ($("attrPackDesc")?.value || "").trim();

  // Sync NPC profile fields
  if (currentPack.npc_profiles?.raider_expanse) {
    currentPack.npc_profiles.raider_expanse.standoff_m = Number($("aiRaiderStandoff")?.value ?? 1800);
    currentPack.npc_profiles.raider_expanse.max_evade_accel_mps2 = Number($("aiRaiderEvadeAcc")?.value ?? 5.5);
    currentPack.npc_profiles.raider_expanse.pd_intercept_range_m = Number($("aiRaiderPdRange")?.value ?? 900);
    currentPack.npc_profiles.raider_expanse.jink_period_ticks = Math.round(Number($("aiRaiderJinkTicks")?.value ?? 90));
  }
  if (currentPack.npc_profiles?.escort_friendly) {
    currentPack.npc_profiles.escort_friendly.pd_intercept_range_m = Number($("aiEscortPdRange")?.value ?? 950);
    currentPack.npc_profiles.escort_friendly.formation_offset_m = [
      Number($("aiEscortFormX")?.value ?? -220),
      Number($("aiEscortFormY")?.value ?? 180),
      Number($("aiEscortFormZ")?.value ?? 0),
    ];
  }
  // Sync 6h Upkeep fields
  if (currentPack.economy?.station_upkeep_6h) {
    currentPack.economy.station_upkeep_6h.rations_kg = Number($("econUpkeepRations")?.value ?? 0.9);
    currentPack.economy.station_upkeep_6h.o2_kg = Number($("econUpkeepO2")?.value ?? 3.0);
    currentPack.economy.station_upkeep_6h.medical_kg = Number($("econUpkeepMedical")?.value ?? 0.36);
    currentPack.economy.station_upkeep_6h.repair_units = Number($("econUpkeepRepair")?.value ?? 0.15);
  }
  return currentPack;
}

function scheduleAttrValidation() {
  if (validateDebounce) clearTimeout(validateDebounce);
  validateDebounce = setTimeout(runAttrValidation, 120);
}

async function runAttrValidation() {
  const payload = collectPackFromTopFields();
  if (!payload || !bridge()) return false;
  const allowStock = payload.pack_id === "stock_canonical";
  const res = await bridge().apiCall("POST", "/api/v2/creator/attributes/validate", {
    attribute_pack: payload,
    allow_stock_id: allowStock,
  });
  if (!res.ok || !res.data?.valid) {
    renderDiffInspector(false, res.data?.error || `HTTP ${res.status}`, lastDiffs, lastMetrics, []);
    return false;
  }
  lastDiffs = res.data.diffs || [];
  lastMetrics = res.data.metrics || null;
  renderDiffInspector(true, "", lastDiffs, lastMetrics, res.data.warnings || []);
  return true;
}

// --- 30-Day Sol Economy Dry-Run & Interactive SVG Sparklines ---

async function run30DayEconomySim() {
  const payload = collectPackFromTopFields();
  if (!payload || !bridge()) return;
  const btn = $("attrRunEconSimBtn");
  const days = Number($("econSimDaysSelect")?.value || 30);
  const npcCount = Number($("econSimNpcInput")?.value || 72);
  if (btn) {
    btn.disabled = true;
    btn.textContent = `SIMULATING ${days} DAYS...`;
  }
  setAttrToast(`Running deterministic ${days}-day (${(days * 86400).toLocaleString()} s) Sol economy simulation...`);
  try {
    const res = await bridge().apiCall("POST", "/api/v2/creator/economy/simulate", {
      attribute_pack: payload,
      days,
      npc_count: npcCount,
      seed: 2026,
    });
    if (!res.ok || !res.data?.ok) {
      setAttrToast(`Economy simulation failed: ${res.data?.error || res.status}`, true);
      return;
    }
    lastEconSim = res.data;
    renderEconomySimulationReport(res.data);
    const cv = res.data.conservation_verdict;
    setAttrToast(
      `30-Day Sol Dry-Run completed in ${(res.data.wall_elapsed_ms / 1000).toFixed(2)}s · Phantom=${cv.phantom_replenishments} · Contracts=${res.data.summary.contracts_completed} · Recipes=${res.data.summary.recipes_completed}`
    );
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = "RUN 30-DAY SOL ECONOMY DRY-RUN";
    }
  }
}

function renderEconomySimulationReport(sim) {
  if (!sim) return;
  const cv = sim.conservation_verdict || {};
  const sum = sim.summary || {};

  if ($("attrMetricConservation")) {
    $("attrMetricConservation").textContent = cv.ok
      ? `PASS (0 PHANTOM)`
      : `DRIFT (${cv.phantom_replenishments} PHANTOM)`;
    $("attrMetricConservation").className = `metric-val ${cv.ok ? "ok" : "warn"}`;
  }
  if ($("attrMetricThroughput")) {
    $("attrMetricThroughput").textContent = `${sum.contracts_completed} CTR / ${sum.recipes_completed} REC`;
  }

  const verdictBox = $("econVerdictBanner");
  if (verdictBox) {
    verdictBox.className = `cert-banner ${cv.ok ? "" : "invalid"}`;
    verdictBox.textContent = cv.ok
      ? `CONSERVATION VERDICT: PASS · 0 PHANTOM REPLENISHMENTS · ZERO-SUM LEDGER (${sim.wall_elapsed_ms} ms for ${sim.days}d / ${sim.sim_duration_s.toLocaleString()} s)`
      : `CONSERVATION VERDICT: FAILED · Inspect ledger discrepancies!`;
  }

  // Populate region dropdown once if empty
  const regSel = $("econSparkRegionSelect");
  if (regSel && regSel.options.length <= 1) {
    setSafeMarkup(regSel, `<option value="ALL">ALL 9 SOL REGIONS (OVERLAY)</option>`);
    for (const rid of Object.keys(sim.region_stock_curves || {}).sort()) {
      const opt = document.createElement("option");
      opt.value = rid;
      opt.textContent = rid.toUpperCase();
      regSel.appendChild(opt);
    }
  }

  renderEconomySparklines(sim);

  // Bottleneck Warnings
  const bList = $("econBottlenecksList");
  if (bList) {
    const warns = sim.bottleneck_warnings || [];
    if (warns.length === 0) {
      setSafeMarkup(bList, `<div class="inv-row"><div><div class="inv-id">ZERO BOTTLENECKS DETECTED</div><div class="inv-meta">All 9 Sol regions maintained refuelling chains and positive upkeep buffers over ${sim.days} days.</div></div><span class="pill teal">HEALTHY</span></div>`);
    } else {
      setSafeMarkup(bList, warns
        .slice(0, 25)
        .map(
          (w) => `
          <div class="inv-row">
            <div>
              <div class="inv-id">${escapeHtml(w.kind)} · ${escapeHtml(w.station_id || w.region_id || "SOL")}</div>
              <div class="inv-meta">${escapeHtml(w.message)}</div>
            </div>
            <span class="pill ${w.severity === "CRITICAL" || w.severity === "HIGH" ? "amber" : "muted"}">${escapeHtml(w.severity)}</span>
          </div>`
        )
        .join(""));
    }
  }

  // Price History Summary Table
  const pBody = $("econPricesTbody");
  if (pBody) {
    pBody.replaceChildren();
    for (const [cid, pInfo] of Object.entries(sim.price_histories || {})) {
      const tr = document.createElement("tr");
      const dPct = Number(pInfo.delta_pct || 0);
      setSafeMarkup(tr, `
        <th scope="row">${escapeHtml(pInfo.name || cid)}<div class="cell-sub">${escapeHtml(cid)}</div></th>
        <td>${Number(pInfo.start_cr).toFixed(2)} Cr</td>
        <td><strong>${Number(pInfo.end_cr).toFixed(2)} Cr</strong></td>
        <td>${Number(pInfo.min_cr).toFixed(2)} – ${Number(pInfo.max_cr).toFixed(2)} Cr</td>
        <td><span class="pill ${Math.abs(dPct) > 25 ? "amber" : "teal"}">${dPct > 0 ? "+" : ""}${dPct.toFixed(1)}%</span></td>
      `);
      pBody.appendChild(tr);
    }
  }
}

function buildSvgPolyline(values, width, height, pad, minY, maxY) {
  if (!values || values.length === 0) return "";
  const spanY = Math.max(1e-6, maxY - minY);
  const innerW = width - pad * 2;
  const innerH = height - pad * 2;
  return values
    .map((v, idx) => {
      const x = pad + (idx / Math.max(1, values.length - 1)) * innerW;
      const y = pad + innerH - ((Number(v) - minY) / spanY) * innerH;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
}

function renderEconomySparklines(sim) {
  if (!sim) return;
  const comm = $("econSparkCommoditySelect")?.value || "main_fuel_kg";
  const regFilter = $("econSparkRegionSelect")?.value || "ALL";

  // 1. Regional Stock Sparkline SVG
  const stockSvg = $("econStockSparkSvg");
  if (stockSvg) {
    const W = 620;
    const H = 190;
    const PAD = 26;
    const regions =
      regFilter === "ALL"
        ? Object.keys(sim.region_stock_curves || {}).sort()
        : [regFilter].filter((r) => sim.region_stock_curves?.[r]);
    let allVals = [];
    for (const r of regions) {
      allVals = allVals.concat(sim.region_stock_curves[r]?.[comm] || []);
    }
    const minY = 0;
    const maxY = Math.max(100, ...allVals) * 1.06;

    let linesHtml = "";
    let legendHtml = "";
    regions.forEach((rid, idx) => {
      const arr = sim.region_stock_curves[rid]?.[comm] || [];
      if (!arr.length) return;
      const color = REGION_COLORS[rid] || "#7ce8ff";
      const pts = buildSvgPolyline(arr, W, H, PAD, minY, maxY);
      linesHtml += `<polyline fill="none" stroke="${color}" stroke-width="2.2" points="${pts}" />`;
      const lx = PAD + (idx % 5) * 116;
      const ly = idx < 5 ? 14 : 25;
      legendHtml += `<text x="${lx}" y="${ly}" fill="${color}" font-size="9.5" font-family="monospace">${escapeHtml(rid.toUpperCase())}: ${Math.round(arr[arr.length - 1])}</text>`;
    });

    setSafeMarkup(stockSvg, `
      <title>${sim.days}-Day Regional Stock Curves for ${escapeHtml(comm)}</title>
      <rect x="0" y="0" width="${W}" height="${H}" fill="#030711" />
      <line x1="${PAD}" y1="${H - PAD}" x2="${W - PAD}" y2="${H - PAD}" stroke="#23354d" stroke-width="1" />
      <line x1="${PAD}" y1="${PAD}" x2="${PAD}" y2="${H - PAD}" stroke="#23354d" stroke-width="1" />
      <text x="${PAD + 4}" y="${PAD + 12}" fill="#8aa4c2" font-size="10" font-family="monospace">MAX ${Math.round(maxY).toLocaleString()} (${escapeHtml(comm)})</text>
      <text x="${PAD + 4}" y="${H - 8}" fill="#8aa4c2" font-size="10" font-family="monospace">DAY 0</text>
      <text x="${W - PAD - 46}" y="${H - 8}" fill="#8aa4c2" font-size="10" font-family="monospace">DAY ${sim.days}</text>
      ${linesHtml}
      ${legendHtml}
    `);
  }

  // 2. Price History Sparkline SVG
  const priceSvg = $("econPriceSparkSvg");
  if (priceSvg) {
    const W = 620;
    const H = 160;
    const PAD = 26;
    const pHist = sim.price_histories?.[comm];
    const seriesMap = pHist?.series || {};
    const palette = {
      sol_mean_cr: "#62f5a8",
      ceres_low_depot_cr: "#7ce8ff",
      earth_leo_gateway_cr: "#ffb275",
      titan_industrial_hub_cr: "#d6a4ff",
    };
    let allP = [];
    for (const arr of Object.values(seriesMap)) {
      allP = allP.concat(arr || []);
    }
    const minP = Math.max(0, Math.min(...(allP.length ? allP : [0])) * 0.9);
    const maxP = Math.max(minP + 1, ...(allP.length ? allP : [10])) * 1.08;
    let linesHtml = "";
    let legIdx = 0;
    for (const [sKey, arr] of Object.entries(seriesMap)) {
      if (!arr || !arr.length) continue;
      const color = palette[sKey] || "#7ce8ff";
      const pts = buildSvgPolyline(arr, W, H, PAD, minP, maxP);
      const width = sKey === "sol_mean_cr" ? "2.5" : "1.6";
      linesHtml += `<polyline fill="none" stroke="${color}" stroke-width="${width}" points="${pts}" />`;
      const lx = PAD + legIdx * 145;
      linesHtml += `<text x="${lx}" y="15" fill="${color}" font-size="9.5" font-family="monospace">${escapeHtml(sKey.replace("_cr", "").toUpperCase())}: ${arr[arr.length - 1].toFixed(2)}Cr</text>`;
      legIdx += 1;
    }
    setSafeMarkup(priceSvg, `
      <title>${sim.days}-Day Spot Price History for ${escapeHtml(comm)}</title>
      <rect x="0" y="0" width="${W}" height="${H}" fill="#030711" />
      <line x1="${PAD}" y1="${H - PAD}" x2="${W - PAD}" y2="${H - PAD}" stroke="#23354d" stroke-width="1" />
      <line x1="${PAD}" y1="${PAD}" x2="${PAD}" y2="${H - PAD}" stroke="#23354d" stroke-width="1" />
      <text x="${PAD + 4}" y="${H - 8}" fill="#8aa4c2" font-size="10" font-family="monospace">${minP.toFixed(2)} Cr (D0) → ${maxP.toFixed(2)} Cr peak (D${sim.days})</text>
      ${linesHtml}
    `);
  }
}

// --- Load / Preset / Save / Delete Operations ---

async function loadAttributePreset(kind) {
  if (!bridge()) return;
  const res = await bridge().apiCall("GET", `/api/v2/creator/attributes/preset/${encodeURIComponent(kind)}`);
  if (!res.ok || !res.data?.attribute_pack) {
    setAttrToast(`Preset load failed: ${res.data?.error || res.status}`, true);
    return;
  }
  stockBaseline = res.data.stock_baseline || stockBaseline;
  currentPack = deepClone(res.data.attribute_pack);
  lastDiffs = res.data.diffs || [];
  lastMetrics = res.data.metrics || null;
  renderAllAttrPanes();
  renderDiffInspector(true, "", lastDiffs, lastMetrics, res.data.warnings || []);
  setAttrToast(`Loaded '${kind}' template (${lastDiffs.length} override(s) vs stock).`);
}

async function loadSavedAttributePack(packId) {
  if (!bridge() || !packId) return;
  const res = await bridge().apiCall("GET", `/api/v2/creator/attributes/${encodeURIComponent(packId)}`);
  if (!res.ok || !res.data?.attribute_pack) {
    setAttrToast(`Load failed: ${res.data?.error || res.status}`, true);
    return;
  }
  stockBaseline = res.data.stock_baseline || stockBaseline;
  currentPack = deepClone(res.data.attribute_pack);
  if (currentPack.pack_id === "stock_canonical") {
    currentPack.pack_id = "custom_balanced_pack_01";
    currentPack.title = "Custom Canonical Tuned Pack";
  }
  delete currentPack.is_stock;
  lastDiffs = res.data.diffs || [];
  lastMetrics = res.data.metrics || null;
  renderAllAttrPanes();
  renderDiffInspector(true, "", lastDiffs, lastMetrics, res.data.warnings || []);
  setAttrToast(`Loaded attribute pack '${packId}' into editor.`);
}

async function saveCurrentAttributePack() {
  const payload = collectPackFromTopFields();
  if (!payload || !bridge()) return;
  const res = await bridge().apiCall("POST", "/api/v2/creator/attributes/save", {
    attribute_pack: payload,
  });
  if (!res.ok) {
    setAttrToast(`Save failed (${res.status}): ${res.data?.error || "validation_error"}`, true);
    await runAttrValidation();
    return;
  }
  await bridge().reloadCatalogue();
  populatePackSelector(bridge().getCatalogue());
  if ($("attrPackSelect")) $("attrPackSelect").value = res.data.item_id;
  await runAttrValidation();
  setAttrToast(`Saved Attribute Pack '${res.data.item_id}' to content/attributes/${res.data.item_id}.json!`);
}

async function deleteCurrentAttributePack() {
  const pid = ($("attrPackId")?.value || "").trim().toLowerCase();
  if (!pid || !bridge()) return;
  const res = await bridge().apiCall("DELETE", `/api/v2/creator/attributes/${encodeURIComponent(pid)}`);
  if (!res.ok) {
    setAttrToast(`Delete failed (${res.status}): ${res.data?.error || "cannot_delete"}`, true);
    return;
  }
  await bridge().reloadCatalogue();
  populatePackSelector(bridge().getCatalogue());
  setAttrToast(`Deleted custom Attribute Pack '${pid}'.`);
}

function wireAttributeStudioEvents() {
  document.querySelectorAll("#attributesMain .sub-tab").forEach((btn) => {
    btn.addEventListener("click", () => switchAttrSubTab(btn.dataset.attrTab));
  });

  $("attrLoadPackBtn")?.addEventListener("click", () => {
    loadSavedAttributePack($("attrPackSelect")?.value);
  });

  document.querySelectorAll("[data-attr-preset]").forEach((btn) => {
    btn.addEventListener("click", () => loadAttributePreset(btn.dataset.attrPreset));
  });

  $("attrDiffTierSelect")?.addEventListener("change", () => renderBalancePane());

  ["attrPackId", "attrPackTitle", "attrPackDesc"].forEach((id) => {
    $(id)?.addEventListener("input", scheduleAttrValidation);
  });

  [
    "aiRaiderStandoff",
    "aiRaiderEvadeAcc",
    "aiRaiderPdRange",
    "aiRaiderJinkTicks",
    "aiEscortPdRange",
    "aiEscortFormX",
    "aiEscortFormY",
    "aiEscortFormZ",
    "econUpkeepRations",
    "econUpkeepO2",
    "econUpkeepMedical",
    "econUpkeepRepair",
  ].forEach((id) => {
    $(id)?.addEventListener("input", scheduleAttrValidation);
  });

  $("attrSavePackBtn")?.addEventListener("click", saveCurrentAttributePack);
  $("attrDeletePackBtn")?.addEventListener("click", deleteCurrentAttributePack);
  $("attrResetStockBtn")?.addEventListener("click", () => loadAttributePreset("stock_canonical"));
  $("attrExportJsonBtn")?.addEventListener("click", () => {
    const obj = collectPackFromTopFields();
    if (obj && bridge()) bridge().openJsonModal(obj);
  });

  $("attrRunEconSimBtn")?.addEventListener("click", run30DayEconomySim);
  $("econSparkRegionSelect")?.addEventListener("change", () => {
    if (lastEconSim) renderEconomySparklines(lastEconSim);
  });
  $("econSparkCommoditySelect")?.addEventListener("change", () => {
    if (lastEconSim) renderEconomySparklines(lastEconSim);
  });
}

window.__ssv3AttributeStudio = {
  async onActivated() {
    const cat = bridge()?.getCatalogue();
    if (cat) populatePackSelector(cat);
    if (!currentPack) {
      await loadAttributePreset("frontier_scarcity");
    }
  },
  onCatalogueUpdated(cat) {
    populatePackSelector(cat);
  },
};

wireAttributeStudioEvents();
const initHash = new URLSearchParams(window.location.hash ? window.location.hash.slice(1) : "");
const initQuery = new URLSearchParams(window.location.search);
if ((initHash.get("suite") || initQuery.get("suite")) === "cs05") {
  setTimeout(() => $("suiteTabCs05")?.click(), 80);
}
