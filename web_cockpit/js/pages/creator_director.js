// Spaceship Sim V3 — Boss-Mode Live Director (Game Master / Live Ops Console · /creator Tab 04, CS-04 · ADR-099)
// Strictly ADMIN-authenticated real-time Game Master console across Persistent Universe (:8770),
// Multi-Crew Standalone (:8765), and Creation Suite Rehearsal Sandbox (:8780).
import { setSafeMarkup } from "../safe_dom.js";

const $ = (id) => document.getElementById(id);

let directorState = null;
let activeDTab = "spawn";
let mapScope = "local"; // "local" | "sol"
let camCenter = { x: 0, y: 0 };
let camMetersPerPx = 4500.0;
let autoFitNeeded = true;
let isPanning = false;
let panStart = { x: 0, y: 0 };
let panMoved = false;
let selectedId = "";
let pollTimer = null;
let autoPoll = false;

function bridge() {
  return window.__ssv3CreatorBridge;
}

function setDirToast(msg, isError = false) {
  const el = $("dirStatusToast");
  if (!el) return;
  el.textContent = msg;
  el.classList.toggle("error", Boolean(isError));
}

function fmtSimTime(sec) {
  const s = Math.max(0, Number(sec || 0));
  if (s >= 86400) return `T+${(s / 86400).toFixed(2)}d`;
  if (s >= 3600) return `T+${(s / 3600).toFixed(2)}h`;
  return `T+${s.toFixed(1)}s`;
}

function populateCatalogueOptions(cat) {
  if (!cat) return;
  const hullSel = $("dirSpawnHull");
  if (hullSel && cat.hulls) {
    const prev = hullSel.value;
    hullSel.replaceChildren();
    const keys = Object.keys(cat.hulls).sort((a, b) => {
      const sa = Boolean(cat.hulls[a]?.is_stock);
      const sb = Boolean(cat.hulls[b]?.is_stock);
      if (sa !== sb) return sa ? 1 : -1;
      return a.localeCompare(b);
    });
    for (const hid of keys) {
      const h = cat.hulls[hid];
      const opt = document.createElement("option");
      opt.value = hid;
      opt.textContent = `[${h?.is_stock ? "STOCK" : "CUSTOM"}] ${h?.title || hid} (${hid})`;
      hullSel.appendChild(opt);
    }
    if (prev && keys.includes(prev)) hullSel.value = prev;
    else if (keys.includes("corvette_escort")) hullSel.value = "corvette_escort";
  }

  const scenSel = $("dirRehearsalScenarioSelect");
  if (scenSel && cat.scenarios) {
    const prev = scenSel.value;
    scenSel.replaceChildren();
    const keys = Object.keys(cat.scenarios).sort((a, b) => {
      const sa = Boolean(cat.scenarios[a]?.is_stock);
      const sb = Boolean(cat.scenarios[b]?.is_stock);
      if (sa !== sb) return sa ? 1 : -1;
      return a.localeCompare(b);
    });
    for (const sid of keys) {
      const sc = cat.scenarios[sid];
      const opt = document.createElement("option");
      opt.value = sid;
      opt.textContent = `[${sc?.is_stock ? "STOCK" : "CUSTOM"}] ${sc?.title || sid} (${sid})`;
      scenSel.appendChild(opt);
    }
    if (prev && keys.includes(prev)) scenSel.value = prev;
    else if (keys.includes("encounter_01")) scenSel.value = "encounter_01";
  }
}

function syncSelectKeepValue(sel, items, includeAllPlayers = false) {
  if (!sel) return;
  const prev = sel.value;
  sel.replaceChildren();
  if (includeAllPlayers) {
    const allOpt = document.createElement("option");
    allOpt.value = "ALL_PLAYERS";
    allOpt.textContent = "ALL PLAYER SHIPS";
    sel.appendChild(allOpt);
  }
  for (const item of items) {
    const opt = document.createElement("option");
    opt.value = item.value;
    opt.textContent = item.label;
    sel.appendChild(opt);
  }
  if (prev && [...sel.options].some((o) => o.value === prev)) {
    sel.value = prev;
  }
}

function getEntityMapPos(ent, isPu) {
  if (!ent) return [0, 0];
  if (isPu && mapScope === "sol" && Array.isArray(ent.position_sol_m)) {
    return [Number(ent.position_sol_m[0] || 0), Number(ent.position_sol_m[1] || 0)];
  }
  const p = ent.position_m || ent.position_bci_m || ent.position_sol_m || [0, 0, 0];
  return [Number(p[0] || 0), Number(p[1] || 0)];
}

function activeLocalBodyId() {
  if (!directorState) return "ceres";
  const ps = directorState.player_ships || [];
  const match = ps.find((s) => s.ship_id === selectedId) || ps[0];
  return match?.primary_body_id || "ceres";
}

