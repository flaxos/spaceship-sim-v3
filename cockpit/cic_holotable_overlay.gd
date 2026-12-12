extends PanelContainer
## Sprint 47 (ADR-051): Full-Resolution Expanded 3D CIC Tactical Holotable Overlay.
## Brings Mockup 3 to life: Top Frame/View/Scale/Layer aerospace control pills, full
## 60 Hz interactive TacticalHolotable3D volume, and right-hand Tactical Contact Inspector Card.

const TacticalHolotable3D = preload("res://tactical_holotable_3d.gd")
const ExpanseTheme = preload("res://theme/expanse_theme.gd")
const ExpanseTokens = preload("res://theme/expanse_tokens.gd")

signal target_selected(target_id: String)
signal course_coord_picked(sim_pos: Vector3, add_waypoint: bool)
signal cic_pin_requested(payload: Dictionary)
signal closed

var holotable: Control
var palette_mode := "DEFAULT"

var _frame_btns: Dictionary = {}
var _view_btns: Dictionary = {}
var _layer_btns: Dictionary = {}
var _scale_lbl: Label
var _tgt_hdr: Label
var _kv_labels: Dictionary = {}
var _last_snapshot: Dictionary = {}
var _selected_target_id := ""


func _ready() -> void:
	visible = false
	theme = ExpanseTheme.build_theme()
	ExpanseTheme.apply_glass_panel(self, "border_focus", palette_mode, 10, 1)

	var root_v := VBoxContainer.new()
	root_v.add_theme_constant_override("separation", 6)
	add_child(root_v)

	# Sleek top control bar: FRAME | VIEW | SCALE | LAYERS | CLOSE
	var top := HBoxContainer.new()
	top.add_theme_constant_override("separation", 6)
	root_v.add_child(top)

	var title := Label.new()
	title.text = "CIC TACTICAL PLOT"
	title.add_theme_font_size_override("font_size", 11)
	title.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "ink"))
	top.add_child(title)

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
	_scale_lbl.add_theme_font_size_override("font_size", 10)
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

	# Main split body: Left 76% 3D Tactical Holotable, Right 24% Contact Inspector Card
	var body := HBoxContainer.new()
	body.add_theme_constant_override("separation", 8)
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

	# Right-hand Tactical Contact Inspector Card
	var insp := PanelContainer.new()
	insp.custom_minimum_size = Vector2(228, 0)
	ExpanseTheme.apply_glass_panel(insp, "border_muted", palette_mode, 10, 1)
	body.add_child(insp)

	var iv := VBoxContainer.new()
	iv.add_theme_constant_override("separation", 5)
	insp.add_child(iv)

	_tgt_hdr = Label.new()
	_tgt_hdr.text = "TARGET: NONE"
	_tgt_hdr.clip_text = true
	_tgt_hdr.add_theme_font_size_override("font_size", 11)
	_tgt_hdr.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_amber"))
	iv.add_child(_tgt_hdr)

	for row in [["RNG", "rng"], ["CLOSING", "cls"], ["CPA", "cpa"], ["REL ALT", "alt"], ["BRG / ELV", "brg"], ["STOP DIST", "stop"], ["BRAKE MRG", "mrg"], ["CIC PINS", "pins"]]:
		var hb := HBoxContainer.new()
		iv.add_child(hb)
		var k_lbl := Label.new()
		k_lbl.text = str(row[0])
		k_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		k_lbl.add_theme_font_size_override("font_size", 10)
		k_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "muted"))
		hb.add_child(k_lbl)
		var v_lbl := Label.new()
		v_lbl.text = "—"
		v_lbl.add_theme_font_size_override("font_size", 11)
		v_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "ink"))
		hb.add_child(v_lbl)
		_kv_labels[str(row[1])] = v_lbl

	var spacer := Control.new()
	spacer.size_flags_vertical = Control.SIZE_EXPAND_FILL
	iv.add_child(spacer)

	var leg_title := Label.new()
	leg_title.text = "3D ELEVATION & VECTOR KEY"
	leg_title.add_theme_font_size_override("font_size", 9)
	leg_title.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_cyan"))
	iv.add_child(leg_title)

	for leg in [
		["▲ SOLID STEM · ABOVE PLANE", "accent_teal"],
		["▼ DASHED STEM · BELOW PLANE", "muted"],
		["◈ DOUBLE DIAMOND · CPA RISK", "alert_red"],
		["○ CYAN · VELOCITY   |  — WHITE · NOSE", "ink"],
		["● AMBER RING · STOP / BRAKE PT", "accent_amber"],
		["SCROLL: ZOOM  ·  DRAG: ORBIT  ·  R-CLK: WPT", "muted"],
	]:
		var ll := Label.new()
		ll.text = str(leg[0])
		ll.clip_text = true
		ll.add_theme_font_size_override("font_size", 9)
		ll.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, str(leg[1])))
		iv.add_child(ll)

	_sync_bar_highlights()


