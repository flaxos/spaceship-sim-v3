extends Control

const ReadoutLabels = preload("res://readout_labels.gd")

signal telemetry_drawn(snapshot: Dictionary)

const ExpanseTheme = preload("res://theme/expanse_theme.gd")
const ExpanseTokens = preload("res://theme/expanse_tokens.gd")
const ArrivalTiming = preload("res://arrival_timing.gd")
const LayoutRails = preload("res://theme/layout_rails.gd")

const INK := Color("f2ecdf")
const MUTED := Color("a0a9bc")
const APERTURE := Color("333b53")
const AMBER := Color("ffb275")
const TEAL := Color("8de4dd")
const LAVENDER := Color("b3a1de")
const WARNING := Color("fd826b")
const EMERALD := Color("62f5a8")
const ALERT_RED := Color("ff3b30")
const PANEL := Color(0.028, 0.048, 0.090, 0.86)

var camera: Camera3D
var declutter_mode := "FULL"
var orbit_frame := "TARGET_REL"
var selected_target_id := ""
var palette_mode := "DEFAULT"
var ui_font_scale := 1.0
var onboarding_tips := true
# The inspector follows the last drawn instruments, including off-centre travel arrows.
var lesson_markers := {}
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
	var x := view.x - (570.0 if view.x >= 1100.0 else 274.0)
	var y := 128.0 if view.x >= 1100.0 else 92.0
	if not _shakedown_dict().is_empty():
		y = 194.0 # Keep the lesson strip and the buttons below it clear.
	return Rect2(x, y, 246, 62)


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
	if _font == null or _local.is_empty():
		return
	var view := get_viewport_rect().size
	var dash_h := LayoutRails.dashboard_height_for(view, declutter_mode)
	var dashboard_y := view.y - dash_h - 26.0
	var hud_online: bool = _snapshot.get("hud_bus_online", true)
	var tier := _hud_tier()
	_cockpit_frame(view, dashboard_y)
	_draw_g_stress_vignette(view)
	_header(view.x)
	if hud_online:
		_sight(view, dashboard_y)
		if declutter_mode == "FULL":
			var panel_width := (view.x - 82.0) / 3.0
			if tier >= 3:
				_drive_panel(Vector2(28, dashboard_y), panel_width)
				_motion_panel(Vector2(41 + panel_width, dashboard_y), panel_width)
			else:
				_locked_panel(Vector2(28, dashboard_y), panel_width, "MAIN DRIVE", "Introduced during main-drive practice")
				_locked_panel(Vector2(41 + panel_width, dashboard_y), panel_width, "BEACON APPROACH", "Introduced during main-drive practice")
			_control_panel(Vector2(54 + panel_width * 2.0, dashboard_y), panel_width)
		elif declutter_mode == "TACTICAL":
			_draw_tactical_ribbon(view, dashboard_y)
		elif _training():
			_lesson_line(_training_readings()[0] + "    V · More readings", Vector2(30, view.y - 46), view.x - 60, 13, TEAL)
		else:
			_label("MINIMAL HUD  ·  RNG %.1f m  SPD %.2f m/s  DELIV %.0f%%  [V] EXPAND" % [
				_snapshot.get("range_m", 0.0), _snapshot.get("speed_mps", 0.0), _snapshot.get("delivered", 0.0) * 100.0
			], Vector2(30, view.y - 46.0), 13, TEAL, true)
	else:
		_hud_blackout(view, dashboard_y)
	_footer(view)
	if _snapshot.is_empty():
		return
	var token := "%s/%s/%d" % [_snapshot.epoch, _snapshot.session, _snapshot.revision]
	if token != _last_shown:
		_last_shown = token
		telemetry_drawn.emit(_snapshot)


func _locked_panel(at: Vector2, width: float, title: String, note: String) -> void:
	var h := LayoutRails.dashboard_height_for(get_viewport_rect().size, declutter_mode)
	var rect := Rect2(at, Vector2(width, h))
	_round_panel(rect, Color(0.025, 0.040, 0.070, 0.36), 10)
	draw_rect(rect, Color(0.24, 0.31, 0.44, 0.28), false, 1.0)
	draw_line(at + Vector2(16, 32), at + Vector2(width - 16, 32), Color(0.24, 0.31, 0.44, 0.28), 1.0)
	_label(title, at + Vector2(17, 23), 13, Color(0.55, 0.62, 0.72, 0.48), true)
	var nw := _mono.get_string_size(note, HORIZONTAL_ALIGNMENT_LEFT, -1, 11).x
	_label(note, at + Vector2(maxf(16.0, (width - nw) * 0.5), h * 0.58), 11, Color(0.62, 0.70, 0.80, 0.52), true, width - 32.0)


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
		second = "Assist · %s    %s    X · Take over" % [ReadoutLabels.text(_snapshot.assist_mode), ReadoutLabels.text(_snapshot.get("assist_phase"))]
	return [first, second]


func _draw_tactical_ribbon(view: Vector2, dashboard_y: float) -> void:
	var r := Rect2(28.0, dashboard_y + 4.0, view.x - 56.0, 56.0)
	_round_panel(r, PANEL, 8)
	if _training():
		var shk := _shakedown_dict()
		if _local.get("lesson_panel_open", false) and not shk.is_empty() and not shk.get("completed", false) and shk.get("mode") != "VETERAN":
			_draw_shakedown_strip(view.x, shk)
			return
		var lines := _training_readings()
		_lesson_line(lines[0], Vector2(44, dashboard_y + 26), view.x - 88, 15, TEAL)
		_lesson_line(lines[1], Vector2(44, dashboard_y + 47), view.x - 88, 12, INK)
		return
	var deliv := float(_snapshot.get("delivered", 0.0)) * 100.0
	var temp_k := float(_snapshot.get("drive_temp_k", 300.0))
	var rng := float(_snapshot.get("range_m", 0.0))
	var spd := float(_snapshot.get("speed_mps", 0.0))
	var cls := float(_snapshot.get("closing_mps", 0.0))
	var dv := float(_snapshot.get("remaining_dv_mps", 0.0))
	var ag := float(_snapshot.get("accel_g", 0.0))
	_label("TACTICAL HUD · DRV %.0f%%  TEMP %.0fK  %.1fG  dV %.0fm/s  |  RNG %.0fm  SPD %.1fm/s  CLS %+.1fm/s" % [
		deliv, temp_k, ag, dv, rng, spd, cls
	], Vector2(44.0, dashboard_y + 37.0), 12, TEAL, true, view.x - 88.0)


func _draw_g_stress_vignette(view: Vector2) -> void:
	if _snapshot.get("v", 1) < 2:
		return
	var stress: float = float(_snapshot.get("crew_stress", 0.0))
	var accel_g: float = float(_snapshot.get("accel_g", 0.0))
	var g_loc: bool = bool(_snapshot.get("g_loc_active", false))
	var pulse := 0.5 + 0.5 * sin(float(Time.get_ticks_msec()) * 0.0085)
	if g_loc or stress >= 0.45 or accel_g >= 2.5:
		var bw := 178.0
		var bx := view.x * 0.5 - bw * 0.5
		var has_top_banner: bool = (
			bool(_snapshot.get("finished", false))
			or str(_snapshot.get("assist_mode", "MANUAL")) != "MANUAL"
			or (str(_snapshot.get("fixture", "")) == "tutorial_01" and bool(_snapshot.get("hud_bus_online", true)) and onboarding_tips)
		)
		var by := 134.0 if (g_loc or has_top_banner) else 98.0
		_round_panel(Rect2(bx, by, bw, 22.0), PANEL, 5)
		var bcol := WARNING if (g_loc or stress >= 0.72) else AMBER
		var fill_w := clampf(stress, 0.0, 1.0) * (bw - 12.0)
		draw_rect(Rect2(bx + 6.0, by + 15.0, bw - 12.0, 3.0), Color(0.14, 0.20, 0.30, 0.85), true)
		draw_rect(Rect2(bx + 6.0, by + 15.0, fill_w, 3.0), bcol, true)
		_label("BIO %.1fG · STRESS %.0f%%" % [accel_g, stress * 100.0], Vector2(bx + 8.0, by + 12.0), 9, bcol, true)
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
		_round_panel(Rect2(view.x * 0.5 - 165.0, 88.0, 330.0, 26.0), PANEL, 6)
		_label("G-LOC THRESHOLD · DRIVE THROTTLED TO 25%", Vector2(view.x * 0.5 - 150.0, 105.0), 11, WARNING, true)


