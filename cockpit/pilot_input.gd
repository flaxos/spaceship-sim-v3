extends RefCounted

const MOVEMENT_KEYS := [
	KEY_UP, KEY_DOWN, KEY_LEFT, KEY_RIGHT, KEY_E, KEY_Q,
	KEY_W, KEY_S, KEY_A, KEY_D, KEY_R, KEY_F, KEY_BRACKETLEFT, KEY_BRACKETRIGHT, KEY_0, KEY_1,
]
const DEVICE_AXES := ["roll", "pitch", "yaw", "forward", "left", "up", "throttle"]
const FLIGHT_AXES := ["roll", "pitch", "yaw"]
const THROTTLE_AXES := ["throttle", "forward", "left", "up"]
const COMBAT_BUTTONS := ["trigger", "pickle", "lock", "pdc_burst", "cm", "subsys", "cut"]
const NEUTRAL := {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]}

var throttle := 0.0
var device_active := false
var device_issue := "No HOTAS profile"
var profile_issue := "No HOTAS profile"
var role_assignments := {"flight_stick": -1, "throttle": -1}
var _confirmed_role_guids := {"flight_stick": "", "throttle": ""}
var needs_role_confirm := false
var role_ambiguity_reason := ""
var _joy_provider: Callable = Callable()
var _down: Dictionary = {}
var _blocked: Dictionary = {}
var _profile: Dictionary = {}
var _bindings: Dictionary = {}
var _button_bindings: Dictionary = {}
var _prev_buttons: Dictionary = {}


func _joy_ids() -> Array:
	if _joy_provider.is_valid():
		return _joy_provider.call("ids", -1, 0)
	return Array(Input.get_connected_joypads())


func _joy_name(id: int) -> String:
	if _joy_provider.is_valid():
		return str(_joy_provider.call("name", id, 0))
	return Input.get_joy_name(id)


func _joy_guid(id: int) -> String:
	if _joy_provider.is_valid():
		return str(_joy_provider.call("guid", id, 0))
	return Input.get_joy_guid(id)


func _joy_axis(id: int, axis: int) -> float:
	if _joy_provider.is_valid():
		return float(_joy_provider.call("axis", id, axis))
	return Input.get_joy_axis(id, axis)


func _joy_button(id: int, button: int) -> bool:
	if _joy_provider.is_valid():
		var v: Variant = _joy_provider.call("button", id, button)
		return bool(v) if v != null else false
	return Input.is_joy_button_pressed(id, button)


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


func connected_devices() -> Array[Dictionary]:
	var out: Array[Dictionary] = []
	for raw_id in _joy_ids():
		var jid := int(raw_id)
		var rtag := ""
		if role_assignments["flight_stick"] == jid:
			rtag = "flight_stick"
		elif role_assignments["throttle"] == jid:
			rtag = "throttle"
		out.push_back({
			"id": jid,
			"name": _joy_name(jid),
			"guid": _joy_guid(jid),
			"role": rtag,
		})
	return out


func assign_role(role: String, joy_id: int) -> void:
	if role not in ["flight_stick", "throttle"]:
		return
	var other := "throttle" if role == "flight_stick" else "flight_stick"
	role_assignments[role] = joy_id
	_confirmed_role_guids[role] = _joy_guid(joy_id) if joy_id >= 0 else ""
	if joy_id >= 0 and role_assignments[other] == joy_id:
		role_assignments[other] = -1
		_confirmed_role_guids[other] = ""


func swap_roles() -> void:
	var tmp_id: int = role_assignments["flight_stick"]
	role_assignments["flight_stick"] = role_assignments["throttle"]
	role_assignments["throttle"] = tmp_id
	var tmp_g: String = _confirmed_role_guids["flight_stick"]
	_confirmed_role_guids["flight_stick"] = _confirmed_role_guids["throttle"]
	_confirmed_role_guids["throttle"] = tmp_g
	confirm_roles()


func confirm_roles() -> void:
	for ch in _profile:
		if ch == "buttons":
			continue
		var b: Dictionary = _profile[ch]
		var r := str(b.get("role", ""))
		if r in ["flight_stick", "throttle"]:
			var jid := int(role_assignments.get(r, -1))
			if jid >= 0 and (jid in _joy_ids()):
				b["device"] = _joy_name(jid)
				var g := _joy_guid(jid)
				if not g.is_empty():
					b["guid"] = g
				else:
					b.erase("guid")
				_confirmed_role_guids[r] = g
	if _profile.has("buttons") and _profile["buttons"] is Dictionary:
		var btns: Dictionary = _profile["buttons"]
		for bk in btns:
			var bb: Dictionary = btns[bk]
			var br := str(bb.get("role", ""))
			if br in ["flight_stick", "throttle"]:
				var bjid := int(role_assignments.get(br, -1))
				if bjid >= 0 and (bjid in _joy_ids()):
					bb["device"] = _joy_name(bjid)
					var bg := _joy_guid(bjid)
					if not bg.is_empty():
						bb["guid"] = bg
					else:
						bb.erase("guid")
	needs_role_confirm = false
	role_ambiguity_reason = ""
	resolve_devices()


