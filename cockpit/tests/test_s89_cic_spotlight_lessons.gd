extends SceneTree
## Sprint 89 Headless Godot Verification Suite:
## Spotlight-Guided Low-Text Tactical Lessons 2A & 2B Coach Overlay, Typography, Spotlights & 1280x760/1920x1080 Fit.

const CicOverlay = preload("res://cic_holotable_overlay.gd")

var _failed := 0


func _check(cond: bool, msg: String) -> void:
	if not cond:
		push_error("FAIL [S89]: " + msg)
		_failed += 1


func _init() -> void:
	call_deferred("_run")


func _make_snap(rev: int, coach: Dictionary, held: Array = ["tactical"], options: Array = []) -> Dictionary:
	return {
		"epoch": "s89_gd",
		"session": "cadet",
		"revision": rev,
		"tick": 100 + rev * 10,
		"sim_time_s": float(100 + rev * 10) / 60.0,
		"fixture": "tactical_weapons_01",
		"ship_id": "meridian",
		"hull_id": "corvette_escort",
		"held_seats": held,
		"enabled_seats": ["tactical"],
		"seat_owners": {"tactical": "cadet" if not held.is_empty() else null},
		"position_m": [0.0, 0.0, 0.0],
		"velocity_mps": [10.0, 0.0, 0.0],
		"q": [1.0, 0.0, 0.0, 0.0],
		"heading_deg": 0.0,
		"sensors_online": true,
		"sensor_mode": "ACTIVE",
		"pd_capacitor_mj": 4.8,
		"pd_capacitor_max_mj": 5.0,
		"pd_ammo": 48,
		"cm_ammo": 16,
		"probe_ammo": 4,
		"ordnance_family": "missile",
		"ordnance_ammo": 10,
		"torpedo_ammo": 8,
		"torpedo_ammo_cap": 8,
		"railgun_ammo": 24,
		"railgun_ammo_cap": 24,
		"hardpoints": {"pd_turrets": 2, "railguns": 1, "torpedo_tubes": 2},
		"pdc": {"mode": "HOLD", "blind_arc_active": false},
		"fire_control": {"state": "LOCKED", "target_id": "drone_bravo", "progress": 1.0},
		"tracks": {
			"drone_bravo": {
				"kind": "ship", "hostile": true, "lost": false, "lock_quality": "LOCKED",
				"hull_id": "kestrel_recon", "position_m": [1600.0, 240.0, 35.0],
				"velocity_mps": [10.0, 0.0, 0.0], "range_m": 1618.0, "last_seen_tick": 100 + rev * 10,
			},
			"hulk_charlie": {
				"kind": "ship", "hostile": true, "lost": false, "lock_quality": "LOCKED",
				"hull_id": "heavy_tug", "position_m": [1900.0, -420.0, -45.0],
				"velocity_mps": [10.0, 0.0, 0.0], "range_m": 1946.0, "last_seen_tick": 100 + rev * 10,
			},
		},
		"thermal_flares": [
			{
				"id": "flare_1", "bearing_unit": [0.85, 0.52, 0.02], "cone_deg": 9.5,
				"band": "TORCH", "first_tick": 10, "last_tick": 100, "expires_tick": 1500, "active_burn": true,
			}
		],
		"alerts": [],
		"threats": [],
		"tactical": {
			"sprint": 89, "title": "Tactical Weapons", "step": int(coach.get("step", 1)), "total": int(coach.get("total", 5)),
			"stage": "Live-fire drill", "brief": "Verbose legacy summary", "hint": "Verbose legacy hint",
			"role": "tactical", "owner": "tactical", "serial": rev, "state": "ACTIVE",
			"options": options, "metrics": [], "log": [],
			"coach": coach,
		},
	}


