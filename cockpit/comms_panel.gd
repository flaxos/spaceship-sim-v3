extends PanelContainer
## Sprint 31 In-Bridge Narrative Comms & Black-Box Drawer (`F2` / `[COM]`).
## Strict FOCUS_NONE across all interactive controls so flight keys never get captured.

const ExpanseTheme = preload("res://theme/expanse_theme.gd")

signal hail_reply_requested(hail_id: String, choice_id: String)
signal black_box_decode_requested(box_id: String)

var _hdr_lbl: Label
var ui_font_scale := 1.0
var palette_mode := "DEFAULT"
var _brief_lbl: Label
var _hail_box: VBoxContainer
var _hail_sender_lbl: Label
var _hail_text_lbl: Label
var _hail_timer_bar: ProgressBar
var _choice_btns: Array[Button] = []
var _active_hail_id := ""
var _active_choice_ids: Array[String] = []
var _tab_comms_btn: Button
var _tab_bbox_btn: Button
var _tab := "COMMS"
var _log_lbl: RichTextLabel
var _rep_lbl: Label
var _decode_bbox_btn: Button
var _first_undecoded_box_id := ""
var _last_snapshot: Dictionary = {}


func _init() -> void:
	clip_contents = true
	custom_minimum_size = Vector2(416, 336)
	focus_mode = Control.FOCUS_NONE
	theme = ExpanseTheme.build_theme(palette_mode, ui_font_scale)
	ExpanseTheme.apply_glass_panel(self, "border_focus", palette_mode, 8, 1)

	var scroll := ScrollContainer.new()
	scroll.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
	scroll.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	scroll.size_flags_vertical = Control.SIZE_EXPAND_FILL
	add_child(scroll)

	var vbox := VBoxContainer.new()
	vbox.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	vbox.size_flags_vertical = Control.SIZE_EXPAND_FILL
	vbox.add_theme_constant_override("separation", 5)
	scroll.add_child(vbox)

	var top_bar := HBoxContainer.new()
	vbox.add_child(top_bar)
	_hdr_lbl = Label.new()
	_hdr_lbl.text = "COMMS [F2]"
	_hdr_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_hdr_lbl.add_theme_font_size_override("font_size", 12)
	_hdr_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	top_bar.add_child(_hdr_lbl)

	_tab_comms_btn = _mk_btn("COMMS", func() -> void: _set_tab("COMMS"))
	_tab_bbox_btn = _mk_btn("BLACK BOX", func() -> void: _set_tab("BBOX"))
	top_bar.add_child(_tab_comms_btn)
	top_bar.add_child(_tab_bbox_btn)

	_brief_lbl = Label.new()
	_brief_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_brief_lbl.add_theme_font_size_override("font_size", 10)
	_brief_lbl.add_theme_color_override("font_color", Color("a8b6cf"))
	vbox.add_child(_brief_lbl)

	_hail_box = VBoxContainer.new()
	_hail_box.visible = false
	_hail_box.add_theme_constant_override("separation", 4)
	vbox.add_child(_hail_box)

	_hail_sender_lbl = Label.new()
	_hail_sender_lbl.add_theme_font_size_override("font_size", 11)
	_hail_sender_lbl.add_theme_color_override("font_color", Color("ffb275"))
	_hail_box.add_child(_hail_sender_lbl)

	_hail_text_lbl = Label.new()
	_hail_text_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_hail_text_lbl.add_theme_font_size_override("font_size", 11)
	_hail_text_lbl.add_theme_color_override("font_color", Color("eef4ff"))
	_hail_box.add_child(_hail_text_lbl)

	_hail_timer_bar = ProgressBar.new()
	_hail_timer_bar.custom_minimum_size = Vector2(0, 6)
	_hail_timer_bar.show_percentage = false
	_hail_box.add_child(_hail_timer_bar)

	for i in range(6):
		var idx := i
		var cbtn := _mk_btn("", func() -> void: _on_choice(idx))
		cbtn.alignment = HORIZONTAL_ALIGNMENT_LEFT
		cbtn.visible = false
		_hail_box.add_child(cbtn)
		_choice_btns.push_back(cbtn)

	_log_lbl = RichTextLabel.new()
	_log_lbl.bbcode_enabled = false
	_log_lbl.custom_minimum_size = Vector2(0, 118)
	_log_lbl.size_flags_vertical = Control.SIZE_EXPAND_FILL
	_log_lbl.focus_mode = Control.FOCUS_NONE
	_log_lbl.add_theme_font_size_override("normal_font_size", 10)
	_log_lbl.add_theme_color_override("default_color", Color("c9d6ed"))
	vbox.add_child(_log_lbl)

	_decode_bbox_btn = _mk_btn("DECODE BLACK BOX (+2 STANDING)", func() -> void:
		if not _first_undecoded_box_id.is_empty():
			black_box_decode_requested.emit(_first_undecoded_box_id)
	)
	_decode_bbox_btn.visible = false
	vbox.add_child(_decode_bbox_btn)

	_rep_lbl = Label.new()
	_rep_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_rep_lbl.add_theme_font_size_override("font_size", 10)
	_rep_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	_rep_lbl.text = "STANDING · Union (TU:0) · Combine (CC:0) · Syndicate (PS:0) · Navy (CN:0)"
	vbox.add_child(_rep_lbl)


