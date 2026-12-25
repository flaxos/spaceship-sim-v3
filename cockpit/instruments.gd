extends Control

const ReadoutLabels = preload("res://readout_labels.gd")

signal telemetry_drawn(snapshot: Dictionary)

const ExpanseTheme = preload("res://theme/expanse_theme.gd")
const ExpanseTokens = preload("res://theme/expanse_tokens.gd")
const ArrivalTiming = preload("res://arrival_timing.gd")
const LayoutRails = preload("res://theme/layout_rails.gd")
const ScaleRegistry = preload("res://scale_registry.gd")

const INK := Color("f2ecdf")
const MUTED := Color("a0a9bc")
const APERTURE := Color("333b53")
const AMBER := Color("ffb275")
const TEAL := Color("8de4dd")
const LAVENDER := Color("b3a1de")
const WARNING := Color("fd826b")
const EMERALD := Color("62f5a8")
const ALERT_RED := Color("ff3b30")
const PANEL := Color(0.016, 0.028, 0.056, 0.94)

var camera: Camera3D
var declutter_mode := "FULL"
var orbit_frame := "TARGET_REL"
var selected_target_id := ""
var palette_mode := "DEFAULT"
var ui_font_scale := 1.0
var onboarding_tips := true
# The inspector follows the last drawn instruments, including off-centre travel arrows.
var lesson_markers := {}
# Computed backing and text geometry from the latest _draw(), verified by scaling tests.
var hud_rects := {}
var _last_shakedown_bottom_y := 160.0
var _palette: Dictionary = {
	"ink": INK, "amber": AMBER, "teal": TEAL, "lavender": LAVENDER, "warning": WARNING,
	"emerald": EMERALD, "alert_red": ALERT_RED,
}
var _snapshot: Dictionary = {}
var _pose: Dictionary = {}
var _local: Dictionary = {}
var _last_shown := ""
var _font: Font
var _mono: Font
var _hit_marker_tag := ""
var _hit_marker_kind := "hit"
var _hit_marker_started_us := 0
var _hit_marker_until_us := 0
var _marker_safe_bounds := Rect2()


func trigger_hit_marker(tag: String, kind: String = "hit", now_us: int = 0) -> void:
	var t_now := now_us if now_us > 0 else Time.get_ticks_usec()
	_hit_marker_tag = tag
	_hit_marker_kind = kind
	_hit_marker_started_us = t_now
	var dur_us := 1_650_000 if kind == "kill" else (900_000 if kind in ["precision", "crit"] else 680_000)
	_hit_marker_until_us = t_now + dur_us
	queue_redraw()


func _ready() -> void:
	_font = ExpanseTheme.display_bold()
	_mono = ExpanseTheme.mono_font()
	set_palette_mode(palette_mode)


func update_flight(pose: Dictionary, snapshot: Dictionary, local: Dictionary) -> void:
	_pose = pose
	_snapshot = snapshot
	_local = local
	queue_redraw()


func _shakedown_dict() -> Dictionary:
	var sv: Variant = _snapshot.get("shakedown")
	return sv if sv is Dictionary else {}


func _training() -> bool:
	return _snapshot.get("fixture") in ["tutorial_01", "shakedown_00"]


func _contact_detail_rect(view: Vector2) -> Rect2:
	# The default lesson ribbon already carries range and relative speed. V restores the details.
	if _training() and declutter_mode != "FULL":
		return Rect2()
	if bool(_local.get("fullscreen_holo_open", false)):
		return Rect2()
	var comp_rect: Rect2 = _local.get("companion_panel_rect", Rect2())
	if comp_rect.has_area():
		return Rect2()
	var boost := _vp_boost(view.x)
	var base_w := 274.0 if view.x >= 1600.0 else 246.0
	var box_w := clampf(base_w * (1.0 + maxf(0.0, ui_font_scale - 1.0) * 0.42), base_w, 336.0) if view.x >= 1100.0 else 246.0
	var base_right := view.x - (324.0 if view.x >= 1100.0 else 28.0)
	var plot_rect: Rect2 = _local.get("helm_plot_rect", Rect2())
	if plot_rect.has_area():
		base_right = minf(base_right, plot_rect.position.x - 10.0)
	var x := maxf(28.0, base_right - box_w)
	var y := 128.0 if view.x >= 1100.0 else 92.0
	if not _shakedown_dict().is_empty():
		var bar_rect: Rect2 = _local.get("shakedown_bar_rect", Rect2())
		var min_y := (bar_rect.end.y + 6.0) if bar_rect.has_area() else (shakedown_strip_bottom_y(view.x) + 34.0)
		y = maxf(194.0, min_y) # Keep the lesson strip and the buttons below it clear.
	var hdr_h := float(_measure(_mono, "TGT", _scaled_size(12 + boost)).height)
	var row_h := float(_measure(_mono, "CPA", _scaled_size(11 + boost)).height)
	var box_h := ceilf(maxf(66.0, 14.0 + hdr_h + row_h * 2.0 + 8.0))
	var rect := Rect2(x, y, box_w, box_h)
	var rd: Rect2 = _local.get("right_drawer_rect", Rect2())
	if rd.has_area() and rect.intersects(rd.grow(4.0)):
		return Rect2()
	return rect


func shakedown_strip_bottom_y(width: float) -> float:
	if _shakedown_dict().is_empty():
		return 160.0
	if _mono == null:
		return maxf(160.0, _last_shakedown_bottom_y)
	var shk := _shakedown_dict()
	var metrics := _shakedown_strip_metrics(width, shk)
	return float((metrics.box as Rect2).end.y)


func _hud_tier() -> int:
	var shk := _shakedown_dict()
	if shk.is_empty():
		return 5
	return clampi(int(shk.get("hud_tier", 5)), 0, 5)


func _sight_tier() -> int:
	# V reveals the equipment line without changing which instruments the pilot has unlocked.
	var unlocked := _hud_tier()
	if _training() and declutter_mode != "FULL" and _shakedown_dict().get("mode", "CADET") == "CADET":
		return mini(unlocked, 4)
	return unlocked


func _draw() -> void:
	lesson_markers.clear()
	hud_rects.clear()
	if _font == null or _local.is_empty():
		return
	var view := get_viewport_rect().size
	if view.x < 200.0 or view.y < 140.0:
		return
	var holo_open := bool(_local.get("fullscreen_holo_open", false))
	if holo_open:
		if not _snapshot.is_empty():
			var h_token := "%s/%s/%d" % [_snapshot.get("epoch", ""), _snapshot.get("session", ""), int(_snapshot.get("revision", 0))]
			if h_token != _last_shown:
				_last_shown = h_token
				telemetry_drawn.emit(_snapshot)
		return
	var comp_rect: Rect2 = _local.get("companion_panel_rect", Rect2())
	var full_dash_h := LayoutRails.dashboard_height_for(view, declutter_mode)
	var use_compact_comp_ribbon := comp_rect.has_area() and declutter_mode == "FULL" and comp_rect.end.y > (view.y - full_dash_h - 26.0 - 4.0)
	var eff_declutter := "TACTICAL" if use_compact_comp_ribbon else declutter_mode
	var dash_h := LayoutRails.dashboard_height_for(view, eff_declutter)
	var dashboard_y := view.y - dash_h - 26.0
	var hud_online: bool = _snapshot.get("hud_bus_online", true)
	var tier := _hud_tier()
	_cockpit_frame(view, dashboard_y)
	_draw_g_stress_vignette(view)
	_header(view.x)
	if hud_online:
		if not holo_open and not comp_rect.has_area():
			_sight(view, dashboard_y)
		if eff_declutter == "FULL":
			var panel_width := (view.x - 82.0) / 3.0
			if tier >= 3:
				_drive_panel(Vector2(28, dashboard_y), panel_width)
				_motion_panel(Vector2(41 + panel_width, dashboard_y), panel_width)
			else:
				_locked_panel(Vector2(28, dashboard_y), panel_width, "MAIN DRIVE", "Introduced during main-drive practice", eff_declutter)
				_locked_panel(Vector2(41 + panel_width, dashboard_y), panel_width, "BEACON APPROACH", "Introduced during main-drive practice", eff_declutter)
			_control_panel(Vector2(54 + panel_width * 2.0, dashboard_y), panel_width)
		elif eff_declutter == "TACTICAL":
			_draw_tactical_ribbon(view, dashboard_y)
		elif _training():
			_lesson_line(_training_readings()[0] + "    V · More readings", Vector2(30, view.y - 46), view.x - 60, 13, TEAL)
		else:
			_label("MINIMAL HUD  ·  RNG %.1f m  SPD %.2f m/s  DELIV %.0f%%  [V] EXPAND" % [
				_snapshot.get("range_m", 0.0), _snapshot.get("speed_mps", 0.0), _snapshot.get("delivered", 0.0) * 100.0
			], Vector2(30, view.y - 46.0), 13, TEAL, true)
	else:
		_hud_blackout(view, dashboard_y)
	if hud_online and not holo_open and not comp_rect.has_area():
		_draw_camera_clarity(view)
		_draw_mission_card_overlay(view, dashboard_y)
	_footer(view)
	if _snapshot.is_empty():
		return
	var token := "%s/%s/%d" % [_snapshot.get("epoch", ""), _snapshot.get("session", ""), int(_snapshot.get("revision", 0))]
	if token != _last_shown:
		_last_shown = token
		telemetry_drawn.emit(_snapshot)


func _locked_panel(at: Vector2, width: float, title: String, note: String, eff_mode: String = "") -> void:
	var mode_use := declutter_mode if eff_mode.is_empty() else eff_mode
	var h := LayoutRails.dashboard_height_for(get_viewport_rect().size, mode_use)
	var rect := Rect2(at, Vector2(width, h))
	_round_panel(rect, Color(0.025, 0.040, 0.070, 0.36), 10)
	draw_rect(rect, Color(0.24, 0.31, 0.44, 0.28), false, 1.0)
	draw_line(at + Vector2(16, 32), at + Vector2(width - 16, 32), Color(0.24, 0.31, 0.44, 0.28), 1.0)
	var t_sz := _fit_size(_mono, title, 13, width - 34.0, 10)
	var t_m := _measure(_mono, title, t_sz)
	_draw_exact(_mono, title, Vector2(at.x + 17.0, _baseline_in_rect(Rect2(at.x, at.y + 2.0, width, 28.0), t_m)), t_sz, Color(0.55, 0.62, 0.72, 0.48), width - 34.0)
	var n_sz := _fit_size(_mono, note, 11, width - 32.0, 9)
	var n_m := _measure(_mono, note, n_sz)
	var nx := at.x + maxf(16.0, (width - float(n_m.width)) * 0.5)
	_draw_exact(_mono, note, Vector2(nx, at.y + h * 0.58), n_sz, Color(0.62, 0.70, 0.80, 0.52), width - 32.0)


func _training_readings() -> Array[String]:
	var shk := _shakedown_dict()
	if _snapshot.get("finished", false):
		return ["Shakedown complete" if not shk.is_empty() else "Beacon approach complete", "Esc · Menu    F5 · Fly again"]
	var gid := str(shk.get("gate_id", ""))
	var speed := float(_snapshot.get("speed_mps", 0.0))
	var thrust := float(_snapshot.get("delivered", 0.0)) * 100.0
	var heading := "Heading %03d°" % roundi(float(_snapshot.get("heading_deg", 0.0)))
	var first := "Range %.0f m    Relative speed %.2f m/s    Thrust %.0f%%" % [_snapshot.get("range_m", 0.0), speed, thrust]
	var second := "V · More readings     F11 · Navigation     ? · Explain an instrument"
	match gid:
		"M0.1":
			first = "Helm is yours" if "helm" in _snapshot.get("held_seats", []) else ("Helm open" if _snapshot.get("owner") == null else "Helm occupied")
			first += "    ·    Controls neutral" if _snapshot.get("neutral_ready", false) else "    ·    Drive safe"
			second = "Helm steers the ship. Arming lets the drive respond to your controls."
		"M0.2", "M0.3":
			var omega: Array = _snapshot.get("omega_body_rad_s", [0.0, 0.0, 0.0])
			first = "%s    Turning %.1f°/s    Attitude hold %s" % [heading, rad_to_deg(_to_vec3(omega).length()), "on" if _snapshot.get("sas_enabled", true) else "off"]
			second = "The centre dot shows where the nose points." if gid == "M0.2" else "With hold on, releasing the controls stops the turn."
		"M0.4":
			first = "%s    Drift %.2f m/s    Main drive %.0f%%" % [heading, speed, thrust]
			second = "A / D · Left / right     W / S · Forward / back     R / F · Up / down"
			if _local.get("source") == "HOTAS":
				second = "Use the translation stick to slide. Push the other way to slow down."
		"M0.5", "M0.6", "M0.7":
			first = "%s    Speed %.1f m/s    Main drive %.0f%%" % [heading, speed, thrust]
			second = "Nose shows where you point. Travel shows where you move. The coral X shows where to brake."
			if gid == "M0.5":
				second = "Selected · %s    Tab · Change selection    N · Face selection    0 · Coast" % ReadoutLabels.text(selected_target_id)
			elif gid == "M0.7":
				second = "Buoy Alpha · %.0f m away    Selected · %s    Tab · Change selection" % [_snapshot.get("range_m", 0.0), ReadoutLabels.text(selected_target_id)]
		"M0.8", "M0.11":
			second = "Selected · %s     Tab · Change selection     X · Cancel assist" % ReadoutLabels.text(selected_target_id)
		"M0.9":
			second = "Drive %.1f K    Radiators %s    F6 · Engineering" % [_snapshot.get("drive_temp_k", 0.0), "extended" if _snapshot.get("radiator_deployed", false) else "retracted"]
		"M0.10":
			second = "Sensors · %s     F7 · Ops" % ReadoutLabels.text(_snapshot.get("sensor_mode"))
	if _snapshot.get("assist_mode", "MANUAL") != "MANUAL":
		var m_code := str(_snapshot.get("assist_mode", "")).to_upper()
		var p_code := str(_snapshot.get("assist_phase", "")).to_upper()
		if m_code == "HARD_FLIP_BURN" and p_code == "BRACE":
			var cd_s := float(_snapshot.get("hard_flip_countdown_s", 0.0))
			second = "Assist · Hard flip & burn    Brace %.1fs (Shift+B Mark)    X · Abort" % cd_s
		else:
			second = "Assist · %s    %s    X · Take over" % [ReadoutLabels.text(m_code), ReadoutLabels.text(p_code)]
	return [first, second]


func _draw_tactical_ribbon(view: Vector2, dashboard_y: float) -> void:
	var r := Rect2(28.0, dashboard_y + 4.0, view.x - 56.0, 56.0)
	_round_panel(r, PANEL, 8)
	hud_rects["tactical_ribbon"] = r
	var max_w := r.size.x - 32.0
	if _training():
		var shk := _shakedown_dict()
		if _local.get("lesson_panel_open", false) and not shk.is_empty() and not shk.get("completed", false) and shk.get("mode") != "VETERAN":
			_draw_shakedown_strip(view.x, shk)
			return
		var lines := _training_readings()
		_draw_two_fitted_lines_in_rect(r, lines[0], 15, TEAL, lines[1], 12, INK, 16.0, max_w)
		return
	var deliv := float(_snapshot.get("delivered", 0.0)) * 100.0
	var temp_k := float(_snapshot.get("drive_temp_k", 300.0))
	var rng := float(_snapshot.get("range_m", 0.0))
	var spd := float(_snapshot.get("speed_mps", 0.0))
	var cls := float(_snapshot.get("closing_mps", 0.0))
	var dv := float(_snapshot.get("remaining_dv_mps", 0.0))
	var ag := float(_snapshot.get("accel_g", 0.0))
	var summary := "TACTICAL HUD · DRV %.0f%%  TEMP %.0fK  %.1fG  dV %.0fm/s  |  RNG %.0fm  SPD %.1fm/s  CLS %+.1fm/s" % [
		deliv, temp_k, ag, dv, rng, spd, cls
	]
	var sz := _fit_size(_mono, summary, 12, max_w, 9)
	var m := _measure(_mono, summary, sz)
	_draw_exact(_mono, summary, Vector2(r.position.x + 16.0, _baseline_in_rect(r, m)), sz, TEAL, max_w)


func _draw_two_fitted_lines_in_rect(rect: Rect2, line1: String, base1: int, col1: Color, line2: String, base2: int, col2: Color, pad_x: float, max_w: float) -> void:
	var s1 := _fit_size(_mono, line1, base1, max_w, 11)
	var s2 := _fit_size(_mono, line2, base2, max_w, 10)
	var m1 := _measure(_mono, line1, s1)
	var m2 := _measure(_mono, line2, s2)
	var gap := 3.0
	while (float(m1.height) + float(m2.height) + gap) > rect.size.y - 8.0 and (s1 > 11 or s2 > 10):
		if s1 >= s2 and s1 > 11:
			s1 -= 1
			m1 = _measure(_mono, line1, s1)
		elif s2 > 10:
			s2 -= 1
			m2 = _measure(_mono, line2, s2)
		else:
			break
	var total_h := float(m1.height) + float(m2.height) + gap
	var top_y := rect.position.y + (rect.size.y - total_h) * 0.5
	_draw_exact(_mono, line1, Vector2(rect.position.x + pad_x, top_y + float(m1.ascent)), s1, col1, max_w)
	_draw_exact(_mono, line2, Vector2(rect.position.x + pad_x, top_y + float(m1.height) + gap + float(m2.ascent)), s2, col2, max_w)


func _draw_g_stress_vignette(view: Vector2) -> void:
	if _snapshot.get("v", 1) < 2:
		return
	var stress: float = float(_snapshot.get("crew_stress", 0.0))
	var accel_g: float = float(_snapshot.get("accel_g", 0.0))
	var g_loc: bool = bool(_snapshot.get("g_loc_active", false))
	var pulse := 0.5 + 0.5 * sin(float(Time.get_ticks_msec()) * 0.0085)
	if g_loc or stress >= 0.45 or accel_g >= 2.5:
		var bio_txt := "BIO %.1fG · STRESS %.0f%%" % [accel_g, stress * 100.0]
		var bio_sz := _fit_size(_mono, bio_txt, 9, view.x - 120.0, 9)
		var bio_m := _measure(_mono, bio_txt, bio_sz)
		var bw := ceilf(maxf(178.0, float(bio_m.width) + 18.0))
		var bh := ceilf(maxf(22.0, float(bio_m.height) + 11.0))
		var bx := view.x * 0.5 - bw * 0.5
		var has_top_banner: bool = (
			bool(_snapshot.get("finished", false))
			or str(_snapshot.get("assist_mode", "MANUAL")) != "MANUAL"
			or (str(_snapshot.get("fixture", "")) == "tutorial_01" and bool(_snapshot.get("hud_bus_online", true)) and onboarding_tips)
		)
		var by := (146.0 if ui_font_scale > 1.15 else 134.0) if (g_loc or has_top_banner) else 98.0
		var bio_rect := Rect2(bx, by, bw, bh)
		_round_panel(bio_rect, PANEL, 5)
		var bcol := WARNING if (g_loc or stress >= 0.72) else AMBER
		var fill_w := clampf(stress, 0.0, 1.0) * (bw - 12.0)
		draw_rect(Rect2(bx + 6.0, bio_rect.end.y - 6.0, bw - 12.0, 3.0), Color(0.14, 0.20, 0.30, 0.85), true)
		draw_rect(Rect2(bx + 6.0, bio_rect.end.y - 6.0, fill_w, 3.0), bcol, true)
		_draw_exact(_mono, bio_txt, Vector2(bx + 8.0, by + 3.0 + float(bio_m.ascent)), bio_sz, bcol, bw - 16.0)
	if not g_loc and stress < 0.75:
		return
	var alpha := (0.28 + 0.12 * pulse) if g_loc else clampf((stress - 0.75) * 1.1, 0.08, 0.24)
	var band := 26.0 if g_loc else 18.0
	var tint := Color(WARNING.r, WARNING.g, WARNING.b, alpha) if g_loc else Color(AMBER.r, AMBER.g, AMBER.b, alpha)
	draw_rect(Rect2(0.0, 0.0, view.x, band), tint, true)
	draw_rect(Rect2(0.0, view.y - band, view.x, band), tint, true)
	draw_rect(Rect2(0.0, band, band, view.y - band * 2.0), tint, true)
	draw_rect(Rect2(view.x - band, band, band, view.y - band * 2.0), tint, true)
	if g_loc:
		var gloc_txt := "G-LOC THRESHOLD · DRIVE THROTTLED TO 25%"
		var gloc_sz := _fit_size(_mono, gloc_txt, 11, view.x - 120.0, 9)
		var gloc_m := _measure(_mono, gloc_txt, gloc_sz)
		var gw := ceilf(maxf(330.0, float(gloc_m.width) + 28.0))
		var gh := ceilf(maxf(26.0, float(gloc_m.height) + 10.0))
		var grect := Rect2(view.x * 0.5 - gw * 0.5, 96.0, gw, gh)
		_round_panel(grect, PANEL, 6)
		_draw_exact(_mono, gloc_txt, Vector2(grect.position.x + 14.0, _baseline_in_rect(grect, gloc_m)), gloc_sz, WARNING, gw - 28.0)


func _hud_blackout(view: Vector2, dashboard_y: float) -> void:
	if not _shakedown_dict().is_empty():
		var box_y := dashboard_y + 4.0
		var lesson: Dictionary = _local.get("lesson", {})
		var r := Rect2(28, box_y, view.x - 56, 56)
		_round_panel(r, PANEL, 8)
		_draw_two_fitted_lines_in_rect(
			r,
			"Training fault · Display offline. " + str(lesson.get("action", "Press F1 to open ShipOS.")), 14, WARNING,
			str(lesson.get("check", "Type hud on and press Enter to restore the display.")), 13, INK,
			16.0, r.size.x - 32.0
		)
		return
	var max_bw := view.x - 72.0
	var l1 := "HUD BUS OFFLINE · MAIN DISPLAY LOST POWER"
	var l2 := "EMERGENCY BUS LIVE · PRESS [~] OR [F1] FOR SHIPOS TERMINAL"
	var l3 := "RUN 'hud on' OR 'breaker hud reset' TO RESTORE PRIMARY HUD"
	var s1 := _fit_size(_mono, l1, 16, max_bw - 48.0, 12)
	var s2 := _fit_size(_mono, l2, 13, max_bw - 48.0, 10)
	var s3 := _fit_size(_mono, l3, 12, max_bw - 48.0, 10)
	var m1 := _measure(_mono, l1, s1)
	var m2 := _measure(_mono, l2, s2)
	var m3 := _measure(_mono, l3, s3)
	var bw := ceilf(clampf(maxf(maxf(float(m1.width), float(m2.width)), float(m3.width)) + 48.0, 580.0, max_bw))
	var bh := ceilf(maxf(114.0, 28.0 + float(m1.height) + float(m2.height) + float(m3.height) + 18.0))
	var box := Rect2(view.x * 0.5 - bw * 0.5, view.y * 0.40, bw, bh)
	_round_panel(box, PANEL, 12)
	draw_rect(box, _remap_color(WARNING), false, 1.5)
	var y := box.position.y + 14.0
	_draw_exact(_mono, l1, Vector2(box.position.x + 24.0, y + float(m1.ascent)), s1, WARNING, bw - 48.0)
	y += float(m1.height) + 9.0
	_draw_exact(_mono, l2, Vector2(box.position.x + 24.0, y + float(m2.ascent)), s2, TEAL, bw - 48.0)
	y += float(m2.height) + 9.0
	_draw_exact(_mono, l3, Vector2(box.position.x + 24.0, y + float(m3.ascent)), s3, AMBER, bw - 48.0)
	var bpanel := Rect2(28, dashboard_y, view.x - 56.0, 188.0)
	_round_panel(bpanel, Color(0.02, 0.03, 0.05, 0.85), 14)
	var off_txt := "INSTRUMENTATION OFFLINE — SHIPOS / ENGINEERING RECOVERY REQUIRED"
	var off_sz := _fit_size(_mono, off_txt, 15, bpanel.size.x - 56.0, 11)
	var off_m := _measure(_mono, off_txt, off_sz)
	_draw_exact(_mono, off_txt, Vector2(56.0, _baseline_in_rect(bpanel, off_m)), off_sz, WARNING, bpanel.size.x - 56.0)


