extends Control
## Sprint 34 In-Game 3D Drydock Outfitting Hangar (ADR-038).
## Live .glb turntable + 2D PDC arc & compartment deck cutaway + 6 hulls x 6 loadouts.

signal selection_confirmed(hull_id: String, loadout_id: String)
signal back_requested

const AssetLoader = preload("res://asset_loader.gd")
const DeepSpaceSkyShader = preload("res://shaders/deep_space_sky.gdshader")

const HULL_SPECS := {
	"kestrel_recon": {"title": "Kestrel Recon", "role": "Stealth Scout", "dry_kg": 720, "fuel_kg": 140, "thrust_n": 18000, "pdc": 1, "rail": 0, "torp": 2, "winch": 0},
	"lab_courier": {"title": "Lab Courier", "role": "Fast Blockade Runner", "dry_kg": 900, "fuel_kg": 180, "thrust_n": 24000, "pdc": 1, "rail": 0, "torp": 0, "winch": 1},
	"heavy_tug": {"title": "Heavy Belt Tug", "role": "Salvage & Tender", "dry_kg": 1650, "fuel_kg": 340, "thrust_n": 38000, "pdc": 1, "rail": 0, "torp": 0, "winch": 1},
	"corvette_escort": {"title": "Tachi Corvette", "role": "Fast Attack Escort", "dry_kg": 1100, "fuel_kg": 220, "thrust_n": 30000, "pdc": 2, "rail": 1, "torp": 2, "winch": 0},
	"morrigan_patrol": {"title": "Morrigan Patrol", "role": "Patrol Interceptor", "dry_kg": 860, "fuel_kg": 160, "thrust_n": 26000, "pdc": 2, "rail": 0, "torp": 2, "winch": 0},
	"bastion_gunship": {"title": "Bastion Gunship", "role": "Heavy Siege Cruiser", "dry_kg": 2100, "fuel_kg": 360, "thrust_n": 46000, "pdc": 4, "rail": 2, "torp": 4, "winch": 0},
}

const LOADOUT_SPECS := {
	"standard": {"title": "Standard Baseline Fit", "req": "", "note": "Balanced mass, inertia, and power budget."},
	"aux_fuel_tank": {"title": "Auxiliary Deuterium Tank", "req": "", "note": "+120 kg main fuel, +30 kg RCS, +140 kg dry mass."},
	"cargo_pod": {"title": "External Salvage Cargo Pod", "req": "", "note": "+400 kg salvage bay, +180 kg dry mass."},
	"jammer_pod": {"title": "Wideband EM/IR EW Pod", "req": "", "note": "0.85 MW high-efficiency jammer +6 CM decoys."},
	"heavy_rail": {"title": "High-Impulse Rail Capacitor", "req": "rail", "note": "+12 slugs, 0.85 dmg, requires railgun mount."},
	"torp_salvo_rack": {"title": "Conformal Torpedo Rack", "req": "torp", "note": "+6 torpedoes & +2 tubes, requires torpedo bays."},
}


class _ArcSchematic extends Control:
	var hull_spec: Dictionary = {}
	var hull_id := "corvette_escort"

	func _init() -> void:
		custom_minimum_size = Vector2(360, 148)
		focus_mode = Control.FOCUS_NONE

	func set_spec(hid: String, spec: Dictionary) -> void:
		hull_id = hid
		hull_spec = spec
		queue_redraw()

	func _draw() -> void:
		var r := Rect2(Vector2.ZERO, size)
		draw_rect(r, Color(0.03, 0.05, 0.09, 0.92), true)
		draw_rect(r, Color("333b53"), false, 1.0)
		var cx := size.x * 0.30
		var cy := size.y * 0.54
		var rad := 44.0
		var pdc_n := int(hull_spec.get("pdc", 1))
		# Draw dorsal/ventral PDC coverage arcs
		draw_arc(Vector2(cx, cy), rad, -PI * 0.92, -PI * 0.08, 24, Color("8de4dd"), 2.0, true)
		if pdc_n >= 2:
			draw_arc(Vector2(cx, cy), rad, PI * 0.08, PI * 0.92, 24, Color("8de4dd"), 2.0, true)
		else:
			draw_arc(Vector2(cx, cy), rad, PI * 0.15, PI * 0.85, 16, Color(0.95, 0.45, 0.40, 0.55), 1.5, true)
		if int(hull_spec.get("rail", 0)) > 0:
			draw_line(Vector2(cx, cy - 10), Vector2(cx + 58, cy - 10), Color("ffb275"), 2.0)
			draw_string(ThemeDB.fallback_font, Vector2(cx + 22, cy - 16), "FIXED RAIL 0°", HORIZONTAL_ALIGNMENT_LEFT, -1, 9, Color("ffb275"))
		draw_rect(Rect2(cx - 24, cy - 8, 48, 16), Color("f2ecdf"), false, 1.5)
		draw_string(ThemeDB.fallback_font, Vector2(10, 16), "PDC ARCS (%d MOUNTS) & 6-DECK LAYOUT" % pdc_n, HORIZONTAL_ALIGNMENT_LEFT, -1, 10, Color("8de4dd"))
		var decks := ["BRIDGE", "OPS", "MAG", "ENG", "DRIVE", "CARGO"]
		for i in range(decks.size()):
			var dx := size.x * 0.54 + float(i % 2) * 76.0
			var dy := 28.0 + float(i / 2) * 34.0
			var dr := Rect2(dx, dy, 68, 26)
			draw_rect(dr, Color(0.08, 0.14, 0.22, 0.95), true)
			draw_rect(dr, Color("5fd4e8"), false, 1.0)
			draw_string(ThemeDB.fallback_font, Vector2(dx + 6, dy + 17), decks[i], HORIZONTAL_ALIGNMENT_LEFT, -1, 9, Color("eef4ff"))


