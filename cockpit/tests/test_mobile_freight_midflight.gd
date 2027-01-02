extends SceneTree

const HelmScene = preload("res://helm.tscn")
const PuClient = preload("res://pu_client.gd")
const WATER := "ctr_ceres_water_01"

func _initialize() -> void:
	call_deferred("_run")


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

	if OS.get_environment("SSV3_TEST_MOBILE_ACTION") == "load":
		await _load_and_plan(hud, client)
		return

	var plan_id := OS.get_environment("SSV3_TEST_PLAN")
	var clock_before := float(OS.get_environment("SSV3_TEST_CLOCK_S"))
	var deadline := Time.get_ticks_msec() + 8000
	while Time.get_ticks_msec() < deadline:
		await process_frame
		var state: Dictionary = hud._last_orbital
		var plan: Dictionary = state.get("active_plan", {})
		if not (client.is_online_fresh() and client.is_ws_subscribed()
			and plan.get("plan_id") == plan_id and plan.get("status") == "EXECUTING"
			and float(state.get("sim_time_s", 0.0)) > clock_before
			and "Unload after docking" in hud._voyage_lbl.text
			and "Ceres High Depot" in hud._voyage_lbl.text
			and "Water-Ice Resupply" in hud._voyage_lbl.text):
			continue
		for job: Dictionary in client.latest_contracts:
			if job.get("contract_id") != WATER:
				continue
			var valid: bool = job.get("assigned_ship_id") == "hesper_01" \
				and int(job.get("loaded_minor", 0)) == 450_000 \
				and int(job.get("delivered_minor", -1)) == 0 \
				and str(state.get("docked_station_id", "")).is_empty() \
				and not client.is_helm_holder() and not client.is_armed() \
				and hud._helm_btn.text == "Claim Helm"
			hud._drawer_btns["VOYAGE"].pressed.emit()
			valid = valid and hud._workspace._phase_lbl.is_visible_in_tree()
			hud._drawer_btns["ORBITAL"].pressed.emit()
			valid = valid and hud._workspace._map_canvas.is_visible_in_tree()
			valid = valid and hud.close_page() and hud._helm_btn.is_visible_in_tree()
			print("MOBILE FREIGHT MIDFLIGHT ", hud._voyage_lbl.text)
			quit(0 if valid else 1)
			return
	push_error("Midflight rejoin timed out. HUD: " + hud._voyage_lbl.text)
	quit(1)

func _until(predicate: Callable) -> bool:
	var deadline := Time.get_ticks_msec() + 7000
	while Time.get_ticks_msec() < deadline:
		if predicate.call():
			return true
		await create_timer(0.05).timeout
	return false


func _load_and_plan(hud: MobilePuHud, client: PuClient) -> void:
	var panel = hud._workspace
	hud._drawer_btns["TRADE"].pressed.emit()
	if not await _until(func() -> bool: return client.is_ws_subscribed() and WATER in panel.contract_option_ids()):
		push_error("Native Trade page did not receive the Ceres water job.")
		quit(1)
		return
	panel.select_contract(WATER)
	if not panel._accept_ctr_btn.is_visible_in_tree() or panel._accept_ctr_btn.disabled:
		push_error("Native Trade did not enable Reserve for the selected job.")
		quit(1)
		return
	panel._accept_ctr_btn.pressed.emit()
	if not await _until(func() -> bool: return not panel._load_ctr_btn.disabled):
		push_error("Native Load Cargo was not enabled after reservation. " + hud._page_status.text)
		quit(1)
		return
	panel._load_ctr_btn.pressed.emit()
	if not await _until(func() -> bool: return float(hud._last_orbital.get("cargo_mass_kg", 0)) == 450.0):
		push_error("Native Load Cargo did not transfer the contract freight. " + hud._page_status.text)
		quit(1)
		return
	panel._plot_ctr_route_btn.pressed.emit()
	if not panel._plot_btn.is_visible_in_tree() or panel._plot_btn.disabled:
		push_error("Native contract route did not open an actionable Voyage page.")
		quit(1)
		return
	panel._plot_btn.pressed.emit()
	if not await _until(func() -> bool: return not panel._approve_btn.disabled):
		push_error("Native Voyage did not produce an approvable transfer. " + hud._page_status.text)
		quit(1)
		return
	var destination: String = panel.selected_station_id()
	hud._drawer_btns["ORBITAL"].pressed.emit()
	panel.set_map_view_mode("LOCAL")
	if not await _until(func() -> bool: return not _map_station(panel, destination).is_empty()):
		push_error("Native Orbital map did not draw the live destination.")
		quit(1)
		return
	var hit := _map_station(panel, destination)
	if panel.click_map_at(hit["pos"]) != destination or not "Ceres High Depot" in panel._mobile_map_info.text:
		push_error("Native Orbital map did not select the live destination.")
		quit(1)
		return
	hud._drawer_btns["VOYAGE"].pressed.emit()
	if panel.selected_station_id() != destination or panel._approve_btn.disabled:
		push_error("Switching from the map to Voyage lost the route candidates.")
		quit(1)
		return
	print("MOBILE TRADE AND VOYAGE: 450 kg loaded; transfer candidates shown for ", destination)
	quit(0)


func _map_station(panel: Control, station_id: String) -> Dictionary:
	for hit: Dictionary in panel.map_hit_targets():
		if hit.get("station_id") == station_id:
			return hit
	return {}
