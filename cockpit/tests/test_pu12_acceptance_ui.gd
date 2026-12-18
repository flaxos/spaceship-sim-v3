extends SceneTree
## PU-12 Gate G6-G7 Acceptance UI Suite:
## 1. Standalone Return-After-Absence + Outage RECOVERY_REQUIRED + Sol Career Panels across 1920x1080 @ 1.0x and 1280x760 @ 1.45x.
## 2. Live TWO-CLIENT Godot integration (Captain + Crew PuClient sessions) against running PersistentApiGateway
##    when PU_TEST_URL + PU_TEST_TOKEN (+ optional PU_CREW_TOKEN / PU_ADMIN_TOKEN) are set cleanly.

const HelmScene = preload("res://helm.tscn")

var _passed := 0
var _failed := 0


func _init() -> void:
	call_deferred("_run")


func _check(cond: bool, msg: String) -> void:
	if cond:
		_passed += 1
		print("[PASS] " + msg)
	else:
		_failed += 1
		push_error("[FAIL] " + msg)


func _wait_for(pred: Callable, timeout_s: float = 10.0) -> bool:
	var deadline := Time.get_ticks_msec() + int(timeout_s * 1000.0)
	while Time.get_ticks_msec() < deadline:
		if pred.call():
			return true
		await process_frame
	return false


func _run() -> void:
	await _run_standalone_desktop_and_compact()
	var live_url := OS.get_environment("PU_TEST_URL")
	var live_tok := OS.get_environment("PU_TEST_TOKEN")
	if not live_url.is_empty() and not live_tok.is_empty():
		var crew_tok := OS.get_environment("PU_CREW_TOKEN")
		var adm_tok := OS.get_environment("PU_ADMIN_TOKEN")
		await _run_live_dual_coop(live_url, live_tok, crew_tok, adm_tok)
	print("PU-12 Godot UI checks: %d passed, %d failed" % [_passed, _failed])
	quit(0 if (_failed == 0 and _passed > 0) else 1)


func _make_pu_snapshot(lifecycle: String, sim_time_s: float, plan_status: String, plan_phase: String, cargo_kg: float) -> Dictionary:
	var regions_stub: Array = []
	for rid in ["mercury_venus", "earth_luna", "mars", "belt", "jupiter", "saturn", "uranus", "neptune", "pluto_outer"]:
		regions_stub.push_back({"region_id": rid, "active_vessels": 11, "refuel_chain_ok": true})
	return {
		"ship_id": "hesper_01",
		"ship_visible": true,
		"lifecycle": lifecycle,
		"principal_role": "CAPTAIN",
		"seat_owners": {"helm": "acc_captain:godot", "engineering": "acc_crew:web"},
		"frame_id": "BCI:ceres",
		"position_m": [700_000.0, 0.0, 0.0],
		"velocity_mps": [0.0, 299.1, 0.0],
		"fidelity": "DOCKED" if cargo_kg <= 0.0 else "COAST_NUMERIC",
		"docked_station_id": "ceres_low_depot" if cargo_kg <= 0.0 else "",
		"sim_time_s": sim_time_s,
		"rate_num": 4,
		"paused": false,
		"main_fuel_kg": 605.0,
		"rcs_fuel_kg": 118.0,
		"temp_k": 342.0,
		"cargo_mass_kg": cargo_kg,
		"cargo_cap_kg": 2000.0,
		"wallet_cr": 28450.0,
		"absence_summary": {
			"elapsed_s": 14400.0,
			"delivered_impulse_n_s": 42000.0,
			"consumed_propellant_kg": 18.5,
			"main_fuel_kg": 605.0,
			"temp_k": 342.0,
			"plan_status": plan_status,
			"plan_phase": plan_phase,
			"eta_s": 1800.0,
			"fidelity": "COAST_NUMERIC",
			"events_since": [
				{"epoch_ns": "3600000000000", "kind": "burn_completed"},
				{"epoch_ns": "7200000000000", "kind": "coast_started"},
			],
		},
		"contracts": [
			{
				"contract_id": "ctr_pu12_cargo",
				"mission_kind": "CARGO",
				"source_station_id": "ceres_low_depot",
				"dest_station_id": "ceres_high_depot",
				"commodity_id": "water_ice_kg",
				"quantity_kg": 250.0,
				"loaded_kg": cargo_kg,
				"delivered_kg": 0.0,
				"reward_cr": 1450.0,
				"status": "IN_PROGRESS" if cargo_kg > 0.0 else "OFFERED",
				"assigned_ship_id": "hesper_01" if cargo_kg > 0.0 else null,
			},
		],
		"logistics": {
			"ok": true,
			"enabled": true,
			"total_npc_vessels": 105,
			"active_npc_vessels": 105,
			"trips_completed": 62,
			"recipes_completed": 1120,
			"phantom_replenishments": 0,
			"refuelling_chains_ok": true,
			"regions": regions_stub,
		},
		"catalogue": {
			"loaded": true,
			"version": "pu-sol-system-v1",
			"bodies": {"ceres": {"body_id": "ceres", "name": "Ceres", "parent_id": "", "radius_m": 473000.0, "gm_m3_s2": 6.26284e10, "elements": {}}},
			"stations": {
				"ceres_low_depot": {"station_id": "ceres_low_depot", "name": "Ceres Low Depot", "parent_body_id": "ceres", "elements": {"a_m": 700000.0, "e": 0.0, "m0_rad": 0.0}, "ports": [{"berth_id": "berth_alpha"}]},
				"ceres_high_depot": {"station_id": "ceres_high_depot", "name": "Ceres High Depot", "parent_body_id": "ceres", "elements": {"a_m": 3000000.0, "e": 0.0, "m0_rad": 0.7}, "ports": [{"berth_id": "berth_alpha"}]},
			},
		},
	}


