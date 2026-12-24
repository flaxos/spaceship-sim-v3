extends SceneTree
## Headless UI verification for PU-37: Living Sol Sector Crises, Sol Arbitrage Board & BELT_MINING Fleet Charters.

func _initialize() -> void:
	call_deferred("_run")


func _fail(msg: String) -> void:
	push_error("PU-37 UI TEST FAIL: " + msg)
	quit(1)


func _run() -> void:
	var pu_script := load("res://pu_client.gd")
	if pu_script == null:
		_fail("Failed to load pu_client.gd")
		return
	var pu: Node = pu_script.new()
	root.add_child(pu)
	for m in ["fetch_crises", "trigger_crisis", "fetch_sol_markets"]:
		if not pu.has_method(m):
			_fail("PuClient missing method: " + m)
			return

	var panel_script := load("res://orbital_transfer_panel.gd")
	if panel_script == null:
		_fail("Failed to load orbital_transfer_panel.gd")
		return
	var panel: Control = panel_script.new()
	panel.size = Vector2(1280, 760)
	root.add_child(panel)
	await process_frame

	var cr_lbl := panel.find_child("SectorCrisisLabel", true, false) as Label
	var cr_btn := panel.find_child("TriggerCrisisBtn", true, false) as Button
	var arb_lbl := panel.find_child("SolArbitrageLabel", true, false) as Label
	var ch_opt := panel.find_child("CharterModeSelect", true, false) as OptionButton
	if cr_lbl == null or cr_btn == null or arb_lbl == null or ch_opt == null:
		_fail("Missing PU-37 SectorCrisisLabel, TriggerCrisisBtn, SolArbitrageLabel, or CharterModeSelect")
		return
	if ch_opt.item_count < 3:
		_fail("CharterModeSelect missing BELT_MINING option (count=%d)" % ch_opt.item_count)
		return

	var fired_cr: Array = []
	panel.crisis_trigger_requested.connect(func(k: String) -> void: fired_cr.append(k))
	var fired_ch: Array = []
	panel.charter_action_requested.connect(func(p: Dictionary) -> void: fired_ch.append(p))

	panel.set_orbital_snapshot({
		"ship_id": "hesper_01",
		"docked_station_id": "ceres_low_depot",
		"orbital_state": {"docked_station_id": "ceres_low_depot", "primary_body_id": "ceres"},
		"crises": {
			"ok": true,
			"active_count": 1,
			"active_crises": [{
				"crisis_id": "crisis_001",
				"kind": "STATION_SHORTAGE_CRISIS",
				"title": "Ceres Low Depot Raw Water Ice Shortage",
				"progress_pct": 50.0,
				"reward_cr": 3000.0,
			}],
			"history": [],
		},
		"sol_markets": {
			"ok": true,
			"stations_scanned": 38,
			"arbitrage_routes": [{
				"commodity_id": "water_ice_kg",
				"commodity_name": "Raw Water Ice",
				"source_station_id": "enceladus_plume_harvest",
				"dest_station_id": "ceres_high_depot",
				"est_100kg_profit_cr": 420.0,
			}],
		},
	})
	await process_frame

	if not cr_lbl.text.contains("Ceres Low Depot") or not cr_lbl.text.contains("3000 Cr"):
		_fail("SectorCrisisLabel did not render crisis state: " + cr_lbl.text)
		return
	if not arb_lbl.text.contains("Raw Water Ice") or not arb_lbl.text.contains("+420 Cr"):
		_fail("SolArbitrageLabel did not render arbitrage route: " + arb_lbl.text)
		return

	cr_btn.pressed.emit()
	if fired_cr.size() != 1:
		_fail("TriggerCrisisBtn did not emit crisis_trigger_requested")
		return

	ch_opt.select(2)
	var start_btn := panel.find_child("CharterStartBtn", true, false) as Button
	start_btn.pressed.emit()
	if fired_ch.size() != 1 or str((fired_ch[0] as Dictionary).get("mode", "")) != "BELT_MINING":
		_fail("CharterStartBtn with index 2 did not emit BELT_MINING charter payload")
		return

	for sc in [1.0, 1.45]:
		panel.apply_scale(sc)
		await process_frame
		if panel.size.x > 1282.0:
			_fail("Panel overflow at scale %.2f" % sc)
			return

	print("PU-37 CRISES, SOL ARBITRAGE & BELT MINING CHARTER UI TEST PASS (methods, labels, signals & 1.0x/1.45x scaling)")
	quit(0)
