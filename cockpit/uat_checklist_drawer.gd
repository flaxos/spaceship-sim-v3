extends CanvasLayer
## UAT-02 · Native Godot Opt-In Guided UAT Checklist Runner Drawer (ADR-150)

const ExpanseTheme = preload("res://theme/expanse_theme.gd")
const UatFeedbackOverlay = preload("res://uat_feedback_overlay.gd")

signal flag_step_requested(step_id: String)
signal session_exported(session_id: String, report_path: String)

const TRACKS := [
	{
		"track_id": "basics",
		"title": "1 · Basics",
		"steps": [
			{"id": "UAT-B01", "title": "Check ship status", "prompt": "Sign in and confirm your ship status and location appear cleanly."},
			{"id": "UAT-B02", "title": "Simple vs Advanced", "prompt": "Toggle Simple vs Advanced Mode and verify clutter hides and expands cleanly."},
			{"id": "UAT-B03", "title": "Plot a local route", "prompt": "Open the Orbital Map, plot a local Ceres route, and inspect flight options."},
			{"id": "UAT-B04", "title": "Watch Burn Timeline", "prompt": "Approve a route or undock and observe the live Burn Timeline and ETA."},
			{"id": "UAT-B05", "title": "Compare drives", "prompt": "Open Visual Shipyard & Sol Range Calculator and compare drive profiles."},
			{"id": "UAT-B06", "title": "Check My Fleet", "prompt": "Open My Fleet Overview and inspect controllable ship cards."},
		],
	},
	{
		"track_id": "freight",
		"title": "2 · Freight",
		"steps": [
			{"id": "UAT-E01", "title": "Pick a local job", "prompt": "Pick a Local Freight Job (verify $0 provided cargo and Active Mission Card)."},
			{"id": "UAT-E02", "title": "Move or deliver cargo", "prompt": "Load, deliver, or advance a freight run and check credit payout."},
			{"id": "UAT-E03", "title": "Refuel at depot", "prompt": "Refuel or service your ship while docked at a depot."},
			{"id": "UAT-E04", "title": "Hangar / Standing jobs", "prompt": "Inspect Station Hangar / Refinery or Standing Contracts."},
		],
	},
	{
		"track_id": "story_ops",
		"title": "3 · Story & Ops",
		"steps": [
			{"id": "UAT-C01", "title": "Start a Story Arc", "prompt": "Open Faction Story Arcs, start an arc, pick a branch, and claim Chapter 1."},
			{"id": "UAT-C02", "title": "Check fire guidance", "prompt": "Check Tactical / Ops sensors and fire solution contact guidance."},
			{"id": "UAT-C03", "title": "Check Sector Crises", "prompt": "Inspect Sector Crises or Ambient Events."},
			{"id": "UAT-C04", "title": "Pin feedback", "prompt": "Use BUG / PIN (Alt+F12) to pin any UI element and submit a note."},
		],
	},
]

var _active_track_id := "basics"
var _step_state: Dictionary = {}
var _session_submitter: Callable = Callable()
var _context_provider: Callable = Callable()
var _poll_timer: Timer

var _panel: PanelContainer
var _progress_lbl: Label
var _tabs_row: HFlowContainer
var _list_box: VBoxContainer
var _status_lbl: Label


func _init() -> void:
	layer = 40
	process_mode = Node.PROCESS_MODE_ALWAYS
	_build_ui()


func _ready() -> void:
	_poll_timer = Timer.new()
	_poll_timer.wait_time = 1.2
	_poll_timer.autostart = false
	_poll_timer.timeout.connect(_on_poll_tick)
	add_child(_poll_timer)


