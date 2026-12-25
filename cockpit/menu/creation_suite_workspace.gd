extends Control
## LS-04 (ADR-107): Native Godot Creation Suite Workspace (`CS-01..CS-08` Parity).
## Pure Godot Control + native 3D SubViewport/HardpointGizmoView & 2D spatial/DAG/Kepler canvases
## talking directly to the shared Python `/api/v2/creator/*` & `/api/v2/admin/director/*` APIs.
## Zero browser embed, zero forked rules, zero second content store.

signal back_requested
signal open_web_requested(suite_tab: String)
signal launch_sortie_requested(cfg: Dictionary)
signal launch_replay_requested(trace_path: String)

const ApiClientScript = preload("res://creator_api_client.gd")
const UI = preload("res://menu/creator/creator_ui_helpers.gd")
const ExpanseTheme = preload("res://theme/expanse_theme.gd")

const ShipyardTabScript = preload("res://menu/creator/shipyard_tab.gd")
const MissionTabScript = preload("res://menu/creator/mission_tab.gd")
const StoryCampaignTabScript = preload("res://menu/creator/story_campaign_tab.gd")
const LiveDirectorTabScript = preload("res://menu/creator/live_director_tab.gd")
const AttributesTabScript = preload("res://menu/creator/attributes_tab.gd")
const StarSystemTabScript = preload("res://menu/creator/star_system_tab.gd")
const KitbashTabScript = preload("res://menu/creator/kitbash_tab.gd")
const ProvingPacksTabScript = preload("res://menu/creator/proving_packs_tab.gd")

const SUITE_TABS := [
	["cs01", "01 · SHIPS & HULLS"],
	["cs02", "02 · MISSIONS & FREIGHT"],
	["cs03", "03 · STORY & CAMPAIGNS"],
	["cs04", "04 · GAME MASTER"],
	["cs05", "05 · GAME BALANCE"],
	["cs06", "06 · STAR SYSTEMS"],
	["cs07", "07 · 3D & EFFECTS"],
	["cs08", "08 · PLAYTEST & PACKS"],
]

var api: Node
var active_suite := "cs01"
var ui_font_scale := 1.0
var palette_mode := "DEFAULT"

var shipyard_tab: Control
var mission_tab: Control
var story_tab: Control
var director_tab: Control
var attributes_tab: Control
var star_system_tab: Control
var kitbash_tab: Control
var proving_packs_tab: Control

var _tab_btns: Dictionary = {}
var _tab_views: Dictionary = {}
var _url_edit: LineEdit
var _tok_edit: LineEdit
var _status_lbl: Label
var _toast_lbl: Label

# Shared JSON Inspect / Import Modal Overlay
var _json_overlay: PanelContainer
var _json_title_lbl: Label
var _json_edit: TextEdit
var _json_apply_cb: Callable = Callable()


func _ready() -> void:
	set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	focus_mode = Control.FOCUS_NONE
	theme = ExpanseTheme.build_theme(palette_mode, ui_font_scale)

	api = ApiClientScript.new()
	api.name = "CreatorApiClient"
	add_child(api)
	api.status_changed.connect(_on_api_status_changed)
	api.catalogue_updated.connect(_on_catalogue_updated)

	_build_ui()
	switch_suite("cs01")


func apply_theme_settings(pal: String, font_scale: float) -> void:
	palette_mode = pal
	ui_font_scale = clampf(font_scale, 0.9, 1.45)
	theme = ExpanseTheme.build_theme(palette_mode, ui_font_scale)


