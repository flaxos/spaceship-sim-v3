extends SceneTree
## PU-48 Headless Godot UI Test: Interactive My Fleet Overview & 1-Click Switching (ADR-145)

const HelmScene := preload("res://helm.tscn")

var _passed := 0
var _failed := 0


func _check(cond: bool, msg: String) -> void:
	if cond:
		_passed += 1
		print("[PASS] " + msg)
	else:
		_failed += 1
		push_error("[FAIL] " + msg)
		print("[FAIL] " + msg)


func _init() -> void:
	call_deferred("_run")


func _run() -> void:
	root.size = Vector2i(1280, 760)
	await process_frame
	var helm := HelmScene.instantiate()
	root.add_child(helm)
	helm.set_process(false)
	await process_frame
	await process_frame

	helm._main_menu.settings_panel.set_palette("HIGH_CONTRAST")
	helm._main_menu.settings_panel.set_ui_scale(1.45)
	helm._cic_holotable.visible = true
	helm._cic_holotable.set_persistent_mode(true)
	helm._layout_cic_panels()
	await process_frame
	await process_frame

	var op: Control = helm._cic_holotable.orbital_panel
	_check(op != null and op.visible, "OrbitalTransferPanel visible in persistent mode")

	var switched_to: Array[String] = []
	op.ship_switch_requested.connect(func(sid: String) -> void: switched_to.push_back(sid))

	var toggle_btn: Button = op.find_child("PuFleetOverviewToggleBtn", true, false) as Button
	var fleet_box: Control = op.find_child("PuFleetOverviewBox", true, false) as Control
	var readout_lbl: Label = op.find_child("PuFleetReadoutLabel", true, false) as Label
	var grid: Control = op.find_child("PuFleetCardsGrid", true, false) as Control
	var sum_lbl: Label = op.find_child("PuFleetSummaryLabel", true, false) as Label

	_check(toggle_btn != null and fleet_box != null and not fleet_box.visible, "Fleet Overview drawer closed by default")

	var snap := {
		"connected": true,
		"ship_id": "hesper_01",
		"ship_visible": true,
		"frame_id": "BCI:ceres",
		"fidelity": "DOCKED",
		"docked_station_id": "ceres_low_depot",
		"main_fuel_kg": 2200.0,
		"main_fuel_cap_kg": 2800.0,
		"available_ships": [
			{
				"ship_id": "hesper_01",
				"display_name": "Hesper 01",
				"hull_id": "lab_courier",
				"controllable": true,
				"is_npc": false,
				"docked_station_id": "ceres_low_depot",
				"docked_station_name": "Ceres Low Depot",
				"primary_body_id": "ceres",
				"main_fuel_kg": 2200.0,
				"main_fuel_cap_kg": 2800.0,
				"cargo_mass_kg": 450.0,
				"cargo_cap_kg": 2000.0,
				"hull_integrity": 1.0,
				"active_contract_id": "ctr_1",
				"active_contract_title": "Ceres Water Ice Run",
				"active_charter_status": "IDLE",
				"attention_level": "OK",
			},
			{
				"ship_id": "meridian_02",
				"display_name": "Meridian 02",
				"hull_id": "heavy_tug",
				"controllable": true,
				"is_npc": false,
				"docked_station_id": null,
				"docked_station_name": "",
				"primary_body_id": "ceres",
				"active_plan_status": "EXECUTING",
				"active_plan_dest_name": "Ceres High Depot",
				"main_fuel_kg": 35.0,
				"main_fuel_cap_kg": 2400.0,
				"cargo_mass_kg": 100.0,
				"cargo_cap_kg": 4000.0,
				"hull_integrity": 0.92,
				"active_charter_status": "ACTIVE",
				"active_charter_mode": "BELT_MINING",
				"attention_level": "WARN",
			},
			{
				"ship_id": "kestrel_03",
				"display_name": "Kestrel 03",
				"hull_id": "kestrel_recon",
				"controllable": true,
				"is_npc": false,
				"docked_station_id": null,
				"primary_body_id": "mars",
				"active_plan_status": "IDLE",
				"main_fuel_kg": 900.0,
				"main_fuel_cap_kg": 1200.0,
				"cargo_mass_kg": 0.0,
				"cargo_cap_kg": 600.0,
				"hull_integrity": 0.65,
				"active_charter_status": "IDLE",
				"attention_level": "ALERT",
			},
			{
				"ship_id": "npc_hauler_01",
				"display_name": "NPC Hauler 01",
				"controllable": false,
				"is_npc": true,
			},
		],
	}
	op.set_orbital_snapshot(snap)
	await process_frame

	_check("3 ships" in toggle_btn.text, "Toggle header shows 3 controllable ships: " + toggle_btn.text)
	_check(sum_lbl != null and "MY FLEET (3):" in sum_lbl.text, "Legacy PuFleetSummaryLabel still populated")
	_check("3 controllable ships" in readout_lbl.text and "1 charter active" in readout_lbl.text and "2 need attention" in readout_lbl.text,
		"Fleet readout summarizes active charters & attention alerts: " + readout_lbl.text)
	_check(grid.get_child_count() == 3, "Grid created 3 player cards (NPC filtered out): %d" % grid.get_child_count())

	toggle_btn.pressed.emit()
	await process_frame
	_check(fleet_box.visible and "[-]" in toggle_btn.text, "Fleet Overview opens cleanly on toggle")

	var c1 := op.find_child("PuFleetCard_hesper_01", true, false)
	var c2 := op.find_child("PuFleetCard_meridian_02", true, false)
	var c3 := op.find_child("PuFleetCard_kestrel_03", true, false)
	_check(c1 != null and c2 != null and c3 != null, "Per-ship fleet cards created cleanly")

	var b1: Button = op.find_child("TakeBridgeBtn_hesper_01", true, false) as Button
	var b2: Button = op.find_child("TakeBridgeBtn_meridian_02", true, false) as Button
	var ch3: Button = op.find_child("CharterShipBtn_kestrel_03", true, false) as Button
	_check(b1 != null and b1.disabled and b1.text == "ON BRIDGE", "Current ship bridge button disabled with ON BRIDGE")
	_check(b2 != null and not b2.disabled and b2.text == "TAKE BRIDGE", "Secondary ship has active TAKE BRIDGE button")

	b2.pressed.emit()
	ch3.pressed.emit()
	_check(switched_to == ["meridian_02", "kestrel_03"], "TAKE BRIDGE and CHARTER emit ship_switch_requested: " + str(switched_to))

	# Switch active ship in snapshot and check state updates card badges
	var snap2 := snap.duplicate(true)
	snap2["ship_id"] = "meridian_02"
	op.set_orbital_snapshot(snap2)
	await process_frame
	var b2_after: Button = op.find_child("TakeBridgeBtn_meridian_02", true, false) as Button
	var b1_after: Button = op.find_child("TakeBridgeBtn_hesper_01", true, false) as Button
	_check(b2_after != null and b2_after.disabled and b2_after.text == "ON BRIDGE", "After switching, meridian_02 shows ON BRIDGE")
	_check(b1_after != null and not b1_after.disabled and b1_after.text == "TAKE BRIDGE", "After switching, hesper_01 shows TAKE BRIDGE")

	var min_sz: Vector2 = op.get_combined_minimum_size()
	_check(min_sz.x <= 1280.0 and min_sz.y <= 760.0, "Open Fleet Overview fits 1280x760 @ 1.45x: %s" % [str(min_sz)])

	print("PU-48 Godot UI: %d/%d checks passed (%d failed)" % [_passed, _passed + _failed, _failed])
	quit(0 if _failed == 0 else 1)
