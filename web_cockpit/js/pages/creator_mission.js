// Spaceship Sim V3 — Visual Mission & Encounter Editor (/creator Tab 02, CS-02 · ADR-096)
// Zero-build ES module for 2D spatial/orbital scenario authoring, 10-tick live Simulation linting & 1-click Godot playtest.

const $ = (id) => document.getElementById(id);

let missionDoc = null;
let selectedShipIdx = 0;
let selectedContactIdx = 0;
let selectedGravIdx = 0;
let selectedContractIdx = 0;
let selectedEntity = { kind: "ship", index: 0 }; // kind: "ship" | "contact" | "grav"
let activeMTab = "meta";
let viewPlane = "xy"; // "xy" | "xz"
let camCenter = { u: 1600, v: 0 };
let camMetersPerPx = 12.0;
let dragMode = null; // null | "pan" | "entity"
let dragLastPx = { x: 0, y: 0 };
let validateTimer = null;
let initializedOnce = false;
let missionLoadSeq = 0;

function bridge() {
  return window.__ssv3CreatorBridge;
}

function setMsnToast(msg, isError = false) {
  const el = $("msnStatusToast");
  if (!el) return;
  el.textContent = msg;
  el.classList.toggle("error", Boolean(isError));
}

function getShipsArray(doc) {
  if (!doc) return [];
  if (Array.isArray(doc.ships) && doc.ships.length > 0) return doc.ships;
  if (doc.ship && typeof doc.ship === "object") {
    return [doc.ship];
  }
  return [];
}

function ensureEditableArrays(doc) {
  if (!Array.isArray(doc.contacts)) doc.contacts = [];
  if (!Array.isArray(doc.gravity_sources)) doc.gravity_sources = [];
  if (!doc.objective || typeof doc.objective !== "object") {
    doc.objective = { type: "beacon_dwell", target_id: doc.contacts[0]?.id || "nav_01" };
  }
  if (!Array.isArray(doc.ships)) {
    const single = doc.ship ? { ...doc.ship } : {
      id: "player_ship",
      faction: "alpha",
      hull_id: "corvette_escort",
      physics_model: "expanse_v1",
      position_m: [0, 0, 0],
      velocity_mps: [0, 0, 0],
    };
    if (!single.id) single.id = "player_ship";
    if (!single.faction) single.faction = "alpha";
    doc._singleShipMode = true;
    doc._shipsBuf = [single];
  } else {
    doc._singleShipMode = false;
    doc._shipsBuf = doc.ships;
  }
}

function buildSerializableDoc() {
  if (!missionDoc) return {};
  const out = JSON.parse(JSON.stringify(missionDoc));
  const shipsBuf = out._shipsBuf || getShipsArray(out);
  delete out._singleShipMode;
  delete out._shipsBuf;
  delete out.is_stock;

  if (shipsBuf.length <= 1 && missionDoc._singleShipMode && out.objective?.type !== "fleet_coop" && out.objective?.type !== "fleet_skirmish") {
    delete out.ships;
    out.ship = shipsBuf[0] || {
      id: "player_ship",
      hull_id: "corvette_escort",
      physics_model: "expanse_v1",
      position_m: [0, 0, 0],
      velocity_mps: [0, 0, 0],
    };
  } else {
    delete out.ship;
    out.ships = shipsBuf;
  }
  if (Array.isArray(out.gravity_sources) && out.gravity_sources.length === 0) {
    delete out.gravity_sources;
  }
  if (Array.isArray(out.contracts) && out.contracts.length === 0) {
    delete out.contracts;
  }
  return out;
}

function populateCatalogueDropdowns(cat) {
  if (!cat) return;
  // 1. Scenarios template picker
  const tSel = $("msnTemplateSelect");
  if (tSel) {
    const prev = tSel.value;
    tSel.replaceChildren();
    const scMap = cat.scenarios || {};
    const keys = Object.keys(scMap).sort((a, b) => {
      const sa = Boolean(scMap[a]?.is_stock);
      const sb = Boolean(scMap[b]?.is_stock);
      if (sa !== sb) return sa ? 1 : -1;
      return a.localeCompare(b);
    });
    for (const sid of keys) {
      const meta = scMap[sid];
      const opt = document.createElement("option");
      opt.value = sid;
      opt.textContent = `[${meta.is_stock ? "STOCK" : "CUSTOM"}] ${meta.title} (${sid})`;
      tSel.appendChild(opt);
    }
    if (prev && keys.includes(prev)) tSel.value = prev;
    else if (keys.includes("encounter_01")) tSel.value = "encounter_01";
  }

  // 2. Hulls & Loadouts (includes CS-01 custom hulls & custom loadouts!)
  const hullKeys = Object.keys(cat.hulls || {}).sort((a, b) => {
    const sa = Boolean(cat.hulls[a]?.is_stock);
    const sb = Boolean(cat.hulls[b]?.is_stock);
    if (sa !== sb) return sa ? 1 : -1;
    return a.localeCompare(b);
  });
  const sHull = $("msnShipHull");
  const ptHull = $("msnPlaytestHullSelect");
  if (sHull) {
    const prev = sHull.value;
    sHull.replaceChildren();
    for (const hid of hullKeys) {
      const h = cat.hulls[hid];
      const opt = document.createElement("option");
      opt.value = hid;
      opt.textContent = `[${h.is_stock ? "STOCK" : "CUSTOM"}] ${h.title || hid} (${hid})`;
      sHull.appendChild(opt);
    }
    if (prev && hullKeys.includes(prev)) sHull.value = prev;
  }
  if (ptHull) {
    const prev = ptHull.value;
    ptHull.replaceChildren();
    const defOpt = document.createElement("option");
    defOpt.value = "";
    defOpt.textContent = "(Use Mission Default Hull)";
    ptHull.appendChild(defOpt);
    for (const hid of hullKeys) {
      const h = cat.hulls[hid];
      const opt = document.createElement("option");
      opt.value = hid;
      opt.textContent = `[${h.is_stock ? "STOCK" : "CUSTOM"}] ${h.title || hid}`;
      ptHull.appendChild(opt);
    }
    if (prev) ptHull.value = prev;
  }

  const lSel = $("msnShipLoadout");
  if (lSel) {
    const prev = lSel.value || "standard";
    lSel.replaceChildren();
    const lKeys = Object.keys(cat.loadouts || {}).sort();
    for (const lid of lKeys) {
      const l = cat.loadouts[lid];
      const opt = document.createElement("option");
      opt.value = lid;
      opt.textContent = `[${l.is_stock ? "STOCK" : "CUSTOM"}] ${l.title || lid}`;
      lSel.appendChild(opt);
    }
    if (lKeys.includes(prev)) lSel.value = prev;
  }

  const playBtn = $("playtestMissionBtn");
  if (playBtn) playBtn.disabled = !cat.playtest_available;
  renderCustomMissionInventory(cat);
}

function renderCustomMissionInventory(cat) {
  const box = $("customMissionInventoryList");
  if (!box) return;
  box.replaceChildren();
  const scMap = cat?.scenarios || {};
  const customs = Object.values(scMap).filter((m) => !m.is_stock);
  if (customs.length === 0) {
    const empty = document.createElement("div");
    empty.className = "inv-item";
    empty.style.color = "var(--muted)";
    empty.textContent = "No custom overlay missions saved yet — build or clone a scenario and click SAVE MISSION.";
    box.appendChild(empty);
    return;
  }
  for (const m of customs) {
    const row = document.createElement("div");
    row.className = "inv-item";
    const lbl = document.createElement("span");
    lbl.textContent = `${m.title} (${m.scenario_id}) · ${m.ship_count}S / ${m.contact_count}C`;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn teal";
    btn.style.padding = "3px 8px";
    btn.style.fontSize = "10px";
    btn.textContent = "EDIT";
    btn.addEventListener("click", () => loadScenarioById(m.scenario_id, false));
    row.appendChild(lbl);
    row.appendChild(btn);
    box.appendChild(row);
  }
}

function applyDocToForms(cloneAsCustom = false) {
  if (!missionDoc) return;
  ensureEditableArrays(missionDoc);
  const isStock = Boolean(missionDoc.is_stock);
  if (isStock && cloneAsCustom) {
    missionDoc.scenario_id = `custom_${missionDoc.scenario_id}`;
    missionDoc.title = `Custom ${missionDoc.title || missionDoc.scenario_id}`;
    missionDoc.is_stock = false;
  }

  $("msnId").value = missionDoc.scenario_id || "custom_mission_01";
  $("msnTitle").value = missionDoc.title || "Custom Mission";
  $("msnSeed").value = missionDoc.seed ?? 42;
  $("msnContSave").checked = Boolean(missionDoc.continuous_save);
  $("msnUnlimRcs").checked = Boolean(missionDoc.unlimited_rcs);
  $("msnCommsDelay").checked = Boolean(missionDoc.comms_delay);

  const seats = new Set(missionDoc.enabled_seats || ["helm", "engineering", "ops", "command"]);
  document.querySelectorAll(".msn-seat-cb").forEach((cb) => {
    cb.checked = seats.has(cb.value);
  });

  $("msnBriefing").value = missionDoc.briefing || "";
  $("msnRoleHint").value = missionDoc.role_hint || "";
  $("msnWinLines").value = (missionDoc.win_conditions || []).join("\n");
  $("msnLossLines").value = (missionDoc.loss_conditions || []).join("\n");

  selectedShipIdx = 0;
  selectedContactIdx = 0;
  selectedGravIdx = 0;
  selectedContractIdx = 0;
  selectedEntity = { kind: "ship", index: 0 };

  refreshRosterSelectors();
  refreshContactSelectors();
  refreshGravSelectors();
  refreshObjectiveForm();
  refreshContractSelectors();
  fitArenaView();
  scheduleMissionValidation();
}

