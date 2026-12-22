extends HBoxContainer
## LS-04 (ADR-107): Native Godot CS-02 Visual Mission & Freight Contract Editor Tab.
## Interactive native 2D spatial/orbital canvas, Ships/Contacts/Gravity/Objective/Freight Contracts authoring,
## live Python 10-tick Simulation & 15 KB Wire budget linter, dry-run check, and direct sortie launch.

signal toast_requested(msg: String, is_error: bool)
signal catalogue_reload_requested
signal json_inspect_requested(title: String, doc: Dictionary, on_apply: Callable)
signal launch_sortie_requested(cfg: Dictionary)

const UI = preload("res://menu/creator/creator_ui_helpers.gd")
const ExpanseTheme = preload("res://theme/expanse_theme.gd")


class _ArenaCanvas extends Control:
	signal entity_clicked(kind: String, idx: int)

	var mission_doc: Dictionary = {}
	var view_plane := "xy"
	var selected_kind := "ship"
	var selected_idx := 0
	var _mono: Font

	func _init() -> void:
		custom_minimum_size = Vector2(360, 210)
		size_flags_horizontal = Control.SIZE_EXPAND_FILL
		focus_mode = Control.FOCUS_NONE
		_mono = ExpanseTheme.mono_bold()

	func set_mission(doc: Dictionary, sel_kind: String, sel_idx: int, plane: String) -> void:
		mission_doc = doc
		selected_kind = sel_kind
		selected_idx = sel_idx
		view_plane = plane
		queue_redraw()

	func _get_ships() -> Array:
		if mission_doc.get("ships") is Array and not (mission_doc["ships"] as Array).is_empty():
			return mission_doc["ships"]
		if mission_doc.get("ship") is Dictionary:
			return [mission_doc["ship"]]
		return []

	func _bounds() -> Dictionary:
		var pts: Array[Vector2] = []
		for arr in [_get_ships(), mission_doc.get("contacts", []), mission_doc.get("gravity_sources", [])]:
			if not (arr is Array):
				continue
			for ent in arr:
				if ent is Dictionary and ent.get("position_m") is Array and (ent["position_m"] as Array).size() >= 3:
					var p: Array = ent["position_m"]
					pts.push_back(Vector2(float(p[0]), float(p[1] if view_plane == "xy" else p[2])))
		if pts.is_empty():
			return {"cx": 0.0, "cy": 0.0, "scale": 0.04}
		var min_v := pts[0]
		var max_v := pts[0]
		for pt in pts:
			min_v.x = minf(min_v.x, pt.x)
			min_v.y = minf(min_v.y, pt.y)
			max_v.x = maxf(max_v.x, pt.x)
			max_v.y = maxf(max_v.y, pt.y)
		var span := maxf(800.0, maxf(max_v.x - min_v.x, max_v.y - min_v.y) * 1.35)
		var sc := minf((size.x - 48.0) / span, (size.y - 44.0) / span)
		return {"cx": (min_v.x + max_v.x) * 0.5, "cy": (min_v.y + max_v.y) * 0.5, "scale": maxf(0.0002, sc)}

	func _to_px(pos_m: Array, b: Dictionary) -> Vector2:
		var u := float(pos_m[0]) if pos_m.size() >= 1 else 0.0
		var v := float(pos_m[1] if view_plane == "xy" else pos_m[2]) if pos_m.size() >= 3 else 0.0
		return Vector2(
			size.x * 0.5 + (u - float(b["cx"])) * float(b["scale"]),
			size.y * 0.5 - (v - float(b["cy"])) * float(b["scale"])
		)

	func _draw() -> void:
		var font := _mono if _mono != null else ExpanseTheme.mono_bold()
		draw_rect(Rect2(Vector2.ZERO, size), Color(0.02, 0.04, 0.08, 0.96), true)
		draw_rect(Rect2(Vector2.ZERO, size), Color("33445e"), false, 1.0)
		var b := _bounds()

		# Grid crosshair
		draw_line(Vector2(0, size.y * 0.5), Vector2(size.x, size.y * 0.5), Color(0.18, 0.28, 0.42, 0.35), 1.0)
		draw_line(Vector2(size.x * 0.5, 0), Vector2(size.x * 0.5, size.y), Color(0.18, 0.28, 0.42, 0.35), 1.0)

		# Gravity bodies
		var gravs: Array = mission_doc.get("gravity_sources", []) if mission_doc.get("gravity_sources") is Array else []
		for i in range(gravs.size()):
			var g: Dictionary = gravs[i]
			var px := _to_px(g.get("position_m", [0, 0, 0]), b)
			var r_px := maxf(6.0, float(g.get("radius_m", 1000.0)) * float(b["scale"]))
			draw_circle(px, r_px, Color(0.28, 0.22, 0.16, 0.65))
			draw_arc(px, r_px * 1.15, 0.0, TAU, 32, Color(1.0, 0.70, 0.45, 0.55), 1.2)
			draw_string(font, px + Vector2(r_px + 4, -2), str(g.get("id", "grav")), HORIZONTAL_ALIGNMENT_LEFT, -1, 9, Color("ffb275"))

		# Freight contract delivery vectors (target_id -> dest_berth)
		var contacts: Array = mission_doc.get("contacts", []) if mission_doc.get("contacts") is Array else []
		var contact_pos := {}
		for c in contacts:
			if c is Dictionary and c.get("id") and c.get("position_m") is Array:
				contact_pos[str(c["id"])] = _to_px(c["position_m"], b)
		var contracts: Array = mission_doc.get("contracts", []) if mission_doc.get("contracts") is Array else []
		for ctr in contracts:
			if ctr is Dictionary:
				var tid := str(ctr.get("target_id", ""))
				var bid := str(ctr.get("dest_berth", ""))
				if contact_pos.has(tid) and contact_pos.has(bid):
					draw_dashed_line(contact_pos[tid], contact_pos[bid], Color("ffd166"), 1.8, 5.0)

		# Contacts
		for i in range(contacts.size()):
			var c: Dictionary = contacts[i]
			var px := _to_px(c.get("position_m", [0, 0, 0]), b)
			var kind := str(c.get("kind", "beacon"))
			var col := Color("ff6b6b") if (kind == "hostile" or bool(c.get("hostile", false))) else (Color("62f5a8") if kind == "berth" else (Color("ffd166") if kind == "salvage" else Color("7ce8ff")))
			var r := 6.5 if (selected_kind == "contact" and selected_idx == i) else 4.5
			draw_circle(px, r, col)
			if selected_kind == "contact" and selected_idx == i:
				draw_arc(px, r + 4.0, 0.0, TAU, 20, Color("ffffff"), 1.5)
			draw_string(font, px + Vector2(8, 3), "%s [%s]" % [str(c.get("id", "c")), kind.left(4).to_upper()], HORIZONTAL_ALIGNMENT_LEFT, -1, 9, col)

		# Ships
		var ships := _get_ships()
		for i in range(ships.size()):
			var s: Dictionary = ships[i]
			var px := _to_px(s.get("position_m", [0, 0, 0]), b)
			var col := Color("7ce8ff") if str(s.get("faction", "alpha")) == "alpha" else Color("ff8066")
			var pts := PackedVector2Array([px + Vector2(8, 0), px + Vector2(-6, -5), px + Vector2(-6, 5)])
			draw_colored_polygon(pts, col)
			if selected_kind == "ship" and selected_idx == i:
				draw_arc(px, 11.0, 0.0, TAU, 20, Color("ffffff"), 1.5)
			draw_string(font, px + Vector2(10, -4), str(s.get("id", "ship")), HORIZONTAL_ALIGNMENT_LEFT, -1, 9, col)

		draw_string(font, Vector2(8, 15), "NATIVE 2D ARENA (%s) · %dS %dC %dCTR" % [view_plane.to_upper(), ships.size(), contacts.size(), contracts.size()], HORIZONTAL_ALIGNMENT_LEFT, -1, 10, Color("8de4dd"))

	func _gui_input(ev: InputEvent) -> void:
		if ev is InputEventMouseButton:
			var mb: InputEventMouseButton = ev
			if not mb.pressed or mb.button_index != MOUSE_BUTTON_LEFT:
				return
			var b := _bounds()
			var best_d := 22.0
			var best_k := ""
			var best_i := -1
			var ships := _get_ships()
			for i in range(ships.size()):
				var d: float = mb.position.distance_to(_to_px((ships[i] as Dictionary).get("position_m", [0, 0, 0]), b))
				if d < best_d:
					best_d = d
					best_k = "ship"
					best_i = i
			var contacts: Array = mission_doc.get("contacts", []) if mission_doc.get("contacts") is Array else []
			for i in range(contacts.size()):
				var d: float = mb.position.distance_to(_to_px((contacts[i] as Dictionary).get("position_m", [0, 0, 0]), b))
				if d < best_d:
					best_d = d
					best_k = "contact"
					best_i = i
			if not best_k.is_empty():
				entity_clicked.emit(best_k, best_i)


