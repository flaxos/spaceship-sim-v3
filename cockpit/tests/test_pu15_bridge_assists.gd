extends SceneTree
## PU-15 Persistent 3D Bridge Flight Assists, FoW Target Selection & Live E2E Verification Suite.
## 1. Standalone 1920x1080 @ 1.0x & 1280x760 @ 1.45x HUD/snapshot/cue verification.
## 2. Live WebSocket + REST E2E against a running Sol persistent server when PU_TEST_URL + PU_TEST_TOKEN
##    are set (plus optional Vulkan 1920x1080 capture when PU_CAPTURE_DIR is set on a real display).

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
		print("[FAIL] " + msg)


func _wait_for(pred: Callable, timeout_s: float = 15.0) -> bool:
	var deadline := Time.get_ticks_msec() + int(timeout_s * 1000.0)
	while Time.get_ticks_msec() < deadline:
		if pred.call():
			return true
		await process_frame
	return false


func _capture_if_enabled(cap_dir: String, filename: String) -> void:
	if cap_dir.is_empty() or DisplayServer.get_name() == "headless":
		return
	for _i in range(6):
		await process_frame
	var img := root.get_texture().get_image()
	if img != null:
		DirAccess.make_dir_recursive_absolute(cap_dir)
		var out_p := cap_dir.path_join(filename)
		var err := img.save_png(out_p)
		_check(err == OK, "Saved Vulkan GPU screenshot %s" % filename)


func _send_key(helm: Node, code: Key, pressed: bool, shift: bool = false) -> void:
	var ev := InputEventKey.new()
	ev.keycode = code
	ev.physical_keycode = code
	ev.pressed = pressed
	ev.shift_pressed = shift
	ev.echo = false
	helm._input(ev)


