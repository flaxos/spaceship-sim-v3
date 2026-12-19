extends SceneTree
## CS-01 Headless Godot UI & 1:1 Scale Registry Test (ADR-095):
## Verifies:
## 1. ScaleRegistry loads custom hull manifests from SSV3_CONTENT_DIR (custom 64m length, visual_model, LARGE_CIC).
## 2. ScaleRegistry.register_dynamic_hull resolves remote Wire v=3 custom hull geometry without local file access.
## 3. DrydockHangar discovers custom hulls & custom loadouts from overlay, renders <visual_model>.glb scaled to 64.0m,
##    and updates live 1:1 drydock readouts.
## 4. MainMenu exposes CREATION SUITE launcher and custom hull hardpoint compatibility checks.

const ScaleReg = preload("res://scale_registry.gd")
const AssetLoader = preload("res://asset_loader.gd")
const DrydockScript = preload("res://menu/drydock_hangar.gd")
const MainMenuScript = preload("res://menu/main_menu.gd")


func _init() -> void:
	call_deferred("_run")


func _cleanup_dir(dir_path: String) -> void:
	for sub in ["hulls", "loadouts"]:
		var sdir := dir_path.path_join(sub)
		var da := DirAccess.open(sdir)
		if da != null:
			da.list_dir_begin()
			var f := da.get_next()
			while not f.is_empty():
				if not da.current_is_dir():
					da.remove(f)
				f = da.get_next()
			da.list_dir_end()
		DirAccess.remove_absolute(sdir)
	DirAccess.remove_absolute(dir_path)


