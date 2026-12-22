extends PanelContainer

const Navball = preload("res://navball.gd")
const ExpanseTheme = preload("res://theme/expanse_theme.gd")

signal heading_requested(heading_deg: float, pitch_deg: float, roll_deg: float)
signal assist_preset_requested(mode: String, target_id: Variant)
signal hard_flip_requested(countdown_s: float)
signal abort_requested
signal sas_toggle_requested
signal juice_requested

var navball: Control
var ui_font_scale := 1.0
var palette_mode := "DEFAULT"
var _title_lbl: Label
var _att_lbl: Label
var _hdg_val_lbl: Label
var _pit_val_lbl: Label
var _sas_btn: Button
var _juice_btn: Button
var _hard_flip_btn: Button
var _arm_flip_btn: Button
var _cmd_hdg := 0.0
var _cmd_pit := 0.0
var _cur_hdg := 0.0
var _cur_pit := 0.0
var _cur_sas := true
var _selected_target := ""
var _beacon_id := "approach_beacon"
var _last_sig := ""


func _ready() -> void:
	clip_contents = true
	custom_minimum_size = Vector2(226, 396)
	theme = ExpanseTheme.build_theme(palette_mode, ui_font_scale)
	ExpanseTheme.apply_glass_panel(self, "border_muted", palette_mode, 8, 1)

	var body_scroll := ScrollContainer.new()
	body_scroll.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	body_scroll.size_flags_vertical = Control.SIZE_EXPAND_FILL
	body_scroll.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
	body_scroll.focus_mode = Control.FOCUS_NONE
	add_child(body_scroll)

	var vbox := VBoxContainer.new()
	vbox.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	vbox.add_theme_constant_override("separation", 5)
	body_scroll.add_child(vbox)

	var title := Label.new()
	_title_lbl = title
	title.text = "HEADING & ATTITUDE"
	title.add_theme_font_size_override("font_size", 11)
	title.add_theme_color_override("font_color", Color("8de4dd"))
	vbox.add_child(title)

	_att_lbl = Label.new()
	_att_lbl.text = "Heading 000°
