extends HBoxContainer
## LS-04 (ADR-107): Native Godot CS-08 Proving Grounds, Replay Splines, Theme/HOTAS & .ssv3pack Manager Tab.
## Runs deterministic Monte Carlo duels, edits Catmull-Rom replay splines & launches native ReplayTheatre,
## authors WCAG themes & HOTAS profiles, and builds/exports/imports/quarantines .ssv3pack mod archives.

signal toast_requested(msg: String, is_error: bool)
signal catalogue_reload_requested
signal launch_replay_requested(trace_path: String)

const UI = preload("res://menu/creator/creator_ui_helpers.gd")
const ScaleRegistry = preload("res://scale_registry.gd")

var api: Node
var active_sub := "packs"  # "proving" | "splines" | "themes" | "packs"
var _sub_btns: Dictionary = {}
var _sub_panes: Dictionary = {}

# Proving Grounds
var _pg_alpha_opt: OptionButton
var _pg_alpha_ids: Array[String] = []
var _pg_bravo_opt: OptionButton
var _pg_bravo_ids: Array[String] = []
var _pg_seeds_edit: LineEdit
var _pg_ticks_edit: LineEdit
var _pg_summary_lbl: Label
var _last_median_replay_id := ""

# Replay Splines
var _sp_replay_opt: OptionButton
var _sp_replay_ids: Array[String] = []
var _sp_json_edit: TextEdit

# Theme & HOTAS
var _th_json_edit: TextEdit
var _ho_json_edit: TextEdit

# .ssv3pack Manager
var _pk_id_edit: LineEdit
var _pk_ver_edit: LineEdit
var _pk_title_edit: LineEdit
var _pk_author_edit: LineEdit
var _pk_export_path_edit: LineEdit
var _pk_import_path_edit: LineEdit
var _pk_checks_box: VBoxContainer
var _pk_item_checks: Array[Dictionary] = []  # {cat, id, cb}
var _pk_status_banner: Label
var _pk_list_lbl: Label
var _pk_toggle_id_edit: LineEdit


func _ready() -> void:
	size_flags_horizontal = Control.SIZE_EXPAND_FILL
	size_flags_vertical = Control.SIZE_EXPAND_FILL
	add_theme_constant_override("separation", 12)
	_build_ui()


