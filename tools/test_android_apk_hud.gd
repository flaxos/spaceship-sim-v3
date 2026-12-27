extends SceneTree
## Host-side smoke test using the Android APK's exported Godot resources.


func _initialize() -> void:
	call_deferred("_run")


func _fail(message: String) -> void:
	push_error("Packaged Android HUD: " + message)
	quit(1)


func _run() -> void:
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
	if labels != ["Cockpit", "Orbital", "Voyage", "Trade", "Mining", "Service", "Career", "Events", "Connect", "MENU"]:
		_fail("unexpected navigation: %s" % [labels])
		return

	bar.get_child(0).pressed.emit()
	var marker := hud.find_child("MobileBuildVersion", true, false) as Label
	var expected := "Android " + OS.get_environment("SSV3_EXPECTED_ANDROID_VERSION")
	if marker == null or marker.text != expected or marker.text != "Android " + version or not marker.is_visible_in_tree():
		_fail("visible cockpit version does not match the Android manifest")
		return

	bar.get_child(1).pressed.emit()
	await process_frame
	await process_frame
	var workspace: Node = hud.get("_workspace")
	var map: Control = workspace.get("_map_canvas") if workspace != null else null
	if map == null or not map.is_visible_in_tree() or hud.get_drawer_rect().size.x < 747 or map.size.y < 180:
		_fail("Orbital did not open the full-width map")
		return
	print("APK_MOBILE_HUD_OK %s map=%s page=%s tabs=%s" % [version, map.size, hud.get_drawer_rect().size, labels])
	quit()
