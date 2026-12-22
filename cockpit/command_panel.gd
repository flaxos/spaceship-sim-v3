extends PanelContainer

const TacticalHolotable3D = preload("res://tactical_holotable_3d.gd")
const ExpanseTheme = preload("res://theme/expanse_theme.gd")
const ReadoutLabels = preload("res://readout_labels.gd")

const DOCTRINES := ["CONSERVATIVE", "AGGRESSIVE", "STEALTH"]
const DC_DECKS := [["AUTO", ""], ["BRDG", "bridge"], ["OPS", "ops_deck"], ["ENG", "engineering"], ["DRV", "drive_bay"], ["MAG", "magazine"], ["CRGO", "cargo_bay"]]
const IFF_MODES := ["DARK", "MERCHANT", "COALITION", "CUSTOM"]

signal seat_toggle_requested(seat: String, claim: bool)
signal command_requested(action: String, params: Dictionary)
signal watch_officer_requested(seat: String, enabled: bool, doctrine: String)
signal c2_order_requested(payload: Dictionary)
signal c2_response_requested(order_id: String, decision: String)

var _status_lbl: Label
var ui_font_scale := 1.0
var palette_mode := "DEFAULT"
var _claim_btn: Button
var _alert_lbl: Label
var _combat_lbl: Label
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
var _c2_ally_btn: Button
var _c2_btns: Dictionary = {}
var _c2_lbl: Label
var _c2_pend_row: HBoxContainer
var _c2_pend_lbl: Label
var _c2_pend_id := ""

var _held := false
var _alert_cond := "GREEN"
var _dc_prio := ""
var _iff_mode := "COALITION"
var _ovr_state := {"engineering": false, "ops": false}
var _wo_state := {}
var _ally_ids: Array[String] = []
var _selected_ally := ""
var _selected_tgt := ""
var _picked_pos := Vector3(1200.0, 0.0, 0.0)


