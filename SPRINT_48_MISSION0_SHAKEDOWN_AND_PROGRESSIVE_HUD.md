# Sprint 48 — Mission 0: *Ship Shakedown* (`shakedown_00`) Engine & Progressive HUD Tiers (`ADR-052`)

**Phase:** 11 (Mission 0 Onboarding, Contextual HUD, 3D CIC & Ship-Class Bridges)  
**Contract:** `ADR-052` in [DECISIONS.md](DECISIONS.md) · Design Direction: `MISSION_0_UX_CIC_BRIDGE_MASTER_DESIGN.md`  
**Status:** Implemented and verified locally (Python `165/165`, `test_cockpit.gd`, all 7 native Godot smoke suites, 13-client `web-smoke`, RTX 3060 `HIGH` GPU bench & live Vulkan visual audit); Human UAT (`UAT-SHK-01`, `UAT-FLT-06`), Physical Dual-VKB HOTAS, and independent Astra review remain `NOT RUN / PENDING`.

---

## 1. Goal & Scope

Deliver **Mission 0 — *Ship Shakedown* (`shakedown_00`)** as an authoritative 12-gate spacecraft commissioning sequence at *Ceres Drydock Ring-04* (`corvette_escort`, `ssv_shakedown`), coupled with progressive HUD tier disclosure (`TIER 0 → TIER 5`) so a brand-new player never sees an overwhelming instrument wall at cold startup, while experienced players and all non-shakedown scenarios retain unrestricted `TIER 5` cockpit access.

## 2. Architecture & Deliverables

### 2.1 Authoritative Python 12-Gate Certification State Machine (`flight_lab/shakedown.py`)
- **`ShakedownDirector` (`SHAKEDOWN_GATES`, `M0.1`–`M0.12`):**
  - `M0.1` (`TIER 0`): Cold-ship helm claim, neutral interlock verification, and arming (`HELM:OK · NEUTRAL:OK · ARM:OK`).
  - `M0.2` (`TIER 1`): Optics calibration acknowledgement (`ack_cal` or `>= 5°` nose slew; auto-passes in `VETERAN`).
  - `M0.3` (`TIER 1`): Pitch/Yaw/Roll attitude slew (`>= 20°`), raw `SAS OFF` coast (`>= 1.5 s`), and `SAS ON` rate damping (`omega <= 0.03 rad/s` for `>= 1.0 s`).
  - `M0.4` (`TIER 2`): Pure 6-DOF RCS station-keeping translation (`>= 8 m` displacement at zero main drive) and velocity nulling (`<= 0.35 m/s` for `>= 1.5 s`).
  - `M0.5` (`TIER 3`): Main Epstein drive acceleration (`>= 28 m/s`) followed by zero-fuel Newtonian coast (`>= 4.0 s`).
  - `M0.6` (`TIER 3`): Heading vs. velocity decoupling (`>= 35°` nose-to-prograde separation while coasting `>= 2.5 s`).
  - `M0.7` (`TIER 3`): Tail-first retrograde flip-and-burn (`retro_err <= 8°` sustained burn `>= 1.5 s`) and controlled stop inside `150 m` (`<= 1.2 m/s`) of `nav_buoy_alpha`, with explicit **`OVERSHOOT_RECOVERY`** sub-state and guidance if the player flies past the buoy.
  - `M0.8` (`TIER 4`): Target acquisition and relative-velocity match (`<= 180 m`, `v_rel <= 2.0 m/s`) on moving `buoy_beta`.
  - `M0.9` (`TIER 4`): Thermal load & radiator cooling cycle (`>= 365 K` peak -> `<= 345 K` stabilized for `>= 1.0 s` with radiators deployed and zero thermal trip).
  - `M0.10` (`TIER 4`): Active sensor / LIDAR ping lock on low-emission `drift_03` (`emission = 0.25`, `BEARING_ONLY` in passive mode beyond `1575 m`) followed by restoring `PASSIVE` EMCON.
  - `M0.11` (`TIER 4`): Precision docking approach and real `HARD_LATCH` capture at `drydock_collar_02`.
  - `M0.12` (`TIER 5`): Commissioning HUD bus blackout (`hud_bus_online = False`, automatic collar release + gentle residual drift), ShipOS emergency recovery (`hud on` or `breaker hud reset`), re-arm/stabilization (`<= 0.8 m/s` for `>= 1.5 s`) -> `sim.finished = True`, `sim.outcome = "CERTIFIED"`.
- **Reactive Coaching Telemetry (`coaching`):** Emits live plain-English anomaly prompts driven strictly by simulation telemetry (`STICK_NOT_NEUTRAL`, `UNDAMPED_SPIN`, `USE_RCS_ONLY`, `CUT_TO_COAST`, `OFF_AXIS_BURN`, `OFF_RETRO_BURN`, `OVERSHOOT_RECOVERY`, `THERMAL_TRIP`, `COOL_DRIVE`, `TRAFFIC_CPA`, `FAST_DOCK_APPROACH`, `HUD_BLACKOUT_HINT`, `REARM_AFTER_FAULT`).
- **Experience Modes & Non-Destructive Controls:** `CADET` (progressive `TIER 0..5`), `QUALIFIED` (full `TIER 5` HUD unlocked immediately while keeping certification gates active), and `VETERAN` (full `TIER 5` + auto-skip calibration). Supports `skip_gate`, `replay_gate`, `ack_cal`, `set_mode`, and `hud_reset` via Wire `v=2`/`v=3` (`type: "shakedown"`) and ShipOS (`shakedown <skip|replay|cal|mode>`, `hud <on|reset>`).
- **Zero Overhead & Replay Integrity:** `snap["shakedown"]` is only emitted when `world.shakedown is not None` (`0` bytes added to `sector_sandbox_v2`, `tutorial_01`, and all existing scenarios), and full `export_state()` / `restore_state()` persists across `Simulation.export_checkpoint()` / `from_checkpoint()` and `flight_lab.replay`.

