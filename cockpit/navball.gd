extends Control

const Frame = preload("res://frame.gd")
const ExpanseTheme = preload("res://theme/expanse_theme.gd")
const ExpanseTokens = preload("res://theme/expanse_tokens.gd")

const BG := Color(0.020, 0.033, 0.062, 0.96)
const RING := Color(0.24, 0.36, 0.52, 0.85)
const HORIZON := Color("8de4dd")
const NORTH_MERIDIAN := Color("ffb275")
const PROGRADE := Color("7ce8ff")
const RETROGRADE := Color("fd826b")
const RETRO_LOCK := Color("62f5a8")
const TARGET_COL := Color("ffb275")
const CMD_COL := Color("62f5a8")
const NORMAL_COL := Color("b3a1de")
const INK := Color("f2ecdf")
const MUTED := Color("a0a9bc")

var palette_mode := "DEFAULT"
var _snapshot: Dictionary = {}
var _selected_target_id := ""
var _font: Font
var _mono: Font


func _ready() -> void:
	custom_minimum_size = Vector2(188, 188)
	mouse_filter = Control.MOUSE_FILTER_IGNORE
	_font = ExpanseTheme.display_bold()
	_mono = ExpanseTheme.mono_font()


func set_palette_mode(mode: String) -> void:
	palette_mode = ExpanseTokens.normalize_mode(mode)
	queue_redraw()


func update_state(snapshot: Dictionary, selected_target_id: String = "") -> void:
	_snapshot = snapshot
	_selected_target_id = selected_target_id
	queue_redraw()


