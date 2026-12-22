extends SceneTree
## PU-22 · Live 3D PU Combat VFX/CIC Rendering, Spatial Audio & Rearm/Repair UI test (ADR-110).

const PuClient = preload("res://pu_client.gd")
const CicScene3D = preload("res://cic_tactical_scene_3d.gd")

var failures: Array[String] = []


func _initialize() -> void:
	call_deferred("run")


func check(ok: bool, msg: String) -> void:
	if not ok:
		failures.append(msg)


func run() -> void:
	# 1. Build live PU-22 flight snapshot with railgun slug, PDC tracer, incoming + outgoing torpedoes, chaff & FX cues
	var client := PuClient.new()
	root.add_child(client)
	client.ship_id = "razor_01"
	client.latest_universe = {"epoch": "pu22", "clock": {"tick_index": 300, "sim_time_ns": "5000000000", "rate_num": 1}}
	client.latest_raw_state = {
		"ship_id": "razor_01",
		"hull_id": "corvette_escort",
		"epoch": "pu22",
		"armed": true,
		"seat_owners": {"helm": client.session_id()},
		"orbital_state": {
			"fidelity": "ACTIVE",
			"q_wxyz": [1.0, 0.0, 0.0, 0.0],
			"omega_rad_s": [0.0, 0.0, 0.0],
			"engineering": {"main_fuel_kg": 1800.0, "main_fuel_cap_kg": 2800.0, "rcs_fuel_kg": 120.0, "rcs_fuel_cap_kg": 150.0, "temp_k": 350.0, "hull_integrity": 0.90},
		},
		"bridge_view": {
			"origin_frame_id": "BCI:ceres",
			"frame_revision": 3,
			"primary_body": {"body_id": "ceres", "name": "Ceres", "radius_m": 469730.0, "mu": 6.26e10, "rel_position_m": [-700000.0, 0.0, 0.0]},
			"nearby_ships": [
				{
					"ship_id": "raider_bty_01",
					"hull_id": "corvette_escort",
					"range_m": 1800.0,
					"rel_position_m": [1800.0, 0.0, 0.0],
					"rel_velocity_mps": [-10.0, 0.0, 0.0],
					"hostile": true,
					"visibility": "SENSOR_DETECTED",
				},
			],
			"projectiles": [
				{"id": "pu_slug_1", "kind": "railgun", "rel_position_m": [420.0, 0.0, 0.0], "dir_world": [1.0, 0.0, 0.0]},
			],
			"pdc_tracers": [
				{"id": "pu_pdc_1", "rel_position_m": [140.0, 12.0, 4.0], "dir_world": [0.98, 0.15, 0.05]},
			],
			"salvos": [
				{"id": "pu_torp_in", "kind": "torpedo", "incoming": true, "tti_s": 4.2, "rel_position_m": [950.0, 0.0, 0.0], "rel_velocity_mps": [-220.0, 0.0, 0.0], "dir_world": [-1.0, 0.0, 0.0]},
				{"id": "pu_torp_out", "kind": "torpedo", "incoming": false, "rel_position_m": [310.0, 20.0, 0.0], "rel_velocity_mps": [260.0, 0.0, 0.0], "dir_world": [1.0, 0.0, 0.0]},
			],
			"countermeasures": [
				{"id": "pu_cm_1", "rel_position_m": [18.0, 26.0, 0.0]},
			],
			"combat_fx_events": [
				{"reason": "pd_intercept", "tick": 299},
				{"reason": "target_neutralized", "tick": 300},
			],
			"combat": {
				"railgun_ammo": 10, "railgun_ammo_cap": 18, "torpedo_ammo": 3, "torpedo_ammo_cap": 4,
				"cm_ammo": 5, "pd_ammo": 40, "pd_capacitor_mj": 9.0, "pd_capacitor_max_mj": 12.0,
				"pdc_mode": "INTERCEPT", "ping_active": true, "ping_remaining_s": 22.0,
			},
			"telemetry": {
				"heading_deg": 90.0, "pitch_deg": 0.0, "roll_deg": 0.0,
				"velocity_frame": "BODY_ORBIT", "hud_rel_velocity_mps": [0.0, 290.0, 0.0],
				"body_orbit_velocity_mps": [0.0, 290.0, 0.0], "speed_mps": 290.0, "range_m": 1800.0,
				"closing_mps": 10.0, "altitude_m": 230270.0, "accel_g": 0.0, "delivered": 0.0,
				"nav_guidance": {"brake_state": "COAST"},
			},
		},
	}

	var snap: Dictionary = client.build_flight_snapshot()
	var projs: Array = snap.get("projectiles", [])
	var pkinds: Array = snap.get("projectile_kinds", [])
	var salvos: Array = snap.get("salvos", [])
	var threats: Array = snap.get("threats", [])
	var cms: Array = snap.get("countermeasures", [])
	check(projs.size() == 2 and projs[0] is Array and (projs[0] as Array).size() == 3, "Projectiles must emit 3-float arrays for FlightView & CIC")
	check(pkinds == ["railgun", "pdc_tracer"], "Projectile kinds must merge railgun + pdc_tracer, got %s" % str(pkinds))
	check(threats.size() == 1 and float((threats[0] as Dictionary).get("tti_s", 0.0)) > 0.0, "Incoming PU torpedoes must populate threats[] for RWR & flak")
	check(salvos.size() == 2 and salvos[0] is Array and (salvos[0] as Array).size() == 3, "Salvos must emit 3-float arrays ordered incoming-first")
	check(cms.size() == 1 and cms[0] is Array and (cms[0] as Array).size() == 3, "Countermeasures must emit 3-float arrays")
	client.queue_free()
	await process_frame

	# 2. Feed PU snapshot directly into live Helm -> FlightView, SoundEngine & CicTacticalScene3D!
	root.size = Vector2i(1280, 760)
	var scene = load("res://helm.tscn").instantiate()
	root.add_child(scene)
	scene.set_process(false)
	await process_frame
	if scene._main_menu != null:
		scene._main_menu.visible = false

	var pose := {"position": Vector3.ZERO, "orientation": Quaternion.IDENTITY, "beacon": Vector3(0, 0, -1800), "relative_velocity": Vector3(0, 0, -10)}
	scene._view._update_projectiles(pose, snap)
	check(scene._view._proj_meshes[0].visible and scene._view._proj_meshes[1].visible, "FlightView must render both PU railgun slug & 40mm PDC tracer in 3D")
	check(scene._view._salvo_meshes[0].visible and scene._view._salvo_meshes[1].visible, "FlightView must render both incoming & outgoing PU torpedoes in 3D")
	check(scene._view._cm_meshes[0].visible, "FlightView must render PU countermeasure flare in 3D")

	# Verify SoundEngine activates RWR klaxon on incoming PU torpedo & triggers PU combat FX cues
	scene._view.sound_engine.update_audio(snap)
	check(scene._view.sound_engine.rwr_active, "SoundEngine must activate missile RWR on incoming PU torpedo")
	scene._pu_client.active = true
	scene._on_pu_flight_snapshot(snap)
	check(scene._view.sound_engine.last_cue == "target_neutralized", "Helm must forward PU combat_fx_events to SoundEngine, got '%s'" % str(scene._view.sound_engine.last_cue))

	# Verify CicTacticalScene3D renders PU projectiles, countermeasures & threats natively in 3D CIC!
	var cic := CicScene3D.new()
	root.add_child(cic)
	await process_frame
	cic.update_plot(snap, "raider_bty_01")
	check(cic.projectile_render_count == 2, "CicTacticalScene3D must render 2 PU projectiles (slug + PDC), got %d" % cic.projectile_render_count)
	check(cic.cm_render_count == 1, "CicTacticalScene3D must render 1 PU countermeasure, got %d" % cic.cm_render_count)
	check(cic.threat_count == 1, "CicTacticalScene3D must render 1 incoming PU torpedo threat, got %d" % cic.threat_count)
	cic.queue_free()

	# 3. Verify OrbitalTransferPanel exposes REARM AMMO & REPAIR ALL wired cleanly across dock state & 1.45x scaling
	var op = scene._cic_holotable.orbital_panel
	var emitted_svcs: Array[String] = []
	op.station_service_requested.connect(func(s: String) -> void: emitted_svcs.append(s))
	check(op._rearm_btn != null and op._repair_btn != null, "OrbitalTransferPanel must expose _rearm_btn & _repair_btn")
	op.set_orbital_snapshot({"fidelity": "ACTIVE", "docked_station_id": ""})
	check(op._rearm_btn.disabled and op._repair_btn.disabled, "REARM & REPAIR must be disabled while undocked")
	op.set_orbital_snapshot({"fidelity": "DOCKED", "docked_station_id": "ceres_low_depot"})
	check(not op._rearm_btn.disabled and not op._repair_btn.disabled, "REARM & REPAIR must enable while docked")
	op._rearm_btn.pressed.emit()
	op._repair_btn.pressed.emit()
	check("rearm_weapons" in emitted_svcs and "repair_hull" in emitted_svcs, "REARM & REPAIR signals mismatch: %s" % str(emitted_svcs))
	op.apply_scale(1.45)
	check(op._rearm_btn.get_theme_font_size("font_size") >= 14, "REARM button must scale cleanly at 1.45x")
	await process_frame

	scene.queue_free()
	await process_frame

	if failures.is_empty():
		print("PASS test_pu22_3d_combat_rearm_bounties_ui")
		quit(0)
	else:
		for f in failures:
			printerr("FAIL: ", f)
		quit(1)
