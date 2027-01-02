extends RefCounted
## Sprint 40 (ADR-044): Unified Expanse Tactile Glass Godot Theme, MSDF Font Cache & SVG Icon Loader.
## Zero ThemeDB.fallback_font usage; runtime FontFile (MSDF) + Image.load_svg_from_string() with zero .godot/ cache dependency.

const Tokens = preload("res://theme/expanse_tokens.gd")
const GlassShader = preload("res://shaders/ui_glass_panel.gdshader")

static var _font_cache: Dictionary = {}
static var _icon_cache: Dictionary = {}
static var _theme_cache: Dictionary = {}


static func _load_msdf_font(res_path: String) -> FontFile:
	if _font_cache.has(res_path):
		return _font_cache[res_path] as FontFile
	if OS.has_feature("mobile") or not FileAccess.file_exists(res_path):
		if ResourceLoader.exists(res_path):
			var loaded := ResourceLoader.load(res_path)
			if loaded is FontFile:
				_font_cache[res_path] = loaded
				return loaded as FontFile
	var ff := FontFile.new()
	var abs_path := ProjectSettings.globalize_path(res_path)
	if FileAccess.file_exists(res_path):
		var err := ff.load_dynamic_font(abs_path)
		if err == OK:
			ff.multichannel_signed_distance_field = true
			ff.msdf_pixel_range = 8
			ff.msdf_size = 48
			ff.antialiasing = TextServer.FONT_ANTIALIASING_GRAY
			ff.hinting = TextServer.HINTING_LIGHT
			_font_cache[res_path] = ff
			return ff
	if ResourceLoader.exists(res_path):
		var loaded2 := ResourceLoader.load(res_path)
		if loaded2 is FontFile:
			_font_cache[res_path] = loaded2
			return loaded2 as FontFile
	_font_cache[res_path] = ff
	return ff


static func display_font() -> FontFile:
	return _load_msdf_font("res://assets/fonts/IBMPlexSans-Medium.ttf")


static func display_bold() -> FontFile:
	return _load_msdf_font("res://assets/fonts/IBMPlexSans-Bold.ttf")


static func display_regular() -> FontFile:
	return _load_msdf_font("res://assets/fonts/IBMPlexSans-Regular.ttf")


static func mono_font() -> FontFile:
	return _load_msdf_font("res://assets/fonts/NotoSansMono-Regular.ttf")


static func mono_bold() -> FontFile:
	return _load_msdf_font("res://assets/fonts/NotoSansMono-Bold.ttf")


static func icon(icon_name: String, scale_factor: float = 1.0) -> Texture2D:
	var key := "%s@%.2f" % [icon_name, scale_factor]
	if _icon_cache.has(key):
		return _icon_cache[key] as Texture2D
	var res_path := "res://assets/icons/%s.svg" % icon_name
	if not FileAccess.file_exists(res_path):
		if ResourceLoader.exists(res_path):
			var loaded_ic := ResourceLoader.load(res_path)
			if loaded_ic is Texture2D:
				_icon_cache[key] = loaded_ic
				return loaded_ic as Texture2D
		_icon_cache[key] = null
		return null
	var f := FileAccess.open(res_path, FileAccess.READ)
	if f == null:
		_icon_cache[key] = null
		return null
	var img := Image.new()
	var err := img.load_svg_from_string(f.get_as_text(), maxf(0.5, scale_factor))
	if err != OK or img.is_empty():
		_icon_cache[key] = null
		return null
	if DisplayServer.get_name() == "headless":
		# Keep valid ImageTexture without GPU upload errors in dummy headless renderer
		var htex := ImageTexture.create_from_image(img)
		_icon_cache[key] = htex
		return htex
	var tex := ImageTexture.create_from_image(img)
	_icon_cache[key] = tex
	return tex


static func _make_box(bg: Color, border: Color, border_w: int = 1, radius: int = 5,
		pad_x: int = 8, pad_y: int = 5, chamfer_detail: int = 1) -> StyleBoxFlat:
	var sb := StyleBoxFlat.new()
	sb.bg_color = bg
	sb.border_color = border
	sb.set_border_width_all(border_w)
	sb.set_corner_radius_all(radius)
	# corner_detail = 1 produces true 45-degree aerospace chamfers on StyleBoxFlat!
	sb.corner_detail = chamfer_detail
	sb.content_margin_left = pad_x
	sb.content_margin_right = pad_x
	sb.content_margin_top = pad_y
	sb.content_margin_bottom = pad_y
	sb.anti_aliasing = true
	return sb