function refreshRosterSelectors() {
  const ships = missionDoc?._shipsBuf || [];
  const sel = $("msnShipSelect");
  if (!sel) return;
  sel.replaceChildren();
  ships.forEach((s, idx) => {
    const opt = document.createElement("option");
    opt.value = String(idx);
    opt.textContent = `[${idx + 1}] ${s.id || `ship_${idx + 1}`} (${s.faction || "alpha"} · ${s.hull_id || "lab_courier"})`;
    sel.appendChild(opt);
  });
  if (selectedShipIdx >= ships.length) selectedShipIdx = Math.max(0, ships.length - 1);
  sel.value = String(selectedShipIdx);
  loadSelectedShipFields();
}

function loadSelectedShipFields() {
  const ships = missionDoc?._shipsBuf || [];
  const s = ships[selectedShipIdx];
  if (!s) return;
  $("msnShipId").value = s.id || `ship_${selectedShipIdx + 1}`;
  $("msnShipFaction").value = s.faction || "alpha";
  if (s.hull_id && $("msnShipHull").querySelector(`option[value="${s.hull_id}"]`)) {
    $("msnShipHull").value = s.hull_id;
  }
  $("msnShipLoadout").value = s.loadout || "standard";
  const p = s.position_m || [0, 0, 0];
  const v = s.velocity_mps || [0, 0, 0];
  $("msnShipX").value = p[0] ?? 0;
  $("msnShipY").value = p[1] ?? 0;
  $("msnShipZ").value = p[2] ?? 0;
  $("msnShipVx").value = v[0] ?? 0;
  $("msnShipVy").value = v[1] ?? 0;
  $("msnShipVz").value = v[2] ?? 0;
  const wo = s.initial_watch_officers;
  $("msnShipDoctrine").value = wo?.ops || wo?.helm || "";
}

function refreshContactSelectors() {
  const contacts = missionDoc?.contacts || [];
  const sel = $("msnContactSelect");
  if (!sel) return;
  sel.replaceChildren();
  const berthId = missionDoc?.berth?.id || "";
  contacts.forEach((c, idx) => {
    const opt = document.createElement("option");
    opt.value = String(idx);
    const bTag = c.id === berthId ? " [PRIMARY BERTH]" : "";
    opt.textContent = `[${idx + 1}] ${c.id} (${c.kind || "ship"}${bTag})`;
    sel.appendChild(opt);
  });
  if (selectedContactIdx >= contacts.length) selectedContactIdx = Math.max(0, contacts.length - 1);
  sel.value = String(selectedContactIdx);
  loadSelectedContactFields();
  refreshObjectiveContactOptions();
}

function loadSelectedContactFields() {
  const c = (missionDoc?.contacts || [])[selectedContactIdx];
  if (!c) return;
  $("msnContactId").value = c.id || "contact_01";
  $("msnContactKind").value = c.kind || "ship";
  $("msnContactAi").value = c.ai_profile || "";
  $("msnContactEmission").value = c.emission ?? 1.2;
  const p = c.position_m || [1000, 0, 0];
  const v = c.velocity_mps || [0, 0, 0];
  $("msnContactX").value = p[0] ?? 0;
  $("msnContactY").value = p[1] ?? 0;
  $("msnContactZ").value = p[2] ?? 0;
  $("msnContactVx").value = v[0] ?? 0;
  $("msnContactVy").value = v[1] ?? 0;
  $("msnContactVz").value = v[2] ?? 0;
  $("msnContactHostile").checked = Boolean(c.hostile);
  $("msnContactGravBound").checked = Boolean(c.gravity_bound);
  $("msnContactAnon").checked = Boolean(c.anonymous_until_tracked);
}

function refreshGravSelectors() {
  const gravs = missionDoc?.gravity_sources || [];
  const sel = $("msnGravSelect");
  const fields = $("msnGravFields");
  if (!sel) return;
  sel.replaceChildren();
  if (gravs.length === 0) {
    const opt = document.createElement("option");
    opt.value = "-1";
    opt.textContent = "(No local gravity bodies — deep space inertial)";
    sel.appendChild(opt);
    fields.classList.add("hidden");
    return;
  }
  fields.classList.remove("hidden");
  gravs.forEach((g, idx) => {
    const opt = document.createElement("option");
    opt.value = String(idx);
    opt.textContent = `[${idx + 1}] ${g.id} (R=${g.radius_m}m · SOI=${g.soi_radius_m}m)`;
    sel.appendChild(opt);
  });
  if (selectedGravIdx >= gravs.length) selectedGravIdx = Math.max(0, gravs.length - 1);
  sel.value = String(selectedGravIdx);
  const g = gravs[selectedGravIdx];
  $("msnGravId").value = g.id || "ceres_rock";
  $("msnGravMu").value = g.mu ?? 1600000000;
  $("msnGravRadius").value = g.radius_m ?? 1500;
  $("msnGravSoi").value = g.soi_radius_m ?? 32000;
  $("msnGravX").value = g.position_m?.[0] ?? 0;
  $("msnGravY").value = g.position_m?.[1] ?? 0;
}

function refreshObjectiveContactOptions() {
  const contacts = missionDoc?.contacts || [];
  const ids = contacts.map((c) => c.id);
  for (const selId of ["msnObjHostile", "msnObjSafe", "msnObjTarget", "msnObjBerth", "msnObjAbort"]) {
    const sel = $(selId);
    if (!sel) continue;
    const prev = sel.value;
    sel.replaceChildren();
    for (const cid of ids) {
      const opt = document.createElement("option");
      opt.value = cid;
      opt.textContent = cid;
      sel.appendChild(opt);
    }
    if (prev && ids.includes(prev)) sel.value = prev;
  }
}

function refreshObjectiveForm() {
  if (!missionDoc) return;
  refreshObjectiveContactOptions();
  const obj = missionDoc.objective || { type: "encounter_survive_or_neutralize" };
  const t = obj.type || "encounter_survive_or_neutralize";
  if ($("msnObjType").querySelector(`option[value="${t}"]`)) {
    $("msnObjType").value = t;
  }
  $("objHostileWrap").classList.toggle("hidden", !["encounter_survive_or_neutralize", "fleet_coop"].includes(t));
  $("objSafeWrap").classList.toggle("hidden", t !== "encounter_survive_or_neutralize");
  $("objTargetWrap").classList.toggle("hidden", !["beacon_dwell", "rescue_hold"].includes(t));
  $("objBerthWrap").classList.toggle("hidden", !["dock_or_abort", "sector_sandbox"].includes(t));
  $("objAbortWrap").classList.toggle("hidden", t !== "dock_or_abort");
  $("campaignRulesWrap").classList.toggle("hidden", t !== "campaign_mission");

  if (obj.hostile_id) $("msnObjHostile").value = obj.hostile_id;
  if (obj.safe_id) $("msnObjSafe").value = obj.safe_id;
  if (obj.target_id) $("msnObjTarget").value = obj.target_id;
  if (obj.berth_id) $("msnObjBerth").value = obj.berth_id;
  if (obj.abort_id) $("msnObjAbort").value = obj.abort_id;

  if (t === "campaign_mission") {
    $("msnCampMode").value = obj.victory_mode || "all";
    if (!Array.isArray(obj.victory_conditions) || obj.victory_conditions.length === 0) {
      obj.victory_conditions = [{ kind: "neutralize_contacts", contact_ids: [missionDoc.contacts?.[0]?.id || "corsair_01"] }];
    }
    renderCampaignVcRows();
  }
}

