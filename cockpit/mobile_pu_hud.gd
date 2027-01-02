extends CanvasLayer
class_name MobilePuHud
## Landscape Android cockpit with separate camera gestures and momentary touch Helm.
## Keeps the civilian workspace and Connect flow inside the safe area.

const DEFAULT_CFG_PATH := "user://pu_mobile.cfg"
const ReadoutLabels = preload("res://readout_labels.gd")
const ShiposMessages = preload("res://shipos_messages.gd")
const ExpanseTheme = preload("res://theme/expanse_theme.gd")
const FlightPad = preload("res://mobile_flight_pad.gd")
const Pilot = preload("res://pilot_input.gd")
const OrbitalTransferPanel = preload("res://orbital_transfer_panel.gd")

signal connect_requested(server_url: String, token: String, ship_id: String)
signal disconnect_requested()
signal open_menu_requested()
signal uat_feedback_requested()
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
var _build_lbl: Label
var _voyage_lbl: Label
var _helm_btn: Button
var _left_cluster: GridContainer
var _right_cluster: GridContainer
var _page_picker: ScrollContainer
var _pages_btn: Button
var _nav_fingers: Dictionary = {}
var _nav_mouse_captured := false
var _page_grid: GridContainer
var _flight_btn: Button
var _release_btn: Button
var _dock_btn: Button
var _undock_btn: Button
var _thumb_by_id: Dictionary = {}
var _touch_ready := false
var _flight_mode := false
var _aux_axes: CheckButton
var _sensitivity: OptionButton
var _deadzone: OptionButton
var _flight_tools: HFlowContainer
var _flight_info: Label
var _pads: Array[FlightPad] = []
var _keyboard_height := 0
var _drawer_panel: PanelContainer
var _workspace: OrbitalTransferPanel
var _page_status: Label
var _mining_page: VBoxContainer
var _deposit_select: OptionButton
var _mining_detail: Label
var _prospect_btn: Button
var _extract_qty_opt: OptionButton
var _extract_qty_edit: LineEdit
var _extract_btn: Button
var _fly_deposit_btn: Button
var _skip_deposit_btn: Button
var _deposits: Array = []
var _connect_modal: PanelContainer
var _url_edit: LineEdit
var _tok_edit: LineEdit
var _tok_toggle_btn: Button
var _ship_edit: LineEdit
var _invite_edit: LineEdit
var _callsign_edit: LineEdit
var _redeem_invite_btn: Button
var _reconnect_btn: Button
var _principal_lbl: Label
var _sound_toggle_btn: Button
var _invite_http: HTTPRequest
var _invite_pending_url := ""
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


func bind(pu_client: Node, flight_view: Node3D, workspace: OrbitalTransferPanel = null) -> void:
	_pu_client = pu_client
	_flight_view = flight_view
	if workspace != null:
		_workspace = workspace
		workspace.reparent(_drawer_panel, false)
		workspace.enable_mobile_decks()
		workspace.mobile_deck_requested.connect(_select_page)
		workspace.mobile_feedback.connect(set_status_text)


func set_active(enabled: bool, show_connect_if_empty: bool = true) -> void:
	_active = enabled
	visible = enabled
	if not enabled:
		clear_flight_touch()
	if enabled:
		var cfg := load_mobile_config()
		if _url_edit != null and not str(cfg.get("server_url", "")).is_empty():
			_url_edit.text = str(cfg["server_url"])
		if _tok_edit != null and not str(cfg.get("account_token", "")).is_empty():
			_tok_edit.text = str(cfg["account_token"])
		if _ship_edit != null and not str(cfg.get("ship_id", "")).is_empty():
			_ship_edit.text = str(cfg["ship_id"])
		if _sensitivity != null:
			_sensitivity.select(clampi(int(cfg.get("touch_gain_idx", 1)), 0, _sensitivity.item_count - 1))
		if _deadzone != null:
			_deadzone.select(clampi(int(cfg.get("touch_deadzone_idx", 0)), 0, _deadzone.item_count - 1))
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
			"touch_gain_idx": 1,
			"touch_deadzone_idx": 0,
		}
	return {
		"server_url": str(cf.get_value("connection", "server_url", "http://192.168.193.11:8770")),
		"account_token": str(cf.get_value("connection", "account_token", "")),
		"ship_id": str(cf.get_value("connection", "ship_id", "hesper_01")),
		"ui_scale": float(cf.get_value("ui", "ui_scale", 1.0)),
		"touch_gain_idx": clampi(int(cf.get_value("flight", "touch_gain_idx", 1)), 0, 2),
		"touch_deadzone_idx": clampi(int(cf.get_value("flight", "touch_deadzone_idx", 0)), 0, 2),
	}


func save_mobile_config(server_url: String, token: String, ship_id: String, ui_scale: float = 1.0) -> int:
	var cf := ConfigFile.new()
	cf.load(_cfg_path)
	cf.set_value("connection", "server_url", server_url.strip_edges().trim_suffix("/"))
	cf.set_value("connection", "account_token", token.strip_edges())
	cf.set_value("connection", "ship_id", ship_id.strip_edges() if not ship_id.strip_edges().is_empty() else "hesper_01")
	cf.set_value("ui", "ui_scale", clampf(ui_scale, 0.85, 1.35))
	if _sensitivity != null:
		cf.set_value("flight", "touch_gain_idx", clampi(_sensitivity.selected, 0, 2))
	if _deadzone != null:
		cf.set_value("flight", "touch_deadzone_idx", clampi(_deadzone.selected, 0, 2))
	return cf.save(_cfg_path)


func _save_touch_tuning() -> void:
	var cf := ConfigFile.new()
	cf.load(_cfg_path)
	if _sensitivity != null:
		cf.set_value("flight", "touch_gain_idx", clampi(_sensitivity.selected, 0, 2))
	if _deadzone != null:
		cf.set_value("flight", "touch_deadzone_idx", clampi(_deadzone.selected, 0, 2))
	cf.save(_cfg_path)


func show_connect_screen(show: bool) -> void:
	_select_page("CONNECT" if show else "")


func open_drawer(kind: String) -> void:
	var deck := kind.to_upper()
	_select_page("" if deck == _open_drawer else deck)


func close_page() -> bool:
	if not _active or _open_drawer.is_empty():
		return false
	_select_page("")
	return true


func _select_page(deck: String) -> void:
	if deck != "PAGES" and not _drawer_btns.has(deck):
		return
	clear_flight_touch()
	var focus := get_viewport().gui_get_focus_owner()
	if focus is LineEdit or focus is TextEdit:
		focus.release_focus()
	_open_drawer = deck
	_page_picker.visible = deck == "PAGES"
	if _page_picker.visible:
		_page_picker.scroll_vertical = 0
	_pages_btn.text = "Pages"
	if deck == "PAGES":
		_pages_btn.text = "Close pages"
	elif deck not in ["", "ORBITAL"]:
		_pages_btn.text = "Pages · " + _drawer_btns[deck].text
	_pages_btn.set_pressed_no_signal(deck not in ["", "ORBITAL"])
	_connect_modal.visible = deck == "CONNECT"
	_drawer_panel.visible = deck not in ["", "CONNECT", "PAGES"]
	_mining_page.visible = deck == "MINING"
	_page_status.visible = deck not in ["", "CONNECT", "PAGES"]
	if _workspace != null:
		_workspace.visible = _drawer_panel.visible and deck != "MINING"
		if _workspace.visible:
			_workspace.select_mobile_deck(deck)
	for key in _drawer_btns:
		_drawer_btns[key].set_pressed_no_signal(key == deck)
	_active_touches.clear()
	_prev_pinch_dist = -1.0
	_last_tap_ms = 0
	if _pu_client != null:
		match deck:
			"TRADE":
				_pu_client.fetch_trade_data(_workspace.selected_station_id() if _workspace != null else "")
			"MINING":
				_pu_client.fetch_mining()
				_update_mining()
			"CRISES":
				_pu_client.fetch_crises()
				_pu_client.fetch_comms()
	_relayout()


