extends PanelContainer

const EngMeters = preload("res://eng_meters.gd")
const ExpanseTheme = preload("res://theme/expanse_theme.gd")
const TactileWidgets = preload("res://theme/tactile_widgets.gd")
const ThermalHistory = preload("res://thermal_history.gd")
const ReadoutLabels = preload("res://readout_labels.gd")
const LOADOUT_CYCLE := [
	"standard", "aux_fuel_tank", "cargo_pod", "jammer_pod", "heavy_rail", "torp_salvo_rack",
	"rocket_pod", "guided_missile_rack", "smart_torp_bay", "gimbal_rail",
]

signal seat_toggle_requested(seat: String, claim: bool)
signal engineering_requested(action: String, params: Dictionary)
signal standby_requested(policy: String)
signal service_requested(action: String)
signal loadout_requested(loadout_id: String)
signal service_transfer_requested(target_ship: String, resource: String)
signal service_abort_transfer_requested

var _status_lbl: Label
var _next_action_lbl: Label
var _detail_toggle_btn: Button
var _details_open := false
var ui_font_scale := 1.0
var palette_mode := "DEFAULT"
var _helm_lbl: Label
var _reactor_lbl: Label
var _temp_lbl: Label
var _banks_lbl: Label
var _standby_lbl: Label
var _dock_svc_lbl: Label
var _patch_lbl: Label
var _claim_btn: Button
var _overdrive_btn: Button
var _sys_tab_btn: Button
var _decks_tab_btn: Button
var _thermal_tab_btn: Button
var _atmo_lbl: Label
var _vent_all_btn: Button
var _press_all_btn: Button
var _juice_btn: Button
var _juice_footer_lbl: Label
var _sys_body: HBoxContainer
var _decks_body: VBoxContainer
var _thermal_body: ScrollContainer
var _thermal_history: Control
var _meters: Control
var _sparklines: Control
var _deck_cutaway: Control
var _vent_guard: HBoxContainer
var _sub_btns: Dictionary = {}
var _sby_btns: Dictionary = {}
var _deck_cards: Dictionary = {}
var _active_tab := "systems"
var _reactor_cap := 1.0
var _held := false
var _overdrive := false
var _cur_loadout := "standard"
var _ldt_btn: Button
var _umb_lbl: Label
var _umb_row: HBoxContainer
var _umb_partner := ""
var _winch_lbl: Label
var _winch_row: HBoxContainer
var _winch_btns: Dictionary = {}


