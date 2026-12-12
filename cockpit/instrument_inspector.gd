extends Control
## Sprint 49 (ADR-053): Live On-Demand [?] Instrument Inspector (Pause-Optional, All Modes & Scenarios).
## Click any HUD instrument, symbol, or CIC display to get its 6-question explanation + live physics values.

signal closed
signal instrument_selected(instrument_id: String)

const ExpanseTheme = preload("res://theme/expanse_theme.gd")
const ExpanseTokens = preload("res://theme/expanse_tokens.gd")

const CATALOG := {
	"nose_reticle": {
		"title": "NOSE BORESIGHT RETICLE & HORIZON LADDER (─•─)",
		"what": "Fixed hull +X forward axis, pitch/roll horizon bars, and radial thrust/thermal arcs.",
		"measures": "Where your bow and fixed 0°-gimbal railgun are physically pointing — NOT your direction of travel.",
		"why": "Main Epstein thrust pushes strictly forward along NOSE; railgun shots fire dead-center along NOSE.",
		"controls_kb": "Arrows (Pitch/Yaw) · Q/E (Roll) · Y (SAS On/Off) · P (Fire Fixed Railgun)",
		"controls_hotas": "Right VKB Stick (Pitch/Yaw/Twist Roll) · Y (SAS) · Stage-2 Trigger (Railgun)",
		"confirm": "Center dot steady on target/marker; radial thrust (left) and thermal K (right) inside nominal arcs.",
		"if_wrong": "Assuming NOSE = velocity causes sideways drift and missed braking burns in Newtonian space.",
		"eq": "a_main = (F_main / m) · f̂_nose",
	},
	"prograde_retro": {
		"title": "PROGRADE (○ CYAN) & RETROGRADE (⊗ CORAL) VECTORS",
		"what": "True velocity direction (Cyan ○) and exact opposite braking direction (Coral Red ⊗).",
		"measures": "Actual trajectory through space relative to the active reference frame (TGT-REL / INERTIAL / ORBIT).",
		"why": "Thrusting on ○ speeds you up; flipping 180° onto Coral ⊗ and burning cancels speed cleanly.",
		"controls_kb": "B (Auto Flip Retrograde) · K (Kill Velocity) · O (Cycle Reference Frame)",
		"controls_hotas": "Right VKB Flip 180° onto Coral ⊗ until Emerald Lock Ring (< 3.0°), then throttle smoothly.",
		"confirm": "Emerald Lock Ring closes around Coral ⊗ (< 3.0° error) before firing main braking burn.",
		"if_wrong": "Burning > 10° off Coral ⊗ pushes you laterally off-track instead of stopping you cleanly.",
		"eq": "v̂_pro = v / |v|   |   v̂_ret = -v̂_pro",
	},
	"braking_ladder": {
		"title": "VERTICAL BRAKING-MARGIN LADDER (RNG vs d_stop)",
		"what": "Live comparison of remaining range to target versus authoritative Python stopping distance.",
		"measures": "d_stop_m (including 180° flip lead time + live mass + thermal derate) and safety margin (MRG).",
		"why": "Tells you the exact second to flip tail-first and burn so you never overshoot a station or buoy.",
		"controls_kb": "Watch FLP countdown -> B (Flip Retro) -> Throttle 1–4 / [ ] -> SPACE (Cut at < 1 m/s)",
		"controls_hotas": "Flip on FLP 0s -> center Coral ⊗ -> apply Left VKB Omni-Throttle -> Master Cut on stop.",
		"confirm": "Green/Amber positive MRG bar; recommended burn percentage (BRN %) stays <= 85%.",
		"if_wrong": "Negative crimson MRG means OVERSHOOT — keep max retro burn, then execute return intercept.",
		"eq": "d_stop = v² / (2·a_brake) + v · t_flip",
	},
	"compass_tape": {
		"title": "UPPER COMPASS TAPE & PASSIVE BEARING BUGS",
		"what": "360° inertial azimuth tape with target amber dot, assist green CMD triangle, and passive IR triangles.",
		"measures": "Yaw heading (HDG 000–359°), pitch (P±°), and bearing-only direction to faint un-locked contacts.",
		"why": "Lets you spot off-bore targets and stealth/cold contacts before burning radar emissions.",
		"controls_kb": "Left/Right Arrows (Yaw) · TAB (Cycle Target) · F7 (Ops Sensors / Ping)",
		"controls_hotas": "Right VKB Yaw Axis · Target Hat (Cycle Lock) · Ops Panel LIDAR Ping",
		"confirm": "HDG readout tracks smooth yaw; amber target dot centers when nose aligns in azimuth.",
		"if_wrong": "Ignoring red/amber bearing triangles can leave a cold raider un-tracked on your flank.",
		"eq": "HDG = atan2(-f_y, f_x) mod 360°",
	},
	"navball": {
		"title": "3D ATTITUDE NAVBALL & HELM ASSIST PRESETS",
		"what": "Full-sphere 360° inertial attitude globe with unified Cyan ○ PRO, Coral ⊗ RET, and Amber ◇ TGT pips.",
		"measures": "3D orientation across all hemispheres — dimmed rim pips show vectors directly behind your hull.",
		"why": "Maintains total 3D spatial orientation even when spinning or facing 180° away from your target.",
		"controls_kb": "Click PRO / RET / TGT / HOLD / KILL V / ABORT · Toggle SAS ON/OFF (Y) · JCE (G-Juice)",
		"controls_hotas": "Reference Navball during 180° flip; click preset pills or use VKB assist switches.",
		"confirm": "Coral ⊗ centered dead-middle on Navball confirms exact 180° tail-first braking attitude.",
		"if_wrong": "Turning SAS OFF leaves rotation un-damped; always verify SAS badge before precision docking.",
		"eq": "q_body→world ∈ SO(3)  (360° gimbal-lock-free)",
	},
	"orientation_pip": {
		"title": "3D EXTERNAL ORIENTATION GHOST PiP",
		"what": "30 Hz third-person holographic wireframe of your exact hull class viewed from a stable inertial camera.",
		"measures": "Live angle between White NOSE arrow, Cyan TRAVEL arrow (m/s), and Amber THRUST plume.",
		"why": "Instantly answers 'Which way am I facing vs moving?' in 0.3 seconds during broadside drift or tail-first flips.",
		"controls_kb": "Apostrophe ['] or [PIP] dock button cycles PINNED / AUTO / HIDDEN.",
		"controls_hotas": "Glance top-right during M0.6–M0.7 flip; badge switches PROGRADE -> DRIFT -> TAIL-FIRST -> RET LOCK.",
		"confirm": "In tail-first braking, White NOSE points aft of Cyan TRAVEL while orange plume fires directly into TRAVEL.",
		"if_wrong": "If plume fires sideways across Cyan TRAVEL, cut drive immediately and re-align Coral ⊗.",
		"eq": "∠aft = acos(clamp(-f̂ · v̂, -1, 1))",
	},
	"holotable": {
		"title": "UNIFIED 3D CIC TACTICAL HOLOTABLE ([\\] EXPAND)",
		"what": "Interactive 3D spatial map shared across Helm, Ops, Command, and Fullscreen CIC Overlay.",
		"measures": "3D contact positions, signed elevation stems (solid-up △ above / dashed-down ▽ below), trajectories & CPA.",
		"why": "Separates above/below/behind contacts cleanly and exposes crimson CPA collision diamonds early.",
		"controls_kb": "[\\] or [HOLO] expands fullscreen · Scroll smooth zooms 250m–250km · Click contacts/stems to target.",
		"controls_hotas": "Use SHIP-REL (combat), TGT-REL (rendezvous/dock), INERTIAL (sector), and ISO/TOP/SIDE/ORBIT views.",
		"confirm": "Own-ship holographic hull tracks predicted curve to BRAKE PT and STOP PT with clear elevation stems.",
		"if_wrong": "Misreading reference frame (SHIP-REL vs TGT-REL) makes stationary stations appear to move.",
		"eq": "t_cpa = -clamp((r_rel · v_rel) / |v_rel|², 0, 120s)",
	},
	"main_drive": {
		"title": "MAIN EPSTEIN DRIVE, Δv & THERMAL PANEL",
		"what": "Delivered vs Requested vs Available thrust, propellant mass, remaining Δv, G-load, and drive temperature (K).",
		"measures": "True authoritative engine output (distinguishing pilot request from reactor/thermal limits).",
		"why": "Overheating derates braking thrust before tripping drive banks; running dry strands the vessel.",
		"controls_kb": "[ / ] Throttle Step · 1–4 Presets · 0 Zero · SPACE Master Cut · F6 Engineering Radiators/Coolant",
		"controls_hotas": "Left VKB Omni-Throttle Forward Axis · Guarded Master Cut Switch · F6 COOL_PURGE",
		"confirm": "DELIVERED matches WANTED; drive temp stays well below T_warn (650 K) with radiators deployed.",
		"if_wrong": "Ignoring thermal rise triggers THERMAL_TRIP, cutting main drive until cooled and banks reset.",
		"eq": "Δv = I_sp · g_0 · ln(m_wet / m_dry)",
	},
	"beacon_approach": {
		"title": "TARGET APPROACH, CLOSING RATE & FLIP TIMER",
		"what": "Range to active target/berth, total relative speed, signed closing rate (+ closing / − opening), and flip cue.",
		"measures": "Exact rendezvous kinematics relative to the active beacon, moving buoy, or docking collar.",
		"why": "Positive closing rate means distance is shrinking; negative means you have overshot or are opening.",
		"controls_kb": "TAB cycles target · G engages GOTO_TARGET assist · I engages DOCK_ALIGN inside approach range.",
		"controls_hotas": "Match target velocity to 0.0 m/s inside capture radius; watch STOP / MRG / FLIP footer line.",
		"confirm": "STOP distance stays smaller than RANGE with positive MRG until closing speed drops near 0 m/s.",
		"if_wrong": "Closing speed staying high as RANGE approaches STOP guarantees an overshoot.",
		"eq": "v_close = -(r_rel · v_rel) / |r_rel|",
	},
	"control_input": {
		"title": "MANUAL INPUT, RCS FORCE & SAS STATUS PANEL",
		"what": "Active input device (KEYBOARD vs HOTAS), throttle lever %, live 6-DOF RCS force (N), and angular rate (°/s).",
		"measures": "Exact pilot control demand, delivered cold-gas RCS forces, and SAS/RAW stabilizer mode.",
		"why": "Confirms neutral stick zeroing for arming interlocks and shows exact manual RCS translation impulses.",
		"controls_kb": "ENTER Claim/Arm · W/S/A/D/R/F RCS 6-DOF · Arrows+Q/E Rotate · Y SAS · F2 Swap KB/HOTAS",
		"controls_hotas": "Right VKB (Pitch/Yaw/Roll) · Left VKB (Throttle + 6-DOF RCS) · F8 HOTAS Calibration",
		"confirm": "All XYZ rates read +0.0 °/s when centered with SAS ON; RCS responds crisply in pure vacuum.",
		"if_wrong": "Non-zero stick drift blocks arming interlock — center sticks or tune deadzone in [F8] Calibration.",
		"eq": "F_rcs ∈ [-F_max, +F_max]³   |   ω̇ = I⁻¹ · τ",
	},
	"dock_scope": {
		"title": "PRECISION DOCKING ALIGNMENT SCOPE",
		"what": "Close-range docking corridor bullseye showing axial distance, lateral offset, angle error, and closing speed.",
		"measures": "Exact 6-DOF alignment tolerances required for safe drydock collar Hard-Latch capture.",
		"why": "Latching out-of-corridor or faster than 0.6 m/s risks collar impact damage.",
		"controls_kb": "W/S/A/D/R/F fine RCS translation · I (DOCK_ALIGN assist) · L (Hard Latch) · U (Undock)",
		"controls_hotas": "Left VKB micro-RCS to center bullseye green (< 0.5 m/s) -> press [L] for Hard Latch.",
		"confirm": "Target ring glows Emerald ('CORRIDOR OK · L TO LATCH') with lateral < 1.8 m and speed < 0.6 m/s.",
		"if_wrong": "Approaching > 1.5 m/s inside 60 m triggers FAST_DOCK_APPROACH warning — brake with reverse RCS.",
		"eq": "LATCH_OK ⇔ lat ≤ 1.8m ∧ ang ≤ 8° ∧ |v_rel| ≤ 0.6 m/s",
	},
	"cic_dock": {
		"title": "CIC STATION BAR, SHIPOS (~) & MASTER CUT",
		"what": "Quick-access bridge station drawers (ENG/OPS/CMD/COM/SOS/HOT), Holotable, PiP toggle, and Guarded Master Cut.",
		"measures": "Live station panel status and emergency cutoff availability.",
		"why": "ShipOS (~) runs on emergency backup power — it remains live even if primary HUD displays lose power.",
		"controls_kb": "~ or F1 ShipOS · F6 ENG · F7 OPS · F12 CMD · [\\] HOLO · ['] PiP · [?] Inspect · SPACE Cut",
		"controls_hotas": "Use physical Master Cut or click guarded [SAFE/CUT] switch for immediate zero-thrust latch.",
		"confirm": "Green highlights show open panels; ShipOS 'hud on' / 'breaker hud reset' recovers dark displays.",
		"if_wrong": "Never panic in a HUD blackout — press [~] or [F1] to recover systems cleanly from ShipOS.",
		"eq": "CUT ⇒ throttle = 0, armed = false, assist = ABORT",
	},
}

