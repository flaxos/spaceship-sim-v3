extends Control

const Frame = preload("res://frame.gd")

const ZOOM_STEPS := [0.0, 1_000.0, 5_000.0, 25_000.0, 100_000.0, 250_000.0]
const VIEW_MODES := ["ISO", "TOP", "SIDE"]

var zoom_idx := 0
var view_idx := 0
var selected_target_id := ""

var _viewport_box: SubViewportContainer
var _viewport: SubViewport
var _cam: Camera3D
var _root3d: Node3D
var _ship_arrow: MeshInstance3D
var _vel_arrow: Node3D
var _vel_shaft: MeshInstance3D
var _dynamic_root: Node3D
var _hud_lbl: Label
var _last_sig := ""


func _ready() -> void:
	custom_minimum_size = Vector2(276, 178)
	_viewport_box = SubViewportContainer.new()
	_viewport_box.stretch = true
	_viewport_box.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_viewport_box.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	add_child(_viewport_box)

	_viewport = SubViewport.new()
	_viewport.own_world_3d = true
	_viewport.transparent_bg = false
	_viewport.render_target_update_mode = SubViewport.UPDATE_WHEN_VISIBLE
	_viewport.size = Vector2i(276, 178)
	_viewport_box.add_child(_viewport)

	var env_node := WorldEnvironment.new()
	var env := Environment.new()
	env.background_mode = Environment.BG_COLOR
	env.background_color = Color(0.014, 0.024, 0.048)
	env_node.environment = env
	_viewport.add_child(env_node)

	_cam = Camera3D.new()
	_viewport.add_child(_cam)
	_apply_camera_view()

	_root3d = Node3D.new()
	_viewport.add_child(_root3d)

	# Concentric CIC holotable range rings
	for r in [1.1, 2.2, 3.3]:
		var ring := TorusMesh.new()
		ring.inner_radius = r - 0.022
		ring.outer_radius = r
		ring.rings = 40
		ring.ring_segments = 4
		_add_unshaded(_root3d, ring, Vector3.ZERO, Color(0.22, 0.36, 0.56, 0.68))

	# Crosshairs on ecliptic plane (+000° North/+X -> -Z in Godot highlighted teal)
	_add_unshaded_box(_root3d, Vector3(6.6, 0.015, 0.018), Vector3.ZERO, Color(0.20, 0.32, 0.50, 0.60))
	_add_unshaded_box(_root3d, Vector3(0.022, 0.015, 3.3), Vector3(0.0, 0.0, -1.65), Color("62f5a8"))
	_add_unshaded_box(_root3d, Vector3(0.018, 0.015, 3.3), Vector3(0.0, 0.0, 1.65), Color(0.20, 0.32, 0.50, 0.60))

	# Own ship vector cone
	var cone := CylinderMesh.new()
	cone.top_radius = 0.0
	cone.bottom_radius = 0.14
	cone.height = 0.36
	_ship_arrow = MeshInstance3D.new()
	_ship_arrow.mesh = cone
	var smat := StandardMaterial3D.new()
	smat.albedo_color = Color("8de4dd")
	smat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	_ship_arrow.material_override = smat
	_root3d.add_child(_ship_arrow)

	# Live ship velocity vector indicator
	_vel_arrow = Node3D.new()
	_root3d.add_child(_vel_arrow)
	_vel_shaft = _add_unshaded_box(_vel_arrow, Vector3(0.035, 0.035, 1.0), Vector3(0.0, 0.0, -0.5), Color("7ce8ff"))

	_dynamic_root = Node3D.new()
	_root3d.add_child(_dynamic_root)

	_hud_lbl = Label.new()
	_hud_lbl.position = Vector2(7, 5)
	_hud_lbl.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_hud_lbl.add_theme_font_size_override("font_size", 10)
	_hud_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	_hud_lbl.text = "SPATIAL PLOT · AUTO · ISO"
	add_child(_hud_lbl)


func cycle_zoom() -> float:
	zoom_idx = (zoom_idx + 1) % ZOOM_STEPS.size()
	_last_sig = ""
	return ZOOM_STEPS[zoom_idx]


func cycle_view() -> String:
	view_idx = (view_idx + 1) % VIEW_MODES.size()
	_last_sig = ""
	_apply_camera_view()
	return VIEW_MODES[view_idx]


func _apply_camera_view() -> void:
	if _cam == null:
		return
	var mode: String = VIEW_MODES[view_idx]
	if mode == "TOP":
		_cam.look_at_from_position(Vector3(0.0, 6.8, 0.02), Vector3.ZERO, Vector3.FORWARD)
	elif mode == "SIDE":
		_cam.look_at_from_position(Vector3(6.6, 0.65, 0.0), Vector3.ZERO, Vector3.UP)
	else:
		_cam.look_at_from_position(Vector3(3.4, 4.2, 4.9), Vector3.ZERO, Vector3.UP)


