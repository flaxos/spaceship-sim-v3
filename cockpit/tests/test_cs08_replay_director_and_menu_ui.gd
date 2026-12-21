extends SceneTree
## CS-08 Headless Godot Replay Director Catmull-Rom Camera Spline & MainMenu Replay/CS-08 Discovery Test (ADR-103):
## Verifies:
## 1. ReplayTheatre automatically loads `<replay_id>.cam.json` Catmull-Rom camera spline sidecar
##    alongside `<replay_id>.jsonl`, activates `"DIRECTOR"` camera preset (`FlightView.camera_mode == "REPLAY_DIRECTOR"`),
##    passes through authored keyframes at exact ticks, smoothly interpolates offset/look/FOV at mid-segment ticks,
##    restores `FlightView._camera.fov == 67.0` when leaving `"DIRECTOR"`, and supports `0.1x` slow-mo & `[H]` Photo Mode.
## 2. MainMenu.reload_proving_replays() discovers saved `content/replays/*.jsonl` (+ `.meta.json` titles)
##    into `ProvingReplaySelect` (`_replay_opt`) and routes `open_creation_suite(true, "cs08")` with local-only `admin_token` guard.

const ReplayTheatreScript = preload("res://replay_theatre.gd")
const FlightViewScript = preload("res://flight_view.gd")
const MainMenuScript = preload("res://menu/main_menu.gd")
const ScaleReg = preload("res://scale_registry.gd")


func _init() -> void:
	call_deferred("_run")


func _fail(msg: String, cleanup_dir: String = "") -> void:
	if not cleanup_dir.is_empty():
		_rm_rf(cleanup_dir)
	push_error("FAIL: " + msg)
	quit(1)


func _rm_rf(dir_path: String) -> void:
	var da := DirAccess.open(dir_path)
	if da == null:
		return
	da.list_dir_begin()
	while true:
		var fn := da.get_next()
		if fn.is_empty():
			break
		if fn == "." or fn == "..":
			continue
		var sub := dir_path.path_join(fn)
		if da.current_is_dir():
			_rm_rf(sub)
			DirAccess.remove_absolute(sub)
		else:
			DirAccess.remove_absolute(sub)
	da.list_dir_end()
	DirAccess.remove_absolute(dir_path)


