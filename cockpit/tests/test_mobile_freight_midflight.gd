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
				and hud._helm_btn.text == "CLAIM HELM"
			print("MOBILE FREIGHT MIDFLIGHT ", hud._voyage_lbl.text)
			quit(0 if valid else 1)
			return
	push_error("Midflight rejoin timed out. HUD: " + hud._voyage_lbl.text)
	quit(1)
