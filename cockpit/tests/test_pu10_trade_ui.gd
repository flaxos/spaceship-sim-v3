extends SceneTree
## PU-10 Physical Trade Godot UI Verification:
## 1. Standalone OrbitalTransferPanel checks (wallet/hold/active transfer readout, freight contract controls,
##    spot buy/sell buttons, emitted signals, and 1280x760 layout fit at 1.45x font scale).
## 2. Optional live Helm -> PuClient -> PersistentApiGateway integration check (when PU_TEST_URL is set).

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


func _wait_for(pred: Callable, timeout_s: float = 10.0) -> bool:
	var deadline := Time.get_ticks_msec() + int(timeout_s * 1000.0)
	while Time.get_ticks_msec() < deadline:
		if pred.call():
			return true
		await process_frame
	return false


func _run() -> void:
	await _run_standalone_checks()
	var live_url := OS.get_environment("PU_TEST_URL")
	var live_tok := OS.get_environment("PU_TEST_TOKEN")
	if not live_url.is_empty() and not live_tok.is_empty():
		await _run_live_checks(live_url, live_tok)
	print("PU-10 Godot UI checks: %d passed, %d failed" % [_passed, _failed])
	quit(0 if (_failed == 0 and _passed > 0) else 1)


func _run_standalone_checks() -> void:
	var win: Window = root
	win.size = Vector2i(1280, 760)
	var helm := HelmScene.instantiate()
	root.add_child(helm)
	await process_frame
	await process_frame

	helm._cic_holotable.visible = true
	var op: Control = helm._cic_holotable.orbital_panel
	op.visible = true
	op.size = Vector2(1200.0, 680.0)
	op.apply_scale(1.45)
	await process_frame
	await process_frame

	var snap: Dictionary = {
		"ship_id": "hesper_01",
		"ship_visible": true,
		"frame_id": "BCI:ceres",
		"position_m": [700_000.0, 0.0, 0.0],
		"velocity_mps": [0.0, 299.1, 0.0],
		"fidelity": "DOCKED",
		"docked_station_id": "ceres_low_depot",
		"sim_time_s": 12.0,
		"main_fuel_kg": 620.0,
		"rcs_fuel_kg": 120.0,
		"temp_k": 300.0,
		"cargo_mass_kg": 150.0,
		"cargo_cap_kg": 2000.0,
		"wallet_cr": 12345.50,
		"cargo": {
			"ok": true,
			"cargo_mass_kg": 150.0,
			"cargo_cap_kg": 2000.0,
			"wallet_cr": 12345.50,
			"transfers": [{
				"transfer_id": "xfer_demo",
				"direction": "LOAD",
				"commodity_id": "water_ice_kg",
				"moved_minor": 150000,
				"target_minor": 450000,
				"status": "ACTIVE",
			}],
		},
		"contracts": [
			{
				"contract_id": "ctr_ceres_water_01",
				"source_station_id": "ceres_low_depot",
				"dest_station_id": "ceres_high_depot",
				"commodity_id": "water_ice_kg",
				"quantity_kg": 450.0,
				"loaded_kg": 150.0,
				"delivered_kg": 0.0,
				"reward_cr": 2200.0,
				"deadline_ns": "1209600000000000",
				"status": "IN_PROGRESS",
				"assigned_ship_id": "hesper_01",
			},
			{
				"contract_id": "ctr_ceres_parts_02",
				"source_station_id": "ceres_low_depot",
				"dest_station_id": "ceres_high_depot",
				"commodity_id": "machine_parts_kg",
				"quantity_kg": 300.0,
				"loaded_kg": 0.0,
				"delivered_kg": 0.0,
				"reward_cr": 3100.0,
				"status": "OFFERED",
				"assigned_ship_id": null,
			},
		],
		"catalogue": {
			"loaded": true,
			"version": "pu-sol-ceres-v1",
			"bodies": {"ceres": {"body_id": "ceres", "name": "Ceres", "parent_id": "", "radius_m": 473000.0, "gm_m3_s2": 6.26284e10, "elements": {}}},
			"stations": {
				"ceres_low_depot": {"station_id": "ceres_low_depot", "name": "Ceres Low Depot", "parent_body_id": "ceres", "elements": {"a_m": 700000.0, "e": 0.0, "m0_rad": 0.0}, "ports": [{"berth_id": "berth_alpha"}]},
				"ceres_high_depot": {"station_id": "ceres_high_depot", "name": "Ceres High Depot", "parent_body_id": "ceres", "elements": {"a_m": 3000000.0, "e": 0.0, "m0_rad": 0.7}, "ports": [{"berth_id": "berth_alpha"}]},
			},
		},
	}

	op.set_orbital_snapshot(snap)
	await process_frame
	await process_frame

	_check(
		op._cargo_lbl != null and "12345.50 Cr" in op._cargo_lbl.text and "150.0 / 2000 kg" in op._cargo_lbl.text and "XFER Water Ice 150.0/450.0 kg" in op._cargo_lbl.text,
		"Cargo & wallet readout displays balance, hold kg/cap and active transfer progress"
	)

	_check(op.contract_option_ids() == ["ctr_ceres_water_01", "ctr_ceres_parts_02"], "Contract selector lists both contracts cleanly")
	var freight_offer := op._contract_opt.get_item_text(0) as String
	_check("2200 Cr" in freight_offer and "Due T+14.0d" in freight_offer, "Freight option shows gross reward and simulation deadline")
	_check(not op._load_ctr_btn.disabled and op._accept_ctr_btn.disabled and not op._cancel_ctr_btn.disabled and not op._stop_xfer_btn.disabled,
		"Active IN_PROGRESS contract at source enables LOAD/CANCEL/STOP XFER and disables ACCEPT")

	var ev_log := {"accept": "", "trade_act": "", "trade_comm": "", "cancel": ""}
	op.contract_accept_requested.connect(func(cid: String) -> void: ev_log["accept"] = cid)
	op.contract_cancel_requested.connect(func(cid: String) -> void: ev_log["cancel"] = cid)
	op.trade_action_requested.connect(func(act: String, p: Dictionary) -> void:
		ev_log["trade_act"] = act
		ev_log["trade_comm"] = str(p.get("commodity_id", p.get("contract_id", "")))
	)

	op.select_contract("ctr_ceres_parts_02")
	await process_frame
	_check(not op._accept_ctr_btn.disabled and op._load_ctr_btn.disabled, "Selecting OFFERED contract enables ACCEPT and disables LOAD")
	op._accept_ctr_btn.emit_signal("pressed")
	await process_frame
	_check(ev_log["accept"] == "ctr_ceres_parts_02", "ACCEPT CTR emits contract_accept_requested")

	op.select_contract("ctr_ceres_water_01")
	await process_frame
	op._load_ctr_btn.emit_signal("pressed")
	await process_frame
	_check(ev_log["trade_act"] == "load_contract" and ev_log["trade_comm"] == "ctr_ceres_water_01",
		"LOAD CARGO emits trade_action_requested load_contract")

	op._buy_spot_btn.emit_signal("pressed")
	await process_frame
	_check(ev_log["trade_act"] == "buy" and ev_log["trade_comm"] == "water_ice_kg",
		"BUY 50 kg emits trade_action_requested spot buy")

	op._cancel_ctr_btn.emit_signal("pressed")
	await process_frame
	_check(ev_log["cancel"] == "ctr_ceres_water_01", "CANCEL CTR emits contract_cancel_requested")

	await process_frame
	var min_sz := op.get_combined_minimum_size()
	_check(op.size.x <= 1280.0 and op.size.y <= 760.0 and min_sz.x <= 1280.0 and min_sz.y <= 760.0,
		"PU-10 Panel size (%.0fx%.0f, min %.0fx%.0f) fits within 1280x760 at 1.45x scale" % [op.size.x, op.size.y, min_sz.x, min_sz.y])

	helm.queue_free()
	await process_frame


