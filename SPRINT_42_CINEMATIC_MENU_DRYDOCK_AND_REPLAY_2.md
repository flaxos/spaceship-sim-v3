# Sprint 42 · Live 3D Orbiting Menu, Interactive Drydock 2.0, Onboarding Callouts & Replay Studio 2.0 (`ADR-046`)

Status: **IMPLEMENTED LOCALLY & VERIFIED ON `2bec346` (Human UAT & independent Astra review pending).**

## 1. Outcome & Scope
- **Live 3D Backdrop Title Menu (`cockpit/menu/main_menu.gd`):**
  - Embedded a live `SubViewport` orbital backdrop (`DeepSpaceSkyShader`, sunlit Voronoi planetoid with shadowed dust ring, spinning `belt_station.glb` `CentrifugeDrum`, and foreground player outfitted high-poly ship) behind translucent chamfered Expanse Glass cards (`Campaign`, `Sandbox`, `Skirmish`, `Multiplayer`, `Drydock 2.0`, `HOTAS 2.0`, `Replay Studio`, `Settings`).
- **Interactive Drydock 2.0 & HOTAS Wizard 2.0 (`cockpit/menu/drydock_hangar.gd`, `cockpit/menu/hotas_wizard.gd`):**
  - Added mouse drag-to-orbit & scroll-zoom on the high-poly 3D turntable, 5 hardpoint camera presets + module-hover camera focus (`overview`, `rail`, `pdc`, `propellant`, `drive`), and live comparative Δv / TWR / IR signature bars against hull baseline; upgraded `HotasWizard` with top+side Dual-VKB vector schematics, live button illumination LEDs, and a live-filterable keybind reference table.
- **Onboarding Pills & Replay Studio 2.0 (`cockpit/instruments.gd`, `cockpit/helm.gd`, `cockpit/replay_theatre.gd`, `cockpit/flight_view.gd`):**
  - Added animated contextual keycap + VKB callout pills synchronized to `tutorial_01` stage progress (togglable via `onboarding_tips`), plus `CHASE` / `TARGET` / `TACTICAL` / `TORPEDO` camera presets (`REPLAY_TACTICAL`, `REPLAY_TORPEDO` in `flight_view.gd`), color-coded event-pinned timeline bookmarks (`RAIL`, `RAIL HIT`, `TORP`, `HAIL`, `BREACH`, `LATCH`, `KILL` + `< EVT` / `EVT >` jump buttons), and `[H]` clean HUD-hide Photo Mode.

## 2. Acceptance Matrix
| Gate | Observed Proof (`2bec346`) |
|---|---|
| End-to-end UI, replay & Vulkan multi-res proof | `test_s34_frontend_and_replay_theatre.py`, `test_cockpit.gd` PASS (`0` `SCRIPT ERROR`s), and 5 Vulkan Forward+ RTX 3060 captures (`s42_menu_3d_backdrop_1080p.png`, `s42_drydock_2_0_rail_focus_1080p.png`, `s41_hud_v2_tactile_cic_1080p.png`, `s41_cic_decks_cutaway_760p.png`, `s42_replay_studio_2_0_1080p.png`) visually verified zero overlaps and zero shader errors. |
| Full clean-commit Phase 9 regression gate | `make flight-test` (`145` OK), all 7 native smoke suites PASS (`clean_worktree: true`, `headless_matched: true`, `reconnect_verified: true`), and `1920×1080 HIGH` GPU bench reached **`177.1 FPS`** (`4.394 ms` GPU). |
