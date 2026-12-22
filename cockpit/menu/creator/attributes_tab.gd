extends HBoxContainer
## LS-04 (ADR-107): Native Godot CS-05 Attribute, AI & Economy Data Studio Tab.
## Loads stock baseline & presets, displays live diff vs stock_canonical, validates, saves/deletes packs,
## and executes the live 30-day Sol Economy Dry-Run Simulator via `/api/v2/creator/economy/simulate`.

signal toast_requested(msg: String, is_error: bool)
signal catalogue_reload_requested
signal json_inspect_requested(title: String, doc: Dictionary, on_apply: Callable)

const UI = preload("res://menu/creator/creator_ui_helpers.gd")

var api: Node
var current_doc: Dictionary = {}
var last_validation: Dictionary = {}
var history := UI.DraftHistory.new()

var _pack_opt: OptionButton
var _pack_ids: Array[String] = []
var _id_edit: LineEdit
var _title_edit: LineEdit
var _desc_edit: LineEdit
var _days_edit: LineEdit
var _npc_edit: LineEdit
var _json_edit: TextEdit

var _cert_banner: Label
var _diff_lbl: Label
var _sim_lbl: Label


func _ready() -> void:
	size_flags_horizontal = Control.SIZE_EXPAND_FILL
	size_flags_vertical = Control.SIZE_EXPAND_FILL
	add_theme_constant_override("separation", 12)
	_build_ui()
	_load_fallback_doc()


func _build_ui() -> void:
	var left_pair := UI.mk_scroll_column(390.0, 1.15)
	var left_scroll: ScrollContainer = left_pair[0]
	var lv: VBoxContainer = left_pair[1]
	add_child(left_scroll)

	var left_panel := UI.mk_panel("accent_teal", 10, 0.88)
	lv.add_child(left_panel)
	var lp := VBoxContainer.new()
	lp.add_theme_constant_override("separation", 8)
	left_panel.add_child(lp)

	lp.add_child(UI.mk_section_hdr("CS-05 · ATTRIBUTE, AI & ECONOMY DATA STUDIO"))

	var bar := HFlowContainer.new()
	bar.add_theme_constant_override("h_separation", 6)
	bar.add_theme_constant_override("v_separation", 6)
	lp.add_child(bar)
	_pack_opt = UI.mk_field_opt(bar, "Attribute Pack")
	_pack_opt.custom_minimum_size = Vector2(210, 32)
	bar.add_child(UI.mk_btn("LOAD PACK", func() -> void: load_selected_pack(), "7ce8ff"))
	bar.add_child(UI.mk_btn("PRESET: HIGH BOOM", func() -> void: load_preset("high_traffic_boom"), "ffb275"))
	bar.add_child(UI.mk_btn("PRESET: SCARCITY", func() -> void: load_preset("frontier_scarcity")))
	bar.add_child(UI.mk_btn("PRESET: STEALTH", func() -> void: load_preset("stealth_cold_war")))

	var meta := HBoxContainer.new()
	meta.add_theme_constant_override("separation", 8)
	lp.add_child(meta)
	_id_edit = UI.mk_field_text(meta, "Pack ID (snake_case)", "custom_sol_balance_01")
	_title_edit = UI.mk_field_text(meta, "Pack Title", "Custom Sol Economy & Balance")
	_desc_edit = UI.mk_field_text(lp, "Description", "Tuned trade and combat parameters.")
	_json_edit = UI.mk_field_textarea(lp, "Attribute Pack JSON (difficulty_presets, factions, combat, economy, ai_doctrines)", 260.0)

	var right_pair := UI.mk_scroll_column(340.0, 0.95)
	var right_scroll: ScrollContainer = right_pair[0]
	var rv: VBoxContainer = right_pair[1]
	add_child(right_scroll)

	var rpanel := UI.mk_panel("accent_amber", 10, 0.88)
	rv.add_child(rpanel)
	var rp := VBoxContainer.new()
	rp.add_theme_constant_override("separation", 8)
	rpanel.add_child(rp)

	rp.add_child(UI.mk_section_hdr("VALIDATION DIFF & 30-DAY SOL ECONOMY SIMULATOR", "ffb275"))
	_cert_banner = UI.mk_banner("READY · Click VALIDATE or RUN 30-DAY ECONOMY SIM")
	rp.add_child(_cert_banner)

	var sim_cfg := HBoxContainer.new()
	sim_cfg.add_theme_constant_override("separation", 8)
	rp.add_child(sim_cfg)
	_days_edit = UI.mk_field_text(sim_cfg, "Sim Days (1–90)", "30")
	_npc_edit = UI.mk_field_text(sim_cfg, "NPC Haulers", "72")

	var btns := HFlowContainer.new()
	btns.add_theme_constant_override("h_separation", 6)
	btns.add_theme_constant_override("v_separation", 6)
	rp.add_child(btns)
	btns.add_child(UI.mk_btn("VALIDATE PACK", func() -> void: validate_current(), "62f5a8"))
	btns.add_child(UI.mk_btn("RUN 30-DAY ECONOMY SIM", func() -> void: run_economy_sim(), "ffb275"))
	btns.add_child(UI.mk_btn("SAVE PACK", func() -> void: save_current(), "7ce8ff"))
	btns.add_child(UI.mk_btn("DELETE PACK", func() -> void: delete_current(), "ff8070"))
	btns.add_child(UI.mk_btn("JSON INSPECT / IMPORT", func() -> void:
		sync_doc_from_ui()
		json_inspect_requested.emit("Attribute Pack JSON", current_doc, func(new_doc: Dictionary) -> void:
			apply_doc(new_doc, true)
		)
	))

	_sim_lbl = Label.new()
	_sim_lbl.text = "Economy simulator idle."
	_sim_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_sim_lbl.add_theme_font_size_override("font_size", 11)
	_sim_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	rp.add_child(_sim_lbl)

	rp.add_child(UI.mk_section_hdr("DIFF VS STOCK CANONICAL"))
	_diff_lbl = Label.new()
	_diff_lbl.text = "(Validate to inspect stock diffs)"
	_diff_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_diff_lbl.add_theme_font_size_override("font_size", 11)
	_diff_lbl.add_theme_color_override("font_color", Color("d8e2f0"))
	rp.add_child(_diff_lbl)


