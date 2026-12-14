extends Control

const ExpanseTheme = preload("res://theme/expanse_theme.gd")

const INK := Color("f2ecdf")
const MUTED := Color("a0a9bc")
const AMBER := Color("ffb275")
const TEAL := Color("8de4dd")
const CYAN := Color("7ce8ff")
const GREEN := Color("62f5a8")
const CORAL := Color("fd826b")
const PANEL := Color(0.025, 0.042, 0.078, 0.90)

var status_text := ""
var _snap: Dictionary = {}
var _mono: Font
var _berth_id := ""
var _dock_state := "FREE"
var _lat_offset := Vector2.ZERO
var _lat_drift := Vector2.ZERO
var _axial_m := 0.0
var _lat_m := 0.0
var _angle_deg := 0.0
var _roll_deg := 0.0
var _closing_mps := 0.0
var _corridor_ok := false
var _fresh := true


static func latch_hint(snapshot: Dictionary, fresh: bool = true) -> String:
	if not fresh:
		return "Await fresh docking readings"
	if snapshot.get("dock_state", "FREE") == "HARD_LATCH":
		return "Latched · [U] undock"
	var dm: Variant = snapshot.get("dock_metrics")
	if not dm is Dictionary:
		return "Await docking readings"
	if bool(dm.get("corridor_ok", false)):
		return "[L] LATCH · PRESS L TO DOCK"
	for key in ["axial_m", "lateral_m", "angle_deg", "roll_deg", "closing_mps", "lateral_mps"]:
		if not dm.has(key):
			return "Await docking readings"
	# Explain the first unmet condition using the existing Last Berth envelope.
	# Only the server's corridor_ok flag authorises the ready cue.
	if absf(float(dm.closing_mps)) > 0.35:
		return "Match speed · max 0.35 m/s"
	if float(dm.lateral_mps) > 0.15:
		return "Stop drift · limit 0.15 m/s"
	if float(dm.angle_deg) > 8.0:
		return "Align nose · within 8 deg"
	if float(dm.roll_deg) > 15.0:
		return "Level roll · within 15 deg"
	if float(dm.lateral_m) > 0.75:
		return "Centre pip · within 0.75 m"
	if Vector2(float(dm.axial_m), float(dm.lateral_m)).length() > 5.0:
		return "Approach · within 5 m"
	return "Wait for latch clearance"


func _ready() -> void:
	custom_minimum_size = Vector2(214, 214)
	mouse_filter = Control.MOUSE_FILTER_IGNORE
	_mono = ExpanseTheme.mono_font()


func should_show(snapshot: Dictionary) -> bool:
	if snapshot.is_empty():
		return false
	var dst := str(snapshot.get("dock_state", "FREE"))
	if dst != "FREE":
		return true
	if str(snapshot.get("assist_mode", "")) == "DOCK_ALIGN":
		return true
	var bp: Variant = snapshot.get("berth_position_m")
	var sp: Variant = snapshot.get("position_m")
	if bp is Array and bp.size() == 3 and sp is Array and sp.size() == 3:
		var bv := Vector3(float(bp[0]), float(bp[1]), float(bp[2]))
		var sv := Vector3(float(sp[0]), float(sp[1]), float(sp[2]))
		if sv.distance_to(bv) <= 250.0:
			return true
	return false


