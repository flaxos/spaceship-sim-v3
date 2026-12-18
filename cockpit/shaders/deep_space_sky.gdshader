shader_type sky;
render_mode use_quarter_res_pass;
// Sprint 38 (ADR-042): Procedural 4K-grade HDR deep-space Milky Way, spectral starfield & solar IBL sky.

uniform vec3 sun_dir = vec3(0.58, 0.46, 0.67);
uniform float star_density = 1.0;
uniform float milky_way_intensity = 0.85;
uniform float sun_intensity = 4.2;

float _hash31(vec3 p) {
	vec3 q = fract(p * vec3(0.1031, 0.1030, 0.0973));
	q += dot(q, q.yxz + 33.33);
	return fract((q.x + q.y) * q.z);
}

vec3 _hash33(vec3 p) {
	vec3 q = fract(p * vec3(0.1031, 0.1030, 0.0973));
	q += dot(q, q.yxz + 33.33);
	return fract((q.xxy + q.yxx) * q.zyx);
}

float _noise3(vec3 x) {
	vec3 i = floor(x);
	vec3 f = x - i;
	f = f * f * (3.0 - 2.0 * f);
	return mix(
		mix(mix(_hash31(i + vec3(0.0, 0.0, 0.0)), _hash31(i + vec3(1.0, 0.0, 0.0)), f.x),
		    mix(_hash31(i + vec3(0.0, 1.0, 0.0)), _hash31(i + vec3(1.0, 1.0, 0.0)), f.x), f.y),
		mix(mix(_hash31(i + vec3(0.0, 0.0, 1.0)), _hash31(i + vec3(1.0, 0.0, 1.0)), f.x),
		    mix(_hash31(i + vec3(0.0, 1.0, 1.0)), _hash31(i + vec3(1.0, 1.0, 1.0)), f.x), f.y),
		f.z
	);
}

float _fbm3(vec3 p) {
	float v = 0.0;
	float a = 0.5;
	for (int i = 0; i < 3; i++) {
		v += a * _noise3(p);
		p = p * 2.07 + vec3(13.1, 7.7, 19.3);
		a *= 0.5;
	}
	return v;
}

float _fbm2(vec3 p) {
	return 0.5 * _noise3(p) + 0.25 * _noise3(p * 2.07 + vec3(13.1, 7.7, 19.3));
}

vec3 _star_layer(vec3 dir, float scale, float thresh, float bright_mul) {
	vec3 p = dir * scale;
	vec3 cell = floor(p);
	vec3 rnd = _hash33(cell);
	if (rnd.x < thresh) {
		return vec3(0.0);
	}
	vec3 f = fract(p) - 0.5;
	vec3 offset = (rnd - 0.5) * 0.65;
	vec3 diff = f - offset;
	float d2 = dot(diff, diff);
	if (d2 > 0.048) {
		return vec3(0.0);
	}
	float d = sqrt(d2);
	float core = smoothstep(0.14, 0.012, d);
	float halo = exp(-d * 18.0) * 0.35;
	// Spectral blackbody colors (O/B blue-white -> G warm white -> K/M amber)
	vec3 tint = mix(vec3(0.66, 0.82, 1.0), vec3(1.0, 0.84, 0.66), rnd.y);
	tint = mix(tint, vec3(1.0, 0.96, 0.92), step(0.45, rnd.z));
	float mag = pow(clamp((rnd.x - thresh) / max(0.001, 1.0 - thresh), 0.0, 1.0), 1.8);
	return tint * (core + halo) * (0.25 + 1.65 * mag) * bright_mul;
}

vec3 _milky_way_color(vec3 dir, float band, float broad) {
	vec3 col = vec3(0.003, 0.005, 0.011);
	if (broad > 0.08 && milky_way_intensity > 0.001) {
		float cloud = _fbm3(dir * 3.8 + vec3(1.4, -2.1, 0.8));
		float dust_lane = (band > 0.04) ? smoothstep(0.42, 0.72, _fbm2(dir * 7.6 + vec3(-3.2, 1.9, 4.1))) : 0.0;
		vec3 mw_col = mix(vec3(0.025, 0.042, 0.078), vec3(0.12, 0.14, 0.19), cloud);
		mw_col += vec3(0.06, 0.045, 0.03) * band * smoothstep(0.35, 0.8, cloud);
		col += mw_col * (band * 0.85 + broad * 0.22) * (1.0 - dust_lane * 0.62) * milky_way_intensity;

		// Subtle cool cyan / rose outer Belt dust nebulae
		float neb = smoothstep(0.42, 0.68, _fbm2(dir * 2.5 + vec3(5.3, 2.7, -4.1))) * broad;
		col += vec3(0.015, 0.035, 0.055) * neb * milky_way_intensity;
	}
	return col;
}

void sky() {
	vec3 dir = normalize(EYEDIR);
	vec3 sdir = normalize(sun_dir);

	// Deep cosmic backdrop with subtle galactic plane orientation
	vec3 gal_n = normalize(vec3(0.32, 0.86, -0.39));
	float plane_d = abs(dot(dir, gal_n));
	float band = exp(-plane_d * 5.2);
	float broad = exp(-plane_d * 2.1);

	// Render low-frequency Milky Way & nebulae in Godot's quarter-res sky pass (16x fewer fBM evals)
	if (AT_QUARTER_RES_PASS) {
		COLOR = _milky_way_color(dir, band, broad);
		ALPHA = 1.0;
	} else if (AT_CUBEMAP_PASS) {
		vec3 col = _milky_way_color(dir, band, broad);
		float sdot = max(dot(dir, sdir), 0.0);
		col += vec3(1.0, 0.95, 0.86) * smoothstep(0.9992, 0.99988, sdot) * sun_intensity * 2.4;
		col += vec3(0.76, 0.84, 1.0) * (pow(sdot, 64.0) * 0.24 + pow(sdot, 12.0) * 0.032);
		COLOR = col;
	} else {
		vec3 col = QUARTER_RES_COLOR.rgb;

		// Multi-scale crisp full-res stars (denser inside galactic band)
		float band_boost = 1.0 + band * 1.4;
		col += _star_layer(dir, 95.0, mix(0.955, 0.925, clamp(star_density, 0.0, 1.0)), 1.55 * band_boost);
		col += _star_layer(dir, 185.0, mix(0.962, 0.935, clamp(star_density, 0.0, 1.0)), 0.95 * band_boost);
		col += _star_layer(dir, 320.0, 0.968, 0.50 * band_boost);

		// Solar disc, physical corona & warm radial glare aligned to _sun_light
		float sdot = max(dot(dir, sdir), 0.0);
		if (sdot > 0.55) {
			float sun_disc = smoothstep(0.99968, 0.99988, sdot);
			float sun_inner = pow(sdot, 900.0) * 1.8;
			float sun_corona = pow(sdot, 64.0) * 0.24 + pow(sdot, 12.0) * 0.032;
			col += vec3(1.0, 0.95, 0.86) * sun_disc * sun_intensity * 2.4;
			col += vec3(1.0, 0.88, 0.72) * sun_inner * sun_intensity * 0.45;
			col += vec3(0.76, 0.84, 1.0) * sun_corona;
		}
		COLOR = col;
	}
}
