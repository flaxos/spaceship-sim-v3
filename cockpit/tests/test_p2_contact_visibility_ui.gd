extends SceneTree
## P2 Headless Godot Regression (F4.3):
## Verifies Godot 2D Orbital Map renders permitted nearby_ships & out-of-range fleet contacts
## (preserving A21 FoW), PuClient forwards occlusion & truncation metadata, Instruments
## deconflicts stacked exact-aft HUD markers at t=0, and 3D CIC ingests occluded/clear contacts.

const PuClientScript = preload("res://pu_client.gd")
const OrbitalPanelScript = preload("res://orbital_transfer_panel.gd")
const InstrumentsScript = preload("res://instruments.gd")
const CicSceneScript = preload("res://cic_tactical_scene_3d.gd")

var _passed := 0
var _failed := 0


func _check(cond: bool, msg: String) -> void:
	if cond:
		_passed += 1
		print("[PASS] ", msg)
	else:
		_failed += 1
		push_error("[FAIL] " + msg)


func _initialize() -> void:
	call_deferred("_run")


func _make_pu_state(meridian_rel: Array, meridian_occ: bool, trunc_n: int = 0) -> Dictionary:
	var ns_entry := {
		"ship_id": "meridian_02",
		"hull_id": "corvette_escort",
		"fidelity": "DOCKED",
		"range_m": Vector3(float(meridian_rel[0]), float(meridian_rel[1]), float(meridian_rel[2])).length(),
		"rel_position_m": meridian_rel,
		"rel_velocity_mps": [0.0, -6.4, 0.0],
		"forward_world": [-1.0, 0.0, 0.0],
		"up_world": [0.0, 0.0, 1.0],
		"occluded": meridian_occ,
		"visibility": "OCCLUDED" if meridian_occ else "CLEAR",
	}
	if meridian_occ:
		ns_entry["occluded_by"] = "station:ceres_low_depot"
	return {
		"ship_id": "hesper_01",
		"epoch": "pu_p2_test",
		"entity_revision": 10 if meridian_occ else 20,
		"sim_time_ns": "0" if meridian_occ else "60000000000",
		"hull_id": "lab_courier",
		"armed": false,
		"orbital_state": {
			"primary_body_id": "ceres",
			"frame_id": "BCI:ceres",
			"fidelity": "DOCKED" if meridian_occ else "ACTIVE",
			"position_m": [700080.0, 0.0, 0.0],
			"velocity_mps": [0.0, 302.3155, 0.0],
			"q_wxyz": [1.0, 0.0, 0.0, 0.0],
			"omega_rad_s": [0.0, 0.0, 0.0],
			"engineering": {"main_fuel_kg": 2800.0, "rcs_fuel_kg": 120.0, "temp_k": 310.0, "o2_kg": 80.0, "hull_integrity": 1.0},
		},
		"bridge_view": {
			"origin_frame_id": "BCI:ceres",
			"frame_revision": 1,
			"primary_body": {"body_id": "ceres", "name": "Ceres", "radius_m": 473000.0, "mu": 6.26284e10, "rel_position_m": [-700080.0, 0.0, 0.0], "distance_m": 700080.0},
			"reference_station": {
				"station_id": "ceres_low_depot",
				"name": "Ceres Low Depot",
				"berth_id": "berth_alpha",
				"range_m": 80.0,
				"station_rel_position_m": [-80.0, 0.0, 0.0],
				"berth_rel_position_m": [0.0, 0.0, 0.0],
				"berth_rel_velocity_mps": [0.0, 0.0, 0.0],
				"dock_state": "HARD_LATCH" if meridian_occ else "FREE",
				"dock_metrics": {"range_m": 0.0, "corridor_ok": false},
			},
			"local_stations": [],
			"nearby_ships": [ns_entry],
			"nearby_ships_range_m": 100000.0,
			"nearby_ships_truncated": trunc_n,
			"out_of_range_ship_count": 1,
			"fleet_contacts_out_of_range": [{
				"ship_id": "kestrel_03",
				"hull_id": "kestrel_recon",
				"fidelity": "DOCKED",
				"range_m": 633336.5,
				"position_m": [864521.0, 698210.0, 0.0],
				"visibility": "OUT_OF_RANGE",
				"docked_station_id": "ceres_high_depot",
			}],
			"wire_truncated": trunc_n > 0,
			"telemetry": {
				"velocity_frame": "ROTATING_BERTH",
				"hud_rel_velocity_mps": [0.0, 0.0, 0.0],
				"body_orbit_velocity_mps": [0.0, 302.3155, 0.0],
				"speed_mps": 0.0,
				"range_m": 80.0,
				"closing_mps": 0.0,
				"delivered": 0.0,
				"delivered_n": 0.0,
				"accel_g": 0.0,
				"nav_guidance": {"d_stop_m": 0.0, "retro_err_deg": 180.0, "brake_state": "DOCKED"},
			},
		},
	}


