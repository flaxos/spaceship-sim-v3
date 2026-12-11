# Sprint 22 · Internal Compartment Layer, Vacuum Decompression & G-Juice (`ADR-026`)

Status: **APPROVED V1.0 PLAN — NOT YET IMPLEMENTED (`ADR-026`; introduces Layer 2 ship-internal compartment integrity, blast doors, combat vacuum depressurization vs spall/overpressure damage, internal leak/fire triage, and high-G physiological Juice endurance).**

## 1. Outcome & Scope
Make surviving combat and punishing multi-G maneuvers a tactical whole-ship choice rather than passive component subtraction:

- **Internal Compartment Graph (`flight_lab/compartments.py`, `flight_lab/hulls/*.json`, `flight_lab/simulation.py`, `flight_lab/fleet.py`):**
  1. Per-hull deck layout (`bridge`, `ops_deck`, `engineering`, `magazine`, `drive_bay`, `cargo_bay`) with live `pressure_kpa` (`0..101.3`), `temp_k`, `fire_level`, `breach_rate`, `hatch_sealed`, and assigned internal Damage Control crew/drones (`dc_team`).
  2. Combat decompression protocol (`vent <deck|all>`, `pressurize <deck>`, `hatch <id> open|seal`, `dc_send <deck>`): venting before action extinguishes oxygen fires and eliminates explosive overpressure spall bonus on kinetic hits, at the cost of vac-suit heat buildup / slower repairs and muffled vac audio.
  3. Coolant/plasma leaks and fires inside a compartment continuously heat/degrade adjacent `SubsystemSet` nodes until vented or sealed and patched by `dc_team`.
- **High-G Crash Couches & "Juice" (`flight_lab/systems.py`, `cockpit/engineering_panel.gd`, `cockpit/instruments.gd`):**
  1. Add `inject_juice` action (Helm/Ops/ShipOS `juice`) raising effective `max_safe_g` (`1.5x -> 2.4x`) to stay conscious during hard 3G evasive burns, while accumulating `stim_load` requiring recovery window and mild post-burn blackout risk if abused.
- **UI & ShipOS (`cockpit/engineering_panel.gd`, `cockpit/shipos.py`):**
  - Deck Schematic sub-tab inside `EngineeringPanel` showing compartment pressure/fire/breach + hatch toggles, HUD atmo/vac/juice indicator pill, and matching ShipOS backup commands.

## 2. Acceptance Matrix
| Gate | Required Proof |
|---|---|
| Spall differential, fire suffocation, G-juice & replay | Unit tests prove pressurized vs vented railgun overpressure differential, rapid fire extinguishment on `vent`, `dc_team` repair convergence, G-juice sustained `2.5G` burn + stim recovery, and deterministic `replay()` / Wire `v=3` snapshot parity. |
| Cockpit Deck UI & regression suite | `test_cockpit.gd` verifies Deck Schematic controls & atmo/juice HUD pills (`0` `SCRIPT ERROR`s); all existing unit & native smoke suites pass. |
