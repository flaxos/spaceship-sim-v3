extends RefCounted
## Runtime glTF 2.0 (.glb) loader backed by GLTFDocument + PackedScene cache.
## Sprint 37 (ADR-041): binds shared 2048x2048 PBR Albedo/Normal/ORM/Emissive atlases
## and configures automatic LOD0 / LOD1 / LOD2 visibility ranges without .godot/imported/.

static var _packed_cache: Dictionary = {}
static var _tex_cache: Dictionary = {}


static func _set_owner_recursive(node: Node, root: Node) -> void:
	for child in node.get_children():
		child.owner = root
		_set_owner_recursive(child, root)


static func _load_tex(res_path: String) -> Texture2D:
	if DisplayServer.get_name() == "headless":
		return null
	if _tex_cache.has(res_path):
		return _tex_cache[res_path] as Texture2D
	if not FileAccess.file_exists(res_path):
		_tex_cache[res_path] = null
		return null
	var abs_path := ProjectSettings.globalize_path(res_path)
	var img := Image.load_from_file(abs_path)
	if img == null or img.is_empty():
		_tex_cache[res_path] = null
		return null
	img.generate_mipmaps()
	var tex := ImageTexture.create_from_image(img)
	_tex_cache[res_path] = tex
	return tex


static func _atlas_prefix_for_material(mat_name: String, res_path: String) -> String:
	var m := mat_name.to_lower()
	if m.begins_with("glow") or m.contains("plasma") or m.contains("beacon"):
		return ""
	if m.contains("asteroid") or res_path.contains("asteroid_"):
		return "asteroid_pbr"
	if m.contains("bridge") or res_path.contains("bridge_"):
		return "bridge_pbr"
	if m.contains("station") or res_path.contains("belt_station"):
		return "station_pbr"
	return "hull_pbr"


static func _enhance_pbr_material(mat: Material, res_path: String) -> void:
	if not (mat is StandardMaterial3D):
		return
	var sm := mat as StandardMaterial3D
	var prefix := _atlas_prefix_for_material(sm.resource_name, res_path)
	if prefix.is_empty():
		return
	var alb := _load_tex("res://assets/textures/%s_albedo.png" % prefix)
	var nrm := _load_tex("res://assets/textures/%s_normal.png" % prefix)
	var orm := _load_tex("res://assets/textures/%s_orm.png" % prefix)
	var emi := _load_tex("res://assets/textures/%s_emissive.png" % prefix)
	if alb != null:
		sm.albedo_texture = alb
		sm.texture_filter = BaseMaterial3D.TEXTURE_FILTER_LINEAR_WITH_MIPMAPS_ANISOTROPIC
	if nrm != null:
		sm.normal_enabled = true
		sm.normal_texture = nrm
		sm.normal_scale = 1.15 if prefix != "asteroid_pbr" else 1.45
	if orm != null:
		sm.ao_enabled = true
		sm.ao_texture = orm
		sm.ao_texture_channel = BaseMaterial3D.TEXTURE_CHANNEL_RED
		sm.ao_light_affect = 0.65
		sm.roughness_texture = orm
		sm.roughness_texture_channel = BaseMaterial3D.TEXTURE_CHANNEL_GREEN
		sm.metallic_texture = orm
		sm.metallic_texture_channel = BaseMaterial3D.TEXTURE_CHANNEL_BLUE
	if emi != null and not sm.emission_enabled:
		sm.emission_enabled = true
		sm.emission_operator = BaseMaterial3D.EMISSION_OP_MULTIPLY
		sm.emission = Color.WHITE
		sm.emission_texture = emi
		sm.emission_energy_multiplier = 1.65 if prefix == "station_pbr" else 1.25