func _draw() -> void:
	if _mono == null:
		return
	var sz := size
	var r := minf(sz.x, sz.y) * 0.44
	var c := sz * 0.5
	var col_pro := ExpanseTokens.symbol_color(palette_mode, "prograde")
	var col_ret := ExpanseTokens.symbol_color(palette_mode, "retrograde")
	var col_lock := ExpanseTokens.symbol_color(palette_mode, "retro_lock")
	var col_tgt := ExpanseTokens.symbol_color(palette_mode, "target")
	var col_cmd := ExpanseTokens.symbol_color(palette_mode, "command")
	var col_nrm := ExpanseTokens.symbol_color(palette_mode, "normal")
	var col_ink := ExpanseTokens.symbol_color(palette_mode, "nose")
	var col_muted := ExpanseTokens.color(palette_mode, "muted")
	var ng: Variant = _snapshot.get("nav_guidance")
	var flying_aft := ng is Dictionary and bool(ng.get("flying_aft", false))
	var retro_locked := ng is Dictionary and bool(ng.get("retro_locked", false))

	draw_circle(c, r + 4.0, BG)
	draw_arc(c, r + 4.0, 0.0, TAU, 48, col_ret if flying_aft else RING, 2.0 if flying_aft else 1.8, true)

	var q_arr: Array = _snapshot.get("q", [1.0, 0.0, 0.0, 0.0])
	var q_g := Quaternion.IDENTITY
	if q_arr.size() == 4:
		q_g = Frame.orientation_to_godot(Frame.wire_orientation(q_arr)).normalized()
	var q_inv := q_g.inverse()

	# Latitude rings in Godot sector frame (Y = dorsal up, -Z = 000°, +X = 090°)
	for lat_deg in [-60.0, -30.0, 0.0, 30.0, 60.0]:
		var lat := deg_to_rad(lat_deg)
		var col := Color(col_pro.r, col_pro.g, col_pro.b, 0.68) if absf(lat_deg) < 1.0 else Color(0.28, 0.40, 0.56, 0.42)
		var width := 1.4 if absf(lat_deg) < 1.0 else 1.0
		_draw_lat_ring(c, r, q_inv, lat, col, width)

	# Heading meridians every 45 deg; 000 deg meridian highlighted amber
	for hdg_deg in range(0, 360, 45):
		var col := Color(col_tgt.r, col_tgt.g, col_tgt.b, 0.72) if hdg_deg == 0 else Color(0.28, 0.40, 0.56, 0.35)
		_draw_meridian(c, r, q_inv, deg_to_rad(float(hdg_deg)), col, 1.3 if hdg_deg == 0 else 1.0)

	# Compass cardinal labels on horizon sphere when facing forward hemisphere
	for pair in [[0, "000"], [90, "090"], [180, "180"], [270, "270"]]:
		var h := deg_to_rad(float(pair[0]))
		var b := q_inv * Vector3(sin(h), 0.0, -cos(h))
		if b.z <= 0.12:
			var pt := c + Vector2(b.x, -b.y) * (r * 0.88)
			draw_string(_mono, pt + Vector2(-10, 4), pair[1], HORIZONTAL_ALIGNMENT_LEFT, -1, 9, col_tgt if pair[0] == 0 else col_muted)

	# World velocity / prograde / retrograde markers (unified ADR-050 circle_fins & circle_cross_fins)
	var vel_arr: Array = _snapshot.get("velocity_mps", [0.0, 0.0, 0.0])
	if vel_arr.size() == 3:
		var v_sim := Vector3(float(vel_arr[0]), float(vel_arr[1]), float(vel_arr[2]))
		if v_sim.length_squared() > 0.04:
			var v_g := Frame.to_godot(v_sim).normalized()
			_draw_marker(c, r, q_inv * v_g, col_pro, "PRO", "prograde")
			_draw_marker(c, r, q_inv * (-v_g), col_ret, "RET", "retrograde", col_lock if retro_locked else Color(0, 0, 0, 0))

	# Normal / Anti-normal (+Z / -Z sector plane poles)
	_draw_marker(c, r, q_inv * Vector3(0.0, 1.0, 0.0), col_nrm, "+N", "dot")
	_draw_marker(c, r, q_inv * Vector3(0.0, -1.0, 0.0), col_nrm, "-N", "dot")

	# Active target or primary beacon vector
	var pos_arr: Array = _snapshot.get("position_m", [0.0, 0.0, 0.0])
	var ship_pos := Frame.to_godot(Vector3(float(pos_arr[0]), float(pos_arr[1]), float(pos_arr[2]))) if pos_arr.size() == 3 else Vector3.ZERO
	var tgt_pos := _resolve_target_godot(ship_pos)
	var rel_tgt := tgt_pos - ship_pos
	if rel_tgt.length_squared() > 0.25:
		_draw_marker(c, r, q_inv * rel_tgt.normalized(), col_tgt, "TGT", "diamond")

	# Commanded heading vector
	var cmd: Variant = _snapshot.get("commanded_heading")
	if cmd is Dictionary:
		var ch := deg_to_rad(float(cmd.get("heading_deg", 0.0)))
		var cp := deg_to_rad(float(cmd.get("pitch_deg", 0.0)))
		var c_sim := Vector3(cos(cp) * cos(ch), -cos(cp) * sin(ch), sin(cp))
		var c_g := Frame.to_godot(c_sim).normalized()
		_draw_marker(c, r, q_inv * c_g, col_cmd, "CMD", "triangle")

	# Fixed center ship nose reticle
	draw_line(c + Vector2(-14, 0), c + Vector2(-5, 0), col_ink, 2.0, true)
	draw_line(c + Vector2(5, 0), c + Vector2(14, 0), col_ink, 2.0, true)
	draw_line(c + Vector2(-6, 5), c, col_ink, 1.8, true)
	draw_line(c + Vector2(6, 5), c, col_ink, 1.8, true)
	draw_circle(c, 2.0, col_ink)

	# Tail-first rim indicator pill when flying aft
	if flying_aft:
		var pill_w := 68.0
		var pill_r := Rect2(c.x - pill_w * 0.5, c.y + r - 10.0, pill_w, 14.0)
		draw_rect(pill_r, Color(0.06, 0.03, 0.05, 0.94), true)
		draw_rect(pill_r, col_lock if retro_locked else col_ret, false, 1.2)
		draw_string(_mono, Vector2(pill_r.position.x + 6.0, pill_r.position.y + 11.0),
			"RET LOCK" if retro_locked else "TAIL-1ST", HORIZONTAL_ALIGNMENT_LEFT, -1, 9,
			col_lock if retro_locked else col_ret)


func _draw_lat_ring(c: Vector2, r: float, q_inv: Quaternion, lat: float, col: Color, width: float) -> void:
	var cl := cos(lat)
	var sl := sin(lat)
	var prev_pt := Vector2.ZERO
	var has_prev := false
	for i in range(37):
		var a := (float(i) / 36.0) * TAU
		var w := Vector3(sin(a) * cl, sl, -cos(a) * cl)
		var b := q_inv * w
		var pt := c + Vector2(b.x, -b.y) * r
		if b.z <= 0.02:
			if has_prev:
				draw_line(prev_pt, pt, col, width, true)
			prev_pt = pt
			has_prev = true
		else:
			has_prev = false


