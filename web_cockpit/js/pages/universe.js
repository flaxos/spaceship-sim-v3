// Persistent Universe Web Station (/universe) — REST /api/v2 + RFC-6455 /ws/v2/stream (PU-07)

const CERES_R_M = 469_730.0;
const LOW_R_M = 700_000.0;
const HIGH_R_M = 1_000_000.0;

const STORAGE_TOKEN_KEY = "pu_ceres_bearer_token";
const STORAGE_SHIP_KEY = "pu_ceres_ship_id";
const urlParams = new URLSearchParams(window.location.search);
let token = urlParams.get("token") || window.localStorage.getItem(STORAGE_TOKEN_KEY) || "";
let activeShipId = urlParams.get("ship") || window.localStorage.getItem(STORAGE_SHIP_KEY) || "";
if (urlParams.get("token")) {
  try {
    window.localStorage.setItem(STORAGE_TOKEN_KEY, token);
    if (activeShipId) window.localStorage.setItem(STORAGE_SHIP_KEY, activeShipId);
    // Clean token out of visible address bar after saving locally!
    const cleanUrl = window.location.pathname;
    window.history.replaceState({}, "", cleanUrl);
  } catch (_e) {}
}
let latestState = null;
let latestCatalogue = null;
let candidates = [];
let selectedCandidate = null;
let lastPreviewHash = null;
let pollTimer = null;

const $ = (id) => document.getElementById(id);

function mkEl(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "className") node.className = v;
    else if (k === "textContent") node.textContent = v;
    else if (k === "style") node.setAttribute("style", v);
    else if (k === "onClick") node.addEventListener("click", v);
    else node.setAttribute(k, v);
  }
  for (const ch of children) {
    node.append(typeof ch === "string" ? document.createTextNode(ch) : ch);
  }
  return node;
}

if (token) {
  $("puTokenInput").value = token;
  if ($("puSignOutBtn")) $("puSignOutBtn").style.display = "inline-flex";
}

async function api(path, { method = "GET", body = null } = {}) {
  const headers = {};
  if (token) headers["Authorization"] = `Bearer ${token}`;
  if (body !== null) headers["Content-Type"] = "application/json";
  const resp = await fetch(path, { method, headers, body: body !== null ? JSON.stringify(body) : undefined });
  const data = await resp.json().catch(() => ({}));
  return { status: resp.status, data };
}

function fmtTime(s) {
  const n = Math.max(0, Number(s || 0));
  const h = Math.floor(n / 3600);
  const m = Math.floor((n % 3600) / 60);
  const sec = Math.floor(n % 60);
  return h > 0 ? `${h}h ${m}m ${sec}s` : `${m}m ${sec}s`;
}

