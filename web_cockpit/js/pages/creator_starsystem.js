// Spaceship Sim V3 — CS-06 Star System & Celestial Catalogue Builder (/creator#suite=cs06 · ADR-101)
// Zero-build ES module talking to /api/v2/creator/catalogues/* with interactive 2D Keplerian orbit canvas.
import { setSafeMarkup } from "../safe_dom.js";

const $ = (id) => document.getElementById(id);
const bridge = () => window.__ssv3CreatorBridge;

const STOCK_IDS = new Set(["sol", "ceres", "pu-sol-system-v1", "pu-sol-ceres-v1", "stock_sol", "stock_ceres"]);
const BODY_KIND_COLORS = {
  STAR: "#ffd56b",
  PLANET: "#7ce8ff",
  DWARF_PLANET: "#ffb275",
  MOON: "#62f5a8",
  ASTEROID: "#b0bec5",
};

const BODY_PHYSICAL_PRESETS = {
  g_type_star: { kind: "STAR", gm_m3_s2: 1.3271244e20, radius_m: 695_700_000 },
  k_dwarf_star: { kind: "STAR", gm_m3_s2: 1.039e20, radius_m: 551_700_000 },
  terrestrial: { kind: "PLANET", gm_m3_s2: 3.9860044e14, radius_m: 6_378_137 },
  super_earth: { kind: "PLANET", gm_m3_s2: 6.12e14, radius_m: 7_450_000 },
  gas_giant: { kind: "PLANET", gm_m3_s2: 1.2668653e17, radius_m: 69_911_000 },
  dwarf_planet: { kind: "DWARF_PLANET", gm_m3_s2: 6.26325e10, radius_m: 473_000 },
  large_moon: { kind: "MOON", gm_m3_s2: 4.9028e12, radius_m: 1_737_400 },
  ice_moon: { kind: "MOON", gm_m3_s2: 3.2027e12, radius_m: 1_560_800 },
  asteroid: { kind: "ASTEROID", gm_m3_s2: 1.728e10, radius_m: 262_700 },
};

let currentCat = null;
let lastMetrics = null;
let lastMatrix = null;
let activeStarTab = "bodies";
let selectedEntity = { type: "body", id: "" };
let currentPresetKind = "tau_ceti_frontier";
let validateTimer = null;

// 2D Orbit Canvas camera & drag state (Pointer Events + Wheel, zero volatile APIs)
const cam = {
  focusBodyId: "",
  zoom: 1.0,
  panX: 0,
  panY: 0,
  draggingMode: null, // "pan" | "handle" | null
  dragPointerId: null,
  lastClientX: 0,
  lastClientY: 0,
  baseExtentM: 1e11,
  screenHandles: [],
};

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function deepClone(obj) {
  return JSON.parse(JSON.stringify(obj));
}