var api: Node
var current_doc: Dictionary = {}
var last_validation: Dictionary = {}
var history := UI.DraftHistory.new()

var _active_subtab := "meta"
var _sub_btns: Dictionary = {}
var _sub_panes: Dictionary = {}
var _view_plane := "xy"
var _selected_kind := "ship"
var _selected_ship_idx := 0
var _selected_contact_idx := 0
var _selected_contract_idx := 0

var _arena: _ArenaCanvas
var _template_opt: OptionButton
var _template_ids: Array[String] = []
var _id_edit: LineEdit
var _title_edit: LineEdit
var _seed_edit: LineEdit
var _brief_edit: TextEdit
var _role_edit: LineEdit
var _win_edit: TextEdit
var _loss_edit: TextEdit

# Ship subtab
var _ship_opt: OptionButton
var _ship_id_edit: LineEdit
var _ship_hull_opt: OptionButton
var _ship_hull_ids: Array[String] = []
var _ship_pos_edit: LineEdit
var _ship_vel_edit: LineEdit

# Contact subtab
var _contact_opt: OptionButton
var _contact_id_edit: LineEdit
var _contact_kind_opt: OptionButton
var _contact_kind_ids: Array[String] = []
var _contact_pos_edit: LineEdit
var _contact_vel_edit: LineEdit

# Objective subtab
var _obj_type_opt: OptionButton
var _obj_type_ids: Array[String] = []
var _obj_berth_edit: LineEdit
var _obj_target_edit: LineEdit

# Freight Contracts subtab (LS-04 parity)
var _ctr_opt: OptionButton
var _ctr_id_edit: LineEdit
var _ctr_kind_opt: OptionButton
var _ctr_kind_ids: Array[String] = []
var _ctr_title_edit: LineEdit
var _ctr_customer_edit: LineEdit
var _ctr_cargo_edit: LineEdit
var _ctr_target_edit: LineEdit
var _ctr_berth_edit: LineEdit
var _ctr_reward_edit: LineEdit
var _ctr_deadline_edit: LineEdit

# Right panel
var _cert_banner: Label
var _metrics_lbl: Label
var _brief_preview_lbl: Label
var _warnings_lbl: Label


func _ready() -> void:
	size_flags_horizontal = Control.SIZE_EXPAND_FILL
	size_flags_vertical = Control.SIZE_EXPAND_FILL
	add_theme_constant_override("separation", 12)
	_build_ui()
	_load_local_default_freight_doc()