func _build_ui() -> void:
	var left_pair := UI.mk_scroll_column(410.0, 1.2)
	var left_scroll: ScrollContainer = left_pair[0]
	var lv: VBoxContainer = left_pair[1]
	add_child(left_scroll)

	var left_panel := UI.mk_panel("accent_teal", 10, 0.88)
	lv.add_child(left_panel)
	var lp := VBoxContainer.new()
	lp.add_theme_constant_override("separation", 8)
	left_panel.add_child(lp)

	lp.add_child(UI.mk_section_hdr("CS-08 · PROVING GROUNDS, REPLAY SPLINES, THEMES & .SSV3PACK MANAGER"))

	var sub_row := HFlowContainer.new()
	sub_row.add_theme_constant_override("h_separation", 6)
	sub_row.add_theme_constant_override("v_separation", 6)
	lp.add_child(sub_row)
	for pair in [
		["packs", ".SSV3PACK MOD MANAGER"],
		["proving", "PROVING GROUNDS"],
		["splines", "REPLAY DIRECTOR SPLINES"],
		["themes", "THEME & HOTAS STUDIO"],
	]:
		var sk: String = pair[0]
		var sb := UI.mk_btn(str(pair[1]), func() -> void: switch_sub(sk))
		sub_row.add_child(sb)
		_sub_btns[sk] = sb

	# 1. .ssv3pack Manager
	var p_packs := VBoxContainer.new()
	p_packs.add_theme_constant_override("separation", 8)
	lp.add_child(p_packs)
	_sub_panes["packs"] = p_packs

	var pk_grid := GridContainer.new()
	pk_grid.columns = 2
	pk_grid.add_theme_constant_override("h_separation", 8)
	p_packs.add_child(pk_grid)
	_pk_id_edit = UI.mk_field_text(pk_grid, "Pack ID (snake_case)", "custom_parity_pack_01")
	_pk_ver_edit = UI.mk_field_text(pk_grid, "SemVer", "1.0.0")
	_pk_title_edit = UI.mk_field_text(pk_grid, "Pack Title", "Belt Freight & Campaign Pack")
	_pk_author_edit = UI.mk_field_text(pk_grid, "Author", "Flax")

	p_packs.add_child(UI.mk_section_hdr("INCLUDE OVERLAY CONTENT ITEMS", "8de4dd"))
	_pk_checks_box = VBoxContainer.new()
	_pk_checks_box.add_theme_constant_override("separation", 3)
	p_packs.add_child(_pk_checks_box)

	var exp_row := HBoxContainer.new()
	exp_row.add_theme_constant_override("separation", 6)
	p_packs.add_child(exp_row)
	_pk_export_path_edit = UI.mk_field_text(exp_row, "Export .ssv3pack Path (optional)", "", "/tmp/my_pack.ssv3pack")
	var bld_btn := UI.mk_btn("BUILD & EXPORT .SSV3PACK", func() -> void: build_and_export_pack(), "62f5a8")
	bld_btn.size_flags_vertical = Control.SIZE_SHRINK_END
	exp_row.add_child(bld_btn)
	var starter_btn := UI.mk_btn("INSTALL STARTER PACK", func() -> void: install_starter_pack(), "7ce8ff")
	starter_btn.size_flags_vertical = Control.SIZE_SHRINK_END
	exp_row.add_child(starter_btn)

	var imp_row := HBoxContainer.new()
	imp_row.add_theme_constant_override("separation", 6)
	p_packs.add_child(imp_row)
	_pk_import_path_edit = UI.mk_field_text(imp_row, "Import .ssv3pack File Path", "", "/tmp/my_pack.ssv3pack")
	var imp_btn := UI.mk_btn("IMPORT (QUARANTINE GATE)", func() -> void: import_pack_from_path(_pk_import_path_edit.text.strip_edges()), "ffb275")
	imp_btn.size_flags_vertical = Control.SIZE_SHRINK_END
	imp_row.add_child(imp_btn)

	var mg_row := HBoxContainer.new()
	mg_row.add_theme_constant_override("separation", 6)
	p_packs.add_child(mg_row)
	_pk_toggle_id_edit = UI.mk_field_text(mg_row, "Manage Pack ID", "custom_parity_pack_01")
	var en_btn := UI.mk_btn("ENABLE", func() -> void: toggle_pack(_pk_toggle_id_edit.text.strip_edges(), true), "62f5a8")
	en_btn.size_flags_vertical = Control.SIZE_SHRINK_END
	mg_row.add_child(en_btn)
	var dis_btn := UI.mk_btn("DISABLE", func() -> void: toggle_pack(_pk_toggle_id_edit.text.strip_edges(), false), "ffb275")
	dis_btn.size_flags_vertical = Control.SIZE_SHRINK_END
	mg_row.add_child(dis_btn)
	var un_btn := UI.mk_btn("UNINSTALL", func() -> void: uninstall_pack(_pk_toggle_id_edit.text.strip_edges()), "ff8070")
	un_btn.size_flags_vertical = Control.SIZE_SHRINK_END
	mg_row.add_child(un_btn)

	# 2. Proving Grounds
	var p_pg := VBoxContainer.new()
	p_pg.add_theme_constant_override("separation", 8)
	lp.add_child(p_pg)
	_sub_panes["proving"] = p_pg
	var pg_grid := GridContainer.new()
	pg_grid.columns = 2
	pg_grid.add_theme_constant_override("h_separation", 8)
	p_pg.add_child(pg_grid)
	_pg_alpha_opt = UI.mk_field_opt(pg_grid, "Alpha Hull")
	_pg_bravo_opt = UI.mk_field_opt(pg_grid, "Bravo Hull")
	_pg_seeds_edit = UI.mk_field_text(pg_grid, "Seeds (1–32)", "3")
	_pg_ticks_edit = UI.mk_field_text(pg_grid, "Max Ticks (300–7200)", "1200")
	var pg_btns := HFlowContainer.new()
	pg_btns.add_theme_constant_override("h_separation", 6)
	p_pg.add_child(pg_btns)
	pg_btns.add_child(UI.mk_btn("RUN PROVING DUEL", func() -> void: run_proving_duel(), "62f5a8"))
	pg_btns.add_child(UI.mk_btn("OPEN MEDIAN REPLAY IN 3D", func() -> void: _launch_median_replay(), "7ce8ff"))
	_pg_summary_lbl = Label.new()
	_pg_summary_lbl.text = "Ready for deterministic multi-seed duel."
	_pg_summary_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_pg_summary_lbl.add_theme_font_size_override("font_size", 11)
	p_pg.add_child(_pg_summary_lbl)

	# 3. Replay Director Splines
	var p_sp := VBoxContainer.new()
	p_sp.add_theme_constant_override("separation", 8)
	lp.add_child(p_sp)
	_sub_panes["splines"] = p_sp
	var sp_bar := HBoxContainer.new()
	sp_bar.add_theme_constant_override("separation", 6)
	p_sp.add_child(sp_bar)
	_sp_replay_opt = UI.mk_field_opt(sp_bar, "Saved Replay (.jsonl)")
	var sp_ld := UI.mk_btn("LOAD SPLINE", func() -> void: load_selected_spline(), "7ce8ff")
	sp_ld.size_flags_vertical = Control.SIZE_SHRINK_END
	sp_bar.add_child(sp_ld)
	var sp_sv := UI.mk_btn("SAVE SPLINE", func() -> void: save_selected_spline(), "62f5a8")
	sp_sv.size_flags_vertical = Control.SIZE_SHRINK_END
	sp_bar.add_child(sp_sv)
	var sp_go := UI.mk_btn("WATCH IN 3D", func() -> void: _launch_selected_replay(), "ffb275")
	sp_go.size_flags_vertical = Control.SIZE_SHRINK_END
	sp_bar.add_child(sp_go)
	_sp_json_edit = UI.mk_field_textarea(p_sp, "Catmull-Rom Camera Spline (.cam.json)", 200.0)

	# 4. Theme & HOTAS Studio
	var p_th := VBoxContainer.new()
	p_th.add_theme_constant_override("separation", 8)
	lp.add_child(p_th)
	_sub_panes["themes"] = p_th
	var th_btns := HFlowContainer.new()
	th_btns.add_theme_constant_override("h_separation", 6)
	p_th.add_child(th_btns)
	th_btns.add_child(UI.mk_btn("Load Amber tactical theme", func() -> void: load_theme_preset("mcrn_amber_glass"), "ffb275"))
	th_btns.add_child(UI.mk_btn("SAVE THEME (WCAG >= 4.5:1)", func() -> void: save_theme_json(), "62f5a8"))
	th_btns.add_child(UI.mk_btn("LOAD DUAL-VKB HOTAS", func() -> void: load_hotas_preset("dual_vkb_precision"), "7ce8ff"))
	th_btns.add_child(UI.mk_btn("SAVE HOTAS PROFILE", func() -> void: save_hotas_json(), "62f5a8"))
	_th_json_edit = UI.mk_field_textarea(p_th, "UI Theme Preset JSON (WCAG >= 4.5:1 checked by Python)", 130.0)
	_ho_json_edit = UI.mk_field_textarea(p_th, "HOTAS Profile Preset JSON", 120.0)

	# RIGHT COLUMN: Pack Registry Status & Sync Manifest
	var right_pair := UI.mk_scroll_column(330.0, 0.9)
	var right_scroll: ScrollContainer = right_pair[0]
	var rv: VBoxContainer = right_pair[1]
	add_child(right_scroll)

	var rpanel := UI.mk_panel("accent_amber", 10, 0.88)
	rv.add_child(rpanel)
	var rp := VBoxContainer.new()
	rp.add_theme_constant_override("separation", 8)
	rpanel.add_child(rp)

	rp.add_child(UI.mk_section_hdr("INSTALLED .SSV3PACK REGISTRY & QUARANTINE LOG", "ffb275"))
	_pk_status_banner = UI.mk_banner("READY · Select overlay items to package or import an .ssv3pack")
	rp.add_child(_pk_status_banner)
	rp.add_child(UI.mk_btn("REFRESH PACK STATUS", func() -> void: refresh_packs_list(), "7ce8ff"))
	_pk_list_lbl = Label.new()
	_pk_list_lbl.text = "(No packs loaded yet)"
	_pk_list_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_pk_list_lbl.add_theme_font_size_override("font_size", 11)
	_pk_list_lbl.add_theme_color_override("font_color", Color("d8e2f0"))
	rp.add_child(_pk_list_lbl)

	switch_sub("packs")


