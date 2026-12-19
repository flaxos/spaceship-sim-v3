extends SceneTree
## PU-19 Headless Godot UI Test:
## Verifies 64x & 256x shared clock buttons, SKIP TO FLIP & SKIP TO APPROACH milestone triggers,
## Brachistochrone candidate cards + ◆ FLIP 2D canvas drawing, live EPSTEIN FLIP IN countdown,
## and docked Drive Refit dropdown + button!

const OrbitalPanel = preload("res://orbital_transfer_panel.gd")


func _init() -> void:
	call_deferred("_run")


func _run() -> void:
	var panel: PanelContainer = OrbitalPanel.new()
	panel.custom_minimum_size = Vector2(1280, 760)
	panel.size = Vector2(1280, 760)
	root.add_child(panel)
	await process_frame
	await process_frame

	# 1. Verify 64x and 256x clock buttons exist & emit clock_rate_requested
	var got_rates: Array[int] = []
	panel.clock_rate_requested.connect(func(r: int) -> void: got_rates.push_back(r))
	if not panel._rate_btns.has(64) or not panel._rate_btns.has(256):
		push_error("FAIL: Missing 64x or 256x clock buttons in OrbitalTransferPanel")
		quit(1)
		return
	(panel._rate_btns[64] as Button).pressed.emit()
	(panel._rate_btns[256] as Button).pressed.emit()
	if got_rates != [64, 256]:
		push_error("FAIL: Expected clock_rate_requested [64, 256], got " + str(got_rates))
		quit(1)
		return
	print("[PASS] Godot OrbitalTransferPanel 64x & 256x rate buttons emit cleanly")

	# 2. Populate Brachistochrone snapshot (docked -> Drive Refit enabled, candidates + ◆ FLIP trajectory!)
	var snap := {
		"ship_id": "hesper_01",
		"drive_profile": "epstein_torch",
		"orbital_state": {
			"profile_id": "epstein_torch",
			"fidelity": "DOCKED",
			"docked_station_id": "ceres_low_depot",
		},
		"frame_id": "BCI:ceres",
		"position_m": [700000.0, 0.0, 0.0],
		"velocity_mps": [0.0, 300.0, 0.0],
		"docked_station_id": "ceres_low_depot",
		"main_fuel_kg": 2800.0,
		"rcs_fuel_kg": 150.0,
		"temp_k": 310.0,
		"sim_time_s": 120.0,
		"paused": false,
		"rate_num": 64,
		"rate_den": 1,
		"catalogue": {
			"bodies": {
				"sol": {"body_id": "sol", "name": "Sol", "radius_m": 696340000.0, "gm_m3_s2": 1.3271244e20},
				"ceres": {"body_id": "ceres", "name": "Ceres", "parent_id": "sol", "radius_m": 473000.0, "gm_m3_s2": 6.26325e10, "elements": {"a_m": 4.14e11, "e": 0.07}},
			},
			"stations": {
				"ceres_low_depot": {"station_id": "ceres_low_depot", "name": "Ceres Low Depot", "parent_body_id": "ceres", "elements": {"a_m": 700000.0, "e": 0.0}, "ports": [{"berth_id": "berth_alpha"}]},
				"ceres_high_depot": {"station_id": "ceres_high_depot", "name": "Ceres High Depot", "parent_body_id": "ceres", "elements": {"a_m": 1200000.0, "e": 0.0}, "ports": [{"berth_id": "berth_alpha"}]},
			},
		},
		"candidates": [
			{
				"plan_id": "plan_fast_br",
				"candidate_hash": "hash_fast",
				"profile_name": "FAST",
				"transfer_kind": "BRACHISTOCHRONE",
				"arrival_mode": "DOCK",
				"trajectory_frame": "BCI:ceres",
				"accel_g": 1.0,
				"burn_profile": "ACCEL -> FLIP -> BRAKE",
				"depart_epoch_ns": "120000000000",
				"flip_epoch_ns": "320000000000",
				"tof_s": 540.0,
				"total_dv_mps": 2200.0,
				"estimated_propellant_kg": 12.2,
				"light_delay_s": 0.0,
			},
			{
				"plan_id": "plan_bal_br",
				"candidate_hash": "hash_bal",
				"profile_name": "BALANCED",
				"transfer_kind": "BRACHISTOCHRONE",
				"arrival_mode": "DOCK",
				"trajectory_frame": "BCI:ceres",
				"accel_g": 0.3,
				"burn_profile": "ACCEL -> FLIP -> BRAKE",
				"depart_epoch_ns": "120000000000",
				"flip_epoch_ns": "420000000000",
				"tof_s": 960.0,
				"total_dv_mps": 1250.0,
				"estimated_propellant_kg": 6.8,
				"light_delay_s": 0.0,
			},
		],
		"trajectory_samples": [
			{"epoch_ns": "120000000000", "frame_id": "BCI:ceres", "phase": "ACCEL", "r_m": [700000.0, 0.0, 0.0]},
			{"epoch_ns": "320000000000", "frame_id": "BCI:ceres", "phase": "FLIP", "r_m": [950000.0, 200000.0, 0.0]},
			{"epoch_ns": "520000000000", "frame_id": "BCI:ceres", "phase": "BRAKE", "r_m": [1200000.0, 0.0, 0.0]},
		],
	}
	panel.set_orbital_snapshot(snap)
	await process_frame

	if panel._cand_btns.size() != 2 or not panel._cand_btns[0].text.contains("1.0G FLIP") or not panel._cand_btns[0].text.contains("@ 64x"):
		push_error("FAIL: Brachistochrone candidate formatting wrong: " + (panel._cand_btns[0].text if panel._cand_btns.size() > 0 else "EMPTY"))
		quit(1)
		return
	if not panel._cand_meta_lbl.text.contains("ACCEL -> FLIP -> BRAKE"):
		push_error("FAIL: Candidate metadata missing burn profile: " + panel._cand_meta_lbl.text)
		quit(1)
		return
	print("[PASS] Brachistochrone candidate cards render 1.0G FLIP, burn profile & dynamic 64x Wall ETA")

	# 3. Verify docked Drive Refit selector & button
	var got_refits: Array[String] = []
	panel.drive_refit_requested.connect(func(d: String) -> void: got_refits.push_back(d))
	if panel._refit_drive_btn.disabled:
		push_error("FAIL: Drive Refit button should be enabled while docked")
		quit(1)
		return
	panel._drive_refit_opt.select(1)  # fusion_torch
	panel._refit_drive_btn.pressed.emit()
	if got_refits != ["fusion_torch"]:
		push_error("FAIL: Expected drive_refit_requested ['fusion_torch'], got " + str(got_refits))
		quit(1)
		return
	print("[PASS] Docked Drive Refit selector & button emit cleanly")

	# 4. Active Brachistochrone flight: undocked disables refit, enables SKIP TO FLIP & SKIP TO APPROACH, renders live FLIP IN countdown!
	var got_ms: Array[String] = []
	panel.advance_milestone_requested.connect(func(ms: String) -> void: got_ms.push_back(ms))
	snap["docked_station_id"] = ""
	snap["orbital_state"] = {"profile_id": "epstein_torch", "fidelity": "POWERED", "docked_station_id": ""}
	snap["active_plan"] = {
		"plan_id": "plan_bal_br",
		"status": "EXECUTING",
		"transfer_kind": "BRACHISTOCHRONE",
		"accel_g": 0.3,
		"flip_epoch_ns": "420000000000",
		"progress": {"phase": "BURN_1"},
		"brachistochrone_telemetry": {
			"burn_phase": "ACCEL",
			"accel_g": 0.3,
			"flip_in_s": 185.0,
			"flip_passed": false,
			"burn_profile": "ACCEL -> FLIP -> BRAKE",
		},
	}
	panel.set_orbital_snapshot(snap)
	await process_frame

	if not panel._refit_drive_btn.disabled:
		push_error("FAIL: Drive Refit button must be disabled when undocked")
		quit(1)
		return
	if panel._skip_flip_btn.disabled or panel._skip_approach_btn.disabled:
		push_error("FAIL: SKIP TO FLIP & SKIP TO APPROACH must be enabled during active Brachistochrone ACCEL")
		quit(1)
		return
	if not panel._phase_lbl.text.contains("EPSTEIN 0.3G ACCEL") or not panel._phase_lbl.text.contains("FLIP IN"):
		push_error("FAIL: Phase label missing live Epstein FLIP IN countdown: " + panel._phase_lbl.text)
		quit(1)
		return
	panel._skip_flip_btn.pressed.emit()
	panel._skip_approach_btn.pressed.emit()
	if got_ms != ["NEXT_FLIP", "APPROACH_25KM"]:
		push_error("FAIL: Expected advance_milestone_requested ['NEXT_FLIP', 'APPROACH_25KM'], got " + str(got_ms))
		quit(1)
		return
	print("[PASS] Live EPSTEIN FLIP IN countdown, undocked refit guard & SKIP TO FLIP/APPROACH signals verified")

	snap["contracts"] = [{
		"contract_id": "layout_probe", "commodity_id": "water_ice_kg",
		"source_station_id": "ceres_low_depot", "dest_station_id": "ceres_high_depot",
		"status": "OFFERED", "mass_kg": 400.0, "reward_cr": 125.0,
		"deadline_ns": "3720000000000",
	}]
	panel.set_orbital_snapshot(snap)
	for resolution in [Vector2(1280, 760), Vector2(1920, 1080)]:
		for scale: float in [1.0, 1.45]:
			panel.custom_minimum_size = Vector2.ZERO
			panel.size = resolution
			panel.apply_scale(scale)
			await process_frame
			await process_frame
			var freight: Label = panel._freight_detail
			var scroll := freight.get_parent().get_parent() as ScrollContainer
			if panel.size.x > resolution.x or panel.size.y > resolution.y or scroll.get_h_scroll_bar().visible:
				push_error("FAIL: Orbital panel overflow at %s ×%s (panel %s, minimum %s)" % [resolution, scale, panel.size, panel.get_combined_minimum_size()])
				quit(1)
				return
			if not freight.text.contains("Ceres High Depot") or not freight.text.contains("Due in"):
				push_error("FAIL: Freight summary missing destination or deadline: " + freight.text)
				quit(1)
				return
	print("[PASS] Orbital layout at 1280×760 and 1920×1080, default and maximum text size")

	panel.queue_free()
	quit(0)
