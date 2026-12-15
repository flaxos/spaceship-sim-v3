extends PanelContainer
## Renders an operations brief and choices from the live ship snapshot.

const ExpanseTheme = preload("res://theme/expanse_theme.gd")
const Tokens = preload("res://theme/expanse_tokens.gd")
const Holotable = preload("res://tactical_holotable_3d.gd")
const Frame = preload("res://frame.gd")
const ThermalHistory = preload("res://thermal_history.gd")

signal action_requested(action: String, serial: int)
signal seat_requested(action: String, seat: String)
signal open_cic_requested
signal crew_requested
signal closed

const EXPERIENCE := [
	["CADET", "Cadet", "Show coaching alongside each task."],
	["QUALIFIED", "Qualified", "Show the full panel and keep coaching in the inspector."],
	["VETERAN", "Veteran", "Keep coaching collapsed. The same exercise checks apply."],
]
const BASE_HELP := "Read the duty line to see which watch is responsible. Match the labelled nose and motion on the holotable before acting. Pins are shared annotations. A request is confirmed when the ship reports the result in the activity log."
const FLIGHT_VIEW_LABELS := {
	"HELM_COCKPIT": "Flight deck", "CONSOLE_LOOK": "Console view",
	"ORBIT_EXTERIOR": "Exterior orbit", "TARGET_TRACK": "Track view",
}
const CAMERA_WALL_LABELS := {
	"FWD_OPTICAL": "Forward optical", "AFT_RETRO": "Aft",
	"DOCK_CAM": "Docking", "SYNTHETIC_WIRE": "Synthetic wireframe",
}

var monitor_only := false
var _map: Control
var _map_column: VBoxContainer
var _map_scroll: ScrollContainer
var _frame_btn: Button
var _view_btn: Button
var _focus_btn: Button
var _heat_btn: Button
var _help_btn: Button
var _crew_btn: Button
var _claim_btn: Button
var _mode: OptionButton
var _scroll: ScrollContainer
var _title: Label
var _status: Label
var _stage: Label
var _brief: Label
var _hint: Label
var _inspector: Label
var _metrics: Label
var _thermal: Control
var _task: VBoxContainer
var _log: Label
var _feedback: Label
var _motion: Label
var _camera: Label
var _pins: Label
var _pin_select: OptionButton
var _options: VBoxContainer
var _option_buttons: Dictionary = {}
var _snapshot: Dictionary = {}
var _view: Dictionary = {}
var _option_sig := ""
var _selected_contact := ""
var _scope := ""
var _palette := "DEFAULT"
var _scale := 1.0
var _fresh := false
var _previous_owned_claim := false
var _focused_layout := false
var _pending_seq := 0
var _pending_revision := -1
var _pending_text := ""
var _have_ack := false
var _restore_action_focus := false
var _last_map_tick := -1
var _pin_sig := ""
var _previous_stage := ""
var _frame_fell_back := false
var _live_color_labels: Dictionary = {}