func switch_sub(tab: String) -> void:
	active_sub = tab
	for k in _sub_panes:
		(_sub_panes[k] as Control).visible = (k == tab)
	for k in _sub_btns:
		(_sub_btns[k] as Button).add_theme_color_override("font_color", Color("62f5a8") if k == tab else Color("c8d3e6"))


func on_catalogue_updated(cat: Dictionary) -> void:
	var h_map: Dictionary = cat.get("hulls", {}) if cat.get("hulls") is Dictionary else {}
	var h_entries: Array = []
	var hkeys := h_map.keys()
	hkeys.sort()
	for hk in hkeys:
		h_entries.append([str(hk), str(hk)])
	_pg_alpha_ids = UI.populate_opt(_pg_alpha_opt, h_entries, "corvette_escort")
	_pg_bravo_ids = UI.populate_opt(_pg_bravo_opt, h_entries, "morrigan_patrol")

	var reps: Array = cat.get("saved_replays", []) if cat.get("saved_replays") is Array else []
	var r_entries: Array = []
	for r_v in reps:
		if r_v is Dictionary:
			var rid := str((r_v as Dictionary).get("replay_id", ""))
			if not rid.is_empty():
				r_entries.append([rid, "%s (%s)" % [str((r_v as Dictionary).get("title", rid)), rid]])
	if r_entries.is_empty():
		r_entries.append(["", "(No saved replays yet)"])
	_sp_replay_ids = UI.populate_opt(_sp_replay_opt, r_entries)

	# Rebuild selectable custom overlay item checkboxes for .ssv3pack building
	for ch in _pk_checks_box.get_children():
		ch.queue_free()
	_pk_item_checks.clear()
	for cat_name in ["hulls", "engines", "weapons", "pdcs", "loadouts", "scenarios", "campaigns", "attributes", "catalogues", "kitbash", "themes", "hotas"]:
		var cmap: Dictionary = cat.get(cat_name, {}) if cat.get(cat_name) is Dictionary else {}
		var keys := cmap.keys()
		keys.sort()
		for k in keys:
			var d: Variant = cmap[k]
			if d is Dictionary and bool((d as Dictionary).get("is_stock", false)):
				continue
			if str(k) in ["stock_canonical", "sol", "ceres", "iron_in_the_dust"]:
				continue
			var cb := CheckBox.new()
			cb.text = "%s/%s" % [cat_name, str(k)]
			cb.button_pressed = true
			cb.focus_mode = Control.FOCUS_ALL
			_pk_checks_box.add_child(cb)
			_pk_item_checks.push_back({"cat": cat_name, "id": str(k), "cb": cb})
	if _pk_item_checks.is_empty():
		var empty_lbl := Label.new()
		empty_lbl.text = "(No custom overlay items yet — save a hull, mission/freight contract, or campaign first)"
		empty_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
		empty_lbl.add_theme_font_size_override("font_size", 11)
		_pk_checks_box.add_child(empty_lbl)


