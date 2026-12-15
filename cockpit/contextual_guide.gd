extends Control
## Sprint 49 (ADR-053): 6-Question Chamfered Contextual Spotlight Overlay,
## Animated Callout Leader Arrows, Directional Turn Chevrons & Expandable Physics Drawer.
## Strictly read-only presentation driven by authoritative Python shakedown & nav_guidance telemetry.

signal mute_toggled(muted: bool)
signal physics_toggled(expanded: bool)
signal inspector_requested

const ExpanseTheme = preload("res://theme/expanse_theme.gd")
const ExpanseTokens = preload("res://theme/expanse_tokens.gd")
const LayoutRails = preload("res://theme/layout_rails.gd")

const GATE_PHYSICS := {
	"M0.1": {"eq": "ARM_READY = OWNED ∧ NEUTRAL_INPUT ∧ DEADMAN_OK", "note": "Zero-input barrier prevents runaway burns on stick plug-in or reconnect."},
	"M0.2": {"eq": "θ_fov = 2·atan(h / 2f)  |  0° Boresight = Hull +X", "note": "All nav markers project from true inertial quaternions onto the combiner."},
	"M0.3": {"eq": "τ = I · α  (SAS: τ_damp = -k_d · ω)", "note": "In vacuum, angular momentum L = I·ω persists forever until counter-torqued."},
	"M0.4": {"eq": "a_rcs = F_rcs / m  (independent of Nose q)", "note": "6-DOF cold-gas thrusters shift position along body axes without turning."},
	"M0.5": {"eq": "Δv = v_e · ln(m_0 / m_1)  |  F = 0 ⇒ v = const", "note": "Newton's 1st Law: cutting throttle enters zero-fuel ballistic coast."},
	"M0.6": {"eq": "∠sep = acos(clamp(f̂ · v̂, -1, 1))", "note": "Rotating with RCS changes heading f̂ without altering velocity vector v̂."},
	"M0.7": {"eq": "d_stop = v² / (2·a_brake) + v · t_flip", "note": "Stopping distance grows with the SQUARE of speed — 2× speed = 4× distance!"},
	"M0.8": {"eq": "v_rel = v_ship - v_tgt  |  r_rel = r_tgt - r_ship", "note": "Rendezvous requires matching BOTH position AND relative velocity vector."},
	"M0.9": {"eq": "dT/dt = (P_waste - P_rad) / C_th", "note": "Radiators reject heat into vacuum; high temps derate thrust before thermal trip."},
	"M0.10": {"eq": "R_det = R_base · E_ir · M_mode  (PING = 10×)", "note": "Active radar / LIDAR resolves cold hulls but spikes your own IR/EM signature."},
	"M0.11": {"eq": "Offset ≤ 0.75 m · Nose ≤ 8° · Closing ≤ 0.35 m/s", "note": "Check roll, sideways drift and range on the docking scope, too."},
	"M0.12": {"eq": "BUS_EMERGENCY ⊥ HUD_GLASS  →  ShipOS (~) LIVE", "note": "Emergency battery keeps ShipOS command line live through total HUD blackout."},
}

var palette_mode := "DEFAULT"
var ui_font_scale := 1.0
var hints_muted := false
var physics_expanded := false
var card_rect := Rect2()
var target_anchor := Vector2.ZERO
var target_highlight_rect := Rect2()
var active_gate_id := ""
var active_source := "KEYBOARD"

var _snapshot: Dictionary = {}
var _local: Dictionary = {}
var _layout: Dictionary = {}
var _font: Font
var _mono: Font

var _card: PanelContainer
var _hdr_lbl: Label
var _src_badge: Label
var _what_lbl: Label
var _measures_lbl: Label
var _why_lbl: Label
var _action_lbl: Label
var _confirm_lbl: Label
var _phys_box: VBoxContainer
var _eq_lbl: Label
var _live_math_lbl: Label
var _wrong_lbl: Label
var _phys_btn: Button
var _mute_btn: Button
var _insp_btn: Button


func _ready() -> void:
	set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	mouse_filter = Control.MOUSE_FILTER_IGNORE
	_font = ExpanseTheme.display_bold()
	_mono = ExpanseTheme.mono_font()
	_build_card()
	visible = false