func _ready() -> void:
	visible = false
	clip_contents = true
	custom_minimum_size = Vector2(720, 424)
	theme = ExpanseTheme.build_theme(palette_mode, ui_font_scale)
	ExpanseTheme.apply_glass_panel(self, "accent_amber", palette_mode, 8, 2)

	var body_scroll := ScrollContainer.new()
	body_scroll.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	body_scroll.size_flags_vertical = Control.SIZE_EXPAND_FILL
	body_scroll.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
	body_scroll.focus_mode = Control.FOCUS_NONE
	add_child(body_scroll)

	var vbox := VBoxContainer.new()
	vbox.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	vbox.size_flags_vertical = Control.SIZE_EXPAND_FILL
	vbox.add_theme_constant_override("separation", 5)
	body_scroll.add_child(vbox)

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

	var map_hdr := HBoxContainer.new()
	map_hdr.add_theme_constant_override("separation", 4)
	_map_slot.add_child(map_hdr)
	var mlbl := _lbl("THEATER HOLOTABLE", Color("ffb275"))
	mlbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	map_hdr.add_child(mlbl)
	var m_zoom := _btn("ZOOM", Color("8de4dd"))
	m_zoom.pressed.connect(func() -> void:
		if _fleet_map != null and _fleet_map.has_method("cycle_zoom"):
			_fleet_map.cycle_zoom()
	)
	map_hdr.add_child(m_zoom)
	var m_view := _btn("VIEW", Color("8de4dd"))
	m_view.pressed.connect(func() -> void:
		if _fleet_map != null and _fleet_map.has_method("cycle_view"):
			_fleet_map.cycle_view()
	)
	map_hdr.add_child(m_view)
	_fleet_map = TacticalHolotable3D.new()
	_fleet_map.custom_minimum_size = Vector2(320, 142)
	_fleet_map.configure_preset("COMMAND", false)
	_fleet_map.target_picked.connect(func(tid: String) -> void:
		if tid in _ally_ids:
			_selected_ally = tid
			_sync_ally_btn()
		else:
			_selected_tgt = tid
	)
	_fleet_map.coord_picked.connect(func(p: Vector3, _add_wpt: bool = false) -> void:
		_picked_pos = p
	)
	_map_slot.add_child(_fleet_map)

	_alert_lbl = _lbl("CONDITION GREEN · DC AUTO · IFF COALITION", Color("62f5a8"))
	left_col.add_child(_alert_lbl)
	_combat_lbl = _lbl("LOCK IDLE · INCOMING 0 · PDC STANDBY", Color("8de4dd"))
	_combat_lbl.clip_text = true
	left_col.add_child(_combat_lbl)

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
	for seat_pair in [["helm", "HELM"], ["engineering", "ENG "], ["ops", "OPS "], ["command", "CMD "], ["tactical", "TAC "]]:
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
		if seat_id == "tactical":
			row.hide()
		_wo_rows[seat_id] = {"row": row, "tog": tog, "doc": doc_btn, "st": st_lbl}

	_c2_slot = VBoxContainer.new()
	_c2_slot.add_theme_constant_override("separation", 3)
	right_col.add_child(_c2_slot)

	var c2_hdr := HBoxContainer.new()
	c2_hdr.add_theme_constant_override("separation", 3)
	c2_hdr.add_child(_lbl("C2:", Color("ffd166")))
	_c2_ally_btn = _btn("ALLY: —", Color("ffd166"))
	_c2_ally_btn.custom_minimum_size = Vector2(96, 0)
	_c2_ally_btn.pressed.connect(_cycle_ally)
	c2_hdr.add_child(_c2_ally_btn)
	for c_pair in [["WPT", "WAYPOINT"], ["FLNK", "FLANK_ARC"], ["HOLD", "HOLD_ELLIPSE"], ["TGT", "TARGET_PRIORITY"], ["TOT", "TOT_SALVO"]]:
		var cb := _btn(c_pair[0], Color("ffd166"))
		cb.custom_minimum_size = Vector2(40, 0)
		var ckind: String = c_pair[1]
		cb.pressed.connect(func() -> void: _emit_c2_order(ckind))
		c2_hdr.add_child(cb)
		_c2_btns[ckind] = cb
	_c2_slot.add_child(c2_hdr)
	_c2_lbl = _lbl("C2 LINK STANDBY · PICK MAP OR TARGET", Color("a0a9bc"))
	_c2_lbl.clip_text = true
	_c2_slot.add_child(_c2_lbl)
	_c2_pend_row = HBoxContainer.new()
	_c2_pend_row.add_theme_constant_override("separation", 4)
	_c2_pend_row.visible = false
	_c2_pend_lbl = _lbl("C2 PROPOSAL", Color("ffd166"))
	_c2_pend_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_c2_pend_lbl.clip_text = true
	_c2_pend_row.add_child(_c2_pend_lbl)
	var acc_btn := _btn("ACCEPT", Color("62f5a8"))
	acc_btn.pressed.connect(func() -> void:
		if not _c2_pend_id.is_empty():
			c2_response_requested.emit(_c2_pend_id, "ACCEPT")
	)
	_c2_pend_row.add_child(acc_btn)
	var ovr_btn := _btn("OVERRIDE", Color("fd826b"))
	ovr_btn.pressed.connect(func() -> void:
		if not _c2_pend_id.is_empty():
			c2_response_requested.emit(_c2_pend_id, "OVERRIDE")
	)
	_c2_pend_row.add_child(ovr_btn)
	_c2_slot.add_child(_c2_pend_row)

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


func _cycle_ally() -> void:
	if _ally_ids.is_empty():
		return
	var idx := (_ally_ids.find(_selected_ally) + 1) % _ally_ids.size()
	_selected_ally = _ally_ids[idx]
	_sync_ally_btn()


func _sync_ally_btn() -> void:
	if _c2_ally_btn == null:
		return
	if _selected_ally.is_empty():
		_c2_ally_btn.text = "ALLY: —"
	else:
		var disp := ReadoutLabels.contact_name(_selected_ally)
		_c2_ally_btn.text = "ALLY:%s" % disp.left(12)


