extends SceneTree
## PU-09 Interplanetary Careers Godot UI Verification:
## 1. Standalone OrbitalTransferPanel checks (unlocked cross-body planning, ArrivalModeSelect,
##    MAP: AUTO|LOCAL|SOL rendering, candidate alternate-stop & light-delay metadata, comms hail signal,
##    and 1280x760 layout fit at 1.45x font scale).
## 2. Optional live Helm -> PuClient -> PersistentApiGateway integration check (when PU_TEST_URL is set).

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
	print("PU-09 Godot UI checks: %d passed, %d failed" % [_passed, _failed])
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

	var mu_sol := 1.32712440018e20
	var mu_earth := 3.986004418e14
	var mu_mars := 4.282837e13
	var au := 149_597_870_700.0
	var snap: Dictionary = {
		"ship_id": "torch_01",
		"ship_visible": true,
		"frame_id": "BCI:earth",
		"position_m": [6_978_000.0, 0.0, 0.0],
		"velocity_mps": [0.0, 7557.0, 0.0],
		"fidelity": "DOCKED",
		"docked_station_id": "earth_leo_gateway",
		"sim_time_s": 0.0,
		"main_fuel_kg": 18_500.0,
		"rcs_fuel_kg": 240.0,
		"temp_k": 292.0,
		"absence_summary": {
			"plan_status": "IDLE",
			"plan_phase": "DOCKED",
			"delivered_impulse_n_s": 0.0,
			"consumed_propellant_kg": 0.0,
			"main_fuel_kg": 18_500.0,
			"temp_k": 292.0,
			"docked_station_id": "earth_leo_gateway",
		},
		"comms_summary": {
			"target_id": "mars_ares_hub",
			"one_way_delay_s": 420.5,
			"round_trip_s": 841.0,
			"in_transit_count": 1,
			"delivered_count": 0,
		},
		"catalogue": {
			"loaded": true,
			"version": "pu-sol-system-v1",
			"bodies": {
				"sol": {"body_id": "sol", "name": "Sol", "parent_id": "", "radius_m": 6.96e8, "gm_m3_s2": mu_sol, "elements": {}},
				"earth": {"body_id": "earth", "name": "Earth", "parent_id": "sol", "radius_m": 6.371e6, "gm_m3_s2": mu_earth, "elements": {"a_m": au, "e": 0.0167, "i_rad": 0.0, "raan_rad": 0.0, "argp_rad": 0.0, "m0_rad": 0.0, "epoch_ns": "0", "mu_parent_m3_s2": mu_sol}},
				"mars": {"body_id": "mars", "name": "Mars", "parent_id": "sol", "radius_m": 3.3895e6, "gm_m3_s2": mu_mars, "elements": {"a_m": 1.5236 * au, "e": 0.0934, "i_rad": 0.032, "raan_rad": 0.86, "argp_rad": 5.0, "m0_rad": 0.7, "epoch_ns": "0", "mu_parent_m3_s2": mu_sol}},
				"jupiter": {"body_id": "jupiter", "name": "Jupiter", "parent_id": "sol", "radius_m": 6.9911e7, "gm_m3_s2": 1.266865e17, "elements": {"a_m": 5.204 * au, "e": 0.0489, "i_rad": 0.022, "raan_rad": 1.75, "argp_rad": 4.77, "m0_rad": 1.2, "epoch_ns": "0", "mu_parent_m3_s2": mu_sol}},
			},
			"stations": {
				"earth_leo_gateway": {"station_id": "earth_leo_gateway", "name": "Earth LEO Gateway", "parent_body_id": "earth", "elements": {"a_m": 6_978_000.0, "e": 0.0, "m0_rad": 0.0}, "ports": [{"berth_id": "passenger_ring_a"}]},
				"mars_ares_hub": {"station_id": "mars_ares_hub", "name": "Ares Orbital Hub", "parent_body_id": "mars", "elements": {"a_m": 4_200_000.0, "e": 0.0, "m0_rad": 0.4}, "ports": [{"berth_id": "ares_prime"}]},
				"mars_sync_yard": {"station_id": "mars_sync_yard", "name": "Mars Sync Yard", "parent_body_id": "mars", "elements": {"a_m": 20_427_000.0, "e": 0.0, "m0_rad": 1.1}, "ports": [{"berth_id": "sync_dock_1"}]},
			},
		},
		"candidates": [{
			"plan_id": "plan_demo_sol",
			"profile_name": "BALANCED",
			"candidate_hash": "hash_demo",
			"dest_station_id": "mars_ares_hub",
			"dest_berth_id": "ares_prime",
			"tof_s": 12_500_000.0,
			"total_dv_mps": 48_000.0,
			"estimated_propellant_kg": 4_200.0,
			"transfer_kind": "INTERPLANETARY",
			"arrival_mode": "ORBIT",
			"trajectory_frame": "SOL_ICRF",
			"n_revs": 1,
			"light_delay_s": 420.5,
			"alternate_stations": [{"station_id": "mars_sync_yard", "name": "Mars Sync Yard", "parent_body_id": "mars"}],
		}],
		"trajectory_samples": [
			{"frame_id": "SOL_ICRF", "r_m": [au, 0.0, 0.0]},
			{"frame_id": "SOL_ICRF", "r_m": [0.9 * au, 0.85 * au, 0.0]},
			{"frame_id": "SOL_ICRF", "r_m": [-0.3 * au, 1.42 * au, 0.0]},
			{"frame_id": "SOL_ICRF", "r_m": [-1.2 * au, 0.9 * au, 0.0]},
		],
	}

	op.set_orbital_snapshot(snap)
	op.select_destination("mars_ares_hub", "ares_prime")
	await process_frame
	await process_frame

	_check(op._cross_body_lbl.visible and "INTERPLANETARY" in op._cross_body_lbl.text and not op._plot_btn.disabled,
		"Cross-body destination unlocks INTERPLANETARY planner notice and plot button")

	for am in ["DOCK", "RENDEZVOUS", "ORBIT", "FLYBY"]:
		op.set_arrival_mode(am)
		await process_frame
		_check(op.selected_arrival_mode() == am, "ArrivalModeSelect switches cleanly to " + am)

	# Cycle MAP view modes AUTO -> LOCAL -> SYSTEM -> SOL -> AUTO and exercise System, Sol & Local _draw()
	op.set_map_view_mode("AUTO")
	await process_frame
	op._map_view_btn.emit_signal("pressed")
	await process_frame
	_check(op.get_map_view_mode() == "LOCAL", "Map toggle advances AUTO -> LOCAL")
	op._map_view_btn.emit_signal("pressed")
	await process_frame
	_check(op.get_map_view_mode() == "SYSTEM", "Map toggle advances LOCAL -> SYSTEM")
	if op._map_canvas != null:
		op._map_canvas.queue_redraw()
	await process_frame
	op._map_view_btn.emit_signal("pressed")
	await process_frame
	_check(op.get_map_view_mode() == "SOL", "Map toggle advances SYSTEM -> SOL")
	if op._map_canvas != null:
		op._map_canvas.queue_redraw()
	await process_frame
	op._map_view_btn.emit_signal("pressed")
	await process_frame
	_check(op.get_map_view_mode() == "AUTO", "Map toggle wraps SOL -> AUTO cleanly")

	# Comms relay label & hail dispatch signal
	_check(op._comms_lbl != null and "420.50 s" in op._comms_lbl.text and "In Transit 1" in op._comms_lbl.text,
		"Comms relay readout displays physical 1-way light delay and in-transit count")
	var hail_box := {"tgt": "", "body": ""}
	op.comms_send_requested.connect(func(tgt: String, body_txt: String) -> void:
		hail_box["tgt"] = tgt
		hail_box["body"] = body_txt
	)
	op._hail_input.text = "GREETINGS MARS"
	op._hail_btn.emit_signal("pressed")
	await process_frame
	_check(hail_box["tgt"] == "mars_ares_hub" and hail_box["body"] == "GREETINGS MARS",
		"HAIL TARGET emits comms_send_requested with active target and input message")

	# Candidate metadata shows frame, n_revs, light delay & human-readable alternate stations
	_check(op._cand_meta_lbl.visible and "Interplanetary" in op._cand_meta_lbl.text and "Mars Sync Yard" in op._cand_meta_lbl.text and "Revs 1" in op._cand_meta_lbl.text,
		"Candidate route metadata displays Interplanetary frame, multi-rev count & alternate stations")

	await process_frame
	var min_sz := op.get_combined_minimum_size()
	_check(op.size.x <= 1280.0 and op.size.y <= 760.0 and min_sz.x <= 1280.0 and min_sz.y <= 760.0,
		"Panel size (%.0fx%.0f, min %.0fx%.0f) fits within 1280x760 at 1.45x scale" % [op.size.x, op.size.y, min_sz.x, min_sz.y])

	helm.queue_free()
	await process_frame


