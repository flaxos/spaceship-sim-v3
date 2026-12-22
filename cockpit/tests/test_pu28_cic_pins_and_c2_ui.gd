extends SceneTree
## PU-28 · Native Godot PU Shared CIC Tactical Pinning & Squadron C2 UI test (ADR-116).

const PuClient = preload("res://pu_client.gd")

var failures: Array[String] = []


func _initialize() -> void:
	call_deferred("run")


func check(ok: bool, msg: String) -> void:
	if not ok:
		failures.append(msg)


func run() -> void:
	# 1. Verify PuClient.build_flight_snapshot forwards cic_pins, c2_orders, c2_pending_for_me & datalink_allies
	var client := PuClient.new()
	root.add_child(client)
	client.ship_id = "hesper_01"
	var my_sess := client.session_id()
	client.latest_universe = {"epoch": "pu28", "clock": {"tick_index": 900, "sim_time_ns": "16000000000", "rate_num": 1}}
	client.latest_raw_state = {
		"ship_id": "hesper_01",
		"hull_id": "corvette_escort",
		"epoch": "pu28",
		"armed": false,
		"seat_owners": {"helm": my_sess, "engineering": null, "ops": my_sess, "command": my_sess},
		"orbital_state": {
			"fidelity": "ACTIVE",
			"q_wxyz": [1.0, 0.0, 0.0, 0.0],
			"omega_rad_s": [0.0, 0.0, 0.0],
			"engineering": {"main_fuel_kg": 1800.0, "main_fuel_cap_kg": 2800.0, "rcs_fuel_kg": 120.0, "rcs_fuel_cap_kg": 150.0, "temp_k": 340.0, "hull_integrity": 0.98},
		},
		"bridge_view": {
			"origin_frame_id": "BCI:ceres",
			"frame_revision": 9,
			"cic_pins": [
				{
					"id": "pin_1",
					"kind": "THREAT",
					"label": "AMBUSH_N",
					"seat": "ops",
					"owner_ship": "hesper_01",
					"target_id": null,
					"rel_position_m": [2400.0, 800.0, 120.0],
					"tick": 900,
				},
			],
			"datalink_allies": {
				"meridian_02": {
					"ship_id": "meridian_02",
					"hull_id": "corvette_escort",
					"docked": false,
					"mission_kill": false,
					"link_mode": "OPTICAL_LASER",
					"relay_id": null,
					"delay_s": 0.0,
					"occluded_by": null,
					"rel_position_m": [900.0, -300.0, 0.0],
					"rel_velocity_mps": [0.0, 0.0, 0.0],
					"fuel_kg": 2400.0,
					"torpedo_ammo": 4,
				},
			},
			"c2_orders": [
				{
					"order_id": "c2_1",
					"issuer_ship": "hesper_01",
					"target_ship": "meridian_02",
					"kind": "FLANK_ARC",
					"status": "ACCEPTED",
					"rel_position_m": [1600.0, 400.0, 0.0],
					"radius_m": 250.0,
					"link_mode": "OPTICAL_LASER",
				},
			],
			"c2_pending_for_me": [
				{
					"order_id": "c2_2",
					"issuer_ship": "meridian_02",
					"target_ship": "hesper_01",
					"kind": "WAYPOINT",
					"status": "PROPOSED",
					"rel_position_m": [1200.0, 0.0, 0.0],
					"link_mode": "OPTICAL_LASER",
				},
			],
			"combat": {
				"hud_bus_online": true,
				"alert_condition": "YELLOW",
				"iff_mode": "COALITION",
				"railgun_ammo": 14, "railgun_ammo_cap": 18,
				"torpedo_ammo": 4, "torpedo_ammo_cap": 4,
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
	var pins: Array = snap.get("cic_pins", [])
	check(pins.size() == 1 and str((pins[0] as Dictionary).get("label", "")) == "AMBUSH_N", "PuClient must forward cic_pins[]")
	check((pins[0] as Dictionary).get("position_m") is Array, "PuClient must map pin rel_position_m -> position_m")
	var allies: Dictionary = snap.get("datalink_allies", {})
	check(allies.has("meridian_02") and str((allies["meridian_02"] as Dictionary).get("link_mode", "")) == "OPTICAL_LASER", "PuClient must forward datalink_allies")
	var c2o: Array = snap.get("c2_orders", [])
	check(c2o.size() == 1 and str((c2o[0] as Dictionary).get("kind", "")) == "FLANK_ARC", "PuClient must forward c2_orders[]")
	var c2p: Array = snap.get("c2_pending_for_me", [])
	check(c2p.size() == 1 and str((c2p[0] as Dictionary).get("order_id", "")) == "c2_2", "PuClient must forward c2_pending_for_me[]")
	client.queue_free()
	await process_frame

	# 2. Load live Helm scene in PU mode -> verify 3D CIC renders pin & CommandPanel renders C2 links + pending inbox!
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

	# 2a. 3D CIC Holotable pin rendering & pin signal routing
	scene._cic_holotable.set_persistent_mode(true)
	scene._cic_holotable.set_orbital_view_enabled(false)
	scene._cic_holotable.visible = true
	scene._cic_holotable.update_state(snap)
	var cic = scene._cic_holotable.holotable
	check(cic != null, "CicHolotableOverlay.holotable must exist")
	if cic != null and cic.has_method("update_plot"):
		cic.update_plot(snap, "")
		check(cic.pin_count == 1, "CicTacticalScene3D must render live PU CIC pin (got %d)" % cic.pin_count)
	scene._cic_holotable.cic_pin_requested.emit({"action": "add", "kind": "WAYPOINT", "label": "RALLY_2", "position_m": [1000.0, 0.0, 0.0]})
	scene._cic_holotable.cic_pin_requested.emit({"action": "clear"})

	# 2b. CommandPanel (F12) C2 links, pending inbox & signal routing in PU mode
	scene._command.visible = true
	scene._command.update_state(snap)
	check("OPT:1" in scene._command._c2_lbl.text and "ORD 1" in scene._command._c2_lbl.text, "CommandPanel must show PU C2 links & order count (got: %s)" % scene._command._c2_lbl.text)
	check(scene._command._c2_pend_row.visible, "CommandPanel must show pending C2 proposal row when c2_pending_for_me is non-empty")
	check("WAYPOINT" in scene._command._c2_pend_lbl.text, "CommandPanel pending inbox must name proposed C2 kind")
	scene._command.c2_order_requested.emit({"target_ship": "meridian_02", "kind": "WAYPOINT", "position_m": [1200.0, 0.0, 0.0]})
	scene._command.c2_response_requested.emit("c2_2", "ACCEPT")
	scene._helm_plot.c2_response_requested.emit("c2_2", "OVERRIDE")

	scene.queue_free()
	await process_frame

	if failures.is_empty():
		print("PASS test_pu28_cic_pins_and_c2_ui")
		quit(0)
	else:
		for f in failures:
			printerr("FAIL: ", f)
		quit(1)
