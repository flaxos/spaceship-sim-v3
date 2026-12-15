extends PanelContainer
## PU-07: Ceres Persistent Orbital View, Live Transfer Planner & Return-After-Absence Summary Panel.
## Embedded inside the existing CIC / Cockpit workspace (NO second cockpit).
## Renders Dawn Ceres (469.73 km), Ceres Low Depot (700 km), Ceres High Depot (1,000 km),
## live ship position/velocity, Lambert transfer arc, multi-profile Pareto comparison,
## explicit APPROVE AUTONOMOUS PLAN / HOLD / RESUME / ABORT / TAKE HELM controls,
## shared clock controls, standing orders, helm seat claim, outage recovery bar,
## 401 token re-sync recovery banner, and committed voyage event log.

const ExpanseTheme = preload("res://theme/expanse_theme.gd")
const ExpanseTokens = preload("res://theme/expanse_tokens.gd")

signal plan_compute_requested(dest_station_id: String)
signal candidate_selected(plan_id: String)
signal plan_approve_requested(plan_id: String, candidate_hash: String)
signal plan_action_requested(action: String)
signal station_service_requested(service: String)
signal clock_rate_requested(rate: int)
signal recovery_preview_requested(mode: String)
signal recovery_commit_requested
signal open_web_requested
signal return_to_menu_requested
signal resync_tokens_requested
signal standing_orders_changed(orders: Dictionary)
signal helm_seat_toggled(claim: bool)

const CERES_R_M := 469730.0
const LOW_R_M := 700000.0
const HIGH_R_M := 1000000.0
const CERES_GM := 62.62905e9

var palette_mode := "DEFAULT"
var ui_font_scale := 1.0
var _state: Dictionary = {}
var _candidates: Array = []
var _selected_idx := 0
var _dest_station_id := "ceres_high_depot"
var _last_auto_dock_id := ""
var _reserve_choices := [20.0, 30.0, 40.0, 80.0, 120.0]

var _absence_banner: PanelContainer
var _absence_title: Label
var _absence_body: Label
var _auth_bar: PanelContainer
var _auth_bar_lbl: Label
var _resync_btn: Button
var _recovery_bar: PanelContainer
var _rec_lbl: Label
var _pf_btn: Button
var _pa_btn: Button
var _commit_rec_btn: Button
var _map_canvas: Control
var _phase_lbl: Label
var _phase_bar: ProgressBar
var _status_lbl: Label
var _events_lbl: Label
var _feedback_lbl: Label
var _hdr_lbl: Label
var _dest_high_btn: Button
var _dest_low_btn: Button
var _plot_btn: Button
var _cand_box: VBoxContainer
var _cand_btns: Array[Button] = []
var _cand_plan_ids: Array[String] = []
var _approve_btn: Button
var _hold_btn: Button
var _resume_btn: Button
var _abort_btn: Button
var _take_helm_btn: Button
var _refuel_btn: Button
var _rcs_btn: Button
var _repair_btn: Button
var _dock_lbl: Label
var _clock_lbl: Label
var _rate_btns: Dictionary = {}
var _web_btn: Button
var _menu_btn: Button
var _offline_auto_btn: Button
var _reserve_btn: Button
var _helm_seat_btn: Button


