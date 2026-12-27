extends CanvasLayer
class_name MobilePuHud
## Landscape-first Android 3D PU Companion HUD (Track H · G-03, ADR-162).
## Provides user://pu_mobile.cfg persistence, notch safe-area insets, touch orbit/pinch/double-tap
## gestures, scaled >= 44×44 px thumb clusters, and compact slide-out ORBITAL/TRADE/MINING/CRISES/CONNECT drawers.

const DEFAULT_CFG_PATH := "user://pu_mobile.cfg"
const ReadoutLabels = preload("res://readout_labels.gd")
const ExpanseTheme = preload("res://theme/expanse_theme.gd")

signal connect_requested(server_url: String, token: String, ship_id: String)
signal disconnect_requested()
signal open_menu_requested()
signal action_requested(action_id: String, payload: Dictionary)

var _cfg_path := DEFAULT_CFG_PATH
var _safe_margin_override := Vector4(-1.0, -1.0, -1.0, -1.0) # L, T, R, B
var _viewport_size_override := Vector2.ZERO
var _active := false
var _pu_client: Node
var _flight_view: Node3D
var _open_drawer := ""
var _selected_pdc := "HOLD"
var _last_snapshot: Dictionary = {}
var _last_orbital: Dictionary = {}
var _last_pose: Dictionary = {}

var _root: Control
var _top_bar: HBoxContainer
var _conn_lbl: Label
var _voyage_lbl: Label
var _helm_btn: Button
var _left_cluster: GridContainer
var _right_cluster: GridContainer
var _drawer_panel: PanelContainer
var _drawer_title: Label
var _drawer_body: VBoxContainer
var _connect_modal: PanelContainer
var _url_edit: LineEdit
var _tok_edit: LineEdit
var _ship_edit: LineEdit
var _invite_edit: LineEdit
var _connect_status: Label
var _drawer_btns: Dictionary = {}
var _thumb_buttons: Array[Button] = []

# Touch gesture tracking
var _active_touches: Dictionary = {}
var _prev_pinch_dist := -1.0
var _last_tap_ms := 0
var _last_tap_pos := Vector2.ZERO


func _ready() -> void:
	layer = 18
	_build_ui()
	visible = _active
	var vp := get_viewport()
	if vp != null:
		vp.size_changed.connect(_relayout)
	_relayout()


func set_config_path_override(path: String) -> void:
	_cfg_path = path if not path.is_empty() else DEFAULT_CFG_PATH


func set_safe_inset_override(left_px: float, top_px: float, right_px: float, bottom_px: float) -> void:
	_safe_margin_override = Vector4(left_px, top_px, right_px, bottom_px)
	_relayout()


func set_viewport_size_override(sz: Vector2) -> void:
	_viewport_size_override = sz
	_relayout()


func bind(pu_client: Node, flight_view: Node3D) -> void:
	_pu_client = pu_client
	_flight_view = flight_view


func set_active(enabled: bool, show_connect_if_empty: bool = true) -> void:
	_active = enabled
	visible = enabled
	if enabled:
		var cfg := load_mobile_config()
		if _url_edit != null and not str(cfg.get("server_url", "")).is_empty():
			_url_edit.text = str(cfg["server_url"])
		if _tok_edit != null and not str(cfg.get("account_token", "")).is_empty():
			_tok_edit.text = str(cfg["account_token"])
		if _ship_edit != null and not str(cfg.get("ship_id", "")).is_empty():
			_ship_edit.text = str(cfg["ship_id"])
		if show_connect_if_empty and (_pu_client == null or not bool(_pu_client.get("active"))):
			show_connect_screen(true)
		_relayout()


func load_mobile_config() -> Dictionary:
	var cf := ConfigFile.new()
	var err := cf.load(_cfg_path)
	if err != OK:
		return {
			"server_url": "http://192.168.193.11:8770",
			"account_token": "",
			"ship_id": "hesper_01",
			"ui_scale": 1.0,
		}
	return {
		"server_url": str(cf.get_value("connection", "server_url", "http://192.168.193.11:8770")),
		"account_token": str(cf.get_value("connection", "account_token", "")),
		"ship_id": str(cf.get_value("connection", "ship_id", "hesper_01")),
		"ui_scale": float(cf.get_value("ui", "ui_scale", 1.0)),
	}


