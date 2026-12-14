extends RefCounted
## Display text only. Commands and snapshots retain their original identifiers.
const LABELS := {
	"tutorial_01": "Flight training", "shakedown_00": "Ship shakedown",
	"approach_beacon": "Approach beacon", "nav_beacon": "Training beacon",
	"nav_buoy_alpha": "Buoy Alpha", "buoy_beta": "Buoy Beta", "drydock_collar_02": "Drydock Collar 02", "lab_ship": "Training ship",
	"TARGET_REL": "Target relative", "SECTOR_INERTIAL": "Sector reference", "BODY_ORBIT": "Orbital reference",
	"MANUAL": "Manual flight", "ALIGN_PROGRADE": "Face travel", "FLIP_RETROGRADE": "Face against travel",
	"ALIGN_TARGET": "Face target", "HOLD_ATTITUDE": "Hold orientation", "KILL_VELOCITY": "Cancel drift",
	"GOTO_TARGET": "Approach target", "DOCK_ALIGN": "Align for docking",
	"ALIGN": "Turning", "BURN": "Accelerating", "COAST": "Coasting", "FLIP": "Turning to brake",
	"BRAKE": "Braking", "PASS": "Passing target", "IDLE": "Standing by",
	"RENDEZVOUS": "Match velocity", "FLYBY": "Fly past", "DOCK": "Dock", "ORBIT": "Orbit",
}
static func text(value: Variant) -> String:
	if value == null or str(value).is_empty():
		return "None"
	var raw := str(value)
	return LABELS.get(raw, raw.replace("_", " ").capitalize())
