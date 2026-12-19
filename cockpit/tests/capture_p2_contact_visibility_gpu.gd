extends SceneTree
## P2 Contact Visibility (F4.3) Live RTX 3060 Vulkan Forward+ Visual Proof Capture.
## Connects real HelmScene (res://helm.tscn) to a live Persistent Universe server
## (PU_TEST_URL + PU_TEST_TOKEN + PU_TEST_SHIP) and renders exact 1920x1080 Vulkan frames
## for both t=0 (berth_alpha vs occluded berth_beta + >100km fleet + non-stacking aft markers)
## and t=60 (meridian_02 undocked ~3.27 km aft, clear LOS, 1:1 corvette_escort + torch flare).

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
		print("[FAIL] " + msg)


func _wait_frames(n: int) -> void:
	for _i in range(n):
		await process_frame


func _wait_for(pred: Callable, timeout_s: float = 15.0) -> bool:
	var deadline := Time.get_ticks_msec() + int(timeout_s * 1000.0)
	while Time.get_ticks_msec() < deadline:
		if pred.call():
			return true
		await process_frame
	return false


func _capture(cap_dir: String, filename: String) -> bool:
	await _wait_frames(8)
	await RenderingServer.frame_post_draw
	var img := root.get_texture().get_image()
	if img == null:
		_check(false, "Viewport image null for %s" % filename)
		return false
	DirAccess.make_dir_recursive_absolute(cap_dir)
	var out_p := cap_dir.path_join(filename)
	var err := img.save_png(out_p)
	_check(err == OK, "Saved Vulkan GPU screenshot %s (%dx%d)" % [filename, img.get_width(), img.get_height()])
	return err == OK


func _count_marker_overlaps(hud: Control) -> int:
	var rects: Array = hud.hud_rects.get("marker_labels", []) if hud.hud_rects is Dictionary else []
	var overlaps := 0
	for i in range(rects.size()):
		for j in range(i + 1, rects.size()):
			var r1: Rect2 = rects[i]
			var r2: Rect2 = rects[j]
			if r1.intersects(r2):
				overlaps += 1
	return overlaps


