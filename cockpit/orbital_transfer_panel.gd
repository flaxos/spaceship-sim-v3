extends PanelContainer
## PU-07: Ceres Persistent Orbital View, Transfer Planner & Return-After-Absence Summary Panel.
## Embedded inside the existing CIC / Cockpit workspace (NO second cockpit).
## Renders Dawn Ceres (469.73 km), Ceres Low Depot (700 km), Ceres High Depot (1,000 km),
## live ship position/velocity, Lambert transfer arc, multi-profile Pareto comparison,
## explicit APPROVE AUTONOMOUS PLAN / HOLD / ABORT / TAKE HELM controls, and Absence Summary.

const ExpanseTheme = preload("res://theme/expanse_theme.gd")
const ExpanseTokens = preload("res://theme/expanse_tokens.gd")

signal plan_compute_requested(dest_station_id: String)
signal plan_approve_requested(plan_id: String, candidate_hash: String)
signal plan_action_requested(action: String)
signal station_service_requested(service: String)

const CERES_R_M := 469730.0
const LOW_R_M := 700000.0
const HIGH_R_M := 1000000.0

var palette_mode := "DEFAULT"
var ui_font_scale := 1.0
var _state: Dictionary = {}
var _candidates: Array = []
var _selected_idx := 0

var _absence_banner: PanelContainer
var _absence_title: Label
var _absence_body: Label
var _map_canvas: Control
var _status_lbl: Label
var _cand_box: VBoxContainer
var _cand_btns: Array[Button] = []
var _approve_btn: Button
var _hold_btn: Button
var _abort_btn: Button
var _take_helm_btn: Button
var _refuel_btn: Button
var _dock_lbl: Label


class CeresOrbitCanvas extends Control:
	var owner_panel: Control

	func _draw() -> void:
		if owner_panel == null:
			return
		var sz := size
		if sz.x < 40.0 or sz.y < 40.0:
			return
		draw_rect(Rect2(Vector2.ZERO, sz), Color(0.018, 0.032, 0.060, 0.96), true)
		var cx := sz.x * 0.5
		var cy := sz.y * 0.5
		var center := Vector2(cx, cy)
		var px_per_m: float = (minf(sz.x, sz.y) * 0.42) / 1120000.0
		var font := ExpanseTheme.mono_bold()

		# Concentric orbital tracks (700 km & 1,000 km)
		draw_arc(center, LOW_R_M * px_per_m, 0.0, TAU, 96, Color(0.38, 0.96, 0.66, 0.32), 1.5, true)
		draw_arc(center, HIGH_R_M * px_per_m, 0.0, TAU, 96, Color(1.0, 0.74, 0.30, 0.32), 1.5, true)

		# Dawn Ceres body (469.73 km)
		var r_ceres := CERES_R_M * px_per_m
		draw_circle(center, r_ceres, Color(0.24, 0.29, 0.36, 1.0))
		draw_arc(center, r_ceres, 0.0, TAU, 72, Color(0.68, 0.80, 0.92, 0.65), 1.8, true)
		draw_string(font, center + Vector2(-34, -2), "1 CERES", HORIZONTAL_ALIGNMENT_LEFT, -1, 13, Color(0.92, 0.96, 1.0))
		draw_string(font, center + Vector2(-42, 14), "469.7 km", HORIZONTAL_ALIGNMENT_LEFT, -1, 11, Color(0.66, 0.78, 0.90))

		# Orbital ring labels
		draw_string(font, center + Vector2(LOW_R_M * px_per_m + 6.0, -4.0), "LOW 700 km", HORIZONTAL_ALIGNMENT_LEFT, -1, 11, Color(0.38, 0.96, 0.66, 0.9))
		draw_string(font, center + Vector2(HIGH_R_M * px_per_m + 6.0, 14.0), "HIGH 1,000 km", HORIZONTAL_ALIGNMENT_LEFT, -1, 11, Color(1.0, 0.74, 0.30, 0.9))

		# Depots & transfer arc from panel state
		var st: Dictionary = owner_panel.get("_state")
		var sim_s := float(st.get("sim_time_s", 0.0))
		var gm := 62.62905e9
		var depots := [
			{"name": "LOW DEPOT", "r": LOW_R_M, "m0": 0.0, "col": Color(0.38, 0.96, 0.66)},
			{"name": "HIGH DEPOT", "r": HIGH_R_M, "m0": deg_to_rad(38.9426), "col": Color(1.0, 0.74, 0.30)},
		]
		for d in depots:
			var n := sqrt(gm / pow(float(d["r"]), 3.0))
			var ang := float(d["m0"]) + n * sim_s
			var p := center + Vector2(cos(ang), -sin(ang)) * float(d["r"]) * px_per_m
			draw_rect(Rect2(p - Vector2(5, 5), Vector2(10, 10)), d["col"], true)
			draw_string(font, p + Vector2(9, 4), str(d["name"]), HORIZONTAL_ALIGNMENT_LEFT, -1, 11, d["col"])

		# Draw transfer trajectory samples if present
		var samples: Array = st.get("trajectory_samples", [])
		if samples.size() > 1:
			var pts := PackedVector2Array()
			for sp in samples:
				var rv: Array = sp.get("r_m", [0.0, 0.0, 0.0])
				pts.append(center + Vector2(float(rv[0]), -float(rv[1])) * px_per_m)
			draw_polyline(pts, Color(0.38, 0.96, 0.66, 0.92), 2.2, true)
			# Burn node diamonds at departure & arrival
			for node_pt in [pts[0], pts[pts.size() - 1]]:
				draw_circle(node_pt, 5.0, Color(1.0, 0.74, 0.30, 0.95))

		# Draw ship position & velocity arrow
		var ship_r: Array = st.get("position_m", [LOW_R_M, 0.0, 0.0])
		var ship_v: Array = st.get("velocity_mps", [0.0, 299.1, 0.0])
		var sp_pos := center + Vector2(float(ship_r[0]), -float(ship_r[1])) * px_per_m
		var v_vec := Vector2(float(ship_v[0]), -float(ship_v[1]))
		if v_vec.length() > 1e-3:
			draw_line(sp_pos, sp_pos + v_vec.normalized() * 28.0, Color(0.30, 0.88, 1.0), 2.2, true)
		draw_circle(sp_pos, 5.5, Color(1.0, 1.0, 1.0))
		draw_arc(sp_pos, 8.5, 0.0, TAU, 24, Color(0.30, 0.88, 1.0, 0.95), 1.6, true)
		draw_string(font, sp_pos + Vector2(11, -8), str(st.get("ship_id", "HESPER_01")).to_upper(), HORIZONTAL_ALIGNMENT_LEFT, -1, 12, Color(0.95, 0.98, 1.0))


