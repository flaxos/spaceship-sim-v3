extends SceneTree
## PU-23 · Native Godot Multi-Crew PU Engineering (F6), Ops (F7), 6-Deck DC, Stealth/EW & Bounty/Commission UI test (ADR-111).

const PuClient = preload("res://pu_client.gd")

var failures: Array[String] = []


func _initialize() -> void:
	call_deferred("run")


func check(ok: bool, msg: String) -> void:
	if not ok:
		failures.append(msg)


func run() -> void:
	# 1. Verify PuClient.build_flight_snapshot maps PU-23 Engineering/DC/Stealth/Juice/EW fields cleanly
	var client := PuClient.new()
	root.add_child(client)
	client.ship_id = "hesper_01"
	var my_sess := client.session_id()
	client.latest_universe = {"epoch": "pu23", "clock": {"tick_index": 420, "sim_time_ns": "7000000000", "rate_num": 1}}
	client.latest_raw_state = {
		"ship_id": "hesper_01",
		"hull_id": "corvette_escort",
		"epoch": "pu23",
		"armed": true,
		"seat_owners": {"helm": my_sess, "engineering": my_sess, "ops": my_sess},
		"orbital_state": {
			"fidelity": "ACTIVE",
			"q_wxyz": [1.0, 0.0, 0.0, 0.0],
			"omega_rad_s": [0.0, 0.0, 0.0],
			"engineering": {
				"main_fuel_kg": 1900.0, "main_fuel_cap_kg": 2800.0,
				"rcs_fuel_kg": 130.0, "rcs_fuel_cap_kg": 150.0,
				"reactor_power_w": 500000.0, "temp_k": 510.0, "t_warn_k": 780.0,
				"radiator_deployed": false, "hull_integrity": 0.78, "stim_load": 0.30,
			},
		},
		"bridge_view": {
			"origin_frame_id": "BCI:ceres",
			"frame_revision": 4,
			"combat": {
				"railgun_ammo": 14, "railgun_ammo_cap": 18, "torpedo_ammo": 3, "torpedo_ammo_cap": 4,
				"cm_ammo": 6, "pd_ammo": 40, "pd_capacitor_mj": 10.5, "pd_capacitor_max_mj": 12.0,
				"pdc_mode": "INTERCEPT", "ping_active": true, "ping_remaining_s": 18.0,
				"radiator_deployed": false, "ir_signature_kw": 2.4,
				"jammer_enabled": true, "jammer_active": true,
				"target_subsystem": "reactor",
				"juice_doses": 2, "juice_doses_cap": 3, "juice_active": true, "juice_timer_s": 42.0,
				"stim_load": 0.30, "effective_max_safe_g": 1.75,
				"subsystems": {
					"drive_a": {"health": 0.55, "status": "DEGRADED"},
					"reactor": {"health": 0.90, "status": "NOMINAL"},
				},
				"compartments": {
					"atmo_status": "BREACH", "mean_pressure_kpa": 88.2,
					"vacuum_count": 0, "fire_count": 1, "breach_count": 1, "dc_deck": "drive_bay",
					"decks": [
						{"id": "bridge", "label": "Bridge", "pressure_kpa": 101.3, "o2_pct": 21.0, "temp_k": 295.0, "fire_level": 0.0, "breach_rate": 0.0, "coolant_leak": 0.0, "hatch_sealed": true, "vent_open": false, "pressurizing": false, "dc_team": false, "vacuum": false, "state": "NOMINAL"},
						{"id": "drive_bay", "label": "Drive Bay", "pressure_kpa": 42.0, "o2_pct": 9.0, "temp_k": 380.0, "fire_level": 0.45, "breach_rate": 0.40, "coolant_leak": 0.15, "hatch_sealed": true, "vent_open": false, "pressurizing": false, "dc_team": true, "vacuum": false, "state": "FIRE"},
					],
				},
			},
			"telemetry": {
				"heading_deg": 90.0, "pitch_deg": 0.0, "roll_deg": 0.0,
				"velocity_frame": "BODY_ORBIT", "hud_rel_velocity_mps": [0.0, 290.0, 0.0],
				"body_orbit_velocity_mps": [0.0, 290.0, 0.0], "speed_mps": 290.0, "range_m": 2500.0,
				"closing_mps": 0.0, "altitude_m": 230270.0, "accel_g": 0.0, "delivered": 0.0,
				"nav_guidance": {"brake_state": "COAST"},
			},
		},
	}

	var snap: Dictionary = client.build_flight_snapshot()
	check(not bool(snap.get("radiator_deployed", true)), "Snapshot must reflect retracted stealth radiators")
	check(bool(snap.get("jammer_active", false)), "Snapshot must reflect active EW jammer")
	check(str(snap.get("target_subsystem", "")) == "reactor", "Snapshot must preserve called-shot target_subsystem")
	check(int(snap.get("juice_doses", 0)) == 2 and bool(snap.get("juice_active", false)), "Snapshot must reflect G-Juice doses & active timer")
	check(snap.get("compartments") is Dictionary and str((snap["compartments"] as Dictionary).get("dc_deck", "")) == "drive_bay", "Snapshot must forward 6-deck compartments")
	client.queue_free()
	await process_frame

	# 2. Load live Helm scene in PU mode (with standalone _link.version == 0!) and verify F6 Engineering & F7 Ops!
	root.size = Vector2i(1280, 760)
	var scene = load("res://helm.tscn").instantiate()
	root.add_child(scene)
	scene.set_process(false)
	await process_frame
	if scene._main_menu != null:
		scene._main_menu.visible = false
	scene._pu_client.active = true
	scene._pu_client.ship_id = "hesper_01"
	scene._on_pu_flight_snapshot(snap)

	# Verify F6 opens EngineeringPanel & F7 opens OpsPanel in PU mode even when standalone _link.version == 0
	var ev_f6 := InputEventKey.new()
	ev_f6.keycode = KEY_F6
	ev_f6.pressed = true
	scene._input(ev_f6)
	check(scene._engineering.visible, "F6 must open EngineeringPanel in PU mode")
	scene._engineering.update_state(snap, true)
	check(scene._engineering._atmo_lbl.text.contains("BREACH") and scene._engineering._atmo_lbl.text.contains("DRIVE_BAY"), "EngineeringPanel must render live PU compartment breach & DC deck: %s" % scene._engineering._atmo_lbl.text)
	check(scene._engineering._juice_btn.text.contains("JUICE ON (2)"), "EngineeringPanel must render active PU G-Juice: %s" % scene._engineering._juice_btn.text)

	var ev_f7 := InputEventKey.new()
	ev_f7.keycode = KEY_F7
	ev_f7.pressed = true
	scene._input(ev_f7)
	check(scene._ops.visible, "F7 must open OpsPanel in PU mode")
	scene._ops.update_state(snap)
	check(scene._ops._jam_btn.text == "JAM: ON", "OpsPanel must render live PU EW jammer state, got '%s'" % scene._ops._jam_btn.text)
	check(scene._ops._sub_btn.text == "SUB: REACTOR", "OpsPanel must render live PU called-shot subsystem, got '%s'" % scene._ops._sub_btn.text)

	# 3. Verify OrbitalTransferPanel exposes Pirate Bounty Board & conditional Commission MK2 button at 1.45x scale!
	var op = scene._cic_holotable.orbital_panel
	var bty_acc: Array[String] = []
	var bty_can: Array[String] = []
	var comm_req: Array[String] = []
	op.bounty_accept_requested.connect(func(b: String) -> void: bty_acc.push_back(b))
	op.bounty_cancel_requested.connect(func(b: String) -> void: bty_can.push_back(b))
	op.commission_replacement_requested.connect(func(s: String) -> void: comm_req.push_back(s))

	check(op._bounty_opt != null and op._accept_bounty_btn != null and op._cancel_bounty_btn != null and op._commission_btn != null, "OrbitalTransferPanel must expose Bounty Board & Commission MK2 controls")
	op.set_orbital_snapshot({
		"fidelity": "ACTIVE",
		"docked_station_id": "",
		"bounties": [
			{"bounty_id": "bty_ceres_01", "title": "Pallas Syndicate Raider", "status": "OFFERED", "reward_cr": 900.0},
		],
	})
	check(not op._commission_btn.visible, "COMMISSION MK2 must stay hidden when ship is ACTIVE")
	check(not op._accept_bounty_btn.disabled and op._cancel_bounty_btn.disabled, "OFFERED bounty must enable ACCEPT and disable CANCEL")
	op._accept_bounty_btn.pressed.emit()
	check(bty_acc == ["bty_ceres_01"], "ACCEPT BOUNTY must emit bounty_accept_requested, got %s" % str(bty_acc))

	op.set_orbital_snapshot({
		"fidelity": "DESTROYED",
		"docked_station_id": "",
		"bounties": [
			{"bounty_id": "bty_ceres_01", "title": "Pallas Syndicate Raider", "status": "ACTIVE", "reward_cr": 900.0},
		],
	})
	check(op._commission_btn.visible and not op._commission_btn.disabled, "COMMISSION MK2 must appear & enable when ship is DESTROYED")
	check(op._accept_bounty_btn.disabled and not op._cancel_bounty_btn.disabled, "ACTIVE bounty must enable CANCEL and disable ACCEPT")
	op._cancel_bounty_btn.pressed.emit()
	op._commission_btn.pressed.emit()
	check(bty_can == ["bty_ceres_01"], "CANCEL BTY must emit bounty_cancel_requested, got %s" % str(bty_can))
	check(comm_req.size() == 1, "COMMISSION MK2 must emit commission_replacement_requested")

	op.apply_scale(1.45)
	check(op._accept_bounty_btn.get_theme_font_size("font_size") >= 14 and op._commission_btn.get_theme_font_size("font_size") >= 14, "Bounty & Commission buttons must scale cleanly at 1.45x")

	scene.queue_free()
	await process_frame

	if failures.is_empty():
		print("PASS test_pu23_multicrew_eng_ops_bounty_ui")
		quit(0)
	else:
		for f in failures:
			printerr("FAIL: ", f)
		quit(1)
