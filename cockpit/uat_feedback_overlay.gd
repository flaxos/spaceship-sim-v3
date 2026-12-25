extends CanvasLayer
## UAT-01 · Native Godot Click-to-Pin Feedback Overlay & Local Agent Inbox (ADR-149)

const ExpanseTheme = preload("res://theme/expanse_theme.gd")

signal feedback_submitted(payload: Dictionary)
signal feedback_saved_locally(entry_id: String, path: String)

const CATEGORIES := ["bug", "confusing_copy", "not_fun", "layout", "idea"]
const CATEGORY_LABELS := ["Bug / Broken", "Confusing Copy / Jargon", "Pacing / Not Fun", "Layout / Overlap", "Idea / Suggestion"]
const SEVERITIES := ["annoying", "blocker", "nit"]
const SEVERITY_LABELS := ["Annoying", "Blocker", "Small Nit"]

var _pick_mode := false
var _hovered_ctrl: Control = null
var _pinned_element: Dictionary = {}
var _pending_screenshot_b64 := ""
var _context_provider: Callable = Callable()
var _pu_submitter: Callable = Callable()

var _pick_overlay: Control
var _pick_banner: PanelContainer
var _dialog_backdrop: ColorRect
var _dialog_panel: PanelContainer
var _target_lbl: Label
var _cat_opt: OptionButton
var _sev_opt: OptionButton
var _step_input: LineEdit
var _note_edit: TextEdit
var _shot_chk: CheckBox
var _status_lbl: Label
var _submit_btn: Button
var _repick_btn: Button
var _cancel_btn: Button


class _PickOverlayDraw extends Control:
	var target_rect: Rect2 = Rect2()

	func _draw() -> void:
		if target_rect.has_area():
			draw_rect(target_rect, Color(1.0, 0.82, 0.40, 0.14), true)
			draw_rect(target_rect, Color(1.0, 0.82, 0.40, 0.95), false, 2.0)


func _init() -> void:
	layer = 45
	process_mode = Node.PROCESS_MODE_ALWAYS
	_build_ui()


