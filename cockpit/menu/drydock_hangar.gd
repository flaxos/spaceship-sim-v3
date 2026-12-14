extends Control
## Sprint 42 (ADR-046): Interactive Drydock 2.0 Outfitting Hangar.
## Smooth drag-to-orbit & scroll-zoom on high-poly PBR turntable, hardpoint focus camera zoom
## (OVERVIEW / RAIL / PDC / AUX TANK / JAMMER), live comparative dV / TWR / IR bars & PDC arc schematic.

signal selection_confirmed(hull_id: String, loadout_id: String)
signal back_requested

const AssetLoader = preload("res://asset_loader.gd")
const DeepSpaceSkyShader = preload("res://shaders/deep_space_sky.gdshader")
const ExpanseTheme = preload("res://theme/expanse_theme.gd")

const HULL_SPECS := {
	"kestrel_recon": {"title": "Kestrel Stealth Recon & EW Boat", "short": "Kestrel Recon", "role": "Stealth Scout", "dry_kg": 680, "fuel_kg": 170, "thrust_n": 17500, "main_ve": 34000, "pdc": 1, "rail": 1, "torp": 1, "winch": 0, "ir_kw": 38.0},
	"lab_courier": {"title": "Hesper-Class Training Courier", "short": "Hesper Courier", "role": "Fast Blockade Runner", "dry_kg": 850, "fuel_kg": 180, "thrust_n": 14000, "main_ve": 25000, "pdc": 1, "rail": 1, "torp": 1, "winch": 1, "ir_kw": 52.0},
	"heavy_tug": {"title": "Belt Salvage Tug", "short": "Belt Salvage Tug", "role": "Salvage & Tender", "dry_kg": 2400, "fuel_kg": 450, "thrust_n": 24000, "main_ve": 28000, "pdc": 0, "rail": 0, "torp": 0, "winch": 1, "ir_kw": 88.0},
	"corvette_escort": {"title": "Meridian-Class Belt Escort", "short": "Meridian Corvette", "role": "Fast Attack Escort", "dry_kg": 1100, "fuel_kg": 220, "thrust_n": 30000, "main_ve": 32000, "pdc": 2, "rail": 1, "torp": 2, "winch": 0, "ir_kw": 68.0},
	"morrigan_patrol": {"title": "Vanguard Fast Patrol Interceptor", "short": "Vanguard Patrol", "role": "Patrol Interceptor", "dry_kg": 760, "fuel_kg": 165, "thrust_n": 26500, "main_ve": 30000, "pdc": 2, "rail": 1, "torp": 1, "winch": 0, "ir_kw": 56.0},
	"bastion_gunship": {"title": "Bastion Twin-Rail Heavy Gunship", "short": "Bastion Gunship", "role": "Twin-Rail Heavy Gunship", "dry_kg": 3200, "fuel_kg": 520, "thrust_n": 52000, "main_ve": 33000, "pdc": 4, "rail": 2, "torp": 4, "winch": 1, "ir_kw": 118.0},
}