func _load_fallback_doc() -> void:
	current_doc = {
		"pack_id": "custom_sol_balance_01",
		"title": "Custom Sol Balance Pack",
		"description": "Custom physics & economy tuning.",
	}
	history.push(current_doc)
	_apply_doc_to_ui()


func on_catalogue_updated(cat: Dictionary) -> void:
	var a_map: Dictionary = cat.get("attributes", {}) if cat.get("attributes") is Dictionary else {}
	var entries: Array = []
	var keys := a_map.keys()
	keys.sort()
	for k in keys:
		var ks := str(k)
		var d: Dictionary = a_map[k] if a_map[k] is Dictionary else {}
		var tag := "[STOCK]" if bool(d.get("is_stock", ks == "stock_canonical")) else "[CUSTOM]"
		entries.append([ks, "%s %s (%s)" % [tag, str(d.get("title", ks)), ks]])
	if entries.is_empty():
		entries.append(["stock_canonical", "[STOCK] Canonical Balance"])
	_pack_ids = UI.populate_opt(_pack_opt, entries, str(current_doc.get("pack_id", "")))


func load_selected_pack() -> void:
	var pid := UI.opt_selected_id(_pack_opt, _pack_ids)
	if not pid.is_empty():
		load_pack_by_id(pid)


func load_pack_by_id(pid: String) -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var res: Dictionary = await api.load_attribute_pack(pid)
	var data: Dictionary = res.get("data", {}) if res.get("data") is Dictionary else {}
	if not res.get("ok", false) or not (data.get("attribute_pack") is Dictionary):
		toast_requested.emit("Load attribute pack failed: %s" % str(res.get("error", "")), true)
		return res
	var doc: Dictionary = UI.deep_copy(data["attribute_pack"])
	if str(doc.get("pack_id", "")) == "stock_canonical":
		doc["pack_id"] = "custom_sol_balance_01"
		doc["title"] = "Custom " + str(doc.get("title", "Sol Balance"))
	doc.erase("is_stock")
	apply_doc(doc, true)
	toast_requested.emit("Loaded attribute pack '%s'." % str(doc.get("pack_id", pid)), false)
	return res


func load_preset(kind: String) -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var res: Dictionary = await api.load_attribute_preset(kind)
	var data: Dictionary = res.get("data", {}) if res.get("data") is Dictionary else {}
	if not res.get("ok", false) or not (data.get("attribute_pack") is Dictionary):
		toast_requested.emit("Attribute preset failed: %s" % str(res.get("error", "")), true)
		return res
	apply_doc(data["attribute_pack"], true)
	toast_requested.emit("Loaded attribute preset '%s'." % kind, false)
	return res


