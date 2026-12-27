extends SceneTree
## G-03 Headless Godot UI & GLES3 Shader Test: Landscape Android PU Companion HUD (ADR-162).

const MobilePuHud := preload("res://mobile_pu_hud.gd")
const OrbitalTransferPanel := preload("res://orbital_transfer_panel.gd")
const FlightView := preload("res://flight_view.gd")

const SHADERS := [
	"res://shaders/cockpit_glass.gdshader",
	"res://shaders/deep_space_sky.gdshader",
	"res://shaders/epstein_plume.gdshader",
	"res://shaders/planetoid_ring.gdshader",
	"res://shaders/planetoid_surface.gdshader",
	"res://shaders/synthetic_wall.gdshader",
	"res://shaders/ui_glass_panel.gdshader",
	"res://shaders/vfx_particle.gdshader",
]

var _fails := 0
var _checks := 0


func _check(cond: bool, msg: String) -> void:
	_checks += 1
	if not cond:
		_fails += 1
		push_error("[FAIL] " + msg)
		print("[FAIL] " + msg)
	else:
		print("[PASS] " + msg)


func _init() -> void:
	call_deferred("_run")


func _run() -> void:
	# 1. Verify all 8 shaders load cleanly under gl_compatibility
	for sh_path in SHADERS:
		var res := ResourceLoader.load(sh_path)
		var ok_sh := res is Shader and not (res as Shader).code.strip_edges().is_empty()
		_check(ok_sh, "Shader loaded cleanly: %s" % sh_path)
		if res is Shader:
			var smat := ShaderMaterial.new()
			smat.shader = res as Shader
			_check(smat.shader == res, "ShaderMaterial binds %s" % sh_path)

	# Instantiate FlightView and verify mobile performance mode
	var view := FlightView.new()
	root.add_child(view)
	await process_frame
	view.set_mobile_performance_mode(true)
	view.camera_mode = "ORBIT_EXTERIOR"
	_check(view.camera_mode == "ORBIT_EXTERIOR", "FlightView accepts mobile perf mode and ORBIT_EXTERIOR")

	# 2. Config persistence round-trip using isolated user:// path
	var hud := MobilePuHud.new()
	root.add_child(hud)
	var test_cfg := "user://test_g03_pu_mobile_%d.cfg" % OS.get_process_id()
	hud.set_config_path_override(test_cfg)
	var save_rc := hud.save_mobile_config("http://192.168.193.11:8770/", "tok_test_123", "hesper_01", 1.15)
	_check(save_rc == OK, "save_mobile_config returned OK")
	var loaded := hud.load_mobile_config()
	_check(str(loaded.get("server_url", "")) == "http://192.168.193.11:8770", "Config trims trailing slash on server_url")
	_check(str(loaded.get("account_token", "")) == "tok_test_123", "Config round-trips account_token")
	_check(str(loaded.get("ship_id", "")) == "hesper_01", "Config round-trips ship_id")
	_check(absf(float(loaded.get("ui_scale", 0.0)) - 1.15) < 0.001, "Config round-trips ui_scale")
	var abs_cfg := ProjectSettings.globalize_path(test_cfg)
	if FileAccess.file_exists(abs_cfg):
		DirAccess.remove_absolute(abs_cfg)

	# 3. Safe-area inset & non-overlap layout check at 844x390 and 915x412
	var workspace := OrbitalTransferPanel.new()
	root.add_child(workspace)
	hud.bind(null, view, workspace)
	hud.set_active(true, false)
	hud.set_safe_inset_override(48.0, 8.0, 48.0, 12.0)
	hud.update_orbital_state({
		"connected": true,
		"ship_id": "hesper_01",
		"docked_station_id": "ceres_low_gate",
		"frame_id": "BCI:ceres",
		"wallet_cr": 1250.0,
		"cargo_mass_kg": 450.0,
		"cargo_cap_kg": 2000.0,
		"contracts": [{}, {}],
		"crises": {"active_crises": []},
		"comms_summary": {"unread_count": 1},
	})
	hud.update_snapshot({"ship_id": "hesper_01", "main_fuel_kg": 900.0, "dock_state": "HARD_LATCH"}, true)

	for sz in [Vector2(844, 390), Vector2(915, 412)]:
		hud.set_viewport_size_override(sz)
		await process_frame
		await process_frame
		var safe_rect := Rect2(48.0, 8.0, sz.x - 96.0, sz.y - 20.0)
		var btns := hud.get_thumb_buttons()
		_check(btns.size() == 16, "%dx%d has 16 thumb buttons" % [int(sz.x), int(sz.y)])
		var rects: Array[Rect2] = []
		var size_ok := true
		var inside_ok := true
		for b in btns:
			var r := b.get_global_rect()
			if r.size.x < 44.0 or r.size.y < 44.0:
				size_ok = false
			if not safe_rect.grow(1.0).encloses(r):
				inside_ok = false
			rects.push_back(r)
		_check(size_ok, "%dx%d thumb buttons >= 44x44 px" % [int(sz.x), int(sz.y)])
		_check(inside_ok, "%dx%d thumb buttons fit inside safe notch rect" % [int(sz.x), int(sz.y)])
		var overlap_found := false
		for i in range(rects.size()):
			for j in range(i + 1, rects.size()):
				if rects[i].grow(-0.5).intersects(rects[j].grow(-0.5)):
					overlap_found = true
		_check(not overlap_found, "%dx%d thumb buttons do not overlap pairwise" % [int(sz.x), int(sz.y)])

		for key in hud._drawer_btns:
			var tab: Button = hud._drawer_btns[key]
			var rect := tab.get_global_rect()
			_check(rect.size.x >= 44 and rect.size.y >= 44 and safe_rect.encloses(rect), "%s tab fits safe area at %s" % [tab.text, sz])
		for dk in ["ORBITAL", "VOYAGE", "TRADE", "MINING", "SERVICE", "CAREER", "CRISES"]:
			hud._drawer_btns[dk].pressed.emit()
			await process_frame
			await process_frame
			var dr := hud.get_drawer_rect()
			_check(safe_rect.grow(1.0).encloses(dr), "%s %s page fits safe area (%s)" % [sz, dk, dr])
			_check(dr.size.x >= safe_rect.size.x - 1.0, "%s uses the full safe width" % dk)
			_check(not hud._left_cluster.visible and not hud._right_cluster.visible, "%s leaves the cockpit controls on the Cockpit tab" % dk)
			if dk != "MINING":
				var page: Control = workspace._mobile_decks[dk]
				_check(page.is_visible_in_tree() and page.size.x <= dr.size.x, "%s shares the native panel and fits its width (%s)" % [dk, page.size])
		hud._drawer_btns["ORBITAL"].pressed.emit()
		await process_frame
		await process_frame
		_check(workspace._map_canvas.size.x >= safe_rect.size.x - 30.0 and workspace._map_canvas.size.y >= 180.0, "Orbital displays a large map at %s (%s)" % [sz, workspace._map_canvas.size])
		_check(hud.close_page() and hud._right_cluster.visible and hud._left_cluster.visible, "Back restores cockpit flight controls")

		# Check CONNECT modal fits inside safe rect
		hud.open_drawer("CONNECT")
		await process_frame
		await process_frame
		var cm := hud._connect_modal.get_global_rect()
		_check(hud._connect_modal.visible and safe_rect.grow(1.0).encloses(cm), "%dx%d CONNECT modal fits inside safe rect" % [int(sz.x), int(sz.y)])
		hud.show_connect_screen(false)
		await process_frame

	# 4. Touch gestures: 1-finger orbit drag, 2-finger pinch zoom, double-tap target lock
	hud.set_viewport_size_override(Vector2(844, 390))
	await process_frame
	var yaw0 := view.orbit_yaw
	var pitch0 := view.orbit_pitch
	var t0 := InputEventScreenTouch.new()
	t0.index = 0
	t0.pressed = true
	t0.position = Vector2(420, 195)
	hud.handle_touch_event(t0)

	var d0 := InputEventScreenDrag.new()
	d0.index = 0
	d0.position = Vector2(460, 175)
	d0.relative = Vector2(40, -20)
	var handled_drag := hud.handle_touch_event(d0)
	_check(handled_drag, "1-finger drag consumed in center viewport")
	_check(absf(view.orbit_yaw - yaw0) > 0.001 and absf(view.orbit_pitch - pitch0) > 0.001, "1-finger drag updates orbit_yaw & orbit_pitch")

	var zoom0 := view.orbit_zoom_scale
	var t1 := InputEventScreenTouch.new()
	t1.index = 1
	t1.pressed = true
	t1.position = Vector2(520, 195)
	hud.handle_touch_event(t1)
	var d1 := InputEventScreenDrag.new()
	d1.index = 1
	d1.position = Vector2(580, 195)
	d1.relative = Vector2(60, 0)
	var handled_pinch := hud.handle_touch_event(d1)
	_check(handled_pinch and absf(view.orbit_zoom_scale - zoom0) > 0.001, "2-finger pinch updates orbit_zoom_scale")

	# Release fingers before double-tap
	for idx in [0, 1]:
		var rel_t := InputEventScreenTouch.new()
		rel_t.index = idx
		rel_t.pressed = false
		rel_t.position = Vector2(420, 195)
		hud.handle_touch_event(rel_t)

	var double_tap_fired := [false]
	var pdc_modes: Array[String] = []
	hud.action_requested.connect(func(aid: String, payload: Dictionary) -> void:
		if aid == "double_tap_lock":
			double_tap_fired[0] = true
		elif aid == "pdc_mode":
			pdc_modes.push_back(str(payload.get("mode", "")))
	)
	var dt1 := InputEventScreenTouch.new()
	dt1.index = 0
	dt1.pressed = true
	dt1.position = Vector2(420, 195)
	hud.handle_touch_event(dt1)
	var dtr1 := InputEventScreenTouch.new()
	dtr1.index = 0
	dtr1.pressed = false
	dtr1.position = Vector2(420, 195)
	hud.handle_touch_event(dtr1)
	var dt2 := InputEventScreenTouch.new()
	dt2.index = 0
	dt2.pressed = true
	dt2.position = Vector2(422, 196)
	var dt_handled := hud.handle_touch_event(dt2)
	_check(dt_handled and double_tap_fired[0], "Double-tap emits double_tap_lock signal")

	# 5. PDC cycle emits authoritative simulation modes (never AUTO)
	for _i in range(4):
		hud._dispatch_thumb("pdc_cycle")
	_check(pdc_modes == ["INTERCEPT", "STRAFE", "BOTH", "HOLD"], "PDC cycle uses authoritative modes: %s" % str(pdc_modes))

	print("G-03 CHECKS=%d FAILS=%d" % [_checks, _fails])
	if _fails == 0:
		print("G-03 MOBILE PU COMPANION UI PASS")
	quit(1 if _fails > 0 else 0)