const LOADOUT_SPECS := {
	"standard": {"title": "Standard Baseline Fit", "req": "", "req_min": 0, "d_dry": 0, "d_fuel": 0, "d_ir": 0.0, "focus": "overview", "note": "Balanced mass, inertia, and power budget."},
	"aux_fuel_tank": {"title": "Auxiliary Deuterium Tank", "req": "", "req_min": 0, "d_dry": 140, "d_fuel": 120, "d_ir": 4.0, "focus": "aux_tank", "note": "+120 kg main reaction mass, +30 kg RCS, +140 kg dry mass."},
	"cargo_pod": {"title": "External Salvage Cargo Pod", "req": "", "req_min": 0, "d_dry": 180, "d_fuel": 0, "d_ir": 6.0, "focus": "aux_tank", "note": "+400 kg salvage bay, +180 kg dry mass."},
	"jammer_pod": {"title": "Wideband EM/IR EW Pod", "req": "", "req_min": 0, "d_dry": 90, "d_fuel": 0, "d_ir": -14.0, "focus": "jammer_pod", "note": "0.85 MW high-efficiency jammer +6 CM decoys, +90 kg dry mass."},
	"heavy_rail": {"title": "High-Impulse Rail Capacitor", "req": "rail", "req_min": 1, "d_dry": 260, "d_fuel": 0, "d_ir": 11.0, "focus": "rail", "note": "+12 slugs, 0.85 dmg, +260 kg dry mass, requires railgun mount."},
	"torp_salvo_rack": {"title": "Conformal Torpedo Rack", "req": "torp", "req_min": 1, "d_dry": 210, "d_fuel": 0, "d_ir": 5.0, "focus": "pdc", "note": "+6 torpedoes & +2 tubes, +210 kg dry mass, requires torpedo bays."},
	"rocket_pod": {"title": "Unguided 70mm Rocket Pod", "req": "pdc", "req_min": 1, "d_dry": 95, "d_fuel": 0, "d_ir": 3.0, "focus": "pdc", "note": "16x lock-free 70mm salvo rockets, immune to CM flares."},
	"guided_missile_rack": {"title": "Guided Interceptor Missile Rack", "req": "torp", "req_min": 1, "d_dry": 130, "d_fuel": 0, "d_ir": 6.0, "focus": "pdc", "note": "10x agile 90 m/s² guided interceptors, fast 28t cycle."},
	"smart_torp_bay": {"title": "Smart Retargeting Torpedo Bay", "req": "torp", "req_min": 1, "d_dry": 165, "d_fuel": 0, "d_ir": 8.0, "focus": "pdc", "note": "+4 flare-resistant torpedoes with autonomous retargeting."},
	"gimbal_rail": {"title": "12° Tracking-Gimbal Twin-Rail", "req": "rail", "req_min": 2, "d_dry": 190, "d_fuel": 0, "d_ir": 10.0, "focus": "rail", "note": "±12° ballistic lead tracking mount (Bastion Twin-Rail only)."},
}

const HARDPOINT_PRESETS := {
	"overview": {"yaw": -1.08, "pitch": 0.30, "dist": 6.4, "target": Vector3(0.0, 0.05, 0.0), "label": "OVERVIEW"},
	"rail": {"yaw": -0.58, "pitch": 0.22, "dist": 3.8, "target": Vector3(0.0, 0.42, -1.65), "label": "BOW RAIL"},
	"pdc": {"yaw": 0.72, "pitch": 0.48, "dist": 3.9, "target": Vector3(0.0, 0.55, 0.15), "label": "PDC TURRET"},
	"aux_tank": {"yaw": -1.65, "pitch": 0.16, "dist": 4.2, "target": Vector3(0.0, -0.05, 0.45), "label": "PROPELLANT"},
	"jammer_pod": {"yaw": 2.35, "pitch": 0.26, "dist": 4.3, "target": Vector3(0.0, 0.25, 1.35), "label": "DRIVE / EW"},
}