func save_mobile_config(server_url: String, token: String, ship_id: String, ui_scale: float = 1.0) -> int:
	var cf := ConfigFile.new()
	cf.set_value("connection", "server_url", server_url.strip_edges().trim_suffix("/"))
	cf.set_value("connection", "account_token", token.strip_edges())
	cf.set_value("connection", "ship_id", ship_id.strip_edges() if not ship_id.strip_edges().is_empty() else "hesper_01")
	cf.set_value("ui", "ui_scale", clampf(ui_scale, 0.85, 1.35))
	return cf.save(_cfg_path)


func show_connect_screen(show: bool) -> void:
	if _connect_modal != null:
		_connect_modal.visible = show
	if show:
		_open_drawer = ""
		if _drawer_panel != null:
			_drawer_panel.visible = false
	_relayout()


func open_drawer(kind: String) -> void:
	var k := kind.to_upper()
	if k == "CONNECT":
		show_connect_screen(not (_connect_modal != null and _connect_modal.visible))
		return
	if _open_drawer == k:
		_open_drawer = ""
	else:
		_open_drawer = k
		if _connect_modal != null:
			_connect_modal.visible = false
	if _drawer_panel != null:
		_drawer_panel.visible = not _open_drawer.is_empty()
	for dk in _drawer_btns.keys():
		var b: Button = _drawer_btns[dk]
		b.button_pressed = (str(dk) == _open_drawer)
	_refresh_drawer()
	_relayout()


func update_snapshot(snap: Dictionary, connected: bool, status_text: String = "") -> void:
	_last_snapshot = snap
	_update_voyage_status(connected)
	if _connect_status != null and not status_text.is_empty():
		_connect_status.text = status_text
	if not _open_drawer.is_empty():
		_refresh_drawer()


func update_orbital_state(orb_snap: Dictionary) -> void:
	_last_orbital = orb_snap
	if not _open_drawer.is_empty():
		_refresh_drawer()


func _update_voyage_status(connected: bool) -> void:
	var sid := str(_last_orbital.get("ship_id", _ship_edit.text))
	var active := _pu_client != null and bool(_pu_client.active)
	var link := "LIVE" if connected else ("RECONNECTING" if active else "OFFLINE")
	var controls_ready: bool = connected and active and _pu_client.is_ws_subscribed()
	var owners: Dictionary = _last_orbital.get("seat_owners", {})
	var occupied := owners.get("helm") != null and not str(owners.get("helm", "")).is_empty()
	var holds_helm: bool = controls_ready and _pu_client.is_helm_holder()
	var armed: bool = holds_helm and _pu_client.is_armed()
	_helm_btn.text = "ARMED" if armed else ("ARM" if holds_helm else "CLAIM HELM")
	_helm_btn.disabled = not controls_ready or armed or (occupied and not holds_helm)
	var next := "Waiting for ship telemetry" if active else "Open Connect to return to your ship"
	if active and not str(_last_orbital.get("auth_error", "")).is_empty():
		link = "SIGN IN"
		next = "Open Connect to check your token"
	if connected and not _last_orbital.is_empty():
		var seconds := int(_last_orbital.get("sim_time_s", 0.0))
		var rate := float(_last_orbital.get("rate_num", 1)) / maxf(1.0, float(_last_orbital.get("rate_den", 1)))
		var clock := "Paused" if _last_orbital.get("paused", false) else String.num(rate, 2) + "×"
		var helm := "Helm armed" if armed else ("Helm held" if holds_helm else ("Helm occupied" if occupied else "Helm open"))
		next = "T+%02d:%02d:%02d · %s · %s
%s" % [
			int(seconds / 3600.0), int(seconds / 60.0) % 60, seconds % 60, clock, helm, _voyage_step(sid)]
	var title := "%s · %s" % [link, sid.to_upper()]
	if _conn_lbl.text != title:
		_conn_lbl.text = title
		_conn_lbl.add_theme_color_override("font_color", Color("62f5a8") if connected else Color("ffb275"))
	if _voyage_lbl.text != next:
		_voyage_lbl.text = next


