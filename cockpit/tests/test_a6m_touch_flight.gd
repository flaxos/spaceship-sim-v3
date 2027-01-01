extends SceneTree
## Dispatch touch through Godot's platform input queue against the project's Helm entry scene.

var _failures := 0


func _initialize() -> void:
	call_deferred("_run")


func _check(condition: bool, label: String) -> bool:
	if not condition:
		_failures += 1
		push_error("A6M: " + label)
	return condition


func _until(predicate: Callable, limit_ms := 4500) -> bool:
	var end := Time.get_ticks_msec() + limit_ms
	while not predicate.call() and Time.get_ticks_msec() < end:
		await create_timer(0.05).timeout
	return predicate.call()


func _at(control: Control, fraction := Vector2(0.5, 0.5)) -> Vector2:
	return root.get_final_transform() * (control.get_global_transform_with_canvas() * (control.size * fraction))


func _touch(position: Vector2, down: bool, index := 0, canceled := false) -> void:
	var event := InputEventScreenTouch.new()
	event.index = index
	event.position = position
	event.pressed = down
	event.canceled = canceled
	Input.parse_input_event(event)
	Input.flush_buffered_events()


func _drag(start: Vector2, end: Vector2, index := 0) -> void:
	var event := InputEventScreenDrag.new()
	event.index = index
	event.position = end
	event.relative = end - start
	event.screen_relative = event.relative
	Input.parse_input_event(event)
	Input.flush_buffered_events()


func _tap(control: Control, index := 0) -> void:
	if not _check(control.is_visible_in_tree(), "visible target " + str(control.name)):
		return
	var position := _at(control)
	_touch(position, true, index)
	await process_frame
	_touch(position, false, index)
	await process_frame
	await process_frame


func _swipe(control: Control, from: Vector2, to: Vector2) -> void:
	var start := _at(control, from)
	var end := _at(control, to)
	_touch(start, true)
	await process_frame
	for step in range(1, 5):
		_drag(start.lerp(end, (step - 1) / 4.0), start.lerp(end, step / 4.0))
		await process_frame
	_touch(end, false)
	await process_frame


func _tap_in_scroll(control: Control, scroll: ScrollContainer) -> void:
	for _step in range(8):
		var mid := _at(control)
		var top := _at(scroll, Vector2(0.5, 0.0)).y
		var bottom := _at(scroll, Vector2(0.5, 1.0)).y
		if mid.y > top + 4.0 and mid.y < bottom - 4.0:
			await _tap(control)
			return
		var down := mid.y > bottom
		await _swipe(scroll, Vector2(0.96, 0.8 if down else 0.2), Vector2(0.96, 0.2 if down else 0.8))
	_check(false, "scroll exposes " + str(control.name))


func _test_route(helm: Node, hud: MobilePuHud) -> void:
	var panel := hud._workspace
	await _tap(hud._drawer_btns["ORBITAL"])
	await _tap(panel._mobile_station_select)
	var popup := panel._mobile_station_select.get_popup()
	if not _check(popup.visible, "station picker opens by touch"):
		return
	var point := root.get_final_transform() * (Vector2(popup.position) + Vector2(24, 17))
	_touch(point, true)
	await process_frame
	_touch(point, false)
	await process_frame
	if not _check(not popup.visible and panel.selected_station_id() == "ceres_high_depot", "touch selects Ceres High from the station list"):
		return
	await _tap(panel.find_child("MobilePlanRouteButton", true, false))
	await _tap_in_scroll(panel._plot_btn, panel._mobile_scroll)
	if not _check(await _until(func() -> bool: return not panel._candidates.is_empty()), "touch computes live route candidates"):
		return
	await _tap_in_scroll(panel._approve_btn, panel._mobile_scroll)
	var client: Node = helm._pu_client
	_check(await _until(func() -> bool:
		var plan: Variant = client.latest_raw_state.get("active_plan")
		return plan is Dictionary and plan.get("dest_station_id", "") == "ceres_high_depot"
	), "PU confirms approved route to the selected station")
	helm.notification(Node.NOTIFICATION_WM_GO_BACK_REQUEST)
	_check(hud._open_drawer.is_empty(), "Back leaves Voyage for Cockpit")
	print("A6M_TOUCH_ROUTE destination=", panel.selected_station_id())


