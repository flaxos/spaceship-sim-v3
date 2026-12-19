extends SceneTree
## PU-18 Headless Godot UI verification:
## 1. Mission Objective & Ship Situation HUD strip + expandable [Alt+M] card (zero overlap at 1280x760 1.45x & 1920x1080).
## 2. Unmistakable Camera View & Rear-Facing (AFT) HUD Warning Banner + Switch Toast across ORBIT_EXTERIOR & AFT_RETRO.
## 3. MainMenu Win/Loss briefing display + newly exposed scenarios + live PU Controllable Ship Dropdown.
## 4. OrbitalTransferPanel inline PU Controllable Ship Dropdown & ship_switch_requested signal.

const OrbitalTransferPanel = preload("res://orbital_transfer_panel.gd")

var failures: Array[String] = []


func _initialize() -> void:
	call_deferred("run")


func check(ok: bool, msg: String) -> void:
	if not ok:
		failures.append(msg)


func _clear(a: Rect2, b: Rect2, eps: float = 0.5) -> bool:
	if not a.has_area() or not b.has_area():
		return true
	return not a.grow(-eps).intersects(b.grow(-eps))


func _within(r: Rect2, vp: Vector2) -> bool:
	return r.position.x >= -1.0 and r.position.y >= -1.0 and r.end.x <= vp.x + 1.0 and r.end.y <= vp.y + 1.0