func update_scope(snapshot: Dictionary, fresh: bool = true) -> void:
	_fresh = fresh
	_snap = snapshot
	if snapshot.is_empty():
		return
	_dock_state = str(snapshot.get("dock_state", "FREE"))
	_berth_id = str(snapshot.get("berth_id", "")) if snapshot.get("berth_id") != null else "BERTH"
	var dm: Dictionary = snapshot.get("dock_metrics", {}) if snapshot.get("dock_metrics") is Dictionary else {}
	_axial_m = float(dm.get("axial_m", 0.0))
	_lat_m = float(dm.get("lateral_m", 0.0))
	_angle_deg = float(dm.get("angle_deg", 0.0))
	_roll_deg = float(dm.get("roll_deg", 0.0))
	_closing_mps = float(dm.get("closing_mps", 0.0))
	_corridor_ok = bool(dm.get("corridor_ok", false))

	var sp_a: Array = snapshot.get("position_m", [0.0, 0.0, 0.0])
	var sv_a: Array = snapshot.get("velocity_mps", [0.0, 0.0, 0.0])
	var bp_v: Variant = snapshot.get("berth_position_m")
	var q_a: Array = snapshot.get("q", [1.0, 0.0, 0.0, 0.0])
	if sp_a.size() == 3 and bp_v is Array and bp_v.size() == 3 and q_a.size() == 4:
		var sp := Vector3(float(sp_a[0]), float(sp_a[1]), float(sp_a[2]))
		var bp := Vector3(float(bp_v[0]), float(bp_v[1]), float(bp_v[2]))
		var sv := Vector3(float(sv_a[0]), float(sv_a[1]), float(sv_a[2])) if sv_a.size() == 3 else Vector3.ZERO
		var bvel := Vector3.ZERO
		var b_tr: Dictionary = snapshot.get("tracks", {}).get(_berth_id, {})
		if b_tr.get("velocity_mps") is Array and b_tr.velocity_mps.size() == 3:
			var bva: Array = b_tr.velocity_mps
			bvel = Vector3(float(bva[0]), float(bva[1]), float(bva[2]))
		var q_s := Quaternion(float(q_a[1]), float(q_a[2]), float(q_a[3]), float(q_a[0])).normalized()
		var q_inv := q_s.inverse()
		var rel_body := q_inv * (bp - sp)
		var vel_body := q_inv * (sv - bvel)
		# V3 body coordinates: +X forward, +Y starboard/right, +Z up
		_lat_offset = Vector2(rel_body.y, -rel_body.z)
		_lat_drift = Vector2(vel_body.y, -vel_body.z)
		if _axial_m < 0.01:
			_axial_m = absf(rel_body.x)
		if _lat_m < 0.001:
			_lat_m = _lat_offset.length()
	else:
		_lat_offset = Vector2.ZERO
		_lat_drift = Vector2.ZERO

	var ok_tag := "CORRIDOR OK" if _corridor_ok else _dock_state
	status_text = "DOCK SCOPE · %s · AXL %.1fm · LAT %.2fm · ANG %.1f° · CLS %+.2fm/s · %s" % [
		_berth_id.to_upper(), _axial_m, _lat_m, _angle_deg, _closing_mps, ok_tag
	]
	status_text += " · " + latch_hint(snapshot, fresh)
	queue_redraw()


