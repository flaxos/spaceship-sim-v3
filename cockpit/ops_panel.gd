extends PanelContainer

const TacticalHolotable3D = preload("res://tactical_holotable_3d.gd")
const ExpanseTheme = preload("res://theme/expanse_theme.gd")
const TactileWidgets = preload("res://theme/tactile_widgets.gd")
const ReadoutLabels = preload("res://readout_labels.gd")
const SUBSYS_CYCLE := ["", "drive_a", "reactor", "pd_turret", "sensors", "radiators", "rcs_quad"]
const SUBSYS_BTNS := [
	["AUTO", ""],
	["DA", "drive_a"],
	["RC", "reactor"],
	["PD", "pd_turret"],
	["SN", "sensors"],
	["RD", "radiators"],
	["CS", "rcs_quad"],
]

signal seat_toggle_requested(seat: String, claim: bool)
signal ops_requested(action: String, params: Dictionary)
signal target_selected(target_id: String)
signal sector_action_requested(req_type: String, params: Dictionary)
signal salvo_count_changed(count: int)


class _BoreGauge extends Control:
	var bore_err_deg := -1.0
	var bore_aligned := false
	var gimbal_deg := 0.0
	var rail_ammo := 0
	var rail_cap := 24
	var torp_ammo := 0
	var torp_cap := 4
	var ord_family := ""
	var ord_variant := ""
	var ord_ammo := 0
	var ord_cap := 0
	var cm_ammo := 0
	var pd_mj := 0.0
	var fc_state := "IDLE"
	var fc_progress := 0.0
	var fc_target := ""
	var fc_break := ""
	var _mono: Font

	func _ready() -> void:
		custom_minimum_size = Vector2(308, 42)
		mouse_filter = Control.MOUSE_FILTER_IGNORE
		_mono = ExpanseTheme.mono_font()

	func update_fc(snapshot: Dictionary) -> void:
		var be: Variant = snapshot.get("boresight_err_deg")
		bore_err_deg = float(be) if be != null else -1.0
		bore_aligned = bool(snapshot.get("boresight_aligned", false))
		gimbal_deg = float(snapshot.get("weapon_gimbal_deg", 0.0))
		rail_ammo = int(snapshot.get("railgun_ammo", 0))
		rail_cap = maxi(1, int(snapshot.get("railgun_ammo_cap", 24)))
		torp_ammo = int(snapshot.get("torpedo_ammo", 0))
		torp_cap = maxi(1, int(snapshot.get("torpedo_ammo_cap", 4)))
		ord_family = str(snapshot.get("ordnance_family", ""))
		ord_variant = str(snapshot.get("ordnance_variant", ""))
		ord_ammo = int(snapshot.get("ordnance_ammo", 0))
		ord_cap = int(snapshot.get("ordnance_ammo_cap", 0))
		cm_ammo = int(snapshot.get("cm_ammo", 0))
		pd_mj = float(snapshot.get("pd_capacitor_mj", 0.0))
		var fc_v: Variant = snapshot.get("fire_control")
		if fc_v is Dictionary:
			var fc_d: Dictionary = fc_v
			fc_state = str(fc_d.get("state", "IDLE")).to_upper()
			fc_progress = clampf(float(fc_d.get("progress", 0.0)), 0.0, 1.0)
			fc_target = str(fc_d.get("target_id", ""))
			fc_break = str(fc_d.get("break_reason", ""))
		else:
			fc_state = "IDLE"
			fc_progress = 0.0
			fc_target = ""
			fc_break = ""
		queue_redraw()

	func _draw() -> void:
		var w := size.x if size.x > 10.0 else custom_minimum_size.x
		var h := size.y if size.y > 10.0 else custom_minimum_size.y
		draw_rect(Rect2(0.0, 0.0, w, h), Color(0.04, 0.065, 0.115, 0.92), true)
		var bar_w := w * 0.45
		draw_rect(Rect2(6.0, 15.0, bar_w, 6.0), Color(0.11, 0.16, 0.25, 1.0), true)
		var m_lbl := "GMB±%.0f°" % gimbal_deg if gimbal_deg > 0.0 else "BORE"
		if bore_err_deg >= 0.0:
			var align_frac := 1.0 - clampf(bore_err_deg / 30.0, 0.0, 1.0)
			var bcol := Color("62f5a8") if bore_aligned else (Color("ffb275") if bore_err_deg <= 14.0 else Color("fd826b"))
			draw_rect(Rect2(6.0, 15.0, bar_w * align_frac, 6.0), bcol, true)
			if _mono != null:
				draw_string(_mono, Vector2(6.0, 11.0), "%s %.1f° %s" % [m_lbl, bore_err_deg, "LOCK" if bore_aligned else "ALIGN"], HORIZONTAL_ALIGNMENT_LEFT, -1, 9, bcol)
		else:
			if _mono != null:
				draw_string(_mono, Vector2(6.0, 11.0), "%s — NO LOCK" % m_lbl, HORIZONTAL_ALIGNMENT_LEFT, -1, 9, Color("a0a9bc"))
		# Fire-control target lock progress bar
		draw_rect(Rect2(6.0, 33.0, bar_w, 6.0), Color(0.11, 0.16, 0.25, 1.0), true)
		var fc_col := Color("62f5a8") if fc_state == "LOCKED" else (Color("ff3b30") if fc_state == "BROKEN" else (Color("ffb275") if fc_state == "ACQUIRING" else Color("a0a9bc")))
		if fc_progress > 0.0:
			draw_rect(Rect2(6.0, 33.0, bar_w * fc_progress, 6.0), fc_col, true)
		if _mono != null:
			var fc_lbl := "FC: IDLE (LOCK TGT)"
			if fc_state == "LOCKED":
				fc_lbl = "FC: SOLID LOCK · ECCM"
			elif fc_state == "ACQUIRING":
				fc_lbl = "FC: ACQUIRING %d%%" % int(round(fc_progress * 100.0))
			elif fc_state == "BROKEN":
				fc_lbl = "FC: BROKEN (%s)" % (fc_break.to_upper() if not fc_break.is_empty() else "LOST")
			draw_string(_mono, Vector2(6.0, 30.0), fc_lbl, HORIZONTAL_ALIGNMENT_LEFT, -1, 9, fc_col)
			var rx := bar_w + 12.0
			var pod_tag := ""
			if ord_family == "rocket":
				pod_tag = " RKT %d" % ord_ammo
			elif ord_family == "missile":
				pod_tag = " MSL %d" % ord_ammo
			elif ord_variant == "smart":
				pod_tag = " [SMART]"
			draw_string(_mono, Vector2(rx, 11.0), "RL %d/%d  TRP %d/%d%s" % [rail_ammo, rail_cap, torp_ammo, torp_cap, pod_tag], HORIZONTAL_ALIGNMENT_LEFT, -1, 9, Color("8de4dd"))
			draw_string(_mono, Vector2(rx, 24.0), "PD %.1fMJ  CM %d" % [pd_mj, cm_ammo], HORIZONTAL_ALIGNMENT_LEFT, -1, 9, Color("ffb275"))
			var tgt_short := ReadoutLabels.contact_name(fc_target) if not fc_target.is_empty() else "—"
			draw_string(_mono, Vector2(rx, 37.0), "LOCK: %s" % tgt_short, HORIZONTAL_ALIGNMENT_LEFT, -1, 9, fc_col)


