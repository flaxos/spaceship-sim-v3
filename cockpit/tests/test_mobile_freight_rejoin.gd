extends SceneTree

const PuClient = preload("res://pu_client.gd")
const HelmScene = preload("res://helm.tscn")


func _initialize() -> void:
	call_deferred("_run")


func _until(condition: Callable, timeout_ms: int = 6000) -> bool:
	var deadline := Time.get_ticks_msec() + timeout_ms
	while not condition.call():
		if Time.get_ticks_msec() >= deadline:
			return false
		await process_frame
	return true


func _require(ok: bool, message: String) -> bool:
	if not ok:
		push_error(message)
		quit(1)
	return ok


func _run() -> void:
	var helm := HelmScene.instantiate()
	root.add_child(helm)
	var hud: MobilePuHud = helm._mobile_hud
	var client: PuClient = helm._pu_client
	hud._url_edit.text = OS.get_environment("SSV3_TEST_PU_URL")
	hud._tok_edit.text = OS.get_environment("SSV3_TEST_PU_TOKEN")
	hud._ship_edit.text = "hesper_01"
	var connect_button: Button = hud._root.find_child("ConnectPuButton", true, false)
	connect_button.pressed.emit()
	if not _require(await _until(func() -> bool:
		return client.is_online_fresh() and client.is_ws_subscribed() 			and "Unload freight" in hud._voyage_lbl.text and not client.latest_career_opener.is_empty()
	), "Docked mobile cockpit must load freight and career data: " + hud._voyage_lbl.text):
		return
	var contract: Dictionary = _freight(client)
	if not _require(not contract.is_empty() and int(contract["loaded_minor"]) > 0, "Expected loaded Ceres freight"):
		return
	var clock_before := float(hud._last_orbital["sim_time_s"])
	var session_before := client.session_id()
	if not _require(not client.is_helm_holder() and hud._helm_btn.text == "Claim Helm", "Connect must start as observer"):
		return
	hud._helm_btn.pressed.emit()
	if not _require(await _until(func() -> bool: return client.is_helm_holder() and hud._helm_btn.text == "Arm drive"),
		"First tap must claim Helm and offer a separate arm action"):
		return
	if not _require(not client.is_armed(), "Claim must leave Helm disarmed"):
		return
	hud._helm_btn.pressed.emit()
	if not _require(await _until(func() -> bool: return client.is_armed()), "Second tap must arm Helm"):
		return
	hud.show_connect_screen(true)
	var disconnect_button: Button = hud._root.find_child("DisconnectPuButton", true, false)
	disconnect_button.pressed.emit()
	if not _require(not client.active and "Offline" in hud._conn_lbl.text and hud._helm_btn.disabled,
		"Disconnect must show offline and disable Helm"):
		return

	await create_timer(1.25).timeout
	# Reopen the real cockpit scene. It must reload the saved Connect form.
	helm.queue_free()
	await process_frame
	helm = HelmScene.instantiate()
	root.add_child(helm)
	hud = helm._mobile_hud
	client = helm._pu_client
	connect_button = hud._root.find_child("ConnectPuButton", true, false)
	connect_button.pressed.emit()
	if not _require(await _until(func() -> bool:
		return client.is_online_fresh() and client.is_ws_subscribed() and "Unload freight" in hud._voyage_lbl.text
	), "Saved Connect form must return to the live job: " + hud._voyage_lbl.text):
		return
	if not _require(client.ship_id == "hesper_01" and hud._last_orbital["docked_station_id"] == "ceres_high_depot",
		"Rejoin must preserve ship and dock"):
		return
	var returned := _freight(client)
	for field in ["contract_id", "status", "assigned_ship_id", "loaded_minor", "delivered_minor"]:
		if not _require(returned.get(field) == contract[field], "Freight changed while disconnected: " + field):
			return
	var clock_after := float(hud._last_orbital["sim_time_s"])
	if not _require(clock_after > clock_before, "Clock must advance while disconnected (%s → %s)" % [clock_before, clock_after]):
		return
	if not _require(client.session_id() != session_before and not client.is_helm_holder()
		and not client.is_armed() and hud._helm_btn.text == "Claim Helm",
		"Rejoin must require an explicit reclaim"):
		return
	hud._helm_btn.pressed.emit()
	if not _require(await _until(func() -> bool: return client.is_helm_holder() and hud._helm_btn.text == "Arm drive"),
		"Reclaim must work"):
		return
	if not _require(not client.is_armed(), "Reclaim must leave Helm disarmed"):
		return
	hud.open_drawer("TRADE")
	var panel: Control = helm._cic_holotable.orbital_panel
	var guide: Label = panel.find_child("PuCeresCareerMessage", true, false)
	var deliver: Button = panel.find_child("PuMissionPrimaryBtn", true, false)
	if not _require(await _until(func() -> bool:
		return guide != null and "Hard latch confirmed" in guide.text and deliver != null and not deliver.disabled
	), "Trade card should show the settled berth and deliver action after rejoin"):
		return
	deliver.pressed.emit()
	if not _require(await _until(func() -> bool:
		return "Freight landed" in guide.text and "return load" in guide.text
	, 14000), "Trade card should show the real settlement and return decision. Readout: " + guide.text + " | " + hud._conn_lbl.text):
		return
	print("MOBILE FREIGHT REJOIN PASS")
	quit()


func _freight(client: PuClient) -> Dictionary:
	for contract: Dictionary in client.latest_contracts:
		if contract.get("contract_id") == "ctr_ceres_water_01":
			return contract
	return {}