func _mk_btn(lbl: String, cb: Callable) -> Button:
	var b := Button.new()
	b.text = lbl
	b.focus_mode = Control.FOCUS_NONE
	b.add_theme_font_size_override("font_size", 10)
	b.pressed.connect(cb)
	return b


func apply_ui_scale(scale_val: float, pmode: String = "") -> void:
	ui_font_scale = clampf(scale_val, 0.85, 1.45)
	if not pmode.is_empty():
		palette_mode = pmode
	theme = ExpanseTheme.build_theme(palette_mode, ui_font_scale)
	ExpanseTheme.apply_glass_panel(self, "border_focus", palette_mode, 8, 1)
	var hdr_sz := maxi(12, int(round(13.0 * ui_font_scale)))
	var lbl_sz := maxi(10, int(round(11.0 * ui_font_scale)))
	var btn_sz := maxi(10, int(round(11.0 * ui_font_scale)))
	for node in find_children("*", "Label", true, false):
		var l := node as Label
		l.add_theme_font_size_override("font_size", hdr_sz if l == _hdr_lbl else lbl_sz)
	for node in find_children("*", "Button", true, false):
		(node as Button).add_theme_font_size_override("font_size", btn_sz)
	if _log_lbl != null:
		_log_lbl.add_theme_font_size_override("normal_font_size", lbl_sz)


func _set_tab(t: String) -> void:
	_tab = t
	_tab_comms_btn.add_theme_color_override("font_color", Color("62f5a8") if _tab == "COMMS" else Color("a0a9bc"))
	_tab_bbox_btn.add_theme_color_override("font_color", Color("62f5a8") if _tab == "BBOX" else Color("a0a9bc"))
	if not _last_snapshot.is_empty():
		update_state(_last_snapshot)


func _on_choice(idx: int) -> void:
	if _active_hail_id.is_empty() or idx < 0 or idx >= _active_choice_ids.size():
		return
	hail_reply_requested.emit(_active_hail_id, _active_choice_ids[idx])


