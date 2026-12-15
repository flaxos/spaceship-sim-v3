extends Control

const ExpanseTheme = preload("res://theme/expanse_theme.gd")

const INK := Color("f2ecdf")
const MUTED := Color("a0a9bc")
const AMBER := Color("ffb275")
const TEAL := Color("8de4dd")
const CYAN := Color("7ce8ff")
const GREEN := Color("62f5a8")
const CORAL := Color("fd826b")
const LAVENDER := Color("b4a0de")
const BAR_BG := Color(0.08, 0.12, 0.20, 1.0)

var summary_text := ""
var _snap: Dictionary = {}
var _mono: Font


func _ready() -> void:
	custom_minimum_size = Vector2(326, 184)
	mouse_filter = Control.MOUSE_FILTER_IGNORE
	_mono = ExpanseTheme.mono_font()


func update_meters(snapshot: Dictionary) -> void:
	_snap = snapshot
	var deliv := float(snapshot.get("delivered", 0.0)) * 100.0
	var req := float(snapshot.get("requested", 0.0)) * 100.0
	var avail := float(snapshot.get("available", 0.0)) * 100.0
	var rmw := float(snapshot.get("reactor_mw", 10.0))
	var dtk := float(snapshot.get("drive_temp_k", 300.0))
	var dv := float(snapshot.get("remaining_dv_mps", 0.0))
	var str_pct := float(snapshot.get("crew_stress", 0.0)) * 100.0
	summary_text = "DRV %.0f/%.0f%%(CAP %.0f%%) · BUS %.1fMW · TEMP %.0fK · dV %.0f · STR %.0f%%" % [
		deliv, req, avail, rmw, dtk, dv, str_pct,
	]
	queue_redraw()


