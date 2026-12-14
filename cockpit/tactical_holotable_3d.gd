extends Control
## Sprint 47 (ADR-051): Unified High-Resolution Interactive 3D CIC Tactical Holotable.
## Consolidates Helm spatial plotting, Ops sensor holomap, Command fleet C2 table, and
## Fullscreen CIC Tactical Plot onto one palette-synced, GPU-paced 3D navigation display.

const Frame = preload("res://frame.gd")
const ExpanseTheme = preload("res://theme/expanse_theme.gd")
const ExpanseTokens = preload("res://theme/expanse_tokens.gd")
const ReadoutLabels = preload("res://readout_labels.gd")

const ZOOM_STEPS := [0.0, 1_000.0, 5_000.0, 25_000.0, 100_000.0, 250_000.0]
const VIEW_MODES := ["ISO", "TOP", "SIDE"]
const FRAME_MODES := ["SHIP-REL", "TGT-REL", "INERTIAL"]
const MIN_ZOOM_M := 250.0
const MAX_ZOOM_M := 250_000.0
const WORLD_RADIUS := 3.4
const DOCKED_UPDATE_USEC := 33_333  # 30 Hz GPU pacing when docked

signal target_picked(target_id: String)
signal contact_picked(target_id: String)
signal coord_picked(sim_pos: Vector3, add_waypoint: bool)
signal frame_changed(frame_name: String)
signal view_changed(view_name: String)
signal zoom_changed(range_m: float, is_auto: bool)
signal expand_requested

var station_preset := "HELM"  # "HELM" | "OPS" | "TACTICAL" | "COMMAND" | "FULLSCREEN"
var palette_mode := "DEFAULT"
var is_fullscreen := false
var show_vectors := true
var show_cpa := true
var show_sensors := true

var zoom_idx := 0
var auto_scale := true
var smooth_zoom_m := 5_000.0
var view_idx := 0
var frame_idx := 0
var selected_target_id := ""
var ui_font_scale := 1.0
var telemetry_stale := false

var _viewport_box: SubViewportContainer
var _viewport: SubViewport
var _cam: Camera3D
var _root3d: Node3D
var _grid_mesh: MeshInstance3D
var _ship_pivot: Node3D
var _ship_wire: MeshInstance3D
var _ship_core: MeshInstance3D
var _ir_halo: MeshInstance3D
var _ir_halo_mat: StandardMaterial3D
var _lines_mesh: MeshInstance3D
var _dynamic_root: Node3D
var _overlay: Control
var _hud_lbl: Label
var _mono: Font

var _cam_yaw := 0.58
var _cam_pitch := 0.56
var _cam_dist := 7.35
var _goal_yaw := 0.58
var _goal_pitch := 0.56
var _goal_dist := 7.35
var _custom_cam := false
var _dragging := false
var _press_pos := Vector2.ZERO
var _drag_dist := 0.0

var _last_snapshot: Dictionary = {}
var _last_ship_pos_sim := Vector3.ZERO
var _last_origin_g := Vector3.ZERO
var _last_scale_w := 1.0
var _last_max_range := 5_000.0
var _last_vp_update_usec := 0
var _visible_cnt := 0
var pin_count := 0
var threat_count := 0
var pdc_ring_drawn := false
var _pickable_targets: Dictionary = {}  # id -> Vector3 in 3D table coords
var _track_pts3d: Dictionary = {}       # alias for OpsMap3D test parity
var _wake_history_sim: Array[Vector3] = []
var _wake_last_tick := -999
var _inertial_anchor_sim := Vector3.ZERO
var _inertial_anchor_valid := false
var _overlay_labels: Array[Dictionary] = []
var _overlay_rim_chevrons: Array[Dictionary] = []
var _overlay_select_pos3 := Vector3.ZERO
var _overlay_select_active := false
var _overlay_select_col := Color.WHITE
var _hull_id := ""
var _last_sig := ""


class _HoloOverlay extends Control:
	var owner_holo: Control

	func _draw() -> void:
		if owner_holo != null and owner_holo.has_method("_draw_2d_overlay"):
			owner_holo._draw_2d_overlay(self)


func _ready() -> void:
	if custom_minimum_size == Vector2.ZERO:
		custom_minimum_size = Vector2(278, 152)
	focus_mode = Control.FOCUS_NONE
	mouse_filter = Control.MOUSE_FILTER_STOP
	_mono = ExpanseTheme.mono_font()

	_viewport_box = SubViewportContainer.new()
	_viewport_box.stretch = true
	_viewport_box.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_viewport_box.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	add_child(_viewport_box)

	_viewport = SubViewport.new()
	_viewport.own_world_3d = true
	_viewport.transparent_bg = false
	_viewport.render_target_update_mode = SubViewport.UPDATE_ONCE
	_viewport.size = Vector2i(int(maxf(278.0, custom_minimum_size.x)), int(maxf(152.0, custom_minimum_size.y)))
	if (is_fullscreen or station_preset == "TACTICAL") and DisplayServer.get_name() != "headless":
		_viewport.msaa_3d = Viewport.MSAA_2X
	_viewport_box.add_child(_viewport)

	var env_node := WorldEnvironment.new()
	var env := Environment.new()
	env.background_mode = Environment.BG_COLOR
	env.background_color = Color(0.012, 0.022, 0.045, 1.0)
	env_node.environment = env
	_viewport.add_child(env_node)

	_cam = Camera3D.new()
	_cam.fov = 42.0
	_cam.near = 0.05
	_cam.far = 60.0
	_viewport.add_child(_cam)
	_apply_camera_view(true)

	_root3d = Node3D.new()
	_viewport.add_child(_root3d)

	_grid_mesh = MeshInstance3D.new()
	_root3d.add_child(_grid_mesh)

	_ship_pivot = Node3D.new()
	_root3d.add_child(_ship_pivot)
	_ship_core = MeshInstance3D.new()
	_ship_pivot.add_child(_ship_core)
	_ship_wire = MeshInstance3D.new()
	_ship_pivot.add_child(_ship_wire)

	var halo_mesh := SphereMesh.new()
	halo_mesh.radius = 1.0
	halo_mesh.height = 2.0
	_ir_halo = MeshInstance3D.new()
	_ir_halo.mesh = halo_mesh
	_ir_halo_mat = StandardMaterial3D.new()
	_ir_halo_mat.albedo_color = Color(1.0, 0.68, 0.42, 0.14)
	_ir_halo_mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	_ir_halo_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	_ir_halo.material_override = _ir_halo_mat
	_ir_halo.visible = false
	_root3d.add_child(_ir_halo)

	_lines_mesh = MeshInstance3D.new()
	_root3d.add_child(_lines_mesh)

	_dynamic_root = Node3D.new()
	_root3d.add_child(_dynamic_root)

	_overlay = _HoloOverlay.new()
	_overlay.owner_holo = self
	_overlay.clip_contents = true
	_overlay.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_overlay.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	add_child(_overlay)

	_hud_lbl = Label.new()
	_hud_lbl.position = Vector2(7, 4)
	_hud_lbl.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_hud_lbl.add_theme_font_size_override("font_size", 10)
	_hud_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_teal"))
	_hud_lbl.text = "HOLOTABLE · AUTO · ISO · SHIP-REL"
	_hud_lbl.visible = not is_fullscreen
	add_child(_hud_lbl)

	_rebuild_grid_mesh()
	_rebuild_own_ship_hull("corvette_escort")
	set_process(true)


func configure_preset(preset: String, fullscreen_mode: bool = false) -> void:
	station_preset = preset.to_upper()
	is_fullscreen = fullscreen_mode
	show_sensors = station_preset in ["OPS", "TACTICAL", "FULLSCREEN", "COMMAND"]
	if station_preset == "OPS":
		auto_scale = false
		zoom_idx = 1  # Matches OpsMap3D 0=5km, 1=25km (default), 2=100km contract
		smooth_zoom_m = 25_000.0
	elif station_preset in ["TACTICAL", "COMMAND"]:
		auto_scale = true
	if _hud_lbl != null:
		_hud_lbl.visible = not is_fullscreen
	if _viewport != null and DisplayServer.get_name() != "headless":
		_viewport.msaa_3d = Viewport.MSAA_2X if (is_fullscreen or station_preset == "TACTICAL") else Viewport.MSAA_DISABLED
	_last_sig = ""
	if not _last_snapshot.is_empty():
		update_plot(_last_snapshot, selected_target_id)


func set_palette_mode(mode: String) -> void:
	palette_mode = ExpanseTokens.normalize_mode(mode)
	if _hud_lbl != null:
		_hud_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_teal"))
	_rebuild_grid_mesh()
	var hid := _hull_id if not _hull_id.is_empty() else "corvette_escort"
	_hull_id = ""
	_rebuild_own_ship_hull(hid)
	_last_sig = ""
	if not _last_snapshot.is_empty():
		update_plot(_last_snapshot, selected_target_id)


func set_ui_scale(scale_val: float) -> void:
	ui_font_scale = clampf(scale_val, 0.85, 1.45)
	if _hud_lbl != null:
		_hud_lbl.add_theme_font_size_override("font_size", clampi(roundi(10.0 * ui_font_scale), 10, 14))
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
		_rebuild_grid_mesh()
		_last_sig = ""
		if not _last_snapshot.is_empty():
			update_plot(_last_snapshot, selected_target_id)
		frame_changed.emit(FRAME_MODES[frame_idx])
	return FRAME_MODES[frame_idx]


func cycle_reference_frame() -> String:
	return set_reference_frame(FRAME_MODES[(frame_idx + 1) % FRAME_MODES.size()])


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
		_apply_camera_view(immediate)
		_refresh_hud_label(_last_max_range)
		if _overlay != null:
			_overlay.queue_redraw()
		view_changed.emit(VIEW_MODES[view_idx])
	return VIEW_MODES[view_idx]