func build_dual_vkb_profile(flight_id: int, throttle_id: int) -> Dictionary:
	if flight_id < 0 or throttle_id < 0 or flight_id == throttle_id:
		return {}
	var pads := _joy_ids()
	if (flight_id not in pads) or (throttle_id not in pads):
		return {}
	var flt_name := _joy_name(flight_id)
	var flt_guid := _joy_guid(flight_id)
	var thr_name := _joy_name(throttle_id)
	var thr_guid := _joy_guid(throttle_id)
	var flt_base := {"device": flt_name, "role": "flight_stick", "deadzone": 0.06, "curve": 1.25}
	if not flt_guid.is_empty():
		flt_base["guid"] = flt_guid
	var thr_base := {"device": thr_name, "role": "throttle", "deadzone": 0.06, "curve": 1.15}
	if not thr_guid.is_empty():
		thr_base["guid"] = thr_guid
	var prof := {
		"roll": flt_base.duplicate(),
		"pitch": flt_base.duplicate(),
		"yaw": flt_base.duplicate(),
		"left": thr_base.duplicate(),
		"throttle": thr_base.duplicate(),
		"forward": thr_base.duplicate(),
		"up": thr_base.duplicate(),
	}
	prof["roll"]["axis"] = 0
	prof["pitch"]["axis"] = 1
	prof["pitch"]["invert"] = true
	prof["yaw"]["axis"] = 2
	prof["left"]["axis"] = 0
	prof["throttle"]["axis"] = 1
	prof["throttle"]["min"] = -1.0
	prof["throttle"]["max"] = 1.0
	prof["throttle"]["invert"] = true
	prof["forward"]["axis"] = 2
	prof["up"]["axis"] = 3
	var flt_btn := {"device": flt_name, "role": "flight_stick"}
	if not flt_guid.is_empty():
		flt_btn["guid"] = flt_guid
	var thr_btn := {"device": thr_name, "role": "throttle"}
	if not thr_guid.is_empty():
		thr_btn["guid"] = thr_guid
	prof["buttons"] = {
		"trigger": flt_btn.merged({"button": 0}),
		"pickle": flt_btn.merged({"button": 1}),
		"lock": flt_btn.merged({"button": 2}),
		"pdc_burst": flt_btn.merged({"button": 3}),
		"subsys": flt_btn.merged({"button": 4}),
		"cm": thr_btn.merged({"button": 0}),
		"cut": thr_btn.merged({"button": 1}),
	}
	_profile = prof
	profile_issue = ""
	assign_role("flight_stick", flight_id)
	assign_role("throttle", throttle_id)
	confirm_roles()
	return _profile.duplicate(true)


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
		if name == "buttons":
			if not (decoded[name] is Dictionary):
				profile_issue = "Invalid HOTAS buttons section"
				device_issue = profile_issue
				return
			for bk in decoded[name]:
				if bk not in COMBAT_BUTTONS or not _valid_button_binding(decoded[name][bk]):
					profile_issue = "Invalid HOTAS button binding for %s" % bk
					device_issue = profile_issue
					return
			continue
		if name not in DEVICE_AXES or not _valid_binding(decoded[name]):
			profile_issue = "Invalid HOTAS binding for %s" % name
			device_issue = profile_issue
			return
	_profile = decoded
	profile_issue = ""
	resolve_devices()


func _resolve_device_id(binding: Dictionary, pads: Array) -> int:
	var ch_role := str(binding.get("role", ""))
	var b_guid := str(binding.get("guid", ""))
	if not b_guid.is_empty():
		var guid_matches: Array[int] = []
		for raw_id in pads:
			var jid := int(raw_id)
			if _joy_guid(jid) == b_guid:
				guid_matches.push_back(jid)
		if guid_matches.size() == 1:
			if ch_role in ["flight_stick", "throttle"]:
				role_assignments[ch_role] = guid_matches[0]
			return guid_matches[0]
	if ch_role in ["flight_stick", "throttle"]:
		var assigned_id := int(role_assignments.get(ch_role, -1))
		if assigned_id >= 0 and (assigned_id in pads):
			if _device_matches(binding.device, assigned_id):
				if _confirmed_role_guids.get(ch_role, "") == _joy_guid(assigned_id) or not needs_role_confirm:
					return assigned_id
	var matches: Array[int] = []
	for raw_id in pads:
		var jid := int(raw_id)
		if _device_matches(binding.device, jid):
			matches.push_back(jid)
	if matches.is_empty():
		device_issue = "Missing device · %s" % binding.device
		return -1
	if matches.size() > 1:
		needs_role_confirm = true
		role_ambiguity_reason = "Ambiguous duplicate devices for %s — confirm Flight/Throttle roles in F8" % str(binding.device)
		device_issue = "Ambiguous device · %s" % binding.device
		return -1
	return matches[0]


