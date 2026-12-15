extends SceneTree
## Live RTX 3060 GPU Capture Script for Sprint 79:
## Captures the upgraded 6-LED Dual-VKB HotasWizard with live TRG/PKL/LCK/PDC/CM/CUT illumination
## and updated Sprint 79 solo combat keybind reference.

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


func _run() -> void:
	var out_dir := _parse_arg("--out-dir", "/tmp")
	var mm := MainMenu.new()
	root.add_child(mm)
	await _wait_frames(8)

	mm.open_subpanel("hotas")
	await _wait_frames(8)
	# Illuminate live TRG + LCK + CM LEDs to visually verify all 6 combat button indicators
	mm.hotas_wizard._schematic.active_buttons["trigger"] = true
	mm.hotas_wizard._schematic.active_buttons["lock"] = true
	mm.hotas_wizard._schematic.active_buttons["cm"] = true
	mm.hotas_wizard._schematic.queue_redraw()
	await _wait_frames(8)

	await RenderingServer.frame_post_draw
	var img := root.get_viewport().get_texture().get_image()
	if img == null:
		push_error("Null viewport image")
		quit(1)
		return
	var out_path := out_dir.path_join("s79_hotas_6led_1280x760.png")
	if img.save_png(out_path) != OK:
		push_error("Failed to save " + out_path)
		quit(1)
		return
	print("S79_HOTAS_CAPTURE_OK:", out_path, " ", img.get_width(), "x", img.get_height())
	quit(0)