func _build_ui() -> void:
	var ov := _PickOverlayDraw.new()
	ov.name = "UatPickOverlay"
	ov.visible = false
	ov.set_anchors_preset(Control.PRESET_FULL_RECT)
	ov.mouse_filter = Control.MOUSE_FILTER_STOP
	ov.gui_input.connect(_on_pick_overlay_gui_input)
	add_child(ov)
	_pick_overlay = ov

	_pick_banner = PanelContainer.new()
	_pick_banner.name = "UatPickBanner"
	_pick_banner.visible = false
	_pick_banner.set_anchors_preset(Control.PRESET_CENTER_TOP)
	_pick_banner.offset_left = -290
	_pick_banner.offset_right = 290
	_pick_banner.offset_top = 12
	_pick_banner.offset_bottom = 50
	var bsb := StyleBoxFlat.new()
	bsb.bg_color = Color(0.08, 0.13, 0.20, 0.96)
	bsb.border_color = Color("ffd166")
	bsb.set_border_width_all(2)
	bsb.set_content_margin_all(8)
	_pick_banner.add_theme_stylebox_override("panel", bsb)
	var b_row := HBoxContainer.new()
	b_row.add_theme_constant_override("separation", 10)
	_pick_banner.add_child(b_row)
	var b_lbl := Label.new()
	b_lbl.text = "UAT PIN MODE · Click any button or panel to leave feedback · ESC to cancel"
	b_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	b_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	b_lbl.add_theme_font_size_override("font_size", 12)
	b_lbl.add_theme_color_override("font_color", Color("ffd166"))
	b_row.add_child(b_lbl)
	var b_cancel := Button.new()
	b_cancel.text = "CANCEL"
	b_cancel.pressed.connect(cancel_pick_mode)
	b_row.add_child(b_cancel)
	add_child(_pick_banner)

	_dialog_backdrop = ColorRect.new()
	_dialog_backdrop.name = "UatFeedbackBackdrop"
	_dialog_backdrop.visible = false
	_dialog_backdrop.color = Color(0.02, 0.04, 0.08, 0.72)
	_dialog_backdrop.set_anchors_preset(Control.PRESET_FULL_RECT)
	_dialog_backdrop.mouse_filter = Control.MOUSE_FILTER_STOP
	add_child(_dialog_backdrop)

	_dialog_panel = PanelContainer.new()
	_dialog_panel.name = "UatFeedbackDialog"
	_dialog_panel.visible = false
	_dialog_panel.set_anchors_preset(Control.PRESET_CENTER)
	_dialog_panel.offset_left = -280
	_dialog_panel.offset_right = 280
	_dialog_panel.offset_top = -195
	_dialog_panel.offset_bottom = 195
	_dialog_panel.theme = ExpanseTheme.build_theme()
	var dsb := StyleBoxFlat.new()
	dsb.bg_color = Color(0.04, 0.08, 0.13, 0.98)
	dsb.border_color = Color("ffd166")
	dsb.set_border_width_all(1)
	dsb.border_width_left = 4
	dsb.set_content_margin_all(14)
	_dialog_panel.add_theme_stylebox_override("panel", dsb)
	add_child(_dialog_panel)

	var v := VBoxContainer.new()
	v.add_theme_constant_override("separation", 8)
	_dialog_panel.add_child(v)

	var head := HBoxContainer.new()
	v.add_child(head)
	var title := Label.new()
	title.text = "PIN UAT FEEDBACK"
	title.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	title.add_theme_font_override("font", ExpanseTheme.mono_bold())
	title.add_theme_font_size_override("font_size", 15)
	title.add_theme_color_override("font_color", Color("ffd166"))
	head.add_child(title)
	var x_btn := Button.new()
	x_btn.text = "CLOSE"
	x_btn.pressed.connect(close_dialog)
	head.add_child(x_btn)

	_target_lbl = Label.new()
	_target_lbl.name = "UatFbTargetLabel"
	_target_lbl.text = "Pinned: screen"
	_target_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_target_lbl.add_theme_font_override("font", ExpanseTheme.mono_font())
	_target_lbl.add_theme_font_size_override("font_size", 11)
	_target_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	v.add_child(_target_lbl)

	var meta_row := HBoxContainer.new()
	meta_row.add_theme_constant_override("separation", 8)
	v.add_child(meta_row)

	_cat_opt = OptionButton.new()
	_cat_opt.name = "UatFbCategorySelect"
	_cat_opt.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	for lbl in CATEGORY_LABELS:
		_cat_opt.add_item(lbl)
	meta_row.add_child(_cat_opt)

	_sev_opt = OptionButton.new()
	_sev_opt.name = "UatFbSeveritySelect"
	_sev_opt.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	for lbl in SEVERITY_LABELS:
		_sev_opt.add_item(lbl)
	meta_row.add_child(_sev_opt)

	_step_input = LineEdit.new()
	_step_input.name = "UatFbStepInput"
	_step_input.placeholder_text = "Optional UAT step (e.g. UAT-UX-01)"
	v.add_child(_step_input)

	_note_edit = TextEdit.new()
	_note_edit.name = "UatFbNoteEdit"
	_note_edit.placeholder_text = "What looked wrong, felt confusing, or broke?"
	_note_edit.custom_minimum_size = Vector2(0, 110)
	_note_edit.size_flags_vertical = Control.SIZE_EXPAND_FILL
	v.add_child(_note_edit)

	_shot_chk = CheckBox.new()
	_shot_chk.name = "UatFbShotCheck"
	_shot_chk.text = "Attach viewport screenshot PNG (when graphical)"
	_shot_chk.button_pressed = true
	v.add_child(_shot_chk)

	_status_lbl = Label.new()
	_status_lbl.name = "UatFbStatusLabel"
	_status_lbl.text = ""
	_status_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_status_lbl.add_theme_font_override("font", ExpanseTheme.mono_font())
	_status_lbl.add_theme_font_size_override("font_size", 11)
	_status_lbl.add_theme_color_override("font_color", Color("62f5a8"))
	v.add_child(_status_lbl)

	var btn_row := HBoxContainer.new()
	btn_row.add_theme_constant_override("separation", 8)
	btn_row.alignment = BoxContainer.ALIGNMENT_END
	v.add_child(btn_row)

	_repick_btn = Button.new()
	_repick_btn.name = "UatFbRepickBtn"
	_repick_btn.text = "REPICK"
	_repick_btn.add_theme_color_override("font_color", Color("ffd166"))
	_repick_btn.pressed.connect(func() -> void:
		close_dialog()
		enter_pick_mode()
	)
	btn_row.add_child(_repick_btn)

	_cancel_btn = Button.new()
	_cancel_btn.name = "UatFbCancelBtn"
	_cancel_btn.text = "CANCEL"
	_cancel_btn.pressed.connect(close_dialog)
	btn_row.add_child(_cancel_btn)

	_submit_btn = Button.new()
	_submit_btn.name = "UatFbSubmitBtn"
	_submit_btn.text = "SUBMIT FEEDBACK"
	_submit_btn.add_theme_color_override("font_color", Color("62f5a8"))
	_submit_btn.pressed.connect(_on_submit_pressed)
	btn_row.add_child(_submit_btn)


