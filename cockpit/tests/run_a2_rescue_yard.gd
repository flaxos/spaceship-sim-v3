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



func _tow(helm: Node, panel: Control, target: String) -> bool:
	if not await _wait_for(func() -> bool:
		return panel._rescue_fly_btn.is_visible_in_tree() and panel._rescue_target_id == target
	):
		push_error("Rescue is missing from the Sector Crises board: " + target)
		return false
	panel._rescue_fly_btn.pressed.emit()
	if not await _wait_for(func() -> bool:
		return helm._buffer.latest.get("assist_phase") == "ON_STATION" and helm._buffer.latest.get("selected_target_id") == target
	):
		push_error("Did not reach the tow target")
		return false
	_press_key(KEY_F1)
	if not await _wait_for(func() -> bool: return helm._pu_context == "BRIDGE"):
		return false
	_press_key(KEY_T, true)
	if not await _wait_for(func() -> bool: return helm._buffer.latest.get("tether_target") == target):
		push_error("Tow grapple did not attach")
		return false
	helm._pu_client.request_rendezvous("ceres_low_depot", false, false)
	if not await _wait_for(func() -> bool: return helm._buffer.latest.get("tether_deliver_ready", false), 90000):
		push_error("Tow did not enter the delivery collar")
		return false
	_press_key(KEY_T, true)
	if not await _wait_for(func() -> bool: return helm._buffer.latest.get("tether_state") == "FREE"):
		push_error("Collar delivery did not release the tether")
		return false
	_press_key(KEY_I)
	if not await _wait_for(func() -> bool: return helm._buffer.latest.get("dock_metrics", {}).get("corridor_ok", false), 45000):
		push_error("Dock Align did not enter the latch corridor after tow delivery")
		return false
	_press_key(KEY_L)
	return await _wait_for(func() -> bool: return helm._buffer.latest.get("dock_state") == "HARD_LATCH")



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


func _open_journey(panel: Control, journey_id: String, resume: bool = false) -> bool:
	if not panel._story_arcs_box.visible:
		panel._story_arcs_toggle_btn.pressed.emit()
	if not await _wait_for(func() -> bool:
		var card: Node = panel.find_child("PuCivilianJourneyJournal_" + journey_id, true, false)
		return card != null and card.get_child_count() == 2 and card.get_child(1).is_visible_in_tree() \
			and (not resume or card.get_child(1).text == "Resume journey")
	):
		push_error("Native story journal did not display the dispatch button")
		return false
	var button: Button = panel.find_child("PuCivilianJourneyJournal_" + journey_id, true, false).get_child(1)
	button.pressed.emit()
	return await _wait_for(func() -> bool:
		var story: Dictionary = panel._state.get("story_arcs", {})
		for journey in story.get("journeys", []):
			if journey.get("arc_id") == journey_id and (journey.get("status") == "offered" \
				or (resume and not journey.get("can_resume", true))):
				return true
		return false
	)



func _bridge_command(helm: Node, key: Key, confirmed: Callable) -> bool:
	_press_key(KEY_F1)
	if not await _wait_for(func() -> bool: return helm._pu_context == "BRIDGE"):
		return false
	if not helm._pu_client.is_helm_holder():
		_press_key(KEY_ENTER)
		if not await _wait_for(func() -> bool: return helm._pu_client.is_helm_holder()):
			push_error("Helm claim failed (focus=%s, cut=%s, fresh=%s)" % [helm._focused, helm._wait_for_cut, helm._pu_client.is_online_fresh()])
			return false
	_press_key(key)
	if await _wait_for(confirmed):
		return true
	push_error("Bridge command %s did not confirm (dock=%s, assist=%s, feedback=%s)" % [
		key, helm._buffer.latest.get("dock_state"), helm._buffer.latest.get("assist_mode"),
		helm._cic_holotable.orbital_panel._feedback_lbl.text])
	return false


func _board_action(helm: Node, option: OptionButton, button: Button, row_matches: Callable,
		expected_feedback: String) -> bool:
	if not await _wait_for(func() -> bool:
		for index in option.item_count:
			if row_matches.call(index):
				option.select(index)
				option.item_selected.emit(index)
				return button.is_visible_in_tree() and not button.disabled
		return false
	):
		push_error("Could not select an enabled board control for " + expected_feedback)
		return false
	var feedback: Array[String] = []
	helm._pu_client.status_message.connect(func(message: String, failed: bool) -> void:
		if failed or message == expected_feedback:
			feedback.append(message)
	)
	button.pressed.emit()
	await _wait_for(func() -> bool: return not feedback.is_empty())
	if expected_feedback not in feedback:
		push_error("Expected " + expected_feedback + ", got " + str(feedback))
		return false
	return true


