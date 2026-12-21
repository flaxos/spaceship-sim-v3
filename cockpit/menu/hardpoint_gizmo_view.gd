extends Node3D
## CS-07 (ADR-102): Interactive 3D Hardpoint Socket, Firing-Cone, Modular Kitbash & Mach-Plume Visualizer.
## Mounted onto DrydockHangar._turntable_root (sibling of _turntable_pivot) and shared as a static
## kitbash sub-mesh builder for FlightView custom ships.

const ScaleRegistry = preload("res://scale_registry.gd")
const PlumeShader = preload("res://shaders/epstein_plume.gdshader")

var gizmos_enabled := true
var plume_preview_enabled := true
var active_hull_id := ""
var socket_marker_count := 0
var pdc_cone_count := 0
var rail_cone_count := 0
var kitbash_submesh_count := 0
var socket_positions_g: Dictionary = {}

var _kitbash_root: Node3D
var _sockets_root: Node3D
var _plume_root: Node3D
var _plume_outer_mat: ShaderMaterial
var _plume_inner_mat: ShaderMaterial
var _anim_time := 0.0


func _ready() -> void:
	_kitbash_root = Node3D.new()
	_kitbash_root.name = "KitbashModulesRoot"
	add_child(_kitbash_root)

	_sockets_root = Node3D.new()
	_sockets_root.name = "HardpointSocketsRoot"
	add_child(_sockets_root)

	_plume_root = Node3D.new()
	_plume_root.name = "PlumePreviewRoot"
	add_child(_plume_root)


func _process(delta: float) -> void:
	if not is_visible_in_tree():
		return
	_anim_time += delta
	if _plume_outer_mat != null:
		_plume_outer_mat.set_shader_parameter("time_sec", _anim_time)
	if _plume_inner_mat != null:
		_plume_inner_mat.set_shader_parameter("time_sec", _anim_time)


func set_gizmos_enabled(enabled: bool) -> void:
	gizmos_enabled = enabled
	if _sockets_root != null:
		_sockets_root.visible = enabled


func set_plume_preview_enabled(enabled: bool) -> void:
	plume_preview_enabled = enabled
	if _plume_root != null:
		_plume_root.visible = enabled


static func _clear_children(parent: Node3D) -> void:
	if parent == null:
		return
	for ch in parent.get_children():
		parent.remove_child(ch)
		ch.free()


static func make_kitbash_livery_material(livery: Dictionary) -> StandardMaterial3D:
	var mat := StandardMaterial3D.new()
	var alb_hex := str(livery.get("albedo_tint_hex", "#c8daf0"))
	mat.albedo_color = Color.from_string(alb_hex, Color("c8daf0"))
	mat.roughness = clampf(float(livery.get("roughness_scale", 0.48)), 0.08, 1.0)
	mat.metallic = clampf(float(livery.get("metallic_scale", 0.72)), 0.0, 1.0)
	var em_energy := clampf(float(livery.get("emission_energy", 1.25)), 0.0, 4.0)
	if em_energy > 0.01:
		mat.emission_enabled = true
		mat.emission = Color.from_string(str(livery.get("emission_hex", "#4ad8ff")), Color("4ad8ff"))
		mat.emission_energy_multiplier = em_energy * 0.35
	return mat


static func _build_single_module_mesh(part_kind: String, scale_sim: Array, mat: StandardMaterial3D) -> Node3D:
	# Sim [sx (fwd/len), sy (port/beam), sz (up/height)] -> Godot [X=sy, Y=sz, Z=sx]
	var len_z := maxf(0.25, float(scale_sim[0])) if scale_sim.size() >= 1 else 4.0
	var wid_x := maxf(0.25, float(scale_sim[1])) if scale_sim.size() >= 2 else 2.0
	var ht_y := maxf(0.25, float(scale_sim[2])) if scale_sim.size() >= 3 else 2.0

	var holder := Node3D.new()
	var mi := MeshInstance3D.new()
	mi.material_override = mat

	match part_kind:
		"nacelle_pod", "torpedo_blister":
			var cap := CapsuleMesh.new()
			cap.radius = 0.5
			cap.height = 2.0
			mi.mesh = cap
			mi.rotation_degrees = Vector3(90.0, 0.0, 0.0)
			mi.scale = Vector3(wid_x, len_z * 0.5, ht_y)
		"sensor_mast":
			var cyl := CylinderMesh.new()
			cyl.top_radius = 0.25
			cyl.bottom_radius = 0.48
			cyl.height = 1.0
			mi.mesh = cyl
			mi.scale = Vector3(wid_x, ht_y, len_z * 0.35)
		"radiator_wing":
			var wing := BoxMesh.new()
			wing.size = Vector3(wid_x, maxf(0.18, ht_y * 0.35), len_z)
			mi.mesh = wing
		_:
			var box := BoxMesh.new()
			box.size = Vector3(wid_x, ht_y, len_z)
			mi.mesh = box

	holder.add_child(mi)
	return holder