func _ready() -> void:
	theme = ExpanseTheme.build_theme(palette_mode, ui_font_scale)
	var bg := StyleBoxFlat.new()
	bg.bg_color = Color(0.014, 0.024, 0.046, 0.98)
	bg.border_color = Color(0.24, 0.45, 0.64, 0.72)
	bg.set_border_width_all(1)
	bg.set_content_margin_all(10)
	add_theme_stylebox_override("panel", bg)

	var root_v := VBoxContainer.new()
	root_v.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	root_v.size_flags_vertical = Control.SIZE_EXPAND_FILL
	root_v.add_theme_constant_override("separation", 8)
	add_child(root_v)

	# 1. Return-After-Absence Bridge Summary Banner
	_absence_banner = PanelContainer.new()
	var ab_sb := StyleBoxFlat.new()
	ab_sb.bg_color = Color(0.04, 0.14, 0.20, 0.94)
	ab_sb.border_color = Color(0.38, 0.96, 0.66, 0.75)
	ab_sb.set_border_width_all(1)
	ab_sb.set_content_margin_all(8)
	_absence_banner.add_theme_stylebox_override("panel", ab_sb)
	root_v.add_child(_absence_banner)

	var ab_v := VBoxContainer.new()
	ab_v.add_theme_constant_override("separation", 2)
	_absence_banner.add_child(ab_v)
	_absence_title = Label.new()
	_absence_title.text = "RETURN-AFTER-ABSENCE BRIDGE SUMMARY · CERES PERSISTENT SECTOR"
	_absence_title.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_absence_title.add_theme_color_override("font_color", Color("62f5a8"))
	ab_v.add_child(_absence_title)
	_absence_body = Label.new()
	_absence_body.text = "HESPER_01 docked at Ceres Low Depot (700 km) · Ready to plot autonomous orbital transfer to Ceres High Depot (1,000 km)."
	_absence_body.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_absence_body.add_theme_color_override("font_color", Color("eef4ff"))
	ab_v.add_child(_absence_body)

	# 2. Split: Left Orbital Map | Right Transfer Planner & Autonomy Deck
	var split := HBoxContainer.new()
	split.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	split.size_flags_vertical = Control.SIZE_EXPAND_FILL
	split.add_theme_constant_override("separation", 10)
	root_v.add_child(split)

	var left_v := VBoxContainer.new()
	left_v.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	left_v.size_flags_vertical = Control.SIZE_EXPAND_FILL
	left_v.size_flags_stretch_ratio = 1.35
	left_v.add_theme_constant_override("separation", 6)
	split.add_child(left_v)

	var canvas := CeresOrbitCanvas.new()
	canvas.owner_panel = self
	canvas.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	canvas.size_flags_vertical = Control.SIZE_EXPAND_FILL
	canvas.custom_minimum_size = Vector2(360, 260)
	_map_canvas = canvas
	left_v.add_child(_map_canvas)

	_status_lbl = Label.new()
	_status_lbl.text = "FRAME: BCI:ceres · MODE: DOCKED · FUEL: 620.0 kg · RCS: 120.0 kg · TEMP: 310 K"
	_status_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_status_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_status_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	left_v.add_child(_status_lbl)

	# Right: Profile picker + explicit approval + controls + station service
	var right_scroll := ScrollContainer.new()
	right_scroll.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	right_scroll.size_flags_vertical = Control.SIZE_EXPAND_FILL
	right_scroll.size_flags_stretch_ratio = 0.95
	split.add_child(right_scroll)

	var right_v := VBoxContainer.new()
	right_v.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	right_v.add_theme_constant_override("separation", 8)
	right_scroll.add_child(right_v)

	var hdr := Label.new()
	hdr.text = "STRATEGIC TRANSFER PROFILES"
	hdr.add_theme_font_override("font", ExpanseTheme.display_bold())
	hdr.add_theme_color_override("font_color", Color("ffb84d"))
	right_v.add_child(hdr)

	var plot_btn := Button.new()
	plot_btn.text = "COMPUTE CERES LOW → HIGH TRANSFER"
	plot_btn.pressed.connect(func() -> void: plan_compute_requested.emit("ceres_high_depot"))
	right_v.add_child(plot_btn)

	_cand_box = VBoxContainer.new()
	_cand_box.add_theme_constant_override("separation", 5)
	right_v.add_child(_cand_box)

	_approve_btn = Button.new()
	_approve_btn.text = "APPROVE AUTONOMOUS PLAN"
	_approve_btn.add_theme_color_override("font_color", Color("62f5a8"))
	_approve_btn.pressed.connect(func() -> void:
		if _selected_idx >= 0 and _selected_idx < _candidates.size():
			var c: Dictionary = _candidates[_selected_idx]
			plan_approve_requested.emit(str(c.get("plan_id", "")), str(c.get("candidate_hash", "")))
	)
	right_v.add_child(_approve_btn)

	var act_row := HFlowContainer.new()
	act_row.add_theme_constant_override("h_separation", 6)
	act_row.add_theme_constant_override("v_separation", 6)
	right_v.add_child(act_row)

	_hold_btn = Button.new()
	_hold_btn.text = "HOLD PLAN"
	_hold_btn.pressed.connect(func() -> void: plan_action_requested.emit("hold"))
	act_row.add_child(_hold_btn)

	_take_helm_btn = Button.new()
	_take_helm_btn.text = "TAKE HELM (CUT)"
	_take_helm_btn.add_theme_color_override("font_color", Color("ff8066"))
	_take_helm_btn.pressed.connect(func() -> void: plan_action_requested.emit("cut"))
	act_row.add_child(_take_helm_btn)

	_abort_btn = Button.new()
	_abort_btn.text = "ABORT"
	_abort_btn.pressed.connect(func() -> void: plan_action_requested.emit("abort"))
	act_row.add_child(_abort_btn)

	_dock_lbl = Label.new()
	_dock_lbl.text = "STATION SERVICES: Docked at Ceres Low Depot · Finite fuel available"
	_dock_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_dock_lbl.add_theme_color_override("font_color", Color("b8d7ee"))
	right_v.add_child(_dock_lbl)

	_refuel_btn = Button.new()
	_refuel_btn.text = "STATION REFUEL (+150 kg)"
	_refuel_btn.pressed.connect(func() -> void: station_service_requested.emit("refuel_main"))
	right_v.add_child(_refuel_btn)

	apply_scale(ui_font_scale)


