extends RefCounted
## Display text only. Commands and snapshots retain their original identifiers.
const LABELS := {
	"tutorial_01": "Flight training", "shakedown_00": "Ship shakedown",
	"tactical_lesson_01": "Tactical CIC lesson",
	"tactical_weapons_01": "Tactical weapons range",
	"probe_ambush_01": "Ceres Shadow Ambush",
	"drone_target_alpha": "Drone Alpha", "vesper_freighter": "Freighter Vesper", "range_end": "Range End",
	"drone_bravo": "Drone Bravo", "hulk_charlie": "Hulk Charlie", "raider_delta": "Raider Delta", "weapons_range_end": "Weapons Range End",
	"ceres_ridge_rock": "Ceres Ridge Asteroid", "ambush_raider_01": "Ambush Raider", "ambush_skiff_02": "Ambush Skiff", "ceres_marker": "Ceres Nav Marker",
	"shadow_probe_01": "Shadow Probe 01", "belt_torch_01": "Belt Torch 01",
	"encounter_01": "Encounter 01", "tactical_escort_01": "Tactical Escort 01",
	"salvage_job_01": "Salvage Job 01", "knife_fight_01": "Valkyrie Pass Duel",
	"vanguard": "UCS Vanguard", "corsair_raider": "Corsair Raider",
	"jackal_skiff": "Jackal Skiff", "valkyrie_relay": "Valkyrie Relay",
	"rocinante": "UCS Meridian", "opfor_corvette": "Raider Corvette",
	"mule_tug": "Mule Tug", "morrigan_a": "Vanguard Alpha", "iron_crown": "Iron Crown",
	"bastion_ally": "UCS Bastion", "iron_wing_01": "Iron Wing 01", "iron_wing_02": "Iron Wing 02",
	"belt_nav_relay": "Belt Nav Relay", "prospect_barge_01": "Prospector Barge 01",
	"ceres_berth": "Ceres Berth", "tycho_dock": "Tycho Dock",
	"cryo_hauler_09": "Cryo-Hauler 09", "ceres_station_dock": "Ceres Station Dock",
	"pallas_drop": "Pallas Drop", "syndicate_picket_01": "Syndicate Picket 01",
	"syndicate_enforcer_01": "Syndicate Enforcer", "escape_nav": "Escape Nav",
	"raider_corvette_01": "Corsair Corvette", "courier_halcyon": "Courier Halcyon",
	"ceres_ring_station": "Ceres Ring Station", "syndicate_relay_01": "Syndicate Relay 01",
	"gunship_hulk_04": "Gunship Hulk 04", "coalition_scrapper_01": "Coalition Salvage Cutter",
	"syndicate_jammer_01": "Syndicate Jammer 01", "ganymede_outpost": "Ganymede Outpost",
	"salvage_ice_core_01": "Ice Core Recovery",
	"freight_pod_08": "Freight Pod 08",
	"ceres_north_collar": "Ceres North Collar",
	"tycho_south_collar": "Tycho South Collar",
	"lab_courier": "Hesper training courier", "corvette_escort": "Meridian escort corvette",
	"kestrel_recon": "Kestrel scout", "heavy_tug": "Belt salvage tug",
	"morrigan_patrol": "Vanguard patrol", "bastion_gunship": "Bastion gunship",
	"drift_03": "Drift 03", "tug_12": "Tug 12", "last_berth_01": "Last Berth",
	"berth_alpha": "Berth Alpha", "abort_buoy": "Abort Buoy", "ceres_orbit_hub": "Ceres Orbit Hub",
	"corsair_01": "Corsair 01", "safe_nav": "Safe Harbor", "lark_17": "Lark 17",
	"strander_01": "Strander 01", "salvage_pod_01": "Salvage Pod 01",
	"approach_beacon": "Approach beacon", "nav_beacon": "Training beacon",
	"nav_buoy_alpha": "Buoy Alpha", "buoy_beta": "Buoy Beta", "drydock_collar_02": "Drydock Collar 02", "lab_ship": "Training ship",
	"TARGET_REL": "Target relative", "SECTOR_INERTIAL": "Sector reference", "BODY_ORBIT": "Orbital reference",
	"SHIP-REL": "Ship relative", "TGT-REL": "Target relative", "INERTIAL": "Inertial",
	"MANUAL": "Manual flight", "ALIGN_PROGRADE": "Face travel", "FLIP_RETROGRADE": "Face against travel",
	"HARD_FLIP_BURN": "Hard flip & burn",
	"ALIGN_TARGET": "Face target", "HOLD_ATTITUDE": "Hold orientation", "KILL_VELOCITY": "Cancel drift",
	"GOTO_TARGET": "Approach target", "DOCK_ALIGN": "Align for docking", "PLOT_COURSE": "Follow course", "ORBIT_HOLD": "Hold orbit",
	"ORBIT_PLAN": "Orbit plan", "HOLDING": "Holding", "EXECUTING": "Executing", "QUEUED": "Queued", "APPROVED": "Approved",
	"COAST_NUMERIC": "Coasting", "COAST_ANALYTIC": "Coasting", "POWERED": "Powered burn", "DOCKED": "Docked",
	"hesper_01": "Hesper 01", "ceres_low_depot": "Ceres Low Depot", "ceres_high_depot": "Ceres High Depot",
	"tycho_station": "Wick Yard", "hygiea_shipyard": "Wick-Hygiea Shipyard", "tycho_union": "Belt Yard Union", "epstein_torch": "Longburn drive",
	"ALIGN": "Turning", "BURN": "Accelerating", "COAST": "Coasting", "FLIP": "Turning to brake",
	"BRACE": "Brace for flip", "HARD_FLIP": "Combat flip", "HARD_BURN": "Hard burn", "RCS_TRIM": "RCS trim",
	"BRAKE": "Braking", "PASS": "Passing target", "IDLE": "Standing by",
	"BORE_LOCK": "Facing selection", "HOLD": "Holding steady",
	"RENDEZVOUS": "Match velocity", "FLYBY": "Fly past", "DOCK": "Dock", "ORBIT": "Orbit",
	"SMALL_CANOPY": "Direct canopy", "MEDIUM_DECK": "Flight deck", "LARGE_CIC": "Armored CIC",
	"FWD_OPTICAL": "Forward optical", "AFT_RETRO": "Aft retro-cam", "DOCK_CAM": "Docking cam", "SYNTHETIC_WIRE": "Synthetic wireframe",
	"PASSIVE": "Passive", "ACTIVE": "Active",
	"LOCKED": "Locked", "COARSE": "Coarse", "BEARING_ONLY": "Bearing only", "OCCLUDED": "Out of sight", "LOST": "Lost",
	"HELM_COCKPIT": "Bridge view", "CONSOLE_LOOK": "Console view", "ORBIT_EXTERIOR": "Exterior orbit", "TARGET_TRACK": "Target camera",
	"SILENT_COAST": "Silent hold", "TRACK_ONLY": "Track only", "EVADE_INCOMING": "Evade incoming",
	"DEFEND_POINT": "Point defense", "ENGAGE_AUTHORIZED": "Engage weapons free",
	"reactor_breach": "Reactor breach", "mobility_kill": "Mobility kill", "hull_shatter": "Hull shatter",
}