func _run() -> void:
	root.content_scale_size = Vector2i(844, 390)
	root.content_scale_mode = Window.CONTENT_SCALE_MODE_CANVAS_ITEMS
	root.content_scale_aspect = Window.CONTENT_SCALE_ASPECT_EXPAND
	Input.emulate_touch_from_mouse = true # Report a touchscreen to host ScrollContainers.
	change_scene_to_file(ProjectSettings.get_setting("application/run/main_scene"))
	await process_frame
	await process_frame
	var helm := current_scene
	var hud: MobilePuHud = helm._mobile_hud
	var panel := hud._workspace
	var client: Node = helm._pu_client
	if not _check(hud._open_drawer == "CONNECT", "normal launch opens Connect"):
		quit(1)
		return
	hud._url_edit.text = OS.get_environment("SSV3_TEST_PU_URL")
	hud._tok_edit.text = OS.get_environment("SSV3_TEST_PU_TOKEN")
	await _swipe(hud._connect_modal, Vector2(0.5, 0.85), Vector2(0.5, 0.15))
	await _tap(hud._root.find_child("ConnectPuButton", true, false))
	if not _check(await _until(func() -> bool: return client.is_ws_subscribed() and client.is_online_fresh()), "Connect tap joined isolated PU"):
		quit(1)
		return
	for requested_size in [Vector2i(844, 390), Vector2i(915, 412)]:
		root.size = requested_size
		hud.set_safe_inset_override(62, 10, 25, 16)
		await process_frame
		await _tap(hud._drawer_btns["ORBITAL"])
		_check(panel._map_canvas.is_visible_in_tree() and panel._map_canvas.size.y >= 160, "visible full-width Orbital")
		_check(await _until(func() -> bool: return panel._mobile_station_select.item_count > 1), "accessible live station choices")
		_check(not panel._state.get("catalogue", {}).is_empty(), "Orbital shows the joined PU catalogue")
		var map := panel._map_canvas
		var left := _at(map, Vector2(0.35, 0.6))
		var right := _at(map, Vector2(0.65, 0.6))
		var zoom := panel._map_zoom
		_touch(left, true)
		_touch(right, true, 1)
		_drag(right, right + Vector2(55, 0), 1)
		_touch(right + Vector2(55, 0), false, 1)
		_touch(left, false)
		_check(panel._map_zoom > zoom, "pinch zooms the map")
		var previous_pan := panel._map_pan_px
		await _swipe(map, Vector2(0.5, 0.65), Vector2(0.67, 0.72))
		_check(panel._map_pan_px.distance_to(previous_pan) > 12, "drag pans the map")
		await _tap(panel.find_child("MobilePlanRouteButton", true, false))
		_check(hud._open_drawer == "VOYAGE", "Orbital opens the shared route planner")
		helm.notification(Node.NOTIFICATION_WM_GO_BACK_REQUEST)
		_check(hud._open_drawer.is_empty(), "Android Back returns to Cockpit")
		for deck in ["VOYAGE", "TRADE", "MINING", "SERVICE", "CAREER", "CRISES", "CONNECT"]:
			await _tap(hud._pages_btn)
			var target: Button = hud._drawer_btns[deck]
			if target.get_global_rect().end.y > hud._page_picker.get_global_rect().end.y:
				await _swipe(hud._page_picker, Vector2(0.5, 0.83), Vector2(0.5, 0.17))
			await _tap(target)
			_check(hud._open_drawer == deck, "touch opens %s at %s" % [deck, requested_size])
			if deck == "CONNECT":
				hud.set_safe_inset_override(62, 10, 25, 136)
				await process_frame
				await process_frame
				var connect_scroll: ScrollContainer = hud._connect_modal.get_child(0)
				var scrollbar := connect_scroll.get_v_scroll_bar()
				_check(scrollbar.is_visible_in_tree() and scrollbar.max_value > scrollbar.page, "Connect can scroll at keyboard height")
				await _swipe(scrollbar, Vector2(0.5, 0.18), Vector2(0.5, 0.83))
				_check(connect_scroll.scroll_vertical > 0 and hud._connect_modal.get_global_rect().end.y <= root.get_visible_rect().size.y - 136,
					"Connect scrolls above a simulated keyboard inset (%d, %s)" % [connect_scroll.scroll_vertical, hud._connect_modal.get_global_rect()])
				hud.set_safe_inset_override(62, 10, 25, 16)
			await _tap(hud._drawer_btns[""])
		print("A6M_TOUCH_NAV ", requested_size, " logical=", root.get_visible_rect().size)
	# Camera drag is real input and leaves the ship demand at zero before claim.
	var yaw: float = helm._view.orbit_yaw
	var camera := Vector2(root.size) * Vector2(0.53, 0.47)
	_touch(camera, true)
	_drag(camera, camera + Vector2(45, 15))
	_touch(camera + Vector2(45, 15), false)
	_check(absf(helm._view.orbit_yaw - yaw) > 0.001 and hud.touch_demand().throttle == 0.0, "camera mode leaves ship neutral")
	await _tap(hud._flight_btn)
	_check(not hud._flight_mode, "unclaimed Helm cannot enable touch flight")
	await _tap(hud._helm_btn)
	if not _check(await _until(func() -> bool: return client.is_helm_holder()), "claim Helm through touch"):
		quit(1)
		return
	await _tap(hud._helm_btn)
	if not _check(await _until(func() -> bool: return client.is_armed()), "arm Helm through touch"):
		quit(1)
		return
	await _until(func() -> bool: return not hud._undock_btn.disabled)
	await _tap(hud._undock_btn)
	if not _check(await _until(func() -> bool: return not hud._is_docked()), "touch undocks on PU"):
		quit(1)
		return
	await _until(func() -> bool: return not hud._flight_btn.disabled)
	await _tap(hud._flight_btn)
	_check(hud._flight_mode, "armed captain explicitly enables touch flight")
	var orient := _at(hud._pads[0])
	var strafe := _at(hud._pads[1])
	var thrust := _at(hud._pads[2])
	yaw = helm._view.orbit_yaw
	_touch(orient, true)
	_drag(orient, orient + Vector2(24, -12))
	_touch(strafe, true, 1)
	_drag(strafe, strafe + Vector2(25, 0), 1)
	_touch(thrust, true, 2)
	_drag(thrust, thrust - Vector2(0, 18), 2)
	var demand := hud.touch_demand()
	_check(demand.throttle > 0.05 and absf(demand.rate[2]) > 0.05 and absf(demand.translation[1]) > 0.05, "three touches independently drive rate, translation and throttle")
	_check(await _until(func() -> bool: return (
		float(helm._buffer.latest.get("delivered", 0.0)) > 0.01
		and absf(float(helm._buffer.latest.get("omega_body_rad_s", [0, 0, 0])[2])) > 0.002
	)), "PU confirms actual thrust and rotation")
	_check(is_equal_approx(yaw, helm._view.orbit_yaw), "flight pad drags leave camera alone")
	_touch(thrust, false, 2)
	_check(hud.touch_demand().throttle == 0.0 and hud.touch_demand().rate != [0.0, 0.0, 0.0], "lifting thrust finger preserves independent rotation")
	_touch(orient, false, 0, true)
	_touch(strafe, false, 1)
	_check(not hud._flight_mode and hud.touch_demand().translation == [0.0, 0.0, 0.0], "cancel clears all pads")
	_check(await _until(func() -> bool: return float(helm._buffer.latest.get("requested", 1.0)) == 0.0), "PU reports zero demand after cancellation")
	await _tap(hud._flight_btn)
	_touch(thrust, true, 1)
	_drag(thrust, thrust - Vector2(0, 18), 1)
	await _tap(hud._drawer_btns["ORBITAL"])
	_touch(thrust, false, 1)
	_check(hud._open_drawer == "ORBITAL" and not hud._flight_mode and hud.touch_demand().throttle == 0.0, "opening Orbital while holding thrust neutralizes it")
	await _tap(hud._drawer_btns[""])
	await _tap(hud._flight_btn)
	_touch(thrust, true)
	_drag(thrust, thrust - Vector2(0, 18))
	helm.notification(Node.NOTIFICATION_APPLICATION_PAUSED)
	_touch(thrust, false)
	_check(not hud._flight_mode, "background clears held input")
	_check(await _until(func() -> bool: return not client.is_armed()), "server confirms disarmed after background")
	# Headless has no real window focus to restore.
	root.focus_entered.emit()
	await _tap(hud._release_btn)
	_check(await _until(func() -> bool: return not client.is_helm_holder()), "explicit Release returns Helm authority")
	await _test_route(helm, hud)
	print("A6M_TOUCH_FLIGHT failures=", _failures)
	quit(1 if _failures else 0)
