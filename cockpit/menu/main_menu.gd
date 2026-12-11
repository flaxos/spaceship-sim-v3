extends Control
## Sprint 34 Zero-CLI Game Front-End Menu (ADR-038).
## Unifies Iron in the Dust Campaign, Living Belt Sandbox v2, Skirmish/Training, Multiplayer, Drydock, HOTAS, Settings & 3D Replay Theatre.

signal launch_local_requested(cfg: Dictionary)
signal join_remote_requested(cfg: Dictionary)
signal replay_requested(trace_path: String)
signal quit_requested

const DrydockHangar = preload("res://menu/drydock_hangar.gd")
const HotasWizard = preload("res://menu/hotas_wizard.gd")
const SettingsPanel = preload("res://menu/settings_panel.gd")

const CAMPAIGN_LIST := [
	["campaign_m01", "Act I · M1 · Shakedown on Three Thrusters"],
	["campaign_m02", "Act I · M2 · Blackout at Tycho Dock"],
	["campaign_m03", "Act I · M3 · The Ice Hauler's Debt"],
	["campaign_m04", "Act II · M4 · Silent Freight"],
	["campaign_m05", "Act II · M5 · Ash on Pallas"],
	["campaign_m06", "Act II · M6 · Long Shot at Dawn"],
	["campaign_m07", "Act III · M7 · Two Hulls, One Wire (Co-op)"],
	["campaign_m08", "Act III · M8 · Ring Siege (Squadron)"],
	["campaign_m09", "Act IV · M9 · Dead Channel (Light Delay)"],
	["campaign_m10", "Act IV · M10 · Salvage Rights (Co-op)"],
	["campaign_m11", "Act IV · M11 · Cold Knife"],
	["campaign_m12", "Act V · M12 · The Longest Burn (22% Fuel)"],
	["campaign_m13", "Act V · M13 · Convoy Under Fire (3-Ship)"],
	["campaign_m14", "Act V · M14 · Perihelion Fracture (Finale)"],
]

const SKIRMISH_LIST := [
	["tutorial_01", "Training Drill · First Cold Launch & Beacon"],
	["flight_lab_02", "Training Drill · Assisted Flip & ShipOS"],
	["last_berth_01", "Crew Drill · Degraded Bank Docking"],
	["rescue_01", "Rescue · Moving Beacon Intercept"],
	["encounter_01", "Encounter · Hostile Corsair vs Safe Harbor"],
	["orbital_skirmish_01", "Orbital Skirmish · Vesta AI + Escort Wingman"],
	["belt_theater_01", "Belt Theater · 5-Sector Gate Network"],
	["fleet_coop_01", "Squadron Co-op · Vanguard & Mule Tug"],
	["skirmish_pvp_01", "2-Ship PvP · Rocinante vs OPFOR"],
	["squadron_2v2_01", "Fleet Battle · 2v2 Multi-Crew Skirmish"],
]

var drydock: Control
var hotas_wizard: Control
var settings_panel: Control

var _active_tab := "campaign"
var _selected_scenario := "campaign_m01"
var _selected_hull := "corvette_escort"
var _selected_loadout := "standard"
var _selected_difficulty := "spacer"
var _sandbox_seed := 330

var _tab_btns: Dictionary = {}
var _scenario_btns: Array[Button] = []
var _diff_btns: Dictionary = {}
var _detail_lbl: Label
var _outfit_lbl: Label
var _host_edit: LineEdit
var _port_edit: LineEdit
var _token_edit: LineEdit
var _station_val := "helm"
var _replay_edit: LineEdit
var _multi_box: VBoxContainer
var _scenario_list_box: VBoxContainer
var _sandbox_box: VBoxContainer
var _seed_edit: LineEdit
var _main_content: MarginContainer


