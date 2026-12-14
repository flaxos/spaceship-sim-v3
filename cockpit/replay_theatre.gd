extends PanelContainer
## Sprint 42 (ADR-046): 3D Tactical Replay Studio 2.0.
## Scrubs deterministic flight_lab JSONL traces in live 3D with ship switching, TRUE vs FOW toggle,
## 4 camera presets (CHASE / TARGET / TACTICAL / TORPEDO), event-pinned timeline bookmarks & [H] Photo Mode.

const ExpanseTheme = preload("res://theme/expanse_theme.gd")
const ReadoutLabels = preload("res://readout_labels.gd")

signal exited_to_menu

const CAMERA_PRESETS := ["CHASE", "TARGET", "TACTICAL", "TORPEDO"]


class _BookmarkBar extends Control:
	var total_rows := 1
	var current_idx := 0
	var bookmarks: Array[Dictionary] = []
	var _mono: Font

	func _init() -> void:
		custom_minimum_size = Vector2(740, 18)
		mouse_filter = Control.MOUSE_FILTER_IGNORE
		_mono = ExpanseTheme.mono_bold()

	func _draw() -> void:
		var w := size.x if size.x > 40.0 else custom_minimum_size.x
		var h := size.y if size.y > 8.0 else custom_minimum_size.y
		draw_rect(Rect2(0, 0, w, h), Color(0.024, 0.040, 0.074, 0.88), true)
		draw_rect(Rect2(0, 0, w, h), Color("293854"), false, 1.0)
		var denom := float(maxi(1, total_rows - 1))
		var cur_x := clampf(float(current_idx) / denom, 0.0, 1.0) * (w - 12.0) + 6.0
		draw_line(Vector2(cur_x, 1.0), Vector2(cur_x, h - 1.0), Color("f2ecdf"), 1.5)
		var font := _mono if _mono != null else ExpanseTheme.mono_bold()
		var last_lbl_x := -100.0
		for bm in bookmarks:
			var idx := int(bm.get("idx", 0))
			var col: Color = bm.get("color", Color("ffb275"))
			var tag := str(bm.get("tag", "EVT"))
			var x := clampf(float(idx) / denom, 0.0, 1.0) * (w - 12.0) + 6.0
			draw_line(Vector2(x, 2.0), Vector2(x, h - 2.0), col, 2.2)
			draw_circle(Vector2(x, 4.0), 2.5, col)
			if x - last_lbl_x >= 56.0 and x < w - 44.0:
				draw_string(font, Vector2(x + 4.0, h - 4.0), tag, HORIZONTAL_ALIGNMENT_LEFT, 52.0, 8, col)
				last_lbl_x = x


var rows: Array[Dictionary] = []
var bookmarks: Array[Dictionary] = []
var current_idx := 0
var playing := false
var speed := 1.0
var truth_mode := false
var photo_mode := false
var camera_preset := "CHASE"
var subject_ship_id := ""

var _accum := 0.0
var _flight_view: Node3D
var _status_lbl: Label
var _play_btn: Button
var _vision_btn: Button
var _ship_btn: Button
var _speed_btn: Button
var _cam_btn: Button
var _photo_btn: Button
var _scrub_bar: HSlider
var _bm_bar: _BookmarkBar


func bind_view(fv: Node3D) -> void:
	_flight_view = fv


