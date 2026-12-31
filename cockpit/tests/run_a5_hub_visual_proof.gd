extends SceneTree
## Living Sol A5 Native Visual & Performance Proof.
## Captures matched camera viewpoints across distinct hubs (Ceres, Tycho-Hygiea, Ganymede)
## plus a same-location before/after shortage -> recovered + commissioned gantry revisit
## at Ceres High Depot, and records real Vulkan/renderer frame timings (FPS, p50, p95, p99).

const FlightViewScript = preload("res://flight_view.gd")


func _make_pose() -> Dictionary:
	return {
		"position": Vector3.ZERO,
		"velocity": Vector3.ZERO,
		"orientation": Quaternion.IDENTITY,
		"beacon": Vector3(0.0, 0.0, -500.0),
	}


func _make_snapshot(station_id: String, hub_visual: Dictionary, tick_i: int) -> Dictionary:
	return {
		"tick": tick_i,
		"persistent_mode": true,
		"hull_id": "lab_courier",
		"position_m": [0.0, 0.0, 0.0],
		"velocity_mps": [0.0, 0.0, 0.0],
		"orientation_wxyz": [1.0, 0.0, 0.0, 0.0],
		"angular_velocity_rps": [0.0, 0.0, 0.0],
		"berth_id": "berth_alpha",
		"berth_position_m": [0.0, 0.0, 0.0],
		"pu_reference_station_id": station_id,
		"pu_reference_hub_visual": hub_visual,
		"tracks": {
			"berth_alpha": {
				"id": "berth_alpha",
				"kind": "berth",
				"position_m": [0.0, 0.0, 0.0],
				"forward_world": [1.0, 0.0, 0.0],
				"up_world": [0.0, 0.0, 1.0],
			},
			"npc_freighter_01": {
				"id": "npc_freighter_01",
				"kind": "ship",
				"hull_id": "freighter_hull",
				"position_m": [42.0, -48.0, 18.0],
				"forward_world": [0.0, 1.0, 0.0],
				"up_world": [0.0, 0.0, 1.0],
				"hostile": false,
				"lost": false,
			},
		},
		"gravity_bodies": [
			{"id": "ceres", "name": "Ceres", "position_m": [-900000.0, -300000.0, -400000.0], "radius_m": 473000.0, "mu": 6.26284e10},
		],
		"throttle": 0.0,
		"delivered": 0.0,
		"rcs_thrust_n": [0.0, 0.0, 0.0],
		"fuel_kg": 1800.0,
		"fuel_cap_kg": 2800.0,
		"hull_integrity": 1.0,
		"radiator_deployed": true,
		"temp_k": 310.0,
		"dock_state": "FREE",
	}


func _capture_case(view: Node3D, out_dir: String, tag: String, station_id: String, hub_visual: Dictionary, sample_frames: int) -> Dictionary:
	var pose := _make_pose()
	var frame_ms: Array[float] = []
	var prev_us := Time.get_ticks_usec()
	for i in range(sample_frames):
		var snap := _make_snapshot(station_id, hub_visual, 100 + i)
		view.show_flight(pose, snap, {})
		await process_frame
		var now_us := Time.get_ticks_usec()
		if i >= 6:
			frame_ms.append(float(now_us - prev_us) / 1000.0)
		prev_us = now_us
	frame_ms.sort()
	var n := frame_ms.size()
	var p50 := frame_ms[int(n * 0.50)] if n > 0 else 0.0
	var p95 := frame_ms[int(mini(n - 1, int(n * 0.95)))] if n > 0 else 0.0
	var p99 := frame_ms[int(mini(n - 1, int(n * 0.99)))] if n > 0 else 0.0
	var avg := 0.0
	for v in frame_ms:
		avg += v
	avg = avg / float(max(1, n))
	var fps := 1000.0 / maxf(0.01, avg)
	var st: Dictionary = view.get_berth_hub_visual_state()
	var img_path := ""
	if not out_dir.is_empty() and DisplayServer.get_name() != "headless":
		await RenderingServer.frame_post_draw
		var img := root.get_viewport().get_texture().get_image()
		if img != null:
			img_path = out_dir.path_join(tag + ".png")
			img.save_png(img_path)
	return {
		"tag": tag,
		"state": st,
		"fps": snapped(fps, 0.1),
		"avg_ms": snapped(avg, 0.01),
		"p50_ms": snapped(p50, 0.01),
		"p95_ms": snapped(p95, 0.01),
		"p99_ms": snapped(p99, 0.01),
		"screenshot": img_path,
	}