func _voyage_step(sid: String) -> String:
	var dock := str(_last_orbital.get("docked_station_id", ""))
	var plan: Dictionary = _last_orbital.get("active_plan", {})
	var plan_status := str(plan.get("status", ""))
	var underway := plan_status in ["APPROVED", "QUEUED", "EXECUTING", "HOLDING"]
	var plan_destination := str(plan.get("dest_station_id", ""))
	for job: Dictionary in _last_orbital.get("contracts", []):
		if job.get("assigned_ship_id") != sid or str(job.get("status", "")) not in ["ACCEPTED", "IN_PROGRESS"]:
			continue
		var destination := str(job.get("dest_station_id", ""))
		var delivered := int(job.get("delivered_minor", 0))
		var step := "Plot a route to %s" % ReadoutLabels.text(destination)
		if delivered >= int(job.get("quantity_minor", 0)):
			step = "Await payout"
		elif int(job.get("loaded_minor", 0)) <= delivered:
			step = "Load freight at %s" % ReadoutLabels.text(str(job.get("source_station_id", "")))
		elif dock == destination:
			step = "Unload freight"
		elif underway and plan_destination == destination and plan.get("arrival_mode", "DOCK") == "DOCK":
			if plan_status == "HOLDING":
				step = "Transfer on hold · Open Orbital to review"
			else:
				var progress: Dictionary = plan.get("progress", {})
				var flight: Dictionary = plan.get("brachistochrone_telemetry", {})
				var phase := ReadoutLabels.text(flight.get("burn_phase", progress.get("phase", "Underway")))
				step = "To %s (%s) · Unload after docking" % [ReadoutLabels.text(destination), phase]
		return "%s · %s" % [str(job.get("title", "Freight")), step]
	if underway:
		return "Transfer to %s" % ReadoutLabels.text(str(plan.get("dest_station_id", "")))
	var opener: Dictionary = _last_orbital.get("career_opener", {})
	var step: Variant = opener.get("current_step")
	if step is Dictionary:
		return str(step.get("title", "Open Orbital to plan your route"))
	return "Open Orbital to plan your route"


func update_pose(pose: Dictionary) -> void:
	_last_pose = pose


func set_status_text(msg: String, is_error: bool = false) -> void:
	if _connect_status != null and not msg.is_empty():
		_connect_status.text = msg
		_connect_status.add_theme_color_override("font_color", Color("ff8066") if is_error else Color("b8d7ee"))


func get_thumb_buttons() -> Array[Button]:
	return _thumb_buttons


func get_drawer_rect() -> Rect2:
	if _drawer_panel == null:
		return Rect2()
	return Rect2(_drawer_panel.position, _drawer_panel.size)


func _compute_safe_insets(vp_sz: Vector2) -> Vector4:
	if _safe_margin_override.x >= 0.0:
		return _safe_margin_override
	var sa := DisplayServer.get_display_safe_area()
	var win_sz := DisplayServer.window_get_size()
	if sa.size.x <= 0 or sa.size.y <= 0 or win_sz.x <= 0 or win_sz.y <= 0:
		return Vector4(6.0, 4.0, 6.0, 4.0)
	var sx := vp_sz.x / maxf(1.0, float(win_sz.x))
	var sy := vp_sz.y / maxf(1.0, float(win_sz.y))
	var left_i := clampf(float(sa.position.x) * sx, 0.0, 80.0)
	var top_i := clampf(float(sa.position.y) * sy, 0.0, 48.0)
	var right_i := clampf(float(win_sz.x - sa.end.x) * sx, 0.0, 80.0)
	var bot_i := clampf(float(win_sz.y - sa.end.y) * sy, 0.0, 48.0)
	return Vector4(maxf(4.0, left_i), maxf(4.0, top_i), maxf(4.0, right_i), maxf(4.0, bot_i))