func _draw() -> void:
	var w := size.x if size.x > 20.0 else custom_minimum_size.x
	var h := size.y if size.y > 20.0 else custom_minimum_size.y
	draw_rect(Rect2(0.0, 0.0, w, h), Color(0.036, 0.056, 0.10, 0.94), true)
	draw_rect(Rect2(0.0, 0.0, w, h), Color(0.20, 0.31, 0.48, 0.75), false, 1.0)
	if _mono == null:
		return

	var pad := 8.0
	var bw := w - pad * 2.0
	var row_h := 34.0

	# 1. HELM DEMAND / CAP / DELIVERED
	var y0 := 6.0
	var req := clampf(float(_snap.get("requested", 0.0)), 0.0, 1.0)
	var avail := clampf(float(_snap.get("available", 1.0)), 0.0, 1.0)
	var deliv := clampf(float(_snap.get("delivered", 0.0)), 0.0, 1.0)
	draw_string(_mono, Vector2(pad, y0 + 10.0), "HELM THRUST", HORIZONTAL_ALIGNMENT_LEFT, -1, 9, TEAL)
	draw_string(_mono, Vector2(pad, y0 + 10.0), "REQ %.0f%% / CAP %.0f%% / DEL %.0f%%" % [req * 100.0, avail * 100.0, deliv * 100.0], HORIZONTAL_ALIGNMENT_RIGHT, bw, 9, AMBER)
	var r1 := Rect2(pad, y0 + 14.0, bw, 11.0)
	draw_rect(r1, BAR_BG, true)
	if deliv > 0.005:
		draw_rect(Rect2(r1.position, Vector2(bw * deliv, r1.size.y)), AMBER, true)
	var cap_x := r1.position.x + bw * avail
	draw_line(Vector2(cap_x, r1.position.y - 2.0), Vector2(cap_x, r1.end.y + 2.0), LAVENDER, 2.0)
	var req_x := r1.position.x + bw * req
	draw_line(Vector2(req_x, r1.position.y - 2.0), Vector2(req_x, r1.end.y + 2.0), INK, 2.0)

	# 2. REACTOR & BUS SPLIT
	var y1 := y0 + row_h
	var r_mw := float(_snap.get("reactor_mw", 10.0))
	var split: Dictionary = _snap.get("bus_split", {}) if _snap.get("bus_split") is Dictionary else {}
	var s_drv := float(split.get("drive", 0.6))
	var s_rcs := float(split.get("rcs", 0.14))
	var s_col := float(split.get("coolant", 0.16))
	var s_sen := float(split.get("sensors", 0.05))
	var s_pd := float(split.get("pd", 0.05))
	draw_string(_mono, Vector2(pad, y1 + 10.0), "REACTOR BUS", HORIZONTAL_ALIGNMENT_LEFT, -1, 9, TEAL)
	draw_string(_mono, Vector2(pad, y1 + 10.0), "%.1f MW · D%.0f C%.0f S%.0f P%.0f" % [r_mw, s_drv * 100.0, s_col * 100.0, s_sen * 100.0, s_pd * 100.0], HORIZONTAL_ALIGNMENT_RIGHT, bw, 9, CYAN)
	var r2 := Rect2(pad, y1 + 14.0, bw, 11.0)
	draw_rect(r2, BAR_BG, true)
	var segs := [[s_drv, AMBER], [s_rcs, TEAL], [s_col, CYAN], [s_sen, LAVENDER], [s_pd, CORAL]]
	var x_cur := r2.position.x
	for seg in segs:
		var sw := bw * clampf(float(seg[0]), 0.0, 1.0)
		if sw > 1.0:
			draw_rect(Rect2(x_cur, r2.position.y, sw, r2.size.y), seg[1], true)
			x_cur += sw

	# 3. THERMAL & RADIATOR SOAK
	var y2 := y1 + row_h
	var dtk := float(_snap.get("drive_temp_k", 300.0))
	var twarn := float(_snap.get("t_warn_k", 750.0))
	var ttrip := float(_snap.get("t_trip_k", 900.0))
	var sink_k := float(_snap.get("heatsink_temp_k", 295.0))
	var sink_max := maxf(320.0, float(_snap.get("heatsink_max_k", 520.0)))
	var rad_ext := bool(_snap.get("radiator_deployed", true))
	var ir_kw := float(_snap.get("ir_signature_kw", 0.0))
	var t_norm := clampf((dtk - 280.0) / maxf(100.0, ttrip - 260.0), 0.0, 1.0)
	var t_col := CORAL if (bool(_snap.get("thermal_trip", false)) or dtk >= twarn) else (AMBER if dtk >= 550.0 else GREEN)
	draw_string(_mono, Vector2(pad, y2 + 10.0), "THERMAL / IR", HORIZONTAL_ALIGNMENT_LEFT, -1, 9, TEAL)
	draw_string(_mono, Vector2(pad, y2 + 10.0), "%.0fK %s %.0fK · IR %.1fkW" % [dtk, "EXT" if rad_ext else "SINK", sink_k, ir_kw], HORIZONTAL_ALIGNMENT_RIGHT, bw, 9, t_col)
	var r3 := Rect2(pad, y2 + 14.0, bw, 7.0)
	draw_rect(r3, BAR_BG, true)
	draw_rect(Rect2(r3.position, Vector2(bw * t_norm, r3.size.y)), t_col, true)
	var warn_x := r3.position.x + bw * clampf((twarn - 280.0) / maxf(100.0, ttrip - 260.0), 0.0, 1.0)
	draw_line(Vector2(warn_x, r3.position.y - 1.0), Vector2(warn_x, r3.end.y + 1.0), AMBER, 1.5)
	var r3b := Rect2(pad, y2 + 22.0, bw, 4.0)
	draw_rect(r3b, BAR_BG, true)
	var sink_f := clampf((sink_k - 280.0) / maxf(40.0, sink_max - 280.0), 0.0, 1.0)
	draw_rect(Rect2(r3b.position, Vector2(bw * sink_f, r3b.size.y)), LAVENDER if not rad_ext else Color(0.25, 0.42, 0.56, 0.7), true)

	# 4. MAIN PROPELLANT & DELTA-V
	var y3 := y2 + row_h
	var mf := float(_snap.get("main_fuel_kg", 0.0))
	var mcap := maxf(1.0, float(_snap.get("main_fuel_cap_kg", 120.0)))
	var dv := float(_snap.get("remaining_dv_mps", 0.0))
	var m_frac := clampf(mf / mcap, 0.0, 1.0)
	var m_col := CORAL if m_frac < 0.2 else (AMBER if m_frac < 0.4 else GREEN)
	draw_string(_mono, Vector2(pad, y3 + 10.0), "MAIN FUEL / dV", HORIZONTAL_ALIGNMENT_LEFT, -1, 9, TEAL)
	draw_string(_mono, Vector2(pad, y3 + 10.0), "%.1f/%.0fkg · dV %.0fm/s" % [mf, mcap, dv], HORIZONTAL_ALIGNMENT_RIGHT, bw, 9, m_col)
	var r4 := Rect2(pad, y3 + 14.0, bw, 11.0)
	draw_rect(r4, BAR_BG, true)
	draw_rect(Rect2(r4.position, Vector2(bw * m_frac, r4.size.y)), m_col, true)

	# 5. RCS PROPELLANT & CREW G-STRESS
	var y4 := y3 + row_h
	var rf := float(_snap.get("rcs_fuel_kg", 0.0))
	var rcap := maxf(1.0, float(_snap.get("rcs_fuel_cap_kg", 30.0)))
	var unlim_rcs := bool(_snap.get("unlimited_rcs", false))
	var r_frac := 1.0 if unlim_rcs else clampf(rf / rcap, 0.0, 1.0)
	var stress := clampf(float(_snap.get("crew_stress", 0.0)), 0.0, 1.0)
	var gloc := bool(_snap.get("g_loc_active", false))
	var st_col := CORAL if (gloc or stress >= 0.75) else (AMBER if stress >= 0.45 else CYAN)
	var rcs_hdr := "RCS UNLIM (TRAIN)" if unlim_rcs else ("RCS %.1f/%.0fkg" % [rf, rcap])
	draw_string(_mono, Vector2(pad, y4 + 10.0), "RCS & CREW G", HORIZONTAL_ALIGNMENT_LEFT, -1, 9, TEAL)
	draw_string(_mono, Vector2(pad, y4 + 10.0), "%s · %s %.0f%%" % [rcs_hdr, "G-LOC!" if gloc else "STRESS", stress * 100.0], HORIZONTAL_ALIGNMENT_RIGHT, bw, 9, st_col)
	var half_w := (bw - 8.0) * 0.5
	draw_rect(Rect2(pad, y4 + 14.0, half_w, 10.0), BAR_BG, true)
	draw_rect(Rect2(pad, y4 + 14.0, half_w * r_frac, 10.0), CYAN, true)
	draw_rect(Rect2(pad + half_w + 8.0, y4 + 14.0, half_w, 10.0), BAR_BG, true)
	draw_rect(Rect2(pad + half_w + 8.0, y4 + 14.0, half_w * stress, 10.0), st_col, true)
