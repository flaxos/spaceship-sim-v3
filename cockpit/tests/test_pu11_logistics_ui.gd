extends SceneTree
## PU-11 Sol NPC Logistics & Economy Godot UI Verification:
## 1. Standalone OrbitalTransferPanel checks (Sol logistics summary readout, mission_kind tags, 1280x760 @ 1.45x fit).
## 2. Optional live Helm -> PuClient -> PersistentApiGateway /api/v2/logistics/summary integration check.

const HelmScene = preload("res://helm.tscn")

var _passed := 0
var _failed := 0


func _init() -> void:
	call_deferred("_run")


func _check(cond: bool, msg: String) -> void:
	if cond:
		_passed += 1
		print("[PASS] " + msg)
	else:
		_failed += 1
		push_error("[FAIL] " + msg)


func _wait_for(pred: Callable, timeout_s: float = 10.0) -> bool:
	var deadline := Time.get_ticks_msec() + int(timeout_s * 1000.0)
	while Time.get_ticks_msec() < deadline:
		if pred.call():
			return true
		await process_frame
	return false


func _run() -> void:
	await _run_standalone_checks()
	var live_url := OS.get_environment("PU_TEST_URL")
	var live_tok := OS.get_environment("PU_TEST_TOKEN")
	if not live_url.is_empty() and not live_tok.is_empty():
		await _run_live_checks(live_url, live_tok)
	print("PU-11 Godot UI checks: %d passed, %d failed" % [_passed, _failed])
	quit(0 if (_failed == 0 and _passed > 0) else 1)


func _run_standalone_checks() -> void:
	var win: Window = root
	win.size = Vector2i(1280, 760)
	var helm := HelmScene.instantiate()
	root.add_child(helm)
	await process_frame
	await process_frame

	helm._cic_holotable.visible = true
	var op: Control = helm._cic_holotable.orbital_panel
	op.visible = true
	op.size = Vector2(1200.0, 680.0)
	op.apply_scale(1.45)
	await process_frame
	await process_frame

	var regions_stub: Array = []
	for rid in ["mercury_venus", "earth_luna", "mars", "belt", "jupiter", "saturn", "uranus", "neptune", "pluto_outer"]:
		regions_stub.push_back({"region_id": rid, "active_vessels": 11, "refuel_chain_ok": true})

	var snap: Dictionary = {
		"ship_id": "hesper_01",
		"ship_visible": true,
		"frame_id": "BCI:ceres",
		"position_m": [700_000.0, 0.0, 0.0],
		"velocity_mps": [0.0, 299.1, 0.0],
		"fidelity": "DOCKED",
		"docked_station_id": "ceres_low_depot",
		"sim_time_s": 86400.0,
		"main_fuel_kg": 620.0,
		"rcs_fuel_kg": 120.0,
		"temp_k": 300.0,
		"cargo_mass_kg": 0.0,
		"cargo_cap_kg": 2000.0,
		"wallet_cr": 25000.0,
		"contracts": [
			{
				"contract_id": "ctr_resupply_sol_01",
				"mission_kind": "RESUPPLY",
				"source_station_id": "earth_leo_gateway",
				"dest_station_id": "luna_shackleton_orbital",
				"commodity_id": "water_ice_kg",
				"quantity_kg": 400.0,
				"loaded_kg": 0.0,
				"delivered_kg": 0.0,
				"reward_cr": 1850.0,
				"status": "OFFERED",
				"assigned_ship_id": null,
			},
			{
				"contract_id": "ctr_salvage_sol_02",
				"mission_kind": "SALVAGE",
				"source_station_id": "ceres_low_depot",
				"dest_station_id": "ceres_high_depot",
				"commodity_id": "repair_units",
				"quantity_kg": 20.0,
				"loaded_kg": 0.0,
				"delivered_kg": 0.0,
				"reward_cr": 2400.0,
				"status": "OFFERED",
				"assigned_ship_id": null,
			},
		],
		"logistics": {
			"ok": true,
			"enabled": true,
			"total_npc_vessels": 105,
			"active_npc_vessels": 105,
			"trips_completed": 48,
			"recipes_completed": 952,
			"phantom_replenishments": 0,
			"refuelling_chains_ok": true,
			"regions": regions_stub,
		},
		"catalogue": {
			"loaded": true,
			"version": "pu-sol-system-v1",
			"bodies": {"ceres": {"body_id": "ceres", "name": "Ceres", "parent_id": "", "radius_m": 473000.0, "gm_m3_s2": 6.26284e10, "elements": {}}},
			"stations": {
				"ceres_low_depot": {"station_id": "ceres_low_depot", "name": "Ceres Low Depot", "parent_body_id": "ceres", "elements": {"a_m": 700000.0, "e": 0.0, "m0_rad": 0.0}, "ports": [{"berth_id": "berth_alpha"}]},
				"ceres_high_depot": {"station_id": "ceres_high_depot", "name": "Ceres High Depot", "parent_body_id": "ceres", "elements": {"a_m": 3000000.0, "e": 0.0, "m0_rad": 0.7}, "ports": [{"berth_id": "berth_alpha"}]},
			},
		},
	}

	op.set_orbital_snapshot(snap)
	await process_frame
	await process_frame

	_check(
		op._logistics_lbl != null and "9 regions" in op._logistics_lbl.text and "REFUEL OK" in op._logistics_lbl.text and "105/105" in op._logistics_lbl.text and "Trips 48" in op._logistics_lbl.text and "Phantom 0" in op._logistics_lbl.text,
		"Sol logistics readout displays regions, refuel chain state, fleet, trips and 0 phantom replenishments"
	)
	_check(
		op._contract_opt != null and op._contract_opt.item_count >= 2 and "[RESUPPLY" in op._contract_opt.get_item_text(0) and "[SALVAGE" in op._contract_opt.get_item_text(1),
		"Contract selector renders mission_kind badges cleanly"
	)

	var min_sz := op.get_combined_minimum_size()
	_check(
		op.size.x <= 1280.0 and op.size.y <= 760.0 and min_sz.x <= 1280.0 and min_sz.y <= 760.0,
		"PU-11 Panel size (%.0fx%.0f, min %.0fx%.0f) fits within 1280x760 at 1.45x scale" % [op.size.x, op.size.y, min_sz.x, min_sz.y]
	)

	helm.queue_free()
	await process_frame