func _header(width: float) -> void:
	var plaque := Rect2(28, 21, 184, 60)
	_round_panel(plaque, AMBER, 18)
	var training := _training()
	var sub_txt := "FLIGHT TRAINING" if training else "FLIGHT LAB"
	var station := "TACTICAL" if _local.get("station") == "tactical" else "HELM"
	var sub_sz := mini(_fit_size(_mono, sub_txt, 11, plaque.size.x - 28.0, 9), 13)
	var st_sz := _fit_size(_font, station, 26, plaque.size.x - 28.0, 16)
	var sub_m := _measure(_mono, sub_txt, sub_sz)
	var st_m := _measure(_font, station, st_sz)
	var plaque_gap := 2.0
	while float(sub_m.height) + float(st_m.height) + plaque_gap > plaque.size.y - 10.0 and (st_sz > 16 or sub_sz > 9):
		if st_sz > 16:
			st_sz -= 1
			st_m = _measure(_font, station, st_sz)
		elif sub_sz > 9:
			sub_sz -= 1
			sub_m = _measure(_mono, sub_txt, sub_sz)
		else:
			break
	var plaque_top := plaque.position.y + (plaque.size.y - (float(sub_m.height) + float(st_m.height) + plaque_gap)) * 0.5
	var sub_y := plaque_top + float(sub_m.ascent)
	var st_y := plaque_top + float(sub_m.height) + plaque_gap + float(st_m.ascent)
	_draw_exact(_mono, sub_txt, Vector2(plaque.position.x + 14.0, sub_y), sub_sz, Color("23253c"), plaque.size.x - 28.0)
	_draw_exact(_font, station, Vector2(plaque.position.x + 14.0, st_y), st_sz, Color("141829"), plaque.size.x - 28.0)
	hud_rects["plaque"] = plaque
	hud_rects["plaque_sub"] = Rect2(plaque.position.x + 14.0, plaque_top, float(sub_m.width), float(sub_m.height))
	hud_rects["plaque_station"] = Rect2(plaque.position.x + 14.0, plaque_top + float(sub_m.height) + plaque_gap, float(st_m.width), float(st_m.height))

	var stale: bool = _local.stale
	var live: bool = _local.online and not stale
	var role := str(_snapshot.get("role", "observer")).to_upper()
	var armed: bool = _snapshot.get("armed", false)
	var condition := "STALE" if stale else "LIVE" if live else "CONNECTING"
	var state := "DOCKED" if _snapshot.get("dock_state", "FREE") == "HARD_LATCH" else ("ARMED" if armed else "CUT")
	var seats_tag := ""
	var ho_raw: Variant = _snapshot.get("handoff_offers")
	var ho: Dictionary = ho_raw if ho_raw is Dictionary else {}
	var my_sess := str(_snapshot.get("session", ""))
	var incoming_hof_seats: PackedStringArray = PackedStringArray()
	for h_seat in ho.keys():
		var pair: Variant = ho.get(h_seat)
		if pair is Dictionary and not my_sess.is_empty() and str((pair as Dictionary).get("to", "")) == my_sess:
			incoming_hof_seats.append(str(h_seat).to_upper())
	if _snapshot.get("v", 1) >= 2 and _snapshot.has("seat_owners"):
		var so: Dictionary = _snapshot.seat_owners
		if so.has("engineering"):
			seats_tag += "  /  " + ("ENG:HOF" if ho.has("engineering") else ("ENG:OK" if so.get("engineering") != null else "ENG:OPEN"))
		if so.has("ops"):
			seats_tag += "  /  " + ("OPS:HOF" if ho.has("ops") else ("OPS:OK" if so.get("ops") != null else "OPS:OPEN"))
		if so.has("command"):
			seats_tag += "  /  " + ("CMD:HOF" if ho.has("command") else ("CMD:OK" if so.get("command") != null else "CMD:OPEN"))
		if so.has("tactical") and ho.has("tactical"):
			seats_tag += "  /  TAC:HOF"
		if ho.has("helm"):
			seats_tag += "  /  HELM:HOF"
	var cond_tag := ""
	var ac := str(_snapshot.get("alert_condition", "GREEN")).to_upper()
	if ac != "GREEN":
		cond_tag += " [%s]" % ac
	var wo_map: Variant = _snapshot.get("watch_officers")
	if wo_map is Dictionary:
		var wo_cnt := 0
		for sk in wo_map:
			if wo_map[sk] is Dictionary and bool(wo_map[sk].get("active", false)):
				wo_cnt += 1
		if wo_cnt > 0:
			cond_tag += " [WO:%d]" % wo_cnt
	var marker := "%s  /  %s  /  %s%s%s" % [condition, role, state, seats_tag, cond_tag] if live or stale else condition
	if training and live:
		var seat := "Helm is yours" if "helm" in _snapshot.get("held_seats", []) else ("Helm open" if _snapshot.get("owner") == null else "Helm occupied")
		marker = "%s  ·  %s" % [seat, "Drive armed" if armed else "Drive safe"]
	var color := WARNING if stale else TEAL if live else AMBER
	var show_compass: bool = _snapshot.get("hud_bus_online", true) and declutter_mode != "MINIMAL" and _hud_tier() >= 1 and not _snapshot.is_empty()
	var compass_cx := minf(width * 0.42, 468.0) if width >= 1100.0 else (width * 0.5)
	var dock_rect: Rect2 = _local.get("cic_dock_rect", Rect2())
	var dock_top := dock_rect.position.y if dock_rect.has_area() else 64.0
	var dock_bottom := dock_rect.end.y if dock_rect.has_area() else 90.0
	var badge_left_lim := (compass_cx + 114.0 + 12.0) if show_compass else (plaque.end.x + 12.0)
	var badge_avail_w := maxf(140.0, (width - 28.0) - badge_left_lim)
	var badge_pad_x := 12.0
	var badge_pad_y := 5.0
	var badge_max_h := maxf(34.0, dock_top - 4.0 - 16.0)
	var badge_sz := _fit_size(_mono, marker, 14 + _vp_boost(width), badge_avail_w - badge_pad_x * 2.0, 9)
	var badge_m := _measure(_mono, marker, badge_sz)
	while badge_sz > 9 and float(badge_m.height) + badge_pad_y * 2.0 > badge_max_h:
		badge_sz -= 1
		badge_m = _measure(_mono, marker, badge_sz)
	var badge_w := ceilf(minf(badge_avail_w, float(badge_m.width) + badge_pad_x * 2.0))
	var badge_h := ceilf(maxf(34.0, float(badge_m.height) + badge_pad_y * 2.0))
	var badge_y := 22.0 if (22.0 + badge_h <= dock_top - 4.0) else maxf(14.0, dock_top - 4.0 - badge_h)
	var badge_rect := Rect2(width - 28.0 - badge_w, badge_y, badge_w, badge_h)
	_round_panel(badge_rect, PANEL, 12)
	_draw_exact(_mono, marker, Vector2(badge_rect.position.x + badge_pad_x, _baseline_in_rect(badge_rect, badge_m)), badge_sz, color, badge_rect.size.x - badge_pad_x * 2.0)
	hud_rects["status_badge"] = badge_rect
	hud_rects["status_badge_text"] = Rect2(badge_rect.position.x + badge_pad_x, badge_rect.position.y + (badge_rect.size.y - float(badge_m.height)) * 0.5, float(badge_m.width), float(badge_m.height))
	hud_rects["status_badge_font_size"] = badge_sz

	var shk := _shakedown_dict()
	var holo_open := bool(_local.get("fullscreen_holo_open", false))
	var comp_rect: Rect2 = _local.get("companion_panel_rect", Rect2())
	var rd: Rect2 = _local.get("right_drawer_rect", Rect2())
	var has_incoming_hof := incoming_hof_seats.size() > 0
	var action: String = _local.action
	if has_incoming_hof:
		action = "HANDOFF IN: %s OFFERED" % ", ".join(incoming_hof_seats)
	elif _snapshot.get("fleet_ids", []).size() > 1:
		var ship_tag := "SHIP %s (%s) · " % [str(_snapshot.get("ship_id", "")), str(_snapshot.get("faction", "")).to_upper()]
		action = ship_tag + action
	if (has_incoming_hof or (shk.is_empty() and (not training or not onboarding_tips))) and not action.is_empty() and not holo_open:
		var act_left := (dock_rect.end.x + 10.0) if dock_rect.has_area() else (plaque.end.x + 12.0)
		var act_avail := (width - 28.0) - act_left
		if act_avail >= 120.0:
			var act_pad_x := 8.0
			var act_sz := _fit_size(_mono, action, 12 + (_vp_boost(width) / 2), act_avail - act_pad_x * 2.0, 9)
			var act_m := _measure(_mono, action, act_sz)
			var act_w := ceilf(minf(act_avail, float(act_m.width) + act_pad_x * 2.0))
			var act_h := ceilf(maxf(22.0, float(act_m.height) + 6.0))
			var act_y := (dock_rect.position.y + (dock_rect.size.y - act_h) * 0.5) if dock_rect.has_area() else maxf(badge_rect.end.y + 6.0, 62.0)
			act_y = maxf(badge_rect.end.y + 4.0, act_y)
			if comp_rect.has_area() and act_y + act_h > comp_rect.position.y - 4.0:
				act_y = maxf(badge_rect.end.y + 3.0, comp_rect.position.y - act_h - 4.0)
			var act_rect := Rect2(width - 28.0 - act_w, act_y, act_w, act_h)
			if not comp_rect.has_area() or not act_rect.intersects(comp_rect):
				if has_incoming_hof:
					_round_panel(act_rect, Color(0.05, 0.24, 0.16, 0.96), 6)
					draw_rect(act_rect, _remap_color(EMERALD), false, 1.5)
					_draw_exact(_mono, action, Vector2(act_rect.position.x + act_pad_x, _baseline_in_rect(act_rect, act_m)), act_sz, EMERALD, act_rect.size.x - act_pad_x * 2.0)
					hud_rects["handoff_banner"] = act_rect
				else:
					_round_panel(act_rect, PANEL, 6)
					_draw_exact(_mono, action, Vector2(act_rect.position.x + act_pad_x, _baseline_in_rect(act_rect, act_m)), act_sz, INK, act_rect.size.x - act_pad_x * 2.0)
					hud_rects["action_line"] = act_rect
		elif not comp_rect.has_area() and action != "PILOT INPUT LIVE" and not _snapshot.get("finished", false) and _snapshot.get("assist_mode", "MANUAL") == "MANUAL":
			var nav_r: Rect2 = _local.get("helm_nav_rect", Rect2())
			var plot_r: Rect2 = _local.get("helm_plot_rect", Rect2())
			var cl := maxf(28.0, (nav_r.end.x + 10.0) if nav_r.has_area() else 28.0)
			var cr := minf(width - 28.0, (plot_r.position.x - 10.0) if plot_r.has_area() else (width - 28.0))
			if rd.has_area():
				cr = minf(cr, rd.position.x - 10.0)
			var c_avail := cr - cl
			if c_avail >= 160.0:
				var act_sz := _fit_size(_mono, action, 11, c_avail - 20.0, 9)
				var act_m := _measure(_mono, action, act_sz)
				var act_w := ceilf(minf(c_avail, float(act_m.width) + 20.0))
				var act_h := ceilf(maxf(24.0, float(act_m.height) + 8.0))
				var act_x := clampf(width * 0.5 - act_w * 0.5, cl, maxf(cl, cr - act_w))
				var act_rect := Rect2(act_x, maxf(96.0, dock_bottom + 6.0), act_w, act_h)
				_round_panel(act_rect, PANEL, 8)
				_draw_exact(_mono, action, Vector2(act_rect.position.x + 10.0, _baseline_in_rect(act_rect, act_m)), act_sz, AMBER, act_rect.size.x - 20.0)
				hud_rects["action_line"] = act_rect

	var top_banner_y := maxf(97.0, dock_bottom + 7.0)
	if holo_open or comp_rect.has_area():
		pass
	elif _snapshot.get("finished", false):
		var outcome := str(_snapshot.get("outcome", "APPROACH COMPLETE"))
		var banner := "APPROACH COMPLETE" if outcome == "COMPLETE" or outcome == "IN_PROGRESS" else ReadoutLabels.outcome_label(outcome)
		if not shk.is_empty():
			var statuses: Dictionary = shk.get("statuses", {})
			var passed := statuses.values().count("CERTIFIED")
			banner = "Shakedown · %d of %d passed" % [passed, shk.get("gate_count", 12)]
		var ban_sz := _fit_size(_mono, banner, 15 + _vp_boost(width), width - 96.0, 11)
		var ban_m := _measure(_mono, banner, ban_sz)
		var banner_width := ceilf(maxf(244.0, float(ban_m.width) + 36.0))
		var banner_h := ceilf(maxf(34.0, float(ban_m.height) + 12.0))
		var finish_x := (width - banner_width) * 0.5
		var finish_rect := Rect2(finish_x, top_banner_y, banner_width, banner_h)
		var is_fail := outcome in ["DEFEAT", "FAILED", "FAILED_DEADLINE", "VICTORY_BETA"]
		_round_panel(finish_rect, WARNING if is_fail else TEAL, 12)
		_draw_exact(_mono, banner, Vector2(finish_x + (banner_width - float(ban_m.width)) * 0.5, _baseline_in_rect(finish_rect, ban_m)), ban_sz, Color("1a0a0c") if is_fail else Color("102635"), banner_width - 24.0)
		hud_rects["finish_banner"] = finish_rect
		hud_rects["critical_prompt"] = finish_rect
		var debrief: Variant = _snapshot.get("debrief")
		if debrief is Dictionary:
			var dtext := "Fuel %.1f kg · Drive %.0f K · %.1f s" % [
				float(debrief.get("main_fuel_remaining_kg", 0.0)),
				float(debrief.get("drive_temp_k", 300.0)),
				float(debrief.get("sim_time_s", float(debrief.get("finish_tick", 0)) / 60.0)),
			]
			var d_sz := _fit_size(_mono, dtext, 11 + (_vp_boost(width) / 2), width - 96.0, 9)
			var d_m := _measure(_mono, dtext, d_sz)
			var d_w := ceilf(float(d_m.width) + 20.0)
			var d_h := ceilf(maxf(20.0, float(d_m.height) + 6.0))
			var d_rect := Rect2((width - d_w) * 0.5, finish_rect.end.y + 4.0, d_w, d_h)
			_round_panel(d_rect, PANEL, 6)
			_draw_exact(_mono, dtext, Vector2(d_rect.position.x + 10.0, _baseline_in_rect(d_rect, d_m)), d_sz, TEAL, d_w - 20.0)
			hud_rects["debrief_pill"] = d_rect
	elif not shk.is_empty() and _snapshot.get("hud_bus_online", true) and str(shk.get("mode", "CADET")).to_upper() != "VETERAN":
		if not _local.get("lesson_panel_open", false):
			_draw_shakedown_strip(width, shk)
	elif _snapshot.get("assist_mode", "MANUAL") != "MANUAL" and not (_snapshot.get("fixture") == "tutorial_01" and onboarding_tips):
		var nav_r: Rect2 = _local.get("helm_nav_rect", Rect2())
		var plot_r: Rect2 = _local.get("helm_plot_rect", Rect2())
		var left_lim := maxf(28.0, (nav_r.end.x + 10.0) if nav_r.has_area() else 28.0)
		var right_lim := minf(width - 28.0, (plot_r.position.x - 10.0) if plot_r.has_area() else (width - 28.0))
		if rd.has_area():
			right_lim = minf(right_lim, rd.position.x - 10.0)
		var avail_w := right_lim - left_lim
		if avail_w >= 170.0:
			var raw_mode := str(_snapshot.get("assist_mode", "")).to_upper()
			var raw_phase := str(_snapshot.get("assist_phase", "")).to_upper()
			var mode_s := ReadoutLabels.text(raw_mode)
			var phase_s := ReadoutLabels.text(raw_phase)
			var raw_tgt: Variant = _snapshot.get("target_id", "")
			var disp_tgt := str(_snapshot.get("target_display_name", ""))
			var tgt_s := disp_tgt if not disp_tgt.is_empty() else (ReadoutLabels.pretty_id(raw_tgt) if bool(_snapshot.get("persistent_mode", false)) else ReadoutLabels.contact_name(raw_tgt))
			var eta: Variant = _snapshot.get("eta_s")
			var eta_s := " · ETA %.0fs" % float(eta) if eta != null else ""
			var is_hard_flip := raw_mode == "HARD_FLIP_BURN"
			var cd_rem := float(_snapshot.get("hard_flip_countdown_s", 0.0))
			var assist_label := ""
			if is_hard_flip and raw_phase == "BRACE":
				assist_label = "ASSIST · %s (BRACE %.1fs · SHIFT+B MARK)" % [mode_s, cd_rem] if avail_w >= 340.0 else "ASSIST · BRACE %.1fs [SHF+B]" % cd_rem
			elif is_hard_flip or tgt_s.is_empty():
				assist_label = "ASSIST · %s (%s)%s" % [mode_s, phase_s, eta_s] if avail_w >= 300.0 else "ASSIST · %s (%s)" % [mode_s, phase_s]
			else:
				assist_label = "ASSIST · %s (%s) -> %s%s" % [mode_s, phase_s, tgt_s, eta_s]
				if avail_w < 300.0:
					assist_label = "ASSIST · %s -> %s" % [mode_s, tgt_s]
				elif avail_w < 420.0:
					assist_label = "ASSIST · %s -> %s%s" % [mode_s, tgt_s, eta_s]
			var as_sz := _fit_size(_mono, assist_label, 13 + _vp_boost(width), avail_w - 28.0, 9)
			var as_m := _measure(_mono, assist_label, as_sz)
			var as_w := ceilf(minf(avail_w, float(as_m.width) + 28.0))
			var as_h := ceilf(maxf(28.0, float(as_m.height) + 9.0))
			var ax := clampf(width * 0.5 - as_w * 0.5, left_lim, maxf(left_lim, right_lim - as_w))
			var as_rect := Rect2(ax, top_banner_y, as_w, as_h)
			_round_panel(as_rect, PANEL, 10)
			var banner_accent := AMBER if (is_hard_flip and raw_phase in ["BRACE", "HARD_FLIP", "HARD_BURN"]) else TEAL
			var te_c := _remap_color(banner_accent)
			draw_rect(as_rect, Color(te_c.r, te_c.g, te_c.b, 0.78), false, 1.5 if is_hard_flip else 1.4)
			_draw_exact(_mono, assist_label, Vector2(ax + 14.0, _baseline_in_rect(as_rect, as_m)), as_sz, banner_accent, as_w - 28.0)
			hud_rects["assist_banner"] = as_rect
			hud_rects["assist_banner_text"] = Rect2(ax + 14.0, as_rect.position.y + (as_rect.size.y - float(as_m.height)) * 0.5, float(as_m.width), float(as_m.height))
			hud_rects["critical_prompt"] = as_rect
	elif _snapshot.get("fixture") == "tutorial_01" and _snapshot.get("hud_bus_online", true) and onboarding_tips:
		_draw_tutorial_callout(width)
	if show_compass:
		_draw_compass_tape(width)


func _draw_compass_tape(width: float) -> void:
	if _snapshot.is_empty():
		return
	var cx := minf(width * 0.42, 468.0) if width >= 1100.0 else (width * 0.5)
	var tape_w := 228.0
	var rect := Rect2(cx - tape_w * 0.5, 22.0, tape_w, 42.0)
	_round_panel(rect, PANEL, 8)
	hud_rects["compass_tape"] = rect
	var hdg := float(_snapshot.get("heading_deg", 0.0))
	var pit := float(_snapshot.get("pitch_deg", 0.0))
	if not _pose.is_empty() and _pose.get("orientation") is Quaternion and not _snapshot.has("heading_deg"):
		var q_arr: Array = _snapshot.get("q", [1.0, 0.0, 0.0, 0.0])
		if q_arr.size() == 4:
			var ori: Quaternion = _pose.orientation
			var fw := ori * Vector3.FORWARD
			hdg = fposmod(rad_to_deg(atan2(fw.x, -fw.z)), 360.0)
	var px_per_deg := tape_w / 100.0
	var center_tick := snappedf(hdg, 15.0)
	var hdg_txt := "HDG %03d P%+02d" % [int(round(hdg)) % 360, int(round(pit))]
	var hdg_sz := _fit_size(_mono, hdg_txt, 10, tape_w - 20.0, 9)
	var hdg_m := _measure(_mono, hdg_txt, hdg_sz)
	while hdg_sz > 9 and float(hdg_m.height) + 4.0 > 20.0:
		hdg_sz -= 1
		hdg_m = _measure(_mono, hdg_txt, hdg_sz)
	var pill_w := ceilf(maxf(96.0, float(hdg_m.width) + 14.0))
	var pill_h := ceilf(maxf(17.0, float(hdg_m.height) + 3.0))
	var pill_rect := Rect2(cx - pill_w * 0.5, minf(46.0, rect.end.y - pill_h), pill_w, pill_h)
	var tick_sz := mini(_scaled_size(9), 11)
	var tick_m := _measure(_mono, "000", tick_sz)
	var tick_y := minf(44.0, pill_rect.position.y - 2.0)
	for k in range(-3, 4):
		var deg_val := fposmod(center_tick + float(k) * 15.0, 360.0)
		var diff := fmod(deg_val - hdg + 540.0, 360.0) - 180.0
		var x := cx + diff * px_per_deg
		if x >= rect.position.x + 10.0 and x <= rect.end.x - 10.0:
			draw_line(Vector2(x, 26.0), Vector2(x, 32.0), MUTED, 1.0)
			if int(round(deg_val)) % 30 == 0:
				var d_s := "%03d" % [int(round(deg_val)) % 360]
				_draw_exact(_mono, d_s, Vector2(x - float(tick_m.width) * 0.5, tick_y), tick_sz, MUTED)
	# Commanded heading bug on compass tape
	var cmd: Variant = _snapshot.get("commanded_heading")
	if cmd is Dictionary:
		var ch := float(cmd.get("heading_deg", 0.0))
		var cdiff := fmod(ch - hdg + 540.0, 360.0) - 180.0
		var cx_cmd := clampf(cx + cdiff * px_per_deg, rect.position.x + 6.0, rect.end.x - 6.0)
		_line([Vector2(cx_cmd - 4.0, 24.0), Vector2(cx_cmd + 4.0, 24.0), Vector2(cx_cmd, 31.0), Vector2(cx_cmd - 4.0, 24.0)], Color("62f5a8"), 1.6)
	# Beacon heading bug on compass tape
	var bp: Variant = _snapshot.get("beacon_position_m")
	var sp: Variant = _snapshot.get("position_m")
	if bp is Array and sp is Array and bp.size() == 3 and sp.size() == 3:
		var dx := float(bp[0]) - float(sp[0])
		var dy := float(bp[1]) - float(sp[1])
		if dx * dx + dy * dy > 1.0:
			var b_hdg := fposmod(rad_to_deg(atan2(-dy, dx)), 360.0)
			var bdiff := fmod(b_hdg - hdg + 540.0, 360.0) - 180.0
			var bx_bug := clampf(cx + bdiff * px_per_deg, rect.position.x + 6.0, rect.end.x - 6.0)
			draw_circle(Vector2(bx_bug, 28.0), 3.0, AMBER)
	# Passive IR BEARING_ONLY contact triangles on compass tape
	var tracks: Dictionary = _snapshot.get("tracks", {})
	for tid in tracks:
		var tr: Dictionary = tracks[tid]
		if bool(tr.get("bearing_only", false)) and tr.get("bearing_unit") is Array and (tr.bearing_unit as Array).size() == 3:
			var bu: Array = tr.bearing_unit
			var b_hdg := fposmod(rad_to_deg(atan2(-float(bu[1]), float(bu[0]))), 360.0)
			var brg_diff := fmod(b_hdg - hdg + 540.0, 360.0) - 180.0
			var brg_x := clampf(cx + brg_diff * px_per_deg, rect.position.x + 6.0, rect.end.x - 6.0)
			var bcol := WARNING if (tr.get("hostile", false) or str(tr.get("emission_band", "")) == "TORCH") else AMBER
			_line([Vector2(brg_x, 32.0), Vector2(brg_x - 3.5, 38.0), Vector2(brg_x + 3.5, 38.0), Vector2(brg_x, 32.0)], bcol, 1.4)
	# Fixed center heading readout pill
	_round_panel(pill_rect, Color(0.05, 0.08, 0.14, 0.96), 4)
	_draw_exact(_mono, hdg_txt, Vector2(pill_rect.position.x + (pill_rect.size.x - float(hdg_m.width)) * 0.5, _baseline_in_rect(pill_rect, hdg_m)), hdg_sz, TEAL)
	hud_rects["compass_heading_pill"] = pill_rect


func _cockpit_frame(view: Vector2, dashboard_y: float) -> void:
	# MCRN CIC tactical sensor-wall framing (open center & flanking console sightlines)
	if view.x < 200.0 or view.y < 140.0:
		return
	var edge := Color("0d1321")
	var top_in := minf(90.0, view.x * 0.25)
	_fill_poly([Vector2.ZERO, Vector2(view.x, 0), Vector2(view.x, 86), Vector2(view.x - top_in, 50),
		Vector2(top_in, 50), Vector2(0, 86)], edge)
	var frame_bot_y := clampf(dashboard_y + 12.0, 92.0, view.y - 2.0)
	var frame_top_y := clampf(dashboard_y - 14.0, 68.0, frame_bot_y - 4.0)
	var bot_in := minf(40.0, view.x * 0.25)
	_fill_poly([Vector2(0, frame_bot_y), Vector2(bot_in, frame_top_y), Vector2(view.x - bot_in, frame_top_y),
		Vector2(view.x, frame_bot_y), Vector2(view.x, view.y), Vector2(0, view.y)], edge)
	_line([Vector2(18, 86), Vector2(top_in, 50), Vector2(view.x - top_in, 50), Vector2(view.x - 18, 86)], APERTURE, 1.5)
	_line([Vector2(18, frame_top_y + 4.0), Vector2(view.x - 18, frame_top_y + 4.0)], APERTURE, 1.5)
	draw_line(Vector2(235, 16), Vector2(view.x - 316, 16), Color("272f45"), 1.0)
	draw_line(Vector2(235, 16), Vector2(290, 16), LAVENDER, 2.0)