func _build_ui() -> void:
	var bg := ColorRect.new()
	bg.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	bg.color = Color(0.02, 0.04, 0.08, 0.96)
	bg.mouse_filter = Control.MOUSE_FILTER_STOP
	add_child(bg)

	var margin := MarginContainer.new()
	margin.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	for s in ["margin_left", "margin_right", "margin_top", "margin_bottom"]:
		margin.add_theme_constant_override(s, 14)
	add_child(margin)

	var root_v := VBoxContainer.new()
	root_v.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	root_v.size_flags_vertical = Control.SIZE_EXPAND_FILL
	root_v.add_theme_constant_override("separation", 8)
	margin.add_child(root_v)

	# 1. Header Bar
	var hdr_panel := UI.mk_panel("accent_teal", 8, 0.92)
	root_v.add_child(hdr_panel)
	var hdr_v := VBoxContainer.new()
	hdr_v.add_theme_constant_override("separation", 6)
	hdr_panel.add_child(hdr_v)

	var top_row := HFlowContainer.new()
	top_row.add_theme_constant_override("h_separation", 8)
	top_row.add_theme_constant_override("v_separation", 6)
	hdr_v.add_child(top_row)

	var ttl := Label.new()
	ttl.text = "CREATION STUDIO · SHIPS, MISSIONS & WORLDS"
	ttl.add_theme_font_override("font", ExpanseTheme.display_bold())
	ttl.add_theme_font_size_override("font_size", 15)
	ttl.add_theme_color_override("font_color", Color("7ce8ff"))
	top_row.add_child(ttl)

	_url_edit = LineEdit.new()
	_url_edit.text = "http://127.0.0.1:8780"
	_url_edit.custom_minimum_size = Vector2(210, 32)
	_url_edit.placeholder_text = "Creator / PU Server URL"
	_url_edit.focus_mode = Control.FOCUS_ALL
	top_row.add_child(_url_edit)

	_tok_edit = LineEdit.new()
	_tok_edit.text = ""
	_tok_edit.secret = true
	_tok_edit.custom_minimum_size = Vector2(180, 32)
	_tok_edit.placeholder_text = "Bearer Token (PU Auth)"
	_tok_edit.focus_mode = Control.FOCUS_ALL
	top_row.add_child(_tok_edit)

	top_row.add_child(UI.mk_btn("CONNECT / REFRESH", func() -> void: connect_and_refresh(true), "62f5a8"))
	top_row.add_child(UI.mk_btn("NEW CUSTOM SHIP", func() -> void: quick_start_ship_wizard(), "7ce8ff"))
	top_row.add_child(UI.mk_btn("NEW CUSTOM MISSION", func() -> void: quick_start_mission_wizard(), "ffd166"))
	top_row.add_child(UI.mk_btn("UNDO", func() -> void: perform_undo()))
	top_row.add_child(UI.mk_btn("REDO", func() -> void: perform_redo()))
	top_row.add_child(UI.mk_btn("OPEN WEB /CREATOR", func() -> void: open_web_requested.emit(active_suite), "ffb275"))
	top_row.add_child(UI.mk_btn("BACK TO MENU", func() -> void: back_requested.emit(), "ff8070"))

	_status_lbl = Label.new()
	_status_lbl.text = "Disconnected — click CONNECT / REFRESH to load your custom ships & missions"
	_status_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_status_lbl.add_theme_font_size_override("font_size", 11)
	_status_lbl.add_theme_color_override("font_color", Color("9ab6d1"))
	hdr_v.add_child(_status_lbl)

	# 2. Suite Tabs Strip (CS-01..CS-08)
	var tabs_row := HFlowContainer.new()
	tabs_row.add_theme_constant_override("h_separation", 6)
	tabs_row.add_theme_constant_override("v_separation", 6)
	root_v.add_child(tabs_row)
	for entry in SUITE_TABS:
		var sid: String = entry[0]
		var lbl: String = entry[1]
		var b := UI.mk_btn(lbl, func() -> void: switch_suite(sid))
		tabs_row.add_child(b)
		_tab_btns[sid] = b

	# 3. Active Workspace Body Container
	var body_stack := Control.new()
	body_stack.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	body_stack.size_flags_vertical = Control.SIZE_EXPAND_FILL
	root_v.add_child(body_stack)

	shipyard_tab = ShipyardTabScript.new()
	mission_tab = MissionTabScript.new()
	story_tab = StoryCampaignTabScript.new()
	director_tab = LiveDirectorTabScript.new()
	attributes_tab = AttributesTabScript.new()
	star_system_tab = StarSystemTabScript.new()
	kitbash_tab = KitbashTabScript.new()
	proving_packs_tab = ProvingPacksTabScript.new()

	var all_tabs := {
		"cs01": shipyard_tab,
		"cs02": mission_tab,
		"cs03": story_tab,
		"cs04": director_tab,
		"cs05": attributes_tab,
		"cs06": star_system_tab,
		"cs07": kitbash_tab,
		"cs08": proving_packs_tab,
	}
	for sid_k in all_tabs:
		var tab: Control = all_tabs[sid_k]
		tab.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
		tab.set("api", api)
		if tab.has_signal("toast_requested"):
			tab.connect("toast_requested", _show_toast)
		if tab.has_signal("catalogue_reload_requested"):
			tab.connect("catalogue_reload_requested", func() -> void: api.fetch_catalogue(false))
		if tab.has_signal("json_inspect_requested"):
			tab.connect("json_inspect_requested", _open_json_modal)
		if tab.has_signal("launch_sortie_requested"):
			tab.connect("launch_sortie_requested", func(cfg: Dictionary) -> void: launch_sortie_requested.emit(cfg))
		if tab.has_signal("launch_replay_requested"):
			tab.connect("launch_replay_requested", func(tp: String) -> void: launch_replay_requested.emit(tp))
		body_stack.add_child(tab)
		_tab_views[sid_k] = tab

	# 4. Footer Toast Strip
	var toast_panel := UI.mk_panel("border_muted", 6, 0.90)
	root_v.add_child(toast_panel)
	_toast_lbl = Label.new()
	_toast_lbl.text = "Ready · Single Python Creator API & Content Overlay Registry (`SSV3_CONTENT_DIR`); stock manifests remain read-only."
	_toast_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_toast_lbl.add_theme_font_size_override("font_size", 11)
	_toast_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	toast_panel.add_child(_toast_lbl)

	_build_json_modal()