class _ArcSchematic extends Control:
	var hull_spec: Dictionary = {}
	var hull_id := "corvette_escort"
	var loadout_id := "standard"
	var _mono: Font

	func _init() -> void:
		custom_minimum_size = Vector2(340, 148)
		focus_mode = Control.FOCUS_NONE
		_mono = ExpanseTheme.mono_bold()

	func set_spec(hid: String, spec: Dictionary, lid: String = "standard") -> void:
		hull_id = hid
		hull_spec = spec
		loadout_id = lid
		queue_redraw()

	func _draw() -> void:
		var font := _mono if _mono != null else ExpanseTheme.mono_bold()
		var r := Rect2(Vector2.ZERO, size)
		draw_rect(r, Color(0.03, 0.05, 0.09, 0.92), true)
		draw_rect(r, Color("333b53"), false, 1.0)
		var cx := size.x * 0.30
		var cy := size.y * 0.54
		var rad := 42.0
		var pdc_n := int(hull_spec.get("pdc", 1))
		if pdc_n >= 1:
			draw_arc(Vector2(cx, cy), rad, -PI * 0.92, -PI * 0.08, 24, Color("8de4dd"), 2.0, true)
		if pdc_n >= 2:
			draw_arc(Vector2(cx, cy), rad, PI * 0.08, PI * 0.92, 24, Color("8de4dd"), 2.0, true)
		else:
			draw_arc(Vector2(cx, cy), rad, PI * 0.15, PI * 0.85, 16, Color(0.95, 0.45, 0.40, 0.55), 1.5, true)
		if int(hull_spec.get("rail", 0)) > 0:
			if loadout_id == "gimbal_rail" and int(hull_spec.get("rail", 0)) >= 2:
				var g_rad := deg_to_rad(12.0)
				draw_arc(Vector2(cx + 18, cy), 34.0, -g_rad, g_rad, 12, Color("62f5a8"), 2.2, true)
				draw_line(Vector2(cx + 18, cy), Vector2(cx + 50, cy - 8), Color("62f5a8"), 1.5)
				draw_line(Vector2(cx + 18, cy), Vector2(cx + 50, cy + 8), Color("62f5a8"), 1.5)
				draw_string(font, Vector2(cx - 8, cy - 16), "GIMBAL RAIL ±12°", HORIZONTAL_ALIGNMENT_LEFT, -1, 8, Color("62f5a8"))
			else:
				draw_line(Vector2(cx, cy - 10), Vector2(cx + 46, cy - 10), Color("ffb275"), 2.0)
				draw_string(font, Vector2(cx - 26, cy - 16), "FIXED RAIL 0°", HORIZONTAL_ALIGNMENT_LEFT, -1, 8, Color("ffb275"))
		draw_rect(Rect2(cx - 24, cy - 8, 48, 16), Color("f2ecdf"), false, 1.5)
		draw_string(font, Vector2(10, 16), "PDC ARCS (%d) & 6-DECK LAYOUT" % pdc_n, HORIZONTAL_ALIGNMENT_LEFT, -1, 10, Color("8de4dd"))
		var decks := ["BRIDGE", "OPS", "MAG", "ENG", "DRIVE", "CARGO"]
		for i in range(decks.size()):
			var dx := size.x * 0.54 + float(i % 2) * 72.0
			var dy := 28.0 + float(i / 2) * 34.0
			var dr := Rect2(dx, dy, 64, 26)
			draw_rect(dr, Color(0.08, 0.14, 0.22, 0.95), true)
			draw_rect(dr, Color("5fd4e8"), false, 1.0)
			draw_string(font, Vector2(dx + 5, dy + 17), decks[i], HORIZONTAL_ALIGNMENT_LEFT, -1, 9, Color("eef4ff"))


class _StatBars extends Control:
	var dv_mps := 0.0
	var dv_base := 0.0
	var twr_g := 0.0
	var twr_base := 0.0
	var ir_kw := 0.0
	var ir_base := 0.0
	var _mono: Font

	func _init() -> void:
		custom_minimum_size = Vector2(240, 96)
		focus_mode = Control.FOCUS_NONE
		_mono = ExpanseTheme.mono_bold()

	func update_stats(hs: Dictionary, ls: Dictionary) -> void:
		var isp_ve := maxf(10_000.0, float(hs.get("main_ve", 28_000.0)))
		var b_dry := maxf(100.0, float(hs.get("dry_kg", 1000.0)))
		var b_fuel := maxf(10.0, float(hs.get("fuel_kg", 200.0)))
		var thr := float(hs.get("thrust_n", 25000.0))
		dv_base = isp_ve * log((b_dry + b_fuel) / b_dry)
		twr_base = thr / ((b_dry + b_fuel) * 9.80665)
		ir_base = float(hs.get("ir_kw", 60.0))

		var dry := b_dry + float(ls.get("d_dry", 0.0))
		var fuel := b_fuel + float(ls.get("d_fuel", 0.0))
		dv_mps = isp_ve * log((dry + fuel) / dry)
		twr_g = thr / ((dry + fuel) * 9.80665)
		ir_kw = maxf(12.0, ir_base + float(ls.get("d_ir", 0.0)))
		queue_redraw()

	func _draw() -> void:
		var w := size.x if size.x > 40.0 else custom_minimum_size.x
		var font := _mono if _mono != null else ExpanseTheme.mono_bold()
		var rows := [
			["dV", dv_mps, dv_base, 11000.0, "%.0f m/s", Color("7ce8ff")],
			["TWR", twr_g, twr_base, 4.0, "%.2f G", Color("62f5a8")],
			["IR", ir_kw, ir_base, 140.0, "%.0f kW", Color("ffb275")],
		]
		for i in range(rows.size()):
			var r: Array = rows[i]
			var y := 4.0 + float(i) * 30.0
			var cur: float = r[1]
			var base: float = r[2]
			var cap: float = r[3]
			var delta := cur - base
			var d_str := "" if absf(delta) < 0.01 else (" (%+.0f)" % delta if i != 1 else " (%+.2f)" % delta)
			var col: Color = r[5]
			draw_string(font, Vector2(2.0, y + 10.0), "%s  %s%s" % [r[0], r[4] % cur, d_str], HORIZONTAL_ALIGNMENT_LEFT, w - 4.0, 9, col)
			var bar := Rect2(2.0, y + 14.0, w - 4.0, 9.0)
			draw_rect(bar, Color(0.06, 0.10, 0.17, 0.95), true)
			draw_rect(Rect2(bar.position, Vector2(clampf(cur / cap, 0.0, 1.0) * bar.size.x, bar.size.y)), col, true)
			var bx := bar.position.x + clampf(base / cap, 0.0, 1.0) * bar.size.x
			draw_line(Vector2(bx, y + 12.0), Vector2(bx, y + 25.0), Color("f2ecdf"), 1.5)