function renderCampaignVcRows() {
  const box = $("msnVcList");
  if (!box || !missionDoc?.objective) return;
  box.replaceChildren();
  const vcs = missionDoc.objective.victory_conditions || [];
  const cIds = (missionDoc.contacts || []).map((c) => c.id);

  vcs.forEach((vc, idx) => {
    const row = document.createElement("div");
    row.className = "msn-vc-row";

    const kSel = document.createElement("select");
    for (const k of ["dock_berth", "neutralize_contacts", "tether_contact", "dwell_target", "survive_ticks"]) {
      const opt = document.createElement("option");
      opt.value = k;
      opt.textContent = k;
      kSel.appendChild(opt);
    }
    kSel.value = vc.kind || "dock_berth";
    kSel.addEventListener("change", () => {
      const nk = kSel.value;
      const defCid = cIds[0] || "";
      if (nk === "dock_berth") vcs[idx] = { kind: "dock_berth", berth_id: missionDoc.berth?.id || defCid };
      else if (nk === "neutralize_contacts") vcs[idx] = { kind: "neutralize_contacts", contact_ids: [defCid] };
      else if (nk === "tether_contact") vcs[idx] = { kind: "tether_contact", target_id: defCid };
      else if (nk === "dwell_target") vcs[idx] = { kind: "dwell_target", target_id: defCid, radius_m: 60, dwell_ticks: 180 };
      else vcs[idx] = { kind: "survive_ticks", ticks: 1800 };
      renderCampaignVcRows();
      scheduleMissionValidation();
    });
    row.appendChild(kSel);

    if (vc.kind === "survive_ticks") {
      const tInp = document.createElement("input");
      tInp.type = "number";
      tInp.value = vc.ticks ?? 1800;
      tInp.style.inlineSize = "90px";
      tInp.addEventListener("input", () => {
        vc.ticks = Math.max(60, Number(tInp.value || 1800));
        scheduleMissionValidation();
      });
      row.appendChild(tInp);
    } else {
      const cSel = document.createElement("select");
      for (const cid of cIds) {
        const opt = document.createElement("option");
        opt.value = cid;
        opt.textContent = cid;
        cSel.appendChild(opt);
      }
      const curTarget = vc.berth_id || vc.target_id || (vc.contact_ids && vc.contact_ids[0]) || cIds[0] || "";
      cSel.value = curTarget;
      cSel.addEventListener("change", () => {
        if (vc.kind === "dock_berth") vc.berth_id = cSel.value;
        else if (vc.kind === "neutralize_contacts") vc.contact_ids = [cSel.value];
        else vc.target_id = cSel.value;
        scheduleMissionValidation();
      });
      row.appendChild(cSel);
    }

    const delBtn = document.createElement("button");
    delBtn.type = "button";
    delBtn.className = "btn danger";
    delBtn.style.padding = "3px 7px";
    delBtn.style.fontSize = "10px";
    delBtn.textContent = "×";
    delBtn.disabled = vcs.length <= 1;
    delBtn.addEventListener("click", () => {
      vcs.splice(idx, 1);
      renderCampaignVcRows();
      scheduleMissionValidation();
    });
    row.appendChild(delBtn);
    box.appendChild(row);
  });
}

function syncMetaFromForm() {
  if (!missionDoc) return;
  missionDoc.scenario_id = $("msnId").value.trim().toLowerCase();
  missionDoc.title = $("msnTitle").value.trim();
  missionDoc.seed = Number($("msnSeed").value || 42);
  missionDoc.continuous_save = $("msnContSave").checked;
  missionDoc.unlimited_rcs = $("msnUnlimRcs").checked;
  missionDoc.comms_delay = $("msnCommsDelay").checked;
  const seats = ["helm"];
  document.querySelectorAll(".msn-seat-cb").forEach((cb) => {
    if (cb.checked && !seats.includes(cb.value)) seats.push(cb.value);
  });
  missionDoc.enabled_seats = seats;
  missionDoc.briefing = $("msnBriefing").value.trim();
  missionDoc.role_hint = $("msnRoleHint").value.trim();
  missionDoc.win_conditions = $("msnWinLines").value.split("\n").map((s) => s.trim()).filter(Boolean);
  missionDoc.loss_conditions = $("msnLossLines").value.split("\n").map((s) => s.trim()).filter(Boolean);
}

function syncShipFromForm() {
  const s = (missionDoc?._shipsBuf || [])[selectedShipIdx];
  if (!s) return;
  s.id = $("msnShipId").value.trim().toLowerCase() || `ship_${selectedShipIdx + 1}`;
  s.faction = $("msnShipFaction").value;
  s.hull_id = $("msnShipHull").value;
  s.loadout = $("msnShipLoadout").value || "standard";
  s.physics_model = "expanse_v1";
  s.position_m = [
    Number($("msnShipX").value || 0),
    Number($("msnShipY").value || 0),
    Number($("msnShipZ").value || 0),
  ];
  s.velocity_mps = [
    Number($("msnShipVx").value || 0),
    Number($("msnShipVy").value || 0),
    Number($("msnShipVz").value || 0),
  ];
  const docStr = $("msnShipDoctrine").value;
  if (docStr) {
    s.initial_watch_officers = { helm: docStr, ops: docStr, engineering: "CONSERVATIVE" };
  } else {
    delete s.initial_watch_officers;
  }
}

function syncContactFromForm() {
  const c = (missionDoc?.contacts || [])[selectedContactIdx];
  if (!c) return;
  const prevId = c.id;
  c.id = $("msnContactId").value.trim().toLowerCase() || `contact_${selectedContactIdx + 1}`;
  c.kind = $("msnContactKind").value;
  const ai = $("msnContactAi").value;
  if (ai) c.ai_profile = ai;
  else delete c.ai_profile;
  c.emission = Number($("msnContactEmission").value || 1.2);
  c.position_m = [
    Number($("msnContactX").value || 0),
    Number($("msnContactY").value || 0),
    Number($("msnContactZ").value || 0),
  ];
  c.velocity_mps = [
    Number($("msnContactVx").value || 0),
    Number($("msnContactVy").value || 0),
    Number($("msnContactVz").value || 0),
  ];
  c.hostile = $("msnContactHostile").checked;
  if ($("msnContactGravBound").checked) c.gravity_bound = true;
  else delete c.gravity_bound;
  if ($("msnContactAnon").checked) c.anonymous_until_tracked = true;
  else delete c.anonymous_until_tracked;

  if (missionDoc.berth && (missionDoc.berth.id === prevId || missionDoc.berth.id === c.id)) {
    missionDoc.berth.id = c.id;
    missionDoc.berth.position_m = [...c.position_m];
    missionDoc.berth.velocity_mps = [...c.velocity_mps];
  }
}

function syncGravFromForm() {
  const g = (missionDoc?.gravity_sources || [])[selectedGravIdx];
  if (!g) return;
  g.id = $("msnGravId").value.trim().toLowerCase() || "planetoid_01";
  g.mu = Math.max(1000, Number($("msnGravMu").value || 1600000000));
  g.radius_m = Math.max(50, Number($("msnGravRadius").value || 1500));
  g.soi_radius_m = Math.max(g.radius_m * 2, Number($("msnGravSoi").value || 32000));
  g.position_m = [
    Number($("msnGravX").value || 0),
    Number($("msnGravY").value || 0),
    g.position_m?.[2] ?? 0,
  ];
}

function syncObjectiveFromForm() {
  if (!missionDoc) return;
  const t = $("msnObjType").value;
  if (["tactical_watch", "ship_shakedown"].includes(missionDoc.objective?.type) && missionDoc.objective?.type === t) {
    return; // Preserve specialized operation block when unchanged
  }
  const c0 = missionDoc.contacts?.[0]?.id || "target_01";
  const bId = missionDoc.berth?.id || $("msnObjBerth").value || c0;
  if (t === "encounter_survive_or_neutralize") {
    missionDoc.objective = {
      type: t,
      hostile_id: $("msnObjHostile").value || c0,
      safe_id: $("msnObjSafe").value || missionDoc.contacts?.[1]?.id || c0,
      safe_radius_m: 50.0,
      safe_speed_mps: 0.8,
      dwell_ticks: 180,
    };
  } else if (t === "beacon_dwell") {
    missionDoc.objective = {
      type: t,
      target_id: $("msnObjTarget").value || c0,
      radius_m: 40.0,
      max_speed_mps: 0.6,
      dwell_ticks: 180,
    };
  } else if (t === "dock_or_abort") {
    missionDoc.objective = {
      type: t,
      berth_id: bId,
      abort_id: $("msnObjAbort").value || missionDoc.contacts?.[1]?.id || c0,
      abort_radius_m: 60.0,
      abort_speed_mps: 1.0,
      dwell_ticks: 180,
    };
  } else if (t === "rescue_hold") {
    missionDoc.objective = {
      type: t,
      target_id: $("msnObjTarget").value || c0,
      dwell_ticks: 300,
    };
  } else if (t === "sector_sandbox") {
    missionDoc.objective = { type: t, berth_id: bId };
  } else if (t === "fleet_coop") {
    missionDoc.objective = { type: t, hostile_id: $("msnObjHostile").value || c0 };
  } else if (t === "fleet_skirmish") {
    missionDoc.objective = { type: t };
  } else if (t === "campaign_mission") {
    missionDoc.objective = {
      type: "campaign_mission",
      victory_mode: $("msnCampMode").value || "all",
      victory_conditions: missionDoc.objective?.victory_conditions || [{ kind: "dock_berth", berth_id: bId }],
    };
  }
}

