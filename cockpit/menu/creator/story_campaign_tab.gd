extends HBoxContainer
## LS-04 (ADR-107): Native Godot CS-03 Story, Radio Hails & Branching Campaign DAG Editor.
## Features a native 2D Campaign DAG Canvas, narrative hail walkthrough dry-run, and shared Python linter.

signal toast_requested(msg: String, is_error: bool)
signal catalogue_reload_requested
signal json_inspect_requested(title: String, doc: Dictionary, on_apply: Callable)

const UI = preload("res://menu/creator/creator_ui_helpers.gd")
const ExpanseTheme = preload("res://theme/expanse_theme.gd")


class _DagCanvas extends Control:
	var campaign_doc: Dictionary = {}
	var _mono: Font

	func _init() -> void:
		custom_minimum_size = Vector2(320, 170)
		size_flags_horizontal = Control.SIZE_EXPAND_FILL
		focus_mode = Control.FOCUS_NONE
		_mono = ExpanseTheme.mono_bold()

	func set_campaign(doc: Dictionary) -> void:
		campaign_doc = doc
		queue_redraw()

	func _draw() -> void:
		var font := _mono if _mono != null else ExpanseTheme.mono_bold()
		draw_rect(Rect2(Vector2.ZERO, size), Color(0.02, 0.04, 0.08, 0.96), true)
		draw_rect(Rect2(Vector2.ZERO, size), Color("33445e"), false, 1.0)
		var missions: Array = campaign_doc.get("missions", []) if campaign_doc.get("missions") is Array else []
		draw_string(font, Vector2(8, 15), "NATIVE CAMPAIGN DAG (%d NODES)" % missions.size(), HORIZONTAL_ALIGNMENT_LEFT, -1, 10, Color("8de4dd"))
		if missions.is_empty():
			return
		var entry_id := str(campaign_doc.get("entry_node_id", ""))
		var pos_map := {}
		var step_x := maxf(105.0, (size.x - 40.0) / float(maxi(1, missions.size())))
		for i in range(missions.size()):
			var m: Dictionary = missions[i]
			var nid := str(m.get("node_id", "n_%d" % i))
			var act := int(m.get("act", 1))
			var x := 24.0 + float(i) * step_x + step_x * 0.42
			var y := 54.0 + float((i % 2) * 44) + float((act - 1) * 10)
			y = clampf(y, 44.0, size.y - 36.0)
			pos_map[nid] = Vector2(x, y)

		# Edges first
		for m_v in missions:
			if not (m_v is Dictionary):
				continue
			var m: Dictionary = m_v
			var src_id := str(m.get("node_id", ""))
			if not pos_map.has(src_id):
				continue
			var p0: Vector2 = pos_map[src_id]
			var def_nxt := str(m.get("default_next_node_id", ""))
			if pos_map.has(def_nxt):
				draw_line(p0, pos_map[def_nxt], Color("7ce8ff"), 1.8)
			var rules: Array = m.get("next_mission_rules", []) if m.get("next_mission_rules") is Array else []
			for r_v in rules:
				if r_v is Dictionary:
					var b_nxt := str((r_v as Dictionary).get("next_node_id", ""))
					if pos_map.has(b_nxt):
						draw_dashed_line(p0, pos_map[b_nxt], Color("ffb275"), 1.8, 5.0)

		# Nodes
		for m_v in missions:
			if not (m_v is Dictionary):
				continue
			var m: Dictionary = m_v
			var nid := str(m.get("node_id", ""))
			if not pos_map.has(nid):
				continue
			var p: Vector2 = pos_map[nid]
			var is_entry := (nid == entry_id)
			var box := Rect2(p - Vector2(46, 18), Vector2(92, 36))
			draw_rect(box, Color(0.08, 0.14, 0.22, 0.95), true)
			draw_rect(box, Color("62f5a8") if is_entry else Color("7ce8ff"), false, 2.0 if is_entry else 1.2)
			draw_string(font, box.position + Vector2(5, 14), "A%d·M%d %s" % [int(m.get("act", 1)), int(m.get("mission_num", 1)), nid.left(8)], HORIZONTAL_ALIGNMENT_LEFT, 82, 9, Color("eef4ff"))
			draw_string(font, box.position + Vector2(5, 28), str(m.get("scenario_id", "")).left(14), HORIZONTAL_ALIGNMENT_LEFT, 82, 8, Color("9ab6d1"))