var palette_mode := "DEFAULT"
var ui_font_scale := 1.0
var active := false
var selected_id := ""
var hovered_id := ""
var hotspots: Dictionary = {}

var _snapshot: Dictionary = {}
var _local: Dictionary = {}
var _layout: Dictionary = {}
var _font: Font
var _mono: Font

var _card: PanelContainer
var _title_lbl: Label
var _live_lbl: Label
var _what_lbl: Label
var _measures_lbl: Label
var _why_lbl: Label
var _ctrl_lbl: Label
var _confirm_lbl: Label
var _wrong_lbl: Label
var _eq_lbl: Label


func _ready() -> void:
	set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	mouse_filter = Control.MOUSE_FILTER_STOP
	_font = ExpanseTheme.display_bold()
	_mono = ExpanseTheme.mono_font()
	_build_card()
	visible = false


func _build_card() -> void:
	_card = PanelContainer.new()
	_card.custom_minimum_size = Vector2(460.0, 0.0)
	_card.visible = false
	_card.theme = ExpanseTheme.build_theme(palette_mode, ui_font_scale)
	ExpanseTheme.apply_glass_panel(_card, "accent_green", palette_mode, 12, 2)
	add_child(_card)

	var vbox := VBoxContainer.new()
	vbox.add_theme_constant_override("separation", 5)
	_card.add_child(vbox)

	var hdr := HBoxContainer.new()
	hdr.add_theme_constant_override("separation", 8)
	vbox.add_child(hdr)

	_title_lbl = Label.new()
	_title_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_title_lbl.add_theme_font_override("font", _font)
	_title_lbl.add_theme_font_size_override("font_size", 13)
	_title_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_green"))
	hdr.add_child(_title_lbl)

	var close_btn := Button.new()
	close_btn.text = "CLOSE [?]"
	close_btn.focus_mode = Control.FOCUS_NONE
	close_btn.add_theme_font_override("font", _mono)
	close_btn.add_theme_font_size_override("font_size", 10)
	close_btn.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_amber"))
	close_btn.pressed.connect(func() -> void: set_active(false))
	hdr.add_child(close_btn)

	vbox.add_child(HSeparator.new())
	_live_lbl = _mk_row(vbox, Color("7ce8ff"), 11)
	_what_lbl = _mk_row(vbox, Color("f2ecdf"), 11)
	_measures_lbl = _mk_row(vbox, Color("a0a9bc"), 10)
	_why_lbl = _mk_row(vbox, Color("c8d3e6"), 10)
	_ctrl_lbl = _mk_row(vbox, Color("ffb275"), 10)
	_confirm_lbl = _mk_row(vbox, Color("62f5a8"), 10)
	_wrong_lbl = _mk_row(vbox, Color("fd826b"), 10)
	vbox.add_child(HSeparator.new())
	_eq_lbl = _mk_row(vbox, Color("b3a1de"), 10)


