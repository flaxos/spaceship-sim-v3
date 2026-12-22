extends PanelContainer

const ReadoutLabels = preload("res://readout_labels.gd")

const TacticalHolotable3D = preload("res://tactical_holotable_3d.gd")
const BurnTimeline = preload("res://burn_timeline.gd")
const ExpanseTheme = preload("res://theme/expanse_theme.gd")

signal course_requested(payload: Dictionary)
signal target_selected(target_id: String)
signal ping_requested
signal c2_response_requested(order_id: String, decision: String)
signal expand_holotable_requested

const ARRIVAL_MODES := ["RENDEZVOUS", "FLYBY", "ORBIT", "DOCK"]
const THR_STEPS := [0.25, 0.50, 0.75, 1.0]

var plot_3d: Control
var ui_font_scale := 1.0
var palette_mode := "DEFAULT"
var _title_lbl: Label
var _burn_timeline: Control
var _dst_lbl: Label
var _xyz_lbl: Label
var _plan_lbl: Label
var _mode_btn: Button
var _src_btn: Button
var _axis_btn: Button
var _avoid_btn: Button
var _ping_btn: Button
var _thr_btns: Array[Button] = []
var _c2_bar: HBoxContainer
var _c2_lbl: Label
var _c2_accept_btn: Button
var _c2_override_btn: Button
var _pending_c2_id := ""

var _use_custom_xyz := false
var _custom_dest := Vector3(600.0, 0.0, 0.0)
var _edit_axis := 0
var _max_thr := 1.0
var _arrival_idx := 0
var _selected_target := ""
var _avail_targets: Array = []
var _via_waypoints: Array = []
var _last_snapshot: Dictionary = {}
var _last_sig := ""


