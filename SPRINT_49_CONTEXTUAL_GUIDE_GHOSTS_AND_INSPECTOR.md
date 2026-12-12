# Sprint 49 — Contextual Spotlight Overlay, 3D Ghost Trajectories & Live `[?]` Instrument Inspector (`ADR-053`)

**Phase:** 11 (Mission 0 Onboarding, Contextual HUD, 3D CIC & Ship-Class Bridges)  
**Contract:** `ADR-053` in [DECISIONS.md](DECISIONS.md) · Design Direction: `MISSION_0_UX_CIC_BRIDGE_MASTER_DESIGN.md`  
**Status:** Implemented and verified locally (Python `167/167`, `test_cockpit.gd`, all 7 native Godot smoke suites, 13-client `web-smoke`, RTX 3060 `HIGH` & `ULTRA` GPU benchmarks, and live Vulkan visual audit); Human UAT (`UAT-CTX-04`, `UAT-SHK-01`), Physical Dual-VKB HOTAS, and independent Astra review remain `NOT RUN / PENDING`.

---

## 1. Goal & Scope

Close the biggest UAT comprehension gap—players not immediately knowing *what* an instrument is, *what it measures*, *why it matters right now*, *what action to take*, *how to verify it worked*, and *what happens if they get it wrong*—without ever occluding the center `42%` flight sightline or intruding on experienced pilots.

## 2. Architecture & Deliverables

### 2.1 6-Question Chamfered Contextual Spotlight Overlay (`cockpit/contextual_guide.gd`)
- **Non-Occluding Flank Placement:** Dynamically anchors the chamfered Expanse Glass Spotlight Card in the clear lower-right or lower-left flank outside the center `42%` sightline corridor (verified zero overlap with the center `20%` boresight reticle across `1280×760`, `1920×1080`, `2560×1440`, and `3840×2160`).
- **6-Question Structure & Live Device-Aware Swapping:** Answers `WHAT`, `MEASURES`, `WHY`, `DO (KB / HOTAS)` (auto-switching live between keyboard and VKB stick prompts via `pilot_input.gd`), and `CHECK` (emerald confirmation condition), plus an expandable **`+ PHYSICS [ALT+F1]`** drawer exposing `IF WRONG` and real Newtonian equations (`GATE_PHYSICS` for all 12 gates `M0.1`–`M0.12`) populated with live telemetry values (`d_stop_m`, `brake_margin_m`, `prograde_err_deg`, `drive_temp_k`, `ir_signature_kw`, `dock_metrics`).
- **Animated Callout Leader Arrows, Spotlight Corners & Turn Chevrons:** Connects the card cleanly to the active gate's target instrument with a pulsing chamfered elbow leader, frames the target instrument with subtle corner brackets, and hugs the outer `NOSE` reticle with directional turn chevrons (`FLIP 180° TO ⊗`, `YAW >35° OFF ○`, `SLEW NOSE`) cleanly above the radial arcs.
- **Experience Mode & Mute Discipline:** Full spotlight overlay renders in `CADET` mode only; `QUALIFIED` hides the spotlight card while keeping reactive coaching; `VETERAN` and `HIDE [ALT+H]` / `[HINTS: OFF]` suppress `100%` of Mission 0 tutorial chrome while keeping `[?]` Inspector reachable on demand.

### 2.2 Live On-Demand `[?]` Instrument Inspector (`cockpit/instrument_inspector.gd`)
- **Available Everywhere (All Missions & Modes):** Toggled anytime via **`?` (`Shift + /`)** or clicking **`[?]`** on `_cic_dock` (zero keybinding collision with Ops torpedo `KEY_SLASH` without Shift, `KEY_F1` ShipOS, or `KEY_H` `HOLD_ATTITUDE`).
- **12 Clickable Instrument Hotspots (Tier-Aware):** Highlights every visible instrument across the cockpit (`nose_reticle`, `prograde_retro`, `braking_ladder`, `compass_tape`, `navball`, `orientation_pip`, `holotable`, `main_drive`, `beacon_approach`, `control_input`, `dock_scope`, `cic_dock`), opening a live 6-question explanation card + live snapshot telemetry + physics equation without leaving or interrupting the mission.

