extends SceneTree
## Sprint 75 headless Godot verification:
## 1. Instruments HUD renders lock-on reticle, crimson threat_tti_strip, and enriched weapon_status_pill
##    with zero overlap across 1280x760 & 1920x1080 at 1.00x & 1.45x font scales (and zero clutter when idle).
## 2. TacticalHolotable3D renders 900m PDC ring & incoming threats cleanly.
## 3. OpsPanel exposes LOCK TGT, SALVO x1-x4, PDC BURST, and clickable incoming threat priority rows.
## 4. SoundEngine fires lock_acquiring / lock_acquired / lock_broken and proximity-scaled missile RWR cues.
## 5. FlightView exposes expanded 24-tracer / 16-salvo / 8-burst pools and spawns world-space flak bursts.
## 6. ReadoutLabels resolves all Sprint 75 fire-control and combat outcome codes cleanly.

const OpsPanel = preload("res://ops_panel.gd")
const TacticalHolotable3D = preload("res://tactical_holotable_3d.gd")
const SoundEngine = preload("res://sound_engine.gd")
const ReadoutLabels = preload("res://readout_labels.gd")

var _failures: Array[String] = []


func _check(cond: bool, msg: String) -> void:
	if not cond:
		_failures.append(msg)
		push_error("FAIL: " + msg)
	else:
		print("PASS: " + msg)


func _combat_snapshot(with_combat: bool, fc_state: String = "LOCKED", tti_s: float = 3.2) -> Dictionary:
	var snap := {
		"v": 2,
		"epoch": "s75",
		"session": "native-helm-01",
		"revision": 42,
		"tick": 320,
		"fixture": "knife_fight_01",
		"ship_id": "vanguard",
		"faction": "alpha",
		"hull_id": "corvette_escort",
		"bridge_class": "MEDIUM_DECK",
		"armed": true,
		"role": "pilot",
		"held_seats": ["helm", "ops"],
		"seat_owners": {"helm": "native-helm-01", "engineering": null, "ops": "native-helm-01", "command": null},
		"enabled_seats": ["helm", "engineering", "ops", "command"],
		"hud_bus_online": true,
		"heading_deg": 0.0,
		"pitch_deg": 0.0,
		"roll_deg": 0.0,
		"position_m": [0.0, 0.0, 0.0],
		"velocity_mps": [28.0, 0.0, 0.0],
		"range_m": 2400.0,
		"speed_mps": 28.0,
		"closing_mps": 95.0,
		"mass_kg": 1650.0,
		"main_max_n": 18000.0,
		"delivered": 0.35,
		"requested": 0.35,
		"available": 1.0,
		"reasons": [],
		"drive_temp_k": 340.0,
		"t_warn_k": 550.0,
		"t_trip_k": 680.0,
		"dock_state": "FREE",
		"sensor_mode": "ACTIVE",
		"sensor_health": 1.0,
		"policy": "DEFEND_POINT",
		"policy_status": "authorized:defend_point",
		"pdc_mode": "BOTH",
		"pdc_status": "pd_intercept",
		"pdc_blind_arc": false,
		"pdc_turrets": [
			{"mount_id": "dorsal", "status": "FIRING"},
			{"mount_id": "ventral", "status": "READY"},
		],
		"railgun_ammo": 24,
		"railgun_ammo_cap": 24,
		"torpedo_ammo": 8,
		"torpedo_ammo_cap": 8,
		"ordnance_family": "missile",
		"ordnance_variant": "guided",
		"ordnance_ammo": 10,
		"ordnance_ammo_cap": 10,
		"pd_ammo": 44,
		"pd_capacitor_mj": 10.8,
		"cm_ammo": 16,
		"boresight_target_id": "corsair_raider",
		"boresight_aligned": true,
		"boresight_err_deg": 1.1,
		"alert_condition": "RED" if with_combat else "GREEN",
		"subsystems": {
			"drive_a": {"status": "NOMINAL"}, "drive_b": {"status": "NOMINAL"},
			"reactor": {"status": "NOMINAL"}, "radiators": {"status": "NOMINAL"},
			"sensors": {"status": "NOMINAL"}, "pd_turret": {"status": "NOMINAL"},
			"rcs_quad": {"status": "NOMINAL"}, "optics_cam": {"status": "NOMINAL"},
		},
		"compartments": {"atmo_status": "PRESSURIZED", "fire_count": 0, "breach_count": 0, "vacuum_count": 0},
		"tracks": {
			"corsair_raider": {
				"id": "corsair_raider",
				"kind": "ship",
				"hostile": true,
				"lost": false,
				"bearing_only": false,
				"lock_quality": "LOCKED",
				"range_m": 2400.0,
				"position_m": [2400.0, 90.0, 20.0],
				"velocity_mps": [-85.0, -4.0, 0.0],
			},
		},
		"salvos": [[620.0, 45.0, 15.0], [1180.0, -80.0, 30.0], [1400.0, 60.0, 10.0]] if with_combat else [],
		"projectiles": [[180.0, 12.0, 4.0], [200.0, 14.0, 5.0], [220.0, 16.0, 6.0]] if with_combat else [],
		"projectile_kinds": ["pdc_tracer", "pdc_tracer", "pdc_tracer"] if with_combat else [],
		"countermeasures": [],
		"alerts": [],
		"gravity_sources": [],
	}
	if with_combat:
		snap["fire_control"] = {
			"target_id": "corsair_raider",
			"state": fc_state,
			"progress": 1.0 if fc_state == "LOCKED" else (0.62 if fc_state == "ACQUIRING" else 0.0),
			"break_reason": "cm_spoof" if fc_state == "BROKEN" else "",
			"salvo_size": 3,
			"queued_count": 0,
			"eccm_ready": fc_state == "LOCKED",
		}
		snap["threats"] = [
			{
				"id": "torp_10",
				"kind": "torpedo",
				"range_m": 620.0,
				"closing_mps": 195.0,
				"tti_s": tti_s,
				"bearing_deg": 4.0,
				"position_m": [620.0, 45.0, 15.0],
				"in_pdc_range": true,
				"pdc_state": "ENGAGING",
				"pdc_hp": 2,
				"pdc_prob": 0.78,
				"priority": true,
			},
			{
				"id": "torp_11",
				"kind": "torpedo",
				"range_m": 1180.0,
				"closing_mps": 190.0,
				"tti_s": tti_s + 3.0,
				"bearing_deg": 356.0,
				"position_m": [1180.0, -80.0, 30.0],
				"in_pdc_range": false,
				"pdc_state": "TRACKING",
				"pdc_hp": 2,
				"pdc_prob": 0.72,
				"priority": false,
			},
		]
	return snap