var api: Node
var mode := "campaign"  # "campaign" | "story"
var campaign_doc: Dictionary = {}
var narrative_doc: Dictionary = {}
var last_validation: Dictionary = {}
var history := UI.DraftHistory.new()

var _mode_btns: Dictionary = {}
var _camp_pane: VBoxContainer
var _story_pane: VBoxContainer
var _dag_canvas: _DagCanvas

# Campaign fields
var _camp_opt: OptionButton
var _camp_ids: Array[String] = []
var _camp_id_edit: LineEdit
var _camp_title_edit: LineEdit
var _camp_desc_edit: TextEdit
var _camp_entry_edit: LineEdit
var _node_opt: OptionButton
var _selected_node_idx := 0
var _node_id_edit: LineEdit
var _node_scen_edit: LineEdit
var _node_title_edit: LineEdit
var _node_hull_edit: LineEdit
var _node_act_edit: LineEdit
var _node_next_edit: LineEdit
var _node_brief_edit: TextEdit

# Story fields
var _story_preset_opt: OptionButton
var _story_preset_ids: Array[String] = []
var _story_target_scen_edit: LineEdit
var _story_brief_edit: TextEdit
var _story_json_edit: TextEdit

# Right audit panel
var _cert_banner: Label
var _metrics_lbl: Label
var _walkthrough_lbl: Label