func _hud_blackout(view: Vector2, dashboard_y: float) -> void:
	if not _shakedown_dict().is_empty():
		var box_y := dashboard_y + 4.0
		var lesson: Dictionary = _local.get("lesson", {})
		_round_panel(Rect2(28, box_y, view.x - 56, 56), PANEL, 8)
		_lesson_line("Training fault · Display offline. " + str(lesson.get("action", "Press F1 to open ShipOS.")), Vector2(44, box_y + 21), view.x - 88, 14, WARNING)
		_lesson_line(str(lesson.get("check", "Type hud on and press Enter to restore the display.")), Vector2(44, box_y + 43), view.x - 88, 13, INK)
		return
	var box := Rect2(view.x * 0.5 - 290.0, view.y * 0.40, 580.0, 114.0)
	_round_panel(box, PANEL, 12)
	draw_rect(box, _remap_color(WARNING), false, 1.5)
	_label("HUD BUS OFFLINE · MAIN DISPLAY LOST POWER", box.position + Vector2(24, 36), 16, WARNING, true)
	_label("EMERGENCY BUS LIVE · PRESS [~] OR [F1] FOR SHIPOS TERMINAL", box.position + Vector2(24, 66), 13, TEAL, true)
	_label("RUN 'hud on' OR 'breaker hud reset' TO RESTORE PRIMARY HUD", box.position + Vector2(24, 92), 12, AMBER, true)
	_round_panel(Rect2(28, dashboard_y, view.x - 56.0, 188.0), Color(0.02, 0.03, 0.05, 0.85), 14)
	_label("INSTRUMENTATION OFFLINE — SHIPOS / ENGINEERING RECOVERY REQUIRED", Vector2(56, dashboard_y + 98), 15, WARNING, true)


func _header(width: float) -> void:
	var plaque := Rect2(28, 21, 184, 60)
	_round_panel(plaque, AMBER, 18)
	var training := _training()
	_label("FLIGHT TRAINING" if training else "FLIGHT LAB", Vector2(43, 43), 11, Color("23253c"), true)
	var station := "TACTICAL" if _local.get("station") == "tactical" else "HELM"
	_label(station, Vector2(42, 68), 26, Color("141829"))
	var stale: bool = _local.stale
	var live: bool = _local.online and not stale
	var role := str(_snapshot.get("role", "observer")).to_upper()
	var armed: bool = _snapshot.get("armed", false)
	var condition := "STALE" if stale else "LIVE" if live else "CONNECTING"
	var state := "DOCKED" if _snapshot.get("dock_state", "FREE") == "HARD_LATCH" else ("ARMED" if armed else "CUT")
	var seats_tag := ""
	if _snapshot.get("v", 1) >= 2 and _snapshot.has("seat_owners"):
		var so: Dictionary = _snapshot.seat_owners
		if so.has("engineering"):
			seats_tag += "  /  " + ("ENG:OK" if so.get("engineering") != null else "ENG:OPEN")
		if so.has("ops"):
			seats_tag += "  /  " + ("OPS:OK" if so.get("ops") != null else "OPS:OPEN")
		if so.has("command"):
			seats_tag += "  /  " + ("CMD:OK" if so.get("command") != null else "CMD:OPEN")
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
	var size := _mono.get_string_size(marker, HORIZONTAL_ALIGNMENT_LEFT, -1, 14)
	_round_panel(Rect2(width - size.x - 52.0, 22, size.x + 24.0, 34), PANEL, 12)
	_label(marker, Vector2(width - size.x - 40.0, 44), 14, color, true)
	var shk := _shakedown_dict()
	var action: String = _local.action
	if _snapshot.get("fleet_ids", []).size() > 1:
		var ship_tag := "SHIP %s (%s) · " % [str(_snapshot.get("ship_id", "")), str(_snapshot.get("faction", "")).to_upper()]
		action = ship_tag + action
	if shk.is_empty() and (not training or not onboarding_tips):
		var action_size := _mono.get_string_size(action, HORIZONTAL_ALIGNMENT_LEFT, -1, 12)
		_label(action, Vector2(maxf(229.0, width - action_size.x - 28.0), 75), 12, MUTED, true)
	if _snapshot.get("finished", false):
		var outcome := str(_snapshot.get("outcome", "APPROACH COMPLETE"))
		var banner := "APPROACH COMPLETE" if outcome == "COMPLETE" or outcome == "IN_PROGRESS" else "MISSION · %s" % outcome
		if not shk.is_empty():
			var statuses: Dictionary = shk.get("statuses", {})
			var passed := statuses.values().count("CERTIFIED")
			banner = "Shakedown · %d of %d passed" % [passed, shk.get("gate_count", 12)]
		var banner_width := maxf(244.0, _mono.get_string_size(banner, HORIZONTAL_ALIGNMENT_LEFT, -1, roundi(15 * ui_font_scale)).x + 36.0)
		var finish_x := (width - banner_width) * 0.5
		_round_panel(Rect2(finish_x, 97, banner_width, 34), TEAL, 12)
		_label(banner, Vector2(finish_x + 18, 120), 15, Color("102635"), true)
		var debrief: Variant = _snapshot.get("debrief")
		if debrief is Dictionary:
			var dtext := "Fuel %.1f kg · Drive %.0f K · %.1f s" % [
				float(debrief.get("main_fuel_remaining_kg", 0.0)),
				float(debrief.get("drive_temp_k", 300.0)),
				float(debrief.get("sim_time_s", float(debrief.get("finish_tick", 0)) / 60.0)),
			]
			_label(dtext, Vector2(width * 0.5 - 125.0, 148), 11, TEAL, true)
	elif not shk.is_empty() and _snapshot.get("hud_bus_online", true) and str(shk.get("mode", "CADET")).to_upper() != "VETERAN":
		if not _local.get("lesson_panel_open", false):
			_draw_shakedown_strip(width, shk)
	elif _snapshot.get("assist_mode", "MANUAL") != "MANUAL" and not (_snapshot.get("fixture") == "tutorial_01" and onboarding_tips):
		var assist_label := "ASSIST · %s (%s) -> %s" % [
			ReadoutLabels.text(_snapshot.get("assist_mode", "")),
			ReadoutLabels.text(_snapshot.get("assist_phase", "")),
			ReadoutLabels.text(_snapshot.get("target_id", "")),
		]
		var eta: Variant = _snapshot.get("eta_s")
		if eta != null:
			assist_label += " · ETA %.0fs" % float(eta)
		var aw := _mono.get_string_size(assist_label, HORIZONTAL_ALIGNMENT_LEFT, -1, 12).x
		var ax := width * 0.5 - (aw + 28.0) * 0.5
		_round_panel(Rect2(ax, 97, aw + 28.0, 26), PANEL, 10)
		_label(assist_label, Vector2(ax + 14, 114), 12, TEAL, true)
	elif _snapshot.get("fixture") == "tutorial_01" and _snapshot.get("hud_bus_online", true) and onboarding_tips:
		_draw_tutorial_callout(width)
	if _snapshot.get("hud_bus_online", true) and declutter_mode != "MINIMAL" and _hud_tier() >= 1:
		_draw_compass_tape(width)