### 2.3 Lazy-Allocated 3D Ghost Trajectories & Attitude Rings (`cockpit/flight_view.gd`)
- **Zero-Cost Outside Mission 0 `CADET`:** Lazily allocates lightweight unshaded `ImmediateMesh` + `TorusMesh` nodes only when `shakedown` is active in `CADET` mode on `M0.3`, `M0.4`, `M0.6`, or `M0.7` (`0` extra scene nodes or GPU cost on non-shakedown scenarios, `QUALIFIED`, `VETERAN`, or muted hints):
  - `M0.3`: Cyan 3D attitude slew arc + `22°` target ring.
  - `M0.4`: Dotted cyan 6-DOF RCS translation rail + `10 m` hold ring.
  - `M0.6`: Bright cyan inertial velocity ray + amber nose-vs-velocity decoupling arc + velocity ring.
  - `M0.7`: Dotted cyan-to-amber braking curve toward Python `stop_point_m` + Coral-Red (turning Emerald on `retro_locked`) 180° retrograde flip ring.

### 2.4 Optional Chief Flight Engineer Radio Briefing Cues (`cockpit/sound_engine.gd`, `cockpit/menu/settings_panel.gd`)
- Added persisted `instructor_audio_mode` (`VOICE+TEXT`, `TEXT ONLY`, `MINIMAL BEEP`) in `SettingsPanel`.
- Synthesizes zero-dependency PCM16 radio squelch + terse dual-tone aerospace cadence cues (`gate_open`, `gate_certified`, `coach_caution`, `retro_lock`, `beep`) routed through the `SuitAndRadio` audio bus, triggered cleanly on gate transitions, certifications, coaching anomalies, and emerald retrograde lock snaps in `cockpit/helm.gd`.

## 3. Verification Summary

Detailed exact-commit proof is logged in [TEST_EVIDENCE.md](TEST_EVIDENCE.md):
- **Automated Python (`make flight-test`):** `167/167` passing, including `tests/test_s49_contextual_guide_and_inspector.py` (all 12 `GATE_PHYSICS` & `CATALOG` entries, zero fallback/system fonts, safe non-conflicting hotkeys, `FlightView` ghost hooks, and `SoundEngine`/`SettingsPanel` modes).
- **Godot Headless (`test_cockpit.gd`):** All native reference checks passed, verifying zero center-`20%` reticle overlap across `1280×760`–`3840×2160`, live `KEYBOARD ↔ HOTAS` prompt swap, expandable Physics Drawer, `CADET`/`VETERAN`/mute gating, 3D ghost activation across `M0.3`/`M0.4`/`M0.6`/`M0.7` vs hidden in `VETERAN`/non-shakedown, all 12 `[?]` inspector hotspots, and all 3 radio audio modes.
- **Native Godot Smokes & 13-Client Web Smoke:** All 7 native smoke suites (`flight`, `crew`, `scenario`, `expanse`, `bridge`, `sector`, `fleet`) + 13-client `web-smoke` passed with `30/120 FPS` replay parity.
- **RTX 3060 GPU Benchmark & Visual Audit:** Passed both `HIGH` (`>= 120 FPS`) and `ULTRA` (`>= 90 FPS`, `102.7 FPS` even under `210–780 MHz` PowerMizer idle clocks); visually audited live `s49_spotlight_and_3d_ghost.png` and `s49_live_inspector_mode.png` with zero overlaps after polishing chevron label clearance, `M0.7` spotlight bounds, and tier-aware inspector hotspots.
- **Open / Pending:** Human cold-start UAT (`UAT-CTX-04`, `UAT-SHK-01`), physical Dual-VKB HOTAS verification, and independent Astra review (`NOT RUN / PENDING`).
