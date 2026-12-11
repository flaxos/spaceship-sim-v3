extends Control

const INK := Color("f2ecdf")
const MUTED := Color("a0a9bc")
const AMBER := Color("ffb275")
const TEAL := Color("8de4dd")
const CYAN := Color("7ce8ff")
const GREEN := Color("62f5a8")
const CORAL := Color("fd826b")
const BG := Color(0.036, 0.056, 0.10, 0.94)
const BAR_BG := Color(0.09, 0.14, 0.22, 1.0)

var summary_text := ""
var _snap: Dictionary = {}
var _mono: Font
var _has_course := false
var _active := false
var _has_hazard := false
var _arr_mode := "RENDEZVOUS"
var _feas := "NOMINAL"
var _flip_frac := 0.5
var _prog_frac := 0.0
var _dv_req := 0.0
var _dv_rem := 0.0
var _eta_s := 0.0
var _peak_g := 0.0
var _stress := 0.0
var _gloc := false


func _ready() -> void:
	custom_minimum_size = Vector2(278, 52)
	mouse_filter = Control.MOUSE_FILTER_IGNORE
	var f := SystemFont.new()
	f.font_names = PackedStringArray(["DejaVu Sans Mono", "Liberation Mono"])
	_mono = f


func update_timeline(snapshot: Dictionary) -> void:
	_snap = snapshot
	_dv_rem = maxf(0.0, float(snapshot.get("remaining_dv_mps", 0.0)))
	_stress = clampf(float(snapshot.get("crew_stress", 0.0)), 0.0, 1.0)
	_gloc = bool(snapshot.get("g_loc_active", false))
	var pc: Variant = snapshot.get("plotted_course")
	if pc is Dictionary:
		_has_course = true
		_active = bool(pc.get("active", false))
		_has_hazard = pc.get("hazard_body") != null and str(pc.get("hazard_body", "")) != ""
		_arr_mode = str(pc.get("arrival_mode", "RENDEZVOUS"))
		_feas = str(pc.get("feasibility_note", "NOMINAL"))
		var rng_m := maxf(1.0, float(pc.get("range_m", 1.0)))
		var flip_rng := clampf(float(pc.get("flip_range_m", 0.0)), 0.0, rng_m)
		_flip_frac = 1.0 if _arr_mode == "FLYBY" else clampf(1.0 - (flip_rng / rng_m), 0.1, 0.9)
		_dv_req = maxf(0.0, float(pc.get("dv_mps", 0.0)))
		_eta_s = maxf(0.0, float(pc.get("eta_s", 0.0)))
		_peak_g = maxf(0.0, float(pc.get("peak_g", 0.0)))
		if _active:
			var ship_a: Array = snapshot.get("position_m", [0.0, 0.0, 0.0])
			var dest_v: Variant = pc.get("destination_m")
			if dest_v is Array and dest_v.size() == 3 and ship_a.size() == 3:
				var sp := Vector3(float(ship_a[0]), float(ship_a[1]), float(ship_a[2]))
				var dp := Vector3(float(dest_v[0]), float(dest_v[1]), float(dest_v[2]))
				_prog_frac = clampf(1.0 - (sp.distance_to(dp) / rng_m), 0.0, 1.0)
			else:
				_prog_frac = 0.0
		else:
			_prog_frac = 0.0
		var stress_tag := "G-LOC" if _gloc else ("HIGH-G" if _stress >= 0.75 else "%.2fG" % _peak_g)
		summary_text = "%s %s · FLIP %.0f%% · dV %.0f/%.0f · ETA %.0fs · %s" % [
			_arr_mode, _feas, _flip_frac * 100.0, _dv_req, _dv_rem, _eta_s, stress_tag
		]
	else:
		_has_course = false
		_active = false
		_has_hazard = false
		_peak_g = float(snapshot.get("accel_g", 0.0))
		summary_text = "dV REM %.0fm/s · %.2fG · STRESS %.0f%%" % [_dv_rem, _peak_g, _stress * 100.0]
	queue_redraw()