func cycle_view() -> String:
	view_idx = (view_idx + 1) % VIEW_MODES.size()
	_custom_cam = false
	_apply_camera_view(true)  # Snap immediately so synchronous pick_at() tests match projected view
	_refresh_hud_label(_last_max_range)
	if not _last_snapshot.is_empty():
		_last_sig = ""
		update_plot(_last_snapshot, selected_target_id)
	view_changed.emit(VIEW_MODES[view_idx])
	return VIEW_MODES[view_idx]


func cycle_zoom() -> float:
	if station_preset == "OPS":
		# Preserve OpsMap3D 0=5km -> 1=25km -> 2=100km index contract
		var ops_steps := [5_000.0, 25_000.0, 100_000.0]
		zoom_idx = (zoom_idx + 1) % ops_steps.size()
		auto_scale = false
		smooth_zoom_m = ops_steps[zoom_idx]
	else:
		zoom_idx = (zoom_idx + 1) % ZOOM_STEPS.size()
		if zoom_idx == 0:
			auto_scale = true
		else:
			auto_scale = false
			smooth_zoom_m = ZOOM_STEPS[zoom_idx]
	_last_sig = ""
	if not _last_snapshot.is_empty():
		update_plot(_last_snapshot, selected_target_id)
	zoom_changed.emit(_last_max_range, auto_scale)
	return ZOOM_STEPS[zoom_idx] if station_preset != "OPS" else smooth_zoom_m


func zoom_smooth(wheel_delta: float) -> float:
	if auto_scale:
		smooth_zoom_m = clampf(_last_max_range, MIN_ZOOM_M, MAX_ZOOM_M)
		auto_scale = false
	smooth_zoom_m = clampf(smooth_zoom_m * exp(-wheel_delta * 0.14), MIN_ZOOM_M, MAX_ZOOM_M)
	zoom_idx = 1
	_last_sig = ""
	if not _last_snapshot.is_empty():
		update_plot(_last_snapshot, selected_target_id)
	zoom_changed.emit(smooth_zoom_m, false)
	return smooth_zoom_m


func set_auto_zoom() -> void:
	auto_scale = true
	zoom_idx = 0
	_last_sig = ""
	if not _last_snapshot.is_empty():
		update_plot(_last_snapshot, selected_target_id)
	zoom_changed.emit(_last_max_range, true)


func set_layer(layer_name: String, enabled: bool) -> void:
	match layer_name:
		"vectors":
			show_vectors = enabled
		"cpa":
			show_cpa = enabled
		"sensors":
			show_sensors = enabled
	_last_sig = ""
	if not _last_snapshot.is_empty():
		update_plot(_last_snapshot, selected_target_id)


func _process(delta: float) -> void:
	if _cam == null:
		return
	var diff := absf(_cam_yaw - _goal_yaw) + absf(_cam_pitch - _goal_pitch) + absf(_cam_dist - _goal_dist)
	if diff > 0.001:
		var k := clampf(delta * 10.0, 0.0, 1.0)
		_cam_yaw = lerpf(_cam_yaw, _goal_yaw, k)
		_cam_pitch = lerpf(_cam_pitch, _goal_pitch, k)
		_cam_dist = lerpf(_cam_dist, _goal_dist, k)
		_sync_camera_transform()
		if _viewport != null:
			_viewport.render_target_update_mode = SubViewport.UPDATE_ONCE
		if _overlay != null:
			_overlay.queue_redraw()


func _apply_camera_view(immediate: bool = false) -> void:
	if _cam == null:
		return
	var mode: String = VIEW_MODES[view_idx]
	if mode == "TOP":
		_goal_yaw = 0.0
		_goal_pitch = 1.48
		_goal_dist = 7.4 if is_fullscreen else 8.4
	elif mode == "SIDE":
		_goal_yaw = 0.0
		_goal_pitch = 0.06
		_goal_dist = 7.2 if is_fullscreen else 8.2
	else:
		_goal_yaw = 0.58
		_goal_pitch = 0.54
		_goal_dist = 6.15 if is_fullscreen else 7.35
	if immediate:
		_cam_yaw = _goal_yaw
		_cam_pitch = _goal_pitch
		_cam_dist = _goal_dist
		_sync_camera_transform()
		if _viewport != null:
			_viewport.render_target_update_mode = SubViewport.UPDATE_ONCE


func _sync_camera_transform() -> void:
	if _cam == null:
		return
	var cp := cos(_cam_pitch)
	var eye := Vector3(sin(_cam_yaw) * cp, sin(_cam_pitch), cos(_cam_yaw) * cp) * _cam_dist
	var up := Vector3(0.0, 0.0, -1.0) if _cam_pitch > 1.42 else Vector3.UP
	_cam.look_at_from_position(eye, Vector3.ZERO, up)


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
				_custom_cam = false
				_apply_camera_view(false)
				accept_event()
			elif mb.pressed:
				_dragging = true
				_press_pos = mb.position
				_drag_dist = 0.0
			else:
				var was_click := _dragging and _drag_dist < 6.0
				_dragging = false
				if was_click:
					pick_at(mb.position, mb.shift_pressed)
			accept_event()
		elif mb.button_index == MOUSE_BUTTON_RIGHT and mb.pressed:
			pick_at(mb.position, true)
			accept_event()
	elif event is InputEventMouseMotion:
		var mm := event as InputEventMouseMotion
		if _dragging or (mm.button_mask & MOUSE_BUTTON_MASK_LEFT) != 0:
			_drag_dist += mm.relative.length()
			if _drag_dist >= 4.0:
				_custom_cam = true
				_cam_yaw -= mm.relative.x * 0.011
				_cam_pitch = clampf(_cam_pitch + mm.relative.y * 0.011, -1.35, 1.45)
				_goal_yaw = _cam_yaw
				_goal_pitch = _cam_pitch
				_sync_camera_transform()
				if _viewport != null:
					_viewport.render_target_update_mode = SubViewport.UPDATE_ONCE
				_refresh_hud_label(_last_max_range)
				if _overlay != null:
					_overlay.queue_redraw()
				view_changed.emit("ORBIT")
			accept_event()


func pick_at(local_pos: Vector2, add_waypoint: bool = false) -> Dictionary:
	if _cam == null or _viewport == null:
		return {}
	var vp_sz := Vector2(_viewport.size)
	var vp_pos := local_pos
	if size.x > 1.0 and size.y > 1.0:
		vp_pos = Vector2(local_pos.x * vp_sz.x / size.x, local_pos.y * vp_sz.y / size.y)
	if not add_waypoint and not _pickable_targets.is_empty():
		var best_id := ""
		var best_dist := 24.0
		for tid in _pickable_targets:
			var p3: Vector3 = _pickable_targets[tid]
			if _cam.is_position_behind(p3):
				continue
			var proj := _cam.unproject_position(p3)
			var d := proj.distance_to(vp_pos)
			if d < best_dist:
				best_dist = d
				best_id = str(tid)
		if not best_id.is_empty():
			selected_target_id = best_id
			target_picked.emit(best_id)
			contact_picked.emit(best_id)
			return {"kind": "target", "target_id": best_id}
	var ro := _cam.project_ray_origin(vp_pos)
	var rd := _cam.project_ray_normal(vp_pos)
	if absf(rd.y) > 0.0001 and _last_scale_w > 1e-8:
		var t := -ro.y / rd.y
		if t > 0.0:
			var hit_g := ro + rd * t
			if hit_g.length() > WORLD_RADIUS:
				hit_g = hit_g.normalized() * WORLD_RADIUS
			var world_g := _last_origin_g + hit_g / _last_scale_w
			var sim_p := Frame.to_sim(world_g)
			var snapped := Vector3(snappedf(sim_p.x, 10.0), snappedf(sim_p.y, 10.0), snappedf(sim_p.z, 10.0))
			coord_picked.emit(snapped, add_waypoint)
			return {"kind": "coord", "position_m": snapped, "add_waypoint": add_waypoint}
	return {}


func update_map(snapshot: Dictionary, target_id: String = "") -> void:
	update_plot(snapshot, target_id)


