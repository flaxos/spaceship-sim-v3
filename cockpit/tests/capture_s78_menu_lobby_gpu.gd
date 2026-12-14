extends SceneTree
## Live RTX 3060 GPU Capture Script for Sprint 78:
## Captures MainMenu (live campaign_m14 manifest briefing), HotasWizard (upgraded 9-row keybind suite),
## and Squadron LobbyPanel (clean UCS Meridian / Mule Tug & hull display labels).

const MainMenu = preload("res://menu/main_menu.gd")
const LobbyPanel = preload("res://lobby_panel.gd")


func _init() -> void:
	call_deferred("_run")


func _parse_arg(flag: String, default_val: String) -> String:
	var args := OS.get_cmdline_user_args()
	for i in range(args.size() - 1):
		if str(args[i]) == flag:
			return str(args[i + 1])
	return default_val


func _wait_frames(n: int) -> void:
	for _i in range(n):
		await process_frame


func _save_shot(path: String) -> void:
	await RenderingServer.frame_post_draw
	var img := root.get_viewport().get_texture().get_image()
	if img == null:
		push_error("Null viewport image for " + path)
		quit(1)
		return
	var err := img.save_png(path)
	if err != OK:
		push_error("Failed saving PNG %s (err %d)" % [path, err])
		quit(1)
		return
	print("CAPTURED:", path, " ", img.get_width(), "x", img.get_height())


func _run() -> void:
	var out_dir := _parse_arg("--out-dir", "/tmp")
	var tag := _parse_arg("--tag", "1920x1080")

	var mm := MainMenu.new()
	root.add_child(mm)
	await _wait_frames(8)

	# 1. MainMenu CAMPAIGN tab with Act V M14 Perihelion Fracture selected (live manifest narrative briefing)
	mm.select_tab("campaign")
	mm.select_scenario("campaign_m14")
	await _wait_frames(18)
	if not ("Perihelion" in mm._detail_lbl.text and "Iron Crown" in mm._detail_lbl.text):
		push_error("Expected live manifest briefing for campaign_m14, got: " + mm._detail_lbl.text)
		quit(1)
		return
	await _save_shot(out_dir.path_join("menu_campaign_m14_%s.png" % tag))

	# 2. HotasWizard upgraded Dual-VKB schematic & 9-row keybind suite
	mm.open_subpanel("hotas")
	await _wait_frames(14)
	await _save_shot(out_dir.path_join("hotas_suite_%s.png" % tag))

	# 3. Squadron LobbyPanel centered over orbital backdrop with clean ship/hull labels
	mm.close_subpanels()
	mm._main_content.visible = false
	var center := CenterContainer.new()
	center.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	root.add_child(center)
	var lobby := LobbyPanel.new()
	center.add_child(lobby)
	lobby.visible = true
	lobby.set_connection_info("127.0.0.1", 8765, "CREW-ALPHA")
	lobby.update_state({
		"ship_id": "rocinante",
		"session": "c1",
		"held_seats": ["helm"],
		"handoff_offers": {},
		"squadron_state": {
			"you_ready": true,
			"ready_count": 2,
			"ships": [
				{
					"ship_id": "rocinante",
					"hull_id": "corvette_escort",
					"faction": "alpha",
					"enabled_seats": ["helm", "engineering", "ops", "command"],
					"seats": {"helm": "HUMAN", "engineering": "AI", "ops": "OPEN", "command": "OPEN"},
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
				{
					"ship_id": "morrigan_a",
					"hull_id": "morrigan_patrol",
					"faction": "alpha",
					"enabled_seats": ["helm", "ops"],
					"seats": {"helm": "AI", "ops": "OPEN"},
					"doctrines": {"helm": "AGGRESSIVE"},
				},
			],
		},
	})
	await _wait_frames(14)
	var vp_sz := root.get_viewport().get_visible_rect().size
	if lobby.size.x > vp_sz.x or lobby.size.y > vp_sz.y:
		push_error("LobbyPanel overflows viewport: %s > %s" % [str(lobby.size), str(vp_sz)])
		quit(1)
		return
	await _save_shot(out_dir.path_join("squadron_lobby_%s.png" % tag))

	print("S78_GPU_CAPTURE_OK:", tag, " lobby_size=", lobby.size)
	quit(0)
