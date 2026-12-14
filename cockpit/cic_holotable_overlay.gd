extends PanelContainer
## Sprint 47 (ADR-051): Full-Resolution Expanded 3D CIC Tactical Holotable Overlay.
## Brings Mockup 3 to life: Top Frame/View/Scale/Layer aerospace control pills, full
## 60 Hz interactive TacticalHolotable3D volume, and right-hand Tactical Contact Inspector Card.

const TacticalHolotable3D = preload("res://tactical_holotable_3d.gd")
const ExpanseTheme = preload("res://theme/expanse_theme.gd")
const ExpanseTokens = preload("res://theme/expanse_tokens.gd")
const ReadoutLabels = preload("res://readout_labels.gd")

signal target_selected(target_id: String)
signal course_coord_picked(sim_pos: Vector3, add_waypoint: bool)
signal cic_pin_requested(payload: Dictionary)
signal closed

var holotable: Control
var palette_mode := "DEFAULT"
var ui_font_scale := 1.0

var _frame_btns: Dictionary = {}
var _view_btns: Dictionary = {}
var _layer_btns: Dictionary = {}
var _bar_btns: Array[Button] = []
var _bar_lbls: Array[Label] = []
var _title_lbl: Label
var _scale_lbl: Label
var _insp_panel: PanelContainer
var _tgt_hdr: Label
var _state_lbl: Label
var _kv_keys: Array[Label] = []
var _kv_labels: Dictionary = {}
var _alert_box: PanelContainer
var _alert_hdr: Label
var _alert_lbl: Label
var _legend_title: Label
var _legend_lbls: Array[Label] = []
var _last_snapshot: Dictionary = {}
var _selected_target_id := ""
var _telemetry_stale := false


