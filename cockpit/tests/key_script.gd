extends RefCounted

signal marker_reached(marker: String)
signal synthetic_focus_changed(focused: bool)
signal reconnect_requested
signal capture_requested(path: String)
signal finished(exit_code: int)

var note := ""
var _steps: Array = []
var _index := 0
var _started_us := 0
var _failed := false


func load_steps(path: String, now_us: int) -> bool:
	var file := FileAccess.open(path, FileAccess.READ)
	if file == null:
		return false
	var decoded: Variant = JSON.parse_string(file.get_as_text())
	if not decoded is Array:
		return false
	for step in decoded:
		if not step is Dictionary:
			return false
		if step.has("key") and (not step.key is String or _keycode(step.key) == KEY_NONE or not step.get("down") is bool):
			return false
		if step.has("focus") and not step.focus is bool:
			return false
		if step.has("wait") and not step.wait is Dictionary:
			return false
		if step.has("wait_min") and not step.wait_min is Dictionary:
			return false
	_steps = decoded
	_started_us = now_us
	return true


func advance(now_us: int, state: Dictionary) -> void:
	if _failed or _index >= _steps.size():
		return
	var step: Dictionary = _steps[_index]
	var elapsed_ms := (now_us - _started_us) / 1000.0
	if elapsed_ms < float(step.get("after_ms", 0)):
		return
	if not _matches(state, step.get("wait", {})) or not _matches_min(state, step.get("wait_min", {})):
		if elapsed_ms > float(step.get("after_ms", 0)) + float(step.get("timeout_ms", 10_000)):
			note = "Key script stalled at step %d waiting for %s" % [_index, step.get("wait_min", step.get("wait", {}))]
			push_error(note)
			_failed = true
			finished.emit(1)
		return
	if step.has("focus"):
		synthetic_focus_changed.emit(step.focus)
	if step.get("disconnect", false):
		reconnect_requested.emit()
	if step.has("key"):
		var event := InputEventKey.new()
		event.physical_keycode = _keycode(step.key)
		event.pressed = step.down
		Input.parse_input_event(event)
	if step.has("marker"):
		marker_reached.emit(str(step.marker))
	if step.has("capture"):
		capture_requested.emit(str(step.capture))
	_index += 1
	_started_us = now_us
	if step.get("quit", false):
		finished.emit(0)


func _lookup(state: Dictionary, key_path: String) -> Array:
	var actual: Variant = state
	for part in key_path.split("."):
		if actual is Dictionary and actual.has(part):
			actual = actual[part]
		elif actual is Array and part.is_valid_int() and int(part) in range(actual.size()):
			actual = actual[int(part)]
		else:
			return [false, null]
	return [true, actual]


func _matches(state: Dictionary, expected: Dictionary) -> bool:
	for key in expected:
		var found := _lookup(state, str(key))
		if not found[0]:
			return false
		var actual: Variant = found[1]
		var wanted: Variant = expected[key]
		if (actual is float or actual is int) and (wanted is float or wanted is int):
			if absf(actual - wanted) > 1e-6:
				return false
		elif actual != wanted:
			return false
	return true


func _matches_min(state: Dictionary, expected: Dictionary) -> bool:
	for key in expected:
		var found := _lookup(state, str(key))
		if not found[0]:
			return false
		var actual: Variant = found[1]
		var wanted: Variant = expected[key]
		if not (actual is float or actual is int) or not (wanted is float or wanted is int):
			return false
		if actual + 1e-6 < wanted:
			return false
	return true


func _keycode(value: String) -> int:
	match value:
		"[", "BracketLeft": return KEY_BRACKETLEFT
		"]", "BracketRight": return KEY_BRACKETRIGHT
	return OS.find_keycode_from_string(value)
