extends SceneTree
## LS-03 · Native Godot Sol Natural-Moon Catalogue, Planet-System View, Motion & Filter Verification (ADR-106).

const OrbitalTransferPanel = preload("res://orbital_transfer_panel.gd")

var _passed := 0
var _failed := 0


func _check(cond: bool, msg: String) -> void:
	if cond:
		_passed += 1
		print("[PASS] ", msg)
	else:
		_failed += 1
		push_error("[FAIL] " + msg)
		print("[FAIL] ", msg)


func _init() -> void:
	call_deferred("_run")


func _run() -> void:
	var op := OrbitalTransferPanel.new()
	op.size = Vector2(1280, 760)
	root.add_child(op)
	await process_frame

	var saturn_gm := 3.7931187e16
	var enc_a := 237_948_000.0
	var tit_a := 1_221_870_000.0
	var bodies := {
		"sol": {"body_id": "sol", "name": "Sol", "kind": "STAR", "parent_id": null, "gm_m3_s2": 1.3271244004193938e20, "radius_m": 695700000.0},
		"saturn": {
			"body_id": "saturn", "name": "Saturn", "kind": "PLANET", "parent_id": "sol",
			"gm_m3_s2": saturn_gm, "radius_m": 58232000.0,
			"elements": {"a_m": 1.4267254e12, "e": 0.05415, "i_rad": 0.04336, "raan_rad": 1.9847, "argp_rad": 5.9117, "m0_rad": 5.533, "epoch_ns": "0"},
		},
		"enceladus": {
			"body_id": "enceladus", "name": "Enceladus", "kind": "MOON", "parent_id": "saturn",
			"gm_m3_s2": 7.211e9, "radius_m": 252100.0,
			"designation": "Saturn II", "moon_class": "MAJOR", "provenance": "JPL SAT441 / Jacobson et al.", "uncertainty": "WELL_DETERMINED",
			"elements": {"a_m": enc_a, "e": 0.0047, "i_rad": 0.00033, "raan_rad": 2.9583, "argp_rad": 0.0, "m0_rad": 3.4906585, "epoch_ns": "0"},
		},
		"titan": {
			"body_id": "titan", "name": "Titan", "kind": "MOON", "parent_id": "saturn",
			"gm_m3_s2": 8.978138e12, "radius_m": 2574730.0,
			"designation": "Saturn VI", "moon_class": "MAJOR", "provenance": "JPL SAT441 / NASA Fact Sheet", "uncertainty": "WELL_DETERMINED",
			"elements": {"a_m": tit_a, "e": 0.0288, "i_rad": 0.00608, "raan_rad": 0.4897, "argp_rad": 3.1508, "m0_rad": 2.8501, "epoch_ns": "0"},
		},
		"rhea": {
			"body_id": "rhea", "name": "Rhea", "kind": "MOON", "parent_id": "saturn",
			"gm_m3_s2": 1.5394e11, "radius_m": 763800.0,
			"designation": "Saturn V", "moon_class": "MAJOR", "provenance": "JPL SAT441 / NASA Fact Sheet", "uncertainty": "WELL_DETERMINED",
			"elements": {"a_m": 527108000.0, "e": 0.00126, "i_rad": 0.00602, "raan_rad": 6.126, "argp_rad": 4.206, "m0_rad": 0.942, "epoch_ns": "0"},
		},
		"pan": {
			"body_id": "pan", "name": "Pan", "kind": "MOON", "parent_id": "saturn",
			"gm_m3_s2": 3.3e5, "radius_m": 14100.0,
			"designation": "Saturn XVIII", "moon_class": "INNER_REGULAR", "provenance": "JPL SAT441 / Jacobson 2022", "uncertainty": "GM_DENSITY_EST",
			"elements": {"a_m": 133584000.0, "e": 0.00001, "i_rad": 0.0, "raan_rad": 0.2, "argp_rad": 0.1, "m0_rad": 1.2, "epoch_ns": "0"},
		},
		"phoebe": {
			"body_id": "phoebe", "name": "Phoebe", "kind": "MOON", "parent_id": "saturn",
			"gm_m3_s2": 5.532e8, "radius_m": 106500.0,
			"designation": "Saturn IX", "moon_class": "IRREGULAR_RETROGRADE", "provenance": "JPL SAT441 / Jacobson 2022", "uncertainty": "WELL_DETERMINED",
			"elements": {"a_m": 12947780000.0, "e": 0.1635, "i_rad": 3.0201, "raan_rad": 1.4, "argp_rad": 2.1, "m0_rad": 0.6, "epoch_ns": "0"},
		},
		"s_2004_s_24": {
			"body_id": "s_2004_s_24", "name": "S/2004 S 24", "kind": "MOON", "parent_id": "saturn",
			"gm_m3_s2": 1130.0, "radius_m": 1500.0,
			"designation": "S/2004 S 24", "moon_class": "PROVISIONAL", "provenance": "JPL SAT441 / Sheppard, Ashton & IAU MPC 2024", "uncertainty": "PROVISIONAL_ORBIT_EST",
			"elements": {"a_m": 23338900000.0, "e": 0.071, "i_rad": 0.6527, "raan_rad": 2.4, "argp_rad": 0.9, "m0_rad": 4.1, "epoch_ns": "0"},
		},
	}
	var stations := {
		"enceladus_plume_harvest": {
			"station_id": "enceladus_plume_harvest", "name": "Enceladus Ice Harvester", "parent_body_id": "enceladus", "public_visible": true,
			"elements": {"a_m": 420000.0, "e": 0.0, "m0_rad": 1.25}, "ports": [{"berth_id": "plume_dock"}],
		},
		"titan_industrial_hub": {
			"station_id": "titan_industrial_hub", "name": "Titan Industrial Ring", "parent_body_id": "titan", "public_visible": true,
			"elements": {"a_m": 3500000.0, "e": 0.0, "m0_rad": 0.84}, "ports": [{"berth_id": "methane_dock"}],
		},
		"rhea_research_ring": {
			"station_id": "rhea_research_ring", "name": "Rhea Long-Haul Ring", "parent_body_id": "rhea", "public_visible": true,
			"elements": {"a_m": 1150000.0, "e": 0.0, "m0_rad": 3.31}, "ports": [{"berth_id": "ring_alpha"}],
		},
	}
	var snap := {
		"connected": true, "ship_id": "hesper_01", "ship_visible": true,
		"frame_id": "BCI:enceladus", "fidelity": "DOCKED", "sim_time_s": 0.0,
		"position_m": [420000.0, 0.0, 0.0], "velocity_mps": [0.0, 131.0, 0.0],
		"main_fuel_kg": 3000.0, "main_fuel_cap_kg": 3200.0, "rcs_fuel_kg": 150.0, "temp_k": 310.0,
		"docked_station_id": "enceladus_plume_harvest", "docked_berth_id": "plume_dock",
		"catalogue": {"loaded": true, "version": "pu-sol-system-v1", "hash": "ls03testhash", "bodies": bodies, "stations": stations},
	}
	op.set_orbital_snapshot(snap)
	op.set_map_view_mode("SYSTEM")
	op.set_system_planet("saturn")
	op.set_moon_filter("MAJOR")
	await process_frame
	await process_frame

	_check(op.get_map_view_mode() == "SYSTEM", "OrbitalTransferPanel switches cleanly to SYSTEM planet-moon map mode")
	_check(op.drawn_moons().size() == 3, "MAJOR moon filter renders 3 major Saturn moons (Enceladus, Titan, Rhea), got %d" % op.drawn_moons().size())

	op.set_moon_filter("NAMED")
	await process_frame
	await process_frame
	_check(op.drawn_moons().size() == 5, "NAMED moon filter reveals Pan & Phoebe while excluding provisional S/2004 S 24, got %d" % op.drawn_moons().size())

	op.set_moon_filter("ALL")
	await process_frame
	await process_frame
	_check(op.drawn_moons().size() == 6, "ALL (+PROV) moon filter includes provisional S/2004 S 24, got %d" % op.drawn_moons().size())

	# Inspect provisional moon provenance & honest uncertainty
	var insp := op.inspect_moon("s_2004_s_24")
	_check("S/2004 S 24" in insp and "PROVISIONAL" in insp and "JPL SAT441" in insp and "PROVISIONAL ORBIT EST" in insp,
		"Moon inspector discloses designation, class, versioned provenance, and uncertainty: " + insp)

	# Verify moving moons advance cleanly along Kepler orbit across 24 hours (86,400 s)
	var enc_t0: Vector2 = op.body_parent_pos_2d("enceladus")
	var tit_t0: Vector2 = op.body_parent_pos_2d("titan")
	snap["sim_time_s"] = 86400.0
	op.set_orbital_snapshot(snap)
	await process_frame
	var enc_t1: Vector2 = op.body_parent_pos_2d("enceladus")
	var tit_t1: Vector2 = op.body_parent_pos_2d("titan")
	_check(enc_t0.distance_to(enc_t1) > 100_000_000.0, "Enceladus visibly orbits Saturn across 24h (%.0f km)" % (enc_t0.distance_to(enc_t1) / 1000.0))
	_check(tit_t0.distance_to(tit_t1) > 400_000_000.0, "Titan visibly orbits Saturn across 24h (%.0f km)" % (tit_t0.distance_to(tit_t1) / 1000.0))
	_check(absf(enc_t1.length() - enc_a) < enc_a * 0.01, "Enceladus orbital radius stays on physical ellipse (r=%.0f km)" % (enc_t1.length() / 1000.0))

	# Verify 1280x760 @ 1.45x HIGH_CONTRAST fit with zero overflow
	op.set_palette_mode("HIGH_CONTRAST")
	op.apply_scale(1.45)
	await process_frame
	_check(op.size.x <= 1282.0 and op.size.y <= 762.0,
		"OrbitalTransferPanel with SYSTEM view & moon filter fits cleanly in 1280x760 @ 1.45x HIGH_CONTRAST (%.0fx%.0f)" % [op.size.x, op.size.y])

	op.queue_free()
	await process_frame
	print("LS-03 Godot UI checks: %d passed, %d failed" % [_passed, _failed])
	quit(1 if _failed > 0 else 0)