func update_plot(snapshot: Dictionary, target_id: String = "") -> void:
	_last_snapshot = snapshot
	selected_target_id = target_id
	if _ship_pivot == null or _dynamic_root == null:
		return

	var hid := str(snapshot.get("hull_id", "corvette_escort"))
	if hid != _hull_id:
		_rebuild_own_ship_hull(hid)

	var pc_v: Variant = snapshot.get("plotted_course")
	var pc_sig := ""
	if pc_v is Dictionary:
		var pc_d: Dictionary = pc_v
		pc_sig = "%s/%s/%s/%d" % [
			str(pc_d.get("active", false)),
			str(pc_d.get("hazard_body", "")),
			str(pc_d.get("leg_index", 0)),
			(pc_d.get("via_waypoints_m", []) as Array).size() if pc_d.get("via_waypoints_m") is Array else 0,
		]
	var ping_ticks := int(snapshot.get("sensor_ping_ticks", 0))
	var pins_v: Variant = snapshot.get("cic_pins", [])
	var pins_sig := ""
	if pins_v is Array:
		for pv in (pins_v as Array):
			if pv is Dictionary:
				pins_sig += str(pv.get("id", "")) + str(pv.get("kind", "")) + ","
	telemetry_stale = bool(snapshot.get("_telemetry_stale", false))
	var sig := "%s/%s/%d/%d/%d/%.0f/%s/%s/%s/%d/%s/%s/%s" % [
		str(snapshot.get("epoch", "")),
		str(snapshot.get("ship_id", "")),
		int(snapshot.get("revision", -1)),
		view_idx,
		frame_idx,
		smooth_zoom_m if not auto_scale else -1.0,
		str(_custom_cam),
		str(show_vectors) + str(show_cpa) + str(show_sensors),
		palette_mode,
		ping_ticks / 4 if ping_ticks > 0 else 0,
		selected_target_id + "|" + pc_sig,
		pins_sig,
		str(telemetry_stale),
	]
	if sig == _last_sig:
		return
	if not is_visible_in_tree() and DisplayServer.get_name() != "headless":
		return
	var now_us_gate := Time.get_ticks_usec()
	if not is_fullscreen and not _last_sig.is_empty() and (now_us_gate - _last_vp_update_usec) < DOCKED_UPDATE_USEC and DisplayServer.get_name() != "headless":
		return
	_last_sig = sig

	var pos_arr: Array = snapshot.get("position_m", [0.0, 0.0, 0.0])
	_last_ship_pos_sim = Vector3(float(pos_arr[0]), float(pos_arr[1]), float(pos_arr[2])) if pos_arr.size() == 3 else Vector3.ZERO
	var vel_arr: Array = snapshot.get("velocity_mps", [0.0, 0.0, 0.0])
	var ship_vel_sim := Vector3(float(vel_arr[0]), float(vel_arr[1]), float(vel_arr[2])) if vel_arr.size() == 3 else Vector3.ZERO
	var sp_g := Frame.to_godot(_last_ship_pos_sim)
	var sv_g := Frame.to_godot(ship_vel_sim)

	# Maintain dotted historical wake trail (24 samples, ~1 sample every 15 ticks)
	var cur_tick := int(snapshot.get("tick", 0))
	if cur_tick < _wake_last_tick:
		_wake_history_sim.clear()
		_wake_last_tick = -999
	if cur_tick - _wake_last_tick >= 12 or _wake_history_sim.is_empty():
		_wake_last_tick = cur_tick
		_wake_history_sim.push_back(_last_ship_pos_sim)
		if _wake_history_sim.size() > 24:
			_wake_history_sim.pop_front()

	# Resolve reference-frame origin & reference velocity
	var frame_name: String = FRAME_MODES[frame_idx]
	var origin_sim := _last_ship_pos_sim
	var ref_vel_sim := Vector3.ZERO
	if frame_name == "TGT-REL":
		var t_info := _resolve_target_state(snapshot)
		if t_info.has("pos"):
			origin_sim = t_info["pos"]
			ref_vel_sim = t_info.get("vel", Vector3.ZERO)
	elif frame_name == "INERTIAL":
		if not _inertial_anchor_valid:
			_inertial_anchor_sim = _last_ship_pos_sim
			_inertial_anchor_valid = true
		origin_sim = _inertial_anchor_sim
		ref_vel_sim = Vector3.ZERO

	_last_origin_g = Frame.to_godot(origin_sim)
	var max_range := _resolve_range_scale(snapshot, _last_origin_g)
	_last_max_range = max_range
	var scale_w := (WORLD_RADIUS - 0.15) / maxf(1.0, max_range)
	_last_scale_w = scale_w

	# Place & orient own-ship holographic wireframe
	var ship_local := (sp_g - _last_origin_g) * scale_w
	if ship_local.length() > WORLD_RADIUS:
		ship_local = ship_local.normalized() * WORLD_RADIUS
	_ship_pivot.position = ship_local
	var q_arr: Array = snapshot.get("q", [1.0, 0.0, 0.0, 0.0])
	var q_g := Quaternion.IDENTITY
	if q_arr.size() == 4:
		q_g = Frame.orientation_to_godot(Frame.wire_orientation(q_arr)).normalized()
	_ship_pivot.quaternion = q_g
	var ship_vis_scale := 0.64 if is_fullscreen else 0.58
	_ship_pivot.scale = Vector3.ONE * ship_vis_scale

	# Ops IR emission halo (restrained alpha so own ship & nearby contacts remain crisp)
	if show_sensors and station_preset == "OPS":
		var ir_kw := float(snapshot.get("ir_signature_kw", 12.0))
		var halo_r := clampf(0.35 + (ir_kw / 52.0), 0.35, 1.95)
		_ir_halo.visible = true
		_ir_halo.position = ship_local
		_ir_halo.scale = Vector3.ONE * halo_r
		_ir_halo_mat.albedo_color = ExpanseTokens.color(palette_mode, "accent_amber", 0.075)
	else:
		_ir_halo.visible = false

	# Clear previous dynamic 3D meshes & overlay metadata
	for child in _dynamic_root.get_children():
		child.queue_free()
	_pickable_targets.clear()
	_track_pts3d.clear()
	_overlay_labels.clear()
	_overlay_rim_chevrons.clear()
	_overlay_select_active = false

	# Batch all 3D vectors, elevation stems, wake trail, braking curve, and CPA corridors into one ImmediateMesh!
	var im := ImmediateMesh.new()
	var lmat := StandardMaterial3D.new()
	lmat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	lmat.vertex_color_use_as_albedo = true
	lmat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	im.surface_begin(Mesh.PRIMITIVE_LINES, lmat)

	var col_nose := ExpanseTokens.symbol_color(palette_mode, "nose")
	var col_pro := ExpanseTokens.symbol_color(palette_mode, "prograde")
	var col_ret := ExpanseTokens.symbol_color(palette_mode, "retrograde")
	var col_thr := ExpanseTokens.symbol_color(palette_mode, "thrust")
	var col_tgt := ExpanseTokens.symbol_color(palette_mode, "target")
	var col_cmd := ExpanseTokens.symbol_color(palette_mode, "command")
	var col_cpa := ExpanseTokens.symbol_color(palette_mode, "cpa_risk")
	var col_nrm := ExpanseTokens.symbol_color(palette_mode, "normal")

	# Own-ship unmistakable base anchor ring on the reference plane (distinct shape & weight)
	var own_ring_c := ExpanseTokens.color(palette_mode, "accent_teal", 0.85)
	_im_ring(im, Vector3(ship_local.x, 0.0, ship_local.z), 0.34 if is_fullscreen else 0.38, own_ring_c, 28)
	_im_ring(im, Vector3(ship_local.x, 0.0, ship_local.z), 0.24 if is_fullscreen else 0.27, Color(col_nose.r, col_nose.g, col_nose.b, 0.55), 20)

	# Own-ship vertical elevation stem when in TGT-REL or INERTIAL frame and off-plane
	if frame_name != "SHIP-REL" and absf(ship_local.y) > 0.04:
		_draw_elevation_stem(im, ship_local, col_pro)

	# 1. Own-ship NOSE, VELOCITY, THRUST & WAKE vectors
	if show_vectors:
		var nose_dir := (q_g * Vector3.FORWARD).normalized()
		var nose_tip := ship_local + nose_dir * (1.02 if is_fullscreen else 0.78)
		_im_arrow(im, ship_local + nose_dir * 0.28, nose_tip, col_nose, 0.11)

		var v_disp_sim := ship_vel_sim - ref_vel_sim
		var v_disp_g := Frame.to_godot(v_disp_sim)
		var spd := v_disp_sim.length()
		var has_vel_lbl := false
		if spd >= 0.4:
			var v_dir := v_disp_g.normalized()
			var v_len := clampf(0.55 + log(1.0 + spd) * 0.28, 0.55, 2.05)
			var v_tip := ship_local + v_dir * v_len
			_im_arrow(im, ship_local + v_dir * 0.18, v_tip, col_pro, 0.14)
			if is_fullscreen:
				has_vel_lbl = true
				_overlay_labels.push_back({"pos3": v_tip, "text": "VEL %.0f m/s" % spd, "color": col_pro, "priority": 1})

		# Restrained dotted historical wake trail (last 14 samples, soft alpha)
		var wake_n := _wake_history_sim.size()
		if wake_n >= 2:
			var w_start := maxi(0, wake_n - 14)
			for wi in range(w_start, wake_n - 1):
				if wi % 2 == 1:
					continue
				var wa := (Frame.to_godot(_wake_history_sim[wi]) - _last_origin_g) * scale_w
				var wb := (Frame.to_godot(_wake_history_sim[wi + 1]) - _last_origin_g) * scale_w
				if wa.length() <= WORLD_RADIUS and wb.length() <= WORLD_RADIUS:
					var fade := float(wi - w_start + 1) / float(maxi(1, wake_n - w_start))
					_im_seg(im, wa, wb, Color(col_pro.r, col_pro.g, col_pro.b, 0.08 + 0.26 * fade))

		# Live main drive thrust arrow
		var deliv := clampf(float(snapshot.get("delivered", 0.0)), 0.0, 1.0)
		if deliv >= 0.02:
			var aft_dir := (q_g * Vector3.BACK).normalized()
			var t_len := lerpf(0.35, 1.12, deliv)
			var t_tip := ship_local + aft_dir * (0.30 + t_len)
			_im_arrow(im, ship_local + aft_dir * 0.26, t_tip, col_thr, 0.12)
			if is_fullscreen:
				_overlay_labels.push_back({"pos3": t_tip, "text": "DRIVE %.0f%%" % [deliv * 100.0], "color": col_thr, "priority": 2})

		# Authoritative Python braking stopping point & braking arc
		var has_stop_lbl := false
		var ng_v: Variant = snapshot.get("nav_guidance")
		if ng_v is Dictionary:
			var ng: Dictionary = ng_v
			var sp_m: Variant = ng.get("stop_point_m")
			var d_stop_v: Variant = ng.get("d_stop_m")
			if sp_m is Array and (sp_m as Array).size() == 3 and d_stop_v != null and float(d_stop_v) > 5.0:
				var stop_sim := Vector3(float(sp_m[0]), float(sp_m[1]), float(sp_m[2]))
				var stop_local := (Frame.to_godot(stop_sim) - _last_origin_g) * scale_w
				if stop_local.length() > WORLD_RADIUS:
					stop_local = stop_local.normalized() * WORLD_RADIUS
				var b_state := str(ng.get("brake_state", "COAST"))
				var stop_col := col_cpa if b_state == "OVERSHOOT" else col_thr
				var seg_n := 8
				var prev_pt := ship_local
				for si in range(1, seg_n + 1):
					var f := float(si) / float(seg_n)
					var next_pt := ship_local.lerp(stop_local, f)
					var c_seg := col_pro.lerp(stop_col, f)
					_im_seg(im, prev_pt, next_pt, Color(c_seg.r, c_seg.g, c_seg.b, 0.78))
					prev_pt = next_pt
				_im_ring(im, stop_local, 0.16, stop_col, 18)
				if absf(stop_local.y) > 0.04:
					_draw_elevation_stem(im, stop_local, stop_col)
				if is_fullscreen:
					has_stop_lbl = true
					var ds_txt := "STOP PT · %s" % _fmt_dist(float(d_stop_v))
					_overlay_labels.push_back({"pos3": stop_local + Vector3(0.0, 0.14, 0.0), "text": ds_txt, "color": stop_col, "priority": 1})

		if is_fullscreen and not has_vel_lbl and not has_stop_lbl:
			_overlay_labels.push_back({"pos3": nose_tip, "text": "OWN NOSE", "color": col_nose, "priority": 2})

	# 2. Primary Beacon (skip duplicate label if beacon already appears as an active track)
	var tracks: Dictionary = snapshot.get("tracks", {})
	var bp: Variant = snapshot.get("beacon_position_m")
	var bid := str(snapshot.get("beacon_id", ""))
	if bp is Array and (bp as Array).size() == 3:
		var b_sim := Vector3(float(bp[0]), float(bp[1]), float(bp[2]))
		var b_local := (Frame.to_godot(b_sim) - _last_origin_g) * scale_w
		var b_off := b_local.length() > WORLD_RADIUS
		var b_clamped := b_local.normalized() * WORLD_RADIUS if b_off else b_local
		var b_name := ReadoutLabels.contact_name(bid)
		if not bid.is_empty():
			_pickable_targets[bid] = b_clamped
			_track_pts3d[bid] = b_clamped
		if b_off:
			_overlay_rim_chevrons.push_back({"pos3": b_clamped, "dir3": b_local.normalized(), "color": col_tgt, "tag": b_name})
		elif not (not bid.is_empty() and tracks.has(bid) and not bool((tracks[bid] as Dictionary).get("lost", false))):
			_draw_elevation_stem(im, b_local, col_tgt)
			_im_diamond(im, b_local, 0.14, col_tgt)
			if is_fullscreen and not bid.is_empty():
				var b_alt := b_sim.z - _last_ship_pos_sim.z
				var alt_tag := " · %+.0fm" % b_alt if absf(b_alt) >= 5.0 else ""
				_overlay_labels.push_back({"pos3": b_local + Vector3(0.0, 0.14, 0.0), "text": "%s%s" % [b_name, alt_tag], "color": col_tgt, "priority": 2})

	# 3. Visible Contacts (Non-colour state grammar: Selected brackets, Coarse dashed ring, Bearing dashed ray, Stale tag)
	var visible_cnt := 0
	var secondary_lbl_cnt := 0
	var max_secondary_lbls := 4 if is_fullscreen else 0
	for tid in tracks:
		var tr: Dictionary = tracks[tid]
		var disp_name := ReadoutLabels.contact_name(tid)
		if bool(tr.get("bearing_only", false)) and tr.get("bearing_unit") is Array and (tr.bearing_unit as Array).size() == 3:
			var bu: Array = tr.bearing_unit
			var b_dir := Frame.to_godot(Vector3(float(bu[0]), float(bu[1]), float(bu[2]))).normalized()
			var bcol := col_ret if (tr.get("hostile", false) or str(tr.get("emission_band", "")) == "TORCH") else col_tgt
			var rim_p := b_dir * WORLD_RADIUS
			_im_dashed_seg(im, ship_local, rim_p, Color(bcol.r, bcol.g, bcol.b, 0.56), 14)
			_overlay_rim_chevrons.push_back({"pos3": rim_p, "dir3": b_dir, "color": bcol, "tag": "%s [BRG]" % disp_name})
			if is_fullscreen or str(tid) == selected_target_id:
				var sel_pfx := "▶ " if str(tid) == selected_target_id else ""
				var st_tag := " [STALE]" if telemetry_stale else ""
				_overlay_labels.push_back({
					"pos3": rim_p * 0.86,
					"text": "%s%s [BRG]%s" % [sel_pfx, disp_name, st_tag],
					"color": bcol,
					"priority": 0 if str(tid) == selected_target_id else 2,
				})
			continue
		if tr.get("lost", false) or not (tr.get("position_m") is Array):
			continue
		visible_cnt += 1
		var tp_a: Array = tr.position_m
		var t_sim := Vector3(float(tp_a[0]), float(tp_a[1]), float(tp_a[2]))
		var rp := (Frame.to_godot(t_sim) - _last_origin_g) * scale_w
		var off_scale := rp.length() > WORLD_RADIUS
		var rp_clamped := rp.normalized() * WORLD_RADIUS if off_scale else rp
		_pickable_targets[str(tid)] = rp_clamped
		_track_pts3d[str(tid)] = rp_clamped

		var is_sel := (str(tid) == selected_target_id)
		var is_hostile := bool(tr.get("hostile", false))
		var is_gate := (str(tr.get("kind", "")) == "gate")
		var is_coarse := str(tr.get("lock_quality", "LOCKED")).to_upper() == "COARSE"
		var is_occ := bool(tr.get("occluded", false))
		var c_col := col_nose if is_sel else (col_ret if is_hostile else (col_nrm if is_gate else (col_pro if str(tr.get("kind", "")) == "ship" else col_tgt)))

		if off_scale:
			_overlay_rim_chevrons.push_back({"pos3": rp_clamped, "dir3": rp.normalized(), "color": c_col, "tag": disp_name})
		else:
			_draw_elevation_stem(im, rp, c_col)
			_im_diamond(im, rp, 0.19 if is_sel else 0.12, c_col)
			if is_sel:
				_im_diamond(im, rp, 0.12, col_nose)
				_im_ring(im, rp, 0.29, col_nose, 24)
				_overlay_select_pos3 = rp
				_overlay_select_active = true
				_overlay_select_col = col_ret if is_hostile else col_nose
			if is_coarse or is_occ or telemetry_stale:
				_im_dashed_ring(im, rp, 0.26, col_tgt if is_coarse else c_col, 24)
			if is_gate:
				_im_ring(im, rp, 0.18, col_nrm, 16)
			# Contact velocity vector stub (in active reference frame)
			if show_vectors and tr.get("velocity_mps") is Array and (tr.velocity_mps as Array).size() == 3:
				var tv_a: Array = tr.velocity_mps
				var tv_sim := Vector3(float(tv_a[0]), float(tv_a[1]), float(tv_a[2])) - ref_vel_sim
				if frame_name == "SHIP-REL":
					tv_sim = Vector3(float(tv_a[0]), float(tv_a[1]), float(tv_a[2])) - ship_vel_sim
				if tv_sim.length() >= 0.8:
					var tv_g := Frame.to_godot(tv_sim)
					var tv_len := clampf(0.24 + log(1.0 + tv_sim.length()) * 0.14, 0.24, 0.95)
					_im_arrow(im, rp, rp + tv_g.normalized() * tv_len, Color(c_col.r, c_col.g, c_col.b, 0.85), 0.08)
			var show_lbl := is_sel or (is_fullscreen and secondary_lbl_cnt < max_secondary_lbls)
			if show_lbl:
				if not is_sel:
					secondary_lbl_cnt += 1
				var rel_alt := t_sim.z - _last_ship_pos_sim.z
				var alt_s := (" · %+.0fm" % rel_alt) if absf(rel_alt) >= 5.0 else ""
				var state_s := " [STALE]" if telemetry_stale else (" [OCC]" if is_occ else (" [COARSE]" if is_coarse else ""))
				var pfx := "▶ " if is_sel else ""
				_overlay_labels.push_back({
					"pos3": rp + Vector3(0.0, 0.19 if is_sel else 0.16, 0.0),
					"text": "%s%s%s%s" % [pfx, disp_name, alt_s, state_s],
					"color": col_nose if is_sel else c_col,
					"priority": 0 if is_sel else 2,
					"framed": is_sel,
					"border_col": col_ret if (is_sel and is_hostile) else col_nose,
				})

	# 4. Crimson CPA Collision Risk Envelopes (from authoritative Python nav_guidance.cpa_threats)
	var ng_cpa: Variant = snapshot.get("nav_guidance")
	if show_cpa and ng_cpa is Dictionary and ng_cpa.get("cpa_threats") is Array:
		for th in (ng_cpa.get("cpa_threats") as Array):
			if not (th is Dictionary):
				continue
			var risk := str(th.get("risk", "LOW"))
			if risk not in ["CRITICAL", "CAUTION"]:
				continue
			var cpos_v: Variant = th.get("cpa_pos_m")
			if not (cpos_v is Array and (cpos_v as Array).size() == 3):
				continue
			var cpos_sim := Vector3(float(cpos_v[0]), float(cpos_v[1]), float(cpos_v[2]))
			var cpos_local := (Frame.to_godot(cpos_sim) - _last_origin_g) * scale_w
			if cpos_local.length() > WORLD_RADIUS:
				cpos_local = cpos_local.normalized() * WORLD_RADIUS
			var rcol := col_cpa if risk == "CRITICAL" else col_tgt
			# Double-outlined CPA collision diamond + converging lines
			_im_diamond(im, cpos_local, 0.22, rcol)
			_im_diamond(im, cpos_local, 0.14, rcol)
			_im_seg(im, ship_local, cpos_local, Color(rcol.r, rcol.g, rcol.b, 0.55))
			var th_id := str(th.get("id", ""))
			if _pickable_targets.has(th_id):
				_im_seg(im, _pickable_targets[th_id], cpos_local, Color(rcol.r, rcol.g, rcol.b, 0.72))
			if is_fullscreen or risk == "CRITICAL":
				var cpa_txt := "[! CPA %.0fm · T-%.0fs]" % [float(th.get("cpa_m", 0.0)), float(th.get("t_cpa_s", 0.0))] if risk == "CRITICAL" else "CPA %.0fm · T-%.0fs" % [float(th.get("cpa_m", 0.0)), float(th.get("t_cpa_s", 0.0))]
				_overlay_labels.push_back({
					"pos3": cpos_local + Vector3(0.0, 0.24, 0.0),
					"text": cpa_txt,
					"color": rcol,
					"priority": 0 if risk == "CRITICAL" else 1,
					"framed": risk == "CRITICAL",
					"border_col": rcol,
				})

	# 4b. Sprint 75: 900 m PDC Intercept Envelope, Incoming Threats, Outbound Salvos & Fire-Control Lock Ring
	var pdc_mode := str(snapshot.get("pdc_mode", "HOLD")).to_upper()
	var pdc_blind := bool(snapshot.get("pdc_blind_arc", false))
	var threats_v: Variant = snapshot.get("threats")
	var threats_arr: Array = threats_v if threats_v is Array else []
	pdc_ring_drawn = false
	var pdc_r := 900.0 * scale_w
	if (pdc_mode != "HOLD" or not threats_arr.is_empty()) and pdc_r >= 0.14 and pdc_r <= WORLD_RADIUS * 1.05:
		var pdc_col := Color(col_cpa.r, col_cpa.g, col_cpa.b, 0.85) if pdc_blind else Color(col_pro.r, col_pro.g, col_pro.b, 0.42)
		if pdc_blind:
			_im_dashed_ring(im, ship_local, pdc_r, pdc_col, 32)
		else:
			_im_ring(im, ship_local, pdc_r, pdc_col, 36)
		pdc_ring_drawn = true

	var rendered_threats := 0
	for ti in range(threats_arr.size()):
		var th_item: Variant = threats_arr[ti]
		if not (th_item is Dictionary):
			continue
		var thd: Dictionary = th_item
		var tpos_v: Variant = thd.get("position_m")
		if not (tpos_v is Array and (tpos_v as Array).size() == 3):
			continue
		var tp_a: Array = tpos_v
		var t_sim := Vector3(float(tp_a[0]), float(tp_a[1]), float(tp_a[2]))
		var tg := (Frame.to_godot(t_sim) - _last_origin_g) * scale_w
		if tg.length() > WORLD_RADIUS:
			tg = tg.normalized() * WORLD_RADIUS
		var is_prio := bool(thd.get("priority", false))
		var t_col := Color("ff3b30") if is_prio else col_cpa
		_draw_elevation_stem(im, tg, t_col)
		_im_diamond(im, tg, 0.16 if is_prio else 0.13, t_col)
		_im_diamond(im, tg, 0.09, Color("fff1b9"))
		_im_seg(im, tg, ship_local, Color(t_col.r, t_col.g, t_col.b, 0.65 if is_prio else 0.42))
		rendered_threats += 1
		if (is_fullscreen and (ti < 3 or is_prio)) or (not is_fullscreen and ti == 0):
			var kind_tag := "MSL" if str(thd.get("kind", "")) == "missile" else "TRP"
			var tti_v: Variant = thd.get("tti_s")
			var tti_s := "T-%.1fs" % float(tti_v) if tti_v != null else "%.0fm" % float(thd.get("range_m", 0.0))
			var prio_s := " [PRI]" if is_prio else ""
			_overlay_labels.push_back({
				"pos3": tg + Vector3(0.0, 0.18 if is_fullscreen else -0.20, 0.0),
				"text": "%s %s%s" % [kind_tag, tti_s, prio_s],
				"color": t_col,
				"priority": 0,
				"framed": is_prio or ti == 0,
				"border_col": t_col,
			})
	threat_count = rendered_threats

	# Outbound friendly salvos (positions beyond incoming threat count)
	var salvos_v: Variant = snapshot.get("salvos")
	if salvos_v is Array:
		var s_arr: Array = salvos_v
		for si in range(threats_arr.size(), s_arr.size()):
			var sp_v: Variant = s_arr[si]
			if sp_v is Array and (sp_v as Array).size() == 3:
				var sp_a: Array = sp_v
				var sg := (Frame.to_godot(Vector3(float(sp_a[0]), float(sp_a[1]), float(sp_a[2]))) - _last_origin_g) * scale_w
				if sg.length() <= WORLD_RADIUS:
					_draw_elevation_stem(im, sg, col_tgt)
					_im_diamond(im, sg, 0.11, col_tgt)

	# Fire-control target lock ring
	var fc_v: Variant = snapshot.get("fire_control")
	if fc_v is Dictionary:
		var fc_d: Dictionary = fc_v
		var fc_tid := str(fc_d.get("target_id", ""))
		var fc_st := str(fc_d.get("state", "IDLE")).to_upper()
		if not fc_tid.is_empty() and _pickable_targets.has(fc_tid) and fc_st != "IDLE":
			var fc_pos: Vector3 = _pickable_targets[fc_tid]
			if fc_st == "LOCKED":
				_im_ring(im, fc_pos, 0.24, col_cmd, 24)
				_im_ring(im, fc_pos, 0.30, col_cmd, 24)
			elif fc_st == "ACQUIRING":
				_im_ring(im, fc_pos, 0.26, col_tgt, 20)
			elif fc_st == "BROKEN":
				_im_dashed_ring(im, fc_pos, 0.28, col_cpa, 20)

	# 5. Active LIDAR Ping Expanding Sweep Ring
	if ping_ticks > 0:
		var prog := 1.0 - clampf(float(ping_ticks) / 180.0, 0.0, 1.0)
		var ping_r := lerpf(0.28, WORLD_RADIUS, prog)
		_im_ring(im, ship_local, ping_r, Color(col_pro.r, col_pro.g, col_pro.b, 0.85), 44)

	# 6. Gravity Bodies (Planetoid spheres + hazard rings)
	var hazard_body_id := str(pc_v.get("hazard_body", "")) if (pc_v is Dictionary and pc_v.get("hazard_body") != null) else ""
	var gravs: Variant = snapshot.get("gravity_sources", [])
	if gravs is Array:
		for g in gravs:
			if g is Dictionary and float(g.get("mu", 0.0)) > 0.0 and g.get("position_m") is Array:
				var gpa: Array = g.position_m
				if gpa.size() == 3:
					var gp := (Frame.to_godot(Vector3(float(gpa[0]), float(gpa[1]), float(gpa[2]))) - _last_origin_g) * scale_w
					if gp.length() <= 3.8:
						var is_haz := (not hazard_body_id.is_empty() and str(g.get("id", "")) == hazard_body_id)
						var r_vis := clampf(float(g.get("radius_m", 100.0)) * scale_w, 0.14, 2.0)
						var sm := SphereMesh.new()
						sm.radius = r_vis
						sm.height = r_vis * 2.0
						sm.radial_segments = 16
						sm.rings = 8
						var mi := MeshInstance3D.new()
						mi.mesh = sm
						mi.position = gp
						var gmat := StandardMaterial3D.new()
						gmat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
						gmat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
						gmat.albedo_color = Color(0.95, 0.42, 0.34, 0.55) if is_haz else Color(0.38, 0.54, 0.76, 0.48)
						mi.material_override = gmat
						_dynamic_root.add_child(mi)
						_im_ring(im, gp, r_vis * 1.12, col_ret if is_haz else col_pro, 28)

	# 7. Plotted Multi-Leg Course Waypoints & Flip Marker
	if pc_v is Dictionary:
		var pc: Dictionary = pc_v
		var vias: Variant = pc.get("via_waypoints_m")
		if vias is Array:
			for vi in range((vias as Array).size()):
				var vwp: Variant = (vias as Array)[vi]
				if vwp is Array and (vwp as Array).size() == 3:
					var vg_p := (Frame.to_godot(Vector3(float(vwp[0]), float(vwp[1]), float(vwp[2]))) - _last_origin_g) * scale_w
					if vg_p.length() <= 3.6:
						_draw_elevation_stem(im, vg_p, col_pro)
						_im_diamond(im, vg_p, 0.12, col_pro)
		var wps: Variant = pc.get("waypoints_m")
		if wps is Array and (wps as Array).size() >= 2:
			var active_c := bool(pc.get("active", false))
			var pts_g: Array[Vector3] = []
			for wp in (wps as Array):
				if wp is Array and (wp as Array).size() == 3:
					var vg := (Frame.to_godot(Vector3(float(wp[0]), float(wp[1]), float(wp[2]))) - _last_origin_g) * scale_w
					if vg.length() > WORLD_RADIUS + 0.1:
						vg = vg.normalized() * (WORLD_RADIUS + 0.1)
					pts_g.push_back(vg)
			for i in range(pts_g.size() - 1):
				var leg_col := col_ret if not hazard_body_id.is_empty() else (col_cmd if i < 4 else col_tgt)
				if not active_c:
					leg_col = Color(leg_col.r, leg_col.g, leg_col.b, 0.72)
				_im_seg(im, pts_g[i], pts_g[i + 1], leg_col)
			if not pts_g.is_empty():
				var dp := pts_g[pts_g.size() - 1]
				_draw_elevation_stem(im, dp, col_cmd)
				_im_ring(im, dp, 0.18, col_cmd, 20)
		var fp: Variant = pc.get("flip_point_m")
		if fp is Array and (fp as Array).size() == 3 and str(pc.get("arrival_mode", "RENDEZVOUS")) != "FLYBY":
			var fg := (Frame.to_godot(Vector3(float(fp[0]), float(fp[1]), float(fp[2]))) - _last_origin_g) * scale_w
			if fg.length() <= WORLD_RADIUS:
				_im_diamond(im, fg, 0.15, col_tgt)
				if is_fullscreen:
					_overlay_labels.push_back({"pos3": fg + Vector3(0.0, 0.14, 0.0), "text": "FLIP PT", "color": col_tgt})

	# 8. Squadron C2 Orders (Command & Helm C2 overlay)
	var self_sid := str(snapshot.get("ship_id", ""))
	var c2_all: Array = []
	for key_c2 in ["c2_pending_for_me", "c2_orders"]:
		var arr_v: Variant = snapshot.get(key_c2, [])
		if arr_v is Array:
			for co in (arr_v as Array):
				if co is Dictionary:
					if key_c2 == "c2_orders" and station_preset != "COMMAND":
						if str(co.get("target_ship", "")) != self_sid or str(co.get("status", "")) != "ACCEPTED":
							continue
					c2_all.push_back(co)
	var gold := Color("ffd166")
	for co in c2_all:
		var cp_v: Variant = co.get("position_m")
		if cp_v is Array and (cp_v as Array).size() == 3:
			var cp_a: Array = cp_v
			var cg := (Frame.to_godot(Vector3(float(cp_a[0]), float(cp_a[1]), float(cp_a[2]))) - _last_origin_g) * scale_w
			var cg_c := cg.normalized() * WORLD_RADIUS if cg.length() > WORLD_RADIUS else cg
			_im_seg(im, ship_local, cg_c, Color(gold.r, gold.g, gold.b, 0.80))
			_draw_elevation_stem(im, cg_c, gold)
			_im_diamond(im, cg_c, 0.16, gold)

	# 9. Shared Multi-Crew CIC Tactical Pins (ADR-055, synced across Godot + Web stations)
	var rendered_pins := 0
	var cic_pins_v: Variant = snapshot.get("cic_pins", [])
	if cic_pins_v is Array:
		for pv in (cic_pins_v as Array):
			if not (pv is Dictionary):
				continue
			var p_dict: Dictionary = pv
			var ppos_v: Variant = p_dict.get("position_m")
			if not (ppos_v is Array and (ppos_v as Array).size() == 3):
				continue
			var ppos_a: Array = ppos_v
			var p_sim := Vector3(float(ppos_a[0]), float(ppos_a[1]), float(ppos_a[2]))
			var pg := (Frame.to_godot(p_sim) - _last_origin_g) * scale_w
			var pg_c := pg.normalized() * WORLD_RADIUS if pg.length() > WORLD_RADIUS else pg
			var p_kind := str(p_dict.get("kind", "WAYPOINT")).to_upper()
			var p_col := col_ret if p_kind == "THREAT" else (
				col_tgt if p_kind == "BRAKE" else (col_nrm if p_kind == "RENDEZVOUS" else col_pro)
			)
			_draw_elevation_stem(im, pg_c, p_col)
			_im_diamond(im, pg_c, 0.18, p_col)
			_im_ring(im, pg_c, 0.24, Color(p_col.r, p_col.g, p_col.b, 0.72), 16)
			var p_lbl := str(p_dict.get("label", p_dict.get("id", "PIN"))).to_upper()
			var p_seat := str(p_dict.get("seat", "CIC")).to_upper()
			_overlay_labels.push_back({
				"pos3": pg_c + Vector3(0.0, 0.22, 0.0),
				"text": "[%s · %s]" % [p_lbl, p_seat],
				"color": p_col,
				"priority": 0,
				"framed": true,
				"border_col": p_col,
			})
			rendered_pins += 1
	pin_count = rendered_pins

	im.surface_end()
	_lines_mesh.mesh = im

	_visible_cnt = visible_cnt
	_last_snapshot["_plot_max_range"] = max_range
	_refresh_hud_label(max_range)

	# 30 Hz docked / 60 Hz fullscreen GPU SubViewport pacing
	var now_us := Time.get_ticks_usec()
	if is_fullscreen or (now_us - _last_vp_update_usec) >= DOCKED_UPDATE_USEC:
		_last_vp_update_usec = now_us
		_viewport.render_target_update_mode = SubViewport.UPDATE_ONCE
	if _overlay != null:
		_overlay.queue_redraw()


