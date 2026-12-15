extends SceneTree
## Sprint 82 (ADR-076) Headless Godot Suite:
## Verifies native 1:1 PBR GLB scale (~1.0x fit), named sockets, salvage_pod.glb mounting,
## Drydock 10 m grid + 1.8 m EVA tech + proportional hardpoint camera, MainMenu 1:1 backdrop,
## and 3-class bridge selection & unobstructed forward prow sightlines.

const AssetLoader = preload("res://asset_loader.gd")
const ScaleRegistry = preload("res://scale_registry.gd")
const FlightView = preload("res://flight_view.gd")
const DrydockHangar = preload("res://menu/drydock_hangar.gd")
const MainMenu = preload("res://menu/main_menu.gd")

var _fails: Array[String] = []


func _check(cond: bool, msg: String) -> void:
	if cond:
		print("PASS: %s" % msg)
	else:
		push_error("FAIL: %s" % msg)
		_fails.push_back(msg)


func _snap(hull_id: String, bridge_class: String, shutter_closed: bool = false) -> Dictionary:
	return {
		"v": 3, "epoch": 1, "revision": 12, "tick": 120,
		"fixture": "knife_fight_01", "ship_id": "vanguard",
		"hull_id": hull_id, "bridge_class": bridge_class,
		"bridge_shutter_closed": shutter_closed,
		"optics_status": "NOMINAL", "cam_wall_mode": "FWD_OPTICAL",
		"alert_condition": "YELLOW", "hud_bus_online": true,
		"position_m": [0.0, 0.0, 0.0], "velocity_mps": [0.0, 0.0, 0.0],
		"orientation": [0.0, 0.0, 0.0, 1.0], "forward": [1.0, 0.0, 0.0],
		"beacon_m": [1200.0, 0.0, 0.0],
		"berth_id": "ceres_station", "berth_position_m": [800.0, 0.0, 0.0],
		"requested": 0.0, "delivered": 0.0, "radiator_deployed": true,
		"drive_temp_k": 310.0,
		"tracks": {
			"freight_pod_08": {
				"kind": "salvage", "quality": "LOCKED", "hostile": false,
				"position_m": [120.0, 0.0, 0.0], "velocity_mps": [0.0, 0.0, 0.0],
				"forward_world": [1.0, 0.0, 0.0], "up_world": [0.0, 0.0, 1.0],
			},
		},
	}


func _initialize() -> void:
	_run.call_deferred()


