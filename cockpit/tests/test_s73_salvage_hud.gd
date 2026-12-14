extends SceneTree
## Sprint 73 headless Godot verification: Salvage Job HUD card renders cleanly across
## Accept, Grapple, Wrong-Berth Rejection, and Delivered Receipt states at 1280x760 and 1920x1080
## (default 1.0x and max 1.35x text scale) with zero HUD overlaps, and Ops panel updates job/receipt UI.

const Instruments = preload("res://instruments.gd")
const OpsPanel = preload("res://ops_panel.gd")
const LayoutRails = preload("res://theme/layout_rails.gd")

var _failures: Array[String] = []


func _check(cond: bool, msg: String) -> void:
	if not cond:
		_failures.append(msg)
		push_error("FAIL: " + msg)
	else:
		print("PASS: " + msg)


func _base_salvage_snapshot(stage: String) -> Dictionary:
	var contract := {
		"id": "salvage_ice_core_01",
		"kind": "haul_salvage",
		"title": "Recover Freight Pod 08 (Refined Ice Core) -> Tycho South Collar",
		"target_id": "freight_pod_08",
		"dest_berth": "tycho_south_collar",
		"customer": "Tycho Union Logistics",
		"cargo_label": "Freight Pod 08 · Refined Ice Core",
		"reward_credits": 650,
		"status": "AVAILABLE",
	}
	var snap := {
		"v": 2,
		"epoch": "s73",
		"session": "tug",
		"revision": 10,
		"tick": 120,
		"fixture": "salvage_job_01",
		"ship_id": "resolute",
		"hull_id": "heavy_tug",
		"bridge_class": "LARGE_CIC",
		"armed": true,
		"role": "pilot",
		"held_seats": ["helm", "engineering", "ops", "command"],
		"seat_owners": {"helm": "tug", "engineering": "tug", "ops": "tug", "command": "tug"},
		"hud_bus_online": true,
		"heading_deg": 12.0,
		"pitch_deg": 0.0,
		"roll_deg": 0.0,
		"position_m": [0.0, 0.0, 0.0],
		"velocity_mps": [0.0, 0.0, 0.0],
		"range_m": 424.0,
		"speed_mps": 0.0,
		"closing_mps": 0.0,
		"mass_kg": 2970.0,
		"main_max_n": 24000.0,
		"delivered": 0.0,
		"requested": 0.0,
		"available": 1.0,
		"reasons": [],
		"drive_temp_k": 310.0,
		"t_warn_k": 550.0,
		"t_trip_k": 680.0,
		"dock_state": "FREE",
		"berth_id": "tycho_south_collar",
		"tether_state": "FREE",
		"tether_target": null,
		"tether_tension_n": 0.0,
		"tether_max_n": 900.0,
		"tether_spool": "HOLD",
		"credits": 0,
		"active_contract_id": null,
		"completed_contracts": [],
		"contracts": {"salvage_ice_core_01": contract},
		"subsystems": {
			"drive_a": {"status": "NOMINAL"}, "drive_b": {"status": "NOMINAL"},
			"reactor": {"status": "NOMINAL"}, "radiators": {"status": "NOMINAL"},
			"sensors": {"status": "NOMINAL"}, "pd_turret": {"status": "NOMINAL"},
			"rcs_quad": {"status": "NOMINAL"}, "optics_cam": {"status": "NOMINAL"},
		},
		"compartments": {"atmo_status": "PRESSURIZED", "fire_count": 0, "breach_count": 0, "vacuum_count": 0},
		"tracks": {
			"freight_pod_08": {"kind": "salvage", "position_m": [420.0, 60.0, 0.0], "velocity_mps": [0.0, 0.0, 0.0], "range_m": 424.0, "lock_quality": "LOCKED"},
			"ceres_north_collar": {"kind": "berth", "position_m": [210.0, -240.0, 0.0], "velocity_mps": [0.0, 0.0, 0.0], "range_m": 319.0, "lock_quality": "LOCKED"},
			"tycho_south_collar": {"kind": "berth", "position_m": [-320.0, 180.0, 0.0], "velocity_mps": [0.0, 0.0, 0.0], "range_m": 367.0, "lock_quality": "LOCKED"},
		},
		"alerts": [],
		"gravity_sources": [],
	}
	if stage == "grapple_ready":
		contract["status"] = "ACTIVE"
		snap["active_contract_id"] = "salvage_ice_core_01"
		snap["tracks"]["freight_pod_08"]["position_m"] = [14.0, 0.0, 0.0]
		snap["tracks"]["freight_pod_08"]["range_m"] = 14.0
	elif stage == "wrong_berth":
		contract["status"] = "ACTIVE"
		snap["active_contract_id"] = "salvage_ice_core_01"
		snap["tether_state"] = "ATTACHED"
		snap["tether_target"] = "freight_pod_08"
		snap["tether_tension_n"] = 185.0
		snap["salvage_rejection"] = {
			"reject_reason": "wrong_receiving_berth",
			"berth_id": "ceres_north_collar",
			"expected_berth": "tycho_south_collar",
			"target_id": "freight_pod_08",
			"custodian": "resolute",
		}
		snap["alerts"] = [{"id": 1, "severity": "WARNING", "code": "wrong_receiving_berth", "text": "Transfer rejected at ceres_north_collar (wrong_receiving_berth) · freight_pod_08 booked for tycho_south_collar. Custody: resolute.", "acked": false}]
	elif stage == "receipt":
		contract["status"] = "COMPLETED"
		snap["active_contract_id"] = null
		snap["completed_contracts"] = ["salvage_ice_core_01"]
		snap["credits"] = 650
		snap["salvage_receipt"] = {
			"id": "RCV-salvage_ice_core_01",
			"contract_id": "salvage_ice_core_01",
			"target_id": "freight_pod_08",
			"cargo_label": "Freight Pod 08 · Refined Ice Core",
			"berth_id": "tycho_south_collar",
			"custodian": "tycho_south_collar",
			"customer": "Tycho Union Logistics",
			"reward_credits": 650,
			"peak_load_n": 244.0,
			"tick": 900,
			"credited": true,
		}
	return snap


