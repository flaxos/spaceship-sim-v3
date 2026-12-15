extends SceneTree
## Native lesson projection, recovery, instrument visibility and actual compact/wide rails.
const Guidance = preload("res://training_guidance.gd")
var failures: Array[String] = []


func _initialize() -> void:
	call_deferred("run")


func check(ok: bool, message: String) -> void:
	if not ok:
		failures.append(message)


func fixture() -> Dictionary:
	return {
		"v": 3, "epoch": "training", "session": "me", "revision": 1, "fixture": "shakedown_00",
		"owner": "me", "held_seats": ["helm"], "seat_owners": {"helm": "me", "ops": null, "engineering": null},
		"armed": true, "neutral_ready": false, "assist_mode": "MANUAL", "hud_bus_online": true,
		"speed_mps": 0.0, "dock_metrics": {"corridor_ok": false},
		"shakedown": {"mode": "CADET", "gate_index": 2, "gate_id": "M0.3", "gate_title": "Turn and settle",
			"hud_tier": 1, "target_id": "nav_buoy_alpha", "guide": {"what": "Attitude hold",
				"measures": "How fast the ship is turning.", "why": "Hold stops the turn when you let go.",
				"action_kb": "Use an arrow key to turn the nose 20°.", "action_hotas": "Turn with the stick.",
				"confirm": "The next step is attitude hold."}},
	}


func test_prompts() -> void:
	var s := fixture()
	var local := {"fresh": true, "source": "KEYBOARD"}
	var before := s.duplicate(true)
	check("arrow" in Guidance.prompt(s, local).action, "Keyboard action")
	check("stick" in Guidance.prompt(s, {"fresh": true, "source": "HOTAS"}).action, "Stick action")
	check("Wait" in Guidance.prompt(s, {"fresh": false}).action, "Stale readings suppress flight keys")
	check(s == before, "Prompt must leave the snapshot unchanged")
	s.held_seats = []
	check("Another pilot" in Guidance.prompt(s, local).action, "Occupied helm cannot be claimed")
	s.held_seats = ["helm"]
	s.armed = false
	check("Release" in Guidance.prompt(s, local).action, "Neutral before rearming")
	s.neutral_ready = true
	check("Enter" in Guidance.prompt(s, local).action, "Cut recovery")
	check("Enter" not in Guidance.prompt(s, {"fresh": true, "neutral": false}).action, "Local input also blocks arming")
	s.shakedown.gate_id = "M0.1"
	s.shakedown.guide.action_kb = "Press Enter to arm."
	check("Release" in Guidance.prompt(s, {"fresh": true, "neutral": false}).action, "Local input also blocks the initial arm")
	s.armed = true
	s.shakedown.gate_id = "M0.5"
	check("Tab" in Guidance.prompt(s, local).action, "Explain how to find Alpha before turning")
	local.selected = "nav_buoy_alpha"
	s.target_id = "nav_buoy_alpha"
	s.assist_mode = "ALIGN_TARGET"
	s.assist_phase = "ALIGN"
	check("Let the ship turn" in Guidance.prompt(s, local).action, "Wait for the turn")
	s.assist_phase = "BORE_LOCK"
	check("Press X" in Guidance.prompt(s, local).action, "Take over after aligning")
	s.shakedown.gate_id = "M0.8"
	s.shakedown.target_id = "buoy_beta"
	s.assist_mode = "GOTO_TARGET"
	s.target_id = "nav_buoy_alpha"
	check("Press X" in Guidance.prompt(s, local).action, "An old approach is still active after the buoy changes")
	s.target_id = "buoy_beta"
	check(not Guidance.prompt(s, local).blocked, "A matching approach keeps the live range and speed visible")
	s.assist_mode = "MANUAL"
	local.selected = "nav_buoy_alpha"
	check("Tab" in Guidance.prompt(s, local).action, "Check actual selection before assist")
	local.selected = "buoy_beta"
	s.shakedown.guide.action_kb = "Press G to approach."
	check("Press G" in Guidance.prompt(s, local).action, "Selected destination matches lesson")
	s.shakedown.gate_id = "M0.9"
	s.shakedown.coaching = {"code": "COOL_DRIVE"}
	s.shakedown.guide.action_kb = "Choose Purge."
	check("F6" in Guidance.prompt(s, local).action, "Open the right station first")
	local.engineering = true
	check("Claim" in Guidance.prompt(s, local).action, "Claim open Engineering seat")
	s.seat_owners.engineering = "crew"
	check("crewmate" in Guidance.prompt(s, local).action, "Respect the other engineer")
	s.held_seats.append("engineering")
	check("Purge" in Guidance.prompt(s, local).action, "Cooling control is usable after claim")
	s.shakedown.gate_id = "M0.10"
	s.shakedown.coaching = null
	check("F6" in Guidance.prompt(s, local).action, "Finish the station handoff")
	local.engineering = false
	check("F7" in Guidance.prompt(s, local).action, "Open Ops")
	s.sensor_mode = "PASSIVE"
	s.sensor_ping_ticks = 1
	check("Wait" in Guidance.prompt(s, local).action, "No second ping during a sweep")
	s.shakedown.gate_id = "M0.11"
	s.shakedown.target_id = "drydock_collar_02"
	s.shakedown.guide.action_kb = "Press L to dock at Collar 02."
	s.dock_metrics.corridor_ok = true
	check("Press L" in Guidance.prompt(s, local).action, "Actual clearance takes priority over selection")
	check("Press L" not in Guidance.prompt(s, {"fresh": false}).action, "Stale latch clearance is never an instruction")
	local.shipos = true
	s.shakedown.gate_id = "M0.12"
	s.hud_bus_online = false
	s.armed = false
	check("F1" in Guidance.prompt(s, {"fresh": true}).action, "Restore the display before rearming")
	check("hud on" in Guidance.prompt(s, local).action, "Blackout recovery")
	s.hud_bus_online = true
	check("close ShipOS" in Guidance.prompt(s, local).action, "Do not send flight keys to the terminal")
	s.shakedown.completed = true
	check("complete" in Guidance.prompt(s, local).action, "No active controls requested at the end of the run")