func _emit_c2_order(ckind: String) -> void:
	var tgt_ship := _selected_ally
	if tgt_ship.is_empty():
		return
	var payload: Dictionary = {"target_ship": tgt_ship, "kind": ckind}
	if ckind in ["WAYPOINT", "FLANK_ARC", "HOLD_ELLIPSE"]:
		payload["position_m"] = [_picked_pos.x, _picked_pos.y, _picked_pos.z]
		if ckind == "FLANK_ARC":
			payload["radius_m"] = 250.0
	else:
		if not _selected_tgt.is_empty():
			payload["target_id"] = _selected_tgt
		if ckind == "TOT_SALVO":
			payload["tot_s"] = 12.0
	c2_order_requested.emit(payload)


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
	var dc_disp := "AUTO" if _dc_prio.is_empty() else ReadoutLabels.text(_dc_prio).to_upper()
	_alert_lbl.text = "COND %s · DC %s · IFF %s" % [_alert_cond, dc_disp, _iff_mode]
	_alert_lbl.add_theme_color_override("font_color", Color("fd826b") if _alert_cond == "RED" else (Color("ffb275") if _alert_cond == "YELLOW" else Color("62f5a8")))
	if _combat_lbl != null:
		var fc: Dictionary = snapshot.get("fire_control", {}) if snapshot.get("fire_control") is Dictionary else {}
		var lstate := str(fc.get("state", fc.get("lock_state", "IDLE"))).to_upper()
		var ltgt := str(fc.get("target_id", fc.get("lock_target", "")))
		var lprog := float(fc.get("progress", fc.get("lock_progress", 0.0)))
		var ltxt := "LOCK IDLE"
		if lstate == "LOCKED" and not ltgt.is_empty():
			ltxt = "LOCK: %s [SOLID]" % ReadoutLabels.contact_name(ltgt)
		elif lstate == "ACQUIRING" and not ltgt.is_empty():
			ltxt = "LOCKING %s (%d%%)" % [ReadoutLabels.contact_name(ltgt), int(roundf(lprog * 100.0))]
		elif lstate == "BROKEN":
			ltxt = "LOCK BROKEN"
		var threats: Array = snapshot.get("threats", []) if snapshot.get("threats") is Array else []
		var th_cnt := threats.size()
		var min_tti := 999.0
		for th in threats:
			if th is Dictionary:
				var tv := float(th.get("tti_s", 999.0))
				if tv < min_tti:
					min_tti = tv
		var th_txt := ("INCOMING %d (%.1fs)" % [th_cnt, min_tti]) if th_cnt > 0 else "INCOMING 0"
		var pdc_ammo := int(snapshot.get("pd_ammo", snapshot.get("pdc_ammo", 0)))
		var pdc_mode := str(snapshot.get("pdc_mode", "INTERCEPT")).to_upper()
		_combat_lbl.text = "%s · %s · PDC %s (%d)" % [ltxt, th_txt, pdc_mode.left(4), pdc_ammo]
		var ccol := Color("ff4c44") if th_cnt > 0 else (Color("62f5a8") if lstate == "LOCKED" else (Color("ffb275") if lstate in ["ACQUIRING", "BROKEN"] else Color("8de4dd")))
		_combat_lbl.add_theme_color_override("font_color", ccol)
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

	var allies_v: Variant = snapshot.get("datalink_allies", {})
	_ally_ids.clear()
	var opt_cnt := 0
	var rly_cnt := 0
	var occ_cnt := 0
	if allies_v is Dictionary:
		for aid in allies_v:
			_ally_ids.push_back(str(aid))
			var ai: Variant = allies_v[aid]
			if ai is Dictionary:
				var lm := str(ai.get("link_mode", "OCCLUDED"))
				if lm == "OPTICAL_LASER":
					opt_cnt += 1
				elif lm == "RADIO_RELAY":
					rly_cnt += 1
				else:
					occ_cnt += 1
	if not _ally_ids.is_empty() and (_selected_ally.is_empty() or not (_selected_ally in _ally_ids)):
		_selected_ally = _ally_ids[0]
	_sync_ally_btn()
	var tracks_v: Variant = snapshot.get("tracks", {})
	if tracks_v is Dictionary and (_selected_tgt.is_empty() or not tracks_v.has(_selected_tgt)):
		for tid in tracks_v:
			var tr: Variant = tracks_v[tid]
			if tr is Dictionary and bool(tr.get("hostile", false)) and not bool(tr.get("lost", false)):
				_selected_tgt = str(tid)
				break
	var ords_v: Variant = snapshot.get("c2_orders", [])
	var ord_cnt := (ords_v as Array).size() if ords_v is Array else 0
	if _c2_lbl != null:
		_c2_lbl.text = "LINKS OPT:%d RLY:%d OCC:%d · ORD %d · PT %.0f,%.0f" % [opt_cnt, rly_cnt, occ_cnt, ord_cnt, _picked_pos.x, _picked_pos.y]
	var pend_v: Variant = snapshot.get("c2_pending_for_me", [])
	if _c2_pend_row != null:
		if pend_v is Array and not (pend_v as Array).is_empty() and (pend_v as Array)[0] is Dictionary:
			var p0: Dictionary = (pend_v as Array)[0]
			_c2_pend_id = str(p0.get("order_id", ""))
			_c2_pend_lbl.text = "INBOX: %s from %s" % [str(p0.get("kind", "ORDER")), ReadoutLabels.contact_name(str(p0.get("issuer_ship", "FLAG")))]
			_c2_pend_row.visible = not _c2_pend_id.is_empty()
		else:
			_c2_pend_id = ""
			_c2_pend_row.visible = false

	_status_lbl.text = "COMMAND %s [F12] · %s · WO:%d" % [
		"ACTIVE" if _held else "STANDBY", _alert_cond, wo_active_cnt
	]
	if _fleet_map != null and _fleet_map.has_method("update_map"):
		_fleet_map.update_map(snapshot, _selected_tgt)