function setStarToast(msg, isError = false) {
  const el = $("starStatusToast");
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

function fmtDistance(m) {
  const v = Math.abs(Number(m || 0));
  if (v >= 1.495978707e10) return `${(v / 1.495978707e11).toFixed(3)} AU`;
  if (v >= 1e9) return `${(v / 1e6).toFixed(1)} Mm`;
  if (v >= 1e4) return `${(v / 1e3).toFixed(1)} km`;
  return `${Math.round(v)} m`;
}

function fmtDv(mps) {
  const v = Number(mps || 0);
  if (v >= 10000) return `${(v / 1000).toFixed(1)} km/s`;
  return `${Math.round(v)} m/s`;
}

function fmtHours(hours) {
  const h = Number(hours || 0);
  if (h >= 48) return `${(h / 24).toFixed(1)} d`;
  if (h >= 1) return `${h.toFixed(1)} h`;
  return `${Math.max(1, Math.round(h * 60))} min`;
}

function rootStarOf(cat) {
  if (!cat || !Array.isArray(cat.bodies)) return null;
  return cat.bodies.find((b) => !b.parent_id) || cat.bodies[0] || null;
}

function findBody(bid) {
  if (!currentCat || !Array.isArray(currentCat.bodies)) return null;
  return currentCat.bodies.find((b) => b.body_id === bid) || null;
}

function findStation(sid) {
  if (!currentCat || !Array.isArray(currentCat.stations)) return null;
  return currentCat.stations.find((s) => s.station_id === sid) || null;
}

function computeLocalHillRadiusM(body) {
  if (!body || !body.parent_id || !body.elements) return Infinity;
  const parent = findBody(body.parent_id);
  if (!parent || !(parent.gm_m3_s2 > 0) || !(body.gm_m3_s2 > 0)) return Infinity;
  const rp = Number(body.elements.a_m || 0) * (1 - Number(body.elements.e || 0));
  return rp * Math.cbrt(Number(body.gm_m3_s2) / (3 * Number(parent.gm_m3_s2)));
}

// --- Kepler 2D Projection from (a_m, e, i_deg, raan_deg, argp_deg, m0_deg) ---

function solveEccentricAnomaly(M, e) {
  let E = M;
  for (let iter = 0; iter < 10; iter++) {
    const f = E - e * Math.sin(E) - M;
    const fp = 1 - e * Math.cos(E);
    E -= f / Math.max(1e-8, fp);
  }
  return E;
}

function keplerPoint3D(el, meanAnomalyRad = null) {
  const a = Math.max(1, Number(el?.a_m || 1e7));
  const e = Math.min(0.95, Math.max(0, Number(el?.e || 0)));
  const i = ((Number(el?.i_deg || 0) * Math.PI) / 180);
  const raan = ((Number(el?.raan_deg || 0) * Math.PI) / 180);
  const argp = ((Number(el?.argp_deg || 0) * Math.PI) / 180);
  const M = meanAnomalyRad !== null ? meanAnomalyRad : ((Number(el?.m0_deg || 0) * Math.PI) / 180);

  const E = solveEccentricAnomaly(M, e);
  const xOrb = a * (Math.cos(E) - e);
  const yOrb = a * Math.sqrt(Math.max(0, 1 - e * e)) * Math.sin(E);

  const cosO = Math.cos(raan);
  const sinO = Math.sin(raan);
  const cosW = Math.cos(argp);
  const sinW = Math.sin(argp);
  const cosI = Math.cos(i);

  const px = cosO * cosW - sinO * sinW * cosI;
  const py = sinO * cosW + cosO * sinW * cosI;
  const qx = -cosO * sinW - sinO * cosW * cosI;
  const qy = -sinO * sinW + cosO * cosW * cosI;

  return {
    x: px * xOrb + qx * yOrb,
    y: py * xOrb + qy * yOrb,
  };
}

function activeFocusParent() {
  if (!currentCat) return null;
  const root = rootStarOf(currentCat);
  if (!cam.focusBodyId || !findBody(cam.focusBodyId)) {
    cam.focusBodyId = root ? root.body_id : "";
  }
  return findBody(cam.focusBodyId) || root;
}

function computeDefaultExtentM(focusBody) {
  if (!currentCat || !focusBody) return 1e11;
  let maxR = Number(focusBody.radius_m || 1e6) * 4.0;
  for (const b of currentCat.bodies || []) {
    if (b.parent_id === focusBody.body_id && b.elements) {
      maxR = Math.max(maxR, Number(b.elements.a_m || 0) * (1 + Number(b.elements.e || 0)));
    }
  }
  for (const st of currentCat.stations || []) {
    if (st.parent_body_id === focusBody.body_id && st.elements) {
      maxR = Math.max(maxR, Number(st.elements.a_m || 0) * (1 + Number(st.elements.e || 0)));
    }
  }
  return Math.max(1e5, maxR * 1.24);
}

// Non-linear radial compression option when star view spans > 15x dynamic range so inner & outer orbits remain clickable
function mapWorldToPixels(wx, wy, cx, cy, halfPx, extentM) {
  const scale = (halfPx * cam.zoom) / Math.max(1, extentM);
  return {
    sx: cx + cam.panX + wx * scale,
    sy: cy + cam.panY - wy * scale,
    scale,
  };
}

function mapPixelsToWorld(sx, sy, cx, cy, halfPx, extentM) {
  const scale = (halfPx * cam.zoom) / Math.max(1, extentM);
  return {
    wx: (sx - cx - cam.panX) / Math.max(1e-18, scale),
    wy: -(sy - cy - cam.panY) / Math.max(1e-18, scale),
  };
}

function drawOrbitCanvas() {
  const canvas = $("starOrbitCanvas");
  if (!canvas || !currentCat) return;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;

  const W = canvas.width;
  const H = canvas.height;
  const cx = W * 0.5;
  const cy = H * 0.5;
  const halfPx = Math.min(W, H) * 0.45;

  ctx.clearRect(0, 0, W, H);
  ctx.fillStyle = "#030711";
  ctx.fillRect(0, 0, W, H);

  const focusBody = activeFocusParent();
  if (!focusBody) return;
  const extentM = computeDefaultExtentM(focusBody);
  cam.baseExtentM = extentM;

  // Background polar grid rings
  const centerPt = mapWorldToPixels(0, 0, cx, cy, halfPx, extentM);
  ctx.strokeStyle = "rgba(124, 232, 255, 0.08)";
  ctx.lineWidth = 1;
  for (const frac of [0.25, 0.5, 0.75, 1.0]) {
    const rPx = frac * halfPx * cam.zoom;
    if (rPx > 8 && rPx < W * 3) {
      ctx.beginPath();
      ctx.arc(centerPt.sx, centerPt.sy, rPx, 0, Math.PI * 2);
      ctx.stroke();
    }
  }
  ctx.beginPath();
  ctx.moveTo(0, centerPt.sy);
  ctx.lineTo(W, centerPt.sy);
  ctx.moveTo(centerPt.sx, 0);
  ctx.lineTo(centerPt.sx, H);
  ctx.stroke();

  // 1.05 * R_parent surface clearance hazard shell
  const minRpM = 1.05 * Number(focusBody.radius_m || 0);
  const minRpPx = minRpM * centerPt.scale;
  if (minRpPx >= 4) {
    ctx.save();
    ctx.strokeStyle = "rgba(255, 92, 92, 0.75)";
    ctx.setLineDash([4, 4]);
    ctx.lineWidth = 1.4;
    ctx.beginPath();
    ctx.arc(centerPt.sx, centerPt.sy, minRpPx, 0, Math.PI * 2);
    ctx.stroke();
    ctx.restore();
  }

  // 0.45 * R_Hill tidal stability ring when viewing a non-root body's SOI
  if (focusBody.parent_id) {
    const rHillM = computeLocalHillRadiusM(focusBody);
    if (Number.isFinite(rHillM)) {
      const limPx = 0.45 * rHillM * centerPt.scale;
      if (limPx >= 12 && limPx <= W * 3.5) {
        ctx.save();
        ctx.strokeStyle = "rgba(255, 178, 117, 0.65)";
        ctx.setLineDash([6, 4]);
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.arc(centerPt.sx, centerPt.sy, limPx, 0, Math.PI * 2);
        ctx.stroke();
        ctx.fillStyle = "rgba(255, 178, 117, 0.85)";
        ctx.font = "10px monospace";
        ctx.fillText(`0.45 R_Hill (${fmtDistance(0.45 * rHillM)})`, centerPt.sx + 8, Math.max(14, centerPt.sy - limPx + 12));
        ctx.restore();
      }
    }
  }

  // Draw central focus body
  const bodyPxR = Math.max(focusBody.kind === "STAR" ? 9 : 6, Math.min(48, Number(focusBody.radius_m || 0) * centerPt.scale));
  ctx.fillStyle = BODY_KIND_COLORS[focusBody.kind] || "#7ce8ff";
  ctx.beginPath();
  ctx.arc(centerPt.sx, centerPt.sy, bodyPxR, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillStyle = "#dce8f8";
  ctx.font = "bold 11px monospace";
  ctx.fillText(focusBody.name || focusBody.body_id, centerPt.sx + bodyPxR + 5, centerPt.sy + 4);

  cam.screenHandles = [];

  // Helper to draw an orbital ellipse + draggable entity node
  const drawOrbitingItem = (entityType, entityId, label, color, elements, parentPosWorld = { x: 0, y: 0 }, isSubSatellite = false) => {
    if (!elements) return null;
    const isSelected = selectedEntity.type === entityType && selectedEntity.id === entityId;
    ctx.save();
    ctx.strokeStyle = isSelected ? "#ffb275" : color;
    ctx.globalAlpha = isSelected ? 0.96 : (isSubSatellite ? 0.45 : 0.62);
    ctx.lineWidth = isSelected ? 2.1 : 1.2;
    ctx.beginPath();
    const steps = isSubSatellite ? 40 : 72;
    for (let s = 0; s <= steps; s++) {
      const mRad = (s / steps) * Math.PI * 2;
      const p3 = keplerPoint3D(elements, mRad);
      const sp = mapWorldToPixels(parentPosWorld.x + p3.x, parentPosWorld.y + p3.y, cx, cy, halfPx, extentM);
      if (s === 0) ctx.moveTo(sp.sx, sp.sy);
      else ctx.lineTo(sp.sx, sp.sy);
    }
    ctx.stroke();
    ctx.restore();

    const cur3 = keplerPoint3D(elements, null);
    const wx = parentPosWorld.x + cur3.x;
    const wy = parentPosWorld.y + cur3.y;
    const pt = mapWorldToPixels(wx, wy, cx, cy, halfPx, extentM);

    if (entityType === "station") {
      const sz = isSelected ? 6 : 4.5;
      ctx.save();
      ctx.translate(pt.sx, pt.sy);
      ctx.rotate(Math.PI / 4);
      ctx.fillStyle = isSelected ? "#ffb275" : "#62f5a8";
      ctx.fillRect(-sz, -sz, sz * 2, sz * 2);
      ctx.strokeStyle = "#030711";
      ctx.lineWidth = 1;
      ctx.strokeRect(-sz, -sz, sz * 2, sz * 2);
      ctx.restore();
    } else {
      const rDot = isSelected ? 6.5 : 5;
      ctx.fillStyle = isSelected ? "#ffb275" : color;
      ctx.beginPath();
      ctx.arc(pt.sx, pt.sy, rDot, 0, Math.PI * 2);
      ctx.fill();
      if (isSelected) {
        ctx.strokeStyle = "#ffffff";
        ctx.lineWidth = 1.5;
        ctx.stroke();
      }
    }

    ctx.fillStyle = isSelected ? "#ffb275" : "#cfe3fa";
    ctx.font = isSelected ? "bold 11px monospace" : "10px monospace";
    ctx.fillText(label, pt.sx + 8, pt.sy - 6);

    cam.screenHandles.push({
      type: entityType,
      id: entityId,
      sx: pt.sx,
      sy: pt.sy,
      parentWx: parentPosWorld.x,
      parentWy: parentPosWorld.y,
      draggable: !isSubSatellite,
    });
    return { wx, wy };
  };

  // Draw direct child bodies of focusBody (and stations/moons around them in overview!)
  for (const b of currentCat.bodies || []) {
    if (b.parent_id !== focusBody.body_id || !b.elements) continue;
    const col = BODY_KIND_COLORS[b.kind] || "#7ce8ff";
    const bPos = drawOrbitingItem("body", b.body_id, b.name || b.body_id, col, b.elements, { x: 0, y: 0 }, false);
    if (bPos) {
      // Count stations orbiting this child body so overview shows where hubs live
      const childStations = (currentCat.stations || []).filter((s) => s.parent_body_id === b.body_id);
      if (childStations.length > 0) {
        const sp = mapWorldToPixels(bPos.wx, bPos.wy, cx, cy, halfPx, extentM);
        ctx.fillStyle = "#62f5a8";
        ctx.font = "9px monospace";
        ctx.fillText(`[${childStations.length} stn]`, sp.sx + 8, sp.sy + 12);
      }
    }
  }

  // Draw stations directly orbiting focusBody
  for (const st of currentCat.stations || []) {
    if (st.parent_body_id !== focusBody.body_id || !st.elements) continue;
    drawOrbitingItem("station", st.station_id, st.name || st.station_id, "#62f5a8", st.elements, { x: 0, y: 0 }, false);
  }

  // HUD legend overlay in top-left of canvas
  ctx.fillStyle = "rgba(3, 7, 17, 0.78)";
  ctx.fillRect(8, 8, 286, 42);
  ctx.strokeStyle = "rgba(124, 232, 255, 0.28)";
  ctx.strokeRect(8, 8, 286, 42);
  ctx.fillStyle = "#7ce8ff";
  ctx.font = "bold 11px monospace";
  ctx.fillText(`FOCUS SOI: ${(focusBody.name || focusBody.body_id).toUpperCase()} (${focusBody.kind})`, 14, 24);
  ctx.fillStyle = "#9ab6d1";
  ctx.font = "10px monospace";
  ctx.fillText(`Scale ±${fmtDistance(extentM / cam.zoom)} · Drag node to tune (a, M0)`, 14, 40);
}

// --- Sub-tabs & Selectors ---

function switchStarSubTab(tabKey) {
  activeStarTab = tabKey;
  const map = {
    bodies: "starPaneBodies",
    stations: "starPaneStations",
    matrix: "starPaneMatrix",
    deploy: "starPaneDeploy",
  };
  document.querySelectorAll("#starSystemMain .sub-tab").forEach((btn) => {
    const active = btn.dataset.starTab === tabKey;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", active ? "true" : "false");
  });
  for (const [k, paneId] of Object.entries(map)) {
    $(paneId)?.classList.toggle("hidden", k !== tabKey);
  }
  if (tabKey === "deploy") {
    renderDeploySnippets();
  }
}

function populateCatalogueDropdown(catSummary) {
  const sel = $("starCatSelect");
  if (!sel) return;
  const mapObj = catSummary?.catalogues || {};
  const prev = sel.value;
  sel.replaceChildren();
  const ids = Object.keys(mapObj).sort((a, b) => {
    const sa = Boolean(mapObj[a]?.is_stock);
    const sb = Boolean(mapObj[b]?.is_stock);
    if (sa !== sb) return sa ? 1 : -1;
    return a.localeCompare(b);
  });
  for (const cid of ids) {
    const doc = mapObj[cid];
    const opt = document.createElement("option");
    opt.value = cid;
    const tag = doc?.is_stock ? "STOCK" : "CUSTOM";
    const cnt = `${doc?.body_count ?? "?"}B/${doc?.station_count ?? "?"}S`;
    opt.textContent = `[${tag} · ${cnt}] ${doc?.title || cid} (${cid})`;
    sel.appendChild(opt);
  }
  if (prev && mapObj[prev]) {
    sel.value = prev;
  }
}

function refreshFocusAndStarterSelects() {
  if (!currentCat) return;
  const focusSel = $("starCanvasFocusSelect");
  if (focusSel) {
    const prev = cam.focusBodyId || focusSel.value;
    focusSel.replaceChildren();
    for (const b of currentCat.bodies || []) {
      const stCnt = (currentCat.stations || []).filter((s) => s.parent_body_id === b.body_id).length;
      const chCnt = (currentCat.bodies || []).filter((c) => c.parent_id === b.body_id).length;
      const opt = document.createElement("option");
      opt.value = b.body_id;
      const tag = !b.parent_id ? "ROOT STAR" : b.kind;
      opt.textContent = `${b.name || b.body_id} [${tag} · ${chCnt} child / ${stCnt} stn]`;
      focusSel.appendChild(opt);
    }
    const root = rootStarOf(currentCat);
    cam.focusBodyId = findBody(prev) ? prev : (root ? root.body_id : "");
    if (cam.focusBodyId) focusSel.value = cam.focusBodyId;
  }

  const startSel = $("starStarterStation");
  if (startSel) {
    const prevS = currentCat.starter_station_id || startSel.value;
    startSel.replaceChildren();
    for (const st of currentCat.stations || []) {
      const opt = document.createElement("option");
      opt.value = st.station_id;
      opt.textContent = `${st.name || st.station_id} (${st.station_id} @ ${st.parent_body_id})`;
      startSel.appendChild(opt);
    }
    if (prevS && findStation(prevS)) {
      startSel.value = prevS;
      currentCat.starter_station_id = prevS;
    } else if (currentCat.stations?.length) {
      startSel.value = currentCat.stations[0].station_id;
      currentCat.starter_station_id = startSel.value;
    }
  }
}

// --- Pane 1: Celestial Bodies ---

function renderBodiesPane() {
  if (!currentCat) return;
  const sel = $("starBodySelect");
  if (sel) {
    sel.replaceChildren();
    for (const b of currentCat.bodies || []) {
      const opt = document.createElement("option");
      opt.value = b.body_id;
      opt.textContent = `[${b.kind}] ${b.name || b.body_id} (${b.body_id})`;
      sel.appendChild(opt);
    }
    if (selectedEntity.type !== "body" || !findBody(selectedEntity.id)) {
      const firstChild = (currentCat.bodies || []).find((b) => Boolean(b.parent_id)) || currentCat.bodies?.[0];
      if (firstChild) {
        selectedEntity = { type: "body", id: firstChild.body_id };
      }
    }
    if (findBody(selectedEntity.id)) sel.value = selectedEntity.id;
  }

  populateBodyForm(findBody(selectedEntity.type === "body" ? selectedEntity.id : ($("starBodySelect")?.value || "")));
  renderBodiesTable();
}

function populateBodyForm(b) {
  if (!b || !currentCat) return;
  $("starBodyId").value = b.body_id || "";
  $("starBodyName").value = b.name || "";
  $("starBodyKind").value = b.kind || "PLANET";
  $("starBodyRegion").value = b.region_id || "";
  $("starBodyGm").value = Number(b.gm_m3_s2 || 1e12);
  $("starBodyRadius").value = Number(b.radius_m || 1e6);

  const pSel = $("starBodyParent");
  if (pSel) {
    pSel.replaceChildren();
    const noneOpt = document.createElement("option");
    noneOpt.value = "";
    noneOpt.textContent = "(None — Root Star)";
    pSel.appendChild(noneOpt);
    for (const cand of currentCat.bodies || []) {
      if (cand.body_id === b.body_id) continue;
      const opt = document.createElement("option");
      opt.value = cand.body_id;
      opt.textContent = `${cand.name || cand.body_id} (${cand.body_id})`;
      pSel.appendChild(opt);
    }
    pSel.value = b.parent_id || "";
  }

  const isRoot = !b.parent_id;
  $("starBodyElementsBox")?.classList.toggle("hidden", isRoot);
  if (!isRoot) {
    if (!b.elements) {
      const par = findBody(b.parent_id);
      b.elements = {
        a_m: Math.max(1e7, Number(par?.radius_m || 1e6) * 8),
        e: 0.01,
        i_deg: 0.5,
        raan_deg: 0.0,
        argp_deg: 0.0,
        m0_deg: 0.0,
      };
    }
    $("starBodyA").value = Math.round(Number(b.elements.a_m || 1e7));
    const eVal = Number(b.elements.e || 0);
    $("starBodyE").value = eVal.toFixed(4);
    $("starBodyERange").value = eVal;
    syncRangeSliderCss($("starBodyERange"), `e = ${eVal.toFixed(4)}`);
    $("starBodyI").value = Number(b.elements.i_deg || 0).toFixed(2);
    $("starBodyRaan").value = Number(b.elements.raan_deg || 0).toFixed(2);
    $("starBodyArgp").value = Number(b.elements.argp_deg || 0).toFixed(2);
    const m0Val = ((Number(b.elements.m0_deg || 0) % 360) + 360) % 360;
    $("starBodyM0").value = m0Val.toFixed(2);
    $("starBodyM0Range").value = m0Val;
    syncRangeSliderCss($("starBodyM0Range"), `${m0Val.toFixed(1)} deg`);
  }
}

function renderBodiesTable() {
  const tbody = $("starBodiesTbody");
  if (!tbody || !currentCat) return;
  tbody.replaceChildren();
  for (const b of currentCat.bodies || []) {
    const bm = lastMetrics?.bodies?.[b.body_id] || null;
    const tr = document.createElement("tr");
    const isSel = selectedEntity.type === "body" && selectedEntity.id === b.body_id;
    if (isSel) tr.style.background = "rgba(255, 178, 117, 0.12)";
    const aTxt = b.parent_id && b.elements ? fmtDistance(b.elements.a_m) : "ROOT (0 m)";
    const hillTxt = bm?.hill_fraction != null
      ? `${(bm.hill_fraction * 100).toFixed(1)}% R_Hill`
      : (bm?.hill_radius_m ? `SOI ${fmtDistance(bm.hill_radius_m)}` : "STAR");
    setSafeMarkup(tr, `
      <th scope="row">${escapeHtml(b.name || b.body_id)}<div class="cell-sub">${escapeHtml(b.body_id)} · ${escapeHtml(b.kind)}</div></th>
      <td>${escapeHtml(b.parent_id || "—")}</td>
      <td>${escapeHtml(aTxt)}<span class="stock-ref">R=${fmtDistance(b.radius_m)}</span></td>
      <td>${escapeHtml(hillTxt)}</td>
      <td><button type="button" class="btn teal" style="padding:3px 7px;font-size:10px;" data-pick-body="${escapeHtml(b.body_id)}">FOCUS</button></td>
    `);
    tbody.appendChild(tr);
  }
  tbody.querySelectorAll("[data-pick-body]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const bid = btn.dataset.pickBody;
      selectedEntity = { type: "body", id: bid };
      if ($("starBodySelect")) $("starBodySelect").value = bid;
      populateBodyForm(findBody(bid));
      const b = findBody(bid);
      if (b) {
        const hasOwnChildren = (currentCat.bodies || []).some((c) => c.parent_id === bid) ||
          (currentCat.stations || []).some((s) => s.parent_body_id === bid);
        cam.focusBodyId = hasOwnChildren ? bid : (b.parent_id || bid);
        cam.panX = 0;
        cam.panY = 0;
        cam.zoom = 1.0;
        if ($("starCanvasFocusSelect")) $("starCanvasFocusSelect").value = cam.focusBodyId;
      }
      renderBodiesTable();
      drawOrbitCanvas();
    });
  });
}