func refresh_packs_list() -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var res: Dictionary = await api.packs_list()
	var data: Dictionary = res.get("data", {}) if res.get("data") is Dictionary else {}
	if not res.get("ok", false):
		_pk_list_lbl.text = "Failed to load packs: %s" % str(res.get("error", ""))
		return res
	var packs: Array = data.get("packs", []) if data.get("packs") is Array else []
	var qlog: Array = data.get("quarantine", []) if data.get("quarantine") is Array else []
	var lines := PackedStringArray(["INSTALLED PACKS (%d) · QUARANTINED (%d):" % [packs.size(), qlog.size()]])
	for p_v in packs:
		if p_v is Dictionary:
			var p: Dictionary = p_v
			lines.push_back("  [%s] %s v%s · %d files" % ["ENABLED" if bool(p.get("enabled", true)) else "DISABLED", str(p.get("pack_id", "")), str(p.get("version", "")), int(p.get("file_count", 0))])
	for q_v in qlog:
		if q_v is Dictionary:
			lines.push_back("  [QUARANTINED] %s · %s" % [str((q_v as Dictionary).get("filename", "")), str((q_v as Dictionary).get("error", ""))])
	_pk_list_lbl.text = "\n".join(lines)
	return res


func build_and_export_pack(explicit_includes: Dictionary = {}, export_path_override: String = "") -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var includes: Dictionary = explicit_includes.duplicate(true)
	if includes.is_empty():
		for row in _pk_item_checks:
			var cb: CheckBox = row["cb"]
			if cb.button_pressed:
				var c: String = row["cat"]
				if not includes.has(c):
					includes[c] = []
				(includes[c] as Array).push_back(row["id"])
	var spec := {
		"pack_id": _pk_id_edit.text.strip_edges().to_lower(),
		"version": _pk_ver_edit.text.strip_edges(),
		"title": _pk_title_edit.text.strip_edges(),
		"author": _pk_author_edit.text.strip_edges(),
		"include": includes,
	}
	var res: Dictionary = await api.packs_build(spec)
	var data: Dictionary = res.get("data", {}) if res.get("data") is Dictionary else {}
	if not res.get("ok", false):
		UI.set_banner_state(_pk_status_banner, "PACK BUILD REJECTED · %s" % str(res.get("error", "")), true)
		return res
	var pid := str(data.get("pack_id", spec["pack_id"]))
	var out_path := export_path_override if not export_path_override.is_empty() else _pk_export_path_edit.text.strip_edges()
	var exported_bytes := 0
	if not out_path.is_empty():
		var dl: Dictionary = await api.packs_download(pid)
		if dl.get("ok", false):
			var b64 := str((dl["data"] as Dictionary).get("content_b64", ""))
			var raw := Marshalls.base64_to_raw(b64)
			var f := FileAccess.open(out_path, FileAccess.WRITE)
			if f != null:
				f.store_buffer(raw)
				f.close()
				exported_bytes = raw.size()
	UI.set_banner_state(_pk_status_banner, "PACK BUILT '%s' (%d B, sha256=%s)" % [pid, int(data.get("archive_bytes", exported_bytes)), str(data.get("archive_sha256", "")).left(14)], false)
	toast_requested.emit("Built .ssv3pack '%s'!" % pid, false)
	await refresh_packs_list()
	catalogue_reload_requested.emit()
	return res