func _ready() -> void:
	visible = false
	custom_minimum_size = Vector2(560, 250) if not monitor_only else Vector2.ZERO
	var root := VBoxContainer.new()
	root.add_theme_constant_override("separation", 6)
	add_child(root)

	var header := HBoxContainer.new()
	header.add_theme_constant_override("separation", 5)
	root.add_child(header)
	_title = _label(19, "accent_amber")
	_title.clip_text = true
	_title.size_flags_horizontal = SIZE_EXPAND_FILL
	header.add_child(_title)
	_focus_btn = _button("Focus", "Expand the task and activity log")
	_focus_btn.pressed.connect(_toggle_focused_layout)
	header.add_child(_focus_btn)
	var cic_btn := _button("CIC [\\]", "Open the full-screen 3D CIC command view [\\]")
	cic_btn.add_theme_color_override("font_color", Tokens.color("DEFAULT", "accent_teal"))
	cic_btn.pressed.connect(func() -> void: open_cic_requested.emit())
	header.add_child(cic_btn)
	_heat_btn = _button("Heat", "Read Engineering’s shared heat history")
	_heat_btn.hide()
	_heat_btn.pressed.connect(show_heat_history)
	header.add_child(_heat_btn)
	_help_btn = _button("? Help", "Open the Tactical instrument inspector")
	_help_btn.toggle_mode = true
	_help_btn.toggled.connect(func(is_open: bool) -> void:
		_inspector.visible = is_open
		if is_open:
			_scroll.ensure_control_visible.call_deferred(_inspector)
	)
	header.add_child(_help_btn)
	_crew_btn = _button("Crew", "Review seats and change ships in the crew lobby")
	_crew_btn.pressed.connect(func() -> void: crew_requested.emit())
	header.add_child(_crew_btn)
	var close_btn := _button("Close", "Close Tactical")
	close_btn.pressed.connect(func() -> void: closed.emit())
	header.add_child(close_btn)
	for button in [_focus_btn, cic_btn, _help_btn, _crew_btn, close_btn]:
		button.visible = not monitor_only

	_status = _label(12, "accent_teal")
	_status.clip_text = true
	root.add_child(_status)
	var columns := HBoxContainer.new()
	columns.size_flags_horizontal = SIZE_EXPAND_FILL
	columns.size_flags_vertical = SIZE_EXPAND_FILL
	columns.add_theme_constant_override("separation", 10)
	root.add_child(columns)
	_map_scroll = _make_scroll()
	_map_scroll.size_flags_horizontal = SIZE_EXPAND_FILL
	_map_scroll.custom_minimum_size.x = 280
	_map_scroll.visible = not monitor_only
	columns.add_child(_map_scroll)
	_map_column = VBoxContainer.new()
	_map_column.size_flags_horizontal = SIZE_EXPAND_FILL
	_map_scroll.add_child(_map_column)
	if not monitor_only:
		_build_map()

	var right := VBoxContainer.new()
	right.size_flags_horizontal = SIZE_EXPAND_FILL
	right.custom_minimum_size.x = 235
	right.add_theme_constant_override("separation", 6)
	columns.add_child(right)
	_stage = _label(16, "ink", true)
	_stage.add_theme_font_override("font", ExpanseTheme.display_bold())
	right.add_child(_stage)
	_scroll = _make_scroll()
	right.add_child(_scroll)
	var task := VBoxContainer.new()
	_task = task
	task.size_flags_horizontal = SIZE_EXPAND_FILL
	task.add_theme_constant_override("separation", 6)
	_scroll.add_child(task)
	_brief = _label(14, "ink", true)
	task.add_child(_brief)
	_hint = _label(13, "accent_teal", true)
	task.add_child(_hint)

	_claim_btn = _button("Claim watch", "Claim or switch to the watch responsible for this task")
	_claim_btn.pressed.connect(_toggle_seat)
	task.add_child(_claim_btn)
	_mode = OptionButton.new()
	_mode.tooltip_text = "Tutorial presentation"
	_mode.custom_minimum_size.y = 30
	for entry in EXPERIENCE:
		_mode.add_item(entry[1])
		_mode.set_item_tooltip(_mode.item_count - 1, entry[2])
	_mode.item_selected.connect(_select_mode)
	task.add_child(_mode)
	_options = VBoxContainer.new()
	_options.add_theme_constant_override("separation", 4)
	task.add_child(_options)
	_feedback = _label(13, "accent_amber", true)
	task.add_child(_feedback)

	_inspector = _label(13, "accent_teal", true)
	_inspector.visible = false
	task.add_child(_inspector)
	_metrics = _label(13, "muted", true)
	if monitor_only:
		task.add_child(_metrics)
	else:
		_map_column.add_child(_metrics)
	_log = _label(13, "ink", true)
	task.add_child(_log)
	if not monitor_only:
		_thermal = ThermalHistory.new()
		_map_column.add_child(_thermal)
	set_presentation(_palette, _scale)
	update_state({}, false)


