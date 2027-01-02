extends Control
## Sprint 42 (ADR-046): Live 3D Orbiting Backdrop Main Menu with Frosted Expanse Glass Cards.
## Renders the player's outfitted high-poly ship station-keeping outside the spinning Tycho Belt Station
## over a sunlit Voronoi-cratered planetoid behind translucent Expanse Glass panels.

signal launch_local_requested(cfg: Dictionary)
signal join_remote_requested(cfg: Dictionary)
signal join_persistent_requested(cfg: Dictionary)
signal replay_requested(trace_path: String)
signal quit_requested

const DrydockHangar = preload("res://menu/drydock_hangar.gd")
const HotasWizard = preload("res://menu/hotas_wizard.gd")
const SettingsPanel = preload("res://menu/settings_panel.gd")
const CreationSuiteWorkspace = preload("res://menu/creation_suite_workspace.gd")
const AssetLoader = preload("res://asset_loader.gd")
const ScaleRegistry = preload("res://scale_registry.gd")
const ExpanseTheme = preload("res://theme/expanse_theme.gd")
const ReadoutLabels = preload("res://readout_labels.gd")
const DeepSpaceSkyShader = preload("res://shaders/deep_space_sky.gdshader")
const PlanetoidShader = preload("res://shaders/planetoid_surface.gdshader")
const PlanetoidRingShader = preload("res://shaders/planetoid_ring.gdshader")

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
	["shakedown_00", "Mission 0 · Ship Shakedown (12 lessons)"],
	["probe_ambush_01", "Ceres Shadow Ambush · Recon Probes & Asteroid Occlusion"],
	["tutorial_01", "First Flight · Approach a beacon"],
	["knife_fight_01", "Valkyrie Pass · Missile Duel & PDC Knife-Fight"],
	["encounter_01", "Encounter 01 · Contested Transit (3-Seat)"],
	["salvage_job_01", "Salvage Job 01 · Ice Core Recovery (Tycho South)"],
	["flight_lab_02", "Training Drill · Assisted Flip & ShipOS"],
	["flight_lab_01", "Manual Flight Lab · Pure Newtonian Checkout"],
	["expanse_transit_01", "Expanse Torch · 60 km Flip-and-Burn Transit"],
	["last_berth_01", "Last Berth · Dock with reduced thrust"],
	["rescue_01", "Rescue · Moving Beacon Intercept"],
	["orbital_skirmish_01", "Orbital Skirmish · Vesta AI + Escort Wingman"],
	["sector_01", "Belt Sector 01 · Multi-Station Transit Sandbox"],
	["belt_theater_01", "Belt Theatre · Five-Station Transit"],
	["fleet_coop_01", "Squadron Co-op · Vanguard & Mule Tug"],
	["skirmish_pvp_01", "2-Ship Skirmish · Escort Corvette vs Raider"],
	["squadron_2v2_01", "Fleet Battle · 2v2 Multi-Crew Skirmish"],
]

const TACTICAL_DRILLS := [
	["tactical_qualification_01", "Mission 0B · Range Day — Tactical Qualification", "corvette_escort"],
	["tactical_qualification_combined_01", "Mission 0B · Range Day — Combined Ops Watch", "corvette_escort"],
	["tactical_escort_01", "Tactical · The Long Way Home", "corvette_escort"],
	["tactical_watch_01", "Tactical · Taking the Watch", "corvette_escort"],
	["thermal_debt_01", "Engineering · Heat Debt", "corvette_escort"],
	["quiet_passage_01", "Engineering · Quiet Passage", "corvette_escort"],
	["bad_reception_01", "Crew · Bad Reception", "corvette_escort"],
	["reserve_watch_01", "Crew · Running on Reserve", "bastion_gunship"],
	["drydock_fit_01", "Drydock · Fit for Purpose", "corvette_escort"],
	["family_trials_01", "Drydock · Proving Ground", "corvette_escort"],
	["variant_trials_01", "Drydock · Factory Acceptance", "corvette_escort"],
	["mount_trials_01", "Drydock · Fleet Trials", "bastion_gunship"],
	["unmarked_cargo_01", "Contract · The Unmarked Cargo", "corvette_escort"],
	["dead_weight_01", "Salvage · Dead Weight", "heavy_tug"],
	["finders_keepers_01", "Salvage · Finders Keepers", "heavy_tug"],
	["after_silence_01", "Fleet · After the Silence", "corvette_escort"],
]

const SCENARIO_DEFAULT_HULL := {
	"campaign_m01": "lab_courier",
	"campaign_m02": "lab_courier",
	"campaign_m03": "heavy_tug",
	"campaign_m04": "kestrel_recon",
	"campaign_m05": "corvette_escort",
	"campaign_m06": "corvette_escort",
	"campaign_m07": "corvette_escort",
	"campaign_m08": "corvette_escort",
	"campaign_m09": "corvette_escort",
	"campaign_m10": "corvette_escort",
	"campaign_m11": "kestrel_recon",
	"campaign_m12": "corvette_escort",
	"campaign_m13": "corvette_escort",
	"campaign_m14": "corvette_escort",
	"sector_sandbox_v2": "corvette_escort",
	"shakedown_00": "corvette_escort",
	"tactical_lesson_01": "corvette_escort",
	"tactical_weapons_01": "corvette_escort",
	"knife_fight_01": "corvette_escort",
	"probe_ambush_01": "corvette_escort",
	"tutorial_01": "lab_courier",
	"flight_lab_02": "lab_courier",
	"last_berth_01": "lab_courier",
	"rescue_01": "lab_courier",
	"encounter_01": "corvette_escort",
	"salvage_job_01": "heavy_tug",
	"orbital_skirmish_01": "corvette_escort",
	"belt_theater_01": "corvette_escort",
	"fleet_coop_01": "corvette_escort",
	"skirmish_pvp_01": "corvette_escort",
	"squadron_2v2_01": "corvette_escort",
}

const SCENARIO_DEFAULT_LOADOUT := {
	"knife_fight_01": "Guided Interceptor Missile Rack (scenario fit)",
	"tactical_weapons_01": "Guided Interceptor Missile Rack (weapons range fit)",
	"probe_ambush_01": "Guided Interceptor Missile Rack + Recon Probes",
}

const WINCH_HULLS := ["lab_courier", "heavy_tug", "bastion_gunship"]
const COMBAT_HULLS := ["kestrel_recon", "lab_courier", "corvette_escort", "morrigan_patrol", "bastion_gunship"]

var drydock: Control
var hotas_wizard: Control
var settings_panel: Control
var creation_suite: Control

var _active_tab := "campaign"
var _selected_scenario := "campaign_m01"
var _selected_hull := "corvette_escort"
var _selected_loadout := "standard"
var _custom_outfit := false
var _selected_difficulty := "spacer"
var _crew_mode := false
var _sandbox_seed := 330
var _launching := false

var _tab_btns: Dictionary = {}
var _scenario_btns: Array[Button] = []
var _scenario_btn_map: Dictionary = {}
var _diff_btns: Dictionary = {}
var _crew_btns: Dictionary = {}
var _detail_lbl: Label
var _outfit_lbl: Label
var _status_lbl: Label
var _launch_btn: Button
var _reset_outfit_btn: Button
var _host_edit: LineEdit
var _port_edit: LineEdit
var _token_edit: LineEdit
var _station_val := "helm"
var _station_btns: Dictionary = {}
var _replay_edit: LineEdit
var _replay_opt: OptionButton
var _proving_replay_paths: Array[String] = []
var _multi_box: VBoxContainer
var _pu_box: VBoxContainer
var _pu_status_lbl: Label
var _pu_url_edit: LineEdit
var _pu_tok_edit: LineEdit
var _pu_ship_edit: LineEdit
var _pu_ship_opt: OptionButton
var _pu_ship_ids: Array[String] = []
var _pu_ships_http: HTTPRequest
var _pu_role_btns: Dictionary = {}
var _pu_local_tokens: Dictionary = {}
var _pu_admin_token := ""
var _pu_selected_role := "captain"
var _pu_probe_http: HTTPRequest
var _pu_worker_thread: Thread
var _pu_worker_busy := false
const PU_LOCAL_URL := "http://127.0.0.1:8770"
var _pu_last_online := false
var _pu_probe_url := PU_LOCAL_URL
var _pu_probed_once := false
var _pu_offline_warned := false
var _pu_loaded_initial := false
var _pu_ship_dirty := false
var _pu_tok_dirty := false
var _diff_row: HBoxContainer
var _crew_row: HBoxContainer
var _drydock_btn: Button
var _rep_box: HBoxContainer
var _qs_btn: Button
var _scenario_scroll: ScrollContainer
var _scenario_list_box: VBoxContainer
var _optional_box: VBoxContainer
var _optional_toggle_btn: Button
var _optional_expanded := false
var _sandbox_box: VBoxContainer
var _seed_edit: LineEdit
var _main_content: MarginContainer
var _manifest_brief_cache: Dictionary = {}
var custom_scenario_count := 0
var _custom_scenario_hulls: Dictionary = {}
var custom_campaign_count := 0
var active_campaign_id := "iron_in_the_dust"
var _custom_campaigns: Dictionary = {}
var custom_attribute_pack_count := 0
var active_attribute_pack_id := "stock_canonical"
var _custom_attribute_packs: Dictionary = {}
var _attr_pack_row: HBoxContainer
var _attr_pack_opt: OptionButton
var _attr_pack_ids: Array[String] = []
var custom_catalogue_count := 0
var active_pu_catalogue_id := "sol"
var _custom_catalogues: Dictionary = {}
var _pu_cat_opt: OptionButton
var _pu_cat_ids: Array[String] = []
var _active_campaign_node_hulls: Dictionary = {}
var _active_campaign_node_briefs: Dictionary = {}
var _active_campaign_node_branches: Dictionary = {}

# Live 3D Tycho Drydock orbit backdrop nodes + A7 Cinematic Opening Sequence
const A7_INTRO_VIDEO_PATH := "res://assets/cinematics/a7_opening_sequence.ogv"
const A7_INTRO_POSTER_PATH := "res://assets/cinematics/a7_opening_poster.png"
var _backdrop_vp: SubViewport
var _backdrop_cam: Camera3D
var _backdrop_ship_pivot: Node3D
var _backdrop_station_drum: Node3D
var _backdrop_time := 0.0
var _intro_layer: Control
var _intro_video: VideoStreamPlayer
var _intro_poster: TextureRect
var _intro_flash_scrim: ColorRect
var _intro_skip_btn: Button
var _intro_mute_btn: Button
var _intro_motion_btn: Button
var _intro_flash_btn: Button
var _intro_active := false
var _intro_using_poster := false
var _intro_skipped_session := false
var _intro_muted := false
var _intro_reduced_motion := false
var _intro_reduced_flash := false
var _intro_autoplay := true


func _exit_tree() -> void:
	stop_intro_attract(true)
	if _pu_worker_thread != null and _pu_worker_thread.is_started():
		_pu_worker_thread.wait_to_finish()


func _multi_emit_connect() -> void:
	var host := _host_edit.text.strip_edges() if _host_edit != null else ""
	var port_txt := _port_edit.text.strip_edges() if _port_edit != null else ""
	if host.is_empty():
		set_launch_status("Enter a Host IP or hostname to join.", true)
		return
	if not port_txt.is_valid_int():
		set_launch_status("TCP Port must be an integer between 1 and 65535.", true)
		return
	var port_v := int(port_txt)
	if port_v < 1 or port_v > 65535:
		set_launch_status("TCP Port must be between 1 and 65535.", true)
		return
	set_launch_status("Connecting to %s:%d as %s..." % [host, port_v, _station_val.to_upper()], false)
	join_remote_requested.emit({
		"host": host,
		"port": port_v,
		"token": _token_edit.text.strip_edges() if _token_edit != null else "",
		"station": _station_val,
	})


