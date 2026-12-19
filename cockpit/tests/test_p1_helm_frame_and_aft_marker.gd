extends SceneTree
## P1 Headless Godot Regression: Frame & Helm Truth (`PuClient` + `SnapshotBuffer` + `Instruments`)
## and Exact-Aft HUD Marker Continuity (F3.1-F3.3).

const PuClientScript = preload("res://pu_client.gd")
const SnapshotBufferScript = preload("res://snapshot_buffer.gd")
const InstrumentsScript = preload("res://instruments.gd")
const Frame = preload("res://frame.gd")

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


func _run() -> void:
	_test_pu_client_velocity_frame_sync_and_orbit_frame_switch()
	_test_exact_aft_marker_continuity()
	_test_low_speed_and_nav_guidance_parity()
	print("P1 Helm Frame & Aft Marker Godot checks: %d passed, %d failed" % [_passed, _failed])
	quit(0 if _failed == 0 else 1)


func _test_pu_client_velocity_frame_sync_and_orbit_frame_switch() -> void:
	var pc: Node = PuClientScript.new()
	root.add_child(pc)
	pc.active = true
	pc.ship_id = "hesper_01"
	pc.latest_raw_state = {
		"ship_id": "hesper_01",
		"epoch": "pu_test",
		"sim_time_ns": "1000000000",
		"hull_id": "lab_courier",
		"armed": false,
		"seat_owners": {"helm": pc.session_id()},
		"orbital_state": {
			"primary_body_id": "ceres",
			"frame_id": "BCI:ceres",
			"fidelity": "ACTIVE",
			"position_m": [700080.0, 0.0, 0.0],
			"velocity_mps": [0.0, 302.3155, 0.0],
			"q_wxyz": [1.0, 0.0, 0.0, 0.0],
			"omega_rad_s": [0.0, 0.0, 0.0],
			"engineering": {"main_fuel_kg": 2800.0, "rcs_fuel_kg": 120.0, "temp_k": 310.0, "o2_kg": 80.0, "hull_integrity": 1.0},
		},
		"bridge_view": {
			"origin_frame_id": "BCI:ceres",
			"frame_revision": 1,
			"selected_target_id": "meridian_02",
			"primary_body": {"body_id": "ceres", "name": "Ceres", "radius_m": 473000.0, "mu": 6.26284e10, "rel_position_m": [-700080.0, 0.0, 0.0], "distance_m": 700080.0},
			"reference_station": {
				"station_id": "ceres_low_depot",
				"name": "Ceres Low Depot",
				"berth_id": "berth_alpha",
				"range_m": 80.0,
				"station_rel_position_m": [-80.0, 0.0, 0.0],
				"station_rel_velocity_mps": [0.0, -3.2, 0.0],
				"berth_rel_position_m": [0.0, 0.0, 0.0],
				"berth_rel_velocity_mps": [0.0, 0.0, 0.0],
				"dock_state": "FREE",
				"dock_metrics": {"corridor_ok": false},
			},
			"nearby_ships": [
				{"ship_id": "meridian_02", "hull_id": "lab_courier", "fidelity": "DOCKED", "range_m": 160.0, "rel_position_m": [-160.0, 0.0, 0.0], "rel_velocity_mps": [0.0, -6.4, 0.0]},
			],
			"telemetry": {
				"heading_deg": 0.0,
				"pitch_deg": 0.0,
				"roll_deg": 0.0,
				"velocity_frame": "TARGET_SHIP",
				"hud_rel_velocity_mps": [0.0, 6.4, 0.0],
				"body_orbit_velocity_mps": [0.0, 302.3155, 0.0],
				"target_rel_velocity_mps": [0.0, 6.4, 0.0],
				"target_rel_speed_mps": 6.4,
				"speed_mps": 6.4,
				"orbital_speed_mps": 302.3155,
				"range_m": 160.0,
				"closing_mps": 0.0,
				"altitude_m": 227080.0,
				"accel_g": 0.28,
				"delivered": 0.112,
				"delivered_n": 20160.0,
				"nav_guidance": {
					"target_id": "meridian_02",
					"velocity_frame": "TARGET_SHIP",
					"d_stop_m": 2.08,
					"stop_distance_m": 2.08,
					"retro_err_deg": 90.0,
					"prograde_err_deg": 90.0,
					"retro_locked": false,
					"flying_aft": false,
					"brake_capable": true,
					"brake_state": "OPENING",
					"brake_margin_m": 157.92,
					"t_flip_s": 3.49,
				},
			},
		},
	}

	var snap: Dictionary = pc.build_flight_snapshot()
	var buf: RefCounted = SnapshotBufferScript.new()
	buf.accept(snap, 1_000_000)
	var pose: Dictionary = buf.display_pose(1_050_000)

	var body_v := Frame.wire_vector(snap.get("velocity_mps", [0.0, 0.0, 0.0]))
	var rel_v: Vector3 = pose.get("relative_velocity", Vector3.ZERO)
	_check(absf(body_v.length() - 302.3155) < 0.05, "PuClient preserves body_orbit velocity_mps (302.3 m/s) for [O] BODY_ORBIT switching: %.2f" % body_v.length())
	_check(absf(rel_v.length() - 6.4) < 0.05, "SnapshotBuffer relative_velocity matches selected-ship speed_mps (6.4 m/s, not 0.0): %.3f" % rel_v.length())
	_check(str(snap.get("velocity_frame", "")) == "TARGET_SHIP", "PuClient forwards explicit velocity_frame=TARGET_SHIP")
	_check(absf(float(snap.get("delivered", 0.0)) - 0.112) < 0.002 and absf(float(snap.get("delivered_n", 0.0)) - 20160.0) < 1.0, "PuClient forwards real autopilot delivered/delivered_n")

	pc.queue_free()