func _build_ui() -> void:
	var left_pair := UI.mk_scroll_column(400.0, 1.2)
	var left_scroll: ScrollContainer = left_pair[0]
	var lv: VBoxContainer = left_pair[1]
	add_child(left_scroll)

	var left_panel := UI.mk_panel("accent_teal", 10, 0.88)
	lv.add_child(left_panel)
	var lp := VBoxContainer.new()
	lp.add_theme_constant_override("separation", 8)
	left_panel.add_child(lp)

	lp.add_child(UI.mk_section_hdr("CS-02 · VISUAL MISSION & FREIGHT CONTRACT EDITOR"))

	var top_bar := HFlowContainer.new()
	top_bar.add_theme_constant_override("h_separation", 6)
	top_bar.add_theme_constant_override("v_separation", 6)
	lp.add_child(top_bar)
	_template_opt = UI.mk_field_opt(top_bar, "Stock / Custom Scenario")
	_template_opt.custom_minimum_size = Vector2(220, 32)
	top_bar.add_child(UI.mk_btn("OPEN EXACT", func() -> void: load_selected_scenario(false), "7ce8ff"))
	top_bar.add_child(UI.mk_btn("CLONE", func() -> void: load_selected_scenario(true), "ffb275"))
	top_bar.add_child(UI.mk_btn("FREIGHT CONTRACT", func() -> void: load_preset("freight_contract"), "ffd166"))
	top_bar.add_child(UI.mk_btn("DUEL", func() -> void: load_preset("combat_duel")))
	top_bar.add_child(UI.mk_btn("ORBIT DOCK", func() -> void: load_preset("orbital_dock")))
	top_bar.add_child(UI.mk_btn("TETHER TOW", func() -> void: load_preset("tether_rescue")))
	top_bar.add_child(UI.mk_btn("2V2", func() -> void: load_preset("squadron_2v2")))

	var tools := HFlowContainer.new()
	tools.add_theme_constant_override("h_separation", 6)
	tools.add_theme_constant_override("v_separation", 6)
	lp.add_child(tools)
	tools.add_child(UI.mk_btn("+ SHIP", func() -> void: _add_ship(), "7ce8ff"))
	tools.add_child(UI.mk_btn("+ CONTACT", func() -> void: _add_contact(), "7ce8ff"))
	tools.add_child(UI.mk_btn("+ GRAVITY", func() -> void: _add_gravity(), "ffb275"))
	tools.add_child(UI.mk_btn("SNAP ORBIT", func() -> void: snap_selected_orbit(), "ffb275"))
	tools.add_child(UI.mk_btn("AUTO-FIX OVERLAPS", func() -> void: validate_current(true)))
	tools.add_child(UI.mk_btn("TOGGLE X-Y / X-Z", func() -> void:
		_view_plane = "xz" if _view_plane == "xy" else "xy"
		_redraw_arena()
	))

	_arena = _ArenaCanvas.new()
	_arena.entity_clicked.connect(func(kind: String, idx: int) -> void:
		_selected_kind = kind
		if kind == "ship":
			_selected_ship_idx = idx
			_refresh_ship_fields()
			switch_subtab("ships")
		elif kind == "contact":
			_selected_contact_idx = idx
			_refresh_contact_fields()
			switch_subtab("contacts")
		_redraw_arena()
	)
	lp.add_child(_arena)

	var sub_row := HFlowContainer.new()
	sub_row.add_theme_constant_override("h_separation", 6)
	sub_row.add_theme_constant_override("v_separation", 6)
	lp.add_child(sub_row)
	for pair in [
		["meta", "1. BRIEFING"],
		["ships", "2. SHIPS"],
		["contacts", "3. CONTACTS"],
		["objective", "4. OBJECTIVE"],
		["contracts", "5. FREIGHT CONTRACTS"],
	]:
		var sk: String = pair[0]
		var sb := UI.mk_btn(str(pair[1]), func() -> void: switch_subtab(sk))
		sub_row.add_child(sb)
		_sub_btns[sk] = sb

	# 1. Meta pane
	var p_meta := VBoxContainer.new()
	p_meta.add_theme_constant_override("separation", 6)
	lp.add_child(p_meta)
	_sub_panes["meta"] = p_meta
	var m_row := HBoxContainer.new()
	m_row.add_theme_constant_override("separation", 8)
	p_meta.add_child(m_row)
	_id_edit = UI.mk_field_text(m_row, "Scenario ID (snake_case)", "custom_freight_01")
	_title_edit = UI.mk_field_text(m_row, "Mission Title", "Belt Freight Contract")
	_seed_edit = UI.mk_field_text(m_row, "Seed", "73")
	_brief_edit = UI.mk_field_textarea(p_meta, "Player Briefing", 64.0)
	_role_edit = UI.mk_field_text(p_meta, "Crew Role Hint", "")
	var wl_row := HBoxContainer.new()
	wl_row.add_theme_constant_override("separation", 8)
	p_meta.add_child(wl_row)
	_win_edit = UI.mk_field_textarea(wl_row, "Win Conditions (1/line)", 64.0)
	_loss_edit = UI.mk_field_textarea(wl_row, "Loss Conditions (1/line)", 64.0)

	# 2. Ships pane
	var p_ships := VBoxContainer.new()
	p_ships.add_theme_constant_override("separation", 6)
	lp.add_child(p_ships)
	_sub_panes["ships"] = p_ships
	var sh_sel_row := HBoxContainer.new()
	sh_sel_row.add_theme_constant_override("separation", 6)
	p_ships.add_child(sh_sel_row)
	_ship_opt = UI.mk_field_opt(sh_sel_row, "Selected Ship")
	_ship_opt.item_selected.connect(func(idx: int) -> void:
		_selected_ship_idx = idx
		_selected_kind = "ship"
		_refresh_ship_fields()
		_redraw_arena()
	)
	var sh_apply := UI.mk_btn("APPLY SHIP", func() -> void: _sync_ship_from_ui(), "7ce8ff")
	sh_apply.size_flags_vertical = Control.SIZE_SHRINK_END
	sh_sel_row.add_child(sh_apply)
	var sh_grid := GridContainer.new()
	sh_grid.columns = 2
	sh_grid.add_theme_constant_override("h_separation", 8)
	p_ships.add_child(sh_grid)
	_ship_id_edit = UI.mk_field_text(sh_grid, "Ship ID", "hauler_01")
	_ship_hull_opt = UI.mk_field_opt(sh_grid, "Hull Class")
	_ship_pos_edit = UI.mk_field_text(sh_grid, "Position [x,y,z] (m)", "0, 0, 0")
	_ship_vel_edit = UI.mk_field_text(sh_grid, "Velocity [vx,vy,vz] (m/s)", "0, 0, 0")

	# 3. Contacts pane
	var p_contacts := VBoxContainer.new()
	p_contacts.add_theme_constant_override("separation", 6)
	lp.add_child(p_contacts)
	_sub_panes["contacts"] = p_contacts
	var ct_sel_row := HBoxContainer.new()
	ct_sel_row.add_theme_constant_override("separation", 6)
	p_contacts.add_child(ct_sel_row)
	_contact_opt = UI.mk_field_opt(ct_sel_row, "Selected Contact")
	_contact_opt.item_selected.connect(func(idx: int) -> void:
		_selected_contact_idx = idx
		_selected_kind = "contact"
		_refresh_contact_fields()
		_redraw_arena()
	)
	var ct_apply := UI.mk_btn("APPLY CONTACT", func() -> void: _sync_contact_from_ui(), "7ce8ff")
	ct_apply.size_flags_vertical = Control.SIZE_SHRINK_END
	ct_sel_row.add_child(ct_apply)
	var ct_grid := GridContainer.new()
	ct_grid.columns = 2
	ct_grid.add_theme_constant_override("h_separation", 8)
	p_contacts.add_child(ct_grid)
	_contact_id_edit = UI.mk_field_text(ct_grid, "Contact ID", "freight_pod_alpha")
	_contact_kind_opt = UI.mk_field_opt(ct_grid, "Contact Kind")
	_contact_kind_ids = UI.populate_opt(_contact_kind_opt, [
		["salvage", "salvage"],
		["berth", "berth"],
		["beacon", "beacon"],
		["hostile", "hostile"],
		["ship", "ship"],
		["asteroid", "asteroid"],
	])
	_contact_pos_edit = UI.mk_field_text(ct_grid, "Position [x,y,z] (m)", "480, 80, 0")
	_contact_vel_edit = UI.mk_field_text(ct_grid, "Velocity [vx,vy,vz] (m/s)", "0, 0, 0")

	# 4. Objective pane
	var p_obj := VBoxContainer.new()
	p_obj.add_theme_constant_override("separation", 6)
	lp.add_child(p_obj)
	_sub_panes["objective"] = p_obj
	var ob_grid := GridContainer.new()
	ob_grid.columns = 3
	ob_grid.add_theme_constant_override("h_separation", 8)
	p_obj.add_child(ob_grid)
	_obj_type_opt = UI.mk_field_opt(ob_grid, "Objective Type")
	_obj_type_ids = UI.populate_opt(_obj_type_opt, [
		["sector_sandbox", "sector_sandbox"],
		["encounter_survive_or_neutralize", "encounter_survive_or_neutralize"],
		["dock_or_abort", "dock_or_abort"],
		["beacon_dwell", "beacon_dwell"],
		["rescue_hold", "rescue_hold"],
		["campaign_mission", "campaign_mission"],
		["fleet_skirmish", "fleet_skirmish"],
		["fleet_coop", "fleet_coop"],
	])
	_obj_berth_edit = UI.mk_field_text(ob_grid, "Berth ID", "tycho_south_collar")
	_obj_target_edit = UI.mk_field_text(ob_grid, "Target / Hostile ID", "freight_pod_alpha")

	# 5. Freight Contracts pane (LS-04 parity)
	var p_ctr := VBoxContainer.new()
	p_ctr.add_theme_constant_override("separation", 6)
	lp.add_child(p_ctr)
	_sub_panes["contracts"] = p_ctr
	var ctr_sel_row := HBoxContainer.new()
	ctr_sel_row.add_theme_constant_override("separation", 6)
	p_ctr.add_child(ctr_sel_row)
	_ctr_opt = UI.mk_field_opt(ctr_sel_row, "Freight Contract")
	_ctr_opt.item_selected.connect(func(idx: int) -> void:
		_selected_contract_idx = idx
		_refresh_contract_fields()
	)
	var ctr_add := UI.mk_btn("+ ADD CONTRACT", func() -> void: _add_contract(), "62f5a8")
	ctr_add.size_flags_vertical = Control.SIZE_SHRINK_END
	ctr_sel_row.add_child(ctr_add)
	var ctr_rm := UI.mk_btn("REMOVE", func() -> void: _remove_contract(), "ff8070")
	ctr_rm.size_flags_vertical = Control.SIZE_SHRINK_END
	ctr_sel_row.add_child(ctr_rm)

	var ctr_grid := GridContainer.new()
	ctr_grid.columns = 2
	ctr_grid.add_theme_constant_override("h_separation", 8)
	ctr_grid.add_theme_constant_override("v_separation", 6)
	p_ctr.add_child(ctr_grid)
	_ctr_id_edit = UI.mk_field_text(ctr_grid, "Contract ID", "freight_ice_core_01")
	_ctr_kind_opt = UI.mk_field_opt(ctr_grid, "Contract Kind")
	_ctr_kind_ids = UI.populate_opt(_ctr_kind_opt, [
		["haul_salvage", "haul_salvage (Tow Pod)"],
		["contested_delivery", "contested_delivery (Dock)"],
		["convoy_resupply", "convoy_resupply"],
		["stealth_blockade", "stealth_blockade"],
		["distress_escort", "distress_escort"],
		["bounty_duel", "bounty_duel"],
	])
	_ctr_title_edit = UI.mk_field_text(ctr_grid, "Contract Title", "")
	_ctr_customer_edit = UI.mk_field_text(ctr_grid, "Customer / Issuer", "Tycho Union Logistics")
	_ctr_cargo_edit = UI.mk_field_text(ctr_grid, "Cargo Label", "Refined Ice Core (480 kg)")
	_ctr_target_edit = UI.mk_field_text(ctr_grid, "Target Contact ID", "freight_pod_alpha")
	_ctr_berth_edit = UI.mk_field_text(ctr_grid, "Destination Berth ID", "tycho_south_collar")
	_ctr_reward_edit = UI.mk_field_text(ctr_grid, "Reward (Cr)", "950")
	_ctr_deadline_edit = UI.mk_field_text(ctr_grid, "Deadline (s)", "3600")
	var ctr_apply := UI.mk_btn("APPLY CONTRACT EDITS", func() -> void:
		_sync_contract_from_ui()
		_refresh_contract_list()
		_redraw_arena()
	, "ffd166")
	ctr_apply.size_flags_vertical = Control.SIZE_SHRINK_END
	ctr_grid.add_child(ctr_apply)

	# RIGHT COLUMN: 10-tick Simulation Audit & Actions
	var right_pair := UI.mk_scroll_column(330.0, 0.9)
	var right_scroll: ScrollContainer = right_pair[0]
	var rv: VBoxContainer = right_pair[1]
	add_child(right_scroll)

	var audit_panel := UI.mk_panel("accent_amber", 10, 0.88)
	rv.add_child(audit_panel)
	var ap := VBoxContainer.new()
	ap.add_theme_constant_override("separation", 8)
	audit_panel.add_child(ap)

	ap.add_child(UI.mk_section_hdr("LIVE 10-TICK SIMULATION & LINTER AUDIT", "ffb275"))
	_cert_banner = UI.mk_banner("READY · Click VALIDATE (10-TICK) to run server simulation linter")
	ap.add_child(_cert_banner)

	_metrics_lbl = Label.new()
	_metrics_lbl.text = "Wire: -- | 10-Tick Boot: -- | Entities: -- | Contracts: --"
	_metrics_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_metrics_lbl.add_theme_font_size_override("font_size", 11)
	ap.add_child(_metrics_lbl)

	_warnings_lbl = Label.new()
	_warnings_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_warnings_lbl.add_theme_color_override("font_color", Color("ffb275"))
	_warnings_lbl.add_theme_font_size_override("font_size", 11)
	ap.add_child(_warnings_lbl)

	_brief_preview_lbl = Label.new()
	_brief_preview_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_brief_preview_lbl.add_theme_font_size_override("font_size", 11)
	_brief_preview_lbl.add_theme_color_override("font_color", Color("d8e2f0"))
	ap.add_child(_brief_preview_lbl)

	var act_row := HFlowContainer.new()
	act_row.add_theme_constant_override("h_separation", 6)
	act_row.add_theme_constant_override("v_separation", 6)
	ap.add_child(act_row)
	act_row.add_child(UI.mk_btn("VALIDATE (10-TICK)", func() -> void: validate_current(false), "62f5a8"))
	act_row.add_child(UI.mk_btn("SAVE MISSION", func() -> void: save_current(), "7ce8ff"))
	act_row.add_child(UI.mk_btn("DELETE MISSION", func() -> void: delete_current(), "ff8070"))
	act_row.add_child(UI.mk_btn("DRY-RUN 15-TICK", func() -> void: dry_run_current(), "ffb275"))
	act_row.add_child(UI.mk_btn("LAUNCH SORTIE", func() -> void: launch_sortie(), "62f5a8"))
	act_row.add_child(UI.mk_btn("JSON INSPECT / IMPORT", func() -> void:
		sync_doc_from_ui()
		json_inspect_requested.emit("Mission & Freight Contract JSON", current_doc, func(new_doc: Dictionary) -> void:
			apply_doc(new_doc, true)
		)
	))

	switch_subtab("meta")


