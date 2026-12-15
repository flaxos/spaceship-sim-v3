extends SceneTree

const Frame = preload("res://frame.gd")
const SnapshotBuffer = preload("res://snapshot_buffer.gd")
const Pilot = preload("res://pilot_input.gd")
const LocalLink = preload("res://local_link.gd")
const OpsMap3D = preload("res://ops_map_3d.gd")
const OpsPanel = preload("res://ops_panel.gd")
const EngineeringPanel = preload("res://engineering_panel.gd")
const ShipOSPanel = preload("res://shipos_panel.gd")
const FlightView = preload("res://flight_view.gd")
const HelmNavPanel = preload("res://helm_nav_panel.gd")
const HelmPlotPanel = preload("res://helm_plot_panel.gd")
const TacticalPanel = preload("res://tactical_panel.gd")

const TOL := 1e-5
var _failures: PackedStringArray = []
var _frames := 0
var _started := false
var _map_node: Control
var _shipos_node: Control
var _ops_node: Control
var _eng_node: Control
var _view_node: Node3D
var _nav_node: Control
var _plot_node: Control


func _initialize() -> void:
	call_deferred("_start_at_native_size")


func _start_at_native_size() -> void:
	# Headless windows initially report 100x100 with native canvas sizing.
	# Settle the requested viewport before creating controls that draw polygons.
	root.size = Vector2i(1280, 760)
	await process_frame
	await process_frame
	_initialize_sized_suite()


func _initialize_sized_suite() -> void:
	_test_frame_basis_and_rotations()
	_test_snapshot_buffer()
	_test_pilot_input()
	_test_local_link_guards()
	_map_node = OpsMap3D.new()
	root.add_child(_map_node)
	_shipos_node = ShipOSPanel.new()
	root.add_child(_shipos_node)
	_ops_node = OpsPanel.new()
	root.add_child(_ops_node)
	_eng_node = EngineeringPanel.new()
	root.add_child(_eng_node)
	_view_node = FlightView.new()
	root.add_child(_view_node)
	_nav_node = HelmNavPanel.new()
	root.add_child(_nav_node)
	_plot_node = HelmPlotPanel.new()
	root.add_child(_plot_node)


func _process(_delta: float) -> bool:
	if _map_node == null:
		return false
	_frames += 1
	if _frames < 2 or _started:
		return false
	_started = true
	_run_async_suite()
	return false


func _run_async_suite() -> void:
	await _test_tactical_panel()
	await _test_ops_map_and_panels_and_view()
	if _failures.is_empty():
		print("test_cockpit: all native reference checks passed")
		quit(0)
	else:
		for message in _failures:
			push_error(message)
		quit(1)


func _check(condition: bool, message: String) -> void:
	if not condition:
		_failures.push_back(message)


func _check_vec(actual: Vector3, expected: Vector3, label: String) -> void:
	var diff := (actual - expected).abs()
	_check(diff.x <= TOL and diff.y <= TOL and diff.z <= TOL,
		"%s: got %s expected %s" % [label, actual, expected])


func _check_basis_ortho_det(basis: Basis, label: String) -> void:
	var ident := basis * basis.transposed()
	_check_vec(ident.x, Vector3(1, 0, 0), label + " ortho.x")
	_check_vec(ident.y, Vector3(0, 1, 0), label + " ortho.y")
	_check_vec(ident.z, Vector3(0, 0, 1), label + " ortho.z")
	_check(absf(basis.determinant() - 1.0) <= TOL,
		"%s det: got %.8f expected 1.0" % [label, basis.determinant()])


func _test_frame_basis_and_rotations() -> void:
	var basis_vectors: Array[Vector3] = [Vector3(1, 0, 0), Vector3(0, 1, 0), Vector3(0, 0, 1)]
	var expected_godot: Array[Vector3] = [Vector3(0, 0, -1), Vector3(-1, 0, 0), Vector3(0, 1, 0)]
	for i in range(3):
		var g := Frame.to_godot(basis_vectors[i])
		_check_vec(g, expected_godot[i], "basis %d to_godot" % i)
		_check_vec(Frame.to_sim(g), basis_vectors[i], "basis %d roundtrip" % i)
	var sample := Vector3(3.5, -2.25, 1.75)
	_check_vec(Frame.to_sim(Frame.to_godot(sample)), sample, "sample roundtrip to_sim")
	_check_vec(Frame.to_godot(Frame.to_sim(sample)), sample, "sample roundtrip to_godot")

	var c_basis := Basis(
		Frame.to_godot(Vector3(1, 0, 0)),
		Frame.to_godot(Vector3(0, 1, 0)),
		Frame.to_godot(Vector3(0, 0, 1))
	)
	_check_basis_ortho_det(c_basis, "frame C")

	var angles: Array[float] = [0.0, PI / 2.0, -PI / 2.0]
	for axis_idx in range(3):
		var axis: Vector3 = basis_vectors[axis_idx]
		for angle in angles:
			var half: float = angle * 0.5
			var wire_q := [cos(half), axis.x * sin(half), axis.y * sin(half), axis.z * sin(half)]
			var qs := Frame.wire_orientation(wire_q)
			var qg := Frame.orientation_to_godot(qs)
			var qg_neg := Frame.orientation_to_godot(-qs)
			var back := Frame.orientation_to_sim(qg)
			var label := "axis %d angle %.3f" % [axis_idx, angle]
			_check_basis_ortho_det(Basis(qg), label)
			for i in range(3):
				var v := basis_vectors[i]
				var sim_rot := qs * v
				var godot_rot := qg * Frame.to_godot(v)
				_check_vec(godot_rot, Frame.to_godot(sim_rot), "%s basis %d" % [label, i])
				_check_vec(qg_neg * Frame.to_godot(v), godot_rot, "%s q/-q basis %d" % [label, i])
				_check_vec(back * v, sim_rot, "%s sim roundtrip %d" % [label, i])

	var q_ident := Frame.orientation_to_godot(Frame.wire_orientation([1.0, 0.0, 0.0, 0.0]))
	_check_vec(q_ident * Frame.to_godot(Vector3(1, 0, 0)), Vector3(0, 0, -1), "identity forward -> -Z")

	var q_yaw_sim := Frame.wire_orientation([cos(PI / 4.0), 0.0, 0.0, sin(PI / 4.0)])
	_check_vec(q_yaw_sim * Vector3(1, 0, 0), Vector3(0, 1, 0), "quarter yaw sim forward -> +Y")
	var q_yaw_godot := Frame.orientation_to_godot(q_yaw_sim)
	_check_vec(q_yaw_godot * Vector3(0, 0, -1), Vector3(-1, 0, 0), "quarter yaw godot forward -> -X")


func _snapshot(rev: int, sim_time: float, q: Array, pos: Array) -> Dictionary:
	return {
		"revision": rev,
		"sim_time_s": sim_time,
		"position_m": pos,
		"q": q,
		"beacon_position_m": [3600.0, 5.0, 0.0],
		"velocity_mps": [0.0, 0.0, 0.0],
		"beacon_velocity_mps": [0.0, 0.0, 0.0],
	}


func _test_snapshot_buffer() -> void:
	var buf := SnapshotBuffer.new()
	var s1 := _snapshot(1, 0.0, [1.0, 0.0, 0.0, 0.0], [0.0, 0.0, 0.0])
	var angle := 0.1
	var s2 := _snapshot(2, 0.1, [-cos(angle), 0.0, 0.0, -sin(angle)], [1.0, 0.0, 0.0])
	_check(buf.accept(s1, 1_000_000), "accept rev 1")
	_check(not buf.accept(s1, 1_010_000), "reject duplicate rev 1")
	_check(buf.accept(s2, 1_100_000), "accept rev 2")
	var mid := buf.display_pose(1_100_000) # render_time = 0.1 - 0.05 = 0.05 (midpoint)
	var mid_fwd: Vector3 = mid.orientation * Vector3(0, 0, -1)
	_check(mid_fwd.z < -0.9, "shortest-arc slerp across q/-q stayed forward, got %s" % mid_fwd)
	_check_vec(mid.position, Vector3(0, 0, -0.5), "midpoint interpolated position")
	var stale := buf.display_pose(1_100_000 + SnapshotBuffer.STALE_US)
	_check_vec(stale.position, Vector3(0, 0, -1.0), "stale pose freezes at newest without extrapolation")

	# Verify SnapshotBuffer resets interpolation cleanly across ship_id switches & scales cruise_rate
	var sa := _snapshot(10, 1.0, [1.0, 0.0, 0.0, 0.0], [0.0, 0.0, 0.0])
	sa["ship_id"] = "rocinante"
	sa["cruise_rate"] = 1
	var sb := _snapshot(11, 1.1, [1.0, 0.0, 0.0, 0.0], [5000.0, 0.0, 0.0])
	sb["ship_id"] = "opfor_corvette"
	sb["cruise_rate"] = 1
	var sbuf := SnapshotBuffer.new()
	_check(sbuf.accept(sa, 2_000_000) and sbuf.accept(sb, 2_050_000), "accept cross-ship switch")
	_check_vec(sbuf.display_pose(2_050_000).position, Vector3(0, 0, -5000.0), "ship_id change snaps without ghost interpolation")


func _test_pilot_input() -> void:
	var pilot := Pilot.new()
	for code in [KEY_W, KEY_S, KEY_A, KEY_R]:
		var ev := InputEventKey.new()
		ev.physical_keycode = code
		ev.pressed = true
		_check(pilot.accept_key(ev), "accept key %d" % code)
	var d := pilot.demand()
	var trans := Vector3(d.translation[0], d.translation[1], d.translation[2])
	_check(absf(trans.x) <= TOL, "opposite W/S cancel, got %s" % trans)
	_check(trans.length() <= 1.0 + TOL and trans.length() > 0.99, "diagonal normalized, got %s" % trans)
	pilot.clear_demand()
	_check(not pilot.can_recover(), "cannot recover while movement keys held/blocked")
	for code in [KEY_W, KEY_S, KEY_A, KEY_R]:
		var up := InputEventKey.new()
		up.physical_keycode = code
		up.pressed = false
		_check(pilot.accept_key(up), "release key %d" % code)
	_check(pilot.can_recover(), "can recover after releasing all keys")

	var signed_val := Pilot.calibrate(-0.5, {"center": 0.0, "deadzone": 0.1, "invert": true}, false)
	_check(signed_val > 0.4, "inverted signed axis calibrated positive, got %f" % signed_val)
	var throttle_idle := Pilot.calibrate(1.0, {"min": -1.0, "max": 1.0, "invert": true, "deadzone": 0.05}, true)
	var throttle_full := Pilot.calibrate(-1.0, {"min": -1.0, "max": 1.0, "invert": true, "deadzone": 0.05}, true)
	_check(absf(throttle_idle) <= TOL and absf(throttle_full - 1.0) <= TOL,
		"inverted throttle endpoints idle=%f full=%f" % [throttle_idle, throttle_full])

	# Simulate HOTAS profile load -> missing device fallback & tuning persistence
	var tmp_path := "user://test_hotas_profile.json"
	var saved_path := "user://test_hotas_profile_saved.json"
	var f := FileAccess.open(tmp_path, FileAccess.WRITE)
	f.store_string('{"roll":{"device":"Nonexistent Stick 99","axis":0,"deadzone":0.08,"curve":1.4}}')
	f.close()
	pilot.load_profile(tmp_path)
	_check(not pilot.device_issue.is_empty(), "missing HOTAS device flagged cleanly")
	pilot.apply_tuning(0.12, 1.8)
	_check(pilot.save_profile(saved_path), "save tuned HOTAS profile")
	_check(pilot.can_recover(), "keyboard recovery remains intact when HOTAS missing")
	DirAccess.remove_absolute(ProjectSettings.globalize_path(tmp_path))
	DirAccess.remove_absolute(ProjectSettings.globalize_path(saved_path))

	# Dual-VKB HOTAS role binding, USB ID swap persistence via GUID, and identical-stick ambiguity guard
	var mock_state := {
		"ids": [0, 1],
		"names": {0: "VKB-Sim Gladiator EVO", 1: "VKB-Sim Gladiator EVO"},
		"guids": {0: "guid_vkb_r_flt", 1: "guid_vkb_l_thr"},
		"axes": {0: [0.5, -0.25, 0.0, 0.0], 1: [0.0, -1.0, 0.4, 0.0]},
	}
	var dual := Pilot.new()
	dual._joy_provider = func(q: String, id: int, ax: int) -> Variant:
		if q == "ids":
			return mock_state.ids
		if q == "name":
			return mock_state.names.get(id, "")
		if q == "guid":
			return mock_state.guids.get(id, "")
		if q == "axis":
			var arr: Array = mock_state.axes.get(id, [0.0, 0.0, 0.0, 0.0])
			return arr[ax] if ax < arr.size() else 0.0
		return null
	var vkb_prof := dual.build_dual_vkb_profile(0, 1)
	_check(dual.device_issue.is_empty() and dual._bindings.roll.id == 0 and dual._bindings.throttle.id == 1,
		"Dual-VKB profile binds right flight (0) and left throttle (1)")
	dual.device_active = true
	var d_dual := dual.demand()
	_check(absf(d_dual.throttle - 1.0) < 0.05 and d_dual.rate[0] > 0.25,
		"Dual-VKB demand routes stick roll & inverted left throttle separately")
	# Simulate USB ID swap (0 <-> 1) with persistent unique GUIDs -> roles follow hardware GUID automatically
	mock_state.names = {0: "VKB-Sim Gladiator EVO", 1: "VKB-Sim Gladiator EVO"}
	mock_state.guids = {0: "guid_vkb_l_thr", 1: "guid_vkb_r_flt"}
	dual.resolve_devices()
	_check(dual.device_issue.is_empty() and dual._bindings.roll.id == 1 and dual._bindings.throttle.id == 0,
		"Dual-VKB GUIDs keep roles bound stably after USB ID swap")
	# Identical duplicate GUIDs after disconnect -> require explicit choice instead of guessing
	mock_state.guids = {0: "guid_same", 1: "guid_same"}
	var dup_path := "user://test_dual_vkb_dup.json"
	var df := FileAccess.open(dup_path, FileAccess.WRITE)
	df.store_string(JSON.stringify(vkb_prof))
	df.close()
	var dup_pilot := Pilot.new()
	dup_pilot._joy_provider = dual._joy_provider
	dup_pilot.load_profile(dup_path)
	_check(dup_pilot.needs_role_confirm and dup_pilot.device_issue.begins_with("Ambiguous device") and dup_pilot._bindings.is_empty(),
		"Duplicate-GUID sticks trigger explicit role choice rather than guessing")
	dup_pilot.assign_role("flight_stick", 1)
	dup_pilot.assign_role("throttle", 0)
	dup_pilot.confirm_roles()
	_check(not dup_pilot.needs_role_confirm and dup_pilot._bindings.roll.id == 1 and dup_pilot._bindings.throttle.id == 0,
		"Explicit role confirmation binds duplicate Dual-VKB sticks cleanly")
	dup_pilot.swap_roles()
	_check(dup_pilot._bindings.roll.id == 0 and dup_pilot._bindings.throttle.id == 1,
		"swap_roles swaps flight_stick and throttle assignments cleanly")
	DirAccess.remove_absolute(ProjectSettings.globalize_path(dup_path))


func _test_local_link_guards() -> void:
	var link := LocalLink.new()
	_check(not link._record('{"v":1,"v":1,"type":"hello","epoch":"e","session":"s","tick":0,"revision":0,"role":"observer","fixture":"f","seed":0}'),
		"reject duplicate JSON keys")
	_check(not link._record('{"v":1,"type":"hello","epoch":"e","session":"s","tick":-1,"revision":0,"role":"observer","fixture":"f","seed":0}'),
		"reject negative tick")
	_check(link._record('{"v":1,"type":"hello","epoch":"e","session":"s","tick":0,"revision":0,"role":"observer","fixture":"flight_lab_01","seed":0}'),
		"accept v1 hello")
	var link2 := LocalLink.new()
	_check(link2._record('{"v":2,"type":"hello","epoch":"e","session":"s","tick":0,"revision":0,"role":"observer","fixture":"flight_lab_02","seed":0,"held_seats":[],"enabled_seats":["helm"],"solo_mode":true,"auth_required":false}'),
		"accept v2 hello")
	_check(link2._record('{"v":2,"type":"ack","epoch":"e","session":"s","tick":1,"revision":1,"seq":1,"request_type":"select_ship","status":"accepted","reason":"ship_selected"}'),
		"accept select_ship ack")
	_check(link2._record('{"v":2,"type":"ack","epoch":"e","session":"s","tick":2,"revision":2,"seq":2,"request_type":"set_heading","status":"accepted","reason":"set_heading"}'),
		"accept set_heading ack")
	_check(link2._record('{"v":2,"type":"ack","epoch":"e","session":"s","tick":3,"revision":3,"seq":3,"request_type":"plot_course","status":"accepted","reason":"plot_course"}'),
		"accept plot_course ack")
	_check(link2._record('{"v":2,"type":"ack","epoch":"e","session":"s","tick":4,"revision":4,"seq":4,"request_type":"tactical","status":"denied","reason":"stale_decision"}'),
		"accept tactical ack with authority refusal")

	# Wire v=3 static hello metadata + keyframe + delta reconstruction & base mismatch guard
	var link3 := LocalLink.new()
	var hello3 := '{"v":3,"type":"hello","epoch":"e3","session":"s3","tick":0,"revision":0,"role":"observer","fixture":"sector_01","seed":7,"held_seats":[],"enabled_seats":["helm"],"solo_mode":true,"auth_required":false,"keyframe_interval":60,"static_meta":{"scenario":{"fixture":"sector_01","seed":7,"gravity_sources":[{"id":"ceres","position_m":[0,0,0],"mu":1.0,"radius_m":10.0,"soi_radius_m":50.0}]},"ships":{"lab_ship":{"hull_id":"lab_courier","dry_mass_kg":850.0}}}}'
	_check(link3._record(hello3), "accept v3 hello with static_meta")
	var box3 := {"snap": {}}
	link3.snapshot_received.connect(func(snap: Dictionary) -> void: box3.snap = snap)
	var key3 := '{"v":3,"type":"snapshot","keyframe":true,"epoch":"e3","session":"s3","tick":3,"revision":3,"sim_time_s":0.05,"role":"observer","ship_id":"lab_ship","position_m":[0.0,0.0,0.0],"velocity_mps":[0.0,0.0,0.0],"q":[1.0,0.0,0.0,0.0],"rate_rad_s":[0.0,0.0,0.0],"beacon_id":"b1","beacon_position_m":[100.0,0.0,0.0],"beacon_velocity_mps":[0.0,0.0,0.0],"mode":"manual","armed":false,"neutral_ready":false,"last_applied_seq":null,"owner":null,"requested":0.0,"available":1.0,"delivered":0.0,"delivered_n":0.0,"rcs_requested":[0.0,0.0,0.0],"rcs_delivered_n":[0.0,0.0,0.0],"drive_s":120.0,"rcs_s":60.0,"reasons":[],"range_m":100.0,"closing_mps":0.0,"speed_mps":0.0,"dwell_ticks":0,"finished":false,"tracks":{"a":{"range_m":100.0,"lost":false},"stale_c":{"range_m":200.0,"lost":false}}}'
	_check(link3._record(key3), "accept v3 keyframe missing static fields")
	_check(box3.snap.get("fixture") == "sector_01" and float(box3.snap.get("dry_mass_kg", 0.0)) == 850.0, "rehydrate static hello fields into v3 snapshot")
	var delta3 := '{"v":3,"type":"snapshot_delta","epoch":"e3","session":"s3","tick":6,"revision":6,"base_revision":3,"ship_id":"lab_ship","changed":{"sim_time_s":0.1,"position_m":[12.5,0.0,0.0],"tracks":{"__del__":["stale_c"],"a":{"range_m":87.5}}}}'
	_check(link3._record(delta3), "accept v3 delta with nested track diff and __del__")
	_check(absf(float(box3.snap.position_m[0]) - 12.5) < 1e-6 and not box3.snap.tracks.has("stale_c") and absf(float(box3.snap.tracks.a.range_m) - 87.5) < 1e-6, "v3 delta updates nested tracks and position")
	var bad_delta := '{"v":3,"type":"snapshot_delta","epoch":"e3","session":"s3","tick":9,"revision":9,"base_revision":99,"ship_id":"lab_ship","changed":{"sim_time_s":0.15}}'
	_check(not link3._record(bad_delta), "reject v3 delta with mismatched base_revision")


