extends SceneTree
## UAT-01 Headless Godot Test: Click-to-Pin Feedback Overlay & Local Inbox (ADR-149)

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
	var fb_btn: Button = op.find_child("PuFeedbackBtn", true, false) as Button
	_check(fb_btn != null and fb_btn.text == "BUG / PIN", "OrbitalTransferPanel exposes PuFeedbackBtn")
	_check(helm._pu_client != null and helm._pu_client.has_method("submit_uat_feedback"), "PuClient exposes submit_uat_feedback")

	var ov: CanvasLayer = helm._uat_feedback
	_check(ov != null and not ov.is_pick_mode() and not ov.is_dialog_open(), "UatFeedbackOverlay initialized inactive")

	# Clicking BUG / PIN enters pick mode cleanly
	fb_btn.pressed.emit()
	_check(ov.is_pick_mode(), "PuFeedbackBtn enters pick mode")
	ov.cancel_pick_mode()
	_check(not ov.is_pick_mode(), "cancel_pick_mode exits cleanly")

	# Alt+F12 enters pick mode without toggling CommandPanel (F12)
	var cmd_vis_before: bool = helm._command.visible
	var ev := InputEventKey.new()
	ev.pressed = true
	ev.keycode = KEY_F12
	ev.alt_pressed = true
	helm._input(ev)
	_check(ov.is_pick_mode(), "Alt+F12 enters pick mode")
	_check(helm._command.visible == cmd_vis_before, "Alt+F12 does not toggle CommandPanel")
	ov.cancel_pick_mode()

	# Pinning a Control populates node_path, name, text, and rect
	ov.open_dialog_for_control(fb_btn)
	_check(ov.is_dialog_open(), "open_dialog_for_control opens modal feedback card")
	var target_lbl: Label = ov.find_child("UatFbTargetLabel", true, false) as Label
	_check(target_lbl != null and "PuFeedbackBtn" in target_lbl.text and "BUG / PIN" in target_lbl.text, "Target label identifies pinned control: " + (target_lbl.text if target_lbl != null else ""))

	var note_edit: TextEdit = ov.find_child("UatFbNoteEdit", true, false) as TextEdit
	note_edit.text = "Headless Godot pin verification note"
	var payload: Dictionary = ov.build_payload()
	var el_d: Dictionary = payload.get("element", {})
	_check(str(el_d.get("name", "")) == "PuFeedbackBtn" and str(el_d.get("text", "")) == "BUG / PIN", "Payload captures element name and text")
	_check(el_d.has("rect") and (el_d.get("rect") as Dictionary).has("w"), "Payload captures element rect")

	# Save locally to an isolated temp directory (never touches real user inbox)
	var tmp_dir := "/tmp/uat01_godot_test_%d" % Time.get_ticks_usec()
	var saved: Dictionary = ov.save_local_feedback(payload, tmp_dir)
	_check(bool(saved.get("ok", false)), "save_local_feedback writes JSONL and markdown cleanly")
	var md_path := tmp_dir.path_join("UAT_FEEDBACK_INBOX.md")
	var jl_path := tmp_dir.path_join("inbox.jsonl")
	_check(FileAccess.file_exists(jl_path) and FileAccess.file_exists(md_path), "Inbox JSONL and markdown files created")
	var md_f := FileAccess.open(md_path, FileAccess.READ)
	var md_txt := md_f.get_as_text() if md_f != null else ""
	if md_f != null:
		md_f.close()
	_check("Headless Godot pin verification note" in md_txt, "Saved markdown contains feedback note")
	# Cleanup isolated temp files
	if FileAccess.file_exists(jl_path):
		DirAccess.remove_absolute(jl_path)
	if FileAccess.file_exists(md_path):
		DirAccess.remove_absolute(md_path)
	DirAccess.remove_absolute(tmp_dir)

	var min_sz: Vector2 = op.get_combined_minimum_size()
	_check(min_sz.x <= 1280.0 and min_sz.y <= 760.0, "OrbitalTransferPanel with PuFeedbackBtn fits 1280x760 @ 1.45x: %s" % [str(min_sz)])

	print("UAT-01 Godot UI: %d/%d checks passed (%d failed)" % [_passed, _passed + _failed, _failed])
	quit(0 if _failed == 0 else 1)
