# Sprint 42 · Live 3D Orbiting Menu, Interactive Drydock 2.0, Onboarding Callouts & Replay Studio 2.0 (`ADR-046`)

Status: **APPROVED V2.0 PLAN — NOT YET IMPLEMENTED (`ADR-046`; puts a live 3D Tycho Drydock orbit backdrop behind frosted-glass title cards, adds mouse drag-orbit/hardpoint zoom & Δv/TWR bars to Drydock, contextual keycap/HOTAS pills to `tutorial_01`, and camera presets + event pins + HUD-hide photo mode to `ReplayTheatre`).**

## 1. Outcome & Scope
- **Live 3D Backdrop Title Menu (`cockpit/menu/main_menu.gd`):**
  - Render the player's outfitted high-poly ship station-keeping outside the spinning *Tycho* centrifuge station over a sunlit planetoid under ACES lighting behind translucent Expanse Glass cards (`Campaign Act/Mission`, `Sandbox`, `Skirmish`, `Multiplayer`).
- **Interactive Drydock 2.0 & HOTAS Wizard 2.0 (`drydock_hangar.gd`, `hotas_wizard.gd`):**
  - Add smooth drag-to-orbit & scroll-zoom on the high-poly 3D turntable, camera zoom focus onto hovered hardpoints (`rail`, `PDC`, `aux_tank`, `jammer_pod`), and live comparative Δv / TWR / IR signature bars; upgrade `HotasWizard` with top/side Dual-VKB vector schematics, live button illumination, and filterable keybind table.
- **Onboarding & Replay Studio 2.0 (`replay_theatre.gd`):**
  - Add animated contextual keycap/stick callout pills synchronized to `tutorial_01` stage progress, plus `CHASE` / `TARGET` / `TACTICAL` / `TORPEDO` camera presets, event-pinned timeline bookmarks (`RAIL HIT`, `HAIL`, `KILL`), and `[H]` clean HUD-hide photo mode.

## 2. Acceptance Matrix
| Gate | Required Proof |
|---|---|
| End-to-end UI & replay verification | `test_s34_frontend_and_replay_theatre.py` + `test_cockpit.gd` + Vulkan `760p`/`1080p`/`1440p` captures verify crisp frosted glass over live 3D backdrop, Drydock drag-orbit, and Replay Studio camera presets with `0` `SCRIPT ERROR`s. |
