extends "res://tests/run_a2_civilian_comms.gd"
## Exercises recovery and workshop controls in the production desktop cockpit.


func _recover(helm: Node, panel: Control, target: String, public_case: bool) -> bool:
	if public_case:
		if not await _wait_for(func() -> bool:
			return panel._rescue_fly_btn.is_visible_in_tree() and panel._rescue_target_id == target
		):
			push_error("Rescue is missing from the Sector Crises board: " + target)
			return false
		panel._rescue_fly_btn.pressed.emit()
	else:
		helm._pu_client.request_rendezvous(target, true, true)
	if not await _wait_for(func() -> bool:
		return helm._buffer.latest.get("assist_phase") == "ON_STATION" and helm._buffer.latest.get("selected_target_id") == target
	):
		push_error("Did not reach the wreck: " + target)
		return false
	_press_key(KEY_F1)
	if not await _wait_for(func() -> bool: return helm._pu_context == "BRIDGE"):
		return false
	if "ops" not in helm._buffer.latest.get("held_seats", []):
		_press_key(KEY_F4)
		if not await _wait_for(func() -> bool: return "ops" in helm._buffer.latest.get("held_seats", [])):
			push_error("Could not claim Ops for salvage")
			return false
	_press_key(KEY_T)
	if not await _wait_for(func() -> bool:
		for box in helm._buffer.latest.get("black_boxes", []):
			if box.get("wreck_id") == target:
				return true
		return false
	):
		return false
	_press_key(KEY_X)
	return await _wait_for(func() -> bool: return helm._buffer.latest.get("assist_mode") == "MANUAL")



func _decode(helm: Node, box_id: String) -> bool:
	_press_key(KEY_F1)
	if not await _wait_for(func() -> bool: return helm._pu_context == "BRIDGE"):
		return false
	_press_key(KEY_F2)
	var comms = helm._comms
	if not await _wait_for(func() -> bool: return comms.is_visible_in_tree()):
		return false
	comms._tab_bbox_btn.pressed.emit()
	if not await _wait_for(func() -> bool:
		return comms._decode_bbox_btn.is_visible_in_tree() and comms._first_undecoded_box_id == box_id
	):
		return false
	comms._decode_bbox_btn.pressed.emit()
	return await _wait_for(func() -> bool:
		for box in helm._buffer.latest.get("black_boxes", []):
			if box.get("box_id") == box_id and box.get("decoded"):
				return true
		return false
	)


func _overhaul(panel: Control, subsystem: String) -> bool:
	var button: Button = panel._crew_overhaul_btn
	if not await _wait_for(func() -> bool: return button.is_visible_in_tree() and not button.disabled):
		return false
	var select: OptionButton = panel._crew_sub_opt
	for i in select.item_count:
		if select.get_item_metadata(i) == subsystem:
			select.select(i)
			button.pressed.emit()
			return await _wait_for(func() -> bool: return "IN_PROGRESS" in panel._crew_maint_lbl.text)
	return false


func _transfer(panel: Control, station: String) -> bool:
	panel._mode_planner_btn.pressed.emit()
	if not await _wait_for(func() -> bool: return station in panel._dest_ids and panel._plot_btn.is_visible_in_tree()):
		return false
	var index: int = panel._dest_ids.find(station)
	panel._dest_select.select(index)
	panel._dest_select.item_selected.emit(index)
	panel._plot_btn.pressed.emit()
	if not await _wait_for(func() -> bool:
		for i in panel._candidates.size():
			if panel._candidates[i].get("profile_name") == "BALANCED":
				panel._cand_btns[i].pressed.emit()
				return not panel._approve_btn.disabled
		return false
	):
		return false
	panel._approve_btn.pressed.emit()
	return await _wait_for(func() -> bool:
		var plan: Dictionary = panel._state.get("active_plan", {})
		return plan.get("dest_station_id") == station and plan.get("status") in ["APPROVED", "QUEUED", "EXECUTING"]
	)


func _run() -> void:
	var helm := await _join_persistent_universe()
	if helm == null:
		quit(1)
		return
	var panel: Control = helm._cic_holotable.orbital_panel
	panel._ui_advanced_btn.pressed.emit()
	panel._mode_market_btn.pressed.emit()
	var action := OS.get_environment("PU_TEST_ACTION")
	var target := OS.get_environment("PU_TEST_TARGET")
	var ok := false
	match action:
		"recover", "rescue":
			ok = await _recover(helm, panel, target, action == "rescue")
		"decode":
			ok = await _decode(helm, target)
		"transfer":
			ok = await _transfer(panel, target)
		"overhaul":
			ok = await _overhaul(panel, target)
	if ok:
		print("PASS Main Menu join and native %s: %s" % [action, target])
	else:
		push_error("Native control failed: %s %s" % [action, target])
	helm.queue_free()
	quit(0 if ok else 1)
