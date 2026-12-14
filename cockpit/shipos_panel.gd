extends PanelContainer

const ExpanseTheme = preload("res://theme/expanse_theme.gd")

signal command_submitted(line: String)
signal chat_submitted(text: String)
signal draft_requested(line: String)
signal draft_confirmed(draft_id: Variant, accept: bool)
signal panel_closed

var _log: RichTextLabel
var _input: LineEdit
var _draft_box: PanelContainer
var _draft_lbl: Label
var _alert_lbl: Label
var _active_draft_id: Variant = null
var _last_chat_id := 0


func _ready() -> void:
	visible = false
	custom_minimum_size = Vector2(560, 300)
	theme = ExpanseTheme.build_theme()
	ExpanseTheme.apply_glass_panel(self, "accent_amber", "DEFAULT", 10, 2)

	var vbox := VBoxContainer.new()
	vbox.add_theme_constant_override("separation", 8)
	add_child(vbox)

	var header := HBoxContainer.new()
	vbox.add_child(header)
	var title := Label.new()
	title.text = "SHIPOS // TERMINAL, CREW CHAT & PHRASE PLAN  [F1 / ~ TO CLOSE]"
	title.add_theme_color_override("font_color", Color("ffb275"))
	title.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	header.add_child(title)

	var actions := HBoxContainer.new()
	actions.add_theme_constant_override("separation", 6)
	vbox.add_child(actions)
	for pair in [
		["STATUS", "status"],
		["ALERTS", "alerts"],
		["ACK ALL", "ack all"],
		["HOLD", "hold"],
		["STOP DRIFT", "killvel"],
		["THERMAL SAFE", "standby thermal"],
		["CUT", "cut"],
		["RESTORE HUD", "breaker hud reset"],
	]:
		var btn := Button.new()
		btn.text = pair[0]
		var cmd: String = pair[1]
		btn.pressed.connect(func() -> void: command_submitted.emit(cmd))
		actions.add_child(btn)

	var combat_actions := HBoxContainer.new()
	combat_actions.add_theme_constant_override("separation", 6)
	vbox.add_child(combat_actions)
	var c_lbl := Label.new()
	c_lbl.text = "COMBAT:"
	c_lbl.add_theme_font_size_override("font_size", 10)
	c_lbl.add_theme_color_override("font_color", Color("ffb275"))
	combat_actions.add_child(c_lbl)
	for cpair in [
		["LOCK TGT", "lock"],
		["SALVO x2", "salvo 2"],
		["PDC BURST", "pdcburst"],
		["PDC AUTO", "pdc both"],
		["LAUNCH CM", "chaff"],
	]:
		var cbtn := Button.new()
		cbtn.text = cpair[0]
		var ccmd: String = cpair[1]
		cbtn.pressed.connect(func() -> void: command_submitted.emit(ccmd))
		combat_actions.add_child(cbtn)

	_alert_lbl = Label.new()
	_alert_lbl.text = "ALERTS: NONE"
	_alert_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	vbox.add_child(_alert_lbl)

	_draft_box = PanelContainer.new()
	_draft_box.visible = false
	var dstyle := StyleBoxFlat.new()
	dstyle.bg_color = Color(0.06, 0.09, 0.14, 0.95)
	dstyle.border_color = Color("8de4dd")
	dstyle.set_border_width_all(1)
	dstyle.set_content_margin_all(6)
	_draft_box.add_theme_stylebox_override("panel", dstyle)
	vbox.add_child(_draft_box)

	var drow := HBoxContainer.new()
	drow.add_theme_constant_override("separation", 6)
	_draft_box.add_child(drow)
	_draft_lbl = Label.new()
	_draft_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_draft_lbl.add_theme_color_override("font_color", Color("f2ecdf"))
	drow.add_child(_draft_lbl)
	var ok_btn := Button.new()
	ok_btn.text = "CONFIRM"
	ok_btn.pressed.connect(func() -> void: draft_confirmed.emit(_active_draft_id, true))
	drow.add_child(ok_btn)
	var no_btn := Button.new()
	no_btn.text = "CANCEL"
	no_btn.pressed.connect(func() -> void: draft_confirmed.emit(_active_draft_id, false))
	drow.add_child(no_btn)

	_log = RichTextLabel.new()
	_log.custom_minimum_size = Vector2(0, 120)
	_log.scroll_following = true
	_log.selection_enabled = true
	_log.add_theme_color_override("default_color", Color("8de4dd"))
	vbox.add_child(_log)

	_input = LineEdit.new()
	_input.placeholder_text = "Command, `say <msg>`, `plan <phrase>`, or `ask <advisor>`..."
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


