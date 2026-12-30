extends PanelContainer
## Sprint 85: Full-Screen CIC Command Seat.
## Full-viewport 3D tactical command screen built around four bridge questions in order:
##   1. Where am I? (Top Command Ribbon + real 1:1 PBR own-ship reference)
##   2. What do we know is out there? (Contacts / Flares / Last-Known rail + 3D space)
##   3. What just changed? (Prioritised Event History + Track-change explanations)
##   4. What can I do about it? (Role-gated authorised controls + embedded Tactical lesson card)

const CicScene3D = preload("res://cic_tactical_scene_3d.gd")
const CicLessonSpotlight = preload("res://cic_lesson_spotlight.gd")
const OrbitalTransferPanel = preload("res://orbital_transfer_panel.gd")
const ExpanseTheme = preload("res://theme/expanse_theme.gd")
const ExpanseTokens = preload("res://theme/expanse_tokens.gd")
const ReadoutLabels = preload("res://readout_labels.gd")

signal target_selected(target_id: String)
signal course_coord_picked(sim_pos: Vector3, add_waypoint: bool)
signal cic_pin_requested(payload: Dictionary)
signal ops_action_requested(action: String, params: Dictionary)
signal tactical_action_requested(action: String, serial: int)
signal seat_claim_requested(seat: String)
signal alert_ack_requested
signal bridge_view_requested
signal orbital_mode_changed(enabled: bool)
signal closed

var holotable: Control  # CicTacticalScene3D instance (compatible property name)
var palette_mode := "DEFAULT"
var ui_font_scale := 1.0

# Top ribbon widgets
var _exit_btn: Button
var _title_lbl: Label
var _role_pill: Label
var _own_status_lbl: Label
var _focus_pill: Label
var _recenter_btn: Button
var _contacts_toggle_btn: Button
var _bridge_btn: Button
var _orbital_toggle_btn: Button
var _orb_split_btn: Button
var _orb_planner_btn: Button
var _orb_market_btn: Button
var _help_btn: Button
var _tactical_body: HBoxContainer
var orbital_panel: PanelContainer
var _orbital_view_active := false
var _pending_orbital_snapshot: Variant = null
var _persistent_mode := false
var _bar_btns: Array[Button] = []
var _bar_lbls: Array[Label] = []

# Left rail: Contacts / Flares / Last-Known + embedded Tactical Lesson card
var _left_panel: PanelContainer
var _lesson_box: PanelContainer
var _lesson_hdr: Label
var _lesson_body: Label
var _lesson_guidance: Label
var _lesson_claim_btn: Button
var _lesson_btns_box: VBoxContainer
var _lesson_option_btns: Dictionary = {}
var _lesson_last_sig := ""
var _contacts_hdr: Label
var _contacts_box: VBoxContainer
var _contacts_empty_lbl: Label
var _contacts_last_sig := ""

# Center 3D canvas + floating overlays
var _center_host: Control
var _focus_banner: PanelContainer
var _focus_banner_lbl: Label
var _help_card: PanelContainer
var _help_lbl: Label
var _quick_ping_menu: PanelContainer
var _quick_ping_hdr: Label
var _quick_ping_btns: Dictionary = {}
var _quick_ping_pick: Dictionary = {}
var _bottom_strip: PanelContainer
var _bottom_vbox: VBoxContainer
var _bottom_row1: HBoxContainer
var _bottom_row2: HBoxContainer
var _bottom_layers_box: HBoxContainer
var _bottom_sep_layers: Label
var _bottom_scale_box: HBoxContainer
var _frame_btns: Dictionary = {}
var _view_btns: Dictionary = {}
var _layer_btns: Dictionary = {}
var _scale_bar_ctrl: Control
var _scale_bar_lbl: Label
var _scale_bar_px := 90.0

# Right rail: Stable Contact / Flare Inspector + Role-Gated Actions + Event History
var _insp_panel: PanelContainer
var _insp_scroll: ScrollContainer
var _spotlight: Control
var _tgt_hdr: Label
var _state_lbl: Label
var _change_lbl: Label
var _kv_keys: Array[Label] = []
var _kv_labels: Dictionary = {}
var _focus_sel_btn: Button
var _pin_btn: Button
var _clr_pin_btn: Button

var _actions_box: PanelContainer
var _actions_hdr: Label
var _actions_note: Label
var _actions_grid: GridContainer
var _act_btns: Dictionary = {}
var _sub_btns: Dictionary = {}
var _deck_hdrs: Array[Label] = []
var _tgt_subs_lbl: Label
var _bore_status_lbl: Label
var _salvo_size := 2

var _alert_box: PanelContainer
var _alert_hdr: Label
var _alert_lbl: Label
var _alert_ack_btn: Button
var _history_box: VBoxContainer
var _history_last_sig := ""
var _alert_box_sig := ""
var _last_type_sig := ""
var _last_state_sig := ""

# State caches
var _last_snapshot: Dictionary = {}
var _selected_target_id := ""
var _selected_flare_id := ""
var _selected_point_valid := false
var _selected_point_sim := Vector3.ZERO
var _telemetry_stale := false
var _disconnected := false
var _left_rail_open := true
var _pending_tactical_seq := 0
var _pending_tactical_rev := -1
var _last_tactical_serial := -1
var _scale_lbl: Label  # Compatibility alias pointing at _scale_bar_lbl


class _ScaleRuler extends Control:
	var bar_px := 90.0
	var bar_color := Color("7bdff2")

	func _draw() -> void:
		var w := clampf(bar_px, 36.0, maxf(36.0, size.x - 4.0))
		var y := size.y * 0.5 + 2.0
		var x0 := (size.x - w) * 0.5
		var x1 := x0 + w
		draw_line(Vector2(x0, y), Vector2(x1, y), bar_color, 2.0, true)
		draw_line(Vector2(x0, y - 5.0), Vector2(x0, y + 3.0), bar_color, 1.8, true)
		draw_line(Vector2(x1, y - 5.0), Vector2(x1, y + 3.0), bar_color, 1.8, true)
		draw_line(Vector2((x0 + x1) * 0.5, y - 3.0), Vector2((x0 + x1) * 0.5, y + 2.0), Color(bar_color.r, bar_color.g, bar_color.b, 0.55), 1.2, true)