func set_context_provider(cb: Callable) -> void:
	_context_provider = cb


func set_pu_submitter(cb: Callable) -> void:
	_pu_submitter = cb


func is_pick_mode() -> bool:
	return _pick_mode


func is_dialog_open() -> bool:
	return _dialog_panel != null and _dialog_panel.visible


func enter_pick_mode(prefill_step_id: String = "") -> void:
	close_dialog()
	if not prefill_step_id.strip_edges().is_empty() and _step_input != null:
		_step_input.text = prefill_step_id.strip_edges()
	_pick_mode = true
	_hovered_ctrl = null
	_pick_overlay.visible = true
	_pick_banner.visible = true
	(_pick_overlay as _PickOverlayDraw).target_rect = Rect2()
	_pick_overlay.queue_redraw()


func cancel_pick_mode() -> void:
	_pick_mode = false
	_hovered_ctrl = null
	_pick_overlay.visible = false
	_pick_banner.visible = false


func close_dialog() -> void:
	_dialog_backdrop.visible = false
	_dialog_panel.visible = false


func _input(event: InputEvent) -> void:
	if event is InputEventKey and event.pressed and not event.echo:
		var kev := event as InputEventKey
		if kev.keycode == KEY_ESCAPE:
			if _pick_mode:
				cancel_pick_mode()
				get_viewport().set_input_as_handled()
			elif is_dialog_open():
				close_dialog()
				get_viewport().set_input_as_handled()


func _on_pick_overlay_gui_input(event: InputEvent) -> void:
	if not _pick_mode:
		return
	if event is InputEventMouseMotion:
		var mp := (event as InputEventMouseMotion).position
		_hovered_ctrl = _find_control_at(get_tree().root, mp)
		var dr := _pick_overlay as _PickOverlayDraw
		dr.target_rect = _hovered_ctrl.get_global_rect() if _hovered_ctrl != null else Rect2()
		dr.queue_redraw()
	elif event is InputEventMouseButton:
		var mb := event as InputEventMouseButton
		if mb.pressed and mb.button_index == MOUSE_BUTTON_LEFT:
			var picked := _find_control_at(get_tree().root, mb.position)
			cancel_pick_mode()
			open_dialog_for_control(picked, mb.position)
			get_viewport().set_input_as_handled()
		elif mb.pressed and mb.button_index == MOUSE_BUTTON_RIGHT:
			cancel_pick_mode()
			get_viewport().set_input_as_handled()


func _find_control_at(node: Node, pos: Vector2) -> Control:
	if node == self:
		return null
	if node is CanvasItem and not (node as CanvasItem).visible:
		return null
	if node is CanvasLayer and not (node as CanvasLayer).visible:
		return null
	var best: Control = null
	var children := node.get_children()
	for i in range(children.size() - 1, -1, -1):
		var ch := children[i]
		var found := _find_control_at(ch, pos)
		if found != null:
			best = found
			break
	if best != null:
		return best
	if node is Control:
		var c := node as Control
		if c.is_visible_in_tree() and c.get_global_rect().has_point(pos):
			return c
	return null


static func _extract_control_text(ctrl: Control) -> String:
	if ctrl == null:
		return ""
	if ctrl is Button:
		return str((ctrl as Button).text).strip_edges().left(160)
	if ctrl is Label:
		return str((ctrl as Label).text).strip_edges().left(160)
	if ctrl is LineEdit:
		return str((ctrl as LineEdit).text).strip_edges().left(160)
	return ""


func _capture_screenshot_b64() -> String:
	if DisplayServer.get_name() == "headless":
		return ""
	var vp := get_viewport()
	if vp == null:
		return ""
	var tex := vp.get_texture()
	if tex == null:
		return ""
	var img := tex.get_image()
	if img == null or img.is_empty():
		return ""
	var buf := img.save_png_to_buffer()
	if buf.is_empty() or buf.size() > 2_400_000:
		return ""
	return Marshalls.raw_to_base64(buf)