func _build_map() -> void:
	var controls := HBoxContainer.new()
	_map_column.add_child(controls)
	var title := _label(12, "accent_teal")
	title.text = "CIC HOLOTABLE"
	title.clip_text = true
	title.size_flags_horizontal = SIZE_EXPAND_FILL
	controls.add_child(title)
	_frame_btn = _button("INERTIAL", "Cycle reference frame")
	_frame_btn.pressed.connect(func() -> void:
		_frame_fell_back = false
		if _map.reference_frame() == "SHIP-REL" and not _contact_available():
			_map.set_reference_frame("INERTIAL")
		else:
			_map.cycle_reference_frame()
	)
	controls.add_child(_frame_btn)
	_view_btn = _button("ISO", "Cycle isometric, top, and side views")
	_view_btn.pressed.connect(func() -> void: _map.cycle_view())
	controls.add_child(_view_btn)

	_map = Holotable.new()
	_map.custom_minimum_size = Vector2(278, 174)
	_map.configure_preset("TACTICAL")
	_map.set_reference_frame("INERTIAL")
	_map.frame_changed.connect(func(frame: String) -> void: _frame_btn.text = frame)
	_map.view_changed.connect(func(next_view: String) -> void: _view_btn.text = next_view)
	_map.target_picked.connect(func(contact: String) -> void:
		_selected_contact = contact
		_map.update_plot(_snapshot, contact)
	)
	_map_column.add_child(_map)
	_motion = _label(13, "ink", true)
	_map_column.add_child(_motion)
	_camera = _label(12, "muted", true)
	_camera.tooltip_text = "The cockpit camera and the holotable reference frame are independent."
	_map_column.add_child(_camera)
	_pins = _label(13, "muted", true)
	_map_column.add_child(_pins)
	_pin_select = OptionButton.new()
	_pin_select.tooltip_text = "Inspect a pinned contact on the map"
	_pin_select.fit_to_longest_item = false
	_pin_select.custom_minimum_size.y = 30
	_pin_select.item_selected.connect(func(index: int) -> void:
		_selected_contact = str(_pin_select.get_item_metadata(index))
		_map.update_plot(_snapshot, _selected_contact)
	)
	_map_column.add_child(_pin_select)


func update_state(snapshot: Dictionary, fresh: bool = true) -> void:
	var boarded: bool = fresh and _snapshot.get("epoch") == snapshot.get("epoch") and \
		_snapshot.get("session") == snapshot.get("session") and _snapshot.get("ship_id") != snapshot.get("ship_id")
	_snapshot = snapshot
	var tact: Variant = snapshot.get("tactical", {})
	_view = tact if tact is Dictionary else {}
	_fresh = fresh
	var scope := "%s|%s|%s" % [snapshot.get("epoch", ""), snapshot.get("ship_id", ""), snapshot.get("session", "")]
	if scope != _scope:
		_scope = scope
		_clear_pending()
		_pending_text = ""
		_last_map_tick = -1
		_selected_contact = ""
		_frame_fell_back = false
	if _pending_seq != 0 and (_have_ack and int(snapshot.get("revision", -1)) > _pending_revision):
		_clear_pending()

	var available := not _view.is_empty()
	var required_seat := str(_view.get("owner", ""))
	var desired_seat := _seat_for_claim()
	var held: Array = snapshot.get("held_seats", [])
	var current_progress := int(_view.get("step", 0))
	var total := int(_view.get("total", 0))
	var status_txt := str(_view.get("state", "")).replace("_", " ").capitalize()
	_title.text = str(_view.get("title", "Tactical operations"))
	_title.tooltip_text = _title.text
	_stage.text = "%d / %d   %s" % [current_progress, total, _view.get("stage", "")] if available else "Station unavailable"
	if _stage.text != _previous_stage:
		_previous_stage = _stage.text
		_scroll.scroll_vertical = 0
	_brief.text = str(_view.get("brief", "")) if available else ("Choose a Tactical operations mission to open its task list." if fresh else "Waiting for the ship’s mission brief.")
	_status.text = "%s  ·  %s  ·  %s" % [str(snapshot.get("ship_id", "")).to_upper(), _watch_status(required_seat), status_txt] if available else "No active Tactical exercise"
	var duty := str(_view.get("role", ""))
	if available and duty != required_seat and not duty.is_empty():
		_status.text += "  ·  %s duty delegated" % duty.capitalize()
	if not fresh:
		_status.text = "Link waiting" if snapshot.is_empty() else "Telemetry stale · last confirmed revision %s" % snapshot.get("revision", "—")
	_status.tooltip_text = _status.text
	var hint := str(_view.get("hint", ""))
	_hint.text = hint
	_hint.visible = available and not hint.is_empty() and _view.get("mode") == "CADET" and not monitor_only
	_inspector.text = BASE_HELP + ("\n\n" + hint if not hint.is_empty() else "")
	_claim_btn.visible = not monitor_only and available and not desired_seat.is_empty()
	_claim_btn.disabled = not fresh or not _can_claim(desired_seat)
	var release := desired_seat in held
	if release and not _previous_owned_claim and _claim_btn.has_focus():
		focus_open.call_deferred()
	_previous_owned_claim = release
	var must_release := not release and not held.is_empty() and not bool(snapshot.get("solo_mode", false))
	_claim_btn.text = "Release %s to claim %s" % [str(held[0]).capitalize(), desired_seat.capitalize()] if must_release else "%s %s" % ["Release" if release else "Claim", desired_seat.capitalize()]
	_claim_btn.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
	_claim_btn.tooltip_text = _claim_btn.text
	_crew_btn.visible = fresh and available and not monitor_only
	_focus_btn.visible = available and not monitor_only and int(_view.get("sprint", 0)) >= 54
	_mode.visible = int(_view.get("sprint", 0)) == 52 and not monitor_only
	_mode.disabled = not _mode_authorized() or _pending_seq != 0
	for i in range(EXPERIENCE.size()):
		if EXPERIENCE[i][0] == _view.get("mode", "CADET"):
			_mode.select(i)
			break
	var metric_rows := _format_rows(_view.get("metrics", []), "  ·  ")
	_metrics.text = "\n".join(metric_rows)
	_metrics.visible = available and not metric_rows.is_empty()
	var log_rows := _format_rows(_view.get("log", []), "  ", true)
	_log.text = ("Recent activity\n" + "\n".join(log_rows)) if available and not log_rows.is_empty() and not monitor_only else ""
	_log.visible = not _log.text.is_empty()
	if _thermal != null:
		_thermal.update_state(snapshot, fresh)
		_heat_btn.visible = _thermal.visible
	_feedback.text = _pending_text
	_feedback.visible = not _pending_text.is_empty()
	_sync_options(_view.get("options", []))
	if boarded and available:
		_focus_after_boarding.call_deferred()
	if _restore_action_focus and _pending_seq == 0 and has_available_action():
		_restore_action_focus = false
		var focus := get_viewport().gui_get_focus_owner()
		if focus == null or _options.is_ancestor_of(focus):
			focus_open.call_deferred()
	if _map != null:
		_map_scroll.visible = available and not _focused_layout
		if _map_scroll.visible:
			_update_map(snapshot)