func _ready() -> void:
	set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	focus_mode = Control.FOCUS_NONE

	var bg := ColorRect.new()
	bg.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	bg.color = Color(0.016, 0.025, 0.047, 1.0)
	add_child(bg)

	var margin := MarginContainer.new()
	_main_content = margin
	margin.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	for s in ["margin_left", "margin_right", "margin_top", "margin_bottom"]:
		margin.add_theme_constant_override(s, 26)
	add_child(margin)

	var root_v := VBoxContainer.new()
	root_v.add_theme_constant_override("separation", 12)
	margin.add_child(root_v)

	# Banner
	var hdr := HBoxContainer.new()
	root_v.add_child(hdr)
	var title := Label.new()
	title.text = "SPACESHIP SIM V3  ·  IRON IN THE DUST  (v1.0.0-rc1)"
	title.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	title.add_theme_font_size_override("font_size", 22)
	title.add_theme_color_override("font_color", Color("ffb275"))
	hdr.add_child(title)

	for pair in [
		["CAMPAIGN", "campaign"], ["LIVING SANDBOX", "sandbox"],
		["SKIRMISH & DRILLS", "skirmish"], ["MULTIPLAYER", "multiplayer"],
	]:
		var tkey := str(pair[1])
		var tb := _mk_btn(str(pair[0]), func() -> void: select_tab(tkey))
		hdr.add_child(tb)
		_tab_btns[tkey] = tb

	# Body split
	var body := HBoxContainer.new()
	body.size_flags_vertical = Control.SIZE_EXPAND_FILL
	body.add_theme_constant_override("separation", 16)
	root_v.add_child(body)

	# Left selector column
	var left_p := _mk_panel(Vector2(470, 0))
	body.add_child(left_p)
	var left_v := VBoxContainer.new()
	left_v.add_theme_constant_override("separation", 6)
	left_p.add_child(left_v)

	var scroll := ScrollContainer.new()
	scroll.size_flags_vertical = Control.SIZE_EXPAND_FILL
	scroll.focus_mode = Control.FOCUS_NONE
	left_v.add_child(scroll)

	_scenario_list_box = VBoxContainer.new()
	_scenario_list_box.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_scenario_list_box.add_theme_constant_override("separation", 4)
	scroll.add_child(_scenario_list_box)

	_sandbox_box = VBoxContainer.new()
	_sandbox_box.visible = false
	_sandbox_box.add_theme_constant_override("separation", 6)
	left_v.add_child(_sandbox_box)
	var sb_hdr := Label.new()
	sb_hdr.text = "LIVING BELT SANDBOX V2 · PROCEDURAL BELT ECONOMY"
	sb_hdr.add_theme_color_override("font_color", Color("62f5a8"))
	_sandbox_box.add_child(sb_hdr)
	var sr := HBoxContainer.new()
	_sandbox_box.add_child(sr)
	var sl := Label.new()
	sl.text = "SECTOR SEED:"
	sr.add_child(sl)
	_seed_edit = LineEdit.new()
	_seed_edit.text = "330"
	_seed_edit.custom_minimum_size = Vector2(120, 0)
	sr.add_child(_seed_edit)

	_multi_box = VBoxContainer.new()
	_multi_box.visible = false
	_multi_box.add_theme_constant_override("separation", 6)
	left_v.add_child(_multi_box)
	var mh := Label.new()
	mh.text = "MULTIPLAYER SQUADRON / DEDICATED HOST JOIN"
	mh.add_theme_color_override("font_color", Color("8de4dd"))
	_multi_box.add_child(mh)
	_host_edit = _mk_input(_multi_box, "HOST IP:", "127.0.0.1")
	_port_edit = _mk_input(_multi_box, "TCP PORT:", "46000")
	_token_edit = _mk_input(_multi_box, "JOIN TOKEN:", "")
	var st_r := HBoxContainer.new()
	_multi_box.add_child(st_r)
	for st in ["helm", "engineering", "ops", "command"]:
		var skey := str(st)
		st_r.add_child(_mk_btn(skey.to_upper(), func() -> void: _station_val = skey))
	_multi_box.add_child(_mk_btn("JOIN REMOTE SQUADRON", func() -> void:
		join_remote_requested.emit({
			"host": _host_edit.text.strip_edges(),
			"port": int(_port_edit.text.strip_edges()),
			"token": _token_edit.text.strip_edges(),
			"station": _station_val,
		})
	))

	# Right mission summary, outfit, difficulty, tools & launch
	var right_p := _mk_panel(Vector2(420, 0))
	right_p.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	body.add_child(right_p)
	var right_v := VBoxContainer.new()
	right_v.add_theme_constant_override("separation", 10)
	right_p.add_child(right_v)

	_detail_lbl = Label.new()
	_detail_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_detail_lbl.add_theme_font_size_override("font_size", 14)
	_detail_lbl.add_theme_color_override("font_color", Color("eef4ff"))
	right_v.add_child(_detail_lbl)

	_outfit_lbl = Label.new()
	_outfit_lbl.add_theme_font_size_override("font_size", 12)
	_outfit_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	right_v.add_child(_outfit_lbl)

	var diff_r := HBoxContainer.new()
	diff_r.add_theme_constant_override("separation", 6)
	right_v.add_child(diff_r)
	var dl := Label.new()
	dl.text = "DIFFICULTY:"
	diff_r.add_child(dl)
	for dp in [["ROOKIE", "rookie"], ["SPACER", "spacer"], ["BELTER HARDCORE", "belter_hardcore"]]:
		var dkey := str(dp[1])
		var db := _mk_btn(str(dp[0]), func() -> void: _set_difficulty(dkey))
		diff_r.add_child(db)
		_diff_btns[dkey] = db

	var tools_r := HBoxContainer.new()
	tools_r.add_theme_constant_override("separation", 8)
	right_v.add_child(tools_r)
	tools_r.add_child(_mk_btn("DRYDOCK HANGAR", func() -> void: open_subpanel("drydock")))
	tools_r.add_child(_mk_btn("HOTAS WIZARD", func() -> void: open_subpanel("hotas")))
	tools_r.add_child(_mk_btn("SETTINGS", func() -> void: open_subpanel("settings")))
	tools_r.add_child(_mk_btn("QUIT", func() -> void: quit_requested.emit()))

	var rep_box := HBoxContainer.new()
	rep_box.add_theme_constant_override("separation", 6)
	right_v.add_child(rep_box)
	_replay_edit = LineEdit.new()
	_replay_edit.placeholder_text = "Trace path (e.g. build/.../server.jsonl)"
	_replay_edit.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	rep_box.add_child(_replay_edit)
	rep_box.add_child(_mk_btn("WATCH 3D REPLAY", func() -> void:
		var rp := _replay_edit.text.strip_edges()
		if not rp.is_empty():
			replay_requested.emit(rp)
	))

	var spacer := Control.new()
	spacer.size_flags_vertical = Control.SIZE_EXPAND_FILL
	right_v.add_child(spacer)

	var launch_b := _mk_btn("LAUNCH SORTIE  [EMBEDDED SERVER + WIRE v3]", func() -> void:
		var seed_v := int(_seed_edit.text) if (_seed_edit != null and _seed_edit.text.is_valid_int()) else _sandbox_seed
		launch_local_requested.emit({
			"scenario": _selected_scenario,
			"hull": _selected_hull,
			"loadout": _selected_loadout,
			"difficulty": _selected_difficulty,
			"seed": seed_v,
			"crew": _active_tab in ["campaign", "sandbox"] or "fleet" in _selected_scenario or "2v2" in _selected_scenario or "coop" in _selected_scenario,
		})
	)
	launch_b.custom_minimum_size = Vector2(0, 44)
	launch_b.add_theme_font_size_override("font_size", 14)
	launch_b.add_theme_color_override("font_color", Color("62f5a8"))
	right_v.add_child(launch_b)

	# Sub-overlays
	drydock = DrydockHangar.new()
	drydock.visible = false
	drydock.selection_confirmed.connect(func(hid: String, lid: String) -> void:
		_selected_hull = hid
		_selected_loadout = lid
		drydock.visible = false
		if _main_content != null:
			_main_content.visible = true
		_refresh_summary()
	)
	drydock.back_requested.connect(func() -> void:
		drydock.visible = false
		if _main_content != null:
			_main_content.visible = true
	)
	add_child(drydock)

	hotas_wizard = HotasWizard.new()
	hotas_wizard.visible = false
	hotas_wizard.closed.connect(func() -> void:
		hotas_wizard.visible = false
		if _main_content != null:
			_main_content.visible = true
	)
	add_child(hotas_wizard)

	settings_panel = SettingsPanel.new()
	settings_panel.visible = false
	settings_panel.closed.connect(func() -> void:
		settings_panel.visible = false
		if _main_content != null:
			_main_content.visible = true
	)
	add_child(settings_panel)

	_set_difficulty(_selected_difficulty)
	select_tab("campaign")


