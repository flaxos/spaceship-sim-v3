extends PanelContainer

const DOCTRINES := ["CONSERVATIVE", "AGGRESSIVE", "STEALTH"]
const DC_DECKS := [["AUTO", ""], ["BRDG", "bridge"], ["OPS", "ops_deck"], ["ENG", "engineering"], ["DRV", "drive_bay"], ["MAG", "magazine"], ["CRGO", "cargo_bay"]]
const IFF_MODES := ["DARK", "MERCHANT", "COALITION", "CUSTOM"]

signal seat_toggle_requested(seat: String, claim: bool)
signal command_requested(action: String, params: Dictionary)
signal watch_officer_requested(seat: String, enabled: bool, doctrine: String)
signal c2_order_requested(payload: Dictionary)

var _status_lbl: Label
var _claim_btn: Button
var _alert_lbl: Label
var _alert_btns: Dictionary = {}
var _dc_btns: Dictionary = {}
var _iff_btn: Button
var _ovr_btns: Dictionary = {}
var _wo_rows: Dictionary = {}
var _hail_tgt: LineEdit
var _hail_txt: LineEdit
var _map_slot: VBoxContainer
var _c2_slot: VBoxContainer
var _fleet_map: Control

var _held := false
var _alert_cond := "GREEN"
var _dc_prio := ""
var _iff_mode := "COALITION"
var _ovr_state := {"engineering": false, "ops": false}
var _wo_state := {}


