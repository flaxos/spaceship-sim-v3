extends HBoxContainer
## LS-04 (ADR-107): Native Godot CS-06 Star System & Celestial Catalogue Builder Tab.
## Renders a native 2D Keplerian orbit preview canvas, validates Hill spheres & live planner transfers,
## computes transfer matrices, and saves/deletes custom catalogues via `/api/v2/creator/catalogues/*`.

signal toast_requested(msg: String, is_error: bool)
signal catalogue_reload_requested
signal json_inspect_requested(title: String, doc: Dictionary, on_apply: Callable)

const UI = preload("res://menu/creator/creator_ui_helpers.gd")
const ExpanseTheme = preload("res://theme/expanse_theme.gd")


class _OrbitMapCanvas extends Control:
	var sys_doc: Dictionary = {}
	var _mono: Font

	func _init() -> void:
		custom_minimum_size = Vector2(320, 210)
		size_flags_horizontal = Control.SIZE_EXPAND_FILL
		focus_mode = Control.FOCUS_NONE
		_mono = ExpanseTheme.mono_bold()

	func set_system(doc: Dictionary) -> void:
		sys_doc = doc
		queue_redraw()

	func _draw() -> void:
		var font := _mono if _mono != null else ExpanseTheme.mono_bold()
		draw_rect(Rect2(Vector2.ZERO, size), Color(0.02, 0.04, 0.08, 0.96), true)
		draw_rect(Rect2(Vector2.ZERO, size), Color("33445e"), false, 1.0)
		var bodies: Array = sys_doc.get("bodies", []) if sys_doc.get("bodies") is Array else []
		var stations: Array = sys_doc.get("stations", []) if sys_doc.get("stations") is Array else []
		draw_string(font, Vector2(8, 15), "NATIVE KEPLERIAN SYSTEM MAP · %d BODIES · %d STATIONS" % [bodies.size(), stations.size()], HORIZONTAL_ALIGNMENT_LEFT, -1, 10, Color("8de4dd"))
		if bodies.is_empty():
			return
		var center := size * 0.5
		var max_r := minf(size.x, size.y) * 0.42
		var star_id := ""
		var max_log := 1.0
		for b_v in bodies:
			if not (b_v is Dictionary):
				continue
			var b: Dictionary = b_v
			if str(b.get("parent_id", "")).is_empty() or str(b.get("kind", "")).to_upper() == "STAR":
				star_id = str(b.get("body_id", ""))
			else:
				var a := maxf(1.0, float(b.get("semi_major_axis_m", 0.0)))
				max_log = maxf(max_log, log(a + 1.0))

		# Draw star
		draw_circle(center, 7.0, Color("ffd166"))
		draw_string(font, center + Vector2(9, 4), star_id if not star_id.is_empty() else "STAR", HORIZONTAL_ALIGNMENT_LEFT, -1, 9, Color("ffd166"))

		# Draw primary planet orbits
		var idx_p := 0
		for b_v in bodies:
			if not (b_v is Dictionary):
				continue
			var b: Dictionary = b_v
			var pid := str(b.get("parent_id", ""))
			if pid != star_id or pid.is_empty():
				continue
			var a := maxf(1.0, float(b.get("semi_major_axis_m", 1.0e9)))
			var r_px := clampf((log(a + 1.0) / max_log) * max_r, 18.0, max_r)
			draw_arc(center, r_px, 0.0, TAU, 48, Color(0.32, 0.56, 0.72, 0.45), 1.0)
			var ang := float(idx_p) * 1.15
			var pos := center + Vector2(cos(ang), sin(ang)) * r_px
			draw_circle(pos, 4.5, Color("7ce8ff"))
			draw_string(font, pos + Vector2(6, 3), str(b.get("name", b.get("body_id", ""))).left(14), HORIZONTAL_ALIGNMENT_LEFT, -1, 9, Color("eef4ff"))
			idx_p += 1


var api: Node
var current_doc: Dictionary = {}
var last_validation: Dictionary = {}
var history := UI.DraftHistory.new()

var _cat_opt: OptionButton
var _cat_ids: Array[String] = []
var _id_edit: LineEdit
var _title_edit: LineEdit
var _json_edit: TextEdit
var _map_canvas: _OrbitMapCanvas
var _cert_banner: Label
var _metrics_lbl: Label
var _matrix_lbl: Label


func _ready() -> void:
	size_flags_horizontal = Control.SIZE_EXPAND_FILL
	size_flags_vertical = Control.SIZE_EXPAND_FILL
	add_theme_constant_override("separation", 12)
	_build_ui()