func _ready() -> void:
	visible = false
	theme = ExpanseTheme.build_theme(palette_mode, ui_font_scale)
	add_theme_stylebox_override("panel", ExpanseTheme.make_panel_style("border_focus", palette_mode, 1, 10, 0.95))

	var root_v := VBoxContainer.new()
	root_v.add_theme_constant_override("separation", 6)
	add_child(root_v)

	# Top control bar: FRAME | VIEW | SCALE | LAYERS | PINS | CLOSE
	var top := HBoxContainer.new()
	top.add_theme_constant_override("separation", 6)
	root_v.add_child(top)

	_title_lbl = Label.new()
	_title_lbl.text = "CIC TACTICAL PLOT"
	_title_lbl.add_theme_font_override("font", ExpanseTheme.display_bold())
	_title_lbl.add_theme_font_size_override("font_size", 13)
	_title_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "ink"))
	top.add_child(_title_lbl)

	top.add_child(_sep_lbl("FRAME:"))
	for fn in ["SHIP-REL", "TGT-REL", "INERTIAL"]:
		var fb := _pill_btn(fn)
		var f_val: String = fn
		fb.pressed.connect(func() -> void:
			if holotable != null:
				holotable.set_reference_frame(f_val)
				_sync_bar_highlights()
		)
		top.add_child(fb)
		_frame_btns[fn] = fb

	top.add_child(_sep_lbl("VIEW:"))
	for vn in ["ISO", "TOP", "SIDE", "ORBIT"]:
		var vb := _pill_btn(vn)
		var v_val: String = vn
		vb.pressed.connect(func() -> void:
			if holotable != null:
				holotable.set_view_mode(v_val, false)
				_sync_bar_highlights()
		)
		top.add_child(vb)
		_view_btns[vn] = vb

	_scale_lbl = Label.new()
	_scale_lbl.text = "SCALE: AUTO"
	_scale_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_scale_lbl.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	_scale_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_scale_lbl.add_theme_font_size_override("font_size", 12)
	_scale_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_cyan"))
	top.add_child(_scale_lbl)

	var z_out := _pill_btn("-")
	z_out.pressed.connect(func() -> void:
		if holotable != null:
			holotable.zoom_smooth(-1.6)
	)
	top.add_child(z_out)
	var z_in := _pill_btn("+")
	z_in.pressed.connect(func() -> void:
		if holotable != null:
			holotable.zoom_smooth(1.6)
	)
	top.add_child(z_in)
	var z_auto := _pill_btn("AUTO")
	z_auto.pressed.connect(func() -> void:
		if holotable != null:
			holotable.set_auto_zoom()
	)
	top.add_child(z_auto)

	for pair in [["VEC", "vectors"], ["CPA", "cpa"], ["SEN", "sensors"]]:
		var lb := _pill_btn(str(pair[0]))
		var lkey := str(pair[1])
		lb.pressed.connect(func() -> void:
			if holotable != null:
				var next_v: bool = not (holotable.show_vectors if lkey == "vectors" else (holotable.show_cpa if lkey == "cpa" else holotable.show_sensors))
				holotable.set_layer(lkey, next_v)
				_sync_bar_highlights()
		)
		top.add_child(lb)
		_layer_btns[lkey] = lb

	var pin_btn := _pill_btn("PIN TGT")
	pin_btn.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_amber"))
	pin_btn.pressed.connect(func() -> void: emit_pin_for_current_target())
	top.add_child(pin_btn)

	var clr_pin_btn := _pill_btn("CLR PINS")
	clr_pin_btn.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "muted"))
	clr_pin_btn.pressed.connect(func() -> void: cic_pin_requested.emit({"action": "clear"}))
	top.add_child(clr_pin_btn)

	var close_btn := _pill_btn("CLOSE [\\]")
	close_btn.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "danger"))
	close_btn.pressed.connect(func() -> void:
		visible = false
		closed.emit()
	)
	top.add_child(close_btn)

	# Main split body: Left 3D Tactical Holotable, Right Anchored Contact & Alert Inspector Card
	var body := HBoxContainer.new()
	body.add_theme_constant_override("separation", 10)
	body.size_flags_vertical = Control.SIZE_EXPAND_FILL
	root_v.add_child(body)

	holotable = TacticalHolotable3D.new()
	holotable.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	holotable.size_flags_vertical = Control.SIZE_EXPAND_FILL
	holotable.configure_preset("FULLSCREEN", true)
	holotable.target_picked.connect(func(tid: String) -> void:
		_selected_target_id = tid
		target_selected.emit(tid)
		_refresh_inspector()
	)
	holotable.coord_picked.connect(func(pos: Vector3, add_wp: bool) -> void:
		course_coord_picked.emit(pos, add_wp)
	)
	holotable.zoom_changed.connect(func(rng_m: float, is_auto: bool) -> void:
		_update_scale_label(rng_m, is_auto)
	)
	holotable.view_changed.connect(func(_v: String) -> void: _sync_bar_highlights())
	holotable.frame_changed.connect(func(_f: String) -> void: _sync_bar_highlights())
	body.add_child(holotable)

	# Right-hand Anchored Contact & Alert Inspector Card (dark high-contrast surface, bounded inside overlay)
	_insp_panel = PanelContainer.new()
	_insp_panel.custom_minimum_size = Vector2(282, 0)
	_insp_panel.size_flags_vertical = Control.SIZE_EXPAND_FILL
	_insp_panel.clip_contents = true
	_insp_panel.add_theme_stylebox_override("panel", ExpanseTheme.make_panel_style("border_muted", palette_mode, 1, 10, 0.95))
	body.add_child(_insp_panel)

	var insp_scroll := ScrollContainer.new()
	insp_scroll.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	insp_scroll.size_flags_vertical = Control.SIZE_EXPAND_FILL
	insp_scroll.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
	insp_scroll.focus_mode = Control.FOCUS_NONE
	_insp_panel.add_child(insp_scroll)

	var iv := VBoxContainer.new()
	iv.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	iv.size_flags_vertical = Control.SIZE_EXPAND_FILL
	iv.add_theme_constant_override("separation", 4)
	insp_scroll.add_child(iv)

	_tgt_hdr = Label.new()
	_tgt_hdr.text = "▶ TARGET: NONE"
	_tgt_hdr.clip_text = true
	_tgt_hdr.add_theme_font_override("font", ExpanseTheme.display_bold())
	_tgt_hdr.add_theme_font_size_override("font_size", 16)
	_tgt_hdr.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_amber"))
	iv.add_child(_tgt_hdr)

	_state_lbl = Label.new()
	_state_lbl.text = "○ NO CONTACT SELECTED"
	_state_lbl.clip_text = true
	_state_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_state_lbl.add_theme_font_size_override("font_size", 12)
	_state_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "muted"))
	iv.add_child(_state_lbl)

	for row in [
		["Range", "rng"], ["Closing", "cls"], ["Closest pass", "cpa"],
		["Rel altitude", "alt"], ["Bearing / Elev", "brg"],
		["Stop distance", "stop"], ["Brake margin", "mrg"], ["Shared pins", "pins"],
	]:
		var hb := HBoxContainer.new()
		hb.add_theme_constant_override("separation", 6)
		iv.add_child(hb)
		var k_lbl := Label.new()
		k_lbl.text = str(row[0])
		k_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		k_lbl.add_theme_font_size_override("font_size", 12)
		k_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "muted"))
		hb.add_child(k_lbl)
		_kv_keys.push_back(k_lbl)
		var v_lbl := Label.new()
		v_lbl.text = "—"
		v_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
		v_lbl.add_theme_font_size_override("font_size", 13)
		v_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "ink"))
		hb.add_child(v_lbl)
		_kv_labels[str(row[1])] = v_lbl

	# Anchored Latest Alert card (keeps newest alert visible in CIC without covering map or shifting orientation)
	_alert_box = PanelContainer.new()
	_alert_box.add_theme_stylebox_override("panel", ExpanseTheme.make_panel_style("border_muted", palette_mode, 1, 8, 0.96))
	iv.add_child(_alert_box)
	var av := VBoxContainer.new()
	av.add_theme_constant_override("separation", 3)
	_alert_box.add_child(av)
	_alert_hdr = Label.new()
	_alert_hdr.text = "LATEST ALERT"
	_alert_hdr.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_alert_hdr.add_theme_font_size_override("font_size", 11)
	_alert_hdr.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "muted"))
	av.add_child(_alert_hdr)
	_alert_lbl = Label.new()
	_alert_lbl.text = "All clear · no unread alerts"
	_alert_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_alert_lbl.add_theme_font_override("font", ExpanseTheme.mono_font())
	_alert_lbl.add_theme_font_size_override("font_size", 11)
	_alert_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "ink"))
	av.add_child(_alert_lbl)

	var spacer := Control.new()
	spacer.size_flags_vertical = Control.SIZE_EXPAND_FILL
	iv.add_child(spacer)

	_legend_title = Label.new()
	_legend_title.text = "SYMBOL & TRACK KEY"
	_legend_title.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_legend_title.add_theme_font_size_override("font_size", 10)
	_legend_title.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_cyan"))
	iv.add_child(_legend_title)

	for leg in [
		["▶ SELECTED · ◌ COARSE/BRG · ◈ CPA RISK", "ink"],
		["▲ SOLID ABOVE · ▼ DASHED BELOW", "accent_teal"],
		["○ VEL · — NOSE · ● STOP · DRAG ORBIT", "muted"],
	]:
		var ll := Label.new()
		ll.text = str(leg[0])
		ll.clip_text = true
		ll.add_theme_font_size_override("font_size", 10)
		ll.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, str(leg[1])))
		iv.add_child(ll)
		_legend_lbls.push_back(ll)

	_apply_type_scale()
	_sync_bar_highlights()


