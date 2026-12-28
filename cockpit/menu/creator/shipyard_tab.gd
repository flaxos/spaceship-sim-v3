extends HBoxContainer
## LS-04 (ADR-107): Native Godot CS-01 Shipyard Studio Tab (Hulls, Engines, Weapons, PDCs, Loadouts).
## Features a live native 3D turntable SubViewport + HardpointGizmoView backed 100% by Python `/api/v2/creator/shipyard/*`.

signal toast_requested(msg: String, is_error: bool)
signal catalogue_reload_requested
signal json_inspect_requested(title: String, doc: Dictionary, on_apply: Callable)
signal launch_sortie_requested(cfg: Dictionary)

const UI = preload("res://menu/creator/creator_ui_helpers.gd")
const AssetLoader = preload("res://asset_loader.gd")
const ScaleRegistry = preload("res://scale_registry.gd")
const HardpointGizmoView = preload("res://menu/hardpoint_gizmo_view.gd")

var api: Node
var active_category := "hulls"
var current_doc: Dictionary = {}
var last_validation: Dictionary = {}
var history := UI.DraftHistory.new()

var _cat_btns: Dictionary = {}
var _item_opt: OptionButton
var _item_ids: Array[String] = []
var _id_edit: LineEdit
var _title_edit: LineEdit
var _visual_opt: OptionButton
var _visual_ids: Array[String] = []
var _hull_fields_box: VBoxContainer
var _len_edit: LineEdit
var _beam_edit: LineEdit
var _height_edit: LineEdit
var _dry_mass_edit: LineEdit
var _main_fuel_edit: LineEdit
var _rcs_fuel_edit: LineEdit
var _cargo_cap_edit: LineEdit
var _max_g_edit: LineEdit
var _engine_opt: OptionButton
var _engine_ids: Array[String] = []
var _weapon_opt: OptionButton
var _weapon_ids: Array[String] = []
var _pdc_opt: OptionButton
var _pdc_ids: Array[String] = []
var _reactor_edit: LineEdit
var _radiator_edit: LineEdit
var _heatsink_edit: LineEdit
var _hp_pdc_edit: LineEdit
var _hp_rail_edit: LineEdit
var _hp_torp_edit: LineEdit
var _hp_tether_edit: LineEdit
var _role_opt: OptionButton
var _role_ids: Array[String] = []
var _cabin_opt: OptionButton
var _cabin_ids: Array[String] = []
var _berth_opt: OptionButton
var _berth_ids: Array[String] = []
var _hab_berths_edit: LineEdit
var _min_crew_edit: LineEdit
var _sig_mult_edit: LineEdit
var _sens_mult_edit: LineEdit
var _mine_mult_edit: LineEdit
var _lab_tier_edit: LineEdit
var _spec_json_edit: TextEdit

var _cert_banner: Label
var _metrics_lbl: Label
var _warnings_lbl: Label
var _pu_station_opt: OptionButton
var _pu_station_ids: Array[String] = []
var _pu_ship_id_edit: LineEdit
var _playtest_scen_opt: OptionButton
var _playtest_scen_ids: Array[String] = []
var _spawn_pu_btn: Button

# Native 3D turntable preview
var _vp_container: SubViewportContainer
var _vp: SubViewport
var _cam: Camera3D
var _turntable_root: Node3D
var _turntable_pivot: Node3D
var _gizmo_view: Node3D
var _orbit_yaw := -0.95
var _orbit_pitch := 0.28
var _orbit_dist := 62.0
var _dragging := false


func _ready() -> void:
	size_flags_horizontal = Control.SIZE_EXPAND_FILL
	size_flags_vertical = Control.SIZE_EXPAND_FILL
	add_theme_constant_override("separation", 12)
	_build_ui()
	_load_fallback_hull()