func _sight(view: Vector2, dashboard_y: float) -> void:
	var nose := view * 0.5
	var tier := _sight_tier()
	var training := _training()
	var shk := _shakedown_dict()
	var rd: Rect2 = _local.get("right_drawer_rect", Rect2())
	var sight_blocked := rd.has_area() and rd.position.x < nose.x + 115.0
	if tier < 1:
		if not sight_blocked:
			draw_arc(nose, 8.0, 0.0, TAU, 24, Color(0.55, 0.65, 0.78, 0.25), 1.0, true)
			draw_circle(nose, 2.0, Color(0.85, 0.88, 0.94, 0.55), true, -1, true)
		return
	var ship_pos := _to_vec3(_snapshot.get("position_m", [0.0, 0.0, 0.0]))
	var ship_vel := _to_vec3(_snapshot.get("velocity_mps", [0.0, 0.0, 0.0]))
	var gravs: Array = _snapshot.get("gravity_sources", [])
	var tracks: Dictionary = _snapshot.get("tracks", {})
	if sight_blocked:
		if declutter_mode != "MINIMAL" and tier >= 4:
			var details_b := _contact_detail_rect(view)
			if details_b.has_area():
				_draw_target_cpa(details_b, ship_pos, ship_vel, tracks)
			_draw_alert_and_subs_hud(view, ship_pos, ship_vel, gravs)
		return
	var soft := Color(0.72, 0.77, 0.84, 0.58)
	draw_arc(nose, 22.0, 0.0, TAU, 48, soft, 1.0, true)
	draw_line(nose - Vector2(47, 0), nose - Vector2(28, 0), soft, 1.4, true)
	draw_line(nose + Vector2(28, 0), nose + Vector2(47, 0), soft, 1.4, true)
	draw_line(nose + Vector2(0, 28), nose + Vector2(0, 36), soft, 1.4, true)
	draw_circle(nose, 2.0, INK, true, -1, true)
	if declutter_mode != "MINIMAL":
		_draw_flight_ladder_and_arcs(nose, tier >= 3)
	_label("NOSE", nose + Vector2(-18, 53), 11, MUTED, true)
	var wpn_r := Rect2()
	var fc_raw: Variant = _snapshot.get("fire_control")
	var fc_dict: Dictionary = fc_raw if fc_raw is Dictionary else {}
	var fc_tid := str(fc_dict.get("target_id", ""))
	var fc_state := str(fc_dict.get("state", "IDLE")).to_upper()
	var fc_prog := clampf(float(fc_dict.get("progress", 0.0)), 0.0, 1.0)
	var has_wpns := int(_snapshot.get("railgun_ammo_cap", _snapshot.get("railgun_ammo", 0))) > 0 \
		or int(_snapshot.get("torpedo_ammo_cap", _snapshot.get("torpedo_ammo", 0))) > 0 \
		or int(_snapshot.get("ordnance_ammo_cap", _snapshot.get("ordnance_ammo", 0))) > 0 \
		or int(_snapshot.get("pd_ammo", 0)) > 0
	if tier >= 5 and declutter_mode != "MINIMAL" and _snapshot.get("v", 1) >= 2 and _snapshot.has("railgun_ammo") and has_wpns:
		var ammo := int(_snapshot.get("railgun_ammo", 0))
		var trp_ammo := int(_snapshot.get("torpedo_ammo", 0))
		var ord_fam := str(_snapshot.get("ordnance_family", ""))
		var ord_ammo := int(_snapshot.get("ordnance_ammo", 0))
		var pd_ammo := int(_snapshot.get("pd_ammo", 0))
		var pdc_m := str(_snapshot.get("pdc_mode", "INTERCEPT")).to_upper()
		var cm_n := int(_snapshot.get("cm_ammo", 0))
		var salvo_n := clampi(int(_local.get("salvo_count", 2)), 1, 4)
		var flash_slot := str(_local.get("hotkey_flash_slot", ""))
		var threats_now: Array = _snapshot.get("threats", []) if _snapshot.get("threats") is Array else []

		var aligned := false
		var bore_err := 0.0
		var bore_prec := bool(_snapshot.get("boresight_precision", false))
		var has_bore := _snapshot.get("boresight_target_id") != null
		if has_bore:
			aligned = bool(_snapshot.get("boresight_aligned", false))
			bore_err = float(_snapshot.get("boresight_err_deg", 0.0))
			var ring_col := _remap_color(EMERALD if bore_prec else (TEAL if aligned else AMBER))
			draw_arc(nose, 10.0, 0.0, TAU, 24, ring_col, 1.8 if bore_prec else 1.4, true)
			if aligned:
				var tick_r0 := 13.0 if bore_prec else 15.0
				var tick_r1 := 20.0 if bore_prec else 21.0
				for ang_d in [0.0, 90.0, 180.0, 270.0]:
					var rv := Vector2.from_angle(deg_to_rad(ang_d))
					draw_line(nose + rv * tick_r0, nose + rv * tick_r1, ring_col, 1.8 if bore_prec else 1.3, true)

		# Sprint 88: Multi-crew / CIC Spinal Railgun Alignment Request Cue on Helm HUD
		var rar_v: Variant = _snapshot.get("rail_align_request")
		if rar_v is Dictionary:
			var rar: Dictionary = rar_v
			var rar_tgt := ReadoutLabels.contact_name(str(rar.get("target_id", "")))
			var rar_sub_v: Variant = rar.get("subsystem")
			var rar_sub := (" (%s)" % str(rar_sub_v).replace("_", " ").to_upper()) if (rar_sub_v != null and not str(rar_sub_v).is_empty()) else ""
			var rar_mode := str(rar.get("mode", "HELM_CUE"))
			var rar_txt := ""
			var rar_col := AMBER
			if has_bore and aligned:
				rar_txt = "CIC RAIL ALIGNED · %.1f° — READY (%s%s)" % [bore_err, rar_tgt, rar_sub]
				rar_col = EMERALD
			elif rar_mode == "AUTO_SLEW":
				rar_txt = "AUTO-ALIGNING RAIL -> %s%s · %.1f°" % [rar_tgt, rar_sub, bore_err]
				rar_col = TEAL
			else:
				rar_txt = "CIC RAIL REQUEST · ALIGN %s%s · %.1f°" % [rar_tgt, rar_sub, bore_err]
				rar_col = AMBER
			var rsz := clampi(roundi(13.0 * clampf(ui_font_scale, 0.9, 1.35)), 12, 18)
			var rw := _mono.get_string_size(rar_txt, HORIZONTAL_ALIGNMENT_LEFT, -1, rsz).x + 22.0
			var rh := float(rsz) + 12.0
			var rrect := Rect2(clampf(nose.x - rw * 0.5, 16.0, maxf(16.0, size.x - rw - 16.0)), maxf(86.0, nose.y - 68.0), rw, rh)
			var rc := _remap_color(rar_col)
			draw_rect(rrect, Color(0.03, 0.05, 0.08, 0.92), true)
			draw_rect(rrect, rc, false, 1.8)
			var rby := rrect.position.y + (rh - _mono.get_height(rsz)) * 0.5 + _mono.get_ascent(rsz)
			draw_string(_mono, Vector2(rrect.position.x + 11.0, rby), rar_txt, HORIZONTAL_ALIGNMENT_LEFT, -1, rsz, rc)

		var rail_lbl := "[LMB] BORE %.1f° (%d)" % [bore_err, ammo] if (has_bore and aligned) else ("[LMB] AIM %.1f° (%d)" % [bore_err, ammo] if has_bore else "[LMB] RAIL %d" % ammo)
		var rail_col := EMERALD if (has_bore and aligned) else (AMBER if has_bore else (TEAL if ammo > 0 else WARNING))

		var lock_lbl := "[2] LOCK"
		var lock_col := MUTED
		if fc_state == "LOCKED":
			lock_lbl = "[2] SOLID"
			lock_col = EMERALD
		elif fc_state == "ACQUIRING":
			lock_lbl = "[2] ACQ %d%%" % int(round(fc_prog * 100.0))
			lock_col = AMBER
		elif fc_state == "BROKEN":
			lock_lbl = "[2] BRK"
			lock_col = ALERT_RED

		var salvo_tag := "MSL" if ord_fam == "missile" else ("RKT" if ord_fam == "rocket" else "TRP")
		var salvo_stock := ord_ammo if ord_fam in ["missile", "rocket"] else trp_ammo
		var salvo_lbl := "[3/4] %s×%d (%d)" % [salvo_tag, salvo_n, salvo_stock]
		var salvo_col := EMERALD if (fc_state == "LOCKED" and salvo_stock > 0) else (AMBER if salvo_stock > 0 else MUTED)

		var pdc_lbl := "[5] PDC %d" % pd_ammo if pd_ammo > 0 else "[5] PDC %s" % pdc_m.left(4)
		var pdc_col := ALERT_RED if not threats_now.is_empty() else (TEAL if pd_ammo > 0 else MUTED)

		var cm_lbl := "[6] CM %d" % cm_n
		var cm_col := AMBER if (not threats_now.is_empty() and cm_n > 0) else (INK if cm_n > 0 else MUTED)

		var sub_v: Variant = _snapshot.get("target_subsystem", null)
		var sub_raw := str(sub_v).to_lower() if sub_v != null else ""
		var sub_short := "AUTO"
		match sub_raw:
			"drive_a": sub_short = "DRV A"
			"drive_b": sub_short = "DRV B"
			"reactor": sub_short = "REACT"
			"pd_turret": sub_short = "PDC"
			"sensors": sub_short = "SENS"
			"radiators": sub_short = "RAD"
			"rcs_quad": sub_short = "RCS"
		var aim_lbl := "[7] %s" % sub_short
		var aim_col := AMBER if sub_short != "AUTO" else MUTED

		var cells := [
			{"id": "rail", "text": rail_lbl, "col": rail_col},
			{"id": "lock", "text": lock_lbl, "col": lock_col},
			{"id": "salvo", "text": salvo_lbl, "col": salvo_col},
			{"id": "pdc", "text": pdc_lbl, "col": pdc_col},
			{"id": "cm", "text": cm_lbl, "col": cm_col},
			{"id": "aim", "text": aim_lbl, "col": aim_col},
		]
		var nav_r: Rect2 = _local.get("helm_nav_rect", Rect2())
		var plot_r: Rect2 = _local.get("helm_plot_rect", Rect2())
		var rd_r: Rect2 = _local.get("right_drawer_rect", Rect2())
		var left_lim := maxf(24.0, (nav_r.end.x + 8.0) if nav_r.has_area() else 24.0)
		var right_lim := minf(view.x - 24.0, (plot_r.position.x - 8.0) if plot_r.has_area() else (view.x - 24.0))
		if rd_r.has_area():
			right_lim = minf(right_lim, rd_r.position.x - 8.0)
		var max_bar_w := clampf(right_lim - left_lim, 360.0, 760.0)
		var gap := 4.0
		var cell_pad := 10.0
		var base_sz := 10 + (_vp_boost(view.x) / 2)
		var font_sz := _scaled_size(base_sz)
		var cell_widths: Array[float] = []
		var total_w := 0.0
		var max_h := 22.0
		while font_sz >= 8:
			cell_widths.clear()
			total_w = 0.0
			max_h = 22.0
			for ci in range(cells.size()):
				var cm_m := _measure(_mono, str(cells[ci].text), font_sz)
				var cw := ceilf(float(cm_m.width) + cell_pad)
				cell_widths.push_back(cw)
				total_w += cw + (gap if ci > 0 else 0.0)
				max_h = maxf(max_h, ceilf(float(cm_m.height) + 7.0))
			if total_w <= max_bar_w or font_sz <= 8:
				break
			font_sz -= 1
		var bar_w := minf(max_bar_w, total_w)
		var bar_cx := clampf(nose.x, left_lim + bar_w * 0.5, right_lim - bar_w * 0.5)
		var bar_x := bar_cx - bar_w * 0.5
		var bar_y := minf(dashboard_y - max_h - 14.0, nose.y + 114.0)
		wpn_r = Rect2(bar_x, bar_y, bar_w, max_h)
		var cur_x := bar_x
		var scale_x := (bar_w / total_w) if total_w > bar_w and total_w > 1.0 else 1.0
		for ci in range(cells.size()):
			var cdef: Dictionary = cells[ci]
			var cw := floorf(cell_widths[ci] * scale_x)
			var crect := Rect2(cur_x, bar_y, cw, max_h)
			var is_flash := (not flash_slot.is_empty() and str(cdef.id) == flash_slot)
			var ccol: Color = _remap_color(cdef.col)
			var bg_col := Color(ccol.r * 0.22, ccol.g * 0.22, ccol.b * 0.22, 0.96) if is_flash else Color(0.032, 0.052, 0.092, 0.93)
			_round_panel(crect, bg_col, 4)
			var brd := ccol if is_flash else Color(ccol.r, ccol.g, ccol.b, 0.55)
			draw_rect(crect, brd, false, 1.6 if is_flash else 1.0)
			var cm_m := _measure(_mono, str(cdef.text), font_sz)
			var tx := crect.position.x + maxf(4.0, (crect.size.x - float(cm_m.width)) * 0.5)
			_draw_exact(_mono, str(cdef.text), Vector2(tx, _baseline_in_rect(crect, cm_m)), font_sz, Color("ffffff") if is_flash else cdef.col, crect.size.x - 6.0)
			cur_x += cw + gap * scale_x
		hud_rects["weapon_status_pill"] = wpn_r
		hud_rects["weapons_hotbar"] = wpn_r
	var threats_v: Variant = _snapshot.get("threats")
	if tier >= 4 and threats_v is Array and not (threats_v as Array).is_empty() and (threats_v as Array)[0] is Dictionary:
		var th_arr: Array = threats_v
		var th0: Dictionary = th_arr[0]
		var th_tti := float(th0.get("tti_s", 0.0)) if th0.get("tti_s") != null else -1.0
		var th_brg := int(round(float(th0.get("bearing_deg", 0.0)))) % 360
		var th_pdc := str(th0.get("pdc_state", "TRACKING")).to_upper()
		var th_prob := int(round(float(th0.get("pdc_prob", 0.0)) * 100.0))
		var action_cue := "PDC TRACKING %d%%" % th_prob
		match th_pdc:
			"BLIND_ARC":
				action_cue = "ROLL SHIP — PDC BLIND ARC"
			"ROE_STANDBY":
				action_cue = "AUTHORIZE PDC [DEF PD]"
			"PDC_HOLD":
				action_cue = "PDC HOLD — SWITCH INTERCEPT"
			"SILENT_HOLD":
				action_cue = "SILENT COAST — PDC INHIBITED"
			"DRY":
				action_cue = "PDC DRY — DEPLOY CM!"
			"LOW_CAP":
				action_cue = "PDC CAP LOW — DEPLOY CM!"
			"OFFLINE":
				action_cue = "PDC OFFLINE — EVADE / CM!"
			"ENGAGING":
				action_cue = "PDC ENGAGING %d%%" % th_prob
		var tti_part := "TTI %.1fs" % th_tti if th_tti >= 0.0 else "%.0fm" % float(th0.get("range_m", 0.0))
		var th_txt := "INCOMING ×%d · %s · BRG %03d° · %s" % [th_arr.size(), tti_part, th_brg, action_cue]
		var strip_max_w := clampf(view.x - 580.0, 320.0, 560.0)
		var th_sz := _fit_size(_mono, th_txt, 10 + (_vp_boost(view.x) / 2), strip_max_w - 22.0, 9)
		var th_m := _measure(_mono, th_txt, th_sz)
		var sw := ceilf(minf(strip_max_w, float(th_m.width) + 22.0))
		var sh := ceilf(maxf(22.0, float(th_m.height) + 7.0))
		var sy := (wpn_r.position.y - sh - 6.0) if wpn_r.has_area() else minf(dashboard_y - 64.0, nose.y + 84.0)
		sy = maxf(nose.y + 56.0, sy)
		var t_rect := Rect2(nose.x - sw * 0.5, sy, sw, sh)
		var pulse := 0.55 + 0.45 * sin(float(Time.get_ticks_msec()) * 0.014)
		_round_panel(t_rect, Color(0.24, 0.035, 0.055, 0.94), 6)
		var brd_c := _remap_color(ALERT_RED)
		draw_rect(t_rect, Color(brd_c.r, brd_c.g, brd_c.b, 0.65 + 0.35 * pulse), false, 1.5)
		_draw_exact(_mono, th_txt, Vector2(t_rect.position.x + 11.0, _baseline_in_rect(t_rect, th_m)), th_sz, ALERT_RED if th_pdc in ["BLIND_ARC", "ROE_STANDBY", "DRY", "OFFLINE"] else Color("ffb275"), sw - 22.0)
		hud_rects["threat_tti_strip"] = t_rect
	if _pose.is_empty() or tier < 2:
		return
	var pad_l := 258.0 if declutter_mode != "MINIMAL" and view.x >= 1100.0 else 48.0
	var pad_r := 326.0 if declutter_mode != "MINIMAL" and view.x >= 1100.0 else 48.0
	var marker_top := 128.0 if shk.is_empty() else 204.0
	var marker_bounds := Rect2(pad_l, marker_top, maxf(240.0, view.x - pad_l - pad_r), maxf(180.0, dashboard_y - marker_top - 22.0))
	_marker_safe_bounds = marker_bounds
	var pose_pos: Vector3 = _pose.get("position", Vector3.ZERO)
	var beacon: Vector3 = _pose.get("beacon", pose_pos) - pose_pos
	if tier >= 3 and not beacon.is_zero_approx():
		var target := _project_point(beacon, marker_bounds, nose)
		var destination := ReadoutLabels.text(_snapshot.get("beacon_id")) if not shk.is_empty() else "BEACON"
		_marker(target, AMBER, destination, false)
	var vel_vec: Vector3 = _pose.get("relative_velocity", _pose.get("velocity", Vector3.ZERO))
	var pu_vframe := str(_snapshot.get("velocity_frame", ""))
	var vel_label := "Travel" if training else "REL VEL"
	var retro_label := "Brake" if training else "RETRO FLIP"
	if not training and orbit_frame == "TARGET_REL" and not pu_vframe.is_empty():
		match pu_vframe:
			"ROTATING_BERTH":
				vel_label = "BERTH VEL"
				retro_label = "BERTH RET"
			"STATION_ORBIT":
				vel_label = "STN VEL"
				retro_label = "STN RET"
			"TARGET_SHIP":
				vel_label = "TGT VEL"
				retro_label = "TGT RET"
			"BODY_ORBIT":
				vel_label = "ORB PRO"
				retro_label = "ORB RET"
	if orbit_frame == "SECTOR_INERTIAL":
		vel_vec = _sim_to_godot_vec(ship_vel)
		vel_label = "SEC VEL"
		retro_label = "SEC RETRO"
	elif orbit_frame == "BODY_ORBIT":
		var dom := _dominant_gravity_source(ship_pos, gravs)
		if not dom.is_empty():
			var gp := _to_vec3(dom.get("position_m", [0.0, 0.0, 0.0]))
			var b_dir := _sim_to_godot_vec(gp - ship_pos)
			if not b_dir.is_zero_approx():
				_marker(_project(b_dir, marker_bounds, nose), LAVENDER, str(dom.get("id", "BODY")).to_upper(), false)
		vel_vec = _sim_to_godot_vec(ship_vel)
		vel_label = "ORB PRO"
		retro_label = "ORB RET"
	var vel_speed := vel_vec.length()
	if vel_speed >= 0.25:
		var ng_v: Variant = _snapshot.get("nav_guidance")
		var ng: Dictionary = ng_v if ng_v is Dictionary else {}
		var nose_g: Vector3 = (_pose.get("orientation", Quaternion.IDENTITY) as Quaternion) * Vector3(0.0, 0.0, -1.0)
		var v_dir_g := vel_vec / vel_speed
		var live_pro_err := rad_to_deg(nose_g.normalized().angle_to(v_dir_g))
		var live_ret_err := 180.0 - live_pro_err
		var pro_err := float(ng.get("prograde_err_deg", live_pro_err)) if orbit_frame == "TARGET_REL" else live_pro_err
		var ret_err := float(ng.get("retro_err_deg", live_ret_err)) if orbit_frame == "TARGET_REL" else live_ret_err
		var ret_locked := bool(ng.get("retro_locked", live_ret_err <= 8.0)) if orbit_frame == "TARGET_REL" else (live_ret_err <= 8.0)
		var velocity := _project(vel_vec, marker_bounds, nose)
		var pro_cap := "%s %.0f°" % [vel_label, pro_err] if velocity.behind else vel_label
		_marker(velocity, TEAL, pro_cap, true, "prograde")
		if tier >= 3:
			var retro := _project(-vel_vec, marker_bounds, nose)
			var ret_cap := "Ready to brake %.1f°" % ret_err if (ret_locked and not retro.behind and not retro.edge) else retro_label
			_marker(retro, WARNING, ret_cap, true, "retrograde", ret_locked)
	if _snapshot.get("berth_id") != null and _snapshot.get("range_m", 9999.0) <= 150.0 and (shk.is_empty() or shk.get("gate_id") == "M0.11"):
		var dm: Dictionary = _snapshot.get("dock_metrics", {})
		var ok: bool = dm.get("corridor_ok", false) and _local.get("online", false) and not _local.get("stale", true)
		var box_color := TEAL if ok else AMBER
		draw_rect(Rect2(nose - Vector2(36, 36), Vector2(72, 72)), box_color, false, 1.5)
		var lat := clampf(float(dm.get("lateral_m", 0.0)) * 8.0, -30.0, 30.0)
		draw_circle(nose + Vector2(lat, 0.0), 4.0, box_color)
		if shk.is_empty():
			_label("CORRIDOR OK · L TO LATCH" if ok else "ALIGN DOCK COLLAR", nose + Vector2(-78, -46), 11, box_color, true)
	var bore_id := str(_snapshot.get("boresight_target_id", "")) if _snapshot.get("boresight_target_id") != null else ""
	var beacon_id := str(_snapshot.get("beacon_id", ""))
	var lost_x := 258.0 if view.x >= 1100.0 else 140.0
	var lost_y := 284.0 if not shk.is_empty() else 196.0
	if tier >= 4:
		for tid in tracks:
			var tr: Dictionary = tracks[tid]
			var kind := str(tr.get("kind", ""))
			if not shk.is_empty() and str(tid) == beacon_id:
				continue # The lesson destination already has a labelled marker.
			var contact := ReadoutLabels.text(tid) if training else (str(tr.get("name", "")) if (bool(_snapshot.get("persistent_mode", false)) and not str(tr.get("name", "")).is_empty()) else ReadoutLabels.contact_name(tid))
			if kind in ["ship", "hostile", "salvage", "berth"]:
				if bool(tr.get("bearing_only", false)) and tr.get("bearing_unit") is Array and (tr.bearing_unit as Array).size() == 3:
					if (kind in ["ship", "hostile", "salvage"]) and lost_y <= 290.0:
						var bu: Array = tr.bearing_unit
						var brg_deg := int(round(fposmod(rad_to_deg(atan2(-float(bu[1]), float(bu[0]))), 360.0))) % 360
						var bcol := WARNING if (tr.get("hostile", false) or str(tr.get("emission_band", "")) == "TORCH") else AMBER
						var bearing := "%s · bearing %03d°" % [contact, brg_deg] if training else "%s BRG %03d° (%s)" % [contact, brg_deg, str(tr.get("emission_band", "IR"))]
						_label(bearing, Vector2(lost_x, lost_y), 11, bcol, true)
						lost_y += 15.0
				elif tr.get("lost", false):
					var is_occ := bool(tr.get("occluded", false))
					if (kind in ["ship", "hostile"] or is_occ) and lost_y <= 290.0:
						var lost := ("out of sight" if is_occ else "signal lost") if training else ("LOS OCCLUDED" if is_occ else "TRACK LOST")
						_label("%s %s" % [contact, lost], Vector2(lost_x, lost_y), 11, AMBER if is_occ else WARNING, true)
						lost_y += 15.0
				else:
					if kind == "berth" and str(tid) == beacon_id and str(tid) != selected_target_id:
						continue
					if not (tr.get("position_m") is Array):
						continue
					var p_raw: Array = tr.position_m
					var p_g := Vector3(-float(p_raw[1]), float(p_raw[2]), -float(p_raw[0]))
					var dir: Vector3 = p_g - _pose.position
					if not dir.is_zero_approx():
						var tproj := _project_point(dir, marker_bounds, nose)
						var is_occ_tr := bool(tr.get("occluded", false))
						var qual := str(tr.get("lock_quality", "LOCKED"))
						var col := WARNING if tr.get("hostile", false) else (AMBER if (is_occ_tr or kind in ["salvage", "berth"]) else TEAL)
						var prefix := "* " if str(tid) == selected_target_id else ""
						var caption := ""
						if training:
							caption = prefix + contact
						elif bool(_snapshot.get("persistent_mode", false)) and kind == "ship":
							var rng_tr := float(tr.get("range_m", dir.length()))
							var rng_txt := "%.1fkm" % (rng_tr / 1000.0) if rng_tr >= 1000.0 else "%.0fm" % rng_tr
							var vis_tag := " [OCC]" if is_occ_tr else ""
							caption = "%s%s %s%s" % [prefix, contact, rng_txt, vis_tag]
						else:
							caption = "%s%s [%s]" % [prefix, contact, "OCC" if is_occ_tr else qual]
						_marker(tproj, col, caption, false)
						if str(tid) == selected_target_id:
							var at_pt: Vector2 = tproj.at
							if not tproj.edge:
								var br := 16.0 if not bool(_snapshot.get("boresight_aligned", false)) else 13.0
								var leg := 7.0
								var bcol := _remap_color(INK)
								var corners: Array[Vector2] = [Vector2(-1, -1), Vector2(1, -1), Vector2(1, 1), Vector2(-1, 1)]
								for corner in corners:
									var cp: Vector2 = at_pt + corner * br
									draw_line(cp, cp - Vector2(corner.x * leg, 0.0), bcol, 1.8, true)
									draw_line(cp, cp - Vector2(0.0, corner.y * leg), bcol, 1.8, true)
							else:
								var ptr_dir: Vector2 = (at_pt - nose).normalized()
								var perp := Vector2(-ptr_dir.y, ptr_dir.x)
								var tip: Vector2 = at_pt + ptr_dir * 8.0
								_line([tip - ptr_dir * 10.0 + perp * 6.0, tip, tip - ptr_dir * 10.0 - perp * 6.0], col, 2.0)
						if qual == "COARSE":
							draw_arc(tproj.at, 28.0, 0, TAU, 24, col, 1.0, true)
						if not fc_tid.is_empty() and str(tid) == fc_tid and fc_state != "IDLE" and not tproj.edge:
							var at_fc: Vector2 = tproj.at
							if fc_state == "ACQUIRING":
								draw_arc(at_fc, 22.0, 0.0, TAU, 32, Color(AMBER.r, AMBER.g, AMBER.b, 0.28), 1.4, true)
								draw_arc(at_fc, 22.0, -PI * 0.5, -PI * 0.5 + TAU * maxf(0.05, fc_prog), 32, _remap_color(AMBER), 2.5, true)
								_label("LOCK %d%%" % int(round(fc_prog * 100.0)), at_fc + Vector2(-24.0, 34.0), 10, AMBER, true)
							elif fc_state == "LOCKED":
								var em_c := _remap_color(EMERALD)
								draw_arc(at_fc, 20.0, 0.0, TAU, 32, em_c, 2.0, true)
								var dpts := PackedVector2Array([
									at_fc + Vector2(0.0, -26.0),
									at_fc + Vector2(26.0, 0.0),
									at_fc + Vector2(0.0, 26.0),
									at_fc + Vector2(-26.0, 0.0),
									at_fc + Vector2(0.0, -26.0),
								])
								draw_polyline(dpts, em_c, 1.6, true)
								_label("SOLID LOCK · ECCM", at_fc + Vector2(-46.0, 36.0), 10, EMERALD, true)
							elif fc_state == "BROKEN":
								var brk_c := _remap_color(ALERT_RED)
								draw_arc(at_fc, 24.0, 0.25, 1.35, 10, brk_c, 2.2, true)
								draw_arc(at_fc, 24.0, 1.85, 2.95, 10, brk_c, 2.2, true)
								draw_arc(at_fc, 24.0, 3.40, 4.50, 10, brk_c, 2.2, true)
								draw_arc(at_fc, 24.0, 4.95, 6.05, 10, brk_c, 2.2, true)
								_label("LOCK BROKEN", at_fc + Vector2(-34.0, 36.0), 10, ALERT_RED, true)
							hud_rects["fc_lock_reticle"] = Rect2(at_fc - Vector2(26.0, 26.0), Vector2(52.0, 52.0))
						if str(tid) == bore_id and qual == "LOCKED" and tr.get("velocity_mps") is Array:
							var tv := _to_vec3(tr.get("velocity_mps", [0.0, 0.0, 0.0]))
							var tp := _to_vec3(p_raw)
							var auth_lead: Variant = _snapshot.get("boresight_lead_pos_m")
							var t_flight := float(_snapshot.get("boresight_tof_s", clampf((tp - ship_pos).length() / 6000.0, 0.0, 4.0)))
							var lead_sim := _to_vec3(auth_lead) if (auth_lead is Array and (auth_lead as Array).size() == 3) else (tp + (tv - ship_vel) * t_flight)
							var lead_g := _sim_to_godot_vec(lead_sim)
							var lead_dir: Vector3 = lead_g - _pose.position
							if not lead_dir.is_zero_approx():
								var lproj := _project_point(lead_dir, marker_bounds, nose)
								var l_aligned := bool(_snapshot.get("boresight_aligned", false))
								var l_prec := bool(_snapshot.get("boresight_precision", false))
								var l_err := float(_snapshot.get("boresight_err_deg", 99.0))
								var l_col := EMERALD if l_prec else (TEAL if l_aligned else (AMBER if l_err <= 6.0 else col))
								var l_remapped := _remap_color(l_col)
								# Dashed lead-tether from target diamond to ballistic lead pip
								var t_at: Vector2 = tproj.at
								var l_at: Vector2 = lproj.at
								var seg_v: Vector2 = l_at - t_at
								var seg_len := seg_v.length()
								if seg_len > 10.0:
									var steps := clampi(int(seg_len / 12.0), 2, 16)
									for si in range(0, steps, 2):
										var p0: Vector2 = t_at + seg_v * (float(si) / float(steps))
										var p1: Vector2 = t_at + seg_v * minf(1.0, float(si + 1) / float(steps))
										draw_line(p0, p1, Color(l_remapped.r, l_remapped.g, l_remapped.b, 0.55), 1.2, true)
								# Glowing ballistic lead pip + convergence ticks
								var pip_r := 9.0 if l_prec else (10.5 if l_aligned else 12.0)
								draw_circle(lproj.at, pip_r + 3.0, Color(l_remapped.r, l_remapped.g, l_remapped.b, 0.16 if l_aligned else 0.08))
								draw_arc(lproj.at, pip_r, 0.0, TAU, 24, l_remapped, 2.0 if l_prec else 1.5, true)
								draw_circle(lproj.at, 2.5, l_remapped)
								if l_aligned:
									for ad in [45.0, 135.0, 225.0, 315.0]:
										var dv := Vector2.from_angle(deg_to_rad(ad))
										draw_line(lproj.at + dv * (pip_r + 1.5), lproj.at + dv * (pip_r + 6.0), l_remapped, 1.6, true)
								var sub_v_l: Variant = _snapshot.get("target_subsystem", null)
								var sub_s_l := str(sub_v_l).to_lower() if sub_v_l != null else ""
								var pip_tag := "TOF %.1fs" % t_flight
								if l_prec and not sub_s_l.is_empty() and sub_s_l != "auto":
									pip_tag = "PREC · %s · %.1fs" % [ReadoutLabels.text(sub_s_l).to_upper(), t_flight]
								elif l_aligned:
									pip_tag = "FIRE · %.1fs" % t_flight
								elif l_err <= 6.0:
									pip_tag = "LEAD · %.1fs" % t_flight
								var pip_tag_sz := _scaled_size(10)
								var pip_tag_m := _measure(_mono, pip_tag, pip_tag_sz)
								var tag_w := float(pip_tag_m.width) + 10.0
								var tag_h := float(pip_tag_m.height) + 4.0
								var tag_x := (l_at.x - pip_r - 8.0 - tag_w) if l_at.x < nose.x - 4.0 else (l_at.x + pip_r + 8.0)
								tag_x = clampf(tag_x, 12.0, view.x - tag_w - 12.0)
								var tag_rect := Rect2(tag_x, l_at.y - tag_h * 0.5, tag_w, tag_h)
								draw_rect(tag_rect, Color(0.025, 0.04, 0.07, 0.82), true)
								_draw_exact(_mono, pip_tag, Vector2(tag_rect.position.x + 5.0, _baseline_in_rect(tag_rect, pip_tag_m)), pip_tag_sz, l_col)
								hud_rects["ballistic_lead_pip"] = Rect2(l_at - Vector2(pip_r + 4.0, pip_r + 4.0), Vector2((pip_r + 4.0) * 2.0, (pip_r + 4.0) * 2.0))
		if bool(_snapshot.get("persistent_mode", false)):
			var oor_n := int(_snapshot.get("out_of_range_ship_count", 0))
			var trunc_n := int(_snapshot.get("nearby_ships_truncated", 0))
			var rng_km_h := float(_snapshot.get("nearby_ships_range_m", 100_000.0)) / 1000.0
			var pu_chips: Array[Dictionary] = []
			if oor_n > 0:
				pu_chips.push_back({
					"text": "FLEET >%.0fkm: %d %s" % [rng_km_h, oor_n, "SHIP" if oor_n == 1 else "SHIPS"],
					"col": TEAL,
				})
			if trunc_n > 0 or bool(_snapshot.get("wire_truncated", false)):
				pu_chips.push_back({
					"text": "CONTACTS TRUNCATED (+%d WIRE)" % trunc_n,
					"col": AMBER,
				})
			if not pu_chips.is_empty():
				var det_r := _contact_detail_rect(view)
				var chip_x := det_r.position.x if det_r.has_area() else maxf(24.0, view.x - 280.0)
				var chip_y := (det_r.end.y + 8.0) if det_r.has_area() else 128.0
				var chip_max_w := det_r.size.x if det_r.has_area() else 256.0
				var chip_union := Rect2()
				for ch in pu_chips:
					var ctxt := str(ch["text"])
					var ccol: Color = ch["col"]
					var csz := _fit_size(_mono, ctxt, 11, chip_max_w - 14.0, 9)
					var cm := _measure(_mono, ctxt, csz)
					var cw := ceilf(minf(chip_max_w, float(cm.width) + 14.0))
					var ch_h := ceilf(maxf(20.0, float(cm.height) + 6.0))
					var crect := Rect2(chip_x, chip_y, cw, ch_h)
					_round_panel(crect, PANEL, 5)
					draw_rect(crect, Color(ccol.r, ccol.g, ccol.b, 0.55), false, 1.0)
					_draw_exact(_mono, ctxt, Vector2(crect.position.x + 7.0, _baseline_in_rect(crect, cm)), csz, ccol, chip_max_w - 14.0)
					chip_union = crect if not chip_union.has_area() else chip_union.merge(crect)
					chip_y += ch_h + 5.0
				hud_rects["pu_fleet_summary"] = chip_union
		for cm_pos in _snapshot.get("countermeasures", []):
			if cm_pos is Array and cm_pos.size() == 3:
				var cm_dir: Vector3 = _sim_to_godot_vec(_to_vec3(cm_pos)) - _pose.position
				if not cm_dir.is_zero_approx():
					var cproj := _project_point(cm_dir, marker_bounds, nose)
					if not cproj.behind and not cproj.edge:
						draw_circle(cproj.at, 4.0, AMBER)
	if declutter_mode != "MINIMAL":
		if tier >= 3 and not (training and declutter_mode == "TACTICAL" and shk.get("gate_id") in ["M0.5", "M0.6"]):
			_draw_flip_burn_banner(view, nose)
			_draw_braking_ladder(view, nose)
		if tier >= 4:
			var details := _contact_detail_rect(view)
			if details.has_area():
				_draw_target_cpa(details, ship_pos, ship_vel, tracks)
			_draw_alert_and_subs_hud(view, ship_pos, ship_vel, gravs, dashboard_y)
	if tier >= 3 and (orbit_frame != "TARGET_REL" or not gravs.is_empty()) and not _snapshot.is_empty():
		_draw_trajectory_arc(nose, marker_bounds, gravs)
	if tier >= 3:
		_draw_plotted_course_overlay(nose, marker_bounds, ship_pos)
	_draw_hit_marker(nose, view)


