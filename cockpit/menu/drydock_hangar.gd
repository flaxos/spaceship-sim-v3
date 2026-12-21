extends Control
## Sprint 42 (ADR-046): Interactive Drydock 2.0 Outfitting Hangar.
## Smooth drag-to-orbit & scroll-zoom on high-poly PBR turntable, hardpoint focus camera zoom
## (OVERVIEW / RAIL / PDC / AUX TANK / JAMMER), live comparative dV / TWR / IR bars & PDC arc schematic.

signal selection_confirmed(hull_id: String, loadout_id: String)
signal back_requested
signal creator_requested
signal kitbash_requested

const AssetLoader = preload("res://asset_loader.gd")
const ScaleRegistry = preload("res://scale_registry.gd")
const HardpointGizmoView = preload("res://menu/hardpoint_gizmo_view.gd")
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
	"overview": {"yaw": -1.04, "pitch": 0.28, "dist_mult": 1.38, "target_frac": Vector3(0.0, -0.02, 0.0), "label": "OVERVIEW"},
	"rail": {"yaw": -0.56, "pitch": 0.22, "dist_mult": 0.56, "target_frac": Vector3(0.0, 0.08, -0.34), "label": "BOW RAIL"},
	"pdc": {"yaw": 0.72, "pitch": 0.44, "dist_mult": 0.62, "target_frac": Vector3(0.0, 0.22, 0.04), "label": "PDC TURRET"},
	"aux_tank": {"yaw": -1.62, "pitch": 0.16, "dist_mult": 0.74, "target_frac": Vector3(0.0, -0.04, 0.10), "label": "PROPELLANT"},
	"jammer_pod": {"yaw": 2.35, "pitch": 0.24, "dist_mult": 0.76, "target_frac": Vector3(0.0, 0.06, 0.36), "label": "DRIVE / EW"},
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
var orbit_yaw := -1.04
var orbit_pitch := 0.28
var orbit_dist := 63.5
var manifest_sync_count := 0
var scale_grid_spacing_m := 10.0
var eva_tech_height_m := 1.8

var _hull_specs: Dictionary = {}
var _loadout_specs: Dictionary = {}
var custom_hull_count := 0
var _hull_list_box: VBoxContainer
var _loadout_list_box: VBoxContainer
var _target_yaw := -1.04
var _target_pitch := 0.28
var _target_dist := 63.5
var _cam_target := Vector3.ZERO
var _cam_target_goal := Vector3.ZERO
var _dragging := false
var _auto_spin := true