var _status_lbl: Label
var ui_font_scale := 1.0
var palette_mode := "DEFAULT"
var _sensor_lbl: Label
var _policy_lbl: Label
var _fire_sol_lbl: Label
var _tracks_lbl: Label
var _sector_lbl: Label
var _map: Control
var _bore_gauge: _BoreGauge
var _roster_box: VBoxContainer
var _roster_rows: Dictionary = {}
var _roster_keys_sig := ""
var _sub_btns: Dictionary = {}
var _pol_btns: Dictionary = {}
var _wng_btns: Array[Button] = []
var _claim_btn: Button
var _ping_btn: Button
var _sub_btn: Button
var _pdc_btn: Button
var _jam_btn: Button
var _iff_btn: Button
var _fire_btn: Button
var _pod_btn: Button
var _lock_btn: Button
var _salvo_btn: Button
var _pdc_burst_btn: Button
var _salvo_btns: Dictionary = {}
var _salvo_count := 2
var _fc_state := "IDLE"
var _fc_target := ""
var _con_btn: Button
var _dlv_btn: Button
var _ord_guard: HBoxContainer
var _held := false
var _selected_target := ""
var _target_subsys := ""
var _pdc_mode := "INTERCEPT"
var _jammer_on := false
var _iff_mode := "COALITION"
var _known_targets: Array = []
var _known_berths: Array = []
var _known_contracts: Array = []
var _known_gates: Array = []
var _cur_sector := ""
var _cur_berth := ""
var _cur_contract := ""
var _cur_cruise := 1
var _jump_btn: Button
var _wingmen: Array = []
var _wingman_order := "MANUAL"