var selected_hull := "corvette_escort"
var selected_loadout := "standard"
var focused_hardpoint := "overview"
var orbit_yaw := -1.08
var orbit_pitch := 0.30
var orbit_dist := 6.4
var manifest_sync_count := 0

var _hull_specs: Dictionary = {}
var _target_yaw := -1.08
var _target_pitch := 0.30
var _target_dist := 6.4
var _cam_target := Vector3(0.0, 0.05, 0.0)
var _cam_target_goal := Vector3(0.0, 0.05, 0.0)
var _dragging := false
var _auto_spin := true

var _turntable_pivot: Node3D
var _turntable_root: Node3D
var _cam: Camera3D
var _svc: SubViewportContainer
var _spec_lbl: Label
var _compat_lbl: Label
var _arc_view: _ArcSchematic
var _stat_bars: _StatBars
var _hull_btns: Dictionary = {}
var _loadout_btns: Dictionary = {}
var _focus_btns: Dictionary = {}


func _load_hull_specs_from_manifests() -> void:
	_hull_specs = {}
	manifest_sync_count = 0
	var base_dir := ProjectSettings.globalize_path("res://").path_join("../flight_lab/hulls/manifests")
	for hid_v in HULL_SPECS.keys():
		var hid := str(hid_v)
		var spec: Dictionary = (HULL_SPECS[hid] as Dictionary).duplicate(true)
		var mpath := base_dir.path_join("%s.json" % hid)
		if FileAccess.file_exists(mpath):
			var f := FileAccess.open(mpath, FileAccess.READ)
			if f != null:
				var parsed: Variant = JSON.parse_string(f.get_as_text())
				if parsed is Dictionary:
					var d: Dictionary = parsed
					if d.has("title"):
						spec["title"] = str(d["title"])
					if d.has("dry_mass_kg"):
						spec["dry_kg"] = int(roundf(float(d["dry_mass_kg"])))
					if d.has("main_fuel_cap_kg"):
						spec["fuel_kg"] = int(roundf(float(d["main_fuel_cap_kg"])))
					if d.has("main_max_n"):
						spec["thrust_n"] = int(roundf(float(d["main_max_n"])))
					if d.has("main_ve"):
						spec["main_ve"] = float(d["main_ve"])
					if d.get("hardpoints") is Dictionary:
						var hp: Dictionary = d["hardpoints"]
						spec["pdc"] = int(hp.get("pd_turrets", spec.get("pdc", 0)))
						spec["rail"] = int(hp.get("railguns", spec.get("rail", 0)))
						spec["torp"] = int(hp.get("torpedo_tubes", spec.get("torp", 0)))
						spec["winch"] = int(hp.get("tether_winch", spec.get("winch", 0)))
					manifest_sync_count += 1
		_hull_specs[hid] = spec


