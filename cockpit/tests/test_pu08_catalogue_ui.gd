extends SceneTree
## PU-08 Headless Godot Catalogue UI & Live Multi-Page Paging / Reconnect Suite.
## Standalone mode (no env): verifies dynamic Mars/Ceres body rendering, custom berths,
## cross-body PU-09 disabling, and 1280x760 @ 1.45x fit on OrbitalTransferPanel.
## Live mode (PU_TEST_URL + PU_TEST_TOKEN): boots full HelmScene -> PuClient against
## PersistentApiGateway, pages multi-page /api/v2/catalogue/bodies, selects later-page station
## & custom berth, verifies pose + finite services + planner request, then disconnects & reconnects.

const HelmScene = preload("res://helm.tscn")
const OrbitalTransferPanel = preload("res://orbital_transfer_panel.gd")

var _passed := 0
var _failed := 0


func _check(cond: bool, msg: String) -> void:
	if cond:
		_passed += 1
		print("[PASS] ", msg)
	else:
		_failed += 1
		push_error("[FAIL] " + msg)
		print("[FAIL] ", msg)


func _wait_for(pred: Callable, timeout_s: float = 10.0) -> bool:
	var deadline := Time.get_ticks_msec() + int(timeout_s * 1000.0)
	while Time.get_ticks_msec() < deadline:
		if pred.call():
			return true
		await process_frame
	return false


func _init() -> void:
	call_deferred("_run")


func _run() -> void:
	await _run_standalone_panel_checks()
	var url := OS.get_environment("PU_TEST_URL")
	var tok := OS.get_environment("PU_TEST_TOKEN")
	if not url.is_empty() and not tok.is_empty():
		await _run_live_reconnect_checks(url, tok)
	print("PU-08 Godot UI checks: %d passed, %d failed" % [_passed, _failed])
	quit(1 if _failed > 0 else 0)


func _run_standalone_panel_checks() -> void:
	var op := OrbitalTransferPanel.new()
	op.size = Vector2(1280, 760)
	root.add_child(op)
	await process_frame

	var syn_snap := {
		"connected": true,
		"ship_id": "ares_runner_01",
		"ship_visible": true,
		"frame_id": "BCI:mars",
		"fidelity": "DOCKED",
		"sim_time_s": 600.0,
		"position_m": [4200000.0, 0.0, 0.0],
		"velocity_mps": [0.0, 3193.2, 0.0],
		"main_fuel_kg": 900.0,
		"rcs_fuel_kg": 140.0,
		"temp_k": 340.0,
		"docked_station_id": "mars_ares_hub",
		"station_poses": {
			"mars_ares_hub": {"position_m": [4200000.0, 0.0, 0.0], "velocity_mps": [0.0, 3193.2, 0.0]},
			"mars_sync_yard": {"position_m": [-2900000.0, 5022947.0, 0.0], "velocity_mps": [-2353.0, -1358.0, 0.0]},
		},
		"station_stock": {"main_fuel_kg": 13000.0, "rcs_fuel_kg": 3000.0, "repair_units": 85.0},
		"inspected_station_id": "mars_sync_yard",
		"inspected_station_services": {"station_id": "mars_sync_yard", "stock": {"main_fuel_kg": 7654.0, "rcs_fuel_kg": 888.0, "repair_units": 22.0}},
		"catalogue": {
			"loaded": true,
			"version": "pu-sol-system-v1",
			"hash": "synhash01",
			"bodies": {
				"mars": {"body_id": "mars", "name": "Mars", "gm_m3_s2": 4.282837e13, "radius_m": 3389500.0},
				"ceres": {"body_id": "ceres", "name": "1 Ceres", "gm_m3_s2": 62.62905e9, "radius_m": 469730.0},
			},
			"stations": {
				"mars_ares_hub": {
					"station_id": "mars_ares_hub",
					"name": "Ares Orbital Hub",
					"parent_body_id": "mars",
					"public_visible": true,
					"elements": {"a_m": 4200000.0, "e": 0.0, "m0_rad": 0.52},
					"ports": [{"berth_id": "ares_prime"}, {"berth_id": "fleet_tender"}],
				},
				"mars_sync_yard": {
					"station_id": "mars_sync_yard",
					"name": "Syrtis Orbit Yard",
					"parent_body_id": "mars",
					"public_visible": true,
					"elements": {"a_m": 5800000.0, "e": 0.0, "m0_rad": 2.09},
					"ports": [{"berth_id": "syrtis_slip"}, {"berth_id": "collar_south"}],
				},
				"ceres_high_depot": {
					"station_id": "ceres_high_depot",
					"name": "Ceres High Depot",
					"parent_body_id": "ceres",
					"public_visible": true,
					"elements": {"a_m": 1000000.0, "e": 0.0, "m0_rad": 1.96},
					"ports": [{"berth_id": "relay_berth"}],
				},
			},
		},
	}
	op.set_orbital_snapshot(syn_snap)
	op.apply_scale(1.45)
	await process_frame

	_check("BCI:mars" in op._status_lbl.text and "ALT 810.5 km" in op._status_lbl.text,
		"Status label dynamically derives altitude around Mars (R=3389.5 km) instead of hard-coded Ceres")
	_check(op.size.x <= 1282.0 and op.size.y <= 762.0,
		"Catalogue-driven OrbitalTransferPanel fits cleanly in 1280x760 at 1.45x scale")
	var opt_ids := op.destination_option_ids()
	_check(opt_ids.size() == 3 and opt_ids[0].begins_with("mars_"),
		"Destination picker sorts local body stations ahead of cross-body stations")

	op.select_destination("mars_sync_yard", "collar_south")
	await process_frame
	_check(op.selected_station_id() == "mars_sync_yard" and op.selected_berth_id() == "collar_south",
		"OrbitalTransferPanel selects non-default custom berth from catalogue")
	var pose_m := op.selected_station_pose_m()
	_check(absf(pose_m.x - (-2900000.0)) < 1.0 and absf(pose_m.y - 5022947.0) < 1.0,
		"Selected station pose matches server station_poses vector dynamically")
	_check("7654" in op._dock_lbl.text and not op._plot_btn.disabled,
		"Same-body custom destination displays finite service stock and keeps planner enabled")

	op.select_destination("ceres_high_depot", "relay_berth")
	await process_frame
	_check(op._cross_body_lbl.visible and "INTERPLANETARY" in op._cross_body_lbl.text and not op._plot_btn.disabled,
		"Cross-body destination unlocks interplanetary planner in PU-09 with route notice visible")

	op.queue_free()
	await process_frame