func _mk_row(parent: VBoxContainer, col: Color, sz: int) -> Label:
	var l := Label.new()
	l.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	l.custom_minimum_size = Vector2(432.0, 0.0)
	l.add_theme_font_override("font", _mono)
	l.add_theme_font_size_override("font_size", sz)
	l.add_theme_color_override("font_color", col)
	parent.add_child(l)
	return l


func set_palette_mode(mode: String) -> void:
	palette_mode = ExpanseTokens.normalize_mode(mode)
	if _card != null:
		_card.theme = ExpanseTheme.build_theme(palette_mode, ui_font_scale)
		ExpanseTheme.apply_glass_panel(_card, "accent_green", palette_mode, 12, 2)
		_title_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_green"))
	queue_redraw()


func set_ui_scale(scale_val: float) -> void:
	ui_font_scale = clampf(scale_val, 0.85, 1.45)
	if _card != null:
		_card.theme = ExpanseTheme.build_theme(palette_mode, ui_font_scale)
	queue_redraw()


func set_active(on: bool) -> void:
	active = on
	visible = on
	if not on:
		selected_id = ""
		hovered_id = ""
		if _card != null:
			_card.visible = false
		closed.emit()
	else:
		_rebuild_hotspots()
		if selected_id.is_empty():
			inspect_instrument("prograde_retro")
	queue_redraw()


