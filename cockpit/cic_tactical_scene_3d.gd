extends Control
## Sprint 85: Full-Screen 3D CIC Tactical Space Engine.
## Real-scale floating-origin 3D command viewport with EVE-style movable-pivot free camera,
## lit 1:1 PBR own-ship & confirmed close-range hulls, restrained deep-space lighting,
## observed/occluded sensor envelopes, anonymous distant thermal flares, frozen last-known
## ghosts, and non-overlapping screen-facing instrument callouts.

const Frame = preload("res://frame.gd")
const AssetLoader = preload("res://asset_loader.gd")
const ScaleRegistry = preload("res://scale_registry.gd")
const ExpanseTheme = preload("res://theme/expanse_theme.gd")
const ExpanseTokens = preload("res://theme/expanse_tokens.gd")
const ReadoutLabels = preload("res://readout_labels.gd")

const VIEW_MODES := ["ISO", "TOP", "SIDE"]
const FRAME_MODES := ["SHIP-REL", "TGT-REL", "INERTIAL"]
const GRID_STEPS_M := [100.0, 250.0, 500.0, 1000.0, 2500.0, 5000.0, 10000.0, 25000.0]
const MIN_ZOOM_M := 20.0
const MAX_CAM_DIST_M := 88_000.0
const MAX_ZOOM_M := MAX_CAM_DIST_M
const DEFAULT_CAM_DIST_M := 4_600.0

signal target_picked(target_id: String)
signal flare_picked(flare_id: String)
signal point_picked(sim_pos: Vector3)
signal coord_picked(sim_pos: Vector3, add_waypoint: bool)
signal quick_ping_requested(screen_pos: Vector2, pick_info: Dictionary)
signal focus_changed(info: Dictionary)
signal frame_changed(frame_name: String)
signal view_changed(view_name: String)
signal zoom_changed(range_m: float, is_auto: bool)
signal scale_bar_changed(meters: float, pixel_width: float)

var palette_mode := "DEFAULT"
var ui_font_scale := 1.0
var telemetry_stale := false
var disconnected := false

# Visual layer toggles (persisted across CIC open/close)
var show_plane := true
var show_stems := true
var show_vectors := true
var show_sensors := true
var show_cpa := true
var show_pins := true

# Reference frame & camera preset state (compatible API with TacticalHolotable3D tests)
var view_idx := 0
var frame_idx := 0
var auto_scale := false
var selected_target_id := ""
var selected_flare_id := ""
var selected_point_valid := false
var selected_point_sim := Vector3.ZERO
var _custom_cam := false
var _last_max_range := DEFAULT_CAM_DIST_M
var _overlay_select_active := false
var _overlay_select_pos3 := Vector3.ZERO
var _overlay_select_col := Color.WHITE
var pin_count := 0
var threat_count := 0
var pdc_ring_drawn := false

# Free movable-pivot camera (roll-free spherical orbit around _pivot_g in floating-origin meters)
var _cam_yaw := 0.62
var _cam_pitch := 0.56
var _cam_dist := DEFAULT_CAM_DIST_M
var _goal_yaw := 0.62
var _goal_pitch := 0.56
var _goal_dist := DEFAULT_CAM_DIST_M
var _pivot_g := Vector3.ZERO
var _goal_pivot_g := Vector3.ZERO
var _cam_initialized := false

# Focus state ("OWN" | "CONTACT" | "FLARE" | "POINT" | "LOST_HOLD")
var focus_kind := "OWN"
var focus_id := ""
var focus_label := "Own ship"
var focus_status_note := ""
var _focus_hold_sim := Vector3.ZERO
var _focus_hold_valid := false

# Input drag state
var _orbit_dragging := false
var _pan_dragging := false
var _press_pos := Vector2.ZERO
var _drag_dist := 0.0
var _pan_vertical := false
var _held_cam_keys: Dictionary = {}

# 3D Scene Nodes (pooled & reused — zero per-frame mesh/material leaks)
var _viewport_box: SubViewportContainer
var _viewport: SubViewport
var _cam: Camera3D
var _root3d: Node3D
var _stars_mm: MultiMeshInstance3D
var _grid_mesh: MeshInstance3D
var _grid_im: ImmediateMesh
var _grid_mat: StandardMaterial3D
var _grid_last_step_m := -1.0
var _grid_last_frame := ""
var _grid_last_palette := ""

var _own_ship_pivot: Node3D
var _ship_pivot: Node3D  # Compatibility alias for _own_ship_pivot
var _own_ship_glb: Node3D
var _own_ship_fallback: MeshInstance3D
var _own_hull_id := ""
var _own_min_dist_m := 72.0

var _lines_mesh: MeshInstance3D
var _lines_im: ImmediateMesh
var _lines_mat: StandardMaterial3D
var _fill_mesh: MeshInstance3D
var _fill_im: ImmediateMesh
var _fill_mat: StandardMaterial3D

var _contacts_3d_root: Node3D
var _contact_models: Dictionary = {}  # cid -> {"node": Node3D, "hull_id": String}
var _gravity_root: Node3D
var _gravity_nodes: Dictionary = {}   # gid -> MeshInstance3D

var _overlay: Control
var _mono: Font
var _display_font: Font

# Per-update caches
var _last_snapshot: Dictionary = {}
var _last_ship_pos_sim := Vector3.ZERO
var _last_ship_vel_sim := Vector3.ZERO
var _last_origin_sim := Vector3.ZERO
var _last_origin_g := Vector3.ZERO
var _inertial_anchor_sim := Vector3.ZERO
var _inertial_anchor_valid := false
var _wake_history_sim: Array[Vector3] = []
var _wake_last_tick := -999
var _last_epoch := ""

# Pick & overlay caches (screen-facing)
var _pickable_targets: Dictionary = {}     # tid -> Vector3 (3D world coords)
var _pickable_last_known: Dictionary = {}  # tid -> Vector3 (frozen last-known 3D coords)
var _pickable_flares: Array[Dictionary] = []  # [{"id": String, "a": Vector3, "b": Vector3, "dir": Vector3}]
var _overlay_labels: Array[Dictionary] = []
var _overlay_markers: Array[Dictionary] = []
var _overlay_offscreen: Array[Dictionary] = []
var _overlay_rim_chevrons: Array[Dictionary] = []
var _last_scale_bar_m := 1000.0
var _last_scale_bar_px := 100.0
var _pulse_time := 0.0
var _last_pulse_bucket := -1
var _last_interp_bucket := -1
var _last_plot_sig := ""
var _dirty_3d := true

# Sprint 86: Per-frame smooth kinematic interpolation, sticky label hysteresis & transient 3D combat FX
var _snap_elapsed_s := 0.0
var _smooth_own_pos_sim := Vector3.ZERO
var _smooth_own_valid := false
var _smooth_tracks: Dictionary = {}    # tid -> {"pos": Vector3, "vel": Vector3, "vis": Vector3}
var _smooth_threats: Dictionary = {}   # threat_id -> {"pos": Vector3, "vel": Vector3, "vis": Vector3}
var _smooth_probes: Dictionary = {}    # probe_id -> {"pos": Vector3, "vel": Vector3, "vis": Vector3}
var _label_slot_cache: Dictionary = {} # key -> int preferred slot index
var _label_pos_cache: Dictionary = {}  # key -> Vector2 smoothed screen pos
var _cic_fx: Array[Dictionary] = []    # [{"kind", "pos_sim", "label", "color", "age", "dur"}]
var projectile_render_count := 0
var cm_render_count := 0
var probe_render_count := 0


class _CicOverlay2D extends Control:
	var owner_view: Control

	func _draw() -> void:
		if owner_view != null and owner_view.has_method("_draw_2d_overlay"):
			owner_view._draw_2d_overlay(self)


func _ready() -> void:
	focus_mode = Control.FOCUS_CLICK
	mouse_filter = Control.MOUSE_FILTER_STOP
	_mono = ExpanseTheme.mono_font()
	_display_font = ExpanseTheme.display_bold()

	_viewport_box = SubViewportContainer.new()
	_viewport_box.stretch = true
	_viewport_box.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_viewport_box.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	add_child(_viewport_box)

	_viewport = SubViewport.new()
	_viewport.own_world_3d = true
	_viewport.transparent_bg = false
	_viewport.render_target_update_mode = SubViewport.UPDATE_WHEN_VISIBLE
	_viewport.size = Vector2i(1280, 720)
	if DisplayServer.get_name() != "headless":
		_viewport.msaa_3d = Viewport.MSAA_2X
	_viewport_box.add_child(_viewport)

	# Restrained deep-space naval environment + dual key/rim PBR illumination
	var env_node := WorldEnvironment.new()
	var env := Environment.new()
	env.background_mode = Environment.BG_COLOR
	env.background_color = Color(0.012, 0.020, 0.036, 1.0)
	env.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	env.ambient_light_color = Color(0.24, 0.34, 0.50, 1.0)
	env.ambient_light_energy = 0.58
	env.tonemap_mode = Environment.TONE_MAPPER_ACES
	env.tonemap_exposure = 1.04
	env.glow_enabled = true
	env.glow_blend_mode = Environment.GLOW_BLEND_MODE_SOFTLIGHT
	env.glow_hdr_threshold = 1.35
	env.glow_intensity = 0.24
	env.glow_bloom = 0.08
	env_node.environment = env
	_viewport.add_child(env_node)

	var key_light := DirectionalLight3D.new()
	key_light.light_color = Color("fff1db")
	key_light.light_energy = 2.05
	key_light.rotation_degrees = Vector3(-30.0, -42.0, 0.0)
	_viewport.add_child(key_light)

	var rim_light := DirectionalLight3D.new()
	rim_light.light_color = Color("6fa4e6")
	rim_light.light_energy = 0.68
	rim_light.rotation_degrees = Vector3(24.0, 138.0, 0.0)
	_viewport.add_child(rim_light)

	_cam = Camera3D.new()
	_cam.fov = 44.0
	_cam.near = 2.0
	_cam.far = 260_000.0
	_viewport.add_child(_cam)

	_root3d = Node3D.new()
	_viewport.add_child(_root3d)

	_build_starfield()

	_grid_im = ImmediateMesh.new()
	_grid_mat = StandardMaterial3D.new()
	_grid_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	_grid_mat.vertex_color_use_as_albedo = true
	_grid_mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	_grid_mesh = MeshInstance3D.new()
	_grid_mesh.mesh = _grid_im
	_grid_mesh.material_override = _grid_mat
	_root3d.add_child(_grid_mesh)

	_fill_im = ImmediateMesh.new()
	_fill_mat = StandardMaterial3D.new()
	_fill_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	_fill_mat.vertex_color_use_as_albedo = true
	_fill_mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	_fill_mat.cull_mode = BaseMaterial3D.CULL_DISABLED
	_fill_mat.depth_draw_mode = BaseMaterial3D.DEPTH_DRAW_DISABLED
	_fill_mesh = MeshInstance3D.new()
	_fill_mesh.mesh = _fill_im
	_fill_mesh.material_override = _fill_mat
	_root3d.add_child(_fill_mesh)

	_lines_im = ImmediateMesh.new()
	_lines_mat = StandardMaterial3D.new()
	_lines_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	_lines_mat.vertex_color_use_as_albedo = true
	_lines_mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	_lines_mesh = MeshInstance3D.new()
	_lines_mesh.mesh = _lines_im
	_lines_mesh.material_override = _lines_mat
	_root3d.add_child(_lines_mesh)

	_gravity_root = Node3D.new()
	_root3d.add_child(_gravity_root)

	_contacts_3d_root = Node3D.new()
	_root3d.add_child(_contacts_3d_root)

	_own_ship_pivot = Node3D.new()
	_ship_pivot = _own_ship_pivot
	_root3d.add_child(_own_ship_pivot)
	_build_own_ship_model("corvette_escort")

	_overlay = _CicOverlay2D.new()
	_overlay.owner_view = self
	_overlay.clip_contents = true
	_overlay.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_overlay.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	add_child(_overlay)

	_sync_camera_transform()
	_rebuild_adaptive_grid(true)
	set_process(true)


func _build_starfield() -> void:
	var count := 320
	var mm := MultiMesh.new()
	mm.transform_format = MultiMesh.TRANSFORM_3D
	mm.use_colors = true
	var qm := BoxMesh.new()
	qm.size = Vector3(1.0, 1.0, 1.0)
	mm.mesh = qm
	mm.instance_count = count
	var rng := RandomNumberGenerator.new()
	rng.seed = 850319
	for i in range(count):
		var u := rng.randf_range(-1.0, 1.0)
		var theta := rng.randf_range(0.0, TAU)
		var s := sqrt(maxf(0.0, 1.0 - u * u))
		var dir := Vector3(s * cos(theta), u, s * sin(theta))
		var dist := rng.randf_range(120_000.0, 175_000.0)
		var star_sz := rng.randf_range(130.0, 260.0)
		var xform := Transform3D(Basis.IDENTITY.scaled(Vector3.ONE * star_sz), dir * dist)
		mm.set_instance_transform(i, xform)
		var tint := rng.randf()
		var col := Color(0.56, 0.66, 0.84, rng.randf_range(0.18, 0.42)) if tint > 0.25 else Color(0.84, 0.76, 0.62, rng.randf_range(0.20, 0.38))
		mm.set_instance_color(i, col)
	var smat := StandardMaterial3D.new()
	smat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	smat.vertex_color_use_as_albedo = true
	smat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	smat.depth_draw_mode = BaseMaterial3D.DEPTH_DRAW_DISABLED
	_stars_mm = MultiMeshInstance3D.new()
	_stars_mm.multimesh = mm
	_stars_mm.material_override = smat
	_root3d.add_child(_stars_mm)


func _build_own_ship_model(hull_id: String) -> void:
	var hid := hull_id if not hull_id.is_empty() else "corvette_escort"
	if hid == _own_hull_id and (_own_ship_glb != null or _own_ship_fallback != null):
		return
	_own_hull_id = hid
	if _own_ship_glb != null:
		_own_ship_glb.queue_free()
		_own_ship_glb = null
	if _own_ship_fallback != null:
		_own_ship_fallback.queue_free()
		_own_ship_fallback = null

	var spec := ScaleRegistry.hull_spec(hid)
	var len_m := float(spec.get("length_m", 46.0))
	var bound_r := float(spec.get("bounding_radius_m", len_m * 0.54))
	_own_min_dist_m = maxf(bound_r * 2.35, 68.0)

	var glb_path := "res://assets/models/%s.glb" % hid
	var inst := AssetLoader.load_glb_instance(glb_path, true)
	if inst != null:
		AssetLoader.fit_node_to_length_m(inst, len_m)
		_own_ship_pivot.add_child(inst)
		_own_ship_glb = inst
	else:
		var fb := MeshInstance3D.new()
		var bm := BoxMesh.new()
		bm.size = Vector3(float(spec.get("beam_m", 12.0)), float(spec.get("height_m", 12.0)), len_m)
		fb.mesh = bm
		var mat := StandardMaterial3D.new()
		mat.albedo_color = Color("8ca8c8")
		mat.metallic = 0.65
		mat.roughness = 0.38
		fb.material_override = mat
		_own_ship_pivot.add_child(fb)
		_own_ship_fallback = fb


func set_palette_mode(mode: String) -> void:
	palette_mode = ExpanseTokens.normalize_mode(mode)
	_rebuild_adaptive_grid(true)
	_dirty_3d = true
	if not _last_snapshot.is_empty():
		update_plot(_last_snapshot, selected_target_id)


func set_ui_scale(scale_val: float) -> void:
	ui_font_scale = clampf(scale_val, 0.85, 1.45)
	if _overlay != null:
		_overlay.queue_redraw()


func reference_frame() -> String:
	return FRAME_MODES[frame_idx]


func set_reference_frame(frame_name: String) -> String:
	var upper := frame_name.to_upper()
	var idx := FRAME_MODES.find(upper)
	if idx >= 0:
		frame_idx = idx
		if upper == "INERTIAL":
			_inertial_anchor_sim = _last_ship_pos_sim
			_inertial_anchor_valid = true
		_rebuild_adaptive_grid(true)
		_dirty_3d = true
		if not _last_snapshot.is_empty():
			update_plot(_last_snapshot, selected_target_id)
		frame_changed.emit(FRAME_MODES[frame_idx])
	return FRAME_MODES[frame_idx]


func set_view_mode(mode: String, immediate: bool = false) -> String:
	var upper := mode.to_upper()
	if upper == "ORBIT":
		_custom_cam = true
		view_changed.emit("ORBIT")
		return "ORBIT"
	var idx := VIEW_MODES.find(upper)
	if idx >= 0:
		view_idx = idx
		_custom_cam = false
		if upper == "TOP":
			_goal_yaw = 0.0
			_goal_pitch = 1.42
		elif upper == "SIDE":
			_goal_yaw = 0.0
			_goal_pitch = 0.08
		else:
			_goal_yaw = 0.62
			_goal_pitch = 0.54
		if immediate:
			_cam_yaw = _goal_yaw
			_cam_pitch = _goal_pitch
			_sync_camera_transform()
		if _overlay != null:
			_overlay.queue_redraw()
		view_changed.emit(VIEW_MODES[view_idx])
	return VIEW_MODES[view_idx]


func set_layer(layer_name: String, enabled: bool) -> void:
	match layer_name:
		"plane":
			show_plane = enabled
			if _grid_mesh != null:
				_grid_mesh.visible = show_plane
		"stems":
			show_stems = enabled
		"vectors":
			show_vectors = enabled
		"cpa":
			show_cpa = enabled
		"sensors":
			show_sensors = enabled
		"pins":
			show_pins = enabled
	_dirty_3d = true
	if not _last_snapshot.is_empty():
		update_plot(_last_snapshot, selected_target_id)


func zoom_smooth(wheel_delta: float) -> float:
	_goal_dist = clampf(_goal_dist * exp(-wheel_delta * 0.16), maxf(MIN_ZOOM_M, _own_min_dist_m), MAX_CAM_DIST_M)
	_last_max_range = _goal_dist
	if not _last_snapshot.is_empty():
		_refresh_rim_chevrons()
	zoom_changed.emit(_goal_dist, false)
	return _goal_dist


func _refresh_rim_chevrons() -> void:
	_overlay_rim_chevrons.clear()
	if _last_snapshot.is_empty():
		return
	var tracks_v: Variant = _last_snapshot.get("tracks", {})
	if not (tracks_v is Dictionary):
		return
	var scale_edge := maxf(_goal_dist * 1.15, 1_500.0)
	for tid in (tracks_v as Dictionary):
		var tr: Variant = (tracks_v as Dictionary)[tid]
		if not (tr is Dictionary):
			continue
		if bool((tr as Dictionary).get("lost", false)) or bool((tr as Dictionary).get("occluded", false)) or bool((tr as Dictionary).get("bearing_only", false)):
			continue
		var pv: Variant = (tr as Dictionary).get("position_m")
		if not (pv is Array and (pv as Array).size() == 3):
			continue
		var t_sim := Vector3(float(pv[0]), float(pv[1]), float(pv[2]))
		var rp := Frame.to_godot(t_sim) - _last_origin_g
		if rp.distance_to(_goal_pivot_g) > scale_edge:
			_overlay_rim_chevrons.push_back({"id": str(tid), "pos3": rp, "dist_m": rp.distance_to(_goal_pivot_g)})