func _build_ui() -> void:
	var left_pair := UI.mk_scroll_column(390.0, 1.15)
	var left_scroll: ScrollContainer = left_pair[0]
	var lv: VBoxContainer = left_pair[1]
	add_child(left_scroll)

	var left_panel := UI.mk_panel("accent_teal", 10, 0.88)
	lv.add_child(left_panel)
	var lp := VBoxContainer.new()
	lp.add_theme_constant_override("separation", 8)
	left_panel.add_child(lp)

	lp.add_child(UI.mk_section_hdr("CS-06 · STAR SYSTEM & CELESTIAL CATALOGUE BUILDER"))

	var bar := HFlowContainer.new()
	bar.add_theme_constant_override("h_separation", 6)
	bar.add_theme_constant_override("v_separation", 6)
	lp.add_child(bar)
	_cat_opt = UI.mk_field_opt(bar, "Stock / Custom System")
	_cat_opt.custom_minimum_size = Vector2(210, 32)
	bar.add_child(UI.mk_btn("LOAD SYSTEM", func() -> void: load_selected_system(), "7ce8ff"))
	bar.add_child(UI.mk_btn("PRESET: TAU CETI", func() -> void: load_preset("tau_ceti_frontier"), "ffb275"))
	bar.add_child(UI.mk_btn("PRESET: HELIOS", func() -> void: load_preset("helios_archipelago")))
	bar.add_child(UI.mk_btn("PRESET: JOVIAN", func() -> void: load_preset("jovian_moons_sandbox")))

	var meta := HBoxContainer.new()
	meta.add_theme_constant_override("separation", 8)
	lp.add_child(meta)
	_id_edit = UI.mk_field_text(meta, "Catalogue ID", "custom_proxima_sector")
	_title_edit = UI.mk_field_text(meta, "System Title", "Proxima Frontier")
	_json_edit = UI.mk_field_textarea(lp, "Star System Manifest JSON (bodies, stations, ports, Keplerian elements)", 260.0)

	var right_pair := UI.mk_scroll_column(340.0, 0.95)
	var right_scroll: ScrollContainer = right_pair[0]
	var rv: VBoxContainer = right_pair[1]
	add_child(right_scroll)

	var rpanel := UI.mk_panel("accent_amber", 10, 0.88)
	rv.add_child(rpanel)
	var rp := VBoxContainer.new()
	rp.add_theme_constant_override("separation", 8)
	rpanel.add_child(rp)

	_map_canvas = _OrbitMapCanvas.new()
	rp.add_child(_map_canvas)

	_cert_banner = UI.mk_banner("READY · Load a preset or edit JSON and click VALIDATE SYSTEM")
	rp.add_child(_cert_banner)

	_metrics_lbl = Label.new()
	_metrics_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_metrics_lbl.add_theme_font_size_override("font_size", 11)
	rp.add_child(_metrics_lbl)

	var btns := HFlowContainer.new()
	btns.add_theme_constant_override("h_separation", 6)
	btns.add_theme_constant_override("v_separation", 6)
	rp.add_child(btns)
	btns.add_child(UI.mk_btn("VALIDATE SYSTEM", func() -> void: validate_current(), "62f5a8"))
	btns.add_child(UI.mk_btn("TRANSFER MATRIX", func() -> void: compute_matrix(), "ffb275"))
	btns.add_child(UI.mk_btn("SAVE CATALOGUE", func() -> void: save_current(), "7ce8ff"))
	btns.add_child(UI.mk_btn("DELETE CATALOGUE", func() -> void: delete_current(), "ff8070"))
	btns.add_child(UI.mk_btn("JSON INSPECT / IMPORT", func() -> void:
		sync_doc_from_ui()
		json_inspect_requested.emit("Star System Catalogue JSON", current_doc, func(new_doc: Dictionary) -> void:
			apply_doc(new_doc, true)
		)
	))

	_matrix_lbl = Label.new()
	_matrix_lbl.text = "Transfer matrix not computed yet."
	_matrix_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_matrix_lbl.add_theme_font_size_override("font_size", 11)
	_matrix_lbl.add_theme_color_override("font_color", Color("d8e2f0"))
	rp.add_child(_matrix_lbl)


func on_catalogue_updated(cat: Dictionary) -> void:
	var c_map: Dictionary = cat.get("catalogues", {}) if cat.get("catalogues") is Dictionary else {}
	var entries: Array = []
	var keys := c_map.keys()
	keys.sort()
	for k in keys:
		var ks := str(k)
		var d: Dictionary = c_map[k] if c_map[k] is Dictionary else {}
		var tag := "[STOCK]" if bool(d.get("is_stock", ks in ["sol", "ceres"])) else "[CUSTOM]"
		entries.append([ks, "%s %s (%s)" % [tag, str(d.get("title", ks)), ks]])
	if entries.is_empty():
		entries.append(["sol", "[STOCK] Sol System"])
	_cat_ids = UI.populate_opt(_cat_opt, entries, str(current_doc.get("catalogue_id", "")))


func load_selected_system() -> void:
	var cid := UI.opt_selected_id(_cat_opt, _cat_ids)
	if not cid.is_empty():
		load_system_by_id(cid)


