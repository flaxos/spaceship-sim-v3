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
	if OS.has_feature("mobile") or not FileAccess.file_exists(res_path):
		if ResourceLoader.exists(res_path):
			var loaded := ResourceLoader.load(res_path)
			if loaded is Texture2D:
				_tex_cache[res_path] = loaded
				return loaded as Texture2D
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
				mi.visibility_range_end = 450.0
				mi.visibility_range_end_margin = 30.0
			elif nm.ends_with("_LOD1") or nm == "LOD1":
				mi.visibility_range_begin = 450.0
				mi.visibility_range_begin_margin = 30.0
				mi.visibility_range_end = 4500.0
				mi.visibility_range_end_margin = 160.0
			elif nm.ends_with("_LOD2") or nm == "LOD2":
				mi.visibility_range_begin = 4500.0
				mi.visibility_range_begin_margin = 160.0
				mi.visibility_range_end = 250_000.0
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
	if OS.has_feature("mobile") or not FileAccess.file_exists(res_path):
		if ResourceLoader.exists(res_path):
			var res_scn := ResourceLoader.load(res_path)
			if res_scn is PackedScene:
				var inst_r := (res_scn as PackedScene).instantiate() as Node3D
				if inst_r != null:
					_apply_lods_and_pbr(inst_r, res_path)
					_set_owner_recursive(inst_r, inst_r)
					var p_r := PackedScene.new()
					if p_r.pack(inst_r) == OK:
						_packed_cache[res_path] = p_r
						inst_r.free()
						var inst_r2 := p_r.instantiate() as Node3D
						if force_lod0 and inst_r2 != null:
							_force_lod0_only(inst_r2)
						return inst_r2
					if force_lod0:
						_force_lod0_only(inst_r)
					return inst_r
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


static func measure_node_aabb(root: Node3D) -> AABB:
	## Measure local AABB across LOD0 meshes (or all MeshInstance3Ds when un-suffixed).
	if root == null:
		return AABB()
	var lod0_meshes: Array[MeshInstance3D] = []
	var all_meshes: Array[MeshInstance3D] = []
	var stack: Array[Node] = [root]
	while not stack.is_empty():
		var cur: Node = stack.pop_back()
		if cur is MeshInstance3D:
			var mi := cur as MeshInstance3D
			if mi.mesh != null:
				all_meshes.push_back(mi)
				if mi.name.ends_with("_LOD0") or mi.name == "LOD0":
					lod0_meshes.push_back(mi)
		for ch in cur.get_children():
			stack.push_back(ch)
	var chosen := lod0_meshes if not lod0_meshes.is_empty() else all_meshes
	if chosen.is_empty():
		return AABB()
	var merged := AABB()
	var has_any := false
	for mi in chosen:
		var rel := Transform3D.IDENTITY
		var p: Node = mi
		while p != null and p != root:
			if p is Node3D:
				rel = (p as Node3D).transform * rel
			p = p.get_parent()
		var box := rel * mi.mesh.get_aabb()
		if not has_any:
			merged = box
			has_any = true
		else:
			merged = merged.merge(box)
	return merged


static func fit_node_to_length_m(node: Node3D, target_length_m: float, axis: String = "longest") -> float:
	## Uniformly scale a loaded GLB node to exact 1:1 physical meter length.
	## Automatically converges to 1.0x when native 1:1 Sprint 82 GLBs are installed.
	if node == null or target_length_m <= 0.0:
		return 1.0
	var box := measure_node_aabb(node)
	var raw_len := 0.0
	if axis == "z":
		raw_len = box.size.z
	elif axis == "y":
		raw_len = box.size.y
	else:
		raw_len = maxf(box.size.x, maxf(box.size.y, box.size.z))
	if raw_len <= 0.01:
		return 1.0
	var factor := clampf(target_length_m / raw_len, 0.1, 120.0)
	node.scale = Vector3.ONE * factor
	return factor


static func load_custom_or_stock_glb(vis_key: String, custom_glb_file: String = "", force_lod0: bool = false, content_dir: String = "") -> Node3D:
	var cf := custom_glb_file.strip_edges().to_lower()
	if not cf.is_empty() and not ("/" in cf or "\\" in cf or ".." in cf):
		var croot := content_dir if not content_dir.is_empty() else OS.get_environment("SSV3_CONTENT_DIR").strip_edges()
		if croot.is_empty():
			var home := OS.get_environment("HOME").strip_edges()
			croot = home.path_join(".local/share/spaceship-sim-v3/content") if not home.is_empty() else OS.get_user_data_dir().path_join("content")
		var abs_custom := croot.path_join("assets/models").path_join(cf)
		if FileAccess.file_exists(abs_custom):
			var cache_key := "custom_glb::" + abs_custom
			if _packed_cache.has(cache_key) and _packed_cache[cache_key] is PackedScene:
				var c_inst := (_packed_cache[cache_key] as PackedScene).instantiate() as Node3D
				if force_lod0 and c_inst != null:
					_force_lod0_only(c_inst)
				return c_inst
			var doc := GLTFDocument.new()
			var state := GLTFState.new()
			if doc.append_from_file(abs_custom, state) == OK:
				var root := doc.generate_scene(state)
				if root != null:
					_apply_lods_and_pbr(root, abs_custom)
					_set_owner_recursive(root, root)
					var packed := PackedScene.new()
					if packed.pack(root) == OK:
						_packed_cache[cache_key] = packed
						root.free()
						var inst2 := packed.instantiate() as Node3D
						if force_lod0 and inst2 != null:
							_force_lod0_only(inst2)
						return inst2
					if force_lod0:
						_force_lod0_only(root)
					return root as Node3D
	return load_glb_instance("res://assets/models/%s.glb" % vis_key, force_lod0)


static func apply_pbr_livery(root: Node3D, livery: Dictionary) -> int:
	## Apply non-destructive CS-07 PBR albedo tint, roughness, metallic & emission overrides to a mounted ship instance.
	if root == null or livery.is_empty():
		return 0
	var tint := Color.from_string(str(livery.get("albedo_tint_hex", "#ffffff")), Color.WHITE)
	var rough := clampf(float(livery.get("roughness_scale", 0.5)), 0.08, 1.0)
	var metal := clampf(float(livery.get("metallic_scale", 0.7)), 0.0, 1.0)
	var em_col := Color.from_string(str(livery.get("emission_hex", "#4ad8ff")), Color("4ad8ff"))
	var em_en := clampf(float(livery.get("emission_energy", 1.25)), 0.0, 4.0)
	var modified := 0
	var stack: Array[Node] = [root]
	while not stack.is_empty():
		var cur: Node = stack.pop_back()
		if cur is MeshInstance3D:
			var mi := cur as MeshInstance3D
			if mi.mesh != null:
				for si in range(mi.mesh.get_surface_count()):
					var base_mat := mi.get_active_material(si)
					var dup: StandardMaterial3D
					if base_mat is StandardMaterial3D:
						dup = (base_mat as StandardMaterial3D).duplicate() as StandardMaterial3D
					else:
						dup = StandardMaterial3D.new()
					dup.albedo_color = tint
					dup.roughness = rough
					dup.metallic = metal
					if em_en > 0.01:
						dup.emission_enabled = true
						dup.emission = em_col
						dup.emission_energy_multiplier = em_en
					mi.set_surface_override_material(si, dup)
					modified += 1
		for ch in cur.get_children():
			stack.push_back(ch)
	return modified


static func clear_cache() -> void:
	_packed_cache.clear()
	_tex_cache.clear()
