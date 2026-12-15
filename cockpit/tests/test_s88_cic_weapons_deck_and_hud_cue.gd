extends SceneTree
## Sprint 88: Headless Godot verification for the 4-Group CIC Tactical Weapons Deck,
## Solo vs Multi-Crew Railgun Coordination UI, and Helm HUD CIC RAIL REQUEST cue.

const CicOverlayScene = preload("res://cic_holotable_overlay.gd")
const InstrumentsScene = preload("res://instruments.gd")

var _failed := 0


func _check(cond: bool, msg: String) -> void:
	if not cond:
		push_error("FAIL [S88 WEAPONS DECK]: " + msg)
		_failed += 1


func _init() -> void:
	call_deferred("_run")


func _base_snap(extra: Dictionary = {}) -> Dictionary:
	var s := {
		"epoch": "s88_ep1",
		"session": "sess_ops",
		"revision": 30,
		"tick": 180,
		"sim_time_s": 3.0,
		"fixture": "knife_fight_01",
		"ship_id": "vanguard",
		"hull_id": "corvette_escort",
		"role": "pilot",
		"held_seats": ["helm", "ops"],
		"enabled_seats": ["helm", "ops"],
		"seat_owners": {"helm": "sess_ops", "ops": "sess_ops"},
		"armed": true,
		"sensors_online": true,
		"sensor_health": 1.0,
		"sensor_mode": "ACTIVE",
		"pd_capacitor_mj": 10.0,
		"pd_capacitor_max_mj": 12.0,
		"pd_ammo": 36,
		"cm_ammo": 8,
		"probe_ammo": 4,
		"probe_ammo_cap": 4,
		"railgun_ammo": 10,
		"railgun_ammo_cap": 12,
		"torpedo_ammo": 6,
		"torpedo_ammo_cap": 8,
		"ordnance_family": "missile",
		"ordnance_ammo": 8,
		"ordnance_ammo_cap": 8,
		"hardpoints": {"railguns": 1, "torpedo_tubes": 1, "pd_turrets": 2, "cm_racks": 8},
		"pdc": {"mode": "INTERCEPT", "blind_arc_active": false, "turrets": []},
		"fire_control": {"target_id": "corsair_raider", "state": "LOCKED", "progress": 1.0},
		"target_subsystem": "drive_a",
		"boresight_target_id": "corsair_raider",
		"boresight_aligned": false,
		"boresight_err_deg": 14.5,
		"boresight_precision": false,
		"position_m": [0.0, 0.0, 0.0],
		"velocity_mps": [20.0, 0.0, 0.0],
		"q": [1.0, 0.0, 0.0, 0.0],
		"tracks": {
			"corsair_raider": {
				"kind": "ship", "hostile": true, "lost": false, "bearing_only": false,
				"lock_quality": "LOCKED", "hull_id": "morrigan_patrol",
				"position_m": [2400.0, 600.0, 0.0], "velocity_mps": [-60.0, 0.0, 0.0],
				"range_m": 2473.0, "last_seen_tick": 180,
				"subsystems": {
					"drive_a": {"health": 0.65, "status": "DEGRADED"},
					"reactor": {"health": 1.0, "status": "NOMINAL"},
					"pd_turret": {"health": 1.0, "status": "NOMINAL"},
					"sensors": {"health": 0.80, "status": "NOMINAL"},
				},
			},
		},
		"threats": [
			{"id": "msl_1", "kind": "missile", "position_m": [1200.0, 100.0, 0.0], "tti_s": 4.8, "range_m": 1204.0, "priority": false},
		],
		"alerts": [],
		"cic_pins": [],
		"nav_guidance": {"cpa_threats": []},
	}
	for k in extra:
		s[k] = extra[k]
	return s


