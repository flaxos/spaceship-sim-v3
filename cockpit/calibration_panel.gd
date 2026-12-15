extends PanelContainer

const ExpanseTheme = preload("res://theme/expanse_theme.gd")

signal profile_saved(path: String)
signal panel_closed

var _status_lbl: Label
var _roles_lbl: Label
var _axes_lbl: Label
var _dz_lbl: Label
var _curve_lbl: Label
var _confirm_btn: Button
var _pilot_ref: RefCounted
var _deadzone := 0.05
var _curve := 1.0
var _save_path := "user://hotas_profile.json"


func bind(pilot: RefCounted, save_path: String) -> void:
	_pilot_ref = pilot
	if not save_path.is_empty():
		_save_path = save_path
	if _pilot_ref != null and _pilot_ref.has_method("get_tuning"):
		var t: Dictionary = _pilot_ref.get_tuning()
		_deadzone = float(t.get("deadzone", _deadzone))
		_curve = float(t.get("curve", _curve))
	refresh()


func _ready() -> void:
	visible = false
	custom_minimum_size = Vector2(520, 290)
	theme = ExpanseTheme.build_theme()
	ExpanseTheme.apply_glass_panel(self, "accent_lavender", "DEFAULT", 10, 2)

	var vbox := VBoxContainer.new()
	vbox.add_theme_constant_override("separation", 7)
	add_child(vbox)

	var top := HBoxContainer.new()
	vbox.add_child(top)
	var title := Label.new()
	title.text = "HOTAS DUAL-VKB ROLES & CURVES  [F8 TO CLOSE]"
	title.add_theme_color_override("font_color", Color("b3a1de"))
	title.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	top.add_child(title)
	var close_btn := Button.new()
	close_btn.text = "CLOSE"
	close_btn.focus_mode = Control.FOCUS_NONE
	close_btn.pressed.connect(func() -> void:
		visible = false
		panel_closed.emit()
	)
	top.add_child(close_btn)

	_status_lbl = Label.new()
	_status_lbl.text = "Detected joypads: 0"
	vbox.add_child(_status_lbl)

	_roles_lbl = Label.new()
	_roles_lbl.text = "Roles: FLT — | THR —"
	_roles_lbl.add_theme_color_override("font_color", Color("ffb275"))
	vbox.add_child(_roles_lbl)

	var role_row := HBoxContainer.new()
	role_row.add_theme_constant_override("separation", 4)
	vbox.add_child(role_row)
	for pair in [["NEXT FLT", "flight_stick"], ["NEXT THR", "throttle"]]:
		var b := _rbtn(pair[0])
		var role_k: String = pair[1]
		b.pressed.connect(func() -> void: _cycle_role(role_k))
		role_row.add_child(b)
	var swap_b := _rbtn("SWAP ROLES")
	swap_b.pressed.connect(func() -> void:
		if _pilot_ref != null:
			_pilot_ref.swap_roles()
			refresh()
	)
	role_row.add_child(swap_b)
	var preset_b := _rbtn("DUAL VKB PRESET")
	preset_b.pressed.connect(func() -> void:
		if _pilot_ref != null:
			var devs: Array[Dictionary] = _pilot_ref.connected_devices()
			if devs.size() >= 2:
				var f_id := int(_pilot_ref.role_assignments.get("flight_stick", -1))
				var t_id := int(_pilot_ref.role_assignments.get("throttle", -1))
				if f_id < 0 or t_id < 0 or f_id == t_id:
					f_id = int(devs[0].id)
					t_id = int(devs[1].id)
				_pilot_ref.build_dual_vkb_profile(f_id, t_id)
				refresh()
	)
	role_row.add_child(preset_b)
	_confirm_btn = _rbtn("CONFIRM ROLES")
	_confirm_btn.pressed.connect(func() -> void:
		if _pilot_ref != null:
			_pilot_ref.confirm_roles()
			refresh()
	)
	role_row.add_child(_confirm_btn)

	_axes_lbl = Label.new()
	_axes_lbl.text = "Raw axes: —"
	_axes_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	vbox.add_child(_axes_lbl)

	var dz_row := HBoxContainer.new()
	vbox.add_child(dz_row)
	_dz_lbl = Label.new()
	_dz_lbl.text = "DEADZONE: 0.05"
	_dz_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	dz_row.add_child(_dz_lbl)
	for delta in [-0.02, 0.02]:
		var btn := Button.new()
		btn.text = "%+.2f" % delta
		var d: float = delta
		btn.pressed.connect(func() -> void:
			_deadzone = clampf(_deadzone + d, 0.0, 0.35)
			if _pilot_ref != null:
				_pilot_ref.apply_tuning(_deadzone, _curve)
			refresh()
		)
		dz_row.add_child(btn)

	var cv_row := HBoxContainer.new()
	vbox.add_child(cv_row)
	_curve_lbl = Label.new()
	_curve_lbl.text = "CURVE EXP: 1.00"
	_curve_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	cv_row.add_child(_curve_lbl)
	for delta in [-0.2, 0.2]:
		var btn := Button.new()
		btn.text = "%+.1f" % delta
		var d: float = delta
		btn.pressed.connect(func() -> void:
			_curve = clampf(_curve + d, 0.5, 3.0)
			if _pilot_ref != null:
				_pilot_ref.apply_tuning(_deadzone, _curve)
			refresh()
		)
		cv_row.add_child(btn)

	var save_btn := Button.new()
	save_btn.text = "SAVE HOTAS PROFILE"
	save_btn.pressed.connect(func() -> void:
		if _pilot_ref != null and _pilot_ref.save_profile(_save_path):
			profile_saved.emit(_save_path)
	)
	vbox.add_child(save_btn)


