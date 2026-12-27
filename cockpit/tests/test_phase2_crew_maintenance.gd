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

	var ok := await _wait_until(func() -> bool:
		return (
			panel._crew_maint_lbl != null
			and panel._crew_maint_lbl.is_visible_in_tree()
			and "Conservative" in panel._crew_maint_lbl.text
			and "Overhaul Drive" in panel._crew_maint_lbl.text
		)
	)
	if not ok:
		push_error("Phase 2 Godot SERVICE crew/maint label mismatch: %s" % [panel._crew_maint_lbl.text if panel._crew_maint_lbl else "null"])
		quit(1)
		return
	print("PHASE2_GODOT_CREW_MAINT: ", panel._crew_maint_lbl.text)
	quit(0)
