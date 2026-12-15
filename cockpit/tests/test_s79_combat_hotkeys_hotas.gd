extends SceneTree
## Sprint 79 (ADR-073) headless Godot regression suite:
## - CombatHotkeys solo keyboard, UI-guarded mouse, and Dual-VKB button resolution
## - Multi-crew seat authority enforcement (denies Ops actions if Ops seat not held)
## - PilotInput Dual-VKB button map persistence, GUID USB-swap tracking, edge-triggering & HotasWizard live LEDs
## - Segmented HUD Weapons Hotbar zero-overlap across 1280x760 & 1920x1080 at 1.00x & 1.45x (and hidden on unarmed/MINIMAL)

const CombatHotkeys = preload("res://combat_hotkeys.gd")
const PilotInput = preload("res://pilot_input.gd")
const HotasWizard = preload("res://menu/hotas_wizard.gd")
const OpsPanel = preload("res://ops_panel.gd")

var _fails := 0


func _check(cond: bool, msg: String) -> void:
	if not cond:
		_fails += 1
		printerr("FAIL: " + msg)
	else:
		print("PASS: " + msg)


func _combat_snap(ops_held: bool = true, armed: bool = true, unarmed_hull: bool = false) -> Dictionary:
	var seats: Array = ["helm", "ops"] if ops_held else ["helm"]
	return {
		"v": 2,
		"epoch": "s79",
		"session": "native-helm-01",
		"revision": 42,
		"tick": 240,
		"fixture": "tutorial_01" if unarmed_hull else "knife_fight_01",
		"ship_id": "vanguard",
		"hull_id": "lab_ship" if unarmed_hull else "corvette_escort",
		"armed": armed,
		"role": "pilot",
		"held_seats": seats,
		"hud_bus_online": true,
		"heading_deg": 0.0,
		"pitch_deg": 0.0,
		"roll_deg": 0.0,
		"position_m": [0.0, 0.0, 0.0],
		"velocity_mps": [20.0, 0.0, 0.0],
		"range_m": 2200.0,
		"speed_mps": 20.0,
		"closing_mps": 60.0,
		"mass_kg": 1600.0,
		"main_max_n": 18000.0,
		"delivered": 0.2,
		"requested": 0.2,
		"available": 1.0,
		"reasons": [],
		"drive_temp_k": 330.0,
		"t_warn_k": 550.0,
		"t_trip_k": 680.0,
		"dock_state": "FREE",
		"railgun_ammo": 0 if unarmed_hull else 24,
		"railgun_ammo_cap": 0 if unarmed_hull else 24,
		"torpedo_ammo": 0 if unarmed_hull else 6,
		"torpedo_ammo_cap": 0 if unarmed_hull else 6,
		"ordnance_family": "" if unarmed_hull else "missile",
		"ordnance_ammo": 0 if unarmed_hull else 10,
		"ordnance_ammo_cap": 0 if unarmed_hull else 10,
		"pd_ammo": 0 if unarmed_hull else 48,
		"pdc_mode": "INTERCEPT",
		"cm_ammo": 0 if unarmed_hull else 14,
		"target_subsystem": "auto",
		"boresight_target_id": null if unarmed_hull else "corsair_raider",
		"boresight_aligned": not unarmed_hull,
		"boresight_err_deg": 0.9,
		"fire_control": {"state": "LOCKED", "target_id": "corsair_raider", "progress": 1.0} if not unarmed_hull else {},
		"tracks": {
			"corsair_raider": {"id": "corsair_raider", "kind": "ship", "hostile": true, "lost": false, "range_m": 2200.0, "position_m": [2200.0, 0.0, 0.0], "velocity_mps": [-40.0, 0.0, 0.0]},
			"jackal_skiff": {"id": "jackal_skiff", "kind": "ship", "hostile": true, "lost": false, "range_m": 3100.0, "position_m": [3100.0, 200.0, 0.0], "velocity_mps": [-30.0, 0.0, 0.0]},
		},
		"threats": [] if unarmed_hull else [
			{"id": "torp_10", "kind": "torpedo", "range_m": 710.0, "tti_s": 3.4, "bearing_deg": 8.0, "pdc_state": "ENGAGING", "pdc_prob": 0.72, "priority": true},
			{"id": "torp_11", "kind": "torpedo", "range_m": 1240.0, "tti_s": 6.2, "bearing_deg": 350.0, "pdc_state": "TRACKING", "pdc_prob": 0.65, "priority": false},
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
	# 1. CombatHotkeys solo keyboard, mouse UI-guard, and multi-crew seat authority
	var hk := CombatHotkeys.new()
	var snap := _combat_snap(true, true, false)

	var a_lock := hk.resolve_key(KEY_2, false, snap, "", true, 1000)
	_check(a_lock.handled and not a_lock.denied and a_lock.request == "ops" and a_lock.demand.action == "designate" and a_lock.demand.params.target_id == "corsair_raider",
		"KEY_2 auto-picks nearest hostile corsair_raider when no target selected")

	var a_clr := hk.resolve_key(KEY_2, true, snap, "corsair_raider", true, 1100)
	_check(a_clr.handled and not a_clr.denied and a_clr.demand.action == "designate" and a_clr.demand.params.target_id == "",
		"Shift+2 clears fire-control lock cleanly via designate empty target_id")

	var a_sz := hk.resolve_key(KEY_4, false, snap, "corsair_raider", true, 1200)
	_check(a_sz.handled and a_sz.kind == "salvo_size" and a_sz.salvo_count == 3 and hk.salvo_count == 3,
		"KEY_4 cycles salvo ripple size 2 -> 3")

	var a_slv := hk.resolve_key(KEY_3, false, snap, "corsair_raider", true, 1300)
	_check(a_slv.handled and not a_slv.denied and a_slv.demand.action == "launch_salvo" and int(a_slv.demand.params.count) == 3,
		"KEY_3 emits launch_salvo with updated ripple count 3")

	var a_pdc := hk.resolve_key(KEY_5, false, snap, "corsair_raider", true, 1400)
	_check(a_pdc.handled and not a_pdc.denied and a_pdc.demand.action == "pdc_burst" and a_pdc.demand.params.threat_id == "torp_10",
		"KEY_5 fires manual 40mm PDC burst on priority threat torp_10")

	var a_cm := hk.resolve_key(KEY_6, false, snap, "corsair_raider", true, 1500)
	_check(a_cm.handled and not a_cm.denied and a_cm.demand.action == "launch_countermeasure",
		"KEY_6 deploys countermeasures without conflicting with Holotable")

	var a_sub := hk.resolve_key(KEY_7, false, snap, "corsair_raider", true, 1600)
	_check(a_sub.handled and not a_sub.denied and a_sub.demand.action == "target_subsystem" and a_sub.demand.params.subsystem == "drive_a",
		"KEY_7 cycles target subsystem auto -> drive_a")
	var snap_null_sub := snap.duplicate()
	snap_null_sub["target_subsystem"] = null
	var a_sub_null := hk.resolve_key(KEY_7, false, snap_null_sub, "corsair_raider", true, 1650)
	_check(a_sub_null.handled and not a_sub_null.denied and a_sub_null.demand.params.subsystem == "drive_a",
		"KEY_7 cycles Python null target_subsystem -> drive_a (not stuck on auto)")

	var a_pri := hk.resolve_key(KEY_8, false, snap, "corsair_raider", true, 1700)
	_check(a_pri.handled and not a_pri.denied and a_pri.demand.action == "pdc_priority" and a_pri.demand.params.threat_id == "torp_11",
		"KEY_8 cycles PDC threat priority torp_10 -> torp_11")

	var a_rail := hk.resolve_key(KEY_P, false, snap, "corsair_raider", true, 1800)
	_check(a_rail.handled and not a_rail.denied and a_rail.request == "fire",
		"KEY_P fires railgun when pilot & armed")

	# UI-guarded mouse clicks & unarmed ship guard
	var m_ui := hk.resolve_mouse_button(MOUSE_BUTTON_LEFT, true, false, true, snap, "corsair_raider", true, 1900)
	_check(not m_ui.handled, "LMB over UI panel never fires railgun")
	var m_3d := hk.resolve_mouse_button(MOUSE_BUTTON_LEFT, true, false, false, snap, "corsair_raider", true, 2000)
	_check(m_3d.handled and not m_3d.denied and m_3d.request == "fire", "LMB in open 3D space fires railgun")
	var m_mmb := hk.resolve_mouse_button(MOUSE_BUTTON_MIDDLE, true, false, false, snap, "corsair_raider", true, 2100)
	_check(m_mmb.handled and not m_mmb.denied and m_mmb.demand.action == "launch_salvo", "MMB in open 3D space launches ripple salvo")
	var m_unarmed := hk.resolve_mouse_button(MOUSE_BUTTON_LEFT, true, false, false, _combat_snap(true, true, true), "", true, 2200)
	_check(not m_unarmed.handled, "LMB ignored cleanly on unarmed training hull")

	# Multi-crew seat authority enforcement vs Solo auto-claim Ops
	var crew_no_ops := _combat_snap(false, true, false)
	crew_no_ops["solo_mode"] = false
	var denied_ops := hk.resolve_key(KEY_3, false, crew_no_ops, "corsair_raider", true, 2300)
	_check(denied_ops.handled and denied_ops.denied and "Ops" in str(denied_ops.toast),
		"Multi-crew mode denies Ops weapon hotkey when Ops seat is not held")
	var solo_unclaimed_ops := _combat_snap(false, true, false)
	solo_unclaimed_ops["solo_mode"] = true
	solo_unclaimed_ops["seat_owners"] = {"helm": "p1", "ops": null}
	var auto_ops := hk.resolve_key(KEY_2, false, solo_unclaimed_ops, "corsair_raider", true, 2350)
	_check(auto_ops.handled and not auto_ops.denied and bool(auto_ops.get("auto_claim_ops", false)) and auto_ops.demand.action == "designate",
		"Solo mode automatically queues claim(ops) + designate when Ops seat is unoccupied")
	var denied_unarmed_fire := hk.resolve_key(KEY_P, false, _combat_snap(true, false, false), "corsair_raider", true, 2400)
	_check(denied_unarmed_fire.handled and denied_unarmed_fire.denied and "Arm" in str(denied_unarmed_fire.toast),
		"Railgun hotkey cleanly refuses fire when drive/weapons are disarmed")

	# 2. PilotInput Dual-VKB combat button bindings, GUID persistence, edge-triggering & HotasWizard LEDs
	var mock := {
		"ids": [0, 1],
		"names": {0: "VKB-Sim Gladiator EVO", 1: "VKB-Sim Omni-Throttle"},
		"guids": {0: "guid_s79_r", 1: "guid_s79_l"},
		"axes": {0: [0.0, 0.0, 0.0, 0.0], 1: [0.0, -1.0, 0.0, 0.0]},
		"btns": {0: {}, 1: {}},
	}
	var pilot := PilotInput.new()
	pilot._joy_provider = func(q: String, id: int, idx: int) -> Variant:
		if q == "ids": return mock.ids
		if q == "name": return mock.names.get(id, "")
		if q == "guid": return mock.guids.get(id, "")
		if q == "axis":
			var a: Array = mock.axes.get(id, [0.0, 0.0, 0.0, 0.0])
			return a[idx] if idx < a.size() else 0.0
		if q == "button":
			return bool((mock.btns.get(id, {}) as Dictionary).get(idx, false))
		return null

	var prof := pilot.build_dual_vkb_profile(0, 1)
	_check(prof.has("buttons") and (prof.buttons as Dictionary).size() == 7,
		"Dual-VKB profile includes all 7 combat button bindings")
	var tmp_p := "user://test_s79_vkb_btns.json"
	_check(pilot.save_profile(tmp_p), "Save Dual-VKB profile with combat buttons")
	var loaded := PilotInput.new()
	loaded._joy_provider = pilot._joy_provider
	loaded.load_profile(tmp_p)
	_check(loaded.profile_issue.is_empty() and loaded._button_bindings.size() == 7,
		"Reload Dual-VKB profile restores all 7 combat button bindings cleanly")
	DirAccess.remove_absolute(ProjectSettings.globalize_path(tmp_p))

	# Simulate trigger held for 2 frames -> fires ONCE (rising-edge only!)
	loaded.device_active = true
	mock.btns[0][0] = true
	mock.btns[1][0] = true  # CM pinky on left throttle
	var p1 := loaded.poll_button_presses()
	var p2 := loaded.poll_button_presses()
	_check(("trigger" in p1) and ("cm" in p1) and p2.is_empty(),
		"poll_button_presses emits rising-edge trigger & cm once without hold-spam")

	# Verify HotasWizard illuminates live TRG & CM LEDs from PilotInput
	var hw := HotasWizard.new()
	hw.bind(loaded)
	root.add_child(hw)
	await process_frame
	hw.refresh()
	_check(bool(hw._schematic.active_buttons.get("trigger", false)) and bool(hw._schematic.active_buttons.get("cm", false)),
		"HotasWizard schematic illuminates live TRG & CM LEDs from Dual-VKB PilotInput")
	hw.filter_bindings("railgun")
	_check(hw._visible_bind_count == 1, "HotasWizard preserves filter('railgun') == 1")
	hw.queue_free()

	# Verify OpsPanel bidirectional salvo_count sync
	var ops := OpsPanel.new()
	root.add_child(ops)
	await process_frame
	var sbox := {"cnt": 0}
	ops.salvo_count_changed.connect(func(c: int) -> void: sbox["cnt"] = c)
	ops.set_salvo_count(4)
	_check(ops._salvo_count == 4 and "×4" in ops._salvo_btn.text, "OpsPanel.set_salvo_count(4) updates button text")
	ops.queue_free()

	# 3. HUD Segmented Weapons Hotbar zero-overlap geometry across 1280x760 & 1920x1080 @ 1.00x & 1.45x
	var scene: Node = load("res://helm.tscn").instantiate()
	root.add_child(scene)
	scene.set_process(false)
	await process_frame
	var inst: Control = scene._view.instruments
	var pose := {"position": Vector3.ZERO, "orientation": Quaternion.IDENTITY, "beacon": Vector3(0, 0, -2200), "relative_velocity": Vector3(0, 0, -20)}
	var local := {
		"online": true, "stale": false, "action": "COMBAT LIVE", "station": "helm",
		"source": "KEYBOARD", "devices": "Keyboard",
		"demand": {"throttle": 0.2, "translation": Vector3.ZERO, "rate": Vector3.ZERO},
		"salvo_count": 3, "hotkey_flash_slot": "salvo",
	}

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
			inst.update_flight(pose, snap, local)
			await process_frame
			_check(inst.hud_rects.has("weapons_hotbar") and inst.hud_rects.has("threat_tti_strip"),
				"Weapons Hotbar & threat strip drawn at %dx%d %.2fx" % [int(vp.x), int(vp.y), sc])
			var hb: Rect2 = inst.hud_rects["weapons_hotbar"]
			var th: Rect2 = inst.hud_rects["threat_tti_strip"]
			_check(not hb.intersects(th), "Weapons Hotbar clears threat_tti_strip (%dx%d %.2fx)" % [int(vp.x), int(vp.y), sc])
			_check(hb.position.x >= 0.0 and hb.end.x <= vp.x and hb.end.y < vp.y - 180.0,
				"Weapons Hotbar inside viewport & above dashboard (%dx%d %.2fx)" % [int(vp.x), int(vp.y), sc])

	# Hidden in MINIMAL declutter & on unarmed training hull
	inst.declutter_mode = "MINIMAL"
	inst.update_flight(pose, snap, local)
	await process_frame
	_check(not inst.hud_rects.has("weapons_hotbar"), "Weapons Hotbar hides cleanly in MINIMAL declutter mode")
	inst.declutter_mode = "FULL"
	inst.update_flight(pose, _combat_snap(true, true, true), local)
	await process_frame
	_check(not inst.hud_rects.has("weapons_hotbar"), "Weapons Hotbar hides cleanly on unarmed training hull")

	scene.queue_free()
	await process_frame
	if _fails > 0:
		printerr("Sprint 79 Godot suite FAILED (%d failures)" % _fails)
		quit(1)
	else:
		print("Sprint 79 Godot suite ALL PASSED")
		quit(0)