func _run() -> void:
	var prev_env := OS.get_environment("SSV3_CONTENT_DIR")
	var temp_overlay := OS.get_user_data_dir().path_join("cs01_test_overlay_%d" % Time.get_ticks_msec())
	DirAccess.make_dir_recursive_absolute(temp_overlay.path_join("hulls"))
	DirAccess.make_dir_recursive_absolute(temp_overlay.path_join("loadouts"))

	var custom_hull_doc := {
		"hull_id": "custom_valkyrie_cruiser",
		"title": "Valkyrie Strike Cruiser",
		"role_class": "gunship",
		"visual_model": "bastion_gunship",
		"dry_mass_kg": 2400.0,
		"main_fuel_cap_kg": 650.0,
		"rcs_fuel_cap_kg": 100.0,
		"main_max_n": 65000.0,
		"main_ve": 2745862.0,
		"rcs_max_n": 1400.0,
		"rcs_torque_nm": 2200.0,
		"max_safe_g": 2.8,
		"reactor_max_mw": 32.0,
		"heatsink_max_k": 640.0,
		"radiator_area_m2": 80.0,
		"banks": {"a": {"rated_fraction": 0.5, "heat_multiplier": 1.0}, "b": {"rated_fraction": 0.5, "heat_multiplier": 1.0}},
		"hardpoints": {"pd_turrets": 4, "railguns": 2, "torpedo_tubes": 2, "cm_racks": 16, "tether_winch": 1},
		"geometry": {
			"dimensions_m": [64.0, 18.0, 16.0],
			"bounding_radius_m": 34.5,
			"bridge_class": "LARGE_CIC",
			"bridge_eye_offset_m": [14.0, 0.0, 7.0],
			"dock_collar_offset_m": [32.0, 0.0, 0.0],
			"drive_bell_offset_m": [-32.0, 0.0, 0.0],
			"tether_hardpoint_m": [28.0, 0.0, -2.8],
			"muzzle_offsets_m": {"railgun": [[30.5, -1.2, -1.8], [30.5, 1.2, -1.8]], "pdc": [[11.5, 6.4, 5.1]]},
		},
		"enabled_seats": ["helm", "engineering", "ops", "command", "tactical"],
	}
	var hf := FileAccess.open(temp_overlay.path_join("hulls/custom_valkyrie_cruiser.json"), FileAccess.WRITE)
	hf.store_string(JSON.stringify(custom_hull_doc, "  "))
	hf.close()

	var custom_loadout_doc := {
		"loadout_id": "custom_patrol_fit",
		"title": "Deep Patrol Sabot Pack",
		"requires_hardpoint": "railguns",
		"requires_min_count": 2,
		"dry_mass_delta_kg": 150.0,
		"main_fuel_cap_delta_kg": 200.0,
	}
	var lf := FileAccess.open(temp_overlay.path_join("loadouts/custom_patrol_fit.json"), FileAccess.WRITE)
	lf.store_string(JSON.stringify(custom_loadout_doc, "  "))
	lf.close()

	OS.set_environment("SSV3_CONTENT_DIR", temp_overlay)
	ScaleReg.clear_cache()

	# 1. ScaleRegistry loads custom 64m hull & dynamic Wire v=3 hull
	var spec := ScaleReg.hull_spec("custom_valkyrie_cruiser")
	if absf(float(spec.get("length_m", 0.0)) - 64.0) > 0.1 or str(spec.get("visual_model", "")) != "bastion_gunship":
		push_error("FAIL: ScaleRegistry custom hull spec mismatch: " + JSON.stringify(spec))
		_cleanup_dir(temp_overlay)
		quit(1)
		return
	ScaleReg.register_dynamic_hull("remote_wire_frigate", {"dimensions_m": [74.0, 20.0, 18.0], "bridge_class": "MEDIUM_DECK"}, "corvette_escort")
	var dyn_spec := ScaleReg.hull_spec("remote_wire_frigate")
	if absf(float(dyn_spec.get("length_m", 0.0)) - 74.0) > 0.1 or str(dyn_spec.get("visual_model", "")) != "corvette_escort":
		push_error("FAIL: ScaleRegistry dynamic hull spec mismatch: " + JSON.stringify(dyn_spec))
		_cleanup_dir(temp_overlay)
		quit(1)
		return
	print("[PASS] ScaleRegistry custom overlay & dynamic Wire v=3 hull geometry")

	# 2. DrydockHangar discovers custom hull & custom loadout and scales 3D turntable rig to 64.0m
	var dd := DrydockScript.new()
	root.add_child(dd)
	if dd.custom_hull_count != 1:
		push_error("FAIL: Expected custom_hull_count == 1, got %d" % dd.custom_hull_count)
		_cleanup_dir(temp_overlay)
		quit(1)
		return
	dd.select_hull("custom_valkyrie_cruiser")
	dd.select_loadout("custom_patrol_fit")
	if dd.selected_hull != "custom_valkyrie_cruiser" or dd.selected_loadout != "custom_patrol_fit":
		push_error("FAIL: Drydock failed to select custom hull/loadout: %s / %s" % [dd.selected_hull, dd.selected_loadout])
		_cleanup_dir(temp_overlay)
		quit(1)
		return
	if dd._turntable_pivot == null or dd._turntable_pivot.get_child_count() != 1:
		push_error("FAIL: Drydock 3D turntable did not mount visual_model .glb for custom hull")
		_cleanup_dir(temp_overlay)
		quit(1)
		return
	var mounted := dd._turntable_pivot.get_child(0) as Node3D
	var raw_aabb := AssetLoader.measure_node_aabb(mounted)
	var scaled_z_m := raw_aabb.size.z * mounted.scale.z
	if absf(scaled_z_m - 64.0) > 1.5:
		push_error("FAIL: Expected Drydock 3D turntable model Z length ~64.0m, got %.2fm" % scaled_z_m)
		_cleanup_dir(temp_overlay)
		quit(1)
		return
	if not dd._spec_lbl.text.contains("64m L"):
		push_error("FAIL: Expected Drydock spec readout to report 64m L, got: " + dd._spec_lbl.text)
		_cleanup_dir(temp_overlay)
		quit(1)
		return
	print("[PASS] DrydockHangar custom hull + custom loadout discovery & 64.0m 1:1 3D turntable")

	# 3. MainMenu CREATION SUITE URL & custom hull scenario compatibility
	var mm := MainMenuScript.new()
	root.add_child(mm)
	var creator_url: String = mm.open_creation_suite(true)
	if not creator_url.ends_with("/creator"):
		push_error("FAIL: Expected MainMenu.open_creation_suite(true) to end with /creator, got " + creator_url)
		_cleanup_dir(temp_overlay)
		quit(1)
		return
	var compat_combat: String = mm._is_custom_hull_compatible("encounter_01", "custom_valkyrie_cruiser")
	var compat_rescue: String = mm._is_custom_hull_compatible("rescue_01", "custom_valkyrie_cruiser")
	if not compat_combat.is_empty() or not compat_rescue.is_empty():
		push_error("FAIL: Expected custom_valkyrie_cruiser compatible with combat & rescue, got '%s' / '%s'" % [compat_combat, compat_rescue])
		_cleanup_dir(temp_overlay)
		quit(1)
		return
	print("[PASS] MainMenu CREATION SUITE launcher & custom hull scenario compatibility")

	mm.queue_free()
	dd.queue_free()
	OS.set_environment("SSV3_CONTENT_DIR", prev_env)
	ScaleReg.clear_cache()
	_cleanup_dir(temp_overlay)
	quit(0)
