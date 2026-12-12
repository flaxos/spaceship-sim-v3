extends Control
## Sprint 34 Accessibility, Audio, Graphics Tier & QoL Settings Suite (ADR-038).

signal settings_changed(cfg: Dictionary)
signal closed

const ExpanseTheme = preload("res://theme/expanse_theme.gd")
const SETTINGS_PATH := "user://ui_settings.json"
const GRAPHICS_TIERS := ["high", "ultra", "compat"]
const PALETTES := ["DEFAULT", "HIGH_CONTRAST", "TRITANOPIA"]
const SCALES := [0.9, 1.0, 1.2, 1.4]
const INSTRUCTOR_MODES := ["VOICE+TEXT", "TEXT ONLY", "MINIMAL BEEP"]
const AUDIO_BUSES := ["Master", "HullVibration", "CockpitAlerts", "SuitAndRadio", "MusicStems"]

var config: Dictionary = {
	"graphics_tier": "high",
	"palette_mode": "DEFAULT",
	"ui_font_scale": 1.0,
	"freelook_sensitivity": 0.0045,
	"onboarding_tips": true,
	"instructor_audio_mode": "VOICE+TEXT",
	"bus_volumes": {
		"Master": 1.0,
		"HullVibration": 1.0,
		"CockpitAlerts": 1.0,
		"SuitAndRadio": 1.0,
		"MusicStems": 0.85,
	},
}

var _gfx_btn: Button
var _pal_btns: Dictionary = {}
var _scale_btns: Dictionary = {}
var _sens_lbl: Label
var _tips_btn: Button
var _radio_btn: Button
var _bus_lbls: Dictionary = {}


func _ready() -> void:
	load_settings()
	set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	focus_mode = Control.FOCUS_NONE

	var bg := ColorRect.new()
	bg.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	bg.color = Color(0.018, 0.028, 0.052, 1.0)
	add_child(bg)

	var center := CenterContainer.new()
	center.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	add_child(center)

	var card := PanelContainer.new()
	card.custom_minimum_size = Vector2(680, 480)
	card.focus_mode = Control.FOCUS_NONE
	theme = ExpanseTheme.build_theme(str(config.get("palette_mode", "DEFAULT")), float(config.get("ui_font_scale", 1.0)))
	ExpanseTheme.apply_glass_panel(card, "border_focus", str(config.get("palette_mode", "DEFAULT")), 16, 2)
	center.add_child(card)

	var vbox := VBoxContainer.new()
	vbox.add_theme_constant_override("separation", 9)
	card.add_child(vbox)

	var hdr := HBoxContainer.new()
	vbox.add_child(hdr)
	var title := Label.new()
	title.text = "SYSTEM SETTINGS · GRAPHICS, AUDIO BUSES & ACCESSIBILITY"
	title.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	title.add_theme_font_size_override("font_size", 16)
	title.add_theme_color_override("font_color", Color("8de4dd"))
	hdr.add_child(title)
	hdr.add_child(_mk_btn("APPLY & CLOSE", func() -> void:
		save_settings()
		settings_changed.emit(config.duplicate(true))
		closed.emit()
	))

	# Graphics tier
	var gfx_r := HBoxContainer.new()
	vbox.add_child(gfx_r)
	var glbl := Label.new()
	glbl.text = "RENDERING TIER:"
	glbl.custom_minimum_size = Vector2(180, 0)
	gfx_r.add_child(glbl)
	_gfx_btn = _mk_btn("Vulkan Forward+ HIGH (120+ FPS)", func() -> void:
		var cur := _normalize_tier(str(config.get("graphics_tier", "high")))
		var idx := (GRAPHICS_TIERS.find(cur) + 1) % GRAPHICS_TIERS.size()
		config["graphics_tier"] = GRAPHICS_TIERS[idx]
		_refresh_ui()
		settings_changed.emit(config.duplicate(true))
	)
	gfx_r.add_child(_gfx_btn)

	# Colorblind palette
	var pal_r := HBoxContainer.new()
	pal_r.add_theme_constant_override("separation", 6)
	vbox.add_child(pal_r)
	var plbl := Label.new()
	plbl.text = "HUD COLOR PALETTE:"
	plbl.custom_minimum_size = Vector2(180, 0)
	pal_r.add_child(plbl)
	for pm in PALETTES:
		var pkey := str(pm)
		var pb := _mk_btn(pkey, func() -> void: set_palette(pkey))
		pal_r.add_child(pb)
		_pal_btns[pkey] = pb

	# UI Scale
	var sc_r := HBoxContainer.new()
	sc_r.add_theme_constant_override("separation", 6)
	vbox.add_child(sc_r)
	var slbl := Label.new()
	slbl.text = "HUD FONT SCALE:"
	slbl.custom_minimum_size = Vector2(180, 0)
	sc_r.add_child(slbl)
	for sv in SCALES:
		var s_val: float = sv
		var sb2 := _mk_btn("%.1fx" % s_val, func() -> void: set_ui_scale(s_val))
		sc_r.add_child(sb2)
		_scale_btns[s_val] = sb2

	# Mouse freelook & onboarding tips
	var fl_r := HBoxContainer.new()
	fl_r.add_theme_constant_override("separation", 8)
	vbox.add_child(fl_r)
	_sens_lbl = Label.new()
	_sens_lbl.custom_minimum_size = Vector2(240, 0)
	fl_r.add_child(_sens_lbl)
	for d in [-0.001, 0.001]:
		var dd: float = d
		fl_r.add_child(_mk_btn("%+.3f" % dd, func() -> void:
			config["freelook_sensitivity"] = clampf(float(config["freelook_sensitivity"]) + dd, 0.001, 0.015)
			_refresh_ui()
			settings_changed.emit(config.duplicate(true))
		))
	_tips_btn = _mk_btn("TIPS: ON", func() -> void:
		config["onboarding_tips"] = not bool(config.get("onboarding_tips", true))
		_refresh_ui()
		settings_changed.emit(config.duplicate(true))
	)
	fl_r.add_child(_tips_btn)
	_radio_btn = _mk_btn("RADIO: VOICE+TEXT", func() -> void:
		var cur_r := str(config.get("instructor_audio_mode", "VOICE+TEXT")).to_upper()
		var ridx := (INSTRUCTOR_MODES.find(cur_r) + 1) % INSTRUCTOR_MODES.size()
		config["instructor_audio_mode"] = INSTRUCTOR_MODES[ridx]
		_refresh_ui()
		settings_changed.emit(config.duplicate(true))
	)
	fl_r.add_child(_radio_btn)

	vbox.add_child(HSeparator.new())
	var a_hdr := Label.new()
	a_hdr.text = "5-BUS SPATIAL AUDIO MIXER (0% – 150%)"
	a_hdr.add_theme_color_override("font_color", Color("ffb275"))
	vbox.add_child(a_hdr)

	for bname in AUDIO_BUSES:
		var bn := str(bname)
		var ar := HBoxContainer.new()
		ar.add_theme_constant_override("separation", 8)
		vbox.add_child(ar)
		var al := Label.new()
		al.custom_minimum_size = Vector2(240, 0)
		ar.add_child(al)
		_bus_lbls[bn] = al
		for step_d in [-0.15, 0.15]:
			var sd: float = step_d
			ar.add_child(_mk_btn("%+.0f%%" % (sd * 100.0), func() -> void:
				var vols: Dictionary = config["bus_volumes"]
				vols[bn] = clampf(float(vols.get(bn, 1.0)) + sd, 0.0, 1.5)
				_refresh_ui()
				settings_changed.emit(config.duplicate(true))
			))

	_refresh_ui()


