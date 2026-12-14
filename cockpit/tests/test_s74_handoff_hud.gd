extends SceneTree
## Sprint 74 headless Godot verification:
## 1. Native HUD instruments.gd displays ENG:HOF / incoming handoff_banner with zero overlap at 1280x760 & 1920x1080 (1.0x & 1.45x).
## 2. Idle HUD (no handoff_offers) emits zero handoff_banner clutter.
## 3. LobbyPanel displays own session ID and HOF / IN markers on pending handoff seats.
## 4. ReadoutLabels resolves all Sprint 74 handoff/sync reason codes cleanly.

const LobbyPanel = preload("res://lobby_panel.gd")
const ReadoutLabels = preload("res://readout_labels.gd")

var _failures: Array[String] = []


func _check(cond: bool, msg: String) -> void:
	if not cond:
		_failures.append(msg)
		push_error("FAIL: " + msg)
	else:
		print("PASS: " + msg)


func _base_snapshot(mode: String) -> Dictionary:
	var snap := {
		"v": 2,
		"epoch": "s74",
		"session": "native-helm-01",
		"revision": 20,
		"tick": 240,
		"fixture": "encounter_01",
		"ship_id": "corvette_01",
		"hull_id": "corvette_escort",
		"bridge_class": "MEDIUM_DECK",
		"armed": false,
		"role": "pilot",
		"held_seats": ["helm"],
		"seat_owners": {"helm": "native-helm-01", "engineering": "web-eng-a", "ops": "web-ops-a"},
		"enabled_seats": ["helm", "engineering", "ops"],
		"hud_bus_online": true,
		"heading_deg": 45.0,
		"pitch_deg": 0.0,
		"roll_deg": 0.0,
		"position_m": [0.0, 0.0, 0.0],
		"velocity_mps": [0.0, 0.0, 0.0],
		"range_m": 600.0,
		"speed_mps": 0.0,
		"closing_mps": 0.0,
		"mass_kg": 1500.0,
		"main_max_n": 18000.0,
		"delivered": 0.0,
		"requested": 0.0,
		"available": 1.0,
		"reasons": [],
		"drive_temp_k": 315.0,
		"t_warn_k": 550.0,
		"t_trip_k": 680.0,
		"dock_state": "FREE",
		"subsystems": {
			"drive_a": {"status": "NOMINAL"}, "drive_b": {"status": "NOMINAL"},
			"reactor": {"status": "NOMINAL"}, "radiators": {"status": "NOMINAL"},
			"sensors": {"status": "NOMINAL"}, "pd_turret": {"status": "NOMINAL"},
			"rcs_quad": {"status": "NOMINAL"}, "optics_cam": {"status": "NOMINAL"},
		},
		"compartments": {"atmo_status": "PRESSURIZED", "fire_count": 0, "breach_count": 0, "vacuum_count": 0},
		"tracks": {},
		"alerts": [],
		"gravity_sources": [],
	}
	if mode == "other_handoff":
		snap["handoff_offers"] = {"engineering": {"from": "web-eng-a", "to": "web-eng-b"}}
	elif mode == "incoming_to_me":
		snap["handoff_offers"] = {"engineering": {"from": "web-eng-a", "to": "native-helm-01"}}
	return snap


func _init() -> void:
	call_deferred("_run")