func _build_ui() -> void:
	# LEFT COLUMN: Category switcher, clone bar, structured editor & JSON overrides
	var left_pair := UI.mk_scroll_column(380.0, 1.15)
	var left_scroll: ScrollContainer = left_pair[0]
	var lv: VBoxContainer = left_pair[1]
	add_child(left_scroll)

	var left_panel := UI.mk_panel("accent_teal", 10, 0.88)
	lv.add_child(left_panel)
	var lp := VBoxContainer.new()
	lp.add_theme_constant_override("separation", 8)
	left_panel.add_child(lp)

	lp.add_child(UI.mk_section_hdr("CS-01 · SHIPYARD STUDIO (SINGLE PYTHON SOURCE OF TRUTH)"))

	var sub_row := HFlowContainer.new()
	sub_row.add_theme_constant_override("h_separation", 6)
	sub_row.add_theme_constant_override("v_separation", 6)
	lp.add_child(sub_row)
	for pair in [["hulls", "HULLS"], ["engines", "ENGINES"], ["weapons", "WEAPONS"], ["pdcs", "PDCS"], ["loadouts", "LOADOUTS"]]:
		var ck: String = pair[0]
		var btn := UI.mk_btn(str(pair[1]), func() -> void: switch_category(ck))
		sub_row.add_child(btn)
		_cat_btns[ck] = btn

	var clone_row := HBoxContainer.new()
	clone_row.add_theme_constant_override("separation", 6)
	lp.add_child(clone_row)
	_item_opt = UI.mk_field_opt(clone_row, "Stock / Custom Template")
	var load_btn := UI.mk_btn("LOAD / CLONE", func() -> void: load_selected_template(true), "7ce8ff")
	load_btn.size_flags_vertical = Control.SIZE_SHRINK_END
	clone_row.add_child(load_btn)
	var edit_btn := UI.mk_btn("OPEN EXACT", func() -> void: load_selected_template(false), "ffb275")
	edit_btn.size_flags_vertical = Control.SIZE_SHRINK_END
	clone_row.add_child(edit_btn)

	var id_row := HBoxContainer.new()
	id_row.add_theme_constant_override("separation", 8)
	lp.add_child(id_row)
	_id_edit = UI.mk_field_text(id_row, "Manifest ID (snake_case)", "custom_valkyrie_corvette")
	_title_edit = UI.mk_field_text(id_row, "Display Title", "Valkyrie Custom Corvette")

	_hull_fields_box = VBoxContainer.new()
	_hull_fields_box.add_theme_constant_override("separation", 8)
	lp.add_child(_hull_fields_box)

	var g1 := GridContainer.new()
	g1.columns = 3
	g1.add_theme_constant_override("h_separation", 8)
	g1.add_theme_constant_override("v_separation", 6)
	_hull_fields_box.add_child(g1)
	_visual_opt = UI.mk_field_opt(g1, "3D Visual Hull Model")
	_len_edit = UI.mk_field_text(g1, "Length (m)", "46.0")
	_beam_edit = UI.mk_field_text(g1, "Beam (m)", "16.0")
	_height_edit = UI.mk_field_text(g1, "Height (m)", "14.0")
	_dry_mass_edit = UI.mk_field_text(g1, "Dry Mass (kg)", "1400")
	_main_fuel_edit = UI.mk_field_text(g1, "Main Fuel (kg)", "420")
	_rcs_fuel_edit = UI.mk_field_text(g1, "RCS Fuel (kg)", "90")
	_cargo_cap_edit = UI.mk_field_text(g1, "Cargo Cap (kg)", "600")
	_max_g_edit = UI.mk_field_text(g1, "Max Safe G", "3.0")

	var g2 := GridContainer.new()
	g2.columns = 3
	g2.add_theme_constant_override("h_separation", 8)
	g2.add_theme_constant_override("v_separation", 6)
	_hull_fields_box.add_child(g2)
	_engine_opt = UI.mk_field_opt(g2, "Main Drive Profile")
	_weapon_opt = UI.mk_field_opt(g2, "Primary Railgun")
	_pdc_opt = UI.mk_field_opt(g2, "Rotary PDC")
	_reactor_edit = UI.mk_field_text(g2, "Reactor (MW)", "24.0")
	_radiator_edit = UI.mk_field_text(g2, "Radiator (m²)", "58.0")
	_heatsink_edit = UI.mk_field_text(g2, "Heatsink Max (K)", "620")
	_hp_pdc_edit = UI.mk_field_text(g2, "PDC Hardpoints", "2")
	_hp_rail_edit = UI.mk_field_text(g2, "Rail Mounts", "1")
	_hp_torp_edit = UI.mk_field_text(g2, "Torpedo Bays", "2")
	_hp_tether_edit = UI.mk_field_text(g2, "Tether Winch", "1")

	var g3 := GridContainer.new()
	g3.columns = 3
	g3.add_theme_constant_override("h_separation", 8)
	g3.add_theme_constant_override("v_separation", 6)
	_hull_fields_box.add_child(g3)
	_role_opt = UI.mk_field_opt(g3, "Hull Role Class")
	_role_ids = UI.populate_opt(_role_opt, [
		["escort", "escort"], ["gunship", "gunship"], ["patrol", "patrol"], ["recon", "recon"],
		["courier", "courier"], ["tug", "tug"], ["mining", "mining"], ["stealth", "stealth"],
		["research", "research"], ["scout", "scout"], ["racing", "racing"],
		["transport_third", "transport_third"], ["transport_second", "transport_second"],
		["transport_first", "transport_first"], ["destroyer", "destroyer"], ["cruiser", "cruiser"],
	], "escort")
	_cabin_opt = UI.mk_field_opt(g3, "Cabin Class")
	_cabin_ids = UI.populate_opt(_cabin_opt, [
		["THIRD_CLASS", "THIRD_CLASS"], ["SECOND_CLASS", "SECOND_CLASS"], ["FIRST_CLASS", "FIRST_CLASS"],
	], "SECOND_CLASS")
	_berth_opt = UI.mk_field_opt(g3, "Berth Size Class")
	_berth_ids = UI.populate_opt(_berth_opt, [
		["SMALL", "SMALL"], ["MEDIUM", "MEDIUM"], ["LARGE", "LARGE"], ["CAPITAL", "CAPITAL"],
	], "MEDIUM")
	_hab_berths_edit = UI.mk_field_text(g3, "Hab Berths", "6")
	_min_crew_edit = UI.mk_field_text(g3, "Min Crew", "2")
	_lab_tier_edit = UI.mk_field_text(g3, "Science Lab Tier", "0")
	_sig_mult_edit = UI.mk_field_text(g3, "IR Sig Mult", "1.0")
	_sens_mult_edit = UI.mk_field_text(g3, "Sensor Mult", "1.0")
	_mine_mult_edit = UI.mk_field_text(g3, "Mining Mult", "1.0")

	_spec_json_edit = UI.mk_field_textarea(lp, "Component / Full Spec JSON (Engines, Weapons, PDCs, Loadouts & Advanced Fields)", 140.0)

	# RIGHT COLUMN: Native 3D Turntable + Certification Telemetry + Actions
	var right_pair := UI.mk_scroll_column(340.0, 0.95)
	var right_scroll: ScrollContainer = right_pair[0]
	var rv: VBoxContainer = right_pair[1]
	add_child(right_scroll)

	var vp_panel := UI.mk_panel("accent_teal", 8, 0.90)
	rv.add_child(vp_panel)
	var vp_box := VBoxContainer.new()
	vp_box.add_theme_constant_override("separation", 6)
	vp_panel.add_child(vp_box)

	var vp_hdr := HBoxContainer.new()
	vp_hdr.add_theme_constant_override("separation", 6)
	vp_box.add_child(vp_hdr)
	vp_hdr.add_child(UI.mk_section_hdr("NATIVE 3D TURNTABLE & HARDPOINT GIZMOS"))
	var gz_btn := UI.mk_btn("GIZMOS", func() -> void:
		if _gizmo_view != null:
			_gizmo_view.set_gizmos_enabled(not _gizmo_view.gizmos_enabled)
	, "8de4dd")
	vp_hdr.add_child(gz_btn)
	var pl_btn := UI.mk_btn("PLUME", func() -> void:
		if _gizmo_view != null:
			_gizmo_view.set_plume_preview_enabled(not _gizmo_view.plume_preview_enabled)
	, "ffb275")
	vp_hdr.add_child(pl_btn)

	_build_3d_preview(vp_box)

	var cert_panel := UI.mk_panel("accent_amber", 10, 0.88)
	rv.add_child(cert_panel)
	var cp := VBoxContainer.new()
	cp.add_theme_constant_override("separation", 8)
	cert_panel.add_child(cp)

	cp.add_child(UI.mk_section_hdr("CONSERVATION & CERTIFICATION TELEMETRY", "ffb275"))
	_cert_banner = UI.mk_banner("READY · Click VALIDATE to certify via Python Shipyard Validator")
	cp.add_child(_cert_banner)

	_metrics_lbl = Label.new()
	_metrics_lbl.text = "dV: -- | TWR: -- | Radiator: -- | Reactor: -- | PDC Sky: --"
	_metrics_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_metrics_lbl.add_theme_font_size_override("font_size", 11)
	cp.add_child(_metrics_lbl)

	_warnings_lbl = Label.new()
	_warnings_lbl.text = ""
	_warnings_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_warnings_lbl.add_theme_color_override("font_color", Color("ffb275"))
	_warnings_lbl.add_theme_font_size_override("font_size", 11)
	cp.add_child(_warnings_lbl)

	var act_row := HFlowContainer.new()
	act_row.add_theme_constant_override("h_separation", 6)
	act_row.add_theme_constant_override("v_separation", 6)
	cp.add_child(act_row)
	act_row.add_child(UI.mk_btn("VALIDATE", func() -> void: validate_current(), "62f5a8"))
	act_row.add_child(UI.mk_btn("SAVE TO OVERLAY", func() -> void: save_current(), "7ce8ff"))
	act_row.add_child(UI.mk_btn("DELETE CUSTOM", func() -> void: delete_current(), "ff8070"))
	act_row.add_child(UI.mk_btn("DRY-RUN CHECK", func() -> void: dry_run_current(), "ffb275"))
	act_row.add_child(UI.mk_btn("JSON INSPECT / IMPORT", func() -> void:
		sync_doc_from_ui()
		json_inspect_requested.emit("Shipyard %s JSON" % active_category.to_upper(), current_doc, func(new_doc: Dictionary) -> void:
			apply_doc(new_doc, true)
		)
	))

	var pt_row := HBoxContainer.new()
	pt_row.add_theme_constant_override("separation", 6)
	cp.add_child(pt_row)
	_playtest_scen_opt = UI.mk_field_opt(pt_row, "Playtest Arena")
	_playtest_scen_ids = UI.populate_opt(_playtest_scen_opt, [
		["flight_lab_02", "flight_lab_02 (Docking)"],
		["encounter_01", "encounter_01 (Combat)"],
		["orbital_skirmish_01", "orbital_skirmish_01"],
		["sector_01", "sector_01 (Belt Sandbox)"],
	])
	var pt_btn := UI.mk_btn("PLAYTEST IN 3D", func() -> void: launch_playtest(), "62f5a8")
	pt_btn.size_flags_vertical = Control.SIZE_SHRINK_END
	pt_row.add_child(pt_btn)

	var pu_row := HBoxContainer.new()
	pu_row.add_theme_constant_override("separation", 6)
	cp.add_child(pu_row)
	_pu_station_opt = UI.mk_field_opt(pu_row, "PU Station")
	_pu_station_ids = UI.populate_opt(_pu_station_opt, [
		["ceres_low_depot", "Ceres Low Depot"],
		["ceres_high_depot", "Ceres High Depot"],
		["earth_leo_gateway", "Earth LEO Gateway"],
		["mars_ares_hub", "Mars Ares Hub"],
		["titan_industrial_hub", "Titan Industrial Hub"],
	])
	_pu_ship_id_edit = UI.mk_field_text(pu_row, "PU Ship ID (optional)", "", "auto")
	_spawn_pu_btn = UI.mk_btn("SPAWN IN PU", func() -> void: spawn_in_pu(), "ffb275")
	_spawn_pu_btn.size_flags_vertical = Control.SIZE_SHRINK_END
	pu_row.add_child(_spawn_pu_btn)

	_update_category_buttons()