func load_system_by_id(cid: String) -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var res: Dictionary = await api.load_star_system(cid)
	var data: Dictionary = res.get("data", {}) if res.get("data") is Dictionary else {}
	if not res.get("ok", false) or not (data.get("catalogue") is Dictionary):
		toast_requested.emit("Load system failed: %s" % str(res.get("error", "")), true)
		return res
	apply_doc(data["catalogue"], true)
	toast_requested.emit("Loaded star system '%s'." % cid, false)
	return res


func load_preset(kind: String) -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var res: Dictionary = await api.load_star_system_preset(kind)
	var data: Dictionary = res.get("data", {}) if res.get("data") is Dictionary else {}
	if not res.get("ok", false) or not (data.get("catalogue") is Dictionary):
		toast_requested.emit("Star system preset failed: %s" % str(res.get("error", "")), true)
		return res
	apply_doc(data["catalogue"], true)
	toast_requested.emit("Loaded star system preset '%s'." % kind, false)
	return res


func apply_doc(doc: Dictionary, record_history: bool = true) -> void:
	current_doc = UI.deep_copy(doc)
	if record_history:
		history.push(current_doc)
	_id_edit.text = str(current_doc.get("catalogue_id", ""))
	_title_edit.text = str(current_doc.get("title", ""))
	_json_edit.text = JSON.stringify(current_doc, "  ")
	_map_canvas.set_system(current_doc)


func sync_doc_from_ui() -> Dictionary:
	var parsed: Variant = JSON.parse_string(_json_edit.text)
	if parsed is Dictionary:
		current_doc = parsed
	current_doc["catalogue_id"] = _id_edit.text.strip_edges().to_lower()
	current_doc["title"] = _title_edit.text.strip_edges()
	_map_canvas.set_system(current_doc)
	return current_doc


func validate_current() -> Dictionary:
	if api == null:
		return {"ok": false, "valid": false, "error": "api_not_connected"}
	var payload := sync_doc_from_ui()
	history.push(payload)
	var res: Dictionary = await api.validate_star_system(payload, true)
	last_validation = res
	var data: Dictionary = res.get("data", {}) if res.get("data") is Dictionary else {}
	if not res.get("ok", false) or not bool(data.get("valid", false)):
		var err := str(data.get("error", res.get("error", "invalid_star_system")))
		UI.set_banner_state(_cert_banner, "REJECTED · %s" % err, true)
		return res
	var m: Dictionary = data.get("metrics", {}) if data.get("metrics") is Dictionary else {}
	UI.set_banner_state(_cert_banner, "CERTIFIED · hash=%s" % str(data.get("catalogue_hash", "")).left(16), false)
	_metrics_lbl.text = "Bodies: %d | Stations: %d | Hill Check: OK" % [int(m.get("body_count", 0)), int(m.get("station_count", 0))]
	return res


func compute_matrix() -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var payload := sync_doc_from_ui()
	var res: Dictionary = await api.transfer_matrix(payload, 0)
	var data: Dictionary = res.get("data", {}) if res.get("data") is Dictionary else {}
	if not res.get("ok", false):
		_matrix_lbl.text = "Matrix failed: %s" % str(res.get("error", ""))
		return res
	var tm: Dictionary = data.get("transfer_matrix", {}) if data.get("transfer_matrix") is Dictionary else {}
	var pairs: Array = tm.get("pairs", []) if tm.get("pairs") is Array else []
	var lines := PackedStringArray(["TRANSFER MATRIX (%d routes):" % pairs.size()])
	for i in range(mini(10, pairs.size())):
		var p: Dictionary = pairs[i]
		lines.push_back("%s -> %s: dV=%.0f m/s · %.1f h" % [str(p.get("origin", "")), str(p.get("destination", "")), float(p.get("dv_mps", 0.0)), float(p.get("tof_s", 0.0)) / 3600.0])
	_matrix_lbl.text = "\n".join(lines)
	return res


func save_current() -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var res: Dictionary = await api.save_star_system(sync_doc_from_ui())
	if not res.get("ok", false):
		UI.set_banner_state(_cert_banner, "SAVE REJECTED (%d) · %s" % [int(res.get("status", 0)), str(res.get("error", ""))], true)
		return res
	UI.set_banner_state(_cert_banner, "SAVED CATALOGUE '%s'" % str((res["data"] as Dictionary).get("item_id", "")), false)
	catalogue_reload_requested.emit()
	return res


func delete_current() -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var res: Dictionary = await api.delete_star_system(_id_edit.text.strip_edges().to_lower())
	if res.get("ok", false):
		catalogue_reload_requested.emit()
	return res


func perform_undo() -> bool:
	var prev := history.undo()
	if prev.is_empty():
		return false
	apply_doc(prev, false)
	return true


func perform_redo() -> bool:
	var nxt := history.redo()
	if nxt.is_empty():
		return false
	apply_doc(nxt, false)
	return true
