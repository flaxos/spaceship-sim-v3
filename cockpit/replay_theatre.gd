extends PanelContainer
## Sprint 34 3D Tactical Replay Theatre (ADR-038).
## Scrubs deterministic flight_lab JSONL traces in live 3D with ship switching & TRUE vs FOW toggle.

signal exited_to_menu

var rows: Array[Dictionary] = []
var current_idx := 0
var playing := false
var speed := 1.0
var truth_mode := false
var subject_ship_id := ""

var _accum := 0.0
var _flight_view: Node3D
var _status_lbl: Label
var _play_btn: Button
var _vision_btn: Button
var _ship_btn: Button
var _speed_btn: Button
var _scrub_bar: HSlider


func bind_view(fv: Node3D) -> void:
	_flight_view = fv


func _ready() -> void:
	visible = false
	focus_mode = Control.FOCUS_NONE
	custom_minimum_size = Vector2(760, 82)
	var sb := StyleBoxFlat.new()
	sb.bg_color = Color(0.032, 0.05, 0.088, 0.94)
	sb.border_color = Color("ffb275")
	sb.set_border_width_all(1)
	sb.set_corner_radius_all(6)
	sb.set_content_margin_all(8)
	add_theme_stylebox_override("panel", sb)

	var vbox := VBoxContainer.new()
	vbox.add_theme_constant_override("separation", 4)
	add_child(vbox)

	var top := HBoxContainer.new()
	top.add_theme_constant_override("separation", 6)
	vbox.add_child(top)

	var title := Label.new()
	title.text = "3D REPLAY THEATRE"
	title.add_theme_color_override("font_color", Color("ffb275"))
	title.add_theme_font_size_override("font_size", 11)
	top.add_child(title)

	_play_btn = _mk_btn("PAUSE", func() -> void:
		playing = not playing
		_play_btn.text = "PAUSE" if playing else "PLAY"
	)
	top.add_child(_play_btn)

	_speed_btn = _mk_btn("1.0x", func() -> void: _cycle_speed())
	top.add_child(_speed_btn)

	_vision_btn = _mk_btn("VISION: FOW", func() -> void: toggle_vision_mode())
	top.add_child(_vision_btn)

	_ship_btn = _mk_btn("SHIP: PRIMARY", func() -> void: cycle_subject())
	top.add_child(_ship_btn)

	_status_lbl = Label.new()
	_status_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_status_lbl.add_theme_font_size_override("font_size", 10)
	_status_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	top.add_child(_status_lbl)

	top.add_child(_mk_btn("EXIT REPLAY", func() -> void:
		playing = false
		visible = false
		exited_to_menu.emit()
	))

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


func _mk_btn(txt: String, cb: Callable) -> Button:
	var b := Button.new()
	b.text = txt
	b.focus_mode = Control.FOCUS_NONE
	b.add_theme_font_size_override("font_size", 10)
	b.pressed.connect(cb)
	return b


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
	var first_snap: Dictionary = rows[0].get("snapshot", {})
	subject_ship_id = str(first_snap.get("ship_id", ""))
	if _scrub_bar != null:
		_scrub_bar.max_value = maxi(0, rows.size() - 1)
		_scrub_bar.value = 0
	visible = true
	_render_current()
	return true


func toggle_vision_mode() -> void:
	truth_mode = not truth_mode
	if _vision_btn != null:
		_vision_btn.text = "VISION: TRUE" if truth_mode else "VISION: FOW"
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
	if not visible or not playing or rows.is_empty():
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
		_ship_btn.text = "SHIP: %s" % (subject_ship_id.to_upper() if not subject_ship_id.is_empty() else "PRIMARY")
	if _status_lbl != null:
		_status_lbl.text = "T%d / %d  (%s)  [%s]" % [
			int(snap.get("tick", current_idx)), rows.size(), str(snap.get("outcome", "LIVE")),
			"GROUND TRUTH" if truth_mode else "FOG-OF-WAR"
		]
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
			"action": "REPLAY %s · %s" % ["TRUE" if truth_mode else "FOW", str(snap.get("ship_id", ""))],
			"source": "REPLAY", "demand": {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]},
			"mapping": "REPLAY THEATRE", "activity": "SCRUB",
		})
