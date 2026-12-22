extends SceneTree
## PU-24 · Native Godot PU ShipOS Backup Terminal (~), HUD-Out Recovery & Synced Crew Chat UI test (ADR-112).

const PuClient = preload("res://pu_client.gd")

var failures: Array[String] = []


func _initialize() -> void:
	call_deferred("run")


func check(ok: bool, msg: String) -> void:
	if not ok:
		failures.append(msg)


func run() -> void:
	# 1. Verify PuClient.build_flight_snapshot maps hud_bus_online=false and bridge_view.chat -> chat_log
	var client := PuClient.new()
	root.add_child(client)
	client.ship_id = "hesper_01"
	var my_sess := client.session_id()
	client.latest_universe = {"epoch": "pu24", "clock": {"tick_index": 500, "sim_time_ns": "8000000000", "rate_num": 1}}
	client.latest_raw_state = {
		"ship_id": "hesper_01",
		"hull_id": "corvette_escort",
		"epoch": "pu24",
		"armed": false,
		"seat_owners": {"helm": my_sess},
		"orbital_state": {
			"fidelity": "ACTIVE",
			"q_wxyz": [1.0, 0.0, 0.0, 0.0],
			"omega_rad_s": [0.0, 0.0, 0.0],
			"engineering": {"main_fuel_kg": 1800.0, "main_fuel_cap_kg": 2800.0, "rcs_fuel_kg": 120.0, "rcs_fuel_cap_kg": 150.0, "temp_k": 340.0, "hull_integrity": 0.95},
		},
		"bridge_view": {
			"origin_frame_id": "BCI:ceres",
			"frame_revision": 5,
			"combat": {
				"hud_bus_online": false,
				"railgun_ammo": 14, "railgun_ammo_cap": 18,
				"torpedo_ammo": 4, "torpedo_ammo_cap": 4,
			},
			"chat": [
				{"id": 7, "sender": "acc_eng", "seat": "engineering", "text": "HUD breaker tripped, use ShipOS!"},
			],
			"telemetry": {
				"heading_deg": 90.0, "pitch_deg": 0.0, "roll_deg": 0.0,
				"velocity_frame": "BODY_ORBIT", "hud_rel_velocity_mps": [0.0, 290.0, 0.0],
				"body_orbit_velocity_mps": [0.0, 290.0, 0.0], "speed_mps": 290.0, "range_m": 2000.0,
				"closing_mps": 0.0, "altitude_m": 230270.0, "accel_g": 0.0, "delivered": 0.0,
				"nav_guidance": {"brake_state": "COAST"},
			},
		},
	}
	var snap: Dictionary = client.build_flight_snapshot()
	check(not bool(snap.get("hud_bus_online", true)), "PuClient must forward hud_bus_online=false during PU HUD blackout")
	var clog: Array = snap.get("chat_log", [])
	check(clog.size() == 1 and str((clog[0] as Dictionary).get("text", "")).contains("ShipOS"), "PuClient must forward bridge_view.chat -> chat_log")
	client.queue_free()
	await process_frame

	# 2. Load live Helm scene in PU mode with HUD bus tripped -> ~ opens ShipOS & syncs crew chat!
	root.size = Vector2i(1280, 760)
	var scene = load("res://helm.tscn").instantiate()
	root.add_child(scene)
	scene.set_process(false)
	await process_frame
	if scene._main_menu != null:
		scene._main_menu.visible = false
	scene._pu_client.active = true
	scene._pu_client.ship_id = "hesper_01"
	scene._on_pu_flight_snapshot(snap)
	scene._sync_cic_panels()

	# Verify CIC dock exposes ENG, OPS, and SOS buttons in PU mode
	check(scene._dock_btns.has("eng") and scene._dock_btns["eng"].visible, "PU CIC dock must show ENG button")
	check(scene._dock_btns.has("ops") and scene._dock_btns["ops"].visible, "PU CIC dock must show OPS button")
	check(scene._dock_btns.has("shipos") and scene._dock_btns["shipos"].visible, "PU CIC dock must show SOS ShipOS button")

	# Pressing ~ (KEY_QUOTELEFT) must open ShipOSPanel in PU mode even while HUD bus is offline!
	var ev_tilde := InputEventKey.new()
	ev_tilde.keycode = KEY_QUOTELEFT
	ev_tilde.pressed = true
	scene._input(ev_tilde)
	check(scene._shipos.visible, "~ key must open ShipOSPanel in PU mode")

	# Synced PU crew chat & ShipOS command ACK lines render inside ShipOSPanel._log
	scene._shipos.update_state(snap)
	check(scene._shipos._log.get_parsed_text().contains("HUD breaker tripped"), "ShipOSPanel must render synced PU crew chat: %s" % scene._shipos._log.get_parsed_text())
	scene._on_pu_command_ack("shipos", {"status": "accepted", "reason": "hud_bus_restored", "lines": ["OK (engineering): hud_bus_restored"]})
	check(scene._shipos._log.get_parsed_text().contains("hud_bus_restored"), "PU ShipOS ACK must append output lines to ShipOSPanel._log")

	# Clicking ENG & OPS dock buttons in PU mode toggles EngineeringPanel & OpsPanel cleanly
	scene._handle_dock_action("eng")
	check(scene._engineering.visible, "PU CIC dock ENG button must toggle EngineeringPanel")
	scene._handle_dock_action("ops")
	check(scene._ops.visible, "PU CIC dock OPS button must toggle OpsPanel")

	scene.queue_free()
	await process_frame

	if failures.is_empty():
		print("PASS test_pu24_shipos_and_hud_blackout_ui")
		quit(0)
	else:
		for f in failures:
			printerr("FAIL: ", f)
		quit(1)