const REASON_LABELS := {
	"wrong_seat": "Claim that station first",
	"occupied": "Station already held by another crew member",
	"unowned": "Claim station first",
	"not_armed": "Arm the drive first [Enter]",
	"not_neutral": "Centre controls before arming",
	"drive_too_hot": "Drive still above 550 K — cool before resetting",
	"thermal_trip": "Drive tripped on heat — cool below 550 K and reset",
	"heat_soak_trip": "Heatsink saturated — deploy radiators and cool",
	"thermal_derate": "Drive hot — thrust reduced by thermal limiter",
	"bank_limited": "One drive bank isolated — thrust capped at 50%",
	"power_limited": "Drive bus power-limited — check reactor allocation",
	"capacitor_low": "Defence capacitor low — recharging from Engineering PD bus",
	"out_of_ammo": "40mm PDC magazine empty",
	"out_of_countermeasures": "Countermeasure rack empty",
	"ping_cooling": "LIDAR capacitor cooling — wait a few seconds before next sweep",
	"no_sensor_lock": "No solid sensor lock on target",
	"coarse_lock_hold": "Coarse track only — switch sensors Active or ping",
	"off_boresight": "Align ship nose within 2.6° to fire fixed railgun",
	"off_boresight_align_nose": "Align ship nose within 2.6° for railgun lock",
	"pdc_blind_arc": "Threat in PDC blind arc — roll ship to unmask turret",
	"outside_dock_corridor": "Outside docking corridor — check scope limits",
	"need_hard_latch": "Dock and hard-latch at a berth first",
	"bridge_already_windowless": "Armored CIC is already windowless",
	"no_bridge_shutters": "No armor shutters on this hull",
	"no_synthetic_wall": "No camera wall on direct canopy hull",
	"optics_destroyed": "Hull optics destroyed — drydock repair required",
	"stale_decision": "Situation changed — review updated options",
	"request_pending": "Previous order still executing",
	"g_loc": "Crew G-load limit reached — thrust throttled to 25%",
	"drive_exhausted": "Main reaction mass exhausted",
	"rcs_exhausted": "RCS propellant exhausted",
	"forbidden_scope": "Your station credentials do not authorize that action",
	"out_of_tether_range": "Too far to grapple — close within magnetic winch range (<= 85 m, or 45 m hull clearance)",
	"relative_speed_too_high": "Relative speed too high — match within 0.85 m/s",
	"already_attached": "Tow line already attached",
	"no_tether_winch": "This hull has no industrial tow winch",
	"wrong_receiving_berth": "Wrong receiving berth — ship keeps custody; divert to booked collar",
	"outside_receiving_collar": "Cargo outside receiving collar — bring pod within 120 m",
	"collar_speed_too_high": "Cargo moving too fast for collar — slow under 1.5 m/s",
	"no_active_salvage_contract": "No active salvage job — accept job or check completed receipt",
	"contract_already_completed": "Job already completed and paid — receipt issued once",
	"already_seated": "Already holding another station in crew mode — release or hand off first",
	"no_handoff_offer": "No active handoff offer for this station",
	"target_forbidden_scope": "Selected crew console is not authorized for that station",
	"target_forbidden_ship": "Selected crew console is not authorized for this ship",
	"target_offline": "Selected crew console is offline or revoked",
	"missing_handoff_target": "Choose a receiving crew member first",
	"sim_disconnected": "Simulation bridge offline — waiting for reconnect",
	"handoff_offered": "Station handoff offered — awaiting relief acceptance",
	"handoff_accepted": "Station handoff accepted",
	"lock_required": "Designate fire-control lock first [LOCK TGT]",
	"lock_acquiring": "Fire-control solution acquiring — hold steady for solid lock",
	"lock_broken": "Weapon lock broken by enemy countermeasures or jamming — re-designate",
	"invalid_lock_target": "Cannot lock non-combat navigational beacons or berths",
	"invalid_torpedo_target": "Torpedoes require a combat or ship contact",
	"invalid_missile_target": "Interceptor missiles require a combat or ship contact",
	"out_of_torpedoes": "Torpedo magazine dry",
	"out_of_ordnance": "Ordnance rack dry",
	"no_torpedo_tubes": "Hull has no torpedo launch tubes fitted",
	"no_ordnance_pod": "No external ordnance pod fitted",
	"weapon_cycling": "Launch tube cycling — wait a moment",
	"silent_coast_hold": "Defence batteries held in Silent Hold — switch Weapons Policy to Point Defense",
	"pdc_offline": "40mm PDC turret ring offline — dispatch Engineering patch",
	"pdc_burst_ordered": "Manual 40mm PDC burst fired",
	"salvo_ripple_queued": "Ripple salvo away — staggered tubes firing",
	"lock_started": "Acquiring fire-control lock solution",
	"lock_acquired": "Solid weapon lock achieved — ECCM terminal seeker ready",
	"lock_cleared": "Fire-control lock dropped",
}

