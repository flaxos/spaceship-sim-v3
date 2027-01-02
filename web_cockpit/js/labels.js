// Display-only bridge labels mirrored from cockpit/readout_labels.gd.
// Commands, protocol payloads, and snapshot IDs keep their exact wire values.

export const CONTACT_LABELS = {
  vanguard: "UCS Vanguard",
  drone_target_alpha: "Drone Alpha",
  vesper_freighter: "Freighter Vesper",
  range_end: "Range End",
  corsair_raider: "Corsair Raider",
  jackal_skiff: "Jackal Skiff",
  valkyrie_relay: "Valkyrie Relay",
  rocinante: "UCS Meridian",
  opfor_corvette: "Raider Corvette",
  mule_tug: "Mule Tug",
  morrigan_a: "Vanguard Alpha",
  iron_crown: "Iron Crown",
  bastion_ally: "UCS Bastion",
  iron_wing_01: "Iron Wing 01",
  iron_wing_02: "Iron Wing 02",
  belt_nav_relay: "Belt Nav Relay",
  prospect_barge_01: "Prospector Barge 01",
  ceres_berth: "Ceres Berth",
  tycho_dock: "Wick Yard Dock",
  cryo_hauler_09: "Cryo-Hauler 09",
  ceres_station_dock: "Ceres Station Dock",
  pallas_drop: "Pallas Drop",
  syndicate_picket_01: "Syndicate Picket 01",
  syndicate_enforcer_01: "Syndicate Enforcer",
  escape_nav: "Escape Nav",
  raider_corvette_01: "Corsair Corvette",
  courier_halcyon: "Courier Halcyon",
  ceres_ring_station: "Ceres Ring Station",
  syndicate_relay_01: "Syndicate Relay 01",
  gunship_hulk_04: "Gunship Hulk 04",
  coalition_scrapper_01: "Coalition Salvage Cutter",
  syndicate_jammer_01: "Syndicate Jammer 01",
  ganymede_outpost: "Ganymede Outpost",
  corsair_01: "Corsair 01",
  safe_nav: "Safe Harbor",
  lark_17: "Lark 17",
  drift_03: "Drift 03",
  tug_12: "Tug 12",
  strander_01: "Strander 01",
  salvage_pod_01: "Salvage Pod 01",
  freight_pod_08: "Freight Pod 08",
  ceres_north_collar: "Ceres North Collar",
  tycho_south_collar: "Wick Yard South Collar",
  salvage_ice_core_01: "Ice Core Recovery",
  resolute: "Resolute",
  nav_beacon: "Training Beacon",
  nav_buoy_alpha: "Buoy Alpha",
  buoy_beta: "Buoy Beta",
  berth_alpha: "Berth Alpha",
  abort_buoy: "Abort Buoy",
  ceres_orbit_hub: "Ceres Orbit Hub",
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
  lab_courier: "Hesper Courier",
  corvette_escort: "Meridian Corvette",
  kestrel_recon: "Kestrel Scout",
  heavy_tug: "Belt Salvage Tug",
  morrigan_patrol: "Vanguard Patrol",
  bastion_gunship: "Bastion Gunship",
};

export const FACTION_LABELS = {
  tycho_union: "Belt Yard Union",
  ceres_combine: "Ceres Combine",
  pallas_syndicate: "Pallas Syndicate",
  coalition_navy: "Coalition Navy",
};

export const POLICY_LABELS = {
  SILENT_COAST: "Silent hold (Passive)",
  TRACK_ONLY: "Track only (PDC standby)",
  EVADE_INCOMING: "Evade incoming (RCS jink)",
  DEFEND_POINT: "Point defense (PDC intercept)",
  ENGAGE_AUTHORIZED: "Weapons free (Engage target)",
};