func type_key(code: int, character: int = 0) -> void:
	for down in [true, false]:
		var event := InputEventKey.new()
		event.keycode = code
		event.physical_keycode = code
		event.unicode = character if down else 0
		event.pressed = down
		Input.parse_input_event(event)
		await process_frame


func run() -> void:
	test_prompts()
	root.size = Vector2i(1280, 760)
	await process_frame
	var scene = load("res://helm.tscn").instantiate()
	root.add_child(scene)
	scene.set_process(false)
	var menu = scene._main_menu
	menu.select_tab("skirmish")
	check("Shakedown" in menu._scenario_btns[0].text and "Tactical CIC" in menu._scenario_btns[1].text and "Tactical Weapons" in menu._scenario_btns[2].text and "Valkyrie Pass" in menu._scenario_btns[3].text, "Recommended path lists Flight Tutorial -> Tactical CIC (2A) -> Tactical Weapons (2B) -> Knife Fight")
	check("Ceres" in menu._detail_lbl.text and "shakedown_00" not in menu._detail_lbl.text, "Mission briefing")
	check(menu.build_launch_config().scenario == "shakedown_00", "Keep launch ID")
	menu.select_scenario("tutorial_01")
	check("beacon" in menu._detail_lbl.text and "Wire" not in menu._launch_btn.text, "First Flight briefing")
	check(menu.build_launch_config().scenario == "tutorial_01", "Keep First Flight ID")
	menu.hide()
	# Check the actual terminal input path locally. The flight smoke separately checks recovery in the simulation.
	await type_key(KEY_F1)
	check(scene._shipos.has_text_focus(), "F1 opens ShipOS ready for typing")
	for character in "hud on":
		await type_key(character.to_upper().unicode_at(0), character.unicode_at(0))
	await type_key(KEY_ENTER)
	check(scene._last_shipos_line == "hud on", "Enter submits the command including the space")
	await type_key(KEY_F1)
	check(not scene._shipos.visible, "F1 returns to Helm")
	var guide = scene._contextual_guide
	var inspector = scene._instrument_inspector
	var hud = scene._view.instruments
	for size in [Vector2i(1280, 760), Vector2i(1920, 1080)]:
		root.size = size
		await process_frame
		var s := fixture()
		s.epoch = str(size)
		scene._buffer.latest = s
		scene._apply_sortie_presentation()
		var cue := Guidance.prompt(s, {"fresh": true})
		for frame in 3:
			scene._sync_cic_panels(cue)
			await process_frame
		check(root.get_visible_rect().size == Vector2(size), "Use the native viewport")
		check(guide.visible and guide._action_lbl.text == cue.action, "Same next instruction in Spotlight")
		check(guide.target_highlight_rect.position.y < 64 and not scene._helm_nav.visible, "Point to the compass when navigation is hidden")
		check(guide.card_rect.end.y < scene._last_layout.dashboard.position.y and guide.card_rect.end.x < size.x, "Spotlight fits outside the ribbon")
		check(not guide.card_rect.intersects(Rect2(Vector2(size) * 0.4, Vector2(size) * 0.2)), "Clear central sightline")
		scene._toggle_holotable()
		check(not scene._cic_holotable.visible and "lesson 8" in scene._lesson_feedback, "A locked map explains when it opens")
		s.shakedown.hud_tier = 0
		s.shakedown.gate_id = "M0.1"
		scene._sync_cic_panels(cue)
		check(guide.target_highlight_rect.size.y == 56, "Highlight the compact status ribbon")
		inspector.set_active(true)
		scene._sync_cic_panels(cue)
		check(not inspector.hotspots.has("navball") and not inspector.hotspots.has("orientation_pip"), "No hidden instruments in help")
		check(inspector.hotspots.has("control_input") and inspector.selected_id == "control_input", "Start with a visible explanation")
		inspector.set_active(false)
		s.shakedown.hud_tier = 2
		s.shakedown.gate_id = "M0.4"
		scene._sync_cic_panels(cue)
		check(scene._orientation_pip.visible and guide.target_highlight_rect == scene._last_layout.orientation_pip, "Slide lesson follows the inset")
		scene._orientation_pip.display_mode = "HIDDEN"
		scene._sync_cic_panels(cue)
		check(guide.target_highlight_rect.size.y == 56, "Hidden inset falls back to live readings")
		scene._orientation_pip.display_mode = "PINNED"
		s.shakedown.hud_tier = 3
		s.shakedown.gate_id = "M0.6"
		var marker := Rect2(860, 352, 78, 48)
		hud.lesson_markers = {"prograde_retro": marker}
		inspector.set_active(true)
		scene._sync_cic_panels(cue)
		check(inspector.selected_id == "orientation_pip", "Open help on the inset during the coast lesson")
		check(inspector.hotspots.get("prograde_retro") == marker and not inspector.hotspots.has("braking_ladder"), "Help follows the drawn arrow and hides the absent ladder")
		check(not scene._shakedown_bar.visible, "Instrument instructions replace the lesson buttons")
		inspector.set_active(false)
		hud.lesson_markers = {}
		s.shakedown.hud_tier = 4
		s.shakedown.gate_id = "M0.8"
		s.assist_mode = "DOCK_ALIGN"
		scene._sync_cic_panels(cue)
		await process_frame
		check(not scene._dock_scope.visible, "No latch cue during the moving buoy lesson")
		hud._snapshot = s
		check(not hud._contact_detail_rect(Vector2(size)).has_area(), "No extra contact panel on the compact training HUD")
		scene._handle_dock_action("hud")
		var details: Rect2 = hud._contact_detail_rect(Vector2(size))
		check(details.has_area() and details.position.y > scene._shakedown_bar.get_global_rect().end.y, "Expanded contact panel clears lesson and buttons")
		scene._handle_dock_action("hud")
		scene._handle_dock_action("hud")
		s.shakedown.gate_id = "M0.11"
		scene._sync_cic_panels(cue)
		check(scene._dock_scope.visible, "Show the live docking scope during the collar approach")
		inspector.set_active(true)
		scene._sync_cic_panels(cue)
		await process_frame
		check(inspector.selected_id == "dock_scope", "Explain the docking scope during the latch lesson")
		check(not inspector._card.get_global_rect().intersects(scene._dock_scope.get_global_rect()), "Help leaves the scope visible")
		inspector.set_active(false)
		s.dock_metrics.corridor_ok = true
		s.armed = false
		scene._sync_cic_panels(Guidance.prompt(s, {"fresh": true}))
		check(not scene._dock_scope.visible, "No scope instruction to press L while cut")
		s.armed = true
		scene._sync_cic_panels(Guidance.prompt(s, {"fresh": true}))
		check(scene._dock_scope.visible, "Return the ready scope after rearming")
		check("restored" in hud._alert_caption({"code": "hud_restored"}), "Plain display recovery confirmation")
		hud._snapshot = {"fixture": "tutorial_01", "owner": "me", "armed": false, "held_seats": ["helm"], "neutral_ready": false}
		hud._local = {"online": true, "stale": false}
		check(hud._sight_tier() == 4 and hud._hud_tier() == 5, "First Flight keeps the equipment line off the compact sight")
		hud.declutter_mode = "FULL"
		check(hud._sight_tier() == 5, "Full detail restores the unlocked sight")
		hud.declutter_mode = "TACTICAL"
		check(hud._tutorial_stage().keys().has("keys") and hud._tutorial_stage()["keys"].is_empty(), "First Flight waits for neutral")
		hud._snapshot.neutral_ready = true
		check(hud._tutorial_stage()["keys"] == ["ENTER"], "First Flight arms only when ready")
		hud._snapshot.armed = true
		check(hud._tutorial_stage()["keys"] == ["G"], "First Flight introduces approach after arming")
		hud._snapshot.assist_mode = "GOTO_TARGET"
		check(hud._tutorial_stage()["keys"] == ["X"], "Take over during assist")
		hud._snapshot.range_m = 25.0
		hud._snapshot.speed_mps = 0.5
		check(hud._tutorial_stage().step != "5/5", "Speed must be strictly below the limit")
		hud._snapshot.speed_mps = 0.49
		check(hud._tutorial_stage().step == "5/5" and "2 s" in hud._tutorial_stage().text, "Approach dwell at the boundary")
		hud._snapshot = {"fixture": "last_berth_01"}
		check(hud._sight_tier() == 5, "Ordinary sorties keep all sight information available")
		hud._snapshot = {}
		hud._local = {}
		print("Training presentation checked at ", root.get_visible_rect().size)
	# Verify M0.8 G-key targeting prefers buoy_beta over drydock_collar_02 and auto-advances between gates
	var base_snap := fixture()
	base_snap["role"] = "pilot"
	base_snap["mode"] = "manual"
	base_snap["alert_condition"] = "GREEN"
	base_snap["finished"] = false
	base_snap["available"] = 1.0
	base_snap["delivered"] = 0.0
	base_snap["reasons"] = []
	base_snap["revision"] = 100
	base_snap["sim_time_s"] = 1.0
	base_snap["position_m"] = [0.0, 0.0, 0.0]
	base_snap["velocity_mps"] = [0.0, 0.0, 0.0]
	base_snap["q"] = [1.0, 0.0, 0.0, 0.0]
	base_snap["beacon_position_m"] = [4200.0, 320.0, 380.0]
	base_snap["beacon_velocity_mps"] = [0.0, 6.0, 0.0]
	base_snap["beacon_id"] = "buoy_beta"
	base_snap["tracks"] = {
		"drydock_collar_02": {"lost": false, "kind": "berth"},
		"nav_buoy_alpha": {"lost": false, "kind": "beacon"},
		"buoy_beta": {"lost": false, "kind": "beacon"},
	}
	base_snap["shakedown"] = {"gate_id": "M0.7", "target_id": "nav_buoy_alpha"}
	scene._buffer.latest = base_snap
	scene._selected_target_id = ""
	scene._last_shakedown_target_id = ""
	check(scene._active_target("buoy_beta") == "buoy_beta", "G target fallback prefers active objective buoy_beta over drydock_collar_02")
	scene._buffer.clear()
	scene._on_snapshot(base_snap)
	check(scene._selected_target_id == "nav_buoy_alpha", "Gate M0.7 selects nav_buoy_alpha automatically")
	var snap_m08: Dictionary = base_snap.duplicate(true)
	snap_m08["revision"] = 101
	snap_m08["sim_time_s"] = 1.1
	snap_m08["shakedown"] = {"gate_id": "M0.8", "target_id": "buoy_beta"}
	scene._on_snapshot(snap_m08)
	check(scene._selected_target_id == "buoy_beta", "Advancing to M0.8 updates selected target to buoy_beta")
	scene.queue_free()
	await process_frame
	for message in failures:
		push_error(message)
	if failures.is_empty():
		print("test_guided_shakedown: all checks passed")
	quit(0 if failures.is_empty() else 1)