func _build_3d_preview(parent: Control) -> void:
	_vp_container = SubViewportContainer.new()
	_vp_container.custom_minimum_size = Vector2(300, 210)
	_vp_container.stretch = true
	_vp_container.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_vp_container.gui_input.connect(_on_vp_input)
	parent.add_child(_vp_container)

	_vp = SubViewport.new()
	_vp.size = Vector2i(420, 240)
	_vp.render_target_update_mode = SubViewport.UPDATE_WHEN_VISIBLE
	_vp.own_world_3d = true
	_vp_container.add_child(_vp)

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
	sun.rotation_degrees = Vector3(-34.0, -42.0, 0.0)
	sun.light_energy = 2.0
	_vp.add_child(sun)

	_cam = Camera3D.new()
	_cam.fov = 44.0
	_cam.near = 0.2
	_cam.far = 4000.0
	_vp.add_child(_cam)

	_turntable_root = Node3D.new()
	_vp.add_child(_turntable_root)

	_turntable_pivot = Node3D.new()
	_turntable_root.add_child(_turntable_pivot)

	_gizmo_view = HardpointGizmoView.new()
	_turntable_root.add_child(_gizmo_view)
	_update_3d_camera()


func _on_vp_input(ev: InputEvent) -> void:
	if ev is InputEventMouseButton:
		var mb: InputEventMouseButton = ev
		if mb.button_index == MOUSE_BUTTON_LEFT:
			_dragging = mb.pressed
		elif mb.button_index == MOUSE_BUTTON_WHEEL_UP and mb.pressed:
			_orbit_dist = clampf(_orbit_dist * 0.88, 14.0, 260.0)
			_update_3d_camera()
		elif mb.button_index == MOUSE_BUTTON_WHEEL_DOWN and mb.pressed:
			_orbit_dist = clampf(_orbit_dist * 1.14, 14.0, 260.0)
			_update_3d_camera()
	elif ev is InputEventMouseMotion and _dragging:
		var mm: InputEventMouseMotion = ev
		_orbit_yaw -= mm.relative.x * 0.012
		_orbit_pitch = clampf(_orbit_pitch + mm.relative.y * 0.01, -1.1, 1.1)
		_update_3d_camera()