func _ready() -> void:
	size_flags_horizontal = Control.SIZE_EXPAND_FILL
	size_flags_vertical = Control.SIZE_EXPAND_FILL
	add_theme_constant_override("separation", 12)
	_build_ui()
	_load_default_docs()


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

	lp.add_child(UI.mk_section_hdr("CS-03 · STORY, RADIO HAILS & CAMPAIGN GRAPH EDITOR"))

	var m_row := HFlowContainer.new()
	m_row.add_theme_constant_override("h_separation", 6)
	lp.add_child(m_row)
	for pair in [["campaign", "CAMPAIGN ARC (DAG)"], ["story", "RADIO HAILS & STORY"]]:
		var mk: String = pair[0]
		var mb := UI.mk_btn(str(pair[1]), func() -> void: switch_mode(mk))
		m_row.add_child(mb)
		_mode_btns[mk] = mb

	# CAMPAIGN PANE
	_camp_pane = VBoxContainer.new()
	_camp_pane.add_theme_constant_override("separation", 8)
	lp.add_child(_camp_pane)

	var c_bar := HFlowContainer.new()
	c_bar.add_theme_constant_override("h_separation", 6)
	c_bar.add_theme_constant_override("v_separation", 6)
	_camp_pane.add_child(c_bar)
	_camp_opt = UI.mk_field_opt(c_bar, "Custom Campaign")
	_camp_opt.custom_minimum_size = Vector2(210, 32)
	c_bar.add_child(UI.mk_btn("OPEN CAMPAIGN", func() -> void: load_selected_campaign(), "7ce8ff"))
	c_bar.add_child(UI.mk_btn("PRESET: 3-ACT ARC", func() -> void: load_campaign_preset("three_act_branching"), "ffb275"))
	c_bar.add_child(UI.mk_btn("PRESET: CO-OP ARC", func() -> void: load_campaign_preset("coop_squadron_arc")))

	_dag_canvas = _DagCanvas.new()
	_camp_pane.add_child(_dag_canvas)

	var cm_grid := GridContainer.new()
	cm_grid.columns = 3
	cm_grid.add_theme_constant_override("h_separation", 8)
	_camp_pane.add_child(cm_grid)
	_camp_id_edit = UI.mk_field_text(cm_grid, "Campaign ID", "custom_freight_arc_01")
	_camp_title_edit = UI.mk_field_text(cm_grid, "Campaign Title", "Belt Logistics Miniseries")
	_camp_entry_edit = UI.mk_field_text(cm_grid, "Entry Node ID", "m1_freight")
	_camp_desc_edit = UI.mk_field_textarea(_camp_pane, "Campaign Description", 56.0)

	var n_bar := HBoxContainer.new()
	n_bar.add_theme_constant_override("separation", 6)
	_camp_pane.add_child(n_bar)
	_node_opt = UI.mk_field_opt(n_bar, "Mission Node in Arc")
	_node_opt.item_selected.connect(func(idx: int) -> void:
		_selected_node_idx = idx
		_refresh_node_fields()
	)
	var add_nb := UI.mk_btn("+ NODE", func() -> void: _add_mission_node(), "62f5a8")
	add_nb.size_flags_vertical = Control.SIZE_SHRINK_END
	n_bar.add_child(add_nb)
	var rm_nb := UI.mk_btn("REMOVE", func() -> void: _remove_mission_node(), "ff8070")
	rm_nb.size_flags_vertical = Control.SIZE_SHRINK_END
	n_bar.add_child(rm_nb)
	var app_nb := UI.mk_btn("APPLY NODE", func() -> void:
		_sync_node_from_ui()
		_refresh_node_list()
		_dag_canvas.set_campaign(campaign_doc)
	, "7ce8ff")
	app_nb.size_flags_vertical = Control.SIZE_SHRINK_END
	n_bar.add_child(app_nb)

	var n_grid := GridContainer.new()
	n_grid.columns = 3
	n_grid.add_theme_constant_override("h_separation", 8)
	_camp_pane.add_child(n_grid)
	_node_id_edit = UI.mk_field_text(n_grid, "Node ID", "m1_freight")
	_node_scen_edit = UI.mk_field_text(n_grid, "Scenario ID", "salvage_job_01")
	_node_title_edit = UI.mk_field_text(n_grid, "Node Title", "First Ice Run")
	_node_hull_edit = UI.mk_field_text(n_grid, "Default Hull", "heavy_tug")
	_node_act_edit = UI.mk_field_text(n_grid, "Act #", "1")
	_node_next_edit = UI.mk_field_text(n_grid, "Default Next Node", "")
	_node_brief_edit = UI.mk_field_textarea(_camp_pane, "Node Arc Brief", 54.0)

	# STORY PANE
	_story_pane = VBoxContainer.new()
	_story_pane.add_theme_constant_override("separation", 8)
	lp.add_child(_story_pane)

	var st_bar := HBoxContainer.new()
	st_bar.add_theme_constant_override("separation", 6)
	_story_pane.add_child(st_bar)
	_story_preset_opt = UI.mk_field_opt(st_bar, "Story Hail Preset")
	_story_preset_ids = UI.populate_opt(_story_preset_opt, [
		["smuggler_inspection", "Smuggler Inspection & IFF Bluff"],
		["distress_blackbox", "Distress Signal & Black Box"],
		["multi_stage_parley", "Multi-Stage LIDAR Parley"],
	])
	var st_load := UI.mk_btn("LOAD PRESET", func() -> void: load_story_preset(UI.opt_selected_id(_story_preset_opt, _story_preset_ids)), "7ce8ff")
	st_load.size_flags_vertical = Control.SIZE_SHRINK_END
	st_bar.add_child(st_load)

	_story_target_scen_edit = UI.mk_field_text(_story_pane, "Attach Target Scenario ID", "custom_story_mission_01")
	_story_brief_edit = UI.mk_field_textarea(_story_pane, "Narrative Briefing", 58.0)
	_story_json_edit = UI.mk_field_textarea(_story_pane, "Narrative Graph JSON (hails, triggers, IFF bluffs, flags, reputation)", 200.0)

	# RIGHT COLUMN: Linter + Walkthrough Simulator + Actions
	var right_pair := UI.mk_scroll_column(330.0, 0.9)
	var right_scroll: ScrollContainer = right_pair[0]
	var rv: VBoxContainer = right_pair[1]
	add_child(right_scroll)

	var audit_panel := UI.mk_panel("accent_amber", 10, 0.88)
	rv.add_child(audit_panel)
	var ap := VBoxContainer.new()
	ap.add_theme_constant_override("separation", 8)
	audit_panel.add_child(ap)

	ap.add_child(UI.mk_section_hdr("CAMPAIGN DAG & NARRATIVE LINTER", "ffb275"))
	_cert_banner = UI.mk_banner("READY · Click VALIDATE to lint DAG acyclicity, reachability & hails")
	ap.add_child(_cert_banner)

	_metrics_lbl = Label.new()
	_metrics_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_metrics_lbl.add_theme_font_size_override("font_size", 11)
	ap.add_child(_metrics_lbl)

	var act_row := HFlowContainer.new()
	act_row.add_theme_constant_override("h_separation", 6)
	act_row.add_theme_constant_override("v_separation", 6)
	ap.add_child(act_row)
	act_row.add_child(UI.mk_btn("VALIDATE", func() -> void: validate_current(), "62f5a8"))
	act_row.add_child(UI.mk_btn("SAVE CAMPAIGN", func() -> void: save_campaign(), "7ce8ff"))
	act_row.add_child(UI.mk_btn("DELETE CAMPAIGN", func() -> void: delete_campaign(), "ff8070"))
	act_row.add_child(UI.mk_btn("WALKTHROUGH DRY-RUN", func() -> void: simulate_story_walkthrough(), "ffb275"))
	act_row.add_child(UI.mk_btn("ATTACH STORY TO SCENARIO", func() -> void: attach_story(), "7ce8ff"))
	act_row.add_child(UI.mk_btn("JSON INSPECT / IMPORT", func() -> void:
		if mode == "campaign":
			sync_campaign_from_ui()
			json_inspect_requested.emit("Campaign DAG JSON", campaign_doc, func(new_doc: Dictionary) -> void:
				apply_campaign_doc(new_doc, true)
			)
		else:
			sync_story_from_ui()
			json_inspect_requested.emit("Narrative Story JSON", narrative_doc, func(new_doc: Dictionary) -> void:
				apply_story_doc(new_doc)
			)
	))

	_walkthrough_lbl = Label.new()
	_walkthrough_lbl.text = "Walkthrough output will appear here."
	_walkthrough_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_walkthrough_lbl.add_theme_font_size_override("font_size", 11)
	_walkthrough_lbl.add_theme_color_override("font_color", Color("d8e2f0"))
	ap.add_child(_walkthrough_lbl)

	switch_mode("campaign")