var _turntable_pivot: Node3D
var _turntable_root: Node3D
var gizmo_view: Node3D
var _gizmo_toggle_btn: Button
var _plume_toggle_btn: Button
var _scale_grid_root: Node3D
var _scale_grid_mesh: ImmediateMesh
var _eva_tech_rig: Node3D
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
	ScaleRegistry.clear_cache()
	_hull_specs = {}
	_loadout_specs = LOADOUT_SPECS.duplicate(true)
	manifest_sync_count = 0
	custom_hull_count = 0
	var base_dir := ProjectSettings.globalize_path("res://").path_join("../flight_lab/hulls/manifests")
	for hid_v in HULL_SPECS.keys():
		var hid := str(hid_v)
		var spec: Dictionary = (HULL_SPECS[hid] as Dictionary).duplicate(true)
		spec["is_custom"] = false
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

	# Load user-authored Creation Suite custom hulls & custom loadouts from overlay directory
	var overlay_root := ScaleRegistry.resolve_content_dir()
	var custom_hulls_dir := overlay_root.path_join("hulls")
	var da := DirAccess.open(custom_hulls_dir)
	if da != null:
		da.list_dir_begin()
		var fname := da.get_next()
		var custom_files: Array[String] = []
		while not fname.is_empty():
			if not da.current_is_dir() and fname.ends_with(".json") and not fname.begins_with("."):
				custom_files.push_back(fname)
			fname = da.get_next()
		da.list_dir_end()
		custom_files.sort()
		for cf in custom_files:
			var cpath := custom_hulls_dir.path_join(cf)
			var txt := FileAccess.get_file_as_string(cpath)
			var parsed_c: Variant = JSON.parse_string(txt)
			if parsed_c is Dictionary:
				var cd: Dictionary = parsed_c
				var chid := str(cd.get("hull_id", cf.trim_suffix(".json"))).strip_edges().to_lower()
				if chid.is_empty() or HULL_SPECS.has(chid) or not (cd.get("geometry") is Dictionary):
					continue
				var chp: Dictionary = cd.get("hardpoints", {}) if cd.get("hardpoints") is Dictionary else {}
				var reac_mw := float(cd.get("reactor_max_mw", 15.0))
				var rad_m2 := float(cd.get("radiator_area_m2", 30.0))
				var role_str := str(cd.get("role_class", "escort")).capitalize()
				var title_str := str(cd.get("title", chid))
				_hull_specs[chid] = {
					"title": title_str,
					"short": "[CUSTOM] " + title_str.left(22),
					"role": role_str,
					"dry_kg": int(roundf(float(cd.get("dry_mass_kg", 1200.0)))),
					"fuel_kg": int(roundf(float(cd.get("main_fuel_cap_kg", 240.0)))),
					"thrust_n": int(roundf(float(cd.get("main_max_n", 30000.0)))),
					"main_ve": float(cd.get("main_ve", 32000.0)),
					"pdc": int(chp.get("pd_turrets", 0)),
					"rail": int(chp.get("railguns", 0)),
					"torp": int(chp.get("torpedo_tubes", 0)),
					"winch": int(chp.get("tether_winch", 0)),
					"ir_kw": roundf(18.0 + reac_mw * 2.2 + rad_m2 * 0.45),
					"visual_model": str(cd.get("visual_model", "corvette_escort")),
					"is_custom": true,
				}
				custom_hull_count += 1

	var custom_loadouts_dir := overlay_root.path_join("loadouts")
	var lda := DirAccess.open(custom_loadouts_dir)
	if lda != null:
		lda.list_dir_begin()
		var lfn := lda.get_next()
		while not lfn.is_empty():
			if not lda.current_is_dir() and lfn.ends_with(".json") and not lfn.begins_with("."):
				var ltxt := FileAccess.get_file_as_string(custom_loadouts_dir.path_join(lfn))
				var lp: Variant = JSON.parse_string(ltxt)
				if lp is Dictionary:
					var ld: Dictionary = lp
					var lid_c := str(ld.get("loadout_id", lfn.trim_suffix(".json"))).strip_edges().to_lower()
					if not lid_c.is_empty() and not LOADOUT_SPECS.has(lid_c):
						var req_map := {"railguns": "rail", "torpedo_tubes": "torp", "pd_turrets": "pdc", "tether_winch": "winch"}
						var r_raw := str(ld.get("requires_hardpoint", ""))
						_loadout_specs[lid_c] = {
							"title": "[CUSTOM] " + str(ld.get("title", lid_c)),
							"req": str(req_map.get(r_raw, "")),
							"req_min": int(ld.get("requires_min_count", 0)),
							"d_dry": int(roundf(float(ld.get("dry_mass_delta_kg", 0.0)))),
							"d_fuel": int(roundf(float(ld.get("main_fuel_cap_delta_kg", 0.0)))),
							"d_ir": 4.0,
							"focus": "overview",
							"note": "Custom Creation Suite drydock loadout.",
						}
			lfn = lda.get_next()
		lda.list_dir_end()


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

	var studio_b := _mk_btn("SHIPYARD STUDIO (/CREATOR)", func() -> void: creator_requested.emit())
	studio_b.add_theme_color_override("font_color", Color("7ce8ff"))
	hdr.add_child(studio_b)
	var kitbash_b := _mk_btn("KITBASH & FX (/CREATOR)", func() -> void: kitbash_requested.emit())
	kitbash_b.add_theme_color_override("font_color", Color("ffb275"))
	hdr.add_child(kitbash_b)
	var refresh_b := _mk_btn("REFRESH OVERLAY", func() -> void: reload_custom_overlay())
	hdr.add_child(refresh_b)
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
	h_lbl.text = "SELECT HULL CLASS (STOCK & CUSTOM OVERLAY)"
	h_lbl.add_theme_font_size_override("font_size", 11)
	h_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	left_v.add_child(h_lbl)
	var h_scroll := ScrollContainer.new()
	h_scroll.custom_minimum_size = Vector2(0, 178)
	h_scroll.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
	left_v.add_child(h_scroll)
	_hull_list_box = VBoxContainer.new()
	_hull_list_box.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_hull_list_box.add_theme_constant_override("separation", 4)
	h_scroll.add_child(_hull_list_box)

	left_v.add_child(HSeparator.new())

	var l_lbl := Label.new()
	l_lbl.text = "DRYDOCK MODULE & MOUNT PRESET (HOVER TO FOCUS)"
	l_lbl.add_theme_font_size_override("font_size", 11)
	l_lbl.add_theme_color_override("font_color", Color("ffb275"))
	left_v.add_child(l_lbl)
	var l_scroll := ScrollContainer.new()
	l_scroll.size_flags_vertical = Control.SIZE_EXPAND_FILL
	l_scroll.custom_minimum_size = Vector2(0, 140)
	l_scroll.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
	left_v.add_child(l_scroll)
	_loadout_list_box = VBoxContainer.new()
	_loadout_list_box.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_loadout_list_box.add_theme_constant_override("separation", 4)
	l_scroll.add_child(_loadout_list_box)
	_rebuild_selector_buttons()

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
	_gizmo_toggle_btn = _mk_btn("3D SOCKETS & CONES: ON", func() -> void: toggle_socket_gizmos())
	_gizmo_toggle_btn.add_theme_color_override("font_color", Color("62f5a8"))
	focus_bar.add_child(_gizmo_toggle_btn)
	_plume_toggle_btn = _mk_btn("PLUME FX: ON", func() -> void: toggle_plume_preview())
	_plume_toggle_btn.add_theme_color_override("font_color", Color("ffb275"))
	focus_bar.add_child(_plume_toggle_btn)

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
	_cam.fov = 46.0
	_cam.near = 0.4
	_cam.far = 2500.0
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
	gizmo_view = HardpointGizmoView.new()
	gizmo_view.name = "HardpointGizmoView"
	_turntable_root.add_child(gizmo_view)
	_build_scale_reference(_turntable_root)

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


