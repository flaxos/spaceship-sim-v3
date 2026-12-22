extends SceneTree
## PU-29 · Native Godot PU Physical Tow Tether, 3D Cable Beam & HUD Cue test (ADR-117).

const PuClient = preload("res://pu_client.gd")

var failures: Array[String] = []


func _initialize() -> void:
	call_deferred("run")


func check(ok: bool, msg: String) -> void:
	if not ok:
		failures.append(msg)


func run() -> void:
	# 1. Verify PuClient.build_flight_snapshot forwards tether_* fields & nearby_wrecks grapple_ready
	var client := PuClient.new()
	root.add_child(client)
	client.ship_id = "hesper_01"
	var my_sess := client.session_id()
	client.latest_universe = {"epoch": "pu29", "clock": {"tick_index": 1100, "sim_time_ns": "20000000000", "rate_num": 1}}
	client.latest_raw_state = {
		"ship_id": "hesper_01",
		"hull_id": "corvette_escort",
		"epoch": "pu29",
		"armed": false,
		"seat_owners": {"helm": my_sess, "engineering": null, "ops": null, "command": null},
		"orbital_state": {
			"fidelity": "ACTIVE",
			"q_wxyz": [1.0, 0.0, 0.0, 0.0],
			"omega_rad_s": [0.0, 0.0, 0.0],
			"engineering": {"main_fuel_kg": 1800.0, "main_fuel_cap_kg": 2800.0, "rcs_fuel_kg": 120.0, "rcs_fuel_cap_kg": 150.0, "temp_k": 340.0, "hull_integrity": 0.98},
		},
		"bridge_view": {
			"origin_frame_id": "BCI:ceres",
			"frame_revision": 11,
			"selected_target_id": "wreck_pu29_01",
			"nearby_wrecks": [
				{
					"wreck_id": "wreck_pu29_01",
					"origin_entity_id": "raider_alpha",
					"hull_id": "corvette_escort",
					"range_m": 62.0,
					"rel_speed_mps": 0.25,
					"rel_position_m": [62.0, 0.0, 0.0],
					"rel_velocity_mps": [0.25, 0.0, 0.0],
					"alloy_kg": 288.0,
					"cargo_kg": 100.0,
					"salvage_ready": true,
					"grapple_ready": true,
				},
			],
			"combat": {
				"hud_bus_online": true,
				"tether": {
					"state": "ATTACHED",
					"target_id": "wreck_pu29_01",
					"target_kind": "wreck",
					"rest_length_m": 60.0,
					"min_rest_m": 44.0,
					"max_rest_m": 180.0,
					"spool_mode": "REEL",
					"tension_n": 3200.0,
					"max_tension_n": 12000.0,
					"peak_tension_n": 3400.0,
					"deliver_ready": true,
					"deliver_station_id": "ceres_low_depot",
					"deliver_distance_m": 140.0,
					"deliver_rel_speed_mps": 0.4,
				},
				"railgun_ammo": 14, "railgun_ammo_cap": 18,
				"torpedo_ammo": 4, "torpedo_ammo_cap": 4,
			},
			"telemetry": {
				"heading_deg": 90.0, "pitch_deg": 0.0, "roll_deg": 0.0,
				"velocity_frame": "BODY_ORBIT", "hud_rel_velocity_mps": [0.0, 290.0, 0.0],
				"body_orbit_velocity_mps": [0.0, 290.0, 0.0], "speed_mps": 290.0, "range_m": 62.0,
				"closing_mps": 0.0, "altitude_m": 230270.0, "accel_g": 0.0, "delivered": 0.0,
				"nav_guidance": {"brake_state": "COAST"},
			},
		},
	}
	var snap: Dictionary = client.build_flight_snapshot()
	check(str(snap.get("tether_state", "")) == "ATTACHED", "PuClient must forward tether_state == ATTACHED")
	check(str(snap.get("tether_target", "")) == "wreck_pu29_01", "PuClient must forward tether_target")
	check(absf(float(snap.get("tether_tension_n", 0.0)) - 3200.0) < 1.0, "PuClient must forward tether_tension_n")
	check(absf(float(snap.get("tether_max_n", 0.0)) - 12000.0) < 1.0, "PuClient must forward tether_max_n")
	check(str(snap.get("tether_spool", "")) == "REEL", "PuClient must forward tether_spool")
	check(bool(snap.get("tether_deliver_ready", false)), "PuClient must forward tether_deliver_ready")
	var trs: Dictionary = snap.get("tracks", {})
	check(trs.has("wreck_pu29_01") and bool((trs["wreck_pu29_01"] as Dictionary).get("grapple_ready", false)), "PuClient must forward grapple_ready on wreck track")
	client.queue_free()
	await process_frame

	# 2. Load live Helm scene in PU mode -> verify 3D FlightView renders physical _tether_beam + ACK toast + send_tether!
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

	var pose: Dictionary = scene._buffer.display_pose(Time.get_ticks_usec())
	scene._view.show_flight(pose, snap, {
		"online": true,
		"stale": false,
		"station": "helm",
		"action": "",
		"lesson": {},
		"lesson_feedback": "",
		"lesson_panel_open": false,
		"neutral": true,
		"cut_pending": false,
		"shipos": false,
		"source": "KEYBOARD",
		"demand": {},
		"mapping": "",
		"activity": {},
	})
	check(scene._view._tether_beam != null and scene._view._tether_beam.visible, "FlightView must render 3D _tether_beam when PU tether_state == ATTACHED")

	# Verify Instruments draws PU tether contact card without errors
	scene._view.instruments.selected_target_id = "wreck_pu29_01"
	scene._view.instruments.queue_redraw()
	await process_frame

	# Verify Helm PU command ACK handler handles tether cleanly
	scene._on_pu_command_ack("tether", {"status": "accepted", "reason": "tether_attached"})
	scene._on_pu_command_ack("tether", {"status": "accepted", "reason": "wreck_delivered_to_station"})

	scene.queue_free()
	await process_frame

	if failures.is_empty():
		print("PASS test_pu29_tow_tether_ui")
		quit(0)
	else:
		for f in failures:
			printerr("FAIL: ", f)
		quit(1)
