extends SceneTree
## PU-17 headless UI test:
## 1. Exterior orbit camera HUD projection (_project & _project_point) projects targets at true 3D screen position (not glued onto ship hull).
## 2. 16x clock rate button + dynamic wall/sim ETA updates immediately across 8x -> 1x -> 16x -> PAUSE -> HOLDING.
## 3. Clean human-readable labels with zero raw underscores in Cargo/Wallet, Berths, Contracts, Services, Absence Banner, Phase, Status, Comms, Helm & Candidates.

const FlightView = preload("res://flight_view.gd")
const Instruments = preload("res://instruments.gd")
const OrbitalTransferPanel = preload("res://orbital_transfer_panel.gd")
const PuClient = preload("res://pu_client.gd")


func _fail(msg: String) -> void:
	printerr("[FAIL] ", msg)
	quit(1)


func _check(cond: bool, msg: String) -> void:
	if not cond:
		_fail(msg)


func _make_pu_snap(rate_num: int, paused: bool, plan_status: String = "EXECUTING") -> Dictionary:
	return {
		"connected": true,
		"principal_is_admin": true,
		"principal_role": "CAPTAIN",
		"account_id": "acct_captain",
		"ship_id": "hesper_01",
		"ship_visible": true,
		"frame_id": "BCI:ceres",
		"fidelity": "COAST_NUMERIC",
		"sim_time_s": 1380.0,
		"rate_num": rate_num,
		"rate_den": 1,
		"paused": paused,
		"position_m": [780000.0, 210000.0, 0.0],
		"velocity_mps": [-65.0, 255.0, 0.0],
		"main_fuel_kg": 585.0,
		"rcs_fuel_kg": 118.0,
		"temp_k": 316.0,
		"docked_station_id": "ceres_low_depot",
		"docked_berth_id": "berth_alpha",
		"station_stock": {"main_fuel_kg": 4000.0, "rcs_fuel_kg": 800.0, "repair_units": 60.0},
		"inspected_station_id": "ceres_high_depot",
		"inspected_station_services": {"stock": {"main_fuel_kg": 3500.0, "rcs_fuel_kg": 600.0, "repair_units": 40.0}},
		"seat_owners": {"helm": "acct_captain:sess1"},
		"cargo_summary": {
			"wallet_cr": 15250.0,
			"cargo_mass_kg": 250.0,
			"cargo_cap_kg": 2000.0,
			"active_transfers": [
				{"status": "ACTIVE", "commodity_id": "water_ice_kg", "moved_minor": 125000, "target_minor": 250000}
			],
		},
		"contracts": [
			{
				"contract_id": "ctr_ceres_01",
				"mission_kind": "LOSS_REPLACEMENT",
				"status": "IN_PROGRESS",
				"source_station_id": "ceres_low_depot",
				"dest_station_id": "ceres_high_depot",
				"mass_kg": 250.0,
				"reward_cr": 1800.0,
				"assigned_ship_id": "hesper_01",
				"loaded_kg": 125.0,
				"delivered_kg": 0.0,
			}
		],
		"active_plan": {"plan_id": "pln_1", "status": plan_status, "progress": {"phase": "BURN_1"}},
		"candidates": [
			{
				"plan_id": "cand_1",
				"candidate_hash": "h1",
				"profile_name": "LOW_FUEL",
				"tof_s": 9840.0,
				"total_dv_mps": 48.5,
				"estimated_propellant_kg": 18.2,
				"transfer_kind": "INTRA_SOI",
				"arrival_mode": "DOCK",
				"trajectory_frame": "BCI:ceres",
				"n_revs": 0,
				"light_delay_s": 0.0,
				"alternate_stations": [{"station_id": "ceres_high_depot"}],
			}
		],
		"absence_summary": {
			"plan_status": plan_status,
			"plan_phase": "COAST_NUMERIC",
			"elapsed_s": 1380.0,
			"delivered_impulse_n_s": 24000.0,
			"consumed_propellant_kg": 14.2,
			"main_fuel_kg": 585.0,
			"temp_k": 316.0,
			"eta_s": 8460.0,
			"fidelity": "COAST_NUMERIC",
			"docked_station_id": "",
			"events_since": [{"epoch_ns": "12000000000", "kind": "plan_approved"}],
		},
		"comms_summary": {"target_id": "ceres_high_depot", "one_way_delay_s": 0.01, "in_transit_count": 0, "delivered_count": 1},
		"catalogue": {
			"loaded": true,
			"version": "pu-sol-system-v1",
			"hash": "pu17_test",
			"bodies": {
				"ceres": {"body_id": "ceres", "name": "Ceres", "parent_id": "sol", "radius_m": 473000.0, "gm_m3_s2": 6.26284e10},
			},
			"stations": {
				"ceres_low_depot": {"station_id": "ceres_low_depot", "name": "Ceres Low Depot", "parent_body_id": "ceres", "public_visible": true, "elements": {"a_m": 700000.0, "e": 0.0, "m0_rad": 0.0}, "ports": [{"berth_id": "berth_alpha"}]},
				"ceres_high_depot": {"station_id": "ceres_high_depot", "name": "Ceres High Depot", "parent_body_id": "ceres", "public_visible": true, "elements": {"a_m": 1000000.0, "e": 0.0, "m0_rad": 0.7}, "ports": [{"berth_id": "berth_alpha"}, {"berth_id": "relay_berth"}]},
			},
		},
	}