func resolve_devices() -> void:
	_bindings.clear()
	_button_bindings.clear()
	_prev_buttons.clear()
	needs_role_confirm = false
	role_ambiguity_reason = ""
	device_issue = profile_issue
	if _profile.is_empty() or not profile_issue.is_empty():
		return
	var pads := _joy_ids()
	for r_k in ["flight_stick", "throttle"]:
		if int(role_assignments.get(r_k, -1)) >= 0 and not (int(role_assignments[r_k]) in pads):
			role_assignments[r_k] = -1
	for ch in _profile:
		if ch == "buttons":
			continue
		var binding: Dictionary = _profile[ch]
		var chosen := _resolve_device_id(binding, pads)
		if chosen < 0:
			_bindings.clear()
			_button_bindings.clear()
			return
		_bindings[ch] = binding.duplicate()
		_bindings[ch].id = chosen
		_bindings[ch].axis = int(binding.axis)
	if _profile.has("buttons") and _profile["buttons"] is Dictionary:
		var btns: Dictionary = _profile["buttons"]
		for bk in btns:
			var bb: Dictionary = btns[bk]
			var bchosen := _resolve_device_id(bb, pads)
			if bchosen >= 0:
				_button_bindings[bk] = bb.duplicate()
				_button_bindings[bk].id = bchosen
				_button_bindings[bk].button = int(bb.button)


func _device_matches(binding_device: Variant, joy_id: int) -> bool:
	if binding_device is String:
		return str(binding_device) == _joy_name(joy_id)
	if binding_device is int or binding_device is float:
		return int(binding_device) == joy_id
	return false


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
		values[name] = _joy_axis(binding.id, binding.axis)
	return values


func button_states() -> Dictionary:
	var states := {}
	for bk in COMBAT_BUTTONS:
		if _button_bindings.has(bk):
			var bb: Dictionary = _button_bindings[bk]
			states[bk] = _joy_button(int(bb.id), int(bb.button))
		else:
			states[bk] = false
	states["hat"] = bool(states.get("lock", false)) or bool(states.get("subsys", false))
	return states


func poll_button_presses() -> Array[String]:
	var pressed: Array[String] = []
	for bk in COMBAT_BUTTONS:
		var cur := false
		if _button_bindings.has(bk):
			var bb: Dictionary = _button_bindings[bk]
			cur = _joy_button(int(bb.id), int(bb.button))
		var prev := bool(_prev_buttons.get(bk, false))
		_prev_buttons[bk] = cur
		if cur and not prev:
			pressed.push_back(bk)
	return pressed


func apply_tuning(deadzone: float, curve: float) -> void:
	var dz := clampf(deadzone, 0.0, 0.45)
	var cv := clampf(curve, 0.25, 4.0)
	for name in _profile:
		if name == "buttons":
			continue
		_profile[name]["deadzone"] = dz
		_profile[name]["curve"] = cv
	resolve_devices()


func get_tuning() -> Dictionary:
	for name in _profile:
		if name == "buttons":
			continue
		var d: Variant = _profile[name]
		if d is Dictionary and (d as Dictionary).has("deadzone"):
			return {
				"deadzone": float((d as Dictionary).get("deadzone", 0.05)),
				"curve": float((d as Dictionary).get("curve", 1.0)),
			}
	return {"deadzone": 0.05, "curve": 1.0}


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
	return calibrate(_joy_axis(binding.id, binding.axis), binding, name == "throttle")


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


func _valid_button_binding(binding: Variant) -> bool:
	if not binding is Dictionary or not binding.has_all(["device", "button"]):
		return false
	for field in binding:
		if field not in ["device", "button", "guid", "role"]:
			return false
	if binding.has("guid") and (not (binding.guid is String) or binding.guid.is_empty()):
		return false
	if binding.has("role") and str(binding.role) not in ["flight_stick", "throttle"]:
		return false
	if not ((binding.device is String and not binding.device.is_empty()) or _integral(binding.device, 0, 255)):
		return false
	return _integral(binding.button, 0, 63)


func _valid_binding(binding: Variant) -> bool:
	if not binding is Dictionary or not binding.has_all(["device", "axis"]):
		return false
	for field in binding:
		if field not in ["device", "axis", "min", "max", "center", "invert", "deadzone", "curve", "guid", "role"]:
			return false
	if binding.has("guid") and (not (binding.guid is String) or binding.guid.is_empty()):
		return false
	if binding.has("role") and str(binding.role) not in ["flight_stick", "throttle"]:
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