func set_palette_mode(mode: String) -> void:
	palette_mode = ExpanseTokens.normalize_mode(mode)
	add_theme_stylebox_override("panel", ExpanseTheme.make_panel_style("border_focus", palette_mode, 1, 10, 0.95))
	if _insp_panel != null:
		_insp_panel.add_theme_stylebox_override("panel", ExpanseTheme.make_panel_style("border_muted", palette_mode, 1, 12, 0.95))
	if holotable != null:
		holotable.set_palette_mode(palette_mode)
	_sync_bar_highlights()
	_refresh_inspector()


func set_ui_scale(scale_val: float) -> void:
	ui_font_scale = clampf(scale_val, 0.85, 1.45)
	if holotable != null and holotable.has_method("set_ui_scale"):
		holotable.set_ui_scale(ui_font_scale)
	_apply_type_scale()


func _apply_type_scale() -> void:
	var wide := get_viewport_rect().size.x >= 1600.0
	var boost := 2 if wide else 0
	var sc := clampf(ui_font_scale, 0.9, 1.35)
	if _insp_panel != null:
		_insp_panel.custom_minimum_size = Vector2(328.0 if wide else 282.0, 0.0)
	if _title_lbl != null:
		_title_lbl.add_theme_font_size_override("font_size", clampi(roundi(float(12 + boost) * sc), 11, 17))
	if _scale_lbl != null:
		_scale_lbl.add_theme_font_size_override("font_size", clampi(roundi(float(11 + boost) * sc), 10, 16))
	for b in _bar_btns:
		b.add_theme_font_size_override("font_size", clampi(roundi(float(10 + (1 if wide else 0)) * sc), 10, 14))
	for l in _bar_lbls:
		l.add_theme_font_size_override("font_size", clampi(roundi(float(10 + (1 if wide else 0)) * sc), 10, 14))
	if _tgt_hdr != null:
		_tgt_hdr.add_theme_font_size_override("font_size", clampi(roundi(float(15 + boost) * sc), 14, 21))
	if _state_lbl != null:
		_state_lbl.add_theme_font_size_override("font_size", clampi(roundi(float(11 + boost) * sc), 11, 16))
	for kl in _kv_keys:
		kl.add_theme_font_size_override("font_size", clampi(roundi(float(11 + boost) * sc), 11, 15))
	for k in _kv_labels:
		(_kv_labels[k] as Label).add_theme_font_size_override("font_size", clampi(roundi(float(12 + boost) * sc), 12, 17))
	if _alert_hdr != null:
		_alert_hdr.add_theme_font_size_override("font_size", clampi(roundi(float(10 + (1 if wide else 0)) * sc), 10, 14))
	if _alert_lbl != null:
		_alert_lbl.add_theme_font_size_override("font_size", clampi(roundi(float(11 + boost) * sc), 11, 16))
	if _legend_title != null:
		_legend_title.add_theme_font_size_override("font_size", clampi(roundi(float(10 + (1 if wide else 0)) * sc), 10, 13))
	for ll in _legend_lbls:
		ll.add_theme_font_size_override("font_size", clampi(roundi(float(9 + (1 if wide else 0)) * sc), 9, 12))