func _build_ui() -> void:
	_root = Control.new()
	_root.name = "MobilePuRoot"
	_root.theme = ExpanseTheme.build_theme()
	_root.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_root.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	add_child(_root)

	# Compact top bar (status + 5 drawer toggles)
	_top_bar = HBoxContainer.new()
	_top_bar.name = "MobileTopBar"
	_top_bar.add_theme_constant_override("separation", 4)
	_root.add_child(_top_bar)

	_conn_lbl = Label.new()
	_conn_lbl.name = "MobileConnLabel"
	_conn_lbl.text = "OFFLINE · HESPER_01"
	_conn_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_conn_lbl.add_theme_font_size_override("font_size", 11)
	_conn_lbl.add_theme_color_override("font_color", Color("ffb275"))
	_conn_lbl.custom_minimum_size = Vector2(110, 44)
	_conn_lbl.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
	_top_bar.add_child(_conn_lbl)

	_voyage_lbl = Label.new()
	_voyage_lbl.name = "MobileVoyageStatus"
	_voyage_lbl.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_voyage_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_voyage_lbl.add_theme_font_size_override("font_size", 13)
	_root.add_child(_voyage_lbl)

	for pair in [
		["ORBITAL", "ORBITAL"],
		["TRADE", "TRADE"],
		["MINING", "MINING"],
		["CRISES", "CRISES"],
		["CONNECT", "CONNECT"],
	]:
		var btn := _mk_touch_btn(str(pair[0]), Color("8de4dd"), Vector2(68, 44))
		btn.toggle_mode = true
		var dk := str(pair[1])
		btn.pressed.connect(func() -> void: open_drawer(dk))
		_top_bar.add_child(btn)
		_drawer_btns[dk] = btn

	var menu_btn := _mk_touch_btn("MENU", Color("cbd5e1"), Vector2(56, 44))
	menu_btn.pressed.connect(func() -> void: open_menu_requested.emit())
	_top_bar.add_child(menu_btn)

	# Left flight thumb cluster (2×4 grid, >= 44×44 px)
	_left_cluster = GridContainer.new()
	_left_cluster.name = "MobileLeftThumbCluster"
	_left_cluster.columns = 4
	_left_cluster.add_theme_constant_override("h_separation", 4)
	_left_cluster.add_theme_constant_override("v_separation", 4)
	_root.add_child(_left_cluster)

	for spec in [
		["ARM", "arm", Color("ffb275")],
		["UNDOCK", "undock", Color("8de4dd")],
		["KILL VEL", "kill_vel", Color("8de4dd")],
		["HARD FLIP", "hard_flip", Color("ff8066")],
		["ALIGN TGT", "align_target", Color("8de4dd")],
		["DOCK ALIGN", "dock_align", Color("8de4dd")],
		["LATCH", "dock_latch", Color("62f5a8")],
		["CAM", "cycle_cam", Color("cbd5e1")],
	]:
		var b := _mk_touch_btn(str(spec[0]), spec[2] as Color, Vector2(64, 46))
		b.name = "Thumb_%s" % str(spec[1])
		var aid := str(spec[1])
		b.pressed.connect(func() -> void: _dispatch_thumb(aid))
		if aid == "arm":
			_helm_btn = b
		_left_cluster.add_child(b)
		_thumb_buttons.push_back(b)

	# Right tactical & safety thumb cluster (2×4 grid, >= 44×44 px)
	_right_cluster = GridContainer.new()
	_right_cluster.name = "MobileRightThumbCluster"
	_right_cluster.columns = 4
	_right_cluster.add_theme_constant_override("h_separation", 4)
	_right_cluster.add_theme_constant_override("v_separation", 4)
	_root.add_child(_right_cluster)

	for spec in [
		["HARD CUT", "hard_cut", Color("ff4d4d")],
		["FIRE", "fire", Color("ffb275")],
		["TORP", "torp", Color("ff8066")],
		["PDC", "pdc_cycle", Color("8de4dd")],
		["SALVAGE", "salvage", Color("62f5a8")],
		["THR 0%", "thr_0", Color("cbd5e1")],
		["THR 25%", "thr_25", Color("ffb275")],
		["THR 100%", "thr_100", Color("62f5a8")],
	]:
		var b2 := _mk_touch_btn(str(spec[0]), spec[2] as Color, Vector2(64, 46))
		b2.name = "Thumb_%s" % str(spec[1])
		var aid2 := str(spec[1])
		b2.pressed.connect(func() -> void: _dispatch_thumb(aid2))
		_right_cluster.add_child(b2)
		_thumb_buttons.push_back(b2)

	# Compact slide-out right drawer (<= 46% viewport width)
	_drawer_panel = PanelContainer.new()
	_drawer_panel.name = "MobileSlideDrawer"
	_drawer_panel.mouse_filter = Control.MOUSE_FILTER_STOP
	_drawer_panel.visible = false
	var dsb := StyleBoxFlat.new()
	dsb.bg_color = Color(0.02, 0.045, 0.09, 0.94)
	dsb.border_color = Color("8de4dd")
	dsb.set_border_width_all(1)
	dsb.set_content_margin_all(8)
	_drawer_panel.add_theme_stylebox_override("panel", dsb)
	_root.add_child(_drawer_panel)

	var dv := VBoxContainer.new()
	dv.add_theme_constant_override("separation", 6)
	_drawer_panel.add_child(dv)

	var dhead := HBoxContainer.new()
	dv.add_child(dhead)
	_drawer_title = Label.new()
	_drawer_title.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_drawer_title.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_drawer_title.add_theme_font_size_override("font_size", 12)
	_drawer_title.add_theme_color_override("font_color", Color("8de4dd"))
	dhead.add_child(_drawer_title)
	var dclose := _mk_touch_btn("X", Color("ffb275"), Vector2(44, 44))
	dclose.pressed.connect(func() -> void: open_drawer(_open_drawer))
	dhead.add_child(dclose)

	var dscroll := ScrollContainer.new()
	dscroll.size_flags_vertical = Control.SIZE_EXPAND_FILL
	dscroll.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
	dv.add_child(dscroll)

	_drawer_body = VBoxContainer.new()
	_drawer_body.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_drawer_body.add_theme_constant_override("separation", 6)
	dscroll.add_child(_drawer_body)

	# Landscape PU Companion Connect Modal (user://pu_mobile.cfg)
	_connect_modal = PanelContainer.new()
	_connect_modal.name = "MobileConnectPanel"
	_connect_modal.mouse_filter = Control.MOUSE_FILTER_STOP
	_connect_modal.visible = false
	var csb := StyleBoxFlat.new()
	csb.bg_color = Color(0.02, 0.045, 0.09, 0.96)
	csb.border_color = Color("62f5a8")
	csb.set_border_width_all(1)
	csb.set_content_margin_all(10)
	_connect_modal.add_theme_stylebox_override("panel", csb)
	_root.add_child(_connect_modal)

	var cscroll := ScrollContainer.new()
	cscroll.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
	_connect_modal.add_child(cscroll)

	var cv := VBoxContainer.new()
	cv.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	cv.add_theme_constant_override("separation", 6)
	cscroll.add_child(cv)

	var ctitle := Label.new()
	ctitle.text = "PERSISTENT UNIVERSE · MOBILE CONNECT"
	ctitle.add_theme_font_override("font", ExpanseTheme.mono_bold())
	ctitle.add_theme_font_size_override("font_size", 13)
	ctitle.add_theme_color_override("font_color", Color("62f5a8"))
	cv.add_child(ctitle)

	_url_edit = LineEdit.new()
	_url_edit.placeholder_text = "http://192.168.193.11:8770"
	_url_edit.custom_minimum_size = Vector2(0, 44)
	cv.add_child(_url_edit)

	_tok_edit = LineEdit.new()
	_tok_edit.placeholder_text = "Account Bearer Token"
	_tok_edit.secret = true
	_tok_edit.custom_minimum_size = Vector2(0, 44)
	cv.add_child(_tok_edit)

	_ship_edit = LineEdit.new()
	_ship_edit.placeholder_text = "Ship ID (hesper_01)"
	_ship_edit.text = "hesper_01"
	_ship_edit.custom_minimum_size = Vector2(0, 44)
	cv.add_child(_ship_edit)

	_invite_edit = LineEdit.new()
	_invite_edit.placeholder_text = "Optional Invite Code"
	_invite_edit.custom_minimum_size = Vector2(0, 44)
	cv.add_child(_invite_edit)

	_connect_status = Label.new()
	_connect_status.text = "Enter ZeroTier server URL & token, then tap CONNECT."
	_connect_status.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_connect_status.add_theme_font_size_override("font_size", 11)
	_connect_status.add_theme_color_override("font_color", Color("b8d7ee"))
	cv.add_child(_connect_status)

	var crow := HBoxContainer.new()
	crow.add_theme_constant_override("separation", 6)
	cv.add_child(crow)
	var go_btn := _mk_touch_btn("CONNECT PU", Color("62f5a8"), Vector2(110, 44))
	go_btn.name = "ConnectPuButton"
	go_btn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	go_btn.pressed.connect(func() -> void:
		var u := _url_edit.text.strip_edges().trim_suffix("/")
		var t := _tok_edit.text.strip_edges()
		var s := _ship_edit.text.strip_edges()
		save_mobile_config(u, t, s)
		show_connect_screen(false)
		connect_requested.emit(u, t, s if not s.is_empty() else "hesper_01")
	)
	crow.add_child(go_btn)
	var disc_btn := _mk_touch_btn("DISCONNECT", Color("ffb275"), Vector2(96, 44))
	disc_btn.name = "DisconnectPuButton"
	disc_btn.pressed.connect(func() -> void:
		disconnect_requested.emit()
	)
	crow.add_child(disc_btn)
	var close_btn := _mk_touch_btn("CLOSE", Color("cbd5e1"), Vector2(72, 44))
	close_btn.pressed.connect(func() -> void: show_connect_screen(false))
	crow.add_child(close_btn)