func _initialize() -> void:
	call_deferred("_run_test")


func _run_test() -> void:
	root.size = Vector2i(1280, 720)

	# 1. Verify ORBIT_EXTERIOR HUD reticle projection is NOT glued onto the ship hull
	var view := FlightView.new()
	root.add_child(view)
	var hud := Instruments.new()
	hud.size = Vector2(1280, 720)
	hud.camera = view._camera
	root.add_child(hud)
	await process_frame

	view.camera_mode = "ORBIT_EXTERIOR"
	var cam: Camera3D = view._camera
	# Place camera 45 m behind/above ship (0, 0, 0) looking down ~15 deg at ship
	cam.look_at_from_position(Vector3(0.0, 12.0, 44.0), Vector3.ZERO, Vector3.UP)
	await process_frame

	var bounds := Rect2(80.0, 80.0, 1120.0, 560.0)
	var center := Vector2(640.0, 360.0)
	var ship_screen: Vector2 = cam.unproject_position(Vector3.ZERO)

	# Distant target 22 km straight ahead along -Z (horizontal, ~15 deg above ship in screen space!)
	var far_rel := Vector3(0.0, 0.0, -22000.0)
	var far_proj: Dictionary = hud._project_point(far_rel, bounds, center)
	var true_far_screen: Vector2 = cam.unproject_position(cam.global_position + (far_rel - cam.global_position).normalized() * 1000.0)
	_check(not bool(far_proj.get("behind", true)), "Far target in front of exterior camera must not report behind")
	var far_err: float = (far_proj["at"] as Vector2).distance_to(true_far_screen)
	_check(far_err < 2.0, "Far target reticle must project to true sky ray (err=%.2f px)" % far_err)
	var far_sep: float = (far_proj["at"] as Vector2).distance_to(ship_screen)
	_check(far_sep > 100.0, "22 km target must NOT be glued onto ship center in ORBIT_EXTERIOR (sep=%.1f px)" % far_sep)

	# Close docking target 30 m to port-forward: must project directly onto true 3D position
	var close_rel := Vector3(-18.0, 4.0, -24.0)
	var close_proj: Dictionary = hud._project_point(close_rel, bounds, center)
	var true_close_screen: Vector2 = cam.unproject_position(close_rel)
	var close_err: float = (close_proj["at"] as Vector2).distance_to(true_close_screen)
	_check(close_err < 2.0, "Close 30m berth reticle must project onto true 3D berth pixel (err=%.2f px)" % close_err)

	# 2. Verify 16x button, dynamic ETA across 8x -> 1x -> 16x -> PAUSE -> HOLDING, and zero underscores!
	var panel := OrbitalTransferPanel.new()
	panel.size = Vector2(1280, 720)
	root.add_child(panel)
	await process_frame

	_check(panel._rate_btns.has(16), "OrbitalTransferPanel must include 16x clock rate button")
	var requested_rates: Array[int] = []
	panel.clock_rate_requested.connect(func(r: int) -> void: requested_rates.push_back(r))
	(panel._rate_btns[16] as Button).emit_signal("pressed")
	_check(requested_rates == [16], "Pressing 16x button must emit clock_rate_requested(16)")

	# 8x snapshot (8460 s = 2h 21m sim -> 17m 38s real @ 8x)
	panel.set_orbital_snapshot(_make_pu_snap(8, false, "EXECUTING"))
	await process_frame
	var body_8x: String = panel._absence_body.text
	_check("ETA 17m 38s real (2h 21m sim @ 8x)" in body_8x, "Expected dynamic 8x ETA in absence banner, got: %s" % body_8x)
	_check("~20m 30s @ 8x" in panel._cand_btns[0].text, "Expected candidate button real-time estimate at 8x, got: %s" % panel._cand_btns[0].text)

	# Switch dynamically to 1x -> ETA shifts immediately to 2h 21m (no real/@ 8x suffix)
	panel.set_orbital_snapshot(_make_pu_snap(1, false, "EXECUTING"))
	await process_frame
	var body_1x: String = panel._absence_body.text
	_check("ETA 2h 21m" in body_1x and "@ 8x" not in body_1x and "real (" not in body_1x, "Expected 1x ETA shift, got: %s" % body_1x)
	_check("@ 8x" not in panel._cand_btns[0].text, "Candidate button should clear @ 8x when returning to 1x, got: %s" % panel._cand_btns[0].text)

	# Switch dynamically to 16x -> ETA halves to 8m 49s real @ 16x
	panel.set_orbital_snapshot(_make_pu_snap(16, false, "EXECUTING"))
	await process_frame
	var body_16x: String = panel._absence_body.text
	_check("ETA 8m 49s real (2h 21m sim @ 16x)" in body_16x, "Expected dynamic 16x ETA, got: %s" % body_16x)

	# Switch to PAUSED -> ETA Paused (2h 21m sim)
	panel.set_orbital_snapshot(_make_pu_snap(0, true, "EXECUTING"))
	await process_frame
	_check("ETA Paused (2h 21m sim)" in panel._absence_body.text, "Expected PAUSED ETA, got: %s" % panel._absence_body.text)

	# Switch to HOLDING -> ETA Held (2h 21m sim)
	panel.set_orbital_snapshot(_make_pu_snap(8, false, "HOLDING"))
	await process_frame
	_check("ETA Held (2h 21m sim)" in panel._absence_body.text, "Expected HELD ETA, got: %s" % panel._absence_body.text)

	# 3. Verify ZERO raw underscores across every player-facing label & dropdown in M Orbital!
	panel.set_orbital_snapshot(_make_pu_snap(8, false, "EXECUTING"))
	await process_frame
	var inspected_texts := {
		"absence_title": panel._absence_title.text,
		"absence_body": panel._absence_body.text,
		"events_lbl": panel._events_lbl.text,
		"phase_lbl": panel._phase_lbl.text,
		"status_lbl": panel._status_lbl.text,
		"dock_lbl": panel._dock_lbl.text,
		"cargo_lbl": panel._cargo_lbl.text,
		"comms_lbl": panel._comms_lbl.text,
		"helm_seat_btn": panel._helm_seat_btn.text,
		"cand_0": panel._cand_btns[0].text,
		"cand_meta": panel._cand_meta_lbl.text,
		"berth_0": panel._berth_select.get_item_text(0),
		"berth_1": panel._berth_select.get_item_text(1),
		"contract_0": panel._contract_opt.get_item_text(0),
		"comm_0": panel._comm_opt.get_item_text(0),
	}
	for k in inspected_texts.keys():
		var txt := str(inspected_texts[k])
		_check(txt.find("_") == -1, "Found raw underscore in %s: '%s'" % [k, txt])
	_check(panel._berth_select.get_item_text(0) == "Berth Alpha", "Expected 'Berth Alpha' in berth dropdown, got '%s'" % panel._berth_select.get_item_text(0))
	_check(panel.selected_berth_id() == "berth_alpha", "Raw berth_id must stay intact internally")
	_check("Water Ice" in panel._cargo_lbl.text, "Expected 'Water Ice' in cargo label, got '%s'" % panel._cargo_lbl.text)
	_check("Ceres Low Depot -> Ceres High Depot" in panel._contract_opt.get_item_text(0), "Expected clean station names in contract dropdown, got '%s'" % panel._contract_opt.get_item_text(0))

	# 4. Verify PuClient build_flight_snapshot supplies clean target_display_name & berth track name (no underscores)
	var pu := PuClient.new()
	root.add_child(pu)
	pu.catalogue_stations = {
		"ceres_high_depot": {"station_id": "ceres_high_depot", "name": "Ceres High Depot"},
	}
	pu.latest_raw_state = {
		"ship_id": "hesper_01",
		"armed": false,
		"seat_owners": {},
		"active_plan": {"status": "HOLDING", "progress": {"phase": "COAST"}},
		"orbital_state": {"frame_id": "BCI:ceres", "fidelity": "COAST_NUMERIC"},
		"bridge_view": {
			"origin_frame_id": "LOCAL:hesper_01",
			"frame_revision": 1,
			"reference_station": {
				"station_id": "ceres_high_depot",
				"name": "Ceres High Depot",
				"berth_id": "berth_alpha",
				"berth_rel_position_m": [22000.0, 0.0, 0.0],
				"range_m": 22000.0,
			},
			"telemetry": {"range_m": 22000.0},
		},
	}
	var fsnap: Dictionary = pu.build_flight_snapshot()
	_check(str(fsnap.get("target_display_name", "")) == "Ceres High Depot", "Expected clean target_display_name, got '%s'" % str(fsnap.get("target_display_name", "")))
	_check(str(fsnap.get("assist_phase", "")) == "HOLDING", "Expected HOLDING assist_phase for held orbit plan, got '%s'" % str(fsnap.get("assist_phase", "")))
	var btrk: Dictionary = (fsnap.get("tracks", {}) as Dictionary).get("berth_alpha", {})
	_check(str(btrk.get("name", "")) == "Ceres High Depot · Berth Alpha", "Expected clean berth track name, got '%s'" % str(btrk.get("name", "")))

	print("[PASS] PU-17 UAT polish checks (exterior reticle projection, 16x + dynamic ETA, zero-underscore PU labels)")
	quit(0)
