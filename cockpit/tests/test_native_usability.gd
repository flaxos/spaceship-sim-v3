extends SceneTree
## Focused window, tutorial defaults and backup terminal placement checks.
var failures: Array[String] = []
func _initialize() -> void:
	call_deferred("run")
func check(ok: bool, message: String) -> void:
	if not ok:
		failures.append(message)
func run() -> void:
	var scene = load("res://helm.tscn").instantiate()
	root.add_child(scene)
	scene.set_process(false)
	await process_frame
	for dimensions in [Vector2i(1280, 760), Vector2i(1920, 1080)]:
		root.size = dimensions
		await process_frame
		check(root.get_visible_rect().size == Vector2(dimensions), "Native viewport must follow window size")
		scene._buffer.latest = {"epoch": "tutorial-" + str(dimensions), "fixture": "tutorial_01"}
		scene._apply_sortie_presentation()
		check(scene._view.instruments.declutter_mode == "TACTICAL", "Tutorial starts with compact flight readings")
		check(not scene._cic_panels_enabled, "Tutorial starts with CIC wings closed")
		scene._handle_dock_action("hud")
		check(scene._view.instruments.declutter_mode == "FULL", "One HUD action expands tutorial details")
		scene._handle_dock_action("cic")
		check(scene._cic_panels_enabled, "One CIC action opens advanced panels")
		scene._apply_sortie_presentation()
		check(scene._view.instruments.declutter_mode == "FULL" and scene._cic_panels_enabled, "Repeated telemetry preserves player choices")
		scene._shipos.show()
		scene._layout_cic_panels()
		scene._sync_cic_panels()
		await process_frame
		check(not scene._helm_nav.visible or not scene._shipos.get_global_rect().intersects(scene._helm_nav.get_global_rect()), "Visible ShipOS and Helm Nav must not overlap")
		print(JSON.stringify({"window": dimensions, "viewport": root.get_visible_rect().size,
			"nav": scene._last_layout.helm_nav, "shipos": scene._last_layout.shipos,
			"nav_visible_with_shipos": scene._helm_nav.visible}))
		scene._shipos.hide()
		scene._sync_cic_panels()
		check(scene._helm_nav.visible, "Closing ShipOS restores Helm Nav")
	scene._buffer.latest = {"epoch": "ordinary-sortie", "fixture": "flight_lab_02"}
	scene._apply_sortie_presentation()
	check(scene._view.instruments.declutter_mode == "FULL" and scene._cic_panels_enabled, "Ordinary sortie retains full default layout")
	scene.queue_free()
	await process_frame
	for message in failures:
		push_error(message)
	if failures.is_empty():
		print("test_native_usability: all checks passed")
	quit(0 if failures.is_empty() else 1)
