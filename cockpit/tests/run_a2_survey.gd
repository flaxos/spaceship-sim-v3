extends "res://tests/run_a2_civilian_comms.gd"
## Operates the live science controls and 3D bridge from the normal Main Menu.

const LOW := "ceres_low_depot"
const TITLE := "Ceres Cryovolcanic Plume Spectroscopy"


func _require(condition: bool, message: String) -> bool:
	if not condition:
		push_error(message)
		quit(1)
	return condition


func _survey_job(panel: Control, status: String, label: String) -> bool:
	var option: OptionButton = panel._fleet_ops_opt
	var button: Button = panel._fleet_ops_primary_btn
	var row := "[SCI/%s] %s" % [status, TITLE]
	if not await _wait_for(func() -> bool:
		for i in option.item_count:
			if row in option.get_item_text(i):
				option.select(i)
				option.item_selected.emit(i)
				return button.is_visible_in_tree() and not button.disabled and button.text == label
		return false
	):
		push_error("Science control unavailable: " + row + " / " + label)
		return false
	button.pressed.emit()
	return true


func _play_first_survey(helm: Node, panel: Control) -> bool:
	var snapshot: Callable = func() -> Dictionary: return helm._buffer.latest
	if not await _wait_for(func() -> bool: return not panel._fleet_ops_nav_btn.disabled):
		return _require(false, "Science site flight control unavailable")
	panel._fleet_ops_nav_btn.pressed.emit()
	if not await _wait_for(func() -> bool:
		var state: Dictionary = snapshot.call()
		return state.get("assist_phase") == "ON_STATION" and str(state.get("assist_target_id")).begins_with("survey:")
	):
		return _require(false, "Science site rendezvous did not finish")
	if not await _survey_job(panel, "ACTIVE", "COLLECT SAMPLE"):
		return false
	if not await _wait_for(func() -> bool: return panel._fleet_ops_primary_btn.text == "DELIVER SAMPLE"):
		return _require(false, "Science board did not confirm the first sample")
	helm._pu_client.request_rendezvous(LOW, false, true)
	if not await _wait_for(func() -> bool:
		var state: Dictionary = snapshot.call()
		return state.get("assist_phase") == "ON_STATION" and state.get("assist_target_id") == LOW
	):
		return _require(false, "Return to Ceres Low Depot standoff did not finish")

	_press_key(KEY_F1)
	if not await _wait_for(func() -> bool: return helm._pu_context == "BRIDGE"):
		return _require(false, "F1 did not open the native bridge")
	_press_key(KEY_I)
	if not await _wait_for(func() -> bool:
		var state: Dictionary = snapshot.call()
		return state.get("assist_mode") == "DOCK_ALIGN" and str(state.get("assist_phase")).begins_with("INTERCEPT")
	):
		return _require(false, "Dock Align did not begin terminal approach")
	_press_key(KEY_X)
	if not await _wait_for(func() -> bool: return snapshot.call().get("assist_mode") == "MANUAL"):
		return _require(false, "X did not interrupt Dock Align")
	_press_key(KEY_I)
	if not await _wait_for(func() -> bool:
		return snapshot.call().get("dock_metrics", {}).get("corridor_ok", false)
	):
		return _require(false, "Resumed approach did not enter the latch corridor")
	_press_key(KEY_L)
	if not await _wait_for(func() -> bool: return snapshot.call().get("dock_state") == "HARD_LATCH"):
		return _require(false, "L did not hard latch the Low Depot collar")
	_press_key(KEY_F1)
	if not await _wait_for(func() -> bool: return helm._pu_context == "ORBITAL"):
		return _require(false, "F1 did not return to the survey board")
	return await _survey_job(panel, "SAMPLED", "DELIVER SAMPLE")


func _run() -> void:
	var helm := await _join_persistent_universe()
	if not _require(helm != null, "Could not open the Persistent Universe"):
		return
	var panel: Control = helm._cic_holotable.orbital_panel
	panel._ui_advanced_btn.pressed.emit()
	panel._mode_market_btn.pressed.emit()
	var stage := OS.get_environment("PU_TEST_SURVEY_STAGE")
	if stage == "accept":
		var rush := OS.get_environment("PU_TEST_RUSH_TITLE")
		var visible := await _wait_for(func() -> bool:
			return panel._sector_crisis_lbl.is_visible_in_tree() and rush in panel._sector_crisis_lbl.text
		)
		if not _require(visible, "Public mineral rush did not appear in Sector Crises (visible=%s, readout=%s)" % [
			panel._sector_crisis_lbl.is_visible_in_tree(), panel._sector_crisis_lbl.text,
		]):
			return
	if stage == "collect":
		if not await _survey_job(panel, "ACTIVE", "COLLECT SAMPLE"):
			quit(1)
			return
	else:
		if not await _survey_job(panel, "OFFERED", "ACCEPT SURVEY"):
			quit(1)
			return
		if stage == "first" and not await _play_first_survey(helm, panel):
			quit(1)
			return
	var confirmation: String = {"accept": "COLLECT SAMPLE", "collect": "DELIVER SAMPLE"}.get(stage, "")
	var confirmed := await _wait_for(func() -> bool:
		if stage == "first":
			return panel._fleet_ops_primary_btn.text != "DELIVER SAMPLE"
		return panel._fleet_ops_primary_btn.text == confirmation
	)
	if not _require(confirmed, "Science board did not update after " + stage):
		return
	print("PASS Main Menu join and native survey stage: " + stage)
	helm.queue_free()
	quit(0)