func _run_live_reconnect_checks(url: String, tok: String) -> void:
	var ship := OS.get_environment("PU_TEST_SHIP")
	if ship.is_empty():
		ship = "hesper_01"
	var custom_st := OS.get_environment("PU_CUSTOM_STATION")
	if custom_st.is_empty():
		custom_st = "zarya_ceres_relay"
	var custom_berth := OS.get_environment("PU_CUSTOM_BERTH")
	if custom_berth.is_empty():
		custom_berth = "relay_slip_east"
	var cross_st := OS.get_environment("PU_CROSS_BODY_STATION")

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
	var got_cat := await _wait_for(func() -> bool:
		var cat: Dictionary = snap_box["snap"].get("catalogue", {})
		var sts: Dictionary = cat.get("stations", {})
		return bool(cat.get("loaded", false)) and sts.has(custom_st) and sts.has("ceres_high_depot")
	, 10.0)
	_check(got_cat, "Live Godot PuClient paged all /api/v2/catalogue/bodies pages and loaded " + custom_st)

	var op: Control = helm._cic_holotable.orbital_panel
	op.select_destination(custom_st, custom_berth)
	var got_svc := await _wait_for(func() -> bool:
		var svc: Dictionary = snap_box["snap"].get("inspected_station_services", {})
		return str(svc.get("station_id", "")) == custom_st and svc.has("stock")
	, 8.0)
	_check(got_svc and op.selected_berth_id() == custom_berth,
		"Live Godot selected later-page station & custom berth and loaded its finite service stock")

	var pose1: Vector2 = op.selected_station_pose_m()
	var svc1: Dictionary = snap_box["snap"].get("inspected_station_services", {}).get("stock", {}).duplicate(true)
	print("[POSE_BEFORE_RECONNECT] %s:%s pos_m=(%.2f, %.2f) fuel=%.2f rcs=%.2f" % [
		custom_st, custom_berth, pose1.x, pose1.y,
		float(svc1.get("main_fuel_kg", 0.0)), float(svc1.get("rcs_fuel_kg", 0.0)),
	])

	# Trigger live plan computation using selected non-alpha custom berth
	op._plot_btn.emit_signal("pressed")
	var got_plan := await _wait_for(func() -> bool:
		var cands: Array = snap_box["snap"].get("candidates", [])
		return not cands.is_empty() and str((cands[0] as Dictionary).get("dest_berth_id", "")) == custom_berth
	, 8.0)
	_check(got_plan, "Live Godot planner computed route targeting custom non-alpha berth " + custom_berth)

	if not cross_st.is_empty():
		op.select_destination(cross_st)
		await process_frame
		_check(op._cross_body_lbl.visible and "INTERPLANETARY" in op._cross_body_lbl.text and not op._plot_btn.disabled,
			"Live Godot UI unlocks cross-body station " + cross_st + " with interplanetary notice in PU-09")
		op.select_destination(custom_st, custom_berth)
		await process_frame

	# Disconnect & reconnect to persistent server and verify same station/berth, pose, and services!
	helm._pu_client.disconnect_from_server()
	await process_frame
	snap_box["snap"] = {}
	helm._pu_client.connect_to_server(url, tok, ship)

	var got_reconn := await _wait_for(func() -> bool:
		var cat: Dictionary = snap_box["snap"].get("catalogue", {})
		var svc: Dictionary = snap_box["snap"].get("inspected_station_services", {})
		return bool(cat.get("loaded", false)) and str(svc.get("station_id", "")) == custom_st and svc.has("stock")
	, 10.0)
	_check(got_reconn, "Live Godot PuClient reconnected, re-paged catalogue, and restored custom station services")
	_check(op.selected_station_id() == custom_st and op.selected_berth_id() == custom_berth,
		"Godot kept selected custom station and berth after reconnect")

	var pose2: Vector2 = op.selected_station_pose_m()
	var svc2: Dictionary = snap_box["snap"].get("inspected_station_services", {}).get("stock", {})
	_check(pose1.distance_to(pose2) < 5000.0 and absf(float(svc1.get("main_fuel_kg", 0.0)) - float(svc2.get("main_fuel_kg", -1.0))) < 1e-3,
		"Godot reports consistent position & finite stock after reconnect")
	print("[POSE_AFTER_RECONNECT] %s:%s pos_m=(%.2f, %.2f) fuel=%.2f rcs=%.2f" % [
		custom_st, custom_berth, pose2.x, pose2.y,
		float(svc2.get("main_fuel_kg", 0.0)), float(svc2.get("rcs_fuel_kg", 0.0)),
	])

	helm._pu_client.disconnect_from_server()
	helm.queue_free()
	await process_frame