func _run_standalone_desktop_and_compact() -> void:
	for cfg in [
		{"w": 1920, "h": 1080, "scale": 1.0, "panel_w": 1680.0, "panel_h": 920.0},
		{"w": 1280, "h": 760, "scale": 1.45, "panel_w": 1200.0, "panel_h": 680.0},
	]:
		var win: Window = root
		win.size = Vector2i(int(cfg["w"]), int(cfg["h"]))
		var helm := HelmScene.instantiate()
		root.add_child(helm)
		await process_frame
		await process_frame

		helm._cic_holotable.visible = true
		var op: Control = helm._cic_holotable.orbital_panel
		op.visible = true
		op.size = Vector2(float(cfg["panel_w"]), float(cfg["panel_h"]))
		op.apply_scale(float(cfg["scale"]))
		await process_frame

		# 1. Verify active voyage Return-After-Absence + Outage recovery awaiting banner
		var rec_snap := _make_pu_snapshot("RECOVERY_REQUIRED", 14400.0, "EXECUTING", "COAST", 250.0)
		op.set_orbital_snapshot(rec_snap)
		await process_frame
		_check(
			op._absence_title != null and "EXECUTING" in op._absence_title.text and "COAST" in op._absence_title.text,
			"Return-after-absence headline summarizes active plan phase (%dx%d)" % [int(cfg["w"]), int(cfg["h"])]
		)
		_check(
			op._absence_body != null and "Elapsed 14400s" in op._absence_body.text and "Outage recovery awaiting Host Admin commit" in op._absence_body.text,
			"Return-after-absence body explains downtime outage state to non-admin crew (%dx%d)" % [int(cfg["w"]), int(cfg["h"])]
		)
		_check(
			op._events_lbl != null and "Burn Completed" in op._events_lbl.text and "Coast Started" in op._events_lbl.text,
			"Committed voyage log displays post-absence milestone events (%dx%d)" % [int(cfg["w"]), int(cfg["h"])]
		)

		var min_sz := op.get_combined_minimum_size()
		_check(
			op.size.x <= float(cfg["w"]) and op.size.y <= float(cfg["h"]) and min_sz.x <= float(cfg["w"]) and min_sz.y <= float(cfg["h"]),
			"PU-12 OrbitalTransferPanel (%.0fx%.0f, min %.0fx%.0f) fits %dx%d cleanly" % [
				op.size.x, op.size.y, min_sz.x, min_sz.y, int(cfg["w"]), int(cfg["h"])
			]
		)

		helm.queue_free()
		await process_frame


