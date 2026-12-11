shader_type spatial;
render_mode unshaded, blend_add, cull_disabled, depth_draw_never;
// Sprint 38 (ADR-042): Soft radial billboard glow shader for RCS puffs, PDC bursts, railgun arcs & spall sparks.

uniform vec4 tint : source_color = vec4(0.65, 0.92, 1.0, 1.0);
uniform float intensity = 2.6;

void vertex() {
	// Camera-facing spherical billboard while preserving per-particle scale
	vec3 scale_v = vec3(length(MODEL_MATRIX[0].xyz), length(MODEL_MATRIX[1].xyz), length(MODEL_MATRIX[2].xyz));
	MODELVIEW_MATRIX = VIEW_MATRIX * mat4(
		INV_VIEW_MATRIX[0] * scale_v.x,
		INV_VIEW_MATRIX[1] * scale_v.y,
		INV_VIEW_MATRIX[2] * scale_v.z,
		MODEL_MATRIX[3]
	);
}

void fragment() {
	vec2 p = UV * 2.0 - 1.0;
	float r2 = dot(p, p);
	if (r2 > 1.0) {
		discard;
	}
	float glow = exp(-r2 * 4.2) * (1.0 - r2);
	vec3 col = COLOR.rgb * tint.rgb * intensity;
	ALBEDO = col * glow;
	ALPHA = clamp(glow * COLOR.a * tint.a, 0.0, 1.0);
}