func toggle_active() -> bool:
	set_active(not active)
	return active


func update_state(snapshot: Dictionary, local: Dictionary, layout: Dictionary) -> void:
	_snapshot = snapshot
	_local = local
	_layout = layout
	if not active:
		return
	_rebuild_hotspots()
	if not selected_id.is_empty():
		_populate_card(selected_id)
	queue_redraw()


func inspect_instrument(inst_id: String) -> bool:
	if not CATALOG.has(inst_id):
		return false
	selected_id = inst_id
	_populate_card(inst_id)
	instrument_selected.emit(inst_id)
	queue_redraw()
	return true


func _rebuild_hotspots() -> void:
	var vp: Vector2 = _layout.get("viewport", get_viewport_rect().size)
	if vp.x <= 1.0 or vp.y <= 1.0:
		vp = Vector2(1280.0, 760.0)
	var dash_r: Rect2 = _layout.get("dashboard", Rect2(24.0, vp.y - 216.0, vp.x - 48.0, 190.0))
	var pw := (vp.x - 82.0) / 3.0
	var nose := vp * 0.5
	var comp_cx := minf(vp.x * 0.42, 468.0) if vp.x >= 1100.0 else (vp.x * 0.5)
	var tier := 5
	var shk_v: Variant = _snapshot.get("shakedown")
	if shk_v is Dictionary:
		tier = clampi(int((shk_v as Dictionary).get("hud_tier", 5)), 0, 5)
	hotspots = {
		"compass_tape": Rect2(comp_cx - 114.0, 22.0, 228.0, 42.0),
		"cic_dock": _layout.get("cic_dock", Rect2(vp.x * 0.25, 64.0, 560.0, 26.0)),
		"navball": _layout.get("helm_nav", Rect2(24.0, 98.0, 226.0, 396.0)),
		"orientation_pip": _layout.get("orientation_pip", Rect2(vp.x - 260.0, 98.0, 236.0, 162.0)),
		"nose_reticle": Rect2(nose.x - 74.0, nose.y - 74.0, 148.0, 148.0),
		"braking_ladder": Rect2(nose.x - 302.0, nose.y - 76.0, 146.0, 172.0),
		"prograde_retro": Rect2(nose.x + 88.0, nose.y - 78.0, 132.0, 156.0),
		"main_drive": Rect2(28.0, dash_r.position.y, pw, dash_r.size.y),
		"beacon_approach": Rect2(41.0 + pw, dash_r.position.y, pw, dash_r.size.y),
		"control_input": Rect2(54.0 + pw * 2.0, dash_r.position.y, pw, dash_r.size.y),
	}
	if tier >= 4:
		hotspots["holotable"] = _layout.get("helm_plot", Rect2(vp.x - 320.0, 98.0, 296.0, 422.0))
		hotspots["dock_scope"] = _layout.get("dock_scope", Rect2(nose.x - 107.0, dash_r.position.y - 224.0, 214.0, 214.0))


