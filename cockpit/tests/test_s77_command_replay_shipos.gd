extends SceneTree
## Sprint 77 Headless Godot Verification Suite:
## Native CommandPanel combat telemetry & labels, ShipOS combat backup row, and Replay Studio combat bookmarks.

const CommandPanel = preload("res://command_panel.gd")
const ShipOSPanel = preload("res://shipos_panel.gd")
const ReplayTheatre = preload("res://replay_theatre.gd")
const FlightView = preload("res://flight_view.gd")

var _passed := 0
var _failed := 0


func _check(cond: bool, msg: String) -> void:
	if cond:
		_passed += 1
		print("[PASS] ", msg)
	else:
		_failed += 1
		push_error("[FAIL] " + msg)
		print("[FAIL] ", msg)


func _init() -> void:
	call_deferred("_run")


func _run() -> void:
	# 1. Native CommandPanel: Live Combat Strip, ReadoutLabels & Wire-Preserving C2
	var cp := CommandPanel.new()
	root.add_child(cp)
	await process_frame

	var c2_box := {"payload": {}}
	cp.c2_order_requested.connect(func(p: Dictionary) -> void: c2_box["payload"] = p)
	cp.update_state({
		"held_seats": ["command"],
		"seat_owners": {"helm": "s1", "engineering": null, "ops": "s2", "command": "s3"},
		"alert_condition": "RED",
		"dc_priority_deck": "drive_bay",
		"iff_mode": "COALITION",
		"pdc_mode": "BOTH",
		"pd_ammo": 740,
		"fire_control": {"state": "LOCKED", "target_id": "corsair_raider", "progress": 1.0},
		"threats": [
			{"id": "salvo_1", "kind": "torpedo", "tti_s": 3.4},
			{"id": "salvo_2", "kind": "missile", "tti_s": 5.8},
		],
		"datalink_allies": {"morrigan_a": {"link_mode": "OPTICAL_LASER", "position_m": [200.0, 0.0, 0.0]}},
		"watch_officers": {
			"helm": {"enabled": false, "active": false, "doctrine": "CONSERVATIVE"},
			"engineering": {"enabled": true, "active": true, "doctrine": "CONSERVATIVE", "last_action": "COOL"},
		},
	})
	_check(cp._combat_lbl != null and "Corsair Raider" in cp._combat_lbl.text and "SOLID" in cp._combat_lbl.text,
		"CommandPanel combat strip displays solid fire-control lock and clean target name")
	_check("INCOMING 2 (3.4s)" in cp._combat_lbl.text and "PDC BOTH (740)" in cp._combat_lbl.text,
		"CommandPanel combat strip displays incoming threat count, shortest TTI, and PDC readiness")
	_check("Vanguard" in cp._c2_ally_btn.text,
		"CommandPanel C2 ally button uses ReadoutLabels display name (got: %s)" % cp._c2_ally_btn.text)
	_check("DRIVE BAY" in cp._alert_lbl.text,
		"CommandPanel formats DC priority deck cleanly without underscore")
	cp._c2_btns["WAYPOINT"].pressed.emit()
	_check(str(c2_box["payload"].get("target_ship", "")) == "morrigan_a",
		"CommandPanel preserves exact wire target_ship ID on c2_order_requested")
	_check(cp.size.x <= 736.0 and cp.size.y <= 440.0,
		"CommandPanel stays within compact glass drawer budget (actual: %s)" % str(cp.size))
	cp.queue_free()

	# 2. Native ShipOSPanel: Combat Backup Shortcuts
	var sp := ShipOSPanel.new()
	root.add_child(sp)
	await process_frame
	var cmds_box := {"list": []}
	sp.command_submitted.connect(func(c: String) -> void: (cmds_box["list"] as Array).append(c))
	var found_combat := {}
	for node in sp.find_children("*", "Button", true, false):
		var b := node as Button
		if b.text in ["LOCK TGT", "SALVO x2", "PDC BURST", "PDC AUTO", "LAUNCH CM"]:
			found_combat[b.text] = b
			b.pressed.emit()
	_check(found_combat.size() == 5, "ShipOSPanel exposes all 5 combat backup quick-buttons")
	var emitted: Array = cmds_box["list"]
	_check("lock" in emitted and "salvo 2" in emitted and "pdcburst" in emitted and "pdc both" in emitted and "chaff" in emitted,
		"ShipOSPanel combat quick-buttons emit exact ShipOS combat verbs")
	_check(sp.size.x <= 600.0 and sp.size.y <= 340.0,
		"ShipOSPanel stays compact inside 1280x760 dock budget (actual: %s)" % str(sp.size))
	sp.queue_free()

	# 3. ReplayTheatre: Sprint 75 Combat Bookmarks & Clean Labels
	var fv := FlightView.new()
	root.add_child(fv)
	var rt := ReplayTheatre.new()
	rt.bind_view(fv)
	root.add_child(rt)
	await process_frame

	var trace_p := ProjectSettings.globalize_path("user://test_s77_combat_replay.jsonl")
	var tf := FileAccess.open(trace_p, FileAccess.WRITE)
	var frames := [
		{"tick": 60, "reasons": ["lock_acquired"], "events": []},
		{"tick": 120, "reasons": ["salvo_ripple_queued"], "events": [{"reason": "pdc_burst_ordered"}]},
		{"tick": 180, "reasons": ["lock_broken"], "events": [{"reason": "pd_intercept"}]},
		{"tick": 240, "reasons": [], "events": [{"reason": "hull_impact"}]},
	]
	for fr in frames:
		tf.store_line(JSON.stringify({
			"snapshot": {
				"tick": fr["tick"],
				"ship_id": "rocinante",
				"fleet_ids": ["rocinante", "corsair_raider"],
				"position_m": [0.0, 0.0, 0.0],
				"velocity_mps": [10.0, 0.0, 0.0],
				"q": [1.0, 0.0, 0.0, 0.0],
				"reasons": fr["reasons"],
				"outcome": "IN_PROGRESS",
			},
			"events": fr["events"],
		}))
	tf.close()

	_check(rt.load_trace(trace_p), "ReplayTheatre loads Sprint 77 combat trace cleanly")
	var tags := {}
	for bm in rt.bookmarks:
		tags[str(bm.get("tag", ""))] = true
	for expected_tag in ["LOCK", "SALVO", "PDC", "JAM", "INTCPT", "IMPACT"]:
		_check(tags.has(expected_tag), "ReplayTheatre indexes combat bookmark tag %s" % expected_tag)
	_check("UCS Meridian" in rt._ship_btn.text,
		"ReplayTheatre formats ship button with ReadoutLabels (got: %s)" % rt._ship_btn.text)
	_check("00:01" in rt._status_lbl.text and "SENSOR" in rt._status_lbl.text and not ("FOW" in rt._status_lbl.text),
		"ReplayTheatre formats MM:SS clock and SENSOR mode (got: %s)" % rt._status_lbl.text)
	rt.jump_next_bookmark()
	_check(rt.current_idx == 1, "ReplayTheatre jump_next_bookmark advances to next combat event")
	rt.toggle_vision_mode()
	_check("OMNISCIENT" in rt._status_lbl.text, "ReplayTheatre toggle_vision_mode switches status to OMNISCIENT")

	rt.queue_free()
	fv.queue_free()
	if FileAccess.file_exists(trace_p):
		DirAccess.remove_absolute(trace_p)

	print("SPRINT 77 GODOT TESTS: %d passed, %d failed" % [_passed, _failed])
	quit(0 if _failed == 0 else 1)