func _run() -> void:
	root.size = Vector2i(1280, 760)
	await process_frame
	await _test_pu_client_and_2d_orbital_map_contacts()
	await _test_hud_non_overlapping_aft_markers_and_occ_tags()
	_test_cic_3d_ingests_occluded_and_clear_contacts()
	print("P2 Contact Visibility Godot checks: %d passed, %d failed" % [_passed, _failed])
	quit(0 if _failed == 0 else 1)


func _test_pu_client_and_2d_orbital_map_contacts() -> void:
	var pc: Node = PuClientScript.new()
	root.add_child(pc)
	pc.active = true
	pc.ship_id = "hesper_01"
	pc.latest_raw_state = _make_pu_state([-160.0, 0.0, 0.0], true, 2)
	var fsnap: Dictionary = pc.build_flight_snapshot()
	var tracks: Dictionary = fsnap.get("tracks", {})
	_check(tracks.has("meridian_02"), "PuClient emits meridian_02 in flight snapshot tracks")
	var m2_tr: Dictionary = tracks.get("meridian_02", {})
	_check(bool(m2_tr.get("occluded", false)), "PuClient forwards occluded=true for station-occluded meridian_02")
	_check(str(m2_tr.get("occluded_by", "")) == "station:ceres_low_depot", "PuClient forwards occluded_by=station:ceres_low_depot")
	_check(int(fsnap.get("out_of_range_ship_count", 0)) == 1, "PuClient forwards out_of_range_ship_count=1")
	_check(int(fsnap.get("nearby_ships_truncated", 0)) == 2, "PuClient forwards nearby_ships_truncated=2")

	# Verify Godot 2D Orbital Map renders meridian_02 (OCCLUDED) and kestrel_03 (OUT_OF_RANGE)
	var panel: Control = OrbitalPanelScript.new()
	panel.custom_minimum_size = Vector2(1024, 680)
	panel.size = Vector2(1024, 680)
	root.add_child(panel)
	await process_frame
	var st_2d := {
		"ship_id": "hesper_01",
		"frame_id": "BCI:ceres",
		"position_m": [700080.0, 0.0, 0.0],
		"velocity_mps": [0.0, 302.3155, 0.0],
		"ship_visible": true,
		"sim_time_s": 0.0,
		"catalogue": {
			"bodies": {"ceres": {"body_id": "ceres", "name": "Ceres", "radius_m": 473000.0, "gm_m3_s2": 6.26284e10}},
			"stations": {
				"ceres_low_depot": {"station_id": "ceres_low_depot", "name": "Ceres Low Depot", "parent_body_id": "ceres", "elements": {"a_m": 700000.0, "e": 0.0}},
				"ceres_high_depot": {"station_id": "ceres_high_depot", "name": "Ceres High Depot", "parent_body_id": "ceres", "elements": {"a_m": 1110000.0, "e": 0.0}},
			},
		},
		"station_poses": {
			"ceres_low_depot": {"position_m": [700000.0, 0.0, 0.0]},
			"ceres_high_depot": {"position_m": [864521.0, 698210.0, 0.0]},
		},
		"bridge_view": pc.latest_raw_state["bridge_view"],
	}
	panel.set_orbital_snapshot(st_2d)
	var map_canvas: Control = panel.get("_map_canvas")
	if map_canvas != null:
		map_canvas.size = Vector2(680, 420)
		map_canvas.queue_redraw()
	await process_frame
	await process_frame
	var drawn: Array[Dictionary] = panel.drawn_contacts()
	var ids: Array[String] = []
	var vis_by_id: Dictionary = {}
	for c in drawn:
		var cid := str(c.get("ship_id", ""))
		ids.push_back(cid)
		vis_by_id[cid] = str(c.get("visibility", ""))
	_check("meridian_02" in ids, "Godot 2D Orbital Map renders meridian_02: %s" % str(ids))
	_check("kestrel_03" in ids, "Godot 2D Orbital Map renders out-of-range kestrel_03: %s" % str(ids))
	_check(str(vis_by_id.get("meridian_02", "")) == "OCCLUDED", "Godot 2D Orbital Map marks meridian_02 OCCLUDED at t=0")
	_check(str(vis_by_id.get("kestrel_03", "")) == "OUT_OF_RANGE", "Godot 2D Orbital Map marks kestrel_03 OUT_OF_RANGE")
	panel.queue_free()
	pc.queue_free()