func _populate_card(inst_id: String) -> void:
	if _card == null or not CATALOG.has(inst_id):
		return
	var entry: Dictionary = CATALOG[inst_id]
	var is_hotas := str(_local.get("source", "KEYBOARD")).to_upper() == "HOTAS"
	_title_lbl.text = str(entry["title"])
	_live_lbl.text = "LIVE TELEMETRY: %s" % _live_reading(inst_id)
	_what_lbl.text = "WHAT: %s" % str(entry["what"])
	_measures_lbl.text = "MEASURES: %s" % str(entry["measures"])
	_why_lbl.text = "WHY NOW: %s" % str(entry["why"])
	_ctrl_lbl.text = "CONTROLS (%s): %s" % ["VKB HOTAS" if is_hotas else "KEYBOARD", str(entry["controls_hotas" if is_hotas else "controls_kb"])]
	_confirm_lbl.text = "CONFIRMED WHEN: %s" % str(entry["confirm"])
	_wrong_lbl.text = "IF WRONG: %s" % str(entry["if_wrong"])
	_eq_lbl.text = "PHYSICS: %s" % str(entry["eq"])
	_card.visible = true
	_card.reset_size()
	var vp: Vector2 = _layout.get("viewport", get_viewport_rect().size)
	if vp.x <= 1.0 or vp.y <= 1.0:
		vp = Vector2(1280.0, 760.0)
	var csz := _card.get_combined_minimum_size()
	var cx := clampf((vp.x - csz.x) * 0.5, 24.0, maxf(24.0, vp.x - csz.x - 24.0))
	var cy := clampf(vp.y * 0.22, 134.0, maxf(134.0, vp.y - csz.y - 230.0))
	_card.position = Vector2(cx, cy)


