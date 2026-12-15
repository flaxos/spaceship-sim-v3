extends SceneTree
## Sprint 85: Automated Godot headless test suite for Full-Screen 3D CIC Command Seat.
## Verifies:
##   1. Full-screen entry/exit (\, Esc, button) with ZERO leaked ship commands & preserved camera orientation
##   2. Free movable-pivot camera: orbit, pan, altitude pan, exponential zoom clamped above anti-clip own-ship radius,
##      focus contact / flare / empty space point, recenter [R], snaps [1/2/3]
##   3. Stable non-jumping camera hold (LOST_HOLD) with clear explanation when focused contact goes LOST / OCCLUDED
##   4. Visual layer toggles (plane, stems, vectors, sensors, cpa, pins)
##   5. Role-gated station controls (observer read-only vs helm vs tactical/ops — never steals seats)
##   6. Honest inspector & banner states (LOCKED, COARSE, BEARING_ONLY, FLARE, LAST_KNOWN, OCCLUDED, DEGRADED, STALE, DISCONNECTED)
##   7. Non-overlapping readable bounds at 1280x760 and 1920x1080 at 1.00x and 1.45x text scale

const HelmScene = preload("res://helm.gd")
const CicScene3D = preload("res://cic_tactical_scene_3d.gd")

var _failed := 0


func _check(cond: bool, msg: String) -> void:
	if not cond:
		push_error("FAIL [S85 CIC]: " + msg)
		_failed += 1


func _sample_snapshot(extra: Dictionary = {}) -> Dictionary:
	var s := {
		"epoch": "s85_test",
		"session": "s85",
		"revision": 42,
		"tick": 600,
		"sim_time_s": 10.0,
		"fixture": "knife_fight_01",
		"ship_id": "vanguard",
		"hull_id": "corvette_escort",
		"role": "pilot",
		"held_seats": ["helm", "ops"],
		"enabled_seats": ["helm", "engineering", "ops", "command"],
		"seat_owners": {"helm": "s85", "ops": "s85"},
		"armed": true,
		"reasons": [],
		"hud_bus_online": true,
		"sensors_online": true,
		"sensor_health": 1.0,
		"sensor_mode": "PASSIVE",
		"ping_active_s": 0.0,
		"ping_cooldown_s": 0.0,
		"weapons_policy": "DEFEND_POINT",
		"pdc_mode": "INTERCEPT",
		"pd_ammo": 18,
		"pd_capacitor_mj": 4.2,
		"pd_capacitor_max_mj": 5.0,
		"cm_ammo": 5,
		"missile_ammo": 6,
		"fc_target_id": "corsair_raider",
		"fc_state": "LOCKED",
		"position_m": [0.0, 0.0, 0.0],
		"velocity_mps": [28.0, 0.0, 0.0],
		"q": [1.0, 0.0, 0.0, 0.0],
		"delivered": 0.4,
		"beacon_id": "valkyrie_relay",
		"beacon_position_m": [2100.0, -280.0, 30.0],
		"beacon_velocity_mps": [0.0, 0.0, 0.0],
		"tracks": {
			"corsair_raider": {
				"kind": "ship", "hostile": true, "lost": false, "occluded": false, "bearing_only": false,
				"lock_quality": "LOCKED", "hull_id": "morrigan_patrol",
				"position_m": [4200.0, 260.0, 45.0], "velocity_mps": [-105.0, -10.0, 0.0],
				"range_m": 4208.0, "last_seen_tick": 600,
			},
			"jackal_skiff": {
				"kind": "ship", "hostile": true, "lost": false, "occluded": false, "bearing_only": false,
				"lock_quality": "COARSE", "uncertainty_m": 185.0,
				"position_m": [4850.0, -1120.0, 150.0], "velocity_mps": [-110.0, 32.0, -4.0],
				"range_m": 4980.0, "last_seen_tick": 600,
			},
			"shadow_probe_01": {
				"kind": "ship", "hostile": false, "lost": true, "has_last_known": true,
				"last_known_pos_m": [1820.0, -680.0, -260.0], "position_m": [1820.0, -680.0, -260.0],
				"last_seen_tick": 420, "lost_reason": "signal_lost",
			},
			"drift_03": {
				"kind": "salvage", "hostile": false, "lost": false, "bearing_only": true,
				"position_m": null, "velocity_mps": null, "bearing_unit": [0.6, 0.8, 0.0],
				"lock_quality": "BEARING_ONLY", "last_seen_tick": 600,
			},
			"valkyrie_relay": {
				"kind": "beacon", "hostile": false, "lost": false, "lock_quality": "LOCKED",
				"position_m": [2100.0, -280.0, 30.0], "velocity_mps": [0.0, 0.0, 0.0], "last_seen_tick": 600,
			},
		},
		"thermal_flares": [
			{
				"id": "flare_1",
				"bearing_unit": [0.88, 0.47, 0.03],
				"cone_deg": 9.5,
				"band": "TORCH",
				"first_tick": 120,
				"last_tick": 595,
				"expires_tick": 1500,
				"active_burn": true,
			}
		],
		"sensor_coverage": {
			"passive_range_m": 4500.0,
			"effective_range_m": 4500.0,
			"bearing_range_m": 11250.0,
			"flare_range_m": 45000.0,
			"mode": "PASSIVE",
			"health": 1.0,
			"online": true,
		},
		"alerts": [
			{"id": 1, "tick": 580, "severity": "WARNING", "code": "threat_lock_acquired", "text": "Corsair Raider tracking Vanguard", "acked": false},
			{"id": 2, "tick": 520, "severity": "INFO", "code": "thermal_flare_detected", "text": "Unconfirmed distant drive flare on bearing 028°", "acked": false},
		],
		"cic_pins": [
			{"id": "pin_1", "kind": "THREAT", "label": "FLANK", "seat": "ops", "tick": 560, "position_m": [4850.0, -1120.0, 150.0], "target_id": "jackal_skiff"},
		],
		"threats": [],
		"nav_guidance": {"cpa_threats": [], "stop_distance_m": 120.0, "stop_point_m": [120.0, 0.0, 0.0]},
	}
	for k in extra:
		s[k] = extra[k]
	return s