func update_plot(snapshot: Dictionary, sel_target: String = "") -> void:
	if snapshot.is_empty() or _dynamic_root == null:
		return
	if not sel_target.is_empty():
		selected_target_id = sel_target
	var sig := "%s/%s/%s/%d/%d" % [
		str(snapshot.get("epoch", "")),
		str(snapshot.get("ship_id", "")),
		str(snapshot.get("revision", -1)),
		zoom_idx,
		view_idx,
	] + "|" + selected_target_id + "|" + str(snapshot.get("plotted_course") != null)
	if sig == _last_sig:
		return
	_last_sig = sig

	var pos_arr: Array = snapshot.get("position_m", [0.0, 0.0, 0.0])
	var sp := Frame.to_godot(Vector3(float(pos_arr[0]), float(pos_arr[1]), float(pos_arr[2]))) if pos_arr.size() == 3 else Vector3.ZERO

	# Orient own ship cone
	var q_arr: Array = snapshot.get("q", [1.0, 0.0, 0.0, 0.0])
	if q_arr.size() == 4:
		var q_g := Frame.orientation_to_godot(Frame.wire_orientation(q_arr)).normalized()
		_ship_arrow.quaternion = q_g * Quaternion(Vector3.RIGHT, -PI / 2.0)

	# Velocity stem
	var vel_arr: Array = snapshot.get("velocity_mps", [0.0, 0.0, 0.0])
	if vel_arr.size() == 3 and _vel_arrow != null:
		var v_g := Frame.to_godot(Vector3(float(vel_arr[0]), float(vel_arr[1]), float(vel_arr[2])))
		var spd := v_g.length()
		if spd > 0.2:
			_vel_arrow.visible = true
			var dir := v_g / spd
			var q_v := Quaternion(Vector3.FORWARD, dir) if absf(dir.dot(Vector3.FORWARD)) < 0.999 else (Quaternion.IDENTITY if dir.z < 0.0 else Quaternion(Vector3.UP, PI))
			_vel_arrow.quaternion = q_v
			var vis_l := clampf(0.25 + spd * 0.025, 0.25, 1.8)
			_vel_shaft.scale = Vector3(1.0, 1.0, vis_l)
			_vel_shaft.position = Vector3(0.0, 0.0, -vis_l * 0.5)
		else:
			_vel_arrow.visible = false

	# Clear previous dynamic pips
	for child in _dynamic_root.get_children():
		child.queue_free()

	var max_range := _resolve_range_scale(snapshot, sp)
	var scale_w := 3.2 / max_range

	# Beacon pip + vertical stem to plane
	var bp: Variant = snapshot.get("beacon_position_m")
	if bp is Array and bp.size() == 3:
		var b_g := Frame.to_godot(Vector3(float(bp[0]), float(bp[1]), float(bp[2]))) - sp
		_draw_contact_stem(b_g * scale_w, Color("ffb275"), 0.17)

	# Visible tracks + elevation stems
	var tracks: Dictionary = snapshot.get("tracks", {})
	var visible_cnt := 0
	for tid in tracks:
		var tr: Dictionary = tracks[tid]
		if tr.get("lost", false) or not (tr.get("position_m") is Array):
			continue
		visible_cnt += 1
		var tp: Array = tr.position_m
		var rp := (Frame.to_godot(Vector3(float(tp[0]), float(tp[1]), float(tp[2]))) - sp) * scale_w
		var is_sel := (str(tid) == selected_target_id)
		var col := Color("f2ecdf") if is_sel else (Color("fd826b") if tr.get("hostile", false) else Color("ffb275"))
		_draw_contact_stem(rp, col, 0.22 if is_sel else 0.14)

	# Plotted course trajectory waypoints & flip marker
	var pc: Variant = snapshot.get("plotted_course")
	if pc is Dictionary:
		var wps: Variant = pc.get("waypoints_m")
		if wps is Array and wps.size() >= 2:
			var active_c := bool(pc.get("active", false))
			var pts_g: Array[Vector3] = []
			for wp in wps:
				if wp is Array and wp.size() == 3:
					var vg := (Frame.to_godot(Vector3(float(wp[0]), float(wp[1]), float(wp[2]))) - sp) * scale_w
					if vg.length() > 3.5:
						vg = vg.normalized() * 3.5
					pts_g.push_back(vg)
			for i in range(pts_g.size() - 1):
				var leg_col := Color("62f5a8") if i < 4 else Color("ffb275")
				if not active_c:
					leg_col = Color(leg_col.r, leg_col.g, leg_col.b, 0.72)
				_draw_segment(_dynamic_root, pts_g[i], pts_g[i + 1], leg_col, 0.045)
			var dest_p := pts_g[pts_g.size() - 1]
			_draw_contact_stem(dest_p, Color("62f5a8"), 0.18)
			var dest_ring := TorusMesh.new()
			dest_ring.inner_radius = 0.18
			dest_ring.outer_radius = 0.22
			dest_ring.rings = 20
			dest_ring.ring_segments = 4
			_add_unshaded(_dynamic_root, dest_ring, dest_p, Color("62f5a8"))
		var fp: Variant = pc.get("flip_point_m")
		if fp is Array and fp.size() == 3 and str(pc.get("arrival_mode", "RENDEZVOUS")) != "FLYBY":
			var fg := (Frame.to_godot(Vector3(float(fp[0]), float(fp[1]), float(fp[2]))) - sp) * scale_w
			if fg.length() <= 3.5:
				_add_unshaded_box(_dynamic_root, Vector3.ONE * 0.18, fg, Color("ffb275"), Vector3(0.7, 0.7, 0.0))

	var scale_str := ("AUTO %.1fkm" % [max_range / 1000.0]) if zoom_idx == 0 else ("%.0fkm" % [max_range / 1000.0])
	_hud_lbl.text = "SPATIAL %s · %s · TRK %d" % [scale_str, VIEW_MODES[view_idx], visible_cnt]