var selected_hull := "corvette_escort"
var selected_loadout := "standard"
var _turntable_pivot: Node3D
var _turntable_root: Node3D
var _spec_lbl: Label
var _compat_lbl: Label
var _arc_view: _ArcSchematic
var _hull_btns: Dictionary = {}
var _loadout_btns: Dictionary = {}


func _ready() -> void:
	set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	focus_mode = Control.FOCUS_NONE

	var bg := ColorRect.new()
	bg.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	bg.color = Color(0.018, 0.028, 0.052, 1.0)
	add_child(bg)

	var margin := MarginContainer.new()
	margin.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	for side in ["margin_left", "margin_right", "margin_top", "margin_bottom"]:
		margin.add_theme_constant_override(side, 22)
	add_child(margin)

	var root_v := VBoxContainer.new()
	root_v.add_theme_constant_override("separation", 12)
	margin.add_child(root_v)

	var hdr := HBoxContainer.new()
	root_v.add_child(hdr)
	var title := Label.new()
	title.text = "TYCHO DRYDOCK HANGAR · HULL & ORDNANCE OUTFITTING"
	title.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	title.add_theme_font_size_override("font_size", 18)
	title.add_theme_color_override("font_color", Color("ffb275"))
	hdr.add_child(title)

	var back_b := _mk_btn("BACK TO MENU", func() -> void: back_requested.emit())
	hdr.add_child(back_b)

	var body := HBoxContainer.new()
	body.size_flags_vertical = Control.SIZE_EXPAND_FILL
	body.add_theme_constant_override("separation", 16)
	root_v.add_child(body)

	# Left column: 6 hull classes + 6 drydock loadouts
	var left_p := _mk_panel(Vector2(360, 0))
	body.add_child(left_p)
	var left_v := VBoxContainer.new()
	left_v.add_theme_constant_override("separation", 6)
	left_p.add_child(left_v)

	var h_lbl := Label.new()
	h_lbl.text = "SELECT HULL CLASS (6 ASYMMETRIC FRAMES)"
	h_lbl.add_theme_font_size_override("font_size", 12)
	h_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	left_v.add_child(h_lbl)
	for hid in HULL_SPECS.keys():
		var hkey := str(hid)
		var hs: Dictionary = HULL_SPECS[hkey]
		var b := _mk_btn("%s  —  %s" % [hs["title"], hs["role"]], func() -> void: select_hull(hkey))
		b.alignment = HORIZONTAL_ALIGNMENT_LEFT
		left_v.add_child(b)
		_hull_btns[hkey] = b

	var sep := HSeparator.new()
	left_v.add_child(sep)

	var l_lbl := Label.new()
	l_lbl.text = "DRYDOCK MODULE PRESET (6 FITS)"
	l_lbl.add_theme_font_size_override("font_size", 12)
	l_lbl.add_theme_color_override("font_color", Color("ffb275"))
	left_v.add_child(l_lbl)
	for lid in LOADOUT_SPECS.keys():
		var lkey := str(lid)
		var ls: Dictionary = LOADOUT_SPECS[lkey]
		var lb := _mk_btn(str(ls["title"]), func() -> void: select_loadout(lkey))
		lb.alignment = HORIZONTAL_ALIGNMENT_LEFT
		left_v.add_child(lb)
		_loadout_btns[lkey] = lb

	# Right column: 3D glTF turntable + PDC arc cutaway + confirmation
	var right_v := VBoxContainer.new()
	right_v.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	right_v.add_theme_constant_override("separation", 10)
	body.add_child(right_v)

	var svc := SubViewportContainer.new()
	svc.stretch = true
	svc.size_flags_vertical = Control.SIZE_EXPAND_FILL
	svc.custom_minimum_size = Vector2(460, 290)
	svc.focus_mode = Control.FOCUS_NONE
	right_v.add_child(svc)

	var vp := SubViewport.new()
	vp.own_world_3d = true
	vp.render_target_update_mode = SubViewport.UPDATE_WHEN_VISIBLE
	vp.size = Vector2i(640, 360)
	svc.add_child(vp)

	var key_l := DirectionalLight3D.new()
	key_l.rotation_degrees = Vector3(-32, 38, 0)
	key_l.light_color = Color("fff2dd")
	key_l.light_energy = 2.6
	vp.add_child(key_l)

	var env := WorldEnvironment.new()
	var e_res := Environment.new()
	var sky := Sky.new()
	var smat := ShaderMaterial.new()
	smat.shader = DeepSpaceSkyShader
	smat.set_shader_parameter("sun_dir", (key_l.basis.z).normalized())
	smat.set_shader_parameter("milky_way_intensity", 0.72)
	smat.set_shader_parameter("sun_intensity", 3.0)
	sky.sky_material = smat
	sky.process_mode = Sky.PROCESS_MODE_QUALITY
	e_res.background_mode = Environment.BG_SKY
	e_res.sky = sky
	e_res.ambient_light_source = Environment.AMBIENT_SOURCE_SKY
	e_res.ambient_light_sky_contribution = 0.72
	e_res.ambient_light_color = Color(0.32, 0.44, 0.60)
	e_res.ambient_light_energy = 0.85
	e_res.reflected_light_source = Environment.REFLECTION_SOURCE_SKY
	e_res.tonemap_mode = Environment.TONE_MAPPER_ACES
	e_res.tonemap_exposure = 1.08
	e_res.glow_enabled = DisplayServer.get_name() != "headless"
	e_res.glow_blend_mode = Environment.GLOW_BLEND_MODE_SOFTLIGHT
	e_res.glow_hdr_threshold = 1.15
	e_res.glow_intensity = 0.55
	e_res.glow_bloom = 0.20
	env.environment = e_res
	vp.add_child(env)

	var cam := Camera3D.new()
	cam.fov = 48.0
	cam.look_at_from_position(Vector3(4.2, 1.9, 5.0), Vector3(0.0, 0.05, 0.0), Vector3.UP)
	vp.add_child(cam)

	var rim_l := DirectionalLight3D.new()
	rim_l.rotation_degrees = Vector3(22, -142, 0)
	rim_l.light_color = Color("8de4dd")
	rim_l.light_energy = 1.35
	vp.add_child(rim_l)

	var fill_l := DirectionalLight3D.new()
	fill_l.rotation_degrees = Vector3(60, 120, 0)
	fill_l.light_color = Color("ffb275")
	fill_l.light_energy = 0.45
	vp.add_child(fill_l)

	_turntable_root = Node3D.new()
	vp.add_child(_turntable_root)
	_turntable_pivot = Node3D.new()
	_turntable_root.add_child(_turntable_pivot)

	var info_row := HBoxContainer.new()
	info_row.add_theme_constant_override("separation", 12)
	right_v.add_child(info_row)

	_arc_view = _ArcSchematic.new()
	info_row.add_child(_arc_view)

	var spec_p := _mk_panel(Vector2(280, 148))
	spec_p.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	info_row.add_child(spec_p)
	var sv := VBoxContainer.new()
	spec_p.add_child(sv)
	_spec_lbl = Label.new()
	_spec_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_spec_lbl.add_theme_font_size_override("font_size", 11)
	_spec_lbl.add_theme_color_override("font_color", Color("eef4ff"))
	sv.add_child(_spec_lbl)
	_compat_lbl = Label.new()
	_compat_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_compat_lbl.add_theme_font_size_override("font_size", 11)
	sv.add_child(_compat_lbl)

	var apply_b := _mk_btn("CONFIRM OUTFIT & RETURN TO LAUNCH", func() -> void:
		if _is_loadout_compatible(selected_hull, selected_loadout):
			selection_confirmed.emit(selected_hull, selected_loadout)
	)
	apply_b.add_theme_color_override("font_color", Color("62f5a8"))
	right_v.add_child(apply_b)

	select_hull(selected_hull)