func _build_json_modal() -> void:
	_json_overlay = UI.mk_panel("accent_teal", 14, 0.97)
	_json_overlay.visible = false
	_json_overlay.set_anchors_and_offsets_preset(Control.PRESET_CENTER)
	_json_overlay.custom_minimum_size = Vector2(720, 480)
	add_child(_json_overlay)

	var v := VBoxContainer.new()
	v.add_theme_constant_override("separation", 8)
	_json_overlay.add_child(v)

	_json_title_lbl = UI.mk_section_hdr("JSON INSPECT / IMPORT")
	v.add_child(_json_title_lbl)

	_json_edit = TextEdit.new()
	_json_edit.custom_minimum_size = Vector2(680, 360)
	_json_edit.size_flags_vertical = Control.SIZE_EXPAND_FILL
	_json_edit.focus_mode = Control.FOCUS_ALL
	v.add_child(_json_edit)

	var row := HBoxContainer.new()
	row.add_theme_constant_override("separation", 8)
	v.add_child(row)
	row.add_child(UI.mk_btn("APPLY JSON TO EDITOR", func() -> void:
		var parsed: Variant = JSON.parse_string(_json_edit.text)
		if not (parsed is Dictionary):
			_show_toast("Invalid JSON object — cannot apply.", true)
			return
		if _json_apply_cb.is_valid():
			_json_apply_cb.call(parsed)
		_json_overlay.visible = false
		_show_toast("Applied imported JSON to active tab.", false)
	, "62f5a8"))
	row.add_child(UI.mk_btn("COPY TO CLIPBOARD", func() -> void:
		DisplayServer.clipboard_set(_json_edit.text)
		_show_toast("Copied JSON to clipboard.", false)
	, "7ce8ff"))
	row.add_child(UI.mk_btn("CLOSE", func() -> void: _json_overlay.visible = false, "ff8070"))