const OUTCOME_LABELS := {
	"VICTORY": "MISSION COMPLETE",
	"VICTORY_ALPHA": "HOSTILES NEUTRALIZED — VICTORY",
	"VICTORY_BETA": "SHIP DISABLED — HOSTILES PREVAILED",
	"DEFEAT": "SHIP DISABLED — MISSION FAILED",
	"DOCKED": "DOCKED AT BERTH",
	"ABORTED_SAFE": "SAFE ABORT COMPLETE",
	"COMPLETE": "OBJECTIVE COMPLETE",
	"RESCUED": "RESCUE COMPLETE",
	"FAILED_DEADLINE": "DEADLINE MISSED",
	"FAILED": "MISSION FAILED",
	"WITHDRAWN": "WITHDRAWN SAFELY",
	"SUCCESS": "OPERATION COMPLETE",
	"PARTIAL": "PARTIAL COMPLETION",
	"DRAW": "STALEMATE",
}


static func text(value: Variant) -> String:
	if value == null or str(value).is_empty():
		return "None"
	var raw := str(value)
	return LABELS.get(raw, raw.replace("_", " ").capitalize())


static func reason_label(value: Variant) -> String:
	if value == null or str(value).is_empty():
		return ""
	var raw := str(value)
	if REASON_LABELS.has(raw):
		return str(REASON_LABELS[raw])
	var low := raw.to_lower()
	if REASON_LABELS.has(low):
		return str(REASON_LABELS[low])
	if low.begins_with("subsystem_destroyed:"):
		return "%s destroyed" % text(low.substr(20))
	if low.begins_with("subsystem_offline:"):
		return "%s offline" % text(low.substr(18))
	return raw.replace("_", " ").capitalize()


