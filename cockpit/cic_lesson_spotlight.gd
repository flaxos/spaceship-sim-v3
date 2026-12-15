extends Control
## Sprint 89: Spotlight-Guided Low-Text Tactical Lesson Coach Overlay.
## Sits transparently over CicHolotableOverlay, displaying:
##   1. Top-Center Large-Type Coach Strip (17–20px headline, <=2 short lines 14–15px body,
##      glowing DO NOW action pill, step progress dots, expandable "? Why" drawer,
##      and crisp Claim / Lesson action pills).
##   2. Pulsing visual spotlight box around exact UI controls ("btn:*") OR pulsing
##      3D target halo around exact 3D space objects ("3d:*") with an angled leader
##      line and "CLICK HERE" / "LOOK HERE" callout tag.

const ExpanseTheme = preload("res://theme/expanse_theme.gd")
const ExpanseTokens = preload("res://theme/expanse_tokens.gd")

signal tactical_action_requested(action: String, serial: int)
signal seat_claim_requested(seat: String)

var owner_overlay: Control
var palette_mode := "DEFAULT"
var ui_font_scale := 1.0

var _coach_panel: PanelContainer
var _dots_lbl: Label
var _headline_lbl: Label
var _why_btn: Button
var _body_lbl: Label
var _action_box: PanelContainer
var _action_lbl: Label
var _correction_lbl: Label
var _why_panel: PanelContainer
var _why_lbl: Label
var _btn_row: HBoxContainer
var _claim_btn: Button
var _option_btns: Dictionary = {}

var _why_open := false
var _spotlight_key := ""
var _last_sig := ""
var _last_step := -1
var _pulse_t := 0.0
var _last_spot_rect := Rect2()
var _last_spot_pt := Vector2.ZERO
var _last_spot_kind := ""  # "" | "ui" | "3d"
var _last_spot_tag := ""
var _last_center_rect := Rect2()
var _mono_font: Font
var _bold_font: Font


func _ready() -> void:
	visible = false
	mouse_filter = Control.MOUSE_FILTER_IGNORE
	focus_mode = Control.FOCUS_NONE
	size_flags_horizontal = Control.SIZE_EXPAND_FILL
	size_flags_vertical = Control.SIZE_EXPAND_FILL
	z_index = 20
	_mono_font = ExpanseTheme.mono_bold()
	_bold_font = ExpanseTheme.display_bold()

	_coach_panel = PanelContainer.new()
	_coach_panel.mouse_filter = Control.MOUSE_FILTER_STOP
	_coach_panel.add_theme_stylebox_override("panel", _make_style(Color(0.018, 0.034, 0.062, 0.94), Color(0.32, 0.84, 0.96, 0.90), 2, 10))
	add_child(_coach_panel)

	var vb := VBoxContainer.new()
	vb.add_theme_constant_override("separation", 5)
	_coach_panel.add_child(vb)

	# Row 1: Step dots + Bold Large Headline + Expandable "? Why" toggle
	var top_r := HBoxContainer.new()
	top_r.add_theme_constant_override("separation", 8)
	vb.add_child(top_r)

	_dots_lbl = Label.new()
	_dots_lbl.text = "● ○ ○ ○ ○"
	_dots_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_dots_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_cyan"))
	top_r.add_child(_dots_lbl)

	_headline_lbl = Label.new()
	_headline_lbl.text = "TACTICAL LESSON"
	_headline_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_headline_lbl.clip_text = true
	_headline_lbl.add_theme_font_override("font", ExpanseTheme.display_bold())
	_headline_lbl.add_theme_color_override("font_color", Color("f2f8ff"))
	top_r.add_child(_headline_lbl)

	_why_btn = Button.new()
	_why_btn.text = "? WHY"
	_why_btn.focus_mode = Control.FOCUS_NONE
	_why_btn.tooltip_text = "Expand or hide tactical explanation for this step"
	_why_btn.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_teal"))
	_why_btn.pressed.connect(func() -> void:
		_why_open = not _why_open
		if _why_panel != null:
			_why_panel.visible = _why_open and not _why_lbl.text.is_empty()
		_why_btn.text = "HIDE WHY" if _why_open else "? WHY"
		call_deferred("_layout_coach_panel")
	)
	top_r.add_child(_why_btn)

	# Row 2: Crisp 1-2 short line instruction body (14-15px minimum)
	_body_lbl = Label.new()
	_body_lbl.text = ""
	_body_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_body_lbl.add_theme_color_override("font_color", Color("dce9f8"))
	vb.add_child(_body_lbl)

	# Row 3: Glowing DO NOW action pill
	_action_box = PanelContainer.new()
	_action_box.add_theme_stylebox_override("panel", _make_style(Color(0.055, 0.044, 0.018, 0.92), Color(1.0, 0.72, 0.28, 0.85), 1, 6))
	vb.add_child(_action_box)
	_action_lbl = Label.new()
	_action_lbl.text = ""
	_action_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_action_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_action_lbl.add_theme_color_override("font_color", Color("ffcf70"))
	_action_box.add_child(_action_lbl)

	# Optional correction retry note (hidden unless wrong choice clicked)
	_correction_lbl = Label.new()
	_correction_lbl.visible = false
	_correction_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_correction_lbl.add_theme_font_override("font", ExpanseTheme.mono_font())
	_correction_lbl.add_theme_color_override("font_color", Color("ff8c6b"))
	vb.add_child(_correction_lbl)

	# Expandable "? Why" drawer
	_why_panel = PanelContainer.new()
	_why_panel.visible = false
	_why_panel.add_theme_stylebox_override("panel", _make_style(Color(0.016, 0.046, 0.068, 0.96), Color(0.32, 0.78, 0.76, 0.75), 1, 7))
	vb.add_child(_why_panel)
	_why_lbl = Label.new()
	_why_lbl.text = ""
	_why_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_why_lbl.add_theme_color_override("font_color", Color("b8e8ec"))
	_why_panel.add_child(_why_lbl)

	# Row 4: Clean Claim + Coach Action buttons
	_btn_row = HBoxContainer.new()
	_btn_row.add_theme_constant_override("separation", 6)
	vb.add_child(_btn_row)

	_claim_btn = Button.new()
	_claim_btn.visible = false
	_claim_btn.text = "Claim Tactical Watch"
	_claim_btn.focus_mode = Control.FOCUS_NONE
	_claim_btn.add_theme_color_override("font_color", Color("62f5a8"))
	_claim_btn.pressed.connect(func() -> void: seat_claim_requested.emit("tactical"))
	_btn_row.add_child(_claim_btn)

	_apply_type_scale()