func _ready() -> void:
	visible = false
	focus_mode = Control.FOCUS_NONE
	custom_minimum_size = Vector2(780, 102)
	theme = ExpanseTheme.build_theme()
	ExpanseTheme.apply_glass_panel(self, "accent_amber", "DEFAULT", 8, 1)

	var vbox := VBoxContainer.new()
	vbox.add_theme_constant_override("separation", 4)
	add_child(vbox)

	var top := HBoxContainer.new()
	top.add_theme_constant_override("separation", 5)
	vbox.add_child(top)

	var title := Label.new()
	title.text = "FLIGHT REPLAY STUDIO"
	title.add_theme_color_override("font_color", Color("ffb275"))
	title.add_theme_font_size_override("font_size", 11)
	top.add_child(title)

	_play_btn = _mk_btn("PAUSE", func() -> void:
		playing = not playing
		_play_btn.text = "PAUSE" if playing else "PLAY"
	)
	top.add_child(_play_btn)

	_speed_btn = _mk_btn("1x", func() -> void: _cycle_speed())
	top.add_child(_speed_btn)

	_cam_btn = _mk_btn("CAM: CHASE", func() -> void: cycle_camera_preset(), "camera_eye")
	top.add_child(_cam_btn)

	_vision_btn = _mk_btn("SENSOR VIEW", func() -> void: toggle_vision_mode(), "vision_fow")
	top.add_child(_vision_btn)

	_ship_btn = _mk_btn("SHIP", func() -> void: cycle_subject())
	top.add_child(_ship_btn)

	top.add_child(_mk_btn("< EVENT", func() -> void: jump_prev_bookmark()))
	top.add_child(_mk_btn("EVENT >", func() -> void: jump_next_bookmark()))

	_photo_btn = _mk_btn("[H] PHOTO", func() -> void: toggle_photo_mode())
	top.add_child(_photo_btn)

	_status_lbl = Label.new()
	_status_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_status_lbl.add_theme_font_size_override("font_size", 10)
	_status_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	_status_lbl.clip_text = true
	top.add_child(_status_lbl)

	top.add_child(_mk_btn("EXIT", func() -> void:
		if photo_mode:
			toggle_photo_mode()
		playing = false
		visible = false
		exited_to_menu.emit()
	))

	_bm_bar = _BookmarkBar.new()
	vbox.add_child(_bm_bar)

	_scrub_bar = HSlider.new()
	_scrub_bar.min_value = 0
	_scrub_bar.max_value = 0
	_scrub_bar.step = 1
	_scrub_bar.focus_mode = Control.FOCUS_NONE
	_scrub_bar.value_changed.connect(func(v: float) -> void:
		if rows.size() > 0:
			seek_index(int(v))
	)
	vbox.add_child(_scrub_bar)


func _mk_btn(txt: String, cb: Callable, icon_name: String = "") -> Button:
	var b := Button.new()
	b.text = txt
	b.focus_mode = Control.FOCUS_NONE
	b.add_theme_font_size_override("font_size", 10)
	if not icon_name.is_empty():
		var ic := ExpanseTheme.icon(icon_name, 0.54)
		if ic != null:
			b.icon = ic
	b.pressed.connect(cb)
	return b


func _unhandled_input(event: InputEvent) -> void:
	if rows.is_empty() or (not visible and not photo_mode):
		return
	if event is InputEventKey and event.pressed and not event.echo:
		if (event as InputEventKey).keycode == KEY_H:
			toggle_photo_mode()
			get_viewport().set_input_as_handled()


func load_trace(path: String) -> bool:
	if not FileAccess.file_exists(path):
		return false
	var f := FileAccess.open(path, FileAccess.READ)
	if f == null:
		return false
	rows.clear()
	while not f.eof_reached():
		var line := f.get_line().strip_edges()
		if line.is_empty():
			continue
		var dec: Variant = JSON.parse_string(line)
		if dec is Dictionary and (dec as Dictionary).has("snapshot"):
			rows.push_back(dec as Dictionary)
	if rows.is_empty():
		return false
	current_idx = 0
	playing = true
	truth_mode = false
	photo_mode = false
	var first_snap: Dictionary = rows[0].get("snapshot", {})
	subject_ship_id = str(first_snap.get("ship_id", ""))
	_extract_bookmarks()
	if _scrub_bar != null:
		_scrub_bar.max_value = maxi(0, rows.size() - 1)
		_scrub_bar.value = 0
	visible = true
	set_camera_preset("CHASE")
	_render_current()
	return true