func _ready() -> void:
	visible = false
	focus_mode = Control.FOCUS_NONE
	theme = ExpanseTheme.build_theme(palette_mode, ui_font_scale)
	add_theme_stylebox_override("panel", _make_solid_style(Color(0.014, 0.022, 0.040, 0.99), Color(0.18, 0.28, 0.42, 0.65), 0, 6))

	var root_v := VBoxContainer.new()
	root_v.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	root_v.size_flags_vertical = Control.SIZE_EXPAND_FILL
	root_v.add_theme_constant_override("separation", 6)
	add_child(root_v)

	# 1. TOP COMMAND RIBBON ("Where am I?" + Obvious Entry/Exit + Role Authority + Focus/Recenter)
	var top_bar := PanelContainer.new()
	top_bar.add_theme_stylebox_override("panel", _make_solid_style(Color(0.024, 0.038, 0.068, 0.96), Color(0.24, 0.40, 0.58, 0.72), 1, 8))
	root_v.add_child(top_bar)

	var top := HBoxContainer.new()
	top.add_theme_constant_override("separation", 8)
	top_bar.add_child(top)

	_exit_btn = _pill_btn("← COCKPIT [\\]")
	_exit_btn.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_amber"))
	_exit_btn.tooltip_text = "Return to cockpit view without changing seats or ship controls [\\ or Esc]"
	_exit_btn.pressed.connect(func() -> void:
		_close_quick_ping_menu()
		visible = false
		if holotable != null and holotable.has_method("clear_held_keys"):
			holotable.clear_held_keys()
		closed.emit()
	)
	top.add_child(_exit_btn)

	_title_lbl = Label.new()
	_title_lbl.text = "CIC"
	_title_lbl.add_theme_font_override("font", ExpanseTheme.display_bold())
	_title_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "ink"))
	top.add_child(_title_lbl)

	_role_pill = Label.new()
	_role_pill.text = "OBSERVER · VIEW ONLY"
	_role_pill.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_role_pill.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_teal"))
	top.add_child(_role_pill)

	_own_status_lbl = Label.new()
	_own_status_lbl.text = "HDG 000° · SPD 0 m/s · SEN PASSIVE"
	_own_status_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_own_status_lbl.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	_own_status_lbl.clip_text = true
	_own_status_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_own_status_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "ink"))
	top.add_child(_own_status_lbl)

	_focus_pill = Label.new()
	_focus_pill.text = "FOCUS: OWN SHIP"
	_focus_pill.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_focus_pill.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_cyan"))
	top.add_child(_focus_pill)

	_recenter_btn = _pill_btn("RECENTER [R]")
	_recenter_btn.tooltip_text = "Recenter camera smoothly onto own ship [R]"
	_recenter_btn.pressed.connect(func() -> void:
		if holotable != null and holotable.has_method("recenter_own_ship"):
			holotable.recenter_own_ship(false)
	)
	top.add_child(_recenter_btn)

	_contacts_toggle_btn = _pill_btn("CONTACTS")
	_contacts_toggle_btn.tooltip_text = "Show or collapse left contacts and watch rail"
	_contacts_toggle_btn.pressed.connect(func() -> void:
		_left_rail_open = not _left_rail_open
		if _left_panel != null:
			_left_panel.visible = _left_rail_open
		_sync_bar_highlights()
	)
	top.add_child(_contacts_toggle_btn)

	_bridge_btn = _pill_btn("3D BRIDGE [F1]")
	_bridge_btn.visible = false
	_bridge_btn.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_green"))
	_bridge_btn.tooltip_text = "Switch to live 3D bridge cockpit & manual helm flight [F1]"
	_bridge_btn.pressed.connect(func() -> void:
		bridge_view_requested.emit()
	)
	top.add_child(_bridge_btn)

	_orbital_toggle_btn = _pill_btn("ORBITAL VIEW")
	_orbital_toggle_btn.tooltip_text = "Switch between 3D Tactical CIC and Persistent Orbital / Sol Map"
	_orbital_toggle_btn.pressed.connect(func() -> void:
		set_orbital_view_enabled(not _orbital_view_active)
	)
	top.add_child(_orbital_toggle_btn)

	_orb_split_btn = _pill_btn("SPLIT")
	_orb_split_btn.visible = false
	_orb_split_btn.tooltip_text = "Split view: Orbital Map + Route Planner & Market"
	_orb_split_btn.pressed.connect(func() -> void:
		if orbital_panel != null and orbital_panel.has_method("set_workspace_view_mode"):
			orbital_panel.set_workspace_view_mode("SPLIT")
	)
	top.add_child(_orb_split_btn)

	_orb_planner_btn = _pill_btn("PLANNER")
	_orb_planner_btn.visible = false
	_orb_planner_btn.tooltip_text = "Full-panel Route Planner & Orbital Map"
	_orb_planner_btn.pressed.connect(func() -> void:
		if orbital_panel != null and orbital_panel.has_method("set_workspace_view_mode"):
			orbital_panel.set_workspace_view_mode("PLANNER")
	)
	top.add_child(_orb_planner_btn)

	_orb_market_btn = _pill_btn("MARKET")
	_orb_market_btn.visible = false
	_orb_market_btn.tooltip_text = "Full-panel Station Services, Freight Contracts & Spot Market"
	_orb_market_btn.pressed.connect(func() -> void:
		if orbital_panel != null and orbital_panel.has_method("set_workspace_view_mode"):
			orbital_panel.set_workspace_view_mode("MARKET")
	)
	top.add_child(_orb_market_btn)

	_help_btn = _pill_btn("? CONTROLS")
	_help_btn.tooltip_text = "Show compact CIC camera and interaction controls [H]"
	_help_btn.pressed.connect(func() -> void:
		if _help_card != null:
			_help_card.visible = not _help_card.visible
			_sync_bar_highlights()
	)
	top.add_child(_help_btn)

	# 2. MAIN THREE-COLUMN WORKSPACE (Left Contacts/Lesson | Center 3D Space | Right Inspector/Actions/History)
	var body := HBoxContainer.new()
	_tactical_body = body
	body.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	body.size_flags_vertical = Control.SIZE_EXPAND_FILL
	body.add_theme_constant_override("separation", 8)
	root_v.add_child(body)

	# PU-07: Embedded Ceres Orbital Transfer View (toggles cleanly in-place inside CIC)
	orbital_panel = OrbitalTransferPanel.new()
	orbital_panel.visible = false
	orbital_panel.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	orbital_panel.size_flags_vertical = Control.SIZE_EXPAND_FILL
	if orbital_panel.has_signal("workspace_view_changed"):
		orbital_panel.workspace_view_changed.connect(func(_m: String) -> void: _sync_bar_highlights())
	root_v.add_child(orbital_panel)
	orbital_panel.visibility_changed.connect(_apply_pending_orbital_snapshot)

	# 2A. LEFT RAIL: Contacts, Uncertain Flares, Last-Known + Embedded Tactical Lesson Card
	_left_panel = PanelContainer.new()
	_left_panel.custom_minimum_size = Vector2(256, 0)
	_left_panel.size_flags_vertical = Control.SIZE_EXPAND_FILL
	_left_panel.clip_contents = true
	_left_panel.add_theme_stylebox_override("panel", _make_solid_style(Color(0.020, 0.032, 0.058, 0.94), Color(0.20, 0.34, 0.50, 0.65), 1, 8))
	body.add_child(_left_panel)

	var left_scroll := ScrollContainer.new()
	left_scroll.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	left_scroll.size_flags_vertical = Control.SIZE_EXPAND_FILL
	left_scroll.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
	left_scroll.focus_mode = Control.FOCUS_NONE
	_left_panel.add_child(left_scroll)

	var lv := VBoxContainer.new()
	lv.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	lv.add_theme_constant_override("separation", 6)
	left_scroll.add_child(lv)

	# Embedded Tactical Lesson / Watch Card (visible only in Tactical operations)
	_lesson_box = PanelContainer.new()
	_lesson_box.visible = false
	_lesson_box.add_theme_stylebox_override("panel", _make_solid_style(Color(0.032, 0.056, 0.096, 0.97), Color(0.30, 0.72, 0.88, 0.85), 1, 8))
	lv.add_child(_lesson_box)
	var lsv := VBoxContainer.new()
	lsv.add_theme_constant_override("separation", 4)
	_lesson_box.add_child(lsv)
	_lesson_hdr = Label.new()
	_lesson_hdr.text = "TACTICAL WATCH"
	_lesson_hdr.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_lesson_hdr.add_theme_font_override("font", ExpanseTheme.display_bold())
	_lesson_hdr.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_cyan"))
	lsv.add_child(_lesson_hdr)
	_lesson_body = Label.new()
	_lesson_body.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_lesson_body.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "ink"))
	lsv.add_child(_lesson_body)
	_lesson_guidance = Label.new()
	_lesson_guidance.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_lesson_guidance.add_theme_font_override("font", ExpanseTheme.mono_font())
	_lesson_guidance.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_amber"))
	lsv.add_child(_lesson_guidance)
	_lesson_claim_btn = Button.new()
	_lesson_claim_btn.text = "Claim Tactical Watch"
	_lesson_claim_btn.visible = false
	_lesson_claim_btn.pressed.connect(func() -> void: seat_claim_requested.emit("tactical"))
	lsv.add_child(_lesson_claim_btn)
	_lesson_btns_box = VBoxContainer.new()
	_lesson_btns_box.add_theme_constant_override("separation", 4)
	lsv.add_child(_lesson_btns_box)

	_contacts_hdr = Label.new()
	_contacts_hdr.text = "SENSOR PICTURE"
	_contacts_hdr.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_contacts_hdr.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_teal"))
	lv.add_child(_contacts_hdr)

	_contacts_empty_lbl = Label.new()
	_contacts_empty_lbl.text = "Observed space clear — no returns inside active sensor envelope."
	_contacts_empty_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_contacts_empty_lbl.visible = false
	_contacts_empty_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "muted"))
	lv.add_child(_contacts_empty_lbl)

	_contacts_box = VBoxContainer.new()
	_contacts_box.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_contacts_box.add_theme_constant_override("separation", 4)
	lv.add_child(_contacts_box)

	# 2B. CENTER 3D TACTICAL SPACE + FLOATING LAYER BAR & CONTEXTUAL HELP
	_center_host = Control.new()
	_center_host.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_center_host.size_flags_vertical = Control.SIZE_EXPAND_FILL
	_center_host.clip_contents = true
	body.add_child(_center_host)

	holotable = CicScene3D.new()
	holotable.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	holotable.target_picked.connect(func(tid: String) -> void:
		_close_quick_ping_menu()
		_selected_target_id = tid
		_selected_flare_id = ""
		_selected_point_valid = false
		target_selected.emit(tid)
		_refresh_inspector()
		_refresh_actions()
	)
	holotable.flare_picked.connect(func(fid: String) -> void:
		_close_quick_ping_menu()
		_selected_flare_id = fid
		_selected_point_valid = false
		_refresh_inspector()
		_refresh_actions()
	)
	holotable.point_picked.connect(func(sim_p: Vector3) -> void:
		_close_quick_ping_menu()
		_selected_point_valid = true
		_selected_point_sim = sim_p
		_selected_flare_id = ""
		_refresh_inspector()
		_refresh_actions()
	)
	holotable.quick_ping_requested.connect(_open_quick_ping_menu)
	holotable.focus_changed.connect(_on_focus_changed)
	holotable.view_changed.connect(func(_v: String) -> void:
		_close_quick_ping_menu()
		_sync_bar_highlights()
	)
	holotable.frame_changed.connect(func(_f: String) -> void: _sync_bar_highlights())
	holotable.scale_bar_changed.connect(func(meters: float, px_w: float) -> void:
		_scale_bar_px = px_w
		if _scale_bar_ctrl != null:
			_scale_bar_ctrl.bar_px = px_w
			_scale_bar_ctrl.queue_redraw()
		if _scale_bar_lbl != null:
			_scale_bar_lbl.text = "%.1f km" % (meters / 1000.0) if meters >= 1000.0 else "%.0f m" % meters
	)
	_center_host.add_child(holotable)

	# Focus-status / Track-lost banner (top-center inside 3D viewport — only shown when relevant)
	_focus_banner = PanelContainer.new()
	_focus_banner.visible = false
	_focus_banner.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_focus_banner.set_anchors_preset(Control.PRESET_TOP_WIDE)
	_focus_banner.offset_left = 40.0
	_focus_banner.offset_right = -40.0
	_focus_banner.offset_top = 10.0
	_focus_banner.add_theme_stylebox_override("panel", _make_solid_style(Color(0.08, 0.04, 0.02, 0.94), Color(0.95, 0.68, 0.30, 0.85), 1, 6))
	_focus_banner_lbl = Label.new()
	_focus_banner_lbl.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	_focus_banner_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_focus_banner_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_focus_banner_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_amber"))
	_focus_banner.add_child(_focus_banner_lbl)
	_center_host.add_child(_focus_banner)

	# Compact Contextual Controls Help Card (top-right inside 3D viewport, toggleable via ? CONTROLS / H)
	_help_card = PanelContainer.new()
	_help_card.visible = false
	_help_card.set_anchors_preset(Control.PRESET_TOP_RIGHT)
	_help_card.offset_left = -320.0
	_help_card.offset_right = -12.0
	_help_card.offset_top = 12.0
	_help_card.add_theme_stylebox_override("panel", _make_solid_style(Color(0.018, 0.030, 0.056, 0.96), Color(0.32, 0.72, 0.88, 0.82), 1, 10))
	_help_lbl = Label.new()
	_help_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_help_lbl.add_theme_font_override("font", ExpanseTheme.mono_font())
	_help_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "ink"))
	_help_lbl.text = (
		"CIC CAMERA & INTERACTION\n"
		+ "• Left-drag: Orbit around pivot\n"
		+ "• Right / Middle-drag: Pan in space\n"
		+ "• Shift + Right-drag: Raise / lower altitude\n"
		+ "• Wheel / + -: Smooth zoom\n"
		+ "• Click: Inspect contact, flare, or point\n"
		+ "• Right-click tap / P: Quick-ping menu (Threat / Waypoint / Focus)\n"
		+ "• Double-click / F: Focus camera on selection\n"
		+ "• R / Home: Recenter on own ship\n"
		+ "• 1 / 2 / 3: Iso / Top / Side view snaps\n"
		+ "• WASD / Arrows: Pan · Q/E: Turn camera\n"
		+ "• \\ or Esc: Return to cockpit (no ship cut)"
	)
	_help_card.add_child(_help_lbl)
	_center_host.add_child(_help_card)

	# Sprint 86: Floating 3D Quick-Ping Menu (Right-click tap or [P])
	_quick_ping_menu = PanelContainer.new()
	_quick_ping_menu.visible = false
	_quick_ping_menu.custom_minimum_size = Vector2(210.0, 0.0)
	_quick_ping_menu.add_theme_stylebox_override("panel", _make_solid_style(Color(0.018, 0.032, 0.062, 0.97), Color(0.36, 0.78, 0.94, 0.88), 1, 8))
	var qpv := VBoxContainer.new()
	qpv.add_theme_constant_override("separation", 4)
	_quick_ping_menu.add_child(qpv)
	_quick_ping_hdr = Label.new()
	_quick_ping_hdr.text = "QUICK PING"
	_quick_ping_hdr.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_quick_ping_hdr.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_cyan"))
	qpv.add_child(_quick_ping_hdr)
	for qp_def in [
		["probe", "PROBE HERE", "accent_green"],
		["threat", "PING THREAT", "accent_amber"],
		["waypoint", "MARK WAYPOINT", "accent_cyan"],
		["brake", "RALLY / BRAKE PT", "accent_teal"],
		["focus", "FOCUS CAMERA", "ink"],
		["cancel", "CANCEL", "muted"],
	]:
		var qb := Button.new()
		qb.text = str(qp_def[1])
		qb.focus_mode = Control.FOCUS_NONE
		qb.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		qb.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, str(qp_def[2])))
		var qk := str(qp_def[0])
		qb.pressed.connect(func() -> void: _on_quick_ping_action(qk))
		qpv.add_child(qb)
		_quick_ping_btns[qk] = qb
	_center_host.add_child(_quick_ping_menu)

	# Bottom Floating Control Strip (Responsive: 1 sleek row on >=1520px, 2 zero-clip rows on 1280x760)
	_bottom_strip = PanelContainer.new()
	_bottom_strip.set_anchors_preset(Control.PRESET_BOTTOM_WIDE)
	_bottom_strip.offset_left = 10.0
	_bottom_strip.offset_right = -10.0
	_bottom_strip.offset_top = -44.0
	_bottom_strip.offset_bottom = -8.0
	_bottom_strip.add_theme_stylebox_override("panel", _make_solid_style(Color(0.018, 0.030, 0.056, 0.94), Color(0.22, 0.36, 0.54, 0.72), 1, 6))
	_center_host.add_child(_bottom_strip)

	_bottom_vbox = VBoxContainer.new()
	_bottom_vbox.add_theme_constant_override("separation", 4)
	_bottom_strip.add_child(_bottom_vbox)

	_bottom_row1 = HBoxContainer.new()
	_bottom_row1.add_theme_constant_override("separation", 5)
	_bottom_vbox.add_child(_bottom_row1)

	_bottom_row2 = HBoxContainer.new()
	_bottom_row2.add_theme_constant_override("separation", 5)
	_bottom_row2.visible = false
	_bottom_vbox.add_child(_bottom_row2)

	for fn in ["SHIP-REL", "TGT-REL", "INERTIAL"]:
		var fb := _pill_btn(fn)
		var f_val: String = fn
		fb.tooltip_text = "Reference frame: %s" % fn
		fb.pressed.connect(func() -> void:
			if holotable != null:
				holotable.set_reference_frame(f_val)
				_sync_bar_highlights()
		)
		_bottom_row1.add_child(fb)
		_frame_btns[fn] = fb

	_bottom_row1.add_child(_sep_lbl("|"))
	for pair_v in [["ISO", "ISO [1]"], ["TOP", "TOP [2]"], ["SIDE", "SIDE [3]"]]:
		var vn := str(pair_v[0])
		var vb := _pill_btn(vn)
		vb.tooltip_text = "Snap camera orientation: %s" % str(pair_v[1])
		vb.pressed.connect(func() -> void:
			if holotable != null:
				holotable.set_view_mode(vn, false)
				_sync_bar_highlights()
		)
		_bottom_row1.add_child(vb)
		_view_btns[vn] = vb

	_bottom_sep_layers = _sep_lbl("|")
	_bottom_row1.add_child(_bottom_sep_layers)

	_bottom_layers_box = HBoxContainer.new()
	_bottom_layers_box.add_theme_constant_override("separation", 4)
	_bottom_row1.add_child(_bottom_layers_box)
	for pair_l in [
		["PLANE", "plane", "Toggle reference grid plane"],
		["STEMS", "stems", "Toggle vertical altitude stems"],
		["TRAILS", "vectors", "Toggle velocity vectors and wake trails"],
		["RANGES", "sensors", "Toggle sensor coverage and occlusion overlays"],
		["CPA", "cpa", "Toggle braking and closest-approach guides"],
		["PINS", "pins", "Toggle shared crew CIC pins"],
	]:
		var lb := _pill_btn(str(pair_l[0]))
		var lkey := str(pair_l[1])
		lb.tooltip_text = str(pair_l[2])
		lb.pressed.connect(func() -> void:
			if holotable != null:
				var cur := _layer_enabled(lkey)
				holotable.set_layer(lkey, not cur)
				_sync_bar_highlights()
		)
		_bottom_layers_box.add_child(lb)
		_layer_btns[lkey] = lb

	var b_sp := Control.new()
	b_sp.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_bottom_row1.add_child(b_sp)

	_bottom_scale_box = HBoxContainer.new()
	_bottom_scale_box.add_theme_constant_override("separation", 5)
	_bottom_row1.add_child(_bottom_scale_box)
	_scale_bar_ctrl = _ScaleRuler.new()
	_scale_bar_ctrl.custom_minimum_size = Vector2(68, 18)
	_bottom_scale_box.add_child(_scale_bar_ctrl)
	_scale_bar_lbl = Label.new()
	_scale_bar_lbl.text = "1.0 km"
	_scale_bar_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_scale_bar_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_cyan"))
	_bottom_scale_box.add_child(_scale_bar_lbl)
	_scale_lbl = _scale_bar_lbl

	# 2C. RIGHT RAIL: Stable Observation Inspector + Authorised Station Controls + Event History
	_insp_panel = PanelContainer.new()
	_insp_panel.custom_minimum_size = Vector2(292, 0)
	_insp_panel.size_flags_vertical = Control.SIZE_EXPAND_FILL
	_insp_panel.clip_contents = true
	_insp_panel.add_theme_stylebox_override("panel", _make_solid_style(Color(0.020, 0.032, 0.058, 0.95), Color(0.20, 0.34, 0.50, 0.65), 1, 8))
	body.add_child(_insp_panel)

	_insp_scroll = ScrollContainer.new()
	_insp_scroll.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_insp_scroll.size_flags_vertical = Control.SIZE_EXPAND_FILL
	_insp_scroll.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
	_insp_scroll.focus_mode = Control.FOCUS_NONE
	_insp_panel.add_child(_insp_scroll)

	var iv := VBoxContainer.new()
	iv.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	iv.add_theme_constant_override("separation", 6)
	_insp_scroll.add_child(iv)

	_tgt_hdr = Label.new()
	_tgt_hdr.text = "▶ NO CONTACT SELECTED"
	_tgt_hdr.clip_text = true
	_tgt_hdr.add_theme_font_override("font", ExpanseTheme.display_bold())
	_tgt_hdr.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_amber"))
	iv.add_child(_tgt_hdr)

	_state_lbl = Label.new()
	_state_lbl.text = "○ OBSERVATION READY"
	_state_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_state_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_state_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "muted"))
	iv.add_child(_state_lbl)

	_change_lbl = Label.new()
	_change_lbl.text = ""
	_change_lbl.visible = false
	_change_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_change_lbl.add_theme_font_override("font", ExpanseTheme.mono_font())
	_change_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_cyan"))
	iv.add_child(_change_lbl)

	for row in [
		["Range", "rng"], ["Closing", "cls"], ["Closest pass", "cpa"],
		["Rel altitude", "alt"], ["Bearing / Elev", "brg"],
		["Confidence / Age", "conf"], ["Stop distance", "stop"], ["Brake margin", "mrg"], ["Shared pins", "pins"],
	]:
		var hb := HBoxContainer.new()
		hb.add_theme_constant_override("separation", 6)
		iv.add_child(hb)
		var k_lbl := Label.new()
		k_lbl.text = str(row[0])
		k_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		k_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "muted"))
		hb.add_child(k_lbl)
		_kv_keys.push_back(k_lbl)
		var v_lbl := Label.new()
		v_lbl.text = "—"
		v_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
		v_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "ink"))
		hb.add_child(v_lbl)
		_kv_labels[str(row[1])] = v_lbl

	# Inspection camera / pin strip
	var insp_btns := HBoxContainer.new()
	insp_btns.add_theme_constant_override("separation", 4)
	iv.add_child(insp_btns)
	_focus_sel_btn = _pill_btn("FOCUS [F]")
	_focus_sel_btn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_focus_sel_btn.pressed.connect(func() -> void:
		if holotable != null:
			holotable.focus_selected(false)
	)
	insp_btns.add_child(_focus_sel_btn)
	_pin_btn = _pill_btn("PIN")
	_pin_btn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_pin_btn.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_amber"))
	_pin_btn.pressed.connect(func() -> void: emit_pin_for_current_target())
	insp_btns.add_child(_pin_btn)
	_clr_pin_btn = _pill_btn("CLR PINS")
	_clr_pin_btn.pressed.connect(func() -> void: cic_pin_requested.emit({"action": "clear"}))
	insp_btns.add_child(_clr_pin_btn)

	# Role-Gated Station Controls Box ("What can I do about it?")
	_actions_box = PanelContainer.new()
	_actions_box.add_theme_stylebox_override("panel", _make_solid_style(Color(0.025, 0.042, 0.074, 0.96), Color(0.22, 0.36, 0.54, 0.72), 1, 8))
	iv.add_child(_actions_box)
	var av_act := VBoxContainer.new()
	av_act.add_theme_constant_override("separation", 5)
	_actions_box.add_child(av_act)
	_actions_hdr = Label.new()
	_actions_hdr.text = "STATION CONTROLS"
	_actions_hdr.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_actions_hdr.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_teal"))
	av_act.add_child(_actions_hdr)
	_actions_note = Label.new()
	_actions_note.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_actions_note.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "muted"))
	av_act.add_child(_actions_note)

	# Sprint 88: 4-Group Tactical Deck (Sensors & Recon | Fire Control & Subsystem Aim | Offensive Weapons | Point Defence)
	_add_deck_section_hdr(av_act, "1 · SENSORS & RECON")
	_actions_grid = _make_deck_grid(av_act, 2)
	for act_def in [
		["ping", "LIDAR Ping", "Pulse active LIDAR sweep to resolve cold/coarse tracks (1.0 MJ)"],
		["sensor_mode", "Sensors: Passive", "Toggle Passive IR vs Active Radar"],
		["probe", "Launch Probe", "Launch ballistic Recon Probe (3.5 km remote sensor bubble) toward selected flare, contact, or point"],
		["pulse_probe", "Pulse Probe", "Fire one-shot 5.5 km active pulse on your newest active Recon Probe"],
		["jammer", "Jammer: Off", "Toggle EM/IR defensive jammer (1.2 MW; raises IR signature)"],
	]:
		_add_deck_btn(_actions_grid, str(act_def[0]), str(act_def[1]), str(act_def[2]))

	_add_deck_section_hdr(av_act, "2 · FIRE CONTROL & SUBSYSTEM AIM")
	var fc_grid := _make_deck_grid(av_act, 1)
	_add_deck_btn(fc_grid, "lock", "Designate Lock", "Build solid fire-control lock on selected confirmed contact")
	var sub_row := HBoxContainer.new()
	sub_row.add_theme_constant_override("separation", 3)
	av_act.add_child(sub_row)
	for sdef in [
		["auto", "AUTO", "General hull aim (default)"],
		["drive_a", "DRV", "Aim at enemy Drive to cripple thrust (+35% precision bonus)"],
		["reactor", "RCT", "Aim at enemy Reactor for decisive mission kill (+35% precision bonus)"],
		["sensors", "SEN", "Aim at enemy Sensors to blind fire control (+35% precision bonus)"],
		["pd_turret", "PDC", "Aim at enemy PDC Turret to open missile corridors (+35% precision bonus)"],
	]:
		var sb := Button.new()
		sb.text = str(sdef[1])
		sb.tooltip_text = str(sdef[2])
		sb.focus_mode = Control.FOCUS_NONE
		sb.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		var sk := str(sdef[0])
		sb.pressed.connect(func() -> void: _trigger_station_action("sub_" + sk))
		sub_row.add_child(sb)
		_sub_btns[sk] = sb
		_act_btns["sub_" + sk] = sb
	_tgt_subs_lbl = Label.new()
	_tgt_subs_lbl.visible = false
	_tgt_subs_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_tgt_subs_lbl.add_theme_font_override("font", ExpanseTheme.mono_font())
	_tgt_subs_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_cyan"))
	av_act.add_child(_tgt_subs_lbl)

	_add_deck_section_hdr(av_act, "3 · OFFENSIVE WEAPONS")
	var wep_grid := _make_deck_grid(av_act, 2)
	for wdef in [
		["salvo_cnt", "Salvo: 2×", "Cycle missile/torpedo ripple salvo size (1× / 2× / 4×)"],
		["salvo", "Missiles (0)", "Launch ripple missile salvo at fire-control locked target"],
		["torp", "Torpedo (0)", "Launch heavy guided torpedo (or rocket pod) at selected confirmed target"],
		["rail_fire", "Fire Rail (0)", "Fire fixed spinal railgun along ship nose (<=2.6° boresight)"],
	]:
		_add_deck_btn(wep_grid, str(wdef[0]), str(wdef[1]), str(wdef[2]))
	_bore_status_lbl = Label.new()
	_bore_status_lbl.text = "RAIL BORESIGHT: STANDING BY"
	_bore_status_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_bore_status_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_bore_status_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "muted"))
	av_act.add_child(_bore_status_lbl)
	var rail_row := _make_deck_grid(av_act, 1)
	_add_deck_btn(rail_row, "rail_align", "Align & Fire Rail (0)", "Solo/auto-helm: slew ship onto target lead and fire railgun on boresight lock. Multi-crew: send Rail Align Request cue to Helm HUD.")

	_add_deck_section_hdr(av_act, "4 · POINT DEFENCE & HELM")
	var pd_grid := _make_deck_grid(av_act, 2)
	for pdef in [
		["pdc_mode", "PDC: Hold", "Cycle 40mm PDC defense mode (Hold / Intercept / Both)"],
		["pdc_prio", "PDC Priority", "Assign 40mm PDC priority to nearest inbound threat"],
		["pdc_burst", "PDC Burst", "Order manual 40mm defensive burst"],
		["decoy", "Launch Decoy", "Deploy countermeasure decoy against inbound seekers"],
		["plot_sel", "Stage Course", "Stage Helm course to selected contact or point (no immediate burn)"],
	]:
		_add_deck_btn(pd_grid, str(pdef[0]), str(pdef[1]), str(pdef[2]))

	# Prioritised Latest Alert & Recent Event History ("What just changed?")
	_alert_box = PanelContainer.new()
	_alert_box.add_theme_stylebox_override("panel", _make_solid_style(Color(0.025, 0.040, 0.068, 0.96), Color(0.22, 0.34, 0.48, 0.70), 1, 8))
	iv.add_child(_alert_box)
	var av := VBoxContainer.new()
	av.add_theme_constant_override("separation", 4)
	_alert_box.add_child(av)
	var al_top := HBoxContainer.new()
	av.add_child(al_top)
	_alert_hdr = Label.new()
	_alert_hdr.text = "LATEST ALERT"
	_alert_hdr.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_alert_hdr.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_alert_hdr.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "muted"))
	al_top.add_child(_alert_hdr)
	_alert_ack_btn = _pill_btn("ACK [;]")
	_alert_ack_btn.visible = false
	_alert_ack_btn.pressed.connect(func() -> void: alert_ack_requested.emit())
	al_top.add_child(_alert_ack_btn)
	_alert_lbl = Label.new()
	_alert_lbl.text = "All clear · no unread alerts"
	_alert_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_alert_lbl.add_theme_font_override("font", ExpanseTheme.mono_font())
	_alert_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "ink"))
	av.add_child(_alert_lbl)

	var hist_hdr := Label.new()
	hist_hdr.text = "RECENT CHANGES"
	hist_hdr.add_theme_font_override("font", ExpanseTheme.mono_bold())
	hist_hdr.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "muted"))
	av.add_child(hist_hdr)
	_history_box = VBoxContainer.new()
	_history_box.add_theme_constant_override("separation", 3)
	av.add_child(_history_box)

	# Sprint 89: Top-Center Spotlight-Guided Low-Text Coach Overlay (mounted over full CIC rect)
	_spotlight = CicLessonSpotlight.new()
	_spotlight.owner_overlay = self
	_spotlight.tactical_action_requested.connect(func(act_id: String, ser: int) -> void:
		if ser >= 0:
			_pending_tactical_seq = 1
			_pending_tactical_rev = int(_last_snapshot.get("revision", 0)) + 1
			tactical_action_requested.emit(act_id, ser)
			_lesson_last_sig = ""
	)
	_spotlight.seat_claim_requested.connect(func(seat_name: String) -> void:
		seat_claim_requested.emit(seat_name)
	)
	add_child(_spotlight)

	_apply_type_scale()
	_sync_bar_highlights()