func _draw_hit_marker(nose: Vector2, view: Vector2) -> void:
	var now_us := Time.get_ticks_usec()
	if _hit_marker_until_us <= now_us or _hit_marker_tag.is_empty():
		return
	var total_us := maxf(1.0, float(_hit_marker_until_us - _hit_marker_started_us))
	var rem := clampf(float(_hit_marker_until_us - now_us) / total_us, 0.0, 1.0)
	var alpha := clampf(rem / 0.35, 0.0, 1.0) if rem < 0.35 else 1.0
	var base_c := AMBER
	if _hit_marker_kind == "precision":
		base_c = EMERALD
	elif _hit_marker_kind in ["crit", "kill"]:
		base_c = ALERT_RED
	var c := _remap_color(base_c)
	var draw_c := Color(c.r, c.g, c.b, alpha)
	var thick := 2.8 if _hit_marker_kind in ["precision", "kill"] else 2.1
	var r0 := 7.0
	var r1 := 21.0 if _hit_marker_kind == "kill" else 17.0
	for ang_d in [45.0, 135.0, 225.0, 315.0]:
		var dv := Vector2.from_angle(deg_to_rad(ang_d))
		draw_line(nose + dv * r0, nose + dv * r1, draw_c, thick, true)
	if _hit_marker_kind == "kill":
		draw_arc(nose, 24.0 + (1.0 - rem) * 10.0, 0.0, TAU, 28, Color(c.r, c.g, c.b, alpha * 0.7), 2.0, true)
	var tag_txt := "× " + _hit_marker_tag
	var sz := _fit_size(_mono, tag_txt, 11 + (_vp_boost(view.x) / 2), 340.0, 9)
	var tm := _measure(_mono, tag_txt, sz)
	var tw := ceilf(float(tm.width) + 18.0)
	var th := ceilf(maxf(20.0, float(tm.height) + 6.0))
	var trect := Rect2(nose.x - tw * 0.5, nose.y - 46.0 - th, tw, th)
	_round_panel(trect, Color(0.05, 0.03, 0.05, 0.90 * alpha), 5)
	draw_rect(trect, draw_c, false, 1.4)
	_draw_exact(_mono, tag_txt, Vector2(trect.position.x + 9.0, _baseline_in_rect(trect, tm)), sz, draw_c, tw - 18.0)
	hud_rects["hit_marker"] = trect


func _draw_flight_ladder_and_arcs(nose: Vector2, show_arcs: bool = true) -> void:
	# Sprint 41 (ADR-045): Vector pitch/yaw horizon ladder, roll bank arc & curved radial throttle/thermal arcs
	var roll_rad := deg_to_rad(float(_snapshot.get("roll_deg", 0.0)))
	var pitch_deg := float(_snapshot.get("pitch_deg", 0.0))
	var right_v := Vector2(cos(roll_rad), sin(roll_rad))
	var down_v := Vector2(-sin(roll_rad), cos(roll_rad))
	var lad_col := Color(_remap_color(TEAL).r, _remap_color(TEAL).g, _remap_color(TEAL).b, 0.36)

	var p_marks: Array[float] = [-15.0, 0.0, 15.0]
	var sides: Array[float] = [-1.0, 1.0]
	for p_mark in p_marks:
		var dp: float = (pitch_deg - p_mark) * 2.2
		if absf(dp) > 74.0:
			continue
		var mid: Vector2 = nose + down_v * dp
		var inner_g := 34.0 if absf(p_mark) < 1.0 else 42.0
		var outer_g := 64.0 if absf(p_mark) < 1.0 else 60.0
		for sx in sides:
			var p0: Vector2 = mid + right_v * (sx * inner_g)
			var p1: Vector2 = mid + right_v * (sx * outer_g)
			draw_line(p0, p1, lad_col, 1.5 if absf(p_mark) < 1.0 else 1.1, true)
			var tick_dir := -down_v if p_mark > 0.0 else down_v
			if absf(p_mark) > 1.0:
				draw_line(p1, p1 + tick_dir * 5.0, lad_col, 1.1, true)

	# Upper roll bank indicator arc (-45..+45 deg)
	var roll_r := 82.0
	draw_arc(nose, roll_r, -PI * 0.75, -PI * 0.25, 24, Color(0.55, 0.66, 0.80, 0.34), 1.2, true)
	var r_ticks: Array[float] = [-45.0, -30.0, -15.0, 0.0, 15.0, 30.0, 45.0]
	for tick_deg in r_ticks:
		var a: float = -PI * 0.5 + deg_to_rad(tick_deg)
		var pt0: Vector2 = nose + Vector2(cos(a), sin(a)) * (roll_r - 3.0)
		var pt1: Vector2 = nose + Vector2(cos(a), sin(a)) * (roll_r + (5.0 if tick_deg == 0.0 else 3.0))
		draw_line(pt0, pt1, lad_col, 1.2, true)
	var bank_a := -PI * 0.5 + clampf(roll_rad, -PI * 0.25, PI * 0.25)
	var bpt := nose + Vector2(cos(bank_a), sin(bank_a)) * (roll_r - 7.0)
	draw_circle(bpt, 2.8, _remap_color(AMBER))

	if not show_arcs:
		return

	# Curved flanking radial arcs: LEFT = main drive thrust (delivered/requested), RIGHT = drive thermal/heat
	var arc_r := 104.0
	var track_c := Color(0.20, 0.27, 0.38, 0.42)
	var deliv := clampf(float(_snapshot.get("delivered", 0.0)), 0.0, 1.0)
	var req := clampf(float(_snapshot.get("requested", 0.0)), 0.0, 1.0)
	var temp_k := float(_snapshot.get("drive_temp_k", 300.0))
	var warn_k := maxf(450.0, float(_snapshot.get("t_warn_k", 650.0)))
	var heat_f := clampf((temp_k - 300.0) / maxf(100.0, warn_k + 180.0 - 300.0), 0.0, 1.0)

	# Left radial throttle arc (bottom-left PI*0.72 up to top-left PI*1.28)
	var l_start := PI * 0.72
	var l_end := PI * 1.28
	draw_arc(nose, arc_r, l_start, l_end, 28, track_c, 3.2, true)
	if deliv > 0.01:
		var t_col := _remap_color(TEAL if bool(_snapshot.get("overdrive", false)) else AMBER)
		draw_arc(nose, arc_r, l_start, lerpf(l_start, l_end, deliv), 24, t_col, 3.4, true)
	var req_a := lerpf(l_start, l_end, req)
	draw_circle(nose + Vector2(cos(req_a), sin(req_a)) * arc_r, 3.2, _remap_color(INK))
	_draw_pill_label("THR %3.0f%%" % [deliv * 100.0], nose + Vector2(-arc_r - 36.0, 0.0), 10, AMBER, true)

	# Right radial thermal arc (bottom-right PI*0.28 up to top-right -PI*0.28)
	var r_start := PI * 0.28
	var r_end := -PI * 0.28
	draw_arc(nose, arc_r, r_end, r_start, 28, track_c, 3.2, true)
	if heat_f > 0.01:
		var h_col := _remap_color(WARNING if temp_k >= warn_k else (AMBER if heat_f > 0.45 else TEAL))
		draw_arc(nose, arc_r, lerpf(r_start, r_end, heat_f), r_start, 24, h_col, 3.4, true)
	_draw_pill_label("%3.0fK" % temp_k, nose + Vector2(arc_r + 28.0, 0.0), 10, WARNING if temp_k >= warn_k else TEAL, true)


func _fmt_dist_compact(m: float) -> String:
	var am := absf(m)
	if am >= 1000.0:
		return "%.2fkm" % (m / 1000.0)
	return "%.0fm" % m


func _draw_flip_burn_banner(view: Vector2, nose: Vector2) -> void:
	if _training() and declutter_mode == "TACTICAL":
		return
	# Sprint 46 (ADR-050): High-visibility Tail-First / Flip-and-Burn HUD banner fed by Python nav_guidance
	var ng_v: Variant = _snapshot.get("nav_guidance")
	if not (ng_v is Dictionary):
		return
	var ng: Dictionary = ng_v
	var state := str(ng.get("brake_state", "STATIONARY"))
	var flying_aft := bool(ng.get("flying_aft", false))
	var retro_locked := bool(ng.get("retro_locked", false))
	var spd := float(_snapshot.get("speed_mps", 0.0))
	var ret_err := float(ng.get("retro_err_deg", 180.0))
	var rec_thr := float(ng.get("recommended_brake_throttle", 0.0)) * 100.0
	var t_stop_live: Variant = ng.get("t_stop_live_s")
	var t_flip := float(ng.get("t_flip_s", 0.0))
	var t_to_flip: Variant = ng.get("t_to_flip_s")
	var d_stop: Variant = ng.get("d_stop_m")
	var margin: Variant = ng.get("brake_margin_m")
	var rcs_finish := bool(ng.get("rcs_finish", false))

	var text := ""
	var compact_text := ""
	var border_col := WARNING
	var text_col := INK
	var pulse := 0.5 + 0.5 * sin(float(Time.get_ticks_msec()) * 0.007)

	if state == "CUT_READY" or (rcs_finish and state != "BRAKING"):
		text = "RCS FINISH  |  %.1f m/s  |  CUT DRIVE [SPACE] & FINE TRANSLATE" % spd
		compact_text = "RCS FINISH · %.1f m/s [SPACE]" % spd
		border_col = EMERALD
		text_col = EMERALD
	elif state == "BRAKING":
		var stop_s := "%.1fs" % float(t_stop_live) if t_stop_live != null else "--"
		text = "ONE-PASS BRAKE  |  %.1f m/s -> 0.0  |  DRIVE %.0f%%  |  STOP IN %s" % [spd, maxf(15.0, rec_thr), stop_s]
		compact_text = "BRAKING · %.1f m/s · %s" % [spd, stop_s]
		border_col = EMERALD if retro_locked else WARNING
		text_col = INK
	elif flying_aft:
		var hold_coast := retro_locked and margin != null and d_stop != null and float(margin) > maxf(45.0, float(d_stop) * 0.15)
		var act := ("COAST · BURN %.0f%% AT EDGE" % maxf(15.0, rec_thr)) if hold_coast else (("BURN %.0f%% TO STOP" % maxf(15.0, rec_thr)) if retro_locked else ("ALIGN CORAL X (%.1f°)" % ret_err))
		text = "TAIL-FIRST COAST  |  %.1f m/s  |  %s" % [spd, act]
		compact_text = "TAIL-FIRST COAST"
		border_col = WARNING if not retro_locked else EMERALD
		text_col = INK
	elif state == "OVERSHOOT":
		var m_str := "%+.0fm" % float(margin) if margin != null else "--"
		text = "BRAKE MARGIN %s  |  FLIP 180° MAX RETRO OR OVERSHOOT RECOVERY" % m_str
		compact_text = "BRAKE MARGIN %s · OVERSHOOT" % m_str
		border_col = ALERT_RED
		text_col = WARNING if pulse > 0.35 else INK
	elif state == "BURN_NOW":
		var ds_s := _fmt_dist_compact(float(d_stop)) if d_stop != null else "--"
		text = "RETROGRADE LOCKED  |  FIRE DRIVE %.0f%% -> STOP IN %s" % [maxf(20.0, rec_thr), ds_s]
		compact_text = "BRAKE NOW · STOP IN %s" % ds_s
		border_col = EMERALD
		text_col = EMERALD
	elif state == "FLIP_NOW":
		text = "FLIP WINDOW OPEN  |  ROTATE 180° TO CORAL X (~%.1fs)  |  ONE-PASS BRAKE" % t_flip
		compact_text = "FLIP WINDOW · ROTATE 180°"
		border_col = AMBER
		text_col = AMBER
	elif state == "COAST" and t_to_flip != null and float(t_to_flip) <= 12.0:
		text = "COAST · FLIP WINDOW IN %.1fs  |  PREPARE 180° RETROGRADE" % maxf(0.0, float(t_to_flip))
		compact_text = "PRE-FLIP IN %.1fs" % maxf(0.0, float(t_to_flip))
		border_col = AMBER
		text_col = AMBER
	else:
		return

	var drawer_x := float(_local.get("tactical_drawer_x", -1.0))
	var draw_compact := drawer_x > 445.0
	if draw_compact:
		text = compact_text
	var max_bw := (drawer_x - 36.0) if draw_compact else (view.x - 120.0)
	var fb_sz := _fit_size(_mono, text, 11, maxf(140.0, max_bw - 28.0), 9)
	var fb_m := _measure(_mono, text, fb_sz)
	var bw := ceilf(minf(max_bw, float(fb_m.width) + 28.0))
	var bh := ceilf(maxf(26.0, float(fb_m.height) + 10.0))
	var bx := nose.x - bw * 0.5
	if draw_compact:
		bx = drawer_x - bw - 10.0
	var by := clampf(nose.y - 126.0, 252.0, nose.y - 114.0)
	var box := Rect2(bx, by, bw, bh)
	var bg := Color(0.06, 0.03, 0.04, 0.90) if (border_col == WARNING or border_col == ALERT_RED) else PANEL
	_round_panel(box, bg, 6)
	var draw_b := _remap_color(border_col)
	draw_rect(box, Color(draw_b.r, draw_b.g, draw_b.b, 0.72 + 0.28 * pulse), false, 1.6)
	_draw_exact(_mono, text, Vector2(bx + 14.0, _baseline_in_rect(box, fb_m)), fb_sz, text_col, bw - 28.0)
	hud_rects["flip_burn_banner"] = box
	hud_rects["flip_burn_banner_text"] = Rect2(bx + 14.0, box.position.y + (box.size.y - float(fb_m.height)) * 0.5, float(fb_m.width), float(fb_m.height))


func _draw_braking_ladder(view: Vector2, nose: Vector2) -> void:
	# Sprint 46 (ADR-050): Vertical HUD Braking-Margin Ladder comparing RANGE vs Python authoritative d_stop_m
	if view.x < 1024.0:
		return
	var ng_v: Variant = _snapshot.get("nav_guidance")
	if not (ng_v is Dictionary):
		return
	var ng: Dictionary = ng_v
	if not bool(ng.get("brake_capable", false)):
		return
	var state := str(ng.get("brake_state", "STATIONARY"))
	if state in ["DOCKED", "STATIONARY"]:
		return
	var d_stop_v: Variant = ng.get("d_stop_m")
	var margin_v: Variant = ng.get("brake_margin_m")
	if d_stop_v == null or margin_v == null:
		return
	var d_stop := float(d_stop_v)
	var margin := float(margin_v)
	var closing := float(_snapshot.get("closing_mps", 0.0))
	var flying_aft := bool(ng.get("flying_aft", false))
	if d_stop < 1.0 or (closing <= 1.0 and not flying_aft):
		return

	var range_m := maxf(1.0, float(_snapshot.get("range_m", 1.0)))
	var rec_thr := float(ng.get("recommended_brake_throttle", 0.0)) * 100.0
	var t_to_flip: Variant = ng.get("t_to_flip_s")

	var bar_h := 136.0
	var bar_w := 8.0
	var bar_x := nose.x - (228.0 if view.x >= 1200.0 else 208.0)
	var bar_y := nose.y - bar_h * 0.5
	var bar_rect := Rect2(bar_x, bar_y, bar_w, bar_h)

	# Scale denominator ensures both range and stop distance stay cleanly readable
	var scale_max := maxf(range_m, d_stop * 1.15)
	var stop_frac := clampf(d_stop / maxf(1.0, scale_max), 0.02, 1.0)
	var rng_frac := clampf(range_m / maxf(1.0, scale_max), 0.02, 1.0)
	var fill_col := ALERT_RED if margin < 0.0 else (AMBER if margin <= maxf(40.0, d_stop * 0.25) else EMERALD)

	draw_rect(bar_rect, Color(0.05, 0.08, 0.14, 0.94), true)
	draw_rect(bar_rect, _remap_color(APERTURE), false, 1.0)
	var fill_h := bar_h * stop_frac
	draw_rect(Rect2(bar_x + 1.0, bar_y + bar_h - fill_h, bar_w - 2.0, fill_h), _remap_color(fill_col), true)

	# Range tick mark
	var rng_y := bar_y + bar_h * (1.0 - rng_frac)
	draw_line(Vector2(bar_x - 5.0, rng_y), Vector2(bar_x + bar_w + 5.0, rng_y), _remap_color(INK), 1.6)
	# Stop-dist tick mark
	var stop_y := bar_y + bar_h - fill_h
	draw_line(Vector2(bar_x - 4.0, stop_y), Vector2(bar_x + bar_w + 4.0, stop_y), _remap_color(fill_col), 1.6)

	var lx := bar_x - 94.0
	if _training():
		lesson_markers["braking_ladder"] = Rect2(lx - 8, bar_y - 8, 122, bar_h + 28)
		_draw_pill_label("Range %s" % _fmt_dist_compact(range_m), Vector2(lx, bar_y + 4.0), 10, INK, false)
		_draw_pill_label("Stop %s" % _fmt_dist_compact(d_stop), Vector2(lx, clampf(stop_y - 2.0, bar_y + 24.0, bar_y + bar_h - 16.0)), 10, fill_col, false)
		_draw_pill_label("Room %s" % _fmt_dist_compact(margin), Vector2(lx, bar_y + bar_h + 12.0), 10, fill_col, false)
		return
	var lad_sz := 10 + (_vp_boost(view.x) / 2)
	_draw_pill_label("RNG %s" % _fmt_dist_compact(range_m), Vector2(lx, bar_y + 4.0), lad_sz, INK, false)
	_draw_pill_label("STOP %s" % _fmt_dist_compact(d_stop), Vector2(lx, clampf(stop_y - 2.0, bar_y + 24.0, bar_y + bar_h - 16.0)), lad_sz, fill_col, false)
	var mrg_sign := "+" if margin >= 0.0 else ""
	var mrg_r := _draw_pill_label("%s%s MRG" % [mrg_sign, _fmt_dist_compact(margin)], Vector2(lx, bar_y + bar_h + 12.0), lad_sz, fill_col, false)
	if bool(ng.get("rcs_finish", false)):
		_draw_pill_label("RCS FIN", Vector2(lx, mrg_r.end.y + 10.0), lad_sz, EMERALD, false)
	elif flying_aft and rec_thr > 1.0:
		_draw_pill_label("BRN %.0f%%" % rec_thr, Vector2(lx, mrg_r.end.y + 10.0), lad_sz, AMBER, false)
	elif t_to_flip != null and float(t_to_flip) > 0.5 and float(t_to_flip) < 600.0:
		_draw_pill_label("FLIP %.0fs" % float(t_to_flip), Vector2(lx, mrg_r.end.y + 10.0), lad_sz, AMBER, false)


func _draw_plotted_course_overlay(nose: Vector2, bounds: Rect2, ship_pos: Vector3) -> void:
	var pc: Variant = _snapshot.get("plotted_course")
	if not (pc is Dictionary):
		return
	var wps: Variant = pc.get("waypoints_m")
	if not (wps is Array) or wps.size() < 2:
		return
	var active_c := bool(pc.get("active", false))
	var has_haz := pc.get("hazard_body") != null and str(pc.get("hazard_body")) != ""
	var pts: PackedVector2Array = []
	for wp in wps:
		if wp is Array and wp.size() == 3:
			var disp := Vector3(float(wp[0]), float(wp[1]), float(wp[2])) - ship_pos
			var disp_g := _sim_to_godot_vec(disp)
			if disp_g.length_squared() > 1.0:
				var pr := _project_point(disp_g, bounds, nose)
				if not pr.behind:
					pts.push_back(pr.at)
	if pts.size() >= 2:
		var lcol := WARNING if has_haz else (Color("62f5a8") if active_c else Color(0.95, 0.72, 0.35, 0.78))
		_line(Array(pts), lcol, 2.0 if (active_c or has_haz) else 1.3)
	var vias: Variant = pc.get("via_waypoints_m")
	if vias is Array:
		for i in range(vias.size()):
			var vw: Variant = vias[i]
			if vw is Array and vw.size() == 3:
				var vdir := _sim_to_godot_vec(Vector3(float(vw[0]), float(vw[1]), float(vw[2])) - ship_pos)
				if vdir.length_squared() > 1.0:
					var vpr := _project_point(vdir, bounds, nose)
					if not vpr.behind:
						var vc := Color("7ce8ff")
						_line([vpr.at + Vector2(0, -6), vpr.at + Vector2(6, 0), vpr.at + Vector2(0, 6), vpr.at + Vector2(-6, 0), vpr.at + Vector2(0, -6)], vc, 1.4)
						_label("W%d" % (i + 1), vpr.at + Vector2(8, 3), 9, vc, true)
	var fp: Variant = pc.get("flip_point_m")
	if fp is Array and fp.size() == 3 and str(pc.get("arrival_mode", "RENDEZVOUS")) != "FLYBY":
		var fdir := _sim_to_godot_vec(Vector3(float(fp[0]), float(fp[1]), float(fp[2])) - ship_pos)
		if fdir.length_squared() > 1.0:
			var fpr := _project_point(fdir, bounds, nose)
			if not fpr.behind:
				_line([fpr.at + Vector2(0, -7), fpr.at + Vector2(7, 0), fpr.at + Vector2(0, 7), fpr.at + Vector2(-7, 0), fpr.at + Vector2(0, -7)], AMBER, 1.5)
				_label("FLIP", fpr.at + Vector2(9, 4), 9, AMBER, true)


func _alert_caption(alert: Dictionary) -> String:
	var message := str(alert["text"]) if alert.has("text") else ReadoutLabels.text(alert.get("code", "Alert"))
	if _training():
		match alert.get("code"):
			"sensor_ping":
				message = "Lidar scan sent"
			"hud_restored":
				message = "Flight display restored"
			"SHK_HUD_TRIP":
				message = "Flight display lost power"
		return "%s   [;] Dismiss" % message
	return "[!] %s ([;] ACK)" % message