// --- Pane 2: Orbital Stations & Docking Berths ---

function renderStationsPane() {
  if (!currentCat) return;
  const sel = $("starStationSelect");
  const pSel = $("starStationParent");
  if (pSel) {
    pSel.replaceChildren();
    for (const b of currentCat.bodies || []) {
      const opt = document.createElement("option");
      opt.value = b.body_id;
      opt.textContent = `${b.name || b.body_id} (${b.body_id} · R=${fmtDistance(b.radius_m)})`;
      pSel.appendChild(opt);
    }
  }
  if (sel) {
    const prev = (selectedEntity.type === "station" && findStation(selectedEntity.id))
      ? selectedEntity.id
      : sel.value;
    sel.replaceChildren();
    for (const st of currentCat.stations || []) {
      const opt = document.createElement("option");
      opt.value = st.station_id;
      opt.textContent = `[${st.archetype || "HUB"}] ${st.name || st.station_id} (${st.station_id} @ ${st.parent_body_id})`;
      sel.appendChild(opt);
    }
    const targetId = findStation(prev) ? prev : (currentCat.stations?.[0]?.station_id || "");
    if (targetId) sel.value = targetId;
    populateStationForm(findStation(targetId));
  }
}

function populateStationForm(st) {
  if (!st || !currentCat) return;
  $("starStationId").value = st.station_id || "";
  $("starStationName").value = st.name || "";
  if ($("starStationParent")) $("starStationParent").value = st.parent_body_id || "";
  $("starStationRegion").value = st.region_id || "";
  $("starStationArchetype").value = st.archetype || "COMMERCIAL_HUB";
  $("starStationFaction").value = st.faction || "INDEPENDENT";

  const el = st.elements || { a_m: 1e7, e: 0.001, i_deg: 0, raan_deg: 0, argp_deg: 0, m0_deg: 0 };
  st.elements = el;
  $("starStationA").value = Math.round(Number(el.a_m || 1e7));
  $("starStationE").value = Number(el.e || 0).toFixed(4);
  $("starStationI").value = Number(el.i_deg || 0).toFixed(2);
  $("starStationRaan").value = Number(el.raan_deg || 0).toFixed(2);
  $("starStationArgp").value = Number(el.argp_deg || 0).toFixed(2);
  $("starStationM0").value = Number(el.m0_deg || 0).toFixed(2);

  renderBerthsTable(st);
}

