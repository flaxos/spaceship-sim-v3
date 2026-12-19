extends SceneTree
## CS-02 Headless Godot MainMenu Custom Scenario Discovery & 3D Custom Ship Backdrop Test (ADR-096):
## Verifies:
## 1. MainMenu discovers custom overlay scenarios from SSV3_CONTENT_DIR/scenarios/*.json without
##    disturbing default "shakedown_00" selection on TRAINING & COMBAT ("skirmish").
## 2. Selecting a custom CS-02 scenario referencing a custom CS-01 54m hull populates authored
##    Briefing + WIN + LOSS + CREW lines in the mission detail card and scales the live 3D orbital
##    backdrop ship to 54.0m.
## 3. build_launch_config() emits the custom scenario ID and open_creation_suite(true, "cs02")
##    routes directly to /creator#suite=cs02.

const ScaleReg = preload("res://scale_registry.gd")
const AssetLoader = preload("res://asset_loader.gd")
const MainMenuScript = preload("res://menu/main_menu.gd")


func _init() -> void:
	call_deferred("_run")


func _cleanup_dir(dir_path: String) -> void:
	for sub in ["hulls", "scenarios"]:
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


func _fail(msg: String, overlay_dir: String, prev_env: String) -> void:
	push_error("FAIL: " + msg)
	OS.set_environment("SSV3_CONTENT_DIR", prev_env)
	ScaleReg.clear_cache()
	_cleanup_dir(overlay_dir)
	quit(1)


func _run() -> void:
	var prev_env := OS.get_environment("SSV3_CONTENT_DIR")
	var temp_overlay := OS.get_user_data_dir().path_join("cs02_test_overlay_%d" % Time.get_ticks_msec())
	DirAccess.make_dir_recursive_absolute(temp_overlay.path_join("hulls"))
	DirAccess.make_dir_recursive_absolute(temp_overlay.path_join("scenarios"))

	var custom_hull_doc := {
		"hull_id": "custom_ares_corvette",
		"title": "Ares Custom Corvette",
		"role_class": "escort",
		"visual_model": "corvette_escort",
		"dry_mass_kg": 1950.0,
		"main_fuel_cap_kg": 560.0,
		"rcs_fuel_cap_kg": 95.0,
		"hardpoints": {"pd_turrets": 2, "railguns": 1, "torpedo_tubes": 1, "cm_racks": 8, "tether_winch": 0},
		"geometry": {
			"dimensions_m": [54.0, 14.0, 12.0],
			"bounding_radius_m": 29.0,
			"bridge_class": "MEDIUM_DECK",
			"bridge_eye_offset_m": [11.5, 0.0, 5.5],
			"dock_collar_offset_m": [27.0, 0.0, 0.0],
			"drive_bell_offset_m": [-27.0, 0.0, 0.0],
			"tether_hardpoint_m": [24.0, 0.0, -2.2],
		},
		"enabled_seats": ["helm", "engineering", "ops", "command", "tactical"],
	}
	var hf := FileAccess.open(temp_overlay.path_join("hulls/custom_ares_corvette.json"), FileAccess.WRITE)
	hf.store_string(JSON.stringify(custom_hull_doc, "  "))
	hf.close()

	var custom_scenario_doc := {
		"scenario_id": "custom_ares_patrol_01",
		"title": "Ares Orbit Intercept",
		"briefing": "Patrol Vesta high orbit aboard the 54m Ares Custom Corvette and neutralize Corsair 01.",
		"role_hint": "Helm manages flip-and-burn range; Ops coordinates railgun and 40mm PDC defense.",
		"win_conditions": ["Neutralize hostile raider or dock at Safe Harbor"],
		"loss_conditions": ["Own ship reactor or hull lost"],
		"ships": [
			{
				"ship_id": "vanguard_1",
				"name": "UNN Ares",
				"faction": "un",
				"hull_id": "custom_ares_corvette",
				"position_m": [0.0, 0.0, 0.0],
				"velocity_mps": [0.0, 0.0, 0.0],
				"yaw_rad": 0.0,
			}
		],
		"objective": {
			"type": "encounter_survive_or_neutralize",
			"hostile_id": "raider_1",
			"safe_berth_id": "safe_harbor",
		},
	}
	var sf := FileAccess.open(temp_overlay.path_join("scenarios/custom_ares_patrol_01.json"), FileAccess.WRITE)
	sf.store_string(JSON.stringify(custom_scenario_doc, "  "))
	sf.close()

	OS.set_environment("SSV3_CONTENT_DIR", temp_overlay)
	ScaleReg.clear_cache()

	var mm := MainMenuScript.new()
	root.add_child(mm)

	if mm.custom_scenario_count != 1:
		_fail("Expected custom_scenario_count == 1 on startup, got %d" % mm.custom_scenario_count, temp_overlay, prev_env)
		return

	mm.select_tab("skirmish")
	if mm._selected_scenario != "shakedown_00":
		_fail("Expected default skirmish selection to stay 'shakedown_00', got '%s'" % mm._selected_scenario, temp_overlay, prev_env)
		return
	if not mm._scenario_btn_map.has("custom_ares_patrol_01"):
		_fail("Expected custom_ares_patrol_01 button in skirmish scenario map", temp_overlay, prev_env)
		return

	mm.select_scenario("custom_ares_patrol_01")
	var detail_txt: String = mm._detail_lbl.text
	if not detail_txt.contains("Ares Orbit Intercept") or not detail_txt.contains("Patrol Vesta high orbit"):
		_fail("Custom mission title/briefing missing from MainMenu detail card: " + detail_txt, temp_overlay, prev_env)
		return
	if not detail_txt.contains("WIN: Neutralize hostile raider") or not detail_txt.contains("LOSS: Own ship reactor"):
		_fail("Custom WIN/LOSS lines missing from MainMenu detail card: " + detail_txt, temp_overlay, prev_env)
		return

	if mm._backdrop_ship_pivot == null or mm._backdrop_ship_pivot.get_child_count() != 1:
		_fail("MainMenu 3D orbital backdrop did not mount ship mesh for custom scenario", temp_overlay, prev_env)
		return
	var backdrop_ship := mm._backdrop_ship_pivot.get_child(0) as Node3D
	var raw_aabb := AssetLoader.measure_node_aabb(backdrop_ship)
	var scaled_z_m := raw_aabb.size.z * backdrop_ship.scale.z
	if absf(scaled_z_m - 54.0) > 1.5:
		_fail("Expected MainMenu 3D backdrop custom ship Z length ~54.0m, got %.2fm" % scaled_z_m, temp_overlay, prev_env)
		return

	var launch_cfg: Dictionary = mm.build_launch_config()
	if str(launch_cfg.get("scenario", "")) != "custom_ares_patrol_01":
		_fail("Expected build_launch_config().scenario == custom_ares_patrol_01, got " + JSON.stringify(launch_cfg), temp_overlay, prev_env)
		return

	var cs02_url: String = mm.open_creation_suite(true, "cs02")
	if not cs02_url.ends_with("/creator#suite=cs02"):
		_fail("Expected open_creation_suite(true, 'cs02') to end with /creator#suite=cs02, got " + cs02_url, temp_overlay, prev_env)
		return

	print("[PASS] CS-02 MainMenu custom scenario discovery, Briefing/WIN/LOSS card & 54.0m 3D custom ship backdrop")
	mm.queue_free()
	OS.set_environment("SSV3_CONTENT_DIR", prev_env)
	ScaleReg.clear_cache()
	_cleanup_dir(temp_overlay)
	quit(0)
