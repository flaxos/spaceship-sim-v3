extends SceneTree
## PU-41 Headless Godot UI Test: Simple/Advanced Mode, Plain-English Copy, Active Mission Card & Local-First Jobs (ADR-129)

const PanelScript := preload("res://orbital_transfer_panel.gd")

var _fails := 0
var _checks := 0


func _check(cond: bool, msg: String) -> void:
	_checks += 1
	if not cond:
		_fails += 1
		push_error("[FAIL] " + msg)
		print("[FAIL] " + msg)
	else:
		print("[PASS] " + msg)


func _init() -> void:
	call_deferred("_run")


func _run() -> void:
	var op: Control = PanelScript.new()
	root.add_child(op)
	await process_frame

	# 1. Default Simple Mode vs Advanced Mode toggle
	_check(op.get_ui_mode() == "simple", "Defaults to simple UI mode")
	_check(op._ui_simple_btn.button_pressed, "SIMPLE button pressed by default")
	_check(not op._ui_advanced_btn.button_pressed, "ADVANCED button unpressed by default")
	_check(not op._logistics_lbl.visible, "Sol traffic line hidden in simple mode")
	var so_row: Control = op.find_child("PuStandingOrdersRow", true, false) as Control
	_check(so_row != null and not so_row.visible, "Standing orders row hidden in simple mode")

	op.set_ui_mode("advanced")
	_check(op.get_ui_mode() == "advanced", "Switches to advanced UI mode")
	_check(op._ui_advanced_btn.button_pressed, "ADVANCED button pressed in advanced mode")
	_check(op._logistics_lbl.visible, "Sol traffic line visible in advanced mode")
	_check(so_row != null and so_row.visible, "Standing orders row visible in advanced mode")
	op.set_ui_mode("simple")

	# 2. Plain-English copy check (no leaked ADR jargon)
	var forbidden := [
		"RETURN-AFTER-ABSENCE",
		"SOL ARBITRAGE",
		"CONSERVED FINITE MASS",
		"IMMUTABLE CUSTODY",
		"ORGANIC ENCOUNTERS",
		"ZERO-SUM",
		"ATOMIC SEAT HANDOFF",
	]
	for lbl_node in op.find_children("*", "Label", true, false):
		var lbl := lbl_node as Label
		var up := lbl.text.to_upper()
		for bad in forbidden:
			_check(not (bad in up), "No jargon '%s' in label '%s'" % [bad, lbl.text.substr(0, 48)])

	# 3. Separated Spot Market drawer closed by default, opens on toggle
	_check(not op._spot_trade_box.visible, "Spot Market box closed by default")
	op._spot_toggle_btn.emit_signal("pressed")
	_check(op._spot_trade_box.visible, "Spot Market box opens on toggle press")
	op._spot_toggle_btn.emit_signal("pressed")
	_check(not op._spot_trade_box.visible, "Spot Market box closes cleanly")

	# 4. Catalogue & mixed Ceres + Saturn contracts -> Local-First Job Board + Active Mission Card
	var cat := {
		"catalogue_hash": "pu41_test",
		"bodies": {
			"ceres": {"body_id": "ceres", "name": "Ceres", "radius_m": 469730.0, "gm_m3_s2": 6.26e10},
			"saturn": {"body_id": "saturn", "name": "Saturn", "radius_m": 58232000.0, "gm_m3_s2": 3.79e16},
		},
		"stations": {
			"ceres_low_depot": {"station_id": "ceres_low_depot", "name": "Ceres Low Depot", "parent_body_id": "ceres", "public_visible": true, "berths": [{"berth_id": "berth_alpha", "name": "Berth Alpha"}]},
			"ceres_high_depot": {"station_id": "ceres_high_depot", "name": "Ceres High Depot", "parent_body_id": "ceres", "public_visible": true, "berths": [{"berth_id": "berth_alpha", "name": "Berth Alpha"}]},
			"enceladus_ice": {"station_id": "enceladus_ice", "name": "Enceladus Ice Harvester", "parent_body_id": "saturn", "public_visible": true, "berths": [{"berth_id": "plume_dock", "name": "Plume Dock"}]},
			"titan_ring": {"station_id": "titan_ring", "name": "Titan Industrial Ring", "parent_body_id": "saturn", "public_visible": true, "berths": [{"berth_id": "berth_alpha", "name": "Berth Alpha"}]},
		},
	}

	var base_state := {
		"ship_id": "hesper_01",
		"frame_id": "BCI:ceres",
		"docked_station_id": "ceres_low_depot",
		"catalogue": cat,
		"contracts": [
			{
				"contract_id": "ctr_ceres_water_01",
				"status": "OFFERED",
				"commodity_id": "water_ice_kg",
				"mass_kg": 450.0,
				"loaded_kg": 0.0,
				"reward_cr": 1800.0,
				"source_station_id": "ceres_low_depot",
				"dest_station_id": "ceres_high_depot",
				"card": {"cargo": {"commodity_name": "Raw Water Ice", "quantity_kg": 450.0}},
			},
			{
				"contract_id": "ctr_saturn_ice_01",
				"status": "OFFERED",
				"commodity_id": "water_ice_kg",
				"mass_kg": 50.0,
				"loaded_kg": 0.0,
				"reward_cr": 1344.0,
				"source_station_id": "enceladus_ice",
				"dest_station_id": "titan_ring",
				"card": {"cargo": {"commodity_name": "Raw Water Ice", "quantity_kg": 50.0}},
			},
		],
	}
	op.set_orbital_snapshot(base_state)
	await process_frame

	# Idle mission card + Local Jobs filter excludes Saturn
	_check("NO ACTIVE MISSION" in op._mission_badge_lbl.text, "Idle mission card badge shown")
	_check(not op._mission_cancel_btn.visible, "Cancel button hidden when idle")
	_check(op.contract_option_ids() == ["ctr_ceres_water_01"], "LOCAL JOBS shows only Ceres contract")
	_check(op._ctr_scope_local_btn.text == "LOCAL JOBS (1)", "LOCAL JOBS count updated")
	_check(op._ctr_scope_all_btn.text == "ALL SOL (2)", "ALL SOL count updated")

	op.set_contract_scope("all")
	_check(op.contract_option_ids().size() == 2, "ALL SOL shows both Ceres and Saturn contracts")
	op.set_contract_scope("local")

	# Accept local Ceres contract -> Active Mission Card guides Load ($0 provided, no remote warning)
	var st_local := base_state.duplicate(true)
	st_local["contracts"][0]["status"] = "ACCEPTED"
	st_local["contracts"][0]["assigned_ship_id"] = "hesper_01"
	op.set_orbital_snapshot(st_local)
	await process_frame
	_check("ACTIVE MISSION" in op._mission_badge_lbl.text, "Active mission badge shown for local job")
	_check(op._mission_cost_lbl.visible, "Cargo provided ($0) label visible")
	_check(not op._mission_warn_lbl.visible, "No remote warning for Ceres job at Ceres")
	_check(op._mission_steps_box.visible, "4-step checklist visible")
	_check(op._mission_primary_btn.text == "LOAD 450 KG CARGO", "Primary action prompts LOAD 450 KG CARGO")
	_check(op._mission_cancel_btn.visible, "Cancel job button visible")

	# Loaded -> advances to Plot Course to Dropoff
	st_local["contracts"][0]["loaded_kg"] = 450.0
	op.set_orbital_snapshot(st_local)
	await process_frame
	_check(op._mission_primary_btn.text == "PLOT COURSE TO DROPOFF", "After load, primary action prompts PLOT COURSE TO DROPOFF")

	# Remote Saturn contract active while at Ceres -> shows amber Different system warning!
	var st_remote := base_state.duplicate(true)
	st_remote["contracts"][1]["status"] = "ACCEPTED"
	st_remote["contracts"][1]["assigned_ship_id"] = "hesper_01"
	op.set_orbital_snapshot(st_remote)
	await process_frame
	_check(op._mission_warn_lbl.visible, "Remote warning visible for Saturn job at Ceres")
	_check("SATURN" in op._mission_warn_lbl.text and "CERES" in op._mission_warn_lbl.text, "Remote warning names SATURN and CERES")

	# UAT-03: Primary situation & mission labels never expose raw BCI: or SOL_ICRF frame IDs
	var st_orbit := base_state.duplicate(true)
	st_orbit["docked_station_id"] = ""
	st_orbit["frame_id"] = "BCI:ceres"
	op.set_orbital_snapshot(st_orbit)
	await process_frame
	_check("Ceres Local Orbit" in op._pilot_sit_lbl.text, "Orbit situation uses plain frame label: " + op._pilot_sit_lbl.text)
	for lbl_check in [op._pilot_sit_lbl.text, op._mission_title_lbl.text, op._mission_badge_lbl.text]:
		_check("BCI:" not in lbl_check and "SOL_ICRF" not in lbl_check, "Primary label free of raw frame ID: " + lbl_check)

	print("PU-41 Godot UI: %d/%d checks passed (%d failed)" % [_checks - _fails, _checks, _fails])
	quit(0 if _fails == 0 else 1)