func _ready() -> void:
	visible = false
	custom_minimum_size = Vector2(692, 416)
	var style := StyleBoxFlat.new()
	style.bg_color = Color(0.028, 0.043, 0.078, 0.96)
	style.border_color = Color("ffb275")
	style.set_border_width_all(2)
	style.set_corner_radius_all(12)
	style.set_content_margin_all(8)
	add_theme_stylebox_override("panel", style)

	var vbox := VBoxContainer.new()
	vbox.add_theme_constant_override("separation", 5)
	add_child(vbox)

	var top := HBoxContainer.new()
	top.add_theme_constant_override("separation", 6)
	vbox.add_child(top)
	_status_lbl = Label.new()
	_status_lbl.text = "COMMAND CIC // WATCH STANDING [F12]"
	_status_lbl.add_theme_font_size_override("font_size", 11)
	_status_lbl.add_theme_color_override("font_color", Color("ffb275"))
	_status_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_status_lbl.clip_text = true
	top.add_child(_status_lbl)
	_claim_btn = _btn("CLAIM CMD", Color("f2ecdf"))
	_claim_btn.pressed.connect(func() -> void: seat_toggle_requested.emit("command", not _held))
	top.add_child(_claim_btn)

	var cols := HBoxContainer.new()
	cols.add_theme_constant_override("separation", 8)
	cols.size_flags_vertical = Control.SIZE_EXPAND_FILL
	vbox.add_child(cols)

	# Left column: FleetMap slot (S27) + Alert Condition + DC Priority + IFF + Overrides
	var left_col := VBoxContainer.new()
	left_col.custom_minimum_size = Vector2(328, 0)
	left_col.add_theme_constant_override("separation", 4)
	cols.add_child(left_col)

	_map_slot = VBoxContainer.new()
	_map_slot.add_theme_constant_override("separation", 3)
	left_col.add_child(_map_slot)

	_alert_lbl = _lbl("CONDITION GREEN · DC AUTO · IFF COALITION", Color("62f5a8"))
	left_col.add_child(_alert_lbl)

	var alert_row := HBoxContainer.new()
	alert_row.add_theme_constant_override("separation", 3)
	alert_row.add_child(_lbl("ALERT:", Color("8de4dd")))
	for cond in ["GREEN", "YELLOW", "RED"]:
		var col_c := Color("62f5a8") if cond == "GREEN" else (Color("ffb275") if cond == "YELLOW" else Color("fd826b"))
		var ab := _btn(cond.left(3), col_c)
		ab.custom_minimum_size = Vector2(44, 0)
		var c_val: String = cond
		ab.pressed.connect(func() -> void: command_requested.emit("battle_stations", {"condition": c_val}))
		alert_row.add_child(ab)
		_alert_btns[cond] = ab
	_iff_btn = _btn("IFF:COAL", Color("8de4dd"))
	_iff_btn.pressed.connect(_cycle_iff)
	alert_row.add_child(_iff_btn)
	left_col.add_child(alert_row)

	var dc_row := HBoxContainer.new()
	dc_row.add_theme_constant_override("separation", 2)
	dc_row.add_child(_lbl("DC:", Color("ffb275")))
	for pair in DC_DECKS:
		var db := _btn(pair[0], Color("f2ecdf"))
		db.custom_minimum_size = Vector2(36, 0)
		var dk: String = pair[1]
		db.pressed.connect(func() -> void: command_requested.emit("dc_priority", {"deck": null if dk.is_empty() else dk}))
		dc_row.add_child(db)
		_dc_btns[dk] = db
	left_col.add_child(dc_row)

	var ovr_row := HBoxContainer.new()
	ovr_row.add_theme_constant_override("separation", 4)
	ovr_row.add_child(_lbl("OVERRIDE:", Color("b5c4fb")))
	for s_pair in [["ENG", "engineering"], ["OPS", "ops"]]:
		var ob := _btn("OVR %s OFF" % s_pair[0], Color("a0a9bc"))
		var s_name: String = s_pair[1]
		ob.pressed.connect(func() -> void:
			var cur := bool(_ovr_state.get(s_name, false))
			command_requested.emit("override_delegate", {"seat": s_name, "enabled": not cur})
		)
		ovr_row.add_child(ob)
		_ovr_btns[s_name] = ob
	left_col.add_child(ovr_row)

	# Right column: Per-Seat AI Watch-Officers + Squadron C2 (S27) + Quick Hail
	var right_col := VBoxContainer.new()
	right_col.custom_minimum_size = Vector2(340, 0)
	right_col.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	right_col.add_theme_constant_override("separation", 4)
	cols.add_child(right_col)

	right_col.add_child(_lbl("AI WATCH-OFFICERS (YIELD ON HUMAN CLAIM)", Color("8de4dd")))
	for seat_pair in [["helm", "HELM"], ["engineering", "ENG "], ["ops", "OPS "], ["command", "CMD "]]:
		var seat_id: String = seat_pair[0]
		var row := HBoxContainer.new()
		row.add_theme_constant_override("separation", 4)
		var slbl := _lbl("%s:" % seat_pair[1], Color("f2ecdf"))
		slbl.custom_minimum_size = Vector2(40, 0)
		row.add_child(slbl)
		var tog := _btn("AI OFF", Color("a0a9bc"))
		tog.custom_minimum_size = Vector2(62, 0)
		tog.pressed.connect(func() -> void:
			var cur: Dictionary = _wo_state.get(seat_id, {})
			var en := not bool(cur.get("enabled", false))
			var doc := str(cur.get("doctrine", "CONSERVATIVE"))
			watch_officer_requested.emit(seat_id, en, doc)
		)
		row.add_child(tog)
		var doc_btn := _btn("CONS", Color("ffb275"))
		doc_btn.custom_minimum_size = Vector2(54, 0)
		doc_btn.pressed.connect(func() -> void:
			var cur: Dictionary = _wo_state.get(seat_id, {})
			var doc := str(cur.get("doctrine", "CONSERVATIVE"))
			var idx := (DOCTRINES.find(doc) + 1) % DOCTRINES.size()
			watch_officer_requested.emit(seat_id, true, DOCTRINES[idx])
		)
		row.add_child(doc_btn)
		var st_lbl := _lbl("OPEN", Color("a0a9bc"))
		st_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		st_lbl.clip_text = true
		row.add_child(st_lbl)
		right_col.add_child(row)
		_wo_rows[seat_id] = {"row": row, "tog": tog, "doc": doc_btn, "st": st_lbl}

	_c2_slot = VBoxContainer.new()
	_c2_slot.add_theme_constant_override("separation", 3)
	right_col.add_child(_c2_slot)

	var hail_row := HBoxContainer.new()
	hail_row.add_theme_constant_override("separation", 4)
	_hail_tgt = LineEdit.new()
	_hail_tgt.placeholder_text = "target"
	_hail_tgt.custom_minimum_size = Vector2(88, 22)
	_hail_tgt.add_theme_font_size_override("font_size", 10)
	hail_row.add_child(_hail_tgt)
	_hail_txt = LineEdit.new()
	_hail_txt.placeholder_text = "Hail message..."
	_hail_txt.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_hail_txt.add_theme_font_size_override("font_size", 10)
	hail_row.add_child(_hail_txt)
	var hail_btn := _btn("HAIL", Color("8de4dd"))
	hail_btn.pressed.connect(_submit_hail)
	hail_row.add_child(hail_btn)
	right_col.add_child(hail_row)


func set_fleet_map(map_ctrl: Control) -> void:
	if _fleet_map == map_ctrl or _map_slot == null:
		return
	_fleet_map = map_ctrl
	if map_ctrl != null and map_ctrl.get_parent() == null:
		_map_slot.add_child(map_ctrl)


func _submit_hail() -> void:
	var txt := _hail_txt.text.strip_edges()
	if txt.is_empty():
		return
	command_requested.emit("hail", {"target_id": _hail_tgt.text.strip_edges(), "text": txt})
	_hail_txt.text = ""


func _cycle_iff() -> void:
	var idx := (IFF_MODES.find(_iff_mode) + 1) % IFF_MODES.size()
	command_requested.emit("set_iff", {"mode": IFF_MODES[idx]})


