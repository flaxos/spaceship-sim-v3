extends SceneTree
## LS-02 · Freight Economy & Career Depth (ADR-105) Native Godot UI Verification Suite:
## 1. Contract Type badge ([SHORTAGE RUN] / [RETURN LOAD]), Grade/Tier/Handling, WHY THIS PAY explanation,
##    cargo and operating cost note, and 7. RETURN LOAD + Round-Trip Est. Net.
## 2. 1-click SELECT RETURN LOAD switches active contract dropdown directly to the matching backhaul.
## 3. Recurring Standing Contract Series dropdown + ENROLL STANDING emits standing_enroll_requested.
## 4. Spot Market Grade/Tier/Handling, price_drivers, OPTIONAL DEFERRED flag & MERCHANT SPECULATION (YOUR CAPITAL) notice.
## 5. Layout stays bounded within 1280x760 at 1.45x HIGH_CONTRAST scale with zero overflow.

const HelmScene = preload("res://helm.tscn")

var _passed := 0
var _failed := 0


func _init() -> void:
	call_deferred("_run")


func _check(cond: bool, msg: String) -> void:
	if cond:
		_passed += 1
		print("[PASS] " + msg)
	else:
		_failed += 1
		push_error("[FAIL] " + msg)
		print("[FAIL] " + msg)