func _science(helm: Node, panel: Control, action: String, title: String) -> bool:
	var status := {"survey_accept": "OFFERED", "survey_collect": "ACTIVE",
		"survey_deliver": "SAMPLED", "survey_fly": "ACTIVE"}
	var row := "[SCI/%s] %s" % [status[action], title]
	var option: OptionButton = panel._fleet_ops_opt
	var matches := func(index: int) -> bool: return row in option.get_item_text(index)
	if action == "survey_fly":
		if not await _wait_for(func() -> bool:
			for index in option.item_count:
				if matches.call(index):
					option.select(index)
					option.item_selected.emit(index)
					return panel._fleet_ops_nav_btn.is_visible_in_tree() and not panel._fleet_ops_nav_btn.disabled
			return false
		):
			return false
		panel._fleet_ops_nav_btn.pressed.emit()
		return await _wait_for(func() -> bool:
			return helm._buffer.latest.get("assist_phase") == "ON_STATION" and str(
				helm._buffer.latest.get("assist_target_id", "")).begins_with("survey:")
		)
	var feedback := {"survey_accept": "Fops Accept Survey: OK", "survey_collect": "Fops Collect Sample: OK",
		"survey_deliver": "Fops Deliver Sample: OK"}
	return await _board_action(helm, option, panel._fleet_ops_primary_btn, matches, feedback[action])


func _freight(helm: Node, panel: Control, action: String, contract_id: String) -> bool:
	panel._ctr_scope_all_btn.pressed.emit()
	var button: Button = {"accept": panel._accept_ctr_btn, "load_contract": panel._load_ctr_btn,
		"deliver_contract": panel._deliver_ctr_btn}[action]
	var feedback := {"accept": "Contract Accept: OK", "load_contract": "Trade Load Contract: OK",
		"deliver_contract": "Trade Deliver Contract: OK"}
	return await _board_action(helm, panel._contract_opt, button, func(index: int) -> bool:
		return panel._contract_ids[index] == contract_id
	, feedback[action])


func _passengers(helm: Node, panel: Control, action: String, manifest_id: String) -> bool:
	return await _board_action(helm, panel._pax_manifest_opt, panel._pax_primary_btn, func(index: int) -> bool:
		return index < panel._pax_items.size() and panel._pax_items[index].get("manifest_id") == manifest_id \
			and panel._pax_items[index].get("primary_action") == action
	, "Pax %s: OK" % action.capitalize())


func _refit(panel: Control, loadout: String) -> bool:
	if not await _wait_for(func() -> bool:
		return loadout in panel._drydock_loadout_ids and panel._refit_loadout_btn.is_visible_in_tree() \
			and not panel._refit_loadout_btn.disabled
	):
		return false
	panel._loadout_refit_opt.select(panel._drydock_loadout_ids.find(loadout))
	panel._refit_loadout_btn.pressed.emit()
	return await _wait_for(func() -> bool:
		return ("FIT " + loadout.replace("_", " ").to_upper()) in panel._drydock_standing_lbl.text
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
		"tow":
			ok = await _tow(helm, panel, target)
		"decode":
			ok = await _decode(helm, target)
		"transfer":
			ok = await _transfer(panel, target)
		"overhaul":
			ok = await _overhaul(panel, target)
		"journey", "resume":
			ok = await _open_journey(panel, target, action == "resume")
		"undock":
			ok = await _bridge_command(helm, KEY_U, func() -> bool:
				return helm._buffer.latest.get("dock_state") != "HARD_LATCH")
		"abort":
			ok = await _bridge_command(helm, KEY_X, func() -> bool:
				return helm._buffer.latest.get("assist_mode") == "MANUAL")
		"survey_accept", "survey_fly", "survey_collect", "survey_deliver":
			ok = await _science(helm, panel, action, target)
		"refit":
			ok = await _refit(panel, target)
		"accept", "load_contract", "deliver_contract":
			ok = await _freight(helm, panel, action, target)
		"pax_accept", "pax_board", "pax_disembark":
			ok = await _passengers(helm, panel, action.trim_prefix("pax_"), target)
		"watch_open":
			var button: Button = panel._watch_buttons["watch_open"]
			ok = await _wait_for(func() -> bool:
				return button.is_visible_in_tree() and panel._watch_manifest == target)
			if ok:
				ok = button.size.y >= 44 and panel._passenger_watch_text.autowrap_mode != TextServer.AUTOWRAP_OFF
				button.pressed.emit()
				var opening_note := "Brief opened with contract cargo aboard." if target.begins_with("freight:") else "Brief opened with 3 passengers aboard."
				ok = ok and await _wait_for(func() -> bool:
					return opening_note in panel._passenger_watch_text.text)
		"watch_confirm_booking":
			var fulfill_btn: Button = panel._watch_buttons["watch_fulfill_booking"]
			var quiet_btn: Button = panel._watch_buttons["watch_set_quiet_mode"]
			ok = await _wait_for(func() -> bool:
				return fulfill_btn.is_visible_in_tree() and quiet_btn.is_visible_in_tree() and panel._watch_ready_booking_id == target)
			if ok:
				ok = fulfill_btn.size.y >= 44 and quiet_btn.size.y >= 44 and "POSITION:" in panel._passenger_watch_text.text
				var before_fulfilled: int = str(panel._passenger_watch_text.text).count("[BOOKING FULFILLED]")
				fulfill_btn.pressed.emit()
				ok = ok and await _wait_for(func() -> bool:
					return panel._watch_ready_booking_id != target and str(panel._passenger_watch_text.text).count("[BOOKING FULFILLED]") > before_fulfilled)
		"project":
			ok = await _wait_for(func() -> bool:
				return panel._station_projects_lbl.is_visible_in_tree() and target in panel._station_projects_lbl.text)

	if ok:
		print("PASS Main Menu join and native %s: %s" % [action, target])
	else:
		push_error("Native control failed: %s %s" % [action, target])
	helm.queue_free()
	quit(0 if ok else 1)