func _draw() -> void:
	var w := size.x if size.x > 20.0 else custom_minimum_size.x
	var h := size.y if size.y > 20.0 else custom_minimum_size.y
	var border_col := GREEN if (_dock_state == "HARD_LATCH" or _corridor_ok) else (AMBER if _dock_state in ["CORRIDOR", "SOFT_CAPTURE"] else Color("3a5378"))
	if not _fresh:
		border_col = MUTED
	var style_box := StyleBoxFlat.new()
	style_box.bg_color = PANEL
	style_box.border_color = border_col
	style_box.set_border_width_all(1)
	style_box.set_corner_radius_all(10)
	draw_style_box(style_box, Rect2(0.0, 0.0, w, h))
	if _mono == null:
		return

	var ready := _fresh and _dock_state != "HARD_LATCH" and _corridor_ok
	var caption := "[L] LATCH · PRESS L TO DOCK" if ready else ("DOCKED · [U] UNDOCK" if _dock_state == "HARD_LATCH" else "[L] LATCH · WHEN READY")
	var hdr_sz := 11
	while hdr_sz > 9 and _mono.get_string_size(caption, HORIZONTAL_ALIGNMENT_LEFT, -1, hdr_sz).x > w - 18.0:
		hdr_sz -= 1
	if ready:
		var ready_box := StyleBoxFlat.new()
		ready_box.bg_color = Color(0.08, 0.34, 0.22, 0.96)
		ready_box.border_color = GREEN
		ready_box.set_border_width_all(2)
		ready_box.set_corner_radius_all(6)
		draw_style_box(ready_box, Rect2(5.0, 3.0, w - 10.0, 24.0))
	draw_string(_mono, Vector2(9.0, 20.0), caption, HORIZONTAL_ALIGNMENT_LEFT, w - 18.0, hdr_sz, Color("f6fff9") if ready else border_col)

	draw_string(_mono, Vector2(10.0, 34.0), _berth_id.replace("_", " ").capitalize(), HORIZONTAL_ALIGNMENT_LEFT, w - 20.0, 9, MUTED)

	var center := Vector2(w * 0.46, h * 0.48)
	var outer_r := 62.0
	var max_lat := maxf(4.0, _lat_m * 1.35)
	var safe_r := clampf((0.75 / max_lat) * outer_r, 8.0, outer_r * 0.85)

	# Crosshairs + outer scope ring + 0.75m safe latch corridor circle
	draw_line(center - Vector2(outer_r, 0.0), center + Vector2(outer_r, 0.0), Color(0.24, 0.36, 0.54, 0.75), 1.0)
	draw_line(center - Vector2(0.0, outer_r), center + Vector2(0.0, outer_r), Color(0.24, 0.36, 0.54, 0.75), 1.0)
	draw_arc(center, outer_r, 0.0, TAU, 36, Color(0.26, 0.42, 0.62, 0.85), 1.2, true)
	draw_arc(center, safe_r, 0.0, TAU, 28, Color(0.38, 0.96, 0.66, 0.85) if _lat_m <= 0.75 else Color(0.95, 0.70, 0.46, 0.65), 1.4, true)

	# Lateral offset reticle + drift vector
	var pip_off := (_lat_offset / max_lat) * outer_r
	if pip_off.length() > outer_r:
		pip_off = pip_off.normalized() * outer_r
	var pip := center + pip_off
	var pcol := GREEN if _corridor_ok else (CORAL if _lat_m > 0.75 else AMBER)
	draw_circle(pip, 4.5, pcol)
	draw_arc(pip, 8.0, 0.0, TAU, 16, pcol, 1.3, true)
	if _lat_drift.length() > 0.01:
		var dv_px := _lat_drift * 22.0
		if dv_px.length() > 24.0:
			dv_px = dv_px.normalized() * 24.0
		draw_line(pip, pip + dv_px, CYAN, 1.6, true)

	# Right-side vertical closing-rate bar (0.35 m/s safe, 0.65 m/s impact)
	var vx := w - 24.0
	var vy0 := center.y - outer_r
	var vh := outer_r * 2.0
	draw_rect(Rect2(vx, vy0, 8.0, vh), Color(0.08, 0.12, 0.20, 1.0), true)
	var safe_y := vy0 + vh * (1.0 - (0.35 / 0.80))
	var imp_y := vy0 + vh * (1.0 - (0.65 / 0.80))
	draw_line(Vector2(vx - 3.0, safe_y), Vector2(vx + 11.0, safe_y), GREEN, 1.5)
	draw_line(Vector2(vx - 3.0, imp_y), Vector2(vx + 11.0, imp_y), CORAL, 1.5)
	var cls_frac := clampf(_closing_mps / 0.80, 0.0, 1.0)
	var cls_col := CORAL if _closing_mps > 0.65 else (AMBER if absf(_closing_mps) > 0.35 else TEAL)
	var cls_h := vh * cls_frac
	draw_rect(Rect2(vx, vy0 + vh - cls_h, 8.0, cls_h), cls_col, true)
	draw_string(_mono, Vector2(vx - 6.0, vy0 - 4.0), "CLS", HORIZONTAL_ALIGNMENT_LEFT, -1, 8, MUTED)

	# Bottom alignment + latch telemetry
	var ang_col := GREEN if _angle_deg <= 8.0 and _roll_deg <= 15.0 else AMBER
	draw_string(_mono, Vector2(10.0, h - 25.0), "AXL %.1fm LAT %.2fm ANG %.1f° R%.0f°" % [_axial_m, _lat_m, _angle_deg, _roll_deg], HORIZONTAL_ALIGNMENT_LEFT, w - 20.0, 9, ang_col)
	var bot := latch_hint(_snap, _fresh)
	draw_string(_mono, Vector2(10.0, h - 10.0), bot, HORIZONTAL_ALIGNMENT_LEFT, w - 20.0, 9, border_col)