func _mk_touch_btn(txt: String, col: Color, min_sz: Vector2) -> Button:
	var b := Button.new()
	b.text = txt
	b.custom_minimum_size = Vector2(maxf(44.0, min_sz.x), maxf(44.0, min_sz.y))
	b.add_theme_font_override("font", ExpanseTheme.mono_bold())
	b.add_theme_font_size_override("font_size", 10)
	b.add_theme_color_override("font_color", col)
	return b


func _relayout() -> void:
	if _root == null:
		return
	var vp := get_viewport()
	var vp_sz := _viewport_size_override if _viewport_size_override.x > 0.0 else (vp.get_visible_rect().size if vp != null else Vector2(844, 390))
	if vp_sz.x < 320.0 or vp_sz.y < 240.0:
		vp_sz = Vector2(844, 390)
	var ins := _compute_safe_insets(vp_sz)
	var l := ins.x
	var t := ins.y
	var r := ins.z
	var b := ins.w
	var inner_w := maxf(300.0, vp_sz.x - l - r)
	var inner_h := maxf(200.0, vp_sz.y - t - b)

	# Top bar pinned inside safe top
	if _top_bar != null:
		_top_bar.position = Vector2(l, t)
		_top_bar.size = Vector2(inner_w, 46.0)
	_voyage_lbl.position = Vector2(l + 4.0, t + 48.0)
	_voyage_lbl.size.x = inner_w * 0.54 - 8.0

	# Dynamically size 2×4 thumb clusters so left + right NEVER overlap inside narrow 844×390 w/ notches
	var max_cluster_w := floorf((inner_w - 20.0) * 0.5)
	var cell_w := clampf(floorf((max_cluster_w - 12.0) / 4.0), 48.0, 82.0)
	var cell_h := clampf(floorf((inner_h - 80.0) * 0.22), 44.0, 56.0)
	for btn in _thumb_buttons:
		btn.custom_minimum_size = Vector2(cell_w, cell_h)
		btn.size = Vector2(cell_w, cell_h)
	var cluster_w := cell_w * 4.0 + 12.0
	var cluster_h := cell_h * 2.0 + 4.0
	if _left_cluster != null:
		_left_cluster.position = Vector2(l, vp_sz.y - b - cluster_h)
		_left_cluster.size = Vector2(cluster_w, cluster_h)
	if _right_cluster != null:
		_right_cluster.position = Vector2(vp_sz.x - r - cluster_w, vp_sz.y - b - cluster_h)
		_right_cluster.size = Vector2(cluster_w, cluster_h)
		_right_cluster.visible = not (_drawer_panel != null and _drawer_panel.visible)

	# Right slide-out drawer <= 46% viewport width, clear of top bar and bottom safe area
	if _drawer_panel != null:
		var dw := minf(floorf(vp_sz.x * 0.44), inner_w - 8.0)
		var dh := maxf(140.0, vp_sz.y - t - b - 54.0)
		_drawer_panel.position = Vector2(vp_sz.x - r - dw, t + 50.0)
		_drawer_panel.size = Vector2(dw, dh)

	# Connect modal centered within safe bounds
	if _connect_modal != null:
		var mw := minf(480.0, inner_w - 16.0)
		var mh := minf(310.0, inner_h - 24.0)
		_connect_modal.position = Vector2(l + (inner_w - mw) * 0.5, t + (inner_h - mh) * 0.5)
		_connect_modal.size = Vector2(mw, mh)