func _ready() -> void:
	clip_contents = true
	custom_minimum_size = Vector2(296, 422)
	theme = ExpanseTheme.build_theme(palette_mode, ui_font_scale)
	add_theme_stylebox_override("panel", ExpanseTheme.make_panel_style("border_muted", palette_mode, 1, 8, 0.92))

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

	var top := HBoxContainer.new()
	top.add_theme_constant_override("separation", 4)
	vbox.add_child(top)
	var title := Label.new()
	_title_lbl = title
	title.text = "CIC HOLOTABLE"
	title.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	title.add_theme_font_size_override("font_size", 11)
	title.add_theme_color_override("font_color", Color("8de4dd"))
	top.add_child(title)
	var frm_btn := _btn("FRM")
	frm_btn.pressed.connect(func() -> void:
		if plot_3d != null and plot_3d.has_method("cycle_reference_frame"):
			plot_3d.cycle_reference_frame()
	)
	top.add_child(frm_btn)
	var zoom_btn := _btn("ZM")
	zoom_btn.pressed.connect(func() -> void:
		if plot_3d != null:
			plot_3d.cycle_zoom()
			if not _last_snapshot.is_empty():
				plot_3d.update_plot(_last_snapshot, _selected_target)
	)
	top.add_child(zoom_btn)
	var view_btn := _btn("VW")
	view_btn.pressed.connect(func() -> void:
		if plot_3d != null:
			plot_3d.cycle_view()
			if not _last_snapshot.is_empty():
				plot_3d.update_plot(_last_snapshot, _selected_target)
	)
	top.add_child(view_btn)
	_ping_btn = _btn("PNG")
	_ping_btn.add_theme_color_override("font_color", Color("7ce8ff"))
	_ping_btn.pressed.connect(func() -> void: ping_requested.emit())
	top.add_child(_ping_btn)
	var full_btn := _btn("CIC")
	full_btn.tooltip_text = "Open full-screen 3D CIC command seat [\\]"
	full_btn.add_theme_color_override("font_color", Color("ffb275"))
	full_btn.pressed.connect(func() -> void: expand_holotable_requested.emit())
	top.add_child(full_btn)

	plot_3d = TacticalHolotable3D.new()
	plot_3d.custom_minimum_size = Vector2(278, 134)
	plot_3d.configure_preset("HELM", false)
	plot_3d.target_picked.connect(func(tid: String) -> void:
		_use_custom_xyz = false
		_selected_target = tid
		target_selected.emit(tid)
		_sync_dest_ui()
		course_requested.emit(build_payload(false))
	)
	plot_3d.coord_picked.connect(func(sim_pos: Vector3, add_waypoint: bool) -> void:
		if add_waypoint and _via_waypoints.size() < 4:
			_via_waypoints.push_back([sim_pos.x, sim_pos.y, sim_pos.z])
		else:
			_use_custom_xyz = true
			_custom_dest = sim_pos
			_sync_dest_ui()
		course_requested.emit(build_payload(false))
	)
	vbox.add_child(plot_3d)

	var dst_row := HBoxContainer.new()
	dst_row.add_theme_constant_override("separation", 4)
	vbox.add_child(dst_row)
	_dst_lbl = Label.new()
	_dst_lbl.text = "Destination: Beacon"
	_dst_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_dst_lbl.add_theme_font_size_override("font_size", 10)
	_dst_lbl.add_theme_color_override("font_color", Color("ffb275"))
	dst_row.add_child(_dst_lbl)
	var cyc_btn := _btn("TGT")
	cyc_btn.pressed.connect(_cycle_target)
	dst_row.add_child(cyc_btn)
	_src_btn = _btn("LOCK")
	_src_btn.pressed.connect(func() -> void:
		_use_custom_xyz = not _use_custom_xyz
		if _use_custom_xyz and not _last_snapshot.is_empty():
			var bp: Variant = _last_snapshot.get("beacon_position_m")
			if bp is Array and bp.size() == 3:
				_custom_dest = Vector3(snappedf(float(bp[0]), 10.0), snappedf(float(bp[1]), 10.0), snappedf(float(bp[2]), 10.0))
		_sync_dest_ui()
	)
	dst_row.add_child(_src_btn)

	var xyz_row := HBoxContainer.new()
	xyz_row.add_theme_constant_override("separation", 3)
	vbox.add_child(xyz_row)
	_axis_btn = _btn("AX:X")
	_axis_btn.pressed.connect(func() -> void:
		_edit_axis = (_edit_axis + 1) % 3
		_sync_dest_ui()
	)
	xyz_row.add_child(_axis_btn)
	_xyz_lbl = Label.new()
	_xyz_lbl.text = "X600 Y0 Z0"
	_xyz_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_xyz_lbl.add_theme_font_size_override("font_size", 10)
	_xyz_lbl.add_theme_color_override("font_color", Color("a0a9bc"))
	xyz_row.add_child(_xyz_lbl)
	for delta in [-500.0, -100.0, 100.0, 500.0]:
		var step_btn := _btn("%+.0f" % delta)
		var d: float = delta
		step_btn.pressed.connect(func() -> void:
			_use_custom_xyz = true
			if _edit_axis == 0:
				_custom_dest.x += d
			elif _edit_axis == 1:
				_custom_dest.y += d
			else:
				_custom_dest.z += d
			_sync_dest_ui()
		)
		xyz_row.add_child(step_btn)

	var prof_row := HBoxContainer.new()
	prof_row.add_theme_constant_override("separation", 3)
	vbox.add_child(prof_row)
	for tval in THR_STEPS:
		var tbtn := _btn("%.0f%%" % [tval * 100.0])
		var tv: float = tval
		tbtn.pressed.connect(func() -> void:
			_max_thr = tv
			_sync_profile_ui()
		)
		prof_row.add_child(tbtn)
		_thr_btns.push_back(tbtn)
	_mode_btn = _btn("RENDEZVOUS")
	_mode_btn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_mode_btn.pressed.connect(func() -> void:
		_arrival_idx = (_arrival_idx + 1) % ARRIVAL_MODES.size()
		_sync_profile_ui()
	)
	prof_row.add_child(_mode_btn)

	_plan_lbl = Label.new()
	_plan_lbl.text = "PLAN: STAGE A COURSE TO PREVIEW BURN & FLIP\ndV —   PEAK —   ETA —"
	_plan_lbl.add_theme_font_size_override("font_size", 10)
	_plan_lbl.add_theme_color_override("font_color", Color("f2ecdf"))
	vbox.add_child(_plan_lbl)

	_burn_timeline = BurnTimeline.new()
	vbox.add_child(_burn_timeline)

	var wpt_row := HBoxContainer.new()
	wpt_row.add_theme_constant_override("separation", 4)
	vbox.add_child(wpt_row)
	var add_wpt := _btn("ADD WPT")
	add_wpt.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	add_wpt.add_theme_color_override("font_color", Color("7ce8ff"))
	add_wpt.pressed.connect(func() -> void:
		if _via_waypoints.size() < 4:
			_via_waypoints.push_back(_current_waypoint_coord())
			course_requested.emit(build_payload(false))
	)
	wpt_row.add_child(add_wpt)
	_avoid_btn = _btn("AVOID")
	_avoid_btn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_avoid_btn.disabled = true
	_avoid_btn.pressed.connect(func() -> void:
		var pc: Variant = _last_snapshot.get("plotted_course")
		if pc is Dictionary and pc.get("suggested_via_m") is Array and pc.suggested_via_m.size() == 3 and _via_waypoints.size() < 4:
			var wp: Array = pc.suggested_via_m
			_via_waypoints.push_back([float(wp[0]), float(wp[1]), float(wp[2])])
			course_requested.emit(build_payload(false))
	)
	wpt_row.add_child(_avoid_btn)
	var clr_wpt := _btn("CLR WPT")
	clr_wpt.pressed.connect(func() -> void:
		_via_waypoints.clear()
		course_requested.emit(build_payload(false))
	)
	wpt_row.add_child(clr_wpt)

	var act_row := HBoxContainer.new()
	act_row.add_theme_constant_override("separation", 5)
	vbox.add_child(act_row)
	var plot_btn := _btn("PLOT")
	plot_btn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	plot_btn.add_theme_color_override("font_color", Color("ffb275"))
	plot_btn.pressed.connect(func() -> void: course_requested.emit(build_payload(false)))
	act_row.add_child(plot_btn)
	var exec_btn := _btn("EXEC BURN")
	exec_btn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	exec_btn.add_theme_color_override("font_color", Color("62f5a8"))
	exec_btn.pressed.connect(func() -> void: course_requested.emit(build_payload(true)))
	act_row.add_child(exec_btn)
	var clr_btn := _btn("CLEAR")
	clr_btn.pressed.connect(func() -> void:
		_via_waypoints.clear()
		course_requested.emit({
			"destination": null, "target_id": null, "via": [], "max_throttle": 1.0, "arrival_mode": "RENDEZVOUS", "execute": false,
		})
	)
	act_row.add_child(clr_btn)

	_c2_bar = HBoxContainer.new()
	_c2_bar.visible = false
	_c2_bar.add_theme_constant_override("separation", 4)
	vbox.add_child(_c2_bar)
	_c2_lbl = Label.new()
	_c2_lbl.text = "C2: —"
	_c2_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_c2_lbl.clip_text = true
	_c2_lbl.add_theme_font_size_override("font_size", 10)
	_c2_lbl.add_theme_color_override("font_color", Color("ffd166"))
	_c2_bar.add_child(_c2_lbl)
	_c2_accept_btn = _btn("ACCEPT")
	_c2_accept_btn.add_theme_color_override("font_color", Color("62f5a8"))
	_c2_accept_btn.pressed.connect(func() -> void:
		if not _pending_c2_id.is_empty():
			c2_response_requested.emit(_pending_c2_id, "ACCEPT")
	)
	_c2_bar.add_child(_c2_accept_btn)
	_c2_override_btn = _btn("OVERRIDE")
	_c2_override_btn.add_theme_color_override("font_color", Color("fd826b"))
	_c2_override_btn.pressed.connect(func() -> void:
		if not _pending_c2_id.is_empty():
			c2_response_requested.emit(_pending_c2_id, "OVERRIDE")
	)
	_c2_bar.add_child(_c2_override_btn)
	_sync_dest_ui()
	_sync_profile_ui()


