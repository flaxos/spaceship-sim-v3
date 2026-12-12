shader_type canvas_item;

// Sprint 50 (ADR-054): Panoramic Synthetic External Camera Wall OLED / Degradation / Wireframe Backdrop Shader.
// Runs in screen-space with zero extra scene-copy passes so LARGE_CIC panoramic wall costs ~0.1 ms on RTX 3060.

uniform float time_sec = 0.0;
uniform float degradation = 0.0;      // 0.0 = NOMINAL, 0.55 = DEGRADED, 1.0 = OFFLINE/DESTROYED
uniform float synthetic_mode = 0.0;   // 0.0 = optical pass-through OLED, 1.0 = opaque dark thermal/radar wireframe canvas
uniform float alert_red = 0.0;

float hash21(vec2 p) {
	p = fract(p * vec2(123.34, 456.21));
	p += dot(p, p + 45.32);
	return fract(p.x * p.y);
}

void fragment() {
	vec2 uv = UV;
	vec2 centered = uv * 2.0 - 1.0;
	float edge_dist = max(abs(centered.x), abs(centered.y));
	float corner_vig = smoothstep(0.68, 1.04, length(centered * vec2(0.86, 1.0)));

	// Subtle OLED horizontal scanlines + 5-panel curved panoramic stitched seams
	float scan = 0.5 + 0.5 * sin(uv.y * 540.0 + time_sec * 1.6);
	float seam = 0.0;
	for (int i = 1; i <= 4; i++) {
		float su = float(i) * 0.2;
		seam += smoothstep(0.0022, 0.0, abs(uv.x - su));
	}

	if (synthetic_mode >= 0.5) {
		// Synthetic thermal/radar wireframe canvas: deep slate-indigo tactical surface + sweeping lidar grid
		vec3 base_col = mix(vec3(0.024, 0.052, 0.095), vec3(0.012, 0.022, 0.044), corner_vig);
		if (alert_red > 0.5) {
			base_col += vec3(0.045, 0.010, 0.010) * (0.55 + 0.45 * sin(time_sec * 4.5));
		}
		// Subtle 10x6 radar coordinate grid
		vec2 g = abs(fract(uv * vec2(10.0, 6.0) - 0.5) - 0.5) / fwidth(uv * vec2(10.0, 6.0));
		float grid_line = 1.0 - min(min(g.x, g.y), 1.0);
		vec3 cyan_grid = vec3(0.18, 0.62, 0.78);
		// Sweeping vertical lidar scan wave
		float sweep_y = fract(time_sec * 0.22);
		float sweep = smoothstep(0.045, 0.0, abs(uv.y - sweep_y)) * 0.22;
		vec3 col = base_col + cyan_grid * (grid_line * 0.14 + sweep) + vec3(0.04, 0.11, 0.16) * scan * 0.12;
		// Edge bezel darkening
		col *= 1.0 - smoothstep(0.88, 1.02, edge_dist) * 0.45;
		COLOR = vec4(col, 0.94);
	} else {
		// Live optical OLED wall pass-through: keep center 100% crisp & clear, add faint OLED framing & damage noise
		vec3 tint = mix(vec3(0.06, 0.14, 0.20), vec3(0.24, 0.06, 0.05), alert_red * 0.5);
		float base_alpha = corner_vig * 0.26 + seam * 0.085 + scan * 0.018;

		// Optical degradation artifacts when optics_cam is DEGRADED (static blocks + scanline jitter + edge snow)
		float deg = clamp(degradation, 0.0, 1.0);
		vec3 noise_col = tint;
		float noise_alpha = 0.0;
		if (deg > 0.05) {
			vec2 cell = floor(uv * vec2(72.0, 40.0));
			float t_step = floor(time_sec * 16.0);
			float n = hash21(cell + vec2(t_step, t_step * 0.37));
			float roll = smoothstep(0.035, 0.0, abs(uv.y - fract(time_sec * 0.45 + 0.17)));
			float block_hit = step(1.0 - deg * 0.14, n) * smoothstep(0.25, 0.95, edge_dist);
			float chrom = sin(uv.y * 220.0 + time_sec * 24.0) * 0.5 + 0.5;
			noise_col = mix(vec3(0.32, 0.78, 0.88), vec3(1.0, 0.56, 0.28), chrom);
			noise_alpha = (block_hit * 0.42 + roll * 0.22 * deg + scan * 0.06 * deg);
		}
		float final_a = clamp(base_alpha + noise_alpha, 0.0, 0.72);
		vec3 final_col = mix(tint, noise_col, clamp(noise_alpha * 2.2, 0.0, 1.0));
		COLOR = vec4(final_col, final_a);
	}
}