func _draw_compass_tape(width: float) -> void:
	if _snapshot.is_empty():
		return
	var cx := minf(width * 0.42, 468.0) if width >= 1100.0 else (width * 0.5)
	var tape_w := 228.0
	var rect := Rect2(cx - tape_w * 0.5, 22.0, tape_w, 42.0)
	_round_panel(rect, PANEL, 8)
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
	for k in range(-3, 4):
		var deg_val := fposmod(center_tick + float(k) * 15.0, 360.0)
		var diff := fmod(deg_val - hdg + 540.0, 360.0) - 180.0
		var x := cx + diff * px_per_deg
		if x >= rect.position.x + 10.0 and x <= rect.end.x - 10.0:
			draw_line(Vector2(x, 26.0), Vector2(x, 33.0), MUTED, 1.0)
			if int(round(deg_val)) % 30 == 0:
				_label("%03d" % [int(round(deg_val)) % 360], Vector2(x - 10.0, 44.0), 9, MUTED, true)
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
	_round_panel(Rect2(cx - 48.0, 46.0, 96.0, 17.0), Color(0.05, 0.08, 0.14, 0.96), 4)
	_label("HDG %03d P%+02d" % [int(round(hdg)) % 360, int(round(pit))], Vector2(cx - 42.0, 58.0), 10, TEAL, true)


func _cockpit_frame(view: Vector2, dashboard_y: float) -> void:
	# MCRN CIC tactical sensor-wall framing (open center & flanking console sightlines)
	var edge := Color("0d1321")
	_fill_poly([Vector2.ZERO, Vector2(view.x, 0), Vector2(view.x, 86), Vector2(view.x - 90, 50),
		Vector2(90, 50), Vector2(0, 86)], edge)
	_fill_poly([Vector2(0, dashboard_y + 12), Vector2(40, dashboard_y - 14), Vector2(view.x - 40, dashboard_y - 14),
		Vector2(view.x, dashboard_y + 12), Vector2(view.x, view.y), Vector2(0, view.y)], edge)
	_line([Vector2(18, 86), Vector2(90, 50), Vector2(view.x - 90, 50), Vector2(view.x - 18, 86)], APERTURE, 1.5)
	_line([Vector2(18, dashboard_y - 10), Vector2(view.x - 18, dashboard_y - 10)], APERTURE, 1.5)
	draw_line(Vector2(235, 16), Vector2(view.x - 316, 16), Color("272f45"), 1.0)
	draw_line(Vector2(235, 16), Vector2(290, 16), LAVENDER, 2.0)


