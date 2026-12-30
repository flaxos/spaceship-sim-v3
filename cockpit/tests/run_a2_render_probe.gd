extends SceneTree
## Sample frame cadence through the ordinary Helm scene and Persistent Universe Main Menu.

const SAMPLE_SECONDS := 20.0

var _frame_ms: Array[float] = []
var _gpu_ms: Array[float] = []
var _last_frame_usec := 0
var _live := {"updates": 0, "dock": "", "error": "", "sim_seconds": 0.0}


func _initialize() -> void:
	call_deferred("_run")


func _run() -> void:
	var url := OS.get_environment("SOL_A2_NATIVE_URL")
	var token := OS.get_environment("SOL_A2_NATIVE_TOKEN")
	if DisplayServer.get_name().to_lower() == "headless" or not url.begins_with("http://127.0.0.1:") or token.is_empty():
		_fail("Requires a real display and disposable loopback credentials")
		return
	var scene_path := str(ProjectSettings.get_setting("application/run/main_scene"))
	if change_scene_to_file(scene_path) != OK:
		_fail("Could not open normal entry scene")
		return
	await process_frame
	await process_frame
	var helm := current_scene
	var menu: Control = helm._main_menu
	helm._pu_client.state_updated.connect(func(state: Dictionary) -> void:
		_live.updates += 1
		_live.dock = str(state.get("docked_station_id", ""))
		_live.error = str(state.get("auth_error", ""))
		_live.sim_seconds = float(state.get("sim_time_s", 0.0))
	)
	menu.select_tab("persistent")
	menu._pu_url_edit.text = url
	menu._pu_url_edit.text_changed.emit(url)
	menu._pu_tok_edit.text = token
	menu._pu_ship_edit.text = "hesper_01"
	menu.trigger_launch()

	var deadline := Time.get_ticks_msec() + 12000
	while _live.dock != "ceres_low_depot" and _live.error.is_empty() and Time.get_ticks_msec() < deadline:
		await process_frame
	var cic: Control = helm._cic_holotable
	if _live.dock != "ceres_low_depot" or not cic.visible or not cic.orbital_panel.visible:
		_fail("Expected authenticated Orbital view at Ceres Low Depot")
		return
	RenderingServer.viewport_set_measure_render_time(root.get_viewport_rid(), true)
	var orbital := await _sample()
	var orbital_time: float = cic.orbital_panel._state["sim_time_s"]
	cic._bridge_btn.pressed.emit()
	await process_frame
	if cic.visible or not helm._pu_client.active:
		_fail("Expected live 3D bridge after pressing the Orbital bridge button")
		return
	var bridge := await _sample()
	if float(cic.orbital_panel._state["sim_time_s"]) != orbital_time:
		_fail("Hidden Orbital panel refreshed while the bridge was open")
		return
	helm.set_pu_context("ORBITAL")
	if not cic.orbital_panel.is_visible_in_tree() or float(cic.orbital_panel._state["sim_time_s"]) != _live.sim_seconds:
		_fail("Reopened Orbital panel must immediately show the latest live snapshot")
		return
	if orbital.frame_intervals == 0 or bridge.frame_intervals == 0 \
		or orbital.state_updates == 0 or bridge.state_updates == 0 or not _live.error.is_empty():
		_fail("Expected rendered frames and live state updates in both views")
		return
	print("SOL_A2_RENDER ", JSON.stringify({
		"display": DisplayServer.get_name(),
		"resolution": [root.size.x, root.size.y],
		"vsync_mode": DisplayServer.window_get_vsync_mode(),
		"gpu": RenderingServer.get_video_adapter_name(),
		"driver_version": RenderingServer.get_video_adapter_api_version(),
		"engine": Engine.get_version_info().string,
		"orbital": orbital,
		"bridge": bridge,
	}))
	quit()


func _sample() -> Dictionary:
	await create_timer(5.0).timeout
	_frame_ms.clear()
	_gpu_ms.clear()
	_last_frame_usec = 0
	var updates: int = _live.updates
	var started := Time.get_ticks_usec()
	RenderingServer.frame_post_draw.connect(_on_draw)
	await create_timer(SAMPLE_SECONDS).timeout
	RenderingServer.frame_post_draw.disconnect(_on_draw)
	var wall_s := (Time.get_ticks_usec() - started) / 1000000.0
	_frame_ms.sort()
	_gpu_ms.sort()
	return {
		"wall_s": wall_s,
		"frame_intervals": _frame_ms.size(),
		"state_updates": _live.updates - updates,
		"p50_ms": _quantile(_frame_ms, 0.50),
		"p95_ms": _quantile(_frame_ms, 0.95),
		"p99_ms": _quantile(_frame_ms, 0.99),
		"max_ms": _quantile(_frame_ms, 1.0),
		"viewport_gpu_p95_ms": _quantile(_gpu_ms, 0.95),
	}


func _on_draw() -> void:
	var now := Time.get_ticks_usec()
	if _last_frame_usec:
		_frame_ms.append((now - _last_frame_usec) / 1000.0)
	_last_frame_usec = now
	_gpu_ms.append(RenderingServer.viewport_get_measured_render_time_gpu(root.get_viewport_rid()))


func _quantile(samples: Array[float], rank: float) -> float:
	if samples.is_empty():
		return 0.0
	return samples[ceili(samples.size() * rank) - 1]


func _fail(message: String) -> void:
	push_error(message)
	quit(1)