func _draw() -> void:
	var w := size.x if size.x > 20.0 else custom_minimum_size.x
	var h := size.y if size.y > 10.0 else custom_minimum_size.y
	draw_rect(Rect2(0.0, 0.0, w, h), BG, true)
	draw_rect(Rect2(0.0, 0.0, w, h), Color(0.20, 0.31, 0.48, 0.72), false, 1.0)
	if _mono == null:
		return

	var pad := 6.0
	var bw := w - pad * 2.0
	if _has_course:
		draw_string(_mono, Vector2(pad, 11.0), "ACCEL / FLIP / BRAKE", HORIZONTAL_ALIGNMENT_LEFT, -1, 8, TEAL)
		var gcol := CORAL if (_gloc or _stress >= 0.75) else (AMBER if _peak_g > 1.5 else GREEN)
		var gtxt := "G-LOC" if _gloc else ("HIGH-G %.1fG" % _peak_g if _stress >= 0.75 else "%.2fG · %.0fs" % [_peak_g, _eta_s])
		draw_string(_mono, Vector2(pad, 11.0), gtxt, HORIZONTAL_ALIGNMENT_RIGHT, bw, 8, gcol)

		var bar := Rect2(pad, 15.0, bw, 11.0)
		draw_rect(bar, BAR_BG, true)
		var acc_w := bw * _flip_frac
		var acc_col := Color(0.38, 0.96, 0.66, 0.90) if _active else Color(0.55, 0.89, 0.87, 0.72)
		draw_rect(Rect2(bar.position, Vector2(acc_w, bar.size.y)), acc_col, true)
		if _arr_mode != "FLYBY" and _flip_frac < 0.99:
			var brk_col := CORAL if _has_hazard else Color(1.0, 0.70, 0.46, 0.88)
			draw_rect(Rect2(bar.position.x + acc_w, bar.position.y, bw - acc_w, bar.size.y), brk_col, true)
			var fx := bar.position.x + acc_w
			var fy := bar.position.y + bar.size.y * 0.5
			draw_colored_polygon(PackedVector2Array([
				Vector2(fx, fy - 5.5), Vector2(fx + 5.0, fy), Vector2(fx, fy + 5.5), Vector2(fx - 5.0, fy)
			]), INK)
		if _active:
			var sx := bar.position.x + bw * _prog_frac
			draw_colored_polygon(PackedVector2Array([
				Vector2(sx, bar.position.y - 2.0), Vector2(sx - 4.0, bar.position.y - 6.0), Vector2(sx + 4.0, bar.position.y - 6.0)
			]), CYAN)

		# Delta-v budget bar
		var dv_ratio := clampf(_dv_req / maxf(1.0, _dv_rem), 0.0, 1.0) if _dv_rem > 0.1 else 1.0
		var dv_over := _feas == "INSUFFICIENT_FUEL" or _dv_req > _dv_rem
		var dv_col := CORAL if dv_over else (AMBER if dv_ratio >= 0.75 else GREEN)
		draw_string(_mono, Vector2(pad, 38.0), "dV REQ %.0f / REM %.0f m/s" % [_dv_req, _dv_rem], HORIZONTAL_ALIGNMENT_LEFT, -1, 8, dv_col)
		draw_string(_mono, Vector2(pad, 38.0), _feas, HORIZONTAL_ALIGNMENT_RIGHT, bw, 8, dv_col)
		var dv_r := Rect2(pad, 42.0, bw, 6.0)
		draw_rect(dv_r, BAR_BG, true)
		draw_rect(Rect2(dv_r.position, Vector2(bw * dv_ratio, dv_r.size.y)), dv_col, true)
	else:
		draw_string(_mono, Vector2(pad, 16.0), "BURN TIMELINE · STANDBY", HORIZONTAL_ALIGNMENT_LEFT, -1, 9, MUTED)
		draw_rect(Rect2(pad, 22.0, bw, 8.0), BAR_BG, true)
		var gcol2 := CORAL if (_gloc or _stress >= 0.75) else TEAL
		draw_string(_mono, Vector2(pad, 43.0), summary_text, HORIZONTAL_ALIGNMENT_LEFT, bw, 9, gcol2)