static func make_panel_style(accent_key: String = "border_focus", palette_mode: String = "DEFAULT",
		border_w: int = 1, pad: int = 10, alpha_override: float = -1.0) -> StyleBoxFlat:
	var pal := Tokens.get_palette(palette_mode)
	var a := alpha_override if alpha_override >= 0.0 else float(pal.get("glass_alpha", 0.84))
	var bg := Tokens.color(palette_mode, "bg_glass", a)
	var brd := Tokens.color(palette_mode, accent_key, 0.92) if pal.has(accent_key) else Color(accent_key)
	var sb := _make_box(bg, brd, border_w, 8, pad, pad, 1)
	sb.shadow_color = Color(0.0, 0.0, 0.0, 0.36)
	sb.shadow_size = 6
	sb.shadow_offset = Vector2(0, 2)
	return sb


static func make_glass_material(accent_col: Color, palette_mode: String = "DEFAULT",
		alpha_override: float = -1.0) -> ShaderMaterial:
	var mat := ShaderMaterial.new()
	mat.shader = GlassShader
	var pal := Tokens.get_palette(palette_mode)
	var a := alpha_override if alpha_override >= 0.0 else float(pal.get("glass_alpha", 0.84))
	mat.set_shader_parameter("bg_tint", Tokens.color(palette_mode, "bg_glass", a))
	mat.set_shader_parameter("border_color", Color(accent_col.r, accent_col.g, accent_col.b, 0.90))
	mat.set_shader_parameter("chamfer_uv", 0.026)
	mat.set_shader_parameter("border_uv", 0.004)
	mat.set_shader_parameter("blur_lod", 1.0)
	mat.set_shader_parameter("scanline_strength", 0.0)
	return mat


static func apply_glass_panel(panel: PanelContainer, accent_key: String = "border_focus",
		palette_mode: String = "DEFAULT", pad: int = 10, border_w: int = 1) -> void:
	if panel == null:
		return
	var sb := make_panel_style(accent_key, palette_mode, border_w, pad)
	panel.add_theme_stylebox_override("panel", sb)