Pitch +00° · Roll +00°"
	_att_lbl.add_theme_font_size_override("font_size", 11)
	_att_lbl.add_theme_color_override("font_color", Color("f2ecdf"))
	vbox.add_child(_att_lbl)

	var nb_wrap := CenterContainer.new()
	vbox.add_child(nb_wrap)
	navball = Navball.new()
	navball.custom_minimum_size = Vector2(166, 166)
	nb_wrap.add_child(navball)

	var hdg_row := HBoxContainer.new()
	hdg_row.add_theme_constant_override("separation", 3)
	vbox.add_child(hdg_row)
	_hdg_val_lbl = Label.new()
	_hdg_val_lbl.text = "Heading 000"
	_hdg_val_lbl.custom_minimum_size = Vector2(76, 0)
	_hdg_val_lbl.add_theme_font_size_override("font_size", 10)
	_hdg_val_lbl.add_theme_color_override("font_color", Color("62f5a8"))
	hdg_row.add_child(_hdg_val_lbl)
	for delta in [-15.0, -5.0, 5.0, 15.0]:
		var btn := _btn("%+.0f" % delta)
		var d: float = delta
		btn.pressed.connect(func() -> void:
			_cmd_hdg = fposmod(_cmd_hdg + d, 360.0)
			_sync_dial_labels()
		)
		hdg_row.add_child(btn)

	var pit_row := HBoxContainer.new()
	pit_row.add_theme_constant_override("separation", 3)
	vbox.add_child(pit_row)
	_pit_val_lbl = Label.new()
	_pit_val_lbl.text = "Pitch +00"
	_pit_val_lbl.custom_minimum_size = Vector2(76, 0)
	_pit_val_lbl.add_theme_font_size_override("font_size", 10)
	_pit_val_lbl.add_theme_color_override("font_color", Color("62f5a8"))
	pit_row.add_child(_pit_val_lbl)
	for delta in [-15.0, -5.0, 5.0, 15.0]:
		var btn := _btn("%+.0f" % delta)
		var d: float = delta
		btn.pressed.connect(func() -> void:
			_cmd_pit = clampf(_cmd_pit + d, -90.0, 90.0)
			_sync_dial_labels()
		)
		pit_row.add_child(btn)

	var cmd_row := HBoxContainer.new()
	cmd_row.add_theme_constant_override("separation", 4)
	vbox.add_child(cmd_row)
	var slew_btn := _btn("Turn")
	slew_btn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	slew_btn.add_theme_color_override("font_color", Color("62f5a8"))
	slew_btn.pressed.connect(func() -> void: heading_requested.emit(_cmd_hdg, _cmd_pit, 0.0))
	cmd_row.add_child(slew_btn)
	var sync_btn := _btn("Now")
	sync_btn.tooltip_text = "Copy the current heading and pitch into the turn controls"
	sync_btn.pressed.connect(func() -> void:
		_cmd_hdg = snappedf(_cur_hdg, 1.0)
		_cmd_pit = clampf(snappedf(_cur_pit, 1.0), -90.0, 90.0)
		_sync_dial_labels()
	)
	cmd_row.add_child(sync_btn)
	_sas_btn = _btn("SAS ON")
	_sas_btn.tooltip_text = "Attitude stability assistance"
	_sas_btn.pressed.connect(func() -> void: sas_toggle_requested.emit())
	cmd_row.add_child(_sas_btn)
	_juice_btn = _btn("Juice 3")
	_juice_btn.add_theme_color_override("font_color", Color("ffb275"))
	_juice_btn.pressed.connect(func() -> void: juice_requested.emit())
	cmd_row.add_child(_juice_btn)

	var p_row1 := HBoxContainer.new()
	p_row1.add_theme_constant_override("separation", 4)
	vbox.add_child(p_row1)
	for pair in [["TRAVEL", "ALIGN_PROGRADE"], ["REVERSE", "FLIP_RETROGRADE"], ["TARGET", "ALIGN_TARGET"], ["HOLD", "HOLD_ATTITUDE"]]:
		var btn := _btn(pair[0])
		btn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		var m: String = pair[1]
		btn.pressed.connect(func() -> void:
			var tid: Variant = (_selected_target if not _selected_target.is_empty() else _beacon_id) if m == "ALIGN_TARGET" else null
			assist_preset_requested.emit(m, tid)
		)
		p_row1.add_child(btn)

	var p_row2 := HBoxContainer.new()
	p_row2.add_theme_constant_override("separation", 4)
	vbox.add_child(p_row2)
	var nrm_up := _btn("+NRM")
	nrm_up.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	nrm_up.pressed.connect(func() -> void:
		_cmd_pit = 90.0
		_sync_dial_labels()
		heading_requested.emit(_cmd_hdg, 90.0, 0.0)
	)
	p_row2.add_child(nrm_up)
	var nrm_dn := _btn("-NRM")
	nrm_dn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	nrm_dn.pressed.connect(func() -> void:
		_cmd_pit = -90.0
		_sync_dial_labels()
		heading_requested.emit(_cmd_hdg, -90.0, 0.0)
	)
	p_row2.add_child(nrm_dn)
	var kv_btn := _btn("STOP DRIFT")
	kv_btn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	kv_btn.pressed.connect(func() -> void: assist_preset_requested.emit("KILL_VELOCITY", null))
	p_row2.add_child(kv_btn)
	var ab_btn := _btn("ABORT")
	ab_btn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	ab_btn.add_theme_color_override("font_color", Color("fd826b"))
	ab_btn.pressed.connect(func() -> void: abort_requested.emit())
	p_row2.add_child(ab_btn)

	var p_row3 := HBoxContainer.new()
	p_row3.add_theme_constant_override("separation", 4)
	vbox.add_child(p_row3)
	_hard_flip_btn = _btn("FLIP & BURN")
	_hard_flip_btn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_hard_flip_btn.tooltip_text = "Hard Expanse flip & burn [Shift+B] — immediate combat flip and full braking burn"
	_hard_flip_btn.add_theme_color_override("font_color", Color("ff8a5b"))
	_hard_flip_btn.pressed.connect(func() -> void: hard_flip_requested.emit(0.0))
	p_row3.add_child(_hard_flip_btn)
	_arm_flip_btn = _btn("ARM 3s")
	_arm_flip_btn.tooltip_text = "Arm 3-second crew-brace countdown [Alt+Shift+B]; press Shift+B early for Mark"
	_arm_flip_btn.add_theme_color_override("font_color", Color("ffd166"))
	_arm_flip_btn.pressed.connect(func() -> void: hard_flip_requested.emit(3.0))
	p_row3.add_child(_arm_flip_btn)


