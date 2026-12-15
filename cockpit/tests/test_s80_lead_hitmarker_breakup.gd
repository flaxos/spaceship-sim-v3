extends SceneTree
## Sprint 80 (ADR-074) headless Godot regression suite:
## - Glowing 3D Ballistic Lead Pip & Convergence Reticle
## - Crosshair Hit-Confirmation Marker (HIT / PRECISION / CRIT / KILL)
## - Target Subsystem 5-Bar Card + Fog-of-War gating (LOCKED vs COARSE)
## - Zero-overlap HUD verification across 1280x760 & 1920x1080 @ 1.00x & 1.45x
## - FlightView railgun recoil kick, muzzle flash light, MultiMesh kill breakup debris, shockwave ring & dead hull state
## - SoundEngine procedural hit_confirm, precision_hit & ship_detonation audio cues

const ReadoutLabels = preload("res://readout_labels.gd")

var _fails := 0


func _check(cond: bool, msg: String) -> void:
	if not cond:
		_fails += 1
		printerr("FAIL: " + msg)
	else:
		print("PASS: " + msg)


func _combat_snap(track_quality: String = "LOCKED", precision: bool = true) -> Dictionary:
	var track_subs := {
		"drive_a": {"health": 0.42, "status": "DEGRADED"},
		"drive_b": {"health": 1.0, "status": "NOMINAL"},
		"reactor": {"health": 0.65, "status": "NOMINAL"},
		"pd_turret": {"health": 0.0, "status": "DESTROYED"},
		"sensors": {"health": 0.85, "status": "NOMINAL"},
		"radiators": {"health": 0.90, "status": "NOMINAL"},
	}
	var raider := {
		"id": "corsair_raider",
		"kind": "ship",
		"hostile": true,
		"lost": false,
		"quality": track_quality,
		"range_m": 1800.0,
		"position_m": [1800.0, 45.0, 0.0],
		"velocity_mps": [-40.0, 180.0, 0.0],
	}
	if track_quality == "LOCKED":
		raider["subsystems"] = track_subs
	return {
		"v": 2,
		"epoch": "s80",
		"session": "native-helm-01",
		"revision": 88,
		"tick": 320,
		"fixture": "knife_fight_01",
		"ship_id": "vanguard",
		"hull_id": "corvette_escort",
		"armed": true,
		"role": "pilot",
		"held_seats": ["helm", "ops"],
		"hud_bus_online": true,
		"heading_deg": 0.0,
		"pitch_deg": 0.0,
		"roll_deg": 0.0,
		"position_m": [0.0, 0.0, 0.0],
		"velocity_mps": [20.0, 0.0, 0.0],
		"range_m": 1800.0,
		"speed_mps": 20.0,
		"closing_mps": 60.0,
		"mass_kg": 1600.0,
		"main_max_n": 18000.0,
		"delivered": 0.25,
		"requested": 0.25,
		"available": 1.0,
		"reasons": [],
		"drive_temp_k": 345.0,
		"t_warn_k": 550.0,
		"t_trip_k": 680.0,
		"dock_state": "FREE",
		"railgun_ammo": 22,
		"railgun_ammo_cap": 24,
		"torpedo_ammo": 6,
		"torpedo_ammo_cap": 6,
		"ordnance_family": "missile",
		"ordnance_ammo": 8,
		"ordnance_ammo_cap": 10,
		"pd_ammo": 46,
		"pdc_mode": "INTERCEPT",
		"cm_ammo": 14,
		"target_subsystem": "drive_a",
		"boresight_target_id": "corsair_raider",
		"boresight_aligned": true,
		"boresight_precision": precision,
		"boresight_err_deg": 0.65 if precision else 2.2,
		"boresight_lead_pos_m": [1788.0, 99.0, 0.0],
		"boresight_tof_s": 0.30,
		"fire_control": {"state": "LOCKED", "target_id": "corsair_raider", "progress": 1.0},
		"subsystems": {
			"drive_a": {"health": 1.0, "status": "NOMINAL"},
			"drive_b": {"health": 1.0, "status": "NOMINAL"},
			"reactor": {"health": 1.0, "status": "NOMINAL"},
			"pd_turret": {"health": 1.0, "status": "NOMINAL"},
			"sensors": {"health": 1.0, "status": "NOMINAL"},
			"radiators": {"health": 1.0, "status": "NOMINAL"},
		},
		"tracks": {
			"corsair_raider": raider,
		},
		"threats": [
			{"id": "torp_20", "kind": "torpedo", "range_m": 640.0, "tti_s": 3.1, "bearing_deg": 6.0, "pdc_state": "ENGAGING", "pdc_prob": 0.78, "priority": true},
		],
		"alerts": [],
		"salvos": [],
		"projectiles": [],
		"countermeasures": [],
		"gravity_sources": [],
	}