func _update_3d_camera() -> void:
	if _cam == null:
		return
	var cp := cos(_orbit_pitch)
	var pos := Vector3(sin(_orbit_yaw) * cp, sin(_orbit_pitch), cos(_orbit_yaw) * cp) * _orbit_dist
	_cam.look_at_from_position(pos, Vector3.ZERO, Vector3.UP)


func _refresh_3d_model() -> void:
	if _turntable_pivot == null:
		return
	for ch in _turntable_pivot.get_children():
		_turntable_pivot.remove_child(ch)
		ch.free()
	var vis_key := str(current_doc.get("visual_model", "corvette_escort")).strip_edges()
	if vis_key.is_empty():
		vis_key = "corvette_escort"
	var len_m := maxf(8.0, float(current_doc.get("length_m", 46.0)))
	var model := AssetLoader.load_glb_instance("res://assets/models/%s.glb" % vis_key, true)
	if model != null:
		AssetLoader.fit_node_to_length_m(model, len_m, "z")
		_turntable_pivot.add_child(model)
	_orbit_dist = clampf(len_m * 1.45, 22.0, 220.0)
	_update_3d_camera()
	if _gizmo_view != null and _gizmo_view.has_method("rebuild_for_hull"):
		var hid := str(current_doc.get("hull_id", vis_key))
		_gizmo_view.rebuild_for_hull(hid if ScaleRegistry.has_hull(hid) else vis_key)


