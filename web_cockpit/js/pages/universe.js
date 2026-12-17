// Persistent Universe Web Station (/universe) — REST /api/v2 + RFC-6455 /ws/v2/stream (PU-07)

const CERES_R_M = 469_730.0;
const LOW_R_M = 700_000.0;
const HIGH_R_M = 1_000_000.0;
const CERES_GM = 62.62905e9;

const STORAGE_TOKEN_KEY = "pu_ceres_bearer_token";
const STORAGE_ADMIN_KEY = "pu_ceres_admin_token";
const STORAGE_SHIP_KEY = "pu_ceres_ship_id";
const STORAGE_ROLES_KEY = "pu_ceres_role_accounts";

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

if (incomingToken || incomingAdmin || incomingShip) {
  if (incomingToken) saveStorage(STORAGE_TOKEN_KEY, incomingToken);
  if (incomingAdmin) saveStorage(STORAGE_ADMIN_KEY, incomingAdmin);
  if (incomingShip) saveStorage(STORAGE_SHIP_KEY, incomingShip);
  try {
    window.history.replaceState({}, "", window.location.pathname);
  } catch (_e) {}
}

let latestUniverse = null;
let latestState = null;
let latestStandingOrders = null;
let candidates = [];
let selectedCandidate = null;
let activeTrajPlanId = "";
let activeTrajSamples = [];
let lastPreviewHash = null;
let pollTimer = null;
let wsConn = null;
let wsPollTimer = null;
let wsLive = false;
let authRejected = false;
let lastAutoDockId = "";
let standingOrdersDirty = false;
let sessionSeq = 0;
let refreshController = null;
let latestRev = -1;
let latestLifecycle = "";
let pollTickCount = 0;
let lastEventSig = "";
let lastCandSig = "";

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

function showAuthBanner(title, text, { isError = false, visible = true } = {}) {
  const box = $("puAuthAlert");
  if (!box) return;
  box.hidden = !visible;
  box.className = isError ? "pu-auth-alert" : "pu-auth-alert info";
  $("puAuthAlertTitle").textContent = title;
  $("puAuthAlertText").textContent = text;
  $("puTokenInput").setAttribute("aria-invalid", isError ? "true" : "false");
}

function setStatusMsg(msg, isError = false) {
  const el = $("puAdminMsg");
  if (!el) return;
  el.textContent = msg;
  el.style.color = isError ? "#ff8066" : "#62f5a8";
}