func update_state(snapshot: Dictionary, target_id: String = "", stale: bool = false) -> void:
	_last_snapshot = snapshot
	_selected_target_id = target_id
	_telemetry_stale = stale
	if not visible:
		return
	_apply_type_scale()
	if holotable != null:
		var plot_snap := snapshot
		if stale and not bool(snapshot.get("_telemetry_stale", false)):
			plot_snap = snapshot.duplicate(false)
			plot_snap["_telemetry_stale"] = true
		holotable.update_plot(plot_snap, target_id)
		_update_scale_label(holotable._last_max_range, holotable.auto_scale)
	_refresh_inspector()


func _update_scale_label(rng_m: float, is_auto: bool) -> void:
	if _scale_lbl == null:
		return
	var r_s := "%.1f km" % (rng_m / 1000.0) if rng_m >= 1000.0 else "%.0f m" % rng_m
	_scale_lbl.text = "SCALE: %s (%s)" % [r_s, "AUTO" if is_auto else "SMOOTH"]


func _sync_bar_highlights() -> void:
	if holotable == null:
		return
	var act_c := ExpanseTokens.color(palette_mode, "accent_teal")
	var mut_c := ExpanseTokens.color(palette_mode, "muted")
	var cur_f: String = holotable.reference_frame()
	for fn in _frame_btns:
		(_frame_btns[fn] as Button).add_theme_color_override("font_color", act_c if fn == cur_f else mut_c)
	var cur_v: String = "ORBIT" if holotable._custom_cam else str(TacticalHolotable3D.VIEW_MODES[holotable.view_idx])
	for vn in _view_btns:
		(_view_btns[vn] as Button).add_theme_color_override("font_color", act_c if vn == cur_v else mut_c)
	var layers := {"vectors": holotable.show_vectors, "cpa": holotable.show_cpa, "sensors": holotable.show_sensors}
	for lk in _layer_btns:
		var on := bool(layers.get(lk, false))
		(_layer_btns[lk] as Button).add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_green") if on else mut_c)