func _load_fallback_hull() -> void:
	current_doc = {
		"hull_id": "custom_valkyrie_corvette",
		"title": "Valkyrie Custom Corvette",
		"visual_model": "corvette_escort",
		"length_m": 46.0,
		"beam_m": 16.0,
		"height_m": 14.0,
		"dry_mass_kg": 1400.0,
		"main_fuel_kg": 420.0,
		"rcs_fuel_kg": 90.0,
		"cargo_capacity_kg": 600.0,
		"max_safe_g": 3.0,
		"engine_profile_id": "epstein_torch",
		"weapon_id": "railgun_stock",
		"pdc_id": "pdc_40mm_stock",
		"reactor_mw": 24.0,
		"radiator_area_m2": 58.0,
		"heatsink_max_k": 620.0,
		"rcs_max_n": 1200.0,
		"rcs_torque_nm": 1800.0,
		"enabled_seats": ["helm", "engineering", "ops", "command"],
		"hardpoints": {"pd_turrets": 2, "railguns": 1, "torpedo_bays": 2, "cm_racks": 12, "tether_winch": 1},
	}
	history.push(current_doc)
	_apply_doc_to_ui()


func _update_category_buttons() -> void:
	for k in _cat_btns:
		var b: Button = _cat_btns[k]
		b.add_theme_color_override("font_color", Color("62f5a8") if k == active_category else Color("c8d3e6"))
	if _hull_fields_box != null:
		_hull_fields_box.visible = (active_category == "hulls")


func switch_category(cat: String) -> void:
	active_category = cat
	_update_category_buttons()
	if api != null and not api.latest_catalogue.is_empty():
		on_catalogue_updated(api.latest_catalogue)
		load_selected_template(true)


func on_catalogue_updated(cat: Dictionary) -> void:
	if cat.is_empty():
		return
	var vis_entries: Array = []
	for vm in ["kestrel_recon", "lab_courier", "heavy_tug", "corvette_escort", "morrigan_patrol", "bastion_gunship"]:
		vis_entries.append([vm, vm])
	_visual_ids = UI.populate_opt(_visual_opt, vis_entries, str(current_doc.get("visual_model", "corvette_escort")))

	_engine_ids = _fill_cat_opt(_engine_opt, cat.get("engines", {}), str(current_doc.get("engine_profile_id", "epstein_torch")))
	_weapon_ids = _fill_cat_opt(_weapon_opt, cat.get("weapons", {}), str(current_doc.get("weapon_id", "railgun_stock")))
	_pdc_ids = _fill_cat_opt(_pdc_opt, cat.get("pdcs", {}), str(current_doc.get("pdc_id", "pdc_40mm_stock")))

	var src_map: Dictionary = cat.get(active_category, {}) if cat.get(active_category) is Dictionary else {}
	_item_ids = _fill_cat_opt(_item_opt, src_map, _doc_id_value(current_doc))
	if _spawn_pu_btn != null:
		_spawn_pu_btn.disabled = not bool(cat.get("pu_spawn_available", false))


func _fill_cat_opt(opt: OptionButton, src_map: Dictionary, selected: String) -> Array[String]:
	var entries: Array = []
	var keys := src_map.keys()
	keys.sort()
	for k in keys:
		var ks := str(k)
		var item: Dictionary = src_map[k] if src_map[k] is Dictionary else {}
		var tag := "[STOCK]" if bool(item.get("is_stock", false)) else "[CUSTOM]"
		var ttl := str(item.get("title", item.get("name", ks)))
		entries.append([ks, "%s %s (%s)" % [tag, ttl, ks]])
	if entries.is_empty():
		entries.append(["", "(None)"])
	return UI.populate_opt(opt, entries, selected)


func _id_key_for_category() -> String:
	match active_category:
		"hulls":
			return "hull_id"
		"engines":
			return "profile_id"
		"weapons":
			return "weapon_id"
		"pdcs":
			return "pdc_id"
		"loadouts":
			return "loadout_id"
		_:
			return "id"