func _process(delta: float) -> void:
	if not is_visible_in_tree():
		return
	if _turntable_pivot != null:
		_turntable_pivot.rotate_y(delta * 0.55)


func _mk_btn(txt: String, cb: Callable) -> Button:
	var b := Button.new()
	b.text = txt
	b.focus_mode = Control.FOCUS_NONE
	b.add_theme_font_size_override("font_size", 11)
	b.pressed.connect(cb)
	return b


func _mk_panel(min_sz: Vector2) -> PanelContainer:
	var p := PanelContainer.new()
	p.custom_minimum_size = min_sz
	p.focus_mode = Control.FOCUS_NONE
	var sb := StyleBoxFlat.new()
	sb.bg_color = Color(0.035, 0.055, 0.095, 0.94)
	sb.border_color = Color("5fd4e8")
	sb.set_border_width_all(1)
	sb.set_corner_radius_all(6)
	sb.set_content_margin_all(10)
	p.add_theme_stylebox_override("panel", sb)
	return p


func _is_loadout_compatible(hid: String, lid: String) -> bool:
	var req := str(LOADOUT_SPECS.get(lid, {}).get("req", ""))
	if req.is_empty():
		return true
	var hs: Dictionary = HULL_SPECS.get(hid, {})
	return int(hs.get(req, 0)) > 0