func _draw_2d_overlay(ctrl: Control) -> void:
	if _mono == null or _cam == null or _viewport == null:
		return
	var sz := ctrl.size
	if sz.x < 40.0 or sz.y < 40.0:
		return
	var vp_sz := Vector2(_viewport.size)
	if vp_sz.x < 1.0 or vp_sz.y < 1.0:
		return
	var sx := sz.x / vp_sz.x
	var sy := sz.y / vp_sz.y

	# Compass azimuth labels & range-ring scale ticks in Fullscreen mode
	if is_fullscreen:
		var muted := ExpanseTokens.color(palette_mode, "muted", 0.72)
		var north_c := ExpanseTokens.color(palette_mode, "accent_amber", 0.90)
		var az_sz := clampi(roundi(11.0 * clampf(ui_font_scale, 0.9, 1.35)), 10, 14)
		for deg in [0, 90, 180, 270]:
			var a := deg_to_rad(float(deg))
			var p3 := Vector3(sin(a) * (WORLD_RADIUS + 0.28), 0.0, -cos(a) * (WORLD_RADIUS + 0.28))
			if not _cam.is_position_behind(p3):
				var p2 := _cam.unproject_position(p3)
				var pt := Vector2(p2.x * sx, p2.y * sy)
				if pt.x >= 16.0 and pt.x <= sz.x - 28.0 and pt.y >= 14.0 and pt.y <= sz.y - 8.0:
					ctrl.draw_string(_mono, pt + Vector2(-13.0, 4.0), "%03d°" % deg, HORIZONTAL_ALIGNMENT_LEFT, -1, az_sz, north_c if deg == 0 else muted)
		# Dynamic concentric range-ring scale labels along 315° spoke
		var rng_sz := clampi(roundi(10.0 * clampf(ui_font_scale, 0.9, 1.35)), 9, 13)
		for frac in [0.647, 1.0]:
			var r_u: float = WORLD_RADIUS * float(frac)
			var rp3 := Vector3(-r_u * 0.707, 0.0, -r_u * 0.707)
			if not _cam.is_position_behind(rp3):
				var rp2 := _cam.unproject_position(rp3)
				var pt := Vector2(rp2.x * sx, rp2.y * sy)
				ctrl.draw_string(_mono, pt + Vector2(-16.0, -2.0), _fmt_dist(_last_max_range * float(frac)), HORIZONTAL_ALIGNMENT_LEFT, -1, rng_sz, muted)

	# Non-colour high-contrast 2D corner brackets around the selected contact
	if _overlay_select_active and not _cam.is_position_behind(_overlay_select_pos3):
		var sp2 := _cam.unproject_position(_overlay_select_pos3)
		var spt := Vector2(sp2.x * sx, sp2.y * sy)
		var br := 15.0 if is_fullscreen else 11.0
		var leg := 6.5 if is_fullscreen else 5.0
		var bcol := _overlay_select_col
		for cdir in [Vector2(-1, -1), Vector2(1, -1), Vector2(1, 1), Vector2(-1, 1)]:
			var cp: Vector2 = spt + cdir * br
			ctrl.draw_line(cp, cp - Vector2(cdir.x * leg, 0.0), bcol, 2.0, true)
			ctrl.draw_line(cp, cp - Vector2(0.0, cdir.y * leg), bcol, 2.0, true)

	# Off-screen / off-scale rim chevrons around the outer compass bezel
	for ch in _overlay_rim_chevrons:
		var p3: Vector3 = ch["pos3"]
		if _cam.is_position_behind(p3):
			continue
		var p2 := _cam.unproject_position(p3)
		var pt := Vector2(p2.x * sx, p2.y * sy)
		var ctr := sz * 0.5
		var d2 := (pt - ctr).normalized()
		if d2.length_squared() < 0.01:
			d2 = Vector2.UP
		var perp := Vector2(-d2.y, d2.x)
		var tip := pt + d2 * 6.0
		var col: Color = ch["color"]
		ctrl.draw_polyline(PackedVector2Array([tip - d2 * 7.0 + perp * 4.5, tip, tip - d2 * 7.0 - perp * 4.5]), col, 1.8, true)

	# Projected 2D MSDF telemetry callouts sorted by priority (selected / CPA / pins claim primary spots first)
	var font_sz := clampi(roundi((12.0 if is_fullscreen else 10.0) * clampf(ui_font_scale, 0.9, 1.30)), 10, 16)
	var sorted_lbls: Array[Dictionary] = _overlay_labels.duplicate()
	sorted_lbls.sort_custom(func(a: Dictionary, b: Dictionary) -> bool:
		return int(a.get("priority", 2)) < int(b.get("priority", 2))
	)
	var placed: Array[Rect2] = []
	var line_h := float(font_sz) + 6.0
	for lbl in sorted_lbls:
		var p3: Vector3 = lbl["pos3"]
		if _cam.is_position_behind(p3):
			continue
		var p2 := _cam.unproject_position(p3)
		var pt := Vector2(p2.x * sx, p2.y * sy)
		var txt := str(lbl["text"])
		var col: Color = lbl["color"]
		var tw := _mono.get_string_size(txt, HORIZONTAL_ALIGNMENT_LEFT, -1, font_sz).x
		var pad_x := 5.0
		var box_w := tw + pad_x * 2.0
		var box_h := line_h
		var candidates: Array[Vector2] = [
			Vector2(pt.x + 14.0, pt.y - box_h * 0.5),
			Vector2(pt.x - box_w - 14.0, pt.y - box_h * 0.5),
			Vector2(pt.x + 14.0, pt.y - box_h - 8.0),
			Vector2(pt.x + 14.0, pt.y + 8.0),
		]
		var chosen := Vector2(
			clampf(pt.x + 14.0, 6.0, maxf(6.0, sz.x - box_w - 6.0)),
			clampf(pt.y - box_h * 0.5, 6.0, maxf(6.0, sz.y - box_h - 6.0))
		)
		var found_clean := false
		for cand in candidates:
			var cx := clampf(cand.x, 6.0, maxf(6.0, sz.x - box_w - 6.0))
			var cy := clampf(cand.y, 6.0, maxf(6.0, sz.y - box_h - 6.0))
			var crect := Rect2(cx, cy, box_w, box_h)
			var hits := false
			for prev in placed:
				if crect.intersects(prev.grow(2.0)):
					hits = true
					break
			if not hits:
				chosen = Vector2(cx, cy)
				found_clean = true
				break
		var rect := Rect2(chosen.x, chosen.y, box_w, box_h)
		if not found_clean:
			for _pass in range(8):
				var hit := false
				for prev in placed:
					if rect.intersects(prev.grow(2.0)):
						rect.position.y = clampf(prev.end.y + 3.0, 6.0, maxf(6.0, sz.y - box_h - 6.0))
						hit = true
						break
				if not hit:
					break
		placed.push_back(rect)
		var anchor_x := rect.position.x if pt.x <= rect.position.x else rect.end.x
		var anchor_y := clampf(pt.y, rect.position.y + 2.0, rect.end.y - 2.0)
		if is_fullscreen or not found_clean or bool(lbl.get("framed", false)):
			ctrl.draw_line(pt, Vector2(anchor_x, anchor_y), Color(col.r, col.g, col.b, 0.52), 1.1, true)
		ctrl.draw_rect(rect, Color(0.015, 0.028, 0.056, 0.94), true)
		if bool(lbl.get("framed", false)):
			var bcol_f: Color = lbl.get("border_col", col)
			ctrl.draw_rect(rect, Color(bcol_f.r, bcol_f.g, bcol_f.b, 0.85), false, 1.2)
		var asc := _mono.get_ascent(font_sz)
		var baseline_y := rect.position.y + (rect.size.y - _mono.get_height(font_sz)) * 0.5 + asc
		ctrl.draw_string(_mono, Vector2(rect.position.x + pad_x, baseline_y), txt, HORIZONTAL_ALIGNMENT_LEFT, -1, font_sz, col)

	# Explicit stale-telemetry warning pill (never imply fresh certainty when link is stale)
	if telemetry_stale:
		var st_txt := "⚠ TELEMETRY STALE · LAST KNOWN"
		var st_sz := clampi(roundi(11.0 * clampf(ui_font_scale, 0.9, 1.3)), 10, 14)
		var st_w := _mono.get_string_size(st_txt, HORIZONTAL_ALIGNMENT_LEFT, -1, st_sz).x + 14.0
		var st_h := float(st_sz) + 8.0
		var st_rect := Rect2(maxf(8.0, sz.x - st_w - 8.0), 8.0, st_w, st_h)
		var warn_c := ExpanseTokens.color(palette_mode, "danger")
		ctrl.draw_rect(st_rect, Color(0.06, 0.02, 0.03, 0.94), true)
		ctrl.draw_rect(st_rect, warn_c, false, 1.4)
		ctrl.draw_string(_mono, Vector2(st_rect.position.x + 7.0, st_rect.position.y + st_h - 6.0), st_txt, HORIZONTAL_ALIGNMENT_LEFT, -1, st_sz, warn_c)


