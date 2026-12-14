extends SceneTree
## Sprint 70 regression check (items 2-5):
## - CIC 3D Holotable & Inspector readability (non-colour states, stale telemetry, anchored Latest Alert, scale propagation)
## - HUD dark backing, 1080p type step-up, compact 1280x760 all-nominal collapse & fault auto-expansion
## - Drawer / Fullscreen CIC / Companion station occlusion & clearance (no obscured ASSIST/alerts/dashboard)
## - Display-only terminology alignment (preserving underlying IDs)

const ReadoutLabels = preload("res://readout_labels.gd")

var failures: Array[String] = []


func _initialize() -> void:
	call_deferred("run")


func check(ok: bool, message: String) -> void:
	if not ok:
		failures.append(message)


func _clear(a: Rect2, b: Rect2, eps: float = 0.5) -> bool:
	if not a.has_area() or not b.has_area():
		return true
	return not a.grow(-eps).intersects(b.grow(-eps))


func _pose_stub() -> Dictionary:
	return {
		"position": Vector3.ZERO,
		"orientation": Quaternion.IDENTITY,
		"beacon": Vector3(0, 0, -2500),
		"relative_velocity": Vector3(0, 0, -14),
	}


func _busy_snapshot(degraded: bool = false) -> Dictionary:
	return {
		"v": 3, "epoch": "s70-readability", "session": "s1", "revision": 42, "tick": 120,
		"fixture": "encounter_01", "hull_id": "corvette_escort", "loadout_id": "standard",
		"role": "pilot", "owner": "s1", "held_seats": ["helm", "ops"],
		"seat_owners": {"helm": "s1", "engineering": null, "ops": "s1", "command": null},
		"armed": true, "neutral_ready": true, "hud_bus_online": true,
		"assist_mode": "GOTO_TARGET", "assist_phase": "BURN", "target_id": "corsair_01", "eta_s": 112.0,
		"beacon_id": "safe_nav", "beacon_position_m": [2590.0, 0.0, 0.0], "beacon_velocity_mps": [0.0, 0.0, 0.0],
		"position_m": [0.0, 0.0, 0.0], "velocity_mps": [14.0, 0.0, 0.0], "q": [1.0, 0.0, 0.0, 0.0],
		"range_m": 2590.0, "speed_mps": 14.0, "closing_mps": 14.0,
		"delivered": 0.82, "requested": 1.0, "available": 0.82, "delivered_n": 3293.0,
		"reasons": ["power_limited"], "drive_temp_k": 332.0, "t_warn_k": 650.0,
		"main_fuel_kg": 109.0, "remaining_dv_mps": 1758.0, "accel_g": 0.34, "reactor_cap": 1.0,
		"heading_deg": 359.0, "pitch_deg": 0.0, "roll_deg": 0.0,
		"railgun_ammo": 16, "torpedo_ammo": 4, "boresight_target_id": "corsair_01",
		"boresight_aligned": true, "boresight_err_deg": 0.2,
		"tracks": {
			"corsair_01": {
				"kind": "hostile", "hostile": true, "position_m": [2040.0, 0.0, -120.0],
				"velocity_mps": [0.0, 0.0, 0.0], "lock_quality": "LOCKED", "lost": false,
			},
			"safe_nav": {
				"kind": "berth", "hostile": false, "position_m": [2590.0, 0.0, 0.0],
				"velocity_mps": [0.0, 0.0, 0.0], "lock_quality": "LOCKED", "lost": false,
			},
			"drift_03": {
				"kind": "ship", "hostile": false, "bearing_only": true,
				"bearing_unit": [0.0, 1.0, 0.0], "emission_band": "IR", "lost": false,
			},
		},
		"nav_guidance": {
			"brake_capable": true, "brake_state": "COAST", "d_stop_m": 88.0,
			"brake_margin_m": 2500.0, "t_flip_s": 8.2, "t_to_flip_s": 180.0,
			"stop_point_m": [88.0, 0.0, 0.0],
			"cpa_threats": [{"id": "corsair_01", "range_m": 2040.0, "closing_mps": 14.0, "cpa_m": 15.0, "t_cpa_s": 145.0, "risk": "CAUTION"}],
		},
		"subsystems": {
			"drive_a": {"status": "DEGRADED" if degraded else "NOMINAL", "health": 0.55 if degraded else 1.0},
			"drive_b": {"status": "NOMINAL", "health": 1.0},
			"reactor": {"status": "NOMINAL", "health": 1.0},
			"radiators": {"status": "NOMINAL", "health": 1.0},
			"sensors": {"status": "NOMINAL", "health": 1.0},
			"pd_turret": {"status": "NOMINAL", "health": 1.0},
			"rcs_quad": {"status": "NOMINAL", "health": 1.0},
			"optics_cam": {"status": "NOMINAL", "health": 1.0},
		},
		"compartments": {"atmo_status": "PRESSURIZED", "fire_count": 0, "breach_count": 0, "vacuum_count": 0},
		"juice_doses": 3, "juice_active": false, "stim_load": 0.0, "effective_max_safe_g": 1.5,
		"alerts": [
			{"id": 1, "code": "sensor_ping", "severity": "INFO", "text": "LIDAR ping emitted (3.0s sweep)", "acked": false},
			{"id": 2, "code": "incoming_salvo", "severity": "WARNING", "text": "Incoming salvo from corsair_01", "acked": false},
		],
		"cic_pins": [],
	}


