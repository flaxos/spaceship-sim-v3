extends Control
## Sprint 42 (ADR-046): Dual-VKB HOTAS Wizard 2.0 & Filterable Keybind Suite.
## Top + side Dual-VKB vector schematics, live button illumination LEDs, response curve preview & searchable bindings.

signal profile_saved(path: String)
signal closed

const ExpanseTheme = preload("res://theme/expanse_theme.gd")

const KEYBIND_ROWS := [
	["FLIGHT", "Pitch / Yaw / Roll", "↑/↓  ←/→  Q/E", "Right VKB Stick X/Y/Twist"],
	["RCS", "Translate Fore/Aft/Lat/Vert", "W/S  A/D  R/F", "Left Omni-Throttle X/Y"],
	["DRIVE", "Main Throttle & Hard Cut", "[ / ]  1 / 0  SPACE", "Omni-Throttle Z + Cut Switch"],
	["ASSIST", "GoTo / Brake / Retro / Orbit/Dock", "G  B  N  J  I", "Stick Hat / Panel"],
	["WEAPONS", "Railgun / Lock / Salvo / PDC / CM", "LMB/P · 2 · 3/4 · 5 · 6", "Trg / Thm / Pkl / Sec / Pnk"],
	["DOCK", "Dock Latch / Undock / Grapple/Save", "L / U · T (Winch) · F9", "Throttle Pinky / Panel"],
	["SENSORS", "Target / Subsys Aim / Threat / Ack", "TAB/Sh+TAB · 7 · 8 · ;", "Stick Hat / Omni Thumb"],
	["CIC", "ShipOS / Comms / Eng / Ops / Cmd", "F1/~  F2  F6  F7  F12", "CIC Dock Rail"],
	["CAMERA", "Cockpit / Console / Orbit / Replay", "V  RMB-Drag  H (Replay)", "POV Hat / Mouse"],
]


