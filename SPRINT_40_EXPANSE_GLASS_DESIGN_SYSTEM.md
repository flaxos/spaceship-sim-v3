# Sprint 40 · *Expanse* Tactile Glass Design System, MSDF Typography & Vector Icons (`ADR-044`)

Status: **APPROVED V2.0 PLAN — NOT YET IMPLEMENTED (`ADR-044`; establishes a unified UI Theme, bundled OFL MSDF geometric display + tabular monospace typography, frosted-glass chamfered panel shaders, SVG icon library, and synchronized colorblind palettes).**

## 1. Outcome & Scope
- **MSDF Typography (`cockpit/assets/fonts/`):**
  - Bundle open-licensed (OFL) geometric display + tabular-numeral monospace fonts configured with Godot 4 `multichannel_signed_distance_field` (`MSDF`) scaling for crystal-clear `0.9x–1.4x` text from `1280×760` to `4K`. Remove every `ThemeDB.fallback_font` usage across `cockpit/`.
- **Aerospace Theme & Frosted-Glass Shader (`cockpit/theme/expanse_theme.gd`, `cockpit/shaders/ui_glass_panel.gdshader`):**
  - Build one shared Godot `Theme` + `expanse_tokens.gd` governing `Button`, `PanelContainer`, `LineEdit`, `TabBar`, `ScrollBar`, `Slider`, and `ProgressBar` with 45°-chamfered borders, subtle scan-backdrop frosted glass, and distinct hover/pressed/disabled states synced across `DEFAULT`, `HIGH_CONTRAST`, and `TRITANOPIA` palettes (and exportable as JSON/CSS tokens for Phase 10 web stations).
- **Vector SVG Icon Library (`cockpit/assets/icons/`):**
  - Author ~36 crisp `.svg` icons (railgun, torpedo, PDC arc, radiator, reactor/bus, breach/vac, jammer/IFF, tether, VKB sticks, FOW/True) scaled cleanly at any resolution.

## 2. Acceptance Matrix
| Gate | Required Proof |
|---|---|
| Typography & palette contract test | `test_cockpit.gd` asserts `0` `fallback_font` calls across all panels/menus and verifies `DEFAULT`, `HIGH_CONTRAST`, and `TRITANOPIA` token completeness. |
| Clean regression gate | `make flight-test` and headless `flight-smoke` pass cleanly with zero layout errors. |