func _load_local_default_freight_doc() -> void:
	current_doc = {
		"scenario_id": "custom_freight_01",
		"title": "Belt Freight Contract · Ice Core Delivery",
		"seed": 73,
		"continuous_save": true,
		"enabled_seats": ["helm", "engineering", "ops", "command"],
		"ship": {
			"id": "hauler_01",
			"hull_id": "heavy_tug",
			"physics_model": "expanse_v1",
			"position_m": [0.0, 0.0, 0.0],
			"velocity_mps": [0.0, 0.0, 0.0],
			"tether_max_n": 900.0,
			"faction": "alpha",
		},
		"contacts": [
			{"id": "freight_pod_alpha", "kind": "salvage", "position_m": [480.0, 80.0, 0.0], "velocity_mps": [0.0, 0.0, 0.0], "mass_kg": 480.0, "emission": 1.8},
			{"id": "tycho_south_collar", "kind": "berth", "position_m": [-360.0, 210.0, 0.0], "velocity_mps": [0.0, 0.0, 0.0], "forward_world": [1.0, 0.0, 0.0], "up_world": [0.0, 0.0, 1.0], "emission": 2.0},
		],
		"berth": {"id": "tycho_south_collar", "position_m": [-360.0, 210.0, 0.0], "velocity_mps": [0.0, 0.0, 0.0], "forward_world": [1.0, 0.0, 0.0], "up_world": [0.0, 0.0, 1.0]},
		"contracts": [
			{
				"id": "freight_ice_core_01",
				"kind": "haul_salvage",
				"title": "Haul Refined Ice Core Pod to Tycho South Collar",
				"target_id": "freight_pod_alpha",
				"dest_berth": "tycho_south_collar",
				"customer": "Tycho Union Logistics",
				"cargo_label": "Refined Ice Core (480 kg)",
				"reward_credits": 950,
				"deadline_s": 3600.0,
			},
		],
		"objective": {"type": "sector_sandbox", "berth_id": "tycho_south_collar", "target_id": "freight_pod_alpha"},
		"briefing": "Accept the Tycho Union freight manifest, grapple adrift Freight Pod Alpha, and deliver intact custody to Tycho South Collar.",
		"role_hint": "Helm + Winch · Accept manifest, grapple within 85 m, deliver to Tycho South Collar",
		"win_conditions": ["Accept freight contract and deliver Freight Pod Alpha to Tycho South Collar"],
		"loss_conditions": ["Cargo pod or tug destroyed, or deadline expired"],
	}
	history.push(current_doc)
	_apply_doc_to_ui()


