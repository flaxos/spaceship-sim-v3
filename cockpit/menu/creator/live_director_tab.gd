extends HBoxContainer
## LS-04 (ADR-107): Native Godot CS-04 Boss-Mode Live Director Tab (Strict ADMIN RBAC).
## Talks directly to `/api/v2/admin/director/{state,spawn,hail,fault,npc-order,bookmark}`
## preserving server `403 admin_required` authorization gates and immutable `director_action` audit trails.

signal toast_requested(msg: String, is_error: bool)

const UI = preload("res://menu/creator/creator_ui_helpers.gd")

var api: Node
var last_state: Dictionary = {}
var last_status_code := 0
var last_error := ""

var _auth_banner: Label
var _roster_lbl: Label
var _audit_lbl: Label

# Spawn controls
var _spawn_kind_opt: OptionButton
var _spawn_kind_ids: Array[String] = []
var _spawn_id_edit: LineEdit
var _spawn_station_edit: LineEdit
var _spawn_hull_edit: LineEdit

# Hail / Priority Contract controls
var _hail_kind_opt: OptionButton
var _hail_kind_ids: Array[String] = []
var _hail_sender_edit: LineEdit
var _hail_text_edit: LineEdit
var _ctr_comm_edit: LineEdit
var _ctr_qty_edit: LineEdit
var _ctr_src_edit: LineEdit
var _ctr_dst_edit: LineEdit
var _ctr_reward_edit: LineEdit

# Fault controls
var _fault_kind_opt: OptionButton
var _fault_kind_ids: Array[String] = []
var _fault_target_edit: LineEdit

# Bookmark controls
var _bm_label_edit: LineEdit


func _ready() -> void:
	size_flags_horizontal = Control.SIZE_EXPAND_FILL
	size_flags_vertical = Control.SIZE_EXPAND_FILL
	add_theme_constant_override("separation", 12)
	_build_ui()