func _current_waypoint_coord() -> Array:
	if _use_custom_xyz:
		return [_custom_dest.x, _custom_dest.y, _custom_dest.z]
	var tracks: Dictionary = _last_snapshot.get("tracks", {})
	if tracks.has(_selected_target) and tracks[_selected_target].get("position_m") is Array:
		var tp: Array = tracks[_selected_target].position_m
		return [snappedf(float(tp[0]), 10.0), snappedf(float(tp[1]), 10.0), snappedf(float(tp[2]), 10.0)]
	var bp: Variant = _last_snapshot.get("beacon_position_m")
	if _selected_target == str(_last_snapshot.get("beacon_id", "")) and bp is Array and bp.size() == 3:
		return [snappedf(float(bp[0]), 10.0), snappedf(float(bp[1]), 10.0), snappedf(float(bp[2]), 10.0)]
	return [_custom_dest.x, _custom_dest.y, _custom_dest.z]


func build_payload(execute: bool) -> Dictionary:
	var tid: Variant = null
	var dest: Variant = null
	if _use_custom_xyz:
		dest = [_custom_dest.x, _custom_dest.y, _custom_dest.z]
	else:
		tid = _selected_target if not _selected_target.is_empty() else str(_last_snapshot.get("beacon_id", "approach_beacon"))
	return {
		"destination": dest,
		"target_id": tid,
		"via": _via_waypoints.duplicate(true),
		"max_throttle": _max_thr,
		"arrival_mode": ARRIVAL_MODES[_arrival_idx],
		"execute": execute,
	}


