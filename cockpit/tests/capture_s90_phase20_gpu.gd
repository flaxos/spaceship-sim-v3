extends SceneTree
## Sprint 90 Live RTX 3060 GPU Proof:
##   1. Captures matched 1920x1080 (1.00x) & 1280x760 (1.45x) frames across:
##      - Lesson 2A (tactical_lesson_01): Top-Center Coach Strip, pulsing spotlight, Recon Probe & Flare
##      - Lesson 2B (tactical_weapons_01): Top-Center Coach Strip, pulsing spotlight on Weapons Deck & live missiles/torps
##      - Ceres Shadow Ambush (probe_ambush_01): Asteroid occlusion blind wedge + flanking Recon Probe uncovering Ambush Raider
##      - Knife Fight (knife_fight_01): Full 4-Group CIC Weapons Deck + Recon Probe + live 3D combat VFX
##   2. Measures uncapped (VSYNC_DISABLED, max_fps=0) 1920x1080 frame times across all 4 live scenes.

const HelmScene = preload("res://helm.gd")


func _init() -> void:
	call_deferred("_run")


func _wait_frames(n: int) -> void:
	for _i in range(n):
		await process_frame


func _capture(out_dir: String, fname: String) -> bool:
	await RenderingServer.frame_post_draw
	var img := root.get_texture().get_image()
	return img.save_png(out_dir.path_join(fname)) == OK


func _connect_wait(scene: Node, port: int, timeout_s: float = 10.0) -> bool:
	scene._link.disconnect_link()
	await _wait_frames(3)
	scene._seen_link = false
	scene._buffer.clear()
	scene._displayed = {}
	scene._link.connect_to("127.0.0.1", port)
	var t0 := Time.get_ticks_usec()
	while float(Time.get_ticks_usec() - t0) / 1e6 < timeout_s:
		if scene._link.online and int(scene._buffer.latest.get("tick", 0)) >= 6:
			return true
		await process_frame
	return false


func _bench_1080p(frames: int = 120, warmup: int = 24) -> Dictionary:
	DisplayServer.window_set_vsync_mode(DisplayServer.VSYNC_DISABLED)
	Engine.max_fps = 0
	for _i in range(warmup):
		await process_frame
	var dts: Array[float] = []
	var prev := Time.get_ticks_usec()
	for _i in range(frames):
		await process_frame
		var now := Time.get_ticks_usec()
		dts.push_back(float(now - prev) / 1000.0)
		prev = now
	dts.sort()
	var sum_ms := 0.0
	for v in dts:
		sum_ms += v
	var avg_ms := sum_ms / maxf(1.0, float(dts.size()))
	var p50_ms := dts[int(dts.size() * 0.50)]
	var p95_ms := dts[mini(dts.size() - 1, int(dts.size() * 0.95))]
	return {
		"frames": frames,
		"avg_ms": snappedf(avg_ms, 0.01),
		"fps": snappedf(1000.0 / maxf(0.1, avg_ms), 0.1),
		"p50_ms": snappedf(p50_ms, 0.01),
		"p95_ms": snappedf(p95_ms, 0.01),
	}


func _set_res(w: int, h: int, scene: Node, scale_val: float) -> void:
	DisplayServer.window_set_size(Vector2i(w, h))
	root.size = Vector2i(w, h)
	scene._apply_ui_settings({"palette_mode": "DEFAULT", "ui_font_scale": scale_val})
	scene._layout_cic_panels()
	if scene._cic_holotable != null and scene._cic_holotable._spotlight != null:
		scene._cic_holotable._spotlight._layout_coach_panel()