func _live_reading(inst_id: String) -> String:
	if _snapshot.is_empty():
		return "Awaiting server telemetry..."
	var ng: Dictionary = _snapshot.get("nav_guidance", {}) if _snapshot.get("nav_guidance") is Dictionary else {}
	match inst_id:
		"nose_reticle", "compass_tape", "navball":
			return "HDG %03d° · PIT %+.1f° · ROL %+.1f° · SAS %s" % [
				int(round(float(_snapshot.get("heading_deg", 0.0)))) % 360,
				float(_snapshot.get("pitch_deg", 0.0)),
				float(_snapshot.get("roll_deg", 0.0)),
				"ON" if bool(_snapshot.get("sas_enabled", true)) else "RAW",
			]
		"prograde_retro", "orientation_pip":
			return "SPD %.1f m/s · PRO_ERR %.1f° · RET_ERR %.1f° · %s" % [
				float(_snapshot.get("speed_mps", 0.0)),
				float(ng.get("prograde_err_deg", 0.0)),
				float(ng.get("retro_err_deg", 180.0)),
				"FLYING AFT" if bool(ng.get("flying_aft", false)) else "PROGRADE",
			]
		"braking_ladder":
			var ds: Variant = ng.get("d_stop_m")
			var mr: Variant = ng.get("brake_margin_m")
			return "RNG %.0fm · STOP %s · MRG %s · STATE %s" % [
				float(_snapshot.get("range_m", 0.0)),
				("%.0fm" % float(ds)) if ds != null else "--",
				("%+.0fm" % float(mr)) if mr != null else "--",
				str(ng.get("brake_state", "STATIONARY")),
			]
		"main_drive":
			return "DELIV %.0f%% · %.0f N · TEMP %.0f K · FUEL %.1f kg (Δv %.0f m/s)" % [
				float(_snapshot.get("delivered", 0.0)) * 100.0,
				float(_snapshot.get("delivered_n", 0.0)),
				float(_snapshot.get("drive_temp_k", 300.0)),
				float(_snapshot.get("main_fuel_kg", 0.0)),
				float(_snapshot.get("remaining_dv_mps", 0.0)),
			]
		"beacon_approach":
			return "TGT %s · RNG %.1fm · SPD %.2f m/s · CLS %+.2f m/s" % [
				str(_snapshot.get("beacon_id", "NONE")).to_upper(),
				float(_snapshot.get("range_m", 0.0)),
				float(_snapshot.get("speed_mps", 0.0)),
				float(_snapshot.get("closing_mps", 0.0)),
			]
		"dock_scope":
			var dm: Dictionary = _snapshot.get("dock_metrics", {}) if _snapshot.get("dock_metrics") is Dictionary else {}
			return "STATE %s · LAT %.2fm · ANG %.1f° · CORRIDOR %s" % [
				str(_snapshot.get("dock_state", "FREE")),
				float(dm.get("lateral_m", 0.0)),
				float(dm.get("angle_deg", 0.0)),
				"OK" if bool(dm.get("corridor_ok", false)) else "WAIT",
			]
		_:
			return "MODE %s · ROLE %s · ARMED %s" % [
				str(_snapshot.get("mode", "manual")).to_upper(),
				str(_snapshot.get("role", "observer")).to_upper(),
				"YES" if bool(_snapshot.get("armed", false)) else "NO",
			]