func update_snapshot(snap: Dictionary, connected: bool, status_text: String = "") -> void:
	_last_snapshot = snap
	_update_voyage_status(connected)
	if not status_text.is_empty():
		set_status_text(status_text)


func update_orbital_state(orb_snap: Dictionary) -> void:
	_last_orbital = orb_snap
	if _pu_client != null:
		_update_voyage_status(_pu_client.is_online_fresh())
	if _open_drawer == "MINING":
		_update_mining()


func _update_voyage_status(connected: bool) -> void:
	var sid := str(_last_orbital.get("ship_id", _ship_edit.text))
	var active := _pu_client != null and bool(_pu_client.active)
	var link := ShiposMessages.msg("conn.live", "Live") if connected else (ShiposMessages.msg("conn.reconnecting", "Reconnecting") if active else ShiposMessages.msg("conn.offline", "Offline"))
	var controls_ready: bool = connected and active and _pu_client.is_ws_subscribed()
	var can_command := bool(_last_orbital.get("can_command_ship", true))
	var can_helm := bool(_last_orbital.get("can_helm_ship", can_command))
	var owners: Dictionary = _last_orbital.get("seat_owners", {})
	var occupied := owners.get("helm") != null and not str(owners.get("helm", "")).is_empty()
	var holds_helm: bool = controls_ready and _pu_client.is_helm_holder()
	var armed: bool = holds_helm and _pu_client.is_armed()
	_touch_ready = armed
	if not armed or _is_docked():
		clear_flight_touch()
	_flight_btn.disabled = not armed or _is_docked()
	_release_btn.disabled = not holds_helm
	_undock_btn.disabled = not armed or not _is_docked()
	var dock: Dictionary = _last_snapshot.get("dock_metrics", {})
	_dock_btn.disabled = not armed or _is_docked() or not bool(dock.get("corridor_ok", false))
	var can_assist := armed and not _is_docked()
	for assist_id in ["kill_vel", "hard_flip", "align_target", "dock_align"]:
		var ab: Button = _thumb_by_id.get(assist_id)
		if ab != null:
			ab.disabled = not can_assist
	var cut_b: Button = _thumb_by_id.get("hard_cut")
	if cut_b != null:
		cut_b.disabled = active and (not controls_ready or not can_helm)
	for cmd_id in ["fire", "torp", "salvage"]:
		var cb: Button = _thumb_by_id.get(cmd_id)
		if cb != null:
			cb.disabled = active and (not controls_ready or not can_command)
	var pdc_b: Button = _thumb_by_id.get("pdc_cycle")
	if pdc_b != null:
		pdc_b.disabled = active and (not controls_ready or not can_command)
	_flight_info.text = _flight_readout(dock)
	if _workspace != null:
		_workspace.set_mobile_link_status(link)
	_helm_btn.text = ShiposMessages.msg("helm.armed", "Drive armed") if armed else (ShiposMessages.msg("helm.arm", "Arm drive") if holds_helm else (ShiposMessages.msg("helm.view_only", "View only") if (controls_ready and not can_helm) else ShiposMessages.msg("helm.claim", "Claim Helm")))
	_helm_btn.disabled = not controls_ready or not can_helm or armed or (occupied and not holds_helm)
	if _principal_lbl != null:
		var pname := str(_last_orbital.get("principal_name", ""))
		var prole := str(_last_orbital.get("principal_role", ""))
		var sroles: Array = Array(_last_orbital.get("ship_roles", []))
		if active and not pname.is_empty():
			var rtxt := ", ".join(PackedStringArray(sroles)) if not sroles.is_empty() else prole
			_principal_lbl.text = "Signed in: %s (%s)%s" % [pname, rtxt if not rtxt.is_empty() else "Crew", " · Read-only Observer" if not can_command else ""]
		else:
			_principal_lbl.text = "Not connected — enter server URL & token or redeem an invite."
	if _reconnect_btn != null:
		_reconnect_btn.disabled = _url_edit == null or _url_edit.text.strip_edges().is_empty()
	var next := "Waiting for ship telemetry" if active else "Open Connect to return to your ship"
	if active and not str(_last_orbital.get("auth_error", "")).is_empty():
		link = ShiposMessages.msg("conn.sign_in", "Sign in")
		next = "Open Connection settings to check your token"
	if connected and not _last_orbital.is_empty():
		var seconds := int(_last_orbital.get("sim_time_s", 0.0))
		var rate := float(_last_orbital.get("rate_num", 1)) / maxf(1.0, float(_last_orbital.get("rate_den", 1)))
		var clock := "Paused" if _last_orbital.get("paused", false) else String.num(rate, 2) + "×"
		var helm := "Observer (read-only)" if not can_command else ("Helm armed" if armed else ("Helm held" if holds_helm else ("Helm occupied" if occupied else "Helm open")))
		next = "T+%02d:%02d:%02d · %s · %s\n%s" % [
			int(seconds / 3600.0), int(seconds / 60.0) % 60, seconds % 60, clock, helm, _voyage_step(sid)]
	var title := "%s · %s" % [link, sid.to_upper()]
	if _conn_lbl.text != title:
		_conn_lbl.text = title
		_conn_lbl.add_theme_color_override("font_color", Color("62f5a8") if connected else Color("ffb275"))
	if _voyage_lbl.text != next:
		_voyage_lbl.text = next


func _voyage_step(sid: String) -> String:
	var cd: Dictionary = _last_orbital.get("comms_deck", {}) if _last_orbital.get("comms_deck") is Dictionary else {}
	var ah: Variant = cd.get("active_hail", _last_snapshot.get("active_hail", null))
	if ah is Dictionary and not (ah as Dictionary).is_empty():
		return "Incoming hail from %s — open Events to reply" % str((ah as Dictionary).get("sender", "Comms"))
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
	var passengers: Dictionary = _last_orbital.get("passengers", {})
	var manifests: Array = passengers.get("active_manifests", [])
	if not manifests.is_empty():
		var manifest: Dictionary = manifests[0]
		var destination := str(manifest.get("dest_station_id", ""))
		if str(manifest.get("status", "")) == "ACCEPTED":
			return "Open Trade to board passengers"
		if dock == destination:
			return "Open Trade to disembark passengers"
		if not underway:
			return "Open Trade to plot the passenger route"
	if underway:
		return "Transfer to %s" % ReadoutLabels.text(str(plan.get("dest_station_id", "")))
	var opener: Dictionary = _last_orbital.get("career_opener", {})
	var guide: Dictionary = opener.get("career_guide", {})
	if str(opener.get("ship_id", "")) == sid and not bool(opener.get("dismissed", false)) and not guide.is_empty():
		return "Open Trade for Ceres jobs and voyage results"
	var step: Variant = opener.get("current_step")
	if step is Dictionary:
		return str(step.get("title", "Open Orbital to plan your route"))
	return "Open Orbital to plan your route"