// --- 2D Tactical & Orbital Arena Canvas ---
function worldToCanvas(pos, W, H) {
  const u = Number(pos[0] || 0);
  const v = viewPlane === "xy" ? Number(pos[1] || 0) : Number(pos[2] || 0);
  return {
    x: W * 0.5 + (u - camCenter.u) / camMetersPerPx,
    y: H * 0.5 - (v - camCenter.v) / camMetersPerPx,
  };
}

function canvasToWorld(px, py, W, H) {
  return {
    u: camCenter.u + (px - W * 0.5) * camMetersPerPx,
    v: camCenter.v - (py - H * 0.5) * camMetersPerPx,
  };
}

function fitArenaView() {
  if (!missionDoc) return;
  const cvs = $("missionArenaCanvas");
  const W = cvs ? cvs.width : 640;
  const H = cvs ? cvs.height : 320;
  const pts = [];
  for (const s of missionDoc._shipsBuf || []) {
    if (Array.isArray(s.position_m)) pts.push({ pos: s.position_m, pad: 400 });
  }
  for (const c of missionDoc.contacts || []) {
    if (Array.isArray(c.position_m)) pts.push({ pos: c.position_m, pad: 400 });
  }
  for (const g of missionDoc.gravity_sources || []) {
    if (Array.isArray(g.position_m)) pts.push({ pos: g.position_m, pad: Number(g.radius_m || 1500) * 1.5 });
  }
  if (pts.length === 0) {
    camCenter = { u: 1500, v: 0 };
    camMetersPerPx = 10.0;
    drawArenaCanvas();
    return;
  }
  let minU = Infinity, maxU = -Infinity, minV = Infinity, maxV = -Infinity;
  for (const item of pts) {
    const u = Number(item.pos[0] || 0);
    const v = viewPlane === "xy" ? Number(item.pos[1] || 0) : Number(item.pos[2] || 0);
    minU = Math.min(minU, u - item.pad);
    maxU = Math.max(maxU, u + item.pad);
    minV = Math.min(minV, v - item.pad);
    maxV = Math.max(maxV, v + item.pad);
  }
  camCenter = { u: (minU + maxU) * 0.5, v: (minV + maxV) * 0.5 };
  const spanU = Math.max(800, maxU - minU);
  const spanV = Math.max(500, maxV - minV);
  camMetersPerPx = Math.max(1.5, Math.max(spanU / (W * 0.78), spanV / (H * 0.74)));
  drawArenaCanvas();
}

function drawArenaCanvas() {
  const cvs = $("missionArenaCanvas");
  if (!cvs || !missionDoc) return;
  const ctx = cvs.getContext("2d");
  const W = cvs.width;
  const H = cvs.height;
  ctx.clearRect(0, 0, W, H);
  ctx.fillStyle = "#030711";
  ctx.fillRect(0, 0, W, H);

  // Adaptive metric grid
  const rawGridM = camMetersPerPx * 80;
  const mag = Math.pow(10, Math.floor(Math.log10(Math.max(10, rawGridM))));
  const gridStepM = rawGridM / mag >= 5 ? mag * 5 : rawGridM / mag >= 2 ? mag * 2 : mag;
  const topLeft = canvasToWorld(0, 0, W, H);
  const botRight = canvasToWorld(W, H, W, H);

  ctx.strokeStyle = "rgba(41, 56, 84, 0.36)";
  ctx.lineWidth = 1;
  const startU = Math.floor(topLeft.u / gridStepM) * gridStepM;
  for (let u = startU; u <= botRight.u; u += gridStepM) {
    const px = worldToCanvas([u, 0, 0], W, H).x;
    ctx.beginPath(); ctx.moveTo(px, 0); ctx.lineTo(px, H); ctx.stroke();
  }
  const startV = Math.floor(botRight.v / gridStepM) * gridStepM;
  for (let v = startV; v <= topLeft.v; v += gridStepM) {
    const py = worldToCanvas(viewPlane === "xy" ? [0, v, 0] : [0, 0, v], W, H).y;
    ctx.beginPath(); ctx.moveTo(0, py); ctx.lineTo(W, py); ctx.stroke();
  }

  // 1. Gravity bodies (planetoid surface + 1.15x amber hazard shell + SOI)
  const gravs = missionDoc.gravity_sources || [];
  gravs.forEach((g, idx) => {
    const p = worldToCanvas(g.position_m || [0, 0, 0], W, H);
    const rPx = Math.max(6, Number(g.radius_m || 1500) / camMetersPerPx);
    const hazPx = rPx * 1.15;
    const soiPx = Number(g.soi_radius_m || 32000) / camMetersPerPx;

    if (soiPx > 12 && soiPx < W * 3) {
      ctx.save();
      ctx.setLineDash([5, 5]);
      ctx.strokeStyle = "rgba(179, 161, 222, 0.32)";
      ctx.beginPath(); ctx.arc(p.x, p.y, soiPx, 0, Math.PI * 2); ctx.stroke();
      ctx.restore();
    }
    ctx.strokeStyle = "rgba(255, 178, 117, 0.65)";
    ctx.lineWidth = 1.2;
    ctx.beginPath(); ctx.arc(p.x, p.y, hazPx, 0, Math.PI * 2); ctx.stroke();

    ctx.fillStyle = "rgba(74, 88, 116, 0.48)";
    ctx.strokeStyle = selectedEntity.kind === "grav" && selectedEntity.index === idx ? "#ffe14d" : "#9aa8c0";
    ctx.lineWidth = selectedEntity.kind === "grav" && selectedEntity.index === idx ? 2.4 : 1.5;
    ctx.beginPath(); ctx.arc(p.x, p.y, rPx, 0, Math.PI * 2); ctx.fill(); ctx.stroke();

    ctx.fillStyle = "#ffb275";
    ctx.font = "10px 'Noto Sans Mono', monospace";
    ctx.fillText(`${g.id} (R=${g.radius_m}m)`, p.x + rPx + 5, p.y + 3);
  });

  // 2. Contacts (stations/berths, hostiles, beacons, salvage, asteroids)
  const berthId = missionDoc.berth?.id || "";
  (missionDoc.contacts || []).forEach((c, idx) => {
    const p = worldToCanvas(c.position_m || [0, 0, 0], W, H);
    const isSel = selectedEntity.kind === "contact" && selectedEntity.index === idx;
    const isBerth = c.id === berthId || c.kind === "berth";
    const col = c.hostile || c.kind === "hostile" ? "#fd826b" : isBerth ? "#62f5a8" : c.kind === "salvage" ? "#ffb275" : "#7ce8ff";

    // Velocity vector
    const vel = c.velocity_mps || [0, 0, 0];
    const vu = Number(vel[0] || 0);
    const vv = viewPlane === "xy" ? Number(vel[1] || 0) : Number(vel[2] || 0);
    if (Math.hypot(vu, vv) > 0.2) {
      ctx.strokeStyle = "rgba(255,255,255,0.4)";
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      ctx.moveTo(p.x, p.y);
      ctx.lineTo(p.x + clampVec(vu * 0.45), p.y - clampVec(vv * 0.45));
      ctx.stroke();
    }

    // Orbit ring preview if gravity_bound & gravity body exists
    if (c.gravity_bound && gravs.length > 0) {
      const gp = worldToCanvas(gravs[0].position_m || [0, 0, 0], W, H);
      const orbR = Math.hypot(p.x - gp.x, p.y - gp.y);
      ctx.save();
      ctx.setLineDash([3, 4]);
      ctx.strokeStyle = "rgba(98, 245, 168, 0.22)";
      ctx.beginPath(); ctx.arc(gp.x, gp.y, orbR, 0, Math.PI * 2); ctx.stroke();
      ctx.restore();
    }

    ctx.strokeStyle = isSel ? "#ffe14d" : col;
    ctx.fillStyle = col;
    ctx.lineWidth = isSel ? 2.5 : 1.6;
    if (c.hostile || c.kind === "hostile") {
      ctx.beginPath();
      ctx.moveTo(p.x, p.y - 7); ctx.lineTo(p.x + 7, p.y);
      ctx.lineTo(p.x, p.y + 7); ctx.lineTo(p.x - 7, p.y);
      ctx.closePath(); ctx.stroke();
    } else if (isBerth) {
      ctx.strokeRect(p.x - 7, p.y - 7, 14, 14);
    } else {
      ctx.beginPath(); ctx.arc(p.x, p.y, 5.5, 0, Math.PI * 2); ctx.stroke();
    }
    ctx.font = "10px 'Noto Sans Mono', monospace";
    ctx.fillText(c.id, p.x + 9, p.y - 5);
  });

  // 3. Ships (player + squadron + 900m PDC envelope)
  const ships = missionDoc._shipsBuf || [];
  ships.forEach((s, idx) => {
    const p = worldToCanvas(s.position_m || [0, 0, 0], W, H);
    const isSel = selectedEntity.kind === "ship" && selectedEntity.index === idx;
    const isAlpha = (s.faction || "alpha") === "alpha";
    const col = isAlpha ? "#5fd4e8" : "#ff6b6b";

    const pdcPx = 900.0 / camMetersPerPx;
    if (pdcPx >= 10 && pdcPx <= 260) {
      ctx.save();
      ctx.setLineDash([2, 3]);
      ctx.strokeStyle = isAlpha ? "rgba(95, 212, 232, 0.28)" : "rgba(253, 130, 107, 0.28)";
      ctx.beginPath(); ctx.arc(p.x, p.y, pdcPx, 0, Math.PI * 2); ctx.stroke();
      ctx.restore();
    }

    ctx.fillStyle = col;
    ctx.strokeStyle = isSel ? "#ffe14d" : "#ffffff";
    ctx.lineWidth = isSel ? 2.5 : 1.4;
    ctx.beginPath();
    ctx.moveTo(p.x + 9, p.y);
    ctx.lineTo(p.x - 7, p.y - 6);
    ctx.lineTo(p.x - 4, p.y);
    ctx.lineTo(p.x - 7, p.y + 6);
    ctx.closePath();
    ctx.fill();
    ctx.stroke();

    ctx.fillStyle = isSel ? "#ffe14d" : col;
    ctx.font = "bold 10px 'Noto Sans Mono', monospace";
    ctx.fillText(`▲ ${s.id || "ship"} [${s.hull_id || "courier"}]`, p.x + 11, p.y + 4);
  });

  // HUD legend & scale bar
  const barLabel = gridStepM >= 1000 ? `${(gridStepM / 1000).toFixed(1)} km` : `${Math.round(gridStepM)} m`;
  const barPx = gridStepM / camMetersPerPx;
  ctx.strokeStyle = "#7ce8ff";
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.moveTo(14, H - 14);
  ctx.lineTo(14 + barPx, H - 14);
  ctx.stroke();
  ctx.fillStyle = "#9aa8c0";
  ctx.font = "10px 'Noto Sans Mono', monospace";
  ctx.fillText(`GRID: ${barLabel} · PLANE: ${viewPlane.toUpperCase()} · CLICK TO SELECT / DRAG TO MOVE`, 14, 16);
}