func _initialize() -> void:
	call_deferred("_run")


func _run() -> void:
	var out_dir := OS.get_environment("A5_PROOF_DIR")
	if not out_dir.is_empty():
		DirAccess.make_dir_recursive_absolute(out_dir)
	var view: Node3D = FlightViewScript.new()
	root.add_child(view)
	await process_frame
	await process_frame

	# Clean matched framing on station collar + hub superstructures via REPLAY_DIRECTOR camera mode
	view.camera_mode = "REPLAY_DIRECTOR"
	view.replay_director_pose = {
		"offset_m": Vector3(68.0, 32.0, 86.0),
		"look_offset_m": Vector3(0.0, 0.0, -52.0),
		"fov_deg": 58.0,
	}
	if view.get("instruments") != null:
		view.instruments.visible = false

	var cases := [
		["ceres_high_before_shortage", "ceres_high_depot", {
			"hub_id": "ceres", "hub_theme": "ceres_amber", "accent_hex": "#ffb275",
			"window_hex": "#ff9e66", "beacon_hex": "#ff5d5d", "beacon_period_s": 0.65,
			"active_cranes": 1, "commissioned_modules": [], "shortage_alert": true, "traffic_level": "QUIET",
		}],
		["ceres_high_after_commissioned", "ceres_high_depot", {
			"hub_id": "ceres", "hub_theme": "ceres_amber", "accent_hex": "#ffb275",
			"window_hex": "#ffd39b", "beacon_hex": "#ff9f43", "beacon_period_s": 1.6,
			"active_cranes": 3, "commissioned_modules": ["ceres_high_cargo_gantry"], "shortage_alert": false, "traffic_level": "STEADY",
		}],
		["tycho_hygiea_shipyard", "hygiea_shipyard", {
			"hub_id": "tycho", "hub_theme": "tycho_cyan", "accent_hex": "#6ce8ff",
			"window_hex": "#b7f4ff", "beacon_hex": "#38d9ff", "beacon_period_s": 0.9,
			"active_cranes": 3, "commissioned_modules": ["hygiea_spares_foundry"], "shortage_alert": false, "traffic_level": "BUSY",
		}],
		["ganymede_central_port", "ganymede_central_station", {
			"hub_id": "jupiter", "hub_theme": "jovian_emerald", "accent_hex": "#62f5a8",
			"window_hex": "#a8ffd2", "beacon_hex": "#2ee58f", "beacon_period_s": 1.2,
			"active_cranes": 2, "commissioned_modules": ["ganymede_cryo_manifold"], "shortage_alert": false, "traffic_level": "STEADY",
		}],
	]

	var results: Array = []
	var ok := true
	var sample_n := 36 if DisplayServer.get_name() == "headless" else 90
	for c in cases:
		var res := await _capture_case(view, out_dir, str(c[0]), str(c[1]), c[2] as Dictionary, sample_n)
		results.append(res)
		var st: Dictionary = res["state"]
		if st.get("visible_rig") != str((c[2] as Dictionary).get("hub_theme")):
			push_error("Hub rig mismatch for %s: %s" % [c[0], str(st)])
			ok = false
		if bool(st.get("commissioned_visible", false)) != ((c[2] as Dictionary).get("commissioned_modules", []).size() > 0):
			push_error("Commissioned module visibility mismatch for %s: %s" % [c[0], str(st)])
			ok = false
		if bool(st.get("shortage_alert", false)) != bool((c[2] as Dictionary).get("shortage_alert", false)):
			push_error("Shortage state mismatch for %s: %s" % [c[0], str(st)])
			ok = false

	var summary := {
		"ok": ok,
		"display_driver": DisplayServer.get_name(),
		"renderer": RenderingServer.get_video_adapter_name(),
		"cases": results,
	}
	print("A5_VISUAL_PROOF_JSON:" + JSON.stringify(summary))
	if not out_dir.is_empty():
		var f := FileAccess.open(out_dir.path_join("summary.json"), FileAccess.WRITE)
		if f != null:
			f.store_string(JSON.stringify(summary, "  "))
			f.close()
	view.queue_free()
	quit(0 if ok else 1)
