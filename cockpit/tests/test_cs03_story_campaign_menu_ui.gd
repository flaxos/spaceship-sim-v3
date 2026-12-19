extends SceneTree
## CS-03 Headless Godot MainMenu Custom Campaign Arc Discovery & 3D Custom Ship Backdrop Test (ADR-098):
## Verifies:
## 1. MainMenu discovers custom overlay campaigns from SSV3_CONTENT_DIR/campaigns/*.json while keeping
##    stock "iron_in_the_dust" ("campaign_m01" + 14 missions) active by default on CAMPAIGN.
## 2. Selecting a custom CS-03 branching campaign referencing CS-02 custom scenarios and a CS-01
##    40m custom hull populates the Act/Mission buttons (with [BRANCH] indicator), renders custom
##    narrative briefing + ARC NOTE + BRANCHES summary, scales the 3D orbital backdrop ship to 40.0m,
##    and emits campaign_id + entry scenario in build_launch_config().
## 3. open_creation_suite(true, "cs03") routes directly to /creator#suite=cs03.

const ScaleReg = preload("res://scale_registry.gd")
const AssetLoader = preload("res://asset_loader.gd")
const MainMenuScript = preload("res://menu/main_menu.gd")


func _init() -> void:
	call_deferred("_run")


func _cleanup_dir(dir_path: String) -> void:
	for sub in ["hulls", "scenarios", "campaigns"]:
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
	var temp_overlay := OS.get_user_data_dir().path_join("cs03_test_overlay_%d" % Time.get_ticks_msec())
	DirAccess.make_dir_recursive_absolute(temp_overlay.path_join("hulls"))
	DirAccess.make_dir_recursive_absolute(temp_overlay.path_join("scenarios"))
	DirAccess.make_dir_recursive_absolute(temp_overlay.path_join("campaigns"))

	var custom_hull_doc := {
		"hull_id": "custom_shadow_sloop",
		"title": "Shadow Sloop 40m",
		"role_class": "recon",
		"visual_model": "kestrel_recon",
		"dry_mass_kg": 1200.0,
		"main_fuel_cap_kg": 440.0,
		"rcs_fuel_cap_kg": 70.0,
		"hardpoints": {"pd_turrets": 1, "railguns": 1, "torpedo_tubes": 1, "cm_racks": 6, "tether_winch": 0},
		"geometry": {
			"dimensions_m": [40.0, 11.0, 9.0],
			"bounding_radius_m": 21.5,
			"bridge_class": "SMALL_CANOPY",
			"bridge_eye_offset_m": [8.5, 0.0, 3.8],
			"dock_collar_offset_m": [20.0, 0.0, 0.0],
			"drive_bell_offset_m": [-20.0, 0.0, 0.0],
			"tether_hardpoint_m": [18.0, 0.0, -1.6],
		},
		"enabled_seats": ["helm", "engineering", "ops", "command"],
	}
	var hf := FileAccess.open(temp_overlay.path_join("hulls/custom_shadow_sloop.json"), FileAccess.WRITE)
	hf.store_string(JSON.stringify(custom_hull_doc, "  "))
	hf.close()

	for pair in [
		["custom_arc_m01", "Pallas Blockade Run", "Spoof MERCHANT IFF past Syndicate Picket Alpha."],
		["custom_arc_m02", "Vesta Vault Extraction", "Recover the encrypted gunship black box above Vesta."],
	]:
		var sdoc := {
			"scenario_id": pair[0],
			"title": pair[1],
			"briefing": pair[2],
			"role_hint": "Ops + Command · Monitor radio hails [F2]",
			"win_conditions": ["Complete narrative objective"],
			"loss_conditions": ["Own ship mission-killed"],
			"ship": {"id": "player_1", "hull_id": "custom_shadow_sloop", "position_m": [0.0, 0.0, 0.0], "velocity_mps": [0.0, 0.0, 0.0]},
			"objective": {"type": "encounter_survive_or_neutralize", "hostile_id": "raider_1", "safe_id": "nav_1"},
		}
		var sf := FileAccess.open(temp_overlay.path_join("scenarios/%s.json" % pair[0]), FileAccess.WRITE)
		sf.store_string(JSON.stringify(sdoc, "  "))
		sf.close()

	var custom_camp_doc := {
		"campaign_id": "custom_pallas_shadows",
		"title": "Shadows Over Pallas",
		"subtitle": "2-Act Custom Branching Belt Arc",
		"starting_credits": 700,
		"entry_node_id": "node_m01",
		"missions": [
			{
				"node_id": "node_m01",
				"mission_num": 1,
				"act": 1,
				"act_title": "Deception",
				"scenario_id": "custom_arc_m01",
				"title": "Pallas Blockade Run",
				"default_hull": "custom_shadow_sloop",
				"coop": false,
				"brief": "Slip through the Pallas blockade to unlock the Vesta vault coordinates.",
				"next_mission_rules": [
					{"label": "Cover Intact", "when": {"flag_set": {"passed_iff": true}}, "next_node_id": "node_m02"}
				],
				"default_next_node_id": "node_m02",
			},
			{
				"node_id": "node_m02",
				"mission_num": 2,
				"act": 2,
				"act_title": "Payoff",
				"scenario_id": "custom_arc_m02",
				"title": "Vesta Vault Extraction",
				"default_hull": "custom_shadow_sloop",
				"coop": false,
				"brief": "Extract the black box before Syndicate reinforcements arrive.",
				"next_mission_rules": [],
				"default_next_node_id": null,
			},
		],
		"endings": [{"ending_id": "GHOST_VICTORY", "title": "Ghost Victory", "summary": "Clean extraction.", "when": {}}],
	}
	var cf := FileAccess.open(temp_overlay.path_join("campaigns/custom_pallas_shadows.json"), FileAccess.WRITE)
	cf.store_string(JSON.stringify(custom_camp_doc, "  "))
	cf.close()

	OS.set_environment("SSV3_CONTENT_DIR", temp_overlay)
	ScaleReg.clear_cache()

	var mm := MainMenuScript.new()
	root.add_child(mm)

	if mm.custom_campaign_count != 1:
		_fail("Expected custom_campaign_count == 1, got %d" % mm.custom_campaign_count, temp_overlay, prev_env)
		return
	if mm.active_campaign_id != "iron_in_the_dust" or mm._selected_scenario != "campaign_m01":
		_fail("Expected default campaign to remain iron_in_the_dust / campaign_m01, got %s / %s" % [mm.active_campaign_id, mm._selected_scenario], temp_overlay, prev_env)
		return

	mm.select_campaign("custom_pallas_shadows")
	if mm.active_campaign_id != "custom_pallas_shadows" or mm._selected_scenario != "custom_arc_m01":
		_fail("Expected select_campaign to activate custom_pallas_shadows / custom_arc_m01, got %s / %s" % [mm.active_campaign_id, mm._selected_scenario], temp_overlay, prev_env)
		return
	if not mm._scenario_btn_map.has("custom_arc_m01") or not mm._scenario_btn_map.has("custom_arc_m02"):
		_fail("Expected custom campaign mission buttons in _scenario_btn_map", temp_overlay, prev_env)
		return

	var detail_txt: String = mm._detail_lbl.text
	if not detail_txt.contains("Spoof MERCHANT IFF") or not detail_txt.contains("BRANCHES: Cover Intact -> node_m02"):
		_fail("Expected custom campaign briefing + BRANCHES summary in MainMenu detail card, got:\n" + detail_txt, temp_overlay, prev_env)
		return

	if mm._backdrop_ship_pivot == null or mm._backdrop_ship_pivot.get_child_count() != 1:
		_fail("MainMenu 3D orbital backdrop did not mount ship mesh for custom campaign node", temp_overlay, prev_env)
		return
	var backdrop_ship := mm._backdrop_ship_pivot.get_child(0) as Node3D
	var raw_aabb := AssetLoader.measure_node_aabb(backdrop_ship)
	var scaled_z_m := raw_aabb.size.z * backdrop_ship.scale.z
	if absf(scaled_z_m - 40.0) > 1.5:
		_fail("Expected MainMenu 3D backdrop custom campaign ship Z length ~40.0m, got %.2fm" % scaled_z_m, temp_overlay, prev_env)
		return

	var launch_cfg: Dictionary = mm.build_launch_config()
	if str(launch_cfg.get("campaign_id", "")) != "custom_pallas_shadows" or str(launch_cfg.get("scenario", "")) != "custom_arc_m01":
		_fail("Unexpected build_launch_config() for custom campaign: " + JSON.stringify(launch_cfg), temp_overlay, prev_env)
		return

	var cs03_url: String = mm.open_creation_suite(true, "cs03")
	if not cs03_url.ends_with("/creator#suite=cs03"):
		_fail("Expected open_creation_suite(true, 'cs03') to end with /creator#suite=cs03, got " + cs03_url, temp_overlay, prev_env)
		return

	print("[PASS] CS-03 MainMenu custom campaign arc discovery, branching card & 40.0m 3D custom ship backdrop")
	mm.queue_free()
	OS.set_environment("SSV3_CONTENT_DIR", prev_env)
	ScaleReg.clear_cache()
	_cleanup_dir(temp_overlay)
	quit(0)