func _load_default_docs() -> void:
	campaign_doc = {
		"campaign_id": "custom_freight_arc_01",
		"title": "Belt Logistics Miniseries",
		"description": "Two-mission freight and escort arc across Ceres and Tycho.",
		"entry_node_id": "m1_freight",
		"missions": [
			{
				"node_id": "m1_freight",
				"scenario_id": "salvage_job_01",
				"act": 1,
				"mission_num": 1,
				"title": "Ice Core Contract",
				"default_hull": "heavy_tug",
				"brief": "Deliver refined ice core to Tycho South Collar.",
				"default_next_node_id": "m2_escort",
				"next_mission_rules": [],
			},
			{
				"node_id": "m2_escort",
				"scenario_id": "encounter_01",
				"act": 1,
				"mission_num": 2,
				"title": "Contested Return",
				"default_hull": "corvette_escort",
				"brief": "Escort the Belt freight lane past raiders.",
				"default_next_node_id": null,
				"next_mission_rules": [],
			},
		],
	}
	narrative_doc = {
		"mission_id": "custom_story_mission_01",
		"briefing": "Radio contact on Ceres freight lane.",
		"initial_reputation": {"tycho_union": 0, "ceres_combine": 0, "pallas_syndicate": 0, "coalition_navy": 0},
		"initial_flags": {},
		"hails": [
			{
				"id": "hail_open",
				"sender": "TYCHO DISPATCH",
				"faction": "tycho_union",
				"trigger": {"tick_gte": 20},
				"text": "Confirm manifest clearance for Tycho South Collar.",
				"timeout_ticks": 2400,
				"timeout_choice": "ack_copy",
				"choices": [
					{"id": "ack_copy", "label": "Copy manifest — en route", "effects": {"set_flag": {"manifest_acked": true}, "reputation": {"tycho_union": 3}}},
				],
			},
		],
	}
	history.push(campaign_doc)
	_apply_campaign_to_ui()
	_apply_story_to_ui()


func switch_mode(m: String) -> void:
	mode = m
	_camp_pane.visible = (m == "campaign")
	_story_pane.visible = (m == "story")
	for k in _mode_btns:
		(_mode_btns[k] as Button).add_theme_color_override("font_color", Color("62f5a8") if k == m else Color("c8d3e6"))