func select_hull(hid: String) -> void:
	if not HULL_SPECS.has(hid):
		return
	selected_hull = hid
	if not _is_loadout_compatible(selected_hull, selected_loadout):
		selected_loadout = "standard"
	if _turntable_pivot != null:
		for ch in _turntable_pivot.get_children():
			_turntable_pivot.remove_child(ch)
			ch.free()
		var inst := AssetLoader.load_glb_instance("res://assets/models/%s.glb" % hid, true)
		if inst != null:
			inst.scale = Vector3.ONE * 1.45
			_turntable_pivot.add_child(inst)
	_refresh_labels()


func select_loadout(lid: String) -> void:
	if not LOADOUT_SPECS.has(lid):
		return
	if not _is_loadout_compatible(selected_hull, lid):
		_compat_lbl.text = "INCOMPATIBLE: %s requires %s hardpoints on %s." % [
			lid.to_upper(), str(LOADOUT_SPECS[lid]["req"]).to_upper(), selected_hull.to_upper()
		]
		_compat_lbl.add_theme_color_override("font_color", Color("fd826b"))
		return
	selected_loadout = lid
	_refresh_labels()


func _refresh_labels() -> void:
	var hs: Dictionary = HULL_SPECS.get(selected_hull, {})
	var ls: Dictionary = LOADOUT_SPECS.get(selected_loadout, {})
	for hid in _hull_btns:
		(_hull_btns[hid] as Button).add_theme_color_override("font_color", Color("62f5a8") if hid == selected_hull else Color("d7e0ef"))
	for lid in _loadout_btns:
		var ok := _is_loadout_compatible(selected_hull, lid)
		var col := Color("ffb275") if lid == selected_loadout else (Color("c8d3e6") if ok else Color("68738a"))
		(_loadout_btns[lid] as Button).add_theme_color_override("font_color", col)
	if _arc_view != null:
		_arc_view.set_spec(selected_hull, hs)
	if _spec_lbl != null:
		_spec_lbl.text = "%s [%s]\nDry Mass: %d kg  |  Main Fuel: %d kg\nMax Thrust: %.1f kN  |  PDC: %d  Rail: %d  Torp: %d  Winch: %d\nLoadout: %s" % [
			str(hs.get("title", selected_hull)), selected_loadout.to_upper(),
			int(hs.get("dry_kg", 0)), int(hs.get("fuel_kg", 0)),
			float(hs.get("thrust_n", 0)) / 1000.0,
			int(hs.get("pdc", 0)), int(hs.get("rail", 0)), int(hs.get("torp", 0)), int(hs.get("winch", 0)),
			str(ls.get("note", "")),
		]
	if _compat_lbl != null:
		_compat_lbl.text = "DRYDOCK FIT READY · ALL HARDPOINTS VERIFIED"
		_compat_lbl.add_theme_color_override("font_color", Color("62f5a8"))
