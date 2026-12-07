extends PanelContainer

signal command_submitted(line: String)
signal panel_closed

var _log: RichTextLabel
var _input: LineEdit


func _ready() -> void:
	visible = false
	custom_minimum_size = Vector2(560, 260)
	var style := StyleBoxFlat.new()
	style.bg_color = Color(0.024, 0.039, 0.071, 0.96)
	style.border_color = Color("ffb275")
	style.set_border_width_all(2)
	style.set_corner_radius_all(12)
	style.set_content_margin_all(12)
	add_theme_stylebox_override("panel", style)

	var vbox := VBoxContainer.new()
	vbox.add_theme_constant_override("separation", 8)
	add_child(vbox)

	var header := HBoxContainer.new()
	vbox.add_child(header)
	var title := Label.new()
	title.text = "SHIPOS // EMERGENCY & BACKUP TERMINAL  [F1 / ~ TO CLOSE]"
	title.add_theme_color_override("font_color", Color("ffb275"))
	title.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	header.add_child(title)

	var actions := HBoxContainer.new()
	actions.add_theme_constant_override("separation", 6)
	vbox.add_child(actions)
	for pair in [
		["STATUS", "status"],
		["ALERTS", "alerts"],
		["HOLD", "hold"],
		["KILLVEL", "killvel"],
		["ABORT", "abort"],
		["CUT", "cut"],
		["RESET HUD", "breaker hud reset"],
	]:
		var btn := Button.new()
		btn.text = pair[0]
		var cmd: String = pair[1]
		btn.pressed.connect(func() -> void: command_submitted.emit(cmd))
		actions.add_child(btn)

	_log = RichTextLabel.new()
	_log.custom_minimum_size = Vector2(0, 145)
	_log.scroll_following = true
	_log.selection_enabled = true
	_log.add_theme_color_override("default_color", Color("8de4dd"))
	vbox.add_child(_log)

	_input = LineEdit.new()
	_input.placeholder_text = "Type command (help, status, goto approach_beacon, power 60, cut)..."
	_input.text_submitted.connect(_on_submit)
	vbox.add_child(_input)


func toggle_open() -> void:
	visible = not visible
	if visible:
		_input.grab_focus()
	else:
		_input.release_focus()
		panel_closed.emit()


func has_text_focus() -> bool:
	return visible and _input.has_focus()


func append_line(text: String, color_hex: String = "8de4dd") -> void:
	if _log == null:
		return
	_log.push_color(Color(color_hex))
	_log.append_text(text + "\n")
	_log.pop()


func _on_submit(text: String) -> void:
	var trimmed := text.strip_edges()
	_input.clear()
	if trimmed.is_empty():
		return
	append_line("> " + trimmed, "f2ecdf")
	command_submitted.emit(trimmed)
