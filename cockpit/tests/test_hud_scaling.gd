extends SceneTree
## Sprint 70 regression check: HUD scaled text, backing geometry, neighbour clearance,
## and live SettingsPanel -> Helm startup/runtime wiring at 1280x760 and 1920x1080
## across default (1.0x) and max (1.45x) text scale.

const Guidance = preload("res://training_guidance.gd")

var failures: Array[String] = []


func _initialize() -> void:
	call_deferred("run")


func check(ok: bool, message: String) -> void:
	if not ok:
		failures.append(message)


func _within_viewport(r: Rect2, vp: Vector2, eps: float = 0.5) -> bool:
	return r.position.x >= -eps and r.position.y >= -eps and r.end.x <= vp.x + eps and r.end.y <= vp.y + eps


func _contains(outer: Rect2, inner: Rect2, eps: float = 1.0) -> bool:
	return (
		inner.position.x >= outer.position.x - eps
		and inner.position.y >= outer.position.y - eps
		and inner.end.x <= outer.end.x + eps
		and inner.end.y <= outer.end.y + eps
	)


func _clear(a: Rect2, b: Rect2, eps: float = 0.5) -> bool:
	if not a.has_area() or not b.has_area():
		return true
	return not a.grow(-eps).intersects(b.grow(-eps))


func _pose_stub() -> Dictionary:
	return {
		"position": Vector3.ZERO,
		"orientation": Quaternion.IDENTITY,
		"beacon": Vector3(0, 0, -600),
		"relative_velocity": Vector3(0, 0, -18),
	}


func _local_for(scene: Node, action: String = "PILOT INPUT LIVE", lesson: Dictionary = {}) -> Dictionary:
	return {
		"online": true,
		"stale": false,
		"station": "helm",
		"orientation_inset_rect": scene._orientation_pip.get_global_rect() if scene._orientation_pip.visible else Rect2(),
		"cic_dock_rect": scene._cic_dock.get_global_rect() if scene._cic_dock.visible else Rect2(),
		"helm_nav_rect": scene._helm_nav.get_global_rect() if scene._helm_nav.visible else Rect2(),
		"helm_plot_rect": scene._helm_plot.get_global_rect() if scene._helm_plot.visible else Rect2(),
		"shakedown_bar_rect": scene._shakedown_bar.get_global_rect() if scene._shakedown_bar.visible else Rect2(),
		"tactical_drawer_x": -1.0,
		"action": action,
		"lesson": lesson,
		"lesson_feedback": "",
		"lesson_panel_open": false,
		"neutral": true,
		"cut_pending": false,
		"shipos": false,
		"source": "KEYBOARD",
		"demand": {"throttle": 0.0},
		"mapping": "Keyboard",
		"activity": "",
	}