func _doc_id_value(doc: Dictionary) -> String:
	return str(doc.get(_id_key_for_category(), doc.get("id", "")))


func load_selected_template(clone_as_custom: bool) -> void:
	if api == null or api.latest_catalogue.is_empty():
		return
	var sel_id := UI.opt_selected_id(_item_opt, _item_ids)
	var src_map: Dictionary = api.latest_catalogue.get(active_category, {}) if api.latest_catalogue.get(active_category) is Dictionary else {}
	if not src_map.has(sel_id) or not (src_map[sel_id] is Dictionary):
		return
	var cloned: Dictionary = UI.deep_copy(src_map[sel_id])
	var is_stock := bool(cloned.get("is_stock", false))
	cloned.erase("is_stock")
	if is_stock and clone_as_custom:
		var ik := _id_key_for_category()
		cloned[ik] = "custom_" + sel_id
		if cloned.has("title"):
			cloned["title"] = "Custom " + str(cloned["title"])
		elif cloned.has("name"):
			cloned["name"] = "Custom " + str(cloned["name"])
	apply_doc(cloned, true)
	toast_requested.emit("Loaded %s template '%s'." % [active_category, _doc_id_value(cloned)], false)


func apply_doc(doc: Dictionary, record_history: bool = true) -> void:
	current_doc = UI.deep_copy(doc)
	if record_history:
		history.push(current_doc)
	_apply_doc_to_ui()


func _apply_doc_to_ui() -> void:
	var ik := _id_key_for_category()
	_id_edit.text = str(current_doc.get(ik, ""))
	_title_edit.text = str(current_doc.get("title", current_doc.get("name", "")))
	if active_category == "hulls":
		_len_edit.text = str(current_doc.get("length_m", 46.0))
		_beam_edit.text = str(current_doc.get("beam_m", 16.0))
		_height_edit.text = str(current_doc.get("height_m", 14.0))
		_dry_mass_edit.text = str(current_doc.get("dry_mass_kg", 1400.0))
		_main_fuel_edit.text = str(current_doc.get("main_fuel_kg", 420.0))
		_rcs_fuel_edit.text = str(current_doc.get("rcs_fuel_kg", 90.0))
		_cargo_cap_edit.text = str(current_doc.get("cargo_capacity_kg", 600.0))
		_max_g_edit.text = str(current_doc.get("max_safe_g", 3.0))
		_reactor_edit.text = str(current_doc.get("reactor_mw", 24.0))
		_radiator_edit.text = str(current_doc.get("radiator_area_m2", 58.0))
		_heatsink_edit.text = str(current_doc.get("heatsink_max_k", 620.0))
		var hp: Dictionary = current_doc.get("hardpoints", {}) if current_doc.get("hardpoints") is Dictionary else {}
		_hp_pdc_edit.text = str(hp.get("pd_turrets", 2))
		_hp_rail_edit.text = str(hp.get("railguns", 1))
		_hp_torp_edit.text = str(hp.get("torpedo_bays", 2))
		_hp_tether_edit.text = str(hp.get("tether_winch", 0))
		_select_opt(_visual_opt, _visual_ids, str(current_doc.get("visual_model", "corvette_escort")))
		_select_opt(_engine_opt, _engine_ids, str(current_doc.get("engine_profile_id", "epstein_torch")))
		_select_opt(_weapon_opt, _weapon_ids, str(current_doc.get("weapon_id", "railgun_stock")))
		_select_opt(_pdc_opt, _pdc_ids, str(current_doc.get("pdc_id", "pdc_40mm_stock")))
		_select_opt(_role_opt, _role_ids, str(current_doc.get("role_class", "escort")))
		_select_opt(_cabin_opt, _cabin_ids, str(current_doc.get("cabin_class", "SECOND_CLASS")))
		_select_opt(_berth_opt, _berth_ids, str(current_doc.get("berth_size_class", "MEDIUM")))
		_hab_berths_edit.text = str(current_doc.get("hab_berths", 6))
		_min_crew_edit.text = str(current_doc.get("min_crew", 2))
		_lab_tier_edit.text = str(current_doc.get("science_lab_tier", 0))
		_sig_mult_edit.text = str(current_doc.get("signature_multiplier", 1.0))
		_sens_mult_edit.text = str(current_doc.get("sensor_range_multiplier", 1.0))
		_mine_mult_edit.text = str(current_doc.get("mining_yield_multiplier", 1.0))
		_refresh_3d_model()
	_spec_json_edit.text = JSON.stringify(current_doc, "  ")


func _select_opt(opt: OptionButton, ids: Array[String], target: String) -> void:
	var idx := ids.find(target)
	if idx >= 0:
		opt.select(idx)