func _draw_alert_and_subs_hud(view: Vector2, ship_pos: Vector3, ship_vel: Vector3, gravs: Array, dashboard_y: float = -1.0) -> void:
	var origin := LayoutRails.alert_origin(view, not _shakedown_dict().is_empty(), _local.get("orientation_inset_rect", Rect2()))
	if not _shakedown_dict().is_empty():
		var bar_r: Rect2 = _local.get("shakedown_bar_rect", Rect2())
		if bar_r.has_area():
			origin.y = maxf(origin.y, bar_r.end.y + 8.0)
	var x_in := origin.x
	var details := _contact_detail_rect(view)
	var rd: Rect2 = _local.get("right_drawer_rect", Rect2())
	var boost := _vp_boost(view.x)
	var right_bound := (rd.position.x - 10.0) if rd.has_area() else ((details.position.x - 14.0) if details.has_area() else (view.x - 48.0))
	var base_alert_w := 356.0 if view.x >= 1600.0 else 310.0
	var max_alert_w := clampf(right_bound - x_in, 168.0, maxf(base_alert_w, 460.0 if view.x >= 1600.0 else 420.0))
	if rd.has_area():
		max_alert_w = maxf(160.0, rd.position.x - x_in - 10.0)
	var alerts: Variant = _snapshot.get("alerts")
	var y_al := origin.y
	var alert_boxes: Array[Rect2] = []
	var inc_threats: Variant = _snapshot.get("threats")
	if not hud_rects.has("threat_tti_strip") and inc_threats is Array and not (inc_threats as Array).is_empty() and (not rd.has_area() or rd.position.x - x_in >= 170.0):
		var first_th: Variant = (inc_threats as Array)[0]
		if first_th is Dictionary:
			var th_d: Dictionary = first_th
			var th_kind := str(th_d.get("kind", "salvo")).to_upper()
			var th_rng := float(th_d.get("range_m", 0.0))
			var th_tti := float(th_d.get("tti_s", 0.0))
			var th_pdc := str(th_d.get("pdc_state", "TRACKING"))
			var pdc_note := "PDC ENGAGING" if th_pdc == "ENGAGING" else (
				"PDC STANDBY (CIC)" if th_pdc == "ROE_STANDBY" else (
				"PDC HOLD (CIC)" if th_pdc == "PDC_HOLD" else (
				"PDC SILENT (CIC)" if th_pdc == "SILENT_HOLD" else (
				"PDC LOW CAP (ENG)" if th_pdc == "LOW_CAP" else (
				"PDC Blind Arc · Roll" if th_pdc == "BLIND_ARC" else (
				"PDC DRY" if th_pdc == "DRY" else "TRACKING"
			))))))
			var th_cnt := (inc_threats as Array).size()
			var th_cap := "INCOMING %s%s · %.0fm · Impact %.1fs · %s" % [
				th_kind,
				(" x%d" % th_cnt) if th_cnt > 1 else "",
				th_rng,
				th_tti,
				pdc_note,
			]
			var th_sz := _fit_size(_mono, th_cap, 11 + boost, max_alert_w - 18.0, 9)
			var th_m := _measure(_mono, th_cap, th_sz)
			var th_w := ceilf(clampf(float(th_m.width) + 20.0, minf(base_alert_w, max_alert_w), max_alert_w))
			var th_h := ceilf(maxf(25.0, float(th_m.height) + 9.0))
			var th_rect := Rect2(x_in, y_al, th_w, th_h)
			_round_panel(th_rect, Color(0.18, 0.04, 0.06, 0.94), 6)
			var th_bcol := _remap_color(TEAL if th_pdc == "ENGAGING" else WARNING)
			draw_rect(th_rect, Color(th_bcol.r, th_bcol.g, th_bcol.b, 0.92), false, 1.8)
			_draw_exact(_mono, th_cap, Vector2(x_in + 9.0, _baseline_in_rect(th_rect, th_m)), th_sz, WARNING if th_pdc != "ENGAGING" else TEAL, th_w - 18.0)
			hud_rects["threat_strip"] = th_rect
			y_al += th_h + 5.0
	var has_threat_strip := hud_rects.has("threat_strip")
	if alerts is Array and (not rd.has_area() or rd.position.x - x_in >= 170.0):
		var unread: Array = []
		for a in alerts:
			if a is Dictionary and not bool(a.get("acked", false)):
				if _training() and a.get("code") == "SHK_HUD_TRIP" and _snapshot.get("hud_bus_online", false):
					continue # A restored display keeps the event in history, without repeating the recovery instruction.
				unread.push_back(a)
		var shown := mini(unread.size(), 1 if has_threat_strip else 2)
		for i in range(shown):
			var al: Dictionary = unread[unread.size() - 1 - i]
			var sev := str(al.get("severity", "INFO")).to_upper()
			var col := WARNING if sev in ["WARNING", "CRITICAL", "ERROR"] else AMBER
			var cap := _alert_caption(al)
			var base_al_sz := (11 + boost) if i == 0 else (10 + (boost / 2))
			var al_sz := _fit_size(_mono, cap, base_al_sz, max_alert_w - 18.0, 9)
			var al_m := _measure(_mono, cap, al_sz)
			var al_w := ceilf(clampf(float(al_m.width) + 20.0, minf(base_alert_w, max_alert_w), max_alert_w))
			var al_h := ceilf(maxf(24.0 if i == 0 else 22.0, float(al_m.height) + 8.0))
			var al_rect := Rect2(x_in, y_al, al_w, al_h)
			_round_panel(al_rect, PANEL, 6)
			if i == 0:
				var ac_b := _remap_color(col)
				draw_rect(al_rect, Color(ac_b.r, ac_b.g, ac_b.b, 0.85), false, 1.5)
			_draw_exact(_mono, cap, Vector2(x_in + 9.0, _baseline_in_rect(al_rect, al_m)), al_sz, col, al_w - 18.0)
			alert_boxes.push_back(al_rect)
			y_al += al_h + 5.0
	if not alert_boxes.is_empty():
		hud_rects["alerts"] = alert_boxes
	var dom := _dominant_gravity_source(ship_pos, gravs)
	if not dom.is_empty() and (not rd.has_area() or rd.position.x - x_in >= 170.0):
		var gp := _to_vec3(dom.get("position_m", [0.0, 0.0, 0.0]))
		var r_v := ship_pos - gp
		var r_m := r_v.length()
		var rad_m := float(dom.get("radius_m", 1.0))
		if r_m <= rad_m * 1.35 and r_v.dot(ship_vel) < -2.0:
			var alt_txt := "LOW ALT %.0fm · RADIAL SINK" % maxf(0.0, r_m - rad_m)
			var alt_sz := _fit_size(_mono, alt_txt, 10 + (boost / 2), max_alert_w - 16.0, 9)
			var alt_m := _measure(_mono, alt_txt, alt_sz)
			var alt_w := ceilf(clampf(float(alt_m.width) + 18.0, minf(260.0, max_alert_w), max_alert_w))
			var alt_h := ceilf(maxf(22.0, float(alt_m.height) + 7.0))
			var alt_rect := Rect2(x_in, y_al, alt_w, alt_h)
			_round_panel(alt_rect, PANEL, 6)
			_draw_exact(_mono, alt_txt, Vector2(x_in + 8.0, _baseline_in_rect(alt_rect, alt_m)), alt_sz, WARNING, alt_w - 16.0)
			y_al += alt_h + 5.0
	_draw_mission_strip(x_in, y_al, max_alert_w, dashboard_y, boost)
	if not details.has_area():
		return
	var subs: Variant = _snapshot.get("subsystems")
	if subs is Dictionary and not subs.is_empty():
		var bx := details.position.x
		var bw := details.size.x
		var by := details.end.y + (6.0 if view.x >= 1100.0 else 8.0)
		var pairs := [["drive_a", "DA"], ["drive_b", "DB"], ["reactor", "RC"], ["radiators", "RD"], ["sensors", "SN"], ["pd_turret", "PD"], ["rcs_quad", "CS"], ["optics_cam", "OP"]]
		var all_subs_nominal := true
		for pair in pairs:
			if str(subs.get(pair[0], {}).get("status", "NOMINAL")) != "NOMINAL":
				all_subs_nominal = false
				break
		var comps_v: Variant = _snapshot.get("compartments")
		var has_comps: bool = comps_v is Dictionary and not (comps_v as Dictionary).is_empty()
		var astatus := str((comps_v as Dictionary).get("atmo_status", "PRESSURIZED")) if has_comps else "PRESSURIZED"
		var fcnt := int((comps_v as Dictionary).get("fire_count", 0)) if has_comps else 0
		var bcnt := int((comps_v as Dictionary).get("breach_count", 0)) if has_comps else 0
		var vcnt := int((comps_v as Dictionary).get("vacuum_count", 0)) if has_comps else 0
		var doses := int(_snapshot.get("juice_doses", 3))
		var j_act := bool(_snapshot.get("juice_active", false))
		var stim := float(_snapshot.get("stim_load", 0.0))
		var eff_g := float(_snapshot.get("effective_max_safe_g", 1.5))
		var all_atmo_nominal := (astatus == "PRESSURIZED" and fcnt == 0 and bcnt == 0 and vcnt == 0 and not j_act and stim < 0.45)

		# Sprint 70 compact viewport collapse: demote all-nominal subsystem + atmosphere rows into one clean pill at 1280x760;
		# automatically expands immediately on any fault, vacuum, fire, high stim, or wide 1080p viewport.
		var py := by
		if view.x < 1500.0 and all_subs_nominal and all_atmo_nominal:
			var c_left := "Systems OK · Air OK"
			var c_right := "Juice %d" % doses
			var c_sz := _fit_size(_mono, c_left + "  " + c_right, 10, bw - 16.0, 9)
			var cl_m := _measure(_mono, c_left, c_sz)
			var cr_m := _measure(_mono, c_right, c_sz)
			var c_h := ceilf(maxf(23.0, maxf(float(cl_m.height), float(cr_m.height)) + 7.0))
			var c_rect := Rect2(bx, by, bw, c_h)
			_round_panel(c_rect, PANEL, 6)
			hud_rects["compact_status_pill"] = c_rect
			_draw_exact(_mono, c_left, Vector2(bx + 8.0, _baseline_in_rect(c_rect, cl_m)), c_sz, TEAL)
			_draw_exact(_mono, c_right, Vector2(c_rect.end.x - 8.0 - float(cr_m.width), _baseline_in_rect(c_rect, cr_m)), c_sz, AMBER)
			py = c_rect.end.y + 4.0
		else:
			var sub_sz := _fit_size(_mono, "DA", 10 + (boost / 2), (bw - 16.0) / float(pairs.size()) - 3.0, 9)
			var sub_m := _measure(_mono, "DA", sub_sz)
			var sub_h := ceilf(maxf(24.0, float(sub_m.height) + 8.0))
			var sub_rect := Rect2(bx, by, bw, sub_h)
			_round_panel(sub_rect, PANEL, 6)
			hud_rects["subsystems_strip"] = sub_rect
			var step_x := (bw - 16.0) / float(pairs.size())
			var sub_base_y := _baseline_in_rect(sub_rect, sub_m)
			for idx_p in range(pairs.size()):
				var pair: Array = pairs[idx_p]
				var st := str(subs.get(pair[0], {}).get("status", "NOMINAL"))
				var scol := WARNING if st in ["OFFLINE", "DESTROYED"] else (AMBER if st == "DEGRADED" else TEAL)
				_draw_exact(_mono, pair[1], Vector2(bx + 8.0 + float(idx_p) * step_x, sub_base_y), sub_sz, scol)
			py = sub_rect.end.y + 4.0
			if has_comps:
				var acol := WARNING if (fcnt > 0 or bcnt > 0) else (Color("7ce8ff") if vcnt > 0 else TEAL)
				var atxt := "ATMO %s" % astatus if astatus in ["PRESSURIZED", "VACUUM"] else "%s (%dV/%dF)" % [astatus, vcnt, fcnt]
				var jtxt := "Juice %.1fG*" % eff_g if j_act else ("Stim %.0f%%" % [stim * 100.0] if stim >= 0.45 else "Juice %d" % doses)
				var jcol := WARNING if stim >= 0.72 else (Color("62f5a8") if j_act else AMBER)
				var atmo_sz := _fit_size(_mono, atxt + "  " + jtxt, 10 + (boost / 2), bw - 16.0, 9)
				var atmo_m := _measure(_mono, atxt, atmo_sz)
				var j_m := _measure(_mono, jtxt, atmo_sz)
				var atmo_h := ceilf(maxf(22.0, maxf(float(atmo_m.height), float(j_m.height)) + 7.0))
				var atmo_rect := Rect2(bx, py, bw, atmo_h)
				_round_panel(atmo_rect, PANEL, 6)
				hud_rects["atmo_strip"] = atmo_rect
				_draw_exact(_mono, atxt, Vector2(bx + 8.0, _baseline_in_rect(atmo_rect, atmo_m)), atmo_sz, acol)
				_draw_exact(_mono, jtxt, Vector2(atmo_rect.end.x - 8.0 - float(j_m.width), _baseline_in_rect(atmo_rect, j_m)), atmo_sz, jcol)
				py = atmo_rect.end.y + 4.0
		var blind := bool(_snapshot.get("pdc_blind_arc", false))
		var jam_on := bool(_snapshot.get("jammer_active", false))
		var iff_m := str(_snapshot.get("iff_mode", "COALITION"))
		var comms_v: Variant = _snapshot.get("pending_comms")
		var q_cnt: int = comms_v.size() if comms_v is Array else 0
		if blind or jam_on or iff_m in ["MERCHANT", "DARK", "CUSTOM"] or q_cnt > 0:
			var ew_parts := PackedStringArray()
			if blind:
				ew_parts.push_back("PDC Blind Arc · Roll")
			if jam_on:
				ew_parts.push_back("JAM ON")
			if iff_m in ["MERCHANT", "DARK", "CUSTOM"]:
				ew_parts.push_back("IFF %s" % iff_m.left(4))
			if q_cnt > 0 and comms_v is Array:
				var first_c: Dictionary = comms_v[0] if comms_v[0] is Dictionary else {}
				ew_parts.push_back("TX %d %.1fs%s" % [q_cnt, float(first_c.get("eta_s", 0.0)), "!" if bool(first_c.get("occluded", false)) else ""])
			var ew_txt := " · ".join(ew_parts)
			var ew_sz := _fit_size(_mono, ew_txt, 10, bw - 16.0, 9)
			var ew_m := _measure(_mono, ew_txt, ew_sz)
			var ew_h := ceilf(maxf(20.0, float(ew_m.height) + 6.0))
			var ew_rect := Rect2(bx, py, bw, ew_h)
			_round_panel(ew_rect, PANEL, 6)
			var ew_col := WARNING if blind else AMBER
			_draw_exact(_mono, ew_txt, Vector2(bx + 8.0, _baseline_in_rect(ew_rect, ew_m)), ew_sz, ew_col, bw - 16.0)
			hud_rects["ew_strip"] = ew_rect
			py = ew_rect.end.y + 4.0
		_draw_salvage_job_card(bx, py, bw, dashboard_y, ship_pos, ship_vel, boost)
		var sub_y: float = ((hud_rects["salvage_job_card"] as Rect2).end.y + 4.0) if hud_rects.has("salvage_job_card") else py
		_draw_target_subsystems_card(bx, sub_y, bw, dashboard_y, boost)
		var fs_y: float = ((hud_rects["target_subs_card"] as Rect2).end.y + 4.0) if hud_rects.has("target_subs_card") else sub_y
		_draw_fire_solution_strip(bx, fs_y, bw, dashboard_y)


func _fmt_mission_clock(sec_total: int) -> String:
	var s := maxi(0, sec_total)
	var mins := s / 60
	var rem := s % 60
	if mins >= 60:
		return "%dh %02dm" % [mins / 60, mins % 60]
	return "%d:%02d" % [mins, rem]


func _active_mission_brief() -> Dictionary:
	var mb_v: Variant = _snapshot.get("mission_brief")
	if mb_v is Dictionary and not (mb_v as Dictionary).is_empty():
		return mb_v as Dictionary
	var pu_v: Variant = _local.get("pu_mission_brief")
	if pu_v is Dictionary and not (pu_v as Dictionary).is_empty():
		return pu_v as Dictionary
	return {}


func _active_mission_status() -> Dictionary:
	var ms_v: Variant = _snapshot.get("mission_status")
	if ms_v is Dictionary and not (ms_v as Dictionary).is_empty():
		return ms_v as Dictionary
	var pu_v: Variant = _local.get("pu_mission_status")
	if pu_v is Dictionary and not (pu_v as Dictionary).is_empty():
		return pu_v as Dictionary
	return {}


func _draw_mission_strip(x_in: float, y_start: float, max_w: float, dashboard_y: float, boost: int) -> void:
	if _training() and declutter_mode != "FULL":
		return
	var mb := _active_mission_brief()
	var ms := _active_mission_status()
	if mb.is_empty() and ms.is_empty():
		return
	var warns: Array = ms.get("warn", []) if ms.get("warn") is Array else []
	var has_urgent := false
	for w in warns:
		if str(w) in ["BREACH", "INCOMING", "THERMAL_TRIP", "NO_FUEL", "DEADLINE", "BRAKE_NEG"]:
			has_urgent = true
			break
	if declutter_mode == "MINIMAL" and not has_urgent:
		return
	if max_w < 190.0 or dashboard_y - y_start < 56.0:
		return
	var strip_w := clampf(max_w, 220.0, 396.0)
	var step_txt := str(ms.get("step", ""))
	if step_txt.is_empty():
		var wins: Variant = mb.get("win_conditions")
		if wins is Array and not (wins as Array).is_empty():
			step_txt = str((wins as Array)[0])
		else:
			step_txt = str(mb.get("title", "Mission Active"))
	var dl_tag := ""
	if ms.has("dl_s") and ms.get("dl_s") != null:
		dl_tag = " · T-%s" % _fmt_mission_clock(int(ms.get("dl_s", 0)))
	var hdr_txt := "OBJ · %s%s" % [step_txt, dl_tag]
	var sit_txt := str(ms.get("sit", ""))
	var sit_col := TEAL
	if has_urgent:
		sit_col = WARNING
	elif not warns.is_empty():
		sit_col = AMBER
	var sz1 := _fit_size(_mono, hdr_txt, 10 + (boost / 2), strip_w - 64.0, 9)
	var sz2 := _fit_size(_mono, sit_txt, 10, strip_w - 18.0, 8)
	var m1 := _measure(_mono, hdr_txt, sz1)
	var m2 := _measure(_mono, sit_txt if not sit_txt.is_empty() else "OK", sz2)
	var strip_h := ceilf(maxf(40.0, float(m1.height) + (float(m2.height) + 6.0 if not sit_txt.is_empty() else 0.0) + 12.0))
	if y_start + strip_h > dashboard_y - 14.0:
		return
	var rect := Rect2(x_in, y_start, strip_w, strip_h)
	_round_panel(rect, PANEL, 6)
	var border_col := _remap_color(sit_col)
	draw_rect(rect, Color(border_col.r, border_col.g, border_col.b, 0.72 if not warns.is_empty() else 0.38), false, 1.4 if has_urgent else 1.0)
	var row1_r := Rect2(x_in, y_start + 3.0, strip_w, float(m1.height) + 5.0)
	_draw_exact(_mono, hdr_txt, Vector2(x_in + 9.0, _baseline_in_rect(row1_r, m1)), sz1, INK, strip_w - 64.0)
	var cue_txt := "[Alt+M]"
	var cue_m := _measure(_mono, cue_txt, 9)
	_draw_exact(_mono, cue_txt, Vector2(rect.end.x - 8.0 - float(cue_m.width), _baseline_in_rect(row1_r, cue_m)), 9, MUTED)
	if not sit_txt.is_empty():
		var row2_r := Rect2(x_in, row1_r.end.y + 1.0, strip_w, float(m2.height) + 5.0)
		_draw_exact(_mono, sit_txt, Vector2(x_in + 9.0, _baseline_in_rect(row2_r, m2)), sz2, sit_col, strip_w - 18.0)
	hud_rects["mission_strip"] = rect


func _draw_mission_card_overlay(view: Vector2, dashboard_y: float) -> void:
	if not bool(_local.get("mission_card_open", false)):
		return
	var mb := _active_mission_brief()
	var ms := _active_mission_status()
	if mb.is_empty() and ms.is_empty():
		return
	var card_w := clampf(view.x * 0.44, 420.0, 620.0)
	var lines: Array = []
	var title := str(mb.get("title", "ACTIVE MISSION"))
	var summary := str(mb.get("summary", ""))
	var role_hint := str(mb.get("role_hint", ""))
	lines.push_back({"text": "MISSION BRIEFING · %s" % title.to_upper(), "col": TEAL, "sz": 13})
	if not summary.is_empty():
		lines.push_back({"text": summary, "col": INK, "sz": 11})
	if not role_hint.is_empty():
		lines.push_back({"text": "CREW: %s" % role_hint, "col": AMBER, "sz": 10})
	var sit := str(ms.get("sit", ""))
	if not sit.is_empty():
		var warns_v: Variant = ms.get("warn", [])
		var sc := WARNING if (warns_v is Array and not (warns_v as Array).is_empty()) else EMERALD
		lines.push_back({"text": "SHIP SITUATION: %s" % sit, "col": sc, "sz": 11})
	if ms.has("dl_s") and ms.get("dl_s") != null:
		lines.push_back({"text": "DEADLINE REMAINING: %s" % _fmt_mission_clock(int(ms.get("dl_s", 0))), "col": AMBER, "sz": 11})
	var wins_v: Variant = mb.get("win_conditions", [])
	var chk_v: Variant = ms.get("chk", [])
	if wins_v is Array and not (wins_v as Array).is_empty():
		lines.push_back({"text": "WIN CONDITIONS:", "col": EMERALD, "sz": 11})
		for wi in range((wins_v as Array).size()):
			var mark := "[ ]"
			if chk_v is Array and wi < (chk_v as Array).size() and int((chk_v as Array)[wi]) == 1:
				mark = "[x]"
			lines.push_back({"text": "  %s %s" % [mark, str((wins_v as Array)[wi])], "col": INK, "sz": 10})
	var losses_v: Variant = mb.get("loss_conditions", [])
	if losses_v is Array and not (losses_v as Array).is_empty():
		lines.push_back({"text": "LOSS CONDITIONS:", "col": WARNING, "sz": 11})
		for li in (losses_v as Array):
			lines.push_back({"text": "  ! %s" % str(li), "col": Color("ffd0cc"), "sz": 10})
	var lms_v: Variant = mb.get("key_landmarks", [])
	if lms_v is Array and not (lms_v as Array).is_empty():
		var lm_parts := PackedStringArray()
		for lm in (lms_v as Array):
			if lm is Dictionary:
				lm_parts.push_back(str(lm.get("label", lm.get("id", ""))))
		if not lm_parts.is_empty():
			lines.push_back({"text": "KEY LANDMARKS: %s" % " · ".join(lm_parts), "col": TEAL, "sz": 10})
	lines.push_back({"text": "[Alt+M] or click MSN to close", "col": MUTED, "sz": 9})

	# Wrap long lines cleanly and measure total height
	var wrapped: Array = []
	var inner_w := card_w - 28.0
	for item in lines:
		var raw_s := str(item["text"])
		var sz := _scaled_size(int(item["sz"]))
		var col: Color = item["col"]
		var words := raw_s.split(" ")
		var cur := ""
		for w in words:
			var cand := w if cur.is_empty() else (cur + " " + w)
			if float(_measure(_mono, cand, sz).width) > inner_w and not cur.is_empty():
				wrapped.push_back({"text": cur, "col": col, "sz": sz})
				cur = "  " + w
			else:
				cur = cand
		if not cur.is_empty():
			wrapped.push_back({"text": cur, "col": col, "sz": sz})

	var total_h := 22.0
	for wl in wrapped:
		total_h += float(_measure(_mono, str(wl["text"]), int(wl["sz"])).height) + 4.0
	var card_h := minf(total_h, maxf(180.0, dashboard_y - 130.0))
	var cx := clampf((view.x - card_w) * 0.5, 24.0, maxf(24.0, view.x - card_w - 24.0))
	var cy := clampf(116.0, 96.0, maxf(96.0, dashboard_y - card_h - 14.0))
	var rect := Rect2(cx, cy, card_w, card_h)
	_round_panel(rect, Color(0.025, 0.045, 0.082, 0.94), 9)
	draw_rect(rect, _remap_color(TEAL), false, 1.6)
	var ry := cy + 12.0
	for wl in wrapped:
		var sz := int(wl["sz"])
		var txt := str(wl["text"])
		var wm := _measure(_mono, txt, sz)
		if ry + float(wm.height) > rect.end.y - 8.0:
			break
		_draw_exact(_mono, txt, Vector2(cx + 14.0, ry + float(wm.ascent)), sz, wl["col"], inner_w)
		ry += float(wm.height) + 4.0
	hud_rects["mission_card"] = rect


func _draw_camera_clarity(view: Vector2) -> void:
	var cam_v: Variant = _local.get("camera_info")
	if not (cam_v is Dictionary) or (cam_v as Dictionary).is_empty():
		return
	var cam: Dictionary = cam_v
	var is_rear := bool(cam.get("is_rear_facing", false))
	var mode_s := str(cam.get("mode", "HELM_COCKPIT"))
	var label_s := str(cam.get("label", "BRIDGE · FORWARD"))
	var facing_s := str(cam.get("facing", "FORWARD"))
	var off_deg := int(round(float(cam.get("off_nose_deg", 0.0))))
	var hint_s := str(cam.get("hint", "[C] Cycle Camera"))
	var now_us := Time.get_ticks_usec()
	var toast_active := now_us < int(_local.get("camera_toast_until_us", 0))
	var dock_r: Rect2 = _local.get("cic_dock_rect", Rect2())
	var y_top := maxf(108.0, (dock_r.end.y + 34.0) if dock_r.has_area() else 108.0)
	if not _shakedown_dict().is_empty():
		y_top = maxf(y_top, shakedown_strip_bottom_y(view.x) + 36.0)

	# 1. Persistent Rear-Facing / AFT Camera Warning Banner + Corner Viewfinder Brackets
	if is_rear:
		var bc := _remap_color(WARNING)
		var b_len := 24.0
		var m := 12.0
		draw_line(Vector2(m, m), Vector2(m + b_len, m), Color(bc.r, bc.g, bc.b, 0.72), 2.5)
		draw_line(Vector2(m, m), Vector2(m, m + b_len), Color(bc.r, bc.g, bc.b, 0.72), 2.5)
		draw_line(Vector2(view.x - m, m), Vector2(view.x - m - b_len, m), Color(bc.r, bc.g, bc.b, 0.72), 2.5)
		draw_line(Vector2(view.x - m, m), Vector2(view.x - m, m + b_len), Color(bc.r, bc.g, bc.b, 0.72), 2.5)
		draw_line(Vector2(m, view.y - m), Vector2(m + b_len, view.y - m), Color(bc.r, bc.g, bc.b, 0.72), 2.5)
		draw_line(Vector2(m, view.y - m), Vector2(m, view.y - m - b_len), Color(bc.r, bc.g, bc.b, 0.72), 2.5)
		draw_line(Vector2(view.x - m, view.y - m), Vector2(view.x - m - b_len, view.y - m), Color(bc.r, bc.g, bc.b, 0.72), 2.5)
		draw_line(Vector2(view.x - m, view.y - m), Vector2(view.x - m, view.y - m - b_len), Color(bc.r, bc.g, bc.b, 0.72), 2.5)

		var warn_txt := "◀ AFT VIEW · LOOKING BACKWARD (%d° OFF NOSE) · THRUST OPPOSITE VIEW · [C] BRIDGE FWD ▶" % off_deg
		var max_bw := minf(view.x - 160.0, 740.0)
		var wsz := _fit_size(_mono, warn_txt, 12, max_bw - 24.0, 9)
		var wm := _measure(_mono, warn_txt, wsz)
		var bw := ceilf(minf(max_bw, float(wm.width) + 26.0))
		var bh := ceilf(maxf(28.0, float(wm.height) + 10.0))
		var brect := Rect2((view.x - bw) * 0.5, y_top, bw, bh)
		_round_panel(brect, Color(0.24, 0.05, 0.05, 0.94), 7)
		draw_rect(brect, bc, false, 2.0)
		_draw_exact(_mono, warn_txt, Vector2(brect.position.x + 13.0, _baseline_in_rect(brect, wm)), wsz, Color("ffd4cc"), bw - 26.0)
		hud_rects["aft_cam_warning"] = brect
		y_top = brect.end.y + 6.0

	# 2. Brief 2.5 s Camera Switch Toast when cycling [C] / [Alt+C]
	if toast_active:
		var dir_badge := "▼ AFT — LOOKING BACKWARD" if is_rear else ("◆ OBLIQUE %d° OFF NOSE" % off_deg if facing_s == "OBLIQUE" else "▲ LOOKING FORWARD")
		var t1 := "CAMERA · %s  [%s]" % [label_s, dir_badge]
		var max_tw := minf(view.x - 180.0, 560.0)
		var sz1 := _fit_size(_mono, t1, 12, max_tw - 24.0, 9)
		var sz2 := _fit_size(_mono, hint_s, 10, max_tw - 24.0, 8)
		var tm1 := _measure(_mono, t1, sz1)
		var tm2 := _measure(_mono, hint_s, sz2)
		var tw := ceilf(minf(max_tw, maxf(float(tm1.width), float(tm2.width)) + 26.0))
		var th := ceilf(float(tm1.height) + float(tm2.height) + 18.0)
		var trect := Rect2((view.x - tw) * 0.5, y_top, tw, th)
		var tcol := WARNING if is_rear else (AMBER if facing_s == "OBLIQUE" else TEAL)
		_round_panel(trect, Color(0.03, 0.055, 0.095, 0.93), 7)
		draw_rect(trect, _remap_color(tcol), false, 1.6)
		var r1 := Rect2(trect.position.x, trect.position.y + 4.0, tw, float(tm1.height) + 4.0)
		var r2 := Rect2(trect.position.x, r1.end.y + 1.0, tw, float(tm2.height) + 4.0)
		_draw_exact(_mono, t1, Vector2(trect.position.x + (tw - float(tm1.width)) * 0.5, _baseline_in_rect(r1, tm1)), sz1, tcol, tw - 20.0)
		_draw_exact(_mono, hint_s, Vector2(trect.position.x + (tw - float(tm2.width)) * 0.5, _baseline_in_rect(r2, tm2)), sz2, INK, tw - 20.0)
		hud_rects["camera_toast"] = trect
	elif not is_rear and mode_s != "HELM_COCKPIT":
		var p_dir := "OBLIQUE %d°" % off_deg if facing_s == "OBLIQUE" else "FWD"
		var p_txt := "CAM · %s (%s) · [C] Bridge" % [label_s, p_dir]
		var psz := _fit_size(_mono, p_txt, 10, 360.0, 9)
		var pm := _measure(_mono, p_txt, psz)
		var pw := ceilf(float(pm.width) + 20.0)
		var ph := ceilf(maxf(22.0, float(pm.height) + 8.0))
		var prect := Rect2((view.x - pw) * 0.5, y_top, pw, ph)
		_round_panel(prect, PANEL, 6)
		var pcol := AMBER if facing_s == "OBLIQUE" else TEAL
		draw_rect(prect, Color(_remap_color(pcol).r, _remap_color(pcol).g, _remap_color(pcol).b, 0.65), false, 1.1)
		_draw_exact(_mono, p_txt, Vector2(prect.position.x + 10.0, _baseline_in_rect(prect, pm)), psz, pcol)
		hud_rects["camera_mode_pill"] = prect


