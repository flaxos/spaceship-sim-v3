extends RefCounted
## Runtime glTF 2.0 (.glb) loader backed by GLTFDocument + PackedScene cache.
## Avoids depending on editor-only .godot/imported/ metadata so headless and desktop
## runs load models deterministically without leaking ObjectDB nodes.

static var _packed_cache: Dictionary = {}


static func _set_owner_recursive(node: Node, root: Node) -> void:
	for child in node.get_children():
		child.owner = root
		_set_owner_recursive(child, root)


static func load_glb_instance(res_path: String) -> Node3D:
	if _packed_cache.has(res_path):
		var cached: Variant = _packed_cache[res_path]
		if cached is PackedScene:
			var inst: Node = (cached as PackedScene).instantiate()
			return inst as Node3D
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
	_set_owner_recursive(root, root)
	var packed := PackedScene.new()
	if packed.pack(root) == OK:
		_packed_cache[res_path] = packed
		root.free()
		return packed.instantiate() as Node3D
	_packed_cache[res_path] = null
	return root as Node3D


static func clear_cache() -> void:
	_packed_cache.clear()