func _build_ui() -> void:
	var left_pair := UI.mk_scroll_column(390.0, 1.15)
	var left_scroll: ScrollContainer = left_pair[0]
	var lv: VBoxContainer = left_pair[1]
	add_child(left_scroll)

	var left_panel := UI.mk_panel("accent_amber", 10, 0.88)
	lv.add_child(left_panel)
	var lp := VBoxContainer.new()
	lp.add_theme_constant_override("separation", 8)
	left_panel.add_child(lp)

	lp.add_child(UI.mk_section_hdr("CS-04 · BOSS-MODE LIVE DIRECTOR (STRICT ADMIN RBAC)", "ffb275"))
	_auth_banner = UI.mk_banner("Click REFRESH GOD-VIEW STATE to authenticate with `/api/v2/admin/director/state`")
	lp.add_child(_auth_banner)

	var top_btns := HFlowContainer.new()
	top_btns.add_theme_constant_override("h_separation", 6)
	lp.add_child(top_btns)
	top_btns.add_child(UI.mk_btn("REFRESH GOD-VIEW STATE", func() -> void: refresh_state(), "62f5a8"))
	top_btns.add_child(UI.mk_btn("PAUSE CLOCK", func() -> void: send_npc_order({"action": "pause_toggle"}), "ffb275"))
	top_btns.add_child(UI.mk_btn("TIME 1x", func() -> void: send_npc_order({"action": "set_time_scale", "time_scale": 1.0})))
	top_btns.add_child(UI.mk_btn("TIME 4x", func() -> void: send_npc_order({"action": "set_time_scale", "time_scale": 4.0})))

	# 1. Spawn
	lp.add_child(UI.mk_section_hdr("1. SPAWN ENTITY (CONSERVATION-SAFE / FOW-DARK PIRATES)"))
	var sp_grid := GridContainer.new()
	sp_grid.columns = 2
	sp_grid.add_theme_constant_override("h_separation", 8)
	lp.add_child(sp_grid)
	_spawn_kind_opt = UI.mk_field_opt(sp_grid, "Spawn Kind")
	_spawn_kind_ids = UI.populate_opt(_spawn_kind_opt, [
		["pirate_ambush", "pirate_ambush (Dark Transponder)"],
		["patrol_escort", "patrol_escort"],
		["distress_vessel", "distress_vessel"],
		["salvage_wreck", "salvage_wreck"],
		["npc_freighter", "npc_freighter (Sol Treasury)"],
		["player_ship", "player_ship"],
	])
	_spawn_id_edit = UI.mk_field_text(sp_grid, "Entity ID (optional)", "gm_corsair_01")
	_spawn_station_edit = UI.mk_field_text(sp_grid, "Anchor Station / Body", "ceres_low_depot")
	_spawn_hull_edit = UI.mk_field_text(sp_grid, "Hull Class", "corvette_escort")
	lp.add_child(UI.mk_btn("SPAWN ENTITY", func() -> void: spawn_entity(), "ffb275"))

	# 2. Hail / Priority Freight Contract
	lp.add_child(UI.mk_section_hdr("2. RADIO HAIL OR PRIORITY FREIGHT CONTRACT"))
	var hl_grid := GridContainer.new()
	hl_grid.columns = 2
	hl_grid.add_theme_constant_override("h_separation", 8)
	lp.add_child(hl_grid)
	_hail_kind_opt = UI.mk_field_opt(hl_grid, "Dispatch Type")
	_hail_kind_ids = UI.populate_opt(_hail_kind_opt, [
		["hail", "Radio Hail Broadcast"],
		["contract", "Priority Freight Contract (Escrowed)"],
	])
	_hail_sender_edit = UI.mk_field_text(hl_grid, "Sender / Title", "SOL TRAFFIC CONTROL")
	_hail_text_edit = UI.mk_field_text(hl_grid, "Hail Message", "Priority freight advisory on Ceres orbital lane.")
	_ctr_comm_edit = UI.mk_field_text(hl_grid, "Commodity ID (contract)", "water_ice_kg")
	_ctr_qty_edit = UI.mk_field_text(hl_grid, "Qty (kg/units)", "250")
	_ctr_src_edit = UI.mk_field_text(hl_grid, "Source Station", "ceres_low_depot")
	_ctr_dst_edit = UI.mk_field_text(hl_grid, "Dest Station", "ceres_high_depot")
	_ctr_reward_edit = UI.mk_field_text(hl_grid, "Reward (Cr)", "1200")
	lp.add_child(UI.mk_btn("DISPATCH HAIL / CONTRACT", func() -> void: dispatch_hail_or_contract(), "7ce8ff"))

	# 3. Fault injection & Bookmarks
	lp.add_child(UI.mk_section_hdr("3. FAULT INJECTION & SNAPSHOT BOOKMARKS"))
	var fl_grid := GridContainer.new()
	fl_grid.columns = 2
	fl_grid.add_theme_constant_override("h_separation", 8)
	lp.add_child(fl_grid)
	_fault_kind_opt = UI.mk_field_opt(fl_grid, "Fault Kind")
	_fault_kind_ids = UI.populate_opt(_fault_kind_opt, [
		["thermal_spike", "thermal_spike"],
		["reactor_degrade", "reactor_degrade"],
		["hull_breach", "hull_breach"],
		["coolant_leak", "coolant_leak"],
		["hud_emp_blackout", "hud_emp_blackout"],
		["fuel_leak", "fuel_leak"],
		["clear_all_faults", "clear_all_faults"],
		["station_shortage", "station_shortage"],
		["station_resupply", "station_resupply"],
	])
	_fault_target_edit = UI.mk_field_text(fl_grid, "Target Ship / Station ID", "hesper_01")
	var fl_btns := HFlowContainer.new()
	fl_btns.add_theme_constant_override("h_separation", 6)
	lp.add_child(fl_btns)
	fl_btns.add_child(UI.mk_btn("INJECT FAULT", func() -> void: inject_fault(), "ff8070"))
	_bm_label_edit = UI.mk_field_text(lp, "Bookmark Label", "pre_ambush_01")
	var bm_btns := HFlowContainer.new()
	bm_btns.add_theme_constant_override("h_separation", 6)
	lp.add_child(bm_btns)
	bm_btns.add_child(UI.mk_btn("SAVE BOOKMARK", func() -> void: manage_bookmark("save"), "62f5a8"))
	bm_btns.add_child(UI.mk_btn("RESTORE BOOKMARK", func() -> void: manage_bookmark("restore"), "ffb275"))

	# RIGHT COLUMN: God-View Roster & Audit Trail
	var right_pair := UI.mk_scroll_column(340.0, 0.95)
	var right_scroll: ScrollContainer = right_pair[0]
	var rv: VBoxContainer = right_pair[1]
	add_child(right_scroll)

	var gv_panel := UI.mk_panel("accent_teal", 10, 0.88)
	rv.add_child(gv_panel)
	var gp := VBoxContainer.new()
	gp.add_theme_constant_override("separation", 8)
	gv_panel.add_child(gp)

	gp.add_child(UI.mk_section_hdr("LIVE GOD-VIEW ROSTER (ADMIN ONLY)"))
	_roster_lbl = Label.new()
	_roster_lbl.text = "No director state loaded yet."
	_roster_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_roster_lbl.add_theme_font_size_override("font_size", 11)
	gp.add_child(_roster_lbl)

	gp.add_child(UI.mk_section_hdr("AUDITED `director_action` EVENT LOG", "ffb275"))
	_audit_lbl = Label.new()
	_audit_lbl.text = "(Empty)"
	_audit_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_audit_lbl.add_theme_font_size_override("font_size", 11)
	_audit_lbl.add_theme_color_override("font_color", Color("d8e2f0"))
	gp.add_child(_audit_lbl)