func on_catalogue_updated(cat: Dictionary) -> void:
	var c_map: Dictionary = cat.get("campaigns", {}) if cat.get("campaigns") is Dictionary else {}
	var entries: Array = []
	var keys := c_map.keys()
	keys.sort()
	for k in keys:
		var ks := str(k)
		var d: Dictionary = c_map[k] if c_map[k] is Dictionary else {}
		entries.append([ks, "%s (%s)" % [str(d.get("title", ks)), ks]])
	if entries.is_empty():
		entries.append(["", "(No custom campaigns saved)"])
	_camp_ids = UI.populate_opt(_camp_opt, entries, str(campaign_doc.get("campaign_id", "")))


func load_campaign_by_id(cid: String) -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var res: Dictionary = await api.load_campaign(cid)
	var data: Dictionary = res.get("data", {}) if res.get("data") is Dictionary else {}
	if not res.get("ok", false) or not (data.get("campaign") is Dictionary):
		toast_requested.emit("Load campaign '%s' failed: %s" % [cid, str(res.get("error", ""))], true)
		return res
	apply_campaign_doc(data["campaign"], true)
	toast_requested.emit("Loaded campaign '%s'." % cid, false)
	return res


func load_selected_campaign() -> void:
	var cid := UI.opt_selected_id(_camp_opt, _camp_ids)
	if not cid.is_empty():
		load_campaign_by_id(cid)


func load_campaign_preset(kind: String) -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var res: Dictionary = await api.load_campaign_preset(kind)
	var data: Dictionary = res.get("data", {}) if res.get("data") is Dictionary else {}
	if not res.get("ok", false) or not (data.get("campaign") is Dictionary):
		toast_requested.emit("Campaign preset failed: %s" % str(res.get("error", "")), true)
		return res
	apply_campaign_doc(data["campaign"], true)
	toast_requested.emit("Loaded campaign preset '%s'." % kind, false)
	return res


func load_story_preset(kind: String) -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var res: Dictionary = await api.load_story_preset(kind)
	var data: Dictionary = res.get("data", {}) if res.get("data") is Dictionary else {}
	if not res.get("ok", false) or not (data.get("narrative") is Dictionary):
		toast_requested.emit("Story preset failed: %s" % str(res.get("error", "")), true)
		return res
	apply_story_doc(data["narrative"])
	toast_requested.emit("Loaded story preset '%s'." % kind, false)
	return res


func apply_campaign_doc(doc: Dictionary, record_history: bool = true) -> void:
	campaign_doc = UI.deep_copy(doc)
	campaign_doc.erase("is_stock")
	if record_history:
		history.push(campaign_doc)
	_selected_node_idx = 0
	_apply_campaign_to_ui()


func apply_story_doc(doc: Dictionary) -> void:
	narrative_doc = UI.deep_copy(doc)
	_apply_story_to_ui()


func _apply_campaign_to_ui() -> void:
	_camp_id_edit.text = str(campaign_doc.get("campaign_id", ""))
	_camp_title_edit.text = str(campaign_doc.get("title", ""))
	_camp_desc_edit.text = str(campaign_doc.get("description", ""))
	_camp_entry_edit.text = str(campaign_doc.get("entry_node_id", ""))
	_refresh_node_list()
	_dag_canvas.set_campaign(campaign_doc)


func _apply_story_to_ui() -> void:
	_story_brief_edit.text = str(narrative_doc.get("briefing", ""))
	_story_json_edit.text = JSON.stringify(narrative_doc, "  ")


func _refresh_node_list() -> void:
	var missions: Array = campaign_doc.get("missions", []) if campaign_doc.get("missions") is Array else []
	_node_opt.clear()
	for i in range(missions.size()):
		var m: Dictionary = missions[i]
		_node_opt.add_item("Act %d·M%d %s (%s)" % [int(m.get("act", 1)), int(m.get("mission_num", i + 1)), str(m.get("node_id", "")), str(m.get("scenario_id", ""))])
	if not missions.is_empty():
		_selected_node_idx = clampi(_selected_node_idx, 0, missions.size() - 1)
		_node_opt.select(_selected_node_idx)
		_refresh_node_fields()


