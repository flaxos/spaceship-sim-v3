extends SceneTree
## Opens the normal Helm Main Menu, joins an isolated PU, then answers a live F2 hail.

const HelmScene = preload("res://helm.tscn")


func _initialize() -> void:
	_run.call_deferred()


func _wait_for(condition: Callable, timeout_ms: int = 10000) -> bool:
	var timeout := Time.get_ticks_msec() + timeout_ms
	while Time.get_ticks_msec() < timeout:
		if condition.call():
			return true
		await process_frame
	return false


func _button_by_text(parent: Node, label: String) -> Button:
	for child in parent.get_children():
		if child is Button and child.text == label:
			return child
		var match_button := _button_by_text(child, label)
		if match_button != null:
			return match_button
	return null


func _join_persistent_universe() -> Node:
	var helm := HelmScene.instantiate()
	root.add_child(helm)
	await process_frame
	var menu = helm._main_menu
	menu.select_tab("persistent")
	menu._pu_url_edit.text = OS.get_environment("PU_TEST_URL")
	menu._pu_tok_edit.text = OS.get_environment("PU_TEST_TOKEN")
	menu._pu_ship_edit.text = OS.get_environment("PU_TEST_SHIP")
	menu._pu_admin_token = ""
	var connect_button := _button_by_text(menu, "CONNECT PERSISTENT UNIVERSE")
	if connect_button == null or not connect_button.is_visible_in_tree():
		push_error("Persistent Universe Main Menu button is unavailable")
		return null
	connect_button.pressed.emit()
	if not await _wait_for(func() -> bool: return helm._pu_client.active and not helm._buffer.latest.is_empty()):
		push_error("Persistent Universe bridge failed to connect")
		return null
	return helm


func _press_key(code: Key, shift: bool = false) -> void:
	for pressed in [true, false]:
		var event := InputEventKey.new()
		event.keycode = code
		event.shift_pressed = shift
		event.pressed = pressed
		Input.parse_input_event(event)


func _run() -> void:
	var helm := await _join_persistent_universe()
	if helm == null:
		quit(1)
		return
	_press_key(KEY_F1)
	if not await _wait_for(func() -> bool: return helm._pu_context == "BRIDGE"):
		push_error("Native F1 failed to open the 3D bridge from Orbital View")
		quit(1)
		return
	_press_key(KEY_F2)
	var comms = helm._comms
	var hail_id := OS.get_environment("PU_TEST_HAIL")
	var choice := OS.get_environment("PU_TEST_CHOICE")
	if not await _wait_for(func() -> bool:
		return comms.is_visible_in_tree() and comms._active_hail_id == hail_id and choice in comms._active_choice_ids
	):
		push_error("Native F2 missing hail. Visible=%s, choices=%s" % [comms.is_visible_in_tree(), comms._active_choice_ids])
		quit(1)
		return
	comms._choice_btns[comms._active_choice_ids.find(choice)].pressed.emit()
	var outcome := OS.get_environment("PU_TEST_OUTCOME")
	if not await _wait_for(func() -> bool: return outcome in comms._log_lbl.text):
		push_error("Native F2 Comms failed to display the outcome of the live hail reply")
		quit(1)
		return
	print("PASS Main Menu join, native F2 reply and visible outcome · " + choice)
	helm.queue_free()
	quit(0)