func _run_live_dual_coop(url: String, cap_tok: String, crew_tok: String, adm_tok: String) -> void:
	var ship := OS.get_environment("PU_TEST_SHIP")
	if ship.is_empty():
		ship = "hesper_01"

	var helm_cap := HelmScene.instantiate()
	var helm_crew := HelmScene.instantiate()
	root.add_child(helm_cap)
	root.add_child(helm_crew)
	await process_frame

	var cap_box := {"snap": {}, "msgs": []}
	var crew_box := {"snap": {}, "msgs": []}
	helm_cap._pu_client.state_updated.connect(func(s: Dictionary) -> void: cap_box["snap"] = s)
	helm_crew._pu_client.state_updated.connect(func(s: Dictionary) -> void: crew_box["snap"] = s)
	helm_cap._pu_client.status_message.connect(func(m: String, e: bool) -> void: cap_box["msgs"].push_back("%s:%s" % [str(e), m]))
	helm_crew._pu_client.status_message.connect(func(m: String, e: bool) -> void: crew_box["msgs"].push_back("%s:%s" % [str(e), m]))

	helm_cap._main_menu.join_persistent_requested.emit({
		"server_url": url,
		"account_token": cap_tok,
		"admin_token": adm_tok,
		"ship_id": ship,
	})
	var second_tok := crew_tok if not crew_tok.is_empty() else cap_tok
	helm_crew._main_menu.join_persistent_requested.emit({
		"server_url": url,
		"account_token": second_tok,
		"ship_id": ship,
	})

	var both_ok := await _wait_for(func() -> bool:
		var c1: Dictionary = cap_box["snap"]
		var c2: Dictionary = crew_box["snap"]
		return (
			not c1.is_empty()
			and not c2.is_empty()
			and bool(c1.get("ship_visible", false))
			and bool(c2.get("ship_visible", false))
			and str(c1.get("auth_error", "")).is_empty()
			and str(c2.get("auth_error", "")).is_empty()
		)
	, 10.0)
	_check(both_ok, "Two live Godot Helm clients authenticated & synced ship state simultaneously on %s" % ship)

	var c1_f: Dictionary = cap_box["snap"]
	var c2_f: Dictionary = crew_box["snap"]
	_check(
		str(c1_f.get("frame_id", "")) == str(c2_f.get("frame_id", ""))
		and absf(float(c1_f.get("cargo_mass_kg", 0.0)) - float(c2_f.get("cargo_mass_kg", 0.0))) < 1e-3,
		"Dual Godot clients agree on frame_id and cargo mass across co-op career state"
	)

	var raw_c1 := JSON.stringify(c1_f)
	var raw_c2 := JSON.stringify(c2_f)
	_check(
		not ("npc_ceres" in raw_c1) and not ("npc_ceres" in raw_c2) and not ("_001" in raw_c1),
		"Fog-of-War: Neither Captain nor Crew Godot client snapshot leaks hidden NPC ship IDs"
	)

	# Captain claims Helm seat -> Crew client observes authoritative seat ownership update live
	helm_cap._cic_holotable.orbital_panel.helm_seat_toggled.emit(true)
	var helm_claimed := await _wait_for(func() -> bool:
		var sc: Dictionary = crew_box["snap"].get("seat_owners", {})
		var owner := str(sc.get("helm", "") if sc.get("helm") != null else "")
		return owner.begins_with("acc_captain")
	, 12.0)
	if not helm_claimed:
		print("DEBUG helm_claimed timeout: cap_seats=%s crew_seats=%s pending=%s cap_msgs=%s" % [
			cap_box["snap"].get("seat_owners"),
			crew_box["snap"].get("seat_owners"),
			helm_cap._pu_client._pending_action_kind,
			cap_box["msgs"],
		])
	_check(helm_claimed, "Crew Godot client observes Captain's durable Helm seat ownership update live")

	helm_cap._cic_holotable.orbital_panel.return_to_menu_requested.emit()
	helm_crew._cic_holotable.orbital_panel.return_to_menu_requested.emit()
	await process_frame
	_check(
		helm_cap._main_menu.visible and not helm_cap._pu_client.active and not helm_crew._pu_client.active,
		"Dual Godot clients disconnect cleanly back to Main Menu"
	)

	helm_cap.queue_free()
	helm_crew.queue_free()
	await process_frame
