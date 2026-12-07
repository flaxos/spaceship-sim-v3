extends RefCounted

const MOVEMENT_KEYS := [
	KEY_UP, KEY_DOWN, KEY_LEFT, KEY_RIGHT, KEY_E, KEY_Q,
	KEY_W, KEY_S, KEY_A, KEY_D, KEY_R, KEY_F, KEY_BRACKETLEFT, KEY_BRACKETRIGHT, KEY_0, KEY_1,
]
const DEVICE_AXES := ["roll", "pitch", "yaw", "forward", "left", "up", "throttle"]
const NEUTRAL := {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]}

var throttle := 0.0
var device_active := false
var device_issue := "No HOTAS profile"
var profile_issue := "No HOTAS profile"
var _down: Dictionary = {}
var _blocked: Dictionary = {}
var _profile: Dictionary = {}
var _bindings: Dictionary = {}


static func event_key(event: InputEventKey) -> int:
	return event.physical_keycode if event.physical_keycode != KEY_NONE else event.keycode


func accept_key(event: InputEventKey) -> bool:
	var code := event_key(event)
	if code not in MOVEMENT_KEYS and code not in [KEY_ENTER, KEY_BACKSPACE, KEY_SPACE, KEY_F2, KEY_F5]:
		return false
	if event.echo or (_down.has(code) and event.pressed):
		return false
	if event.pressed:
		_down[code] = true
		if not device_active and not _blocked.has(code):
			match code:
				KEY_1: throttle = 1.0
				KEY_0: throttle = 0.0
				KEY_BRACKETLEFT: throttle = snappedf(maxf(0.0, throttle - 0.1), 0.1)
				KEY_BRACKETRIGHT: throttle = snappedf(minf(1.0, throttle + 0.1), 0.1)
	else:
		_down.erase(code)
		_blocked.erase(code)
	return true


func clear_demand() -> void:
	throttle = 0.0
	for code in MOVEMENT_KEYS:
		if _down.has(code) or Input.is_physical_key_pressed(code):
			_blocked[code] = true


func can_recover() -> bool:
	if device_active:
		return device_issue.is_empty() and demand() == NEUTRAL
	if throttle != 0.0:
		return false
	for code in MOVEMENT_KEYS:
		if _down.has(code) or _blocked.has(code) or Input.is_physical_key_pressed(code):
			return false
	return true


func demand() -> Dictionary:
	if device_active:
		return _device_demand()
	return _demand(throttle,
		Vector3(_pair(KEY_W, KEY_S), _pair(KEY_A, KEY_D), _pair(KEY_R, KEY_F)),
		Vector3(_pair(KEY_E, KEY_Q), _pair(KEY_DOWN, KEY_UP), _pair(KEY_LEFT, KEY_RIGHT)))


func load_profile(path: String) -> void:
	var file := FileAccess.open(path, FileAccess.READ)
	if file == null:
		profile_issue = "Cannot open HOTAS profile"
		device_issue = profile_issue
		return
	var decoded: Variant = JSON.parse_string(file.get_as_text())
	if not decoded is Dictionary or decoded.is_empty():
		profile_issue = "HOTAS profile must map named axes"
		device_issue = profile_issue
		return
	for name in decoded:
		if name not in DEVICE_AXES or not _valid_binding(decoded[name]):
			profile_issue = "Invalid HOTAS binding for %s" % name
			device_issue = profile_issue
			return
	_profile = decoded
	profile_issue = ""
	resolve_devices()


func resolve_devices() -> void:
	_bindings.clear()
	device_issue = profile_issue
	for name in _profile:
		var binding: Dictionary = _profile[name]
		var matches: Array[int] = []
		for id in Input.get_connected_joypads():
			if binding.device == id or binding.device == Input.get_joy_name(id):
				matches.push_back(id)
		if matches.size() != 1:
			device_issue = "%s · %s" % ["Missing device" if matches.is_empty() else "Ambiguous device", binding.device]
			_bindings.clear()
			return
		_bindings[name] = binding.duplicate()
		_bindings[name].id = matches[0]
		_bindings[name].axis = int(binding.axis)


