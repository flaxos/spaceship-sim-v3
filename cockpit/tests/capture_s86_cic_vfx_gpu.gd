extends SceneTree
## Sprint 86 Live RTX 3060 GPU Capture: Smooth CIC Motion, 3D Combat VFX (Railgun, LIDAR Sweep,
## Countermeasures, Hit/Kill Popups) & Quick-Ping Popup at 1920x1080 and 1280x760.

const HelmScene = preload("res://helm.gd")


func _init() -> void:
	call_deferred("_run")


func _wait_frames(n: int) -> void:
	for _i in range(n):
		await process_frame


func _capture(out_dir: String, name: String) -> bool:
	await RenderingServer.frame_post_draw
	var img := root.get_texture().get_image()
	return img.save_png(out_dir.path_join(name)) == OK


func _run() -> void:
	var out_dir := OS.get_environment("S86_OUT_DIR")
	var port := int(OS.get_environment("S86_BUSY_PORT"))
	if out_dir.is_empty() or port <= 0:
		push_error("Missing S86_OUT_DIR or S86_BUSY_PORT")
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
	scene._link.connect_to("127.0.0.1", port)

	var t0 := Time.get_ticks_usec()
	while float(Time.get_ticks_usec() - t0) / 1e6 < 10.0:
		if scene._link.online and int(scene._buffer.latest.get("tick", 0)) >= 10:
			break
		await process_frame

	scene._send("claim", {"seat": "helm"})
	scene._send("claim", {"seat": "ops"})
	scene._send("arm", {"armed": true})
	await _wait_frames(8)

	# Open Full-Screen CIC and orbit for clear 3D perspective
	scene._set_selected_target("corsair_raider")
	scene._toggle_holotable()
	await _wait_frames(8)
	var cic: Control = scene._cic_holotable
	var h: Control = cic.holotable
	h.orbit_by(0.45, -0.08)
	await _wait_frames(6)

	# Trigger live authoritative combat & sensor commands on the FlightServer!
	scene._send("ops", {"action": "sensor_ping", "params": {}})
	scene._send("ops", {"action": "launch_countermeasure", "params": {}})
	scene._send("ops", {"action": "fire_forward", "params": {}})
	scene._send("ops", {"action": "set_pdc_mode", "params": {"mode": "INTERCEPT"}})
	await _wait_frames(8)

	# Add a hit-confirmation FX & ping ripple on Corsair Raider so the live capture shows full combat clarity
	cic.trigger_cic_event({"reason": "target_subsystem_hit", "target_id": "corsair_raider", "subsystem": "drive_a", "precision": true})
	var tr_c: Dictionary = scene._buffer.latest.get("tracks", {}).get("corsair_raider", {})
	if tr_c.get("position_m") is Array and (tr_c["position_m"] as Array).size() == 3:
		var pa: Array = tr_c["position_m"]
		h.spawn_ping_fx(Vector3(float(pa[0]), float(pa[1]), float(pa[2])), Color("ff9f43"), "PING · CORSAIR")
	await _wait_frames(4)

	var ok1 := await _capture(out_dir, "s86_cic_combat_vfx_1920x1080.png")

	# Open Quick-Ping menu on Corsair Raider via right-click/P flow and capture at 1280x760
	DisplayServer.window_set_size(Vector2i(1280, 760))
	root.size = Vector2i(1280, 760)
	scene._layout_cic_panels()
	await _wait_frames(6)
	cic._open_quick_ping_menu(Vector2(380.0, 290.0), {"kind": "target", "target_id": "corsair_raider"})
	await _wait_frames(4)
	var ok2 := await _capture(out_dir, "s86_cic_quick_ping_1280x760.png")

	var proj_cnt: int = int(h.projectile_render_count)
	var cm_cnt: int = int(h.cm_render_count)
	var pdc_mode := str((scene._buffer.latest.get("pdc", {}) as Dictionary).get("mode", ""))
	print("S86_VFX_CAPTURE:" + JSON.stringify({
		"ok": ok1 and ok2 and pdc_mode == "INTERCEPT",
		"proj_cnt": proj_cnt,
		"cm_cnt": cm_cnt,
		"pdc_mode": pdc_mode,
		"fx_cnt": h._cic_fx.size(),
	}))
	scene._link.disconnect_link()
	quit(0 if (ok1 and ok2 and pdc_mode == "INTERCEPT") else 1)