func _make_solid_style(bg: Color, border: Color, border_w: int = 1, pad: int = 8) -> StyleBoxFlat:
	var st := StyleBoxFlat.new()
	st.bg_color = bg
	st.border_color = border
	st.set_border_width_all(border_w)
	st.set_corner_radius_all(4)
	st.content_margin_left = pad
	st.content_margin_right = pad
	st.content_margin_top = pad * 0.75
	st.content_margin_bottom = pad * 0.75
	return st


func _add_deck_section_hdr(parent: VBoxContainer, title: String) -> void:
	var h := Label.new()
	h.text = title
	h.add_theme_font_override("font", ExpanseTheme.mono_bold())
	h.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_amber"))
	parent.add_child(h)
	_deck_hdrs.push_back(h)


func _make_deck_grid(parent: VBoxContainer, cols: int) -> GridContainer:
	var g := GridContainer.new()
	g.columns = cols
	g.add_theme_constant_override("h_separation", 4)
	g.add_theme_constant_override("v_separation", 4)
	parent.add_child(g)
	return g


func _add_deck_btn(parent: Control, key: String, label: String, tip: String) -> Button:
	var ab := Button.new()
	ab.text = label
	ab.tooltip_text = tip
	ab.focus_mode = Control.FOCUS_NONE
	ab.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	ab.pressed.connect(func() -> void: _trigger_station_action(key))
	parent.add_child(ab)
	_act_btns[key] = ab
	return ab


func _layer_enabled(lkey: String) -> bool:
	if holotable == null:
		return true
	match lkey:
		"plane": return bool(holotable.show_plane)
		"stems": return bool(holotable.show_stems)
		"vectors": return bool(holotable.show_vectors)
		"sensors": return bool(holotable.show_sensors)
		"cpa": return bool(holotable.show_cpa)
		"pins": return bool(holotable.show_pins)
	return true


func set_palette_mode(mode: String) -> void:
	palette_mode = ExpanseTokens.normalize_mode(mode)
	_alert_box_sig = ""
	_last_state_sig = ""
	if holotable != null and holotable.has_method("set_palette_mode"):
		holotable.set_palette_mode(palette_mode)
	if _spotlight != null and _spotlight.has_method("set_palette_mode"):
		_spotlight.set_palette_mode(palette_mode)
	if orbital_panel != null and orbital_panel.has_method("set_palette_mode"):
		orbital_panel.set_palette_mode(palette_mode)
	_sync_bar_highlights()
	_refresh_inspector()


func set_ui_scale(scale_val: float) -> void:
	ui_font_scale = clampf(scale_val, 0.85, 1.45)
	_last_type_sig = ""
	_last_state_sig = ""
	if holotable != null and holotable.has_method("set_ui_scale"):
		holotable.set_ui_scale(ui_font_scale)
	if _spotlight != null and _spotlight.has_method("set_ui_scale"):
		_spotlight.set_ui_scale(ui_font_scale)
	if orbital_panel != null and orbital_panel.has_method("apply_scale"):
		orbital_panel.apply_scale(ui_font_scale)
	_apply_type_scale(true)


func get_center_rect() -> Rect2:
	if _center_host == null or _spotlight == null:
		return Rect2()
	var gr := _center_host.get_global_rect()
	var sg := _spotlight.get_global_rect().position
	return Rect2(gr.position - sg, gr.size)


func _resolve_spotlight_button(key: String) -> Control:
	var k := key.trim_prefix("btn:")
	if k == "claim":
		return _lesson_claim_btn
	if k == "recenter":
		return _recenter_btn
	if k == "exit":
		return _exit_btn
	if k == "focus":
		return _focus_sel_btn
	if _act_btns.has(k):
		return _act_btns[k] as Control
	return null


func ensure_spotlight_visible(key: String) -> void:
	var ctrl := _resolve_spotlight_button(key)
	if ctrl != null and _insp_scroll != null and _insp_scroll.is_ancestor_of(ctrl):
		_insp_scroll.ensure_control_visible(ctrl)


func get_spotlight_rect(key: String) -> Rect2:
	if _spotlight == null:
		return Rect2()
	var ctrl := _resolve_spotlight_button(key)
	if ctrl == null or not ctrl.is_visible_in_tree():
		return Rect2()
	var gr := ctrl.get_global_rect()
	if _insp_panel != null and _insp_panel.is_ancestor_of(ctrl):
		var pr := _insp_panel.get_global_rect()
		if not pr.intersects(gr):
			return Rect2()
		gr = pr.intersection(gr)
	var sg := _spotlight.get_global_rect().position
	return Rect2(gr.position - sg, gr.size)


func get_3d_spotlight_pos(key: String) -> Dictionary:
	if holotable == null or _spotlight == null or not holotable.has_method("get_3d_screen_pos"):
		return {"ok": false}
	var k := key.trim_prefix("3d:")
	var info: Dictionary = holotable.get_3d_screen_pos(k)
	if not bool(info.get("ok", false)) or not (info.get("pos") is Vector2):
		return {"ok": false}
	var p_local: Vector2 = info["pos"] as Vector2
	var p_global: Vector2 = holotable.get_global_rect().position + p_local
	var p_spot: Vector2 = p_global - _spotlight.get_global_rect().position
	return {"ok": true, "pos": p_spot, "label": str(info.get("label", k.to_upper()))}


