extends SceneTree
## PU-20 Headless Godot UI Test:
## Verifies:
## 1. ScaleRegistry 1:1 prospect_barge -> wreck_hulk mapping and realistic tether_attach_range_m (>85m).
## 2. PuClient stale-server capability detection + humanized refit/clock error messages.
## 3. OrbitalTransferPanel 1-click FILL TANK (FULL) button signal + amber stale-server warning banner.
## 4. MainMenu PILOT2 local role button presence for multi-connection testing.

const ScaleReg = preload("res://scale_registry.gd")
const PuClient = preload("res://pu_client.gd")
const OrbitalPanel = preload("res://orbital_transfer_panel.gd")
const MainMenuScript = preload("res://menu/main_menu.gd")


func _init() -> void:
	call_deferred("_run")


func _run() -> void:
	# 1. ScaleRegistry realistic 1:1 tether ranges
	var barge_key: String = ScaleReg.resolve_track_model_key("prospect_barge_01", {"kind": "salvage"})
	if barge_key != "wreck_hulk":
		push_error("FAIL: Expected prospect_barge_01 -> wreck_hulk, got " + barge_key)
		quit(1)
		return
	var r_m1: float = ScaleReg.tether_attach_range_m("lab_courier", "prospect_barge_01", {"kind": "salvage"})
	if r_m1 < 85.0 or r_m1 > 95.0:
		push_error("FAIL: Expected Mission 1 tether range ~86.5m, got %.2f" % r_m1)
		quit(1)
		return
	var r_hauler: float = ScaleReg.tether_attach_range_m("heavy_tug", "cryo_hauler_09", {"kind": "ship"})
	if r_hauler < 160.0:
		push_error("FAIL: Expected heavy_tug -> cryo_hauler_09 tether range >=160m, got %.2f" % r_hauler)
		quit(1)
		return
	print("[PASS] ScaleRegistry prospect_barge -> wreck_hulk & tether ranges (M1=%.1fm, hauler=%.1fm)" % [r_m1, r_hauler])

	# 2. PuClient stale-server detection & humanized error formatting
	var old_warn: String = PuClient.build_outdated_server_warning({"universe_id": "ceres_persistent_01"})
	if not old_warn.contains("OLDER PU SERVER"):
		push_error("FAIL: Missing stale-server warning for pre-PU-20 universe payload: " + old_warn)
		quit(1)
		return
	var ok_warn: String = PuClient.build_outdated_server_warning({
		"universe_id": "ceres_persistent_01",
		"server_capabilities": {
			"server_build": "pu-20",
			"epstein_torch": true,
			"refit_drive": true,
			"allowed_rates": [1, 2, 4, 8, 16, 64, 256],
		},
	})
	if not ok_warn.is_empty():
		push_error("FAIL: Unexpected stale-server warning for PU-20 payload: " + ok_warn)
		quit(1)
		return
	var err_refit: String = PuClient.format_action_error("service_refit_drive", 400, {"reason": "unsupported_service:refit_drive"})
	if not err_refit.contains("Restart"):
		push_error("FAIL: Expected restart guidance on unsupported_service:refit_drive, got: " + err_refit)
		quit(1)
		return
	var err_clk_old: String = PuClient.format_action_error("clock", 400, {"error": "rate_not_qualified"})
	if not err_clk_old.contains("Restart"):
		push_error("FAIL: Expected restart guidance on rate_not_qualified, got: " + err_clk_old)
		quit(1)
		return
	var err_clk_arm: String = PuClient.format_action_error("clock", 409, {"error": "unsafe_rate_manual_or_hazard_active"})
	if not err_clk_arm.contains("disarm"):
		push_error("FAIL: Expected disarm guidance on unsafe_rate_manual_or_hazard_active, got: " + err_clk_arm)
		quit(1)
		return
	print("[PASS] PuClient stale-server detection and humanized refit/clock error formatting")

	# 3. OrbitalTransferPanel FILL TANK (FULL) button & amber stale-server warning banner
	var panel: PanelContainer = OrbitalPanel.new()
	panel.custom_minimum_size = Vector2(1280, 760)
	panel.size = Vector2(1280, 760)
	root.add_child(panel)
	await process_frame
	await process_frame

	var got_svcs: Array[String] = []
	panel.station_service_requested.connect(func(svc: String) -> void: got_svcs.push_back(svc))
	panel.set_orbital_snapshot({
		"ship_id": "hesper_01",
		"docked_station_id": "ceres_high_depot",
		"main_fuel_kg": 565.0,
		"main_fuel_cap_kg": 2800.0,
		"server_outdated_warning": old_warn,
		"auth_error": "",
	})
	await process_frame
	if panel._refuel_full_btn == null or panel._refuel_full_btn.disabled:
		push_error("FAIL: FILL TANK (FULL) button should exist and be enabled while docked")
		quit(1)
		return
	panel._refuel_full_btn.pressed.emit()
	if got_svcs != ["refuel_main_full"]:
		push_error("FAIL: Expected station_service_requested ['refuel_main_full'], got " + str(got_svcs))
		quit(1)
		return
	if not panel._auth_bar.visible or panel._resync_btn.visible or not panel._auth_bar_lbl.text.contains("OLDER PU SERVER"):
		push_error("FAIL: Expected amber stale-server warning bar without RE-SYNC button")
		quit(1)
		return
	if not panel._status_lbl.text.contains("565.0/2800"):
		push_error("FAIL: Expected tank capacity readout in status label, got: " + panel._status_lbl.text)
		quit(1)
		return
	panel.set_orbital_snapshot({
		"ship_id": "hesper_01",
		"docked_station_id": "",
		"main_fuel_kg": 2800.0,
		"main_fuel_cap_kg": 2800.0,
		"server_outdated_warning": "",
		"auth_error": "",
	})
	await process_frame
	if not panel._refuel_full_btn.disabled or panel._auth_bar.visible:
		push_error("FAIL: FILL TANK should disable when undocked and stale warning bar should hide when cleared")
		quit(1)
		return
	panel.queue_free()
	await process_frame
	print("[PASS] OrbitalTransferPanel FILL TANK (FULL), tank cap readout & stale-server warning banner")

	# 4. MainMenu PILOT2 local profile button present for multi-client testing
	var menu: Control = MainMenuScript.new()
	root.add_child(menu)
	await process_frame
	if not menu._pu_role_btns.has("pilot2") or not menu._pu_role_btns.has("captain"):
		push_error("FAIL: MainMenu missing pilot2 or captain role button: " + str(menu._pu_role_btns.keys()))
		quit(1)
		return
	menu.queue_free()
	await process_frame
	print("[PASS] MainMenu includes PILOT2 local role button alongside CAPTAIN/CREW/ADMIN")
	quit(0)
