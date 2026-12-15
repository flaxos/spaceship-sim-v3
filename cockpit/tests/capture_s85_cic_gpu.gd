extends SceneTree
## Sprint 85 Live RTX 3060 GPU Visual Capture & Uncapped Frame-Time Benchmark.
## Connects the real Helm cockpit scene to live FlightServer --wire-v3 instances for:
##   1. Calm non-combat (`shakedown_00`): 1280x760 & 1920x1080 at 1.00x & 1.45x + uncapped perf vs cockpit baseline
##   2. Tactical Lesson (`tactical_lesson_01`): auto-open CIC, distant thermal flare, LIDAR resolution, frozen LAST KNOWN track
##   3. Busy encounter (`knife_fight_01`): 1280x760 & 1920x1080 at 1.00x & 1.45x + uncapped perf vs cockpit baseline

const HelmScene = preload("res://helm.gd")

var _out_dir := ""
var _calm_port := 0
var _tac_port := 0
var _busy_port := 0
var _results: Dictionary = {"captures": [], "perf": {}, "checks": [], "errors": []}


func _parse_args() -> void:
	_out_dir = OS.get_environment("S85_OUT_DIR")
	_calm_port = int(OS.get_environment("S85_CALM_PORT")) if not OS.get_environment("S85_CALM_PORT").is_empty() else 0
	_tac_port = int(OS.get_environment("S85_TAC_PORT")) if not OS.get_environment("S85_TAC_PORT").is_empty() else 0
	_busy_port = int(OS.get_environment("S85_BUSY_PORT")) if not OS.get_environment("S85_BUSY_PORT").is_empty() else 0


func _init() -> void:
	call_deferred("_run")


func _rec(ok: bool, msg: String) -> void:
	_results["checks"].push_back({"ok": ok, "msg": msg})
	if not ok:
		_results["errors"].push_back(msg)
		push_error("S85 GPU PROOF FAIL: " + msg)


func _set_window(res: Vector2i, scene: Node, scale_val: float) -> void:
	DisplayServer.window_set_size(res)
	root.size = res
	if scene != null and scene.has_method("_apply_ui_settings"):
		scene._apply_ui_settings({"palette_mode": "DEFAULT", "ui_font_scale": scale_val, "graphics_tier": "high"})
	if scene != null and scene.has_method("_layout_cic_panels"):
		scene._layout_cic_panels()
	if scene != null and scene.has_method("_sync_cic_panels"):
		scene._sync_cic_panels()


func _wait_frames(n: int) -> void:
	for _i in range(n):
		await process_frame


func _capture_png(filename: String) -> void:
	await RenderingServer.frame_post_draw
	var img := root.get_texture().get_image()
	var full_path := _out_dir.path_join(filename)
	var err := img.save_png(full_path)
	_rec(err == OK, "Saved GPU capture %s (%dx%d)" % [filename, img.get_width(), img.get_height()])
	_results["captures"].push_back({"file": filename, "w": img.get_width(), "h": img.get_height()})


func _wait_for_snapshot(scene: Node, min_tick: int = 1, timeout_s: float = 10.0) -> bool:
	var t0 := Time.get_ticks_usec()
	while float(Time.get_ticks_usec() - t0) / 1e6 < timeout_s:
		var snap: Dictionary = scene._buffer.latest
		if not snap.is_empty() and int(snap.get("tick", -1)) >= min_tick and scene._link.online:
			return true
		await process_frame
	return false


func _bench_uncapped(label: String, frames: int = 140, warmup: int = 28) -> Dictionary:
	DisplayServer.window_set_vsync_mode(DisplayServer.VSYNC_DISABLED)
	Engine.max_fps = 0
	RenderingServer.viewport_set_measure_render_time(root.get_viewport_rid(), true)
	await _wait_frames(warmup)
	var dts: Array[float] = []
	var gpu_sum := 0.0
	var cpu_sum := 0.0
	var prev_us := Time.get_ticks_usec()
	for _i in range(frames):
		await process_frame
		var now_us := Time.get_ticks_usec()
		dts.push_back(float(now_us - prev_us) / 1000.0)
		prev_us = now_us
		gpu_sum += RenderingServer.viewport_get_measured_render_time_gpu(root.get_viewport_rid())
		cpu_sum += RenderingServer.viewport_get_measured_render_time_cpu(root.get_viewport_rid())
	dts.sort()
	var total_ms := 0.0
	for d in dts:
		total_ms += d
	var avg_ms := total_ms / maxf(1.0, float(dts.size()))
	var p50_ms := dts[int(dts.size() * 0.50)]
	var p95_ms := dts[mini(dts.size() - 1, int(dts.size() * 0.95))]
	var max_ms := dts[dts.size() - 1]
	var stats := {
		"label": label,
		"frames": frames,
		"avg_ms": snappedf(avg_ms, 0.01),
		"p50_ms": snappedf(p50_ms, 0.01),
		"p95_ms": snappedf(p95_ms, 0.01),
		"max_ms": snappedf(max_ms, 0.01),
		"fps": snappedf(1000.0 / maxf(0.01, avg_ms), 0.1),
		"gpu_ms": snappedf(gpu_sum / float(frames), 0.02),
		"cpu_ms": snappedf(cpu_sum / float(frames), 0.02),
	}
	_results["perf"][label] = stats
	return stats


