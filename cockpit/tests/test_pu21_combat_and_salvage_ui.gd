extends SceneTree
## PU-21 · Live Persistent Universe Combat, PDC, LIDAR Ping & Wreck Salvage native Godot UI test (ADR-109).

const PuClient = preload("res://pu_client.gd")

var failures: Array[String] = []


func _initialize() -> void:
	call_deferred("run")


func check(ok: bool, msg: String) -> void:
	if not ok:
		failures.append(msg)


func _key_ev(code: Key, shift_on: bool = false) -> InputEventKey:
	var ev := InputEventKey.new()
	ev.keycode = code
	ev.physical_keycode = code
	ev.pressed = true
	ev.shift_pressed = shift_on
	return ev


class MockPuClient:
	extends Node
	var active: bool = true
	var calls: Array[Dictionary] = []

	func undock_ship() -> bool:
		calls.append({"cmd": "undock"})
		return true

	func dock_ship(_st: String = "", _b: String = "") -> bool:
		calls.append({"cmd": "dock"})
		return true

	func engage_assist(mode: String, target_id: String = "", berth_id: String = "", countdown_s: float = 0.0) -> bool:
		calls.append({"cmd": "assist", "mode": mode, "target_id": target_id, "berth_id": berth_id, "countdown_s": countdown_s})
		return true

	func abort_assist() -> bool:
		calls.append({"cmd": "abort_assist"})
		return true

	func fire_railgun(target_id: String = "", target_subsystem: String = "") -> bool:
		calls.append({"cmd": "fire", "target_id": target_id, "target_subsystem": target_subsystem})
		return true

	func launch_torpedo(target_id: String = "", ordnance_kind: String = "auto") -> bool:
		calls.append({"cmd": "launch_torpedo", "target_id": target_id, "ordnance_kind": ordnance_kind})
		return true

	func launch_countermeasure() -> bool:
		calls.append({"cmd": "launch_countermeasure"})
		return true

	func set_pdc_mode(mode: String) -> bool:
		calls.append({"cmd": "set_pdc_mode", "mode": mode})
		return true

	func trigger_sensor_ping() -> bool:
		calls.append({"cmd": "sensor_ping"})
		return true

	func salvage_wreck(wreck_id: String = "") -> bool:
		calls.append({"cmd": "salvage_wreck", "wreck_id": wreck_id})
		return true