func _run() -> void:
	# 1. Verify ALL 6 playable hulls + 5 structures load natively at ~1.00x (zero hacky upscaling!)
	var hull_targets := {
		"kestrel_recon": 28.0,
		"lab_courier": 32.0,
		"morrigan_patrol": 36.0,
		"corvette_escort": 46.0,
		"heavy_tug": 58.0,
		"bastion_gunship": 108.0,
	}
	for hid in hull_targets:
		var inst := AssetLoader.load_glb_instance("res://assets/models/%s.glb" % hid)
		_check(inst != null, "Loads native 1:1 %s.glb" % hid)
		if inst != null:
			var fit := AssetLoader.fit_node_to_length_m(inst, float(hull_targets[hid]), "z")
			_check(absf(fit - 1.0) <= 0.03, "%s.glb is native 1:1 scale (fit=%.4f)" % [hid, fit])
			_check(inst.find_child("Socket_BridgeEye", true, false) != null, "%s.glb exposes Socket_BridgeEye" % hid)
			_check(inst.find_child("Socket_DockCollar", true, false) != null, "%s.glb exposes Socket_DockCollar" % hid)
			_check(inst.find_child("Socket_DriveBell", true, false) != null, "%s.glb exposes Socket_DriveBell" % hid)
			inst.free()

	var struct_targets := {
		"freighter_hull": [185.0, "z"],
		"wreck_hulk": [42.0, "z"],
		"salvage_pod": [14.0, "z"],
		"nav_beacon": [10.0, "longest"],
		"belt_station": [640.0, "z"],
	}
	for sid in struct_targets:
		var inst2 := AssetLoader.load_glb_instance("res://assets/models/%s.glb" % sid)
		_check(inst2 != null, "Loads native 1:1 %s.glb" % sid)
		if inst2 != null:
			var tgt: Array = struct_targets[sid]
			var fit2 := AssetLoader.fit_node_to_length_m(inst2, float(tgt[0]), str(tgt[1]))
			_check(absf(fit2 - 1.0) <= 0.03, "%s.glb is native 1:1 scale (fit=%.4f)" % [sid, fit2])
			if sid == "salvage_pod":
				_check(inst2.find_child("Socket_TowRing", true, false) != null, "salvage_pod.glb exposes Socket_TowRing")
			elif sid == "belt_station":
				_check(inst2.find_child("CentrifugeDrum", true, false) != null, "belt_station.glb exposes CentrifugeDrum")
				_check(inst2.find_child("Socket_DockCollar", true, false) != null, "belt_station.glb exposes Socket_DockCollar")
			inst2.free()

	# 2. DrydockHangar: 1:1 scale mounting, 10 m grid, 1.8 m EVA tech, proportional camera & dimensions badge
	var dd := DrydockHangar.new()
	root.add_child(dd)
	await process_frame
	_check(dd._scale_grid_root != null and dd.scale_grid_spacing_m == 10.0, "DrydockHangar mounts 10 m floor scale grid")
	_check(dd._eva_tech_rig != null and is_equal_approx(dd.eva_tech_height_m, 1.8), "DrydockHangar mounts 1.8 m EVA tech reference")
	_check(dd._cam.near <= 0.5 and dd._cam.far >= 2000.0, "DrydockHangar camera frustum supports 1:1 ships")

	dd.select_hull("kestrel_recon")
	var d_kestrel := dd.orbit_dist
	var txt_kestrel := dd._spec_lbl.text
	dd.select_hull("corvette_escort")
	var d_meridian := dd.orbit_dist
	var txt_meridian := dd._spec_lbl.text
	dd.select_hull("bastion_gunship")
	var d_bastion := dd.orbit_dist
	var txt_bastion := dd._spec_lbl.text

	_check(d_kestrel < d_meridian and d_meridian < d_bastion,
		"DrydockHangar overview distance scales proportionally (Kestrel %.1fm < Meridian %.1fm < Bastion %.1fm)" % [d_kestrel, d_meridian, d_bastion])
	_check(txt_kestrel.contains("28m L") and txt_meridian.contains("46m L") and txt_bastion.contains("108m L"),
		"DrydockHangar spec badge reports exact 1:1 hull lengths across all classes")
	_check(txt_meridian.contains("10m Grid") and txt_meridian.contains("1.8m EVA"),
		"DrydockHangar spec badge surfaces 10 m grid & 1.8 m EVA scale reference")

	dd.focus_hardpoint("rail")
	_check(dd.focused_hardpoint == "rail" and dd.orbit_dist < d_bastion * 0.75,
		"DrydockHangar railgun focus zooms tightly onto 1:1 Bastion bow rails")
	dd.queue_free()

	# 3. MainMenu: true 1:1 orbital backdrop with 640 m spinning Tycho station & dynamic ship framing
	var mm := MainMenu.new()
	root.add_child(mm)
	await process_frame
	_check(mm._backdrop_cam.near >= 1.0 and mm._backdrop_cam.far >= 20_000.0,
		"MainMenu 3D backdrop camera uses 1:1 orbital clip range")
	_check(mm._backdrop_station_drum != null, "MainMenu mounts 640 m belt_station with rotating CentrifugeDrum")
	_check(mm._backdrop_ship_pivot.get_child_count() == 1, "MainMenu mounts 1:1 foreground hero ship")
	var bg_ship := mm._backdrop_ship_pivot.get_child(0) as Node3D
	_check(bg_ship != null and absf(bg_ship.scale.x - 1.0) <= 0.03,
		"MainMenu foreground hero ship renders natively at ~1.0x 1:1 scale")
	mm.queue_free()

	# 4. FlightView: native salvage_pod.glb + exact bridge_eye_g prow + 3-class bridges
	var fv := FlightView.new()
	root.add_child(fv)
	await process_frame
	var pose := {
		"position": Vector3.ZERO,
		"orientation": Quaternion.IDENTITY,
		"beacon": Vector3(0, 0, -1200),
		"relative_velocity": Vector3(0, 0, -10.0),
	}
	var local := {
		"online": true, "stale": false, "action": "S82 TEST", "station": "helm",
		"source": "KEYBOARD", "devices": "Keyboard",
		"demand": {"throttle": 0.0, "rate": [0.0, 0.0, 0.0], "translation": [0.0, 0.0, 0.0]},
	}

	fv.show_flight(pose, _snap("kestrel_recon", "SMALL_CANOPY"), local)
	_check(fv._bridge_courier.visible and fv.bridge_rig.small_rig.visible,
		"Kestrel selects SMALL_CANOPY bridge interior & rig")
	_check(fv._ship_rig.visible and fv._ship_rig.position.is_equal_approx(-ScaleRegistry.hull_spec("kestrel_recon").bridge_eye_g),
		"Kestrel mounts own 1:1 forward prow at exact bridge_eye_g")
	_check(fv._model_res_for_track_key("salvage_pod") == "res://assets/models/salvage_pod.glb",
		"FlightView automatically resolves salvage_pod tracks to native 14 m salvage_pod.glb")
	_check(fv._track_models[0].has("salvage_pod") and fv._track_models[0]["salvage_pod"] != null,
		"FlightView mounts native 14 m salvage_pod.glb onto freight_pod_08 track")

	fv.show_flight(pose, _snap("corvette_escort", "MEDIUM_DECK", false), local)
	_check(fv._bridge_corvette.visible and fv.bridge_rig.medium_rig.visible,
		"Meridian selects MEDIUM_DECK multi-position bridge interior & rig")
	_check(fv._ship_rig.visible and fv._ship_rig.position.is_equal_approx(-ScaleRegistry.hull_spec("corvette_escort").bridge_eye_g),
		"Unshuttered Meridian mounts own 1:1 forward prow at exact bridge_eye_g")

	fv.show_flight(pose, _snap("bastion_gunship", "LARGE_CIC"), local)
	_check(fv._bridge_tug.visible and fv.bridge_rig.large_cic_rig.visible and not fv._ship_rig.visible,
		"Bastion selects windowless LARGE_CIC armored vault interior and hides exterior prow")

	fv.queue_free()

	if _fails.is_empty():
		print("Sprint 82 headless Godot suite PASSED")
		quit(0)
	else:
		push_error("Sprint 82 headless Godot suite FAILED (%d failures)" % _fails.size())
		quit(1)