func _make_assist_raw_state(
	rev: int,
	sess: String,
	assist_mode: String,
	assist_phase: String,
	corridor_ok: bool,
	sel_tgt: String = "ceres_low_depot"
) -> Dictionary:
	return {
		"epoch": "pu15_test_epoch",
		"lifecycle": "RUNNING",
		"entity_revision": rev,
		"universe_revision": rev,
		"ship_id": "hesper_01",
		"hull_id": "lab_courier",
		"frame": {"id": "BCI:ceres", "revision": 0},
		"clock": {"sim_time_ns": str(rev * 100_000_000), "tick_index": rev * 6, "rate": {"num": 1, "den": 1}, "paused": false},
		"q_wxyz": [1.0, 0.0, 0.0, 0.0],
		"omega_body_rad_s": [0.0, 0.0, 0.04],
		"armed": false,
		"seat_owners": {"helm": sess},
		"requested": 0.0,
		"available": 1.0,
		"delivered": 0.15 if assist_mode != "MANUAL" else 0.0,
		"main_fuel_kg": 614.0,
		"rcs_fuel_kg": 118.4,
		"drive_temp_k": 330.0,
		"assist_mode": assist_mode,
		"assist_phase": assist_phase,
		"selected_target_id": sel_tgt,
		"orbital_state": {
			"frame_id": "BCI:ceres",
			"fidelity": "POWERED" if assist_mode != "MANUAL" else "ACTIVE",
			"position_m": [700086.0, 0.0, 0.0],
			"velocity_mps": [0.0, 299.1, 0.0],
			"q_wxyz": [1.0, 0.0, 0.0, 0.0],
			"docked_station_id": null,
			"docked_berth_id": null,
			"engineering": {
				"main_fuel_kg": 614.0,
				"main_fuel_cap_kg": 1200.0,
				"rcs_fuel_kg": 118.4,
				"rcs_fuel_cap_kg": 150.0,
				"temp_k": 330.0,
				"o2_kg": 80.0,
				"hull_integrity": 1.0,
			},
		},
		"bridge_view": {
			"origin_frame_id": "BCI:ceres",
			"frame_revision": 0,
			"selected_target_id": sel_tgt,
			"local_assist": {
				"mode": assist_mode,
				"phase": assist_phase,
				"target_id": "ceres_low_depot" if assist_mode == "DOCK_ALIGN" else sel_tgt,
				"berth_id": "berth_alpha" if assist_mode == "DOCK_ALIGN" else null,
				"active": assist_mode != "MANUAL",
			},
			"primary_body": {
				"body_id": "ceres",
				"name": "Ceres",
				"radius_m": 473000.0,
				"mu": 6.26284e10,
				"rel_position_m": [-700086.0, 0.0, 0.0],
				"distance_m": 700086.0,
			},
			"reference_station": {
				"station_id": "ceres_low_depot",
				"name": "Ceres Low Depot",
				"berth_id": "berth_alpha",
				"range_m": 86.0,
				"station_rel_position_m": [-86.0, 0.0, 0.0],
				"station_rel_velocity_mps": [0.0, 0.0, 0.0],
				"berth_rel_position_m": [-6.0, 0.0, 0.0],
				"berth_rel_velocity_mps": [-0.25, 0.0, 0.0],
				"berth_forward_world": [1.0, 0.0, 0.0],
				"berth_up_world": [0.0, 0.0, 1.0],
				"dock_state": "CORRIDOR" if corridor_ok else "FREE",
				"dock_metrics": {
					"range_m": 6.0,
					"axial_m": 6.0,
					"lateral_m": 0.4,
					"angle_deg": 0.8,
					"roll_deg": 0.6,
					"closing_mps": 0.25,
					"lateral_mps": 0.05,
					"corridor_ok": corridor_ok,
				},
			},
			"local_stations": [
				{
					"station_id": "ceres_low_depot",
					"name": "Ceres Low Depot",
					"berth_id": "berth_alpha",
					"range_m": 86.0,
					"rel_position_m": [-86.0, 0.0, 0.0],
					"rel_velocity_mps": [0.0, 0.0, 0.0],
					"forward_world": [1.0, 0.0, 0.0],
					"up_world": [0.0, 0.0, 1.0],
				},
				{
					"station_id": "ceres_high_depot",
					"name": "Ceres High Depot",
					"berth_id": "berth_alpha",
					"range_m": 2200000.0,
					"rel_position_m": [1700000.0, 1400000.0, 0.0],
					"rel_velocity_mps": [-90.0, 60.0, 0.0],
					"forward_world": [1.0, 0.0, 0.0],
					"up_world": [0.0, 0.0, 1.0],
				},
			],
			"nearby_ships": [],
			"telemetry": {
				"heading_deg": 0.0,
				"pitch_deg": 0.0,
				"roll_deg": 0.0,
				"speed_mps": 0.25,
				"orbital_speed_mps": 299.1,
				"range_m": 6.0,
				"closing_mps": 0.25,
				"altitude_m": 227086.0,
				"accel_g": 0.008,
				"max_accel_mps2": 0.40,
				"rcs_delivered_n": [-320.0, 12.0, 0.0],
				"main_fuel_cap_kg": 1200.0,
				"rcs_fuel_cap_kg": 150.0,
				"o2_kg": 80.0,
				"o2_cap_kg": 100.0,
				"hull_integrity": 1.0,
				"target_id": sel_tgt,
				"nav_guidance": {
					"target_id": sel_tgt,
					"range_m": 6.0,
					"rel_speed_mps": 0.25,
					"closing_mps": 0.25,
					"stop_distance_m": 0.1,
					"brake_time_s": 0.6,
					"retro_locked": false,
				},
			},
		},
	}