func _build_scale_reference(parent: Node3D) -> void:
	# Sprint 82 (ADR-076): True 1:1 10 m Hangar Floor Scale Grid & 1.8 m EVA Technician Reference
	_scale_grid_root = Node3D.new()
	_scale_grid_root.name = "DrydockScaleGrid10m"
	parent.add_child(_scale_grid_root)

	_scale_grid_mesh = ImmediateMesh.new()
	var gmi := MeshInstance3D.new()
	gmi.name = "GridLines10m"
	gmi.mesh = _scale_grid_mesh
	var gmat := StandardMaterial3D.new()
	gmat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	gmat.vertex_color_use_as_albedo = true
	gmat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	gmi.material_override = gmat
	gmi.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	_scale_grid_root.add_child(gmi)

	# Sculpted 1.80 m tall EVA Technician standing on a lit drydock gantry deck pad
	_eva_tech_rig = Node3D.new()
	_eva_tech_rig.name = "EvaTechnician1_8m"
	_scale_grid_root.add_child(_eva_tech_rig)

	var suit_mat := StandardMaterial3D.new()
	suit_mat.albedo_color = Color("e8edf5")
	suit_mat.metallic = 0.25
	suit_mat.roughness = 0.45
	suit_mat.emission_enabled = true
	suit_mat.emission = Color("a8d8ff")
	suit_mat.emission_energy_multiplier = 0.45

	var trim_mat := StandardMaterial3D.new()
	trim_mat.albedo_color = Color("ffb275")
	trim_mat.metallic = 0.40
	trim_mat.roughness = 0.35
	trim_mat.emission_enabled = true
	trim_mat.emission = Color("ffb275")
	trim_mat.emission_energy_multiplier = 1.65

	var visor_mat := StandardMaterial3D.new()
	visor_mat.albedo_color = Color("ffd270")
	visor_mat.metallic = 0.92
	visor_mat.roughness = 0.12
	visor_mat.emission_enabled = true
	visor_mat.emission = Color("ffd885")
	visor_mat.emission_energy_multiplier = 1.4

	# Illuminated calibration deck pad + outer amber reference ring
	var pad_mesh := CylinderMesh.new()
	pad_mesh.top_radius = 1.65
	pad_mesh.bottom_radius = 1.85
	pad_mesh.height = 0.14
	var pad_mi := MeshInstance3D.new()
	pad_mi.mesh = pad_mesh
	pad_mi.position = Vector3(0.0, -0.07, 0.0)
	var pad_mat := StandardMaterial3D.new()
	pad_mat.albedo_color = Color("182436")
	pad_mat.metallic = 0.65
	pad_mat.roughness = 0.42
	pad_mi.material_override = pad_mat
	_eva_tech_rig.add_child(pad_mi)

	var ring_m := TorusMesh.new()
	ring_m.inner_radius = 1.52
	ring_m.outer_radius = 1.72
	ring_m.rings = 32
	ring_m.ring_segments = 8
	var ring_mi := MeshInstance3D.new()
	ring_mi.mesh = ring_m
	ring_mi.position = Vector3(0.0, 0.04, 0.0)
	ring_mi.material_override = trim_mat
	_eva_tech_rig.add_child(ring_mi)

	# Exact 1.80 m human EVA hard-suit silhouette (boots y=0.00 -> helmet crown y=1.80 m)
	for lx in [-0.14, 0.14]:
		var leg_m := CapsuleMesh.new()
		leg_m.radius = 0.095
		leg_m.height = 0.88
		var leg_mi := MeshInstance3D.new()
		leg_mi.mesh = leg_m
		leg_mi.position = Vector3(lx, 0.44, 0.0)
		leg_mi.material_override = suit_mat
		_eva_tech_rig.add_child(leg_mi)

	var torso_m := BoxMesh.new()
	torso_m.size = Vector3(0.46, 0.62, 0.28)
	var torso_mi := MeshInstance3D.new()
	torso_mi.mesh = torso_m
	torso_mi.position = Vector3(0.0, 1.17, 0.0)
	torso_mi.material_override = suit_mat
	_eva_tech_rig.add_child(torso_mi)

	var plss_m := BoxMesh.new()
	plss_m.size = Vector3(0.38, 0.56, 0.22)
	var plss_mi := MeshInstance3D.new()
	plss_mi.mesh = plss_m
	plss_mi.position = Vector3(0.0, 1.20, 0.22)
	plss_mi.material_override = trim_mat
	_eva_tech_rig.add_child(plss_mi)

	for ax in [-0.30, 0.30]:
		var arm_m := CapsuleMesh.new()
		arm_m.radius = 0.075
		arm_m.height = 0.62
		var arm_mi := MeshInstance3D.new()
		arm_mi.mesh = arm_m
		arm_mi.position = Vector3(ax, 1.15, 0.0)
		arm_mi.material_override = suit_mat
		_eva_tech_rig.add_child(arm_mi)

	var helm_m := SphereMesh.new()
	helm_m.radius = 0.165
	helm_m.height = 0.33
	var helm_mi := MeshInstance3D.new()
	helm_mi.mesh = helm_m
	helm_mi.position = Vector3(0.0, 1.635, -0.02)
	helm_mi.material_override = visor_mat
	_eva_tech_rig.add_child(helm_mi)

	# Tall vertical amber scale-post beside the EVA tech (5.0 m marker beacon for reading at 108 m Bastion zoom)
	var post_m := CylinderMesh.new()
	post_m.top_radius = 0.06
	post_m.bottom_radius = 0.06
	post_m.height = 1.80
	var post_mi := MeshInstance3D.new()
	post_mi.mesh = post_m
	post_mi.position = Vector3(0.85, 0.90, 0.0)
	post_mi.material_override = trim_mat
	_eva_tech_rig.add_child(post_mi)

	var eva_light := OmniLight3D.new()
	eva_light.position = Vector3(0.0, 2.6, -0.6)
	eva_light.light_color = Color("ffd494")
	eva_light.light_energy = 2.8
	eva_light.omni_range = 14.0
	_eva_tech_rig.add_child(eva_light)


