# Sprint 70 — CIC/HUD readability baseline & font-scaling regression

**Status:** Starter slice completed on `0e15f72` (preserved local working tree, 14 December 2026). Remaining Sprint 70 items (CIC holotable readability pass, critical type/dark-backing pass, full station copy inventory, and human normal-seat readability check) stay open; Sprint 71+ remains queued.

## 1. Matched baseline captures (`build/s70/before/` & `build/s70/after/`)

All native captures ran against live `FlightServer --wire-v3` (`seed 0`, `graphics_tier: high`) in Godot 4.4.1 `Vulkan Forward+` (RTX 3060, `DISPLAY=:0.0`) at exact `1280×760` and `1920×1080` viewports.

- **Quiet & training views (`1.0×` and `1.45×`, `before` & `after`):**
  - `tutorial_{1280x760,1920x1080}_{1x,1.45x}.png` — First Flight (`tutorial_01`), active legacy tutorial key pill (`STEP 3/5 [G]`) + top-right status badge (`Helm is yours · Drive armed`) + compact ribbon + footer.
  - `shakedown_{1280x760,1920x1080}_{1x,1.45x}.png` — Ship Shakedown (`shakedown_00`, `M0.2`), active Sprint 69 lesson strip + `_shakedown_bar` + Spotlight card + status badge.
- **Busy Helm / CIC / Stations (`encounter_01` with `corsair_01` + `safe_nav`, active `GOTO_TARGET` assist, live `incoming_salvo` + `sensor_ping` unread alerts):**
  - `encounter_busy_helm_{1280x760,1920x1080}_{1x,1.45x}.png` (`before` & `after`)
  - `encounter_busy_cic_{1280x760,1920x1080}_1x.png` (`before` — Fullscreen 3D CIC Holotable + Inspector Card)
  - `encounter_busy_eng_{1280x760,1920x1080}_1x.png` (`before` — Engineering `F6`)
  - `encounter_busy_ops_{1280x760,1920x1080}_1x.png` (`before` — Ops `F7`)
- **Tactical station (`tactical_escort_01`, `--station tactical`, `before`):**
  - `tactical_station_{1280x760,1920x1080}_1.0x.png`
- **Browser layout (`encounter_01` via `ShipApiGateway` in headless Google Chrome, `before`):**
  - `browser_{helm,ops}_{1280x760,1920x1080}_1.0x.png` (`0` horizontal overflow; noted `/favicon.ico` 404).

## 2. Font-scaling regression findings & fixes verified

1. **Startup & live settings wiring (`cockpit/helm.gd`):**
   - **Found:** `helm.gd` checked `_main_menu.settings_panel != null` and `_main_menu.hotas_wizard != null` *before* calling `menu_layer.add_child(_main_menu)`, so both were `null` on startup: persisted `ui_settings.json` (`ui_font_scale`, `palette_mode`, `graphics_tier`, audio volumes) never applied on launch, and runtime Settings changes never reached `_apply_ui_settings`.
   - **Fixed:** Moved `settings_panel` / `hotas_wizard` wiring and initial `_apply_ui_settings` after `menu_layer.add_child(_main_menu)` and after all HUD overlays (`_cic_dock`, `_shakedown_bar`, `_contextual_guide`, `_instrument_inspector`) exist; re-runs `_layout_cic_panels()` and `_sync_cic_panels()` on scale changes and passes live neighbour rects (`cic_dock_rect`, `helm_nav_rect`, `helm_plot_rect`, `shakedown_bar_rect`) into `instruments.gd`.
2. **Active prompt paths & unified scaled HUD metrics (`cockpit/instruments.gd`):**
   - Confirmed both prompt paths are active after Sprint 69: `shakedown_00` renders `_draw_shakedown_strip` + `_shakedown_bar`; `tutorial_01` renders `_draw_tutorial_callout` (legacy tutorial key pill); combat/assist sorties render the `ASSIST` / `FLIP_BURN` / `FINISH` banners.
   - Replaced fixed unscaled `get_string_size(...)` measurements with shared effective-metric helpers (`_scaled_size`, `_fit_size`, `_measure`, `_baseline_in_rect`, `_draw_exact`) across:
     - Top-right **status badge** (fits inside `18..60` above `_cic_dock` and clears `compass_tape`; scales to full `20 px` at `1920×1080@1.45×` and cleanly fits `17 px` for the full multi-seat badge at `1280×760@1.45×` with zero right-edge clipping).
     - **Legacy tutorial key pill** (`STEP 3/5`, key caps, instruction text, optional HOTAS pill all measured, sized, height-matched, and centered from effective metrics while clearing wings/PiP).
     - **Sprint 69 shakedown strip & `_shakedown_bar`** (dynamic strip height from 3 measured lines; `_shakedown_bar` and `_contact_detail_rect` automatically shift below the taller strip at `1.45×`).
     - **Top-left plaque**, **compass heading pill**, **header action pill** (dark-backed at wide viewports, never drawn behind `_cic_dock` `[CUT]`), **`ASSIST` / `FINISH` / `FLIP_BURN` / `G-LOC` / `BIO` banners**, **alert stack**, **CPA / subsystems / atmo / EW boxes**, **world marker backing pills**, **bottom dashboard (`MAIN DRIVE`, `BEACON APPROACH` timing lines, `INPUT`, tactical ribbon)**, and **footer identity + keys**.
   - Added automated headless regression suite `cockpit/tests/test_hud_scaling.gd` checking all four `(1280×760, 1920×1080) × (1.0×, 1.45×)` combinations.

## 3. Baseline readability findings queued for the rest of Sprint 70 (items 2–5)

Observed directly in `build/s70/before/` and `build/s70/after/` for the next Sprint 70 passes:
- **CIC Holotable (`encounter_busy_cic_*`):** own-ship silhouette, `NOSE`/`VEL`/`STOP PT`, and `CORSAIR_01`/`SAFE_NAV` cluster tightly near center at `1280×760`; selected contact needs a stronger non-colour distinction and quieter grid/rings; right-hand Inspector Card labels sit at small `10–11 px` type (`cic_holotable_overlay.gd`).
- **Station drawers & Tactical companion (`encounter_busy_{eng,ops}_1280x760`, `tactical_station_*`):** at `1280×760`, the `720 px` Engineering/Ops drawer covers the central reticle and half the `ASSIST` banner, and standalone `TacticalPanel` overlaps the bottom dashboard and right-hand subsystem strip (`tactical_station_1920x1080_1.0x.png`).
- **HUD density & dark-backing contrast:** in busy `encounter_01`, reticle, `REL VEL`, `* CORSAIR_01 [LOCKED]`, `THR 82%`, `FLP 412s`, and `FIXED RAIL` crowd the center sightline; critical values and station panels still need the Sprint 70 §2–4 hierarchy/type pass and §5 full native+browser copy inventory (including raw `CORSAIR_01`, `DA/DB/RC/RD/SN/PD/CS/OP`, `MCRN · CIC WEB`, and `/helm` raw `MEDIUM_DECK` / `FWD_OPTICAL` labels visible in `browser_helm_*`).