func _run() -> void:
	# 1. Verify Sprint 74 reason labels
	for code in ["already_seated", "no_handoff_offer", "target_forbidden_scope", "sim_disconnected", "handoff_offered"]:
		var lbl: String = ReadoutLabels.reason_label(code)
		_check(not lbl.is_empty() and lbl != code, "reason_label translates %s -> %s" % [code, lbl])

	# 2. Verify HUD status badge & incoming handoff_banner at 1280x760 and 1920x1080 (1.0x & 1.45x)
	var scene: Node = load("res://helm.tscn").instantiate()
	root.add_child(scene)
	scene.set_process(false)
	await process_frame
	var inst: Control = scene._view.instruments
	var pose := {"position": Vector3.ZERO, "orientation": Quaternion.IDENTITY, "beacon": Vector3(0, 0, -600), "relative_velocity": Vector3.ZERO}

	for vp_v in [Vector2(1280, 760), Vector2(1920, 1080)]:
		var vp: Vector2 = vp_v
		root.size = Vector2i(int(vp.x), int(vp.y))
		await process_frame
		for sc_v in [1.0, 1.45]:
			var sc: float = sc_v
			scene._main_menu.settings_panel.set_ui_scale(sc)
			await process_frame
			for mode in ["idle", "other_handoff", "incoming_to_me"]:
				var snap := _base_snapshot(mode)
				inst.update_flight(pose, snap, {
					"online": true, "stale": false, "source": "KEYBOARD", "action": "PILOT INPUT LIVE",
					"demand": {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]},
					"cic_dock_rect": scene._cic_dock.get_global_rect() if scene._cic_dock.visible else Rect2(),
					"orientation_inset_rect": scene._orientation_pip.get_global_rect() if scene._orientation_pip.visible else Rect2(),
				})
				await process_frame
				var rects: Dictionary = inst.hud_rects
				var badge: Rect2 = rects.get("status_badge", Rect2())
				var plaque: Rect2 = rects.get("plaque", Rect2())
				_check(badge.has_area(), "status_badge drawn (%s %dx%d %.2fx)" % [mode, int(vp.x), int(vp.y), sc])
				_check(not badge.intersects(plaque), "status_badge clears plaque (%s %dx%d %.2fx)" % [mode, int(vp.x), int(vp.y), sc])
				if mode == "idle" or mode == "other_handoff":
					_check(not rects.has("handoff_banner"), "no handoff_banner when not targeting self (%s %dx%d %.2fx)" % [mode, int(vp.x), int(vp.y), sc])
				else:
					_check(rects.has("handoff_banner"), "handoff_banner drawn for incoming offer (%dx%d %.2fx)" % [int(vp.x), int(vp.y), sc])
					if rects.has("handoff_banner"):
						var hb: Rect2 = rects["handoff_banner"]
						_check(hb.position.x >= 0.0 and hb.end.x <= vp.x and hb.end.y <= vp.y, "handoff_banner inside viewport (%dx%d %.2fx)" % [int(vp.x), int(vp.y), sc])
						for other_k in ["status_badge", "plaque", "compass_tape", "contact_detail", "compact_status_pill"]:
							if rects.has(other_k) and rects[other_k] is Rect2:
								_check(not hb.intersects(rects[other_k]), "handoff_banner clears %s (%dx%d %.2fx)" % [other_k, int(vp.x), int(vp.y), sc])

	# 3. Verify LobbyPanel displays session ID and HOF / IN buttons
	var lobby := LobbyPanel.new()
	root.add_child(lobby)
	lobby.visible = true
	await process_frame
	var lobby_snap := {
		"ship_id": "corvette_01",
		"session": "native-helm-01",
		"held_seats": ["helm"],
		"handoff_offers": {
			"engineering": {"from": "web-eng-a", "to": "web-eng-b"},
			"ops": {"from": "web-ops-a", "to": "native-helm-01"},
		},
		"squadron_state": {
			"you_ready": true,
			"ready_count": 2,
			"ships": [{
				"ship_id": "corvette_01",
				"hull_id": "corvette_escort",
				"faction": "un",
				"enabled_seats": ["helm", "engineering", "ops"],
				"seats": {"helm": "HUMAN", "engineering": "HUMAN", "ops": "HUMAN"},
			}],
		},
	}
	lobby.update_state(lobby_snap)
	await process_frame
	_check("SESS native-helm-01" in lobby._ready_lbl.text, "lobby footer shows native session ID")
	var btn_texts: Array[String] = []
	for row in lobby._roster_box.get_children():
		for child in row.get_children():
			if child is Button:
				btn_texts.append((child as Button).text)
	_check("ENG:HOF" in btn_texts, "lobby shows ENG:HOF for active engineering handoff")
	_check("OPS:IN" in btn_texts, "lobby shows OPS:IN for incoming handoff targeting native session")

	if _failures.is_empty():
		print("ALL SPRINT 74 HANDOFF HUD CHECKS PASSED")
		quit(0)
	else:
		push_error("SPRINT 74 HANDOFF HUD FAILED: %d failure(s)" % _failures.size())
		quit(1)
