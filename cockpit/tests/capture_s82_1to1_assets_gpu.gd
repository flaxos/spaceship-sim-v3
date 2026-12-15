extends SceneTree
## Sprint 82 (ADR-076) Live RTX 3060 Vulkan Forward+ Visual & >= 60 FPS Proof Harness.
## Captures 8 crisp renders covering 1:1 Drydock progression (28m/46m/108m + 10m grid + 1.8m EVA),
## MainMenu 1:1 640m Tycho Station orbital backdrop, 640m station docking approach + 14m salvage_pod,
## and all 3 bridge classes (SMALL_CANOPY / MEDIUM_DECK / LARGE_CIC), plus a 90-frame GPU FPS benchmark.

const MainMenu = preload("res://menu/main_menu.gd")
const FlightView = preload("res://flight_view.gd")

var _out_dir := "/home/flax/games/spaceship-sim-v3/build/sprint82-1to1-assets-proof"


func _initialize() -> void:
	_run.call_deferred()


func _settle(frames: int = 8) -> void:
	for _i in range(frames):
		await process_frame


func _snap_png(fname: String) -> String:
	var path := _out_dir.path_join(fname)
	var img := root.get_viewport().get_texture().get_image()
	if img != null:
		img.save_png(path)
	return path


func _resize(w: int, h: int) -> void:
	DisplayServer.window_set_size(Vector2i(w, h))
	root.size = Vector2i(w, h)
	await _settle(6)


func _flight_snap(hull_id: String, bcls: String, cam_mode: String, berth_dist: float) -> Dictionary:
	return {
		"v": 3, "epoch": 1, "revision": 42, "tick": 420,
		"fixture": "knife_fight_01", "ship_id": "rocinante",
		"hull_id": hull_id, "bridge_class": bcls,
		"bridge_shutter_closed": false,
		"optics_status": "NOMINAL", "cam_wall_mode": "FWD_OPTICAL",
		"alert_condition": "YELLOW", "hud_bus_online": true,
		"position_m": [0.0, 0.0, 0.0], "velocity_mps": [24.0, 0.0, 0.0],
		"orientation": [0.0, 0.0, 0.0, 1.0], "forward": [1.0, 0.0, 0.0],
		"beacon_m": [berth_dist, 0.0, 0.0],
		"berth_id": "ceres_station",
		"berth_position_m": [berth_dist, 0.0, 0.0],
		"requested": 0.35, "delivered": 0.35, "radiator_deployed": true,
		"drive_temp_k": 340.0, "main_fuel_kg": 180.0, "main_fuel_cap_kg": 220.0,
		"delta_v_mps": 4800.0,
		"weapons_ready": true, "railgun_ammo": 22, "ordnance_ammo": 8, "pd_ammo": 46, "cm_ammo": 14,
		"selected_target_id": "freight_pod_08" if cam_mode == "ORBIT_EXTERIOR" else "corsair_raider",
		"nav_guidance": {
			"speed_mps": 24.0, "stop_distance_m": 62.0, "range_m": berth_dist,
			"closing_mps": 24.0, "retro_locked": false,
		},
		"tracks": {
			"ceres_station": {
				"kind": "berth", "quality": "LOCKED", "hostile": false,
				"position_m": [berth_dist, 0.0, 0.0], "velocity_mps": [0.0, 0.0, 0.0],
				"forward_world": [-1.0, 0.0, 0.0], "up_world": [0.0, 0.0, 1.0],
			},
			"freight_pod_08": {
				"kind": "salvage", "quality": "LOCKED", "hostile": false,
				"position_m": [42.0, -34.0, -6.0], "velocity_mps": [0.0, 0.0, 0.0],
				"forward_world": [0.85, 0.52, 0.0], "up_world": [0.0, 0.0, 1.0],
			},
			"resolute_tug": {
				"kind": "ship", "hull_id": "heavy_tug", "quality": "LOCKED", "hostile": false,
				"position_m": [18.0, -66.0, -4.0], "velocity_mps": [0.0, 0.0, 0.0],
				"forward_world": [0.92, 0.38, 0.0], "up_world": [0.0, 0.0, 1.0],
			},
			"corsair_raider": {
				"kind": "hostile", "hull_id": "morrigan_patrol", "quality": "LOCKED", "hostile": true,
				"position_m": [420.0, -140.0, 32.0], "velocity_mps": [-18.0, 4.0, 0.0],
				"forward_world": [-0.95, 0.30, 0.0], "up_world": [0.0, 0.0, 1.0],
			},
		},
	}