func update_state(snapshot: Dictionary) -> void:
	if snapshot.is_empty():
		return
	var held_seats: Array = snapshot.get("held_seats", [])
	_held = "command" in held_seats
	var owners: Dictionary = snapshot.get("seat_owners", {})
	var cmd_avail := owners.has("command")
	_claim_btn.disabled = not cmd_avail
	if not cmd_avail:
		_claim_btn.text = "CMD N/A"
	else:
		_claim_btn.text = "RELEASE CMD" if _held else ("CLAIM CMD" if owners.get("command") == null else "CMD OCCUPIED")
	_claim_btn.add_theme_color_override("font_color", Color("62f5a8") if _held else Color("f2ecdf"))

	_alert_cond = str(snapshot.get("alert_condition", "GREEN")).to_upper()
	var dcp: Variant = snapshot.get("dc_priority_deck")
	_dc_prio = "" if dcp == null else str(dcp)
	_iff_mode = str(snapshot.get("iff_mode", "COALITION")).to_upper()
	_iff_btn.text = "IFF:%s" % _iff_mode.left(4)
	_alert_lbl.text = "COND %s · DC %s · IFF %s" % [_alert_cond, "AUTO" if _dc_prio.is_empty() else _dc_prio.to_upper(), _iff_mode]
	_alert_lbl.add_theme_color_override("font_color", Color("fd826b") if _alert_cond == "RED" else (Color("ffb275") if _alert_cond == "YELLOW" else Color("62f5a8")))
	for c in _alert_btns:
		var ab: Button = _alert_btns[c]
		var on: bool = (str(c) == _alert_cond)
		ab.modulate = Color(1.2, 1.2, 1.2) if on else Color(0.7, 0.7, 0.7)
	for dk in _dc_btns:
		var db: Button = _dc_btns[dk]
		db.add_theme_color_override("font_color", Color("62f5a8") if dk == _dc_prio else Color("f2ecdf"))

	var ovr: Variant = snapshot.get("command_overrides", {})
	if ovr is Dictionary:
		for sk in ["engineering", "ops"]:
			_ovr_state[sk] = bool(ovr.get(sk, false))
			if _ovr_btns.has(sk):
				var ob: Button = _ovr_btns[sk]
				var st_ok := bool(_ovr_state[sk])
				ob.text = "OVR %s %s" % ["ENG" if sk == "engineering" else "OPS", "ON" if st_ok else "OFF"]
				ob.add_theme_color_override("font_color", Color("62f5a8") if st_ok else Color("a0a9bc"))

	var wos: Variant = snapshot.get("watch_officers", {})
	var wo_active_cnt := 0
	if wos is Dictionary:
		_wo_state = wos
		for seat_id in _wo_rows:
			var widgets: Dictionary = _wo_rows[seat_id]
			var row: HBoxContainer = widgets.row
			row.visible = owners.has(seat_id)
			if not row.visible:
				continue
			var info: Dictionary = wos.get(seat_id, {})
			var en := bool(info.get("enabled", false))
			var act := bool(info.get("active", false))
			var doc := str(info.get("doctrine", "CONSERVATIVE"))
			if act:
				wo_active_cnt += 1
			var tog: Button = widgets.tog
			tog.text = "AI ON" if en else "AI OFF"
			tog.add_theme_color_override("font_color", Color("62f5a8") if act else (Color("ffb275") if en else Color("a0a9bc")))
			var doc_btn: Button = widgets.doc
			doc_btn.text = doc.left(4)
			var st_lbl: Label = widgets.st
			if owners.get(seat_id) != null:
				st_lbl.text = "HUMAN"
				st_lbl.add_theme_color_override("font_color", Color("8de4dd"))
			elif act:
				st_lbl.text = str(info.get("last_action", "ACTIVE"))
				st_lbl.add_theme_color_override("font_color", Color("62f5a8"))
			elif en:
				st_lbl.text = "ARMED (%s)" % doc.left(4)
				st_lbl.add_theme_color_override("font_color", Color("ffb275"))
			else:
				st_lbl.text = "OPEN"
				st_lbl.add_theme_color_override("font_color", Color("a0a9bc"))

	_status_lbl.text = "COMMAND %s [F12] · %s · WO:%d" % [
		"ACTIVE" if _held else "STANDBY", _alert_cond, wo_active_cnt
	]
	if _fleet_map != null and _fleet_map.has_method("update_map"):
		_fleet_map.update_map(snapshot)


func _lbl(text: String, color: Color) -> Label:
	var l := Label.new()
	l.text = text
	l.add_theme_font_size_override("font_size", 10)
	l.add_theme_color_override("font_color", color)
	return l


func _btn(text: String, color: Color) -> Button:
	var b := Button.new()
	b.text = text
	b.focus_mode = Control.FOCUS_NONE
	b.add_theme_font_size_override("font_size", 10)
	b.add_theme_color_override("font_color", color)
	return b