func _ready() -> void:
	visible = false
	clip_contents = true
	custom_minimum_size = Vector2(720, 424)
	theme = ExpanseTheme.build_theme(palette_mode, ui_font_scale)
	ExpanseTheme.apply_glass_panel(self, "danger", palette_mode, 8, 2)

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

	# Top station header + sensor quick controls
	var top := HBoxContainer.new()
	top.add_theme_constant_override("separation", 4)
	vbox.add_child(top)
	_status_lbl = Label.new()
	_status_lbl.text = "OPS / TACTICAL // STANDBY [F7]"
	_status_lbl.add_theme_font_size_override("font_size", 11)
	_status_lbl.add_theme_color_override("font_color", Color("fd826b"))
	_status_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_status_lbl.clip_text = true
	top.add_child(_status_lbl)
	for mode_name in ["PASSIVE", "ACTIVE"]:
		var mbtn := _btn(mode_name, Color("8de4dd"))
		var m: String = mode_name
		mbtn.pressed.connect(func() -> void: ops_requested.emit("sensor_mode", {"mode": m}))
		top.add_child(mbtn)
	_ping_btn = _btn("LIDAR PING", Color("7ce8ff"))
	_ping_btn.pressed.connect(func() -> void: ops_requested.emit("sensor_ping", {}))
	top.add_child(_ping_btn)
	_claim_btn = _btn("CLAIM OPS", Color("f2ecdf"))
	_claim_btn.pressed.connect(func() -> void: seat_toggle_requested.emit("ops", not _held))
	top.add_child(_claim_btn)

	# Compact sensor & policy telemetry summaries
	_sensor_lbl = Label.new()
	_sensor_lbl.text = "SENSORS: PASSIVE (100%)"
	_sensor_lbl.add_theme_font_size_override("font_size", 10)
	_sensor_lbl.add_theme_color_override("font_color", Color("a0a9bc"))
	_sensor_lbl.clip_text = true
	vbox.add_child(_sensor_lbl)

	_policy_lbl = Label.new()
	_policy_lbl.text = "POLICY: TRACK_ONLY"
	_policy_lbl.add_theme_font_size_override("font_size", 10)
	_policy_lbl.add_theme_color_override("font_color", Color("ffb275"))
	_policy_lbl.clip_text = true
	vbox.add_child(_policy_lbl)

	_fire_sol_lbl = Label.new()
	_fire_sol_lbl.name = "OpsFireSolutionBanner"
	_fire_sol_lbl.visible = false
	_fire_sol_lbl.text = "FIRE SOLUTION: Tracking..."
	_fire_sol_lbl.add_theme_font_size_override("font_size", 10)
	_fire_sol_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	_fire_sol_lbl.clip_text = true
	vbox.add_child(_fire_sol_lbl)

	# Two-column Rocinante Tactical CIC body
	var cols := HBoxContainer.new()
	cols.add_theme_constant_override("separation", 8)
	cols.size_flags_vertical = Control.SIZE_EXPAND_FILL
	vbox.add_child(cols)

	# Left column: 3D Holomap + Fire-Control/Subsystem Matrix + Action Bars
	var left_col := VBoxContainer.new()
	left_col.custom_minimum_size = Vector2(312, 0)
	left_col.add_theme_constant_override("separation", 4)
	cols.add_child(left_col)

	_map = TacticalHolotable3D.new()
	_map.custom_minimum_size = Vector2(308, 152)
	_map.configure_preset("OPS", false)
	_map.contact_picked.connect(func(tid: String) -> void:
		_selected_target = tid
		target_selected.emit(tid)
	)
	left_col.add_child(_map)

	_bore_gauge = _BoreGauge.new()
	left_col.add_child(_bore_gauge)

	var sub_row := HBoxContainer.new()
	sub_row.add_theme_constant_override("separation", 3)
	left_col.add_child(sub_row)
	_sub_btn = _btn("SUB: AUTO", Color("ffb275"))
	_sub_btn.pressed.connect(func() -> void: _cycle_target_subsys())
	sub_row.add_child(_sub_btn)
	for sp in SUBSYS_BTNS:
		var sbtn := _btn(sp[0], Color("a0a9bc"))
		sbtn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		var skey: String = sp[1]
		sbtn.pressed.connect(func() -> void:
			_target_subsys = skey
			ops_requested.emit("target_subsystem", {"subsystem": "auto" if skey.is_empty() else skey})
		)
		sub_row.add_child(sbtn)
		_sub_btns[skey] = sbtn

	var pol_row := HBoxContainer.new()
	pol_row.add_theme_constant_override("separation", 3)
	left_col.add_child(pol_row)
	for pair in [
		["SILENT", "SILENT_COAST"],
		["TRACK", "TRACK_ONLY"],
		["EVADE", "EVADE_INCOMING"],
		["DEF PD", "DEFEND_POINT"],
		["ENGAGE", "ENGAGE_AUTHORIZED"],
	]:
		var pbtn := _btn(pair[0], Color("f2ecdf"))
		pbtn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		var pname: String = pair[1]
		pbtn.pressed.connect(func() -> void:
			var params := {"policy": pname}
			if pname == "ENGAGE_AUTHORIZED":
				params["target_id"] = _selected_target
			ops_requested.emit("set_policy", params)
		)
		pol_row.add_child(pbtn)
		_pol_btns[pname] = pbtn

	var wpn_row := HBoxContainer.new()
	wpn_row.add_theme_constant_override("separation", 3)
	left_col.add_child(wpn_row)
	_fire_btn = _btn("RAIL", Color("fff1b9"))
	_fire_btn.icon = ExpanseTheme.icon("railgun", 0.52)
	_fire_btn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_fire_btn.pressed.connect(func() -> void: ops_requested.emit("fire_forward", {}))
	wpn_row.add_child(_fire_btn)
	_pod_btn = _btn("RKT", Color("ffb275"))
	_pod_btn.visible = false
	_pod_btn.pressed.connect(func() -> void:
		var p := {}
		if not _selected_target.is_empty():
			p["target_id"] = _selected_target
		ops_requested.emit("launch_ordnance", p)
	)
	wpn_row.add_child(_pod_btn)
	_ord_guard = TactileWidgets.GuardedSwitch.new("TORP", Color("fd826b"), "torpedo")
	_ord_guard.triggered.connect(func() -> void:
		var p := {}
		if not _selected_target.is_empty():
			p["target_id"] = _selected_target
		ops_requested.emit("launch_torpedo", p)
	)
	wpn_row.add_child(_ord_guard)
	var cm_btn := _btn("CM", Color("ffb275"))
	cm_btn.icon = ExpanseTheme.icon("countermeasure", 0.52)
	cm_btn.pressed.connect(func() -> void: ops_requested.emit("launch_countermeasure", {}))
	wpn_row.add_child(cm_btn)
	var zoom_btn := _btn("ZOOM", Color("8de4dd"))
	zoom_btn.pressed.connect(func() -> void: cycle_map_zoom())
	wpn_row.add_child(zoom_btn)
	var view_btn := _btn("VIEW", Color("8de4dd"))
	view_btn.pressed.connect(func() -> void:
		if _map != null and _map.has_method("cycle_view"):
			_map.cycle_view()
	)
	wpn_row.add_child(view_btn)

	# Sprint 75 Fire-Control Lock-On, Multi-Tube Ripple Salvo & Manual 40mm PDC Burst Row
	var fc_row := HBoxContainer.new()
	fc_row.add_theme_constant_override("separation", 3)
	left_col.add_child(fc_row)
	_lock_btn = _btn("LOCK TGT", Color("62f5a8"))
	_lock_btn.tooltip_text = "Designate or clear fire-control target lock (grants ECCM & ripple salvo clearance)"
	_lock_btn.pressed.connect(func() -> void:
		var unlock_now := (_fc_state in ["ACQUIRING", "LOCKED"] and _fc_target == _selected_target)
		ops_requested.emit("designate", {"target_id": "" if unlock_now else _selected_target})
	)
	fc_row.add_child(_lock_btn)
	for cnt in [1, 2, 3, 4]:
		var cbtn := _btn("×%d" % cnt, Color("a0a9bc"))
		var cv: int = cnt
		cbtn.pressed.connect(func() -> void:
			_salvo_count = cv
			_refresh_salvo_btns()
			salvo_count_changed.emit(_salvo_count)
		)
		fc_row.add_child(cbtn)
		_salvo_btns[cv] = cbtn
	_salvo_btn = _btn("SALVO ×2", Color("ffb275"))
	_salvo_btn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_salvo_btn.tooltip_text = "Launch staggered ripple salvo with lateral dispersion (requires solid lock for guided warheads)"
	_salvo_btn.pressed.connect(func() -> void:
		var p := {"count": _salvo_count}
		if not _selected_target.is_empty():
			p["target_id"] = _selected_target
		ops_requested.emit("launch_salvo", p)
	)
	fc_row.add_child(_salvo_btn)
	_pdc_burst_btn = _btn("PDC BURST", Color("ffd470"))
	_pdc_burst_btn.tooltip_text = "Fire immediate manual 40mm rotary PDC flak or close-quarters strafe burst"
	_pdc_burst_btn.pressed.connect(func() -> void:
		var p := {}
		if not _selected_target.is_empty():
			p["target_id"] = _selected_target
		ops_requested.emit("pdc_burst", p)
	)
	fc_row.add_child(_pdc_burst_btn)
	_refresh_salvo_btns()

	var ew_row := HBoxContainer.new()
	ew_row.add_theme_constant_override("separation", 3)
	left_col.add_child(ew_row)
	_pdc_btn = _btn("PDC: INTERCEPT", Color("8de4dd"))
	_pdc_btn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_pdc_btn.pressed.connect(func() -> void:
		var order := ["HOLD", "INTERCEPT", "STRAFE", "BOTH"]
		var idx := (order.find(_pdc_mode) + 1) % order.size()
		ops_requested.emit("set_pdc_mode", {"mode": order[idx]})
	)
	ew_row.add_child(_pdc_btn)
	_jam_btn = _btn("JAM: OFF", Color("a0a9bc"))
	_jam_btn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_jam_btn.pressed.connect(func() -> void:
		ops_requested.emit("set_jammer", {"enabled": not _jammer_on})
	)
	ew_row.add_child(_jam_btn)
	_iff_btn = _btn("IFF: COALITION", Color("8de4dd"))
	_iff_btn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_iff_btn.pressed.connect(func() -> void:
		var order := ["COALITION", "MERCHANT", "DARK", "CUSTOM"]
		var idx := (order.find(_iff_mode) + 1) % order.size()
		ops_requested.emit("set_iff", {"mode": order[idx]})
	)
	ew_row.add_child(_iff_btn)

	# Right column: Clickable Contact & Threat Roster + Sector / Wingman Controls
	var right_col := VBoxContainer.new()
	right_col.custom_minimum_size = Vector2(380, 0)
	right_col.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	right_col.size_flags_vertical = Control.SIZE_EXPAND_FILL
	right_col.add_theme_constant_override("separation", 4)
	cols.add_child(right_col)

	var r_hdr := Label.new()
	r_hdr.text = "CONTACT & THREAT ROSTER (CLICK LOCK)"
	r_hdr.add_theme_font_size_override("font_size", 10)
	r_hdr.add_theme_color_override("font_color", Color("8de4dd"))
	right_col.add_child(r_hdr)

	var scroll := ScrollContainer.new()
	scroll.custom_minimum_size = Vector2(376, 178)
	scroll.size_flags_vertical = Control.SIZE_EXPAND_FILL
	scroll.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
	right_col.add_child(scroll)

	_roster_box = VBoxContainer.new()
	_roster_box.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_roster_box.add_theme_constant_override("separation", 3)
	scroll.add_child(_roster_box)

	_tracks_lbl = Label.new()
	_tracks_lbl.text = "TRACKS: —"
	_tracks_lbl.add_theme_font_size_override("font_size", 9)
	_tracks_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	_tracks_lbl.clip_text = true
	right_col.add_child(_tracks_lbl)

	_sector_lbl = Label.new()
	_sector_lbl.text = "TGT: —  |  CRUISE: 1x"
	_sector_lbl.add_theme_font_size_override("font_size", 10)
	_sector_lbl.add_theme_color_override("font_color", Color("ffb275"))
	_sector_lbl.clip_text = true
	right_col.add_child(_sector_lbl)

	var sec_row := HBoxContainer.new()
	sec_row.add_theme_constant_override("separation", 3)
	right_col.add_child(sec_row)
	var tgt_btn := _btn("TGT>", Color("8de4dd"))
	tgt_btn.pressed.connect(func() -> void: cycle_target())
	sec_row.add_child(tgt_btn)
	var bth_btn := _btn("BERTH>", Color("ffb275"))
	bth_btn.pressed.connect(func() -> void:
		if not _known_berths.is_empty():
			var bidx := (_known_berths.find(_cur_berth) + 1) % _known_berths.size()
			sector_action_requested.emit("select_berth", {"berth_id": _known_berths[bidx]})
	)
	sec_row.add_child(bth_btn)
	_con_btn = _btn("CON>", Color("ffb275"))
	_con_btn.tooltip_text = "Accept or cycle sector contract"
	_con_btn.pressed.connect(func() -> void:
		if not _known_contracts.is_empty():
			var cidx := (_known_contracts.find(_cur_contract) + 1) % _known_contracts.size()
			sector_action_requested.emit("contract", {"contract_id": _known_contracts[cidx]})
	)
	sec_row.add_child(_con_btn)
	for rate_val in [1, 4, 8]:
		var cr_btn := _btn("%dx" % rate_val, Color("a0a9bc"))
		var rv: int = rate_val
		cr_btn.pressed.connect(func() -> void: sector_action_requested.emit("cruise_skip", {"rate": rv}))
		sec_row.add_child(cr_btn)
	var save_btn := _btn("SAVE", Color("62f5a8"))
	save_btn.pressed.connect(func() -> void: sector_action_requested.emit("sector_save", {}))
	sec_row.add_child(save_btn)
	_dlv_btn = _btn("DLV", Color("62f5a8"))
	_dlv_btn.tooltip_text = "Request salvage custody transfer at receiving berth collar"
	_dlv_btn.pressed.connect(func() -> void: ops_requested.emit("deliver_salvage", {}))
	sec_row.add_child(_dlv_btn)
	_jump_btn = _btn("JMP>", Color("b3a1de"))
	_jump_btn.disabled = true
	_jump_btn.pressed.connect(func() -> void:
		if not _known_gates.is_empty():
			var tgt_sec := ""
			for g in _known_gates:
				if g is Dictionary and bool(g.get("in_corridor", false)):
					tgt_sec = str(g.get("dest_sector", ""))
					break
			if tgt_sec.is_empty() and _known_gates[0] is Dictionary:
				tgt_sec = str(_known_gates[0].get("dest_sector", ""))
			if not tgt_sec.is_empty():
				sector_action_requested.emit("theater_jump", {"sector_id": tgt_sec})
	)
	sec_row.add_child(_jump_btn)

	var wng_row := HBoxContainer.new()
	wng_row.add_theme_constant_override("separation", 4)
	right_col.add_child(wng_row)
	for wpair in [["WNG ESC", "ESCORT"], ["WNG DCK", "DOCK"], ["WNG MAN", "MANUAL"]]:
		var wbtn := _btn(wpair[0], Color("8de4dd"))
		wbtn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		var word: String = wpair[1]
		wbtn.pressed.connect(func() -> void:
			if not _wingmen.is_empty():
				ops_requested.emit("fleet_order", {"ship_id": _wingmen[0], "order": word})
		)
		wng_row.add_child(wbtn)
		_wng_btns.push_back(wbtn)


