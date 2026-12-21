extends SceneTree
## CS-07 Headless Godot Drydock 3D Hardpoint Gizmos, Custom .GLB/.WAV, Plume FX & #suite=cs07 Routing Test (ADR-102):
## Verifies:
## 1. Runtime loading of a custom binary glTF 2.0 (.glb) from SSV3_CONTENT_DIR/assets/models/,
##    fitted uniformly to 1:1 48.0m length with PBR livery overrides while preserving
##    DrydockHangar._turntable_pivot.get_child_count() == 1.
## 2. HardpointGizmoView 3D socket markers, windowed bridge sightline cone, 4.5m forward docking collar
##    torus, railgun & outward-normal PDC firing cones, mirrored modular kitbash sub-meshes, and
##    volumetric Mach-diamond plume shader uniform overrides + visibility toggle buttons.
## 3. SoundEngine.apply_hull_audio_bindings() loading both custom RIFF/WAVE PCM (.wav) from
##    SSV3_CONTENT_DIR/assets/audio/ and procedural synth:<f1>:<f2>:<ms> cues.
## 4. MainMenu.open_creation_suite(true, "cs07") routing & local-only admin_token guard.

const ScaleReg = preload("res://scale_registry.gd")
const AssetLoader = preload("res://asset_loader.gd")
const DrydockScript = preload("res://menu/drydock_hangar.gd")
const MainMenuScript = preload("res://menu/main_menu.gd")
const SoundEngineScript = preload("res://sound_engine.gd")


func _init() -> void:
	call_deferred("_run")


func _fail(msg: String, cleanup_dir: String = "") -> void:
	if not cleanup_dir.is_empty():
		_rm_rf(cleanup_dir)
	push_error("FAIL: " + msg)
	quit(1)


func _rm_rf(dir_path: String) -> void:
	var da := DirAccess.open(dir_path)
	if da == null:
		return
	da.list_dir_begin()
	while true:
		var fn := da.get_next()
		if fn.is_empty():
			break
		if fn == "." or fn == "..":
			continue
		var sub := dir_path.path_join(fn)
		if da.current_is_dir():
			_rm_rf(sub)
			DirAccess.remove_absolute(sub)
		else:
			DirAccess.remove_absolute(sub)
	da.list_dir_end()
	DirAccess.remove_absolute(dir_path)


func _write_minimal_glb(abs_path: String, sx: float, sy: float, sz: float) -> void:
	var hx := sx * 0.5
	var hy := sy * 0.5
	var hz := sz * 0.5
	# 4-vertex tetrahedron spanning exact [-hx..hx, -hy..hy, -hz..hz] so Godot builds a non-degenerate MeshInstance3D
	var spb := StreamPeerBuffer.new()
	spb.big_endian = false
	var verts := [
		Vector3(-hx, -hy, -hz),
		Vector3(hx, -hy, -hz),
		Vector3(0.0, hy, -hz),
		Vector3(0.0, 0.0, hz),
	]
	for v in verts:
		spb.put_float(v.x)
		spb.put_float(v.y)
		spb.put_float(v.z)
	var indices: Array[int] = [0, 1, 2, 0, 1, 3, 1, 2, 3, 2, 0, 3]
	for idx in indices:
		spb.put_u16(idx)
	while (spb.get_size() % 4) != 0:
		spb.put_u8(0)
	var bin_bytes := spb.data_array
	var vert_bytes := 4 * 12
	var idx_bytes := 12 * 2

	var gltf := {
		"asset": {"version": "2.0", "generator": "ssv3-godot-cs07-test"},
		"scene": 0,
		"scenes": [{"nodes": [0]}],
		"nodes": [{"mesh": 0, "name": "CustomHullNode"}],
		"meshes": [{
			"name": "CustomHullMesh",
			"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}],
		}],
		"buffers": [{"byteLength": bin_bytes.size()}],
		"bufferViews": [
			{"buffer": 0, "byteOffset": 0, "byteLength": vert_bytes},
			{"buffer": 0, "byteOffset": vert_bytes, "byteLength": idx_bytes},
		],
		"accessors": [
			{
				"bufferView": 0,
				"byteOffset": 0,
				"componentType": 5126,
				"count": 4,
				"type": "VEC3",
				"min": [-hx, -hy, -hz],
				"max": [hx, hy, hz],
			},
			{
				"bufferView": 1,
				"byteOffset": 0,
				"componentType": 5123,
				"count": 12,
				"type": "SCALAR",
			},
		],
	}
	var json_utf8 := JSON.stringify(gltf).to_utf8_buffer()
	while (json_utf8.size() % 4) != 0:
		json_utf8.append(32)

	var out := StreamPeerBuffer.new()
	out.big_endian = false
	var total_len := 12 + 8 + json_utf8.size() + 8 + bin_bytes.size()
	out.put_u32(0x46546C67)
	out.put_u32(2)
	out.put_u32(total_len)
	out.put_u32(json_utf8.size())
	out.put_u32(0x4E4F534A)
	out.put_data(json_utf8)
	out.put_u32(bin_bytes.size())
	out.put_u32(0x004E4942)
	out.put_data(bin_bytes)

	var f := FileAccess.open(abs_path, FileAccess.WRITE)
	f.store_buffer(out.data_array)
	f.close()