func _refresh_inspector() -> void:
	if _tgt_hdr == null or _last_snapshot.is_empty():
		return
	var sp_a: Array = _last_snapshot.get("position_m", [0.0, 0.0, 0.0])
	var sv_a: Array = _last_snapshot.get("velocity_mps", [0.0, 0.0, 0.0])
	var sp := Vector3(float(sp_a[0]), float(sp_a[1]), float(sp_a[2])) if sp_a.size() == 3 else Vector3.ZERO
	var sv := Vector3(float(sv_a[0]), float(sv_a[1]), float(sv_a[2])) if sv_a.size() == 3 else Vector3.ZERO

	var tracks: Dictionary = _last_snapshot.get("tracks", {})
	var tid := _selected_target_id
	if tid.is_empty() or not tracks.has(tid):
		tid = str(_last_snapshot.get("beacon_id", ""))
	var tr: Dictionary = tracks.get(tid, {}) if tracks.has(tid) else {}
	var is_bearing_only := not tr.is_empty() and bool(tr.get("bearing_only", false))
	var is_occluded := not tr.is_empty() and bool(tr.get("occluded", false))
	var has_pos: bool = not tr.is_empty() and not bool(tr.get("lost", false)) and not is_bearing_only and not is_occluded and (tr.get("position_m") is Array)
	var tp := Vector3.ZERO
	var tv := Vector3.ZERO
	var is_hostile := bool(tr.get("hostile", false)) if not tr.is_empty() else false
	if has_pos:
		var pa: Array = tr.position_m
		tp = Vector3(float(pa[0]), float(pa[1]), float(pa[2]))
		var va: Variant = tr.get("velocity_mps", [0.0, 0.0, 0.0])
		if va is Array and (va as Array).size() == 3:
			tv = Vector3(float(va[0]), float(va[1]), float(va[2]))
	elif tr.is_empty() and not tid.is_empty() and tid == str(_last_snapshot.get("beacon_id", "")) and _last_snapshot.get("beacon_position_m") is Array:
		var bp: Array = _last_snapshot.beacon_position_m
		tp = Vector3(float(bp[0]), float(bp[1]), float(bp[2]))
		var bv: Variant = _last_snapshot.get("beacon_velocity_mps", [0.0, 0.0, 0.0])
		if bv is Array and (bv as Array).size() == 3:
			tv = Vector3(float(bv[0]), float(bv[1]), float(bv[2]))
		has_pos = true

	var lock_q := str(tr.get("lock_quality", "LOCKED")).to_upper() if not tr.is_empty() else ("BEACON" if has_pos else "NONE")
	var disp_tgt := ReadoutLabels.contact_name(tid) if not tid.is_empty() else "NONE"
	_tgt_hdr.text = "▶ %s" % disp_tgt
	_tgt_hdr.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "danger" if is_hostile else "accent_amber"))

	var cpa_risk_critical := false
	if has_pos:
		var rp := tp - sp
		var rv := tv - sv
		var rng := rp.length()
		var cls := -rp.dot(rv) / maxf(1.0, rng)
		var v2 := rv.length_squared()
		var t_cpa := clampf(-rp.dot(rv) / maxf(1e-6, v2), 0.0, 300.0) if v2 > 0.04 else 0.0
		var d_cpa := (rp + rv * t_cpa).length()
		cpa_risk_critical = (d_cpa <= 150.0 and t_cpa <= 60.0)
		var brg := int(round(fposmod(rad_to_deg(atan2(-rp.y, rp.x)), 360.0))) % 360
		var elv := int(round(rad_to_deg(atan2(rp.z, maxf(1.0, sqrt(rp.x * rp.x + rp.y * rp.y))))))
		(_kv_labels["rng"] as Label).text = "%.2f km" % (rng / 1000.0) if rng >= 1000.0 else "%.0f m" % rng
		(_kv_labels["cls"] as Label).text = "%+.1f m/s" % cls
		(_kv_labels["cpa"] as Label).text = "%.0fm in %.0fs" % [d_cpa, t_cpa] if t_cpa > 0.5 else "%.0fm (NOW)" % d_cpa
		(_kv_labels["cpa"] as Label).add_theme_color_override("font_color",
			ExpanseTokens.color(palette_mode, "alert_red" if cpa_risk_critical else ("accent_amber" if d_cpa <= 400.0 else "ink")))
		(_kv_labels["alt"] as Label).text = "%+.0f m" % rp.z
		(_kv_labels["brg"] as Label).text = "%03d° / %+02d°" % [brg, elv]
	elif is_bearing_only and tr.get("bearing_unit") is Array and (tr.bearing_unit as Array).size() == 3:
		var bu: Array = tr.bearing_unit
		var brg_only := int(round(fposmod(rad_to_deg(atan2(-float(bu[1]), float(bu[0]))), 360.0))) % 360
		var elv_only := int(round(rad_to_deg(atan2(float(bu[2]), maxf(1e-4, sqrt(float(bu[0]) * float(bu[0]) + float(bu[1]) * float(bu[1])))))))
		(_kv_labels["rng"] as Label).text = "Unknown"
		(_kv_labels["cls"] as Label).text = "Unknown"
		(_kv_labels["cpa"] as Label).text = "Bearing only"
		(_kv_labels["cpa"] as Label).add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_amber"))
		(_kv_labels["alt"] as Label).text = "—"
		(_kv_labels["brg"] as Label).text = "%03d° / %+02d°" % [brg_only, elv_only]
	else:
		for rk in ["rng", "cls", "cpa", "alt", "brg"]:
			(_kv_labels[rk] as Label).text = "—"

	if _state_lbl != null:
		var st_txt := "○ NO CONTACT SELECTED"
		var st_tok := "muted"
		if _telemetry_stale:
			st_txt = "⚠ STALE TELEMETRY · LAST KNOWN"
			st_tok = "danger"
		elif tid.is_empty():
			st_txt = "○ NO CONTACT SELECTED"
			st_tok = "muted"
		elif is_bearing_only:
			st_txt = "⇢ BEARING ONLY · NO RANGE"
			st_tok = "accent_amber"
		elif is_occluded:
			st_txt = "✕ OUT OF SIGHT · OCCLUDED"
			st_tok = "accent_amber"
		elif cpa_risk_critical:
			st_txt = "◈ CPA COLLISION RISK · %s" % ("HOSTILE" if is_hostile else lock_q)
			st_tok = "alert_red"
		elif lock_q == "COARSE":
			st_txt = "◌ COARSE TRACK · UNCERTAIN"
			st_tok = "accent_amber"
		else:
			st_txt = "● LOCKED · %s" % ("HOSTILE" if is_hostile else "CONTACT")
			st_tok = "danger" if is_hostile else "accent_green"
		_state_lbl.text = st_txt
		_state_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, st_tok))

	var ng_v: Variant = _last_snapshot.get("nav_guidance")
	if ng_v is Dictionary:
		var ng: Dictionary = ng_v
		var ds: Variant = ng.get("d_stop_m")
		var mg: Variant = ng.get("brake_margin_m")
		(_kv_labels["stop"] as Label).text = ("%.0f m" % float(ds)) if ds != null else "—"
		(_kv_labels["mrg"] as Label).text = ("%+.0f m" % float(mg)) if mg != null else "—"
		if mg != null:
			(_kv_labels["mrg"] as Label).add_theme_color_override("font_color",
				ExpanseTokens.color(palette_mode, "alert_red" if float(mg) < 0.0 else "accent_green"))

	var pins_v: Variant = _last_snapshot.get("cic_pins", [])
	var p_cnt: int = (pins_v as Array).size() if pins_v is Array else 0
	if _kv_labels.has("pins"):
		(_kv_labels["pins"] as Label).text = "%d / 6 SYNCED" % p_cnt
		(_kv_labels["pins"] as Label).add_theme_color_override("font_color",
			ExpanseTokens.color(palette_mode, "accent_teal" if p_cnt > 0 else "muted"))

	# Anchored Latest Alert readout (shows newest unread alert inside CIC Inspector)
	if _alert_box != null and _alert_hdr != null and _alert_lbl != null:
		var alerts_v: Variant = _last_snapshot.get("alerts", [])
		var unread: Array = []
		if alerts_v is Array:
			for a in (alerts_v as Array):
				if a is Dictionary and not bool(a.get("acked", false)):
					unread.push_back(a)
		if unread.is_empty():
			_alert_box.add_theme_stylebox_override("panel", ExpanseTheme.make_panel_style("border_muted", palette_mode, 1, 8, 0.96))
			_alert_hdr.text = "LATEST ALERT"
			_alert_hdr.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "muted"))
			_alert_lbl.text = "All clear · no unread alerts"
			_alert_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "muted"))
		else:
			var top_al: Dictionary = unread[unread.size() - 1]
			var sev := str(top_al.get("severity", "INFO")).to_upper()
			var is_urg := sev in ["WARNING", "CRITICAL", "ERROR"]
			var ak := "danger" if is_urg else "accent_amber"
			_alert_box.add_theme_stylebox_override("panel", ExpanseTheme.make_panel_style(ak, palette_mode, 2, 8, 0.96))
			_alert_hdr.text = "⚠ LATEST ALERT (%d UNREAD · [;] ACK)" % unread.size()
			_alert_hdr.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, ak))
			var msg := str(top_al.get("text", ReadoutLabels.text(top_al.get("code", "Alert"))))
			_alert_lbl.text = msg
			_alert_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "ink"))


