extends PanelContainer

const SpatialPlot3D = preload("res://spatial_plot_3d.gd")

signal course_requested(payload: Dictionary)
signal target_selected(target_id: String)

const ARRIVAL_MODES := ["RENDEZVOUS", "FLYBY", "ORBIT", "DOCK"]
const THR_STEPS := [0.25, 0.50, 0.75, 1.0]

var plot_3d: Control
var _dst_lbl: Label
var _xyz_lbl: Label
var _plan_lbl: Label
var _mode_btn: Button
var _src_btn: Button
var _axis_btn: Button
var _thr_btns: Array[Button] = []

var _use_custom_xyz := false
var _custom_dest := Vector3(600.0, 0.0, 0.0)
var _edit_axis := 0
var _max_thr := 1.0
var _arrival_idx := 0
var _selected_target := ""
var _avail_targets: Array = []
var _last_snapshot: Dictionary = {}
var _last_sig := ""


func _ready() -> void:
	custom_minimum_size = Vector2(296, 396)
	var style := StyleBoxFlat.new()
	style.bg_color = Color(0.025, 0.040, 0.074, 0.94)
	style.border_color = Color("3a5378")
	style.set_border_width_all(1)
	style.set_corner_radius_all(10)
	style.set_content_margin_all(8)
	add_theme_stylebox_override("panel", style)

	var vbox := VBoxContainer.new()
	vbox.add_theme_constant_override("separation", 5)
	add_child(vbox)

	var top := HBoxContainer.new()
	top.add_theme_constant_override("separation", 4)
	vbox.add_child(top)
	var title := Label.new()
	title.text = "CIC SPATIAL & COURSE"
	title.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	title.add_theme_font_size_override("font_size", 11)
	title.add_theme_color_override("font_color", Color("8de4dd"))
	top.add_child(title)
	var zoom_btn := _btn("ZOOM")
	zoom_btn.pressed.connect(func() -> void:
		if plot_3d != null:
			plot_3d.cycle_zoom()
			if not _last_snapshot.is_empty():
				plot_3d.update_plot(_last_snapshot, _selected_target)
	)
	top.add_child(zoom_btn)
	var view_btn := _btn("VIEW")
	view_btn.pressed.connect(func() -> void:
		if plot_3d != null:
			plot_3d.cycle_view()
			if not _last_snapshot.is_empty():
				plot_3d.update_plot(_last_snapshot, _selected_target)
	)
	top.add_child(view_btn)

	plot_3d = SpatialPlot3D.new()
	plot_3d.custom_minimum_size = Vector2(278, 152)
	vbox.add_child(plot_3d)

	var dst_row := HBoxContainer.new()
	dst_row.add_theme_constant_override("separation", 4)
	vbox.add_child(dst_row)
	_dst_lbl = Label.new()
	_dst_lbl.text = "DST: BEACON"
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
	clr_btn.pressed.connect(func() -> void: course_requested.emit({
		"destination": null, "target_id": null, "max_throttle": 1.0, "arrival_mode": "RENDEZVOUS", "execute": false,
	}))
	act_row.add_child(clr_btn)
	_sync_dest_ui()
	_sync_profile_ui()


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
		"max_throttle": _max_thr,
		"arrival_mode": ARRIVAL_MODES[_arrival_idx],
		"execute": execute,
	}


func update_state(snapshot: Dictionary, selected_target: String = "") -> void:
	if snapshot.is_empty():
		return
	var sig := "%s/%s/%s|%s" % [str(snapshot.get("epoch", "")), str(snapshot.get("ship_id", "")), str(snapshot.get("revision", -1)), selected_target]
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
		var st_tag := "LIVE" if bool(pc.get("active", false)) else "STAGED"
		var tgt_name := str(pc.get("target_id", "")) if pc.get("target_id") != null else "XYZ"
		_plan_lbl.text = "%s %s -> %s · %.0fm · %s\ndV %.1fm/s · %.2fG · FLIP %.0fm · ETA %.0fs" % [
			st_tag,
			str(pc.get("arrival_mode", "")),
			tgt_name.to_upper(),
			float(pc.get("range_m", 0.0)),
			str(pc.get("feasibility_note", "NOMINAL")),
			float(pc.get("dv_mps", 0.0)),
			float(pc.get("peak_g", 0.0)),
			float(pc.get("flip_range_m", 0.0)),
			float(pc.get("eta_s", 0.0)),
		]
		_plan_lbl.add_theme_color_override("font_color", Color("62f5a8") if bool(pc.get("active", false)) else Color("ffb275"))
	else:
		_plan_lbl.text = "PLAN: PRESS PLOT TO PREVIEW BURN & FLIP\nTHR %.0f%% · MODE %s" % [_max_thr * 100.0, ARRIVAL_MODES[_arrival_idx]]
		_plan_lbl.add_theme_color_override("font_color", Color("a0a9bc"))

	_sync_dest_ui()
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
		_dst_lbl.text = "DST: CUSTOM XYZ"
	else:
		var lbl := _selected_target.to_upper() if not _selected_target.is_empty() else "NONE"
		_dst_lbl.text = "DST: %s" % lbl


func _sync_profile_ui() -> void:
	for i in range(THR_STEPS.size()):
		var col := Color("62f5a8") if absf(THR_STEPS[i] - _max_thr) < 0.01 else Color("a0a9bc")
		_thr_btns[i].add_theme_color_override("font_color", col)
	_mode_btn.text = ARRIVAL_MODES[_arrival_idx]


func _btn(caption: String) -> Button:
	var b := Button.new()
	b.text = caption
	b.focus_mode = Control.FOCUS_NONE
	b.add_theme_font_size_override("font_size", 10)
	return b