function clampVec(v) {
  return Math.max(-45, Math.min(45, v));
}

function hitTestEntity(px, py, W, H) {
  const ships = missionDoc?._shipsBuf || [];
  for (let i = 0; i < ships.length; i++) {
    const p = worldToCanvas(ships[i].position_m || [0, 0, 0], W, H);
    if (Math.hypot(px - p.x, py - p.y) <= 14) return { kind: "ship", index: i };
  }
  const contacts = missionDoc?.contacts || [];
  for (let i = 0; i < contacts.length; i++) {
    const p = worldToCanvas(contacts[i].position_m || [0, 0, 0], W, H);
    if (Math.hypot(px - p.x, py - p.y) <= 13) return { kind: "contact", index: i };
  }
  const gravs = missionDoc?.gravity_sources || [];
  for (let i = 0; i < gravs.length; i++) {
    const p = worldToCanvas(gravs[i].position_m || [0, 0, 0], W, H);
    const rPx = Math.max(12, Number(gravs[i].radius_m || 1500) / camMetersPerPx);
    if (Math.hypot(px - p.x, py - p.y) <= Math.min(36, rPx)) return { kind: "grav", index: i };
  }
  return null;
}

function renderMissionBriefCard(brief) {
  const box = $("msnBriefPreview");
  if (!box || !brief) return;
  box.replaceChildren();
  const titleEl = document.createElement("div");
  titleEl.style.fontWeight = "700";
  titleEl.style.color = "var(--accent-teal)";
  titleEl.textContent = brief.title || missionDoc?.title || "Mission";

  const roleEl = document.createElement("div");
  roleEl.style.fontFamily = "var(--font-mono)";
  roleEl.style.fontSize = "11px";
  roleEl.style.color = "var(--accent-amber)";
  roleEl.style.margin = "3px 0 6px";
  roleEl.textContent = brief.role_hint || "";

  const pEl = document.createElement("div");
  pEl.style.marginBottom = "6px";
  pEl.textContent = brief.briefing || "";

  const winEl = document.createElement("div");
  winEl.style.color = "var(--accent-green)";
  winEl.style.fontFamily = "var(--font-mono)";
  winEl.style.fontSize = "11px";
  winEl.textContent = `WIN: ${(brief.win_conditions || []).join(" · ")}`;

  const lossEl = document.createElement("div");
  lossEl.style.color = "var(--danger)";
  lossEl.style.fontFamily = "var(--font-mono)";
  lossEl.style.fontSize = "11px";
  lossEl.textContent = `LOSS: ${(brief.loss_conditions || []).join(" · ")}`;

  box.append(titleEl, roleEl, pEl, winEl, lossEl);
}

async function runMissionValidation(autoDeconflict = false) {
  if (!missionDoc || !bridge()) return;
  const payload = buildSerializableDoc();
  const res = await bridge().apiCall("POST", "/api/v2/creator/missions/validate", {
    data: payload,
    auto_deconflict: autoDeconflict,
  });
  if (!res.ok) return;

  const banner = $("msnCertBanner");
  if (!res.data.valid) {
    banner.textContent = `REJECTED · ${res.data.error}`;
    banner.classList.add("invalid");
    $("msnMetricBoot").textContent = "FAILED";
    $("msnMetricBoot").className = "metric-val danger";
    drawArenaCanvas();
    return;
  }

  if (autoDeconflict && res.data.resolved) {
    missionDoc = res.data.resolved;
    applyDocToForms(false);
    setMsnToast("Auto-resolved spawn overlaps outside 1:1 hull clearance.");
    return;
  }

  banner.textContent = "CERTIFIED · 10-TICK SIMULATION & STRICT LINTER OK";
  banner.classList.remove("invalid");

  const m = res.data.metrics || {};
  const bEl = $("msnMetricBytes");
  bEl.textContent = `${m.raw_snapshot_bytes} / ${m.wire_budget_max_bytes} B (${m.wire_budget_pct}%)`;
  bEl.className = `metric-val ${m.wire_budget_pct > 90 ? "warn" : "ok"}`;

  $("msnMetricBoot").textContent = m.boot_status || "10-TICK OK";
  $("msnMetricBoot").className = "metric-val ok";
  $("msnMetricClearance").textContent = `${m.min_spawn_clearance_m} m`;
  $("msnMetricCounts").textContent = `${m.ship_count}S · ${m.contact_count}C · ${m.gravity_source_count}G`;
  $("msnMetricObj").textContent = (m.objective_type || "").replace(/_/g, " ").toUpperCase();
  $("msnMetricSpan").textContent = `${m.arena_span_km} km`;

  renderMissionBriefCard(m.mission_brief);

  const wList = $("msnCertWarnings");
  wList.replaceChildren();
  if (res.data.warnings && res.data.warnings.length > 0) {
    for (const w of res.data.warnings) {
      const li = document.createElement("li");
      li.textContent = w;
      wList.appendChild(li);
    }
    wList.classList.remove("hidden");
  } else {
    wList.classList.add("hidden");
  }
  drawArenaCanvas();
}

function scheduleMissionValidation() {
  drawArenaCanvas();
  if (validateTimer) clearTimeout(validateTimer);
  validateTimer = setTimeout(() => runMissionValidation(false), 140);
}

async function loadScenarioById(scenId, cloneAsCustom = true) {
  if (!bridge()) return;
  const seq = ++missionLoadSeq;
  const res = await bridge().apiCall("GET", `/api/v2/creator/missions/${encodeURIComponent(scenId)}`);
  if (seq !== missionLoadSeq) return;
  if (!res.ok || !res.data?.scenario) {
    setMsnToast(`Failed to load scenario '${scenId}': ${res.data?.error || res.status}`, true);
    return;
  }
  missionDoc = res.data.scenario;
  applyDocToForms(cloneAsCustom);
  setMsnToast(`Loaded scenario '${missionDoc.scenario_id}'.`);
}

async function loadPreset(kind) {
  if (!bridge()) return;
  const seq = ++missionLoadSeq;
  const res = await bridge().apiCall("GET", `/api/v2/creator/missions/preset/${encodeURIComponent(kind)}`);
  if (seq !== missionLoadSeq) return;
  if (!res.ok || !res.data?.scenario) {
    setMsnToast(`Failed to load preset '${kind}'`, true);
    return;
  }
  missionDoc = res.data.scenario;
  applyDocToForms(false);
  setMsnToast(`Loaded '${kind}' starter arena.`);
}

function switchMTab(tab) {
  activeMTab = tab;
  for (const key of ["meta", "ships", "contacts", "objective", "contracts"]) {
    const cap = key.charAt(0).toUpperCase() + key.slice(1);
    $(`msnSubBtn${cap}`)?.classList.toggle("active", key === tab);
    $(`msnPane${cap}`)?.classList.toggle("hidden", key !== tab);
  }
  if (tab === "contracts") {
    refreshContractSelectors();
  }
}