func apply_scale(font_scale: float) -> void:
	ui_font_scale = clampf(font_scale, 0.85, 1.45)
	theme = ExpanseTheme.build_theme(palette_mode, ui_font_scale)
	var base_sz := int(round(13.0 * ui_font_scale))
	var hdr_sz := int(round(15.0 * ui_font_scale))
	if _absence_title != null:
		_absence_title.add_theme_font_size_override("font_size", hdr_sz)
	if _absence_body != null:
		_absence_body.add_theme_font_size_override("font_size", base_sz)
	if _status_lbl != null:
		_status_lbl.add_theme_font_size_override("font_size", base_sz)
	if _dock_lbl != null:
		_dock_lbl.add_theme_font_size_override("font_size", base_sz)


func set_orbital_snapshot(snapshot: Dictionary) -> void:
	_state = snapshot.duplicate(true)
	_candidates = Array(_state.get("candidates", []))
	if _selected_idx >= _candidates.size():
		_selected_idx = 0

	var abs_sum: Dictionary = _state.get("absence_summary", {})
	if not abs_sum.is_empty():
		_absence_title.text = "RETURN-AFTER-ABSENCE · %s · %s" % [
			str(abs_sum.get("plan_status", "IDLE")).to_upper(),
			str(abs_sum.get("plan_phase", "IDLE")).to_upper(),
		]
		_absence_body.text = "Elapsed %.0fs · Impulse %.0f N·s · Fuel used %.1f kg · Remaining %.1f kg · Temp %.0f K · %s" % [
			float(abs_sum.get("elapsed_s", 0.0)),
			float(abs_sum.get("delivered_impulse_n_s", 0.0)),
			float(abs_sum.get("consumed_propellant_kg", 0.0)),
			float(abs_sum.get("main_fuel_kg", 0.0)),
			float(abs_sum.get("temp_k", 300.0)),
			("DOCKED @ " + str(abs_sum.get("docked_station_id", ""))) if abs_sum.get("docked_station_id") else ("MODE: " + str(abs_sum.get("fidelity", "ACTIVE"))),
		]

	_status_lbl.text = "FRAME: %s · MODE: %s · FUEL: %.1f kg · RCS: %.1f kg · TEMP: %.0f K" % [
		str(_state.get("frame_id", "BCI:ceres")),
		str(_state.get("fidelity", "ACTIVE")),
		float(_state.get("main_fuel_kg", 0.0)),
		float(_state.get("rcs_fuel_kg", 0.0)),
		float(_state.get("temp_k", 300.0)),
	]
	var dock_st := str(_state.get("docked_station_id", ""))
	_dock_lbl.text = ("DOCKED AT %s · Finite depot stock ready" % dock_st.to_upper()) if not dock_st.is_empty() else "IN ORBIT · Dock at Ceres Low or High Depot for refuel/repair"
	_refuel_btn.disabled = dock_st.is_empty()

	# Rebuild candidate selection buttons
	for child in _cand_box.get_children():
		child.queue_free()
	_cand_btns.clear()
	for i in range(_candidates.size()):
		var c: Dictionary = _candidates[i]
		var idx := i
		var b := Button.new()
		b.alignment = HORIZONTAL_ALIGNMENT_LEFT
		b.text = "%s%s · %.0f min · Δv %.1f m/s · Fuel %.1f kg" % [
			"▸ " if idx == _selected_idx else "  ",
			str(c.get("profile_name", "PLAN")),
			float(c.get("tof_s", 0.0)) / 60.0,
			float(c.get("total_dv_mps", 0.0)),
			float(c.get("estimated_propellant_kg", 0.0)),
		]
		b.pressed.connect(func() -> void:
			_selected_idx = idx
			set_orbital_snapshot(_state)
		)
		_cand_box.add_child(b)
		_cand_btns.append(b)
	_approve_btn.disabled = _candidates.is_empty()
	if _map_canvas != null:
		_map_canvas.queue_redraw()
