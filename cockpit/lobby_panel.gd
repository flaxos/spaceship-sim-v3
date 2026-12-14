extends PanelContainer

const ExpanseTheme = preload("res://theme/expanse_theme.gd")
const ReadoutLabels = preload("res://readout_labels.gd")

signal connect_requested(host: String, port: int, token: String)
signal select_ship_requested(ship_id: String)
signal seat_toggle_requested(seat: String, claim: bool)
signal watch_officer_requested(seat: String, enabled: bool, doctrine: String)
signal ready_toggled(ready: bool)
signal closed_requested

var _hdr_lbl: Label
var _host_edit: LineEdit
var _port_edit: LineEdit
var _token_edit: LineEdit
var _roster_box: VBoxContainer
var _ready_lbl: Label
var _ready_btn: Button

var _cur_ship := ""
var _held_seats: Array = []
var _you_ready := false
var _last_sig := ""


func _ready() -> void:
	visible = false
	custom_minimum_size = Vector2(720, 384)
	theme = ExpanseTheme.build_theme()
	ExpanseTheme.apply_glass_panel(self, "accent_teal", "DEFAULT", 10, 2)

	var vbox := VBoxContainer.new()
	vbox.add_theme_constant_override("separation", 6)
	add_child(vbox)

	var top := HBoxContainer.new()
	top.add_theme_constant_override("separation", 6)
	vbox.add_child(top)
	_hdr_lbl = Label.new()
	_hdr_lbl.text = "SQUADRON LOBBY // CREW & SHIP ASSIGNMENT [SHIFT+F10]"
	_hdr_lbl.add_theme_font_size_override("font_size", 11)
	_hdr_lbl.add_theme_color_override("font_color", Color("7ce8ff"))
	_hdr_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_hdr_lbl.clip_text = true
	top.add_child(_hdr_lbl)
	var close_btn := _btn("ENTER BRIDGE", Color("62f5a8"))
	close_btn.pressed.connect(func() -> void:
		visible = false
		closed_requested.emit()
	)
	top.add_child(close_btn)

	# Connection / LAN Join Bar
	var join_row := HBoxContainer.new()
	join_row.add_theme_constant_override("separation", 5)
	vbox.add_child(join_row)
	_host_edit = _edit("127.0.0.1", "Host IP", 128)
	join_row.add_child(_host_edit)
	_port_edit = _edit("", "Port", 66)
	join_row.add_child(_port_edit)
	_token_edit = _edit("", "Token", 120)
	join_row.add_child(_token_edit)
	var conn_btn := _btn("CONNECT", Color("8de4dd"))
	conn_btn.pressed.connect(func() -> void:
		var h: String = _host_edit.text.strip_edges()
		var p: int = int(_port_edit.text.strip_edges()) if _port_edit.text.strip_edges().is_valid_int() else 0
		if not h.is_empty() and p > 0:
			connect_requested.emit(h, p, _token_edit.text.strip_edges())
	)
	join_row.add_child(conn_btn)

	var roster_scroll := ScrollContainer.new()
	roster_scroll.follow_focus = true
	roster_scroll.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
	roster_scroll.size_flags_vertical = Control.SIZE_EXPAND_FILL
	vbox.add_child(roster_scroll)
	_roster_box = VBoxContainer.new()
	_roster_box.add_theme_constant_override("separation", 5)
	_roster_box.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	roster_scroll.add_child(_roster_box)

	var footer := HBoxContainer.new()
	footer.add_theme_constant_override("separation", 8)
	vbox.add_child(footer)
	_ready_lbl = Label.new()
	_ready_lbl.text = "READY CREW: 0 · STATUS: NOT READY"
	_ready_lbl.add_theme_font_size_override("font_size", 10)
	_ready_lbl.add_theme_color_override("font_color", Color("ffb275"))
	_ready_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	footer.add_child(_ready_lbl)
	_ready_btn = _btn("SET READY", Color("62f5a8"))
	_ready_btn.pressed.connect(func() -> void: ready_toggled.emit(not _you_ready))
	footer.add_child(_ready_btn)


func set_connection_info(host_val: String, port_val: int, token_val: String) -> void:
	if _host_edit != null and not host_val.is_empty():
		_host_edit.text = host_val
	if _port_edit != null and port_val > 0:
		_port_edit.text = str(port_val)
	if _token_edit != null and not token_val.is_empty():
		_token_edit.text = token_val


