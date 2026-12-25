extends SceneTree
## PU-47 Headless Godot UI Test: Native Burn Timeline, Progress Meters & Bridge Audio Cues (ADR-144)

const HelmScene := preload("res://helm.tscn")

var _passed := 0
var _failed := 0


func _check(cond: bool, msg: String) -> void:
	if cond:
		_passed += 1
		print("[PASS] " + msg)
	else:
		_failed += 1
		push_error("[FAIL] " + msg)
		print("[FAIL] " + msg)


func _init() -> void:
	call_deferred("_run")


func _run() -> void:
	root.size = Vector2i(1280, 760)
	await process_frame
	var helm := HelmScene.instantiate()
	root.add_child(helm)
	helm.set_process(false)
	await process_frame
	await process_frame

	helm._main_menu.settings_panel.set_palette("HIGH_CONTRAST")
	helm._main_menu.settings_panel.set_ui_scale(1.45)
	helm._cic_holotable.visible = true
	helm._cic_holotable.set_persistent_mode(true)
	helm._layout_cic_panels()
	await process_frame
	await process_frame

	var op: Control = helm._cic_holotable.orbital_panel
	_check(op != null and op.visible, "OrbitalTransferPanel visible in persistent mode")

	var cues: Array[String] = []
	op.pu_audio_cue_requested.connect(func(k: String) -> void: cues.push_back(k))

	var bt_card: Control = op.find_child("PuBurnTimelineCard", true, false) as Control
	var seg_a: Label = op.find_child("PuBurnSegAccel", true, false) as Label
	var seg_f: Label = op.find_child("PuBurnSegFlip", true, false) as Label
	var seg_b: Label = op.find_child("PuBurnSegBrake", true, false) as Label
	var eta_lbl: Label = op.find_child("PuBurnEtaReadout", true, false) as Label
	var xfer_wrap: Control = op.find_child("PuCargoTransferWrap", true, false) as Control
	var xfer_bar: ProgressBar = op.find_child("PuCargoTransferBar", true, false) as ProgressBar
	var xfer_lbl: Label = op.find_child("PuCargoTransferLabel", true, false) as Label
	var ref_wrap: Control = op.find_child("PuRefineryProgressWrap", true, false) as Control
	var ref_bar: ProgressBar = op.find_child("PuRefineryProgressBar", true, false) as ProgressBar
	var snd_btn: Button = op.find_child("PuSoundToggleBtn", true, false) as Button

	_check(bt_card != null and not bt_card.visible, "Burn timeline card hidden when idle")
	_check(xfer_wrap != null and not xfer_wrap.visible, "Cargo progress wrap hidden when idle")
	_check(ref_wrap != null and not ref_wrap.visible, "Refinery progress wrap hidden when idle")
	_check(snd_btn != null and snd_btn.text == "SOUND: ON" and op.is_pu_audio_enabled(), "Sound toggle starts ON")

	# Seed initial snapshot while docked & idle -> must NOT emit spurious cues on initial load!
	var snap := {
		"connected": true,
		"ship_id": "hesper_01",
		"ship_visible": true,
		"frame_id": "BCI:ceres",
		"fidelity": "DOCKED",
		"docked_station_id": "ceres_low_depot",
		"sim_time_s": 100.0,
		"rate_num": 8,
		"rate_den": 1,
		"paused": false,
		"main_fuel_kg": 2400.0,
		"main_fuel_cap_kg": 2800.0,
		"rcs_fuel_kg": 150.0,
		"temp_k": 310.0,
		"wallet_cr": 15000.0,
		"cargo": {
			"cargo_mass_kg": 0.0,
			"cargo_cap_kg": 2000.0,
			"wallet_cr": 15000.0,
			"transfers": [
				{"status": "ACTIVE", "direction": "LOAD", "commodity_id": "water_ice_kg", "moved_minor": 180000, "target_minor": 450000},
			],
		},
		"hangar": {
			"ok": true,
			"station_id": "ceres_low_depot",
			"station_name": "Ceres Low Depot",
			"used_kg": 200.0,
			"capacity_kg": 5000.0,
			"items": [],
			"recipes": [],
			"jobs": [
				{"job_id": "ref_pu47", "title": "Cryo-Ice Electrolysis", "batches": 2, "status": "IN_PROGRESS", "progress": 0.42, "remaining_s": 88.0},
			],
		},
		"active_plan": {},
		"absence_summary": {"plan_status": "IDLE", "plan_phase": "IDLE", "docked_station_id": "ceres_low_depot"},
		"pilot_summary": {"attention_level": "OK"},
		"bridge_view": {"comms_deck": {}},
	}
	op.set_orbital_snapshot(snap)
	await process_frame
	_check(cues.is_empty(), "Initial snapshot seeds audio silently with zero spurious cues")
	_check(xfer_wrap.visible and int(round(xfer_bar.value)) == 40 and "Water Ice" in xfer_lbl.text, "Cargo progress bar reflects active 40% water ice transfer")
	_check(ref_wrap.visible and int(round(ref_bar.value)) == 42, "Refinery progress bar reflects active 42% job")

	# Transition to undocked + executing ACCEL @ 8x rate (480s sim -> 1m 00s wall)
	var snap2 := snap.duplicate(true)
	snap2["docked_station_id"] = ""
	snap2["cargo"]["transfers"] = []
	snap2["active_plan"] = {
		"plan_id": "p47",
		"status": "EXECUTING",
		"accel_g": 0.3,
		"brachistochrone_telemetry": {"burn_phase": "ACCEL", "accel_g": 0.3, "flip_in_s": 240.0, "flip_passed": false},
	}
	snap2["absence_summary"] = {"plan_status": "EXECUTING", "plan_phase": "ACCEL", "eta_s": 480.0}
	op.set_orbital_snapshot(snap2)
	await process_frame

	_check(bt_card.visible, "Burn timeline visible during EXECUTING transfer")
	_check(seg_a.text.begins_with("[ACTIVE]") and seg_f.text.begins_with("[NEXT]") and seg_b.text.begins_with("[NEXT]"), "ACCEL stage highlighted cleanly")
	_check("0.30G" in eta_lbl.text and "Flip in 4m 00s" in eta_lbl.text and "Sim ETA 8m 00s" in eta_lbl.text and "(at 8x)" in eta_lbl.text and "Real-world wait 1m 00s" in eta_lbl.text,
		"Burn timeline computes 8x rate-scaled wall ETA: " + eta_lbl.text)
	_check(not xfer_wrap.visible, "Cargo progress wrap hides when transfer completes")
	_check("undock" in cues and "burn" in cues and "cargo" in cues, "Transition cues emitted cleanly: " + str(cues))

	# Verify SoundEngine handles PU cues cleanly in headless mode
	if helm._view != null and helm._view.sound_engine != null:
		_check(helm._view.sound_engine.last_pu_cue in ["pu_undock", "pu_burn", "pu_cargo"], "SoundEngine recorded last PU cue: " + helm._view.sound_engine.last_pu_cue)

	# Transition to FLIP -> BRAKE -> DOCKED + hail + alert
	var snap3 := snap2.duplicate(true)
	snap3["active_plan"]["brachistochrone_telemetry"] = {"burn_phase": "FLIP", "accel_g": 0.3, "flip_passed": false}
	snap3["paused"] = true
	op.set_orbital_snapshot(snap3)
	await process_frame
	_check(seg_a.text.begins_with("[DONE]") and seg_f.text.begins_with("[ACTIVE]") and "PAUSED" in eta_lbl.text,
		"FLIP stage highlighted and PAUSED wall ETA shown")

	var snap4 := snap3.duplicate(true)
	snap4["paused"] = false
	snap4["docked_station_id"] = "ceres_high_depot"
	snap4["active_plan"]["status"] = "EXECUTING"
	snap4["active_plan"]["brachistochrone_telemetry"] = {"burn_phase": "BRAKE", "accel_g": 0.3, "flip_passed": true}
	snap4["bridge_view"]["comms_deck"] = {"active_hail": {"hail_id": "hail_pu47"}}
	snap4["pilot_summary"] = {"attention_level": "ALERT"}
	op.set_orbital_snapshot(snap4)
	await process_frame
	_check(seg_f.text.begins_with("[DONE]") and seg_b.text.begins_with("[ACTIVE]"), "BRAKE stage highlighted after flip_passed")
	_check("dock" in cues and "hail" in cues and "alert" in cues, "Dock, hail, and alert cues emitted cleanly: " + str(cues))

	# Toggle sound OFF and verify cues stop firing
	cues.clear()
	snd_btn.pressed.emit()
	_check(not op.is_pu_audio_enabled() and snd_btn.text == "SOUND: OFF", "Sound toggle disables audio cleanly")
	var snap5 := snap4.duplicate(true)
	snap5["docked_station_id"] = ""
	op.set_orbital_snapshot(snap5)
	await process_frame
	_check(cues.is_empty(), "No cues emitted while SOUND: OFF")
	snd_btn.pressed.emit()
	_check(op.is_pu_audio_enabled() and cues == ["cargo"], "Re-enabling SOUND plays confirmation cue")

	# Verify panel fits 1280x760 @ 1.45x without horizontal bloat
	var min_sz: Vector2 = op.get_combined_minimum_size()
	_check(min_sz.x <= 1280.0 and min_sz.y <= 760.0, "Panel min size fits 1280x760 @ 1.45x: %s" % [str(min_sz)])

	print("PU-47 Godot UI: %d/%d checks passed (%d failed)" % [_checks_passed(), _passed + _failed, _failed])
	quit(0 if _failed == 0 else 1)


func _checks_passed() -> int:
	return _passed