func _draw_target_subsystems_card(bx: float, py: float, bw: float, dashboard_y: float, boost: int) -> void:
	var tracks_v: Variant = _snapshot.get("tracks")
	if not (tracks_v is Dictionary):
		return
	var tracks: Dictionary = tracks_v
	var cand_ids: Array[String] = []
	if not selected_target_id.is_empty():
		cand_ids.push_back(selected_target_id)
	var fc_v: Variant = _snapshot.get("fire_control")
	if fc_v is Dictionary and not str((fc_v as Dictionary).get("target_id", "")).is_empty():
		cand_ids.push_back(str((fc_v as Dictionary).get("target_id", "")))
	if _snapshot.get("boresight_target_id") != null:
		cand_ids.push_back(str(_snapshot.get("boresight_target_id")))
	var tgt_tid := ""
	var tgt_subs: Dictionary = {}
	for cid in cand_ids:
		if tracks.has(cid) and tracks[cid] is Dictionary:
			var tr: Dictionary = tracks[cid]
			if not bool(tr.get("lost", false)) and bool(tr.get("hostile", false)) and tr.get("subsystems") is Dictionary and not (tr.subsystems as Dictionary).is_empty():
				tgt_tid = cid
				tgt_subs = tr.subsystems
				break
	if tgt_tid.is_empty():
		return
	var max_y := (dashboard_y - 12.0) if dashboard_y > 0.0 else (get_viewport_rect().size.y - 230.0)
	var aim_v: Variant = _snapshot.get("target_subsystem", null)
	var aim_key := str(aim_v).to_lower() if aim_v != null else ""
	if aim_key == "<null>":
		aim_key = ""
	var hdr_l := "TGT SUBS · %s" % ReadoutLabels.contact_name(tgt_tid)
	var hdr_r := "AIM %s" % (ReadoutLabels.text(aim_key).to_upper() if (not aim_key.is_empty() and aim_key != "auto") else "AUTO")
	var hdr_sz := _fit_size(_mono, hdr_l + "  " + hdr_r, 9 + (boost / 2), bw - 16.0, 8)
	var hl_m := _measure(_mono, hdr_l, hdr_sz)
	var hr_m := _measure(_mono, hdr_r, hdr_sz)

	var cols := [
		["drive_a", "DRV"],
		["reactor", "RCT"],
		["pd_turret", "PDC"],
		["sensors", "SNS"],
		["radiators", "RAD"],
	]
	var gap := 4.0
	var inner_w := bw - 16.0
	var cw := floorf((inner_w - gap * float(cols.size() - 1)) / float(cols.size()))
	var lbl_sz := _fit_size(_mono, "PDC", 9, cw - 4.0, 8)
	var lbl_m := _measure(_mono, "PDC", lbl_sz)
	var row_h := ceilf(maxf(20.0, float(lbl_m.height) + 11.0))
	var card_h := ceilf(6.0 + float(hl_m.height) + 4.0 + row_h + 6.0)
	if py + card_h > max_y:
		return
	var card_rect := Rect2(bx, py, bw, card_h)
	_round_panel(card_rect, PANEL, 6)
	var brd_c := _remap_color(AMBER if (not aim_key.is_empty() and aim_key != "auto") else WARNING)
	draw_rect(card_rect, Color(brd_c.r, brd_c.g, brd_c.b, 0.55), false, 1.1)
	var hy := py + 5.0 + float(hl_m.ascent)
	_draw_exact(_mono, hdr_l, Vector2(bx + 8.0, hy), hdr_sz, WARNING, bw - 20.0 - float(hr_m.width))
	_draw_exact(_mono, hdr_r, Vector2(card_rect.end.x - 8.0 - float(hr_m.width), hy), hdr_sz, AMBER if (not aim_key.is_empty() and aim_key != "auto") else MUTED)
	var row_y := py + 6.0 + float(hl_m.height) + 4.0
	for ci in range(cols.size()):
		var ckey := str(cols[ci][0])
		var clbl := str(cols[ci][1])
		var cx := bx + 8.0 + float(ci) * (cw + gap)
		var crect := Rect2(cx, row_y, cw, row_h)
		var nd: Dictionary = tgt_subs.get(ckey, {}) if tgt_subs.get(ckey) is Dictionary else {}
		var hp := clampf(float(nd.get("health", 1.0)), 0.0, 1.0)
		var st := str(nd.get("status", "NOMINAL")).to_upper()
		var scol := ALERT_RED if st in ["OFFLINE", "DESTROYED"] or hp <= 0.01 else (AMBER if st == "DEGRADED" or hp < 0.70 else EMERALD)
		var is_aim := (aim_key == ckey)
		draw_rect(crect, Color(0.14, 0.09, 0.03, 0.92) if is_aim else Color(0.035, 0.055, 0.095, 0.88), true)
		if is_aim:
			draw_rect(crect, _remap_color(AMBER), false, 1.4)
		var lx := cx + maxf(2.0, (cw - float(lbl_m.width)) * 0.5)
		_draw_exact(_mono, clbl, Vector2(lx, row_y + 2.0 + float(lbl_m.ascent)), lbl_sz, AMBER if is_aim else scol, cw - 2.0)
		var bar_r := Rect2(cx + 3.0, crect.end.y - 6.0, maxf(4.0, cw - 6.0), 3.5)
		draw_rect(bar_r, Color(0.12, 0.16, 0.24, 0.95), true)
		if hp > 0.005:
			draw_rect(Rect2(bar_r.position, Vector2(bar_r.size.x * hp, bar_r.size.y)), _remap_color(scol), true)
	hud_rects["target_subs_card"] = card_rect


func _draw_fire_solution_strip(bx: float, py: float, bw: float, dashboard_y: float) -> void:
	if not _snapshot.get("hud_bus_online", true):
		return
	var inc_cnt := 0
	var near_tti := 999.0
	var threats_v: Variant = _snapshot.get("threats", [])
	if threats_v is Array and not (threats_v as Array).is_empty():
		for th_v in (threats_v as Array):
			if th_v is Dictionary:
				inc_cnt += 1
				if (th_v as Dictionary).get("tti_s") != null:
					near_tti = minf(near_tti, float((th_v as Dictionary).get("tti_s", 999.0)))
	else:
		var salvos_v: Variant = _snapshot.get("salvos", [])
		if salvos_v is Array:
			for sl_v in (salvos_v as Array):
				if sl_v is Dictionary and bool((sl_v as Dictionary).get("incoming", false)):
					inc_cnt += 1
					if (sl_v as Dictionary).get("tti_s") != null:
						near_tti = minf(near_tti, float((sl_v as Dictionary).get("tti_s", 999.0)))
	var fs_v: Variant = _snapshot.get("fire_solution", null)
	if inc_cnt == 0 and (not (fs_v is Dictionary) or (fs_v as Dictionary).is_empty()):
		return
	if declutter_mode == "MINIMAL" and inc_cnt == 0:
		if not (fs_v is Dictionary) or not bool((fs_v as Dictionary).get("locked", false)):
			return
	var txt := ""
	var col := TEAL
	if inc_cnt > 0:
		var tti_s_txt := ("%.1fs" % near_tti) if near_tti < 900.0 else "?"
		txt = "INCOMING (%d · Impact %s) — PDC INTERCEPT + CHAFF [M]" % [inc_cnt, tti_s_txt]
		col = WARNING
	else:
		var fs: Dictionary = fs_v
		var locked := bool(fs.get("locked", false))
		var aligned := bool(fs.get("boresight_aligned", false)) and bool(fs.get("rail_in_range", false))
		txt = "FIRE SOL · %s" % str(fs.get("advice", "Tracking"))
		col = EMERALD if (locked and aligned) else (AMBER if locked else TEAL)
	var fsz := _fit_size(_mono, txt, 9, bw - 14.0, 8)
	var fm := _measure(_mono, txt, fsz)
	var card_h := ceilf(maxf(20.0, float(fm.height) + 8.0))
	var max_y := (dashboard_y - 12.0) if dashboard_y > 0.0 else (get_viewport_rect().size.y - 230.0)
	if py + card_h > max_y:
		return
	var rect := Rect2(bx, py, bw, card_h)
	_round_panel(rect, PANEL, 6)
	var brd_c := _remap_color(col)
	draw_rect(rect, Color(brd_c.r, brd_c.g, brd_c.b, 0.58), false, 1.1)
	_draw_exact(_mono, txt, Vector2(bx + 7.0, _baseline_in_rect(rect, fm)), fsz, col, bw - 14.0)
	hud_rects["fire_solution_strip"] = rect


func _salvage_contract_info() -> Dictionary:
	var cons_v: Variant = _snapshot.get("contracts")
	if not (cons_v is Dictionary):
		return {}
	var cons: Dictionary = cons_v
	var active_id := str(_snapshot.get("active_contract_id", "")) if _snapshot.get("active_contract_id") != null else ""
	if not active_id.is_empty() and cons.has(active_id) and cons[active_id] is Dictionary:
		var ac: Dictionary = cons[active_id]
		if str(ac.get("kind", "")) in ["haul_salvage", "gravity_salvage"]:
			return ac
	for cid in cons:
		var c: Variant = cons[cid]
		if c is Dictionary and str(c.get("kind", "")) in ["haul_salvage", "gravity_salvage"]:
			return c
	return {}


func _draw_salvage_job_card(bx: float, py: float, bw: float, dashboard_y: float, ship_pos: Vector3, ship_vel: Vector3, boost: int) -> void:
	var job := _salvage_contract_info()
	var rcp_v: Variant = _snapshot.get("salvage_receipt")
	var rej_v: Variant = _snapshot.get("salvage_rejection")
	if job.is_empty() and not (rcp_v is Dictionary) and not (rej_v is Dictionary):
		return
	var max_y := (dashboard_y - 8.0) if dashboard_y > 0.0 else (get_viewport_rect().size.y - 230.0)
	if py + 62.0 > max_y:
		return
	var tracks: Dictionary = _snapshot.get("tracks", {}) if _snapshot.get("tracks") is Dictionary else {}
	var tgt_id := str(job.get("target_id", ""))
	var dest_id := str(job.get("dest_berth", ""))
	var reward_cr := int(job.get("reward_credits", 500))
	var credits_cr := int(_snapshot.get("credits", 0))
	var active_id := str(_snapshot.get("active_contract_id", "")) if _snapshot.get("active_contract_id") != null else ""
	var job_id := str(job.get("id", ""))
	var job_status := str(job.get("status", "AVAILABLE")).to_upper()
	var tether_state := str(_snapshot.get("tether_state", "FREE")).to_upper()
	var tether_tgt := str(_snapshot.get("tether_target", "")) if _snapshot.get("tether_target") != null else ""
	var tens_n := float(_snapshot.get("tether_tension_n", 0.0))
	var max_n := maxf(1.0, float(_snapshot.get("tether_max_n", 450.0)))
	var spool_m := str(_snapshot.get("tether_spool", "HOLD")).to_upper()
	var cargo_name := ReadoutLabels.contact_name(tgt_id) if not tgt_id.is_empty() else "CARGO"
	var dest_name := ReadoutLabels.contact_name(dest_id) if not dest_id.is_empty() else "BERTH"

	var line1 := ""
	var line2 := ""
	var line3 := ""
	var border_col := AMBER
	var bg_col := PANEL
	var col1 := AMBER
	var col2 := INK
	var col3 := TEAL

	if rej_v is Dictionary:
		var rej: Dictionary = rej_v
		var bad_berth := ReadoutLabels.contact_name(rej.get("berth_id", ""))
		var exp_berth := ReadoutLabels.contact_name(rej.get("expected_berth", dest_id))
		var cust_name := ReadoutLabels.contact_name(rej.get("custodian", _snapshot.get("ship_id", "SHIP")))
		line1 = "WRONG BERTH · CUSTODY: %s" % cust_name
		line2 = "%s refused %s" % [bad_berth, cargo_name]
		line3 = "Divert to %s (<=120m, <=1.5m/s)" % exp_berth
		border_col = ALERT_RED
		bg_col = Color(0.18, 0.04, 0.06, 0.94)
		col1 = WARNING
		col2 = INK
		col3 = AMBER
	elif rcp_v is Dictionary and (active_id.is_empty() or job_status == "COMPLETED"):
		var rcp: Dictionary = rcp_v
		var rcp_id := str(rcp.get("id", "RECEIPT"))
		var rcp_cust := ReadoutLabels.contact_name(rcp.get("custodian", dest_id))
		var rcp_rew := int(rcp.get("reward_credits", reward_cr))
		var rcp_peak := float(rcp.get("peak_load_n", 0.0))
		line1 = "RECEIPT %s · +%d cr" % [rcp_id, rcp_rew]
		line2 = "Custody: %s · %d cr" % [rcp_cust, credits_cr]
		line3 = "Peak load %.0f N · Issued once · [F9] Save" % rcp_peak
		border_col = EMERALD
		bg_col = Color(0.03, 0.12, 0.09, 0.94)
		col1 = EMERALD
		col2 = INK
		col3 = TEAL
	elif active_id == job_id and not active_id.is_empty():
		var attached := (tether_state == "ATTACHED" and (tether_tgt == tgt_id or tgt_id.is_empty()))
		if attached:
			var d_berth := -1.0
			var v_berth := 0.0
			if tracks.has(dest_id) and tracks[dest_id] is Dictionary and tracks[dest_id].get("position_m") is Array:
				var dtr: Dictionary = tracks[dest_id]
				var dp := _to_vec3(dtr.position_m)
				var dv := _to_vec3(dtr.get("velocity_mps", [0.0, 0.0, 0.0]))
				var cpos := ship_pos
				var cvel := ship_vel
				if tracks.has(tgt_id) and tracks[tgt_id] is Dictionary and tracks[tgt_id].get("position_m") is Array:
					cpos = _to_vec3(tracks[tgt_id].position_m)
					cvel = _to_vec3(tracks[tgt_id].get("velocity_mps", [0.0, 0.0, 0.0]))
				d_berth = (cpos - dp).length()
				v_berth = (cvel - dv).length()
			var high_load := tens_n >= max_n * 0.75
			line1 = "SALVAGE 3/4 · HAUL (%.0f/%.0f N)" % [tens_n, max_n]
			line2 = "%s -> %s%s" % [cargo_name, dest_name, (" · %.0fm" % d_berth) if d_berth >= 0.0 else ""]
			if d_berth >= 0.0 and d_berth <= 120.0:
				line3 = "IN COLLAR (%.1fm/s) · Slow <=1.5 or [F7] DELIVER" % v_berth
				border_col = EMERALD
				col3 = EMERALD
			else:
				line3 = "Winch %s [F6] · Avoid wrong berth · [F9] Save" % spool_m
				border_col = WARNING if high_load else AMBER
				col3 = WARNING if high_load else TEAL
			col1 = WARNING if high_load else AMBER
		else:
			var d_pod := -1.0
			var v_pod := 0.0
			var max_grapple_r := 85.0
			if tracks.has(tgt_id) and tracks[tgt_id] is Dictionary and tracks[tgt_id].get("position_m") is Array:
				var ptr: Dictionary = tracks[tgt_id]
				d_pod = (_to_vec3(ptr.position_m) - ship_pos).length()
				v_pod = (_to_vec3(ptr.get("velocity_mps", [0.0, 0.0, 0.0])) - ship_vel).length()
				max_grapple_r = ScaleRegistry.tether_attach_range_m(str(_snapshot.get("hull_id", "lab_courier")), tgt_id, ptr)
			var in_env := (d_pod >= 0.0 and d_pod <= max_grapple_r and v_pod <= 0.85)
			line1 = "SALVAGE 2/4 · GRAPPLE POD (+%d cr)" % reward_cr
			line2 = "%s · %s · %.2f m/s" % [cargo_name, ("%.0fm" % d_pod) if d_pod >= 0.0 else "—", v_pod]
			if in_env:
				line3 = "GRAPPLE READY — Select pod [Tab], press [T]"
				border_col = EMERALD
				col1 = EMERALD
				col3 = EMERALD
			else:
				line3 = "Close <=%.0fm & <=0.85m/s · [Tab] select · [T] grapple" % max_grapple_r
				border_col = TEAL
				col1 = TEAL
				col3 = AMBER
	else:
		line1 = "SALVAGE 1/4 · ACCEPT JOB (+%d cr)" % reward_cr
		line2 = "%s -> %s" % [cargo_name, dest_name]
		line3 = "Open Ops [F7] & click ACCEPT JOB"
		border_col = AMBER
		col1 = AMBER
		col3 = TEAL

	var inner_w := bw - 16.0
	var s1 := _fit_size(_mono, line1, 11 + (boost / 2), inner_w, 9)
	var s2 := _fit_size(_mono, line2, 10 + (boost / 2), inner_w, 9)
	var s3 := _fit_size(_mono, line3, 10 + (boost / 2), inner_w, 9)
	var m1 := _measure(_mono, line1, s1)
	var m2 := _measure(_mono, line2, s2)
	var m3 := _measure(_mono, line3, s3)
	var gap := 4.0
	var card_h := ceilf(maxf(62.0, float(m1.height) + float(m2.height) + float(m3.height) + gap * 2.0 + 14.0))
	if py + card_h > max_y:
		return
	var card_rect := Rect2(bx, py, bw, card_h)
	_round_panel(card_rect, bg_col, 7)
	var bc := _remap_color(border_col)
	draw_rect(card_rect, Color(bc.r, bc.g, bc.b, 0.88), false, 1.5)
	hud_rects["salvage_job_card"] = card_rect
	var y1 := py + 7.0 + float(m1.ascent)
	var y2 := py + 7.0 + float(m1.height) + gap + float(m2.ascent)
	var y3 := py + 7.0 + float(m1.height) + gap + float(m2.height) + gap + float(m3.ascent)
	_draw_exact(_mono, line1, Vector2(bx + 8.0, y1), s1, col1, inner_w)
	_draw_exact(_mono, line2, Vector2(bx + 8.0, y2), s2, col2, inner_w)
	_draw_exact(_mono, line3, Vector2(bx + 8.0, y3), s3, col3, inner_w)


func _draw_target_cpa(box: Rect2, ship_pos: Vector3, ship_vel: Vector3, tracks: Dictionary) -> void:
	var tid := selected_target_id
	if tid.is_empty() and bool(_snapshot.get("persistent_mode", false)) and _snapshot.get("selected_target_id") != null:
		tid = str(_snapshot.get("selected_target_id", ""))
	var ng_v: Variant = _snapshot.get("nav_guidance")
	var threats: Array = ng_v.get("cpa_threats", []) if (ng_v is Dictionary and ng_v.get("cpa_threats") is Array) else []
	var matched_cpa: Dictionary = {}
	if not tid.is_empty():
		for th in threats:
			if th is Dictionary and str(th.get("id", "")) == tid:
				matched_cpa = th
				break
	elif not threats.is_empty() and threats[0] is Dictionary:
		var top_th: Dictionary = threats[0]
		if str(top_th.get("risk", "")) == "CRITICAL":
			tid = str(top_th.get("id", ""))
			matched_cpa = top_th
	if tid.is_empty() or not tracks.has(tid):
		return
	var tr: Dictionary = tracks[tid]
	if tr.get("lost", false) or not (tr.get("position_m") is Array):
		return
	var tp := _to_vec3(tr.position_m)
	var tv := _to_vec3(tr.get("velocity_mps", [0.0, 0.0, 0.0]))
	var rel_p := tp - ship_pos
	var rel_v := tv - ship_vel
	var dist_m := float(matched_cpa.get("range_m", rel_p.length()))
	var v_rel := rel_v.length()
	var cls := float(matched_cpa.get("closing_mps", -rel_p.dot(rel_v) / maxf(1.0, dist_m)))
	var v2 := rel_v.length_squared()
	var t_cpa := float(matched_cpa.get("t_cpa_s", clampf(-rel_p.dot(rel_v) / maxf(1e-6, v2), 0.0, 300.0) if v2 > 0.01 else 0.0))
	var d_cpa := float(matched_cpa.get("cpa_m", (rel_p + rel_v * t_cpa).length()))
	var docked_here := str(_snapshot.get("dock_state", "FREE")) == "HARD_LATCH" and dist_m < 5.0
	var risk := "LOW" if docked_here else str(matched_cpa.get("risk", "CRITICAL" if (d_cpa <= 150.0 and t_cpa <= 60.0) else ("CAUTION" if d_cpa <= 400.0 else "LOW")))
	_round_panel(box, PANEL, 10)
	if docked_here:
		draw_rect(box, _remap_color(EMERALD), false, 1.2)
	elif risk == "CRITICAL":
		draw_rect(box, _remap_color(ALERT_RED), false, 1.5)
	hud_rects["contact_detail"] = box
	var col := WARNING if tr.get("hostile", false) else TEAL
	var line1: String
	var line2: String
	var line3: String
	var c3: Color
	if _training():
		line1 = "%s · %s" % [ReadoutLabels.text(tid), _fmt_dist_compact(dist_m)]
		line2 = "Relative %.1f · Closing %+.1f m/s" % [v_rel, cls]
		line3 = "Nearest pass %.0f m in %.0f s" % [d_cpa, t_cpa]
		c3 = WARNING if risk == "CRITICAL" else LAVENDER
	else:
		var tgt_disp := str(tr.get("name", "")) if (bool(_snapshot.get("persistent_mode", false)) and not str(tr.get("name", "")).is_empty()) else ReadoutLabels.contact_name(tid)
		line1 = "TGT %s · %s" % [tgt_disp, "%.1fkm" % (dist_m / 1000.0) if dist_m >= 1000.0 else "%.0fm" % dist_m]
		line2 = "VREL %.1fm/s · CLS %+.1fm/s" % [v_rel, cls]
		if docked_here:
			line3 = "DOCKED · HARD LATCH"
			c3 = EMERALD
		elif bool(_snapshot.get("persistent_mode", false)) and str(_snapshot.get("tether_state", "FREE")).to_upper() == "ATTACHED" and str(_snapshot.get("tether_target", "")) == tid:
			var t_tens := float(_snapshot.get("tether_tension_n", 0.0))
			var t_max := maxf(1.0, float(_snapshot.get("tether_max_n", 12000.0)))
			var t_sp := str(_snapshot.get("tether_spool", "HOLD")).to_upper()
			if bool(_snapshot.get("tether_deliver_ready", false)):
				line3 = "DELIVER TO BERTH · [Shift+T]"
				c3 = EMERALD
			else:
				line3 = "TETHERED · %.0f/%.0fN [%s]" % [t_tens, t_max, t_sp]
				c3 = ALERT_RED if (t_tens / t_max) >= 0.85 else (AMBER if (t_tens / t_max) >= 0.6 else EMERALD)
		elif bool(_snapshot.get("persistent_mode", false)) and str(tr.get("kind", "")) == "salvage":
			var salv_rdy := bool(tr.get("salvage_ready", false)) or (dist_m <= 120.0 and v_rel <= 2.0)
			var grap_rdy := bool(tr.get("grapple_ready", false)) or (dist_m <= 120.0 and v_rel <= 1.25)
			var alloy_kg := float(tr.get("alloy_kg", 0.0))
			var cargo_kg := float(tr.get("cargo_kg", 0.0))
			if salv_rdy and grap_rdy:
				line3 = "SALV [T] · TOW [Shift+T] (%.0fkg)" % (alloy_kg + cargo_kg)
				c3 = EMERALD
			elif salv_rdy:
				line3 = "SALVAGE READY · [T] (%.0fkg)" % (alloy_kg + cargo_kg)
				c3 = EMERALD
			else:
				line3 = "SALV [T] / TOW [Shift+T] <=120m"
				c3 = AMBER if dist_m <= 500.0 else TEAL
		elif bool(_snapshot.get("persistent_mode", false)) and str(tr.get("kind", "")) == "asteroid":
			var dep_surv := bool(tr.get("surveyed", false))
			var dep_depl := bool(tr.get("depleted", false))
			var dep_prdy := bool(tr.get("prospect_ready", false)) or dist_m <= 5000.0
			var dep_erdy := bool(tr.get("extract_ready", false)) or (dep_surv and not dep_depl and dist_m <= 250.0 and v_rel <= 3.0)
			if dep_depl:
				line3 = "ASTEROID DEPLETED"
				c3 = MUTED
			elif dep_erdy:
				var dep_rem := float(tr.get("remaining_kg", 0.0))
				line3 = "MINE LASER · [Shift+J] (%.0fkg)" % dep_rem
				c3 = EMERALD
			elif dep_surv:
				var dep_rem2 := float(tr.get("remaining_kg", 0.0))
				line3 = "CLOSE <=250m & <=3m/s [Shift+J] (%.0fkg)" % dep_rem2
				c3 = AMBER if dist_m <= 1000.0 else TEAL
			elif dep_prdy:
				line3 = "PROSPECT SCAN · [J] (0.6MJ)"
				c3 = AMBER
			else:
				line3 = "UNSURVEYED · PROSPECT <=5km [J]"
				c3 = TEAL
		elif bool(_snapshot.get("persistent_mode", false)) and not bool(tr.get("hostile", false)) and str(tr.get("kind", "")) == "ship" and dist_m <= 500.0:
			var umb_rdy := bool(tr.get("umbilical_ready", false)) or (dist_m <= 150.0 and v_rel <= 2.5)
			if umb_rdy:
				line3 = "UMBILICAL [F6] · TOW [T]"
				c3 = EMERALD
			else:
				line3 = "UMBILICAL <=150m [F6] / TOW [T]"
				c3 = AMBER if dist_m <= 250.0 else TEAL
		elif not bool(_snapshot.get("persistent_mode", false)) and not bool(tr.get("hostile", false)) and str(tr.get("kind", "")) in ["ship", "salvage"] and dist_m <= 500.0:
			var t_st := str(_snapshot.get("tether_state", "FREE")).to_upper()
			var t_tid := str(_snapshot.get("tether_target", "")) if _snapshot.get("tether_target") != null else ""
			var g_max := ScaleRegistry.tether_attach_range_m(str(_snapshot.get("hull_id", "lab_courier")), tid, tr)
			if t_st == "ATTACHED" and t_tid == tid:
				line3 = "TETHER ATTACHED · %.0f/%.0f N" % [float(_snapshot.get("tether_tension_n", 0.0)), float(_snapshot.get("tether_max_n", 450.0))]
				c3 = EMERALD
			elif dist_m <= g_max and v_rel <= 0.85:
				line3 = "GRAPPLE READY · PRESS [T]"
				c3 = EMERALD
			else:
				line3 = "WINCH <=%.0fm & <=0.85m/s [T]" % g_max
				c3 = AMBER if dist_m <= g_max else TEAL
		else:
			line3 = "CPA %.0fm %s%s" % [d_cpa, "IN %.0fs" % t_cpa if t_cpa > 0.5 else "(NOW)", " · RISK" if risk == "CRITICAL" else ""]
			c3 = ALERT_RED if risk == "CRITICAL" else (AMBER if risk == "CAUTION" else LAVENDER)
	var boost := _vp_boost(get_viewport_rect().size.x)
	var inner_w := box.size.x - 18.0
	var s1 := _fit_size(_mono, line1, 12 + boost, inner_w, 9)
	var s2 := _fit_size(_mono, line2, 11 + boost, inner_w, 9)
	var s3 := _fit_size(_mono, line3, 11 + boost, inner_w, 9)
	var m1 := _measure(_mono, line1, s1)
	var m2 := _measure(_mono, line2, s2)
	var m3 := _measure(_mono, line3, s3)
	var gap := 3.0
	var total_h := float(m1.height) + float(m2.height) + float(m3.height) + gap * 2.0
	var top_y := box.position.y + maxf(5.0, (box.size.y - total_h) * 0.5)
	_draw_exact(_mono, line1, Vector2(box.position.x + 9.0, top_y + float(m1.ascent)), s1, col, inner_w)
	_draw_exact(_mono, line2, Vector2(box.position.x + 9.0, top_y + float(m1.height) + gap + float(m2.ascent)), s2, INK, inner_w)
	_draw_exact(_mono, line3, Vector2(box.position.x + 9.0, top_y + float(m1.height) + float(m2.height) + gap * 2.0 + float(m3.ascent)), s3, c3, inner_w)


func _to_vec3(arr: Variant) -> Vector3:
	if arr is Array and arr.size() == 3:
		return Vector3(float(arr[0]), float(arr[1]), float(arr[2]))
	return Vector3.ZERO


func _sim_to_godot_vec(v: Vector3) -> Vector3:
	return Vector3(-v.y, v.z, -v.x)


func _dominant_gravity_source(pos: Vector3, gravs: Array) -> Dictionary:
	var best: Dictionary = {}
	var best_score := -1.0
	for g in gravs:
		if g is Dictionary:
			var mu := float(g.get("mu", 0.0))
			if mu <= 0.0:
				continue
			var gp := _to_vec3(g.get("position_m", [0.0, 0.0, 0.0]))
			var r := (pos - gp).length()
			if r <= float(g.get("soi_radius_m", 0.0)):
				var re := maxf(r, float(g.get("radius_m", 1.0)))
				var sc := mu / (re * re)
				if sc > best_score:
					best_score = sc
					best = g
	return best