func sync_doc_from_ui() -> Dictionary:
	if active_category != "hulls":
		var parsed: Variant = JSON.parse_string(_spec_json_edit.text)
		if parsed is Dictionary:
			current_doc = parsed
		var ik := _id_key_for_category()
		if not _id_edit.text.strip_edges().is_empty():
			current_doc[ik] = _id_edit.text.strip_edges().to_lower()
		if not _title_edit.text.strip_edges().is_empty():
			var tkey := "name" if active_category == "engines" else "title"
			current_doc[tkey] = _title_edit.text.strip_edges()
		return current_doc

	current_doc["hull_id"] = _id_edit.text.strip_edges().to_lower()
	current_doc["title"] = _title_edit.text.strip_edges()
	var vm := UI.opt_selected_id(_visual_opt, _visual_ids)
	if not vm.is_empty():
		current_doc["visual_model"] = vm
	current_doc["length_m"] = float(_len_edit.text)
	current_doc["beam_m"] = float(_beam_edit.text)
	current_doc["height_m"] = float(_height_edit.text)
	current_doc["dry_mass_kg"] = float(_dry_mass_edit.text)
	current_doc["main_fuel_kg"] = float(_main_fuel_edit.text)
	current_doc["rcs_fuel_kg"] = float(_rcs_fuel_edit.text)
	current_doc["cargo_capacity_kg"] = float(_cargo_cap_edit.text)
	current_doc["max_safe_g"] = float(_max_g_edit.text)
	var eng := UI.opt_selected_id(_engine_opt, _engine_ids)
	if not eng.is_empty():
		current_doc["engine_profile_id"] = eng
	var wpn := UI.opt_selected_id(_weapon_opt, _weapon_ids)
	if not wpn.is_empty():
		current_doc["weapon_id"] = wpn
	var pdc := UI.opt_selected_id(_pdc_opt, _pdc_ids)
	if not pdc.is_empty():
		current_doc["pdc_id"] = pdc
	current_doc["reactor_mw"] = float(_reactor_edit.text)
	current_doc["radiator_area_m2"] = float(_radiator_edit.text)
	current_doc["heatsink_max_k"] = float(_heatsink_edit.text)
	var hp: Dictionary = current_doc.get("hardpoints", {}) if current_doc.get("hardpoints") is Dictionary else {}
	hp["pd_turrets"] = int(_hp_pdc_edit.text)
	hp["railguns"] = int(_hp_rail_edit.text)
	hp["torpedo_bays"] = int(_hp_torp_edit.text)
	hp["tether_winch"] = int(_hp_tether_edit.text)
	current_doc["hardpoints"] = hp
	var rc_s := UI.opt_selected_id(_role_opt, _role_ids)
	if not rc_s.is_empty():
		current_doc["role_class"] = rc_s
	var cc_s := UI.opt_selected_id(_cabin_opt, _cabin_ids)
	if not cc_s.is_empty():
		current_doc["cabin_class"] = cc_s
	var bs_s := UI.opt_selected_id(_berth_opt, _berth_ids)
	if not bs_s.is_empty():
		current_doc["berth_size_class"] = bs_s
	current_doc["hab_berths"] = int(_hab_berths_edit.text)
	current_doc["min_crew"] = int(_min_crew_edit.text)
	current_doc["science_lab_tier"] = int(_lab_tier_edit.text)
	current_doc["signature_multiplier"] = float(_sig_mult_edit.text)
	current_doc["sensor_range_multiplier"] = float(_sens_mult_edit.text)
	current_doc["mining_yield_multiplier"] = float(_mine_mult_edit.text)
	_spec_json_edit.text = JSON.stringify(current_doc, "  ")
	return current_doc


