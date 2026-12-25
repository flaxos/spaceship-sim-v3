extends SceneTree
## UAT-02 Headless Godot Test: Guided UAT Checklist Drawer & Session Export (ADR-150)

const HelmScene := preload("res://helm.tscn")

var _passed := 0
var _failed := 0


func _check(cond: bool, msg: String) -> void:
	if cond:
		_passed += 1
		print("[PASS] " + msg)
	else:
		_failed += 1
		push_error("[FAIL] " + msg)
		print("[FAIL] " + msg)


func _init() -> void:
	call_deferred("_run")


func _run() -> void:
	root.size = Vector2i(1280, 760)
	await process_frame
	var helm := HelmScene.instantiate()
	root.add_child(helm)
	helm.set_process(false)
	await process_frame
	await process_frame

	helm._main_menu.settings_panel.set_palette("HIGH_CONTRAST")
	helm._main_menu.settings_panel.set_ui_scale(1.45)
	helm._cic_holotable.visible = true
	helm._cic_holotable.set_persistent_mode(true)
	helm._layout_cic_panels()
	await process_frame
	await process_frame

	var op: Control = helm._cic_holotable.orbital_panel
	var uat_btn: Button = op.find_child("PuUatChecklistBtn", true, false) as Button
	var cl: CanvasLayer = helm._uat_checklist
	var fb: CanvasLayer = helm._uat_feedback

	_check(uat_btn != null and uat_btn.text == "UAT", "OrbitalTransferPanel exposes PuUatChecklistBtn")
	_check(helm._pu_client != null and helm._pu_client.has_method("submit_uat_session"), "PuClient exposes submit_uat_session")
	_check(cl != null and not cl.is_open(), "UatChecklistDrawer hidden by default")

	# Alt+F11 toggles checklist cleanly without exiting ORBITAL context
	var ev := InputEventKey.new()
	ev.pressed = true
	ev.keycode = KEY_F11
	ev.alt_pressed = true
	helm._input(ev)
	_check(cl.is_open(), "Alt+F11 opens UatChecklistDrawer")

	# Auto-detect from context
	cl.update_from_context({"signed_in": true, "ship_id": "hesper_01", "has_candidates": true})
	await process_frame
	var b01_card: Control = cl.find_child("UatClCard_UAT-B01", true, false) as Control
	var b01_lbls: Array = b01_card.find_children("*", "Label", true, false) if b01_card != null else []
	var saw_auto := false
	for lv in b01_lbls:
		if "AUTO-DETECTED" in (lv as Label).text:
			saw_auto = true
	_check(saw_auto, "Auto-detection badge appears for UAT-B01")

	# Click PASS on UAT-B01 and FLAG ISSUE on UAT-B03 (prefills UatFeedbackOverlay step input!)
	var pass_b01: Button = cl.find_child("UatPassBtn_UAT-B01", true, false) as Button
	pass_b01.pressed.emit()
	await process_frame
	var prog_lbl: Label = cl.find_child("UatClProgressLabel", true, false) as Label
	_check("1/14 PASS" in prog_lbl.text, "Progress updates on PASS: " + prog_lbl.text)

	var flag_b03: Button = cl.find_child("UatFlagBtn_UAT-B03", true, false) as Button
	flag_b03.pressed.emit()
	await process_frame
	var step_inp: LineEdit = fb.find_child("UatFbStepInput", true, false) as LineEdit
	_check(fb.is_pick_mode() and step_inp.text == "UAT-B03", "FLAG ISSUE opens pin mode with UAT-B03 prefilled")
	fb.cancel_pick_mode()

	# Export local session report to isolated temp dir
	var tmp_dir := "/tmp/uat02_godot_test_%d" % Time.get_ticks_usec()
	var saved: Dictionary = cl.export_report(tmp_dir)
	_check(bool(saved.get("ok", false)), "export_report writes session JSON and markdown cleanly")
	var mp := str(saved.get("report_md", ""))
	var jp := str(saved.get("report_json", ""))
	_check(FileAccess.file_exists(mp) and FileAccess.file_exists(jp), "Session report files exist")
	var mf := FileAccess.open(mp, FileAccess.READ)
	var mtxt := mf.get_as_text() if mf != null else ""
	if mf != null:
		mf.close()
	_check("UAT-B01" in mtxt and "**PASS**" in mtxt and "**FLAGGED**" in mtxt, "Markdown report captures PASS and FLAGGED steps")
	if FileAccess.file_exists(mp):
		DirAccess.remove_absolute(mp)
	if FileAccess.file_exists(jp):
		DirAccess.remove_absolute(jp)
	DirAccess.remove_absolute(tmp_dir.path_join("sessions"))
	DirAccess.remove_absolute(tmp_dir)

	var min_sz: Vector2 = op.get_combined_minimum_size()
	_check(min_sz.x <= 1280.0 and min_sz.y <= 760.0, "OrbitalTransferPanel with UAT button fits 1280x760 @ 1.45x: %s" % [str(min_sz)])

	print("UAT-02 Godot UI: %d/%d checks passed (%d failed)" % [_passed, _passed + _failed, _failed])
	quit(0 if _failed == 0 else 1)