func set_auto_zoom() -> void:
	recenter_own_ship(false)


func recenter_own_ship(immediate: bool = false) -> void:
	focus_kind = "OWN"
	focus_id = ""
	focus_label = "Own ship"
	focus_status_note = ""
	_focus_hold_valid = false
	var ship_local := (Frame.to_godot(_last_ship_pos_sim) - _last_origin_g)
	_goal_pivot_g = ship_local
	_goal_dist = _recommended_overview_dist(_last_snapshot)
	_last_max_range = _goal_dist
	if immediate:
		_pivot_g = _goal_pivot_g
		_cam_dist = _goal_dist
		_sync_camera_transform()
	_emit_focus_state()
	zoom_changed.emit(_goal_dist, false)


func focus_contact(tid: String, immediate: bool = false) -> bool:
	if tid.is_empty() or _last_snapshot.is_empty():
		return false
	var tracks: Dictionary = _last_snapshot.get("tracks", {})
	if tracks.has(tid):
		var tr: Dictionary = tracks[tid]
		var disp := ReadoutLabels.contact_name(tid)
		if bool(tr.get("bearing_only", false)):
			# Bearing-only: slew camera toward bearing ray without inventing a false range!
			var bu: Variant = tr.get("bearing_unit")
			if bu is Array and (bu as Array).size() == 3:
				var d_g := Frame.to_godot(Vector3(float(bu[0]), float(bu[1]), float(bu[2]))).normalized()
				_focus_along_direction(d_g, "Bearing return · %s" % disp, "Bearing only — range unknown; looking along return bearing", tid, "LOST_HOLD", immediate)
				return true
			return false
		if bool(tr.get("lost", false)):
			if bool(tr.get("has_last_known", false)) and tr.get("last_known_pos_m") is Array and (tr.last_known_pos_m as Array).size() == 3:
				var lka: Array = tr.last_known_pos_m
				var lk_sim := Vector3(float(lka[0]), float(lka[1]), float(lka[2]))
				_focus_hold_sim = lk_sim
				_focus_hold_valid = true
				focus_kind = "LOST_HOLD"
				focus_id = tid
				focus_label = disp
				focus_status_note = _lost_explanation(tr)
				_goal_pivot_g = Frame.to_godot(lk_sim) - _last_origin_g
				_goal_dist = clampf(_goal_dist, 420.0, 9_500.0)
				if immediate:
					_pivot_g = _goal_pivot_g
					_cam_dist = _goal_dist
					_sync_camera_transform()
				_emit_focus_state()
				return true
			return false
		if tr.get("position_m") is Array and (tr.position_m as Array).size() == 3:
			var pa: Array = tr.position_m
			var p_sim := Vector3(float(pa[0]), float(pa[1]), float(pa[2]))
			_focus_hold_sim = p_sim
			_focus_hold_valid = true
			focus_kind = "CONTACT"
			focus_id = tid
			focus_label = disp
			focus_status_note = ""
			_goal_pivot_g = Frame.to_godot(p_sim) - _last_origin_g
			_goal_dist = clampf(minf(_goal_dist, 2_400.0), maxf(_own_min_dist_m, 260.0), 12_000.0)
			if immediate:
				_pivot_g = _goal_pivot_g
				_cam_dist = _goal_dist
				_sync_camera_transform()
			_emit_focus_state()
			return true
	# Fallback: primary beacon
	if tid == str(_last_snapshot.get("beacon_id", "")) and _last_snapshot.get("beacon_position_m") is Array:
		var bp: Array = _last_snapshot.beacon_position_m
		var b_sim := Vector3(float(bp[0]), float(bp[1]), float(bp[2]))
		_focus_hold_sim = b_sim
		_focus_hold_valid = true
		focus_kind = "CONTACT"
		focus_id = tid
		focus_label = ReadoutLabels.contact_name(tid)
		focus_status_note = ""
		_goal_pivot_g = Frame.to_godot(b_sim) - _last_origin_g
		_goal_dist = clampf(minf(_goal_dist, 2_400.0), 260.0, 12_000.0)
		if immediate:
			_pivot_g = _goal_pivot_g
			_cam_dist = _goal_dist
			_sync_camera_transform()
		_emit_focus_state()
		return true
	return false


func focus_flare(fid: String, immediate: bool = false) -> bool:
	var flares: Variant = _last_snapshot.get("thermal_flares", [])
	if not (flares is Array):
		return false
	for fl in (flares as Array):
		if fl is Dictionary and str(fl.get("id", "")) == fid and fl.get("bearing_unit") is Array and (fl.bearing_unit as Array).size() == 3:
			var bu: Array = fl.bearing_unit
			var d_g := Frame.to_godot(Vector3(float(bu[0]), float(bu[1]), float(bu[2]))).normalized()
			var brg := int(round(fposmod(rad_to_deg(atan2(-float(bu[1]), float(bu[0]))), 360.0))) % 360
			_focus_along_direction(d_g, "Thermal flare %03d°" % brg, "Unidentified burn beyond tracking range — distance & ID unknown", fid, "FLARE", immediate)
			return true
	return false


func focus_point(sim_pos: Vector3, immediate: bool = false) -> void:
	selected_point_valid = true
	selected_point_sim = sim_pos
	selected_flare_id = ""
	_focus_hold_sim = sim_pos
	_focus_hold_valid = true
	focus_kind = "POINT"
	focus_id = ""
	var rel := sim_pos - _last_ship_pos_sim
	focus_label = "Point (%s)" % _fmt_dist(rel.length())
	focus_status_note = "Free-space focus · no contact selected"
	_goal_pivot_g = Frame.to_godot(sim_pos) - _last_origin_g
	if immediate:
		_pivot_g = _goal_pivot_g
		_sync_camera_transform()
	_emit_focus_state()


func _focus_along_direction(dir_g: Vector3, label: String, note: String, fid: String, kind: String, immediate: bool) -> void:
	focus_kind = kind
	focus_id = fid
	focus_label = label
	focus_status_note = note
	var ship_local := Frame.to_godot(_last_ship_pos_sim) - _last_origin_g
	var cov_rng := _effective_sensor_range_m(_last_snapshot)
	_goal_pivot_g = ship_local + dir_g * minf(cov_rng * 0.55, 3_500.0)
	_goal_yaw = atan2(-dir_g.x, -dir_g.z)
	_goal_pitch = clampf(0.42, -1.35, 1.35)
	_goal_dist = clampf(maxf(_goal_dist, cov_rng * 1.45), 3_500.0, 26_000.0)
	_custom_cam = true
	if immediate:
		_pivot_g = _goal_pivot_g
		_cam_yaw = _goal_yaw
		_cam_pitch = _goal_pitch
		_cam_dist = _goal_dist
		_sync_camera_transform()
	_emit_focus_state()


func focus_selected(immediate: bool = false) -> void:
	if not selected_flare_id.is_empty() and focus_flare(selected_flare_id, immediate):
		return
	if not selected_target_id.is_empty() and focus_contact(selected_target_id, immediate):
		return
	if selected_point_valid:
		focus_point(selected_point_sim, immediate)
		return
	recenter_own_ship(immediate)


func _emit_focus_state() -> void:
	focus_changed.emit({
		"kind": focus_kind,
		"id": focus_id,
		"label": focus_label,
		"note": focus_status_note,
		"pivot_dist_m": (_goal_pivot_g - (Frame.to_godot(_last_ship_pos_sim) - _last_origin_g)).length(),
	})


func clear_held_keys() -> void:
	_held_cam_keys.clear()
	_orbit_dragging = false
	_pan_dragging = false


func handle_camera_key(key_code: int, pressed: bool, shift: bool = false) -> bool:
	## Pure camera navigation keys — NEVER sends ship commands or alters seats.
	if key_code in [KEY_W, KEY_A, KEY_S, KEY_D, KEY_Q, KEY_E, KEY_UP, KEY_DOWN, KEY_LEFT, KEY_RIGHT, KEY_PAGEUP, KEY_PAGEDOWN]:
		if pressed:
			_held_cam_keys[key_code] = shift
		else:
			_held_cam_keys.erase(key_code)
		return true
	if not pressed:
		return false
	match key_code:
		KEY_EQUAL, KEY_KP_ADD:
			zoom_smooth(1.5)
			return true
		KEY_MINUS, KEY_KP_SUBTRACT:
			zoom_smooth(-1.5)
			return true
		KEY_R, KEY_HOME:
			recenter_own_ship(false)
			return true
		KEY_F:
			focus_selected(false)
			return true
		KEY_1:
			set_view_mode("ISO", false)
			return true
		KEY_2:
			set_view_mode("TOP", false)
			return true
		KEY_3:
			set_view_mode("SIDE", false)
			return true
		KEY_P:
			var mpos := get_local_mouse_position()
			var rpick: Dictionary = {}
			if Rect2(Vector2.ZERO, size).has_point(mpos) and mpos.length() > 1.0:
				rpick = pick_at(mpos, false)
			elif _overlay_select_active and _cam != null and _viewport != null and not _cam.is_position_behind(_overlay_select_pos3):
				var vp_sz := Vector2(_viewport.size)
				var sp2 := _cam.unproject_position(_overlay_select_pos3)
				mpos = Vector2(sp2.x * size.x / maxf(1.0, vp_sz.x), sp2.y * size.y / maxf(1.0, vp_sz.y))
				rpick = {"kind": "target", "target_id": selected_target_id}
			else:
				mpos = size * 0.5
				rpick = pick_at(mpos, false)
			quick_ping_requested.emit(mpos, rpick)
			return true
	return false


func _process(delta: float) -> void:
	if _cam == null or not is_visible_in_tree():
		return
	_pulse_time += delta

	# Continuous smooth keyboard pan/orbit while keys held
	if not _held_cam_keys.is_empty():
		var pan_spd := maxf(180.0, _cam_dist * 0.72) * delta
		var orb_spd := 1.45 * delta
		var fwd_h := Vector3(-sin(_cam_yaw), 0.0, -cos(_cam_yaw))
		var right_h := Vector3(cos(_cam_yaw), 0.0, -sin(_cam_yaw))
		var moved_pivot := false
		if _held_cam_keys.has(KEY_W) or _held_cam_keys.has(KEY_UP):
			var sh := bool(_held_cam_keys.get(KEY_W, false)) or bool(_held_cam_keys.get(KEY_UP, false))
			_goal_pivot_g += (Vector3.UP if sh else fwd_h) * pan_spd
			moved_pivot = true
		if _held_cam_keys.has(KEY_S) or _held_cam_keys.has(KEY_DOWN):
			var sh := bool(_held_cam_keys.get(KEY_S, false)) or bool(_held_cam_keys.get(KEY_DOWN, false))
			_goal_pivot_g -= (Vector3.UP if sh else fwd_h) * pan_spd
			moved_pivot = true
		if _held_cam_keys.has(KEY_D) or _held_cam_keys.has(KEY_RIGHT):
			_goal_pivot_g += right_h * pan_spd
			moved_pivot = true
		if _held_cam_keys.has(KEY_A) or _held_cam_keys.has(KEY_LEFT):
			_goal_pivot_g -= right_h * pan_spd
			moved_pivot = true
		if _held_cam_keys.has(KEY_PAGEUP):
			_goal_pivot_g += Vector3.UP * pan_spd
			moved_pivot = true
		if _held_cam_keys.has(KEY_PAGEDOWN):
			_goal_pivot_g -= Vector3.UP * pan_spd
			moved_pivot = true
		if _held_cam_keys.has(KEY_Q):
			_goal_yaw += orb_spd
			_custom_cam = true
		if _held_cam_keys.has(KEY_E):
			_goal_yaw -= orb_spd
			_custom_cam = true
		if moved_pivot:
			_detach_focus_to_free_pan()

	# Enforce own-ship anti-clip distance when pivot is close to own ship
	var own_sim_now := _smooth_own_pos_sim if _smooth_own_valid else _last_ship_pos_sim
	var ship_local := Frame.to_godot(own_sim_now) - _last_origin_g
	var min_d := _own_min_dist_m if _goal_pivot_g.distance_to(ship_local) < _own_min_dist_m * 1.4 else 35.0
	_goal_dist = clampf(_goal_dist, min_d, MAX_CAM_DIST_M)

	var k := clampf(delta * 11.0, 0.0, 1.0)
	var prev_dist := _cam_dist
	var cam_moved := false
	if absf(_cam_yaw - _goal_yaw) > 0.0005 or absf(_cam_pitch - _goal_pitch) > 0.0005 or absf(_cam_dist - _goal_dist) > 0.25 or _pivot_g.distance_to(_goal_pivot_g) > 0.25:
		_cam_yaw = lerpf(_cam_yaw, _goal_yaw, k)
		_cam_pitch = lerpf(_cam_pitch, _goal_pitch, k)
		# Exponential log-space distance smoothing prevents zoom speed jumps across scales
		_cam_dist = exp(lerpf(log(maxf(1.0, _cam_dist)), log(maxf(1.0, _goal_dist)), k))
		_pivot_g = _pivot_g.lerp(_goal_pivot_g, k)
		_sync_camera_transform()
		cam_moved = true

	var step_m := _pick_grid_step(_cam_dist)
	if absf(step_m - _grid_last_step_m) > 0.5:
		_rebuild_adaptive_grid(false)
		cam_moved = true

	# Sprint 86: Smooth kinematic interpolation for live contacts, own ship, threats & transient 3D combat FX
	var fx_alive := false
	if not _cic_fx.is_empty():
		var kept_fx: Array[Dictionary] = []
		for fx in _cic_fx:
			fx["age"] = float(fx.get("age", 0.0)) + delta
			if float(fx["age"]) < float(fx.get("dur", 1.8)):
				kept_fx.push_back(fx)
		_cic_fx = kept_fx
		fx_alive = true

	var smooth_moved := false
	if not _last_snapshot.is_empty() and not telemetry_stale and not disconnected:
		_snap_elapsed_s = minf(_snap_elapsed_s + delta, 0.14)
		var alpha := 1.0 - exp(-delta * 14.0)
		if _smooth_own_valid:
			var goal_own := _last_ship_pos_sim + _last_ship_vel_sim * _snap_elapsed_s
			var next_own := _smooth_own_pos_sim.lerp(goal_own, alpha)
			if next_own.distance_to(_smooth_own_pos_sim) > 0.08:
				_smooth_own_pos_sim = next_own
				smooth_moved = true
		for tid in _smooth_tracks:
			var rec: Dictionary = _smooth_tracks[tid]
			var goal_p: Vector3 = (rec["pos"] as Vector3) + (rec["vel"] as Vector3) * _snap_elapsed_s
			var cur_vis: Vector3 = rec["vis"]
			var next_vis := cur_vis.lerp(goal_p, alpha)
			if next_vis.distance_to(cur_vis) > 0.12:
				rec["vis"] = next_vis
				smooth_moved = true
		for th_id in _smooth_threats:
			var trec: Dictionary = _smooth_threats[th_id]
			var goal_tp: Vector3 = (trec["pos"] as Vector3) + (trec["vel"] as Vector3) * _snap_elapsed_s
			var cur_tv: Vector3 = trec["vis"]
			var next_tv := cur_tv.lerp(goal_tp, alpha)
			if next_tv.distance_to(cur_tv) > 0.12:
				trec["vis"] = next_tv
				smooth_moved = true
		for prb_id in _smooth_probes:
			var prec: Dictionary = _smooth_probes[prb_id]
			var goal_pp: Vector3 = (prec["pos"] as Vector3) + (prec["vel"] as Vector3) * _snap_elapsed_s
			var cur_pv: Vector3 = prec["vis"]
			var next_pv := cur_pv.lerp(goal_pp, alpha)
			if next_pv.distance_to(cur_pv) > 0.12:
				prec["vis"] = next_pv
				smooth_moved = true

	var interp_bucket := int(_pulse_time * 60.0)
	if (smooth_moved or fx_alive) and interp_bucket != _last_interp_bucket and not _last_snapshot.is_empty():
		_last_interp_bucket = interp_bucket
		_refresh_floating_origin(_last_snapshot)
		_update_focus_tracking(_last_snapshot)
		_dirty_3d = true

	if _dirty_3d and not _last_snapshot.is_empty():
		_rebuild_dynamic_scene(_last_snapshot)
		_dirty_3d = false
		cam_moved = true

	var pulse_bucket := int(_pulse_time * 16.0)
	var flare_tick := (not _pickable_flares.is_empty()) and (pulse_bucket != _last_pulse_bucket)
	if flare_tick:
		_last_pulse_bucket = pulse_bucket
	if cam_moved or absf(_cam_dist - prev_dist) > 1.0 or flare_tick or fx_alive:
		_update_scale_bar()
		if _overlay != null:
			_overlay.queue_redraw()


func _detach_focus_to_free_pan() -> void:
	if focus_kind != "POINT":
		focus_kind = "POINT"
		focus_id = ""
		var p_sim := Frame.to_sim(_last_origin_g + _goal_pivot_g)
		_focus_hold_sim = p_sim
		_focus_hold_valid = true
		var rel := p_sim - _last_ship_pos_sim
		focus_label = "Free space (%s)" % _fmt_dist(rel.length())
		focus_status_note = "Panned camera · press R to recenter on own ship"
		_emit_focus_state()


func _sync_camera_transform() -> void:
	if _cam == null:
		return
	var cp := cos(_cam_pitch)
	var offset := Vector3(sin(_cam_yaw) * cp, sin(_cam_pitch), cos(_cam_yaw) * cp) * _cam_dist
	var eye := _pivot_g + offset
	# Roll-free up vector (clamped pitch <= 81.5 deg guarantees zero gimbal flip)
	_cam.near = clampf(_cam_dist * 0.005, 1.8, 350.0)
	_cam.far = maxf(260_000.0, _cam_dist * 14.0)
	_cam.look_at_from_position(eye, _pivot_g, Vector3.UP)
	_last_max_range = _cam_dist
	if _stars_mm != null:
		_stars_mm.position = eye


func orbit_by(d_yaw: float, d_pitch: float) -> void:
	_custom_cam = true
	_goal_yaw += d_yaw
	_goal_pitch = clampf(_goal_pitch + d_pitch, -1.42, 1.42)
	_cam_yaw = _goal_yaw
	_cam_pitch = _goal_pitch
	_sync_camera_transform()
	if _overlay != null:
		_overlay.queue_redraw()
	view_changed.emit("ORBIT")