func _extract_bookmarks() -> void:
	bookmarks.clear()
	var prev_outcome := "IN_PROGRESS"
	var prev_breaches := 0
	var prev_dock := "FREE"
	for i in range(rows.size()):
		var snap: Dictionary = rows[i].get("snapshot", {})
		var events: Array = rows[i].get("events", [])
		var added_tags := {}
		for event in events:
			if not (event is Dictionary):
				continue
			var er := str(event.get("reason", ""))
			if er == "tactical_bookmark":
				var ship_id := str(event.get("ship_id", snap.get("ship_id", "")))
				bookmarks.push_back({
					"idx": i, "tag": "WATCH", "color": Color("7ce8ff"),
					"description": str(event.get("text", "Watch bookmark")), "ship_id": ship_id,
				})
				added_tags["WATCH"] = true
			else:
				_maybe_add_combat_bookmark(i, er, added_tags)
		var reasons: Array = snap.get("reasons", [])
		for r in reasons:
			var rs := str(r)
			if _maybe_add_combat_bookmark(i, rs, added_tags):
				continue
			if rs in ["hail_received", "hail_reply"] and not added_tags.has("HAIL"):
				bookmarks.push_back({"idx": i, "tag": "HAIL", "color": Color("7ce8ff")})
				added_tags["HAIL"] = true
		if snap.get("active_hail") is Dictionary and not added_tags.has("HAIL") and (bookmarks.is_empty() or int(bookmarks[-1]["idx"]) != i):
			bookmarks.push_back({"idx": i, "tag": "HAIL", "color": Color("7ce8ff")})
			added_tags["HAIL"] = true
		var comps: Variant = snap.get("compartments")
		var br := int(comps.get("breach_count", 0)) if comps is Dictionary else 0
		if br > prev_breaches:
			bookmarks.push_back({"idx": i, "tag": "BREACH", "color": Color("ff4c44")})
		prev_breaches = br
		var dck := str(snap.get("dock_state", "FREE"))
		if dck == "HARD_LATCH" and prev_dock != "HARD_LATCH":
			bookmarks.push_back({"idx": i, "tag": "LATCH", "color": Color("62f5a8")})
		prev_dock = dck
		var oc := str(snap.get("outcome", "IN_PROGRESS"))
		if oc != prev_outcome and oc != "IN_PROGRESS":
			bookmarks.push_back({"idx": i, "tag": "KILL" if "VICTORY" in oc else oc.left(6), "color": Color("62f5a8")})
		prev_outcome = oc
	if _bm_bar != null:
		_bm_bar.total_rows = maxi(1, rows.size())
	_sync_bookmark_visibility()


func _maybe_add_combat_bookmark(idx: int, code: String, added_tags: Dictionary) -> bool:
	var tag := ""
	var col := Color("ffb275")
	match code:
		"target_subsystem_hit":
			tag = "RAIL HIT"
			col = Color("ffb275")
		"railgun_fired":
			tag = "RAIL"
			col = Color("ffb275")
		"salvo_ripple_queued":
			tag = "SALVO"
			col = Color("fd826b")
		"torpedo_launched":
			tag = "TORP"
			col = Color("fd826b")
		"lock_acquired":
			tag = "LOCK"
			col = Color("62f5a8")
		"lock_broken":
			tag = "JAM"
			col = Color("ffb275")
		"pd_intercept":
			tag = "INTCPT"
			col = Color("8de4dd")
		"pdc_burst_ordered":
			tag = "PDC"
			col = Color("8de4dd")
		"hull_impact":
			tag = "IMPACT"
			col = Color("ff4c44")
		_:
			return false
	if not added_tags.has(tag):
		bookmarks.push_back({"idx": idx, "tag": tag, "color": col})
		added_tags[tag] = true
	return true


func _bookmark_visible(bookmark: Dictionary) -> bool:
	return truth_mode or not bookmark.has("ship_id") or str(bookmark["ship_id"]) == subject_ship_id


func _sync_bookmark_visibility() -> void:
	if _bm_bar != null:
		_bm_bar.bookmarks.assign(bookmarks.filter(_bookmark_visible))
		_bm_bar.queue_redraw()


func jump_next_bookmark() -> void:
	for bm in bookmarks:
		var idx := int(bm.get("idx", 0))
		if idx > current_idx and _bookmark_visible(bm):
			seek_index(idx)
			if _scrub_bar != null:
				_scrub_bar.set_value_no_signal(float(idx))
			return


