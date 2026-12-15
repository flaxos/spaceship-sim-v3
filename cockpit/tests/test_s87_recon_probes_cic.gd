extends SceneTree
## Sprint 87: Headless Godot verification for 3D CIC Recon Probes, Sensor Bubbles,
## Quick-Ping PROBE HERE, Launch/Pulse Probe controls, and Recon Probe track attribution.

const CicOverlayScene = preload("res://cic_holotable_overlay.gd")

var _failed := 0


func _check(cond: bool, msg: String) -> void:
	if not cond:
		push_error("FAIL [S87 PROBES]: " + msg)
		_failed += 1


func _init() -> void:
	call_deferred("_run")


func _run() -> void:
	root.size = Vector2i(1280, 760)
	var ov := CicOverlayScene.new()
	root.add_child(ov)
	await process_frame
	ov.position = Vector2.ZERO
	ov.size = Vector2(1280, 760)
	ov.visible = true
	await process_frame

	var h := ov.holotable
	var emitted_ops: Array = []
	ov.ops_action_requested.connect(func(act: String, params: Dictionary) -> void:
		emitted_ops.push_back({"action": act, "params": params})
	)

	var snap := {
		"epoch": "s87_ep1",
		"session": "s87",
		"revision": 20,
		"tick": 120,
		"sim_time_s": 2.0,
		"fixture": "knife_fight_01",
		"ship_id": "vanguard",
		"hull_id": "corvette_escort",
		"role": "pilot",
		"held_seats": ["ops"],
		"enabled_seats": ["helm", "ops"],
		"seat_owners": {"ops": "s87"},
		"armed": true,
		"sensors_online": true,
		"sensor_health": 1.0,
		"sensor_mode": "PASSIVE",
		"pd_capacitor_mj": 6.0,
		"probe_ammo": 3,
		"probe_ammo_cap": 4,
		"position_m": [0.0, 0.0, 0.0],
		"velocity_mps": [20.0, 0.0, 0.0],
		"q": [1.0, 0.0, 0.0, 0.0],
		"probes": [
			{
				"id": "prb_1",
				"label": "FLARE",
				"position_m": [1600.0, 900.0, 50.0],
				"velocity_mps": [140.0, 80.0, 0.0],
				"range_m": 3500.0,
				"battery_pct": 88,
				"pulsing": false,
				"pulse_used": false,
			},
			{
				"id": "prb_2",
				"label": "RIDGE",
				"position_m": [2400.0, -700.0, -30.0],
				"velocity_mps": [120.0, -40.0, 0.0],
				"range_m": 5500.0,
				"battery_pct": 42,
				"pulsing": true,
				"pulse_used": true,
			},
		],
		"tracks": {
			"shadow_raider": {
				"kind": "ship", "hostile": true, "lost": false, "bearing_only": false,
				"lock_quality": "LOCKED", "hull_id": "morrigan_patrol",
				"track_source": "RECON_PROBE", "probe_id": "prb_2",
				"track_change": "Detected by Recon Probe (cleared occlusion)",
				"position_m": [4200.0, -600.0, 0.0], "velocity_mps": [-40.0, 0.0, 0.0],
				"range_m": 4242.0, "last_seen_tick": 120,
			},
		},
		"thermal_flares": [
			{
				"id": "flare_1",
				"bearing_unit": [0.85, 0.52, 0.0],
				"cone_deg": 9.0,
				"band": "TORCH",
				"first_tick": 20,
				"last_tick": 120,
				"expires_tick": 900,
				"active_burn": true,
			},
		],
		"alerts": [],
		"cic_pins": [],
		"nav_guidance": {"cpa_threats": []},
	}
	ov.update_state(snap, "shadow_raider")
	await process_frame

	# 1. Both 3D probes rendered & smoothed
	_check(h.probe_render_count == 2, "expected 2 rendered probes, got %d" % h.probe_render_count)
	_check(h._smooth_probes.has("prb_1") and h._smooth_probes.has("prb_2"), "smooth probe cache tracks both probes")

	# 2. Contact inspector surfaces Recon Probe attribution cleanly
	var conf_txt: String = (ov._kv_labels["conf"] as Label).text
	_check(conf_txt.contains("PROBE"), "inspector conf surfaces PROBE source (got %s)" % conf_txt)
	_check(ov._change_lbl.text.contains("Recon Probe"), "inspector change note explains Recon Probe detection")

	# 3. Station buttons show ammo, active count & trigger launch_probe / pulse_probe
	var b_prb: Button = ov._act_btns["probe"]
	var b_pprb: Button = ov._act_btns["pulse_probe"]
	_check(b_prb.text == "Launch Probe (3)" and not b_prb.disabled, "Launch Probe button ready (%s)" % b_prb.text)
	_check(b_pprb.text == "Pulse Probe (2)" and not b_pprb.disabled, "Pulse Probe button ready (%s)" % b_pprb.text)

	ov._trigger_station_action("probe")
	ov._trigger_station_action("pulse_probe")
	_check(emitted_ops.size() == 2, "2 ops actions emitted")
	if emitted_ops.size() == 2:
		_check(emitted_ops[0]["action"] == "launch_probe" and emitted_ops[0]["params"].get("target_id") == "shadow_raider", "Launch Probe aimed at selected target")
		_check(emitted_ops[1]["action"] == "pulse_probe", "Pulse Probe emits pulse_probe")

	# 4. Quick-Ping PROBE HERE launches toward flare cleanly
	ov._open_quick_ping_menu(Vector2(300.0, 260.0), {"kind": "flare", "flare_id": "flare_1"})
	_check(ov._quick_ping_btns.has("probe") and not (ov._quick_ping_btns["probe"] as Button).disabled, "Quick-Ping PROBE HERE enabled for seated ops")
	ov._on_quick_ping_action("probe")
	_check(emitted_ops.size() == 3 and emitted_ops[2]["action"] == "launch_probe" and emitted_ops[2]["params"].get("flare_id") == "flare_1", "Quick-Ping PROBE HERE targets flare_1")

	# 5. Probe FX events queue & render cleanly
	ov.trigger_cic_event({"reason": "probe_launched", "position_m": [40.0, 0.0, 0.0]})
	ov.trigger_cic_event({"reason": "probe_pulsed", "position_m": [1600.0, 900.0, 50.0]})
	ov.trigger_cic_event({"reason": "probe_destroyed", "position_m": [2400.0, -700.0, -30.0]})
	_check(h._cic_fx.size() == 3, "queued 3 probe lifecycle FX, got %d" % h._cic_fx.size())

	if _failed == 0:
		print("PASS [test_s87_recon_probes_cic]: all checks passed")
		quit(0)
	else:
		push_error("FAIL [test_s87_recon_probes_cic]: %d check(s) failed" % _failed)
		quit(1)