### 2.2 Declarative Manifest & Schema (`flight_lab/scenarios/`)
- Added `flight_lab/scenarios/manifests/shakedown_00.json` (`corvette_escort`, `drydock_collar_02`, `nav_buoy_alpha`, moving `buoy_beta`, yard traffic `tug_12`, cold passive salvage `drift_03`, objective `ship_shakedown`).
- Extended `flight_lab/scenarios/schema.py` (`VALID_OBJECTIVES` includes `"ship_shakedown"`, validating `berth`, `berth_id`, and `target_id`).
- Preserved `tutorial_01` intact alongside `shakedown_00` in `MainMenu` (`SKIRMISH_LIST`, defaulting `shakedown_00` hull to `corvette_escort`).

### 2.3 Progressive HUD Tiers & Certification Strip (`cockpit/instruments.gd`, `cockpit/helm.gd`)
- **`_hud_tier()` Disclosure (`TIER 0..5`):**
  - `TIER 0`: Uncluttered viewport + minimal center focus dot + `CONTROL INPUT` + subtle `LOCK / PENDING · UNLOCKS AT M0.5 (TIER 3)` chamfered chassis silhouettes for `MAIN DRIVE` and `BEACON APPROACH`.
  - `TIER 1`: Unlocks Compass Tape, `NOSE` reticle, Pitch/Roll Horizon Ladder, and left-wing `HelmNavPanel` (`Navball`).
  - `TIER 2`: Unlocks Cyan Prograde `○` vector and `30 Hz` `OrientationGhostPiP` (which automatically docks in the open top-right rail while `HelmPlotPanel` is still locked at `TIER 2–3`!).
  - `TIER 3`: Unlocks Left/Right Radial Throttle & Thermal Arcs, Coral Red Retrograde `⊗` + Emerald Lock Ring, Tail-First Braking Banner, Vertical Braking-Margin Ladder, Beacon marker, Trajectory/Course overlays, and live `MAIN DRIVE` + `BEACON APPROACH` panels.
  - `TIER 4`: Unlocks Sensor Tracks & Bearing-Only triangles, Target CPA Card, Subsystem/Atmo/EW pills, `DockingScope`, right-wing `HelmPlotPanel`, and `[HOLO]` Fullscreen 3D CIC Holotable.
  - `TIER 5` (default for all non-shakedown scenarios and `QUALIFIED`/`VETERAN`): Unlocks Fixed Railgun Boresight Counter (`FIXED RAIL 0° GMB`) and full unrestricted HUD.
- **Top Shakedown Certification Strip & Controls:** Compact 12-badge stepper (`M0.1`–`M0.12`), progress bar, live gate detail, auto-switched Keyboard vs. VKB HOTAS action prompt, clickable `[ACK OPTICS CAL]` / `[SKIP GATE]` / `[REPLAY GATE]` / `[MODE: CADET|QUALIFIED|VETERAN]` pill bar (`y = 164`), and Reactive Coaching Toast (`y = 192`).
- **Visual Audit Fixes:** Live RTX 3060 `Vulkan Forward+` inspection caught two real overlaps before sign-off and fixed both: (1) gated `DockingScope` visibility to `tier >= 4` so the center sightline stays completely unobstructed at `TIER 0–3`, and (2) suppressed the redundant top-right `_local.action` line during `shakedown` so it never collides with `[SAFE] [CUT]` on `_cic_dock`.

## 3. Verification Summary

Detailed exact-commit proof is logged in [TEST_EVIDENCE.md](TEST_EVIDENCE.md):
- **Automated Python (`make flight-test`):** `165/165` passing, including `tests/test_s48_shakedown.py` (full 12-gate deterministic real-physics playthrough `M0.1`–`M0.12` with deliberate `M0.7` overshoot recovery, thermal cycle, LIDAR EMCON, `HARD_LATCH` docking, and ShipOS HUD blackout recovery -> `CERTIFIED`; skip/replay/mode/checkpoint/Wire `v=3` delta + `flight_lab.replay` parity; zero overhead on non-shakedown scenarios).
- **Godot Headless (`test_cockpit.gd`):** All native reference checks passed, covering progressive `TIER 0..5` draw states, non-shakedown `TIER 5` default, and `MainMenu` `shakedown_00` registration.
- **Native Godot Smokes & 13-Client Web Smoke:** All 7 native smoke suites (`flight`, `crew`, `scenario`, `expanse`, `bridge`, `sector`, `fleet`) + 13-client `web-smoke` passed with `30/120 FPS` replay parity.
- **RTX 3060 GPU Benchmark & Visual Audit:** `1920×1080` `Vulkan Forward+ HIGH` GPU benchmark passed well above the `120 FPS` floor; visually audited live `shakedown_00` `TIER 0` and `TIER 3` captures with zero pixel overlaps.
- **Open / Pending:** Human cold-start UAT (`UAT-SHK-01`, `UAT-FLT-06`), physical Dual-VKB HOTAS verification, and independent Astra review (`NOT RUN / PENDING`).