func _dispatch_thumb(action_id: String) -> void:
	if action_id == "pdc_cycle":
		var pdc_order := ["HOLD", "INTERCEPT", "STRAFE", "BOTH"]
		var cur_i := pdc_order.find(_selected_pdc)
		_selected_pdc = pdc_order[(cur_i + 1) % pdc_order.size()]
		if _pu_client != null and _pu_client.has_method("set_pdc_mode"):
			_pu_client.set_pdc_mode(_selected_pdc)
		action_requested.emit("pdc_mode", {"mode": _selected_pdc})
		return
	if action_id == "cycle_cam":
		action_requested.emit("cycle_cam", {})
		return
	if _pu_client != null:
		match action_id:
			"undock":
				_pu_client.undock_ship()
			"kill_vel":
				action_requested.emit("assist", {"mode": "KILL_VELOCITY"})
			"hard_flip":
				action_requested.emit("assist", {"mode": "HARD_FLIP_BURN"})
			"align_target":
				action_requested.emit("assist", {"mode": "ALIGN_TARGET"})
			"dock_align":
				action_requested.emit("assist", {"mode": "DOCK_ALIGN"})
			"dock_latch":
				_pu_client.dock_ship()
			"hard_cut":
				action_requested.emit("hard_cut", {})
			"fire":
				_pu_client.fire_railgun()
			"torp":
				_pu_client.launch_torpedo()
			"salvage":
				_pu_client.salvage_wreck()
			"thr_0":
				action_requested.emit("set_throttle", {"throttle": 0.0})
			"thr_25":
				action_requested.emit("set_throttle", {"throttle": 0.25})
			"thr_100":
				action_requested.emit("set_throttle", {"throttle": 1.0})
	action_requested.emit(action_id, {})