func _format_rows(rows: Variant, separator: String, chronological: bool = false) -> PackedStringArray:
	var lines := PackedStringArray()
	if not rows is Array:
		return lines
	if chronological:
		for i in range(rows.size() - 1, maxi(-1, rows.size() - 7), -1):
			var row: Variant = rows[i]
			if row is Array and row.size() >= 2:
				lines.append("%.1fs%s%s" % [float(row[0]) / 60.0, separator, row[1]])
	else:
		for row in rows:
			if row is Array and row.size() >= 2:
				lines.append("%s%s%s" % [row[0], separator, row[1]])
	return lines


func _update_map(snapshot: Dictionary) -> void:
	var revision := int(snapshot.get("revision", -1))
	if revision == _last_map_tick:
		return
	_last_map_tick = revision
	if not _contact_available():
		_selected_contact = ""
		if _map.reference_frame() == "TGT-REL":
			_map.set_reference_frame("SHIP-REL")
			_frame_fell_back = true
	_map.update_plot(snapshot, _selected_contact)
	var motion := Frame.wire_vector(snapshot.get("velocity_mps", [0., 0., 0.]))
	var nose := Frame.wire_orientation(snapshot.get("q", [1., 0., 0., 0.])) * Vector3.RIGHT
	var course := "No drift"
	if motion.length() > 0.01:
		var bearing := fposmod(rad_to_deg(atan2(-motion.y, motion.x)), 360.0)
		var elevation := rad_to_deg(atan2(motion.z, Vector2(motion.x, motion.y).length()))
		course = "%03.0f°  %+03.0f° el  ·  %.2f m/s" % [bearing, elevation, motion.length()]
		if nose.dot(motion.normalized()) < -0.75:
			course += "  ·  Tail-first"
	_motion.text = "Nose   %03.0f°  %+03.0f° pitch\nInertial motion   %s" % [
		float(snapshot.get("heading_deg", 0.0)), float(snapshot.get("pitch_deg", 0.0)), course,
	]
	var pins: Array = snapshot.get("cic_pins", [])
	var names := PackedStringArray()
	var selectable: Array = []
	for pin in pins:
		if pin is Dictionary:
			var caption := str(pin.get("label", "")).strip_edges()
			if caption.is_empty():
				caption = str(pin.get("target_id", pin.get("kind", "Pin")))
			names.append(caption)
			var target: Variant = pin.get("target_id")
			if target is String and snapshot.get("tracks", {}).has(target):
				selectable.append(["%s  ·  %s" % [caption, target.replace("_", " ").to_upper()], target])
	_pins.text = "Shared pins   " + (" · ".join(names) if not names.is_empty() else "None")
	if _frame_fell_back:
		_pins.text += "\nReference lost · ship-relative frame"
	_pin_select.visible = not selectable.is_empty()
	if str(selectable) != _pin_sig:
		_pin_sig = str(selectable)
		_pin_select.clear()
		_pin_select.add_item("Inspect a pinned contact")
		_pin_select.set_item_metadata(0, "")
		for pair in selectable:
			_pin_select.add_item(pair[0])
			_pin_select.set_item_metadata(_pin_select.item_count - 1, pair[1])