func _draw_meridian(c: Vector2, r: float, q_inv: Quaternion, hdg: float, col: Color, width: float) -> void:
	var sh := sin(hdg)
	var ch := cos(hdg)
	var prev_pt := Vector2.ZERO
	var has_prev := false
	for i in range(-18, 19):
		var lat := (float(i) / 18.0) * (PI * 0.5)
		var cl := cos(lat)
		var w := Vector3(sh * cl, sin(lat), -ch * cl)
		var b := q_inv * w
		var pt := c + Vector2(b.x, -b.y) * r
		if b.z <= 0.02:
			if has_prev:
				draw_line(prev_pt, pt, col, width, true)
			prev_pt = pt
			has_prev = true
		else:
			has_prev = false


func _draw_marker(c: Vector2, r: float, b: Vector3, col: Color, tag: String, shape: String, lock_col: Color = Color(0, 0, 0, 0)) -> void:
	var rear := b.z > 0.0
	var p2 := Vector2(b.x, -b.y)
	var proj := c + (p2.normalized() * (r * 0.97) if rear and p2.length_squared() > 1e-5 else p2 * (r * 0.94))
	var dcol := Color(col.r, col.g, col.b, 0.45) if rear else col
	match shape:
		"prograde", "circle":
			draw_arc(proj, 5.5, 0.0, TAU, 16, dcol, 1.6, true)
			draw_line(proj + Vector2(-9.5, 0), proj + Vector2(-5.5, 0), dcol, 1.4, true)
			draw_line(proj + Vector2(5.5, 0), proj + Vector2(9.5, 0), dcol, 1.4, true)
			draw_line(proj + Vector2(0, -9.0), proj + Vector2(0, -5.5), dcol, 1.4, true)
		"retrograde", "cross":
			draw_arc(proj, 5.5, 0.0, TAU, 16, dcol, 1.6, true)
			draw_line(proj + Vector2(-4.0, -4.0), proj + Vector2(4.0, 4.0), dcol, 1.6, true)
			draw_line(proj + Vector2(-4.0, 4.0), proj + Vector2(4.0, -4.0), dcol, 1.6, true)
			draw_line(proj + Vector2(-9.5, 0), proj + Vector2(-5.5, 0), dcol, 1.4, true)
			draw_line(proj + Vector2(5.5, 0), proj + Vector2(9.5, 0), dcol, 1.4, true)
			draw_line(proj + Vector2(0, -9.0), proj + Vector2(0, -5.5), dcol, 1.4, true)
			if not rear and lock_col.a > 0.01:
				draw_arc(proj, 10.5, 0.0, TAU, 24, lock_col, 1.7, true)
		"diamond":
			var pts := PackedVector2Array([
				proj + Vector2(0, -6), proj + Vector2(6, 0),
				proj + Vector2(0, 6), proj + Vector2(-6, 0), proj + Vector2(0, -6),
			])
			draw_polyline(pts, dcol, 1.6, true)
		"triangle":
			var pts := PackedVector2Array([
				proj + Vector2(0, -7), proj + Vector2(6, 5),
				proj + Vector2(-6, 5), proj + Vector2(0, -7),
			])
			draw_polyline(pts, dcol, 1.6, true)
		_:
			draw_circle(proj, 3.0, dcol)
	if not rear:
		draw_string(_mono, proj + Vector2(10, 3), tag, HORIZONTAL_ALIGNMENT_LEFT, -1, 8, lock_col if lock_col.a > 0.01 else dcol)


func _resolve_target_godot(fallback: Vector3) -> Vector3:
	var tracks: Dictionary = _snapshot.get("tracks", {})
	if not _selected_target_id.is_empty() and tracks.has(_selected_target_id):
		var tr: Dictionary = tracks[_selected_target_id]
		if not tr.get("lost", false) and tr.get("position_m") is Array and tr.position_m.size() == 3:
			return Frame.to_godot(Vector3(float(tr.position_m[0]), float(tr.position_m[1]), float(tr.position_m[2])))
	var pc: Variant = _snapshot.get("plotted_course")
	if pc is Dictionary and pc.get("destination_m") is Array and pc.destination_m.size() == 3:
		var d: Array = pc.destination_m
		return Frame.to_godot(Vector3(float(d[0]), float(d[1]), float(d[2])))
	var bp: Variant = _snapshot.get("beacon_position_m")
	if bp is Array and bp.size() == 3:
		return Frame.to_godot(Vector3(float(bp[0]), float(bp[1]), float(bp[2])))
	return fallback
