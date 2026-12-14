extends SceneTree
## Live RTX 3060 GPU Capture Script for Sprint 76:
## Captures MainMenu (knife_fight_01), SettingsPanel (Display/Resolution/1.45x), and DrydockHangar (Manifest Sync).

const MainMenu = preload("res://menu/main_menu.gd")


func _init() -> void:
	call_deferred("_run")


func _parse_arg(flag: String, default_val: String) -> String:
	var args := OS.get_cmdline_user_args()
	for i in range(args.size() - 1):
		if str(args[i]) == flag:
			return str(args[i + 1])
	return default_val


func _wait_frames(n: int) -> void:
	for _i in range(n):
		await process_frame


func _save_shot(path: String) -> void:
	await RenderingServer.frame_post_draw
	var img := root.get_viewport().get_texture().get_image()
	if img == null:
		push_error("Null viewport image for " + path)
		quit(1)
		return
	var err := img.save_png(path)
	if err != OK:
		push_error("Failed saving PNG %s (err %d)" % [path, err])
		quit(1)
		return
	print("CAPTURED:", path, " ", img.get_width(), "x", img.get_height())


func _run() -> void:
	var out_dir := _parse_arg("--out-dir", "/tmp")
	var tag := _parse_arg("--tag", "1920x1080")
	var scale_mode := _parse_arg("--scale", "1.0")

	var mm := MainMenu.new()
	root.add_child(mm)
	await _wait_frames(8)

	# 1. MainMenu SKIRMISH & DRILLS tab with Valkyrie Pass knife_fight_01 selected
	mm.select_tab("skirmish")
	mm.select_scenario("knife_fight_01")
	await _wait_frames(18)
	await _save_shot(out_dir.path_join("menu_skirmish_knife_fight_%s.png" % tag))

	# 2. SettingsPanel with Display Mode + Window Resolution + 1.45x Scale + 5-Bus Audio Mixer
	mm.open_subpanel("settings")
	mm.settings_panel.set_ui_scale(float(scale_mode))
	if tag == "1920x1080":
		mm.settings_panel.set_display_mode("WINDOWED", false)
		mm.settings_panel.set_resolution("1920x1080", false)
	await _wait_frames(12)
	var vp_sz := root.get_viewport().get_visible_rect().size
	var card_sz: Vector2 = mm.settings_panel._card.size
	print("SETTINGS_GEOM:", tag, " vp=", vp_sz, " card=", card_sz)
	if card_sz.x > vp_sz.x or card_sz.y > vp_sz.y:
		push_error("Settings card overflows viewport: %s > %s" % [str(card_sz), str(vp_sz)])
		quit(1)
		return
	await _save_shot(out_dir.path_join("settings_display_%s.png" % tag))

	# 3. DrydockHangar with Meridian-Class Belt Escort + Guided Interceptor Missile Rack
	mm.open_subpanel("drydock")
	mm.drydock.select_hull("corvette_escort")
	mm.drydock.select_loadout("guided_missile_rack")
	await _wait_frames(18)
	await _save_shot(out_dir.path_join("drydock_meridian_%s.png" % tag))

	print("S76_GPU_CAPTURE_OK:", tag, " manifests=", mm.drydock.manifest_sync_count)
	quit(0)