function refreshAdminCapPill() {
  const pill = $("puAdminCapPill");
  if (!pill) return;
  const hasAdm = Boolean(adminToken || latestUniverse?.principal?.role === "ADMIN");
  pill.textContent = hasAdm ? "ADMIN READY" : "CAPTAIN ONLY";
  pill.className = `pill mono ${hasAdm ? "green" : "muted"}`;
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

async function api(path, { method = "GET", body = null, useAdmin = false, signal = undefined } = {}) {
  const headers = {};
  const tok = useAdmin && adminToken ? adminToken : token;
  if (tok) headers["Authorization"] = `Bearer ${tok}`;
  if (body !== null) headers["Content-Type"] = "application/json";
  try {
    const resp = await fetch(path, { method, headers, signal, body: body !== null ? JSON.stringify(body) : undefined });
    const data = await resp.json().catch(() => ({}));
    return { status: resp.status, data };
  } catch (err) {
    if (err?.name === "AbortError") {
      return { status: 0, aborted: true, data: {} };
    }
    return { status: 0, data: { error: "network_error", message: String(err?.message || err) } };
  }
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

function confirmDestructiveAction(title, message) {
  const dlg = $("puConfirmDialog");
  if (!dlg || typeof dlg.showModal !== "function") {
    return Promise.resolve(true);
  }
  if (typeof activeConfirmCleanup === "function") {
    activeConfirmCleanup();
  }
  $("puConfirmTitle").textContent = title;
  $("puConfirmMsg").textContent = message;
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

function drawCeresMap() {
  const canvas = $("ceresCanvas");
  const { ctx, W, H } = setupCanvasHiDpi(canvas);
  ctx.clearRect(0, 0, W, H);

  const cx = W * 0.5;
  const cy = H * 0.5;
  const scale = (Math.min(W, H) * 0.42) / 1_150_000.0;

  // Polar reference axes
  ctx.strokeStyle = "rgba(114, 212, 232, 0.12)";
  ctx.lineWidth = 1;
  const maxR = HIGH_R_M * scale * 1.08;
  ctx.beginPath();
  ctx.moveTo(cx - maxR, cy);
  ctx.lineTo(cx + maxR, cy);
  ctx.moveTo(cx, cy - maxR);
  ctx.lineTo(cx, cy + maxR);
  ctx.stroke();

  // Concentric depot orbital tracks
  ctx.strokeStyle = "rgba(98, 245, 168, 0.30)";
  ctx.lineWidth = 1.4;
  ctx.beginPath();
  ctx.arc(cx, cy, LOW_R_M * scale, 0, Math.PI * 2);
  ctx.stroke();

  ctx.strokeStyle = "rgba(255, 184, 77, 0.30)";
  ctx.beginPath();
  ctx.arc(cx, cy, HIGH_R_M * scale, 0, Math.PI * 2);
  ctx.stroke();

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
  ctx.strokeStyle = "rgba(180, 210, 235, 0.55)";
  ctx.lineWidth = 1.6;
  ctx.stroke();

  ctx.fillStyle = "#eef4ff";
  ctx.font = "bold 12px monospace";
  ctx.textAlign = "center";
  ctx.fillText("1 CERES", cx, cy - 3);
  ctx.fillStyle = "#9ab6d1";
  ctx.font = "11px monospace";
  ctx.fillText("R = 469.7 km", cx, cy + 12);

  // Orbit labels placed cleanly at 6 o'clock so they never collide with B1 or depots at 0 deg
  ctx.textAlign = "center";
  ctx.fillStyle = "rgba(98, 245, 168, 0.88)";
  ctx.fillText("LOW · 700 km", cx, cy + LOW_R_M * scale - 6);
  ctx.fillStyle = "rgba(255, 184, 77, 0.90)";
  ctx.fillText("HIGH · 1,000 km", cx, cy + HIGH_R_M * scale + 14);
  ctx.textAlign = "left";

  // Moving orbital depots
  const simS = Number(latestState?.clock?.sim_time_ns || latestUniverse?.clock?.sim_time_ns || 0) / 1e9;
  const depots = [
    { id: "ceres_low_depot", name: "LOW DEPOT", r: LOW_R_M, m0: 0, color: "#62f5a8" },
    { id: "ceres_high_depot", name: "HIGH DEPOT", r: HIGH_R_M, m0: (38.9426 * Math.PI) / 180, color: "#ffb84d" },
  ];
  for (const d of depots) {
    const n = Math.sqrt(CERES_GM / (d.r ** 3));
    const ang = d.m0 + n * simS;
    const px = cx + Math.cos(ang) * d.r * scale;
    const py = cy - Math.sin(ang) * d.r * scale;
    ctx.fillStyle = d.color;
    ctx.fillRect(px - 5, py - 5, 10, 10);
    ctx.strokeStyle = d.color;
    ctx.globalAlpha = 0.45;
    ctx.beginPath();
    ctx.arc(px, py, 9, 0, Math.PI * 2);
    ctx.stroke();
    ctx.globalAlpha = 1.0;
    ctx.font = "bold 11px monospace";
    ctx.fillText(d.name, px + 11, py + 4);
  }

  // Active or selected trajectory arc with B1/B2 burn nodes
  const samples = (selectedCandidate?.trajectory_samples?.length ? selectedCandidate.trajectory_samples : activeTrajSamples) || [];
  if (samples.length > 1) {
    ctx.strokeStyle = "#62f5a8";
    ctx.setLineDash([6, 4]);
    ctx.lineWidth = 2.2;
    ctx.beginPath();
    samples.forEach((pt, idx) => {
      const px = cx + pt.r_m[0] * scale;
      const py = cy - pt.r_m[1] * scale;
      if (idx === 0) ctx.moveTo(px, py);
      else ctx.lineTo(px, py);
    });
    ctx.stroke();
    ctx.setLineDash([]);

    const b1 = samples[0];
    const b2 = samples[samples.length - 1];
    for (const [pt, lbl, col] of [[b1, "B1", "#62f5a8"], [b2, "B2", "#ffb84d"]]) {
      const bx = cx + pt.r_m[0] * scale;
      const by = cy - pt.r_m[1] * scale;
      ctx.fillStyle = col;
      ctx.beginPath();
      ctx.arc(bx, by, 4.5, 0, Math.PI * 2);
      ctx.fill();
      ctx.font = "bold 10px monospace";
      ctx.fillText(lbl, bx + 7, by - 5);
    }
  }

  // Player ship position, current altitude circle & velocity vector
  const orb = latestState?.orbital_state;
  if (orb && Array.isArray(orb.position_m)) {
    const rShip = Math.hypot(orb.position_m[0], orb.position_m[1]);
    if (rShip > CERES_R_M) {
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
    ctx.fillStyle = "#eef4ff";
    ctx.font = "bold 12px monospace";
    ctx.fillText(String(orb.ship_id || activeShipId || "HESPER_01").toUpperCase(), sx + 12, sy - 8);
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
}

function renderSeats(seatOwners) {
  const row = $("puSeatsRow");
  if (!row) return;
  const seats = ["helm", "engineering", "ops", "tactical"];
  row.replaceChildren(...seats.map((seat) => {
    const owner = seatOwners?.[seat];
    return mkEl("span", {
      className: `pill mono ${owner ? "green" : "muted"}`,
      textContent: `${seat.toUpperCase()}: ${owner ? String(owner).split(":")[0] : "OPEN"}`,
    });
  }));
  const myAcct = String(latestUniverse?.principal?.account_id || "");
  const helmOwner = String(seatOwners?.helm || "");
  const mine = Boolean(myAcct && helmOwner && (helmOwner === myAcct || helmOwner.startsWith(`${myAcct}:`)));
  $("puClaimHelmBtn").disabled = mine;
  $("puClaimHelmBtn").textContent = helmOwner && !mine ? "TAKEOVER HELM SEAT" : "CLAIM HELM SEAT";
  $("puReleaseHelmBtn").disabled = !mine;
}

function renderGrants(data) {
  const box = $("puGrantsBox");
  const listEl = $("puGrantsList");
  const acctSel = $("puGrantAcctInput");
  if (!box || !listEl || !acctSel) return;
  if (!data?.can_manage) {
    box.hidden = true;
    return;
  }
  box.hidden = false;
  const grants = Array.isArray(data.grants) ? data.grants : [];
  listEl.replaceChildren(...(grants.length
    ? grants.map((g) => mkEl("span", { className: "pill mono" },
        `${g.account_id} (${g.role}) `,
        g.role === "OWNER" ? "" : mkEl("button", {
          type: "button",
          className: "btn danger",
          style: "padding:1px 6px;font-size:10px;min-block-size:24px;",
          "aria-label": `Revoke grant for ${g.account_id}`,
          textContent: "×",
          onClick: async () => {
            const res = await api(`/api/v2/ships/${activeShipId}/grants/${encodeURIComponent(g.grant_id)}`, { method: "DELETE" });
            setStatusMsg(res.status === 200 ? `Revoked ${g.account_id}` : `Revoke failed (${res.status})`, res.status !== 200);
            await refreshAll({ forceState: true });
          },
        })
      ))
    : [mkEl("span", { className: "pill muted", textContent: "OWNER ONLY" })]
  ));
  const members = Array.isArray(data.members) ? data.members : [];
  const prevVal = acctSel.value;
  acctSel.replaceChildren(...members.map((m) =>
    mkEl("option", { value: m.account_id, textContent: `${m.display_name || m.account_id} (${m.account_id})` })
  ));
  if (prevVal && [...acctSel.options].some((o) => o.value === prevVal)) {
    acctSel.value = prevVal;
  }
}

function renderState() {
  if (!latestState) return;
  updateClockUi(latestState.clock);
  $("puFramePill").textContent = latestState.orbital_state?.frame_id || latestState.frame?.id || "BCI:ceres";
  $("puShipPill").textContent = String(latestState.ship_id || activeShipId || "HESPER_01").toUpperCase();

  const orb = latestState.orbital_state || {};
  const eng = orb.engineering || {};
  const abs = latestState.absence_summary || {};
  const ap = latestState.active_plan;

  const rMag = orb.position_m ? Math.hypot(...orb.position_m) : 0;
  const vMag = orb.velocity_mps ? Math.hypot(...orb.velocity_mps) : 0;
  const altKm = Math.max(0, (rMag - CERES_R_M) / 1000);
  const periodMin = rMag > CERES_R_M ? ((2 * Math.PI * Math.sqrt((rMag ** 3) / CERES_GM)) / 60) : 0;

  const planStatus = String(ap?.status || abs.plan_status || "IDLE").toUpperCase();
  const planPhase = String(ap?.progress?.phase || abs.plan_phase || (orb.docked_station_id ? "DOCKED" : "IN_ORBIT")).toUpperCase();

  $("puAbsenceHeadline").textContent =
    `SHIP ${String(latestState.ship_id || "").toUpperCase()} · MODE ${orb.fidelity || "ACTIVE"} · PLAN ${planStatus} (${planPhase})` +
    (orb.docked_station_id ? ` · DOCKED AT ${orb.docked_station_id.toUpperCase()}` : ` · ALT ${altKm.toFixed(1)} km`);
  $("puAbsenceStats").textContent =
    `IMPULSE ${(abs.delivered_impulse_n_s || 0).toFixed(0)} N·s · FUEL USED ${(abs.consumed_propellant_kg || 0).toFixed(1)} kg` +
    (abs.eta_s != null ? ` · ETA ${fmtTime(abs.eta_s)}` : "");

  $("puPhaseLabel").textContent = `PHASE: ${planPhase} (${planStatus})`;
  $("puPhaseProgress").value = phaseProgressPct(planPhase, planStatus, ap?.progress?.pct ?? null);

  $("puPlanStatusPill").textContent = `${planStatus} · ${planPhase}`;
  $("puPlanStatusPill").className = `pill ${planStatus === "EXECUTING" ? "green" : (planStatus === "HOLDING" ? "amber" : "muted")}`;

  const hasActive = Boolean(ap && !["IDLE", "COMPLETED", "ABORTED"].includes(planStatus));
  const isHolding = planStatus === "HOLDING" || planStatus === "PAUSED";
  $("puHoldBtn").disabled = !hasActive || isHolding;
  $("puResumeBtn").disabled = !hasActive || !isHolding;
  $("puCutBtn").disabled = !hasActive;
  $("puAbortBtn").disabled = !hasActive;

  // Clear stale trajectory preview once plan finishes or aborts and user has no candidate selected
  if (!hasActive && !selectedCandidate && activeTrajSamples.length) {
    activeTrajPlanId = "";
    activeTrajSamples = [];
  }

  const dockId = orb.docked_station_id || "";
  $("puDockPill").textContent = dockId ? `DOCKED · ${dockId}` : "IN ORBIT";
  $("puDockPill").className = `pill ${dockId ? "green" : "muted"}`;
  $("puRefuelBtn").disabled = !dockId;
  $("puRcsBtn").disabled = !dockId;
  $("puRepairBtn").disabled = !dockId;

  // Smart destination auto-flip on arrival at a depot
  if (dockId && dockId !== lastAutoDockId) {
    lastAutoDockId = dockId;
    if (dockId === "ceres_low_depot") $("puDestSelect").value = "ceres_high_depot";
    else if (dockId === "ceres_high_depot") $("puDestSelect").value = "ceres_low_depot";
  } else if (!dockId) {
    lastAutoDockId = "";
  }

  renderSeats(latestState.seat_owners || {});

  const kvs = [
    ["SHIP / MODE", `${latestState.ship_id} · ${orb.fidelity || "?"}`, "teal"],
    ["ORBITAL RADIUS", `${(rMag / 1000).toFixed(2)} km (ALT ${altKm.toFixed(1)} km)`, "teal"],
    ["SPEED / PERIOD", `${vMag.toFixed(1)} m/s · T ${periodMin.toFixed(0)}m`, "amber"],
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
            mkEl("strong", { textContent: String(e.kind || "") }),
            ` ${JSON.stringify(e.payload || {})}`
          )
        )
      : [mkEl("div", { textContent: "No voyage events recorded yet. Compute and approve a Ceres orbital transfer plan to depart." })]
    ));
  }

  drawCeresMap();
}

function renderCandidates() {
  const box = $("puCandList");
  const sig = candidates.map((c) => c.plan_id).join(",") + "|" + (selectedCandidate?.plan_id || "");
  if (sig === lastCandSig && box.childElementCount > 0) {
    $("puApproveBtn").disabled = !selectedCandidate;
    return;
  }
  lastCandSig = sig;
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
        textContent: selectedCandidate?.plan_id === c.plan_id ? "SELECTED" : "SELECT",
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

function closeWs() {
  if (wsPollTimer) {
    clearInterval(wsPollTimer);
    wsPollTimer = null;
  }
  if (wsConn) {
    try { wsConn.close(); } catch (_e) {}
    wsConn = null;
  }
  wsLive = false;
  $("puStreamPill").textContent = "REST";
  $("puStreamPill").className = "pill muted mono";
}

function connectWs(shipId) {
  if (!token || !shipId || wsConn) return;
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
          wsLive = true;
          $("puStreamPill").textContent = "WS v4 LIVE";
          $("puStreamPill").className = "pill green mono";
          ws.send(JSON.stringify({ type: "subscribe", ship_id: shipId }));
          wsPollTimer = setInterval(() => {
            if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: "poll" }));
          }, 1200);
        } else if (msg.type === "keyframe" && msg.state) {
          const msgRev = Number(msg.revision ?? msg.state.entity_revision ?? msg.state.revision ?? -1);
          if (msgRev >= 0 && msgRev < latestRev) return;
          if (msgRev >= 0) latestRev = msgRev;
          latestState = msg.state;
          renderState();
        } else if (msg.type === "delta" && msg.changes && latestState) {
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
        } else if (msg.type === "auth_error" || msg.type === "session_revoked" || msg.type === "subscription_revoked") {
          setStatusMsg(`Stream disconnected (${msg.reason || msg.error || msg.type})`, true);
          closeWs();
          refreshAll({ forceState: true });
        }
      } catch (_e) {}
    });
    ws.addEventListener("close", () => {
      if (wsConn === ws) wsConn = null;
      if (wsPollTimer) {
        clearInterval(wsPollTimer);
        wsPollTimer = null;
      }
      wsLive = false;
      $("puStreamPill").textContent = "REST";
      $("puStreamPill").className = "pill muted mono";
    });
    ws.addEventListener("error", () => {
      closeWs();
    });
  } catch (_e) {
    closeWs();
  }
}

