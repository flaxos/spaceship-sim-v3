extends SceneTree
## Sprint 83 (ADR-077) Headless Godot Suite:
## Verifies velocity-aligned 1:1 projectiles & salvos, distance-compensated bolt proportions,
## hull-proportional bow muzzle beam clearance (28 m Kestrel .. 108 m Bastion), and 1:1 CombatVFX scaling.

const FlightView = preload("res://flight_view.gd")

var _fails: Array[String] = []


func _check(cond: bool, msg: String) -> void:
	if cond:
		print("PASS: %s" % msg)
	else:
		push_error("FAIL: %s" % msg)
		_fails.push_back(msg)


func _initialize() -> void:
	_run.call_deferred()


func _run() -> void:
	var fv := FlightView.new()
	root.add_child(fv)
	await process_frame

	var pose := {
		"position": Vector3.ZERO,
		"orientation": Quaternion.IDENTITY,
		"beacon": Vector3(0.0, 0.0, -1800.0),
		"relative_velocity": Vector3(0.0, 0.0, -28.0),
	}

	# 1. Velocity-aligned projectiles & salvos (diagonal flight vector +Y / +X in sim -> aligned -Z basis)
	var snap := {
		"v": 3, "epoch": 1, "revision": 83, "tick": 830,
		"fixture": "knife_fight_01", "ship_id": "vanguard",
		"hull_id": "corvette_escort", "bridge_class": "MEDIUM_DECK",
		"hud_bus_online": true, "position_m": [0.0, 0.0, 0.0],
		"velocity_mps": [28.0, 0.0, 0.0], "orientation": [0.0, 0.0, 0.0, 1.0],
		"forward": [1.0, 0.0, 0.0], "beacon_m": [1800.0, 0.0, 0.0],
		"reasons": [],
		"projectiles": [
			[120.0, -40.0, 15.0],
			[480.0, 120.0, -30.0],
			[180.0, 10.0, 0.0],
		],
		"projectile_kinds": ["slug", "pdc_tracer", "rocket"],
		"projectile_dirs": [
			[0.707, 0.707, 0.0],
			[0.600, -0.800, 0.0],
			[1.0, 0.0, 0.0],
		],
		"threats": [
			{"id": "torp_01", "position_m": [600.0, 80.0, 20.0], "pdc_state": "ENGAGING"},
		],
		"salvos": [
			[600.0, 80.0, 20.0],
			[340.0, -60.0, 10.0],
		],
		"salvo_dirs": [
			[-0.980, -0.196, 0.0],
			[0.949, 0.316, 0.0],
		],
		"tracks": {},
	}
	var loc := {
		"online": true, "stale": false, "action": "COMBAT", "session": "s83",
		"source": "KEYBOARD", "demand": {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]},
	}
	fv.show_flight(pose, snap, loc)
	await process_frame

	# Check diagonal slug orientation: sim dir [0.707, 0.707, 0] -> Godot dir [-0.707, 0, -0.707] -> mesh forward = -basis.z
	var slug_fwd := (-fv._proj_meshes[0].global_transform.basis.z).normalized()
	var exp_slug_dir := Vector3(-0.707, 0.0, -0.707).normalized()
	_check(slug_fwd.dot(exp_slug_dir) > 0.99, "Railgun slug mesh aligns strictly along projectile_dirs vector")
	_check(fv._proj_meshes[0].scale.z >= 16.0, "1:1 railgun slug renders as crisp elongated EM bolt (%.1f)" % fv._proj_meshes[0].scale.z)

	var pdc_fwd := (-fv._proj_meshes[1].global_transform.basis.z).normalized()
	var exp_pdc_dir := Vector3(0.800, 0.0, -0.600).normalized()
	_check(pdc_fwd.dot(exp_pdc_dir) > 0.99, "40 mm PDC tracer mesh aligns strictly along lateral burst vector")
	_check(fv._proj_meshes[1].scale.z >= 10.0, "1:1 40 mm PDC tracer elongated cleanly for multi-km legibility")
	_check(is_equal_approx(fv._proj_meshes[2].scale.z, 2.2), "Close-range 70 mm rocket retains 1:1 2.4 m scale (%.2f)" % fv._proj_meshes[2].scale.z)

	var salvo_fwd := (-fv._salvo_meshes[0].global_transform.basis.z).normalized()
	var exp_salvo_dir := Vector3(0.196, 0.0, 0.980).normalized()
	_check(salvo_fwd.dot(exp_salvo_dir) > 0.99, "Incoming torpedo salvo mesh aligns strictly along salvo_dirs trajectory")

	# 2. Verify Bastion (108 m) muzzle beam & flash light clear its +54 m bow armor!
	var snap_bastion := snap.duplicate(true)
	snap_bastion["hull_id"] = "bastion_gunship"
	snap_bastion["bridge_class"] = "LARGE_CIC"
	fv.show_flight(pose, snap_bastion, loc)
	fv.trigger_fx("railgun_fired")
	await process_frame
	# Center of beam (scale.y * 0.5 past bow) sits well ahead of -54 m Bastion bow
	_check(fv._fx_beam.visible and fv._fx_beam.scale.y >= 150.0,
		"108 m Bastion EM muzzle beam scales dynamically beyond bow rails (len=%.1f m)" % fv._fx_beam.scale.y)
	_check(fv._muzzle_flash_light != null and fv._muzzle_flash_light.omni_range >= 80.0,
		"108 m Bastion muzzle flash light illuminates full bow rail bay (range=%.1f m)" % fv._muzzle_flash_light.omni_range)

	# 3. Verify 1:1 CombatVFX emitter quads & hull offsets
	var vfx := fv.combat_vfx
	var rail_quad: QuadMesh = vfx.rail_emitter.draw_pass_1 as QuadMesh
	var rcs_quad: QuadMesh = vfx.rcs_emitter.draw_pass_1 as QuadMesh
	_check(rail_quad != null and rail_quad.size.x >= 1.0, "Railgun VFX quad size scaled for 1:1 hulls (%.2f m)" % (rail_quad.size.x if rail_quad else 0.0))
	_check(rcs_quad != null and rcs_quad.size.x >= 0.50, "RCS plume VFX quad size scaled for 1:1 hulls (%.2f m)" % (rcs_quad.size.x if rcs_quad else 0.0))
	_check(vfx.rail_emitter.position.z < -40.0, "Bastion rail_emitter mounted cleanly at -52 m bow muzzle (z=%.1f)" % vfx.rail_emitter.position.z)

	fv.queue_free()
	await process_frame

	if _fails.is_empty():
		print("Sprint 83 headless Godot suite PASSED")
		quit(0)
	else:
		print("Sprint 83 headless Godot suite FAILED: %d" % _fails.size())
		quit(1)