export const REASON_LABELS = {
  wrong_seat: "Claim this station first",
  occupied: "Station is already held by another crew member",
  unowned: "Claim station first",
  not_armed: "Arm the drive first",
  not_neutral: "Center flight controls before arming",
  drive_too_hot: "Drive still above 550 K — cool before resetting",
  thermal_trip: "Drive tripped on heat — cool below 550 K and reset",
  heat_soak_trip: "Heatsink saturated — deploy radiators and cool",
  thermal_derate: "Drive hot — thrust reduced by thermal limiter",
  bank_limited: "One drive bank isolated — thrust capped at 50%",
  power_limited: "Drive bus power-limited — check reactor split",
  capacitor_low: "Defence capacitor low — recharging from Engineering PD power bus",
  out_of_ammo: "40mm PDC magazine empty",
  out_of_countermeasures: "Countermeasure rack empty",
  ping_cooling: "LIDAR capacitor cooling — wait a few seconds before next sweep",
  silent_coast_hold: "Defence batteries held in Silent Hold — switch Weapons Policy to Point Defense",
  no_sensor_lock: "No solid sensor lock on selected contact",
  coarse_lock_hold: "Coarse track only — switch sensors Active or ping",
  off_boresight: "Align ship nose within 2.6° to fire fixed railgun",
  off_boresight_align_nose: "Ask Helm to align nose within 2.6° for railgun",
  pdc_blind_arc: "Threat in PDC blind arc — ask Helm to roll ship",
  outside_dock_corridor: "Outside docking corridor — check alignment and speed",
  need_hard_latch: "Hard latch at a berth first",
  forbidden_scope: "This console is not paired for that station",
  stale_decision: "Situation updated — review current choices",
  request_pending: "Previous order still in progress",
  g_loc: "Crew G-load limit reached — thrust throttled to 25%",
  drive_exhausted: "Main reaction mass exhausted",
  rcs_exhausted: "RCS propellant exhausted",
  out_of_tether_range: "Too far to grapple — close within magnetic winch range (<= 85 m, or 45 m hull clearance)",
  relative_speed_too_high: "Relative speed too high — match within 0.85 m/s",
  already_attached: "Tow line already attached",
  no_tether_winch: "This hull has no industrial tow winch",
  wrong_receiving_berth: "Wrong receiving berth — ship keeps custody; divert to booked collar",
  outside_receiving_collar: "Cargo outside receiving collar — bring pod within 120 m",
  collar_speed_too_high: "Cargo moving too fast for collar — slow under 1.5 m/s",
  no_active_salvage_contract: "No active salvage job — accept job or check completed receipt",
  contract_already_completed: "Job already completed and paid — receipt issued once",
  already_seated: "Already holding another station in crew mode — release or hand off first",
  no_handoff_offer: "No active handoff offer for this station",
  target_forbidden_scope: "Selected crew console is not authorized for that station",
  target_forbidden_ship: "Selected crew console is not authorized for this ship",
  target_offline: "Selected crew console is offline or revoked",
  missing_handoff_target: "Choose a receiving crew member first",
  sim_disconnected: "Simulation bridge offline — waiting for reconnect",
  handoff_offered: "Station handoff offered — awaiting relief acceptance",
  handoff_accepted: "Station handoff accepted",
  ws_closed: "Bridge link dropped — reconnecting",
  lock_required: "Designate fire-control lock first",
  lock_acquiring: "Fire-control solution acquiring — wait for solid lock",
  lock_broken: "Weapon lock broken by enemy countermeasures or jamming — re-designate",
  invalid_lock_target: "Cannot lock navigational beacons or docking berths",
  invalid_torpedo_target: "Torpedoes require a ship or combat contact",
  invalid_missile_target: "Missiles require a ship or combat contact",
  out_of_torpedoes: "Torpedo tubes dry",
  out_of_ordnance: "Ordnance rack dry",
  no_torpedo_tubes: "No torpedo tubes fitted on this hull",
  no_ordnance_pod: "No external ordnance pod fitted",
  weapon_cycling: "Launch tube cycling",
  pdc_offline: "40mm PDC turret ring offline — dispatch Engineering patch",
  pdc_burst_ordered: "Manual 40mm PDC burst fired",
  salvo_ripple_queued: "Ripple salvo away — staggered tubes firing",
  lock_started: "Acquiring fire-control lock solution",
  lock_acquired: "Solid weapon lock achieved — ECCM seeker ready",
  lock_cleared: "Fire-control lock dropped",
};

export const OUTCOME_LABELS = {
  VICTORY: "MISSION COMPLETE",
  VICTORY_ALPHA: "HOSTILES NEUTRALIZED — VICTORY",
  VICTORY_BETA: "SHIP DISABLED — HOSTILES PREVAILED",
  DEFEAT: "SHIP DISABLED — MISSION FAILED",
  DOCKED: "DOCKED AT BERTH",
  ABORTED_SAFE: "SAFE ABORT COMPLETE",
  COMPLETE: "OBJECTIVE COMPLETE",
  CERTIFIED: "SHIP SHAKEDOWN CERTIFIED",
  COMPLIED_TOLL: "TOLL COMPLIED — PASSAGE CLEARED",
  RESCUED: "RESCUE COMPLETE",
  FAILED_DEADLINE: "DEADLINE MISSED",
  FAILED: "MISSION FAILED",
  WITHDRAWN: "WITHDRAWN SAFELY",
  SUCCESS: "OPERATION COMPLETE",
  PARTIAL: "PARTIAL COMPLETION",
  DRAW: "ENGAGEMENT DRAW",
};

export function policyLabel(code) {
  const key = String(code || "TRACK_ONLY").toUpperCase();
  return POLICY_LABELS[key] || key.replaceAll("_", " ");
}

export function reasonLabel(code) {
  if (!code) return "";
  const raw = String(code);
  const low = raw.toLowerCase();
  if (REASON_LABELS[raw]) return REASON_LABELS[raw];
  if (REASON_LABELS[low]) return REASON_LABELS[low];
  if (low.startsWith("subsystem_destroyed:")) return `${subsystemLabel(low.slice(20))} destroyed`;
  if (low.startsWith("subsystem_offline:")) return `${subsystemLabel(low.slice(18))} offline`;
  return raw.replaceAll("_", " ");
}

export function outcomeLabel(code) {
  if (!code) return "IN PROGRESS";
  const key = String(code).toUpperCase();
  return OUTCOME_LABELS[key] || key.replaceAll("_", " ");
}

export function scopeLabel(scope) {
  const s = String(scope || "").toLowerCase();
  if (s === "admin") return "All stations";
  if (s === "observer") return "Observer";
  if (s === "shipos:exec") return "ShipOS";
  if (s === "seat:cut") return "Master Cut";
  if (s.startsWith("seat:")) return s.slice(5).replace(/^\w/, (c) => c.toUpperCase());
  return s;
}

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

export function factionLabel(code) {
  const key = String(code || "").toLowerCase();
  return FACTION_LABELS[key] || key.replaceAll("_", " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

export function formatMissionClock(tick) {
  const sec = Math.max(0, Math.floor((Number(tick) || 0) / 60));
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}
