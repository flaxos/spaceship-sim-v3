extends RefCounted
## Sprint 79 (ADR-073): Decoupled Hands-On Solo & Dual-VKB Combat Hotkey Resolver.
## Routes keyboard, 3D-viewport mouse clicks (UI-guarded), and HOTAS buttons exclusively
## through authoritative Wire v=3 ship intentions while strictly enforcing multi-crew seat ownership.

const ReadoutLabels = preload("res://readout_labels.gd")

const SUBSYS_ORDER := ["auto", "drive_a", "reactor", "pd_turret", "sensors", "radiators"]
const FLASH_DURATION_US := 320_000

var salvo_count: int = 2
var flash_slot: String = ""
var flash_until_us: int = 0


func set_salvo_count(n: int) -> void:
	salvo_count = clampi(n, 1, 4)


func trigger_flash(slot: String, now_us: int) -> void:
	flash_slot = slot
	flash_until_us = now_us + FLASH_DURATION_US if now_us > 0 else FLASH_DURATION_US


func active_flash_slot(now_us: int) -> String:
	if not flash_slot.is_empty() and now_us < flash_until_us:
		return flash_slot
	return ""


static func has_weapons(snapshot: Dictionary) -> bool:
	if snapshot.is_empty():
		return false
	return int(snapshot.get("railgun_ammo_cap", snapshot.get("railgun_ammo", 0))) > 0 \
		or int(snapshot.get("torpedo_ammo_cap", snapshot.get("torpedo_ammo", 0))) > 0 \
		or int(snapshot.get("ordnance_ammo_cap", snapshot.get("ordnance_ammo", 0))) > 0 \
		or int(snapshot.get("pd_ammo", 0)) > 0


static func best_combat_target(snapshot: Dictionary, selected_target: String) -> String:
	var tracks_v: Variant = snapshot.get("tracks")
	var tracks: Dictionary = tracks_v if tracks_v is Dictionary else {}
	if not selected_target.is_empty() and tracks.has(selected_target):
		var st: Dictionary = tracks[selected_target]
		if not bool(st.get("lost", false)) and (bool(st.get("hostile", false)) or str(st.get("kind", "")) in ["ship", "hostile"]):
			return selected_target
	var best_id := ""
	var best_rng := INF
	for tid in tracks:
		var tr: Dictionary = tracks[tid]
		if bool(tr.get("lost", false)):
			continue
		if bool(tr.get("hostile", false)) or str(tr.get("kind", "")) == "hostile":
			var r := float(tr.get("range_m", INF))
			if r < best_rng:
				best_rng = r
				best_id = str(tid)
	if not best_id.is_empty():
		return best_id
	return selected_target


static func next_threat_priority(snapshot: Dictionary) -> String:
	var th_v: Variant = snapshot.get("threats")
	if not (th_v is Array) or (th_v as Array).is_empty():
		return ""
	var threats: Array = th_v
	var cur_idx := -1
	for i in range(threats.size()):
		if threats[i] is Dictionary and bool((threats[i] as Dictionary).get("priority", false)):
			cur_idx = i
			break
	var next_idx := (cur_idx + 1) % threats.size()
	if threats[next_idx] is Dictionary:
		return str((threats[next_idx] as Dictionary).get("id", ""))
	return ""


static func next_subsystem(snapshot: Dictionary) -> String:
	var raw_sub: Variant = snapshot.get("target_subsystem", null)
	var cur := str(raw_sub).to_lower() if raw_sub != null else ""
	if cur.is_empty() or cur == "<null>":
		cur = "auto"
	var idx := SUBSYS_ORDER.find(cur)
	return SUBSYS_ORDER[(idx + 1) % SUBSYS_ORDER.size()]


func _ops_held(snapshot: Dictionary) -> bool:
	var held: Variant = snapshot.get("held_seats")
	return held is Array and ("ops" in (held as Array))


func _can_solo_claim_ops(snapshot: Dictionary) -> bool:
	if not bool(snapshot.get("solo_mode", false)):
		return false
	var owners: Variant = snapshot.get("seat_owners")
	if owners is Dictionary:
		var ops_owner: Variant = (owners as Dictionary).get("ops", null)
		if ops_owner != null and not str(ops_owner).is_empty():
			return false
	return true


func _fire_railgun_action(snapshot: Dictionary, is_pilot: bool, now_us: int) -> Dictionary:
	if not is_pilot:
		return {"handled": true, "denied": true, "toast": "Claim Helm first (Enter) to fire railgun"}
	if not bool(snapshot.get("armed", false)):
		return {"handled": true, "denied": true, "toast": "Arm drive & weapons first (Enter)"}
	trigger_flash("rail", now_us)
	return {
		"handled": true,
		"denied": false,
		"kind": "wire",
		"request": "fire",
		"demand": {},
		"flash_slot": "rail",
		"toast": "",
	}


func _ops_action(action: String, params: Dictionary, slot: String, toast: String, snapshot: Dictionary, now_us: int) -> Dictionary:
	var need_claim := false
	if not _ops_held(snapshot):
		if _can_solo_claim_ops(snapshot):
			need_claim = true
		else:
			return {"handled": true, "denied": true, "toast": "Claim Ops station first (F7 or F4)"}
	trigger_flash(slot, now_us)
	return {
		"handled": true,
		"denied": false,
		"kind": "wire",
		"auto_claim_ops": need_claim,
		"request": "ops",
		"demand": {"action": action, "params": params},
		"flash_slot": slot,
		"toast": toast,
	}


