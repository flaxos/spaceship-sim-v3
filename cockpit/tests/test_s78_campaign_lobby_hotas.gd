extends SceneTree
## Sprint 78 headless Godot regression suite:
## - MainMenu live manifest campaign briefings across all 14 campaign missions
## - Squadron Lobby clean ship & hull labels (preserving exact wire ship_id on board)
## - Dual-VKB HOTAS & Bridge Keybind Suite expanded rows & filter contract

const MainMenu = preload("res://menu/main_menu.gd")
const LobbyPanel = preload("res://lobby_panel.gd")
const HotasWizard = preload("res://menu/hotas_wizard.gd")

var _fails := 0


func _check(cond: bool, msg: String) -> void:
	if not cond:
		_fails += 1
		printerr("FAIL: " + msg)
	else:
		print("PASS: " + msg)


func _initialize() -> void:
	call_deferred("_run")


func _run() -> void:
	# 1. MainMenu live manifest campaign briefings (all 14 missions)
	var menu := MainMenu.new()
	root.add_child(menu)
	await process_frame
	menu.select_tab("campaign")
	await process_frame

	var empty_count := 0
	for i in range(1, 15):
		var sid := "campaign_m%02d" % i
		menu.select_scenario(sid)
		var brief: String = menu._briefing()
		if brief.length() < 40:
			empty_count += 1
			printerr("Short/missing briefing for %s: %s" % [sid, brief])
	_check(empty_count == 0, "All 14 campaign missions load rich narrative briefings from manifests")

	menu.select_scenario("campaign_m01")
	_check("Shakedown" in menu._detail_lbl.text and "Ceres" in menu._detail_lbl.text, "campaign_m01 renders live narrative briefing in _detail_lbl")
	menu.select_scenario("campaign_m05")
	_check("Pallas" in menu._detail_lbl.text and "Syndicate" in menu._detail_lbl.text, "campaign_m05 renders live narrative briefing in _detail_lbl")
	menu.select_scenario("campaign_m14")
	_check("Perihelion" in menu._detail_lbl.text and "Iron Crown" in menu._detail_lbl.text, "campaign_m14 renders live narrative briefing in _detail_lbl")
	menu.select_tab("sandbox")
	_check("Belt sector" in menu._detail_lbl.text, "sector_sandbox_v2 displays sandbox briefing")

	# 2. Squadron Lobby clean ship/hull labels + exact wire ship_id signal
	var lobby := LobbyPanel.new()
	root.add_child(lobby)
	await process_frame
	var box := {"boarded": ""}
	lobby.select_ship_requested.connect(func(sid: String) -> void: box["boarded"] = sid)
	lobby.update_state({
		"ship_id": "rocinante",
		"session": "c1",
		"held_seats": [],
		"handoff_offers": {},
		"squadron_state": {
			"you_ready": true,
			"ready_count": 1,
			"ships": [
				{
					"ship_id": "rocinante",
					"hull_id": "corvette_escort",
					"faction": "alpha",
					"enabled_seats": ["helm", "engineering", "ops", "command"],
					"seats": {"helm": "OPEN", "engineering": "AI", "ops": "OPEN", "command": "OPEN"},
					"doctrines": {"engineering": "CONSERVATIVE"},
				},
				{
					"ship_id": "mule_tug",
					"hull_id": "heavy_tug",
					"faction": "alpha",
					"enabled_seats": ["helm", "engineering"],
					"seats": {"helm": "OPEN", "engineering": "OPEN"},
					"doctrines": {},
				},
			],
		},
	})
	await process_frame

	_check("READY CREW: 1" in lobby._ready_lbl.text, "Lobby footer keeps READY CREW count format")
	_check("UCS Meridian" in lobby._ready_lbl.text and not ("ROCINANTE" in lobby._ready_lbl.text), "Lobby footer shows clean display name UCS Meridian")
	_check(lobby._roster_box.get_child_count() == 2, "Lobby renders both squadron ships")

	var row0: Node = lobby._roster_box.get_child(0)
	var row1: Node = lobby._roster_box.get_child(1)
	var b0: Button = row0.get_child(0)
	var h0: Label = row0.get_child(1)
	var b1: Button = row1.get_child(0)
	var h1: Label = row1.get_child(1)
	_check("UCS Meridian" in b0.text and not ("ROCINANTE" in b0.text), "Lobby ship 0 button shows UCS Meridian")
	_check("Meridian" in h0.text and not ("CORVETTE_E" in h0.text), "Lobby ship 0 hull shows clean hull label without CORVETTE_E truncation")
	_check("Mule Tug" in b1.text, "Lobby ship 1 button shows Mule Tug")
	_check("tug" in h1.text.to_lower() and not ("HEAVY_TUG" in h1.text), "Lobby ship 1 hull shows clean tug display name")
	b1.pressed.emit()
	_check(box["boarded"] == "mule_tug", "Lobby boarding button emits exact wire ship_id 'mule_tug'")

	# 3. HotasWizard upgraded title, Sprint 69-77 bindings, and strict filter contract
	var hw := HotasWizard.new()
	root.add_child(hw)
	await process_frame

	var found_clean_title := false
	var found_legacy_20 := false
	var stack: Array = [hw]
	while not stack.is_empty():
		var n: Node = stack.pop_back()
		if n is Label:
			var t: String = (n as Label).text
			if "DUAL-VKB HOTAS & BRIDGE KEYBIND SUITE" in t:
				found_clean_title = true
			if "WIZARD 2.0" in t:
				found_legacy_20 = true
		for ch in n.get_children():
			stack.push_back(ch)
	_check(found_clean_title and not found_legacy_20, "HotasWizard header uses clean title without 'WIZARD 2.0'")

	hw.filter_bindings("")
	_check(hw._visible_bind_count == 9, "HotasWizard shows all 9 keybind rows unfiltered (got %d)" % hw._visible_bind_count)
	hw.filter_bindings("railgun")
	_check(hw._visible_bind_count == 1, "HotasWizard filter('railgun') matches exactly 1 row (preserving test_cockpit contract)")
	hw.filter_bindings("salvo")
	_check(hw._visible_bind_count == 1, "HotasWizard filter('salvo') matches WEAPONS row")
	hw.filter_bindings("grapple")
	_check(hw._visible_bind_count == 1, "HotasWizard filter('grapple') matches DOCK/salvage row")
	hw.filter_bindings("pdc")
	_check(hw._visible_bind_count == 1, "HotasWizard filter('pdc') matches WEAPONS row")

	menu.queue_free()
	lobby.queue_free()
	hw.queue_free()
	await process_frame

	if _fails > 0:
		printerr("Sprint 78 Godot suite FAILED (%d failures)" % _fails)
		quit(1)
	else:
		print("Sprint 78 Godot suite ALL PASSED")
		quit(0)