func run() -> void:
	root.size = Vector2i(1280, 760)
	await process_frame
	var scene = load("res://helm.tscn").instantiate()
	root.add_child(scene)
	scene.set_process(false)
	await process_frame

	# Verify settings_panel is wired after add_child(_main_menu) and propagates live scale changes.
	check(scene._main_menu.settings_panel != null, "MainMenu settings_panel must exist after add_child")
	check(scene._main_menu.settings_panel.settings_changed.is_connected(scene._apply_ui_settings),
		"settings_panel.settings_changed must be connected to helm._apply_ui_settings")
	scene._main_menu.settings_panel.set_ui_scale(1.45)
	check(absf(scene._view.instruments.ui_font_scale - 1.45) < 0.001, "Settings scale 1.45x reaches instruments.gd")
	check(absf(scene._contextual_guide.ui_font_scale - 1.45) < 0.001, "Settings scale 1.45x reaches contextual_guide.gd")
	check(absf(scene._instrument_inspector.ui_font_scale - 1.45) < 0.001, "Settings scale 1.45x reaches instrument_inspector.gd")
	check(absf(scene._tactical._scale - 1.45) < 0.001, "Settings scale 1.45x reaches tactical_panel.gd")

	var hud = scene._view.instruments
	for vp_i in [Vector2i(1280, 760), Vector2i(1920, 1080)]:
		root.size = vp_i
		await process_frame
		var vp := Vector2(vp_i)
		check(root.get_visible_rect().size == vp, "Viewport matches %s" % str(vp_i))
		for scale_val in [1.0, 1.45]:
			scene._main_menu.settings_panel.set_ui_scale(scale_val)
			await process_frame
			var tag := "%dx%d@%.2fx" % [vp_i.x, vp_i.y, scale_val]

			# 1) First Flight (tutorial_01): status badge + legacy tutorial key pill + footer
			var tut := {
				"v": 3, "epoch": "tut-" + tag, "session": "s1", "revision": 1,
				"fixture": "tutorial_01", "role": "pilot", "owner": "s1",
				"held_seats": ["helm"], "seat_owners": {"helm": "s1"},
				"armed": true, "neutral_ready": true, "assist_mode": "MANUAL",
				"hud_bus_online": true, "range_m": 600.0, "speed_mps": 0.0,
				"closing_mps": 0.0, "delivered": 0.0, "requested": 0.0, "available": 1.0,
				"heading_deg": 0.0, "pitch_deg": 0.0, "roll_deg": 0.0,
			}
			scene._buffer.latest = tut
			scene._apply_sortie_presentation()
			scene._sync_cic_panels()
			hud.update_flight(_pose_stub(), tut, _local_for(scene))
			await process_frame
			await process_frame
			var r_tut: Dictionary = hud.hud_rects
			check(r_tut.has("status_badge") and r_tut.has("tutorial_callout"), "%s tutorial rects populated" % tag)
			var sb: Rect2 = r_tut.get("status_badge", Rect2())
			var sbt: Rect2 = r_tut.get("status_badge_text", Rect2())
			var ct: Rect2 = r_tut.get("compass_tape", Rect2())
			var dock_r: Rect2 = scene._cic_dock.get_global_rect()
			check(_within_viewport(sb, vp), "%s tutorial status_badge within viewport: %s" % [tag, str(sb)])
			check(_contains(sb, sbt), "%s tutorial status_badge contains its scaled text: %s vs %s" % [tag, str(sb), str(sbt)])
			check(_clear(sb, ct), "%s tutorial status_badge clears compass_tape" % tag)
			check(_clear(sb, dock_r), "%s tutorial status_badge clears cic_dock" % tag)
			var plaque_r: Rect2 = r_tut.get("plaque", Rect2())
			var psub: Rect2 = r_tut.get("plaque_sub", Rect2())
			var pst: Rect2 = r_tut.get("plaque_station", Rect2())
			check(_contains(plaque_r, psub) and _contains(plaque_r, pst) and _clear(psub, pst),
				"%s plaque text fits and does not overlap: sub=%s st=%s" % [tag, str(psub), str(pst)])
			var tcall: Rect2 = r_tut.get("tutorial_callout", Rect2())
			var tparts: Array = r_tut.get("tutorial_parts", [])
			check(_within_viewport(tcall, vp), "%s tutorial_callout within viewport: %s" % [tag, str(tcall)])
			check(_clear(tcall, dock_r), "%s tutorial_callout clears cic_dock" % tag)
			for i in range(tparts.size()):
				var pr: Rect2 = tparts[i]
				check(_contains(tcall, pr), "%s tutorial_callout contains part %d (%s in %s)" % [tag, i, str(pr), str(tcall)])
				for j in range(i + 1, tparts.size()):
					check(_clear(pr, tparts[j] as Rect2), "%s tutorial parts %d and %d do not overlap" % [tag, i, j])
			var fid: Rect2 = r_tut.get("footer_identity", Rect2())
			var fkeys: Rect2 = r_tut.get("footer_keys", Rect2())
			check(_within_viewport(fid, vp), "%s tutorial footer_identity within viewport: %s" % [tag, str(fid)])
			check(_clear(fkeys, fid), "%s tutorial footer_keys clears footer_identity" % tag)

			# 2) Ship Shakedown (shakedown_00): status badge + Sprint 69 strip + shakedown_bar
			var shk := {
				"v": 3, "epoch": "shk-" + tag, "session": "s1", "revision": 2,
				"fixture": "shakedown_00", "hull_id": "corvette_escort", "role": "pilot",
				"owner": "s1", "held_seats": ["helm"],
				"seat_owners": {"helm": "s1", "ops": null, "engineering": null},
				"armed": true, "neutral_ready": true, "assist_mode": "MANUAL",
				"hud_bus_online": true, "speed_mps": 0.0, "heading_deg": 0.0, "pitch_deg": 0.0,
				"shakedown": {
					"mode": "CADET", "gate_index": 1, "gate_count": 12, "gate_id": "M0.2",
					"gate_title": "Check the flight display", "hud_tier": 1,
					"progress": 0.0, "progress_detail": "Turned 0.0° of 5°",
					"statuses": {"M0.1": "CERTIFIED", "M0.2": "ACTIVE"},
					"guide": {
						"what": "Nose marker and compass",
						"measures": "The direction the ship is pointing.",
						"why": "Heading and direction of travel can differ.",
						"action_kb": "Turn 5° with an arrow key or click Check display.",
						"action_hotas": "Move the stick 5° or click Check display.",
						"confirm": "The lesson advances to turning and stability.",
					},
				},
			}
			scene._buffer.latest = shk
			scene._apply_sortie_presentation()
			var cue := Guidance.prompt(shk, {"fresh": true, "source": "KEYBOARD"})
			scene._sync_cic_panels(cue)
			hud.update_flight(_pose_stub(), shk, _local_for(scene, "PILOT INPUT LIVE", cue))
			await process_frame
			scene._sync_cic_panels(cue)
			hud.update_flight(_pose_stub(), shk, _local_for(scene, "PILOT INPUT LIVE", cue))
			await process_frame
			var r_shk: Dictionary = hud.hud_rects
			var strip: Rect2 = r_shk.get("shakedown_strip", Rect2())
			var slines: Array = r_shk.get("shakedown_lines", [])
			var sbar: Rect2 = scene._shakedown_bar.get_global_rect()
			check(strip.has_area() and _within_viewport(strip, vp), "%s shakedown_strip within viewport" % tag)
			check(_clear(strip, dock_r), "%s shakedown_strip clears cic_dock" % tag)
			check(_clear(strip, sbar), "%s shakedown_strip clears shakedown_bar (%s vs %s)" % [tag, str(strip), str(sbar)])
			for i in range(slines.size()):
				var lr: Rect2 = slines[i]
				check(_contains(strip, lr), "%s shakedown line %d inside strip (%s in %s)" % [tag, i, str(lr), str(strip)])
				if i + 1 < slines.size():
					check(_clear(lr, slines[i + 1] as Rect2), "%s shakedown lines %d and %d do not overlap" % [tag, i, i + 1])
			var shk_fid: Rect2 = r_shk.get("footer_identity", Rect2())
			check(_within_viewport(shk_fid, vp), "%s shakedown footer_identity within viewport: %s" % [tag, str(shk_fid)])

			# 3) Busy encounter_01: multi-seat status badge + ASSIST banner + FLIP banner + alerts + CPA + markers + footer
			var enc := {
				"v": 3, "epoch": "enc-" + tag, "session": "s1", "revision": 3,
				"fixture": "encounter_01", "role": "pilot", "owner": "s1",
				"held_seats": ["helm", "ops"],
				"seat_owners": {"helm": "s1", "engineering": null, "ops": "s1", "command": null},
				"armed": true, "neutral_ready": true, "assist_mode": "GOTO_TARGET",
				"assist_phase": "ACCEL", "target_id": "corsair_01", "hud_bus_online": true,
				"range_m": 2580.0, "speed_mps": 18.0, "closing_mps": 18.0,
				"delivered": 0.82, "requested": 1.0, "available": 0.82, "delivered_n": 3293.3,
				"reasons": ["power_limited"], "main_fuel_kg": 110.0, "remaining_dv_mps": 1761.0,
				"drive_temp_k": 320.0, "t_warn_k": 650.0, "accel_g": 0.34, "reactor_cap": 1.0,
				"heading_deg": 359.0, "pitch_deg": 0.0, "roll_deg": 0.0, "eta_s": 114.0,
				"position_m": [0.0, 0.0, 0.0], "velocity_mps": [18.0, 0.0, 0.0],
				"nav_guidance": {
					"brake_capable": true, "brake_state": "BURN_NOW", "flying_aft": true,
					"retro_locked": true, "retro_err_deg": 0.4, "prograde_err_deg": 179.6,
					"d_stop_m": 180.0, "brake_margin_m": 2400.0, "t_flip_s": 8.2,
					"t_stop_live_s": 11.4, "recommended_brake_throttle": 0.82,
				},
				"alerts": [
					{"code": "sensor_ping", "severity": "INFO", "text": "LIDAR ping emitted (3.0s sweep)", "acked": false},
					{"code": "incoming_salvo", "severity": "WARNING", "text": "Incoming salvo from corsair_01", "acked": false},
				],
				"tracks": {
					"corsair_01": {
						"kind": "hostile", "hostile": true, "lock_quality": "LOCKED",
						"position_m": [2000.0, 0.0, 0.0], "velocity_mps": [-4.0, 0.0, 0.0],
					},
				},
				"subsystems": {
					"drive_a": {"status": "NOMINAL"}, "drive_b": {"status": "NOMINAL"},
					"reactor": {"status": "NOMINAL"}, "radiators": {"status": "NOMINAL"},
					"sensors": {"status": "NOMINAL"}, "pd_turret": {"status": "NOMINAL"},
					"rcs_quad": {"status": "NOMINAL"}, "optics_cam": {"status": "NOMINAL"},
				},
				"compartments": {"atmo_status": "PRESSURIZED", "fire_count": 0, "breach_count": 0, "vacuum_count": 0},
			}
			hud.selected_target_id = "corsair_01"
			scene._buffer.latest = enc
			scene._apply_sortie_presentation()
			scene._sync_cic_panels()
			hud.update_flight(_pose_stub(), enc, _local_for(scene))
			await process_frame
			await process_frame
			var r_enc: Dictionary = hud.hud_rects
			var esb: Rect2 = r_enc.get("status_badge", Rect2())
			var esbt: Rect2 = r_enc.get("status_badge_text", Rect2())
			var ect: Rect2 = r_enc.get("compass_tape", Rect2())
			var edock: Rect2 = scene._cic_dock.get_global_rect()
			var enav: Rect2 = scene._helm_nav.get_global_rect()
			var eplot: Rect2 = scene._helm_plot.get_global_rect()
			check(_within_viewport(esb, vp), "%s encounter status_badge within viewport: %s" % [tag, str(esb)])
			check(_contains(esb, esbt), "%s encounter status_badge contains text: %s vs %s" % [tag, str(esb), str(esbt)])
			check(_clear(esb, ect), "%s encounter status_badge clears compass_tape (%s vs %s)" % [tag, str(esb), str(ect)])
			check(_clear(esb, edock), "%s encounter status_badge clears cic_dock (%s vs %s)" % [tag, str(esb), str(edock)])
			var eab: Rect2 = r_enc.get("assist_banner", Rect2())
			var eabt: Rect2 = r_enc.get("assist_banner_text", Rect2())
			check(_within_viewport(eab, vp) and _contains(eab, eabt), "%s assist_banner fits its text: %s vs %s" % [tag, str(eab), str(eabt)])
			check(_clear(eab, enav) and _clear(eab, eplot), "%s assist_banner clears HelmNav and HelmPlot" % tag)
			var efb: Rect2 = r_enc.get("flip_burn_banner", Rect2())
			var efbt: Rect2 = r_enc.get("flip_burn_banner_text", Rect2())
			check(_within_viewport(efb, vp) and _contains(efb, efbt), "%s flip_burn_banner fits its text: %s vs %s" % [tag, str(efb), str(efbt)])
			var eact: Rect2 = r_enc.get("action_line", Rect2())
			if eact.has_area():
				check(_within_viewport(eact, vp) and _clear(eact, edock) and _clear(eact, esb),
					"%s action_line clears viewport, dock and status_badge" % tag)
			var ecpa: Rect2 = r_enc.get("contact_detail", Rect2())
			var esubs: Rect2 = r_enc.get("subsystems_strip", Rect2())
			var eatmo: Rect2 = r_enc.get("atmo_strip", Rect2())
			check(_clear(ecpa, eplot) and _clear(ecpa, esubs) and _clear(esubs, eatmo),
				"%s CPA/subsystems/atmo stack cleanly and clear HelmPlot" % tag)
			var efid: Rect2 = r_enc.get("footer_identity", Rect2())
			var efkeys: Rect2 = r_enc.get("footer_keys", Rect2())
			check(_within_viewport(efid, vp) and _clear(efkeys, efid), "%s encounter footer fits cleanly" % tag)
			var tlines: Array = r_enc.get("motion_timing_lines", [])
			var spd_lbl: Rect2 = r_enc.get("motion_speed_lbl", Rect2())
			for ti in range(tlines.size()):
				var tr: Rect2 = tlines[ti]
				check(_clear(tr, spd_lbl), "%s timing line %d clears RELATIVE SPEED (%s vs %s)" % [tag, ti, str(tr), str(spd_lbl)])
				if ti + 1 < tlines.size():
					check(_clear(tr, tlines[ti + 1] as Rect2), "%s timing lines %d and %d do not overlap" % [tag, ti, ti + 1])
			# Verify new pre-flip COAST cue and RCS FINISH banner fit without overflow at both resolutions & scales
			enc["nav_guidance"] = {
				"brake_capable": true, "brake_state": "COAST", "flying_aft": false,
				"retro_locked": false, "retro_err_deg": 176.0, "prograde_err_deg": 4.0,
				"d_stop_m": 420.0, "brake_margin_m": 110.0, "t_flip_s": 6.4, "t_to_flip_s": 6.5,
			}
			hud.update_flight(_pose_stub(), enc, _local_for(scene))
			await process_frame
			var r_pre: Dictionary = hud.hud_rects
			var pfb: Rect2 = r_pre.get("flip_burn_banner", Rect2())
			var pfbt: Rect2 = r_pre.get("flip_burn_banner_text", Rect2())
			check(_within_viewport(pfb, vp) and _contains(pfb, pfbt), "%s pre-flip banner fits its text: %s vs %s" % [tag, str(pfb), str(pfbt)])

			enc["nav_guidance"] = {
				"brake_capable": true, "brake_state": "COAST", "flying_aft": false,
				"retro_locked": false, "retro_err_deg": 12.0, "prograde_err_deg": 168.0,
				"d_stop_m": 12.0, "brake_margin_m": 38.0, "rcs_finish": true,
			}
			enc["range_m"] = 50.0
			enc["speed_mps"] = 1.4
			hud.update_flight(_pose_stub(), enc, _local_for(scene))
			await process_frame
			var r_rcs: Dictionary = hud.hud_rects
			var rfb: Rect2 = r_rcs.get("flip_burn_banner", Rect2())
			var rfbt: Rect2 = r_rcs.get("flip_burn_banner_text", Rect2())
			check(_within_viewport(rfb, vp) and _contains(rfb, rfbt), "%s rcs_finish banner fits its text: %s vs %s" % [tag, str(rfb), str(rfbt)])
			print("HUD scaling checked at ", tag, " status_badge=", esb, " sz=", r_enc.get("status_badge_font_size"))

	scene._main_menu.settings_panel.set_ui_scale(1.0)
	scene.queue_free()
	await process_frame
	for msg in failures:
		push_error(msg)
	if failures.is_empty():
		print("test_hud_scaling: all checks passed")
	quit(0 if failures.is_empty() else 1)