func _apply_type_scale(force: bool = false) -> void:
	var vp_sz := get_viewport_rect().size
	var vp_w := vp_sz.x
	var type_sig := "%d|%d|%.2f" % [int(vp_w), int(vp_sz.y), ui_font_scale]
	if not force and type_sig == _last_type_sig:
		return
	_last_type_sig = type_sig
	var wide := vp_w >= 1600.0
	var compact_bar := vp_w < 1520.0
	var boost := 2 if wide else 0
	var sc := clampf(ui_font_scale, 0.90, 1.45)
	var bar_sc := clampf(ui_font_scale, 0.90, 1.22 if compact_bar else 1.38)
	if _left_panel != null:
		_left_panel.custom_minimum_size = Vector2(304.0 if wide else 234.0, 0.0)
	if _insp_panel != null:
		_insp_panel.custom_minimum_size = Vector2(342.0 if wide else 276.0, 0.0)
	# Switch bottom strip smoothly between 1-row (>=1520px) and 2-row (<1520px) so ZERO controls clip
	if _bottom_strip != null and _bottom_layers_box != null and _bottom_row1 != null and _bottom_row2 != null:
		var want_parent: Node = _bottom_row2 if compact_bar else _bottom_row1
		if _bottom_layers_box.get_parent() != want_parent:
			_bottom_layers_box.reparent(want_parent)
			if not compact_bar and _bottom_sep_layers != null:
				_bottom_row1.move_child(_bottom_layers_box, _bottom_sep_layers.get_index() + 1)
		_bottom_row2.visible = compact_bar
		if _bottom_sep_layers != null:
			_bottom_sep_layers.visible = not compact_bar
		_bottom_strip.offset_top = -76.0 if compact_bar else -44.0
	if _title_lbl != null:
		_title_lbl.add_theme_font_size_override("font_size", clampi(roundi(float(14 + boost) * bar_sc), 13, 20))
	if _role_pill != null:
		_role_pill.add_theme_font_size_override("font_size", clampi(roundi(float(11 + boost) * bar_sc), 10, 15))
	if _own_status_lbl != null:
		_own_status_lbl.add_theme_font_size_override("font_size", clampi(roundi(float(11 + boost) * bar_sc), 10, 16))
	if _focus_pill != null:
		_focus_pill.add_theme_font_size_override("font_size", clampi(roundi(float(10 + boost) * bar_sc), 10, 15))
	for b in _bar_btns:
		b.add_theme_font_size_override("font_size", clampi(roundi(float(10 + (1 if wide else 0)) * bar_sc), 9, 14))
	for l in _bar_lbls:
		l.add_theme_font_size_override("font_size", clampi(roundi(float(10 + (1 if wide else 0)) * bar_sc), 9, 13))
	if _scale_bar_lbl != null:
		_scale_bar_lbl.add_theme_font_size_override("font_size", clampi(roundi(float(11 + (1 if wide else 0)) * bar_sc), 10, 14))
	if _tgt_hdr != null:
		_tgt_hdr.add_theme_font_size_override("font_size", clampi(roundi(float(16 + boost) * sc), 15, 22))
	if _state_lbl != null:
		_state_lbl.add_theme_font_size_override("font_size", clampi(roundi(float(12 + boost) * sc), 11, 17))
	if _change_lbl != null:
		_change_lbl.add_theme_font_size_override("font_size", clampi(roundi(float(11 + (1 if wide else 0)) * sc), 11, 15))
	for kl in _kv_keys:
		kl.add_theme_font_size_override("font_size", clampi(roundi(float(11 + boost) * sc), 11, 16))
	for k in _kv_labels:
		(_kv_labels[k] as Label).add_theme_font_size_override("font_size", clampi(roundi(float(12 + boost) * sc), 12, 17))
	if _alert_hdr != null:
		_alert_hdr.add_theme_font_size_override("font_size", clampi(roundi(float(11 + (1 if wide else 0)) * sc), 10, 15))
	if _alert_lbl != null:
		_alert_lbl.add_theme_font_size_override("font_size", clampi(roundi(float(12 + (1 if wide else 0)) * sc), 11, 16))
	if _actions_hdr != null:
		_actions_hdr.add_theme_font_size_override("font_size", clampi(roundi(float(11 + (1 if wide else 0)) * sc), 11, 15))
	if _actions_note != null:
		_actions_note.add_theme_font_size_override("font_size", clampi(roundi(float(11 + (1 if wide else 0)) * sc), 10, 15))
	for ak in _act_btns:
		(_act_btns[ak] as Button).add_theme_font_size_override("font_size", clampi(roundi(float(10 + (1 if wide else 0)) * sc), 9, 14))
	for dh in _deck_hdrs:
		dh.add_theme_font_size_override("font_size", clampi(roundi(float(10 + (1 if wide else 0)) * sc), 9, 14))
	if _tgt_subs_lbl != null:
		_tgt_subs_lbl.add_theme_font_size_override("font_size", clampi(roundi(float(10 + (1 if wide else 0)) * sc), 9, 14))
	if _bore_status_lbl != null:
		_bore_status_lbl.add_theme_font_size_override("font_size", clampi(roundi(float(10 + (1 if wide else 0)) * sc), 9, 14))
	if _contacts_hdr != null:
		_contacts_hdr.add_theme_font_size_override("font_size", clampi(roundi(float(12 + (1 if wide else 0)) * sc), 11, 16))
	if _lesson_hdr != null:
		_lesson_hdr.add_theme_font_size_override("font_size", clampi(roundi(float(13 + boost) * sc), 12, 18))
	if _lesson_body != null:
		_lesson_body.add_theme_font_size_override("font_size", clampi(roundi(float(11 + (1 if wide else 0)) * sc), 11, 15))
	if _lesson_guidance != null:
		_lesson_guidance.add_theme_font_size_override("font_size", clampi(roundi(float(10 + (1 if wide else 0)) * sc), 10, 14))
	if _help_lbl != null:
		_help_lbl.add_theme_font_size_override("font_size", clampi(roundi(float(11 + (1 if wide else 0)) * sc), 10, 15))
	if _quick_ping_hdr != null:
		_quick_ping_hdr.add_theme_font_size_override("font_size", clampi(roundi(float(11 + (1 if wide else 0)) * sc), 10, 15))
	for qk in _quick_ping_btns:
		(_quick_ping_btns[qk] as Button).add_theme_font_size_override("font_size", clampi(roundi(float(11 + (1 if wide else 0)) * sc), 10, 15))


func trigger_cic_event(ev: Dictionary) -> void:
	if holotable != null and holotable.has_method("trigger_cic_event"):
		holotable.trigger_cic_event(ev)


func _close_quick_ping_menu() -> void:
	if _quick_ping_menu != null:
		_quick_ping_menu.visible = false
	_quick_ping_pick = {}


func _open_quick_ping_menu(screen_pos: Vector2, pick_info: Dictionary) -> void:
	if _quick_ping_menu == null or _center_host == null:
		return
	_quick_ping_pick = pick_info.duplicate()
	var kind := str(pick_info.get("kind", ""))
	if kind == "target":
		_quick_ping_hdr.text = "PING · %s" % ReadoutLabels.contact_name(pick_info.get("target_id", "")).to_upper()
	elif kind == "flare":
		_quick_ping_hdr.text = "PING · HEAT FLARE"
	else:
		_quick_ping_hdr.text = "PING · 3D SPACE"
	var is_observer := _last_snapshot.has("held_seats") and _held_seats().is_empty()
	var prb_ammo_qp := int(_last_snapshot.get("probe_ammo", 0))
	var b_qp_prb: Button = _quick_ping_btns.get("probe")
	if b_qp_prb != null:
		b_qp_prb.text = "PROBE HERE (%d)" % prb_ammo_qp
		b_qp_prb.disabled = (not _can_tactical_ops()) or prb_ammo_qp <= 0
		b_qp_prb.tooltip_text = "Launch a ballistic Recon Probe toward this bearing/point" if not b_qp_prb.disabled else "Requires Tactical/Ops seat and available Recon Probes"
	for pk in ["threat", "waypoint", "brake"]:
		var b: Button = _quick_ping_btns.get(pk)
		if b != null:
			b.disabled = is_observer
			b.tooltip_text = "Claim a bridge seat to post shared crew pings" if is_observer else "Place a shared 3D crew ping visible to all stations"
	var host_sz := _center_host.size
	var menu_w := 215.0
	var menu_h := 228.0
	var px := clampf(screen_pos.x + 8.0, 10.0, maxf(10.0, host_sz.x - menu_w - 10.0))
	var py := clampf(screen_pos.y + 8.0, 10.0, maxf(10.0, host_sz.y - menu_h - 56.0))
	_quick_ping_menu.position = Vector2(px, py)
	_quick_ping_menu.visible = true


func _on_quick_ping_action(action_key: String) -> void:
	var pick := _quick_ping_pick.duplicate()
	_close_quick_ping_menu()
	if action_key == "cancel":
		return
	var kind := str(pick.get("kind", ""))
	if action_key == "focus":
		if holotable == null:
			return
		if kind == "target" and not str(pick.get("target_id", "")).is_empty():
			holotable.focus_contact(str(pick["target_id"]), false)
		elif kind == "flare" and not str(pick.get("flare_id", "")).is_empty():
			holotable.focus_flare(str(pick["flare_id"]), false)
		elif kind == "point" and pick.get("position_m") is Vector3:
			holotable.focus_point(pick["position_m"] as Vector3, false)
		else:
			holotable.focus_selected(false)
		return
	if action_key == "probe":
		if not _can_tactical_ops():
			return
		var p_params: Dictionary = {}
		if kind == "flare" and not str(pick.get("flare_id", "")).is_empty():
			p_params["flare_id"] = str(pick["flare_id"])
		elif kind == "target" and not str(pick.get("target_id", "")).is_empty():
			p_params["target_id"] = str(pick["target_id"])
		elif kind == "point" and pick.get("position_m") is Vector3:
			var pt3: Vector3 = pick["position_m"] as Vector3
			p_params["point_m"] = [pt3.x, pt3.y, pt3.z]
		ops_action_requested.emit("launch_probe", p_params)
		return
	if _last_snapshot.has("held_seats") and _held_seats().is_empty():
		return

	var pin_kind := "THREAT" if action_key == "threat" else ("BRAKE" if action_key == "brake" else "WAYPOINT")
	var pin_col := ExpanseTokens.color(palette_mode, "danger") if pin_kind == "THREAT" else (ExpanseTokens.color(palette_mode, "accent_amber") if pin_kind == "BRAKE" else ExpanseTokens.color(palette_mode, "accent_cyan"))
	var payload: Dictionary = {"action": "add", "kind": pin_kind}
	var fx_sim := Vector3.ZERO
	var fx_valid := false
	var fx_lbl := pin_kind

	if kind == "target" and not str(pick.get("target_id", "")).is_empty():
		var tid := str(pick["target_id"])
		var tracks: Dictionary = _last_snapshot.get("tracks", {})
		var tr: Dictionary = tracks.get(tid, {}) if tracks.has(tid) else {}
		if not tr.is_empty() and not bool(tr.get("lost", false)) and not bool(tr.get("bearing_only", false)) and tr.get("position_m") is Array and (tr.position_m as Array).size() == 3:
			var pa: Array = tr.position_m
			fx_sim = Vector3(float(pa[0]), float(pa[1]), float(pa[2]))
			fx_valid = true
			payload["target_id"] = tid
			payload["label"] = ReadoutLabels.contact_name(tid).to_upper()
			fx_lbl = "PING · %s" % payload["label"]
		elif bool(tr.get("has_last_known", false)) and tr.get("last_known_pos_m") is Array and (tr.last_known_pos_m as Array).size() == 3:
			var lka: Array = tr.last_known_pos_m
			fx_sim = Vector3(float(lka[0]), float(lka[1]), float(lka[2]))
			fx_valid = true
			payload["position_m"] = [fx_sim.x, fx_sim.y, fx_sim.z]
			payload["label"] = "%s LK" % ReadoutLabels.contact_name(tid).to_upper()
			fx_lbl = "PING · %s" % payload["label"]
		elif bool(tr.get("bearing_only", false)) and tr.get("bearing_unit") is Array and (tr.bearing_unit as Array).size() == 3:
			var bu: Array = tr.bearing_unit
			var own_arr: Array = _last_snapshot.get("position_m", [0.0, 0.0, 0.0])
			var own_v := Vector3(float(own_arr[0]), float(own_arr[1]), float(own_arr[2])) if own_arr.size() == 3 else Vector3.ZERO
			var bdir := Vector3(float(bu[0]), float(bu[1]), float(bu[2])).normalized()
			fx_sim = own_v + bdir * 4500.0
			fx_valid = true
			payload["position_m"] = [fx_sim.x, fx_sim.y, fx_sim.z]
			payload["label"] = "BRG MARK"
			fx_lbl = "PING · BEARING"
	elif kind == "flare" and not str(pick.get("flare_id", "")).is_empty():
		var fl := _find_flare(str(pick["flare_id"]))
		var fbu: Variant = fl.get("bearing_unit")
		if fbu is Array and (fbu as Array).size() == 3:
			var own_arr: Array = _last_snapshot.get("position_m", [0.0, 0.0, 0.0])
			var own_v := Vector3(float(own_arr[0]), float(own_arr[1]), float(own_arr[2])) if own_arr.size() == 3 else Vector3.ZERO
			var bdir := Vector3(float(fbu[0]), float(fbu[1]), float(fbu[2])).normalized()
			fx_sim = own_v + bdir * 5200.0
			fx_valid = true
			payload["position_m"] = [fx_sim.x, fx_sim.y, fx_sim.z]
			payload["label"] = "FLARE BRG"
			fx_lbl = "PING · FLARE"
	elif kind == "point" and pick.get("position_m") is Vector3:
		fx_sim = pick["position_m"] as Vector3
		fx_valid = true
		payload["position_m"] = [fx_sim.x, fx_sim.y, fx_sim.z]
		payload["label"] = "BRAKE PT" if pin_kind == "BRAKE" else ("THREAT ZONE" if pin_kind == "THREAT" else "MARK")
		fx_lbl = "PING · %s" % payload["label"]

	if not fx_valid:
		var own_arr2: Array = _last_snapshot.get("position_m", [0.0, 0.0, 0.0])
		fx_sim = Vector3(float(own_arr2[0]), float(own_arr2[1]), float(own_arr2[2])) if own_arr2.size() == 3 else Vector3.ZERO
		payload["position_m"] = [fx_sim.x, fx_sim.y, fx_sim.z]
		payload["label"] = pin_kind

	cic_pin_requested.emit(payload)
	if holotable != null and holotable.has_method("spawn_ping_fx"):
		holotable.spawn_ping_fx(fx_sim, pin_col, fx_lbl)


func handle_cic_key(key_code: int, pressed: bool, shift: bool = false) -> bool:
	## Route CIC keyboard controls safely while full-screen CIC is open; never sends ship flight commands!
	if not visible:
		_last_state_sig = ""
		return false
	var fo := get_viewport().gui_get_focus_owner() if get_viewport() != null else null
	if fo is LineEdit or fo is TextEdit:
		return false
	if _orbital_view_active or (orbital_panel != null and orbital_panel.visible):
		return false
	if pressed and key_code == KEY_ESCAPE and _quick_ping_menu != null and _quick_ping_menu.visible:
		_close_quick_ping_menu()
		return true
	if pressed and (key_code == KEY_H or (key_code == KEY_SLASH and shift) or key_code == KEY_QUESTION):
		if _help_card != null:
			_help_card.visible = not _help_card.visible
			_sync_bar_highlights()
		return true
	if pressed and key_code == KEY_SEMICOLON:
		alert_ack_requested.emit()
		return true
	if holotable != null and holotable.has_method("handle_camera_key"):
		return bool(holotable.handle_camera_key(key_code, pressed, shift))
	return false


func mark_pending_tactical(seq: int) -> void:
	_pending_tactical_seq = seq
	_pending_tactical_rev = -1