function refreshContractSelectors() {
  const sel = $("msnContractSelect");
  const fields = $("msnContractFields");
  const hint = $("msnContractHint");
  if (!sel || !missionDoc) return;
  const contracts = Array.isArray(missionDoc.contracts) ? missionDoc.contracts : [];
  sel.replaceChildren();
  const contacts = Array.isArray(missionDoc.contacts) ? missionDoc.contacts : [];
  const berths = contacts.filter((c) => c.kind === "berth");

  const tSel = $("msnCtrTarget");
  const bSel = $("msnCtrDestBerth");
  if (tSel) {
    tSel.replaceChildren();
    const noneOpt = document.createElement("option");
    noneOpt.value = "";
    noneOpt.textContent = "(None)";
    tSel.appendChild(noneOpt);
    for (const c of contacts) {
      const opt = document.createElement("option");
      opt.value = c.id;
      opt.textContent = `${c.id} (${c.kind || "contact"})`;
      tSel.appendChild(opt);
    }
  }
  if (bSel) {
    bSel.replaceChildren();
    const noneOpt = document.createElement("option");
    noneOpt.value = "";
    noneOpt.textContent = "(None)";
    bSel.appendChild(noneOpt);
    for (const c of berths) {
      const opt = document.createElement("option");
      opt.value = c.id;
      opt.textContent = `${c.id} (berth)`;
      bSel.appendChild(opt);
    }
  }

  if (contracts.length === 0) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "(No freight contracts — click + ADD CONTRACT)";
    sel.appendChild(opt);
    if (fields) fields.classList.add("hidden");
    if (hint) hint.textContent = "No contracts attached yet — click + ADD CONTRACT or load the FREIGHT CONTRACT preset.";
    return;
  }
  if (fields) fields.classList.remove("hidden");
  selectedContractIdx = Math.min(Math.max(0, selectedContractIdx), contracts.length - 1);
  contracts.forEach((ctr, idx) => {
    const opt = document.createElement("option");
    opt.value = String(idx);
    opt.textContent = `${ctr.id || `contract_${idx + 1}`} · ${ctr.reward_credits ?? 500} Cr · ${ctr.kind || "haul_salvage"}`;
    sel.appendChild(opt);
  });
  sel.value = String(selectedContractIdx);
  loadSelectedContractFields();
}

function loadSelectedContractFields() {
  const contracts = Array.isArray(missionDoc?.contracts) ? missionDoc.contracts : [];
  const ctr = contracts[selectedContractIdx];
  const hint = $("msnContractHint");
  if (!ctr) return;
  if ($("msnCtrId")) $("msnCtrId").value = ctr.id || "";
  if ($("msnCtrKind")) $("msnCtrKind").value = ctr.kind || "haul_salvage";
  if ($("msnCtrTitle")) $("msnCtrTitle").value = ctr.title || "";
  if ($("msnCtrCustomer")) $("msnCtrCustomer").value = ctr.customer || "";
  if ($("msnCtrCargo")) $("msnCtrCargo").value = ctr.cargo_label || "";
  if ($("msnCtrTarget")) $("msnCtrTarget").value = ctr.target_id || "";
  if ($("msnCtrDestBerth")) $("msnCtrDestBerth").value = ctr.dest_berth || "";
  if ($("msnCtrReward")) $("msnCtrReward").value = ctr.reward_credits ?? 500;
  if ($("msnCtrDeadline")) $("msnCtrDeadline").value = ctr.deadline_s ?? 3600;
  if (hint) {
    hint.textContent = `Editing contract '${ctr.id}': ${ctr.cargo_label || ctr.target_id || "cargo"} -> ${ctr.dest_berth || "berth"} (${ctr.reward_credits ?? 0} Cr).`;
  }
}

function syncContractFromForm() {
  if (!missionDoc || !Array.isArray(missionDoc.contracts)) return;
  const ctr = missionDoc.contracts[selectedContractIdx];
  if (!ctr) return;
  const rawId = ($("msnCtrId")?.value || "").trim().toLowerCase();
  const rewardNum = Number($("msnCtrReward")?.value || 0);
  const deadlineNum = Number($("msnCtrDeadline")?.value || 0);
  ctr.id = rawId || `freight_contract_${selectedContractIdx + 1}`;
  ctr.kind = $("msnCtrKind")?.value || "haul_salvage";
  ctr.title = ($("msnCtrTitle")?.value || "").trim();
  ctr.customer = ($("msnCtrCustomer")?.value || "").trim();
  ctr.cargo_label = ($("msnCtrCargo")?.value || "").trim();
  const targetId = $("msnCtrTarget")?.value || "";
  const destBerth = $("msnCtrDestBerth")?.value || "";
  if (targetId) ctr.target_id = targetId;
  else delete ctr.target_id;
  if (destBerth) ctr.dest_berth = destBerth;
  else delete ctr.dest_berth;
  ctr.reward_credits = Number.isFinite(rewardNum) ? Math.round(rewardNum) : 0;
  ctr.deadline_s = Number.isFinite(deadlineNum) ? deadlineNum : 0;
  if ($("msnCtrId")) $("msnCtrId").setAttribute("aria-invalid", /^[a-z][a-z0-9_]{0,63}$/.test(ctr.id) ? "false" : "true");
  if ($("msnCtrReward")) $("msnCtrReward").setAttribute("aria-invalid", ctr.reward_credits > 0 ? "false" : "true");
  if ($("msnCtrDeadline")) $("msnCtrDeadline").setAttribute("aria-invalid", ctr.deadline_s > 0 ? "false" : "true");
}

async function snapSelectedToCircularOrbit() {
  if (!missionDoc || !bridge()) return;
  const gravs = missionDoc.gravity_sources || [];
  if (gravs.length === 0) {
    setMsnToast("Add a Gravity Body (+ GRAVITY BODY) first before snapping an entity to orbit.", true);
    return;
  }
  const g = gravs[selectedGravIdx] || gravs[0];
  let ent = null;
  if (selectedEntity.kind === "ship") {
    ent = (missionDoc._shipsBuf || [])[selectedEntity.index];
  } else if (selectedEntity.kind === "contact") {
    ent = (missionDoc.contacts || [])[selectedEntity.index];
  }
  if (!ent) {
    setMsnToast("Select a Ship or Contact on the canvas first.", true);
    return;
  }
  const dx = Number(ent.position_m[0] || 0) - Number(g.position_m[0] || 0);
  const dy = Number(ent.position_m[1] || 0) - Number(g.position_m[1] || 0);
  const curR = Math.max(Number(g.radius_m || 1500) * 2.5, Math.hypot(dx, dy));
  const phaseDeg = (Math.atan2(dy, dx) * 180) / Math.PI;

  const res = await bridge().apiCall("POST", "/api/v2/creator/missions/orbit-snap", {
    gravity_source: g,
    orbit_radius_m: curR,
    phase_deg: phaseDeg,
    prograde: true,
  });
  if (!res.ok) {
    setMsnToast(`Orbit snap failed: ${res.data?.error || res.status}`, true);
    return;
  }
  ent.position_m = res.data.position_m;
  ent.velocity_mps = res.data.velocity_mps;
  if (selectedEntity.kind === "contact") {
    ent.gravity_bound = true;
    if (missionDoc.berth && missionDoc.berth.id === ent.id) {
      missionDoc.berth.position_m = [...ent.position_m];
      missionDoc.berth.velocity_mps = [...ent.velocity_mps];
    }
    loadSelectedContactFields();
  } else {
    loadSelectedShipFields();
  }
  setMsnToast(`Snapped '${ent.id}' to circular Keplerian orbit (R=${(curR / 1000).toFixed(2)} km, v=${res.data.orbital_speed_mps} m/s).`);
  scheduleMissionValidation();
}

async function saveMission() {
  if (!missionDoc || !bridge()) return;
  syncMetaFromForm();
  const payload = buildSerializableDoc();
  const res = await bridge().apiCall("POST", "/api/v2/creator/missions/save", { data: payload });
  if (!res.ok) {
    setMsnToast(`Save rejected (${res.status}): ${res.data?.error || "unknown_error"}`, true);
    const banner = $("msnCertBanner");
    banner.textContent = `SAVE REJECTED · ${res.data?.error || res.status}`;
    banner.classList.add("invalid");
    return null;
  }
  await bridge().reloadCatalogue();
  $("msnTemplateSelect").value = res.data.item_id;
  setMsnToast(`Saved custom mission '${res.data.item_id}' to overlay (${res.data.content_hash}).`);
  await runMissionValidation(false);
  return res.data;
}

async function deleteMission() {
  if (!bridge()) return;
  const sid = $("msnId").value.trim().toLowerCase();
  if (!sid) return;
  const res = await bridge().apiCall("DELETE", `/api/v2/creator/missions/${encodeURIComponent(sid)}`);
  if (!res.ok) {
    setMsnToast(`Delete failed (${res.status}): ${res.data?.error || "unknown_error"}`, true);
    return;
  }
  await bridge().reloadCatalogue();
  setMsnToast(`Deleted custom mission '${sid}' from overlay.`);
}