func _test_exact_aft_marker_continuity() -> void:
	var cam := Camera3D.new()
	cam.fov = 65.0
	cam.position = Vector3.ZERO
	cam.quaternion = Quaternion.IDENTITY # camera looks along -Z; +Z is exact aft
	root.add_child(cam)

	var inst: Control = InstrumentsScript.new()
	inst.camera = cam
	root.add_child(inst)

	var bounds := Rect2(258.0, 128.0, 696.0, 420.0)
	var center := Vector2(640.0, 360.0)
	var angles_deg := [0.0, 0.2, 0.4, 0.6, 0.7, 1.0, 1.5, 2.0, 3.0]
	var dirs := {
		"up": Vector3(0.0, 1.0, 0.0),
		"down": Vector3(0.0, -1.0, 0.0),
		"left": Vector3(-1.0, 0.0, 0.0),
		"right": Vector3(1.0, 0.0, 0.0),
	}

	var p0: Dictionary = inst._project(Vector3(0.0, 0.0, 1.0), bounds, center)
	_check(bool(p0.get("behind", false)) and bool(p0.get("exact_aft", false)) and (p0.at as Vector2).distance_to(center) < 0.5,
		"Exact aft (0 deg) projects smoothly to center with exact_aft=true")

	var max_jump_px := 0.0
	for dname in dirs.keys():
		var axis: Vector3 = dirs[dname]
		var prev_at: Vector2 = p0.at
		for a_deg in angles_deg:
			var rad := deg_to_rad(float(a_deg))
			var v := (Vector3(0.0, 0.0, cos(rad)) + axis * sin(rad)).normalized()
			var pr: Dictionary = inst._project(v, bounds, center)
			var cur_at: Vector2 = pr.at
			var jump := cur_at.distance_to(prev_at)
			max_jump_px = maxf(max_jump_px, jump)
			_check(bool(pr.get("behind", false)), "Off-aft %.1f deg (%s) retains behind=true" % [float(a_deg), dname])
			prev_at = cur_at

	_check(max_jump_px < 100.0, "Exact-aft sweep (0..3 deg in 4 dirs) has zero 420px edge snap (max step=%.1f px)" % max_jump_px)

	# Verify 2.5 deg off-aft pins cleanly to the expected screen edge (edge=true, exact_aft=false)
	var p_up: Dictionary = inst._project(Vector3(0.0, sin(deg_to_rad(2.5)), cos(deg_to_rad(2.5))), bounds, center)
	_check(bool(p_up.get("edge", false)) and not bool(p_up.get("exact_aft", true)) and absf((p_up.at as Vector2).y - bounds.position.y) < 1.0,
		"2.5 deg up-aft pins cleanly to top edge")

	inst.queue_free()
	cam.queue_free()


func _test_low_speed_and_nav_guidance_parity() -> void:
	var inst: Control = InstrumentsScript.new()
	root.add_child(inst)
	var snap := {
		"v": 4,
		"persistent_mode": true,
		"velocity_frame": "ROTATING_BERTH",
		"velocity_mps": [0.0, 302.3, 0.0],
		"beacon_velocity_mps": [0.0, 301.9, 0.0],
		"speed_mps": 0.40,
		"range_m": 25.0,
		"closing_mps": 0.40,
		"nav_guidance": {
			"d_stop_m": 0.01,
			"stop_distance_m": 0.01,
			"brake_margin_m": 24.99,
			"brake_capable": true,
			"brake_state": "COAST",
			"retro_locked": true,
			"retro_err_deg": 0.8,
			"prograde_err_deg": 179.2,
			"flying_aft": false,
			"t_flip_s": 0.03,
		},
		"tracks": {},
		"gravity_sources": [],
	}
	var pose := {
		"position": Vector3.ZERO,
		"orientation": Quaternion.IDENTITY,
		"beacon": Vector3(0.0, 0.0, -25.0),
		"relative_velocity": Vector3(0.0, 0.0, 0.40),
	}
	inst.update_flight(pose, snap, {"online": true, "stale": false})
	_check(float(inst._snapshot.get("nav_guidance", {}).get("d_stop_m", -1.0)) >= 0.0, "Instruments receives authoritative d_stop_m in PU nav_guidance")
	_check(absf(float(inst._snapshot.get("nav_guidance", {}).get("retro_err_deg", 180.0)) - 0.8) < 0.01, "Instruments receives real retro_err_deg (not 180.0 default)")
	inst.queue_free()