func has_available_action() -> bool:
	if _spotlight != null and _spotlight.visible and _spotlight.has_method("has_any_option") and _spotlight.has_any_option():
		return true
	for b in _lesson_option_btns.values():
		if b is Button and not (b as Button).disabled and (b as Button).visible:
			return true
	return false


func action_available(action: String) -> bool:
	if _spotlight != null and _spotlight.visible and _spotlight.has_method("has_option") and _spotlight.has_option(action):
		return true
	var b: Variant = _lesson_option_btns.get(action)
	return b is Button and not (b as Button).disabled and (b as Button).visible


func submit_action(action: String) -> bool:
	if not action_available(action):
		return false
	var tac_v: Variant = _last_snapshot.get("tactical")
	if not (tac_v is Dictionary):
		return false
	var serial := int((tac_v as Dictionary).get("serial", -1))
	if serial < 0:
		return false
	tactical_action_requested.emit(action, serial)
	return true


func handle_tactical_ack(ack: Dictionary) -> void:
	if int(ack.get("seq", -1)) != _pending_tactical_seq:
		return
	if str(ack.get("status", "")) == "accepted":
		_pending_tactical_rev = int(ack.get("revision", -1))
	else:
		_pending_tactical_seq = 0
		_pending_tactical_rev = -1
		_lesson_last_sig = ""


func update_state(snapshot: Dictionary, target_id: String = "", stale: bool = false, online: bool = true) -> void:
	_last_snapshot = snapshot
	if not target_id.is_empty():
		_selected_target_id = target_id
	if not _selected_flare_id.is_empty() and _find_flare(_selected_flare_id).is_empty():
		_selected_flare_id = ""
	_telemetry_stale = stale
	_disconnected = not online
	if _pending_tactical_seq > 0 and _pending_tactical_rev >= 0 and int(snapshot.get("revision", -1)) >= _pending_tactical_rev:
		_pending_tactical_seq = 0
		_pending_tactical_rev = -1
	if not visible:
		_last_state_sig = ""
		return
	_apply_type_scale()
	var vp_sz := get_viewport_rect().size
	var state_sig := "%s|%d|%d|%s|%s|%s|%s|%d|%d|%d" % [
		str(snapshot.get("epoch", "")),
		int(snapshot.get("revision", -1)),
		int(snapshot.get("tick", -1)),
		_selected_target_id,
		_selected_flare_id,
		str(stale),
		str(online),
		int(_pending_tactical_seq),
		int(vp_sz.x),
		int(vp_sz.y),
	]
	if state_sig == _last_state_sig and (holotable == null or not holotable._dirty_3d):
		return
	_last_state_sig = state_sig
	if holotable != null:
		var plot_snap := snapshot
		if stale or not online:
			plot_snap = snapshot.duplicate(false)
			plot_snap["_telemetry_stale"] = stale
			plot_snap["_disconnected"] = not online
		holotable.update_plot(plot_snap, _selected_target_id)
	_refresh_top_ribbon()
	_refresh_lesson_card()
	_refresh_contact_list()
	_refresh_inspector()
	_refresh_actions()
	_refresh_alerts_and_history()
	_sync_bar_highlights()


func _on_focus_changed(info: Dictionary) -> void:
	if _focus_pill != null:
		var lbl := str(info.get("label", "Own ship")).to_upper()
		var kind := str(info.get("kind", "OWN"))
		var prefix := "⚠ " if kind == "LOST_HOLD" else ("✺ " if kind == "FLARE" else "◎ ")
		_focus_pill.text = "%sFOCUS: %s" % [prefix, lbl]
		var tok := "accent_amber" if kind in ["LOST_HOLD", "FLARE"] else ("accent_teal" if kind == "POINT" else "accent_cyan")
		_focus_pill.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, tok))
	var note := str(info.get("note", ""))
	if _focus_banner != null and _focus_banner_lbl != null:
		_focus_banner.visible = not note.is_empty() and str(info.get("kind", "OWN")) in ["LOST_HOLD", "FLARE"]
		_focus_banner_lbl.text = note


func _held_seats() -> Array:
	var h: Variant = _last_snapshot.get("held_seats", [])
	return h if h is Array else []


func _enabled_seats() -> Array:
	var e: Variant = _last_snapshot.get("enabled_seats", ["helm", "ops", "engineering"])
	return e if e is Array else []


func _can_tactical_ops() -> bool:
	var held := _held_seats()
	return ("ops" in held) or ("tactical" in held)


func _can_helm() -> bool:
	return "helm" in _held_seats()


func _refresh_top_ribbon() -> void:
	if _last_snapshot.is_empty():
		return
	var held := _held_seats()
	var en := _enabled_seats()
	if _exit_btn != null and not _persistent_mode:
		_exit_btn.text = "← WATCH CONSOLE [\\]" if (en == ["tactical"] or not ("helm" in en)) else "← COCKPIT [\\]"

	if _role_pill != null:
		var role_txt := "OBSERVER · VIEW ONLY"
		var tok := "muted"
		if "helm" in held and ("ops" in held or "tactical" in held):
			role_txt = "HELM + TACTICAL"
			tok = "accent_green"
		elif "tactical" in held:
			role_txt = "TACTICAL WATCH"
			tok = "accent_green"
		elif "ops" in held:
			role_txt = "OPERATIONS"
			tok = "accent_green"
		elif "helm" in held:
			role_txt = "HELM · NAV VIEW"
			tok = "accent_teal"
		elif "engineering" in held:
			role_txt = "ENGINEERING · READ ONLY"
			tok = "accent_amber"
		elif "command" in held:
			role_txt = "COMMAND · C2"
			tok = "accent_cyan"
		_role_pill.text = role_txt
		_role_pill.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, tok))

	if _own_status_lbl != null:
		var hdg := int(round(fposmod(float(_last_snapshot.get("heading_deg", 0.0)), 360.0))) % 360
		var v_arr: Array = _last_snapshot.get("velocity_mps", [0.0, 0.0, 0.0])
		var spd := Vector3(float(v_arr[0]), float(v_arr[1]), float(v_arr[2])).length() if v_arr.size() == 3 else 0.0
		var deliv := int(round(clampf(float(_last_snapshot.get("delivered", 0.0)), 0.0, 1.0) * 100.0))
		var smode := str(_last_snapshot.get("sensor_mode", "PASSIVE")).to_upper()
		var s_on := bool(_last_snapshot.get("sensors_online", true))
		var ping_t := int(_last_snapshot.get("sensor_ping_ticks", 0))
		var s_txt := "OFFLINE" if not s_on else ("LIDAR %.1fs" % (float(ping_t) / 60.0) if ping_t > 0 else smode)
		var pdc_d: Dictionary = _last_snapshot.get("pdc", {}) if _last_snapshot.get("pdc") is Dictionary else {}
		var pdc_m := str(pdc_d.get("mode", _last_snapshot.get("pdc_mode", "HOLD"))).to_upper()
		if get_viewport_rect().size.x < 1520.0:
			var s_short := "OFF" if not s_on else ("LDR" if ping_t > 0 else ("ACT" if smode == "ACTIVE" else "PAS"))
			var p_short := "INT" if pdc_m == "INTERCEPT" else ("HLD" if pdc_m == "HOLD" else pdc_m)
			_own_status_lbl.text = "HDG %03d° · %.0f m/s · SEN %s · PDC %s" % [hdg, spd, s_short, p_short]
		else:
			_own_status_lbl.text = "HDG %03d°  ·  SPD %.0f m/s  ·  DRV %d%%  ·  SEN %s  ·  PDC %s" % [hdg, spd, deliv, s_txt, pdc_m]


func _refresh_lesson_card() -> void:
	if _lesson_box == null:
		return
	var tac_v: Variant = _last_snapshot.get("tactical")
	if not (tac_v is Dictionary):
		_lesson_box.visible = false
		if _spotlight != null and _spotlight.has_method("update_coach"):
			_spotlight.update_coach({}, {}, false, false, false, -1, false, false)
		return
	var tac: Dictionary = tac_v
	var coach_v: Variant = tac.get("coach")
	var has_coach := coach_v is Dictionary and not (coach_v as Dictionary).is_empty()
	_lesson_box.visible = true
	var owner_seat := str(tac.get("owner", "tactical"))
	var held := _held_seats()
	var has_watch := owner_seat in held
	var seat_owners: Dictionary = _last_snapshot.get("seat_owners", {}) if _last_snapshot.get("seat_owners") is Dictionary else {}
	var seat_taken_by: Variant = seat_owners.get(owner_seat)
	var serial := int(tac.get("serial", -1))
	_last_tactical_serial = serial
	var can_act := has_watch and not _telemetry_stale and not _disconnected and _pending_tactical_seq == 0 and str(tac.get("state", "ACTIVE")) == "ACTIVE"

	var step_i := int(tac.get("step", 1))
	var steps_n := int(tac.get("total", tac.get("steps", 6)))
	var stage := str(tac.get("stage", "Tactical watch"))
	var st_name := str(tac.get("state", "ACTIVE")).to_upper()
	var summary := str(tac.get("brief", tac.get("summary", "")))
	var guidance := str(tac.get("hint", tac.get("guidance", "")))
	var opts_v: Variant = tac.get("options", [])
	var opts: Array = opts_v if opts_v is Array else []

	if _spotlight != null and _spotlight.has_method("update_coach"):
		if has_coach:
			_spotlight.update_coach(tac, coach_v as Dictionary, has_watch, seat_taken_by == null, can_act, serial, _telemetry_stale, _disconnected)
		else:
			_spotlight.update_coach({}, {}, false, false, false, -1, false, false)

	var sig := "%d/%d/%s/%s/%s/%s/%s/%s/%s/%d/%d" % [step_i, steps_n, stage, st_name, str(has_coach), summary, guidance, str(has_watch), str(can_act), serial, opts.size()]
	if sig == _lesson_last_sig:
		return
	_lesson_last_sig = sig

	_lesson_hdr.text = "STEP %d/%d · %s" % [step_i, steps_n, stage.to_upper()] if st_name == "ACTIVE" else "%s · %s" % [st_name, stage.to_upper()]
	if has_coach:
		# Sprint 89: When Top-Center Coach Strip is active, collapse left-rail wall of text to a single progress header pill
		_lesson_body.visible = false
		_lesson_guidance.visible = false
		_lesson_claim_btn.visible = false
		_lesson_btns_box.visible = false
		for ch in _lesson_btns_box.get_children():
			ch.queue_free()
		_lesson_option_btns.clear()
		return

	_lesson_body.text = summary
	_lesson_body.visible = not summary.is_empty()
	_lesson_guidance.text = guidance
	_lesson_guidance.visible = not guidance.is_empty()
	_lesson_btns_box.visible = true

	_lesson_claim_btn.visible = (not has_watch) and (seat_taken_by == null) and st_name == "ACTIVE"
	_lesson_claim_btn.text = "Claim %s Watch" % owner_seat.capitalize()
	_lesson_claim_btn.disabled = _telemetry_stale or _disconnected

	for ch in _lesson_btns_box.get_children():
		ch.queue_free()
	_lesson_option_btns.clear()
	for opt in opts:
		var act_id := ""
		var lbl := ""
		if opt is Array and (opt as Array).size() >= 2:
			act_id = str((opt as Array)[0])
			lbl = str((opt as Array)[1])
		elif opt is Dictionary:
			act_id = str((opt as Dictionary).get("action", ""))
			lbl = str((opt as Dictionary).get("label", act_id))
		else:
			continue
		var b := Button.new()
		b.text = lbl
		b.focus_mode = Control.FOCUS_NONE
		b.disabled = not can_act
		b.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
		b.alignment = HORIZONTAL_ALIGNMENT_LEFT
		b.add_theme_font_size_override("font_size", clampi(roundi(11.0 * clampf(ui_font_scale, 0.9, 1.32)), 10, 14))
		var cap_act := act_id
		var cap_ser := serial
		b.pressed.connect(func() -> void:
			if cap_ser >= 0:
				_pending_tactical_seq = 1
				_pending_tactical_rev = int(_last_snapshot.get("revision", 0)) + 1
				tactical_action_requested.emit(cap_act, cap_ser)
				_lesson_last_sig = ""
		)
		_lesson_btns_box.add_child(b)
		_lesson_option_btns[act_id] = b


