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


func _find_option_containing(opt: OptionButton, needle: String) -> int:
	if opt == null:
		return -1
	for i in range(opt.item_count):
		if needle in opt.get_item_text(i):
			return i
	return -1


func _run() -> void:
	var helm := HELM.instantiate()
	root.add_child(helm)
	var hud: MobilePuHud = helm._mobile_hud
	var panel: OrbitalTransferPanel = hud._workspace
	hud._url_edit.text = OS.get_environment("SSV3_TEST_PU_URL")
	hud._tok_edit.text = OS.get_environment("SSV3_TEST_PU_TOKEN")
	hud._ship_edit.text = "hesper_01"
	hud._root.find_child("ConnectPuButton", true, false).pressed.emit()

	# 1. SERVICE deck: interactively hire a relief crew member and start a Reactor overhaul
	hud._drawer_btns["SERVICE"].pressed.emit()
	var pool_ready := await _wait_until(func() -> bool:
		return (
			panel._crew_member_opt != null
			and panel._crew_member_opt.is_visible_in_tree()
			and _find_option_containing(panel._crew_member_opt, "Hire ") >= 0
		)
	)
	if not pool_ready:
		push_error("Phase 5 Godot SERVICE relief crew pool did not load")
		quit(1)
		return
	var hire_idx := _find_option_containing(panel._crew_member_opt, "Hire ")
	panel._crew_member_opt.select(hire_idx)
	panel._crew_member_opt.item_selected.emit(hire_idx)
	if panel._crew_member_act_btn.text != "HIRE RELIEF":
		push_error("Expected HIRE RELIEF button, got: %s" % panel._crew_member_act_btn.text)
		quit(1)
		return
	panel._crew_member_act_btn.pressed.emit()

	var hired_ok := await _wait_until(func() -> bool:
		return panel._crew_maint_lbl != null and "Souls 4" in panel._crew_maint_lbl.text
	)
	if not hired_ok:
		push_error("Relief hire did not update crew count: %s" % [panel._crew_maint_lbl.text if panel._crew_maint_lbl else "null"])
		quit(1)
		return

	panel._crew_sub_opt.select(1) # Reactor
	panel._crew_overhaul_btn.pressed.emit()
	var maint_ok := await _wait_until(func() -> bool:
		return (
			panel._crew_order_act_btn != null
			and panel._crew_order_act_btn.visible
			and "Overhaul Reactor" in panel._crew_maint_lbl.text
		)
	)
	if not maint_ok:
		push_error("Reactor overhaul did not start from Godot SERVICE deck: %s" % panel._crew_maint_lbl.text)
		quit(1)
		return
	print("PHASE5_GODOT_SERVICE_OK: ", panel._crew_maint_lbl.text)

	# 2. CAREER deck: interactively found a shipping company
	hud._drawer_btns["CAREER"].pressed.emit()
	var co_ready := await _wait_until(func() -> bool:
		return (
			panel._co_found_btn != null
			and panel._co_found_btn.is_visible_in_tree()
			and panel._co_name_edit != null
			and panel._co_name_edit.is_visible_in_tree()
		)
	)
	if not co_ready:
		push_error("Phase 5 Godot CAREER company controls not visible")
		quit(1)
		return
	panel._co_name_edit.text = "Sol Meridian Lines"
	panel._co_found_btn.pressed.emit()
	var co_ok := await _wait_until(func() -> bool:
		return (
			panel._co_route_start_btn != null
			and panel._co_route_start_btn.visible
			and panel._company_lbl != null
			and "Sol Meridian Lines" in panel._company_lbl.text
		)
	)
	if not co_ok:
		push_error("Company founding did not complete from Godot CAREER deck: %s" % [panel._company_lbl.text if panel._company_lbl else "null"])
		quit(1)
		return
	print("PHASE5_GODOT_CAREER_OK: ", panel._company_lbl.text)

	# 3. TRADE deck: interactively accept and board Ceres Orbital Crew Rotation, verifying active mission card
	hud._drawer_btns["TRADE"].pressed.emit()
	var pax_ready := await _wait_until(func() -> bool:
		return (
			panel._pax_manifest_opt != null
			and panel._pax_manifest_opt.is_visible_in_tree()
			and _find_option_containing(panel._pax_manifest_opt, "Ceres Orbital Crew Rotation") >= 0
		)
	)
	if not pax_ready:
		push_error("Phase 5 Godot TRADE passenger manifests did not load")
		quit(1)
		return
	var pax_idx := _find_option_containing(panel._pax_manifest_opt, "Ceres Orbital Crew Rotation")
	panel._pax_manifest_opt.select(pax_idx)
	panel._pax_manifest_opt.item_selected.emit(pax_idx)
	if panel._pax_primary_btn.text != "ACCEPT PAX":
		push_error("Expected ACCEPT PAX button, got: %s" % panel._pax_primary_btn.text)
		quit(1)
		return
	panel._pax_primary_btn.pressed.emit()

	var accepted_ok := await _wait_until(func() -> bool:
		return (
			_find_option_containing(panel._pax_manifest_opt, "[ACCEPTED]") >= 0
			and panel._mission_badge_lbl != null
			and panel._mission_badge_lbl.text == "ACTIVE MISSION · PASSENGER ROTATION"
		)
	)
	if not accepted_ok:
		push_error("Passenger accept did not update mission card or manifest list: badge=%s" % [panel._mission_badge_lbl.text if panel._mission_badge_lbl else "null"])
		quit(1)
		return

	var acc_idx := _find_option_containing(panel._pax_manifest_opt, "[ACCEPTED]")
	panel._pax_manifest_opt.select(acc_idx)
	panel._pax_manifest_opt.item_selected.emit(acc_idx)
	if panel._pax_primary_btn.text != "BOARD PAX":
		push_error("Expected BOARD PAX button, got: %s" % panel._pax_primary_btn.text)
		quit(1)
		return
	panel._pax_primary_btn.pressed.emit()

	var boarded_ok := await _wait_until(func() -> bool:
		return (
			panel._pax_lbl != null
			and "3/4" in panel._pax_lbl.text
			and _find_option_containing(panel._pax_manifest_opt, "[BOARDED]") >= 0
			and panel._mission_badge_lbl.text == "ACTIVE MISSION · PASSENGER ROTATION"
		)
	)
	if not boarded_ok:
		push_error("Passenger boarding did not reflect 3/4 berths: %s" % [panel._pax_lbl.text if panel._pax_lbl else "null"])
		quit(1)
		return
	print("PHASE5_GODOT_TRADE_OK: ", panel._pax_lbl.text, " | badge=", panel._mission_badge_lbl.text)
	quit(0)