func _mk_btn(txt: String, cb: Callable) -> Button:
	var b := Button.new()
	b.text = txt
	b.focus_mode = Control.FOCUS_NONE
	b.add_theme_font_size_override("font_size", 11)
	b.pressed.connect(cb)
	return b


func _mk_input(parent: Control, lbl: String, default_txt: String) -> LineEdit:
	var r := HBoxContainer.new()
	parent.add_child(r)
	var l := Label.new()
	l.text = lbl
	l.custom_minimum_size = Vector2(110, 0)
	r.add_child(l)
	var e := LineEdit.new()
	e.text = default_txt
	e.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	r.add_child(e)
	return e


func _mk_panel(min_sz: Vector2) -> PanelContainer:
	var p := PanelContainer.new()
	p.custom_minimum_size = min_sz
	p.focus_mode = Control.FOCUS_NONE
	var sb := StyleBoxFlat.new()
	sb.bg_color = Color(0.03, 0.048, 0.088, 0.94)
	sb.border_color = Color("5fd4e8")
	sb.set_border_width_all(1)
	sb.set_corner_radius_all(8)
	sb.set_content_margin_all(12)
	p.add_theme_stylebox_override("panel", sb)
	return p


func select_tab(tab: String) -> void:
	var t := tab.to_lower()
	if t in ["drydock", "hotas", "settings"]:
		open_subpanel(t)
		return
	_active_tab = t
	for tk in _tab_btns:
		(_tab_btns[tk] as Button).add_theme_color_override("font_color", Color("62f5a8") if tk == _active_tab else Color("d2dce9"))
	for b in _scenario_btns:
		b.queue_free()
	_scenario_btns.clear()
	_scenario_list_box.visible = _active_tab in ["campaign", "skirmish"]
	_sandbox_box.visible = (_active_tab == "sandbox")
	_multi_box.visible = (_active_tab == "multiplayer")

	if _active_tab == "campaign":
		_selected_scenario = "campaign_m01"
		_populate_list(CAMPAIGN_LIST)
	elif _active_tab == "skirmish":
		_selected_scenario = "tutorial_01"
		_populate_list(SKIRMISH_LIST)
	elif _active_tab == "sandbox":
		_selected_scenario = "sector_sandbox_v2"
	_refresh_summary()


