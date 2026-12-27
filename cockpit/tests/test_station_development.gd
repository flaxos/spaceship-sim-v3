extends SceneTree

const HELM = preload("res://helm.tscn")
const OrbitalTransferPanel = preload("res://orbital_transfer_panel.gd")
const HIGH := "ceres_high_depot"
const CONTRACT := "ctr_ceres_parts_02"

func _initialize() -> void:
	call_deferred("_run")


func _wait_until(predicate: Callable) -> bool:
	var deadline := Time.get_ticks_msec() + 10000
	while Time.get_ticks_msec() < deadline:
		if predicate.call():
			return true
		await create_timer(0.05).timeout
	return false


func _run() -> void:
	var helm := HELM.instantiate()
	root.add_child(helm)
	var hud: MobilePuHud = helm._mobile_hud
	var panel: OrbitalTransferPanel = hud._workspace
	hud._url_edit.text = OS.get_environment("SSV3_TEST_PU_URL")
	hud._tok_edit.text = OS.get_environment("SSV3_TEST_PU_TOKEN")
	hud._ship_edit.text = "hesper_01"
	hud._root.find_child("ConnectPuButton", true, false).pressed.emit()
	hud._drawer_btns["SERVICE"].pressed.emit()

	if OS.get_environment("SSV3_TEST_PROJECT_ACTION") == "deliver":
		if not await _wait_until(func() -> bool: return (
			panel._station_projects_lbl.is_visible_in_tree()
			and "0 of 300 kg" in panel._station_projects_lbl.text
			and HIGH == hud._last_orbital.get("docked_station_id", ""))):
			push_error("Service did not show the pending gantry at the first High Depot latch.")
			quit(1)
			return
		hud._drawer_btns["TRADE"].pressed.emit()
		if not await _wait_until(func() -> bool: return CONTRACT in panel.contract_option_ids()):
			push_error("Trade did not show the loaded spares contract.")
			quit(1)
			return
		panel.select_contract(CONTRACT)
		if panel._deliver_ctr_btn.disabled or not panel._deliver_ctr_btn.is_visible_in_tree():
			push_error("Trade did not enable delivery at the correct depot.")
			quit(1)
			return
		panel._deliver_ctr_btn.pressed.emit()
		hud._drawer_btns["SERVICE"].pressed.emit()

	if not await _wait_until(func() -> bool: return (
		panel._station_projects_lbl.is_visible_in_tree()
		and "50 kg/s (was 25 kg/s)" in panel._station_projects_lbl.text
		and HIGH == hud._last_orbital.get("docked_station_id", ""))):
		push_error("Service did not show the commissioned gantry at High Depot. " + panel._station_projects_lbl.text)
		quit(1)
		return
	print("HIGH DEPOT SERVICE: ", panel._station_projects_lbl.text)
	quit(0)
