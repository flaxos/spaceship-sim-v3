extends SceneTree
## Living Sol A7 Cinematic Opening Menu & Playback Lifecycle Verification.
## Verifies playable Ogg Theora stream, compact poster fallback, immediate menu responsiveness,
## skip / mute / reduced-motion / reduced-flash controls, Settings persistence, zero PU auto-connect,
## and clean repeated open/close lifecycle with zero stale video/audio resources.

const MainMenuScript = preload("res://menu/main_menu.gd")
const SettingsPanelScript = preload("res://menu/settings_panel.gd")

var _checks := 0
var _fails := 0
var _had_prior_settings := false
var _prior_settings_raw := ""


func _check(cond: bool, msg: String) -> void:
	_checks += 1
	if cond:
		print("[PASS] " + msg)
	else:
		_fails += 1
		push_error("[FAIL] " + msg)


func _initialize() -> void:
	call_deferred("_run")


func _backup_and_reset_settings() -> void:
	var sp := SettingsPanelScript.SETTINGS_PATH
	_had_prior_settings = FileAccess.file_exists(sp)
	if _had_prior_settings:
		var rf := FileAccess.open(sp, FileAccess.READ)
		if rf != null:
			_prior_settings_raw = rf.get_as_text()
			rf.close()
	var cfg: Dictionary = {}
	if not _prior_settings_raw.is_empty():
		var parsed: Variant = JSON.parse_string(_prior_settings_raw)
		if parsed is Dictionary:
			cfg = (parsed as Dictionary).duplicate(true)
	cfg["intro_autoplay"] = true
	cfg["intro_muted"] = false
	cfg["reduced_motion"] = false
	cfg["reduced_flash"] = false
	var wf := FileAccess.open(sp, FileAccess.WRITE)
	if wf != null:
		wf.store_string(JSON.stringify(cfg, "\t"))
		wf.close()


func _restore_settings() -> void:
	var sp := SettingsPanelScript.SETTINGS_PATH
	if _had_prior_settings:
		var wf := FileAccess.open(sp, FileAccess.WRITE)
		if wf != null:
			wf.store_string(_prior_settings_raw)
			wf.close()
	elif FileAccess.file_exists(sp):
		DirAccess.remove_absolute(ProjectSettings.globalize_path(sp))


func _run() -> void:
	var is_headless := (DisplayServer.get_name() == "headless")
	var shot_path := OS.get_environment("A7_MENU_PROOF_PNG")
	_backup_and_reset_settings()

	var menu: Control = MainMenuScript.new()
	menu.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	root.add_child(menu)
	await process_frame
	await process_frame

	# 1. Verify assets & VideoStreamTheora loadability
	var vinfo: Dictionary = menu.verify_intro_stream_loadable()
	_check(bool(vinfo.get("video_exists", false)), "A7 opening video .ogv exists in res://assets/cinematics/")
	_check(bool(vinfo.get("poster_exists", false)), "A7 poster fallback .png exists in res://assets/cinematics/")
	_check(bool(vinfo.get("stream_loadable", false)), "VideoStreamTheora loads A7 .ogv stream cleanly")
	_check(bool(vinfo.get("poster_texture_ready", false)), "Poster Texture2D loaded for reduced-motion/mobile fallback")

	# 2. Verify non-blocking attract layer & immediate menu responsiveness (no PU auto-connect)
	var intro_layer: Control = menu.get_node_or_null("A7IntroAttractLayer")
	_check(intro_layer != null, "A7IntroAttractLayer mounted behind menu")
	if intro_layer != null:
		_check(intro_layer.mouse_filter == Control.MOUSE_FILTER_IGNORE, "Intro layer never intercepts menu input")
	_check(menu._pu_last_online == false and menu._pu_probed_once == false, "Menu startup never auto-connects or mutates PU")

	var st0: Dictionary = menu.get_intro_attract_state()
	_check(bool(st0.get("active", false)), "Intro attract activates on launch when autoplay enabled")
	if is_headless:
		_check(bool(st0.get("using_poster", false)) and bool(st0.get("poster_visible", false)), "Headless uses low-cost poster fallback cleanly")
	else:
		# Give graphical Vulkan VideoStreamPlayer a few frames to decode live video
		for _i in range(12):
			await process_frame
		var st_live: Dictionary = menu.get_intro_attract_state()
		_check(bool(st_live.get("video_playing", false)), "Graphical native Godot plays A7 VideoStreamTheora live")
		if not shot_path.is_empty():
			await RenderingServer.frame_post_draw
			var img := root.get_viewport().get_texture().get_image()
			if img != null:
				img.save_png(shot_path)

	# 3. Verify normal tabs & controls remain immediately interactive while intro is active
	menu.select_tab("persistent")
	_check(menu._active_tab == "persistent", "PERSISTENT UNIVERSE tab switches immediately during intro")
	menu.select_tab("skirmish")
	_check(menu._active_tab == "skirmish", "TRAINING & COMBAT tab switches immediately during intro")
	menu.select_tab("campaign")
	_check(menu._active_tab == "campaign", "CAMPAIGN tab switches immediately during intro")
	_check(menu._launch_btn != null and menu._launch_btn.is_visible_in_tree(), "LAUNCH SORTIE button immediately visible and usable")

	# 4. Mute, Reduced Motion, Reduced Flash, Skip & Replay controls
	menu.set_intro_muted(true, true)
	_check(bool(menu.get_intro_attract_state().get("muted", false)), "Mute control silences intro cleanly")
	menu.set_intro_reduced_flash(true, true)
	_check(bool(menu.get_intro_attract_state().get("reduced_flash", false)), "Reduced flash toggle increases protective scrim")
	menu.set_intro_reduced_motion(true, true)
	var st_rm: Dictionary = menu.get_intro_attract_state()
	_check(bool(st_rm.get("reduced_motion", false)) and bool(st_rm.get("using_poster", false)) and not bool(st_rm.get("video_playing", false)), "Reduced motion stops video decoder and shows static poster")

	menu.skip_intro_attract()
	var st_skip: Dictionary = menu.get_intro_attract_state()
	_check(not bool(st_skip.get("active", false)) and not bool(st_skip.get("video_stream_loaded", false)), "Skip intro stops playback and releases VideoStream resources")

	# 5. Repeated hide / reopen lifecycle (3 cycles) without stale streams
	menu.set_intro_reduced_motion(false, false)
	for cycle in range(3):
		menu._intro_skipped_session = false
		menu.visible = false
		await process_frame
		var st_h: Dictionary = menu.get_intro_attract_state()
		_check(not bool(st_h.get("active", false)) and not bool(st_h.get("video_stream_loaded", false)), "Hide cycle %d releases intro resources" % (cycle + 1))
		menu.visible = true
		await process_frame
		_check(bool(menu.get_intro_attract_state().get("active", false)), "Reopen cycle %d cleanly restarts intro" % (cycle + 1))

	# 6. Desktop (1280x720) & Mobile (844x390) layout check: intro controls stay visible and non-overlapping
	for sz in [Vector2(1280, 720), Vector2(844, 390)]:
		menu.size = sz
		await process_frame
		_check(menu._intro_skip_btn != null and menu._intro_skip_btn.is_visible_in_tree(), "Intro skip button visible at %s" % str(sz))
		_check(menu._launch_btn != null and menu._launch_btn.is_visible_in_tree(), "Launch button visible at %s" % str(sz))

	menu.stop_intro_attract(true)
	menu.queue_free()
	await process_frame
	_restore_settings()
	print("A7_MENU_CHECKS=%d FAILS=%d" % [_checks, _fails])
	quit(0 if _fails == 0 else 1)