func validate_current() -> Dictionary:
	if api == null:
		return {"ok": false, "valid": false, "error": "api_not_connected"}
	var payload := sync_doc_from_ui()
	history.push(payload)
	var res: Dictionary = await api.validate_shipyard(active_category, payload)
	last_validation = res
	var data: Dictionary = res.get("data", {}) if res.get("data") is Dictionary else {}
	if not res.get("ok", false) or not bool(data.get("valid", false)):
		var err := str(data.get("error", res.get("error", "validation_failed")))
		UI.set_banner_state(_cert_banner, "REJECTED · %s" % err, true)
		_warnings_lbl.text = ""
		toast_requested.emit("Validation rejected: %s" % err, true)
		return res
	UI.set_banner_state(_cert_banner, "CERTIFIED · %s PASSES CONSERVATION LAWS" % active_category.to_upper(), false)
	var m: Dictionary = data.get("metrics", {}) if data.get("metrics") is Dictionary else {}
	if not m.is_empty():
		var rcert: Dictionary = m.get("role_certification", {}) if m.get("role_certification") is Dictionary else {}
		var role_sfx := (" | Role: %s/%s/%db/T%d" % [
			str(rcert.get("berth_size_class", "MED")),
			str(rcert.get("cabin_class", "SECOND_CLASS")).replace("_CLASS", ""),
			int(rcert.get("hab_berths", 0)),
			int(rcert.get("science_lab_tier", 0)),
		]) if not rcert.is_empty() else ""
		_metrics_lbl.text = "dV: %.0f m/s (full %.0f) | TWR: %.2f G | Rad 100%%: %.0f K | Margin: %.1f MW | PDC Sky: %.1f%%%s" % [
			float(m.get("delta_v_unloaded_mps", m.get("dv_unloaded_mps", 0.0))),
			float(m.get("delta_v_loaded_mps", m.get("dv_loaded_mps", 0.0))),
			float(m.get("twr_wet_g", 0.0)),
			float(m.get("steady_radiator_max_k", m.get("radiator_eq_100_k", 0.0))),
			float(m.get("reactor_margin_mw", m.get("reactor_combat_margin_mw", 0.0))),
			float(m.get("pdc_coverage_pct", m.get("pdc_sky_coverage_pct", 0.0))),
			role_sfx,
		]
	else:
		_metrics_lbl.text = "Validated %s '%s'." % [active_category, _doc_id_value(payload)]
	var warns: Array = data.get("warnings", []) if data.get("warnings") is Array else []
	_warnings_lbl.text = ("\n".join(warns.map(func(x: Variant) -> String: return "WARN: " + str(x)))) if not warns.is_empty() else ""
	if active_category == "hulls":
		_refresh_3d_model()
	return res


func save_current() -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var payload := sync_doc_from_ui()
	var res: Dictionary = await api.save_shipyard(active_category, payload)
	var data: Dictionary = res.get("data", {}) if res.get("data") is Dictionary else {}
	if not res.get("ok", false):
		var err := str(data.get("error", res.get("error", "save_failed")))
		UI.set_banner_state(_cert_banner, "SAVE REJECTED (%d) · %s" % [int(res.get("status", 0)), err], true)
		toast_requested.emit("Save rejected: %s" % err, true)
		return res
	UI.set_banner_state(_cert_banner, "SAVED · %s/%s (hash=%s)" % [active_category, str(data.get("item_id", "")), str(data.get("content_hash", ""))], false)
	toast_requested.emit("Saved %s '%s' to overlay." % [active_category, str(data.get("item_id", ""))], false)
	catalogue_reload_requested.emit()
	return res


func delete_current() -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var iid := _id_edit.text.strip_edges().to_lower()
	var res: Dictionary = await api.delete_shipyard(active_category, iid)
	if not res.get("ok", false):
		toast_requested.emit("Delete failed: %s" % str(res.get("error", "")), true)
		return res
	toast_requested.emit("Deleted custom %s '%s'." % [active_category, iid], false)
	catalogue_reload_requested.emit()
	return res


func dry_run_current() -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var hid := _id_edit.text.strip_edges().to_lower()
	var scen := UI.opt_selected_id(_playtest_scen_opt, _playtest_scen_ids)
	var res: Dictionary = await api.playtest_shipyard({"hull_id": hid, "scenario_id": scen, "dry_run": true})
	var data: Dictionary = res.get("data", {}) if res.get("data") is Dictionary else {}
	if not res.get("ok", false):
		toast_requested.emit("Dry-run failed: %s" % str(res.get("error", "")), true)
		return res
	toast_requested.emit("5-tick dry-run OK: hull=%s dry=%.0fkg main=%.0fN" % [str(data.get("hull_id", hid)), float(data.get("dry_mass_kg", 0.0)), float(data.get("main_max_n", 0.0))], false)
	return res


func launch_playtest() -> void:
	var hid := _id_edit.text.strip_edges().to_lower()
	var scen := UI.opt_selected_id(_playtest_scen_opt, _playtest_scen_ids)
	launch_sortie_requested.emit({"scenario": scen, "hull": hid, "loadout": "standard", "difficulty": "spacer", "seed": 42, "crew": false})


func spawn_in_pu() -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var body := {
		"hull_id": _id_edit.text.strip_edges().to_lower(),
		"station_id": UI.opt_selected_id(_pu_station_opt, _pu_station_ids),
	}
	var sid := _pu_ship_id_edit.text.strip_edges().to_lower()
	if not sid.is_empty():
		body["ship_id"] = sid
	var res: Dictionary = await api.spawn_pu_ship(body)
	if not res.get("ok", false):
		toast_requested.emit("PU spawn failed (%d): %s" % [int(res.get("status", 0)), str(res.get("error", ""))], true)
		return res
	toast_requested.emit("Spawned docked PU ship '%s'!" % str((res.get("data", {}) as Dictionary).get("ship_id", "")), false)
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