func _local_for(scene: Node, extra: Dictionary = {}) -> Dictionary:
	var active_rd := Rect2()
	if scene._station == "helm":
		for dp in [scene._tactical, scene._ops, scene._engineering, scene._command, scene._comms]:
			if dp != null and (dp as Control).visible:
				active_rd = (dp as Control).get_global_rect()
				break
	var active_comp := Rect2()
	if scene._station != "helm" and scene._tactical != null and scene._tactical.visible:
		active_comp = scene._tactical.get_global_rect()
	var d := {
		"online": true, "stale": false, "station": scene._station,
		"fullscreen_holo_open": scene._cic_holotable != null and scene._cic_holotable.visible,
		"right_drawer_rect": active_rd,
		"companion_panel_rect": active_comp,
		"orientation_inset_rect": scene._orientation_pip.get_global_rect() if scene._orientation_pip.visible else Rect2(),
		"cic_dock_rect": scene._cic_dock.get_global_rect() if scene._cic_dock.visible else Rect2(),
		"helm_nav_rect": scene._helm_nav.get_global_rect() if scene._helm_nav.visible else Rect2(),
		"helm_plot_rect": scene._helm_plot.get_global_rect() if scene._helm_plot.visible else Rect2(),
		"shakedown_bar_rect": scene._shakedown_bar.get_global_rect() if scene._shakedown_bar.visible else Rect2(),
		"tactical_drawer_x": scene._tactical.position.x if scene._station == "helm" and scene._tactical.visible else -1.0,
		"action": "PILOT INPUT LIVE", "lesson": {}, "lesson_feedback": "", "lesson_panel_open": false,
		"neutral": true, "cut_pending": false, "shipos": false, "source": "KEYBOARD",
		"demand": {"throttle": 0.0}, "mapping": "Keyboard", "activity": "",
	}
	for k in extra:
		d[k] = extra[k]
	return d