func update_state(snapshot: Dictionary) -> void:
	if snapshot.is_empty():
		return
	_last_snapshot = snapshot
	var brief := str(snapshot.get("narrative_briefing", ""))
	_brief_lbl.text = brief if not brief.is_empty() else "Sector Comms Guard · Monitoring Wideband"

	var ah_v: Variant = snapshot.get("active_hail", null)
	if ah_v is Dictionary:
		var ah: Dictionary = ah_v
		_active_hail_id = str(ah.get("id", ""))
		var sender := str(ah.get("sender", "UNKNOWN"))
		var tleft_v: Variant = ah.get("ticks_left", null)
		var tmax_v: Variant = ah.get("timeout_ticks", null)
		if tleft_v != null and tmax_v != null and float(tmax_v) > 0.0:
			var sec_l := float(tleft_v) / 60.0
			_hail_sender_lbl.text = "INCOMING HAIL · %s (%.1fs)" % [sender, sec_l]
			_hail_timer_bar.visible = true
			_hail_timer_bar.max_value = float(tmax_v)
			_hail_timer_bar.value = float(tleft_v)
		else:
			_hail_sender_lbl.text = "INCOMING HAIL · %s" % sender
			_hail_timer_bar.visible = false
		_hail_text_lbl.text = str(ah.get("text", ""))
		_active_choice_ids.clear()
		var ch_list: Array = ah.get("choices", []) if ah.get("choices") is Array else []
		for i in range(_choice_btns.size()):
			var b: Button = _choice_btns[i]
			if i < ch_list.size() and ch_list[i] is Dictionary:
				var cd: Dictionary = ch_list[i]
				var cid := str(cd.get("id", ""))
				_active_choice_ids.push_back(cid)
				b.text = "[%d] %s" % [i + 1, str(cd.get("label", cid))]
				b.visible = true
			else:
				b.visible = false
		_hail_box.visible = true
		_hdr_lbl.text = "COMMS ACTIVE [F2] · REPLY DUE"
	else:
		_active_hail_id = ""
		_active_choice_ids.clear()
		_hail_box.visible = false
		_hdr_lbl.text = "COMMS [F2]"

	var lines: PackedStringArray = []
	_first_undecoded_box_id = ""
	var can_decode_docked := bool(snapshot.get("can_decode_docked", false))
	var boxes_all: Array = snapshot.get("black_boxes", []) if snapshot.get("black_boxes") is Array else []
	for bv0 in boxes_all:
		if bv0 is Dictionary and not bool(bv0.get("decoded", false)) and bool(bv0.get("can_decode", true)):
			var bid0 := str((bv0 as Dictionary).get("box_id", (bv0 as Dictionary).get("id", "")))
			if not bid0.is_empty():
				_first_undecoded_box_id = bid0
				break
	if _decode_bbox_btn != null:
		_decode_bbox_btn.visible = (_tab == "BBOX") and can_decode_docked and not _first_undecoded_box_id.is_empty()
		if _decode_bbox_btn.visible:
			_decode_bbox_btn.text = "DECODE %s (+2 STANDING)" % _first_undecoded_box_id
	if _tab == "BBOX":
		var boxes: Array = boxes_all
		if boxes.is_empty():
			lines.append("No black-box flight recorders recovered yet.")
		else:
			for bv in boxes:
				if bv is Dictionary:
					var bd: Dictionary = bv
					var dec_tag := " [DECODED]" if bool(bd.get("decoded", false)) else ""
					lines.append("[%s] %s%s — %s" % [
						str(bd.get("method", "comms")).to_upper(),
						str(bd.get("title", "")),
						dec_tag,
						str(bd.get("summary", "")),
					])
	else:
		var hist: Array = snapshot.get("comms_history", []) if snapshot.get("comms_history") is Array else []
		if hist.is_empty():
			lines.append("Channel quiet. Monitoring wideband telemetry.")
		else:
			for hv in hist:
				if hv is Dictionary:
					var hd: Dictionary = hv
					var ch_v: Variant = hd.get("choice", null)
					var ch_str := "" if ch_v == null else str(ch_v)
					var tail := (" -> " + ch_str) if not ch_str.is_empty() else " [OPEN]"
					var outcome := str(hd.get("outcome_note", ""))
					if not outcome.is_empty():
						tail = " — " + outcome
					var sec_t := maxi(0, int(int(hd.get("tick", 0)) / 60))
					lines.append("%02d:%02d %s: %s%s" % [sec_t / 60, sec_t % 60, str(hd.get("sender", "")), str(hd.get("text", "")), tail])
	_log_lbl.text = "\n".join(lines)

	var rep: Dictionary = snapshot.get("reputation", {}) if snapshot.get("reputation") is Dictionary else {}
	_rep_lbl.text = "STANDING · Union (TU:%d) · Combine (CC:%d) · Syndicate (PS:%d) · Navy (CN:%d)" % [
		int(rep.get("tycho_union", 0)),
		int(rep.get("ceres_combine", 0)),
		int(rep.get("pallas_syndicate", 0)),
		int(rep.get("coalition_navy", 0)),
	]
