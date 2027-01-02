extends Control
## Sprint 34 & Sprint 76 Display, Accessibility, Audio, Graphics Tier & QoL Settings Suite.

signal settings_changed(cfg: Dictionary)
signal closed

const ExpanseTheme = preload("res://theme/expanse_theme.gd")
const SETTINGS_PATH := "user://ui_settings.json"
const DISPLAY_MODES := ["WINDOWED", "BORDERLESS", "FULLSCREEN"]
const RESOLUTIONS := ["1280x760", "1600x900", "1920x1080", "2560x1440"]
const GRAPHICS_TIERS := ["high", "ultra", "compat"]
const PALETTES := ["DEFAULT", "HIGH_CONTRAST", "TRITANOPIA"]
const SCALES := [0.9, 1.0, 1.15, 1.3, 1.45]
const INSTRUCTOR_MODES := ["VOICE+TEXT", "TEXT ONLY", "MINIMAL BEEP"]
const AUDIO_BUSES := ["Master", "HullVibration", "CockpitAlerts", "SuitAndRadio", "MusicStems"]

var config: Dictionary = {
	"display_mode": "WINDOWED",
	"window_resolution": "1920x1080",
	"graphics_tier": "high",
	"palette_mode": "DEFAULT",
	"ui_font_scale": 1.0,
	"freelook_sensitivity": 0.0045,
	"onboarding_tips": true,
	"instructor_audio_mode": "VOICE+TEXT",
	"intro_autoplay": true,
	"intro_muted": false,
	"reduced_motion": false,
	"reduced_flash": false,
	"bus_volumes": {
		"Master": 1.0,
		"HullVibration": 1.0,
		"CockpitAlerts": 1.0,
		"SuitAndRadio": 1.0,
		"MusicStems": 0.85,
	},
}

var _card: PanelContainer
var _disp_mode_btns: Dictionary = {}
var _res_btns: Dictionary = {}
var _disp_status_lbl: Label
var _gfx_btn: Button
var _pal_btns: Dictionary = {}
var _scale_btns: Dictionary = {}
var _sens_lbl: Label
var _tips_btn: Button
var _radio_btn: Button
var _intro_auto_btn: Button
var _intro_mute_btn: Button
var _reduced_motion_btn: Button
var _reduced_flash_btn: Button
var _bus_lbls: Dictionary = {}


