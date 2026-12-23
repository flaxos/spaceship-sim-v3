extends SceneTree

# Headless Godot UI verification for PU-35 Career Logbook & Autonomous Fleet Charters (ADR-123):
# - Verifies PuClient career/charter methods exist
# - Verifies OrbitalTransferPanel (M) renders CareerLogbookLabel rank/score/charter status
# - Verifies CharterStartBtn & CharterStopBtn emit charter_action_requested cleanly across 1.0x & 1.45x

var _fails := 0
var _got_actions: Array[String] = []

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
	_check(client.has_method("fetch_career"), "PuClient has fetch_career")
	_check(client.has_method("fetch_charter"), "PuClient has fetch_charter")
	_check(client.has_method("transfer_credits"), "PuClient has transfer_credits")
	_check(client.has_method("manage_charter"), "PuClient has manage_charter")

	var panel: Control = op_script.new()
	panel.size = Vector2(1280, 760)
	root.add_child(panel)
	panel.charter_action_requested.connect(func(p: Dictionary) -> void:
		_got_actions.push_back("%s:%s" % [str(p.get("action", "")), str(p.get("mode", ""))])
	)

	var snap: Dictionary = {
		"ship_id": "hesper_01",
		"fidelity": "DOCKED",
		"docked_station_id": "ceres_low_depot",
		"career": {
			"ok": true,
			"rank": "INDEPENDENT CAPTAIN",
			"career_score": 28,
			"net_profit_cr": 4250.0,
			"stats": {"asteroids_mined_kg": 480.0},
		},
		"charter": {
			"ok": true,
			"charter": {
				"status": "ACTIVE",
				"mode": "HANGAR_SHUTTLE",
				"source_station_id": "ceres_low_depot",
				"dest_station_id": "ceres_high_depot",
				"runs_completed": 2,
				"max_runs": 5,
			},
		},
	}

	for sc in [1.0, 1.45]:
		panel.apply_scale(sc)
		panel.set_orbital_snapshot(snap)
		await process_frame

	var clbl: Label = panel.find_child("CareerLogbookLabel", true, false) as Label
	_check(clbl != null and clbl.text.contains("INDEPENDENT CAPTAIN") and clbl.text.contains("HANGAR_SHUTTLE"), "CareerLogbookLabel renders rank & charter: " + (clbl.text if clbl != null else "null"))

	var sbtn: Button = panel.find_child("CharterStartBtn", true, false) as Button
	var cbtn: Button = panel.find_child("CharterStopBtn", true, false) as Button
	_check(sbtn != null and not sbtn.disabled, "CharterStartBtn enabled")
	_check(cbtn != null and not cbtn.disabled, "CharterStopBtn enabled when charter active")
	sbtn.pressed.emit()
	cbtn.pressed.emit()
	_check(_got_actions.size() == 2 and _got_actions[0] == "start:HANGAR_SHUTTLE" and _got_actions[1] == "cancel:", "charter signals emitted: " + str(_got_actions))

	panel.queue_free()
	client.queue_free()
	await process_frame

	if _fails > 0:
		printerr("PU-35 CAREER & CHARTER UI TEST FAILED: %d failure(s)" % _fails)
		quit(1)
	else:
		print("PU-35 CAREER & CHARTER UI TEST PASS (rank readout, charter signals & 1.0x/1.45x scaling)")
		quit(0)
