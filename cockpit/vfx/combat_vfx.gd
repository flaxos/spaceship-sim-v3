extends Node3D
## Sprint 29 GPU Particle VFX coordinator (RCS plumes, PDC bursts, railgun muzzle, torpedo trail, breach venting).

var rcs_emitter: GPUParticles3D
var pdc_emitter: GPUParticles3D
var rail_emitter: GPUParticles3D
var torp_emitter: GPUParticles3D
var breach_emitter: GPUParticles3D

var last_event := ""
var active_rcs := false
var active_torp := false
var active_breach := false


func _ready() -> void:
	rcs_emitter = _make_emitter(32, 0.45, false, Color("8de4dd"), 3.2, 0.05)
	pdc_emitter = _make_emitter(40, 0.35, true, Color("ffb275"), 8.5, 0.06)
	rail_emitter = _make_emitter(36, 0.28, true, Color("d8f8ff"), 14.0, 0.08)
	torp_emitter = _make_emitter(32, 0.55, false, Color("ff9e58"), 5.5, 0.07)
	breach_emitter = _make_emitter(40, 0.65, false, Color("ff5c2b"), 4.2, 0.07)


func _make_emitter(count: int, lifetime_s: float, one_shot: bool, color: Color, speed: float, radius_m: float) -> GPUParticles3D:
	var gp := GPUParticles3D.new()
	gp.amount = count
	gp.lifetime = lifetime_s
	gp.one_shot = one_shot
	gp.explosiveness = 0.85 if one_shot else 0.1
	gp.emitting = false

	var pm := ParticleProcessMaterial.new()
	pm.direction = Vector3(0.0, 0.0, 1.0)
	pm.spread = 35.0 if one_shot else 20.0
	pm.initial_velocity_min = speed * 0.65
	pm.initial_velocity_max = speed * 1.25
	pm.gravity = Vector3.ZERO
	pm.color = color
	gp.process_material = pm

	var sph := SphereMesh.new()
	sph.radius = radius_m
	sph.height = radius_m * 2.0
	sph.radial_segments = 6
	sph.rings = 3
	var mat := StandardMaterial3D.new()
	mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	mat.albedo_color = color
	mat.vertex_color_use_as_albedo = true
	sph.material = mat
	gp.draw_pass_1 = sph
	add_child(gp)
	return gp


func trigger_fx(reason: String) -> void:
	last_event = reason
	match reason:
		"railgun_fired":
			if rail_emitter != null:
				rail_emitter.restart()
				rail_emitter.emitting = true
		"pdc_strafe", "pd_intercept", "escort_pd_intercept", "npc_pd_intercept":
			if pdc_emitter != null:
				pdc_emitter.restart()
				pdc_emitter.emitting = true
		"torpedo_launched":
			if torp_emitter != null:
				torp_emitter.emitting = true
			active_torp = true


func update_vfx(snapshot: Dictionary, pose: Dictionary) -> void:
	if not pose.is_empty():
		quaternion = pose.get("orientation", Quaternion.IDENTITY)

	var rcs: Array = snapshot.get("rcs_delivered_n", [0.0, 0.0, 0.0])
	var rcs_mag := 0.0
	if rcs.size() == 3:
		rcs_mag = absf(float(rcs[0])) + absf(float(rcs[1])) + absf(float(rcs[2]))
	active_rcs = rcs_mag > 1.0
	if rcs_emitter != null:
		rcs_emitter.emitting = active_rcs

	var salvos: Array = snapshot.get("salvos", [])
	active_torp = not salvos.is_empty()
	if torp_emitter != null:
		torp_emitter.emitting = active_torp

	var comps: Dictionary = snapshot.get("compartments", {}) if snapshot.get("compartments") is Dictionary else {}
	var breaches := int(comps.get("breach_count", 0))
	var fires := int(comps.get("fire_count", 0))
	active_breach = (breaches > 0 or fires > 0)
	if breach_emitter != null:
		breach_emitter.emitting = active_breach