func _update_scale_reference(hid: String, hull_aabb: AABB) -> void:
	if _scale_grid_root == null or _scale_grid_mesh == null:
		return
	var sspec := ScaleRegistry.hull_spec(hid)
	var h_len := float(sspec.get("length_m", 46.0))
	var h_beam := maxf(float(sspec.get("beam_m", 12.0)), hull_aabb.size.x)
	var floor_y := (hull_aabb.position.y - 1.5) if hull_aabb.size.y > 0.5 else (-float(sspec.get("height_m", 12.0)) * 0.5 - 1.5)
	_scale_grid_root.position = Vector3(0.0, floor_y, 0.0)

	# Redraw crisp 10 m hangar floor grid + ship-length ruler bracket
	_scale_grid_mesh.clear_surfaces()
	_scale_grid_mesh.surface_begin(Mesh.PRIMITIVE_LINES)
	var half_span := 100.0
	var minor_col := Color(0.24, 0.62, 0.76, 0.34)
	var major_col := Color(0.48, 0.92, 0.98, 0.68)
	var ruler_col := Color(1.0, 0.72, 0.42, 0.92)
	for i in range(-10, 11):
		var c := float(i) * scale_grid_spacing_m
		var col := major_col if (i == 0 or abs(i) == 5 or abs(i) == 10) else minor_col
		_scale_grid_mesh.surface_set_color(col)
		_scale_grid_mesh.surface_add_vertex(Vector3(c, 0.0, -half_span))
		_scale_grid_mesh.surface_add_vertex(Vector3(c, 0.0, half_span))
		_scale_grid_mesh.surface_set_color(col)
		_scale_grid_mesh.surface_add_vertex(Vector3(-half_span, 0.0, c))
		_scale_grid_mesh.surface_add_vertex(Vector3(half_span, 0.0, c))
	# Ship axial 1:1 length ruler bracket alongside foreground port hull edge
	var rx := -(h_beam * 0.5 + 2.4)
	var half_l := h_len * 0.5
	_scale_grid_mesh.surface_set_color(ruler_col)
	_scale_grid_mesh.surface_add_vertex(Vector3(rx, 0.08, -half_l))
	_scale_grid_mesh.surface_add_vertex(Vector3(rx, 0.08, half_l))
	for zend in [-half_l, half_l]:
		_scale_grid_mesh.surface_set_color(ruler_col)
		_scale_grid_mesh.surface_add_vertex(Vector3(rx - 2.2, 0.08, zend))
		_scale_grid_mesh.surface_add_vertex(Vector3(rx + 2.2, 0.08, zend))
	_scale_grid_mesh.surface_end()

	if _eva_tech_rig != null:
		_eva_tech_rig.position = Vector3(-(h_beam * 0.5 + 4.4), 0.0, -h_len * 0.22)


