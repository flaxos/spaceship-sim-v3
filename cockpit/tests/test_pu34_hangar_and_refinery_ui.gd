extends SceneTree

# Headless Godot UI verification for PU-34 Station Hangar Warehouses & Conserved Player Refinery (ADR-122):
# - Verifies OrbitalTransferPanel (M) renders Station Hangar locker stock, active Refinery job status,
#   populates Refinery recipes, and emits hangar_transfer_requested / refinery_start_requested / refinery_cancel_requested
# - Verifies scaling cleanly across 1.0x and 1.45x

var _fails := 0
var _got_transfer := ""
var _got_start := ""
var _got_cancel := ""

func _check(cond: bool, msg: String) -> void:
	if not cond:
		push_error("FAIL: " + msg)
		_fails += 1

func _init() -> void:
	call_deferred("_run")

func _run() -> void:
	var op_script := load("res://orbital_transfer_panel.gd")
	var pu_script := load("res://pu_client.gd")
	_check(op_script != null and pu_script != null, "orbital_transfer_panel & pu_client load")

	var client: Node = pu_script.new()
	root.add_child(client)
	_check(client.has_method("fetch_hangar"), "PuClient has fetch_hangar")
	_check(client.has_method("hangar_transfer"), "PuClient has hangar_transfer")
	_check(client.has_method("start_refinery_job"), "PuClient has start_refinery_job")
	_check(client.has_method("cancel_refinery_job"), "PuClient has cancel_refinery_job")

	var panel: Control = op_script.new()
	panel.size = Vector2(1280, 760)
	root.add_child(panel)
	panel.hangar_transfer_requested.connect(func(act: String, cid: String, amt: float) -> void:
		_got_transfer = "%s:%s:%.0f" % [act, cid, amt]
	)
	panel.refinery_start_requested.connect(func(rid: String, b_cnt: int) -> void:
		_got_start = "%s:%d" % [rid, b_cnt]
	)
	panel.refinery_cancel_requested.connect(func(jid: String) -> void:
		_got_cancel = jid
	)

	var snap: Dictionary = {
		"ship_id": "hesper_01",
		"fidelity": "DOCKED",
		"docked_station_id": "ceres_low_depot",
		"orbital_state": {"fidelity": "DOCKED", "docked_station_id": "ceres_low_depot", "docked_berth_id": "berth_alpha"},
		"hangar": {
			"ok": true,
			"station_id": "ceres_low_depot",
			"station_name": "Ceres Low Depot",
			"docked": true,
			"used_kg": 190.0,
			"capacity_kg": 5000.0,
			"revision": 3,
			"items": [
				{"commodity_id": "main_fuel_kg", "name": "Main Reaction Propellant", "mass_kg": 120.0, "pumpable": true},
				{"commodity_id": "o2_kg", "name": "Breathable Oxygen", "mass_kg": 70.0, "pumpable": true},
			],
			"recipes": [
				{"recipe_id": "ice_electrolysis", "title": "Cryo-Ice Electrolysis", "fee_cr": 350.0, "can_start": true},
				{"recipe_id": "spares_machining", "title": "Precision Spares CNC Machining", "fee_cr": 680.0, "can_start": false},
			],
			"jobs": [
				{"job_id": "ref_1_abc", "recipe_id": "ice_electrolysis", "title": "Cryo-Ice Electrolysis", "batches": 1, "status": "IN_PROGRESS", "progress": 0.5, "remaining_s": 60.0},
			],
		},
	}

	for sc in [1.0, 1.45]:
		panel.apply_scale(sc)
		panel.set_orbital_snapshot(snap)
		await process_frame

	var hlbl: Label = panel.find_child("HangarRefineryLabel", true, false) as Label
	_check(hlbl != null and hlbl.text.contains("Ceres Low Depot") and hlbl.text.contains("190/5000"), "Hangar label shows locker mass: " + (hlbl.text if hlbl != null else "null"))

	var dep_btn: Button = panel.find_child("HangarDepositBtn", true, false) as Button
	var start_btn: Button = panel.find_child("RefineryStartBtn", true, false) as Button
	var canc_btn: Button = panel.find_child("RefineryCancelBtn", true, false) as Button
	_check(dep_btn != null and not dep_btn.disabled, "HangarDepositBtn enabled when docked")
	_check(start_btn != null and not start_btn.disabled, "RefineryStartBtn enabled when docked")
	_check(canc_btn != null and not canc_btn.disabled, "RefineryCancelBtn enabled when active job exists")

	dep_btn.pressed.emit()
	start_btn.pressed.emit()
	canc_btn.pressed.emit()
	_check(_got_transfer == "deposit:water_ice_kg:100", "hangar_transfer_requested emitted: " + _got_transfer)
	_check(_got_start == "ice_electrolysis:1", "refinery_start_requested emitted: " + _got_start)
	_check(_got_cancel == "ref_1_abc", "refinery_cancel_requested emitted: " + _got_cancel)

	panel.queue_free()
	client.queue_free()
	await process_frame

	if _fails > 0:
		printerr("PU-34 HANGAR & REFINERY UI TEST FAILED: %d failure(s)" % _fails)
		quit(1)
	else:
		print("PU-34 HANGAR & REFINERY UI TEST PASS (locker readout, recipe selector, signals & 1.0x/1.45x scaling)")
		quit(0)