function renderBerthsTable(st) {
  const tbody = $("starBerthsTbody");
  if (!tbody || !st) return;
  tbody.replaceChildren();
  const ports = Array.isArray(st.ports) ? st.ports : [];
  ports.forEach((p, idx) => {
    const off = Array.isArray(p.offset_m) ? p.offset_m : [140, 0, 0];
    const tr = document.createElement("tr");
    setSafeMarkup(tr, `
      <th scope="row"><input type="text" class="attr-num" data-berth-idx="${idx}" data-berth-field="berth_id" value="${escapeHtml(p.berth_id || `berth_${idx + 1}`)}" aria-label="Berth ID"></th>
      <td>
        <div style="display:flex;gap:4px;flex-wrap:wrap;">
          <input type="number" class="attr-num compact" step="5" data-berth-idx="${idx}" data-berth-field="ox" value="${Number(off[0] || 0)}" aria-label="Offset X (m)">
          <input type="number" class="attr-num compact" step="5" data-berth-idx="${idx}" data-berth-field="oy" value="${Number(off[1] || 0)}" aria-label="Offset Y (m)">
          <input type="number" class="attr-num compact" step="5" data-berth-idx="${idx}" data-berth-field="oz" value="${Number(off[2] || 0)}" aria-label="Offset Z (m)">
        </div>
      </td>
      <td><input type="number" class="attr-num compact" min="8" max="120" step="1" data-berth-idx="${idx}" data-berth-field="capture_radius_m" value="${Number(p.capture_radius_m ?? 25)}" aria-label="Capture Radius (m)"></td>
      <td><input type="number" class="attr-num compact" min="0.2" max="10" step="0.1" data-berth-idx="${idx}" data-berth-field="max_rel_speed_mps" value="${Number(p.max_rel_speed_mps ?? 1.5)}" aria-label="Max Dock Speed (m/s)"></td>
      <td><button type="button" class="btn danger" style="padding:3px 7px;font-size:10px;" data-del-berth="${idx}" ${ports.length <= 1 ? "disabled" : ""}>DEL</button></td>
    `);
    tbody.appendChild(tr);
  });

  tbody.querySelectorAll("[data-berth-idx]").forEach((inp) => {
    inp.addEventListener("input", () => {
      const i = Number(inp.dataset.berthIdx);
      const fld = inp.dataset.berthField;
      const port = st.ports?.[i];
      if (!port) return;
      if (!Array.isArray(port.offset_m)) port.offset_m = [140, 0, 0];
      if (fld === "berth_id") port.berth_id = inp.value.trim().toLowerCase();
      else if (fld === "ox") port.offset_m[0] = Number(inp.value || 0);
      else if (fld === "oy") port.offset_m[1] = Number(inp.value || 0);
      else if (fld === "oz") port.offset_m[2] = Number(inp.value || 0);
      else if (fld === "capture_radius_m") port.capture_radius_m = Number(inp.value || 25);
      else if (fld === "max_rel_speed_mps") port.max_rel_speed_mps = Number(inp.value || 1.5);
      scheduleStarValidation();
    });
  });

  tbody.querySelectorAll("[data-del-berth]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const i = Number(btn.dataset.delBerth);
      if (st.ports.length <= 1) return;
      st.ports.splice(i, 1);
      renderBerthsTable(st);
      scheduleStarValidation();
    });
  });
}

// --- Pane 3: Δv & Transfer Matrix ---

function renderTransferMatrixTable(matrix) {
  const tbody = $("starTransferTbody");
  if (!tbody) return;
  tbody.replaceChildren();
  const legs = matrix?.legs || [];
  if (legs.length === 0) {
    const tr = document.createElement("tr");
    setSafeMarkup(tr, `<th scope="row" colspan="5" style="color:var(--muted);">Author at least 2 public stations to compute the NTR &amp; Longburn Δv reachability matrix.</th>`);
    tbody.appendChild(tr);
    return;
  }
  for (const leg of legs) {
    const tr = document.createElement("tr");
    const ntrBadge = leg.ntr_reachable
      ? `<span class="tier-badge tier-allied">DIRECT</span>`
      : `<span class="tier-badge tier-rival">REFUEL HOP</span>`;
    const epBadge = leg.epstein_reachable
      ? `<span class="tier-badge tier-allied">DIRECT</span>`
      : `<span class="tier-badge tier-hostile">UNREACHABLE</span>`;
    setSafeMarkup(tr, `
      <th scope="row">${escapeHtml(leg.source_station_id)} → ${escapeHtml(leg.dest_station_id)}</th>
      <td>${escapeHtml(leg.regime)}</td>
      <td>${escapeHtml(fmtDv(leg.ntr_dv_mps))} · ${escapeHtml(fmtHours(leg.ntr_tof_hours))} ${ntrBadge}<span class="stock-ref">${Math.round(leg.ntr_fuel_kg)} kg fuel</span></td>
      <td>${escapeHtml(fmtDv(leg.epstein_dv_mps))} · ${escapeHtml(fmtHours(leg.epstein_tof_hours))} ${epBadge}<span class="stock-ref">${Math.round(leg.epstein_fuel_kg)} kg fuel</span></td>
    `);
    tbody.appendChild(tr);
  }
}