func _build_card() -> void:
	_card = PanelContainer.new()
	_card.custom_minimum_size = Vector2(344.0, 0.0)
	_card.mouse_filter = Control.MOUSE_FILTER_PASS
	_card.theme = ExpanseTheme.build_theme(palette_mode, ui_font_scale)
	ExpanseTheme.apply_glass_panel(_card, "accent_teal", palette_mode, 10, 2)
	add_child(_card)

	var vbox := VBoxContainer.new()
	vbox.add_theme_constant_override("separation", 4)
	vbox.mouse_filter = Control.MOUSE_FILTER_PASS
	_card.add_child(vbox)

	var hdr := HBoxContainer.new()
	hdr.add_theme_constant_override("separation", 6)
	vbox.add_child(hdr)

	_hdr_lbl = Label.new()
	_hdr_lbl.text = "Flight guide"
	_hdr_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_hdr_lbl.add_theme_font_override("font", _font)
	_hdr_lbl.add_theme_font_size_override("font_size", 12)
	_hdr_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_teal"))
	hdr.add_child(_hdr_lbl)

	_src_badge = Label.new()
	_src_badge.text = "KEYBOARD"
	_src_badge.add_theme_font_override("font", _mono)
	_src_badge.add_theme_font_size_override("font_size", 9)
	_src_badge.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_lavender"))
	hdr.add_child(_src_badge)

	vbox.add_child(HSeparator.new())

	_what_lbl = _mk_row(vbox, "WHAT", Color("f2ecdf"), 12)
	_measures_lbl = _mk_row(vbox, "MEASURES", Color("c8d3e6"), 12)
	_why_lbl = _mk_row(vbox, "WHY NOW", Color("c8d3e6"), 12)
	_action_lbl = _mk_row(vbox, "ACTION", Color("ffb275"), 12)
	_confirm_lbl = _mk_row(vbox, "CONFIRM", Color("62f5a8"), 12)

	_phys_box = VBoxContainer.new()
	_phys_box.add_theme_constant_override("separation", 3)
	_phys_box.visible = false
	vbox.add_child(_phys_box)
	_phys_box.add_child(HSeparator.new())
	_eq_lbl = _mk_row(_phys_box, "PHYSICS", Color("7ce8ff"), 10)
	_live_math_lbl = _mk_row(_phys_box, "LIVE", Color("8de4dd"), 10)
	_wrong_lbl = _mk_row(_phys_box, "IF WRONG", Color("fd826b"), 10)

	var foot := HBoxContainer.new()
	foot.add_theme_constant_override("separation", 5)
	vbox.add_child(foot)

	_phys_btn = _mk_btn("+ PHYSICS [ALT+F1]", Color("7ce8ff"), func() -> void: toggle_physics_drawer())
	foot.add_child(_phys_btn)
	_insp_btn = _mk_btn("[?] INSPECT", Color("62f5a8"), func() -> void: inspector_requested.emit())
	foot.add_child(_insp_btn)
	_mute_btn = _mk_btn("HIDE [ALT+H]", Color("a0a9bc"), func() -> void: set_hints_muted(true))
	foot.add_child(_mute_btn)


func _mk_row(parent: VBoxContainer, tag: String, col: Color, sz: int) -> Label:
	var l := Label.new()
	l.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	l.custom_minimum_size = Vector2(286.0, 0.0)
	l.add_theme_font_override("font", _mono)
	l.add_theme_font_size_override("font_size", sz)
	l.add_theme_color_override("font_color", col)
	l.text = "%s: —" % tag
	parent.add_child(l)
	return l


func _mk_btn(txt: String, col: Color, cb: Callable) -> Button:
	var b := Button.new()
	b.text = txt
	b.focus_mode = Control.FOCUS_NONE
	b.add_theme_font_override("font", _mono)
	b.add_theme_font_size_override("font_size", 9)
	b.add_theme_color_override("font_color", col)
	b.pressed.connect(cb)
	return b


func set_palette_mode(mode: String) -> void:
	palette_mode = ExpanseTokens.normalize_mode(mode)
	if _card != null:
		_card.theme = ExpanseTheme.build_theme(palette_mode, ui_font_scale)
		ExpanseTheme.apply_glass_panel(_card, "accent_teal", palette_mode, 10, 2)
		_hdr_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_teal"))
		_action_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_amber"))
		_confirm_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_green"))
		_wrong_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "danger"))
	queue_redraw()