func update_pose(pose: Dictionary) -> void:
	_last_pose = pose


func set_status_text(msg: String, is_error: bool = false) -> void:
	var ink := Color("ff8066") if is_error else Color("b8d7ee")
	for label in [_connect_status, _page_status]:
		if label != null:
			label.text = msg
			label.tooltip_text = msg
			label.add_theme_color_override("font_color", ink)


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
	if OS.has_feature("mobile"):
		sa.position -= DisplayServer.window_get_position()
	var win_sz := DisplayServer.window_get_size()
	if sa.size.x <= 0 or sa.size.y <= 0 or win_sz.x <= 0 or win_sz.y <= 0:
		return Vector4(6.0, 4.0, 6.0, 4.0)
	var sx := vp_sz.x / maxf(1.0, float(win_sz.x))
	var sy := vp_sz.y / maxf(1.0, float(win_sz.y))
	var left_i := maxf(0.0, float(sa.position.x) * sx)
	var top_i := maxf(0.0, float(sa.position.y) * sy)
	var right_i := maxf(0.0, float(win_sz.x - sa.end.x) * sx)
	var bot_i := maxf(0.0, maxf(float(win_sz.y - sa.end.y), float(_keyboard_height)) * sy)
	return Vector4(maxf(4.0, left_i), maxf(4.0, top_i), maxf(4.0, right_i), maxf(4.0, bot_i))


