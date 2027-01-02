extends SceneTree
## Host-side smoke test using the Android APK's exported Godot resources.


func _initialize() -> void:
	call_deferred("_run")


func _fail(message: String) -> void:
	push_error("Packaged Android HUD: " + message)
	quit(1)


func _tap(button: Button) -> void:
	var position := root.get_final_transform() * (button.get_global_transform_with_canvas() * (button.size * 0.5))
	for pressed in [true, false]:
		var event := InputEventScreenTouch.new()
		event.position = position
		event.pressed = pressed
		Input.parse_input_event(event)
		Input.flush_buffered_events()
		await process_frame
	await process_frame


func _run() -> void:
	root.size = Vector2i(844, 390)
	root.content_scale_size = Vector2i(844, 390)
	root.content_scale_mode = Window.CONTENT_SCALE_MODE_CANVAS_ITEMS
	var version := str(ProjectSettings.get_setting("application/config/version", ""))
	var entry := str(ProjectSettings.get_setting("application/run/main_scene", ""))
	if entry != "res://helm.tscn" or change_scene_to_file(entry) != OK:
		_fail("expected the Helm launcher scene")
		return
	for frame in range(8):
		await process_frame
		if current_scene != null:
			break
	if current_scene == null:
		_fail("Helm scene did not start")
		return
	var hud: Node = current_scene.get("_mobile_hud")
	if hud == null:
		_fail("Helm did not attach the mobile HUD")
		return

	hud.set_viewport_size_override(Vector2(844, 390))
	hud.set_safe_inset_override(48, 8, 48, 12)
	var bar := hud.find_child("MobileTopBar", true, false)
	var labels: Array[String] = []
	if bar != null:
		for button in bar.get_children():
			labels.append(button.text)
	if labels != ["Cockpit", "Orbital", "Pages · Connect"]:
		_fail("unexpected navigation: %s" % [labels])
		return

	await process_frame
	await process_frame
	if not hud.find_child("MobileConnectPanel", true, false).is_visible_in_tree():
		_fail("normal entry did not show Connect")
		return
	await _tap(bar.get_child(0))
	var marker := hud.find_child("MobileBuildVersion", true, false) as Label
	var expected := "Android " + OS.get_environment("SSV3_EXPECTED_ANDROID_VERSION")
	if marker == null or marker.text != expected or marker.text != "Android " + version or not marker.is_visible_in_tree():
		_fail("visible cockpit version does not match the Android manifest")
		return

	await _tap(bar.get_child(1))
	await process_frame
	await process_frame
	var workspace: Node = hud.get("_workspace")
	var map: Control = workspace.get("_map_canvas") if workspace != null else null
	if map == null or not map.is_visible_in_tree() or hud.get_drawer_rect().size.x < 747 or map.size.y < 180:
		_fail("Orbital did not open the full-width map")
		return
	var map_sz: Vector2 = map.size
	var page_rect: Rect2 = hud.get_drawer_rect()
	var page_sz: Vector2 = page_rect.size
	await _tap(bar.get_child(2))
	await process_frame
	var events_btn := hud.find_child("MobilePage_CRISES", true, false) as Button
	if events_btn == null or not events_btn.is_visible_in_tree():
		_fail("Pages picker did not expose Events & Comms")
		return
	await _tap(events_btn)
	await process_frame
	var comms_box := workspace.find_child("PuCommsDeckBox", true, false) as Control
	if comms_box == null or not comms_box.is_visible_in_tree():
		_fail("Events deck did not render PuCommsDeckBox in packaged APK")
		return
	print("APK_MOBILE_HUD_OK %s map=%s page=%s tabs=%s comms=ok" % [version, map_sz, page_sz, labels])
	quit()
