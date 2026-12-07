# Sprint 4 · Make it feel finished (Polish, Resilience & Onboarding)

Status: **PROPOSED PLAN (not authorized for implementation until Sprint 3 exits).**

## 1. Entry prerequisites
- Sprint 3 verified with passing `make crew-smoke` plus both solo and two-human completions of `last_berth_01` in [TEST_EVIDENCE.md](TEST_EVIDENCE.md).

## 2. Player-visible outcome
A cold-start player opens the cockpit with zero prior coaching and completes a 5-minute guided first flight (`tutorial_01`), understands every HUD vector and limit cue, feels crisp propulsion audio and input curves, and finishes a 10–15 minute *Last Berth* mission. When a simulated `HUD_BUS` fault blanks the graphical overlay mid-flight, they diagnose and survive using **ShipOS** alone; if a physical HOTAS USB cable drops mid-burn, thrust cuts safely and either keyboard or replugged hardware recovers seamlessly in-flight.

**Out of scope for Sprint 4:** second/third mission content (`Sprint 5`), combat/tactical seat (`Sprint 5`), multi-ship networking (`Horizon`), or full external 3D asset overhaul (`Horizon`).

## 3. Architecture & build order

### Step 1 · HUD hierarchy, docking sight & cockpit framing (`cockpit/instruments.gd`, `cockpit/flight_view.gd`)
1. **Clean visual priority:**
   - Keep the central canopy aperture free of clutter; push secondary diagnostics to corner cards and add an explicit **HUD Declutter (`H` or panel toggle)** mode (full / tactical / minimal) so pilots can sight close-range beacons cleanly.
   - Add a dedicated **Terminal Docking Alignment Sight** inside `<= 150 m` showing lateral collar offset crosshairs, axial closing bar, and roll tick relative to the berth collar.
   - Keep every dynamic status banner answering *"What changed? Why? What next?"* in consistent SI units (`m`, `m/s`, `N`, `kg`, `K`, `MW`).
2. **Restrained visual & audio feedback:**
   - Synthesized / lightweight procedural or local WAV audio channels in Godot (no giant binary asset dumps): continuous main-drive thrust tone modulated by `delivered` (and distinct strained rattle when `thermal_derate` applies), crisp short RCS thruster puffs synced to `rcs_delivered_n`, reactor/coolant hum, latch mechanical clunk, and tiered caution/warning chimes.
   - Subtle, purely visual camera shake / G-lean tied ONLY to authoritative `delivered` thrust and collar contact — never feeding smoothed visual transforms back into Python or altering `camera.quaternion` sight alignment abruptly.

### Step 2 · Input curve ergonomics, keyboard accessibility & HOTAS hot-plug (`cockpit/pilot_input.gd`, `cockpit/calibration_panel.gd`)
1. **In-cockpit device & curve calibration:**
   - Visual calibration drawer inside `cockpit/` displaying live raw axes, deadzone band, response curve (`exponent` / `S-curve`), inversion toggle, center capture, and throttle idle/full endpoints, saving directly to a validated JSON profile (`--device-profile`).
   - Full keyboard navigation (`Tab` / arrow keys / hotkeys) across all Engineering controls, ShipOS terminal, calibration drawer, and mission restart/exit menus — zero mouse dependency during flight.
2. **USB hot-unplug & mid-flight replug recovery:**
   - On joypad disconnect (`Input.joy_connection_changed`) while `device_active`: immediately zero local demand, emit `cut` (`"HOTAS unplugged"`), fall back safely to keyboard-available cut state without locking out keyboard re-arm.
   - On replug of a matching device name/ID: re-bind cleanly, require neutral throttle/axes + deliberate `F2` / neutral re-arm before live thrust returns (`Input.get_joy_axis` checked against non-neutral stuck startup spikes!).

### Step 3 · Real HUD-Out failure & ShipOS emergency recovery (`flight_lab/systems.py`, `cockpit/shipos_panel.gd`)
Prove `GDD.md`'s ShipOS requirement end-to-end (no faked mockup):

1. **Authoritative `hud_bus_online` state:**
   - Model `hud_bus` as a real electrical sub-bus controlled by Engineering / scenario fault triggers (`hud_trip` fault or breaker drop).
   - When `hud_bus_online == False`, the graphical HUD overlay (`_sight`, `_drive_panel`, `_motion_panel`) blanks to a clean power-loss state — while the **emergency backup ShipOS terminal** stays powered (`emergency_bus`) and interactive!
2. **Recovery loop:**
   - Player opens ShipOS (`~` / `F1`), runs `status` / `alerts` to read raw range/speed/fault (`HUD_BUS TRIPPED`), executes `brake` / `hold` or `breaker reset hud_bus` (or Engineering resets it on their station), restoring the main cockpit HUD cleanly.

### Step 4 · 5-minute cold-start onboarding (`tutorial_01`) & trace-replay tooling
1. **Interactive `tutorial_01` scenario (`~5 min`):**
   - Stepwise non-blocking instructor prompts driven by authoritative snapshot milestones (`claimed -> armed -> lateral RCS cancel -> main burn -> flip 180 -> brake -> assist demo -> Space cut -> finish`), teaching only the rules that actually run in the full game.
2. **Playtest & replay diagnostics (`flight_lab/replay.py`):**
   - Add `python3 -m flight_lab.replay --summary <server.jsonl>` printing timeline of seat claims, cuts, faults, thermal peaks, fuel curve, and arrival metrics for rapid post-playtest triage (`saw / felt / blocked`, capped at top 3 issues per build).

## 4. Proposed entrypoints & exit gates

- **Planned entrypoints:**
  - `make flight-test` & `make flight-smoke` (adds scripted `HUD_BUS` blackout -> ShipOS recovery -> HUD restore, plus simulated joypad disconnect/reconnect recovery).
  - `make cockpit SCENARIO=tutorial_01` (5-min onboarding) and `make cockpit SCENARIO=last_berth_01` (10–15 min pressure mission).

| Gate | Required verification |
|---|---|
| Uncoached 5-minute onboarding | One independent/first-time tester completes `tutorial_01` within ~5 minutes without verbal coaching; log top `<= 3` friction items. |
| 10–15 minute full mission | Human pilot (and/or 2-player crew) completes `last_berth_01` cleanly with audio/visual/HUD polish active. |
| Hardest-handoff replay | Recorded trace replays the hardest known multi-seat handoff + reconnect sequence identically at 30/120 FPS. |
| Physical HOTAS hot-unplug drill | On `flax-lab`, unplug USB stick/throttle mid-burn -> verify immediate cutoff -> recover on keyboard or replugged HOTAS without restart. |
| HUD-out ShipOS recovery | Trigger `hud_bus` fault mid-flight -> verify HUD blanks while ShipOS remains authoritative -> complete hold/brake and restore HUD. |
