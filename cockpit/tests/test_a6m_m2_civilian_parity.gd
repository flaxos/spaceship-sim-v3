extends SceneTree
## A6M M2/M3 real-touch civilian parity, role RBAC, reconnect & multi-device-size test.
## Drives real InputEventScreenTouch / InputEventScreenDrag against normal helm.tscn (--mobile-ui 1).

const OrbitalTransferPanel = preload("res://orbital_transfer_panel.gd")

var _failures := 0


func _initialize() -> void:
	call_deferred("_run")


func _check(condition: bool, label: String) -> bool:
	if not condition:
		_failures += 1
		push_error("A6M_M2: " + label)
		print("A6M_M2_FAIL: " + label)
	return condition


func _until(predicate: Callable, limit_ms := 9000) -> bool:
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
	if not _check(control != null and control.is_visible_in_tree(), "visible target " + (str(control.name) if control != null else "null")):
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
	if not _check(control != null and control.is_visible_in_tree(), "visible scroll target " + (str(control.name) if control != null else "null")):
		return
	var sb := scroll.get_v_scroll_bar()
	for step in range(18):
		await process_frame
		var mid := _at(control)
		var top := _at(scroll, Vector2(0.5, 0.0)).y
		var bottom := _at(scroll, Vector2(0.5, 1.0)).y
		var at_top := scroll.scroll_vertical <= 1
		var at_bot := sb == null or scroll.scroll_vertical >= int(sb.max_value - sb.page) - 2
		var comfortable := mid.y > top + 12.0 and mid.y < bottom - 12.0
		var clamped_ok := (mid.y > top + 2.0 and mid.y < bottom - 2.0) and ((mid.y <= top + 12.0 and at_top) or (mid.y >= bottom - 12.0 and at_bot))
		if comfortable or clamped_ok:
			await _tap(control)
			return
		var down := mid.y >= bottom - 12.0
		var prev_v := scroll.scroll_vertical
		var x_frac := 0.50 if (step % 2 == 0) else 0.78
		await _swipe(scroll, Vector2(x_frac, 0.72 if down else 0.28), Vector2(x_frac, 0.30 if down else 0.70))
		await process_frame
		if scroll.scroll_vertical == prev_v and sb != null and sb.is_visible_in_tree():
			await _swipe(sb, Vector2(0.5, 0.25 if down else 0.75), Vector2(0.5, 0.75 if down else 0.25))
			await process_frame
	_check(false, "scroll exposes %s (mid=%s top=%.1f bot=%.1f sv=%d max=%s)" % [
		str(control.name), str(_at(control)), _at(scroll, Vector2(0.5, 0.0)).y, _at(scroll, Vector2(0.5, 1.0)).y,
		scroll.scroll_vertical, str(scroll.get_v_scroll_bar().max_value)])


func _open_page_by_touch(hud: MobilePuHud, deck: String) -> void:
	if deck == "" or deck == "ORBITAL":
		await _tap(hud._drawer_btns[deck])
		return
	await _tap(hud._pages_btn)
	await process_frame
	var target: Button = hud._drawer_btns[deck]
	if target.get_global_rect().end.y > hud._page_picker.get_global_rect().end.y:
		await _swipe(hud._page_picker, Vector2(0.5, 0.82), Vector2(0.5, 0.18))
		await process_frame
	await _tap(target)
	await process_frame
	_check(hud._open_drawer == deck, "opened page " + deck)