func _ready() -> void:
	var has_saved := FileAccess.file_exists(SETTINGS_PATH)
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
	_card = card
	card.custom_minimum_size = Vector2(720, 560)
	card.focus_mode = Control.FOCUS_NONE
	theme = ExpanseTheme.build_theme(str(config.get("palette_mode", "DEFAULT")), float(config.get("ui_font_scale", 1.0)))
	ExpanseTheme.apply_glass_panel(card, "border_focus", str(config.get("palette_mode", "DEFAULT")), 14, 2)
	center.add_child(card)

	var vbox := VBoxContainer.new()
	vbox.add_theme_constant_override("separation", 7)
	card.add_child(vbox)

	var hdr := HBoxContainer.new()
	vbox.add_child(hdr)
	var title := Label.new()
	title.text = "SYSTEM SETTINGS · DISPLAY, GRAPHICS, AUDIO & ACCESSIBILITY"
	title.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	title.add_theme_font_size_override("font_size", 15)
	title.add_theme_color_override("font_color", Color("8de4dd"))
	hdr.add_child(title)
	hdr.add_child(_mk_btn("APPLY & CLOSE", func() -> void:
		apply_display_settings(true)
		save_settings()
		settings_changed.emit(config.duplicate(true))
		closed.emit()
	))

	var scroll := ScrollContainer.new()
	scroll.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	scroll.size_flags_vertical = Control.SIZE_EXPAND_FILL
	scroll.custom_minimum_size = Vector2(0, 480)
	scroll.focus_mode = Control.FOCUS_NONE
	vbox.add_child(scroll)

	var body_v := VBoxContainer.new()
	body_v.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	body_v.add_theme_constant_override("separation", 7)
	scroll.add_child(body_v)

	# Display mode
	var dm_r := HBoxContainer.new()
	dm_r.add_theme_constant_override("separation", 6)
	body_v.add_child(dm_r)
	var dmlbl := Label.new()
	dmlbl.text = "DISPLAY MODE:"
	dmlbl.custom_minimum_size = Vector2(180, 0)
	dm_r.add_child(dmlbl)
	for dm in DISPLAY_MODES:
		var dkey := str(dm)
		var dmb := _mk_btn(dkey, func() -> void: set_display_mode(dkey, true))
		dm_r.add_child(dmb)
		_disp_mode_btns[dkey] = dmb

	# Window resolution
	var res_r := HBoxContainer.new()
	res_r.add_theme_constant_override("separation", 6)
	body_v.add_child(res_r)
	var rlbl := Label.new()
	rlbl.text = "WINDOW RESOLUTION:"
	rlbl.custom_minimum_size = Vector2(180, 0)
	res_r.add_child(rlbl)
	for rv in RESOLUTIONS:
		var rkey := str(rv)
		var rb := _mk_btn(rkey, func() -> void: set_resolution(rkey, true))
		res_r.add_child(rb)
		_res_btns[rkey] = rb

	_disp_status_lbl = Label.new()
	_disp_status_lbl.add_theme_font_size_override("font_size", 10)
	_disp_status_lbl.add_theme_color_override("font_color", Color("a8b6cf"))
	body_v.add_child(_disp_status_lbl)

	# Graphics tier
	var gfx_r := HBoxContainer.new()
	body_v.add_child(gfx_r)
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
	body_v.add_child(pal_r)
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
	body_v.add_child(sc_r)
	var slbl := Label.new()
	slbl.text = "HUD FONT SCALE:"
	slbl.custom_minimum_size = Vector2(180, 0)
	sc_r.add_child(slbl)
	for sv in SCALES:
		var s_val: float = sv
		var s_lbl := ("%.1fx" % s_val) if absf(s_val * 10.0 - roundf(s_val * 10.0)) < 0.01 else ("%.2fx" % s_val)
		var sb2 := _mk_btn(s_lbl, func() -> void: set_ui_scale(s_val))
		sc_r.add_child(sb2)
		_scale_btns[s_val] = sb2

	# Mouse freelook & onboarding tips
	var fl_r := HBoxContainer.new()
	fl_r.add_theme_constant_override("separation", 8)
	body_v.add_child(fl_r)
	_sens_lbl = Label.new()
	_sens_lbl.custom_minimum_size = Vector2(210, 0)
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

	# A7 Opening Sequence & Motion/Flash Accessibility
	var a7_r := HFlowContainer.new()
	a7_r.add_theme_constant_override("h_separation", 6)
	a7_r.add_theme_constant_override("v_separation", 4)
	body_v.add_child(a7_r)
	_intro_auto_btn = _mk_btn("TITLE INTRO: ON", func() -> void:
		config["intro_autoplay"] = not bool(config.get("intro_autoplay", true))
		_refresh_ui()
		settings_changed.emit(config.duplicate(true))
	)
	_intro_auto_btn.name = "SettingsIntroAutoplayBtn"
	a7_r.add_child(_intro_auto_btn)
	_intro_mute_btn = _mk_btn("INTRO AUDIO: ON", func() -> void:
		config["intro_muted"] = not bool(config.get("intro_muted", false))
		_refresh_ui()
		settings_changed.emit(config.duplicate(true))
	)
	_intro_mute_btn.name = "SettingsIntroMuteBtn"
	a7_r.add_child(_intro_mute_btn)
	_reduced_motion_btn = _mk_btn("REDUCED MOTION: OFF", func() -> void:
		config["reduced_motion"] = not bool(config.get("reduced_motion", false))
		_refresh_ui()
		settings_changed.emit(config.duplicate(true))
	)
	_reduced_motion_btn.name = "SettingsReducedMotionBtn"
	a7_r.add_child(_reduced_motion_btn)
	_reduced_flash_btn = _mk_btn("REDUCED FLASH: OFF", func() -> void:
		config["reduced_flash"] = not bool(config.get("reduced_flash", false))
		_refresh_ui()
		settings_changed.emit(config.duplicate(true))
	)
	_reduced_flash_btn.name = "SettingsReducedFlashBtn"
	a7_r.add_child(_reduced_flash_btn)

	body_v.add_child(HSeparator.new())
	var a_hdr := Label.new()
	a_hdr.text = "5-BUS SPATIAL AUDIO MIXER (0% – 150%)"
	a_hdr.add_theme_color_override("font_color", Color("ffb275"))
	body_v.add_child(a_hdr)

	for bname in AUDIO_BUSES:
		var bn := str(bname)
		var ar := HBoxContainer.new()
		ar.add_theme_constant_override("separation", 8)
		body_v.add_child(ar)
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
	if DisplayServer.get_name() != "headless" and not has_cli_display_override():
		if has_saved or _launched_in_menu_mode():
			call_deferred("apply_display_settings", false)


