extends RefCounted
## LS-04 (ADR-107): Shared UI widget builders & per-tab Undo/Redo DraftHistory for Native Godot Creation Suite.

const ExpanseTheme = preload("res://theme/expanse_theme.gd")


class DraftHistory extends RefCounted:
	var _undo: Array[String] = []
	var _redo: Array[String] = []
	var _limit := 24

	func clear() -> void:
		_undo.clear()
		_redo.clear()

	func push(snapshot: Dictionary) -> void:
		var encoded := JSON.stringify(snapshot)
		if not _undo.is_empty() and _undo[_undo.size() - 1] == encoded:
			return
		_undo.push_back(encoded)
		if _undo.size() > _limit:
			_undo.pop_front()
		_redo.clear()

	func can_undo() -> bool:
		return _undo.size() >= 2

	func can_redo() -> bool:
		return not _redo.is_empty()

	func undo() -> Dictionary:
		if not can_undo():
			return {}
		var cur: String = _undo.pop_back()
		_redo.push_back(cur)
		var prev_str: String = _undo[_undo.size() - 1]
		var parsed: Variant = JSON.parse_string(prev_str)
		return parsed if parsed is Dictionary else {}

	func redo() -> Dictionary:
		if not can_redo():
			return {}
		var nxt_str: String = _redo.pop_back()
		_undo.push_back(nxt_str)
		var parsed: Variant = JSON.parse_string(nxt_str)
		return parsed if parsed is Dictionary else {}


static func deep_copy(val: Variant) -> Variant:
	var parsed: Variant = JSON.parse_string(JSON.stringify(val))
	return parsed if parsed != null else {}


static func mk_panel(accent_key: String = "border_focus", pad: int = 10, alpha_v: float = 0.88) -> PanelContainer:
	var p := PanelContainer.new()
	p.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	p.add_theme_stylebox_override("panel", ExpanseTheme.make_panel_style(accent_key, "DEFAULT", 1, pad, alpha_v))
	return p


static func mk_btn(txt: String, cb: Callable, accent_hex: String = "", icon_name: String = "") -> Button:
	var b := Button.new()
	b.text = txt
	b.focus_mode = Control.FOCUS_ALL
	b.custom_minimum_size = Vector2(0, 32)
	if not accent_hex.is_empty():
		b.add_theme_color_override("font_color", Color(accent_hex))
	if not icon_name.is_empty():
		var ic := ExpanseTheme.icon(icon_name, 0.56)
		if ic != null:
			b.icon = ic
	b.pressed.connect(cb)
	return b


static func mk_section_hdr(txt: String, col_hex: String = "7ce8ff") -> Label:
	var l := Label.new()
	l.text = txt
	l.add_theme_font_override("font", ExpanseTheme.mono_bold())
	l.add_theme_font_size_override("font_size", 12)
	l.add_theme_color_override("font_color", Color(col_hex))
	l.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	return l


static func mk_banner(initial_txt: String) -> Label:
	var l := Label.new()
	l.text = initial_txt
	l.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	l.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	l.add_theme_font_override("font", ExpanseTheme.mono_bold())
	l.add_theme_font_size_override("font_size", 12)
	set_banner_state(l, initial_txt, false)
	return l


static func set_banner_state(lbl: Label, txt: String, is_invalid: bool, is_warn: bool = false) -> void:
	if lbl == null:
		return
	lbl.text = txt
	if is_invalid:
		lbl.add_theme_color_override("font_color", Color("ff8070"))
	elif is_warn:
		lbl.add_theme_color_override("font_color", Color("ffb275"))
	else:
		lbl.add_theme_color_override("font_color", Color("62f5a8"))


static func mk_field_text(parent: Control, label_txt: String, initial_txt: String = "", placeholder: String = "") -> LineEdit:
	var box := VBoxContainer.new()
	box.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	box.add_theme_constant_override("separation", 3)
	parent.add_child(box)
	var lbl := Label.new()
	lbl.text = label_txt
	lbl.add_theme_font_size_override("font_size", 11)
	lbl.add_theme_color_override("font_color", Color("9ab6d1"))
	box.add_child(lbl)
	var ed := LineEdit.new()
	ed.text = initial_txt
	ed.placeholder_text = placeholder
	ed.custom_minimum_size = Vector2(0, 32)
	ed.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	ed.focus_mode = Control.FOCUS_ALL
	box.add_child(ed)
	return ed


static func mk_field_textarea(parent: Control, label_txt: String, min_h: float = 68.0) -> TextEdit:
	var box := VBoxContainer.new()
	box.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	box.add_theme_constant_override("separation", 3)
	parent.add_child(box)
	var lbl := Label.new()
	lbl.text = label_txt
	lbl.add_theme_font_size_override("font_size", 11)
	lbl.add_theme_color_override("font_color", Color("9ab6d1"))
	box.add_child(lbl)
	var te := TextEdit.new()
	te.custom_minimum_size = Vector2(0, min_h)
	te.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	te.wrap_mode = TextEdit.LINE_WRAPPING_BOUNDARY
	te.focus_mode = Control.FOCUS_ALL
	box.add_child(te)
	return te


static func mk_field_opt(parent: Control, label_txt: String) -> OptionButton:
	var box := VBoxContainer.new()
	box.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	box.add_theme_constant_override("separation", 3)
	parent.add_child(box)
	var lbl := Label.new()
	lbl.text = label_txt
	lbl.add_theme_font_size_override("font_size", 11)
	lbl.add_theme_color_override("font_color", Color("9ab6d1"))
	box.add_child(lbl)
	var opt := OptionButton.new()
	opt.custom_minimum_size = Vector2(0, 32)
	opt.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	opt.clip_text = true
	opt.focus_mode = Control.FOCUS_ALL
	box.add_child(opt)
	return opt


static func mk_scroll_column(min_w: float = 280.0, stretch_ratio: float = 1.0) -> Array:
	var sc := ScrollContainer.new()
	sc.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	sc.size_flags_vertical = Control.SIZE_EXPAND_FILL
	sc.size_flags_stretch_ratio = stretch_ratio
	sc.custom_minimum_size = Vector2(min_w, 0)
	sc.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
	var vb := VBoxContainer.new()
	vb.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	vb.add_theme_constant_override("separation", 8)
	sc.add_child(vb)
	return [sc, vb]


static func populate_opt(opt: OptionButton, entries: Array, selected_id: String = "") -> Array[String]:
	## entries: Array of [id: String, label: String]. Returns ordered id array.
	var ids: Array[String] = []
	opt.clear()
	for e in entries:
		var id_s := str(e[0])
		var lbl_s := str(e[1])
		ids.push_back(id_s)
		opt.add_item(lbl_s)
	if not ids.is_empty():
		var idx := ids.find(selected_id) if not selected_id.is_empty() else 0
		opt.select(idx if idx >= 0 else 0)
	return ids


static func opt_selected_id(opt: OptionButton, ids: Array[String]) -> String:
	if opt == null or ids.is_empty():
		return ""
	var idx := opt.selected
	if idx >= 0 and idx < ids.size():
		return ids[idx]
	return ids[0]
