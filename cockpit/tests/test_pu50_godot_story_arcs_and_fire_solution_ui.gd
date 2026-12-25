extends SceneTree
## PU-50 Headless Godot UI Test: Interactive Story Arcs & Fire Solution HUD (ADR-147)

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


func _story_payload(active_met: bool, active_choice: String = "guild_patronage", with_arcs: bool = true) -> Dictionary:
	if not with_arcs:
		return {}
	var arc_water := {
		"arc_id": "arc_ceres_water_compact",
		"title": "Ceres Water Compact",
		"faction_id": "ceres_combine",
		"faction_name": "Ceres Combine",
		"summary": "Stabilize orbital ice reserves and ratify the Free Port Water Compact.",
		"status": "ACTIVE",
		"chapter_index": 0,
		"total_chapters": 3,
		"completed_chapters": [],
		"selected_choice_id": active_choice,
		"current_chapter": {
			"chapter_id": "ch1_berth_check",
			"title": "1. Ceres Low Dock Inspection",
			"objective_hint": "Dock at Ceres Low Depot for Guild sign-off.",
			"objective_met": active_met,
			"objective_status": "Docked at Ceres Low Depot — ready to claim!" if active_met else "Dock at Ceres Low Depot (currently undocked)",
			"choices": [
				{"choice_id": "priority_dispatch", "label": "Priority Dispatch (+600 Cr, +4 Standing)"},
				{"choice_id": "guild_patronage", "label": "Guild Patronage (+300 Cr, +10 Standing)"},
			],
		},
	}
	var arc_relay := {
		"arc_id": "arc_inner_rim_relay",
		"title": "Inner Rim Signal Relay",
		"faction_id": "coalition_navy",
		"faction_name": "Coalition Navy",
		"summary": "Maintain telemetry relay uptime across inner Sol.",
		"status": "AVAILABLE",
		"chapter_index": 0,
		"total_chapters": 3,
		"completed_chapters": [],
		"selected_choice_id": null,
		"current_chapter": null,
	}
	var arc_done := {
		"arc_id": "arc_saturn_ice_route",
		"title": "Saturn Ice Line",
		"faction_id": "outer_prospectors",
		"faction_name": "Outer Prospectors",
		"summary": "Survey outer ring volatiles.",
		"status": "COMPLETED",
		"chapter_index": 2,
		"total_chapters": 3,
		"completed_chapters": ["s1", "s2", "s3"],
		"selected_choice_id": null,
		"current_chapter": null,
	}
	return {
		"ok": true,
		"ship_id": "hesper_01",
		"revision": 2 if active_met else 1,
		"active_arc": arc_water,
		"arcs": [arc_water, arc_relay, arc_done],
	}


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

	# 1. Verify PuClient API surface & fire_solution snapshot projection
	var pc: Variant = helm._pu_client
	_check(
		pc != null and pc.has_method("fetch_story_arcs") and pc.has_method("start_story_arc") and pc.has_method("choose_story_arc_option") and pc.has_method("claim_story_arc_reward"),
		"PuClient exposes all PU-50 story arc REST helpers"
	)
	pc.ship_id = "hesper_01"
	pc.latest_raw_state = {
		"ship_visible": true,
		"ship_id": "hesper_01",
		"frame_id": "BCI:ceres",
		"frame_revision": 3,
		"fidelity": "ACTIVE",
		"kinematics": {
			"position_m": [2000000.0, 0.0, 0.0],
			"velocity_mps": [0.0, 400.0, 0.0],
			"orientation_quat": [1.0, 0.0, 0.0, 0.0],
			"angular_vel_rps": [0.0, 0.0, 0.0],
		},
		"engine": {"temp_k": 320.0, "t_warn_k": 780.0},
		"bridge_view": {
			"combat": {
				"subsystems": {
					"drive_a": {"status": "NOMINAL"},
					"reactor": {"status": "NOMINAL"},
				},
				"fire_solution": {
					"target_id": "corsair_01",
					"locked": true,
					"range_km": 9.5,
					"closing_mps": 42.0,
					"boresight_aligned": true,
					"rail_in_range": true,
					"advice": "ALIGNED — FIRE RAILGUN [SPACE]",
				},
			},
			"salvos": [
				{"id": "s_in_1", "kind": "torpedo", "incoming": true, "tti_s": 14.2, "rel_position_m": [5000.0, 0.0, 0.0], "rel_velocity_mps": [-350.0, 0.0, 0.0]},
			],
		},
	}
	var fl_snap: Dictionary = pc.build_flight_snapshot()
	var fs_proj: Variant = fl_snap.get("fire_solution", null)
	_check(
		fs_proj is Dictionary and str((fs_proj as Dictionary).get("target_id", "")) == "corsair_01" and bool((fs_proj as Dictionary).get("rail_in_range", false)),
		"PuClient.build_flight_snapshot projects combat.fire_solution"
	)

	# 2. Verify OpsPanel OpsFireSolutionBanner + Instruments fire_solution_strip
	var ops: Variant = helm._ops
	var ops_fs_lbl: Label = ops.find_child("OpsFireSolutionBanner", true, false) as Label if ops != null else null
	_check(ops_fs_lbl != null and not ops_fs_lbl.visible, "OpsFireSolutionBanner hidden by default when calm")
	ops.update_state(fl_snap)
	_check(ops_fs_lbl.visible and "INCOMING TORPEDO" in ops_fs_lbl.text and "14.2s" in ops_fs_lbl.text, "OpsPanel shows INCOMING TORPEDO warning: " + ops_fs_lbl.text)
	var fl_no_salvo := fl_snap.duplicate(true)
	fl_no_salvo["salvos"] = []
	fl_no_salvo["threats"] = []
	ops.update_state(fl_no_salvo)
	_check(ops_fs_lbl.visible and "LOCKED CORSAIR_01" in ops_fs_lbl.text and "FIRE RAILGUN" in ops_fs_lbl.text, "OpsPanel shows locked fire_solution advice: " + ops_fs_lbl.text)
	var fl_calm := fl_no_salvo.duplicate(true)
	fl_calm["fire_solution"] = null
	ops.update_state(fl_calm)
	_check(not ops_fs_lbl.visible, "OpsPanel hides OpsFireSolutionBanner when calm")

	var inst: Variant = helm._view.instruments
	inst.declutter_mode = "FULL"
	var pose_d := {"pos": Vector3(2000000.0, 0.0, 0.0), "vel": Vector3(0.0, 400.0, 0.0)}
	var local_d := {"fullscreen_holo_open": false, "stale": false, "online": true, "action": "IDLE"}
	inst.update_flight(pose_d, fl_no_salvo, local_d)
	await process_frame
	_check(inst.hud_rects.has("fire_solution_strip"), "Instruments draws fire_solution_strip on tactical HUD when contact present")
	inst.update_flight(pose_d, fl_calm, local_d)
	await process_frame
	_check(not inst.hud_rects.has("fire_solution_strip"), "Instruments hides fire_solution_strip when calm")

	# 3. Verify OrbitalTransferPanel Story Arcs + Active Mission Story Fallback + Fire Solution Banner
	var op: Control = helm._cic_holotable.orbital_panel
	var started: Array[String] = []
	var chosen: Array[String] = []
	var claimed: Array[String] = []
	op.story_arc_start_requested.connect(func(aid: String) -> void: started.push_back(aid))
	op.story_arc_choice_requested.connect(func(aid: String, cid: String) -> void: chosen.push_back("%s:%s" % [aid, cid]))
	op.story_arc_claim_requested.connect(func(aid: String, cid: String) -> void: claimed.push_back("%s:%s" % [aid, cid]))

	var st_btn: Button = op.find_child("PuStoryArcsToggleBtn", true, false) as Button
	var st_box: Control = op.find_child("PuStoryArcsBox", true, false) as Control
	var st_rd: Label = op.find_child("PuStoryArcsReadoutLabel", true, false) as Label
	var st_grid: Control = op.find_child("PuStoryArcCardsGrid", true, false) as Control
	var op_fs_lbl: Label = op.find_child("PuFireSolutionBanner", true, false) as Label
	var m_badge: Label = op.find_child("PuMissionBadge", true, false) as Label
	var m_cost: Label = op.find_child("PuMissionCostLbl", true, false) as Label
	var m_btn: Button = op.find_child("PuMissionPrimaryBtn", true, false) as Button

	_check(st_btn != null and st_box != null and not st_box.visible, "PuStoryArcsBox collapsed by default")
	_check(op_fs_lbl != null and not op_fs_lbl.visible, "OrbitalTransferPanel PuFireSolutionBanner hidden when calm")

	var base_snap := {
		"connected": true,
		"ship_id": "hesper_01",
		"ship_visible": true,
		"frame_id": "BCI:ceres",
		"docked_station_id": "",
		"contracts": [],
		"story_arcs": _story_payload(false, "guild_patronage"),
		"bridge_view": {
			"combat": {
				"fire_solution": fl_snap.get("fire_solution"),
			},
			"salvos": [],
		},
	}
	op.set_orbital_snapshot(base_snap)
	await process_frame

	_check(op_fs_lbl.visible and "FIRE SOLUTION" in op_fs_lbl.text and "CORSAIR_01" in op_fs_lbl.text, "OrbitalTransferPanel PuFireSolutionBanner displays locked solution")
	_check("STORY ARC" in m_badge.text and "STORY OBJECTIVE" in m_cost.text and m_btn.text == "OPEN STORY ARCS", "PuActiveMissionCard falls back to active story arc: " + m_badge.text)

	# Clicking OPEN STORY ARCS opens MARKET + PuStoryArcsBox cleanly
	m_btn.pressed.emit()
	await process_frame
	_check(st_box.visible and "[-]" in st_btn.text, "Active Mission Story CTA opens MARKET and expands PuStoryArcsBox")
	_check("Active: Ceres Water Compact" in st_rd.text and st_grid.get_child_count() == 3, "Story readout and 3 arc cards rendered: %d" % st_grid.get_child_count())

	# Unmet objective -> Claim button disabled; Start on AVAILABLE arc works; Choice switches locally
	var claim_btn: Button = op.find_child("StoryClaimBtn_arc_ceres_water_compact", true, false) as Button
	var start_btn: Button = op.find_child("StoryStartBtn_arc_inner_rim_relay", true, false) as Button
	var ch_prio: Button = op.find_child("StoryChoiceBtn_arc_ceres_water_compact_priority_dispatch", true, false) as Button
	var ch_pat: Button = op.find_child("StoryChoiceBtn_arc_ceres_water_compact_guild_patronage", true, false) as Button
	_check(claim_btn != null and claim_btn.disabled and claim_btn.text == "OBJECTIVE INCOMPLETE", "Incomplete story chapter disables claim button")
	_check(start_btn != null and not start_btn.disabled and "START STORY ARC" in start_btn.text, "Available arc exposes START STORY ARC button")
	start_btn.pressed.emit()
	_check(started == ["arc_inner_rim_relay"], "Clicking START STORY ARC emits story_arc_start_requested")

	_check(ch_pat != null and ch_pat.button_pressed and ch_prio != null and not ch_prio.button_pressed, "Current choice button reflects server selection")
	ch_prio.pressed.emit()
	await process_frame
	_check(chosen == ["arc_ceres_water_compact:priority_dispatch"], "Clicking branch choice emits story_arc_choice_requested")

	# Objective met + Incoming torpedo escalation
	var met_snap := base_snap.duplicate(true)
	met_snap["docked_station_id"] = "ceres_low_depot"
	met_snap["story_arcs"] = _story_payload(true, "priority_dispatch")
	met_snap["bridge_view"]["salvos"] = [{"id": "s_in_1", "kind": "torpedo", "incoming": true, "tti_s": 14.2, "rel_position_m": [5000.0, 0.0, 0.0]}]
	op.set_orbital_snapshot(met_snap)
	await process_frame

	claim_btn = op.find_child("StoryClaimBtn_arc_ceres_water_compact", true, false) as Button
	_check("INCOMING TORPEDO" in op_fs_lbl.text and "14.2s" in op_fs_lbl.text, "PuFireSolutionBanner escalates to incoming torpedo alert")
	_check(claim_btn != null and not claim_btn.disabled and claim_btn.text == "CLAIM CHAPTER REWARD", "Met objective enables card CLAIM CHAPTER REWARD")
	_check(m_cost.text == "OBJECTIVE READY TO CLAIM" and m_btn.text == "CLAIM CHAPTER REWARD", "Mission card updates CTA to CLAIM CHAPTER REWARD")
	claim_btn.pressed.emit()
	_check(claimed == ["arc_ceres_water_compact:priority_dispatch"], "Card Claim button emits story_arc_claim_requested with chosen branch")
	m_btn.pressed.emit()
	_check(claimed.size() == 2 and claimed[1] == "arc_ceres_water_compact:priority_dispatch", "Mission card CLAIM CHAPTER REWARD emits story_arc_claim_requested")

	# Active freight contract overrides story fallback & restores $0 cargo badge cleanly
	var ctr_snap := met_snap.duplicate(true)
	ctr_snap["bridge_view"] = {"combat": {}, "salvos": []}
	ctr_snap["contracts"] = [
		{
			"contract_id": "ctr_test_1",
			"assigned_ship_id": "hesper_01",
			"status": "ACCEPTED",
			"source_station_id": "ceres_low_depot",
			"dest_station_id": "ceres_high_depot",
			"commodity_id": "water_ice_kg",
			"quantity_kg": 400.0,
			"loaded_kg": 0.0,
			"reward_cr": 900.0,
		},
	]
	op.set_orbital_snapshot(ctr_snap)
	await process_frame
	_check(not op_fs_lbl.visible, "PuFireSolutionBanner hides again when threat clears")
	_check("FREIGHT CONTRACT" in m_badge.text and "CARGO PROVIDED ($0" in m_cost.text, "Active freight contract restores freight mission badge & $0 cargo pill")

	var min_sz: Vector2 = op.get_combined_minimum_size()
	_check(min_sz.x <= 1280.0 and min_sz.y <= 760.0, "Open Story Arcs & Fire Solution fits 1280x760 @ 1.45x: %s" % [str(min_sz)])

	print("PU-50 Godot UI: %d/%d checks passed (%d failed)" % [_passed, _passed + _failed, _failed])
	quit(0 if _failed == 0 else 1)