func _on_turntable_input(event: InputEvent) -> void:
	if event is InputEventMouseButton:
		var mb := event as InputEventMouseButton
		var step := maxf(2.5, float(ScaleRegistry.hull_spec(selected_hull).get("length_m", 46.0)) * 0.10)
		if mb.button_index == MOUSE_BUTTON_LEFT:
			_dragging = mb.pressed
			if _dragging:
				_auto_spin = false
		elif mb.button_index == MOUSE_BUTTON_WHEEL_UP and mb.pressed:
			zoom_delta(-step)
		elif mb.button_index == MOUSE_BUTTON_WHEEL_DOWN and mb.pressed:
			zoom_delta(step)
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
	var h_len := float(ScaleRegistry.hull_spec(selected_hull).get("length_m", 46.0))
	var min_d := maxf(8.0, h_len * 0.36)
	var max_d := maxf(48.0, h_len * 2.8)
	_target_dist = clampf(_target_dist + d_dist, min_d, max_d)
	orbit_dist = _target_dist
	_apply_camera_orbit()


func focus_hardpoint(part: String) -> void:
	var key := part.to_lower()
	if not HARDPOINT_PRESETS.has(key):
		key = "overview"
	focused_hardpoint = key
	var pr: Dictionary = HARDPOINT_PRESETS[key]
	var sspec := ScaleRegistry.hull_spec(selected_hull)
	var h_len := float(sspec.get("length_m", 46.0))
	var h_ht := float(sspec.get("height_m", 12.0))
	var tf: Vector3 = pr["target_frac"]
	_target_yaw = float(pr["yaw"])
	_target_pitch = float(pr["pitch"])
	_target_dist = maxf(10.0, h_len * float(pr["dist_mult"]))
	_cam_target_goal = Vector3(tf.x * h_len, tf.y * h_ht, tf.z * h_len)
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


