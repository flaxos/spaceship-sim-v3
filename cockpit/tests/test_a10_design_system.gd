extends SceneTree
## A10.2 Native Godot Verification: ShipOS Industrial Tokens, IBM Plex Sans MSDF & Boundary-Safe Formatter.

const Tokens = preload("res://theme/expanse_tokens.gd")
const ThemeLib = preload("res://theme/expanse_theme.gd")
const Fmt = preload("res://shipos_format.gd")

var _fails := 0


func _check(cond: bool, msg: String) -> void:
	if not cond:
		push_error("FAIL: " + msg)
		_fails += 1


func _initialize() -> void:
	call_deferred("_run_suite")


func _run_suite() -> void:
	# 1. Tokens completeness & STE-300 palette values
	_check(Tokens.is_complete(), "Tokens.is_complete() must be true")
	_check(Tokens.TOUCH_MIN_PX == 48, "TOUCH_MIN_PX == 48")
	_check(Tokens.FOCUS_OUTLINE_PX == 3, "FOCUS_OUTLINE_PX == 3")
	_check(str(Tokens.get_palette("DEFAULT")["bg_glass"]) == "#172531", "DEFAULT bg_glass == #172531")
	_check(str(Tokens.get_palette("DEFAULT")["ink"]) == "#f0f5fa", "DEFAULT ink == #f0f5fa")
	_check(Tokens.severity_prefix("critical") == "Critical", "severity_prefix critical")
	_check(Tokens.severity_prefix("confirmed") == "Confirmed", "severity_prefix confirmed")

	# 2. Offline IBM Plex Sans font loading & zero scanlines
	var df := ThemeLib.display_font()
	var db := ThemeLib.display_bold()
	_check(df != null and db != null, "IBM Plex Sans MSDF display fonts load cleanly")
	var th := ThemeLib.build_theme("DEFAULT", 1.0)
	_check(th != null and th.default_font_size >= 14, "Theme default font size >= 14")
	var focus_sb := th.get_stylebox("focus", "Button") as StyleBoxFlat
	_check(focus_sb != null and focus_sb.border_width_left == 3, "Button focus border width == 3 px")
	var mat := ThemeLib.make_glass_material(Tokens.color("DEFAULT", "border_focus"))
	_check(is_equal_approx(float(mat.get_shader_parameter("scanline_strength")), 0.0), "scanline_strength == 0.0")

	# 3. Boundary-safe SI unit & authority formatting
	var nbsp := Fmt.NBSP
	_check(Fmt.format_mass_kg(450.0) == "450%skg" % nbsp, "format_mass_kg(450)")
	_check(Fmt.format_credits(2200.0) == "2,200%sCr" % nbsp, "format_credits(2200)")
	_check(Fmt.format_speed(132.4, "km/s", 1) == "132.4%skm/s" % nbsp, "format_speed(132.4, km/s)")
	_check(Fmt.format_speed(0.504, "m/s", 2, true, 0.5, "max_safe") == "0.51%sm/s" % nbsp, "boundary-safe max_safe 0.504 -> 0.51")
	_check(Fmt.format_mass_kg(39.96, 1, true, 40.0, "min_safe") == "39.9%skg" % nbsp, "boundary-safe min_safe 39.96 -> 39.9")
	_check(Fmt.format_duration(7500.0) == "2%sh 05%smin" % [nbsp, nbsp], "format_duration(7500)")
	_check(Fmt.format_angle(12.0) == "12°", "format_angle(12)")
	_check(Fmt.format_percent(40.0) == "40%", "format_percent(40)")
	_check(Fmt.format_pressure(98.2) == "98.2%skPa" % nbsp, "format_pressure(98.2)")
	_check(Fmt.format_temp(295.0) == "295%sK" % nbsp, "format_temp(295)")
	_check(Fmt.format_mass_kg(NAN) == "—", "unknown NAN -> em dash, never 0 kg")
	_check(Fmt.format_authority("server")["text"] == "[ACTUAL]", "server authority -> [ACTUAL]")
	_check(Fmt.format_authority("estimate")["text"] == "[EST.]", "estimate authority -> [EST.]")
	_check(Fmt.format_authority("stale", 18.0)["text"] == "Stale · Age 18%ss" % nbsp, "stale authority -> Stale · Age 18 s")
	_check(Fmt.format_authority("demo")["text"] == "Simulated", "demo authority -> Simulated")

	if _fails > 0:
		print("FAIL A10.2 design system: %d failure(s)" % _fails)
		quit(1)
	else:
		print("PASS A10.2 native Godot design system & formatter (22/22)")
		quit(0)
