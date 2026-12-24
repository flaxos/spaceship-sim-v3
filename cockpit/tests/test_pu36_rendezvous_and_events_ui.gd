extends SceneTree
## Headless UI verification for PU-36: Remote ZeroTier Hosting, Orbital Rendezvous & Autonomous Ambient Event Director.

func _initialize() -> void:
	call_deferred("_run")


func _fail(msg: String) -> void:
	push_error("PU-36 UI TEST FAIL: " + msg)
	quit(1)


func _run() -> void:
	var pu_script := load("res://pu_client.gd")
	if pu_script == null:
		_fail("Failed to load pu_client.gd")
		return
	var pu: Node = pu_script.new()
	root.add_child(pu)
	for m in ["fetch_ambient_events", "request_rendezvous", "configure_ambient_events"]:
		if not pu.has_method(m):
			_fail("PuClient missing method: " + m)
			return

	var panel_script := load("res://orbital_transfer_panel.gd")
	if panel_script == null:
		_fail("Failed to load orbital_transfer_panel.gd")
		return
	var panel: Control = panel_script.new()
	panel.size = Vector2(1280, 760)
	root.add_child(panel)
	await process_frame

	var ev_lbl := panel.find_child("AmbientEventsLabel", true, false) as Label
	var ev_btn := panel.find_child("TriggerAmbientEventBtn", true, false) as Button
	if ev_lbl == null or ev_btn == null:
		_fail("Missing PU-36 AmbientEventsLabel or TriggerAmbientEventBtn in OrbitalTransferPanel")
		return

	var fired: Array = []
	panel.ambient_events_action_requested.connect(func(p: Dictionary) -> void: fired.append(p))

	panel.set_orbital_snapshot({
		"ship_id": "hesper_01",
		"docked_station_id": "ceres_low_depot",
		"orbital_state": {"docked_station_id": "ceres_low_depot", "primary_body_id": "ceres"},
		"ambient_events": {
			"ok": true,
			"enabled": true,
			"cadence_s": 900.0,
			"total_triggered": 2,
			"events": [{"kind": "DISTRESS_BEACON", "title": "Orbital Distress Beacon", "summary": "SOS received"}],
		},
	})
	await process_frame

	if not ev_lbl.text.contains("ACTIVE") or not ev_lbl.text.contains("Orbital Distress Beacon"):
		_fail("AmbientEventsLabel did not render ambient event state: " + ev_lbl.text)
		return

	ev_btn.pressed.emit()
	if fired.size() != 1 or not bool((fired[0] as Dictionary).get("trigger_now", false)):
		_fail("TriggerAmbientEventBtn did not emit ambient_events_action_requested trigger_now")
		return

	for sc in [1.0, 1.45]:
		panel.apply_scale(sc)
		await process_frame
		if panel.size.x > 1282.0:
			_fail("Panel overflow at scale %.2f" % sc)
			return

	print("PU-36 RENDEZVOUS & AMBIENT EVENTS UI TEST PASS (methods, event readout, trigger signal & 1.0x/1.45x scaling)")
	quit(0)
