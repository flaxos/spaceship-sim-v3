extends SceneTree
const Labels = preload("res://readout_labels.gd")
const Rails = preload("res://theme/layout_rails.gd")
var failures: Array[String] = []
func check(ok: bool, message: String) -> void:
	if not ok:
		failures.append(message)
func _initialize() -> void:
	call_deferred("run")
func run() -> void:
	check(Labels.text("tutorial_01") == "Flight training", "Tutorial has a player title")
	check(Labels.text("TARGET_REL") == "Target relative", "Reference frame is readable")
	check(Labels.text("GOTO_TARGET") == "Approach target", "Assist mode is readable")
	check(Labels.text("FLIP") == "Turning to brake", "Assist phase explains intent")
	check(Labels.text("approach_beacon") == "Approach beacon", "Destination is readable")
	check(Labels.text("cargo_pod") == "Cargo Pod", "Unknown identifiers have a readable fallback")
	var nav = load("res://helm_nav_panel.gd").new()
	root.add_child(nav)
	for dimensions in [Vector2i(1280,760), Vector2i(1920,1080)]:
		root.size = dimensions
		await process_frame
		nav.update_state({"epoch":"check", "revision":dimensions.x, "heading_deg":90, "pitch_deg":-15})
		check("Heading 090" in nav._att_lbl.text and "Pitch -15" in nav._att_lbl.text, "Heading and pitch carry full labels")
		check(nav.get_combined_minimum_size().x < 300, "Navigation remains within the compact rail")
		for shakedown in [false, true]:
			var inset: Rect2 = Rails.compute_layout(Vector2(dimensions)).orientation_pip
			var origin := Rails.alert_origin(Vector2(dimensions), shakedown, inset)
			check(not Rect2(origin,Vector2(310,48)).intersects(inset), "Alert stack clears the visible inset")
			check(Rails.alert_origin(Vector2(dimensions), shakedown).y == (228 if shakedown else 136), "Hidden inset preserves alert placement")
		print("readout checks at ",root.get_visible_rect().size," navigation minimum ",nav.get_combined_minimum_size())
	nav.queue_free()
	await process_frame
	for message in failures:
		push_error(message)
	if failures.is_empty():
		print("test_readout_clarity: all checks passed")
	quit(0 if failures.is_empty() else 1)