static func build_kitbash_modules_into(parent: Node3D, kitbash: Dictionary) -> int:
	if parent == null or kitbash.is_empty():
		return 0
	var raw_mods: Variant = kitbash.get("modules", [])
	if not (raw_mods is Array) or (raw_mods as Array).is_empty():
		return 0
	var livery: Dictionary = kitbash.get("pbr_livery", {}) if kitbash.get("pbr_livery") is Dictionary else {}
	var mat := make_kitbash_livery_material(livery)
	var count := 0
	for item in (raw_mods as Array):
		if not (item is Dictionary):
			continue
		var md: Dictionary = item
		var mid := str(md.get("module_id", "mod_%d" % count))
		var pkind := str(md.get("part_kind", "nacelle_pod"))
		var off: Array = md.get("offset_m", [0.0, 0.0, 0.0]) if md.get("offset_m") is Array else [0.0, 0.0, 0.0]
		var scl: Array = md.get("scale_m", [4.0, 2.0, 2.0]) if md.get("scale_m") is Array else [4.0, 2.0, 2.0]
		var rot: Array = md.get("rotation_deg", [0.0, 0.0, 0.0]) if md.get("rotation_deg") is Array else [0.0, 0.0, 0.0]
		var node_a := _build_single_module_mesh(pkind, scl, mat)
		node_a.name = "Kitbash_" + mid
		node_a.position = ScaleRegistry.sim_to_godot(off)
		if rot.size() == 3:
			node_a.rotation_degrees = Vector3(float(rot[1]), float(rot[2]), float(rot[0]))
		parent.add_child(node_a)
		count += 1
		if bool(md.get("mirror_port_starboard", false)) and off.size() == 3 and absf(float(off[1])) > 0.25:
			var mirrored_off := [float(off[0]), -float(off[1]), float(off[2])]
			var node_b := _build_single_module_mesh(pkind, scl, mat)
			node_b.name = "Kitbash_" + mid + "_Mirror"
			node_b.position = ScaleRegistry.sim_to_godot(mirrored_off)
			if rot.size() == 3:
				node_b.rotation_degrees = Vector3(float(rot[1]), -float(rot[2]), -float(rot[0]))
			parent.add_child(node_b)
			count += 1
	return count


static func apply_plume_vfx_parameters(shader_mat: ShaderMaterial, vfx_audio: Dictionary) -> void:
	if shader_mat == null or vfx_audio.is_empty():
		return
	var core_c := Color.from_string(str(vfx_audio.get("plume_core_hex", "#e0f4ff")), Color(0.88, 0.96, 1.0))
	var mid_c := Color.from_string(str(vfx_audio.get("plume_mid_hex", "#2ea8ff")), Color(0.18, 0.66, 1.0))
	var tail_c := Color.from_string(str(vfx_audio.get("plume_tail_hex", "#ff8429")), Color(1.0, 0.52, 0.16))
	var ov_c := Color.from_string(str(vfx_audio.get("overdrive_tint_hex", "#846bff")), Color(0.52, 0.42, 1.0))
	var mach_g := clampf(float(vfx_audio.get("mach_diamond_intensity", 1.0)), 0.0, 2.5)
	shader_mat.set_shader_parameter("core_tint", Vector3(core_c.r, core_c.g, core_c.b))
	shader_mat.set_shader_parameter("mid_tint", Vector3(mid_c.r, mid_c.g, mid_c.b))
	shader_mat.set_shader_parameter("tail_tint", Vector3(tail_c.r, tail_c.g, tail_c.b))
	shader_mat.set_shader_parameter("overdrive_tint", Vector3(ov_c.r, ov_c.g, ov_c.b))
	shader_mat.set_shader_parameter("mach_diamond_gain", mach_g)


