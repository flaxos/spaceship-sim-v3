extends RefCounted

signal marker_reached(marker: String)
signal synthetic_focus_changed(focused: bool)
signal reconnect_requested
signal capture_requested(path: String)
signal shipos_requested(line: String)
signal assist_requested(mode: String, target_id: Variant)
signal engineering_requested(action: String, params: Dictionary)
signal ops_requested(action: String, params: Dictionary)
signal command_requested(action: String, params: Dictionary)
signal tactical_requested(action: String, serial: int)
signal watch_officer_requested(seat: String, enabled: bool, doctrine: String)
signal standby_requested(policy: String)
signal chat_requested(text: String)
signal phrase_requested(line: String)
signal confirm_requested(accept: bool)
signal fire_requested
signal cruise_requested(rate: int)
signal service_requested(action: String)
signal contract_requested(contract_id: String)
signal dock_requested(action: String)
signal seat_requested(action: String, seat: String)
signal select_ship_requested(ship_id: String)
signal panel_tab_requested(tab: String)
signal lobby_ready_requested(ready: bool)
signal service_transfer_requested(params: Dictionary)
signal c2_order_requested(payload: Dictionary)
signal c2_response_requested(order_id: String, decision: String)
signal hail_reply_requested(hail_id: String, choice: String)
signal menu_action_requested(act: Dictionary)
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
		if step.has("wait_max") and not step.wait_max is Dictionary:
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
	if not _matches(state, step.get("wait", {})) or not _matches_min(state, step.get("wait_min", {})) or not _matches_max(state, step.get("wait_max", {})):
		if elapsed_ms > float(step.get("after_ms", 0)) + float(step.get("timeout_ms", 10_000)):
			note = "Key script stalled at step %d waiting for %s" % [_index, step.get("wait_max", step.get("wait_min", step.get("wait", {})))]
			push_error(note)
			_failed = true
			finished.emit(1)
		return
	if step.has("focus"):
		synthetic_focus_changed.emit(step.focus)
	if step.get("disconnect", false):
		reconnect_requested.emit()
	if step.has("shipos"):
		shipos_requested.emit(str(step.shipos))
	if step.has("assist"):
		var a: Dictionary = step.assist
		assist_requested.emit(str(a.get("mode", "MANUAL")), a.get("target_id", null))
	if step.has("engineering"):
		var eng: Dictionary = step.engineering
		engineering_requested.emit(str(eng.action), eng.get("params", {}))
	if step.has("ops"):
		var op: Dictionary = step.ops
		ops_requested.emit(str(op.action), op.get("params", {}))
	if step.has("command"):
		var cm: Dictionary = step.command
		command_requested.emit(str(cm.action), cm.get("params", {}))
	if step.has("tactical"):
		var task: Dictionary = step.tactical
		tactical_requested.emit(str(task.action), int(task.get("serial", -1)))
	if step.has("watch_officer"):
		var wo: Dictionary = step.watch_officer
		watch_officer_requested.emit(str(wo.seat), bool(wo.enabled), str(wo.get("doctrine", "CONSERVATIVE")))
	if step.has("standby"):
		standby_requested.emit(str(step.standby))
	if step.has("chat"):
		chat_requested.emit(str(step.chat))
	if step.has("phrase"):
		phrase_requested.emit(str(step.phrase))
	if step.has("confirm_draft"):
		confirm_requested.emit(bool(step.confirm_draft))
	if step.get("fire", false):
		fire_requested.emit()
	if step.has("cruise"):
		cruise_requested.emit(int(step.cruise))
	if step.has("service"):
		service_requested.emit(str(step.service))
	if step.has("contract"):
		contract_requested.emit(str(step.contract))
	if step.has("dock"):
		dock_requested.emit(str(step.dock))
	if step.has("seat"):
		var st: Dictionary = step.seat
		seat_requested.emit(str(st.action), str(st.seat))
	if step.has("ship"):
		select_ship_requested.emit(str(step.ship))
	if step.has("lobby_ready"):
		lobby_ready_requested.emit(bool(step.lobby_ready))
	if step.has("service_transfer"):
		service_transfer_requested.emit(step.service_transfer as Dictionary)
	if step.has("c2_order"):
		c2_order_requested.emit(step.c2_order as Dictionary)
	if step.has("c2_response"):
		var cr: Dictionary = step.c2_response
		var oid := str(cr.get("order_id", ""))
		if oid == "FIRST_PENDING":
			var pend_v: Variant = state.get("c2_pending_for_me", [])
			if pend_v is Array and not (pend_v as Array).is_empty():
				var first_v: Variant = (pend_v as Array)[0]
				if first_v is Dictionary:
					oid = str(first_v.get("order_id", ""))
		c2_response_requested.emit(oid, str(cr.get("decision", "ACCEPT")))
	if step.has("hail_reply"):
		var hr: Dictionary = step.hail_reply
		hail_reply_requested.emit(str(hr.get("hail_id", "ACTIVE")), str(hr.get("choice", "1")))
	if step.has("menu_action"):
		menu_action_requested.emit(step.menu_action as Dictionary)
	if step.has("panel_tab"):
		panel_tab_requested.emit(str(step.panel_tab))
	if step.has("key"):
		var event := InputEventKey.new()
		event.physical_keycode = _keycode(step.key)
		event.pressed = step.down
		event.shift_pressed = bool(step.get("shift", false))
		event.alt_pressed = bool(step.get("alt", false))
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


func _matches_max(state: Dictionary, expected: Dictionary) -> bool:
	for key in expected:
		var found := _lookup(state, str(key))
		if not found[0]:
			return false
		var actual: Variant = found[1]
		var wanted: Variant = expected[key]
		if not (actual is float or actual is int) or not (wanted is float or wanted is int):
			return false
		if actual - 1e-6 > wanted:
			return false
	return true


func _keycode(value: String) -> int:
	match value:
		"[", "BracketLeft": return KEY_BRACKETLEFT
		"]", "BracketRight": return KEY_BRACKETRIGHT
		"/", "Slash": return KEY_SLASH
	return OS.find_keycode_from_string(value)
