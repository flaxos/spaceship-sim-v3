// Spaceship Sim V3 — Creation Suite & Shipyard Studio (/creator, CS-01 · ADR-095)
// Zero-build ES module talking directly to /api/v2/creator/* on standalone (:8780), PU (:8770), or Web Cockpit (:8765).

const STORAGE_PU_ADMIN = "pu_ceres_admin_token";
const STORAGE_PU_TOKEN = "pu_ceres_bearer_token";
const STORAGE_V1_TOKEN = "ssv3_api_token";
const STORAGE_CREATOR_TOKEN = "ssv3_creator_bearer_token";

const ROADMAP_MODULES = {
  cs02: {
    title: "CS-02 · VISUAL MISSION & ENCOUNTER EDITOR",
    desc: "2D top-down & orbital spatial arena canvas to place ships, stations, derelicts, asteroid hazards, AI doctrines, sensor overrides, and win/loss conditions — exporting standard declarative scenario JSON with 1-click AI feasibility verification.",
  },
  cs03: {
    title: "CS-03 · STORY, DIALOGUE & CAMPAIGN ARCHITECT",
    desc: "Node-graph narrative editor for branching comms hails ([1]..[3]), faction reputation gates, time-delayed light-speed transmissions, and multi-mission campaign arcs with persistent fleet carry-over.",
  },
  cs04: {
    title: "CS-04 · LIVE GAME MASTER / DIRECTOR CONSOLE",
    desc: "Real-time Asymmetric Boss/DM Console for solo practice or multi-crew sessions: Fog-of-War omniscient tactical map, live wave & ambush spawning, subsystem fault injection, dynamic live hails, and Director event timelines.",
  },
  cs05: {
    title: "CS-05 · ATTRIBUTE, ECONOMY & DOCTRINE TUNER",
    desc: "Spreadsheet & curve-preview tuning tables for G-stress/acceleration-aid physiology, sensor/EW constants, AI combat profiles, and Persistent Universe station commodity stocks & industrial recipes.",
  },
  cs06: {
    title: "CS-06 · STAR SYSTEM, ORBIT & STATION ARCHITECT",
    desc: "Interactive Keplerian orbital sandbox for authoring custom moons, stations, Lagrange depots, berth collars, and custom universe catalogues with multi-year ephemeris stability checks.",
  },
  cs07: {
    title: "CS-07 · MODULAR HULL KITBASHER, LIVERY & PLUME FX",
    desc: "Procedural 3D hull assembly from bow/midship/drive/nacelle/weapon modules with custom faction liveries, decal registries, and engine plume RGB/Mach-diamond visual profiles.",
  },
  cs08: {
    title: "CS-08 · COMBAT PROVING GROUNDS & MOD PACK MANAGER",
    desc: "Headless 60 Hz Monte Carlo duel simulator (win-rate, TTK, ammo/fuel & heat telemetry) plus deterministic single-file .ssv3pack mod bundle export/import with content_hash multiplayer parity.",
  },
};

const hashParams = new URLSearchParams(window.location.hash ? window.location.hash.slice(1) : "");
const queryParams = new URLSearchParams(window.location.search);

function resolveInitialToken() {
  const fromUrl =
    hashParams.get("admin_token") ||
    queryParams.get("admin_token") ||
    hashParams.get("token") ||
    queryParams.get("token") ||
    "";
  if (fromUrl) {
    try {
      window.localStorage.setItem(STORAGE_CREATOR_TOKEN, fromUrl);
    } catch (_e) {}
    return fromUrl;
  }
  try {
    return (
      window.localStorage.getItem(STORAGE_CREATOR_TOKEN) ||
      window.localStorage.getItem(STORAGE_PU_ADMIN) ||
      window.localStorage.getItem(STORAGE_PU_TOKEN) ||
      window.localStorage.getItem(STORAGE_V1_TOKEN) ||
      ""
    );
  } catch (_e) {
    return "";
  }
}

let bearerToken = resolveInitialToken();
let lastSpawnedPuShip = "";
let catalogue = {
  hulls: {},
  engines: {},
  weapons: {},
  pdcs: {},
  loadouts: {},
  quarantined: [],
  can_write: true,
  pu_spawn_available: false,
  playtest_available: false,
};
let activeSubTab = "hull";
let lastResolvedHull = null;
let validateTimer = null;

const $ = (id) => document.getElementById(id);

function buildUniverseHref(shipId = "") {
  const frag = new URLSearchParams();
  const tok = bearerToken || hashParams.get("token") || queryParams.get("token") || "";
  const adm = hashParams.get("admin_token") || queryParams.get("admin_token") || "";
  if (adm) frag.set("admin_token", adm);
  else if (tok) frag.set("token", tok);
  const sid = String(shipId || lastSpawnedPuShip || "").trim().toLowerCase();
  if (sid) frag.set("ship", sid);
  const qs = frag.toString();
  return qs ? `/universe#${qs}` : "/universe";
}

function syncUniverseBridgeLinks(shipId = "") {
  if (shipId) lastSpawnedPuShip = String(shipId).trim().toLowerCase();
  const href = buildUniverseHref(shipId);
  for (const id of ["creatorPlayUniverseBtn", "creatorPuNavLink", "spawnPuPlayLink"]) {
    const el = $(id);
    if (el) el.setAttribute("href", href);
  }
}

function setToast(msg, isError = false) {
  const el = $("actionStatusToast");
  if (!el) return;
  el.textContent = msg;
  el.classList.toggle("error", Boolean(isError));
}

