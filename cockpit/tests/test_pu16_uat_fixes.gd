extends SceneTree

const FlightView = preload("res://flight_view.gd")
const OrbitalTransferPanel = preload("res://orbital_transfer_panel.gd")


func _fail(msg: String) -> void:
	push_error("PU-16 UAT GODOT TEST FAILED: " + msg)
	quit(1)


func _build_sol_mock_state() -> Dictionary:
	return {
		"ship_id": "hesper_01",
		"ship_visible": true,
		"frame_id": "BCI:ceres",
		"sim_time_s": 120.0,
		"position_m": [700000.0, 0.0, 0.0],
		"velocity_mps": [0.0, 298.0, 0.0],
		"docked_station_id": "ceres_low_depot",
		"docked_berth_id": "berth_alpha",
		"lifecycle": "RUNNING",
		"clock_rate": 1,
		"catalogue": {
			"version": "pu-sol-system-v1",
			"bodies": {
				"sol": {"body_id": "sol", "parent_id": "", "name": "Sol", "gm_m3_s2": 1.3271244e20, "radius_m": 6.9634e8},
				"earth": {
					"body_id": "earth", "parent_id": "sol", "name": "Earth",
					"gm_m3_s2": 3.9860044e14, "radius_m": 6.371e6,
					"elements": {"a_m": 1.4959787e11, "e": 0.0167, "i_rad": 0.0, "raan_rad": 0.0, "argp_rad": 0.0, "m0_rad": 0.4, "epoch_ns": "0"},
				},
				"mars": {
					"body_id": "mars", "parent_id": "sol", "name": "Mars",
					"gm_m3_s2": 4.282837e13, "radius_m": 3.3895e6,
					"elements": {"a_m": 2.279392e11, "e": 0.0934, "i_rad": 0.032, "raan_rad": 0.86, "argp_rad": 4.99, "m0_rad": 1.4, "epoch_ns": "0"},
				},
				"ceres": {
					"body_id": "ceres", "parent_id": "sol", "name": "Ceres",
					"gm_m3_s2": 6.26325e10, "radius_m": 4.697e5,
					"elements": {"a_m": 4.142e11, "e": 0.0758, "i_rad": 0.184, "raan_rad": 1.40, "argp_rad": 1.28, "m0_rad": 2.6, "epoch_ns": "0"},
				},
			},
			"stations": {
				"ceres_low_depot": {
					"station_id": "ceres_low_depot", "parent_body_id": "ceres", "name": "Ceres Low Depot", "public_visible": true,
					"elements": {"a_m": 700000.0, "e": 0.0, "i_rad": 0.0, "raan_rad": 0.0, "argp_rad": 0.0, "m0_rad": 0.0, "epoch_ns": "0"},
					"ports": [{"berth_id": "berth_alpha"}],
				},
				"ceres_high_depot": {
					"station_id": "ceres_high_depot", "parent_body_id": "ceres", "name": "Ceres High Depot", "public_visible": true,
					"elements": {"a_m": 1100000.0, "e": 0.0, "i_rad": 0.0, "raan_rad": 0.0, "argp_rad": 0.0, "m0_rad": 1.2, "epoch_ns": "0"},
					"ports": [{"berth_id": "berth_beta"}],
				},
				"mars_orbital_ring": {
					"station_id": "mars_orbital_ring", "parent_body_id": "mars", "name": "Mars Orbital Ring", "public_visible": true,
					"elements": {"a_m": 6000000.0, "e": 0.0, "i_rad": 0.0, "raan_rad": 0.0, "argp_rad": 0.0, "m0_rad": 0.3, "epoch_ns": "0"},
					"ports": [{"berth_id": "berth_mars_1"}],
				},
				"mars_phobos_fuel": {
					"station_id": "mars_phobos_fuel", "parent_body_id": "mars", "name": "Phobos Fuel Depot", "public_visible": true,
					"elements": {"a_m": 9376000.0, "e": 0.015, "i_rad": 0.0, "raan_rad": 0.0, "argp_rad": 0.0, "m0_rad": 2.1, "epoch_ns": "0"},
					"ports": [{"berth_id": "berth_phobos_1"}],
				},
				"earth_leo_hub": {
					"station_id": "earth_leo_hub", "parent_body_id": "earth", "name": "Earth LEO Hub", "public_visible": true,
					"elements": {"a_m": 6971000.0, "e": 0.0, "i_rad": 0.0, "raan_rad": 0.0, "argp_rad": 0.0, "m0_rad": 0.8, "epoch_ns": "0"},
					"ports": [{"berth_id": "berth_leo_1"}],
				},
			},
		},
		"station_poses": {
			"ceres_low_depot": {"position_m": [700000.0, 0.0, 0.0]},
			"ceres_high_depot": {"position_m": [-450000.0, 1003000.0, 0.0]},
		},
	}