func _sight(view: Vector2, dashboard_y: float) -> void:
	var nose := view * 0.5
	var tier := _sight_tier()
	var training := _training()
	var shk := _shakedown_dict()
	if tier < 1:
		draw_arc(nose, 8.0, 0.0, TAU, 24, Color(0.55, 0.65, 0.78, 0.25), 1.0, true)
		draw_circle(nose, 2.0, Color(0.85, 0.88, 0.94, 0.55), true, -1, true)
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
	if tier >= 5 and _snapshot.get("v", 1) >= 2 and _snapshot.has("railgun_ammo"):
		var ammo := int(_snapshot.get("railgun_ammo", 0))
		var trp_ammo := int(_snapshot.get("torpedo_ammo", 0))
		if _snapshot.get("boresight_target_id") != null:
			var aligned := bool(_snapshot.get("boresight_aligned", false))
			var bore_err := float(_snapshot.get("boresight_err_deg", 0.0))
			var bcol := TEAL if aligned else AMBER
			draw_arc(nose, 10.0, 0.0, TAU, 24, bcol, 1.4, true)
			_label("FIXED RAIL (0° GMB) · %s %.1f° · %d  |  TRP %d" % ["BORE LOCK" if aligned else "RCS AIM NOSE", bore_err, ammo, trp_ammo],
				nose + Vector2(-132, 68), 10, bcol, true)
		else:
			_label("FIXED RAIL (0° GMB) · %d SLUGS  |  TRP %d" % [ammo, trp_ammo], nose + Vector2(-105, 68), 10, MUTED, true)
	if _pose.is_empty() or tier < 2:
		return
	var ship_pos := _to_vec3(_snapshot.get("position_m", [0.0, 0.0, 0.0]))
	var ship_vel := _to_vec3(_snapshot.get("velocity_mps", [0.0, 0.0, 0.0]))
	var gravs: Array = _snapshot.get("gravity_sources", [])
	var pad_l := 258.0 if declutter_mode != "MINIMAL" and view.x >= 1100.0 else 48.0
	var pad_r := 326.0 if declutter_mode != "MINIMAL" and view.x >= 1100.0 else 48.0
	var marker_top := 128.0 if shk.is_empty() else 204.0
	var marker_bounds := Rect2(pad_l, marker_top, maxf(240.0, view.x - pad_l - pad_r), maxf(180.0, dashboard_y - marker_top - 22.0))
	var beacon: Vector3 = _pose.beacon - _pose.position
	if tier >= 3 and not beacon.is_zero_approx():
		var target := _project(beacon, marker_bounds, nose)
		var destination := ReadoutLabels.text(_snapshot.get("beacon_id")) if not shk.is_empty() else "BEACON"
		_marker(target, AMBER, destination, false)
	var vel_vec: Vector3 = _pose.relative_velocity
	var vel_label := "Travel" if training else "REL VEL"
	var retro_label := "Brake" if training else "RETRO FLIP"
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
	if vel_vec.length_squared() > 0.000001:
		var ng_v: Variant = _snapshot.get("nav_guidance")
		var ng: Dictionary = ng_v if ng_v is Dictionary else {}
		var pro_err := float(ng.get("prograde_err_deg", 0.0))
		var ret_err := float(ng.get("retro_err_deg", 180.0))
		var ret_locked := bool(ng.get("retro_locked", false))
		var velocity := _project(vel_vec, marker_bounds, nose)
		var pro_cap := "%s %.0f°" % [vel_label, pro_err] if (velocity.behind and ng.has("prograde_err_deg")) else vel_label
		_marker(velocity, TEAL, pro_cap, true, "prograde")
		if tier >= 3 and vel_vec.length() > 1.0:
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
	var tracks: Dictionary = _snapshot.get("tracks", {})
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
			var contact := ReadoutLabels.text(tid) if training else str(tid).to_upper()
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
					var p_raw: Array = tr.position_m
					var p_g := Vector3(-float(p_raw[1]), float(p_raw[2]), -float(p_raw[0]))
					var dir: Vector3 = p_g - _pose.position
					if not dir.is_zero_approx():
						var tproj := _project(dir, marker_bounds, nose)
						var qual := str(tr.get("lock_quality", "LOCKED"))
						var col := WARNING if tr.get("hostile", false) else (AMBER if kind in ["salvage", "berth"] else TEAL)
						var prefix := "* " if str(tid) == selected_target_id else ""
						var caption := prefix + contact if training else "%s%s [%s]" % [prefix, contact, qual]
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
						if str(tid) == bore_id and qual == "LOCKED" and tr.get("velocity_mps") is Array:
							var tv := _to_vec3(tr.get("velocity_mps", [0.0, 0.0, 0.0]))
							var tp := _to_vec3(p_raw)
							var t_flight := clampf((tp - ship_pos).length() / 6000.0, 0.0, 4.0)
							var lead_sim := tp + (tv - ship_vel) * t_flight
							var lead_g := _sim_to_godot_vec(lead_sim)
							var lead_dir: Vector3 = lead_g - _pose.position
							if not lead_dir.is_zero_approx():
								var lproj := _project(lead_dir, marker_bounds, nose)
								draw_line(tproj.at, lproj.at, Color(col.r, col.g, col.b, 0.45), 1.0, true)
								draw_arc(lproj.at, 7.0, 0.0, TAU, 16, col, 1.4, true)
		for cm_pos in _snapshot.get("countermeasures", []):
			if cm_pos is Array and cm_pos.size() == 3:
				var cm_dir: Vector3 = _sim_to_godot_vec(_to_vec3(cm_pos)) - _pose.position
				if not cm_dir.is_zero_approx():
					var cproj := _project(cm_dir, marker_bounds, nose)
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
			_draw_alert_and_subs_hud(view, ship_pos, ship_vel, gravs)
	if tier >= 3 and (orbit_frame != "TARGET_REL" or not gravs.is_empty()) and not _snapshot.is_empty():
		_draw_trajectory_arc(nose, marker_bounds, gravs)
	if tier >= 3:
		_draw_plotted_course_overlay(nose, marker_bounds, ship_pos)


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
	_label("THR %3.0f%%" % [deliv * 100.0], nose + Vector2(-arc_r - 48.0, 4.0), 9, AMBER, true)

	# Right radial thermal arc (bottom-right PI*0.28 up to top-right -PI*0.28)
	var r_start := PI * 0.28
	var r_end := -PI * 0.28
	draw_arc(nose, arc_r, r_end, r_start, 28, track_c, 3.2, true)
	if heat_f > 0.01:
		var h_col := _remap_color(WARNING if temp_k >= warn_k else (AMBER if heat_f > 0.45 else TEAL))
		draw_arc(nose, arc_r, lerpf(r_start, r_end, heat_f), r_start, 24, h_col, 3.4, true)
	_label("%3.0fK" % temp_k, nose + Vector2(arc_r + 8.0, 4.0), 9, WARNING if temp_k >= warn_k else TEAL, true)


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
	var d_stop: Variant = ng.get("d_stop_m")
	var margin: Variant = ng.get("brake_margin_m")

	var text := ""
	var compact_text := ""
	var border_col := WARNING
	var text_col := INK
	var pulse := 0.5 + 0.5 * sin(float(Time.get_ticks_msec()) * 0.007)

	if state == "CUT_READY":
		text = "FLYING AFT · %.1f m/s  |  CUT DRIVE [SPACE]" % spd
		compact_text = "CUT DRIVE [SPACE] · %.1f m/s" % spd
		border_col = EMERALD
		text_col = EMERALD
	elif state == "BRAKING":
		var stop_s := "%.1fs" % float(t_stop_live) if t_stop_live != null else "--"
		text = "FLYING AFT · TAIL-FIRST BRAKING  |  %.1f m/s -> 0.0  |  STOP IN %s" % [spd, stop_s]
		compact_text = "BRAKING · %.1f m/s · %s" % [spd, stop_s]
		border_col = EMERALD if retro_locked else WARNING
		text_col = INK
	elif flying_aft:
		var act := ("BURN %.0f%% TO STOP" % maxf(15.0, rec_thr)) if retro_locked else ("ALIGN CORAL X (%.1f°)" % ret_err)
		text = "FLYING AFT · TAIL-FIRST COAST  |  %.1f m/s  |  %s" % [spd, act]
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
		text = "RETROGRADE LOCKED  |  FIRE DRIVE (%.0f%%) TO STOP IN %s" % [maxf(20.0, rec_thr), ds_s]
		compact_text = "BRAKE NOW · STOP IN %s" % ds_s
		border_col = EMERALD
		text_col = EMERALD
	elif state == "FLIP_NOW":
		text = "FLIP WINDOW OPEN  |  ROTATE 180° TO CORAL X  |  FLIP ~%.1fs" % t_flip
		compact_text = "FLIP WINDOW · ROTATE 180°"
		border_col = AMBER
		text_col = AMBER
	else:
		return

	var drawer_x := float(_local.get("tactical_drawer_x", -1.0))
	var draw_compact := drawer_x > 445.0
	if draw_compact:
		text = compact_text
	var tw := _mono.get_string_size(text, HORIZONTAL_ALIGNMENT_LEFT, -1, 11).x
	var bw := minf(view.x - 120.0, tw + 28.0)
	var bx := nose.x - bw * 0.5
	if draw_compact:
		bx = drawer_x - bw - 10.0
	var by := clampf(nose.y - 126.0, 252.0, nose.y - 114.0)
	var box := Rect2(bx, by, bw, 26.0)
	var bg := Color(0.06, 0.03, 0.04, 0.90) if (border_col == WARNING or border_col == ALERT_RED) else PANEL
	_round_panel(box, bg, 6)
	var draw_b := _remap_color(border_col)
	draw_rect(box, Color(draw_b.r, draw_b.g, draw_b.b, 0.72 + 0.28 * pulse), false, 1.6)
	_label(text, Vector2(bx + 14.0, by + 17.0), 11, text_col, true, bw - 24.0)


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
	var bar_x := nose.x - 208.0
	var bar_y := nose.y - bar_h * 0.5
	var bar_rect := Rect2(bar_x, bar_y, bar_w, bar_h)

	# Scale denominator ensures both range and stop distance stay cleanly readable
	var scale_max := maxf(range_m, d_stop * 1.15)
	var stop_frac := clampf(d_stop / maxf(1.0, scale_max), 0.02, 1.0)
	var rng_frac := clampf(range_m / maxf(1.0, scale_max), 0.02, 1.0)
	var fill_col := ALERT_RED if margin < 0.0 else (AMBER if margin <= maxf(40.0, d_stop * 0.25) else EMERALD)

	draw_rect(bar_rect, Color(0.05, 0.08, 0.14, 0.88), true)
	draw_rect(bar_rect, _remap_color(APERTURE), false, 1.0)
	var fill_h := bar_h * stop_frac
	draw_rect(Rect2(bar_x + 1.0, bar_y + bar_h - fill_h, bar_w - 2.0, fill_h), _remap_color(fill_col), true)

	# Range tick mark
	var rng_y := bar_y + bar_h * (1.0 - rng_frac)
	draw_line(Vector2(bar_x - 5.0, rng_y), Vector2(bar_x + bar_w + 5.0, rng_y), _remap_color(INK), 1.6)
	# Stop-dist tick mark
	var stop_y := bar_y + bar_h - fill_h
	draw_line(Vector2(bar_x - 4.0, stop_y), Vector2(bar_x + bar_w + 4.0, stop_y), _remap_color(fill_col), 1.6)

	var lx := bar_x - 86.0
	if _training():
		lesson_markers["braking_ladder"] = Rect2(lx - 8, bar_y - 8, 116, bar_h + 28)
		_label("Range %s" % _fmt_dist_compact(range_m), Vector2(lx, bar_y + 11.0), 10, INK, true)
		_label("Stop %s" % _fmt_dist_compact(d_stop), Vector2(lx, clampf(stop_y + 4.0, bar_y + 26.0, bar_y + bar_h - 14.0)), 10, fill_col, true)
		_label("Room %s" % _fmt_dist_compact(margin), Vector2(lx, bar_y + bar_h + 14.0), 10, fill_col, true)
		return
	_label("RNG %s" % _fmt_dist_compact(range_m), Vector2(lx, bar_y + 11.0), 10, INK, true)
	_label("STOP %s" % _fmt_dist_compact(d_stop), Vector2(lx, clampf(stop_y + 4.0, bar_y + 26.0, bar_y + bar_h - 14.0)), 10, fill_col, true)
	var mrg_sign := "+" if margin >= 0.0 else ""
	_label("%s%s MRG" % [mrg_sign, _fmt_dist_compact(margin)], Vector2(lx, bar_y + bar_h + 14.0), 10, fill_col, true)
	if flying_aft and rec_thr > 1.0:
		_label("BRN %.0f%%" % rec_thr, Vector2(bar_x + 13.0, bar_y + bar_h - 4.0), 9, AMBER, true)
	elif t_to_flip != null and float(t_to_flip) > 0.5 and float(t_to_flip) < 600.0:
		_label("FLP %.0fs" % float(t_to_flip), Vector2(bar_x + 13.0, bar_y + bar_h - 4.0), 9, AMBER, true)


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
				var pr := _project(disp_g, bounds, nose)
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
					var vpr := _project(vdir, bounds, nose)
					if not vpr.behind:
						var vc := Color("7ce8ff")
						_line([vpr.at + Vector2(0, -6), vpr.at + Vector2(6, 0), vpr.at + Vector2(0, 6), vpr.at + Vector2(-6, 0), vpr.at + Vector2(0, -6)], vc, 1.4)
						_label("W%d" % (i + 1), vpr.at + Vector2(8, 3), 9, vc, true)
	var fp: Variant = pc.get("flip_point_m")
	if fp is Array and fp.size() == 3 and str(pc.get("arrival_mode", "RENDEZVOUS")) != "FLYBY":
		var fdir := _sim_to_godot_vec(Vector3(float(fp[0]), float(fp[1]), float(fp[2])) - ship_pos)
		if fdir.length_squared() > 1.0:
			var fpr := _project(fdir, bounds, nose)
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


