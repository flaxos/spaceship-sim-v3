extends SceneTree
## FB-01 · Expanse Hard Flip & Burn ("On My Mark") native Godot UI, hotkey, panel & HUD test (ADR-108).

const HelmNavPanel = preload("res://helm_nav_panel.gd")
const ReadoutLabels = preload("res://readout_labels.gd")

var failures: Array[String] = []


func _initialize() -> void:
	call_deferred("run")


func check(ok: bool, msg: String) -> void:
	if not ok:
		failures.append(msg)


func _key_ev(code: Key, shift_on: bool = false, alt_on: bool = false) -> InputEventKey:
	var ev := InputEventKey.new()
	ev.keycode = code
	ev.physical_keycode = code
	ev.pressed = true
	ev.shift_pressed = shift_on
	ev.alt_pressed = alt_on
	return ev


func _base_snapshot(mode: String, phase: String, countdown_s: float = 0.0, persistent: bool = false) -> Dictionary:
	var snap := {
		"v": 4 if persistent else 3,
		"persistent_mode": persistent,
		"epoch": "fb01",
		"ship_id": "hesper_01" if persistent else "lab_ship",
		"fixture": "persistent_universe" if persistent else "expanse_transit_01",
		"revision": 42,
		"tick": 120,
		"armed": true,
		"owner": "p1",
		"held_seats": ["helm", "engineering", "ops", "command"],
		"seat_owners": {"helm": "p1"},
		"hud_bus_online": true,
		"sas_enabled": true,
		"juice_doses": 3,
		"juice_active": false,
		"heading_deg": 45.0,
		"pitch_deg": 0.0,
		"roll_deg": 0.0,
		"range_m": 1200.0,
		"speed_mps": 95.0,
		"closing_mps": 95.0,
		"delivered": 0.0,
		"requested": 0.0,
		"available": 1.0,
		"drive_temp_k": 320.0,
		"t_warn_k": 750.0,
		"t_trip_k": 900.0,
		"main_fuel_kg": 900.0,
		"main_fuel_cap_kg": 1000.0,
		"rcs_fuel_kg": 110.0,
		"rcs_fuel_cap_kg": 120.0,
		"remaining_dv_mps": 2400.0,
		"assist_mode": mode,
		"assist_phase": phase,
		"target_id": "",
		"eta_s": 5.2,
		"reasons": [],
	}
	if countdown_s > 0.0:
		snap["hard_flip_countdown_s"] = countdown_s
	return snap