func run() -> void:
	# 1. Display-only label alignment (preserving test fallback for unknown IDs)
	check(ReadoutLabels.contact_name("corsair_01") == "Corsair 01", "corsair_01 renders as Corsair 01")
	check(ReadoutLabels.contact_name("safe_nav") == "Safe Harbor", "safe_nav renders as Safe Harbor")
	check(ReadoutLabels.contact_name("lark_17") == "Lark 17", "lark_17 renders as Lark 17")
	check(ReadoutLabels.contact_name("hostile_below") == "HOSTILE_BELOW", "unmapped synthetic IDs preserve uppercase for contract safety")
	check(ReadoutLabels.text("MEDIUM_DECK") == "Flight deck", "MEDIUM_DECK maps to Flight deck")
	check(ReadoutLabels.text("FWD_OPTICAL") == "Forward optical", "FWD_OPTICAL maps to Forward optical")

	root.size = Vector2i(1280, 760)
	await process_frame
	var scene = load("res://helm.tscn").instantiate()
	root.add_child(scene)
	scene.set_process(false)
	await process_frame
	var hud = scene._view.instruments

	# 2. Scale propagation reaches CIC Holotable overlay & docked plots
	scene._main_menu.settings_panel.set_ui_scale(1.35)
	check(absf(scene._cic_holotable.ui_font_scale - 1.35) < 0.001, "CIC Holotable overlay receives ui_font_scale")
	check(absf(scene._cic_holotable.holotable.ui_font_scale - 1.35) < 0.001, "3D Holotable receives ui_font_scale")
	scene._main_menu.settings_panel.set_ui_scale(1.0)
	await process_frame

	# 3. Compact 1280x760 all-nominal collapse + instant fault expansion
	var busy := _busy_snapshot(false)
	scene._buffer.latest = busy
	scene._apply_sortie_presentation()
	scene._sync_cic_panels()
	hud.selected_target_id = "corsair_01"
	hud.update_flight(_pose_stub(), busy, _local_for(scene))
	await process_frame
	await process_frame
	check(hud.hud_rects.has("compact_status_pill"), "1280x760 all-nominal collapses subsystems+atmo into compact pill")
	check(not hud.hud_rects.has("subsystems_strip"), "1280x760 all-nominal suppresses verbose 8-code strip")
	check(hud.hud_rects.has("weapon_status_pill"), "Weapon readout uses dark-backed pill")

	var busy_fault := _busy_snapshot(true)
	busy_fault["revision"] = 43
	hud.update_flight(_pose_stub(), busy_fault, _local_for(scene))
	await process_frame
	await process_frame
	check(hud.hud_rects.has("subsystems_strip"), "1280x760 degraded subsystem immediately expands subsystems_strip")
	check(not hud.hud_rects.has("compact_status_pill"), "1280x760 degraded subsystem exits compact pill")

	# 4. Engineering drawer clearance at 1280x760 (no ASSIST / alert / CPA overlap behind drawer)
	scene._engineering.visible = true
	scene._layout_cic_panels()
	scene._sync_cic_panels()
	await process_frame
	var eng_rect: Rect2 = scene._engineering.get_global_rect()
	hud.update_flight(_pose_stub(), busy, _local_for(scene))
	await process_frame
	await process_frame
	check(not hud.hud_rects.has("contact_detail"), "Background CPA box suppressed behind Engineering drawer")
	if hud.hud_rects.has("assist_banner"):
		check(_clear(hud.hud_rects["assist_banner"], eng_rect), "ASSIST banner clears Engineering drawer at 1280x760")
	for al_r in hud.hud_rects.get("alerts", []):
		check(_clear(al_r, eng_rect), "HUD alert clears Engineering drawer at 1280x760")
	scene._engineering.visible = false

	# 5. Fullscreen CIC Holotable readability: non-colour states, stale warning, Latest Alert, background HUD suppression & height bound
	scene._cic_holotable.visible = true
	scene._layout_cic_panels()
	scene._sync_cic_panels()
	scene._cic_holotable.update_state(busy, "corsair_01", false)
	hud.update_flight(_pose_stub(), busy, _local_for(scene))
	await process_frame
	await process_frame
	var cic_r: Rect2 = scene._cic_holotable.get_global_rect()
	var dash_y_1280: float = 760.0 - float(load("res://theme/layout_rails.gd").dashboard_height_for(Vector2(1280.0, 760.0), str(hud.declutter_mode))) - 26.0
	check(cic_r.end.y <= dash_y_1280 + 1.0, "Fullscreen CIC Holotable stays above bottom dashboard at 1280x760 (end_y=%.1f <= dash_y=%.1f)" % [cic_r.end.y, dash_y_1280])
	check(not hud.hud_rects.has("assist_banner") and not hud.hud_rects.has("contact_detail"),
		"Fullscreen CIC Holotable suppresses ghost HUD banners and CPA behind overlay")
	check("Corsair 01" in scene._cic_holotable._tgt_hdr.text and "▶" in scene._cic_holotable._tgt_hdr.text,
		"CIC Inspector header displays non-colour selection prefix and Corsair 01 display name")
	check("LOCKED" in scene._cic_holotable._state_lbl.text, "CIC Inspector displays explicit LOCKED state badge")
	check("Incoming salvo" in scene._cic_holotable._alert_lbl.text, "CIC Inspector anchors Latest Alert readout")
	check(scene._cic_holotable.holotable._overlay_select_active, "3D Holotable activates non-colour selection corner brackets")

	# Bearing-only contact must never imply range certainty
	scene._cic_holotable.update_state(busy, "drift_03", false)
	check("BEARING ONLY" in scene._cic_holotable._state_lbl.text and scene._cic_holotable._kv_labels["rng"].text == "Unknown",
		"Bearing-only track explicitly reports BEARING ONLY and Unknown range")

	# Stale telemetry must never imply fresh certainty
	scene._cic_holotable.update_state(busy, "corsair_01", true)
	check("STALE" in scene._cic_holotable._state_lbl.text and scene._cic_holotable.holotable.telemetry_stale,
		"Stale telemetry flags both Inspector state pill and 3D Holotable overlay")
	scene._cic_holotable.visible = false

	# 6. Wide 1920x1080 critical type step-up & expanded strips
	root.size = Vector2i(1920, 1080)
	await process_frame
	scene._layout_cic_panels()
	scene._sync_cic_panels()
	hud.update_flight(_pose_stub(), busy, _local_for(scene))
	await process_frame
	await process_frame
	check(int(hud.hud_rects.get("status_badge_font_size", 0)) >= 15,
		"1920x1080 steps up status badge font size (got %s)" % str(hud.hud_rects.get("status_badge_font_size", 0)))
	check(hud.hud_rects.has("subsystems_strip") and hud.hud_rects.has("atmo_strip"),
		"1920x1080 retains expanded subsystem and atmosphere strips")

	# 7. Standalone Tactical station panel clears bottom dashboard at 1280x760 and 1920x1080
	scene._station = "tactical"
	scene._tactical.visible = true
	for vp_i in [Vector2i(1280, 760), Vector2i(1920, 1080)]:
		root.size = vp_i
		await process_frame
		scene._layout_companion_panels()
		await process_frame
		var tac_r: Rect2 = scene._tactical.get_global_rect()
		var eff_d: String = "TACTICAL" if vp_i.y < 900 else str(hud.declutter_mode)
		var dash_h: float = load("res://theme/layout_rails.gd").dashboard_height_for(Vector2(vp_i), eff_d)
		var dash_y: float = float(vp_i.y) - dash_h - 26.0
		check(tac_r.end.y <= dash_y + 0.5, "Standalone Tactical panel clears bottom bar at %s (end_y=%.1f <= dash_y=%.1f)" % [str(vp_i), tac_r.end.y, dash_y])
		check(tac_r.position.y >= 80.0, "Standalone Tactical panel clears top header at %s (y=%.1f)" % [str(vp_i), tac_r.position.y])
		hud.update_flight(_pose_stub(), busy, _local_for(scene))
		await process_frame
		check(not hud.hud_rects.has("contact_detail"), "Standalone Tactical station suppresses background CPA overlay at %s" % str(vp_i))

	scene.queue_free()
	await process_frame
	for msg in failures:
		push_error(msg)
	if failures.is_empty():
		print("test_s70_bridge_readability: all checks passed")
	quit(0 if failures.is_empty() else 1)
