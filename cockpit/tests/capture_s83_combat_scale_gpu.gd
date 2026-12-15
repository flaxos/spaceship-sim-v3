extends SceneTree
## Sprint 83 (ADR-077) Live RTX 3060 Vulkan Forward+ Visual & FPS Proof Harness.
## Captures 4 live 1920x1080 combat, 1:1 breakup, 640 m station docking, and 14 m salvage haul scenes
## plus uncapped/vsync GPU timing metrics on live RTX 3060.

const FlightView = preload("res://flight_view.gd")

var _out_dir := "/home/flax/games/spaceship-sim-v3/build/sprint83-combat-scale-proof"


func _initialize() -> void:
	_run.call_deferred()


func _settle(frames: int = 6) -> void:
	for _i in range(frames):
		await process_frame


func _snap_png(fname: String) -> String:
	await RenderingServer.frame_post_draw
	var path := _out_dir.path_join(fname)
	var img := root.get_viewport().get_texture().get_image()
	if img != null:
		img.save_png(path)
	return path


func _base_snap(hull_id: String, bcls: String) -> Dictionary:
	return {
		"v": 3, "epoch": "s83_gpu", "revision": 83, "tick": 830,
		"fixture": "knife_fight_01", "ship_id": "vanguard",
		"hull_id": hull_id, "bridge_class": bcls,
		"bridge_shutter_closed": false,
		"optics_status": "NOMINAL", "cam_wall_mode": "FWD_OPTICAL",
		"alert_condition": "RED", "hud_bus_online": true,
		"armed": true, "role": "pilot", "held_seats": ["helm", "ops"],
		"position_m": [0.0, 0.0, 0.0], "velocity_mps": [28.0, 0.0, 0.0],
		"orientation": [0.0, 0.0, 0.0, 1.0], "forward": [1.0, 0.0, 0.0],
		"heading_deg": 0.0, "pitch_deg": 0.0, "roll_deg": 0.0,
		"beacon_m": [1800.0, 0.0, 0.0],
		"requested": 0.55, "delivered": 0.55, "available": 1.0, "reasons": [],
		"radiator_deployed": true, "drive_temp_k": 385.0, "t_warn_k": 550.0, "t_trip_k": 680.0,
		"main_fuel_kg": 180.0, "main_fuel_cap_kg": 220.0, "delta_v_mps": 4800.0,
		"weapons_ready": true, "railgun_ammo": 20, "railgun_ammo_cap": 24,
		"torpedo_ammo": 6, "torpedo_ammo_cap": 6, "ordnance_family": "missile",
		"ordnance_ammo": 8, "ordnance_ammo_cap": 10, "pd_ammo": 42,
		"pdc_mode": "BOTH", "cm_ammo": 14,
		"fire_control": {"state": "LOCKED", "target_id": "corsair_raider", "progress": 1.0},
		"target_subsystem": "drive_a",
		"boresight_target_id": "corsair_raider",
		"boresight_aligned": true, "boresight_precision": true,
		"boresight_err_deg": 0.42, "boresight_lead_pos_m": [960.0, -35.0, 18.0], "boresight_tof_s": 0.16,
		"selected_target_id": "corsair_raider",
		"tracks": {
			"corsair_raider": {
				"id": "corsair_raider", "kind": "hostile", "hull_id": "morrigan_patrol",
				"quality": "LOCKED", "hostile": true, "lost": false, "range_m": 960.0,
				"position_m": [960.0, -55.0, 18.0], "velocity_mps": [-90.0, 35.0, -4.0],
				"forward_world": [-0.96, 0.25, 0.0], "up_world": [0.0, 0.0, 1.0],
				"subsystems": {
					"drive_a": {"health": 0.45, "status": "DEGRADED"},
					"drive_b": {"health": 0.90, "status": "NOMINAL"},
					"reactor": {"health": 0.72, "status": "NOMINAL"},
					"pd_turret": {"health": 0.50, "status": "DEGRADED"},
					"sensors": {"health": 0.85, "status": "NOMINAL"},
					"radiators": {"health": 0.88, "status": "NOMINAL"},
				},
			},
		},
		"projectiles": [
			[155.0, -10.0, 4.0],
			[440.0, -24.0, 9.0],
			[680.0, -34.0, 12.0],
			[195.0, -28.0, 11.0],
			[265.0, -34.0, 13.0],
			[350.0, -40.0, 15.0],
		],
		"projectile_kinds": ["slug", "slug", "slug", "pdc_tracer", "pdc_tracer", "pdc_tracer"],
		"projectile_dirs": [
			[0.998, -0.045, 0.02],
			[0.998, -0.045, 0.02],
			[0.998, -0.045, 0.02],
			[0.992, -0.105, 0.04],
			[0.990, -0.115, 0.04],
			[0.988, -0.125, 0.04],
		],
		"threats": [
			{"id": "torp_83", "kind": "torpedo", "range_m": 640.0, "tti_s": 2.4, "bearing_deg": 4.0, "position_m": [640.0, 42.0, -8.0], "pdc_state": "ENGAGING", "pdc_prob": 0.82, "priority": true},
		],
		"salvos": [
			[640.0, 42.0, -8.0],
			[310.0, 48.0, 12.0],
		],
		"salvo_dirs": [
			[-0.996, -0.070, 0.015],
			[0.985, -0.165, 0.020],
		],
	}