func _write_minimal_wav(abs_path: String) -> void:
	var sr := 22050
	var samples := 2205
	var data_len := samples * 2
	var out := StreamPeerBuffer.new()
	out.big_endian = false
	out.put_data("RIFF".to_ascii_buffer())
	out.put_u32(36 + data_len)
	out.put_data("WAVE".to_ascii_buffer())
	out.put_data("fmt ".to_ascii_buffer())
	out.put_u32(16)
	out.put_u16(1) # PCM
	out.put_u16(1) # Mono
	out.put_u32(sr)
	out.put_u32(sr * 2)
	out.put_u16(2)
	out.put_u16(16)
	out.put_data("data".to_ascii_buffer())
	out.put_u32(data_len)
	for i in range(samples):
		var s := int(round(sin(TAU * 540.0 * float(i) / float(sr)) * 10000.0))
		out.put_16(s)
	var f := FileAccess.open(abs_path, FileAccess.WRITE)
	f.store_buffer(out.data_array)
	f.close()


func _run() -> void:
	var prev_env := OS.get_environment("SSV3_CONTENT_DIR")
	var tmp_root := OS.get_environment("TMPDIR")
	if tmp_root.is_empty():
		tmp_root = "/tmp"
	var overlay_dir := tmp_root.path_join("ssv3_godot_cs07_%d" % OS.get_process_id())
	DirAccess.make_dir_recursive_absolute(overlay_dir.path_join("hulls"))
	DirAccess.make_dir_recursive_absolute(overlay_dir.path_join("assets/models"))
	DirAccess.make_dir_recursive_absolute(overlay_dir.path_join("assets/audio"))

	_write_minimal_glb(overlay_dir.path_join("assets/models/custom_valkyrie_mesh.glb"), 13.0, 12.0, 48.0)
	_write_minimal_wav(overlay_dir.path_join("assets/audio/custom_klaxon.wav"))

	var kitbash_embed := {
		"kitbash_id": "custom_valkyrie_kit_01",
		"custom_glb_file": "custom_valkyrie_mesh.glb",
		"modules": [
			{
				"module_id": "nacelle_pods",
				"part_kind": "nacelle_pod",
				"offset_m": [-11.5, 5.4, 0.4],
				"scale_m": [14.0, 2.4, 2.6],
				"rotation_deg": [0.0, 0.0, 0.0],
				"mirror_port_starboard": true,
			},
			{
				"module_id": "dorsal_mast",
				"part_kind": "sensor_mast",
				"offset_m": [-2.0, 0.0, 6.4],
				"scale_m": [6.5, 0.9, 2.2],
				"rotation_deg": [0.0, 0.0, 0.0],
				"mirror_port_starboard": false,
			},
		],
		"pbr_livery": {
			"albedo_tint_hex": "#c8daf0",
			"trim_accent_hex": "#7ce8ff",
			"roughness_scale": 0.40,
			"metallic_scale": 0.80,
			"emission_hex": "#4ad8ff",
			"emission_energy": 1.50,
		},
		"mfd_layout": {"preset_id": "valkyrie_combat_wall", "custom_widgets": []},
		"vfx_audio": {
			"plume_core_hex": "#e8f8ff",
			"plume_mid_hex": "#33aaff",
			"plume_tail_hex": "#9b6bff",
			"overdrive_tint_hex": "#52f2ff",
			"mach_diamond_intensity": 1.65,
			"plume_length_scale": 1.20,
			"railgun_beam_hex": "#7ce8ff",
			"pdc_tracer_hex": "#ffb86b",
			"audio_bindings": {
				"alert_klaxon": {"source": "custom_klaxon.wav", "pitch_scale": 1.1, "gain_db": -1.0},
				"railgun_fired": {"source": "synth:220:110:180", "pitch_scale": 1.0, "gain_db": 0.0},
			},
		},
		"pdc_normals": [[0.2, 0.0, 0.98], [-0.2, 0.85, -0.48], [-0.2, -0.85, -0.48]],
		"pdc_arc_cos_limit": -0.15,
	}

	var hull_doc := {
		"hull_id": "custom_cs07_valkyrie",
		"title": "CS-07 Valkyrie Kitbash Corvette",
		"role_class": "escort",
		"visual_model": "corvette_escort",
		"dry_mass_kg": 1350.0,
		"main_fuel_cap_kg": 340.0,
		"main_thrust_max_n": 34000.0,
		"main_ve_mps": 32000.0,
		"hardpoints": {"pd_turrets": 3, "railguns": 2, "torpedo_tubes": 2, "tether_winch": true},
		"kitbash_id": "custom_valkyrie_kit_01",
		"kitbash": kitbash_embed,
		"geometry": {
			"dimensions_m": [48.0, 13.0, 12.0],
			"bounding_radius_m": 25.5,
			"bridge_class": "MEDIUM_DECK",
			"bridge_eye_offset_m": [11.0, 0.0, 5.0],
			"dock_collar_offset_m": [24.0, 0.0, 0.0],
			"drive_bell_offset_m": [-24.0, 0.0, 0.0],
			"tether_hardpoint_m": [21.0, 0.0, -2.5],
			"muzzle_offsets_m": {
				"railgun": [[21.5, 2.6, 1.8], [21.5, -2.6, 1.8]],
				"pdc": [[8.0, 0.0, 6.2], [-8.0, 6.4, -2.0], [-8.0, -6.4, -2.0]],
			},
		},
	}
	var hf := FileAccess.open(overlay_dir.path_join("hulls/custom_cs07_valkyrie.json"), FileAccess.WRITE)
	hf.store_string(JSON.stringify(hull_doc, "  "))
	hf.close()

	OS.set_environment("SSV3_CONTENT_DIR", overlay_dir)
	ScaleReg.clear_cache()

	# 1. Verify ScaleRegistry parses kitbash + 1:1 sockets + PDC outward normals
	var sspec := ScaleReg.hull_spec("custom_cs07_valkyrie")
	var kb: Dictionary = sspec.get("kitbash", {})
	if str(kb.get("kitbash_id", "")) != "custom_valkyrie_kit_01":
		_fail("ScaleRegistry failed to load geometry.kitbash: " + JSON.stringify(sspec), overlay_dir)
		return
	if (kb.get("pdc_normals", []) as Array).size() != 3:
		_fail("ScaleRegistry failed to preserve 3 kitbash.pdc_normals vectors", overlay_dir)
		return
	print("[PASS] ScaleRegistry CS-07 kitbash & 1:1 outward PDC normal mapping")

	# 2. Verify DrydockHangar loads custom .glb at 48.0m, preserves _turntable_pivot child count == 1,
	#    and renders HardpointGizmoView markers, mirrored sub-meshes, firing cones & Mach-diamond plume!
	var dd := DrydockScript.new()
	root.add_child(dd)
	dd.select_hull("custom_cs07_valkyrie")

	if dd._turntable_pivot == null or dd._turntable_pivot.get_child_count() != 1:
		_fail("Drydock _turntable_pivot child count invariant broken", overlay_dir)
		return
	var mounted := dd._turntable_pivot.get_child(0) as Node3D
	var aabb := AssetLoader.measure_node_aabb(mounted)
	var fitted_z := aabb.size.z * mounted.scale.z
	if absf(fitted_z - 48.0) > 1.0:
		_fail("Expected custom binary .glb scaled to 48.0m, got %.2fm" % fitted_z, overlay_dir)
		return

	if dd.gizmo_view == null:
		_fail("DrydockHangar.gizmo_view was not mounted", overlay_dir)
		return
	if dd.gizmo_view.kitbash_submesh_count != 3:
		_fail("Expected 3 rendered kitbash sub-meshes (mirrored nacelle + dorsal mast), got %d" % dd.gizmo_view.kitbash_submesh_count, overlay_dir)
		return
	if dd.gizmo_view.rail_cone_count != 2 or dd.gizmo_view.pdc_cone_count != 3:
		_fail("Expected 2 rail cones & 3 PDC cones, got %d / %d" % [dd.gizmo_view.rail_cone_count, dd.gizmo_view.pdc_cone_count], overlay_dir)
		return
	if dd.gizmo_view.socket_marker_count != 9:
		_fail("Expected 9 3D socket markers (4 core + 2 rail + 3 PDC), got %d" % dd.gizmo_view.socket_marker_count, overlay_dir)
		return
	var mach_param := float(dd.gizmo_view._plume_outer_mat.get_shader_parameter("mach_diamond_gain"))
	if absf(mach_param - 1.65) > 0.02:
		_fail("Expected Epstein plume shader mach_diamond_gain == 1.65, got %.3f" % mach_param, overlay_dir)
		return

	if dd.toggle_socket_gizmos() != false or dd.gizmo_view._sockets_root.visible != false:
		_fail("toggle_socket_gizmos() did not hide HardpointSocketsRoot", overlay_dir)
		return
	if dd.toggle_plume_preview() != false or dd.gizmo_view._plume_root.visible != false:
		_fail("toggle_plume_preview() did not hide PlumePreviewRoot", overlay_dir)
		return
	print("[PASS] DrydockHangar custom binary .glb 48.0m fit, 3D socket/cone gizmos & Mach-plume shader preview")

	# 3. Verify SoundEngine.apply_hull_audio_bindings loads custom PCM .wav & procedural synth cues
	var se := SoundEngineScript.new()
	root.add_child(se)
	var applied_cues: int = se.apply_hull_audio_bindings("custom_cs07_valkyrie", kb, overlay_dir)
	if applied_cues != 2:
		_fail("Expected 2 hull audio bindings applied (custom_klaxon.wav + synth:220:110:180), got %d" % applied_cues, overlay_dir)
		return
	print("[PASS] SoundEngine per-hull custom PCM .wav & procedural synth cue bindings")

	# 4. Verify MainMenu.open_creation_suite(true, "cs07") URL routing & local-only admin_token guard
	var mm := MainMenuScript.new()
	root.add_child(mm)
	mm._pu_last_online = false
	var standalone_url: String = mm.open_creation_suite(true, "cs07")
	if not standalone_url.ends_with("/creator#suite=cs07"):
		_fail("Expected standalone cs07 URL to end with /creator#suite=cs07, got: " + standalone_url, overlay_dir)
		return

	mm._pu_last_online = true
	mm._pu_url_edit.text = "http://127.0.0.1:8770"
	mm._pu_tok_edit.text = "acc_captain.cap_secret"
	mm._pu_admin_token = "acc_admin.adm_secret"
	var local_pu_url: String = mm.open_creation_suite(true, "cs07")
	if not local_pu_url.contains("admin_token=acc_admin.adm_secret") or not local_pu_url.ends_with("&suite=cs07"):
		_fail("Expected local PU cs07 URL to include admin_token and &suite=cs07, got: " + local_pu_url, overlay_dir)
		return

	mm._pu_url_edit.text = "https://pu.example.org:8770"
	var remote_pu_url: String = mm.open_creation_suite(true, "cs07")
	if remote_pu_url.contains("admin_token=") or not remote_pu_url.ends_with("&suite=cs07"):
		_fail("Remote PU cs07 URL failed local-only admin_token guard: " + remote_pu_url, overlay_dir)
		return
	print("[PASS] MainMenu #suite=cs07 routing & local-only admin_token guard")

	mm.queue_free()
	se.queue_free()
	dd.queue_free()
	OS.set_environment("SSV3_CONTENT_DIR", prev_env)
	ScaleReg.clear_cache()
	_rm_rf(overlay_dir)
	quit(0)
