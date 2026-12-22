extends SceneTree
## PU-26 · Native Godot PU Ship-to-Ship Underway Resupply Umbilical UI & HUD cue test (ADR-114).

const PuClient = preload("res://pu_client.gd")

var failures: Array[String] = []


func _initialize() -> void:
	call_deferred("run")


func check(ok: bool, msg: String) -> void:
	if not ok:
		failures.append(msg)


func run() -> void:
	# 1. Verify PuClient.build_flight_snapshot forwards transfer_manifold & nearby ship umbilical_ready
	var client := PuClient.new()
	root.add_child(client)
	client.ship_id = "hesper_01"
	var my_sess := client.session_id()
	client.latest_universe = {"epoch": "pu26", "clock": {"tick_index": 700, "sim_time_ns": "12000000000", "rate_num": 1}}
	client.latest_raw_state = {
		"ship_id": "hesper_01",
		"hull_id": "corvette_escort",
		"epoch": "pu26",
		"armed": false,
		"seat_owners": {"helm": my_sess, "engineering": my_sess, "ops": null, "command": null},
		"orbital_state": {
			"fidelity": "ACTIVE",
			"q_wxyz": [1.0, 0.0, 0.0, 0.0],
			"omega_rad_s": [0.0, 0.0, 0.0],
			"engineering": {"main_fuel_kg": 1800.0, "main_fuel_cap_kg": 2800.0, "rcs_fuel_kg": 120.0, "rcs_fuel_cap_kg": 150.0, "temp_k": 340.0, "hull_integrity": 0.95},
		},
		"bridge_view": {
			"origin_frame_id": "BCI:ceres",
			"frame_revision": 7,
			"selected_target_id": "meridian_02",
			"nearby_ships": [
				{
					"ship_id": "meridian_02",
					"hull_id": "corvette_escort",
					"fidelity": "ACTIVE",
					"range_m": 78.5,
					"rel_position_m": [78.5, 0.0, 0.0],
					"rel_velocity_mps": [0.3, 0.0, 0.0],
					"forward_world": [1.0, 0.0, 0.0],
					"up_world": [0.0, 0.0, 1.0],
					"occluded": false,
					"visibility": "CLEAR",
					"umbilical_ready": true,
				},
			],
			"combat": {
				"hud_bus_online": true,
				"transfer_manifold": {"connected_ship": "meridian_02", "distance_m": 78.5, "rel_speed_mps": 0.3},
				"railgun_ammo": 14, "railgun_ammo_cap": 18,
				"torpedo_ammo": 4, "torpedo_ammo_cap": 4,
			},
			"telemetry": {
				"heading_deg": 90.0, "pitch_deg": 0.0, "roll_deg": 0.0,
				"velocity_frame": "TARGET_SHIP", "hud_rel_velocity_mps": [0.3, 0.0, 0.0],
				"body_orbit_velocity_mps": [0.0, 290.0, 0.0], "speed_mps": 0.3, "range_m": 78.5,
				"closing_mps": -0.3, "altitude_m": 230270.0, "accel_g": 0.0, "delivered": 0.0,
				"nav_guidance": {"brake_state": "COAST"},
			},
		},
	}
	var snap: Dictionary = client.build_flight_snapshot()
	var tm: Dictionary = snap.get("transfer_manifold", {})
	check(str(tm.get("connected_ship", "")) == "meridian_02", "PuClient must forward transfer_manifold.connected_ship")
	var trs: Dictionary = snap.get("tracks", {})
	check(trs.has("meridian_02") and bool((trs["meridian_02"] as Dictionary).get("umbilical_ready", false)), "PuClient must forward umbilical_ready on nearby friendly ship track")
	client.queue_free()
	await process_frame

	# 2. Load live Helm scene in PU mode -> F6 EngineeringPanel reveals built-in umbilical bar & partner!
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
	scene._engineering.visible = true
	scene._engineering.update_state(snap)

	check(scene._engineering._umb_lbl.visible, "EngineeringPanel must reveal _umb_lbl when PU transfer_manifold is connected")
	check(scene._engineering._umb_row.visible, "EngineeringPanel must reveal _umb_row transfer buttons in PU mode")
	check(scene._engineering._umb_lbl.text.contains("MERIDIAN_02"), "EngineeringPanel umbilical label must name partner: %s" % scene._engineering._umb_lbl.text)
	check(scene._engineering._umb_partner == "meridian_02", "EngineeringPanel _umb_partner must be meridian_02")

	# Verify ACK toast handler runs cleanly for resupply_ship
	scene._on_pu_command_ack("resupply_ship", {"status": "accepted", "transferred": 100.0, "unit": "kg", "target_ship_id": "meridian_02"})

	scene.queue_free()
	await process_frame

	if failures.is_empty():
		print("PASS test_pu26_umbilical_resupply_ui")
		quit(0)
	else:
		for f in failures:
			printerr("FAIL: ", f)
		quit(1)