func _draw_alert_and_subs_hud(view: Vector2, ship_pos: Vector3, ship_vel: Vector3, gravs: Array) -> void:
	var origin := LayoutRails.alert_origin(view, not _shakedown_dict().is_empty(), _local.get("orientation_inset_rect", Rect2()))
	var x_in := origin.x
	var alerts: Variant = _snapshot.get("alerts")
	var y_al := origin.y
	if alerts is Array:
		var unread: Array = []
		for a in alerts:
			if a is Dictionary and not bool(a.get("acked", false)):
				if _training() and a.get("code") == "SHK_HUD_TRIP" and _snapshot.get("hud_bus_online", false):
					continue # A restored display keeps the event in history, without repeating the recovery instruction.
				unread.push_back(a)
		var shown := mini(unread.size(), 2)
		for i in range(shown):
			var al: Dictionary = unread[unread.size() - 1 - i]
			var sev := str(al.get("severity", "INFO")).to_upper()
			var col := WARNING if sev in ["WARNING", "CRITICAL", "ERROR"] else AMBER
			_round_panel(Rect2(x_in, y_al, 310, 22), PANEL, 6)
			_label(_alert_caption(al), Vector2(x_in + 8, y_al + 15), 10, col, true, 294)
			y_al += 26.0
	var dom := _dominant_gravity_source(ship_pos, gravs)
	if not dom.is_empty():
		var gp := _to_vec3(dom.get("position_m", [0.0, 0.0, 0.0]))
		var r_v := ship_pos - gp
		var r_m := r_v.length()
		var rad_m := float(dom.get("radius_m", 1.0))
		if r_m <= rad_m * 1.35 and r_v.dot(ship_vel) < -2.0:
			_round_panel(Rect2(x_in, y_al, 260, 22), PANEL, 6)
			_label("LOW ALT %.0fm · RADIAL SINK" % maxf(0.0, r_m - rad_m), Vector2(x_in + 8, y_al + 15), 10, WARNING, true, 244)
	var details := _contact_detail_rect(view)
	if not details.has_area():
		return
	var subs: Variant = _snapshot.get("subsystems")
	if subs is Dictionary and not subs.is_empty():
		var bx := details.position.x
		var by := details.end.y + (6.0 if view.x >= 1100.0 else 8.0)
		_round_panel(Rect2(bx, by, 246.0, 24.0), PANEL, 6)
		var pairs := [["drive_a", "DA"], ["drive_b", "DB"], ["reactor", "RC"], ["radiators", "RD"], ["sensors", "SN"], ["pd_turret", "PD"], ["rcs_quad", "CS"], ["optics_cam", "OP"]]
		var cx := bx + 8.0
		for pair in pairs:
			var st := str(subs.get(pair[0], {}).get("status", "NOMINAL"))
			var scol := WARNING if st in ["OFFLINE", "DESTROYED"] else (AMBER if st == "DEGRADED" else TEAL)
			_label(pair[1], Vector2(cx, by + 16), 10, scol, true)
			cx += 29.5
		var comps_v: Variant = _snapshot.get("compartments")
		var py := by + 28.0
		if comps_v is Dictionary and not comps_v.is_empty():
			_round_panel(Rect2(bx, py, 246.0, 22.0), PANEL, 6)
			var astatus := str(comps_v.get("atmo_status", "PRESSURIZED"))
			var fcnt := int(comps_v.get("fire_count", 0))
			var bcnt := int(comps_v.get("breach_count", 0))
			var vcnt := int(comps_v.get("vacuum_count", 0))
			var acol := WARNING if (fcnt > 0 or bcnt > 0) else (Color("7ce8ff") if vcnt > 0 else TEAL)
			var atxt := "ATMO %s" % astatus if astatus in ["PRESSURIZED", "VACUUM"] else "%s (%dV/%dF)" % [astatus, vcnt, fcnt]
			_label(atxt, Vector2(bx + 8.0, py + 15.0), 10, acol, true, 140.0)
			var doses := int(_snapshot.get("juice_doses", 3))
			var j_act := bool(_snapshot.get("juice_active", false))
			var stim := float(_snapshot.get("stim_load", 0.0))
			var eff_g := float(_snapshot.get("effective_max_safe_g", 1.5))
			var jtxt := "JCE %.1fG*" % eff_g if j_act else ("STIM %.0f%%" % [stim * 100.0] if stim >= 0.45 else "JCE %d" % doses)
			var jcol := WARNING if stim >= 0.72 else (Color("62f5a8") if j_act else AMBER)
			_label(jtxt, Vector2(bx + 152.0, py + 15.0), 10, jcol, true, 88.0)
			py += 25.0
		var blind := bool(_snapshot.get("pdc_blind_arc", false))
		var jam_on := bool(_snapshot.get("jammer_active", false))
		var iff_m := str(_snapshot.get("iff_mode", "COALITION"))
		var comms_v: Variant = _snapshot.get("pending_comms")
		var q_cnt: int = comms_v.size() if comms_v is Array else 0
		if blind or jam_on or iff_m in ["MERCHANT", "DARK", "CUSTOM"] or q_cnt > 0:
			_round_panel(Rect2(bx, py, 246.0, 20.0), PANEL, 6)
			var ew_parts := PackedStringArray()
			if blind:
				ew_parts.push_back("PDC BLIND·ROLL")
			if jam_on:
				ew_parts.push_back("JAM ON")
			if iff_m in ["MERCHANT", "DARK", "CUSTOM"]:
				ew_parts.push_back("IFF %s" % iff_m.left(4))
			if q_cnt > 0 and comms_v is Array:
				var first_c: Dictionary = comms_v[0] if comms_v[0] is Dictionary else {}
				ew_parts.push_back("TX %d %.1fs%s" % [q_cnt, float(first_c.get("eta_s", 0.0)), "!" if bool(first_c.get("occluded", false)) else ""])
			var ew_col := WARNING if blind else AMBER
			_label(" · ".join(ew_parts), Vector2(bx + 8.0, py + 14.0), 10, ew_col, true, 230.0)