func pan_by(dx_px: float, dy_px: float) -> void:
	var pan_scale := _cam_dist * 0.00145
	var right_h := Vector3(cos(_cam_yaw), 0.0, -sin(_cam_yaw))
	var fwd_h := Vector3(-sin(_cam_yaw), 0.0, -cos(_cam_yaw))
	_goal_pivot_g -= right_h * (dx_px * pan_scale)
	_goal_pivot_g += fwd_h * (dy_px * pan_scale)
	_pivot_g = _goal_pivot_g
	_detach_focus_to_free_pan()
	_sync_camera_transform()
	if _overlay != null:
		_overlay.queue_redraw()


func pan_vertical_by(dy_px: float) -> void:
	var pan_scale := _cam_dist * 0.00145
	_goal_pivot_g += Vector3.UP * (dy_px * pan_scale)
	_pivot_g = _goal_pivot_g
	_detach_focus_to_free_pan()
	_sync_camera_transform()
	if _overlay != null:
		_overlay.queue_redraw()


func _gui_input(event: InputEvent) -> void:
	if event is InputEventMouseButton:
		var mb := event as InputEventMouseButton
		if mb.button_index == MOUSE_BUTTON_WHEEL_UP and mb.pressed:
			zoom_smooth(1.0)
			accept_event()
		elif mb.button_index == MOUSE_BUTTON_WHEEL_DOWN and mb.pressed:
			zoom_smooth(-1.0)
			accept_event()
		elif mb.button_index == MOUSE_BUTTON_LEFT:
			if mb.double_click and mb.pressed:
				_orbit_dragging = false
				var res := pick_at(mb.position, false)
				var rkind := str(res.get("kind", ""))
				if rkind == "target":
					focus_contact(str(res["target_id"]), false)
				elif rkind == "flare":
					focus_flare(str(res["flare_id"]), false)
				elif rkind == "point" and res.get("position_m") is Vector3:
					focus_point(res["position_m"] as Vector3, false)
				accept_event()
			elif mb.pressed:
				grab_focus()
				_orbit_dragging = true
				_press_pos = mb.position
				_drag_dist = 0.0
				accept_event()
			else:
				var was_click := _orbit_dragging and _drag_dist < 6.0
				_orbit_dragging = false
				if was_click:
					pick_at(mb.position, false)
				accept_event()
		elif mb.button_index in [MOUSE_BUTTON_RIGHT, MOUSE_BUTTON_MIDDLE]:
			if mb.pressed:
				grab_focus()
				_pan_dragging = true
				_pan_vertical = mb.shift_pressed
				_press_pos = mb.position
				_drag_dist = 0.0
			else:
				var was_rtap := _pan_dragging and mb.button_index == MOUSE_BUTTON_RIGHT and _drag_dist < 5.0
				_pan_dragging = false
				if was_rtap:
					var rpick := pick_at(mb.position, false)
					quick_ping_requested.emit(mb.position, rpick)
			accept_event()
	elif event is InputEventMouseMotion:
		var mm := event as InputEventMouseMotion
		if _orbit_dragging or (mm.button_mask & MOUSE_BUTTON_MASK_LEFT) != 0:
			_drag_dist += mm.relative.length()
			if _drag_dist >= 4.0:
				_custom_cam = true
				_goal_yaw -= mm.relative.x * 0.0085
				_goal_pitch = clampf(_goal_pitch + mm.relative.y * 0.0085, -1.42, 1.42)
				_cam_yaw = _goal_yaw
				_cam_pitch = _goal_pitch
				_sync_camera_transform()
				if _overlay != null:
					_overlay.queue_redraw()
				view_changed.emit("ORBIT")
			accept_event()
		elif _pan_dragging or (mm.button_mask & (MOUSE_BUTTON_MASK_RIGHT | MOUSE_BUTTON_MASK_MIDDLE)) != 0:
			_drag_dist += mm.relative.length()
			if _drag_dist >= 3.0:
				var pan_scale := _cam_dist * 0.00145
				var right_h := Vector3(cos(_cam_yaw), 0.0, -sin(_cam_yaw))
				var fwd_h := Vector3(-sin(_cam_yaw), 0.0, -cos(_cam_yaw))
				if _pan_vertical or mm.shift_pressed:
					_goal_pivot_g += Vector3.UP * (mm.relative.y * pan_scale)
				else:
					_goal_pivot_g -= right_h * (mm.relative.x * pan_scale)
					_goal_pivot_g += fwd_h * (mm.relative.y * pan_scale)
				_pivot_g = _goal_pivot_g
				_detach_focus_to_free_pan()
				_sync_camera_transform()
				if _overlay != null:
					_overlay.queue_redraw()
			accept_event()


func pick_at(local_pos: Vector2, _emit_course: bool = false) -> Dictionary:
	## Pure inspection picking — NEVER issues ship commands!
	if _cam == null or _viewport == null:
		return {}
	var vp_sz := Vector2(_viewport.size)
	var vp_pos := local_pos
	if size.x > 1.0 and size.y > 1.0:
		vp_pos = Vector2(local_pos.x * vp_sz.x / size.x, local_pos.y * vp_sz.y / size.y)

	# 1. Eligible tracked contacts + frozen last-known markers
	var best_id := ""
	var best_dist := 26.0
	for dict_src in [_pickable_targets, _pickable_last_known]:
		for tid in dict_src:
			var p3: Vector3 = dict_src[tid]
			if _cam.is_position_behind(p3):
				continue
			var proj := _cam.unproject_position(p3)
			var d := proj.distance_to(vp_pos)
			if d < best_dist:
				best_dist = d
				best_id = str(tid)
	if not best_id.is_empty():
		selected_target_id = best_id
		selected_flare_id = ""
		selected_point_valid = false
		target_picked.emit(best_id)
		_dirty_3d = true
		return {"kind": "target", "target_id": best_id}

	# 2. Anonymous distant thermal flare wedges (nearest segment projection)
	var best_fid := ""
	var best_fdist := 22.0
	for fl in _pickable_flares:
		var a3: Vector3 = fl["a"]
		var b3: Vector3 = fl["b"]
		if _cam.is_position_behind(a3) and _cam.is_position_behind(b3):
			continue
		var pa := _cam.unproject_position(a3)
		var pb := _cam.unproject_position(b3)
		var seg := pb - pa
		var l2 := seg.length_squared()
		var t := clampf((vp_pos - pa).dot(seg) / maxf(1.0, l2), 0.0, 1.0)
		var d := vp_pos.distance_to(pa + seg * t)
		if d < best_fdist:
			best_fdist = d
			best_fid = str(fl["id"])
	if not best_fid.is_empty():
		selected_flare_id = best_fid
		selected_point_valid = false
		flare_picked.emit(best_fid)
		_dirty_3d = true
		return {"kind": "flare", "flare_id": best_fid}

	# 3. Empty reference plane coordinate (for camera focus / spatial measurement — NO ship command!)
	var ro := _cam.project_ray_origin(vp_pos)
	var rd := _cam.project_ray_normal(vp_pos)
	if absf(rd.y) > 0.0005:
		var t_hit := -ro.y / rd.y
		if t_hit > 0.0 and t_hit < 180_000.0:
			var hit_g := ro + rd * t_hit
			var world_g := _last_origin_g + hit_g
			var sim_p := Frame.to_sim(world_g)
			var snapped := Vector3(snappedf(sim_p.x, 10.0), snappedf(sim_p.y, 10.0), snappedf(sim_p.z, 10.0))
			selected_point_valid = true
			selected_point_sim = snapped
			selected_flare_id = ""
			point_picked.emit(snapped)
			_dirty_3d = true
			return {"kind": "point", "position_m": snapped}
	return {}


func update_plot(snapshot: Dictionary, target_id: String = "") -> void:
	_last_snapshot = snapshot
	selected_target_id = target_id
	telemetry_stale = bool(snapshot.get("_telemetry_stale", false))
	disconnected = bool(snapshot.get("_disconnected", false))
	var plot_sig := "%s|%d|%d|%s|%s|%s|%s|%d|%d" % [
		str(snapshot.get("epoch", "")),
		int(snapshot.get("revision", -1)),
		int(snapshot.get("tick", -1)),
		target_id,
		selected_flare_id,
		str(telemetry_stale),
		str(disconnected),
		frame_idx,
		int(selected_point_valid),
	]
	if not _dirty_3d and plot_sig == _last_plot_sig and _cam_initialized:
		return
	_last_plot_sig = plot_sig

	var ep := str(snapshot.get("epoch", ""))
	if ep != _last_epoch and not ep.is_empty():
		_last_epoch = ep
		_wake_history_sim.clear()
		_wake_last_tick = -999
		_inertial_anchor_valid = false
		_cam_initialized = false
		_smooth_own_valid = false
		_smooth_tracks.clear()
		_smooth_threats.clear()
		_smooth_probes.clear()
		_label_slot_cache.clear()
		_label_pos_cache.clear()
		_cic_fx.clear()
		_snap_elapsed_s = 0.0
		focus_kind = "OWN"
		focus_id = ""
		focus_label = "Own ship"
		focus_status_note = ""
		_focus_hold_valid = false

	var hid := str(snapshot.get("hull_id", "corvette_escort"))
	if hid != _own_hull_id:
		_build_own_ship_model(hid)

	var pos_arr: Array = snapshot.get("position_m", [0.0, 0.0, 0.0])
	_last_ship_pos_sim = Vector3(float(pos_arr[0]), float(pos_arr[1]), float(pos_arr[2])) if pos_arr.size() == 3 else Vector3.ZERO
	var vel_arr: Array = snapshot.get("velocity_mps", [0.0, 0.0, 0.0])
	_last_ship_vel_sim = Vector3(float(vel_arr[0]), float(vel_arr[1]), float(vel_arr[2])) if vel_arr.size() == 3 else Vector3.ZERO

	# Sprint 86: Update smooth kinematic interpolation targets (snap only on first sighting or >600 m teleport)
	_snap_elapsed_s = 0.0
	if not _smooth_own_valid or _smooth_own_pos_sim.distance_to(_last_ship_pos_sim) > 600.0:
		_smooth_own_pos_sim = _last_ship_pos_sim
		_smooth_own_valid = true

	var live_tids: Dictionary = {}
	var tracks_sync: Dictionary = snapshot.get("tracks", {})
	for tid in tracks_sync:
		var tr_s: Dictionary = tracks_sync[tid]
		if bool(tr_s.get("lost", false)) or bool(tr_s.get("bearing_only", false)):
			continue
		var pa_s: Variant = tr_s.get("position_m")
		if not (pa_s is Array and (pa_s as Array).size() == 3):
			continue
		var p_arr_s: Array = pa_s
		var tp_s := Vector3(float(p_arr_s[0]), float(p_arr_s[1]), float(p_arr_s[2]))
		var tv_s := Vector3.ZERO
		var va_s: Variant = tr_s.get("velocity_mps")
		if va_s is Array and (va_s as Array).size() == 3:
			var v_arr_s: Array = va_s
			tv_s = Vector3(float(v_arr_s[0]), float(v_arr_s[1]), float(v_arr_s[2]))
		var key_t := str(tid)
		live_tids[key_t] = true
		if _smooth_tracks.has(key_t):
			var prev_vis: Vector3 = (_smooth_tracks[key_t] as Dictionary)["vis"]
			if prev_vis.distance_to(tp_s) > 600.0:
				prev_vis = tp_s
			_smooth_tracks[key_t] = {"pos": tp_s, "vel": tv_s, "vis": prev_vis}
		else:
			_smooth_tracks[key_t] = {"pos": tp_s, "vel": tv_s, "vis": tp_s}
	for old_tk in _smooth_tracks.keys():
		if not live_tids.has(old_tk):
			_smooth_tracks.erase(old_tk)

	var live_th_keys: Dictionary = {}
	var th_sync_v: Variant = snapshot.get("threats")
	if th_sync_v is Array:
		var th_sync: Array = th_sync_v
		for ti in range(th_sync.size()):
			var thd: Variant = th_sync[ti]
			if not (thd is Dictionary):
				continue
			var tpa_v: Variant = (thd as Dictionary).get("position_m")
			if not (tpa_v is Array and (tpa_v as Array).size() == 3):
				continue
			var tpa_a: Array = tpa_v
			var thp := Vector3(float(tpa_a[0]), float(tpa_a[1]), float(tpa_a[2]))
			var thv := Vector3.ZERO
			var tva_v: Variant = (thd as Dictionary).get("velocity_mps")
			if tva_v is Array and (tva_v as Array).size() == 3:
				var tva_a: Array = tva_v
				thv = Vector3(float(tva_a[0]), float(tva_a[1]), float(tva_a[2]))
			var thk := str((thd as Dictionary).get("id", "th_%d" % ti))
			live_th_keys[thk] = true
			if _smooth_threats.has(thk):
				var ptv: Vector3 = (_smooth_threats[thk] as Dictionary)["vis"]
				if ptv.distance_to(thp) > 600.0:
					ptv = thp
				_smooth_threats[thk] = {"pos": thp, "vel": thv, "vis": ptv}
			else:
				_smooth_threats[thk] = {"pos": thp, "vel": thv, "vis": thp}
	for old_thk in _smooth_threats.keys():
		if not live_th_keys.has(old_thk):
			_smooth_threats.erase(old_thk)

	var live_prb_keys: Dictionary = {}
	var prb_sync_v: Variant = snapshot.get("probes")
	if prb_sync_v is Array:
		for pv in (prb_sync_v as Array):
			if not (pv is Dictionary):
				continue
			var pd: Dictionary = pv
			var ppa_v: Variant = pd.get("position_m")
			if not (ppa_v is Array and (ppa_v as Array).size() == 3):
				continue
			var ppa_a: Array = ppa_v
			var prbp := Vector3(float(ppa_a[0]), float(ppa_a[1]), float(ppa_a[2]))
			var prbv := Vector3.ZERO
			var pva_v: Variant = pd.get("velocity_mps")
			if pva_v is Array and (pva_v as Array).size() == 3:
				var pva_a: Array = pva_v
				prbv = Vector3(float(pva_a[0]), float(pva_a[1]), float(pva_a[2]))
			var pk := str(pd.get("id", "prb"))
			live_prb_keys[pk] = true
			if _smooth_probes.has(pk):
				var ppv: Vector3 = (_smooth_probes[pk] as Dictionary)["vis"]
				if ppv.distance_to(prbp) > 600.0:
					ppv = prbp
				_smooth_probes[pk] = {"pos": prbp, "vel": prbv, "vis": ppv}
			else:
				_smooth_probes[pk] = {"pos": prbp, "vel": prbv, "vis": prbp}
	for old_pk in _smooth_probes.keys():
		if not live_prb_keys.has(old_pk):
			_smooth_probes.erase(old_pk)

	# Update historical wake trail (max 28 samples)
	var cur_tick := int(snapshot.get("tick", 0))
	if cur_tick < _wake_last_tick:
		_wake_history_sim.clear()
		_wake_last_tick = -999
	if cur_tick - _wake_last_tick >= 12 or _wake_history_sim.is_empty():
		_wake_last_tick = cur_tick
		_wake_history_sim.push_back(_last_ship_pos_sim)
		if _wake_history_sim.size() > 28:
			_wake_history_sim.pop_front()

	# Resolve reference-frame floating origin
	_refresh_floating_origin(snapshot)

	# Sensible mission-aware starting overview on first snapshot of an epoch
	if not _cam_initialized:
		_cam_initialized = true
		_goal_dist = _recommended_overview_dist(snapshot)
		_cam_dist = _goal_dist
		var own_init := _smooth_own_pos_sim if _smooth_own_valid else _last_ship_pos_sim
		_goal_pivot_g = Frame.to_godot(own_init) - _last_origin_g
		_pivot_g = _goal_pivot_g
		_sync_camera_transform()
		_rebuild_adaptive_grid(true)
		_emit_focus_state()
		zoom_changed.emit(_cam_dist, false)

	# Keep focused pivot smoothly updated — AND freeze stably without jumping if track goes lost/stale!
	_update_focus_tracking(snapshot)

	_rebuild_dynamic_scene(snapshot)
	_dirty_3d = false
	_update_scale_bar()
	if _overlay != null:
		_overlay.queue_redraw()


func _refresh_floating_origin(snapshot: Dictionary) -> void:
	var frame_name: String = FRAME_MODES[frame_idx]
	var own_sim := _smooth_own_pos_sim if _smooth_own_valid else _last_ship_pos_sim
	_last_origin_sim = own_sim
	if frame_name == "TGT-REL":
		if not selected_target_id.is_empty() and _smooth_tracks.has(selected_target_id):
			_last_origin_sim = (_smooth_tracks[selected_target_id] as Dictionary)["vis"] as Vector3
		else:
			var t_pos_v: Variant = _resolve_target_pos_sim(snapshot, selected_target_id)
			if t_pos_v is Vector3:
				_last_origin_sim = t_pos_v as Vector3
	elif frame_name == "INERTIAL":
		if not _inertial_anchor_valid:
			_inertial_anchor_sim = own_sim
			_inertial_anchor_valid = true
		_last_origin_sim = _inertial_anchor_sim
	_last_origin_g = Frame.to_godot(_last_origin_sim)


func spawn_ping_fx(sim_pos: Vector3, col: Color, label: String = "PING") -> void:
	_cic_fx.push_back({
		"kind": "ping",
		"pos_sim": sim_pos,
		"color": col,
		"label": label,
		"age": 0.0,
		"dur": 2.4,
		"radius_m": clampf(_cam_dist * 0.14, 180.0, 2600.0),
	})
	if _cic_fx.size() > 28:
		_cic_fx.pop_front()
	_dirty_3d = true