func install_starter_pack() -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var res: Dictionary = await api.starter_pack_install(true)
	var data: Dictionary = res.get("data", {}) if res.get("data") is Dictionary else {}
	if not res.get("ok", false):
		UI.set_banner_state(_pk_status_banner, "STARTER PACK FAILED · %s" % str(data.get("error", res.get("error", ""))), true)
		return res
	var hulls_n: int = (data.get("installed_hulls", []) as Array).size()
	var scens_n: int = (data.get("installed_scenarios", []) as Array).size()
	UI.set_banner_state(_pk_status_banner, "INSTALLED OUTER FRONTIER PACK · %d hulls, %d missions" % [hulls_n, scens_n], false)
	toast_requested.emit("Installed Outer Frontier Starter Pack!", false)
	await refresh_packs_list()
	catalogue_reload_requested.emit()
	return res


func import_pack_from_path(file_path: String) -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	if file_path.is_empty() or not FileAccess.file_exists(file_path):
		UI.set_banner_state(_pk_status_banner, "IMPORT FAILED · File not found: %s" % file_path, true)
		return {"ok": false, "error": "file_not_found"}
	var raw := FileAccess.get_file_as_bytes(file_path)
	var res: Dictionary = await api.packs_install_bytes(file_path.get_file(), raw)
	var data: Dictionary = res.get("data", {}) if res.get("data") is Dictionary else {}
	if not res.get("ok", false):
		var q_tag := "QUARANTINED · " if bool(data.get("quarantined", false)) else "IMPORT REJECTED · "
		UI.set_banner_state(_pk_status_banner, q_tag + str(data.get("error", res.get("error", "install_failed"))), true)
		toast_requested.emit(q_tag + str(data.get("error", res.get("error", ""))), true)
		await refresh_packs_list()
		return res
	UI.set_banner_state(_pk_status_banner, "IMPORTED PACK '%s' (%d files verified)" % [str(data.get("pack_id", "")), int(data.get("installed_count", 0))], false)
	toast_requested.emit("Installed .ssv3pack '%s'!" % str(data.get("pack_id", "")), false)
	await refresh_packs_list()
	catalogue_reload_requested.emit()
	return res


func toggle_pack(pid: String, enabled: bool) -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var res: Dictionary = await api.packs_toggle(pid, enabled)
	await refresh_packs_list()
	catalogue_reload_requested.emit()
	return res


func uninstall_pack(pid: String) -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var res: Dictionary = await api.packs_delete(pid)
	await refresh_packs_list()
	catalogue_reload_requested.emit()
	return res