func _hull_spec(hid: String) -> Dictionary:
	if _hull_specs.is_empty():
		_load_hull_specs_from_manifests()
	return _hull_specs.get(hid, HULL_SPECS.get(hid, {}))


func _ready() -> void:
	_load_hull_specs_from_manifests()
	set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	focus_mode = Control.FOCUS_NONE
	theme = ExpanseTheme.build_theme()

	var bg := ColorRect.new()
	bg.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	bg.color = Color(0.014, 0.022, 0.044, 1.0)
	add_child(bg)

	var margin := MarginContainer.new()
	margin.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	for side in ["margin_left", "margin_right", "margin_top", "margin_bottom"]:
		margin.add_theme_constant_override(side, 22)
	add_child(margin)

	var root_v := VBoxContainer.new()
	root_v.add_theme_constant_override("separation", 10)
	margin.add_child(root_v)

	var hdr := HBoxContainer.new()
	hdr.add_theme_constant_override("separation", 8)
	root_v.add_child(hdr)
	var title := Label.new()
	title.text = "BELT DRYDOCK · DRAG TO ORBIT · SCROLL TO ZOOM · HARDPOINT & MOUNT INSPECTION"
	title.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	title.add_theme_font_override("font", ExpanseTheme.display_bold())
	title.add_theme_font_size_override("font_size", 17)
	title.add_theme_color_override("font_color", Color("ffb275"))
	hdr.add_child(title)

	var back_b := _mk_btn("BACK TO MENU", func() -> void: back_requested.emit())
	hdr.add_child(back_b)

	var body := HBoxContainer.new()
	body.size_flags_vertical = Control.SIZE_EXPAND_FILL
	body.add_theme_constant_override("separation", 14)
	root_v.add_child(body)

	# Left column: 6 hull classes + 6 drydock loadouts + comparative dV/TWR/IR bars
	var left_p := _mk_panel(Vector2(356, 0))
	body.add_child(left_p)
	var left_v := VBoxContainer.new()
	left_v.add_theme_constant_override("separation", 5)
	left_p.add_child(left_v)

	var h_lbl := Label.new()
	h_lbl.text = "SELECT HULL CLASS (6 ASYMMETRIC FRAMES)"
	h_lbl.add_theme_font_size_override("font_size", 11)
	h_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	left_v.add_child(h_lbl)
	for hid in HULL_SPECS.keys():
		var hkey := str(hid)
		var hs: Dictionary = _hull_spec(hkey)
		var b := _mk_btn("%s  —  %s" % [hs.get("short", hs["title"]), hs["role"]], func() -> void: select_hull(hkey))
		b.alignment = HORIZONTAL_ALIGNMENT_LEFT
		left_v.add_child(b)
		_hull_btns[hkey] = b

	left_v.add_child(HSeparator.new())

	var l_lbl := Label.new()
	l_lbl.text = "DRYDOCK MODULE & MOUNT PRESET (HOVER TO FOCUS)"
	l_lbl.add_theme_font_size_override("font_size", 11)
	l_lbl.add_theme_color_override("font_color", Color("ffb275"))
	left_v.add_child(l_lbl)
	var l_scroll := ScrollContainer.new()
	l_scroll.size_flags_vertical = Control.SIZE_EXPAND_FILL
	l_scroll.custom_minimum_size = Vector2(0, 150)
	l_scroll.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
	left_v.add_child(l_scroll)
	var l_list := VBoxContainer.new()
	l_list.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	l_list.add_theme_constant_override("separation", 4)
	l_scroll.add_child(l_list)
	for lid in LOADOUT_SPECS.keys():
		var lkey := str(lid)
		var ls: Dictionary = LOADOUT_SPECS[lkey]
		var fpart := str(ls.get("focus", "overview"))
		var lb := _mk_btn(str(ls["title"]), func() -> void: select_loadout(lkey))
		lb.alignment = HORIZONTAL_ALIGNMENT_LEFT
		lb.mouse_entered.connect(func() -> void: focus_hardpoint(fpart))
		l_list.add_child(lb)
		_loadout_btns[lkey] = lb

	left_v.add_child(HSeparator.new())
	_stat_bars = _StatBars.new()
	left_v.add_child(_stat_bars)

	# Right column: Hardpoint Focus Bar + Interactive 3D glTF Turntable + PDC cutaway + confirmation
	var right_v := VBoxContainer.new()
	right_v.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	right_v.add_theme_constant_override("separation", 8)
	body.add_child(right_v)

	var focus_bar := HBoxContainer.new()
	focus_bar.add_theme_constant_override("separation", 6)
	right_v.add_child(focus_bar)
	var flbl := Label.new()
	flbl.text = "HARDPOINT CAM:"
	flbl.add_theme_font_size_override("font_size", 10)
	flbl.add_theme_color_override("font_color", Color("8de4dd"))
	focus_bar.add_child(flbl)
	for fkey in ["overview", "rail", "pdc", "aux_tank", "jammer_pod"]:
		var fk := str(fkey)
		var fb := _mk_btn(str(HARDPOINT_PRESETS[fk]["label"]), func() -> void: focus_hardpoint(fk))
		focus_bar.add_child(fb)
		_focus_btns[fk] = fb

	_svc = SubViewportContainer.new()
	_svc.stretch = true
	_svc.size_flags_vertical = Control.SIZE_EXPAND_FILL
	_svc.custom_minimum_size = Vector2(460, 290)
	_svc.focus_mode = Control.FOCUS_NONE
	_svc.gui_input.connect(_on_turntable_input)
	right_v.add_child(_svc)

	var vp := SubViewport.new()
	vp.own_world_3d = true
	vp.render_target_update_mode = SubViewport.UPDATE_WHEN_VISIBLE
	vp.size = Vector2i(800, 450)
	_svc.add_child(vp)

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

	_cam = Camera3D.new()
	_cam.fov = 48.0
	vp.add_child(_cam)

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
	focus_hardpoint("overview")
	_apply_camera_orbit()