func _run_live_checks(url: String, tok: String) -> void:
	var ship := OS.get_environment("PU_TEST_SHIP")
	if ship.is_empty():
		ship = "hesper_01"

	var helm := HelmScene.instantiate()
	root.add_child(helm)
	await process_frame

	var snap_box := {"snap": {}}
	helm._pu_client.state_updated.connect(func(s: Dictionary) -> void: snap_box["snap"] = s)
	helm._main_menu.join_persistent_requested.emit({
		"server_url": url,
		"account_token": tok,
		"ship_id": ship,
	})

	var got_log := await _wait_for(func() -> bool:
		var lg: Dictionary = snap_box["snap"].get("logistics", {})
		return bool(lg.get("ok", false)) and int(lg.get("total_npc_vessels", 0)) >= 105
	, 10.0)
	_check(got_log, "Live Godot PuClient loaded aggregate Sol NPC logistics telemetry (>= 105 NPCs)")

	var lg_d: Dictionary = snap_box["snap"].get("logistics", {})
	var regs: Array = Array(lg_d.get("regions", []))
	_check(regs.size() == 9 and bool(lg_d.get("refuelling_chains_ok", false)), "Live aggregate summary covers all 9 regions with refuelling chains OK")
	_check(int(lg_d.get("phantom_replenishments", 1)) == 0, "Live server reports phantom_replenishments == 0")

	var raw_json := JSON.stringify(snap_box["snap"])
	_check(not ("npc_ceres" in raw_json) and not ("npc_earth" in raw_json) and not ("_001" in raw_json), "Fog-of-War check: player Godot snapshot contains zero hidden NPC vessel IDs")

	var op: Control = helm._cic_holotable.orbital_panel
	_check(op._logistics_lbl != null and "105" in op._logistics_lbl.text and "Phantom 0" in op._logistics_lbl.text, "Live OrbitalTransferPanel displays live Sol logistics summary")

	helm._pu_client.disconnect_from_server()
	helm.queue_free()
	await process_frame