func run() -> void:
	# 1. Verify PuClient.build_bridge_snapshot propagates PU-21 hostile tracks, wrecks, salvos, projectiles & combat fields
	var client := PuClient.new()
	root.add_child(client)
	client.ship_id = "razor_01"
	client.latest_universe = {"epoch": "pu21", "clock": {"tick_index": 240, "sim_time_ns": "4000000000", "rate_num": 1}}
	client.latest_raw_state = {
		"ship_id": "razor_01",
		"hull_id": "corvette_escort",
		"epoch": "pu21",
		"armed": true,
		"seat_owners": {"helm": client.session_id()},
		"orbital_state": {
			"fidelity": "ACTIVE",
			"q_wxyz": [1.0, 0.0, 0.0, 0.0],
			"omega_rad_s": [0.0, 0.0, 0.0],
			"engineering": {"main_fuel_kg": 1800.0, "main_fuel_cap_kg": 2800.0, "rcs_fuel_kg": 120.0, "rcs_fuel_cap_kg": 150.0, "temp_k": 340.0, "hull_integrity": 0.92},
		},
		"bridge_view": {
			"origin_frame_id": "BCI:ceres",
			"frame_revision": 2,
			"selected_target_id": "wreck_fang_01",
			"primary_body": {"body_id": "ceres", "name": "Ceres", "radius_m": 469730.0, "mu": 6.26e10, "rel_position_m": [-700000.0, 0.0, 0.0]},
			"nearby_ships": [
				{
					"ship_id": "fang_dark_01",
					"hull_id": "corvette_escort",
					"range_m": 2400.0,
					"rel_position_m": [2400.0, 0.0, 0.0],
					"rel_velocity_mps": [-12.0, 0.0, 0.0],
					"hostile": true,
					"hull_integrity": 0.65,
					"detection": "LIDAR_PING",
					"visibility": "SENSOR_DETECTED",
				},
			],
			"nearby_wrecks": [
				{
					"wreck_id": "wreck_fang_01",
					"origin_entity_id": "raider_01",
					"hull_id": "corvette_escort",
					"range_m": 82.0,
					"rel_speed_mps": 0.4,
					"rel_position_m": [82.0, 0.0, 0.0],
					"rel_velocity_mps": [0.4, 0.0, 0.0],
					"alloy_kg": 180.0,
					"cargo_kg": 100.0,
					"salvage_ready": true,
				},
			],
			"projectiles": [
				{"id": "pu_slug_1", "kind": "railgun", "owner": "razor_01", "rel_position_m": [600.0, 0.0, 0.0], "rel_velocity_mps": [7500.0, 0.0, 0.0]},
			],
			"salvos": [
				{"id": "pu_torp_1", "kind": "torpedo", "owner": "fang_dark_01", "target_id": "razor_01", "incoming": true, "rel_position_m": [1400.0, 0.0, 0.0], "rel_velocity_mps": [-250.0, 0.0, 0.0]},
			],
			"countermeasures": [
				{"id": "pu_cm_1", "owner": "razor_01", "rel_position_m": [15.0, 22.0, 0.0]},
			],
			"combat": {
				"weapon_mount": "TRACKING_GIMBAL",
				"weapon_gimbal_deg": 12.0,
				"railgun_ammo": 14,
				"railgun_ammo_cap": 18,
				"torpedo_ammo": 3,
				"torpedo_ammo_cap": 4,
				"cm_ammo": 5,
				"pd_ammo": 520,
				"pd_capacitor_mj": 9.5,
				"pd_capacitor_max_mj": 12.0,
				"pdc_mode": "INTERCEPT",
				"pdc_blind_arc": false,
				"ping_active": true,
				"ping_remaining_s": 24.0,
				"boresight_target_id": "fang_dark_01",
				"boresight_err_deg": 1.4,
				"boresight_aligned": true,
				"subsystems": {"reactor": {"status": "NOMINAL", "health": 1.0}},
			},
			"telemetry": {
				"heading_deg": 90.0, "pitch_deg": 0.0, "roll_deg": 0.0,
				"velocity_frame": "TARGET_SHIP",
				"hud_rel_velocity_mps": [0.4, 0.0, 0.0],
				"body_orbit_velocity_mps": [0.0, 290.0, 0.0],
				"speed_mps": 0.4, "range_m": 82.0, "closing_mps": 0.4,
				"altitude_m": 230270.0, "accel_g": 0.0, "delivered": 0.0,
				"nav_guidance": {"brake_state": "STATIONARY"},
			},
		},
	}

	var snap: Dictionary = client.build_flight_snapshot()
	var tracks: Dictionary = snap.get("tracks", {})
	check(tracks.has("fang_dark_01") and bool(tracks["fang_dark_01"].get("hostile", false)), "Hostile PU ship must appear as hostile track")
	check(tracks.has("wreck_fang_01") and str(tracks["wreck_fang_01"].get("kind", "")) == "salvage", "Orbiting PU wreck must appear as salvage track")
	check(bool(tracks["wreck_fang_01"].get("salvage_ready", false)), "Wreck track must carry salvage_ready=true")
	check(int(snap.get("railgun_ammo", -1)) == 14 and int(snap.get("torpedo_ammo", -1)) == 3, "Snapshot must carry railgun & torpedo ammo")
	check(str(snap.get("pdc_mode", "")) == "INTERCEPT", "Snapshot must carry pdc_mode=INTERCEPT")
	check(str(snap.get("sensor_mode", "")) == "ACTIVE_PING" and int(snap.get("sensor_ping_ticks", 0)) > 0, "Snapshot must map active LIDAR ping")
	check((snap.get("projectiles", []) as Array).size() == 1 and (snap.get("salvos", []) as Array).size() == 1, "Snapshot must map active projectiles & salvos")
	client.queue_free()
	await process_frame

	# 2. Verify Helm PU Bridge hotkeys (P, Shift+P, /, G, Y, T) & Instruments HUD layout at 1280x760 & 1920x1080
	var scene = load("res://helm.tscn").instantiate()
	root.add_child(scene)
	scene.set_process(false)
	await process_frame
	if scene._main_menu != null:
		scene._main_menu.visible = false

	var mock_pu := MockPuClient.new()
	scene.add_child(mock_pu)
	scene._pu_client = mock_pu
	scene._pu_context = "BRIDGE"
	scene._focused = true
	scene._buffer.latest = snap

	scene._input(_key_ev(KEY_P, false))
	scene._input(_key_ev(KEY_P, true))
	scene._input(_key_ev(KEY_SLASH, false))
	scene._input(_key_ev(KEY_G, false))
	scene._input(_key_ev(KEY_Y, false))
	scene._input(_key_ev(KEY_T, false))

	var cmds: Array[String] = []
	for c in mock_pu.calls:
		cmds.append(str(c.get("cmd", "")))
	check(cmds == ["fire", "sensor_ping", "launch_torpedo", "launch_countermeasure", "set_pdc_mode", "salvage_wreck"],
		"PU Bridge combat/salvage hotkeys mismatch: %s" % str(cmds))
	check(str(mock_pu.calls[4].get("mode", "")) == "STRAFE", "Y hotkey must cycle INTERCEPT -> STRAFE, got %s" % str(mock_pu.calls[4]))
	check(str(mock_pu.calls[5].get("wreck_id", "")) == "wreck_fang_01", "T hotkey must pass selected wreck_id")

	# 3. Verify Instruments renders hostile track, SALVAGE READY [T] wreck cue, and PU footer within viewport bounds
	var hud = scene._view.instruments
	var pose := {"position": Vector3.ZERO, "orientation": Quaternion.IDENTITY, "beacon": Vector3(0, 0, -82), "relative_velocity": Vector3(0, 0, -0.4)}
	var local_st := {
		"online": true, "stale": false, "station": "helm",
		"orientation_inset_rect": Rect2(), "cic_dock_rect": Rect2(),
		"helm_nav_rect": Rect2(), "helm_plot_rect": Rect2(),
		"shakedown_bar_rect": Rect2(), "tactical_drawer_x": -1.0,
		"action": "PILOT INPUT LIVE", "lesson": {}, "lesson_feedback": "",
		"lesson_panel_open": false, "neutral": true, "cut_pending": false,
		"shipos": false, "source": "KEYBOARD", "demand": {"throttle": 0.0},
		"mapping": "Keyboard", "activity": "",
	}
	for vp_i in [Vector2i(1280, 760), Vector2i(1920, 1080)]:
		root.size = vp_i
		await process_frame
		for sc in [1.0, 1.45]:
			scene._main_menu.settings_panel.set_ui_scale(sc)
			await process_frame
			hud.update_flight(pose, snap, local_st)
			await process_frame
			await process_frame
			var cd: Rect2 = hud.hud_rects.get("contact_detail", Rect2())
			var fk: Rect2 = hud.hud_rects.get("footer_keys", Rect2())
			var fi: Rect2 = hud.hud_rects.get("footer_identity", Rect2())
			var tag := "%dx%d@%.2fx" % [vp_i.x, vp_i.y, sc]
			check(cd.has_area(), "Contact detail missing on PU salvage wreck (%s)" % tag)
			check(fk.has_area() and fi.has_area(), "Footer rects missing (%s)" % tag)
			check(fk.end.x <= fi.position.x - 4.0, "PU footer keys overlap footer identity (%s): %s vs %s" % [tag, str(fk), str(fi)])

	scene.queue_free()
	await process_frame

	if failures.is_empty():
		print("PASS test_pu21_combat_and_salvage_ui")
		quit(0)
	else:
		for f in failures:
			printerr("FAIL: ", f)
		quit(1)