func _btn(caption: String, col: Color = Color("f2ecdf")) -> Button:
	var b := Button.new()
	b.text = caption
	b.focus_mode = Control.FOCUS_NONE
	b.add_theme_font_size_override("font_size", maxi(10, int(round(10.5 * ui_font_scale))))
	b.add_theme_color_override("font_color", col)
	return b


func apply_ui_scale(scale_val: float, pmode: String = "") -> void:
	ui_font_scale = clampf(scale_val, 0.85, 1.45)
	if not pmode.is_empty():
		palette_mode = pmode
	theme = ExpanseTheme.build_theme(palette_mode, ui_font_scale)
	ExpanseTheme.apply_glass_panel(self, "danger", palette_mode, 8, 2)
	if _map != null and _map.has_method("set_ui_scale"):
		_map.set_ui_scale(ui_font_scale)
	if _map != null and _map.has_method("set_palette_mode"):
		_map.set_palette_mode(palette_mode)
	var lbl_sz := maxi(10, int(round(11.0 * ui_font_scale)))
	var hdr_sz := maxi(11, int(round(12.0 * ui_font_scale)))
	var btn_sz := maxi(10, int(round(10.5 * ui_font_scale)))
	for node in find_children("*", "Label", true, false):
		var l := node as Label
		l.add_theme_font_size_override("font_size", hdr_sz if l == _status_lbl else lbl_sz)
	for node in find_children("*", "Button", true, false):
		(node as Button).add_theme_font_size_override("font_size", btn_sz)