func _ready() -> void:
	visible = false
	clip_contents = true
	custom_minimum_size = Vector2(680, 412)
	theme = ExpanseTheme.build_theme(palette_mode, ui_font_scale)
	ExpanseTheme.apply_glass_panel(self, "accent_teal", palette_mode, 8, 2)

	var body_scroll := ScrollContainer.new()
	body_scroll.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	body_scroll.size_flags_vertical = Control.SIZE_EXPAND_FILL
	body_scroll.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
	body_scroll.focus_mode = Control.FOCUS_NONE
	add_child(body_scroll)

	var vbox := VBoxContainer.new()
	vbox.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	vbox.size_flags_vertical = Control.SIZE_EXPAND_FILL
	vbox.add_theme_constant_override("separation", 5)
	body_scroll.add_child(vbox)

	# Top bar
	var top := HBoxContainer.new()
	top.add_theme_constant_override("separation", 6)
	vbox.add_child(top)
	_status_lbl = Label.new()
	_status_lbl.text = "ENGINEERING CIC // STANDBY [F6]"
	_status_lbl.add_theme_font_size_override("font_size", 11)
	_status_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	_status_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_status_lbl.clip_text = true
	top.add_child(_status_lbl)
	_sys_tab_btn = _btn("SYSTEMS", Color("62f5a8"))
	_sys_tab_btn.pressed.connect(func() -> void: set_tab("systems"))
	top.add_child(_sys_tab_btn)
	_decks_tab_btn = _btn("DECKS & DC", Color("f2ecdf"))
	_decks_tab_btn.pressed.connect(func() -> void: set_tab("decks"))
	top.add_child(_decks_tab_btn)
	_thermal_tab_btn = _btn("HEAT HISTORY", Color("f2ecdf"))
	_thermal_tab_btn.tooltip_text = "Read shared heat, cooling, and the ship’s signature event log"
	_thermal_tab_btn.focus_mode = Control.FOCUS_ALL
	_thermal_tab_btn.pressed.connect(func() -> void: set_tab("thermal"))
	_thermal_tab_btn.hide()
	top.add_child(_thermal_tab_btn)
	_claim_btn = _btn("CLAIM ENG", Color("f2ecdf"))
	_claim_btn.pressed.connect(func() -> void: seat_toggle_requested.emit("engineering", not _held))
	top.add_child(_claim_btn)

	# LS-01 Lead Situation & Next Action Strip + Progressive Detail Toggle
	var lead_row := HBoxContainer.new()
	lead_row.add_theme_constant_override("separation", 6)
	vbox.add_child(lead_row)
	_next_action_lbl = Label.new()
	_next_action_lbl.text = "SITUATION: Nominal [ACTUAL] · NEXT: Claim Engineering to manage reactor, cooling & damage control."
	_next_action_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_next_action_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_next_action_lbl.add_theme_font_size_override("font_size", 11)
	_next_action_lbl.add_theme_color_override("font_color", Color("62f5a8"))
	lead_row.add_child(_next_action_lbl)
	_detail_toggle_btn = _btn("▸ TELEMETRY DETAIL", Color("8de4dd"))
	_detail_toggle_btn.pressed.connect(func() -> void:
		set_details_open(not _details_open)
	)
	lead_row.add_child(_detail_toggle_btn)

	# Two-column Rocinante Engineering CIC body
	var cols := HBoxContainer.new()
	cols.add_theme_constant_override("separation", 8)
	cols.size_flags_vertical = Control.SIZE_EXPAND_FILL
	_sys_body = cols
	vbox.add_child(cols)

	# Left column: Visual Gauges + Reactor/Thermal/Bus/Breaker controls
	var left_col := VBoxContainer.new()
	left_col.custom_minimum_size = Vector2(332, 0)
	left_col.add_theme_constant_override("separation", 4)
	cols.add_child(left_col)

	_meters = EngMeters.new()
	_meters.custom_minimum_size = Vector2(326, 148)
	left_col.add_child(_meters)

	_sparklines = TactileWidgets.SparklineStrip.new()
	_sparklines.visible = false
	left_col.add_child(_sparklines)

	var reactor_row := HBoxContainer.new()
	reactor_row.add_theme_constant_override("separation", 3)
	left_col.add_child(reactor_row)
	_reactor_lbl = Label.new()
	_reactor_lbl.text = "REACTOR 100%"
	_reactor_lbl.add_theme_font_size_override("font_size", 10)
	_reactor_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_reactor_lbl.clip_text = true
	reactor_row.add_child(_reactor_lbl)
	for pair in [["-10%", -0.1], ["+10%", 0.1], ["100%", 1.0]]:
		var btn := _btn(pair[0], Color("8de4dd"))
		var delta: float = pair[1]
		btn.pressed.connect(func() -> void:
			var target := 1.0 if delta == 1.0 else clampf(_reactor_cap + delta, 0.0, 1.0)
			engineering_requested.emit("reactor_cap", {"fraction": snappedf(target, 0.05)})
		)
		reactor_row.add_child(btn)
	_overdrive_btn = _btn("OVR OFF", Color("ffb275"))
	_overdrive_btn.pressed.connect(func() -> void: engineering_requested.emit("overdrive", {"enabled": not _overdrive}))
	reactor_row.add_child(_overdrive_btn)

	_temp_lbl = Label.new()
	_temp_lbl.text = "TEMP 300 K · BALANCED"
	_temp_lbl.add_theme_font_size_override("font_size", 10)
	_temp_lbl.add_theme_color_override("font_color", Color("ffb275"))
	_temp_lbl.clip_text = true
	left_col.add_child(_temp_lbl)

	var cool_row := HBoxContainer.new()
	cool_row.add_theme_constant_override("separation", 3)
	left_col.add_child(cool_row)
	for mode_pair in [["BAL", "BALANCED"], ["DRV+", "DRIVE_PRIORITY"], ["PURGE", "COOL_PURGE"]]:
		var btn := _btn(mode_pair[0], Color("7ce8ff"))
		btn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		var mode: String = mode_pair[1]
		btn.pressed.connect(func() -> void: engineering_requested.emit("radiator_mode", {"mode": mode}))
		cool_row.add_child(btn)
	for dep_pair in [["RAD EXT", true], ["RAD RET", false]]:
		var rbtn := _btn(dep_pair[0], Color("ffb275"))
		var dep: bool = dep_pair[1]
		rbtn.pressed.connect(func() -> void: engineering_requested.emit("radiator_deploy", {"deployed": dep}))
		cool_row.add_child(rbtn)

	var bus_row := HBoxContainer.new()
	bus_row.add_theme_constant_override("separation", 3)
	left_col.add_child(bus_row)
	var bus_lbl := Label.new()
	bus_lbl.text = "BUS:"
	bus_lbl.add_theme_font_size_override("font_size", 10)
	bus_lbl.add_theme_color_override("font_color", Color("a0a9bc"))
	bus_row.add_child(bus_lbl)
	for preset in [
		["PUSH DRV", {"drive": 0.62, "rcs": 0.12, "coolant": 0.10, "sensors": 0.06, "pd": 0.10}],
		["COOL+PD", {"drive": 0.36, "rcs": 0.12, "coolant": 0.30, "sensors": 0.08, "pd": 0.14}],
		["COMBAT", {"drive": 0.50, "rcs": 0.14, "coolant": 0.16, "sensors": 0.08, "pd": 0.12}],
	]:
		var bbtn := _btn(preset[0], Color("8de4dd"))
		bbtn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		var split: Dictionary = preset[1]
		bbtn.pressed.connect(func() -> void: engineering_requested.emit("bus_split", split))
		bus_row.add_child(bbtn)

	var brk_row := HBoxContainer.new()
	brk_row.add_theme_constant_override("separation", 3)
	left_col.add_child(brk_row)
	for act_pair in [
		["ISO A", "a", "isolate"], ["RST A", "a", "restore"],
		["ISO B", "b", "isolate"], ["RST B", "b", "restore"],
	]:
		var abtn := _btn(act_pair[0], Color("ffb275"))
		var bid: String = act_pair[1]
		var bstate: String = act_pair[2]
		abtn.pressed.connect(func() -> void: engineering_requested.emit("bank_state", {"bank": bid, "state": bstate}))
		brk_row.add_child(abtn)
	for brk in [
		["RST DRV", "drive", "reset"],
		["TRP HUD", "hud", "trip"],
		["RST HUD", "hud", "reset"],
	]:
		var rbb := _btn(brk[0], Color("fd826b") if brk[2] == "trip" else Color("62f5a8"))
		var tgt: String = brk[1]
		var st: String = brk[2]
		rbb.pressed.connect(func() -> void: engineering_requested.emit("breaker", {"target": tgt, "state": st}))
		brk_row.add_child(rbb)

	# Right column: Helm Demand + Interactive Hull Schematic + Standby + Berth Services
	var right_col := VBoxContainer.new()
	right_col.custom_minimum_size = Vector2(340, 0)
	right_col.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	right_col.size_flags_vertical = Control.SIZE_EXPAND_FILL
	right_col.add_theme_constant_override("separation", 4)
	cols.add_child(right_col)

	_helm_lbl = Label.new()
	_helm_lbl.text = "HELM: —"
	_helm_lbl.add_theme_font_size_override("font_size", 10)
	_helm_lbl.add_theme_color_override("font_color", Color("a0a9bc"))
	_helm_lbl.clip_text = true
	right_col.add_child(_helm_lbl)

	_banks_lbl = Label.new()
	_banks_lbl.text = "BANK A: NOMINAL  |  BANK B: NOMINAL"
	_banks_lbl.add_theme_font_size_override("font_size", 10)
	_banks_lbl.add_theme_color_override("font_color", Color("ffb275"))
	_banks_lbl.clip_text = true
	right_col.add_child(_banks_lbl)

	var schem_hdr := Label.new()
	schem_hdr.text = "HULL SUBSYSTEM SCHEMATIC (CLICK NODE TO PATCH)"
	schem_hdr.add_theme_font_size_override("font_size", 10)
	schem_hdr.add_theme_color_override("font_color", Color("8de4dd"))
	right_col.add_child(schem_hdr)

	var schem_box := VBoxContainer.new()
	schem_box.add_theme_constant_override("separation", 4)
	right_col.add_child(schem_box)
	for tier in [
		[["SN", "sensors", "SENSORS"], ["OP", "optics_cam", "OPTICS"], ["CS", "rcs_quad", "RCS"]],
		[["PD", "pd_turret", "PD TUR"], ["RC", "reactor", "REACTOR"], ["RD", "radiators", "RAD"]],
		[["DA", "drive_a", "DRIVE A"], ["DB", "drive_b", "DRIVE B"]],
	]:
		var trow := HBoxContainer.new()
		trow.add_theme_constant_override("separation", 4)
		schem_box.add_child(trow)
		for node in tier:
			var nbtn := _btn("%s 100%%" % node[2], Color("8de4dd"))
			nbtn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
			nbtn.custom_minimum_size = Vector2(0, 28)
			var skey: String = node[1]
			nbtn.set_meta("title", node[2])
			nbtn.set_meta("code", node[0])
			nbtn.pressed.connect(func() -> void: engineering_requested.emit("field_patch", {"target": skey}))
			trow.add_child(nbtn)
			_sub_btns[skey] = nbtn

	_standby_lbl = Label.new()
	_standby_lbl.text = "STANDBY: MANUAL"
	_standby_lbl.add_theme_font_size_override("font_size", 10)
	_standby_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	_standby_lbl.clip_text = true
	right_col.add_child(_standby_lbl)

	var sby_row := HBoxContainer.new()
	sby_row.add_theme_constant_override("separation", 3)
	right_col.add_child(sby_row)
	for sp in [
		["MAN", "MANUAL"],
		["THERM", "THERMAL_SAFE"],
		["COMBAT", "COMBAT_POWER"],
		["SOAK", "SILENT_SOAK"],
		["LIMP", "SAFE_LIMP"],
	]:
		var sbtn := _btn(sp[0], Color("f2ecdf"))
		sbtn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		var pol_id: String = sp[1]
		sbtn.pressed.connect(func() -> void: standby_requested.emit(pol_id))
		sby_row.add_child(sbtn)
		_sby_btns[pol_id] = sbtn

	_dock_svc_lbl = Label.new()
	_dock_svc_lbl.text = "BERTH SERVICES: FREE"
	_dock_svc_lbl.add_theme_font_size_override("font_size", 10)
	_dock_svc_lbl.add_theme_color_override("font_color", Color("a0a9bc"))
	_dock_svc_lbl.clip_text = true
	right_col.add_child(_dock_svc_lbl)

	var svc_row := HBoxContainer.new()
	svc_row.add_theme_constant_override("separation", 4)
	right_col.add_child(svc_row)
	for svc_pair in [["REFUEL", "refuel"], ["COOLANT", "coolant"], ["REPAIR", "repair"], ["REARM", "rearm"]]:
		var svbtn := _btn(svc_pair[0], Color("62f5a8"))
		svbtn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		var svc_act: String = svc_pair[1]
		svbtn.pressed.connect(func() -> void: service_requested.emit(svc_act))
		svc_row.add_child(svbtn)
	_ldt_btn = _btn("LDT>", Color("b3a1de"))
	_ldt_btn.pressed.connect(func() -> void:
		var idx := (LOADOUT_CYCLE.find(_cur_loadout) + 1) % LOADOUT_CYCLE.size()
		loadout_requested.emit(str(LOADOUT_CYCLE[idx]))
	)
	svc_row.add_child(_ldt_btn)

	_patch_lbl = Label.new()
	_patch_lbl.text = "FIELD PATCH: READY (CAP 75%)"
	_patch_lbl.visible = false
	_patch_lbl.add_theme_font_size_override("font_size", 10)
	_patch_lbl.add_theme_color_override("font_color", Color("a0a9bc"))
	_patch_lbl.clip_text = true
	right_col.add_child(_patch_lbl)

	_umb_lbl = Label.new()
	_umb_lbl.text = "UMBILICAL: DISCONNECTED"
	_umb_lbl.visible = false
	_umb_lbl.add_theme_font_size_override("font_size", 10)
	_umb_lbl.add_theme_color_override("font_color", Color("7ce8ff"))
	_umb_lbl.clip_text = true
	right_col.add_child(_umb_lbl)

	_umb_row = HBoxContainer.new()
	_umb_row.visible = false
	_umb_row.add_theme_constant_override("separation", 3)
	right_col.add_child(_umb_row)
	for res_pair in [["FUEL", "main_fuel"], ["RCS", "rcs"], ["COOL", "coolant"], ["RAIL", "rail"], ["TORP", "torp"], ["SPR", "spare"]]:
		var rbtn := _btn(res_pair[0], Color("7ce8ff"))
		rbtn.custom_minimum_size = Vector2(38, 0)
		var res_id: String = res_pair[1]
		rbtn.pressed.connect(func() -> void:
			if not _umb_partner.is_empty():
				service_transfer_requested.emit(_umb_partner, res_id)
		)
		_umb_row.add_child(rbtn)
	var abt_btn := _btn("ABT", Color("fd826b"))
	abt_btn.pressed.connect(func() -> void: service_abort_transfer_requested.emit())
	_umb_row.add_child(abt_btn)

	_winch_lbl = Label.new()
	_winch_lbl.text = "WINCH DRUM: FREE"
	_winch_lbl.visible = false
	_winch_lbl.add_theme_font_size_override("font_size", 10)
	_winch_lbl.add_theme_color_override("font_color", Color("ffb275"))
	_winch_lbl.clip_text = true
	right_col.add_child(_winch_lbl)

	_winch_row = HBoxContainer.new()
	_winch_row.visible = false
	_winch_row.add_theme_constant_override("separation", 4)
	right_col.add_child(_winch_row)
	for wpair in [["REEL IN", "reel"], ["HOLD DRUM", "hold"], ["PAYOUT", "payout"]]:
		var wbtn := _btn(wpair[0], Color("8de4dd"))
		wbtn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		var wmode: String = wpair[1]
		wbtn.pressed.connect(func() -> void: engineering_requested.emit("winch_spool", {"mode": wmode}))
		_winch_row.add_child(wbtn)
		_winch_btns[wmode.to_upper()] = wbtn

	# Tab 2: Internal Compartment Cutaway, Bulkhead Isolation, Damage Control & G-Juice
	_decks_body = VBoxContainer.new()
	_decks_body.visible = false
	_decks_body.add_theme_constant_override("separation", 6)
	_decks_body.size_flags_vertical = Control.SIZE_EXPAND_FILL
	vbox.add_child(_decks_body)

	var atmo_bar := HBoxContainer.new()
	atmo_bar.add_theme_constant_override("separation", 5)
	_decks_body.add_child(atmo_bar)
	_atmo_lbl = Label.new()
	_atmo_lbl.text = "ATMO PRESSURIZED (101 kPa) · VAC 0 · FIRE 0"
	_atmo_lbl.add_theme_font_size_override("font_size", 10)
	_atmo_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	_atmo_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_atmo_lbl.clip_text = true
	atmo_bar.add_child(_atmo_lbl)
	_vent_all_btn = _btn("VENT ALL", Color("7ce8ff"))
	_vent_all_btn.visible = false
	_vent_all_btn.pressed.connect(func() -> void: engineering_requested.emit("vent_comp", {"target": "all", "vent": true}))
	atmo_bar.add_child(_vent_all_btn)
	_vent_guard = TactileWidgets.GuardedSwitch.new("VENT ALL", Color("7ce8ff"), "breach_vac")
	_vent_guard.triggered.connect(func() -> void: engineering_requested.emit("vent_comp", {"target": "all", "vent": true}))
	atmo_bar.add_child(_vent_guard)
	_press_all_btn = _btn("PRESS ALL", Color("62f5a8"))
	_press_all_btn.pressed.connect(func() -> void: engineering_requested.emit("vent_comp", {"target": "all", "vent": false}))
	atmo_bar.add_child(_press_all_btn)
	_juice_btn = _btn("INJECT JUICE (3/3)", Color("ffb275"))
	_juice_btn.pressed.connect(func() -> void: engineering_requested.emit("inject_juice", {}))
	atmo_bar.add_child(_juice_btn)

	_deck_cutaway = TactileWidgets.DeckCutaway.new()
	_deck_cutaway.deck_clicked.connect(func(did: String) -> void:
		var cur: Dictionary = _deck_cards.get(did, {})
		var target := "none" if bool(cur.get("has_dc", false)) else did
		engineering_requested.emit("dc_send", {"target": target})
	)
	_decks_body.add_child(_deck_cutaway)

	var topo_lbl := Label.new()
	topo_lbl.text = "BULKHEAD ADJACENCY: [BRIDGE] <-> [OPS] <-> [MAG | CARGO] <-> [ENG] <-> [DRIVE] · VACUUM = ZERO SPALL/FIRE"
	topo_lbl.add_theme_font_size_override("font_size", 9)
	topo_lbl.add_theme_color_override("font_color", Color("a0a9bc"))
	topo_lbl.clip_text = true
	_decks_body.add_child(topo_lbl)

	var deck_grid := GridContainer.new()
	deck_grid.columns = 3
	deck_grid.add_theme_constant_override("h_separation", 6)
	deck_grid.add_theme_constant_override("v_separation", 6)
	deck_grid.size_flags_vertical = Control.SIZE_EXPAND_FILL
	_decks_body.add_child(deck_grid)

	for spec in [
		["bridge", "BRIDGE", "Sensors (SN) · Crew 1"],
		["ops_deck", "OPS DECK", "PD Turret (PD) · Crew 2"],
		["magazine", "MAGAZINE", "Ordnance · Crew 1"],
		["cargo_bay", "CARGO BAY", "RCS Quad (CS) · Crew 1"],
		["engineering", "ENGINEERING", "Reactor/Rad (-30% Patch in VAC)"],
		["drive_bay", "DRIVE BAY", "Fusion Drives A/B"],
	]:
		var cid: String = spec[0]
		var card_panel := PanelContainer.new()
		card_panel.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		card_panel.size_flags_vertical = Control.SIZE_EXPAND_FILL
		card_panel.custom_minimum_size = Vector2(204, 96)
		var cstyle := StyleBoxFlat.new()
		cstyle.bg_color = Color(0.036, 0.056, 0.098, 0.96)
		cstyle.border_color = Color("3a5378")
		cstyle.set_border_width_all(1)
		cstyle.set_corner_radius_all(8)
		cstyle.set_content_margin_all(5)
		card_panel.add_theme_stylebox_override("panel", cstyle)
		deck_grid.add_child(card_panel)

		var cvbox := VBoxContainer.new()
		cvbox.add_theme_constant_override("separation", 3)
		card_panel.add_child(cvbox)

		var hdr_lbl := Label.new()
		hdr_lbl.text = "%s · NOMINAL" % spec[1]
		hdr_lbl.add_theme_font_size_override("font_size", 10)
		hdr_lbl.add_theme_color_override("font_color", Color("8de4dd"))
		hdr_lbl.clip_text = true
		cvbox.add_child(hdr_lbl)

		var telem_lbl := Label.new()
		telem_lbl.text = "101 kPa · 21% O2 · 295 K"
		telem_lbl.add_theme_font_size_override("font_size", 10)
		telem_lbl.add_theme_color_override("font_color", Color("f2ecdf"))
		telem_lbl.clip_text = true
		cvbox.add_child(telem_lbl)

		var sys_lbl := Label.new()
		sys_lbl.text = spec[2]
		sys_lbl.add_theme_font_size_override("font_size", 9)
		sys_lbl.add_theme_color_override("font_color", Color("a0a9bc"))
		sys_lbl.clip_text = true
		cvbox.add_child(sys_lbl)

		var act_row := HBoxContainer.new()
		act_row.add_theme_constant_override("separation", 4)
		cvbox.add_child(act_row)
		var vbtn := _btn("VENT", Color("7ce8ff"))
		vbtn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		vbtn.pressed.connect(func() -> void:
			var cur: Dictionary = _deck_cards.get(cid, {})
			var is_vac_or_vent: bool = bool(cur.get("is_vac", false)) or bool(cur.get("vent_open", false))
			engineering_requested.emit("vent_comp", {"target": cid, "vent": not is_vac_or_vent})
		)
		act_row.add_child(vbtn)
		var hbtn := _btn("SEAL", Color("8de4dd"))
		hbtn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		hbtn.pressed.connect(func() -> void:
			var cur: Dictionary = _deck_cards.get(cid, {})
			engineering_requested.emit("hatch_seal", {"target": cid, "sealed": not bool(cur.get("sealed", false))})
		)
		act_row.add_child(hbtn)
		var dbtn := _btn("SEND DC", Color("62f5a8"))
		dbtn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		dbtn.pressed.connect(func() -> void:
			var cur: Dictionary = _deck_cards.get(cid, {})
			var target := "none" if bool(cur.get("has_dc", false)) else cid
			engineering_requested.emit("dc_send", {"target": target})
		)
		act_row.add_child(dbtn)

		_deck_cards[cid] = {
			"panel": card_panel,
			"style": cstyle,
			"hdr": hdr_lbl,
			"telem": telem_lbl,
			"sys": sys_lbl,
			"vent_btn": vbtn,
			"hatch_btn": hbtn,
			"dc_btn": dbtn,
			"title": spec[1],
			"base_sys": spec[2],
			"is_vac": false,
			"vent_open": false,
			"sealed": false,
			"has_dc": false,
		}

	_juice_footer_lbl = Label.new()
	_juice_footer_lbl.text = "G-JUICE READY (3/3) · MAX SAFE 1.50G · STIM 0% · DC EFFICIENCY 100%"
	_juice_footer_lbl.add_theme_font_size_override("font_size", 10)
	_juice_footer_lbl.add_theme_color_override("font_color", Color("ffb275"))
	_juice_footer_lbl.clip_text = true
	_decks_body.add_child(_juice_footer_lbl)

	_thermal_body = ScrollContainer.new()
	_thermal_body.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
	_thermal_body.size_flags_vertical = SIZE_EXPAND_FILL
	vbox.add_child(_thermal_body)
	_thermal_history = ThermalHistory.new()
	_thermal_history.size_flags_horizontal = SIZE_EXPAND_FILL
	_thermal_body.add_child(_thermal_history)
	set_tab(_active_tab)


