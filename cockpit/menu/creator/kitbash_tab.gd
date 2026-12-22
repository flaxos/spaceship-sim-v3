extends HBoxContainer
## LS-04 (ADR-107): Native Godot CS-07 3D Kitbash, Hardpoint Socket Gizmos & Audio/VFX Tweaker Tab.
## Live native 3D SubViewport + HardpointGizmoView updating modular kitbash parts, PBR livery,
## 3D firing-cone sockets & Epstein Mach-diamond plume shaders in real time!

signal toast_requested(msg: String, is_error: bool)
signal catalogue_reload_requested
signal json_inspect_requested(title: String, doc: Dictionary, on_apply: Callable)

const UI = preload("res://menu/creator/creator_ui_helpers.gd")
const AssetLoader = preload("res://asset_loader.gd")
const HardpointGizmoView = preload("res://menu/hardpoint_gizmo_view.gd")

var api: Node
var current_doc: Dictionary = {}
var last_validation: Dictionary = {}
var history := UI.DraftHistory.new()

var _kb_opt: OptionButton
var _kb_ids: Array[String] = []
var _id_edit: LineEdit
var _title_edit: LineEdit
var _base_hull_edit: LineEdit
var _target_hull_opt: OptionButton
var _target_hull_ids: Array[String] = []
var _mach_edit: LineEdit
var _albedo_edit: LineEdit
var _upload_path_edit: LineEdit
var _upload_kind_opt: OptionButton
var _upload_kind_ids: Array[String] = []
var _json_edit: TextEdit

var _cert_banner: Label
var _metrics_lbl: Label

# Native 3D preview
var _vp: SubViewport
var _cam: Camera3D
var _root3d: Node3D
var _hull_pivot: Node3D
var _gizmo_view: Node3D
var _mod_root: Node3D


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

	lp.add_child(UI.mk_section_hdr("CS-07 · 3D KITBASH, HARDPOINT SOCKETS & AUDIO/VFX STUDIO"))

	var bar := HFlowContainer.new()
	bar.add_theme_constant_override("h_separation", 6)
	bar.add_theme_constant_override("v_separation", 6)
	lp.add_child(bar)
	_kb_opt = UI.mk_field_opt(bar, "Saved Kitbash Rig")
	_kb_opt.custom_minimum_size = Vector2(200, 32)
	bar.add_child(UI.mk_btn("LOAD RIG", func() -> void: load_selected_kitbash(), "7ce8ff"))
	bar.add_child(UI.mk_btn("PRESET: VALKYRIE", func() -> void: load_preset("valkyrie_interceptor_rig"), "ffb275"))
	bar.add_child(UI.mk_btn("PRESET: SALVAGE", func() -> void: load_preset("deep_salvage_gantry_rig")))
	bar.add_child(UI.mk_btn("PRESET: STEALTH", func() -> void: load_preset("stealth_prowler_rig")))

	var g1 := GridContainer.new()
	g1.columns = 3
	g1.add_theme_constant_override("h_separation", 8)
	lp.add_child(g1)
	_id_edit = UI.mk_field_text(g1, "Kitbash ID", "custom_kitbash_01")
	_title_edit = UI.mk_field_text(g1, "Rig Title", "Valkyrie Kitbash Rig")
	_base_hull_edit = UI.mk_field_text(g1, "Base Hull Model", "corvette_escort")
	_albedo_edit = UI.mk_field_text(g1, "PBR Albedo Hex", "#c8daf0")
	_mach_edit = UI.mk_field_text(g1, "Mach-Diamond Gain", "1.35")
	var add_mod_b := UI.mk_btn("+ MIRRORED POD", func() -> void: _add_mirrored_pod(), "62f5a8")
	add_mod_b.size_flags_vertical = Control.SIZE_SHRINK_END
	g1.add_child(add_mod_b)

	_json_edit = UI.mk_field_textarea(lp, "Kitbash Rig JSON (modules, sockets, pbr_livery, vfx_audio, mfd_preset)", 210.0)

	var up_row := HBoxContainer.new()
	up_row.add_theme_constant_override("separation", 6)
	lp.add_child(up_row)
	_upload_kind_opt = UI.mk_field_opt(up_row, "Binary Asset")
	_upload_kind_ids = UI.populate_opt(_upload_kind_opt, [["model", ".glb 3D Model"], ["audio", ".wav PCM Audio"]])
	_upload_path_edit = UI.mk_field_text(up_row, "Local File Path", "", "/path/to/custom.glb or .wav")
	var up_btn := UI.mk_btn("UPLOAD ASSET", func() -> void: upload_local_asset(), "ffb275")
	up_btn.size_flags_vertical = Control.SIZE_SHRINK_END
	up_row.add_child(up_btn)

	# RIGHT COLUMN: Live 3D Kitbash + Gizmo + Plume Viewport & Apply-to-Hull
	var right_pair := UI.mk_scroll_column(340.0, 0.95)
	var right_scroll: ScrollContainer = right_pair[0]
	var rv: VBoxContainer = right_pair[1]
	add_child(right_scroll)

	var rpanel := UI.mk_panel("accent_amber", 10, 0.88)
	rv.add_child(rpanel)
	var rp := VBoxContainer.new()
	rp.add_theme_constant_override("separation", 8)
	rpanel.add_child(rp)

	rp.add_child(UI.mk_section_hdr("LIVE NATIVE 3D KITBASH, CONES & MACH-PLUME VIEWPORT", "ffb275"))
	_build_3d_viewport(rp)

	_cert_banner = UI.mk_banner("READY · Click VALIDATE CLEARANCE to run 1:1 physical sightline/collar/PDC linter")
	rp.add_child(_cert_banner)

	_metrics_lbl = Label.new()
	_metrics_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_metrics_lbl.add_theme_font_size_override("font_size", 11)
	rp.add_child(_metrics_lbl)

	var btns := HFlowContainer.new()
	btns.add_theme_constant_override("h_separation", 6)
	btns.add_theme_constant_override("v_separation", 6)
	rp.add_child(btns)
	btns.add_child(UI.mk_btn("VALIDATE CLEARANCE", func() -> void: validate_current(), "62f5a8"))
	btns.add_child(UI.mk_btn("SAVE KITBASH", func() -> void: save_current(), "7ce8ff"))
	btns.add_child(UI.mk_btn("DELETE KITBASH", func() -> void: delete_current(), "ff8070"))
	btns.add_child(UI.mk_btn("JSON INSPECT / IMPORT", func() -> void:
		sync_doc_from_ui()
		json_inspect_requested.emit("Kitbash Rig JSON", current_doc, func(new_doc: Dictionary) -> void:
			apply_doc(new_doc, true)
		)
	))

	var app_row := HBoxContainer.new()
	app_row.add_theme_constant_override("separation", 6)
	rp.add_child(app_row)
	_target_hull_opt = UI.mk_field_opt(app_row, "Apply to Custom Hull")
	var app_btn := UI.mk_btn("APPLY TO HULL", func() -> void: apply_to_selected_hull(), "ffb275")
	app_btn.size_flags_vertical = Control.SIZE_SHRINK_END
	app_row.add_child(app_btn)