func switch_subtab(tab: String) -> void:
	_active_subtab = tab
	for k in _sub_panes:
		(_sub_panes[k] as Control).visible = (k == tab)
	for k in _sub_btns:
		(_sub_btns[k] as Button).add_theme_color_override("font_color", Color("62f5a8") if k == tab else Color("c8d3e6"))


func on_catalogue_updated(cat: Dictionary) -> void:
	if cat.is_empty():
		return
	var sc_entries: Array = []
	var sc_map: Dictionary = cat.get("scenarios", {}) if cat.get("scenarios") is Dictionary else {}
	var keys := sc_map.keys()
	keys.sort()
	for k in keys:
		var ks := str(k)
		var m: Dictionary = sc_map[k]
		var tag := "[STOCK]" if bool(m.get("is_stock", false)) else "[CUSTOM]"
		sc_entries.append([ks, "%s %s (%s)" % [tag, str(m.get("title", ks)), ks]])
	_template_ids = UI.populate_opt(_template_opt, sc_entries, str(current_doc.get("scenario_id", "")))

	var h_entries: Array = []
	var h_map: Dictionary = cat.get("hulls", {}) if cat.get("hulls") is Dictionary else {}
	var hkeys := h_map.keys()
	hkeys.sort()
	for hk in hkeys:
		h_entries.append([str(hk), str(hk)])
	_ship_hull_ids = UI.populate_opt(_ship_hull_opt, h_entries, "heavy_tug")


func load_preset(kind: String) -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var res: Dictionary = await api.load_mission_preset(kind)
	var data: Dictionary = res.get("data", {}) if res.get("data") is Dictionary else {}
	if not res.get("ok", false) or not (data.get("scenario") is Dictionary):
		toast_requested.emit("Preset '%s' failed: %s" % [kind, str(res.get("error", ""))], true)
		return res
	apply_doc(data["scenario"], true)
	if kind == "freight_contract":
		switch_subtab("contracts")
	toast_requested.emit("Loaded '%s' preset from Python server." % kind, false)
	return res


func load_scenario_by_id(scen_id: String, clone_as_custom: bool = false) -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var res: Dictionary = await api.load_mission(scen_id)
	var data: Dictionary = res.get("data", {}) if res.get("data") is Dictionary else {}
	if not res.get("ok", false) or not (data.get("scenario") is Dictionary):
		toast_requested.emit("Load scenario '%s' failed: %s" % [scen_id, str(res.get("error", ""))], true)
		return res
	var doc: Dictionary = UI.deep_copy(data["scenario"])
	var is_stock := bool(doc.get("is_stock", false))
	doc.erase("is_stock")
	if is_stock and clone_as_custom:
		doc["scenario_id"] = "custom_" + str(doc.get("scenario_id", scen_id))
		doc["title"] = "Custom " + str(doc.get("title", scen_id))
	apply_doc(doc, true)
	toast_requested.emit("Loaded scenario '%s'." % str(doc.get("scenario_id", scen_id)), false)
	return res


func load_selected_scenario(clone_as_custom: bool) -> void:
	var sid := UI.opt_selected_id(_template_opt, _template_ids)
	if not sid.is_empty():
		load_scenario_by_id(sid, clone_as_custom)


func apply_doc(doc: Dictionary, record_history: bool = true) -> void:
	current_doc = UI.deep_copy(doc)
	if record_history:
		history.push(current_doc)
	_selected_ship_idx = 0
	_selected_contact_idx = 0
	_selected_contract_idx = 0
	_apply_doc_to_ui()


func _ships_ref() -> Array:
	if current_doc.get("ships") is Array and not (current_doc["ships"] as Array).is_empty():
		return current_doc["ships"]
	if current_doc.get("ship") is Dictionary:
		return [current_doc["ship"]]
	return []