// --- Pane 4: Deploy to Persistent Universe ---

function renderDeploySnippets() {
  const cid = ($("starCatId")?.value || currentCat?.catalogue_id || "custom_tau_ceti_01").trim().toLowerCase();
  const cliEl = $("starDeployCliBox");
  if (cliEl) {
    cliEl.textContent =
`# 1. Create a fresh SQLite Persistent Universe pinned to '${cid}':
python3 -m flight_lab.universe_cli create \\
  --db ~/.local/share/spaceship-sim-v3/pu/${cid}.db \\
  --catalogue ${cid} \\
  --drive epstein_torch \\
  --player-ships 3

# 2. Or 1-click quickstart detached PU server on :8770:
python3 -m flight_lab.universe_cli quickstart \\
  --catalogue ${cid} \\
  --drive epstein_torch \\
  --player-ships 3 \\
  --port 8770 --rate 4`;
  }
}

// --- Sync Form Edits & Live Astrodynamics Validation ---

function syncTopMetadataIntoCat() {
  if (!currentCat) return;
  currentCat.catalogue_id = ($("starCatId")?.value || "").trim().toLowerCase();
  currentCat.title = ($("starCatTitle")?.value || "").trim();
  currentCat.description = ($("starCatDesc")?.value || "").trim();
  if ($("starStarterStation")?.value) {
    currentCat.starter_station_id = $("starStarterStation").value;
  }
}

function applyCurrentBodyFormEdits() {
  if (!currentCat) return;
  const oldId = $("starBodySelect")?.value;
  const b = findBody(oldId);
  if (!b) return;
  const newId = ($("starBodyId")?.value || oldId).trim().toLowerCase();
  if (newId && newId !== oldId && !findBody(newId)) {
    for (const ch of currentCat.bodies || []) {
      if (ch.parent_id === oldId) ch.parent_id = newId;
    }
    for (const st of currentCat.stations || []) {
      if (st.parent_body_id === oldId) st.parent_body_id = newId;
    }
    if (cam.focusBodyId === oldId) cam.focusBodyId = newId;
    b.body_id = newId;
    selectedEntity = { type: "body", id: newId };
  }
  b.name = ($("starBodyName")?.value || b.body_id).trim();
  b.kind = $("starBodyKind")?.value || b.kind;
  const pid = $("starBodyParent")?.value || "";
  b.parent_id = pid ? pid : null;
  b.region_id = ($("starBodyRegion")?.value || "").trim().toLowerCase();
  b.gm_m3_s2 = Number($("starBodyGm")?.value || b.gm_m3_s2);
  b.radius_m = Number($("starBodyRadius")?.value || b.radius_m);

  if (!b.parent_id) {
    b.elements = null;
    $("starBodyElementsBox")?.classList.add("hidden");
  } else {
    $("starBodyElementsBox")?.classList.remove("hidden");
    b.elements = {
      a_m: Number($("starBodyA")?.value || 1e7),
      e: Number($("starBodyE")?.value || 0),
      i_deg: Number($("starBodyI")?.value || 0),
      raan_deg: Number($("starBodyRaan")?.value || 0),
      argp_deg: Number($("starBodyArgp")?.value || 0),
      m0_deg: Number($("starBodyM0")?.value || 0),
    };
  }
}

function applyCurrentStationFormEdits() {
  if (!currentCat) return;
  const oldId = $("starStationSelect")?.value;
  const st = findStation(oldId);
  if (!st) return;
  const newId = ($("starStationId")?.value || oldId).trim().toLowerCase();
  if (newId && newId !== oldId && !findStation(newId)) {
    if (currentCat.starter_station_id === oldId) currentCat.starter_station_id = newId;
    st.station_id = newId;
    selectedEntity = { type: "station", id: newId };
  }
  st.name = ($("starStationName")?.value || st.station_id).trim();
  st.parent_body_id = $("starStationParent")?.value || st.parent_body_id;
  st.region_id = ($("starStationRegion")?.value || "").trim().toLowerCase();
  st.archetype = $("starStationArchetype")?.value || "COMMERCIAL_HUB";
  st.faction = ($("starStationFaction")?.value || "INDEPENDENT").trim();
  st.elements = {
    a_m: Number($("starStationA")?.value || 1e7),
    e: Number($("starStationE")?.value || 0),
    i_deg: Number($("starStationI")?.value || 0),
    raan_deg: Number($("starStationRaan")?.value || 0),
    argp_deg: Number($("starStationArgp")?.value || 0),
    m0_deg: Number($("starStationM0")?.value || 0),
  };
}

function scheduleStarValidation() {
  syncTopMetadataIntoCat();
  drawOrbitCanvas();
  renderDeploySnippets();
  if (validateTimer) clearTimeout(validateTimer);
  validateTimer = setTimeout(() => {
    runStarValidation();
  }, 160);
}

function applyValidationResult(resData) {
  const banner = $("starCertBanner");
  const warnList = $("starWarnList");
  if (!banner || !warnList) return;

  if (!resData?.valid) {
    banner.textContent = `INVALID · ${resData?.error || "Astrodynamics validation failed"}`;
    banner.classList.add("invalid");
    setSafeMarkup(warnList, `<li>${escapeHtml(resData?.error || "Validation error")}</li>`);
    warnList.classList.remove("hidden");
    return;
  }

  lastMetrics = resData.metrics || null;
  lastMatrix = resData.transfer_matrix || null;

  banner.textContent = `CERTIFIED · KEPLERIAN & HILL-SPHERE ASTRODYNAMICS VALID (${(resData.catalogue_hash || "").slice(0, 12)})`;
  banner.classList.remove("invalid");

  const warnings = resData.warnings || [];
  if (warnings.length > 0) {
    setSafeMarkup(warnList, warnings.map((w) => `<li>${escapeHtml(w)}</li>`).join(""));
    warnList.classList.remove("hidden");
  } else {
    warnList.replaceChildren();
    warnList.classList.add("hidden");
  }

  const totalBerths = (currentCat?.stations || []).reduce((acc, s) => acc + (s.ports?.length || 0), 0);
  if ($("starMetricBodies")) $("starMetricBodies").textContent = `${lastMetrics?.body_count ?? 0} BODIES`;
  if ($("starMetricStations")) $("starMetricStations").textContent = `${lastMetrics?.station_count ?? 0} STATIONS`;
  if ($("starMetricBerths")) $("starMetricBerths").textContent = `${totalBerths} COLLARS`;
  if ($("starMetricNtr")) {
    $("starMetricNtr").textContent = `${lastMetrics?.ntr_reachable_pairs ?? 0} / ${lastMetrics?.total_station_pairs ?? 0}`;
  }
  if ($("starMetricEpstein")) {
    const okEp = Boolean(lastMetrics?.epstein_full_connectivity);
    $("starMetricEpstein").textContent = `${lastMetrics?.epstein_reachable_pairs ?? 0} / ${lastMetrics?.total_station_pairs ?? 0}`;
    $("starMetricEpstein").className = `metric-val ${okEp ? "ok" : "danger"}`;
  }
  if ($("starMetricHash")) {
    $("starMetricHash").textContent = (resData.catalogue_hash || "--").slice(0, 12);
  }

  renderBodiesTable();
  renderTransferMatrixTable(lastMatrix);
}

async function runStarValidation() {
  if (!currentCat || !bridge()) return null;
  syncTopMetadataIntoCat();
  const res = await bridge().apiCall("POST", "/api/v2/creator/catalogues/validate", {
    catalogue: currentCat,
    verify_live_planner: false,
  });
  if (res.ok) {
    applyValidationResult(res.data);
  }
  return res.data;
}