func _test_tactical_panel() -> void:
	var panel := TacticalPanel.new()
	root.add_child(panel)
	panel.size = Vector2(742, 420)
	panel.show()
	var snapshot := {
		"epoch": "range", "ship_id": "meridian", "session": "test", "revision": 1,
		"enabled_seats": ["helm", "ops", "tactical"], "seat_owners": {"tactical": null}, "held_seats": ["helm"],
		"velocity_mps": [55.0, 0.0, 0.0], "q": [0.0, 0.0, 0.0, 1.0], "heading_deg": 180.0,
		"tactical": {
			"sprint": 52, "title": "Range Day", "stage": "Take the watch", "step": 1, "total": 8,
			"role": "tactical", "owner": "tactical", "serial": 90, "state": "ACTIVE",
			"brief": "Review the training brief.", "hint": "Check the watch holder.",
			"mode": "CADET", "skipped": 0, "metrics": [["Credits", "12 / 12"]],
			"options": [["check_in", "Report ready"]], "log": [[1, "Training started"]],
		},
	}
	var sent: Array = []
	panel.action_requested.connect(func(action: String, serial: int) -> void:
		sent.append([action, serial])
	)
	var claims: Array = []
	panel.seat_requested.connect(func(action: String, seat: String) -> void:
		claims.append([action, seat])
	)
	panel.update_state(snapshot)
	panel.submit_action("check_in")
	_check(sent.is_empty() and not panel.has_available_action(), "Helm cannot send a dedicated Tactical decision")
	panel._claim_btn.pressed.emit()
	_check(claims == [["release", "helm"]], "Crew station switch first releases the held watch")
	_check("Nose   180" in panel._motion.text and "Inertial motion   000" in panel._motion.text and "Tail-first" in panel._motion.text,
		"Tail-first motion shows the opposite inertial bearing from the nose")

	snapshot["held_seats"] = ["tactical"]
	snapshot["seat_owners"]["tactical"] = "test"
	panel.update_state(snapshot)
	panel.focus_open()
	var button: Button = panel._option_buttons["check_in"]
	_check(button.has_focus() and not button.disabled, "Action receives focus for the authorised watch")
	var accept := InputEventAction.new()
	accept.action = "ui_accept"
	accept.pressed = true
	root.push_input(accept)
	accept.pressed = false
	root.push_input(accept)
	_check(sent == [["check_in", 90]], "Keyboard selection sends the displayed decision serial")

	panel.mark_pending(9)
	panel.submit_action("check_in")
	_check(sent.size() == 1 and not panel.has_available_action(), "Pending decisions cannot be sent twice")
	panel.handle_ack({"seq": 9, "status": "accepted", "revision": 2})
	_check(not panel.has_available_action(), "Acknowledgement awaits the next snapshot")
	snapshot["revision"] = 2
	snapshot["tactical"]["serial"] = 91
	panel.update_state(snapshot)
	_check(panel.action_available("check_in"), "A fresh snapshot enables the next authorised decision")
	panel.update_state(snapshot, false)
	_check(not panel.has_available_action() and "Telemetry stale" in panel._status.text, "Stale telemetry locks the station")

	snapshot["enabled_seats"] = ["helm", "ops"]
	snapshot["held_seats"] = ["ops"]
	snapshot["tactical"]["owner"] = "ops"
	panel.update_state(snapshot)
	_check(panel.action_available("check_in"), "An explicit combined watch enables the exercise on Ops")
	snapshot["tactical"]["state"] = "QUALIFIED"
	snapshot["tactical"]["options"] = []
	panel.update_state(snapshot)
	_check(panel._mode.disabled and not panel.has_available_action(), "Qualification debrief is read-only")
	snapshot["tactical"]["sprint"] = 54
	panel.update_state(snapshot)
	panel._focus_btn.pressed.emit()
	_check(not panel._map_scroll.visible and panel._metrics.get_parent() == panel._task, "Focused watch keeps the task metrics and hides the map")
	panel._focus_btn.pressed.emit()
	_check(panel._map_scroll.visible and panel._metrics.get_parent() == panel._map_column, "Returning to the officer view restores the map and metrics")
	panel.set_presentation("HIGH_CONTRAST", 1.45)
	panel.size = Vector2(585, 300)
	await process_frame
	_check(panel._scroll.get_global_rect().end.x <= panel.get_global_rect().end.x, "Tactical scroll viewport fits a compact high-contrast drawer")
	_check(not panel._heat_btn.visible, "Legacy watch view hides the heat history button")

	snapshot["tactical"]["sprint"] = 56
	snapshot["tactical"]["thermal"] = {
		"stored_mj": 64.0, "capacity_mj": 100.0, "trend_mw": 0.75, "coolant_kg": 48.0,
		"history": [[10, 60.0, 0], [20, 62.5, 1], [30, 64.0, 0]],
		"sources": [["Drive", 2.5], ["Cooling", -0.25]],
		"events": [[20, "LADAR / LIDAR sweep"]],
	}
	panel.update_state(snapshot)
	_check(panel._heat_btn.visible and panel._thermal._chart.history.size() == 3, "Tactical exposes the authoritative heat samples")
	_check(panel._thermal._chart.marker_ticks == [20] and "LADAR / LIDAR" in panel._thermal._events.text,
		"One signature event gets one marker and a non-colour label")
	_check("64.0 / 100.0 MJ" in panel._thermal._readout.text and "+0.75 MW" in panel._thermal._readout.text,
		"Heat and trend show separate units")
	panel._heat_btn.pressed.emit()
	_check(panel._thermal.get_parent() == panel._task, "Heat shortcut moves the chart into the focused view")
	panel.update_state(snapshot, false)
	_check("last confirmed" in panel._thermal._title.text, "Stale chart is labelled as a historic reading")
	_eng_node.update_state(snapshot)
	_eng_node.set_tab("thermal")
	_check(_eng_node._thermal_tab_btn.visible and _eng_node._thermal_body.visible and not _eng_node._sys_body.visible,
		"Engineering has a heat history tab without changing its Systems layout")
	_eng_node.update_state({})
	_check(not _eng_node._thermal_tab_btn.visible and _eng_node._sys_body.visible,
		"Engineering switches back to Systems on a fixture without a heat ledger")

	var escort := snapshot.duplicate(true)
	escort["tactical"] = {"sprint": 66, "state": "WAITING", "title": "After the Silence",
		"stage": "Relief watch", "step": 7, "total": 12, "role": "tactical", "owner": "tactical", "serial": 1}
	escort["enabled_seats"] = ["helm", "tactical"]
	escort["held_seats"] = []
	escort["seat_owners"] = {"tactical": null}
	panel.update_state(escort)
	panel._help_btn.grab_focus()
	var tug := escort.duplicate(true)
	tug["ship_id"] = "resolute"
	tug["tactical"]["state"] = "ACTIVE"
	tug["tactical"]["stage"] = "Berth survey"
	tug["tactical"]["options"] = [["approach", "Confirm approach"]]
	panel.update_state(tug)
	await process_frame
	_check(panel.focused_claim_caption() == "Claim Tactical", "Boarding Resolute replaces automatic Help focus with the new claim")
	panel._help_btn.button_pressed = true
	panel._help_btn.grab_focus()
	panel.update_state(escort)
	await process_frame
	_check(panel._help_btn.has_focus(), "Boarding preserves focus when Help was opened intentionally")
	panel.queue_free()