func _build_ui() -> void:
	_root = Control.new()
	_root.name = "MobilePuRoot"
	_root.theme = ExpanseTheme.build_theme()
	_root.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_root.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	add_child(_root)

	# Keep both flight views within reach when the other pages need to scroll.
	_top_bar = HBoxContainer.new()
	_top_bar.name = "MobileTopBar"
	_top_bar.add_theme_constant_override("separation", 4)
	_root.add_child(_top_bar)

	_conn_lbl = Label.new()
	_conn_lbl.name = "MobileConnLabel"
	_conn_lbl.text = "%s · HESPER_01" % ShiposMessages.msg("conn.offline", "Offline")
	_conn_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_conn_lbl.add_theme_font_size_override("font_size", 14)
	_conn_lbl.add_theme_color_override("font_color", Color("ffb275"))
	_conn_lbl.custom_minimum_size = Vector2(110, 22)
	_conn_lbl.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
	_conn_lbl.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
	_root.add_child(_conn_lbl)

	_build_lbl = Label.new()
	_build_lbl.name = "MobileBuildVersion"
	_build_lbl.text = "Android %s" % ProjectSettings.get_setting("application/config/version")
	_build_lbl.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_build_lbl.add_theme_font_size_override("font_size", 13)
	_root.add_child(_build_lbl)

	_voyage_lbl = Label.new()
	_voyage_lbl.name = "MobileVoyageStatus"
	_voyage_lbl.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_voyage_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_voyage_lbl.add_theme_font_size_override("font_size", 13)
	_root.add_child(_voyage_lbl)

	_page_picker = ScrollContainer.new()
	_page_picker.name = "MobilePagePicker"
	_page_picker.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
	var picker_style := StyleBoxFlat.new()
	picker_style.bg_color = Color("0c1829")
	picker_style.set_content_margin_all(8)
	_page_picker.add_theme_stylebox_override("panel", picker_style)
	_page_picker.hide()
	_root.add_child(_page_picker)
	_page_grid = GridContainer.new()
	_page_grid.columns = 2
	_page_grid.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_page_picker.add_child(_page_grid)

	for pair in [
		["Cockpit", ""],
		["Orbital", "ORBITAL"],
		["Voyage", "VOYAGE"],
		["Trade", "TRADE"],
		["Mining", "MINING"],
		["Service", "SERVICE"],
		["Career", "CAREER"],
		["Events", "CRISES"],
		["Connect", "CONNECT"],
	]:
		var btn := _mk_touch_btn(pair[0], Color("8de4dd"), Vector2(58, 48))
		btn.add_theme_font_size_override("font_size", 14)
		btn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		btn.toggle_mode = true
		var deck: String = pair[1]
		btn.set_pressed_no_signal(deck.is_empty())
		btn.pressed.connect(func() -> void: _select_page(deck))
		btn.name = "MobilePage_" + ("COCKPIT" if deck.is_empty() else deck)
		if deck in ["", "ORBITAL"]:
			_top_bar.add_child(btn)
		else:
			_page_grid.add_child(btn)
		_drawer_btns[deck] = btn

	_pages_btn = _mk_touch_btn("Pages", Color("8de4dd"), Vector2(100, 48))
	_pages_btn.name = "MobilePagesButton"
	_pages_btn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_pages_btn.add_theme_font_size_override("font_size", 14)
	_pages_btn.toggle_mode = true
	_pages_btn.pressed.connect(func() -> void: _select_page("" if _open_drawer == "PAGES" else "PAGES"))
	_top_bar.add_child(_pages_btn)

	var menu_btn := _mk_touch_btn("Menu", Color("cbd5e1"), Vector2(56, 48))
	menu_btn.add_theme_font_size_override("font_size", 14)
	menu_btn.pressed.connect(func() -> void:
		_select_page("")
		open_menu_requested.emit()
	)
	_page_grid.add_child(menu_btn)

	var uat_btn := _mk_touch_btn("Report bug / UAT", Color("ffb275"), Vector2(100, 48))
	uat_btn.name = "MobileUatFeedbackBtn"
	uat_btn.add_theme_font_size_override("font_size", 14)
	uat_btn.pressed.connect(func() -> void:
		_select_page("")
		uat_feedback_requested.emit()
	)
	_page_grid.add_child(uat_btn)

	_sound_toggle_btn = _mk_touch_btn(ShiposMessages.msg("ui.sound_on", "Sound: On"), Color("8de4dd"), Vector2(96, 48))
	_sound_toggle_btn.name = "MobileSoundToggleBtn"
	_sound_toggle_btn.add_theme_font_size_override("font_size", 14)
	_sound_toggle_btn.toggle_mode = true
	_sound_toggle_btn.button_pressed = true
	_sound_toggle_btn.pressed.connect(func() -> void:
		var en := _sound_toggle_btn.button_pressed
		_sound_toggle_btn.text = ShiposMessages.msg("ui.sound_on", "Sound: On") if en else ShiposMessages.msg("ui.sound_off", "Sound: Off")
		if _workspace != null and _workspace.has_method("set_pu_audio_enabled"):
			_workspace.set_pu_audio_enabled(en)
	)
	_page_grid.add_child(_sound_toggle_btn)

	# Left flight thumb cluster (2×4 grid, >= 48×48 dp)
	_left_cluster = GridContainer.new()
	_left_cluster.name = "MobileLeftThumbCluster"
	_left_cluster.columns = 4
	_left_cluster.add_theme_constant_override("h_separation", 6)
	_left_cluster.add_theme_constant_override("v_separation", 6)
	_root.add_child(_left_cluster)

	for spec in [
		[ShiposMessages.msg("helm.arm", "Arm drive"), "arm", Color("ffb275")],
		["Undock", "undock", Color("8de4dd")],
		["Zero drift", "kill_vel", Color("8de4dd")],
		["Flip burn", "hard_flip", Color("ff8066")],
		["Align", "align_target", Color("8de4dd")],
		["Dock align", "dock_align", Color("8de4dd")],
		["Latch", "dock_latch", Color("62f5a8")],
		["Camera", "cycle_cam", Color("cbd5e1")],
	]:
		var b := _mk_touch_btn(str(spec[0]), spec[2] as Color, Vector2(64, 48))
		b.clip_text = true
		b.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
		b.name = "Thumb_%s" % str(spec[1])
		var aid := str(spec[1])
		b.pressed.connect(func() -> void: _dispatch_thumb(aid))
		match aid:
			"arm": _helm_btn = b
			"undock": _undock_btn = b
			"dock_latch": _dock_btn = b
		_thumb_by_id[aid] = b
		_left_cluster.add_child(b)
		_thumb_buttons.push_back(b)

	# Right tactical & safety thumb cluster (2×4 grid, >= 48×48 dp)
	_right_cluster = GridContainer.new()
	_right_cluster.name = "MobileRightThumbCluster"
	_right_cluster.columns = 4
	_right_cluster.add_theme_constant_override("h_separation", 6)
	_right_cluster.add_theme_constant_override("v_separation", 6)
	_root.add_child(_right_cluster)

	for spec in [
		[ShiposMessages.msg("helm.cut_thrust", "Cut thrust"), "hard_cut", Color("ff4d4d")],
		["Fire", "fire", Color("ffb275")],
		["Torpedo", "torp", Color("ff8066")],
		["PDC", "pdc_cycle", Color("8de4dd")],
		["Salvage", "salvage", Color("62f5a8")],
		["Zero", "touch_zero", Color("cbd5e1")],
		["Release", "touch_release", Color("ffb275")],
		["Fly", "touch_mode", Color("62f5a8")],
	]:
		var b2 := _mk_touch_btn(str(spec[0]), spec[2] as Color, Vector2(64, 48))
		b2.clip_text = true
		b2.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
		b2.name = "Thumb_%s" % str(spec[1])
		var aid2 := str(spec[1])
		if aid2 == "touch_mode":
			_flight_btn = b2
		elif aid2 == "touch_release":
			_release_btn = b2
		b2.pressed.connect(func() -> void: _dispatch_thumb(aid2))
		_thumb_by_id[aid2] = b2
		_right_cluster.add_child(b2)
		_thumb_buttons.push_back(b2)

	_build_touch_flight()
	_drawer_panel = PanelContainer.new()
	_drawer_panel.name = "MobileWorkspace"
	_drawer_panel.mouse_filter = Control.MOUSE_FILTER_STOP
	_drawer_panel.visible = false
	_drawer_panel.add_theme_stylebox_override("panel", StyleBoxEmpty.new())
	_root.add_child(_drawer_panel)

	_page_status = Label.new()
	_page_status.add_theme_font_size_override("font_size", 14)
	_page_status.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
	_page_status.hide()
	_root.add_child(_page_status)

	var mining_scroll := ScrollContainer.new()
	var mining_bg := StyleBoxFlat.new()
	mining_bg.bg_color = Color(0.014, 0.024, 0.046, 0.98)
	mining_bg.set_content_margin_all(10)
	mining_scroll.add_theme_stylebox_override("panel", mining_bg)
	mining_scroll.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
	_mining_page = VBoxContainer.new()
	_mining_page.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_mining_page.add_theme_constant_override("separation", 8)
	mining_scroll.add_child(_mining_page)
	_drawer_panel.add_child(mining_scroll)
	_mining_page.visibility_changed.connect(func() -> void: mining_scroll.visible = _mining_page.visible)
	_mining_page.hide()

	_mining_detail = Label.new()
	_mining_detail.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_mining_detail.add_theme_font_size_override("font_size", 16)
	_mining_page.add_child(_mining_detail)
	_deposit_select = OptionButton.new()
	_deposit_select.clip_text = true
	_deposit_select.custom_minimum_size = Vector2(48, 48)
	_deposit_select.add_theme_font_size_override("font_size", 16)
	_deposit_select.get_popup().add_theme_constant_override("v_separation", 24)
	_deposit_select.get_popup().add_theme_font_size_override("font_size", 16)
	_deposit_select.item_selected.connect(func(_index: int) -> void: _update_mining())
	_mining_page.add_child(_deposit_select)
	var mining_actions := HFlowContainer.new()
	mining_actions.add_theme_constant_override("h_separation", 6)
	mining_actions.add_theme_constant_override("v_separation", 6)
	_mining_page.add_child(mining_actions)
	_extract_qty_opt = OptionButton.new()
	_extract_qty_opt.name = "MobileMiningQtyPreset"
	_extract_qty_opt.custom_minimum_size = Vector2(96, 48)
	_extract_qty_opt.add_theme_font_size_override("font_size", 14)
	for qkg in [60, 120, 240, 480]:
		_extract_qty_opt.add_item("%d kg" % qkg, qkg)
	_extract_qty_opt.select(0)
	_extract_qty_opt.item_selected.connect(func(idx: int) -> void:
		var kg_v := _extract_qty_opt.get_item_id(idx)
		if _extract_qty_edit != null:
			_extract_qty_edit.text = str(kg_v)
		_sync_extract_button_label()
	)
	mining_actions.add_child(_extract_qty_opt)
	_extract_qty_edit = LineEdit.new()
	_extract_qty_edit.name = "MobileMiningQtyInput"
	_extract_qty_edit.text = "60"
	_extract_qty_edit.placeholder_text = "kg"
	_extract_qty_edit.custom_minimum_size = Vector2(78, 48)
	_extract_qty_edit.add_theme_font_size_override("font_size", 14)
	_extract_qty_edit.text_changed.connect(func(_t: String) -> void: _sync_extract_button_label())
	mining_actions.add_child(_extract_qty_edit)
	_prospect_btn = _mk_touch_btn("Prospect deposit", Color("8de4dd"), Vector2(140, 48))
	_prospect_btn.name = "MobileProspectBtn"
	_prospect_btn.add_theme_font_size_override("font_size", 14)
	_prospect_btn.pressed.connect(func() -> void: _pu_client.send_prospect_deposit(_selected_deposit()))
	mining_actions.add_child(_prospect_btn)
	_extract_btn = _mk_touch_btn("Extract 60 kg", Color("62f5a8"), Vector2(136, 48))
	_extract_btn.name = "MobileExtractBtn"
	_extract_btn.add_theme_font_size_override("font_size", 14)
	_extract_btn.pressed.connect(func() -> void: _pu_client.send_extract_deposit(_selected_deposit(), _selected_extract_kg()))
	mining_actions.add_child(_extract_btn)
	_fly_deposit_btn = _mk_touch_btn("Fly to asteroid", Color("8de4dd"), Vector2(140, 48))
	_fly_deposit_btn.name = "MobileFlyAsteroidBtn"
	_fly_deposit_btn.add_theme_font_size_override("font_size", 14)
	_fly_deposit_btn.pressed.connect(func() -> void:
		var dep_id := _selected_deposit()
		if _pu_client != null and not dep_id.is_empty():
			_pu_client.request_rendezvous(dep_id, true, false)
	)
	mining_actions.add_child(_fly_deposit_btn)
	_skip_deposit_btn = _mk_touch_btn("Skip rendezvous", Color("ffb275"), Vector2(144, 48))
	_skip_deposit_btn.name = "MobileSkipRendezvousBtn"
	_skip_deposit_btn.add_theme_font_size_override("font_size", 14)
	_skip_deposit_btn.pressed.connect(func() -> void:
		var dep_id := _selected_deposit()
		if _pu_client != null and not dep_id.is_empty():
			_pu_client.request_rendezvous(dep_id, true, true)
	)
	mining_actions.add_child(_skip_deposit_btn)

	# Landscape PU Companion Connect Modal (user://pu_mobile.cfg)
	_connect_modal = PanelContainer.new()
	_connect_modal.name = "MobileConnectPanel"
	_connect_modal.mouse_filter = Control.MOUSE_FILTER_STOP
	_connect_modal.visible = false
	var csb := StyleBoxFlat.new()
	csb.bg_color = Color(0.02, 0.045, 0.09, 0.96)
	csb.border_color = Color("62f5a8")
	csb.set_border_width_all(1)
	csb.set_content_margin_all(8)
	_connect_modal.add_theme_stylebox_override("panel", csb)
	_root.add_child(_connect_modal)

	var cscroll := ScrollContainer.new()
	cscroll.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
	cscroll.follow_focus = true
	cscroll.scroll_deadzone = 8
	_connect_modal.add_child(cscroll)

	var cv := VBoxContainer.new()
	cv.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	cv.add_theme_constant_override("separation", 4)
	cscroll.add_child(cv)

	var ctitle := Label.new()
	ctitle.text = "%s · %s" % [ShiposMessages.msg("conn.settings", "Connection settings"), _build_lbl.text]
	ctitle.add_theme_font_override("font", ExpanseTheme.mono_bold())
	ctitle.add_theme_font_size_override("font_size", 14)
	ctitle.add_theme_color_override("font_color", Color("62f5a8"))
	cv.add_child(ctitle)

	_principal_lbl = Label.new()
	_principal_lbl.name = "MobilePrincipalLabel"
	_principal_lbl.text = "Not connected — enter server URL and token, or redeem an invite."
	_principal_lbl.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
	_principal_lbl.add_theme_font_size_override("font_size", 12)
	_principal_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	cv.add_child(_principal_lbl)

	_url_edit = LineEdit.new()
	_url_edit.placeholder_text = "http://192.168.193.11:8770"
	_url_edit.custom_minimum_size = Vector2(0, 48)
	cv.add_child(_url_edit)

	var tok_row := HBoxContainer.new()
	tok_row.add_theme_constant_override("separation", 6)
	cv.add_child(tok_row)
	_tok_edit = LineEdit.new()
	_tok_edit.placeholder_text = "Account bearer token"
	_tok_edit.secret = true
	_tok_edit.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_tok_edit.custom_minimum_size = Vector2(0, 48)
	tok_row.add_child(_tok_edit)
	_tok_toggle_btn = _mk_touch_btn("Show", Color("8de4dd"), Vector2(64, 48))
	_tok_toggle_btn.name = "MobileToggleTokenBtn"
	_tok_toggle_btn.pressed.connect(func() -> void:
		_tok_edit.secret = not _tok_edit.secret
		_tok_toggle_btn.text = "Show" if _tok_edit.secret else "Hide"
	)
	tok_row.add_child(_tok_toggle_btn)

	_ship_edit = LineEdit.new()
	_ship_edit.placeholder_text = "Ship ID (hesper_01)"
	_ship_edit.text = "hesper_01"
	_ship_edit.custom_minimum_size = Vector2(0, 48)
	cv.add_child(_ship_edit)

	var inv_row := HBoxContainer.new()
	inv_row.add_theme_constant_override("separation", 6)
	cv.add_child(inv_row)
	_invite_edit = LineEdit.new()
	_invite_edit.name = "MobileInviteCodeInput"
	_invite_edit.placeholder_text = "Optional invite code"
	_invite_edit.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_invite_edit.custom_minimum_size = Vector2(0, 48)
	inv_row.add_child(_invite_edit)
	_callsign_edit = LineEdit.new()
	_callsign_edit.name = "MobileInviteCallsignInput"
	_callsign_edit.placeholder_text = "Callsign (for invite)"
	_callsign_edit.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_callsign_edit.custom_minimum_size = Vector2(0, 48)
	inv_row.add_child(_callsign_edit)

	_invite_http = HTTPRequest.new()
	_invite_http.name = "MobileInviteHttp"
	_invite_http.timeout = 8.0
	_invite_http.request_completed.connect(_on_invite_redeem_completed)
	add_child(_invite_http)

	_connect_status = Label.new()
	_connect_status.text = "Enter server URL and token (or redeem an invite code), then select Connect."
	_connect_status.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_connect_status.add_theme_font_size_override("font_size", 12)
	_connect_status.add_theme_color_override("font_color", Color("b8d7ee"))
	cv.add_child(_connect_status)

	var crow := HFlowContainer.new()
	crow.add_theme_constant_override("h_separation", 6)
	crow.add_theme_constant_override("v_separation", 6)
	cv.add_child(crow)
	var go_btn := _mk_touch_btn(ShiposMessages.msg("conn.connect", "Connect"), Color("62f5a8"), Vector2(116, 48))
	go_btn.name = "ConnectPuButton"
	go_btn.pressed.connect(func() -> void:
		var u := _url_edit.text.strip_edges().trim_suffix("/")
		var t := _tok_edit.text.strip_edges()
		var s := _ship_edit.text.strip_edges()
		save_mobile_config(u, t, s)
		show_connect_screen(false)
		connect_requested.emit(u, t, s if not s.is_empty() else "hesper_01")
	)
	crow.add_child(go_btn)
	_redeem_invite_btn = _mk_touch_btn(ShiposMessages.msg("conn.redeem_invite", "Redeem invite"), Color("8de4dd"), Vector2(124, 48))
	_redeem_invite_btn.name = "RedeemInviteButton"
	_redeem_invite_btn.pressed.connect(_on_redeem_invite_pressed)
	crow.add_child(_redeem_invite_btn)
	_reconnect_btn = _mk_touch_btn(ShiposMessages.msg("conn.reconnect", "Reconnect"), Color("8de4dd"), Vector2(102, 48))
	_reconnect_btn.name = "ReconnectPuButton"
	_reconnect_btn.pressed.connect(func() -> void:
		if _pu_client != null and bool(_pu_client.active) and _pu_client.has_method("reconnect_stream"):
			show_connect_screen(false)
			_pu_client.reconnect_stream()
		else:
			var u := _url_edit.text.strip_edges().trim_suffix("/")
			var t := _tok_edit.text.strip_edges()
			var s := _ship_edit.text.strip_edges()
			save_mobile_config(u, t, s)
			show_connect_screen(false)
			connect_requested.emit(u, t, s if not s.is_empty() else "hesper_01")
	)
	crow.add_child(_reconnect_btn)
	var disc_btn := _mk_touch_btn(ShiposMessages.msg("conn.disconnect", "Disconnect"), Color("ffb275"), Vector2(100, 48))
	disc_btn.name = "DisconnectPuButton"
	disc_btn.pressed.connect(func() -> void:
		disconnect_requested.emit()
	)
	crow.add_child(disc_btn)
	var close_btn := _mk_touch_btn(ShiposMessages.msg("conn.close", "Close"), Color("cbd5e1"), Vector2(72, 48))
	close_btn.pressed.connect(func() -> void: show_connect_screen(false))
	crow.add_child(close_btn)


