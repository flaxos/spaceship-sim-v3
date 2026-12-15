extends SceneTree
## Sprint 76 Headless Godot Verification Suite:
## Display Mode & Resolution Settings, Live-Manifest Drydock, Flagship MainMenu & Original Lore Labels.

const MainMenu = preload("res://menu/main_menu.gd")
const SettingsPanel = preload("res://menu/settings_panel.gd")
const DrydockHangar = preload("res://menu/drydock_hangar.gd")
const ReadoutLabels = preload("res://readout_labels.gd")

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
	# 1. SettingsPanel: Display Mode, Resolution, 1.45x Scale, Persistence & Bounds
	var sp := SettingsPanel.new()
	root.add_child(sp)
	await process_frame

	_check(str(sp.config.get("display_mode", "")) == "WINDOWED",
		"SettingsPanel defaults display_mode to WINDOWED")
	_check(str(sp.config.get("window_resolution", "")) == "1920x1080",
		"SettingsPanel defaults window_resolution to 1920x1080")
	_check(sp.SCALES.has(1.45),
		"SettingsPanel SCALES exposes 1.45x max HUD font scale")
	_check(SettingsPanel.parse_resolution("2560x1440") == Vector2i(2560, 1440),
		"SettingsPanel.parse_resolution parses 2560x1440 cleanly")
	_check(SettingsPanel.parse_resolution("invalid") == Vector2i(1920, 1080),
		"SettingsPanel.parse_resolution falls back to 1920x1080 on bad input")
	_check(not sp.apply_display_settings(true),
		"SettingsPanel.apply_display_settings is safe no-op in headless mode")

	var emitted_box := {"cfg": {}}
	sp.settings_changed.connect(func(c: Dictionary) -> void: emitted_box["cfg"] = c)
	sp.set_display_mode("BORDERLESS", false)
	sp.set_resolution("2560x1440", false)
	sp.set_ui_scale(1.45)
	var emitted_cfg: Dictionary = emitted_box["cfg"]
	_check(str(emitted_cfg.get("display_mode", "")) == "BORDERLESS",
		"SettingsPanel.set_display_mode updates config and emits settings_changed")
	_check(str(emitted_cfg.get("window_resolution", "")) == "2560x1440",
		"SettingsPanel.set_resolution updates config and emits settings_changed")
	_check(absf(float(emitted_cfg.get("ui_font_scale", 0.0)) - 1.45) < 0.01,
		"SettingsPanel.set_ui_scale applies 1.45x scale")
	_check(sp._disp_mode_btns.size() == 3 and sp._res_btns.size() == 4,
		"SettingsPanel builds 3 display mode buttons and 4 resolution buttons")

	var tmp_path := "user://test_s76_ui_settings_tmp.json"
	sp.set_display_mode("FULLSCREEN", false)
	sp.set_resolution("1600x900", false)
	sp.save_settings(tmp_path)

	var sp2 := SettingsPanel.new()
	root.add_child(sp2)
	await process_frame
	sp2.load_settings(tmp_path)
	_check(str(sp2.config.get("display_mode", "")) == "FULLSCREEN"
		and str(sp2.config.get("window_resolution", "")) == "1600x900"
		and absf(float(sp2.config.get("ui_font_scale", 0.0)) - 1.45) < 0.01,
		"SettingsPanel save/load round-trips display_mode, window_resolution, and 1.45x scale")
	DirAccess.remove_absolute(ProjectSettings.globalize_path(tmp_path))

	_check(sp._card != null and sp._card.size.x <= 1240.0 and sp._card.size.y <= 720.0,
		"SettingsPanel card fits cleanly inside 1280x760 viewport bounds (actual: %s)" % str(sp._card.size))
	sp.queue_free()
	sp2.queue_free()

	# 2. DrydockHangar: Live Python Manifest Sync & Clean Original Titles
	var dd := DrydockHangar.new()
	root.add_child(dd)
	await process_frame

	_check(dd.manifest_sync_count == 6,
		"DrydockHangar syncs all 6 hull manifests live from flight_lab/hulls/manifests/ (got %d)" % dd.manifest_sync_count)
	dd.select_hull("corvette_escort")
	_check("Meridian-Class Belt Escort" in dd._spec_lbl.text and not ("Tachi" in dd._spec_lbl.text),
		"DrydockHangar displays Meridian-Class Belt Escort without Tachi")
	_check("Main Fuel: 220 kg" in dd._spec_lbl.text and "LIVE MANIFESTS (6/6)" in dd._compat_lbl.text,
		"DrydockHangar reports exact live manifest fuel and sync badge")

	dd.select_hull("bastion_gunship")
	_check("Dry Mass: 3200 kg" in dd._spec_lbl.text and "Main Fuel: 520 kg" in dd._spec_lbl.text,
		"DrydockHangar reflects live bastion_gunship 520 kg fuel capacity")
	dd.select_loadout("heavy_rail")
	_check("Dry Mass: 3460 kg" in dd._spec_lbl.text,
		"DrydockHangar adds exact +260 kg dry mass for heavy_rail matching Python loadouts.py")

	dd.select_hull("morrigan_patrol")
	_check("Vanguard Fast Patrol Interceptor" in dd._spec_lbl.text and not ("Morrigan" in dd._spec_lbl.text),
		"DrydockHangar displays Vanguard Fast Patrol Interceptor without Morrigan")

	dd.select_hull("lab_courier")
	_check("Hesper-Class Training Courier" in dd._spec_lbl.text,
		"DrydockHangar displays Hesper-Class Training Courier")
	dd.queue_free()

	# 3. MainMenu: Flagship knife_fight_01 & Unified Campaign Titles
	var mm := MainMenu.new()
	root.add_child(mm)
	await process_frame

	var m02_btn: Button = mm._scenario_btn_map.get("campaign_m02")
	_check(m02_btn != null and "Blackout at Tycho Dock" in str(m02_btn.get_meta("raw_label", "")),
		"MainMenu unifies campaign_m02 title to Blackout at Tycho Dock")

	mm.select_tab("skirmish")
	await process_frame
	_check(mm._scenario_btn_map.has("knife_fight_01") and mm._scenario_btn_map.has("tactical_weapons_01"),
		"MainMenu SKIRMISH tab exposes tactical_weapons_01 and flagship knife_fight_01")
	_check(mm._scenario_btns.size() >= 6
		and "Tactical Weapons" in str(mm._scenario_btns[2].get_meta("raw_label", ""))
		and "Valkyrie Pass" in str(mm._scenario_btns[3].get_meta("raw_label", "")),
		"MainMenu puts Lesson 2B Weapons Range then Valkyrie Pass knife_fight_01 in Recommended Path")

	mm.select_scenario("knife_fight_01")
	var kf_cfg: Dictionary = mm.build_launch_config()
	_check(str(kf_cfg.get("scenario", "")) == "knife_fight_01"
		and str(kf_cfg.get("hull", "")) == ""
		and str(kf_cfg.get("loadout", "")) == "",
		"MainMenu knife_fight_01 builds clean scenario-default launch config")
	_check("Guided Interceptor Missile Rack" in mm._outfit_lbl.text and "missile duel" in mm._detail_lbl.text.to_lower(),
		"MainMenu displays knife_fight_01 briefing and scenario fit label")
	mm.queue_free()

	# 4. ReadoutLabels: Campaign & Skirmish Clean Contact Names
	_check(ReadoutLabels.contact_name("rocinante") == "UCS Meridian",
		"ReadoutLabels maps rocinante -> UCS Meridian")
	_check(ReadoutLabels.contact_name("morrigan_a") == "Vanguard Alpha",
		"ReadoutLabels maps morrigan_a -> Vanguard Alpha")
	_check(ReadoutLabels.contact_name("syndicate_enforcer_01") == "Syndicate Enforcer",
		"ReadoutLabels maps syndicate_enforcer_01 -> Syndicate Enforcer")
	_check(ReadoutLabels.contact_name("iron_crown") == "Iron Crown",
		"ReadoutLabels maps iron_crown -> Iron Crown")

	print("SPRINT 76 GODOT TESTS: %d passed, %d failed" % [_passed, _failed])
	quit(0 if _failed == 0 else 1)