func _spawn_helm(port: int) -> Node:
	var scene := HelmScene.new()
	scene.set_meta("disable_autostart", true)
	root.add_child(scene)
	await _wait_frames(3)
	if scene._main_menu != null:
		scene._main_menu.visible = false
	scene._link.connect_to("127.0.0.1", port)
	return scene


func _run() -> void:
	_parse_args()
	if _out_dir.is_empty():
		push_error("Missing --out-dir")
		quit(2)
		return
	DirAccess.make_dir_recursive_absolute(_out_dir)
	DisplayServer.window_set_mode(DisplayServer.WINDOW_MODE_WINDOWED)

	# ------------------------------------------------------------------
	# 1. CALM NON-COMBAT (`shakedown_00`): perf baseline + 4 matched captures
	# ------------------------------------------------------------------
	if _calm_port > 0:
		var s_calm := await _spawn_helm(_calm_port)
		_rec(await _wait_for_snapshot(s_calm, 5, 10.0), "Connected live native cockpit to shakedown_00")
		# Claim helm & switch shakedown to QUALIFIED so full CIC opens in calm flight
		s_calm._send("claim", {"seat": "helm"})
		s_calm._send("shakedown", {"action": "set_mode", "mode": "QUALIFIED"})
		await _wait_frames(15)
		_set_window(Vector2i(1920, 1080), s_calm, 1.0)
		await _wait_frames(8)
		var calm_cockpit := await _bench_uncapped("cockpit_calm_1080p")

		# Open full-screen CIC, inspect Buoy Beta (elevated moving POI), measure uncapped CIC perf
		s_calm._toggle_holotable()
		await _wait_frames(8)
		_rec(s_calm._cic_holotable.visible, "shakedown_00 opens Full-Screen CIC cleanly")
		s_calm._set_selected_target("buoy_beta")
		s_calm._cic_holotable.holotable.orbit_by(0.32, -0.06)
		await _wait_frames(8)
		var calm_cic := await _bench_uncapped("cic_calm_1080p")
		print("PERF calm_cockpit=%s calm_cic=%s" % [str(calm_cockpit), str(calm_cic)])

		# 4 matched captures: 1920x1080 (1.00x, 1.45x) and 1280x760 (1.00x, 1.45x)
		_set_window(Vector2i(1920, 1080), s_calm, 1.0)
		await _wait_frames(8)
		await _capture_png("calm_shakedown_1920x1080_scale100.png")

		_set_window(Vector2i(1920, 1080), s_calm, 1.45)
		await _wait_frames(8)
		await _capture_png("calm_shakedown_1920x1080_scale145.png")

		_set_window(Vector2i(1280, 760), s_calm, 1.0)
		await _wait_frames(8)
		await _capture_png("calm_shakedown_1280x760_scale100.png")

		_set_window(Vector2i(1280, 760), s_calm, 1.45)
		await _wait_frames(8)
		await _capture_png("calm_shakedown_1280x760_scale145.png")

		# Return to Helm smoothly and verify seat & cockpit view intact
		s_calm._toggle_holotable()
		await _wait_frames(6)
		_rec(not s_calm._cic_holotable.visible and not s_calm._view._cic_obscured, "shakedown_00 returns cleanly to Helm cockpit")
		s_calm._link.disconnect_link()
		s_calm.queue_free()
		await _wait_frames(4)

	# ------------------------------------------------------------------
	# 2. TACTICAL LESSON (`tactical_lesson_01`): auto-CIC, distant flare, LIDAR, frozen LAST KNOWN
	# ------------------------------------------------------------------
	if _tac_port > 0:
		var s_tac := await _spawn_helm(_tac_port)
		_rec(await _wait_for_snapshot(s_tac, 20, 10.0), "Connected live native cockpit to tactical_lesson_01")
		await _wait_frames(10)
		_rec(s_tac._cic_holotable.visible, "tactical_lesson_01 auto-opens Full-Screen CIC command view")
		s_tac._send("claim", {"seat": "tactical"})
		await _wait_frames(10)
		var tac0: Dictionary = s_tac._buffer.latest.get("tactical", {})
		s_tac._send_tactical("check_in", int(tac0.get("serial", 0)))
		await _wait_frames(12)

		# Step 2 capture: distant amber Heat Flare cone + Freighter Vesper + uncertain Drone Alpha + Shadow Probe 01
		_set_window(Vector2i(1920, 1080), s_tac, 1.0)
		var fls: Variant = s_tac._buffer.latest.get("thermal_flares", [])
		_rec(fls is Array and (fls as Array).size() >= 1, "tactical_lesson_01 displays live distant thermal flare in CIC")
		if fls is Array and (fls as Array).size() >= 1:
			var fid := str(((fls as Array)[0] as Dictionary).get("id", "flare_1"))
			s_tac._cic_holotable._selected_flare_id = fid
			s_tac._cic_holotable.holotable.selected_flare_id = fid
			s_tac._cic_holotable.holotable.zoom_smooth(-2.0)
		await _wait_frames(10)
		await _capture_png("tactical_lesson_flare_1920x1080_scale100.png")

		# Advance Step 2 -> Step 3 -> Step 4 (Shadow Probe 01 drops cold into frozen LAST KNOWN!)
		var tac2: Dictionary = s_tac._buffer.latest.get("tactical", {})
		s_tac._send_tactical("pick_vesper", int(tac2.get("serial", 0)))
		await _wait_frames(10)
		# Focus Shadow Probe 01 BEFORE it drops cold so we capture the live LOST_HOLD banner + frozen marker!
		s_tac._cic_holotable._selected_flare_id = ""
		s_tac._set_selected_target("shadow_probe_01")
		s_tac._cic_holotable.holotable.focus_contact("shadow_probe_01", true)
		await _wait_frames(6)
		var tac3: Dictionary = s_tac._buffer.latest.get("tactical", {})
		s_tac._send_tactical("scan_and_lock", int(tac3.get("serial", 0)))
		var t_wait := Time.get_ticks_usec()
		while float(Time.get_ticks_usec() - t_wait) / 1e6 < 6.0:
			if int(s_tac._buffer.latest.get("tactical", {}).get("step", 0)) >= 4:
				break
			await process_frame
		await _wait_frames(10)
		_rec(int(s_tac._buffer.latest.get("tactical", {}).get("step", 0)) == 4, "tactical_lesson_01 reached Step 4 (Lost Track & Defensive Status)")
		_rec(s_tac._cic_holotable.holotable.focus_kind == "LOST_HOLD", "Focused Shadow Probe 01 held camera stably in LOST_HOLD when going cold")
		await _capture_png("tactical_lesson_lost_1920x1080_scale100.png")

		s_tac._link.disconnect_link()
		s_tac.queue_free()
		await _wait_frames(4)

	# ------------------------------------------------------------------
	# 3. BUSY ENCOUNTER (`knife_fight_01`): perf baseline + 4 matched captures
	# ------------------------------------------------------------------
	if _busy_port > 0:
		var s_busy := await _spawn_helm(_busy_port)
		_rec(await _wait_for_snapshot(s_busy, 5, 10.0), "Connected live native cockpit to knife_fight_01")
		s_busy._send("claim", {"seat": "helm"})
		s_busy._send("claim", {"seat": "ops"})
		# Wait for Corsair Raider's opening tracking cue (~4.5s) so battle picture is busy & active
		var waited := await _wait_for_snapshot(s_busy, 275, 12.0)
		_rec(waited, "knife_fight_01 reached active opening cue (tick >= 275)")
		s_busy._set_selected_target("corsair_raider")
		_set_window(Vector2i(1920, 1080), s_busy, 1.0)
		await _wait_frames(8)
		var busy_cockpit := await _bench_uncapped("cockpit_busy_1080p")

		# Open CIC, orbit slightly for clear 3D depth of Corsair Raider + flanking Jackal Skiff + Valkyrie Relay
		s_busy._toggle_holotable()
		await _wait_frames(8)
		s_busy._cic_holotable.holotable.orbit_by(0.42, -0.05)
		await _wait_frames(8)
		var busy_cic := await _bench_uncapped("cic_busy_1080p")
		print("PERF busy_cockpit=%s busy_cic=%s" % [str(busy_cockpit), str(busy_cic)])

		_set_window(Vector2i(1920, 1080), s_busy, 1.0)
		await _wait_frames(8)
		await _capture_png("busy_knifefight_1920x1080_scale100.png")

		_set_window(Vector2i(1920, 1080), s_busy, 1.45)
		await _wait_frames(8)
		await _capture_png("busy_knifefight_1920x1080_scale145.png")

		_set_window(Vector2i(1280, 760), s_busy, 1.0)
		await _wait_frames(8)
		await _capture_png("busy_knifefight_1280x760_scale100.png")

		_set_window(Vector2i(1280, 760), s_busy, 1.45)
		await _wait_frames(8)
		await _capture_png("busy_knifefight_1280x760_scale145.png")

		s_busy._link.disconnect_link()
		s_busy.queue_free()
		await _wait_frames(4)

	var rf := FileAccess.open(_out_dir.path_join("gpu_report.json"), FileAccess.WRITE)
	if rf != null:
		rf.store_string(JSON.stringify(_results, "\t"))
		rf.close()

	var ok_all: bool = (_results["errors"] as Array).is_empty()
	print("S85_GPU_PROOF:" + JSON.stringify({"ok": ok_all, "captures": (_results["captures"] as Array).size(), "perf": _results["perf"], "errors": _results["errors"]}))
	quit(0 if ok_all else 1)