func set_tab(tab_name: String) -> void:
	_active_tab = "decks" if tab_name == "decks" else "systems"
	if tab_name == "thermal" and _thermal_tab_btn != null and _thermal_tab_btn.visible:
		_active_tab = "thermal"
	if _sys_body != null:
		_sys_body.visible = (_active_tab == "systems")
	if _decks_body != null:
		_decks_body.visible = (_active_tab == "decks")
	if _thermal_body != null:
		_thermal_body.visible = (_active_tab == "thermal")
	if _sys_tab_btn != null:
		_sys_tab_btn.add_theme_color_override("font_color", Color("62f5a8") if _active_tab == "systems" else Color("f2ecdf"))
	if _decks_tab_btn != null:
		_decks_tab_btn.add_theme_color_override("font_color", Color("62f5a8") if _active_tab == "decks" else Color("f2ecdf"))
	if _thermal_tab_btn != null:
		_thermal_tab_btn.add_theme_color_override("font_color", Color("62f5a8") if _active_tab == "thermal" else Color("f2ecdf"))
	reset_size()


func _btn(caption: String, col: Color = Color("f2ecdf")) -> Button:
	var b := Button.new()
	b.text = caption
	b.focus_mode = Control.FOCUS_NONE
	b.add_theme_font_size_override("font_size", 10)
	b.add_theme_color_override("font_color", col)
	return b