static func build_theme(palette_mode: String = "DEFAULT", font_scale: float = 1.0) -> Theme:
	var mode := Tokens.normalize_mode(palette_mode)
	var sc := clampf(font_scale, 0.85, 2.0)
	var key := "%s@%.2f" % [mode, sc]
	if _theme_cache.has(key):
		return _theme_cache[key] as Theme

	var th := Theme.new()
	var df := display_font()
	var db := display_bold()
	var mf := mono_font()
	var base_sz := maxi(14, int(round(15.0 * sc)))
	var btn_sz := maxi(13, int(round(14.0 * sc)))
	th.default_font = df
	th.default_font_size = base_sz

	var ink := Tokens.color(mode, "ink")
	var muted := Tokens.color(mode, "muted")
	var brd_m := Tokens.color(mode, "border_muted")
	var brd_f := Tokens.color(mode, "border_focus")
	var hairline := Tokens.color(mode, "hairline")
	var acc_a := Tokens.color(mode, "accent_amber")
	var acc_g := Tokens.color(mode, "accent_green")

	# PanelContainer (opaque industrial ShipOS card surface)
	th.set_stylebox("panel", "PanelContainer", make_panel_style("hairline", mode, 1, 10))

	# Button (tactile aerospace switch plates with 3 px focus ring)
	th.set_font("font", "Button", db)
	th.set_font_size("font_size", "Button", btn_sz)
	th.set_color("font_color", "Button", ink)
	th.set_color("font_hover_color", "Button", brd_f)
	th.set_color("font_pressed_color", "Button", acc_g)
	th.set_color("font_disabled_color", "Button", Color(muted.r, muted.g, muted.b, 0.55))
	th.set_stylebox("normal", "Button", _make_box(Tokens.color(mode, "bg_button", 0.96), brd_m, 1, 4, 10, 6, 1))
	th.set_stylebox("hover", "Button", _make_box(Tokens.color(mode, "bg_button_hover", 0.98), brd_f, 2, 4, 10, 6, 1))
	th.set_stylebox("pressed", "Button", _make_box(Tokens.color(mode, "bg_button_pressed", 0.99), acc_g, 2, 4, 10, 6, 1))
	th.set_stylebox("disabled", "Button", _make_box(Tokens.color(mode, "bg_button_disabled", 0.85), Color(hairline.r, hairline.g, hairline.b, 0.85), 1, 4, 10, 6, 1))
	th.set_stylebox("focus", "Button", _make_box(Tokens.color(mode, "bg_button_hover", 0.96), brd_f, Tokens.FOCUS_OUTLINE_PX, 4, 10, 6, 1))

	# OptionButton (readable dropdowns with unmistakable 3 px keyboard focus ring)
	th.set_font("font", "OptionButton", db)
	th.set_font_size("font_size", "OptionButton", btn_sz)
	th.set_color("font_color", "OptionButton", ink)
	th.set_color("font_hover_color", "OptionButton", brd_f)
	th.set_color("font_pressed_color", "OptionButton", acc_g)
	th.set_color("font_disabled_color", "OptionButton", Color(muted.r, muted.g, muted.b, 0.55))
	th.set_stylebox("normal", "OptionButton", _make_box(Tokens.color(mode, "bg_button", 0.96), brd_m, 1, 4, 10, 6, 1))
	th.set_stylebox("hover", "OptionButton", _make_box(Tokens.color(mode, "bg_button_hover", 0.98), brd_f, 2, 4, 10, 6, 1))
	th.set_stylebox("pressed", "OptionButton", _make_box(Tokens.color(mode, "bg_button_pressed", 0.99), acc_g, 2, 4, 10, 6, 1))
	th.set_stylebox("disabled", "OptionButton", _make_box(Tokens.color(mode, "bg_button_disabled", 0.85), Color(hairline.r, hairline.g, hairline.b, 0.85), 1, 4, 10, 6, 1))
	th.set_stylebox("focus", "OptionButton", _make_box(Tokens.color(mode, "bg_button_hover", 0.98), brd_f, Tokens.FOCUS_OUTLINE_PX, 4, 10, 6, 1))

	# Label
	th.set_font("font", "Label", df)
	th.set_font_size("font_size", "Label", base_sz)
	th.set_color("font_color", "Label", ink)

	# RichTextLabel
	th.set_font("normal_font", "RichTextLabel", mf)
	th.set_font_size("normal_font_size", "RichTextLabel", btn_sz)
	th.set_color("default_color", "RichTextLabel", ink)

	# LineEdit (tabular mono aerospace terminal inputs)
	th.set_font("font", "LineEdit", mf)
	th.set_font_size("font_size", "LineEdit", btn_sz)
	th.set_color("font_color", "LineEdit", ink)
	th.set_color("font_placeholder_color", "LineEdit", Color(muted.r, muted.g, muted.b, 0.65))
	th.set_color("caret_color", "LineEdit", brd_f)
	th.set_stylebox("normal", "LineEdit", _make_box(Tokens.color(mode, "bg_void", 0.92), brd_m, 1, 4, 8, 5, 1))
	th.set_stylebox("focus", "LineEdit", _make_box(Tokens.color(mode, "bg_elevated", 0.96), brd_f, 2, 4, 8, 5, 1))

	# TabBar
	th.set_font("font", "TabBar", db)
	th.set_color("font_selected_color", "TabBar", acc_g)
	th.set_color("font_unselected_color", "TabBar", muted)
	th.set_stylebox("tab_selected", "TabBar", _make_box(Tokens.color(mode, "bg_elevated", 0.96), brd_f, 1, 4, 10, 5, 1))
	th.set_stylebox("tab_unselected", "TabBar", _make_box(Tokens.color(mode, "bg_panel", 0.80), brd_m, 1, 4, 10, 5, 1))

	# ProgressBar
	th.set_font("font", "ProgressBar", mf)
	th.set_color("font_color", "ProgressBar", ink)
	th.set_stylebox("background", "ProgressBar", _make_box(Tokens.color(mode, "bg_void", 0.90), brd_m, 1, 3, 2, 2, 1))
	th.set_stylebox("fill", "ProgressBar", _make_box(brd_f, brd_f, 0, 2, 2, 2, 1))

	# HSlider
	th.set_stylebox("slider", "HSlider", _make_box(Tokens.color(mode, "bg_elevated", 0.95), brd_m, 1, 2, 2, 3, 1))
	th.set_stylebox("grabber_area", "HSlider", _make_box(acc_a, acc_a, 0, 2, 2, 3, 1))
	th.set_stylebox("grabber_area_highlight", "HSlider", _make_box(brd_f, brd_f, 0, 2, 2, 3, 1))

	# ScrollBar
	th.set_stylebox("scroll", "VScrollBar", _make_box(Tokens.color(mode, "bg_void", 0.70), brd_m, 0, 2, 2, 2, 1))
	th.set_stylebox("grabber", "VScrollBar", _make_box(brd_m, brd_f, 1, 2, 2, 2, 1))
	th.set_stylebox("grabber_highlight", "VScrollBar", _make_box(brd_f, brd_f, 1, 2, 2, 2, 1))
	th.set_stylebox("scroll", "HScrollBar", _make_box(Tokens.color(mode, "bg_void", 0.70), brd_m, 0, 2, 2, 2, 1))
	th.set_stylebox("grabber", "HScrollBar", _make_box(brd_m, brd_f, 1, 2, 2, 2, 1))
	th.set_stylebox("grabber_highlight", "HScrollBar", _make_box(brd_f, brd_f, 1, 2, 2, 2, 1))

	# HSeparator
	var sep := StyleBoxLine.new()
	sep.color = brd_m
	sep.thickness = 1
	th.set_stylebox("separator", "HSeparator", sep)

	_theme_cache[key] = th
	return th


static func clear_cache() -> void:
	_font_cache.clear()
	_icon_cache.clear()
	_theme_cache.clear()
