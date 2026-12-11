shader_type spatial;
render_mode unshaded, blend_add, cull_disabled, depth_draw_never;
// Sprint 38 (ADR-042): Volumetric multi-shell Epstein magnetic-pinch fusion drive plume with Fresnel softness & Mach shock diamonds.

uniform float throttle : hint_range(0.0, 1.0) = 0.0;
uniform float overdrive : hint_range(0.0, 1.0) = 0.0;
uniform float time_sec = 0.0;
uniform float shell_layer : hint_range(0.0, 1.0) = 0.0;

float _hash(vec2 p) {
	return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453);
}

float _noise(vec2 p) {
	vec2 i = floor(p);
	vec2 f = fract(p);
	f = f * f * (3.0 - 2.0 * f);
	return mix(
		mix(_hash(i), _hash(i + vec2(1.0, 0.0)), f.x),
		mix(_hash(i + vec2(0.0, 1.0)), _hash(i + vec2(1.0, 1.0)), f.x),
		f.y
	);
}

void fragment() {
	float axial = clamp(UV.y, 0.0, 1.0);
	// Soft Fresnel fade so exhaust has zero hard polygon cone edges
	float ndv = abs(dot(normalize(NORMAL), normalize(VIEW)));
	float edge_soft = pow(ndv, mix(1.45, 0.85, shell_layer));

	// Standing supersonic Mach shock diamonds + streaming fusion turbulence
	float speed = mix(36.0, 58.0, overdrive);
	float mach = 0.5 + 0.5 * sin(axial * mix(22.0, 34.0, shell_layer) - time_sec * speed);
	float diamonds = pow(mach, mix(1.4, 2.4, shell_layer));
	float turb = _noise(vec2(UV.x * 9.0, axial * 14.0 - time_sec * 24.0));
	float pulse = mix(0.62, 1.48, diamonds) * mix(0.84, 1.18, turb);

	// Smooth nozzle-throat fade-in and axial plume tail attenuation
	float fade_in = smoothstep(0.0, 0.07, axial);
	float fade_out = pow(1.0 - axial, mix(1.15, 0.68, shell_layer));
	float shape = fade_in * fade_out * edge_soft;

	// Fusion throat white-blue -> cyan magnetic pinch -> ionized amber-gold tail (or Cherenkov violet on overdrive)
	vec3 core_col = mix(vec3(0.95, 0.99, 1.0), vec3(0.32, 0.78, 1.0), smoothstep(0.04, 0.42, axial));
	vec3 tail_col = mix(core_col, vec3(1.0, 0.64, 0.28), smoothstep(0.45, 0.92, axial));
	vec3 ov_col = mix(vec3(1.0, 0.96, 1.0), vec3(0.58, 0.56, 1.0), smoothstep(0.08, 0.55, axial));
	ov_col = mix(ov_col, vec3(0.30, 0.92, 1.0), smoothstep(0.50, 0.95, axial));
	vec3 col = mix(tail_col, ov_col, overdrive);
	// Inner shell is hotter and whiter
	col = mix(col, vec3(0.92, 0.98, 1.0), shell_layer * (1.0 - axial * 0.65));

	float boost = mix(2.2, 4.6, overdrive) * mix(1.0, 1.65, shell_layer) * clamp(throttle + 0.12, 0.0, 1.15);
	ALBEDO = col * pulse * boost * shape;
	ALPHA = clamp(shape * (0.35 + 0.65 * throttle), 0.0, 1.0);
}
