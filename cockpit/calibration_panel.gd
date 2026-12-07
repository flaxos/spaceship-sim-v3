extends PanelContainer

signal profile_saved(path: String)
signal panel_closed

var _status_lbl: Label
var _axes_lbl: Label
var _dz_lbl: Label
var _curve_lbl: Label
var _pilot_ref: RefCounted
var _deadzone := 0.05
var _curve := 1.0
var _save_path := "user://hotas_profile.json"


func bind(pilot: RefCounted, save_path: String) -> void:
	_pilot_ref = pilot
	if not save_path.is_empty():
		_save_path = save_path


func _ready() -> void:
	visible = false
	custom_minimum_size = Vector2(460, 220)
	var style := StyleBoxFlat.new()
	style.bg_color = Color(0.028, 0.043, 0.078, 0.96)
	style.border_color = Color("b3a1de")
	style.set_border_width_all(2)
	style.set_corner_radius_all(12)
	style.set_content_margin_all(12)
	add_theme_stylebox_override("panel", style)

	var vbox := VBoxContainer.new()
	vbox.add_theme_constant_override("separation", 8)
	add_child(vbox)

	var top := HBoxContainer.new()
	vbox.add_child(top)
	var title := Label.new()
	title.text = "HOTAS CALIBRATION & CURVES  [F8 TO CLOSE]"
	title.add_theme_color_override("font_color", Color("b3a1de"))
	title.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	top.add_child(title)
	var close_btn := Button.new()
	close_btn.text = "CLOSE"
	close_btn.pressed.connect(func() -> void:
		visible = false
		panel_closed.emit()
	)
	top.add_child(close_btn)

	_status_lbl = Label.new()
	_status_lbl.text = "Detected joypads: 0"
	vbox.add_child(_status_lbl)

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
	if not visible or _pilot_ref == null:
		return
	var pads := Input.get_connected_joypads()
	var names := PackedStringArray()
	for id in pads:
		names.push_back("%d:%s" % [id, Input.get_joy_name(id)])
	_status_lbl.text = "Joypads: %s" % (", ".join(names) if not names.is_empty() else "None detected (keyboard active)")
	var raw: Dictionary = _pilot_ref.raw_activity()
	var items := PackedStringArray()
	for k in raw:
		items.push_back("%s=%+.2f" % [k, raw[k]])
	_axes_lbl.text = "Raw: %s" % (" ".join(items) if not items.is_empty() else _pilot_ref.mapping_label())
	_dz_lbl.text = "DEADZONE: %.2f" % _deadzone
	_curve_lbl.text = "CURVE EXP: %.2f" % _curve