class _VkbSchematic extends Control:
	var deadzone := 0.05
	var curve := 1.0
	var stick_xy := Vector2.ZERO
	var stick_twist := 0.0
	var thr_lever := 0.0
	var thr_strafe := Vector2.ZERO
	var active_buttons: Dictionary = {"trigger": false, "pickle": false, "lock": false, "pdc_burst": false, "cm": false, "hat": false, "cut": false}
	var _mono: Font

	func _init() -> void:
		custom_minimum_size = Vector2(680, 214)
		focus_mode = Control.FOCUS_NONE
		_mono = ExpanseTheme.mono_bold()

	func _draw() -> void:
		var font := _mono if _mono != null else ExpanseTheme.mono_bold()
		draw_rect(Rect2(Vector2.ZERO, size), Color(0.028, 0.046, 0.084, 0.94), true)
		draw_rect(Rect2(Vector2.ZERO, size), Color("b3a1de"), false, 1.0)

		# 1. Left Angled VKB Omni-Throttle (Top Gimbal + Side 42-deg Silhouette)
		var l_center := Vector2(104, 102)
		draw_circle(l_center, 52, Color(0.05, 0.085, 0.15))
		draw_arc(l_center, 52, 0.0, TAU, 36, Color("8de4dd"), 1.5)
		draw_line(l_center - Vector2(46, 0), l_center + Vector2(46, 0), Color("333b53"), 1.0)
		draw_line(l_center - Vector2(0, 46), l_center + Vector2(0, 46), Color("333b53"), 1.0)
		var l_pip := l_center + Vector2(thr_strafe.x * 40.0, -thr_strafe.y * 40.0)
		draw_circle(l_pip, 5.5, Color("8de4dd"))
		# Side silhouette angled omni-adapter + throttle bar
		var bar_r := Rect2(20, 46, 15, 112)
		draw_rect(bar_r, Color("333b53"), false, 1.0)
		var fill_h := clampf(thr_lever, 0.0, 1.0) * 110.0
		draw_rect(Rect2(21, 157 - fill_h, 13, fill_h), Color("ffb275"), true)
		draw_polyline(PackedVector2Array([Vector2(66, 194), Vector2(88, 194), Vector2(96, 178), Vector2(120, 168)]), Color("8de4dd"), 2.0, true)
		draw_string(font, Vector2(14, 20), "LEFT VKB OMNI-THROTTLE (42°)", HORIZONTAL_ALIGNMENT_LEFT, -1, 10, Color("8de4dd"))

		# 2. Right VKB Gladiator Stick (Top Gimbal + Side Grip Silhouette + Live Button LEDs)
		var r_center := Vector2(288, 102)
		draw_circle(r_center, 52, Color(0.05, 0.085, 0.15))
		draw_arc(r_center, 52, 0.0, TAU, 36, Color("ffb275"), 1.5)
		draw_circle(r_center, clampf(deadzone, 0.02, 0.4) * 52.0, Color(0.95, 0.55, 0.45, 0.42))
		var r_pip := r_center + Vector2(stick_xy.x * 40.0, stick_xy.y * 40.0)
		draw_circle(r_pip, 5.5, Color("ffb275"))
		draw_rect(Rect2(236, 164, 104, 7), Color("333b53"), true)
		draw_circle(Vector2(288 + clampf(stick_twist, -1.0, 1.0) * 48.0, 167.5), 4.0, Color("b3a1de"))
		draw_string(font, Vector2(216, 20), "RIGHT VKB GLADIATOR STICK", HORIZONTAL_ALIGNMENT_LEFT, -1, 10, Color("ffb275"))

		# Live Button Illumination Strip (Trigger / Pickle / Lock / PDC / CM / Cut)
		var b_defs := [
			["TRG", "trigger", Color("62f5a8")],
			["PKL", "pickle", Color("fd826b")],
			["LCK", "lock", Color("7ce8ff")],
			["PDC", "pdc_burst", Color("ffd470")],
			["CM", "cm", Color("b3a1de")],
			["CUT", "cut", Color("ffb275")],
		]
		for bi in range(b_defs.size()):
			var bd: Array = b_defs[bi]
			var bx := 182.0 + float(bi) * 38.0
			var on := bool(active_buttons.get(str(bd[1]), false))
			var bcol: Color = bd[2] if on else Color("293854")
			draw_rect(Rect2(bx, 182.0, 34.0, 18.0), Color(bcol.r, bcol.g, bcol.b, 0.28 if on else 0.65), true)
			draw_rect(Rect2(bx, 182.0, 34.0, 18.0), bd[2] if on else Color("3a4c6a"), false, 1.5 if on else 1.0)
			draw_string(font, Vector2(bx + 5.0, 195.0), str(bd[0]), HORIZONTAL_ALIGNMENT_LEFT, -1, 9, bd[2] if on else Color("8b9ab2"))

		# 3. Deadzone + Exponent Response Curve Preview
		var gr := Rect2(436, 36, 224, 148)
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
		draw_string(font, Vector2(436, 20), "RESPONSE CURVE (DZ %.2f · EXP %.2f)" % [deadzone, curve], HORIZONTAL_ALIGNMENT_LEFT, -1, 10, Color("62f5a8"))


var _pilot_ref: RefCounted
var _schematic: _VkbSchematic
var _device_lbl: Label
var _axis_preview_lbl: Label
var _dz_lbl: Label
var _curve_lbl: Label
var _filter_edit: LineEdit
var _bind_list: VBoxContainer
var _visible_bind_count := 0
var _deadzone := 0.05
var _curve := 1.0
var _save_path := "user://hotas_profile.json"
var _live_poll_t := 0.0


func _process(delta: float) -> void:
	if not visible or _pilot_ref == null:
		return
	_live_poll_t += delta
	if _live_poll_t >= 0.05:
		_live_poll_t = 0.0
		refresh()