func set_ui_scale(scale_val: float) -> void:
	ui_font_scale = clampf(scale_val, 0.85, 1.45)
	if _card != null:
		_card.theme = ExpanseTheme.build_theme(palette_mode, ui_font_scale)
	queue_redraw()


func toggle_physics_drawer() -> bool:
	physics_expanded = not physics_expanded
	if _phys_box != null:
		_phys_box.visible = physics_expanded
	if _phys_btn != null:
		_phys_btn.text = ("- PHYSICS [ALT+F1]" if physics_expanded else "+ PHYSICS [ALT+F1]")
	physics_toggled.emit(physics_expanded)
	_reposition_card()
	queue_redraw()
	return physics_expanded


func set_hints_muted(muted: bool) -> void:
	hints_muted = muted
	mute_toggled.emit(hints_muted)
	if hints_muted:
		visible = false
	queue_redraw()


func should_show(snapshot: Dictionary, hud_online: bool, holo_open: bool, lobby_open: bool, inspector_open: bool) -> bool:
	if hints_muted or not hud_online or holo_open or lobby_open or inspector_open:
		return false
	if snapshot.is_empty() or bool(snapshot.get("finished", false)):
		return false
	var shk_v: Variant = snapshot.get("shakedown")
	if not (shk_v is Dictionary):
		return false
	var shk: Dictionary = shk_v
	if bool(shk.get("completed", false)):
		return false
	# Only show the full 6-question spotlight card in CADET mode; QUALIFIED & VETERAN keep cockpit clean
	return str(shk.get("mode", "CADET")).to_upper() == "CADET"


func update_guide(snapshot: Dictionary, local: Dictionary, layout: Dictionary, show_now: bool) -> void:
	_snapshot = snapshot
	_local = local
	_layout = layout
	visible = show_now
	if not show_now:
		return
	var shk_v: Variant = snapshot.get("shakedown")
	if not (shk_v is Dictionary):
		visible = false
		return
	var shk: Dictionary = shk_v
	var gid := str(shk.get("gate_id", "M0.1"))
	var gshort := str(shk.get("gate_short", ""))
	active_gate_id = gid
	active_source = str(local.get("source", "KEYBOARD")).to_upper()
	var is_hotas := (active_source == "HOTAS")
	var mapping_s := str(local.get("mapping", "VKB HOTAS"))

	_hdr_lbl.text = str(shk.get("gate_title", gshort))
	_src_badge.text = ("VKB · " + mapping_s.left(14)) if is_hotas else "KEYBOARD"

	var guide: Dictionary = shk.get("guide", {}) if shk.get("guide") is Dictionary else {}
	var lesson: Dictionary = local.get("lesson", {})
	_what_lbl.text = str(guide.get("what", ""))
	_measures_lbl.text = str(guide.get("measures", ""))
	_why_lbl.text = str(guide.get("why", ""))
	_action_lbl.text = str(lesson.get("action", guide.get("action_hotas" if is_hotas else "action_kb", "")))
	_confirm_lbl.text = str(lesson.get("check", guide.get("confirm", "")))

	var pinfo: Dictionary = GATE_PHYSICS.get(gid, {}) if GATE_PHYSICS.has(gid) else {}
	_eq_lbl.text = "EQ: %s" % str(pinfo.get("eq", "F = m · a"))
	_live_math_lbl.text = "LIVE: %s" % _format_live_physics(gid, snapshot)
	_wrong_lbl.text = str(guide.get("if_wrong", ""))

	_reposition_card()
	_compute_target_anchor(gid)
	queue_redraw()


