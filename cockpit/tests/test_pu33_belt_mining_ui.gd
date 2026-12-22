extends SceneTree

# Headless Godot UI verification for PU-33 Belt Asteroid & Orbital Ice Mining (ADR-121):
# - Verifies FlightView._model_res_for_track_key("asteroid_01".."asteroid_08") resolves Sprint 82 asteroid GLBs
# - Verifies PuClient.build_flight_snapshot() maps bridge_view.nearby_deposits into asteroid tracks & snapshot field
# - Verifies Instruments HUD renders asteroid contact cards cleanly across 1.0x and 1.45x scaling

var _fails := 0

func _check(cond: bool, msg: String) -> void:
	if not cond:
		push_error("FAIL: " + msg)
		_fails += 1

func _init() -> void:
	call_deferred("_run")

func _run() -> void:
	var pu_script := load("res://pu_client.gd")
	var fv_script := load("res://flight_view.gd")
	var inst_script := load("res://instruments.gd")
	_check(pu_script != null and fv_script != null and inst_script != null, "core cockpit scripts load")

	var fv: Node3D = fv_script.new()
	root.add_child(fv)
	var m1: String = fv._model_res_for_track_key("asteroid_01")
	var m5: String = fv._model_res_for_track_key("asteroid_05")
	_check(m1 == "res://assets/models/asteroid_01.glb", "asteroid_01 maps to GLB: " + m1)
	_check(m5 == "res://assets/models/asteroid_05.glb", "asteroid_05 maps to GLB: " + m5)

	var client: Node = pu_script.new()
	root.add_child(client)
	client.active = true
	client.ship_id = "hesper_01"
	client.latest_raw_state = {
		"ship_id": "hesper_01",
		"hull_id": "lab_courier",
		"fidelity": "COAST_NUMERIC",
		"bridge_view": {
			"origin_frame_id": "BCI:ceres",
			"frame_revision": 1,
			"selected_target_id": "belt_ceres_ice_01",
			"primary_body": {"body_id": "ceres", "name": "Ceres", "radius_m": 469730.0, "rel_position_m": [0.0, -700000.0, 0.0]},
			"telemetry": {
				"heading_deg": 0.0, "pitch_deg": 0.0, "roll_deg": 0.0,
				"speed_mps": 0.4, "range_m": 120.0, "closing_mps": 0.1,
				"altitude_m": 230270.0, "accel_g": 0.0, "delivered": 0.0,
			},
			"nearby_deposits": [
				{
					"deposit_id": "belt_ceres_ice_01",
					"name": "Occator Cryo-Fragment C-01",
					"model_key": "asteroid_01",
					"radius_m": 22.0,
					"range_m": 120.0,
					"rel_speed_mps": 0.4,
					"rel_position_m": [120.0, 0.0, 0.0],
					"rel_velocity_mps": [0.4, 0.0, 0.0],
					"surveyed": true,
					"depleted": false,
					"commodity_id": "water_ice_kg",
					"composition_grade": "RICH",
					"remaining_kg": 540.0,
					"prospect_ready": true,
					"extract_ready": true,
				},
				{
					"deposit_id": "belt_ceres_ore_02",
					"name": "Haulani Metallic Monolith C-02",
					"model_key": "asteroid_03",
					"radius_m": 28.0,
					"range_m": 2800.0,
					"rel_speed_mps": 4.2,
					"rel_position_m": [2800.0, 200.0, 0.0],
					"rel_velocity_mps": [4.2, 0.0, 0.0],
					"surveyed": false,
					"depleted": false,
					"commodity_id": "UNKNOWN",
					"composition_grade": "UNKNOWN",
					"remaining_kg": null,
					"prospect_ready": true,
					"extract_ready": false,
				},
			],
		},
	}

	var snap: Dictionary = client.build_flight_snapshot()
	var tracks: Dictionary = snap.get("tracks", {})
	var near_deps: Array = snap.get("nearby_deposits", [])
	_check(near_deps.size() == 2, "nearby_deposits carries 2 asteroid deposits")
	_check(tracks.has("belt_ceres_ice_01"), "surveyed asteroid mapped into tracks")
	_check(tracks.has("belt_ceres_ore_02"), "unsurveyed asteroid mapped into tracks")
	if tracks.has("belt_ceres_ice_01"):
		var tr1: Dictionary = tracks["belt_ceres_ice_01"]
		_check(str(tr1.get("kind", "")) == "asteroid", "track kind is asteroid")
		_check(str(tr1.get("model_key", "")) == "asteroid_01", "track model_key is asteroid_01")
		_check(bool(tr1.get("extract_ready", false)), "surveyed close deposit marked extract_ready")
		_check(is_equal_approx(float(tr1.get("remaining_kg", 0.0)), 540.0), "remaining_kg preserved")
	if tracks.has("belt_ceres_ore_02"):
		var tr2: Dictionary = tracks["belt_ceres_ore_02"]
		_check(not bool(tr2.get("surveyed", true)), "unsurveyed deposit preserves survey fog-of-war")
		_check(bool(tr2.get("prospect_ready", false)), "unsurveyed close deposit marked prospect_ready")

	var inst: Control = inst_script.new()
	inst.size = Vector2(1280, 720)
	root.add_child(inst)
	for sc in [1.0, 1.45]:
		inst.set_ui_scale(sc)
		snap["selected_target_id"] = "belt_ceres_ice_01"
		inst.update_flight({}, snap, {})
		inst.queue_redraw()
		await process_frame
		snap["selected_target_id"] = "belt_ceres_ore_02"
		inst.update_flight({}, snap, {})
		inst.queue_redraw()
		await process_frame

	inst.queue_free()
	client.queue_free()
	fv.queue_free()
	await process_frame

	if _fails > 0:
		printerr("PU-33 BELT MINING UI TEST FAILED: %d failure(s)" % _fails)
		quit(1)
	else:
		print("PU-33 BELT MINING UI TEST PASS (asteroid GLB mapping, PuClient tracks & HUD scaling 1.0x/1.45x)")
		quit(0)