func _refresh_node_fields() -> void:
	var missions: Array = campaign_doc.get("missions", []) if campaign_doc.get("missions") is Array else []
	if _selected_node_idx < 0 or _selected_node_idx >= missions.size():
		return
	var m: Dictionary = missions[_selected_node_idx]
	_node_id_edit.text = str(m.get("node_id", ""))
	_node_scen_edit.text = str(m.get("scenario_id", ""))
	_node_title_edit.text = str(m.get("title", ""))
	_node_hull_edit.text = str(m.get("default_hull", "corvette_escort"))
	_node_act_edit.text = str(int(m.get("act", 1)))
	var nxt: Variant = m.get("default_next_node_id", null)
	_node_next_edit.text = "" if nxt == null else str(nxt)
	_node_brief_edit.text = str(m.get("brief", ""))


func _sync_node_from_ui() -> void:
	var missions: Array = campaign_doc.get("missions", []) if campaign_doc.get("missions") is Array else []
	if _selected_node_idx < 0 or _selected_node_idx >= missions.size():
		return
	var m: Dictionary = missions[_selected_node_idx]
	m["node_id"] = _node_id_edit.text.strip_edges().to_lower()
	m["scenario_id"] = _node_scen_edit.text.strip_edges().to_lower()
	m["title"] = _node_title_edit.text.strip_edges()
	m["default_hull"] = _node_hull_edit.text.strip_edges().to_lower()
	m["act"] = maxi(1, int(_node_act_edit.text))
	var nxt := _node_next_edit.text.strip_edges().to_lower()
	m["default_next_node_id"] = null if nxt.is_empty() else nxt
	m["brief"] = _node_brief_edit.text.strip_edges()


func _add_mission_node() -> void:
	if not (campaign_doc.get("missions") is Array):
		campaign_doc["missions"] = []
	var missions: Array = campaign_doc["missions"]
	var n := missions.size() + 1
	missions.push_back({
		"node_id": "m%d_node" % n,
		"scenario_id": "encounter_01",
		"act": 1,
		"mission_num": n,
		"title": "Mission %d" % n,
		"default_hull": "corvette_escort",
		"brief": "Continue the campaign.",
		"default_next_node_id": null,
		"next_mission_rules": [],
	})
	_selected_node_idx = missions.size() - 1
	_refresh_node_list()
	_dag_canvas.set_campaign(campaign_doc)


func _remove_mission_node() -> void:
	var missions: Array = campaign_doc.get("missions", []) if campaign_doc.get("missions") is Array else []
	if missions.size() <= 1:
		toast_requested.emit("Campaign requires at least 1 mission node.", true)
		return
	missions.remove_at(clampi(_selected_node_idx, 0, missions.size() - 1))
	_selected_node_idx = maxi(0, _selected_node_idx - 1)
	_refresh_node_list()
	_dag_canvas.set_campaign(campaign_doc)


func sync_campaign_from_ui() -> Dictionary:
	campaign_doc["campaign_id"] = _camp_id_edit.text.strip_edges().to_lower()
	campaign_doc["title"] = _camp_title_edit.text.strip_edges()
	campaign_doc["description"] = _camp_desc_edit.text.strip_edges()
	campaign_doc["entry_node_id"] = _camp_entry_edit.text.strip_edges().to_lower()
	_sync_node_from_ui()
	_dag_canvas.set_campaign(campaign_doc)
	return campaign_doc


func sync_story_from_ui() -> Dictionary:
	var parsed: Variant = JSON.parse_string(_story_json_edit.text)
	if parsed is Dictionary:
		narrative_doc = parsed
	if not _story_brief_edit.text.strip_edges().is_empty():
		narrative_doc["briefing"] = _story_brief_edit.text.strip_edges()
	return narrative_doc


