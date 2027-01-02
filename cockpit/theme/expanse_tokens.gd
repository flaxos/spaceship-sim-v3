extends RefCounted
## A10.2 (ADR-044 / ADR-050 / ShipOS STE-300 Section 8): Unified ShipOS Industrial Design Tokens.
## Synchronized 1:1 with cockpit/theme/shipos_tokens.json, cockpit/theme/tokens.json, and
## web_cockpit/css/shipos_tokens.css across DEFAULT, HIGH_CONTRAST, and TRITANOPIA palettes.

const PALETTE_MODES := ["DEFAULT", "HIGH_CONTRAST", "TRITANOPIA"]

const TOUCH_MIN_PX := 48
const TOUCH_GAP_PX := 8
const FOCUS_OUTLINE_PX := 3

const PALETTES := {
	"DEFAULT": {
		"bg_void": "#0b0f14",
		"bg_panel": "#131d27",
		"bg_glass": "#172531",
		"bg_elevated": "#1c2d3c",
		"bg_button": "#192938",
		"bg_button_hover": "#22384c",
		"bg_button_pressed": "#2a455e",
		"bg_button_disabled": "#101922",
		"border_muted": "#8aa3b8",
		"border_focus": "#79d7ff",
		"hairline": "#2b3b4a",
		"ink": "#f0f5fa",
		"muted": "#b7c8d8",
		"accent_teal": "#79d7ff",
		"accent_cyan": "#79d7ff",
		"accent_amber": "#ffcc66",
		"accent_caution": "#e4db89",
		"accent_lavender": "#d2c2ff",
		"accent_green": "#85e0b4",
		"danger": "#ffb6a5",
		"alert_red": "#ff7a6b",
		"glass_alpha": 0.97,
	},
	"HIGH_CONTRAST": {
		"bg_void": "#000000",
		"bg_panel": "#091017",
		"bg_glass": "#0c151d",
		"bg_elevated": "#13202c",
		"bg_button": "#101c28",
		"bg_button_hover": "#1b3044",
		"bg_button_pressed": "#24405a",
		"bg_button_disabled": "#070c12",
		"border_muted": "#b8cde0",
		"border_focus": "#66e6ff",
		"hairline": "#465c72",
		"ink": "#ffffff",
		"muted": "#dce7f2",
		"accent_teal": "#66e6ff",
		"accent_cyan": "#66e6ff",
		"accent_amber": "#ffe066",
		"accent_caution": "#f5ef99",
		"accent_lavender": "#e8c8ff",
		"accent_green": "#7affb8",
		"danger": "#ffb3b3",
		"alert_red": "#ff8080",
		"glass_alpha": 0.99,
	},
	"TRITANOPIA": {
		"bg_void": "#0b0f14",
		"bg_panel": "#131d27",
		"bg_glass": "#172531",
		"bg_elevated": "#1c2d3c",
		"bg_button": "#192938",
		"bg_button_hover": "#22384c",
		"bg_button_pressed": "#2a455e",
		"bg_button_disabled": "#101922",
		"border_muted": "#8aa3b8",
		"border_focus": "#6ce8d0",
		"hairline": "#2b3b4a",
		"ink": "#f4f8fc",
		"muted": "#bdd0e0",
		"accent_teal": "#6ce8d0",
		"accent_cyan": "#6ce8d0",
		"accent_amber": "#ffb380",
		"accent_caution": "#ffd9a0",
		"accent_lavender": "#ffc4e6",
		"accent_green": "#85e0b4",
		"danger": "#ffa6c8",
		"alert_red": "#ff73a6",
		"glass_alpha": 0.97,
	},
}

const REQUIRED_KEYS := [
	"bg_void", "bg_panel", "bg_glass", "bg_elevated",
	"bg_button", "bg_button_hover", "bg_button_pressed", "bg_button_disabled",
	"border_muted", "border_focus", "hairline", "ink", "muted",
	"accent_teal", "accent_cyan", "accent_amber", "accent_caution", "accent_lavender", "accent_green",
	"danger", "alert_red", "glass_alpha",
]

# Double-encoded STE-300 severity grammar (never color-only!)
const SEVERITY := {
	"critical": {"shape": "octagon", "prefix": "Critical", "token": "danger", "accent": "alert_red"},
	"warning": {"shape": "triangle", "prefix": "Warning", "token": "accent_amber", "accent": "accent_amber"},
	"caution": {"shape": "diamond", "prefix": "Caution", "token": "accent_caution", "accent": "accent_caution"},
	"confirmed": {"shape": "check", "prefix": "Confirmed", "token": "accent_green", "accent": "accent_green"},
	"info": {"shape": "circle_i", "prefix": "Info", "token": "accent_teal", "accent": "accent_teal"},
}

# Sprint 46 (ADR-050): Canonical double-encoded Vector & Symbol Grammar shared across HUD, Navball, PiP & 3D CIC.
const SYMBOLS := {
	"nose": {"shape": "wings_dot", "token": "ink"},
	"prograde": {"shape": "circle_fins", "token": "accent_teal"},
	"retrograde": {"shape": "circle_cross_fins", "token": "danger"},
	"retro_lock": {"shape": "lock_ring", "token": "accent_green"},
	"thrust": {"shape": "arrow_plume", "token": "accent_amber"},
	"target": {"shape": "diamond_brackets", "token": "accent_amber"},
	"normal": {"shape": "pole_dot", "token": "accent_lavender"},
	"command": {"shape": "triangle", "token": "accent_green"},
	"cpa_risk": {"shape": "double_diamond", "token": "alert_red"},
}


static func symbol_color(mode: String, symbol_key: String, alpha: float = -1.0) -> Color:
	var spec: Dictionary = SYMBOLS.get(symbol_key, {})
	var tok := str(spec.get("token", "ink"))
	return color(mode, tok, alpha)


static func severity_color(mode: String, severity_key: String, alpha: float = -1.0) -> Color:
	var spec: Dictionary = SEVERITY.get(severity_key.to_lower(), SEVERITY["info"])
	return color(mode, str(spec.get("token", "accent_teal")), alpha)


static func severity_prefix(severity_key: String) -> String:
	var spec: Dictionary = SEVERITY.get(severity_key.to_lower(), SEVERITY["info"])
	return str(spec.get("prefix", "Info"))


static func normalize_mode(mode: String) -> String:
	var m := mode.to_upper()
	return m if m in PALETTE_MODES else "DEFAULT"


static func get_palette(mode: String = "DEFAULT") -> Dictionary:
	return PALETTES[normalize_mode(mode)]


static func color(mode: String, key: String, alpha: float = -1.0) -> Color:
	var pal := get_palette(mode)
	var c := Color(str(pal.get(key, "#ffffff")))
	if alpha >= 0.0:
		c.a = alpha
	return c


static func is_complete() -> bool:
	for m in PALETTE_MODES:
		if not PALETTES.has(m):
			return false
		var pal: Dictionary = PALETTES[m]
		for k in REQUIRED_KEYS:
			if not pal.has(k):
				return false
	return true