func _vec_to_str(arr: Variant) -> String:
	if arr is Array and (arr as Array).size() >= 3:
		var a: Array = arr
		return "%.1f, %.1f, %.1f" % [float(a[0]), float(a[1]), float(a[2])]
	return "0, 0, 0"


func _str_to_vec(txt: String) -> Array:
	var parts := txt.split(",")
	var out: Array = [0.0, 0.0, 0.0]
	for i in range(mini(3, parts.size())):
		out[i] = float(parts[i].strip_edges())
	return out


func _apply_doc_to_ui() -> void:
	_id_edit.text = str(current_doc.get("scenario_id", ""))
	_title_edit.text = str(current_doc.get("title", ""))
	_seed_edit.text = str(int(current_doc.get("seed", 42)))
	_brief_edit.text = str(current_doc.get("briefing", ""))
	_role_edit.text = str(current_doc.get("role_hint", ""))
	var wins: Array = current_doc.get("win_conditions", []) if current_doc.get("win_conditions") is Array else []
	var losses: Array = current_doc.get("loss_conditions", []) if current_doc.get("loss_conditions") is Array else []
	_win_edit.text = "\n".join(wins.map(func(x: Variant) -> String: return str(x)))
	_loss_edit.text = "\n".join(losses.map(func(x: Variant) -> String: return str(x)))

	_refresh_ship_list()
	_refresh_contact_list()
	var obj: Dictionary = current_doc.get("objective", {}) if current_doc.get("objective") is Dictionary else {}
	var oi := _obj_type_ids.find(str(obj.get("type", "sector_sandbox")))
	if oi >= 0:
		_obj_type_opt.select(oi)
	_obj_berth_edit.text = str(obj.get("berth_id", (current_doc.get("berth", {}) as Dictionary).get("id", "")))
	_obj_target_edit.text = str(obj.get("target_id", obj.get("hostile_id", "")))
	_refresh_contract_list()
	_redraw_arena()


func _refresh_ship_list() -> void:
	var ships := _ships_ref()
	_ship_opt.clear()
	for i in range(ships.size()):
		var s: Dictionary = ships[i]
		_ship_opt.add_item("%s (%s)" % [str(s.get("id", "ship_%d" % i)), str(s.get("hull_id", "corvette_escort"))])
	if not ships.is_empty():
		_selected_ship_idx = clampi(_selected_ship_idx, 0, ships.size() - 1)
		_ship_opt.select(_selected_ship_idx)
		_refresh_ship_fields()


func _refresh_ship_fields() -> void:
	var ships := _ships_ref()
	if _selected_ship_idx < 0 or _selected_ship_idx >= ships.size():
		return
	var s: Dictionary = ships[_selected_ship_idx]
	_ship_id_edit.text = str(s.get("id", "player_ship"))
	var hi := _ship_hull_ids.find(str(s.get("hull_id", "corvette_escort")))
	if hi >= 0:
		_ship_hull_opt.select(hi)
	_ship_pos_edit.text = _vec_to_str(s.get("position_m", [0, 0, 0]))
	_ship_vel_edit.text = _vec_to_str(s.get("velocity_mps", [0, 0, 0]))


func _sync_ship_from_ui() -> void:
	var ships := _ships_ref()
	if _selected_ship_idx < 0 or _selected_ship_idx >= ships.size():
		return
	var s: Dictionary = ships[_selected_ship_idx]
	s["id"] = _ship_id_edit.text.strip_edges()
	var hid := UI.opt_selected_id(_ship_hull_opt, _ship_hull_ids)
	if not hid.is_empty():
		s["hull_id"] = hid
	s["position_m"] = _str_to_vec(_ship_pos_edit.text)
	s["velocity_mps"] = _str_to_vec(_ship_vel_edit.text)
	_refresh_ship_list()
	_redraw_arena()


func _refresh_contact_list() -> void:
	var contacts: Array = current_doc.get("contacts", []) if current_doc.get("contacts") is Array else []
	_contact_opt.clear()
	for i in range(contacts.size()):
		var c: Dictionary = contacts[i]
		_contact_opt.add_item("%s [%s]" % [str(c.get("id", "c_%d" % i)), str(c.get("kind", "beacon"))])
	if not contacts.is_empty():
		_selected_contact_idx = clampi(_selected_contact_idx, 0, contacts.size() - 1)
		_contact_opt.select(_selected_contact_idx)
		_refresh_contact_fields()


func _refresh_contact_fields() -> void:
	var contacts: Array = current_doc.get("contacts", []) if current_doc.get("contacts") is Array else []
	if _selected_contact_idx < 0 or _selected_contact_idx >= contacts.size():
		return
	var c: Dictionary = contacts[_selected_contact_idx]
	_contact_id_edit.text = str(c.get("id", ""))
	var ki := _contact_kind_ids.find(str(c.get("kind", "beacon")))
	if ki >= 0:
		_contact_kind_opt.select(ki)
	_contact_pos_edit.text = _vec_to_str(c.get("position_m", [0, 0, 0]))
	_contact_vel_edit.text = _vec_to_str(c.get("velocity_mps", [0, 0, 0]))


func _sync_contact_from_ui() -> void:
	var contacts: Array = current_doc.get("contacts", []) if current_doc.get("contacts") is Array else []
	if _selected_contact_idx < 0 or _selected_contact_idx >= contacts.size():
		return
	var c: Dictionary = contacts[_selected_contact_idx]
	var old_id := str(c.get("id", ""))
	c["id"] = _contact_id_edit.text.strip_edges()
	c["kind"] = UI.opt_selected_id(_contact_kind_opt, _contact_kind_ids)
	c["position_m"] = _str_to_vec(_contact_pos_edit.text)
	c["velocity_mps"] = _str_to_vec(_contact_vel_edit.text)
	if current_doc.get("berth") is Dictionary and str((current_doc["berth"] as Dictionary).get("id", "")) == old_id:
		(current_doc["berth"] as Dictionary)["id"] = c["id"]
		(current_doc["berth"] as Dictionary)["position_m"] = c["position_m"].duplicate()
	_refresh_contact_list()
	_redraw_arena()


func _refresh_contract_list() -> void:
	var contracts: Array = current_doc.get("contracts", []) if current_doc.get("contracts") is Array else []
	_ctr_opt.clear()
	if contracts.is_empty():
		_ctr_opt.add_item("(No freight contracts)")
		return
	for i in range(contracts.size()):
		var c: Dictionary = contracts[i]
		_ctr_opt.add_item("%s · %d Cr · %s" % [str(c.get("id", "ctr")), int(c.get("reward_credits", 0)), str(c.get("kind", ""))])
	_selected_contract_idx = clampi(_selected_contract_idx, 0, contracts.size() - 1)
	_ctr_opt.select(_selected_contract_idx)
	_refresh_contract_fields()