func update_state(snapshot: Dictionary, selected_target: String = "") -> void:
	if snapshot.is_empty():
		return
	var pc_chk: Variant = snapshot.get("plotted_course")
	var pc_sig := str(pc_chk != null)
	if pc_chk is Dictionary:
		pc_sig = "%s/%s/%s/%d" % [
			str(pc_chk.get("active", false)),
			str(pc_chk.get("hazard_body", "")),
			str(pc_chk.get("leg_index", 0)),
			(pc_chk.get("via_waypoints_m", []) as Array).size() if pc_chk.get("via_waypoints_m") is Array else 0,
		]
	var pend_v: Variant = snapshot.get("c2_pending_for_me", [])
	var top_c2_id := ""
	if pend_v is Array and not (pend_v as Array).is_empty():
		var first_v: Variant = (pend_v as Array)[0]
		if first_v is Dictionary:
			top_c2_id = str(first_v.get("order_id", ""))
	if _ping_btn != null:
		var pt := int(snapshot.get("sensor_ping_ticks", 0))
		var cd := int(snapshot.get("sensor_ping_cooldown_ticks", 0))
		_ping_btn.text = "SWP" if pt > 0 else ("%ds" % int(ceili(float(cd) / 60.0)) if cd > 0 else "PING")
	var sig := "%s/%s/%s|%s|%s|%d|%s" % [
		str(snapshot.get("epoch", "")), str(snapshot.get("ship_id", "")), str(snapshot.get("revision", -1)),
		selected_target, pc_sig, int(snapshot.get("sensor_ping_ticks", 0)) / 6, top_c2_id,
	]
	if sig == _last_sig:
		return
	_last_sig = sig
	_last_snapshot = snapshot
	_avail_targets.clear()
	var tracks: Dictionary = snapshot.get("tracks", {})
	for tid in tracks:
		if not tracks[tid].get("lost", false):
			_avail_targets.push_back(str(tid))
	var bid := str(snapshot.get("beacon_id", ""))
	if not bid.is_empty() and not (bid in _avail_targets):
		_avail_targets.push_back(bid)
	if not selected_target.is_empty():
		_selected_target = selected_target
	elif _selected_target.is_empty() and not _avail_targets.is_empty():
		_selected_target = str(_avail_targets[0])

	var pc: Variant = snapshot.get("plotted_course")
	if pc is Dictionary:
		var vias: Variant = pc.get("via_waypoints_m")
		if vias is Array:
			_via_waypoints = vias.duplicate(true)
		var st_tag := "LIVE" if bool(pc.get("active", false)) else "STAGED"
		var tgt_name := str(pc.get("target_id", "")) if pc.get("target_id") != null else "XYZ"
		var l_cnt := maxi(1, int(pc.get("leg_count", 1)))
		var l_idx := mini(l_cnt, int(pc.get("leg_index", 0)) + 1)
		var leg_txt := (" · L%d/%d" % [l_idx, l_cnt]) if l_cnt > 1 else ""
		var haz_body: Variant = pc.get("hazard_body")
		if haz_body != null and str(haz_body) != "":
			_avoid_btn.disabled = false
			_avoid_btn.add_theme_color_override("font_color", Color("fd826b"))
			_plan_lbl.text = "%s %s -> %s%s · HAZARD: %s\nCLICK AVOID OR STAGE BYPASS · ETA %.0fs" % [
				st_tag, ReadoutLabels.text(pc.get("arrival_mode", "")), ReadoutLabels.text(tgt_name), leg_txt, ReadoutLabels.text(haz_body), float(pc.get("eta_s", 0.0)),
			]
			_plan_lbl.add_theme_color_override("font_color", Color("fd826b"))
		else:
			_avoid_btn.disabled = true
			_avoid_btn.add_theme_color_override("font_color", Color("a0a9bc"))
			_plan_lbl.text = "%s %s -> %s%s · %.0fm · %s\ndV %.1fm/s · %.2fG · FLIP %.0fm · ETA ~%.0fs [EST.]" % [
				st_tag,
				ReadoutLabels.text(pc.get("arrival_mode", "")),
				ReadoutLabels.text(tgt_name),
				leg_txt,
				float(pc.get("range_m", 0.0)),
				ReadoutLabels.text(pc.get("feasibility_note", "NOMINAL")),
				float(pc.get("dv_mps", 0.0)),
				float(pc.get("peak_g", 0.0)),
				float(pc.get("flip_range_m", 0.0)),
				float(pc.get("eta_s", 0.0)),
			]
			_plan_lbl.add_theme_color_override("font_color", Color("62f5a8") if bool(pc.get("active", false)) else Color("ffb275"))
	else:
		_avoid_btn.disabled = true
		_avoid_btn.add_theme_color_override("font_color", Color("a0a9bc"))
		_plan_lbl.text = "PLAN: PLOT OR ADD WPT (%d/4)\nTHR %.0f%% · MODE %s" % [_via_waypoints.size(), _max_thr * 100.0, ARRIVAL_MODES[_arrival_idx]]
		_plan_lbl.add_theme_color_override("font_color", Color("a0a9bc"))

	_sync_dest_ui()
	_pending_c2_id = top_c2_id
	if _c2_bar != null:
		if not top_c2_id.is_empty() and pend_v is Array and not (pend_v as Array).is_empty():
			var po: Dictionary = (pend_v as Array)[0]
			_c2_lbl.text = "C2: %s <- %s" % [str(po.get("kind", "")), str(po.get("issuer_ship", "")).to_upper().left(6)]
			_c2_bar.visible = true
		else:
			_c2_bar.visible = false
	if _burn_timeline != null:
		_burn_timeline.update_timeline(snapshot)
	if plot_3d != null:
		plot_3d.update_plot(snapshot, _selected_target)


