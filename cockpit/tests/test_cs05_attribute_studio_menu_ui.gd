extends SceneTree
## CS-05 Headless Godot MainMenu Attribute Pack Discovery & #suite=cs05 Routing Test (ADR-100):
## Verifies:
## 1. MainMenu.open_creation_suite(true, "cs05") routes to /creator#suite=cs05 in standalone mode
##    and respects local-only admin_token guards on Persistent Universe URLs.
## 2. MainMenu.reload_custom_attribute_packs() discovers valid custom content/attributes/*.json packs
##    from an isolated SSV3_CONTENT_DIR while rejecting 'stock_canonical' shadowing and malformed files.
## 3. Selecting a custom Attribute Pack includes "attribute_pack" in build_launch_config(), whereas
##    selecting "stock_canonical" omits "attribute_pack" to preserve stock sorties untouched.

const MainMenuScript = preload("res://menu/main_menu.gd")


func _init() -> void:
	call_deferred("_run")


func _fail(msg: String) -> void:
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


func _run() -> void:
	var tmp_root := OS.get_environment("TMPDIR")
	if tmp_root.is_empty():
		tmp_root = "/tmp"
	var overlay_dir := tmp_root.path_join("ssv3_godot_cs05_%d" % OS.get_process_id())
	var attr_dir := overlay_dir.path_join("attributes")
	DirAccess.make_dir_recursive_absolute(attr_dir)

	# Write one valid custom pack, one attempted stock shadow, and one malformed JSON
	var valid_pack := {
		"pack_id": "custom_frontier_rules_01",
		"title": "Frontier Scarcity Rules",
		"factions": {"tycho_union": {"title": "Tycho", "initial_reputation": 10}},
		"difficulty_presets": {"spacer": {"title": "Spacer", "payout_scale": 1.4}},
	}
	var f1 := FileAccess.open(attr_dir.path_join("custom_frontier_rules_01.json"), FileAccess.WRITE)
	f1.store_string(JSON.stringify(valid_pack))
	f1.close()

	var shadow_pack := {
		"pack_id": "stock_canonical",
		"title": "Illegal Shadow",
		"factions": {"tycho_union": {}},
		"difficulty_presets": {"spacer": {}},
	}
	var f2 := FileAccess.open(attr_dir.path_join("stock_canonical.json"), FileAccess.WRITE)
	f2.store_string(JSON.stringify(shadow_pack))
	f2.close()

	var f3 := FileAccess.open(attr_dir.path_join("broken.json"), FileAccess.WRITE)
	f3.store_string("{not_valid_json")
	f3.close()

	OS.set_environment("SSV3_CONTENT_DIR", overlay_dir)

	var mm := MainMenuScript.new()
	root.add_child(mm)

	# 1. Verify #suite=cs05 URL routing & local-only admin_token guard
	mm._pu_last_online = false
	var standalone_url: String = mm.open_creation_suite(true, "cs05")
	if not standalone_url.ends_with("/creator#suite=cs05"):
		_rm_rf(overlay_dir)
		_fail("Expected standalone cs05 URL to end with /creator#suite=cs05, got: " + standalone_url)
		return

	mm._pu_last_online = true
	mm._pu_url_edit.text = "http://127.0.0.1:8770"
	mm._pu_tok_edit.text = "acc_captain.cap_secret"
	mm._pu_admin_token = "acc_admin.adm_secret"
	var local_pu_url: String = mm.open_creation_suite(true, "cs05")
	if not local_pu_url.contains("admin_token=acc_admin.adm_secret") or not local_pu_url.ends_with("&suite=cs05"):
		_rm_rf(overlay_dir)
		_fail("Expected local PU cs05 URL to include admin_token and &suite=cs05, got: " + local_pu_url)
		return

	mm._pu_url_edit.text = "https://pu.example.org:8770"
	var remote_pu_url: String = mm.open_creation_suite(true, "cs05")
	if remote_pu_url.contains("admin_token=") or not remote_pu_url.ends_with("&suite=cs05"):
		_rm_rf(overlay_dir)
		_fail("Remote PU cs05 URL failed local-only admin_token guard: " + remote_pu_url)
		return

	# 2. Verify custom Attribute Pack discovery & launch config wiring
	var count: int = mm.reload_custom_attribute_packs()
	if count != 1:
		_rm_rf(overlay_dir)
		_fail("Expected exactly 1 valid custom attribute pack (rejecting stock shadow & broken JSON), got: %d" % count)
		return

	var default_cfg: Dictionary = mm.build_launch_config()
	if default_cfg.has("attribute_pack"):
		_rm_rf(overlay_dir)
		_fail("Expected default stock_canonical launch config to omit attribute_pack")
		return

	mm.select_attribute_pack("custom_frontier_rules_01")
	var custom_cfg: Dictionary = mm.build_launch_config()
	if str(custom_cfg.get("attribute_pack", "")) != "custom_frontier_rules_01":
		_rm_rf(overlay_dir)
		_fail("Expected custom launch config to include attribute_pack=custom_frontier_rules_01, got: " + JSON.stringify(custom_cfg))
		return

	mm.select_tab("persistent")
	if mm._attr_pack_row.visible:
		_rm_rf(overlay_dir)
		_fail("Expected RULES PACK row hidden on persistent tab")
		return
	mm.select_tab("skirmish")
	if not mm._attr_pack_row.visible:
		_rm_rf(overlay_dir)
		_fail("Expected RULES PACK row visible on skirmish tab when custom pack exists")
		return

	mm.queue_free()
	_rm_rf(overlay_dir)
	print("[PASS] CS-05 MainMenu Attribute Pack discovery, launch wiring & #suite=cs05 routing")
	quit(0)