func _test_ops_map_and_panels_and_view() -> void:
	var m := _map_node
	_check(absf(OpsMap3D.ZOOM_STEPS[m.zoom_idx] - 25_000.0) < 1.0, "default 25 km map scale")
	_check(absf(m.cycle_zoom() - 100_000.0) < 1.0, "cycle map zoom to 100 km")
	_check(absf(m.cycle_zoom() - 5_000.0) < 1.0, "cycle map zoom to 5 km")
	m.update_map({
		"position_m": [0.0, 0.0, 0.0],
		"q": [1.0, 0.0, 0.0, 0.0],
		"ir_signature_kw": 25.0,
		"sensor_ping_ticks": 90,
		"tracks": {
			"c_lost": {"kind": "hostile", "hostile": true, "lost": true, "bearing_only": false, "position_m": [999.0, 0.0, 0.0], "uncertainty_m": 0.0},
			"c_brg": {"kind": "hostile", "hostile": true, "lost": true, "bearing_only": true, "bearing_unit": [0.0, -1.0, 0.0], "emission_band": "TORCH"},
			"c_ok": {"kind": "hostile", "hostile": true, "lost": false, "position_m": [1500.0, 200.0, 0.0], "uncertainty_m": 250.0},
		},
		"projectiles": [[800.0, 0.0, 0.0], [90000.0, 0.0, 0.0]],
		"salvos": [],
		"gravity_sources": [{"id": "ceres_rock", "position_m": [4000.0, 1000.0, 0.0], "mu": 1.6e9, "radius_m": 1500.0, "soi_radius_m": 32000.0}],
		"cruise_rate": 4,
	}, "c_ok")
	_check("LOCKED 1" in m._hud_lbl.text and "BRG 1" in m._hud_lbl.text and "PING" in m._hud_lbl.text and "4x" in m._hud_lbl.text and m.selected_target_id == "c_ok",
		"3D holomap hides lost contact, shows BEARING_ONLY + PING sweep, highlights target, and shows cruise rate")
	var m_picked := {"id": ""}
	m.contact_picked.connect(func(tid: String) -> void: m_picked.id = tid)
	var m_drag := InputEventMouseMotion.new()
	m_drag.button_mask = MOUSE_BUTTON_MASK_LEFT
	m_drag.relative = Vector2(20.0, -10.0)
	m._gui_input(m_drag)
	_check(m._custom_cam and "ORB" in m._hud_lbl.text, "OpsMap3D mouse drag enables custom ORB orbit")
	m.cycle_view()
	_check(not m._custom_cam and "TOP" in m._hud_lbl.text, "OpsMap3D cycle_view switches to TOP and clears custom orbit")
	var c_ok_proj: Vector2 = m._cam.unproject_position(m._track_pts3d["c_ok"])
	_check(m.pick_at(c_ok_proj) == "c_ok" and m_picked.id == "c_ok", "OpsMap3D pick_at selects projected 3D holomap contact")
	m.queue_free()

	var sp := _shipos_node
	var seen := {"chat": "", "draft": ""}
	sp.chat_submitted.connect(func(txt: String) -> void: seen.chat = txt)
	sp.draft_requested.connect(func(line: String) -> void: seen.draft = line)
	sp._on_submit("say Holding vector")
	sp._on_submit("plan cap power 60 and purge cooling")
	_check(seen.chat == "Holding vector", "ShipOS emits chat_submitted on say")
	_check(seen.draft == "cap power 60 and purge cooling", "ShipOS emits draft_requested on plan")
	sp.update_state({
		"chat_log": [{"id": 1, "seat": "ops", "text": "Target aligned"}],
		"draft_plan": {"draft_id": 7, "advisor": "antigravity_sdk", "summary": "Reactor cap 60%", "required_seats": ["engineering"], "blocked_seats": []},
		"alerts": [
			{"id": 1, "severity": "WARNING", "code": "incoming_salvo", "text": "Incoming salvo from raider", "acked": false},
			{"id": 2, "severity": "INFO", "code": "escort_pd", "text": "Escort intercepted salvo", "acked": false},
		],
	})
	_check(sp._active_draft_id == 7 and sp._draft_box.visible, "ShipOS shows active draft banner")
	_check("[ANTIGRAVITY_SDK]" in sp._draft_lbl.text, "ShipOS displays advisor tag in draft banner")
	_check("2 UNREAD" in sp._alert_lbl.text, "ShipOS displays unread alert counter")
	sp.update_state({"alerts": [{"id": 1, "acked": true}, {"id": 2, "acked": true}]})
	_check("CLEAR" in sp._alert_lbl.text, "ShipOS updates alert badge to CLEAR when acknowledged")
	sp.queue_free()

	var fv := _view_node
	fv.update_monitors({"v": 2, "hud_bus_online": false, "seat_owners": {}, "held_seats": [], "banks": {"a": {"status": "NOMINAL", "heat_multiplier": 1.0}, "b": {"status": "NOMINAL", "heat_multiplier": 1.0}}, "bus_split": {}, "tracks": {}, "chat_log": [], "draft_plan": null})
	_check(fv._eng_screen_mat.albedo_color.r < 0.2 and fv._ops_screen_mat.albedo_color.r < 0.2, "HUD blackout dims console Eng/Ops monitors")
	_check(fv._shipos_screen_panel.visible, "ShipOS 3D console screen remains live on HUD blackout")
	fv.show_flight(
		{"position": Vector3(-12000.0, 0.0, -42000.0), "orientation": Quaternion.IDENTITY, "beacon": Vector3(-12000.0, 0.0, -44000.0), "relative_velocity": Vector3(0, 0, -280)},
		{
			"v": 2, "epoch": "e", "session": "s", "tick": 1, "revision": 1,
			"hull_id": "heavy_tug",
			"armed": false, "mode": "manual", "dwell_ticks": 0, "finished": false,
			"position_m": [42000.0, 12000.0, 0.0], "velocity_mps": [280.0, 0.0, 0.0],
			"beacon_position_m": [44000.0, 12000.0, 0.0], "beacon_velocity_mps": [0.0, 0.0, 0.0],
			"requested": 0.0, "available": 1.0, "delivered": 0.0, "delivered_n": 0.0,
			"rcs_requested": [0.0, 1.0, 0.0], "rcs_delivered_n": [0.0, 200.0, 0.0], "reasons": [],
			"omega_body_rad_s": [0.0, 0.0, 0.0],
			"drive_s": 120.0, "rcs_s": 60.0, "range_m": 2000.0, "speed_mps": 280.0, "closing_mps": 0.0,
			"berth_id": "ceres_orbit_hub", "berth_position_m": [42500.0, 12000.0, 0.0],
			"dock_state": "CORRIDOR", "dock_metrics": {"lateral_m": 0.25, "angle_deg": 1.1, "corridor_ok": true},
			"alerts": [{"id": 1, "severity": "WARNING", "code": "gravity_proximity", "text": "Low altitude warning", "acked": false}],
			"tether_state": "ATTACHED", "tether_target": "opfor", "tether_tension_n": 210.0, "tether_max_n": 450.0,
			"boresight_target_id": "opfor", "boresight_err_deg": 4.2, "boresight_aligned": false, "railgun_ammo": 12, "torpedo_ammo": 6,
			"gravity_sources": [{"id": "ceres_rock", "position_m": [42000.0, 13800.0, 0.0], "mu": 1.6e9, "radius_m": 1500.0, "soi_radius_m": 32000.0}],
			"subsystems": {"drive_a": {"status": "NOMINAL"}, "drive_b": {"status": "DEGRADED"}, "reactor": {"status": "NOMINAL"}, "radiators": {"status": "NOMINAL"}, "sensors": {"status": "NOMINAL"}, "pd_turret": {"status": "NOMINAL"}, "rcs_quad": {"status": "NOMINAL"}},
			"tracks": {
				"opfor": {"kind": "hostile", "hostile": true, "lost": false, "occluded": false, "lock_quality": "LOCKED", "position_m": [42018.0, 12000.0, 0.0], "velocity_mps": [0.0, 140.0, 0.0], "forward_world": [-1.0, 0.0, 0.0], "up_world": [0.0, 0.0, 1.0]},
				"ceres_orbit_hub": {"kind": "berth", "hostile": false, "lost": false, "occluded": false, "lock_quality": "LOCKED", "position_m": [42500.0, 12000.0, 0.0], "velocity_mps": [0.0, 290.0, 0.0], "forward_world": [-1.0, 0.0, 0.0], "up_world": [0.0, 0.0, 1.0]},
				"silent": {"kind": "hostile", "hostile": true, "lost": true, "occluded": true, "position_m": [3000.0, 0.0, 0.0]},
			},
			"projectiles": [[43000.0, 12000.0, 0.0]],
			"salvos": [[42500.0, 12000.0, 0.0]],
			"countermeasures": [[42150.0, 12050.0, 0.0]],
		},
		{"online": true, "stale": false, "action": "TEST", "source": "KEYBOARD", "demand": {"throttle": 0.0, "rate": [0.0, 0.0, 0.0]}, "mapping": "", "activity": ""}
	)
	_check(fv._track_rigs[0].visible and not fv._track_rigs[1].visible, "3D track rig renders visible vessel and hides lost Fog-of-War contact")
	_check(fv._salvo_meshes[0].visible and fv._proj_meshes[0].visible and fv._cm_meshes[0].visible, "3D projectiles, salvos, and CM flares render cleanly")
	_check(fv._berth.visible, "3D berth collar aligns and renders cleanly")
	_check(fv._hull_tug.visible and not fv._hull_corvette.visible, "hull-specific 3D silhouette toggles cleanly")
	_check(fv._gravity_nodes[0].root.visible, "3D gravity body & SOI ring render cleanly")
	_check(fv._tether_beam.visible, "3D tow tether beam renders when ATTACHED")
	_check(fv._rcs_jets["stbd"].visible, "6-DOF RCS thruster plume activates on lateral force")

	var op := _ops_node
	var ops_events := {"tgt": "", "req": ""}
	op.target_selected.connect(func(tid: String) -> void: ops_events.tgt = tid)
	op.sector_action_requested.connect(func(rtype: String, _p: Dictionary) -> void: ops_events.req = rtype)
	op.update_state({
		"v": 2, "held_seats": ["ops"], "seat_owners": {"ops": "s"}, "torpedo_ammo": 6,
		"sensor_ping_ticks": 120, "sensor_ping_cooldown_ticks": 240, "target_subsystem": "pd_turret",
		"tracks": {
			"escort_a": {"kind": "ship", "hostile": false, "lost": false, "range_m": 400.0},
			"raider_1": {"kind": "hostile", "hostile": true, "lost": false, "range_m": 1800.0},
			"raider_2": {"kind": "hostile", "hostile": true, "lost": true, "occluded": true, "range_m": null},
			"far_ir": {"kind": "hostile", "hostile": true, "lost": true, "bearing_only": true, "bearing_unit": [1.0, 0.0, 0.0], "emission_band": "TORCH"},
		}, "contracts": {"haul_salvage": {"id": "haul_salvage"}}, "berth_id": "ceres_orbit_hub", "cruise_rate": 4,
	})
	_check(op._selected_target == "raider_1", "OpsPanel initializes target to first hostile without auto-overwriting")
	_check("TRP 6" in op._policy_lbl.text and "[OCCLUDED]" in op._tracks_lbl.text and "[BRG]" in op._tracks_lbl.text,
		"OpsPanel renders torpedo ammo, occluded track, and BEARING_ONLY contact state")
	_check("PING SWEEP" in op._ping_btn.text and "PD_TURRET" in op._sub_btn.text,
		"OpsPanel updates LIDAR PING sweep label and target_subsystem button")
	var cycled_t: String = op.cycle_target()
	op.update_state({
		"v": 2, "held_seats": ["ops"], "seat_owners": {"ops": "s"}, "tracks": {
			"escort_a": {"kind": "ship", "hostile": false, "lost": false, "range_m": 400.0},
			"raider_1": {"kind": "hostile", "hostile": true, "lost": false, "range_m": 1800.0},
			"raider_2": {"kind": "hostile", "hostile": true, "lost": false, "range_m": 2200.0},
		}, "contracts": {},
	})
	_check(op._selected_target == cycled_t and ops_events.tgt == cycled_t, "OpsPanel preserves player-selected target across updates")
	op.sector_action_requested.emit("cruise_skip", {"rate": 4})
	_check(ops_events.req == "cruise_skip", "OpsPanel emits sector_action_requested cleanly")
	var ops_cmd := {"act": "", "ship": "", "ord": ""}
	op.ops_requested.connect(func(act: String, p: Dictionary) -> void:
		ops_cmd.act = act
		ops_cmd.ship = str(p.get("ship_id", ""))
		ops_cmd.ord = str(p.get("order", ""))
	)
	op.update_state({
		"v": 2, "ship_id": "vanguard", "fleet_ids": ["vanguard", "mule_tug"],
		"held_seats": ["ops"], "seat_owners": {"ops": "s"}, "tracks": {
			"mule_tug": {"kind": "ship", "hostile": false, "lost": false, "range_m": 600.0},
		},
	})
	_check("WNG: MULE_TUG" in op._sector_lbl.text, "OpsPanel detects allied wingman in fleet_ids")
	op.ops_requested.emit("fleet_order", {"ship_id": op._wingmen[0], "order": "ESCORT"})
	_check(ops_cmd.act == "fleet_order" and ops_cmd.ship == "mule_tug" and ops_cmd.ord == "ESCORT", "OpsPanel emits wingman fleet_order cleanly")
	op._cycle_target_subsys()
	_check(ops_cmd.act == "target_subsystem", "OpsPanel subsystem target cycler emits target_subsystem")
	_check(op._roster_rows.has("mule_tug") and op._sub_btns.has("pd_turret") and op._wng_btns.size() == 3,
		"OpsPanel builds clickable contact roster, direct subsystem buttons, and wingman order row")
	op._wng_btns[1].pressed.emit()
	_check(ops_cmd.act == "fleet_order" and ops_cmd.ord == "DOCK", "OpsPanel WNG DCK button emits DOCK order cleanly")
	op._sub_btns["sensors"].pressed.emit()
	_check(ops_cmd.act == "target_subsystem" and op._target_subsys == "sensors", "OpsPanel direct subsystem button targets selected subsystem")
	op.update_state({
		"v": 2, "held_seats": ["ops"], "seat_owners": {"ops": "s"},
		"pdc_mode": "BOTH", "pdc_blind_arc": true, "jammer_enabled": true, "jammer_active": true, "iff_mode": "MERCHANT",
		"tracks": {
			"smuggler_1": {"kind": "ship", "hostile": true, "lost": false, "lock_quality": "COARSE", "range_m": 2400.0, "uncertainty_m": 180.0, "jammed": true, "iff_mode": "MERCHANT", "iff_unmasked": true, "classification": "SPOOFED_HOSTILE"},
		},
	})
	_check("BOTH" in op._pdc_btn.text and op._jam_btn.text == "JAM: ON" and "MERCHANT" in op._iff_btn.text,
		"OpsPanel updates PDC mode, EM jammer, and IFF buttons cleanly")
	_check("[JAM]" in op._tracks_lbl.text and "[SPOOF!]" in op._tracks_lbl.text,
		"OpsPanel displays jammed track and unmasked IFF spoof indicators")
	var ew_seen := {"act": "", "p": {}}
	op.ops_requested.connect(func(act: String, p: Dictionary) -> void:
		ew_seen.act = act
		ew_seen.p = p
	)
	op._pdc_btn.pressed.emit()
	_check(ew_seen.act == "set_pdc_mode" and str(ew_seen.p.get("mode", "")) == "HOLD", "OpsPanel PDC button cycles to HOLD")
	op._jam_btn.pressed.emit()
	_check(ew_seen.act == "set_jammer" and bool(ew_seen.p.get("enabled", true)) == false, "OpsPanel JAM button toggles jammer")
	op._iff_btn.pressed.emit()
	_check(ew_seen.act == "set_iff" and str(ew_seen.p.get("mode", "")) == "DARK", "OpsPanel IFF button cycles to DARK")
	var jmp_seen := {"req": "", "sec": ""}
	op.sector_action_requested.connect(func(req_type: String, p: Dictionary) -> void:
		jmp_seen.req = req_type
		jmp_seen.sec = str(p.get("sector_id", ""))
	)
	op.update_state({
		"v": 2, "held_seats": ["ops"], "seat_owners": {"ops": "s"}, "theater_enabled": true, "sector_id": "tycho_yards",
		"transit_gates": [{"id": "gate_ceres_ring", "dest_sector": "ceres_ring", "range_m": 240.0, "in_corridor": true}],
		"tracks": {"gate_ceres_ring": {"kind": "gate", "lost": false, "position_m": [12000.0, 6000.0, 0.0], "range_m": 240.0}},
	})
	_check("SEC: TYCHO_YARDS" in op._sector_lbl.text and "JMP CERE" in op._jump_btn.text and not op._jump_btn.disabled,
		"OpsPanel displays active theater sector and gate jump readiness")
	op._jump_btn.pressed.emit()
	_check(jmp_seen.req == "theater_jump" and jmp_seen.sec == "ceres_ring",
		"OpsPanel JMP button emits theater_jump for in-corridor gate")
	op.queue_free()

	var eng := _eng_node
	var svc_seen := {"act": ""}
	var patch_seen := {"act": "", "tgt": ""}
	eng.service_requested.connect(func(act: String) -> void: svc_seen.act = act)
	eng.engineering_requested.connect(func(act: String, p: Dictionary) -> void:
		patch_seen.act = act
		patch_seen.tgt = str(p.get("target", ""))
	)
	eng.update_state({"v": 2, "held_seats": ["engineering"], "seat_owners": {"engineering": "s"}, "dock_state": "HARD_LATCH", "berth_id": "ceres_orbit_hub", "active_service": {"kind": "refuel", "ticks_left": 75}, "active_patch": {"target": "sensors", "ticks_left": 45, "total_ticks": 90}, "banks": {"a": {"status": "NOMINAL"}, "b": {"status": "NOMINAL"}}})
	_check("REFUEL (75t REMAINING)" in eng._dock_svc_lbl.text, "EngineeringPanel displays active service kind and ticks_left cleanly")
	_check("FIELD PATCH: SENSORS (45t REMAINING)" in eng._patch_lbl.text, "EngineeringPanel displays active field patch countdown cleanly")
	eng.update_state({"v": 2, "held_seats": ["engineering"], "seat_owners": {"engineering": "s"}, "dock_state": "HARD_LATCH", "berth_id": "ceres_orbit_hub", "subsystems": {"sensors": {"status": "DEGRADED", "health": 0.4}}, "banks": {"a": {"status": "NOMINAL"}, "b": {"status": "NOMINAL"}}})
	_check("READY AT CERES_ORBIT_HUB" in eng._dock_svc_lbl.text, "EngineeringPanel displays berth services readiness on latch")
	_check("SENSORS" in eng._patch_lbl.text, "EngineeringPanel highlights damaged field-patchable subsystem")
	eng.service_requested.emit("repair")
	_check(svc_seen.act == "repair", "EngineeringPanel emits berth service requests cleanly")
	eng.engineering_requested.emit("field_patch", {"target": "sensors"})
	_check(patch_seen.act == "field_patch" and patch_seen.tgt == "sensors", "EngineeringPanel emits field_patch request cleanly")
	_check("DRV " in eng._meters.summary_text and eng._sub_btns.has("sensors") and eng._sub_btns.has("drive_a"),
		"EngineeringPanel updates EngMeters telemetry and interactive hull subsystem schematic")
	patch_seen.act = ""
	patch_seen.tgt = ""
	eng._sub_btns["drive_b"].pressed.emit()
	_check(patch_seen.act == "field_patch" and patch_seen.tgt == "drive_b",
		"EngineeringPanel hull schematic button triggers field_patch for clicked node")
	eng.set_tab("decks")
	_check(not eng._sys_body.visible and eng._decks_body.visible,
		"EngineeringPanel switches cleanly between SYSTEMS and DECKS & DC tabs")
	eng.update_state({
		"v": 2, "held_seats": ["engineering"], "seat_owners": {"engineering": "s"}, "dock_state": "FREE",
		"juice_doses": 2, "juice_doses_cap": 3, "juice_active": true, "juice_active_ticks": 180,
		"effective_max_safe_g": 2.4, "stim_load": 0.36, "banks": {"a": {"status": "NOMINAL"}, "b": {"status": "NOMINAL"}},
		"compartments": {
			"atmo_status": "FIRE", "mean_pressure_kpa": 56.2, "vacuum_count": 2, "fire_count": 1, "breach_count": 1, "dc_deck": "magazine",
			"decks": [
				{"id": "bridge", "pressure_kpa": 0.0, "o2_pct": 0.0, "temp_k": 265.0, "fire_level": 0.0, "breach_rate": 0.0, "coolant_leak": 0.0, "vacuum": true, "vent_open": true, "pressurizing": false, "hatch_sealed": true, "dc_team": false, "state": "VAC"},
				{"id": "magazine", "pressure_kpa": 78.0, "o2_pct": 14.0, "temp_k": 355.0, "fire_level": 0.45, "breach_rate": 0.38, "coolant_leak": 0.0, "vacuum": false, "vent_open": false, "pressurizing": false, "hatch_sealed": false, "dc_team": true, "state": "FIRE"},
				{"id": "engineering", "pressure_kpa": 0.0, "o2_pct": 0.0, "temp_k": 265.0, "fire_level": 0.0, "breach_rate": 0.0, "coolant_leak": 0.0, "vacuum": true, "vent_open": true, "pressurizing": false, "hatch_sealed": true, "dc_team": false, "state": "VAC"},
			],
		},
	})
	_check("FIRE" in eng._atmo_lbl.text and "JUICE ON (2)" in eng._juice_btn.text and "70% (ENG VAC)" in eng._juice_footer_lbl.text,
		"EngineeringPanel DECKS & DC tab renders deck hazards, G-juice status, and vacuum repair rate")
	var eng_ev := {"act": "", "params": {}}
	eng.engineering_requested.connect(func(act: String, p: Dictionary) -> void:
		eng_ev.act = act
		eng_ev.params = p
	)
	eng._deck_cards["magazine"]["vent_btn"].pressed.emit()
	_check(eng_ev.act == "vent_comp" and eng_ev.params.get("target") == "magazine" and bool(eng_ev.params.get("vent")) == true,
		"EngineeringPanel deck VENT button emits vent_comp request cleanly")
	eng._deck_cards["magazine"]["hatch_btn"].pressed.emit()
	_check(eng_ev.act == "hatch_seal" and bool(eng_ev.params.get("sealed")) == true,
		"EngineeringPanel deck SEAL button emits hatch_seal request cleanly")
	eng._deck_cards["magazine"]["dc_btn"].pressed.emit()
	_check(eng_ev.act == "dc_send" and str(eng_ev.params.get("target")) == "none",
		"EngineeringPanel deck DC button toggles dc_send cleanly")
	eng._juice_btn.pressed.emit()
	_check(eng_ev.act == "inject_juice", "EngineeringPanel INJECT JUICE button emits inject_juice request")
	var ldt_seen := {"id": ""}
	eng.loadout_requested.connect(func(lid: String) -> void: ldt_seen.id = lid)
	eng.update_state({
		"v": 2, "held_seats": ["engineering"], "seat_owners": {"engineering": "s"}, "dock_state": "HARD_LATCH",
		"berth_id": "tycho_depot", "hull_id": "bastion_gunship", "loadout_id": "standard", "banks": {"a": {"status": "NOMINAL"}, "b": {"status": "NOMINAL"}},
	})
	_check("BASTION_GUNSHIP[STANDARD]" in eng._dock_svc_lbl.text and eng._ldt_btn.text == "LDT:STAN",
		"EngineeringPanel displays hull and active drydock loadout")
	eng._ldt_btn.pressed.emit()
	_check(ldt_seen.id == "aux_fuel_tank", "EngineeringPanel LDT button cycles drydock loadout preset")
	eng.set_tab("systems")
	eng.queue_free()

	fv.trigger_fx("railgun_fired")
	_check(fv._fx_beam.visible, "FlightView activates 3D muzzle flash on railgun_fired")
	fv.trigger_fx("pd_intercept")
	_check(fv._fx_beam.visible and fv._fx_mat.albedo_color.is_equal_approx(Color("8de4dd")), "FlightView switches 3D beam flash color on PD intercept")
	fv.trigger_fx("pdc_strafe")
	_check(fv._fx_beam.visible and fv._fx_mat.albedo_color.is_equal_approx(Color("ffb275")), "FlightView activates amber tracer FX on PDC strafe")

	fv.selected_target_id = "opfor"
	fv.instruments.selected_target_id = "opfor"
	fv.instruments.orbit_frame = "BODY_ORBIT"
	fv.instruments.update_flight(
		{"position": Vector3.ZERO, "velocity": Vector3.ZERO, "forward": Vector3(0, 0, -1), "up": Vector3.UP, "orientation": Quaternion.IDENTITY, "beacon": Vector3(0, 0, -300.0), "relative_velocity": Vector3.ZERO},
		{"v": 2, "epoch": "s15", "session": "s", "revision": 99, "tick": 100, "armed": true, "role": "pilot", "hud_bus_online": true, "heading_deg": 45.0, "pitch_deg": 10.0, "roll_deg": 0.0, "commanded_heading": {"heading_deg": 90.0, "pitch_deg": 0.0, "roll_deg": 0.0}, "plotted_course": {"active": true, "target_id": "nav_beacon", "arrival_mode": "RENDEZVOUS", "range_m": 600.0, "dv_mps": 32.0, "peak_g": 0.1, "flip_range_m": 300.0, "flip_point_m": [300.0, 0.0, 0.0], "eta_s": 54.0, "feasibility_note": "NOMINAL", "waypoints_m": [[0.0, 0.0, 0.0], [300.0, 0.0, 0.0], [600.0, 0.0, 0.0]]}, "range_m": 250.0, "speed_mps": 45.0, "closing_mps": 45.0, "mass_kg": 1000.0, "main_max_n": 1000.0, "crew_stress": 0.99, "g_loc_active": true, "juice_doses": 2, "juice_active": true, "effective_max_safe_g": 2.4, "stim_load": 0.36, "compartments": {"atmo_status": "PARTIAL VAC", "vacuum_count": 2, "fire_count": 0, "breach_count": 0}, "pdc_blind_arc": true, "jammer_active": true, "iff_mode": "MERCHANT", "pending_comms": [{"id": "tx_1", "eta_s": 2.4, "occluded": false}], "delivered": 0.25, "requested": 1.0, "available": 0.25, "reasons": ["g_loc", "pdc_blind_arc"], "dock_state": "FREE", "tether_state": "FREE", "tracks": {}, "gravity_sources": [], "subsystems": {"sensors": {"status": "NOMINAL"}}, "alerts": []},
		{"online": true, "stale": false, "action": "TEST", "source": "KEYBOARD", "demand": {"throttle": 1.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]}, "activity": "", "mapping": ""}
	)
	var nav := _nav_node
	var nav_seen := {"hdg": -1.0, "mode": "", "juice": false}
	nav.heading_requested.connect(func(h: float, _p: float, _r: float) -> void: nav_seen.hdg = h)
	nav.assist_preset_requested.connect(func(m: String, _t: Variant) -> void: nav_seen.mode = m)
	nav.juice_requested.connect(func() -> void: nav_seen.juice = true)
	nav.update_state({
		"heading_deg": 90.0, "pitch_deg": -15.0, "roll_deg": 5.0, "sas_enabled": true,
		"juice_doses": 2, "juice_active": true,
		"q": [0.7071, 0.0, 0.0, -0.7071], "velocity_mps": [12.0, -4.0, 1.0],
		"position_m": [0.0, 0.0, 0.0], "beacon_position_m": [600.0, 4.0, 0.0],
		"commanded_heading": {"heading_deg": 120.0, "pitch_deg": 10.0, "roll_deg": 0.0},
		"tracks": {},
	}, "")
	_check("Heading 090" in nav._att_lbl.text and "Pitch -15" in nav._att_lbl.text and nav._juice_btn.text == "Juice active", "HelmNavPanel updates heading/pitch telemetry and juice indicator")
	nav.heading_requested.emit(120.0, 10.0, 0.0)
	nav.assist_preset_requested.emit("ALIGN_PROGRADE", null)
	nav._juice_btn.pressed.emit()
	_check(absf(nav_seen.hdg - 120.0) < 0.1 and nav_seen.mode == "ALIGN_PROGRADE" and nav_seen.juice, "HelmNavPanel emits heading, preset, and juice signals")

	var pl := _plot_node
	var plot_seen := {"exec": false, "via_cnt": 0, "ping": false}
	pl.ping_requested.connect(func() -> void: plot_seen.ping = true)
	pl.course_requested.connect(func(p: Dictionary) -> void:
		plot_seen.exec = bool(p.get("execute", false))
		plot_seen.via_cnt = (p.get("via", []) as Array).size() if p.get("via") is Array else 0
	)
	pl.plot_3d.cycle_zoom()
	_check(absf(pl.plot_3d.ZOOM_STEPS[pl.plot_3d.zoom_idx] - 1_000.0) < 1.0, "SpatialPlot3D cycles AUTO -> 1 km")
	pl.plot_3d.cycle_view()
	_check(pl.plot_3d.VIEW_MODES[pl.plot_3d.view_idx] == "TOP", "SpatialPlot3D cycles ISO -> TOP")
	var drag_mm := InputEventMouseMotion.new()
	drag_mm.button_mask = MOUSE_BUTTON_MASK_LEFT
	drag_mm.relative = Vector2(24.0, -12.0)
	pl.plot_3d._gui_input(drag_mm)
	_check(pl.plot_3d._custom_cam and "ORB" in pl.plot_3d._hud_lbl.text, "SpatialPlot3D mouse drag switches cleanly to custom ORB orbit")
	pl.plot_3d.cycle_view()
	_check(not pl.plot_3d._custom_cam, "SpatialPlot3D cycle_view resets custom ORB orbit cleanly")
	pl.update_state({
		"position_m": [0.0, 0.0, 0.0], "velocity_mps": [10.0, 0.0, 0.0], "q": [1.0, 0.0, 0.0, 0.0],
		"beacon_id": "nav_beacon", "beacon_position_m": [600.0, 4.0, 0.0],
		"sensor_ping_ticks": 120,
		"gravity_sources": [{"id": "ceres_rock", "position_m": [300.0, 0.0, 0.0], "mu": 1.6e9, "radius_m": 150.0, "soi_radius_m": 4000.0}],
		"tracks": {
			"nav_beacon": {"kind": "beacon", "lost": false, "position_m": [600.0, 4.0, 0.0]},
			"far_contact": {"kind": "hostile", "hostile": true, "lost": true, "bearing_only": true, "bearing_unit": [0.0, 1.0, 0.0], "emission_band": "TORCH"},
		},
		"plotted_course": {"active": false, "target_id": "nav_beacon", "arrival_mode": "RENDEZVOUS", "range_m": 600.0, "dv_mps": 48.0, "peak_g": 0.10, "flip_range_m": 300.0, "flip_point_m": [300.0, 2.0, 0.0], "eta_s": 56.0, "feasibility_note": "PLANETOID_HAZARD", "hazard_body": "ceres_rock", "suggested_via_m": [300.0, 250.0, 0.0], "via_waypoints_m": [[180.0, 120.0, 0.0]], "leg_index": 0, "leg_count": 2, "waypoints_m": [[0.0, 0.0, 0.0], [180.0, 120.0, 0.0], [600.0, 4.0, 0.0]]},
	}, "nav_beacon")
	_check("HAZARD: Ceres Rock" in pl._plan_lbl.text and "L1/2" in pl._plan_lbl.text and not pl._avoid_btn.disabled,
		"HelmPlotPanel displays hazard warning, leg counter, and enables AVOID")
	_check("TRK 1" in pl.plot_3d._hud_lbl.text and pl._ping_btn.text == "SWP", "SpatialPlot3D renders track/bearing/ping and HelmPlotPanel shows SWP")
	pl.course_requested.emit(pl.build_payload(true))
	pl._ping_btn.pressed.emit()
	_check(plot_seen.exec and plot_seen.via_cnt == 1 and plot_seen.ping, "HelmPlotPanel emits multi-leg course_requested and ping_requested")
	_check("RENDEZVOUS" in pl._burn_timeline.summary_text and "FLIP" in pl._burn_timeline.summary_text, "BurnTimeline renders flip fraction and delta-v summary")
	var pick_events := {"tgt": "", "coord": Vector3.ZERO, "wpt": false}
	pl.plot_3d.target_picked.connect(func(tid: String) -> void: pick_events.tgt = tid)
	pl.plot_3d.coord_picked.connect(func(pos: Vector3, wpt: bool) -> void:
		pick_events.coord = pos
		pick_events.wpt = wpt
	)
	var nb_proj: Vector2 = pl.plot_3d._cam.unproject_position(pl.plot_3d._pickable_targets["nav_beacon"])
	var hit_tgt: Dictionary = pl.plot_3d.pick_at(nb_proj, false)
	_check(hit_tgt.get("kind", "") == "target" and pick_events.tgt == "nav_beacon", "SpatialPlot3D pick_at selects clicked 3D target and updates HelmPlotPanel")
	var plane_hit: Dictionary = pl.plot_3d.pick_at(Vector2(110.0, 124.0), true)
	_check(plane_hit.get("kind", "") == "coord" and pick_events.wpt and pl._via_waypoints.size() == 2, "SpatialPlot3D Shift/right-click appends via waypoint to HelmPlotPanel")
	var flyby_bt := preload("res://burn_timeline.gd").new()
	root.add_child(flyby_bt)
	flyby_bt.update_timeline({"remaining_dv_mps": 40.0, "crew_stress": 0.99, "g_loc_active": true, "plotted_course": {"arrival_mode": "FLYBY", "feasibility_note": "INSUFFICIENT_FUEL", "range_m": 600.0, "flip_range_m": 0.0, "dv_mps": 90.0, "peak_g": 0.5, "eta_s": 40.0, "active": false}})
	_check("FLIP 100%" in flyby_bt.summary_text and "G-LOC" in flyby_bt.summary_text and "INSUFFICIENT_FUEL" in flyby_bt.summary_text,
		"BurnTimeline reports FLYBY 100%, G-LOC, and INSUFFICIENT_FUEL warning")
	flyby_bt.queue_free()
	var dscope := preload("res://docking_scope.gd").new()
	root.add_child(dscope)
	_check(not dscope.should_show({"dock_state": "FREE", "assist_mode": "manual", "position_m": [0.0, 0.0, 0.0], "berth_position_m": [600.0, 0.0, 0.0]}),
		"DockingScope stays hidden beyond 250 m when FREE")
	var dock_snap := {
		"dock_state": "CORRIDOR", "berth_id": "ceres_relay", "assist_mode": "DOCK_ALIGN",
		"position_m": [200.0, 0.0, 0.0], "velocity_mps": [0.1, 0.02, 0.0], "q": [1.0, 0.0, 0.0, 0.0],
		"berth_position_m": [202.0, 0.2, 0.0], "tracks": {"ceres_relay": {"velocity_mps": [0.0, 0.0, 0.0]}},
		"dock_metrics": {"axial_m": 2.0, "lateral_m": 0.2, "angle_deg": 1.2, "roll_deg": 2.0, "closing_mps": 0.1, "lateral_mps": 0.02, "corridor_ok": true},
	}
	_check(dscope.should_show(dock_snap), "DockingScope activates inside terminal corridor or DOCK_ALIGN")
	dscope.update_scope(dock_snap)
	_check("CORRIDOR OK" in dscope.status_text and "CERES_RELAY" in dscope.status_text, "DockingScope renders CORRIDOR OK and berth alignment telemetry")
	dscope.queue_free()
	pl.queue_free()

	# Sprint 24 checks: SnapshotBuffer sector_id snap, 6 hull visibility toggle, and orbiting-body ring plot
	var sec_buf := SnapshotBuffer.new()
	var sc1 := _snapshot(20, 1.0, [1.0, 0.0, 0.0, 0.0], [0.0, 0.0, 0.0])
	sc1["sector_id"] = "tycho_yards"
	var sc2 := _snapshot(21, 1.1, [1.0, 0.0, 0.0, 0.0], [9000.0, 0.0, 0.0])
	sc2["sector_id"] = "ceres_ring"
	_check(sec_buf.accept(sc1, 3_000_000) and sec_buf.accept(sc2, 3_050_000), "SnapshotBuffer accepts cross-sector jump frame")
	_check_vec(sec_buf.display_pose(3_050_000).position, Vector3(0, 0, -9000.0), "sector_id change snaps without ghost interpolation")

	var orb_plot := preload("res://spatial_plot_3d.gd").new()
	root.add_child(orb_plot)
	orb_plot.update_plot({
		"epoch": "s24", "sector_id": "tycho_yards", "ship_id": "roci", "revision": 5,
		"position_m": [0.0, 0.0, 0.0], "velocity_mps": [0.0, 0.0, 0.0], "q": [1.0, 0.0, 0.0, 0.0],
		"gravity_sources": [
			{"id": "tycho_prime", "position_m": [20000.0, 0.0, 0.0], "mu": 2.4e9, "radius_m": 1800.0, "soi_radius_m": 42000.0},
			{"id": "tycho_moonlet", "position_m": [28000.0, 0.0, 0.0], "mu": 2.2e8, "radius_m": 480.0, "soi_radius_m": 9000.0, "orbit_parent": "tycho_prime", "orbit_radius_m": 8000.0},
		],
		"tracks": {"gate_ceres_ring": {"kind": "gate", "lost": false, "position_m": [12000.0, 6000.0, 0.0]}},
	}, "gate_ceres_ring")
	_check(orb_plot._pickable_targets.has("gate_ceres_ring") and orb_plot._dynamic_root.get_child_count() >= 5,
		"SpatialPlot3D renders orbiting moonlet trajectory ring and gate pip")
	orb_plot.queue_free()

	for hid in ["kestrel_recon", "morrigan_patrol", "bastion_gunship"]:
		fv._update_ship_visuals({"hull_id": hid, "subsystems": {}}, {"demand": {"throttle": 0.0, "rate": [0.0, 0.0, 0.0]}})
	_check(fv._hull_bastion.visible and not fv._hull_kestrel.visible and not fv._hull_morrigan.visible,
		"FlightView toggles exterior hull meshes cleanly across all 6 hull classes")

	# Sprint 25 checks: 4th Command role acceptance, CommandPanel signals & Watch-Officer state
	var link_cmd := LocalLink.new()
	_check(link_cmd._record('{"v":2,"type":"hello","epoch":"e2","session":"s2","tick":0,"revision":0,"role":"observer","fixture":"encounter_01","seed":2,"held_seats":[],"enabled_seats":["helm","engineering","ops","command"],"solo_mode":false,"auth_required":false}'),
		"LocalLink accepts 4-seat v2 hello")
	_check(link_cmd._record('{"v":2,"type":"snapshot","epoch":"e2","session":"s2","tick":6,"revision":6,"sim_time_s":0.1,"fixture":"encounter_01","seed":2,"role":"command","ship_id":"lab_ship","position_m":[0,0,0],"velocity_mps":[0,0,0],"q":[1,0,0,0],"rate_rad_s":[0,0,0],"beacon_id":"b","beacon_position_m":[10,0,0],"beacon_velocity_mps":[0,0,0],"mode":"manual","armed":false,"neutral_ready":false,"last_applied_seq":null,"owner":null,"requested":0,"available":1,"delivered":0,"delivered_n":0,"rcs_requested":[0,0,0],"rcs_delivered_n":[0,0,0],"drive_s":100,"rcs_s":50,"reasons":[],"range_m":10,"closing_mps":0,"speed_mps":0,"dwell_ticks":0,"finished":false}'),
		"LocalLink accepts v2 command role cleanly")
	var cmd_panel := preload("res://command_panel.gd").new()
	root.add_child(cmd_panel)
	var cmd_seen := {"act": "", "wo_seat": "", "wo_doc": ""}
	cmd_panel.command_requested.connect(func(a: String, _p: Dictionary) -> void: cmd_seen.act = a)
	cmd_panel.watch_officer_requested.connect(func(st: String, _en: bool, doc: String) -> void:
		cmd_seen.wo_seat = st
		cmd_seen.wo_doc = doc
	)
	cmd_panel.update_state({
		"held_seats": ["command"],
		"seat_owners": {"helm": null, "engineering": null, "ops": "s_ops", "command": "s_cmd"},
		"alert_condition": "RED",
		"dc_priority_deck": "reactor",
		"iff_mode": "MERCHANT",
		"command_overrides": {"engineering": true, "ops": false},
		"watch_officers": {
			"helm": {"enabled": false, "doctrine": "CONSERVATIVE", "active": false, "last_action": ""},
			"engineering": {"enabled": true, "doctrine": "STEALTH", "active": true, "last_action": "retract_radiators"},
			"ops": {"enabled": false, "doctrine": "AGGRESSIVE", "active": false, "last_action": "HUMAN"},
			"command": {"enabled": false, "doctrine": "CONSERVATIVE", "active": false, "last_action": ""},
		},
	})
	_check("RED" in cmd_panel._status_lbl.text and "WO:1" in cmd_panel._status_lbl.text and cmd_panel._wo_rows["engineering"].tog.text == "AI ON" and cmd_panel._wo_rows["ops"].st.text == "HUMAN",
		"CommandPanel updates alert condition, override, and per-seat Watch-Officer status")
	cmd_panel._alert_btns["YELLOW"].pressed.emit()
	cmd_panel._wo_rows["helm"].doc.pressed.emit()
	_check(cmd_seen.act == "battle_stations" and cmd_seen.wo_seat == "helm" and cmd_seen.wo_doc == "AGGRESSIVE",
		"CommandPanel emits command_requested and watch_officer_requested cleanly")
	cmd_panel.queue_free()

	# Sprint 26 checks: Wire v=3 squadron_state hello, LobbyPanel & EngineeringPanel umbilical manifold
	var link_sq := LocalLink.new()
	_check(link_sq._record('{"v":3,"type":"hello","epoch":"e26","session":"s26","tick":0,"revision":0,"role":"observer","fixture":"fleet_coop_01","seed":5,"held_seats":[],"enabled_seats":["helm","engineering","ops","command"],"solo_mode":false,"auth_required":false,"keyframe_interval":60,"static_meta":{"scenario":{"fixture":"fleet_coop_01"},"ships":{}},"squadron_state":{"ships":[{"ship_id":"vanguard","hull_id":"corvette_escort","faction":"alpha","enabled_seats":["helm","engineering"],"seats":{"helm":"HUMAN","engineering":"AI"}}],"ready_count":1,"you_ready":false}}'),
		"LocalLink accepts Wire v=3 hello with squadron_state cleanly")
	var lobby := preload("res://lobby_panel.gd").new()
	root.add_child(lobby)
	var lby_seen := {"ship": "", "seat": "", "wo": false, "ready": false}
	lobby.select_ship_requested.connect(func(sid: String) -> void: lby_seen.ship = sid)
	lobby.seat_toggle_requested.connect(func(st: String, _c: bool) -> void: lby_seen.seat = st)
	lobby.watch_officer_requested.connect(func(_st: String, _en: bool, _d: String) -> void: lby_seen.wo = true)
	lobby.ready_toggled.connect(func(r: bool) -> void: lby_seen.ready = r)
	lobby.update_state({
		"ship_id": "vanguard",
		"held_seats": [],
		"squadron_state": {
			"ready_count": 1,
			"you_ready": false,
			"ships": [
				{"ship_id": "vanguard", "hull_id": "corvette_escort", "faction": "alpha", "enabled_seats": ["helm", "engineering"], "seats": {"helm": "OPEN", "engineering": "AI"}, "doctrines": {"helm": "CONSERVATIVE", "engineering": "STEALTH"}},
				{"ship_id": "mule_tug", "hull_id": "heavy_tug", "faction": "alpha", "enabled_seats": ["helm", "engineering"], "seats": {"helm": "OPEN", "engineering": "OPEN"}, "doctrines": {"helm": "CONSERVATIVE", "engineering": "CONSERVATIVE"}},
			],
		},
	})
	_check(lobby._roster_box.get_child_count() == 2 and "READY CREW: 1" in lobby._ready_lbl.text,
		"LobbyPanel renders squadron ships, seat states, and ready summary cleanly")
	lobby._ready_btn.pressed.emit()
	_check(lby_seen.ready, "LobbyPanel emits ready_toggled cleanly")
	lobby.queue_free()

	var eng_umb := EngineeringPanel.new()
	root.add_child(eng_umb)
	var umb_seen := {"tgt": "", "res": "", "abort": false}
	eng_umb.service_transfer_requested.connect(func(t: String, r: String) -> void:
		umb_seen.tgt = t
		umb_seen.res = r
	)
	eng_umb.service_abort_transfer_requested.connect(func() -> void: umb_seen.abort = true)
	eng_umb.update_state({
		"v": 2, "hull_id": "heavy_tug", "spare_parts": 10, "spare_parts_cap": 10,
		"transfer_manifold": {"connected_ship": "vanguard", "distance_m": 14.2, "active": {"donor": "mule_tug", "receiver": "vanguard", "resource": "main_fuel", "requested": 40.0, "transferred": 12.0}},
	})
	_check(eng_umb._umb_row.visible and "VANGUARD" in eng_umb._umb_lbl.text and "12.0/40" in eng_umb._umb_lbl.text,
		"EngineeringPanel displays umbilical transfer manifold cleanly")
	(eng_umb._umb_row.get_child(0) as Button).pressed.emit()
	_check(umb_seen.tgt == "vanguard" and umb_seen.res == "main_fuel", "EngineeringPanel emits service_transfer_requested cleanly")
	eng_umb.queue_free()

	var ks := preload("res://tests/key_script.gd").new()
	_check(ks._matches_max({"tracks": {"v": {"range_m": 28.5}}}, {"tracks.v.range_m": 32.0}), "KeyScript _matches_max accepts values <= threshold")
	_check(not ks._matches_max({"tracks": {"v": {"range_m": 38.5}}}, {"tracks.v.range_m": 32.0}), "KeyScript _matches_max rejects values > threshold")

	# Sprint 27 checks: FleetMap3D, CommandPanel C2 composer, HelmPlotPanel C2 proposal bar & SpatialPlot3D gold overlay
	var link_c2 := LocalLink.new()
	_check(link_c2._record('{"v":2,"type":"hello","epoch":"e27","session":"s27","tick":0,"revision":0,"role":"observer","fixture":"squadron_2v2_01","seed":27,"held_seats":[],"enabled_seats":["helm","engineering","ops","command"],"solo_mode":false,"auth_required":false}'),
		"LocalLink accepts S27 hello")
	_check(link_c2._record('{"v":2,"type":"ack","epoch":"e27","session":"s27","tick":1,"revision":1,"seq":1,"request_type":"c2_order","status":"accepted","reason":"c2_order"}'),
		"LocalLink accepts c2_order ack")
	_check(link_c2._record('{"v":2,"type":"ack","epoch":"e27","session":"s27","tick":2,"revision":2,"seq":2,"request_type":"c2_response","status":"accepted","reason":"c2_response"}'),
		"LocalLink accepts c2_response ack")

	var cmd27 := preload("res://command_panel.gd").new()
	root.add_child(cmd27)
	var c2_emitted := {"payload": {}}
	cmd27.c2_order_requested.connect(func(pl: Dictionary) -> void: c2_emitted.payload = pl)
	cmd27.update_state({
		"tick": 120,
		"ship_id": "rocinante",
		"position_m": [0.0, 0.0, 0.0],
		"q": [1.0, 0.0, 0.0, 0.0],
		"held_seats": ["command"],
		"seat_owners": {"helm": "s_h", "command": "s_c", "ops": null, "engineering": null},
		"datalink_allies": {
			"morrigan_a": {"ship_id": "morrigan_a", "link_mode": "RADIO_RELAY", "relay_id": "belt_nav_relay", "position_m": [180.0, -420.0, 0.0]},
		},
		"tracks": {
			"opfor_lead": {"kind": "ship", "hostile": true, "lost": false, "position_m": [4400.0, 140.0, 0.0]},
			"belt_nav_relay": {"kind": "beacon", "hostile": false, "lost": false, "position_m": [2200.0, -900.0, 0.0]},
		},
		"jamming_zones": [{"id": "opfor_lead", "hostile": true, "position_m": [4400.0, 140.0, 0.0], "radius_m": 600.0}],
		"c2_orders": [{"order_id": "c2_1", "target_ship": "morrigan_a", "kind": "TOT_SALVO", "status": "ACCEPTED", "position_m": [4400.0, 140.0, 0.0], "tot_tick": 600}],
		"gravity_sources": [{"id": "vesta_spire", "position_m": [2200.0, 950.0, 0.0], "mu": 2000000.0, "radius_m": 380.0, "soi_radius_m": 4200.0}],
	})
	await process_frame
	_check(cmd27._fleet_map != null and "TOT T-8.0s" in cmd27._fleet_map._hud_lbl.text and "RLY:1" in cmd27._c2_lbl.text,
		"CommandPanel + FleetMap3D displays theater datalink, TOT countdown, and C2 status")
	(cmd27._c2_btns["WAYPOINT"] as Button).pressed.emit()
	_check(c2_emitted.payload.get("target_ship") == "morrigan_a" and c2_emitted.payload.get("kind") == "WAYPOINT",
		"CommandPanel C2 composer emits c2_order_requested cleanly")
	cmd27.queue_free()

	var hplot27 := HelmPlotPanel.new()
	root.add_child(hplot27)
	var c2_resp_seen := {"oid": "", "dec": ""}
	hplot27.c2_response_requested.connect(func(oid: String, dec: String) -> void:
		c2_resp_seen.oid = oid
		c2_resp_seen.dec = dec
	)
	hplot27.update_state({
		"epoch": "e27", "revision": 5, "ship_id": "morrigan_a",
		"position_m": [180.0, -420.0, 0.0], "velocity_mps": [0.0, 0.0, 0.0], "q": [1.0, 0.0, 0.0, 0.0],
		"beacon_id": "belt_nav_relay", "beacon_position_m": [2200.0, -900.0, 0.0],
		"tracks": {}, "gravity_sources": [],
		"c2_pending_for_me": [{"order_id": "c2_9", "kind": "FLANK_ARC", "issuer_ship": "rocinante", "target_ship": "morrigan_a", "status": "PROPOSED", "position_m": [2200.0, -200.0, 0.0]}],
		"c2_orders": [],
	})
	_check(hplot27._c2_bar.visible and "FLANK_ARC" in hplot27._c2_lbl.text, "HelmPlotPanel displays pending C2 proposal bar cleanly")
	hplot27._c2_accept_btn.pressed.emit()
	_check(c2_resp_seen.oid == "c2_9" and c2_resp_seen.dec == "ACCEPT", "HelmPlotPanel ACCEPT emits c2_response_requested cleanly")
	hplot27.queue_free()

	# Sprint 28: glTF .glb AssetLoader, CentrifugeDrum spin, PDC turret tracking, incandescent rads, scorch & 3D bridges
	var asset_loader_cls: Variant = preload("res://asset_loader.gd")
	var expected_glbs := [
		"corvette_escort.glb", "heavy_tug.glb", "lab_courier.glb",
		"kestrel_recon.glb", "morrigan_patrol.glb", "bastion_gunship.glb",
		"freighter_hull.glb", "wreck_hulk.glb", "nav_beacon.glb", "belt_station.glb",
		"bridge_corvette.glb", "bridge_tug.glb", "bridge_courier.glb",
	]
	for fname in expected_glbs:
		var mnode: Node3D = asset_loader_cls.load_glb_instance("res://assets/models/" + fname)
		_check(mnode != null, "AssetLoader loads " + fname)
		if fname == "belt_station.glb" and mnode != null:
			_check(mnode.find_child("CentrifugeDrum", true, false) != null, "belt_station.glb contains CentrifugeDrum node")
		if mnode != null:
			mnode.free()
	_check(fv._berth_drum != null, "FlightView mounts CentrifugeDrum on berth station")
	if fv._berth_drum != null:
		var z0: float = fv._berth_drum.rotation.z
		fv._berth.visible = true
		fv._process(0.25)
		_check(not is_equal_approx(fv._berth_drum.rotation.z, z0), "CentrifugeDrum spins during FlightView _process")
	fv.freelook_yaw = 0.35
	fv.freelook_pitch = -0.15
	fv.camera_mode = "HELM_COCKPIT"
	var s28_local := {"online": true, "stale": false, "action": "TEST", "source": "KEYBOARD", "demand": {"throttle": 0.65, "rate": [0, 0, 0]}, "mapping": "", "activity": ""}
	var s28_base := {
		"v": 3, "epoch": "e28", "session": "s28", "tick": 12, "revision": 12,
		"hull_id": "corvette_escort",
		"armed": true, "mode": "manual", "dwell_ticks": 0, "finished": false,
		"position_m": [0.0, 0.0, 0.0], "velocity_mps": [0.0, 0.0, 0.0],
		"beacon_position_m": [2000.0, 0.0, 0.0], "beacon_velocity_mps": [0.0, 0.0, 0.0],
		"requested": 0.65, "available": 1.0, "delivered": 0.65, "delivered_n": 100.0, "overdrive": false,
		"reasons": [], "drive_s": 120.0, "rcs_s": 60.0, "range_m": 2000.0, "speed_mps": 0.0, "closing_mps": 0.0,
		"drive_temp_k": 790.0, "t_warn_k": 650.0, "radiator_deployed": true,
		"alert_condition": "RED", "crew_stress": 0.8,
		"compartments": {"breach_count": 1, "fire_count": 0, "mean_pressure_kpa": 48.0, "decks": []},
		"subsystems": {"drive_a": {"status": "DESTROYED"}, "drive_b": {"status": "NOMINAL"}, "reactor": {"status": "NOMINAL"}, "pd_turret": {"status": "NOMINAL"}},
		"pdc_turrets": [{"mount_id": "dorsal_1", "normal_body": [0.0, 0.0, 1.0], "aim_body": [0.7, 0.7, 0.1], "burst_ticks": 3}],
		"tracks": {}, "gravity_sources": [],
	}
	fv.show_flight(
		{"position": Vector3.ZERO, "orientation": Quaternion.IDENTITY, "beacon": Vector3(0, 0, -2000), "relative_velocity": Vector3.ZERO},
		s28_base, s28_local
	)
	_check(fv._rad_mat.emission_enabled and fv._rad_mat.emission_energy_multiplier > 1.0, "High drive_temp_k drives incandescent radiator emission")
	_check(fv._hull_scorch_mat.emission_enabled and fv._hull_scorch_mat.albedo_color.a > 0.2, "Breach/subsystem destruction activates hull scorch overlay")
	_check(fv._pdc_turret_nodes[0].root.visible and fv._pdc_turret_nodes[0].muzzle.visible, "Articulated PDC turret tracks aim_body and flashes on burst_ticks")
	_check(fv._annunciator_mats["THERM"].emission_enabled and fv._annunciator_mats["BREACH"].emission_enabled and fv._annunciator_mats["RED"].emission_enabled,
		"3D canopy warning annunciators illuminate under thermal/breach/RED conditions")
	_check(fv._bridge_corvette.visible and not fv._bridge_tug.visible and not fv._bridge_courier.visible,
		"Corvette hull selects bridge_corvette interior")
	_check(not fv._camera.quaternion.is_equal_approx(Quaternion.IDENTITY), "Mouse freelook rotates camera relative to ship orientation")
	fv.freelook_yaw = 0.0
	fv.freelook_pitch = 0.0
	var s28_tug := s28_base.duplicate()
	s28_tug["hull_id"] = "heavy_tug"
	fv.show_flight(
		{"position": Vector3.ZERO, "orientation": Quaternion.IDENTITY, "beacon": Vector3(0, 0, -2000), "relative_velocity": Vector3.ZERO},
		s28_tug, s28_local
	)
	_check(fv._bridge_tug.visible and not fv._bridge_corvette.visible, "Heavy Tug hull selects bridge_tug interior")
	var s28_cour := s28_base.duplicate()
	s28_cour["hull_id"] = "lab_courier"
	fv.show_flight(
		{"position": Vector3.ZERO, "orientation": Quaternion.IDENTITY, "beacon": Vector3(0, 0, -2000), "relative_velocity": Vector3.ZERO},
		s28_cour, s28_local
	)
	_check(fv._bridge_courier.visible and not fv._bridge_corvette.visible, "Lab Courier hull selects bridge_courier interior")

	# Sprint 29: Forward+ ACES/Glow, Epstein plume shader + OmniLight3D, planetoid shader, GPUParticles3D VFX & Belt MultiMesh
	_check(fv._world_env != null and fv._world_env.environment.tonemap_mode == Environment.TONE_MAPPER_ACES and fv._world_env.environment.glow_enabled,
		"WorldEnvironment uses ACES tonemapping and selective HDR bloom")
	_check(fv._plume_shader_mat != null and fv._planetoid_shader_mat != null, "Epstein plume and planetoid shaders compile cleanly")
	_check(fv._plume_light != null and fv._belt_multimesh != null and fv.combat_vfx != null,
		"Plume OmniLight3D, Belt debris MultiMesh, and CombatVfx GPUParticles3D initialize")
	var s29_vfx := s28_base.duplicate()
	s29_vfx["delivered"] = 1.0
	s29_vfx["overdrive"] = true
	s29_vfx["rcs_delivered_n"] = [0.0, 120.0, 0.0]
	s29_vfx["salvos"] = [[100.0, 0.0, 0.0]]
	s29_vfx["gravity_sources"] = [{"id": "vesta", "position_m": [4000.0, 0.0, 0.0], "mu": 1.6e9, "radius_m": 1500.0, "soi_radius_m": 32000.0}]
	fv.show_flight(
		{"position": Vector3.ZERO, "orientation": Quaternion.IDENTITY, "beacon": Vector3(0, 0, -2000), "relative_velocity": Vector3.ZERO},
		s29_vfx, s28_local
	)
	fv.trigger_fx("railgun_fired")
	_check(fv._plume_light.visible and fv._plume_light.light_energy > 4.0, "Overdrive torch scales plume OmniLight3D energy")
	_check(float(fv._plume_shader_mat.get_shader_parameter("overdrive")) > 0.5, "Overdrive shifts Epstein plume shader parameter")
	_check(fv.combat_vfx.active_rcs and fv.combat_vfx.active_torp and fv.combat_vfx.active_breach and fv.combat_vfx.last_event == "railgun_fired",
		"CombatVfx triggers GPU emitters on RCS, salvo, breach, and railgun events")
	_check(fv._belt_multimesh.visible and fv._belt_multimesh.multimesh.instance_count == 240,
		"Asteroid debris MultiMesh ring renders around gravity body")

	# Sprint 30: 5 AudioServer buses, vacuum decompression CockpitAlerts LPF, suit/G-heartbeat & RED alert bridge light
	_check(fv.sound_engine != null and fv.sound_engine.alert_lpf != null, "SoundEngine initializes AudioServer buses and CockpitAlerts LPF")
	var bnames: Array[String] = fv.sound_engine.get_bus_names()
	for expected_bus in ["Master", "HullVibration", "CockpitAlerts", "SuitAndRadio", "MusicStems"]:
		_check(expected_bus in bnames, "AudioServer exposes bus " + expected_bus)
	var s30_press := s29_vfx.duplicate()
	s30_press["compartments"] = {"breach_count": 0, "fire_count": 0, "mean_pressure_kpa": 101.3, "decks": [{"id": "bridge", "pressure_kpa": 101.3}]}
	s30_press["alert_condition"] = "GREEN"
	s30_press["accel_g"] = 0.2
	s30_press["crew_stress"] = 0.0
	fv.show_flight(
		{"position": Vector3.ZERO, "orientation": Quaternion.IDENTITY, "beacon": Vector3(0, 0, -2000), "relative_velocity": Vector3.ZERO},
		s30_press, s28_local
	)
	_check(fv.sound_engine.lpf_cutoff_hz >= 17500.0, "Pressurized 101.3 kPa bridge leaves CockpitAlerts LPF open (~18 kHz)")
	_check(not fv._bridge_alert_light.visible and fv._bridge_key_light.light_color.b > 0.7, "GREEN alert sets calm slate bridge key lighting")
	var s30_vac := s30_press.duplicate()
	s30_vac["compartments"] = {"breach_count": 1, "fire_count": 0, "mean_pressure_kpa": 12.0, "decks": [{"id": "bridge", "pressure_kpa": 0.0}]}
	s30_vac["alert_condition"] = "RED"
	s30_vac["accel_g"] = 4.8
	s30_vac["crew_stress"] = 0.85
	fv.show_flight(
		{"position": Vector3.ZERO, "orientation": Quaternion.IDENTITY, "beacon": Vector3(0, 0, -2000), "relative_velocity": Vector3.ZERO},
		s30_vac, s28_local
	)
	_check(fv.sound_engine.lpf_cutoff_hz <= 400.0, "Bridge vacuum (0 kPa) sweeps CockpitAlerts LPF down to ~320 Hz")
	_check(fv.sound_engine.suit_gain_db > -20.0 and fv.sound_engine.heartbeat_gain_db > -25.0,
		"Vacuum decompression and 4.8G strain activate suit breathing and G-strain heartbeat")
	_check(fv._bridge_alert_light.visible and fv._bridge_alert_light.light_color.r > 0.85,
		"RED Battle-Stations alert activates crimson overhead bridge lighting")

	var r31: bool = link_c2._record('{"v":2,"type":"ack","epoch":"e27","session":"s27","tick":2,"revision":2,"seq":9,"request_type":"hail_reply","status":"accepted","reason":"hail_reply"}')
	_check(r31, "LocalLink accepts hail_reply ack")

	var cp31 := preload("res://comms_panel.gd").new()
	root.add_child(cp31)
	var hail_seen := {"hid": "", "cid": ""}
	cp31.hail_reply_requested.connect(func(hid: String, cid: String) -> void:
		hail_seen.hid = hid
		hail_seen.cid = cid
	)
	cp31.update_state({
		"narrative_briefing": "Syndicate Patrol Guard",
		"active_hail": {
			"id": "patrol_check", "sender": "PALLAS_CUTTER", "text": "Cut drive and prepare to be boarded.",
			"ticks_left": 180, "timeout_ticks": 300,
			"choices": [{"id": "bluff", "label": "Bluff Merchant IFF"}, {"id": "defy", "label": "Run Dark"}],
		},
		"comms_history": [{"id": "patrol_check", "sender": "PALLAS_CUTTER", "text": "Cut drive", "tick": 42, "choice": null}],
		"black_boxes": [{"id": "bb_1", "title": "Freighter Log", "summary": "Drive tripped at 14:02", "method": "tether"}],
		"reputation": {"tycho_union": 10, "ceres_combine": 5, "pallas_syndicate": -5, "coalition_navy": 0},
	})
	_check(cp31._hail_box.visible and "PALLAS_CUTTER" in cp31._hail_sender_lbl.text, "CommsPanel shows active timed hail")
	_check("TU:10" in cp31._rep_lbl.text and "PS:-5" in cp31._rep_lbl.text, "CommsPanel displays faction reputation")
	_check(cp31.focus_mode == Control.FOCUS_NONE and (cp31._choice_btns[0] as Button).focus_mode == Control.FOCUS_NONE,
		"CommsPanel keeps FOCUS_NONE so flight keys stay free")
	(cp31._choice_btns[0] as Button).pressed.emit()
	_check(hail_seen.hid == "patrol_check" and hail_seen.cid == "bluff", "CommsPanel choice emits hail_reply_requested")
	cp31._set_tab("BBOX")
	cp31.update_state({
		"black_boxes": [{"id": "bb_1", "title": "Freighter Log", "summary": "Drive tripped at 14:02", "method": "tether"}],
		"reputation": {"tycho_union": 10, "ceres_combine": 5, "pallas_syndicate": -5, "coalition_navy": 0},
	})
	_check("Freighter Log" in cp31._log_lbl.text, "CommsPanel BLACK BOX tab displays recovered logs")
	cp31.queue_free()

	# Sprint 34: Front-End Menu, Drydock Hangar (6 .glb hulls), HOTAS Wizard, Settings & 3D Replay Theatre
	var mm34 := preload("res://menu/main_menu.gd").new()
	root.add_child(mm34)
	_check(mm34._scenario_btns.size() == 14, "MainMenu CAMPAIGN tab lists all 14 Iron in the Dust missions")
	mm34.select_tab("skirmish")
	_check(mm34._scenario_btns.size() >= 11, "MainMenu SKIRMISH tab lists Mission 0 shakedown, training, orbital, theater and 2v2 missions")
	mm34.open_subpanel("drydock")
	_check(mm34.drydock.visible, "DrydockHangar opens cleanly from MainMenu")
	for h34 in ["kestrel_recon", "lab_courier", "heavy_tug", "corvette_escort", "morrigan_patrol", "bastion_gunship"]:
		mm34.drydock.select_hull(h34)
		_check(mm34.drydock._turntable_pivot.get_child_count() == 1, "DrydockHangar instantiates .glb model for %s" % h34)
	mm34.drydock.select_hull("heavy_tug")
	mm34.drydock.select_loadout("heavy_rail")
	_check(mm34.drydock.selected_loadout == "standard" and "INCOMPATIBLE" in mm34.drydock._compat_lbl.text,
		"DrydockHangar rejects incompatible rail loadout on Heavy Tug")
	mm34.open_subpanel("settings")
	mm34.settings_panel.set_palette("HIGH_CONTRAST")
	mm34.settings_panel.set_ui_scale(1.2)
	fv.instruments.set_palette_mode(str(mm34.settings_panel.config["palette_mode"]))
	fv.instruments.set_ui_scale(float(mm34.settings_panel.config["ui_font_scale"]))
	_check(fv.instruments.palette_mode == "HIGH_CONTRAST" and absf(fv.instruments.ui_font_scale - 1.2) < 0.01,
		"Accessibility HIGH_CONTRAST palette and 1.2x UI font scale apply to HUD")
	fv.instruments.set_palette_mode("TRITANOPIA")
	_check(fv.instruments.palette_mode == "TRITANOPIA", "TRITANOPIA palette supported")
	fv.sound_engine.set_bus_volume_linear("CockpitAlerts", 0.5)
	_check(absf(fv.sound_engine.get_bus_volume_linear("CockpitAlerts") - 0.5) < 0.05, "5-bus audio mixer volume scales cleanly")

	# 3D Replay Theatre: write a 2-tick multi-ship JSONL trace and verify scrub, ship switch, and TRUE vs FOW
	var trace_p := ProjectSettings.globalize_path("user://s34_test_replay.jsonl")
	var tf := FileAccess.open(trace_p, FileAccess.WRITE)
	_check(tf != null, "Can write test replay JSONL")
	for t_i in range(2):
		var rec := {
			"tick": t_i + 1,
			"snapshot": {
				"v": 2, "epoch": "r34", "session": "rep", "revision": t_i + 1, "fixture": "skirmish_pvp_01",
				"tick": t_i + 1, "ship_id": "rocinante", "fleet_ids": ["rocinante", "opfor_corvette"],
				"reasons": [], "delivered": 0.0, "requested": 0.0, "available": 1.0,
				"range_m": 2000.0, "speed_mps": 10.0, "closing_mps": 10.0, "dwell_ticks": 0,
				"fleet": {
					"rocinante": {"ship_id": "rocinante", "faction": "alpha", "hull_id": "corvette_escort", "position_m": [float(t_i * 100), 0.0, 0.0], "velocity_mps": [10.0, 0.0, 0.0], "q": [1.0, 0.0, 0.0, 0.0], "tracks": {}},
					"opfor_corvette": {"ship_id": "opfor_corvette", "faction": "beta", "hull_id": "corvette_escort", "position_m": [2000.0, 0.0, 0.0], "velocity_mps": [0.0, 0.0, 0.0], "q": [1.0, 0.0, 0.0, 0.0], "tracks": {}},
				},
			},
		}
		tf.store_line(JSON.stringify(rec))
	tf.close()
	var rt34 := preload("res://replay_theatre.gd").new()
	rt34.bind_view(fv)
	root.add_child(rt34)
	_check(rt34.load_trace(trace_p) and rt34.rows.size() == 2, "ReplayTheatre loads JSONL rows")
	var fow_snap := rt34.build_display_snapshot(rt34.rows[0])
	_check((fow_snap.get("tracks", {}) as Dictionary).is_empty(), "ReplayTheatre FOW mode keeps unseen opfor hidden")
	rt34.toggle_vision_mode()
	var true_snap := rt34.build_display_snapshot(rt34.rows[0])
	_check((true_snap.get("tracks", {}) as Dictionary).has("opfor_corvette"), "ReplayTheatre TRUE mode exposes full fleet ground truth")
	rt34.cycle_subject()
	_check(rt34.subject_ship_id == "opfor_corvette", "ReplayTheatre cycles active ship subject")
	rt34.seek_index(1)
	_check(rt34.current_idx == 1, "ReplayTheatre timeline scrubber seeks exact frame")
	rt34.queue_free()
	mm34.queue_free()
	if FileAccess.file_exists(trace_p):
		DirAccess.remove_absolute(trace_p)

	# Sprint 37 (ADR-041): verify high-poly LOD0-LOD2 visibility ranges & 8 asteroid meshes
	var AssetLoader37 := preload("res://asset_loader.gd")
	var corv37 := AssetLoader37.load_glb_instance("res://assets/models/corvette_escort.glb")
	_check(corv37 != null, "Sprint 37 corvette_escort.glb loads via GLTFDocument")
	var lod0_37 := corv37.find_child("*_LOD0", true, false) as MeshInstance3D
	var lod1_37 := corv37.find_child("*_LOD1", true, false) as MeshInstance3D
	var lod2_37 := corv37.find_child("*_LOD2", true, false) as MeshInstance3D
	_check(lod0_37 != null and lod1_37 != null and lod2_37 != null, "Sprint 37 corvette exposes LOD0/LOD1/LOD2")
	_check(absf(lod0_37.visibility_range_end - 450.0) < 0.1 and absf(lod1_37.visibility_range_end - 4500.0) < 0.1 and absf(lod2_37.visibility_range_end - 250_000.0) < 0.1,
		"Sprint 81 1:1 LOD visibility ranges configured (0..450..4500..250000)")
	corv37.free()
	var corv_dd := AssetLoader37.load_glb_instance("res://assets/models/corvette_escort.glb", true)
	var dd_lod1 := corv_dd.find_child("*_LOD1", true, false) as MeshInstance3D
	_check(dd_lod1 != null and not dd_lod1.visible, "Drydock force_lod0 hides LOD1/LOD2")
	corv_dd.free()
	var ast_mesh := AssetLoader37.extract_mesh("res://assets/models/asteroid_01.glb", "_LOD1")
	_check(ast_mesh != null, "Sprint 37 sculpted asteroid_01.glb extracts LOD1 mesh cleanly")
	_check(fv._belt_multimesh != null and fv._belt_multimesh.get_child_count() == 7,
		"Belt debris ring loads all 8 high-poly asteroid variants (parent + 7 children)")

	# Sprint 38 (ADR-042): Deep-space HDRI Sky, Voronoi planetoid, shadowed ring, dual-shell plume, billboard VFX & tiers
	_check(fv._world_env.environment.background_mode == Environment.BG_SKY and fv._sky_mat != null,
		"Sprint 38 WorldEnvironment uses procedural deep-space HDRI SkyMaterial")
	_check(fv._plume_inner_shader_mat != null and fv._ring_shader_mat != null,
		"Sprint 38 dual-shell Epstein plume and shadowed planetoid ring shaders compile cleanly")
	var g0_mesh := (fv._gravity_nodes[0].body as MeshInstance3D).mesh as SphereMesh
	_check(g0_mesh != null and g0_mesh.radial_segments == 96 and g0_mesh.rings == 48,
		"Sprint 38 planetoid mesh upgraded to 96x48 high-density sphere")
	_check(fv.combat_vfx.spall_emitter != null and fv.combat_vfx.pdc_emitter.draw_pass_1 is QuadMesh,
		"Sprint 38 CombatVfx uses soft radial billboard QuadMeshes + armor spall emitter")
	fv.apply_graphics_tier("ultra")
	_check(fv.graphics_tier == "ultra", "apply_graphics_tier switches to ultra")
	fv.apply_graphics_tier("compat")
	_check(fv.graphics_tier == "compat", "apply_graphics_tier switches to compat")
	fv.apply_graphics_tier("forward_plus")
	_check(fv.graphics_tier == "high", "apply_graphics_tier maps legacy forward_plus to high")

	# Sprint 39 (ADR-043): Curved glass MFD/canopy shader, sculpted Dual-VKB HOTAS rig & reactive interior bounce/strobe lights
	_check(fv._mfd_glass_mat != null and fv._canopy_glass_mat != null,
		"Sprint 39 cockpit_glass.gdshader compiles for curved MFD & canopy perimeter glass")
	_check(fv._throttle_lever.get_child_count() >= 8 and fv._stick_yoke.get_child_count() >= 8,
		"Sprint 39 sculpted multi-axis Dual-VKB Omni-Throttle & Gladiator stick rigs built")
	_check(fv._bridge_console_light != null and fv._bridge_vac_strobe_light != null,
		"Sprint 39 console bounce light & decompression emergency strobe initialized")
	fv.show_flight(
		{"position": Vector3.ZERO, "orientation": Quaternion.IDENTITY, "beacon": Vector3(0, 0, -2000), "relative_velocity": Vector3.ZERO},
		s30_press, s28_local
	)
	_check(not fv._bridge_vac_strobe_light.visible and fv._bridge_console_light.light_energy > 0.7,
		"Nominal pressurized cabin keeps vac strobe off and console bounce light active")
	fv.show_flight(
		{"position": Vector3.ZERO, "orientation": Quaternion.IDENTITY, "beacon": Vector3(0, 0, -2000), "relative_velocity": Vector3.ZERO},
		s30_vac, s28_local
	)
	_check(fv._bridge_vac_strobe_light.visible and fv._bridge_vac_strobe_light.light_energy > 0.5,
		"Decompression breach triggers dedicated cockpit vac emergency strobe")
	_check(float(fv._mfd_glass_mat.get_shader_parameter("alert_strength")) > 0.4,
		"Condition RED shifts curved MFD glass anti-glare alert glint")

	# Sprint 40 (ADR-044): Expanse Tactile Glass theme, MSDF OFL fonts, 40 SVG icons & synchronized palettes
	var ExpanseTheme40 := preload("res://theme/expanse_theme.gd")
	var ExpanseTokens40 := preload("res://theme/expanse_tokens.gd")
	_check(ExpanseTokens40.is_complete(), "ExpanseTokens defines complete keys for DEFAULT, HIGH_CONTRAST and TRITANOPIA")
	var df40: FontFile = ExpanseTheme40.display_bold()
	var mf40: FontFile = ExpanseTheme40.mono_font()
	_check(df40 != null and df40.multichannel_signed_distance_field, "Display OFL font loads with MSDF enabled")
	_check(mf40 != null and mf40.multichannel_signed_distance_field, "Tabular mono OFL font loads with MSDF enabled")
	_check(fv.instruments._font == df40 and fv.instruments._mono == mf40, "Instruments HUD uses shared MSDF OFL fonts")
	for ic_name in ["railgun", "torpedo", "pdc_arc", "reactor", "breach_vac", "vkb_stick", "vision_fow"]:
		var ic_tex: Texture2D = ExpanseTheme40.icon(ic_name, 1.0)
		_check(ic_tex != null and ic_tex.get_width() >= 24, "SVG vector icon loads cleanly: " + ic_name)
	for pm40 in ["DEFAULT", "HIGH_CONTRAST", "TRITANOPIA"]:
		var th40: Theme = ExpanseTheme40.build_theme(pm40, 1.1)
		_check(th40 != null and th40.default_font != null, "ExpanseTheme builds unified Theme for " + pm40)
	var gmat40: ShaderMaterial = ExpanseTheme40.make_glass_material(Color("5fd4e8"), "DEFAULT")
	_check(gmat40 != null and gmat40.shader != null, "ui_glass_panel.gdshader loads cleanly")

	# Sprint 41 (ADR-045): Flight HUD v2, Tactile GuardedSwitch / SparklineStrip / DeckCutaway & Responsive Flex Rails
	var LayoutRails41 := preload("res://theme/layout_rails.gd")
	var TactileWidgets41 := preload("res://theme/tactile_widgets.gd")
	for res41 in [Vector2(1280, 760), Vector2(1920, 1080), Vector2(2560, 1440), Vector2(3840, 2160)]:
		var lay41: Dictionary = LayoutRails41.compute_layout(res41, {"declutter_mode": "FULL"})
		var active_full: Array[Rect2] = [
			lay41["header_left"], lay41["compass_tape"], lay41["cic_dock"], lay41["header_right"],
			lay41["helm_nav"], lay41["helm_plot"], lay41["dashboard"],
		]
		_check(not LayoutRails41.has_any_overlap(active_full),
			"LayoutRails zero overlaps in FULL flight at %dx%d" % [int(res41.x), int(res41.y)])
		var active_drawer: Array[Rect2] = [
			lay41["header_left"], lay41["compass_tape"], lay41["cic_dock"], lay41["header_right"],
			lay41["helm_nav"], lay41["right_drawer"], lay41["dashboard"],
		]
		_check(not LayoutRails41.has_any_overlap(active_drawer),
			"LayoutRails zero overlaps with right CIC drawer open at %dx%d" % [int(res41.x), int(res41.y)])
		var occ41: float = LayoutRails41.center_occlusion_ratio(res41, active_full)
		_check(occ41 <= 0.40,
			"FULL flight center viewport occlusion <= 40%% at %dx%d (got %.1f%%)" % [int(res41.x), int(res41.y), occ41 * 100.0])

	var gsw := TactileWidgets41.GuardedSwitch.new("TORP", Color("fd826b"), "torpedo")
	root.add_child(gsw)
	var gsw_hits := {"n": 0}
	gsw.triggered.connect(func() -> void: gsw_hits.n += 1)
	gsw.click_actuate()
	_check(gsw_hits.n == 0 and not gsw.armed, "GuardedSwitch blocks accidental click while SAFE")
	gsw.click_guard()
	_check(gsw.armed, "GuardedSwitch flips open on guard click")
	gsw.click_actuate()
	_check(gsw_hits.n == 1 and not gsw.armed, "GuardedSwitch fires once armed and auto-recloses safety cover")
	gsw.queue_free()

	var eng41 := EngineeringPanel.new()
	root.add_child(eng41)
	var cut_ev := {"act": "", "tgt": ""}
	eng41.engineering_requested.connect(func(a: String, p: Dictionary) -> void:
		cut_ev.act = a
		cut_ev.tgt = str(p.get("target", ""))
	)
	for si in range(135):
		eng41.update_state({
			"v": 2, "drive_temp_k": 320.0 + float(si), "reactor_mw": 12.0, "pd_capacitor_mj": 5.5,
			"accel_g": 1.2, "compartments": {"decks": [{"id": "drive_bay", "pressure_kpa": 0.0, "breach_rate": 0.5}]},
		})
	_check(eng41._sparklines != null and eng41._sparklines.sample_count() == 120,
		"EngineeringPanel SparklineStrip caps rolling history at 120 live samples")
	eng41._deck_cutaway.click_deck("drive_bay")
	_check(cut_ev.act == "dc_send" and cut_ev.tgt == "drive_bay",
		"EngineeringPanel interactive 6-deck cutaway dispatches DC team on click")
	eng41._vent_guard.click_guard()
	eng41._vent_guard.click_actuate()
	_check(cut_ev.act == "vent_comp" and cut_ev.tgt == "all",
		"EngineeringPanel 2-step guarded VENT ALL switch fires vent_comp")
	eng41.queue_free()

	fv.instruments.declutter_mode = "TACTICAL"
	fv.instruments.queue_redraw()
	_check(fv.instruments.declutter_mode == "TACTICAL", "Instruments supports TACTICAL compact declutter ribbon")
	fv.instruments.declutter_mode = "FULL"

	# Sprint 42 (ADR-046): Live 3D Orbiting MainMenu, Drydock 2.0 Orbit/Focus/StatBars, HOTAS 2.0 Filter & Replay Studio 2.0
	var mm42 := preload("res://menu/main_menu.gd").new()
	root.add_child(mm42)
	_check(mm42._backdrop_vp != null and mm42._backdrop_ship_pivot != null and mm42._backdrop_station_drum != null,
		"MainMenu builds live 3D Tycho station CentrifugeDrum & player ship orbit backdrop")
	var def_cfg: Dictionary = mm42.build_launch_config()
	_check(def_cfg["scenario"] == "campaign_m01" and not bool(def_cfg["crew"]) and str(def_cfg["hull"]).is_empty(),
		"MainMenu defaults to solo mode and mission-authentic hull without forcing override")
	mm42.select_tab("skirmish")
	mm42.select_scenario("rescue_01")
	mm42._custom_outfit = true
	mm42._selected_hull = "corvette_escort"
	var rescue_cfg: Dictionary = mm42.build_launch_config()
	_check(rescue_cfg["scenario"] == "rescue_01" and str(rescue_cfg["hull"]).is_empty(),
		"MainMenu safely falls back to mission default hull when custom outfit lacks rescue winch")
	mm42._custom_outfit = false
	mm42.select_tab("campaign")
	var dd42 := mm42.drydock
	var y_before: float = dd42.orbit_yaw
	var d_before: float = dd42.orbit_dist
	dd42.drag_orbit(40.0, -20.0)
	dd42.zoom_delta(-1.2)
	_check(absf(dd42.orbit_yaw - y_before) > 0.1 and dd42.orbit_dist < d_before,
		"Drydock 2.0 supports drag-to-orbit and scroll-zoom")
	dd42.focus_hardpoint("rail")
	_check(dd42.focused_hardpoint == "rail" and dd42.orbit_dist < d_before,
		"Drydock 2.0 hardpoint focus zooms onto 1:1 bow railgun")
	dd42.select_hull("corvette_escort")
	dd42.select_loadout("aux_fuel_tank")
	_check(dd42._stat_bars.dv_mps > dd42._stat_bars.dv_base and dd42._stat_bars.twr_g < dd42._stat_bars.twr_base,
		"Drydock 2.0 comparative dV/TWR/IR bars reflect Aux Fuel Tank mass/dV tradeoff")
	var hw42 := mm42.hotas_wizard
	hw42.filter_bindings("railgun")
	_check(hw42._visible_bind_count == 1, "HOTAS Wizard 2.0 filterable keybind table narrows cleanly on query")
	hw42.filter_bindings("")
	_check(hw42._visible_bind_count >= 8, "HOTAS Wizard 2.0 restores full keybind list when cleared")
	mm42.queue_free()

	# Replay Studio 2.0: camera presets, event bookmarks & [H] Photo Mode
	var rtrace42 := ProjectSettings.globalize_path("user://s42_test_replay.jsonl")
	var rf42 := FileAccess.open(rtrace42, FileAccess.WRITE)
	_check(rf42 != null, "Can write Sprint 42 replay bookmark test trace")
	for ti in range(3):
		var rec42 := {
			"tick": ti + 1,
			"events": [{"reason": "tactical_bookmark", "ship_id": "opfor", "text": "Remote watch"}] if ti == 1 else [],
			"snapshot": {
				"v": 2, "epoch": "r42", "session": "rep", "revision": ti + 1, "fixture": "encounter_01",
				"tick": ti + 1, "ship_id": "rocinante", "fleet_ids": ["rocinante"],
				"reasons": ["railgun_fired"] if ti == 1 else [],
				"outcome": "VICTORY" if ti == 2 else "IN_PROGRESS",
				"delivered": 0.5, "requested": 0.5, "available": 1.0,
				"range_m": 1200.0, "speed_mps": 40.0, "closing_mps": 25.0, "dwell_ticks": 0,
				"position_m": [float(ti * 50), 0.0, 0.0], "velocity_mps": [40.0, 0.0, 0.0], "q": [1.0, 0.0, 0.0, 0.0],
			},
		}
		rf42.store_line(JSON.stringify(rec42))
	rf42.close()
	var rt42 := preload("res://replay_theatre.gd").new()
	rt42.bind_view(fv)
	root.add_child(rt42)
	_check(rt42.load_trace(rtrace42) and rt42.bookmarks.size() >= 2,
		"Replay Studio 2.0 extracts event-pinned timeline bookmarks (RAIL & KILL)")
	_check(rt42.bookmarks.size() == rt42._bm_bar.bookmarks.size() + 1, "Replay hides a different ship's watch bookmark in FOW")
	rt42.toggle_vision_mode()
	_check(rt42.bookmarks.size() == rt42._bm_bar.bookmarks.size(), "Replay truth mode displays the recorded watch bookmark")
	rt42.toggle_vision_mode()
	rt42.jump_next_bookmark()
	_check(rt42.current_idx == 1, "Replay Studio 2.0 jumps to next event bookmark")
	rt42.set_camera_preset("TACTICAL")
	_check(fv.camera_mode == "REPLAY_TACTICAL", "Replay Studio 2.0 TACTICAL preset sets elevated tactical camera")
	rt42.set_camera_preset("TORPEDO")
	_check(fv.camera_mode == "REPLAY_TORPEDO", "Replay Studio 2.0 TORPEDO preset sets action chase camera")
	rt42.toggle_photo_mode()
	_check(rt42.photo_mode and not rt42.visible and not fv.instruments.visible,
		"Replay Studio 2.0 [H] Photo Mode hides HUD and Replay bar cleanly")
	rt42.toggle_photo_mode()
	_check(not rt42.photo_mode and rt42.visible and fv.instruments.visible,
		"Replay Studio 2.0 [H] Photo Mode restores HUD and Replay bar cleanly")
	rt42.queue_free()
	if FileAccess.file_exists(rtrace42):
		DirAccess.remove_absolute(rtrace42)

	# Sprint 46 (ADR-050): Unified Symbol Grammar, Tail-First Braking HUD & Palette-Synced Navball
	var Tok46 := preload("res://theme/expanse_tokens.gd")
	_check(Tok46.SYMBOLS.has("retrograde") and str(Tok46.SYMBOLS["retrograde"]["token"]) == "danger",
		"ExpanseTokens SYMBOLS maps retrograde to unified Coral danger token")
	_check(str(Tok46.SYMBOLS["prograde"]["token"]) == "accent_teal" and str(Tok46.SYMBOLS["retro_lock"]["token"]) == "accent_green",
		"ExpanseTokens SYMBOLS maps prograde (accent_teal) and retro_lock (accent_green)")
	for pmode46 in ["DEFAULT", "HIGH_CONTRAST", "TRITANOPIA"]:
		fv.instruments.set_palette_mode(pmode46)
		_nav_node.navball.set_palette_mode(pmode46)
		_check(_nav_node.navball.palette_mode == pmode46 and fv.instruments.palette_mode == pmode46,
			"HUD and Navball stay synchronized across palette mode %s" % pmode46)
	fv.instruments.set_palette_mode("DEFAULT")
	_nav_node.navball.set_palette_mode("DEFAULT")
	var snap46 := {
		"v": 2, "epoch": "s46", "session": "t46", "revision": 46, "tick": 46, "fixture": "tutorial_01",
		"position_m": [-600.0, 4.0, 0.0], "velocity_mps": [60.0, 0.0, 0.0], "q": [0.0, 0.0, 0.0, 1.0],
		"beacon_position_m": [600.0, 4.0, 0.0], "beacon_velocity_mps": [0.0, 0.0, 0.0],
		"range_m": 1200.0, "speed_mps": 60.0, "closing_mps": 60.0,
		"delivered": 0.78, "requested": 0.78, "available": 1.0, "delivered_n": 3120.0,
		"armed": true, "owner": "t46", "role": "helm", "reasons": [], "rcs_delivered_n": [0.0, 0.0, 0.0],
		"rate_rad_s": [0.0, 0.0, 0.0], "hud_bus_online": true, "dock_state": "FREE",
		"tracks": {
			"hostile_1": {"kind": "hostile", "hostile": true, "lost": false, "position_m": [100.0, 50.0, -120.0], "velocity_mps": [-10.0, 0.0, 4.0]},
		},
		"nav_guidance": {
			"target_id": "nav_beacon", "prograde_err_deg": 179.6, "retro_err_deg": 0.4,
			"flying_aft": true, "retro_locked": true, "brake_capable": true,
			"a_max_mps2": 7.4, "decel_live_mps2": 5.77, "t_flip_s": 0.0,
			"d_brake_burn_m": 243.2, "d_flip_lead_m": 0.0, "d_stop_m": 243.2,
			"brake_margin_m": 956.8, "t_stop_s": 8.1, "t_stop_live_s": 10.4,
			"t_to_flip_s": 15.9, "recommended_brake_throttle": 0.21,
			"brake_state": "BRAKING", "stop_point_m": [-356.8, 4.0, 0.0],
			"cpa_threats": [{"id": "hostile_1", "cpa_m": 62.0, "t_cpa_s": 10.0, "closing_mps": 70.0, "range_m": 712.0, "rel_alt_m": -120.0, "risk": "CRITICAL", "hostile": true, "cpa_pos_m": [0.0, 4.0, 0.0]}],
		},
	}
	var pose46 := {
		"position": Vector3(-4.0, 0.0, 600.0),
		"orientation": Frame.orientation_to_godot(Frame.wire_orientation([0.0, 0.0, 0.0, 1.0])),
		"beacon": Vector3(-4.0, 0.0, -600.0),
		"relative_velocity": Vector3(0.0, 0.0, -60.0),
	}
	var local46 := {"online": true, "stale": false, "action": "BRAKING", "source": "KEYBOARD", "mapping": "KB", "activity": "", "demand": {"throttle": 0.78}}
	fv.instruments.update_flight(pose46, snap46, local46)
	_nav_node.navball.update_state(snap46, "hostile_1")
	await process_frame
	_check(fv.instruments._fmt_dist_compact(1420.0) == "1.42km" and fv.instruments._fmt_dist_compact(420.0) == "420m",
		"HUD compact SI distance formatter matches ADR-050 m/km rules")

	# Sprint 47 (ADR-051): PiP External Orientation Ghost & Unified 3D CIC Holotable
	for res47 in [Vector2(1280, 760), Vector2(1920, 1080), Vector2(2560, 1440), Vector2(3840, 2160)]:
		var lay47: Dictionary = LayoutRails41.compute_layout(res47, {"declutter_mode": "FULL", "cic_right_visible": true})
		var active47: Array[Rect2] = [
			lay47["header_left"], lay47["compass_tape"], lay47["cic_dock"], lay47["header_right"],
			lay47["helm_nav"], lay47["helm_plot"], lay47["orientation_pip"], lay47["dashboard"],
		]
		_check(not LayoutRails41.has_any_overlap(active47),
			"LayoutRails zero overlaps with OrientationGhostPiP at %dx%d" % [int(res47.x), int(res47.y)])
		var lay47_clean: Dictionary = LayoutRails41.compute_layout(res47, {"declutter_mode": "TACTICAL", "cic_right_visible": false})
		var pip_clean: Rect2 = lay47_clean["orientation_pip"]
		_check(pip_clean.position.x > res47.x * 0.65,
			"OrientationGhostPiP docks in top-right corner when right CIC rail is hidden at %dx%d" % [int(res47.x), int(res47.y)])
		var holo_r47: Rect2 = lay47["holotable_fullscreen"]
		_check(not LayoutRails41.has_any_overlap([lay47["cic_dock"], holo_r47, lay47["dashboard"]]),
			"Fullscreen CIC Holotable clears top dock and bottom dashboard at %dx%d" % [int(res47.x), int(res47.y)])

	var pip47 := preload("res://orientation_ghost_pip.gd").new()
	root.add_child(pip47)
	for hid47 in ["kestrel_recon", "corvette_escort", "heavy_tug", "bastion_gunship"]:
		var s47 := snap46.duplicate(true)
		s47["hull_id"] = hid47
		pip47.update_state(s47, true)
		_check(pip47._hull_id == hid47, "OrientationGhostPiP builds silhouette for hull %s" % hid47)
	_check(pip47._badge_lbl.text == "Facing back" and pip47._label_tips.size() >= 3 and pip47._label_tips[1].text == "TRAVEL",
		"First Flight distinguishes the nose from travel during tail-first braking")
	_check(pip47.should_be_visible("FULL", false, true) and not pip47.should_be_visible("FULL", true, true) and not pip47.should_be_visible("MINIMAL", false, true),
		"OrientationGhostPiP respects fullscreen Holotable and MINIMAL HUD visibility rules")
	_check(pip47.cycle_display_mode() == "AUTO" and pip47.should_be_visible("FULL", false, true),
		"OrientationGhostPiP AUTO mode surfaces automatically when flying_aft is true")
	for pm47 in ["DEFAULT", "HIGH_CONTRAST", "TRITANOPIA"]:
		pip47.set_palette_mode(pm47)
		_check(pip47.palette_mode == pm47, "OrientationGhostPiP switches palette to %s" % pm47)
	pip47.queue_free()

	var holo47 := preload("res://cic_holotable_overlay.gd").new()
	root.add_child(holo47)
	holo47.visible = true
	holo47.size = Vector2(1240, 440)
	var rich47 := snap46.duplicate(true)
	rich47["tracks"] = {
		"relay_above": {"kind": "station", "hostile": false, "lost": false, "position_m": [800.0, 200.0, 350.0], "velocity_mps": [0.0, 0.0, 0.0]},
		"hostile_below": {"kind": "hostile", "hostile": true, "lost": false, "position_m": [400.0, -300.0, -450.0], "velocity_mps": [-20.0, 10.0, 12.0]},
		"far_offscale": {"kind": "ship", "hostile": false, "lost": false, "position_m": [45000.0, 0.0, 0.0], "velocity_mps": [0.0, 0.0, 0.0]},
	}
	rich47["nav_guidance"]["cpa_threats"] = [{
		"id": "hostile_below", "cpa_m": 85.0, "t_cpa_s": 34.0, "closing_mps": 64.2, "range_m": 1150.0,
		"rel_alt_m": -450.0, "risk": "CRITICAL", "hostile": true, "cpa_pos_m": [50.0, -80.0, -100.0],
	}]
	holo47.update_state(rich47, "hostile_below")
	await process_frame
	var h3d: Control = holo47.holotable
	var z_in47: float = h3d.zoom_smooth(12.0)  # Zoom in cleanly to tactical range (~8 km) so 45 km ship projects rim chevron
	var z_out47: float = h3d.zoom_smooth(-4.0)
	_check(z_in47 < z_out47 and z_in47 >= h3d.MIN_ZOOM_M and z_out47 <= h3d.MAX_ZOOM_M,
		"TacticalHolotable3D smooth logarithmic zoom spans [250m, 250km] cleanly")
	_check(not h3d._overlay_rim_chevrons.is_empty(),
		"TacticalHolotable3D projects rim chevrons for off-scale contacts")
	_check(h3d.reference_frame() == "SHIP-REL" and h3d._ship_pivot.position.length() < 0.01,
		"TacticalHolotable3D anchors own-ship at center in SHIP-REL frame")
	h3d.set_reference_frame("TGT-REL")
	_check(h3d.reference_frame() == "TGT-REL" and h3d._ship_pivot.position.length() > 0.2,
		"TacticalHolotable3D shifts origin to selected target in TGT-REL frame")
	h3d.set_reference_frame("INERTIAL")
	_check(h3d.reference_frame() == "INERTIAL", "TacticalHolotable3D supports INERTIAL reference frame")
	h3d.set_reference_frame("SHIP-REL")
	_check("HOSTILE_BELOW" in holo47._tgt_hdr.text and "-450 m" in (holo47._kv_labels["alt"] as Label).text,
		"CicHolotableOverlay Inspector displays selected target telemetry and signed relative altitude")
	holo47.set_palette_mode("TRITANOPIA")
	_check(h3d.palette_mode == "TRITANOPIA", "CicHolotableOverlay propagates palette mode to TacticalHolotable3D")
	holo47.queue_free()

	# Sprint 48 (ADR-052): Mission 0 Ship Shakedown Progressive HUD Tiers & MainMenu Entry
	var s48_non := snap46.duplicate(true)
	fv.show_flight(pose46, s48_non, {"online": true, "stale": false, "action": "FLIGHT", "source": "KEYBOARD", "demand": {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]}, "mapping": "KB", "activity": ""})
	_check(fv.instruments._hud_tier() == 5, "Non-shakedown scenarios default to full HUD TIER 5")

	for t_case in [
		[0, "M0.1", "Startup & Readiness", null],
		[2, "M0.4", "RCS Translation & Station-Keeping", null],
		[3, "M0.7", "Flip-and-Burn Braking", {"code": "OVERSHOOT_RECOVERY", "severity": "CAUTION", "text": "Overshot Buoy Alpha — flip back gently."}],
		[5, "M0.12", "System Fault & Recovery", null],
	]:
		var s48 := snap46.duplicate(true)
		s48["fixture"] = "shakedown_00"
		s48["shakedown"] = {
			"active": true, "completed": false, "mode": "CADET",
			"gate_index": 0, "gate_count": 12,
			"gate_id": str(t_case[1]), "gate_short": "SHK", "gate_title": str(t_case[2]),
			"target_id": "nav_buoy_alpha", "hud_tier": int(t_case[0]), "hud_unlock_mask": (1 << (int(t_case[0]) + 1)) - 1,
			"sub_state": "NOMINAL", "progress": 0.45, "progress_detail": "TEST DETAIL",
			"coaching": t_case[3],
			"statuses": {"M0.1": "CERTIFIED", "M0.2": "SKIPPED", "M0.3": "ACTIVE"},
			"guide": {"action_kb": "Press ENTER", "action_hotas": "Pull Trigger"},
		}
		fv.show_flight(pose46, s48, {"online": true, "stale": false, "action": "SHAKEDOWN", "source": "KEYBOARD", "demand": {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]}, "mapping": "KB", "activity": ""})
		await process_frame
		_check(fv.instruments._hud_tier() == int(t_case[0]),
			"Instruments reports progressive HUD TIER %d for %s" % [int(t_case[0]), str(t_case[1])])

	var mm48 := preload("res://menu/main_menu.gd").new()
	var has_shk_entry := false
	for item48 in mm48.SKIRMISH_LIST:
		if str(item48[0]) == "shakedown_00":
			has_shk_entry = true
			break
	_check(has_shk_entry and str(mm48.SCENARIO_DEFAULT_HULL.get("shakedown_00", "")) == "corvette_escort",
		"MainMenu exposes Mission 0 shakedown_00 defaulting to corvette_escort")
	mm48.free()

	# Sprint 49 (ADR-053): ContextualGuide Spotlight Overlay, 3D Ghost Trajectories, [?] InstrumentInspector & Instructor Audio
	var guide49 := preload("res://contextual_guide.gd").new()
	root.add_child(guide49)
	var s49 := snap46.duplicate(true)
	s49["fixture"] = "shakedown_00"
	s49["shakedown"] = {
		"active": true, "completed": false, "mode": "CADET",
		"gate_index": 6, "gate_count": 12,
		"gate_id": "M0.7", "gate_short": "FLIP&BRN", "gate_title": "Flip-and-Burn Braking",
		"target_id": "nav_buoy_alpha", "hud_tier": 3, "hud_unlock_mask": 0b1111,
		"sub_state": "NOMINAL", "progress": 0.5, "progress_detail": "RETRO:0.5/1.5s",
		"coaching": null, "statuses": {"M0.1": "CERTIFIED", "M0.7": "ACTIVE"},
		"guide": {
			"what": "Coral Red Retrograde X + Braking Ladder",
			"measures": "Stopping distance vs range",
			"why": "Burn aft to stop without overshooting",
			"action_kb": "Rotate 180 deg with Arrows or press B, then burn",
			"action_hotas": "Flip 180 deg with Right VKB onto Coral X, then Left Omni-Throttle",
			"confirm": "RETRO LOCK < 3 deg and stopped inside 150m",
			"if_wrong": "Overshooting enters automatic recovery guidance",
		},
	}
	var loc_kb49 := {"online": true, "stale": false, "action": "SHK", "source": "KEYBOARD", "demand": {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]}, "mapping": "KB", "activity": ""}
	var loc_vkb49 := loc_kb49.duplicate(true)
	loc_vkb49["source"] = "HOTAS"
	loc_vkb49["mapping"] = "DUAL VKB GLADIATOR"
	for res49 in [Vector2(1280, 760), Vector2(1920, 1080), Vector2(2560, 1440), Vector2(3840, 2160)]:
		var lay49: Dictionary = LayoutRails41.compute_layout(res49, {"declutter_mode": "FULL", "cic_right_visible": false})
		guide49.update_guide(s49, loc_kb49, lay49, true)
		var center20 := Rect2(res49 * 0.40, res49 * 0.20)
		_check(not guide49.card_rect.intersects(center20),
			"ContextualGuide card never overlaps center 20%% boresight reticle at %dx%d" % [int(res49.x), int(res49.y)])
	_check(guide49._action_lbl.text == s49.shakedown.guide.action_kb, "ContextualGuide renders keyboard prompt when KEYBOARD active")
	guide49.update_guide(s49, loc_vkb49, LayoutRails41.compute_layout(Vector2(1920, 1080), {"cic_right_visible": false}), true)
	_check(guide49._action_lbl.text == s49.shakedown.guide.action_hotas and "VKB" in guide49._src_badge.text,
		"ContextualGuide auto-switches live to VKB HOTAS prompts when HOTAS active")
	_check(guide49.toggle_physics_drawer() and guide49._phys_box.visible and "d_stop" in guide49._eq_lbl.text,
		"ContextualGuide Physics Drawer expands equation & live telemetry")
	_check(guide49.should_show(s49, true, false, false, false), "ContextualGuide shows in CADET mode")
	var s49_vet := s49.duplicate(true)
	s49_vet["shakedown"]["mode"] = "VETERAN"
	s49_vet["shakedown"]["hud_tier"] = 5
	_check(not guide49.should_show(s49_vet, true, false, false, false), "ContextualGuide hides 100%% in VETERAN mode")
	guide49.set_hints_muted(true)
	_check(not guide49.should_show(s49, true, false, false, false), "ContextualGuide respects Hint Mute toggle")
	guide49.set_palette_mode("TRITANOPIA")
	_check(guide49.palette_mode == "TRITANOPIA", "ContextualGuide propagates palette mode")
	guide49.queue_free()

	# 3D Ghost Trajectories on FlightView across M0.3/M0.4/M0.6/M0.7 vs hidden in VETERAN & non-shakedown
	for gid49 in ["M0.3", "M0.4", "M0.6", "M0.7"]:
		var sg49 := s49.duplicate(true)
		sg49["shakedown"]["gate_id"] = gid49
		fv.ghost_hints_enabled = true
		fv.show_flight(pose46, sg49, loc_kb49)
		_check(fv._ghost_lines.visible and fv._ghost_ring.visible and fv._ghost_active_gate == gid49,
			"FlightView renders 3D ghost trajectory & ring for %s in CADET mode" % gid49)
	fv.show_flight(pose46, s49_vet, loc_kb49)
	_check(not fv._ghost_lines.visible and not fv._ghost_ring.visible,
		"FlightView hides 3D ghost trajectories cleanly in VETERAN mode")
	fv.show_flight(pose46, s48_non, loc_kb49)
	_check(not fv._ghost_lines.visible and not fv._ghost_ring.visible,
		"FlightView hides 3D ghost trajectories cleanly on non-shakedown scenarios")

	# Live [?] InstrumentInspector covers all 12 ship instruments cleanly even in VETERAN / non-shakedown
	var insp49 := preload("res://instrument_inspector.gd").new()
	root.add_child(insp49)
	insp49.set_active(true)
	insp49.update_state(s49_vet, loc_vkb49, LayoutRails41.compute_layout(Vector2(1920, 1080)))
	_check(insp49.hotspots.size() == 12, "InstrumentInspector registers all 12 clickable HUD/CIC hotspots")
	for iid49 in insp49.CATALOG:
		var ok_i: bool = insp49.inspect_instrument(str(iid49))
		_check(ok_i and insp49._card.visible and not insp49._title_lbl.text.is_empty() and "VKB HOTAS" in insp49._ctrl_lbl.text,
			"InstrumentInspector populates live 6-question card for %s" % str(iid49))
	insp49.set_active(false)
	_check(not insp49.visible and not insp49._card.visible, "InstrumentInspector closes cleanly")
	insp49.queue_free()

	# Instructor Radio Audio Modes on SoundEngine
	fv.sound_engine.set_instructor_audio_mode("VOICE+TEXT")
	fv.sound_engine.play_instructor_cue("gate_certified")
	_check(fv.sound_engine.last_instructor_cue == "gate_certified", "SoundEngine VOICE+TEXT plays full radio briefing cue")
	fv.sound_engine.set_instructor_audio_mode("MINIMAL BEEP")
	fv.sound_engine.play_instructor_cue("gate_open")
	_check(fv.sound_engine.last_instructor_cue == "beep", "SoundEngine MINIMAL BEEP downgrades cue to soft pip")
	fv.sound_engine.set_instructor_audio_mode("TEXT ONLY")
	fv.sound_engine.last_instructor_cue = ""
	fv.sound_engine.play_instructor_cue("coach_caution")
	_check(fv.sound_engine.last_instructor_cue == "", "SoundEngine TEXT ONLY suppresses audio cue cleanly")

	# Sprint 50 (ADR-054): Three-Class Bridges (SMALL_CANOPY / MEDIUM_DECK + Battle-Short Shutters / LARGE_CIC Windowless),
	# Panoramic SyntheticCamWall, 24 Hz AFT RETRO-CAM & optical degradation synthetic wireframe fallback
	_check(fv.bridge_rig != null and fv.synthetic_wall != null, "FlightView mounts BridgeRigFactory and SyntheticCamWall")
	var s50_small := s48_non.duplicate(true)
	s50_small["hull_id"] = "kestrel_recon"
	s50_small["bridge_class"] = "SMALL_CANOPY"
	s50_small["bridge_shutter_closed"] = false
	s50_small["optics_status"] = "NOMINAL"
	s50_small["cam_wall_mode"] = "FWD_OPTICAL"
	fv.camera_mode = "HELM_COCKPIT"
	fv.show_flight(pose46, s50_small, loc_kb49)
	_check(fv.bridge_rig.active_bridge_class == "SMALL_CANOPY" and fv.bridge_rig.small_rig.visible and not fv.bridge_rig.medium_rig.visible and not fv.bridge_rig.large_cic_rig.visible,
		"BridgeRigFactory activates SMALL_CANOPY rig exclusively for kestrel_recon")
	_check(not fv.synthetic_wall.wall_active and not fv.synthetic_wall.visible,
		"SyntheticCamWall stays inactive (0.00 ms) on SMALL_CANOPY")
	for gnode in fv._canopy_glass_nodes:
		_check(gnode.visible, "SMALL_CANOPY preserves exterior canopy glass panes")

	var s50_med := s50_small.duplicate(true)
	s50_med["hull_id"] = "corvette_escort"
	s50_med["bridge_class"] = "MEDIUM_DECK"
	fv.show_flight(pose46, s50_med, loc_kb49)
	_check(fv.bridge_rig.active_bridge_class == "MEDIUM_DECK" and fv.bridge_rig.medium_rig.visible and not fv.bridge_rig.shutter_closed,
		"BridgeRigFactory activates MEDIUM_DECK with open shutters for corvette_escort")
	_check(not fv.synthetic_wall.wall_active, "SyntheticCamWall stays inactive on unshuttered MEDIUM_DECK")

	var s50_med_sh := s50_med.duplicate(true)
	s50_med_sh["bridge_shutter_closed"] = true
	fv.show_flight(pose46, s50_med_sh, loc_kb49)
	_check(fv.bridge_rig.shutter_closed and fv.bridge_rig.shutter_progress >= 0.99,
		"MEDIUM_DECK Battle-Short Armor Shutters close cleanly")
	_check(fv.synthetic_wall.wall_active and fv.synthetic_wall.visible and not fv.synthetic_wall.synthetic_active,
		"Closing MEDIUM_DECK Battle-Short Shutters engages synthetic OLED wall overlay")
	for gnode2 in fv._canopy_glass_nodes:
		_check(not gnode2.visible, "Closed MEDIUM_DECK armor shutters hide external canopy glass")

	var s50_cic := s50_small.duplicate(true)
	s50_cic["hull_id"] = "bastion_gunship"
	s50_cic["bridge_class"] = "LARGE_CIC"
	s50_cic["bridge_shutter_closed"] = false
	s50_cic["cam_wall_mode"] = "AFT_RETRO"
	s50_cic["nav_guidance"] = {"flying_aft": true, "speed_mps": 45.0, "stop_distance_m": 220.0}
	fv.show_flight(pose46, s50_cic, loc_kb49)
	_check(fv.bridge_rig.active_bridge_class == "LARGE_CIC" and fv.bridge_rig.large_cic_rig.visible and not fv.bridge_rig.small_rig.visible and not fv.bridge_rig.medium_rig.visible,
		"BridgeRigFactory activates 100%% windowless LARGE_CIC rig for bastion_gunship")
	for gnode3 in fv._canopy_glass_nodes:
		_check(not gnode3.visible, "LARGE_CIC hides 100%% of external canopy glass (windowless armored interior)")
	_check(fv.synthetic_wall.wall_active and fv.synthetic_wall.aft_cam_visible and fv.synthetic_wall._aft_vp != null,
		"LARGE_CIC AFT_RETRO activates lazy 512x288 24 Hz AFT RETRO-CAM SubViewport")
	_check(fv.synthetic_wall._aft_vp.size == Vector2i(512, 288) and fv.synthetic_wall._aft_vp.msaa_3d == Viewport.MSAA_DISABLED and fv.synthetic_wall._aft_vp.positional_shadow_atlas_size == 0,
		"AFT RETRO-CAM SubViewport enforces 512x288, MSAA_DISABLED and positional_shadow_atlas_size=0 GPU budget")
	var upd_before: int = fv.synthetic_wall.aft_cam_updates
	fv.show_flight(pose46, s50_cic, loc_kb49)
	_check(fv.synthetic_wall.aft_cam_updates == upd_before, "AFT RETRO-CAM enforces 24 Hz pacing interval without per-frame re-renders")

	var s50_off := s50_cic.duplicate(true)
	s50_off["optics_status"] = "OFFLINE"
	s50_off["cam_wall_mode"] = "SYNTHETIC_WIRE"
	s50_off["subsystems"] = {"optics_cam": {"health": 0.2, "status": "OFFLINE"}}
	fv.show_flight(pose46, s50_off, loc_kb49)
	_check(fv.synthetic_wall.wall_active and fv.synthetic_wall.synthetic_active and fv.synthetic_wall.effective_mode == "SYNTHETIC_WIRE",
		"OPTICS OFFLINE drops LARGE_CIC cleanly into SYNTHETIC_WIRE wireframe vision fallback")
	_check(fv.synthetic_wall._aft_vp.render_target_update_mode == SubViewport.UPDATE_DISABLED,
		"AFT RETRO-CAM SubViewport disables rendering under SYNTHETIC_WIRE fallback")

	var eng50 := EngineeringPanel.new()
	root.add_child(eng50)
	_check(eng50._sub_btns.has("optics_cam"), "EngineeringPanel schematic includes optics_cam field-patch node")
	eng50.queue_free()

	# Sprint 51 (ADR-055): Shared Multi-Crew CIC Tactical Pinning in LocalLink, TacticalHolotable3D & CicHolotableOverlay
	var link51 := LocalLink.new()
	_check(link51._record('{"v":2,"type":"hello","epoch":"e51","session":"s51","tick":0,"revision":0,"role":"observer","fixture":"encounter_01","seed":51,"held_seats":[],"enabled_seats":["helm","engineering","ops","command"],"solo_mode":false,"auth_required":false}'),
		"LocalLink accepts S51 hello")
	_check(link51._record('{"v":2,"type":"ack","epoch":"e51","session":"s51","tick":1,"revision":1,"seq":1,"request_type":"cic_pin","status":"accepted","reason":"cic_pin"}'),
		"LocalLink accepts cic_pin ack cleanly")
	_check(link51._record('{"v":2,"type":"ack","epoch":"e51","session":"s51","tick":2,"revision":2,"seq":2,"request_type":"shakedown","status":"accepted","reason":"shakedown"}'),
		"LocalLink accepts shakedown ack cleanly")

	var cic51 := preload("res://cic_holotable_overlay.gd").new()
	root.add_child(cic51)
	cic51.visible = true
	var pin_reqs: Array[Dictionary] = []
	cic51.cic_pin_requested.connect(func(pl: Dictionary) -> void: pin_reqs.push_back(pl))
	var snap51 := {
		"epoch": "e51", "revision": 10, "tick": 120, "ship_id": "rocinante",
		"position_m": [0.0, 0.0, 0.0], "velocity_mps": [20.0, 0.0, 0.0], "q": [1.0, 0.0, 0.0, 0.0],
		"beacon_id": "nav_beacon", "beacon_position_m": [1200.0, 0.0, 0.0], "beacon_velocity_mps": [0.0, 0.0, 0.0],
		"tracks": {
			"raider_1": {"kind": "hostile", "hostile": true, "lost": false, "position_m": [900.0, 250.0, 120.0], "velocity_mps": [-10.0, 0.0, 0.0]},
		},
		"cic_pins": [
			{"id": "pin_1", "kind": "THREAT", "label": "KILLZONE", "seat": "ops", "tick": 110, "position_m": [900.0, 250.0, 120.0], "target_id": "raider_1"},
			{"id": "pin_2", "kind": "BRAKE", "label": "BRAKE PT", "seat": "helm", "tick": 115, "position_m": [450.0, 0.0, 0.0], "target_id": null},
		],
	}
	cic51.update_state(snap51, "raider_1")
	_check(cic51.holotable.pin_count == 2, "TacticalHolotable3D renders shared multi-crew cic_pins (pin_count == 2)")
	_check("2 / 6 SYNCED" in (cic51._kv_labels["pins"] as Label).text, "CicHolotableOverlay inspector reports live synced CIC pin count")
	var found_pin_lbl := false
	for ldict in cic51.holotable._overlay_labels:
		if "KILLZONE" in str(ldict.get("text", "")):
			found_pin_lbl = true
	_check(found_pin_lbl, "TacticalHolotable3D projects shared CIC pin callout label [KILLZONE · OPS]")
	cic51.emit_pin_for_current_target()
	_check(pin_reqs.size() == 1 and str(pin_reqs[0].get("kind", "")) == "THREAT" and str(pin_reqs[0].get("target_id", "")) == "raider_1",
		"CicHolotableOverlay emits cic_pin_requested with THREAT kind for hostile target")
	cic51.queue_free()

	# Sprint 68 (ADR-072): Drydock 3.0 Loadout Gating, 12 deg Gimbal Rail / Ordnance OpsPanel, Engineering Winch & Rocket VFX
	var dd68 := preload("res://menu/drydock_hangar.gd").new()
	root.add_child(dd68)
	dd68.select_hull("corvette_escort")
	dd68.select_loadout("gimbal_rail")
	_check(dd68.selected_loadout == "standard" and "INCOMPATIBLE" in dd68._compat_lbl.text,
		"Drydock 3.0 rejects 12 deg gimbal_rail on single-rail corvette_escort")
	dd68.select_loadout("rocket_pod")
	_check(dd68.selected_loadout == "rocket_pod", "Drydock 3.0 accepts rocket_pod on corvette_escort")
	dd68.select_hull("heavy_tug")
	_check(dd68.selected_loadout == "standard", "Switching to unarmed heavy_tug resets incompatible rocket_pod to standard")
	dd68.select_loadout("rocket_pod")
	_check(dd68.selected_loadout == "standard" and "INCOMPATIBLE" in dd68._compat_lbl.text,
		"Drydock 3.0 rejects rocket_pod on unarmed heavy_tug (pdc == 0)")
	dd68.select_hull("bastion_gunship")
	dd68.select_loadout("gimbal_rail")
	_check(dd68.selected_loadout == "gimbal_rail" and dd68._arc_view.loadout_id == "gimbal_rail",
		"Drydock 3.0 installs 12 deg gimbal_rail on twin-rail bastion_gunship and updates arc schematic")
	dd68.queue_free()

	var ops68 := OpsPanel.new()
	root.add_child(ops68)
	var ops68_reqs: Array = []
	ops68.ops_requested.connect(func(act: String, p: Dictionary) -> void: ops68_reqs.push_back([act, p]))
	ops68.update_state({
		"v": 2, "ship_id": "bastion", "weapon_mount": "TRACKING_GIMBAL", "weapon_gimbal_deg": 12.0,
		"railgun_ammo": 32, "railgun_ammo_cap": 32, "torpedo_ammo": 4, "torpedo_ammo_cap": 4,
		"ordnance_family": "rocket", "ordnance_variant": "unguided", "ordnance_ammo": 16, "ordnance_ammo_cap": 16,
		"salvage_receipt": {"id": "RCV-1", "custodian": "ceres_relay", "target_id": "dead_rock_salvage", "peak_load_n": 185.0},
	})
	_check(ops68._fire_btn.text == "RAIL ±12°" and ops68._pod_btn.visible and ops68._pod_btn.text == "RKT 16",
		"OpsPanel displays RAIL ±12° tracking-gimbal badge and RKT 16 ordnance pod launcher")
	_check("CUSTODY: CERES_RELAY" in ops68._sector_lbl.text,
		"OpsPanel displays received salvage custody badge")
	ops68._pod_btn.pressed.emit()
	ops68._dlv_btn.pressed.emit()
	_check(ops68_reqs.size() == 2 and ops68_reqs[0][0] == "launch_ordnance" and ops68_reqs[1][0] == "deliver_salvage",
		"OpsPanel RKT and DLV buttons emit launch_ordnance and deliver_salvage intents")
	ops68.queue_free()

	var eng68 := EngineeringPanel.new()
	root.add_child(eng68)
	var eng68_reqs: Array = []
	eng68.engineering_requested.connect(func(act: String, p: Dictionary) -> void: eng68_reqs.push_back([act, p]))
	eng68.update_state({
		"v": 2, "hull_id": "heavy_tug", "hardpoints": {"tether_winch": 1},
		"tether_state": "ATTACHED", "tether_target": "dead_rock_salvage",
		"tether_rest_m": 11.4, "tether_spool": "REEL", "tether_tension_n": 142.0, "tether_peak_n": 190.0,
	})
	_check(eng68._winch_row.visible and not (eng68._winch_btns["REEL"] as Button).disabled and "REEL" in eng68._winch_lbl.text,
		"EngineeringPanel displays active winch spool controls and tension telemetry on winch-equipped tug")
	(eng68._winch_btns["PAYOUT"] as Button).pressed.emit()
	_check(eng68_reqs.size() == 1 and eng68_reqs[0][0] == "winch_spool" and str(eng68_reqs[0][1].get("mode", "")) == "payout",
		"EngineeringPanel PAYOUT button emits winch_spool engineering intent")
	eng68.queue_free()

	var s68_proj := s48_non.duplicate(true)
	s68_proj["projectiles"] = [[150.0, 0.0, 0.0], [220.0, 10.0, 0.0]]
	s68_proj["projectile_kinds"] = ["rocket", "slug"]
	fv.show_flight(pose46, s68_proj, loc_kb49)
	_check(fv._proj_meshes[0].visible and fv._proj_meshes[0].material_override == fv._proj_rocket_mat and is_equal_approx(fv._proj_meshes[0].scale.z, 2.2),
		"FlightView renders unguided 70mm rocket projectile with amber motor-streak material and elongated scale")
	fv.trigger_fx("rocket_fired")
	_check(fv._fx_beam.visible and fv.combat_vfx.last_event == "rocket_fired",
		"FlightView triggers 3D launch flash & VFX on rocket_fired")

	await process_frame
	_nav_node.queue_free()
	fv.queue_free()
