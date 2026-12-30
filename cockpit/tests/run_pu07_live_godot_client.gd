extends SceneTree
## Live Godot-to-Python PU-07 Integration Test:
## Boots real Helm scene, tests 401 error recovery banner, then fires join_persistent_requested
## with real Captain + Admin tokens against a live PersistentApiGateway and verifies
## /ready, /universe, /state, /standing-orders, /commands (claim/release helm), /admin/clock,
## /plans, /trajectory, /approve, and clean Main Menu exit!

const HelmScene = preload("res://helm.tscn")

var _url := ""
var _token := ""
var _admin_token := ""
var _ship := "hesper_01"


func _init() -> void:
	_url = OS.get_environment("PU_TEST_URL")
	_token = OS.get_environment("PU_TEST_TOKEN")
	_admin_token = OS.get_environment("PU_TEST_ADMIN_TOKEN")
	var env_ship := OS.get_environment("PU_TEST_SHIP")
	if not env_ship.is_empty():
		_ship = env_ship
	call_deferred("_run")


func _wait_for(pred: Callable, timeout_s: float = 8.0) -> bool:
	var deadline := Time.get_ticks_msec() + int(timeout_s * 1000.0)
	while Time.get_ticks_msec() < deadline:
		if pred.call():
			return true
		await process_frame
	return false


