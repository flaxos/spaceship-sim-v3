extends SceneTree
## Sprint 86: Automated Godot headless test suite for Smooth CIC Motion, 3D Combat VFX,
## Sticky Label Hysteresis, and Quick-Ping Menu.

const CicOverlayScene = preload("res://cic_holotable_overlay.gd")

var _failed := 0


func _check(cond: bool, msg: String) -> void:
	if not cond:
		push_error("FAIL [S86 CIC]: " + msg)
		_failed += 1


func _make_snap(tick: int, skiff_x: float, extra: Dictionary = {}) -> Dictionary:
	var s := {
		"epoch": "s86_ep1",
		"session": "s86",
		"revision": tick,
		"tick": tick,
		"sim_time_s": float(tick) / 60.0,
		"fixture": "knife_fight_01",
		"ship_id": "vanguard",
		"hull_id": "corvette_escort",
		"role": "pilot",
		"held_seats": ["helm", "ops"],
		"enabled_seats": ["helm", "engineering", "ops", "command"],
		"seat_owners": {"helm": "s86", "ops": "s86"},
		"armed": true,
		"sensors_online": true,
		"sensor_health": 1.0,
		"sensor_mode": "PASSIVE",
		"sensor_ping_ticks": 0,
		"pdc_mode": "INTERCEPT",
		"position_m": [0.0, 0.0, 0.0],
		"velocity_mps": [25.0, 0.0, 0.0],
		"q": [1.0, 0.0, 0.0, 0.0],
		"delivered": 0.25,
		"tracks": {
			"corsair_raider": {
				"kind": "ship", "hostile": true, "lost": false, "bearing_only": false,
				"lock_quality": "LOCKED", "hull_id": "morrigan_patrol",
				"position_m": [2400.0, 220.0, 40.0], "velocity_mps": [-60.0, 0.0, 0.0],
				"range_m": 2410.0, "last_seen_tick": tick,
			},
			"jackal_skiff": {
				"kind": "ship", "hostile": true, "lost": false, "bearing_only": false,
				"lock_quality": "COARSE", "uncertainty_m": 120.0,
				"position_m": [skiff_x, -640.0, 80.0], "velocity_mps": [-40.0, 15.0, 0.0],
				"range_m": absf(skiff_x), "last_seen_tick": tick,
			},
			"frozen_ghost": {
				"kind": "ship", "hostile": true, "lost": true, "has_last_known": true,
				"last_known_pos_m": [1500.0, 500.0, -100.0], "position_m": [1500.0, 500.0, -100.0],
				"last_seen_tick": maxi(1, tick - 120), "lost_reason": "cold_signature",
			},
		},
		"threats": [
			{"id": "th_1", "kind": "missile", "position_m": [1100.0, 120.0, 20.0], "velocity_mps": [-240.0, -20.0, 0.0], "tti_s": 4.6, "range_m": 1106.0, "priority": true},
		],
		"salvos": [
			[1100.0, 120.0, 20.0],
			[850.0, -180.0, 15.0],
		],
		"salvo_dirs": [
			[-0.99, -0.10, -0.02],
			[0.96, 0.28, 0.01],
		],
		"projectiles": [
			[620.0, 60.0, 10.0],
			[410.0, 42.0, 5.0],
			[900.0, -100.0, 0.0],
		],
		"projectile_kinds": ["railgun", "pdc_tracer", "rocket"],
		"projectile_dirs": [
			[0.99, 0.10, 0.0],
			[0.98, 0.14, 0.0],
			[0.94, -0.34, 0.0],
		],
		"countermeasures": [
			[220.0, 80.0, 15.0],
			[190.0, -90.0, -12.0],
		],
		"alerts": [],
		"cic_pins": [],
		"nav_guidance": {"cpa_threats": []},
	}
	for k in extra:
		s[k] = extra[k]
	return s


func _init() -> void:
	call_deferred("_run")


