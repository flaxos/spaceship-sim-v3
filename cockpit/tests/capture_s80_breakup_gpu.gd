extends SceneTree
## Sprint 80 (ADR-074) Live RTX 3060 GPU Render Capture:
## Captures real Vulkan Forward+ cockpit scenes demonstrating:
## 1. Glowing 3D Ballistic Lead Pip + dashed tether + Target Subsystem 5-bar card + PRECISION hit-marker + railgun muzzle wake (1280x760 @ 1.00x & 1.45x)
## 2. Multi-stage Ship Kill Breakup VFX: HDR plasma flash, expanding shockwave torus ring, 32 tumbling MultiMesh hull shards, & KILL · REACTOR BREACH marker (1920x1080)

func _init() -> void:
	call_deferred("_run")


func _parse_arg(flag: String, default_val: String) -> String:
	var args := OS.get_cmdline_user_args()
	for i in range(args.size() - 1):
		if str(args[i]) == flag:
			return str(args[i + 1])
	return default_val


func _wait_frames(n: int) -> void:
	for _i in range(n):
		await process_frame


func _make_snap(precision: bool = true, reactor_hp: float = 0.65) -> Dictionary:
	return {
		"v": 2,
		"epoch": "s80_gpu",
		"session": "native-helm-01",
		"revision": 108,
		"tick": 420,
		"fixture": "knife_fight_01",
		"ship_id": "vanguard",
		"hull_id": "corvette_escort",
		"armed": true,
		"role": "pilot",
		"held_seats": ["helm", "ops"],
		"hud_bus_online": true,
		"heading_deg": 0.0,
		"pitch_deg": 0.0,
		"roll_deg": 0.0,
		"position_m": [0.0, 0.0, 0.0],
		"velocity_mps": [28.0, 0.0, 0.0],
		"range_m": 620.0,
		"speed_mps": 28.0,
		"closing_mps": 68.0,
		"mass_kg": 1600.0,
		"main_max_n": 18000.0,
		"delivered": 0.35,
		"requested": 0.35,
		"available": 1.0,
		"reasons": [],
		"drive_temp_k": 368.0,
		"t_warn_k": 550.0,
		"t_trip_k": 680.0,
		"dock_state": "FREE",
		"alert_condition": "RED",
		"railgun_ammo": 21,
		"railgun_ammo_cap": 24,
		"torpedo_ammo": 6,
		"torpedo_ammo_cap": 6,
		"ordnance_family": "missile",
		"ordnance_ammo": 8,
		"ordnance_ammo_cap": 10,
		"pd_ammo": 44,
		"pdc_mode": "INTERCEPT",
		"cm_ammo": 14,
		"target_subsystem": "drive_a",
		"boresight_target_id": "corsair_raider",
		"boresight_aligned": true,
		"boresight_precision": precision,
		"boresight_err_deg": 0.45 if precision else 2.1,
		"boresight_lead_pos_m": [620.0, 88.0, 22.0],
		"boresight_tof_s": 0.12,
		"fire_control": {"state": "LOCKED", "target_id": "corsair_raider", "progress": 1.0},
		"subsystems": {
			"drive_a": {"health": 1.0, "status": "NOMINAL"},
			"drive_b": {"health": 1.0, "status": "NOMINAL"},
			"reactor": {"health": 0.92, "status": "NOMINAL"},
			"pd_turret": {"health": 1.0, "status": "NOMINAL"},
			"sensors": {"health": 1.0, "status": "NOMINAL"},
			"radiators": {"health": 0.96, "status": "NOMINAL"},
		},
		"tracks": {
			"corsair_raider": {
				"id": "corsair_raider",
				"kind": "ship",
				"hostile": true,
				"lost": false,
				"quality": "LOCKED",
				"range_m": 620.0,
				"position_m": [620.0, -52.0, 14.0],
				"velocity_mps": [-40.0, 240.0, 18.0],
				"subsystems": {
					"drive_a": {"health": 0.42, "status": "DEGRADED"},
					"drive_b": {"health": 0.88, "status": "NOMINAL"},
					"reactor": {"health": reactor_hp, "status": "DESTROYED" if reactor_hp <= 0.0 else "DEGRADED"},
					"pd_turret": {"health": 0.0, "status": "DESTROYED"},
					"sensors": {"health": 0.85, "status": "NOMINAL"},
					"radiators": {"health": 0.90, "status": "NOMINAL"},
				},
			},
		},
		"threats": [
			{"id": "torp_20", "kind": "torpedo", "range_m": 580.0, "tti_s": 2.9, "bearing_deg": 10.0, "pdc_state": "ENGAGING", "pdc_prob": 0.78, "priority": true},
		],
		"alerts": [],
		"salvos": [],
		"projectiles": [[180.0, 24.0, 6.0]],
		"projectile_kinds": ["slug"],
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
	print("S80_GPU_SHOT_OK:", out_path, " ", img.get_width(), "x", img.get_height())
	return true


func _run() -> void:
	var out_dir := OS.get_environment("S80_OUT_DIR")
	if out_dir.is_empty():
		out_dir = "/tmp"
	var mode := OS.get_environment("S80_MODE")
	if mode.is_empty():
		mode = "lead"
	var scale_str := OS.get_environment("S80_SCALE")
	var ui_scale := float(scale_str) if not scale_str.is_empty() else 1.0
	var out_name := OS.get_environment("S80_OUT_NAME")
	if out_name.is_empty():
		out_name = "s80_shot.png"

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
	inst.declutter_mode = "FULL"
	inst.selected_target_id = "corsair_raider"

	var pose := {
		"position": Vector3.ZERO,
		"orientation": Quaternion.IDENTITY,
		"beacon": Vector3(0.0, 0.0, -2400.0),
		"relative_velocity": Vector3(0.0, 0.0, -28.0),
	}
	var local := {
		"online": true, "stale": false, "action": "PRECISION COMBAT", "station": "helm",
		"source": "KEYBOARD", "devices": "Keyboard",
		"demand": {"throttle": 0.35, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]},
		"salvo_count": 2,
		"hotkey_flash_slot": "railgun" if mode == "lead" else "subsys",
	}

	if mode == "lead":
		var snap := _make_snap(true, 0.65)
		view.show_flight(pose, snap, local)
		await _wait_frames(3)
		view.trigger_fx("railgun_fired")
		inst.trigger_hit_marker("PRECISION · DRIVE A", "precision")
		view.show_flight(pose, snap, local)
		await _wait_frames(4)
	else:
		# Dramatic mid-detonation kill breakup scene: enemy ship at 180 m ahead shattering!
		var snap_k := _make_snap(true, 0.0)
		snap_k["tracks"]["corsair_raider"]["position_m"] = [180.0, -8.0, 4.0]
		snap_k["tracks"]["corsair_raider"]["range_m"] = 180.0
		snap_k["boresight_lead_pos_m"] = [180.0, -8.0, 4.0]
		view.show_flight(pose, snap_k, local)
		await _wait_frames(3)
		view.trigger_kill_breakup(Vector3(180.0, -8.0, 4.0), Vector3(-12.0, 30.0, 5.0), "reactor_breach", "corsair_raider")
		inst.trigger_hit_marker("KILL · REACTOR BREACH", "kill")
		# Advance breakup ~0.26s so shockwave ring & 32 glowing hull debris shards bloom dramatically!
		for _i in range(8):
			view._process(0.032)
		view.show_flight(pose, snap_k, local)
		await _wait_frames(4)

	var ok := await _save_shot(out_dir.path_join(out_name))
	scene.queue_free()
	await _wait_frames(2)
	quit(0 if ok else 1)