func _make_unshaded_mat(col: Color, alpha: float = 1.0) -> StandardMaterial3D:
	var m := StandardMaterial3D.new()
	m.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	m.albedo_color = Color(col.r, col.g, col.b, alpha)
	if alpha < 0.999:
		m.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
		m.cull_mode = BaseMaterial3D.CULL_DISABLED
		m.no_depth_test = false
	return m


func _spawn_sphere_marker(parent: Node3D, node_name: String, pos_g: Vector3, radius_m: float, col: Color) -> MeshInstance3D:
	var sm := SphereMesh.new()
	sm.radius = radius_m
	sm.height = radius_m * 2.0
	var mi := MeshInstance3D.new()
	mi.name = node_name
	mi.mesh = sm
	mi.position = pos_g
	mi.material_override = _make_unshaded_mat(col, 0.95)
	mi.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	parent.add_child(mi)
	socket_marker_count += 1
	return mi


func _spawn_torus_ring(parent: Node3D, node_name: String, pos_g: Vector3, normal_g: Vector3, outer_r: float, col: Color) -> MeshInstance3D:
	var tm := TorusMesh.new()
	tm.outer_radius = outer_r
	tm.inner_radius = maxf(0.08, outer_r - 0.16)
	tm.rings = 28
	tm.ring_segments = 8
	var mi := MeshInstance3D.new()
	mi.name = node_name
	mi.mesh = tm
	mi.material_override = _make_unshaded_mat(col, 0.92)
	mi.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	parent.add_child(mi)
	var dir := normal_g.normalized() if normal_g.length_squared() > 0.0001 else Vector3.FORWARD
	var up := Vector3.UP if absf(dir.dot(Vector3.UP)) < 0.95 else Vector3.RIGHT
	mi.look_at_from_position(pos_g, pos_g + dir, up)
	mi.rotate_object_local(Vector3.RIGHT, PI * 0.5)
	socket_marker_count += 1
	return mi


func _spawn_firing_cone(parent: Node3D, node_name: String, origin_g: Vector3, axis_g: Vector3, length_m: float, half_angle_rad: float, col: Color, alpha: float) -> MeshInstance3D:
	var dir := axis_g.normalized() if axis_g.length_squared() > 0.0001 else Vector3.FORWARD
	var far_r := clampf(length_m * tan(clampf(half_angle_rad, 0.05, 1.28)), 0.35, length_m * 1.85)
	var cm := CylinderMesh.new()
	cm.bottom_radius = 0.12
	cm.top_radius = far_r
	cm.height = length_m
	cm.radial_segments = 20
	cm.cap_top = false
	cm.cap_bottom = false
	var mi := MeshInstance3D.new()
	mi.name = node_name
	mi.mesh = cm
	mi.material_override = _make_unshaded_mat(col, alpha)
	mi.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	parent.add_child(mi)
	var mid := origin_g + dir * (length_m * 0.5)
	var up := Vector3.UP if absf(dir.dot(Vector3.UP)) < 0.95 else Vector3.RIGHT
	mi.look_at_from_position(mid, mid + dir, up)
	# CylinderMesh axis is +Y; rotate -90 deg X so top_radius points along -Z (look_at target = +dir)
	mi.rotate_object_local(Vector3.RIGHT, -PI * 0.5)
	return mi


