shader_type spatial;
render_mode unshaded, blend_add, cull_disabled;

uniform float throttle : hint_range(0.0, 1.0) = 0.0;
uniform float overdrive : hint_range(0.0, 1.0) = 0.0;
uniform float time_sec = 0.0;

void fragment() {
	float axial = clamp(UV.y, 0.0, 1.0);
	float mach = 0.5 + 0.5 * sin(axial * 28.0 - time_sec * 34.0);
	float pulse = mix(0.65, 1.35, mach);
	float fade = pow(1.0 - axial, 0.72) * smoothstep(0.0, 0.08, axial);

	vec3 base_core = mix(vec3(0.45, 0.80, 1.0), vec3(1.0, 0.72, 0.36), clamp(axial * 1.1, 0.0, 1.0));
	vec3 ov_core = mix(vec3(0.86, 0.72, 1.0), vec3(0.50, 0.92, 1.0), clamp(axial * 0.9, 0.0, 1.0));
	vec3 col = mix(base_core, ov_core, overdrive);

	float boost = mix(1.8, 3.4, overdrive) * clamp(throttle + 0.15, 0.0, 1.15);
	ALBEDO = col * pulse * boost * fade;
	ALPHA = clamp(fade * (0.45 + 0.55 * throttle), 0.0, 1.0);
}