func _run() -> void:
	root.size = Vector2i(1280, 760)
	await process_frame
	var helm := HelmScene.instantiate()
	root.add_child(helm)
	helm.set_process(false)
	await process_frame
	await process_frame

	helm._main_menu.settings_panel.set_palette("HIGH_CONTRAST")
	helm._main_menu.settings_panel.set_ui_scale(1.45)
	helm._cic_holotable.visible = true
	helm._cic_holotable.set_persistent_mode(true)
	helm._layout_cic_panels()
	await process_frame
	await process_frame

	var op: Control = helm._cic_holotable.orbital_panel
	_check(op != null and op.visible, "OrbitalTransferPanel visible in persistent mode")

	var enrolled_series: Array[String] = []
	op.standing_enroll_requested.connect(func(sid: String) -> void: enrolled_series.push_back(sid))

	var snap := {
		"connected": true,
		"ship_id": "hesper_01",
		"ship_visible": true,
		"frame_id": "BCI:ceres",
		"fidelity": "DOCKED",
		"docked_station_id": "ceres_low_depot",
		"docked_berth_id": "berth_alpha",
		"sim_time_s": 1200.0,
		"rate_num": 1,
		"rate_den": 1,
		"paused": false,
		"main_fuel_kg": 610.0,
		"rcs_fuel_kg": 120.0,
		"temp_k": 302.0,
		"wallet_cr": 25000.0,
		"cargo_mass_kg": 0.0,
		"cargo_cap_kg": 2000.0,
		"free_hold_kg": 2000.0,
		"contracts": [
			{
				"contract_id": "ctr_ceres_shortage_01",
				"title": "Shortage Relief Potable Water -> Ceres High Depot",
				"source_station_id": "ceres_low_depot",
				"dest_station_id": "ceres_high_depot",
				"commodity_id": "potable_water_kg",
				"contract_type": "SHORTAGE_RUN",
				"demand_tier": "SURVIVAL",
				"grade": "REFINED",
				"handling_profile": "SEALED_LIFE_SUPPORT",
				"quantity_kg": 200.0,
				"loaded_kg": 0.0,
				"delivered_kg": 0.0,
				"reward_cr": 3100.0,
				"deadline_ns": "604800000000000",
				"status": "OFFERED",
				"card": {
					"contract_type": "SHORTAGE_RUN",
					"demand_tier": "SURVIVAL",
					"cargo": {
						"commodity_id": "potable_water_kg",
						"commodity_name": "Potable Water",
						"grade": "REFINED",
						"demand_tier": "SURVIVAL",
						"handling_profile": "SEALED_LIFE_SUPPORT",
						"quantity_kg": 200.0,
						"unit": "kg",
						"loaded_kg": 0.0,
						"delivered_kg": 0.0,
					},
					"job_reason": "Urgent shortage relief — Ceres High Depot potable water reserve at 18% of target",
					"route": {
						"source_station_id": "ceres_low_depot", "source_station_name": "Ceres Low Depot",
						"source_berth_id": "berth_alpha", "source_berth_name": "Berth Alpha",
						"dest_station_id": "ceres_high_depot", "dest_station_name": "Ceres High Depot",
						"dest_berth_id": "berth_alpha", "dest_berth_name": "Berth Alpha",
					},
					"delivery_window": {"remaining_s": 603600.0, "deadline_sim_days": 7.0, "window_status": "ON_TIME"},
					"financials": {
						"gross_reward_cr": 3100.0, "gross_is_actual": true,
						"estimated_fuel_kg": 18.4, "cargo_mass_fuel_delta_kg": 1.35,
						"estimated_total_cost_cr": 18.4, "estimated_net_pay_cr": 3081.6,
						"round_trip_est_net_cr": 4463.2,
						"trade_mode": "FREIGHT_CONTRACT",
						"pay_explanation": "Handling 68 Cr (REFINED/SEALED LIFE SUPPORT) · Loaded burn 24 Cr (+1.35 kg load delta) · Urgency/risk +74 Cr (SURVIVAL)",
					},
					"return_loads": [
						{
							"contract_id": "ctr_ceres_rations_return_03",
							"commodity_name": "Crew Rations",
							"mass_kg": 120.0,
							"dest_station_name": "Ceres Low Depot",
							"reward_cr": 1400.0,
						}
					],
					"limits": {
						"fits_ship_hold": true, "ship_free_hold_kg": 2000.0,
						"partial_policy_label": "Full lot required",
						"berth_requirement": "Hard collar latch required",
						"limit_warnings": [],
					},
				},
			},
			{
				"contract_id": "ctr_ceres_rations_return_03",
				"title": "Return Load Crew Rations -> Ceres Low Depot",
				"source_station_id": "ceres_high_depot",
				"dest_station_id": "ceres_low_depot",
				"commodity_id": "rations_kg",
				"contract_type": "RETURN_LOAD",
				"demand_tier": "SURVIVAL",
				"grade": "REFINED",
				"handling_profile": "SEALED_LIFE_SUPPORT",
				"quantity_kg": 120.0,
				"loaded_kg": 0.0,
				"delivered_kg": 0.0,
				"reward_cr": 1400.0,
				"deadline_ns": "1209600000000000",
				"status": "OFFERED",
				"card": {
					"contract_type": "RETURN_LOAD",
					"cargo": {"commodity_id": "rations_kg", "commodity_name": "Crew Rations", "grade": "REFINED", "demand_tier": "SURVIVAL", "handling_profile": "SEALED_LIFE_SUPPORT", "quantity_kg": 120.0, "unit": "kg", "loaded_kg": 0.0, "delivered_kg": 0.0},
					"job_reason": "Return-load crew rations for Ceres Low Depot",
					"route": {
						"source_station_id": "ceres_high_depot", "source_station_name": "Ceres High Depot",
						"source_berth_id": "berth_alpha", "source_berth_name": "Berth Alpha",
						"dest_station_id": "ceres_low_depot", "dest_station_name": "Ceres Low Depot",
						"dest_berth_id": "berth_alpha", "dest_berth_name": "Berth Alpha",
					},
					"delivery_window": {"remaining_s": 1208400.0, "deadline_sim_days": 14.0, "window_status": "ON_TIME"},
					"financials": {"gross_reward_cr": 1400.0, "estimated_fuel_kg": 15.0, "estimated_total_cost_cr": 15.0, "estimated_net_pay_cr": 1385.0, "pay_explanation": "Handling 36 Cr · Return load available"},
					"return_loads": [],
					"limits": {"fits_ship_hold": true, "ship_free_hold_kg": 2000.0, "partial_policy_label": "Full lot required", "berth_requirement": "Hard collar latch required", "limit_warnings": []},
				},
			},
		],
		"standing_contracts": [
			{
				"series_id": "std_ceres_ice_shuttle",
				"title": "Ceres Orbital Ice Shuttle (3 Runs)",
				"mass_kg": 180.0,
				"base_reward_cr": 2100.0,
				"next_run_reward_cr": 2100.0,
				"total_runs": 3,
				"completed_runs": 0,
				"status": "AVAILABLE",
				"ship_enrolled": false,
				"source_stock_ready": true,
				"dest_capacity_ready": true,
			}
		],
		"market_by_id": {
			"ceres_low_depot": {
				"ok": true,
				"station_id": "ceres_low_depot",
				"commodities": [
					{
						"commodity_id": "water_ice_kg",
						"name": "Raw Water Ice",
						"unit": "kg",
						"grade": "RAW",
						"demand_tier": "PRODUCTIVE",
						"handling_profile": "BULK_DRY",
						"available_units": 950.0,
						"buy_price_minor": 160,
						"sell_price_minor": 140,
						"optional_deferred": false,
						"price_drivers": ["Local producer: lower extraction/fabrication cost (-10%)"],
					},
					{
						"commodity_id": "hab_upgrades_lot",
						"name": "Habitation Upgrades",
						"unit": "lot",
						"grade": "PRECISION",
						"demand_tier": "OPTIONAL",
						"handling_profile": "SHIELDED_SENSITIVE",
						"available_units": 35.0,
						"buy_price_minor": 3200,
						"sell_price_minor": 2810,
						"optional_deferred": true,
						"price_drivers": ["Optional upgrade demand deferred during survival deficit (potable_water_kg)"],
					},
				],
			}
		},
		"catalogue": {
			"loaded": true,
			"version": "pu-sol-ceres-v1",
			"hash": "ls02_test",
			"bodies": {"ceres": {"body_id": "ceres", "name": "Ceres", "parent_id": "sol", "radius_m": 473000.0, "gm_m3_s2": 6.26284e10}},
			"stations": {
				"ceres_low_depot": {"station_id": "ceres_low_depot", "name": "Ceres Low Depot", "parent_body_id": "ceres", "public_visible": true, "elements": {"a_m": 700000.0, "e": 0.0, "m0_rad": 0.0}, "ports": [{"berth_id": "berth_alpha"}]},
				"ceres_high_depot": {"station_id": "ceres_high_depot", "name": "Ceres High Depot", "parent_body_id": "ceres", "public_visible": true, "elements": {"a_m": 3000000.0, "e": 0.0, "m0_rad": 0.7}, "ports": [{"berth_id": "berth_alpha"}]},
			},
		},
	}

	op.set_orbital_snapshot(snap)
	await process_frame
	await process_frame

	var card_txt: String = op.contract_card_text()
	_check("SHORTAGE RUN" in card_txt, "Contract card surfaces SHORTAGE RUN type badge")
	_check("REFINED" in card_txt and "SURVIVAL" in card_txt, "Contract card surfaces commodity grade & demand tier")
	_check("Cargo provided" in card_txt and "Estimate excludes wages and upkeep" in card_txt, "Contract card distinguishes supplied cargo and operating costs")
	_check("WHY THIS PAY:" in card_txt and "Loaded burn" in card_txt, "Contract card shows itemized pay explanation")
	_check("7. RETURN LOAD:" in card_txt and "Round-Trip Net ~4463.20 Cr" in card_txt, "Contract card shows matching return load & round-trip net")

	# 1-click SELECT RETURN LOAD
	_check(op._select_return_btn != null and not op._select_return_btn.disabled, "SELECT RETURN LOAD button enabled")
	op._select_return_btn.pressed.emit()
	await process_frame
	_check(op.selected_contract_id() == "ctr_ceres_rations_return_03", "SELECT RETURN LOAD switches to return-load contract")
	_check("RETURN LOAD" in op.contract_card_text(), "Selected return-load contract card shows RETURN LOAD badge")

	# Standing contracts dropdown & enroll signal
	_check(op.standing_series_ids() == ["std_ceres_ice_shuttle"], "Standing contracts dropdown lists series")
	_check(op._enroll_standing_btn != null and not op._enroll_standing_btn.disabled, "ENROLL STANDING button enabled for stock-backed series")
	op._enroll_standing_btn.pressed.emit()
	_check(enrolled_series.size() == 1 and enrolled_series[0] == "std_ceres_ice_shuttle", "ENROLL STANDING emits standing_enroll_requested with series_id")

	# Market Grade/Tier/price_drivers/OPTIONAL DEFERRED/MERCHANT SPECULATION
	var hab_idx: int = op._comm_ids.find("hab_upgrades_lot")
	_check(hab_idx >= 0, "Commodity selector includes hab_upgrades_lot")
	op._comm_opt.select(hab_idx)
	op._comm_opt.item_selected.emit(hab_idx)
	await process_frame
	var mkt_txt: String = op.market_detail_text()
	_check("PRECISION" in mkt_txt and "OPTIONAL" in mkt_txt, "Market detail displays commodity grade & demand tier")
	_check("OPTIONAL DEFERRED" in mkt_txt, "Market detail displays OPTIONAL DEFERRED flag under survival deficit")
	_check("MERCHANT SPECULATION (YOUR CAPITAL)" in mkt_txt, "Market detail clearly flags merchant speculation risk")

	# Bounds check at 1280x760 @ 1.45x
	var min_sz: Vector2 = op.get_combined_minimum_size()
	_check(min_sz.x <= 1280.0 and min_sz.y <= 760.0, "LS-02 OrbitalTransferPanel min size (%.0fx%.0f) fits within 1280x760 at 1.45x" % [min_sz.x, min_sz.y])

	print("LS-02 Godot UI checks: %d passed, %d failed" % [_passed, _failed])
	quit(0 if _failed == 0 else 1)