func refresh_state(use_explicit_token_only: bool = false) -> Dictionary:
	if api == null:
		return {"ok": false, "status": 0, "error": "api_not_connected"}
	var res: Dictionary = await api.director_state(use_explicit_token_only)
	last_status_code = int(res.get("status", 0))
	last_error = str(res.get("error", ""))
	if not res.get("ok", false):
		UI.set_banner_state(_auth_banner, "AUTHORIZATION REJECTED (%d) · %s" % [last_status_code, last_error], true)
		toast_requested.emit("Live Director rejected (%d): %s" % [last_status_code, last_error], true)
		return res
	last_state = res.get("data", {})
	UI.set_banner_state(_auth_banner, "LIVE DIRECTOR ONLINE · mode=%s · sim_t=%.1fs" % [str(last_state.get("mode", "live")), float(last_state.get("sim_time_s", 0.0))], false)
	var ships: Array = last_state.get("ships", []) if last_state.get("ships") is Array else []
	var contacts: Array = last_state.get("contacts", []) if last_state.get("contacts") is Array else []
	var stations: Array = last_state.get("stations", []) if last_state.get("stations") is Array else []
	var contracts: Array = last_state.get("active_contracts", []) if last_state.get("active_contracts") is Array else []
	var lines := PackedStringArray([
		"Ships: %d | Contacts: %d | Stations: %d | Active Contracts: %d" % [ships.size(), contacts.size(), stations.size(), contracts.size()],
	])
	for i in range(mini(8, ships.size())):
		var s: Dictionary = ships[i]
		lines.push_back("  SHIP %s (%s) · %s" % [str(s.get("ship_id", s.get("id", "?"))), str(s.get("hull_id", "")), str(s.get("status", s.get("fidelity", "")))])
	_roster_lbl.text = "\n".join(lines)

	var audit: Array = last_state.get("audit_log", []) if last_state.get("audit_log") is Array else []
	var alines := PackedStringArray()
	for i in range(maxi(0, audit.size() - 10), audit.size()):
		var a: Dictionary = audit[i]
		alines.push_back("[%s] %s · %s" % [str(a.get("principal_id", "admin")), str(a.get("action", "")), str(a.get("summary", ""))])
	_audit_lbl.text = "\n".join(alines) if not alines.is_empty() else "(No director actions recorded yet)"
	return res


func spawn_entity(use_explicit_token_only: bool = false) -> Dictionary:
	if api == null:
		return {"ok": false, "status": 0, "error": "api_not_connected"}
	var body := {
		"kind": UI.opt_selected_id(_spawn_kind_opt, _spawn_kind_ids),
		"entity_id": _spawn_id_edit.text.strip_edges().to_lower(),
		"station_id": _spawn_station_edit.text.strip_edges(),
		"hull_id": _spawn_hull_edit.text.strip_edges().to_lower(),
	}
	var res: Dictionary = await api.director_post("spawn", body, use_explicit_token_only)
	last_status_code = int(res.get("status", 0))
	last_error = str(res.get("error", ""))
	if not res.get("ok", false):
		UI.set_banner_state(_auth_banner, "SPAWN REJECTED (%d) · %s" % [last_status_code, last_error], true)
		toast_requested.emit("Spawn rejected (%d): %s" % [last_status_code, last_error], true)
		return res
	toast_requested.emit("Spawned '%s' via Live Director." % body["kind"], false)
	await refresh_state(use_explicit_token_only)
	return res