func _rebuild_grid_mesh() -> void:
	if _grid_mesh == null:
		return
	var im := ImmediateMesh.new()
	var mat := StandardMaterial3D.new()
	mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	mat.vertex_color_use_as_albedo = true
	mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	im.surface_begin(Mesh.PRIMITIVE_LINES, mat)

	# Quiet frame-coded grid so own ship, contacts and vectors visually lead
	var fname: String = FRAME_MODES[frame_idx]
	var base_tok := "accent_cyan" if fname == "SHIP-REL" else ("accent_amber" if fname == "TGT-REL" else "border_muted")
	var inner_ring_col := ExpanseTokens.color(palette_mode, base_tok, 0.18)
	var outer_ring_col := ExpanseTokens.color(palette_mode, base_tok, 0.30)
	var spoke_col := ExpanseTokens.color(palette_mode, base_tok, 0.09)
	var tick_col := ExpanseTokens.color(palette_mode, base_tok, 0.22)
	var north_col := ExpanseTokens.color(palette_mode, "accent_amber", 0.62)

	for rad in [1.0, 2.2, WORLD_RADIUS]:
		var is_outer: bool = rad >= WORLD_RADIUS - 0.1
		var segs := 64 if is_outer else 48
		_im_ring(im, Vector3.ZERO, rad, outer_ring_col if is_outer else inner_ring_col, segs)

	# 45-degree quiet radial spokes + 000° reference spoke + outer compass bezel ticks
	for deg in range(0, 360, 45):
		var a := deg_to_rad(float(deg))
		var d := Vector3(sin(a), 0.0, -cos(a))
		_im_seg(im, d * 0.42, d * WORLD_RADIUS, north_col if deg == 0 else spoke_col)
	for tdeg in range(0, 360, 10):
		var a := deg_to_rad(float(tdeg))
		var d := Vector3(sin(a), 0.0, -cos(a))
		var inner := WORLD_RADIUS - (0.14 if tdeg % 30 == 0 else 0.06)
		_im_seg(im, d * inner, d * WORLD_RADIUS, north_col if tdeg == 0 else tick_col)

	im.surface_end()
	_grid_mesh.mesh = im


