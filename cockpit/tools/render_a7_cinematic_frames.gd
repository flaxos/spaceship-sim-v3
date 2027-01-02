extends SceneTree
## Living Sol A7 Gameplay-Derived Cinematic Frame Renderer.
## Renders raw PNG frames from an isolated CS-08 Proving Grounds JSONL replay using
## existing FlightView + ReplayTheatre REPLAY_DIRECTOR Catmull-Rom camera splines
## with presentation-only HUD suppression (`instruments.visible = false`).
##
## Environment inputs:
##   A7_REPLAY_PATH    - Absolute path to isolated .jsonl replay file
##   A7_SHOT_LIST      - Absolute path to shot_list.json
##   A7_MANIFEST_KEY   - Key inside shot_list.json (e.g. proof_3shot_manifest | full_6shot_manifest)
##   A7_OUT_DIR        - Output directory on tmpfs (/dev/shm/...) for frame_%05d.png
##   A7_REPORT_PATH    - Optional JSON report output path
##   A7_KEYSTILLS_DIR  - Optional directory to copy 1 representative still per shot

const FlightViewScript = preload("res://flight_view.gd")
const ReplayTheatreScript = preload("res://replay_theatre.gd")


func _initialize() -> void:
	call_deferred("_run")


func _load_json(path: String) -> Variant:
	var f := FileAccess.open(path, FileAccess.READ)
	if f == null:
		return null
	var txt := f.get_as_text()
	f.close()
	var jp := JSON.new()
	if jp.parse(txt) != OK:
		return null
	return jp.data