func apply_doc(doc: Dictionary, record_history: bool = true) -> void:
	current_doc = UI.deep_copy(doc)
	if record_history:
		history.push(current_doc)
	_apply_doc_to_ui()


func _apply_doc_to_ui() -> void:
	_id_edit.text = str(current_doc.get("pack_id", ""))
	_title_edit.text = str(current_doc.get("title", ""))
	_desc_edit.text = str(current_doc.get("description", ""))
	_json_edit.text = JSON.stringify(current_doc, "  ")


func sync_doc_from_ui() -> Dictionary:
	var parsed: Variant = JSON.parse_string(_json_edit.text)
	if parsed is Dictionary:
		current_doc = parsed
	current_doc["pack_id"] = _id_edit.text.strip_edges().to_lower()
	current_doc["title"] = _title_edit.text.strip_edges()
	current_doc["description"] = _desc_edit.text.strip_edges()
	return current_doc


func validate_current() -> Dictionary:
	if api == null:
		return {"ok": false, "valid": false, "error": "api_not_connected"}
	var payload := sync_doc_from_ui()
	history.push(payload)
	var res: Dictionary = await api.validate_attribute_pack(payload, false)
	last_validation = res
	var data: Dictionary = res.get("data", {}) if res.get("data") is Dictionary else {}
	if not res.get("ok", false) or not bool(data.get("valid", false)):
		var err := str(data.get("error", res.get("error", "invalid_attribute_pack")))
		UI.set_banner_state(_cert_banner, "REJECTED · %s" % err, true)
		return res
	var diffs: Array = data.get("diffs", []) if data.get("diffs") is Array else []
	UI.set_banner_state(_cert_banner, "CERTIFIED · %d overrides vs stock_canonical" % diffs.size(), false)
	var lines := PackedStringArray()
	for i in range(mini(16, diffs.size())):
		var d: Dictionary = diffs[i]
		lines.push_back("%s: %s -> %s" % [str(d.get("path", "")), str(d.get("stock", "")), str(d.get("custom", ""))])
	_diff_lbl.text = "\n".join(lines) if not lines.is_empty() else "(Identical to stock_canonical)"
	return res


func run_economy_sim() -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var payload := sync_doc_from_ui()
	var days := clampi(int(_days_edit.text), 1, 90)
	var npcs := clampi(int(_npc_edit.text), 0, 200)
	_sim_lbl.text = "Running %d-day Sol Economy simulation..." % days
	var res: Dictionary = await api.simulate_economy(payload, days, npcs, 2026)
	var data: Dictionary = res.get("data", {}) if res.get("data") is Dictionary else {}
	if not res.get("ok", false):
		_sim_lbl.text = "Economy sim failed: %s" % str(res.get("error", ""))
		toast_requested.emit(_sim_lbl.text, true)
		return res
	var sum: Dictionary = data.get("summary", {}) if data.get("summary") is Dictionary else {}
	var cv: Dictionary = data.get("conservation", {}) if data.get("conservation") is Dictionary else {}
	_sim_lbl.text = "SOL ECONOMY DRY-RUN OK (%.2fs) · Phantom=%d · Contracts=%d · Recipes=%d · Ledger=%s" % [
		float(data.get("wall_elapsed_ms", 0.0)) / 1000.0,
		int(cv.get("phantom_replenishments", 0)),
		int(sum.get("contracts_completed", 0)),
		int(sum.get("recipes_completed", 0)),
		"OK" if bool(cv.get("ledger_ok", true)) else "ERR",
	]
	toast_requested.emit(_sim_lbl.text, false)
	return res


func save_current() -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var payload := sync_doc_from_ui()
	var res: Dictionary = await api.save_attribute_pack(payload)
	if not res.get("ok", false):
		UI.set_banner_state(_cert_banner, "SAVE REJECTED (%d) · %s" % [int(res.get("status", 0)), str(res.get("error", ""))], true)
		return res
	UI.set_banner_state(_cert_banner, "SAVED ATTRIBUTE PACK '%s'" % str((res["data"] as Dictionary).get("item_id", "")), false)
	catalogue_reload_requested.emit()
	return res


func delete_current() -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var res: Dictionary = await api.delete_attribute_pack(_id_edit.text.strip_edges().to_lower())
	if res.get("ok", false):
		catalogue_reload_requested.emit()
	return res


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