func _build_ui() -> void:
	_panel = PanelContainer.new()
	_panel.name = "UatChecklistPanel"
	_panel.visible = false
	_panel.set_anchors_preset(Control.PRESET_RIGHT_WIDE)
	_panel.offset_left = -368
	_panel.offset_right = -8
	_panel.offset_top = 56
	_panel.offset_bottom = -16
	_panel.theme = ExpanseTheme.build_theme()
	var sb := StyleBoxFlat.new()
	sb.bg_color = Color(0.03, 0.06, 0.11, 0.96)
	sb.border_color = Color("62f5a8")
	sb.set_border_width_all(1)
	sb.border_width_left = 4
	sb.set_content_margin_all(10)
	_panel.add_theme_stylebox_override("panel", sb)
	add_child(_panel)

	var v := VBoxContainer.new()
	v.add_theme_constant_override("separation", 6)
	_panel.add_child(v)

	var head := HBoxContainer.new()
	v.add_child(head)
	var title := Label.new()
	title.text = "GUIDED UAT CHECKLIST"
	title.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	title.add_theme_font_override("font", ExpanseTheme.mono_bold())
	title.add_theme_font_size_override("font_size", 13)
	title.add_theme_color_override("font_color", Color("62f5a8"))
	head.add_child(title)
	var close_b := Button.new()
	close_b.name = "UatClCloseBtn"
	close_b.text = "CLOSE"
	close_b.pressed.connect(func() -> void: set_open(false))
	head.add_child(close_b)

	_progress_lbl = Label.new()
	_progress_lbl.name = "UatClProgressLabel"
	_progress_lbl.text = "0/14 PASS · 0 FLAGGED · 0 SKIPPED"
	_progress_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_progress_lbl.add_theme_font_size_override("font_size", 11)
	_progress_lbl.add_theme_color_override("font_color", Color("b8d7ee"))
	v.add_child(_progress_lbl)

	_tabs_row = HFlowContainer.new()
	_tabs_row.name = "UatClTabsRow"
	_tabs_row.add_theme_constant_override("h_separation", 4)
	_tabs_row.add_theme_constant_override("v_separation", 4)
	v.add_child(_tabs_row)

	var sc := ScrollContainer.new()
	sc.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
	sc.size_flags_vertical = Control.SIZE_EXPAND_FILL
	v.add_child(sc)

	_list_box = VBoxContainer.new()
	_list_box.name = "UatClStepsList"
	_list_box.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_list_box.add_theme_constant_override("separation", 6)
	sc.add_child(_list_box)

	var foot := HBoxContainer.new()
	foot.add_theme_constant_override("separation", 6)
	v.add_child(foot)

	var reset_b := Button.new()
	reset_b.name = "UatClResetBtn"
	reset_b.text = "RESET"
	reset_b.pressed.connect(reset_all)
	foot.add_child(reset_b)

	var exp_b := Button.new()
	exp_b.name = "UatClExportBtn"
	exp_b.text = "EXPORT REPORT"
	exp_b.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	exp_b.add_theme_color_override("font_color", Color("62f5a8"))
	exp_b.pressed.connect(func() -> void: export_report())
	foot.add_child(exp_b)

	_status_lbl = Label.new()
	_status_lbl.name = "UatClStatusLabel"
	_status_lbl.text = ""
	_status_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_status_lbl.add_theme_font_override("font", ExpanseTheme.mono_font())
	_status_lbl.add_theme_font_size_override("font_size", 11)
	_status_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	v.add_child(_status_lbl)

	_rebuild()


func set_session_submitter(cb: Callable) -> void:
	_session_submitter = cb


func set_context_provider(cb: Callable) -> void:
	_context_provider = cb


func is_open() -> bool:
	return _panel != null and _panel.visible


func toggle_open() -> void:
	set_open(not is_open())


func set_open(open: bool) -> void:
	if _panel == null:
		return
	_panel.visible = open
	if open:
		_on_poll_tick()
		_rebuild()
		if _poll_timer != null:
			_poll_timer.start()
	else:
		if _poll_timer != null:
			_poll_timer.stop()


func reset_all() -> void:
	_step_state.clear()
	_status_lbl.text = "Checklist reset."
	_rebuild()


func _ensure_step(sid: String) -> Dictionary:
	if not _step_state.has(sid) or not (_step_state[sid] is Dictionary):
		_step_state[sid] = {"status": "PENDING", "auto_detected": false, "note": ""}
	return _step_state[sid] as Dictionary


func set_step_status(sid: String, status_str: String) -> void:
	var rec := _ensure_step(sid)
	rec["status"] = status_str.to_upper()
	_rebuild()


func mark_pin_submitted(sid: String = "") -> void:
	var rec := _ensure_step("UAT-C04")
	rec["auto_detected"] = true
	if not sid.is_empty():
		_ensure_step(sid)
	if is_open():
		_rebuild()


func update_from_context(ctx: Dictionary) -> void:
	var checks := {
		"UAT-B01": bool(ctx.get("signed_in", false)) or not str(ctx.get("ship_id", "")).is_empty(),
		"UAT-B02": str(ctx.get("pu_ui_mode", "")) == "advanced",
		"UAT-B03": bool(ctx.get("has_candidates", false)),
		"UAT-B04": bool(ctx.get("has_active_plan", false)),
		"UAT-B05": bool(ctx.get("shipyard_open", false)),
		"UAT-B06": bool(ctx.get("fleet_open", false)) or int(ctx.get("fleet_count", 0)) >= 2,
		"UAT-E01": bool(ctx.get("has_active_contract", false)),
		"UAT-C01": bool(ctx.get("has_active_story", false)),
	}
	var changed := false
	for sid_v in checks.keys():
		if bool(checks[sid_v]):
			var rec := _ensure_step(str(sid_v))
			if not bool(rec.get("auto_detected", false)):
				rec["auto_detected"] = true
				changed = true
	if changed and is_open():
		_rebuild()