func validate_current() -> Dictionary:
	if api == null:
		return {"ok": false, "valid": false, "error": "api_not_connected"}
	if mode == "campaign":
		var payload := sync_campaign_from_ui()
		history.push(payload)
		var res: Dictionary = await api.validate_campaign(payload)
		last_validation = res
		var data: Dictionary = res.get("data", {}) if res.get("data") is Dictionary else {}
		if not res.get("ok", false) or not bool(data.get("valid", false)):
			var err := str(data.get("error", res.get("error", "campaign_invalid")))
			UI.set_banner_state(_cert_banner, "CAMPAIGN REJECTED · %s" % err, true)
			toast_requested.emit("Campaign rejected: %s" % err, true)
			return res
		var m: Dictionary = data.get("metrics", {}) if data.get("metrics") is Dictionary else {}
		UI.set_banner_state(_cert_banner, "CAMPAIGN DAG CERTIFIED · ACYCLIC & REACHABLE", false)
		_metrics_lbl.text = "Nodes: %d | Acts: %d | Branches: %d | Endings: %d" % [
			int(m.get("mission_count", 0)),
			int(m.get("act_count", 0)),
			int(m.get("branch_rule_count", 0)),
			int(m.get("finale_count", 0)),
		]
		return res
	var s_payload := sync_story_from_ui()
	var s_res: Dictionary = await api.validate_story(s_payload)
	last_validation = s_res
	var sd: Dictionary = s_res.get("data", {}) if s_res.get("data") is Dictionary else {}
	if not s_res.get("ok", false) or not bool(sd.get("valid", false)):
		var err := str(sd.get("error", s_res.get("error", "story_invalid")))
		UI.set_banner_state(_cert_banner, "STORY REJECTED · %s" % err, true)
		return s_res
	var sm: Dictionary = sd.get("metrics", {}) if sd.get("metrics") is Dictionary else {}
	UI.set_banner_state(_cert_banner, "NARRATIVE CERTIFIED · %d HAILS, %d CHOICES" % [int(sm.get("hail_count", 0)), int(sm.get("choice_count", 0))], false)
	_metrics_lbl.text = "Hails: %d | Choices: %d | IFF Bluffs: %d" % [int(sm.get("hail_count", 0)), int(sm.get("choice_count", 0)), int(sm.get("iff_bluff_count", 0))]
	return s_res


func save_campaign() -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var payload := sync_campaign_from_ui()
	var res: Dictionary = await api.save_campaign(payload)
	var data: Dictionary = res.get("data", {}) if res.get("data") is Dictionary else {}
	if not res.get("ok", false):
		var err := str(data.get("error", res.get("error", "save_failed")))
		UI.set_banner_state(_cert_banner, "SAVE REJECTED (%d) · %s" % [int(res.get("status", 0)), err], true)
		toast_requested.emit("Campaign save rejected: %s" % err, true)
		return res
	UI.set_banner_state(_cert_banner, "SAVED CAMPAIGN '%s'" % str(data.get("item_id", "")), false)
	toast_requested.emit("Saved campaign '%s' to overlay." % str(data.get("item_id", "")), false)
	catalogue_reload_requested.emit()
	return res


func delete_campaign() -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var cid := _camp_id_edit.text.strip_edges().to_lower()
	var res: Dictionary = await api.delete_campaign(cid)
	if not res.get("ok", false):
		toast_requested.emit("Delete failed: %s" % str(res.get("error", "")), true)
		return res
	toast_requested.emit("Deleted custom campaign '%s'." % cid, false)
	catalogue_reload_requested.emit()
	return res


func simulate_story_walkthrough() -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var payload := sync_story_from_ui()
	var res: Dictionary = await api.simulate_story(payload, [], "COALITION")
	var data: Dictionary = res.get("data", {}) if res.get("data") is Dictionary else {}
	if not res.get("ok", false):
		_walkthrough_lbl.text = "Walkthrough failed: %s" % str(res.get("error", ""))
		return res
	var fired: Array = data.get("fired_hails", []) if data.get("fired_hails") is Array else []
	_walkthrough_lbl.text = "WALKTHROUGH DRY-RUN OK · Fired hails: %d | Flags: %s | Rep: %s" % [
		fired.size(),
		JSON.stringify(data.get("flags", {})),
		JSON.stringify(data.get("reputation", {})),
	]
	toast_requested.emit("Story walkthrough dry-run complete (%d hails)." % fired.size(), false)
	return res


func attach_story() -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var payload := sync_story_from_ui()
	var tid := _story_target_scen_edit.text.strip_edges().to_lower()
	var res: Dictionary = await api.attach_story_to_scenario(payload, tid)
	if not res.get("ok", false):
		toast_requested.emit("Attach failed: %s" % str(res.get("error", "")), true)
		return res
	toast_requested.emit("Attached narrative to scenario '%s'." % tid, false)
	catalogue_reload_requested.emit()
	return res


func perform_undo() -> bool:
	var prev := history.undo()
	if prev.is_empty():
		return false
	apply_campaign_doc(prev, false)
	return true


func perform_redo() -> bool:
	var nxt := history.redo()
	if nxt.is_empty():
		return false
	apply_campaign_doc(nxt, false)
	return true