func _lbl(text: String, color: Color) -> Label:
	var l := Label.new()
	l.text = text
	l.add_theme_font_size_override("font_size", maxi(10, int(round(11.0 * ui_font_scale))))
	l.add_theme_color_override("font_color", color)
	return l


func _btn(text: String, color: Color) -> Button:
	var b := Button.new()
	b.text = text
	b.focus_mode = Control.FOCUS_NONE
	b.add_theme_font_size_override("font_size", maxi(10, int(round(10.5 * ui_font_scale))))
	b.add_theme_color_override("font_color", color)
	return b


func apply_ui_scale(scale_val: float, pmode: String = "") -> void:
	ui_font_scale = clampf(scale_val, 0.85, 1.45)
	if not pmode.is_empty():
		palette_mode = pmode
	theme = ExpanseTheme.build_theme(palette_mode, ui_font_scale)
	ExpanseTheme.apply_glass_panel(self, "accent_amber", palette_mode, 8, 2)
	if _fleet_map != null and _fleet_map.has_method("set_ui_scale"):
		_fleet_map.set_ui_scale(ui_font_scale)
	if _fleet_map != null and _fleet_map.has_method("set_palette_mode"):
		_fleet_map.set_palette_mode(palette_mode)
	var lbl_sz := maxi(10, int(round(11.0 * ui_font_scale)))
	var hdr_sz := maxi(11, int(round(12.0 * ui_font_scale)))
	var btn_sz := maxi(10, int(round(10.5 * ui_font_scale)))
	for node in find_children("*", "Label", true, false):
		var l := node as Label
		l.add_theme_font_size_override("font_size", hdr_sz if l == _status_lbl else lbl_sz)
	for node in find_children("*", "Button", true, false):
		(node as Button).add_theme_font_size_override("font_size", btn_sz)
	for node in find_children("*", "LineEdit", true, false):
		(node as LineEdit).add_theme_font_size_override("font_size", btn_sz)