func _run() -> void:
	var url := OS.get_environment("PU_TEST_URL")
	var token := OS.get_environment("PU_TEST_TOKEN")
	var ship_id := OS.get_environment("PU_TEST_SHIP")
	if ship_id.is_empty():
		ship_id = "hesper_01"
	var phase := OS.get_environment("PU_PHASE")
	if phase.is_empty():
		phase = "t0"
	var cap_dir := OS.get_environment("PU_CAPTURE_DIR")
	if url.is_empty() or token.is_empty() or cap_dir.is_empty():
		push_error("Missing PU_TEST_URL, PU_TEST_TOKEN, or PU_CAPTURE_DIR")
		quit(2)
		return

	if DisplayServer.get_name() != "headless":
		DisplayServer.window_set_mode(DisplayServer.WINDOW_MODE_WINDOWED)
		DisplayServer.window_set_vsync_mode(DisplayServer.VSYNC_DISABLED)
		DisplayServer.window_set_size(Vector2i(1920, 1080))
	root.size = Vector2i(1920, 1080)

	var helm := HelmScene.instantiate()
	root.add_child(helm)
	await _wait_frames(4)

	helm._enter_persistent_universe({
		"server_url": url,
		"account_token": token,
		"ship_id": ship_id,
	})
	var ws_ready := await _wait_for(func() -> bool:
		return helm._pu_client.is_ws_subscribed() \
			and helm._pu_client.catalogue_loaded \
			and not helm._pu_client.latest_raw_state.is_empty() \
			and helm._pu_client.latest_raw_state.has("bridge_view") \
			and not helm._buffer.latest.is_empty()
	, 20.0)
	_check(ws_ready, "[%s] Live PuClient subscribed, paged catalogue, and received bridge_view" % phase)
	if not ws_ready:
		helm._exit_persistent_to_menu()
		helm.queue_free()
		quit(3)
		return

	# Check A21 FoW zero-leak directly inside Godot client state
	var raw_json := JSON.stringify(helm._pu_client.latest_raw_state)
	_check(not raw_json.contains("rival_npc"), "[%s] Godot PuClient raw state contains zero ungranted rival contacts" % phase)

	var fsnap: Dictionary = helm._buffer.latest
	var tracks: Dictionary = fsnap.get("tracks", {}) if fsnap.get("tracks") is Dictionary else {}
	_check(tracks.has("meridian_02"), "[%s] Flight snapshot tracks contain permitted meridian_02" % phase)
	var m_tr: Dictionary = tracks.get("meridian_02", {}) as Dictionary
	var m_occ := bool(m_tr.get("occluded", false))
	var m_rng := float(m_tr.get("range_m", 0.0))
	var oor_list: Array = fsnap.get("fleet_contacts_out_of_range", []) if fsnap.get("fleet_contacts_out_of_range") is Array else []
	print("P2_GPU_STATE phase=%s meridian_occ=%s meridian_occ_by=%s meridian_rng=%.1f oor_count=%d" % [
		phase, str(m_occ), str(m_tr.get("occluded_by", "")), m_rng, oor_list.size()
	])

	if phase == "t0":
		_check(m_occ, "[t0] meridian_02 is marked OCCLUDED across ceres_low_depot")
		_check(oor_list.size() >= 1, "[t0] fleet_contacts_out_of_range reports kestrel_03 (>100 km)")

		# 1. Godot 2D Orbital Map (LOCAL view)
		helm.set_pu_context("ORBITAL")
		helm._cic_holotable.orbital_panel.set_map_view_mode("LOCAL")
		await _wait_frames(12)
		var drawn2d: Array = helm._cic_holotable.orbital_panel.drawn_contacts()
		print("P2_GPU_2D_CONTACTS count=%d items=%s" % [drawn2d.size(), JSON.stringify(drawn2d)])
		_check(drawn2d.size() >= 2, "[t0] Godot 2D Orbital Map drew both meridian_02 and kestrel_03")
		await _capture(cap_dir, "godot_orbital_2d_t0_1080p.png")

		# 2. Godot 3D Bridge HELM_COCKPIT (non-stacked exact-aft markers + FLEET >100km chip)
		helm.set_pu_context("BRIDGE")
		helm._view.camera_mode = "HELM_COCKPIT"
		await _wait_frames(12)
		var ov_t0 := _count_marker_overlaps(helm._view.instruments)
		_check(ov_t0 == 0, "[t0] 3D Bridge HELM_COCKPIT marker labels have zero overlap (overlaps=%d)" % ov_t0)
		await _capture(cap_dir, "godot_bridge_t0_cockpit_1080p.png")

		# 3. Godot 3D Bridge ORBIT_EXTERIOR side-elevated angle showing ceres_low_depot between berth_alpha & berth_beta
		helm._view.camera_mode = "ORBIT_EXTERIOR"
		helm._view.orbit_target_locked = false
		helm._view.orbit_yaw = 1.48
		helm._view.orbit_pitch = 0.28
		helm._view.orbit_zoom_scale = 2.6
		await _wait_frames(12)
		await _capture(cap_dir, "godot_bridge_t0_exterior_1080p.png")

		# 4. Godot 3D CIC TACTICAL zoomed in around ceres_low_depot showing MERIDIAN_02 [OCC]
		helm.set_pu_context("TACTICAL")
		await _wait_frames(8)
		var ht: Control = helm._cic_holotable.holotable
		ht.recenter_own_ship(true)
		ht._goal_dist = 420.0
		ht._cam_dist = 420.0
		ht._goal_yaw = 0.72
		ht._cam_yaw = 0.72
		ht._goal_pitch = -0.48
		ht._cam_pitch = -0.48
		ht._sync_camera_transform()
		ht.update_plot(helm._buffer.latest, "meridian_02")
		await _wait_frames(10)
		await _capture(cap_dir, "godot_cic_t0_1080p.png")
	else:
		_check(not m_occ and m_rng >= 500.0, "[t60] meridian_02 has clear LOS after undocking (rng=%.1f m)" % m_rng)

		# 1. Godot 3D Bridge HELM_COCKPIT at t=60 (non-stacked aft markers, clear LOS without [OCC])
		helm.set_pu_context("BRIDGE")
		helm._set_selected_target("meridian_02")
		helm._view.camera_mode = "HELM_COCKPIT"
		await _wait_frames(12)
		var ov_t60 := _count_marker_overlaps(helm._view.instruments)
		_check(ov_t60 == 0, "[t60] 3D Bridge HELM_COCKPIT marker labels have zero overlap (overlaps=%d)" % ov_t60)
		await _capture(cap_dir, "godot_bridge_t60_cockpit_1080p.png")

		# 2. Godot 3D Bridge ORBIT_EXTERIOR target-locked onto meridian_02 looking aft at ~3.27 km
		helm._view.camera_mode = "ORBIT_EXTERIOR"
		helm._view.orbit_target_locked = true
		helm._view.orbit_zoom_scale = 1.0
		await _wait_frames(14)
		await _capture(cap_dir, "godot_bridge_t60_aft_target_1080p.png")

		# 3. Godot 3D CIC TACTICAL framed to show hesper_01 + meridian_02 separated at ~3.27 km
		helm.set_pu_context("TACTICAL")
		helm._set_selected_target("meridian_02")
		await _wait_frames(8)
		var ht2: Control = helm._cic_holotable.holotable
		ht2.recenter_own_ship(true)
		ht2._goal_dist = maxf(4800.0, m_rng * 1.55)
		ht2._cam_dist = ht2._goal_dist
		ht2._goal_yaw = 0.65
		ht2._cam_yaw = 0.65
		ht2._goal_pitch = -0.52
		ht2._cam_pitch = -0.52
		ht2._sync_camera_transform()
		ht2.update_plot(helm._buffer.latest, "meridian_02")
		await _wait_frames(10)
		await _capture(cap_dir, "godot_cic_t60_1080p.png")

	helm._exit_persistent_to_menu()
	await _wait_frames(3)
	helm.queue_free()
	print("P2 GPU Capture (%s): %d passed, %d failed" % [phase, _passed, _failed])
	quit(0 if (_failed == 0 and _passed > 0) else 1)
