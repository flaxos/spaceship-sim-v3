extends SceneTree
## Sprint 81 (ADR-075) Live RTX 3060 Vulkan Forward+ GPU Capture Script:
## Captures real dual-layer 1:1 scale scenes:
## - dual_layer_prow_1280x760: Foreground cockpit (0.04m..20m) over 1:1 exterior space + own Meridian prow + 4x Optical Target Zoom (1.00x & 1.45x)
## - dual_layer_zoom12x_1920x1080: 1920x1080 cockpit with 12x Optical Target Zoom locked onto distant Corsair Raider + 640 m Ring Station ahead
## - orbit_meridian_station_1920x1080: Hull-proportional ORBIT_EXTERIOR of 46 m Meridian approaching 640 m Belt Ring Station (collar-flush scale!)
## - orbit_bastion_1920x1080: Hull-proportional ORBIT_EXTERIOR of 108 m Bastion Heavy Gunship vs escort ship

func _init() -> void:
	call_deferred("_run")


func _wait_frames(n: int) -> void:
	for _i in range(n):
		await process_frame


func _make_snap(hull_id: String, berth_dist_m: float = 420.0, target_dist_m: float = 1200.0) -> Dictionary:
	return {
		"v": 2,
		"epoch": "s81_gpu",
		"session": "native-helm-01",
		"revision": 120,
		"tick": 480,
		"fixture": "knife_fight_01",
		"ship_id": "vanguard",
		"hull_id": hull_id,
		"armed": true,
		"role": "pilot",
		"held_seats": ["helm", "ops"],
		"hud_bus_online": true,
		"bridge_shutter_closed": false,
		"optics_status": "NOMINAL",
		"cam_wall_mode": "FWD_OPTICAL",
		"heading_deg": 0.0,
		"pitch_deg": 0.0,
		"roll_deg": 0.0,
		"position_m": [0.0, 0.0, 0.0],
		"velocity_mps": [24.0, 0.0, 0.0],
		"range_m": target_dist_m,
		"speed_mps": 24.0,
		"closing_mps": 48.0,
		"mass_kg": 1600.0,
		"main_max_n": 30000.0,
		"delivered": 0.45,
		"requested": 0.45,
		"available": 1.0,
		"reasons": [],
		"drive_temp_k": 362.0,
		"t_warn_k": 550.0,
		"t_trip_k": 680.0,
		"dock_state": "FREE",
		"alert_condition": "YELLOW",
		"berth_id": "ceres_ring_station",
		"berth_position_m": [berth_dist_m, 140.0, -30.0] if berth_dist_m > 0.0 else null,
		"railgun_ammo": 22,
		"railgun_ammo_cap": 24,
		"torpedo_ammo": 8,
		"torpedo_ammo_cap": 8,
		"ordnance_family": "missile",
		"ordnance_ammo": 8,
		"ordnance_ammo_cap": 10,
		"pd_ammo": 46,
		"pdc_mode": "INTERCEPT",
		"cm_ammo": 14,
		"target_subsystem": "drive_a",
		"boresight_target_id": "corsair_raider",
		"boresight_aligned": true,
		"boresight_precision": true,
		"boresight_err_deg": 0.7,
		"boresight_lead_pos_m": [target_dist_m, -32.0, 12.0],
		"boresight_tof_s": 0.22,
		"fire_control": {"state": "LOCKED", "target_id": "corsair_raider", "progress": 1.0},
		"subsystems": {
			"drive_a": {"health": 1.0, "status": "NOMINAL"},
			"drive_b": {"health": 1.0, "status": "NOMINAL"},
			"reactor": {"health": 1.0, "status": "NOMINAL"},
			"pd_turret": {"health": 1.0, "status": "NOMINAL"},
			"sensors": {"health": 1.0, "status": "NOMINAL"},
			"radiators": {"health": 1.0, "status": "NOMINAL"},
		},
		"tracks": {
			"corsair_raider": {
				"id": "corsair_raider",
				"kind": "ship",
				"hostile": true,
				"lost": false,
				"lock_quality": "LOCKED",
				"hull_id": "corvette_escort",
				"range_m": target_dist_m,
				"position_m": [target_dist_m, -48.0, 16.0],
				"velocity_mps": [-20.0, 60.0, 0.0],
				"forward_world": [-0.85, 0.52, 0.0],
				"up_world": [0.0, 0.0, 1.0],
				"subsystems": {
					"drive_a": {"health": 0.68, "status": "DEGRADED"},
					"drive_b": {"health": 1.0, "status": "NOMINAL"},
					"reactor": {"health": 0.85, "status": "NOMINAL"},
					"pd_turret": {"health": 0.90, "status": "NOMINAL"},
					"sensors": {"health": 1.0, "status": "NOMINAL"},
					"radiators": {"health": 1.0, "status": "NOMINAL"},
				},
			},
			"ceres_ring_station": {
				"id": "ceres_ring_station",
				"kind": "berth",
				"hostile": false,
				"lost": false,
				"lock_quality": "LOCKED",
				"range_m": berth_dist_m,
				"position_m": [berth_dist_m, 140.0, -30.0],
				"forward_world": [-0.94, -0.34, 0.0],
				"up_world": [0.0, 0.0, 1.0],
			},
		},
		"threats": [],
		"alerts": [],
		"salvos": [],
		"projectiles": [],
		"countermeasures": [],
		"gravity_sources": [],
	}


