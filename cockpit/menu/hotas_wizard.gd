extends Control
## Sprint 34 Graphical Dual-VKB Calibration & Keybind Wizard (ADR-038).
## Visualizes right flight-stick gimbal, left angled omni-throttle, response curve, and keyboard binds.

signal profile_saved(path: String)
signal closed


class _VkbSchematic extends Control:
	var deadzone := 0.05
	var curve := 1.0
	var stick_xy := Vector2.ZERO
	var stick_twist := 0.0
	var thr_lever := 0.0
	var thr_strafe := Vector2.ZERO

	func _init() -> void:
		custom_minimum_size = Vector2(560, 210)
		focus_mode = Control.FOCUS_NONE

	func _draw() -> void:
		draw_rect(Rect2(Vector2.ZERO, size), Color(0.03, 0.048, 0.088, 0.94), true)
		draw_rect(Rect2(Vector2.ZERO, size), Color("b3a1de"), false, 1.0)

		# 1. Angled Left VKB Omni-Throttle (Thrust + Lateral/Vertical RCS)
		var l_center := Vector2(105, 108)
		draw_circle(l_center, 58, Color(0.06, 0.09, 0.16))
		draw_arc(l_center, 58, 0.0, TAU, 36, Color("8de4dd"), 1.5)
		draw_line(l_center - Vector2(52, 0), l_center + Vector2(52, 0), Color("333b53"), 1.0)
		draw_line(l_center - Vector2(0, 52), l_center + Vector2(0, 52), Color("333b53"), 1.0)
		var l_pip := l_center + Vector2(thr_strafe.x * 44.0, -thr_strafe.y * 44.0)
		draw_circle(l_pip, 6.0, Color("8de4dd"))
		# Main throttle lever bar
		var bar_r := Rect2(22, 48, 16, 118)
		draw_rect(bar_r, Color("333b53"), false, 1.0)
		var fill_h := clampf(thr_lever, 0.0, 1.0) * 116.0
		draw_rect(Rect2(23, 165 - fill_h, 14, fill_h), Color("ffb275"), true)
		draw_string(ThemeDB.fallback_font, Vector2(16, 22), "LEFT OMNI-THROTTLE (RCS / THR)", HORIZONTAL_ALIGNMENT_LEFT, -1, 10, Color("8de4dd"))

		# 2. Right VKB Flight Stick (Pitch / Yaw / Roll Twist)
		var r_center := Vector2(280, 108)
		draw_circle(r_center, 58, Color(0.06, 0.09, 0.16))
		draw_arc(r_center, 58, 0.0, TAU, 36, Color("ffb275"), 1.5)
		draw_circle(r_center, clampf(deadzone, 0.02, 0.4) * 58.0, Color(0.95, 0.55, 0.45, 0.45))
		var r_pip := r_center + Vector2(stick_xy.x * 44.0, stick_xy.y * 44.0)
		draw_circle(r_pip, 6.0, Color("ffb275"))
		draw_rect(Rect2(224, 174, 112, 8), Color("333b53"), true)
		draw_circle(Vector2(280 + clampf(stick_twist, -1.0, 1.0) * 52.0, 178), 4.0, Color("b3a1de"))
		draw_string(ThemeDB.fallback_font, Vector2(212, 22), "RIGHT STICK (ATTITUDE / ROLL)", HORIZONTAL_ALIGNMENT_LEFT, -1, 10, Color("ffb275"))

		# 3. Deadzone + Exponent Curve Preview
		var gr := Rect2(385, 42, 152, 126)
		draw_rect(gr, Color(0.02, 0.035, 0.07), true)
		draw_rect(gr, Color("5fd4e8"), false, 1.0)
		var dz_w := clampf(deadzone, 0.0, 0.45) * gr.size.x
		draw_rect(Rect2(gr.position.x, gr.position.y, dz_w, gr.size.y), Color(0.95, 0.45, 0.40, 0.18), true)
		var pts := PackedVector2Array()
		for i in range(25):
			var t := float(i) / 24.0
			var eff := 0.0 if t <= deadzone else pow((t - deadzone) / maxf(0.01, 1.0 - deadzone), curve)
			pts.push_back(Vector2(gr.position.x + t * gr.size.x, gr.position.y + gr.size.y - clampf(eff, 0.0, 1.0) * gr.size.y))
		draw_polyline(pts, Color("62f5a8"), 2.0, true)
		draw_string(ThemeDB.fallback_font, Vector2(385, 22), "RESPONSE CURVE (DZ %.2f · EXP %.2f)" % [deadzone, curve], HORIZONTAL_ALIGNMENT_LEFT, -1, 10, Color("62f5a8"))


