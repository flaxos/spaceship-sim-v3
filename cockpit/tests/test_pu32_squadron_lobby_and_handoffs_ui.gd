extends SceneTree
## PU-32 · Native Godot PU Squadron Lobby (Shift+F10 / [LBY]), Atomic Seat Handoffs & Native Grants UI test (ADR-120).

const PuClient = preload("res://pu_client.gd")
const LobbyPanel = preload("res://lobby_panel.gd")

var failures: Array[String] = []


func _initialize() -> void:
	call_deferred("run")


func check(ok: bool, msg: String) -> void:
	if not ok:
		failures.append(msg)


func run() -> void:
	# 1. Verify PuClient projects squadron_state, handoff_offers, ship_grants & pu_mode into build_flight_snapshot()
	var client := PuClient.new()
	root.add_child(client)
	client.ship_id = "hesper_01"
	var my_sess := client.session_id()
	client.latest_universe = {"epoch": "pu32", "clock": {"tick_index": 3600, "sim_time_ns": "60000000000", "rate_num": 1}}
	client.latest_raw_state = {
		"ship_id": "hesper_01",
		"hull_id": "lab_courier",
		"epoch": "pu32",
		"armed": false,
		"seat_owners": {"helm": "acc_cap:other", "engineering": null, "ops": null, "command": null},
		"orbital_state": {
			"fidelity": "DOCKED",
			"docked_station_id": "ceres_low_depot",
			"docked_berth_id": "berth_alpha",
			"profile_id": "epstein_torch",
			"q_wxyz": [1.0, 0.0, 0.0, 0.0],
			"omega_rad_s": [0.0, 0.0, 0.0],
			"engineering": {"main_fuel_kg": 2800.0, "main_fuel_cap_kg": 2800.0, "rcs_fuel_kg": 150.0, "rcs_fuel_cap_kg": 150.0, "temp_k": 310.0, "hull_integrity": 1.0},
		},
		"bridge_view": {
			"origin_frame_id": "BCI:ceres",
			"frame_revision": 2,
			"handoff_offers": {
				"helm": {"seat": "helm", "from": "acc_cap:other", "from_account": "acc_cap", "to": "ANY", "offered_ns": 60000000000},
			},
			"lobby_ready": {"you_ready": true, "ready_count": 2},
			"telemetry": {
				"heading_deg": 90.0, "pitch_deg": 0.0, "roll_deg": 0.0,
				"velocity_frame": "ROTATING_BERTH", "hud_rel_velocity_mps": [0.0, 0.0, 0.0],
				"body_orbit_velocity_mps": [0.0, 290.0, 0.0], "speed_mps": 0.0, "range_m": 0.0,
				"closing_mps": 0.0, "altitude_m": 230270.0, "accel_g": 0.0, "delivered": 0.0,
				"nav_guidance": {"brake_state": "STATIONARY"},
			},
		},
	}
	client.latest_squadron = {
		"ok": true,
		"ready_count": 2,
		"you_ready": true,
		"ships": [
			{
				"ship_id": "hesper_01",
				"hull_id": "lab_courier",
				"faction": "belt",
				"fidelity": "DOCKED",
				"enabled_seats": ["helm", "engineering", "ops", "command"],
				"seats": {"helm": "HUMAN", "engineering": "OPEN", "ops": "AI", "command": "OPEN"},
				"doctrines": {"engineering": "CONSERVATIVE", "ops": "AGGRESSIVE"},
			},
			{
				"ship_id": "meridian_02",
				"hull_id": "corvette_escort",
				"faction": "belt",
				"fidelity": "DOCKED",
				"enabled_seats": ["helm", "engineering", "ops", "command"],
				"seats": {"helm": "OPEN", "engineering": "OPEN", "ops": "OPEN", "command": "OPEN"},
				"doctrines": {},
			},
		],
	}
	client.latest_grants = {"ok": true, "can_manage": true, "grants": [{"grant_id": "g1", "account_id": "acc_crew", "role": "HELM"}]}
	var snap: Dictionary = client.build_flight_snapshot()
	check(bool(snap.get("pu_mode", false)), "PuClient must set pu_mode=true")
	check(str(snap.get("session", "")) == my_sess, "PuClient must include session")
	check((snap.get("handoff_offers", {}) as Dictionary).has("helm"), "PuClient must forward handoff_offers")
	check(((snap.get("squadron_state", {}) as Dictionary).get("ships", []) as Array).size() == 2, "PuClient must forward 2 squadron ships")
	client.queue_free()
	await process_frame

	# 2. Verify LobbyPanel renders PU Squadron Roster, incoming HELM:IN handoff button, PU Handoff & Grants bars & emits signals
	var lobby := LobbyPanel.new()
	root.add_child(lobby)
	root.size = Vector2i(1280, 760)
	lobby.visible = true
	await process_frame

	var hofs: Array[String] = []
	var grants: Array[String] = []
	var boarded: Array[String] = []
	lobby.handoff_action_requested.connect(func(a: String, s: String, t: String) -> void: hofs.append("%s:%s:%s" % [a, s, t]))
	lobby.grant_action_requested.connect(func(a: String, acct: String, r: String) -> void: grants.append("%s:%s:%s" % [a, acct, r]))
	lobby.select_ship_requested.connect(func(sid: String) -> void: boarded.append(sid))

	lobby.update_state(snap)
	await process_frame

	check(lobby._pu_handoff_bar.visible, "PU handoff bar must be visible in PU mode")
	check(lobby._pu_grants_row.visible, "PU native grants bar must be visible when can_manage=true")
	check("READY CREW: 2" in lobby._ready_lbl.text and "READY" in lobby._ready_lbl.text, "Ready label must show 2 ready crew")

	# Click incoming HELM:IN button directly -> emits handoff_action_requested("accept", "helm", "")
	var clicked_in := false
	for row in lobby._roster_box.get_children():
		for child in row.get_children():
			if child is Button and (child as Button).text == "HELM:IN":
				check(not (child as Button).disabled, "Incoming PU HELM:IN button must be clickable to accept handoff")
				(child as Button).pressed.emit()
				clicked_in = true
	check(clicked_in, "LobbyPanel must display clickable HELM:IN button for incoming ANY handoff")
	check(hofs == ["accept:helm:"], "Clicking HELM:IN must emit accept:helm:, got %s" % str(hofs))

	# Test PU Handoff offer bar & Native Grants bar
	lobby._pu_hof_target_edit.text = "acc_mate"
	lobby._pu_hof_offer_btn.pressed.emit()
	lobby._pu_grant_acct_edit.text = "acc_new"
	lobby._pu_grant_add_btn.pressed.emit()

	check("offer:helm:acc_mate" in hofs, "Offer HOF button must emit offer:helm:acc_mate, got %s" % str(hofs))
	check(grants == ["add:acc_new:HELM"], "Grant Role button must emit add:acc_new:HELM, got %s" % str(grants))

	lobby.queue_free()
	await process_frame

	if failures.is_empty():
		print("PASS test_pu32_squadron_lobby_and_handoffs_ui")
		quit(0)
	else:
		for f in failures:
			printerr("FAIL: ", f)
		quit(1)
