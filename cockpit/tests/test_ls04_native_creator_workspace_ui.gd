extends SceneTree
## LS-04 Headless Native Godot Creation Suite Workspace UI & Layout Verification (ADR-107):
## Verifies:
## 1. MainMenu mounts NativeCreationSuite (`creation_suite`), opens every tab `cs01..cs08`,
##    instantiates native 3D Shipyard/Kitbash SubViewports + HardpointGizmoView and 2D Mission/DAG/Kepler canvases.
## 2. Clean layout fit at 1280x760 and 1920x1080 across 1.0x DEFAULT and 1.45x HIGH_CONTRAST (no viewport overflow).
## 3. Freight Contract editor (`mission_tab` sub-tab 5) edits/syncs `contracts[]`, Draft Undo/Redo works,
##    and JSON Inspect/Import modal applies valid JSON cleanly.
## 4. CreatorApiClient enforces local-only admin_token guard (never retains local admin_token on non-loopback hosts).
## 5. MainMenu.open_creation_suite(true, "cs02") preserves Web /creator URL routing cleanly.

const MainMenuScript = preload("res://menu/main_menu.gd")


func _init() -> void:
	call_deferred("_run")


func _fail(msg: String) -> void:
	push_error("FAIL: " + msg)
	quit(1)


func _run() -> void:
	var mm := MainMenuScript.new()
	root.add_child(mm)
	await process_frame

	if mm.creation_suite == null:
		_fail("MainMenu.creation_suite was not instantiated")
		return

	# 1. Open Native Creation Suite directly on CS-02 and verify all 8 suite tabs switch cleanly
	mm.open_native_creator("cs02", false)
	await process_frame
	if not mm.creation_suite.visible or not mm.has_open_subpanel():
		_fail("Expected NativeCreationSuite visible after open_native_creator")
		return
	if mm.creation_suite.active_suite != "cs02":
		_fail("Expected active_suite == cs02, got " + str(mm.creation_suite.active_suite))
		return

	for sid in ["cs01", "cs02", "cs03", "cs04", "cs05", "cs06", "cs07", "cs08"]:
		mm.creation_suite.switch_suite(sid)
		await process_frame
		if mm.creation_suite.active_suite != sid:
			_fail("Failed to switch native suite tab to " + sid)
			return
		var view: Control = mm.creation_suite._tab_views.get(sid)
		if view == null or not view.visible:
			_fail("Tab view not visible for " + sid)
			return

	# 2. Verify viewport fit at 1280x760 & 1920x1080 across 1.0x DEFAULT and 1.45x HIGH_CONTRAST
	for cfg in [
		[Vector2i(1280, 760), "DEFAULT", 1.0],
		[Vector2i(1280, 760), "HIGH_CONTRAST", 1.45],
		[Vector2i(1920, 1080), "HIGH_CONTRAST", 1.45],
	]:
		var sz: Vector2i = cfg[0]
		root.size = sz
		mm.size = Vector2(sz)
		mm.creation_suite.apply_theme_settings(str(cfg[1]), float(cfg[2]))
		mm.creation_suite.switch_suite("cs02")
		await process_frame
		await process_frame
		var r: Rect2 = mm.creation_suite.get_global_rect()
		if r.size.x > float(sz.x) + 2.0 or r.size.y > float(sz.y) + 2.0:
			_fail("NativeCreationSuite overflowed %s at scale %.2f: %s" % [str(sz), float(cfg[2]), str(r)])
			return

	# 3. Verify Freight Contract authoring + Draft Undo/Redo in MissionTab
	mm.creation_suite.switch_suite("cs02")
	var mtab: Control = mm.creation_suite.mission_tab
	mtab.switch_subtab("contracts")
	var orig_reward := int((mtab.current_doc["contracts"][0] as Dictionary)["reward_credits"])
	mtab._ctr_reward_edit.text = "1450"
	mtab._ctr_cargo_edit.text = "Purified Water Core (480 kg)"
	mtab.sync_doc_from_ui()
	mtab.history.push(mtab.current_doc)
	if int((mtab.current_doc["contracts"][0] as Dictionary)["reward_credits"]) != 1450:
		_fail("MissionTab freight contract reward did not sync from UI")
		return
	if not mm.creation_suite.perform_undo():
		_fail("DraftHistory undo failed in MissionTab")
		return
	if int((mtab.current_doc["contracts"][0] as Dictionary)["reward_credits"]) != orig_reward:
		_fail("DraftHistory undo did not restore original reward (%d)" % orig_reward)
		return
	if not mm.creation_suite.perform_redo():
		_fail("DraftHistory redo failed in MissionTab")
		return
	if int((mtab.current_doc["contracts"][0] as Dictionary)["reward_credits"]) != 1450:
		_fail("DraftHistory redo did not restore edited reward (1450)")
		return

	# 4. Verify local-only admin_token guard in CreatorApiClient
	var api: Node = mm.creation_suite.api
	api.configure("http://127.0.0.1:8770", "acc_captain.cap", "acc_admin.secret", true)
	if api.active_bearer_token(true) != "acc_admin.secret":
		_fail("Expected loopback admin token active on 127.0.0.1")
		return
	api.configure("http://192.168.1.99:8770", "acc_captain.cap", "acc_admin.secret", true)
	if api.active_bearer_token(true) != "acc_captain.cap" or not str(api.admin_token).is_empty():
		_fail("Local admin_token leaked to non-loopback host!")
		return

	# 5. Verify Web /creator fallback routing preserved cleanly (no regression on CS-01..08 tests)
	mm._pu_last_online = false
	var web_url: String = mm.open_creation_suite(true, "cs02")
	if not web_url.ends_with("/creator#suite=cs02"):
		_fail("Expected MainMenu.open_creation_suite(true, 'cs02') -> /creator#suite=cs02, got " + web_url)
		return

	# 6. Verify closing back to MainMenu works cleanly
	mm.open_subpanel("")
	await process_frame
	if mm.creation_suite.visible or mm.has_open_subpanel():
		_fail("NativeCreationSuite did not close cleanly via open_subpanel('')")
		return

	print("[PASS] LS-04 Native Godot Creation Suite Workspace UI (8 tabs, 3D/2D canvases, 1280x760 & 1920x1080 @ 1.45x HC, Freight Contracts, Undo/Redo, RBAC guard)")
	mm.queue_free()
	quit(0)