class CeresOrbitCanvas extends Control:
	var owner_panel: Control

	func _draw() -> void:
		if owner_panel == null:
			return
		var sz := size
		if sz.x < 40.0 or sz.y < 40.0:
			return
		draw_rect(Rect2(Vector2.ZERO, sz), Color(0.015, 0.028, 0.052, 0.98), true)
		var cx := sz.x * 0.5
		var cy := sz.y * 0.5
		var center := Vector2(cx, cy)
		var px_per_m: float = (minf(sz.x, sz.y) * 0.42) / 1120000.0
		var font := ExpanseTheme.mono_bold()

		# Subtle polar crosshair & range reference ticks
		var grid_col := Color(0.28, 0.56, 0.72, 0.14)
		var max_r := HIGH_R_M * px_per_m * 1.08
		draw_line(center - Vector2(max_r, 0), center + Vector2(max_r, 0), grid_col, 1.0)
		draw_line(center - Vector2(0, max_r), center + Vector2(0, max_r), grid_col, 1.0)

		# Concentric orbital tracks (700 km & 1,000 km)
		draw_arc(center, LOW_R_M * px_per_m, 0.0, TAU, 96, Color(0.38, 0.96, 0.66, 0.36), 1.6, true)
		draw_arc(center, HIGH_R_M * px_per_m, 0.0, TAU, 96, Color(1.0, 0.74, 0.30, 0.36), 1.6, true)

		# Dawn Ceres body (469.73 km)
		var r_ceres := CERES_R_M * px_per_m
		draw_circle(center, r_ceres, Color(0.22, 0.27, 0.35, 1.0))
		draw_circle(center + Vector2(-r_ceres * 0.22, -r_ceres * 0.20), r_ceres * 0.55, Color(0.30, 0.36, 0.45, 0.35))
		draw_arc(center, r_ceres, 0.0, TAU, 72, Color(0.68, 0.80, 0.92, 0.68), 1.8, true)
		draw_string(font, center + Vector2(-34, -2), "1 CERES", HORIZONTAL_ALIGNMENT_LEFT, -1, 13, Color(0.92, 0.96, 1.0))
		draw_string(font, center + Vector2(-42, 14), "469.7 km", HORIZONTAL_ALIGNMENT_LEFT, -1, 11, Color(0.66, 0.78, 0.90))

		# Orbital ring labels placed cleanly at 6 o'clock so they never overlap B1 or depots at 0 deg
		draw_string(font, center + Vector2(-38.0, LOW_R_M * px_per_m - 6.0), "LOW 700 km", HORIZONTAL_ALIGNMENT_LEFT, -1, 11, Color(0.38, 0.96, 0.66, 0.9))
		draw_string(font, center + Vector2(-46.0, HIGH_R_M * px_per_m + 14.0), "HIGH 1,000 km", HORIZONTAL_ALIGNMENT_LEFT, -1, 11, Color(1.0, 0.74, 0.30, 0.9))

		# Depots & transfer arc from panel state
		var st: Dictionary = owner_panel.get("_state")
		var sim_s := float(st.get("sim_time_s", 0.0))
		var depots := [
			{"name": "LOW DEPOT", "r": LOW_R_M, "m0": 0.0, "col": Color(0.38, 0.96, 0.66)},
			{"name": "HIGH DEPOT", "r": HIGH_R_M, "m0": deg_to_rad(38.9426), "col": Color(1.0, 0.74, 0.30)},
		]
		for d in depots:
			var n := sqrt(CERES_GM / pow(float(d["r"]), 3.0))
			var ang := float(d["m0"]) + n * sim_s
			var p := center + Vector2(cos(ang), -sin(ang)) * float(d["r"]) * px_per_m
			draw_rect(Rect2(p - Vector2(5, 5), Vector2(10, 10)), d["col"], true)
			draw_arc(p, 9.0, 0.0, TAU, 20, Color(d["col"].r, d["col"].g, d["col"].b, 0.45), 1.2, true)
			draw_string(font, p + Vector2(10, 4), str(d["name"]), HORIZONTAL_ALIGNMENT_LEFT, -1, 11, d["col"])

		# Draw transfer trajectory samples & burn nodes if present
		var samples: Array = st.get("trajectory_samples", [])
		if samples.size() > 1:
			var pts := PackedVector2Array()
			for sp in samples:
				var rv: Array = sp.get("r_m", [0.0, 0.0, 0.0])
				pts.append(center + Vector2(float(rv[0]), -float(rv[1])) * px_per_m)
			draw_polyline(pts, Color(0.38, 0.96, 0.66, 0.92), 2.4, true)
			var b1 := pts[0]
			var b2 := pts[pts.size() - 1]
			draw_circle(b1, 5.0, Color(0.38, 0.96, 0.66, 0.95))
			draw_string(font, b1 + Vector2(8, -6), "B1", HORIZONTAL_ALIGNMENT_LEFT, -1, 10, Color(0.38, 0.96, 0.66))
			draw_circle(b2, 5.0, Color(1.0, 0.74, 0.30, 0.95))
			draw_string(font, b2 + Vector2(8, -6), "B2", HORIZONTAL_ALIGNMENT_LEFT, -1, 10, Color(1.0, 0.74, 0.30))

		# Draw player ship position, current altitude ring & velocity arrow (only when ship is visible)
		if bool(st.get("ship_visible", true)):
			var ship_r: Array = st.get("position_m", [LOW_R_M, 0.0, 0.0])
			var ship_v: Array = st.get("velocity_mps", [0.0, 299.1, 0.0])
			var cur_r := Vector2(float(ship_r[0]), float(ship_r[1])).length()
			if cur_r > CERES_R_M:
				draw_arc(center, cur_r * px_per_m, 0.0, TAU, 80, Color(0.30, 0.88, 1.0, 0.16), 1.0, true)
			var sp_pos := center + Vector2(float(ship_r[0]), -float(ship_r[1])) * px_per_m
			var v_vec := Vector2(float(ship_v[0]), -float(ship_v[1]))
			if v_vec.length() > 1e-3:
				draw_line(sp_pos, sp_pos + v_vec.normalized() * 30.0, Color(0.30, 0.88, 1.0), 2.2, true)
			draw_circle(sp_pos, 5.5, Color(1.0, 1.0, 1.0))
			draw_arc(sp_pos, 9.0, 0.0, TAU, 24, Color(0.30, 0.88, 1.0, 0.95), 1.7, true)
			draw_string(font, sp_pos + Vector2(12, -8), str(st.get("ship_id", "HESPER_01")).to_upper(), HORIZONTAL_ALIGNMENT_LEFT, -1, 12, Color(0.95, 0.98, 1.0))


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

	# 1. Return-After-Absence Bridge Summary Banner + Live Clock & Menu Controls
	_absence_banner = PanelContainer.new()
	var ab_sb := StyleBoxFlat.new()
	ab_sb.bg_color = Color(0.04, 0.14, 0.20, 0.94)
	ab_sb.border_color = Color(0.38, 0.96, 0.66, 0.75)
	ab_sb.set_border_width_all(1)
	ab_sb.set_content_margin_all(8)
	_absence_banner.add_theme_stylebox_override("panel", ab_sb)
	root_v.add_child(_absence_banner)

	var ab_row := HBoxContainer.new()
	ab_row.add_theme_constant_override("separation", 10)
	_absence_banner.add_child(ab_row)

	var ab_v := VBoxContainer.new()
	ab_v.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	ab_v.add_theme_constant_override("separation", 2)
	ab_row.add_child(ab_v)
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

	var top_actions := HFlowContainer.new()
	top_actions.add_theme_constant_override("h_separation", 5)
	top_actions.add_theme_constant_override("v_separation", 5)
	top_actions.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	top_actions.size_flags_stretch_ratio = 0.9
	top_actions.alignment = FlowContainer.ALIGNMENT_END
	ab_row.add_child(top_actions)
	_clock_lbl = Label.new()
	_clock_lbl.text = "T+0m · 1x"
	_clock_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_clock_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	top_actions.add_child(_clock_lbl)
	for r in [0, 1, 4, 8]:
		var rv := int(r)
		var rb := Button.new()
		rb.text = "PAUSE" if rv == 0 else "%dx" % rv
		rb.focus_mode = Control.FOCUS_NONE
		rb.pressed.connect(func() -> void: clock_rate_requested.emit(rv))
		top_actions.add_child(rb)
		_rate_btns[rv] = rb
	_web_btn = Button.new()
	_web_btn.text = "WEB UI"
	_web_btn.focus_mode = Control.FOCUS_NONE
	_web_btn.tooltip_text = "Open this Persistent Universe ship in your browser (/universe)"
	_web_btn.pressed.connect(func() -> void: open_web_requested.emit())
	top_actions.add_child(_web_btn)
	_menu_btn = Button.new()
	_menu_btn.text = "MAIN MENU"
	_menu_btn.focus_mode = Control.FOCUS_NONE
	_menu_btn.tooltip_text = "Return to Main Menu (leaves persistent server running unattended)"
	_menu_btn.add_theme_color_override("font_color", Color("ffb84d"))
	_menu_btn.pressed.connect(func() -> void: return_to_menu_requested.emit())
	top_actions.add_child(_menu_btn)

	# 1A. Visible 401 Auth Recovery Bar (hidden unless authentication failed!)
	_auth_bar = PanelContainer.new()
	_auth_bar.visible = false
	var auth_sb := StyleBoxFlat.new()
	auth_sb.bg_color = Color(0.24, 0.06, 0.06, 0.96)
	auth_sb.border_color = Color(1.0, 0.42, 0.36, 0.95)
	auth_sb.set_border_width_all(1)
	auth_sb.set_content_margin_all(7)
	_auth_bar.add_theme_stylebox_override("panel", auth_sb)
	root_v.add_child(_auth_bar)
	var auth_r := HFlowContainer.new()
	auth_r.add_theme_constant_override("h_separation", 8)
	auth_r.add_theme_constant_override("v_separation", 6)
	_auth_bar.add_child(auth_r)
	_auth_bar_lbl = Label.new()
	_auth_bar_lbl.text = "Authentication failed (401)"
	_auth_bar_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_auth_bar_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_auth_bar_lbl.add_theme_color_override("font_color", Color("ffd0cc"))
	auth_r.add_child(_auth_bar_lbl)
	_resync_btn = Button.new()
	_resync_btn.text = "RE-SYNC LOCAL TOKENS"
	_resync_btn.add_theme_color_override("font_color", Color("62f5a8"))
	_resync_btn.pressed.connect(func() -> void: resync_tokens_requested.emit())
	auth_r.add_child(_resync_btn)

	# 1B. Staged Outage Recovery Bar (only visible for Host Admin when server reports RECOVERY_REQUIRED!)
	_recovery_bar = PanelContainer.new()
	_recovery_bar.visible = false
	var rec_sb := StyleBoxFlat.new()
	rec_sb.bg_color = Color(0.22, 0.08, 0.04, 0.95)
	rec_sb.border_color = Color(1.0, 0.52, 0.30, 0.90)
	rec_sb.set_border_width_all(1)
	rec_sb.set_content_margin_all(6)
	_recovery_bar.add_theme_stylebox_override("panel", rec_sb)
	root_v.add_child(_recovery_bar)
	var rec_v := VBoxContainer.new()
	rec_v.add_theme_constant_override("separation", 6)
	_recovery_bar.add_child(rec_v)
	_rec_lbl = Label.new()
	_rec_lbl.text = "SERVER OUTAGE RECOVERY REQUIRED — Preview Freeze or Advance, then Commit:"
	_rec_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_rec_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_rec_lbl.add_theme_color_override("font_color", Color("ffd2a6"))
	rec_v.add_child(_rec_lbl)
	var rec_r := HFlowContainer.new()
	rec_r.add_theme_constant_override("h_separation", 8)
	rec_r.add_theme_constant_override("v_separation", 6)
	rec_v.add_child(rec_r)
	_pf_btn = Button.new()
	_pf_btn.text = "PREVIEW FREEZE"
	_pf_btn.pressed.connect(func() -> void: recovery_preview_requested.emit("FREEZE"))
	rec_r.add_child(_pf_btn)
	_pa_btn = Button.new()
	_pa_btn.text = "PREVIEW ADVANCE 60s"
	_pa_btn.pressed.connect(func() -> void: recovery_preview_requested.emit("ADVANCE"))
	rec_r.add_child(_pa_btn)
	_commit_rec_btn = Button.new()
	_commit_rec_btn.text = "COMMIT RECOVERY"
	_commit_rec_btn.disabled = true
	_commit_rec_btn.add_theme_color_override("font_color", Color("62f5a8"))
	_commit_rec_btn.pressed.connect(func() -> void: recovery_commit_requested.emit())
	rec_r.add_child(_commit_rec_btn)

	# 2. Split: Left Orbital Map + Transfer Progress + Telemetry + Events | Right Planner & Controls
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
	canvas.custom_minimum_size = Vector2(360, 220)
	_map_canvas = canvas
	left_v.add_child(_map_canvas)

	var phase_row := HBoxContainer.new()
	phase_row.add_theme_constant_override("separation", 8)
	left_v.add_child(phase_row)
	_phase_lbl = Label.new()
	_phase_lbl.text = "VOYAGE PHASE: IDLE · DOCKED AT LOW DEPOT"
	_phase_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_phase_lbl.add_theme_color_override("font_color", Color("62f5a8"))
	phase_row.add_child(_phase_lbl)
	_phase_bar = ProgressBar.new()
	_phase_bar.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_phase_bar.min_value = 0.0
	_phase_bar.max_value = 100.0
	_phase_bar.value = 0.0
	_phase_bar.show_percentage = false
	_phase_bar.custom_minimum_size = Vector2(120, 12)
	phase_row.add_child(_phase_bar)

	_status_lbl = Label.new()
	_status_lbl.text = "FRAME: BCI:ceres · MODE: DOCKED · FUEL: 620.0 kg · RCS: 120.0 kg · TEMP: 310 K"
	_status_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_status_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_status_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	left_v.add_child(_status_lbl)

	_events_lbl = Label.new()
	_events_lbl.text = "VOYAGE LOG: Compute a transfer plan and click APPROVE AUTONOMOUS PLAN to depart."
	_events_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_events_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_events_lbl.add_theme_color_override("font_color", Color("9ab6d1"))
	left_v.add_child(_events_lbl)

	# Right: Destination + Profile picker + explicit approval + controls + station service + standing orders
	var right_scroll := ScrollContainer.new()
	right_scroll.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	right_scroll.size_flags_vertical = Control.SIZE_EXPAND_FILL
	right_scroll.size_flags_stretch_ratio = 0.95
	split.add_child(right_scroll)

	var right_v := VBoxContainer.new()
	right_v.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	right_v.add_theme_constant_override("separation", 7)
	right_scroll.add_child(right_v)

	_hdr_lbl = Label.new()
	_hdr_lbl.text = "STRATEGIC TRANSFER PROFILES"
	_hdr_lbl.add_theme_font_override("font", ExpanseTheme.display_bold())
	_hdr_lbl.add_theme_color_override("font_color", Color("ffb84d"))
	right_v.add_child(_hdr_lbl)

	var dest_row := HBoxContainer.new()
	dest_row.add_theme_constant_override("separation", 6)
	right_v.add_child(dest_row)
	_dest_high_btn = Button.new()
	_dest_high_btn.text = "TO HIGH DEPOT (1,000 km)"
	_dest_high_btn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_dest_high_btn.pressed.connect(func() -> void: _set_destination("ceres_high_depot"))
	dest_row.add_child(_dest_high_btn)
	_dest_low_btn = Button.new()
	_dest_low_btn.text = "TO LOW DEPOT (700 km)"
	_dest_low_btn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_dest_low_btn.pressed.connect(func() -> void: _set_destination("ceres_low_depot"))
	dest_row.add_child(_dest_low_btn)
	_set_destination("ceres_high_depot")

	_plot_btn = Button.new()
	_plot_btn.text = "COMPUTE TRANSFER PLANS"
	_plot_btn.add_theme_color_override("font_color", Color("8de4dd"))
	_plot_btn.pressed.connect(func() -> void: plan_compute_requested.emit(_dest_station_id))
	right_v.add_child(_plot_btn)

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

	_resume_btn = Button.new()
	_resume_btn.text = "RESUME"
	_resume_btn.add_theme_color_override("font_color", Color("8de4dd"))
	_resume_btn.pressed.connect(func() -> void: plan_action_requested.emit("resume"))
	act_row.add_child(_resume_btn)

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

	var svc_row := HFlowContainer.new()
	svc_row.add_theme_constant_override("h_separation", 6)
	svc_row.add_theme_constant_override("v_separation", 6)
	right_v.add_child(svc_row)

	_refuel_btn = Button.new()
	_refuel_btn.text = "STATION REFUEL (+150 kg)"
	_refuel_btn.pressed.connect(func() -> void: station_service_requested.emit("refuel_main"))
	svc_row.add_child(_refuel_btn)

	_rcs_btn = Button.new()
	_rcs_btn.text = "REFUEL RCS (+30 kg)"
	_rcs_btn.pressed.connect(func() -> void: station_service_requested.emit("refuel_rcs"))
	svc_row.add_child(_rcs_btn)

	_repair_btn = Button.new()
	_repair_btn.text = "REPAIR HULL"
	_repair_btn.pressed.connect(func() -> void: station_service_requested.emit("repair_hull"))
	svc_row.add_child(_repair_btn)

	# Standing orders & Helm seat authority strip
	var so_row := HFlowContainer.new()
	so_row.add_theme_constant_override("h_separation", 6)
	so_row.add_theme_constant_override("v_separation", 6)
	right_v.add_child(so_row)

	_offline_auto_btn = Button.new()
	_offline_auto_btn.text = "AUTO-DOCK: ON"
	_offline_auto_btn.pressed.connect(func() -> void:
		var cur_so: Dictionary = _state.get("standing_orders", {})
		var cur_on := bool(cur_so.get("auto_dock_authorized", true))
		standing_orders_changed.emit({"auto_dock_authorized": not cur_on})
	)
	so_row.add_child(_offline_auto_btn)

	_reserve_btn = Button.new()
	_reserve_btn.text = "FUEL RESERVE: 30 kg"
	_reserve_btn.pressed.connect(func() -> void:
		var cur_so: Dictionary = _state.get("standing_orders", {})
		var cur_val := float(cur_so.get("min_fuel_reserve_kg", 30.0))
		var next_val := 30.0
		for rv in _reserve_choices:
			if rv > cur_val + 0.5:
				next_val = rv
				break
		if cur_val >= _reserve_choices[_reserve_choices.size() - 1] - 0.5:
			next_val = _reserve_choices[0]
		standing_orders_changed.emit({"min_fuel_reserve_kg": next_val})
	)
	so_row.add_child(_reserve_btn)

	_helm_seat_btn = Button.new()
	_helm_seat_btn.text = "CLAIM HELM"
	_helm_seat_btn.pressed.connect(func() -> void:
		var seats: Dictionary = _state.get("seat_owners", {})
		var helm_owner := str(seats.get("helm", "") if seats.get("helm") != null else "")
		helm_seat_toggled.emit(not _owns_helm_seat(helm_owner))
	)
	so_row.add_child(_helm_seat_btn)

	_feedback_lbl = Label.new()
	_feedback_lbl.text = ""
	_feedback_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_feedback_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_feedback_lbl.add_theme_color_override("font_color", Color("62f5a8"))
	right_v.add_child(_feedback_lbl)

	apply_scale(ui_font_scale)