func jump_prev_bookmark() -> void:
	for i in range(bookmarks.size() - 1, -1, -1):
		var idx := int(bookmarks[i].get("idx", 0))
		if idx < current_idx and _bookmark_visible(bookmarks[i]):
			seek_index(idx)
			if _scrub_bar != null:
				_scrub_bar.set_value_no_signal(float(idx))
			return


func set_camera_preset(preset: String) -> void:
	var p := preset.to_upper()
	if p not in CAMERA_PRESETS:
		p = "CHASE"
	camera_preset = p
	if _cam_btn != null:
		_cam_btn.text = "CAM: %s" % camera_preset
	if _flight_view != null:
		match camera_preset:
			"TARGET":
				_flight_view.camera_mode = "TARGET_TRACK"
			"TACTICAL":
				_flight_view.camera_mode = "REPLAY_TACTICAL"
			"TORPEDO":
				_flight_view.camera_mode = "REPLAY_TORPEDO"
			_:
				_flight_view.camera_mode = "ORBIT_EXTERIOR"
	_render_current()


func cycle_camera_preset() -> void:
	var idx := (CAMERA_PRESETS.find(camera_preset) + 1) % CAMERA_PRESETS.size()
	set_camera_preset(CAMERA_PRESETS[idx])


func toggle_photo_mode() -> void:
	photo_mode = not photo_mode
	visible = not photo_mode
	if _flight_view != null and _flight_view.instruments != null:
		_flight_view.instruments.visible = not photo_mode


func toggle_vision_mode() -> void:
	truth_mode = not truth_mode
	if _vision_btn != null:
		_vision_btn.text = "OMNISCIENT" if truth_mode else "SENSOR VIEW"
		_vision_btn.icon = ExpanseTheme.icon("vision_true" if truth_mode else "vision_fow", 0.54)
	_sync_bookmark_visibility()
	_render_current()


func cycle_subject() -> void:
	if rows.is_empty():
		return
	var snap: Dictionary = rows[current_idx].get("snapshot", {})
	var fids: Array = snap.get("fleet_ids", [])
	if fids.size() <= 1:
		return
	var cur := fids.find(subject_ship_id)
	subject_ship_id = str(fids[(cur + 1) % fids.size()])
	_sync_bookmark_visibility()
	_render_current()


func _cycle_speed() -> void:
	var speeds := [0.25, 0.5, 1.0, 2.0, 4.0, 8.0]
	var i := speeds.find(speed)
	speed = speeds[(i + 1) % speeds.size()]
	if _speed_btn != null:
		_speed_btn.text = "%.2gx" % speed


func seek_index(idx: int) -> void:
	if rows.is_empty():
		return
	current_idx = clampi(idx, 0, rows.size() - 1)
	_render_current()


func _process(delta: float) -> void:
	if (not visible and not photo_mode) or not playing or rows.is_empty():
		return
	_accum += delta * 60.0 * speed
	var steps := int(_accum)
	if steps <= 0:
		return
	_accum -= float(steps)
	if current_idx + steps >= rows.size() - 1:
		current_idx = rows.size() - 1
		playing = false
		if _play_btn != null:
			_play_btn.text = "PLAY"
	else:
		current_idx += steps
	if _scrub_bar != null:
		_scrub_bar.set_value_no_signal(float(current_idx))
	_render_current()