func _initialize() -> void:
	call_deferred("_run")


func _run() -> void:
	var scene: Node = load("res://helm.tscn").instantiate()
	root.add_child(scene)
	scene.set_process(false)
	await process_frame

	var view: Node3D = scene._view
	var inst: Control = view.instruments
	var snd: Node = view.sound_engine
	var vfx: Node3D = view.combat_vfx

	var pose := {
		"position": Vector3.ZERO,
		"orientation": Quaternion.IDENTITY,
		"beacon": Vector3(0.0, 0.0, -1800.0),
		"relative_velocity": Vector3(0.0, 0.0, -20.0),
	}
	var local := {
		"online": true, "stale": false, "action": "COMBAT LIVE", "station": "helm",
		"source": "KEYBOARD", "devices": "Keyboard",
		"demand": {"throttle": 0.25, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]},
		"salvo_count": 2,
	}

	# 1. Verify glowing ballistic lead pip, hit-marker, & Target Subsystem 5-bar card across 1280x760 & 1920x1080 @ 1.00x & 1.45x
	var snap_locked := _combat_snap("LOCKED", true)
	for vp_v in [Vector2(1280, 760), Vector2(1920, 1080)]:
		var vp: Vector2 = vp_v
		root.size = Vector2i(int(vp.x), int(vp.y))
		await process_frame
		for sc_v in [1.0, 1.45]:
			var sc: float = sc_v
			scene._main_menu.settings_panel.set_ui_scale(sc)
			await process_frame
			inst.declutter_mode = "FULL"
			inst.selected_target_id = "corsair_raider"
			inst.trigger_hit_marker("PRECISION · DRIVE A", "precision")
			view.show_flight(pose, snap_locked, local)
			await process_frame

			_check(inst.hud_rects.has("ballistic_lead_pip"),
				"Ballistic Lead Pip drawn at %dx%d %.2fx" % [int(vp.x), int(vp.y), sc])
			_check(inst.hud_rects.has("hit_marker"),
				"Reticle Hit-Marker drawn at %dx%d %.2fx" % [int(vp.x), int(vp.y), sc])
			_check(inst.hud_rects.has("target_subs_card"),
				"Target Subsystem 5-bar card drawn on LOCKED track at %dx%d %.2fx" % [int(vp.x), int(vp.y), sc])

			var sub_r: Rect2 = inst.hud_rects["target_subs_card"]
			var own_r: Rect2 = inst.hud_rects.get("own_ship_status", Rect2())
			var hb_r: Rect2 = inst.hud_rects.get("weapons_hotbar", Rect2())
			var th_r: Rect2 = inst.hud_rects.get("threat_tti_strip", Rect2())
			_check(not own_r.has_area() or not sub_r.intersects(own_r),
				"Target Subsystem card clears own_ship_status (%dx%d %.2fx)" % [int(vp.x), int(vp.y), sc])
			_check(not hb_r.has_area() or not sub_r.intersects(hb_r),
				"Target Subsystem card clears weapons_hotbar (%dx%d %.2fx)" % [int(vp.x), int(vp.y), sc])
			_check(not th_r.has_area() or not sub_r.intersects(th_r),
				"Target Subsystem card clears threat_tti_strip (%dx%d %.2fx)" % [int(vp.x), int(vp.y), sc])
			_check(sub_r.position.x >= 0.0 and sub_r.end.x <= vp.x and sub_r.end.y <= vp.y - 170.0,
				"Target Subsystem card stays within viewport & above dashboard (%dx%d %.2fx)" % [int(vp.x), int(vp.y), sc])

	# 2. Fog-of-War gating: COARSE track without subsystem telemetry MUST NOT render target_subs_card
	var snap_coarse := _combat_snap("COARSE", false)
	inst.update_flight(pose, snap_coarse, local)
	await process_frame
	_check(not inst.hud_rects.has("target_subs_card"),
		"Fog-of-War: COARSE track hides Target Subsystem 5-bar card")

	# 3. Railgun punch: recoil kick + muzzle flash light + ionized wake + smooth decay
	view.trigger_fx("railgun_fired")
	_check(view._recoil_kick > 0.15 and view._recoil_pitch > 0.01,
		"Railgun fire applies immediate damped camera recoil kick & pitch impulse")
	_check(view._muzzle_flash_light != null and view._muzzle_flash_light.visible and view._muzzle_flash_light.light_energy >= 8.0,
		"Railgun fire illuminates spinal cyan muzzle flash OmniLight3D")
	_check(view._fx_beam != null and view._fx_beam.visible,
		"Railgun fire activates ionized spinal wake beam")
	view.show_flight(pose, snap_locked, local)
	_check(view._camera.position.z > 0.05,
		"Camera position reflects physical aft railgun recoil impulse")
	for _i in range(20):
		view._process(0.05)
	_check(view._recoil_kick == 0.0 and view._recoil_pitch == 0.0 and not view._muzzle_flash_light.visible,
		"Recoil kick & muzzle flash decay smoothly back to zero")

	# 4. Helm event routing -> hit-marker, SoundEngine cues, & Multi-stage Kill Breakup VFX
	scene._on_server_event({
		"reason": "target_subsystem_hit",
		"target_id": "corsair_raider",
		"subsystem": "drive_a",
		"status": "DEGRADED",
		"precision": true,
	})
	_check(snd.last_combat_cue == "precision_hit",
		"Precision subsystem hit triggers SoundEngine precision_hit audio cue")
	_check(inst._hit_marker_kind == "precision" and "PRECISION" in inst._hit_marker_tag and "DRIVE A" in inst._hit_marker_tag,
		"Precision subsystem hit arms reticle hit-marker with PRECISION · DRIVE A")

	scene._on_server_event({
		"reason": "target_subsystem_hit",
		"target_id": "corsair_raider",
		"subsystem": "pd_turret",
		"status": "DESTROYED",
		"precision": false,
	})
	_check(snd.last_combat_cue == "hit_confirm",
		"Standard subsystem hit triggers SoundEngine hit_confirm audio cue")
	_check(inst._hit_marker_kind == "crit" and "DESTROYED" in inst._hit_marker_tag,
		"Destroyed subsystem hit escalates reticle hit-marker to crit")

	scene._on_server_event({
		"reason": "target_neutralized",
		"target_id": "corsair_raider",
		"subsystem": "reactor",
		"kill_kind": "reactor_breach",
		"position_m": [1800.0, 45.0, 0.0],
		"velocity_mps": [-40.0, 180.0, 0.0],
	})
	_check(view._kill_breakup_count == 1,
		"target_neutralized triggers FlightView multi-stage kill breakup")
	_check(view._shockwave_ring != null and view._shockwave_ring.visible,
		"Kill breakup spawns visible expanding shockwave torus ring")
	_check(view._debris_multimesh != null and view._debris_multimesh.visible and view._debris_chunks.size() == 32,
		"Kill breakup launches 32 tumbling MultiMesh fractured hull shards")
	_check(view._kill_flash_light != null and view._kill_flash_light.visible and view._kill_flash_light.light_energy > 15.0,
		"Kill breakup flashes dynamic HDR explosion OmniLight3D")
	_check(view._destroyed_track_ids.has("corsair_raider"),
		"Kill breakup marks neutralized corsair_raider for dark scorched wreck visuals")
	_check(snd.last_combat_cue == "ship_detonation" and vfx.last_event == "ship_detonation",
		"Kill breakup triggers ship_detonation audio cue and CombatVfx spall/flash burst")
	_check(inst._hit_marker_kind == "kill" and "REACTOR BREACH" in inst._hit_marker_tag,
		"Kill event displays KILL · REACTOR BREACH on reticle hit-marker")
	_check(ReadoutLabels.text("mobility_kill") == "Mobility kill" and ReadoutLabels.text("hull_shatter") == "Hull shatter",
		"ReadoutLabels exposes grounded kill-kind labels")

	# Step breakup animation forward 0.3s and verify debris expands & shockwave scales up
	var p0_before: Vector3 = view._debris_chunks[0].pos
	var sw_before: float = view._shockwave_ring.scale.x
	for _k in range(6):
		view._process(0.05)
	var p0_after: Vector3 = view._debris_chunks[0].pos
	var sw_after: float = view._shockwave_ring.scale.x
	_check(p0_after.distance_to(p0_before) > 1.0 and sw_after > sw_before + 5.0,
		"Kill breakup debris tumbles outward & shockwave ring expands dynamically over time")

	scene.queue_free()
	await process_frame
	if _fails > 0:
		printerr("Sprint 80 headless Godot suite FAILED (%d failures)" % _fails)
		quit(1)
	else:
		print("Sprint 80 headless Godot suite PASSED")
		quit(0)
