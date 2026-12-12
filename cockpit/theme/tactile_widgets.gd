extends RefCounted
## Sprint 41 (ADR-045): Tactile Aerospace Switchbank Widgets.
## - GuardedSwitch: 2-step safety flip-cover switch for hazardous commands (ORDNANCE / CUT / VENT).
## - SparklineStrip: 120-sample rolling live oscilloscope telemetry sparklines (Temp / MW / PD Cap / G-load).
## - DeckCutaway: Interactive vector 6-deck cross-section cutaway for instant hatch/DC dispatch.

const ExpanseTheme = preload("res://theme/expanse_theme.gd")


class GuardedSwitch extends HBoxContainer:
	signal triggered
	signal guard_toggled(is_armed: bool)

	var armed := false
	var action_label := "EXEC"
	var accent_color := Color("fd826b")
	var auto_close_sec := 4.0

	var _guard_btn: Button
	var _exec_btn: Button
	var _timer := 0.0

	func _init(lbl: String = "EXEC", col: Color = Color("fd826b"), icon_name: String = "") -> void:
		action_label = lbl
		accent_color = col
		focus_mode = Control.FOCUS_NONE
		add_theme_constant_override("separation", 2)

		_guard_btn = Button.new()
		_guard_btn.text = "SAFE"
		_guard_btn.focus_mode = Control.FOCUS_NONE
		_guard_btn.add_theme_font_size_override("font_size", 9)
		_guard_btn.add_theme_color_override("font_color", Color("ffb275"))
		_guard_btn.pressed.connect(click_guard)
		add_child(_guard_btn)

		_exec_btn = Button.new()
		_exec_btn.text = action_label
		_exec_btn.focus_mode = Control.FOCUS_NONE
		_exec_btn.disabled = true
		_exec_btn.add_theme_font_size_override("font_size", 9)
		if not icon_name.is_empty():
			var ic := ExpanseTheme.icon(icon_name, 0.52)
			if ic != null:
				_exec_btn.icon = ic
		_exec_btn.pressed.connect(click_actuate)
		add_child(_exec_btn)
		_sync_visuals()

	func click_guard() -> void:
		armed = not armed
		_timer = auto_close_sec if armed else 0.0
		_sync_visuals()
		guard_toggled.emit(armed)

	func click_actuate() -> void:
		if not armed:
			return
		armed = false
		_timer = 0.0
		_sync_visuals()
		triggered.emit()

	func disarm() -> void:
		if armed:
			armed = false
			_timer = 0.0
			_sync_visuals()
			guard_toggled.emit(false)

	func _process(delta: float) -> void:
		if armed and auto_close_sec > 0.0:
			_timer -= delta
			if _timer <= 0.0:
				disarm()

	func _sync_visuals() -> void:
		if _guard_btn != null:
			_guard_btn.text = "OPEN" if armed else "SAFE"
			_guard_btn.add_theme_color_override("font_color", Color("ff4c44") if armed else Color("ffb275"))
		if _exec_btn != null:
			_exec_btn.disabled = not armed
			_exec_btn.add_theme_color_override("font_color", accent_color if armed else Color("6b7890"))