func update_state(snapshot: Dictionary) -> void:
	if snapshot.is_empty():
		return
	_cur_ship = str(snapshot.get("ship_id", ""))
	_held_seats = snapshot.get("held_seats", [])
	var sq: Variant = snapshot.get("squadron_state")
	if not sq is Dictionary:
		return
	var sq_d: Dictionary = sq
	var my_sess := str(snapshot.get("session", ""))
	var ho_raw: Variant = snapshot.get("handoff_offers")
	var ho: Dictionary = ho_raw if ho_raw is Dictionary else {}
	_you_ready = bool(sq_d.get("you_ready", false))
	var rcnt: int = int(sq_d.get("ready_count", 0))
	var sess_tag := (" · SESS %s" % my_sess) if not my_sess.is_empty() else ""
	var cur_ship_disp := ReadoutLabels.contact_name(_cur_ship) if not _cur_ship.is_empty() else "—"
	_ready_lbl.text = "READY CREW: %d · SHIP %s%s · %s" % [rcnt, cur_ship_disp, sess_tag, "READY" if _you_ready else "NOT READY"]
	_ready_lbl.add_theme_color_override("font_color", Color("62f5a8") if _you_ready else Color("ffb275"))
	_ready_btn.text = "UNREADY" if _you_ready else "SET READY"

	var sig := "%s|%s|%s|%s|%s" % [_cur_ship, my_sess, str(_held_seats), JSON.stringify(ho), JSON.stringify(sq_d)]
	if sig == _last_sig:
		return
	_last_sig = sig

	for child in _roster_box.get_children():
		_roster_box.remove_child(child)
		child.queue_free()

	var ships: Array = sq_d.get("ships", [])
	for item in ships:
		if not item is Dictionary:
			continue
		var sinfo: Dictionary = item
		var sid: String = str(sinfo.get("ship_id", ""))
		var ship_disp: String = ReadoutLabels.contact_name(sid)
		var hull: String = str(sinfo.get("hull_id", ""))
		var hull_disp: String = ReadoutLabels.text(hull)
		var fac: String = str(sinfo.get("faction", "")).to_upper()
		var is_cur: bool = (sid == _cur_ship)

		var row := HFlowContainer.new()
		row.add_theme_constant_override("separation", 4)
		var board_btn := _btn(("%s (%s)" % [ship_disp, fac]), Color("62f5a8") if is_cur else Color("8de4dd"))
		board_btn.custom_minimum_size = Vector2(182, 0)
		board_btn.disabled = is_cur or not _held_seats.is_empty()
		board_btn.tooltip_text = "Present ship" if is_cur else ("Release your watch before boarding" if not _held_seats.is_empty() else "Board " + ship_disp)
		var ship_arg: String = sid
		board_btn.pressed.connect(func() -> void: select_ship_requested.emit(ship_arg))
		row.add_child(board_btn)

		var h_lbl := Label.new()
		h_lbl.text = hull_disp
		h_lbl.custom_minimum_size = Vector2(138, 0)
		h_lbl.clip_text = true
		h_lbl.tooltip_text = hull_disp
		h_lbl.add_theme_font_size_override("font_size", 10)
		h_lbl.add_theme_color_override("font_color", Color("a0a9bc"))
		row.add_child(h_lbl)

		var seats_dict: Dictionary = sinfo.get("seats", {})
		for st_key in sinfo.get("enabled_seats", []):
			var st: String = str(st_key)
			var status_str: String = str(seats_dict.get(st, "OPEN"))
			var st_short: String = {"command": "CMD", "engineering": "ENG", "tactical": "TAC"}.get(st, st.to_upper())
			var on_this: bool = is_cur and (st in _held_seats)
			var hof_pair: Variant = ho.get(st) if is_cur and ho.has(st) else null
			var hof_to_me: bool = (hof_pair is Dictionary and not my_sess.is_empty() and str((hof_pair as Dictionary).get("to", "")) == my_sess)
			var hof_active: bool = (hof_pair is Dictionary)
			var col: Color = Color("62f5a8") if (on_this or hof_to_me) else (Color("ffb275") if (status_str == "AI" or hof_active) else (Color("7ce8ff") if status_str == "HUMAN" else Color("f2ecdf")))
			var btn_tag: String = "IN" if hof_to_me else ("HOF" if hof_active else status_str.left(3))
			var sbtn := _btn("%s:%s" % [st_short, btn_tag], col)
			sbtn.custom_minimum_size = Vector2(74, 0)
			if hof_active:
				var hp: Dictionary = hof_pair
				sbtn.tooltip_text = "%s handoff pending (%s -> %s)" % [st.capitalize(), str(hp.get("from", "")), str(hp.get("to", ""))]
			else:
				sbtn.tooltip_text = "%s watch · %s" % [st.capitalize(), status_str.capitalize()]
			sbtn.disabled = (not is_cur) or (status_str == "HUMAN" and not on_this)
			var seat_arg: String = st
			var held_arg: bool = on_this
			sbtn.pressed.connect(func() -> void: seat_toggle_requested.emit(seat_arg, not held_arg))
			row.add_child(sbtn)

			if is_cur and status_str != "HUMAN":
				var ai_on: bool = (status_str == "AI")
				var aibtn := _btn("AI" if ai_on else "+AI", Color("62f5a8") if ai_on else Color("a0a9bc"))
				aibtn.custom_minimum_size = Vector2(30, 0)
				var doc: String = str((sinfo.get("doctrines", {}) as Dictionary).get(st, "CONSERVATIVE"))
				aibtn.pressed.connect(func() -> void: watch_officer_requested.emit(seat_arg, not ai_on, doc))
				row.add_child(aibtn)

		_roster_box.add_child(row)


func _edit(val: String, ph: String, min_w: float) -> LineEdit:
	var e := LineEdit.new()
	e.text = val
	e.placeholder_text = ph
	e.custom_minimum_size = Vector2(min_w, 22)
	e.add_theme_font_size_override("font_size", 10)
	return e


func _btn(caption: String, col: Color) -> Button:
	var b := Button.new()
	b.text = caption
	b.focus_mode = Control.FOCUS_ALL
	b.add_theme_font_size_override("font_size", 10)
	b.add_theme_color_override("font_color", col)
	return b
