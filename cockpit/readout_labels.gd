extends RefCounted
## Display text only. Commands and snapshots retain their original identifiers.
const LABELS := {
	"tutorial_01": "Flight training", "shakedown_00": "Ship shakedown",
	"encounter_01": "Encounter 01", "tactical_escort_01": "Tactical Escort 01",
	"lab_courier": "Training courier", "corvette_escort": "Escort corvette",
	"kestrel_recon": "Kestrel scout", "heavy_tug": "Heavy Belt tug",
	"morrigan_patrol": "Vanguard patrol", "bastion_gunship": "Bastion gunship",
	"drift_03": "Drift 03", "tug_12": "Tug 12", "last_berth_01": "Last Berth",
	"corsair_01": "Corsair 01", "safe_nav": "Safe Harbor", "lark_17": "Lark 17",
	"strander_01": "Strander 01", "salvage_pod_01": "Salvage Pod 01",
	"approach_beacon": "Approach beacon", "nav_beacon": "Training beacon",
	"nav_buoy_alpha": "Buoy Alpha", "buoy_beta": "Buoy Beta", "drydock_collar_02": "Drydock Collar 02", "lab_ship": "Training ship",
	"TARGET_REL": "Target relative", "SECTOR_INERTIAL": "Sector reference", "BODY_ORBIT": "Orbital reference",
	"SHIP-REL": "Ship relative", "TGT-REL": "Target relative", "INERTIAL": "Inertial",
	"MANUAL": "Manual flight", "ALIGN_PROGRADE": "Face travel", "FLIP_RETROGRADE": "Face against travel",
	"ALIGN_TARGET": "Face target", "HOLD_ATTITUDE": "Hold orientation", "KILL_VELOCITY": "Cancel drift",
	"GOTO_TARGET": "Approach target", "DOCK_ALIGN": "Align for docking", "PLOT_COURSE": "Follow course", "ORBIT_HOLD": "Hold orbit",
	"ALIGN": "Turning", "BURN": "Accelerating", "COAST": "Coasting", "FLIP": "Turning to brake",
	"BRAKE": "Braking", "PASS": "Passing target", "IDLE": "Standing by",
	"BORE_LOCK": "Facing selection", "HOLD": "Holding steady",
	"RENDEZVOUS": "Match velocity", "FLYBY": "Fly past", "DOCK": "Dock", "ORBIT": "Orbit",
	"SMALL_CANOPY": "Direct canopy", "MEDIUM_DECK": "Flight deck", "LARGE_CIC": "Armored CIC",
	"FWD_OPTICAL": "Forward optical", "AFT_RETRO": "Aft retro-cam", "DOCK_CAM": "Docking cam", "SYNTHETIC_WIRE": "Synthetic wireframe",
	"PASSIVE": "Passive", "ACTIVE": "Active",
	"LOCKED": "Locked", "COARSE": "Coarse", "BEARING_ONLY": "Bearing only", "OCCLUDED": "Out of sight", "LOST": "Lost",
	"HELM_COCKPIT": "Bridge view", "CONSOLE_LOOK": "Console view", "ORBIT_EXTERIOR": "Exterior orbit", "TARGET_TRACK": "Target camera",
}


static func text(value: Variant) -> String:
	if value == null or str(value).is_empty():
		return "None"
	var raw := str(value)
	return LABELS.get(raw, raw.replace("_", " ").capitalize())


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
