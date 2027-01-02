extends RefCounted
## A lesson belongs to the ship. Only this client knows what its pilot has selected or opened.
const Labels = preload("res://readout_labels.gd")


static func prompt(snapshot: Dictionary, local: Dictionary) -> Dictionary:
	var lesson: Dictionary = snapshot.shakedown
	var guide: Dictionary = lesson.get("guide", {})
	var stick: bool = local.get("source") == "HOTAS"
	var action := str(guide.get("action_hotas" if stick else "action_kb", ""))
	var check := str(guide.get("confirm", ""))
	var gid := str(lesson.get("gate_id", ""))
	var held: Array = snapshot.get("held_seats", [])
	var owners: Dictionary = snapshot.get("seat_owners", {})
	var mode := str(snapshot.get("assist_mode", "MANUAL"))
	var destination := str(lesson.get("target_id", ""))
	var selected := str(local.get("selected", ""))
	var coach: Variant = lesson.get("coaching")
	var warning := str(coach.get("code", "")) if coach is Dictionary else ""
	var dock: Variant = snapshot.get("dock_metrics")
	var ready: bool = dock is Dictionary and dock.get("corridor_ok", false)
	if lesson.get("completed", false):
		return _pause("Shakedown complete.", str(lesson.get("progress_detail", "")))
	if not local.get("fresh", false):
		return _pause("Wait for live readings before flying.", "The ship's last readings may be out of date.")
	if not local.get("focused", true):
		return _pause("Return to the game window.", "Check the drive before continuing.")
	if local.get("shipos", false):
		if not snapshot.get("hud_bus_online", true):
			return _pause("Type hud on and press Enter.", "The flight display should light up again.")
		return _pause("Press F1 to close ShipOS and return to Helm.", "Flight keys work again when the terminal closes.")
	if not snapshot.get("hud_bus_online", true):
		return _pause("Press F1 to open ShipOS.", "Type hud on and press Enter to restore the flight display.")
	if snapshot.get("owner") == null:
		return _pause("Press Enter to take the helm.", "Look for ‘Helm is yours’ on the display.")
	if "helm" not in held:
		return _pause("Another pilot has the helm.", "Wait for the pilot to release Helm with Backspace.")
	if local.get("cut_pending", false):
		return _pause("Wait for the drive to cut.", "Release the flight controls.")
	if not snapshot.get("armed", false):
		if not snapshot.get("neutral_ready", false) or not local.get("neutral", true):
			return _pause("Centre the sticks and idle the throttle." if stick else "Release the flight keys and leave thrust at zero.",
				"Wait for the controls to read neutral before arming.")
		if gid != "M0.1":
			return _pause("Press Enter to rearm the drive.", "Use 0 to coast. Space cuts power and requires rearming.")
	if warning == "UNDAMPED_SPIN":
		return _pause("Press Y to stop the spin. Release the turn controls.", "Wait for attitude hold to slow the rotation.")
	if gid == "M0.5" and mode == "ALIGN_TARGET" and snapshot.get("target_id") == destination:
		if snapshot.get("assist_phase") == "BORE_LOCK":
			return _pause("Facing Buoy Alpha. Press X to fly by hand.", "After taking over, raise thrust with ] to reach 28 m/s.")
		return _pause("Let the ship turn towards Buoy Alpha.", "Wait for ‘Facing selection’ before pressing X.")
	if gid in ["M0.5", "M0.6", "M0.9"] and mode != "MANUAL":
		return _pause("Press X to take over from assist.", "Look for manual control before changing thrust.")
	if gid == "M0.5" and selected != destination and float(snapshot.get("speed_mps", 0.0)) < 0.5 and not stick:
		return _pause("Press Tab until you select Buoy Alpha.", "Press N to face it, or use the arrows to line up by hand.")
	if gid == "M0.9" and warning in ["COOL_DRIVE", "THERMAL_TRIP"] and float(snapshot.get("delivered", 0.0)) < 0.02:
		return _station("engineering", "Engineering", "F6", local, held, owners, action, check)
	if gid == "M0.10":
		if local.get("engineering", false):
			return _pause("Press F6 to close Engineering.", "Ops is next. Open it with F7.")
		if snapshot.get("sensor_mode") == "PASSIVE" and int(snapshot.get("sensor_ping_ticks", 0)) > 0:
			return _pause("Leave sensors on Passive. Wait for the ping to end.", "Check for Drift 03 in the contact list.")
		return _station("ops", "Ops", "F7", local, held, owners, action, check)
	if gid == "M0.11" and local.get("ops", false):
		return _pause("Press F7 to close Ops.", "The docking scope needs a clear view.")
	if gid == "M0.8" or (gid == "M0.11" and not ready):
		if mode in ["GOTO_TARGET", "DOCK_ALIGN"]:
			if snapshot.get("target_id") != destination:
				return _pause("Press X to cancel the approach to the other destination.", "The lesson needs " + Labels.text(destination) + ".")
			if mode == "GOTO_TARGET" and gid == "M0.8":
				return {"action": "Let the ship approach Buoy Beta. X returns control to you.", "check": check, "blocked": false}
		if selected != destination and mode != "DOCK_ALIGN":
			return _pause("Press Tab until you select %s." % Labels.text(destination),
				"Selected now · %s" % Labels.text(selected))
	return {"action": action, "check": check, "blocked": false}


static func _station(key: String, name: String, shortcut: String, local: Dictionary, held: Array,
		owners: Dictionary, action: String, check: String) -> Dictionary:
	if key not in held and owners.get(key) != null:
		return _pause("Ask your %s crewmate to help." % name, action)
	if not local.get(key, false):
		return _pause("Press %s to open %s." % [shortcut, name], check)
	if key not in held:
		return _pause("Select Claim %s to take the seat." % ("Eng" if key == "engineering" else name),
			"The button changes to Release.")
	return {"action": action, "check": check, "blocked": false}


static func _pause(action: String, check: String) -> Dictionary:
	return {"action": action, "check": check, "blocked": true}