function loadCatalogueObjectIntoUi(catObj, metrics = null, matrix = null, warnings = [], hash = "", forkIfStock = false) {
  currentCat = deepClone(catObj);
  if (forkIfStock && STOCK_IDS.has(String(currentCat.catalogue_id || "").toLowerCase())) {
    const base = String(currentCat.catalogue_id || "sol").replace(/[^a-z0-9_]/g, "_");
    currentCat.catalogue_id = `custom_${base}_fork`;
    currentCat.title = `${currentCat.title || base} (Custom Fork)`;
    delete currentCat.is_stock;
  }

  $("starCatId").value = currentCat.catalogue_id || "custom_tau_ceti_01";
  $("starCatTitle").value = currentCat.title || "Custom Star System";
  $("starCatDesc").value = currentCat.description || "";

  const root = rootStarOf(currentCat);
  cam.focusBodyId = root ? root.body_id : "";
  cam.zoom = 1.0;
  cam.panX = 0;
  cam.panY = 0;

  const firstChild = (currentCat.bodies || []).find((b) => Boolean(b.parent_id)) || root;
  selectedEntity = { type: "body", id: firstChild ? firstChild.body_id : "" };

  refreshFocusAndStarterSelects();
  renderBodiesPane();
  renderStationsPane();
  renderDeploySnippets();
  drawOrbitCanvas();

  if (metrics && matrix) {
    applyValidationResult({
      valid: true,
      metrics,
      transfer_matrix: matrix,
      warnings,
      catalogue_hash: hash || metrics.catalogue_hash || "",
    });
  } else {
    runStarValidation();
  }
}

async function loadStarPreset(kind) {
  if (!bridge()) return;
  currentPresetKind = kind;
  const res = await bridge().apiCall("GET", `/api/v2/creator/catalogues/preset/${encodeURIComponent(kind)}`);
  if (!res.ok || !res.data?.catalogue) {
    setStarToast(`Failed to load preset '${kind}': ${res.data?.error || res.status}`, true);
    return;
  }
  loadCatalogueObjectIntoUi(
    res.data.catalogue,
    res.data.metrics,
    res.data.transfer_matrix,
    res.data.warnings || [],
    res.data.catalogue_hash || "",
    false
  );
  setStarToast(`Loaded preset '${res.data.catalogue.title}' (${res.data.metrics?.body_count} bodies · ${res.data.metrics?.station_count} stations).`);
}

async function loadSavedOrStockCatalogue(cid) {
  if (!cid || !bridge()) return;
  const res = await bridge().apiCall("GET", `/api/v2/creator/catalogues/${encodeURIComponent(cid)}`);
  if (!res.ok || !res.data?.catalogue) {
    setStarToast(`Failed to load catalogue '${cid}': ${res.data?.error || res.status}`, true);
    return;
  }
  const isStock = STOCK_IDS.has(cid.toLowerCase()) || Boolean(res.data.catalogue.is_stock);
  loadCatalogueObjectIntoUi(
    res.data.catalogue,
    res.data.metrics,
    res.data.transfer_matrix,
    res.data.warnings || [],
    res.data.catalogue_hash || "",
    isStock
  );
  setStarToast(
    isStock
      ? `Cloned stock catalogue '${cid}' as editable '${currentCat.catalogue_id}' (stock '${cid}' stays protected).`
      : `Loaded custom catalogue '${cid}' from overlay.`
  );
}

async function saveCurrentCatalogue() {
  if (!currentCat || !bridge()) return;
  syncTopMetadataIntoCat();
  const res = await bridge().apiCall("POST", "/api/v2/creator/catalogues/save", {
    catalogue: currentCat,
  });
  if (!res.ok) {
    setStarToast(`Save failed (${res.status}): ${res.data?.error || "validation_error"}`, true);
    await runStarValidation();
    return;
  }
  await bridge().reloadCatalogue();
  populateCatalogueDropdown(bridge().getCatalogue());
  if ($("starCatSelect")) $("starCatSelect").value = res.data.item_id;
  await runStarValidation();
  setStarToast(`Saved Star System '${res.data.item_id}' to content/catalogues/${res.data.item_id}.json!`);
}

async function deleteCurrentCatalogue() {
  const cid = ($("starCatId")?.value || "").trim().toLowerCase();
  if (!cid || !bridge()) return;
  const res = await bridge().apiCall("DELETE", `/api/v2/creator/catalogues/${encodeURIComponent(cid)}`);
  if (!res.ok) {
    setStarToast(`Delete failed (${res.status}): ${res.data?.error || "cannot_delete"}`, true);
    return;
  }
  await bridge().reloadCatalogue();
  populateCatalogueDropdown(bridge().getCatalogue());
  setStarToast(`Deleted custom Star System '${cid}'.`);
}

// --- Add / Delete Bodies, Stations & Berths ---

function addNewCelestialBody() {
  if (!currentCat) return;
  const focus = activeFocusParent() || rootStarOf(currentCat);
  if (!focus) return;
  const idx = (currentCat.bodies?.length || 1) + 1;
  let bid = `body_${idx}`;
  while (findBody(bid)) bid = `${bid}_x`;
  const isOrbitingStar = !focus.parent_id;
  const kind = isOrbitingStar ? "PLANET" : "MOON";
  const siblings = (currentCat.bodies || []).filter((b) => b.parent_id === focus.body_id && b.elements);
  const maxSibA = siblings.reduce((m, s) => Math.max(m, Number(s.elements?.a_m || 0)), 0);
  let defaultA = maxSibA > 0 ? maxSibA * 1.38 : (isOrbitingStar ? 1.5e11 : Number(focus.radius_m || 1e6) * 8);
  if (!isOrbitingStar) {
    const rHill = computeLocalHillRadiusM(focus);
    if (Number.isFinite(rHill)) {
      defaultA = Math.min(defaultA, 0.30 * rHill);
    }
  }
  defaultA = Math.max(defaultA, Number(focus.radius_m || 1e6) * 2.4);

  const newBody = {
    body_id: bid,
    name: isOrbitingStar ? `New Planet ${idx}` : `New Moon ${idx}`,
    kind,
    parent_id: focus.body_id,
    gm_m3_s2: isOrbitingStar ? 3.986e14 : 3.2e12,
    radius_m: isOrbitingStar ? 6_378_000 : 1_500_000,
    spin_rate_rad_s: 0.0001,
    region_id: isOrbitingStar ? bid : (focus.region_id || focus.body_id),
    elements: {
      a_m: Math.round(defaultA),
      e: 0.015,
      i_deg: 0.5,
      raan_deg: 15.0,
      argp_deg: 30.0,
      m0_deg: (idx * 67) % 360,
    },
  };
  currentCat.bodies.push(newBody);
  selectedEntity = { type: "body", id: bid };
  refreshFocusAndStarterSelects();
  renderBodiesPane();
  renderStationsPane();
  scheduleStarValidation();
  setStarToast(`Added ${kind} '${newBody.name}' orbiting '${focus.body_id}'.`);
}

function deleteSelectedCelestialBody() {
  if (!currentCat) return;
  const bid = $("starBodySelect")?.value;
  const b = findBody(bid);
  if (!b) return;
  if (!b.parent_id) {
    setStarToast("Cannot delete the root STAR — edit its ID/name/GM instead.", true);
    return;
  }
  const hasChildBodies = (currentCat.bodies || []).some((c) => c.parent_id === bid);
  const hasStations = (currentCat.stations || []).some((s) => s.parent_body_id === bid);
  if (hasChildBodies || hasStations) {
    setStarToast(`Cannot delete '${bid}' while child moons or stations orbit it — reparent or delete them first.`, true);
    return;
  }
  currentCat.bodies = currentCat.bodies.filter((x) => x.body_id !== bid);
  const root = rootStarOf(currentCat);
  selectedEntity = { type: "body", id: root ? root.body_id : "" };
  refreshFocusAndStarterSelects();
  renderBodiesPane();
  renderStationsPane();
  scheduleStarValidation();
  setStarToast(`Deleted celestial body '${bid}'.`);
}