func _resolve_range_scale(snapshot: Dictionary, sp: Vector3) -> float:
	if zoom_idx > 0:
		return ZOOM_STEPS[zoom_idx]
	var max_d := 750.0
	var bp: Variant = snapshot.get("beacon_position_m")
	if bp is Array and bp.size() == 3:
		max_d = maxf(max_d, (Frame.to_godot(Vector3(float(bp[0]), float(bp[1]), float(bp[2]))) - sp).length() * 1.25)
	var pc: Variant = snapshot.get("plotted_course")
	if pc is Dictionary and pc.get("destination_m") is Array and pc.destination_m.size() == 3:
		var d: Array = pc.destination_m
		max_d = maxf(max_d, (Frame.to_godot(Vector3(float(d[0]), float(d[1]), float(d[2]))) - sp).length() * 1.25)
	for tid in snapshot.get("tracks", {}):
		var tr: Dictionary = snapshot.tracks[tid]
		if not tr.get("lost", false) and tr.get("position_m") is Array and tr.position_m.size() == 3:
			var tp: Array = tr.position_m
			var d_t := (Frame.to_godot(Vector3(float(tp[0]), float(tp[1]), float(tp[2]))) - sp).length() * 1.2
			if d_t <= 250_000.0:
				max_d = maxf(max_d, d_t)
	return clampf(max_d, 750.0, 250_000.0)


func _draw_contact_stem(mp: Vector3, col: Color, pip_size: float) -> void:
	var clamped := mp.normalized() * 3.45 if mp.length() > 3.45 else mp
	_add_unshaded_box(_dynamic_root, Vector3.ONE * pip_size, clamped, col)
	if absf(clamped.y) > 0.04:
		_add_unshaded_box(_dynamic_root, Vector3(0.02, absf(clamped.y), 0.02),
			Vector3(clamped.x, clamped.y * 0.5, clamped.z), Color(col.r, col.g, col.b, 0.45))
		_add_unshaded_box(_dynamic_root, Vector3(0.11, 0.015, 0.11),
			Vector3(clamped.x, 0.0, clamped.z), Color(col.r, col.g, col.b, 0.55))


func _draw_segment(parent: Node3D, a: Vector3, b: Vector3, col: Color, thickness: float) -> void:
	var diff := b - a
	var length := diff.length()
	if length <= 0.005:
		return
	var dir := diff / length
	var mid := (a + b) * 0.5
	var q_seg := Quaternion.IDENTITY if dir.y > 0.999 else (Quaternion(Vector3.RIGHT, PI) if dir.y < -0.999 else Quaternion(Vector3.UP, dir))
	var mi := MeshInstance3D.new()
	var box := BoxMesh.new()
	box.size = Vector3(thickness, length, thickness)
	mi.mesh = box
	mi.transform = Transform3D(Basis(q_seg), mid)
	var mat := StandardMaterial3D.new()
	mat.albedo_color = col
	if col.a < 0.99:
		mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	mi.material_override = mat
	parent.add_child(mi)


func _add_unshaded(parent: Node3D, mesh: Mesh, pos: Vector3, col: Color) -> MeshInstance3D:
	var mi := MeshInstance3D.new()
	mi.mesh = mesh
	mi.position = pos
	var mat := StandardMaterial3D.new()
	mat.albedo_color = col
	if col.a < 0.99:
		mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	mi.material_override = mat
	parent.add_child(mi)
	return mi


func _add_unshaded_box(parent: Node3D, box_size: Vector3, pos: Vector3, col: Color, rot_euler: Vector3 = Vector3.ZERO) -> MeshInstance3D:
	var b := BoxMesh.new()
	b.size = box_size
	var mi := _add_unshaded(parent, b, pos, col)
	mi.rotation = rot_euler
	return mi