func _populate_list(items: Array) -> void:
	for item in items:
		var sid := str(item[0])
		var lbl := str(item[1])
		var b := _mk_btn(lbl, func() -> void:
			_selected_scenario = sid
			_refresh_summary()
		)
		b.alignment = HORIZONTAL_ALIGNMENT_LEFT
		_scenario_list_box.add_child(b)
		_scenario_btns.push_back(b)


func _set_difficulty(diff: String) -> void:
	_selected_difficulty = diff
	for dk in _diff_btns:
		(_diff_btns[dk] as Button).add_theme_color_override("font_color", Color("ffb275") if dk == _selected_difficulty else Color("c8d3e6"))
	_refresh_summary()


func _refresh_summary() -> void:
	if _detail_lbl != null:
		_detail_lbl.text = "SELECTED MISSION: %s\nMODE TAB: %s  |  DIFFICULTY: %s\nClick LAUNCH SORTIE to start an authoritative Python physics server over Wire v3 and enter the 3D bridge." % [
			_selected_scenario.to_upper(), _active_tab.to_upper(), _selected_difficulty.to_upper()
		]
	if _outfit_lbl != null:
		_outfit_lbl.text = "HULL: %s  |  LOADOUT: %s" % [_selected_hull.to_upper(), _selected_loadout.to_upper()]


func open_subpanel(which: String) -> void:
	drydock.visible = (which == "drydock")
	hotas_wizard.visible = (which == "hotas")
	settings_panel.visible = (which == "settings")
	if _main_content != null:
		_main_content.visible = not (drydock.visible or hotas_wizard.visible or settings_panel.visible)
	if hotas_wizard.visible:
		hotas_wizard.refresh()