func trigger_cic_event(ev: Dictionary) -> void:
	## Render live combat & tactical events directly in the 3D CIC without leaking unspotted contacts.
	var reason := str(ev.get("reason", ""))
	if reason.is_empty():
		return
	var own_sim := _smooth_own_pos_sim if _smooth_own_valid else _last_ship_pos_sim
	var tid := str(ev.get("target_id", ""))
	var target_pos_v: Variant = null
	if not tid.is_empty():
		if _smooth_tracks.has(tid):
			target_pos_v = (_smooth_tracks[tid] as Dictionary)["vis"]
		elif _last_snapshot.get("tracks") is Dictionary and (_last_snapshot["tracks"] as Dictionary).has(tid):
			var tr_e: Dictionary = (_last_snapshot["tracks"] as Dictionary)[tid]
			if not bool(tr_e.get("lost", false)) and tr_e.get("position_m") is Array and (tr_e.position_m as Array).size() == 3:
				var pa: Array = tr_e.position_m
				target_pos_v = Vector3(float(pa[0]), float(pa[1]), float(pa[2]))

	match reason:
		"target_subsystem_hit":
			if target_pos_v is Vector3:
				var sub := str(ev.get("subsystem", "hull")).replace("_", " ").to_upper()
				var prec := bool(ev.get("precision", false))
				var lbl := "HIT · %s%s" % [sub, " [PREC]" if prec else ""]
				_cic_fx.push_back({
					"kind": "hit",
					"pos_sim": target_pos_v as Vector3,
					"color": Color("ffcf5c") if prec else Color("ff9f43"),
					"label": lbl,
					"age": 0.0,
					"dur": 2.0,
					"radius_m": clampf(_cam_dist * 0.09, 120.0, 1400.0),
				})
		"target_neutralized":
			var kpos: Variant = target_pos_v
			if kpos == null and ev.get("position_m") is Array and (ev.position_m as Array).size() == 3:
				var ka: Array = ev.position_m
				kpos = Vector3(float(ka[0]), float(ka[1]), float(ka[2]))
			if kpos is Vector3:
				var kkind := str(ev.get("kill_kind", "hull_shatter")).replace("_", " ").to_upper()
				_cic_fx.push_back({
					"kind": "kill",
					"pos_sim": kpos as Vector3,
					"color": Color("ff5c5c"),
					"label": "KILL · %s" % kkind,
					"age": 0.0,
					"dur": 3.4,
					"radius_m": clampf(_cam_dist * 0.22, 260.0, 3200.0),
				})
		"pd_intercept", "escort_pd_intercept", "npc_pd_intercept":
			var ipos := own_sim
			var sid := str(ev.get("salvo_id", ""))
			if not sid.is_empty() and _smooth_threats.has(sid):
				ipos = (_smooth_threats[sid] as Dictionary)["vis"] as Vector3
			elif not str(ev.get("contact_id", "")).is_empty() and _smooth_tracks.has(str(ev.get("contact_id", ""))):
				ipos = (_smooth_tracks[str(ev.get("contact_id", ""))] as Dictionary)["vis"] as Vector3
			elif not _smooth_threats.is_empty():
				var first_k: Variant = _smooth_threats.keys()[0]
				ipos = (_smooth_threats[first_k] as Dictionary)["vis"] as Vector3
			_cic_fx.push_back({
				"kind": "intercept",
				"pos_sim": ipos,
				"color": Color("6ef2d6"),
				"label": "PDC INTERCEPT",
				"age": 0.0,
				"dur": 1.6,
				"radius_m": clampf(_cam_dist * 0.075, 95.0, 1100.0),
			})
		"cm_spoof":
			var cpos := own_sim
			var sid_c := str(ev.get("salvo_id", ""))
			if not sid_c.is_empty() and _smooth_threats.has(sid_c):
				cpos = (_smooth_threats[sid_c] as Dictionary)["vis"] as Vector3
			_cic_fx.push_back({
				"kind": "spoof",
				"pos_sim": cpos,
				"color": Color("ffd97d"),
				"label": "DECOY SPOOFED",
				"age": 0.0,
				"dur": 1.8,
				"radius_m": clampf(_cam_dist * 0.085, 110.0, 1200.0),
			})
		"railgun_fired":
			_cic_fx.push_back({
				"kind": "muzzle",
				"pos_sim": own_sim,
				"color": Color("7ceeff"),
				"label": "",
				"age": 0.0,
				"dur": 0.65,
				"radius_m": clampf(_cam_dist * 0.055, 70.0, 700.0),
			})
		"missile_launched", "torpedo_launched":
			_cic_fx.push_back({
				"kind": "launch",
				"pos_sim": own_sim,
				"color": Color("ffad5c"),
				"label": "",
				"age": 0.0,
				"dur": 0.9,
				"radius_m": clampf(_cam_dist * 0.06, 80.0, 800.0),
			})
		"sensor_ping":
			_cic_fx.push_back({
				"kind": "ping",
				"pos_sim": own_sim,
				"color": Color("58d9ff"),
				"label": "LIDAR SWEEP",
				"age": 0.0,
				"dur": 2.2,
				"radius_m": clampf(_cam_dist * 0.25, 450.0, 4800.0),
			})
		"probe_launched":
			var lp_sim := own_sim
			if ev.get("position_m") is Array and (ev.position_m as Array).size() == 3:
				var lpa: Array = ev.position_m
				lp_sim = Vector3(float(lpa[0]), float(lpa[1]), float(lpa[2]))
			_cic_fx.push_back({
				"kind": "ping",
				"pos_sim": lp_sim,
				"color": Color("6ef2d6"),
				"label": "PROBE LAUNCHED",
				"age": 0.0,
				"dur": 1.8,
				"radius_m": clampf(_cam_dist * 0.11, 160.0, 1800.0),
			})
		"probe_pulsed":
			var pp_sim := own_sim
			if ev.get("position_m") is Array and (ev.position_m as Array).size() == 3:
				var ppa: Array = ev.position_m
				pp_sim = Vector3(float(ppa[0]), float(ppa[1]), float(ppa[2]))
			_cic_fx.push_back({
				"kind": "ping",
				"pos_sim": pp_sim,
				"color": Color("58e8ff"),
				"label": "PROBE PULSE 5.5 km",
				"age": 0.0,
				"dur": 2.5,
				"radius_m": 5500.0,
			})
		"probe_destroyed":
			var dp_sim := own_sim
			if ev.get("position_m") is Array and (ev.position_m as Array).size() == 3:
				var dpa: Array = ev.position_m
				dp_sim = Vector3(float(dpa[0]), float(dpa[1]), float(dpa[2]))
			_cic_fx.push_back({
				"kind": "hit",
				"pos_sim": dp_sim,
				"color": Color("ff5c5c"),
				"label": "PROBE DESTROYED · PDC",
				"age": 0.0,
				"dur": 2.4,
				"radius_m": clampf(_cam_dist * 0.12, 180.0, 1800.0),
			})
	if _cic_fx.size() > 28:
		_cic_fx = _cic_fx.slice(_cic_fx.size() - 28)
	_dirty_3d = true


func _update_focus_tracking(snapshot: Dictionary) -> void:
	var own_sim := _smooth_own_pos_sim if _smooth_own_valid else _last_ship_pos_sim
	if focus_kind == "OWN":
		_goal_pivot_g = Frame.to_godot(own_sim) - _last_origin_g
		if telemetry_stale:
			focus_status_note = "Telemetry stale — displaying last received own-ship state"
		else:
			focus_status_note = ""
		return

	if focus_kind == "CONTACT" and not focus_id.is_empty():
		var tracks: Dictionary = snapshot.get("tracks", {})
		if telemetry_stale:
			focus_kind = "LOST_HOLD"
			focus_status_note = "Telemetry stale — holding last-known position without jumping"
			_emit_focus_state()
			return
		if tracks.has(focus_id):
			var tr: Dictionary = tracks[focus_id]
			if bool(tr.get("lost", false)) or bool(tr.get("bearing_only", false)) or not (tr.get("position_m") is Array):
				# Contact degraded or lost: NEVER jump the camera! Freeze pivot at last-known position.
				if bool(tr.get("has_last_known", false)) and tr.get("last_known_pos_m") is Array and (tr.last_known_pos_m as Array).size() == 3:
					var lka: Array = tr.last_known_pos_m
					_focus_hold_sim = Vector3(float(lka[0]), float(lka[1]), float(lka[2]))
					_focus_hold_valid = true
					_goal_pivot_g = Frame.to_godot(_focus_hold_sim) - _last_origin_g
				focus_kind = "LOST_HOLD"
				focus_status_note = _lost_explanation(tr)
				_emit_focus_state()
				return
			var pa: Array = tr.position_m
			var p_sim := ((_smooth_tracks[focus_id] as Dictionary)["vis"] as Vector3) if _smooth_tracks.has(focus_id) else Vector3(float(pa[0]), float(pa[1]), float(pa[2]))
			_focus_hold_sim = p_sim
			_focus_hold_valid = true
			_goal_pivot_g = Frame.to_godot(p_sim) - _last_origin_g
			focus_status_note = ""
		elif focus_id == str(snapshot.get("beacon_id", "")) and snapshot.get("beacon_position_m") is Array:
			var bp: Array = snapshot.beacon_position_m
			var b_sim := Vector3(float(bp[0]), float(bp[1]), float(bp[2]))
			_focus_hold_sim = b_sim
			_focus_hold_valid = true
			_goal_pivot_g = Frame.to_godot(b_sim) - _last_origin_g
		else:
			focus_kind = "LOST_HOLD"
			focus_status_note = "Contact no longer on sensors — holding view steady"
			_emit_focus_state()
	elif focus_kind == "LOST_HOLD":
		# Re-acquire smoothly if contact returns cleanly, otherwise stay frozen at _focus_hold_sim
		if not focus_id.is_empty() and not telemetry_stale:
			var tracks: Dictionary = snapshot.get("tracks", {})
			if tracks.has(focus_id):
				var tr: Dictionary = tracks[focus_id]
				if not bool(tr.get("lost", false)) and not bool(tr.get("bearing_only", false)) and tr.get("position_m") is Array:
					focus_kind = "CONTACT"
					focus_status_note = ""
					var pa: Array = tr.position_m
					_focus_hold_sim = Vector3(float(pa[0]), float(pa[1]), float(pa[2]))
					_focus_hold_valid = true
					_goal_pivot_g = Frame.to_godot(_focus_hold_sim) - _last_origin_g
					_emit_focus_state()
					return
				else:
					focus_status_note = _lost_explanation(tr)
		if _focus_hold_valid:
			_goal_pivot_g = Frame.to_godot(_focus_hold_sim) - _last_origin_g
	elif focus_kind == "POINT" and _focus_hold_valid:
		_goal_pivot_g = Frame.to_godot(_focus_hold_sim) - _last_origin_g


func _lost_explanation(tr: Dictionary) -> String:
	var age_s := _track_age_s(tr)
	var age_txt := " · last seen %.0fs ago" % age_s if age_s >= 0.0 else ""
	if bool(tr.get("occluded", false)):
		return "Line of sight blocked behind body — holding last-known position%s" % age_txt
	if bool(tr.get("bearing_only", false)):
		return "Bearing-only return (range unknown) — holding view%s" % age_txt
	var why := str(tr.get("lost_reason", ""))
	if why == "sensors_offline":
		return "Ship sensors offline — holding last-known view%s" % age_txt
	if why == "cold_signature":
		return "Thermal signature dropped below passive threshold — holding last-known%s" % age_txt
	return "Contact dropped from tracking — holding last-known position%s" % age_txt


func _track_age_s(tr: Dictionary) -> float:
	var lst: Variant = tr.get("last_seen_tick")
	if lst == null:
		return -1.0
	var cur := int(_last_snapshot.get("tick", 0))
	return maxf(0.0, float(cur - int(lst)) / 60.0)


func _recommended_overview_dist(snapshot: Dictionary) -> float:
	if snapshot.is_empty():
		return DEFAULT_CAM_DIST_M
	var tracks: Dictionary = snapshot.get("tracks", {})
	var interesting := 2200.0
	for tid in tracks:
		var tr: Dictionary = tracks[tid]
		if not bool(tr.get("lost", false)) and not bool(tr.get("bearing_only", false)) and tr.get("position_m") is Array:
			var pa: Array = tr.position_m
			var d := Vector3(float(pa[0]), float(pa[1]), float(pa[2])).distance_to(_last_ship_pos_sim)
			if d >= 80.0 and d <= 12_000.0:
				interesting = maxf(interesting, d * 1.42)
	return clampf(interesting, 1_800.0, 9_500.0)


func _effective_sensor_range_m(snapshot: Dictionary) -> float:
	var cov: Variant = snapshot.get("sensor_coverage")
	if cov is Dictionary and float((cov as Dictionary).get("active_range_m", 0.0)) > 0.0:
		return float((cov as Dictionary)["active_range_m"])
	var online := bool(snapshot.get("sensors_online", true))
	if not online:
		return 0.0
	var health := clampf(float(snapshot.get("sensor_health", 1.0)), 0.0, 1.0)
	var mode := str(snapshot.get("sensor_mode", "PASSIVE")).to_upper()
	var ping := int(snapshot.get("sensor_ping_ticks", 0)) > 0
	var mult := 10.0 if ping else (3.0 if mode == "ACTIVE" else 1.0)
	return 4500.0 * mult * health


func _passive_sensor_range_m(snapshot: Dictionary) -> float:
	var cov: Variant = snapshot.get("sensor_coverage")
	if cov is Dictionary and float((cov as Dictionary).get("passive_range_m", 0.0)) > 0.0:
		return float((cov as Dictionary)["passive_range_m"])
	var online := bool(snapshot.get("sensors_online", true))
	if not online:
		return 0.0
	return 4500.0 * clampf(float(snapshot.get("sensor_health", 1.0)), 0.0, 1.0)


func _resolve_target_pos_sim(snapshot: Dictionary, tid: String) -> Variant:
	var tracks: Dictionary = snapshot.get("tracks", {})
	if not tid.is_empty() and tracks.has(tid):
		var tr: Dictionary = tracks[tid]
		if not bool(tr.get("lost", false)) and not bool(tr.get("bearing_only", false)) and tr.get("position_m") is Array:
			var pa: Array = tr.position_m
			return Vector3(float(pa[0]), float(pa[1]), float(pa[2]))
		if bool(tr.get("has_last_known", false)) and tr.get("last_known_pos_m") is Array:
			var lka: Array = tr.last_known_pos_m
			return Vector3(float(lka[0]), float(lka[1]), float(lka[2]))
	var bp: Variant = snapshot.get("beacon_position_m")
	if bp is Array and (bp as Array).size() == 3:
		return Vector3(float(bp[0]), float(bp[1]), float(bp[2]))
	return null


func _pick_grid_step(dist_m: float) -> float:
	var desired := dist_m * 0.24
	for st in GRID_STEPS_M:
		if st >= desired:
			return st
	return GRID_STEPS_M[GRID_STEPS_M.size() - 1]


func _rebuild_adaptive_grid(force: bool) -> void:
	if _grid_im == null:
		return
	var step_m := _pick_grid_step(_cam_dist)
	var fname: String = FRAME_MODES[frame_idx]
	if not force and absf(step_m - _grid_last_step_m) < 0.5 and fname == _grid_last_frame and palette_mode == _grid_last_palette:
		return
	_grid_last_step_m = step_m
	_grid_last_frame = fname
	_grid_last_palette = palette_mode

	_grid_im.clear_surfaces()
	_grid_im.surface_begin(Mesh.PRIMITIVE_LINES)
	var base_tok := "accent_cyan" if fname == "SHIP-REL" else ("accent_amber" if fname == "TGT-REL" else "border_muted")
	var ring_soft := ExpanseTokens.color(palette_mode, base_tok, 0.14)
	var ring_major := ExpanseTokens.color(palette_mode, base_tok, 0.26)
	var spoke_col := ExpanseTokens.color(palette_mode, base_tok, 0.08)
	var tick_col := ExpanseTokens.color(palette_mode, base_tok, 0.22)
	var north_col := ExpanseTokens.color(palette_mode, "accent_amber", 0.52)

	var outer_r := step_m * 4.0
	for ri in range(1, 5):
		var r := step_m * float(ri)
		_im_ring(_grid_im, Vector3.ZERO, r, ring_major if (ri == 2 or ri == 4) else ring_soft, 72 if ri == 4 else 56)

	for deg in range(0, 360, 45):
		var a := deg_to_rad(float(deg))
		var d := Vector3(sin(a), 0.0, -cos(a))
		_im_seg(_grid_im, d * (step_m * 0.25), d * outer_r, north_col if deg == 0 else spoke_col)
	for tdeg in range(0, 360, 10):
		var a := deg_to_rad(float(tdeg))
		var d := Vector3(sin(a), 0.0, -cos(a))
		var inner := outer_r - step_m * (0.14 if tdeg % 30 == 0 else 0.06)
		_im_seg(_grid_im, d * inner, d * outer_r, north_col if tdeg == 0 else tick_col)
	_grid_im.surface_end()
	_grid_mesh.visible = show_plane