func _refresh_contract_fields() -> void:
	var contracts: Array = current_doc.get("contracts", []) if current_doc.get("contracts") is Array else []
	if _selected_contract_idx < 0 or _selected_contract_idx >= contracts.size():
		return
	var c: Dictionary = contracts[_selected_contract_idx]
	_ctr_id_edit.text = str(c.get("id", ""))
	var ki := _ctr_kind_ids.find(str(c.get("kind", "haul_salvage")))
	if ki >= 0:
		_ctr_kind_opt.select(ki)
	_ctr_title_edit.text = str(c.get("title", ""))
	_ctr_customer_edit.text = str(c.get("customer", ""))
	_ctr_cargo_edit.text = str(c.get("cargo_label", ""))
	_ctr_target_edit.text = str(c.get("target_id", ""))
	_ctr_berth_edit.text = str(c.get("dest_berth", ""))
	_ctr_reward_edit.text = str(int(c.get("reward_credits", 950)))
	_ctr_deadline_edit.text = str(float(c.get("deadline_s", 3600.0)))


func _sync_contract_from_ui() -> void:
	var contracts: Array = current_doc.get("contracts", []) if current_doc.get("contracts") is Array else []
	if _selected_contract_idx < 0 or _selected_contract_idx >= contracts.size():
		return
	var c: Dictionary = contracts[_selected_contract_idx]
	c["id"] = _ctr_id_edit.text.strip_edges().to_lower()
	c["kind"] = UI.opt_selected_id(_ctr_kind_opt, _ctr_kind_ids)
	c["title"] = _ctr_title_edit.text.strip_edges()
	c["customer"] = _ctr_customer_edit.text.strip_edges()
	c["cargo_label"] = _ctr_cargo_edit.text.strip_edges()
	var tid := _ctr_target_edit.text.strip_edges()
	if not tid.is_empty():
		c["target_id"] = tid
	else:
		c.erase("target_id")
	var bid := _ctr_berth_edit.text.strip_edges()
	if not bid.is_empty():
		c["dest_berth"] = bid
	else:
		c.erase("dest_berth")
	c["reward_credits"] = int(float(_ctr_reward_edit.text))
	c["deadline_s"] = float(_ctr_deadline_edit.text)


func _add_contract() -> void:
	if not (current_doc.get("contracts") is Array):
		current_doc["contracts"] = []
	var contracts: Array = current_doc["contracts"]
	var contacts: Array = current_doc.get("contacts", []) if current_doc.get("contacts") is Array else []
	var first_berth := str((current_doc.get("berth", {}) as Dictionary).get("id", ""))
	var first_salvage := ""
	for c in contacts:
		if c is Dictionary:
			if first_berth.is_empty() and str(c.get("kind", "")) == "berth":
				first_berth = str(c.get("id", ""))
			if first_salvage.is_empty() and str(c.get("kind", "")) == "salvage":
				first_salvage = str(c.get("id", ""))
	var n := contracts.size() + 1
	var entry := {
		"id": "freight_contract_%02d" % n,
		"kind": "haul_salvage" if not first_salvage.is_empty() else "contested_delivery",
		"title": "Belt Freight Contract %d" % n,
		"customer": "Tycho Union Logistics",
		"cargo_label": "Refined Ice Core (480 kg)",
		"reward_credits": 950,
		"deadline_s": 3600.0,
	}
	if not first_salvage.is_empty():
		entry["target_id"] = first_salvage
	if not first_berth.is_empty():
		entry["dest_berth"] = first_berth
	contracts.push_back(entry)
	_selected_contract_idx = contracts.size() - 1
	_refresh_contract_list()
	_redraw_arena()


func _remove_contract() -> void:
	if not (current_doc.get("contracts") is Array):
		return
	var contracts: Array = current_doc["contracts"]
	if contracts.is_empty():
		return
	contracts.remove_at(clampi(_selected_contract_idx, 0, contracts.size() - 1))
	if contracts.is_empty():
		current_doc.erase("contracts")
	_selected_contract_idx = maxi(0, _selected_contract_idx - 1)
	_refresh_contract_list()
	_redraw_arena()


func _add_ship() -> void:
	var ships: Array = _ships_ref().duplicate(true)
	current_doc.erase("ship")
	var n := ships.size() + 1
	ships.push_back({
		"id": "wing_%d" % n,
		"faction": "alpha" if n % 2 == 1 else "bravo",
		"hull_id": "corvette_escort",
		"physics_model": "expanse_v1",
		"position_m": [float(n) * 400.0, 180.0, 0.0],
		"velocity_mps": [0.0, 0.0, 0.0],
	})
	current_doc["ships"] = ships
	_selected_ship_idx = ships.size() - 1
	_refresh_ship_list()
	_redraw_arena()


func _add_contact() -> void:
	if not (current_doc.get("contacts") is Array):
		current_doc["contacts"] = []
	var contacts: Array = current_doc["contacts"]
	var n := contacts.size() + 1
	contacts.push_back({
		"id": "nav_contact_%d" % n,
		"kind": "beacon",
		"position_m": [1200.0 + float(n) * 350.0, -240.0, 0.0],
		"velocity_mps": [0.0, 0.0, 0.0],
		"emission": 1.3,
	})
	_selected_contact_idx = contacts.size() - 1
	_refresh_contact_list()
	_redraw_arena()


func _add_gravity() -> void:
	if not (current_doc.get("gravity_sources") is Array):
		current_doc["gravity_sources"] = []
	var gravs: Array = current_doc["gravity_sources"]
	var n := gravs.size() + 1
	gravs.push_back({
		"id": "ceres_rock_%d" % n,
		"position_m": [-4500.0 * float(n), 0.0, 0.0],
		"mu": 1_600_000_000.0,
		"radius_m": 1500.0,
		"soi_radius_m": 32000.0,
	})
	_redraw_arena()


