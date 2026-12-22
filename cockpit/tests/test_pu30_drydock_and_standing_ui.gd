extends SceneTree
## PU-30 · Native Godot PU Drydock 3.0 Loadout Outfitting, Shipyard Hull Purchase & Standing UI test (ADR-118).

const PuClient = preload("res://pu_client.gd")
const OrbitalTransferPanel = preload("res://orbital_transfer_panel.gd")

var failures: Array[String] = []


func _initialize() -> void:
	call_deferred("run")


func check(ok: bool, msg: String) -> void:
	if not ok:
		failures.append(msg)


func run() -> void:
	# 1. Verify PuClient forwards loadout_id in build_flight_snapshot() & drydock in combined snapshot
	var client := PuClient.new()
	root.add_child(client)
	client.ship_id = "hesper_01"
	var my_sess := client.session_id()
	client.latest_universe = {"epoch": "pu30", "clock": {"tick_index": 1200, "sim_time_ns": "24000000000", "rate_num": 1}}
	client.latest_raw_state = {
		"ship_id": "hesper_01",
		"hull_id": "lab_courier",
		"epoch": "pu30",
		"armed": false,
		"seat_owners": {"helm": my_sess, "engineering": null, "ops": null, "command": null},
		"orbital_state": {
			"fidelity": "DOCKED",
			"docked_station_id": "ceres_low_depot",
			"docked_berth_id": "berth_alpha",
			"profile_id": "epstein_torch",
			"q_wxyz": [1.0, 0.0, 0.0, 0.0],
			"omega_rad_s": [0.0, 0.0, 0.0],
			"engineering": {"main_fuel_kg": 2800.0, "main_fuel_cap_kg": 2800.0, "rcs_fuel_kg": 150.0, "rcs_fuel_cap_kg": 150.0, "temp_k": 310.0, "hull_integrity": 1.0},
		},
		"bridge_view": {
			"origin_frame_id": "BCI:ceres",
			"frame_revision": 12,
			"combat": {
				"loadout_id": "cargo_pod",
				"weapon_mount": "FIXED_FORWARD",
				"weapon_gimbal_deg": 0.0,
				"hud_bus_online": true,
			},
			"telemetry": {
				"heading_deg": 90.0, "pitch_deg": 0.0, "roll_deg": 0.0,
				"velocity_frame": "ROTATING_BERTH", "hud_rel_velocity_mps": [0.0, 0.0, 0.0],
				"body_orbit_velocity_mps": [0.0, 290.0, 0.0], "speed_mps": 0.0, "range_m": 0.0,
				"closing_mps": 0.0, "altitude_m": 230270.0, "accel_g": 0.0, "delivered": 0.0,
				"nav_guidance": {"brake_state": "STATIONARY"},
			},
		},
	}
	client.latest_drydock = {
		"ok": true,
		"ship_id": "hesper_01",
		"hull_id": "lab_courier",
		"loadout_id": "cargo_pod",
		"weapon_mount": "FIXED_FORWARD",
		"docked_station_id": "ceres_low_depot",
		"station_faction_id": "ceres_combine",
		"station_faction_name": "Ceres Combine",
		"station_standing": {"points": 12, "tier": "TRUSTED", "discount_pct": 5},
		"open_berths": 1,
		"quote_revision": 4,
		"loadouts": [
			{"loadout_id": "standard", "title": "Standard Baseline Fit", "equipped": false, "eligible": true, "cost_cr": 47.5},
			{"loadout_id": "cargo_pod", "title": "External Salvage Cargo Pod", "equipped": true, "eligible": false, "refusal_reason": "already_equipped", "cost_cr": 342.0},
		],
		"shipyard_hulls": [
			{"hull_id": "heavy_tug", "name": "Heavy Tug", "eligible": true, "cost_cr": 2280.0},
			{"hull_id": "bastion_gunship", "name": "Bastion Gunship", "eligible": false, "refusal_reason": "reputation_required", "cost_cr": 3990.0},
		],
	}
	var snap: Dictionary = client.build_flight_snapshot()
	var mock_dd: Dictionary = client.latest_drydock.duplicate(true)
	check(str(snap.get("loadout_id", "")) == "cargo_pod", "PuClient must forward loadout_id == cargo_pod")
	client.queue_free()
	await process_frame

	# 2. Verify OrbitalTransferPanel renders Drydock 3.0 standing, loadout & hull purchase controls and emits signals
	var panel := OrbitalTransferPanel.new()
	root.add_child(panel)
	root.size = Vector2i(1280, 760)
	await process_frame

	var refit_emitted: Array[String] = []
	var buy_emitted: Array[String] = []
	panel.loadout_refit_requested.connect(func(lid: String) -> void: refit_emitted.append(lid))
	panel.purchase_ship_requested.connect(func(hid: String, drv: String) -> void: buy_emitted.append("%s:%s" % [hid, drv]))

	panel.set_orbital_snapshot({
		"connected": true,
		"lifecycle": "RUNNING",
		"ship_id": "hesper_01",
		"fidelity": "DOCKED",
		"docked_station_id": "ceres_low_depot",
		"docked_berth_id": "berth_alpha",
		"orbital_state": {"fidelity": "DOCKED", "docked_station_id": "ceres_low_depot", "profile_id": "epstein_torch", "position_m": [700000.0, 0.0, 0.0], "velocity_mps": [0.0, 290.0, 0.0]},
		"drydock": mock_dd,
	})
	await process_frame

	check(panel._drydock_standing_lbl != null and "Ceres Combine" in panel._drydock_standing_lbl.text and "TRUSTED" in panel._drydock_standing_lbl.text,
		"Drydock standing label must show faction & tier (got: %s)" % (panel._drydock_standing_lbl.text if panel._drydock_standing_lbl else "null"))
	check(panel._loadout_refit_opt != null and panel._loadout_refit_opt.item_count == 2, "Loadout selector must populate 2 drydock loadouts")
	check(panel._buy_hull_opt != null and panel._buy_hull_opt.item_count == 2, "Shipyard hull selector must populate 2 hulls")
	check(not panel._refit_loadout_btn.disabled, "Refit loadout button must be enabled when docked")
	check(not panel._buy_ship_btn.disabled, "Buy ship button must be enabled when docked")

	panel._loadout_refit_opt.select(0)
	panel._refit_loadout_btn.pressed.emit()
	panel._buy_hull_opt.select(0)
	panel._buy_ship_btn.pressed.emit()

	check(refit_emitted == ["standard"], "Loadout refit button must emit loadout_refit_requested('standard'), got %s" % str(refit_emitted))
	check(buy_emitted == ["heavy_tug:epstein_torch"], "Buy ship button must emit purchase_ship_requested('heavy_tug', 'epstein_torch'), got %s" % str(buy_emitted))

	# Verify 1.45x scaling runs cleanly without errors
	panel.apply_scale(1.45)
	await process_frame

	panel.queue_free()
	await process_frame

	if failures.is_empty():
		print("PASS test_pu30_drydock_and_standing_ui")
		quit(0)
	else:
		for f in failures:
			printerr("FAIL: ", f)
		quit(1)