func _rebuild_dynamic_scene(snapshot: Dictionary) -> void:
	if _lines_im == null or _fill_im == null or _own_ship_pivot == null:
		return

	var own_sim := _smooth_own_pos_sim if _smooth_own_valid else _last_ship_pos_sim
	var sp_g := Frame.to_godot(own_sim)
	var ship_local := sp_g - _last_origin_g
	var q_arr: Array = snapshot.get("q", [1.0, 0.0, 0.0, 0.0])
	var q_g := Quaternion.IDENTITY
	if q_arr.size() == 4:
		q_g = Frame.orientation_to_godot(Frame.wire_orientation(q_arr)).normalized()
	_own_ship_pivot.position = ship_local
	_own_ship_pivot.quaternion = q_g
	# Keep real 1:1 PBR hull visible at close/medium zoom, subtly scaled up slightly at wide zoom so silhouette stays readable without bloating
	var hull_boost := clampf(1.0 + maxf(0.0, (_cam_dist - 1200.0) / 3800.0), 1.0, 3.8)
	_own_ship_pivot.scale = Vector3.ONE * hull_boost

	_pickable_targets.clear()
	_pickable_last_known.clear()
	_pickable_flares.clear()
	_overlay_labels.clear()
	_overlay_markers.clear()
	_overlay_offscreen.clear()
	_overlay_rim_chevrons.clear()
	_overlay_select_active = false

	_lines_im.clear_surfaces()
	_fill_im.clear_surfaces()
	_lines_im.surface_begin(Mesh.PRIMITIVE_LINES)
	_fill_im.surface_begin(Mesh.PRIMITIVE_TRIANGLES)

	var col_nose := ExpanseTokens.symbol_color(palette_mode, "nose")
	var col_pro := ExpanseTokens.symbol_color(palette_mode, "prograde")
	var col_ret := ExpanseTokens.symbol_color(palette_mode, "retrograde")
	var col_thr := ExpanseTokens.symbol_color(palette_mode, "thrust")
	var col_tgt := ExpanseTokens.symbol_color(palette_mode, "target")
	var col_cmd := ExpanseTokens.symbol_color(palette_mode, "command")
	var col_cpa := ExpanseTokens.symbol_color(palette_mode, "cpa_risk")
	var col_nrm := ExpanseTokens.symbol_color(palette_mode, "normal")
	var col_teal := ExpanseTokens.color(palette_mode, "accent_teal", 0.92)
	var col_muted := ExpanseTokens.color(palette_mode, "muted", 0.72)

	# World-scaled marker radius so 3D symbols stay proportionate across 80 m -> 85 km zoom!
	var mk_r := clampf(_cam_dist * 0.015, 6.0, 950.0)
	var ref_vel_sim := Vector3.ZERO
	var frame_name: String = FRAME_MODES[frame_idx]
	if frame_name == "SHIP-REL":
		ref_vel_sim = _last_ship_vel_sim
	elif frame_name == "TGT-REL":
		var tracks_f: Dictionary = snapshot.get("tracks", {})
		if not selected_target_id.is_empty() and tracks_f.has(selected_target_id):
			var trf: Dictionary = tracks_f[selected_target_id]
			if not bool(trf.get("lost", false)) and trf.get("velocity_mps") is Array and (trf.velocity_mps as Array).size() == 3:
				var va: Array = trf.velocity_mps
				ref_vel_sim = Vector3(float(va[0]), float(va[1]), float(va[2]))

	# 1. Own-ship unmistakable base collar, elevation stem, nose/vel/thrust vectors, wake & stopping arc
	var own_r := maxf(mk_r * 1.45, _own_min_dist_m * 0.42)
	_im_ring(_lines_im, Vector3(ship_local.x, 0.0, ship_local.z), own_r, col_teal, 36)
	_im_ring(_lines_im, Vector3(ship_local.x, 0.0, ship_local.z), own_r * 0.68, Color(col_nose.r, col_nose.g, col_nose.b, 0.65), 24)
	if show_stems and absf(ship_local.y) > 4.0:
		_draw_elevation_stem(_lines_im, ship_local, col_pro, mk_r)

	var nose_dir := (q_g * Vector3.FORWARD).normalized()
	if show_vectors:
		var nose_len := maxf(mk_r * 4.2, _own_min_dist_m * 1.1)
		_im_arrow(_lines_im, ship_local + nose_dir * (own_r * 0.6), ship_local + nose_dir * nose_len, col_nose, mk_r * 0.65)
		var v_disp_sim := _last_ship_vel_sim if frame_name != "TGT-REL" else (_last_ship_vel_sim - ref_vel_sim)
		var spd := v_disp_sim.length()
		if spd >= 0.4:
			var v_dir := Frame.to_godot(v_disp_sim).normalized()
			var v_len := clampf(own_r + spd * 8.5, mk_r * 2.5, maxf(mk_r * 8.0, 2600.0))
			var v_tip := ship_local + v_dir * v_len
			_im_arrow(_lines_im, ship_local, v_tip, col_pro, mk_r * 0.72)
			if _cam_dist <= 16_000.0:
				_overlay_labels.push_back({"pos3": v_tip, "text": "VEL %.0f m/s" % spd, "color": col_pro, "priority": 2})

		var wake_n := _wake_history_sim.size()
		if wake_n >= 2:
			for wi in range(0, wake_n - 1):
				if wi % 2 == 1:
					continue
				var wa := Frame.to_godot(_wake_history_sim[wi]) - _last_origin_g
				var wb := Frame.to_godot(_wake_history_sim[wi + 1]) - _last_origin_g
				var fade := float(wi + 1) / float(wake_n)
				_im_seg(_lines_im, wa, wb, Color(col_pro.r, col_pro.g, col_pro.b, 0.08 + 0.30 * fade))

		var deliv := clampf(float(snapshot.get("delivered", 0.0)), 0.0, 1.0)
		if deliv >= 0.02:
			var aft_dir := (q_g * Vector3.BACK).normalized()
			var t_len := lerpf(mk_r * 1.8, mk_r * 4.5, deliv)
			_im_arrow(_lines_im, ship_local + aft_dir * (own_r * 0.5), ship_local + aft_dir * (own_r * 0.5 + t_len), col_thr, mk_r * 0.65)

	# Stopping point & braking curve (when CPA/nav guides enabled)
	var ng_v: Variant = snapshot.get("nav_guidance")
	if show_cpa and ng_v is Dictionary:
		var ng: Dictionary = ng_v
		var sp_m: Variant = ng.get("stop_point_m")
		var d_stop_v: Variant = ng.get("d_stop_m")
		if sp_m is Array and (sp_m as Array).size() == 3 and d_stop_v != null and float(d_stop_v) > 8.0:
			var stop_local := Frame.to_godot(Vector3(float(sp_m[0]), float(sp_m[1]), float(sp_m[2]))) - _last_origin_g
			var b_state := str(ng.get("brake_state", "COAST"))
			var stop_col := col_cpa if b_state == "OVERSHOOT" else col_thr
			_im_dashed_seg(_lines_im, ship_local, stop_local, Color(stop_col.r, stop_col.g, stop_col.b, 0.72), 10)
			_im_ring(_lines_im, stop_local, mk_r * 0.9, stop_col, 20)
			if show_stems and absf(stop_local.y) > 4.0:
				_draw_elevation_stem(_lines_im, stop_local, stop_col, mk_r)
			if _cam_dist <= 18_000.0:
				_overlay_labels.push_back({"pos3": stop_local, "text": "STOP · %s" % _fmt_dist(float(d_stop_v)), "color": stop_col, "priority": 3})

	# 2. Sensor Coverage Envelope & Occluded Shadow Cones (Observed Empty vs Blind)
	var active_rng := _effective_sensor_range_m(snapshot)
	var passive_rng := _passive_sensor_range_m(snapshot)
	var ping_ticks := int(snapshot.get("sensor_ping_ticks", 0))
	if show_sensors:
		if passive_rng > 50.0:
			_im_ring(_lines_im, Vector3(ship_local.x, 0.0, ship_local.z), passive_rng, Color(col_teal.r, col_teal.g, col_teal.b, 0.24), 72)
			# Subtle translucent floor disc showing observed passive volume
			_im_disc_ring(_fill_im, Vector3(ship_local.x, -0.5, ship_local.z), passive_rng * 0.96, passive_rng, Color(col_teal.r, col_teal.g, col_teal.b, 0.08), 56)
		if active_rng > passive_rng + 100.0:
			_im_dashed_ring(_lines_im, Vector3(ship_local.x, 0.0, ship_local.z), active_rng, Color(col_pro.r, col_pro.g, col_pro.b, 0.34), 72)
		if ping_ticks > 0:
			var prog := 1.0 - clampf(float(ping_ticks) / 180.0, 0.0, 1.0)
			var ping_r := lerpf(250.0, maxf(active_rng, 18_000.0), prog)
			var ping_alpha := 0.78 * (1.0 - prog * 0.55)
			var ping_c := Color(col_pro.r, col_pro.g, col_pro.b, ping_alpha)
			var base_ping := Vector3(ship_local.x, 0.0, ship_local.z)
			_im_ring(_lines_im, base_ping, ping_r, ping_c, 72)
			_im_ring(_lines_im, base_ping, maxf(40.0, ping_r * 0.97), Color(col_teal.r, col_teal.g, col_teal.b, ping_alpha * 0.45), 56)
			_im_disc_ring(_fill_im, Vector3(ship_local.x, -0.3, ship_local.z), maxf(20.0, ping_r * 0.965), ping_r, Color(col_pro.r, col_pro.g, col_pro.b, 0.09 * (1.0 - prog * 0.65)), 56)
			_im_ring(_lines_im, ship_local, ping_r, Color(col_pro.r, col_pro.g, col_pro.b, ping_alpha * 0.30), 48, true)

		# 900 m PDC Intercept Ring
		var pdc_d: Dictionary = snapshot.get("pdc", {}) if snapshot.get("pdc") is Dictionary else {}
		var pdc_mode := str(pdc_d.get("mode", snapshot.get("pdc_mode", "HOLD"))).to_upper()
		var pdc_blind := bool(pdc_d.get("blind_arc_active", snapshot.get("pdc_blind_arc", false)))
		var threats_arr0: Array = snapshot.get("threats", []) if snapshot.get("threats") is Array else []
		pdc_ring_drawn = false
		if pdc_mode != "HOLD" or not threats_arr0.is_empty():
			var pdc_col := Color(col_cpa.r, col_cpa.g, col_cpa.b, 0.78) if pdc_blind else Color(col_pro.r, col_pro.g, col_pro.b, 0.42)
			if pdc_blind:
				_im_dashed_ring(_lines_im, ship_local, 900.0, pdc_col, 40)
			else:
				_im_ring(_lines_im, ship_local, 900.0, pdc_col, 48)
			pdc_ring_drawn = true

	# 3. Gravity Bodies + Explicit Sensor Occlusion Blind Wedges
	_sync_gravity_bodies(snapshot, ship_local, maxf(active_rng, 25_000.0), col_muted)

	# 4. Authoritative Tracks (Confirmed, Uncertain/Coarse, Bearing-Only, Frozen Last-Known Ghosts)
	var tracks: Dictionary = snapshot.get("tracks", {})
	var live_ship_models: Dictionary = {}
	var secondary_lbls := 0
	var max_secondary := 6 if _cam_dist < 14_000.0 else 4
	var cur_tick := int(snapshot.get("tick", 0))

	for tid in tracks:
		var tr: Dictionary = tracks[tid]
		var disp_name := ReadoutLabels.contact_name(tid)
		var is_sel := (str(tid) == selected_target_id) and selected_flare_id.is_empty()

		# 4a. Bearing-Only Return (broad dashed ray — NO false position dot!)
		if bool(tr.get("bearing_only", false)) and tr.get("bearing_unit") is Array and (tr.bearing_unit as Array).size() == 3:
			var bu: Array = tr.bearing_unit
			var b_dir := Frame.to_godot(Vector3(float(bu[0]), float(bu[1]), float(bu[2]))).normalized()
			var bcol := col_ret if (bool(tr.get("hostile", false)) or str(tr.get("emission_band", "")) == "TORCH") else col_tgt
			var ray_len := maxf(active_rng * 1.6, _cam_dist * 1.4)
			var end_pt := ship_local + b_dir * ray_len
			_im_dashed_seg(_lines_im, ship_local + b_dir * (own_r * 1.2), end_pt, Color(bcol.r, bcol.g, bcol.b, 0.62), 18)
			var cone_rad := deg_to_rad(float(tr.get("bearing_cone_deg", 5.0)))
			_im_bearing_wedge(_fill_im, ship_local, b_dir, maxf(passive_rng * 0.7, 1_500.0), ray_len, cone_rad, Color(bcol.r, bcol.g, bcol.b, 0.08))
			var pick_pt := ship_local + b_dir * minf(ray_len * 0.55, _cam_dist * 0.75)
			_pickable_targets[str(tid)] = pick_pt
			_overlay_labels.push_back({
				"key": "brg_" + str(tid),
				"pos3": pick_pt,
				"text": "%s%s · BEARING ONLY" % ["▶ " if is_sel else "", disp_name],
				"color": bcol,
				"priority": 0 if is_sel else 1,
				"framed": is_sel,
				"border_col": bcol,
			})
			continue

		# 4b. Lost Contact — ONLY draw if ship genuinely holds a frozen last-known observation!
		if bool(tr.get("lost", false)):
			if bool(tr.get("has_last_known", false)) and tr.get("last_known_pos_m") is Array and (tr.last_known_pos_m as Array).size() == 3:
				var lka: Array = tr.last_known_pos_m
				var lk_sim := Vector3(float(lka[0]), float(lka[1]), float(lka[2]))
				var lk_g := Frame.to_godot(lk_sim) - _last_origin_g
				var age_s := _track_age_s(tr)
				var ttl_s := maxf(1.0, float(int(tr.get("last_known_ttl_ticks", 1800))) / 60.0)
				var fade := clampf(1.0 - (age_s / ttl_s) * 0.72, 0.24, 0.90)
				var ghost_c := Color(col_tgt.r, col_tgt.g, col_tgt.b, fade * 0.85)
				_pickable_last_known[str(tid)] = lk_g
				if show_stems and absf(lk_g.y) > 4.0:
					_draw_elevation_stem(_lines_im, lk_g, Color(ghost_c.r, ghost_c.g, ghost_c.b, fade * 0.55), mk_r * 0.85)
				_im_dashed_ring(_lines_im, lk_g, mk_r * 1.45, ghost_c, 20)
				_overlay_markers.push_back({"pos3": lk_g, "shape": "LAST_KNOWN", "color": ghost_c, "selected": is_sel, "hostile": bool(tr.get("hostile", false))})
				if is_sel:
					_overlay_select_active = true
					_overlay_select_pos3 = lk_g
					_overlay_select_col = col_tgt
				_overlay_labels.push_back({
					"key": "lk_" + str(tid),
					"pos3": lk_g,
					"text": "%s%s · LAST KNOWN %.0fs AGO" % ["▶ " if is_sel else "", disp_name, age_s],
					"color": ghost_c,
					"priority": 0 if is_sel else 2,
					"framed": is_sel,
					"border_col": ghost_c,
				})
			continue

		# 4c. Live Tracked Contact (`LOCKED` or `COARSE`)
		if not (tr.get("position_m") is Array) or (tr.position_m as Array).size() != 3:
			continue
		var pa: Array = tr.position_m
		var raw_t_sim := Vector3(float(pa[0]), float(pa[1]), float(pa[2]))
		var t_sim := ((_smooth_tracks[str(tid)] as Dictionary)["vis"] as Vector3) if _smooth_tracks.has(str(tid)) else raw_t_sim
		var rp := Frame.to_godot(t_sim) - _last_origin_g
		_pickable_targets[str(tid)] = rp

		var kind := str(tr.get("kind", "contact"))
		var is_hostile := bool(tr.get("hostile", false))
		var is_coarse := str(tr.get("lock_quality", "LOCKED")).to_upper() == "COARSE"
		var is_jammed := bool(tr.get("jammed", false))
		var is_occ := bool(tr.get("occluded", false))
		var is_nav := kind in ["beacon", "berth", "gate"]
		var c_col := col_nose if is_sel else (col_ret if is_hostile else (col_nrm if kind == "gate" else (col_tgt if is_occ else (col_teal if is_nav else col_pro))))

		# Mount close-range real 1:1 PBR model when server genuinely provides hull_id (LOCKED only!)
		var c_hid := str(tr.get("hull_id", ""))
		if not is_coarse and not c_hid.is_empty() and rp.distance_to(_cam.global_position) < 9_500.0:
			_update_contact_model(str(tid), c_hid, rp, tr)
			live_ship_models[str(tid)] = true

		if show_stems and absf(rp.y) > 4.0:
			_draw_elevation_stem(_lines_im, rp, Color(c_col.r, c_col.g, c_col.b, 0.72), mk_r)

		# Honest uncertainty volume sphere/ring for COARSE / JAMMED tracks, or amber dashed ring for OCCLUDED LOS
		var unc_m := float(tr.get("uncertainty_m", 0.0))
		if is_coarse or is_jammed:
			var ur := maxf(unc_m, mk_r * 1.7)
			_im_dashed_ring(_lines_im, rp, ur, Color(col_tgt.r, col_tgt.g, col_tgt.b, 0.85), 28)
			_im_ring(_lines_im, rp, ur * 0.96, Color(col_tgt.r, col_tgt.g, col_tgt.b, 0.28), 24, true)
		elif is_occ:
			_im_dashed_ring(_lines_im, rp, mk_r * 1.45, Color(col_tgt.r, col_tgt.g, col_tgt.b, 0.78), 20)

		if is_sel:
			_overlay_select_active = true
			_overlay_select_pos3 = rp
			_overlay_select_col = col_ret if is_hostile else col_nose
			_im_ring(_lines_im, rp, mk_r * 1.85, _overlay_select_col, 28)

		# Relative velocity vector
		if show_vectors and tr.get("velocity_mps") is Array and (tr.velocity_mps as Array).size() == 3:
			var tva: Array = tr.velocity_mps
			var tv_sim := Vector3(float(tva[0]), float(tva[1]), float(tva[2])) - ref_vel_sim
			var tv_spd := tv_sim.length()
			if tv_spd >= 0.8:
				var tv_g := Frame.to_godot(tv_sim).normalized()
				var tv_len := clampf(mk_r * 1.4 + tv_spd * 6.0, mk_r * 1.8, maxf(mk_r * 6.5, 2200.0))
				_im_arrow(_lines_im, rp, rp + tv_g * tv_len, Color(c_col.r, c_col.g, c_col.b, 0.86), mk_r * 0.55)

		var shape_key := "COARSE" if is_coarse else ("HOSTILE" if is_hostile else ("BERTH" if kind == "berth" else ("NAV" if is_nav else "FRIENDLY")))
		_overlay_markers.push_back({"pos3": rp, "shape": shape_key, "color": c_col, "selected": is_sel, "hostile": is_hostile})

		var is_far_offscale := rp.distance_to(_goal_pivot_g) > maxf(_goal_dist * 1.15, 1_500.0)
		if is_sel or is_hostile or is_far_offscale:
			_overlay_offscreen.push_back({"pos3": rp, "color": col_ret if is_hostile else (col_nose if is_sel else c_col), "label": disp_name})
		if is_far_offscale:
			_overlay_rim_chevrons.push_back({"id": str(tid), "pos3": rp, "dist_m": rp.distance_to(_goal_pivot_g)})

		var show_lbl := is_sel or is_hostile or is_coarse or (secondary_lbls < max_secondary)
		if show_lbl:
			if not is_sel and not is_hostile and not is_coarse:
				secondary_lbls += 1
			var rng_m := t_sim.distance_to(_last_ship_pos_sim)
			var detail_tag := ""
			if telemetry_stale:
				detail_tag = " · STALE"
			elif is_jammed:
				detail_tag = " · JAMMED ±%.0fm" % unc_m
			elif is_coarse:
				detail_tag = " · UNCERTAIN ±%.0fm" % unc_m
			elif bool(tr.get("occluded", false)):
				detail_tag = " · %s [OCC]" % _fmt_dist(rng_m)
			elif _cam_dist < 18_000.0:
				detail_tag = " · %s" % _fmt_dist(rng_m)
			_overlay_labels.push_back({
				"key": "trk_" + str(tid),
				"pos3": rp,
				"text": "%s%s%s" % ["▶ " if is_sel else "", disp_name, detail_tag],
				"color": col_nose if is_sel else c_col,
				"priority": 0 if is_sel else (1 if (is_hostile or is_coarse) else (3 if is_nav else 2)),
				"framed": is_sel,
				"border_col": col_ret if (is_sel and is_hostile) else col_nose,
			})

	# Prune unreferenced 3D ship models
	for old_cid in _contact_models.keys():
		if not live_ship_models.has(old_cid):
			var rec: Dictionary = _contact_models[old_cid]
			if rec.get("node") is Node:
				(rec["node"] as Node).queue_free()
			_contact_models.erase(old_cid)

	# 5. Anonymous Distant Thermal Flares ("Something burned out there" — broad directional cone, NO ID/position!)
	var flares_v: Variant = snapshot.get("thermal_flares", [])
	if flares_v is Array:
		for fl in (flares_v as Array):
			if not (fl is Dictionary):
				continue
			var bu_v: Variant = fl.get("bearing_unit")
			if not (bu_v is Array and (bu_v as Array).size() == 3):
				continue
			var bu: Array = bu_v
			var f_dir := Frame.to_godot(Vector3(float(bu[0]), float(bu[1]), float(bu[2]))).normalized()
			var fid := str(fl.get("id", "flare"))
			var is_fl_sel := (fid == selected_flare_id)
			var active_burn := bool(fl.get("active_burn", false))
			var last_t := int(fl.get("last_tick", cur_tick))
			var exp_t := int(fl.get("expires_tick", cur_tick + 600))
			var age_s := maxf(0.0, float(cur_tick - last_t) / 60.0)
			var rem_frac := clampf(float(exp_t - cur_tick) / maxf(60.0, float(exp_t - last_t)), 0.15, 1.0) if not active_burn else 1.0
			var pulse := (0.85 + 0.15 * sin(_pulse_time * 4.2)) if active_burn else rem_frac
			var f_col := Color(1.0, 0.62, 0.24, 0.92 * pulse) if str(fl.get("band", "")) == "TORCH" else Color(0.98, 0.72, 0.34, 0.85 * pulse)
			var cone_rad := deg_to_rad(float(fl.get("cone_deg", 9.5)))
			var r_inner := maxf(active_rng * 0.92, 2_200.0)
			var r_outer := maxf(active_rng * 2.1, maxf(_cam_dist * 1.45, 9_500.0))
			_im_bearing_wedge(_fill_im, ship_local, f_dir, r_inner, r_outer, cone_rad, Color(f_col.r, f_col.g, f_col.b, 0.17 * pulse if is_fl_sel else 0.11 * pulse))
			# Crisp outer arc & dashed wedge boundaries
			var right_w := f_dir.cross(Vector3.UP)
			if right_w.length_squared() < 0.001:
				right_w = Vector3.RIGHT
			else:
				right_w = right_w.normalized()
			var d_left := (f_dir * cos(cone_rad) - right_w * sin(cone_rad)).normalized()
			var d_right := (f_dir * cos(cone_rad) + right_w * sin(cone_rad)).normalized()
			_im_dashed_seg(_lines_im, ship_local + d_left * r_inner, ship_local + d_left * r_outer, Color(f_col.r, f_col.g, f_col.b, 0.75 * pulse), 14)
			_im_dashed_seg(_lines_im, ship_local + d_right * r_inner, ship_local + d_right * r_outer, Color(f_col.r, f_col.g, f_col.b, 0.75 * pulse), 14)
			_im_arc(_lines_im, ship_local, f_dir, right_w, r_outer * 0.72, cone_rad, Color(f_col.r, f_col.g, f_col.b, 0.92 * pulse), 14)

			var pick_a := ship_local + f_dir * r_inner
			var pick_b := ship_local + f_dir * (r_outer * 0.85)
			_pickable_flares.push_back({"id": fid, "a": pick_a, "b": pick_b, "dir": f_dir})
			var label_p3 := ship_local + f_dir * minf(r_outer * 0.72, maxf(r_inner * 1.15, _cam_dist * 0.78))
			var brg := int(round(fposmod(rad_to_deg(atan2(-float(bu[1]), float(bu[0]))), 360.0))) % 360
			var age_lbl := "ACTIVE BURN" if active_burn else "%.0fs AGO" % age_s
			_overlay_labels.push_back({
				"key": "flr_" + fid,
				"pos3": label_p3,
				"text": "%sHEAT FLARE %03d° · %s · NO RNG/ID" % ["▶ " if is_fl_sel else "", brg, age_lbl],
				"color": f_col,
				"priority": 0 if is_fl_sel else 1,
				"framed": true,
				"border_col": f_col,
			})
			_overlay_offscreen.push_back({"pos3": label_p3, "color": f_col, "label": "FLARE %03d°" % brg})

	# 6. Incoming Threats, Outbound Salvos, Live 3D Projectiles, Countermeasures & Combat VFX
	var threats_v: Variant = snapshot.get("threats")
	var threats_arr: Array = threats_v if threats_v is Array else []
	var salvo_dirs_v: Variant = snapshot.get("salvo_dirs")
	var salvo_dirs_arr: Array = salvo_dirs_v if salvo_dirs_v is Array else []
	var rendered_threats := 0
	for ti in range(threats_arr.size()):
		var thd: Variant = threats_arr[ti]
		if not (thd is Dictionary):
			continue
		var tp_v: Variant = (thd as Dictionary).get("position_m")
		if not (tp_v is Array and (tp_v as Array).size() == 3):
			continue
		var tpa: Array = tp_v
		var thk := str((thd as Dictionary).get("id", "th_%d" % ti))
		var th_sim := ((_smooth_threats[thk] as Dictionary)["vis"] as Vector3) if _smooth_threats.has(thk) else Vector3(float(tpa[0]), float(tpa[1]), float(tpa[2]))
		var tg := Frame.to_godot(th_sim) - _last_origin_g
		var is_prio := bool((thd as Dictionary).get("priority", false))
		var t_col := Color("ff3b30") if is_prio else col_cpa
		if show_stems and absf(tg.y) > 4.0:
			_draw_elevation_stem(_lines_im, tg, t_col, mk_r * 0.8)
		_im_seg(_lines_im, tg, ship_local, Color(t_col.r, t_col.g, t_col.b, 0.55 if is_prio else 0.35))
		if ti < salvo_dirs_arr.size() and salvo_dirs_arr[ti] is Array and (salvo_dirs_arr[ti] as Array).size() == 3:
			var sd_a: Array = salvo_dirs_arr[ti]
			var s_dir := Frame.to_godot(Vector3(float(sd_a[0]), float(sd_a[1]), float(sd_a[2]))).normalized()
			_im_seg(_lines_im, tg, tg - s_dir * clampf(mk_r * 3.8, 35.0, 720.0), Color(1.0, 0.72, 0.38, 0.85))
		_overlay_markers.push_back({"pos3": tg, "shape": "THREAT", "color": t_col, "selected": is_prio, "hostile": true})
		rendered_threats += 1
		if ti < 4 or is_prio:
			var kind_tag := "MSL" if str((thd as Dictionary).get("kind", "")) == "missile" else "TRP"
			var tti_v: Variant = (thd as Dictionary).get("tti_s")
			var tti_s := "T-%.1fs" % float(tti_v) if tti_v != null else _fmt_dist(float((thd as Dictionary).get("range_m", 0.0)))
			_overlay_labels.push_back({
				"key": "thr_" + thk,
				"pos3": tg,
				"text": "%s %s%s" % [kind_tag, tti_s, " [PRI]" if is_prio else ""],
				"color": t_col,
				"priority": 0,
				"framed": true,
				"border_col": t_col,
			})
			_overlay_offscreen.push_back({"pos3": tg, "color": t_col, "label": "%s %s" % [kind_tag, tti_s]})
	threat_count = rendered_threats

	var salvos_v: Variant = snapshot.get("salvos")
	if salvos_v is Array:
		var s_arr: Array = salvos_v
		for si in range(threats_arr.size(), s_arr.size()):
			var sp_v: Variant = s_arr[si]
			if sp_v is Array and (sp_v as Array).size() == 3:
				var spa: Array = sp_v
				var sg := Frame.to_godot(Vector3(float(spa[0]), float(spa[1]), float(spa[2]))) - _last_origin_g
				var out_col := Color("ffbe5c")
				if show_stems and absf(sg.y) > 4.0:
					_draw_elevation_stem(_lines_im, sg, Color(out_col.r, out_col.g, out_col.b, 0.45), mk_r * 0.55)
				if si < salvo_dirs_arr.size() and salvo_dirs_arr[si] is Array and (salvo_dirs_arr[si] as Array).size() == 3:
					var osd: Array = salvo_dirs_arr[si]
					var od := Frame.to_godot(Vector3(float(osd[0]), float(osd[1]), float(osd[2]))).normalized()
					var trail_len := clampf(mk_r * 4.5, 45.0, 950.0)
					_im_arrow(_lines_im, sg - od * trail_len, sg, out_col, mk_r * 0.52)
					_im_seg(_lines_im, sg - od * (trail_len * 0.45), sg - od * (trail_len * 1.35), Color(1.0, 0.55, 0.22, 0.45))
				_overlay_markers.push_back({"pos3": sg, "shape": "SALVO", "color": out_col, "selected": false, "hostile": false})

	# 6b. Live 3D Projectiles (Railgun Slugs, 40mm PDC Tracers, Unguided Rockets)
	var proj_v: Variant = snapshot.get("projectiles")
	var pk_v: Variant = snapshot.get("projectile_kinds")
	var pd_v: Variant = snapshot.get("projectile_dirs")
	var proj_arr: Array = proj_v if proj_v is Array else []
	var pk_arr: Array = pk_v if pk_v is Array else []
	var pd_arr: Array = pd_v if pd_v is Array else []
	var rendered_proj := 0
	for pi in range(proj_arr.size()):
		var pp_v: Variant = proj_arr[pi]
		if not (pp_v is Array and (pp_v as Array).size() == 3):
			continue
		var ppa: Array = pp_v
		var pg := Frame.to_godot(Vector3(float(ppa[0]), float(ppa[1]), float(ppa[2]))) - _last_origin_g
		var pkind := str(pk_arr[pi]) if pi < pk_arr.size() else "railgun"
		var pdir := Vector3.FORWARD
		if pi < pd_arr.size() and pd_arr[pi] is Array and (pd_arr[pi] as Array).size() == 3:
			var pda: Array = pd_arr[pi]
			var raw_d := Frame.to_godot(Vector3(float(pda[0]), float(pda[1]), float(pda[2])))
			if raw_d.length_squared() > 0.001:
				pdir = raw_d.normalized()
		if pkind == "railgun":
			var r_len := clampf(mk_r * 9.0, 120.0, 2600.0)
			_im_seg(_lines_im, pg - pdir * r_len, pg + pdir * (r_len * 0.22), Color(0.55, 0.96, 1.0, 0.98))
			_im_seg(_lines_im, pg - pdir * (r_len * 1.45), pg - pdir * (r_len * 0.35), Color(0.24, 0.72, 1.0, 0.55))
			_im_ring(_lines_im, pg, clampf(mk_r * 0.45, 5.0, 140.0), Color(0.85, 0.98, 1.0, 0.85), 10)
		elif pkind == "pdc_tracer":
			var t_len := clampf(mk_r * 3.0, 28.0, 520.0)
			_im_seg(_lines_im, pg - pdir * t_len, pg, Color(1.0, 0.82, 0.36, 0.92))
		else:
			var k_len := clampf(mk_r * 4.2, 42.0, 780.0)
			_im_arrow(_lines_im, pg - pdir * k_len, pg, Color(1.0, 0.60, 0.22, 0.94), mk_r * 0.42)
		rendered_proj += 1
	projectile_render_count = rendered_proj

	# 6c. Live Countermeasures (Chaff / Thermal Flare Blooms)
	var cm_v: Variant = snapshot.get("countermeasures")
	var cm_arr: Array = cm_v if cm_v is Array else []
	var rendered_cm := 0
	for cm_p in cm_arr:
		if not (cm_p is Array and (cm_p as Array).size() == 3):
			continue
		var cma: Array = cm_p
		var cg := Frame.to_godot(Vector3(float(cma[0]), float(cma[1]), float(cma[2]))) - _last_origin_g
		var cm_r := clampf(mk_r * 0.95, 16.0, 260.0)
		var cm_col := Color(1.0, 0.90, 0.56, 0.82)
		_im_dashed_ring(_lines_im, cg, cm_r, cm_col, 14)
		_im_seg(_lines_im, cg - Vector3(cm_r * 0.7, 0, 0), cg + Vector3(cm_r * 0.7, 0, 0), cm_col)
		_im_seg(_lines_im, cg - Vector3(0, cm_r * 0.7, 0), cg + Vector3(0, cm_r * 0.7, 0), cm_col)
		_im_seg(_lines_im, cg - Vector3(0, 0, cm_r * 0.7), cg + Vector3(0, 0, cm_r * 0.7), cm_col)
		rendered_cm += 1
	cm_render_count = rendered_cm

	# 6e. Sprint 87: Active Friendly Recon / Sensor Probes (Moving Sensor Bubbles + Trajectory)
	var probes_v: Variant = snapshot.get("probes")
	var rendered_probes := 0
	if probes_v is Array:
		for pv in (probes_v as Array):
			if not (pv is Dictionary):
				continue
			var prd: Dictionary = pv
			var ppa_v: Variant = prd.get("position_m")
			if not (ppa_v is Array and (ppa_v as Array).size() == 3):
				continue
			var pk := str(prd.get("id", "prb"))
			var ppa_a: Array = ppa_v
			var prb_sim := ((_smooth_probes[pk] as Dictionary)["vis"] as Vector3) if _smooth_probes.has(pk) else Vector3(float(ppa_a[0]), float(ppa_a[1]), float(ppa_a[2]))
			var pg := Frame.to_godot(prb_sim) - _last_origin_g
			var is_pulsing := bool(prd.get("pulsing", false))
			var prb_rng := float(prd.get("range_m", 3500.0))
			var batt := int(prd.get("battery_pct", 100))
			var p_col := Color("58f0ff") if is_pulsing else Color("5be2c8")
			if show_stems and absf(pg.y) > 4.0:
				_draw_elevation_stem(_lines_im, pg, Color(p_col.r, p_col.g, p_col.b, 0.70), mk_r * 0.75)
			if show_sensors and prb_rng > 50.0:
				var p_floor := Vector3(pg.x, 0.0, pg.z)
				if is_pulsing:
					_im_ring(_lines_im, p_floor, prb_rng, Color(p_col.r, p_col.g, p_col.b, 0.72), 56)
					_im_ring(_lines_im, pg, prb_rng, Color(p_col.r, p_col.g, p_col.b, 0.34), 40, true)
					_im_disc_ring(_fill_im, Vector3(pg.x, -0.4, pg.z), prb_rng * 0.96, prb_rng, Color(p_col.r, p_col.g, p_col.b, 0.10), 48)
				else:
					_im_dashed_ring(_lines_im, p_floor, prb_rng, Color(p_col.r, p_col.g, p_col.b, 0.36), 48)
					_im_disc_ring(_fill_im, Vector3(pg.x, -0.4, pg.z), prb_rng * 0.96, prb_rng, Color(p_col.r, p_col.g, p_col.b, 0.05), 40)
			if show_vectors and prd.get("velocity_mps") is Array and (prd["velocity_mps"] as Array).size() == 3:
				var pva: Array = prd["velocity_mps"]
				var pv_sim := Vector3(float(pva[0]), float(pva[1]), float(pva[2])) - ref_vel_sim
				if pv_sim.length() >= 1.0:
					var pv_g := Frame.to_godot(pv_sim)
					_im_dashed_seg(_lines_im, pg, pg + pv_g * 12.0, Color(p_col.r, p_col.g, p_col.b, 0.52), 10)
			_overlay_markers.push_back({"pos3": pg, "shape": "PROBE", "color": p_col, "selected": is_pulsing, "hostile": false})
			var p_lbl := str(prd.get("label", pk.to_upper()))
			var p_txt := "%s · PULSE 5.5km" % p_lbl if is_pulsing else "%s · %d%%" % [p_lbl, batt]
			_overlay_labels.push_back({
				"key": "prb_" + pk,
				"pos3": pg,
				"text": p_txt,
				"color": p_col,
				"priority": 1,
				"framed": is_pulsing,
				"border_col": p_col,
			})
			rendered_probes += 1
	probe_render_count = rendered_probes

	# 6d. Transient Combat & Ping 3D VFX (Hits, Kills, PDC Intercepts, Decoy Spoofs, Quick-Pings)
	for fxi in range(_cic_fx.size()):
		var fx: Dictionary = _cic_fx[fxi]
		var dur := maxf(0.1, float(fx.get("dur", 1.8)))
		var prog := clampf(float(fx.get("age", 0.0)) / dur, 0.0, 1.0)
		var fade := 1.0 - prog
		var fg := Frame.to_godot(fx.get("pos_sim", Vector3.ZERO) as Vector3) - _last_origin_g
		var fc: Color = fx.get("color", col_pro)
		var fkind := str(fx.get("kind", "ping"))
		var max_r := float(fx.get("radius_m", 400.0))
		var cur_r := lerpf(maxf(mk_r * 0.5, 14.0), max_r, 1.0 - pow(1.0 - prog, 2.0))
		var ring_c := Color(fc.r, fc.g, fc.b, fade * 0.92)
		_im_ring(_lines_im, fg, cur_r, ring_c, 28)
		if fkind == "kill":
			_im_ring(_lines_im, fg, cur_r * 0.72, Color(1.0, 0.84, 0.48, fade * 0.85), 24, true)
			_im_disc_ring(_fill_im, fg, maxf(4.0, cur_r * 0.84), cur_r, Color(fc.r, fc.g, fc.b, fade * 0.22), 28)
			for di in range(8):
				var ang := float(di) * (TAU / 8.0) + 0.35
				var elev := 0.35 if (di % 2 == 0) else -0.35
				var ddir := Vector3(cos(ang), elev, sin(ang)).normalized()
				_im_seg(_lines_im, fg + ddir * (cur_r * 0.25), fg + ddir * (cur_r * 1.15), Color(1.0, 0.65, 0.32, fade * 0.85))
		elif fkind == "ping":
			_im_ring(_lines_im, fg, cur_r * 0.62, Color(fc.r, fc.g, fc.b, fade * 0.60), 20)
			if show_stems and absf(fg.y) > 4.0:
				_draw_elevation_stem(_lines_im, fg, ring_c, mk_r * 0.75)
		elif fkind in ["hit", "intercept", "spoof"]:
			var star_r := cur_r * 0.55
			_im_seg(_lines_im, fg - Vector3(star_r, 0, 0), fg + Vector3(star_r, 0, 0), ring_c)
			_im_seg(_lines_im, fg - Vector3(0, star_r, 0), fg + Vector3(0, star_r, 0), ring_c)
			_im_seg(_lines_im, fg - Vector3(0, 0, star_r), fg + Vector3(0, 0, star_r), ring_c)
		var flbl := str(fx.get("label", ""))
		if not flbl.is_empty() and prog < 0.85:
			_overlay_labels.push_back({
				"key": "fx_%d_%s" % [fxi, fkind],
				"pos3": fg,
				"text": flbl,
				"color": Color(fc.r, fc.g, fc.b, minf(1.0, fade * 1.4)),
				"priority": 0 if fkind in ["kill", "hit"] else 1,
				"framed": true,
				"border_col": ring_c,
			})

	var fc_v: Variant = snapshot.get("fire_control")
	if fc_v is Dictionary:
		var fc_tid := str((fc_v as Dictionary).get("target_id", ""))
		var fc_st := str((fc_v as Dictionary).get("state", "IDLE")).to_upper()
		if not fc_tid.is_empty() and _pickable_targets.has(fc_tid) and fc_st != "IDLE":
			var fc_p: Vector3 = _pickable_targets[fc_tid]
			if fc_st == "LOCKED":
				_im_ring(_lines_im, fc_p, mk_r * 2.1, col_cmd, 28)
				_im_ring(_lines_im, fc_p, mk_r * 2.55, col_cmd, 28)
			elif fc_st == "ACQUIRING":
				_im_dashed_ring(_lines_im, fc_p, mk_r * 2.3, col_tgt, 24)
			elif fc_st == "BROKEN":
				_im_dashed_ring(_lines_im, fc_p, mk_r * 2.4, col_cpa, 20)

	# 7. CPA Hazards & Plotted Course
	if show_cpa and ng_v is Dictionary and (ng_v as Dictionary).get("cpa_threats") is Array:
		for th in ((ng_v as Dictionary)["cpa_threats"] as Array):
			if not (th is Dictionary):
				continue
			var risk := str((th as Dictionary).get("risk", "LOW"))
			if risk not in ["CRITICAL", "CAUTION"]:
				continue
			var cpos_v: Variant = (th as Dictionary).get("cpa_pos_m")
			if not (cpos_v is Array and (cpos_v as Array).size() == 3):
				continue
			var cpos_g := Frame.to_godot(Vector3(float(cpos_v[0]), float(cpos_v[1]), float(cpos_v[2]))) - _last_origin_g
			var rcol := col_cpa if risk == "CRITICAL" else col_tgt
			_im_ring(_lines_im, cpos_g, mk_r * 1.15, rcol, 16)
			_im_seg(_lines_im, ship_local, cpos_g, Color(rcol.r, rcol.g, rcol.b, 0.45))
			var th_id := str((th as Dictionary).get("id", ""))
			if _pickable_targets.has(th_id):
				_im_seg(_lines_im, _pickable_targets[th_id], cpos_g, Color(rcol.r, rcol.g, rcol.b, 0.58))
			if risk == "CRITICAL":
				_overlay_labels.push_back({
					"pos3": cpos_g,
					"text": "CPA %.0fm · T-%.0fs" % [float((th as Dictionary).get("cpa_m", 0.0)), float((th as Dictionary).get("t_cpa_s", 0.0))],
					"color": rcol,
					"priority": 0,
					"framed": true,
					"border_col": rcol,
				})

	var pc_v: Variant = snapshot.get("plotted_course")
	if show_cpa and pc_v is Dictionary:
		var pc: Dictionary = pc_v
		var wps: Variant = pc.get("waypoints_m")
		if wps is Array and (wps as Array).size() >= 2:
			var pts_g: Array[Vector3] = []
			for wp in (wps as Array):
				if wp is Array and (wp as Array).size() == 3:
					pts_g.push_back(Frame.to_godot(Vector3(float(wp[0]), float(wp[1]), float(wp[2]))) - _last_origin_g)
			var active_c := bool(pc.get("active", false))
			for i in range(pts_g.size() - 1):
				var lcol := col_cmd if i < 4 else col_tgt
				if not active_c:
					lcol = Color(lcol.r, lcol.g, lcol.b, 0.65)
				_im_seg(_lines_im, pts_g[i], pts_g[i + 1], lcol)
			if not pts_g.is_empty():
				var dp := pts_g[pts_g.size() - 1]
				_im_ring(_lines_im, dp, mk_r * 1.25, col_cmd, 20)
		var fp: Variant = pc.get("flip_point_m")
		if fp is Array and (fp as Array).size() == 3 and str(pc.get("arrival_mode", "RENDEZVOUS")) != "FLYBY":
			var fg := Frame.to_godot(Vector3(float(fp[0]), float(fp[1]), float(fp[2]))) - _last_origin_g
			_im_ring(_lines_im, fg, mk_r * 0.9, col_tgt, 16)
			_overlay_labels.push_back({"pos3": fg, "text": "FLIP PT", "color": col_tgt, "priority": 3})

	# 8. Shared Crew CIC Pins
	var rendered_pins := 0
	var cic_pins_v: Variant = snapshot.get("cic_pins", [])
	if show_pins and cic_pins_v is Array:
		for pv in (cic_pins_v as Array):
			if not (pv is Dictionary):
				continue
			var ppos_v: Variant = (pv as Dictionary).get("position_m")
			if not (ppos_v is Array and (ppos_v as Array).size() == 3):
				continue
			var pg := Frame.to_godot(Vector3(float(ppos_v[0]), float(ppos_v[1]), float(ppos_v[2]))) - _last_origin_g
			var p_kind := str((pv as Dictionary).get("kind", "WAYPOINT")).to_upper()
			var p_col := col_ret if p_kind == "THREAT" else (col_tgt if p_kind == "BRAKE" else (col_nrm if p_kind == "RENDEZVOUS" else col_pro))
			if show_stems and absf(pg.y) > 4.0:
				_draw_elevation_stem(_lines_im, pg, p_col, mk_r * 0.9)
			_im_ring(_lines_im, pg, mk_r * 1.35, p_col, 18)
			var p_lbl := str((pv as Dictionary).get("label", (pv as Dictionary).get("id", "PIN"))).to_upper()
			var p_seat := str((pv as Dictionary).get("seat", "CIC")).to_upper()
			_overlay_labels.push_back({
				"key": "pin_" + str((pv as Dictionary).get("id", p_lbl)),
				"pos3": pg,
				"text": "[PIN %s · %s]" % [p_lbl, p_seat],
				"color": p_col,
				"priority": 1,
				"framed": true,
				"border_col": p_col,
			})
			rendered_pins += 1
	pin_count = rendered_pins

	# 9. Visible 3D Focus Reticle (whenever camera pivot is detached from own ship)
	if focus_kind != "OWN" or _goal_pivot_g.distance_to(ship_local) > 25.0:
		var f_col := col_tgt if focus_kind == "LOST_HOLD" else (Color("ffb275") if focus_kind == "FLARE" else col_teal)
		_im_dashed_ring(_lines_im, _goal_pivot_g, mk_r * 1.55, Color(f_col.r, f_col.g, f_col.b, 0.78), 24)
		var arm := mk_r * 0.9
		_im_seg(_lines_im, _goal_pivot_g - Vector3(arm, 0, 0), _goal_pivot_g + Vector3(arm, 0, 0), f_col)
		_im_seg(_lines_im, _goal_pivot_g - Vector3(0, 0, arm), _goal_pivot_g + Vector3(0, 0, arm), f_col)
		if show_stems and absf(_goal_pivot_g.y) > 4.0:
			_draw_elevation_stem(_lines_im, _goal_pivot_g, Color(f_col.r, f_col.g, f_col.b, 0.55), mk_r * 0.7)

	_lines_im.surface_end()
	_fill_im.surface_end()