func _test_hud_non_overlapping_aft_markers_and_occ_tags() -> void:
	var pc: Node = PuClientScript.new()
	root.add_child(pc)
	pc.active = true
	pc.ship_id = "hesper_01"
	pc.latest_raw_state = _make_pu_state([-160.0, 0.0, 0.0], true, 1)
	var snap: Dictionary = pc.build_flight_snapshot()

	var cam := Camera3D.new()
	cam.position = Vector3.ZERO
	cam.rotation = Vector3.ZERO
	cam.fov = 70.0
	root.add_child(cam)
	cam.current = true

	var inst: Control = InstrumentsScript.new()
	inst.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	inst.size = Vector2(1280, 760)
	inst.camera = cam
	root.add_child(inst)
	var pose := {
		"position": Vector3.ZERO,
		"orientation": Quaternion.IDENTITY,
		"beacon": Vector3(0.0, 0.0, 80.0), # Exact aft (+Z) in Godot!
		"relative_velocity": Vector3.ZERO,
	}
	inst.update_flight(pose, snap, {"online": true, "stale": false, "action": ""})
	inst.queue_redraw()
	await process_frame
	await process_frame
	await process_frame

	var mlabels: Array = inst.hud_rects.get("marker_labels", [])
	_check(mlabels.size() >= 2, "Instruments drew >= 2 aft marker labels (BEACON + Meridian 02): %d" % mlabels.size())
	var overlaps := 0
	for i in range(mlabels.size()):
		for j in range(i + 1, mlabels.size()):
			var ra: Rect2 = mlabels[i]
			var rb: Rect2 = mlabels[j]
			if ra.intersects(rb):
				overlaps += 1
	_check(overlaps == 0, "Exact-aft HUD markers at t=0 have ZERO label overlap (overlaps=%d)" % overlaps)
	inst.queue_free()
	cam.queue_free()
	pc.queue_free()


func _test_cic_3d_ingests_occluded_and_clear_contacts() -> void:
	var pc: Node = PuClientScript.new()
	root.add_child(pc)
	pc.active = true
	pc.ship_id = "hesper_01"
	var cic: Control = CicSceneScript.new()
	root.add_child(cic)

	pc.latest_raw_state = _make_pu_state([-160.0, 0.0, 0.0], true, 0)
	cic.update_plot(pc.build_flight_snapshot(), "")
	var labels0: Array = cic.get("_overlay_labels")
	var found_occ := false
	for l in labels0:
		if l is Dictionary and str((l as Dictionary).get("key", "")) == "trk_meridian_02":
			found_occ = "[OCC]" in str((l as Dictionary).get("text", ""))
	_check(found_occ, "3D CIC labels station-occluded meridian_02 with [OCC] at t=0")

	pc.latest_raw_state = _make_pu_state([-6.76, -3272.31, 0.0], false, 0)
	cic.update_plot(pc.build_flight_snapshot(), "")
	var labels60: Array = cic.get("_overlay_labels")
	var found_clear := false
	var got_txt := ""
	for l in labels60:
		if l is Dictionary and str((l as Dictionary).get("key", "")) == "trk_meridian_02":
			got_txt = str((l as Dictionary).get("text", ""))
			found_clear = ("MERIDIAN" in got_txt.to_upper()) and (not ("[OCC]" in got_txt))
	_check(found_clear, "3D CIC labels clear meridian_02 at t=60 (3.27 km) without [OCC] (got='%s')" % got_txt)
	cic.queue_free()
	pc.queue_free()
