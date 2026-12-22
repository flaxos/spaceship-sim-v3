extends SceneTree
## PU-14 Live 3D Persistent Universe Bridge, Manual 3D Helm & 3-Context Shell Verification Suite.
## 1. Standalone 1920x1080 @ 1.0x and 1280x760 @ 1.45x verification of 3-context switching
##    (ORBITAL / SOL <-> 3D BRIDGE <-> TACTICAL 3D), server-subtracted FlightView rendering,
##    DockingScope visibility, frame-rebase interpolation reset, and clean teardown.
## 2. Live WebSocket + REST end-to-end manual 3D flight against a running Sol persistent server
##    when PU_TEST_URL + PU_TEST_TOKEN are set (plus optional Vulkan screenshot captures when
##    PU_CAPTURE_DIR is set on a real display).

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


func _wait_for(pred: Callable, timeout_s: float = 12.0) -> bool:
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


func _make_raw_pu_state(rev: int, frame_rev: int, docked: bool, armed: bool, holder: String, berth_rel_x: float) -> Dictionary:
	return {
		"epoch": "pu14_test_epoch",
		"lifecycle": "RUNNING",
		"entity_revision": rev,
		"universe_revision": rev,
		"ship_id": "hesper_01",
		"hull_id": "lab_courier",
		"frame": {"id": "BCI:ceres", "revision": frame_rev},
		"clock": {"sim_time_ns": str(rev * 100_000_000), "tick_index": rev * 6, "rate": {"num": 1, "den": 1}, "paused": false},
		"q_wxyz": [0.0, 0.0, 0.0, 1.0],  # Pointing -X directly toward Ceres!
		"omega_body_rad_s": [0.0, 0.0, 0.0],
		"armed": armed,
		"seat_owners": {"helm": holder if not holder.is_empty() else null},
		"requested": 0.2 if armed else 0.0,
		"available": 1.0,
		"delivered": 0.2 if armed else 0.0,
		"main_fuel_kg": 612.5,
		"rcs_fuel_kg": 119.2,
		"drive_temp_k": 340.0,
		"orbital_state": {
			"frame_id": "BCI:ceres",
			"fidelity": "DOCKED" if docked else ("POWERED" if armed else "ACTIVE"),
			"position_m": [700080.0, 0.0, 0.0],
			"velocity_mps": [0.0, 299.1, 0.0],
			"q_wxyz": [0.0, 0.0, 0.0, 1.0],
			"docked_station_id": "ceres_low_depot" if docked else null,
			"docked_berth_id": "berth_alpha" if docked else null,
			"engineering": {
				"main_fuel_kg": 612.5,
				"main_fuel_cap_kg": 1200.0,
				"rcs_fuel_kg": 119.2,
				"rcs_fuel_cap_kg": 150.0,
				"temp_k": 340.0,
				"o2_kg": 80.0,
				"hull_integrity": 1.0,
			},
		},
		"bridge_view": {
			"origin_frame_id": "BCI:ceres",
			"frame_revision": frame_rev,
			"primary_body": {
				"body_id": "ceres",
				"name": "Ceres",
				"radius_m": 473000.0,
				"mu": 6.26284e10,
				"rel_position_m": [-700080.0, 0.0, 0.0],
				"distance_m": 700080.0,
			},
			"reference_station": {
				"station_id": "ceres_low_depot",
				"name": "Ceres Low Depot",
				"berth_id": "berth_alpha",
				"range_m": absf(berth_rel_x) + 80.0,
				"station_rel_position_m": [berth_rel_x - 80.0, 0.0, 0.0],
				"station_rel_velocity_mps": [0.0, 0.0, 0.0],
				"berth_rel_position_m": [berth_rel_x, 0.0, 0.0],
				"berth_rel_velocity_mps": [-0.15 if not docked else 0.0, 0.0, 0.0],
				"berth_forward_world": [1.0, 0.0, 0.0],
				"berth_up_world": [0.0, 0.0, 1.0],
				"dock_state": "HARD_LATCH" if docked else "CORRIDOR",
				"dock_metrics": {
					"range_m": absf(berth_rel_x),
					"axial_m": absf(berth_rel_x),
					"lateral_m": 0.2,
					"angle_deg": 1.5,
					"roll_deg": 2.0,
					"closing_mps": 0.15 if not docked else 0.0,
					"lateral_mps": 0.02,
					"corridor_ok": not docked and absf(berth_rel_x) <= 25.0,
				},
			},
			"local_stations": [
				{
					"station_id": "ceres_high_depot",
					"name": "Ceres High Depot",
					"berth_id": "berth_alpha",
					"range_m": 2300000.0,
					"rel_position_m": [1800000.0, 1400000.0, 0.0],
					"rel_velocity_mps": [-120.0, 80.0, 0.0],
					"forward_world": [1.0, 0.0, 0.0],
					"up_world": [0.0, 0.0, 1.0],
				},
			],
			"nearby_ships": [
				{
					"ship_id": "wingman_01",
					"hull_id": "kestrel_recon",
					"fidelity": "ACTIVE",
					"range_m": 320.0,
					"rel_position_m": [280.0, 150.0, 20.0],
					"rel_velocity_mps": [0.0, 0.0, 0.0],
					"forward_world": [1.0, 0.0, 0.0],
					"up_world": [0.0, 0.0, 1.0],
				},
			],
			"telemetry": {
				"heading_deg": 180.0,
				"pitch_deg": 0.0,
				"roll_deg": 0.0,
				"speed_mps": 0.15 if not docked else 0.0,
				"orbital_speed_mps": 299.1,
				"range_m": absf(berth_rel_x),
				"closing_mps": 0.15 if not docked else 0.0,
				"altitude_m": 227080.0,
				"accel_g": 0.04 if armed else 0.0,
				"rcs_delivered_n": [250.0, 0.0, 0.0] if armed else [0.0, 0.0, 0.0],
				"main_fuel_cap_kg": 1200.0,
				"rcs_fuel_cap_kg": 150.0,
				"o2_kg": 80.0,
				"hull_integrity": 1.0,
				"nav_guidance": {
					"target_id": "ceres_low_depot",
					"range_m": absf(berth_rel_x),
					"rel_speed_mps": 0.15 if not docked else 0.0,
					"closing_mps": 0.15 if not docked else 0.0,
					"stop_distance_m": 1.2,
					"brake_time_s": 0.5,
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

		# Enter persistent mode cleanly (offline synthetic state injection)
		helm._pu_client.active = true
		helm._pu_client.account_token = "acc_captain.synthetic"
		helm._pu_client.ship_id = "hesper_01"
		helm._pu_client._auth_blocked = false
		helm._pu_client.latest_universe = {
			"universe_id": "ceres_persistent_01",
			"principal": {"account_id": "acc_captain", "display_name": "Captain", "role": "MEMBER"},
		}
		helm._pu_client._last_telemetry_us = Time.get_ticks_usec()
		helm._main_menu.visible = false
		helm._cic_holotable.visible = true
		helm._cic_holotable.set_persistent_mode(true)
		helm._cic_holotable.set_ui_scale(float(cfg["scale"]))
		helm._pu_context = "ORBITAL"
		await process_frame

		_check(
			helm._cic_holotable._bridge_btn != null and helm._cic_holotable._bridge_btn.visible,
			"Persistent top ribbon exposes 3D BRIDGE [F1] switcher (%dx%d)" % [int(cfg["w"]), int(cfg["h"])]
		)
		_check(
			helm._cic_holotable._orbital_toggle_btn != null and helm._cic_holotable._orbital_toggle_btn.visible,
			"Persistent top ribbon exposes TACTICAL 3D / ORBITAL toggle (%dx%d)" % [int(cfg["w"]), int(cfg["h"])]
		)
		_check(
			helm._cic_holotable.orbital_panel._fly_bridge_btn != null and helm._cic_holotable.orbital_panel._fly_bridge_btn.visible,
			"OrbitalTransferPanel exposes FLY 3D BRIDGE [F1] button (%dx%d)" % [int(cfg["w"]), int(cfg["h"])]
		)

		# Inject server-subtracted bridge_view snapshot and switch to 3D BRIDGE
		var sess: String = helm._pu_client.session_id()
		helm._pu_client.latest_raw_state = _make_raw_pu_state(10, 0, false, true, sess, -18.0)
		helm._pu_client._last_telemetry_us = Time.get_ticks_usec()
		var fsnap: Dictionary = helm._pu_client.build_flight_snapshot()
		helm._on_pu_flight_snapshot(fsnap)
		helm.set_pu_context("BRIDGE")
		await process_frame
		await process_frame

		_check(
			helm._pu_context == "BRIDGE" and not helm._cic_holotable.visible and helm._view.visible and not helm._view._cic_obscured,
			"BRIDGE context reveals live 3D FlightView cockpit & hides full-screen CIC (%dx%d)" % [int(cfg["w"]), int(cfg["h"])]
		)
		_check(
			fsnap.get("position_m", [1.0, 0.0, 0.0]) == [0.0, 0.0, 0.0] and fsnap.get("gravity_sources", []).size() == 1,
			"Flight snapshot uses server-subtracted [0,0,0] render origin with Ceres gravity source (%dx%d)" % [int(cfg["w"]), int(cfg["h"])]
		)
		_check(
			helm._view._gravity_nodes.size() > 0 and helm._view._gravity_nodes[0].root.visible,
			"FlightView renders live Ceres planetoid from server-subtracted bridge_view (%dx%d)" % [int(cfg["w"]), int(cfg["h"])]
		)
		_check(
			helm._view._berth != null and helm._view._berth.visible,
			"FlightView renders moving Ceres Low Depot docking collar from bridge_view (%dx%d)" % [int(cfg["w"]), int(cfg["h"])]
		)
		_check(
			helm._dock_scope != null and helm._dock_scope.visible,
			"DockingScope activates on PU 3D bridge when inside station proximity (%dx%d)" % [int(cfg["w"]), int(cfg["h"])]
		)
		_check(
			helm._cic_dock != null and helm._cic_dock.visible and (helm._dock_btns["cic"] as Button).text == "ORB [M]" and (helm._dock_btns["shipos"] as Button).visible and (helm._dock_btns["lobby"] as Button).visible and not (helm._dock_btns["tac"] as Button).visible,
			"PU 3D bridge dock bar shows ORB [M] / CIC / SOS / LBY and hides legacy-only TAC button (%dx%d)" % [int(cfg["w"]), int(cfg["h"])]
		)

		# Verify continuous frames accumulate & frame_revision rebase clears SnapshotBuffer interpolation cleanly
		helm._pu_client.latest_raw_state = _make_raw_pu_state(11, 0, false, true, sess, -17.5)
		helm._on_pu_flight_snapshot(helm._pu_client.build_flight_snapshot())
		helm._pu_client.latest_raw_state = _make_raw_pu_state(12, 0, false, true, sess, -17.2)
		helm._on_pu_flight_snapshot(helm._pu_client.build_flight_snapshot())
		_check(helm._buffer._poses.size() >= 2, "Continuous frames accumulate interpolation buffer (%dx%d)" % [int(cfg["w"]), int(cfg["h"])])
		helm._pu_client.latest_raw_state = _make_raw_pu_state(13, 1, false, true, sess, -17.0)
		helm._on_pu_flight_snapshot(helm._pu_client.build_flight_snapshot())
		_check(helm._buffer._poses.size() == 1, "Frame-revision rebase resets SnapshotBuffer interpolation cleanly (%dx%d)" % [int(cfg["w"]), int(cfg["h"])])

		# Switch BRIDGE -> TACTICAL 3D CIC in persistent mode
		helm.set_pu_context("TACTICAL")
		await process_frame
		await process_frame
		_check(
			helm._pu_context == "TACTICAL" and helm._cic_holotable.visible and helm._cic_holotable._tactical_body.visible and not helm._cic_holotable.orbital_panel.visible,
			"TACTICAL context opens live 3D CIC tactical scene in persistent mode (%dx%d)" % [int(cfg["w"]), int(cfg["h"])]
		)
		_check(
			helm._cic_holotable._title_lbl.text == "PERSISTENT CIC 3D",
			"TACTICAL context updates top ribbon title to PERSISTENT CIC 3D (%dx%d)" % [int(cfg["w"]), int(cfg["h"])]
		)

		# Switch TACTICAL -> ORBITAL -> exit to Main Menu cleanly
		helm.set_pu_context("ORBITAL")
		await process_frame
		_check(
			helm._pu_context == "ORBITAL" and helm._cic_holotable.orbital_panel.visible and not helm._cic_holotable._tactical_body.visible,
			"ORBITAL context returns to OrbitalTransferPanel cleanly (%dx%d)" % [int(cfg["w"]), int(cfg["h"])]
		)
		helm._exit_persistent_to_menu()
		await process_frame
		_check(
			helm._main_menu.visible and not helm._cic_holotable.visible and not helm._dock_scope.visible and (helm._dock_btns["cic"] as Button).text == "NAV",
			"Exiting PU restores Main Menu and resets legacy dock button labels cleanly (%dx%d)" % [int(cfg["w"]), int(cfg["h"])]
		)

		helm.queue_free()
		await process_frame


func _send_key(helm: Node, code: Key, pressed: bool) -> void:
	var ev := InputEventKey.new()
	ev.keycode = code
	ev.physical_keycode = code
	ev.pressed = pressed
	ev.echo = false
	helm._input(ev)


func _run_live_bridge_e2e(url: String, token: String, ship_id: String, cap_dir: String) -> void:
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
			and helm._pu_client.catalogue_loaded \
			and not helm._pu_client.latest_raw_state.is_empty() \
			and helm._pu_client.latest_raw_state.has("bridge_view") \
			and not helm._buffer.latest.is_empty()
	, 20.0)
	_check(ws_ready, "Live Godot PuClient connected to /ws/v2/stream, paged catalogue, and received bridge_view")
	if not ws_ready:
		var c: Node = helm._pu_client
		print("PU14_DIAG ws_sub=%s ws_stage=%d poll_stage=%d poll_inf=%s cat_loaded=%s cat_loading=%s raw=%d buf=%d auth_err=%s" % [
			str(c.is_ws_subscribed()), int(c._ws_stage), int(c._poll_stage), str(c._poll_in_flight),
			str(c.catalogue_loaded), str(c._cat_loading), c.latest_raw_state.size(), helm._buffer.latest.size(), str(c.auth_error_message),
		])
		helm._exit_persistent_to_menu()
		helm.queue_free()
		return

	# Capture Orbital / Sol Astrogation view first (with full catalogue loaded & proper PU header!)
	await _capture_if_enabled(cap_dir, "pu14_orbital_sol_1080p.png")

	# 1. Switch into live 3D BRIDGE context (docked at Ceres Low Depot)
	helm.set_pu_context("BRIDGE")
	await process_frame
	await process_frame
	_check(
		helm._pu_context == "BRIDGE" and helm._view.visible and not helm._view._cic_obscured,
		"Live PU session switched cleanly into 3D Bridge FlightView"
	)
	_check(
		helm._view._gravity_nodes.size() > 0 and helm._view._gravity_nodes[0].root.visible,
		"Live 3D Bridge displays Ceres dwarf planet from authoritative server bridge_view"
	)
	await _capture_if_enabled(cap_dir, "pu14_bridge_docked_ceres_1080p.png")

	# 2. Claim Helm -> verify clock auto-downgrades 4x -> 1x!
	helm._pu_client.claim_helm()
	var claimed := await _wait_for(func() -> bool:
		var clk: Dictionary = helm._pu_client.latest_raw_state.get("clock", {})
		var rate_d: Dictionary = clk.get("rate", {}) if clk.get("rate") is Dictionary else {}
		return helm._pu_client.is_helm_holder() and int(rate_d.get("num", 1)) == 1
	, 8.0)
	_check(claimed, "Live WS claim_helm() claimed helm seat and auto-downgraded shared clock to 1x")

	# 3. Undock from moving Ceres Low Depot via real [U] hotkey!
	var rcs_before := float(helm._buffer.latest.get("rcs_fuel_kg", 0.0))
	_send_key(helm, KEY_U, true)
	_send_key(helm, KEY_U, false)
	var undocked := await _wait_for(func() -> bool:
		return str(helm._buffer.latest.get("dock_state", "HARD_LATCH")) != "HARD_LATCH" \
			and str(helm._buffer.latest.get("pu_fidelity", "DOCKED")) != "DOCKED"
	, 8.0)
	_check(undocked, "Live WS [U] undock detached ship cleanly from rotating Ceres Low Depot collar")

	# 4. Arm Helm via [Enter] & fly manually using real [W] + [Left] keyboard controls through PilotInput!
	helm._pu_client.arm_helm()
	var armed := await _wait_for(func() -> bool: return helm._pu_client.is_armed(), 8.0)
	_check(armed, "Live WS arm_helm() armed manual flight control in authoritative Python")

	var start_hdg := float(helm._buffer.latest.get("heading_deg", 0.0))
	var start_rng := float(helm._buffer.latest.get("range_m", 0.0))
	_send_key(helm, KEY_W, true)
	_send_key(helm, KEY_LEFT, true)
	var drive_deadline := Time.get_ticks_msec() + 1200
	while Time.get_ticks_msec() < drive_deadline:
		await process_frame
	_send_key(helm, KEY_W, false)
	_send_key(helm, KEY_LEFT, false)

	# Wait briefly for WS delta reflecting motion & propellant debit
	var moved := await _wait_for(func() -> bool:
		var rng_now := float(helm._buffer.latest.get("range_m", 0.0))
		var rcs_now := float(helm._buffer.latest.get("rcs_fuel_kg", rcs_before))
		var hdg_now := float(helm._buffer.latest.get("heading_deg", start_hdg))
		var dh := absf(wrapf(hdg_now - start_hdg, -180.0, 180.0))
		return rng_now > start_rng + 0.15 and rcs_now < rcs_before and dh > 2.0
	, 6.0)
	_check(
		moved,
		"Real keyboard [W]+[Left] 3D Helm input physically moved ship away from depot (rng %.2f->%.2f m, rcs %.3f->%.3f kg, hdg %.1f->%.1f deg)" % [
			start_rng, float(helm._buffer.latest.get("range_m", 0.0)),
			rcs_before, float(helm._buffer.latest.get("rcs_fuel_kg", rcs_before)),
			start_hdg, float(helm._buffer.latest.get("heading_deg", start_hdg)),
		]
	)
	# Switch to exterior orbit camera briefly to capture 1:1 PBR ship + 640 m depot + Ceres in real flight!
	helm._view.camera_mode = "ORBIT_EXTERIOR"
	await _capture_if_enabled(cap_dir, "pu14_bridge_undocked_manual_1080p.png")
	helm._view.camera_mode = "HELM_COCKPIT"

	# 5. Urgent Space / Hard Cut via real [Space] key latches thrust immediately
	_send_key(helm, KEY_SPACE, true)
	_send_key(helm, KEY_SPACE, false)
	var cut_ok := await _wait_for(func() -> bool:
		return not helm._pu_client.is_armed() and float(helm._buffer.latest.get("delivered", 1.0)) <= 0.001
	, 6.0)
	_check(cut_ok, "Live WS [Space] hard_cut() immediately disarmed manual flight and zeroed thrust")

	# 6. Switch live into 3D Tactical CIC in persistent mode
	helm.set_pu_context("TACTICAL")
	await process_frame
	await process_frame
	_check(
		helm._pu_context == "TACTICAL" and helm._cic_holotable.visible and helm._cic_holotable._tactical_body.visible,
		"Live PU session switched from 3D Bridge into 3D Tactical CIC cleanly"
	)
	await _capture_if_enabled(cap_dir, "pu14_tactical_cic_3d_1080p.png")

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
		await _run_live_bridge_e2e(live_url, live_tok, ship_id, cap_dir)
	print("PU-14 Godot 3D Bridge checks: %d passed, %d failed" % [_passed, _failed])
	quit(0 if (_failed == 0 and _passed > 0) else 1)