func _make_style(bg: Color, border: Color, bw: int = 1, pad: int = 8) -> StyleBoxFlat:
	var st := StyleBoxFlat.new()
	st.bg_color = bg
	st.border_color = border
	st.set_border_width_all(bw)
	st.set_corner_radius_all(5)
	st.content_margin_left = pad
	st.content_margin_right = pad
	st.content_margin_top = maxf(4.0, pad * 0.65)
	st.content_margin_bottom = maxf(4.0, pad * 0.65)
	return st


func set_palette_mode(mode: String) -> void:
	palette_mode = ExpanseTokens.normalize_mode(mode)
	_last_sig = ""


func set_ui_scale(scale_val: float) -> void:
	ui_font_scale = clampf(scale_val, 0.85, 1.45)
	_apply_type_scale()
	call_deferred("_layout_coach_panel")


func _apply_type_scale() -> void:
	if _headline_lbl == null:
		return
	var wide := size.x >= 1560.0
	var sc := clampf(ui_font_scale, 0.92, 1.26)
	var h_sz := clampi(roundi((18.0 if wide else 16.0) * sc), 16, 22)
	var b_sz := clampi(roundi((14.5 if wide else 13.5) * sc), 13, 17)
	var a_sz := clampi(roundi((13.0 if wide else 12.0) * sc), 12, 16)
	var d_sz := clampi(roundi((13.0 if wide else 12.0) * sc), 11, 15)
	_headline_lbl.add_theme_font_size_override("font_size", h_sz)
	_body_lbl.add_theme_font_size_override("font_size", b_sz)
	_action_lbl.add_theme_font_size_override("font_size", a_sz)
	_dots_lbl.add_theme_font_size_override("font_size", d_sz)
	_correction_lbl.add_theme_font_size_override("font_size", a_sz)
	_why_lbl.add_theme_font_size_override("font_size", b_sz - 1)
	_why_btn.add_theme_font_size_override("font_size", a_sz)
	_claim_btn.add_theme_font_size_override("font_size", a_sz)
	for b in _option_btns.values():
		if b is Button:
			(b as Button).add_theme_font_size_override("font_size", a_sz)


func get_claim_button_rect() -> Rect2:
	if _claim_btn == null or not _claim_btn.visible:
		return Rect2()
	var gr := _claim_btn.get_global_rect()
	var my_g := get_global_rect().position
	return Rect2(gr.position - my_g, gr.size)