func _ready() -> void:
	set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	focus_mode = Control.FOCUS_NONE
	theme = ExpanseTheme.build_theme()

	_build_3d_backdrop()
	_build_intro_attract_layer()

	var margin := MarginContainer.new()
	_main_content = margin
	margin.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	for s in ["margin_left", "margin_right", "margin_top", "margin_bottom"]:
		margin.add_theme_constant_override(s, 24)
	add_child(margin)

	var root_v := VBoxContainer.new()
	root_v.add_theme_constant_override("separation", 12)
	margin.add_child(root_v)

	# Translucent header strip floating cleanly above 3D orbital view
	var hdr_p := _mk_glass_panel(Vector2(0, 56), "accent_amber", 0.72)
	root_v.add_child(hdr_p)
	var hdr := HBoxContainer.new()
	hdr.add_theme_constant_override("separation", 8)
	hdr_p.add_child(hdr)
	var title := Label.new()
	title.text = "IRON IN THE DUST  ·  BRIDGE SIM"
	title.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	title.add_theme_font_override("font", ExpanseTheme.display_bold())
	title.add_theme_font_size_override("font_size", 21)
	title.add_theme_color_override("font_color", Color("ffb275"))
	hdr.add_child(title)

	for pair in [
		["CAMPAIGN", "campaign", "command_c2"], ["LIVING SANDBOX", "sandbox", "sector_gate"],
		["TRAINING & COMBAT", "skirmish", "target_lock"], ["PERSISTENT UNIVERSE", "persistent", "helm_nav"],
		["MULTIPLAYER", "multiplayer", "watch_officer"],
	]:
		var tkey := str(pair[1])
		var tb := _mk_btn(str(pair[0]), func() -> void: select_tab(tkey), str(pair[2]))
		hdr.add_child(tb)
		_tab_btns[tkey] = tb

	# Body split: Left mission glass card + Open 3D Orbit Showcase Center + Right sortie/outfitting glass card
	var body := HBoxContainer.new()
	body.size_flags_vertical = Control.SIZE_EXPAND_FILL
	body.add_theme_constant_override("separation", 16)
	root_v.add_child(body)

	# Left selector column (frosted glass)
	var left_p := _mk_glass_panel(Vector2(380, 0), "border_focus", 0.74)
	body.add_child(left_p)
	var left_v := VBoxContainer.new()
	left_v.add_theme_constant_override("separation", 6)
	left_p.add_child(left_v)

	var scroll := ScrollContainer.new()
	_scenario_scroll = scroll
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
	sb_hdr.text = "LIVING BELT SANDBOX · PROCEDURAL BELT ECONOMY"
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
	var st_r := HFlowContainer.new()
	_multi_box.add_child(st_r)
	for st in ["helm", "engineering", "ops", "command", "tactical"]:
		var skey := str(st)
		var stb := _mk_btn(skey.to_upper(), func() -> void: _set_multi_station(skey))
		st_r.add_child(stb)
		_station_btns[skey] = stb
	_set_multi_station("helm")
	_multi_box.add_child(_mk_btn("JOIN REMOTE SQUADRON", func() -> void: _multi_emit_connect()))

	# Shortcut to dedicated Persistent Universe tab
	_multi_box.add_child(HSeparator.new())
	var pu_hint := Label.new()
	pu_hint.text = "Looking for Dawn Ceres Persistent Universe?"
	pu_hint.add_theme_color_override("font_color", Color("62f5a8"))
	_multi_box.add_child(pu_hint)
	_multi_box.add_child(_mk_btn("OPEN PERSISTENT UNIVERSE TAB →", func() -> void: select_tab("persistent"), "helm_nav"))

	# Dedicated 1-Click Persistent Universe Panel (PU-07 Front-End UX)
	_pu_box = VBoxContainer.new()
	_pu_box.visible = false
	_pu_box.add_theme_constant_override("separation", 7)
	left_v.add_child(_pu_box)

	var pu_hdr := Label.new()
	pu_hdr.text = "PERSISTENT UNIVERSE · CERES ORBITAL SECTOR"
	pu_hdr.add_theme_font_override("font", ExpanseTheme.display_bold())
	pu_hdr.add_theme_color_override("font_color", Color("62f5a8"))
	_pu_box.add_child(pu_hdr)

	_pu_status_lbl = Label.new()
	_pu_status_lbl.text = "SERVER STATUS: Click CHECK STATUS or START LOCAL CERES"
	_pu_status_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_pu_status_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_pu_status_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	_pu_box.add_child(_pu_status_lbl)

	_qs_btn = _mk_btn("START & ENTER LOCAL CERES UNIVERSE (4×)", func() -> void: _pu_quickstart_and_connect(), "helm_nav")
	_qs_btn.add_theme_color_override("font_color", Color("62f5a8"))
	_qs_btn.add_theme_font_size_override("font_size", 12)
	_pu_box.add_child(_qs_btn)

	var pu_host_row := HBoxContainer.new()
	pu_host_row.add_theme_constant_override("separation", 6)
	_pu_box.add_child(pu_host_row)
	pu_host_row.add_child(_mk_btn("CHECK STATUS", func() -> void: probe_persistent_server()))
	pu_host_row.add_child(_mk_btn("OPEN WEB UI", func() -> void: _pu_open_web_station()))
	var stop_pu_btn := _mk_btn("STOP LOCAL", func() -> void: _pu_stop_local_server())
	stop_pu_btn.add_theme_color_override("font_color", Color("ff8066"))
	pu_host_row.add_child(stop_pu_btn)

	var pu_cat_row := HBoxContainer.new()
	pu_cat_row.add_theme_constant_override("separation", 6)
	_pu_box.add_child(pu_cat_row)
	var pu_cat_lbl := Label.new()
	pu_cat_lbl.text = "STAR SYSTEM:"
	pu_cat_lbl.custom_minimum_size = Vector2(90, 0)
	pu_cat_row.add_child(pu_cat_lbl)
	_pu_cat_opt = OptionButton.new()
	_pu_cat_opt.name = "PersistentCatalogueSelect"
	_pu_cat_opt.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_pu_cat_opt.item_selected.connect(func(idx: int) -> void:
		if idx >= 0 and idx < _pu_cat_ids.size():
			select_pu_catalogue(_pu_cat_ids[idx])
	)
	pu_cat_row.add_child(_pu_cat_opt)
	var star_builder_btn := _mk_btn("STAR BUILDER", func() -> void: open_native_creator("cs06"))
	star_builder_btn.add_theme_color_override("font_color", Color("ffb275"))
	pu_cat_row.add_child(star_builder_btn)
	_load_custom_catalogues_from_overlay()

	_pu_box.add_child(HSeparator.new())
	var role_lbl := Label.new()
	role_lbl.text = "LOCAL PROFILE ROLE (AUTO-DETECTED TOKENS):"
	role_lbl.add_theme_font_size_override("font_size", 11)
	role_lbl.add_theme_color_override("font_color", Color("b8d7ee"))
	_pu_box.add_child(role_lbl)

	var role_row := HFlowContainer.new()
	role_row.add_theme_constant_override("h_separation", 6)
	role_row.add_theme_constant_override("v_separation", 4)
	_pu_box.add_child(role_row)
	for rname in ["captain", "crew", "pilot2", "admin"]:
		var rk := str(rname)
		var rb := _mk_btn(rk.to_upper(), func() -> void: _pu_select_local_role(rk))
		role_row.add_child(rb)
		_pu_role_btns[rk] = rb

	_pu_url_edit = _mk_input(_pu_box, "SERVER URL:", PU_LOCAL_URL)
	_pu_url_edit.name = "PersistentUrlEdit"
	_pu_url_edit.text_changed.connect(func(_t: String) -> void:
		_pu_probe_http.cancel_request()
		_pu_ships_http.cancel_request()
		_pu_probed_once = false
		_pu_last_online = false
		_pu_offline_warned = false
		_pu_tok_edit.clear()
		_pu_tok_dirty = false
		_pu_admin_token = ""
		_pu_local_tokens = {}
		_pu_refresh_role_buttons()
		_qs_btn.visible = _pu_uses_local_quickstart()
		_pu_status_lbl.text = "SERVER STATUS: Click CHECK STATUS"
	)
	_pu_tok_edit = _mk_input(_pu_box, "ACCOUNT TOKEN:", "")
	_pu_tok_edit.name = "PersistentTokenEdit"
	_pu_tok_edit.secret = true
	_pu_tok_edit.text_changed.connect(func(_t: String) -> void: _pu_tok_dirty = true)
	var pu_ship_row := HBoxContainer.new()
	pu_ship_row.add_theme_constant_override("separation", 6)
	_pu_box.add_child(pu_ship_row)
	var pu_ship_lbl := Label.new()
	pu_ship_lbl.text = "SHIP:"
	pu_ship_lbl.custom_minimum_size = Vector2(90, 0)
	pu_ship_row.add_child(pu_ship_lbl)
	_pu_ship_opt = OptionButton.new()
	_pu_ship_opt.name = "PersistentShipSelect"
	_pu_ship_opt.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_pu_ship_opt.tooltip_text = "Available controllable ships for this account on the Persistent Universe server"
	_pu_ship_opt.item_selected.connect(func(idx: int) -> void:
		if idx >= 0 and idx < _pu_ship_ids.size() and _pu_ship_edit != null:
			_pu_ship_edit.text = _pu_ship_ids[idx]
			_pu_ship_dirty = true
	)
	pu_ship_row.add_child(_pu_ship_opt)
	var pu_ship_ref := _mk_btn("REFRESH", func() -> void: fetch_pu_available_ships())
	pu_ship_ref.tooltip_text = "Query server for controllable player ships"
	pu_ship_row.add_child(pu_ship_ref)
	# Keep hidden compatibility LineEdit synced with dropdown selection for headless scripts/configs.
	_pu_ship_edit = LineEdit.new()
	_pu_ship_edit.name = "PersistentShipEdit"
	_pu_ship_edit.text = "hesper_01"
	_pu_ship_edit.visible = false
	_pu_ship_edit.text_changed.connect(func(_t: String) -> void: _pu_ship_dirty = true)
	_pu_box.add_child(_pu_ship_edit)
	_pu_set_ship_options([{"ship_id": "hesper_01", "display_name": "Hesper 01", "hull_id": "lab_courier", "controllable": true}], "hesper_01")

	var conn_pu_btn := _mk_btn("CONNECT PERSISTENT UNIVERSE", func() -> void: _pu_emit_connect())
	conn_pu_btn.add_theme_color_override("font_color", Color("8de4dd"))
	_pu_box.add_child(conn_pu_btn)

	_pu_probe_http = HTTPRequest.new()
	_pu_probe_http.timeout = 2.0
	_pu_probe_http.request_completed.connect(_on_pu_probe_completed)
	add_child(_pu_probe_http)
	_pu_ships_http = HTTPRequest.new()
	_pu_ships_http.timeout = 2.5
	_pu_ships_http.request_completed.connect(_on_pu_ships_completed)
	add_child(_pu_ships_http)
	_pu_load_saved_and_local_tokens()

	# Center transparent showcase spacer exposing the live 3D Tycho Drydock + outfitted player ship!
	var center_gap := Control.new()
	center_gap.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	center_gap.mouse_filter = Control.MOUSE_FILTER_IGNORE
	body.add_child(center_gap)

	# Right mission summary, outfit, difficulty, tools & launch (frosted glass)
	var right_p := _mk_glass_panel(Vector2(420, 0), "accent_teal", 0.74)
	body.add_child(right_p)
	var right_v := VBoxContainer.new()
	right_v.add_theme_constant_override("separation", 10)
	right_p.add_child(right_v)

	_detail_lbl = Label.new()
	_detail_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_detail_lbl.add_theme_font_size_override("font_size", 13)
	_detail_lbl.add_theme_color_override("font_color", Color("eef4ff"))
	right_v.add_child(_detail_lbl)

	_outfit_lbl = Label.new()
	_outfit_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_outfit_lbl.add_theme_font_size_override("font_size", 12)
	_outfit_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	right_v.add_child(_outfit_lbl)

	_diff_row = HBoxContainer.new()
	_diff_row.add_theme_constant_override("separation", 6)
	right_v.add_child(_diff_row)
	var dl := Label.new()
	dl.text = "DIFFICULTY:"
	_diff_row.add_child(dl)
	for dp in [["ROOKIE", "rookie"], ["SPACER", "spacer"], ["HARDCORE", "belter_hardcore"]]:
		var dkey := str(dp[1])
		var db := _mk_btn(str(dp[0]), func() -> void: _set_difficulty(dkey))
		_diff_row.add_child(db)
		_diff_btns[dkey] = db

	_attr_pack_row = HBoxContainer.new()
	_attr_pack_row.add_theme_constant_override("separation", 6)
	_attr_pack_row.visible = false
	right_v.add_child(_attr_pack_row)
	var apl := Label.new()
	apl.text = "RULES PACK:"
	_attr_pack_row.add_child(apl)
	_attr_pack_opt = OptionButton.new()
	_attr_pack_opt.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_attr_pack_opt.item_selected.connect(func(idx: int) -> void:
		if idx >= 0 and idx < _attr_pack_ids.size():
			select_attribute_pack(_attr_pack_ids[idx])
	)
	_attr_pack_row.add_child(_attr_pack_opt)
	var tune_b := _mk_btn("TUNER", func() -> void: open_native_creator("cs05"))
	tune_b.add_theme_color_override("font_color", Color("7ce8ff"))
	_attr_pack_row.add_child(tune_b)

	_crew_row = HBoxContainer.new()
	_crew_row.add_theme_constant_override("separation", 6)
	right_v.add_child(_crew_row)
	var cl := Label.new()
	cl.text = "CREW MODE:"
	_crew_row.add_child(cl)
	for cp in [["SOLO (ALL SEATS)", false], ["MULTI-CREW (1 SEAT)", true]]:
		var cval: bool = cp[1]
		var cb := _mk_btn(str(cp[0]), func() -> void: _set_crew_mode(cval))
		_crew_row.add_child(cb)
		_crew_btns[cval] = cb

	var tools_r := HBoxContainer.new()
	tools_r.add_theme_constant_override("separation", 6)
	right_v.add_child(tools_r)
	_drydock_btn = _mk_btn("DRYDOCK", func() -> void: open_subpanel("drydock"), "drydock_hull")
	tools_r.add_child(_drydock_btn)
	var creator_b := _mk_btn("CREATION SUITE", func() -> void: open_native_creator("cs01"), "reactor")
	creator_b.add_theme_color_override("font_color", Color("7ce8ff"))
	tools_r.add_child(creator_b)
	_reset_outfit_btn = _mk_btn("DEFAULT HULL", func() -> void:
		_custom_outfit = false
		_selected_loadout = "standard"
		_refresh_summary()
		_refresh_backdrop_ship()
	)
	_reset_outfit_btn.visible = false
	tools_r.add_child(_reset_outfit_btn)
	tools_r.add_child(_mk_btn("HOTAS", func() -> void: open_subpanel("hotas"), "vkb_stick"))
	tools_r.add_child(_mk_btn("SETTINGS", func() -> void: open_subpanel("settings"), "settings_gear"))
	tools_r.add_child(_mk_btn("QUIT", func() -> void: quit_requested.emit()))

	# A7 Cinematic Opening Controls (non-blocking: skip, mute, reduced-motion, reduced-flash)
	var intro_r := HFlowContainer.new()
	intro_r.name = "A7IntroControlRow"
	intro_r.add_theme_constant_override("h_separation", 6)
	intro_r.add_theme_constant_override("v_separation", 4)
	right_v.add_child(intro_r)
	_intro_skip_btn = _mk_btn("SKIP INTRO", func() -> void:
		if _intro_active:
			skip_intro_attract()
		else:
			_intro_skipped_session = false
			start_intro_attract(true)
	)
	_intro_skip_btn.name = "A7IntroSkipBtn"
	_intro_skip_btn.add_theme_color_override("font_color", Color("ffb275"))
	intro_r.add_child(_intro_skip_btn)
	_intro_mute_btn = _mk_btn("MUTE INTRO", func() -> void:
		set_intro_muted(not _intro_muted, true)
	)
	_intro_mute_btn.name = "A7IntroMuteBtn"
	intro_r.add_child(_intro_mute_btn)
	_intro_motion_btn = _mk_btn("REDUCED MOTION: OFF", func() -> void:
		set_intro_reduced_motion(not _intro_reduced_motion, true)
	)
	_intro_motion_btn.name = "A7IntroMotionBtn"
	intro_r.add_child(_intro_motion_btn)
	_intro_flash_btn = _mk_btn("REDUCED FLASH: OFF", func() -> void:
		set_intro_reduced_flash(not _intro_reduced_flash, true)
	)
	_intro_flash_btn.name = "A7IntroFlashBtn"
	intro_r.add_child(_intro_flash_btn)

	_rep_box = HBoxContainer.new()
	_rep_box.add_theme_constant_override("separation", 6)
	right_v.add_child(_rep_box)
	_replay_opt = OptionButton.new()
	_replay_opt.name = "ProvingReplaySelect"
	_replay_opt.custom_minimum_size = Vector2(160, 0)
	_replay_opt.item_selected.connect(func(idx: int) -> void:
		if idx > 0 and idx - 1 < _proving_replay_paths.size() and _replay_edit != null:
			_replay_edit.text = _proving_replay_paths[idx - 1]
	)
	_rep_box.add_child(_replay_opt)
	_replay_edit = LineEdit.new()
	_replay_edit.placeholder_text = "Path to a saved flight recording"
	_replay_edit.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_rep_box.add_child(_replay_edit)
	_rep_box.add_child(_mk_btn("REPLAY", func() -> void:
		var rp := _replay_edit.text.strip_edges()
		if not rp.is_empty():
			replay_requested.emit(rp)
	, "camera_eye"))
	var prov_btn := _mk_btn("PROVING & PACKS", func() -> void: open_native_creator("cs08"))
	prov_btn.add_theme_color_override("font_color", Color("ffb275"))
	_rep_box.add_child(prov_btn)
	reload_proving_replays()

	var spacer := Control.new()
	spacer.size_flags_vertical = Control.SIZE_EXPAND_FILL
	right_v.add_child(spacer)

	_status_lbl = Label.new()
	_status_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_status_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_status_lbl.add_theme_font_size_override("font_size", 11)
	_status_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	_status_lbl.text = ""
	right_v.add_child(_status_lbl)

	_launch_btn = _mk_btn("LAUNCH SORTIE", func() -> void: trigger_launch(), "helm_nav")
	_launch_btn.custom_minimum_size = Vector2(0, 44)
	_launch_btn.add_theme_font_size_override("font_size", 14)
	_launch_btn.add_theme_color_override("font_color", Color("62f5a8"))
	right_v.add_child(_launch_btn)

	# Sub-overlays
	drydock = DrydockHangar.new()
	drydock.visible = false
	drydock.selection_confirmed.connect(func(hid: String, lid: String) -> void:
		_selected_hull = hid
		_selected_loadout = lid
		_custom_outfit = true
		_refresh_backdrop_ship()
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
	drydock.creator_requested.connect(func() -> void:
		open_native_creator("cs01")
	)
	drydock.kitbash_requested.connect(func() -> void:
		open_native_creator("cs07")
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
	settings_panel.settings_changed.connect(func(cfg: Dictionary) -> void:
		apply_intro_preferences(cfg)
	)
	settings_panel.closed.connect(func() -> void:
		settings_panel.visible = false
		if _main_content != null:
			_main_content.visible = true
	)
	add_child(settings_panel)
	apply_intro_preferences(settings_panel.config)
	visibility_changed.connect(_on_menu_visibility_changed)
	launch_local_requested.connect(func(_c: Dictionary) -> void: stop_intro_attract(true))
	join_remote_requested.connect(func(_c: Dictionary) -> void: stop_intro_attract(true))
	join_persistent_requested.connect(func(_c: Dictionary) -> void: stop_intro_attract(true))
	replay_requested.connect(func(_p: String) -> void: stop_intro_attract(true))

	creation_suite = CreationSuiteWorkspace.new()
	creation_suite.name = "NativeCreationSuite"
	creation_suite.visible = false
	creation_suite.back_requested.connect(func() -> void:
		open_subpanel("")
		_reload_all_overlay_content()
	)
	creation_suite.open_web_requested.connect(func(st: String) -> void:
		open_creation_suite(false, st)
	)
	creation_suite.launch_sortie_requested.connect(func(cfg: Dictionary) -> void:
		open_subpanel("")
		_reload_all_overlay_content()
		launch_local_requested.emit(cfg)
	)
	creation_suite.launch_replay_requested.connect(func(tp: String) -> void:
		open_subpanel("")
		_reload_all_overlay_content()
		replay_requested.emit(tp)
	)
	add_child(creation_suite)

	_load_custom_scenarios_from_overlay()
	_load_custom_campaigns_from_overlay()
	_load_custom_attribute_packs_from_overlay()
	_set_difficulty(_selected_difficulty)
	_set_crew_mode(false)
	select_tab("campaign")
	if _intro_autoplay and not _intro_skipped_session:
		start_intro_attract(false)


func _build_intro_attract_layer() -> void:
	_intro_layer = Control.new()
	_intro_layer.name = "A7IntroAttractLayer"
	_intro_layer.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	_intro_layer.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_intro_layer.visible = false
	add_child(_intro_layer)

	_intro_poster = TextureRect.new()
	_intro_poster.name = "A7IntroPoster"
	_intro_poster.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	_intro_poster.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
	_intro_poster.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_COVERED
	_intro_poster.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_intro_poster.visible = false
	if ResourceLoader.exists(A7_INTRO_POSTER_PATH):
		var tex: Resource = ResourceLoader.load(A7_INTRO_POSTER_PATH)
		if tex is Texture2D:
			_intro_poster.texture = tex as Texture2D
	elif FileAccess.file_exists(A7_INTRO_POSTER_PATH):
		var img := Image.load_from_file(ProjectSettings.globalize_path(A7_INTRO_POSTER_PATH))
		if img != null and not img.is_empty():
			_intro_poster.texture = ImageTexture.create_from_image(img)
	_intro_layer.add_child(_intro_poster)

	_intro_video = VideoStreamPlayer.new()
	_intro_video.name = "A7IntroVideoPlayer"
	_intro_video.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	_intro_video.expand = true
	_intro_video.loop = true
	_intro_video.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_intro_video.visible = false
	_intro_layer.add_child(_intro_video)

	_intro_flash_scrim = ColorRect.new()
	_intro_flash_scrim.name = "A7IntroFlashScrim"
	_intro_flash_scrim.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	_intro_flash_scrim.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_intro_flash_scrim.color = Color(0.02, 0.03, 0.06, 0.24)
	_intro_layer.add_child(_intro_flash_scrim)


func _is_low_resource_or_mobile_intro() -> bool:
	if OS.has_feature("android") or OS.has_feature("mobile"):
		return true
	var tier := str(settings_panel.config.get("graphics_tier", "high")).to_lower() if settings_panel != null else "high"
	return tier == "compat"


func _load_intro_stream() -> VideoStream:
	if not FileAccess.file_exists(A7_INTRO_VIDEO_PATH):
		return null
	var st := VideoStreamTheora.new()
	st.file = A7_INTRO_VIDEO_PATH
	return st


func verify_intro_stream_loadable() -> Dictionary:
	var has_video := FileAccess.file_exists(A7_INTRO_VIDEO_PATH)
	var has_poster := FileAccess.file_exists(A7_INTRO_POSTER_PATH)
	var stream_ok := false
	if has_video:
		var st := _load_intro_stream()
		stream_ok = (st != null and st is VideoStreamTheora and st.file == A7_INTRO_VIDEO_PATH)
	return {
		"video_exists": has_video,
		"poster_exists": has_poster,
		"stream_loadable": stream_ok,
		"poster_texture_ready": _intro_poster != null and _intro_poster.texture != null,
	}


func start_intro_attract(user_requested: bool = false) -> void:
	if _intro_layer == null:
		return
	if not user_requested and (_intro_skipped_session or not _intro_autoplay):
		return
	var use_poster := _intro_reduced_motion or _is_low_resource_or_mobile_intro() or DisplayServer.get_name() == "headless"
	_intro_layer.visible = true
	_intro_active = true
	_intro_using_poster = use_poster
	if _intro_flash_scrim != null:
		_intro_flash_scrim.color = Color(0.02, 0.03, 0.06, 0.56 if _intro_reduced_flash else 0.24)
	if use_poster:
		if _intro_video != null:
			_intro_video.stop()
			_intro_video.stream = null
			_intro_video.visible = false
		if _intro_poster != null:
			_intro_poster.visible = (_intro_poster.texture != null)
	else:
		var st := _load_intro_stream()
		if st != null and _intro_video != null:
			_intro_video.stream = st
			_intro_video.volume_db = -80.0 if _intro_muted else -6.0
			_intro_video.visible = true
			if _intro_poster != null:
				_intro_poster.visible = false
			_intro_video.play()
		else:
			_intro_using_poster = true
			if _intro_poster != null:
				_intro_poster.visible = (_intro_poster.texture != null)
	_sync_intro_buttons()


func stop_intro_attract(release_stream: bool = true) -> void:
	_intro_active = false
	_intro_using_poster = false
	if _intro_video != null:
		_intro_video.stop()
		if release_stream:
			_intro_video.stream = null
		_intro_video.visible = false
	if _intro_poster != null:
		_intro_poster.visible = false
	if _intro_layer != null:
		_intro_layer.visible = false
	_sync_intro_buttons()


func skip_intro_attract() -> void:
	_intro_skipped_session = true
	stop_intro_attract(true)


func set_intro_muted(muted: bool, persist: bool = false) -> void:
	_intro_muted = muted
	if _intro_video != null:
		_intro_video.volume_db = -80.0 if _intro_muted else -6.0
	if persist and settings_panel != null:
		settings_panel.config["intro_muted"] = _intro_muted
		settings_panel.save_settings()
	_sync_intro_buttons()


func set_intro_reduced_motion(enabled: bool, persist: bool = false) -> void:
	_intro_reduced_motion = enabled
	if persist and settings_panel != null:
		settings_panel.config["reduced_motion"] = _intro_reduced_motion
		settings_panel.save_settings()
	if _intro_active:
		start_intro_attract(true)
	else:
		_sync_intro_buttons()


func set_intro_reduced_flash(enabled: bool, persist: bool = false) -> void:
	_intro_reduced_flash = enabled
	if _intro_flash_scrim != null:
		_intro_flash_scrim.color = Color(0.02, 0.03, 0.06, 0.56 if _intro_reduced_flash else 0.24)
	if persist and settings_panel != null:
		settings_panel.config["reduced_flash"] = _intro_reduced_flash
		settings_panel.save_settings()
	_sync_intro_buttons()


func apply_intro_preferences(cfg: Dictionary) -> void:
	_intro_autoplay = bool(cfg.get("intro_autoplay", true))
	_intro_muted = bool(cfg.get("intro_muted", false))
	_intro_reduced_motion = bool(cfg.get("reduced_motion", false))
	_intro_reduced_flash = bool(cfg.get("reduced_flash", false))
	if _intro_video != null:
		_intro_video.volume_db = -80.0 if _intro_muted else -6.0
	if _intro_flash_scrim != null:
		_intro_flash_scrim.color = Color(0.02, 0.03, 0.06, 0.56 if _intro_reduced_flash else 0.24)
	if not _intro_autoplay and _intro_active:
		stop_intro_attract(true)
	elif _intro_active:
		start_intro_attract(true)
	else:
		_sync_intro_buttons()


func _sync_intro_buttons() -> void:
	if _intro_skip_btn != null:
		_intro_skip_btn.text = "SKIP INTRO" if _intro_active else "PLAY INTRO"
	if _intro_mute_btn != null:
		_intro_mute_btn.text = "INTRO: MUTED" if _intro_muted else "MUTE INTRO"
	if _intro_motion_btn != null:
		_intro_motion_btn.text = "REDUCED MOTION: %s" % ("ON" if _intro_reduced_motion else "OFF")
	if _intro_flash_btn != null:
		_intro_flash_btn.text = "REDUCED FLASH: %s" % ("ON" if _intro_reduced_flash else "OFF")


func get_intro_attract_state() -> Dictionary:
	return {
		"active": _intro_active,
		"using_poster": _intro_using_poster,
		"video_playing": _intro_video != null and _intro_video.is_playing(),
		"video_stream_loaded": _intro_video != null and _intro_video.stream != null,
		"poster_visible": _intro_poster != null and _intro_poster.visible,
		"skipped_session": _intro_skipped_session,
		"muted": _intro_muted,
		"reduced_motion": _intro_reduced_motion,
		"reduced_flash": _intro_reduced_flash,
		"autoplay": _intro_autoplay,
	}


func _on_menu_visibility_changed() -> void:
	if not visible:
		stop_intro_attract(true)
	elif _intro_autoplay and not _intro_skipped_session:
		start_intro_attract(false)


func _build_3d_backdrop() -> void:
	var svc := SubViewportContainer.new()
	svc.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	svc.stretch = true
	svc.mouse_filter = Control.MOUSE_FILTER_IGNORE
	add_child(svc)

	_backdrop_vp = SubViewport.new()
	_backdrop_vp.own_world_3d = true
	_backdrop_vp.render_target_update_mode = SubViewport.UPDATE_WHEN_VISIBLE
	_backdrop_vp.size = Vector2i(1280, 720)
	svc.add_child(_backdrop_vp)

	var sun_l := DirectionalLight3D.new()
	sun_l.rotation_degrees = Vector3(-24.0, -38.0, 0.0)
	sun_l.light_color = Color("fff2dd")
	sun_l.light_energy = 2.4
	_backdrop_vp.add_child(sun_l)
	var sun_dir := (sun_l.basis.z).normalized()

	var rim_l := DirectionalLight3D.new()
	rim_l.rotation_degrees = Vector3(22.0, 145.0, 0.0)
	rim_l.light_color = Color("7ce8ff")
	rim_l.light_energy = 0.95
	_backdrop_vp.add_child(rim_l)

	var env := WorldEnvironment.new()
	var er := Environment.new()
	var sky := Sky.new()
	var smat := ShaderMaterial.new()
	smat.shader = DeepSpaceSkyShader
	smat.set_shader_parameter("sun_dir", sun_dir)
	smat.set_shader_parameter("milky_way_intensity", 0.92)
	smat.set_shader_parameter("sun_intensity", 3.6)
	sky.sky_material = smat
	sky.process_mode = Sky.PROCESS_MODE_QUALITY
	er.background_mode = Environment.BG_SKY
	er.sky = sky
	er.ambient_light_source = Environment.AMBIENT_SOURCE_SKY
	er.ambient_light_sky_contribution = 0.72
	er.ambient_light_energy = 0.75
	er.reflected_light_source = Environment.REFLECTION_SOURCE_SKY
	er.tonemap_mode = Environment.TONE_MAPPER_ACES
	er.tonemap_exposure = 1.08
	er.glow_enabled = DisplayServer.get_name() != "headless"
	er.glow_blend_mode = Environment.GLOW_BLEND_MODE_SOFTLIGHT
	er.glow_hdr_threshold = 1.12
	er.glow_intensity = 0.58
	er.glow_bloom = 0.22
	env.environment = er
	_backdrop_vp.add_child(env)

	_backdrop_cam = Camera3D.new()
	_backdrop_cam.fov = 48.0
	_backdrop_cam.near = 1.0
	_backdrop_cam.far = 25_000.0
	_backdrop_cam.look_at_from_position(Vector3(46.0, 18.0, 62.0), Vector3(-2.0, 0.0, -18.0), Vector3.UP)
	_backdrop_vp.add_child(_backdrop_cam)

	# Sunlit Voronoi-cratered Belt planetoid + shadowed dust ring in deep orbital background (1:1 scale)
	var p_root := Node3D.new()
	p_root.position = Vector3(-1150.0, 340.0, -3200.0)
	_backdrop_vp.add_child(p_root)
	var pmesh := SphereMesh.new()
	pmesh.radius = 740.0
	pmesh.height = 1480.0
	pmesh.radial_segments = 64
	pmesh.rings = 32
	var pmi := MeshInstance3D.new()
	pmi.mesh = pmesh
	var pmat := ShaderMaterial.new()
	pmat.shader = PlanetoidShader
	pmat.set_shader_parameter("sun_dir", sun_dir)
	pmi.material_override = pmat
	p_root.add_child(pmi)

	var rmesh := TorusMesh.new()
	rmesh.inner_radius = 0.72
	rmesh.outer_radius = 1.02
	rmesh.rings = 72
	rmesh.ring_segments = 8
	var rmi := MeshInstance3D.new()
	rmi.mesh = rmesh
	rmi.scale = Vector3(1850.0, 12.0, 1850.0)
	rmi.rotation = Vector3(0.24, 0.0, -0.14)
	var rmat := ShaderMaterial.new()
	rmat.shader = PlanetoidRingShader
	rmat.set_shader_parameter("sun_dir", sun_dir)
	rmi.material_override = rmat
	p_root.add_child(rmi)

	# Colossal 640 m / 260 m Ø Spinning Tycho Belt Station in true 1:1 mid-ground
	var sta := AssetLoader.load_glb_instance("res://assets/models/belt_station.glb", true)
	if sta != null:
		sta.position = Vector3(-560.0, 95.0, -760.0)
		sta.rotation_degrees = Vector3(12.0, -148.0, -6.0)
		AssetLoader.fit_node_to_length_m(sta, float(ScaleRegistry.structure_spec("belt_station").length_m), "z")
		_backdrop_vp.add_child(sta)
		_backdrop_station_drum = sta.find_child("CentrifugeDrum", true, false) as Node3D

	# Foreground player outfitted 1:1 hero ship gently station-keeping outside the 640 m Ring Station
	_backdrop_ship_pivot = Node3D.new()
	_backdrop_ship_pivot.position = Vector3(-2.0, -2.5, 0.0)
	_backdrop_ship_pivot.rotation_degrees = Vector3(4.0, -48.0, 3.0)
	_backdrop_vp.add_child(_backdrop_ship_pivot)
	_refresh_backdrop_ship()


func _backdrop_hull_id() -> String:
	if _custom_outfit:
		return _selected_hull
	return _default_hull(_selected_scenario)


func _refresh_backdrop_ship() -> void:
	if _backdrop_ship_pivot == null:
		return
	for ch in _backdrop_ship_pivot.get_children():
		_backdrop_ship_pivot.remove_child(ch)
		ch.free()
	var hid := _backdrop_hull_id()
	var vis_key := ScaleRegistry.visual_model_for_hull(hid)
	var ship := AssetLoader.load_glb_instance("res://assets/models/%s.glb" % vis_key, true)
	if ship != null:
		AssetLoader.fit_node_to_length_m(ship, float(ScaleRegistry.hull_spec(hid).length_m), "z")
		_backdrop_ship_pivot.add_child(ship)
	_update_backdrop_camera()


func _update_backdrop_camera() -> void:
	if _backdrop_cam == null:
		return
	var h_len := float(ScaleRegistry.hull_spec(_backdrop_hull_id()).get("length_m", 46.0))
	var d := maxf(36.0, h_len * 1.48)
	var cx := d * 0.68 + sin(_backdrop_time * 0.18) * (d * 0.06)
	var cy := d * 0.26 + cos(_backdrop_time * 0.22) * (d * 0.03)
	var cz := d * 0.94
	_backdrop_cam.look_at_from_position(Vector3(cx, cy, cz), Vector3(-2.0, 0.0, -h_len * 0.22), Vector3.UP)


func _process(delta: float) -> void:
	if not is_visible_in_tree():
		return
	if _intro_reduced_motion:
		return
	_backdrop_time += delta
	if _backdrop_station_drum != null:
		_backdrop_station_drum.rotate_z(delta * 0.22)
	if _backdrop_ship_pivot != null:
		_backdrop_ship_pivot.position.y = -2.5 + sin(_backdrop_time * 0.7) * 0.45
		_backdrop_ship_pivot.rotation.y = -0.84 + sin(_backdrop_time * 0.28) * 0.14
	_update_backdrop_camera()


func _mk_btn(txt: String, cb: Callable, icon_name: String = "") -> Button:
	var b := Button.new()
	b.text = txt
	b.focus_mode = Control.FOCUS_NONE
	b.add_theme_font_size_override("font_size", 11)
	if not icon_name.is_empty():
		var ic := ExpanseTheme.icon(icon_name, 0.58)
		if ic != null:
			b.icon = ic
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


func _mk_glass_panel(min_sz: Vector2, accent_key: String = "border_focus", alpha_v: float = 0.76) -> PanelContainer:
	var p := PanelContainer.new()
	p.custom_minimum_size = min_sz
	p.focus_mode = Control.FOCUS_NONE
	var sb := ExpanseTheme.make_panel_style(accent_key, "DEFAULT", 1, 12, alpha_v)
	p.add_theme_stylebox_override("panel", sb)
	return p


func _append_suite_fragment(url: String, suite_tab: String) -> String:
	var st := suite_tab.strip_edges().to_lower()
	if st.is_empty():
		return url
	if "#" in url:
		return url + "&suite=" + st.uri_encode()
	return url + "#suite=" + st.uri_encode()


func open_native_creator(suite_tab: String = "cs01", auto_connect: bool = true) -> void:
	## LS-04 (ADR-107): Open the native Godot Creation Suite workspace backed by Python `/api/v2/creator/*`.
	if creation_suite == null:
		return
	var target_url := "http://127.0.0.1:8780"
	var bearer_tok := ""
	var local_adm := ""
	var pu_mode := false
	if _pu_last_online and _pu_url_edit != null and not _pu_url_edit.text.strip_edges().is_empty():
		target_url = _pu_url_edit.text.strip_edges().trim_suffix("/")
		bearer_tok = _pu_tok_edit.text.strip_edges() if _pu_tok_edit != null else ""
		if _pu_is_local_url(target_url) and not _pu_admin_token.is_empty():
			local_adm = _pu_admin_token
		pu_mode = true
	creation_suite.configure_endpoint(target_url, bearer_tok, local_adm, pu_mode)
	creation_suite.switch_suite(suite_tab)
	open_subpanel("creator")
	if auto_connect and DisplayServer.get_name() != "headless":
		creation_suite.connect_and_refresh(not pu_mode)


func _reload_all_overlay_content() -> void:
	ScaleRegistry.clear_cache()
	_load_custom_scenarios_from_overlay()
	_load_custom_campaigns_from_overlay()
	_load_custom_attribute_packs_from_overlay()
	_load_custom_catalogues_from_overlay()
	reload_proving_replays()
	if drydock != null and drydock.has_method("reload_custom_hulls"):
		drydock.reload_custom_hulls()
	if _active_tab in ["campaign", "skirmish"]:
		select_tab(_active_tab)


func open_creation_suite(dry_run_only: bool = false, suite_tab: String = "") -> String:
	var url := "http://127.0.0.1:8780/creator"
	if _pu_last_online and _pu_url_edit != null:
		var pu_base := _pu_url_edit.text.strip_edges().trim_suffix("/")
		if not pu_base.is_empty():
			url = pu_base + "/creator"
			var tok := _pu_tok_edit.text.strip_edges() if _pu_tok_edit != null else ""
			if not tok.is_empty():
				url += "#token=" + tok.uri_encode()
			if _pu_is_local_url(pu_base) and not _pu_admin_token.is_empty():
				url += ("&" if "#" in url else "#") + "admin_token=" + _pu_admin_token.uri_encode()
			url = _append_suite_fragment(url, suite_tab)
			if not dry_run_only and DisplayServer.get_name() != "headless":
				OS.shell_open(url)
			if _status_lbl != null:
				_status_lbl.text = "CREATION SUITE OPENED: %s" % url
			return url
	if not dry_run_only and not OS.has_feature("mobile"):
		var repo_root := ProjectSettings.globalize_path("res://").path_join("..")
		var py_boot := "import sys; sys.path.insert(0, %s); from flight_lab.creation_cli import main; raise SystemExit(main(['quickstart']))" % JSON.stringify(repo_root)
		var out: Array = []
		var code := OS.execute("python3", ["-c", py_boot], out, true)
		if code == 0 and out.size() > 0:
			var parsed: Variant = JSON.parse_string(str(out[0]).strip_edges())
			if parsed is Dictionary and (parsed as Dictionary).has("creator_url"):
				url = str((parsed as Dictionary)["creator_url"])
	url = _append_suite_fragment(url, suite_tab)
	if not dry_run_only and DisplayServer.get_name() != "headless":
		OS.shell_open(url)
	if _status_lbl != null:
		_status_lbl.text = "CREATION SUITE READY: %s" % url
	return url


func _is_stock_menu_scenario(sid: String) -> bool:
	if sid in ["sector_sandbox_v2", "tactical_lesson_01", "tactical_weapons_01"]:
		return true
	for item in CAMPAIGN_LIST:
		if str(item[0]) == sid:
			return true
	for item in SKIRMISH_LIST:
		if str(item[0]) == sid:
			return true
	for item in TACTICAL_DRILLS:
		if str(item[0]) == sid:
			return true
	return false


func _load_custom_scenarios_from_overlay() -> Array:
	_custom_scenario_hulls.clear()
	custom_scenario_count = 0
	var scen_dir := ScaleRegistry.resolve_content_dir().path_join("scenarios")
	var da := DirAccess.open(scen_dir)
	if da == null:
		return []
	var fnames := PackedStringArray()
	da.list_dir_begin()
	while true:
		var fn := da.get_next()
		if fn.is_empty():
			break
		if not da.current_is_dir() and fn.ends_with(".json"):
			fnames.push_back(fn)
	da.list_dir_end()
	fnames.sort()
	var items: Array = []
	for fn in fnames:
		var full_path := scen_dir.path_join(fn)
		var raw := FileAccess.get_file_as_string(full_path)
		if raw.is_empty():
			continue
		var parsed: Variant = JSON.parse_string(raw)
		if not (parsed is Dictionary):
			continue
		var d: Dictionary = parsed
		var sid := str(d.get("scenario_id", fn.trim_suffix(".json"))).strip_edges()
		if sid.is_empty() or _is_stock_menu_scenario(sid) or "/" in sid or "\\" in sid or ".." in sid:
			continue
		if not d.has("objective"):
			continue
		var title := str(d.get("title", sid)).strip_edges()
		if title.is_empty():
			title = sid
		var hid := "corvette_escort"
		if d.get("ships") is Array and not (d["ships"] as Array).is_empty() and (d["ships"] as Array)[0] is Dictionary:
			hid = str(((d["ships"] as Array)[0] as Dictionary).get("hull_id", hid)).strip_edges()
		elif d.get("ship") is Dictionary:
			hid = str((d["ship"] as Dictionary).get("hull_id", hid)).strip_edges()
		if hid.is_empty():
			hid = "corvette_escort"
		_custom_scenario_hulls[sid] = hid
		_manifest_brief_cache.erase(sid)
		items.append([sid, "[CUSTOM] " + title])
	custom_scenario_count = items.size()
	return items


func reload_custom_scenarios() -> int:
	ScaleRegistry.clear_cache()
	var items := _load_custom_scenarios_from_overlay()
	if _active_tab == "skirmish":
		select_tab("skirmish")
	return items.size()


func _load_custom_campaigns_from_overlay() -> Dictionary:
	_custom_campaigns.clear()
	custom_campaign_count = 0
	var camp_dir := ScaleRegistry.resolve_content_dir().path_join("campaigns")
	var da := DirAccess.open(camp_dir)
	if da == null:
		if active_campaign_id != "iron_in_the_dust":
			active_campaign_id = "iron_in_the_dust"
		return {}
	var fnames := PackedStringArray()
	da.list_dir_begin()
	while true:
		var fn := da.get_next()
		if fn.is_empty():
			break
		if not da.current_is_dir() and fn.ends_with(".json"):
			fnames.push_back(fn)
	da.list_dir_end()
	fnames.sort()
	for fn in fnames:
		var raw := FileAccess.get_file_as_string(camp_dir.path_join(fn))
		if raw.is_empty():
			continue
		var parsed: Variant = JSON.parse_string(raw)
		if not (parsed is Dictionary):
			continue
		var d: Dictionary = parsed
		var cid := str(d.get("campaign_id", fn.trim_suffix(".json"))).strip_edges()
		if cid.is_empty() or cid == "iron_in_the_dust" or "/" in cid or "\\" in cid or ".." in cid:
			continue
		if not (d.get("missions") is Array) or (d["missions"] as Array).is_empty():
			continue
		_custom_campaigns[cid] = d
	custom_campaign_count = _custom_campaigns.size()
	if active_campaign_id != "iron_in_the_dust" and not _custom_campaigns.has(active_campaign_id):
		active_campaign_id = "iron_in_the_dust"
	return _custom_campaigns


func reload_custom_campaigns() -> int:
	ScaleRegistry.clear_cache()
	_load_custom_scenarios_from_overlay()
	_load_custom_campaigns_from_overlay()
	if _active_tab == "campaign":
		select_tab("campaign")
	return custom_campaign_count


func select_campaign(cid: String) -> void:
	var target := cid.strip_edges()
	if target == "iron_in_the_dust" or _custom_campaigns.has(target):
		active_campaign_id = target
	else:
		active_campaign_id = "iron_in_the_dust"
	if _active_tab == "campaign":
		select_tab("campaign")


func _load_custom_attribute_packs_from_overlay() -> Dictionary:
	_custom_attribute_packs.clear()
	custom_attribute_pack_count = 0
	var attr_dir := ScaleRegistry.resolve_content_dir().path_join("attributes")
	var da := DirAccess.open(attr_dir)
	if da != null:
		var fnames := PackedStringArray()
		da.list_dir_begin()
		while true:
			var fn := da.get_next()
			if fn.is_empty():
				break
			if not da.current_is_dir() and fn.ends_with(".json"):
				fnames.push_back(fn)
		da.list_dir_end()
		fnames.sort()
		for fn in fnames:
			var raw := FileAccess.get_file_as_string(attr_dir.path_join(fn))
			if raw.is_empty():
				continue
			var parsed: Variant = JSON.parse_string(raw)
			if not (parsed is Dictionary):
				continue
			var d: Dictionary = parsed
			var pid := str(d.get("pack_id", fn.trim_suffix(".json"))).strip_edges()
			if pid.is_empty() or pid == "stock_canonical" or "/" in pid or "\\" in pid or ".." in pid:
				continue
			if not (d.get("factions") is Dictionary) or not (d.get("difficulty_presets") is Dictionary):
				continue
			_custom_attribute_packs[pid] = d
	custom_attribute_pack_count = _custom_attribute_packs.size()
	if active_attribute_pack_id != "stock_canonical" and not _custom_attribute_packs.has(active_attribute_pack_id):
		active_attribute_pack_id = "stock_canonical"
	_refresh_attribute_pack_selector()
	return _custom_attribute_packs


func _refresh_attribute_pack_selector() -> void:
	_attr_pack_ids.clear()
	if _attr_pack_opt == null or _attr_pack_row == null:
		return
	_attr_pack_opt.clear()
	_attr_pack_ids.push_back("stock_canonical")
	_attr_pack_opt.add_item("[STOCK] Canonical Balance & Economy")
	var cids := _custom_attribute_packs.keys()
	cids.sort()
	for pid_v in cids:
		var pid := str(pid_v)
		var d: Dictionary = _custom_attribute_packs[pid]
		var title := str(d.get("title", pid)).strip_edges()
		_attr_pack_ids.push_back(pid)
		_attr_pack_opt.add_item("[CUSTOM] " + title)
	_attr_pack_row.visible = custom_attribute_pack_count > 0 and _active_tab not in ["persistent", "multiplayer"]
	var sel_idx := _attr_pack_ids.find(active_attribute_pack_id)
	_attr_pack_opt.select(sel_idx if sel_idx >= 0 else 0)


func reload_custom_attribute_packs() -> int:
	ScaleRegistry.clear_cache()
	_load_custom_attribute_packs_from_overlay()
	return custom_attribute_pack_count


func select_attribute_pack(pid: String) -> void:
	var target := pid.strip_edges()
	if target == "stock_canonical" or _custom_attribute_packs.has(target):
		active_attribute_pack_id = target
	else:
		active_attribute_pack_id = "stock_canonical"
	_refresh_attribute_pack_selector()


func _load_custom_catalogues_from_overlay() -> Dictionary:
	_custom_catalogues.clear()
	custom_catalogue_count = 0
	var stock_cat_ids := ["sol", "ceres", "pu-sol-system-v1", "pu-sol-ceres-v1", "stock_sol", "stock_ceres"]
	var cat_dir := ScaleRegistry.resolve_content_dir().path_join("catalogues")
	var da := DirAccess.open(cat_dir)
	if da != null:
		var fnames := PackedStringArray()
		da.list_dir_begin()
		while true:
			var fn := da.get_next()
			if fn.is_empty():
				break
			if not da.current_is_dir() and fn.ends_with(".json"):
				fnames.push_back(fn)
		da.list_dir_end()
		fnames.sort()
		for fn in fnames:
			var raw := FileAccess.get_file_as_string(cat_dir.path_join(fn))
			if raw.is_empty():
				continue
			var parsed: Variant = JSON.parse_string(raw)
			if not (parsed is Dictionary):
				continue
			var d: Dictionary = parsed
			var cid := str(d.get("catalogue_id", fn.trim_suffix(".json"))).strip_edges().to_lower()
			if cid.is_empty() or cid in stock_cat_ids or "/" in cid or "\\" in cid or ".." in cid:
				continue
			if not (d.get("bodies") is Array) or (d["bodies"] as Array).is_empty():
				continue
			if not (d.get("stations") is Array) or (d["stations"] as Array).is_empty():
				continue
			_custom_catalogues[cid] = d
	custom_catalogue_count = _custom_catalogues.size()
	if active_pu_catalogue_id not in ["sol", "ceres"] and not _custom_catalogues.has(active_pu_catalogue_id):
		active_pu_catalogue_id = "sol"
	_refresh_pu_catalogue_selector()
	return _custom_catalogues


func _refresh_pu_catalogue_selector() -> void:
	_pu_cat_ids.clear()
	if _pu_cat_opt == null:
		return
	_pu_cat_opt.clear()
	_pu_cat_ids.push_back("sol")
	_pu_cat_opt.add_item("[STOCK] Full Solar System (sol)")
	_pu_cat_ids.push_back("ceres")
	_pu_cat_opt.add_item("[STOCK] Dawn Ceres Sector (ceres)")
	var cids := _custom_catalogues.keys()
	cids.sort()
	for cid_v in cids:
		var cid := str(cid_v)
		var d: Dictionary = _custom_catalogues[cid]
		var title := str(d.get("title", cid)).strip_edges()
		_pu_cat_ids.push_back(cid)
		_pu_cat_opt.add_item("[CUSTOM] %s (%s)" % [title, cid])
	var sel_idx := _pu_cat_ids.find(active_pu_catalogue_id)
	_pu_cat_opt.select(sel_idx if sel_idx >= 0 else 0)


func reload_custom_catalogues() -> int:
	ScaleRegistry.clear_cache()
	_load_custom_catalogues_from_overlay()
	return custom_catalogue_count


func select_pu_catalogue(cid: String) -> void:
	var target := cid.strip_edges().to_lower()
	if target in ["sol", "ceres"] or _custom_catalogues.has(target):
		active_pu_catalogue_id = target
	else:
		active_pu_catalogue_id = "sol"
	_refresh_pu_catalogue_selector()


func _is_custom_hull_compatible(scenario_id: String, hull_id: String) -> String:
	if scenario_id == "tactical_lesson_01":
		return "Tactical Lesson uses its assigned range vessel and instruments."
	for drill in TACTICAL_DRILLS:
		if drill[0] == scenario_id:
			return "Operations drill uses its assigned ship and equipment."
	if ScaleRegistry.FALLBACK_HULLS.has(hull_id):
		if scenario_id == "rescue_01" and hull_id not in WINCH_HULLS:
			return "Rescue requires tether winch (using mission default hull)"
		if scenario_id in ["encounter_01", "orbital_skirmish_01"] and hull_id not in COMBAT_HULLS:
			return "Encounter requires offensive/PD hardpoints (using mission default hull)"
	elif ScaleRegistry.has_hull(hull_id):
		var hp: Dictionary = ScaleRegistry.hull_spec(hull_id).get("hardpoints", {})
		if scenario_id == "rescue_01" and int(hp.get("tether_winch", 0)) < 1:
			return "Rescue requires tether winch (using mission default hull)"
		if scenario_id in ["encounter_01", "orbital_skirmish_01"] and int(hp.get("pd_turrets", 0)) < 1 and int(hp.get("railguns", 0)) < 1:
			return "Encounter requires offensive/PD hardpoints (using mission default hull)"
	return ""


func _default_hull(scenario_id: String) -> String:
	if _active_tab == "campaign" and _active_campaign_node_hulls.has(scenario_id):
		return str(_active_campaign_node_hulls[scenario_id])
	if _custom_scenario_hulls.has(scenario_id):
		return str(_custom_scenario_hulls[scenario_id])
	for drill in TACTICAL_DRILLS:
		if drill[0] == scenario_id:
			return drill[2]
	return str(SCENARIO_DEFAULT_HULL.get(scenario_id, "corvette_escort"))


func build_launch_config() -> Dictionary:
	var seed_v := int(_seed_edit.text) if (_seed_edit != null and _seed_edit.text.is_valid_int()) else _sandbox_seed
	var use_custom := _custom_outfit and _is_custom_hull_compatible(_selected_scenario, _selected_hull).is_empty()
	var cfg := {
		"scenario": _selected_scenario,
		"hull": _selected_hull if use_custom else "",
		"loadout": _selected_loadout if use_custom else "",
		"difficulty": _selected_difficulty,
		"seed": seed_v,
		"crew": _crew_mode,
	}
	if _active_tab == "campaign":
		cfg["campaign_id"] = active_campaign_id
	if active_attribute_pack_id != "stock_canonical" and _custom_attribute_packs.has(active_attribute_pack_id):
		cfg["attribute_pack"] = active_attribute_pack_id
	return cfg


func trigger_launch() -> void:
	if _launching:
		return
	if _active_tab == "persistent":
		if _pu_uses_local_quickstart() and (not _pu_last_online or _pu_tok_edit.text.strip_edges().is_empty()):
			_pu_quickstart_and_connect()
		else:
			_pu_emit_connect()
		return
	if _active_tab == "multiplayer":
		_multi_emit_connect()
		return
	var cfg := build_launch_config()
	set_launching(true)
	set_launch_status("Preparing %s…" % _mission_name(), false)
	launch_local_requested.emit(cfg)


func set_launching(busy: bool) -> void:
	_launching = busy
	if _launch_btn != null:
		_launch_btn.disabled = busy
		if busy:
			_launch_btn.text = "LAUNCHING…"
		elif _active_tab == "persistent":
			_launch_btn.text = "ENTER PERSISTENT UNIVERSE"
		elif _active_tab == "multiplayer":
			_launch_btn.text = "JOIN REMOTE SQUADRON"
		else:
			_launch_btn.text = "LAUNCH SORTIE"


func set_launch_status(msg: String, is_error: bool = false) -> void:
	if _status_lbl == null:
		return
	_status_lbl.text = msg
	_status_lbl.add_theme_color_override("font_color", Color("fd826b") if is_error else Color("8de4dd"))


func has_open_subpanel() -> bool:
	return (drydock != null and drydock.visible) or (hotas_wizard != null and hotas_wizard.visible) or (settings_panel != null and settings_panel.visible) or (creation_suite != null and creation_suite.visible)


func close_subpanels() -> void:
	open_subpanel("")


func select_tab(tab: String) -> void:
	var t := tab.to_lower()
	if t in ["drydock", "hotas", "settings", "creator"]:
		open_subpanel(t)
		return
	_active_tab = t
	for tk in _tab_btns:
		(_tab_btns[tk] as Button).add_theme_color_override("font_color", Color("62f5a8") if tk == _active_tab else Color("d2dce9"))
	for b in _scenario_btns:
		b.queue_free()
	for child in _scenario_list_box.get_children():
		child.queue_free()
	_optional_box = null
	_optional_toggle_btn = null
	_optional_expanded = false
	_scenario_btns.clear()
	_scenario_btn_map.clear()
	var show_scenarios := _active_tab in ["campaign", "skirmish"]
	var show_sortie_cfg := not (_active_tab in ["persistent", "multiplayer"])
	if _scenario_scroll != null:
		_scenario_scroll.visible = show_scenarios
	_scenario_list_box.visible = show_scenarios
	_sandbox_box.visible = (_active_tab == "sandbox")
	_multi_box.visible = (_active_tab == "multiplayer")
	if _pu_box != null:
		_pu_box.visible = (_active_tab == "persistent")
	for ctrl in [_diff_row, _crew_row, _drydock_btn, _rep_box, _outfit_lbl]:
		if ctrl != null:
			(ctrl as Control).visible = show_sortie_cfg
	if _attr_pack_row != null:
		_attr_pack_row.visible = show_sortie_cfg and custom_attribute_pack_count > 0
	if _reset_outfit_btn != null:
		_reset_outfit_btn.visible = show_sortie_cfg and _custom_outfit
	if _active_tab == "persistent":
		_load_custom_catalogues_from_overlay()
		_pu_load_saved_and_local_tokens()
		probe_persistent_server()
	if _launch_btn != null and not _launching:
		if _active_tab == "persistent":
			_launch_btn.text = "ENTER PERSISTENT UNIVERSE"
		elif _active_tab == "multiplayer":
			_launch_btn.text = "JOIN REMOTE SQUADRON"
		else:
			_launch_btn.text = "LAUNCH SORTIE"

	if _active_tab == "campaign":
		_load_custom_scenarios_from_overlay()
		_load_custom_campaigns_from_overlay()
		_active_campaign_node_hulls.clear()
		_active_campaign_node_briefs.clear()
		_active_campaign_node_branches.clear()
		var story_btn := _mk_btn("OPEN STORY & CAMPAIGN EDITOR (NATIVE)", func() -> void:
			open_native_creator("cs03")
		, "command_c2")
		story_btn.alignment = HORIZONTAL_ALIGNMENT_LEFT
		story_btn.add_theme_color_override("font_color", Color("ffb275"))
		_scenario_list_box.add_child(story_btn)
		if custom_campaign_count > 0:
			var arc_hdr := Label.new()
			arc_hdr.text = "STORY CAMPAIGN ARCS (%d CUSTOM)" % custom_campaign_count
			arc_hdr.add_theme_font_size_override("font_size", 11)
			arc_hdr.add_theme_color_override("font_color", Color("ffb275"))
			_scenario_list_box.add_child(arc_hdr)
			var stock_arc_btn := _mk_btn(("▸ " if active_campaign_id == "iron_in_the_dust" else "") + "Iron in the Dust (14 Missions)", func() -> void:
				select_campaign("iron_in_the_dust")
			)
			stock_arc_btn.alignment = HORIZONTAL_ALIGNMENT_LEFT
			stock_arc_btn.add_theme_color_override("font_color", Color("62f5a8") if active_campaign_id == "iron_in_the_dust" else Color("d8e2f0"))
			_scenario_list_box.add_child(stock_arc_btn)
			for cid_k in _custom_campaigns.keys():
				var cid_s := str(cid_k)
				var cdoc_i: Dictionary = _custom_campaigns[cid_s]
				var m_cnt := (cdoc_i.get("missions", []) as Array).size()
				var c_lbl := "[CUSTOM] %s (%d Missions)" % [str(cdoc_i.get("title", cid_s)), m_cnt]
				var c_btn := _mk_btn(("▸ " if active_campaign_id == cid_s else "") + c_lbl, func() -> void:
					select_campaign(cid_s)
				)
				c_btn.alignment = HORIZONTAL_ALIGNMENT_LEFT
				c_btn.add_theme_color_override("font_color", Color("62f5a8") if active_campaign_id == cid_s else Color("8de4dd"))
				_scenario_list_box.add_child(c_btn)
		if active_campaign_id != "iron_in_the_dust" and _custom_campaigns.has(active_campaign_id):
			var cdoc: Dictionary = _custom_campaigns[active_campaign_id]
			var raw_ms: Array = cdoc.get("missions", [])
			var custom_camp_items: Array = []
			var entry_nid := str(cdoc.get("entry_node_id", ""))
			var entry_sid := ""
			for idx_m in range(raw_ms.size()):
				if not (raw_ms[idx_m] is Dictionary):
					continue
				var m: Dictionary = raw_ms[idx_m]
				var sid_m := str(m.get("scenario_id", "")).strip_edges()
				if sid_m.is_empty():
					continue
				var nid_m := str(m.get("node_id", sid_m)).strip_edges()
				if nid_m == entry_nid or entry_sid.is_empty():
					if entry_sid.is_empty() or nid_m == entry_nid:
						entry_sid = sid_m
				var act_n := int(m.get("act", 1))
				var m_num := int(m.get("mission_num", idx_m + 1))
				var m_ttl := str(m.get("title", sid_m)).strip_edges()
				var rules_m: Array = m.get("next_mission_rules", []) if (m.get("next_mission_rules") is Array) else []
				var tag_b := " [BRANCH]" if not rules_m.is_empty() else ""
				custom_camp_items.append([sid_m, "Act %d · M%d · %s%s" % [act_n, m_num, m_ttl, tag_b]])
				_active_campaign_node_hulls[sid_m] = str(m.get("default_hull", "corvette_escort")).strip_edges()
				_active_campaign_node_briefs[sid_m] = str(m.get("brief", "")).strip_edges()
				var b_parts := PackedStringArray()
				for r_v in rules_m:
					if r_v is Dictionary:
						var rd: Dictionary = r_v
						b_parts.push_back("%s -> %s" % [str(rd.get("label", "Branch")), str(rd.get("next_node_id", "END"))])
				var def_nxt := str(m.get("default_next_node_id", "")).strip_edges()
				if not def_nxt.is_empty() and def_nxt != "null":
					b_parts.push_back("Default -> " + def_nxt)
				if not b_parts.is_empty():
					_active_campaign_node_branches[sid_m] = " | ".join(b_parts)
			_selected_scenario = entry_sid if not entry_sid.is_empty() else "campaign_m01"
			_populate_list(custom_camp_items)
		else:
			_selected_scenario = "campaign_m01"
			_populate_list(CAMPAIGN_LIST)
	elif _active_tab == "skirmish":
		_selected_scenario = "shakedown_00"
		var custom_items := _load_custom_scenarios_from_overlay()
		var editor_btn := _mk_btn("OPEN MISSION EDITOR (NATIVE)", func() -> void:
			open_native_creator("cs02")
		, "sector_gate")
		editor_btn.alignment = HORIZONTAL_ALIGNMENT_LEFT
		editor_btn.add_theme_color_override("font_color", Color("ffb275"))
		_scenario_list_box.add_child(editor_btn)
		if not custom_items.is_empty():
			var cust_hdr := Label.new()
			cust_hdr.text = "CUSTOM MISSIONS · CREATION SUITE (%d)" % custom_items.size()
			cust_hdr.add_theme_font_size_override("font_size", 11)
			cust_hdr.add_theme_color_override("font_color", Color("ffb275"))
			_scenario_list_box.add_child(cust_hdr)
			_populate_list(custom_items)
		var rec_hdr := Label.new()
		rec_hdr.text = "RECOMMENDED PATH"
		rec_hdr.add_theme_font_size_override("font_size", 11)
		rec_hdr.add_theme_color_override("font_color", Color("62f5a8"))
		_scenario_list_box.add_child(rec_hdr)
		var recommended := [
			["shakedown_00", "1. Flight Tutorial · Ship Shakedown (12 lessons)"],
			["tactical_lesson_01", "2A. Tactical CIC · Sensors, Probes & Defences"],
			["tactical_weapons_01", "2B. Tactical Weapons · Missiles, Torpedoes & Railgun"],
			["knife_fight_01", "3. Knife Fight · Valkyrie Pass Missile & PDC Duel"],
		]
		_populate_list(recommended)
		var opt_items := []
		for it in SKIRMISH_LIST:
			var sid := str(it[0])
			if sid in ["shakedown_00", "knife_fight_01"]:
				continue
			opt_items.append([sid, "Optional · " + str(it[1])])
		for d in TACTICAL_DRILLS:
			opt_items.append([str(d[0]), "Optional · " + str(d[1])])
		_optional_toggle_btn = _mk_btn("OPTIONAL & EXPERIMENTAL (%d) ▸" % opt_items.size(), func() -> void:
			_optional_expanded = not _optional_expanded
			if _optional_box != null:
				_optional_box.visible = _optional_expanded
			if _optional_toggle_btn != null:
				_optional_toggle_btn.text = ("OPTIONAL & EXPERIMENTAL (%d) ▾" if _optional_expanded else "OPTIONAL & EXPERIMENTAL (%d) ▸") % opt_items.size()
		)
		_optional_toggle_btn.alignment = HORIZONTAL_ALIGNMENT_LEFT
		_optional_toggle_btn.add_theme_color_override("font_color", Color("8de4dd"))
		_scenario_list_box.add_child(_optional_toggle_btn)
		_optional_box = VBoxContainer.new()
		_optional_box.visible = false
		_optional_box.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		_optional_box.add_theme_constant_override("separation", 4)
		_scenario_list_box.add_child(_optional_box)
		_populate_list(opt_items, _optional_box)
	elif _active_tab == "sandbox":
		_selected_scenario = "sector_sandbox_v2"
	_refresh_summary()
	_refresh_backdrop_ship()


func _populate_list(items: Array, container: Control = null) -> void:
	var target_box: Control = container if container != null else _scenario_list_box
	for item in items:
		var sid := str(item[0])
		var lbl := str(item[1])
		var b := _mk_btn(lbl, func() -> void:
			select_scenario(sid)
		)
		b.set_meta("raw_label", lbl)
		b.alignment = HORIZONTAL_ALIGNMENT_LEFT
		target_box.add_child(b)
		_scenario_btns.push_back(b)
		_scenario_btn_map[sid] = b


func select_scenario(sid: String) -> void:
	_selected_scenario = sid
	if _optional_box != null and _scenario_btn_map.has(sid) and _optional_box.is_ancestor_of(_scenario_btn_map[sid]):
		_optional_expanded = true
		_optional_box.visible = true
		if _optional_toggle_btn != null:
			_optional_toggle_btn.text = _optional_toggle_btn.text.replace("▸", "▾")
	set_launch_status("", false)
	_refresh_summary()
	_refresh_backdrop_ship()


func _set_difficulty(diff: String) -> void:
	_selected_difficulty = diff
	for dk in _diff_btns:
		(_diff_btns[dk] as Button).add_theme_color_override("font_color", Color("ffb275") if dk == _selected_difficulty else Color("c8d3e6"))
	_refresh_summary()


func _set_crew_mode(is_crew: bool) -> void:
	_crew_mode = is_crew
	for ck in _crew_btns:
		(_crew_btns[ck] as Button).add_theme_color_override("font_color", Color("62f5a8") if ck == _crew_mode else Color("c8d3e6"))
	_refresh_summary()


func _set_multi_station(st: String) -> void:
	_station_val = st
	for sk in _station_btns:
		(_station_btns[sk] as Button).add_theme_color_override("font_color", Color("62f5a8") if sk == _station_val else Color("c8d3e6"))


func _mission_name() -> String:
	if _scenario_btn_map.has(_selected_scenario):
		return str(_scenario_btn_map[_selected_scenario].get_meta("raw_label"))
	if _selected_scenario == "sector_sandbox_v2":
		return "Living Belt Sandbox"
	return ReadoutLabels.text(_selected_scenario)


func _load_manifest_meta(sid: String) -> Dictionary:
	if sid.is_empty():
		return {}
	if _manifest_brief_cache.has(sid) and _manifest_brief_cache[sid] is Dictionary:
		return _manifest_brief_cache[sid] as Dictionary
	var path := ProjectSettings.globalize_path("res://").path_join("../flight_lab/scenarios/manifests/%s.json" % sid)
	if not FileAccess.file_exists(path):
		var custom_path := ScaleRegistry.resolve_content_dir().path_join("scenarios/%s.json" % sid)
		if FileAccess.file_exists(custom_path):
			path = custom_path
	var meta := {"briefing": "", "role_hint": "", "win_conditions": [], "loss_conditions": []}
	if FileAccess.file_exists(path):
		var raw := FileAccess.get_file_as_string(path)
		var parsed: Variant = JSON.parse_string(raw)
		if parsed is Dictionary:
			var d: Dictionary = parsed
			var brief := str(d.get("briefing", "")).strip_edges()
			if brief.is_empty():
				var narr: Variant = d.get("narrative", {})
				if narr is Dictionary:
					brief = str((narr as Dictionary).get("briefing", "")).strip_edges()
			meta["briefing"] = brief
			meta["role_hint"] = str(d.get("role_hint", "")).strip_edges()
			if d.get("win_conditions") is Array:
				meta["win_conditions"] = d["win_conditions"]
			if d.get("loss_conditions") is Array:
				meta["loss_conditions"] = d["loss_conditions"]
	_manifest_brief_cache[sid] = meta
	return meta


func _load_manifest_briefing(sid: String) -> String:
	return str(_load_manifest_meta(sid).get("briefing", ""))


func _briefing() -> String:
	match _selected_scenario:
		"shakedown_00":
			return "Learn the ship one system at a time, from your first turn to docking at Ceres. Press Enter to take the helm after launch. Training reserves keep RCS thrusters fed throughout this flight."
		"tactical_lesson_01":
			return "Spotlight-guided Lesson 2A on an automated range ship. Explore the 3D CIC view, launch a Recon Probe toward a distant heat flare, pulse Active LIDAR to lock cold tracks, spot frozen Last Known ghosts, and defend against a practice seeker."
		"tactical_weapons_01":
			return "Spotlight-guided Lesson 2B live-fire weapons range (zero Helm workload). Lock hostile targets, aim specific subsystems (DRV / RCT), fire 2× missile ripples, launch heavy guided torpedoes, and order Align & Fire Rail on the spinal railgun."
		"probe_ambush_01":
			return "Ceres Shadow Ambush: an asteroid blocks direct line-of-sight to a hidden raider. Launch flanking Recon Probes to uncover the blind shadow, track a distant torch flare, and engage with missiles, torpedoes, and spinal railgun."
		"knife_fight_01":
			return "Your first combat test at Valkyrie Relay: a missile duel and 40mm PDC fight against Corsair Raider and Jackal Skiff. Read closing tracks and lock warnings early, choose your response, and coordinate defences, salvos, and fixed railgun."
		"tutorial_01":
			return "Try a short flight to a stationary beacon. Take the helm with Enter, then fly by hand or use approach assist."
		"last_berth_01":
			return "Bring the ship to the berth with reduced thrust. Watch your closing speed and use the docking scope to line up."
		"flight_lab_02":
			return "Practise turning to brake, try flight assist and learn how to restore the display with ShipOS."
		"encounter_01":
			return "Contested transit past raider Corsair 01 toward Safe Harbor. Coordinate Helm, Engineering (hot Bank B), and CIC to hold, disengage, or commit."
		"salvage_job_01":
			return "Accept Tycho Union salvage job, grapple adrift Freight Pod 08 (<=85 m, <=0.85 m/s), haul it to Tycho South Collar (avoiding Ceres North Collar) for 650 cr, and press F9 to test save/reload."
		"sector_sandbox_v2":
			return "Open Belt sector with live factions, traffic, salvage jobs, orbital drydocks, and persistent ship state."
	return _load_manifest_briefing(_selected_scenario)


func _refresh_summary() -> void:
	for sid_v in _scenario_btn_map:
		var sid := str(sid_v)
		var btn: Button = _scenario_btn_map[sid_v]
		var raw_lbl := str(btn.get_meta("raw_label", btn.text))
		var active: bool = (sid == _selected_scenario)
		btn.text = ("▸ " + raw_lbl) if active else raw_lbl
		btn.add_theme_color_override("font_color", Color("62f5a8") if active else Color("d8e2f0"))
	var compat_note := _is_custom_hull_compatible(_selected_scenario, _selected_hull) if _custom_outfit else ""
	if _detail_lbl != null:
		if _active_tab == "persistent":
			_detail_lbl.text = "PERSISTENT UNIVERSE · DAWN CERES SECTOR\nReal-time orbital server (Ceres Low Depot 700 km ↔ Ceres High Depot 1,000 km).\n\nFor a running service, enter its Server URL and matching Account Token, then click CONNECT PERSISTENT UNIVERSE. The menu remembers the connection.\n\nUse START & ENTER LOCAL CERES UNIVERSE with the default loopback URL.\n\nClosing Godot leaves your persistent universe running unattended."
		elif _active_tab == "multiplayer":
			_detail_lbl.text = "MULTIPLAYER SQUADRON / DEDICATED BRIDGE\nConnect to a running multiplayer session by entering Host IP, TCP Port, optional Join Token, and picking your bridge station on the left."
		else:
			var crew_txt := "Multi-crew · one seat" if _crew_mode else "Solo · all seats"
			var lines := PackedStringArray([_mission_name(), ReadoutLabels.text(_selected_difficulty) + "  ·  " + crew_txt])
			var meta := _load_manifest_meta(_selected_scenario)
			if not _briefing().is_empty():
				lines.append(_briefing())
			var wins_v: Variant = meta.get("win_conditions", [])
			if wins_v is Array and not (wins_v as Array).is_empty():
				var w_parts := PackedStringArray()
				for w in (wins_v as Array):
					w_parts.push_back(str(w))
				lines.append("WIN: " + " | ".join(w_parts))
			var losses_v: Variant = meta.get("loss_conditions", [])
			if losses_v is Array and not (losses_v as Array).is_empty():
				var l_parts := PackedStringArray()
				for l in (losses_v as Array):
					l_parts.push_back(str(l))
				lines.append("LOSS: " + " | ".join(l_parts))
			var rh := str(meta.get("role_hint", ""))
			if not rh.is_empty():
				lines.append("CREW: " + rh)
			if _active_tab == "campaign" and active_campaign_id != "iron_in_the_dust":
				var cbrief := str(_active_campaign_node_briefs.get(_selected_scenario, "")).strip_edges()
				if not cbrief.is_empty() and not _briefing().contains(cbrief):
					lines.append("ARC NOTE: " + cbrief)
				var cbranch := str(_active_campaign_node_branches.get(_selected_scenario, "")).strip_edges()
				if not cbranch.is_empty():
					lines.append("BRANCHES: " + cbranch)
			if not compat_note.is_empty():
				lines.append(compat_note)
			_detail_lbl.text = "\n".join(lines)
	var show_sortie_cfg := not (_active_tab in ["persistent", "multiplayer"])
	if _outfit_lbl != null:
		_outfit_lbl.visible = show_sortie_cfg
		if _custom_outfit and compat_note.is_empty():
			_outfit_lbl.text = "%s  ·  %s equipment" % [ReadoutLabels.text(_selected_hull), ReadoutLabels.text(_selected_loadout)]
		else:
			var def_fit := str(SCENARIO_DEFAULT_LOADOUT.get(_selected_scenario, "Standard equipment"))
			_outfit_lbl.text = "%s  ·  %s" % [ReadoutLabels.text(_default_hull(_selected_scenario)), def_fit]
	if _reset_outfit_btn != null:
		_reset_outfit_btn.visible = show_sortie_cfg and _custom_outfit


func open_subpanel(which: String) -> void:
	drydock.visible = (which == "drydock")
	hotas_wizard.visible = (which == "hotas")
	settings_panel.visible = (which == "settings")
	if creation_suite != null:
		creation_suite.visible = (which == "creator")
	if _main_content != null:
		_main_content.visible = not (drydock.visible or hotas_wizard.visible or settings_panel.visible or (creation_suite != null and creation_suite.visible))
	if drydock.visible:
		drydock.select_hull(_backdrop_hull_id())
	if hotas_wizard.visible:
		hotas_wizard.refresh()


func _pu_connection_save_path() -> String:
	return ProjectSettings.globalize_path("user://pu_connection.json")


func _pu_load_saved_and_local_tokens() -> void:
	# Skip overwriting edits when returning to the Persistent tab if already loaded once
	if _pu_loaded_initial:
		_pu_refresh_role_buttons()
		return
	_pu_loaded_initial = true

	# 1. Load saved user connection settings if present
	var save_p := _pu_connection_save_path()
	if FileAccess.file_exists(save_p):
		var parsed: Variant = JSON.parse_string(FileAccess.get_file_as_string(save_p))
		if parsed is Dictionary:
			var d: Dictionary = parsed
			if _pu_url_edit != null and not str(d.get("server_url", "")).is_empty():
				_pu_url_edit.text = str(d.get("server_url"))
			if _pu_ship_edit != null and not _pu_ship_dirty and not str(d.get("ship_id", "")).is_empty():
				_pu_ship_edit.text = str(d.get("ship_id"))
			if _pu_tok_edit != null and not _pu_tok_dirty and _pu_tok_edit.text.is_empty() and not str(d.get("account_token", "")).is_empty():
				_pu_tok_edit.text = str(d.get("account_token"))
			if not str(d.get("admin_token", "")).is_empty():
				_pu_admin_token = str(d.get("admin_token"))

	_qs_btn.visible = _pu_uses_local_quickstart()
	# Local profile credentials belong to the default local endpoint.
	if not _pu_uses_local_quickstart():
		return
	var home := OS.get_environment("HOME")
	var candidates := [
		home.path_join(".local/share/spaceship-sim-v3/pu/ceres_tokens.json"),
		home.path_join("ceres_tokens.json"),
	]
	for tp in candidates:
		if not home.is_empty() and FileAccess.file_exists(tp):
			var raw: Variant = JSON.parse_string(FileAccess.get_file_as_string(tp))
			if raw is Dictionary and (raw as Dictionary).has("accounts"):
				_pu_local_tokens = (raw as Dictionary).get("accounts", {})
				if _pu_admin_token.is_empty() and _pu_local_tokens.has("admin"):
					_pu_admin_token = str((_pu_local_tokens["admin"] as Dictionary).get("token", ""))
				if _pu_tok_edit != null and not _pu_tok_dirty and _pu_tok_edit.text.is_empty():
					_pu_select_local_role("captain")
				break
	_pu_refresh_role_buttons()


func _pu_refresh_role_buttons() -> void:
	for rk in _pu_role_btns:
		var b: Button = _pu_role_btns[rk]
		var has_tok := _pu_local_tokens.has(rk)
		b.disabled = not has_tok
		b.add_theme_color_override("font_color", Color("62f5a8") if (has_tok and rk == _pu_selected_role) else Color("9ab6d1"))


func _pu_select_local_role(role_key: String) -> void:
	_pu_selected_role = role_key
	if _pu_local_tokens.has(role_key) and _pu_tok_edit != null:
		var acc: Dictionary = _pu_local_tokens[role_key]
		_pu_tok_edit.text = str(acc.get("token", ""))
		_pu_tok_dirty = false
	_pu_refresh_role_buttons()
	if _pu_last_online:
		fetch_pu_available_ships()


func _pu_set_ship_options(rows: Array, preferred_id: String = "") -> void:
	if _pu_ship_opt == null:
		return
	var ctrl_rows: Array = []
	for item in rows:
		if item is Dictionary and bool((item as Dictionary).get("controllable", true)):
			ctrl_rows.push_back(item as Dictionary)
	_pu_ship_ids.clear()
	_pu_ship_opt.clear()
	if ctrl_rows.is_empty():
		_pu_ship_opt.add_item("No Controllable Ships for This Role")
		_pu_ship_opt.disabled = true
		return
	_pu_ship_opt.disabled = false
	for r in ctrl_rows:
		var sid := str(r.get("ship_id", ""))
		var disp := str(r.get("display_name", ReadoutLabels.text(sid)))
		var hull := ReadoutLabels.text(str(r.get("hull_id", "")))
		var fid := ReadoutLabels.text(str(r.get("fidelity", "")))
		var lbl := disp
		if not hull.is_empty():
			lbl += " · " + hull
		if not fid.is_empty():
			lbl += " (%s)" % fid
		_pu_ship_ids.push_back(sid)
		_pu_ship_opt.add_item(lbl)
	var pick := preferred_id if not preferred_id.is_empty() else (_pu_ship_edit.text.strip_edges() if _pu_ship_edit != null else "")
	var sel_i := _pu_ship_ids.find(pick)
	if sel_i < 0:
		sel_i = 0
	_pu_ship_opt.select(sel_i)
	if _pu_ship_edit != null and sel_i < _pu_ship_ids.size():
		_pu_ship_edit.text = _pu_ship_ids[sel_i]


func fetch_pu_available_ships() -> void:
	if _pu_ships_http == null or _pu_url_edit == null or _pu_tok_edit == null:
		return
	var url := _pu_url_edit.text.strip_edges().trim_suffix("/")
	var tok := _pu_tok_edit.text.strip_edges()
	if url.is_empty() or tok.is_empty():
		return
	_pu_ships_http.cancel_request()
	var hdrs := PackedStringArray(["Authorization: Bearer %s" % tok])
	_pu_ships_http.request("%s/api/v2/ships?controllable=true" % url, hdrs, HTTPClient.METHOD_GET)


func _on_pu_ships_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	if result != HTTPRequest.RESULT_SUCCESS or response_code != 200:
		return
	var parsed: Variant = JSON.parse_string(body.get_string_from_utf8())
	if not (parsed is Dictionary):
		return
	var rows: Variant = (parsed as Dictionary).get("ships", [])
	if rows is Array:
		var pref := _pu_ship_edit.text.strip_edges() if _pu_ship_edit != null else ""
		_pu_set_ship_options(rows as Array, pref)


func pu_ship_option_ids() -> Array[String]:
	return _pu_ship_ids.duplicate()


func _pu_save_connection() -> void:
	if _pu_url_edit == null or _pu_tok_edit == null or _pu_ship_edit == null:
		return
	var f := FileAccess.open(_pu_connection_save_path(), FileAccess.WRITE)
	if f != null:
		f.store_string(JSON.stringify({
			"server_url": _pu_url_edit.text.strip_edges(),
			"account_token": _pu_tok_edit.text.strip_edges(),
			"admin_token": _pu_admin_token,
			"ship_id": _pu_ship_edit.text.strip_edges(),
		}, "\t"))
		f.close()


func _pu_uses_local_quickstart() -> bool:
	return _pu_url_edit.text.strip_edges().trim_suffix("/") == PU_LOCAL_URL


func _pu_emit_connect(force_offline: bool = false) -> void:
	var url := _pu_url_edit.text.strip_edges() if _pu_url_edit != null else "http://127.0.0.1:8770"
	var tok := _pu_tok_edit.text.strip_edges() if _pu_tok_edit != null else ""
	var ship := _pu_ship_edit.text.strip_edges() if _pu_ship_edit != null else "hesper_01"
	if not (url.begins_with("http://") or url.begins_with("https://")):
		set_launch_status("Server URL must start with http:// or https://", true)
		return
	if tok.is_empty():
		set_launch_status("Enter the Account Token for this Server URL.", true)
		return
	if _pu_probed_once and not _pu_last_online and not force_offline and not _pu_offline_warned:
		_pu_offline_warned = true
		set_launch_status("Unable to reach %s. Check the Server URL and network, or click CONNECT again to retry." % url, true)
		return
	_pu_offline_warned = false
	_pu_save_connection()
	join_persistent_requested.emit({
		"server_url": url,
		"account_token": tok,
		"admin_token": _pu_admin_token,
		"ship_id": ship,
	})


func _pu_is_local_url(url: String) -> bool:
	var u := url.to_lower()
	return u.begins_with("http://127.0.0.1") or u.begins_with("http://localhost") or u.begins_with("http://[::1]")


func _start_pu_worker(action: String, cli_args: PackedStringArray, ctx: Dictionary = {}) -> void:
	if OS.has_feature("mobile"):
		set_launch_status("Connect to a remote ZeroTier or LAN Persistent Universe server on mobile.", true)
		return
	if _pu_worker_busy:
		set_launch_status("Persistent Universe operation already in progress...", false)
		return
	if _pu_worker_thread != null and _pu_worker_thread.is_started():
		_pu_worker_thread.wait_to_finish()
	_pu_worker_busy = true
	var repo_root := ProjectSettings.globalize_path("res://").trim_suffix("/").trim_suffix("\\").get_base_dir()
	var args_arr := Array(cli_args)
	_pu_worker_thread = Thread.new()
	_pu_worker_thread.start(func() -> void:
		var py_code := "import os, sys; os.chdir(sys.argv[1]); sys.path.insert(0, os.getcwd()); from flight_lab.universe_cli import main; sys.exit(main(sys.argv[2:]))"
		var argv := PackedStringArray(["-c", py_code, repo_root])
		for a in args_arr:
			argv.push_back(str(a))
		var output := []
		var rc := OS.execute("python3", argv, output, true)
		var raw_out := "\n".join(output).strip_edges()
		var parsed: Variant = JSON.parse_string(raw_out)
		call_deferred("_on_pu_worker_finished", action, rc, parsed, ctx)
	)


func _on_pu_worker_finished(action: String, rc: int, parsed: Variant, ctx: Dictionary) -> void:
	_pu_worker_busy = false
	if _pu_worker_thread != null and _pu_worker_thread.is_started():
		_pu_worker_thread.wait_to_finish()
	if not is_inside_tree():
		return
	var d: Dictionary = parsed if parsed is Dictionary else {}
	if action == "discover":
		var url := str(ctx.get("url", ""))
		if _pu_url_edit != null and _pu_url_edit.text.strip_edges().trim_suffix("/") != url.trim_suffix("/"):
			return
		var lc := str(d.get("lifecycle", str(ctx.get("lifecycle", "UNKNOWN"))))
		var rdy := bool(d.get("ready", ctx.get("ready", false)))
		if rc == 0 and bool(d.get("matched", false)):
			_pu_local_tokens = d.get("accounts", {})
			if _pu_local_tokens.has("admin"):
				_pu_admin_token = str((_pu_local_tokens["admin"] as Dictionary).get("token", ""))
			if _pu_ship_edit != null and not _pu_ship_dirty and not str(d.get("ship_id", "")).is_empty():
				_pu_ship_edit.text = str(d.get("ship_id"))
			if not _pu_tok_dirty:
				var role_pick := _pu_selected_role if _pu_local_tokens.has(_pu_selected_role) else "captain"
				_pu_select_local_role(role_pick)
			_pu_save_connection()
			if _pu_status_lbl != null:
				var tok_name := str(d.get("tokens_path", "ceres_tokens.json")).get_file()
				_pu_status_lbl.text = (
					"SERVER STATUS: ONLINE · %s · CREDENTIALS VERIFIED (%s)" % [lc, tok_name]
					if rdy else
					"SERVER STATUS: ONLINE · %s (Recovery required · credentials verified)" % lc
				)
				_pu_status_lbl.add_theme_color_override("font_color", Color("62f5a8") if rdy else Color("ff8066"))
		elif _pu_status_lbl != null and bool(d.get("online", false)):
			_pu_status_lbl.text = "SERVER STATUS: ONLINE · %s — Token mismatch! Paste matching Account Token for this server." % lc
			_pu_status_lbl.add_theme_color_override("font_color", Color("ffb84d"))
	elif action == "quickstart":
		if _qs_btn != null:
			_qs_btn.disabled = false
		if _pu_url_edit.text.strip_edges() != str(ctx.get("url", "")):
			return
		if rc != 0 or not bool(d.get("ok", false)):
			var msg := str(d.get("message", d.get("reason", "Could not start local Persistent Universe (rc=%d)" % rc))) if not d.is_empty() else ("Could not start local Persistent Universe (rc=%d)" % rc)
			set_launch_status(msg, true)
			return
		_pu_last_online = true
		_pu_probed_once = true
		_pu_offline_warned = false
		if _pu_url_edit != null:
			_pu_url_edit.text = str(d.get("server_url", "http://127.0.0.1:8770"))
		if _pu_ship_edit != null:
			_pu_ship_edit.text = str(d.get("ship_id", "hesper_01"))
			_pu_ship_dirty = false
		_pu_local_tokens = d.get("accounts", {})
		if _pu_local_tokens.has("admin"):
			_pu_admin_token = str((_pu_local_tokens["admin"] as Dictionary).get("token", ""))
		var rk := _pu_selected_role if _pu_local_tokens.has(_pu_selected_role) else "captain"
		_pu_select_local_role(rk)
		var reused_txt := "Connected to running Ceres server" if bool(d.get("already_running", false)) else "Started local Ceres server"
		set_launch_status("%s! Credentials verified — entering as %s..." % [reused_txt, rk.to_upper()], false)
		_pu_emit_connect(true)
	elif action == "stop":
		_pu_last_online = false
		if not d.is_empty() and not bool(d.get("stopped", false)):
			set_launch_status("No quickstart PID found — if you started the server in a terminal, press Ctrl+C there.", false)
		else:
			set_launch_status("Sent clean shutdown (SIGTERM) to local Persistent Universe server.", false)
		probe_persistent_server()
	elif action == "open_web":
		var url := str(ctx.get("url", PU_LOCAL_URL))
		if _pu_url_edit.text.strip_edges().trim_suffix("/") != url:
			return
		var ship := str(ctx.get("ship", "hesper_01"))
		var tok := _pu_tok_edit.text.strip_edges() if _pu_tok_edit != null else ""
		if rc == 0 and bool(d.get("matched", false)):
			_pu_local_tokens = d.get("accounts", {})
			if _pu_local_tokens.has("admin"):
				_pu_admin_token = str((_pu_local_tokens["admin"] as Dictionary).get("token", ""))
			var rk := _pu_selected_role if _pu_local_tokens.has(_pu_selected_role) else "captain"
			_pu_select_local_role(rk)
			tok = _pu_tok_edit.text.strip_edges() if _pu_tok_edit != null else tok
			_pu_save_connection()
		var full := url + "/universe"
		if not tok.is_empty():
			var frag := "token=%s&ship=%s" % [tok.uri_encode(), ship.uri_encode()]
			if not _pu_admin_token.is_empty():
				frag += "&admin_token=%s" % _pu_admin_token.uri_encode()
			full = "%s/universe#%s" % [url, frag]
		OS.shell_open(full)
		set_launch_status("Opened Web Station in browser (%s/universe)" % url, false)


func probe_persistent_server() -> void:
	if _pu_probe_http == null or _pu_url_edit == null:
		return
	var url := _pu_url_edit.text.strip_edges().trim_suffix("/")
	if url.is_empty():
		return
	if _pu_status_lbl != null:
		_pu_status_lbl.text = "SERVER STATUS: Probing %s..." % url
	_pu_probe_http.cancel_request()
	_pu_probe_url = url
	if _pu_probe_http.request(url + "/ready", PackedStringArray(), HTTPClient.METHOD_GET) != OK:
		_pu_status_lbl.text = "SERVER STATUS: Enter a valid HTTP or HTTPS Server URL"


func _on_pu_probe_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	if _pu_status_lbl == null or _pu_url_edit.text.strip_edges().trim_suffix("/") != _pu_probe_url:
		return
	_pu_probed_once = true
	if result != HTTPRequest.RESULT_SUCCESS:
		_pu_last_online = false
		_pu_status_lbl.text = ("SERVER STATUS: OFFLINE · Start local Ceres or enter the running server’s URL"
			if _pu_uses_local_quickstart() else "SERVER STATUS: OFFLINE · Check the Server URL and network")
		_pu_status_lbl.add_theme_color_override("font_color", Color("ffb84d"))
		return
	_pu_last_online = true
	_pu_offline_warned = false
	var parsed: Variant = JSON.parse_string(body.get_string_from_utf8())
	var d: Dictionary = parsed if parsed is Dictionary else {}
	var lc := str(d.get("lifecycle", "UNKNOWN"))
	var rdy := response_code == 200 and bool(d.get("ready", false))
	if rdy:
		_pu_status_lbl.text = "SERVER STATUS: ONLINE · %s (Ready to connect!)" % lc
		_pu_status_lbl.add_theme_color_override("font_color", Color("62f5a8"))
	else:
		_pu_status_lbl.text = "SERVER STATUS: ONLINE · %s (Needs admin recovery or resume)" % lc
		_pu_status_lbl.add_theme_color_override("font_color", Color("ff8066"))
	var url := _pu_url_edit.text.strip_edges().trim_suffix("/") if _pu_url_edit != null else ""
	if _pu_uses_local_quickstart() and not _pu_worker_busy:
		_start_pu_worker("discover", PackedStringArray(["discover", "--url", url]), {"url": url, "lifecycle": lc, "ready": rdy})
	else:
		fetch_pu_available_ships()


func _pu_quickstart_and_connect() -> void:
	if not _pu_uses_local_quickstart():
		_pu_emit_connect()
		return
	if OS.has_feature("mobile"):
		set_launch_status("Enter the Server URL and Account Token for your Persistent Universe service.", true)
		return
	if _pu_worker_busy:
		return
	if _qs_btn != null:
		_qs_btn.disabled = true
	set_launch_status("Starting detached local Persistent Universe (%s · Longburn drive · 3 starter ships)..." % active_pu_catalogue_id, false)
	_start_pu_worker("quickstart", PackedStringArray(["quickstart", "--catalogue", active_pu_catalogue_id, "--drive", "epstein_torch", "--player-ships", "3", "--port", "8770", "--rate", "4"]), {"url": _pu_url_edit.text.strip_edges()})


func _pu_stop_local_server() -> void:
	_start_pu_worker("stop", PackedStringArray(["stop"]))


func _pu_open_web_station() -> void:
	var url := _pu_url_edit.text.strip_edges().trim_suffix("/") if _pu_url_edit != null else "http://127.0.0.1:8770"
	var ship := _pu_ship_edit.text.strip_edges() if _pu_ship_edit != null else "hesper_01"
	if _pu_uses_local_quickstart() and not _pu_worker_busy:
		_start_pu_worker("open_web", PackedStringArray(["discover", "--url", url]), {"url": url, "ship": ship})
		return
	var tok := _pu_tok_edit.text.strip_edges() if _pu_tok_edit != null else ""
	var full := url + "/universe"
	if not tok.is_empty():
		var frag := "token=%s&ship=%s" % [tok.uri_encode(), ship.uri_encode()]
		if not _pu_admin_token.is_empty():
			frag += "&admin_token=%s" % _pu_admin_token.uri_encode()
		full = "%s/universe#%s" % [url, frag]
	OS.shell_open(full)
	set_launch_status("Opened Web Station in browser (%s/universe)" % url, false)


func reload_proving_replays() -> int:
	## CS-08 (ADR-103): Discover saved Proving Grounds & flight .jsonl replays from content/replays/.
	_proving_replay_paths.clear()
	if _replay_opt != null:
		_replay_opt.clear()
		_replay_opt.add_item("SAVED REPLAYS...")
	var rep_dir := ScaleRegistry.resolve_content_dir().path_join("replays")
	var da := DirAccess.open(rep_dir)
	if da == null:
		if _replay_opt != null:
			_replay_opt.disabled = true
		return 0
	var files: Array[String] = []
	da.list_dir_begin()
	while true:
		var fn := da.get_next()
		if fn.is_empty():
			break
		if not da.current_is_dir() and fn.ends_with(".jsonl") and not fn.begins_with("."):
			files.push_back(fn)
	da.list_dir_end()
	files.sort()
	for fn in files:
		var full_p := rep_dir.path_join(fn)
		var stem := fn.trim_suffix(".jsonl")
		var label := stem
		var meta_p := rep_dir.path_join(stem + ".meta.json")
		if FileAccess.file_exists(meta_p):
			var mp: Variant = JSON.parse_string(FileAccess.get_file_as_string(meta_p))
			if mp is Dictionary and not str((mp as Dictionary).get("title", "")).is_empty():
				label = str((mp as Dictionary)["title"])
		_proving_replay_paths.push_back(full_p)
		if _replay_opt != null:
			_replay_opt.add_item(label)
	if _replay_opt != null:
		_replay_opt.disabled = _proving_replay_paths.is_empty()
	return _proving_replay_paths.size()
