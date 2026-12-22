extends SceneTree
## PU-27 · Native Godot PU Launchable Recon Sensor Probes & 3D CIC Ops Deck UI test (ADR-115).

const PuClient = preload("res://pu_client.gd")

var failures: Array[String] = []


func _initialize() -> void:
	call_deferred("run")


func check(ok: bool, msg: String) -> void:
	if not ok:
		failures.append(msg)


func run() -> void:
	# 1. Verify PuClient.build_flight_snapshot forwards probe_ammo, probe_ammo_cap & relative probes[]
	var client := PuClient.new()
	root.add_child(client)
	client.ship_id = "hesper_01"
	var my_sess := client.session_id()
	client.latest_universe = {"epoch": "pu27", "clock": {"tick_index": 800, "sim_time_ns": "14000000000", "rate_num": 1}}
	client.latest_raw_state = {
		"ship_id": "hesper_01",
		"hull_id": "corvette_escort",
		"epoch": "pu27",
		"armed": false,
		"seat_owners": {"helm": my_sess, "engineering": null, "ops": my_sess, "command": null},
		"orbital_state": {
			"fidelity": "ACTIVE",
			"q_wxyz": [1.0, 0.0, 0.0, 0.0],
			"omega_rad_s": [0.0, 0.0, 0.0],
			"engineering": {"main_fuel_kg": 1800.0, "main_fuel_cap_kg": 2800.0, "rcs_fuel_kg": 120.0, "rcs_fuel_cap_kg": 150.0, "temp_k": 340.0, "hull_integrity": 0.95},
		},
		"bridge_view": {
			"origin_frame_id": "BCI:ceres",
			"frame_revision": 8,
			"probes": [
				{
					"id": "pu_prb_1",
					"label": "PRB-1",
					"owner_ship": "hesper_01",
					"rel_position_m": [4200.0, 1500.0, 200.0],
					"rel_velocity_mps": [140.0, 0.0, 0.0],
					"range_m": 20000.0,
					"pulsing": true,
					"pulse_used": true,
					"battery_pct": 88,
					"ttl_s": 264.0,
				},
			],
			"combat": {
				"hud_bus_online": true,
				"probe_ammo": 3,
				"probe_ammo_cap": 4,
				"railgun_ammo": 14, "railgun_ammo_cap": 18,
				"torpedo_ammo": 4, "torpedo_ammo_cap": 4,
			},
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
	check(int(snap.get("probe_ammo", -1)) == 3, "PuClient must forward probe_ammo=3")
	check(int(snap.get("probe_ammo_cap", -1)) == 4, "PuClient must forward probe_ammo_cap=4")
	var prbs: Array = snap.get("probes", [])
	check(prbs.size() == 1 and bool((prbs[0] as Dictionary).get("pulsing", false)), "PuClient must forward active PU probes[]")
	client.queue_free()
	await process_frame

	# 2. Load live Helm scene & 3D CIC Holotable in PU mode -> verify CicTacticalScene3D renders PU probe!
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
	scene._cic_holotable.set_persistent_mode(true)
	scene._cic_holotable.set_orbital_view_enabled(false)
	scene._cic_holotable.visible = true
	scene._cic_holotable.update_state(snap)
	var cic = scene._cic_holotable.holotable
	check(cic != null, "CicHolotableOverlay.holotable must exist")
	if cic != null and cic.has_method("update_plot"):
		cic.update_plot(snap, "")
		check(cic.probe_render_count == 1, "CicTacticalScene3D must render live PU Recon Probe (got %d)" % cic.probe_render_count)

	# Emitting ops_action_requested in PU mode must route cleanly through PuClient without error!
	scene._cic_holotable.ops_action_requested.emit("launch_probe", {"dir_world": [1.0, 0.0, 0.0]})
	scene._cic_holotable.ops_action_requested.emit("pulse_probe", {})

	scene.queue_free()
	await process_frame

	if failures.is_empty():
		print("PASS test_pu27_recon_probes_and_cic_ui")
		quit(0)
	else:
		for f in failures:
			printerr("FAIL: ", f)
		quit(1)