func has_option(action: String) -> bool:
	var b: Variant = _option_btns.get(action)
	return b is Button and not (b as Button).disabled and (b as Button).visible


func has_any_option() -> bool:
	for b in _option_btns.values():
		if b is Button and not (b as Button).disabled and (b as Button).visible:
			return true
	return false


func update_coach(tac: Dictionary, coach: Dictionary, has_watch: bool, seat_open: bool, can_act: bool, serial: int, stale: bool, disconnected: bool) -> void:
	if coach.is_empty():
		visible = false
		_spotlight_key = ""
		_last_spot_kind = ""
		return
	visible = true
	var step_i := int(coach.get("step", tac.get("step", 1)))
	var total_n := maxi(1, int(coach.get("total", tac.get("total", 6))))
	var headline := str(coach.get("headline", tac.get("stage", "Tactical lesson")))
	var body_txt := str(coach.get("body", ""))
	var action_pill := str(coach.get("action_pill", ""))
	var why_txt := str(coach.get("why", ""))
	var corr_txt := str(coach.get("correction", ""))
	var spot_key := str(coach.get("spotlight", ""))
	var st_name := str(tac.get("state", "ACTIVE")).to_upper()
	var opts_v: Variant = tac.get("options", [])
	var opts: Array = opts_v if opts_v is Array else []

	if step_i != _last_step:
		_last_step = step_i
		_why_open = false
		if _why_panel != null:
			_why_panel.visible = false
		if _why_btn != null:
			_why_btn.text = "? WHY"

	var sig := "%d|%d|%s|%s|%s|%s|%s|%s|%s|%s|%d|%d|%d" % [
		step_i, total_n, headline, body_txt, action_pill, corr_txt, spot_key,
		st_name, str(has_watch), str(can_act), serial, opts.size(), int(size.x)
	]
	_spotlight_key = spot_key
	if sig != _last_sig:
		_last_sig = sig
		_apply_type_scale()

		var dots: Array[String] = []
		for i in range(1, total_n + 1):
			if st_name == "QUALIFIED" or i < step_i:
				dots.push_back("✓")
			elif i == step_i:
				dots.push_back("●")
			else:
				dots.push_back("○")
		_dots_lbl.text = " ".join(dots)
		_headline_lbl.text = headline
		_body_lbl.text = body_txt
		_body_lbl.visible = not body_txt.is_empty()

		var is_done := (st_name == "QUALIFIED")
		_coach_panel.add_theme_stylebox_override("panel", _make_style(
			Color(0.016, 0.048, 0.036, 0.95) if is_done else Color(0.018, 0.034, 0.062, 0.94),
			Color(0.38, 0.96, 0.66, 0.95) if is_done else Color(0.32, 0.84, 0.96, 0.90),
			2, 10
		))
		_action_box.visible = not action_pill.is_empty()
		_action_box.add_theme_stylebox_override("panel", _make_style(
			Color(0.020, 0.062, 0.044, 0.92) if is_done else Color(0.060, 0.046, 0.018, 0.92),
			Color(0.38, 0.96, 0.66, 0.85) if is_done else Color(1.0, 0.72, 0.28, 0.85),
			1, 6
		))
		_action_lbl.text = ("✓ NEXT: " if is_done else "▶ DO NOW: ") + action_pill
		_action_lbl.add_theme_color_override("font_color", Color("62f5a8") if is_done else Color("ffcf70"))

		_correction_lbl.visible = not corr_txt.is_empty()
		_correction_lbl.text = "↺ " + corr_txt
		_why_lbl.text = why_txt
		_why_btn.visible = not why_txt.is_empty()
		_why_panel.visible = _why_open and not why_txt.is_empty()

		_claim_btn.visible = (not has_watch) and seat_open and st_name == "ACTIVE"
		_claim_btn.disabled = stale or disconnected

		for ch in _btn_row.get_children():
			if ch != _claim_btn:
				ch.queue_free()
		_option_btns.clear()

		var a_sz := clampi(roundi((13.0 if size.x >= 1560.0 else 12.0) * clampf(ui_font_scale, 0.92, 1.26)), 12, 16)
		for opt in opts:
			var act_id := ""
			var lbl := ""
			if opt is Array and (opt as Array).size() >= 2:
				act_id = str((opt as Array)[0])
				lbl = str((opt as Array)[1])
			elif opt is Dictionary:
				act_id = str((opt as Dictionary).get("action", ""))
				lbl = str((opt as Dictionary).get("label", act_id))
			else:
				continue
			var b := Button.new()
			b.text = lbl
			b.focus_mode = Control.FOCUS_NONE
			b.disabled = not can_act
			b.size_flags_horizontal = Control.SIZE_EXPAND_FILL
			b.clip_text = true
			b.add_theme_font_size_override("font_size", a_sz)
			var cap_act := act_id
			var cap_ser := serial
			b.pressed.connect(func() -> void:
				if cap_ser >= 0:
					tactical_action_requested.emit(cap_act, cap_ser)
			)
			_btn_row.add_child(b)
			_option_btns[act_id] = b
		_btn_row.visible = _claim_btn.visible or not _option_btns.is_empty()

		if owner_overlay != null and owner_overlay.has_method("ensure_spotlight_visible") and spot_key.begins_with("btn:"):
			owner_overlay.ensure_spotlight_visible(spot_key)
		call_deferred("_layout_coach_panel")


