extends SceneTree
## Pre-PU-08 Headless Godot UI, Audio & Client Regressions Suite

const CombatHotkeys = preload("res://combat_hotkeys.gd")
const CicOverlay = preload("res://cic_holotable_overlay.gd")
const OrbitalTransferPanel = preload("res://orbital_transfer_panel.gd")
const PuClient = preload("res://pu_client.gd")
const MainMenu = preload("res://menu/main_menu.gd")
const OpsMap3D = preload("res://ops_map_3d.gd")
const HotasWizard = preload("res://menu/hotas_wizard.gd")
const CalibrationPanel = preload("res://calibration_panel.gd")
const PilotInput = preload("res://pilot_input.gd")
const SoundEngine = preload("res://sound_engine.gd")

var _passed := 0
var _failed := 0


func _check(cond: bool, msg: String) -> void:
	if cond:
		_passed += 1
		print("[PASS] ", msg)
	else:
		_failed += 1
		push_error("[FAIL] " + msg)
		print("[FAIL] ", msg)


func _init() -> void:
	call_deferred("_run")


func _run() -> void:
	# 1. CombatHotkeys uses target_id on pdc_burst ([5]) and pdc_priority ([8])
	var hk := CombatHotkeys.new()
	var csnap := {
		"armed": true,
		"held_seats": ["helm", "ops"],
		"tracks": {"t1": {"id": "t1", "hostile": true, "lost": false, "range_m": 1500.0}},
		"threats": [
			{"id": "th_a", "priority": true},
			{"id": "th_b", "priority": false},
		],
	}
	var a5 := hk.resolve_key(KEY_5, false, csnap, "t1", true, 1000)
	_check(a5.demand.params.get("target_id", "") == "th_a" and not a5.demand.params.has("threat_id"),
		"CombatHotkeys KEY_5 sends target_id instead of stale threat_id")
	var a8 := hk.resolve_key(KEY_8, false, csnap, "t1", true, 1200)
	_check(a8.demand.params.get("target_id", "") == "th_b" and not a8.demand.params.has("threat_id"),
		"CombatHotkeys KEY_8 sends target_id instead of stale threat_id")

	# 2. CicHolotableOverlay: [;] alert_ack, palette/scale forwarding & suppresses tactical keys in orbital view
	var cic := CicOverlay.new()
	cic.size = Vector2(1280, 760)
	root.add_child(cic)
	cic.visible = true
	await process_frame
	var acked := {"n": 0}
	cic.alert_ack_requested.connect(func() -> void: acked["n"] += 1)
	var sem_ok := cic.handle_cic_key(KEY_SEMICOLON, true, false)
	_check(sem_ok and acked["n"] == 1, "CicHolotableOverlay maps SEMICOLON to alert_ack_requested")
	cic.set_ui_scale(1.3)
	cic.set_palette_mode("HIGH_CONTRAST")
	_check(is_equal_approx(cic.orbital_panel.ui_font_scale, 1.3) and cic.orbital_panel.palette_mode == "HIGH_CONTRAST",
		"CicHolotableOverlay forwards scale and palette_mode to OrbitalTransferPanel")
	cic.set_orbital_view_enabled(true)
	await process_frame
	var block_orb := cic.handle_cic_key(KEY_H, true, false)
	_check(not block_orb, "CicHolotableOverlay ignores tactical keys when OrbitalTransferPanel owns CIC")
	cic.queue_free()

	# 3. OrbitalTransferPanel: reserve choices include 30.0, helm button principal diff, admin recovery gate & card reuse
	var op := OrbitalTransferPanel.new()
	op.size = Vector2(1280, 760)
	root.add_child(op)
	await process_frame
	_check(30.0 in op._reserve_choices, "OrbitalTransferPanel includes default 30.0 kg fuel reserve choice")
	var snap_base := {
		"account_id": "acc_captain",
		"principal_is_admin": false,
		"lifecycle": "RECOVERY_REQUIRED",
		"sim_time_s": 120.0,
		"seat_owners": {"helm": "acc_crew:web"},
		"active_plan": {"plan_id": "p1", "status": "EXECUTING", "progress": {"phase": "COAST"}},
		"candidates": [
			{"plan_id": "c1", "candidate_hash": "h1", "profile_name": "BALANCED", "tof_s": 7200.0, "total_dv_mps": 55.0, "estimated_propellant_kg": 31.0},
		],
	}
	op.set_orbital_snapshot(snap_base)
	await process_frame
	_check(not op._recovery_bar.visible, "OrbitalTransferPanel hides admin recovery bar for non-admin account")
	_check("TAKEOVER HELM" in op._helm_seat_btn.text, "OrbitalTransferPanel distinguishes another account's helm seat")
	var helm_toggle := {"claim": null}
	op.helm_seat_toggled.connect(func(cl: bool) -> void: helm_toggle["claim"] = cl)
	op._helm_seat_btn.emit_signal("pressed")
	_check(helm_toggle["claim"] == true, "Clicking TAKEOVER HELM emits claim=true instead of invalid release")
	_check(op._hold_btn.disabled == false and op._resume_btn.disabled == true,
		"OrbitalTransferPanel Hold/Resume button disabled states follow EXECUTING status")
	var first_btn := op._cand_btns[0]
	op.set_orbital_snapshot(snap_base)
	await process_frame
	_check(op._cand_btns.size() == 1 and op._cand_btns[0] == first_btn,
		"OrbitalTransferPanel reuses candidate buttons when plan IDs match")
	snap_base["principal_is_admin"] = true
	op.set_orbital_snapshot(snap_base)
	await process_frame
	_check(op._recovery_bar.visible, "OrbitalTransferPanel shows recovery bar when principal_is_admin is true")
	op.queue_free()

	# 4. PuClient: action queue preserves back-to-back commands & action 401 blocks cleanly
	var pu := PuClient.new()
	root.add_child(pu)
	await process_frame
	pu.active = true
	pu.server_url = "http://127.0.0.1:9"
	pu._action_in_flight = true
	pu._pending_action_kind = "service_refuel_main"
	pu.compute_plans("ceres_high_depot")
	pu.update_standing_orders({"min_fuel_reserve_kg": 40.0})
	_check(pu._action_queue.size() == 2, "PuClient queues consecutive actions FIFO instead of cancelling previous")
	var auth_ev := {"code": 0}
	pu.auth_failed.connect(func(code: int, _m: String) -> void: auth_ev["code"] = code)
	pu._on_action_completed(HTTPRequest.RESULT_SUCCESS, 401, PackedStringArray(), PackedByteArray())
	_check(pu._auth_blocked and auth_ev["code"] == 401, "PuClient 401 on action request triggers auth_failed & stops poll")
	pu.queue_free()

	# 5. MainMenu: hides sortie right-card controls on persistent/multiplayer & validates port
	var menu := MainMenu.new()
	menu.size = Vector2(1280, 760)
	root.add_child(menu)
	await process_frame
	menu.select_tab("persistent")
	await process_frame
	_check(not menu._diff_row.visible and not menu._crew_row.visible and not menu._drydock_btn.visible,
		"MainMenu hides scenario difficulty, crew mode & drydock on PERSISTENT tab")
	menu.select_tab("multiplayer")
	await process_frame
	menu._port_edit.text = "99999"
	var joined_remote := {"called": false}
	menu.join_remote_requested.connect(func(_c: Dictionary) -> void: joined_remote["called"] = true)
	menu.trigger_launch()
	_check(not joined_remote["called"] and "1 and 65535" in menu._status_lbl.text,
		"MainMenu validates invalid multiplayer TCP port instead of emitting local launch or bad port")
	menu.queue_free()

	# 6. OpsMap3D & PilotInput tuning sync & SoundEngine stop_all_audio
	var map := OpsMap3D.new()
	root.add_child(map)
	await process_frame
	map.update_map({"position_m": [], "tracks": {}}, "")
	var z := map.cycle_zoom()
	_check(z > 0.0, "OpsMap3D handles empty position_m and cycle_zoom cleanly")
	map.queue_free()

	var pi := PilotInput.new()
	pi._profile["pitch"] = {"device": 0, "axis": 1, "deadzone": 0.14, "curve": 1.8}
	var hw := HotasWizard.new()
	hw.bind(pi, "")
	root.add_child(hw)
	await process_frame
	_check(is_equal_approx(hw._deadzone, 0.14) and is_equal_approx(hw._curve, 1.8),
		"HotasWizard syncs loaded deadzone/curve from PilotInput")
	var cp := CalibrationPanel.new()
	cp.bind(pi, "")
	root.add_child(cp)
	await process_frame
	_check(is_equal_approx(cp._deadzone, 0.14) and is_equal_approx(cp._curve, 1.8),
		"CalibrationPanel syncs loaded deadzone/curve from PilotInput")
	cp.queue_free()
	hw.queue_free()

	var se := SoundEngine.new()
	root.add_child(se)
	await process_frame
	se.rwr_active = true
	se.stop_all_audio()
	_check(not se.rwr_active and se.hull_hum_db <= -59.0,
		"SoundEngine.stop_all_audio clears active warning state and loop gains cleanly")
	se.queue_free()
	await process_frame
	await process_frame

	print("Pre-PU-08 Godot UI regressions: %d passed, %d failed" % [_passed, _failed])
	quit(1 if _failed > 0 else 0)