func _mk_btn(txt: String, cb: Callable) -> Button:
	var b := Button.new()
	b.text = txt
	b.focus_mode = Control.FOCUS_NONE
	b.add_theme_font_size_override("font_size", 11)
	b.pressed.connect(cb)
	return b


func set_palette(mode: String) -> void:
	var m := mode.to_upper()
	if m in PALETTES:
		config["palette_mode"] = m
		_refresh_ui()
		settings_changed.emit(config.duplicate(true))


func set_ui_scale(scale_val: float) -> void:
	config["ui_font_scale"] = clampf(scale_val, 0.85, 1.45)
	_refresh_ui()
	settings_changed.emit(config.duplicate(true))


func _normalize_tier(raw: String) -> String:
	var t := raw.to_lower()
	if t == "forward_plus":
		return "high"
	if t == "gl_compatibility":
		return "compat"
	return t if t in GRAPHICS_TIERS else "high"


func _refresh_ui() -> void:
	config["graphics_tier"] = _normalize_tier(str(config.get("graphics_tier", "high")))
	if _gfx_btn != null:
		match str(config["graphics_tier"]):
			"ultra":
				_gfx_btn.text = "Vulkan Forward+ ULTRA (SSAO+SSIL+SSR · 90+ FPS)"
			"compat":
				_gfx_btn.text = "GL Compatibility (Low Spec)"
			_:
				_gfx_btn.text = "Vulkan Forward+ HIGH (SSAO+HDRI · 120+ FPS)"
	for pm in _pal_btns:
		(_pal_btns[pm] as Button).add_theme_color_override("font_color", Color("62f5a8") if pm == config["palette_mode"] else Color("c8d3e6"))
	for sv in _scale_btns:
		var eq := absf(float(sv) - float(config["ui_font_scale"])) < 0.05
		(_scale_btns[sv] as Button).add_theme_color_override("font_color", Color("62f5a8") if eq else Color("c8d3e6"))
	if _sens_lbl != null:
		_sens_lbl.text = "FREELOOK SENS: %.4f" % float(config["freelook_sensitivity"])
	if _tips_btn != null:
		_tips_btn.text = "ONBOARDING TIPS: %s" % ("ON" if bool(config.get("onboarding_tips", true)) else "OFF")
	if _radio_btn != null:
		_radio_btn.text = "BRIEFING: %s" % str(config.get("instructor_audio_mode", "VOICE+TEXT")).to_upper()
	var vols: Dictionary = config["bus_volumes"]
	for bn in _bus_lbls:
		(_bus_lbls[bn] as Label).text = "%s: %.0f%%" % [bn, float(vols.get(bn, 1.0)) * 100.0]


func save_settings(path: String = SETTINGS_PATH) -> void:
	var f := FileAccess.open(path, FileAccess.WRITE)
	if f != null:
		f.store_string(JSON.stringify(config, "  "))


func load_settings(path: String = SETTINGS_PATH) -> void:
	if not FileAccess.file_exists(path):
		return
	var f := FileAccess.open(path, FileAccess.READ)
	if f == null:
		return
	var dec: Variant = JSON.parse_string(f.get_as_text())
	if dec is Dictionary:
		for k in (dec as Dictionary):
			config[k] = dec[k]