func set_thermal_palette(palette: String) -> void:
	palette_mode = palette
	if _thermal_history != null:
		_thermal_history.apply_palette(palette)


func set_details_open(open_flag: bool) -> void:
	_details_open = open_flag
	if _sparklines != null:
		_sparklines.visible = open_flag
	if _patch_lbl != null:
		_patch_lbl.visible = open_flag
	if _detail_toggle_btn != null:
		_detail_toggle_btn.text = ("▾ " if open_flag else "▸ ") + "TELEMETRY DETAIL"


func apply_ui_scale(scale_val: float, pmode: String = "") -> void:
	ui_font_scale = clampf(scale_val, 0.85, 1.45)
	if not pmode.is_empty():
		palette_mode = pmode
	theme = ExpanseTheme.build_theme(palette_mode, ui_font_scale)
	ExpanseTheme.apply_glass_panel(self, "accent_teal", palette_mode, 8, 2)
	set_thermal_palette(palette_mode)
	var lbl_sz := maxi(10, int(round(11.0 * ui_font_scale)))
	var hdr_sz := maxi(11, int(round(12.0 * ui_font_scale)))
	var btn_sz := maxi(10, int(round(10.5 * ui_font_scale)))
	for node in find_children("*", "Label", true, false):
		var l := node as Label
		l.add_theme_font_size_override("font_size", hdr_sz if l == _status_lbl else lbl_sz)
	for node in find_children("*", "Button", true, false):
		(node as Button).add_theme_font_size_override("font_size", btn_sz)