class SparklineStrip extends Control:
	const MAX_SAMPLES := 120

	var temp_hist: PackedFloat32Array = PackedFloat32Array()
	var mw_hist: PackedFloat32Array = PackedFloat32Array()
	var pd_hist: PackedFloat32Array = PackedFloat32Array()
	var g_hist: PackedFloat32Array = PackedFloat32Array()
	var _mono: Font

	func _init() -> void:
		custom_minimum_size = Vector2(326, 62)
		mouse_filter = Control.MOUSE_FILTER_IGNORE
		_mono = ExpanseTheme.mono_font()

	func _push(buf: PackedFloat32Array, val: float) -> PackedFloat32Array:
		buf.push_back(val)
		if buf.size() > MAX_SAMPLES:
			buf.remove_at(0)
		return buf

	func push_snapshot(snapshot: Dictionary) -> void:
		if snapshot.is_empty():
			return
		temp_hist = _push(temp_hist, float(snapshot.get("drive_temp_k", 300.0)))
		mw_hist = _push(mw_hist, float(snapshot.get("reactor_mw", 10.0)))
		pd_hist = _push(pd_hist, float(snapshot.get("pd_capacitor_mj", 4.0)))
		g_hist = _push(g_hist, float(snapshot.get("accel_g", 0.0)))
		queue_redraw()

	func sample_count() -> int:
		return temp_hist.size()

	func _draw() -> void:
		var w := size.x if size.x > 20.0 else custom_minimum_size.x
		var h := size.y if size.y > 20.0 else custom_minimum_size.y
		var font := _mono if _mono != null else ExpanseTheme.mono_font()
		draw_rect(Rect2(Vector2.ZERO, Vector2(w, h)), Color(0.022, 0.036, 0.068, 0.92), true)
		draw_rect(Rect2(Vector2.ZERO, Vector2(w, h)), Color("293854"), false, 1.0)

		var cw := (w - 18.0) * 0.25
		var defs := [
			["TEMP", temp_hist, 290.0, 900.0, Color("ffb275"), "%.0fK"],
			["REAC", mw_hist, 0.0, 28.0, Color("7ce8ff"), "%.1fM"],
			["PDC", pd_hist, 0.0, 8.0, Color("62f5a8"), "%.1fJ"],
			["G-LD", g_hist, 0.0, 6.0, Color("b3a1de"), "%.1fG"],
		]
		for i in range(4):
			var d: Array = defs[i]
			var x0 := 4.0 + float(i) * (cw + 3.3)
			var cell := Rect2(x0, 4.0, cw, h - 8.0)
			draw_rect(cell, Color(0.04, 0.064, 0.11, 0.85), true)
			draw_rect(cell, Color(0.18, 0.26, 0.40, 0.65), false, 1.0)
			var arr: PackedFloat32Array = d[1]
			var col: Color = d[4]
			var latest := arr[arr.size() - 1] if not arr.is_empty() else 0.0
			draw_string(font, Vector2(x0 + 3.0, 14.0), "%s %s" % [d[0], d[5] % latest], HORIZONTAL_ALIGNMENT_LEFT, cw - 4.0, 8, col)
			if arr.size() >= 2:
				var pts := PackedVector2Array()
				var lo: float = d[2]
				var hi: float = maxf(lo + 0.01, float(d[3]))
				var gx0 := x0 + 3.0
				var gw := cw - 6.0
				var gy0 := 19.0
				var gh := h - 26.0
				for k in range(arr.size()):
					var fx := float(k) / float(maxi(1, MAX_SAMPLES - 1))
					var fy := clampf((arr[k] - lo) / (hi - lo), 0.0, 1.0)
					pts.push_back(Vector2(gx0 + fx * gw, gy0 + gh * (1.0 - fy)))
				draw_polyline(pts, col, 1.5, true)