func _run() -> void:
	var out_dir := OS.get_environment("S90_OUT_DIR")
	var p_2a := int(OS.get_environment("S90_PORT_2A"))
	var p_2b := int(OS.get_environment("S90_PORT_2B"))
	var p_amb := int(OS.get_environment("S90_PORT_AMB"))
	var p_kf := int(OS.get_environment("S90_PORT_KF"))
	if out_dir.is_empty() or p_2a <= 0 or p_2b <= 0 or p_amb <= 0 or p_kf <= 0:
		push_error("Missing S90 environment ports or out_dir")
		quit(2)
		return

	DirAccess.make_dir_recursive_absolute(out_dir)
	DisplayServer.window_set_mode(DisplayServer.WINDOW_MODE_WINDOWED)
	DisplayServer.window_set_size(Vector2i(1920, 1080))
	root.size = Vector2i(1920, 1080)

	var scene := HelmScene.new()
	scene.set_meta("disable_autostart", true)
	root.add_child(scene)
	await _wait_frames(4)
	if scene._main_menu != null:
		scene._main_menu.visible = false

	var report := {"captures": {}, "perf": {}, "checks": {}}

	# 1. Lesson 2A (tactical_lesson_01): Coach Strip + Probe Spotlight + Recon Probe & Heat Flare
	if not await _connect_wait(scene, p_2a):
		push_error("Failed connecting to tactical_lesson_01")
		quit(3)
		return
	scene._send("claim", {"seat": "tactical"})
	await _wait_frames(15)
	var ser2a := int((scene._buffer.latest.get("tactical", {}) as Dictionary).get("serial", 1))
	scene._send("tactical", {"action": "check_in", "serial": ser2a})
	await _wait_frames(30)
	if not scene._cic_holotable.visible:
		scene._toggle_holotable()
	_set_res(1920, 1080, scene, 1.0)
	scene._cic_holotable.holotable.orbit_by(0.45, -0.06)
	# Launch a live Recon Probe toward the heat flare and verify coach spotlight!
	var flares2a: Array = scene._buffer.latest.get("thermal_flares", []) if scene._buffer.latest.get("thermal_flares") is Array else []
	if not flares2a.is_empty() and flares2a[0] is Dictionary:
		scene._send("ops", {"action": "launch_probe", "params": {"flare_id": str((flares2a[0] as Dictionary).get("id", ""))}})
	await _wait_frames(20)
	report["captures"]["lesson2a_1080p"] = await _capture(out_dir, "s90_lesson2a_coach_probe_1920x1080.png")
	report["perf"]["cic_lesson2a_1080p"] = await _bench_1080p()
	report["checks"]["lesson2a_coach_visible"] = scene._cic_holotable._spotlight.visible
	report["checks"]["lesson2a_probe_count"] = int(scene._cic_holotable.holotable.probe_render_count)

	# 2. Lesson 2B (tactical_weapons_01): Coach Strip + Spotlight on Weapons Deck + Missiles/Torpedoes/Rail
	if not await _connect_wait(scene, p_2b):
		push_error("Failed connecting to tactical_weapons_01")
		quit(4)
		return
	scene._send("claim", {"seat": "tactical"})
	await _wait_frames(15)
	if not scene._cic_holotable.visible:
		scene._toggle_holotable()
	scene._set_selected_target("drone_bravo")
	scene._send("ops", {"action": "designate", "params": {"target_id": "drone_bravo"}})
	# Wait for solid lock (~1.2s)
	var t_lk := Time.get_ticks_usec()
	while float(Time.get_ticks_usec() - t_lk) / 1e6 < 4.0:
		var fc_d: Dictionary = scene._buffer.latest.get("fire_control", {}) if scene._buffer.latest.get("fire_control") is Dictionary else {}
		if str(fc_d.get("state", "")) == "LOCKED":
			break
		await process_frame
	scene._send("ops", {"action": "target_subsystem", "params": {"subsystem": "drive_a"}})
	await _wait_frames(15)
	_set_res(1920, 1080, scene, 1.0)
	scene._cic_holotable.holotable.orbit_by(0.35, -0.05)
	await _wait_frames(10)
	# Capture Beat 2 with pulsing spotlight pointing directly at Missiles button!
	report["captures"]["lesson2b_1080p"] = await _capture(out_dir, "s90_lesson2b_weapons_coach_1920x1080.png")
	# Fire a live 2x missile ripple and capture at 1280x760 1.45x max text scale!
	scene._send("ops", {"action": "launch_salvo", "params": {"target_id": "drone_bravo", "count": 2}})
	await _wait_frames(18)
	_set_res(1280, 760, scene, 1.45)
	await _wait_frames(8)
	report["captures"]["lesson2b_1280_145x"] = await _capture(out_dir, "s90_lesson2b_weapons_coach_1280x760_145x.png")
	_set_res(1920, 1080, scene, 1.0)
	await _wait_frames(6)
	report["perf"]["cic_lesson2b_1080p"] = await _bench_1080p()
	report["checks"]["lesson2b_coach_visible"] = scene._cic_holotable._spotlight.visible

	# 3. Ceres Shadow Ambush (probe_ambush_01): Asteroid occlusion blind shadow + flanking Recon Probe
	if not await _connect_wait(scene, p_amb):
		push_error("Failed connecting to probe_ambush_01")
		quit(5)
		return
	scene._send("claim", {"seat": "helm"})
	scene._send("claim", {"seat": "ops"})
	await _wait_frames(12)
	if not scene._cic_holotable.visible:
		scene._toggle_holotable()
	_set_res(1920, 1080, scene, 1.0)
	scene._cic_holotable.holotable.orbit_by(0.50, -0.10)
	scene._cic_holotable.holotable.zoom_smooth(-3.0)
	# Launch flanking probe past asteroid shoulder & let it coast out into visible 3D space
	scene._send("ops", {"action": "launch_probe", "params": {"dir_world": [0.74, 0.67, 0.0]}})
	var t_prb := Time.get_ticks_usec()
	while float(Time.get_ticks_usec() - t_prb) / 1e6 < 4.5:
		if int(scene._cic_holotable.holotable.probe_render_count) >= 1 and float(Time.get_ticks_usec() - t_prb) / 1e6 >= 2.5:
			break
		await process_frame
	report["captures"]["ambush_1080p"] = await _capture(out_dir, "s90_ambush_probe_asteroid_1920x1080.png")
	report["perf"]["cic_ambush_probes_1080p"] = await _bench_1080p()
	report["checks"]["ambush_probe_count"] = int(scene._cic_holotable.holotable.probe_render_count)

	# 4. Knife Fight (knife_fight_01): Busy combat VFX + Recon Probe + full 4-Group Weapons Deck
	if not await _connect_wait(scene, p_kf):
		push_error("Failed connecting to knife_fight_01")
		quit(6)
		return
	scene._send("claim", {"seat": "helm"})
	scene._send("claim", {"seat": "ops"})
	await _wait_frames(10)
	if not scene._cic_holotable.visible:
		scene._toggle_holotable()
	_set_res(1920, 1080, scene, 1.0)
	scene._set_selected_target("corsair_raider")
	scene._send("ops", {"action": "sensor_ping", "params": {}})
	scene._send("ops", {"action": "launch_probe", "params": {"target_id": "corsair_raider"}})
	scene._send("ops", {"action": "launch_countermeasure", "params": {}})
	scene._send("ops", {"action": "fire_forward", "params": {}})
	scene._send("ops", {"action": "designate", "params": {"target_id": "corsair_raider"}})
	scene._send("ops", {"action": "target_subsystem", "params": {"subsystem": "reactor"}})
	await _wait_frames(18)
	scene._cic_holotable.trigger_cic_event({"reason": "target_subsystem_hit", "target_id": "corsair_raider", "subsystem": "reactor", "precision": true})
	await _wait_frames(6)
	report["captures"]["knifefight_1080p"] = await _capture(out_dir, "s90_knifefight_weapons_deck_1920x1080.png")
	report["perf"]["cic_knifefight_busy_1080p"] = await _bench_1080p()
	_set_res(1280, 760, scene, 1.45)
	await _wait_frames(8)
	report["captures"]["knifefight_1280_145x"] = await _capture(out_dir, "s90_knifefight_1280x760_145x.png")
	report["checks"]["knifefight_probe_count"] = int(scene._cic_holotable.holotable.probe_render_count)

	var f := FileAccess.open(out_dir.path_join("gpu_report.json"), FileAccess.WRITE)
	f.store_string(JSON.stringify(report, "\t"))
	f.close()
	print("S90_GPU_REPORT:" + JSON.stringify(report))
	scene._link.disconnect_link()
	quit(0)
