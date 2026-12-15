extends Node3D
## Sprint 38 & Sprint 83 (ADR-042 / ADR-077): Soft radial billboard GPU particle VFX coordinator
## scaled natively to 1:1 28-108 m ship dimensions & mounted at exact hull bow/dorsal/stern offsets.

const ScaleRegistry = preload("res://scale_registry.gd")

var rcs_emitter: GPUParticles3D
var pdc_emitter: GPUParticles3D
var rail_emitter: GPUParticles3D
var spall_emitter: GPUParticles3D
var torp_emitter: GPUParticles3D
var breach_emitter: GPUParticles3D

var last_event := ""
var active_rcs := false
var active_torp := false
var active_breach := false

var _particle_shader: Shader


func _ready() -> void:
	_particle_shader = load("res://shaders/vfx_particle.gdshader")
	# 1:1 readable particle quad sizes (0.55..1.25 m) and ejection speeds for 28..108 m ships
	rcs_emitter = _make_emitter(48, 0.45, false, Color("9ce8f5"), 12.0, 0.55, 1.9)
	pdc_emitter = _make_emitter(64, 0.34, true, Color("ffb86b"), 28.0, 0.68, 3.4)
	rail_emitter = _make_emitter(56, 0.28, true, Color("c8f4ff"), 48.0, 1.15, 4.8)
	spall_emitter = _make_emitter(48, 0.60, true, Color("ff9440"), 26.0, 0.95, 4.0)
	torp_emitter = _make_emitter(44, 0.56, false, Color("ffaa5c"), 18.0, 0.85, 3.0)
	breach_emitter = _make_emitter(56, 0.78, false, Color("84d8ff"), 14.0, 0.80, 2.4)


func _make_emitter(count: int, lifetime_s: float, one_shot: bool, color: Color, speed: float,
		quad_size_m: float, intensity: float) -> GPUParticles3D:
	var gp := GPUParticles3D.new()
	gp.amount = count
	gp.lifetime = lifetime_s
	gp.one_shot = one_shot
	gp.explosiveness = 0.88 if one_shot else 0.12
	gp.emitting = false

	var pm := ParticleProcessMaterial.new()
	pm.direction = Vector3(0.0, 0.0, 1.0)
	pm.spread = 28.0 if one_shot else 18.0
	pm.initial_velocity_min = speed * 0.65
	pm.initial_velocity_max = speed * 1.35
	pm.gravity = Vector3.ZERO
	pm.damping_min = 0.25
	pm.damping_max = 0.65
	pm.scale_min = 0.55
	pm.scale_max = 1.45
	var grad := Gradient.new()
	grad.set_color(0, Color(1.0, 1.0, 1.0, 0.95))
	grad.add_point(0.35, Color(color.r, color.g, color.b, 0.75))
	grad.set_color(grad.get_point_count() - 1, Color(color.r * 0.6, color.g * 0.6, color.b * 0.6, 0.0))
	var grad_tex := GradientTexture1D.new()
	grad_tex.gradient = grad
	pm.color_ramp = grad_tex
	gp.process_material = pm

	var quad := QuadMesh.new()
	quad.size = Vector2(quad_size_m, quad_size_m)
	if _particle_shader != null:
		var smat := ShaderMaterial.new()
		smat.shader = _particle_shader
		smat.set_shader_parameter("tint", color)
		smat.set_shader_parameter("intensity", intensity)
		quad.material = smat
	else:
		var mat := StandardMaterial3D.new()
		mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
		mat.albedo_color = color
		mat.vertex_color_use_as_albedo = true
		mat.billboard_mode = BaseMaterial3D.BILLBOARD_PARTICLES
		quad.material = mat
	gp.draw_pass_1 = quad
	add_child(gp)
	return gp


func reset_vfx() -> void:
	last_event = ""
	active_rcs = false
	active_torp = false
	active_breach = false
	for gp in [rcs_emitter, pdc_emitter, rail_emitter, spall_emitter, torp_emitter, breach_emitter]:
		if gp != null:
			(gp as GPUParticles3D).emitting = false
			(gp as GPUParticles3D).restart()
			(gp as GPUParticles3D).emitting = false


func trigger_fx(reason: String) -> void:
	last_event = reason
	match reason:
		"railgun_fired":
			if rail_emitter != null:
				rail_emitter.restart()
				rail_emitter.emitting = true
		"target_subsystem_hit", "precision_hit", "salvo_impact", "armor_spall":
			if spall_emitter != null:
				spall_emitter.restart()
				spall_emitter.emitting = true
		"ship_detonation", "target_neutralized":
			if spall_emitter != null:
				spall_emitter.restart()
				spall_emitter.emitting = true
			if rail_emitter != null:
				rail_emitter.restart()
				rail_emitter.emitting = true
			if pdc_emitter != null:
				pdc_emitter.restart()
				pdc_emitter.emitting = true
		"pdc_strafe", "pd_intercept", "escort_pd_intercept", "npc_pd_intercept":
			if pdc_emitter != null:
				pdc_emitter.restart()
				pdc_emitter.emitting = true
		"torpedo_launched", "missile_launched", "rocket_fired":
			if torp_emitter != null:
				torp_emitter.emitting = true
			active_torp = true


func update_vfx(snapshot: Dictionary, pose: Dictionary) -> void:
	if not pose.is_empty():
		quaternion = pose.get("orientation", Quaternion.IDENTITY)
		if pose.has("ship_origin"):
			position = pose.get("ship_origin", Vector3.ZERO)

	var hid := str(snapshot.get("hull_id", "lab_courier"))
	var hspec := ScaleRegistry.hull_spec(hid)
	var h_len := float(hspec.length_m)
	var h_ht := float(hspec.height_m)
	if rail_emitter != null:
		rail_emitter.position = Vector3(0.0, -h_ht * 0.08, -h_len * 0.48)
	if pdc_emitter != null:
		pdc_emitter.position = Vector3(0.0, h_ht * 0.36, -h_len * 0.24)
	if torp_emitter != null:
		torp_emitter.position = Vector3(0.0, -h_ht * 0.22, -h_len * 0.12)
	if rcs_emitter != null:
		rcs_emitter.position = Vector3(0.0, 0.0, -h_len * 0.28)
	if spall_emitter != null:
		spall_emitter.position = Vector3(0.0, 0.0, -h_len * 0.15)
	if breach_emitter != null:
		breach_emitter.position = Vector3(0.0, 0.0, h_len * 0.12)

	var rcs: Array = snapshot.get("rcs_delivered_n", [0.0, 0.0, 0.0])
	var rcs_mag := 0.0
	if rcs.size() == 3:
		var fx := float(rcs[0])
		var fy := float(rcs[1])
		var fz := float(rcs[2])
		rcs_mag = absf(fx) + absf(fy) + absf(fz)
		if rcs_mag > 1.0 and rcs_emitter != null and rcs_emitter.process_material is ParticleProcessMaterial:
			# Exhaust direction opposite delivered force (Godot: -Z forward, +X stbd, +Y up)
			var exh := Vector3(fy, -fz, fx).normalized()
			if exh.length_squared() > 0.01:
				(rcs_emitter.process_material as ParticleProcessMaterial).direction = exh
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