var _pilot_ref: RefCounted
var _schematic: _VkbSchematic
var _device_lbl: Label
var _dz_lbl: Label
var _curve_lbl: Label
var _deadzone := 0.05
var _curve := 1.0
var _save_path := "user://hotas_profile.json"


func bind(pilot: RefCounted, save_path: String = "user://hotas_profile.json") -> void:
	_pilot_ref = pilot
	if not save_path.is_empty():
		_save_path = save_path


func _ready() -> void:
	set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	focus_mode = Control.FOCUS_NONE

	var bg := ColorRect.new()
	bg.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	bg.color = Color(0.018, 0.028, 0.052, 1.0)
	add_child(bg)

	var center := CenterContainer.new()
	center.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	add_child(center)

	var card := PanelContainer.new()
	card.custom_minimum_size = Vector2(720, 470)
	card.focus_mode = Control.FOCUS_NONE
	var sb := StyleBoxFlat.new()
	sb.bg_color = Color(0.032, 0.05, 0.088, 0.96)
	sb.border_color = Color("b3a1de")
	sb.set_border_width_all(2)
	sb.set_corner_radius_all(8)
	sb.set_content_margin_all(16)
	card.add_theme_stylebox_override("panel", sb)
	center.add_child(card)

	var vbox := VBoxContainer.new()
	vbox.add_theme_constant_override("separation", 8)
	card.add_child(vbox)

	var hdr := HBoxContainer.new()
	vbox.add_child(hdr)
	var title := Label.new()
	title.text = "DUAL-VKB HOTAS & KEYBIND CALIBRATION WIZARD"
	title.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	title.add_theme_font_size_override("font_size", 16)
	title.add_theme_color_override("font_color", Color("b3a1de"))
	hdr.add_child(title)
	hdr.add_child(_mk_btn("CLOSE", func() -> void: closed.emit()))

	_device_lbl = Label.new()
	_device_lbl.add_theme_font_size_override("font_size", 11)
	_device_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	vbox.add_child(_device_lbl)

	_schematic = _VkbSchematic.new()
	vbox.add_child(_schematic)

	var btn_row := HBoxContainer.new()
	btn_row.add_theme_constant_override("separation", 6)
	vbox.add_child(btn_row)
	btn_row.add_child(_mk_btn("DUAL-VKB PRESET", func() -> void:
		if _pilot_ref != null:
			var devs: Array = _pilot_ref.connected_devices()
			if devs.size() >= 2:
				_pilot_ref.build_dual_vkb_profile(int(devs[0].id), int(devs[1].id))
			refresh()
	))
	btn_row.add_child(_mk_btn("SWAP STICK / THROTTLE", func() -> void:
		if _pilot_ref != null:
			_pilot_ref.swap_roles()
			refresh()
	))
	btn_row.add_child(_mk_btn("CONFIRM ROLES", func() -> void:
		if _pilot_ref != null:
			_pilot_ref.confirm_roles()
			refresh()
	))
	btn_row.add_child(_mk_btn("SAVE PROFILE JSON", func() -> void:
		if _pilot_ref != null and _pilot_ref.save_profile(_save_path):
			profile_saved.emit(_save_path)
			_device_lbl.text = "Saved Dual-VKB profile cleanly -> %s" % _save_path
	))

	var tune_row := HBoxContainer.new()
	tune_row.add_theme_constant_override("separation", 8)
	vbox.add_child(tune_row)
	_dz_lbl = Label.new()
	_dz_lbl.text = "DEADZONE: 0.05"
	_dz_lbl.add_theme_font_size_override("font_size", 11)
	tune_row.add_child(_dz_lbl)
	for d in [-0.02, 0.02]:
		var dd: float = d
		tune_row.add_child(_mk_btn("%+.2f DZ" % dd, func() -> void:
			_deadzone = clampf(_deadzone + dd, 0.0, 0.35)
			_apply_tuning()
		))
	_curve_lbl = Label.new()
	_curve_lbl.text = "CURVE EXP: 1.00"
	_curve_lbl.add_theme_font_size_override("font_size", 11)
	tune_row.add_child(_curve_lbl)
	for dc in [-0.20, 0.20]:
		var cc: float = dc
		tune_row.add_child(_mk_btn("%+.2f EXP" % cc, func() -> void:
			_curve = clampf(_curve + cc, 0.60, 2.40)
			_apply_tuning()
		))

	var keys_lbl := Label.new()
	keys_lbl.text = "KEYBOARD BINDINGS:  Pitch ↑/↓  Yaw ←/→  Roll Q/E  |  RCS Translate W/S A/D R/F  |  Throttle [ / ] / 1 / 0  |  Cut SPACE\nASSIST & SYSTEMS:  G GoTo · B Brake · N Retro · J Orbit · I Dock · V Camera · F1 ShipOS · F2 Comms · F6 Eng · F7 Ops · F12 Cmd"
	keys_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	keys_lbl.add_theme_font_size_override("font_size", 10)
	keys_lbl.add_theme_color_override("font_color", Color("c9d6ed"))
	vbox.add_child(keys_lbl)
	refresh()