func _mk_touch_btn(txt: String, col: Color, min_sz: Vector2) -> Button:
	var b := Button.new()
	b.text = txt
	b.custom_minimum_size = Vector2(maxf(48.0, min_sz.x), maxf(48.0, min_sz.y))
	b.add_theme_font_override("font", ExpanseTheme.mono_bold())
	b.add_theme_font_size_override("font_size", 11)
	b.add_theme_color_override("font_color", col)
	return b


func _relayout() -> void:
	if _root == null:
		return
	var vp := get_viewport()
	var vp_sz := _viewport_size_override if _viewport_size_override.x > 0.0 else (vp.get_visible_rect().size if vp != null else Vector2(844, 390))
	if vp_sz.x < 100.0 or vp_sz.y < 100.0:
		vp_sz = Vector2(844, 390)
	# Android's stretched game canvas can be larger than the phone's window.
	# Size this layer against a 390-unit reference height.
	var hud_scale := 1.0
	if OS.has_feature("mobile") and _viewport_size_override == Vector2.ZERO:
		hud_scale = maxf(1.0, minf(vp_sz.y / 390.0, vp_sz.x / 700.0))
	scale = Vector2.ONE * hud_scale
	var ins := _compute_safe_insets(vp_sz) / hud_scale
	vp_sz /= hud_scale
	var l := ins.x
	var t := ins.y
	var r := ins.z
	var b := ins.w
	var inner_w := maxf(0.0, vp_sz.x - l - r)
	var inner_h := maxf(0.0, vp_sz.y - t - b)

	# Top bar pinned inside safe top (>= 48 dp touch floor)
	if _top_bar != null:
		_top_bar.position = Vector2(l, t)
		_top_bar.size = Vector2(inner_w, 48.0)
	_page_grid.columns = 2 if inner_w >= 400.0 else 1
	_page_picker.position = Vector2(l, t + 52.0)
	_page_picker.size = Vector2(inner_w, maxf(0.0, inner_h - 56.0))
	_voyage_lbl.position = Vector2(l + 4.0, t + 74.0)
	_voyage_lbl.size.x = inner_w * 0.54 - 8.0
	_conn_lbl.position = Vector2(l + 4.0, t + 50.0) if _open_drawer.is_empty() else Vector2(l + 4.0, vp_sz.y - b - 22.0)
	_conn_lbl.size = Vector2(164, 22.0)
	_build_lbl.position = Vector2(l + 172.0, t + 50.0)
	_build_lbl.visible = _open_drawer.is_empty()
	_voyage_lbl.visible = _open_drawer.is_empty()
	_page_status.position = Vector2(l + 172.0, vp_sz.y - b - 22.0)
	_page_status.size = Vector2(maxf(60.0, inner_w - 176.0), 22.0)

	# Dynamically size 2×4 thumb clusters so left + right NEVER overlap inside narrow 844×390 w/ notches (>= 48×48 dp)
	var max_cluster_w := maxf(210.0, floorf((inner_w - 18.0) * 0.5))
	var cell_w := clampf(floorf((max_cluster_w - 18.0) / 4.0), 48.0, 82.0)
	var cell_h := clampf(floorf((inner_h - 84.0) * 0.22), 48.0, 52.0)
	for btn in _thumb_buttons:
		btn.custom_minimum_size = Vector2(cell_w, cell_h)
		btn.size = Vector2(cell_w, cell_h)
	var cluster_w := cell_w * 4.0 + 18.0
	var cluster_h := cell_h * 2.0 + 6.0
	if _left_cluster != null:
		_left_cluster.position = Vector2(l, vp_sz.y - b - cluster_h)
		_left_cluster.size = Vector2(cluster_w, cluster_h)
		_left_cluster.visible = _open_drawer.is_empty()
	if _right_cluster != null:
		_right_cluster.position = Vector2(vp_sz.x - r - cluster_w, vp_sz.y - b - cluster_h)
		_right_cluster.size = Vector2(cluster_w, cluster_h)
		_right_cluster.visible = _open_drawer.is_empty()
	_layout_touch_flight(Vector2(l, t), Vector2(inner_w, inner_h), cluster_h)

	if _drawer_panel != null:
		_drawer_panel.position = Vector2(l, t + 52.0)
		_drawer_panel.size = Vector2(inner_w, maxf(0.0, inner_h - 76.0))

	if _connect_modal != null:
		_connect_modal.position = Vector2(l, t + 52.0)
		_connect_modal.size = Vector2(inner_w, maxf(0.0, inner_h - 76.0))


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
				if _touch_ready and _is_docked():
					_pu_client.undock_ship()
			"kill_vel":
				clear_flight_touch()
				action_requested.emit("assist", {"mode": "KILL_VELOCITY"})
			"hard_flip":
				clear_flight_touch()
				action_requested.emit("assist", {"mode": "HARD_FLIP_BURN"})
			"align_target":
				clear_flight_touch()
				action_requested.emit("assist", {"mode": "ALIGN_TARGET"})
			"dock_align":
				clear_flight_touch()
				action_requested.emit("assist", {"mode": "DOCK_ALIGN"})
			"dock_latch":
				clear_flight_touch()
				if not _dock_btn.disabled:
					_pu_client.dock_ship()
			"hard_cut":
				clear_flight_touch()
				action_requested.emit("hard_cut", {})
			"fire":
				_pu_client.fire_railgun()
			"torp":
				_pu_client.launch_torpedo()
			"salvage":
				_pu_client.salvage_wreck()
			"touch_mode":
				if _flight_mode:
					clear_flight_touch()
				elif _touch_ready and not _is_docked():
					_active_touches.clear()
					_last_tap_ms = 0
					_flight_mode = true
					_sync_touch_flight_visibility()
			"touch_zero":
				_reset_pads()
			"touch_release":
				clear_flight_touch()
				if _pu_client.is_helm_holder():
					_pu_client.release_helm()
	action_requested.emit(action_id, {})