func _draw_target_cpa(box: Rect2, ship_pos: Vector3, ship_vel: Vector3, tracks: Dictionary) -> void:
	var tid := selected_target_id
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
	var risk := str(matched_cpa.get("risk", "CRITICAL" if (d_cpa <= 150.0 and t_cpa <= 60.0) else ("CAUTION" if d_cpa <= 400.0 else "LOW")))
	_round_panel(box, PANEL, 10)
	if risk == "CRITICAL":
		draw_rect(box, _remap_color(ALERT_RED), false, 1.5)
	var col := WARNING if tr.get("hostile", false) else TEAL
	if _training():
		_label("%s · %s" % [ReadoutLabels.text(tid), _fmt_dist_compact(dist_m)], box.position + Vector2(10, 20), 11, col, true, 228)
		_label("Relative %.1f · Closing %+.1f m/s" % [v_rel, cls], box.position + Vector2(10, 37), 10, INK, true, 228)
		_label("Nearest pass %.0f m in %.0f s" % [d_cpa, t_cpa], box.position + Vector2(10, 52), 10, WARNING if risk == "CRITICAL" else LAVENDER, true, 228)
		return
	_label("TGT %s · %s" % [tid.to_upper(), "%.1fkm" % (dist_m / 1000.0) if dist_m >= 1000.0 else "%.0fm" % dist_m],
		box.position + Vector2(10, 20), 11, col, true, 228)
	_label("VREL %.1fm/s · CLS %+.1fm/s" % [v_rel, cls], box.position + Vector2(10, 37), 10, INK, true, 228)
	var cpa_s := "CPA %.0fm %s%s" % [d_cpa, "IN %.0fs" % t_cpa if t_cpa > 0.5 else "(NOW)", " · RISK" if risk == "CRITICAL" else ""]
	var cpa_col := ALERT_RED if risk == "CRITICAL" else (AMBER if risk == "CAUTION" else LAVENDER)
	_label(cpa_s, box.position + Vector2(10, 52), 10, cpa_col, true, 228)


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
	var fx := 258.0 if get_viewport_rect().size.x >= 1100.0 else 28.0
	if frame_vel.length_squared() < 0.04 and gravs.is_empty():
		_label("FRAME %s [O]%s" % [ReadoutLabels.text(orbit_frame), orbit_tag], Vector2(fx, 114), 10, LAVENDER, true)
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
			var pr := _project(disp_g, bounds, nose)
			if not pr.behind:
				pts.push_back(pr.at)
				draw_circle(pr.at, 2.5, LAVENDER)
	if pts.size() >= 2:
		_line(Array(pts), Color(LAVENDER.r, LAVENDER.g, LAVENDER.b, 0.7), 1.3)
	var fx2 := 258.0 if get_viewport_rect().size.x >= 1100.0 else 28.0
	_label("FRAME %s [O]%s" % [ReadoutLabels.text(orbit_frame), orbit_tag], Vector2(fx2, 114), 10, LAVENDER, true)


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


func _project(direction: Vector3, bounds: Rect2, center: Vector2) -> Dictionary:
	var norm := direction.normalized()
	var local_direction := camera.quaternion.inverse() * norm
	var projected: Vector2
	var behind := local_direction.z >= -0.001
	if behind:
		var tangent := Vector2(local_direction.x, -local_direction.y)
		if tangent.length_squared() < 0.0001:
			tangent = Vector2.DOWN
		projected = center + tangent.normalized() * bounds.size.length()
	else:
		projected = camera.unproject_position(norm * 10.0)
	var offset := projected - center
	var edge := not bounds.has_point(projected)
	if edge:
		var scale_x := (bounds.end.x - center.x if offset.x >= 0 else center.x - bounds.position.x) / maxf(absf(offset.x), 0.001)
		var scale_y := (bounds.end.y - center.y if offset.y >= 0 else center.y - bounds.position.y) / maxf(absf(offset.y), 0.001)
		projected = center + offset * minf(scale_x, scale_y)
	return {"at": projected, "edge": edge, "behind": behind, "direction": offset.normalized()}


func _marker(marker: Dictionary, color: Color, caption: String, velocity: bool, style: String = "", locked: bool = false) -> void:
	var at: Vector2 = marker.at
	var size := 12.0 if velocity else 20.0
	var rcol := _remap_color(color)
	var effective_style := style if not style.is_empty() else ("prograde" if velocity else "target")
	if marker.edge:
		var tip: Vector2 = marker.direction * 8.0
		var flank := tip.orthogonal()
		_line([at - tip + flank, at + tip, at - tip - flank], color, 2.0)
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
	var label_size := _mono.get_string_size(label_text, HORIZONTAL_ALIGNMENT_LEFT, -1, 12)
	var label_at := at + Vector2(-label_size.x - 24, 5) if velocity else at + Vector2(24, 5)
	if effective_style == "retrograde" and locked and not marker.edge and not marker.behind:
		label_at = at + Vector2(-label_size.x * 0.5, -(size + 26.0))
	if label_at.x + label_size.x > get_viewport_rect().size.x - 35.0:
		label_at.x = at.x - label_size.x - 24
	if label_at.x < 35.0:
		label_at.x = at.x + 24
	if _training() and style == "prograde":
		lesson_markers["prograde_retro"] = Rect2(at - Vector2(24, 24), Vector2(48, 48)).merge(Rect2(label_at - Vector2(4, 12), label_size + Vector2(8, 0)))
	var cap_col := EMERALD if (effective_style == "retrograde" and locked and not marker.edge and not marker.behind) else color
	_round_panel(Rect2(label_at.x - 4, label_at.y - 12, label_size.x + 8, 16), PANEL, 4)
	_label(label_text, label_at, 12, cap_col, true)


func _drive_panel(at: Vector2, width: float) -> void:
	_panel(at, width, "MAIN DRIVE", AMBER)
	var delivered: float = _snapshot.get("delivered", 0.0)
	var requested: float = _snapshot.get("requested", 0.0)
	var available: float = _snapshot.get("available", 0.0)
	_label(_value("delivered", "%3.0f%%", delivered * 100), at + Vector2(16, 80), 42, INK, true)
	_label("DELIVERED", at + Vector2(17, 100), 11, MUTED, true)
	_label("%s N" % _value("delivered_n", "%5.1f", _snapshot.get("delivered_n", 0)), at + Vector2(width * 0.56, 66), 18, AMBER, true)
	_label("%s WANTED  /  %s CAP" % [_value("requested", "%.0f%%", requested * 100), _value("available", "%.0f%%", available * 100)],
		at + Vector2(width * 0.43, 98), 11, MUTED, true)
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
		reason = ", ".join(PackedStringArray(_snapshot.reasons)).replace("_", " ").to_upper()
		if reason.is_empty():
			reason = "OUTPUT AVAILABLE" if _snapshot.armed else "DRIVE CUT"
	_label(reason, at + Vector2(17, 146), 13, WARNING if delivered + 0.001 < requested or _snapshot.get("thermal_trip", false) else AMBER, true, width - 28)
	if _snapshot.get("v", 1) >= 2:
		var temp_k: float = _snapshot.get("drive_temp_k", 300.0)
		var stress: float = float(_snapshot.get("crew_stress", 0.0))
		var g_loc: bool = bool(_snapshot.get("g_loc_active", false))
		var temp_col := WARNING if (g_loc or stress >= 0.75 or temp_k >= _snapshot.get("t_warn_k", 650.0)) else (AMBER if stress >= 0.50 else MUTED)
		var g_val: float = _snapshot.get("accel_g", 0.0)
		var rad_s := "" if _snapshot.get("radiator_deployed", true) else " RAD:RET"
		var stress_s := " G-LOC" if g_loc else (" STR %.0f%%" % [stress * 100.0] if stress >= 0.15 else "")
		_label("FUEL %.0fkg (dV %.0f) %.0fK%s %.2fG%s BUS %.0f%%" % [
			_snapshot.get("main_fuel_kg", 0.0),
			_snapshot.get("remaining_dv_mps", 0.0),
			temp_k,
			rad_s,
			g_val,
			stress_s,
			_snapshot.get("reactor_cap", 1.0) * 100.0,
		], at + Vector2(17, 172), 10, temp_col, true, width - 28)
	else:
		_label("DRIVE %s s    RCS %s s" % [_value("drive_s", "%.1f", _snapshot.get("drive_s", 0)),
			_value("rcs_s", "%.1f", _snapshot.get("rcs_s", 0))], at + Vector2(17, 172), 13, MUTED, true)