func _rebuild_selector_buttons() -> void:
	_hull_btns.clear()
	if _hull_list_box != null:
		for ch in _hull_list_box.get_children():
			_hull_list_box.remove_child(ch)
			ch.free()
		for hid in _hull_specs.keys():
			var hkey := str(hid)
			var hs: Dictionary = _hull_spec(hkey)
			var b := _mk_btn("%s  —  %s" % [hs.get("short", hs["title"]), hs["role"]], func() -> void: select_hull(hkey))
			b.alignment = HORIZONTAL_ALIGNMENT_LEFT
			_hull_list_box.add_child(b)
			_hull_btns[hkey] = b
	_loadout_btns.clear()
	if _loadout_list_box != null:
		for ch in _loadout_list_box.get_children():
			_loadout_list_box.remove_child(ch)
			ch.free()
		var lsrc := _loadout_specs if not _loadout_specs.is_empty() else LOADOUT_SPECS
		for lid in lsrc.keys():
			var lkey := str(lid)
			var ls: Dictionary = lsrc[lkey]
			var fpart := str(ls.get("focus", "overview"))
			var lb := _mk_btn(str(ls["title"]), func() -> void: select_loadout(lkey))
			lb.alignment = HORIZONTAL_ALIGNMENT_LEFT
			lb.mouse_entered.connect(func() -> void: focus_hardpoint(fpart))
			_loadout_list_box.add_child(lb)
			_loadout_btns[lkey] = lb


func reload_custom_overlay() -> void:
	_load_hull_specs_from_manifests()
	_rebuild_selector_buttons()
	if not _hull_specs.has(selected_hull):
		selected_hull = "corvette_escort"
	select_hull(selected_hull)


func _is_loadout_compatible(hid: String, lid: String) -> bool:
	var lsrc := _loadout_specs if not _loadout_specs.is_empty() else LOADOUT_SPECS
	var spec: Dictionary = lsrc.get(lid, {})
	var req := str(spec.get("req", ""))
	if req.is_empty():
		return true
	var req_min := maxi(1, int(spec.get("req_min", 1)))
	var hs: Dictionary = _hull_spec(hid)
	return int(hs.get(req, 0)) >= req_min


func toggle_socket_gizmos() -> bool:
	if gizmo_view == null:
		return false
	var next_v := not bool(gizmo_view.gizmos_enabled)
	gizmo_view.set_gizmos_enabled(next_v)
	if _gizmo_toggle_btn != null:
		_gizmo_toggle_btn.text = "3D SOCKETS & CONES: %s" % ("ON" if next_v else "OFF")
		_gizmo_toggle_btn.add_theme_color_override("font_color", Color("62f5a8") if next_v else Color("8aa4c2"))
	return next_v


func toggle_plume_preview() -> bool:
	if gizmo_view == null:
		return false
	var next_v := not bool(gizmo_view.plume_preview_enabled)
	gizmo_view.set_plume_preview_enabled(next_v)
	if _plume_toggle_btn != null:
		_plume_toggle_btn.text = "PLUME FX: %s" % ("ON" if next_v else "OFF")
		_plume_toggle_btn.add_theme_color_override("font_color", Color("ffb275") if next_v else Color("8aa4c2"))
	return next_v


