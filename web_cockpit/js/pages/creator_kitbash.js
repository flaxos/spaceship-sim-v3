// Spaceship Sim V3 — CS-07 3D Kitbash, Hardpoint Socket Gizmos, MFD Layout Link & Audio/VFX Tweaker (/creator#suite=cs07 · ADR-102)
// Zero-build ES module talking to /api/v2/creator/kitbash/* with interactive 1:1 multi-view socket & Mach-diamond plume schematic.
import { setSafeMarkup } from "../safe_dom.js";

const $ = (id) => document.getElementById(id);
const bridge = () => window.__ssv3CreatorBridge;

const AUDIO_SLOTS = [
  { id: "alert_klaxon", label: "Master Caution Klaxon", defaultSrc: "alert_klaxon.wav", testFreqs: [880, 660, 180] },
  { id: "railgun_fired", label: "Railgun Electromagnetic Thump", defaultSrc: "railgun_thump.wav", testFreqs: [140, 70, 220] },
  { id: "pdc_strafe", label: "Rotary PDC Burst", defaultSrc: "pdc_burst.wav", testFreqs: [420, 310, 110] },
  { id: "torpedo_launched", label: "Torpedo Cold-Gas Eject", defaultSrc: "torp_launch.wav", testFreqs: [260, 180, 240] },
  { id: "epstein_hum", label: "Longburn Magnetic Nozzle Hum", defaultSrc: "epstein_hum.wav", testFreqs: [110, 112, 320] },
];

const STOCK_WAV_OPTIONS = [
  "alert_klaxon.wav",
  "epstein_hum.wav",
  "heartbeat_g.wav",
  "hull_impact.wav",
  "pdc_burst.wav",
  "railgun_thump.wav",
  "rcs_hiss.wav",
  "suit_breath.wav",
  "torp_launch.wav",
  "synth:880:660:160",
  "synth:520:390:120",
  "synth:240:120:200",
];

let currentRig = null;
let currentPresetKind = "valkyrie_interceptor_rig";
let activeKbTab = "mesh";
let validateTimer = null;
let audioCtx = null;

// Interactive 1:1 Orthographic Blueprint State
const viewState = {
  plane: "side", // "side" (X-Z), "top" (X-Y), "bow" (Y-Z)
  zoom: 1.0,
  draggingHandle: null,
  pointerId: null,
  handles: [],
  pxPerMeter: 8.0,
  originPx: { x: 350, y: 150 },
};