func set_palette_mode(mode: String) -> void:
	palette_mode = ExpanseTokens.normalize_mode(mode)
	ExpanseTheme.apply_glass_panel(self, "border_focus", palette_mode, 10, 1)
	if holotable != null:
		holotable.set_palette_mode(palette_mode)
	_sync_bar_highlights()
	_refresh_inspector()


func update_state(snapshot: Dictionary, target_id: String = "") -> void:
	_last_snapshot = snapshot
	_selected_target_id = target_id
	if not visible:
		return
	if holotable != null:
		holotable.update_plot(snapshot, target_id)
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
	var has_pos: bool = not tr.is_empty() and not bool(tr.get("lost", false)) and (tr.get("position_m") is Array)
	var tp := Vector3.ZERO
	var tv := Vector3.ZERO
	var is_hostile := false
	if has_pos:
		var pa: Array = tr.position_m
		tp = Vector3(float(pa[0]), float(pa[1]), float(pa[2]))
		var va: Variant = tr.get("velocity_mps", [0.0, 0.0, 0.0])
		if va is Array and (va as Array).size() == 3:
			tv = Vector3(float(va[0]), float(va[1]), float(va[2]))
		is_hostile = bool(tr.get("hostile", false))
	elif _last_snapshot.get("beacon_position_m") is Array:
		var bp: Array = _last_snapshot.beacon_position_m
		tp = Vector3(float(bp[0]), float(bp[1]), float(bp[2]))
		var bv: Variant = _last_snapshot.get("beacon_velocity_mps", [0.0, 0.0, 0.0])
		if bv is Array and (bv as Array).size() == 3:
			tv = Vector3(float(bv[0]), float(bv[1]), float(bv[2]))
		has_pos = true

	_tgt_hdr.text = "TARGET: %s" % (tid.to_upper() if not tid.is_empty() else "NONE")
	_tgt_hdr.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "danger" if is_hostile else "accent_amber"))

	if has_pos:
		var rp := tp - sp
		var rv := tv - sv
		var rng := rp.length()
		var cls := -rp.dot(rv) / maxf(1.0, rng)
		var v2 := rv.length_squared()
		var t_cpa := clampf(-rp.dot(rv) / maxf(1e-6, v2), 0.0, 300.0) if v2 > 0.04 else 0.0
		var d_cpa := (rp + rv * t_cpa).length()
		var brg := int(round(fposmod(rad_to_deg(atan2(-rp.y, rp.x)), 360.0))) % 360
		var elv := int(round(rad_to_deg(atan2(rp.z, maxf(1.0, sqrt(rp.x * rp.x + rp.y * rp.y))))))
		(_kv_labels["rng"] as Label).text = "%.2f km" % (rng / 1000.0) if rng >= 1000.0 else "%.0f m" % rng
		(_kv_labels["cls"] as Label).text = "%+.1f m/s" % cls
		(_kv_labels["cpa"] as Label).text = "%.0fm in %.0fs" % [d_cpa, t_cpa] if t_cpa > 0.5 else "%.0fm (NOW)" % d_cpa
		(_kv_labels["cpa"] as Label).add_theme_color_override("font_color",
			ExpanseTokens.color(palette_mode, "alert_red" if (d_cpa <= 150.0 and t_cpa <= 60.0) else ("accent_amber" if d_cpa <= 400.0 else "ink")))
		(_kv_labels["alt"] as Label).text = "%+.0f m" % rp.z
		(_kv_labels["brg"] as Label).text = "%03d° / %+02d°" % [brg, elv]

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
	return l


func _pill_btn(txt: String) -> Button:
	var b := Button.new()
	b.text = txt
	b.focus_mode = Control.FOCUS_NONE
	b.add_theme_font_size_override("font_size", 10)
	return b