func select_hull(hid: String) -> void:
	if _hull_spec(hid).is_empty():
		return
	selected_hull = hid
	if not _is_loadout_compatible(selected_hull, selected_loadout):
		selected_loadout = "standard"
	var hull_aabb := AABB()
	var sspec := ScaleRegistry.hull_spec(hid)
	var kb: Dictionary = sspec.get("kitbash", {}) if sspec.get("kitbash") is Dictionary else {}
	if _turntable_pivot != null:
		for ch in _turntable_pivot.get_children():
			_turntable_pivot.remove_child(ch)
			ch.free()
		var vis_key := ScaleRegistry.visual_model_for_hull(hid)
		var custom_glb := str(kb.get("custom_glb_file", ""))
		var inst := AssetLoader.load_custom_or_stock_glb(vis_key, custom_glb, true, ScaleRegistry.resolve_content_dir())
		if inst != null:
			var target_len := float(sspec.get("length_m", 46.0))
			var fit := AssetLoader.fit_node_to_length_m(inst, target_len, "z")
			if kb.get("pbr_livery") is Dictionary and not (kb["pbr_livery"] as Dictionary).is_empty():
				AssetLoader.apply_pbr_livery(inst, kb["pbr_livery"] as Dictionary)
			hull_aabb = AssetLoader.measure_node_aabb(inst)
			hull_aabb.position *= fit
			hull_aabb.size *= fit
			_turntable_pivot.add_child(inst)
	if gizmo_view != null:
		gizmo_view.configure_for_hull(hid, sspec)
	_update_scale_reference(hid, hull_aabb)
	focus_hardpoint(focused_hardpoint)
	# Snap camera immediately on hull change so frame 1 is perfectly framed for every hull size
	orbit_dist = _target_dist
	_cam_target = _cam_target_goal
	_apply_camera_orbit()
	_refresh_labels()


func select_loadout(lid: String) -> void:
	var lsrc := _loadout_specs if not _loadout_specs.is_empty() else LOADOUT_SPECS
	if not lsrc.has(lid):
		return
	if not _is_loadout_compatible(selected_hull, lid):
		var rmin := maxi(1, int(lsrc[lid].get("req_min", 1)))
		var rname := str(lsrc[lid]["req"]).to_upper()
		_compat_lbl.text = "INCOMPATIBLE: %s requires >=%d %s hardpoint(s) on %s." % [
			lid.to_upper(), rmin, rname, selected_hull.to_upper()
		]
		_compat_lbl.add_theme_color_override("font_color", Color("fd826b"))
		return
	selected_loadout = lid
	focus_hardpoint(str(lsrc[lid].get("focus", "overview")))
	_refresh_labels()


func _refresh_labels() -> void:
	var hs: Dictionary = _hull_spec(selected_hull)
	var lsrc := _loadout_specs if not _loadout_specs.is_empty() else LOADOUT_SPECS
	var ls: Dictionary = lsrc.get(selected_loadout, {})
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
		var sspec := ScaleRegistry.hull_spec(selected_hull)
		var bcls_str := str(sspec.get("bridge_class", "MEDIUM_DECK")).replace("_", " ")
		_spec_lbl.text = "%s [%s]\n1:1 Scale: %.0fm L × %.0fm W × %.0fm H  |  Bridge: %s  (10m Grid · 1.8m EVA)\nDry Mass: %d kg  |  Main Fuel: %d kg  |  Thrust: %.1f kN  |  PDC:%d Rail:%d Torp:%d Winch:%d\nLoadout: %s" % [
			str(hs.get("title", selected_hull)), selected_loadout.to_upper(),
			float(sspec.get("length_m", 46.0)), float(sspec.get("beam_m", 12.0)), float(sspec.get("height_m", 12.0)),
			bcls_str,
			int(hs.get("dry_kg", 0)) + int(ls.get("d_dry", 0)),
			int(hs.get("fuel_kg", 0)) + int(ls.get("d_fuel", 0)),
			float(hs.get("thrust_n", 0)) / 1000.0,
			int(hs.get("pdc", 0)), int(hs.get("rail", 0)), int(hs.get("torp", 0)), int(hs.get("winch", 0)),
			str(ls.get("note", "")),
		]
	if _compat_lbl != null:
		var sync_tag := "  ·  LIVE MANIFESTS (%d/6)" % manifest_sync_count if manifest_sync_count > 0 else ""
		var cust_tag := "  ·  +%d CUSTOM OVERLAY" % custom_hull_count if custom_hull_count > 0 else ""
		_compat_lbl.text = "DRYDOCK FIT READY · ALL HARDPOINTS VERIFIED%s%s" % [sync_tag, cust_tag]
		_compat_lbl.add_theme_color_override("font_color", Color("62f5a8"))