func _refresh_drawer() -> void:
	if _drawer_body == null or _drawer_title == null:
		return
	for ch in _drawer_body.get_children():
		_drawer_body.remove_child(ch)
		ch.queue_free()
	_drawer_title.text = _open_drawer
	match _open_drawer:
		"ORBITAL":
			var info := Label.new()
			info.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
			var f_kg := float(_last_snapshot.get("main_fuel_kg", _last_orbital.get("main_fuel_kg", 0.0)))
			var st_raw := str(_last_orbital.get("docked_station_id", ""))
			var st_lbl := st_raw.replace("_", " ").capitalize() if not st_raw.is_empty() else str(_last_snapshot.get("dock_state", _last_orbital.get("fidelity", "FREE"))).replace("_", " ").capitalize()
			var fr_raw := str(_last_orbital.get("frame_id", ""))
			var fr_lbl := "Deep Sol Transit" if fr_raw == "SOL_ICRF" else (fr_raw.substr(4).replace("_", " ").capitalize() + " Local Orbit" if fr_raw.begins_with("BCI:") else "")
			var line := "Status: %s · Fuel: %.0f kg" % [st_lbl, f_kg]
			if not fr_lbl.is_empty():
				line += "\nZone: %s" % fr_lbl
			info.text = line
			_drawer_body.add_child(info)
			var r_row := HBoxContainer.new()
			for r in [1, 4, 8, 16]:
				var rb := _mk_touch_btn("%dx" % r, Color("8de4dd"), Vector2(48, 44))
				var rate_val := int(r)
				rb.pressed.connect(func() -> void:
					if _pu_client != null:
						_pu_client.set_clock_rate(rate_val)
				)
				r_row.add_child(rb)
			_drawer_body.add_child(r_row)
			var rf := _mk_touch_btn("REFUEL FULL", Color("62f5a8"), Vector2(120, 44))
			rf.pressed.connect(func() -> void:
				if _pu_client != null:
					_pu_client.request_service("refuel_main", 10000.0)
			)
			_drawer_body.add_child(rf)
		"TRADE":
			var wal := Label.new()
			wal.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
			var cr := float(_last_orbital.get("wallet_cr", _last_snapshot.get("credits", 0.0)))
			var cmass := float(_last_orbital.get("cargo_mass_kg", _last_snapshot.get("cargo_mass_kg", 0.0)))
			var ccap := float(_last_orbital.get("cargo_cap_kg", _last_snapshot.get("cargo_cap_kg", 0.0)))
			var ctrs: Array = _last_orbital.get("contracts", []) if _last_orbital.get("contracts") is Array else []
			var txt := "Wallet: %.0f Cr · Hold: %.0f / %.0f kg" % [cr, cmass, ccap] if ccap > 0.0 else "Wallet: %.0f Cr" % cr
			txt += "\nContracts Listed: %d" % ctrs.size()
			wal.text = txt
			_drawer_body.add_child(wal)
			var tr_btn := _mk_touch_btn("REFRESH JOBS", Color("8de4dd"), Vector2(120, 44))
			tr_btn.pressed.connect(func() -> void:
				if _pu_client != null:
					_pu_client.fetch_trade_data()
			)
			_drawer_body.add_child(tr_btn)
		"MINING":
			var mb := _mk_touch_btn("PROSPECT NEARBY", Color("8de4dd"), Vector2(140, 44))
			mb.pressed.connect(func() -> void:
				if _pu_client != null:
					_pu_client.send_prospect_deposit()
			)
			_drawer_body.add_child(mb)
			var eb := _mk_touch_btn("MINE LASER (60 KG)", Color("62f5a8"), Vector2(140, 44))
			eb.pressed.connect(func() -> void:
				if _pu_client != null:
					_pu_client.send_extract_deposit("", 60.0)
			)
			_drawer_body.add_child(eb)
		"CRISES":
			var cs_lbl := Label.new()
			cs_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
			var cr_d: Dictionary = _last_orbital.get("crises", {}) if _last_orbital.get("crises") is Dictionary else {}
			var cm_d: Dictionary = _last_orbital.get("comms_summary", {}) if _last_orbital.get("comms_summary") is Dictionary else {}
			var act_cr := Array(cr_d.get("active_crises", cr_d.get("crises", []))).size()
			var inbox_n := int(cm_d.get("unread_count", cm_d.get("pending_hails", 0)))
			cs_lbl.text = "Active Crises: %d · Pending Hails: %d" % [act_cr, inbox_n]
			_drawer_body.add_child(cs_lbl)
			var cb := _mk_touch_btn("REFRESH EVENTS", Color("ffb275"), Vector2(140, 44))
			cb.pressed.connect(func() -> void:
				if _pu_client != null:
					_pu_client.fetch_crises()
					_pu_client.fetch_comms()
			)
			_drawer_body.add_child(cb)