func _rebuild_own_ship_hull(hull_id: String) -> void:
	_hull_id = hull_id
	if _ship_wire == null or _ship_core == null:
		return
	var wire_col := ExpanseTokens.color(palette_mode, "ink", 0.98)
	var accent_col := ExpanseTokens.color(palette_mode, "accent_teal", 0.98)
	var core_col := ExpanseTokens.color(palette_mode, "accent_cyan", 0.44)
	var bell_col := ExpanseTokens.symbol_color(palette_mode, "thrust")
	var w_s := 1.25 if hull_id in ["heavy_tug", "bastion_gunship"] else (0.78 if hull_id == "kestrel_recon" else 1.0)
	var l_s := 1.15 if hull_id == "bastion_gunship" else 1.0

	var core := BoxMesh.new()
	core.size = Vector3(0.34 * w_s, 0.22, 0.98 * l_s)
	_ship_core.mesh = core
	var cmat := StandardMaterial3D.new()
	cmat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	cmat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	cmat.albedo_color = core_col
	_ship_core.material_override = cmat

	var im := ImmediateMesh.new()
	var wmat := StandardMaterial3D.new()
	wmat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	wmat.vertex_color_use_as_albedo = true
	im.surface_begin(Mesh.PRIMITIVE_LINES, wmat)

	var sx := 0.22 * w_s
	var sy := 0.14
	var z_bow := -0.78 * l_s
	var z_mid := -0.16 * l_s
	var z_aft := 0.54 * l_s
	var bow := Vector3(0.0, 0.0, z_bow)
	var mid: Array[Vector3] = [Vector3(-sx, sy, z_mid), Vector3(sx, sy, z_mid), Vector3(sx, -sy, z_mid), Vector3(-sx, -sy, z_mid)]
	var aft: Array[Vector3] = [Vector3(-sx * 1.18, sy * 1.12, z_aft), Vector3(sx * 1.18, sy * 1.12, z_aft), Vector3(sx * 1.18, -sy * 1.12, z_aft), Vector3(-sx * 1.18, -sy * 1.12, z_aft)]
	for i in range(4):
		var ni := (i + 1) % 4
		_im_seg(im, bow, mid[i], wire_col)
		_im_seg(im, mid[i], mid[ni], accent_col)
		_im_seg(im, mid[i], aft[i], accent_col)
		_im_seg(im, aft[i], aft[ni], accent_col)
	# Crisp dorsal spine & forward bow chevron so own-ship silhouette and orientation pop immediately
	_im_seg(im, bow, Vector3(0.0, sy * 1.25, z_aft), wire_col)
	_im_seg(im, Vector3(0.0, 0.0, z_bow - 0.12), Vector3(-sx * 1.35, 0.0, z_mid + 0.06), wire_col)
	_im_seg(im, Vector3(0.0, 0.0, z_bow - 0.12), Vector3(sx * 1.35, 0.0, z_mid + 0.06), wire_col)
	for side_x in [-1.0, 1.0]:
		_im_seg(im, Vector3(side_x * sx, 0.0, z_mid + 0.14), Vector3(side_x * sx * 2.25, 0.0, z_aft - 0.06), wire_col)
		_im_seg(im, Vector3(side_x * sx * 2.25, 0.0, z_aft - 0.06), Vector3(side_x * sx * 1.18, 0.0, z_aft), accent_col)
	_im_ring(im, Vector3(0.0, 0.0, z_aft + 0.10), 0.15 * w_s, bell_col, 10, true)

	im.surface_end()
	_ship_wire.mesh = im