func build_display_snapshot(row: Dictionary) -> Dictionary:
	var raw_snap: Dictionary = row.get("snapshot", {})
	var snap: Dictionary = raw_snap.duplicate(true)
	var fleet_v: Variant = raw_snap.get("fleet")
	if fleet_v is Dictionary:
		var fleet: Dictionary = fleet_v
		if not subject_ship_id.is_empty() and fleet.has(subject_ship_id):
			snap = (fleet[subject_ship_id] as Dictionary).duplicate(true)
			for meta_k in ["epoch", "session", "fixture", "revision", "tick", "reasons", "delivered", "requested", "available", "range_m", "speed_mps", "closing_mps", "dwell_ticks"]:
				if not snap.has(meta_k) and raw_snap.has(meta_k):
					snap[meta_k] = raw_snap[meta_k]
		if truth_mode:
			var merged_tracks: Dictionary = (snap.get("tracks", {}) as Dictionary).duplicate(true)
			for sid in fleet:
				if str(sid) == subject_ship_id:
					continue
				var fs: Dictionary = fleet[sid]
				merged_tracks[str(sid)] = {
					"id": str(sid),
					"kind": "ship",
					"position_m": fs.get("position_m", [0.0, 0.0, 0.0]),
					"velocity_mps": fs.get("velocity_mps", [0.0, 0.0, 0.0]),
					"hostile": fs.get("faction", "") != snap.get("faction", ""),
					"lost": false,
					"classification": "TRUE_%s" % str(fs.get("hull_id", "SHIP")).to_upper(),
				}
			snap["tracks"] = merged_tracks
	var fallback_defaults := {
		"epoch": "replay", "session": "rep", "fixture": "replay", "revision": 1,
		"reasons": [], "armed": false, "delivered": 0.0, "requested": 0.0, "available": 1.0,
		"range_m": 0.0, "speed_mps": 0.0, "closing_mps": 0.0, "dwell_ticks": 0,
	}
	for dk in fallback_defaults:
		if not snap.has(dk):
			snap[dk] = fallback_defaults[dk]
	return snap


func _render_current() -> void:
	if rows.is_empty():
		return
	var row := rows[current_idx]
	var snap := build_display_snapshot(row)
	if _ship_btn != null:
		_ship_btn.text = "SHIP: %s" % (ReadoutLabels.contact_name(subject_ship_id) if not subject_ship_id.is_empty() else "PRIMARY")
	if _status_lbl != null:
		var bookmark_count := _bm_bar.bookmarks.size() if _bm_bar != null else bookmarks.size()
		var t_val := int(snap.get("tick", current_idx))
		var sec_tot := maxi(0, t_val / 60)
		var clk := "%02d:%02d" % [sec_tot / 60, sec_tot % 60]
		_status_lbl.text = "%s (%d/%d) · %d EVTS · %s" % [
			clk, current_idx + 1, rows.size(), bookmark_count,
			"OMNISCIENT" if truth_mode else "SENSOR",
		]
		_status_lbl.tooltip_text = ""
		for event in row.get("events", []):
			if event is Dictionary and event.get("reason") == "tactical_bookmark" and (truth_mode or str(event.get("ship_id", snap.get("ship_id", ""))) == subject_ship_id):
				_status_lbl.tooltip_text = str(event.get("text", "Watch bookmark"))
				_status_lbl.text += "  ·  " + _status_lbl.tooltip_text
				break
	if _bm_bar != null:
		_bm_bar.current_idx = current_idx
		_bm_bar.queue_redraw()
	if _flight_view != null:
		var p_arr: Array = snap.get("position_m", [0.0, 0.0, 0.0])
		var b_arr: Array = snap.get("beacon_position_m", [0.0, 0.0, 0.0])
		var v_arr: Array = snap.get("relative_velocity_mps", snap.get("velocity_mps", [0.0, 0.0, 0.0]))
		var q_arr: Array = snap.get("q", [1.0, 0.0, 0.0, 0.0])
		var q := Quaternion(float(q_arr[1]), float(q_arr[2]), float(q_arr[3]), float(q_arr[0])).normalized()
		var pose := {
			"position": Vector3(float(p_arr[0]), float(p_arr[2]), -float(p_arr[1])),
			"beacon": Vector3(float(b_arr[0]), float(b_arr[2]), -float(b_arr[1])),
			"relative_velocity": Vector3(float(v_arr[0]), float(v_arr[2]), -float(v_arr[1])),
			"orientation": q,
		}
		_flight_view.show_flight(pose, snap, {
			"online": true, "stale": false,
			"action": "REPLAY %s · %s · %s" % [camera_preset, "OMNISCIENT" if truth_mode else "SENSOR", ReadoutLabels.contact_name(snap.get("ship_id", ""))],
			"source": "REPLAY", "demand": {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]},
			"mapping": "FLIGHT REPLAY STUDIO", "activity": "SCRUB",
		})
