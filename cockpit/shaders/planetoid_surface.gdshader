shader_type spatial;
render_mode cull_back;
// Sprint 38 (ADR-042): High-def Voronoi-cratered Belt planetoid with analytical fragment normals & sunlit limb scattering.

uniform vec3 base_tint = vec3(0.32, 0.30, 0.27);
uniform vec3 ridge_tint = vec3(0.56, 0.53, 0.48);
uniform vec3 basin_tint = vec3(0.18, 0.17, 0.16);
uniform vec3 rim_tint = vec3(0.44, 0.68, 0.96);
uniform vec3 sun_dir = vec3(0.58, 0.46, 0.67);
uniform float bump_strength = 0.65;

varying vec3 v_obj_pos;
varying vec3 v_world_norm;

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

float _noise(vec3 x) {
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

float _fbm(vec3 p) {
	float v = 0.0;
	float a = 0.52;
	for (int i = 0; i < 4; i++) {
		v += a * _noise(p);
		p = p * 2.09 + vec3(4.7, -3.1, 8.3);
		a *= 0.48;
	}
	return v;
}

float _fbm3(vec3 p) {
	float v = 0.0;
	float a = 0.52;
	for (int i = 0; i < 3; i++) {
		v += a * _noise(p);
		p = p * 2.09 + vec3(4.7, -3.1, 8.3);
		a *= 0.48;
	}
	return v;
}

// Cellular Voronoi crater depth + uplifted rim profile (uses squared distance in inner 3x3x3 loop)
float _craters(vec3 p, float scale) {
	vec3 sp = p * scale;
	vec3 id = floor(sp);
	vec3 fp = fract(sp);
	float min_d2 = 100.0;
	for (int z = -1; z <= 1; z++) {
		for (int y = -1; y <= 1; y++) {
			for (int x = -1; x <= 1; x++) {
				vec3 nb = vec3(float(x), float(y), float(z));
				vec3 rnd = _hash33(id + nb);
				vec3 diff = nb + rnd * 0.78 + 0.11 - fp;
				min_d2 = min(min_d2, dot(diff, diff));
			}
		}
	}
	float r = clamp(sqrt(min_d2) * 1.45, 0.0, 1.5);
	float bowl = -0.34 * max(0.0, 1.0 - r * r);
	float rim = exp(-pow((r - 0.96) / 0.16, 2.0)) * 0.16;
	return bowl + rim;
}

float _surface_height(vec3 p) {
	float macro = _fbm(p * 3.4);
	float detail = _noise(p * 24.0) * 0.12;
	float c1 = _craters(p, 3.6) * 0.70;
	float c2 = _craters(p + vec3(7.3, -2.9, 5.1), 8.2) * 0.35;
	return clamp(0.55 + (macro - 0.5) * 0.65 + detail + c1 + c2, 0.0, 1.0);
}

void vertex() {
	v_obj_pos = normalize(VERTEX + vec3(0.0001));
	v_world_norm = normalize((MODEL_MATRIX * vec4(NORMAL, 0.0)).xyz);
}

void fragment() {
	vec3 p = normalize(v_obj_pos);
	vec3 wn = normalize(v_world_norm);
	float h0 = _surface_height(p);

	// Hardware screen-space derivative bump mapping (1 height evaluation instead of 3 finite-difference passes)
	vec3 dpdx = dFdx(p);
	vec3 dpdy = dFdy(p);
	vec3 r1 = cross(dpdy, wn);
	vec3 r2 = cross(wn, dpdx);
	float det = dot(dpdx, r1);
	vec3 w_pert = wn;
	if (abs(det) > 1e-10) {
		vec3 surf_grad = sign(det) * (dFdx(h0) * r1 + dFdy(h0) * r2);
		w_pert = normalize(abs(det) * wn - surf_grad * (0.042 * bump_strength));
	}
	NORMAL = normalize((VIEW_MATRIX * vec4(w_pert, 0.0)).xyz);

	float mineral = _fbm3(p * 11.5 + vec3(2.2, 6.1, -1.7));
	vec3 col = mix(basin_tint, base_tint, smoothstep(0.24, 0.58, h0));
	col = mix(col, ridge_tint, smoothstep(0.56, 0.86, h0));
	col *= mix(0.84, 1.14, mineral);

	ALBEDO = col;
	ROUGHNESS = mix(0.95, 0.68, smoothstep(0.58, 0.90, h0) * mineral);
	METALLIC = mix(0.04, 0.16, smoothstep(0.72, 0.94, mineral));

	// Thin dust/exosphere limb scattering strictly on the sunlit hemisphere
	float ndv = clamp(dot(NORMAL, VIEW), 0.0, 1.0);
	float fres = pow(1.0 - ndv, 4.2);
	float sunlit = smoothstep(-0.18, 0.42, dot(normalize(v_world_norm), normalize(sun_dir)));
	EMISSION = rim_tint * fres * sunlit * 0.42;
}