func update_state(snapshot: Dictionary) -> void:
	if snapshot.is_empty():
		return
	for msg in snapshot.get("chat_log", []):
		if msg is Dictionary:
			var cid := int(msg.get("id", 0))
			if cid > _last_chat_id:
				_last_chat_id = cid
				append_line("[%s] %s" % [str(msg.get("seat", "crew")).to_upper(), str(msg.get("text", ""))], "b3a1de")
	var draft: Variant = snapshot.get("draft_plan")
	if draft is Dictionary and not draft.is_empty():
		_active_draft_id = int(draft.get("draft_id", 0))
		var req: Array = draft.get("required_seats", [])
		var blk: Array = draft.get("blocked_seats", [])
		var adv := str(draft.get("advisor", ""))
		var adv_s := (" [%s]" % adv.to_upper()) if (not adv.is_empty() and adv != "deterministic") else ""
		var blk_s := (" · BLOCKED: " + ",".join(blk)) if not blk.is_empty() else ""
		_draft_lbl.text = "DRAFT #%d%s: %s  [SEATS: %s%s]" % [_active_draft_id, adv_s, str(draft.get("summary", "")), ",".join(req), blk_s]
		_draft_box.visible = true
	else:
		_active_draft_id = null
		_draft_box.visible = false
	if _alert_lbl != null:
		var unread: Array = []
		for al in snapshot.get("alerts", []):
			if al is Dictionary and not bool(al.get("acked", false)):
				unread.push_back(al)
		var comms_v: Variant = snapshot.get("pending_comms")
		var tx_tag := ""
		if comms_v is Array and not comms_v.is_empty():
			var c0: Dictionary = comms_v[0] if comms_v[0] is Dictionary else {}
			tx_tag = " | TX Q:%d (%.1fs%s)" % [comms_v.size(), float(c0.get("eta_s", 0.0)), " OCC" if bool(c0.get("occluded", false)) else ""]
		if unread.is_empty():
			_alert_lbl.text = "ALERTS: CLEAR" + tx_tag
			_alert_lbl.add_theme_color_override("font_color", Color("ffb275") if not tx_tag.is_empty() else Color("8de4dd"))
		else:
			var top: Dictionary = unread[-1]
			_alert_lbl.text = "ALERTS: %d UNREAD · %s%s" % [unread.size(), str(top.get("text", top.get("code", ""))), tx_tag]
			_alert_lbl.add_theme_color_override("font_color", Color("fd826b"))


func _on_submit(text: String) -> void:
	var trimmed := text.strip_edges()
	_input.clear()
	if trimmed.is_empty():
		if _active_draft_id != null:
			draft_confirmed.emit(_active_draft_id, true)
		return
	append_line("> " + trimmed, "f2ecdf")
	var low := trimmed.to_lower()
	if low == "confirm" and _active_draft_id != null:
		draft_confirmed.emit(_active_draft_id, true)
	elif low == "cancel" and _active_draft_id != null:
		draft_confirmed.emit(_active_draft_id, false)
	elif low.begins_with("say "):
		var body := trimmed.substr(4).strip_edges()
		if not body.is_empty():
			chat_submitted.emit(body)
	elif low.begins_with("plan "):
		var phrase := trimmed.substr(5).strip_edges()
		if not phrase.is_empty():
			draft_requested.emit(phrase)
	else:
		command_submitted.emit(trimmed)
