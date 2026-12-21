extends SceneTree
## CS-04 Headless Godot MainMenu Live Director Routing & Local-Only Admin Token Guard Test (ADR-099):
## Verifies:
## 1. MainMenu.open_creation_suite(true, "cs04") routes to /creator#suite=cs04 in standalone mode.
## 2. When connected to a local loopback PU server (127.0.0.1:8770) with local _pu_admin_token available,
##    open_creation_suite(true, "cs04") includes admin_token= and &suite=cs04 so Boss-Mode Live Director
##    authenticates seamlessly for the local host.
## 3. When connected to a non-loopback remote PU server, _pu_admin_token is NEVER leaked into the URL.

const MainMenuScript = preload("res://menu/main_menu.gd")


func _init() -> void:
	call_deferred("_run")


func _fail(msg: String) -> void:
	push_error("FAIL: " + msg)
	quit(1)


func _run() -> void:
	var mm := MainMenuScript.new()
	root.add_child(mm)

	# 1. Standalone Creation Suite routing to CS-04
	mm._pu_last_online = false
	var standalone_url: String = mm.open_creation_suite(true, "cs04")
	if not standalone_url.ends_with("/creator#suite=cs04"):
		_fail("Expected standalone cs04 URL to end with /creator#suite=cs04, got: " + standalone_url)
		return

	# 2. Local loopback PU server includes local admin_token + suite=cs04
	mm._pu_last_online = true
	mm._pu_url_edit.text = "http://127.0.0.1:8770"
	mm._pu_tok_edit.text = "acc_captain.cap_secret"
	mm._pu_admin_token = "acc_admin.adm_secret"
	var local_pu_url: String = mm.open_creation_suite(true, "cs04")
	if not local_pu_url.begins_with("http://127.0.0.1:8770/creator#"):
		_fail("Expected local PU creator URL on :8770, got: " + local_pu_url)
		return
	if not local_pu_url.contains("admin_token=acc_admin.adm_secret") or not local_pu_url.ends_with("&suite=cs04"):
		_fail("Expected local PU creator URL to include admin_token and &suite=cs04, got: " + local_pu_url)
		return

	# 3. Non-loopback remote PU server NEVER leaks local _pu_admin_token
	mm._pu_url_edit.text = "http://192.168.1.50:8770"
	var remote_pu_url: String = mm.open_creation_suite(true, "cs04")
	if remote_pu_url.contains("admin_token="):
		_fail("Remote PU URL leaked local _pu_admin_token: " + remote_pu_url)
		return
	if not remote_pu_url.ends_with("&suite=cs04"):
		_fail("Expected remote PU URL to end with &suite=cs04, got: " + remote_pu_url)
		return

	print("[PASS] CS-04 MainMenu Live Director #suite=cs04 routing & local-only admin_token guard")
	mm.queue_free()
	quit(0)