func _selected_deposit() -> String:
	if _deposit_select.selected < 0:
		return ""
	return str(_deposit_select.get_selected_metadata())


func _selected_extract_kg() -> float:
	var raw := _extract_qty_edit.text.strip_edges() if _extract_qty_edit != null else "60"
	var val := float(raw) if raw.is_valid_float() or raw.is_valid_int() else 60.0
	return clampf(val, 10.0, 2000.0)


func _sync_extract_button_label() -> void:
	if _extract_btn != null:
		_extract_btn.text = "Extract %.0f kg" % _selected_extract_kg()


func _on_redeem_invite_pressed() -> void:
	var u := _url_edit.text.strip_edges().trim_suffix("/")
	var code := _invite_edit.text.strip_edges() if _invite_edit != null else ""
	var callsign := _callsign_edit.text.strip_edges() if _callsign_edit != null else ""
	if u.is_empty():
		set_status_text("Enter server URL before redeeming an invite.", true)
		return
	if code.is_empty():
		set_status_text("Enter an invite code to redeem.", true)
		return
	if callsign.is_empty():
		callsign = "Mobile Pilot"
	_invite_pending_url = u
	if _redeem_invite_btn != null:
		_redeem_invite_btn.disabled = true
	set_status_text("Redeeming invite code...", false)
	var headers := PackedStringArray(["Content-Type: application/json"])
	var payload := JSON.stringify({"invite_code": code, "display_name": callsign})
	var err := _invite_http.request("%s/api/v2/auth/redeem-invite" % u, headers, HTTPClient.METHOD_POST, payload)
	if err != OK:
		if _redeem_invite_btn != null:
			_redeem_invite_btn.disabled = false
		set_status_text("Invite request failed to start (code %d)." % err, true)