func dispatch_hail_or_contract(use_explicit_token_only: bool = false) -> Dictionary:
	if api == null:
		return {"ok": false, "status": 0, "error": "api_not_connected"}
	var kind := UI.opt_selected_id(_hail_kind_opt, _hail_kind_ids)
	var body: Dictionary = {"action_kind": kind}
	if kind == "contract":
		body["title"] = _hail_sender_edit.text.strip_edges()
		body["commodity_id"] = _ctr_comm_edit.text.strip_edges().to_lower()
		body["quantity_units"] = float(_ctr_qty_edit.text)
		body["source_station_id"] = _ctr_src_edit.text.strip_edges()
		body["dest_station_id"] = _ctr_dst_edit.text.strip_edges()
		body["reward_cr"] = float(_ctr_reward_edit.text)
	else:
		body["sender"] = _hail_sender_edit.text.strip_edges()
		body["text"] = _hail_text_edit.text.strip_edges()
	var res: Dictionary = await api.director_post("hail", body, use_explicit_token_only)
	last_status_code = int(res.get("status", 0))
	last_error = str(res.get("error", ""))
	if not res.get("ok", false):
		UI.set_banner_state(_auth_banner, "DISPATCH REJECTED (%d) · %s" % [last_status_code, last_error], true)
		toast_requested.emit("Dispatch rejected (%d): %s" % [last_status_code, last_error], true)
		return res
	toast_requested.emit("Dispatched %s via Live Director." % kind, false)
	await refresh_state(use_explicit_token_only)
	return res


func inject_fault(use_explicit_token_only: bool = false) -> Dictionary:
	if api == null:
		return {"ok": false, "status": 0, "error": "api_not_connected"}
	var body := {
		"fault_kind": UI.opt_selected_id(_fault_kind_opt, _fault_kind_ids),
		"target_id": _fault_target_edit.text.strip_edges(),
	}
	var res: Dictionary = await api.director_post("fault", body, use_explicit_token_only)
	last_status_code = int(res.get("status", 0))
	last_error = str(res.get("error", ""))
	if not res.get("ok", false):
		UI.set_banner_state(_auth_banner, "FAULT REJECTED (%d) · %s" % [last_status_code, last_error], true)
		toast_requested.emit("Fault rejected (%d): %s" % [last_status_code, last_error], true)
		return res
	toast_requested.emit("Injected fault '%s' on '%s'." % [body["fault_kind"], body["target_id"]], false)
	await refresh_state(use_explicit_token_only)
	return res


func send_npc_order(body: Dictionary, use_explicit_token_only: bool = false) -> Dictionary:
	if api == null:
		return {"ok": false, "status": 0, "error": "api_not_connected"}
	var res: Dictionary = await api.director_post("npc-order", body, use_explicit_token_only)
	last_status_code = int(res.get("status", 0))
	last_error = str(res.get("error", ""))
	if not res.get("ok", false):
		UI.set_banner_state(_auth_banner, "ORDER REJECTED (%d) · %s" % [last_status_code, last_error], true)
		return res
	toast_requested.emit("Executed Live Director order '%s'." % str(body.get("action", "")), false)
	await refresh_state(use_explicit_token_only)
	return res


func manage_bookmark(action: String, use_explicit_token_only: bool = false) -> Dictionary:
	if api == null:
		return {"ok": false, "status": 0, "error": "api_not_connected"}
	var res: Dictionary = await api.director_post("bookmark", {"action": action, "label": _bm_label_edit.text.strip_edges()}, use_explicit_token_only)
	last_status_code = int(res.get("status", 0))
	last_error = str(res.get("error", ""))
	if not res.get("ok", false):
		UI.set_banner_state(_auth_banner, "BOOKMARK REJECTED (%d) · %s" % [last_status_code, last_error], true)
		return res
	toast_requested.emit("Bookmark '%s' -> %s OK." % [_bm_label_edit.text.strip_edges(), action], false)
	await refresh_state(use_explicit_token_only)
	return res