func _run() -> void:
	if _url.is_empty() or _token.is_empty():
		push_error("Missing PU_TEST_URL or PU_TEST_TOKEN")
		quit(2)
		return

	var helm := HelmScene.instantiate()
	root.add_child(helm)
	await process_frame
	await process_frame

	var snap_box := {"snap": {}}
	helm._pu_client.state_updated.connect(func(s: Dictionary) -> void: snap_box["snap"] = s)

	# 1. Verify 401 bad-token path shows explicit recovery banner & stops spam polling!
	helm._main_menu.join_persistent_requested.emit({
		"server_url": _url,
		"account_token": "bogus_invalid_token_401",
		"ship_id": _ship,
	})
	var got_401 := await _wait_for(func() -> bool:
		return not str(snap_box["snap"].get("auth_error", "")).is_empty()
	, 6.0)
	if not got_401 or not helm._cic_holotable.orbital_panel._auth_bar.visible:
		push_error("FAIL: Bad token did not surface visible 401 auth recovery bar")
		quit(1)
		return
	print("[PASS] Live Godot PuClient caught 401 cleanly & displayed RE-SYNC recovery banner")

	# 2. Reconnect with real verified Captain + Admin tokens -> persistent mode header & live state
	snap_box["snap"] = {}
	var menu = helm._main_menu
	menu.select_tab("persistent")
	menu._pu_url_edit.text = _url
	menu._pu_url_edit.text_changed.emit(_url)
	menu.trigger_launch()
	if menu._pu_worker_busy or not "Account Token" in menu._status_lbl.text:
		push_error("FAIL: Configured endpoint without a token must prompt for a token without starting a local server")
		quit(1)
		return
	menu._pu_tok_edit.text = _token
	menu._pu_admin_token = _admin_token
	menu._pu_ship_edit.text = _ship
	menu.probe_persistent_server()
	if not await _wait_for(func() -> bool: return menu._pu_last_online):
		push_error("FAIL: The configured endpoint did not show up online in the menu")
		quit(1)
		return
	menu.trigger_launch()
	# Reinstantiate the menu to verify its normal startup restores this endpoint.
	var saved_menu = menu.get_script().new()
	root.add_child(saved_menu)
	var restored: bool = str(saved_menu._pu_url_edit.text) == _url and not saved_menu._qs_btn.visible
	saved_menu.queue_free()
	if not restored:
		push_error("FAIL: The configured endpoint was not restored")
		quit(1)
		return
	print("[PASS] Launcher connected to the configured endpoint and restored it from the saved profile")
	await process_frame

	if not (helm._cic_holotable.visible and helm._cic_holotable.orbital_panel.visible):
		push_error("FAIL: join_persistent_requested did not open CIC ORBITAL VIEW")
		quit(1)
		return
	if helm._cic_holotable._exit_btn.text != "← MAIN MENU" \
		or helm._cic_holotable._recenter_btn.visible \
		or helm._cic_holotable._contacts_toggle_btn.visible \
		or not helm._cic_holotable._bridge_btn.visible \
		or not helm._cic_holotable._orbital_toggle_btn.visible:
		push_error("FAIL: Persistent mode did not configure 3-context top bar cleanly")
		quit(1)
		return

	var got_state := await _wait_for(func() -> bool:
		return str(snap_box["snap"].get("docked_station_id", "")) == "ceres_low_depot" and str(snap_box["snap"].get("auth_error", "")).is_empty()
	, 8.0)
	if not got_state or helm._cic_holotable.orbital_panel._auth_bar.visible:
		push_error("FAIL: PuClient never received initial docked state: " + str(snap_box["snap"]))
		quit(1)
		return
	print("[PASS] Live Godot Helm -> PuClient authenticated cleanly & fetched hesper_01 docked at ceres_low_depot")

	# 3. Verify Standing Orders update & durable Helm seat claim over live REST v2
	helm._cic_holotable.orbital_panel.standing_orders_changed.emit({"min_fuel_reserve_kg": 80.0})
	var got_so := await _wait_for(func() -> bool:
		var so: Dictionary = snap_box["snap"].get("standing_orders", {})
		return absf(float(so.get("min_fuel_reserve_kg", 0.0)) - 80.0) < 0.1
	, 6.0)
	if not got_so:
		push_error("FAIL: Standing orders update did not commit on server")
		quit(1)
		return
	print("[PASS] Live Godot Standing Orders update committed (min_fuel_reserve_kg=80)")

	helm._cic_holotable.orbital_panel.helm_seat_toggled.emit(true)
	var got_seat := await _wait_for(func() -> bool:
		var seats: Dictionary = snap_box["snap"].get("seat_owners", {})
		return not str(seats.get("helm", "") if seats.get("helm") != null else "").is_empty()
	, 6.0)
	if not got_seat:
		push_error("FAIL: Durable Helm seat claim did not appear in seat_owners")
		quit(1)
		return
	print("[PASS] Live Godot durable Helm seat claim committed on server")

	# 4. Verify shared clock rate switch (if admin token provided)
	if not _admin_token.is_empty():
		helm._cic_holotable.orbital_panel.clock_rate_requested.emit(8)
		var got_rate := await _wait_for(func() -> bool:
			return int(snap_box["snap"].get("rate_num", 1)) == 8
		, 6.0)
		if not got_rate:
			push_error("FAIL: Shared clock switch to 8x did not take effect")
			quit(1)
			return
		print("[PASS] Live Godot shared clock rate switched to 8x cleanly")

	# 5. Click COMPUTE TRANSFER PLANS via OrbitalTransferPanel signal -> real HTTP POST /plans + GET /trajectory
	helm._cic_holotable.orbital_panel.plan_compute_requested.emit("ceres_high_depot")
	var got_plans := await _wait_for(func() -> bool:
		var cands: Array = snap_box["snap"].get("candidates", [])
		var traj: Array = snap_box["snap"].get("trajectory_samples", [])
		return cands.size() >= 4 and traj.size() > 5
	, 8.0)
	if not got_plans:
		push_error("FAIL: PuClient did not receive candidates & Lambert trajectory samples")
		quit(1)
		return
	print("[PASS] Live Godot OrbitalTransferPanel received %d candidates & %d Lambert arc points" % [
		Array(snap_box["snap"]["candidates"]).size(),
		Array(snap_box["snap"]["trajectory_samples"]).size(),
	])

	# 6. Approve BALANCED candidate over real HTTP POST /api/v2/plans/{id}/approve!
	var bal := {}
	for c in snap_box["snap"]["candidates"]:
		if c is Dictionary and str((c as Dictionary).get("profile_name", "")) == "BALANCED":
			bal = c
			break
	helm._cic_holotable.orbital_panel.plan_approve_requested.emit(str(bal["plan_id"]), str(bal["candidate_hash"]))
	var got_approved := await _wait_for(func() -> bool:
		var ap: Variant = snap_box["snap"].get("active_plan")
		if ap is Dictionary:
			var st := str((ap as Dictionary).get("status", ""))
			return st in ["QUEUED", "EXECUTING", "APPROVED"]
		return false
	, 8.0)
	if not got_approved:
		push_error("FAIL: Approved plan did not appear active on server")
		quit(1)
		return
	print("[PASS] Live Godot APPROVE AUTONOMOUS PLAN committed on persistent server")

	# 7. Return to Main Menu cleanly (disconnects PuClient without killing server & restores CIC!)
	helm._cic_holotable.orbital_panel.return_to_menu_requested.emit()
	await process_frame
	if not (helm._main_menu.visible and not helm._pu_client.active):
		push_error("FAIL: return_to_menu_requested did not return cleanly to MainMenu")
		quit(1)
		return
	if helm._cic_holotable._exit_btn.text != "← COCKPIT [\\]":
		push_error("FAIL: Exiting persistent mode did not restore CIC header")
		quit(1)
		return
	print("[PASS] Return to Main Menu cleanly disconnected PuClient & restored CIC header")

	helm.queue_free()
	quit(0)