func _format_live_physics(gid: String, snap: Dictionary) -> String:
	var spd := float(snap.get("speed_mps", 0.0))
	var mass := float(snap.get("mass_kg", 1000.0))
	var ng_v: Variant = snap.get("nav_guidance")
	var ng: Dictionary = ng_v if ng_v is Dictionary else {}
	match gid:
		"M0.3":
			var r_v: Array = snap.get("rate_rad_s", [0.0, 0.0, 0.0])
			var deg_s := rad_to_deg(Vector3(float(r_v[0]), float(r_v[1]), float(r_v[2])).length()) if r_v.size() == 3 else 0.0
			return "ω = %.1f °/s · SAS = %s" % [deg_s, "ON" if bool(snap.get("sas_enabled", true)) else "OFF (RAW)"]
		"M0.4":
			var rcs: Array = snap.get("rcs_delivered_n", [0.0, 0.0, 0.0])
			var fn := Vector3(float(rcs[0]), float(rcs[1]), float(rcs[2])).length() if rcs.size() == 3 else 0.0
			return "F_rcs = %.0f N · m = %.0f kg · v = %.2f m/s" % [fn, mass, spd]
		"M0.5":
			return "v = %.1f m/s · Δv_rem = %.0f m/s · THR = %.0f%%" % [spd, float(snap.get("remaining_dv_mps", 0.0)), float(snap.get("delivered", 0.0)) * 100.0]
		"M0.6":
			return "∠sep = %.1f° · v = %.1f m/s · THR = %.0f%%" % [float(ng.get("prograde_err_deg", 0.0)), spd, float(snap.get("delivered", 0.0)) * 100.0]
		"M0.7":
			var dstop: Variant = ng.get("d_stop_m")
			var mrg: Variant = ng.get("brake_margin_m")
			var ds_s := "%.0fm" % float(dstop) if dstop != null else "--"
			var mr_s := "%+.0fm" % float(mrg) if mrg != null else "--"
			return "v=%.1fm/s · d_stop=%s · MRG=%s · RET=%.1f°" % [spd, ds_s, mr_s, float(ng.get("retro_err_deg", 180.0))]
		"M0.8":
			return "RNG = %.0f m · v_rel = %.1f m/s · CLS = %+.1f m/s" % [float(snap.get("range_m", 0.0)), spd, float(snap.get("closing_mps", 0.0))]
		"M0.9":
			return "T_drv = %.0f K · RAD = %s · COOL = %s" % [float(snap.get("drive_temp_k", 300.0)), "DEPLOYED" if bool(snap.get("radiator_deployed", true)) else "RETRACTED", str(snap.get("radiator_mode", "BALANCED"))]
		"M0.10":
			return "MODE = %s · IR = %.1f kW · PING = %.1fs" % [str(snap.get("sensor_mode", "PASSIVE")), float(snap.get("ir_signature_kw", 0.0)), float(snap.get("sensor_ping_ticks", 0)) / 60.0]
		"M0.11":
			var dm: Dictionary = snap.get("dock_metrics", {}) if snap.get("dock_metrics") is Dictionary else {}
			return "LAT = %.2fm · ANG = %.1f° · STATE = %s" % [float(dm.get("lateral_m", 0.0)), float(dm.get("angle_deg", 0.0)), str(snap.get("dock_state", "FREE"))]
		"M0.12":
			return "HUD_BUS = %s · DRIFT = %.2f m/s" % ["ONLINE" if bool(snap.get("hud_bus_online", true)) else "OFFLINE", spd]
		_:
			return "HELM = %s · ARMED = %s · m = %.0f kg" % [str(snap.get("role", "OBSERVER")).to_upper(), "YES" if bool(snap.get("armed", false)) else "NO", mass]