func _on_turntable_input(event: InputEvent) -> void:
	if event is InputEventMouseButton:
		var mb := event as InputEventMouseButton
		if mb.button_index == MOUSE_BUTTON_LEFT:
			_dragging = mb.pressed
			if _dragging:
				_auto_spin = false
		elif mb.button_index == MOUSE_BUTTON_WHEEL_UP and mb.pressed:
			zoom_delta(-0.55)
		elif mb.button_index == MOUSE_BUTTON_WHEEL_DOWN and mb.pressed:
			zoom_delta(0.55)
	elif event is InputEventMouseMotion and _dragging:
		var rel := (event as InputEventMouseMotion).relative
		drag_orbit(rel.x, rel.y)


func drag_orbit(dx: float, dy: float) -> void:
	_auto_spin = false
	_target_yaw -= dx * 0.0085
	_target_pitch = clampf(_target_pitch + dy * 0.0065, -0.75, 1.15)
	orbit_yaw = _target_yaw
	orbit_pitch = _target_pitch
	_apply_camera_orbit()


func zoom_delta(d_dist: float) -> void:
	_target_dist = clampf(_target_dist + d_dist, 3.2, 10.5)
	orbit_dist = _target_dist
	_apply_camera_orbit()


func focus_hardpoint(part: String) -> void:
	var key := part.to_lower()
	if not HARDPOINT_PRESETS.has(key):
		key = "overview"
	focused_hardpoint = key
	var pr: Dictionary = HARDPOINT_PRESETS[key]
	_target_yaw = float(pr["yaw"])
	_target_pitch = float(pr["pitch"])
	_target_dist = float(pr["dist"])
	_cam_target_goal = pr["target"]
	_auto_spin = (key == "overview")
	for fk in _focus_btns:
		(_focus_btns[fk] as Button).add_theme_color_override("font_color", Color("62f5a8") if fk == key else Color("c8d3e6"))
	if DisplayServer.get_name() == "headless":
		orbit_yaw = _target_yaw
		orbit_pitch = _target_pitch
		orbit_dist = _target_dist
		_cam_target = _cam_target_goal
		_apply_camera_orbit()


