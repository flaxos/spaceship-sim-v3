extends SceneTree
## Live Godot-to-Python PU-07 Integration Test:
## Boots real Helm scene (or PuClient + CicOverlay), fires join_persistent_requested against a live
## PersistentApiGateway, verifies real HTTP /ready + /state + /plans + /trajectory + /approve!

const HelmScene = preload("res://helm.tscn")

var _url := ""
var _token := ""
var _ship := "hesper_01"


func _init() -> void:
	_url = OS.get_environment("PU_TEST_URL")
	_token = OS.get_environment("PU_TEST_TOKEN")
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
		push_error("Missing --url or --token")
		quit(2)
		return

	var helm := HelmScene.instantiate()
	root.add_child(helm)
	await process_frame
	await process_frame

	# 1. Trigger join_persistent_requested directly through MainMenu -> helm._enter_persistent_universe!
	var snap_box := {"snap": {}}
	helm._pu_client.state_updated.connect(func(s: Dictionary) -> void: snap_box["snap"] = s)
	helm._main_menu.join_persistent_requested.emit({
		"server_url": _url,
		"account_token": _token,
		"ship_id": _ship,
	})
	await process_frame

	if not (helm._cic_holotable.visible and helm._cic_holotable.orbital_panel.visible):
		push_error("FAIL: join_persistent_requested did not open CIC ORBITAL VIEW")
		quit(1)
		return

	# 2. Wait for real HTTP GET /ready + /api/v2/ships/hesper_01/state
	var got_state := await _wait_for(func() -> bool:
		return str(snap_box["snap"].get("docked_station_id", "")) == "ceres_low_depot"
	, 8.0)
	if not got_state:
		push_error("FAIL: PuClient never received initial docked state: " + str(snap_box["snap"]))
		quit(1)
		return
	print("[PASS] Live Godot Helm -> PuClient fetched hesper_01 docked at ceres_low_depot")

	# 3. Click COMPUTE TRANSFER PLANS via OrbitalTransferPanel signal -> real HTTP POST /plans + GET /trajectory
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

	# 4. Approve BALANCED candidate over real HTTP POST /api/v2/plans/{id}/approve!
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

	# 5. Return to Main Menu cleanly (disconnects PuClient without killing server!)
	helm._cic_holotable.orbital_panel.return_to_menu_requested.emit()
	await process_frame
	if not (helm._main_menu.visible and not helm._pu_client.active):
		push_error("FAIL: return_to_menu_requested did not return cleanly to MainMenu")
		quit(1)
		return
	print("[PASS] Return to Main Menu cleanly disconnected PuClient while leaving PU server running")

	helm.queue_free()
	quit(0)