static func _apply_lods_and_pbr(root: Node, res_path: String) -> void:
	var stack: Array[Node] = [root]
	while not stack.is_empty():
		var cur: Node = stack.pop_back()
		if cur is MeshInstance3D:
			var mi := cur as MeshInstance3D
			var nm := mi.name
			if nm.ends_with("_LOD0") or nm == "LOD0":
				mi.visibility_range_begin = 0.0
				mi.visibility_range_end = 150.0
				mi.visibility_range_end_margin = 12.0
			elif nm.ends_with("_LOD1") or nm == "LOD1":
				mi.visibility_range_begin = 150.0
				mi.visibility_range_begin_margin = 12.0
				mi.visibility_range_end = 1200.0
				mi.visibility_range_end_margin = 40.0
			elif nm.ends_with("_LOD2") or nm == "LOD2":
				mi.visibility_range_begin = 1200.0
				mi.visibility_range_begin_margin = 40.0
				mi.visibility_range_end = 36_000.0
			if mi.mesh != null:
				for si in range(mi.mesh.get_surface_count()):
					var smat := mi.mesh.surface_get_material(si)
					if smat != null:
						_enhance_pbr_material(smat, res_path)
		for ch in cur.get_children():
			stack.push_back(ch)


static func _force_lod0_only(root: Node) -> void:
	var stack: Array[Node] = [root]
	while not stack.is_empty():
		var cur: Node = stack.pop_back()
		if cur is MeshInstance3D:
			var mi := cur as MeshInstance3D
			var nm := mi.name
			if nm.ends_with("_LOD0") or nm == "LOD0":
				mi.visibility_range_begin = 0.0
				mi.visibility_range_end = 0.0
				mi.visible = true
			elif nm.ends_with("_LOD1") or nm == "LOD1" or nm.ends_with("_LOD2") or nm == "LOD2":
				mi.visible = false
		for ch in cur.get_children():
			stack.push_back(ch)


static func load_glb_instance(res_path: String, force_lod0: bool = false) -> Node3D:
	if _packed_cache.has(res_path):
		var cached: Variant = _packed_cache[res_path]
		if cached is PackedScene:
			var inst := (cached as PackedScene).instantiate() as Node3D
			if force_lod0 and inst != null:
				_force_lod0_only(inst)
			return inst
		return null
	if not FileAccess.file_exists(res_path):
		_packed_cache[res_path] = null
		return null
	var doc := GLTFDocument.new()
	var state := GLTFState.new()
	var abs_path := ProjectSettings.globalize_path(res_path)
	var err := doc.append_from_file(abs_path, state)
	if err != OK:
		_packed_cache[res_path] = null
		return null
	var root := doc.generate_scene(state)
	if root == null:
		_packed_cache[res_path] = null
		return null
	_apply_lods_and_pbr(root, res_path)
	_set_owner_recursive(root, root)
	var packed := PackedScene.new()
	if packed.pack(root) == OK:
		_packed_cache[res_path] = packed
		root.free()
		var inst2 := packed.instantiate() as Node3D
		if force_lod0 and inst2 != null:
			_force_lod0_only(inst2)
		return inst2
	_packed_cache[res_path] = null
	if force_lod0:
		_force_lod0_only(root)
	return root as Node3D


static func extract_mesh(res_path: String, lod_suffix: String = "_LOD1") -> Mesh:
	var inst := load_glb_instance(res_path)
	if inst == null:
		return null
	var found: Mesh = null
	var fallback: Mesh = null
	var stack: Array[Node] = [inst]
	while not stack.is_empty():
		var cur: Node = stack.pop_back()
		if cur is MeshInstance3D:
			var mi := cur as MeshInstance3D
			if mi.mesh != null:
				if fallback == null:
					fallback = mi.mesh
				if mi.name.ends_with(lod_suffix):
					found = mi.mesh
					break
		for ch in cur.get_children():
			stack.push_back(ch)
	inst.free()
	return found if found != null else fallback


static func clear_cache() -> void:
	_packed_cache.clear()
	_tex_cache.clear()