func _save_shot(out_path: String) -> bool:
	await RenderingServer.frame_post_draw
	var img := root.get_viewport().get_texture().get_image()
	if img == null:
		push_error("Null viewport image for " + out_path)
		return false
	if img.save_png(out_path) != OK:
		push_error("Failed to save " + out_path)
		return false
	print("S81_GPU_SHOT_OK:", out_path, " ", img.get_width(), "x", img.get_height())
	return true


func _run() -> void:
	var out_dir := OS.get_environment("S81_OUT_DIR")
	if out_dir.is_empty():
		out_dir = "/tmp"
	var mode := OS.get_environment("S81_MODE")
	if mode.is_empty():
		mode = "dual_zoom4"
	var scale_str := OS.get_environment("S81_SCALE")
	var ui_scale := float(scale_str) if not scale_str.is_empty() else 1.0
	var out_name := OS.get_environment("S81_OUT_NAME")
	if out_name.is_empty():
		out_name = "s81_shot.png"

	var scene: Node = load("res://helm.tscn").instantiate()
	root.add_child(scene)
	scene.set_process(false)
	await _wait_frames(6)
	if scene._main_menu != null:
		scene._main_menu.visible = false
		if scene._main_menu.settings_panel != null:
			scene._main_menu.settings_panel.set_ui_scale(ui_scale)
	await _wait_frames(4)

	var view: Node3D = scene._view
	var inst: Control = view.instruments
	var sw: Control = view.synthetic_wall
	inst.declutter_mode = "FULL"
	inst.selected_target_id = "corsair_raider"
	view.selected_target_id = "corsair_raider"

	var pose := {
		"position": Vector3.ZERO,
		"orientation": Quaternion.IDENTITY,
		"beacon": Vector3(0.0, 0.0, -2400.0),
		"relative_velocity": Vector3(0.0, 0.0, -24.0),
	}
	var local := {
		"online": true, "stale": false, "action": "1:1 SCALE ARCH", "station": "helm",
		"source": "KEYBOARD", "devices": "Keyboard",
		"demand": {"throttle": 0.45, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]},
		"salvo_count": 2,
	}

	if mode == "dual_zoom4":
		view.camera_mode = "HELM_COCKPIT"
		sw.set_optical_zoom(4)
		var snap := _make_snap("corvette_escort", 520.0, 420.0)
		for _i in range(6):
			view.show_flight(pose, snap, local)
			await _wait_frames(2)
	elif mode == "dual_zoom12":
		view.camera_mode = "HELM_COCKPIT"
		sw.set_optical_zoom(12)
		var snap := _make_snap("corvette_escort", 620.0, 900.0)
		for _i in range(6):
			view.show_flight(pose, snap, local)
			await _wait_frames(2)
	elif mode == "orbit_station":
		view.camera_mode = "ORBIT_EXTERIOR"
		view.orbit_zoom_scale = 1.25
		sw.set_optical_zoom(1)
		var snap := _make_snap("corvette_escort", 190.0, 1400.0)
		snap["berth_position_m"] = [190.0, 12.0, -6.0]
		snap["tracks"]["ceres_ring_station"]["position_m"] = [190.0, 12.0, -6.0]
		snap["tracks"]["ceres_ring_station"]["forward_world"] = [-1.0, 0.0, 0.0]
		for _i in range(6):
			view.show_flight(pose, snap, local)
			await _wait_frames(2)
	elif mode == "orbit_bastion":
		view.camera_mode = "ORBIT_EXTERIOR"
		view.orbit_zoom_scale = 1.0
		sw.set_optical_zoom(1)
		var snap := _make_snap("bastion_gunship", 0.0, 260.0)
		snap["tracks"]["corsair_raider"]["position_m"] = [220.0, -75.0, 12.0]
		for _i in range(6):
			view.show_flight(pose, snap, local)
			await _wait_frames(2)

	var ok := await _save_shot(out_dir.path_join(out_name))
	scene.queue_free()
	await _wait_frames(2)
	quit(0 if ok else 1)