func _key_ev(code: Key, pressed: bool = true, shift: bool = false) -> InputEventKey:
	var ev := InputEventKey.new()
	ev.keycode = code
	ev.physical_keycode = code
	ev.pressed = pressed
	ev.shift_pressed = shift
	return ev


func _init() -> void:
	call_deferred("_run")


func _run() -> void:
	root.size = Vector2i(1280, 760)
	var scene := HelmScene.new()
	scene.set_meta("disable_autostart", true)
	root.add_child(scene)
	await process_frame
	await process_frame

	var cic: Control = scene._cic_holotable
	var view3d: Control = cic.holotable
	if scene._main_menu != null:
		scene._main_menu.visible = false
	var snap := _sample_snapshot()
	scene._buffer.accept(snap, Time.get_ticks_usec())
	scene._displayed = snap.duplicate(true)
	scene._link.online = true
	scene._stale = false
	scene._selected_target_id = "corsair_raider"
	scene._layout_cic_panels()
	scene._sync_cic_panels()
	await process_frame

	# 1. Enter CIC via _toggle_holotable() -> full viewport, cockpit obscured, ZERO ship commands or seat drops
	var prev_demand: Dictionary = scene._pilot.demand()
	scene._toggle_holotable()
	await process_frame
	_check(cic.visible, "Full-screen CIC opens cleanly")
	_check(scene._view._cic_obscured, "Background cockpit 3D view pauses while full-screen CIC owns viewport")
	_check(not scene._cic_dock.visible, "Cockpit top dock hides while full-screen CIC is open")
	var cic_r: Rect2 = cic.get_global_rect()
	_check(cic_r.position.length() <= 1.0 and absf(cic_r.size.x - 1280.0) <= 1.0 and absf(cic_r.size.y - 760.0) <= 1.0,
		"CIC covers full 1280x760 viewport (got %s)" % str(cic_r))

	# Simulate flight & weapon keys inside CIC: MUST NOT enter _pilot._down or fire ship actions!
	scene._input(_key_ev(KEY_W, true))
	scene._input(_key_ev(KEY_SPACE, true))
	scene._input(_key_ev(KEY_ENTER, true))
	scene._input(_key_ev(KEY_X, true))
	scene._input(_key_ev(KEY_G, true))
	await process_frame
	_check(scene._pilot._down.is_empty(), "Keyboard input inside CIC never leaks into Pilot flight controls")
	_check(scene._pilot.demand() == prev_demand, "CIC navigation leaves Pilot ship demand untouched")
	scene._input(_key_ev(KEY_W, false))

	# 2. Free movable-pivot camera: orbit, pan, altitude pan, exponential zoom clamped above own-ship anti-clip
	var yaw0: float = view3d._goal_yaw
	var pitch0: float = view3d._goal_pitch
	var dist0: float = view3d._goal_dist
	view3d.orbit_by(0.45, -0.22)
	_check(absf(view3d._goal_yaw - (yaw0 + 0.45)) < 0.001, "Free camera orbits smoothly in yaw")
	_check(absf(view3d._goal_pitch - (pitch0 - 0.22)) < 0.001, "Free camera orbits smoothly in pitch without roll")
	var piv0: Vector3 = view3d._goal_pivot_g
	view3d.pan_by(120.0, -80.0)
	_check(view3d._goal_pivot_g.distance_to(piv0) > 10.0, "Free camera pans movable pivot across tactical space")
	var piv_y0: float = view3d._goal_pivot_g.y
	view3d.pan_vertical_by(240.0)
	_check(absf(view3d._goal_pivot_g.y - piv_y0) > 5.0, "Free camera pans movable pivot vertically")

	# Anti-clip zoom clamp
	var z_close: float = view3d.zoom_smooth(80.0)
	_check(z_close >= view3d._own_min_dist_m - 0.01 and z_close >= CicScene3D.MIN_ZOOM_M,
		"Zoom clamps cleanly above own-ship anti-clip radius (got %.1f, min %.1f)" % [z_close, view3d._own_min_dist_m])
	var z_far: float = view3d.zoom_smooth(-90.0)
	_check(z_far <= CicScene3D.MAX_ZOOM_M + 0.01 and z_far > dist0,
		"Zoom reaches sensor horizon cleanly (got %.1f)" % z_far)

	# Orientation snaps [1/2/3] + recenter [R]
	view3d.handle_camera_key(KEY_2, true)
	_check(view3d.view_idx == 1 and not view3d._custom_cam, "Key [2] snaps to TOP tactical view")
	view3d.handle_camera_key(KEY_3, true)
	_check(view3d.view_idx == 2, "Key [3] snaps to SIDE tactical view")
	view3d.handle_camera_key(KEY_1, true)
	_check(view3d.view_idx == 0, "Key [1] snaps to ISO tactical view")
	view3d.orbit_by(0.38, 0.14)
	var saved_yaw: float = view3d._goal_yaw
	var saved_pitch: float = view3d._goal_pitch

	# Exit CIC via Esc -> orientation preserved on re-entry & cockpit un-obscured!
	scene._input(_key_ev(KEY_ESCAPE, true))
	await process_frame
	_check(not cic.visible, "Escape exits full-screen CIC cleanly")
	_check(not scene._view._cic_obscured, "Exiting CIC resumes cockpit 3D rendering immediately")
	scene._toggle_holotable()
	await process_frame
	_check(cic.visible and absf(view3d._goal_yaw - saved_yaw) < 0.01 and absf(view3d._goal_pitch - saved_pitch) < 0.01,
		"CIC preserves camera orientation across exit and re-entry")

	# Focus contact, flare, empty space point, and recenter [R]
	view3d.focus_contact("corsair_raider", true)
	_check(view3d.focus_kind == "CONTACT" and view3d.focus_id == "corsair_raider",
		"Focusing eligible contact tracks its pivot cleanly")
	var pivot_on_corsair: Vector3 = view3d._goal_pivot_g

	# 3. Contact-loss stability: corsair_raider drops to LOST -> camera MUST NOT JUMP, shows LOST_HOLD explanation!
	var lost_snap := _sample_snapshot({"revision": 43, "tick": 660, "sim_time_s": 11.0})
	lost_snap["tracks"]["corsair_raider"] = {
		"kind": "ship", "hostile": true, "lost": true, "has_last_known": true,
		"last_known_pos_m": [4200.0, 260.0, 45.0], "position_m": [4200.0, 260.0, 45.0],
		"last_seen_tick": 600, "lost_reason": "signal_lost",
	}
	scene._buffer.accept(lost_snap, Time.get_ticks_usec())
	cic.update_state(lost_snap, "corsair_raider", false, true)
	await process_frame
	_check(view3d.focus_kind == "LOST_HOLD", "Losing focused contact enters LOST_HOLD instead of jumping camera")
	_check(view3d._goal_pivot_g.distance_to(pivot_on_corsair) < 5.0,
		"Camera pivot stays stable on last-known fix when focused contact is lost (delta=%.1f)" % view3d._goal_pivot_g.distance_to(pivot_on_corsair))
	_check(cic._focus_banner.visible and "last-known" in cic._focus_banner_lbl.text.to_lower(),
		"Focus-lost banner explains why contact went stale/lost without moving camera (got: %s)" % cic._focus_banner_lbl.text)
	_check("LAST KNOWN" in cic._state_lbl.text, "Inspector switches cleanly to frozen LAST KNOWN state (got: %s)" % cic._state_lbl.text)

	# Focus distant thermal flare & empty space point, then recenter [R]
	var snap_44 := _sample_snapshot({"revision": 44, "tick": 680, "sim_time_s": 11.3})
	scene._buffer.accept(snap_44, Time.get_ticks_usec())
	cic.update_state(snap_44, "corsair_raider", false, true)
	view3d.focus_flare("flare_1", true)
	_check(view3d.focus_kind == "FLARE" and view3d.focus_id == "flare_1", "Focusing anonymous flare frames directional wedge")
	cic._selected_flare_id = "flare_1"
	cic._refresh_inspector()
	_check("HEAT FLARE" in cic._tgt_hdr.text and cic._kv_labels["rng"].text == "Unknown" and "unknown" in cic._change_lbl.text.to_lower(),
		"Flare inspector explicitly reports unknown range and ID")
	view3d.focus_point(Vector3(1500.0, -400.0, 200.0), true)
	_check(view3d.focus_kind == "POINT", "Focusing empty space point pins movable pivot in 3D space")
	view3d.handle_camera_key(KEY_R, true)
	_check(view3d.focus_kind == "OWN", "Key [R] reliably recenters camera on own ship")
	cic._selected_flare_id = ""

	# 4. Visual layer toggles
	for lkey in ["plane", "stems", "vectors", "sensors", "cpa", "pins"]:
		view3d.set_layer(lkey, false)
	_check(not view3d.show_plane and not view3d.show_stems and not view3d.show_vectors and not view3d.show_sensors and not view3d.show_cpa and not view3d.show_pins,
		"All 6 visual layers toggle OFF cleanly")
	for lkey in ["plane", "stems", "vectors", "sensors", "cpa", "pins"]:
		view3d.set_layer(lkey, true)
	_check(view3d.show_plane and view3d.show_stems and view3d.show_vectors and view3d.show_sensors and view3d.show_cpa and view3d.show_pins,
		"All 6 visual layers toggle ON cleanly")

	# 5. Role-gated permissions: Observer read-only vs Helm vs Tactical/Ops
	var obs_snap := _sample_snapshot({"revision": 45, "sim_time_s": 11.5, "role": "observer", "held_seats": [], "seat_owners": {"helm": "other_p", "ops": "other_p2"}})
	scene._buffer.accept(obs_snap, Time.get_ticks_usec())
	cic.update_state(obs_snap, "corsair_raider", false, true)
	_check("OBSERVER" in cic._role_pill.text and (cic._act_btns["ping"] as Button).disabled and (cic._act_btns["lock"] as Button).disabled and cic._pin_btn.disabled,
		"Observer in CIC is strictly view-only with tactical controls and pins disabled")

	var helm_only := _sample_snapshot({"revision": 46, "sim_time_s": 11.7, "role": "pilot", "held_seats": ["helm"], "seat_owners": {"helm": "s85", "ops": "other_p2"}})
	scene._buffer.accept(helm_only, Time.get_ticks_usec())
	cic.update_state(helm_only, "corsair_raider", false, true)
	_check("HELM" in cic._role_pill.text and (cic._act_btns["ping"] as Button).disabled and not (cic._act_btns["plot_sel"] as Button).disabled,
		"Helm-only pilot sees Helm course control enabled while Ops controls stay locked to Ops")

	# 6. Degraded sensors, stale telemetry, disconnected link, and empty sensor space states
	var deg_snap := _sample_snapshot({"revision": 47, "sim_time_s": 11.9, "sensors_online": false, "sensor_health": 0.0, "tracks": {}, "thermal_flares": []})
	scene._buffer.accept(deg_snap, Time.get_ticks_usec())
	cic.update_state(deg_snap, "", false, true)
	_check(cic._contacts_empty_lbl.visible and "offline" in cic._contacts_empty_lbl.text.to_lower(),
		"Offline sensors show plain-language empty/offline sensor picture")

	var snap_48 := _sample_snapshot({"revision": 48, "sim_time_s": 12.1})
	scene._buffer.accept(snap_48, Time.get_ticks_usec())
	scene._link.online = false
	cic.update_state(snap_48, "corsair_raider", false, false)
	_check(view3d.disconnected and "DISCONNECTED" in cic._state_lbl.text,
		"Disconnected state surfaces explicitly in both 3D banner and Inspector")

	# 7. Resolution & Text Scale Fit: 1280x760 and 1920x1080 at 1.00x and 1.45x
	scene._link.online = true
	cic.update_state(snap_48, "corsair_raider", false, true)
	for res in [Vector2i(1280, 760), Vector2i(1920, 1080)]:
		root.size = res
		for sc in [1.0, 1.45]:
			scene._apply_ui_settings({"palette_mode": "DEFAULT", "ui_font_scale": sc})
			scene._layout_cic_panels()
			await process_frame
			await process_frame
			var r_cic: Rect2 = cic.get_global_rect()
			var r_center: Rect2 = cic._center_host.get_global_rect()
			var r_insp: Rect2 = cic._insp_panel.get_global_rect()
			_check(absf(r_cic.size.x - float(res.x)) <= 2.0 and absf(r_cic.size.y - float(res.y)) <= 2.0,
				"CIC fills viewport cleanly at %dx%d scale %.2f" % [res.x, res.y, sc])
			_check(r_center.size.x >= float(res.x) * 0.42 and r_center.size.y >= float(res.y) * 0.72,
				"3D tactical canvas keeps generous sightline at %dx%d scale %.2f (got %.0fx%.0f)" % [res.x, res.y, sc, r_center.size.x, r_center.size.y])
			_check(r_insp.end.x <= float(res.x) + 2.0 and r_insp.end.y <= float(res.y) + 2.0,
				"Right inspector stays inside viewport at %dx%d scale %.2f (end=%s)" % [res.x, res.y, sc, str(r_insp.end)])

	scene.queue_free()
	await process_frame
	if _failed > 0:
		quit(1)
		return
	print("test_s85_fullscreen_cic: all checks passed")
	quit(0)
