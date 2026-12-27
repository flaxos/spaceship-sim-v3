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
	hud._drawer_btns["TRADE"].pressed.emit()

	var ok := await _wait_until(func() -> bool:
		return (
			panel._pax_lbl != null
			and panel._pax_lbl.is_visible_in_tree()
			and "3/4" in panel._pax_lbl.text
			and "Ceres Orbital Crew Rotation" in panel._pax_lbl.text
		)
	)
	if not ok:
		push_error("Phase 4 Godot TRADE passenger label mismatch: %s" % [panel._pax_lbl.text if panel._pax_lbl else "null"])
		quit(1)
		return
	print("PHASE4_GODOT_PASSENGERS: ", panel._pax_lbl.text)
	quit(0)