func open_dialog_for_control(ctrl: Control, click_pos: Vector2 = Vector2.ZERO) -> void:
	_pending_screenshot_b64 = _capture_screenshot_b64()
	if ctrl != null:
		var r := ctrl.get_global_rect()
		var npath := str(ctrl.get_path()) if ctrl.is_inside_tree() else str(ctrl.name)
		var ctext := _extract_control_text(ctrl)
		_pinned_element = {
			"node_path": npath,
			"name": str(ctrl.name),
			"kind": str(ctrl.get_class()),
			"text": ctext,
			"rect": {
				"x": snappedf(r.position.x, 0.1),
				"y": snappedf(r.position.y, 0.1),
				"w": snappedf(r.size.x, 0.1),
				"h": snappedf(r.size.y, 0.1),
			},
		}
		var snip := (" — \"%s\"" % ctext.left(80)) if not ctext.is_empty() else ""
		_target_lbl.text = "Pinned: %s (%s)%s" % [str(ctrl.name), str(ctrl.get_class()), snip]
	else:
		_pinned_element = {
			"node_path": "viewport",
			"name": "viewport",
			"kind": "Viewport",
			"text": "",
			"rect": {"x": snappedf(click_pos.x, 0.1), "y": snappedf(click_pos.y, 0.1), "w": 0.0, "h": 0.0},
		}
		_target_lbl.text = "Pinned: viewport (%.0f, %.0f)" % [click_pos.x, click_pos.y]
	_status_lbl.text = ""
	_status_lbl.add_theme_color_override("font_color", Color("62f5a8"))
	_submit_btn.disabled = false
	_dialog_backdrop.visible = true
	_dialog_panel.visible = true
	_note_edit.grab_focus()


func build_payload() -> Dictionary:
	var ctx_d: Dictionary = {}
	if _context_provider.is_valid():
		var raw_ctx: Variant = _context_provider.call()
		if raw_ctx is Dictionary:
			ctx_d = (raw_ctx as Dictionary).duplicate(true)
	var vp := get_viewport()
	if vp != null and not ctx_d.has("viewport"):
		var vs := vp.get_visible_rect().size
		ctx_d["viewport"] = "%dx%d" % [int(vs.x), int(vs.y)]
	var ci := clampi(_cat_opt.selected, 0, CATEGORIES.size() - 1)
	var si := clampi(_sev_opt.selected, 0, SEVERITIES.size() - 1)
	var payload := {
		"surface": str(ctx_d.get("surface", "godot_desktop")),
		"category": str(CATEGORIES[ci]),
		"severity": str(SEVERITIES[si]),
		"uat_step_id": _step_input.text.strip_edges(),
		"note": _note_edit.text.strip_edges(),
		"element": _pinned_element.duplicate(true),
		"context": ctx_d,
	}
	if _shot_chk.button_pressed and not _pending_screenshot_b64.is_empty():
		payload["screenshot_png_b64"] = _pending_screenshot_b64
	return payload


func _on_submit_pressed() -> void:
	var payload := build_payload()
	if str(payload.get("note", "")).is_empty():
		_status_lbl.text = "Please write a short note before submitting."
		_status_lbl.add_theme_color_override("font_color", Color("ff8066"))
		_note_edit.grab_focus()
		return
	if _pu_submitter.is_valid():
		var sent_var: Variant = _pu_submitter.call(payload)
		if bool(sent_var):
			feedback_submitted.emit(payload)
			_note_edit.text = ""
			_status_lbl.text = "Submitted to Persistent Universe UAT inbox."
			_status_lbl.add_theme_color_override("font_color", Color("62f5a8"))
			close_dialog()
			return
	var saved := save_local_feedback(payload)
	if bool(saved.get("ok", false)):
		feedback_submitted.emit(payload)
		feedback_saved_locally.emit(str(saved.get("id", "")), str(saved.get("inbox_md", "")))
		_note_edit.text = ""
		_status_lbl.text = "Saved locally: %s" % str(saved.get("id", ""))
		_status_lbl.add_theme_color_override("font_color", Color("62f5a8"))
		close_dialog()
	else:
		_status_lbl.text = "Save failed: %s" % str(saved.get("error", "io_error"))
		_status_lbl.add_theme_color_override("font_color", Color("ff8066"))