func _cycle_target() -> void:
	_use_custom_xyz = false
	if _avail_targets.is_empty():
		_sync_dest_ui()
		return
	var idx := (_avail_targets.find(_selected_target) + 1) % _avail_targets.size()
	_selected_target = str(_avail_targets[idx])
	target_selected.emit(_selected_target)
	_sync_dest_ui()


func _sync_dest_ui() -> void:
	var ax: String = ["X", "Y", "Z"][_edit_axis]
	_axis_btn.text = "AX:%s" % ax
	_src_btn.text = "XYZ" if _use_custom_xyz else "TRK"
	_xyz_lbl.text = "X%.0f Y%.0f Z%.0f" % [_custom_dest.x, _custom_dest.y, _custom_dest.z]
	if _use_custom_xyz:
		_dst_lbl.text = "Destination: Coordinates"
	else:
		var lbl := ReadoutLabels.text(_selected_target)
		_dst_lbl.text = "Destination: %s" % lbl


func _sync_profile_ui() -> void:
	for i in range(THR_STEPS.size()):
		var col := Color("62f5a8") if absf(THR_STEPS[i] - _max_thr) < 0.01 else Color("a0a9bc")
		_thr_btns[i].add_theme_color_override("font_color", col)
	_mode_btn.text = ReadoutLabels.text(ARRIVAL_MODES[_arrival_idx])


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
	add_theme_stylebox_override("panel", ExpanseTheme.make_panel_style("border_muted", palette_mode, 1, 8, 0.92))
	if plot_3d != null and plot_3d.has_method("set_ui_scale"):
		plot_3d.set_ui_scale(ui_font_scale)
	if plot_3d != null and plot_3d.has_method("set_palette_mode"):
		plot_3d.set_palette_mode(palette_mode)
	var hdr_sz := maxi(11, int(round(12.0 * ui_font_scale)))
	var lbl_sz := maxi(10, int(round(11.0 * ui_font_scale)))
	var btn_sz := maxi(10, int(round(10.0 * minf(ui_font_scale, 1.25))))
	for node in find_children("*", "Label", true, false):
		var l := node as Label
		l.add_theme_font_size_override("font_size", hdr_sz if l == _title_lbl else lbl_sz)
	for node in find_children("*", "Button", true, false):
		(node as Button).add_theme_font_size_override("font_size", btn_sz)