func set_selected_target(tid: String) -> void:
	_selected_target = tid


func cycle_target() -> String:
	if _known_targets.is_empty():
		return _selected_target
	var idx := (_known_targets.find(_selected_target) + 1) % _known_targets.size()
	_selected_target = str(_known_targets[idx])
	target_selected.emit(_selected_target)
	return _selected_target


func cycle_map_zoom() -> void:
	if _map != null:
		_map.cycle_zoom()


func set_salvo_count(cnt: int) -> void:
	_salvo_count = clampi(cnt, 1, 4)
	_refresh_salvo_btns()


func _refresh_salvo_btns() -> void:
	for cv in _salvo_btns:
		var sb: Button = _salvo_btns[cv]
		sb.add_theme_color_override("font_color", Color("62f5a8") if int(cv) == _salvo_count else Color("a0a9bc"))
	if _salvo_btn != null:
		_salvo_btn.text = "SALVO ×%d" % _salvo_count


func _cycle_target_subsys() -> void:
	var idx := (SUBSYS_CYCLE.find(_target_subsys) + 1) % SUBSYS_CYCLE.size()
	_target_subsys = str(SUBSYS_CYCLE[idx])
	ops_requested.emit("target_subsystem", {"subsystem": "auto" if _target_subsys.is_empty() else _target_subsys})


func _sync_roster_buttons(roster_items: Array) -> void:
	var ksig := ""
	for it in roster_items:
		ksig += str(it.id) + ","
	if ksig != _roster_keys_sig:
		_roster_keys_sig = ksig
		_roster_rows.clear()
		for child in _roster_box.get_children():
			child.queue_free()
		for it in roster_items:
			var rbtn := _btn("", Color("f2ecdf"))
			rbtn.alignment = HORIZONTAL_ALIGNMENT_LEFT
			rbtn.clip_text = true
			rbtn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
			var tid: String = str(it.id)
			rbtn.pressed.connect(func() -> void:
				var tr_ok: bool = bool(rbtn.get_meta("pickable", false))
				if not tr_ok:
					return
				if bool(rbtn.get_meta("is_threat", false)):
					ops_requested.emit("pdc_priority", {"target_id": tid})
				else:
					_selected_target = tid
					target_selected.emit(tid)
			)
			_roster_box.add_child(rbtn)
			_roster_rows[tid] = rbtn
	for it in roster_items:
		var tid: String = str(it.id)
		if not _roster_rows.has(tid):
			continue
		var rbtn: Button = _roster_rows[tid]
		rbtn.set_meta("pickable", bool(it.pickable))
		rbtn.set_meta("is_threat", bool(it.get("is_threat", false)))
		rbtn.disabled = not bool(it.pickable)
		rbtn.text = str(it.line)
		rbtn.add_theme_color_override("font_color", it.color)