func _open_json_modal(title: String, doc: Dictionary, on_apply: Callable) -> void:
	_json_title_lbl.text = title
	_json_edit.text = JSON.stringify(doc, "  ")
	_json_apply_cb = on_apply
	_json_overlay.visible = true


func configure_endpoint(url: String, bearer_token: String = "", local_admin_token: String = "", pu_mode: bool = false) -> void:
	if _url_edit != null and not url.strip_edges().is_empty():
		_url_edit.text = url.strip_edges().trim_suffix("/")
	if _tok_edit != null:
		_tok_edit.text = bearer_token.strip_edges()
	api.configure(_url_edit.text, _tok_edit.text, local_admin_token, pu_mode)


func connect_and_refresh(auto_boot_local: bool = false) -> Dictionary:
	var url := _url_edit.text.strip_edges().trim_suffix("/")
	var tok := _tok_edit.text.strip_edges()
	var is_pu: bool = bool(api.get("is_pu_server")) or not tok.is_empty() or url.ends_with(":8770")
	api.configure(url, tok, str(api.get("admin_token")) if tok.is_empty() else "", is_pu)
	return await api.fetch_catalogue(auto_boot_local)


func quick_start_ship_wizard() -> void:
	switch_suite("cs01")
	if shipyard_tab != null and shipyard_tab.has_method("load_selected_template"):
		shipyard_tab.call("load_selected_template", true)
		_show_toast("Quick-Start Ship Wizard loaded custom hull template — adjust stats & Save.", false)


func quick_start_mission_wizard() -> void:
	switch_suite("cs02")
	if mission_tab != null and mission_tab.has_method("load_preset"):
		mission_tab.call("load_preset", "freight_contract")
		_show_toast("Quick-Start Mission Wizard loaded Freight Contract preset — adjust & Save.", false)


func switch_suite(suite_id: String) -> void:
	var clean := suite_id.strip_edges().to_lower()
	if not _tab_views.has(clean):
		clean = "cs01"
	active_suite = clean
	for k in _tab_views:
		(_tab_views[k] as Control).visible = (k == active_suite)
	for k in _tab_btns:
		(_tab_btns[k] as Button).add_theme_color_override("font_color", Color("62f5a8") if k == active_suite else Color("c8d3e6"))


func _on_api_status_changed(online: bool, summary: String, _can_write: bool) -> void:
	if _status_lbl != null:
		_status_lbl.text = summary
		_status_lbl.add_theme_color_override("font_color", Color("62f5a8") if online else Color("ff8070"))


func _on_catalogue_updated(cat: Dictionary) -> void:
	for k in _tab_views:
		var tab: Control = _tab_views[k]
		if tab.has_method("on_catalogue_updated"):
			tab.call("on_catalogue_updated", cat)


func _show_toast(msg: String, is_error: bool = false) -> void:
	if _toast_lbl == null:
		return
	_toast_lbl.text = msg
	_toast_lbl.add_theme_color_override("font_color", Color("ff8070") if is_error else Color("8de4dd"))


func perform_undo() -> bool:
	var tab: Control = _tab_views.get(active_suite)
	if tab != null and tab.has_method("perform_undo"):
		var ok := bool(tab.call("perform_undo"))
		_show_toast("Undid last draft edit." if ok else "Nothing to undo in this tab.", not ok)
		return ok
	return false


func perform_redo() -> bool:
	var tab: Control = _tab_views.get(active_suite)
	if tab != null and tab.has_method("perform_redo"):
		var ok := bool(tab.call("perform_redo"))
		_show_toast("Redid draft edit." if ok else "Nothing to redo in this tab.", not ok)
		return ok
	return false