func _mk_btn(txt: String, cb: Callable) -> Button:
	var b := Button.new()
	b.text = txt
	b.focus_mode = Control.FOCUS_NONE
	b.add_theme_font_size_override("font_size", 11)
	b.pressed.connect(cb)
	return b


func _apply_tuning() -> void:
	if _pilot_ref != null:
		_pilot_ref.apply_tuning(_deadzone, _curve)
	refresh()


func refresh() -> void:
	if _dz_lbl != null:
		_dz_lbl.text = "DEADZONE: %.2f" % _deadzone
	if _curve_lbl != null:
		_curve_lbl.text = "CURVE EXP: %.2f" % _curve
	if _schematic != null:
		_schematic.deadzone = _deadzone
		_schematic.curve = _curve
		if _pilot_ref != null and _pilot_ref.device_active:
			var dem: Dictionary = _pilot_ref.demand()
			var r: Array = dem.get("rate", [0.0, 0.0, 0.0])
			var tr: Array = dem.get("translation", [0.0, 0.0, 0.0])
			_schematic.stick_xy = Vector2(float(r[1]), float(r[0]))
			_schematic.stick_twist = float(r[2])
			_schematic.thr_lever = float(dem.get("throttle", 0.0))
			_schematic.thr_strafe = Vector2(float(tr[1]), float(tr[2]))
		_schematic.queue_redraw()
	if _device_lbl != null:
		if _pilot_ref == null:
			_device_lbl.text = "Devices: 0 detected (Keyboard active fallback)"
		else:
			var devs: Array = _pilot_ref.connected_devices()
			var roles: Dictionary = _pilot_ref.role_assignments
			_device_lbl.text = "Detected USB Controllers: %d  |  Flight Stick: %s  |  Throttle: %s" % [
				devs.size(), str(roles.get("flight_stick", -1)), str(roles.get("throttle", -1))
			]