func emit_pin_for_current_target() -> void:
	var tracks: Dictionary = _last_snapshot.get("tracks", {})
	var tid := _selected_target_id
	if tid.is_empty() or not tracks.has(tid):
		tid = str(_last_snapshot.get("beacon_id", ""))
	if not tid.is_empty():
		var tr: Dictionary = tracks.get(tid, {}) if tracks.has(tid) else {}
		var is_hostile: bool = bool(tr.get("hostile", false))
		cic_pin_requested.emit({
			"action": "add",
			"kind": "THREAT" if is_hostile else "WAYPOINT",
			"target_id": tid,
			"label": tid.to_upper(),
		})
		return
	var ng_v: Variant = _last_snapshot.get("nav_guidance")
	var stp: Variant = (ng_v as Dictionary).get("stop_point_m") if ng_v is Dictionary else null
	var pos_v: Variant = stp if (stp is Array and (stp as Array).size() == 3) else _last_snapshot.get("position_m", [0.0, 0.0, 0.0])
	cic_pin_requested.emit({
		"action": "add",
		"kind": "BRAKE",
		"position_m": pos_v,
		"label": "BRAKE PT",
	})


func _sep_lbl(txt: String) -> Label:
	var l := Label.new()
	l.text = txt
	l.add_theme_font_size_override("font_size", 10)
	l.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "muted"))
	_bar_lbls.push_back(l)
	return l


func _pill_btn(txt: String) -> Button:
	var b := Button.new()
	b.text = txt
	b.focus_mode = Control.FOCUS_NONE
	b.add_theme_font_size_override("font_size", 10)
	_bar_btns.push_back(b)
	return b