func run_proving_duel() -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var cfg := {
		"title": "Native Proving Duel",
		"alpha_hull": UI.opt_selected_id(_pg_alpha_opt, _pg_alpha_ids),
		"bravo_hull": UI.opt_selected_id(_pg_bravo_opt, _pg_bravo_ids),
		"seeds": clampi(int(_pg_seeds_edit.text), 1, 32),
		"max_ticks": clampi(int(_pg_ticks_edit.text), 300, 7200),
		"save_replay": true,
	}
	_pg_summary_lbl.text = "Running %d-seed deterministic Proving Grounds duel..." % int(cfg["seeds"])
	var res: Dictionary = await api.run_proving_grounds(cfg)
	var data: Dictionary = res.get("data", {}) if res.get("data") is Dictionary else {}
	if not res.get("ok", false):
		_pg_summary_lbl.text = "Proving duel failed: %s" % str(res.get("error", ""))
		return res
	var sum: Dictionary = data.get("summary", {}) if data.get("summary") is Dictionary else {}
	_last_median_replay_id = str(data.get("median_replay_id", ""))
	_pg_summary_lbl.text = "DUEL DONE (%.2fs) · Alpha Win %.1f%% · Median TTK %.1fs · Replay: %s" % [
		float(data.get("wall_elapsed_ms", 0.0)) / 1000.0,
		float(sum.get("alpha_win_rate_pct", 0.0)),
		float(sum.get("median_ttk_s", 0.0)),
		_last_median_replay_id,
	]
	catalogue_reload_requested.emit()
	return res


func _launch_median_replay() -> void:
	if _last_median_replay_id.is_empty():
		toast_requested.emit("Run a Proving Duel first.", true)
		return
	var p := ScaleRegistry.resolve_content_dir().path_join("replays/%s.jsonl" % _last_median_replay_id)
	launch_replay_requested.emit(p)


func _launch_selected_replay() -> void:
	var rid := UI.opt_selected_id(_sp_replay_opt, _sp_replay_ids)
	if rid.is_empty():
		return
	launch_replay_requested.emit(ScaleRegistry.resolve_content_dir().path_join("replays/%s.jsonl" % rid))


func load_selected_spline() -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var rid := UI.opt_selected_id(_sp_replay_opt, _sp_replay_ids)
	if rid.is_empty():
		return {"ok": false, "error": "no_replay_selected"}
	var res: Dictionary = await api.load_replay_spline(rid)
	if res.get("ok", false):
		_sp_json_edit.text = JSON.stringify((res["data"] as Dictionary).get("spline", {}), "  ")
	return res


func save_selected_spline() -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var rid := UI.opt_selected_id(_sp_replay_opt, _sp_replay_ids)
	var parsed: Variant = JSON.parse_string(_sp_json_edit.text)
	if rid.is_empty() or not (parsed is Dictionary):
		toast_requested.emit("Invalid spline JSON or replay ID.", true)
		return {"ok": false, "error": "invalid_spline"}
	var res: Dictionary = await api.save_replay_spline(rid, parsed)
	if res.get("ok", false):
		toast_requested.emit("Saved camera spline '%s.cam.json'." % rid, false)
	return res


func load_theme_preset(kind: String) -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var res: Dictionary = await api.load_theme_preset(kind)
	if res.get("ok", false):
		_th_json_edit.text = JSON.stringify((res["data"] as Dictionary).get("theme", {}), "  ")
	return res


func save_theme_json() -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var parsed: Variant = JSON.parse_string(_th_json_edit.text)
	if not (parsed is Dictionary):
		return {"ok": false, "error": "invalid_json"}
	var res: Dictionary = await api.save_theme(parsed)
	if res.get("ok", false):
		toast_requested.emit("Saved WCAG theme '%s'." % str((res["data"] as Dictionary).get("item_id", "")), false)
		catalogue_reload_requested.emit()
	else:
		toast_requested.emit("Theme rejected: %s" % str(res.get("error", "")), true)
	return res


func load_hotas_preset(kind: String) -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var res: Dictionary = await api.load_hotas_preset(kind)
	if res.get("ok", false):
		_ho_json_edit.text = JSON.stringify((res["data"] as Dictionary).get("hotas", {}), "  ")
	return res


func save_hotas_json() -> Dictionary:
	if api == null:
		return {"ok": false, "error": "api_not_connected"}
	var parsed: Variant = JSON.parse_string(_ho_json_edit.text)
	if not (parsed is Dictionary):
		return {"ok": false, "error": "invalid_json"}
	var res: Dictionary = await api.save_hotas(parsed)
	if res.get("ok", false):
		toast_requested.emit("Saved HOTAS profile '%s'." % str((res["data"] as Dictionary).get("item_id", "")), false)
		catalogue_reload_requested.emit()
	else:
		toast_requested.emit("HOTAS rejected: %s" % str(res.get("error", "")), true)
	return res