func _initialize() -> void:
	call_deferred("_run")


func _run() -> void:
	# 1. Verify movable ORBIT_EXTERIOR camera fixed around ship + double-right-click target lock reset
	var view := FlightView.new()
	root.add_child(view)
	await process_frame

	view.camera_mode = "ORBIT_EXTERIOR"
	view.selected_target_id = "ceres_high_depot"
	var pose := {
		"position": Vector3(0.0, 0.0, 0.0),
		"orientation": Quaternion.IDENTITY,
		"beacon": Vector3(0.0, 0.0, -500.0),
	}
	# Target located at Python (+200, -350, +80) -> Godot (+350, +80, -200)
	var snap := {
		"tick": 10,
		"hull_id": "lab_courier",
		"persistent_mode": true,
		"selected_target_id": "ceres_high_depot",
		"tracks": {
			"ceres_high_depot": {"position_m": [200.0, -350.0, 80.0]},
		},
	}
	var local_ui := {"online": true, "stale": false, "station": "helm"}
	view.show_flight(pose, snap, local_ui)
	var cam: Camera3D = view._camera
	var p0: Vector3 = cam.position
	var r0: float = p0.length()
	if r0 < 10.0:
		_fail("Expected exterior camera offset away from ship, got radius %.2f" % r0)

	# Right-mouse drag orbits camera freely around the ship at fixed radius
	view.orbit_drag(Vector2(240.0, -90.0))
	view.show_flight(pose, snap, local_ui)
	var p1: Vector3 = cam.position
	if absf(p1.length() - r0) > 0.5:
		_fail("Exterior orbit drag changed radius from %.2f to %.2f" % [r0, p1.length()])
	if p1.distance_to(p0) < 5.0:
		_fail("Exterior orbit drag did not move camera around ship (delta=%.2f)" % p1.distance_to(p0))

	# Double right-click locks camera behind ship looking straight through ship toward selected target
	var lock_lbl: String = view.reset_orbit_camera_to_target(pose, snap)
	if not view.orbit_target_locked or lock_lbl.find("CERES HIGH DEPOT") == -1:
		_fail("Expected orbit_target_locked on CERES HIGH DEPOT, got locked=%s lbl=%s" % [view.orbit_target_locked, lock_lbl])
	view.show_flight(pose, snap, local_ui)
	var tgt_dir := Vector3(350.0, 80.0, -200.0).normalized()
	var cam_fwd := (-cam.global_transform.basis.z).normalized()
	var align_dot := cam_fwd.dot(tgt_dir)
	if align_dot < 0.90:
		_fail("Target-locked exterior camera not facing selected target (dot=%.3f)" % align_dot)
	if cam.position.dot(tgt_dir) >= 0.0:
		_fail("Target-locked exterior camera should sit BEHIND ship relative to target (dot=%.3f)" % cam.position.dot(tgt_dir))

	# Dragging after target lock unlocks smoothly without sudden jump
	var pos_before_unlock: Vector3 = cam.position
	view.orbit_drag(Vector2(2.0, 0.0))
	if view.orbit_target_locked:
		_fail("Expected orbit_drag to release orbit_target_locked")
	view.show_flight(pose, snap, local_ui)
	var jump_m := cam.position.distance_to(pos_before_unlock)
	if jump_m > 3.0:
		_fail("Unlocking from target lock caused abrupt camera jump: %.2f m" % jump_m)

	# 2. Verify interactive pure-2D Sol / Local orbital map (select, pan, zoom, recenter)
	var panel := OrbitalTransferPanel.new()
	panel.size = Vector2(1280, 720)
	root.add_child(panel)
	await process_frame
	panel.set_orbital_snapshot(_build_sol_mock_state())
	await process_frame
	await process_frame

	var selected_events: Array[String] = []
	panel.destination_selected.connect(func(sid: String, _bid: String) -> void:
		selected_events.push_back(sid)
	)

	# Switch to SOL view and verify hit targets + zoom + pan + click-to-select + cycle + recenter
	panel.set_map_view_mode("SOL")
	await process_frame
	await process_frame

	panel.zoom_map(1.8)
	if absf(panel.get_map_zoom() - 1.8) > 0.01:
		_fail("Expected map zoom 1.8, got %.3f" % panel.get_map_zoom())
	panel.pan_map(Vector2(64.0, -42.0))
	if panel.get_map_pan().distance_to(Vector2(64.0, -42.0)) > 0.5:
		_fail("Expected map pan (64,-42), got %s" % str(panel.get_map_pan()))
	await process_frame
	await process_frame

	var sol_hits: Array[Dictionary] = panel.map_hit_targets()
	var mars_hit: Dictionary = {}
	for h in sol_hits:
		if str(h.get("body_id", "")) == "mars":
			mars_hit = h
			break
	if mars_hit.is_empty():
		_fail("Expected Mars hit target on 2D Sol map, got %d hits" % sol_hits.size())

	var picked1: String = panel.click_map_at(mars_hit["pos"])
	if picked1 not in ["mars_orbital_ring", "mars_phobos_fuel"]:
		_fail("Clicking Mars should select a Mars station, got '%s'" % picked1)
	if panel.selected_station_id() != picked1:
		_fail("Destination selector did not sync with Sol map click ('%s' != '%s')" % [panel.selected_station_id(), picked1])

	# Clicking Mars a second time cycles to its second station!
	var picked2: String = panel.click_map_at(mars_hit["pos"])
	if picked2 == picked1 or picked2 not in ["mars_orbital_ring", "mars_phobos_fuel"]:
		_fail("Second click on Mars should cycle Mars stations, got '%s' after '%s'" % [picked2, picked1])

	panel.recenter_map()
	if absf(panel.get_map_zoom() - 1.0) > 0.001 or panel.get_map_pan().length() > 0.1:
		_fail("Recenter did not restore 1.0x and (0,0): zoom=%.2f pan=%s" % [panel.get_map_zoom(), str(panel.get_map_pan())])

	# Switch to LOCAL view and verify clicking ceres_high_depot selects it!
	panel.set_map_view_mode("LOCAL")
	await process_frame
	await process_frame
	var local_hits: Array[Dictionary] = panel.map_hit_targets()
	var high_hit: Dictionary = {}
	for h in local_hits:
		if str(h.get("station_id", "")) == "ceres_high_depot":
			high_hit = h
			break
	if high_hit.is_empty():
		_fail("Expected ceres_high_depot hit target in 2D Local map")
	var picked_local: String = panel.click_map_at(high_hit["pos"])
	if picked_local != "ceres_high_depot" or panel.selected_station_id() != "ceres_high_depot":
		_fail("Local map click failed to select ceres_high_depot (got '%s')" % picked_local)
	if selected_events.size() < 2:
		_fail("Expected destination_selected signal emissions from map clicks")

	print("PU16_UAT_GODOT_PASS: exterior_orbit_drag=OK target_lock_dot=%.3f sol_map_select=%s->%s local_select=%s" % [
		align_dot, picked1, picked2, picked_local
	])
	quit(0)