func mapping_label() -> String:
	if not device_issue.is_empty():
		return device_issue
	var labels := PackedStringArray()
	for name in DEVICE_AXES:
		if _bindings.has(name):
			var binding: Dictionary = _bindings[name]
			labels.push_back("%s %d:%d%s" % [name, binding.id, binding.axis, "−" if binding.get("invert", false) else ""])
	return " / ".join(labels)


func raw_activity() -> Dictionary:
	var values := {}
	for name in _bindings:
		var binding: Dictionary = _bindings[name]
		values[name] = Input.get_joy_axis(binding.id, binding.axis)
	return values


func apply_tuning(deadzone: float, curve: float) -> void:
	var dz := clampf(deadzone, 0.0, 0.45)
	var cv := clampf(curve, 0.25, 4.0)
	for name in _profile:
		_profile[name]["deadzone"] = dz
		_profile[name]["curve"] = cv
	resolve_devices()


func save_profile(path: String) -> bool:
	if _profile.is_empty():
		return false
	var f := FileAccess.open(path, FileAccess.WRITE)
	if f == null:
		return false
	f.store_string(JSON.stringify(_profile, "  ") + "\n")
	f.close()
	return true


func _pair(positive: int, negative: int) -> float:
	return float(_down.has(positive) and not _blocked.has(positive)) - float(_down.has(negative) and not _blocked.has(negative))


func _device_demand() -> Dictionary:
	return _demand(_device_axis("throttle"),
		Vector3(_device_axis("forward"), _device_axis("left"), _device_axis("up")),
		Vector3(_device_axis("roll"), _device_axis("pitch"), _device_axis("yaw")))


func _device_axis(name: String) -> float:
	if not _bindings.has(name):
		return 0.0
	var binding: Dictionary = _bindings[name]
	return calibrate(Input.get_joy_axis(binding.id, binding.axis), binding, name == "throttle")


static func calibrate(raw: float, binding: Dictionary, throttle_axis: bool) -> float:
	var low: float = binding.get("min", -1.0)
	var high: float = binding.get("max", 1.0)
	var center: float = binding.get("center", 0.0)
	var inverted: bool = binding.get("invert", false)
	var deadzone: float = binding.get("deadzone", 0.05)
	var value: float
	if throttle_axis:
		value = inverse_lerp(low, high, raw)
		if inverted:
			value = 1.0 - value
	else:
		value = (raw - center) / (high - center if raw >= center else center - low)
		if inverted:
			value = -value
	var magnitude := clampf((absf(value) - deadzone) / (1.0 - deadzone), 0.0, 1.0)
	if throttle_axis and value < 0.0:
		return 0.0
	return snappedf(signf(value) * pow(magnitude, binding.get("curve", 1.0)), 0.002)


static func _demand(main: float, translation: Vector3, rate: Vector3) -> Dictionary:
	translation = translation.limit_length()
	rate = rate.limit_length()
	return {"throttle": main, "translation": [translation.x, translation.y, translation.z], "rate": [rate.x, rate.y, rate.z]}


func _valid_binding(binding: Variant) -> bool:
	if not binding is Dictionary or not binding.has_all(["device", "axis"]):
		return false
	for field in binding:
		if field not in ["device", "axis", "min", "max", "center", "invert", "deadzone", "curve"]:
			return false
	if not ((binding.device is String and not binding.device.is_empty()) or _integral(binding.device, 0, 255)):
		return false
	if not _integral(binding.axis, 0, JOY_AXIS_MAX - 1) or not binding.get("invert", false) is bool:
		return false
	var low: Variant = binding.get("min", -1.0)
	var high: Variant = binding.get("max", 1.0)
	var center: Variant = binding.get("center", 0.0)
	return _number_in(low, -1.0, 1.0) and _number_in(high, -1.0, 1.0) \
		and _number_in(center, low, high) and low < center and center < high \
		and _number_in(binding.get("deadzone", 0.05), 0.0, 0.5) and _number_in(binding.get("curve", 1.0), 0.25, 4.0)


func _integral(value: Variant, low: int, high: int) -> bool:
	return _number_in(value, low, high) and floorf(value) == value


func _number_in(value: Variant, low: float, high: float) -> bool:
	return (value is float or value is int) and is_finite(value) and value >= low and value <= high