func _run() -> void:
	root.size = Vector2i(844, 390)
	root.content_scale_size = Vector2i(844, 390)
	root.content_scale_mode = Window.CONTENT_SCALE_MODE_CANVAS_ITEMS
	root.content_scale_aspect = Window.CONTENT_SCALE_ASPECT_EXPAND
	Input.emulate_touch_from_mouse = true
	change_scene_to_file(ProjectSettings.get_setting("application/run/main_scene"))
	await process_frame
	await process_frame

	var helm := current_scene
	var hud: MobilePuHud = helm._mobile_hud
	var panel: OrbitalTransferPanel = hud._workspace
	var client: Node = helm._pu_client
	var pu_url := OS.get_environment("SSV3_TEST_PU_URL")
	var cap_tok := OS.get_environment("SSV3_TEST_CAP_TOKEN")
	var obs_tok := OS.get_environment("SSV3_TEST_OBS_TOKEN")

	# 1. Connect screen token SHOW/HIDE toggle & real touch sign-in as CAPTAIN
	_check(hud._open_drawer == "CONNECT", "normal launch opens Connect")
	hud._url_edit.text = pu_url
	hud._tok_edit.text = cap_tok
	hud._ship_edit.text = "hesper_01"
	_check(hud._tok_edit.secret, "token starts masked")
	await _tap(hud._tok_toggle_btn)
	_check(not hud._tok_edit.secret and hud._tok_toggle_btn.text == "Hide", "Show button unmasks token by touch")
	await _tap(hud._tok_toggle_btn)
	_check(hud._tok_edit.secret and hud._tok_toggle_btn.text == "Show", "Hide button remasks token by touch")

	var connect_scroll: ScrollContainer = hud._connect_modal.get_child(0)
	await _tap_in_scroll(hud._root.find_child("ConnectPuButton", true, false) as Control, connect_scroll)
	if not _check(await _until(func() -> bool:
		return client.is_ws_subscribed() and client.is_online_fresh() and not client.latest_fleet_ops.is_empty() and not client.latest_comms.is_empty()
	), "Captain connected and synced PU state"):
		quit(1)
		return

	# Check touch tuning persistence round-trip
	hud._sensitivity.select(2)
	hud._deadzone.select(1)
	hud._save_touch_tuning()
	var cfg := hud.load_mobile_config()
	_check(int(cfg.get("touch_gain_idx", -1)) == 2 and int(cfg.get("touch_deadzone_idx", -1)) == 1, "touch gain and deadzone persist to config")

	# Check narrow + standard device layouts & Pages picker UAT/Sound touch buttons
	for dims in [Vector2i(720, 360), Vector2i(844, 390), Vector2i(915, 412)]:
		root.size = dims
		hud.set_safe_inset_override(48, 8, 24, 14)
		await process_frame
		var btns := hud.get_thumb_buttons()
		var ov := false
		for i in range(btns.size()):
			var ri := btns[i].get_global_rect()
			if ri.size.x < 44.0 or ri.size.y < 44.0:
				ov = true
			for j in range(i + 1, btns.size()):
				if ri.grow(-0.5).intersects(btns[j].get_global_rect().grow(-0.5)):
					ov = true
		_check(not ov, "thumb buttons >=44px and non-overlapping at %s" % str(dims))
	root.size = Vector2i(844, 390)
	hud.set_safe_inset_override(48, 8, 24, 14)
	await process_frame

	# Check Cockpit incoming hail notice
	_check("Incoming hail" in hud._voyage_lbl.text, "Cockpit voyage status announces incoming hail: " + hud._voyage_lbl.text)
	# Verify UAT Feedback & Sound toggle in Pages picker >= 44px
	await _tap(hud._pages_btn)
	await process_frame
	var uat_btn := hud._page_picker.find_child("MobileUatFeedbackBtn", true, false) as Button
	var snd_btn := hud._page_picker.find_child("MobileSoundToggleBtn", true, false) as Button
	_check(uat_btn != null and uat_btn.size.y >= 44.0, "Pages picker exposes Report Bug / UAT >=44px")
	_check(snd_btn != null and snd_btn.size.y >= 44.0, "Pages picker exposes Sound toggle >=44px")
	await _tap(hud._drawer_btns[""])

	# 2. VOYAGE: Standing Orders (MAX TEMP) via touch + admin clock buttons hidden for non-admin
	await _open_page_by_touch(hud, "VOYAGE")
	for rv in panel._rate_btns:
		_check(not panel._rate_btns[rv].visible, "non-admin mobile hides admin clock button %s" % str(rv))
	var max_t_btn: Button = panel._max_temp_btn
	var before_temp_txt := max_t_btn.text
	await _tap_in_scroll(max_t_btn, panel._mobile_scroll)
	_check(await _until(func() -> bool: return max_t_btn.text != before_temp_txt), "Standing Orders MAX TEMP updated via touch (%s -> %s)" % [before_temp_txt, max_t_btn.text])
	print("A6M_M2_STANDING_TEMP=", max_t_btn.text)

	# 3. CRISES / Events & Comms: reply to interactive hail + decode black box + valid cadence options
	await _open_page_by_touch(hud, "CRISES")
	_check(await _until(func() -> bool: return panel._comms_choice_btns[0].is_visible_in_tree()), "Comms deck displays incoming interactive hail choice")
	_check(panel._comms_choice_btns[0].size.y >= 44.0, "Hail choice button >= 44px")
	await _tap_in_scroll(panel._comms_choice_btns[0], panel._mobile_scroll)
	_check(await _until(func() -> bool: return not panel._comms_choice_btns[0].is_visible_in_tree()), "Interactive hail answered via touch")
	_check(await _until(func() -> bool: return panel._comms_decode_btn.is_visible_in_tree()), "Black-box decode button visible while docked")
	await _tap_in_scroll(panel._comms_decode_btn, panel._mobile_scroll)
	_check(await _until(func() -> bool: return not panel._comms_decode_btn.is_visible_in_tree()), "Black box decoded via touch")
	# Validate ambient cadence options all within server bounds [120, 7200]
	for idx in range(panel._ambient_cadence_opt.item_count):
		var cid_val: int = int(panel._ambient_cadence_opt.get_item_id(idx))
		_check(cid_val >= 120 and cid_val <= 7200, "Ambient cadence option %d within server bounds" % cid_val)
	_check(panel._crisis_kind_opt != null and panel._crisis_kind_opt.item_count >= 5, "Crisis kind selector available on Events deck")
	print("A6M_M2_COMMS_OK=true")

	# 4. SERVICE: hull_overhaul option + RAD TREATMENT + POST ESCORT via touch
	await _open_page_by_touch(hud, "SERVICE")
	var has_hull_oh := false
	for idx in range(panel._crew_sub_opt.item_count):
		if str(panel._crew_sub_opt.get_item_metadata(idx)) == "hull_overhaul":
			has_hull_oh = true
	_check(has_hull_oh, "Crew overhaul dropdown includes hull_overhaul")
	_check(panel._tender_offload_btn != null and panel._tender_offload_btn.size.y >= 44.0, "Tender offload button present >=44px")
	_check(await _until(func() -> bool: return panel._rad_decon_btn != null and not panel._rad_decon_btn.disabled), "RAD TREATMENT enabled for irradiated crew")
	await _tap_in_scroll(panel._rad_decon_btn, panel._mobile_scroll)
	_check(await _until(func() -> bool:
		var env_d: Dictionary = client.latest_fleet_ops.get("environment", {}) if client.latest_fleet_ops is Dictionary else {}
		return float(env_d.get("radiation_dose_msv", 999.0)) < 50.0
	), "RAD TREATMENT reduced radiation dose via touch (env=%s status=%s)" % [str(client.latest_fleet_ops.get("environment", {})), hud._page_status.text])
	# Select POST ESCORT in Fleet Ops dropdown and tap primary button
	var post_idx := -1
	for i in range(panel._fleet_ops_items.size()):
		var p: Dictionary = panel._fleet_ops_items[i].get("payload", {})
		if str(p.get("action", "")) == "post_escort":
			post_idx = i
			break
	if _check(post_idx >= 0, "Fleet Ops dropdown offers POST ESCORT"):
		panel._fleet_ops_opt.select(post_idx)
		panel._sync_fleet_ops_buttons()
		await _tap_in_scroll(panel._fleet_ops_primary_btn, panel._mobile_scroll)
		_check(await _until(func() -> bool:
			for ev in Array(client.latest_fleet_ops.get("escorts", [])):
				if ev is Dictionary and str((ev as Dictionary).get("convoy_ship_id", "")) == "hesper_01":
					return true
			return false
		), "POST ESCORT created escrowed convoy escort via touch")
	print("A6M_M2_SERVICE_OK=true")

	# 5. TRADE: Hub Bulletin + Custom Spot Market qty (75 kg) via touch
	await _open_page_by_touch(hud, "TRADE")
	_check(panel._mobile_hub_bulletin_lbl != null and panel._mobile_hub_bulletin_lbl.is_visible_in_tree(), "Trade shows Hub Bulletin")
	await _tap_in_scroll(panel._spot_toggle_btn, panel._mobile_scroll)
	_check(panel._spot_trade_box.visible, "Spot Market opened by touch")
	panel._spot_qty_edit.text = "75"
	panel._spot_qty_edit.text_changed.emit("75")
	_check(panel._buy_spot_btn.text == "BUY 75 kg", "Spot Market BUY label reflects custom 75 kg qty")
	var before_cargo := float(client.latest_raw_state.get("cargo_summary", {}).get("cargo_mass_kg", 0.0))
	await _tap_in_scroll(panel._buy_spot_btn, panel._mobile_scroll)
	_check(await _until(func() -> bool:
		var now_kg := float(client.latest_raw_state.get("cargo_summary", {}).get("cargo_mass_kg", 0.0))
		var xfers: Array = Array(client.latest_raw_state.get("cargo_summary", {}).get("active_transfers", []))
		return now_kg > before_cargo + 1.0 or not xfers.is_empty()
	), "Spot Market BUY 75 kg initiated real server transfer via touch")
	print("A6M_M2_TRADE_OK=true")

	# 6. CAREER: Custom initial capital company founding + Charter wrapping
	await _open_page_by_touch(hud, "CAREER")
	panel._co_name_edit.text = "Belt Touch Co"
	panel._co_cap_edit.text = "1800"
	panel._co_cap_edit.text_changed.emit("1800")
	_check(panel._co_found_btn.text == "FOUND COMPANY (1800 Cr)", "Company button reflects custom 1800 Cr capital")
	await _tap_in_scroll(panel._co_found_btn, panel._mobile_scroll)
	_check(await _until(func() -> bool:
		return not client.latest_companies.is_empty() and str((client.latest_companies[0] as Dictionary).get("name", "")) == "Belt Touch Co"
	), "Founded Belt Touch Co (1800 Cr) via touch")
	var ch_row: Control = panel._charter_mode_opt.get_parent() as Control
	_check(ch_row.size.x <= hud.get_drawer_rect().size.x + 2.0, "Charter HFlowContainer fits mobile drawer width")
	print("A6M_M2_CAREER_OK=true")

	# 7. Stream Reconnect via touch (new mobile session, no inherited Helm lock)
	await _open_page_by_touch(hud, "CONNECT")
	var old_sess: String = client.session_id()
	await _tap_in_scroll(hud._reconnect_btn, connect_scroll)
	_check(await _until(func() -> bool:
		return client.is_ws_subscribed() and client.is_online_fresh() and client.session_id() != old_sess
	), "Reconnect button established fresh mobile stream session")
	_check(not client.is_helm_holder() and not hud._flight_mode, "Reconnect did not inherit Helm lock or touch flight")
	print("A6M_M2_RECONNECT_OK=true")

	# 8. OBSERVER RBAC role gating via touch
	await _open_page_by_touch(hud, "CONNECT")
	hud._tok_edit.text = obs_tok
	hud._ship_edit.text = "hesper_01"
	await _tap_in_scroll(hud._root.find_child("ConnectPuButton", true, false) as Control, connect_scroll)
	if _check(await _until(func() -> bool:
		return client.is_ws_subscribed() and client.is_online_fresh() and not bool(hud._last_orbital.get("can_command_ship", true))
	), "Observer connected and detected read-only role"):
		_check("Observer" in hud._voyage_lbl.text, "Cockpit displays Observer read-only status")
		_check(hud._helm_btn.disabled and hud._helm_btn.text == "View only", "Observer Helm button disabled as View only")
		_check(hud._undock_btn.disabled and hud._dock_btn.disabled and hud._flight_btn.disabled, "Observer flight controls disabled")
		_check((hud._thumb_by_id["hard_cut"] as Button).disabled and (hud._thumb_by_id["fire"] as Button).disabled, "Observer tactical/cut controls disabled")
		await _open_page_by_touch(hud, "TRADE")
		_check(panel._accept_ctr_btn.disabled and panel._buy_spot_btn.disabled, "Observer Trade write controls disabled")
		await _open_page_by_touch(hud, "SERVICE")
		_check(panel._refuel_btn.disabled and panel._crew_overhaul_btn.disabled, "Observer Service write controls disabled")
		print("A6M_M2_OBSERVER_RBAC_OK=true")

	print("A6M_M2_PARITY failures=", _failures)
	quit(1 if _failures else 0)