func _run() -> void:
	DirAccess.make_dir_recursive_absolute(_out_dir)
	var shots := {}

	# 1. MainMenu 1:1 Orbital Backdrop (1920x1080) + Drydock 1:1 Scale Progression (28m / 46m / 108m)
	await _resize(1920, 1080)
	var mm := MainMenu.new()
	root.add_child(mm)
	await _settle(12)
	mm.select_tab("skirmish")
	mm.select_scenario("knife_fight_01")
	await _settle(14)
	shots["main_menu_1to1_1920x1080"] = _snap_png("s82_main_menu_1to1_1920x1080.png")

	mm.open_subpanel("drydock")
	await _settle(10)
	for pair in [
		["kestrel_recon", "drydock_kestrel_1920x1080", "s82_drydock_kestrel_1920x1080.png"],
		["corvette_escort", "drydock_meridian_1920x1080", "s82_drydock_meridian_1920x1080.png"],
		["bastion_gunship", "drydock_bastion_1920x1080", "s82_drydock_bastion_1920x1080.png"],
	]:
		mm.drydock.select_hull(str(pair[0]))
		mm.drydock.focus_hardpoint("overview")
		mm.drydock.orbit_yaw = -0.82
		mm.drydock._target_yaw = -0.82
		mm.drydock.orbit_pitch = 0.28
		mm.drydock._target_pitch = 0.28
		mm.drydock._auto_spin = false
		mm.drydock._apply_camera_orbit()
		await _settle(12)
		shots[str(pair[1])] = _snap_png(str(pair[2]))

	mm.queue_free()
	await _settle(4)

	# 2. 1:1 640 m Station Collar Approach + 58 m Tug + 14 m Salvage Pod + GPU FPS Benchmark (1920x1080)
	var fv := FlightView.new()
	root.add_child(fv)
	await _settle(8)

	var pose := {
		"position": Vector3.ZERO,
		"orientation": Quaternion.IDENTITY,
		"beacon": Vector3(0.0, 0.0, -145.0),
		"relative_velocity": Vector3(0.0, 0.0, -24.0),
	}
	var local := {
		"online": true, "stale": false, "action": "1:1 PBR ASSETS", "station": "helm",
		"source": "KEYBOARD", "devices": "Keyboard",
		"demand": {"throttle": 0.35, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]},
	}

	fv.camera_mode = "ORBIT_EXTERIOR"
	fv.orbit_zoom_scale = 1.25
	var s_orb := _flight_snap("corvette_escort", "MEDIUM_DECK", "ORBIT_EXTERIOR", 145.0)
	fv.show_flight(pose, s_orb, local)
	await _settle(14)
	shots["station_approach_1920x1080"] = _snap_png("s82_station_approach_1920x1080.png")

	# Measure live RTX 3060 frame time across 90 rendered frames at 1920x1080 (station + fleet + Dual-Layer!)
	fv.camera_mode = "HELM_COCKPIT"
	var s_bench := _flight_snap("corvette_escort", "MEDIUM_DECK", "HELM_COCKPIT", 210.0)
	fv.show_flight(pose, s_bench, local)
	await _settle(15)
	var frame_ms: Array[float] = []
	var prev_us := Time.get_ticks_usec()
	for _fi in range(90):
		await process_frame
		var now_us := Time.get_ticks_usec()
		frame_ms.append(float(now_us - prev_us) / 1000.0)
		prev_us = now_us
		fv.show_flight(pose, s_bench, local)
	frame_ms.sort()
	var sum_ms := 0.0
	for v in frame_ms:
		sum_ms += v
	var avg_ms := sum_ms / maxf(1.0, float(frame_ms.size()))
	var p95_ms := frame_ms[mini(frame_ms.size() - 1, int(float(frame_ms.size()) * 0.95))]
	var avg_fps := 1000.0 / maxf(0.01, avg_ms)

	# 3. All 3 Bridge Classes inside Dual-Layer Renderer (1280x760)
	await _resize(1280, 760)
	fv.camera_mode = "HELM_COCKPIT"
	for bspec in [
		["kestrel_recon", "SMALL_CANOPY", "bridge_small_canopy_1280x760", "s82_bridge_small_canopy_1280x760.png"],
		["corvette_escort", "MEDIUM_DECK", "bridge_medium_deck_1280x760", "s82_bridge_medium_deck_1280x760.png"],
		["bastion_gunship", "LARGE_CIC", "bridge_large_cic_1280x760", "s82_bridge_large_cic_1280x760.png"],
	]:
		var bs := _flight_snap(str(bspec[0]), str(bspec[1]), "HELM_COCKPIT", 180.0)
		fv.show_flight(pose, bs, local)
		await _settle(14)
		shots[str(bspec[2])] = _snap_png(str(bspec[3]))

	var report := {
		"sprint": 82,
		"renderer": RenderingServer.get_video_adapter_name(),
		"bench_1920x1080": {
			"frames": frame_ms.size(),
			"avg_ms": snappedf(avg_ms, 0.01),
			"p95_ms": snappedf(p95_ms, 0.01),
			"avg_fps": snappedf(avg_fps, 0.1),
		},
		"shots": shots,
	}
	var rf := FileAccess.open(_out_dir.path_join("report.json"), FileAccess.WRITE)
	if rf != null:
		rf.store_string(JSON.stringify(report, "  ") + "\n")
		rf.close()
	print(JSON.stringify(report, "  "))
	fv.queue_free()
	quit(0)