function addNewStation() {
  if (!currentCat) return;
  const focus = activeFocusParent();
  const nonStar = (currentCat.bodies || []).find((b) => Boolean(b.parent_id));
  const host = (focus && focus.parent_id) ? focus : (nonStar || focus);
  if (!host) return;
  const idx = (currentCat.stations?.length || 0) + 1;
  let sid = `${host.body_id}_station_${idx}`.slice(0, 44);
  while (findStation(sid)) sid = `${sid}_x`;

  const existingAroundHost = (currentCat.stations || []).filter((s) => s.parent_body_id === host.body_id);
  let aM = Math.max(Number(host.radius_m || 1e6) * (1.45 + 0.35 * existingAroundHost.length), 500_000);
  const rHill = computeLocalHillRadiusM(host);
  if (Number.isFinite(rHill)) {
    aM = Math.min(aM, 0.32 * rHill);
  }

  const newSt = {
    station_id: sid,
    name: `${host.name || host.body_id} Orbital ${idx}`,
    parent_body_id: host.body_id,
    region_id: host.region_id || host.body_id,
    archetype: existingAroundHost.length === 0 ? "WATER_HARVESTER" : "COMMERCIAL_HUB",
    faction: "INDEPENDENT",
    public_visible: true,
    elements: {
      a_m: Math.round(aM),
      e: 0.001,
      i_deg: 0.5,
      raan_deg: 0.0,
      argp_deg: 0.0,
      m0_deg: (idx * 85) % 360,
    },
    ports: [
      {
        berth_id: "berth_alpha",
        offset_m: [150.0, 0.0, 0.0],
        approach_axis_local: [1.0, 0.0, 0.0],
        capture_radius_m: 26.0,
        max_rel_speed_mps: 1.5,
      },
      {
        berth_id: "berth_bravo",
        offset_m: [-150.0, 0.0, 0.0],
        approach_axis_local: [-1.0, 0.0, 0.0],
        capture_radius_m: 26.0,
        max_rel_speed_mps: 1.5,
      },
    ],
  };
  currentCat.stations.push(newSt);
  selectedEntity = { type: "station", id: sid };
  cam.focusBodyId = host.body_id;
  refreshFocusAndStarterSelects();
  renderStationsPane();
  scheduleStarValidation();
  setStarToast(`Added station '${newSt.name}' in orbit around '${host.body_id}'.`);
}

function deleteSelectedStation() {
  if (!currentCat) return;
  if ((currentCat.stations?.length || 0) <= 1) {
    setStarToast("Catalogue requires at least 1 public orbital station.", true);
    return;
  }
  const sid = $("starStationSelect")?.value;
  if (!sid) return;
  currentCat.stations = currentCat.stations.filter((s) => s.station_id !== sid);
  if (currentCat.starter_station_id === sid && currentCat.stations.length > 0) {
    currentCat.starter_station_id = currentCat.stations[0].station_id;
  }
  selectedEntity = { type: "station", id: currentCat.stations[0]?.station_id || "" };
  refreshFocusAndStarterSelects();
  renderStationsPane();
  scheduleStarValidation();
  setStarToast(`Deleted station '${sid}'.`);
}

function addBerthCollarToSelectedStation() {
  const sid = $("starStationSelect")?.value;
  const st = findStation(sid);
  if (!st) return;
  if (!Array.isArray(st.ports)) st.ports = [];
  const n = st.ports.length + 1;
  const angle = ((n - 1) * Math.PI * 0.5);
  const distM = 150 + Math.floor((n - 1) / 4) * 90;
  const ox = Math.round(Math.cos(angle) * distM);
  const oy = Math.round(Math.sin(angle) * distM);
  st.ports.push({
    berth_id: `berth_c${n}`,
    offset_m: [ox, oy, 0],
    approach_axis_local: [Math.cos(angle), Math.sin(angle), 0],
    capture_radius_m: 25.0,
    max_rel_speed_mps: 1.5,
  });
  renderBerthsTable(st);
  scheduleStarValidation();
}

// --- Canvas Pointer & Wheel Interaction ---

function canvasCoordsFromEvent(canvas, ev) {
  const rect = canvas.getBoundingClientRect();
  const scaleX = canvas.width / Math.max(1, rect.width);
  const scaleY = canvas.height / Math.max(1, rect.height);
  return {
    sx: (ev.clientX - rect.left) * scaleX,
    sy: (ev.clientY - rect.top) * scaleY,
  };
}

function wireCanvasInteractions() {
  const canvas = $("starOrbitCanvas");
  if (!canvas) return;

  canvas.addEventListener("pointerdown", (ev) => {
    if (!currentCat) return;
    const { sx, sy } = canvasCoordsFromEvent(canvas, ev);
    let hit = null;
    let bestDist = 18;
    for (const h of cam.screenHandles) {
      const d = Math.hypot(sx - h.sx, sy - h.sy);
      if (d <= bestDist) {
        bestDist = d;
        hit = h;
      }
    }
    cam.dragPointerId = ev.pointerId;
    cam.lastClientX = sx;
    cam.lastClientY = sy;
    try {
      canvas.setPointerCapture(ev.pointerId);
    } catch (_e) {}

    if (hit) {
      selectedEntity = { type: hit.type, id: hit.id };
      if (hit.type === "body") {
        if ($("starBodySelect")) $("starBodySelect").value = hit.id;
        populateBodyForm(findBody(hit.id));
        renderBodiesTable();
        if (activeStarTab !== "bodies") switchStarSubTab("bodies");
      } else if (hit.type === "station") {
        if ($("starStationSelect")) $("starStationSelect").value = hit.id;
        populateStationForm(findStation(hit.id));
        if (activeStarTab !== "stations") switchStarSubTab("stations");
      }
      cam.draggingMode = hit.draggable ? "handle" : "pan";
      drawOrbitCanvas();
    } else {
      cam.draggingMode = "pan";
    }
  });

  canvas.addEventListener("pointermove", (ev) => {
    if (cam.dragPointerId !== ev.pointerId || !cam.draggingMode || !currentCat) return;
    const { sx, sy } = canvasCoordsFromEvent(canvas, ev);
    if (cam.draggingMode === "pan") {
      cam.panX += sx - cam.lastClientX;
      cam.panY += sy - cam.lastClientY;
      cam.lastClientX = sx;
      cam.lastClientY = sy;
      drawOrbitCanvas();
      return;
    }

    if (cam.draggingMode === "handle") {
      const cx = canvas.width * 0.5;
      const cy = canvas.height * 0.5;
      const halfPx = Math.min(canvas.width, canvas.height) * 0.45;
      const focus = activeFocusParent();
      if (!focus) return;
      const { wx, wy } = mapPixelsToWorld(sx, sy, cx, cy, halfPx, cam.baseExtentM);
      const newR = Math.max(Number(focus.radius_m || 1e5) * 1.08, Math.hypot(wx, wy));
      const rawDeg = ((Math.atan2(wy, wx) * 180) / Math.PI + 360) % 360;

      if (selectedEntity.type === "body") {
        const b = findBody(selectedEntity.id);
        if (b && b.elements) {
          const offsetDeg = Number(b.elements.raan_deg || 0) + Number(b.elements.argp_deg || 0);
          b.elements.a_m = Math.round(newR);
          b.elements.m0_deg = Number((((rawDeg - offsetDeg) % 360) + 360) % 360).toFixed(2) * 1;
          populateBodyForm(b);
          scheduleStarValidation();
        }
      } else if (selectedEntity.type === "station") {
        const st = findStation(selectedEntity.id);
        if (st && st.elements) {
          const offsetDeg = Number(st.elements.raan_deg || 0) + Number(st.elements.argp_deg || 0);
          st.elements.a_m = Math.round(newR);
          st.elements.m0_deg = Number((((rawDeg - offsetDeg) % 360) + 360) % 360).toFixed(2) * 1;
          populateStationForm(st);
          scheduleStarValidation();
        }
      }
    }
  });

  const endDrag = (ev) => {
    if (cam.dragPointerId === ev.pointerId) {
      cam.draggingMode = null;
      cam.dragPointerId = null;
      try {
        canvas.releasePointerCapture(ev.pointerId);
      } catch (_e) {}
    }
  };
  canvas.addEventListener("pointerup", endDrag);
  canvas.addEventListener("pointercancel", endDrag);

  canvas.addEventListener(
    "wheel",
    (ev) => {
      ev.preventDefault();
      const factor = ev.deltaY < 0 ? 1.18 : 1 / 1.18;
      cam.zoom = Math.max(0.25, Math.min(30.0, cam.zoom * factor));
      drawOrbitCanvas();
    },
    { passive: false }
  );
}

// --- Wire All Events ---