func _gui_input(event: InputEvent) -> void:
	if not active:
		return
	if event is InputEventMouseMotion:
		var pos: Vector2 = (event as InputEventMouseMotion).position
		var hit := _hit_hotspot(pos)
		if hit != hovered_id:
			hovered_id = hit
			queue_redraw()
	elif event is InputEventMouseButton and (event as InputEventMouseButton).pressed:
		var mb := event as InputEventMouseButton
		if mb.button_index == MOUSE_BUTTON_RIGHT:
			set_active(false)
			accept_event()
			return
		if mb.button_index == MOUSE_BUTTON_LEFT:
			var hit := _hit_hotspot(mb.position)
			if not hit.is_empty():
				inspect_instrument(hit)
			accept_event()


func _hit_hotspot(pt: Vector2) -> String:
	for k in hotspots:
		var r: Rect2 = hotspots[k]
		if r.has_point(pt):
			return str(k)
	return ""


func _draw() -> void:
	if not active:
		return
	var vp := get_viewport_rect().size
	var teal := ExpanseTokens.color(palette_mode, "accent_teal")
	var green := ExpanseTokens.color(palette_mode, "accent_green")
	var amber := ExpanseTokens.color(palette_mode, "accent_amber")

	# Subtle tint outside inspected zones (keeps full live scene readable)
	draw_rect(Rect2(Vector2.ZERO, vp), Color(0.01, 0.02, 0.04, 0.28), true)

	# Top inspector banner
	var banner := "LIVE INSTRUMENT INSPECTOR [?] · CLICK ANY INSTRUMENT · [?] OR RIGHT-CLICK TO EXIT"
	var bw := minf(vp.x - 48.0, _mono.get_string_size(banner, HORIZONTAL_ALIGNMENT_LEFT, -1, 11).x + 40.0)
	var bx := (vp.x - bw) * 0.5
	var by := 98.0
	draw_rect(Rect2(bx, by, bw, 26.0), Color(0.03, 0.07, 0.12, 0.94), true)
	draw_rect(Rect2(bx, by, bw, 26.0), green, false, 1.5)
	draw_string(_mono, Vector2(bx + 18.0, by + 17.0), banner, HORIZONTAL_ALIGNMENT_LEFT, bw - 24.0, 11, green)

	# Draw clickable hotspot frames + crisp tags
	for k in hotspots:
		var kid := str(k)
		var r: Rect2 = hotspots[k]
		var is_sel := (kid == selected_id)
		var is_hov := (kid == hovered_id)
		var col := green if is_sel else (amber if is_hov else Color(teal.r, teal.g, teal.b, 0.48))
		var fill := Color(col.r, col.g, col.b, 0.14 if (is_sel or is_hov) else 0.04)
		draw_rect(r, fill, true)
		draw_rect(r, col, false, 2.0 if (is_sel or is_hov) else 1.1)
		var tag := kid.replace("_", " ").to_upper()
		var tw := _mono.get_string_size(tag, HORIZONTAL_ALIGNMENT_LEFT, -1, 9).x + 8.0
		draw_rect(Rect2(r.position.x + 2.0, r.position.y + 2.0, tw, 14.0), Color(0.02, 0.05, 0.09, 0.90), true)
		draw_string(_mono, Vector2(r.position.x + 6.0, r.position.y + 12.0), tag, HORIZONTAL_ALIGNMENT_LEFT, -1, 9, col)