async function ensureActiveTrajectory(planId) {
  if (!planId || planId === activeTrajPlanId) return;
  activeTrajPlanId = planId;
  const tr = await api(`/api/v2/plans/${planId}/trajectory?page=0`);
  if (tr.status === 200 && Array.isArray(tr.data.samples)) {
    activeTrajSamples = tr.data.samples;
    drawCeresMap();
  }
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

async function refreshAll({ forceState = true } = {}) {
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
    await _runRefreshAll(forceState, seq, signal);
  } finally {
    if (refreshController === myCtrl) {
      refreshController = null;
    }
  }
}

async function _runRefreshAll(forceState, seq, signal) {

  const ready = await api("/ready", { signal });
  if (ready.aborted || seq !== sessionSeq) return;
  if (ready.status === 0) {
    $("puReadyPill").textContent = "SERVER OFFLINE";
    $("puReadyPill").className = "pill danger";
    showAuthBanner(
      "PERSISTENT SERVER UNREACHABLE",
      "Cannot reach the Persistent Universe server. Start it with make universe or from Godot MainMenu → PERSISTENT UNIVERSE.",
      { isError: true, visible: true }
    );
    return;
  }

  const lc = String(ready.data.lifecycle || "");
  latestLifecycle = lc;
  if (ready.data.ready) {
    $("puReadyPill").textContent = `READY · ${lc}`;
    $("puReadyPill").className = "pill green";
  } else if (lc === "PAUSED") {
    $("puReadyPill").textContent = "PAUSED · 0x";
    $("puReadyPill").className = "pill amber";
  } else {
    $("puReadyPill").textContent = `RECOVERY · ${lc || ready.status}`;
    $("puReadyPill").className = "pill danger";
    showAuthBanner(
      `SERVER ${lc || "UNAVAILABLE"} (HTTP 503)`,
      "Outage recovery is required before flight resumes. Use PREVIEW FREEZE or PREVIEW ADVANCE (60s), then click COMMIT RECOVERY.",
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

  // 1. Always verify principal & live universe metadata first (works for Captain, Crew AND Admin!)
  const uni = await api("/api/v2/universe", { signal });
  if (uni.aborted || seq !== sessionSeq) return;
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
    $("puPrincipalPill").textContent = `${String(p.display_name || p.account_id || "USER").toUpperCase()} (${p.role || "MEMBER"})`;
    $("puPrincipalPill").className = "pill green mono";
    $("puPrincipalPill").hidden = false;
    refreshAdminCapPill();
  }

  // 2. Discover visible ships for this account
  if (!activeShipId) {
    const sh = await api("/api/v2/ships", { signal });
    if (sh.aborted || seq !== sessionSeq) return;
    if (sh.status === 200 && sh.data.ships?.length) {
      activeShipId = sh.data.ships[0].ship_id;
      saveStorage(STORAGE_SHIP_KEY, activeShipId);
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
    drawCeresMap();
    return;
  }

  // 3. Fetch live ship state & enrichments (skip full /state when WS is healthy unless periodic or forced)
  const shouldFetchState = forceState || !wsLive || !latestState || (pollTickCount % 4) === 0;
  let st = { status: latestState ? 200 : 0, data: latestState };
  if (shouldFetchState) {
    st = await api(`/api/v2/ships/${activeShipId}/state`, { signal });
    if (st.aborted || seq !== sessionSeq) return;
  }
  if (st.status === 200 && st.data) {
    if (ready.data.ready || lc === "PAUSED") showAuthBanner("", "", { visible: false });
    const stRev = Number(st.data.entity_revision ?? st.data.universe_revision ?? st.data.revision ?? -1);
    if (forceState || stRev < 0 || stRev >= latestRev) {
      if (stRev >= 0) latestRev = stRev;
      latestState = st.data;
    }
    renderState();
    connectWs(activeShipId);

    const apId = latestState?.active_plan?.plan_id;
    if (apId) await ensureActiveTrajectory(apId);
    if (signal.aborted || seq !== sessionSeq || !latestState) return;
    if (!latestStandingOrders || (pollTickCount % 4) === 0 || forceState) await syncStandingOrders();
    if (signal.aborted || seq !== sessionSeq || !latestState) return;

    if (forceState || (pollTickCount % 4) === 0) {
      const gr = await api(`/api/v2/ships/${activeShipId}/grants`, { signal });
      if (gr.aborted || seq !== sessionSeq || !latestState) return;
      if (gr.status === 200) renderGrants(gr.data);
      else if ($("puGrantsBox")) $("puGrantsBox").hidden = true;
    }

    const dockSt = latestState?.orbital_state?.docked_station_id;
    if (dockSt) {
      const sv = await api(`/api/v2/stations/${dockSt}/services`, { signal });
      if (!sv.aborted && seq === sessionSeq && sv.status === 200 && sv.data.stock) {
        const s = sv.data.stock;
        $("puStationStock").textContent = `${dockSt.toUpperCase()} STOCK: Main Fuel ${s.main_fuel_kg.toFixed(1)} kg · RCS ${s.rcs_fuel_kg.toFixed(1)} kg · Repair Parts ${s.repair_units.toFixed(1)}`;
      }
    } else {
      $("puStationStock").textContent = "In orbit — dock at Ceres Low Depot (700 km) or High Depot (1,000 km) for finite station services.";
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
  latestState = null;
  latestStandingOrders = null;
  latestRev = -1;
  lastEventSig = "";
  lastCandSig = "";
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

$("puSignOutBtn").addEventListener("click", () => {
  closeWs();
  if (pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
  token = "";
  adminToken = "";
  activeShipId = "";
  latestState = null;
  latestUniverse = null;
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
  $("puTokenInput").value = "";
  $("puSignOutBtn").hidden = true;
  $("puPrincipalPill").hidden = true;
  renderRoleButtons();
  refreshAdminCapPill();
  showAuthBanner(
    "SIGNED OUT",
    "Credentials cleared from browser storage. Click LOAD ceres_tokens.json or reopen via OPEN WEB UI from Godot.",
    { isError: false, visible: true }
  );
  $("puAbsenceHeadline").textContent = "Signed out. Connect above to resume viewing your persistent ship.";
  $("puAbsenceStats").textContent = "";
  renderCandidates();
  drawCeresMap();
});

// Interactive orbital hover mechanics inspector on canvas
$("ceresCanvas").addEventListener("mousemove", (ev) => {
  const canvas = $("ceresCanvas");
  const rect = canvas.getBoundingClientRect();
  const mx = ev.clientX - rect.left;
  const my = ev.clientY - rect.top;
  const cx = rect.width * 0.5;
  const cy = rect.height * 0.5;
  const scale = (Math.min(rect.width, rect.height) * 0.42) / 1_150_000.0;
  const rM = Math.hypot(mx - cx, my - cy) / scale;
  if (rM < CERES_R_M) {
    $("puHoverReadout").textContent = `1 Ceres interior (R = ${(rM / 1000).toFixed(0)} km < 469.7 km)`;
  } else {
    const altKm = (rM - CERES_R_M) / 1000;
    const vCirc = Math.sqrt(CERES_GM / rM);
    const tMin = (2 * Math.PI * Math.sqrt((rM ** 3) / CERES_GM)) / 60;
    $("puHoverReadout").textContent = `Cursor: R ${(rM / 1000).toFixed(0)} km · ALT ${altKm.toFixed(0)} km · V_circ ${vCirc.toFixed(1)} m/s · T ${tMin.toFixed(0)}m`;
  }
});

// Strategic Transfer Planner
$("puPlanBtn").addEventListener("click", async () => {
  if (!activeShipId) {
    setStatusMsg("Sign in as Captain or Crew first to compute transfer plans.", true);
    return;
  }
  const dest = $("puDestSelect").value;
  setStatusMsg(`Solving finite-burn Lambert routes to ${dest}…`);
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
    setStatusMsg(`Computed ${candidates.length} finite-burn Ceres transfer profiles — pick one & click APPROVE.`);
    renderCandidates();
    drawCeresMap();
  } else {
    setStatusMsg(`PLANNER ERROR: ${res.data.reason || res.data.error || res.status}`, true);
  }
});

$("puApproveBtn").addEventListener("click", async () => {
  if (!selectedCandidate) return;
  const res = await api(`/api/v2/plans/${selectedCandidate.plan_id}/approve`, {
    method: "POST",
    body: {
      candidate_hash: selectedCandidate.candidate_hash,
      allow_offline_execution: true,
      supersede_existing: true,
    },
  });
  if (res.status === 200) {
    setStatusMsg(`APPROVED ${selectedCandidate.profile_name} — ship departing & executing offline!`);
    activeTrajPlanId = selectedCandidate.plan_id;
    activeTrajSamples = selectedCandidate.trajectory_samples || [];
    candidates = [];
    selectedCandidate = null;
    renderCandidates();
  } else {
    setStatusMsg(`APPROVE FAILED: ${res.data.reason || res.data.error || res.status}`, true);
  }
  await refreshAll({ forceState: true });
});

for (const [id, action, needConfirm] of [
  ["puHoldBtn", "hold", false],
  ["puResumeBtn", "resume", false],
  ["puCutBtn", "cut", true],
  ["puAbortBtn", "abort", true],
]) {
  $(id).addEventListener("click", async () => {
    const pid = latestState?.active_plan?.plan_id || selectedCandidate?.plan_id;
    if (!pid) {
      setStatusMsg(`No active plan to ${action.toUpperCase()}.`, true);
      return;
    }
    if (needConfirm) {
      const ok = await confirmDestructiveAction(
        action === "cut" ? "Confirm Hard Cut / Take Helm" : "Confirm Plan Abort",
        action === "cut"
          ? "HARD CUT immediately kills the main drive and halts the autonomous transfer plan. You will need to re-plan or fly manually."
          : "ABORT terminates the active orbital transfer plan permanently. Your ship will remain coasting on its current orbit."
      );
      if (!ok) return;
    }
    const res = await api(`/api/v2/plans/${pid}/actions`, { method: "POST", body: { action } });
    if (res.status === 200 && (action === "abort" || action === "cut")) {
      activeTrajPlanId = "";
      activeTrajSamples = [];
    }
    setStatusMsg(`PLAN ${action.toUpperCase()}: ${res.data.status || res.data.reason || res.status}`, res.status !== 200);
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
    await refreshAll({ forceState: true });
  });
}

for (const [id, service, amount] of [["puRefuelBtn", "refuel_main", 150], ["puRcsBtn", "refuel_rcs", 30], ["puRepairBtn", "repair_hull", 0]]) {
  $(id).addEventListener("click", async () => {
    if (!activeShipId) return;
    const res = await api(`/api/v2/ships/${activeShipId}/services`, { method: "POST", body: { service, amount_kg: amount } });
    setStatusMsg(
      res.status === 200 ? `SERVICE ${service.toUpperCase()} COMPLETED` : `SERVICE DENIED: ${res.data.reason || res.data.error || res.status}`,
      res.status !== 200
    );
    await refreshAll({ forceState: true });
  });
}

// Durable Helm Seat Claim / Release
$("puClaimHelmBtn").addEventListener("click", async () => {
  if (!activeShipId) return;
  const acct = latestUniverse?.principal?.account_id || "captain";
  const res = await api(`/api/v2/ships/${activeShipId}/commands`, {
    method: "POST",
    body: { command_id: `web-claim-${Date.now()}`, session: `${acct}:web`, command: { type: "claim", seat: "helm" } },
  });
  setStatusMsg(`CLAIM HELM: ${res.data.status || res.data.error || res.status}`, res.status !== 200);
  await refreshAll({ forceState: true });
});

$("puReleaseHelmBtn").addEventListener("click", async () => {
  if (!activeShipId) return;
  const acct = latestUniverse?.principal?.account_id || "captain";
  const res = await api(`/api/v2/ships/${activeShipId}/commands`, {
    method: "POST",
    body: { command_id: `web-release-${Date.now()}`, session: `${acct}:web`, command: { type: "release", seat: "helm" } },
  });
  setStatusMsg(`RELEASE HELM: ${res.data.status || res.data.error || res.status}`, res.status !== 200);
  await refreshAll({ forceState: true });
});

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
document.querySelectorAll("[data-rate]").forEach((btn) => {
  btn.addEventListener("click", async () => {
    const r = Number(btn.dataset.rate);
    const body = r === 0 ? { action: "pause" } : { action: "resume", rate_num: r, rate_den: 1 };
    const res = await api("/api/v2/admin/clock", { method: "POST", body, useAdmin: true });
    if (res.status === 200) {
      setStatusMsg(`SHARED CLOCK SET TO ${r === 0 ? "PAUSED (0x)" : `${r}x`}`);
    } else if (res.status === 403) {
      setStatusMsg("Host Clock requires Admin token — load ceres_tokens.json or open via Godot OPEN WEB UI.", true);
    } else {
      setStatusMsg(`CLOCK ${r}x FAILED: ${res.data.error || res.status}`, true);
    }
    await refreshAll({ forceState: true });
  });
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
  await startSession();
});

window.addEventListener("resize", () => drawCeresMap());

renderCandidates();
drawCeresMap();
refreshAll({ forceState: true });
if (token) {
  pollTimer = setInterval(() => refreshAll({ forceState: false }), 1000);
}