func _motion_panel(at: Vector2, width: float) -> void:
	_panel(at, width, "BEACON APPROACH", TEAL)
	var range_m: float = _snapshot.get("range_m", 0.0)
	var range_value := "—" if _snapshot.is_empty() else "%.2f km" % (range_m / 1000.0) if range_m >= 1000.0 else "%.1f m" % range_m
	var timing := ArrivalTiming.readings(_snapshot, bool(_local.get("online", false)) and not bool(_local.get("stale", true)))
	_label(range_value, at + Vector2(16, 67 if timing.eligible else 78), 29 if timing.eligible else 39, INK, true)
	if timing.eligible:
		_label(timing.coast, at + Vector2(17, 84), 10, TEAL, true, width - 30)
		_label(timing.plan, at + Vector2(17, 99), 10, MUTED, true, width - 30)
		_label(timing.action, at + Vector2(17, 114), 10, AMBER, true, width - 30)
	else:
		_label("RANGE", at + Vector2(17, 99), 11, MUTED, true)
	_label("RELATIVE SPEED", at + Vector2(17, 126), 11, MUTED, true)
	_label("CLOSING RATE", at + Vector2(width * 0.53, 126), 11, MUTED, true)
	var closing_mps: float = float(_snapshot.get("closing_mps", 0.0))
	_label(_value("speed_mps", "%.2f m/s", _snapshot.get("speed_mps", 0)), at + Vector2(16, 153), 20, TEAL, true)
	_label(_value("closing_mps", "%+.2f m/s", closing_mps), at + Vector2(width * 0.53, 153), 20, AMBER, true)
	var dock_state := str(_snapshot.get("dock_state", "FREE"))
	var tether_state := str(_snapshot.get("tether_state", "FREE"))
	var berth_id: Variant = _snapshot.get("berth_id")
	if tether_state != "FREE":
		_label("TETHER %s  ·  TENS %.0f / %.0f N" % [
			tether_state, float(_snapshot.get("tether_tension_n", 0.0)), float(_snapshot.get("tether_max_n", 450.0)),
		], at + Vector2(17, 172), 10, AMBER if tether_state == "ATTACHED" else WARNING, true, width - 28)
	elif _snapshot.get("active_service") is Dictionary:
		var svc: Dictionary = _snapshot.active_service
		_label("SERVICE %s (%ds) · HARD LATCH" % [
			str(svc.get("kind", "")).to_upper(), int(ceili(float(svc.get("ticks_left", 0)) / 60.0)),
		], at + Vector2(17, 172), 10, TEAL, true, width - 28)
	elif berth_id != null and (range_m <= 150.0 or dock_state != "FREE"):
		var dm: Dictionary = _snapshot.get("dock_metrics", {})
		var ok := bool(dm.get("corridor_ok", false))
		_label("DOCK %s · LAT %.2fm · ANG %.1f°" % [
			dock_state, float(dm.get("lateral_m", 0.0)), float(dm.get("angle_deg", 0.0)),
		], at + Vector2(17, 172), 10, TEAL if ok or dock_state == "HARD_LATCH" else AMBER, true, width - 28)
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
		if b_state == "OVERSHOOT" or margin < 0.0:
			_label("STOP %.0fm · OVERSHOOT %+.0fm · FLIP!" % [d_stop, margin], at + Vector2(17, 172), 11, ALERT_RED, true, width - 28)
		elif b_state in ["FLIP_NOW", "BURN_NOW"] or range_m <= d_stop * 1.18:
			_label("STOP %.0fm · MRG %+.0fm · FLIP %.1fs!" % [d_stop, margin, t_flip], at + Vector2(17, 172), 11, WARNING, true, width - 28)
		else:
			_label("STOP %.0fm · MRG %+.0fm · FLIP %.1fs" % [d_stop, margin, t_flip], at + Vector2(17, 172), 11, AMBER if range_m <= d_stop * 1.6 else EMERALD, true, width - 28)
	elif _snapshot.get("active_contract_id") != null:
		_label("CONTRACT: %s · CRUISE %dx" % [
			str(_snapshot.get("active_contract_id", "")), int(_snapshot.get("cruise_rate", 1)),
		], at + Vector2(17, 172), 10, AMBER if int(_snapshot.get("cruise_rate", 1)) > 1 else LAVENDER, true, width - 28)
	else:
		_label("+ CLOSING  /  − OPENING", at + Vector2(17, 172), 10, MUTED, true)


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

	var pill_w := 62.0 + _mono.get_string_size(main_txt, HORIZONTAL_ALIGNMENT_LEFT, -1, 11).x + _mono.get_string_size(hotas_txt, HORIZONTAL_ALIGNMENT_LEFT, -1, 10).x + 36.0
	for k in keys:
		pill_w += _mono.get_string_size(str(k), HORIZONTAL_ALIGNMENT_LEFT, -1, 10).x + 18.0
	var bx := width * 0.5 - pill_w * 0.5
	var by := 98.0
	var box := Rect2(bx, by, pill_w, 30.0)
	_round_panel(box, PANEL, 8)
	var border_col := _remap_color(AMBER).lerp(_remap_color(TEAL), pulse * 0.55)
	draw_rect(box, border_col, false, 1.5)

	var x := bx + 10.0
	_round_panel(Rect2(x, by + 5.0, 50.0, 20.0), Color(0.14, 0.24, 0.36, 0.92), 4)
	_label(step_txt, Vector2(x + 6.0, by + 19.0), 10, TEAL, true)
	x += 58.0
	for k in keys:
		var kt := str(k)
		var kw := _mono.get_string_size(kt, HORIZONTAL_ALIGNMENT_LEFT, -1, 10).x + 12.0
		_round_panel(Rect2(x, by + 5.0, kw, 20.0), Color(0.24, 0.18, 0.10, 0.95), 4)
		draw_rect(Rect2(x, by + 5.0, kw, 20.0), _remap_color(AMBER), false, 1.0)
		_label(kt, Vector2(x + 6.0, by + 19.0), 10, AMBER, true)
		x += kw + 6.0
	_label(main_txt, Vector2(x + 2.0, by + 19.0), 11, INK, true)
	if hotas_txt.is_empty():
		return
	x += _mono.get_string_size(main_txt, HORIZONTAL_ALIGNMENT_LEFT, -1, 11).x + 14.0
	var hw := _mono.get_string_size(hotas_txt, HORIZONTAL_ALIGNMENT_LEFT, -1, 10).x + 12.0
	_round_panel(Rect2(x, by + 5.0, hw, 20.0), Color(0.12, 0.14, 0.28, 0.92), 4)
	_label(hotas_txt, Vector2(x + 6.0, by + 19.0), 10, LAVENDER, true)


func _lesson_line(text: String, pos: Vector2, max_width: float, points: int, color: Color) -> void:
	# Keep the instruction intact on the narrow rail, including at larger UI scales.
	var sz := roundi(points * ui_font_scale)
	while sz > 11 and _mono.get_string_size(text, HORIZONTAL_ALIGNMENT_LEFT, -1, sz).x > max_width:
		sz -= 1
	draw_string(_mono, pos, text, HORIZONTAL_ALIGNMENT_LEFT, max_width, sz, _remap_color(color))


