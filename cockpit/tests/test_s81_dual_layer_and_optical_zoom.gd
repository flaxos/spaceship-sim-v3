extends SceneTree
## Sprint 81 (ADR-075) headless Godot regression suite:
## - ScaleRegistry 1:1 manifest sync across all 6 hulls & exterior structures
## - AssetLoader AABB measurement, fit_node_to_length_m() 1:1 scaling & upgraded 250 km LODs
## - FlightView Dual-Layer Depth Renderer (Exterior near=1.0/far=250,000 + Foreground Cockpit SubViewport near=0.04/far=20.0)
## - Hull-proportional Orbit Camera + mouse zoom, own-ship prow visibility, collar-flush docking offset,
##   bow-winch salvage tether anchoring, per-hull contact GLB mounting & long-range torch flares
## - 4x / 12x Optical Target Zoom PIP across all bridge classes, Fog-of-War hull gating & zero-overlap layout

const ScaleRegistry = preload("res://scale_registry.gd")
const AssetLoader = preload("res://asset_loader.gd")

var _fails := 0


func _check(cond: bool, msg: String) -> void:
	if not cond:
		_fails += 1
		printerr("FAIL: " + msg)
	else:
		print("PASS: " + msg)


func _make_snap(hull_id: String = "corvette_escort", shutter_closed: bool = false, optics_st: String = "NOMINAL",
		track_qual: String = "LOCKED", tethered: bool = false) -> Dictionary:
	var raider := {
		"id": "corsair_raider",
		"kind": "ship",
		"hostile": true,
		"lost": false,
		"lock_quality": track_qual,
		"range_m": 2400.0,
		"position_m": [2400.0, 80.0, 0.0],
		"velocity_mps": [-40.0, 0.0, 0.0],
		"forward_world": [-1.0, 0.0, 0.0],
		"up_world": [0.0, 0.0, 1.0],
	}
	if track_qual == "LOCKED":
		raider["hull_id"] = "corvette_escort"
	var pod := {
		"id": "freight_pod_08",
		"kind": "salvage",
		"hostile": false,
		"lost": false,
		"lock_quality": "LOCKED",
		"range_m": 18.0,
		"position_m": [18.0, 0.0, 0.0],
		"velocity_mps": [0.0, 0.0, 0.0],
	}
	return {
		"v": 2,
		"epoch": "s81",
		"session": "native-helm-01",
		"revision": 92,
		"tick": 300,
		"fixture": "knife_fight_01",
		"ship_id": "vanguard",
		"hull_id": hull_id,
		"armed": true,
		"role": "pilot",
		"held_seats": ["helm", "ops"],
		"hud_bus_online": true,
		"bridge_shutter_closed": shutter_closed,
		"optics_status": optics_st,
		"cam_wall_mode": "FWD_OPTICAL",
		"heading_deg": 0.0,
		"pitch_deg": 0.0,
		"roll_deg": 0.0,
		"position_m": [0.0, 0.0, 0.0],
		"velocity_mps": [20.0, 0.0, 0.0],
		"range_m": 2400.0,
		"speed_mps": 20.0,
		"closing_mps": 60.0,
		"mass_kg": 1600.0,
		"main_max_n": 30000.0,
		"delivered": 0.3,
		"requested": 0.3,
		"available": 1.0,
		"reasons": [],
		"drive_temp_k": 340.0,
		"t_warn_k": 550.0,
		"t_trip_k": 680.0,
		"dock_state": "FREE",
		"berth_id": "ceres_ring_station",
		"berth_position_m": [0.0, 0.0, 0.0],
		"tether_state": "ATTACHED" if tethered else "FREE",
		"tether_target": "freight_pod_08" if tethered else "",
		"tether_tension_n": 180.0 if tethered else 0.0,
		"tether_max_n": 450.0,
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
		"boresight_precision": true,
		"boresight_err_deg": 0.6,
		"boresight_lead_pos_m": [2380.0, 80.0, 0.0],
		"boresight_tof_s": 0.4,
		"fire_control": {"state": "LOCKED", "target_id": "corsair_raider", "progress": 1.0},
		"tracks": {
			"corsair_raider": raider,
			"freight_pod_08": pod,
			"ceres_ring_station": {
				"id": "ceres_ring_station",
				"kind": "berth",
				"hostile": false,
				"lost": false,
				"position_m": [0.0, 0.0, 0.0],
				"forward_world": [-1.0, 0.0, 0.0],
				"up_world": [0.0, 0.0, 1.0],
			},
		},
		"threats": [],
		"alerts": [],
		"salvos": [],
		"projectiles": [],
		"countermeasures": [],
		"gravity_sources": [],
	}


