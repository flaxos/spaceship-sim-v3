extends RefCounted
## Sprint 40 (ADR-044): Synchronized Expanse Tactile Glass Design Tokens.
## Shared single source of truth across DEFAULT, HIGH_CONTRAST, and TRITANOPIA palettes
## and mirrored to cockpit/theme/tokens.json for Phase 10 web stations.

const PALETTE_MODES := ["DEFAULT", "HIGH_CONTRAST", "TRITANOPIA"]

const PALETTES := {
	"DEFAULT": {
		"bg_void": "#04070e",
		"bg_panel": "#070c17",
		"bg_glass": "#08101f",
		"bg_elevated": "#0d172a",
		"bg_button": "#0e192d",
		"bg_button_hover": "#162744",
		"bg_button_pressed": "#1d3559",
		"bg_button_disabled": "#090f1b",
		"border_muted": "#293854",
		"border_focus": "#5fd4e8",
		"ink": "#f2ecdf",
		"muted": "#9aa8c0",
		"accent_teal": "#7ce8ff",
		"accent_cyan": "#5fd4e8",
		"accent_amber": "#ffb275",
		"accent_lavender": "#b3a1de",
		"accent_green": "#62f5a8",
		"danger": "#fd826b",
		"alert_red": "#ff3b30",
		"glass_alpha": 0.84,
	},
	"HIGH_CONTRAST": {
		"bg_void": "#000000",
		"bg_panel": "#03060d",
		"bg_glass": "#050a14",
		"bg_elevated": "#0c1524",
		"bg_button": "#0b1424",
		"bg_button_hover": "#182b4a",
		"bg_button_pressed": "#23406e",
		"bg_button_disabled": "#070b12",
		"border_muted": "#4b628c",
		"border_focus": "#4ff7ff",
		"ink": "#ffffff",
		"muted": "#cbd5e8",
		"accent_teal": "#4ff7ff",
		"accent_cyan": "#36eeff",
		"accent_amber": "#ffe14d",
		"accent_lavender": "#f0b8ff",
		"accent_green": "#5eff9c",
		"danger": "#ff4c4c",
		"alert_red": "#ff2424",
		"glass_alpha": 0.92,
	},
	"TRITANOPIA": {
		"bg_void": "#04060d",
		"bg_panel": "#080d18",
		"bg_glass": "#0a1120",
		"bg_elevated": "#101a2e",
		"bg_button": "#101b30",
		"bg_button_hover": "#192a4a",
		"bg_button_pressed": "#233a63",
		"bg_button_disabled": "#0a0f1c",
		"border_muted": "#344666",
		"border_focus": "#4fe3c1",
		"ink": "#f6f8ff",
		"muted": "#aab8d0",
		"accent_teal": "#4fe3c1",
		"accent_cyan": "#3dd6b5",
		"accent_amber": "#ff9e64",
		"accent_lavender": "#ffb3d9",
		"accent_green": "#58e8b8",
		"danger": "#ff3d7f",
		"alert_red": "#ff266b",
		"glass_alpha": 0.86,
	},
}

const REQUIRED_KEYS := [
	"bg_void", "bg_panel", "bg_glass", "bg_elevated",
	"bg_button", "bg_button_hover", "bg_button_pressed", "bg_button_disabled",
	"border_muted", "border_focus", "ink", "muted",
	"accent_teal", "accent_cyan", "accent_amber", "accent_lavender", "accent_green",
	"danger", "alert_red", "glass_alpha",
]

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