func _on_invite_redeem_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	if _redeem_invite_btn != null:
		_redeem_invite_btn.disabled = false
	if result != HTTPRequest.RESULT_SUCCESS:
		set_status_text("Invite redemption failed: network error (%d)." % result, true)
		return
	var parsed: Variant = JSON.parse_string(body.get_string_from_utf8())
	var d: Dictionary = parsed if parsed is Dictionary else {}
	if response_code != 200 or not bool(d.get("ok", false)):
		var msg := str(d.get("reason", d.get("error", "HTTP %d" % response_code)))
		set_status_text("Invite rejected: %s" % msg, true)
		return
	var new_tok := str(d.get("token", "")).strip_edges()
	if new_tok.is_empty():
		set_status_text("Invite response missing account token.", true)
		return
	var granted_ship := str(d.get("ship_id", "") if d.get("ship_id") != null else "").strip_edges()
	var ship_use := granted_ship if not granted_ship.is_empty() else _ship_edit.text.strip_edges()
	if ship_use.is_empty():
		ship_use = "hesper_01"
	var u := _invite_pending_url if not _invite_pending_url.is_empty() else _url_edit.text.strip_edges().trim_suffix("/")
	_tok_edit.text = new_tok
	_ship_edit.text = ship_use
	if _invite_edit != null:
		_invite_edit.text = ""
	save_mobile_config(u, new_tok, ship_use)
	set_status_text("Invite redeemed as %s — connecting..." % str(d.get("display_name", "Pilot")), false)
	show_connect_screen(false)
	connect_requested.emit(u, new_tok, ship_use)


func _update_mining() -> void:
	var selected := _selected_deposit()
	var data: Dictionary = _pu_client.latest_mining if _pu_client != null and _pu_client.active else {}
	var bridge: Dictionary = _last_orbital.get("bridge_view", {})
	var deposits: Array = bridge.get("nearby_deposits", data.get("deposits", []))
	# Fast-changing ranges should update the readout without closing an open picker.
	var ids := PackedStringArray()
	for deposit in deposits:
		ids.append(str(deposit.get("deposit_id", "")))
	var old_ids := PackedStringArray()
	for deposit in _deposits:
		old_ids.append(str(deposit.get("deposit_id", "")))
	_deposits = deposits
	if ids != old_ids:
		_deposit_select.clear()
		for deposit in deposits:
			_deposit_select.add_item(str(deposit.get("name", deposit.get("deposit_id", ""))))
			_deposit_select.set_item_metadata(_deposit_select.item_count - 1, str(deposit.get("deposit_id", "")))
		if ids.has(selected):
			_deposit_select.select(ids.find(selected))
		selected = _selected_deposit()
	var deposit: Dictionary = deposits[_deposit_select.selected] if not selected.is_empty() else {}
	var can_cmd := bool(_last_orbital.get("can_command_ship", true))
	var linked: bool = _pu_client != null and _pu_client.active and not deposit.is_empty() and can_cmd
	var ready: bool = _pu_client != null and _pu_client.is_ws_subscribed() and not deposit.is_empty() and can_cmd
	_deposit_select.disabled = deposits.is_empty()
	_prospect_btn.disabled = not ready or not bool(deposit.get("prospect_ready", false))
	_extract_btn.disabled = not ready or not bool(deposit.get("extract_ready", false))
	if _fly_deposit_btn != null:
		_fly_deposit_btn.disabled = not linked
	if _skip_deposit_btn != null:
		_skip_deposit_btn.disabled = not linked
	_sync_extract_button_label()
	var hold_txt := "Hold %.0f/%.0f kg · Temp %.0f K" % [
		float(_last_orbital.get("cargo_mass_kg", 0.0)),
		float(_last_orbital.get("cargo_cap_kg", 2000.0)),
		float(_last_orbital.get("temp_k", 300.0)),
	]
	_mining_detail.text = ("No deposits in the current mining survey.\n" + hold_txt) if deposit.is_empty() else (
		"%s  |  %.0f m  |  %.1f m/s relative\n%s  ·  %s" % [
			str(deposit.get("name", selected)), float(deposit.get("range_m", 0.0)),
			float(deposit.get("rel_speed_mps", 0.0)),
			"%s, %.0f kg remaining" % [str(deposit.get("commodity_id", "")).replace("_", " "), float(deposit.get("remaining_kg", 0.0) if deposit.get("remaining_kg") != null else 0.0)]
				if bool(deposit.get("surveyed", false)) else "Unsurveyed",
			hold_txt,
		]
	)


func handle_touch_event(event: InputEvent) -> bool:
	## Process 1-finger orbit drag, 2-finger pinch zoom, and double-tap target lock on the 3D viewport.
	if not _active:
		return false
	if _handle_primary_nav_touch(event):
		return true
	if _open_drawer == "ORBITAL" and _workspace != null:
		return _workspace.handle_mobile_map_touch(event)
	if _flight_view == null or not _open_drawer.is_empty():
		return false
	if _flight_mode and _handle_flight_touch(event):
		return true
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
	for ctrl in [_top_bar, _page_picker, _left_cluster, _right_cluster, _drawer_panel, _connect_modal, _flight_tools]:
		if ctrl != null and ctrl.visible:
			var local: Vector2 = ctrl.get_global_transform_with_canvas().affine_inverse() * pt
			if Rect2(Vector2.ZERO, ctrl.size).has_point(local):
				return true
	return false


func _process(_delta: float) -> void:
	if _active and OS.has_feature("mobile"):
		var height := DisplayServer.virtual_keyboard_get_height()
		if height != _keyboard_height:
			_keyboard_height = height
			_relayout()


func _build_touch_flight() -> void:
	_flight_info = Label.new()
	_flight_info.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_flight_info.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
	_flight_info.add_theme_font_size_override("font_size", 14)
	_root.add_child(_flight_info)
	for title in ["Yaw / pitch", "Strafe / RCS", "Hold ↑ thrust"]:
		var pad := FlightPad.new()
		pad.name = "MobilePad" + str(_pads.size())
		pad.caption = title
		_root.add_child(pad)
		_pads.append(pad)
	_pads[2].vertical_only = true
	_flight_tools = HFlowContainer.new()
	_flight_tools.add_theme_constant_override("h_separation", 6)
	_flight_tools.add_theme_constant_override("v_separation", 4)
	_root.add_child(_flight_tools)
	_aux_axes = CheckButton.new()
	_aux_axes.text = "Roll / lift"
	_aux_axes.custom_minimum_size.y = 48
	_aux_axes.toggled.connect(func(alternate: bool) -> void:
		_reset_pads()
		_pads[0].caption = "Roll / pitch" if alternate else "Yaw / pitch"
		_pads[1].caption = "Strafe / lift" if alternate else "Strafe / RCS"
	)
	_flight_tools.add_child(_aux_axes)
	_sensitivity = OptionButton.new()
	_sensitivity.name = "MobileTouchGainSelect"
	_sensitivity.custom_minimum_size = Vector2(48, 48)
	for label in ["Low gain", "Normal gain", "High gain"]:
		_sensitivity.add_item(label)
	_sensitivity.select(1)
	_sensitivity.item_selected.connect(func(_index: int) -> void:
		_reset_pads()
		_save_touch_tuning()
	)
	_flight_tools.add_child(_sensitivity)
	_deadzone = OptionButton.new()
	_deadzone.name = "MobileTouchDeadzoneSelect"
	_deadzone.custom_minimum_size = Vector2(48, 48)
	for label in ["8% zone", "16% zone", "24% zone"]:
		_deadzone.add_item(label)
	_deadzone.item_selected.connect(func(_index: int) -> void:
		_reset_pads()
		_save_touch_tuning()
	)
	_flight_tools.add_child(_deadzone)
	_sync_touch_flight_visibility()