func _build_3d_viewport(parent: Control) -> void:
	var vpc := SubViewportContainer.new()
	vpc.custom_minimum_size = Vector2(300, 210)
	vpc.stretch = true
	vpc.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	parent.add_child(vpc)

	_vp = SubViewport.new()
	_vp.size = Vector2i(420, 240)
	_vp.render_target_update_mode = SubViewport.UPDATE_WHEN_VISIBLE
	_vp.own_world_3d = true
	vpc.add_child(_vp)

	var env := WorldEnvironment.new()
	var er := Environment.new()
	er.background_mode = Environment.BG_COLOR
	er.background_color = Color(0.02, 0.04, 0.08, 1.0)
	er.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	er.ambient_light_color = Color(0.45, 0.56, 0.72)
	er.ambient_light_energy = 0.9
	env.environment = er
	_vp.add_child(env)

	var sun := DirectionalLight3D.new()
	sun.rotation_degrees = Vector3(-32.0, -45.0, 0.0)
	sun.light_energy = 2.0
	_vp.add_child(sun)

	_cam = Camera3D.new()
	_cam.fov = 44.0
	_cam.look_at_from_position(Vector3(38.0, 18.0, 44.0), Vector3.ZERO, Vector3.UP)
	_vp.add_child(_cam)

	_root3d = Node3D.new()
	_vp.add_child(_root3d)
	_hull_pivot = Node3D.new()
	_root3d.add_child(_hull_pivot)
	_mod_root = Node3D.new()
	_root3d.add_child(_mod_root)
	_gizmo_view = HardpointGizmoView.new()
	_root3d.add_child(_gizmo_view)