func bind(pilot: RefCounted, save_path: String = "user://hotas_profile.json") -> void:
	_pilot_ref = pilot
	if not save_path.is_empty():
		_save_path = save_path
	_sync_from_pilot()


func _sync_from_pilot() -> void:
	if _pilot_ref != null and _pilot_ref.has_method("get_tuning"):
		var t: Dictionary = _pilot_ref.get_tuning()
		_deadzone = float(t.get("deadzone", _deadzone))
		_curve = float(t.get("curve", _curve))


func _ready() -> void:
	set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	focus_mode = Control.FOCUS_NONE
	theme = ExpanseTheme.build_theme()

	var bg := ColorRect.new()
	bg.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	bg.color = Color(0.016, 0.025, 0.048, 0.96)
	add_child(bg)

	var center := CenterContainer.new()
	center.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	add_child(center)

	var card := PanelContainer.new()
	card.custom_minimum_size = Vector2(760, 560)
	card.focus_mode = Control.FOCUS_NONE
	ExpanseTheme.apply_glass_panel(card, "accent_lavender", "DEFAULT", 16, 2)
	center.add_child(card)

	var vbox := VBoxContainer.new()
	vbox.add_theme_constant_override("separation", 8)
	card.add_child(vbox)

	var hdr := HBoxContainer.new()
	vbox.add_child(hdr)
	var title := Label.new()
	title.text = "DUAL-VKB HOTAS & BRIDGE KEYBIND SUITE"
	title.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	title.add_theme_font_override("font", ExpanseTheme.display_bold())
	title.add_theme_font_size_override("font_size", 16)
	title.add_theme_color_override("font_color", Color("b3a1de"))
	hdr.add_child(title)
	hdr.add_child(_mk_btn("CLOSE", func() -> void: closed.emit()))

	_device_lbl = Label.new()
	_device_lbl.add_theme_font_size_override("font_size", 11)
	_device_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	vbox.add_child(_device_lbl)

	_axis_preview_lbl = Label.new()
	_axis_preview_lbl.text = "Axis Preview · Stick (0.00, 0.00) · Twist 0.00 · Thr 0% · Mid-Deflection Gain 0.47"
	_axis_preview_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_axis_preview_lbl.add_theme_font_size_override("font_size", 10)
	_axis_preview_lbl.add_theme_color_override("font_color", Color("d8e4f5"))
	vbox.add_child(_axis_preview_lbl)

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
	btn_row.add_child(_mk_btn("SWAP ROLES", func() -> void:
		if _pilot_ref != null:
			_pilot_ref.swap_roles()
			refresh()
	))
	btn_row.add_child(_mk_btn("QUICK SWAP L <-> R", func() -> void: quick_swap_hands()))
	btn_row.add_child(_mk_btn("CONFIRM ROLES", func() -> void:
		if _pilot_ref != null:
			_pilot_ref.confirm_roles()
			refresh()
	))
	btn_row.add_child(_mk_btn("TEST LEDS", func() -> void:
		if _schematic != null:
			var cur := not bool(_schematic.active_buttons.get("trigger", false))
			for bk in _schematic.active_buttons:
				_schematic.active_buttons[bk] = cur
			_schematic.queue_redraw()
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
	tune_row.add_child(_mk_btn("RESET CURVE", func() -> void: reset_tuning()))

	# Live filterable keybind table
	var filt_row := HBoxContainer.new()
	filt_row.add_theme_constant_override("separation", 6)
	vbox.add_child(filt_row)
	var fl := Label.new()
	fl.text = "FILTER KEYBINDS:"
	fl.add_theme_font_size_override("font_size", 10)
	fl.add_theme_color_override("font_color", Color("8de4dd"))
	filt_row.add_child(fl)
	_filter_edit = LineEdit.new()
	_filter_edit.placeholder_text = "Type e.g. rail, rcs, cic, dock, camera..."
	_filter_edit.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_filter_edit.text_changed.connect(func(txt: String) -> void: filter_bindings(txt))
	filt_row.add_child(_filter_edit)

	var scroll := ScrollContainer.new()
	scroll.custom_minimum_size = Vector2(0, 148)
	scroll.size_flags_vertical = Control.SIZE_EXPAND_FILL
	scroll.focus_mode = Control.FOCUS_NONE
	vbox.add_child(scroll)

	_bind_list = VBoxContainer.new()
	_bind_list.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_bind_list.add_theme_constant_override("separation", 3)
	scroll.add_child(_bind_list)

	_sync_from_pilot()
	filter_bindings("")
	refresh()


func filter_bindings(query: String) -> void:
	if _bind_list == null:
		return
	for ch in _bind_list.get_children():
		ch.queue_free()
	var q := query.strip_edges().to_lower()
	_visible_bind_count = 0
	for row in KEYBIND_ROWS:
		var hay := ("%s %s %s %s" % [row[0], row[1], row[2], row[3]]).to_lower()
		if not q.is_empty() and not (q in hay):
			continue
		var l := Label.new()
		l.text = "[%-7s] %-34s |  %-24s |  %s" % [row[0], row[1], row[2], row[3]]
		l.add_theme_font_override("font", ExpanseTheme.mono_font())
		l.add_theme_font_size_override("font_size", 10)
		l.add_theme_color_override("font_color", Color("d8e4f5"))
		_bind_list.add_child(l)
		_visible_bind_count += 1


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


func evaluate_curve_response(raw_mag: float) -> float:
	var mag := clampf(absf(raw_mag), 0.0, 1.0)
	if mag <= _deadzone:
		return 0.0
	return clampf(pow((mag - _deadzone) / maxf(0.01, 1.0 - _deadzone), _curve), 0.0, 1.0)


func quick_swap_hands() -> void:
	if _pilot_ref != null:
		_pilot_ref.swap_roles()
		_pilot_ref.confirm_roles()
	refresh()
	if _device_lbl != null and _pilot_ref != null:
		var roles: Dictionary = _pilot_ref.role_assignments
		_device_lbl.text = "Swapped L <-> R & confirmed | Stick: %s | Throttle: %s" % [
			str(roles.get("flight_stick", -1)), str(roles.get("throttle", -1))
		]


func reset_tuning() -> void:
	_deadzone = 0.05
	_curve = 1.00
	_apply_tuning()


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
			if _pilot_ref.has_method("button_states"):
				var bst: Dictionary = _pilot_ref.button_states()
				for bk in _schematic.active_buttons:
					if bst.has(bk):
						_schematic.active_buttons[bk] = bool(bst[bk])
		_schematic.queue_redraw()
	if _axis_preview_lbl != null:
		var mid_gain := evaluate_curve_response(0.50)
		var sx := _schematic.stick_xy.x if _schematic != null else 0.0
		var sy := _schematic.stick_xy.y if _schematic != null else 0.0
		var tw := _schematic.stick_twist if _schematic != null else 0.0
		var th := (_schematic.thr_lever * 100.0) if _schematic != null else 0.0
		_axis_preview_lbl.text = "Axis Preview · Stick (%.2f, %.2f) · Twist %.2f · Thr %.0f%% · 50%% Deflection Gain %.2f (DZ %.2f / EXP %.2f)" % [
			sx, sy, tw, th, mid_gain, _deadzone, _curve
		]
	if _device_lbl != null:
		if _pilot_ref == null:
			_device_lbl.text = "Devices: 0 USB controllers detected — Keyboard & Mouse active fallback (plug in sticks and press DUAL-VKB PRESET)"
		else:
			var devs: Array = _pilot_ref.connected_devices()
			var roles: Dictionary = _pilot_ref.role_assignments
			_device_lbl.text = "Detected USB Controllers: %d  |  Flight Stick: %s  |  Throttle: %s  |  Use QUICK SWAP L <-> R if hands are mirrored" % [
				devs.size(), str(roles.get("flight_stick", -1)), str(roles.get("throttle", -1))
			]