func run() -> void:
	# 1. ReadoutLabels humanization
	check(ReadoutLabels.text("HARD_FLIP_BURN") == "Hard flip & burn", "ReadoutLabels HARD_FLIP_BURN")
	check(ReadoutLabels.text("BRACE") == "Brace for flip", "ReadoutLabels BRACE")
	check(ReadoutLabels.text("HARD_FLIP") == "Combat flip", "ReadoutLabels HARD_FLIP")
	check(ReadoutLabels.text("HARD_BURN") == "Hard burn", "ReadoutLabels HARD_BURN")
	check(ReadoutLabels.text("RCS_TRIM") == "RCS trim", "ReadoutLabels RCS_TRIM")

	# 2. HelmNavPanel button signals, dynamic MARK NOW! label & 226 px rail fit at 1.0x & 1.45x HIGH_CONTRAST
	root.size = Vector2i(1280, 760)
	await process_frame
	var nav := HelmNavPanel.new()
	root.add_child(nav)
	nav.size = Vector2(226.0, 420.0)
	await process_frame

	var got_cd: Array[float] = []
	nav.hard_flip_requested.connect(func(cd: float) -> void: got_cd.append(cd))
	check(nav._hard_flip_btn != null and nav._arm_flip_btn != null, "HelmNavPanel must expose FLIP & BURN and ARM 3s buttons")
	nav._hard_flip_btn.pressed.emit()
	nav._arm_flip_btn.pressed.emit()
	check(got_cd.size() == 2 and is_equal_approx(got_cd[0], 0.0) and is_equal_approx(got_cd[1], 3.0),
		"HelmNavPanel hard_flip_requested must emit 0.0 and 3.0, got %s" % str(got_cd))

	nav.update_state(_base_snapshot("HARD_FLIP_BURN", "BRACE", 2.4))
	check(nav._hard_flip_btn.text.begins_with("MARK NOW!"), "FLIP & BURN button must switch to MARK NOW! during BRACE, got '%s'" % nav._hard_flip_btn.text)
	nav.update_state(_base_snapshot("HARD_FLIP_BURN", "HARD_FLIP", 0.0))
	check(nav._hard_flip_btn.text == "FLIP & BURN", "Button must restore to FLIP & BURN after BRACE")

	for pair in [[1.0, "DEFAULT"], [1.45, "HIGH_CONTRAST"]]:
		nav.apply_ui_scale(float(pair[0]), str(pair[1]))
		await process_frame
		var row3_w := nav._hard_flip_btn.get_combined_minimum_size().x + nav._arm_flip_btn.get_combined_minimum_size().x + 4.0
		check(row3_w <= 226.0, "Hard Flip & Burn button row width %.1f exceeds 226px rail at %.2fx %s" % [row3_w, float(pair[0]), str(pair[1])])
	nav.queue_free()
	await process_frame

	# 3. Full Helm scene: Shift+B / Alt+Shift+B / plain B / Alt+B routing + HUD banners at 1280x760 & 1920x1080
	var scene = load("res://helm.tscn").instantiate()
	root.add_child(scene)
	scene.set_process(false)
	await process_frame
	if scene._main_menu != null:
		scene._main_menu.visible = false

	# Verify _helm_nav.hard_flip_requested is wired to Helm
	check(scene._helm_nav.hard_flip_requested.get_connections().size() >= 1, "HelmNavPanel.hard_flip_requested must be connected in Helm")

	# Verify Instruments HUD renders BRACE, HARD_FLIP, HARD_BURN assist banners cleanly inside viewport
	var hud = scene._view.instruments
	var pose := {"position": Vector3.ZERO, "orientation": Quaternion.IDENTITY, "beacon": Vector3(0, 0, -1200), "relative_velocity": Vector3(0, 0, -95)}
	for vp_i in [Vector2i(1280, 760), Vector2i(1920, 1080)]:
		root.size = vp_i
		await process_frame
		for sc in [1.0, 1.45]:
			scene._main_menu.settings_panel.set_ui_scale(sc)
			await process_frame
			for case_arr in [["BRACE", 2.6, false], ["HARD_FLIP", 0.0, false], ["HARD_BURN", 0.0, true]]:
				var snap := _base_snapshot("HARD_FLIP_BURN", str(case_arr[0]), float(case_arr[1]), bool(case_arr[2]))
				var local_st := {
					"online": true, "stale": false, "station": "helm",
					"orientation_inset_rect": Rect2(), "cic_dock_rect": Rect2(),
					"helm_nav_rect": Rect2(16, 80, 226, 400), "helm_plot_rect": Rect2(),
					"shakedown_bar_rect": Rect2(), "tactical_drawer_x": -1.0,
					"action": "PILOT INPUT LIVE", "lesson": {}, "lesson_feedback": "",
					"lesson_panel_open": false, "neutral": true, "cut_pending": false,
					"shipos": false, "source": "KEYBOARD", "demand": {"throttle": 0.0},
					"mapping": "Keyboard", "activity": "",
				}
				hud.update_flight(pose, snap, local_st)
				await process_frame
				await process_frame
				var br: Rect2 = hud.hud_rects.get("assist_banner", Rect2())
				var tag := "%dx%d@%.2fx/%s" % [vp_i.x, vp_i.y, sc, str(case_arr[0])]
				check(br.has_area(), "Assist banner missing for %s" % tag)
				check(br.position.x >= 0.0 and br.end.x <= float(vp_i.x) + 0.5 and br.position.y >= 0.0 and br.end.y <= float(vp_i.y) + 0.5,
					"Assist banner out of viewport for %s: %s" % [tag, str(br)])
				var tr: Rect2 = hud.hud_rects.get("assist_banner_text", Rect2())
				check(tr.position.x >= br.position.x - 1.0 and tr.end.x <= br.end.x + 1.0,
					"Assist banner text clips box for %s" % tag)

	# 4. Verify hotkey routing (Standalone armed state): Shift+B, Alt+Shift+B, plain B, Alt+B
	scene._focused = true
	scene._link.online = true
	scene._link.version = 3
	scene._station = "helm"
	scene._buffer.latest = _base_snapshot("MANUAL", "IDLE", 0.0, false)
	scene._buffer.latest["session"] = "p1"
	scene._link.session = "p1"

	var orig_status := ""
	scene._input(_key_ev(KEY_B, true, false))
	orig_status = str(scene._notice)
	check("HARD FLIP & BURN" in orig_status and "MARK!" in orig_status,
		"Shift+B must trigger immediate HARD FLIP & BURN · MARK! notice, got '%s'" % orig_status)

	scene._notice = ""
	scene._input(_key_ev(KEY_B, true, true))
	var brace_status := str(scene._notice)
	check("HARD FLIP & BURN" in brace_status and "BRACE 3s" in brace_status,
		"Alt+Shift+B must trigger 3s BRACE notice (and not shutters), got '%s'" % brace_status)

	scene._notice = ""
	scene._input(_key_ev(KEY_B, false, false))
	check(not ("HARD FLIP & BURN" in str(scene._notice)),
		"Plain B must remain FLIP_RETROGRADE, not HARD_FLIP_BURN")

	scene.queue_free()
	await process_frame

	if failures.is_empty():
		print("FB-01 HARD FLIP & BURN UI: PASS")
		quit(0)
	else:
		for f in failures:
			push_error("FAIL: " + f)
		quit(1)