function deepClone(obj) {
  return JSON.parse(JSON.stringify(obj));
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function setKbToast(msg, isError = false) {
  const el = $("kbStatusToast");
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
  if (formattedText) {
    slider.setAttribute("aria-valuetext", formattedText);
  }
}

function normalizeHex(val, fallback = "#7ce8ff") {
  const s = String(val || "").trim();
  return /^#[0-9a-fA-F]{6}$/.test(s) ? s.toLowerCase() : fallback;
}

function arrayBufferToBase64(buf) {
  const bytes = new Uint8Array(buf);
  const chunk = 0x8000;
  let binary = "";
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return window.btoa(binary);
}

function sanitizeAssetFilename(rawName, ext) {
  const base = String(rawName || `custom_${ext}_asset`)
    .toLowerCase()
    .replace(/\.[a-z0-9]+$/i, "")
    .replace(/[^a-z0-9_]+/g, "_")
    .replace(/^_+/, "")
    .replace(/_+$/, "");
  let clean = base || `custom_${ext}_asset`;
  if (!/^[a-z]/.test(clean)) clean = `a_${clean}`;
  if (clean.length < 3) clean = `${clean}_01`;
  return `${clean.slice(0, 44)}.${ext}`;
}

function populateKitbashSelectors(cat) {
  const sel = $("kbSelect");
  if (sel) {
    const items = cat?.kitbash || {};
    const prev = sel.value;
    sel.replaceChildren();
    const keys = Object.keys(items).sort();
    if (keys.length === 0) {
      const opt = document.createElement("option");
      opt.value = "";
      opt.textContent = "(No saved kitbash rigs yet — pick a preset)";
      sel.appendChild(opt);
    } else {
      for (const k of keys) {
        const it = items[k];
        const opt = document.createElement("option");
        opt.value = k;
        opt.textContent = `[CUSTOM] ${it?.title || k} (${k})`;
        sel.appendChild(opt);
      }
      if (prev && keys.includes(prev)) sel.value = prev;
    }
  }

  const hullSel = $("kbTargetHullSelect");
  if (hullSel) {
    const hulls = cat?.hulls || {};
    const prevH = hullSel.value || currentRig?.target_hull_id || "";
    hullSel.replaceChildren();
    const customKeys = Object.keys(hulls)
      .filter((k) => !hulls[k]?.is_stock)
      .sort();
    if (customKeys.length === 0) {
      const opt = document.createElement("option");
      opt.value = "";
      opt.textContent = "(Save a custom hull in 01 · SHIPYARD first)";
      hullSel.appendChild(opt);
    } else {
      for (const k of customKeys) {
        const h = hulls[k];
        const dims = h?.geometry?.dimensions_m || [48, 13, 12];
        const opt = document.createElement("option");
        opt.value = k;
        opt.textContent = `${h?.title || k} (${k} · ${dims[0]}×${dims[1]}×${dims[2]} m)`;
        hullSel.appendChild(opt);
      }
      if (prevH && customKeys.includes(prevH)) {
        hullSel.value = prevH;
      } else {
        hullSel.value = customKeys[0];
      }
    }
  }
}

function switchKbSubTab(tabKey) {
  activeKbTab = tabKey;
  const map = {
    mesh: ["kbTabMesh", "kbPaneMesh"],
    sockets: ["kbTabSockets", "kbPaneSockets"],
    fx: ["kbTabFx", "kbPaneFx"],
    mfd: ["kbTabMfd", "kbPaneMfd"],
  };
  for (const [k, [btnId, paneId]] of Object.entries(map)) {
    const active = k === tabKey;
    const btn = $(btnId);
    const pane = $(paneId);
    if (btn) {
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    }
    if (pane) pane.classList.toggle("hidden", !active);
  }
}

function syncColorPair(pickerId, textId, val) {
  const hex = normalizeHex(val);
  if ($(pickerId)) $(pickerId).value = hex;
  if ($(textId)) $(textId).value = hex;
}

function applyRigToForm(rig) {
  if (!rig) return;
  currentRig = deepClone(rig);
  $("kbId").value = currentRig.kitbash_id || "custom_valkyrie_kit_01";
  $("kbTitle").value = currentRig.title || "Custom Kitbash Rig";
  $("kbDesc").value = currentRig.description || "";
  $("kbBaseVisualModel").value = currentRig.base_visual_model || "corvette_escort";
  $("kbCustomGlbFile").value = currentRig.custom_glb_file || "";

  const pbr = currentRig.pbr_livery || {};
  syncColorPair("kbAlbedoPicker", "kbAlbedoHex", pbr.albedo_tint_hex || "#c8daf0");
  syncColorPair("kbTrimPicker", "kbTrimHex", pbr.trim_accent_hex || "#7ce8ff");
  syncColorPair("kbEmissionPicker", "kbEmissionHex", pbr.emission_hex || "#4ad8ff");

  $("kbRoughnessSlider").value = String(pbr.roughness_scale ?? 0.42);
  $("kbRoughnessVal").textContent = Number($("kbRoughnessSlider").value).toFixed(2);
  syncRangeSliderCss($("kbRoughnessSlider"), $("kbRoughnessVal").textContent);

  $("kbMetallicSlider").value = String(pbr.metallic_scale ?? 0.78);
  $("kbMetallicVal").textContent = Number($("kbMetallicSlider").value).toFixed(2);
  syncRangeSliderCss($("kbMetallicSlider"), $("kbMetallicVal").textContent);

  $("kbEmissionSlider").value = String(pbr.emission_energy ?? 1.45);
  $("kbEmissionVal").textContent = `${Number($("kbEmissionSlider").value).toFixed(2)}×`;
  syncRangeSliderCss($("kbEmissionSlider"), $("kbEmissionVal").textContent);

  const sock = currentRig.sockets || {};
  const dims = sock.dimensions_m || [48, 13, 12];
  $("kbDimLenM").value = String(dims[0]);
  $("kbDimBeamM").value = String(dims[1]);
  $("kbDimHeightM").value = String(dims[2]);
  $("kbBridgeClass").value = sock.bridge_class || "MEDIUM_DECK";
  $("kbPdcArcCos").value = String(sock.pdc_arc_cos_limit ?? -0.15);

  const setVec = (prefix, arr, def) => {
    const v = Array.isArray(arr) && arr.length === 3 ? arr : def;
    $(`${prefix}X`).value = String(Number(v[0]).toFixed(2));
    $(`${prefix}Y`).value = String(Number(v[1]).toFixed(2));
    $(`${prefix}Z`).value = String(Number(v[2]).toFixed(2));
  };
  setVec("kbBridge", sock.bridge_eye_offset_m, [dims[0] * 0.22, 0, dims[2] * 0.42]);
  setVec("kbDock", sock.dock_collar_offset_m, [dims[0] * 0.5, 0, 0]);
  setVec("kbDrive", sock.drive_bell_offset_m, [-dims[0] * 0.5, 0, 0]);
  setVec("kbTether", sock.tether_hardpoint_m, [dims[0] * 0.44, 0, -dims[2] * 0.22]);

  const fx = currentRig.vfx_audio || {};
  syncColorPair("kbPlumeCorePicker", "kbPlumeCoreHex", fx.plume_core_hex || "#e8f8ff");
  syncColorPair("kbPlumeMidPicker", "kbPlumeMidHex", fx.plume_mid_hex || "#33aaff");
  syncColorPair("kbPlumeTailPicker", "kbPlumeTailHex", fx.plume_tail_hex || "#9b6bff");
  syncColorPair("kbOverdrivePicker", "kbOverdriveHex", fx.overdrive_tint_hex || "#52f2ff");
  syncColorPair("kbRailBeamPicker", "kbRailBeamHex", fx.railgun_beam_hex || "#7ce8ff");
  syncColorPair("kbPdcTracerPicker", "kbPdcTracerHex", fx.pdc_tracer_hex || "#ffb86b");

  $("kbMachSlider").value = String(fx.mach_diamond_intensity ?? 1.35);
  $("kbMachVal").textContent = `${Number($("kbMachSlider").value).toFixed(2)}×`;
  syncRangeSliderCss($("kbMachSlider"), $("kbMachVal").textContent);

  $("kbPlumeLenSlider").value = String(fx.plume_length_scale ?? 1.15);
  $("kbPlumeLenVal").textContent = `${Number($("kbPlumeLenSlider").value).toFixed(2)}×`;
  syncRangeSliderCss($("kbPlumeLenSlider"), $("kbPlumeLenVal").textContent);

  const mfd = currentRig.mfd_layout || {};
  $("kbMfdPresetSelect").value = mfd.preset_id || "combat_wall";
  if (currentRig.target_hull_id && $("kbTargetHullSelect")) {
    const opts = Array.from($("kbTargetHullSelect").options).map((o) => o.value);
    if (opts.includes(currentRig.target_hull_id)) {
      $("kbTargetHullSelect").value = currentRig.target_hull_id;
    }
  }

  renderModulesTable();
  renderRailTable();
  renderPdcTable();
  renderAudioTable();
  renderMfdWidgetsTable();
  drawKitbashBlueprint();
  scheduleKbValidation();
}

function syncFormIntoCurrentRig() {
  if (!currentRig) return;
  currentRig.kitbash_id = $("kbId").value.trim().toLowerCase();
  currentRig.title = $("kbTitle").value.trim();
  currentRig.description = $("kbDesc").value.trim();
  currentRig.base_visual_model = $("kbBaseVisualModel").value;
  currentRig.custom_glb_file = $("kbCustomGlbFile").value.trim().toLowerCase();
  currentRig.target_hull_id = ($("kbTargetHullSelect")?.value || "").trim().toLowerCase();

  currentRig.pbr_livery = {
    albedo_tint_hex: normalizeHex($("kbAlbedoHex").value, "#c8daf0"),
    trim_accent_hex: normalizeHex($("kbTrimHex").value, "#7ce8ff"),
    emission_hex: normalizeHex($("kbEmissionHex").value, "#4ad8ff"),
    roughness_scale: Number($("kbRoughnessSlider").value || 0.42),
    metallic_scale: Number($("kbMetallicSlider").value || 0.78),
    emission_energy: Number($("kbEmissionSlider").value || 1.45),
  };

  const readVec = (prefix) => [
    Number($(`${prefix}X`).value || 0),
    Number($(`${prefix}Y`).value || 0),
    Number($(`${prefix}Z`).value || 0),
  ];
  currentRig.sockets = currentRig.sockets || {};
  currentRig.sockets.dimensions_m = [
    Number($("kbDimLenM").value || 48),
    Number($("kbDimBeamM").value || 13),
    Number($("kbDimHeightM").value || 12),
  ];
  currentRig.sockets.bridge_class = $("kbBridgeClass").value;
  currentRig.sockets.pdc_arc_cos_limit = Number($("kbPdcArcCos").value ?? -0.15);
  currentRig.sockets.bridge_eye_offset_m = readVec("kbBridge");
  currentRig.sockets.dock_collar_offset_m = readVec("kbDock");
  currentRig.sockets.drive_bell_offset_m = readVec("kbDrive");
  currentRig.sockets.tether_hardpoint_m = readVec("kbTether");

  currentRig.vfx_audio = currentRig.vfx_audio || {};
  currentRig.vfx_audio.plume_core_hex = normalizeHex($("kbPlumeCoreHex").value, "#e8f8ff");
  currentRig.vfx_audio.plume_mid_hex = normalizeHex($("kbPlumeMidHex").value, "#33aaff");
  currentRig.vfx_audio.plume_tail_hex = normalizeHex($("kbPlumeTailHex").value, "#9b6bff");
  currentRig.vfx_audio.overdrive_tint_hex = normalizeHex($("kbOverdriveHex").value, "#52f2ff");
  currentRig.vfx_audio.railgun_beam_hex = normalizeHex($("kbRailBeamHex").value, "#7ce8ff");
  currentRig.vfx_audio.pdc_tracer_hex = normalizeHex($("kbPdcTracerHex").value, "#ffb86b");
  currentRig.vfx_audio.mach_diamond_intensity = Number($("kbMachSlider").value ?? 1.35);
  currentRig.vfx_audio.plume_length_scale = Number($("kbPlumeLenSlider").value ?? 1.15);

  currentRig.mfd_layout = currentRig.mfd_layout || { preset_id: "combat_wall", custom_widgets: [] };
  currentRig.mfd_layout.preset_id = $("kbMfdPresetSelect").value;
}

function renderModulesTable() {
  const tbody = $("kbModulesTbody");
  if (!tbody || !currentRig) return;
  const mods = Array.isArray(currentRig.modules) ? currentRig.modules : [];
  currentRig.modules = mods;
  tbody.replaceChildren();
  if (mods.length === 0) {
    const tr = document.createElement("tr");
    setSafeMarkup(tr, `<td colspan="5" style="color:var(--muted);">No external kitbash pods attached — base 1:1 hull silhouette only.</td>`);
    tbody.appendChild(tr);
    return;
  }
  mods.forEach((m, idx) => {
    const off = m.offset_m || [0, 0, 0];
    const scl = m.scale_m || [4, 2, 2];
    const tr = document.createElement("tr");
    setSafeMarkup(tr, `
      <td>
        <input type="text" class="attr-num kb-mod-id" data-idx="${idx}" value="${escapeHtml(m.module_id)}" aria-label="Module ${idx + 1} ID" style="inline-size:128px;">
        <span class="stock-ref">${escapeHtml(m.part_kind)}</span>
      </td>
      <td>
        <div class="kb-vec3-inline">
          <input type="number" step="0.2" class="attr-num compact kb-mod-ox" data-idx="${idx}" value="${Number(off[0]).toFixed(1)}" aria-label="Module ${idx + 1} offset X">
          <input type="number" step="0.2" class="attr-num compact kb-mod-oy" data-idx="${idx}" value="${Number(off[1]).toFixed(1)}" aria-label="Module ${idx + 1} offset Y">
          <input type="number" step="0.2" class="attr-num compact kb-mod-oz" data-idx="${idx}" value="${Number(off[2]).toFixed(1)}" aria-label="Module ${idx + 1} offset Z">
        </div>
      </td>
      <td>
        <div class="kb-vec3-inline">
          <input type="number" step="0.2" min="0.25" class="attr-num compact kb-mod-sx" data-idx="${idx}" value="${Number(scl[0]).toFixed(1)}" aria-label="Module ${idx + 1} length">
          <input type="number" step="0.2" min="0.25" class="attr-num compact kb-mod-sy" data-idx="${idx}" value="${Number(scl[1]).toFixed(1)}" aria-label="Module ${idx + 1} width">
          <input type="number" step="0.2" min="0.25" class="attr-num compact kb-mod-sz" data-idx="${idx}" value="${Number(scl[2]).toFixed(1)}" aria-label="Module ${idx + 1} height">
        </div>
      </td>
      <td>
        <input type="checkbox" class="kb-mod-mirror" data-idx="${idx}" ${m.mirror_port_starboard ? "checked" : ""} aria-label="Mirror module ${idx + 1} port and starboard">
      </td>
      <td>
        <button type="button" class="btn danger kb-mod-del" data-idx="${idx}" style="padding:3px 7px;font-size:10px;">DEL</button>
      </td>
    `);
    tbody.appendChild(tr);
  });

  tbody.querySelectorAll("input").forEach((inp) => {
    inp.addEventListener("input", () => {
      const i = Number(inp.dataset.idx);
      const mod = currentRig.modules[i];
      if (!mod) return;
      const row = inp.closest("tr");
      mod.module_id = row.querySelector(".kb-mod-id").value.trim().toLowerCase();
      mod.offset_m = [
        Number(row.querySelector(".kb-mod-ox").value || 0),
        Number(row.querySelector(".kb-mod-oy").value || 0),
        Number(row.querySelector(".kb-mod-oz").value || 0),
      ];
      mod.scale_m = [
        Number(row.querySelector(".kb-mod-sx").value || 2),
        Number(row.querySelector(".kb-mod-sy").value || 2),
        Number(row.querySelector(".kb-mod-sz").value || 2),
      ];
      mod.mirror_port_starboard = Boolean(row.querySelector(".kb-mod-mirror").checked);
      drawKitbashBlueprint();
      scheduleKbValidation();
    });
  });

  tbody.querySelectorAll(".kb-mod-del").forEach((btn) => {
    btn.addEventListener("click", () => {
      currentRig.modules.splice(Number(btn.dataset.idx), 1);
      renderModulesTable();
      drawKitbashBlueprint();
      scheduleKbValidation();
    });
  });
}

function renderRailTable() {
  const tbody = $("kbRailTbody");
  if (!tbody || !currentRig) return;
  currentRig.sockets = currentRig.sockets || {};
  currentRig.sockets.muzzle_offsets_m = currentRig.sockets.muzzle_offsets_m || { railgun: [], pdc: [] };
  const rails = currentRig.sockets.muzzle_offsets_m.railgun || [];
  tbody.replaceChildren();
  if (rails.length === 0) {
    const tr = document.createElement("tr");
    setSafeMarkup(tr, `<td colspan="3" style="color:var(--muted);">0 railgun muzzles configured (unarmed / tug / courier rig).</td>`);
    tbody.appendChild(tr);
    return;
  }
  rails.forEach((pt, idx) => {
    const tr = document.createElement("tr");
    setSafeMarkup(tr, `
      <td>RAIL #${idx + 1}</td>
      <td>
        <div class="kb-vec3-inline">
          <input type="number" step="0.2" class="attr-num compact kb-rail-x" data-idx="${idx}" value="${Number(pt[0]).toFixed(2)}" aria-label="Railgun ${idx + 1} X">
          <input type="number" step="0.2" class="attr-num compact kb-rail-y" data-idx="${idx}" value="${Number(pt[1]).toFixed(2)}" aria-label="Railgun ${idx + 1} Y">
          <input type="number" step="0.2" class="attr-num compact kb-rail-z" data-idx="${idx}" value="${Number(pt[2]).toFixed(2)}" aria-label="Railgun ${idx + 1} Z">
        </div>
      </td>
      <td><button type="button" class="btn danger kb-rail-del" data-idx="${idx}" style="padding:3px 7px;font-size:10px;">DEL</button></td>
    `);
    tbody.appendChild(tr);
  });
  tbody.querySelectorAll("input").forEach((inp) => {
    inp.addEventListener("input", () => {
      const i = Number(inp.dataset.idx);
      const row = inp.closest("tr");
      currentRig.sockets.muzzle_offsets_m.railgun[i] = [
        Number(row.querySelector(".kb-rail-x").value || 0),
        Number(row.querySelector(".kb-rail-y").value || 0),
        Number(row.querySelector(".kb-rail-z").value || 0),
      ];
      drawKitbashBlueprint();
      scheduleKbValidation();
    });
  });
  tbody.querySelectorAll(".kb-rail-del").forEach((btn) => {
    btn.addEventListener("click", () => {
      currentRig.sockets.muzzle_offsets_m.railgun.splice(Number(btn.dataset.idx), 1);
      renderRailTable();
      drawKitbashBlueprint();
      scheduleKbValidation();
    });
  });
}

function renderPdcTable() {
  const tbody = $("kbPdcTbody");
  if (!tbody || !currentRig) return;
  currentRig.sockets = currentRig.sockets || {};
  currentRig.sockets.muzzle_offsets_m = currentRig.sockets.muzzle_offsets_m || { railgun: [], pdc: [] };
  const pdcs = currentRig.sockets.muzzle_offsets_m.pdc || [];
  const norms = currentRig.sockets.pdc_normals || [];
  while (norms.length < pdcs.length) norms.push([0, 0, 1]);
  currentRig.sockets.pdc_normals = norms;

  tbody.replaceChildren();
  if (pdcs.length === 0) {
    const tr = document.createElement("tr");
    setSafeMarkup(tr, `<td colspan="4" style="color:var(--muted);">0 PDC turrets configured.</td>`);
    tbody.appendChild(tr);
    return;
  }
  pdcs.forEach((pt, idx) => {
    const n = norms[idx] || [0, 0, 1];
    const tr = document.createElement("tr");
    setSafeMarkup(tr, `
      <td>PDC #${idx + 1}</td>
      <td>
        <div class="kb-vec3-inline">
          <input type="number" step="0.2" class="attr-num compact kb-pdc-x" data-idx="${idx}" value="${Number(pt[0]).toFixed(2)}" aria-label="PDC ${idx + 1} X">
          <input type="number" step="0.2" class="attr-num compact kb-pdc-y" data-idx="${idx}" value="${Number(pt[1]).toFixed(2)}" aria-label="PDC ${idx + 1} Y">
          <input type="number" step="0.2" class="attr-num compact kb-pdc-z" data-idx="${idx}" value="${Number(pt[2]).toFixed(2)}" aria-label="PDC ${idx + 1} Z">
        </div>
      </td>
      <td>
        <div class="kb-vec3-inline">
          <input type="number" step="0.05" min="-1" max="1" class="attr-num compact kb-pdc-nx" data-idx="${idx}" value="${Number(n[0]).toFixed(2)}" aria-label="PDC ${idx + 1} normal X">
          <input type="number" step="0.05" min="-1" max="1" class="attr-num compact kb-pdc-ny" data-idx="${idx}" value="${Number(n[1]).toFixed(2)}" aria-label="PDC ${idx + 1} normal Y">
          <input type="number" step="0.05" min="-1" max="1" class="attr-num compact kb-pdc-nz" data-idx="${idx}" value="${Number(n[2]).toFixed(2)}" aria-label="PDC ${idx + 1} normal Z">
        </div>
      </td>
      <td><button type="button" class="btn danger kb-pdc-del" data-idx="${idx}" style="padding:3px 7px;font-size:10px;">DEL</button></td>
    `);
    tbody.appendChild(tr);
  });
  tbody.querySelectorAll("input").forEach((inp) => {
    inp.addEventListener("input", () => {
      const i = Number(inp.dataset.idx);
      const row = inp.closest("tr");
      currentRig.sockets.muzzle_offsets_m.pdc[i] = [
        Number(row.querySelector(".kb-pdc-x").value || 0),
        Number(row.querySelector(".kb-pdc-y").value || 0),
        Number(row.querySelector(".kb-pdc-z").value || 0),
      ];
      currentRig.sockets.pdc_normals[i] = [
        Number(row.querySelector(".kb-pdc-nx").value || 0),
        Number(row.querySelector(".kb-pdc-ny").value || 0),
        Number(row.querySelector(".kb-pdc-nz").value || 0),
      ];
      drawKitbashBlueprint();
      scheduleKbValidation();
    });
  });
  tbody.querySelectorAll(".kb-pdc-del").forEach((btn) => {
    btn.addEventListener("click", () => {
      const idx = Number(btn.dataset.idx);
      currentRig.sockets.muzzle_offsets_m.pdc.splice(idx, 1);
      currentRig.sockets.pdc_normals.splice(idx, 1);
      renderPdcTable();
      drawKitbashBlueprint();
      scheduleKbValidation();
    });
  });
}

function playSynthPreview(sourceStr, pitchScale, gainDb, fallbackFreqs) {
  try {
    const AudioContextCls = window.AudioContext || window.webkitAudioContext;
    if (!AudioContextCls) return;
    if (!audioCtx) audioCtx = new AudioContextCls();
    if (audioCtx.state === "suspended") audioCtx.resume();

    let [f1, f2, durMs] = fallbackFreqs;
    const m = /^synth:(\d{2,4})(?::(\d{2,4}))?:(\d{2,4})$/.exec(String(sourceStr || "").trim());
    if (m) {
      f1 = Number(m[1]);
      f2 = m[2] ? Number(m[2]) : f1;
      durMs = Number(m[3]);
    }
    const p = Math.max(0.5, Math.min(2.0, Number(pitchScale || 1.0)));
    const linGain = Math.min(0.35, 0.14 * Math.pow(10, Number(gainDb || 0) / 20));
    const durS = Math.max(0.04, Math.min(1.5, durMs / 1000));

    const now = audioCtx.currentTime;
    const osc = audioCtx.createOscillator();
    const gain = audioCtx.createGain();
    osc.type = "sawtooth";
    osc.frequency.setValueAtTime(f1 * p, now);
    osc.frequency.linearRampToValueAtTime(f2 * p, now + durS);
    gain.gain.setValueAtTime(linGain, now);
    gain.gain.exponentialRampToValueAtTime(0.001, now + durS);
    osc.connect(gain);
    gain.connect(audioCtx.destination);
    osc.start(now);
    osc.stop(now + durS);
  } catch (_e) {}
}

function renderAudioTable() {
  const tbody = $("kbAudioTbody");
  if (!tbody || !currentRig) return;
  currentRig.vfx_audio = currentRig.vfx_audio || {};
  const bindings = currentRig.vfx_audio.audio_bindings || {};
  currentRig.vfx_audio.audio_bindings = bindings;
  tbody.replaceChildren();

  for (const slot of AUDIO_SLOTS) {
    const entry = bindings[slot.id] || { source: slot.defaultSrc, pitch_scale: 1.0, gain_db: 0.0 };
    bindings[slot.id] = entry;
    const tr = document.createElement("tr");
    const datalistId = `kbAudioList_${slot.id}`;
    const optsHtml = STOCK_WAV_OPTIONS.map((s) => `<option value="${escapeHtml(s)}"></option>`).join("");
    setSafeMarkup(tr, `
      <td>
        <strong>${escapeHtml(slot.id)}</strong>
        <span class="stock-ref">${escapeHtml(slot.label)}</span>
      </td>
      <td>
        <input type="text" list="${datalistId}" class="attr-num kb-aud-src" data-slot="${slot.id}" value="${escapeHtml(entry.source)}" aria-label="${slot.label} audio source" style="inline-size:185px;">
        <datalist id="${datalistId}">${optsHtml}</datalist>
      </td>
      <td>
        <input type="number" step="0.05" min="0.5" max="2.0" class="attr-num compact kb-aud-pitch" data-slot="${slot.id}" value="${Number(entry.pitch_scale ?? 1.0).toFixed(2)}" aria-label="${slot.label} pitch scale">
      </td>
      <td>
        <input type="number" step="0.5" min="-24" max="6" class="attr-num compact kb-aud-gain" data-slot="${slot.id}" value="${Number(entry.gain_db ?? 0.0).toFixed(1)}" aria-label="${slot.label} gain dB">
      </td>
      <td>
        <button type="button" class="btn teal kb-aud-test" data-slot="${slot.id}" style="padding:3px 8px;font-size:10px;">TEST</button>
      </td>
    `);
    tbody.appendChild(tr);
  }

  tbody.querySelectorAll("input").forEach((inp) => {
    inp.addEventListener("input", () => {
      const slotId = inp.dataset.slot;
      const row = inp.closest("tr");
      currentRig.vfx_audio.audio_bindings[slotId] = {
        source: row.querySelector(".kb-aud-src").value.trim().toLowerCase(),
        pitch_scale: Number(row.querySelector(".kb-aud-pitch").value || 1.0),
        gain_db: Number(row.querySelector(".kb-aud-gain").value || 0.0),
      };
      scheduleKbValidation();
    });
  });

  tbody.querySelectorAll(".kb-aud-test").forEach((btn) => {
    btn.addEventListener("click", () => {
      const slotMeta = AUDIO_SLOTS.find((s) => s.id === btn.dataset.slot) || AUDIO_SLOTS[0];
      const entry = currentRig.vfx_audio.audio_bindings[slotMeta.id] || {};
      playSynthPreview(entry.source, entry.pitch_scale, entry.gain_db, slotMeta.testFreqs);
      setKbToast(`Auditioned '${slotMeta.id}' (${entry.source} · pitch ${entry.pitch_scale}× · ${entry.gain_db} dB).`);
    });
  });
}

function renderMfdWidgetsTable() {
  const tbody = $("kbMfdWidgetsTbody");
  if (!tbody || !currentRig) return;
  currentRig.mfd_layout = currentRig.mfd_layout || { preset_id: "combat_wall", custom_widgets: [] };
  const widgets = Array.isArray(currentRig.mfd_layout.custom_widgets) ? currentRig.mfd_layout.custom_widgets : [];
  currentRig.mfd_layout.custom_widgets = widgets;
  tbody.replaceChildren();
  if (widgets.length === 0) {
    const tr = document.createElement("tr");
    setSafeMarkup(tr, `<td colspan="4" style="color:var(--muted);">Using stock preset tiles from <strong>${escapeHtml(currentRig.mfd_layout.preset_id)}</strong> — click + ADD CUSTOM MFD TILE to override.</td>`);
    tbody.appendChild(tr);
    return;
  }
  widgets.forEach((w, idx) => {
    const tr = document.createElement("tr");
    setSafeMarkup(tr, `
      <td><input type="text" class="attr-num kb-wgt-id" data-idx="${idx}" value="${escapeHtml(w.id)}" aria-label="Tile ${idx + 1} ID" style="inline-size:125px;"></td>
      <td>${escapeHtml(w.kind)}</td>
      <td><input type="number" min="2" max="12" step="1" class="attr-num compact kb-wgt-cols" data-idx="${idx}" value="${Number(w.cols || 6)}" aria-label="Tile ${idx + 1} columns"></td>
      <td><button type="button" class="btn danger kb-wgt-del" data-idx="${idx}" style="padding:3px 7px;font-size:10px;">DEL</button></td>
    `);
    tbody.appendChild(tr);
  });
  tbody.querySelectorAll("input").forEach((inp) => {
    inp.addEventListener("input", () => {
      const i = Number(inp.dataset.idx);
      const row = inp.closest("tr");
      currentRig.mfd_layout.custom_widgets[i].id = row.querySelector(".kb-wgt-id").value.trim().toLowerCase();
      currentRig.mfd_layout.custom_widgets[i].cols = Number(row.querySelector(".kb-wgt-cols").value || 6);
      scheduleKbValidation();
    });
  });
  tbody.querySelectorAll(".kb-wgt-del").forEach((btn) => {
    btn.addEventListener("click", () => {
      currentRig.mfd_layout.custom_widgets.splice(Number(btn.dataset.idx), 1);
      renderMfdWidgetsTable();
      scheduleKbValidation();
    });
  });
}

// --- 1:1 Multi-View Orthographic Blueprint & Mach-Diamond Plume Canvas ---

function projectShipVec(vec3) {
  const [x, y, z] = vec3;
  if (viewState.plane === "side") return { u: x, v: z }; // +X right, +Z up
  if (viewState.plane === "top") return { u: x, v: y };  // +X right, +Y up (port)
  return { u: y, v: z };                                 // BOW: +Y right, +Z up
}

function unprojectDeltaToVec(vec3, newU, newV) {
  const out = [...vec3];
  if (viewState.plane === "side") {
    out[0] = Number(newU.toFixed(2));
    out[2] = Number(newV.toFixed(2));
  } else if (viewState.plane === "top") {
    out[0] = Number(newU.toFixed(2));
    out[1] = Number(newV.toFixed(2));
  } else {
    out[1] = Number(newU.toFixed(2));
    out[2] = Number(newV.toFixed(2));
  }
  return out;
}

function drawKitbashBlueprint() {
  const cv = $("kbBlueprintCanvas");
  if (!cv || !currentRig) return;
  const ctx = cv.getContext("2d");
  const Wpx = cv.width;
  const Hpx = cv.height;
  ctx.clearRect(0, 0, Wpx, Hpx);

  ctx.fillStyle = "#030711";
  ctx.fillRect(0, 0, Wpx, Hpx);

  const sock = currentRig.sockets || {};
  const [L, B, H] = sock.dimensions_m || [48, 13, 12];
  const fx = currentRig.vfx_audio || {};
  const pbr = currentRig.pbr_livery || {};
  const plumeLenM = Math.max(8, L * 0.48 * Number(fx.plume_length_scale ?? 1.15));

  const spanU = viewState.plane === "bow" ? B * 2.4 : (L + plumeLenM + 18);
  const spanV = viewState.plane === "top" ? B * 2.6 : H * 2.6;
  const baseScale = Math.min((Wpx - 56) / Math.max(16, spanU), (Hpx - 46) / Math.max(10, spanV));
  const ppm = Math.max(1.2, baseScale * viewState.zoom);
  viewState.pxPerMeter = ppm;
  const ox = viewState.plane === "bow" ? Wpx * 0.5 : Wpx * 0.5 + plumeLenM * 0.22 * ppm;
  const oy = Hpx * 0.5;
  viewState.originPx = { x: ox, y: oy };

  const toPx = (u, v) => ({ x: ox + u * ppm, y: oy - v * ppm });

  // 10 m & 2 m engineering grid
  const stepM = L > 110 ? 20 : 10;
  ctx.strokeStyle = "rgba(70, 108, 152, 0.22)";
  ctx.lineWidth = 1;
  for (let gm = -300; gm <= 300; gm += stepM) {
    const p = toPx(gm, gm);
    if (p.x >= 0 && p.x <= Wpx) {
      ctx.beginPath();
      ctx.moveTo(p.x, 0);
      ctx.lineTo(p.x, Hpx);
      ctx.stroke();
    }
    if (p.y >= 0 && p.y <= Hpx) {
      ctx.beginPath();
      ctx.moveTo(0, p.y);
      ctx.lineTo(Wpx, p.y);
      ctx.stroke();
    }
  }

  // Centerline axes
  ctx.strokeStyle = "rgba(124, 232, 255, 0.28)";
  ctx.setLineDash([4, 4]);
  ctx.beginPath();
  ctx.moveTo(0, oy);
  ctx.lineTo(Wpx, oy);
  ctx.moveTo(ox, 0);
  ctx.lineTo(ox, Hpx);
  ctx.stroke();
  ctx.setLineDash([]);

  // 1.25x Kitbash bounding-box envelope limit
  const envHalfU = viewState.plane === "bow" ? B * 0.625 + 6.0 : L * 0.625;
  const envHalfV = viewState.plane === "top" ? B * 0.625 + 6.0 : H * 0.625 + 4.0;
  const envTL = toPx(-envHalfU, envHalfV);
  ctx.strokeStyle = "rgba(255, 178, 117, 0.26)";
  ctx.setLineDash([3, 3]);
  ctx.strokeRect(envTL.x, envTL.y, envHalfU * 2 * ppm, envHalfV * 2 * ppm);
  ctx.setLineDash([]);

  // Epstein Volumetric Plume & Mach-Diamond Standing Shockwaves (SIDE / TOP views)
  const bell = sock.drive_bell_offset_m || [-L * 0.5, 0, 0];
  if (viewState.plane !== "bow") {
    const bp = projectShipVec(bell);
    const bPx = toPx(bp.u, bp.v);
    const pLenPx = plumeLenM * ppm;
    const pRadPx = Math.max(7, Math.min(B, H) * 0.36 * ppm);

    const grad = ctx.createLinearGradient(bPx.x, bPx.y, bPx.x - pLenPx, bPx.y);
    grad.addColorStop(0.0, normalizeHex(fx.plume_core_hex, "#e8f8ff"));
    grad.addColorStop(0.38, normalizeHex(fx.plume_mid_hex, "#33aaff"));
    grad.addColorStop(0.85, `${normalizeHex(fx.plume_tail_hex, "#9b6bff")}66`);
    grad.addColorStop(1.0, "rgba(0,0,0,0)");
    ctx.fillStyle = grad;
    ctx.beginPath();
    ctx.moveTo(bPx.x, bPx.y - pRadPx * 0.42);
    ctx.lineTo(bPx.x - pLenPx, bPx.y - pRadPx * 1.15);
    ctx.lineTo(bPx.x - pLenPx, bPx.y + pRadPx * 1.15);
    ctx.lineTo(bPx.x, bPx.y + pRadPx * 0.42);
    ctx.closePath();
    ctx.fill();

    // Standing Mach shock diamonds scaled by mach_diamond_intensity
    const machGain = Number(fx.mach_diamond_intensity ?? 1.35);
    if (machGain > 0.05) {
      const count = Math.min(6, Math.max(2, Math.round(3 + machGain)));
      for (let d = 0; d < count; d++) {
        const frac = (d + 0.55) / (count + 0.8);
        const cx = bPx.x - pLenPx * frac * 0.78;
        const dw = (pLenPx / (count * 2.3)) * Math.min(1.5, 0.65 + machGain * 0.35);
        const dh = pRadPx * (1.0 - frac * 0.55) * 0.52;
        ctx.fillStyle = normalizeHex(fx.plume_core_hex, "#ffffff");
        ctx.globalAlpha = Math.min(0.92, (1.0 - frac * 0.7) * 0.55 * machGain);
        ctx.beginPath();
        ctx.moveTo(cx + dw, bPx.y);
        ctx.lineTo(cx, bPx.y - dh);
        ctx.lineTo(cx - dw, bPx.y);
        ctx.lineTo(cx, bPx.y + dh);
        ctx.closePath();
        ctx.fill();
      }
      ctx.globalAlpha = 1.0;
    }
  }

  // Primary 1:1 Hull Silhouette
  const hullFill = normalizeHex(pbr.albedo_tint_hex, "#c8daf0");
  const hullTrim = normalizeHex(pbr.trim_accent_hex, "#7ce8ff");
  ctx.fillStyle = `${hullFill}33`;
  ctx.strokeStyle = hullTrim;
  ctx.lineWidth = 1.8;

  if (viewState.plane === "bow") {
    const tl = toPx(-B * 0.5, H * 0.5);
    ctx.beginPath();
    ctx.ellipse(ox, oy, (B * 0.5) * ppm, (H * 0.5) * ppm, 0, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();
    ctx.strokeStyle = "rgba(124,232,255,0.35)";
    ctx.strokeRect(tl.x, tl.y, B * ppm, H * ppm);
  } else {
    const halfSpanV = (viewState.plane === "top" ? B : H) * 0.5;
    const stern = toPx(-L * 0.5, 0);
    const shoulderTop = toPx(L * 0.22, halfSpanV);
    const sternTop = toPx(-L * 0.46, halfSpanV * 0.88);
    const bowTop = toPx(L * 0.5, halfSpanV * 0.34);
    const bowBot = toPx(L * 0.5, -halfSpanV * 0.34);
    const shoulderBot = toPx(L * 0.22, -halfSpanV);
    const sternBot = toPx(-L * 0.46, -halfSpanV * 0.88);

    ctx.beginPath();
    ctx.moveTo(stern.x, sternTop.y);
    ctx.lineTo(shoulderTop.x, shoulderTop.y);
    ctx.lineTo(bowTop.x, bowTop.y);
    ctx.lineTo(bowBot.x, bowBot.y);
    ctx.lineTo(shoulderBot.x, shoulderBot.y);
    ctx.lineTo(stern.x, sternBot.y);
    ctx.closePath();
    ctx.fill();
    ctx.stroke();
  }

  // Modular Kitbash Sub-Parts (including Port/Starboard Mirrors)
  const mods = Array.isArray(currentRig.modules) ? currentRig.modules : [];
  for (const mod of mods) {
    const instances = [mod.offset_m || [0, 0, 0]];
    if (mod.mirror_port_starboard && Math.abs((mod.offset_m || [0, 0, 0])[1]) > 0.25) {
      instances.push([mod.offset_m[0], -mod.offset_m[1], mod.offset_m[2]]);
    }
    const scl = mod.scale_m || [4, 2, 2];
    const su = viewState.plane === "bow" ? scl[1] : scl[0];
    const sv = viewState.plane === "top" ? scl[1] : scl[2];
    instances.forEach((offVec, mIdx) => {
      const c = projectShipVec(offVec);
      const tl = toPx(c.u - su * 0.5, c.v + sv * 0.5);
      ctx.fillStyle = `${hullTrim}38`;
      ctx.strokeStyle = mIdx === 0 ? hullTrim : `${hullTrim}aa`;
      ctx.lineWidth = 1.3;
      ctx.fillRect(tl.x, tl.y, su * ppm, sv * ppm);
      ctx.strokeRect(tl.x, tl.y, su * ppm, sv * ppm);
    });
  }

  // Forward Docking Collar 4.5 m Radial Capture Corridor
  const collar = sock.dock_collar_offset_m || [L * 0.5, 0, 0];
  const cp = projectShipVec(collar);
  const cPx = toPx(cp.u, cp.v);
  ctx.strokeStyle = "rgba(98, 245, 168, 0.55)";
  ctx.setLineDash([4, 3]);
  if (viewState.plane === "bow") {
    ctx.beginPath();
    ctx.arc(cPx.x, cPx.y, 4.5 * ppm, 0, Math.PI * 2);
    ctx.stroke();
  } else {
    ctx.strokeRect(cPx.x, cPx.y - 4.5 * ppm, 12 * ppm, 9.0 * ppm);
  }
  ctx.setLineDash([]);

  // Windowed Bridge Forward Sightline Ray
  const eye = sock.bridge_eye_offset_m || [L * 0.22, 0, H * 0.42];
  if (sock.bridge_class !== "LARGE_CIC" && viewState.plane !== "bow") {
    const ep = projectShipVec(eye);
    const ePx = toPx(ep.u, ep.v);
    ctx.strokeStyle = "rgba(124, 232, 255, 0.55)";
    ctx.setLineDash([2, 3]);
    ctx.beginPath();
    ctx.moveTo(ePx.x, ePx.y);
    ctx.lineTo(ePx.x + L * 0.65 * ppm, ePx.y);
    ctx.stroke();
    ctx.setLineDash([]);
  }

  // Build Draggable Socket Handles + Firing Cones
  const handles = [];
  const pushHandle = (kind, index, label, vec, color) => {
    const p = projectShipVec(vec);
    const px = toPx(p.u, p.v);
    handles.push({ kind, index, label, vec, x: px.x, y: px.y, color });
  };

  pushHandle("bridge", 0, "EYE", eye, "#7ce8ff");
  pushHandle("dock", 0, "DOCK", collar, "#62f5a8");
  pushHandle("drive", 0, "BELL", bell, "#ff9e44");
  pushHandle("tether", 0, "WINCH", sock.tether_hardpoint_m || [L * 0.44, 0, -H * 0.22], "#d4a5ff");

  const rails = sock.muzzle_offsets_m?.railgun || [];
  rails.forEach((rp, idx) => {
    pushHandle("rail", idx, `R${idx + 1}`, rp, normalizeHex(fx.railgun_beam_hex, "#7ce8ff"));
    if (viewState.plane !== "bow") {
      const p = projectShipVec(rp);
      const px = toPx(p.u, p.v);
      ctx.strokeStyle = normalizeHex(fx.railgun_beam_hex, "#7ce8ff");
      ctx.lineWidth = 1.6;
      ctx.beginPath();
      ctx.moveTo(px.x, px.y);
      ctx.lineTo(px.x + 14 * ppm, px.y);
      ctx.stroke();
    }
  });

  const pdcs = sock.muzzle_offsets_m?.pdc || [];
  const norms = sock.pdc_normals || [];
  const pdcColor = normalizeHex(fx.pdc_tracer_hex, "#ffb86b");
  pdcs.forEach((pp, idx) => {
    pushHandle("pdc", idx, `P${idx + 1}`, pp, pdcColor);
    const n = norms[idx] || [0, 0, 1];
    const np = projectShipVec(n);
    const p = projectShipVec(pp);
    const px = toPx(p.u, p.v);
    const nLen = Math.hypot(np.u, np.v);
    if (nLen > 0.08) {
      const ang = Math.atan2(-np.v, np.u);
      const coneRad = Math.max(18, 7.5 * ppm);
      ctx.fillStyle = `${pdcColor}26`;
      ctx.strokeStyle = `${pdcColor}88`;
      ctx.beginPath();
      ctx.moveTo(px.x, px.y);
      ctx.arc(px.x, px.y, coneRad, ang - 0.65, ang + 0.65);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
    }
  });

  viewState.handles = handles;
  ctx.font = "700 10px 'JetBrains Mono', monospace";
  for (const h of handles) {
    ctx.fillStyle = h.color;
    ctx.strokeStyle = "#030711";
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.arc(h.x, h.y, 5.5, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();
    ctx.fillText(h.label, h.x + 7, h.y - 5);
  }

  // Scale Legend HUD
  ctx.fillStyle = "rgba(180, 210, 240, 0.85)";
  const planeTitle =
    viewState.plane === "side"
      ? "SIDE (X–Z) · +X BOW RIGHT · +Z DORSAL UP"
      : viewState.plane === "top"
        ? "TOP (X–Y) · +X BOW RIGHT · +Y PORT UP"
        : "BOW (Y–Z) · +Y PORT RIGHT · +Z DORSAL UP";
  ctx.fillText(`${planeTitle} · ${L.toFixed(1)}×${B.toFixed(1)}×${H.toFixed(1)} m · GRID ${stepM} m`, 10, 16);
}

function wireCanvasDragging() {
  const cv = $("kbBlueprintCanvas");
  if (!cv) return;

  const getLocalPx = (ev) => {
    const rect = cv.getBoundingClientRect();
    const sx = cv.width / Math.max(1, rect.width);
    const sy = cv.height / Math.max(1, rect.height);
    return { x: (ev.clientX - rect.left) * sx, y: (ev.clientY - rect.top) * sy };
  };

  cv.addEventListener("pointerdown", (ev) => {
    if (!currentRig) return;
    const pt = getLocalPx(ev);
    let best = null;
    let bestDist = 16;
    for (const h of viewState.handles) {
      const d = Math.hypot(pt.x - h.x, pt.y - h.y);
      if (d < bestDist) {
        bestDist = d;
        best = h;
      }
    }
    if (best) {
      viewState.draggingHandle = best;
      viewState.pointerId = ev.pointerId;
      cv.setPointerCapture(ev.pointerId);
      ev.preventDefault();
    }
  });

  cv.addEventListener("pointermove", (ev) => {
    if (!viewState.draggingHandle || ev.pointerId !== viewState.pointerId || !currentRig) return;
    const pt = getLocalPx(ev);
    const u = (pt.x - viewState.originPx.x) / viewState.pxPerMeter;
    const v = (viewState.originPx.y - pt.y) / viewState.pxPerMeter;
    const h = viewState.draggingHandle;
    const updated = unprojectDeltaToVec(h.vec, u, v);
    h.vec = updated;

    const sock = currentRig.sockets;
    if (h.kind === "bridge") {
      sock.bridge_eye_offset_m = updated;
      $("kbBridgeX").value = String(updated[0]);
      $("kbBridgeY").value = String(updated[1]);
      $("kbBridgeZ").value = String(updated[2]);
    } else if (h.kind === "dock") {
      sock.dock_collar_offset_m = updated;
      $("kbDockX").value = String(updated[0]);
      $("kbDockY").value = String(updated[1]);
      $("kbDockZ").value = String(updated[2]);
    } else if (h.kind === "drive") {
      sock.drive_bell_offset_m = updated;
      $("kbDriveX").value = String(updated[0]);
      $("kbDriveY").value = String(updated[1]);
      $("kbDriveZ").value = String(updated[2]);
    } else if (h.kind === "tether") {
      sock.tether_hardpoint_m = updated;
      $("kbTetherX").value = String(updated[0]);
      $("kbTetherY").value = String(updated[1]);
      $("kbTetherZ").value = String(updated[2]);
    } else if (h.kind === "rail") {
      sock.muzzle_offsets_m.railgun[h.index] = updated;
      renderRailTable();
    } else if (h.kind === "pdc") {
      sock.muzzle_offsets_m.pdc[h.index] = updated;
      const [L, B, H] = sock.dimensions_m || [48, 13, 12];
      const gx = updated[0] / Math.max(1, (L * 0.5) ** 2);
      const gy = updated[1] / Math.max(1, (B * 0.5) ** 2);
      const gz = updated[2] / Math.max(1, (H * 0.5) ** 2);
      const mag = Math.hypot(gx, gy, gz) || 1;
      sock.pdc_normals[h.index] = [
        Number((gx / mag).toFixed(3)),
        Number((gy / mag).toFixed(3)),
        Number((gz / mag).toFixed(3)),
      ];
      renderPdcTable();
    }

    $("kbCanvasHint").textContent = `Dragging ${h.label} → [${updated[0].toFixed(2)}, ${updated[1].toFixed(2)}, ${updated[2].toFixed(2)}] m`;
    drawKitbashBlueprint();
    scheduleKbValidation();
  });

  const endDrag = (ev) => {
    if (viewState.draggingHandle && ev.pointerId === viewState.pointerId) {
      viewState.draggingHandle = null;
      viewState.pointerId = null;
    }
  };
  cv.addEventListener("pointerup", endDrag);
  cv.addEventListener("pointercancel", endDrag);
}

// --- API Calls: Presets, Live Validation, Binary Asset Uploads, Persistence & Apply to Hull ---

function scheduleKbValidation() {
  if (validateTimer) clearTimeout(validateTimer);
  validateTimer = setTimeout(runKbValidation, 90);
}

async function runKbValidation() {
  if (!currentRig || !bridge()) return;
  syncFormIntoCurrentRig();
  const res = await bridge().apiCall("POST", "/api/v2/creator/kitbash/validate", { kitbash: currentRig });
  const banner = $("kbCertBanner");
  const warnEl = $("kbWarnList");

  if (!res.ok || !res.data?.valid) {
    const errMsg = res.data?.error || `HTTP ${res.status}`;
    banner.textContent = `CLEARANCE / SCHEMA VIOLATION · ${errMsg}`;
    banner.classList.add("invalid");
    $("kbMetricCollar").textContent = "BLOCKED";
    $("kbMetricCollar").className = "metric-val danger";
    return;
  }

  const m = res.data.metrics || {};
  const warns = res.data.warnings || [];
  banner.textContent = "CERTIFIED · 1:1 SOCKET CLEARANCE, MFD LINK & FX VALID";
  banner.classList.remove("invalid");

  if (warns.length > 0) {
    setSafeMarkup(warnEl, warns.map((w) => `<li>${escapeHtml(w)}</li>`).join(""));
    warnEl.classList.remove("hidden");
  } else {
    warnEl.replaceChildren();
    warnEl.classList.add("hidden");
  }

  const dims = m.dimensions_m || [0, 0, 0];
  $("kbMetricEnvelope").textContent = `${dims[0]}×${dims[1]}×${dims[2]} m (R=${m.bounding_radius_m}m)`;
  $("kbMetricModules").textContent = `${m.module_count} (${m.rendered_submesh_count} meshes)`;
  $("kbMetricSockets").textContent = `${m.railgun_socket_count} RAIL · ${m.pdc_socket_count} PDC`;

  const cov = Number(m.pdc_sky_coverage_pct || 0);
  $("kbMetricPdcSky").textContent = `${cov.toFixed(1)}%`;
  $("kbMetricPdcSky").className = `metric-val ${cov >= 65 || m.pdc_socket_count < 2 ? "ok" : "warn"}`;

  const glbInfo = m.custom_glb_inspected;
  $("kbMetricCollar").textContent = glbInfo
    ? `CLEAR · GLB ${glbInfo.longest_span_m}m`
    : `CLEAR (+${m.collar_forward_clearance_m}m · 4.5m bore)`;
  $("kbMetricCollar").className = "metric-val ok";

  $("kbMetricMfd").textContent =
    m.mfd_custom_widget_count > 0
      ? `${m.mfd_preset_id} (${m.mfd_custom_widget_count} custom)`
      : String(m.mfd_preset_id || "combat_wall");
}

async function loadKbPreset(kind) {
  if (!bridge()) return;
  currentPresetKind = kind;
  const res = await bridge().apiCall("GET", `/api/v2/creator/kitbash/preset/${encodeURIComponent(kind)}`);
  const presetDoc = res.data?.kitbash || res.data?.preset;
  if (!res.ok || !presetDoc) {
    setKbToast(`Failed to load preset '${kind}': ${res.data?.error || res.status}`, true);
    return;
  }
  applyRigToForm(presetDoc);
  setKbToast(`Loaded 1:1 kitbash preset '${presetDoc.title}'.`);
}

async function loadSavedKitbash() {
  const kid = $("kbSelect")?.value;
  if (!kid || !bridge()) return;
  const res = await bridge().apiCall("GET", `/api/v2/creator/kitbash/${encodeURIComponent(kid)}`);
  if (!res.ok || !res.data?.kitbash) {
    setKbToast(`Load failed: ${res.data?.error || res.status}`, true);
    return;
  }
  applyRigToForm(res.data.kitbash);
  setKbToast(`Loaded saved kitbash rig '${kid}'.`);
}

async function saveCurrentKitbash() {
  if (!currentRig || !bridge()) return false;
  syncFormIntoCurrentRig();
  const res = await bridge().apiCall("POST", "/api/v2/creator/kitbash/save", { kitbash: currentRig });
  if (!res.ok) {
    setKbToast(`Save rejected: ${res.data?.error || res.status}`, true);
    return false;
  }
  const savedId = res.data?.item_id || res.data?.kitbash_id || res.data?.id || currentRig.kitbash_id;
  await bridge().reloadCatalogue();
  if ($("kbSelect")) $("kbSelect").value = savedId;
  setKbToast(`Saved kitbash rig '${savedId}' to content/kitbash/${savedId}.json!`);
  await runKbValidation();
  return true;
}

async function deleteCurrentKitbash() {
  const kid = $("kbId")?.value.trim().toLowerCase();
  if (!kid || !bridge()) return;
  const res = await bridge().apiCall("DELETE", `/api/v2/creator/kitbash/${encodeURIComponent(kid)}`);
  if (!res.ok) {
    setKbToast(`Delete failed: ${res.data?.error || res.status}`, true);
    return;
  }
  await bridge().reloadCatalogue();
  setKbToast(`Deleted kitbash rig '${kid}'.`);
}

async function uploadBinaryAsset(kind, fileInputEl) {
  if (!bridge()) return null;
  const file = fileInputEl?.files?.[0];
  if (!file) {
    setKbToast(`Select a .${kind} file first before clicking upload.`, true);
    return null;
  }
  const cleanName = sanitizeAssetFilename(file.name, kind);
  const buf = await file.arrayBuffer();
  const b64 = arrayBufferToBase64(buf);
  const res = await bridge().apiCall("POST", "/api/v2/creator/kitbash/upload-asset", {
    kind,
    filename: cleanName,
    content_b64: b64,
  });
  if (!res.ok) {
    setKbToast(`Asset upload rejected: ${res.data?.error || res.status}`, true);
    return null;
  }
  return res.data;
}

function autoFitSocketsToDimensions() {
  if (!currentRig) return;
  const L = Number($("kbDimLenM").value || 48);
  const B = Number($("kbDimBeamM").value || 13);
  const H = Number($("kbDimHeightM").value || 12);
  const bcls = $("kbBridgeClass").value;

  const eye = bcls === "LARGE_CIC" ? [0, 0, 0] : [Number((L * 0.24).toFixed(2)), 0, Number((H * 0.42).toFixed(2))];
  const collar = [Number((L * 0.5).toFixed(2)), 0, 0];
  const bell = [Number((-L * 0.5).toFixed(2)), 0, 0];
  const tether = [Number((L * 0.44).toFixed(2)), 0, Number((-H * 0.22).toFixed(2))];

  currentRig.sockets.bridge_eye_offset_m = eye;
  currentRig.sockets.dock_collar_offset_m = collar;
  currentRig.sockets.drive_bell_offset_m = bell;
  currentRig.sockets.tether_hardpoint_m = tether;

  const railCount = Math.max(0, (currentRig.sockets.muzzle_offsets_m?.railgun || []).length);
  const rails = [];
  for (let i = 0; i < railCount; i++) {
    const yOff = railCount === 1 ? 0 : (i % 2 === 0 ? 1 : -1) * Number((B * 0.24).toFixed(2));
    const zOff = i >= 2 ? Number((-H * 0.18).toFixed(2)) : Number((H * 0.18).toFixed(2));
    rails.push([Number((L * 0.45).toFixed(2)), yOff, zOff]);
  }
  currentRig.sockets.muzzle_offsets_m.railgun = rails;

  const pdcCount = Math.max(0, (currentRig.sockets.muzzle_offsets_m?.pdc || []).length);
  const templates = [
    [0.18, 0.0, 0.52, [0.2, 0.0, 0.98]],
    [-0.18, 0.0, -0.52, [-0.2, 0.0, -0.98]],
    [0.06, 0.52, 0.12, [0.08, 0.98, 0.18]],
    [0.06, -0.52, 0.12, [0.08, -0.98, 0.18]],
    [0.3, 0.44, -0.25, [0.35, 0.85, -0.39]],
    [0.3, -0.44, -0.25, [0.35, -0.85, -0.39]],
    [-0.28, 0.44, 0.25, [-0.35, 0.85, 0.39]],
    [-0.28, -0.44, 0.25, [-0.35, -0.85, 0.39]],
  ];
  const pdcs = [];
  const norms = [];
  for (let i = 0; i < Math.min(8, pdcCount); i++) {
    const t = templates[i];
    pdcs.push([Number((L * t[0]).toFixed(2)), Number((B * t[1]).toFixed(2)), Number((H * t[2]).toFixed(2))]);
    norms.push(t[3]);
  }
  currentRig.sockets.muzzle_offsets_m.pdc = pdcs;
  currentRig.sockets.pdc_normals = norms;

  applyRigToForm(currentRig);
  setKbToast(`Auto-fitted 1:1 hardpoint sockets & outward PDC normals to ${L}×${B}×${H} m envelope.`);
}

function syncDimensionsFromSelectedHull() {
  const hid = $("kbTargetHullSelect")?.value;
  const cat = bridge()?.getCatalogue();
  const h = cat?.hulls?.[hid];
  if (!h || !currentRig) {
    setKbToast("Select a saved custom CS-01 hull first.", true);
    return;
  }
  const geom = h.geometry || {};
  const dims = geom.dimensions_m || [48, 13, 12];
  currentRig.base_visual_model = h.visual_model || currentRig.base_visual_model;
  currentRig.sockets.dimensions_m = [...dims];
  currentRig.sockets.bridge_class = geom.bridge_class || "MEDIUM_DECK";

  const hp = h.hardpoints || {};
  const wantRail = Math.min(4, Number(hp.railguns ?? 1));
  const wantPdc = Math.min(8, Number(hp.pd_turrets ?? 2));
  currentRig.sockets.muzzle_offsets_m.railgun = Array.from({ length: wantRail }, () => [dims[0] * 0.45, 0, dims[2] * 0.18]);
  currentRig.sockets.muzzle_offsets_m.pdc = Array.from({ length: wantPdc }, () => [0, 0, dims[2] * 0.52]);

  applyRigToForm(currentRig);
  autoFitSocketsToDimensions();
  setKbToast(`Synced L×W×H (${dims[0]}×${dims[1]}×${dims[2]} m), ${wantRail} rail & ${wantPdc} PDC sockets from '${hid}'.`);
}

async function applyKitbashToSelectedHull() {
  const hid = $("kbTargetHullSelect")?.value;
  if (!hid) {
    setKbToast("Save a custom hull in 01 · SHIPYARD first before applying a kitbash rig.", true);
    return;
  }
  if (!currentRig || !bridge()) return;
  syncFormIntoCurrentRig();
  currentRig.target_hull_id = hid;
  const res = await bridge().apiCall("POST", "/api/v2/creator/kitbash/apply-to-hull", {
    target_hull_id: hid,
    kitbash: currentRig,
  });
  if (!res.ok) {
    setKbToast(`Apply failed: ${res.data?.error || res.status}`, true);
    return;
  }
  const appliedHullId = res.data?.hull_id || res.data?.target_hull_id || hid;
  const appliedKbId = res.data?.kitbash_id || currentRig.kitbash_id;
  await bridge().reloadCatalogue();
  setKbToast(
    `Applied kitbash '${appliedKbId}' (1:1 sockets, Mach plume, audio & /studio MFD) onto custom hull '${appliedHullId}'!`
  );
}

function wireColorInputPair(pickerId, textId) {
  const picker = $(pickerId);
  const txt = $(textId);
  picker?.addEventListener("input", () => {
    if (txt) txt.value = picker.value;
    syncFormIntoCurrentRig();
    drawKitbashBlueprint();
    scheduleKbValidation();
  });
  txt?.addEventListener("change", () => {
    const norm = normalizeHex(txt.value, picker?.value || "#7ce8ff");
    txt.value = norm;
    if (picker) picker.value = norm;
    syncFormIntoCurrentRig();
    drawKitbashBlueprint();
    scheduleKbValidation();
  });
}

function wireKitbashEvents() {
  // Sub-tabs (accessible tablist + ArrowLeft/ArrowRight keyboard nav)
  const tabBtns = Array.from(document.querySelectorAll("#kitbashMain .sub-tab"));
  tabBtns.forEach((btn, idx) => {
    btn.addEventListener("click", () => switchKbSubTab(btn.dataset.kbtab));
    btn.addEventListener("keydown", (ev) => {
      if (ev.key === "ArrowRight" || ev.key === "ArrowLeft") {
        ev.preventDefault();
        const nextIdx = (idx + (ev.key === "ArrowRight" ? 1 : tabBtns.length - 1)) % tabBtns.length;
        tabBtns[nextIdx].focus();
        switchKbSubTab(tabBtns[nextIdx].dataset.kbtab);
      }
    });
  });

  // Load & Presets
  $("kbLoadBtn")?.addEventListener("click", loadSavedKitbash);
  $("kbPresetValkyrieBtn")?.addEventListener("click", () => loadKbPreset("valkyrie_interceptor_rig"));
  $("kbPresetSalvageBtn")?.addEventListener("click", () => loadKbPreset("deep_salvage_gantry_rig"));
  $("kbPresetStealthBtn")?.addEventListener("click", () => loadKbPreset("stealth_prowler_rig"));
  $("kbPresetDreadBtn")?.addEventListener("click", () => loadKbPreset("heavy_dreadnought_rig"));

  // Blueprint View Modes & Zoom
  const setPlane = (plane) => {
    viewState.plane = plane;
    $("kbViewSideBtn")?.classList.toggle("amber", plane === "side");
    $("kbViewTopBtn")?.classList.toggle("amber", plane === "top");
    $("kbViewBowBtn")?.classList.toggle("amber", plane === "bow");
    drawKitbashBlueprint();
  };
  $("kbViewSideBtn")?.addEventListener("click", () => setPlane("side"));
  $("kbViewTopBtn")?.addEventListener("click", () => setPlane("top"));
  $("kbViewBowBtn")?.addEventListener("click", () => setPlane("bow"));
  $("kbZoomInBtn")?.addEventListener("click", () => {
    viewState.zoom = Math.min(3.2, viewState.zoom * 1.22);
    drawKitbashBlueprint();
  });
  $("kbZoomOutBtn")?.addEventListener("click", () => {
    viewState.zoom = Math.max(0.55, viewState.zoom / 1.22);
    drawKitbashBlueprint();
  });
  $("kbZoomResetBtn")?.addEventListener("click", () => {
    viewState.zoom = 1.0;
    drawKitbashBlueprint();
  });
  $("kbAutoSocketsBtn")?.addEventListener("click", autoFitSocketsToDimensions);

  // Color pairs
  wireColorInputPair("kbAlbedoPicker", "kbAlbedoHex");
  wireColorInputPair("kbTrimPicker", "kbTrimHex");
  wireColorInputPair("kbEmissionPicker", "kbEmissionHex");
  wireColorInputPair("kbPlumeCorePicker", "kbPlumeCoreHex");
  wireColorInputPair("kbPlumeMidPicker", "kbPlumeMidHex");
  wireColorInputPair("kbPlumeTailPicker", "kbPlumeTailHex");
  wireColorInputPair("kbOverdrivePicker", "kbOverdriveHex");
  wireColorInputPair("kbRailBeamPicker", "kbRailBeamHex");
  wireColorInputPair("kbPdcTracerPicker", "kbPdcTracerHex");

  // Range sliders
  const bindSlider = (id, readoutId, fmtFn) => {
    const sl = $(id);
    sl?.addEventListener("input", () => {
      const txt = fmtFn(Number(sl.value));
      if ($(readoutId)) $(readoutId).textContent = txt;
      syncRangeSliderCss(sl, txt);
      syncFormIntoCurrentRig();
      drawKitbashBlueprint();
      scheduleKbValidation();
    });
  };
  bindSlider("kbRoughnessSlider", "kbRoughnessVal", (v) => v.toFixed(2));
  bindSlider("kbMetallicSlider", "kbMetallicVal", (v) => v.toFixed(2));
  bindSlider("kbEmissionSlider", "kbEmissionVal", (v) => `${v.toFixed(2)}×`);
  bindSlider("kbMachSlider", "kbMachVal", (v) => `${v.toFixed(2)}×`);
  bindSlider("kbPlumeLenSlider", "kbPlumeLenVal", (v) => `${v.toFixed(2)}×`);

  // General form inputs
  [
    "kbId",
    "kbTitle",
    "kbDesc",
    "kbBaseVisualModel",
    "kbCustomGlbFile",
    "kbDimLenM",
    "kbDimBeamM",
    "kbDimHeightM",
    "kbBridgeClass",
    "kbPdcArcCos",
    "kbBridgeX",
    "kbBridgeY",
    "kbBridgeZ",
    "kbDockX",
    "kbDockY",
    "kbDockZ",
    "kbDriveX",
    "kbDriveY",
    "kbDriveZ",
    "kbTetherX",
    "kbTetherY",
    "kbTetherZ",
    "kbMfdPresetSelect",
  ].forEach((id) => {
    $(id)?.addEventListener("input", () => {
      syncFormIntoCurrentRig();
      if (id === "kbMfdPresetSelect") renderMfdWidgetsTable();
      drawKitbashBlueprint();
      scheduleKbValidation();
    });
    $(id)?.addEventListener("change", () => {
      syncFormIntoCurrentRig();
      if (id === "kbMfdPresetSelect") renderMfdWidgetsTable();
      drawKitbashBlueprint();
      scheduleKbValidation();
    });
  });

  // Binary .glb & .wav Uploads
  $("kbUploadGlbBtn")?.addEventListener("click", async () => {
    const out = await uploadBinaryAsset("glb", $("kbGlbFileInput"));
    if (!out) return;
    $("kbCustomGlbFile").value = out.filename;
    syncFormIntoCurrentRig();
    const span = out.inspection?.longest_span_m ?? "?";
    setKbToast(`Uploaded & validated glTF 2.0 binary '${out.filename}' (1:1 span ${span} m, ${out.inspection?.mesh_count} mesh).`);
    scheduleKbValidation();
  });
  $("kbClearGlbBtn")?.addEventListener("click", () => {
    $("kbCustomGlbFile").value = "";
    syncFormIntoCurrentRig();
    scheduleKbValidation();
  });

  $("kbUploadWavBtn")?.addEventListener("click", async () => {
    const out = await uploadBinaryAsset("wav", $("kbWavFileInput"));
    if (!out || !currentRig) return;
    const slot = $("kbWavSlotTarget")?.value || "alert_klaxon";
    currentRig.vfx_audio.audio_bindings[slot] = {
      ...(currentRig.vfx_audio.audio_bindings[slot] || { pitch_scale: 1.0, gain_db: 0.0 }),
      source: out.filename,
    };
    renderAudioTable();
    setKbToast(
      `Uploaded PCM WAV '${out.filename}' (${out.inspection?.sample_rate_hz} Hz · ${out.inspection?.duration_s}s) & bound to '${slot}'.`
    );
    scheduleKbValidation();
  });

  // Add Kitbash Module / Rail / PDC / MFD Widget
  $("kbAddModuleBtn")?.addEventListener("click", () => {
    if (!currentRig) return;
    if ((currentRig.modules || []).length >= 12) {
      setKbToast("Maximum 12 modular kitbash sub-parts per hull.", true);
      return;
    }
    const kind = $("kbNewModKind")?.value || "nacelle_pod";
    const [L, B, H] = currentRig.sockets?.dimensions_m || [48, 13, 12];
    const idx = (currentRig.modules || []).length + 1;
    currentRig.modules.push({
      module_id: `${kind}_${idx}`,
      part_kind: kind,
      offset_m: [Number((-L * 0.12).toFixed(1)), Number((B * 0.44).toFixed(1)), 0.0],
      scale_m: [Number((L * 0.22).toFixed(1)), Number((B * 0.16).toFixed(1)), Number((H * 0.18).toFixed(1))],
      rotation_deg: [0, 0, 0],
      mirror_port_starboard: true,
    });
    renderModulesTable();
    drawKitbashBlueprint();
    scheduleKbValidation();
  });

  $("kbAddRailBtn")?.addEventListener("click", () => {
    if (!currentRig) return;
    const rails = currentRig.sockets.muzzle_offsets_m.railgun;
    if (rails.length >= 4) {
      setKbToast("Maximum 4 railgun muzzles supported.", true);
      return;
    }
    const [L, B, H] = currentRig.sockets.dimensions_m || [48, 13, 12];
    const sign = rails.length % 2 === 0 ? 1 : -1;
    rails.push([
      Number((L * 0.44).toFixed(2)),
      Number((sign * B * 0.22 * (rails.length > 0 ? 1 : 0)).toFixed(2)),
      Number((H * 0.18).toFixed(2)),
    ]);
    renderRailTable();
    drawKitbashBlueprint();
    scheduleKbValidation();
  });

  $("kbAddPdcBtn")?.addEventListener("click", () => {
    if (!currentRig) return;
    const pdcs = currentRig.sockets.muzzle_offsets_m.pdc;
    if (pdcs.length >= 8) {
      setKbToast("Maximum 8 PDC turrets supported.", true);
      return;
    }
    const [L, B, H] = currentRig.sockets.dimensions_m || [48, 13, 12];
    const templates = [
      [[0.16 * L, 0, 0.52 * H], [0.18, 0, 0.98]],
      [[-0.16 * L, 0, -0.52 * H], [-0.18, 0, -0.98]],
      [[0.05 * L, 0.52 * B, 0.1 * H], [0.08, 0.98, 0.18]],
      [[0.05 * L, -0.52 * B, 0.1 * H], [0.08, -0.98, 0.18]],
      [[0.28 * L, 0.45 * B, -0.22 * H], [0.34, 0.86, -0.38]],
      [[0.28 * L, -0.45 * B, -0.22 * H], [0.34, -0.86, -0.38]],
      [[-0.26 * L, 0.45 * B, 0.22 * H], [-0.34, 0.86, 0.38]],
      [[-0.26 * L, -0.45 * B, 0.22 * H], [-0.34, -0.86, 0.38]],
    ];
    const pick = templates[pdcs.length];
    pdcs.push(pick[0].map((v) => Number(v.toFixed(2))));
    currentRig.sockets.pdc_normals.push(pick[1]);
    renderPdcTable();
    drawKitbashBlueprint();
    scheduleKbValidation();
  });

  $("kbAddWidgetBtn")?.addEventListener("click", () => {
    if (!currentRig) return;
    const widgets = currentRig.mfd_layout.custom_widgets;
    if (widgets.length >= 16) {
      setKbToast("Maximum 16 custom MFD tiles supported.", true);
      return;
    }
    const kind = $("kbNewWidgetKind")?.value || "navball";
    const wObj = {
      id: `wgt_${kind}_${widgets.length + 1}`,
      kind,
      cols: kind === "navball" || kind === "annunciator" ? 4 : 6,
    };
    if (kind === "switches") wObj.bindings = ["cut", "designate", "pdc_burst", "chaff"];
    widgets.push(wObj);
    renderMfdWidgetsTable();
    scheduleKbValidation();
  });

  $("kbClearWidgetsBtn")?.addEventListener("click", () => {
    if (!currentRig) return;
    currentRig.mfd_layout.custom_widgets = [];
    renderMfdWidgetsTable();
    scheduleKbValidation();
  });

  $("kbSyncHullDimsBtn")?.addEventListener("click", syncDimensionsFromSelectedHull);
  $("kbApplyHullBtn")?.addEventListener("click", applyKitbashToSelectedHull);

  // Right-column actions
  $("kbSaveBtn")?.addEventListener("click", saveCurrentKitbash);
  $("kbDeleteBtn")?.addEventListener("click", deleteCurrentKitbash);
  $("kbResetPresetBtn")?.addEventListener("click", () => loadKbPreset(currentPresetKind || "valkyrie_interceptor_rig"));
  $("kbExportJsonBtn")?.addEventListener("click", () => {
    syncFormIntoCurrentRig();
    if (currentRig && bridge()) bridge().openJsonModal(currentRig);
  });

  wireCanvasDragging();
}

window.__ssv3KitbashStudio = {
  async onActivated() {
    const cat = bridge()?.getCatalogue();
    if (cat) populateKitbashSelectors(cat);
    if (!currentRig) {
      await loadKbPreset("valkyrie_interceptor_rig");
    } else {
      drawKitbashBlueprint();
    }
  },
  onCatalogueUpdated(cat) {
    populateKitbashSelectors(cat);
  },
};

wireKitbashEvents();
const initHashCs07 = new URLSearchParams(window.location.hash ? window.location.hash.slice(1) : "");
const initQueryCs07 = new URLSearchParams(window.location.search);
if ((initHashCs07.get("suite") || initQueryCs07.get("suite")) === "cs07") {
  setTimeout(() => $("suiteTabCs07")?.click(), 80);
}