func _contact_available() -> bool:
	var track: Variant = _snapshot.get("tracks", {}).get(_selected_contact)
	return track is Dictionary and not bool(track.get("lost", false)) and track.get("position_m") is Array


func set_camera_label(mode: String) -> void:
	if _camera == null:
		return
	var label := str(FLIGHT_VIEW_LABELS.get(mode, mode.replace("_", " ").capitalize()))
	if mode == "HELM_COCKPIT" and (_snapshot.get("bridge_class") == "LARGE_CIC" or bool(_snapshot.get("bridge_shutter_closed", false))):
		label = str(CAMERA_WALL_LABELS.get(_snapshot.get("cam_wall_mode"), label))
	_camera.text = "Cockpit view   " + label


func _sync_options(options: Variant) -> void:
	var signature := str(options)
	if signature != _option_sig:
		var had_focus := _options.is_ancestor_of(get_viewport().gui_get_focus_owner()) if get_viewport().gui_get_focus_owner() != null else false
		_option_sig = signature
		for child in _options.get_children():
			_options.remove_child(child)
			child.queue_free()
		_option_buttons.clear()
		if options is Array and not monitor_only:
			for item in options:
				if item is Array and item.size() >= 2:
					var action := str(item[0])
					var btn := _button(str(item[1]), "Send this decision to the ship")
					btn.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
					btn.tooltip_text = btn.text
					btn.pressed.connect(func() -> void: submit_action(action))
					_options.add_child(btn)
					_option_buttons[action] = btn
		if had_focus:
			focus_open.call_deferred()
	for button in _option_buttons.values():
		(button as Button).disabled = not _authorized(str(_view.get("owner", ""))) or _pending_seq != 0


func focus_open() -> void:
	if monitor_only or not is_visible_in_tree():
		return
	if _claim_btn.visible and not _claim_btn.disabled and str(_view.get("owner", "")) not in _snapshot.get("held_seats", []):
		_claim_btn.grab_focus()
		return
	for button in _option_buttons.values():
		if not (button as Button).disabled:
			(button as Button).grab_focus()
			return
	_help_btn.grab_focus()


func _focus_after_boarding() -> void:
	if monitor_only or not is_visible_in_tree() or _claim_btn.disabled:
		return
	var focus := get_viewport().gui_get_focus_owner()
	if focus == null or (focus == _help_btn and not _help_btn.button_pressed):
		focus_open()


func focused_claim_caption() -> String:
	if _claim_btn != null and _claim_btn.has_focus() and not _claim_btn.disabled:
		return _claim_btn.text
	return ""


func manages_focus() -> bool:
	var focus := get_viewport().gui_get_focus_owner()
	return is_visible_in_tree() and focus != null and is_ancestor_of(focus)


func has_available_action() -> bool:
	for button in _option_buttons.values():
		if not (button as Button).disabled:
			return true
	return false


func action_available(action: String) -> bool:
	return _option_buttons.has(action) and not _option_buttons[action].disabled


func submit_action(action: String) -> void:
	var serial := int(_view.get("serial", -1))
	if action_available(action) and serial >= 0:
		action_requested.emit(action, serial)


func mark_pending(seq: int) -> void:
	if seq > 0:
		var focus := get_viewport().gui_get_focus_owner()
		_restore_action_focus = focus != null and _options.is_ancestor_of(focus)
		_pending_seq = seq
		_pending_revision = int(_snapshot.get("revision", -1))
		_pending_text = "Awaiting confirmation"
		_have_ack = false
		update_state(_snapshot, _fresh)


func handle_ack(ack: Dictionary) -> void:
	if _pending_seq == 0 or int(ack.get("seq", 0)) != _pending_seq:
		return
	if ack.get("status") in ["accepted", "limited"]:
		_have_ack = true
		_pending_revision = maxi(_pending_revision, int(ack.get("revision", -1)) - 1)
		_pending_text = ""
	else:
		var reason := str(ack.get("reason", "request refused")).replace("_", " ").capitalize()
		_clear_pending()
		_pending_text = reason
	update_state(_snapshot, _fresh)