func _layout_coach_panel() -> void:
	if _coach_panel == null or not visible:
		return
	var center_r := Rect2(Vector2(260.0, 48.0), Vector2(maxf(320.0, size.x - 580.0), maxf(240.0, size.y - 100.0)))
	if owner_overlay != null and owner_overlay.has_method("get_center_rect"):
		var cr: Rect2 = owner_overlay.get_center_rect()
		if cr.size.x > 160.0:
			center_r = cr
	_last_center_rect = center_r
	var max_w := clampf(center_r.size.x - 20.0, 320.0, 620.0 if size.x >= 1600.0 else 500.0)
	_coach_panel.custom_minimum_size = Vector2(max_w, 0.0)
	_coach_panel.size = Vector2(max_w, _coach_panel.get_combined_minimum_size().y)
	var px := center_r.position.x + (center_r.size.x - max_w) * 0.5
	var py := center_r.position.y + 8.0
	_coach_panel.position = Vector2(maxf(center_r.position.x + 8.0, px), py)
	queue_redraw()


func _process(delta: float) -> void:
	if not visible:
		return
	_pulse_t += delta
	if owner_overlay != null and owner_overlay.has_method("get_center_rect"):
		var cr: Rect2 = owner_overlay.get_center_rect()
		if cr.size.x > 160.0 and not cr.is_equal_approx(_last_center_rect):
			_layout_coach_panel()
	_resolve_spotlight_target()
	if not _spotlight_key.is_empty():
		queue_redraw()


func _resolve_spotlight_target() -> void:
	_last_spot_kind = ""
	_last_spot_rect = Rect2()
	_last_spot_pt = Vector2.ZERO
	_last_spot_tag = ""
	if _spotlight_key.is_empty() or owner_overlay == null:
		return
	if _spotlight_key == "btn:claim":
		var cr := get_claim_button_rect()
		if cr.size.x > 4.0 and cr.size.y > 4.0:
			_last_spot_kind = "ui"
			_last_spot_rect = cr
			_last_spot_tag = "CLICK HERE"
	elif _spotlight_key.begins_with("btn:"):
		if owner_overlay.has_method("get_spotlight_rect"):
			var r: Rect2 = owner_overlay.get_spotlight_rect(_spotlight_key)
			if r.size.x > 4.0 and r.size.y > 4.0:
				_last_spot_kind = "ui"
				_last_spot_rect = r
				_last_spot_tag = "CLICK HERE"
	elif _spotlight_key.begins_with("3d:"):
		if owner_overlay.has_method("get_3d_spotlight_pos"):
			var info: Dictionary = owner_overlay.get_3d_spotlight_pos(_spotlight_key)
			if bool(info.get("ok", false)) and info.get("pos") is Vector2:
				_last_spot_kind = "3d"
				_last_spot_pt = info["pos"] as Vector2
				_last_spot_tag = "LOOK · " + str(info.get("label", "TARGET"))