func _refresh_3d_preview() -> void:
	if _hull_pivot == null or _mod_root == null:
		return
	for ch in _hull_pivot.get_children():
		_hull_pivot.remove_child(ch)
		ch.free()
	for ch in _mod_root.get_children():
		_mod_root.remove_child(ch)
		ch.free()
	var vis := str(current_doc.get("base_hull_id", "corvette_escort")).strip_edges()
	if vis.is_empty():
		vis = "corvette_escort"
	var m := AssetLoader.load_glb_instance("res://assets/models/%s.glb" % vis, true)
	if m != null:
		AssetLoader.fit_node_to_length_m(m, 46.0, "z")
		_hull_pivot.add_child(m)
	HardpointGizmoView.build_kitbash_modules_into(_mod_root, current_doc)
	if _gizmo_view != null and _gizmo_view.has_method("rebuild_for_hull"):
		_gizmo_view.rebuild_for_hull(vis)


func on_catalogue_updated(cat: Dictionary) -> void:
	var k_map: Dictionary = cat.get("kitbash", {}) if cat.get("kitbash") is Dictionary else {}
	var entries: Array = []
	var keys := k_map.keys()
	keys.sort()
	for k in keys:
		entries.append([str(k), str(k)])
	if entries.is_empty():
		entries.append(["", "(No custom kitbash rigs)"])
	_kb_ids = UI.populate_opt(_kb_opt, entries, str(current_doc.get("kitbash_id", "")))

	var h_map: Dictionary = cat.get("hulls", {}) if cat.get("hulls") is Dictionary else {}
	var ch_entries: Array = []
	for hk in h_map:
		var hd: Dictionary = h_map[hk]
		if not bool(hd.get("is_stock", false)):
			ch_entries.append([str(hk), "%s (%s)" % [str(hd.get("title", hk)), str(hk)]])
	if ch_entries.is_empty():
		ch_entries.append(["", "(Save a custom CS-01 hull first)"])
	_target_hull_ids = UI.populate_opt(_target_hull_opt, ch_entries)


func load_selected_kitbash() -> void:
	var kid := UI.opt_selected_id(_kb_opt, _kb_ids)
	if not kid.is_empty():
		load_kitbash_by_id(kid)


func load_kitbash_by_id(kid: String) -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var res: Dictionary = await api.load_kitbash(kid)
	var data: Dictionary = res.get("data", {}) if res.get("data") is Dictionary else {}
	if not res.get("ok", false) or not (data.get("kitbash") is Dictionary):
		toast_requested.emit("Load kitbash failed: %s" % str(res.get("error", "")), true)
		return res
	apply_doc(data["kitbash"], true)
	return res


func load_preset(kind: String) -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var res: Dictionary = await api.load_kitbash_preset(kind)
	var data: Dictionary = res.get("data", {}) if res.get("data") is Dictionary else {}
	if not res.get("ok", false) or not (data.get("kitbash") is Dictionary):
		toast_requested.emit("Kitbash preset failed: %s" % str(res.get("error", "")), true)
		return res
	apply_doc(data["kitbash"], true)
	toast_requested.emit("Loaded kitbash preset '%s'." % kind, false)
	return res


func _add_mirrored_pod() -> void:
	if not (current_doc.get("modules") is Array):
		current_doc["modules"] = []
	var mods: Array = current_doc["modules"]
	var n := mods.size() + 1
	mods.push_back({
		"module_id": "pod_%d" % n,
		"part_kind": "nacelle_pod",
		"offset_m": [-2.0, 5.2, 0.0],
		"scale_m": [6.0, 1.8, 1.8],
		"rotation_deg": [0.0, 0.0, 0.0],
		"mirror_port_starboard": true,
	})
	apply_doc(current_doc, true)


func apply_doc(doc: Dictionary, record_history: bool = true) -> void:
	current_doc = UI.deep_copy(doc)
	if record_history:
		history.push(current_doc)
	_id_edit.text = str(current_doc.get("kitbash_id", ""))
	_title_edit.text = str(current_doc.get("title", ""))
	_base_hull_edit.text = str(current_doc.get("base_hull_id", "corvette_escort"))
	var liv: Dictionary = current_doc.get("pbr_livery", {}) if current_doc.get("pbr_livery") is Dictionary else {}
	_albedo_edit.text = str(liv.get("albedo_tint_hex", "#c8daf0"))
	var vfx: Dictionary = current_doc.get("vfx_audio", {}) if current_doc.get("vfx_audio") is Dictionary else {}
	_mach_edit.text = str(vfx.get("mach_diamond_intensity", 1.25))
	_json_edit.text = JSON.stringify(current_doc, "  ")
	_refresh_3d_preview()