func _sync_gravity_bodies(snapshot: Dictionary, ship_local: Vector3, shadow_len_m: float, col_muted: Color) -> void:
	var gravs: Variant = snapshot.get("gravity_sources", [])
	var alive_g: Dictionary = {}
	if gravs is Array:
		for g in (gravs as Array):
			if not (g is Dictionary):
				continue
			var gid := str((g as Dictionary).get("id", ""))
			var rad := float((g as Dictionary).get("radius_m", 0.0))
			var gpa: Variant = (g as Dictionary).get("position_m")
			if gid.is_empty() or rad <= 0.0 or not (gpa is Array and (gpa as Array).size() == 3):
				continue
			var gp := Frame.to_godot(Vector3(float(gpa[0]), float(gpa[1]), float(gpa[2]))) - _last_origin_g
			alive_g[gid] = true
			var mi: MeshInstance3D = _gravity_nodes.get(gid)
			if mi == null:
				mi = MeshInstance3D.new()
				var sm := SphereMesh.new()
				sm.radius = 1.0
				sm.height = 2.0
				sm.radial_segments = 24
				sm.rings = 12
				mi.mesh = sm
				var gmat := StandardMaterial3D.new()
				gmat.albedo_color = Color(0.28, 0.36, 0.48, 1.0)
				gmat.roughness = 0.88
				gmat.metallic = 0.08
				mi.material_override = gmat
				_gravity_root.add_child(mi)
				_gravity_nodes[gid] = mi
			mi.position = gp
			mi.scale = Vector3.ONE * rad
			_im_ring(_lines_im, gp, rad * 1.08, Color(col_muted.r, col_muted.g, col_muted.b, 0.42), 36)
			# Draw sensor occlusion shadow cone behind gravity body
			if show_sensors:
				var rel := gp - ship_local
				var d := rel.length()
				if d > rad * 1.08 and d < 120_000.0:
					var dir_g := rel / d
					var half_rad := asin(clampf(rad / d, 0.02, 0.92))
					_im_bearing_wedge(_fill_im, ship_local, dir_g, d, d + shadow_len_m, half_rad, Color(0.02, 0.03, 0.06, 0.45))
					var r_vec := dir_g.cross(Vector3.UP)
					if r_vec.length_squared() < 0.001:
						r_vec = Vector3.RIGHT
					else:
						r_vec = r_vec.normalized()
					var e_l := (dir_g * cos(half_rad) - r_vec * sin(half_rad)).normalized()
					var e_r := (dir_g * cos(half_rad) + r_vec * sin(half_rad)).normalized()
					_im_dashed_seg(_lines_im, ship_local + e_l * d, ship_local + e_l * (d + shadow_len_m), Color(0.45, 0.52, 0.66, 0.32), 12)
					_im_dashed_seg(_lines_im, ship_local + e_r * d, ship_local + e_r * (d + shadow_len_m), Color(0.45, 0.52, 0.66, 0.32), 12)
					_overlay_labels.push_back({"pos3": gp + dir_g * (rad + 400.0), "text": "%s · OCCLUDED SHADOW" % ReadoutLabels.contact_name(gid), "color": col_muted, "priority": 3})
	for old_g in _gravity_nodes.keys():
		if not alive_g.has(old_g):
			(_gravity_nodes[old_g] as Node).queue_free()
			_gravity_nodes.erase(old_g)