func _refresh_contact_list() -> void:
	if _contacts_box == null or _last_snapshot.is_empty():
		return
	var tracks: Dictionary = _last_snapshot.get("tracks", {})
	var flares_v: Variant = _last_snapshot.get("thermal_flares", [])
	var flares: Array = flares_v if flares_v is Array else []
	var cur_tick := int(_last_snapshot.get("tick", 0))

	var hostiles: Array[Dictionary] = []
	var uncertain: Array[Dictionary] = []
	var last_known: Array[Dictionary] = []
	var friendly: Array[Dictionary] = []

	for fl in flares:
		if fl is Dictionary and fl.get("bearing_unit") is Array and (fl.bearing_unit as Array).size() == 3:
			var bu: Array = fl.bearing_unit
			var brg := int(round(fposmod(rad_to_deg(atan2(-float(bu[1]), float(bu[0]))), 360.0))) % 360
			var age_s := maxf(0.0, float(cur_tick - int(fl.get("last_tick", cur_tick))) / 60.0)
			var act_s := "BURN" if bool(fl.get("active_burn", false)) else "%.0fs" % age_s
			uncertain.push_back({
				"kind": "flare",
				"id": str(fl.get("id", "flare")),
				"label": "✺ Flare %03d° · %s" % [brg, act_s],
				"sub": "No range · ID unknown",
				"color": "accent_amber",
			})

	for tid in tracks:
		var tr: Dictionary = tracks[tid]
		var name_s := ReadoutLabels.contact_name(tid)
		if bool(tr.get("bearing_only", false)):
			uncertain.push_back({
				"kind": "track",
				"id": str(tid),
				"label": "⇢ %s" % name_s,
				"sub": "Bearing only · No range",
				"color": "danger" if bool(tr.get("hostile", false)) else "accent_amber",
			})
		elif bool(tr.get("lost", false)):
			if bool(tr.get("has_last_known", false)):
				var age_s := maxf(0.0, float(cur_tick - int(tr.get("last_seen_tick", cur_tick))) / 60.0)
				last_known.push_back({
					"kind": "track",
					"id": str(tid),
					"label": "✕ %s" % name_s,
					"sub": "Last known · %.0fs ago" % age_s,
					"color": "muted",
				})
		else:
			var rng_v: Variant = tr.get("range_m")
			var rng_s := ("%.1f km" % (float(rng_v) / 1000.0) if float(rng_v) >= 1000.0 else "%.0f m" % float(rng_v)) if rng_v != null else "—"
			var is_coarse := str(tr.get("lock_quality", "LOCKED")).to_upper() == "COARSE"
			if is_coarse:
				uncertain.push_back({
					"kind": "track",
					"id": str(tid),
					"label": "◌ %s · %s" % [name_s, rng_s],
					"sub": "Uncertain (±%.0f m)" % float(tr.get("uncertainty_m", 0.0)),
					"color": "accent_amber",
				})
			elif bool(tr.get("hostile", false)):
				hostiles.push_back({
					"kind": "track",
					"id": str(tid),
					"label": "▼ %s · %s" % [name_s, rng_s],
					"sub": "Confirmed hostile",
					"color": "danger",
				})
			else:
				var k_str := str(tr.get("kind", "contact"))
				var sym := "▢" if k_str == "berth" else ("◇" if k_str in ["beacon", "gate"] else "▲")
				friendly.push_back({
					"kind": "track",
					"id": str(tid),
					"label": "%s %s · %s" % [sym, name_s, rng_s],
					"sub": "Nav aid" if k_str in ["beacon", "berth", "gate"] else "Confirmed track",
					"color": "accent_cyan" if k_str == "ship" else "accent_teal",
				})

	var all_groups := [
		["HOSTILE TRACKS", hostiles],
		["UNCERTAIN & FLARES", uncertain],
		["LAST KNOWN (FROZEN)", last_known],
		["FRIENDLY & NAV AIDS", friendly],
	]
	var total_entries := hostiles.size() + uncertain.size() + last_known.size() + friendly.size()
	var s_on := bool(_last_snapshot.get("sensors_online", true))
	var sig := "%d/%s/%s/%s/%d" % [total_entries, _selected_target_id, _selected_flare_id, str(s_on), cur_tick / 30]
	for g in all_groups:
		for item in (g[1] as Array):
			sig += "|" + str((item as Dictionary)["id"]) + ":" + str((item as Dictionary)["label"])
	if sig == _contacts_last_sig:
		return
	_contacts_last_sig = sig

	for ch in _contacts_box.get_children():
		ch.queue_free()

	if total_entries == 0:
		_contacts_empty_lbl.visible = true
		if not s_on:
			_contacts_empty_lbl.text = "Sensors offline — instruments cannot observe surrounding space."
		else:
			var rng_m: float = float(holotable._effective_sensor_range_m(_last_snapshot)) if (holotable != null and holotable.has_method("_effective_sensor_range_m")) else 4500.0
			_contacts_empty_lbl.text = "Observed space clear out to %s — no active returns detected." % ("%.1f km" % (rng_m / 1000.0))
		return
	_contacts_empty_lbl.visible = false

	var fsz := clampi(roundi(11.0 * clampf(ui_font_scale, 0.9, 1.35)), 10, 15)
	for g in all_groups:
		var items: Array = g[1]
		if items.is_empty():
			continue
		var gh := Label.new()
		gh.text = str(g[0])
		gh.add_theme_font_override("font", ExpanseTheme.mono_bold())
		gh.add_theme_font_size_override("font_size", maxi(10, fsz - 1))
		gh.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "muted"))
		_contacts_box.add_child(gh)
		for item in items:
			var d: Dictionary = item
			var id_s := str(d["id"])
			var kind_s := str(d["kind"])
			var is_sel := (kind_s == "flare" and id_s == _selected_flare_id) or (kind_s == "track" and id_s == _selected_target_id and _selected_flare_id.is_empty())
			var btn := Button.new()
			btn.focus_mode = Control.FOCUS_NONE
			btn.alignment = HORIZONTAL_ALIGNMENT_LEFT
			btn.text = "%s%s\n   %s" % ["▶ " if is_sel else "", str(d["label"]), str(d["sub"])]
			btn.add_theme_font_override("font", ExpanseTheme.mono_font())
			btn.add_theme_font_size_override("font_size", fsz)
			btn.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "ink" if is_sel else str(d["color"])))
			btn.pressed.connect(func() -> void:
				if kind_s == "flare":
					_selected_flare_id = id_s
					_selected_point_valid = false
					if holotable != null:
						holotable.selected_flare_id = id_s
						holotable.focus_flare(id_s, false)
				else:
					_selected_target_id = id_s
					_selected_flare_id = ""
					_selected_point_valid = false
					target_selected.emit(id_s)
					if holotable != null:
						holotable.selected_target_id = id_s
						holotable.selected_flare_id = ""
						holotable.focus_contact(id_s, false)
				_refresh_inspector()
				_refresh_actions()
				_contacts_last_sig = ""
			)
			_contacts_box.add_child(btn)


func _refresh_inspector() -> void:
	if _tgt_hdr == null or _last_snapshot.is_empty():
		return
	var sp_a: Array = _last_snapshot.get("position_m", [0.0, 0.0, 0.0])
	var sv_a: Array = _last_snapshot.get("velocity_mps", [0.0, 0.0, 0.0])
	var sp := Vector3(float(sp_a[0]), float(sp_a[1]), float(sp_a[2])) if sp_a.size() == 3 else Vector3.ZERO
	var sv := Vector3(float(sv_a[0]), float(sv_a[1]), float(sv_a[2])) if sv_a.size() == 3 else Vector3.ZERO
	var cur_tick := int(_last_snapshot.get("tick", 0))

	# Case 1: Inspecting an Anonymous Distant Thermal Flare
	if not _selected_flare_id.is_empty():
		var fl := _find_flare(_selected_flare_id)
		if not fl.is_empty():
			var bu: Array = fl.get("bearing_unit", [1.0, 0.0, 0.0])
			var brg := int(round(fposmod(rad_to_deg(atan2(-float(bu[1]), float(bu[0]))), 360.0))) % 360
			var elv := int(round(rad_to_deg(atan2(float(bu[2]), maxf(1e-4, sqrt(float(bu[0]) * float(bu[0]) + float(bu[1]) * float(bu[1])))))))
			var age_s := maxf(0.0, float(cur_tick - int(fl.get("last_tick", cur_tick))) / 60.0)
			var active_b := bool(fl.get("active_burn", false))
			_tgt_hdr.text = "▶ HEAT FLARE %03d°" % brg
			_tgt_hdr.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_amber"))
			_state_lbl.text = "✺ THERMAL FLARE · %s" % ("ACTIVE BURN" if active_b else "FADING AFTERGLOW")
			_state_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_amber"))
			_change_lbl.visible = true
			_change_lbl.text = "Something burned beyond tracking range (±%.0f° arc). Unknown: identity, exact range, speed. Pulse LIDAR or close range to resolve." % float(fl.get("cone_deg", 9.5))
			(_kv_labels["rng"] as Label).text = "Unknown"
			(_kv_labels["cls"] as Label).text = "Unknown"
			(_kv_labels["cpa"] as Label).text = "No fix"
			(_kv_labels["alt"] as Label).text = "Unknown"
			(_kv_labels["brg"] as Label).text = "%03d° / %+02d° (±%.0f°)" % [brg, elv, float(fl.get("cone_deg", 9.5))]
			(_kv_labels["conf"] as Label).text = "Active burn" if active_b else "Observed %.0fs ago" % age_s
			_update_nav_and_pin_kv()
			return
		_selected_flare_id = ""

	# Case 2: Inspecting a Free-Space Point
	if _selected_point_valid and _selected_target_id.is_empty():
		var rel_p := _selected_point_sim - sp
		var brg_p := int(round(fposmod(rad_to_deg(atan2(-rel_p.y, rel_p.x)), 360.0))) % 360
		var elv_p := int(round(rad_to_deg(atan2(rel_p.z, maxf(1.0, sqrt(rel_p.x * rel_p.x + rel_p.y * rel_p.y))))))
		_tgt_hdr.text = "▶ SPACE POINT"
		_tgt_hdr.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_teal"))
		_state_lbl.text = "◎ EMPTY SPACE · OBSERVED COORDINATE"
		_state_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_teal"))
		_change_lbl.visible = true
		_change_lbl.text = "Coordinates relative to sector frame. No ship command sent on click."
		(_kv_labels["rng"] as Label).text = "%.2f km" % (rel_p.length() / 1000.0) if rel_p.length() >= 1000.0 else "%.0f m" % rel_p.length()
		(_kv_labels["cls"] as Label).text = "—"
		(_kv_labels["cpa"] as Label).text = "—"
		(_kv_labels["alt"] as Label).text = "%+.0f m" % rel_p.z
		(_kv_labels["brg"] as Label).text = "%03d° / %+02d°" % [brg_p, elv_p]
		(_kv_labels["conf"] as Label).text = "Nav plot point"
		_update_nav_and_pin_kv()
		return

	# Case 3: Contact / Track / Last-Known Inspection
	var tracks: Dictionary = _last_snapshot.get("tracks", {})
	var tid := _selected_target_id
	if tid.is_empty() or not tracks.has(tid):
		tid = str(_last_snapshot.get("beacon_id", ""))
	var tr: Dictionary = tracks.get(tid, {}) if tracks.has(tid) else {}
	var is_bearing_only := not tr.is_empty() and bool(tr.get("bearing_only", false))
	var is_occluded := not tr.is_empty() and bool(tr.get("occluded", false))
	var is_lost := not tr.is_empty() and bool(tr.get("lost", false))
	var has_lk := not tr.is_empty() and bool(tr.get("has_last_known", false)) and tr.get("last_known_pos_m") is Array
	var has_live_pos: bool = not tr.is_empty() and not is_lost and not is_bearing_only and not is_occluded and (tr.get("position_m") is Array)
	var tp := Vector3.ZERO
	var tv := Vector3.ZERO
	var is_hostile := bool(tr.get("hostile", false)) if not tr.is_empty() else false
	if has_live_pos:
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
		has_live_pos = true

	var lock_q := str(tr.get("lock_quality", "LOCKED")).to_upper() if not tr.is_empty() else ("BEACON" if has_live_pos else "NONE")
	var disp_tgt := ReadoutLabels.contact_name(tid) if not tid.is_empty() else "NONE"
	_tgt_hdr.text = "▶ %s" % disp_tgt
	_tgt_hdr.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "danger" if is_hostile else "accent_amber"))

	var cpa_risk_critical := false
	var change_note := str(tr.get("track_change", ""))
	if has_live_pos:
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
		var conf := float(tr.get("confidence", 1.0 if lock_q == "LOCKED" else 0.55))
		var unc_m := float(tr.get("uncertainty_m", 0.0))
		var src_tag := " · PROBE" if str(tr.get("track_source", "")) == "RECON_PROBE" else ""
		(_kv_labels["conf"] as Label).text = ("%.0f%% (±%.0fm)%s" % [conf * 100.0, unc_m, src_tag]) if unc_m >= 5.0 else "Live · %.0f%%%s" % [conf * 100.0, src_tag]
		if lock_q == "COARSE" and change_note.is_empty():
			change_note = "Uncertain fix (±%.0f m). Pulse Active LIDAR or close range for confirmed lock & hull ID." % unc_m
	elif is_bearing_only and tr.get("bearing_unit") is Array and (tr.bearing_unit as Array).size() == 3:
		var bu: Array = tr.bearing_unit
		var brg_only := int(round(fposmod(rad_to_deg(atan2(-float(bu[1]), float(bu[0]))), 360.0))) % 360
		var elv_only := int(round(rad_to_deg(atan2(float(bu[2]), maxf(1e-4, sqrt(float(bu[0]) * float(bu[0]) + float(bu[1]) * float(bu[1])))))))
		(_kv_labels["rng"] as Label).text = "Unknown"
		(_kv_labels["cls"] as Label).text = "Unknown"
		(_kv_labels["cpa"] as Label).text = "Bearing only"
		(_kv_labels["cpa"] as Label).add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_amber"))
		(_kv_labels["alt"] as Label).text = "Unknown"
		(_kv_labels["brg"] as Label).text = "%03d° / %+02d°" % [brg_only, elv_only]
		(_kv_labels["conf"] as Label).text = "Direction only"
		if change_note.is_empty():
			change_note = "Passive directional return only. Range, speed, and hull identity remain unknown."
	elif is_lost and has_lk:
		var lka: Array = tr.last_known_pos_m
		var lkp := Vector3(float(lka[0]), float(lka[1]), float(lka[2]))
		var rp_lk := lkp - sp
		var brg_lk := int(round(fposmod(rad_to_deg(atan2(-rp_lk.y, rp_lk.x)), 360.0))) % 360
		var elv_lk := int(round(rad_to_deg(atan2(rp_lk.z, maxf(1.0, sqrt(rp_lk.x * rp_lk.x + rp_lk.y * rp_lk.y))))))
		var age_s := maxf(0.0, float(cur_tick - int(tr.get("last_seen_tick", cur_tick))) / 60.0)
		(_kv_labels["rng"] as Label).text = "Unknown (was %s)" % ("%.1f km" % (rp_lk.length() / 1000.0) if rp_lk.length() >= 1000.0 else "%.0f m" % rp_lk.length())
		(_kv_labels["cls"] as Label).text = "Unknown"
		(_kv_labels["cpa"] as Label).text = "Stale"
		(_kv_labels["alt"] as Label).text = "Was %+.0f m" % rp_lk.z
		(_kv_labels["brg"] as Label).text = "%03d° / %+02d° (old)" % [brg_lk, elv_lk]
		(_kv_labels["conf"] as Label).text = "Last seen %.0fs ago" % age_s
		var why := str(tr.get("lost_reason", "out_of_range")).replace("_", " ")
		change_note = "Track lost (%s). Marker is frozen at last observed position — vessel may have moved." % why
	else:
		for rk in ["rng", "cls", "cpa", "alt", "brg", "conf"]:
			(_kv_labels[rk] as Label).text = "—"

	if _change_lbl != null:
		_change_lbl.visible = not change_note.is_empty()
		_change_lbl.text = change_note

	if _state_lbl != null:
		var st_txt := "○ NO CONTACT SELECTED"
		var st_tok := "muted"
		if _disconnected:
			st_txt = "⚠ LINK DISCONNECTED · FROZEN"
			st_tok = "alert_red"
		elif _telemetry_stale:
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
		elif is_lost and has_lk:
			var age_s2 := maxf(0.0, float(cur_tick - int(tr.get("last_seen_tick", cur_tick))) / 60.0)
			st_txt = "✕ TRACK LOST · LAST KNOWN (%.0fs AGO)" % age_s2
			st_tok = "accent_amber"
		elif cpa_risk_critical:
			st_txt = "◈ CPA COLLISION RISK · %s" % ("HOSTILE" if is_hostile else lock_q)
			st_tok = "alert_red"
		elif lock_q == "COARSE":
			st_txt = "◌ COARSE TRACK · UNCERTAIN"
			st_tok = "accent_amber"
		else:
			var hull_tag := ""
			if tr.get("hull_id") != null and not str(tr.get("hull_id", "")).is_empty():
				hull_tag = " · %s" % ReadoutLabels.text(str(tr["hull_id"]))
			st_txt = "● LOCKED · %s%s" % ["HOSTILE" if is_hostile else "CONFIRMED", hull_tag]
			st_tok = "danger" if is_hostile else "accent_green"
		_state_lbl.text = st_txt
		_state_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, st_tok))

	_update_nav_and_pin_kv()