static func outcome_label(value: Variant) -> String:
	if value == null or str(value).is_empty():
		return "COMPLETE"
	var raw := str(value).to_upper()
	if OUTCOME_LABELS.has(raw):
		return str(OUTCOME_LABELS[raw])
	if raw.begins_with("VICTORY_"):
		return "VICTORY · %s" % raw.substr(8)
	return raw.replace("_", " ").capitalize()


static func contact_name(value: Variant) -> String:
	if value == null or str(value).is_empty():
		return "NONE"
	var raw := str(value)
	if LABELS.has(raw):
		return str(LABELS[raw])
	var low := raw.to_lower()
	if LABELS.has(low):
		return str(LABELS[low])
	return raw.to_upper()


static func pretty_id(value: Variant) -> String:
	if value == null or str(value).strip_edges().is_empty():
		return "None"
	var raw := str(value).strip_edges()
	if LABELS.has(raw):
		return str(LABELS[raw])
	var low := raw.to_lower()
	if LABELS.has(low):
		return str(LABELS[low])
	if low.ends_with("_kg"):
		raw = raw.substr(0, raw.length() - 3)
		low = raw.to_lower()
	for pref in ["wallet_player_", "wallet_", "acct_", "acc_"]:
		if low.begins_with(pref) and raw.length() > pref.length():
			raw = raw.substr(pref.length())
			break
	var parts := raw.replace("-", "_").split("_", false)
	var out: Array[String] = []
	for p in parts:
		var ps := str(p)
		var pl := ps.to_lower()
		if pl in ["rcs", "pdc", "o2", "co2", "ew", "iff", "cic", "npc", "au", "leo", "l4", "l5", "sol", "icrf", "bci", "hq"]:
			out.push_back(ps.to_upper())
		elif ps.is_valid_int():
			out.push_back(ps)
		else:
			out.push_back(ps.substr(0, 1).to_upper() + ps.substr(1).to_lower())
	return " ".join(out) if not out.is_empty() else raw