func _run() -> void:
	root.size = Vector2i(1280, 760)
	var ov := CicOverlayScene.new()
	root.add_child(ov)
	await process_frame
	ov.position = Vector2.ZERO
	ov.size = Vector2(1280, 760)
	ov.visible = true
	await process_frame

	var h := ov.holotable
	_check(h != null, "holotable exists")

	# 1. Initial snapshot snaps smoothly on first sighting
	var s1 := _make_snap(60, 3200.0, {"sensor_ping_ticks": 90})
	ov.update_state(s1, "corsair_raider")
	_check(h._smooth_tracks.has("jackal_skiff"), "smooth track entry created for jackal_skiff")
	_check(not h._smooth_tracks.has("frozen_ghost"), "lost LAST_KNOWN ghost never enters smooth live interpolation map")
	if not h._smooth_tracks.has("jackal_skiff"):
		quit(1)
		return
	var v0: Vector3 = (h._smooth_tracks["jackal_skiff"] as Dictionary)["vis"]
	_check(absf(v0.x - 3200.0) < 0.5, "first sighting snaps to exact initial position (got %.2f)" % v0.x)

	# 2. Moderate shift (+90 m, e.g. COARSE -> LOCKED transition) glides smoothly instead of instant teleport
	var s2 := _make_snap(62, 3290.0, {"sensor_ping_ticks": 88})
	ov.update_state(s2, "corsair_raider")
	var v_after_update: Vector3 = (h._smooth_tracks["jackal_skiff"] as Dictionary)["vis"]
	_check(absf(v_after_update.x - v0.x) < 0.05, "update_plot holds previous vis pos ready to glide smoothly instead of teleporting (got %.2f vs %.2f)" % [v_after_update.x, v0.x])
	h._process(0.016)
	var v_step1: Vector3 = (h._smooth_tracks["jackal_skiff"] as Dictionary)["vis"]
	_check(v_step1.x > 3205.0 and v_step1.x < 3285.0, "16 ms step glides partway smoothly (got %.2f)" % v_step1.x)
	for _i in range(18):
		h._process(0.016)
	var v_settled: Vector3 = (h._smooth_tracks["jackal_skiff"] as Dictionary)["vis"]
	_check(v_settled.x > 3270.0, "converges smoothly toward new position over ~0.3s (got %.2f)" % v_settled.x)

	# 3. Large teleport (>700 m) or epoch reset snaps immediately without flying across the map
	var s3 := _make_snap(64, 4300.0)
	ov.update_state(s3, "corsair_raider")
	var v_tele: Vector3 = (h._smooth_tracks["jackal_skiff"] as Dictionary)["vis"]
	_check(absf(v_tele.x - 4300.0) < 1.0, ">600 m jump snaps cleanly (got %.2f)" % v_tele.x)

	# 4. 3D combat projectiles, countermeasures & combat event VFX
	_check(h.projectile_render_count == 3, "rendered all 3 live projectiles (railgun/pdc/rocket), got %d" % h.projectile_render_count)
	_check(h.cm_render_count == 2, "rendered both countermeasures, got %d" % h.cm_render_count)
	ov.trigger_cic_event({"reason": "target_subsystem_hit", "target_id": "corsair_raider", "subsystem": "drive_a", "precision": true})
	ov.trigger_cic_event({"reason": "target_neutralized", "target_id": "corsair_raider", "kill_kind": "reactor_breach", "position_m": [2400.0, 220.0, 40.0]})
	ov.trigger_cic_event({"reason": "pd_intercept", "salvo_id": "th_1"})
	ov.trigger_cic_event({"reason": "cm_spoof", "salvo_id": "th_1"})
	ov.trigger_cic_event({"reason": "railgun_fired"})
	ov.trigger_cic_event({"reason": "sensor_ping"})
	_check(h._cic_fx.size() == 6, "queued 6 transient 3D combat/sensor FX, got %d" % h._cic_fx.size())
	h._process(0.25)
	_check(h._cic_fx.size() == 6, "FX stay alive at 0.25s")
	for _j in range(25):
		h._process(0.2)
	_check(h._cic_fx.is_empty(), "all transient FX expire cleanly after lifetime")

	# 5. Sticky label cache populated after redraw
	await process_frame
	if h._overlay != null:
		h._overlay.queue_redraw()
	await process_frame
	_check(h._label_slot_cache.size() >= 2, "sticky label slot cache populated (%d entries)" % h._label_slot_cache.size())

	# 6. Quick-Ping menu via [P], role-gating for observer vs seated crew, pin emission & Esc dismiss
	var pinned_payloads: Array = []
	ov.cic_pin_requested.connect(func(p: Dictionary) -> void: pinned_payloads.push_back(p))

	var s_obs := _make_snap(70, 4300.0, {"held_seats": [], "seat_owners": {}})
	ov.update_state(s_obs, "corsair_raider")
	var handled_p: bool = ov.handle_cic_key(KEY_P, true, false)
	_check(handled_p, "KEY_P handled by CIC overlay")
	_check(ov._quick_ping_menu.visible, "Quick-Ping menu opens on KEY_P")
	_check((ov._quick_ping_btns["threat"] as Button).disabled, "observer cannot click PING THREAT")
	_check(not (ov._quick_ping_btns["focus"] as Button).disabled, "observer CAN still click FOCUS CAMERA")

	# Esc dismisses Quick-Ping menu without closing CIC
	var handled_esc: bool = ov.handle_cic_key(KEY_ESCAPE, true, false)
	_check(handled_esc, "KEY_ESCAPE consumed to close Quick-Ping menu first")
	_check(not ov._quick_ping_menu.visible, "Quick-Ping menu dismissed cleanly on Esc")
	_check(ov.visible, "CIC stays open when Esc dismisses Quick-Ping menu")

	# Seated crew opens Quick-Ping and posts THREAT pin + spawns 3D ping FX
	ov.update_state(_make_snap(72, 4300.0), "corsair_raider")
	ov._open_quick_ping_menu(Vector2(300.0, 260.0), {"kind": "target", "target_id": "corsair_raider"})
	_check(ov._quick_ping_menu.visible, "Quick-Ping menu visible for seated crew")
	_check(not (ov._quick_ping_btns["threat"] as Button).disabled, "seated crew can click PING THREAT")
	ov._on_quick_ping_action("threat")
	_check(not ov._quick_ping_menu.visible, "Quick-Ping menu closes after action")
	_check(pinned_payloads.size() == 1, "cic_pin_requested emitted once")
	if not pinned_payloads.is_empty():
		var p0: Dictionary = pinned_payloads[0]
		_check(str(p0.get("kind", "")) == "THREAT", "ping kind is THREAT")
		_check(str(p0.get("target_id", "")) == "corsair_raider", "ping targets corsair_raider")
	_check(h._cic_fx.size() == 1 and str(h._cic_fx[0].get("kind", "")) == "ping", "3D ping ripple FX spawned on map")

	# Epoch change clears smooth caches & FX cleanly
	var s_new_ep := _make_snap(5, 2200.0, {"epoch": "s86_ep2"})
	ov.update_state(s_new_ep, "")
	_check(h._cic_fx.is_empty(), "epoch change clears transient FX")

	if _failed == 0:
		print("PASS [test_s86_smooth_cic_vfx_and_ping]: all checks passed")
		quit(0)
	else:
		push_error("FAIL [test_s86_smooth_cic_vfx_and_ping]: %d check(s) failed" % _failed)
		quit(1)