function drawCeresMap() {
  const canvas = $("ceresCanvas");
  const ctx = canvas.getContext("2d");
  const W = canvas.width;
  const H = canvas.height;
  ctx.clearRect(0, 0, W, H);

  const cx = W * 0.5;
  const cy = H * 0.5;
  const scale = (Math.min(W, H) * 0.42) / 1_150_000.0; // fits 1,000 km + margin

  // Subtle range grid
  ctx.strokeStyle = "rgba(114, 212, 232, 0.14)";
  ctx.lineWidth = 1;
  for (const r of [LOW_R_M, HIGH_R_M]) {
    ctx.beginPath();
    ctx.arc(cx, cy, r * scale, 0, Math.PI * 2);
    ctx.stroke();
  }

  // Dawn Ceres body (469.73 km)
  const rCeres = CERES_R_M * scale;
  const grad = ctx.createRadialGradient(cx - rCeres * 0.3, cy - rCeres * 0.3, rCeres * 0.1, cx, cy, rCeres);
  grad.addColorStop(0, "#7f8c9b");
  grad.addColorStop(0.7, "#3a4554");
  grad.addColorStop(1, "#18202c");
  ctx.fillStyle = grad;
  ctx.beginPath();
  ctx.arc(cx, cy, rCeres, 0, Math.PI * 2);
  ctx.fill();
  ctx.strokeStyle = "rgba(180, 210, 235, 0.5)";
  ctx.stroke();

  ctx.fillStyle = "#c8ddf0";
  ctx.font = "bold 12px monospace";
  ctx.textAlign = "center";
  ctx.fillText("1 CERES", cx, cy - 3);
  ctx.fillStyle = "#8ca8c4";
  ctx.font = "11px monospace";
  ctx.fillText("R = 469.7 km", cx, cy + 12);

  // Orbit labels
  ctx.textAlign = "left";
  ctx.fillStyle = "rgba(141, 228, 221, 0.78)";
  ctx.fillText("LOW DEPOT · 700 km", cx + LOW_R_M * scale + 6, cy - 4);
  ctx.fillStyle = "rgba(255, 200, 102, 0.82)";
  ctx.fillText("HIGH DEPOT · 1,000 km", cx + HIGH_R_M * scale + 6, cy + 14);

  // Draw moving depots from current sim time using exact circular motion n = sqrt(GM/r^3)
  const simS = latestState ? Number(latestState.clock?.sim_time_ns || 0) / 1e9 : 0;
  const gm = 62.62905e9;
  const depots = [
    { id: "ceres_low_depot", name: "LOW DEPOT", r: LOW_R_M, m0: 0, color: "#62f5a8" },
    { id: "ceres_high_depot", name: "HIGH DEPOT", r: HIGH_R_M, m0: (38.9426 * Math.PI) / 180, color: "#ffb84d" },
  ];
  for (const d of depots) {
    const n = Math.sqrt(gm / (d.r ** 3));
    const ang = d.m0 + n * simS;
    const px = cx + Math.cos(ang) * d.r * scale;
    const py = cy - Math.sin(ang) * d.r * scale;
    ctx.fillStyle = d.color;
    ctx.fillRect(px - 5, py - 5, 10, 10);
    ctx.font = "bold 11px monospace";
    ctx.fillText(d.name, px + 9, py + 4);
  }

  // Draw active or selected trajectory transfer arc
  const samples = selectedCandidate?.trajectory_samples || [];
  if (samples.length > 1) {
    ctx.strokeStyle = "#62f5a8";
    ctx.setLineDash([5, 4]);
    ctx.lineWidth = 2;
    ctx.beginPath();
    samples.forEach((pt, idx) => {
      const px = cx + pt.r_m[0] * scale;
      const py = cy - pt.r_m[1] * scale;
      if (idx === 0) ctx.moveTo(px, py);
      else ctx.lineTo(px, py);
    });
    ctx.stroke();
    ctx.setLineDash([]);
  }

  // Draw player ship position & velocity vector
  const orb = latestState?.orbital_state;
  if (orb && Array.isArray(orb.position_m)) {
    const sx = cx + orb.position_m[0] * scale;
    const sy = cy - orb.position_m[1] * scale;
    // Velocity vector
    const vx = orb.velocity_mps[0] || 0;
    const vy = orb.velocity_mps[1] || 0;
    const vmag = Math.hypot(vx, vy) || 1;
    ctx.strokeStyle = "#4fe3ff";
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(sx, sy);
    ctx.lineTo(sx + (vx / vmag) * 28, sy - (vy / vmag) * 28);
    ctx.stroke();

    ctx.fillStyle = "#ffffff";
    ctx.beginPath();
    ctx.arc(sx, sy, 5.5, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = "#4fe3ff";
    ctx.stroke();
    ctx.fillStyle = "#eef4ff";
    ctx.font = "bold 12px monospace";
    ctx.fillText(orb.ship_id.toUpperCase(), sx + 10, sy - 8);
  }
}

function renderState() {
  if (!latestState) return;
  const clk = latestState.clock || {};
  const simS = Number(clk.sim_time_ns || 0) / 1e9;
  $("puClockPill").textContent = `T+${fmtTime(simS)} · ${clk.paused ? "PAUSED" : `${clk.rate_num || 1}x`}`;
  $("puFramePill").textContent = latestState.orbital_state?.frame_id || latestState.frame?.id || "BCI:ceres";

  const orb = latestState.orbital_state || {};
  const eng = orb.engineering || {};
  const abs = latestState.absence_summary || {};
  const ap = latestState.active_plan;

  const rMag = orb.position_m ? Math.hypot(...orb.position_m) : 0;
  const vMag = orb.velocity_mps ? Math.hypot(...orb.velocity_mps) : 0;
  const altKm = Math.max(0, (rMag - CERES_R_M) / 1000);

  $("puAbsenceHeadline").textContent =
    `SHIP ${String(latestState.ship_id || "").toUpperCase()} · MODE ${orb.fidelity || "ACTIVE"} · PLAN ${abs.plan_status || "NONE"} (${abs.plan_phase || "IDLE"})` +
    (orb.docked_station_id ? ` · DOCKED AT ${orb.docked_station_id.toUpperCase()}` : ` · ALT ${(altKm).toFixed(1)} km`);
  $("puAbsenceStats").textContent =
    `IMPULSE ${(abs.delivered_impulse_n_s || 0).toFixed(0)} N·s · FUEL USED ${(abs.consumed_propellant_kg || 0).toFixed(1)} kg` +
    (abs.eta_s != null ? ` · ETA ${fmtTime(abs.eta_s)}` : "");

  $("puPlanStatusPill").textContent = ap ? `${ap.status} · ${ap.progress?.phase || ""}` : (abs.plan_status || "IDLE");
  $("puDockPill").textContent = orb.docked_station_id ? `DOCKED · ${orb.docked_station_id}` : "IN ORBIT";

  const kvs = [
    ["SHIP / MODE", `${latestState.ship_id} · ${orb.fidelity || "?"}`, "teal"],
    ["ORBITAL RADIUS", `${(rMag / 1000).toFixed(2)} km (ALT ${altKm.toFixed(1)} km)`, "teal"],
    ["ORBITAL SPEED", `${vMag.toFixed(2)} m/s`, "amber"],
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
  $("puEventLog").replaceChildren(...(evs.length
    ? evs.slice().reverse().map((e) =>
        mkEl("div", {},
          `[T+${fmtTime(Number(e.epoch_ns || 0) / 1e9)}] `,
          mkEl("strong", { textContent: String(e.kind || "") }),
          ` ${JSON.stringify(e.payload || {})}`
        )
      )
    : [mkEl("div", { textContent: "No voyage events recorded yet. Compute and approve a Ceres orbital transfer plan to depart." })]
  ));

  drawCeresMap();
}

function renderCandidates() {
  const box = $("puCandList");
  if (!candidates.length) {
    box.replaceChildren(
      mkEl("div", {
        className: "mono",
        style: "font-size:12px;color:#8ca8c4;",
        textContent: "Click COMPUTE TRANSFER PLANS to solve finite-burn Lambert routes to the moving destination depot.",
      })
    );
    $("puApproveBtn").disabled = true;
    return;
  }
  box.replaceChildren(...candidates.map((c, idx) =>
    mkEl("div", { className: `pu-cand-card ${selectedCandidate?.plan_id === c.plan_id ? "selected" : ""}` },
      mkEl("div", {},
        mkEl("div", { style: "font-weight:700;color:#eef4ff;", textContent: `${c.profile_name} · TOF ${fmtTime(c.tof_s)}` }),
        mkEl("div", {
          className: "mono",
          style: "font-size:12px;color:#9ab6d1;",
          textContent: `Δv ${c.total_dv_mps.toFixed(1)} m/s · Fuel ${c.estimated_propellant_kg.toFixed(1)} kg · Reserve ${c.fuel_reserve_after_kg.toFixed(1)} kg`,
        })
      ),
      mkEl("button", {
        className: "btn teal",
        type: "button",
        textContent: "SELECT",
        onClick: async () => {
          selectedCandidate = candidates[idx];
          const tr = await api(`/api/v2/plans/${selectedCandidate.plan_id}/trajectory?page=0`);
          if (tr.status === 200) selectedCandidate.trajectory_samples = tr.data.samples || [];
          renderCandidates();
          drawCeresMap();
        },
      })
    )
  ));
  $("puApproveBtn").disabled = !selectedCandidate;
}

async function refreshAll() {
  const ready = await api("/ready");
  $("puReadyPill").textContent = ready.data.ready ? `READY · ${ready.data.lifecycle}` : `UNAVAILABLE · ${ready.data.lifecycle || ready.status}`;
  $("puReadyPill").className = `pill ${ready.data.ready ? "green" : "amber"}`;
  if (!token) return;

  if (!activeShipId) {
    const sh = await api("/api/v2/ships");
    if (sh.status === 200 && sh.data.ships?.length) {
      activeShipId = sh.data.ships[0].ship_id;
    }
  }
  if (!activeShipId) return;

  const st = await api(`/api/v2/ships/${activeShipId}/state`);
  if (st.status === 200) {
    latestState = st.data;
    renderState();
    const dockSt = latestState.orbital_state?.docked_station_id;
    if (dockSt) {
      const sv = await api(`/api/v2/stations/${dockSt}/services`);
      if (sv.status === 200 && sv.data.stock) {
        const s = sv.data.stock;
        $("puStationStock").textContent = `${dockSt.toUpperCase()} STOCK: Main Fuel ${s.main_fuel_kg.toFixed(1)} kg · RCS ${s.rcs_fuel_kg.toFixed(1)} kg · Repair Parts ${s.repair_units.toFixed(1)}`;
      }
    }
  }
}

$("puConnectBtn").addEventListener("click", async () => {
  token = $("puTokenInput").value.trim();
  activeShipId = "";
  try {
    if (token) window.localStorage.setItem(STORAGE_TOKEN_KEY, token);
  } catch (_e) {}
  if ($("puSignOutBtn")) $("puSignOutBtn").style.display = token ? "inline-flex" : "none";
  await refreshAll();
  if (!pollTimer) pollTimer = setInterval(refreshAll, 1000);
});

if ($("puSignOutBtn")) {
  $("puSignOutBtn").addEventListener("click", () => {
    token = "";
    activeShipId = "";
    latestState = null;
    candidates = [];
    selectedCandidate = null;
    try {
      window.localStorage.removeItem(STORAGE_TOKEN_KEY);
      window.localStorage.removeItem(STORAGE_SHIP_KEY);
    } catch (_e) {}
    $("puTokenInput").value = "";
    $("puSignOutBtn").style.display = "none";
    $("puAbsenceHeadline").textContent = "Signed out. Paste an Account Bearer Token or click OPEN WEB UI from Godot MainMenu to reconnect.";
    $("puAbsenceStats").textContent = "";
    renderCandidates();
    drawCeresMap();
  });
}

$("puPlanBtn").addEventListener("click", async () => {
  if (!activeShipId) return;
  const dest = $("puDestSelect").value;
  const res = await api(`/api/v2/ships/${activeShipId}/plans`, {
    method: "POST",
    body: { dest_station_id: dest, dest_berth_id: "berth_alpha" },
  });
  if (res.status === 200 && res.data.candidates) {
    candidates = res.data.candidates;
    selectedCandidate = candidates.find((c) => c.profile_name === "BALANCED") || candidates[0];
    if (selectedCandidate) {
      const tr = await api(`/api/v2/plans/${selectedCandidate.plan_id}/trajectory?page=0`);
      if (tr.status === 200) selectedCandidate.trajectory_samples = tr.data.samples || [];
    }
    renderCandidates();
    drawCeresMap();
  }
});

$("puApproveBtn").addEventListener("click", async () => {
  if (!selectedCandidate) return;
  const res = await api(`/api/v2/plans/${selectedCandidate.plan_id}/approve`, {
    method: "POST",
    body: { candidate_hash: selectedCandidate.candidate_hash, allow_offline_execution: true },
  });
  $("puAdminMsg").textContent = res.status === 200 ? `APPROVED ${selectedCandidate.profile_name} · Offline autonomy active` : `APPROVE FAILED: ${res.data.reason || res.status}`;
  await refreshAll();
});

for (const [id, action] of [["puHoldBtn", "hold"], ["puResumeBtn", "resume"], ["puCutBtn", "cut"], ["puAbortBtn", "abort"]]) {
  $(id).addEventListener("click", async () => {
    const pid = latestState?.active_plan?.plan_id || selectedCandidate?.plan_id;
    if (!pid) return;
    const res = await api(`/api/v2/plans/${pid}/actions`, { method: "POST", body: { action } });
    $("puAdminMsg").textContent = `PLAN ${action.toUpperCase()}: ${res.data.status || res.data.reason || res.status}`;
    await refreshAll();
  });
}

for (const [id, service, amount] of [["puRefuelBtn", "refuel_main", 150], ["puRcsBtn", "refuel_rcs", 30], ["puRepairBtn", "repair_hull", 0]]) {
  $(id).addEventListener("click", async () => {
    if (!activeShipId) return;
    const res = await api(`/api/v2/ships/${activeShipId}/services`, { method: "POST", body: { service, amount_kg: amount } });
    $("puAdminMsg").textContent = res.status === 200 ? `SERVICE ${service.toUpperCase()} OK` : `SERVICE DENIED: ${res.data.reason || res.status}`;
    await refreshAll();
  });
}

document.querySelectorAll("[data-rate]").forEach((btn) => {
  btn.addEventListener("click", async () => {
    const r = Number(btn.dataset.rate);
    const body = r === 0 ? { action: "pause" } : { action: "resume", rate_num: r, rate_den: 1 };
    const res = await api("/api/v2/admin/clock", { method: "POST", body });
    $("puAdminMsg").textContent = `CLOCK ${r}x: ${res.status === 200 ? "OK" : (res.data.error || res.status)}`;
    await refreshAll();
  });
});

$("puPrevFreezeBtn").addEventListener("click", async () => {
  const res = await api("/api/v2/admin/recovery/preview", { method: "POST", body: { mode: "FREEZE" } });
  lastPreviewHash = res.data.preview_hash || null;
  $("puCommitRecBtn").disabled = !lastPreviewHash;
  $("puAdminMsg").textContent = lastPreviewHash ? `PREVIEW FREEZE READY (${lastPreviewHash.slice(0, 12)})` : `PREVIEW ERR: ${res.data.reason || res.data.error}`;
});

$("puPrevAdvBtn").addEventListener("click", async () => {
  const res = await api("/api/v2/admin/recovery/preview", { method: "POST", body: { mode: "ADVANCE", duration_ns: 60 * 1e9 } });
  lastPreviewHash = res.data.preview_hash || null;
  $("puCommitRecBtn").disabled = !lastPreviewHash;
  $("puAdminMsg").textContent = lastPreviewHash ? `PREVIEW ADVANCE 60s READY (${lastPreviewHash.slice(0, 12)})` : `PREVIEW ERR: ${res.data.reason || res.data.error}`;
});

$("puCommitRecBtn").addEventListener("click", async () => {
  if (!lastPreviewHash) return;
  const res = await api("/api/v2/admin/recovery/commit", { method: "POST", body: { preview_hash: lastPreviewHash } });
  $("puAdminMsg").textContent = res.status === 200 ? `RECOVERY COMMITTED (GEN ${res.data.generation})` : `COMMIT ERR: ${res.data.reason || res.status}`;
  lastPreviewHash = null;
  $("puCommitRecBtn").disabled = true;
  await refreshAll();
});

renderCandidates();
drawCeresMap();
if (token) {
  refreshAll();
  pollTimer = setInterval(refreshAll, 1000);
}