func _draw_trajectory_arc(nose: Vector2, bounds: Rect2, gravs: Array) -> void:
	# Purely client-side visual trajectory predictor using public snapshot & static gravity_sources
	var pos := _to_vec3(_snapshot.get("position_m", [0.0, 0.0, 0.0]))
	var vel := _to_vec3(_snapshot.get("velocity_mps", [0.0, 0.0, 0.0]))
	var ref_vel := _to_vec3(_snapshot.get("beacon_velocity_mps", [0.0, 0.0, 0.0])) if orbit_frame == "TARGET_REL" else Vector3.ZERO
	var dt_pred := 6.0 if orbit_frame == "BODY_ORBIT" else 8.0
	var steps := 16 if orbit_frame == "BODY_ORBIT" else 6
	var frame_vel := vel - ref_vel
	var orbit_tag := ""
	if orbit_frame == "BODY_ORBIT":
		var dom := _dominant_gravity_source(pos, gravs)
		if not dom.is_empty():
			var gp := _to_vec3(dom.get("position_m", [0.0, 0.0, 0.0]))
			var mu := float(dom.get("mu", 0.0))
			var rv := pos - gp
			var r := maxf(rv.length(), float(dom.get("radius_m", 1.0)))
			var v_circ := sqrt(mu / r)
			var energy := 0.5 * vel.length_squared() - mu / r
			var h_sq := rv.cross(vel).length_squared()
			var ecc := sqrt(maxf(0.0, 1.0 + (2.0 * energy * h_sq) / (mu * mu)))
			var rad_s := float(dom.get("radius_m", 1.0))
			var alt_km := maxf(0.0, r - rad_s) / 1000.0
			if energy < -1e-6 and ecc < 0.999999:
				var sma := -mu / (2.0 * energy)
				var rp_km := (sma * (1.0 - ecc)) / 1000.0
				var ra_km := (sma * (1.0 + ecc)) / 1000.0
				orbit_tag = " · ALT %.1fkm · v %.1f/%.1f · PE %.1f AP %.1f" % [alt_km, vel.length(), v_circ, rp_km, ra_km]
			else:
				orbit_tag = " · ALT %.1fkm · v %.1f/%.1f · ESCAPE" % [alt_km, vel.length(), v_circ]
	var frame_disp := ReadoutLabels.text(orbit_frame)
	if orbit_frame == "TARGET_REL" and not str(_snapshot.get("velocity_frame", "")).is_empty():
		frame_disp = "%s (%s)" % [frame_disp, ReadoutLabels.text(_snapshot.get("velocity_frame", ""))]
	var fx := 258.0 if get_viewport_rect().size.x >= 1100.0 else 28.0
	if frame_vel.length_squared() < 0.04 and gravs.is_empty():
		_label("FRAME %s [O]%s" % [frame_disp, orbit_tag], Vector2(fx, 114), 10, LAVENDER, true)
		return
	var cur_p := pos
	var cur_v := vel
	var pts: PackedVector2Array = []
	for step_i in range(steps):
		var acc0 := _gravity_acc_at(cur_p, gravs)
		var p_next := cur_p + cur_v * dt_pred + 0.5 * acc0 * (dt_pred * dt_pred)
		var acc1 := _gravity_acc_at(p_next, gravs)
		cur_v += 0.5 * (acc0 + acc1) * dt_pred
		cur_p = p_next
		var disp_sim := (cur_p - ref_vel * (float(step_i + 1) * dt_pred)) - pos
		var disp_g := _sim_to_godot_vec(disp_sim)
		if disp_g.length_squared() > 1.0:
			var pr := _project_point(disp_g, bounds, nose)
			if not pr.behind:
				pts.push_back(pr.at)
				draw_circle(pr.at, 2.5, LAVENDER)
	if pts.size() >= 2:
		_line(Array(pts), Color(LAVENDER.r, LAVENDER.g, LAVENDER.b, 0.7), 1.3)
	var fx2 := 258.0 if get_viewport_rect().size.x >= 1100.0 else 28.0
	_label("FRAME %s [O]%s" % [frame_disp, orbit_tag], Vector2(fx2, 114), 10, LAVENDER, true)


func _gravity_acc_at(pos: Vector3, gravs: Array) -> Vector3:
	var acc := Vector3.ZERO
	for g in gravs:
		if g is Dictionary:
			var gp := _to_vec3(g.get("position_m", [0.0, 0.0, 0.0]))
			var rel_g := gp - pos
			var r := rel_g.length()
			var mu := float(g.get("mu", 0.0))
			if mu > 0.0 and r <= float(g.get("soi_radius_m", 0.0)) and r > 1.0:
				var re := maxf(r, float(g.get("radius_m", 1.0)))
				acc += rel_g * (mu / (re * re * r))
	return acc


func _project_point(rel_pos_g: Vector3, bounds: Rect2, center: Vector2) -> Dictionary:
	if camera == null:
		return {"at": center, "edge": false, "behind": false, "direction": Vector2.RIGHT}
	var cam_pos := camera.global_position if camera.is_inside_tree() else camera.position
	var from_cam := rel_pos_g - cam_pos
	if from_cam.length_squared() < 1e-6:
		return {"at": center, "edge": false, "behind": false, "direction": Vector2.RIGHT}
	return _project(from_cam, bounds, center)


const AFT_CONTINUOUS_SIN := 0.035 # ~2.0 deg continuous polar cap around exact aft (+Z), eliminating opposite-edge snap


func _project(direction: Vector3, bounds: Rect2, center: Vector2) -> Dictionary:
	if camera == null:
		return {"at": center, "edge": false, "behind": false, "exact_aft": false, "direction": Vector2.RIGHT}
	var norm := direction.normalized()
	var cam_pos := camera.global_position if camera.is_inside_tree() else camera.position
	var cam_basis := camera.global_transform.basis if camera.is_inside_tree() else Basis(camera.quaternion)
	var local_direction := cam_basis.inverse() * norm
	var projected: Vector2
	var behind := local_direction.z >= -0.001
	if behind:
		var tangent := Vector2(local_direction.x, -local_direction.y)
		var tan_len := tangent.length()
		if local_direction.z > 0.0 and tan_len < AFT_CONTINUOUS_SIN:
			if tan_len <= 1e-6:
				return {"at": center, "edge": false, "behind": true, "exact_aft": true, "direction": Vector2.DOWN}
			var dir_u := tangent / tan_len
			var sx := (bounds.end.x - center.x if dir_u.x >= 0.0 else center.x - bounds.position.x) / maxf(absf(dir_u.x), 0.001)
			var sy := (bounds.end.y - center.y if dir_u.y >= 0.0 else center.y - bounds.position.y) / maxf(absf(dir_u.y), 0.001)
			var edge_pt := center + dir_u * minf(sx, sy)
			var frac := clampf(tan_len / AFT_CONTINUOUS_SIN, 0.0, 1.0)
			return {"at": center.lerp(edge_pt, frac), "edge": false, "behind": true, "exact_aft": true, "direction": dir_u}
		if tan_len <= 1e-6:
			tangent = Vector2.DOWN
		projected = center + tangent.normalized() * bounds.size.length()
	else:
		projected = camera.unproject_position(cam_pos + norm * 1000.0)
	var offset := projected - center
	var edge := not bounds.has_point(projected)
	if edge:
		var scale_x := (bounds.end.x - center.x if offset.x >= 0 else center.x - bounds.position.x) / maxf(absf(offset.x), 0.001)
		var scale_y := (bounds.end.y - center.y if offset.y >= 0 else center.y - bounds.position.y) / maxf(absf(offset.y), 0.001)
		projected = center + offset * minf(scale_x, scale_y)
	return {"at": projected, "edge": edge, "behind": behind, "exact_aft": false, "direction": offset.normalized()}


func _marker(marker: Dictionary, color: Color, caption: String, velocity: bool, style: String = "", locked: bool = false) -> void:
	if not marker.has("at"):
		return
	var at: Vector2 = marker.get("at", Vector2.ZERO)
	var size := 12.0 if velocity else 20.0
	var rcol := _remap_color(color)
	var effective_style := style if not style.is_empty() else ("prograde" if velocity else "target")
	if bool(marker.get("edge", false)):
		var tip: Vector2 = marker.get("direction", Vector2.RIGHT) * 8.0
		var flank := tip.orthogonal()
		_line([at - tip + flank, at + tip, at - tip - flank], color, 2.0)
	elif bool(marker.get("exact_aft", false)):
		# Distinctive dead-aft polar-cap reticle (never mistaken for a forward target!)
		var d := size * 0.72
		_line([at + Vector2(0, -d), at + Vector2(d, 0), at + Vector2(0, d), at + Vector2(-d, 0), at + Vector2(0, -d)], color, 1.6)
		draw_line(at + Vector2(-d * 0.65, -d * 0.65), at + Vector2(d * 0.65, d * 0.65), rcol, 1.4, true)
		draw_line(at + Vector2(-d * 0.65, d * 0.65), at + Vector2(d * 0.65, -d * 0.65), rcol, 1.4, true)
	elif effective_style == "retrograde":
		# Canonical ADR-050 Retrograde symbol: Coral circle + internal diagonal X crosshairs + 3 outer fins
		draw_arc(at, size, 0, TAU, 32, rcol, 1.9, true)
		var x_arm := size * 0.68
		draw_line(at + Vector2(-x_arm, -x_arm), at + Vector2(x_arm, x_arm), rcol, 1.8, true)
		draw_line(at + Vector2(-x_arm, x_arm), at + Vector2(x_arm, -x_arm), rcol, 1.8, true)
		draw_line(at - Vector2(23, 0), at - Vector2(12, 0), rcol, 1.6, true)
		draw_line(at + Vector2(12, 0), at + Vector2(23, 0), rcol, 1.6, true)
		draw_line(at - Vector2(0, 12), at - Vector2(0, 19), rcol, 1.6, true)
		if locked:
			# Emerald alignment lock ring (< 3 deg)
			var lcol := _remap_color(EMERALD)
			draw_arc(at, size + 14.0, 0, TAU, 36, lcol, 2.0, true)
			draw_line(at + Vector2(0, -(size + 18.0)), at + Vector2(0, -(size + 11.0)), lcol, 1.6, true)
			draw_line(at + Vector2(0, size + 11.0), at + Vector2(0, size + 18.0), lcol, 1.6, true)
	elif velocity:
		draw_arc(at, size, 0, TAU, 32, rcol, 1.7, true)
		draw_line(at - Vector2(23, 0), at - Vector2(12, 0), rcol, 1.5, true)
		draw_line(at + Vector2(12, 0), at + Vector2(23, 0), rcol, 1.5, true)
		draw_line(at - Vector2(0, 12), at - Vector2(0, 19), rcol, 1.5, true)
	else:
		_line([at - Vector2(size, 0), at - Vector2(0, size), at + Vector2(size, 0),
			at + Vector2(0, size), at - Vector2(size, 0)], color, 1.4)
	var label_text := caption + ((" · behind" if _training() else " · AFT") if marker.behind else "")
	var eff_sz := _scaled_size(12)
	var lm := _measure(_mono, label_text, eff_sz)
	var pad_x := 4.0
	var box_w := ceilf(float(lm.width) + pad_x * 2.0)
	var box_h := ceilf(maxf(16.0, float(lm.height) + 4.0))
	var box_x := (at.x - box_w - 20.0) if velocity else (at.x + 20.0)
	var box_y := at.y - box_h * 0.5
	if bool(marker.get("exact_aft", false)):
		# Clear center-right radial thermal pill (310K) so exact-aft markers never collide with gauges
		box_y = at.y + 18.0
	if effective_style == "retrograde" and locked and not marker.edge and not marker.behind:
		box_x = at.x - box_w * 0.5
		box_y = at.y - (size + 18.0 + box_h)
	var vp_w := get_viewport_rect().size.x
	if box_x + box_w > vp_w - 35.0:
		box_x = at.x - box_w - 20.0
	if box_x < 35.0:
		box_x = at.x + 20.0
	box_x = clampf(box_x, 20.0, maxf(20.0, vp_w - box_w - 20.0))
	var ml: Array = hud_rects.get("marker_labels", [])
	var vp_h := get_viewport_rect().size.y
	var safe_top := _marker_safe_bounds.position.y if _marker_safe_bounds.has_area() else 70.0
	var safe_bottom := (_marker_safe_bounds.end.y - box_h) if _marker_safe_bounds.has_area() else maxf(70.0, vp_h - box_h - 60.0)
	safe_bottom = maxf(safe_top, safe_bottom)
	box_y = clampf(box_y, safe_top, safe_bottom)
	var box_rect := Rect2(box_x, box_y, box_w, box_h)
	var nudged := false
	var step_y := box_h + 4.0
	var prefer_up := (safe_bottom - box_y) < (step_y * 2.0)
	for attempt in range(10):
		var hit_existing := false
		for prev_r in ml:
			if prev_r is Rect2 and box_rect.grow(2.0).intersects(prev_r as Rect2):
				hit_existing = true
				break
		if not hit_existing:
			break
		var first_dir := -1.0 if prefer_up else 1.0
		var dir_sign := first_dir if (attempt % 2 == 0) else -first_dir
		var ring := float((attempt / 2) + 1)
		var try_y := clampf(box_y + dir_sign * ring * step_y, safe_top, safe_bottom)
		box_rect = Rect2(box_x, try_y, box_w, box_h)
		nudged = true
	if _training() and style == "prograde":
		lesson_markers["prograde_retro"] = Rect2(at - Vector2(24, 24), Vector2(48, 48)).merge(box_rect)
	var cap_col := EMERALD if (effective_style == "retrograde" and locked and not marker.edge and not marker.behind) else color
	if nudged:
		var anchor_x := box_rect.position.x if box_rect.position.x > at.x else box_rect.end.x
		var anchor_y := box_rect.position.y + box_rect.size.y * 0.5
		draw_line(at, Vector2(anchor_x, anchor_y), Color(rcol.r, rcol.g, rcol.b, 0.45), 1.0, true)
	_round_panel(box_rect, PANEL, 4)
	_draw_exact(_mono, label_text, Vector2(box_rect.position.x + pad_x, _baseline_in_rect(box_rect, lm)), eff_sz, cap_col)
	ml.push_back(box_rect)
	hud_rects["marker_labels"] = ml


func _drive_panel(at: Vector2, width: float) -> void:
	_panel(at, width, "MAIN DRIVE", AMBER)
	var delivered: float = _snapshot.get("delivered", 0.0)
	var requested: float = _snapshot.get("requested", 0.0)
	var available: float = _snapshot.get("available", 0.0)
	var pct_txt := _value("delivered", "%3.0f%%", delivered * 100)
	var pct_sz := mini(_scaled_size(42), 46)
	var pct_m := _measure(_mono, pct_txt, pct_sz)
	_draw_exact(_mono, pct_txt, Vector2(at.x + 16.0, at.y + 38.0 + float(pct_m.ascent)), pct_sz, INK)
	var sub_sz := mini(_scaled_size(11), 13)
	var sub_m := _measure(_mono, "DELIVERED", sub_sz)
	var sub_y := minf(at.y + 104.0, maxf(at.y + 38.0 + float(pct_m.height) + 2.0 + float(sub_m.ascent), at.y + 98.0))
	_draw_exact(_mono, "DELIVERED", Vector2(at.x + 17.0, sub_y), sub_sz, MUTED)
	var newt_txt := "%s N" % _value("delivered_n", "%5.1f", _snapshot.get("delivered_n", 0))
	var newt_sz := _fit_size(_mono, newt_txt, 18, width * 0.42, 13)
	_draw_exact(_mono, newt_txt, at + Vector2(width * 0.54, 66), newt_sz, AMBER, width * 0.42)
	var want_txt := "%s WANTED  /  %s CAP" % [_value("requested", "%.0f%%", requested * 100), _value("available", "%.0f%%", available * 100)]
	var want_sz := mini(_fit_size(_mono, want_txt, 11, width * 0.54, 9), 13)
	_draw_exact(_mono, want_txt, Vector2(at.x + width * 0.43, sub_y), want_sz, MUTED, width * 0.54)
	var bar := Rect2(at.x + 17, at.y + 114, width - 34, 7)
	_round_panel(bar, APERTURE, 3)
	if delivered > 0:
		_round_panel(Rect2(bar.position, Vector2(bar.size.x * delivered, bar.size.y)), AMBER, 3)
	if requested > 0:
		var wanted_x := bar.position.x + bar.size.x * requested
		draw_line(Vector2(wanted_x, bar.position.y - 4), Vector2(wanted_x, bar.end.y + 4), INK, 2.0)
	var cap_x := bar.position.x + bar.size.x * available
	draw_line(Vector2(cap_x, bar.position.y - 2), Vector2(cap_x, bar.end.y + 2), LAVENDER, 1.5)
	var reason := "AWAITING TELEMETRY"
	if not _snapshot.is_empty():
		var mapped_reasons := PackedStringArray()
		for raw_r in _snapshot.get("reasons", []):
			var r_key := str(raw_r).to_lower()
			match r_key:
				"thermal_trip":
					mapped_reasons.push_back("THERMAL TRIP · COOL <550K (ENG)")
				"bank_limited":
					mapped_reasons.push_back("BANK B ISO · 50% CAP (ENG)")
				"thermal_derate":
					mapped_reasons.push_back("HOT DRIVE · THRUST DERATED")
				"power_limited":
					mapped_reasons.push_back("BUS CAP (ENG)")
				"reactor_limited":
					mapped_reasons.push_back("REACTOR CAP (ENG)")
				_:
					mapped_reasons.push_back(ReadoutLabels.reason_label(r_key).to_upper())
		reason = " · ".join(mapped_reasons)
		if reason.is_empty():
			reason = "OUTPUT AVAILABLE" if bool(_snapshot.get("armed", false)) else "DRIVE CUT"
	var r_sz := _fit_size(_mono, reason, 13, width - 34.0, 10)
	var r_m := _measure(_mono, reason, r_sz)
	_draw_exact(_mono, reason, Vector2(at.x + 17.0, at.y + 128.0 + float(r_m.ascent)), r_sz, WARNING if delivered + 0.001 < requested or _snapshot.get("thermal_trip", false) else AMBER, width - 34.0)
	if _snapshot.get("v", 1) >= 2:
		var temp_k: float = _snapshot.get("drive_temp_k", 300.0)
		var rate_ks: float = float(_snapshot.get("drive_temp_rate_ks", 0.0))
		var rate_s := ("(%+.1f/s)" % rate_ks) if absf(rate_ks) >= 0.05 else ""
		var stress: float = float(_snapshot.get("crew_stress", 0.0))
		var g_loc: bool = bool(_snapshot.get("g_loc_active", false))
		var temp_col := WARNING if (g_loc or stress >= 0.75 or temp_k >= _snapshot.get("t_warn_k", 650.0)) else (AMBER if (stress >= 0.50 or rate_ks > 3.0) else MUTED)
		var g_val: float = _snapshot.get("accel_g", 0.0)
		var rad_s := "" if _snapshot.get("radiator_deployed", true) else " RAD:RET"
		var stress_s := " G-LOC" if g_loc else (" STR %.0f%%" % [stress * 100.0] if stress >= 0.15 else "")
		var fuel_txt := "FUEL %.0fkg (dV %.0f) %.0fK%s%s %.2fG%s BUS %.0f%%" % [
			_snapshot.get("main_fuel_kg", 0.0),
			_snapshot.get("remaining_dv_mps", 0.0),
			temp_k,
			rate_s,
			rad_s,
			g_val,
			stress_s,
			_snapshot.get("reactor_cap", 1.0) * 100.0,
		]
		var f_sz := _fit_size(_mono, fuel_txt, 10, width - 34.0, 9)
		_draw_exact(_mono, fuel_txt, at + Vector2(17, 174), f_sz, temp_col, width - 34.0)
	else:
		var rcs_disp := "UNLIM" if bool(_snapshot.get("unlimited_rcs", false)) else ("%s s" % _value("rcs_s", "%.1f", _snapshot.get("rcs_s", 0)))
		var v1_txt := "DRIVE %s s    RCS %s" % [_value("drive_s", "%.1f", _snapshot.get("drive_s", 0)), rcs_disp]
		var v1_sz := _fit_size(_mono, v1_txt, 13, width - 34.0, 10)
		_draw_exact(_mono, v1_txt, at + Vector2(17, 174), v1_sz, MUTED, width - 34.0)


func _motion_panel(at: Vector2, width: float) -> void:
	_panel(at, width, "BEACON APPROACH", TEAL)
	var range_m: float = _snapshot.get("range_m", 0.0)
	var range_value := "—" if _snapshot.is_empty() else "%.2f km" % (range_m / 1000.0) if range_m >= 1000.0 else "%.1f m" % range_m
	var timing := ArrivalTiming.readings(_snapshot, bool(_local.get("online", false)) and not bool(_local.get("stale", true)))
	var max_w := width - 34.0
	if timing.eligible:
		var rng_sz := mini(_fit_size(_mono, range_value, 29, max_w, 20), 27)
		var rng_m := _measure(_mono, range_value, rng_sz)
		var ry := at.y + 34.0 + float(rng_m.ascent)
		_draw_exact(_mono, range_value, Vector2(at.x + 16.0, ry), rng_sz, INK, max_w)
		var t_top := at.y + 34.0 + float(rng_m.height) + 2.0
		var s_c := mini(_fit_size(_mono, timing.coast, 10, max_w, 9), 11)
		var s_p := mini(_fit_size(_mono, timing.plan, 10, max_w, 9), 11)
		var s_a := mini(_fit_size(_mono, timing.action, 10, max_w, 9), 11)
		var m_c := _measure(_mono, timing.coast, s_c)
		var m_p := _measure(_mono, timing.plan, s_p)
		var m_a := _measure(_mono, timing.action, s_a)
		var line_h := maxf(float(m_c.height), maxf(float(m_p.height), float(m_a.height)))
		var step := maxf(line_h + 1.0, (at.y + 118.0 - t_top) / 3.0)
		_draw_exact(_mono, timing.coast, Vector2(at.x + 17.0, t_top + float(m_c.ascent)), s_c, TEAL, max_w)
		_draw_exact(_mono, timing.plan, Vector2(at.x + 17.0, t_top + step + float(m_p.ascent)), s_p, MUTED, max_w)
		_draw_exact(_mono, timing.action, Vector2(at.x + 17.0, t_top + step * 2.0 + float(m_a.ascent)), s_a, AMBER, max_w)
		hud_rects["motion_timing_lines"] = [
			Rect2(at.x + 17.0, t_top, minf(float(m_c.width), max_w), float(m_c.height)),
			Rect2(at.x + 17.0, t_top + step, minf(float(m_p.width), max_w), float(m_p.height)),
			Rect2(at.x + 17.0, t_top + step * 2.0, minf(float(m_a.width), max_w), float(m_a.height)),
		]
	else:
		var rng_sz := mini(_fit_size(_mono, range_value, 39, max_w, 22), 44)
		var rng_m := _measure(_mono, range_value, rng_sz)
		_draw_exact(_mono, range_value, Vector2(at.x + 16.0, at.y + 38.0 + float(rng_m.ascent)), rng_sz, INK, max_w)
		var rl_sz := mini(_scaled_size(11), 13)
		_draw_exact(_mono, "RANGE", at + Vector2(17, 102), rl_sz, MUTED)
	var lbl_sz := mini(_scaled_size(11), 13)
	var lbl_m := _measure(_mono, "RELATIVE SPEED", lbl_sz)
	var lbl_top := at.y + 121.0
	var lbl_y := lbl_top + float(lbl_m.ascent)
	_draw_exact(_mono, "RELATIVE SPEED", Vector2(at.x + 17.0, lbl_y), lbl_sz, MUTED, width * 0.46)
	_draw_exact(_mono, "CLOSING RATE", Vector2(at.x + width * 0.53, lbl_y), lbl_sz, MUTED, width * 0.43)
	hud_rects["motion_speed_lbl"] = Rect2(at.x + 17.0, lbl_top, width - 34.0, float(lbl_m.height))
	var closing_mps: float = float(_snapshot.get("closing_mps", 0.0))
	var spd_txt := _value("speed_mps", "%.2f m/s", _snapshot.get("speed_mps", 0))
	var cls_txt := _value("closing_mps", "%+.2f m/s", closing_mps)
	var val_sz := mini(mini(_fit_size(_mono, spd_txt, 20, width * 0.46, 13), _fit_size(_mono, cls_txt, 20, width * 0.43, 13)), 22)
	var val_m := _measure(_mono, spd_txt, val_sz)
	var val_y := at.y + 135.0 + float(val_m.ascent)
	_draw_exact(_mono, spd_txt, Vector2(at.x + 16.0, val_y), val_sz, TEAL, width * 0.46)
	_draw_exact(_mono, cls_txt, Vector2(at.x + width * 0.53, val_y), val_sz, AMBER, width * 0.43)
	var dock_state := str(_snapshot.get("dock_state", "FREE"))
	var tether_state := str(_snapshot.get("tether_state", "FREE"))
	var berth_id: Variant = _snapshot.get("berth_id")
	var foot_txt := "+ CLOSING  /  − OPENING"
	var foot_col := MUTED
	var foot_base := 10
	if tether_state != "FREE":
		foot_txt = "TETHER %s  ·  TENS %.0f / %.0f N" % [
			tether_state, float(_snapshot.get("tether_tension_n", 0.0)), float(_snapshot.get("tether_max_n", 450.0)),
		]
		foot_col = AMBER if tether_state == "ATTACHED" else WARNING
	elif _snapshot.get("active_service") is Dictionary:
		var svc: Dictionary = _snapshot.active_service
		foot_txt = "SERVICE %s (%ds) · HARD LATCH" % [
			str(svc.get("kind", "")).to_upper(), int(ceili(float(svc.get("ticks_left", 0)) / 60.0)),
		]
		foot_col = TEAL
	elif berth_id != null and (range_m <= 150.0 or dock_state != "FREE"):
		var dm: Dictionary = _snapshot.get("dock_metrics", {})
		var ok := bool(dm.get("corridor_ok", false))
		foot_txt = "DOCK %s · LAT %.2fm · ANG %.1f°" % [
			dock_state, float(dm.get("lateral_m", 0.0)), float(dm.get("angle_deg", 0.0)),
		]
		foot_col = TEAL if ok or dock_state == "HARD_LATCH" else AMBER
	elif _snapshot.get("v", 1) >= 2 and closing_mps > 2.0 and dock_state != "HARD_LATCH":
		# Sprint 46 (ADR-050): Prefer Python authoritative nav_guidance braking kinematics (live mass/thermal/flip time)
		var ng_v: Variant = _snapshot.get("nav_guidance")
		var d_stop := 0.0
		var margin := 0.0
		var t_flip := 0.0
		var b_state := ""
		if ng_v is Dictionary and ng_v.get("d_stop_m") != null:
			d_stop = float(ng_v.get("d_stop_m", 0.0))
			margin = float(ng_v.get("brake_margin_m", range_m - d_stop))
			t_flip = float(ng_v.get("t_flip_s", 0.0))
			b_state = str(ng_v.get("brake_state", ""))
		else:
			var mass_kg := maxf(float(_snapshot.get("mass_kg", 1000.0)), 1.0)
			var max_n := float(_snapshot.get("main_max_n", 420.0))
			var a_brake := maxf(max_n / mass_kg, 0.05)
			d_stop = (closing_mps * closing_mps) / (2.0 * a_brake)
			margin = range_m - d_stop
		foot_base = 11
		if b_state == "OVERSHOOT" or margin < 0.0:
			foot_txt = "STOP %.0fm · OVERSHOOT %+.0fm · FLIP!" % [d_stop, margin]
			foot_col = ALERT_RED
		elif b_state in ["FLIP_NOW", "BURN_NOW"] or range_m <= d_stop * 1.18:
			foot_txt = "STOP %.0fm · MRG %+.0fm · FLIP %.1fs!" % [d_stop, margin, t_flip]
			foot_col = WARNING
		else:
			foot_txt = "STOP %.0fm · MRG %+.0fm · FLIP %.1fs" % [d_stop, margin, t_flip]
			foot_col = AMBER if range_m <= d_stop * 1.6 else EMERALD
	elif _snapshot.get("active_contract_id") != null:
		foot_txt = "CONTRACT: %s · CRUISE %dx" % [
			ReadoutLabels.text(_snapshot.get("active_contract_id", "")), int(_snapshot.get("cruise_rate", 1)),
		]
		foot_col = AMBER if int(_snapshot.get("cruise_rate", 1)) > 1 else LAVENDER
	elif _snapshot.get("salvage_receipt") is Dictionary:
		var rcp_f: Dictionary = _snapshot.salvage_receipt
		foot_txt = "RECEIPT %s · CREDITS %d cr" % [str(rcp_f.get("id", "")), int(_snapshot.get("credits", 0))]
		foot_col = EMERALD
	var foot_sz := mini(_fit_size(_mono, foot_txt, foot_base, max_w, 9), 13)
	_draw_exact(_mono, foot_txt, at + Vector2(17, 174), foot_sz, foot_col, max_w)