func _init() -> void:
	call_deferred("_run")


func _run() -> void:
	var scene: Node = load("res://helm.tscn").instantiate()
	root.add_child(scene)
	scene.set_process(false)
	await process_frame
	var inst: Control = scene._view.instruments
	var ops: PanelContainer = scene._ops
	ops.visible = false

	var viewports := [Vector2(1280, 760), Vector2(1920, 1080)]
	var scales := [1.0, 1.45]
	var stages := ["accept", "grapple_ready", "wrong_berth", "receipt"]
	var pose := {"position": Vector3.ZERO, "orientation": Quaternion.IDENTITY, "beacon": Vector3(0, 0, -420), "relative_velocity": Vector3.ZERO}

	for vp_v in viewports:
		var vp: Vector2 = vp_v
		root.size = Vector2i(int(vp.x), int(vp.y))
		await process_frame
		for sc_v in scales:
			var sc: float = sc_v
			scene._main_menu.settings_panel.set_ui_scale(sc)
			await process_frame
			for st_v in stages:
				var st: String = st_v
				var snap := _base_salvage_snapshot(st)
				inst.selected_target_id = "freight_pod_08"
				inst.update_flight(pose, snap, {
					"online": true, "stale": false, "source": "KEYBOARD", "action": "FLY",
					"demand": {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]},
					"cic_dock_rect": scene._cic_dock.get_global_rect() if scene._cic_dock.visible else Rect2(),
					"orientation_inset_rect": scene._orientation_pip.get_global_rect() if scene._orientation_pip.visible else Rect2(),
				})
				await process_frame
				var rects: Dictionary = inst.hud_rects
				var card_ok: bool = rects.has("salvage_job_card")
				_check(card_ok, "salvage_job_card drawn for stage=%s at %dx%d scale=%.2f" % [st, int(vp.x), int(vp.y), sc])
				if card_ok:
					var card: Rect2 = rects["salvage_job_card"]
					var dash_y: float = vp.y - LayoutRails.dashboard_height_for(vp, "FULL") - 26.0
					_check(card.end.y <= dash_y - 4.0, "salvage_job_card clears dashboard (%s %dx%d %.2fx)" % [st, int(vp.x), int(vp.y), sc])
					for other_key in ["contact_detail", "compact_status_pill", "subsystems_strip", "atmo_strip", "ew_strip", "compass_tape"]:
						if rects.has(other_key) and rects[other_key] is Rect2:
							var other: Rect2 = rects[other_key]
							_check(not card.intersects(other), "salvage_job_card does not intersect %s (%s %dx%d %.2fx)" % [other_key, st, int(vp.x), int(vp.y), sc])
					if rects.has("alerts") and rects["alerts"] is Array:
						for al_r in rects["alerts"]:
							if al_r is Rect2:
								_check(not card.intersects(al_r), "salvage_job_card does not intersect alert (%s %dx%d %.2fx)" % [st, int(vp.x), int(vp.y), sc])

	# Verify Ops panel button & receipt labels across accept -> wrong_berth -> receipt
	scene._main_menu.settings_panel.set_ui_scale(1.0)
	ops.visible = true
	ops.update_state(_base_salvage_snapshot("accept"))
	_check(ops._con_btn.text == "ACCEPT JOB" and not ops._con_btn.disabled, "Ops panel shows ACCEPT JOB when salvage contract is available")
	ops.update_state(_base_salvage_snapshot("wrong_berth"))
	_check("WRONG BERTH" in ops._sector_lbl.text and "Tycho South Collar" in ops._sector_lbl.text, "Ops panel surfaces wrong-berth diversion guidance")
	ops.update_state(_base_salvage_snapshot("receipt"))
	_check(ops._con_btn.text == "JOB PAID" and ops._con_btn.disabled, "Ops panel disables contract button with JOB PAID after receipt")
	_check("RCV-salvage_ice_core_01" in ops._sector_lbl.text and "+650 cr" in ops._sector_lbl.text, "Ops panel displays receipt ID and +650 cr payout")

	if _failures.is_empty():
		print("ALL SPRINT 73 SALVAGE HUD CHECKS PASSED")
		quit(0)
	else:
		print("SPRINT 73 SALVAGE HUD FAILURES: %d" % _failures.size())
		quit(1)