func _reposition_card() -> void:
	if _card == null:
		return
	var vp: Vector2 = _layout.get("viewport", get_viewport_rect().size)
	if vp.x <= 1.0 or vp.y <= 1.0:
		vp = Vector2(1280.0, 760.0)
	var dash_r: Rect2 = _layout.get("dashboard", Rect2(24.0, vp.y - 216.0, vp.x - 48.0, 190.0))
	var nav_r: Rect2 = _layout.get("helm_nav", Rect2(24.0, 98.0, 226.0, 396.0))
	var plot_r: Rect2 = _layout.get("helm_plot", Rect2(vp.x - 320.0, 98.0, 296.0, 422.0))
	var pip_r: Rect2 = _layout.get("orientation_pip", Rect2(vp.x - 260.0, 98.0, 236.0, 162.0))

	var margin := 18.0 if vp.x < 1600.0 else 24.0
	var card_w := clampf(vp.x * 0.21, 326.0, 368.0)
	_card.custom_minimum_size.x = card_w
	_card.reset_size()
	var csz := _card.get_combined_minimum_size()
	var card_h := maxf(188.0, csz.y)

	# Keep strictly outside the center 42% clear sightline corridor!
	var center_keepout := Rect2(vp.x * 0.30, vp.y * 0.24, vp.x * 0.40, vp.y * 0.48)
	var right_x := vp.x - card_w - margin
	var left_x := margin
	var low_y := dash_r.position.y - card_h - 12.0

	# Candidate 1: Bottom-Right flank (strictly below OrientationGhostPiP / HelmPlotPanel, above dashboard)
	var cand_br := Rect2(right_x, low_y, card_w, card_h)
	# Candidate 2: Bottom-Left flank (strictly below HelmNavPanel, above dashboard)
	var cand_bl := Rect2(left_x, low_y, card_w, card_h)
	# Candidate 3: Mid-Right rail when right CIC plot is still locked (TIER 0..3)
	var cand_mr := Rect2(right_x, maxf(pip_r.end.y + 12.0, 274.0), card_w, card_h)

	var tier := 5
	var shk_v: Variant = _snapshot.get("shakedown")
	if shk_v is Dictionary:
		tier = int((shk_v as Dictionary).get("hud_tier", 5))
	var right_busy: bool = _local.get("plot_visible", tier >= 4) and plot_r.intersects(cand_br)
	var pip_busy: bool = _local.get("pip_visible", tier >= 2) and pip_r.intersects(cand_br)
	var nav_busy: bool = _local.get("nav_visible", tier >= 1) and nav_r.intersects(cand_bl)

	var chosen := cand_br
	if not right_busy and not pip_busy and not center_keepout.intersects(cand_br):
		chosen = cand_br
	elif not nav_busy and not center_keepout.intersects(cand_bl):
		chosen = cand_bl
	elif tier < 4 and not pip_r.intersects(cand_mr) and cand_mr.end.y <= dash_r.position.y - 8.0:
		chosen = cand_mr
	else:
		# If both wings fill the rails the strip keeps the next action. Never cover a control.
		visible = false
		card_rect = Rect2()
		return

	_card.position = chosen.position
	_card.size = Vector2(card_w, card_h)
	card_rect = Rect2(_card.position, _card.size)


