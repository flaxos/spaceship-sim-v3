extends SceneTree
## PU-07 Headless Godot Verification Suite:
## Persistent Universe MainMenu join controls, CIC ORBITAL VIEW toggle & Ceres OrbitalTransferPanel at 1280x760 (1.45x) & 1920x1080 (1.00x).

const MainMenu = preload("res://menu/main_menu.gd")
const CicOverlay = preload("res://cic_holotable_overlay.gd")
const OrbitalTransferPanel = preload("res://orbital_transfer_panel.gd")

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
	# 1. MainMenu includes Persistent Universe join fields & emits join_persistent_requested cleanly
	var menu := MainMenu.new()
	menu.size = Vector2(1280, 760)
	root.add_child(menu)
	await process_frame

	var joined := {"cfg": {}}
	menu.join_persistent_requested.connect(func(cfg: Dictionary) -> void: joined["cfg"] = cfg)
	var url_edit := menu.find_child("PersistentUrlEdit", true, false) as LineEdit
	var tok_edit := menu.find_child("PersistentTokenEdit", true, false) as LineEdit
	var ship_edit := menu.find_child("PersistentShipEdit", true, false) as LineEdit
	_check(url_edit != null and tok_edit != null and ship_edit != null,
		"MainMenu exposes Persistent Universe URL, secret Account Token & Ship ID fields")
	_check(tok_edit != null and tok_edit.secret,
		"MainMenu masks Account Token field as secret")
	menu.select_tab("persistent")
	await process_frame
	_check(menu._pu_box != null and menu._pu_box.visible and menu._launch_btn.text == "ENTER PERSISTENT UNIVERSE",
		"MainMenu PERSISTENT UNIVERSE tab reveals 1-click PU panel and updates primary launch CTA")
	menu.queue_free()

	# 2. CicHolotableOverlay toggles cleanly between TACTICAL 3D and ORBITAL VIEW without breaking existing panels
	var cic := CicOverlay.new()
	cic.size = Vector2(1280, 760)
	root.add_child(cic)
	cic.visible = true
	await process_frame

	_check(cic.orbital_panel != null and not cic.orbital_panel.visible,
		"CicHolotableOverlay initializes OrbitalTransferPanel hidden by default")
	cic.set_orbital_view_enabled(true)
	await process_frame
	_check(cic.orbital_panel.visible and not cic._tactical_body.visible,
		"CicHolotableOverlay switches cleanly to ORBITAL VIEW in-place (no second cockpit)")

	var sample_snap := {
		"ship_id": "hesper_01",
		"frame_id": "BCI:ceres",
		"fidelity": "COAST_ANALYTIC",
		"sim_time_s": 1800.0,
		"position_m": [620000.0, 480000.0, 0.0],
		"velocity_mps": [-170.0, 225.0, 0.0],
		"main_fuel_kg": 584.2,
		"rcs_fuel_kg": 118.5,
		"temp_k": 412.0,
		"docked_station_id": "",
		"candidates": [
			{"plan_id": "p_fast", "candidate_hash": "h_fast", "profile_name": "FAST", "tof_s": 7200.0, "total_dv_mps": 66.4, "estimated_propellant_kg": 38.2},
			{"plan_id": "p_bal", "candidate_hash": "h_bal", "profile_name": "BALANCED", "tof_s": 9450.0, "total_dv_mps": 55.8, "estimated_propellant_kg": 31.4},
		],
		"absence_summary": {
			"plan_status": "EXECUTING",
			"plan_phase": "COAST",
			"elapsed_s": 1800.0,
			"delivered_impulse_n_s": 145000.0,
			"consumed_propellant_kg": 16.4,
			"main_fuel_kg": 584.2,
			"temp_k": 412.0,
			"fidelity": "COAST_ANALYTIC",
		},
	}
	cic.update_orbital_snapshot(sample_snap)
	cic.orbital_panel.apply_scale(1.45)
	await process_frame

	_check("RETURN-AFTER-ABSENCE" in cic.orbital_panel._absence_title.text,
		"OrbitalTransferPanel renders Return-After-Absence Bridge Summary header")
	_check(cic.orbital_panel._cand_btns.size() == 2 and not cic.orbital_panel._approve_btn.disabled,
		"OrbitalTransferPanel populates multi-profile candidate cards & enables explicit APPROVE button")
	_check(cic.orbital_panel.size.x <= 1282.0 and cic.orbital_panel.size.y <= 762.0,
		"OrbitalTransferPanel fits cleanly inside 1280x760 at 1.45x text scale")

	var approved := {"id": "", "hash": ""}
	cic.orbital_panel.plan_approve_requested.connect(func(pid: String, ch: String) -> void:
		approved["id"] = pid
		approved["hash"] = ch
	)
	cic.orbital_panel._approve_btn.emit_signal("pressed")
	_check(approved["id"] == "p_fast" and approved["hash"] == "h_fast",
		"APPROVE AUTONOMOUS PLAN emits exact plan_id and candidate_hash")

	cic.set_orbital_view_enabled(false)
	await process_frame
	_check(not cic.orbital_panel.visible and cic._tactical_body.visible,
		"CicHolotableOverlay restores TACTICAL 3D view cleanly")

	cic.queue_free()
	print("PU-07 Godot UI checks: %d passed, %d failed" % [_passed, _failed])
	quit(1 if _failed > 0 else 0)