func _run_live_checks(url: String, tok: String) -> void:
	var ship := OS.get_environment("PU_TEST_SHIP")
	if ship.is_empty():
		ship = "torch_01"
	var dest_st := OS.get_environment("PU_TEST_DEST")
	if dest_st.is_empty():
		dest_st = "mars_ares_hub"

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
		return bool(cat.get("loaded", false)) and sts.has(dest_st) and sts.has("earth_leo_gateway")
	, 10.0)
	_check(got_cat, "Live Godot PuClient loaded full Sol catalogue including " + dest_st)

	var op: Control = helm._cic_holotable.orbital_panel
	op.select_destination(dest_st)
	op.set_arrival_mode("ORBIT")
	op.set_map_view_mode("SOL")
	await process_frame

	op._plot_btn.emit_signal("pressed")
	var got_plan := await _wait_for(func() -> bool:
		var cands: Array = snap_box["snap"].get("candidates", [])
		var traj: Array = snap_box["snap"].get("trajectory_samples", [])
		if cands.is_empty() or traj.size() < 5:
			return false
		var c0: Dictionary = cands[0]
		return str(c0.get("transfer_kind", "")) == "INTERPLANETARY" and str(c0.get("arrival_mode", "")) == "ORBIT" and str((traj[0] as Dictionary).get("frame_id", "")) == "SOL_ICRF"
	, 10.0)
	_check(got_plan, "Live Godot computed INTERPLANETARY ORBIT plan & fetched SOL_ICRF trajectory pages")

	if op._map_canvas != null:
		op._map_canvas.queue_redraw()
	await process_frame
	await process_frame

	op._hail_input.text = "GODOT_PU09_HAIL"
	op._hail_btn.emit_signal("pressed")
	var got_comms := await _wait_for(func() -> bool:
		var cm: Dictionary = snap_box["snap"].get("comms", {})
		for m in Array(cm.get("messages", [])):
			if m is Dictionary and str((m as Dictionary).get("body", "")) == "GODOT_PU09_HAIL" and float((m as Dictionary).get("one_way_delay_s", 0.0)) > 0.0:
				return true
		return false
	, 8.0)
	_check(got_comms, "Live Godot dispatched light-delayed /comms hail and observed physical delay in PuClient")

	helm._pu_client.disconnect_from_server()
	helm.queue_free()
	await process_frame
