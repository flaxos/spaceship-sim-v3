extends SceneTree
## PU-25 · Native Godot PU Command Seat (F12), Battle-Stations RED & Drop-In AI Watch-Officers UI test (ADR-113).

const PuClient = preload("res://pu_client.gd")

var failures: Array[String] = []


func _initialize() -> void:
	call_deferred("run")


func check(ok: bool, msg: String) -> void:
	if not ok:
		failures.append(msg)


func run() -> void:
	# 1. Verify PuClient.build_flight_snapshot maps alert_condition, dc_priority_deck, iff_mode & watch_officers
	var client := PuClient.new()
	root.add_child(client)
	client.ship_id = "hesper_01"
	var my_sess := client.session_id()
	client.latest_universe = {"epoch": "pu25", "clock": {"tick_index": 600, "sim_time_ns": "10000000000", "rate_num": 1}}
	client.latest_raw_state = {
		"ship_id": "hesper_01",
		"hull_id": "corvette_escort",
		"epoch": "pu25",
		"armed": false,
		"seat_owners": {"helm": my_sess, "engineering": null, "ops": null, "command": my_sess},
		"orbital_state": {
			"fidelity": "ACTIVE",
			"q_wxyz": [1.0, 0.0, 0.0, 0.0],
			"omega_rad_s": [0.0, 0.0, 0.0],
			"engineering": {"main_fuel_kg": 1800.0, "main_fuel_cap_kg": 2800.0, "rcs_fuel_kg": 120.0, "rcs_fuel_cap_kg": 150.0, "temp_k": 340.0, "hull_integrity": 0.95},
		},
		"bridge_view": {
			"origin_frame_id": "BCI:ceres",
			"frame_revision": 6,
			"combat": {
				"hud_bus_online": true,
				"alert_condition": "RED",
				"dc_priority_deck": "drive_bay",
				"iff_mode": "DARK",
				"watch_officers": {
					"engineering": {"enabled": true, "doctrine": "CONSERVATIVE", "active": true, "last_action": "dc:drive_bay", "last_tick": 595},
					"ops": {"enabled": true, "doctrine": "AGGRESSIVE", "active": true, "last_action": "pdc:intercept", "last_tick": 598},
				},
				"railgun_ammo": 14, "railgun_ammo_cap": 18,
				"torpedo_ammo": 4, "torpedo_ammo_cap": 4,
				"pd_ammo": 1200, "pdc_mode": "INTERCEPT",
			},
			"telemetry": {
				"heading_deg": 90.0, "pitch_deg": 0.0, "roll_deg": 0.0,
				"velocity_frame": "BODY_ORBIT", "hud_rel_velocity_mps": [0.0, 290.0, 0.0],
				"body_orbit_velocity_mps": [0.0, 290.0, 0.0], "speed_mps": 290.0, "range_m": 2000.0,
				"closing_mps": 0.0, "altitude_m": 230270.0, "accel_g": 0.0, "delivered": 0.0,
				"nav_guidance": {"brake_state": "COAST"},
			},
		},
	}
	var snap: Dictionary = client.build_flight_snapshot()
	check(str(snap.get("alert_condition", "")) == "RED", "PuClient must forward alert_condition=RED")
	check(str(snap.get("dc_priority_deck", "")) == "drive_bay", "PuClient must forward dc_priority_deck=drive_bay")
	check(str(snap.get("iff_mode", "")) == "DARK", "PuClient must forward iff_mode=DARK")
	var wos: Dictionary = snap.get("watch_officers", {})
	check(bool((wos.get("engineering", {}) as Dictionary).get("active", false)), "PuClient must forward active engineering watch officer")
	check(str((wos.get("ops", {}) as Dictionary).get("doctrine", "")) == "AGGRESSIVE", "PuClient must forward ops watch officer doctrine")
	client.queue_free()
	await process_frame

	# 2. Load live Helm scene in PU mode -> verify CMD dock button, F12 CommandPanel, RED alert & human yield!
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
	scene._sync_cic_panels()

	check(scene._dock_btns.has("cmd") and scene._dock_btns["cmd"].visible, "PU CIC dock must show CMD button")

	# Pressing F12 must open CommandPanel in PU mode even with standalone _link.version == 0
	var ev_f12 := InputEventKey.new()
	ev_f12.keycode = KEY_F12
	ev_f12.pressed = true
	scene._input(ev_f12)
	check(scene._command.visible, "F12 must open CommandPanel in PU mode")

	scene._command.update_state(snap)
	check(scene._command._alert_lbl.text.contains("COND RED"), "CommandPanel must show COND RED: %s" % scene._command._alert_lbl.text)
	check(scene._command._alert_lbl.text.contains("IFF DARK"), "CommandPanel must show IFF DARK: %s" % scene._command._alert_lbl.text)
	check(scene._command._status_lbl.text.contains("WO:2"), "CommandPanel status must report WO:2 active: %s" % scene._command._status_lbl.text)
	check(scene._command._wo_rows["engineering"].st.text == "dc:drive_bay", "ENG watch officer row must show last_action: %s" % scene._command._wo_rows["engineering"].st.text)

	# Verify SoundEngine consumes RED alert condition cleanly
	if scene._view != null and scene._view.sound_engine != null:
		scene._view.sound_engine.update_audio(snap)
		check(scene._view.sound_engine.alert_condition == "RED", "SoundEngine must track PU RED alert_condition")

	# Human claims engineering -> CommandPanel must display HUMAN yield immediately!
	var snap_yield := snap.duplicate(true)
	(snap_yield["seat_owners"] as Dictionary)["engineering"] = "acc_eng:s1"
	((snap_yield["watch_officers"] as Dictionary)["engineering"] as Dictionary)["active"] = false
	scene._command.update_state(snap_yield)
	check(scene._command._wo_rows["engineering"].st.text == "HUMAN", "CommandPanel must display HUMAN when engineering seat is claimed")

	# Clicking CMD dock button toggles CommandPanel off cleanly
	scene._handle_dock_action("cmd")
	check(not scene._command.visible, "PU CIC dock CMD button must toggle CommandPanel")

	scene.queue_free()
	await process_frame

	if failures.is_empty():
		print("PASS test_pu25_command_seat_and_watch_officers_ui")
		quit(0)
	else:
		for f in failures:
			printerr("FAIL: ", f)
		quit(1)