func _compute_target_anchor(gid: String) -> void:
	var vp: Vector2 = _layout.get("viewport", get_viewport_rect().size)
	if vp.x <= 1.0 or vp.y <= 1.0:
		vp = Vector2(1280.0, 760.0)
	var dash_r: Rect2 = _layout.get("dashboard", Rect2(24.0, vp.y - 216.0, vp.x - 48.0, 190.0))
	var nav_r: Rect2 = _layout.get("helm_nav", Rect2(24.0, 98.0, 226.0, 396.0))
	var plot_r: Rect2 = _layout.get("helm_plot", Rect2(vp.x - 320.0, 98.0, 296.0, 422.0))
	var pip_r: Rect2 = _layout.get("orientation_pip", Rect2(vp.x - 260.0, 98.0, 236.0, 162.0))
	var dock_r: Rect2 = _layout.get("cic_dock", Rect2(vp.x * 0.35, 64.0, 560.0, 26.0))
	var scope_r: Rect2 = _layout.get("dock_scope", Rect2(vp.x * 0.5 - 107.0, dash_r.position.y - 224.0, 214.0, 214.0))
	var pw := (vp.x - 82.0) / 3.0
	var drive_r := Rect2(28.0, dash_r.position.y, pw, dash_r.size.y)
	var ctrl_r := Rect2(54.0 + pw * 2.0, dash_r.position.y, pw, dash_r.size.y)
	var nose := vp * 0.5
	# In compact mode the three full dashboard panels do not exist. Follow the visible ribbon.
	var compact: bool = _local.get("declutter") == "TACTICAL"
	var ribbon := Rect2(28, dash_r.position.y + 4, vp.x - 56, 56)
	var point_to_ribbon := compact and gid in ["M0.1", "M0.5", "M0.9", "M0.12"]
	point_to_ribbon = point_to_ribbon or (gid in ["M0.4", "M0.6"] and not _local.get("pip_visible", true))
	point_to_ribbon = point_to_ribbon or (gid in ["M0.8", "M0.10"] and not _local.get("plot_visible", true))
	point_to_ribbon = point_to_ribbon or (gid == "M0.11" and not _local.get("scope_visible", true))
	var markers: Dictionary = _local.get("markers", {})
	point_to_ribbon = point_to_ribbon or (gid == "M0.7" and _local.has("markers") and not markers.has("braking_ladder"))
	if point_to_ribbon:
		target_highlight_rect = ribbon if compact else Rect2(41 + pw, dash_r.position.y, pw, dash_r.size.y)
		target_anchor = Vector2(clampf(card_rect.get_center().x, target_highlight_rect.position.x + 12, target_highlight_rect.end.x - 12), target_highlight_rect.position.y)
		return

	match gid:
		"M0.1":
			target_highlight_rect = ctrl_r
			target_anchor = Vector2(ctrl_r.position.x + ctrl_r.size.x * 0.5, ctrl_r.position.y + 4.0)
		"M0.2", "M0.3":
			if _local.get("nav_visible", false):
				target_highlight_rect = nav_r
				target_anchor = Vector2(nav_r.end.x, nav_r.position.y + nav_r.size.y * 0.38)
			else:
				target_highlight_rect = Rect2(minf(vp.x * 0.42, 468.0) - 114.0, 22, 228, 42)
				target_anchor = Vector2(target_highlight_rect.end.x, target_highlight_rect.get_center().y)
		"M0.4":
			target_highlight_rect = pip_r
			target_anchor = Vector2(pip_r.position.x + pip_r.size.x * 0.5, pip_r.end.y)
		"M0.5":
			target_highlight_rect = drive_r
			target_anchor = Vector2(drive_r.end.x - 24.0, drive_r.position.y + 4.0)
		"M0.6":
			target_highlight_rect = pip_r
			target_anchor = Vector2(pip_r.position.x + pip_r.size.x * 0.5, pip_r.end.y)
		"M0.7":
			target_highlight_rect = markers.get("braking_ladder", Rect2(nose.x - 302.0, nose.y - 76.0, 146.0, 172.0))
			target_anchor = target_highlight_rect.end - Vector2(0, 20)
		"M0.8":
			target_highlight_rect = plot_r
			target_anchor = Vector2(plot_r.position.x, plot_r.position.y + plot_r.size.y * 0.5)
		"M0.9":
			target_highlight_rect = Rect2(nose.x + 86.0, nose.y - 84.0, 62.0, 168.0)
			target_anchor = Vector2(nose.x + 148.0, nose.y + 10.0)
		"M0.10":
			target_highlight_rect = plot_r
			target_anchor = Vector2(plot_r.position.x, plot_r.position.y + plot_r.size.y * 0.45)
		"M0.11":
			target_highlight_rect = scope_r
			target_anchor = Vector2(scope_r.end.x, scope_r.position.y + scope_r.size.y * 0.5)
		"M0.12":
			target_highlight_rect = dock_r
			target_anchor = Vector2(dock_r.position.x + dock_r.size.x * 0.72, dock_r.end.y)
		_:
			target_highlight_rect = Rect2()
			target_anchor = nose


func _draw() -> void:
	if not visible or _snapshot.is_empty():
		return
	var pulse := 0.5 + 0.5 * sin(float(Time.get_ticks_msec()) * 0.0055)
	var teal := ExpanseTokens.color(palette_mode, "accent_teal")
	var amber := ExpanseTokens.color(palette_mode, "accent_amber")
	var coral := ExpanseTokens.color(palette_mode, "danger")
	var leader_col := teal.lerp(amber, pulse * 0.35)

	# 1. Soft non-blocking spotlight chamfer corners on the active target instrument
	if target_highlight_rect.size.x > 8.0 and target_highlight_rect.size.y > 8.0:
		var hr := target_highlight_rect.grow(3.0)
		var bcol := Color(leader_col.r, leader_col.g, leader_col.b, 0.55 + 0.35 * pulse)
		var leg := 14.0
		var corners: Array[Vector2] = [
			Vector2(hr.position.x, hr.position.y),
			Vector2(hr.end.x, hr.position.y),
			Vector2(hr.end.x, hr.end.y),
			Vector2(hr.position.x, hr.end.y),
		]
		var dirs: Array[Vector2] = [Vector2(1, 1), Vector2(-1, 1), Vector2(-1, -1), Vector2(1, -1)]
		for i in range(4):
			var c := corners[i]
			var d := dirs[i]
			draw_line(c, c + Vector2(d.x * leg, 0.0), bcol, 2.0, true)
			draw_line(c, c + Vector2(0.0, d.y * leg), bcol, 2.0, true)

	# 2. Chamfered animated callout leader arrow connecting Spotlight Card to target instrument
	if card_rect.size.x > 10.0 and target_anchor.length_squared() > 1.0:
		var start_pt := _best_card_exit(target_anchor)
		var mid_pt := Vector2(start_pt.x, target_anchor.y) if absf(target_anchor.y - start_pt.y) > absf(target_anchor.x - start_pt.x) else Vector2(target_anchor.x, start_pt.y)
		# Keep leader polyline clear of center sightline radius (r=115px)
		var nose := get_viewport_rect().size * 0.5
		if mid_pt.distance_to(nose) < 120.0:
			mid_pt = Vector2(start_pt.x, clampf(start_pt.y - 26.0, 100.0, get_viewport_rect().size.y - 220.0))
		var lcol := Color(leader_col.r, leader_col.g, leader_col.b, 0.72 + 0.24 * pulse)
		draw_polyline(PackedVector2Array([start_pt, mid_pt, target_anchor]), lcol, 1.6, true)
		draw_circle(start_pt, 3.0, lcol)
		draw_arc(target_anchor, 6.0 + 2.0 * pulse, 0.0, TAU, 20, lcol, 1.5, true)
		draw_circle(target_anchor, 2.5, lcol)

	# 3. Contextual Directional Turn Chevron hugging outer NOSE reticle when turn/flip needed
	_draw_directional_turn_chevron(pulse, amber, coral)