func _run_standalone_checks() -> void:
	for cfg in [
		{"w": 1920, "h": 1080, "scale": 1.0},
		{"w": 1280, "h": 760, "scale": 1.45},
	]:
		var win: Window = root
		win.size = Vector2i(int(cfg["w"]), int(cfg["h"]))
		var helm := HelmScene.instantiate()
		root.add_child(helm)
		await process_frame
		await process_frame

		helm._apply_ui_settings({"palette_mode": "DEFAULT", "ui_font_scale": float(cfg["scale"])})
		helm._pu_client.active = true
		helm._pu_client.ship_id = "hesper_01"
		helm._pu_client.account_token = "acc_captain.test"
		helm._pu_client.latest_universe = {"principal": {"account_id": "acc_captain", "role": "MEMBER"}}
		helm._pu_client._last_telemetry_us = Time.get_ticks_usec()
		var sess: String = helm._pu_client.session_id()
		helm._main_menu.visible = false
		helm._cic_holotable.set_persistent_mode(true)
		helm.set_pu_context("BRIDGE")
		await process_frame

		# 1. Verify DOCK_ALIGN READY_TO_LATCH snapshot + cue + DockingScope visibility
		helm._pu_client.latest_raw_state = _make_assist_raw_state(10, sess, "DOCK_ALIGN", "READY_TO_LATCH", true)
		var fsnap: Dictionary = helm._pu_client.build_flight_snapshot()
		helm._on_pu_flight_snapshot(fsnap)
		await process_frame
		_check(
			str(fsnap.get("mode", "")) == "assist" and str(fsnap.get("assist_mode", "")) == "DOCK_ALIGN" and str(fsnap.get("assist_phase", "")) == "READY_TO_LATCH",
			"PuClient projects local_assist DOCK_ALIGN READY_TO_LATCH into flight snapshot (%dx%d)" % [int(cfg["w"]), int(cfg["h"])]
		)
		var cue_dock: String = helm._next_action(Time.get_ticks_usec() + 10_000_000)
		_check(
			"DOCK ALIGN" in cue_dock and "READY TO LATCH" in cue_dock and "L DOCK" in cue_dock,
			"Helm _next_action displays READY TO LATCH cue for DOCK_ALIGN (%dx%d): %s" % [int(cfg["w"]), int(cfg["h"]), cue_dock]
		)
		_check(
			helm._dock_scope != null and helm._dock_scope.visible,
			"DockingScope remains visible during PU DOCK_ALIGN (%dx%d)" % [int(cfg["w"]), int(cfg["h"])]
		)

		# 2. Verify KILL_VELOCITY cue
		helm._pu_client.latest_raw_state = _make_assist_raw_state(11, sess, "KILL_VELOCITY", "RCS_BRAKE", false)
		helm._on_pu_flight_snapshot(helm._pu_client.build_flight_snapshot())
		await process_frame
		var cue_kill: String = helm._next_action(Time.get_ticks_usec() + 10_000_000)
		_check(
			"KILL VELOCITY" in cue_kill and "RCS_BRAKE" in cue_kill,
			"Helm _next_action displays KILL VELOCITY phase cue (%dx%d): %s" % [int(cfg["w"]), int(cfg["h"]), cue_kill]
		)

		helm._exit_persistent_to_menu()
		await process_frame
		helm.queue_free()
		await process_frame