func _set_destination(dest_id: String) -> void:
	_dest_station_id = dest_id
	if _dest_high_btn != null:
		_dest_high_btn.add_theme_color_override("font_color", Color("62f5a8") if dest_id == "ceres_high_depot" else Color("a8b8cc"))
	if _dest_low_btn != null:
		_dest_low_btn.add_theme_color_override("font_color", Color("62f5a8") if dest_id == "ceres_low_depot" else Color("a8b8cc"))


func set_feedback(msg: String, is_error: bool = false) -> void:
	if _feedback_lbl != null:
		_feedback_lbl.text = msg
		_feedback_lbl.add_theme_color_override("font_color", Color("ff8066") if is_error else Color("62f5a8"))


func _owns_helm_seat(helm_owner: String) -> bool:
	if helm_owner.is_empty():
		return false
	var my_acct := str(_state.get("account_id", ""))
	if my_acct.is_empty():
		return false
	return helm_owner == my_acct or helm_owner.begins_with(my_acct + ":")


func set_palette_mode(mode: String) -> void:
	palette_mode = ExpanseTokens.normalize_mode(mode)
	apply_scale(ui_font_scale)


func apply_scale(font_scale: float) -> void:
	ui_font_scale = clampf(font_scale, 0.85, 1.45)
	theme = ExpanseTheme.build_theme(palette_mode, ui_font_scale)
	var base_sz := int(round(13.0 * ui_font_scale))
	var hdr_sz := int(round(15.0 * ui_font_scale))
	var sm_sz := int(round(11.0 * ui_font_scale))
	var btn_sz := int(round(12.0 * ui_font_scale))
	for lbl in [_absence_title, _hdr_lbl]:
		if lbl != null:
			(lbl as Label).add_theme_font_size_override("font_size", hdr_sz)
	for lbl in [_absence_body, _status_lbl, _dock_lbl, _auth_bar_lbl, _rec_lbl, _feedback_lbl]:
		if lbl != null:
			(lbl as Label).add_theme_font_size_override("font_size", base_sz)
	for lbl in [_phase_lbl, _events_lbl, _clock_lbl]:
		if lbl != null:
			(lbl as Label).add_theme_font_size_override("font_size", sm_sz)
	var all_btns: Array[Button] = [
		_resync_btn, _pf_btn, _pa_btn, _commit_rec_btn, _web_btn, _menu_btn,
		_dest_high_btn, _dest_low_btn, _plot_btn, _approve_btn, _hold_btn,
		_resume_btn, _take_helm_btn, _abort_btn, _refuel_btn, _rcs_btn,
		_repair_btn, _offline_auto_btn, _reserve_btn, _helm_seat_btn,
	]
	for rb in _rate_btns.values():
		if rb is Button:
			all_btns.push_back(rb as Button)
	for cb in _cand_btns:
		if cb != null:
			all_btns.push_back(cb)
	for b in all_btns:
		if b != null:
			b.add_theme_font_size_override("font_size", btn_sz)


