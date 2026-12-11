shader_type spatial;
render_mode blend_mix, cull_back, depth_draw_never;
// Sprint 39 (ADR-043): Subtle curved anti-glare MFD & canopy perimeter glass with Fresnel reflection & alert glint.

uniform vec3 base_tint = vec3(0.42, 0.78, 0.92);
uniform vec3 alert_tint = vec3(0.0, 0.0, 0.0);
uniform float alert_strength : hint_range(0.0, 1.0) = 0.0;
uniform float center_alpha : hint_range(0.0, 0.25) = 0.032;
uniform float edge_alpha : hint_range(0.0, 0.45) = 0.16;
uniform float fresnel_power = 3.2;

float _hash21(vec2 p) {
	p = fract(p * vec2(123.34, 456.21));
	p += dot(p, p + 45.32);
	return fract(p.x * p.y);
}

void fragment() {
	vec2 uv_c = UV * 2.0 - 1.0;
	float bevel_edge = smoothstep(0.55, 1.0, max(abs(uv_c.x), abs(uv_c.y)));
	float ndv = clamp(abs(dot(normalize(NORMAL), normalize(VIEW))), 0.0, 1.0);
	float fres = pow(1.0 - ndv, fresnel_power);

	// Subtle diagonal optical anti-glare sweep & whisper-fine micro-dust near edges only
	float sweep = exp(-pow((uv_c.x * 0.72 + uv_c.y * 0.48 - 0.18) * 3.4, 2.0)) * 0.28;
	float micro = _hash21(floor(UV * 180.0)) * 0.05 * bevel_edge;

	vec3 reflect_col = mix(base_tint, alert_tint, clamp(alert_strength * 0.72, 0.0, 0.85));
	float highlight = fres * 0.65 + bevel_edge * 0.35 + sweep * 0.22 + micro;

	ALBEDO = reflect_col * (0.45 + 0.55 * highlight);
	ROUGHNESS = 0.08;
	METALLIC = 0.15;
	EMISSION = reflect_col * (sweep * 0.18 + alert_strength * bevel_edge * 0.32 + fres * 0.14);
	ALPHA = clamp(center_alpha + highlight * edge_alpha, 0.0, 0.34);
}