async function apiCall(method, path, body = null) {
  const headers = { Accept: "application/json" };
  if (bearerToken) {
    headers.Authorization = `Bearer ${bearerToken}`;
  }
  const opts = { method, headers };
  if (body !== null) {
    headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const resp = await fetch(path, opts);
  let data = {};
  try {
    data = await resp.json();
  } catch (_e) {}
  return { status: resp.status, ok: resp.ok, data };
}

function fmtDv(mps) {
  const v = Number(mps || 0);
  if (v >= 10000) return `${(v / 1000).toFixed(1)} km/s`;
  return `${Math.round(v)} m/s`;
}

function fmtDuration(sec) {
  const s = Number(sec || 0);
  if (s >= 86400) return `${(s / 86400).toFixed(1)} d`;
  if (s >= 3600) return `${(s / 3600).toFixed(1)} h`;
  if (s >= 120) return `${(s / 60).toFixed(1)} min`;
  return `${s.toFixed(0)} s`;
}

function populateSelect(sel, mapObj, selectedValue, labelFn) {
  if (!sel) return;
  const prev = selectedValue || sel.value;
  sel.replaceChildren();
  const keys = Object.keys(mapObj || {}).sort((a, b) => {
    const sa = Boolean(mapObj[a]?.is_stock);
    const sb = Boolean(mapObj[b]?.is_stock);
    if (sa !== sb) return sa ? 1 : -1; // Custom items first!
    return a.localeCompare(b);
  });
  for (const k of keys) {
    const item = mapObj[k];
    const opt = document.createElement("option");
    opt.value = k;
    const tag = item?.is_stock ? "STOCK" : "CUSTOM";
    opt.textContent = labelFn ? labelFn(k, item, tag) : `[${tag}] ${item?.title || item?.name || k} (${k})`;
    sel.appendChild(opt);
  }
  if (prev && keys.includes(prev)) {
    sel.value = prev;
  } else if (keys.length > 0) {
    sel.value = keys[0];
  }
}

function refreshSelectors() {
  populateSelect($("hullCloneSelect"), catalogue.hulls, $("hullCloneSelect")?.value);
  populateSelect($("hullDefaultLoadout"), catalogue.loadouts, $("hullDefaultLoadout")?.value || "standard");
  populateSelect($("hullEngineSelect"), catalogue.engines, $("hullEngineSelect")?.value || "epstein_torch");

  const railgunsOnly = {};
  for (const [wid, w] of Object.entries(catalogue.weapons || {})) {
    if (w.kind === "RAILGUN") railgunsOnly[wid] = w;
  }
  populateSelect($("hullRailgunSelect"), railgunsOnly, $("hullRailgunSelect")?.value || "stock_railgun_standard");
  populateSelect($("hullPdcSelect"), catalogue.pdcs, $("hullPdcSelect")?.value || "stock_pdc_40mm_nariman");

  populateSelect($("engineCloneSelect"), catalogue.engines, $("engineCloneSelect")?.value);
  populateSelect($("weaponCloneSelect"), catalogue.weapons, $("weaponCloneSelect")?.value);
  populateSelect($("pdcCloneSelect"), catalogue.pdcs, $("pdcCloneSelect")?.value);

  renderCustomInventory();
}

function renderCustomInventory() {
  const box = $("customInventoryList");
  if (!box) return;
  box.replaceChildren();
  const entries = [];
  for (const [catName, mapObj, idField] of [
    ["hulls", catalogue.hulls, "hull_id"],
    ["engines", catalogue.engines, "profile_id"],
    ["weapons", catalogue.weapons, "weapon_id"],
    ["pdcs", catalogue.pdcs, "pdc_id"],
    ["loadouts", catalogue.loadouts, "loadout_id"],
  ]) {
    for (const [id, doc] of Object.entries(mapObj || {})) {
      if (!doc.is_stock) {
        entries.push({ catName, id: doc[idField] || id, title: doc.title || doc.name || id, doc });
      }
    }
  }
  if (entries.length === 0 && (!catalogue.quarantined || catalogue.quarantined.length === 0)) {
    const empty = document.createElement("div");
    empty.className = "inv-item";
    empty.style.color = "var(--muted)";
    empty.textContent = "No custom overlay files yet — author & click SAVE to create your first custom asset.";
    box.appendChild(empty);
    return;
  }
  for (const item of entries) {
    const row = document.createElement("div");
    row.className = "inv-item";
    const lbl = document.createElement("span");
    lbl.textContent = `[${item.catName.toUpperCase()}] ${item.title} (${item.id})`;
    const loadBtn = document.createElement("button");
    loadBtn.type = "button";
    loadBtn.className = "btn teal";
    loadBtn.style.padding = "3px 8px";
    loadBtn.style.fontSize = "10px";
    loadBtn.textContent = "EDIT";
    loadBtn.addEventListener("click", () => {
      if (item.catName === "hulls") {
        switchSubTab("hull");
        applyHullToForm(item.doc, false);
      } else if (item.catName === "engines") {
        switchSubTab("engine");
        applyEngineToForm(item.doc, false);
      } else if (item.catName === "weapons") {
        switchSubTab("weapon");
        applyWeaponToForm(item.doc, false);
      } else if (item.catName === "pdcs") {
        switchSubTab("pdc");
        applyPdcToForm(item.doc, false);
      }
    });
    row.appendChild(lbl);
    row.appendChild(loadBtn);
    box.appendChild(row);
  }
  for (const q of catalogue.quarantined || []) {
    const row = document.createElement("div");
    row.className = "inv-item";
    row.style.borderColor = "var(--alert-red)";
    row.style.color = "var(--danger)";
    row.textContent = `[QUARANTINED] ${q.category}/${q.file}: ${q.reason}`;
    box.appendChild(row);
  }
}

async function loadCatalogue() {
  const res = await apiCall("GET", "/api/v2/creator/catalogue");
  if (res.status === 401) {
    $("overlayMeta").textContent = "Authentication required on this gateway — paste Admin/Bearer token and click AUTH.";
    $("writeAccessBadge").textContent = "401 AUTH REQ";
    $("writeAccessBadge").className = "pill danger";
    setToast("401 Unauthorized: enter your Persistent Universe Admin token in the top bar.", true);
    return false;
  }
  if (!res.ok) {
    setToast(`Failed to load catalogue (HTTP ${res.status})`, true);
    return false;
  }
  catalogue = res.data;
  $("overlayMeta").textContent = `Overlay: ${catalogue.content_dir} · HASH ${catalogue.content_hash}`;
  if (catalogue.can_write) {
    $("writeAccessBadge").textContent = catalogue.pu_spawn_available ? "PU ADMIN · WRITE" : "LOCAL OVERLAY · WRITE";
    $("writeAccessBadge").className = "pill ok";
  } else {
    $("writeAccessBadge").textContent = "READ-ONLY (MEMBER)";
    $("writeAccessBadge").className = "pill amber";
  }
  $("spawnPuBtn").disabled = !catalogue.pu_spawn_available;
  $("playtestBtn").disabled = !catalogue.playtest_available;
  refreshSelectors();
  if (window.__ssv3MissionEditor && typeof window.__ssv3MissionEditor.onCatalogueUpdated === "function") {
    window.__ssv3MissionEditor.onCatalogueUpdated(catalogue);
  }
  if (window.__ssv3StoryEditor && typeof window.__ssv3StoryEditor.onCatalogueUpdated === "function") {
    window.__ssv3StoryEditor.onCatalogueUpdated(catalogue);
  }
  if (window.__ssv3LiveDirector && typeof window.__ssv3LiveDirector.onCatalogueUpdated === "function") {
    window.__ssv3LiveDirector.onCatalogueUpdated(catalogue);
  }
  if (window.__ssv3AttributeStudio && typeof window.__ssv3AttributeStudio.onCatalogueUpdated === "function") {
    window.__ssv3AttributeStudio.onCatalogueUpdated(catalogue);
  }
  if (window.__ssv3StarSystemStudio && typeof window.__ssv3StarSystemStudio.onCatalogueUpdated === "function") {
    window.__ssv3StarSystemStudio.onCatalogueUpdated(catalogue);
  }
  if (window.__ssv3KitbashStudio && typeof window.__ssv3KitbashStudio.onCatalogueUpdated === "function") {
    window.__ssv3KitbashStudio.onCatalogueUpdated(catalogue);
  }
  if (window.__ssv3ProvingStudio && typeof window.__ssv3ProvingStudio.onCatalogueUpdated === "function") {
    window.__ssv3ProvingStudio.onCatalogueUpdated(catalogue);
  }
  return true;
}

function collectHullPayload() {
  const seats = ["helm"];
  document.querySelectorAll(".hull-seat-cb").forEach((cb) => {
    if (cb.checked && !seats.includes(cb.value)) seats.push(cb.value);
  });
  const L = Number($("hullLenM").value || 46);
  const W = Number($("hullBeamM").value || 12);
  const H = Number($("hullHeightM").value || 12);
  return {
    hull_id: $("hullId").value.trim().toLowerCase(),
    title: $("hullTitle").value.trim(),
    role_class: $("hullRole").value,
    visual_model: $("hullVisualModel").value,
    default_loadout: $("hullDefaultLoadout").value || "standard",
    dry_mass_kg: Number($("hullDryMassKg").value || 1200),
    main_fuel_cap_kg: Number($("hullMainFuelKg").value || 250),
    rcs_fuel_cap_kg: Number($("hullRcsFuelKg").value || 60),
    cargo_cap_kg: Number($("hullCargoCapKg").value || 200),
    max_safe_g: Number($("hullMaxSafeG").value || 2.2),
    reactor_max_mw: Number($("hullReactorMw").value || 18),
    radiator_area_m2: Number($("hullRadiatorM2").value || 35),
    heatsink_max_k: Number($("hullHeatsinkMaxK").value || 560),
    rcs_max_n: Number($("hullRcsMaxN").value || 800),
    rcs_torque_nm: Number($("hullRcsTorqueNm").value || 1100),
    engine_profile_id: $("hullEngineSelect").value,
    railgun_id: $("hullRailgunSelect").value,
    pdc_id: $("hullPdcSelect").value,
    cabin_class: $("hullCabinClass")?.value || "SECOND_CLASS",
    hab_berths: Number($("hullHabBerths")?.value ?? 6),
    berth_size_class: $("hullBerthSize")?.value || "MEDIUM",
    min_crew: Number($("hullMinCrew")?.value ?? 2),
    signature_multiplier: Number($("hullSigMult")?.value ?? 1.0),
    sensor_range_multiplier: Number($("hullSensMult")?.value ?? 1.0),
    mining_yield_multiplier: Number($("hullMineMult")?.value ?? 1.0),
    science_lab_tier: Number($("hullLabTier")?.value ?? 0),
    hardpoints: {
      pd_turrets: Number($("hpPdc").value || 0),
      railguns: Number($("hpRail").value || 0),
      torpedo_tubes: Number($("hpTorp").value || 0),
      cm_racks: Number($("hpCm").value || 0),
      tether_winch: Number($("hpTether").value || 0),
    },
    geometry: {
      dimensions_m: [L, W, H],
      bridge_class: $("hullBridgeClass").value,
    },
    enabled_seats: seats,
  };
}

function collectEnginePayload() {
  return {
    profile_id: $("engId").value.trim().toLowerCase(),
    name: $("engName").value.trim(),
    family: $("engFamily").value,
    max_thrust_n: Number($("engThrustN").value || 180000),
    isp_s: Number($("engIspS").value || 300000),
    max_power_w: Number($("engPowerW").value || 120000000),
    jet_efficiency: Number($("engEff").value || 0.9),
    heat_fraction: Number($("engHeatFrac").value || 0.00004),
    max_accel_g: Number($("engMaxG").value || 2.5),
  };
}

function collectWeaponPayload() {
  const kind = $("wpnKind").value;
  if (kind === "ORDNANCE") {
    return {
      weapon_id: $("wpnId").value.trim().toLowerCase(),
      title: $("wpnTitle").value.trim(),
      kind: "ORDNANCE",
      ordnance_family: $("ordFamily").value,
      ordnance_variant: $("ordVariant").value,
      ammo_cap: Number($("ordAmmoCap").value || 10),
      dry_mass_delta_kg: Number($("ordMassKg").value || 130),
    };
  }
  return {
    weapon_id: $("wpnId").value.trim().toLowerCase(),
    title: $("wpnTitle").value.trim(),
    kind: "RAILGUN",
    mount_type: $("wpnMount").value,
    gimbal_deg: $("wpnMount").value === "FIXED_FORWARD" ? 0 : Number($("wpnGimbalDeg").value || 8),
    projectile_mass_kg: Number($("wpnMassKg").value || 0.03),
    muzzle_velocity_mps: Number($("wpnMuzzleMps").value || 6000),
    charge_ticks: Number($("wpnChargeTicks").value || 35),
    capacitor_draw_mj: Number($("wpnCapMj").value || 2.5),
    recoil_ns: Number($("wpnRecoilNs").value || 180),
    subsystem_damage: Number($("wpnDamage").value || 0.65),
  };
}

function collectPdcPayload() {
  return {
    pdc_id: $("pdcId").value.trim().toLowerCase(),
    title: $("pdcTitle").value.trim(),
    caliber_mm: Number($("pdcCaliber").value || 40),
    tracer_speed_mps: Number($("pdcTracerMps").value || 2400),
    slew_rate_deg_s: Number($("pdcSlewDeg").value || 240),
    intercept_range_m: Number($("pdcIntRangeM").value || 900),
    strafe_range_m: Number($("pdcStrafeRangeM").value || 1500),
    fire_cone_deg: Number($("pdcConeDeg").value || 8),
    arc_cos_limit: Number($("pdcArcCos").value || -0.15),
    bursts_per_turret: Number($("pdcBursts").value || 24),
  };
}

function applyHullToForm(doc, cloneAsCustom = true) {
  if (!doc) return;
  const isStock = Boolean(doc.is_stock);
  $("hullId").value = isStock && cloneAsCustom ? `custom_${doc.hull_id}` : doc.hull_id;
  $("hullTitle").value = isStock && cloneAsCustom ? `Custom ${doc.title || doc.hull_id}` : (doc.title || doc.hull_id);
  $("hullRole").value = doc.role_class || "escort";
  $("hullVisualModel").value = doc.visual_model || (catalogue.stock_visual_models?.includes(doc.hull_id) ? doc.hull_id : "corvette_escort");
  const dims = doc.geometry?.dimensions_m || [46, 12, 12];
  $("hullLenM").value = dims[0];
  $("hullBeamM").value = dims[1];
  $("hullHeightM").value = dims[2];
  $("hullBridgeClass").value = doc.geometry?.bridge_class || "MEDIUM_DECK";
  if (doc.default_loadout && catalogue.loadouts?.[doc.default_loadout]) {
    $("hullDefaultLoadout").value = doc.default_loadout;
  }
  $("hullDryMassKg").value = doc.dry_mass_kg ?? 1200;
  $("hullMainFuelKg").value = doc.main_fuel_cap_kg ?? 250;
  $("hullRcsFuelKg").value = doc.rcs_fuel_cap_kg ?? 60;
  $("hullCargoCapKg").value = doc.cargo_cap_kg ?? 200;
  $("hullMaxSafeG").value = doc.max_safe_g ?? 2.2;
  $("hullReactorMw").value = doc.reactor_max_mw ?? 18;
  $("hullRadiatorM2").value = doc.radiator_area_m2 ?? 35;
  $("hullHeatsinkMaxK").value = doc.heatsink_max_k ?? 560;
  $("hullRcsMaxN").value = doc.rcs_max_n ?? 800;
  $("hullRcsTorqueNm").value = doc.rcs_torque_nm ?? 1100;
  if (doc.engine_profile_id && catalogue.engines?.[doc.engine_profile_id]) {
    $("hullEngineSelect").value = doc.engine_profile_id;
  }
  if (doc.railgun_id && catalogue.weapons?.[doc.railgun_id]) {
    $("hullRailgunSelect").value = doc.railgun_id;
  }
  if (doc.pdc_id && catalogue.pdcs?.[doc.pdc_id]) {
    $("hullPdcSelect").value = doc.pdc_id;
  }
  const hp = doc.hardpoints || {};
  $("hpPdc").value = hp.pd_turrets ?? 2;
  $("hpRail").value = hp.railguns ?? 1;
  $("hpTorp").value = hp.torpedo_tubes ?? 2;
  $("hpCm").value = hp.cm_racks ?? 12;
  $("hpTether").value = hp.tether_winch ?? 1;
  if ($("hullCabinClass")) $("hullCabinClass").value = doc.cabin_class || "SECOND_CLASS";
  if ($("hullHabBerths")) $("hullHabBerths").value = doc.hab_berths ?? 6;
  if ($("hullBerthSize")) $("hullBerthSize").value = doc.berth_size_class || "MEDIUM";
  if ($("hullMinCrew")) $("hullMinCrew").value = doc.min_crew ?? 2;
  if ($("hullSigMult")) $("hullSigMult").value = doc.signature_multiplier ?? 1.0;
  if ($("hullSensMult")) $("hullSensMult").value = doc.sensor_range_multiplier ?? 1.0;
  if ($("hullMineMult")) $("hullMineMult").value = doc.mining_yield_multiplier ?? 1.0;
  if ($("hullLabTier")) $("hullLabTier").value = doc.science_lab_tier ?? 0;

  const seats = new Set(doc.enabled_seats || ["helm"]);
  document.querySelectorAll(".hull-seat-cb").forEach((cb) => {
    cb.checked = seats.has(cb.value);
  });
  scheduleValidation();
}

function applyEngineToForm(doc, cloneAsCustom = true) {
  if (!doc) return;
  const isStock = Boolean(doc.is_stock);
  $("engId").value = isStock && cloneAsCustom ? `custom_${doc.profile_id}` : doc.profile_id;
  $("engName").value = isStock && cloneAsCustom ? `Custom ${doc.name}` : doc.name;
  $("engFamily").value = doc.family || "EPSTEIN_TORCH";
  $("engThrustN").value = doc.max_thrust_n ?? 180000;
  $("engIspS").value = doc.isp_s ?? 300000;
  $("engPowerW").value = doc.max_power_w ?? 120000000;
  $("engEff").value = doc.jet_efficiency ?? 0.9;
  $("engHeatFrac").value = doc.heat_fraction ?? 0.00004;
  $("engMaxG").value = doc.max_accel_g ?? 2.5;
  scheduleValidation();
}

function applyWeaponToForm(doc, cloneAsCustom = true) {
  if (!doc) return;
  const isStock = Boolean(doc.is_stock);
  $("wpnId").value = isStock && cloneAsCustom ? `custom_${doc.weapon_id.replace(/^stock_/, "")}` : doc.weapon_id;
  $("wpnTitle").value = isStock && cloneAsCustom ? `Custom ${doc.title}` : doc.title;
  $("wpnKind").value = doc.kind || "RAILGUN";
  toggleWeaponKindFields();
  if (doc.kind === "ORDNANCE") {
    $("ordFamily").value = doc.ordnance_family || "missile";
    $("ordVariant").value = doc.ordnance_variant || "guided";
    $("ordAmmoCap").value = doc.ammo_cap ?? 10;
    $("ordMassKg").value = doc.dry_mass_delta_kg ?? 130;
  } else {
    $("wpnMount").value = doc.mount_type || "FIXED_FORWARD";
    $("wpnGimbalDeg").value = doc.gimbal_deg ?? 0;
    $("wpnMassKg").value = doc.projectile_mass_kg ?? 0.03;
    $("wpnMuzzleMps").value = doc.muzzle_velocity_mps ?? 6000;
    $("wpnChargeTicks").value = doc.charge_ticks ?? 35;
    $("wpnCapMj").value = doc.capacitor_draw_mj ?? 2.5;
    $("wpnRecoilNs").value = doc.recoil_ns ?? 180;
    $("wpnDamage").value = doc.subsystem_damage ?? 0.65;
  }
  scheduleValidation();
}

function applyPdcToForm(doc, cloneAsCustom = true) {
  if (!doc) return;
  const isStock = Boolean(doc.is_stock);
  $("pdcId").value = isStock && cloneAsCustom ? `custom_${doc.pdc_id.replace(/^stock_/, "")}` : doc.pdc_id;
  $("pdcTitle").value = isStock && cloneAsCustom ? `Custom ${doc.title}` : doc.title;
  $("pdcCaliber").value = doc.caliber_mm ?? 40;
  $("pdcTracerMps").value = doc.tracer_speed_mps ?? 2400;
  $("pdcSlewDeg").value = doc.slew_rate_deg_s ?? 240;
  $("pdcIntRangeM").value = doc.intercept_range_m ?? 900;
  $("pdcStrafeRangeM").value = doc.strafe_range_m ?? 1500;
  $("pdcConeDeg").value = doc.fire_cone_deg ?? 8.0;
  $("pdcArcCos").value = doc.arc_cos_limit ?? -0.15;
  $("pdcBursts").value = doc.bursts_per_turret ?? 24;
  scheduleValidation();
}

function drawHullBlueprint(resolved) {
  const cvs = $("hullBlueprintCanvas");
  if (!cvs) return;
  const ctx = cvs.getContext("2d");
  const W = cvs.width;
  const H = cvs.height;
  ctx.clearRect(0, 0, W, H);
  ctx.fillStyle = "#030711";
  ctx.fillRect(0, 0, W, H);

  // Subtle meter grid
  ctx.strokeStyle = "rgba(41, 56, 84, 0.35)";
  ctx.lineWidth = 1;
  for (let x = 0; x < W; x += 40) {
    ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H); ctx.stroke();
  }
  for (let y = 0; y < H; y += 40) {
    ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke();
  }

  const dims = resolved?.geometry?.dimensions_m || [Number($("hullLenM").value || 46), Number($("hullBeamM").value || 12), Number($("hullHeightM").value || 12)];
  const lenM = Math.max(12, Number(dims[0]));
  const beamM = Math.max(4, Number(dims[1]));
  const scalePx = Math.min((W - 140) / lenM, (H - 64) / Math.max(beamM, 18));
  const cx = W * 0.5;
  const cy = H * 0.52;
  const halfL = (lenM * 0.5) * scalePx;
  const halfB = Math.max(10, (beamM * 0.5) * scalePx);

  // Drive bell (-X)
  ctx.fillStyle = "rgba(255, 178, 117, 0.25)";
  ctx.strokeStyle = "#ffb275";
  ctx.lineWidth = 1.6;
  ctx.beginPath();
  ctx.moveTo(cx - halfL, cy - halfB * 0.55);
  ctx.lineTo(cx - halfL - 14, cy - halfB * 0.8);
  ctx.lineTo(cx - halfL - 14, cy + halfB * 0.8);
  ctx.lineTo(cx - halfL, cy + halfB * 0.55);
  ctx.closePath();
  ctx.fill();
  ctx.stroke();

  // Main 1:1 hull silhouette (+X bow on right)
  ctx.fillStyle = "rgba(95, 212, 232, 0.14)";
  ctx.strokeStyle = "#7ce8ff";
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.moveTo(cx - halfL, cy - halfB * 0.72);
  ctx.lineTo(cx + halfL * 0.48, cy - halfB);
  ctx.lineTo(cx + halfL, cy - halfB * 0.28);
  ctx.lineTo(cx + halfL, cy + halfB * 0.28);
  ctx.lineTo(cx + halfL * 0.48, cy + halfB);
  ctx.lineTo(cx - halfL, cy + halfB * 0.72);
  ctx.closePath();
  ctx.fill();
  ctx.stroke();

  // 18m Station Dock Collar reference at bow (+L/2)
  const collarHalf = Math.max(4, 9.0 * scalePx);
  ctx.strokeStyle = "#62f5a8";
  ctx.lineWidth = 2.5;
  ctx.beginPath();
  ctx.moveTo(cx + halfL + 4, cy - collarHalf);
  ctx.lineTo(cx + halfL + 4, cy + collarHalf);
  ctx.stroke();

  // Muzzle & PDC markers
  const muzzles = resolved?.geometry?.muzzle_offsets_m;
  if (muzzles) {
    ctx.fillStyle = "#fd826b";
    for (const pt of muzzles.railgun || []) {
      const px = cx + Number(pt[0]) * scalePx;
      const py = cy + Number(pt[1]) * scalePx;
      ctx.fillRect(px - 3, py - 3, 6, 6);
    }
    ctx.fillStyle = "#ffb275";
    for (const pt of muzzles.pdc || []) {
      const px = cx + Number(pt[0]) * scalePx;
      const py = cy + Number(pt[1]) * scalePx;
      ctx.beginPath();
      ctx.arc(px, py, 3.5, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  ctx.fillStyle = "#9aa8c0";
  ctx.font = "11px 'Noto Sans Mono', monospace";
  ctx.fillText(`1:1 HULL PLANFORM · ${lenM.toFixed(1)}m × ${beamM.toFixed(1)}m × ${Number(dims[2]).toFixed(1)}m · RIG: ${resolved?.visual_model || $("hullVisualModel").value}`, 10, 18);
  ctx.fillStyle = "#62f5a8";
  ctx.fillText("BOW COLLAR (18m REF)", Math.min(W - 155, cx + halfL - 30), H - 10);
  ctx.fillStyle = "#ffb275";
  ctx.fillText("DRIVE BELL", Math.max(10, cx - halfL - 20), H - 10);
}

function drawPdcArcCanvas() {
  const cvs = $("pdcArcCanvas");
  if (!cvs) return;
  const ctx = cvs.getContext("2d");
  const W = cvs.width;
  const H = cvs.height;
  ctx.clearRect(0, 0, W, H);
  ctx.fillStyle = "#030711";
  ctx.fillRect(0, 0, W, H);

  const arcCos = Math.max(-0.35, Math.min(0.5, Number($("pdcArcCos").value || -0.15)));
  const halfAngleRad = Math.acos(arcCos); // e.g. acos(-0.15) ~ 98.6 deg from mount normal
  const pdCount = Math.max(0, Number($("hpPdc").value || 2));
  const cx = W * 0.5;
  const cy = H * 0.54;
  const R = 58;

  // Hull side silhouette
  ctx.strokeStyle = "#7ce8ff";
  ctx.lineWidth = 2;
  ctx.strokeRect(cx - 42, cy - 8, 84, 16);

  if (pdCount >= 1) {
    // Dorsal arc (-PI/2 is up)
    ctx.fillStyle = "rgba(98, 245, 168, 0.16)";
    ctx.strokeStyle = "#62f5a8";
    ctx.beginPath();
    ctx.moveTo(cx, cy - 8);
    ctx.arc(cx, cy - 8, R, -Math.PI * 0.5 - halfAngleRad, -Math.PI * 0.5 + halfAngleRad);
    ctx.closePath();
    ctx.fill();
    ctx.stroke();
  }
  if (pdCount >= 2) {
    // Ventral arc (+PI/2 is down)
    ctx.fillStyle = "rgba(95, 212, 232, 0.16)";
    ctx.strokeStyle = "#5fd4e8";
    ctx.beginPath();
    ctx.moveTo(cx, cy + 8);
    ctx.arc(cx, cy + 8, R, Math.PI * 0.5 - halfAngleRad, Math.PI * 0.5 + halfAngleRad);
    ctx.closePath();
    ctx.fill();
    ctx.stroke();
  }

  const degSpan = ((halfAngleRad * 180) / Math.PI).toFixed(1);
  ctx.fillStyle = "#9aa8c0";
  ctx.font = "11px 'Noto Sans Mono', monospace";
  ctx.fillText(`ELEVATION ARC DIAGRAM · ±${degSpan}° FROM MOUNT NORMAL · TURRETS ON HULL: ${pdCount}`, 10, 18);
}

function updateHullMetricsUI(metrics, resolved, warnings) {
  lastResolvedHull = resolved;
  $("metricDvUnloaded").textContent = fmtDv(metrics.delta_v_unloaded_mps);
  $("metricDvLoaded").textContent = fmtDv(metrics.delta_v_loaded_mps);
  $("metricTwr").textContent = `${metrics.twr_wet_g}G / ${metrics.twr_dry_g}G`;
  $("metricEndurance").textContent = fmtDuration(metrics.burn_endurance_s);

  const t03Val = Number(metrics.steady_radiator_03g_k || 0);
  const tMaxVal = Number(metrics.steady_radiator_max_k || 0);
  const t03 = $("metricTherm03g");
  t03.textContent = `${t03Val} K`;
  t03.className = `metric-val ${t03Val > (resolved?.heatsink_max_k || 560) ? "warn" : "ok"}`;

  const tmax = $("metricThermMax");
  tmax.textContent = `${tMaxVal} K`;
  tmax.className = `metric-val ${tMaxVal > 950 ? "danger" : tMaxVal > (resolved?.heatsink_max_k || 560) ? "warn" : "ok"}`;

  const rmar = $("metricReactorMargin");
  rmar.textContent = `${metrics.reactor_margin_mw >= 0 ? "+" : ""}${metrics.reactor_margin_mw} MW`;
  rmar.className = `metric-val ${metrics.reactor_margin_mw < 0 ? "danger" : "ok"}`;

  const darkKm = (Number(metrics.dark_detect_range_m || 0) / 1000).toFixed(1);
  const torchKm = (Number(metrics.torch_detect_range_m || 0) / 1000).toFixed(1);
  $("metricIrRange").textContent = `${darkKm} / ${torchKm} km`;

  const covPct = Number(metrics.pdc_coverage_pct || 0);
  const pcov = $("metricPdcCoverage");
  const blinds = metrics.pdc_blind_sectors?.length ? ` (blind: ${metrics.pdc_blind_sectors.join(",")})` : " (full)";
  pcov.textContent = `${covPct}%${blinds}`;
  pcov.className = `metric-val ${covPct < 65 ? "warn" : "ok"}`;

  const recoilNs = Number(resolved?.railgun_recoil_ns || 180);
  const rDv = Number(metrics.railgun_recoil_dv_mps || (recoilNs / Math.max(1, Number(metrics.wet_mass_kg || 2000)))).toFixed(3);
  $("metricRecoilDv").textContent = `${recoilNs.toFixed(0)} N·s (${rDv} m/s)`;

  const rc = metrics.role_certification;
  if ($("metricRoleCert") && rc) {
    $("metricRoleCert").textContent = `${rc.berth_size_class} · ${rc.cabin_class.replace("_CLASS", "")} (${rc.hab_berths}b) · Lab T${rc.science_lab_tier} · Crew ${rc.min_crew}+`;
  }

  const wList = $("certWarnings");
  wList.replaceChildren();
  if (warnings && warnings.length > 0) {
    for (const w of warnings) {
      const li = document.createElement("li");
      li.textContent = w;
      wList.appendChild(li);
    }
    wList.classList.remove("hidden");
  } else {
    wList.classList.add("hidden");
  }
  drawHullBlueprint(resolved);
}

async function runLiveValidation() {
  let category = "hull";
  let payload = null;
  if (activeSubTab === "hull") {
    category = "hull";
    payload = collectHullPayload();
  } else if (activeSubTab === "engine") {
    category = "engine";
    payload = collectEnginePayload();
  } else if (activeSubTab === "weapon") {
    category = "weapon";
    payload = collectWeaponPayload();
  } else {
    category = "pdc";
    payload = collectPdcPayload();
    drawPdcArcCanvas();
  }
  $("activeCategoryPill").textContent = category.toUpperCase();

  const res = await apiCall("POST", "/api/v2/creator/shipyard/validate", { category, data: payload });
  if (!res.ok) return;

  const banner = $("certBanner");
  if (!res.data.valid) {
    banner.textContent = `REJECTED · ${res.data.error}`;
    banner.classList.add("invalid");
    return;
  }

  banner.textContent = `CERTIFIED · ${category.toUpperCase()} CONSERVATION & SCHEMA VALID`;
  banner.classList.remove("invalid");

  if (category === "hull" && res.data.metrics) {
    updateHullMetricsUI(res.data.metrics, res.data.resolved, res.data.warnings);
  } else if (category === "engine" && res.data.resolved) {
    const d = res.data.resolved;
    const ve = Number(d.exhaust_velocity_mps || 0);
    const pctC = ((ve / 299792458.0) * 100).toFixed(3);
    const jetMw = ((0.5 * Number(d.max_thrust_n) * ve) / 1e6).toFixed(1);
    const heatMw = (Number(jetMw) * Number(d.heat_fraction)).toFixed(2);
    $("engPhysicsSummary").textContent = `v_e = ${(ve / 1000).toFixed(1)} km/s (${pctC}% c) · Jet Power = ${jetMw} MW · Waste Heat = ${heatMw} MW`;
  }
}

function scheduleValidation() {
  if (validateTimer) clearTimeout(validateTimer);
  validateTimer = setTimeout(runLiveValidation, 120);
}

async function saveCategoryItem(category, payload) {
  const res = await apiCall("POST", "/api/v2/creator/shipyard/save", { category, data: payload });
  if (!res.ok) {
    setToast(`Save rejected (${res.status}): ${res.data?.error || "unknown_error"}`, true);
    const banner = $("certBanner");
    banner.textContent = `SAVE REJECTED · ${res.data?.error || res.status}`;
    banner.classList.add("invalid");
    return null;
  }
  const savedId = res.data.item_id;
  await loadCatalogue();
  if (category === "engine") {
    $("hullEngineSelect").value = savedId;
  } else if (category === "weapon" && payload.kind === "RAILGUN") {
    $("hullRailgunSelect").value = savedId;
  } else if (category === "pdc") {
    $("hullPdcSelect").value = savedId;
  } else if (category === "hull") {
    $("hullCloneSelect").value = savedId;
  }
  setToast(`Saved [${category}] '${savedId}' to overlay (${res.data.content_hash}).`);
  await runLiveValidation();
  return res.data;
}

async function deleteCategoryItem(category, itemId) {
  if (!itemId) return;
  const res = await apiCall("DELETE", `/api/v2/creator/shipyard/${category}/${encodeURIComponent(itemId)}`);
  if (!res.ok) {
    setToast(`Delete failed (${res.status}): ${res.data?.error || "unknown_error"}`, true);
    return;
  }
  await loadCatalogue();
  setToast(`Deleted custom [${category}] '${itemId}' from overlay.`);
  scheduleValidation();
}

function switchSubTab(tab) {
  activeSubTab = tab;
  for (const key of ["hull", "engine", "weapon", "pdc"]) {
    const cap = key.charAt(0).toUpperCase() + key.slice(1);
    $(`tabBtn${cap}`).classList.toggle("active", key === tab);
    $(`pane${cap}`).classList.toggle("hidden", key !== tab);
  }
  if (tab === "pdc") drawPdcArcCanvas();
  scheduleValidation();
}

function toggleWeaponKindFields() {
  const isOrd = $("wpnKind").value === "ORDNANCE";
  $("railgunFields").classList.toggle("hidden", isOrd);
  $("ordnanceFields").classList.toggle("hidden", !isOrd);
  $("syncWeaponPhysicsBtn").classList.toggle("hidden", isOrd);
}

function syncRailgunConservation() {
  const m = Math.max(0.005, Number($("wpnMassKg").value || 0.03));
  const v = Math.max(1500, Number($("wpnMuzzleMps").value || 6000));
  const ekMj = (0.5 * m * v * v) / 1e6;
  const minCap = Math.max(0.5, ekMj / 0.55);
  const exactRecoil = m * v;
  $("wpnCapMj").value = (Math.ceil(minCap * 100) / 100).toFixed(2);
  $("wpnRecoilNs").value = exactRecoil.toFixed(1);
  scheduleValidation();
}

function wireEvents() {
  if (bearerToken) {
    $("creatorTokenInput").value = bearerToken;
  }
  $("creatorTokenBtn").addEventListener("click", async () => {
    bearerToken = $("creatorTokenInput").value.trim();
    syncUniverseBridgeLinks();
    try {
      if (bearerToken) window.localStorage.setItem(STORAGE_CREATOR_TOKEN, bearerToken);
      else window.localStorage.removeItem(STORAGE_CREATOR_TOKEN);
    } catch (_e) {}
    const ok = await loadCatalogue();
    if (ok) {
      setToast("Authenticated with Creation Suite API.");
      scheduleValidation();
    }
    if (window.__ssv3LiveDirector && typeof window.__ssv3LiveDirector.onAuthChanged === "function") {
      window.__ssv3LiveDirector.onAuthChanged();
    }
  });

  // Top Creation Suite 01..08 tabs
  document.querySelectorAll(".suite-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".suite-tab").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      const key = btn.dataset.suite;
      const allMains = [
        "shipyardMain",
        "missionMain",
        "storyMain",
        "directorMain",
        "attributesMain",
        "starSystemMain",
        "kitbashMain",
        "provingMain",
      ];
      if (key === "cs01") {
        $("roadmapPreviewPanel").classList.add("hidden");
        allMains.forEach((id) => $(id)?.classList.toggle("hidden", id !== "shipyardMain"));
      } else if (key === "cs02") {
        $("roadmapPreviewPanel").classList.add("hidden");
        allMains.forEach((id) => $(id)?.classList.toggle("hidden", id !== "missionMain"));
        if (window.__ssv3MissionEditor && typeof window.__ssv3MissionEditor.onActivated === "function") {
          window.__ssv3MissionEditor.onActivated();
        }
      } else if (key === "cs03") {
        $("roadmapPreviewPanel").classList.add("hidden");
        allMains.forEach((id) => $(id)?.classList.toggle("hidden", id !== "storyMain"));
        if (window.__ssv3StoryEditor && typeof window.__ssv3StoryEditor.onActivated === "function") {
          window.__ssv3StoryEditor.onActivated();
        }
      } else if (key === "cs04") {
        $("roadmapPreviewPanel").classList.add("hidden");
        allMains.forEach((id) => $(id)?.classList.toggle("hidden", id !== "directorMain"));
        if (window.__ssv3LiveDirector && typeof window.__ssv3LiveDirector.onActivated === "function") {
          window.__ssv3LiveDirector.onActivated();
        }
      } else if (key === "cs05") {
        $("roadmapPreviewPanel").classList.add("hidden");
        allMains.forEach((id) => $(id)?.classList.toggle("hidden", id !== "attributesMain"));
        if (window.__ssv3AttributeStudio && typeof window.__ssv3AttributeStudio.onActivated === "function") {
          window.__ssv3AttributeStudio.onActivated();
        }
      } else if (key === "cs06") {
        $("roadmapPreviewPanel").classList.add("hidden");
        allMains.forEach((id) => $(id)?.classList.toggle("hidden", id !== "starSystemMain"));
        if (window.__ssv3StarSystemStudio && typeof window.__ssv3StarSystemStudio.onActivated === "function") {
          window.__ssv3StarSystemStudio.onActivated();
        }
      } else if (key === "cs07") {
        $("roadmapPreviewPanel").classList.add("hidden");
        allMains.forEach((id) => $(id)?.classList.toggle("hidden", id !== "kitbashMain"));
        if (window.__ssv3KitbashStudio && typeof window.__ssv3KitbashStudio.onActivated === "function") {
          window.__ssv3KitbashStudio.onActivated();
        }
      } else if (key === "cs08") {
        $("roadmapPreviewPanel").classList.add("hidden");
        allMains.forEach((id) => $(id)?.classList.toggle("hidden", id !== "provingMain"));
        if (window.__ssv3ProvingStudio && typeof window.__ssv3ProvingStudio.onActivated === "function") {
          window.__ssv3ProvingStudio.onActivated();
        }
      } else {
        const info = ROADMAP_MODULES[key];
        $("roadmapPreviewTitle").textContent = info.title;
        $("roadmapPreviewDesc").textContent = info.desc;
        $("roadmapPreviewPanel").classList.remove("hidden");
        allMains.forEach((id) => $(id)?.classList.add("hidden"));
      }
    });
  });

  $("roadmapBackBtn").addEventListener("click", () => {
    document.querySelector('.suite-tab[data-suite="cs01"]').click();
  });

  // 4 Shipyard sub-tabs (scoped strictly to #shipyardMain)
  document.querySelectorAll("#shipyardMain .sub-tab").forEach((btn) => {
    btn.addEventListener("click", () => switchSubTab(btn.dataset.tab));
  });

  // Clone / load buttons
  $("hullLoadBtn").addEventListener("click", () => {
    const id = $("hullCloneSelect").value;
    applyHullToForm(catalogue.hulls?.[id], true);
  });
  $("engineLoadBtn").addEventListener("click", () => {
    const id = $("engineCloneSelect").value;
    applyEngineToForm(catalogue.engines?.[id], true);
  });
  $("weaponLoadBtn").addEventListener("click", () => {
    const id = $("weaponCloneSelect").value;
    applyWeaponToForm(catalogue.weapons?.[id], true);
  });
  $("pdcLoadBtn").addEventListener("click", () => {
    const id = $("pdcCloneSelect").value;
    applyPdcToForm(catalogue.pdcs?.[id], true);
  });

  $("wpnKind").addEventListener("change", () => {
    toggleWeaponKindFields();
    scheduleValidation();
  });
  $("syncWeaponPhysicsBtn").addEventListener("click", syncRailgunConservation);

  // Live validation on any form edit
  document.querySelectorAll("#shipyardMain input, #shipyardMain select").forEach((inp) => {
    inp.addEventListener("input", scheduleValidation);
    inp.addEventListener("change", scheduleValidation);
  });

  // Save & Delete actions
  $("saveHullBtn").addEventListener("click", () => saveCategoryItem("hull", collectHullPayload()));
  $("deleteHullBtn").addEventListener("click", () => deleteCategoryItem("hulls", $("hullId").value.trim().toLowerCase()));
  $("saveEngineBtn").addEventListener("click", () => saveCategoryItem("engine", collectEnginePayload()));
  $("deleteEngineBtn").addEventListener("click", () => deleteCategoryItem("engines", $("engId").value.trim().toLowerCase()));
  $("saveWeaponBtn").addEventListener("click", () => saveCategoryItem("weapon", collectWeaponPayload()));
  $("deleteWeaponBtn").addEventListener("click", () => deleteCategoryItem("weapons", $("wpnId").value.trim().toLowerCase()));
  $("savePdcBtn").addEventListener("click", () => saveCategoryItem("pdc", collectPdcPayload()));
  $("deletePdcBtn").addEventListener("click", () => deleteCategoryItem("pdcs", $("pdcId").value.trim().toLowerCase()));

  // JSON Export modal
  $("exportJsonBtn").addEventListener("click", () => {
    let obj = lastResolvedHull || collectHullPayload();
    if (activeSubTab === "engine") obj = collectEnginePayload();
    else if (activeSubTab === "weapon") obj = collectWeaponPayload();
    else if (activeSubTab === "pdc") obj = collectPdcPayload();
    $("jsonModalText").value = JSON.stringify(obj, null, 2);
    $("jsonModal").showModal();
  });
  $("closeJsonModalBtn").addEventListener("click", () => $("jsonModal").close());

  // 1-Click Godot Playtest
  $("playtestBtn").addEventListener("click", async () => {
    const hid = $("hullId").value.trim().toLowerCase();
    if (!catalogue.hulls?.[hid]) {
      const saved = await saveCategoryItem("hull", collectHullPayload());
      if (!saved) return;
    }
    const scen = $("playtestScenarioSelect").value;
    const res = await apiCall("POST", "/api/v2/creator/shipyard/playtest", {
      hull_id: hid,
      scenario_id: scen,
      loadout_id: $("hullDefaultLoadout").value || "standard",
    });
    if (!res.ok) {
      setToast(`Playtest failed: ${res.data?.error || res.status}`, true);
      return;
    }
    setToast(`Launched Godot 3D playtest (PID ${res.data.launched_pid}) for '${hid}' in ${scen}!`);
  });

  // 1-Click Spawn in Persistent Universe
  $("spawnPuBtn").addEventListener("click", async () => {
    const hid = $("hullId").value.trim().toLowerCase();
    if (!catalogue.hulls?.[hid]) {
      const saved = await saveCategoryItem("hull", collectHullPayload());
      if (!saved) return;
    }
    const body = {
      hull_id: hid,
      station_id: $("puStationSelect").value,
      drive_profile: $("hullEngineSelect").value,
    };
    const customSid = $("puShipIdInput").value.trim();
    if (customSid) body.ship_id = customSid;
    const res = await apiCall("POST", "/api/v2/creator/shipyard/spawn-pu", body);
    if (!res.ok) {
      setToast(`PU spawn failed: ${res.data?.error || res.data?.reason || res.status}`, true);
      return;
    }
    setToast(`Spawned '${res.data.ship_id}' (${res.data.hull_id} · ${res.data.drive_profile}) docked at ${res.data.station_id} (${res.data.berth_id}) — click OPEN SHIP IN UNIVERSE → to fly!`);
    syncUniverseBridgeLinks(res.data.ship_id);
  });

  if ($("csWizShipCreateBtn")) {
    $("csWizShipCreateBtn").addEventListener("click", async () => {
      document.querySelector('.suite-tab[data-suite="cs01"]')?.click();
      document.getElementById("tabBtnHull")?.click();
      const rawName = ($("csWizShipName")?.value || "Pioneer Fast Courier").trim();
      const role = $("csWizShipRole")?.value || "courier";
      const drv = $("csWizShipDrive")?.value || "epstein_torch";
      const slug = rawName.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "") || "custom_pioneer";
      const hid = slug.startsWith("custom_") ? slug : `custom_${slug}`;
      const presets = {
        courier: { len: 34, wid: 9, dm: 1200, fuel: 600, cargo: 2000, thrust: 28000, rg: 0, tp: 0, pdc: 1 },
        escort: { len: 46, wid: 12, dm: 1650, fuel: 420, cargo: 700, thrust: 36000, rg: 1, tp: 2, pdc: 2 },
        tug: { len: 58, wid: 20, dm: 2400, fuel: 700, cargo: 3500, thrust: 32000, rg: 0, tp: 0, pdc: 1 },
        gunship: { len: 68, wid: 18, dm: 3200, fuel: 800, cargo: 900, thrust: 52000, rg: 2, tp: 4, pdc: 4 },
      };
      const p = presets[role] || presets.courier;
      if ($("hullId")) $("hullId").value = hid;
      if ($("hullTitle")) $("hullTitle").value = rawName;
      if ($("hullRole")) $("hullRole").value = role;
      if ($("hullLen")) $("hullLen").value = String(p.len);
      if ($("hullWid")) $("hullWid").value = String(p.wid);
      if ($("hullDryMass")) $("hullDryMass").value = String(p.dm);
      if ($("hullMainFuel")) $("hullMainFuel").value = String(p.fuel);
      if ($("hullCargoCap")) $("hullCargoCap").value = String(p.cargo);
      if ($("hullThrust")) $("hullThrust").value = String(p.thrust);
      if ($("hullHpRail")) $("hullHpRail").value = String(p.rg);
      if ($("hullHpTorp")) $("hullHpTorp").value = String(p.tp);
      if ($("hullHpPdc")) $("hullHpPdc").value = String(p.pdc);
      if ($("hullEngineSelect") && [...$("hullEngineSelect").options].some((o) => o.value === drv)) {
        $("hullEngineSelect").value = drv;
      }
      await runLiveValidation();
      const saved = await saveCategoryItem("hull", collectHullPayload());
      if (saved) {
        setToast(`Wizard created '${hid}' (${rawName})! Next: click PLAYTEST or SPAWN IN PU.`);
      }
    });
  }
}

window.__ssv3CreatorBridge = {
  apiCall,
  getCatalogue: () => catalogue,
  reloadCatalogue: loadCatalogue,
  buildUniverseHref,
  syncUniverseBridgeLinks,
  openJsonModal: (obj) => {
    $("jsonModalText").value = JSON.stringify(obj, null, 2);
    $("jsonModal").showModal();
  },
};

(async function init() {
  wireEvents();
  syncUniverseBridgeLinks();
  const ok = await loadCatalogue();
  if (ok) {
    syncRailgunConservation();
    await runLiveValidation();
  } else {
    drawHullBlueprint(null);
  }
})();