func update_state(snapshot: Dictionary, fresh: bool = true) -> void:
	if _thermal_history != null:
		_thermal_history.update_state(snapshot, fresh)
		_thermal_tab_btn.visible = _thermal_history.visible
		if not _thermal_tab_btn.visible and _active_tab == "thermal":
			set_tab("systems")
	if snapshot.is_empty() or snapshot.get("v", 1) < 2:
		return
	if _meters != null:
		_meters.update_meters(snapshot)
	if _sparklines != null:
		_sparklines.push_snapshot(snapshot)
	var held_seats: Array = snapshot.get("held_seats", [])
	_held = "engineering" in held_seats
	var owners: Dictionary = snapshot.get("seat_owners", {})
	var eng_owner: Variant = owners.get("engineering")
	_claim_btn.text = "RELEASE ENG" if _held else "CLAIM ENG"
	_status_lbl.text = "ENGINEERING CIC // %s" % ("HELD BY YOU" if _held else "OCCUPIED" if eng_owner != null else "OPEN [F6]")
	_helm_lbl.text = "HELM REQ %.0f%%  AVAIL %.0f%%  DELIV %.0f%%  PD %.1fMJ  %s" % [
		snapshot.get("requested", 0.0) * 100.0,
		snapshot.get("available", 0.0) * 100.0,
		snapshot.get("delivered", 0.0) * 100.0,
		float(snapshot.get("pd_capacitor_mj", 0.0)),
		str(snapshot.get("dock_state", "FREE")),
	]
	_reactor_cap = float(snapshot.get("reactor_cap", 1.0))
	_reactor_lbl.text = "REACTOR %.0f%% (%.1fMW)" % [
		_reactor_cap * 100.0,
		snapshot.get("reactor_mw", 10.0),
	]
	var rad_tag := "EXT" if snapshot.get("radiator_deployed", true) else "RET %.0fK" % float(snapshot.get("heatsink_temp_k", 295.0))
	var rate_ks := float(snapshot.get("drive_temp_rate_ks", 0.0))
	var rate_tag := (" (%+.1f/s [EST.])" % rate_ks) if absf(rate_ks) >= 0.05 else ""
	var cur_temp_k := float(snapshot.get("drive_temp_k", 300.0))
	_temp_lbl.text = "TEMP %.0f K [ACTUAL]%s (LIM %.0f%%) · %s · %s · IR %.1fkW" % [
		cur_temp_k,
		rate_tag,
		snapshot.get("thermal_limit", 1.0) * 100.0,
		str(snapshot.get("radiator_mode", "BALANCED")),
		rad_tag,
		float(snapshot.get("ir_signature_kw", 0.0)),
	]
	if _next_action_lbl != null:
		var trip := bool(snapshot.get("thermal_trip", false))
		var warn_k := float(snapshot.get("t_warn_k", 650.0))
		if trip:
			_next_action_lbl.text = "ALERT: Thermal Trip (%.0f K [ACTUAL]) · NEXT: Click PURGE + RST DRV once cooled." % cur_temp_k
			_next_action_lbl.add_theme_color_override("font_color", Color("fd826b"))
		elif cur_temp_k >= warn_k:
			_next_action_lbl.text = "CAUTION: Drive Hot (%.0f K [ACTUAL]%s) · NEXT: Extend radiators or switch to COOL+PD / PURGE." % [cur_temp_k, rate_tag]
			_next_action_lbl.add_theme_color_override("font_color", Color("ffb275"))
		elif not _held:
			_next_action_lbl.text = "SITUATION: %.0f K [ACTUAL] · Reactor %.0f%% · NEXT: Click CLAIM ENG to adjust power, cooling, or patches." % [cur_temp_k, _reactor_cap * 100.0]
			_next_action_lbl.add_theme_color_override("font_color", Color("8de4dd"))
		else:
			_next_action_lbl.text = "SITUATION: Nominal (%.0f K [ACTUAL] · %.1f MW) · NEXT: Monitor thermal load & subsystem health." % [cur_temp_k, float(snapshot.get("reactor_mw", 10.0))]
			_next_action_lbl.add_theme_color_override("font_color", Color("62f5a8"))
	var banks: Dictionary = snapshot.get("banks", {})
	var ba: String = banks.get("a", {}).get("status", "NOMINAL")
	var bb: String = banks.get("b", {}).get("status", "NOMINAL")
	_banks_lbl.text = "BANK A: %s  |  BANK B: %s  |  HUD: %s" % [
		ba, bb, "ONLINE" if snapshot.get("hud_bus_online", true) else "TRIPPED"
	]
	_overdrive = bool(snapshot.get("overdrive", false))
	_overdrive_btn.text = "OVERDRIVE: ON" if _overdrive else "OVERDRIVE: OFF"
	_overdrive_btn.add_theme_color_override("font_color", Color("fd826b") if _overdrive else Color("ffb275"))

	var cur_pol := str(snapshot.get("eng_policy", "MANUAL"))
	if _standby_lbl != null:
		_standby_lbl.text = "STANDBY: %s (%s)" % [
			cur_pol,
			str(snapshot.get("eng_policy_note", "")),
		]
	for pol_id in _sby_btns:
		var sb: Button = _sby_btns[pol_id]
		sb.add_theme_color_override("font_color", Color("62f5a8") if pol_id == cur_pol else Color("f2ecdf"))

	_cur_loadout = str(snapshot.get("loadout_id", "standard"))
	var hull_tag := "%s[%s]" % [str(snapshot.get("hull_id", "lab_ship")).to_upper(), _cur_loadout.to_upper()]
	if _ldt_btn != null:
		_ldt_btn.text = "LDT:%s" % _cur_loadout.to_upper().left(4)
	if _dock_svc_lbl != null:
		var dst := str(snapshot.get("dock_state", "FREE"))
		var svc_v: Variant = snapshot.get("active_service")
		if svc_v is Dictionary:
			_dock_svc_lbl.text = "%s · %s (%dt REMAINING)" % [hull_tag, str(svc_v.get("kind", "")).to_upper(), int(svc_v.get("ticks_left", 0))]
		elif dst == "HARD_LATCH":
			_dock_svc_lbl.text = "%s · READY AT %s:" % [hull_tag, str(snapshot.get("berth_id", "BERTH")).to_upper()]
		else:
			_dock_svc_lbl.text = "%s · %s (LATCH TO FIT):" % [hull_tag, dst]

	var patch_v: Variant = snapshot.get("active_patch")
	var patching_tgt := str(patch_v.get("target", "")) if patch_v is Dictionary else ""
	var subs_v: Variant = snapshot.get("subsystems")
	for skey in _sub_btns:
		var nbtn: Button = _sub_btns[skey]
		var title := str(nbtn.get_meta("title", skey))
		var hlth := 1.0
		var st := "NOMINAL"
		if subs_v is Dictionary and subs_v.has(skey):
			var sd: Dictionary = subs_v[skey]
			hlth = float(sd.get("health", 1.0))
			st = str(sd.get("status", "NOMINAL"))
		var tag := "PATCH" if patching_tgt == skey else ("DST" if st == "DESTROYED" else ("OFF" if st == "OFFLINE" else ("DEG" if st == "DEGRADED" else "OK")))
		nbtn.text = "%s %.0f%% %s" % [title, hlth * 100.0, tag]
		var col := Color("7ce8ff") if patching_tgt == skey else (Color("fd826b") if st in ["OFFLINE", "DESTROYED"] else (Color("ffb275") if st == "DEGRADED" else Color("8de4dd")))
		nbtn.add_theme_color_override("font_color", col)

	if _patch_lbl != null:
		if patch_v is Dictionary:
			_patch_lbl.text = "FIELD PATCH: %s (%dt REMAINING)" % [str(patch_v.get("target", "")).to_upper(), int(patch_v.get("ticks_left", 0))]
			_patch_lbl.add_theme_color_override("font_color", Color("ffb275"))
		else:
			var dmg_list := PackedStringArray()
			if subs_v is Dictionary:
				for sk in subs_v:
					var sdict: Dictionary = subs_v[sk]
					var st2 := str(sdict.get("status", "NOMINAL"))
					if st2 in ["DEGRADED", "OFFLINE"] or (st2 == "NOMINAL" and float(sdict.get("health", 1.0)) < 0.749):
						dmg_list.push_back(str(sk).to_upper())
			if not dmg_list.is_empty():
				_patch_lbl.text = "FIELD PATCH READY (%s · CAP 75%%)" % ", ".join(dmg_list)
				_patch_lbl.add_theme_color_override("font_color", Color("8de4dd"))
			else:
				_patch_lbl.text = "FIELD PATCH: NOMINAL (DESTROYED REQUIRES DOCK)"
				_patch_lbl.add_theme_color_override("font_color", Color("a0a9bc"))

	var umb_v: Variant = snapshot.get("transfer_manifold")
	var umb_ok := false
	_umb_partner = ""
	if umb_v is Dictionary and umb_v.get("connected_ship") != null:
		_umb_partner = str(umb_v.get("connected_ship", ""))
		umb_ok = not _umb_partner.is_empty()
		var umb_dist: Variant = umb_v.get("distance_m")
		var act_v: Variant = umb_v.get("active")
		if _umb_lbl != null:
			if act_v is Dictionary:
				var ad: Dictionary = act_v
				_umb_lbl.text = "UMB %s->%s %s %.1f/%.0f (%.1fm)" % [
					str(ad.get("donor", "")).left(8).to_upper(), str(ad.get("receiver", "")).left(8).to_upper(),
					str(ad.get("resource", "")).to_upper(), float(ad.get("transferred", 0.0)), float(ad.get("requested", 0.0)),
					float(umb_dist) if umb_dist != null else 0.0,
				]
				_umb_lbl.add_theme_color_override("font_color", Color("62f5a8"))
			else:
				_umb_lbl.text = "UMBILICAL -> %s (%.1fm) · SPR %d/%d" % [
					_umb_partner.to_upper(), float(umb_dist) if umb_dist != null else 0.0,
					int(snapshot.get("spare_parts", 0)), int(snapshot.get("spare_parts_cap", 4)),
				]
				_umb_lbl.add_theme_color_override("font_color", Color("7ce8ff"))
	if _umb_lbl != null:
		_umb_lbl.visible = umb_ok
	if _umb_row != null:
		_umb_row.visible = umb_ok

	var hp_dict: Dictionary = snapshot.get("hardpoints", {})
	var has_winch := int(hp_dict.get("tether_winch", 0)) >= 1
	var t_state := str(snapshot.get("tether_state", "FREE"))
	var show_winch := has_winch or t_state != "FREE"
	if _winch_lbl != null:
		_winch_lbl.visible = show_winch
		if show_winch:
			var t_spool := str(snapshot.get("tether_spool", "HOLD")).to_upper()
			var t_rest := float(snapshot.get("tether_rest_m", 12.0))
			var t_ten := float(snapshot.get("tether_tension_n", 0.0))
			var t_peak := float(snapshot.get("tether_peak_n", 0.0))
			var t_tgt := str(snapshot.get("tether_target", "")) if snapshot.get("tether_target") != null else "—"
			var rcp_v2: Variant = snapshot.get("salvage_receipt")
			var rcp_txt := " · RCV %s" % str((rcp_v2 as Dictionary).get("custodian", "")).to_upper() if rcp_v2 is Dictionary else ""
			if t_state == "ATTACHED":
				_winch_lbl.text = "WINCH %s -> %s (%.1fm · %s · %.0fN / PK %.0fN)%s" % [t_state, t_tgt.to_upper(), t_rest, t_spool, t_ten, t_peak, rcp_txt]
				_winch_lbl.add_theme_color_override("font_color", Color("62f5a8"))
			else:
				_winch_lbl.text = "WINCH %s (%.1fm MAX %.0fN)%s" % [t_state, t_rest, float(snapshot.get("tether_max_n", 450.0)), rcp_txt]
				_winch_lbl.add_theme_color_override("font_color", Color("fd826b") if t_state == "SNAPPED" else Color("a0a9bc"))
			for wkey in _winch_btns:
				var wb2: Button = _winch_btns[wkey]
				wb2.disabled = (t_state != "ATTACHED")
				wb2.add_theme_color_override("font_color", Color("62f5a8") if (t_state == "ATTACHED" and wkey == t_spool) else Color("8de4dd"))
	if _winch_row != null:
		_winch_row.visible = show_winch

	var comps_v: Variant = snapshot.get("compartments")
	var eng_vac := false
	if comps_v is Dictionary:
		if _deck_cutaway != null:
			_deck_cutaway.update_cutaway(comps_v)
		if _atmo_lbl != null:
			var astatus := str(comps_v.get("atmo_status", "PRESSURIZED"))
			var mean_p := float(comps_v.get("mean_pressure_kpa", 101.3))
			var vcnt := int(comps_v.get("vacuum_count", 0))
			var fcnt := int(comps_v.get("fire_count", 0))
			var bcnt := int(comps_v.get("breach_count", 0))
			var dcd := str(comps_v.get("dc_deck", ""))
			_atmo_lbl.text = "ATMO %s (%.0fkPa) · VAC %d · FIRE %d · BREACH %d · DC %s" % [
				astatus, mean_p, vcnt, fcnt, bcnt, ("NONE" if dcd.is_empty() else dcd.to_upper())
			]
			var acol := Color("fd826b") if (fcnt > 0 or bcnt > 0) else (Color("7ce8ff") if vcnt > 0 else Color("8de4dd"))
			_atmo_lbl.add_theme_color_override("font_color", acol)
		var decks_v: Variant = comps_v.get("decks")
		if decks_v is Array:
			for raw_d in decks_v:
				if not (raw_d is Dictionary):
					continue
				var deck: Dictionary = raw_d
				var cid := str(deck.get("id", ""))
				if not _deck_cards.has(cid):
					continue
				var card: Dictionary = _deck_cards[cid]
				var p_kpa := float(deck.get("pressure_kpa", 101.3))
				var o2 := float(deck.get("o2_pct", 21.0))
				var tmp := float(deck.get("temp_k", 295.0))
				var fire := float(deck.get("fire_level", 0.0))
				var br := float(deck.get("breach_rate", 0.0))
				var leak := float(deck.get("coolant_leak", 0.0))
				var is_vac := bool(deck.get("vacuum", false))
				var vent_open := bool(deck.get("vent_open", false))
				var press_on := bool(deck.get("pressurizing", false))
				var sealed := bool(deck.get("hatch_sealed", false))
				var has_dc := bool(deck.get("dc_team", false))
				var st_tag := str(deck.get("state", "NOMINAL"))
				if cid == "engineering":
					eng_vac = is_vac
				card["is_vac"] = is_vac
				card["vent_open"] = vent_open
				card["sealed"] = sealed
				card["has_dc"] = has_dc
				var bcol := Color("fd826b") if st_tag in ["FIRE", "BREACH"] else (Color("7ce8ff") if st_tag == "VAC" else (Color("62f5a8") if has_dc else Color("3a5378")))
				var cstyle: StyleBoxFlat = card["style"]
				cstyle.border_color = bcol
				var hdr_lbl: Label = card["hdr"]
				hdr_lbl.text = "%s · %s%s%s" % [
					str(card.get("title", cid.to_upper())),
					st_tag,
					" · SEALED" if sealed else "",
					" · [DC]" if has_dc else "",
				]
				hdr_lbl.add_theme_color_override("font_color", bcol if st_tag != "NOMINAL" else Color("8de4dd"))
				var telem_lbl: Label = card["telem"]
				telem_lbl.text = "%.0f kPa · %.0f%% O2 · %.0f K" % [p_kpa, o2, tmp]
				var sys_lbl: Label = card["sys"]
				if fire > 0.02 or br > 0.02 or leak > 0.02:
					sys_lbl.text = "FIRE %.0f%% · BREACH %.0f%% · LEAK %.0f%%" % [fire * 100.0, br * 100.0, leak * 100.0]
					sys_lbl.add_theme_color_override("font_color", Color("ffb275"))
				else:
					sys_lbl.text = str(card.get("base_sys", ""))
					sys_lbl.add_theme_color_override("font_color", Color("a0a9bc"))
				var vbtn: Button = card["vent_btn"]
				vbtn.text = "PRESS" if (is_vac or vent_open) else ("FILL.." if press_on else "VENT")
				var hbtn: Button = card["hatch_btn"]
				hbtn.text = "OPEN" if sealed else "SEAL"
				hbtn.add_theme_color_override("font_color", Color("ffb275") if sealed else Color("8de4dd"))
				var dbtn: Button = card["dc_btn"]
				dbtn.text = "RECALL" if has_dc else "SEND DC"
				dbtn.add_theme_color_override("font_color", Color("62f5a8") if has_dc else Color("f2ecdf"))

	var doses := int(snapshot.get("juice_doses", 3))
	var doses_cap := int(snapshot.get("juice_doses_cap", 3))
	var j_act := bool(snapshot.get("juice_active", false))
	var j_ticks := int(snapshot.get("juice_active_ticks", 0))
	var eff_g := float(snapshot.get("effective_max_safe_g", 1.5))
	var stim := float(snapshot.get("stim_load", 0.0))
	if _juice_btn != null:
		_juice_btn.text = "JUICE ON (%d)" % doses if j_act else "INJECT JUICE (%d/%d)" % [doses, doses_cap]
		_juice_btn.add_theme_color_override("font_color", Color("62f5a8") if j_act else (Color("a0a9bc") if doses <= 0 else Color("ffb275")))
	if _juice_footer_lbl != null:
		var j_state := "ACTIVE %.1fs" % [float(j_ticks) / 60.0] if j_act else ("DEPLETED (REARM/REPAIR AT DOCK)" if doses <= 0 else "STANDBY")
		_juice_footer_lbl.text = "G-JUICE %s (%d/%d) · MAX SAFE %.2fG · STIM %.0f%% · REPAIR RATE %s" % [
			j_state, doses, doses_cap, eff_g, stim * 100.0, "70% (ENG VAC)" if eng_vac else "100% (PRESS)",
		]
		var jcol := Color("fd826b") if stim >= 0.72 else (Color("62f5a8") if j_act else Color("ffb275"))
		_juice_footer_lbl.add_theme_color_override("font_color", jcol)