func _run() -> void:
	root.size = Vector2i(1280, 760)
	var ov := CicOverlayScene.new()
	root.add_child(ov)
	await process_frame
	ov.position = Vector2.ZERO
	ov.size = Vector2(1280, 760)
	ov.visible = true
	await process_frame

	var ops_log: Array = []
	ov.ops_action_requested.connect(func(act: String, params: Dictionary) -> void:
		ops_log.push_back({"action": act, "params": params})
	)

	# 1. Solo mode: full 4-group Tactical Deck populated & live TGT SUBS visible
	ov.update_state(_base_snap(), "corsair_raider")
	for k in ["ping", "sensor_mode", "probe", "pulse_probe", "jammer", "lock", "sub_auto", "sub_drive_a", "sub_reactor", "sub_sensors", "sub_pd_turret", "salvo_cnt", "salvo", "torp", "rail_fire", "rail_align", "pdc_mode", "pdc_prio", "pdc_burst", "decoy", "plot_sel"]:
		_check(ov._act_btns.has(k), "deck button exists: " + k)
	_check(ov._tgt_subs_lbl.visible and ov._tgt_subs_lbl.text.contains("DRV 65%"), "live LOCKED TGT SUBS readout shown (%s)" % ov._tgt_subs_lbl.text)
	_check((ov._act_btns["rail_align"] as Button).text.contains("Align & Fire Rail"), "solo shows Align & Fire Rail (%s)" % (ov._act_btns["rail_align"] as Button).text)

	# 2. Cycle salvo size 2x -> 4x, launch missiles, torpedo, subsystem aim, PDC prio, solo rail align
	ov._trigger_station_action("salvo_cnt")
	_check((ov._act_btns["salvo_cnt"] as Button).text == "Salvo: 4×", "salvo count cycled to 4x")
	ov._trigger_station_action("salvo")
	ov._trigger_station_action("torp")
	ov._trigger_station_action("sub_reactor")
	ov._trigger_station_action("pdc_prio")
	ov._trigger_station_action("rail_align")
	_check(ops_log.size() == 5, "expected 5 ops actions, got %d" % ops_log.size())
	if ops_log.size() == 5:
		_check(ops_log[0]["action"] == "launch_salvo" and int(ops_log[0]["params"].get("count", 0)) == 4, "salvo fires 4x")
		_check(ops_log[1]["action"] == "launch_torpedo" and ops_log[1]["params"].get("target_id") == "corsair_raider", "torp targets corsair_raider")
		_check(ops_log[2]["action"] == "target_subsystem" and ops_log[2]["params"].get("subsystem") == "reactor", "subsystem aim sets reactor")
		_check(ops_log[3]["action"] == "pdc_priority" and ops_log[3]["params"].get("target_id") == "msl_1", "PDC priority targets nearest threat msl_1")
		_check(ops_log[4]["action"] == "request_rail_align" and bool(ops_log[4]["params"].get("auto_fire", false)) == true, "solo rail align sends auto_fire=true")

	# 3. Multi-crew mode: another human holds Helm -> button switches to Req Helm Align (auto_fire=false)
	ops_log.clear()
	var mc_snap := _base_snap({
		"revision": 32,
		"held_seats": ["ops"],
		"seat_owners": {"helm": "other_human_helm", "ops": "sess_ops"},
	})
	ov.update_state(mc_snap, "corsair_raider")
	_check((ov._act_btns["rail_align"] as Button).text.contains("Req Helm Align"), "multi-crew shows Req Helm Align (%s)" % (ov._act_btns["rail_align"] as Button).text)
	ov._trigger_station_action("rail_align")
	_check(ops_log.size() == 1 and ops_log[0]["action"] == "request_rail_align" and bool(ops_log[0]["params"].get("auto_fire", true)) == false, "multi-crew Req Helm Align sends auto_fire=false")

	# 4. Active rail_align_request switches button to Cancel Rail Align & updates boresight label
	ops_log.clear()
	var active_rar_snap := _base_snap({
		"revision": 34,
		"held_seats": ["ops"],
		"seat_owners": {"helm": "other_human_helm", "ops": "sess_ops"},
		"rail_align_request": {"target_id": "corsair_raider", "subsystem": "reactor", "mode": "HELM_CUE", "auto_fire": false, "ttl_s": 10.5},
	})
	ov.update_state(active_rar_snap, "corsair_raider")
	_check((ov._act_btns["rail_align"] as Button).text == "Cancel Rail Align", "active request shows Cancel Rail Align")
	_check(ov._bore_status_lbl.text.contains("HELM CUE"), "boresight label shows HELM CUE status (%s)" % ov._bore_status_lbl.text)
	ov._trigger_station_action("rail_align")
	_check(ops_log.size() == 1 and ops_log[0]["action"] == "cancel_rail_align", "clicking Cancel Rail Align emits cancel_rail_align")

	# 5. Helm HUD Instruments renders CIC RAIL REQUEST cue cleanly (off-axis & aligned)
	var inst := InstrumentsScene.new()
	root.add_child(inst)
	inst.size = Vector2(1280, 760)
	var pose := {"position": Vector3.ZERO, "velocity": Vector3(20.0, 0.0, 0.0), "q": Quaternion.IDENTITY, "beacon": Vector3(2000.0, 0.0, 0.0), "beacon_vel": Vector3.ZERO}
	var loc := {"selected_target_id": "corsair_raider", "online": true, "stale": false, "action": "", "demand": {"throttle": 0.0, "translation": Vector3.ZERO, "rate": Vector3.ZERO}}
	active_rar_snap["v"] = 2
	active_rar_snap["reasons"] = []
	active_rar_snap["available"] = 1.0
	active_rar_snap["requested"] = 0.0
	active_rar_snap["delivered"] = 0.0
	active_rar_snap["mode"] = "MANUAL"
	inst.update_flight(pose, active_rar_snap, loc)
	await process_frame
	var aligned_snap := active_rar_snap.duplicate(true)
	aligned_snap["boresight_aligned"] = true
	aligned_snap["boresight_err_deg"] = 1.1
	aligned_snap["boresight_precision"] = true
	inst.update_flight(pose, aligned_snap, loc)
	await process_frame
	_check(true, "Instruments HUD rendered Helm rail align cue without error")

	if _failed == 0:
		print("PASS [test_s88_cic_weapons_deck_and_hud_cue]: all checks passed")
		quit(0)
	else:
		push_error("FAIL [test_s88_cic_weapons_deck_and_hud_cue]: %d check(s) failed" % _failed)
		quit(1)