func _update_contact_model(cid: String, hull_id: String, pos_g: Vector3, tr: Dictionary) -> void:
	var rec: Dictionary = _contact_models.get(cid, {})
	var pivot: Node3D = rec.get("node")
	if pivot == null or str(rec.get("hull_id", "")) != hull_id:
		if pivot != null:
			pivot.queue_free()
		var inst := AssetLoader.load_glb_instance("res://assets/models/%s.glb" % hull_id, true)
		if inst == null:
			return
		var spec := ScaleRegistry.hull_spec(hull_id)
		AssetLoader.fit_node_to_length_m(inst, float(spec.get("length_m", 36.0)))
		pivot = Node3D.new()
		pivot.name = "ContactPivot_%s" % cid
		pivot.add_child(inst)
		_contacts_3d_root.add_child(pivot)
		_contact_models[cid] = {"node": pivot, "hull_id": hull_id}
	pivot.position = pos_g
	var fw: Variant = tr.get("forward_world")
	var uw: Variant = tr.get("up_world")
	if fw is Array and (fw as Array).size() == 3:
		var fwd_g := Frame.to_godot(Vector3(float(fw[0]), float(fw[1]), float(fw[2]))).normalized()
		var up_g := Vector3.UP
		if uw is Array and (uw as Array).size() == 3:
			up_g = Frame.to_godot(Vector3(float(uw[0]), float(uw[1]), float(uw[2]))).normalized()
		if absf(fwd_g.dot(up_g)) < 0.98 and fwd_g.length_squared() > 0.5:
			pivot.look_at_from_position(pos_g, pos_g + fwd_g * 50.0, up_g)
	var boost := clampf(1.0 + maxf(0.0, (_cam_dist - 1200.0) / 3800.0), 1.0, 3.2)
	pivot.scale = Vector3.ONE * boost


func _update_scale_bar() -> void:
	if _cam == null or _viewport == null or size.x < 40.0:
		return
	var step_m := _pick_grid_step(_cam_dist)
	var right_h := Vector3(cos(_cam_yaw), 0.0, -sin(_cam_yaw))
	var p0 := _cam.unproject_position(_pivot_g)
	var p1 := _cam.unproject_position(_pivot_g + right_h * step_m)
	var vp_sz := Vector2(_viewport.size)
	if vp_sz.x < 1.0:
		return
	var px := absf(p1.x - p0.x) * (size.x / vp_sz.x)
	if px > 240.0:
		step_m *= 0.5
		px *= 0.5
	elif px < 48.0 and px > 1.0:
		step_m *= 2.0
		px *= 2.0
	px = clampf(px, 44.0, 220.0)
	if absf(step_m - _last_scale_bar_m) > 0.5 or absf(px - _last_scale_bar_px) > 2.0:
		_last_scale_bar_m = step_m
		_last_scale_bar_px = px
		scale_bar_changed.emit(step_m, px)


