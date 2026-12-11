shader_type spatial;
render_mode blend_mix, cull_disabled, depth_draw_never;
// Sprint 38 (ADR-042): Translucent Belt planetary dust ring with concentric ice/silicate bands & analytic planetoid shadow.

uniform vec3 sun_dir = vec3(0.58, 0.46, 0.67);
uniform float planet_radius_norm = 0.385;
uniform vec3 inner_tint = vec3(0.56, 0.74, 0.80);
uniform vec3 outer_tint = vec3(0.46, 0.48, 0.54);

varying vec3 v_local_pos;
varying vec3 v_world_rel;
varying float v_planet_r_world;

void vertex() {
	v_local_pos = VERTEX;
	vec3 world_pos = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
	v_world_rel = world_pos - MODEL_MATRIX[3].xyz;
	v_planet_r_world = length(MODEL_MATRIX[0].xyz) * planet_radius_norm;
}

void fragment() {
	float r = length(v_local_pos.xz);
	float band = 0.5 + 0.30 * sin(r * 68.0) + 0.20 * cos(r * 155.0);
	float gap = smoothstep(0.08, 0.24, abs(fract(r * 7.5) - 0.5));
	float edge = smoothstep(0.72, 0.77, r) * (1.0 - smoothstep(0.95, 1.02, r));
	// Analytic cylindrical shadow cast by parent planetoid onto its tilted orbital ring
	vec3 sdir = normalize(sun_dir);
	float proj = dot(v_world_rel, sdir);
	float perp = length(v_world_rel - sdir * proj);
	float pr = max(0.01, v_planet_r_world);
	float shadow = (proj < 0.0) ? smoothstep(pr * 0.92, pr * 1.08, perp) : 1.0;

	vec3 col = mix(inner_tint, outer_tint, clamp((r - 0.72) / 0.30, 0.0, 1.0)) * mix(0.72, 1.18, band);
	col *= (0.14 + 0.86 * shadow);
	ALBEDO = col;
	ROUGHNESS = 0.86;
	EMISSION = inner_tint * 0.10 * shadow * edge;
	ALPHA = clamp((0.24 + 0.36 * band * gap) * edge, 0.0, 0.62);
}