func _tutorial_stage() -> Dictionary:
	if _local.get("stale", false) or not _local.get("online", true):
		return {"step": "1/5", "keys": [], "hotas": "Hands clear", "text": "Wait for live readings before flying."}
	if _local.get("shipos", false):
		return {"step": "1/5", "keys": ["F1"], "hotas": "", "text": "Close ShipOS to return to the flight controls."}
	if _local.get("cut_pending", false):
		return {"step": "2/5", "keys": [], "hotas": "Throttle idle", "text": "Wait for the drive to cut. Release the controls."}
	if _snapshot.get("owner") == null:
		return {"step": "1/5", "keys": ["ENTER"], "hotas": "Centre sticks", "text": "Take the helm. Look for ‘Helm is yours’."}
	if _snapshot.has("held_seats") and "helm" not in _snapshot.held_seats:
		return {"step": "1/5", "keys": [], "hotas": "Hands clear", "text": "Another pilot has the helm. Wait for release."}
	if not _snapshot.get("armed", false):
		if not _snapshot.get("neutral_ready", false) or not _local.get("neutral", true):
			return {"step": "2/5", "keys": [], "hotas": "Throttle idle", "text": "Release the flight controls. Wait for the arm prompt."}
		return {"step": "2/5", "keys": ["ENTER"], "hotas": "Throttle idle", "text": "Arm the drive. Look for ‘Drive armed’."}
	var distance := float(_snapshot.get("range_m", 600.0))
	var speed := float(_snapshot.get("speed_mps", 0.0))
	var closing := float(_snapshot.get("closing_mps", 0.0))
	if distance <= 25.0 and speed < 0.5:
		return {"step": "5/5", "keys": ["0"], "hotas": "Throttle idle", "text": "Hold here for 2 s. Wait for Approach Complete."}
	if _snapshot.get("assist_mode") == "GOTO_TARGET":
		return {"step": "4/5", "keys": ["X"], "hotas": "Hands clear", "text": "Assist is flying the approach. Press X to take over."}
	if _snapshot.get("assist_mode", "MANUAL") != "MANUAL":
		return {"step": "4/5", "keys": ["X"], "hotas": "Hands clear", "text": "%s assist is on. Press X to take over." % ReadoutLabels.text(_snapshot.assist_mode)}
	if distance > 25.0 and speed < 0.5:
		return {"step": "3/5", "keys": ["G"], "hotas": "Or fly manually", "text": "Start the beacon approach. Watch the range fall."}
	if closing < -0.1:
		return {"step": "4/5", "keys": ["0", "G"], "hotas": "Throttle idle", "text": "Range is growing. Idle the drive and approach again."}
	return {"step": "4/5", "keys": ["0", "B"], "hotas": "Watch relative speed", "text": "Idle, turn against travel, then brake. Stop within 25 m."}


func _tutorial_hint() -> String:
	var st := _tutorial_stage()
	return "TUTORIAL %s: %s" % [str(st["step"]), str(st["text"])]


func _draw_tutorial_callout(width: float) -> void:
	var st := _tutorial_stage()
	var keys: Array = st["keys"]
	var pulse := 0.5 + 0.5 * sin(float(Time.get_ticks_msec()) * 0.005)
	var step_txt := "STEP %s" % str(st["step"])
	var main_txt := str(st["text"])
	var hotas_txt := str(st["hotas"]) if _local.get("source") == "HOTAS" else ""

	var dock_r: Rect2 = _local.get("cic_dock_rect", Rect2())
	var by := maxf(98.0, (dock_r.end.y + 8.0) if dock_r.has_area() else 98.0)
	var left_lim := 24.0
	var right_lim := width - 24.0
	var nav_r: Rect2 = _local.get("helm_nav_rect", Rect2())
	if nav_r.has_area() and nav_r.position.y <= by + 44.0:
		left_lim = maxf(left_lim, nav_r.end.x + 10.0)
	var plot_r: Rect2 = _local.get("helm_plot_rect", Rect2())
	if plot_r.has_area() and plot_r.position.y <= by + 44.0:
		right_lim = minf(right_lim, plot_r.position.x - 10.0)
	var pip_r: Rect2 = _local.get("orientation_inset_rect", Rect2())
	if pip_r.has_area() and pip_r.position.y <= by + 44.0:
		if pip_r.position.x > width * 0.5:
			right_lim = minf(right_lim, pip_r.position.x - 10.0)
		else:
			left_lim = maxf(left_lim, pip_r.end.x + 10.0)
	var max_pill_w := maxf(320.0, right_lim - left_lim)

	var step_sz := _scaled_size(10)
	var key_sz := _scaled_size(10)
	var main_sz := _scaled_size(11)
	var hotas_sz := _scaled_size(10)
	var step_m: Dictionary
	var main_m: Dictionary
	var hotas_m: Dictionary
	var key_ms: Array[Dictionary] = []
	var pill_w := 0.0
	var step_w := 0.0
	var hw := 0.0
	var max_h := 0.0

	while true:
		step_m = _measure(_mono, step_txt, step_sz)
		main_m = _measure(_mono, main_txt, main_sz)
		hotas_m = _measure(_mono, hotas_txt, hotas_sz) if not hotas_txt.is_empty() else {"width": 0.0, "height": 0.0, "ascent": 0.0, "descent": 0.0}
		key_ms.clear()
		max_h = maxf(float(step_m.height), maxf(float(main_m.height), float(hotas_m.height)))
		step_w = ceilf(maxf(50.0, float(step_m.width) + 12.0))
		pill_w = 10.0 + step_w + 8.0
		for k in keys:
			var km := _measure(_mono, str(k), key_sz)
			key_ms.push_back(km)
			max_h = maxf(max_h, float(km.height))
			pill_w += ceilf(float(km.width) + 12.0) + 6.0
		pill_w += 2.0 + float(main_m.width) + 12.0
		hw = 0.0
		if not hotas_txt.is_empty():
			hw = ceilf(float(hotas_m.width) + 12.0)
			pill_w += 12.0 + hw
		pill_w = ceilf(pill_w)
		if pill_w <= max_pill_w or (main_sz <= 10 and step_sz <= 9):
			break
		if main_sz > 10:
			main_sz -= 1
		if step_sz > 9:
			step_sz -= 1
		if key_sz > 9:
			key_sz -= 1
		if hotas_sz > 9:
			hotas_sz -= 1

	var inner_h := ceilf(maxf(20.0, max_h + 6.0))
	var box_h := ceilf(maxf(30.0, inner_h + 10.0))
	var bx := clampf(width * 0.5 - pill_w * 0.5, left_lim, maxf(left_lim, right_lim - pill_w))
	var box := Rect2(bx, by, minf(pill_w, max_pill_w), box_h)
	_round_panel(box, PANEL, 8)
	var border_col := _remap_color(AMBER).lerp(_remap_color(TEAL), pulse * 0.55)
	draw_rect(box, border_col, false, 1.5)

	var inner_y := by + (box_h - inner_h) * 0.5
	var x := bx + 10.0
	var parts: Array[Rect2] = []
	var step_rect := Rect2(x, inner_y, step_w, inner_h)
	_round_panel(step_rect, Color(0.14, 0.24, 0.36, 0.92), 4)
	_draw_exact(_mono, step_txt, Vector2(step_rect.position.x + (step_w - float(step_m.width)) * 0.5, _baseline_in_rect(step_rect, step_m)), step_sz, TEAL)
	parts.push_back(step_rect)
	x += step_w + 8.0
	for idx_k in range(keys.size()):
		var kt := str(keys[idx_k])
		var km := key_ms[idx_k]
		var kw := ceilf(float(km.width) + 12.0)
		var krect := Rect2(x, inner_y, kw, inner_h)
		_round_panel(krect, Color(0.24, 0.18, 0.10, 0.95), 4)
		draw_rect(krect, _remap_color(AMBER), false, 1.0)
		_draw_exact(_mono, kt, Vector2(krect.position.x + (kw - float(km.width)) * 0.5, _baseline_in_rect(krect, km)), key_sz, AMBER)
		parts.push_back(krect)
		x += kw + 6.0
	var main_avail := maxf(40.0, box.end.x - (x + 2.0) - (hw + 24.0 if hw > 0.0 else 10.0))
	var main_rect := Rect2(x + 2.0, inner_y, minf(float(main_m.width), main_avail), inner_h)
	_draw_exact(_mono, main_txt, Vector2(main_rect.position.x, _baseline_in_rect(box, main_m)), main_sz, INK, main_avail)
	parts.push_back(main_rect)
	if not hotas_txt.is_empty():
		x = main_rect.end.x + 12.0
		var hrect := Rect2(x, inner_y, hw, inner_h)
		_round_panel(hrect, Color(0.12, 0.14, 0.28, 0.92), 4)
		_draw_exact(_mono, hotas_txt, Vector2(hrect.position.x + (hw - float(hotas_m.width)) * 0.5, _baseline_in_rect(hrect, hotas_m)), hotas_sz, LAVENDER)
		parts.push_back(hrect)
	hud_rects["tutorial_callout"] = box
	hud_rects["tutorial_parts"] = parts
	hud_rects["critical_prompt"] = box


func _lesson_line(text: String, pos: Vector2, max_width: float, points: int, color: Color) -> void:
	# Keep the instruction intact on the narrow rail, including at larger UI scales.
	var sz := _fit_size(_mono, text, points, max_width, 11)
	draw_string(_mono, pos, text, HORIZONTAL_ALIGNMENT_LEFT, max_width, sz, _remap_color(color))


func _shakedown_strip_metrics(width: float, shk: Dictionary) -> Dictionary:
	var lesson: Dictionary = _local.get("lesson", {})
	var detail := str(shk.get("progress_detail", ""))
	var guide: Dictionary = shk.get("guide", {})
	var action := str(lesson.get("action", guide.get("action_hotas" if _local.get("source") == "HOTAS" else "action_kb", "")))
	var feedback := str(_local.get("lesson_feedback", ""))
	var coach: Variant = shk.get("coaching")
	if feedback.is_empty() and not lesson.get("blocked", false) and coach is Dictionary and coach.get("severity") in ["WARNING", "CAUTION"] and _snapshot.get("assist_mode") != "KILL_VELOCITY":
		feedback = str(coach.get("text", ""))
	if lesson.get("blocked", false):
		detail = str(lesson.get("check", ""))
	var count := int(shk.get("gate_count", 12))
	var index := int(shk.get("gate_index", 0))
	var title := "Lesson %d of %d  ·  %s" % [index + 1, count, str(shk.get("gate_title", ""))]
	var sub_txt := feedback if not feedback.is_empty() else detail

	var strip_w := clampf(width - 660.0, 560.0, 740.0)
	var left := (width - strip_w) * 0.5
	var inset: Rect2 = _local.get("orientation_inset_rect", Rect2())
	if inset.has_area() and inset.position.x < left and inset.end.y > 96.0:
		var shift := maxf(0.0, inset.end.x + 10.0 - left)
		left += shift
		strip_w -= shift
	var dock_r: Rect2 = _local.get("cic_dock_rect", Rect2())
	var top_y := maxf(96.0, (dock_r.end.y + 6.0) if dock_r.has_area() else 96.0)
	var title_sz := _fit_size(_mono, title, 12, strip_w - 188.0, 11)
	var act_sz := _fit_size(_mono, action, 15, strip_w - 24.0, 11)
	var sub_sz := _fit_size(_mono, sub_txt, 12, strip_w - 24.0, 11)
	var title_m := _measure(_mono, title, title_sz)
	var act_m := _measure(_mono, action, act_sz)
	var sub_m := _measure(_mono, sub_txt, sub_sz)
	var pad_top := 5.0
	var gap := 2.0
	var pad_bot := 5.0
	var needed_h := pad_top + float(title_m.height) + gap + float(act_m.height) + gap + float(sub_m.height) + pad_bot
	var box_h := ceilf(maxf(64.0, needed_h))
	var box := Rect2(left, top_y, strip_w, box_h)
	return {
		"box": box, "title": title, "action": action, "sub": sub_txt, "feedback": feedback,
		"title_sz": title_sz, "act_sz": act_sz, "sub_sz": sub_sz,
		"title_m": title_m, "act_m": act_m, "sub_m": sub_m,
		"pad_top": pad_top, "gap": gap, "count": count, "index": index,
	}


func _draw_shakedown_strip(width: float, shk: Dictionary) -> void:
	var sm := _shakedown_strip_metrics(width, shk)
	var action: String = sm.action
	var feedback: String = sm.feedback
	var sub_txt: String = sm.sub
	var view_sz := get_viewport_rect().size
	var comp_rect: Rect2 = _local.get("companion_panel_rect", Rect2())
	var full_dash_h := LayoutRails.dashboard_height_for(view_sz, declutter_mode)
	var use_compact := comp_rect.has_area() and declutter_mode == "FULL" and comp_rect.end.y > (view_sz.y - full_dash_h - 26.0 - 4.0)
	var eff_declutter := "TACTICAL" if use_compact else declutter_mode
	if _local.get("lesson_panel_open", false) and eff_declutter == "TACTICAL":
		# The open station covers the upper strip. Use the same two lines on the clear dashboard.
		var dash_y := view_sz.y - LayoutRails.dashboard_height_for(view_sz, eff_declutter) - 26.0
		var r := Rect2(28.0, dash_y + 4.0, width - 56.0, 56.0)
		_draw_two_fitted_lines_in_rect(r, action, 15, AMBER, sub_txt, 12, TEAL, 16.0, r.size.x - 32.0)
		return

	var box: Rect2 = sm.box
	_last_shakedown_bottom_y = box.end.y
	_round_panel(box, PANEL, 8)
	var statuses: Dictionary = shk.get("statuses", {})
	var count: int = sm.count
	var index: int = sm.index
	var title_m: Dictionary = sm.title_m
	var act_m: Dictionary = sm.act_m
	var sub_m: Dictionary = sm.sub_m
	var y1_top := box.position.y + float(sm.pad_top)
	var y2_top := y1_top + float(title_m.height) + float(sm.gap)
	var y3_top := y2_top + float(act_m.height) + float(sm.gap)
	_draw_exact(_mono, sm.title, Vector2(box.position.x + 12.0, y1_top + float(title_m.ascent)), int(sm.title_sz), INK, box.size.x - 188.0)
	# Each segment keeps its own result. Only the active segment shows partial progress.
	var seg_y := y1_top + maxf(2.0, (float(title_m.height) - 5.0) * 0.5)
	for i in range(count):
		var status := str(statuses.get("M0.%d" % (i + 1), "PENDING"))
		var mark := Rect2(box.end.x - 12 - (count - i) * 14, seg_y, 11, 5)
		var base := EMERALD if status == "CERTIFIED" else (LAVENDER if status == "SKIPPED" else APERTURE)
		draw_rect(mark, _remap_color(base))
		if i == index:
			draw_rect(mark.grow(1.0), _remap_color(AMBER), false)
			mark.size.x *= clampf(float(shk.get("progress", 0.0)), 0.0, 1.0)
			draw_rect(mark, _remap_color(AMBER))
	_draw_exact(_mono, action, Vector2(box.position.x + 12.0, y2_top + float(act_m.ascent)), int(sm.act_sz), AMBER, box.size.x - 24.0)
	_draw_exact(_mono, sub_txt, Vector2(box.position.x + 12.0, y3_top + float(sub_m.ascent)), int(sm.sub_sz), WARNING if not feedback.is_empty() else TEAL, box.size.x - 24.0)
	hud_rects["shakedown_strip"] = box
	hud_rects["shakedown_lines"] = [
		Rect2(box.position.x + 12.0, y1_top, float(title_m.width), float(title_m.height)),
		Rect2(box.position.x + 12.0, y2_top, float(act_m.width), float(act_m.height)),
		Rect2(box.position.x + 12.0, y3_top, float(sub_m.width), float(sub_m.height)),
	]
	hud_rects["critical_prompt"] = box


func _control_panel(at: Vector2, width: float) -> void:
	var mode := str(_snapshot.get("mode", "manual")).to_upper()
	_panel(at, width, "%s INPUT" % mode, LAVENDER)
	var trim: Dictionary = _local.get("demand", {})
	var src_name := str(_local.get("source", "KEY"))
	var rcs: Array = _snapshot.get("rcs_delivered_n", [0.0, 0.0, 0.0])
	var rate: Array = _snapshot.get("rate_rad_s", [0.0, 0.0, 0.0])
	var max_w := width - 34.0
	var l0 := "%s  /  LEVER %.0f%%" % [src_name, float(trim.get("throttle", 0.0)) * 100.0]
	var l1 := "RCS XYZ   %+5.1f %+5.1f %+5.1f N" % rcs
	var l2 := "RATE XYZ  %+5.1f %+5.1f %+5.1f °/s" % [rad_to_deg(rate[0]), rad_to_deg(rate[1]), rad_to_deg(rate[2])]
	_draw_exact(_mono, l0, at + Vector2(17, 60), mini(_fit_size(_mono, l0, 15, max_w, 11), 17), INK, max_w)
	_draw_exact(_mono, l1, at + Vector2(17, 83), mini(_fit_size(_mono, l1, 13, max_w, 10), 15), TEAL, max_w)
	_draw_exact(_mono, l2, at + Vector2(17, 104), mini(_fit_size(_mono, l2, 13, max_w, 10), 15), TEAL, max_w)
	if src_name == "HOTAS":
		var h_txt := str(_local.get("activity", ""))
		_draw_exact(_mono, h_txt, at + Vector2(17, 128), mini(_fit_size(_mono, h_txt, 11, max_w, 9), 13), MUTED, max_w)
	else:
		if declutter_mode == "FULL":
			var k1 := "PITCH ↑↓  YAW ←→  ROLL Q/E"
			var k2 := "RCS W/S  A/D  R/F    THROTTLE [ ]"
			_draw_exact(_mono, k1, at + Vector2(17, 128), mini(_fit_size(_mono, k1, 12, max_w, 9), 13), MUTED, max_w)
			_draw_exact(_mono, k2, at + Vector2(17, 148), mini(_fit_size(_mono, k2, 12, max_w, 9), 13), MUTED, max_w)
	if _snapshot.get("v", 1) >= 2:
		var sas_tag := "SAS" if _snapshot.get("sas_enabled", true) else "RAW"
		var att_s := ""
		if _snapshot.has("heading_deg"):
			att_s = "H%03d P%+02d  " % [int(round(float(_snapshot.get("heading_deg", 0.0)))) % 360, int(round(float(_snapshot.get("pitch_deg", 0.0))))]
		elif not _pose.is_empty() and _pose.get("orientation") is Quaternion:
			var ori: Quaternion = _pose.get("orientation")
			var eul: Vector3 = ori.get_euler()
			att_s = "H%03d P%+02d  " % [int(posmod(rad_to_deg(eul.y), 360.0)), int(rad_to_deg(eul.x))]
		var sc_txt := (
			"%sI DCK · K KIL · B RET · SHF+B FLP · N ALN · H HLD · X ABT · TAB" % att_s
			if bool(_snapshot.get("persistent_mode", false))
			else "%sI DCK · B RET · SHF+B FLP · N ALN · J ORB · ; ACK · TAB · %s" % [att_s, sas_tag]
		)
		_draw_exact(_mono, sc_txt, at + Vector2(17, 174), mini(_fit_size(_mono, sc_txt, 10, max_w, 9), 12), LAVENDER, max_w)
	else:
		var device_label: String = "F2  %s" % str(_local.mapping)
		_draw_exact(_mono, device_label, at + Vector2(17, 174), mini(_fit_size(_mono, device_label, 10, max_w, 9), 12), LAVENDER, max_w)


func _footer(view: Vector2) -> void:
	var hull_s := ""
	var hid := str(_snapshot.get("hull_id", ""))
	var lid := str(_snapshot.get("loadout_id", "standard"))
	var sec_s := "%s · " % ReadoutLabels.text(_snapshot.get("sector_id", "")) if bool(_snapshot.get("theater_enabled", false)) else ""
	if not hid.is_empty() and hid != "lab_ship":
		hull_s = "%s%s[%s] · " % [sec_s, ReadoutLabels.text(hid), ReadoutLabels.text(lid)] if lid != "standard" else "%s%s · " % [sec_s, ReadoutLabels.text(hid)]
	elif not sec_s.is_empty():
		hull_s = sec_s
	var cr := int(_snapshot.get("cruise_rate", 1))
	var cr_s := " %dx" % cr if cr > 1 else ""
	var identity := "%s%s%s" % [hull_s, ReadoutLabels.text(_snapshot.get("fixture", "Local flight")), cr_s]
	var id_sz := _fit_size(_mono, identity, 11, view.x * 0.40, 9)
	var id_m := _measure(_mono, identity, id_sz)
	var foot_rect := Rect2(0.0, view.y - 24.0, view.x, 22.0)
	var id_x := view.x - float(id_m.width) - 28.0
	var id_base := _baseline_in_rect(foot_rect, id_m)
	_draw_exact(_mono, identity, Vector2(id_x, id_base), id_sz, LAVENDER)
	hud_rects["footer_identity"] = Rect2(id_x, foot_rect.position.y + (foot_rect.size.y - float(id_m.height)) * 0.5, float(id_m.width), float(id_m.height))

	var keys := "ESC MENU   ENTER CLAIM/ARM   SPACE CUT   G/B/N/J ASSIST   F11 CIC   ~ SHIPOS   F6 ENG   F7 OPS   F5 RESET"
	if bool(_snapshot.get("persistent_mode", false)):
		keys = "ESC MENU   ENTER ARM   SPACE CUT   P RAIL   / TORP   G CM   Y PDC   T SALV   U/L DOCK   M ORB   \\ CIC   C CAM"
	elif _training():
		keys = "Esc · Menu    Space · Cut drive    V · Display detail    ? · Explain instruments    F5 · Restart"
	var keys_max_w := maxf(120.0, id_x - 30.0 - 16.0)
	var lesson: Dictionary = _local.get("lesson", {})
	if _local.get("lesson_panel_open", false) and declutter_mode != "TACTICAL" and not lesson.is_empty() and _snapshot.get("hud_bus_online", true) and not _snapshot.get("finished", false) and _shakedown_dict().get("mode") != "VETERAN":
		# Full and minimal modes have no spare ribbon. Keep the action clear of station drawers.
		var la_sz := _fit_size(_mono, lesson.action, 13, keys_max_w, 10)
		var la_m := _measure(_mono, lesson.action, la_sz)
		_draw_exact(_mono, lesson.action, Vector2(30.0, _baseline_in_rect(foot_rect, la_m)), la_sz, AMBER, keys_max_w)
		hud_rects["footer_keys"] = Rect2(30.0, foot_rect.position.y + (foot_rect.size.y - float(la_m.height)) * 0.5, minf(float(la_m.width), keys_max_w), float(la_m.height))
	else:
		var k_sz := _fit_size(_mono, keys, 11, keys_max_w, 9)
		var k_m := _measure(_mono, keys, k_sz)
		_draw_exact(_mono, keys, Vector2(30.0, _baseline_in_rect(foot_rect, k_m)), k_sz, MUTED, keys_max_w)
		hud_rects["footer_keys"] = Rect2(30.0, foot_rect.position.y + (foot_rect.size.y - float(k_m.height)) * 0.5, minf(float(k_m.width), keys_max_w), float(k_m.height))


func _panel(at: Vector2, width: float, title: String, color: Color) -> void:
	var h := LayoutRails.dashboard_height_for(get_viewport_rect().size, declutter_mode)
	_round_panel(Rect2(at, Vector2(width, h)), PANEL, 10)
	draw_line(at + Vector2(16, 32), at + Vector2(width - 16, 32), APERTURE, 1.0)
	draw_line(at + Vector2(17, 32), at + Vector2(56, 32), color, 2.0)
	var t_sz := mini(_fit_size(_mono, title, 13, width - 34.0, 10), 16)
	var t_m := _measure(_mono, title, t_sz)
	_draw_exact(_mono, title, Vector2(at.x + 17.0, _baseline_in_rect(Rect2(at.x, at.y + 2.0, width, 28.0), t_m)), t_sz, color, width - 34.0)


func _value(field: String, format: String, value: Variant) -> String:
	return format % value if _snapshot.get(field) != null else "—"


func _round_panel(rect: Rect2, color: Color, radius: int) -> void:
	var panel := StyleBoxFlat.new()
	panel.bg_color = color
	panel.set_corner_radius_all(mini(radius, 10))
	panel.corner_detail = 1
	if color == PANEL:
		panel.border_color = ExpanseTokens.color(palette_mode, "border_muted", 0.85)
		panel.set_border_width_all(1)
	panel.anti_aliasing = true
	draw_style_box(panel, rect)


func _remap_color(c: Color) -> Color:
	if palette_mode == "DEFAULT":
		return c
	if c == INK:
		return _palette["ink"]
	if c == AMBER:
		return _palette["amber"]
	if c == TEAL:
		return _palette["teal"]
	if c == LAVENDER:
		return _palette["lavender"]
	if c == WARNING:
		return _palette["warning"]
	if c == EMERALD:
		return _palette["emerald"]
	if c == ALERT_RED:
		return _palette["alert_red"]
	return c


func set_palette_mode(mode: String) -> void:
	palette_mode = ExpanseTokens.normalize_mode(mode)
	_palette = {
		"ink": ExpanseTokens.color(palette_mode, "ink"),
		"amber": ExpanseTokens.color(palette_mode, "accent_amber"),
		"teal": ExpanseTokens.color(palette_mode, "accent_teal"),
		"lavender": ExpanseTokens.color(palette_mode, "accent_lavender"),
		"warning": ExpanseTokens.color(palette_mode, "danger"),
		"emerald": ExpanseTokens.color(palette_mode, "accent_green"),
		"alert_red": ExpanseTokens.color(palette_mode, "alert_red"),
	}
	queue_redraw()


func set_ui_scale(scale_val: float) -> void:
	ui_font_scale = clampf(scale_val, 0.85, 1.45)
	queue_redraw()


func _scaled_size(font_size: int) -> int:
	return maxi(8, int(round(float(font_size) * ui_font_scale)))


func _vp_boost(view_w: float) -> int:
	return 2 if view_w >= 1600.0 else 0


func _draw_pill_label(content: String, anchor: Vector2, base_size: int, color: Color, centered: bool = false, max_w: float = 260.0) -> Rect2:
	var eff_sz := mini(_fit_size(_mono, content, base_size, max_w - 12.0, 9), 15)
	var m := _measure(_mono, content, eff_sz)
	var pw := ceilf(minf(max_w, float(m.width) + 12.0))
	var ph := ceilf(maxf(16.0, float(m.height) + 4.0))
	var px := (anchor.x - pw * 0.5) if centered else anchor.x
	var py := anchor.y - ph * 0.5
	var r := Rect2(px, py, pw, ph)
	_round_panel(r, PANEL, 4)
	_draw_exact(_mono, content, Vector2(r.position.x + 6.0, _baseline_in_rect(r, m)), eff_sz, color, pw - 12.0)
	return r


func _fit_size(font: Font, content: String, base_size: int, max_width: float, min_size: int = 8) -> int:
	var sz := _scaled_size(base_size)
	if font == null or max_width <= 0.0:
		return sz
	var floor_sz := mini(sz, maxi(8, min_size))
	while sz > floor_sz and font.get_string_size(content, HORIZONTAL_ALIGNMENT_LEFT, -1, sz).x > max_width:
		sz -= 1
	return sz


func _measure(font: Font, content: String, eff_size: int) -> Dictionary:
	if font == null:
		return {"width": 0.0, "height": float(eff_size), "ascent": float(eff_size) * 0.8, "descent": float(eff_size) * 0.2}
	var sz := font.get_string_size(content, HORIZONTAL_ALIGNMENT_LEFT, -1, eff_size)
	var ascent := font.get_ascent(eff_size)
	var descent := font.get_descent(eff_size)
	var line_h := maxf(sz.y, ascent + descent)
	return {"width": sz.x, "height": line_h, "ascent": ascent, "descent": descent}


func _baseline_in_rect(rect: Rect2, m: Dictionary) -> float:
	return rect.position.y + (rect.size.y - float(m.height)) * 0.5 + float(m.ascent)


func _draw_exact(font: Font, content: String, at: Vector2, eff_size: int, color: Color, width: float = -1.0) -> void:
	draw_string(font, at, content, HORIZONTAL_ALIGNMENT_LEFT, width, eff_size, _remap_color(color))


func _label(content: String, at: Vector2, font_size: int, color: Color, mono: bool = false, width: float = -1) -> void:
	var scaled_sz := _scaled_size(font_size)
	draw_string(_mono if mono else _font, at, content, HORIZONTAL_ALIGNMENT_LEFT, width, scaled_sz, _remap_color(color))


func _fill_poly(points: Array, color: Color) -> void:
	if points.size() < 3:
		return
	var packed := PackedVector2Array(points)
	var area2 := 0.0
	for i in range(packed.size()):
		var a := packed[i]
		var b := packed[(i + 1) % packed.size()]
		area2 += a.x * b.y - b.x * a.y
	if absf(area2) < 1e-3:
		return
	draw_colored_polygon(packed, _remap_color(color))


func _line(points: Array, color: Color, width: float) -> void:
	draw_polyline(PackedVector2Array(points), _remap_color(color), width, true)