func snap_selected_orbit() -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var gravs: Array = current_doc.get("gravity_sources", []) if current_doc.get("gravity_sources") is Array else []
	if gravs.is_empty():
		toast_requested.emit("Add a gravity body first (+ GRAVITY).", true)
		return {"ok": false, "error": "no_gravity_body"}
	var g: Dictionary = gravs[0]
	var res: Dictionary = await api.orbit_snap(g, maxf(float(g.get("radius_m", 1500.0)) * 3.0, 6000.0), 15.0, true)
	if not res.get("ok", false):
		toast_requested.emit("Orbit snap failed: %s" % str(res.get("error", "")), true)
		return res
	var d: Dictionary = res["data"]
	var contacts: Array = current_doc.get("contacts", []) if current_doc.get("contacts") is Array else []
	if _selected_kind == "contact" and _selected_contact_idx >= 0 and _selected_contact_idx < contacts.size():
		(contacts[_selected_contact_idx] as Dictionary)["position_m"] = d["position_m"]
		(contacts[_selected_contact_idx] as Dictionary)["velocity_mps"] = d["velocity_mps"]
		(contacts[_selected_contact_idx] as Dictionary)["gravity_bound"] = true
		_refresh_contact_fields()
	else:
		var ships := _ships_ref()
		if _selected_ship_idx >= 0 and _selected_ship_idx < ships.size():
			(ships[_selected_ship_idx] as Dictionary)["position_m"] = d["position_m"]
			(ships[_selected_ship_idx] as Dictionary)["velocity_mps"] = d["velocity_mps"]
			_refresh_ship_fields()
	_redraw_arena()
	toast_requested.emit("Snapped entity to circular Keplerian orbit (v=%.1f m/s)." % float(d.get("orbital_speed_mps", 0.0)), false)
	return res


func sync_doc_from_ui() -> Dictionary:
	current_doc["scenario_id"] = _id_edit.text.strip_edges().to_lower()
	current_doc["title"] = _title_edit.text.strip_edges()
	current_doc["seed"] = int(_seed_edit.text)
	current_doc["briefing"] = _brief_edit.text.strip_edges()
	current_doc["role_hint"] = _role_edit.text.strip_edges()
	var w_arr: Array = []
	for ln in _win_edit.text.split("\n"):
		if not ln.strip_edges().is_empty():
			w_arr.push_back(ln.strip_edges())
	current_doc["win_conditions"] = w_arr
	var l_arr: Array = []
	for ln in _loss_edit.text.split("\n"):
		if not ln.strip_edges().is_empty():
			l_arr.push_back(ln.strip_edges())
	current_doc["loss_conditions"] = l_arr
	if current_doc.get("contracts") is Array and not (current_doc["contracts"] as Array).is_empty():
		_sync_contract_from_ui()
	return current_doc


func _redraw_arena() -> void:
	if _arena != null:
		_arena.set_mission(current_doc, _selected_kind, _selected_ship_idx if _selected_kind == "ship" else _selected_contact_idx, _view_plane)


func validate_current(auto_deconflict: bool = false) -> Dictionary:
	if api == null:
		return {"ok": false, "valid": false, "error": "api_not_connected"}
	var payload := sync_doc_from_ui()
	history.push(payload)
	var res: Dictionary = await api.validate_mission(payload, auto_deconflict)
	last_validation = res
	var data: Dictionary = res.get("data", {}) if res.get("data") is Dictionary else {}
	if not res.get("ok", false) or not bool(data.get("valid", false)):
		var err := str(data.get("error", res.get("error", "validation_failed")))
		UI.set_banner_state(_cert_banner, "REJECTED · %s" % err, true)
		_warnings_lbl.text = ""
		toast_requested.emit("Mission rejected: %s" % err, true)
		return res
	if auto_deconflict and data.get("resolved") is Dictionary:
		apply_doc(data["resolved"], true)
	UI.set_banner_state(_cert_banner, "CERTIFIED · 10-TICK SIM BOOT & STRICT LINTER OK", false)
	var m: Dictionary = data.get("metrics", {}) if data.get("metrics") is Dictionary else {}
	_metrics_lbl.text = "Wire: %d / %d B (%.1f%%) | Boot: %s | Entities: %dS / %dC | Contracts: %d | Span: %.2f km" % [
		int(m.get("raw_snapshot_bytes", 0)),
		int(m.get("wire_budget_max_bytes", 15000)),
		float(m.get("wire_budget_pct", 0.0)),
		str(m.get("boot_status", "OK")),
		int(m.get("ship_count", 0)),
		int(m.get("contact_count", 0)),
		int(m.get("contract_count", 0)),
		float(m.get("arena_span_km", 0.0)),
	]
	var brief: Dictionary = m.get("mission_brief", {}) if m.get("mission_brief") is Dictionary else {}
	_brief_preview_lbl.text = "BRIEF PREVIEW · %s\n%s" % [str(brief.get("title", "")), str(brief.get("briefing", ""))]
	var warns: Array = data.get("warnings", []) if data.get("warnings") is Array else []
	_warnings_lbl.text = ("\n".join(warns.map(func(x: Variant) -> String: return "WARN: " + str(x)))) if not warns.is_empty() else ""
	_redraw_arena()
	return res


func save_current() -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var payload := sync_doc_from_ui()
	var res: Dictionary = await api.save_mission(payload)
	var data: Dictionary = res.get("data", {}) if res.get("data") is Dictionary else {}
	if not res.get("ok", false):
		var err := str(data.get("error", res.get("error", "save_failed")))
		UI.set_banner_state(_cert_banner, "SAVE REJECTED (%d) · %s" % [int(res.get("status", 0)), err], true)
		toast_requested.emit("Mission save rejected: %s" % err, true)
		return res
	UI.set_banner_state(_cert_banner, "SAVED MISSION '%s' (hash=%s)" % [str(data.get("item_id", "")), str(data.get("content_hash", ""))], false)
	toast_requested.emit("Saved custom mission '%s' to overlay." % str(data.get("item_id", "")), false)
	catalogue_reload_requested.emit()
	return res


func delete_current() -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var sid := _id_edit.text.strip_edges().to_lower()
	var res: Dictionary = await api.delete_mission(sid)
	if not res.get("ok", false):
		toast_requested.emit("Delete failed: %s" % str(res.get("error", "")), true)
		return res
	toast_requested.emit("Deleted custom mission '%s'." % sid, false)
	catalogue_reload_requested.emit()
	return res


func dry_run_current() -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var sid := _id_edit.text.strip_edges().to_lower()
	var res: Dictionary = await api.playtest_mission(sid, "", true)
	var data: Dictionary = res.get("data", {}) if res.get("data") is Dictionary else {}
	if not res.get("ok", false):
		toast_requested.emit("Mission dry-run failed: %s" % str(res.get("error", "")), true)
		return res
	toast_requested.emit("15-tick mission dry-run OK: ship=%s contacts=%d outcome=%s" % [str(data.get("ship_id", "")), int(data.get("contact_count", 0)), str(data.get("outcome", ""))], false)
	return res


func launch_sortie() -> void:
	var sid := _id_edit.text.strip_edges().to_lower()
	launch_sortie_requested.emit({"scenario": sid, "hull": "", "loadout": "", "difficulty": "spacer", "seed": int(_seed_edit.text), "crew": false})


func perform_undo() -> bool:
	var prev := history.undo()
	if prev.is_empty():
		return false
	apply_doc(prev, false)
	return true


func perform_redo() -> bool:
	var nxt := history.redo()
	if nxt.is_empty():
		return false
	apply_doc(nxt, false)
	return true