func handle_touch_event(event: InputEvent) -> bool:
	## Process 1-finger orbit drag, 2-finger pinch zoom, and double-tap target lock on the 3D viewport.
	if not _active or _flight_view == null:
		return false
	if event is InputEventMagnifyGesture:
		var mg := event as InputEventMagnifyGesture
		if _flight_view.has_method("adjust_orbit_zoom"):
			_flight_view.adjust_orbit_zoom((mg.factor - 1.0) * 6.0)
			return true
	if event is InputEventScreenTouch:
		var st := event as InputEventScreenTouch
		if st.pressed:
			if is_point_over_mobile_ui(st.position):
				return false
			_active_touches[st.index] = st.position
			if _active_touches.size() == 1:
				var now_ms := Time.get_ticks_msec()
				if (now_ms - _last_tap_ms) <= 300 and st.position.distance_to(_last_tap_pos) <= 28.0:
					_last_tap_ms = 0
					var pose_arg: Dictionary = _last_pose if not _last_pose.is_empty() else {"position": Vector3.ZERO, "orientation": Quaternion.IDENTITY}
					if _flight_view.has_method("reset_orbit_camera_to_target"):
						_flight_view.reset_orbit_camera_to_target(pose_arg, _last_snapshot)
					action_requested.emit("double_tap_lock", {"pos": st.position})
					return true
				_last_tap_ms = now_ms
				_last_tap_pos = st.position
			elif _active_touches.size() >= 2:
				_last_tap_ms = 0
				var pts := _active_touches.values()
				_prev_pinch_dist = (pts[0] as Vector2).distance_to(pts[1] as Vector2)
		else:
			_active_touches.erase(st.index)
			if _active_touches.size() < 2:
				_prev_pinch_dist = -1.0
		return false
	if event is InputEventScreenDrag:
		var sd := event as InputEventScreenDrag
		if not _active_touches.has(sd.index):
			return false
		_active_touches[sd.index] = sd.position
		if _active_touches.size() == 1:
			if sd.relative.length() > 2.0:
				_last_tap_ms = 0
			if _flight_view.has_method("orbit_drag"):
				_flight_view.orbit_drag(sd.relative)
			return true
		elif _active_touches.size() >= 2:
			var pts2 := _active_touches.values()
			var dist := (pts2[0] as Vector2).distance_to(pts2[1] as Vector2)
			if _prev_pinch_dist > 1.0:
				var delta_px := dist - _prev_pinch_dist
				if absf(delta_px) > 0.5 and _flight_view.has_method("adjust_orbit_zoom"):
					_flight_view.adjust_orbit_zoom(delta_px * 0.04)
			_prev_pinch_dist = dist
			return true
	return false


func is_point_over_mobile_ui(pt: Vector2) -> bool:
	for ctrl in [_top_bar, _left_cluster, _right_cluster, _drawer_panel, _connect_modal]:
		if ctrl != null and ctrl.visible and ctrl.get_global_rect().has_point(pt):
			return true
	return false