function collectVisibleMapItems() {
  if (!directorState) return [];
  const isPu = directorState.mode === "persistent_universe";
  const focusBody = activeLocalBodyId();
  const items = [];

  for (const st of directorState.stations || []) {
    if (isPu && mapScope === "local" && st.parent_body_id !== focusBody) continue;
    const [x, y] = getEntityMapPos(st, isPu);
    items.push({ id: st.station_id, label: st.name || st.station_id, kind: "station", x, y });
  }
  for (const sh of directorState.player_ships || []) {
    if (isPu && mapScope === "local" && sh.primary_body_id !== focusBody) continue;
    const [x, y] = getEntityMapPos(sh, isPu);
    items.push({ id: sh.ship_id, label: sh.ship_id, kind: "player", x, y, fidelity: sh.fidelity });
  }
  for (const sp of directorState.spawned_contacts || []) {
    if (isPu && mapScope === "local" && sp.primary_body_id !== focusBody) continue;
    const [x, y] = getEntityMapPos(sp, isPu);
    items.push({
      id: sp.entity_id,
      label: sp.entity_id,
      kind: sp.hostile ? "hostile" : "spawn",
      dark: !sp.broadcast_transponder,
      x,
      y,
    });
  }
  for (const npc of (directorState.npc_ships || []).slice(0, 60)) {
    if (isPu && mapScope === "local" && npc.primary_body_id !== focusBody) continue;
    const [x, y] = getEntityMapPos(npc, isPu);
    items.push({ id: npc.ship_id, label: npc.ship_id, kind: "npc", x, y });
  }
  return items;
}

function fitGodView() {
  const items = collectVisibleMapItems();
  const cvs = $("directorGodCanvas");
  if (!cvs) return;
  if (!items.length) {
    camCenter = { x: 0, y: 0 };
    camMetersPerPx = 4000.0;
    drawGodCanvas();
    return;
  }
  let minX = Infinity;
  let maxX = -Infinity;
  let minY = Infinity;
  let maxY = -Infinity;
  for (const it of items) {
    minX = Math.min(minX, it.x);
    maxX = Math.max(maxX, it.x);
    minY = Math.min(minY, it.y);
    maxY = Math.max(maxY, it.y);
  }
  if (directorState?.mode === "persistent_universe" && mapScope === "local") {
    minX = Math.min(minX, 0);
    maxX = Math.max(maxX, 0);
    minY = Math.min(minY, 0);
    maxY = Math.max(maxY, 0);
  }
  camCenter = { x: (minX + maxX) * 0.5, y: (minY + maxY) * 0.5 };
  const spanX = Math.max(2000, maxX - minX);
  const spanY = Math.max(2000, maxY - minY);
  camMetersPerPx = Math.max(spanX / (cvs.width * 0.72), spanY / (cvs.height * 0.68), 2.0);
  drawGodCanvas();
}

function worldToCanvas(wx, wy, w, h) {
  return {
    px: w * 0.5 + (wx - camCenter.x) / camMetersPerPx,
    py: h * 0.5 - (wy - camCenter.y) / camMetersPerPx,
  };
}

function canvasToWorld(px, py, w, h) {
  return {
    wx: camCenter.x + (px - w * 0.5) * camMetersPerPx,
    wy: camCenter.y - (py - h * 0.5) * camMetersPerPx,
  };
}

