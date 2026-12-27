extends SceneTree

const HELM = preload("res://helm.tscn")
const OrbitalTransferPanel = preload("res://orbital_transfer_panel.gd")


func _initialize() -> void:
	call_deferred("_run")


func _wait_until(predicate: Callable, timeout_ms: int = 12000) -> bool:
	var deadline := Time.get_ticks_msec() + timeout_ms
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

	var expect_project := OS.get_environment("SSV3_TEST_EXPECT_PROJECT")
	var expect_dock := OS.get_environment("SSV3_TEST_EXPECT_DOCK")
	var ok := await _wait_until(func() -> bool:
		return (
			panel._station_projects_lbl.is_visible_in_tree()
			and (expect_project.is_empty() or expect_project in panel._station_projects_lbl.text)
			and (expect_dock.is_empty() or expect_dock in panel._dock_lbl.text)
		)
	)
	if not ok:
		push_error("Phase 1 Godot Service view mismatch. dock=%s projects=%s" % [panel._dock_lbl.text, panel._station_projects_lbl.text])
		quit(1)
		return
	print("PHASE1_GODOT_DOCK: ", panel._dock_lbl.text)
	print("PHASE1_GODOT_PROJECTS: ", panel._station_projects_lbl.text)
	quit(0)
