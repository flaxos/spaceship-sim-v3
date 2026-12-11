shader_type spatial;
render_mode cull_back;

uniform vec3 base_tint = vec3(0.42, 0.39, 0.35);
uniform vec3 ridge_tint = vec3(0.58, 0.55, 0.50);
uniform vec3 rim_tint = vec3(0.55, 0.72, 0.90);

varying vec3 v_obj_pos;

float _hash31(vec3 p) {
	p = fract(p * 0.3183099 + 0.1);
	p *= 17.0;
	return fract(p.x * p.y * p.z * (p.x + p.y + p.z));
}

float _noise(vec3 x) {
	vec3 i = floor(x);
	vec3 f = fract(x);
	f = f * f * (3.0 - 2.0 * f);
	return mix(
		mix(mix(_hash31(i + vec3(0,0,0)), _hash31(i + vec3(1,0,0)), f.x),
		    mix(_hash31(i + vec3(0,1,0)), _hash31(i + vec3(1,1,0)), f.x), f.y),
		mix(mix(_hash31(i + vec3(0,0,1)), _hash31(i + vec3(1,0,1)), f.x),
		    mix(_hash31(i + vec3(0,1,1)), _hash31(i + vec3(1,1,1)), f.x), f.y),
		f.z
	);
}

void vertex() {
	v_obj_pos = normalize(VERTEX + vec3(0.0001));
}

void fragment() {
	float n1 = _noise(v_obj_pos * 5.2);
	float n2 = _noise(v_obj_pos * 13.7) * 0.5;
	float h = clamp(n1 * 0.7 + n2 * 0.45, 0.0, 1.0);
	float crater = smoothstep(0.28, 0.46, abs(h - 0.52));
	float fres = pow(1.0 - max(dot(NORMAL, VIEW), 0.0), 3.4);

	ALBEDO = mix(base_tint * 0.65, ridge_tint, h * crater);
	ROUGHNESS = mix(0.92, 0.62, crater);
	METALLIC = 0.08;
	EMISSION = rim_tint * fres * 0.22;
}