func _init() -> void:
	call_deferred("_run")


func _run() -> void:
	# 1. Grounded aerospace/naval ReadoutLabels check
	for code in ["lock_required", "lock_acquiring", "lock_broken", "pdc_burst_ordered", "salvo_ripple_queued", "silent_coast_hold"]:
		var lbl: String = ReadoutLabels.reason_label(code)
		_check(not lbl.is_empty() and lbl != code, "ReadoutLabels translates %s -> %s" % [code, lbl])
	_check(ReadoutLabels.outcome_label("VICTORY_ALPHA").contains("VICTORY"), "VICTORY_ALPHA label readable")
	_check(ReadoutLabels.contact_name("corsair_raider") == "Corsair Raider", "corsair_raider contact label")

	# 2. Instruments HUD zero-overlap check across 1280x760 & 1920x1080 at 1.00x & 1.45x
	var scene: Node = load("res://helm.tscn").instantiate()
	root.add_child(scene)
	scene.set_process(false)
	await process_frame
	var view3d: Node3D = scene._view
	var inst: Control = view3d.instruments
	var pose := {"position": Vector3.ZERO, "orientation": Quaternion.IDENTITY, "beacon": Vector3(-90, 20, -2400), "relative_velocity": Vector3(0, 0, -28)}
	var local := {
		"online": true,
		"stale": false,
		"action": "COMBAT LIVE",
		"station": "helm",
		"source": "KEYBOARD",
		"devices": "Keyboard",
		"demand": {"throttle": 0.35, "translation": Vector3.ZERO, "rate": Vector3.ZERO},
	}

	for vp_v in [Vector2(1280, 760), Vector2(1920, 1080)]:
		var vp: Vector2 = vp_v
		root.size = Vector2i(int(vp.x), int(vp.y))
		await process_frame
		for sc_v in [1.0, 1.45]:
			var sc: float = sc_v
			scene._main_menu.settings_panel.set_ui_scale(sc)
			await process_frame
			# Idle state: no threat_tti_strip clutter
			inst.selected_target_id = "corsair_raider"
			inst.update_flight(pose, _combat_snapshot(false), local)
			await process_frame
			_check(not inst.hud_rects.has("threat_tti_strip"), "Idle HUD omits threat_tti_strip (%dx%d %.2fx)" % [int(vp.x), int(vp.y), sc])

			# Combat state: threat_tti_strip + weapon_status_pill + fc_lock_reticle with zero overlap
			inst.update_flight(pose, _combat_snapshot(true, "LOCKED", 3.2), local)
			await process_frame
			_check(inst.hud_rects.has("threat_tti_strip"), "Combat HUD renders threat_tti_strip (%dx%d %.2fx)" % [int(vp.x), int(vp.y), sc])
			_check(inst.hud_rects.has("weapon_status_pill"), "Combat HUD renders weapon_status_pill (%dx%d %.2fx)" % [int(vp.x), int(vp.y), sc])
			_check(inst.hud_rects.has("fc_lock_reticle"), "Combat HUD renders fc_lock_reticle (%dx%d %.2fx)" % [int(vp.x), int(vp.y), sc])
			var tr: Rect2 = inst.hud_rects["threat_tti_strip"]
			var wr: Rect2 = inst.hud_rects["weapon_status_pill"]
			_check(not tr.intersects(wr), "threat_tti_strip clears weapon_status_pill (%dx%d %.2fx)" % [int(vp.x), int(vp.y), sc])
			_check(tr.position.x >= 0.0 and tr.end.x <= vp.x, "threat_tti_strip inside viewport (%dx%d %.2fx)" % [int(vp.x), int(vp.y), sc])
			_check(wr.position.x >= 0.0 and wr.end.x <= vp.x, "weapon_status_pill inside viewport (%dx%d %.2fx)" % [int(vp.x), int(vp.y), sc])

	# 3. FlightView expanded pools & world-space 3D flak burst spawn
	_check(view3d._proj_meshes.size() == 24, "FlightView projectile pool expanded to 24")
	_check(view3d._salvo_meshes.size() == 16, "FlightView salvo pool expanded to 16")
	_check(view3d._burst_fx.size() == 8, "FlightView world-space burst VFX pool == 8")
	view3d._update_projectiles(pose, _combat_snapshot(true))
	view3d._update_projectiles(pose, _combat_snapshot(false))
	_check(view3d._active_burst_count >= 1, "FlightView spawns world-space flak burst when threat vanishes inside PDC range")

	# 4. TacticalHolotable3D PDC ring + incoming threats
	var holo: Control = TacticalHolotable3D.new()
	holo.size = Vector2(360, 240)
	root.add_child(holo)
	await process_frame
	holo.update_map(_combat_snapshot(true), "corsair_raider")
	await process_frame
	_check(holo.pdc_ring_drawn, "TacticalHolotable3D renders 900m PDC envelope ring")
	_check(holo.threat_count == 2, "TacticalHolotable3D renders both incoming threats")

	# 5. OpsPanel fire-control controls & emitted intents
	var ops: PanelContainer = OpsPanel.new()
	root.add_child(ops)
	await process_frame
	var emitted: Array[Dictionary] = []
	ops.ops_requested.connect(func(a: String, p: Dictionary) -> void: emitted.append({"action": a, "params": p}))
	ops.set_selected_target("corsair_raider")
	ops.update_state(_combat_snapshot(true, "IDLE", 3.2))
	await process_frame
	ops._lock_btn.pressed.emit()
	ops._salvo_btns[3].pressed.emit()
	ops._salvo_btn.pressed.emit()
	ops._pdc_burst_btn.pressed.emit()
	_check(emitted.size() == 3, "OpsPanel emitted lock, salvo, and pdc_burst intents")
	_check(emitted[0]["action"] == "designate" and emitted[0]["params"].get("target_id") == "corsair_raider", "OpsPanel LOCK TGT emits designate")
	_check(emitted[1]["action"] == "launch_salvo" and int(emitted[1]["params"].get("count", 0)) == 3, "OpsPanel SALVO x3 emits launch_salvo")
	_check(emitted[2]["action"] == "pdc_burst", "OpsPanel PDC BURST emits pdc_burst")
	_check(ops._roster_rows.has("torp_10"), "OpsPanel roster includes incoming threat row")
	ops._roster_rows["torp_10"].pressed.emit()
	_check(emitted.size() == 4 and emitted[3]["action"] == "pdc_priority" and emitted[3]["params"].get("target_id") == "torp_10", "Clicking incoming threat emits pdc_priority")

	# 6. SoundEngine lock cues & proximity-scaled missile RWR
	var se: Node = SoundEngine.new()
	root.add_child(se)
	await process_frame
	se.update_audio(_combat_snapshot(true, "ACQUIRING", 9.5))
	_check(se.last_combat_cue == "lock_acquiring", "SoundEngine emits lock_acquiring cue")
	var slow_rwr: int = se.rwr_interval_ms
	_check(se.rwr_active, "SoundEngine activates missile RWR on incoming threats")
	se.update_audio(_combat_snapshot(true, "LOCKED", 1.8))
	_check(se.last_combat_cue == "lock_acquired", "SoundEngine emits lock_acquired cue")
	var fast_rwr: int = se.rwr_interval_ms
	_check(fast_rwr < slow_rwr, "SoundEngine accelerates RWR pulse rate as TTI drops (%d < %d ms)" % [fast_rwr, slow_rwr])
	se.update_audio(_combat_snapshot(true, "BROKEN", 1.8))
	_check(se.last_combat_cue == "lock_broken", "SoundEngine emits lock_broken cue")

	if _failures.is_empty():
		print("ALL SPRINT 75 GODOT HUD / VFX / AUDIO CHECKS PASSED")
		quit(0)
	else:
		push_error("SPRINT 75 GODOT FAILURES: " + str(_failures.size()))
		quit(1)