func refresh() -> void:
	if not visible or _pilot_ref == null or _status_lbl == null:
		return
	var devs: Array[Dictionary] = _pilot_ref.connected_devices()
	var names := PackedStringArray()
	for d in devs:
		var tag := ""
		if d.role == "flight_stick":
			tag = " [FLT]"
		elif d.role == "throttle":
			tag = " [THR]"
		var g_short := (" %s" % str(d.guid).left(8)) if not str(d.guid).is_empty() else ""
		names.push_back("%d:%s%s%s" % [int(d.id), str(d.name), g_short, tag])
	_status_lbl.text = "Joypads: %s" % (", ".join(names) if not names.is_empty() else "None detected (keyboard active)")
	var f_id := int(_pilot_ref.role_assignments.get("flight_stick", -1))
	var t_id := int(_pilot_ref.role_assignments.get("throttle", -1))
	if _pilot_ref.needs_role_confirm:
		_roles_lbl.text = "CONFIRM NEEDED: FLT %s | THR %s (%s)" % [
			str(f_id) if f_id >= 0 else "UNSET",
			str(t_id) if t_id >= 0 else "UNSET",
			str(_pilot_ref.role_ambiguity_reason),
		]
		_roles_lbl.add_theme_color_override("font_color", Color("fd826b"))
		_confirm_btn.add_theme_color_override("font_color", Color("62f5a8"))
	else:
		_roles_lbl.text = "Roles: FLT %s | THR %s" % [str(f_id) if f_id >= 0 else "—", str(t_id) if t_id >= 0 else "—"]
		_roles_lbl.add_theme_color_override("font_color", Color("ffb275"))
		_confirm_btn.add_theme_color_override("font_color", Color("8de4dd"))
	var raw: Dictionary = _pilot_ref.raw_activity()
	var items := PackedStringArray()
	for k in raw:
		items.push_back("%s=%+.2f" % [k, raw[k]])
	_axes_lbl.text = "Raw: %s" % (" ".join(items) if not items.is_empty() else _pilot_ref.mapping_label())
	_dz_lbl.text = "DEADZONE: %.2f" % _deadzone
	_curve_lbl.text = "CURVE EXP: %.2f" % _curve


func _cycle_role(role: String) -> void:
	if _pilot_ref == null:
		return
	var devs: Array[Dictionary] = _pilot_ref.connected_devices()
	if devs.is_empty():
		return
	var cur := int(_pilot_ref.role_assignments.get(role, -1))
	var ids: Array[int] = []
	for d in devs:
		ids.push_back(int(d.id))
	var next_idx := 0 if cur not in ids else (ids.find(cur) + 1) % ids.size()
	_pilot_ref.assign_role(role, ids[next_idx])
	refresh()


func _rbtn(caption: String) -> Button:
	var b := Button.new()
	b.text = caption
	b.focus_mode = Control.FOCUS_NONE
	b.add_theme_font_size_override("font_size", 10)
	return b