function wireStarSystemEvents() {
  document.querySelectorAll("#starSystemMain .sub-tab").forEach((btn) => {
    btn.addEventListener("click", () => switchStarSubTab(btn.dataset.starTab));
  });

  document.querySelectorAll("[data-star-preset]").forEach((btn) => {
    btn.addEventListener("click", () => loadStarPreset(btn.dataset.starPreset));
  });

  $("starLoadCatBtn")?.addEventListener("click", () => {
    loadSavedOrStockCatalogue($("starCatSelect")?.value);
  });

  ["starCatId", "starCatTitle", "starCatDesc", "starStarterStation"].forEach((id) => {
    $(id)?.addEventListener("input", scheduleStarValidation);
    $(id)?.addEventListener("change", scheduleStarValidation);
  });

  $("starCanvasFocusSelect")?.addEventListener("change", () => {
    cam.focusBodyId = $("starCanvasFocusSelect").value;
    cam.zoom = 1.0;
    cam.panX = 0;
    cam.panY = 0;
    drawOrbitCanvas();
  });
  $("starZoomInBtn")?.addEventListener("click", () => {
    cam.zoom = Math.min(30.0, cam.zoom * 1.35);
    drawOrbitCanvas();
  });
  $("starZoomOutBtn")?.addEventListener("click", () => {
    cam.zoom = Math.max(0.25, cam.zoom / 1.35);
    drawOrbitCanvas();
  });
  $("starZoomResetBtn")?.addEventListener("click", () => {
    cam.zoom = 1.0;
    cam.panX = 0;
    cam.panY = 0;
    drawOrbitCanvas();
  });

  // Body form events
  $("starBodySelect")?.addEventListener("change", () => {
    const bid = $("starBodySelect").value;
    selectedEntity = { type: "body", id: bid };
    populateBodyForm(findBody(bid));
    renderBodiesTable();
    drawOrbitCanvas();
  });
  $("starAddBodyBtn")?.addEventListener("click", addNewCelestialBody);
  $("starDelBodyBtn")?.addEventListener("click", deleteSelectedCelestialBody);

  $("starBodyPhysPreset")?.addEventListener("change", () => {
    const pk = $("starBodyPhysPreset").value;
    const p = BODY_PHYSICAL_PRESETS[pk];
    if (!p) return;
    $("starBodyKind").value = p.kind;
    $("starBodyGm").value = p.gm_m3_s2;
    $("starBodyRadius").value = p.radius_m;
    applyCurrentBodyFormEdits();
    renderBodiesPane();
    scheduleStarValidation();
  });

  $("starBodyERange")?.addEventListener("input", () => {
    const v = Number($("starBodyERange").value || 0);
    $("starBodyE").value = v.toFixed(4);
    syncRangeSliderCss($("starBodyERange"), `e = ${v.toFixed(4)}`);
    applyCurrentBodyFormEdits();
    scheduleStarValidation();
  });
  $("starBodyM0Range")?.addEventListener("input", () => {
    const v = Number($("starBodyM0Range").value || 0);
    $("starBodyM0").value = v.toFixed(2);
    syncRangeSliderCss($("starBodyM0Range"), `${v.toFixed(1)} deg`);
    applyCurrentBodyFormEdits();
    scheduleStarValidation();
  });

  [
    "starBodyId",
    "starBodyName",
    "starBodyKind",
    "starBodyParent",
    "starBodyRegion",
    "starBodyGm",
    "starBodyRadius",
    "starBodyA",
    "starBodyE",
    "starBodyI",
    "starBodyRaan",
    "starBodyArgp",
    "starBodyM0",
  ].forEach((id) => {
    $(id)?.addEventListener("change", () => {
      if (id === "starBodyE" && $("starBodyERange")) {
        $("starBodyERange").value = $("starBodyE").value;
        syncRangeSliderCss($("starBodyERange"));
      }
      if (id === "starBodyM0" && $("starBodyM0Range")) {
        $("starBodyM0Range").value = $("starBodyM0").value;
        syncRangeSliderCss($("starBodyM0Range"));
      }
      applyCurrentBodyFormEdits();
      refreshFocusAndStarterSelects();
      renderBodiesPane();
      scheduleStarValidation();
    });
    if (!["starBodyId", "starBodyParent", "starBodyKind"].includes(id)) {
      $(id)?.addEventListener("input", () => {
        applyCurrentBodyFormEdits();
        scheduleStarValidation();
      });
    }
  });

  // Station form events
  $("starStationSelect")?.addEventListener("change", () => {
    const sid = $("starStationSelect").value;
    selectedEntity = { type: "station", id: sid };
    const st = findStation(sid);
    populateStationForm(st);
    if (st && st.parent_body_id) {
      cam.focusBodyId = st.parent_body_id;
      cam.panX = 0;
      cam.panY = 0;
      cam.zoom = 1.0;
      if ($("starCanvasFocusSelect")) $("starCanvasFocusSelect").value = cam.focusBodyId;
    }
    drawOrbitCanvas();
  });
  $("starAddStationBtn")?.addEventListener("click", addNewStation);
  $("starDelStationBtn")?.addEventListener("click", deleteSelectedStation);
  $("starAddBerthBtn")?.addEventListener("click", addBerthCollarToSelectedStation);

  $("starSnapLowOrbitBtn")?.addEventListener("click", () => {
    const st = findStation($("starStationSelect")?.value);
    const par = st ? findBody(st.parent_body_id) : null;
    if (!st || !par) return;
    st.elements.a_m = Math.round(Number(par.radius_m || 1e6) * 1.48);
    st.elements.e = 0.001;
    populateStationForm(st);
    scheduleStarValidation();
  });
  $("starSnapHighOrbitBtn")?.addEventListener("click", () => {
    const st = findStation($("starStationSelect")?.value);
    const par = st ? findBody(st.parent_body_id) : null;
    if (!st || !par) return;
    let targetA = Number(par.radius_m || 1e6) * 3.0;
    const rH = computeLocalHillRadiusM(par);
    if (Number.isFinite(rH)) targetA = Math.min(targetA, 0.35 * rH);
    st.elements.a_m = Math.round(Math.max(Number(par.radius_m || 1e6) * 1.2, targetA));
    st.elements.e = 0.001;
    populateStationForm(st);
    scheduleStarValidation();
  });

  [
    "starStationId",
    "starStationName",
    "starStationParent",
    "starStationRegion",
    "starStationArchetype",
    "starStationFaction",
    "starStationA",
    "starStationE",
    "starStationI",
    "starStationRaan",
    "starStationArgp",
    "starStationM0",
  ].forEach((id) => {
    $(id)?.addEventListener("change", () => {
      applyCurrentStationFormEdits();
      refreshFocusAndStarterSelects();
      renderStationsPane();
      scheduleStarValidation();
    });
    if (id !== "starStationId" && id !== "starStationParent") {
      $(id)?.addEventListener("input", () => {
        applyCurrentStationFormEdits();
        scheduleStarValidation();
      });
    }
  });

  // Persistence & export buttons
  $("starSaveCatBtn")?.addEventListener("click", saveCurrentCatalogue);
  $("starDeleteCatBtn")?.addEventListener("click", deleteCurrentCatalogue);
  $("starResetPresetBtn")?.addEventListener("click", () => loadStarPreset(currentPresetKind || "tau_ceti_frontier"));
  $("starExportJsonBtn")?.addEventListener("click", () => {
    syncTopMetadataIntoCat();
    if (currentCat && bridge()) bridge().openJsonModal(currentCat);
  });

  wireCanvasInteractions();
}

window.__ssv3StarSystemStudio = {
  async onActivated() {
    const cat = bridge()?.getCatalogue();
    if (cat) populateCatalogueDropdown(cat);
    if (!currentCat) {
      await loadStarPreset("tau_ceti_frontier");
    } else {
      drawOrbitCanvas();
    }
  },
  onCatalogueUpdated(cat) {
    populateCatalogueDropdown(cat);
  },
};

wireStarSystemEvents();
const initHashCs06 = new URLSearchParams(window.location.hash ? window.location.hash.slice(1) : "");
const initQueryCs06 = new URLSearchParams(window.location.search);
if ((initHashCs06.get("suite") || initQueryCs06.get("suite")) === "cs06") {
  setTimeout(() => $("suiteTabCs06")?.click(), 80);
}