func _draw_2d_overlay(ctrl: Control) -> void:
	if _mono == null or _cam == null or _viewport == null:
		return
	var sz := ctrl.size
	if sz.x < 60.0 or sz.y < 60.0:
		return
	var vp_sz := Vector2(_viewport.size)
	if vp_sz.x < 1.0 or vp_sz.y < 1.0:
		return
	var sx := sz.x / vp_sz.x
	var sy := sz.y / vp_sz.y

	# 1. Adaptive polar reference plane azimuth & distance ring labels
	if show_plane and _grid_last_step_m > 0.0:
		var muted := ExpanseTokens.color(palette_mode, "muted", 0.72)
		var north_c := ExpanseTokens.color(palette_mode, "accent_amber", 0.88)
		var az_sz := clampi(roundi(11.0 * clampf(ui_font_scale, 0.9, 1.35)), 10, 15)
		var outer_r := _grid_last_step_m * 4.0
		for deg in [0, 90, 180, 270]:
			var a := deg_to_rad(float(deg))
			var p3 := Vector3(sin(a) * (outer_r + _grid_last_step_m * 0.22), 0.0, -cos(a) * (outer_r + _grid_last_step_m * 0.22))
			if not _cam.is_position_behind(p3):
				var p2 := _cam.unproject_position(p3)
				var pt := Vector2(p2.x * sx, p2.y * sy)
				if pt.x >= 24.0 and pt.x <= sz.x - 40.0 and pt.y >= 20.0 and pt.y <= sz.y - 20.0:
					ctrl.draw_string(_mono, pt + Vector2(-14.0, 4.0), "%03d°" % deg, HORIZONTAL_ALIGNMENT_LEFT, -1, az_sz, north_c if deg == 0 else muted)
		for ri in [2, 4]:
			var r_m := _grid_last_step_m * float(ri)
			var rp3 := Vector3(-r_m * 0.707, 0.0, -r_m * 0.707)
			if not _cam.is_position_behind(rp3):
				var rp2 := _cam.unproject_position(rp3)
				var pt := Vector2(rp2.x * sx, rp2.y * sy)
				if pt.x >= 24.0 and pt.x <= sz.x - 50.0 and pt.y >= 20.0 and pt.y <= sz.y - 20.0:
					ctrl.draw_string(_mono, pt + Vector2(-16.0, -4.0), _fmt_dist(r_m), HORIZONTAL_ALIGNMENT_LEFT, -1, az_sz, muted)

	# 2. Distinct non-colour 2D contact shapes (keeps markers crisp & bounded at every zoom!)
	for mk in _overlay_markers:
		var p3: Vector3 = mk["pos3"]
		if _cam.is_position_behind(p3):
			continue
		var p2 := _cam.unproject_position(p3)
		var pt := Vector2(p2.x * sx, p2.y * sy)
		if pt.x < -20.0 or pt.x > sz.x + 20.0 or pt.y < -20.0 or pt.y > sz.y + 20.0:
			continue
		var col: Color = mk["color"]
		var shape := str(mk["shape"])
		var is_sel := bool(mk["selected"])
		var r := 9.0 if is_sel else 6.5
		if shape == "HOSTILE":
			# Inverted sharp triangle/kite
			var pts := PackedVector2Array([pt + Vector2(0, r * 1.15), pt + Vector2(r, -r * 0.8), pt + Vector2(-r, -r * 0.8), pt + Vector2(0, r * 1.15)])
			ctrl.draw_polyline(pts, col, 2.0, true)
		elif shape == "FRIENDLY":
			# Upward triangle
			var pts := PackedVector2Array([pt + Vector2(0, -r * 1.1), pt + Vector2(r, r * 0.85), pt + Vector2(-r, r * 0.85), pt + Vector2(0, -r * 1.1)])
			ctrl.draw_polyline(pts, col, 1.8, true)
		elif shape == "COARSE":
			# Dashed circle + center dot
			ctrl.draw_arc(pt, r * 1.25, 0.0, TAU, 18, col, 1.5, true)
			ctrl.draw_circle(pt, 2.5, col)
		elif shape == "LAST_KNOWN":
			# Hollow cross-diamond (frozen ghost)
			var pts := PackedVector2Array([pt + Vector2(0, -r), pt + Vector2(r, 0), pt + Vector2(0, r), pt + Vector2(-r, 0), pt + Vector2(0, -r)])
			ctrl.draw_polyline(pts, col, 1.4, true)
			ctrl.draw_line(pt + Vector2(-3.5, -3.5), pt + Vector2(3.5, 3.5), col, 1.2, true)
			ctrl.draw_line(pt + Vector2(-3.5, 3.5), pt + Vector2(3.5, -3.5), col, 1.2, true)
		elif shape == "THREAT":
			# Double-bar inbound warning diamond
			var pts := PackedVector2Array([pt + Vector2(0, -r * 1.1), pt + Vector2(r * 1.1, 0), pt + Vector2(0, r * 1.1), pt + Vector2(-r * 1.1, 0), pt + Vector2(0, -r * 1.1)])
			ctrl.draw_polyline(pts, col, 2.2, true)
			ctrl.draw_circle(pt, 2.8, Color("fff1b9"))
		elif shape == "SALVO":
			ctrl.draw_circle(pt, 3.2, col)
		elif shape == "PROBE":
			var pts := PackedVector2Array([pt + Vector2(0, -r), pt + Vector2(r, 0), pt + Vector2(0, r), pt + Vector2(-r, 0), pt + Vector2(0, -r)])
			ctrl.draw_polyline(pts, col, 1.8, true)
			ctrl.draw_line(pt + Vector2(0, -r * 1.45), pt + Vector2(0, -r), col, 1.6, true)
			ctrl.draw_line(pt + Vector2(-r * 0.55, -r * 1.45), pt + Vector2(r * 0.55, -r * 1.45), col, 1.4, true)
			ctrl.draw_circle(pt, 2.2, col)
		elif shape == "BERTH":
			ctrl.draw_rect(Rect2(pt - Vector2(r * 0.85, r * 0.85), Vector2(r * 1.7, r * 1.7)), col, false, 1.8)
		else:
			# Nav beacon hollow diamond
			var pts := PackedVector2Array([pt + Vector2(0, -r), pt + Vector2(r, 0), pt + Vector2(0, r), pt + Vector2(-r, 0), pt + Vector2(0, -r)])
			ctrl.draw_polyline(pts, col, 1.6, true)

	# 3. High-contrast non-colour selection corner brackets
	if _overlay_select_active and not _cam.is_position_behind(_overlay_select_pos3):
		var sp2 := _cam.unproject_position(_overlay_select_pos3)
		var spt := Vector2(sp2.x * sx, sp2.y * sy)
		var br := 16.0
		var leg := 7.0
		for cdir in [Vector2(-1, -1), Vector2(1, -1), Vector2(1, 1), Vector2(-1, 1)]:
			var cp: Vector2 = spt + cdir * br
			ctrl.draw_line(cp, cp - Vector2(cdir.x * leg, 0.0), _overlay_select_col, 2.2, true)
			ctrl.draw_line(cp, cp - Vector2(0.0, cdir.y * leg), _overlay_select_col, 2.2, true)

	# 4. Priority-sorted, non-overlapping, sticky-slot dark-backed screen-facing telemetry callouts
	var font_sz := clampi(roundi(12.5 * clampf(ui_font_scale, 0.9, 1.40)), 12, 17)
	var sorted_lbls: Array[Dictionary] = _overlay_labels.duplicate()
	sorted_lbls.sort_custom(func(a: Dictionary, b: Dictionary) -> bool:
		return int(a.get("priority", 2)) < int(b.get("priority", 2))
	)
	var placed: Array[Rect2] = []
	var seen_keys: Dictionary = {}
	var line_h := float(font_sz) + 7.0
	for lbl in sorted_lbls:
		var p3: Vector3 = lbl["pos3"]
		if _cam.is_position_behind(p3):
			continue
		var p2 := _cam.unproject_position(p3)
		var pt := Vector2(p2.x * sx, p2.y * sy)
		if pt.x < 0.0 or pt.x > sz.x or pt.y < 0.0 or pt.y > sz.y:
			continue
		var txt := str(lbl["text"])
		var lkey := str(lbl.get("key", txt))
		seen_keys[lkey] = true
		var col: Color = lbl["color"]
		var prio := int(lbl.get("priority", 2))
		var tw := _mono.get_string_size(txt, HORIZONTAL_ALIGNMENT_LEFT, -1, font_sz).x
		var pad_x := 6.0
		var box_w := tw + pad_x * 2.0
		var box_h := line_h
		var candidates: Array[Vector2] = [
			Vector2(pt.x + 15.0, pt.y - box_h * 0.5),
			Vector2(pt.x - box_w - 15.0, pt.y - box_h * 0.5),
			Vector2(pt.x + 15.0, pt.y - box_h - 10.0),
			Vector2(pt.x + 15.0, pt.y + 10.0),
			Vector2(pt.x - box_w * 0.5, pt.y - box_h - 14.0),
		]
		# Sticky slot hysteresis: prefer the previous slot index if it still avoids overlap!
		var slot_order: Array[int] = [0, 1, 2, 3, 4]
		if _label_slot_cache.has(lkey):
			var prev_slot := clampi(int(_label_slot_cache[lkey]), 0, candidates.size() - 1)
			slot_order.erase(prev_slot)
			slot_order.push_front(prev_slot)
		var chosen := Vector2.ZERO
		var chosen_slot := 0
		var found := false
		for si in slot_order:
			var cand: Vector2 = candidates[si]
			var cx := clampf(cand.x, 8.0, maxf(8.0, sz.x - box_w - 8.0))
			var cy := clampf(cand.y, 8.0, maxf(8.0, sz.y - box_h - 8.0))
			var crect := Rect2(cx, cy, box_w, box_h)
			var hits := false
			for prev in placed:
				if crect.intersects(prev.grow(3.0)):
					hits = true
					break
			if not hits:
				chosen = Vector2(cx, cy)
				chosen_slot = si
				found = true
				break
		if not found:
			# Gracefully shed low-priority cluttered labels instead of overlapping or shrinking unreadable text
			if prio >= 2:
				continue
			chosen = Vector2(clampf(pt.x + 15.0, 8.0, maxf(8.0, sz.x - box_w - 8.0)), clampf(pt.y - box_h * 0.5, 8.0, maxf(8.0, sz.y - box_h - 8.0)))
			var rect_f := Rect2(chosen.x, chosen.y, box_w, box_h)
			for _pass in range(8):
				var hit := false
				for prev in placed:
					if rect_f.intersects(prev.grow(3.0)):
						rect_f.position.y = clampf(prev.end.y + 4.0, 8.0, maxf(8.0, sz.y - box_h - 8.0))
						hit = true
						break
				if not hit:
					break
			chosen = rect_f.position
			chosen_slot = 0
		_label_slot_cache[lkey] = chosen_slot
		# Damp tiny screen-space jitter on moving tracks while snapping immediately on camera jumps
		if _label_pos_cache.has(lkey) and not _orbit_dragging and not _pan_dragging:
			var prev_pos: Vector2 = _label_pos_cache[lkey]
			var step_px := prev_pos.distance_to(chosen)
			if step_px > 0.5 and step_px < 48.0:
				var lerped := prev_pos.lerp(chosen, 0.38)
				var lrect := Rect2(lerped.x, lerped.y, box_w, box_h)
				var lhit := false
				for prev in placed:
					if lrect.intersects(prev.grow(2.0)):
						lhit = true
						break
				if not lhit:
					chosen = lerped
		_label_pos_cache[lkey] = chosen
		var rect := Rect2(chosen.x, chosen.y, box_w, box_h)
		placed.push_back(rect)
		var anchor_x := rect.position.x if pt.x <= rect.position.x else rect.end.x
		var anchor_y := clampf(pt.y, rect.position.y + 3.0, rect.end.y - 3.0)
		ctrl.draw_line(pt, Vector2(anchor_x, anchor_y), Color(col.r, col.g, col.b, 0.55), 1.2, true)
		ctrl.draw_rect(rect, Color(0.022, 0.036, 0.068, 0.94), true)
		var border_c: Color = lbl.get("border_col", col) if bool(lbl.get("framed", false)) else Color(col.r, col.g, col.b, 0.36)
		ctrl.draw_rect(rect, border_c, false, 1.3 if bool(lbl.get("framed", false)) else 1.0)
		var baseline_y := rect.position.y + (rect.size.y - _mono.get_height(font_sz)) * 0.5 + _mono.get_ascent(font_sz)
		ctrl.draw_string(_mono, Vector2(rect.position.x + pad_x, baseline_y), txt, HORIZONTAL_ALIGNMENT_LEFT, -1, font_sz, col)
	if _label_slot_cache.size() > 64:
		for ok in _label_slot_cache.keys():
			if not seen_keys.has(ok):
				_label_slot_cache.erase(ok)
				_label_pos_cache.erase(ok)

	# 5. Off-screen directional edge chevrons for threats, flares, and selected contacts
	var ctr := sz * 0.5
	var pad := 22.0
	for off in _overlay_offscreen:
		var p3: Vector3 = off["pos3"]
		var behind := _cam.is_position_behind(p3)
		var p2 := _cam.unproject_position(p3)
		var pt := Vector2(p2.x * sx, p2.y * sy)
		if not behind and pt.x >= pad and pt.x <= sz.x - pad and pt.y >= pad and pt.y <= sz.y - pad:
			continue
		var dir2 := (ctr - pt) if behind else (pt - ctr)
		if dir2.length_squared() < 0.01:
			dir2 = Vector2.UP
		dir2 = dir2.normalized()
		var t_x := ((sz.x - pad - ctr.x) / dir2.x) if dir2.x > 0.001 else (((pad - ctr.x) / dir2.x) if dir2.x < -0.001 else 1e6)
		var t_y := ((sz.y - pad - ctr.y) / dir2.y) if dir2.y > 0.001 else (((pad - ctr.y) / dir2.y) if dir2.y < -0.001 else 1e6)
		var edge_pt := ctr + dir2 * minf(t_x, t_y)
		var perp := Vector2(-dir2.y, dir2.x)
		var col: Color = off["color"]
		var tip := edge_pt + dir2 * 6.0
		ctrl.draw_polyline(PackedVector2Array([tip - dir2 * 8.0 + perp * 5.0, tip, tip - dir2 * 8.0 - perp * 5.0]), col, 2.0, true)

	# 6. Top-right Sensor / Link state banners (Degraded, Stale, Disconnected)
	var banner_y := 12.0
	if disconnected:
		banner_y = _draw_state_banner(ctrl, sz, banner_y, "⚠ LINK DISCONNECTED · DISPLAY FROZEN", ExpanseTokens.color(palette_mode, "alert_red"))
	elif telemetry_stale:
		banner_y = _draw_state_banner(ctrl, sz, banner_y, "⚠ TELEMETRY STALE · LAST KNOWN", ExpanseTokens.color(palette_mode, "danger"))
	var sens_online := bool(_last_snapshot.get("sensors_online", true))
	var sens_hp := float(_last_snapshot.get("sensor_health", 1.0))
	if not _last_snapshot.is_empty() and (not sens_online or sens_hp < 0.72):
		var stxt := "⚠ SENSORS OFFLINE · NO LIVE TRACKS" if not sens_online else "⚠ SENSORS DEGRADED (%.0f%%) · UNCERTAINTY ELEVATED" % (sens_hp * 100.0)
		_draw_state_banner(ctrl, sz, banner_y, stxt, ExpanseTokens.color(palette_mode, "accent_amber"))


func _draw_state_banner(ctrl: Control, sz: Vector2, y: float, text: String, col: Color) -> float:
	var bsz := clampi(roundi(12.0 * clampf(ui_font_scale, 0.9, 1.35)), 11, 16)
	var bw := _mono.get_string_size(text, HORIZONTAL_ALIGNMENT_LEFT, -1, bsz).x + 18.0
	var bh := float(bsz) + 10.0
	var rect := Rect2(maxf(10.0, sz.x - bw - 12.0), y, bw, bh)
	ctrl.draw_rect(rect, Color(0.06, 0.02, 0.03, 0.95), true)
	ctrl.draw_rect(rect, col, false, 1.5)
	var by := rect.position.y + (bh - _mono.get_height(bsz)) * 0.5 + _mono.get_ascent(bsz)
	ctrl.draw_string(_mono, Vector2(rect.position.x + 9.0, by), text, HORIZONTAL_ALIGNMENT_LEFT, -1, bsz, col)
	return rect.end.y + 6.0


static func _fmt_dist(m: float) -> String:
	if m >= 1000.0:
		return "%.1f km" % (m / 1000.0)
	return "%.0f m" % m


static func _draw_elevation_stem(im: ImmediateMesh, pos: Vector3, col: Color, mk_r: float) -> void:
	var foot := Vector3(pos.x, 0.0, pos.z)
	if pos.y > 4.0:
		_im_seg(im, pos, foot, Color(col.r, col.g, col.b, 0.72))
		_im_plane_triangle(im, foot, mk_r * 0.65, true, col)
	elif pos.y < -4.0:
		_im_dashed_seg(im, pos, foot, Color(col.r, col.g, col.b, 0.72), maxi(4, int(clampf(absf(pos.y) / maxf(12.0, mk_r * 0.8), 4.0, 18.0))))
		_im_plane_triangle(im, foot, mk_r * 0.65, false, col)


static func _im_plane_triangle(im: ImmediateMesh, c: Vector3, r: float, pointing_up: bool, col: Color) -> void:
	var dir := -1.0 if pointing_up else 1.0
	var p0 := c + Vector3(0.0, 0.5, dir * r)
	var p1 := c + Vector3(-r * 0.866, 0.5, -dir * r * 0.5)
	var p2 := c + Vector3(r * 0.866, 0.5, -dir * r * 0.5)
	_im_seg(im, p0, p1, col)
	_im_seg(im, p1, p2, col)
	_im_seg(im, p2, p0, col)


static func _im_ring(im: ImmediateMesh, c: Vector3, r: float, col: Color, segs: int = 32, xy_plane: bool = false) -> void:
	for i in range(segs):
		var a0 := (float(i) / float(segs)) * TAU
		var a1 := (float(i + 1) / float(segs)) * TAU
		var p0 := c + (Vector3(cos(a0) * r, sin(a0) * r, 0.0) if xy_plane else Vector3(cos(a0) * r, 0.0, sin(a0) * r))
		var p1 := c + (Vector3(cos(a1) * r, sin(a1) * r, 0.0) if xy_plane else Vector3(cos(a1) * r, 0.0, sin(a1) * r))
		_im_seg(im, p0, p1, col)


static func _im_dashed_ring(im: ImmediateMesh, c: Vector3, r: float, col: Color, segs: int = 28) -> void:
	for i in range(0, segs, 2):
		var a0 := (float(i) / float(segs)) * TAU
		var a1 := (float(i + 1) / float(segs)) * TAU
		_im_seg(im, c + Vector3(cos(a0) * r, 0.0, sin(a0) * r), c + Vector3(cos(a1) * r, 0.0, sin(a1) * r), col)


static func _im_dashed_seg(im: ImmediateMesh, a: Vector3, b: Vector3, col: Color, dashes: int = 12) -> void:
	var n := maxi(2, dashes)
	for i in range(0, n, 2):
		var f0 := float(i) / float(n)
		var f1 := minf(1.0, float(i + 1) / float(n))
		_im_seg(im, a.lerp(b, f0), a.lerp(b, f1), col)


static func _im_seg(im: ImmediateMesh, a: Vector3, b: Vector3, col: Color) -> void:
	im.surface_set_color(col)
	im.surface_add_vertex(a)
	im.surface_add_vertex(b)


static func _im_arrow(im: ImmediateMesh, a: Vector3, b: Vector3, col: Color, head_len: float) -> void:
	_im_seg(im, a, b, col)
	var d := b - a
	var l := d.length()
	if l < 1.0:
		return
	var dir := d / l
	var up_ref := Vector3.UP if absf(dir.dot(Vector3.UP)) < 0.92 else Vector3.RIGHT
	var side := dir.cross(up_ref).normalized()
	var up := side.cross(dir).normalized()
	var base := b - dir * minf(head_len, l * 0.35)
	var r := head_len * 0.40
	for off in [side * r, -side * r, up * r, -up * r]:
		_im_seg(im, b, base + off, col)


static func _im_arc(im: ImmediateMesh, origin: Vector3, center_dir: Vector3, right_dir: Vector3, radius: float, half_rad: float, col: Color, segs: int = 12) -> void:
	var prev := origin + (center_dir * cos(-half_rad) + right_dir * sin(-half_rad)) * radius
	for i in range(1, segs + 1):
		var a := lerpf(-half_rad, half_rad, float(i) / float(segs))
		var nxt := origin + (center_dir * cos(a) + right_dir * sin(a)) * radius
		_im_seg(im, prev, nxt, col)
		prev = nxt


static func _im_bearing_wedge(im: ImmediateMesh, origin: Vector3, center_dir: Vector3, r_in: float, r_out: float, half_rad: float, col: Color) -> void:
	var right_w := center_dir.cross(Vector3.UP)
	if right_w.length_squared() < 0.001:
		right_w = Vector3.RIGHT
	else:
		right_w = right_w.normalized()
	var segs := 10
	for i in range(segs):
		var a0 := lerpf(-half_rad, half_rad, float(i) / float(segs))
		var a1 := lerpf(-half_rad, half_rad, float(i + 1) / float(segs))
		var d0 := (center_dir * cos(a0) + right_w * sin(a0)).normalized()
		var d1 := (center_dir * cos(a1) + right_w * sin(a1)).normalized()
		var p00 := origin + d0 * r_in
		var p01 := origin + d0 * r_out
		var p10 := origin + d1 * r_in
		var p11 := origin + d1 * r_out
		var col_far := Color(col.r, col.g, col.b, col.a * 0.35)
		im.surface_set_color(col)
		im.surface_add_vertex(p00)
		im.surface_set_color(col_far)
		im.surface_add_vertex(p01)
		im.surface_set_color(col_far)
		im.surface_add_vertex(p11)
		im.surface_set_color(col)
		im.surface_add_vertex(p00)
		im.surface_set_color(col_far)
		im.surface_add_vertex(p11)
		im.surface_set_color(col)
		im.surface_add_vertex(p10)


func get_3d_screen_pos(key: String) -> Dictionary:
	## Project a 3D tactical object ("own", track_id, flare_id, or "flare") into local 2D coordinates.
	if _cam == null or _viewport == null or size.x < 40.0 or size.y < 40.0:
		return {"ok": false}
	var vp_sz := Vector2(_viewport.size)
	if vp_sz.x < 1.0 or vp_sz.y < 1.0:
		return {"ok": false}
	var k := key.strip_edges()
	var p3 := Vector3.ZERO
	var found := false
	var lbl := k
	if k == "own":
		p3 = _own_ship_pivot.position if _own_ship_pivot != null else Vector3.ZERO
		found = true
		lbl = "OWN SHIP"
	elif _pickable_targets.has(k):
		p3 = _pickable_targets[k] as Vector3
		found = true
		lbl = ReadoutLabels.contact_name(k).to_upper()
	elif _pickable_last_known.has(k):
		p3 = _pickable_last_known[k] as Vector3
		found = true
		lbl = ReadoutLabels.contact_name(k).to_upper()
	else:
		for fl in _pickable_flares:
			if fl is Dictionary:
				var fid := str((fl as Dictionary).get("id", ""))
				if fid == k or k == "flare" or k == "flare_first":
					var pa: Vector3 = (fl as Dictionary).get("a", Vector3.ZERO) as Vector3
					var pb: Vector3 = (fl as Dictionary).get("b", Vector3.ZERO) as Vector3
					p3 = pa.lerp(pb, 0.55)
					found = true
					lbl = "HEAT FLARE"
					break
	if not found:
		return {"ok": false}
	if _cam.is_position_behind(p3):
		return {"ok": false}
	var p2 := _cam.unproject_position(p3)
	var pt := Vector2(p2.x * (size.x / vp_sz.x), p2.y * (size.y / vp_sz.y))
	var in_view := pt.x >= 16.0 and pt.x <= size.x - 16.0 and pt.y >= 16.0 and pt.y <= size.y - 16.0
	return {"ok": in_view, "pos": pt, "label": lbl}


static func _im_disc_ring(im: ImmediateMesh, c: Vector3, r_in: float, r_out: float, col: Color, segs: int = 48) -> void:
	for i in range(segs):
		var a0 := (float(i) / float(segs)) * TAU
		var a1 := (float(i + 1) / float(segs)) * TAU
		var p00 := c + Vector3(cos(a0) * r_in, 0.0, sin(a0) * r_in)
		var p01 := c + Vector3(cos(a0) * r_out, 0.0, sin(a0) * r_out)
		var p10 := c + Vector3(cos(a1) * r_in, 0.0, sin(a1) * r_in)
		var p11 := c + Vector3(cos(a1) * r_out, 0.0, sin(a1) * r_out)
		im.surface_set_color(col)
		im.surface_add_vertex(p00)
		im.surface_add_vertex(p01)
		im.surface_add_vertex(p11)
		im.surface_add_vertex(p00)
		im.surface_add_vertex(p11)
		im.surface_add_vertex(p10)