func _apply_camera_orbit() -> void:
	if _cam == null:
		return
	var cp := cos(orbit_pitch)
	var cam_pos := _cam_target + Vector3(sin(orbit_yaw) * cp, sin(orbit_pitch), cos(orbit_yaw) * cp) * orbit_dist
	_cam.look_at_from_position(cam_pos, _cam_target, Vector3.UP)


func _process(delta: float) -> void:
	if not is_visible_in_tree():
		return
	if _auto_spin and not _dragging:
		_target_yaw += delta * 0.28
	var k := clampf(delta * 7.5, 0.0, 1.0)
	orbit_yaw = lerpf(orbit_yaw, _target_yaw, k)
	orbit_pitch = lerpf(orbit_pitch, _target_pitch, k)
	orbit_dist = lerpf(orbit_dist, _target_dist, k)
	_cam_target = _cam_target.lerp(_cam_target_goal, k)
	_apply_camera_orbit()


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
	ExpanseTheme.apply_glass_panel(p, "border_focus", "DEFAULT", 10, 1)
	return p


func _is_loadout_compatible(hid: String, lid: String) -> bool:
	var spec: Dictionary = LOADOUT_SPECS.get(lid, {})
	var req := str(spec.get("req", ""))
	if req.is_empty():
		return true
	var req_min := maxi(1, int(spec.get("req_min", 1)))
	var hs: Dictionary = _hull_spec(hid)
	return int(hs.get(req, 0)) >= req_min


func select_hull(hid: String) -> void:
	if _hull_spec(hid).is_empty():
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
		var rmin := maxi(1, int(LOADOUT_SPECS[lid].get("req_min", 1)))
		var rname := str(LOADOUT_SPECS[lid]["req"]).to_upper()
		_compat_lbl.text = "INCOMPATIBLE: %s requires >=%d %s hardpoint(s) on %s." % [
			lid.to_upper(), rmin, rname, selected_hull.to_upper()
		]
		_compat_lbl.add_theme_color_override("font_color", Color("fd826b"))
		return
	selected_loadout = lid
	focus_hardpoint(str(LOADOUT_SPECS[lid].get("focus", "overview")))
	_refresh_labels()


func _refresh_labels() -> void:
	var hs: Dictionary = _hull_spec(selected_hull)
	var ls: Dictionary = LOADOUT_SPECS.get(selected_loadout, {})
	for hid in _hull_btns:
		(_hull_btns[hid] as Button).add_theme_color_override("font_color", Color("62f5a8") if hid == selected_hull else Color("d7e0ef"))
	for lid in _loadout_btns:
		var ok := _is_loadout_compatible(selected_hull, lid)
		var col := Color("ffb275") if lid == selected_loadout else (Color("c8d3e6") if ok else Color("68738a"))
		(_loadout_btns[lid] as Button).add_theme_color_override("font_color", col)
	if _arc_view != null:
		_arc_view.set_spec(selected_hull, hs, selected_loadout)
	if _stat_bars != null:
		_stat_bars.update_stats(hs, ls)
	if _spec_lbl != null:
		_spec_lbl.text = "%s [%s]\nDry Mass: %d kg  |  Main Fuel: %d kg\nMax Thrust: %.1f kN  |  PDC: %d  Rail: %d  Torp: %d  Winch: %d\nLoadout: %s" % [
			str(hs.get("title", selected_hull)), selected_loadout.to_upper(),
			int(hs.get("dry_kg", 0)) + int(ls.get("d_dry", 0)),
			int(hs.get("fuel_kg", 0)) + int(ls.get("d_fuel", 0)),
			float(hs.get("thrust_n", 0)) / 1000.0,
			int(hs.get("pdc", 0)), int(hs.get("rail", 0)), int(hs.get("torp", 0)), int(hs.get("winch", 0)),
			str(ls.get("note", "")),
		]
	if _compat_lbl != null:
		var sync_tag := "  ·  LIVE MANIFESTS (%d/6)" % manifest_sync_count if manifest_sync_count > 0 else ""
		_compat_lbl.text = "DRYDOCK FIT READY · ALL HARDPOINTS VERIFIED%s" % sync_tag
		_compat_lbl.add_theme_color_override("font_color", Color("62f5a8"))