class DeckCutaway extends Control:
	signal deck_clicked(deck_id: String)

	const DECK_ORDER := [
		["bridge", "BRDG"],
		["ops_deck", "OPS"],
		["magazine", "MAG"],
		["cargo_bay", "CRGO"],
		["engineering", "ENG"],
		["drive_bay", "DRV"],
	]

	var _decks_state: Dictionary = {}
	var _deck_rects: Dictionary = {}
	var _mono: Font

	func _init() -> void:
		custom_minimum_size = Vector2(664, 62)
		focus_mode = Control.FOCUS_NONE
		mouse_filter = Control.MOUSE_FILTER_STOP
		_mono = ExpanseTheme.mono_bold()

	func update_cutaway(compartments: Dictionary) -> void:
		_decks_state.clear()
		var dlist: Variant = compartments.get("decks", [])
		if dlist is Array:
			for d in dlist:
				if d is Dictionary:
					_decks_state[str(d.get("id", ""))] = d
		elif compartments.get("compartments") is Dictionary:
			var cmap: Dictionary = compartments["compartments"]
			for k in cmap:
				_decks_state[str(k)] = cmap[k]
		queue_redraw()

	func _gui_input(event: InputEvent) -> void:
		if event is InputEventMouseButton and event.pressed and event.button_index == MOUSE_BUTTON_LEFT:
			var pos := (event as InputEventMouseButton).position
			for did in _deck_rects:
				if (_deck_rects[did] as Rect2).has_point(pos):
					deck_clicked.emit(str(did))
					accept_event()
					return

	func click_deck(deck_id: String) -> void:
		deck_clicked.emit(deck_id)

	func _draw() -> void:
		var w := size.x if size.x > 40.0 else custom_minimum_size.x
		var h := size.y if size.y > 24.0 else custom_minimum_size.y
		var font := _mono if _mono != null else ExpanseTheme.mono_bold()
		draw_rect(Rect2(Vector2.ZERO, Vector2(w, h)), Color(0.024, 0.04, 0.075, 0.92), true)
		draw_rect(Rect2(Vector2.ZERO, Vector2(w, h)), Color("334461"), false, 1.0)
		draw_string(font, Vector2(8.0, 12.0), "6-DECK CROSS-SECTION CUTAWAY (CLICK DECK TO DISPATCH DC / TOGGLE HATCH)", HORIZONTAL_ALIGNMENT_LEFT, w - 16.0, 8, Color("8de4dd"))

		# Tapered ship silhouette framing 6 clickable decks (bow on left -> Epstein drive bell on right)
		var hull_pts := PackedVector2Array([
			Vector2(10, h * 0.58), Vector2(36, 17), Vector2(w - 42, 17),
			Vector2(w - 14, 24), Vector2(w - 14, h - 8), Vector2(w - 42, h - 5), Vector2(36, h - 5), Vector2(10, h * 0.58),
		])
		draw_polyline(hull_pts, Color("5fd4e8"), 1.3, true)

		_deck_rects.clear()
		var inner_x := 38.0
		var inner_w := maxf(240.0, w - 82.0)
		var slot_w := (inner_w - 25.0) / 6.0
		for i in range(DECK_ORDER.size()):
			var did: String = DECK_ORDER[i][0]
			var tag: String = DECK_ORDER[i][1]
			var r := Rect2(inner_x + float(i) * (slot_w + 5.0), 21.0, slot_w, h - 29.0)
			_deck_rects[did] = r
			var ds: Dictionary = _decks_state.get(did, {})
			var p_kpa := float(ds.get("pressure_kpa", 101.3))
			var fire := bool(ds.get("fire", false)) or float(ds.get("fire_level", 0.0)) > 0.02
			var breach := bool(ds.get("breached", false)) or float(ds.get("breach_rate", 0.0)) > 0.02
			var sealed := bool(ds.get("hatch_sealed", false))
			var dc_here := bool(ds.get("dc_present", false)) or bool(ds.get("dc_team", false))

			var fill := Color(0.07, 0.16, 0.24, 0.95)
			var brd := Color("5fd4e8")
			var st_txt := "%.0fkPa" % p_kpa
			if fire:
				fill = Color(0.32, 0.12, 0.08, 0.96)
				brd = Color("ffb275")
				st_txt = "FIRE!"
			elif breach:
				fill = Color(0.34, 0.07, 0.10, 0.96)
				brd = Color("ff4c44")
				st_txt = "BREACH"
			elif p_kpa < 5.0:
				fill = Color(0.05, 0.08, 0.15, 0.95)
				brd = Color("7ce8ff")
				st_txt = "VAC"
			if sealed:
				brd = Color("ffb275")

			draw_rect(r, fill, true)
			draw_rect(r, brd, false, 2.0 if (sealed or fire or breach) else 1.0)
			draw_string(font, Vector2(r.position.x + 5.0, r.position.y + 13.0), tag + (" [DC]" if dc_here else ""), HORIZONTAL_ALIGNMENT_LEFT, r.size.x - 6.0, 9, Color("62f5a8") if dc_here else Color("eef4ff"))
			draw_string(font, Vector2(r.position.x + 5.0, r.position.y + 26.0), st_txt + (" · S" if sealed else ""), HORIZONTAL_ALIGNMENT_LEFT, r.size.x - 6.0, 8, brd)
