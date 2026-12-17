extends SceneTree
## PU-07 Live RTX 3060 GPU Capture Script:
## Renders CIC ORBITAL VIEW (Dawn Ceres 700 <-> 1,000 km transfer + Return-After-Absence Summary)
## at 1920x1080 (1.00x) and 1280x760 (1.45x) and writes PNGs to the requested output dir.

const CicOverlay = preload("res://cic_holotable_overlay.gd")
const MainMenu = preload("res://menu/main_menu.gd")


func _init() -> void:
	call_deferred("_run")


func _run() -> void:
	var out_dir := "build/pu07-ceres-proof"
	for arg in OS.get_cmdline_user_args():
		if arg.begins_with("--out="):
			out_dir = arg.substr(6)
	DirAccess.make_dir_recursive_absolute(out_dir)

	var cic := CicOverlay.new()
	cic.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	root.add_child(cic)
	cic.visible = true
	cic.set_persistent_mode(true)
	cic.update_persistent_header("CAPTAIN · HESPER_01 · RUNNING", "CERES SECTOR · R 820.0 km · V 276.4 m/s · MODE COAST_ANALYTIC")

	# Realistic mid-transfer Dawn Ceres snapshot + Lambert arc samples
	var samples := []
	for k in range(33):
		var frac := float(k) / 32.0
		var r := lerpf(700000.0, 1000000.0, frac)
		var ang := lerpf(0.0, PI, frac)
		samples.append({"r_m": [cos(ang) * r, sin(ang) * r, 0.0]})

	var snap := {
		"ship_id": "hesper_01",
		"frame_id": "BCI:ceres",
		"fidelity": "COAST_ANALYTIC",
		"sim_time_s": 3600.0,
		"position_m": [cos(1.15) * 820000.0, sin(1.15) * 820000.0, 0.0],
		"velocity_mps": [-sin(1.15) * 276.4, cos(1.15) * 276.4, 0.0],
		"main_fuel_kg": 592.4,
		"rcs_fuel_kg": 119.2,
		"temp_k": 388.0,
		"docked_station_id": "",
		"catalogue": {
			"loaded": true,
			"version": "pu-sol-ceres-v1",
			"hash": "pu07_gpu_capture",
			"bodies": {
				"ceres": {"body_id": "ceres", "name": "1 Ceres", "gm_m3_s2": 62.62905e9, "radius_m": 469730.0},
			},
			"stations": {
				"ceres_low_depot": {
					"station_id": "ceres_low_depot",
					"name": "Ceres Low Depot",
					"parent_body_id": "ceres",
					"public_visible": true,
					"elements": {"a_m": 700000.0, "e": 0.0, "m0_rad": 0.0},
					"ports": [{"berth_id": "berth_alpha"}, {"berth_id": "berth_beta"}],
				},
				"ceres_high_depot": {
					"station_id": "ceres_high_depot",
					"name": "Ceres High Depot",
					"parent_body_id": "ceres",
					"public_visible": true,
					"elements": {"a_m": 1000000.0, "e": 0.0, "m0_rad": deg_to_rad(38.9426)},
					"ports": [{"berth_id": "berth_alpha"}, {"berth_id": "berth_beta"}],
				},
			},
		},
		"trajectory_samples": samples,
		"candidates": [
			{"plan_id": "p_fast", "candidate_hash": "h1", "profile_name": "FAST", "tof_s": 7120.0, "total_dv_mps": 66.8, "estimated_propellant_kg": 38.5},
			{"plan_id": "p_bal", "candidate_hash": "h2", "profile_name": "BALANCED", "tof_s": 9345.0, "total_dv_mps": 55.6, "estimated_propellant_kg": 31.2},
			{"plan_id": "p_eco", "candidate_hash": "h3", "profile_name": "FUEL_SAVER", "tof_s": 9960.0, "total_dv_mps": 52.1, "estimated_propellant_kg": 29.0},
			{"plan_id": "p_lowg", "candidate_hash": "h4", "profile_name": "LOW_G", "tof_s": 10520.0, "total_dv_mps": 53.9, "estimated_propellant_kg": 30.1},
		],
		"absence_summary": {
			"plan_status": "EXECUTING",
			"plan_phase": "COAST",
			"elapsed_s": 3600.0,
			"delivered_impulse_n_s": 136400.0,
			"consumed_propellant_kg": 15.5,
			"main_fuel_kg": 592.4,
			"temp_k": 388.0,
			"fidelity": "COAST_ANALYTIC",
		},
	}

	# Capture 1: 1920x1080 @ 1.00x
	DisplayServer.window_set_size(Vector2i(1920, 1080))
	cic.ui_font_scale = 1.0
	cic.orbital_panel.apply_scale(1.0)
	cic.update_orbital_snapshot(snap)
	for _i in range(6):
		await process_frame
	var img1080 := root.get_viewport().get_texture().get_image()
	img1080.save_png(out_dir.path_join("pu07_godot_orbital_1080p.png"))

	# Capture 2: 1280x760 @ 1.45x max text scale
	DisplayServer.window_set_size(Vector2i(1280, 760))
	cic.ui_font_scale = 1.45
	cic.orbital_panel.apply_scale(1.45)
	cic.update_orbital_snapshot(snap)
	for _i in range(6):
		await process_frame
	var img760 := root.get_viewport().get_texture().get_image()
	img760.save_png(out_dir.path_join("pu07_godot_orbital_760p_145x.png"))

	# Capture 3: MainMenu PERSISTENT UNIVERSE tab (1920x1080)
	cic.visible = false
	DisplayServer.window_set_size(Vector2i(1920, 1080))
	var menu := MainMenu.new()
	root.add_child(menu)
	menu.select_tab("persistent")
	for _i in range(8):
		await process_frame
	var img_menu := root.get_viewport().get_texture().get_image()
	img_menu.save_png(out_dir.path_join("pu07_main_menu_persistent_1080p.png"))
	menu.queue_free()

	print("[PU-07 GPU CAPTURE] Saved 1080p, 760p@1.45x & MainMenu Persistent PNGs to ", out_dir)
	quit(0)
