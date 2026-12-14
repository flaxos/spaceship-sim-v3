extends RefCounted
## Presentation from existing own-ship and staged-course readings. Never issues commands.
static func finite_number(value: Variant) -> bool:
	return (value is float or value is int) and is_finite(float(value))

static func vector(value: Variant) -> Variant:
	if not value is Array or value.size() != 3:
		return null
	for component in value:
		if not finite_number(component):
			return null
	return Vector3(float(value[0]), float(value[1]), float(value[2]))

static func readings(snapshot: Dictionary, fresh: bool) -> Dictionary:
	var result := {"coast":"Closing estimate unavailable", "plan":"Rendezvous plan unavailable",
		"action":"Flip timing unavailable · Max-thrust estimate unavailable", "eligible":false}
	var target := str(snapshot.get("beacon_id", ""))
	var track: Variant = snapshot.get("tracks", {}).get(target)
	if not track is Dictionary or track.get("kind", "") not in ["station", "berth", "beacon"]:
		return result
	result.eligible = true
	if not fresh or track.get("lost", false) or track.get("bearing_only", false):
		result.coast = "Closing estimate unavailable · stale readings"
		return result
	var position: Variant = vector(snapshot.get("position_m"))
	var velocity: Variant = vector(snapshot.get("velocity_mps"))
	var destination: Variant = vector(snapshot.get("beacon_position_m"))
	var target_velocity: Variant = vector(snapshot.get("beacon_velocity_mps"))
	if position != null and velocity != null and destination != null and target_velocity != null:
		var offset: Vector3 = destination - position
		var distance := offset.length()
		var relative: Vector3 = velocity - target_velocity
		var closing := relative.dot(offset.normalized()) if distance > 0.01 else 0.0
		var sideways := (relative - offset.normalized() * closing).length()
		if closing <= 0.05:
			result.coast = "Closing %+.2f m/s · no closing estimate" % closing
		elif sideways > maxf(0.05, closing * 0.02):
			result.coast = "Closing %+.2f m/s · sideways drift; no estimate" % closing
		else:
			result.coast = "Coast ~%.0fs at %+.2f m/s · no stop" % [distance / closing, closing]
	var plan: Variant = snapshot.get("plotted_course")
	if not plan is Dictionary or plan.get("target_id") != target or not plan.get("feasible", false):
		return result
	if plan.get("arrival_mode") != "RENDEZVOUS" or plan.get("hazard_body") != null or plan.get("feasibility_note") != "NOMINAL":
		return result
	if not finite_number(plan.get("eta_s")) or float(plan.eta_s) <= 0:
		return result
	result.plan = "Rendezvous plan total ~%.0fs · at staging" % float(plan.eta_s)
	if int(plan.get("leg_count", 1)) == 1 and plan.get("via_waypoints_m", []).is_empty() and finite_number(plan.get("flip_time_s")) and float(plan.flip_time_s) >= 0 and float(plan.flip_time_s) <= float(plan.eta_s):
		result.action = "Plan flip +%.0fs · Max-thrust estimate unavailable" % float(plan.flip_time_s)
	return result