func _initialize() -> void:
	call_deferred("_run")


func _run() -> void:
	# 1. ScaleRegistry canonical 1:1 manifest sync across all 6 hulls & structures
	_check(is_equal_approx(float(ScaleRegistry.hull_spec("kestrel_recon").length_m), 28.0), "ScaleRegistry kestrel_recon == 28.0 m")
	_check(is_equal_approx(float(ScaleRegistry.hull_spec("lab_courier").length_m), 32.0), "ScaleRegistry lab_courier == 32.0 m")
	_check(is_equal_approx(float(ScaleRegistry.hull_spec("morrigan_patrol").length_m), 36.0), "ScaleRegistry morrigan_patrol == 36.0 m")
	_check(is_equal_approx(float(ScaleRegistry.hull_spec("corvette_escort").length_m), 46.0), "ScaleRegistry corvette_escort == 46.0 m")
	_check(is_equal_approx(float(ScaleRegistry.hull_spec("heavy_tug").length_m), 58.0), "ScaleRegistry heavy_tug == 58.0 m")
	_check(is_equal_approx(float(ScaleRegistry.hull_spec("bastion_gunship").length_m), 108.0), "ScaleRegistry bastion_gunship == 108.0 m")
	_check(is_equal_approx(float(ScaleRegistry.structure_spec("belt_station").length_m), 640.0), "ScaleRegistry belt_station == 640.0 m")
	_check(is_equal_approx(float(ScaleRegistry.structure_spec("salvage_pod").length_m), 14.0), "ScaleRegistry salvage_pod == 14.0 m")
	_check(is_equal_approx(ScaleRegistry.visual_station_berth_offset_m("corvette_escort"), 23.0), "Collar flush offset Meridian == 23.0 m")
	_check(ScaleRegistry.resolve_track_model_key("freight_pod_08", {"kind": "salvage"}) == "salvage_pod", "freight_pod_08 resolves to salvage_pod")
	_check(ScaleRegistry.resolve_track_model_key("corsair_raider", {"kind": "ship", "hull_id": "bastion_gunship"}) == "bastion_gunship", "Explicit locked hull_id wins over name heuristics")

	# 2. AssetLoader 1:1 fitting & upgraded 250 km LOD bounds
	var glb_corv := AssetLoader.load_glb_instance("res://assets/models/corvette_escort.glb")
	if glb_corv != null:
		var raw_box := AssetLoader.measure_node_aabb(glb_corv)
		_check(raw_box.size.z > 0.5, "AssetLoader measures non-zero AABB on corvette_escort.glb")
		var fac := AssetLoader.fit_node_to_length_m(glb_corv, 46.0, "z")
		_check(is_equal_approx(raw_box.size.z * fac, 46.0), "fit_node_to_length_m scales corvette_escort to exact 46.0 m")
		var found_lod2 := false
		var stack: Array[Node] = [glb_corv]
		while not stack.is_empty():
			var c: Node = stack.pop_back()
			if c is MeshInstance3D and (c.name.ends_with("_LOD2") or c.name == "LOD2"):
				found_lod2 = is_equal_approx((c as MeshInstance3D).visibility_range_end, 250_000.0)
			for ch in c.get_children():
				stack.push_back(ch)
		_check(found_lod2, "AssetLoader sets LOD2 visibility_range_end == 250,000 m for 1:1 scale")
		glb_corv.free()

	# 3. FlightView Dual-Layer Depth Renderer, 1:1 cameras, own-ship prow, collar-flush docking & bow-winch tether
	var scene: Node = load("res://helm.tscn").instantiate()
	root.add_child(scene)
	scene.set_process(false)
	await process_frame

	var view: Node3D = scene._view
	var sw: Control = view.synthetic_wall
	var inst: Control = view.instruments
	_check(is_equal_approx(view._camera.near, 1.0) and is_equal_approx(view._camera.far, 250_000.0),
		"Layer 1 Exterior Camera3D uses near=1.0 m, far=250,000 m")
	_check(is_equal_approx(view._sun_light.directional_shadow_max_distance, 1200.0),
		"Exterior directional sun shadow range upgraded to 1,200 m")
	_check(view._cockpit_layer != null and view._cockpit_layer.layer == -1,
		"Layer 2 CockpitForegroundLayer mounted on CanvasLayer -1 behind HUD/Wall")
	_check(view._cockpit_vp != null and view._cockpit_vp.own_world_3d and view._cockpit_vp.transparent_bg,
		"Layer 2 Cockpit SubViewport has own_world_3d=true & transparent_bg=true")
	_check(view._cockpit_camera != null and is_equal_approx(view._cockpit_camera.near, 0.04) and is_equal_approx(view._cockpit_camera.far, 20.0),
		"Layer 2 Cockpit Interior Camera3D uses near=0.04 m, far=20.0 m")
	_check(view._cockpit_rig.get_parent() == view._cockpit_vp,
		"Cockpit rig isolated inside Layer 2 foreground SubViewport")

	var pose := {
		"position": Vector3.ZERO,
		"orientation": Quaternion.IDENTITY,
		"beacon": Vector3(0.0, 0.0, -2400.0),
		"relative_velocity": Vector3(0.0, 0.0, -20.0),
	}
	var local := {
		"online": true, "stale": false, "action": "SCALE TEST", "station": "helm",
		"source": "KEYBOARD", "devices": "Keyboard",
		"demand": {"throttle": 0.3, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]},
	}

	# Unshuttered MEDIUM_DECK (corvette_escort): cockpit layer ON, own prow visible & offset by -bridge_eye_g
	view.camera_mode = "HELM_COCKPIT"
	view.selected_target_id = "corsair_raider"
	var snap_corv := _make_snap("corvette_escort", false, "NOMINAL", "LOCKED", false)
	view.show_flight(pose, snap_corv, local)
	await process_frame
	_check(view._cockpit_layer.visible and view._cockpit_rig.visible, "Layer 2 cockpit visible in HELM_COCKPIT")
	_check(view._ship_rig.visible and view._ship_rig.position.y < -4.0 and view._ship_rig.position.z > 8.0,
		"Unshuttered Meridian shows own 1:1 forward prow positioned relative to bridge_eye_g")
	# Collar-flush docking offset: berth forward_world=[-1,0,0] -> Godot +Z; offset along -fg = -Z by 23.0 m
	_check(view._berth.visible and is_equal_approx(view._berth.position.z, -23.0),
		"Berth station visually offset by -23.0 m so 18 m collar meets Meridian nose flush at dist=0")
	# Per-hull contact mounting + long-range torch flare active at 2400 m
	_check(view._track_models[0].has("corvette_escort") and view._track_flares[0].visible,
		"Contact rig mounts per-hull corvette_escort 1:1 GLB + active long-range torch flare at 2.4 km")

	# Shuttered MEDIUM_DECK & LARGE_CIC (bastion_gunship): own prow hidden cleanly
	view.show_flight(pose, _make_snap("corvette_escort", true), local)
	_check(not view._ship_rig.visible, "Shuttered Medium Deck hides exterior prow cleanly")
	view.show_flight(pose, _make_snap("bastion_gunship", false), local)
	_check(not view._ship_rig.visible, "Windowless LARGE_CIC (Bastion) hides exterior prow cleanly")

	# Hull-proportional ORBIT_EXTERIOR camera distance + zoom
	view.camera_mode = "ORBIT_EXTERIOR"
	view.orbit_zoom_scale = 1.0
	view.show_flight(pose, _make_snap("kestrel_recon"), local)
	var d_kestrel: float = (view._camera.position as Vector3).length()
	view.show_flight(pose, _make_snap("corvette_escort"), local)
	var d_meridian: float = (view._camera.position as Vector3).length()
	view.show_flight(pose, _make_snap("bastion_gunship"), local)
	var d_bastion: float = (view._camera.position as Vector3).length()
	_check(not view._cockpit_layer.visible and view._ship_rig.visible,
		"ORBIT_EXTERIOR hides Layer 2 cockpit SubViewport and shows full exterior hull")
	_check(d_bastion > d_meridian * 2.0 and d_meridian > d_kestrel * 1.4,
		"ORBIT_EXTERIOR camera distance scales proportionally (Bastion %.1fm > Meridian %.1fm > Kestrel %.1fm)" % [d_bastion, d_meridian, d_kestrel])
	var z_in: float = view.adjust_orbit_zoom(3.0)
	view.show_flight(pose, _make_snap("bastion_gunship"), local)
	_check(z_in < 1.0 and (view._camera.position as Vector3).length() < d_bastion * 0.8,
		"adjust_orbit_zoom smoothly zooms exterior orbit camera closer")

	# Bow-winch salvage tether anchoring on heavy_tug
	view.show_flight(pose, _make_snap("heavy_tug", false, "NOMINAL", "LOCKED", true), local)
	_check(view._tether_beam.visible and view._tether_beam.position.z < -25.0,
		"Salvage tether beam anchors visually to heavy_tug bow winch hardpoint with pod clearance")

	# 4. 4x / 12x Optical Target Zoom PIP across bridge classes, Fog-of-War & zero overlap
	view.camera_mode = "HELM_COCKPIT"
	_check(sw.cycle_optical_zoom() == 4, "Optical zoom cycles OFF -> 4x")
	_check(sw.cycle_optical_zoom() == 12, "Optical zoom cycles 4x -> 12x")
	_check(sw.cycle_optical_zoom() == 1, "Optical zoom cycles 12x -> OFF")

	sw.set_optical_zoom(4)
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
			view.show_flight(pose, snap_corv, local)
			await process_frame
			_check(sw.visible and sw.optical_zoom_active and sw.optical_zoom_rect.has_area(),
				"4x Optical Target Zoom PIP active on unshuttered Medium Deck (%dx%d %.2fx)" % [int(vp.x), int(vp.y), sc])
			_check(sw._zoom_camera != null and is_equal_approx(sw._zoom_camera.fov, 16.5),
				"4x Optical Zoom camera uses 16.5 deg telephoto FOV (%dx%d %.2fx)" % [int(vp.x), int(vp.y), sc])
			var zr: Rect2 = sw.optical_zoom_rect
			var hb: Rect2 = inst.hud_rects.get("weapons_hotbar", Rect2())
			var subs_r: Rect2 = inst.hud_rects.get("target_subs_card", Rect2())
			_check(zr.position.x >= 0.0 and zr.end.x <= vp.x and zr.end.y <= vp.y - 200.0,
				"Optical Zoom PIP fits inside viewport & above dashboard (%dx%d %.2fx)" % [int(vp.x), int(vp.y), sc])
			_check(not hb.has_area() or not zr.intersects(hb),
				"Optical Zoom PIP clears weapons_hotbar (%dx%d %.2fx)" % [int(vp.x), int(vp.y), sc])
			_check(not subs_r.has_area() or not zr.intersects(subs_r),
				"Optical Zoom PIP clears target_subs_card (%dx%d %.2fx)" % [int(vp.x), int(vp.y), sc])

	sw.set_optical_zoom(12)
	view.show_flight(pose, snap_corv, local)
	await process_frame
	_check(is_equal_approx(sw._zoom_camera.fov, 5.5) and sw.optical_zoom_target_id == "corsair_raider",
		"12x Optical Zoom tightens telephoto FOV to 5.5 deg locked onto corsair_raider")

	# Optics offline cleanly disables telephoto SubViewport updates
	view.show_flight(pose, _make_snap("corvette_escort", false, "OFFLINE"), local)
	await process_frame
	_check(sw._zoom_vp.render_target_update_mode == SubViewport.UPDATE_DISABLED,
		"Optics OFFLINE disables live telephoto render feed while displaying offline warning")

	scene.queue_free()
	await process_frame
	if _fails > 0:
		printerr("Sprint 81 headless Godot suite FAILED (%d failures)" % _fails)
		quit(1)
	else:
		print("Sprint 81 headless Godot suite PASSED")
		quit(0)