func configure_for_hull(hull_id: String, sspec: Dictionary) -> void:
	if _kitbash_root == null:
		_ready()
	active_hull_id = hull_id
	_clear_children(_kitbash_root)
	_clear_children(_sockets_root)
	_clear_children(_plume_root)
	socket_marker_count = 0
	pdc_cone_count = 0
	rail_cone_count = 0
	kitbash_submesh_count = 0
	socket_positions_g.clear()

	var h_len := float(sspec.get("length_m", 46.0))
	var h_beam := float(sspec.get("beam_m", 12.0))
	var marker_r := clampf(h_len * 0.014, 0.36, 1.25)

	var kitbash: Dictionary = sspec.get("kitbash", {}) if sspec.get("kitbash") is Dictionary else {}
	kitbash_submesh_count = build_kitbash_modules_into(_kitbash_root, kitbash)

	# 1. Core 1:1 sockets (Bridge Eye, Dock Collar 4.5m clearance ring, Drive Bell, Tether Winch)
	var eye_g: Vector3 = sspec.get("bridge_eye_g", Vector3(0.0, 4.0, -h_len * 0.22))
	var collar_g: Vector3 = sspec.get("dock_collar_g", Vector3(0.0, 0.0, -h_len * 0.50))
	var bell_g: Vector3 = sspec.get("drive_bell_g", Vector3(0.0, 0.0, h_len * 0.50))
	var tether_g: Vector3 = sspec.get("tether_hardpoint_g", Vector3(0.0, -2.0, -h_len * 0.44))

	socket_positions_g["bridge_eye"] = eye_g
	socket_positions_g["dock_collar"] = collar_g
	socket_positions_g["drive_bell"] = bell_g
	socket_positions_g["tether_winch"] = tether_g

	_spawn_sphere_marker(_sockets_root, "Socket_BridgeEye", eye_g, marker_r, Color("7ce8ff"))
	var bcls := str(sspec.get("bridge_class", "MEDIUM_DECK"))
	if bcls in ["SMALL_CANOPY", "MEDIUM_DECK"]:
		_spawn_firing_cone(_sockets_root, "Sightline_BridgeEye", eye_g, Vector3.FORWARD, h_len * 0.42, deg_to_rad(8.0), Color("7ce8ff"), 0.14)

	_spawn_torus_ring(_sockets_root, "Socket_DockCollar", collar_g, Vector3.FORWARD, 2.25, Color("62f5a8"))
	_spawn_torus_ring(_sockets_root, "Socket_DriveBell", bell_g, Vector3.BACK, clampf(h_beam * 0.16, 1.1, 4.2), Color("ffb275"))
	_spawn_sphere_marker(_sockets_root, "Socket_TetherWinch", tether_g, marker_r * 0.9, Color("d6a4ff"))

	# 2. Railgun Muzzles & Forward Boresight / Gimbal Cones
	var muzzles: Dictionary = sspec.get("muzzle_offsets_m", {}) if sspec.get("muzzle_offsets_m") is Dictionary else {}
	var hp: Dictionary = sspec.get("hardpoints", {}) if sspec.get("hardpoints") is Dictionary else {}
	var rail_arr: Array = muzzles.get("railgun", []) if muzzles.get("railgun") is Array else []
	var rail_count := int(hp.get("railguns", rail_arr.size()))
	var rail_positions: Array[Vector3] = []
	for i in range(mini(rail_count, rail_arr.size())):
		if rail_arr[i] is Array:
			var rg := ScaleRegistry.sim_to_godot(rail_arr[i])
			rail_positions.push_back(rg)
			_spawn_sphere_marker(_sockets_root, "Socket_RailMuzzle_%d" % i, rg, marker_r * 0.85, Color("ff6b6b"))
			_spawn_firing_cone(_sockets_root, "Cone_RailMuzzle_%d" % i, rg, Vector3.FORWARD, h_len * 0.55, deg_to_rad(4.0), Color("ff6b6b"), 0.18)
			rail_cone_count += 1
	socket_positions_g["railgun"] = rail_positions

	# 3. PDC Turrets & Translucent 3D Hemisphere Firing Cones
	var pdc_arr: Array = muzzles.get("pdc", []) if muzzles.get("pdc") is Array else []
	var pdc_count := int(hp.get("pd_turrets", pdc_arr.size()))
	var pdc_norms: Array = kitbash.get("pdc_normals", []) if kitbash.get("pdc_normals") is Array else []
	var pdc_positions: Array[Vector3] = []
	var cone_len := clampf(h_len * 0.28, 6.5, 22.0)
	for i in range(mini(pdc_count, pdc_arr.size())):
		if pdc_arr[i] is Array:
			var pg := ScaleRegistry.sim_to_godot(pdc_arr[i])
			pdc_positions.push_back(pg)
			_spawn_sphere_marker(_sockets_root, "Socket_PdcTurret_%d" % i, pg, marker_r * 0.85, Color("ffe082"))
			var n_g := Vector3.ZERO
			if i < pdc_norms.size() and pdc_norms[i] is Array:
				n_g = ScaleRegistry.sim_to_godot(pdc_norms[i])
			if n_g.length_squared() < 0.001:
				n_g = Vector3(pg.x / maxf(1.0, h_beam * 0.5), pg.y / maxf(1.0, h_beam * 0.5), pg.z / maxf(1.0, h_len * 0.5))
			if n_g.length_squared() < 0.001:
				n_g = Vector3.UP if (i % 2 == 0) else Vector3.DOWN
			_spawn_firing_cone(_sockets_root, "Cone_PdcTurret_%d" % i, pg, n_g.normalized(), cone_len, deg_to_rad(52.0), Color("ffe082"), 0.16)
			pdc_cone_count += 1
	socket_positions_g["pdc"] = pdc_positions

	# Guide stem lines connecting center axis to key sockets
	var lines := ImmediateMesh.new()
	lines.surface_begin(Mesh.PRIMITIVE_LINES)
	lines.surface_set_color(Color(0.38, 0.96, 0.66, 0.85))
	lines.surface_add_vertex(collar_g)
	lines.surface_add_vertex(collar_g + Vector3(0.0, 0.0, -6.5))
	lines.surface_set_color(Color(0.84, 0.64, 1.0, 0.85))
	lines.surface_add_vertex(tether_g)
	lines.surface_add_vertex(tether_g + Vector3(0.0, -1.2, -5.0))
	lines.surface_end()
	var line_mi := MeshInstance3D.new()
	line_mi.name = "SocketVectorGuides"
	line_mi.mesh = lines
	var lmat := StandardMaterial3D.new()
	lmat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	lmat.vertex_color_use_as_albedo = true
	lmat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	line_mi.material_override = lmat
	_sockets_root.add_child(line_mi)

	# 4. Volumetric Mach-Diamond Plume Shader Preview behind Drive Bell
	var vfx_audio: Dictionary = kitbash.get("vfx_audio", {}) if kitbash.get("vfx_audio") is Dictionary else {}
	var len_scale := clampf(float(vfx_audio.get("plume_length_scale", 1.0)), 0.5, 2.0)
	var pw := clampf(h_beam * 0.24, 1.5, 7.5)
	var pl := clampf(h_len * 0.34, 7.0, 34.0) * len_scale

	_plume_outer_mat = ShaderMaterial.new()
	_plume_outer_mat.shader = PlumeShader
	_plume_outer_mat.set_shader_parameter("throttle", 0.72)
	_plume_outer_mat.set_shader_parameter("overdrive", 0.0)
	_plume_outer_mat.set_shader_parameter("shell_layer", 0.0)
	apply_plume_vfx_parameters(_plume_outer_mat, vfx_audio)

	_plume_inner_mat = ShaderMaterial.new()
	_plume_inner_mat.shader = PlumeShader
	_plume_inner_mat.set_shader_parameter("throttle", 0.85)
	_plume_inner_mat.set_shader_parameter("overdrive", 0.0)
	_plume_inner_mat.set_shader_parameter("shell_layer", 1.0)
	apply_plume_vfx_parameters(_plume_inner_mat, vfx_audio)

	var outer_cone := CylinderMesh.new()
	outer_cone.top_radius = pw * 0.28
	outer_cone.bottom_radius = pw * 1.15
	outer_cone.height = pl
	outer_cone.radial_segments = 20
	outer_cone.cap_top = false
	outer_cone.cap_bottom = false
	var outer_mi := MeshInstance3D.new()
	outer_mi.name = "PlumePreviewOuter"
	outer_mi.mesh = outer_cone
	outer_mi.material_override = _plume_outer_mat
	outer_mi.rotation_degrees = Vector3(90.0, 0.0, 0.0)
	outer_mi.position = bell_g + Vector3(0.0, 0.0, pl * 0.52)
	_plume_root.add_child(outer_mi)

	var inner_cone := CylinderMesh.new()
	inner_cone.top_radius = pw * 0.16
	inner_cone.bottom_radius = pw * 0.62
	inner_cone.height = pl * 0.78
	inner_cone.radial_segments = 16
	inner_cone.cap_top = false
	inner_cone.cap_bottom = false
	var inner_mi := MeshInstance3D.new()
	inner_mi.name = "PlumePreviewInner"
	inner_mi.mesh = inner_cone
	inner_mi.material_override = _plume_inner_mat
	inner_mi.rotation_degrees = Vector3(90.0, 0.0, 0.0)
	inner_mi.position = bell_g + Vector3(0.0, 0.0, pl * 0.40)
	_plume_root.add_child(inner_mi)

	_sockets_root.visible = gizmos_enabled
	_plume_root.visible = plume_preview_enabled