static func parse_resolution(raw: String) -> Vector2i:
	var parts := raw.to_lower().strip_edges().split("x")
	if parts.size() == 2:
		var w := int(parts[0])
		var h := int(parts[1])
		if w >= 800 and h >= 600:
			return Vector2i(clampi(w, 800, 7680), clampi(h, 600, 4320))
	return Vector2i(1920, 1080)


static func _raw_process_args() -> PackedStringArray:
	var out := PackedStringArray()
	for a in OS.get_cmdline_args():
		out.append(str(a))
	for a in OS.get_cmdline_user_args():
		out.append(str(a))
	if FileAccess.file_exists("/proc/self/cmdline"):
		var f := FileAccess.open("/proc/self/cmdline", FileAccess.READ)
		if f != null:
			var buf := f.get_buffer(4096)
			var cur := PackedByteArray()
			for b in buf:
				if b == 0:
					if cur.size() > 0:
						out.append(cur.get_string_from_utf8())
						cur.clear()
				else:
					cur.append(b)
			if cur.size() > 0:
				out.append(cur.get_string_from_utf8())
	return out


static func has_cli_display_override() -> bool:
	for arg in _raw_process_args():
		var a := str(arg).to_lower()
		if a in ["--resolution", "--fullscreen", "--windowed", "--maximized", "--fixed-size", "--key-script"]:
			return true
		if a.begins_with("--resolution=") or a.begins_with("--key-script="):
			return true
	return false


static func _launched_in_menu_mode() -> bool:
	for arg in OS.get_cmdline_user_args():
		var a := str(arg).to_lower()
		if a == "--menu" or a.begins_with("--menu="):
			return true
	return false


func _mk_btn(txt: String, cb: Callable) -> Button:
	var b := Button.new()
	b.text = txt
	b.focus_mode = Control.FOCUS_ALL
	b.pressed.connect(cb)
	return b


func set_display_mode(mode: String, apply_now: bool = true) -> void:
	var m := _normalize_display_mode(mode)
	config["display_mode"] = m
	if apply_now:
		apply_display_settings(true)
	_refresh_ui()
	settings_changed.emit(config.duplicate(true))


func set_resolution(res_str: String, apply_now: bool = true) -> void:
	var r := _normalize_resolution(res_str)
	config["window_resolution"] = r
	if apply_now:
		apply_display_settings(true)
	_refresh_ui()
	settings_changed.emit(config.duplicate(true))


func apply_display_settings(force: bool = false) -> bool:
	if DisplayServer.get_name() == "headless":
		return false
	if not force and has_cli_display_override():
		return false
	var mode := _normalize_display_mode(str(config.get("display_mode", "WINDOWED")))
	var req := parse_resolution(str(config.get("window_resolution", "1920x1080")))
	var scr := DisplayServer.window_get_current_screen()
	var usable := DisplayServer.screen_get_usable_rect(scr)
	if mode == "FULLSCREEN":
		DisplayServer.window_set_flag(DisplayServer.WINDOW_FLAG_BORDERLESS, false)
		DisplayServer.window_set_mode(DisplayServer.WINDOW_MODE_FULLSCREEN)
	elif mode == "BORDERLESS":
		DisplayServer.window_set_mode(DisplayServer.WINDOW_MODE_WINDOWED)
		DisplayServer.window_set_flag(DisplayServer.WINDOW_FLAG_BORDERLESS, true)
		if usable.size.x >= 800 and usable.size.y >= 600:
			DisplayServer.window_set_size(usable.size)
			DisplayServer.window_set_position(usable.position)
	else:
		DisplayServer.window_set_mode(DisplayServer.WINDOW_MODE_WINDOWED)
		DisplayServer.window_set_flag(DisplayServer.WINDOW_FLAG_BORDERLESS, false)
		var target := req
		if usable.size.x >= 800 and usable.size.y >= 600:
			target = Vector2i(mini(req.x, usable.size.x), mini(req.y, usable.size.y))
		DisplayServer.window_set_size(target)
		if usable.size.x >= target.x and usable.size.y >= target.y:
			var pos := usable.position + (usable.size - target) / 2
			DisplayServer.window_set_position(pos)
	return true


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


