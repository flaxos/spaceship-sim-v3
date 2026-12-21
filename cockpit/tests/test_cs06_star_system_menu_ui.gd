extends SceneTree
## CS-06 Headless Godot MainMenu Star System Catalogue Discovery & #suite=cs06 Routing Test (ADR-101):
## Verifies:
## 1. MainMenu.open_creation_suite(true, "cs06") routes to /creator#suite=cs06 in standalone mode
##    and respects local-only admin_token guards on Persistent Universe URLs.
## 2. MainMenu.reload_custom_catalogues() discovers valid custom content/catalogues/*.json star systems
##    from an isolated SSV3_CONTENT_DIR while rejecting stock catalogue IDs ('sol', 'ceres', etc.)
##    and malformed files.
## 3. Selecting a custom star system updates active_pu_catalogue_id and populates PersistentCatalogueSelect,
##    while falling back cleanly to 'sol' when given an unknown ID.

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
	var overlay_dir := tmp_root.path_join("ssv3_godot_cs06_%d" % OS.get_process_id())
	var cat_dir := overlay_dir.path_join("catalogues")
	DirAccess.make_dir_recursive_absolute(cat_dir)

	var valid_cat := {
		"catalogue_id": "custom_tau_ceti_01",
		"title": "Tau Ceti Frontier Sector",
		"bodies": [{"body_id": "tau_ceti", "name": "Tau Ceti", "kind": "STAR", "parent_id": null}],
		"stations": [{"station_id": "eden_low_gateway", "name": "Eden Low Gateway", "parent_body_id": "tau_ceti"}],
	}
	var f1 := FileAccess.open(cat_dir.path_join("custom_tau_ceti_01.json"), FileAccess.WRITE)
	f1.store_string(JSON.stringify(valid_cat))
	f1.close()

	var shadow_sol := {
		"catalogue_id": "sol",
		"title": "Illegal Sol Shadow",
		"bodies": [{"body_id": "sol", "kind": "STAR"}],
		"stations": [{"station_id": "fake_st", "parent_body_id": "sol"}],
	}
	var f2 := FileAccess.open(cat_dir.path_join("sol.json"), FileAccess.WRITE)
	f2.store_string(JSON.stringify(shadow_sol))
	f2.close()

	var f3 := FileAccess.open(cat_dir.path_join("corrupt.json"), FileAccess.WRITE)
	f3.store_string("{broken_json")
	f3.close()

	OS.set_environment("SSV3_CONTENT_DIR", overlay_dir)

	var mm := MainMenuScript.new()
	root.add_child(mm)

	# 1. Verify #suite=cs06 URL routing & local-only admin_token guard
	mm._pu_last_online = false
	var standalone_url: String = mm.open_creation_suite(true, "cs06")
	if not standalone_url.ends_with("/creator#suite=cs06"):
		_rm_rf(overlay_dir)
		_fail("Expected standalone cs06 URL to end with /creator#suite=cs06, got: " + standalone_url)
		return

	mm._pu_last_online = true
	mm._pu_url_edit.text = "http://127.0.0.1:8770"
	mm._pu_tok_edit.text = "acc_captain.cap_secret"
	mm._pu_admin_token = "acc_admin.adm_secret"
	var local_pu_url: String = mm.open_creation_suite(true, "cs06")
	if not local_pu_url.contains("admin_token=acc_admin.adm_secret") or not local_pu_url.ends_with("&suite=cs06"):
		_rm_rf(overlay_dir)
		_fail("Expected local PU cs06 URL to include admin_token and &suite=cs06, got: " + local_pu_url)
		return

	mm._pu_url_edit.text = "https://pu.example.org:8770"
	var remote_pu_url: String = mm.open_creation_suite(true, "cs06")
	if remote_pu_url.contains("admin_token=") or not remote_pu_url.ends_with("&suite=cs06"):
		_rm_rf(overlay_dir)
		_fail("Remote PU cs06 URL failed local-only admin_token guard: " + remote_pu_url)
		return

	# 2. Verify custom Star System catalogue discovery & selector wiring
	var count: int = mm.reload_custom_catalogues()
	if count != 1:
		_rm_rf(overlay_dir)
		_fail("Expected exactly 1 valid custom star system catalogue (rejecting stock 'sol' shadow & corrupt JSON), got: %d" % count)
		return

	if mm.active_pu_catalogue_id != "sol":
		_rm_rf(overlay_dir)
		_fail("Expected default active_pu_catalogue_id == 'sol', got: " + mm.active_pu_catalogue_id)
		return

	if mm._pu_cat_opt == null or mm._pu_cat_opt.item_count != 3:
		_rm_rf(overlay_dir)
		_fail("Expected PersistentCatalogueSelect to contain 3 items (sol, ceres, custom_tau_ceti_01)")
		return

	mm.select_pu_catalogue("custom_tau_ceti_01")
	if mm.active_pu_catalogue_id != "custom_tau_ceti_01":
		_rm_rf(overlay_dir)
		_fail("Expected active_pu_catalogue_id == 'custom_tau_ceti_01', got: " + mm.active_pu_catalogue_id)
		return

	mm.select_pu_catalogue("nonexistent_system")
	if mm.active_pu_catalogue_id != "sol":
		_rm_rf(overlay_dir)
		_fail("Expected unknown catalogue selection to fall back safely to 'sol', got: " + mm.active_pu_catalogue_id)
		return

	mm.queue_free()
	_rm_rf(overlay_dir)
	print("[PASS] CS-06 MainMenu Star System catalogue discovery, PU selector & #suite=cs06 routing")
	quit(0)
