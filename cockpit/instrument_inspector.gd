extends Control
## Sprint 49 (ADR-053): Live On-Demand [?] Instrument Inspector (Pause-Optional, All Modes & Scenarios).
## Click any HUD instrument, symbol, or CIC display to get its 6-question explanation + live physics values.

signal closed
signal instrument_selected(instrument_id: String)

const ExpanseTheme = preload("res://theme/expanse_theme.gd")
const ReadoutLabels = preload("res://readout_labels.gd")
const ExpanseTokens = preload("res://theme/expanse_tokens.gd")

const CATALOG := {
	"nose_reticle": {
		"title": "Nose marker",
		"what": "The centre dot shows where the ship points.",
		"measures": "The lines around it show the ship’s tilt.",
		"why": "Your nose can point backwards while you still move forwards.",
		"controls_kb": "Use the arrows to turn and Q or E to roll. Y toggles attitude hold.",
		"controls_hotas": "Turn with the flight stick. Centre it with attitude hold on to settle.",
		"confirm": "The horizon moves as you turn. The dot stays in the centre.",
		"if_wrong": "If the ship keeps turning after you let go, check attitude hold.",
		"eq": "a_main = (F_main / m) · f̂_nose",
	},
	"prograde_retro": {
		"title": "Travel and braking markers",
		"what": "The cyan circle shows your direction of travel. The coral X points the other way.",
		"measures": "The two markers follow motion in the current reference frame.",
		"why": "Pointing at the X lets thrust slow you down.",
		"controls_kb": "Press 0 to coast. B turns the nose towards the X. K cancels drift.",
		"controls_hotas": "Idle the throttle and turn towards the X. Add thrust gently once aligned.",
		"confirm": "Your speed drops when you apply thrust against travel.",
		"if_wrong": "If speed rises, idle the drive and check which way the nose points.",
		"eq": "v̂_pro = v / |v|   |   v̂_ret = -v̂_pro",
	},
	"braking_ladder": {
		"title": "Stopping distance",
		"what": "Compare the distance left with the ship’s estimated stopping distance.",
		"measures": "The estimate includes time to turn and the thrust available now.",
		"why": "More speed means more room to stop.",
		"controls_kb": "Press 0 to coast, B to turn against travel, then ] to add thrust.",
		"controls_hotas": "Idle the drive, turn against travel and ease the throttle up.",
		"confirm": "Your speed falls as the remaining distance shrinks.",
		"if_wrong": "If the stop estimate exceeds your range, expect to pass the destination.",
		"eq": "d_stop = v² / (2·a_brake) + v · t_flip",
	},
	"compass_tape": {
		"title": "Compass",
		"what": "The number above the nose is your heading.",
		"measures": "Heading measures the direction the ship faces. Pitch shows how far the nose points up or down.",
		"why": "Check your heading during a turn even when the destination is off screen.",
		"controls_kb": "Use Left and Right to change heading. Up and Down change pitch.",
		"controls_hotas": "Turn left or right with the stick. Pitch up or down to change elevation.",
		"confirm": "The heading changes as you turn, even at a standstill.",
		"if_wrong": "To see which way you are moving, find the cyan travel marker.",
		"eq": "HDG = atan2(-f_y, f_x) mod 360°",
	},
	"navball": {
		"title": "Navigation globe",
		"what": "This globe shows directions around your ship, including behind you.",
		"measures": "The centre shows your nose. The edge points towards directions outside your view.",
		"why": "Follow the coral X when turning to slow down.",
		"controls_kb": "Press B to turn against travel. X returns control to you.",
		"controls_hotas": "Turn with the stick until the marker you need reaches the centre.",
		"confirm": "With the X centred you face against travel.",
		"if_wrong": "If the globe is hidden, use F11 to show navigation when available.",
		"eq": "q_body→world ∈ SO(3)  (360° gimbal-lock-free)",
	},
	"orientation_pip": {
		"title": "Nose and travel inset",
		"what": "The white arrow points along the nose. The cyan arrow shows travel.",
		"measures": "The angle tells you how far apart those directions are.",
		"why": "After a flip the ship can fly tail first. Turning alone does not stop it.",
		"controls_kb": "Press 0 to coast and turn with the arrows. Use PIP to change the inset.",
		"controls_hotas": "Idle the throttle and turn the stick. Watch the white arrow move.",
		"confirm": "During a coast the nose turns while the travel arrow holds its direction.",
		"if_wrong": "At a standstill there may be no travel arrow.",
		"eq": "∠aft = acos(clamp(-f̂ · v̂, -1, 1))",
	},
	"holotable": {
		"title": "3D navigation map",
		"what": "The map shows nearby objects and the paths they follow.",
		"measures": "Lines above and below the map show height relative to the map plane.",
		"why": "Two markers can overlap on the map but be far apart in height.",
		"controls_kb": "Click HOLO to expand the map. Scroll to zoom. Click a contact to select it.",
		"controls_hotas": "Use the map with the mouse. Compare the selected contact with the destination.",
		"confirm": "The name of the selected contact changes.",
		"if_wrong": "In Ship Shakedown the full map opens in lesson 8 or in Qualified mode.",
		"eq": "t_cpa = -clamp((r_rel · v_rel) / |v_rel|², 0, 120s)",
	},
	"main_drive": {
		"title": "Main drive",
		"what": "The throttle asks for thrust. The drive shows how much it delivers.",
		"measures": "Check thrust, remaining fuel and drive temperature together.",
		"why": "A hot drive may provide less thrust than you ask for.",
		"controls_kb": "Use ] or [ to change thrust. Press 0 to coast. Space cuts and disarms the drive.",
		"controls_hotas": "Ease the throttle up to accelerate. Return it to idle to coast.",
		"confirm": "Delivered thrust drops to zero at idle. Speed need not drop.",
		"if_wrong": "After a cut, centre the controls and press Enter to rearm.",
		"eq": "Δv = I_sp · g_0 · ln(m_wet / m_dry)",
	},
	"beacon_approach": {
		"title": "Approach readings",
		"what": "Range is the distance to your destination. Relative speed includes sideways drift.",
		"measures": "Positive closing speed means you are getting closer. Negative means you are moving away.",
		"why": "You can pass a destination at high speed even with a small closing speed.",
		"controls_kb": "Use Tab to select a destination, G to approach and X to take over.",
		"controls_hotas": "Watch relative speed while slowing down. Use small adjustments near the destination.",
		"confirm": "Both range and relative speed are small at a successful rendezvous.",
		"if_wrong": "A coasting estimate assumes unchanged closing speed. It includes no braking.",
		"eq": "v_close = -(r_rel · v_rel) / |r_rel|",
	},
	"control_input": {
		"title": "Helm controls",
		"what": "The helm tells you who can fly and whether the drive is armed.",
		"measures": "The thrusters slide the ship without turning it. Attitude hold slows unwanted rotation.",
		"why": "Neutral controls let you arm without starting a burn.",
		"controls_kb": "Enter takes the helm. Release the controls and press Enter again to arm. A and D slide sideways.",
		"controls_hotas": "Centre both sticks and idle the throttle before arming. Use F8 to check the sticks.",
		"confirm": "Look for Drive armed before trying to move.",
		"if_wrong": "If arming is unavailable, release the flight controls and check who has Helm.",
		"eq": "F_rcs ∈ [-F_max, +F_max]³   |   ω̇ = I⁻¹ · τ",
	},
	"dock_scope": {
		"title": "Docking scope",
		"what": "The scope compares the ship’s position and angle with the docking collar.",
		"measures": "Check closing speed, sideways movement, nose direction and roll.",
		"why": "A slow approach alone cannot correct a sideways offset.",
		"controls_kb": "Select the berth with Tab. I helps line up. Press L when the scope says ready.",
		"controls_hotas": "Use short sideways movements to centre the marker. Press L when the scope says ready.",
		"confirm": "The latch prompt appears only when the ship meets the docking limits.",
		"if_wrong": "Follow the correction at the bottom of the scope and wait for fresh readings.",
		"eq": "LATCH_OK ⇔ lat ≤ 1.8m ∧ ang ≤ 8° ∧ |v_rel| ≤ 0.6 m/s",
	},
	"cic_dock": {
		"title": "Bridge controls",
		"what": "These buttons open ship stations and change the view.",
		"measures": "Green shows which panels are open.",
		"why": "ShipOS remains available if the flight display loses power.",
		"controls_kb": "F1 opens ShipOS. F6 opens Engineering. F7 opens Ops. F11 toggles navigation.",
		"controls_hotas": "Use the bridge buttons with the mouse. F8 opens the stick settings.",
		"confirm": "Press a panel’s key again to close it.",
		"if_wrong": "During the display drill, open ShipOS and enter hud on.",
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
	if not hotspots.has(selected_id):
		selected_id = _suggested_instrument()
	if hotspots.has(selected_id):
		_populate_card(selected_id)
	queue_redraw()


func _suggested_instrument() -> String:
	# Start with the instrument this lesson is explaining, without overriding a pilot's click.
	if _snapshot.get("shakedown") is Dictionary:
		var gid := str(_snapshot.shakedown.get("gate_id", ""))
		var related := {
			"M0.2": "compass_tape", "M0.3": "nose_reticle", "M0.4": "orientation_pip",
			"M0.5": "main_drive", "M0.6": "orientation_pip", "M0.7": "braking_ladder",
			"M0.8": "beacon_approach", "M0.9": "main_drive", "M0.10": "cic_dock",
			"M0.11": "dock_scope", "M0.12": "cic_dock",
		}
		if related.has(gid) and hotspots.has(related[gid]):
			return related[gid]
	for key in ["prograde_retro", "control_input", "beacon_approach", "main_drive", "cic_dock"]:
		if hotspots.has(key):
			return key
	return ""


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
	if _snapshot.get("fixture") not in ["shakedown_00", "tutorial_01"]:
		return
	for key in ["compass_tape", "nose_reticle", "navball"]:
		if tier < 1:
			hotspots.erase(key)
	# The standalone catalogue has no live HUD. Only a live frame knows a marker is absent.
	if _local.has("markers"):
		for key in ["prograde_retro", "braking_ladder"]:
			if _local.markers.has(key):
				hotspots[key] = _local.markers[key]
			else:
				hotspots.erase(key)
	elif tier < 3:
		hotspots.erase("braking_ladder")
		if tier < 2:
			hotspots.erase("prograde_retro")
	if tier < 2 or not _local.get("pip_visible", true):
		hotspots.erase("orientation_pip")
	if not _local.get("nav_visible", true):
		hotspots.erase("navball")
	if not _local.get("plot_visible", true):
		hotspots.erase("holotable")
	if not _local.get("scope_visible", true):
		hotspots.erase("dock_scope")
	if tier < 3 or _local.get("declutter", "FULL") != "FULL":
		hotspots.erase("main_drive")
		hotspots.erase("beacon_approach")
	if _local.get("declutter") == "TACTICAL":
		var gid := str(shk_v.get("gate_id", "")) if shk_v is Dictionary else ""
		var reading := "control_input"
		if gid in ["M0.5", "M0.9"]:
			reading = "main_drive"
		elif gid in ["M0.8", "M0.11"] or (_snapshot.get("fixture") == "tutorial_01" and _snapshot.get("armed", false)):
			reading = "beacon_approach"
		hotspots.erase("control_input")
		hotspots[reading] = Rect2(28, dash_r.position.y + 4, vp.x - 56, 56)


func _populate_card(inst_id: String) -> void:
	if _card == null or not CATALOG.has(inst_id):
		return
	var entry: Dictionary = CATALOG[inst_id]
	var is_hotas := str(_local.get("source", "KEYBOARD")).to_upper() == "HOTAS"
	_title_lbl.text = str(entry["title"])
	_live_lbl.text = _live_reading(inst_id)
	_what_lbl.text = str(entry["what"])
	_measures_lbl.text = str(entry["measures"])
	_why_lbl.text = str(entry["why"])
	_ctrl_lbl.text = "%s  ·  %s" % ["VKB HOTAS" if is_hotas else "Keyboard", str(entry["controls_hotas" if is_hotas else "controls_kb"])]
	_confirm_lbl.text = str(entry["confirm"])
	_wrong_lbl.text = str(entry["if_wrong"])
	_eq_lbl.text = str(entry["eq"])
	_eq_lbl.visible = _snapshot.get("fixture") not in ["tutorial_01", "shakedown_00"]
	_card.visible = true
	_card.reset_size()
	var vp: Vector2 = _layout.get("viewport", get_viewport_rect().size)
	if vp.x <= 1.0 or vp.y <= 1.0:
		vp = Vector2(1280.0, 760.0)
	var csz := _card.get_combined_minimum_size()
	var cx := clampf((vp.x - csz.x) * 0.5, 24.0, maxf(24.0, vp.x - csz.x - 24.0))
	var cy := clampf(vp.y * 0.22, 134.0, maxf(134.0, vp.y - csz.y - 230.0))
	if _snapshot.get("fixture") in ["shakedown_00", "tutorial_01"]:
		var dash: Rect2 = _layout.get("dashboard", Rect2(0, vp.y - 100, vp.x, 74))
		cy = maxf(196.0, dash.position.y - csz.y - 12.0)
		cx = vp.x - csz.x - 18.0
		var selected: Rect2 = hotspots.get(inst_id, Rect2())
		if Rect2(Vector2(cx, cy), csz).intersects(selected):
			cx = 18.0
	_card.position = Vector2(cx, cy)


func _live_reading(inst_id: String) -> String:
	if _snapshot.is_empty() or not _local.get("fresh", true):
		return "Waiting for flight readings…"
	var ng: Dictionary = _snapshot.get("nav_guidance", {}) if _snapshot.get("nav_guidance") is Dictionary else {}
	match inst_id:
		"nose_reticle", "compass_tape", "navball":
			return "Heading %03d° · Pitch %+.1f° · Roll %+.1f° · Hold %s" % [
				int(round(float(_snapshot.get("heading_deg", 0.0)))) % 360,
				float(_snapshot.get("pitch_deg", 0.0)),
				float(_snapshot.get("roll_deg", 0.0)),
				"on" if bool(_snapshot.get("sas_enabled", true)) else "off",
			]
		"prograde_retro", "orientation_pip":
			if not ng.has("prograde_err_deg"):
				return "Travel direction unavailable at low speed."
			return "Relative speed %.2f m/s · Nose and travel %.1f° apart" % [
				float(_snapshot.get("speed_mps", 0.0)), float(ng.prograde_err_deg)]
		"braking_ladder":
			var ds: Variant = ng.get("d_stop_m")
			var mr: Variant = ng.get("brake_margin_m")
			return "Range %.0f m · Stop %s · Margin %s · %s" % [
				float(_snapshot.get("range_m", 0.0)),
				("%.0fm" % float(ds)) if ds != null else "--",
				("%+.0fm" % float(mr)) if mr != null else "--",
				ReadoutLabels.text(ng.get("brake_state", "STATIONARY")),
			]
		"main_drive":
			return "Thrust %.0f%% · %.0f N · Heat %.0f K · Fuel %.1f kg (Δv %.0f m/s)" % [
				float(_snapshot.get("delivered", 0.0)) * 100.0,
				float(_snapshot.get("delivered_n", 0.0)),
				float(_snapshot.get("drive_temp_k", 300.0)),
				float(_snapshot.get("main_fuel_kg", 0.0)),
				float(_snapshot.get("remaining_dv_mps", 0.0)),
			]
		"beacon_approach":
			return "%s · Range %.1f m · Speed %.2f m/s · Closing %+.2f m/s" % [
				ReadoutLabels.text(_snapshot.get("beacon_id")),
				float(_snapshot.get("range_m", 0.0)),
				float(_snapshot.get("speed_mps", 0.0)),
				float(_snapshot.get("closing_mps", 0.0)),
			]
		"dock_scope":
			var dm: Dictionary = _snapshot.get("dock_metrics", {}) if _snapshot.get("dock_metrics") is Dictionary else {}
			return "%s · Offset %.2f m · Angle %.1f° · %s" % [
				ReadoutLabels.text(_snapshot.get("dock_state", "FREE")),
				float(dm.get("lateral_m", 0.0)),
				float(dm.get("angle_deg", 0.0)),
				"Ready to dock" if bool(dm.get("corridor_ok", false)) else "Wait for alignment",
			]
		_:
			return "%s · %s · %s" % [
				ReadoutLabels.text(_snapshot.get("mode", "manual")),
				ReadoutLabels.text(_snapshot.get("role", "observer")),
				"Drive armed" if bool(_snapshot.get("armed", false)) else "Drive safe",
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
	if hotspots.has("dock_scope") and hotspots.dock_scope.has_point(pt):
		return "dock_scope"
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
	var banner := "Click a highlighted instrument for help  ·  Right-click or press ? to close"
	var bw := minf(vp.x - 48.0, _mono.get_string_size(banner, HORIZONTAL_ALIGNMENT_LEFT, -1, 11).x + 40.0)
	var bx := (vp.x - bw) * 0.5
	var by := 164.0 if _snapshot.get("shakedown") is Dictionary else (134.0 if _snapshot.get("fixture") == "tutorial_01" else 98.0)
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
		var tag := str(CATALOG[kid].title)
		var tw := _mono.get_string_size(tag, HORIZONTAL_ALIGNMENT_LEFT, -1, 9).x + 8.0
		var at := r.position + Vector2(2.0, 2.0)
		if _snapshot.get("fixture") in ["shakedown_00", "tutorial_01"]:
			if kid in ["dock_scope", "control_input", "main_drive", "beacon_approach"]:
				at.y = r.position.y - 16
			elif kid in ["orientation_pip", "cic_dock"]:
				at.y = r.end.y + 2
		draw_rect(Rect2(at, Vector2(tw, 14)), Color(0.02, 0.05, 0.09, 0.90), true)
		draw_string(_mono, at + Vector2(4, 10), tag, HORIZONTAL_ALIGNMENT_LEFT, -1, 9, col)