func _normalize_display_mode(raw: String) -> String:
	var m := raw.to_upper().strip_edges()
	return m if m in DISPLAY_MODES else "WINDOWED"


func _normalize_resolution(raw: String) -> String:
	var r := raw.to_lower().strip_edges()
	return r if r in RESOLUTIONS else "1920x1080"


func _normalize_tier(raw: String) -> String:
	var t := raw.to_lower()
	if t == "forward_plus":
		return "high"
	if t == "gl_compatibility":
		return "compat"
	return t if t in GRAPHICS_TIERS else "high"


func _refresh_ui() -> void:
	config["display_mode"] = _normalize_display_mode(str(config.get("display_mode", "WINDOWED")))
	config["window_resolution"] = _normalize_resolution(str(config.get("window_resolution", "1920x1080")))
	config["graphics_tier"] = _normalize_tier(str(config.get("graphics_tier", "high")))
	var pmode := str(config.get("palette_mode", "DEFAULT"))
	var uscale := clampf(float(config.get("ui_font_scale", 1.0)), 0.85, 1.45)
	theme = ExpanseTheme.build_theme(pmode, uscale)
	if _card != null:
		ExpanseTheme.apply_glass_panel(_card, "border_focus", pmode, 14, 2)

	for dm in _disp_mode_btns:
		(_disp_mode_btns[dm] as Button).add_theme_color_override("font_color", Color("62f5a8") if dm == config["display_mode"] else Color("c8d3e6"))
	for rv in _res_btns:
		(_res_btns[rv] as Button).add_theme_color_override("font_color", Color("62f5a8") if rv == config["window_resolution"] else Color("c8d3e6"))
	if _disp_status_lbl != null:
		var dm_s := str(config["display_mode"])
		var res_s := str(config["window_resolution"])
		var cur_vp := get_viewport_rect().size
		var vp_txt := "%dx%d" % [int(roundf(cur_vp.x)), int(roundf(cur_vp.y))] if cur_vp.x > 0.0 else res_s
		if dm_s == "WINDOWED":
			_disp_status_lbl.text = "ACTIVE VIEWPORT: %s  ·  TARGET: WINDOWED %s (centered within desktop bounds)" % [vp_txt, res_s]
		else:
			_disp_status_lbl.text = "ACTIVE VIEWPORT: %s  ·  MODE: %s (windowed fallback: %s)" % [vp_txt, dm_s, res_s]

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
		var eq := absf(float(sv) - float(config["ui_font_scale"])) < 0.04
		(_scale_btns[sv] as Button).add_theme_color_override("font_color", Color("62f5a8") if eq else Color("c8d3e6"))
	if _sens_lbl != null:
		_sens_lbl.text = "FREELOOK SENS: %.4f" % float(config["freelook_sensitivity"])
	if _tips_btn != null:
		_tips_btn.text = "ONBOARDING TIPS: %s" % ("ON" if bool(config.get("onboarding_tips", true)) else "OFF")
	if _radio_btn != null:
		_radio_btn.text = "BRIEFING: %s" % str(config.get("instructor_audio_mode", "VOICE+TEXT")).to_upper()
	if _intro_auto_btn != null:
		_intro_auto_btn.text = "TITLE INTRO: %s" % ("ON" if bool(config.get("intro_autoplay", true)) else "OFF")
	if _intro_mute_btn != null:
		_intro_mute_btn.text = "INTRO AUDIO: %s" % ("MUTED" if bool(config.get("intro_muted", false)) else "ON")
	if _reduced_motion_btn != null:
		_reduced_motion_btn.text = "REDUCED MOTION: %s" % ("ON" if bool(config.get("reduced_motion", false)) else "OFF")
	if _reduced_flash_btn != null:
		_reduced_flash_btn.text = "REDUCED FLASH: %s" % ("ON" if bool(config.get("reduced_flash", false)) else "OFF")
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
	config["display_mode"] = _normalize_display_mode(str(config.get("display_mode", "WINDOWED")))
	config["window_resolution"] = _normalize_resolution(str(config.get("window_resolution", "1920x1080")))
	config["graphics_tier"] = _normalize_tier(str(config.get("graphics_tier", "high")))