func _layout_touch_flight(origin: Vector2, safe_size: Vector2, cluster_h: float) -> void:
	_flight_info.position = origin + Vector2(4.0, 118.0)
	_flight_info.size.x = maxf(0.0, safe_size.x - 8.0)
	var pad_h := clampf(safe_size.y - cluster_h - 194.0, 48.0, 112.0)
	var pad_w := clampf(safe_size.x * 0.21, 70.0, 154.0)
	var pad_top := maxf(188.0, safe_size.y - cluster_h - pad_h - 4.0)
	_flight_tools.position = origin + Vector2(0.0, maxf(138.0, pad_top - 50.0))
	_flight_tools.size = Vector2(safe_size.x, 48.0)
	_pads[0].position = origin + Vector2(0.0, pad_top)
	_pads[1].position = origin + Vector2(safe_size.x - pad_w, pad_top)
	_pads[2].position = origin + Vector2(safe_size.x - pad_w * 2.0 - 4.0, pad_top)
	for pad in _pads:
		pad.size = Vector2(pad_w, pad_h)
	_sync_touch_flight_visibility()


func _is_docked() -> bool:
	return str(_last_snapshot.get("dock_state", "")) == "HARD_LATCH"


func _flight_readout(dock: Dictionary) -> String:
	if _last_snapshot.is_empty() or (_pu_client == null or not _pu_client.is_online_fresh()):
		return "Waiting for live flight telemetry"
	var assist := str(_last_snapshot.get("assist_mode", "MANUAL")).replace("_", " ").capitalize()
	var text := "%s · %s · %.0f%% input / %.0f%% drive" % [
		"Touch flight" if _flight_mode else "Camera view", assist,
		100.0 * float(touch_demand().throttle),
		100.0 * float(_last_snapshot.get("delivered", 0.0))]
	if not dock.is_empty() and not _is_docked():
		return text + " · Berth %.0f m · %.1f m/s relative · %.0f° off axis · %s" % [
			float(dock.get("range_m", 0.0)), float(dock.get("rel_speed_mps", 0.0)),
			float(dock.get("angle_deg", 0.0)), "Latch ready" if dock.get("corridor_ok", false) else "Outside latch limits"]
	return text + (" · Docked" if _is_docked() else " · Range %.0f m · %.1f m/s closing" % [
		float(_last_snapshot.get("range_m", 0.0)), float(_last_snapshot.get("closing_mps", 0.0))])


func _sync_touch_flight_visibility() -> void:
	_flight_btn.text = "Camera view" if _flight_mode else "Fly"
	_flight_info.visible = _open_drawer.is_empty()
	_flight_tools.visible = _flight_mode and _open_drawer.is_empty()
	for pad in _pads:
		pad.visible = _flight_tools.visible


func _reset_pads() -> void:
	for pad in _pads:
		if pad.finger >= 0:
			pad.reset()


func cancel_interaction() -> void:
	_nav_fingers.clear()
	_active_touches.clear()
	_last_tap_ms = 0
	_prev_pinch_dist = -1.0
	if _workspace != null:
		_workspace.cancel_mobile_map_touch()
	clear_flight_touch()


func clear_flight_touch() -> void:
	if not _flight_mode:
		return
	_flight_mode = false
	_reset_pads()
	_sync_touch_flight_visibility()


func touch_demand() -> Dictionary:
	if not _flight_mode or not _touch_ready:
		return Pilot.NEUTRAL
	var o: Vector2 = _pads[0].value
	var t: Vector2 = _pads[1].value
	var alternate := _aux_axes.button_pressed
	var rate := Vector3(-o.x, o.y, 0.0) if alternate else Vector3(0.0, o.y, -o.x)
	var translation := Vector3(0.0, -t.x, -t.y) if alternate else Vector3(-t.y, -t.x, 0.0)
	return Pilot._demand(-_pads[2].value.y, translation, rate)


func _handle_flight_touch(event: InputEvent) -> bool:
	if event is InputEventScreenTouch:
		if event.canceled:
			clear_flight_touch()
			return true
		for pad in _pads:
			if not event.pressed and pad.finger == event.index:
				pad.reset()
				return true
			var point: Vector2 = pad.get_global_transform_with_canvas().affine_inverse() * event.position
			if event.pressed and Rect2(Vector2.ZERO, pad.size).has_point(point):
				if pad.finger < 0 and _touch_ready:
					pad.begin(event.index, point)
				return true
	elif event is InputEventScreenDrag:
		for pad in _pads:
			if pad.finger == event.index:
				var point: Vector2 = pad.get_global_transform_with_canvas().affine_inverse() * event.position
				pad.move(point, [0.08, 0.16, 0.24][_deadzone.selected], [0.65, 1.0, 1.45][_sensitivity.selected])
				return true
	return false


func _primary_nav_at(point: Vector2) -> Button:
	for button: Button in _top_bar.get_children():
		var local := button.get_global_transform_with_canvas().affine_inverse() * point
		if Rect2(Vector2.ZERO, button.size).has_point(local):
			return button
	return null


func _handle_primary_nav_touch(event: InputEvent) -> bool:
	# Mouse emulation serves ordinary widgets and scrolling. Primary navigation
	# also accepts a second finger while a flight pad or the map owns the first.
	if event is InputEventMouseButton and event.device == InputEvent.DEVICE_ID_EMULATION:
		if event.pressed:
			_nav_mouse_captured = _primary_nav_at(event.position) != null
			return _nav_mouse_captured
		var captured := _nav_mouse_captured
		_nav_mouse_captured = false
		return captured
	if event is InputEventScreenDrag:
		if _nav_fingers.has(event.index):
			if _primary_nav_at(event.position) != _nav_fingers[event.index]:
				_nav_fingers[event.index] = null
			return true
	elif event is InputEventScreenTouch:
		var button := _primary_nav_at(event.position)
		if event.pressed and not event.canceled:
			if button == null:
				return false
			_nav_fingers[event.index] = button
		elif _nav_fingers.has(event.index):
			var origin: Button = _nav_fingers[event.index]
			_nav_fingers.erase(event.index)
			if not event.canceled and button != null and button == origin:
				if button == _pages_btn:
					_select_page("" if _open_drawer == "PAGES" else "PAGES")
				else:
					_select_page("ORBITAL" if button == _drawer_btns["ORBITAL"] else "")
		else:
			return false
		return true
	return false