func _run() -> void:
	DirAccess.make_dir_recursive_absolute(_out_dir)
	DisplayServer.window_set_size(Vector2i(1920, 1080))
	root.size = Vector2i(1920, 1080)
	await _settle(6)

	var scene: Node = load("res://helm.tscn").instantiate()
	root.add_child(scene)
	scene.set_process(false)
	await _settle(8)
	if scene._main_menu != null:
		scene._main_menu.visible = false
	var fv: Node3D = scene._view
	fv.apply_graphics_tier("high")
	var inst: Control = fv.instruments
	inst.declutter_mode = "FULL"
	inst.selected_target_id = "corsair_raider"

	var pose := {
		"position": Vector3.ZERO,
		"orientation": Quaternion.IDENTITY,
		"beacon": Vector3(0.0, 0.0, -1800.0),
		"relative_velocity": Vector3(0.0, 0.0, -28.0),
	}
	var loc := {
		"online": true, "stale": false, "action": "COMBAT", "station": "helm",
		"session": "s83-gpu", "source": "KEYBOARD", "devices": "Keyboard",
		"demand": {"throttle": 0.55, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]},
		"salvo_count": 2, "hotkey_flash_slot": "railgun",
	}
	var shots := {}

	# Shot 1: Solo 4x Optical Target Zoom in 46 m Meridian Corvette firing directional slugs + 40 mm PDC tracers
	fv.camera_mode = "HELM_COCKPIT"
	fv.selected_target_id = "corsair_raider"
	if fv.synthetic_wall != null:
		fv.synthetic_wall.set_optical_zoom(4)
	var snap1 := _base_snap("corvette_escort", "MEDIUM_DECK")
	fv.show_flight(pose, snap1, loc)
	await _settle(4)
	fv.trigger_fx("railgun_fired")
	inst.trigger_hit_marker("PRECISION · DRIVE A", "precision")
	fv.show_flight(pose, snap1, loc)
	await _settle(5)
	shots["solo_knife_fight_4x_1920x1080"] = await _snap_png("s83_solo_knife_fight_4x_1920x1080.png")

	# Shot 2: 108 m Bastion Exterior Orbit Kill Breakup (bow EM wake + shockwave torus + 32 tumbling hull shards)
	if fv.synthetic_wall != null:
		fv.synthetic_wall.set_optical_zoom(1)
	fv.camera_mode = "ORBIT_EXTERIOR"
	fv.orbit_zoom_scale = 0.85
	var snap2 := _base_snap("bastion_gunship", "LARGE_CIC")
	snap2["tracks"]["corsair_raider"]["position_m"] = [220.0, -28.0, 8.0]
	snap2["tracks"]["corsair_raider"]["range_m"] = 220.0
	snap2["boresight_lead_pos_m"] = [220.0, -28.0, 8.0]
	fv.show_flight(pose, snap2, loc)
	await _settle(4)
	fv.trigger_fx("railgun_fired")
	fv.trigger_kill_breakup(Vector3(220.0, -28.0, 8.0), Vector3(-18.0, 32.0, 6.0), "reactor_breach", "corsair_raider")
	inst.trigger_hit_marker("KILL · REACTOR BREACH", "kill")
	for _i in range(7):
		fv._process(0.032)
	fv.show_flight(pose, snap2, loc)
	await _settle(4)
	shots["bastion_breakup_1920x1080"] = await _snap_png("s83_bastion_breakup_1920x1080.png")

	# Shot 3: 640 m Belt Ring Station final collar docking approach in 46 m Meridian
	fv.clear_transient_fx()
	inst.trigger_hit_marker("", "hit")
	inst._hit_marker_until_us = 0
	fv.camera_mode = "HELM_COCKPIT"
	var snap3 := _base_snap("corvette_escort", "MEDIUM_DECK")
	snap3["tick"] = 840
	snap3["fixture"] = "last_berth_01"
	snap3["alert_condition"] = "YELLOW"
	snap3["projectiles"] = []
	snap3["projectile_kinds"] = []
	snap3["projectile_dirs"] = []
	snap3["threats"] = []
	snap3["salvos"] = []
	snap3["salvo_dirs"] = []
	snap3["fire_control"] = null
	snap3["boresight_target_id"] = null
	snap3["boresight_lead_pos_m"] = null
	snap3["berth_id"] = "berth_alpha"
	snap3["berth_position_m"] = [210.0, 0.0, 0.0]
	snap3["range_m"] = 210.0
	snap3["closing_mps"] = 2.4
	snap3["dock_state"] = "APPROACH"
	snap3["selected_target_id"] = "berth_alpha"
	snap3["tracks"] = {
		"berth_alpha": {
			"id": "berth_alpha", "kind": "berth", "quality": "LOCKED", "hostile": false,
			"position_m": [210.0, 0.0, 0.0], "velocity_mps": [0.0, 0.0, 0.0],
			"forward_world": [-1.0, 0.0, 0.0], "up_world": [0.0, 0.0, 1.0],
		},
	}
	inst.selected_target_id = "berth_alpha"
	fv.selected_target_id = "berth_alpha"
	fv.show_flight(pose, snap3, loc)
	await _settle(8)
	shots["station_docking_640m_1920x1080"] = await _snap_png("s83_station_docking_640m_1920x1080.png")

	# Shot 4: 58 m Heavy Tug hauling 14 m salvage_pod on taut tow tether (salvage_job_01)
	fv.clear_transient_fx()
	inst.trigger_hit_marker("", "hit")
	inst._hit_marker_until_us = 0
	fv.camera_mode = "ORBIT_EXTERIOR"
	fv.orbit_zoom_scale = 1.05
	var snap4 := _base_snap("heavy_tug", "LARGE_CIC")
	snap4["tick"] = 850
	snap4["fixture"] = "salvage_job_01"
	snap4["alert_condition"] = "GREEN"
	snap4["projectiles"] = []
	snap4["projectile_kinds"] = []
	snap4["projectile_dirs"] = []
	snap4["threats"] = []
	snap4["salvos"] = []
	snap4["salvo_dirs"] = []
	snap4["fire_control"] = null
	snap4["boresight_target_id"] = null
	snap4["boresight_lead_pos_m"] = null
	snap4["tether_state"] = "ATTACHED"
	snap4["tether_target"] = "freight_pod_08"
	snap4["tether_tension_n"] = 420.0
	snap4["tether_max_n"] = 900.0
	snap4["berth_id"] = "tycho_south_collar"
	snap4["berth_position_m"] = [380.0, 40.0, 0.0]
	snap4["selected_target_id"] = "freight_pod_08"
	snap4["tracks"] = {
		"freight_pod_08": {
			"id": "freight_pod_08", "kind": "salvage", "quality": "LOCKED", "hostile": false,
			"position_m": [54.0, -22.0, -4.0], "velocity_mps": [28.0, 0.0, 0.0],
			"forward_world": [0.95, -0.30, 0.0], "up_world": [0.0, 0.0, 1.0],
		},
		"tycho_south_collar": {
			"id": "tycho_south_collar", "kind": "berth", "quality": "LOCKED", "hostile": false,
			"position_m": [380.0, 40.0, 0.0], "velocity_mps": [0.0, 0.0, 0.0],
			"forward_world": [-1.0, 0.0, 0.0], "up_world": [0.0, 0.0, 1.0],
		},
	}
	inst.selected_target_id = "freight_pod_08"
	fv.selected_target_id = "freight_pod_08"
	fv.show_flight(pose, snap4, loc)
	await _settle(8)
	shots["salvage_pod_haul_1920x1080"] = await _snap_png("s83_salvage_pod_haul_1920x1080.png")

	# 90-frame live RTX 3060 GPU bench (knife_fight_01 solo combat view, uncapped GPU timing)
	fv.camera_mode = "HELM_COCKPIT"
	fv.show_flight(pose, snap1, loc)
	DisplayServer.window_set_vsync_mode(DisplayServer.VSYNC_DISABLED)
	await _settle(16)
	var t0 := Time.get_ticks_usec()
	for _f in range(90):
		await process_frame
	var elapsed_s := float(Time.get_ticks_usec() - t0) / 1_000_000.0
	var report := {
		"shots": shots,
		"bench_1920x1080": {
			"frames": 90,
			"elapsed_s": snappedf(elapsed_s, 0.001),
			"avg_fps": snappedf(90.0 / maxf(0.001, elapsed_s), 0.1),
		},
	}
	var rf := FileAccess.open(_out_dir.path_join("gpu_report.json"), FileAccess.WRITE)
	rf.store_string(JSON.stringify(report, "  "))
	rf.close()

	scene.queue_free()
	await _settle(2)
	quit(0)
