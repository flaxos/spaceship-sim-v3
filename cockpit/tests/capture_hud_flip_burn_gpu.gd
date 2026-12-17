extends SceneTree
## Live RTX 3060 GPU Capture Script for Autopilot/HUD Flip-Burn & Braking Ladder Proof
## Captures 1280x760 (1.00x) Pre-Flip COAST, 1920x1080 ONE-PASS BRAKE, and 1280x760 RCS FINISH.

const FlightView = preload("res://flight_view.gd")


func _init() -> void:
	call_deferred("_run")


func _wait_frames(n: int) -> void:
	for _i in range(n):
		await process_frame


func _make_snap(state: String, rng_m: float, spd: float, retro_deg: float, d_stop: float, t_to_flip: Variant, rcs_fin: bool) -> Dictionary:
	var ng := {
		"brake_capable": true,
		"brake_state": state,
		"flying_aft": (state == "BRAKING" or state == "BURN_NOW"),
		"retro_locked": retro_deg <= 8.0,
		"retro_err_deg": retro_deg,
		"prograde_err_deg": 180.0 - retro_deg,
		"d_stop_m": d_stop,
		"brake_margin_m": rng_m - d_stop,
		"t_flip_s": 6.4 if retro_deg > 10.0 else 0.0,
		"t_stop_live_s": 9.8 if state == "BRAKING" else null,
		"recommended_brake_throttle": 0.78,
	}
	if t_to_flip != null:
		ng["t_to_flip_s"] = t_to_flip
	if rcs_fin:
		ng["rcs_finish"] = true
	return {
		"v": 3, "epoch": "hud_gpu_proof", "session": "native-helm-01", "revision": 42, "tick": 600,
		"fixture": "flight_lab_02", "ship_id": "lab_ship", "hull_id": "morrigan_patrol",
		"loadout_id": "balanced", "armed": true, "mode": "assist",
		"assist_mode": "GOTO_TARGET", "assist_phase": "BRAKE" if state == "BRAKING" else "COAST",
		"target_id": "approach_beacon", "hud_bus_online": true,
		"delivered": 0.78 if state == "BRAKING" else 0.0, "requested": 0.78 if state == "BRAKING" else 0.0,
		"available": 1.0, "reasons": [],
		"main_fuel_kg": 112.4, "rcs_fuel_kg": 24.8, "remaining_dv_mps": 940.0,
		"drive_temp_k": 430.0, "t_warn_k": 650.0, "accel_g": 0.65 if state == "BRAKING" else 0.0,
		"reactor_cap": 1.0, "radiator_deployed": true,
		"heading_deg": 0.0, "pitch_deg": 0.0, "roll_deg": 0.0, "eta_s": 24.0,
		"range_m": rng_m, "speed_mps": spd, "closing_mps": spd,
		"position_m": [0.0, 0.0, 0.0], "velocity_mps": [spd, 0.0, 0.0],
		"beacon_id": "approach_beacon", "beacon_position_m": [rng_m, 0.0, 0.0],
		"alert_condition": "YELLOW",
		"nav_guidance": ng,
		"tracks": {
			"approach_beacon": {
				"id": "approach_beacon", "kind": "beacon", "lost": false,
				"position_m": [rng_m, 0.0, 0.0], "velocity_mps": [0.0, 0.0, 0.0], "range_m": rng_m,
			},
		},
		"subsystems": {
			"drive_a": {"health": 1.0, "status": "NOMINAL"}, "reactor": {"health": 1.0, "status": "NOMINAL"},
			"sensors": {"health": 1.0, "status": "NOMINAL"}, "rcs_quad": {"health": 1.0, "status": "NOMINAL"},
		},
		"compartments": {"breach_count": 0, "fire_count": 0, "mean_pressure_kpa": 101.3, "decks": [{"id": "bridge", "pressure_kpa": 101.3}]},
		"banks": {"a": {"status": "NOMINAL"}, "b": {"status": "NOMINAL"}},
	}


func _capture(fv: Node, out_dir: String, fname: String, size: Vector2i, snap: Dictionary, action: String) -> void:
	DisplayServer.window_set_size(size)
	root.size = size
	var pose := {
		"position": Vector3.ZERO,
		"orientation": Quaternion.IDENTITY,
		"beacon": Vector3(float(snap["range_m"]), 0.0, 0.0),
		"relative_velocity": Vector3(float(snap["speed_mps"]), 0.0, 0.0),
	}
	var local := {
		"online": true, "stale": false, "action": action, "source": "AUTO",
		"demand": {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]},
		"mapping": "KB", "activity": "ASSIST",
	}
	fv.show_flight(pose, snap, local)
	await _wait_frames(8)
	await RenderingServer.frame_post_draw
	var img := root.get_viewport().get_texture().get_image()
	if img == null or img.save_png(out_dir.path_join(fname)) != OK:
		push_error("Failed saving " + fname)
		quit(1)
		return
	print("HUD_FLIPBURN_SHOT_OK:", out_dir.path_join(fname), " ", img.get_width(), "x", img.get_height())


func _run() -> void:
	var out_dir := ProjectSettings.globalize_path("res://../build/autopilot-hud-proof")
	for arg in OS.get_cmdline_user_args():
		if arg.begins_with("--out="):
			var raw := arg.substr(6)
			out_dir = raw if raw.is_absolute_path() else ProjectSettings.globalize_path("res://../" + raw)
	DirAccess.make_dir_recursive_absolute(out_dir)

	var fv := FlightView.new()
	root.add_child(fv)
	await _wait_frames(4)
	await _capture(fv, out_dir, "hud_preflip_1280x760.png", Vector2i(1280, 760),
		_make_snap("COAST", 860.0, 42.0, 174.0, 560.0, 7.1, false), "PRE-FLIP COAST")
	await _capture(fv, out_dir, "hud_onepass_brake_1920x1080.png", Vector2i(1920, 1080),
		_make_snap("BRAKING", 410.0, 32.5, 1.4, 385.0, null, false), "ONE-PASS BRAKE")
	await _capture(fv, out_dir, "hud_rcs_finish_1280x760.png", Vector2i(1280, 760),
		_make_snap("COAST", 48.0, 1.4, 8.0, 14.0, null, true), "RCS FINISH")
	fv.queue_free()
	quit(0)