func _clear_pending() -> void:
	_pending_seq = 0
	_pending_revision = -1
	_have_ack = false


func _watch_status(seat: String) -> String:
	if seat.is_empty():
		return "Crew review"
	var owner: Variant = _snapshot.get("seat_owners", {}).get(seat)
	if seat in _snapshot.get("held_seats", []):
		return "%s / YOUR WATCH" % seat.to_upper()
	return "%s / %s" % [seat.to_upper(), "VACANT" if owner == null else "CREW HELD"]


func _seat_for_claim() -> String:
	var enabled: Array = _snapshot.get("enabled_seats", [])
	var requested := str(_view.get("owner", ""))
	if requested in enabled:
		return requested
	if "tactical" in enabled:
		return "tactical"
	if "ops" in enabled and int(_view.get("sprint", 0)) == 52:
		return "ops"
	return ""


func _can_claim(seat: String) -> bool:
	return seat in _snapshot.get("held_seats", []) or _snapshot.get("seat_owners", {}).get(seat) == null


func _authorized(seat: String) -> bool:
	return _fresh and not monitor_only and not seat.is_empty() and seat in _snapshot.get("held_seats", [])


func _mode_authorized() -> bool:
	if int(_view.get("sprint", 0)) != 52 or _view.get("state") != "ACTIVE":
		return false
	return _authorized("tactical") or ("tactical" not in _snapshot.get("enabled_seats", []) and _authorized("ops"))


func _select_mode(index: int) -> void:
	if _mode_authorized() and _pending_seq == 0 and _view.get("mode") != EXPERIENCE[index][0]:
		action_requested.emit("mode_" + str(EXPERIENCE[index][0]).to_lower(), int(_view.get("serial", -1)))


func _toggle_seat() -> void:
	var seat := _seat_for_claim()
	if not _fresh or seat.is_empty() or not _can_claim(seat):
		return
	var held: Array = _snapshot.get("held_seats", [])
	var action := "release" if seat in held else "claim"
	if action == "claim" and not held.is_empty() and not bool(_snapshot.get("solo_mode", false)):
		action = "release"
		seat = str(held[0])
	seat_requested.emit(action, seat)


func _toggle_focused_layout() -> void:
	_focused_layout = not _focused_layout
	_map_scroll.visible = not _focused_layout
	if _focused_layout:
		_metrics.reparent(_task)
		_task.move_child(_metrics, _log.get_index())
		if _thermal != null:
			_thermal.reparent(_task)
	else:
		_metrics.reparent(_map_column)
		if _thermal != null:
			_thermal.reparent(_map_column)
	_focus_btn.text = "Show map" if _focused_layout else "Focus"


func show_heat_history() -> void:
	if _thermal == null or not _thermal.visible:
		return
	if not _focused_layout:
		_toggle_focused_layout()
	_task.move_child(_thermal, 0)
	_scroll.scroll_vertical = 0


func set_presentation(palette: String, scale: float) -> void:
	_palette = Tokens.normalize_mode(palette)
	_scale = scale
	theme = ExpanseTheme.build_theme(_palette, scale)
	ExpanseTheme.apply_glass_panel(self, "accent_teal", _palette, 9, 1)
	for node in _live_color_labels:
		var entry: Array = _live_color_labels[node]
		(node as Label).add_theme_color_override("font_color", Tokens.color(_palette, entry[1]))
		(node as Label).add_theme_font_size_override("font_size", int(round(float(entry[0]) * scale)))
	if _map != null:
		_map.set_palette_mode(_palette)
	if _thermal != null:
		_thermal.apply_palette(_palette)


func _label(points: int, token: String, wrapping: bool = false) -> Label:
	var label := Label.new()
	if wrapping:
		label.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	label.mouse_filter = MOUSE_FILTER_IGNORE
	_live_color_labels[label] = [points, token]
	return label


func _make_scroll() -> ScrollContainer:
	var scroll := ScrollContainer.new()
	scroll.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
	scroll.follow_focus = true
	scroll.size_flags_vertical = SIZE_EXPAND_FILL
	return scroll


func _button(caption: String, tooltip: String) -> Button:
	var button := Button.new()
	button.text = caption
	button.tooltip_text = tooltip
	button.custom_minimum_size.y = 30
	return button