func _designate_or_clear(clear: bool, snapshot: Dictionary, selected_target: String, now_us: int) -> Dictionary:
	if clear:
		return _ops_action("designate", {"target_id": ""}, "lock", "Fire-control lock dropped", snapshot, now_us)
	var tgt := best_combat_target(snapshot, selected_target)
	if tgt.is_empty():
		return {"handled": true, "denied": true, "toast": "No hostile contact to lock — press Tab"}
	return _ops_action("designate", {"target_id": tgt}, "lock", "Acquiring lock · %s" % ReadoutLabels.contact_name(tgt), snapshot, now_us)


func _launch_ripple(snapshot: Dictionary, selected_target: String, now_us: int) -> Dictionary:
	var tgt := best_combat_target(snapshot, selected_target)
	var params: Dictionary = {"count": salvo_count}
	if not tgt.is_empty():
		params["target_id"] = tgt
	var lbl := "Ripple salvo ×%d -> %s" % [salvo_count, ReadoutLabels.contact_name(tgt)] if not tgt.is_empty() else "Ripple salvo ×%d" % salvo_count
	return _ops_action("launch_salvo", params, "salvo", lbl, snapshot, now_us)


func _cycle_salvo(now_us: int) -> Dictionary:
	salvo_count = (salvo_count % 4) + 1
	trigger_flash("salvo", now_us)
	return {
		"handled": true,
		"denied": false,
		"kind": "salvo_size",
		"salvo_count": salvo_count,
		"flash_slot": "salvo",
		"toast": "Salvo ripple size · ×%d" % salvo_count,
	}


func _pdc_burst(snapshot: Dictionary, now_us: int) -> Dictionary:
	var params: Dictionary = {}
	var th_v: Variant = snapshot.get("threats")
	if th_v is Array and not (th_v as Array).is_empty():
		for t in th_v:
			if t is Dictionary and bool((t as Dictionary).get("priority", false)):
				params["target_id"] = str((t as Dictionary).get("id", ""))
				break
		if not params.has("target_id") and (th_v as Array)[0] is Dictionary:
			params["target_id"] = str(((th_v as Array)[0] as Dictionary).get("id", ""))
	return _ops_action("pdc_burst", params, "pdc", "Manual 40mm PDC burst", snapshot, now_us)


func _cycle_subsystem(snapshot: Dictionary, now_us: int) -> Dictionary:
	var sub := next_subsystem(snapshot)
	return _ops_action("target_subsystem", {"subsystem": sub}, "aim", "Target subsystem · %s" % ReadoutLabels.text(sub), snapshot, now_us)


func _cycle_priority(snapshot: Dictionary, now_us: int) -> Dictionary:
	var tid := next_threat_priority(snapshot)
	if tid.is_empty():
		return {"handled": true, "denied": true, "toast": "No incoming threats to prioritize"}
	return _ops_action("pdc_priority", {"target_id": tid}, "pdc", "PDC priority · %s" % tid.to_upper(), snapshot, now_us)


func resolve_key(raw_code: int, shift_pressed: bool, snapshot: Dictionary, selected_target: String, is_pilot: bool, now_us: int = 0) -> Dictionary:
	match raw_code:
		KEY_P:
			return _fire_railgun_action(snapshot, is_pilot, now_us)
		KEY_2:
			return _designate_or_clear(shift_pressed, snapshot, selected_target, now_us)
		KEY_3:
			return _launch_ripple(snapshot, selected_target, now_us)
		KEY_4:
			return _cycle_salvo(now_us)
		KEY_5:
			return _pdc_burst(snapshot, now_us)
		KEY_6:
			return _ops_action("launch_countermeasure", {}, "cm", "Countermeasures deployed", snapshot, now_us)
		KEY_7:
			return _cycle_subsystem(snapshot, now_us)
		KEY_8:
			return _cycle_priority(snapshot, now_us)
	return {"handled": false}


func resolve_mouse_button(button_index: int, pressed: bool, double_click: bool, pointer_over_ui: bool, snapshot: Dictionary, selected_target: String, is_pilot: bool, now_us: int = 0) -> Dictionary:
	if not pressed or double_click or pointer_over_ui or not has_weapons(snapshot):
		return {"handled": false}
	if button_index == MOUSE_BUTTON_LEFT:
		return _fire_railgun_action(snapshot, is_pilot, now_us)
	if button_index == MOUSE_BUTTON_MIDDLE:
		return _launch_ripple(snapshot, selected_target, now_us)
	return {"handled": false}


func resolve_hotas_button(btn_name: String, snapshot: Dictionary, selected_target: String, is_pilot: bool, now_us: int = 0) -> Dictionary:
	match btn_name:
		"trigger":
			return _fire_railgun_action(snapshot, is_pilot, now_us)
		"pickle":
			return _launch_ripple(snapshot, selected_target, now_us)
		"lock":
			return _designate_or_clear(false, snapshot, selected_target, now_us)
		"pdc_burst":
			return _pdc_burst(snapshot, now_us)
		"cm":
			return _ops_action("launch_countermeasure", {}, "cm", "Countermeasures deployed", snapshot, now_us)
		"subsys":
			return _cycle_subsystem(snapshot, now_us)
		"salvo_size":
			return _cycle_salvo(now_us)
		"threat_pri":
			return _cycle_priority(snapshot, now_us)
		"cut":
			return {"handled": true, "denied": false, "kind": "cut", "toast": "HOTAS Hard Cut"}
	return {"handled": false}