func sync_doc_from_ui() -> Dictionary:
	var parsed: Variant = JSON.parse_string(_json_edit.text)
	if parsed is Dictionary:
		current_doc = parsed
	current_doc["kitbash_id"] = _id_edit.text.strip_edges().to_lower()
	current_doc["title"] = _title_edit.text.strip_edges()
	current_doc["base_hull_id"] = _base_hull_edit.text.strip_edges().to_lower()
	var liv: Dictionary = current_doc.get("pbr_livery", {}) if current_doc.get("pbr_livery") is Dictionary else {}
	liv["albedo_tint_hex"] = _albedo_edit.text.strip_edges()
	current_doc["pbr_livery"] = liv
	var vfx: Dictionary = current_doc.get("vfx_audio", {}) if current_doc.get("vfx_audio") is Dictionary else {}
	vfx["mach_diamond_intensity"] = float(_mach_edit.text)
	current_doc["vfx_audio"] = vfx
	_refresh_3d_preview()
	return current_doc


func validate_current() -> Dictionary:
	if api == null:
		return {"ok": false, "valid": false, "error": "api_not_connected"}
	var payload := sync_doc_from_ui()
	history.push(payload)
	var res: Dictionary = await api.validate_kitbash(payload)
	last_validation = res
	var data: Dictionary = res.get("data", {}) if res.get("data") is Dictionary else {}
	if not res.get("ok", false) or not bool(data.get("valid", false)):
		var err := str(data.get("error", res.get("error", "kitbash_invalid")))
		UI.set_banner_state(_cert_banner, "CLEARANCE REJECTED · %s" % err, true)
		return res
	var m: Dictionary = data.get("metrics", {}) if data.get("metrics") is Dictionary else {}
	UI.set_banner_state(_cert_banner, "CERTIFIED · 1:1 COLLAR, SIGHTLINE & PDC CLEARANCE OK", false)
	_metrics_lbl.text = "Modules: %d | Sockets: %d | PDC Sky Coverage: %.1f%%" % [
		int(m.get("module_count", 0)),
		int(m.get("socket_count", 0)),
		float(m.get("pdc_sky_coverage_pct", 0.0)),
	]
	return res


func save_current() -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var res: Dictionary = await api.save_kitbash(sync_doc_from_ui())
	if not res.get("ok", false):
		UI.set_banner_state(_cert_banner, "SAVE REJECTED (%d) · %s" % [int(res.get("status", 0)), str(res.get("error", ""))], true)
		return res
	UI.set_banner_state(_cert_banner, "SAVED KITBASH '%s'" % str((res["data"] as Dictionary).get("item_id", "")), false)
	catalogue_reload_requested.emit()
	return res


func apply_to_selected_hull() -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var hid := UI.opt_selected_id(_target_hull_opt, _target_hull_ids)
	if hid.is_empty():
		toast_requested.emit("Select a custom hull first.", true)
		return {"ok": false, "error": "no_custom_hull_selected"}
	var res: Dictionary = await api.apply_kitbash_to_hull(sync_doc_from_ui(), hid)
	if not res.get("ok", false):
		toast_requested.emit("Apply failed: %s" % str(res.get("error", "")), true)
		return res
	toast_requested.emit("Applied kitbash to custom hull '%s'!" % hid, false)
	catalogue_reload_requested.emit()
	return res


func upload_local_asset() -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var p := _upload_path_edit.text.strip_edges()
	if p.is_empty() or not FileAccess.file_exists(p):
		toast_requested.emit("Local asset file not found: %s" % p, true)
		return {"ok": false, "error": "file_not_found"}
	var bytes := FileAccess.get_file_as_bytes(p)
	var kind := UI.opt_selected_id(_upload_kind_opt, _upload_kind_ids)
	var res: Dictionary = await api.upload_kitbash_asset(kind, p.get_file(), bytes)
	if not res.get("ok", false):
		toast_requested.emit("Upload rejected: %s" % str(res.get("error", "")), true)
		return res
	toast_requested.emit("Uploaded %s asset '%s'!" % [kind, p.get_file()], false)
	catalogue_reload_requested.emit()
	return res


func delete_current() -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var res: Dictionary = await api.delete_kitbash(_id_edit.text.strip_edges().to_lower())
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