function drawGodCanvas() {
  const cvs = $("directorGodCanvas");
  if (!cvs) return;
  const ctx = cvs.getContext("2d");
  const W = cvs.width;
  const H = cvs.height;

  ctx.fillStyle = "#040812";
  ctx.fillRect(0, 0, W, H);

  // Subtle tactical grid
  ctx.strokeStyle = "rgba(95, 212, 232, 0.08)";
  ctx.lineWidth = 1;
  const stepPx = 80;
  for (let gx = (W * 0.5) % stepPx; gx < W; gx += stepPx) {
    ctx.beginPath();
    ctx.moveTo(gx, 0);
    ctx.lineTo(gx, H);
    ctx.stroke();
  }
  for (let gy = (H * 0.5) % stepPx; gy < H; gy += stepPx) {
    ctx.beginPath();
    ctx.moveTo(0, gy);
    ctx.lineTo(W, gy);
    ctx.stroke();
  }

  if (!directorState) {
    ctx.fillStyle = "#ff8066";
    ctx.font = "bold 13px 'Noto Sans Mono', monospace";
    ctx.fillText("GOD-VIEW LOCKED · ADMIN AUTHENTICATION REQUIRED", 20, 34);
    return;
  }

  const isPu = directorState.mode === "persistent_universe";
  const focusBodyId = activeLocalBodyId();

  // Draw central body or bodies
  if (isPu && mapScope === "local") {
    const body = (directorState.bodies || []).find((b) => b.body_id === focusBodyId);
    if (body) {
      const c0 = worldToCanvas(0, 0, W, H);
      const rPx = Math.max(8, Number(body.radius_m || 1000) / camMetersPerPx);
      ctx.fillStyle = "rgba(120, 145, 175, 0.22)";
      ctx.strokeStyle = "rgba(141, 228, 221, 0.45)";
      ctx.beginPath();
      ctx.arc(c0.px, c0.py, rPx, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = "#9ab6d1";
      ctx.font = "11px 'Noto Sans Mono', monospace";
      ctx.fillText(`${body.name.toUpperCase()} (BCI)`, c0.px + 8, c0.py - 6);
    }
  } else {
    for (const b of directorState.bodies || []) {
      const [bx, by] = b.position_sol_m || [0, 0];
      const pt = worldToCanvas(Number(bx || 0), Number(by || 0), W, H);
      if (pt.px < -30 || pt.px > W + 30 || pt.py < -30 || pt.py > H + 30) continue;
      const rPx = isPu ? 4 : Math.max(6, Number(b.radius_m || 500) / camMetersPerPx);
      ctx.fillStyle = b.body_id === "sol" ? "#ffd166" : "rgba(145, 170, 200, 0.35)";
      ctx.beginPath();
      ctx.arc(pt.px, pt.py, rPx, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = "#8ea4c2";
      ctx.font = "10px 'Noto Sans Mono', monospace";
      ctx.fillText(b.name, pt.px + 6, pt.py - 4);
    }
  }

  const items = collectVisibleMapItems();
  const labelBoxes = [];
  for (const it of items) {
    const pt = worldToCanvas(it.x, it.y, W, H);
    if (pt.px < -20 || pt.px > W + 20 || pt.py < -20 || pt.py > H + 20) continue;

    const isSel = it.id === selectedId;
    if (isSel) {
      ctx.strokeStyle = "#ffd166";
      ctx.lineWidth = 1.6;
      ctx.beginPath();
      ctx.arc(pt.px, pt.py, 12, 0, Math.PI * 2);
      ctx.stroke();
    }

    if (it.kind === "station") {
      ctx.strokeStyle = "#5fd4e8";
      ctx.fillStyle = "rgba(95, 212, 232, 0.2)";
      ctx.fillRect(pt.px - 5, pt.py - 5, 10, 10);
      ctx.strokeRect(pt.px - 5, pt.py - 5, 10, 10);
    } else if (it.kind === "player") {
      ctx.fillStyle = "#62f5a8";
      ctx.beginPath();
      ctx.moveTo(pt.px, pt.py - 7);
      ctx.lineTo(pt.px + 6, pt.py + 5);
      ctx.lineTo(pt.px - 6, pt.py + 5);
      ctx.closePath();
      ctx.fill();
    } else if (it.kind === "hostile") {
      ctx.fillStyle = "#ff6b5b";
      ctx.beginPath();
      ctx.moveTo(pt.px, pt.py - 7);
      ctx.lineTo(pt.px + 7, pt.py + 6);
      ctx.lineTo(pt.px - 7, pt.py + 6);
      ctx.closePath();
      ctx.fill();
    } else if (it.kind === "spawn") {
      ctx.strokeStyle = "#ffb275";
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(pt.px, pt.py, 6, 0, Math.PI * 2);
      ctx.stroke();
    } else {
      ctx.fillStyle = "rgba(154, 182, 209, 0.65)";
      ctx.fillRect(pt.px - 2.5, pt.py - 2.5, 5, 5);
    }

    // Zero-overlap label placement for players, stations, and GM spawns
    if (it.kind !== "npc" || isSel) {
      const tag = it.dark ? `${it.label} [DARK FOW]` : it.label;
      ctx.font = "10px 'Noto Sans Mono', monospace";
      const tw = ctx.measureText(tag).width;
      const lx = pt.px + 9;
      let ly = pt.py + 3;
      const collides = labelBoxes.some(
        (b) => lx < b.x + b.w + 4 && lx + tw > b.x - 4 && Math.abs(ly - b.y) < 13
      );
      if (collides) ly += 13;
      if (!labelBoxes.some((b) => lx < b.x + b.w + 4 && lx + tw > b.x - 4 && Math.abs(ly - b.y) < 12)) {
        labelBoxes.push({ x: lx, y: ly, w: tw });
        ctx.fillStyle = it.kind === "hostile" ? "#ff9587" : it.kind === "player" ? "#62f5a8" : "#c8d8ec";
        ctx.fillText(tag, lx, ly);
      }
    }
  }

  const scaleKm = ((camMetersPerPx * 100) / 1000).toFixed(camMetersPerPx < 50 ? 2 : 0);
  ctx.fillStyle = "#8ea4c2";
  ctx.font = "11px 'Noto Sans Mono', monospace";
  ctx.fillText(
    `FOW-FREE GOD VIEW · ${isPu ? (mapScope === "sol" ? "SOL ICRF" : `BCI:${focusBodyId.toUpperCase()}`) : directorState.universe_id.toUpperCase()} · 100px = ${scaleKm} km`,
    12,
    18
  );
}

function renderDirectorUI() {
  if (!directorState) return;
  const isPu = directorState.mode === "persistent_universe";
  const isRehearsal = directorState.mode === "rehearsal_sandbox";

  $("dirModePill").textContent = isPu ? "PU · LIVE SOL" : isRehearsal ? "SANDBOX REHEARSAL" : "MULTI-CREW LIVE";
  $("dirModePill").className = `pill ${isPu ? "ok" : "amber"}`;

  $("dirRehearsalBar")?.classList.toggle("hidden", !directorState.allow_scenario_switch);
  $("dirStep1sBtn")?.classList.toggle("hidden", isPu);
  $("dirStep5sBtn")?.classList.toggle("hidden", isPu);
  $("dirRate4Btn")?.classList.toggle("hidden", !isPu);
  $("dirRate16Btn")?.classList.toggle("hidden", !isPu);
  $("dirScopeBtn")?.classList.toggle("hidden", !isPu);

  const banner = $("dirCertBanner");
  banner.textContent = `ADMIN SESSION VERIFIED · FOW-FREE GOD VIEW (${directorState.title})`;
  banner.classList.remove("invalid");

  const clk = directorState.clock || {};
  const rateNum = clk.paused ? 0 : Number(clk.rate?.num ?? clk.effective_rate ?? 1);
  $("dirMetricMode").textContent = isPu ? "PERSISTENT PU" : isRehearsal ? "REHEARSAL" : "STANDALONE";
  $("dirMetricClock").textContent = `${fmtSimTime(clk.sim_time_s)} · ${rateNum}x`;
  $("dirMetricPlayers").textContent = `${(directorState.player_ships || []).length} ships`;
  $("dirMetricNpcs").textContent = `${directorState.npc_total_count || 0} vessels`;
  $("dirMetricSpawns").textContent = `${(directorState.spawned_contacts || []).length} active`;
  const ledgerEl = $("dirMetricLedger");
  ledgerEl.textContent = directorState.ledger_ok ? "CONSERVED OK" : "DRIFT ALERT";
  ledgerEl.className = `metric-val ${directorState.ledger_ok ? "ok" : "danger"}`;

  // Populate ship, station & NPC dropdowns cleanly preserving selections
  const shipOpts = (directorState.player_ships || []).map((s) => ({
    value: s.ship_id,
    label: `${s.ship_id} (${s.hull_id} · ${s.fidelity})`,
  }));
  syncSelectKeepValue($("dirSpawnRefShip"), shipOpts);
  syncSelectKeepValue($("dirHailTargetShip"), shipOpts, true);
  syncSelectKeepValue($("dirFaultShip"), shipOpts);
  syncSelectKeepValue($("dirNpcTargetShip"), shipOpts);

  const stOpts = (directorState.stations || []).map((st) => ({
    value: st.station_id,
    label: `${st.name} (${st.station_id})`,
  }));
  syncSelectKeepValue($("dirSpawnStation"), stOpts);
  syncSelectKeepValue($("dirCtrSource"), stOpts);
  syncSelectKeepValue($("dirCtrDest"), stOpts);
  if ($("dirCtrSource") && $("dirCtrDest") && $("dirCtrSource").value === $("dirCtrDest").value && stOpts.length >= 2) {
    $("dirCtrDest").value = stOpts[1].value;
  }
  syncSelectKeepValue($("dirFaultStation"), stOpts);
  syncSelectKeepValue($("dirNpcTargetStation"), stOpts);

  const npcOpts = [
    ...(directorState.spawned_contacts || []).map((sp) => ({
      value: sp.entity_id,
      label: `[GM ${sp.broadcast_transponder ? "PUB" : "DARK"}] ${sp.entity_id} (${sp.kind})`,
    })),
    ...(directorState.npc_ships || []).slice(0, 60).map((n) => ({
      value: n.ship_id,
      label: `[NPC] ${n.ship_id} (${n.ship_class} · ${n.status})`,
    })),
  ];
  syncSelectKeepValue($("dirNpcSelect"), npcOpts);

  // Omniscient Fleet & GM Contact Vitals
  const vBox = $("dirFleetVitalsList");
  if (vBox) {
    vBox.replaceChildren();
    for (const sh of directorState.player_ships || []) {
      const row = document.createElement("div");
      row.className = "inv-item";
      row.style.cursor = "pointer";
      const leakWarn = Number(sh.o2_leak_kg_s || 0) > 0 || Number(sh.breach_count || 0) > 0 ? " · BREACH!" : "";
      const hudWarn = sh.hud_bus_online === false ? " · HUD OUT!" : "";
      setSafeMarkup(row, `
        <span><strong style="color:#62f5a8;">[PLAYER] ${sh.ship_id}</strong> (${sh.hull_id}) · ${sh.fidelity}${sh.docked_station_id ? "@" + sh.docked_station_id : ""}</span>
        <span>Fuel ${sh.main_fuel_kg}/${sh.main_fuel_cap_kg}kg · ${sh.temp_k}K · Hull ${Math.round(Number(sh.hull_integrity ?? 1) * 100)}%${leakWarn}${hudWarn}</span>
      `);
      row.addEventListener("click", () => {
        selectedId = sh.ship_id;
        if ($("dirFaultShip")) $("dirFaultShip").value = sh.ship_id;
        if ($("dirSpawnRefShip")) $("dirSpawnRefShip").value = sh.ship_id;
        drawGodCanvas();
      });
      vBox.appendChild(row);
    }
    for (const sp of directorState.spawned_contacts || []) {
      const row = document.createElement("div");
      row.className = "inv-item";
      row.style.cursor = "pointer";
      const fowTag = sp.broadcast_transponder ? "PUBLIC" : "DARK FOW";
      const col = sp.hostile ? "#ff8066" : "#ffb275";
      setSafeMarkup(row, `
        <span><strong style="color:${col};">[GM · ${fowTag}] ${sp.entity_id}</strong> (${sp.kind})</span>
        <span>${sp.order || "ACTIVE"} · ${sp.primary_body_id}</span>
      `);
      row.addEventListener("click", () => {
        selectedId = sp.entity_id;
        if ($("dirNpcSelect")) $("dirNpcSelect").value = sp.entity_id;
        drawGodCanvas();
      });
      vBox.appendChild(row);
    }
  }

  // Bookmarks list
  const bmBox = $("dirBookmarksList");
  if (bmBox) {
    bmBox.replaceChildren();
    const bms = directorState.bookmarks || [];
    if (!bms.length) {
      const empty = document.createElement("div");
      empty.className = "inv-item";
      empty.style.color = "var(--muted)";
      empty.textContent = "No rollback bookmarks yet — click CREATE ROLLBACK BOOKMARK before triggering an ambush or drill.";
      bmBox.appendChild(empty);
    } else {
      for (const bm of bms) {
        const row = document.createElement("div");
        row.className = "inv-item";
        const info = document.createElement("span");
        info.textContent = `${bm.label} (${fmtSimTime(bm.sim_time_s)} · ${bm.bookmark_id})`;
        const actions = document.createElement("span");
        actions.style.display = "inline-flex";
        actions.style.gap = "5px";

        const rbBtn = document.createElement("button");
        rbBtn.type = "button";
        rbBtn.className = "btn amber";
        rbBtn.style.padding = "3px 8px";
        rbBtn.style.fontSize = "10px";
        rbBtn.textContent = "ROLLBACK";
        rbBtn.addEventListener("click", async () => {
          const res = await bridge().apiCall("POST", "/api/v2/admin/director/bookmark", {
            action: "restore",
            bookmark_id: bm.bookmark_id,
          });
          if (!res.ok) {
            setDirToast(`Rollback failed: ${res.data?.error || res.status}`, true);
            return;
          }
          setDirToast(`Rolled back session to '${bm.label}' (${bm.bookmark_id})!`);
          autoFitNeeded = true;
          await refreshDirectorState();
        });

        const delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "btn danger";
        delBtn.style.padding = "3px 7px";
        delBtn.style.fontSize = "10px";
        delBtn.textContent = "DEL";
        delBtn.addEventListener("click", async () => {
          await bridge().apiCall("POST", "/api/v2/admin/director/bookmark", {
            action: "delete",
            bookmark_id: bm.bookmark_id,
          });
          await refreshDirectorState();
        });

        actions.appendChild(rbBtn);
        actions.appendChild(delBtn);
        row.appendChild(info);
        row.appendChild(actions);
        bmBox.appendChild(row);
      }
    }
  }

  // Audit Journal list
  const aBox = $("dirAuditLogList");
  if (aBox) {
    aBox.replaceChildren();
    const logs = directorState.audit_log || [];
    if (!logs.length) {
      const empty = document.createElement("div");
      empty.className = "inv-item";
      empty.style.color = "var(--muted)";
      empty.textContent = "No director_action events logged yet in this session.";
      aBox.appendChild(empty);
    } else {
      for (const ev of logs) {
        const row = document.createElement("div");
        row.className = "inv-item";
        row.textContent = `[#${ev.event_seq} · ${fmtSimTime(ev.sim_time_s)} · ${ev.principal_id}] ${ev.action}: ${ev.summary}`;
        aBox.appendChild(row);
      }
    }
  }

  if (autoFitNeeded) {
    autoFitNeeded = false;
    fitGodView();
  } else {
    drawGodCanvas();
  }
}

async function refreshDirectorState() {
  if (!bridge()) return false;
  const res = await bridge().apiCall("GET", "/api/v2/admin/director/state");
  if (!res.ok) {
    directorState = null;
    const banner = $("dirCertBanner");
    if (res.status === 401 || res.status === 403) {
      banner.textContent = "ACCESS DENIED (403 ADMIN REQUIRED) · PASTE ADMIN BEARER TOKEN IN HEADER & CLICK AUTH";
    } else {
      banner.textContent = `LIVE DIRECTOR UNAVAILABLE (${res.status}) · ${res.data?.error || "offline"}`;
    }
    banner.classList.add("invalid");
    $("dirModePill").textContent = "LOCKED";
    $("dirModePill").className = "pill danger";
    if ($("dirFleetVitalsList")) $("dirFleetVitalsList").replaceChildren();
    if ($("dirAuditLogList")) $("dirAuditLogList").replaceChildren();
    drawGodCanvas();
    return false;
  }
  directorState = res.data;
  renderDirectorUI();
  return true;
}

function switchDirTab(tab) {
  activeDTab = tab;
  for (const key of ["spawn", "hails", "faults", "bookmarks"]) {
    const cap = key.charAt(0).toUpperCase() + key.slice(1);
    $(`dirSubBtn${cap}`)?.classList.toggle("active", key === tab);
    $(`dirPane${cap}`)?.classList.toggle("hidden", key !== tab);
  }
}

function wireDirectorEvents() {
  document.querySelectorAll("#directorMain .sub-tab").forEach((btn) => {
    btn.addEventListener("click", () => switchDirTab(btn.dataset.dirtab));
  });

  $("dirSpawnKind")?.addEventListener("change", () => {
    const k = $("dirSpawnKind").value;
    // Pirate ambushes default to Dark under A21 Fog-of-War!
    $("dirSpawnTransponder").checked = k !== "pirate_ambush";
  });

  $("dirRefreshBtn")?.addEventListener("click", () => refreshDirectorState());
  $("dirFitBtn")?.addEventListener("click", () => fitGodView());
  $("dirScopeBtn")?.addEventListener("click", () => {
    mapScope = mapScope === "local" ? "sol" : "local";
    $("dirScopeBtn").textContent = mapScope === "local" ? "VIEW: LOCAL SOI" : "VIEW: FULL SOL";
    fitGodView();
  });

  $("dirAutoPollBtn")?.addEventListener("click", () => {
    autoPoll = !autoPoll;
    $("dirAutoPollBtn").textContent = autoPoll ? "AUTO-POLL: 2s ON" : "AUTO-POLL: OFF";
    $("dirAutoPollBtn").classList.toggle("teal", autoPoll);
    if (pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
    if (autoPoll) {
      pollTimer = setInterval(() => {
        if (!$("directorMain")?.classList.contains("hidden")) {
          refreshDirectorState();
        }
      }, 2000);
    }
  });

  // Clock & Rehearsal controls
  const sendClockOrder = async (payload, label) => {
    const res = await bridge().apiCall("POST", "/api/v2/admin/director/npc-order", {
      order_kind: "clock",
      ...payload,
    });
    if (!res.ok) {
      setDirToast(`Clock order failed: ${res.data?.error || res.data?.reason || res.status}`, true);
      return;
    }
    setDirToast(label);
    await refreshDirectorState();
  };

  $("dirPauseBtn")?.addEventListener("click", () => sendClockOrder({ clock_action: "pause", rate_num: 0 }, "Paused simulation clock (0x)."));
  $("dirRate1Btn")?.addEventListener("click", () => {
    if (directorState?.mode === "persistent_universe") sendClockOrder({ clock_action: "set_rate", rate_num: 1 }, "Set shared PU clock to 1x.");
    else sendClockOrder({ clock_action: "resume" }, "Resumed simulation.");
  });
  $("dirRate4Btn")?.addEventListener("click", () => sendClockOrder({ clock_action: "set_rate", rate_num: 4 }, "Set shared PU clock to 4x."));
  $("dirRate16Btn")?.addEventListener("click", () => sendClockOrder({ clock_action: "set_rate", rate_num: 16 }, "Set shared PU clock to 16x."));
  $("dirStep1sBtn")?.addEventListener("click", () => sendClockOrder({ clock_action: "step", ticks: 60 }, "Stepped simulation +1.0 s (60 ticks)."));
  $("dirStep5sBtn")?.addEventListener("click", () => sendClockOrder({ clock_action: "step", ticks: 300 }, "Stepped simulation +5.0 s (300 ticks)."));

  $("dirLoadRehearsalBtn")?.addEventListener("click", async () => {
    const sid = $("dirRehearsalScenarioSelect").value;
    autoFitNeeded = true;
    await sendClockOrder({ clock_action: "load_scenario", scenario_id: sid }, `Loaded rehearsal scenario '${sid}'.`);
  });

  // 1. Spawn live entity / ambush
  $("dirSpawnExecBtn")?.addEventListener("click", async () => {
    const payload = {
      entity_kind: $("dirSpawnKind").value,
      hull_id: $("dirSpawnHull").value || "corvette_escort",
      drive_profile: $("dirSpawnDrive").value || "epstein_torch",
      placement_mode: $("dirSpawnPlacement").value,
      reference_ship_id: $("dirSpawnRefShip").value,
      station_id: $("dirSpawnStation").value,
      distance_km: Number($("dirSpawnDistKm").value || 25),
      bearing_deg: Number($("dirSpawnBearingDeg").value || 0),
      closing_mps: Number($("dirSpawnClosingMps").value || 0),
      body_id: activeLocalBodyId(),
      position_m: [Number($("dirSpawnCoordX").value || 750000), Number($("dirSpawnCoordY").value || 0), 0],
      broadcast_transponder: $("dirSpawnTransponder").checked,
    };
    const customId = $("dirSpawnId").value.trim();
    if (customId) payload.entity_id = customId;

    const res = await bridge().apiCall("POST", "/api/v2/admin/director/spawn", payload);
    if (!res.ok) {
      setDirToast(`Spawn rejected (${res.status}): ${res.data?.error || res.data?.reason || "error"}`, true);
      return;
    }
    const spawnedId = res.data.entity_id || res.data.ship_id;
    selectedId = spawnedId;
    $("dirSpawnId").value = "";
    setDirToast(`Spawned ${payload.entity_kind} '${spawnedId}' (${payload.broadcast_transponder ? "PUBLIC" : "DARK FOW"})!`);
    await refreshDirectorState();
  });

  // 2A. Transmit Live Radio Hail
  $("dirSendHailBtn")?.addEventListener("click", async () => {
    const choices = [];
    const c1 = $("dirHailChoice1").value.trim();
    const c2 = $("dirHailChoice2").value.trim();
    if (c1) choices.push({ id: "choice_1", label: c1 });
    if (c2) choices.push({ id: "choice_2", label: c2 });

    const res = await bridge().apiCall("POST", "/api/v2/admin/director/hail", {
      action_kind: "radio_hail",
      speaker: $("dirHailSpeaker").value.trim() || "SECTOR DIRECTOR",
      target_ship_id: $("dirHailTargetShip").value || "ALL_PLAYERS",
      text: $("dirHailText").value.trim(),
      choices,
      respect_light_delay: $("dirHailLightDelay").checked,
    });
    if (!res.ok) {
      setDirToast(`Hail failed (${res.status}): ${res.data?.error || "error"}`, true);
      return;
    }
    setDirToast(`Transmitted live radio hail from '${$("dirHailSpeaker").value.trim()}'.`);
    await refreshDirectorState();
  });

  // 2B. Post Emergency Director Contract
  $("dirPostContractBtn")?.addEventListener("click", async () => {
    const res = await bridge().apiCall("POST", "/api/v2/admin/director/hail", {
      action_kind: "contract",
      title: $("dirCtrTitle").value.trim() || "DIRECTOR PRIORITY RUN",
      commodity_id: $("dirCtrCommodity").value,
      source_station_id: $("dirCtrSource").value,
      dest_station_id: $("dirCtrDest").value,
      quantity_kg: Number($("dirCtrQty").value || 250),
      reward_cr: Number($("dirCtrReward").value || 1500),
    });
    if (!res.ok) {
      setDirToast(`Contract rejected (${res.status}): ${res.data?.error || "error"}`, true);
      return;
    }
    setDirToast(`Posted priority contract '${res.data.contract?.contract_id || "ok"}' (Treasury escrow conserved).`);
    await refreshDirectorState();
  });

  // 3A. Ship Fault buttons
  document.querySelectorAll("[data-ship-fault]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const fk = btn.dataset.shipFault;
      const sid = $("dirFaultShip").value;
      const sev = Number($("dirFaultSeverity").value || 0.5);
      const res = await bridge().apiCall("POST", "/api/v2/admin/director/fault", {
        target_type: "ship",
        ship_id: sid,
        fault_kind: fk,
        severity: sev,
      });
      if (!res.ok) {
        setDirToast(`Fault injection failed (${res.status}): ${res.data?.error || "error"}`, true);
        return;
      }
      setDirToast(`Ship '${sid}': ${res.data.detail || fk}`);
      await refreshDirectorState();
    });
  });

  // 3B. Station Shortage / Resupply
  const sendStationFault = async (faultKind) => {
    const stId = $("dirFaultStation").value;
    const commId = $("dirFaultCommodity").value;
    const res = await bridge().apiCall("POST", "/api/v2/admin/director/fault", {
      target_type: "station",
      station_id: stId,
      commodity_id: commId,
      fault_kind: faultKind,
      severity: Number($("dirFaultSeverity").value || 0.6),
    });
    if (!res.ok) {
      setDirToast(`Station stock drill failed (${res.status}): ${res.data?.error || "error"}`, true);
      return;
    }
    setDirToast(`Station '${stId}' ${commId}: ${res.data.before_units} -> ${res.data.after_units} (conserved).`);
    await refreshDirectorState();
  };
  $("dirStationShortageBtn")?.addEventListener("click", () => sendStationFault("station_shortage"));
  $("dirStationResupplyBtn")?.addEventListener("click", () => sendStationFault("station_resupply"));

  // 4A. NPC Order
  $("dirIssueNpcOrderBtn")?.addEventListener("click", async () => {
    const eid = $("dirNpcSelect").value;
    if (!eid) {
      setDirToast("No NPC or spawned contact available to retask.", true);
      return;
    }
    const task = $("dirNpcTask").value;
    const res = await bridge().apiCall("POST", "/api/v2/admin/director/npc-order", {
      order_kind: "retask_npc",
      entity_id: eid,
      task,
      target_ship_id: $("dirNpcTargetShip").value,
      station_id: $("dirNpcTargetStation").value,
    });
    if (!res.ok) {
      setDirToast(`NPC order failed (${res.status}): ${res.data?.error || "error"}`, true);
      return;
    }
    setDirToast(`Issued '${task}' order to '${eid}'.`);
    await refreshDirectorState();
  });

  // 4B. Create Named Rollback Bookmark
  $("dirCreateBookmarkBtn")?.addEventListener("click", async () => {
    const lbl = $("dirBookmarkLabel").value.trim() || "GM Checkpoint";
    const res = await bridge().apiCall("POST", "/api/v2/admin/director/bookmark", {
      action: "create",
      label: lbl,
    });
    if (!res.ok) {
      setDirToast(`Bookmark failed (${res.status}): ${res.data?.error || "error"}`, true);
      return;
    }
    setDirToast(`Created rollback bookmark '${res.data.bookmark?.bookmark_id}' (${lbl})!`);
    await refreshDirectorState();
  });

  // Interactive 2D God-View Canvas (pan, wheel zoom, click to select or pick spawn coords)
  const cvs = $("directorGodCanvas");
  if (cvs) {
    cvs.addEventListener("pointerdown", (ev) => {
      isPanning = true;
      panMoved = false;
      const rect = cvs.getBoundingClientRect();
      panStart = {
        x: ((ev.clientX - rect.left) / rect.width) * cvs.width,
        y: ((ev.clientY - rect.top) / rect.height) * cvs.height,
      };
      cvs.setPointerCapture(ev.pointerId);
    });
    cvs.addEventListener("pointermove", (ev) => {
      if (!isPanning) return;
      const rect = cvs.getBoundingClientRect();
      const px = ((ev.clientX - rect.left) / rect.width) * cvs.width;
      const py = ((ev.clientY - rect.top) / rect.height) * cvs.height;
      const dx = px - panStart.x;
      const dy = py - panStart.y;
      if (Math.hypot(dx, dy) > 3) panMoved = true;
      camCenter.x -= dx * camMetersPerPx;
      camCenter.y += dy * camMetersPerPx;
      panStart = { x: px, y: py };
      drawGodCanvas();
    });
    const finishPointer = (ev) => {
      if (!isPanning) return;
      isPanning = false;
      if (!panMoved && directorState) {
        const rect = cvs.getBoundingClientRect();
        const px = ((ev.clientX - rect.left) / rect.width) * cvs.width;
        const py = ((ev.clientY - rect.top) / rect.height) * cvs.height;
        let hit = null;
        let bestD = 18;
        for (const it of collectVisibleMapItems()) {
          const pt = worldToCanvas(it.x, it.y, cvs.width, cvs.height);
          const d = Math.hypot(pt.px - px, pt.py - py);
          if (d < bestD) {
            bestD = d;
            hit = it;
          }
        }
        if (hit) {
          selectedId = hit.id;
          if (hit.kind === "player" && $("dirFaultShip")) $("dirFaultShip").value = hit.id;
          if ((hit.kind === "hostile" || hit.kind === "spawn" || hit.kind === "npc") && $("dirNpcSelect")) {
            $("dirNpcSelect").value = hit.id;
          }
          setDirToast(`Selected '${hit.id}' (${hit.kind.toUpperCase()}) on God-View map.`);
          drawGodCanvas();
        } else {
          const wpt = canvasToWorld(px, py, cvs.width, cvs.height);
          $("dirSpawnCoordX").value = String(Math.round(wpt.wx));
          $("dirSpawnCoordY").value = String(Math.round(wpt.wy));
          $("dirSpawnPlacement").value = "coordinates";
          setDirToast(`Picked spawn coordinates [${Math.round(wpt.wx)}, ${Math.round(wpt.wy)}] m.`);
        }
      }
    };
    cvs.addEventListener("pointerup", finishPointer);
    cvs.addEventListener("pointercancel", () => { isPanning = false; });
    cvs.addEventListener("wheel", (ev) => {
      ev.preventDefault();
      const factor = ev.deltaY > 0 ? 1.2 : 0.83;
      camMetersPerPx = Math.max(2.0, Math.min(2e10, camMetersPerPx * factor));
      drawGodCanvas();
    }, { passive: false });
  }
}

window.__ssv3LiveDirector = {
  onCatalogueUpdated(cat) {
    populateCatalogueOptions(cat);
  },
  async onAuthChanged() {
    if (!$("directorMain")?.classList.contains("hidden")) {
      autoFitNeeded = true;
      await refreshDirectorState();
    }
  },
  async onActivated() {
    const cat = bridge()?.getCatalogue();
    if (cat) populateCatalogueOptions(cat);
    autoFitNeeded = true;
    await refreshDirectorState();
  },
};

wireDirectorEvents();
const initHash = new URLSearchParams(window.location.hash ? window.location.hash.slice(1) : "");
const initQuery = new URLSearchParams(window.location.search);
if ((initHash.get("suite") || initQuery.get("suite")) === "cs04") {
  setTimeout(() => $("suiteTabCs04")?.click(), 80);
}