func _update_nav_and_pin_kv() -> void:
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


func _refresh_actions() -> void:
	if _actions_box == null or _last_snapshot.is_empty():
		return
	var tac_ok := _can_tactical_ops() and not _telemetry_stale and not _disconnected
	var helm_ok := _can_helm() and not _telemetry_stale and not _disconnected
	var any_seat := not _held_seats().is_empty() and not _telemetry_stale and not _disconnected

	if _pin_btn != null:
		_pin_btn.disabled = not any_seat
	if _clr_pin_btn != null:
		_clr_pin_btn.disabled = not any_seat

	if tac_ok and helm_ok:
		_actions_hdr.text = "HELM + TACTICAL CONTROLS"
		_actions_note.text = "Authorised for sensors, defences, fire control, and course staging."
	elif tac_ok:
		_actions_hdr.text = "TACTICAL & SENSOR CONTROLS"
		_actions_note.text = "Authorised for sensors, fire control, and point defence. Helm remains separate."
	elif helm_ok:
		_actions_hdr.text = "HELM NAVIGATION CONTROLS"
		_actions_note.text = "Camera exploration is free. Stage course explicitly below; Tactical actions require Ops/Tactical seat."
	else:
		_actions_hdr.text = "VIEW-ONLY CIC ACCESS"
		_actions_note.text = "Full camera & inspection freedom. Claim Tactical/Ops or Helm to send ship commands."

	var tracks: Dictionary = _last_snapshot.get("tracks", {})
	var sel_tr: Dictionary = tracks.get(_selected_target_id, {}) if (not _selected_target_id.is_empty() and tracks.has(_selected_target_id)) else {}
	var sel_lockable := not sel_tr.is_empty() and not bool(sel_tr.get("lost", false)) and not bool(sel_tr.get("bearing_only", false)) and _selected_flare_id.is_empty()
	var ping_cd := int(_last_snapshot.get("sensor_ping_cooldown_ticks", 0))
	var ping_act := int(_last_snapshot.get("sensor_ping_ticks", 0))
	var cap_mj := float(_last_snapshot.get("pd_capacitor_mj", 0.0))
	var s_mode := str(_last_snapshot.get("sensor_mode", "PASSIVE")).to_upper()
	var pdc_d: Dictionary = _last_snapshot.get("pdc", {}) if _last_snapshot.get("pdc") is Dictionary else {}
	var pdc_m := str(pdc_d.get("mode", _last_snapshot.get("pdc_mode", "HOLD"))).to_upper()
	var cm_ammo := int(_last_snapshot.get("cm_ammo", 0))
	var pd_ammo := int(_last_snapshot.get("pd_ammo", 0))
	var prb_ammo := int(_last_snapshot.get("probe_ammo", 0))
	var probes_arr: Array = _last_snapshot.get("probes", []) if _last_snapshot.get("probes") is Array else []
	var has_pulse_ready := false
	for pv in probes_arr:
		if pv is Dictionary and not bool((pv as Dictionary).get("pulse_used", false)):
			has_pulse_ready = true
			break
	var ord_fam := str(_last_snapshot.get("ordnance_family", "")).to_lower()
	var ord_ammo := int(_last_snapshot.get("ordnance_ammo", 0))
	var trp_ammo := int(_last_snapshot.get("torpedo_ammo", 0))
	var trp_cap := int(_last_snapshot.get("torpedo_ammo_cap", 0))
	var rg_ammo := int(_last_snapshot.get("railgun_ammo", 0))
	var rg_cap := int(_last_snapshot.get("railgun_ammo_cap", 0))
	var jam_on := bool(_last_snapshot.get("jammer_enabled", false))
	var fc_v: Variant = _last_snapshot.get("fire_control")
	var fc_state := str((fc_v as Dictionary).get("state", "IDLE")).to_upper() if fc_v is Dictionary else "IDLE"
	var fc_locked := fc_state == "LOCKED"
	var fc_prog := float((fc_v as Dictionary).get("progress", 0.0)) if fc_v is Dictionary else 0.0
	var threats_arr: Array = _last_snapshot.get("threats", []) if _last_snapshot.get("threats") is Array else []
	var hp_d: Dictionary = _last_snapshot.get("hardpoints", {}) if _last_snapshot.get("hardpoints") is Dictionary else {}
	var has_rail := int(hp_d.get("railguns", 1 if rg_cap > 0 else 0)) > 0 or rg_cap > 0 or rg_ammo > 0
	var has_torp := int(hp_d.get("torpedo_tubes", 1 if trp_cap > 0 else 0)) > 0 or trp_cap > 0 or trp_ammo > 0
	var is_rocket_pod := ord_fam == "rocket"
	var msl_ammo := ord_ammo if ord_fam == "missile" else trp_ammo
	var rar_v: Variant = _last_snapshot.get("rail_align_request")
	var rar_active := rar_v is Dictionary
	var seat_owners_d: Dictionary = _last_snapshot.get("seat_owners", {}) if _last_snapshot.get("seat_owners") is Dictionary else {}
	var my_sess := str(_last_snapshot.get("session", ""))
	var helm_owner := str(seat_owners_d.get("helm", "")) if seat_owners_d.get("helm") != null else ""
	var other_human_helm := (not helm_owner.is_empty()) and (not my_sess.is_empty()) and (helm_owner != my_sess)
	var bore_tid_v: Variant = _last_snapshot.get("boresight_target_id")
	var bore_aligned := bool(_last_snapshot.get("boresight_aligned", false))
	var bore_prec := bool(_last_snapshot.get("boresight_precision", false))
	var bore_err := float(_last_snapshot.get("boresight_err_deg", 99.0)) if _last_snapshot.get("boresight_err_deg") != null else 99.0

	var b_ping: Button = _act_btns["ping"]
	b_ping.text = "LIDAR %.1fs" % (float(ping_act) / 60.0) if ping_act > 0 else ("LIDAR CD %.0fs" % (float(ping_cd) / 60.0) if ping_cd > 0 else "LIDAR Ping")
	b_ping.disabled = (not tac_ok) or ping_cd > 0 or cap_mj < 1.0

	var b_sm: Button = _act_btns["sensor_mode"]
	b_sm.text = "Sensors: %s" % s_mode.capitalize()
	b_sm.disabled = not tac_ok

	var b_prb: Button = _act_btns["probe"]
	b_prb.text = "Launch Probe (%d)" % prb_ammo
	b_prb.disabled = (not tac_ok) or prb_ammo <= 0 or cap_mj < 0.4

	var b_pprb: Button = _act_btns["pulse_probe"]
	b_pprb.text = "Pulse Probe (%d)" % probes_arr.size() if not probes_arr.is_empty() else "Pulse Probe"
	b_pprb.disabled = (not tac_ok) or (not has_pulse_ready)

	var b_jam: Button = _act_btns["jammer"]
	b_jam.text = "Jammer: ON" if jam_on else "Jammer: Off"
	b_jam.disabled = not tac_ok
	b_jam.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_amber" if jam_on else "muted"))

	var b_lock: Button = _act_btns["lock"]
	if fc_state == "ACQUIRING":
		b_lock.text = "Acquiring Lock %d%%" % int(round(fc_prog * 100.0))
	elif fc_locked and sel_lockable and str((fc_v as Dictionary).get("target_id", "")) == _selected_target_id:
		b_lock.text = "SOLID LOCK · %s" % ReadoutLabels.contact_name(_selected_target_id)
	else:
		b_lock.text = "Lock: %s" % ReadoutLabels.contact_name(_selected_target_id) if sel_lockable else "Designate Lock"
	b_lock.disabled = (not tac_ok) or (not sel_lockable)
	b_lock.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_green" if fc_locked else ("accent_amber" if fc_state == "ACQUIRING" else "ink")))

	# Subsystem aim pills + live LOCKED target subsystem health readout
	var cur_sub_v: Variant = _last_snapshot.get("target_subsystem")
	var cur_sub := str(cur_sub_v).to_lower() if (cur_sub_v != null and not str(cur_sub_v).is_empty()) else "auto"
	for sk in _sub_btns:
		var sb: Button = _sub_btns[sk]
		sb.disabled = not tac_ok
		sb.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_amber" if sk == cur_sub else "muted"))
	if _tgt_subs_lbl != null:
		var subs_v: Variant = sel_tr.get("subsystems")
		if sel_lockable and str(sel_tr.get("lock_quality", "")).to_upper() == "LOCKED" and subs_v is Dictionary and not (subs_v as Dictionary).is_empty():
			var sd: Dictionary = subs_v
			var parts: Array[String] = []
			for pair in [["drive_a", "DRV"], ["reactor", "RCT"], ["pd_turret", "PDC"], ["sensors", "SEN"]]:
				var pk := str(pair[0])
				if sd.has(pk) and sd[pk] is Dictionary:
					var hp_pct := int(round(float((sd[pk] as Dictionary).get("health", 1.0)) * 100.0))
					parts.push_back("%s %d%%" % [str(pair[1]), hp_pct])
			_tgt_subs_lbl.visible = not parts.is_empty()
			_tgt_subs_lbl.text = "TGT SUBS: " + " · ".join(parts)
		else:
			_tgt_subs_lbl.visible = false

	var b_scnt: Button = _act_btns["salvo_cnt"]
	b_scnt.text = "Salvo: %d×" % _salvo_size
	b_scnt.disabled = not tac_ok

	var b_salvo: Button = _act_btns["salvo"]
	b_salvo.text = "Missiles (%d)" % msl_ammo if ord_fam == "missile" else "Salvo (%d)" % msl_ammo
	b_salvo.disabled = (not tac_ok) or (not fc_locked) or msl_ammo <= 0

	var b_torp: Button = _act_btns["torp"]
	if is_rocket_pod:
		b_torp.visible = true
		b_torp.text = "Rockets (%d)" % ord_ammo
		b_torp.disabled = (not tac_ok) or ord_ammo <= 0
	else:
		b_torp.visible = has_torp
		b_torp.text = "Torpedo (%d)" % trp_ammo
		b_torp.disabled = (not tac_ok) or (not sel_lockable) or trp_ammo <= 0 or cap_mj < 1.5

	var b_rfire: Button = _act_btns["rail_fire"]
	b_rfire.visible = has_rail
	b_rfire.text = "Fire Rail (%d)" % rg_ammo
	b_rfire.disabled = (not tac_ok) or rg_ammo <= 0 or cap_mj < 2.5

	if _bore_status_lbl != null:
		_bore_status_lbl.visible = has_rail
		if rar_active:
			var rar_d: Dictionary = rar_v
			var rar_m := str(rar_d.get("mode", "AUTO_SLEW"))
			if bore_aligned:
				_bore_status_lbl.text = "RAIL: ALIGNED %.1f°%s" % [bore_err, " [PREC]" if bore_prec else ""]
				_bore_status_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_green"))
			elif rar_m == "HELM_CUE":
				_bore_status_lbl.text = "RAIL: HELM CUE SENT (%.1f°)" % bore_err
				_bore_status_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_amber"))
			else:
				_bore_status_lbl.text = "RAIL: AUTO-ALIGNING (%.1f°)" % bore_err
				_bore_status_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_cyan"))
		elif bore_tid_v != null and bore_aligned:
			_bore_status_lbl.text = "RAIL: ALIGNED %.1f°%s" % [bore_err, " [PREC]" if bore_prec else ""]
			_bore_status_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_green"))
		elif bore_tid_v != null:
			_bore_status_lbl.text = "RAIL: OFF-AXIS %.1f°" % bore_err
			_bore_status_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_amber"))
		else:
			_bore_status_lbl.text = "RAIL BORESIGHT: STANDING BY"
			_bore_status_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "muted"))

	var b_ralign: Button = _act_btns["rail_align"]
	b_ralign.visible = has_rail
	if rar_active:
		b_ralign.text = "Cancel Rail Align"
		b_ralign.disabled = not tac_ok
	elif other_human_helm:
		b_ralign.text = "Req Helm Align (%d)" % rg_ammo
		b_ralign.disabled = (not tac_ok) or (not sel_lockable) or rg_ammo <= 0
	else:
		b_ralign.text = "Align & Fire Rail (%d)" % rg_ammo
		b_ralign.disabled = (not tac_ok) or (not sel_lockable) or rg_ammo <= 0 or cap_mj < 2.5

	var b_pdc: Button = _act_btns["pdc_mode"]
	b_pdc.text = "PDC: %s" % pdc_m.capitalize()
	b_pdc.disabled = not tac_ok

	var b_pprio: Button = _act_btns["pdc_prio"]
	var cur_prio := str(pdc_d.get("priority_target_id", ""))
	b_pprio.text = "PDC Prio: %s" % cur_prio.to_upper() if not cur_prio.is_empty() else "PDC Priority"
	b_pprio.disabled = (not tac_ok) or threats_arr.is_empty()

	var b_burst: Button = _act_btns["pdc_burst"]
	b_burst.text = "PDC Burst (%d)" % pd_ammo
	b_burst.disabled = (not tac_ok) or pd_ammo < 2 or cap_mj < 1.2

	var b_cm: Button = _act_btns["decoy"]
	b_cm.text = "Decoy (%d)" % cm_ammo
	b_cm.disabled = (not tac_ok) or cm_ammo <= 0

	var b_plot: Button = _act_btns["plot_sel"]
	b_plot.visible = "helm" in _enabled_seats()
	b_plot.text = "Stage Course"
	b_plot.disabled = (not helm_ok) or (not sel_lockable and not _selected_point_valid)