func _run_live_checks(url: String, tok: String) -> void:
	var ship := OS.get_environment("PU_TEST_SHIP")
	if ship.is_empty():
		ship = "hesper_01"

	var helm := HelmScene.instantiate()
	root.add_child(helm)
	await process_frame

	var snap_box := {"snap": {}}
	helm._pu_client.state_updated.connect(func(s: Dictionary) -> void: snap_box["snap"] = s)
	helm._main_menu.join_persistent_requested.emit({
		"server_url": url,
		"account_token": tok,
		"ship_id": ship,
	})

	var got_trade := await _wait_for(func() -> bool:
		var ctrs: Array = snap_box["snap"].get("contracts", [])
		return float(snap_box["snap"].get("wallet_cr", 0.0)) > 0.0 and not ctrs.is_empty()
	, 10.0)
	_check(got_trade, "Live Godot PuClient loaded wallet & freight contracts")

	var op: Control = helm._cic_holotable.orbital_panel
	var init_wallet := float(snap_box["snap"].get("wallet_cr", 0.0))
	op.select_contract("ctr_ceres_parts_02")
	await process_frame
	op._accept_ctr_btn.emit_signal("pressed")

	var accepted := await _wait_for(func() -> bool:
		for c_v in Array(snap_box["snap"].get("contracts", [])):
			if c_v is Dictionary and str((c_v as Dictionary).get("contract_id", "")) == "ctr_ceres_parts_02":
				return str((c_v as Dictionary).get("status", "")) == "ACCEPTED"
		return false
	, 8.0)
	_check(accepted, "Live Godot ACCEPT CTR transitioned ctr_ceres_parts_02 to ACCEPTED on server")

	# Buy 50 kg spot water_ice via live Godot UI button -> triggers timed transfer queued cleanly
	op._buy_spot_btn.emit_signal("pressed")
	var bought := await _wait_for(func() -> bool:
		var crg: Dictionary = snap_box["snap"].get("cargo", {})
		for xf in Array(crg.get("transfers", [])):
			if xf is Dictionary and str((xf as Dictionary).get("direction", "")) == "LOAD":
				return true
		return float(snap_box["snap"].get("wallet_cr", init_wallet)) < init_wallet
	, 8.0)
	_check(bought, "Live Godot BUY 50 kg initiated server TransferJob cleanly")

	helm._pu_client.disconnect_from_server()
	helm.queue_free()
	await process_frame