static func resolve_local_feedback_dir() -> String:
	var env_d := OS.get_environment("SSV3_UAT_FEEDBACK_DIR").strip_edges()
	if not env_d.is_empty():
		return env_d
	var home := OS.get_environment("HOME").strip_edges()
	if not home.is_empty():
		return home.path_join(".local/share/spaceship-sim-v3/uat_feedback")
	return ProjectSettings.globalize_path("user://uat_feedback")


static func save_local_feedback(payload: Dictionary, base_dir: String = "") -> Dictionary:
	var target_dir := base_dir.strip_edges() if not base_dir.strip_edges().is_empty() else resolve_local_feedback_dir()
	var err_mk := DirAccess.make_dir_recursive_absolute(target_dir)
	if err_mk != OK:
		return {"ok": false, "error": "mkdir_failed"}
	var now_s := Time.get_datetime_string_from_system(true, false).replace("-", "").replace(":", "") + "Z"
	var rand_hex := "%06x" % (randi() & 0xFFFFFF)
	var eid := "uat_%s_%s" % [now_s, rand_hex]
	var shot_rel := ""
	var raw_b64 := str(payload.get("screenshot_png_b64", ""))
	if not raw_b64.is_empty():
		var cap_dir := target_dir.path_join("captures")
		if DirAccess.make_dir_recursive_absolute(cap_dir) == OK:
			var png_bytes := Marshalls.base64_to_raw(raw_b64)
			if png_bytes.size() > 8 and png_bytes.size() <= 2_500_000:
				var pf := FileAccess.open(cap_dir.path_join(eid + ".png"), FileAccess.WRITE)
				if pf != null:
					pf.store_buffer(png_bytes)
					pf.close()
					shot_rel = "captures/%s.png" % eid
	var entry := {
		"id": eid,
		"status": "OPEN",
		"created_at": Time.get_datetime_string_from_system(true, true) + "Z",
		"category": str(payload.get("category", "bug")),
		"severity": str(payload.get("severity", "annoying")),
		"surface": str(payload.get("surface", "godot_desktop")),
		"note": str(payload.get("note", "")),
		"element": payload.get("element", {}),
		"context": payload.get("context", {}),
	}
	var step_s := str(payload.get("uat_step_id", "")).strip_edges()
	if not step_s.is_empty():
		entry["uat_step_id"] = step_s
	if not shot_rel.is_empty():
		entry["screenshot_rel"] = shot_rel

	var jsonl_path := target_dir.path_join("inbox.jsonl")
	var jf := FileAccess.open(jsonl_path, FileAccess.READ_WRITE if FileAccess.file_exists(jsonl_path) else FileAccess.WRITE)
	if jf == null:
		return {"ok": false, "error": "open_jsonl_failed"}
	jf.seek_end()
	jf.store_line(JSON.stringify(entry))
	jf.close()

	var md_path := target_dir.path_join("UAT_FEEDBACK_INBOX.md")
	var existing_md := ""
	if FileAccess.file_exists(md_path):
		var rf := FileAccess.open(md_path, FileAccess.READ)
		if rf != null:
			existing_md = rf.get_as_text()
			rf.close()
	var el_d: Dictionary = entry.get("element", {}) if entry.get("element") is Dictionary else {}
	var block := "\n### [OPEN] `%s` · %s · `%s` · `%s`\n- **When:** %s\n- **Element:** `%s`\n- **Note:**\n> %s\n" % [
		eid,
		str(entry.get("severity", "annoying")).to_upper(),
		str(entry.get("category", "bug")),
		str(entry.get("surface", "godot_desktop")),
		str(entry.get("created_at", "")),
		str(el_d.get("node_path", el_d.get("name", "viewport"))),
		str(entry.get("note", "")).replace("\n", "\n> "),
	]
	if not shot_rel.is_empty():
		block += "- **Screenshot:** [%s](%s)\n" % [shot_rel, shot_rel]
	var mf := FileAccess.open(md_path, FileAccess.WRITE)
	if mf != null:
		if existing_md.is_empty():
			mf.store_string("# Spaceship Sim V3 · UAT Feedback Inbox\n\n## Open\n" + block)
		else:
			mf.store_string(existing_md + block)
		mf.close()
	return {"ok": true, "id": eid, "inbox_md": md_path}