func _draw_shakedown_strip(width: float, shk: Dictionary) -> void:
	var lesson: Dictionary = _local.get("lesson", {})
	var detail := str(shk.get("progress_detail", ""))
	var guide: Dictionary = shk.get("guide", {})
	var action := str(lesson.get("action", guide.get("action_hotas" if _local.source == "HOTAS" else "action_kb", "")))
	var feedback := str(_local.get("lesson_feedback", ""))
	var coach: Variant = shk.get("coaching")
	if feedback.is_empty() and not lesson.get("blocked", false) and coach is Dictionary and coach.get("severity") in ["WARNING", "CAUTION"] and _snapshot.get("assist_mode") != "KILL_VELOCITY":
		feedback = str(coach.get("text", ""))
	if lesson.get("blocked", false):
		detail = str(lesson.get("check", ""))
	if _local.get("lesson_panel_open", false) and declutter_mode == "TACTICAL":
		# The open station covers the upper strip. Use the same two lines on the clear dashboard.
		var dash_y := get_viewport_rect().size.y - LayoutRails.dashboard_height_for(get_viewport_rect().size, declutter_mode) - 26.0
		_lesson_line(action, Vector2(44, dash_y + 25), width - 88, 15, AMBER)
		_lesson_line(feedback if feedback else detail, Vector2(44, dash_y + 46), width - 88, 12, TEAL)
		return

	var strip_w := clampf(width - 660.0, 560.0, 740.0)
	var left := (width - strip_w) * 0.5
	var inset: Rect2 = _local.get("orientation_inset_rect", Rect2())
	if inset.has_area() and inset.position.x < left and inset.end.y > 96.0:
		var shift := maxf(0.0, inset.end.x + 10.0 - left)
		left += shift
		strip_w -= shift
	var box := Rect2(left, 96, strip_w, 64)
	_round_panel(box, PANEL, 8)
	var statuses: Dictionary = shk.get("statuses", {})
	var count := int(shk.get("gate_count", 12))
	var index := int(shk.get("gate_index", 0))
	var title := "Lesson %d of %d  ·  %s" % [index + 1, count, str(shk.get("gate_title", ""))]
	_lesson_line(title, box.position + Vector2(12, 17), strip_w - 188, 12, INK)
	# Each segment keeps its own result. Only the active segment shows partial progress.
	for i in range(count):
		var status := str(statuses.get("M0.%d" % (i + 1), "PENDING"))
		var mark := Rect2(box.end.x - 12 - (count - i) * 14, box.position.y + 10, 11, 5)
		var base := EMERALD if status == "CERTIFIED" else (LAVENDER if status == "SKIPPED" else APERTURE)
		draw_rect(mark, _remap_color(base))
		if i == index:
			draw_rect(mark.grow(1.0), _remap_color(AMBER), false)
			mark.size.x *= clampf(float(shk.get("progress", 0.0)), 0.0, 1.0)
			draw_rect(mark, _remap_color(AMBER))
	_lesson_line(action, box.position + Vector2(12, 39), strip_w - 24, 15, AMBER)
	_lesson_line(feedback if feedback else detail, box.position + Vector2(12, 56), strip_w - 24, 12, WARNING if feedback else TEAL)


func _control_panel(at: Vector2, width: float) -> void:
	var mode := str(_snapshot.get("mode", "manual")).to_upper()
	_panel(at, width, "%s INPUT" % mode, LAVENDER)
	var trim: Dictionary = _local.demand
	var rcs: Array = _snapshot.get("rcs_delivered_n", [0.0, 0.0, 0.0])
	var rate: Array = _snapshot.get("rate_rad_s", [0.0, 0.0, 0.0])
	_label("%s  /  LEVER %.0f%%" % [_local.source, trim.throttle * 100], at + Vector2(17, 61), 15, INK, true)
	_label("RCS XYZ   %+5.1f %+5.1f %+5.1f N" % rcs, at + Vector2(17, 84), 13, TEAL, true)
	_label("RATE XYZ  %+5.1f %+5.1f %+5.1f °/s" % [rad_to_deg(rate[0]), rad_to_deg(rate[1]), rad_to_deg(rate[2])],
		at + Vector2(17, 104), 13, TEAL, true)
	if _local.source == "HOTAS":
		_label(_local.activity, at + Vector2(17, 126), 11, MUTED, true, width - 29)
	else:
		if declutter_mode == "FULL":
			_label("PITCH ↑↓  YAW ←→  ROLL Q/E", at + Vector2(17, 126), 12, MUTED, true)
			_label("RCS W/S  A/D  R/F    THROTTLE [ ]", at + Vector2(17, 146), 12, MUTED, true)
	if _snapshot.get("v", 1) >= 2:
		var sas_tag := "SAS" if _snapshot.get("sas_enabled", true) else "RAW"
		var att_s := ""
		if _snapshot.has("heading_deg"):
			att_s = "H%03d P%+02d  " % [int(round(float(_snapshot.get("heading_deg", 0.0)))) % 360, int(round(float(_snapshot.get("pitch_deg", 0.0))))]
		elif not _pose.is_empty() and _pose.get("orientation") is Quaternion:
			var ori: Quaternion = _pose.get("orientation")
			var eul: Vector3 = ori.get_euler()
			att_s = "H%03d P%+02d  " % [int(posmod(rad_to_deg(eul.y), 360.0)), int(rad_to_deg(eul.x))]
		_label("%sI DCK · N ALN · J ORB · ; ACK · TAB TGT · %s" % [att_s, sas_tag], at + Vector2(17, 172), 10, LAVENDER, true, width - 29)
	else:
		var device_label: String = _local.mapping
		_label("F2  %s" % device_label, at + Vector2(17, 172), 10, LAVENDER, true, width - 29)


func _footer(view: Vector2) -> void:
	var base := view.y - 10.0
	var keys := "ESC MENU   ENTER CLAIM/ARM   SPACE CUT   G/B/N/J ASSIST   F11 CIC   ~ SHIPOS   F6 ENG   F7 OPS   F5 RESET"
	if _training():
		keys = "Esc · Menu    Space · Cut drive    V · Display detail    ? · Explain instruments    F5 · Restart"
	var lesson: Dictionary = _local.get("lesson", {})
	if _local.get("lesson_panel_open", false) and declutter_mode != "TACTICAL" and not lesson.is_empty() and _snapshot.get("hud_bus_online", true) and not _snapshot.get("finished", false) and _shakedown_dict().get("mode") != "VETERAN":
		# Full and minimal modes have no spare ribbon. Keep the action clear of station drawers.
		_lesson_line(lesson.action, Vector2(30, base), view.x - 360, 13, AMBER)
	else:
		_label(keys, Vector2(30, base), 11, MUTED, true, view.x - 360)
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
	var width := _mono.get_string_size(identity, HORIZONTAL_ALIGNMENT_LEFT, -1, 11).x
	_label(identity, Vector2(view.x - width - 30, base), 11, LAVENDER, true)


func _panel(at: Vector2, width: float, title: String, color: Color) -> void:
	var h := LayoutRails.dashboard_height_for(get_viewport_rect().size, declutter_mode)
	_round_panel(Rect2(at, Vector2(width, h)), PANEL, 10)
	draw_line(at + Vector2(16, 32), at + Vector2(width - 16, 32), APERTURE, 1.0)
	draw_line(at + Vector2(17, 32), at + Vector2(56, 32), color, 2.0)
	_label(title, at + Vector2(17, 23), 13, color, true)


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


func _label(content: String, at: Vector2, font_size: int, color: Color, mono: bool = false, width: float = -1) -> void:
	var scaled_sz := maxi(8, int(round(float(font_size) * ui_font_scale)))
	draw_string(_mono if mono else _font, at, content, HORIZONTAL_ALIGNMENT_LEFT, width, scaled_sz, _remap_color(color))


func _fill_poly(points: Array, color: Color) -> void:
	draw_colored_polygon(PackedVector2Array(points), _remap_color(color))


func _line(points: Array, color: Color, width: float) -> void:
	draw_polyline(PackedVector2Array(points), _remap_color(color), width, true)