func _trigger_station_action(akey: String) -> void:
	if _telemetry_stale or _disconnected:
		return
	if akey.begins_with("sub_"):
		if _can_tactical_ops():
			var sub_k := akey.substr(4)
			ops_action_requested.emit("target_subsystem", {"subsystem": sub_k})
		return
	match akey:
		"ping":
			if _can_tactical_ops():
				ops_action_requested.emit("sensor_ping", {})
		"sensor_mode":
			if _can_tactical_ops():
				var cur_m := str(_last_snapshot.get("sensor_mode", "PASSIVE")).to_upper()
				ops_action_requested.emit("sensor_mode", {"mode": "ACTIVE" if cur_m == "PASSIVE" else "PASSIVE"})
		"probe":
			if _can_tactical_ops():
				var pp: Dictionary = {}
				if not _selected_flare_id.is_empty():
					pp["flare_id"] = _selected_flare_id
				elif not _selected_target_id.is_empty():
					pp["target_id"] = _selected_target_id
				elif _selected_point_valid:
					pp["point_m"] = [_selected_point_sim.x, _selected_point_sim.y, _selected_point_sim.z]
				ops_action_requested.emit("launch_probe", pp)
		"pulse_probe":
			if _can_tactical_ops():
				ops_action_requested.emit("pulse_probe", {})
		"jammer":
			if _can_tactical_ops():
				ops_action_requested.emit("set_jammer", {"enabled": not bool(_last_snapshot.get("jammer_enabled", false))})
		"lock":
			if _can_tactical_ops() and not _selected_target_id.is_empty():
				ops_action_requested.emit("designate", {"target_id": _selected_target_id})
		"salvo_cnt":
			_salvo_size = 2 if _salvo_size == 1 else (4 if _salvo_size == 2 else 1)
			_refresh_actions()
		"salvo":
			if _can_tactical_ops():
				var sp: Dictionary = {"count": _salvo_size}
				if not _selected_target_id.is_empty():
					sp["target_id"] = _selected_target_id
				ops_action_requested.emit("launch_salvo", sp)
		"torp":
			if _can_tactical_ops():
				var ord_fam2 := str(_last_snapshot.get("ordnance_family", "")).to_lower()
				if ord_fam2 == "rocket":
					ops_action_requested.emit("launch_ordnance", {"target_id": _selected_target_id})
				else:
					ops_action_requested.emit("launch_torpedo", {"target_id": _selected_target_id})
		"rail_fire":
			if _can_tactical_ops():
				ops_action_requested.emit("fire_forward", {})
		"rail_align":
			if _can_tactical_ops():
				if _last_snapshot.get("rail_align_request") is Dictionary:
					ops_action_requested.emit("cancel_rail_align", {})
				else:
					var seat_o: Dictionary = _last_snapshot.get("seat_owners", {}) if _last_snapshot.get("seat_owners") is Dictionary else {}
					var my_s := str(_last_snapshot.get("session", ""))
					var h_own := str(seat_o.get("helm", "")) if seat_o.get("helm") != null else ""
					var other_h := (not h_own.is_empty()) and (not my_s.is_empty()) and (h_own != my_s)
					var rp: Dictionary = {"auto_fire": not other_h}
					if not _selected_target_id.is_empty():
						rp["target_id"] = _selected_target_id
					ops_action_requested.emit("request_rail_align", rp)
		"pdc_mode":
			if _can_tactical_ops():
				var pdc_d2: Dictionary = _last_snapshot.get("pdc", {}) if _last_snapshot.get("pdc") is Dictionary else {}
				var cur_p := str(pdc_d2.get("mode", _last_snapshot.get("pdc_mode", "HOLD"))).to_upper()
				var nxt := "INTERCEPT" if cur_p == "HOLD" else ("BOTH" if cur_p == "INTERCEPT" else "HOLD")
				ops_action_requested.emit("set_pdc_mode", {"mode": nxt})
		"pdc_prio":
			if _can_tactical_ops():
				var ths: Array = _last_snapshot.get("threats", []) if _last_snapshot.get("threats") is Array else []
				if not ths.is_empty() and ths[0] is Dictionary:
					ops_action_requested.emit("pdc_priority", {"target_id": str((ths[0] as Dictionary).get("id", ""))})
		"pdc_burst":
			if _can_tactical_ops():
				ops_action_requested.emit("pdc_burst", {})
		"decoy":
			if _can_tactical_ops():
				ops_action_requested.emit("launch_countermeasure", {})
		"plot_sel":
			if _can_helm():
				var tracks: Dictionary = _last_snapshot.get("tracks", {})
				if not _selected_target_id.is_empty() and tracks.has(_selected_target_id):
					var tr: Dictionary = tracks[_selected_target_id]
					if not bool(tr.get("lost", false)) and tr.get("position_m") is Array and (tr.position_m as Array).size() == 3:
						var pa: Array = tr.position_m
						course_coord_picked.emit(Vector3(float(pa[0]), float(pa[1]), float(pa[2])), false)
						return
				if _selected_point_valid:
					course_coord_picked.emit(_selected_point_sim, false)


func _humanize_alert_text(raw: String) -> String:
	var out := raw
	for k in [
		["corsair_raider", "Corsair Raider"],
		["jackal_skiff", "Jackal Skiff"],
		["valkyrie_relay", "Valkyrie Relay"],
		["shadow_probe_01", "Shadow Probe 01"],
		["drone_target_alpha", "Drone Alpha"],
		["Drone Target Alpha", "Drone Alpha"],
		["vesper_freighter", "Freighter Vesper"],
		["belt_torch_01", "Belt Torch 01"],
		["drone_bravo", "Drone Bravo"],
		["hulk_charlie", "Hulk Charlie"],
		["raider_delta", "Raider Delta"],
		["ambush_raider_01", "Ambush Raider"],
		["ambush_skiff_02", "Ambush Skiff"],
		["ceres_ridge_rock", "Ceres Ridge Asteroid"],
		["DRIVE_A", "Drive A"],
		["DRIVE_B", "Drive B"],
		["(HUD TIER 5)", "(full instruments)"],
		["(HUD TIER 4)", "(navigation instruments)"],
	]:
		out = out.replace(str(k[0]), str(k[1]))
	return out


func _refresh_alerts_and_history() -> void:
	if _alert_box == null or _alert_hdr == null or _alert_lbl == null:
		return
	var alerts_v: Variant = _last_snapshot.get("alerts", [])
	var all_alerts: Array = alerts_v if alerts_v is Array else []
	var unread: Array = []
	for a in all_alerts:
		if a is Dictionary and not bool((a as Dictionary).get("acked", false)):
			unread.push_back(a)

	var top_id := str((unread[unread.size() - 1] as Dictionary).get("id", "")) if not unread.is_empty() else "none"
	var top_txt_raw := str((unread[unread.size() - 1] as Dictionary).get("text", "")) if not unread.is_empty() else ""
	var box_sig := "%d|%s|%s|%s" % [unread.size(), top_id, top_txt_raw, palette_mode]
	if box_sig != _alert_box_sig:
		_alert_box_sig = box_sig
		if _alert_ack_btn != null:
			_alert_ack_btn.visible = not unread.is_empty()
		if unread.is_empty():
			_alert_box.add_theme_stylebox_override("panel", _make_solid_style(Color(0.024, 0.038, 0.064, 0.96), Color(0.22, 0.34, 0.48, 0.70), 1, 8))
			_alert_hdr.text = "LATEST ALERT"
			_alert_hdr.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "muted"))
			_alert_lbl.text = "All clear · no unread alerts"
			_alert_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "muted"))
		else:
			var top_al: Dictionary = unread[unread.size() - 1]
			var sev := str(top_al.get("severity", "INFO")).to_upper()
			var is_urg := sev in ["WARNING", "CRITICAL", "ERROR"]
			var ak := "danger" if is_urg else "accent_amber"
			_alert_box.add_theme_stylebox_override("panel", _make_solid_style(Color(0.07, 0.025, 0.035, 0.96) if is_urg else Color(0.06, 0.045, 0.020, 0.96), ExpanseTokens.color(palette_mode, ak), 2, 8))
			_alert_hdr.text = "⚠ LATEST ALERT (%d UNREAD)" % unread.size()
			_alert_hdr.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, ak))
			_alert_lbl.text = _humanize_alert_text(str(top_al.get("text", ReadoutLabels.text(top_al.get("code", "Alert")))))
			_alert_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "ink"))

	# Compact 5-item prioritised recent change feed
	var hist_sig := "%d" % all_alerts.size()
	var recent: Array = all_alerts.slice(maxi(0, all_alerts.size() - 5), all_alerts.size())
	recent.reverse()
	for r in recent:
		if r is Dictionary:
			hist_sig += "|" + str((r as Dictionary).get("id", "")) + ":" + str((r as Dictionary).get("acked", false))
	if hist_sig == _history_last_sig:
		return
	_history_last_sig = hist_sig
	for ch in _history_box.get_children():
		ch.queue_free()
	var fsz := clampi(roundi(10.5 * clampf(ui_font_scale, 0.9, 1.32)), 10, 14)
	if recent.is_empty():
		var empty_h := Label.new()
		empty_h.text = "No tactical changes logged yet."
		empty_h.add_theme_font_size_override("font_size", fsz)
		empty_h.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "muted"))
		_history_box.add_child(empty_h)
		return
	var cur_t := int(_last_snapshot.get("tick", 0))
	for item in recent:
		if not (item is Dictionary):
			continue
		var d: Dictionary = item
		var sev_s := str(d.get("severity", "INFO")).to_upper()
		var age_s := maxf(0.0, float(cur_t - int(d.get("tick", cur_t))) / 60.0)
		var l := Label.new()
		l.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
		l.text = "• [%.0fs] %s" % [age_s, _humanize_alert_text(str(d.get("text", d.get("code", ""))))]
		l.add_theme_font_override("font", ExpanseTheme.mono_font())
		l.add_theme_font_size_override("font_size", fsz)
		var tok := "danger" if sev_s in ["WARNING", "CRITICAL", "ERROR"] else ("accent_amber" if not bool(d.get("acked", false)) else "muted")
		l.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, tok))
		_history_box.add_child(l)


func _find_flare(fid: String) -> Dictionary:
	var flares_v: Variant = _last_snapshot.get("thermal_flares", [])
	if flares_v is Array:
		for fl in (flares_v as Array):
			if fl is Dictionary and str((fl as Dictionary).get("id", "")) == fid:
				return fl as Dictionary
	return {}


func _sync_bar_highlights() -> void:
	if holotable == null:
		return
	var act_c := ExpanseTokens.color(palette_mode, "accent_teal")
	var mut_c := ExpanseTokens.color(palette_mode, "muted")
	var cur_f: String = holotable.reference_frame()
	for fn in _frame_btns:
		(_frame_btns[fn] as Button).add_theme_color_override("font_color", act_c if fn == cur_f else mut_c)
	var cur_v: String = "ORBIT" if holotable._custom_cam else str(CicScene3D.VIEW_MODES[holotable.view_idx])
	for vn in _view_btns:
		(_view_btns[vn] as Button).add_theme_color_override("font_color", act_c if vn == cur_v else mut_c)
	for lk in _layer_btns:
		var on := _layer_enabled(lk)
		(_layer_btns[lk] as Button).add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_green") if on else mut_c)
	if _contacts_toggle_btn != null:
		_contacts_toggle_btn.add_theme_color_override("font_color", act_c if _left_rail_open else mut_c)
	if _help_btn != null and _help_card != null:
		_help_btn.add_theme_color_override("font_color", act_c if _help_card.visible else mut_c)
	if orbital_panel != null and orbital_panel.has_method("get_workspace_view_mode"):
		var ovm := str(orbital_panel.get_workspace_view_mode())
		for pair_om in [[_orb_split_btn, "SPLIT"], [_orb_planner_btn, "PLANNER"], [_orb_market_btn, "MARKET"]]:
			var ob_btn: Button = pair_om[0]
			if ob_btn != null:
				ob_btn.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_green") if ovm == str(pair_om[1]) else mut_c)


func emit_pin_for_current_target() -> void:
	if _last_snapshot.has("held_seats") and _held_seats().is_empty():
		return
	var tracks: Dictionary = _last_snapshot.get("tracks", {})
	var tid := _selected_target_id
	if not tid.is_empty() and tracks.has(tid):
		var tr: Dictionary = tracks[tid]
		if not bool(tr.get("lost", false)) and not bool(tr.get("bearing_only", false)):
			var is_hostile: bool = bool(tr.get("hostile", false))
			cic_pin_requested.emit({
				"action": "add",
				"kind": "THREAT" if is_hostile else "WAYPOINT",
				"target_id": tid,
				"label": tid.to_upper(),
			})
			return
	if _selected_point_valid:
		cic_pin_requested.emit({
			"action": "add",
			"kind": "WAYPOINT",
			"position_m": [_selected_point_sim.x, _selected_point_sim.y, _selected_point_sim.z],
			"label": "MARK",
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


func set_orbital_view_enabled(enabled: bool) -> void:
	_orbital_view_active = enabled
	if _tactical_body != null:
		_tactical_body.visible = not enabled
	if orbital_panel != null and is_ancestor_of(orbital_panel):
		orbital_panel.visible = enabled
		if orbital_panel.has_method("apply_scale"):
			orbital_panel.apply_scale(ui_font_scale)
	if _orbital_toggle_btn != null:
		_orbital_toggle_btn.text = "TACTICAL 3D" if enabled else "ORBITAL / SOL"
	for ob_m in [_orb_split_btn, _orb_planner_btn, _orb_market_btn]:
		if ob_m != null:
			(ob_m as Control).visible = enabled
	if _persistent_mode:
		for ctrl in [_focus_pill, _recenter_btn, _contacts_toggle_btn, _help_btn]:
			if ctrl != null:
				(ctrl as Control).visible = not enabled
		if _title_lbl != null:
			_title_lbl.text = "PERSISTENT UNIVERSE" if enabled else "PERSISTENT CIC 3D"
	orbital_mode_changed.emit(enabled)


func set_persistent_mode(enabled: bool) -> void:
	_persistent_mode = enabled
	if _exit_btn != null:
		_exit_btn.text = "← MAIN MENU" if enabled else "← COCKPIT [\\]"
		_exit_btn.tooltip_text = (
			"Disconnect view and return to Main Menu (persistent server stays running)"
			if enabled else
			"Return to cockpit view without changing seats or ship controls [\\ or Esc]"
		)
	if _title_lbl != null:
		_title_lbl.text = "PERSISTENT UNIVERSE" if enabled else "CIC"
	if _bridge_btn != null:
		_bridge_btn.visible = enabled
	if _orbital_toggle_btn != null:
		_orbital_toggle_btn.visible = true
	for ctrl in [_focus_pill, _recenter_btn, _contacts_toggle_btn, _help_btn]:
		if ctrl != null:
			(ctrl as Control).visible = not enabled
	if enabled:
		set_orbital_view_enabled(true)
	else:
		_pending_orbital_snapshot = null
		if _role_pill != null:
			_role_pill.text = "OBSERVER · VIEW ONLY"
		if _own_status_lbl != null:
			_own_status_lbl.text = "HDG 000° · SPD 0 m/s · SEN PASSIVE"


func update_persistent_header(role_text: String, status_text: String) -> void:
	if _role_pill != null and not role_text.is_empty():
		_role_pill.text = role_text
	if _own_status_lbl != null and not status_text.is_empty():
		_own_status_lbl.text = status_text


func update_orbital_snapshot(snapshot: Dictionary) -> void:
	_pending_orbital_snapshot = snapshot
	_apply_pending_orbital_snapshot()


func _apply_pending_orbital_snapshot() -> void:
	if _pending_orbital_snapshot == null or orbital_panel == null:
		return
	# A reparented mobile workspace follows its own drawer lifecycle.
	if is_ancestor_of(orbital_panel) and not orbital_panel.is_visible_in_tree():
		return
	var snapshot: Dictionary = _pending_orbital_snapshot
	_pending_orbital_snapshot = null
	orbital_panel.set_orbital_snapshot(snapshot)
