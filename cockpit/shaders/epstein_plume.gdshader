shader_type spatial;
render_mode unshaded, blend_add, cull_disabled, depth_draw_never;
// Sprint 38 (ADR-042): Volumetric multi-shell Epstein magnetic-pinch fusion drive plume with Fresnel softness & Mach shock diamonds.

uniform float throttle : hint_range(0.0, 1.0) = 0.0;
uniform float overdrive : hint_range(0.0, 1.0) = 0.0;
uniform float time_sec = 0.0;
uniform float shell_layer : hint_range(0.0, 1.0) = 0.0;
uniform vec3 core_tint = vec3(0.88, 0.96, 1.0);
uniform vec3 mid_tint = vec3(0.18, 0.66, 1.0);
uniform vec3 tail_tint = vec3(1.0, 0.52, 0.16);
uniform vec3 overdrive_tint = vec3(0.52, 0.42, 1.0);
uniform float mach_diamond_gain : hint_range(0.0, 2.5) = 1.0;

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
	float mach = 0.5 + 0.5 * sin(axial * mix(26.0, 38.0, shell_layer) - time_sec * speed);
	float diamonds = pow(mach, mix(2.0, 3.0, shell_layer));
	float turb = _noise(vec2(UV.x * 9.0, axial * 14.0 - time_sec * 24.0));
	float diamond_pulse = mix(1.0, mix(0.42, 1.55, diamonds), clamp(mach_diamond_gain, 0.0, 2.5));
	float pulse = diamond_pulse * mix(0.84, 1.18, turb);

	// Smooth nozzle-throat fade-in and axial plume tail attenuation
	float fade_in = smoothstep(0.0, 0.06, axial);
	float fade_out = pow(1.0 - axial, mix(1.35, 0.82, shell_layer));
	float shape = fade_in * fade_out * edge_soft;

	// Fusion throat white-blue -> sapphire magnetic pinch -> ionized amber-cyan tail (or Cherenkov violet on overdrive)
	vec3 core_col = mix(core_tint, mid_tint, smoothstep(0.06, 0.42, axial));
	vec3 tail_col = mix(core_col, tail_tint, smoothstep(0.48, 0.92, axial));
	vec3 ov_col = mix(vec3(0.95, 0.92, 1.0), overdrive_tint, smoothstep(0.08, 0.55, axial));
	ov_col = mix(ov_col, vec3(0.20, 0.88, 1.0), smoothstep(0.50, 0.95, axial));
	vec3 col = mix(tail_col, ov_col, overdrive);
	// Inner shell is hotter and tighter
	col = mix(col, vec3(0.92, 0.98, 1.0), shell_layer * (1.0 - axial * 0.58));

	float boost = mix(1.35, 2.85, overdrive) * mix(1.0, 1.55, shell_layer) * clamp(throttle + 0.10, 0.0, 1.15);
	ALBEDO = col * pulse * boost * shape;
	ALPHA = clamp(shape * (0.28 + 0.62 * throttle), 0.0, 1.0);
}
