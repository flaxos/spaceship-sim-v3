# Sprint 40 · *Expanse* Tactile Glass Design System, MSDF Typography & Vector Icons (`ADR-044`)

Status: **IMPLEMENTED LOCALLY (`c9d2b8b`) & VERIFIED ON `2bec346` (Human UAT & independent Astra review pending).**

## 1. Outcome & Scope
- **MSDF Typography (`cockpit/assets/fonts/`):**
  - Bundled 5 SIL OFL 1.1 `.ttf` fonts (`Quicksand-{Regular,Medium,Bold}.ttf`, `NotoSansMono-{Regular,Bold}.ttf`, `OFL-LICENSE.txt`, `1.259 MiB` total) configured with Godot 4 `multichannel_signed_distance_field` (`MSDF`) scaling (`0.85x–1.45x`) in `cockpit/theme/expanse_theme.gd`. Migrated `100%` of `cockpit/` off `ThemeDB.fallback_font` and `SystemFont.new()` (`0` remaining calls).
- **Aerospace Theme & Frosted-Glass Shader (`cockpit/theme/expanse_theme.gd`, `cockpit/theme/expanse_tokens.gd`, `cockpit/theme/tokens.json`, `cockpit/shaders/ui_glass_panel.gdshader`):**
  - Built one unified Godot `Theme` + `ExpanseTokens` + `tokens.json` export governing `Button`, `PanelContainer`, `LineEdit`, `TabBar`, `ScrollBar`, `Slider`, and `ProgressBar` with 45°-chamfered (`corner_detail = 1`) borders, frosted-glass scanline shader (`ui_glass_panel.gdshader`), and synchronized `DEFAULT`, `HIGH_CONTRAST`, and `TRITANOPIA` palettes ready for Phase 10 web stations.
- **Vector SVG Icon Library (`cockpit/assets/icons/`, `tools/build_ui_icons.py`):**
  - Generated `40` crisp 24×24 `.svg` aerospace icons (`10.9 KiB` total, covering railgun, torpedo, PDC arc, radiator, reactor/bus, breach/vac, jammer/IFF, tether, VKB sticks, FOW/True, CIC stations) cached via `ExpanseTheme.icon(...)` and wired onto the CIC Dock and consoles.

## 2. Acceptance Matrix
| Gate | Observed Proof (`2bec346`) |
|---|---|
| Typography, icon & palette contract test | `tests/test_s40_design_system.py` and `test_cockpit.gd` PASS (`0` `ThemeDB.fallback_font` / `SystemFont.new()` calls across `cockpit/`, `5` OFL `.ttf` fonts, `40` `.svg` icons, `DEFAULT` / `HIGH_CONTRAST` / `TRITANOPIA` token completeness & `tokens.json` parity). |
| Clean regression gate | `make flight-test` (`145` tests `OK`) and all 7 native smoke suites PASS cleanly (`clean_worktree: true`). |