func _on_poll_tick() -> void:
	if _context_provider.is_valid():
		var raw_ctx: Variant = _context_provider.call()
		if raw_ctx is Dictionary:
			update_from_context(raw_ctx as Dictionary)


func _counts() -> Dictionary:
	var c := {"PASS": 0, "FLAGGED": 0, "SKIPPED": 0, "PENDING": 0}
	var total := 0
	for tr_d in TRACKS:
		for st_d in Array(tr_d.get("steps", [])):
			total += 1
			var rec := _ensure_step(str((st_d as Dictionary).get("id", "")))
			var st_s := str(rec.get("status", "PENDING")).to_upper()
			c[st_s] = int(c.get(st_s, 0)) + 1
	c["TOTAL"] = total
	return c


func _rebuild() -> void:
	var cnt := _counts()
	_progress_lbl.text = "%d/%d PASS · %d FLAGGED · %d SKIPPED" % [
		int(cnt["PASS"]), int(cnt["TOTAL"]), int(cnt["FLAGGED"]), int(cnt["SKIPPED"]),
	]

	for ch in _tabs_row.get_children():
		_tabs_row.remove_child(ch)
		ch.queue_free()
	var active_track: Dictionary = TRACKS[0]
	for tr_d in TRACKS:
		var tid := str(tr_d.get("track_id", ""))
		if tid == _active_track_id:
			active_track = tr_d
		var tb := Button.new()
		tb.text = str(tr_d.get("title", tid))
		tb.toggle_mode = true
		tb.button_pressed = (tid == _active_track_id)
		tb.add_theme_font_size_override("font_size", 11)
		tb.add_theme_color_override("font_color", Color("62f5a8") if tid == _active_track_id else Color("b8d7ee"))
		tb.pressed.connect(func() -> void:
			_active_track_id = tid
			_rebuild()
		)
		_tabs_row.add_child(tb)

	for ch2 in _list_box.get_children():
		_list_box.remove_child(ch2)
		ch2.queue_free()

	for st_v in Array(active_track.get("steps", [])):
		var st_d: Dictionary = st_v
		var sid := str(st_d.get("id", ""))
		var rec := _ensure_step(sid)
		var status_s := str(rec.get("status", "PENDING")).to_upper()
		var auto_ok := bool(rec.get("auto_detected", false))

		var card := PanelContainer.new()
		card.name = "UatClCard_%s" % sid
		var csb := StyleBoxFlat.new()
		csb.bg_color = Color(0.024, 0.055, 0.095, 0.96)
		csb.border_color = Color("62f5a8") if status_s == "PASS" else (Color("ff8066") if status_s == "FLAGGED" else Color(0.45, 0.78, 0.85, 0.45))
		csb.set_border_width_all(1)
		csb.border_width_left = 3
		csb.set_content_margin_all(7)
		card.add_theme_stylebox_override("panel", csb)
		_list_box.add_child(card)

		var cv := VBoxContainer.new()
		cv.add_theme_constant_override("separation", 3)
		card.add_child(cv)

		var ch_r := HFlowContainer.new()
		ch_r.add_theme_constant_override("h_separation", 6)
		cv.add_child(ch_r)
		var t_lbl := Label.new()
		t_lbl.text = "%s · %s [%s]" % [sid, str(st_d.get("title", "")), status_s]
		t_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
		t_lbl.add_theme_font_size_override("font_size", 11)
		t_lbl.add_theme_color_override("font_color", Color("eef4ff"))
		ch_r.add_child(t_lbl)
		if auto_ok:
			var a_lbl := Label.new()
			a_lbl.text = "[AUTO-DETECTED]"
			a_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
			a_lbl.add_theme_font_size_override("font_size", 10)
			a_lbl.add_theme_color_override("font_color", Color("62f5a8"))
			ch_r.add_child(a_lbl)

		var p_lbl := Label.new()
		p_lbl.text = str(st_d.get("prompt", ""))
		p_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
		p_lbl.add_theme_font_size_override("font_size", 11)
		p_lbl.add_theme_color_override("font_color", Color("b8d7ee"))
		cv.add_child(p_lbl)

		var br := HBoxContainer.new()
		br.add_theme_constant_override("separation", 4)
		cv.add_child(br)
		var pass_b := Button.new()
		pass_b.name = "UatPassBtn_%s" % sid
		pass_b.text = "PASS"
		pass_b.add_theme_font_size_override("font_size", 10)
		pass_b.add_theme_color_override("font_color", Color("62f5a8"))
		pass_b.pressed.connect(func() -> void: set_step_status(sid, "PASS"))
		br.add_child(pass_b)

		var flag_b := Button.new()
		flag_b.name = "UatFlagBtn_%s" % sid
		flag_b.text = "FLAG ISSUE"
		flag_b.add_theme_font_size_override("font_size", 10)
		flag_b.add_theme_color_override("font_color", Color("ffd166"))
		flag_b.pressed.connect(func() -> void:
			set_step_status(sid, "FLAGGED")
			flag_step_requested.emit(sid)
		)
		br.add_child(flag_b)

		var skip_b := Button.new()
		skip_b.name = "UatSkipBtn_%s" % sid
		skip_b.text = "SKIP"
		skip_b.add_theme_font_size_override("font_size", 10)
		skip_b.pressed.connect(func() -> void: set_step_status(sid, "SKIPPED"))
		br.add_child(skip_b)