func _run() -> void:
	root.size = Vector2i(1280, 760)
	var ov := CicOverlay.new()
	ov.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	root.add_child(ov)
	await process_frame
	ov.visible = true
	await process_frame

	var claimed := []
	var tac_acts := []
	ov.seat_claim_requested.connect(func(st: String) -> void: claimed.push_back(st))
	ov.tactical_action_requested.connect(func(a: String, s: int) -> void: tac_acts.push_back([a, s]))

	# 1. Unclaimed watch shows Claim Tactical Watch + btn:claim spotlight & hides verbose left-rail text
	var c0 := {
		"lesson_id": "tactical_weapons_01", "step": 1, "total": 5,
		"headline": "1 · CLAIM TACTICAL WEAPONS WATCH",
		"body": "Auto-Helm holds 10 m/s. Claim Tactical watch to energise weapons.",
		"action_pill": "Click Claim Tactical Watch",
		"spotlight": "btn:claim",
		"why": "In dedicated Tactical watch, Auto-Helm flies the ship automatically.",
		"correction": "",
	}
	ov.update_state(_make_snap(1, c0, [], [["assist_lock_drive", "Auto-Lock Drone Bravo"]]), "drone_bravo", false, true)
	await process_frame
	await process_frame

	var sp: Control = ov._spotlight
	_check(sp != null and sp.visible, "CicLessonSpotlight becomes visible when tactical.coach is present")
	_check(not ov._lesson_body.visible and not ov._lesson_guidance.visible,
		"Verbose left-rail lesson text stays collapsed when Top-Center Coach Strip is active")
	_check(sp._headline_lbl.get_theme_font_size("font_size") >= 16,
		"Coach Strip headline uses large crisp type (>= 16 px, got %d)" % sp._headline_lbl.get_theme_font_size("font_size"))
	_check(sp._body_lbl.get_theme_font_size("font_size") >= 13,
		"Coach Strip body uses comfortable readable type (>= 13 px, got %d)" % sp._body_lbl.get_theme_font_size("font_size"))
	_check(sp._claim_btn.visible and sp.get_claim_button_rect().size.x > 20.0,
		"Coach Strip Claim Tactical Watch button is visible with valid spotlight rect")
	sp._claim_btn.pressed.emit()
	_check(claimed == ["tactical"], "Clicking Coach Strip Claim button emits seat_claim_requested('tactical')")

	# 2. Expandable "? Why" drawer toggles cleanly and collapses on next step
	_check(not sp._why_panel.visible, "? Why drawer starts collapsed by default")
	sp._why_btn.pressed.emit()
	await process_frame
	_check(sp._why_panel.visible and "Auto-Helm" in sp._why_lbl.text, "? Why button expands explanation drawer")

	# 3. UI Spotlight resolution for Tactical Deck controls (Sensors, Probes, Lock, Subsystems, Weapons, Rail Align, PDC, Decoys)
	var btn_keys := ["btn:probe", "btn:ping", "btn:lock", "btn:sub_drive_a", "btn:sub_reactor", "btn:salvo", "btn:torp", "btn:rail_align", "btn:pdc_mode", "btn:decoy"]
	var rev_i := 2
	for bk in btn_keys:
		var cb := {
			"lesson_id": "tactical_weapons_01", "step": 2, "total": 5,
			"headline": "TEST · " + bk.to_upper(),
			"body": "Verify spotlight targeting for " + bk,
			"action_pill": "Click " + bk,
			"spotlight": bk,
			"why": "Spotlight verification.",
			"correction": "",
		}
		ov.update_state(_make_snap(rev_i, cb, ["tactical"], [["assist_fire_ripple", "Fire 2x Missile Ripple"]]), "drone_bravo", false, true)
		await process_frame
		await process_frame
		var r: Rect2 = ov.get_spotlight_rect(bk)
		_check(r.size.x > 16.0 and r.size.y > 12.0,
			"Spotlight resolves real visible Rect2 for %s (got %s)" % [bk, str(r)])
		rev_i += 1
	_check(not sp._why_panel.visible, "? Why drawer auto-collapses on step advance")
	_check(ov.action_available("assist_fire_ripple") and ov.submit_action("assist_fire_ripple"),
		"CicHolotableOverlay action_available/submit_action stay compatible with Coach Strip buttons")
	_check(tac_acts.size() == 1 and str(tac_acts[0][0]) == "assist_fire_ripple",
		"Coach Strip action submission emits tactical_action_requested")

	# 4. 3D Spotlight resolution for own ship, confirmed contacts, and heat flare
	ov.holotable.recenter_own_ship(true)
	await process_frame
	for sk3 in ["3d:own", "3d:drone_bravo", "3d:hulk_charlie"]:
		var pinfo: Dictionary = ov.get_3d_spotlight_pos(sk3)
		_check(bool(pinfo.get("ok", false)) and (pinfo.get("pos") is Vector2),
			"3D Spotlight projects %s cleanly into viewport (got %s)" % [sk3, str(pinfo)])

	# 5. Layout fit at 1280x760 and 1920x1080 at 1.00x and 1.45x (Coach Strip stays cleanly inside center viewport!)
	for res in [Vector2i(1280, 760), Vector2i(1920, 1080)]:
		root.size = res
		for sc in [1.0, 1.45]:
			ov.set_ui_scale(sc)
			rev_i += 1
			ov.update_state(_make_snap(rev_i, {
				"lesson_id": "tactical_weapons_01", "step": 4, "total": 5,
				"headline": "4 · ALIGN & FIRE SPINAL RAILGUN",
				"body": "Reactor aim locked on Hulk Charlie. Click Align & Fire Rail so Auto-Helm slews Meridian and fires.",
				"action_pill": "Click Align & Fire Rail in Section 3",
				"spotlight": "btn:rail_align",
				"why": "Fixed spinal railgun shoots 1,800 m/s slugs.",
				"correction": "",
			}, ["tactical"], [["assist_rail_shot", "Aim Reactor & Align/Fire Rail"]]), "hulk_charlie", false, true)
			await process_frame
			await process_frame
			var cr: Rect2 = ov.get_center_rect()
			var pr: Rect2 = Rect2(sp._coach_panel.position, sp._coach_panel.size)
			_check(pr.position.x >= cr.position.x - 2.0 and pr.end.x <= cr.end.x + 2.0 and pr.end.y <= cr.position.y + cr.size.y * 0.55,
				"Coach Strip fits inside center 3D viewport at %dx%d %.2fx (panel=%s center=%s)" % [res.x, res.y, sc, str(pr), str(cr)])

	# 6. Hides cleanly when tactical.coach is absent (non-lesson scenario)
	var plain := _make_snap(rev_i + 1, {}, ["helm", "ops"], [])
	plain.erase("tactical")
	ov.update_state(plain, "drone_bravo", false, true)
	await process_frame
	_check(not sp.visible, "CicLessonSpotlight hides cleanly outside coached lessons")

	ov.queue_free()
	await process_frame
	if _failed > 0:
		quit(1)
		return
	print("test_s89_cic_spotlight_lessons: all checks passed")
	quit(0)