func _phase_progress_pct(phase: String, status: String) -> float:
	if status == "COMPLETED":
		return 100.0
	match phase.to_upper():
		"UNDOCK", "ALIGN", "BURN_1", "DEPART":
			return 22.0
		"COAST", "TRANSIT":
			return 55.0
		"INSERT", "BURN_2", "ARRIVE":
			return 80.0
		"RENDEZVOUS", "DOCK", "FINAL_APPROACH":
			return 92.0
		"DOCKED", "COMPLETE", "COMPLETED":
			return 100.0
	return 0.0


func set_orbital_snapshot(snapshot: Dictionary) -> void:
	_state = snapshot.duplicate(true)
	_candidates = Array(_state.get("candidates", []))
	if _selected_idx >= _candidates.size():
		_selected_idx = 0

	var auth_err := str(_state.get("auth_error", ""))
	if _auth_bar != null:
		_auth_bar.visible = not auth_err.is_empty()
	if _auth_bar_lbl != null and not auth_err.is_empty():
		_auth_bar_lbl.text = auth_err

	var lc := str(_state.get("lifecycle", "RUNNING"))
	var is_admin := bool(_state.get("principal_is_admin", false))
	var rec_needed := (lc == "RECOVERY_REQUIRED" or lc == "PREVIEW")
	if _recovery_bar != null:
		_recovery_bar.visible = rec_needed and is_admin
	if _commit_rec_btn != null:
		_commit_rec_btn.disabled = str(_state.get("last_preview_hash", "")).is_empty()

	var sim_s := float(_state.get("sim_time_s", 0.0))
	var mins := int(sim_s / 60.0)
	var secs := int(fmod(sim_s, 60.0))
	var is_paused := bool(_state.get("paused", false))
	var cur_rate := 0 if is_paused else int(_state.get("rate_num", 1))
	if _clock_lbl != null:
		var rtxt := "PAUSED" if is_paused else "%dx" % cur_rate
		_clock_lbl.text = "T+%dm %02ds · %s" % [mins, secs, rtxt]
	for rv in _rate_btns:
		var rb: Button = _rate_btns[rv]
		rb.add_theme_color_override("font_color", Color("62f5a8") if int(rv) == cur_rate else Color("b8d7ee"))

	var abs_sum: Dictionary = _state.get("absence_summary", {})
	var ap_dict: Dictionary = _state.get("active_plan", {}) if _state.get("active_plan") is Dictionary else {}
	var ap_prog: Dictionary = ap_dict.get("progress", {}) if ap_dict.get("progress") is Dictionary else {}
	var plan_status := str(abs_sum.get("plan_status", ap_dict.get("status", "IDLE"))).to_upper()
	var plan_phase := str(abs_sum.get("plan_phase", ap_prog.get("phase", "IDLE"))).to_upper()
	if not abs_sum.is_empty():
		_absence_title.text = "RETURN-AFTER-ABSENCE · %s · %s" % [plan_status, plan_phase]
		var eta_txt := ""
		if abs_sum.get("eta_s") != null:
			eta_txt = " · ETA %.0f min" % (float(abs_sum.get("eta_s", 0.0)) / 60.0)
		var rec_note := " · Outage recovery awaiting Host Admin commit" if (rec_needed and not is_admin) else ""
		_absence_body.text = "Elapsed %.0fs · Impulse %.0f N·s · Fuel used %.1f kg · Remaining %.1f kg · Temp %.0f K%s · %s%s" % [
			float(abs_sum.get("elapsed_s", 0.0)),
			float(abs_sum.get("delivered_impulse_n_s", 0.0)),
			float(abs_sum.get("consumed_propellant_kg", 0.0)),
			float(abs_sum.get("main_fuel_kg", 0.0)),
			float(abs_sum.get("temp_k", 300.0)),
			eta_txt,
			("DOCKED @ " + str(abs_sum.get("docked_station_id", ""))) if abs_sum.get("docked_station_id") else ("MODE: " + str(abs_sum.get("fidelity", "ACTIVE"))),
			rec_note,
		]
		var evs: Array = abs_sum.get("events_since", [])
		if not evs.is_empty():
			var lines: Array[String] = []
			var start_i := maxi(0, evs.size() - 3)
			for k in range(evs.size() - 1, start_i - 1, -1):
				var ev: Dictionary = evs[k]
				lines.push_back("[T+%.0fs] %s" % [float(str(ev.get("epoch_ns", "0"))) / 1e9, str(ev.get("kind", ""))])
			_events_lbl.text = "VOYAGE LOG: " + "  |  ".join(lines)
	elif str(_state.get("principal_role", "")) == "ADMIN" and not bool(_state.get("ship_visible", true)):
		_absence_title.text = "HOST ADMIN CONSOLE · CERES PERSISTENT SECTOR"
		_absence_body.text = "Fog-of-War hides crew ships from Admin accounts. Shared clock & outage recovery controls are live; switch to CAPTAIN or CREW in Main Menu to fly hesper_01."

	if _phase_lbl != null and _phase_bar != null:
		_phase_lbl.text = "VOYAGE PHASE: %s (%s)" % [plan_phase, plan_status]
		_phase_bar.value = _phase_progress_pct(plan_phase, plan_status)

	var r_arr: Array = _state.get("position_m", [LOW_R_M, 0.0, 0.0])
	var v_arr: Array = _state.get("velocity_mps", [0.0, 0.0, 0.0])
	var r_m := Vector3(float(r_arr[0]), float(r_arr[1]), float(r_arr[2])).length()
	var r_km := r_m / 1000.0
	var alt_km := maxf(0.0, (r_m - CERES_R_M) / 1000.0)
	var v_mps := Vector3(float(v_arr[0]), float(v_arr[1]), float(v_arr[2])).length()
	var period_min := (TAU * sqrt(pow(maxf(r_m, CERES_R_M), 3.0) / CERES_GM)) / 60.0
	_status_lbl.text = "FRAME: %s · MODE: %s · R %.1f km (ALT %.1f km · T %.0fm) · V %.1f m/s · FUEL: %.1f kg · RCS: %.1f kg · TEMP: %.0f K" % [
		str(_state.get("frame_id", "BCI:ceres")),
		str(_state.get("fidelity", "ACTIVE")),
		r_km,
		alt_km,
		period_min,
		v_mps,
		float(_state.get("main_fuel_kg", 0.0)),
		float(_state.get("rcs_fuel_kg", 0.0)),
		float(_state.get("temp_k", 300.0)),
	]
	var dock_st := str(_state.get("docked_station_id", ""))
	if not dock_st.is_empty() and dock_st != _last_auto_dock_id:
		_last_auto_dock_id = dock_st
		if dock_st == "ceres_low_depot":
			_set_destination("ceres_high_depot")
		elif dock_st == "ceres_high_depot":
			_set_destination("ceres_low_depot")
	elif dock_st.is_empty():
		_last_auto_dock_id = ""

	if dock_st.is_empty():
		_dock_lbl.text = "IN ORBIT · Dock at Ceres Low or High Depot for refuel/repair"
	else:
		var stk: Dictionary = _state.get("station_stock", {})
		if not stk.is_empty():
			_dock_lbl.text = "DOCKED @ %s · Depot Stock: Fuel %.0f kg · RCS %.0f kg · Parts %.0f" % [
				dock_st.to_upper(),
				float(stk.get("main_fuel_kg", 0.0)),
				float(stk.get("rcs_fuel_kg", 0.0)),
				float(stk.get("repair_units", 0.0)),
			]
		else:
			_dock_lbl.text = "DOCKED AT %s · Finite depot stock ready" % dock_st.to_upper()
	_refuel_btn.disabled = dock_st.is_empty()
	_rcs_btn.disabled = dock_st.is_empty()
	_repair_btn.disabled = dock_st.is_empty()

	var so: Dictionary = _state.get("standing_orders", {})
	if _offline_auto_btn != null:
		var dock_ok := bool(so.get("auto_dock_authorized", true))
		_offline_auto_btn.text = "AUTO-DOCK: %s" % ("ON" if dock_ok else "OFF")
		_offline_auto_btn.add_theme_color_override("font_color", Color("62f5a8") if dock_ok else Color("ffb84d"))
	if _reserve_btn != null:
		_reserve_btn.text = "FUEL RESERVE: %.0f kg" % float(so.get("min_fuel_reserve_kg", 30.0))
	if _helm_seat_btn != null:
		var seats: Dictionary = _state.get("seat_owners", {})
		var helm_o := str(seats.get("helm", "") if seats.get("helm") != null else "")
		var mine := _owns_helm_seat(helm_o)
		if mine:
			_helm_seat_btn.text = "RELEASE HELM (%s)" % helm_o.split(":")[0]
			_helm_seat_btn.add_theme_color_override("font_color", Color("ffb84d"))
		elif not helm_o.is_empty():
			_helm_seat_btn.text = "TAKEOVER HELM (%s)" % helm_o.split(":")[0]
			_helm_seat_btn.add_theme_color_override("font_color", Color("ff8066"))
		else:
			_helm_seat_btn.text = "CLAIM HELM"
			_helm_seat_btn.add_theme_color_override("font_color", Color("8de4dd"))

	var has_active := not ap_dict.is_empty() and not (plan_status in ["IDLE", "COMPLETED", "ABORTED"])
	var is_holding := plan_status == "HOLDING" or plan_status == "PAUSED"
	if _hold_btn != null:
		_hold_btn.disabled = not has_active or is_holding
	if _resume_btn != null:
		_resume_btn.disabled = not has_active or not is_holding
	if _take_helm_btn != null:
		_take_helm_btn.disabled = not has_active
	if _abort_btn != null:
		_abort_btn.disabled = not has_active

	# Diff candidate selection buttons by plan_id instead of freeing/recreating every poll
	var next_ids: Array[String] = []
	for c in _candidates:
		next_ids.push_back(str((c as Dictionary).get("plan_id", "")))
	var btn_sz := int(round(12.0 * ui_font_scale))
	if next_ids != _cand_plan_ids:
		for child in _cand_box.get_children():
			child.queue_free()
		_cand_btns.clear()
		_cand_plan_ids = next_ids
		for i in range(_candidates.size()):
			var c: Dictionary = _candidates[i]
			var idx := i
			var b := Button.new()
			b.alignment = HORIZONTAL_ALIGNMENT_LEFT
			b.add_theme_font_size_override("font_size", btn_sz)
			b.text = "%s%s · %.0f min · Δv %.1f m/s · Fuel %.1f kg" % [
				("▸ " if idx == _selected_idx else "  "),
				str(c.get("profile_name", "PROFILE")),
				float(c.get("tof_s", 0.0)) / 60.0,
				float(c.get("total_dv_mps", 0.0)),
				float(c.get("estimated_propellant_kg", 0.0)),
			]
			b.pressed.connect(func() -> void:
				_selected_idx = idx
				candidate_selected.emit(str(c.get("plan_id", "")))
				_refresh_candidate_highlights()
			)
			_cand_box.add_child(b)
			_cand_btns.push_back(b)
	else:
		for i in range(mini(_candidates.size(), _cand_btns.size())):
			var c: Dictionary = _candidates[i]
			_cand_btns[i].text = "%s%s · %.0f min · Δv %.1f m/s · Fuel %.1f kg" % [
				("▸ " if i == _selected_idx else "  "),
				str(c.get("profile_name", "PROFILE")),
				float(c.get("tof_s", 0.0)) / 60.0,
				float(c.get("total_dv_mps", 0.0)),
				float(c.get("estimated_propellant_kg", 0.0)),
			]
	_approve_btn.disabled = _candidates.is_empty()
	_refresh_candidate_highlights()
	if _map_canvas != null:
		_map_canvas.queue_redraw()


func _refresh_candidate_highlights() -> void:
	for i in range(_cand_btns.size()):
		var b := _cand_btns[i]
		var txt := b.text.trim_prefix("▸ ").trim_prefix("  ")
		b.text = ("▸ " if i == _selected_idx else "  ") + txt
		b.add_theme_color_override("font_color", Color("62f5a8") if i == _selected_idx else Color("d8e2f0"))