func _resolve_target_state(snapshot: Dictionary) -> Dictionary:
	var tracks: Dictionary = snapshot.get("tracks", {})
	if not selected_target_id.is_empty() and tracks.has(selected_target_id):
		var tr: Dictionary = tracks[selected_target_id]
		if not tr.get("lost", false) and tr.get("position_m") is Array:
			var tp: Array = tr.position_m
			var tv: Array = tr.get("velocity_mps", [0.0, 0.0, 0.0]) if tr.get("velocity_mps") is Array else [0.0, 0.0, 0.0]
			return {
				"pos": Vector3(float(tp[0]), float(tp[1]), float(tp[2])),
				"vel": Vector3(float(tv[0]), float(tv[1]), float(tv[2])),
			}
	var bp: Variant = snapshot.get("beacon_position_m")
	if bp is Array and (bp as Array).size() == 3:
		var bv: Variant = snapshot.get("beacon_velocity_mps", [0.0, 0.0, 0.0])
		var bva: Array = bv if (bv is Array and (bv as Array).size() == 3) else [0.0, 0.0, 0.0]
		return {
			"pos": Vector3(float(bp[0]), float(bp[1]), float(bp[2])),
			"vel": Vector3(float(bva[0]), float(bva[1]), float(bva[2])),
		}
	return {}


