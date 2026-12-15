# Sprint 79 — Hands-On Solo Combat Hotkeys, Dual-VKB Weapons Map & Compact Weapons Hotbar

**Status:** Complete (Automated, 15/15 Godot, Live RTX 3060 `knife_fight_01` Proof & 3 Regression Smokes Passed; Human UAT & Physical Dual-VKB Open)  
**ADR:** `ADR-073`  
**Branch:** `antigravity/sprint-79-combat-hotkeys-hotas` (branched from clean `main` @ `9e287f4`)  
**Scope Guard:** Single checkout `~/games/spaceship-sim-v3`. Preserve all Wire v=3 protocol keys, scenario IDs, multi-crew seat ownership rules, and `sector_sandbox_v2` idle snapshot `<= 15,000 B`.

---

## Problem Statement

1. **Clumsy Solo Combat Controls:** During high-tempo engagements (`knife_fight_01`, `encounter_01`, campaign duels), pilots have to open the `F7` Ops drawer mid-maneuver to designate fire-control locks, launch staggered ripple salvos, adjust salvo size (`×1..×4`), fire manual 40mm PDC bursts, cycle targeted subsystems, or prioritize incoming torpedoes.
2. **Missing Dual-VKB HOTAS Weapon Button Bindings:** `cockpit/pilot_input.gd` maps Dual-VKB axes (`roll`, `pitch`, `yaw`, `forward`, `left`, `up`, `throttle`), but has no structured joystick button bindings (`trigger`, `pickle`, `lock`, `pdc_burst`, `cm`, `subsys`, `cut`) or live button state readout for `HotasWizard` LEDs.
3. **No At-a-Glance Solo Keycap Feedback:** Pilots maneuvering with `WASD`/Arrows/HOTAS have no compact bottom-edge combat strip showing which key triggers which weapon, current salvo ripple size, lock state, and targeted subsystem.

---

## Deliverables

### 1. Decoupled Combat Hotkey Resolver (`cockpit/combat_hotkeys.gd`) & `helm.gd` Integration
- Conflict-free solo keyboard combat bindings (preserving all existing flight, assist, docking, and panel keys):
  - `LMB` *(empty 3D viewport click only — guarded against UI hover/focus/menus)* / `P` / `RShift` → **Fire Fixed/Gimbal Railgun** (`fire`)
  - `2` → **Designate Fire-Control Lock** on selected hostile target (`ops:designate`); `Shift+2` → **Drop Lock** (`ops:clear_lock`)
  - `3` / `MMB` *(3D space)* → **Launch Ripple Salvo** (`ops:launch_salvo` with active `salvo_count` `1..4`)
  - `4` → **Cycle Salvo Size** (`1 → 2 → 3 → 4 → 1`, synced with `OpsPanel`)
  - `5` → **Manual 40mm PDC Burst** (`ops:pdc_burst` on priority threat)
  - `6` → **Pop Countermeasure** (`ops:launch_countermeasure`)
  - `7` → **Cycle Target Subsystem** (`auto → drive_a → reactor → pd_turret → sensors → radiators → auto`, emits `ops:target_subsystem`)
  - `8` → **Cycle Incoming Threat Priority** (`ops:pdc_priority` across active incoming `threats[]`)
  - `Shift+Tab` → **Previous Target** (complementing `Tab` next target)
- **Strict Multi-Crew Authority Guard (`ADR-073`):**
  - Railgun requires `"helm"` seat + `armed == true`.
  - Ops weapon hotkeys (`2`..`8`, `MMB`) require `"ops"` seat (automatically held in Solo mode; denied cleanly with non-intrusive toast `"Claim Ops station first (F7)"` in Multi-Crew mode if another crewmate holds Ops — never bypassing server authority).
  - UI click guard ensures clicking any visible Control panel, button, LineEdit, holotable, or open overlay (`MainMenu`, `LobbyPanel`, `HotasWizard`, `SettingsPanel`) NEVER triggers `LMB`/`MMB` weapons!

### 2. Dual-VKB HOTAS Combat Button Map (`cockpit/pilot_input.gd` & `cockpit/menu/hotas_wizard.gd`)
- Add `COMBAT_BUTTONS` (`trigger`, `pickle`, `lock`, `pdc_burst`, `cm`, `subsys`, `cut`) to `PilotInput` with default Dual-VKB Gladiator (Right) + Omni-Throttle (Left) button indices saved cleanly in `hotas_profile.json` (100% backward-compatible with existing axis-only profiles).
- Add edge-triggered `poll_button_events()` + live `button_states()` dictionary (mockable via `_joy_provider` for deterministic headless testing!).
- Wire live `button_states()` into `HotasWizard`'s `_VkbSchematic` LEDs (`TRG`, `PKL`, `HAT`, `CUT`) and update `KEYBIND_ROWS` with the exact new hands-on solo hotkeys while preserving `filter_bindings("railgun") == 1`.

### 3. Compact Solo Weapons Hotbar Strip (`cockpit/instruments.gd`)
- Render a compact, non-overlapping bottom-edge **Weapons Hotbar Strip** (`hud_rects["weapons_hotbar"]`) in `FULL` and `TACTICAL` declutter modes on combat-capable hulls (hidden in `MINIMAL`, when HUD bus is offline, or on unarmed training ships like `shakedown_00` / `tutorial_01` / `salvage_job_01`!).
- Shows 6 crisp telemetry pills with live keycap badges, ammo/state coloring, and active-flash pulse when triggered:
  - `[LMB/P] RAIL <ammo>` (emerald when boresight aligned)
  - `[2] LOCK <state>` (`IDLE` / `ACQ %` / `SOLID` / `BROKEN`)
  - `[3/4] SALVO ×<n> (<ammo>)`
  - `[5] PDC <ammo>` (crimson pulse when threats inbound)
  - `[6] CM <ammo>`
  - `[7] AIM <subsys>` (`AUTO` / `DRIVE A` / `REACTOR` / `PDC` / `SENSORS` / `RAD`)
- Strictly clears bottom dashboard, `threat_tti_strip`, `weapon_status_pill`, `compass_tape`, `contact_detail`, and `helm_nav`/`helm_plot` panels across `1280×760` and `1920×1080` at both `1.00×` and `1.45×` text scale!

---

## Exit Gate

- [x] Full Python suite (`python3 -m unittest discover -s tests`) passes 100% (`277/277` OK in `145.385 s`, incl. `tests/test_s79_combat_hotkeys_and_roadmap.py`).
- [x] All 15 headless Godot suites pass 100% (incl. `cockpit/tests/test_s79_combat_hotkeys_hotas.gd`, `38/38` checks PASS with zero script errors).
- [x] Live RTX 3060 `Vulkan Forward+` proof (`tools/combat_hotkeys_proof.py`) passes on `knife_fight_01` driving lock, ripple salvo (`×3`), manual 40mm PDC burst, countermeasures, and `drive_a` subsystem targeting purely via direct hotkeys with `F7` Ops CLOSED; all 4 PNGs (`1280×760` `1.00×`/`1.45×`, `1920×1080`, `6-LED HotasWizard`) visually inspected with zero overlap/clipping.
- [x] Regression smokes (`make web-smoke`, `make expanse-smoke`, `make scenario-smoke`) pass (`3/3`).
- [x] `ROADMAP.md`, `DECISIONS.md`, and `TEST_EVIDENCE.md` updated cleanly (Human UAT & Physical Dual-VKB remain explicitly open).