func _best_card_exit(anchor: Vector2) -> Vector2:
	var c := card_rect.get_center()
	if anchor.y < card_rect.position.y - 8.0:
		return Vector2(clampf(anchor.x, card_rect.position.x + 28.0, card_rect.end.x - 28.0), card_rect.position.y)
	if anchor.y > card_rect.end.y + 8.0:
		return Vector2(clampf(anchor.x, card_rect.position.x + 28.0, card_rect.end.x - 28.0), card_rect.end.y)
	if anchor.x < c.x:
		return Vector2(card_rect.position.x, clampf(anchor.y, card_rect.position.y + 24.0, card_rect.end.y - 24.0))
	return Vector2(card_rect.end.x, clampf(anchor.y, card_rect.position.y + 24.0, card_rect.end.y - 24.0))


func _draw_directional_turn_chevron(pulse: float, amber: Color, coral: Color) -> void:
	if active_gate_id not in ["M0.6", "M0.7"] or _local.get("lesson", {}).get("blocked", false):
		return
	var ng_v: Variant = _snapshot.get("nav_guidance")
	if not (ng_v is Dictionary):
		return
	var ng: Dictionary = ng_v
	var need_dir := 0.0
	var col := amber
	var label_s := ""
	if active_gate_id == "M0.7" and float(ng.get("retro_err_deg", 0.0)) > 8.0 and float(_snapshot.get("speed_mps", 0.0)) > 3.0 and _snapshot.get("assist_mode") != "GOTO_TARGET":
		need_dir = 1.0
		col = coral
		label_s = "Turn towards the X"
	elif active_gate_id == "M0.6" and float(ng.get("prograde_err_deg", 0.0)) < 35.0 and float(_snapshot.get("speed_mps", 0.0)) >= 20.0 and float(_snapshot.get("delivered", 0.0)) < 0.02:
		need_dir = 1.0
		col = amber
		label_s = "Turn 35° from travel"
	if need_dir == 0.0:
		return
	var nose := get_viewport_rect().size * 0.5
	var r := 70.0
	var a0 := -0.32
	var a1 := 0.32
	var c_draw := Color(col.r, col.g, col.b, 0.55 + 0.40 * pulse)
	draw_arc(nose, r, a0, a1, 18, c_draw, 2.2, true)
	var tip := nose + Vector2(cos(a1), sin(a1)) * r
	draw_polyline(PackedVector2Array([tip + Vector2(-8.0, -5.0), tip, tip + Vector2(4.0, -8.0)]), c_draw, 2.0, true)
	if _mono != null and not label_s.is_empty():
		var lw := _mono.get_string_size(label_s, HORIZONTAL_ALIGNMENT_LEFT, -1, 10).x
		draw_string(_mono, nose + Vector2(-lw * 0.5, -r - 22.0), label_s, HORIZONTAL_ALIGNMENT_LEFT, -1, 10, c_draw)