func _run() -> void:
	var replay_path := OS.get_environment("A7_REPLAY_PATH")
	var shot_list_path := OS.get_environment("A7_SHOT_LIST")
	var manifest_key := OS.get_environment("A7_MANIFEST_KEY")
	var out_dir := OS.get_environment("A7_OUT_DIR")
	var report_path := OS.get_environment("A7_REPORT_PATH")
	var stills_dir := OS.get_environment("A7_KEYSTILLS_DIR")

	if replay_path.is_empty() or shot_list_path.is_empty() or manifest_key.is_empty() or out_dir.is_empty():
		push_error("Missing required A7_* environment variables")
		quit(2)
		return

	DirAccess.make_dir_recursive_absolute(out_dir)
	if not stills_dir.is_empty():
		DirAccess.make_dir_recursive_absolute(stills_dir)

	var spec_v: Variant = _load_json(shot_list_path)
	if not (spec_v is Dictionary):
		push_error("Invalid shot_list JSON: " + shot_list_path)
		quit(2)
		return
	var spec: Dictionary = spec_v
	var manifest_v: Variant = spec.get(manifest_key)
	if not (manifest_v is Dictionary):
		push_error("Missing manifest key: " + manifest_key)
		quit(2)
		return
	var manifest: Dictionary = manifest_v
	var backdrop_body: Dictionary = spec.get("backdrop_planetoid", {}) if (spec.get("backdrop_planetoid") is Dictionary) else {}

	var view: Node3D = FlightViewScript.new()
	root.add_child(view)
	var rt: PanelContainer = ReplayTheatreScript.new()
	root.add_child(rt)
	rt.bind_view(view)
	await process_frame
	await process_frame

	var loaded: bool = bool(rt.load_trace(replay_path))
	if not loaded or rt.rows.is_empty():
		push_error("Failed to load replay trace: " + replay_path)
		quit(3)
		return

	# Presentation-only setup: omniscient multi-ship tracks, DIRECTOR camera, zero HUD chrome
	rt.truth_mode = true
	rt.photo_mode = true
	rt.visible = false
	rt.playing = false
	if view.get("instruments") != null:
		view.instruments.visible = false
	view.camera_mode = "REPLAY_DIRECTOR"

	# Build tick -> row index lookup once
	var tick_to_row: Dictionary = {}
	var max_row_idx: int = int(rt.rows.size()) - 1
	for i in range(int(rt.rows.size())):
		var sn: Dictionary = rt.rows[i].get("snapshot", {})
		var t_i := int(sn.get("tick", i))
		if not tick_to_row.has(t_i):
			tick_to_row[t_i] = i

	var shots: Array = manifest.get("shots", [])
	var frame_idx := 0
	var frame_ms: Array[float] = []
	var shot_stats: Array[Dictionary] = []
	var is_headless := (DisplayServer.get_name() == "headless")
	var vp_size := root.get_viewport().get_visible_rect().size

	for s_idx in range(shots.size()):
		var sh: Dictionary = shots[s_idx]
		var shot_id := str(sh.get("shot_id", "shot_%02d" % (s_idx + 1)))
		var subj := str(sh.get("subject_ship_id", "alpha_lead"))
		var t0 := int(sh.get("start_tick", 0))
		var t1 := int(sh.get("end_tick", t0 + 120))
		var n_frames := maxi(1, int(sh.get("frames", 120)))
		var shake_m := float(sh.get("shake_m", 0.0))
		var kfs: Array = sh.get("keyframes", [])

		rt.subject_ship_id = subj
		rt.import_director_spline_dict({"keyframes": kfs})
		rt.set_camera_preset("DIRECTOR")
		var still_frame_local := int(n_frames / 2)
		var first_global := frame_idx

		for f_local in range(n_frames):
			var frac := float(f_local) / float(maxi(1, n_frames - 1))
			var tick_f := lerpf(float(t0), float(t1), frac)
			var tick_i := clampi(int(round(tick_f)), 0, max_row_idx)
			var row_idx := int(tick_to_row.get(tick_i, clampi(tick_i, 0, max_row_idx)))
			var row: Dictionary = rt.rows[row_idx]
			var snap: Dictionary = rt.build_display_snapshot(row)

			# Inject presentation-only sunlit ringed planetoid into display copy if arena lacks gravity_sources
			if not backdrop_body.is_empty():
				var gs_v: Variant = snap.get("gravity_sources")
				if not (gs_v is Array) or (gs_v as Array).is_empty():
					snap["gravity_sources"] = [backdrop_body]

			var cam_pose: Dictionary = rt.evaluate_director_spline(tick_f)
			if shake_m > 0.0:
				var off_v: Vector3 = cam_pose["offset_m"]
				var t_sh := float(frame_idx) * 0.63
				cam_pose["offset_m"] = off_v + Vector3(
					sin(t_sh * 2.7) * shake_m,
					cos(t_sh * 3.4) * shake_m * 0.75,
					sin(t_sh * 1.9 + 1.1) * shake_m * 0.5
				)
			view.camera_mode = "REPLAY_DIRECTOR"
			view.replay_director_pose = cam_pose

			var p_arr: Array = snap.get("position_m", [0.0, 0.0, 0.0])
			var b_arr: Array = snap.get("beacon_position_m", [0.0, 0.0, 0.0])
			var v_arr: Array = snap.get("relative_velocity_mps", snap.get("velocity_mps", [0.0, 0.0, 0.0]))
			var q_arr: Array = snap.get("q", [1.0, 0.0, 0.0, 0.0])
			var q := Quaternion(float(q_arr[1]), float(q_arr[2]), float(q_arr[3]), float(q_arr[0])).normalized()
			var pose := {
				"position": Vector3(float(p_arr[0]), float(p_arr[2]), -float(p_arr[1])),
				"beacon": Vector3(float(b_arr[0]), float(b_arr[2]), -float(b_arr[1])),
				"relative_velocity": Vector3(float(v_arr[0]), float(v_arr[2]), -float(v_arr[1])),
				"orientation": q,
			}

			var t_us0 := Time.get_ticks_usec()
			view.show_flight(pose, snap, {
				"online": true, "stale": false,
				"action": "A7_DIRECTOR", "source": "REPLAY",
				"demand": {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]},
				"mapping": "A7", "activity": "CINEMATIC",
			})
			await process_frame
			if not is_headless:
				await RenderingServer.frame_post_draw
				var img := root.get_viewport().get_texture().get_image()
				if img != null:
					var fp := out_dir.path_join("frame_%05d.jpg" % frame_idx)
					img.save_jpg(fp, 0.95)
					if not stills_dir.is_empty() and f_local == still_frame_local:
						img.save_png(stills_dir.path_join(shot_id + ".png"))
			var dt_ms := float(Time.get_ticks_usec() - t_us0) / 1000.0
			frame_ms.append(dt_ms)
			frame_idx += 1

		shot_stats.append({
			"shot_id": shot_id,
			"subject_ship_id": subj,
			"start_tick": t0,
			"end_tick": t1,
			"frames": n_frames,
			"first_frame": first_global,
			"last_frame": frame_idx - 1,
		})

	frame_ms.sort()
	var n_ms := frame_ms.size()
	var avg_ms := 0.0
	for m in frame_ms:
		avg_ms += m
	avg_ms /= float(maxi(1, n_ms))
	var p95_ms := frame_ms[mini(n_ms - 1, int(n_ms * 0.95))] if n_ms > 0 else 0.0

	var summary := {
		"ok": true,
		"manifest_id": str(manifest.get("manifest_id", manifest_key)),
		"manifest_key": manifest_key,
		"renderer": DisplayServer.get_name(),
		"gpu": RenderingServer.get_video_adapter_name(),
		"resolution": [int(vp_size.x), int(vp_size.y)],
		"frames_rendered": frame_idx,
		"avg_frame_ms": snappedf(avg_ms, 0.01),
		"p95_frame_ms": snappedf(p95_ms, 0.01),
		"shots": shot_stats,
	}
	if not report_path.is_empty():
		var rf := FileAccess.open(report_path, FileAccess.WRITE)
		if rf != null:
			rf.store_string(JSON.stringify(summary, "  "))
			rf.close()
	print("A7_RENDER_OK " + JSON.stringify(summary))
	quit(0)