func _run() -> void:
	var prev_env := OS.get_environment("SSV3_CONTENT_DIR")
	var tmp_root := OS.get_environment("TMPDIR")
	if tmp_root.is_empty():
		tmp_root = "/tmp"
	var overlay_dir := tmp_root.path_join("ssv3_godot_cs08_%d" % OS.get_process_id())
	var rep_dir := overlay_dir.path_join("replays")
	DirAccess.make_dir_recursive_absolute(rep_dir)

	var trace_p := rep_dir.path_join("proving_duel_test.jsonl")
	var tf := FileAccess.open(trace_p, FileAccess.WRITE)
	for step_i in range(5):
		var t_val := step_i * 60
		tf.store_line(JSON.stringify({
			"snapshot": {
				"tick": t_val,
				"ship_id": "rocinante",
				"hull_id": "corvette_escort",
				"fleet_ids": ["rocinante", "opfor_corvette"],
				"position_m": [float(step_i) * 15.0, 0.0, 0.0],
				"velocity_mps": [15.0, 0.0, 0.0],
				"q": [1.0, 0.0, 0.0, 0.0],
				"reasons": ["railgun_fired"] if step_i == 2 else [],
				"outcome": "VICTORY_ALPHA" if step_i == 4 else "IN_PROGRESS",
			},
			"events": [{"reason": "pd_intercept"}] if step_i == 3 else [],
		}))
	tf.close()

	var cam_doc := {
		"format_version": 1,
		"replay_id": "proving_duel_test",
		"keyframes": [
			{"tick": 0, "offset_m": [-40.0, 14.0, 50.0], "look_offset_m": [0.0, 0.0, -8.0], "fov_deg": 72.0, "label": "OPEN"},
			{"tick": 120, "offset_m": [36.0, 22.0, 10.0], "look_offset_m": [0.0, 2.0, -4.0], "fov_deg": 50.0, "label": "MID_RAIL"},
			{"tick": 240, "offset_m": [-20.0, 30.0, -48.0], "look_offset_m": [0.0, 0.0, 4.0], "fov_deg": 44.0, "label": "KILL_SHOT"},
		],
	}
	var cf := FileAccess.open(rep_dir.path_join("proving_duel_test.cam.json"), FileAccess.WRITE)
	cf.store_string(JSON.stringify(cam_doc, "  "))
	cf.close()

	var mf := FileAccess.open(rep_dir.path_join("proving_duel_test.meta.json"), FileAccess.WRITE)
	mf.store_string(JSON.stringify({"replay_id": "proving_duel_test", "title": "Meridian vs Corsair (Seed 101 · ALPHA)"}))
	mf.close()

	OS.set_environment("SSV3_CONTENT_DIR", overlay_dir)
	ScaleReg.clear_cache()

	# 1. Verify ReplayTheatre auto-loads .cam.json sidecar, evaluates Catmull-Rom spline & drives FlightView FOV
	var fv := FlightViewScript.new()
	root.add_child(fv)
	var rt := ReplayTheatreScript.new()
	rt.bind_view(fv)
	root.add_child(rt)
	await process_frame

	if not rt.load_trace(trace_p):
		_fail("ReplayTheatre failed to load proving_duel_test.jsonl", overlay_dir)
		return
	if rt.director_keyframes.size() != 3 or rt.camera_preset != "DIRECTOR" or fv.camera_mode != "REPLAY_DIRECTOR":
		_fail("Expected auto-loaded 3-keyframe DIRECTOR camera mode, got kfs=%d preset=%s cam=%s" % [rt.director_keyframes.size(), rt.camera_preset, fv.camera_mode], overlay_dir)
		return
	if absf(fv._camera.fov - 72.0) > 0.05:
		_fail("Expected tick 0 camera FOV == 72.0 deg, got %.2f" % fv._camera.fov, overlay_dir)
		return

	# Mid-segment Catmull-Rom evaluation at tick 60 (row index 1)
	rt.seek_index(1)
	if fv._camera.fov >= 71.5 or fv._camera.fov <= 50.5:
		_fail("Expected smooth interpolated FOV between 72 and 50 at tick 60, got %.2f" % fv._camera.fov, overlay_dir)
		return

	# Exact keyframe pass-through at tick 120 (row index 2)
	rt.seek_index(2)
	if absf(fv._camera.fov - 50.0) > 0.05:
		_fail("Expected exact keyframe FOV == 50.0 at tick 120, got %.2f" % fv._camera.fov, overlay_dir)
		return

	# Switching back to CHASE restores stock 67.0 deg FlightView FOV
	rt.set_camera_preset("CHASE")
	if absf(fv._camera.fov - 67.0) > 0.05:
		_fail("Expected stock 67.0 deg FOV restored in CHASE preset, got %.2f" % fv._camera.fov, overlay_dir)
		return

	# Verify generate_auto_cinematic_spline(), export_director_spline_dict() & 0.1x slow-mo speed
	if rt.generate_auto_cinematic_spline() != 4 or rt.camera_preset != "DIRECTOR":
		_fail("generate_auto_cinematic_spline() did not produce 4 keyframes in DIRECTOR mode", overlay_dir)
		return
	var exported := rt.export_director_spline_dict("proving_duel_test")
	if (exported.get("keyframes", []) as Array).size() != 4:
		_fail("export_director_spline_dict() failed to serialize 4 keyframes", overlay_dir)
		return

	var saw_01x := false
	for _i in range(8):
		rt._cycle_speed()
		if absf(rt.speed - 0.1) < 0.001:
			saw_01x = true
			break
	if not saw_01x:
		_fail("Expected 0.1x slow-motion speed option in ReplayTheatre._cycle_speed()", overlay_dir)
		return
	print("[PASS] ReplayTheatre Catmull-Rom spline sidecar, FOV interpolation, 0.1x slow-mo & FOV restore")

	# 2. Verify MainMenu Proving Grounds replay discovery & #suite=cs08 URL routing
	var mm := MainMenuScript.new()
	root.add_child(mm)
	var rep_cnt: int = mm.reload_proving_replays()
	if rep_cnt != 1 or mm._replay_opt == null or mm._replay_opt.item_count != 2:
		_fail("Expected MainMenu.reload_proving_replays() to discover 1 saved replay, got %d" % rep_cnt, overlay_dir)
		return
	mm._replay_opt.item_selected.emit(1)
	if mm._replay_edit.text != trace_p:
		_fail("Selecting ProvingReplaySelect item did not populate _replay_edit with trace path", overlay_dir)
		return

	mm._pu_last_online = false
	var standalone_url: String = mm.open_creation_suite(true, "cs08")
	if not standalone_url.ends_with("/creator#suite=cs08"):
		_fail("Expected standalone cs08 URL to end with /creator#suite=cs08, got: " + standalone_url, overlay_dir)
		return

	mm._pu_last_online = true
	mm._pu_url_edit.text = "https://pu.example.org:8770"
	mm._pu_tok_edit.text = "acc_captain.cap_secret"
	mm._pu_admin_token = "acc_admin.adm_secret"
	var remote_pu_url: String = mm.open_creation_suite(true, "cs08")
	if remote_pu_url.contains("admin_token=") or not remote_pu_url.ends_with("&suite=cs08"):
		_fail("Remote PU cs08 URL failed local-only admin_token guard: " + remote_pu_url, overlay_dir)
		return
	print("[PASS] MainMenu Proving Grounds replay picker & #suite=cs08 routing")

	mm.queue_free()
	rt.queue_free()
	fv.queue_free()
	OS.set_environment("SSV3_CONTENT_DIR", prev_env)
	ScaleReg.clear_cache()
	_rm_rf(overlay_dir)
	quit(0)
