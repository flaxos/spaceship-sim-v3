// Display-only bridge labels mirrored from cockpit/readout_labels.gd.
// Commands, protocol payloads, and snapshot IDs keep their exact wire values.

export const CONTACT_LABELS = {
  corsair_01: "Corsair 01",
  safe_nav: "Safe Harbor",
  lark_17: "Lark 17",
  drift_03: "Drift 03",
  tug_12: "Tug 12",
  strander_01: "Strander 01",
  salvage_pod_01: "Salvage Pod 01",
  nav_beacon: "Training Beacon",
  nav_buoy_alpha: "Buoy Alpha",
  buoy_beta: "Buoy Beta",
  drydock_collar_02: "Drydock Collar 02",
  approach_beacon: "Approach Beacon",
};

export const BRIDGE_CLASS_LABELS = {
  SMALL_CANOPY: "Direct Canopy",
  MEDIUM_DECK: "Flight Deck",
  LARGE_CIC: "Armored CIC",
};

export const CAM_WALL_LABELS = {
  FWD_OPTICAL: "Forward Optical",
  AFT_RETRO: "Aft Retro-Cam",
  DOCK_CAM: "Docking Cam",
  SYNTHETIC_WIRE: "Synthetic Wireframe",
};

export const SUBSYSTEM_LABELS = {
  auto: "Auto",
  drive_a: "Drive A",
  drive_b: "Drive B",
  reactor: "Reactor",
  radiators: "Radiators",
  sensors: "Sensors",
  pd_turret: "PDC Turret",
  rcs_quad: "RCS Thrusters",
  optics_cam: "Hull Optics",
};

export const DECK_LABELS = {
  bridge: "Bridge",
  ops_deck: "Ops Deck",
  magazine: "Magazine",
  cargo_bay: "Cargo Bay",
  engineering: "Engineering",
  drive_bay: "Drive Bay",
  none: "Auto",
};

export const HULL_LABELS = {
  lab_ship: "Training Ship",
  lab_courier: "Training Courier",
  corvette_escort: "Escort Corvette",
  kestrel_recon: "Kestrel Scout",
  heavy_tug: "Heavy Belt Tug",
  morrigan_patrol: "Vanguard Patrol",
  bastion_gunship: "Bastion Gunship",
};

export function contactLabel(id) {
  if (!id) return "NONE";
  const raw = String(id);
  const low = raw.toLowerCase();
  return CONTACT_LABELS[raw] || CONTACT_LABELS[low] || raw.toUpperCase();
}

export function bridgeClassLabel(code) {
  const key = String(code || "MEDIUM_DECK").toUpperCase();
  return BRIDGE_CLASS_LABELS[key] || key.replaceAll("_", " ");
}

export function camWallLabel(code) {
  const key = String(code || "FWD_OPTICAL").toUpperCase();
  return CAM_WALL_LABELS[key] || key.replaceAll("_", " ");
}

export function subsystemLabel(code) {
  const key = String(code || "auto").toLowerCase();
  return SUBSYSTEM_LABELS[key] || key.replaceAll("_", " ").toUpperCase();
}

export function deckLabel(code) {
  const key = String(code || "none").toLowerCase();
  return DECK_LABELS[key] || key.replaceAll("_", " ").toUpperCase();
}

export function hullLabel(code) {
  const key = String(code || "").toLowerCase();
  return HULL_LABELS[key] || String(code || "").toUpperCase();
}

export function formatMissionClock(tick) {
  const sec = Math.max(0, Math.floor((Number(tick) || 0) / 60));
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}