func update_state(snapshot: Dictionary, selected_target: String = "") -> void:
	if snapshot.is_empty():
		return
	var sig := "%s/%s/%s|%s|%s|%s|%.1f" % [
		str(snapshot.get("epoch", "")),
		str(snapshot.get("ship_id", "")),
		str(snapshot.get("revision", -1)),
		selected_target,
		str(snapshot.get("assist_mode", "")),
		str(snapshot.get("assist_phase", "")),
		float(snapshot.get("hard_flip_countdown_s", 0.0)),
	]
	if sig == _last_sig:
		return
	_last_sig = sig
	if not selected_target.is_empty():
		_selected_target = selected_target
	_beacon_id = str(snapshot.get("beacon_id", "approach_beacon"))
	_cur_hdg = float(snapshot.get("heading_deg", 0.0))
	_cur_pit = float(snapshot.get("pitch_deg", 0.0))
	var cur_rol := float(snapshot.get("roll_deg", 0.0))
	_att_lbl.text = "Heading %03d°
Pitch %+03d° · Roll %+03d°" % [int(round(_cur_hdg)) % 360, int(round(_cur_pit)), int(round(cur_rol))]
	_cur_sas = bool(snapshot.get("sas_enabled", true))
	_sas_btn.text = "SAS ON" if _cur_sas else "SAS OFF"
	_sas_btn.add_theme_color_override("font_color", Color("8de4dd") if _cur_sas else Color("ffb275"))
	if _juice_btn != null:
		var doses := int(snapshot.get("juice_doses", 3))
		var j_act := bool(snapshot.get("juice_active", false))
		_juice_btn.text = "Juice active" if j_act else "Juice %d" % doses
		_juice_btn.add_theme_color_override("font_color", Color("62f5a8") if j_act else (Color("a0a9bc") if doses <= 0 else Color("ffb275")))
	if _hard_flip_btn != null:
		var is_brace := str(snapshot.get("assist_mode", "")).to_upper() == "HARD_FLIP_BURN" and str(snapshot.get("assist_phase", "")).to_upper() == "BRACE"
		var cd_rem := float(snapshot.get("hard_flip_countdown_s", 0.0))
		_hard_flip_btn.text = ("MARK NOW! (%.1fs)" % cd_rem) if (is_brace and cd_rem > 0.0) else ("MARK NOW!" if is_brace else "FLIP & BURN")
		_hard_flip_btn.add_theme_color_override("font_color", Color("62f5a8") if is_brace else Color("ff8a5b"))
	if navball != null:
		navball.update_state(snapshot, selected_target)


func _sync_dial_labels() -> void:
	_hdg_val_lbl.text = "Heading %03d" % (int(round(_cmd_hdg)) % 360)
	_pit_val_lbl.text = "Pitch %+03d" % int(round(_cmd_pit))


func _btn(caption: String) -> Button:
	var b := Button.new()
	b.text = caption
	b.focus_mode = Control.FOCUS_NONE
	b.add_theme_font_size_override("font_size", 10)
	return b


func apply_ui_scale(scale_val: float, pmode: String = "") -> void:
	ui_font_scale = clampf(scale_val, 0.85, 1.45)
	if not pmode.is_empty():
		palette_mode = pmode
	theme = ExpanseTheme.build_theme(palette_mode, ui_font_scale)
	ExpanseTheme.apply_glass_panel(self, "border_muted", palette_mode, 8, 1)
	if navball != null and navball.has_method("set_palette_mode"):
		navball.set_palette_mode(palette_mode)
	var hdr_sz := maxi(11, int(round(12.0 * ui_font_scale)))
	var lbl_sz := maxi(10, int(round(11.0 * ui_font_scale)))
	# Keep compact rail button text crisp while preserving the 226px left-rail width envelope
	var btn_sz := maxi(10, int(round(10.0 * minf(ui_font_scale, 1.22))))
	for node in find_children("*", "Label", true, false):
		var l := node as Label
		l.add_theme_font_size_override("font_size", hdr_sz if l in [_title_lbl, _att_lbl] else lbl_sz)
	for node in find_children("*", "Button", true, false):
		(node as Button).add_theme_font_size_override("font_size", btn_sz)
