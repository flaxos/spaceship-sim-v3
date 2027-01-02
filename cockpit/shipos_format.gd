extends RefCounted
## A10.2 ShipOS STE-300 Boundary-Safe Unit & Authority Formatter.
## 1:1 GDScript mirror of web_cockpit/js/shipos_format.js.
## Uses nonbreaking spaces (\u00A0), preserves exact SI unit casing, never rounds
## values across safety limits into the safe side, and never fabricates 0 for unknown data.

const NBSP := "\u00a0"


static func _with_commas(int_part: String) -> String:
	var sign := ""
	var digits := int_part
	if digits.begins_with("-"):
		sign = "-"
		digits = digits.substr(1)
	var out := ""
	var n := digits.length()
	for i in range(n):
		if i > 0 and (n - i) % 3 == 0:
			out += ","
		out += digits[i]
	return sign + out


static func format_threshold_aware(value: float, decimals: int = 1, has_limit: bool = false, limit: float = 0.0, mode: String = "max_safe") -> String:
	if is_nan(value) or is_inf(value):
		return "—"
	var d: int = maxi(0, decimals)
	var factor: float = pow(10.0, float(d))
	var rounded: float = round(value * factor) / factor
	if has_limit:
		if mode == "max_safe" and value > limit and rounded <= limit:
			rounded = ceil(value * factor) / factor
		elif mode == "min_safe" and value < limit and rounded >= limit:
			rounded = floor(value * factor) / factor
	var fmt := "%%.%df" % d
	var raw := fmt % rounded
	var parts := raw.split(".")
	var head := _with_commas(parts[0])
	return head if parts.size() == 1 else "%s.%s" % [head, parts[1]]


static func format_mass_kg(kg: float, decimals: int = 0, has_limit: bool = false, limit: float = 0.0, mode: String = "min_safe") -> String:
	if is_nan(kg) or is_inf(kg):
		return "—"
	return "%s%skg" % [format_threshold_aware(kg, decimals, has_limit, limit, mode), NBSP]


static func format_speed(val: float, unit: String = "m/s", decimals: int = 1, has_limit: bool = false, limit: float = 0.0, mode: String = "max_safe") -> String:
	if is_nan(val) or is_inf(val):
		return "—"
	return "%s%s%s" % [format_threshold_aware(val, decimals, has_limit, limit, mode), NBSP, unit]


static func format_credits(cr: float) -> String:
	if is_nan(cr) or is_inf(cr):
		return "—"
	return "%s%sCr" % [format_threshold_aware(round(cr), 0), NBSP]


static func format_angle(deg: float, decimals: int = 0) -> String:
	if is_nan(deg) or is_inf(deg):
		return "—"
	return "%s°" % format_threshold_aware(deg, decimals)


static func format_percent(pct: float, decimals: int = 0) -> String:
	if is_nan(pct) or is_inf(pct):
		return "—"
	return "%s%%" % format_threshold_aware(pct, decimals)


static func format_pressure(kpa: float, decimals: int = 1) -> String:
	if is_nan(kpa) or is_inf(kpa):
		return "—"
	return "%s%skPa" % [format_threshold_aware(kpa, decimals), NBSP]


static func format_temp(kelvin: float, decimals: int = 0) -> String:
	if is_nan(kelvin) or is_inf(kelvin):
		return "—"
	return "%s%sK" % [format_threshold_aware(kelvin, decimals), NBSP]


static func format_duration(total_seconds: float) -> String:
	if is_nan(total_seconds) or is_inf(total_seconds) or total_seconds < 0.0:
		return "—"
	var s := int(round(total_seconds))
	if s < 60:
		return "%d%ss" % [s, NBSP]
	var days := int(s / 86400)
	var hours := int((s % 86400) / 3600)
	var mins := int((s % 3600) / 60)
	var rem_s := s % 60
	if days > 0:
		return "%d%sd %02d%sh" % [days, NBSP, hours, NBSP]
	if hours > 0:
		return "%d%sh %02d%smin" % [hours, NBSP, mins, NBSP]
	if rem_s > 0:
		return "%d%smin %02d%ss" % [mins, NBSP, rem_s, NBSP]
	return "%d%smin" % [mins, NBSP]


static func format_authority(source: String, age_seconds: float = -1.0) -> Dictionary:
	match source:
		"server":
			return {"text": "[ACTUAL]", "spoken": "actual", "authority": "server"}
		"estimate":
			return {"text": "[EST.]", "spoken": "estimated", "authority": "estimate"}
		"stale":
			if age_seconds >= 0.0:
				var age := int(round(age_seconds))
				return {
					"text": "Stale · Age %d%ss" % [age, NBSP],
					"spoken": "stale data, age %d seconds" % age,
					"authority": "stale",
				}
			return {"text": "Stale", "spoken": "stale data", "authority": "stale"}
		"demo":
			return {"text": "Simulated", "spoken": "simulated reference data", "authority": "demo"}
		_:
			return {"text": "Unknown", "spoken": "unknown source", "authority": "unknown"}
