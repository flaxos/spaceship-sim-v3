shader_type canvas_item;
// Sprint 40 (ADR-044): Expanse Tactile Glass 45-degree chamfered frosted-glass backdrop panel shader.

uniform sampler2D screen_tex : hint_screen_texture, filter_linear_mipmap;
uniform vec4 bg_tint : source_color = vec4(0.032, 0.062, 0.122, 0.82);
uniform vec4 border_color : source_color = vec4(0.37, 0.83, 0.91, 0.92);
uniform float chamfer_uv : hint_range(0.0, 0.12) = 0.028;
uniform float border_uv : hint_range(0.001, 0.02) = 0.0045;
uniform float blur_lod : hint_range(0.0, 4.0) = 2.2;
uniform float scanline_strength : hint_range(0.0, 0.12) = 0.032;

void fragment() {
	vec2 uv = UV;
	// 45-degree chamfered octagon SDF in normalized UV space (top-left & bottom-right aerospace cut)
	float c_tl = uv.x + uv.y;
	float c_br = (1.0 - uv.x) + (1.0 - uv.y);
	float c_tr = (1.0 - uv.x) + uv.y;
	float c_bl = uv.x + (1.0 - uv.y);
	float cut_main = chamfer_uv;
	float cut_sub = chamfer_uv * 0.45;
	if (c_tl < cut_main || c_br < cut_main || c_tr < cut_sub || c_bl < cut_sub) {
		discard;
	}

	// Frosted-glass multi-tap screen blur
	vec2 px = SCREEN_PIXEL_SIZE * 2.2;
	vec3 blur = textureLod(screen_tex, SCREEN_UV, blur_lod).rgb * 0.40;
	blur += textureLod(screen_tex, SCREEN_UV + vec2(px.x, 0.0), blur_lod).rgb * 0.15;
	blur += textureLod(screen_tex, SCREEN_UV - vec2(px.x, 0.0), blur_lod).rgb * 0.15;
	blur += textureLod(screen_tex, SCREEN_UV + vec2(0.0, px.y), blur_lod).rgb * 0.15;
	blur += textureLod(screen_tex, SCREEN_UV - vec2(0.0, px.y), blur_lod).rgb * 0.15;

	// Subtle OLED micro-scanline + top-edge brushed glass sheen
	float scan = sin(FRAGCOORD.y * 1.57) * 0.5 + 0.5;
	float top_sheen = exp(-uv.y * 7.0) * 0.09;
	vec3 glass = mix(blur, bg_tint.rgb, bg_tint.a);
	glass += border_color.rgb * top_sheen;
	glass *= (1.0 - scan * scanline_strength);

	// Crisp perimeter & chamfer bevel edge highlight
	float edge_dist = min(min(uv.x, 1.0 - uv.x), min(uv.y, 1.0 - uv.y));
	float cham_dist = min(min(c_tl - cut_main, c_br - cut_main), min(c_tr - cut_sub, c_bl - cut_sub)) * 0.707;
	float d = min(edge_dist, cham_dist);
	float is_border = 1.0 - smoothstep(border_uv * 0.65, border_uv * 1.35, d);
	vec3 final_col = mix(glass, border_color.rgb, is_border * border_color.a);

	COLOR = vec4(final_col, clamp(bg_tint.a + is_border * 0.22, 0.0, 0.98));
}