func _draw() -> void:
	if not visible or _last_spot_kind.is_empty() or _coach_panel == null:
		return
	var pulse := 0.5 + 0.5 * sin(_pulse_t * 4.5)
	var glow_col := Color(1.0, 0.76, 0.24, 0.65 + 0.35 * pulse) if _last_spot_kind == "ui" else Color(0.32, 0.92, 1.0, 0.65 + 0.35 * pulse)
	var halo_col := Color(glow_col.r, glow_col.g, glow_col.b, 0.22 + 0.22 * pulse)
	var panel_r := Rect2(_coach_panel.position, _coach_panel.size)

	if _last_spot_kind == "ui":
		var pad := 4.0 + pulse * 3.0
		var r := _last_spot_rect.grow(pad)
		var r_out := r.grow(4.0)
		draw_rect(r_out, halo_col, false, 4.0)
		draw_rect(r, glow_col, false, 2.4)
		# Crisp corner brackets
		var bl := 10.0
		for corner in [
			[r.position, Vector2(bl, 0), Vector2(0, bl)],
			[Vector2(r.end.x, r.position.y), Vector2(-bl, 0), Vector2(0, bl)],
			[Vector2(r.position.x, r.end.y), Vector2(bl, 0), Vector2(0, -bl)],
			[r.end, Vector2(-bl, 0), Vector2(0, -bl)],
		]:
			var c0: Vector2 = corner[0]
			draw_line(c0, c0 + (corner[1] as Vector2), Color.WHITE, 2.2, true)
			draw_line(c0, c0 + (corner[2] as Vector2), Color.WHITE, 2.2, true)
		# Leader line from Coach Strip to spotlighted button (skip when button is inside Coach Strip!)
		if not panel_r.intersects(_last_spot_rect):
			var start_pt := Vector2(panel_r.end.x, panel_r.position.y + panel_r.size.y * 0.55)
			var end_pt := Vector2(r.position.x - 4.0, r.position.y + r.size.y * 0.5)
			if r.position.x + r.size.x * 0.5 < panel_r.position.x:
				start_pt = Vector2(panel_r.position.x, panel_r.position.y + panel_r.size.y * 0.55)
				end_pt = Vector2(r.end.x + 4.0, r.position.y + r.size.y * 0.5)
			var elbow := Vector2(lerpf(start_pt.x, end_pt.x, 0.55), end_pt.y)
			draw_line(start_pt, elbow, glow_col, 2.0, true)
			draw_line(elbow, end_pt, glow_col, 2.2, true)
			_draw_arrow_head(end_pt, (end_pt - elbow).normalized(), glow_col)
			_draw_callout_pill(Vector2(r.position.x - 92.0, r.position.y - 22.0), _last_spot_tag, glow_col)
	elif _last_spot_kind == "3d":
		var pt := _last_spot_pt
		var rad := 22.0 + pulse * 8.0
		draw_arc(pt, rad + 6.0, 0.0, TAU, 36, halo_col, 3.0, true)
		draw_arc(pt, rad, 0.0, TAU, 36, glow_col, 2.2, true)
		for a_i in range(4):
			var ang := float(a_i) * PI * 0.5 + _pulse_t * 0.4
			var dir := Vector2(cos(ang), sin(ang))
			draw_line(pt + dir * (rad - 5.0), pt + dir * (rad + 7.0), Color.WHITE, 2.0, true)
		# Leader line from bottom of Coach Strip to target ring edge
		var start_pt := Vector2(clampf(pt.x, panel_r.position.x + 40.0, panel_r.end.x - 40.0), panel_r.end.y)
		var to_t := pt - start_pt
		if to_t.length() > rad + 20.0:
			var end_pt := pt - to_t.normalized() * (rad + 8.0)
			draw_line(start_pt, end_pt, glow_col, 2.0, true)
			_draw_arrow_head(end_pt, to_t.normalized(), glow_col)
		_draw_callout_pill(pt + Vector2(rad + 10.0, -10.0), _last_spot_tag, glow_col)


func _draw_arrow_head(tip: Vector2, dir: Vector2, col: Color) -> void:
	if dir.length_squared() < 0.01:
		return
	var perp := Vector2(-dir.y, dir.x)
	var b1 := tip - dir * 10.0 + perp * 5.0
	var b2 := tip - dir * 10.0 - perp * 5.0
	draw_colored_polygon(PackedVector2Array([tip, b1, b2]), col)


func _draw_callout_pill(pos: Vector2, text: String, col: Color) -> void:
	if _mono_font == null or text.is_empty():
		return
	var fsz := 11
	var tw := _mono_font.get_string_size(text, HORIZONTAL_ALIGNMENT_LEFT, -1, fsz).x
	var pr := Rect2(
		clampf(pos.x, 8.0, maxf(8.0, size.x - tw - 22.0)),
		clampf(pos.y, 44.0, maxf(44.0, size.y - 26.0)),
		tw + 14.0,
		20.0
	)
	draw_rect(pr, Color(0.015, 0.028, 0.052, 0.92), true)
	draw_rect(pr, col, false, 1.4)
	draw_string(_mono_font, pr.position + Vector2(7.0, 14.0), text, HORIZONTAL_ALIGNMENT_LEFT, -1, fsz, col)