func build_report_payload() -> Dictionary:
	return {
		"surface": "godot_pu",
		"steps": _step_state.duplicate(true),
	}


func export_report(base_dir: String = "") -> Dictionary:
	var payload := build_report_payload()
	if base_dir.strip_edges().is_empty() and _session_submitter.is_valid():
		var sent_var: Variant = _session_submitter.call(payload)
		if bool(sent_var):
			_status_lbl.text = "Exported UAT session report to PU server."
			session_exported.emit("remote", "")
			return {"ok": true, "remote": true}
	var saved := save_local_session_report(payload, base_dir)
	if bool(saved.get("ok", false)):
		_status_lbl.text = "Saved session: %s" % str(saved.get("session_id", ""))
		session_exported.emit(str(saved.get("session_id", "")), str(saved.get("report_md", "")))
	else:
		_status_lbl.text = "Export failed: %s" % str(saved.get("error", "io_error"))
	return saved


static func save_local_session_report(payload: Dictionary, base_dir: String = "") -> Dictionary:
	var target_root := base_dir.strip_edges() if not base_dir.strip_edges().is_empty() else UatFeedbackOverlay.resolve_local_feedback_dir()
	var sess_dir := target_root.path_join("sessions")
	if DirAccess.make_dir_recursive_absolute(sess_dir) != OK:
		return {"ok": false, "error": "mkdir_failed"}
	var now_s := Time.get_datetime_string_from_system(true, false).replace("-", "").replace(":", "") + "Z"
	var sid := "uat_session_%s_%06x" % [now_s, randi() & 0xFFFFFF]
	var raw_steps: Dictionary = payload.get("steps", {}) if payload.get("steps") is Dictionary else {}
	var counts := {"PASS": 0, "FLAGGED": 0, "SKIPPED": 0, "PENDING": 0}
	var md_lines := PackedStringArray([
		"# UAT Session Report · `%s`" % sid,
		"",
		"- **Surface:** `%s`" % str(payload.get("surface", "godot_pu")),
		"- **Created:** `%s`" % (Time.get_datetime_string_from_system(true, true) + "Z"),
		"",
		"## Checklist Results",
		"",
		"| Step | Check | Result | Auto |",
		"| --- | --- | --- | --- |",
	])
	var clean_steps: Dictionary = {}
	for tr_d in TRACKS:
		for st_v in Array(tr_d.get("steps", [])):
			var st_d: Dictionary = st_v
			var step_id := str(st_d.get("id", ""))
			var rec_v: Variant = raw_steps.get(step_id, {})
			var rec: Dictionary = rec_v if rec_v is Dictionary else {}
			var st_val := str(rec.get("status", "PENDING")).to_upper()
			if not (st_val in ["PASS", "FLAGGED", "SKIPPED", "PENDING"]):
				st_val = "PENDING"
			counts[st_val] = int(counts[st_val]) + 1
			var is_auto := bool(rec.get("auto_detected", false))
			clean_steps[step_id] = {"status": st_val, "auto_detected": is_auto, "note": str(rec.get("note", ""))}
			md_lines.push_back("| `%s` | %s | **%s** | %s |" % [step_id, str(st_d.get("title", "")), st_val, "yes" if is_auto else "no"])
	var jp := sess_dir.path_join(sid + ".json")
	var jf := FileAccess.open(jp, FileAccess.WRITE)
	if jf == null:
		return {"ok": false, "error": "open_json_failed"}
	jf.store_string(JSON.stringify({"session_id": sid, "surface": str(payload.get("surface", "godot_pu")), "counts": counts, "steps": clean_steps}, "\t"))
	jf.close()
	var mp := sess_dir.path_join(sid + ".md")
	var mf := FileAccess.open(mp, FileAccess.WRITE)
	if mf != null:
		mf.store_string("\n".join(md_lines) + "\n")
		mf.close()
	return {"ok": true, "session_id": sid, "report_md": mp, "report_json": jp, "counts": counts}