func _run_live_assist_e2e(url: String, token: String, ship_id: String, cap_dir: String) -> void:
	var win: Window = root
	win.size = Vector2i(1920, 1080)
	var helm := HelmScene.instantiate()
	root.add_child(helm)
	await process_frame
	await process_frame

	helm._enter_persistent_universe({
		"server_url": url,
		"account_token": token,
		"ship_id": ship_id,
	})
	var ws_ready := await _wait_for(func() -> bool:
		return helm._pu_client.is_ws_subscribed() \
			and not helm._pu_client.latest_raw_state.is_empty() \
			and helm._pu_client.latest_raw_state.has("bridge_view") \
			and not helm._buffer.latest.is_empty()
	, 20.0)
	_check(ws_ready, "Live Godot PU-15 client connected to /ws/v2/stream with bridge_view")
	if not ws_ready:
		helm._exit_persistent_to_menu()
		helm.queue_free()
		return

	# Enter 3D Bridge, claim helm, undock via [U]
	helm.set_pu_context("BRIDGE")
	await process_frame
	helm._pu_client.claim_helm()
	var claimed := await _wait_for(func() -> bool: return helm._pu_client.is_helm_holder(), 8.0)
	_check(claimed, "Live WS claim_helm succeeded")

	_send_key(helm, KEY_U, true)
	_send_key(helm, KEY_U, false)
	var undocked := await _wait_for(func() -> bool:
		return str(helm._buffer.latest.get("pu_fidelity", "DOCKED")) != "DOCKED"
	, 8.0)
	_check(undocked, "Live [U] undocked ship cleanly from Ceres Low Depot")

	# 1. Cycle local target via [Tab] -> verify server selected_target_id updates, then Shift+Tab back!
	_send_key(helm, KEY_TAB, true, false)
	_send_key(helm, KEY_TAB, false, false)
	var cycled_1 := await _wait_for(func() -> bool:
		return not str(helm._buffer.latest.get("selected_target_id", "")).is_empty()
	, 6.0)
	var first_sel := str(helm._buffer.latest.get("selected_target_id", ""))
	_check(cycled_1, "Live [Tab] selected authoritative local PU target (%s)" % first_sel)
	_send_key(helm, KEY_TAB, true, false)
	_send_key(helm, KEY_TAB, false, false)
	var cycled_2 := await _wait_for(func() -> bool:
		return str(helm._buffer.latest.get("selected_target_id", "")) != first_sel
	, 6.0)
	var second_sel := str(helm._buffer.latest.get("selected_target_id", ""))
	_check(cycled_2, "Live second [Tab] cycled to alternate local PU station (%s)" % second_sel)
	# Return target selection to ceres_low_depot
	helm._pu_client.select_target("ceres_low_depot")
	var back_low := await _wait_for(func() -> bool:
		return str(helm._buffer.latest.get("selected_target_id", "")) == "ceres_low_depot"
	, 6.0)
	_check(back_low, "Restored selected target to ceres_low_depot")

	# 2. Engage [H] HOLD_ATTITUDE -> verify WS telemetry -> abort via [X]
	_send_key(helm, KEY_H, true)
	_send_key(helm, KEY_H, false)
	var hold_ok := await _wait_for(func() -> bool:
		return str(helm._buffer.latest.get("assist_mode", "")) == "HOLD_ATTITUDE"
	, 8.0)
	_check(hold_ok, "Live [H] hotkey engaged HOLD_ATTITUDE on authoritative Python server")

	_send_key(helm, KEY_X, true)
	_send_key(helm, KEY_X, false)
	var abort_ok := await _wait_for(func() -> bool:
		return str(helm._buffer.latest.get("assist_mode", "")) == "MANUAL"
	, 8.0)
	_check(abort_ok, "Live [X] hotkey aborted assist cleanly back to MANUAL")

	# 3. Engage [K] KILL_VELOCITY -> verify active over WS
	_send_key(helm, KEY_K, true)
	_send_key(helm, KEY_K, false)
	var kill_ok := await _wait_for(func() -> bool:
		return str(helm._buffer.latest.get("assist_mode", "")) == "KILL_VELOCITY"
	, 8.0)
	_check(kill_ok, "Live [K] hotkey engaged KILL_VELOCITY on authoritative Python server")

	# 4. Engage [I] DOCK_ALIGN -> wait for READY_TO_LATCH corridor_ok == true -> capture Vulkan proof -> [L] latch!
	_send_key(helm, KEY_I, true)
	_send_key(helm, KEY_I, false)
	var dock_align_ready := await _wait_for(func() -> bool:
		var dm_v: Variant = helm._buffer.latest.get("dock_metrics")
		var corr := dm_v is Dictionary and bool((dm_v as Dictionary).get("corridor_ok", false))
		return str(helm._buffer.latest.get("assist_mode", "")) == "DOCK_ALIGN" and corr
	, 22.0)
	_check(
		dock_align_ready,
		"Live [I] DOCK_ALIGN guided ship into rotating-port READY_TO_LATCH corridor (phase=%s, rng=%.2f m)" % [
			str(helm._buffer.latest.get("assist_phase", "")),
			float(helm._buffer.latest.get("range_m", 0.0)),
		]
	)
	await _capture_if_enabled(cap_dir, "pu15_dock_align_ready_1080p.png")

	# 5. Press [L] to latch dock -> confirm HARD_LATCH & assist returns to MANUAL!
	_send_key(helm, KEY_L, true)
	_send_key(helm, KEY_L, false)
	var latched := await _wait_for(func() -> bool:
		return str(helm._buffer.latest.get("dock_state", "")) == "HARD_LATCH" \
			and str(helm._buffer.latest.get("pu_fidelity", "")) == "DOCKED" \
			and str(helm._buffer.latest.get("assist_mode", "")) == "MANUAL"
	, 10.0)
	_check(latched, "Live [L] latched ship into rotating Ceres Low Depot collar and cleared DOCK_ALIGN")

	# 6. Undock, arm, engage [H], then press [W] manual RCS -> confirm instant manual_takeover aborts assist!
	_send_key(helm, KEY_U, true)
	_send_key(helm, KEY_U, false)
	await _wait_for(func() -> bool: return str(helm._buffer.latest.get("pu_fidelity", "")) != "DOCKED", 8.0)
	helm._pu_client.arm_helm()
	await _wait_for(func() -> bool: return helm._pu_client.is_armed(), 8.0)
	_send_key(helm, KEY_H, true)
	_send_key(helm, KEY_H, false)
	var re_hold := await _wait_for(func() -> bool: return str(helm._buffer.latest.get("assist_mode", "")) == "HOLD_ATTITUDE", 6.0)
	_check(re_hold, "Re-engaged HOLD_ATTITUDE while armed")

	_send_key(helm, KEY_W, true)
	var takeover := await _wait_for(func() -> bool: return str(helm._buffer.latest.get("assist_mode", "")) == "MANUAL", 6.0)
	_send_key(helm, KEY_W, false)
	_check(takeover, "Manual keyboard [W] input immediately triggered manual_takeover aborting HOLD_ATTITUDE")

	# 7. [Space] hard cut -> disarms & zeroes thrust cleanly
	_send_key(helm, KEY_SPACE, true)
	_send_key(helm, KEY_SPACE, false)
	var cut_ok := await _wait_for(func() -> bool:
		return not helm._pu_client.is_armed() and str(helm._buffer.latest.get("assist_mode", "")) == "MANUAL"
	, 6.0)
	_check(cut_ok, "Live [Space] hard cut disarmed helm cleanly")

	helm._exit_persistent_to_menu()
	await process_frame
	helm.queue_free()


func _run() -> void:
	if DisplayServer.get_name() != "headless":
		DisplayServer.window_set_vsync_mode(DisplayServer.VSYNC_DISABLED)
	if OS.get_environment("PU_SKIP_STANDALONE") != "1":
		await _run_standalone_checks()
	var live_url := OS.get_environment("PU_TEST_URL")
	var live_tok := OS.get_environment("PU_TEST_TOKEN")
	if not live_url.is_empty() and not live_tok.is_empty():
		var ship_id := OS.get_environment("PU_TEST_SHIP")
		if ship_id.is_empty():
			ship_id = "hesper_01"
		var cap_dir := OS.get_environment("PU_CAPTURE_DIR")
		await _run_live_assist_e2e(live_url, live_tok, ship_id, cap_dir)
	print("PU-15 Godot Bridge Assists checks: %d passed, %d failed" % [_passed, _failed])
	quit(0 if (_failed == 0 and _passed > 0) else 1)