func _resolve_range_scale(snapshot: Dictionary, origin_g: Vector3) -> float:
	if not auto_scale:
		return clampf(smooth_zoom_m, MIN_ZOOM_M, MAX_ZOOM_M)
	var max_d := 750.0
	var sp_d := (Frame.to_godot(_last_ship_pos_sim) - origin_g).length()
	if sp_d > 10.0 and sp_d <= MAX_ZOOM_M:
		max_d = maxf(max_d, sp_d * 1.35)
	var bp: Variant = snapshot.get("beacon_position_m")
	if bp is Array and (bp as Array).size() == 3:
		var bd := (Frame.to_godot(Vector3(float(bp[0]), float(bp[1]), float(bp[2]))) - origin_g).length()
		if bd > 10.0 and bd <= MAX_ZOOM_M:
			max_d = maxf(max_d, bd * 1.25)
	var tracks: Dictionary = snapshot.get("tracks", {})
	for tid in tracks:
		var tr: Dictionary = tracks[tid]
		if not tr.get("lost", false) and not bool(tr.get("bearing_only", false)) and tr.get("position_m") is Array:
			var tp: Array = tr.position_m
			var td := (Frame.to_godot(Vector3(float(tp[0]), float(tp[1]), float(tp[2]))) - origin_g).length()
			if td > 10.0 and td <= MAX_ZOOM_M:
				max_d = maxf(max_d, td * 1.2)
	var pc: Variant = snapshot.get("plotted_course")
	if pc is Dictionary and pc.get("destination_m") is Array:
		var d: Array = pc.destination_m
		if d.size() == 3:
			var pd := (Frame.to_godot(Vector3(float(d[0]), float(d[1]), float(d[2]))) - origin_g).length()
			if pd > 10.0 and pd <= MAX_ZOOM_M:
				max_d = maxf(max_d, pd * 1.2)
	var cic_pins_s: Variant = snapshot.get("cic_pins", [])
	if cic_pins_s is Array:
		for pv in (cic_pins_s as Array):
			if pv is Dictionary and (pv as Dictionary).get("position_m") is Array:
				var pa: Array = (pv as Dictionary)["position_m"]
				if pa.size() == 3:
					var ppd := (Frame.to_godot(Vector3(float(pa[0]), float(pa[1]), float(pa[2]))) - origin_g).length()
					if ppd > 10.0 and ppd <= MAX_ZOOM_M:
						max_d = maxf(max_d, ppd * 1.2)
	return clampf(max_d, MIN_ZOOM_M, MAX_ZOOM_M)


func _refresh_hud_label(max_range: float) -> void:
	if _hud_lbl == null:
		return
	var r_txt := _fmt_dist(max_range)
	var z_tag := "AUTO " + r_txt if auto_scale else r_txt
	var v_tag: String = "ORB" if _custom_cam else str(VIEW_MODES[view_idx])
	var f_tag: String = str(FRAME_MODES[frame_idx])
	var pin_tag := " · PIN %d" % pin_count if pin_count > 0 else ""
	if station_preset == "COMMAND":
		var tot_s := ""
		var orders: Variant = _last_snapshot.get("c2_orders", [])
		if orders is Array:
			var cur_tick := int(_last_snapshot.get("tick", 0))
			for co in (orders as Array):
				if co is Dictionary and str(co.get("kind", "")) == "TOT_SALVO" and co.get("tot_tick") != null:
					var rem := maxf(0.0, float(int(co["tot_tick"]) - cur_tick) / 60.0)
					tot_s = " · TOT T-%.1fs" % rem
					break
		_hud_lbl.text = "C2 HOLO · %s · %s · %s%s%s" % [z_tag, v_tag, f_tag, tot_s, pin_tag]
	elif station_preset in ["OPS", "TACTICAL"]:
		var label := "TACTICAL HOLO" if station_preset == "TACTICAL" else "OPS HOLO"
		_hud_lbl.text = "%s · %s · %s · %s%s" % [label, z_tag, v_tag, f_tag, pin_tag]
	else:
		_hud_lbl.text = "HOLO %s · %s · %s · TRK %d%s" % [z_tag, v_tag, f_tag, _visible_cnt, pin_tag]


static func _fmt_dist(m: float) -> String:
	if m >= 1000.0:
		return "%.1fkm" % (m / 1000.0)
	return "%.0fm" % m


static func _draw_elevation_stem(im: ImmediateMesh, pos: Vector3, col: Color) -> void:
	# Unambiguous ADR-051 3D elevation grammar:
	# ABOVE plane (y > 0): SOLID downward stem + HOLLOW UPWARD triangle (△) on plane
	# BELOW plane (y < 0): DASHED upward stem + INVERTED triangle (▽) on plane
	var foot := Vector3(pos.x, 0.0, pos.z)
	if pos.y > 0.03:
		_im_seg(im, pos, foot, Color(col.r, col.g, col.b, 0.78))
		_im_plane_triangle(im, foot, 0.11, true, col)
	elif pos.y < -0.03:
		var steps := maxi(3, int(ceilf(absf(pos.y) / 0.14)))
		for si in range(steps):
			if si % 2 == 1:
				continue
			var f0 := float(si) / float(steps)
			var f1 := minf(1.0, float(si + 1) / float(steps))
			_im_seg(im, pos.lerp(foot, f0), pos.lerp(foot, f1), Color(col.r, col.g, col.b, 0.78))
		_im_plane_triangle(im, foot, 0.11, false, col)
	else:
		_im_ring(im, foot, 0.07, col, 10)


static func _im_plane_triangle(im: ImmediateMesh, c: Vector3, r: float, pointing_up: bool, col: Color) -> void:
	var dir := -1.0 if pointing_up else 1.0
	var p0 := c + Vector3(0.0, 0.005, dir * r)
	var p1 := c + Vector3(-r * 0.866, 0.005, -dir * r * 0.5)
	var p2 := c + Vector3(r * 0.866, 0.005, -dir * r * 0.5)
	_im_seg(im, p0, p1, col)
	_im_seg(im, p1, p2, col)
	_im_seg(im, p2, p0, col)


static func _im_diamond(im: ImmediateMesh, c: Vector3, r: float, col: Color) -> void:
	var pts: Array[Vector3] = [
		c + Vector3(0, r, 0), c + Vector3(r, 0, 0), c + Vector3(0, -r, 0), c + Vector3(-r, 0, 0),
		c + Vector3(0, 0, r), c + Vector3(0, 0, -r),
	]
	for idx in [[0, 1], [1, 2], [2, 3], [3, 0], [0, 4], [4, 2], [2, 5], [5, 0], [1, 4], [4, 3], [3, 5], [5, 1]]:
		_im_seg(im, pts[idx[0]], pts[idx[1]], col)


static func _im_ring(im: ImmediateMesh, c: Vector3, r: float, col: Color, segs: int = 24, xy_plane: bool = false) -> void:
	for i in range(segs):
		var a0 := (float(i) / float(segs)) * TAU
		var a1 := (float(i + 1) / float(segs)) * TAU
		var p0 := c + (Vector3(cos(a0) * r, sin(a0) * r, 0.0) if xy_plane else Vector3(cos(a0) * r, 0.0, sin(a0) * r))
		var p1 := c + (Vector3(cos(a1) * r, sin(a1) * r, 0.0) if xy_plane else Vector3(cos(a1) * r, 0.0, sin(a1) * r))
		_im_seg(im, p0, p1, col)


static func _im_dashed_ring(im: ImmediateMesh, c: Vector3, r: float, col: Color, segs: int = 24) -> void:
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
	if l < 0.01:
		return
	var dir := d / l
	var up_ref := Vector3.UP if absf(dir.dot(Vector3.UP)) < 0.92 else Vector3.RIGHT
	var side := dir.cross(up_ref).normalized()
	var up := side.cross(dir).normalized()
	var base := b - dir * minf(head_len, l * 0.45)
	var r := head_len * 0.40
	for off in [side * r, -side * r, up * r, -up * r]:
		_im_seg(im, b, base + off, col)