func update_state(snapshot: Dictionary) -> void:
	if snapshot.is_empty() or snapshot.get("v", 1) < 2:
		return
	var held_seats: Array = snapshot.get("held_seats", [])
	_held = "ops" in held_seats
	var owners: Dictionary = snapshot.get("seat_owners", {})
	var ops_owner: Variant = owners.get("ops")
	_claim_btn.text = "RELEASE OPS" if _held else "CLAIM OPS"
	_status_lbl.text = "OPS CIC // %s" % ("HELD BY YOU" if _held else "OCCUPIED" if ops_owner != null else "OPEN")
	_pdc_mode = str(snapshot.get("pdc_mode", "INTERCEPT"))
	var pdc_blind := bool(snapshot.get("pdc_blind_arc", false))
	_jammer_on = bool(snapshot.get("jammer_enabled", false))
	var jam_act := bool(snapshot.get("jammer_active", false))
	_iff_mode = str(snapshot.get("iff_mode", "COALITION"))
	if _pdc_btn != null:
		_pdc_btn.text = ("PDC: %s!" % _pdc_mode.left(4)) if pdc_blind else ("PDC: %s" % _pdc_mode)
		_pdc_btn.add_theme_color_override("font_color", Color("fd826b") if pdc_blind else (Color("ffb275") if _pdc_mode in ["STRAFE", "BOTH"] else (Color("a0a9bc") if _pdc_mode == "HOLD" else Color("8de4dd"))))
	if _jam_btn != null:
		_jam_btn.text = "JAM: ON" if jam_act else ("JAM: LOW" if _jammer_on else "JAM: OFF")
		_jam_btn.add_theme_color_override("font_color", Color("ffb275") if jam_act else (Color("fd826b") if _jammer_on else Color("a0a9bc")))
	if _iff_btn != null:
		_iff_btn.text = "IFF: %s" % _iff_mode
		_iff_btn.add_theme_color_override("font_color", Color("ffb275") if _iff_mode in ["MERCHANT", "CUSTOM"] else (Color("7ce8ff") if _iff_mode == "DARK" else Color("8de4dd")))

	_sensor_lbl.text = "SENSORS: %s (HLTH %.0f%% · %.2fMW · IR %.1fkW · %s · IFF %s)" % [
		str(snapshot.get("sensor_mode", "PASSIVE")),
		float(snapshot.get("sensor_health", 1.0)) * 100.0,
		float(snapshot.get("bus_sensors_mw", 0.0)),
		float(snapshot.get("ir_signature_kw", 0.0)),
		"JAM" if jam_act else "CLR",
		_iff_mode.left(4),
	]
	if _ping_btn != null:
		var pt := int(snapshot.get("sensor_ping_ticks", 0))
		var cd := int(snapshot.get("sensor_ping_cooldown_ticks", 0))
		_ping_btn.text = "PING SWEEP" if pt > 0 else ("PING %ds" % int(ceili(float(cd) / 60.0)) if cd > 0 else "LIDAR PING")
	if snapshot.has("target_subsystem"):
		var ts: Variant = snapshot.get("target_subsystem")
		_target_subsys = str(ts) if ts != null else ""
	if _sub_btn != null:
		_sub_btn.text = "SUB: %s" % (_target_subsys.to_upper() if not _target_subsys.is_empty() else "AUTO")
	var gmb_deg := float(snapshot.get("weapon_gimbal_deg", 0.0))
	var ord_fam := str(snapshot.get("ordnance_family", ""))
	var ord_var := str(snapshot.get("ordnance_variant", ""))
	var ord_ammo := int(snapshot.get("ordnance_ammo", 0))
	if _fire_btn != null:
		_fire_btn.text = "RAIL ±%.0f°" % gmb_deg if gmb_deg > 0.0 else "RAIL"
	if _pod_btn != null:
		if ord_fam == "rocket":
			_pod_btn.visible = true
			_pod_btn.text = "RKT %d" % ord_ammo
		elif ord_fam == "missile":
			_pod_btn.visible = true
			_pod_btn.text = "MSL %d" % ord_ammo
		else:
			_pod_btn.visible = false
	var bore_s := "BORE —"
	if snapshot.get("boresight_err_deg") != null:
		bore_s = "BORE %.1f° (%s)" % [float(snapshot.get("boresight_err_deg", 0.0)), "LOCK" if snapshot.get("boresight_aligned", false) else "RCS ALIGN"]
	var cur_pol := str(snapshot.get("policy", "TRACK_ONLY"))
	var pod_s := ""
	if ord_fam in ["rocket", "missile"]:
		pod_s = " · %s %d" % [ord_fam.to_upper().left(3), ord_ammo]
	elif ord_var == "smart":
		pod_s = " [SMART]"
	var inc_threats: Variant = snapshot.get("threats")
	var th_suffix := ""
	if inc_threats is Array and not (inc_threats as Array).is_empty() and (inc_threats as Array)[0] is Dictionary:
		var th0: Dictionary = (inc_threats as Array)[0]
		var tpdc := str(th0.get("pdc_state", "TRACKING"))
		var pdc_s := "PDC INTERCEPTING" if tpdc == "ENGAGING" else ("PDC STANDBY (DEF PD/ENGAGE)" if tpdc == "ROE_STANDBY" else tpdc)
		th_suffix = " · INCOMING %d (Impact ~%.1fs [EST.] · %s)" % [(inc_threats as Array).size(), float(th0.get("tti_s", 0.0)), pdc_s]
	_policy_lbl.text = "POLICY: %s (%s) · RAIL(%d, %.0f°GMB) %s · TRP %d%s · PD %.1fMJ · CM %d%s" % [
		cur_pol,
		str(snapshot.get("policy_status", "")),
		int(snapshot.get("railgun_ammo", 0)),
		gmb_deg,
		bore_s,
		int(snapshot.get("torpedo_ammo", 0)),
		pod_s,
		float(snapshot.get("pd_capacitor_mj", 0.0)),
		int(snapshot.get("cm_ammo", 0)),
		th_suffix,
	]
	if _fire_sol_lbl != null:
		var inc_cnt := 0
		var near_tti := 999.0
		if inc_threats is Array and not (inc_threats as Array).is_empty():
			for th_v in (inc_threats as Array):
				if th_v is Dictionary:
					inc_cnt += 1
					if (th_v as Dictionary).get("tti_s") != null:
						near_tti = minf(near_tti, float((th_v as Dictionary).get("tti_s", 999.0)))
		else:
			var salvos_v: Variant = snapshot.get("salvos", [])
			if salvos_v is Array:
				for sl_v in (salvos_v as Array):
					if sl_v is Dictionary and bool((sl_v as Dictionary).get("incoming", false)):
						inc_cnt += 1
						if (sl_v as Dictionary).get("tti_s") != null:
							near_tti = minf(near_tti, float((sl_v as Dictionary).get("tti_s", 999.0)))
		var fs_v: Variant = snapshot.get("fire_solution", null)
		if inc_cnt > 0:
			var tti_s_txt := ("%.1fs" % near_tti) if near_tti < 900.0 else "?"
			_fire_sol_lbl.text = "INCOMING TORPEDO (%d · Impact in %s) — Set PDC: INTERCEPT & deploy CM!" % [inc_cnt, tti_s_txt]
			_fire_sol_lbl.add_theme_color_override("font_color", Color("ff8066"))
			_fire_sol_lbl.visible = true
		elif fs_v is Dictionary and not (fs_v as Dictionary).is_empty():
			var fs: Dictionary = fs_v
			var locked := bool(fs.get("locked", false))
			var aligned := bool(fs.get("boresight_aligned", false)) and bool(fs.get("rail_in_range", false))
			_fire_sol_lbl.text = "%s %s · %.1f km · Closing %.0f m/s — %s" % [
				"LOCKED" if locked else "CONTACT",
				str(fs.get("target_id", "")).to_upper(),
				float(fs.get("range_km", 0.0)),
				float(fs.get("closing_mps", 0.0)),
				str(fs.get("advice", "Ready")),
			]
			_fire_sol_lbl.add_theme_color_override("font_color", Color("62f5a8") if (locked and aligned) else (Color("ffb275") if locked else Color("8de4dd")))
			_fire_sol_lbl.visible = true
		else:
			_fire_sol_lbl.visible = false
	for pname in _pol_btns:
		var pb: Button = _pol_btns[pname]
		pb.add_theme_color_override("font_color", Color("62f5a8") if pname == cur_pol else Color("f2ecdf"))
	if _bore_gauge != null:
		_bore_gauge.update_fc(snapshot)
	var fc_v: Variant = snapshot.get("fire_control")
	if fc_v is Dictionary:
		var fc_d: Dictionary = fc_v
		_fc_state = str(fc_d.get("state", "IDLE")).to_upper()
		_fc_target = str(fc_d.get("target_id", ""))
	else:
		_fc_state = "IDLE"
		_fc_target = ""
	if _lock_btn != null:
		if _fc_state == "LOCKED" and _fc_target == _selected_target:
			_lock_btn.text = "UNLOCK"
			_lock_btn.add_theme_color_override("font_color", Color("62f5a8"))
		elif _fc_state == "ACQUIRING" and _fc_target == _selected_target:
			_lock_btn.text = "LOCKING..."
			_lock_btn.add_theme_color_override("font_color", Color("ffb275"))
		elif _fc_state == "BROKEN":
			_lock_btn.text = "RE-LOCK"
			_lock_btn.add_theme_color_override("font_color", Color("ff3b30"))
		else:
			_lock_btn.text = "LOCK TGT"
			_lock_btn.add_theme_color_override("font_color", Color("8de4dd"))
	if _salvo_btn != null:
		_salvo_btn.add_theme_color_override("font_color", Color("62f5a8") if _fc_state == "LOCKED" else Color("ffb275"))

	var ship_p_arr: Array = snapshot.get("position_m", [0.0, 0.0, 0.0])
	var ship_v_arr: Array = snapshot.get("velocity_mps", [0.0, 0.0, 0.0])
	var ship_p := Vector3(float(ship_p_arr[0]), float(ship_p_arr[1]), float(ship_p_arr[2])) if ship_p_arr.size() == 3 else Vector3.ZERO
	var ship_v := Vector3(float(ship_v_arr[0]), float(ship_v_arr[1]), float(ship_v_arr[2])) if ship_v_arr.size() == 3 else Vector3.ZERO

	var tracks: Dictionary = snapshot.get("tracks", {})
	var lines := PackedStringArray()
	var targets: Array = []
	var berths: Array = []
	var first_hostile := ""
	var roster_items: Array = []
	if inc_threats is Array:
		for th_raw in (inc_threats as Array):
			if th_raw is Dictionary:
				var thd: Dictionary = th_raw
				var th_id := str(thd.get("id", "salvo"))
				var is_prio := bool(thd.get("priority", false))
				var tti_s := "T-%.1fs" % float(thd.get("tti_s", 0.0)) if thd.get("tti_s") != null else "%.0fm" % float(thd.get("range_m", 0.0))
				var prob_p := int(round(float(thd.get("pdc_prob", 0.0)) * 100.0))
				var prio_lbl := "★ PRI " if is_prio else "⚠ INCOMING "
				roster_items.push_back({
					"id": th_id,
					"pickable": true,
					"is_threat": true,
					"line": "%s%s %s · %s (%d%%) [CLICK PRI]" % [prio_lbl, str(thd.get("kind", "torp")).to_upper().left(4), tti_s, str(thd.get("pdc_state", "")), prob_p],
					"color": Color("ff3b30") if is_prio else Color("fd826b"),
				})
	for tid in tracks:
		var tr: Dictionary = tracks[tid]
		var s_tid := str(tid)
		var is_lost := bool(tr.get("lost", false))
		if not is_lost:
			targets.push_back(s_tid)
			if tr.get("hostile", false) and first_hostile.is_empty():
				first_hostile = s_tid
		if str(tr.get("kind", "")) == "berth":
			berths.push_back(s_tid)
		var is_occ := bool(tr.get("occluded", false))
		var is_brg := bool(tr.get("bearing_only", false)) and tr.get("bearing_unit") is Array and (tr.bearing_unit as Array).size() == 3
		var qual_s := "OCCLUDED" if is_occ else ("BRG" if is_brg else str(tr.get("lock_quality", "")))
		var rng := "OCC" if is_occ else ""
		var cls_txt := ""
		if is_brg:
			var bu: Array = tr.bearing_unit
			var bdeg := int(round(fposmod(rad_to_deg(atan2(-float(bu[1]), float(bu[0]))), 360.0))) % 360
			rng = "%03d° (%s)" % [bdeg, str(tr.get("emission_band", "IR"))]
		elif not is_occ:
			rng = "LOST" if is_lost or tr.get("range_m") == null else "%.0fm (±%.0fm)" % [float(tr.range_m), float(tr.get("uncertainty_m", 0.0))]
			if not is_lost and tr.get("position_m") is Array and tr.position_m.size() == 3 and tr.get("velocity_mps") is Array and tr.velocity_mps.size() == 3:
				var tp := Vector3(float(tr.position_m[0]), float(tr.position_m[1]), float(tr.position_m[2]))
				var tv := Vector3(float(tr.velocity_mps[0]), float(tr.velocity_mps[1]), float(tr.velocity_mps[2]))
				var rel_p := tp - ship_p
				var d_m := maxf(1.0, rel_p.length())
				var cls := -rel_p.dot(tv - ship_v) / d_m
				cls_txt = " · CLS %+.0f" % cls
		var sub_tag := ""
		if tr.get("subsystems") is Dictionary:
			var subs: Dictionary = tr.subsystems
			sub_tag = " R:%s D:%s" % [subs.get("reactor", {}).get("status", "-").left(3), subs.get("drive_a", {}).get("status", "-").left(3)]
		var ew_tag := ""
		if bool(tr.get("jammed", false)):
			ew_tag += " [JAM]"
		var t_cls := str(tr.get("classification", ""))
		if t_cls == "SPOOFED_HOSTILE":
			ew_tag += " [SPOOF!]"
		elif str(tr.get("iff_mode", "")) in ["MERCHANT", "DARK", "CUSTOM"] and not bool(tr.get("iff_unmasked", true)):
			ew_tag += " [%s]" % str(tr.get("iff_mode", "")).left(4)
		var prefix := "▶ " if s_tid == _selected_target else ""
		var disp_c := ReadoutLabels.contact_name(s_tid)
		lines.push_back("%s%s [%s]%s %s%s" % [prefix, disp_c, qual_s, ew_tag, rng, sub_tag])
		var rcol := Color("f2ecdf") if s_tid == _selected_target else (Color("a0a9bc") if is_occ else (Color("ffb275") if is_brg else (Color("fd826b") if tr.get("hostile", false) else Color("8de4dd"))))
		roster_items.push_back({
			"id": s_tid,
			"pickable": not is_lost,
			"line": "%s%s [%s]%s %s%s" % [prefix, disp_c, qual_s, ew_tag, rng, cls_txt],
			"color": rcol,
		})
	_known_targets = targets
	_known_berths = berths
	if (_selected_target.is_empty() or not (_selected_target in _known_targets)) and not _known_targets.is_empty():
		_selected_target = first_hostile if not first_hostile.is_empty() else str(_known_targets[0])
	_sync_roster_buttons(roster_items)

	# Color-code direct target-subsystem selector buttons using locked target subsystem telemetry
	var sel_tr: Dictionary = tracks.get(_selected_target, {})
	var sel_subs: Variant = sel_tr.get("subsystems")
	for skey in _sub_btns:
		var sbtn: Button = _sub_btns[skey]
		var col := Color("a0a9bc")
		if skey == _target_subsys:
			col = Color("62f5a8") if skey.is_empty() else Color("ffb275")
		elif not skey.is_empty() and sel_subs is Dictionary and sel_subs.has(skey):
			var st := str(sel_subs[skey].get("status", "NOMINAL"))
			col = Color("fd826b") if st in ["OFFLINE", "DESTROYED"] else (Color("ffb275") if st == "DEGRADED" else Color("8de4dd"))
		sbtn.add_theme_color_override("font_color", col)

	_known_contracts.clear()
	var cons: Variant = snapshot.get("contracts")
	var avail_salvage_id := ""
	var all_salvage_done := false
	if cons is Dictionary:
		var salvage_seen := 0
		var salvage_done := 0
		for cid in cons:
			var s_cid := str(cid)
			_known_contracts.push_back(s_cid)
			var cobj: Variant = cons[cid]
			if cobj is Dictionary and str(cobj.get("kind", "")) in ["haul_salvage", "gravity_salvage"]:
				salvage_seen += 1
				var cst := str(cobj.get("status", "AVAILABLE")).to_upper()
				if cst == "COMPLETED":
					salvage_done += 1
				elif cst == "AVAILABLE" and avail_salvage_id.is_empty():
					avail_salvage_id = s_cid
		all_salvage_done = salvage_seen > 0 and salvage_done == salvage_seen
	elif cons is Array:
		for item in cons:
			if item is Dictionary and item.has("id"):
				_known_contracts.push_back(str(item.id))
	_cur_berth = str(snapshot.get("berth_id", "")) if snapshot.get("berth_id") != null else ""
	_cur_contract = str(snapshot.get("active_contract_id", "")) if snapshot.get("active_contract_id") != null else ""
	if _con_btn != null:
		if not avail_salvage_id.is_empty() and _cur_contract.is_empty():
			_con_btn.text = "ACCEPT JOB"
			_con_btn.disabled = false
			_con_btn.add_theme_color_override("font_color", Color("62f5a8"))
		elif all_salvage_done and _cur_contract.is_empty():
			_con_btn.text = "JOB PAID"
			_con_btn.disabled = true
			_con_btn.add_theme_color_override("font_color", Color("a0a9bc"))
		else:
			_con_btn.text = "CON>"
			_con_btn.disabled = _known_contracts.is_empty()
			_con_btn.add_theme_color_override("font_color", Color("ffb275"))
	if _dlv_btn != null:
		_dlv_btn.text = "DELIVER" if not _cur_contract.is_empty() else "DLV"
	_cur_cruise = int(snapshot.get("cruise_rate", 1))
	_cur_sector = str(snapshot.get("sector_id", ""))
	_known_gates.clear()
	var gates_v: Variant = snapshot.get("transit_gates")
	var gate_ready_txt := ""
	if gates_v is Array:
		for g in gates_v:
			if g is Dictionary and g.get("dest_sector") != null:
				_known_gates.push_back(g)
				if bool(g.get("in_corridor", false)) and gate_ready_txt.is_empty():
					gate_ready_txt = str(g.get("dest_sector", "")).to_upper()
	if _jump_btn != null:
		_jump_btn.disabled = _known_gates.is_empty()
		_jump_btn.text = "JMP %s" % gate_ready_txt.left(4) if not gate_ready_txt.is_empty() else "JMP>"
		_jump_btn.add_theme_color_override("font_color", Color("62f5a8") if not gate_ready_txt.is_empty() else Color("b3a1de"))
	_wingmen.clear()
	var my_id := str(snapshot.get("ship_id", ""))
	var fids: Variant = snapshot.get("fleet_ids")
	if fids is Array:
		for fid in fids:
			var sfid := str(fid)
			if sfid != my_id:
				var ftr: Dictionary = tracks.get(sfid, {})
				if not bool(ftr.get("hostile", false)):
					_wingmen.push_back(sfid)
	for wb in _wng_btns:
		wb.disabled = _wingmen.is_empty()
	_wingman_order = str(snapshot.get("fleet_order", "MANUAL"))
	if _sector_lbl != null:
		var wng_tag := "  |  WNG: %s" % _wingmen[0].to_upper() if not _wingmen.is_empty() else ""
		var rcp_v: Variant = snapshot.get("salvage_receipt")
		var rej_v: Variant = snapshot.get("salvage_rejection")
		var credits_i := int(snapshot.get("credits", 0))
		var rcp_tag := ""
		if rej_v is Dictionary:
			var rej: Dictionary = rej_v
			rcp_tag = "  |  WRONG BERTH %s · DIVERT -> %s" % [
				ReadoutLabels.contact_name(rej.get("berth_id", "")),
				ReadoutLabels.contact_name(rej.get("expected_berth", "")),
			]
		elif rcp_v is Dictionary:
			var rcp: Dictionary = rcp_v
			var rew_s := " +%d cr" % int(rcp.get("reward_credits", 0)) if rcp.has("reward_credits") else ""
			rcp_tag = "  |  RECEIPT %s%s · CUSTODY: %s" % [
				str(rcp.get("id", "")),
				rew_s,
				str(rcp.get("custodian", "")).to_upper(),
			]
		elif credits_i > 0:
			rcp_tag = "  |  CR %d" % credits_i
		var sec_tag := "SEC: %s  |  " % _cur_sector.to_upper() if bool(snapshot.get("theater_enabled", false)) and not _cur_sector.is_empty() else ""
		_sector_lbl.text = "%sTGT: %s  |  BERTH: %s  |  CON: %s  |  CRUISE %dx%s%s" % [
			sec_tag,
			_selected_target if not _selected_target.is_empty() else "—",
			_cur_berth if not _cur_berth.is_empty() else "—",
			_cur_contract if not _cur_contract.is_empty() else "—",
			_cur_cruise,
			wng_tag,
			rcp_tag,
		]
	_tracks_lbl.text = "TRACKS: " + ("  |  ".join(lines) if not lines.is_empty() else "NONE")
	if _map != null:
		_map.update_map(snapshot, _selected_target)
