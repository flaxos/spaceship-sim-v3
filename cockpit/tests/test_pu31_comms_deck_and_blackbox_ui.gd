extends SceneTree
## PU-31 · Native Godot F2 Bridge Comms Deck, Interactive Hails & Black-Box Decoding UI test (ADR-119).

const PuClient = preload("res://pu_client.gd")
const CommsPanel = preload("res://comms_panel.gd")

var failures: Array[String] = []


func _initialize() -> void:
	call_deferred("run")


func check(ok: bool, msg: String) -> void:
	if not ok:
		failures.append(msg)


func run() -> void:
	# 1. Verify PuClient projects bridge_view.comms_deck into build_flight_snapshot()
	var client := PuClient.new()
	root.add_child(client)
	client.ship_id = "hesper_01"
	var my_sess := client.session_id()
	client.latest_universe = {"epoch": "pu31", "clock": {"tick_index": 2400, "sim_time_ns": "40000000000", "rate_num": 1}}
	client.latest_raw_state = {
		"ship_id": "hesper_01",
		"hull_id": "lab_courier",
		"epoch": "pu31",
		"armed": false,
		"seat_owners": {"helm": my_sess, "engineering": null, "ops": null, "command": null},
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
			"frame_revision": 4,
			"comms_deck": {
				"narrative_briefing": "Persistent Sol Comms Guard · 1 Black Box recovered",
				"can_decode_docked": true,
				"reputation": {"tycho_union": 3, "ceres_combine": 12, "pallas_syndicate": 0, "coalition_navy": 5},
				"active_hail": {
					"id": "hail_pu31_01",
					"sender": "Pallas Syndicate Raider",
					"text": "Cut drive and remit 250 Cr transit toll.",
					"ticks_left": 7200,
					"timeout_ticks": 10800,
					"choices": [
						{"id": "pay_toll", "label": "Pay 250 Cr Toll"},
						{"id": "bluff_coalition", "label": "Broadcast Coalition IFF"},
					],
				},
				"comms_history": [
					{"id": "hail_prev", "tick": 600, "sender": "Ceres Control", "text": "Clearance logged.", "choice": "Ack"},
				],
				"black_boxes": [
					{"box_id": "bbox_wreck_01", "title": "Flight Recorder · Raider 01", "summary": "Salvaged telemetry.", "method": "salvage", "decoded": false},
				],
			},
			"telemetry": {
				"heading_deg": 90.0, "pitch_deg": 0.0, "roll_deg": 0.0,
				"velocity_frame": "ROTATING_BERTH", "hud_rel_velocity_mps": [0.0, 0.0, 0.0],
				"body_orbit_velocity_mps": [0.0, 290.0, 0.0], "speed_mps": 0.0, "range_m": 0.0,
				"closing_mps": 0.0, "altitude_m": 230270.0, "accel_g": 0.0, "delivered": 0.0,
				"nav_guidance": {"brake_state": "STATIONARY"},
			},
		},
	}
	var snap: Dictionary = client.build_flight_snapshot()
	check(snap.get("active_hail") is Dictionary and str((snap["active_hail"] as Dictionary).get("id", "")) == "hail_pu31_01",
		"PuClient must forward active_hail into flight snapshot")
	check((snap.get("black_boxes", []) as Array).size() == 1, "PuClient must forward black_boxes")
	check(bool(snap.get("can_decode_docked", false)), "PuClient must forward can_decode_docked")
	client.queue_free()
	await process_frame

	# 2. Verify CommsPanel renders PU active hail, choices, faction standing, BBOX decode button & emits signals
	var panel := CommsPanel.new()
	root.add_child(panel)
	root.size = Vector2i(1280, 760)
	await process_frame

	var replied: Array[String] = []
	var decoded: Array[String] = []
	panel.hail_reply_requested.connect(func(hid: String, cid: String) -> void: replied.append("%s:%s" % [hid, cid]))
	panel.black_box_decode_requested.connect(func(bid: String) -> void: decoded.append(bid))

	panel.update_state(snap)
	await process_frame

	check(panel._hail_box.visible, "Active hail box must be visible")
	check("Pallas Syndicate Raider" in panel._hail_sender_lbl.text, "Sender label must show Pallas Syndicate Raider")
	check(panel._choice_btns[0].visible and panel._choice_btns[1].visible, "First 2 choice buttons must be visible")
	check(not panel._choice_btns[2].visible, "Unused 3rd choice button must stay hidden")
	check("CC:12" in panel._rep_lbl.text and "CN:5" in panel._rep_lbl.text and "TU:3" in panel._rep_lbl.text,
		"Standing readout must reflect PU-30/31 standing (got: %s)" % panel._rep_lbl.text)
	check(not panel._decode_bbox_btn.visible, "Decode button must stay hidden on COMMS tab")

	panel._choice_btns[1].pressed.emit()
	check(replied == ["hail_pu31_01:bluff_coalition"], "Clicking choice 2 must emit hail_reply_requested, got %s" % str(replied))

	# Switch to BLACK BOX tab -> decode button appears and emits black_box_decode_requested
	panel._set_tab("BBOX")
	await process_frame
	check(panel._decode_bbox_btn.visible, "Decode button must appear on BBOX tab when docked with undecoded box")
	panel._decode_bbox_btn.pressed.emit()
	check(decoded == ["bbox_wreck_01"], "Clicking decode button must emit black_box_decode_requested('bbox_wreck_01'), got %s" % str(decoded))

	# Verify 1.45x scaling runs cleanly
	panel.apply_ui_scale(1.45)
	await process_frame

	panel.queue_free()
	await process_frame

	if failures.is_empty():
		print("PASS test_pu31_comms_deck_and_blackbox_ui")
		quit(0)
	else:
		for f in failures:
			printerr("FAIL: ", f)
		quit(1)