async function playtestMission() {
  if (!missionDoc || !bridge()) return;
  const sid = $("msnId").value.trim().toLowerCase();
  const cat = bridge().getCatalogue();
  if (!cat?.scenarios?.[sid] || !cat.scenarios[sid].is_stock) {
    const saved = await saveMission();
    if (!saved) return;
  }
  const body = { scenario_id: sid };
  const hOver = $("msnPlaytestHullSelect").value;
  if (hOver) body.hull_id = hOver;
  const res = await bridge().apiCall("POST", "/api/v2/creator/missions/playtest", body);
  if (!res.ok) {
    setMsnToast(`Playtest failed: ${res.data?.error || res.status}`, true);
    return;
  }
  setMsnToast(`Launched Godot 3D playtest (PID ${res.data.launched_pid}) for mission '${sid}'!`);
}

function wireMissionEditorEvents() {
  document.querySelectorAll("#missionMain .msn-sub-tab").forEach((btn) => {
    btn.addEventListener("click", () => switchMTab(btn.dataset.mtab));
  });

  $("msnCloneBtn").addEventListener("click", () => loadScenarioById($("msnTemplateSelect").value, true));
  $("msnPresetDuelBtn").addEventListener("click", () => loadPreset("combat_duel"));
  $("msnPresetOrbitBtn").addEventListener("click", () => loadPreset("orbital_dock"));
  $("msnPresetRescueBtn").addEventListener("click", () => loadPreset("tether_rescue"));
  $("msnPreset2v2Btn").addEventListener("click", () => loadPreset("squadron_2v2"));
  $("msnPresetFreightBtn")?.addEventListener("click", () => loadPreset("freight_contract"));

  // Toolbar actions
  $("msnAddShipBtn").addEventListener("click", () => {
    if (!missionDoc) return;
    missionDoc._singleShipMode = false;
    const idx = missionDoc._shipsBuf.length + 1;
    missionDoc._shipsBuf.push({
      id: `wing_${idx}`,
      faction: idx % 2 === 0 ? "bravo" : "alpha",
      hull_id: "corvette_escort",
      physics_model: "expanse_v1",
      position_m: [idx * 450, (idx % 2 === 0 ? 220 : -220), 0],
      velocity_mps: [0, 0, 0],
      initial_watch_officers: { helm: "AGGRESSIVE", ops: "AGGRESSIVE", engineering: "CONSERVATIVE" },
    });
    selectedShipIdx = missionDoc._shipsBuf.length - 1;
    selectedEntity = { kind: "ship", index: selectedShipIdx };
    refreshRosterSelectors();
    switchMTab("ships");
    scheduleMissionValidation();
  });

  $("msnRemoveShipBtn").addEventListener("click", () => {
    if (!missionDoc || missionDoc._shipsBuf.length <= 1) {
      setMsnToast("Scenario requires at least 1 ship.", true);
      return;
    }
    missionDoc._shipsBuf.splice(selectedShipIdx, 1);
    selectedShipIdx = Math.max(0, selectedShipIdx - 1);
    refreshRosterSelectors();
    scheduleMissionValidation();
  });

  $("msnAddContactBtn").addEventListener("click", () => {
    if (!missionDoc) return;
    const idx = missionDoc.contacts.length + 1;
    missionDoc.contacts.push({
      id: `contact_${idx}`,
      kind: "hostile",
      hostile: true,
      ai_profile: "raider_expanse",
      position_m: [2500 + idx * 400, (idx % 2 === 0 ? 300 : -300), 0],
      velocity_mps: [-10, 0, 0],
      emission: 1.4,
    });
    selectedContactIdx = missionDoc.contacts.length - 1;
    selectedEntity = { kind: "contact", index: selectedContactIdx };
    refreshContactSelectors();
    switchMTab("contacts");
    scheduleMissionValidation();
  });

  $("msnRemoveContactBtn").addEventListener("click", () => {
    if (!missionDoc || missionDoc.contacts.length <= 1) {
      setMsnToast("Scenario requires at least 1 contact.", true);
      return;
    }
    const removed = missionDoc.contacts.splice(selectedContactIdx, 1)[0];
    if (missionDoc.berth && missionDoc.berth.id === removed?.id) {
      delete missionDoc.berth;
    }
    selectedContactIdx = Math.max(0, selectedContactIdx - 1);
    refreshContactSelectors();
    scheduleMissionValidation();
  });

  $("msnMakeBerthBtn").addEventListener("click", () => {
    const c = (missionDoc?.contacts || [])[selectedContactIdx];
    if (!c) return;
    c.kind = "berth";
    c.hostile = false;
    delete c.ai_profile;
    missionDoc.berth = {
      id: c.id,
      position_m: [...c.position_m],
      velocity_mps: [...(c.velocity_mps || [0, 0, 0])],
      forward_world: [-1.0, 0.0, 0.0],
      up_world: [0.0, 0.0, 1.0],
    };
    refreshContactSelectors();
    scheduleMissionValidation();
    setMsnToast(`Set '${c.id}' as primary docking collar berth.`);
  });

  $("msnAddGravBtn").addEventListener("click", () => {
    if (!missionDoc) return;
    const idx = (missionDoc.gravity_sources?.length || 0) + 1;
    missionDoc.gravity_sources.push({
      id: idx === 1 ? "ceres_rock" : `moonlet_${idx}`,
      position_m: [-4000 * idx, 0, 0],
      mu: 1600000000.0,
      radius_m: 1500.0,
      soi_radius_m: 32000.0,
    });
    selectedGravIdx = missionDoc.gravity_sources.length - 1;
    selectedEntity = { kind: "grav", index: selectedGravIdx };
    refreshGravSelectors();
    switchMTab("contacts");
    fitArenaView();
    scheduleMissionValidation();
  });

  $("msnRemoveGravBtn").addEventListener("click", () => {
    if (!missionDoc || !missionDoc.gravity_sources?.length) return;
    missionDoc.gravity_sources.splice(selectedGravIdx, 1);
    selectedGravIdx = Math.max(0, selectedGravIdx - 1);
    refreshGravSelectors();
    scheduleMissionValidation();
  });

  $("msnSnapOrbitBtn").addEventListener("click", snapSelectedToCircularOrbit);
  $("msnAutoFixBtn").addEventListener("click", () => runMissionValidation(true));
  $("msnFitViewBtn").addEventListener("click", fitArenaView);
  $("msnPlaneBtn").addEventListener("click", () => {
    viewPlane = viewPlane === "xy" ? "xz" : "xy";
    $("msnPlaneBtn").textContent = viewPlane === "xy" ? "PLANE: X-Y TOP" : "PLANE: X-Z ELEV";
    fitArenaView();
  });

  // Selectors & Form bindings
  $("msnShipSelect").addEventListener("change", () => {
    selectedShipIdx = Number($("msnShipSelect").value || 0);
    selectedEntity = { kind: "ship", index: selectedShipIdx };
    loadSelectedShipFields();
    drawArenaCanvas();
  });
  $("msnContactSelect").addEventListener("change", () => {
    selectedContactIdx = Number($("msnContactSelect").value || 0);
    selectedEntity = { kind: "contact", index: selectedContactIdx };
    loadSelectedContactFields();
    drawArenaCanvas();
  });
  $("msnGravSelect").addEventListener("change", () => {
    selectedGravIdx = Math.max(0, Number($("msnGravSelect").value || 0));
    selectedEntity = { kind: "grav", index: selectedGravIdx };
    refreshGravSelectors();
    drawArenaCanvas();
  });

  document.querySelectorAll("#msnPaneMeta input, #msnPaneMeta textarea").forEach((el) => {
    el.addEventListener("input", () => { syncMetaFromForm(); scheduleMissionValidation(); });
    el.addEventListener("change", () => { syncMetaFromForm(); scheduleMissionValidation(); });
  });

  document.querySelectorAll("#msnPaneShips input, #msnPaneShips select").forEach((el) => {
    if (el.id === "msnShipSelect") return;
    const handler = () => {
      syncShipFromForm();
      refreshRosterSelectors();
      scheduleMissionValidation();
    };
    el.addEventListener("input", handler);
    el.addEventListener("change", handler);
  });

  document.querySelectorAll("#msnPaneContacts input, #msnPaneContacts select").forEach((el) => {
    if (el.id === "msnContactSelect" || el.id === "msnGravSelect") return;
    const isGrav = el.id.startsWith("msnGrav");
    const handler = () => {
      if (isGrav) {
        syncGravFromForm();
        refreshGravSelectors();
      } else {
        syncContactFromForm();
        refreshContactSelectors();
      }
      scheduleMissionValidation();
    };
    el.addEventListener("input", handler);
    el.addEventListener("change", handler);
  });

  $("msnObjType").addEventListener("change", () => {
    syncObjectiveFromForm();
    refreshObjectiveForm();
    scheduleMissionValidation();
  });
  for (const oid of ["msnObjHostile", "msnObjSafe", "msnObjTarget", "msnObjBerth", "msnObjAbort", "msnCampMode"]) {
    $(oid)?.addEventListener("change", () => {
      syncObjectiveFromForm();
      scheduleMissionValidation();
    });
  }
  $("msnAddVcBtn").addEventListener("click", () => {
    if (!missionDoc?.objective) return;
    if (!Array.isArray(missionDoc.objective.victory_conditions)) missionDoc.objective.victory_conditions = [];
    const defCid = missionDoc.contacts?.[0]?.id || "target_01";
    missionDoc.objective.victory_conditions.push({ kind: "neutralize_contacts", contact_ids: [defCid] });
    renderCampaignVcRows();
    scheduleMissionValidation();
  });

  // Freight & Sector Contracts (LS-04 parity)
  $("msnContractSelect")?.addEventListener("change", () => {
    selectedContractIdx = Math.max(0, Number($("msnContractSelect").value || 0));
    loadSelectedContractFields();
  });
  $("msnAddContractBtn")?.addEventListener("click", () => {
    if (!missionDoc) return;
    if (!Array.isArray(missionDoc.contracts)) missionDoc.contracts = [];
    const contacts = Array.isArray(missionDoc.contacts) ? missionDoc.contacts : [];
    const firstBerth = contacts.find((c) => c.kind === "berth")?.id || missionDoc.berth?.id || "";
    const firstCargo = contacts.find((c) => c.kind === "salvage")?.id || contacts[0]?.id || "";
    const n = missionDoc.contracts.length + 1;
    missionDoc.contracts.push({
      id: `freight_run_${n}`,
      kind: firstCargo && firstBerth ? "haul_salvage" : "contested_delivery",
      title: `Belt Freight Delivery ${n}`,
      customer: "Belt Yard Union Logistics",
      cargo_label: "Refined Ice Core (480 kg)",
      ...(firstCargo ? { target_id: firstCargo } : {}),
      ...(firstBerth ? { dest_berth: firstBerth } : {}),
      reward_credits: 950,
      deadline_s: 3600.0,
    });
    selectedContractIdx = missionDoc.contracts.length - 1;
    refreshContractSelectors();
    scheduleMissionValidation();
  });
  $("msnRemoveContractBtn")?.addEventListener("click", () => {
    if (!missionDoc || !Array.isArray(missionDoc.contracts) || missionDoc.contracts.length === 0) return;
    missionDoc.contracts.splice(selectedContractIdx, 1);
    selectedContractIdx = Math.max(0, selectedContractIdx - 1);
    refreshContractSelectors();
    scheduleMissionValidation();
  });
  document.querySelectorAll("#msnPaneContracts input, #msnPaneContracts select").forEach((el) => {
    if (el.id === "msnContractSelect") return;
    const handler = () => {
      syncContractFromForm();
      const sel = $("msnContractSelect");
      const ctr = missionDoc?.contracts?.[selectedContractIdx];
      if (sel && sel.options[selectedContractIdx] && ctr) {
        sel.options[selectedContractIdx].textContent = `${ctr.id} · ${ctr.reward_credits} Cr · ${ctr.kind}`;
      }
      scheduleMissionValidation();
    };
    el.addEventListener("input", handler);
    el.addEventListener("change", handler);
  });

  // Canvas pointer interaction (select, drag entity, pan & wheel zoom)
  const cvs = $("missionArenaCanvas");
  cvs.addEventListener("pointerdown", (ev) => {
    if (!missionDoc) return;
    const rect = cvs.getBoundingClientRect();
    const px = ((ev.clientX - rect.left) / rect.width) * cvs.width;
    const py = ((ev.clientY - rect.top) / rect.height) * cvs.height;
    dragLastPx = { x: px, y: py };
    const hit = hitTestEntity(px, py, cvs.width, cvs.height);
    if (hit) {
      selectedEntity = hit;
      dragMode = "entity";
      if (hit.kind === "ship") {
        selectedShipIdx = hit.index;
        refreshRosterSelectors();
        switchMTab("ships");
      } else if (hit.kind === "contact") {
        selectedContactIdx = hit.index;
        refreshContactSelectors();
        switchMTab("contacts");
      } else if (hit.kind === "grav") {
        selectedGravIdx = hit.index;
        refreshGravSelectors();
        switchMTab("contacts");
      }
      drawArenaCanvas();
    } else {
      dragMode = "pan";
    }
    cvs.setPointerCapture(ev.pointerId);
  });

  cvs.addEventListener("pointermove", (ev) => {
    if (!dragMode || !missionDoc) return;
    const rect = cvs.getBoundingClientRect();
    const px = ((ev.clientX - rect.left) / rect.width) * cvs.width;
    const py = ((ev.clientY - rect.top) / rect.height) * cvs.height;
    if (dragMode === "pan") {
      camCenter.u -= (px - dragLastPx.x) * camMetersPerPx;
      camCenter.v += (py - dragLastPx.y) * camMetersPerPx;
      dragLastPx = { x: px, y: py };
      drawArenaCanvas();
    } else if (dragMode === "entity") {
      const wPos = canvasToWorld(px, py, cvs.width, cvs.height);
      let ent = null;
      if (selectedEntity.kind === "ship") ent = missionDoc._shipsBuf[selectedEntity.index];
      else if (selectedEntity.kind === "contact") ent = missionDoc.contacts[selectedEntity.index];
      else if (selectedEntity.kind === "grav") ent = missionDoc.gravity_sources[selectedEntity.index];
      if (ent && Array.isArray(ent.position_m)) {
        ent.position_m[0] = Math.round(wPos.u);
        if (viewPlane === "xy") ent.position_m[1] = Math.round(wPos.v);
        else ent.position_m[2] = Math.round(wPos.v);
        if (selectedEntity.kind === "contact" && missionDoc.berth && missionDoc.berth.id === ent.id) {
          missionDoc.berth.position_m = [...ent.position_m];
        }
        if (selectedEntity.kind === "ship") loadSelectedShipFields();
        else if (selectedEntity.kind === "contact") loadSelectedContactFields();
        else refreshGravSelectors();
        scheduleMissionValidation();
      }
      dragLastPx = { x: px, y: py };
    }
  });

  const endDrag = () => { dragMode = null; };
  cvs.addEventListener("pointerup", endDrag);
  cvs.addEventListener("pointercancel", endDrag);

  cvs.addEventListener("wheel", (ev) => {
    ev.preventDefault();
    const factor = ev.deltaY > 0 ? 1.18 : 0.85;
    camMetersPerPx = Math.max(0.5, Math.min(500.0, camMetersPerPx * factor));
    drawArenaCanvas();
  }, { passive: false });

  // Persistence & Playtest buttons
  $("saveMissionBtn").addEventListener("click", saveMission);
  $("deleteMissionBtn").addEventListener("click", deleteMission);
  $("exportMissionJsonBtn").addEventListener("click", () => {
    syncMetaFromForm();
    bridge()?.openJsonModal(buildSerializableDoc());
  });
  $("playtestMissionBtn").addEventListener("click", playtestMission);

  if ($("csWizMissionCreateBtn")) {
    $("csWizMissionCreateBtn").addEventListener("click", async () => {
      $("suiteTabCs02")?.click();
      await new Promise((r) => setTimeout(r, 80));
      const rawTitle = ($("csWizMissionName")?.value || "Ceres Express Contract").trim();
      const kind = $("csWizMissionKind")?.value || "freight_contract";
      const slug = rawTitle.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "") || "custom_mission";
      const sid = slug.startsWith("custom_") ? slug : `custom_${slug}`;
      await loadPreset(kind);
      if (missionDoc) {
        missionDoc.scenario_id = sid;
        missionDoc.title = rawTitle;
        applyDocToForms(false);
        await saveMission();
        setMsnToast(`Wizard created '${sid}' (${rawTitle})! Click TEST IN SIM or PLAYTEST IN 3D.`);
      }
    });
  }
}

window.__ssv3MissionEditor = {
  onCatalogueUpdated(cat) {
    populateCatalogueDropdowns(cat);
  },
  async onActivated() {
    const cat = bridge()?.getCatalogue();
    if (cat) populateCatalogueDropdowns(cat);
    if (!initializedOnce) {
      initializedOnce = true;
      if (!missionDoc && missionLoadSeq === 0) {
        await loadPreset("combat_duel");
      }
    } else {
      drawArenaCanvas();
      scheduleMissionValidation();
    }
  },
};

wireMissionEditorEvents();
// Support opening directly via /creator#suite=cs02 or ?suite=cs02
const initHash = new URLSearchParams(window.location.hash ? window.location.hash.slice(1) : "");
const initQuery = new URLSearchParams(window.location.search);
if ((initHash.get("suite") || initQuery.get("suite")) === "cs02") {
  setTimeout(() => $("suiteTabCs02")?.click(), 80);
}
