extends SceneTree

const HELM = preload("res://helm.tscn")
const OrbitalTransferPanel = preload("res://orbital_transfer_panel.gd")


func _initialize() -> void:
	call_deferred("_run")


func _wait_until(predicate: Callable, timeout_ms: int = 12000) -> bool:
	var deadline := Time.get_ticks_msec() + timeout_ms
	while Time.get_ticks_msec() < deadline:
		if predicate.call():
			return true
		await create_timer(0.05).timeout
	return false


func _run() -> void:
	var helm := HELM.instantiate()
	root.add_child(helm)
	var hud: MobilePuHud = helm._mobile_hud
	var panel: OrbitalTransferPanel = hud._workspace
	var pu_url := OS.get_environment("SSV3_TEST_PU_URL")
	var cap_tok := OS.get_environment("SSV3_TEST_PU_TOKEN")
	var inv_code := OS.get_environment("SSV3_TEST_INVITE_CODE")

	# 1. CONNECT tab: redeem an invite code directly without a pre-existing token!
	hud._select_page("CONNECT")
	hud._url_edit.text = pu_url
	hud._tok_edit.text = ""
	hud._ship_edit.text = ""
	hud._invite_edit.text = inv_code
	hud._callsign_edit.text = "Mobile Invite Pilot"
	hud._redeem_invite_btn.pressed.emit()

	var inv_ok := await _wait_until(func() -> bool:
		return (
			not hud._tok_edit.text.is_empty()
			and hud._ship_edit.text == "hesper_01"
			and helm._pu_client.active
			and not helm._pu_client.latest_raw_state.is_empty()
		)
	)
	if not inv_ok:
		push_error("Phase 6 CONNECT invite redeem failed: status=%s tok_empty=%s ship=%s" % [hud._connect_status.text, str(hud._tok_edit.text.is_empty()), hud._ship_edit.text])
		quit(1)
		return
	print("PHASE6_CONNECT_INVITE_OK: ship=", hud._ship_edit.text)

	# Switch to captain token for full Trade/Service/Career/Events/Mining parity verification
	hud._select_page("CONNECT")
	hud._tok_edit.text = cap_tok
	hud._ship_edit.text = "hesper_01"
	hud._root.find_child("ConnectPuButton", true, false).pressed.emit()
	var cap_ok := await _wait_until(func() -> bool:
		return helm._pu_client.active and not helm._pu_client.latest_raw_state.is_empty() and str(helm._pu_client.latest_raw_state.get("ship_id", "")) == "hesper_01"
	)
	if not cap_ok:
		push_error("Phase 6 captain reconnect failed")
		quit(1)
		return

	# 2. TRADE tab: verify matching return freight offer on PuActiveMissionCard & accept in 1 tap!
	hud._drawer_btns["TRADE"].pressed.emit()
	var ret_visible := await _wait_until(func() -> bool:
		return (
			panel._mission_return_row != null
			and panel._mission_return_row.visible
			and "Ceres Low" in panel._mission_return_lbl.text
		)
	)
	if not ret_visible:
		push_error("Phase 6 TRADE matching return offer did not appear: visible=%s text=%s" % [str(panel._mission_return_row.visible if panel._mission_return_row else false), panel._mission_return_lbl.text if panel._mission_return_lbl else "null"])
		quit(1)
		return
	panel._mission_return_btn.pressed.emit()
	var ret_acc := await _wait_until(func() -> bool:
		return panel._mission_badge_lbl != null and panel._mission_badge_lbl.text == "ACTIVE MISSION · FREIGHT CONTRACT"
	)
	if not ret_acc:
		push_error("Phase 6 TRADE return load accept failed: badge=%s" % [panel._mission_badge_lbl.text if panel._mission_badge_lbl else "null"])
		quit(1)
		return
	print("PHASE6_TRADE_RETURN_OK: ", panel._mission_title_lbl.text)

	# 3. SERVICE tab: Shipyard & Range Calculator toggle, editable hangar qty, refinery batch selector
	hud._drawer_btns["SERVICE"].pressed.emit()
	var svc_ok := await _wait_until(func() -> bool:
		return (
			panel._shipyard_toggle_btn != null
			and panel._shipyard_toggle_btn.is_visible_in_tree()
			and panel._hangar_qty_edit != null
			and panel._refinery_batches_opt != null
		)
	)
	if not svc_ok:
		push_error("Phase 6 SERVICE shipyard/hangar/refinery parity controls missing")
		quit(1)
		return
	panel._shipyard_toggle_btn.pressed.emit()
	if not panel._shipyard_visual_box.visible:
		push_error("Phase 6 SERVICE shipyard visual box did not open on toggle")
		quit(1)
		return
	panel._hangar_qty_edit.text = "250"
	if absf(panel._selected_hangar_qty_kg() - 250.0) > 0.01:
		push_error("Phase 6 SERVICE editable hangar qty mismatch: %f" % panel._selected_hangar_qty_kg())
		quit(1)
		return
	panel._refinery_batches_opt.select(1)
	panel._refinery_batches_opt.item_selected.emit(1)
	if panel._refinery_start_btn.text != "REFINE x2":
		push_error("Phase 6 SERVICE refinery batch label mismatch: %s" % panel._refinery_start_btn.text)
		quit(1)
		return
	print("PHASE6_SERVICE_SHIPYARD_OK: qty=250 batches=x2")

	# 4. CAREER tab: send 150 Cr to acc_pilot2 & inspect receipts label
	hud._drawer_btns["CAREER"].pressed.emit()
	var car_ready := await _wait_until(func() -> bool:
		return (
			panel._wallet_send_btn != null
			and panel._wallet_send_btn.is_visible_in_tree()
			and panel._receipts_lbl != null
			and panel._receipts_lbl.is_visible_in_tree()
		)
	)
	if not car_ready:
		push_error("Phase 6 CAREER wallet transfer & receipts controls not visible")
		quit(1)
		return
	panel._wallet_to_edit.text = "acc_pilot2"
	panel._wallet_amt_edit.text = "150"
	panel._wallet_memo_edit.text = "Phase 6 Mobile Pay"
	panel._wallet_send_btn.pressed.emit()
	var rec_ok := await _wait_until(func() -> bool:
		return panel._receipts_lbl != null and "Crew Payment" in panel._receipts_lbl.text
	)
	if not rec_ok:
		push_error("Phase 6 CAREER receipt did not update after wallet transfer: %s" % [panel._receipts_lbl.text if panel._receipts_lbl else "null"])
		quit(1)
		return
	print("PHASE6_CAREER_WALLET_OK: ", panel._receipts_lbl.text)

	# 5. EVENTS tab: pause Ambient Event Director directly from mobile toggle
	hud._drawer_btns["CRISES"].pressed.emit()
	var ev_ready := await _wait_until(func() -> bool:
		return panel._ambient_toggle_btn != null and panel._ambient_toggle_btn.is_visible_in_tree()
	)
	if not ev_ready:
		push_error("Phase 6 EVENTS ambient toggle button not visible")
		quit(1)
		return
	panel._ambient_toggle_btn.pressed.emit()
	var ev_paused := await _wait_until(func() -> bool:
		return (
			panel._ambient_events_lbl != null
			and "PAUSED" in panel._ambient_events_lbl.text
			and panel._ambient_toggle_btn.text == "RESUME EVENTS"
		)
	)
	if not ev_paused:
		push_error("Phase 6 EVENTS pause toggle did not update: %s" % [panel._ambient_events_lbl.text if panel._ambient_events_lbl else "null"])
		quit(1)
		return
	print("PHASE6_EVENTS_PAUSE_OK: ", panel._ambient_events_lbl.text)

	# 6. MINING tab: editable extraction qty + 1-tap Fly to asteroid rendezvous!
	hud._drawer_btns["MINING"].pressed.emit()
	var min_ready := await _wait_until(func() -> bool:
		return (
			hud._deposit_select != null
			and hud._deposit_select.item_count > 0
			and hud._fly_deposit_btn != null
			and not hud._fly_deposit_btn.disabled
		)
	)
	if not min_ready:
		push_error("Phase 6 MINING deposits or Fly button did not load")
		quit(1)
		return
	hud._extract_qty_edit.text = "120"
	hud._extract_qty_edit.text_changed.emit("120")
	if hud._extract_btn.text != "Extract 120 kg":
		push_error("Phase 6 MINING editable extract label mismatch: %s" % hud._extract_btn.text)
		quit(1)
		return
	hud._fly_deposit_btn.pressed.emit()
	var rdv_ok := await _wait_until(func() -> bool:
		var os_d: Variant = helm._pu_client.latest_raw_state.get("orbital_state", {})
		if not (os_d is Dictionary):
			return false
		var dv: Variant = (os_d as Dictionary).get("docked_station_id", null)
		return dv == null or str(dv).is_empty()
	)
	if not rdv_ok:
		push_error("Phase 6 MINING Fly to asteroid did not undock/engage rendezvous")
		quit(1)
		return
	print("PHASE6_MINING_RDV_OK: qty=120kg undocked_for_rendezvous=true")
	quit(0)