func run() -> void:
	root.size = Vector2i(1280, 760)
	await process_frame
	var scene = load("res://helm.tscn").instantiate()
	root.add_child(scene)
	scene.set_process(false)
	await process_frame

	# 1. Verify MainMenu exposes all previously hidden scenarios, Win/Loss lines, and PU Ship Dropdown
	var menu = scene._main_menu
	check(menu != null, "MainMenu must exist")
	for sid in ["flight_lab_01", "expanse_transit_01", "sector_01", "campaign_m01", "campaign_m12"]:
		menu.select_scenario(sid)
		var detail: String = menu._detail_lbl.text
		check("WIN:" in detail, "MainMenu briefing must display WIN conditions for %s" % sid)
		check("LOSS:" in detail, "MainMenu briefing must display LOSS conditions for %s" % sid)
	menu._pu_set_ship_options([
		{"ship_id": "hesper_01", "display_name": "Hesper 01", "hull_id": "lab_courier", "fidelity": "DOCKED", "controllable": true},
		{"ship_id": "kestrel_02", "display_name": "Kestrel 02", "hull_id": "kestrel_recon", "fidelity": "ACTIVE", "controllable": true},
		{"ship_id": "obs_03", "display_name": "Obs 03", "hull_id": "heavy_tug", "fidelity": "ACTIVE", "controllable": false},
	], "hesper_01")
	check(menu.pu_ship_option_ids() == ["hesper_01", "kestrel_02"], "MainMenu PU ship dropdown must include only controllable ships: %s" % str(menu.pu_ship_option_ids()))

	# 2. Verify Mission Strip, [Alt+M] Card, and Rear-Facing AFT Camera Banner across 1280x760 (1.45x) & 1920x1080
	var view = scene._view
	var hud = view.instruments
	var pose := {
		"position": Vector3.ZERO,
		"orientation": Quaternion.IDENTITY,
		"beacon": Vector3(0, 0, -90000),
		"relative_velocity": Vector3(0, 0, -40),
	}
	var snap := {
		"v": 3, "epoch": "pu18", "session": "s1", "revision": 10, "fixture": "campaign_m12",
		"ship_id": "rocinante", "hull_id": "corvette_escort", "bridge_class": "LARGE_CIC",
		"cam_wall_mode": "FWD_OPTICAL", "hud_bus_online": true, "armed": true, "role": "pilot",
		"range_m": 90000.0, "speed_mps": 40.0, "closing_mps": 40.0, "delivered": 0.25, "available": 1.0,
		"main_fuel_kg": 48.4, "main_fuel_cap_kg": 220.0, "drive_temp_k": 420.0, "t_warn_k": 1100.0,
		"mission_brief": {
			"mission_id": "campaign_m12",
			"title": "Act V · M12 · The Longest Burn",
			"summary": "180 km crossing at 22% reserve fuel. Refuel at Cache Alpha (90 km).",
			"role_hint": "Helm + Engineering · Conserve fuel and watch degraded Bank B",
			"win_conditions": ["Dock at Ganymede Outpost before 90:00", "OR hold at Refuel Cache Alpha"],
			"loss_conditions": ["Player ship mission-killed", "Deadline expires (90:00)"],
			"key_landmarks": [{"id": "refuel_cache_alpha", "label": "Refuel Cache Alpha (90 km)", "kind": "refuel"}],
		},
		"mission_status": {
			"step": "Refuel at Refuel Cache Alpha (90.0 km)",
			"sit": "LOW FUEL 48 kg (1308 m/s) · Conserve burn",
			"warn": ["LOW_FUEL"],
			"dl_s": 5400,
			"chk": [0, 0],
		},
		"tracks": {
			"refuel_cache_alpha": {"position_m": [90000.0, 0.0, 0.0], "velocity_mps": [0.0, 0.0, 0.0], "kind": "beacon"},
		},
		"subsystems": {"drive_a": {"status": "NOMINAL"}, "reactor": {"status": "NOMINAL"}},
	}

	for vp_pair in [[Vector2i(1280, 760), 1.45], [Vector2i(1920, 1080), 1.0]]:
		root.size = vp_pair[0]
		hud.ui_font_scale = float(vp_pair[1])
		await process_frame
		var vp := Vector2(vp_pair[0])
		view.camera_mode = "HELM_COCKPIT"
		var local_fwd := {
			"online": true, "stale": false, "station": "helm", "action": "PILOT INPUT LIVE",
			"mission_card_open": false, "camera_toast_until_us": 0,
			"orientation_inset_rect": Rect2(28, 128, 180, 118),
			"cic_dock_rect": Rect2(320, 56, 520, 26),
		}
		view.show_flight(pose, snap, local_fwd)
		hud.queue_redraw()
		await process_frame
		check(hud.hud_rects.has("mission_strip"), "Mission strip must render at %s" % str(vp_pair[0]))
		if hud.hud_rects.has("mission_strip"):
			var mr: Rect2 = hud.hud_rects["mission_strip"]
			check(_within(mr, vp), "Mission strip must stay within viewport at %s: %s" % [str(vp_pair[0]), str(mr)])
			check(_clear(mr, Rect2(28, 128, 180, 118)), "Mission strip must not overlap OrientationGhostPiP at %s" % str(vp_pair[0]))
		check(not hud.hud_rects.has("aft_cam_warning"), "Forward HELM_COCKPIT must not show AFT warning")

		# Expand [Alt+M] Mission & Situation Card
		var local_card := local_fwd.duplicate()
		local_card["mission_card_open"] = true
		view.show_flight(pose, snap, local_card)
		hud.queue_redraw()
		await process_frame
		check(hud.hud_rects.has("mission_card"), "Expanded [Alt+M] mission card must render at %s" % str(vp_pair[0]))
		if hud.hud_rects.has("mission_card"):
			check(_within(hud.hud_rects["mission_card"], vp), "Expanded mission card must stay within viewport at %s" % str(vp_pair[0]))

	# 3. Verify Rear-Facing AFT Camera Detection & Unmistakable Banner (ORBIT_EXTERIOR rotated 180° + LARGE_CIC AFT_RETRO)
	view.camera_mode = "ORBIT_EXTERIOR"
	view.orbit_target_locked = false
	view.orbit_yaw = PI  # Camera ahead of bow looking backward at stern/aft!
	view.orbit_pitch = 0.05
	var local_aft := {
		"online": true, "stale": false, "station": "helm", "action": "PILOT INPUT LIVE",
		"mission_card_open": false,
		"camera_toast_until_us": Time.get_ticks_usec() + 2_000_000,
		"cic_dock_rect": Rect2(320, 56, 520, 26),
	}
	view.show_flight(pose, snap, local_aft)
	hud.queue_redraw()
	await process_frame
	var ci_orbit: Dictionary = view.camera_facing_info(pose, snap)
	check(bool(ci_orbit.get("is_rear_facing", false)), "ORBIT_EXTERIOR at yaw=PI must flag is_rear_facing=true (got %s)" % str(ci_orbit))
	check(str(ci_orbit.get("facing", "")) == "AFT", "ORBIT_EXTERIOR at yaw=PI must report facing=AFT")
	check(hud.hud_rects.has("aft_cam_warning"), "Rear-facing ORBIT_EXTERIOR must draw unmistakable aft_cam_warning banner")
	check(hud.hud_rects.has("camera_toast"), "Camera switch toast must draw while camera_toast_until_us is active")

	# Also verify LARGE_CIC AFT_RETRO synthetic wall cam triggers AFT warning
	view.camera_mode = "HELM_COCKPIT"
	var snap_retro := snap.duplicate(true)
	snap_retro["cam_wall_mode"] = "AFT_RETRO"
	view.show_flight(pose, snap_retro, local_aft)
	hud.queue_redraw()
	await process_frame
	var ci_retro: Dictionary = view.camera_facing_info(pose, snap_retro)
	check(bool(ci_retro.get("is_rear_facing", false)), "LARGE_CIC AFT_RETRO cam wall must flag is_rear_facing=true")
	check(str(ci_retro.get("short", "")) == "AFT RETRO", "AFT_RETRO short badge must read AFT RETRO")
	check(hud.hud_rects.has("aft_cam_warning"), "AFT_RETRO cam wall must draw aft_cam_warning banner")

	# 4. Verify OrbitalTransferPanel live Controllable Ship Dropdown + switch signal
	var op := OrbitalTransferPanel.new()
	root.add_child(op)
	await process_frame
	var switched_to := []
	op.ship_switch_requested.connect(func(sid: String) -> void: switched_to.append(sid))
	op.set_orbital_snapshot({
		"ship_id": "hesper_01",
		"ship_visible": true,
		"fidelity": "DOCKED",
		"sim_time_s": 0.0,
		"rate_num": 1,
		"rate_den": 1,
		"available_ships": [
			{"ship_id": "hesper_01", "display_name": "Hesper 01", "hull_id": "lab_courier", "fidelity": "DOCKED", "controllable": true},
			{"ship_id": "kestrel_02", "display_name": "Kestrel 02", "hull_id": "kestrel_recon", "fidelity": "ACTIVE", "controllable": true},
			{"ship_id": "obs_03", "display_name": "Obs 03", "hull_id": "heavy_tug", "fidelity": "ACTIVE", "controllable": false},
		],
	})
	check(op.controllable_ship_ids() == ["hesper_01", "kestrel_02"], "Orbital panel ship dropdown must show only controllable ships: %s" % str(op.controllable_ship_ids()))
	op._ship_select.select(1)
	op._ship_select.item_selected.emit(1)
	check(switched_to == ["kestrel_02"], "Selecting second controllable ship in dropdown must emit ship_switch_requested('kestrel_02'), got %s" % str(switched_to))

	if failures.is_empty():
		print("PASS test_pu18_mission_situation_hud (all Mission Strip, [Alt+M] Card, AFT Camera Clarity, MainMenu & PU Ship Dropdown checks green)")
		quit(0)
	else:
		for f in failures:
			push_error("FAIL: " + f)
		quit(1)
