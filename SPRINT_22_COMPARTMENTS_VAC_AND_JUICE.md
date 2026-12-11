# Sprint 22 · Internal Compartment Layer, Vacuum Decompression & G-Juice (`ADR-026`)

Status: **CLEAN-COMMIT VERIFIED ON `e5bf5b4` (`ADR-026`; `make flight-test` `98` tests, `test_cockpit.gd`, all 7 native smoke suites & RTX 3060 Vulkan visual inspection pass; physical Dual-VKB plug-in, human playtest UAT, live Antigravity SDK UAT & independent Astra review remain open).**

## 1. Outcome & Scope
Make surviving combat and punishing multi-G maneuvers a tactical whole-ship choice rather than passive component subtraction:

- **Internal Compartment Graph (`flight_lab/compartments.py`, `flight_lab/fleet.py`, `flight_lab/simulation.py`, `flight_lab/sector.py`):**
  1. Per-ship 6-deck topology (`bridge`, `ops_deck`, `magazine`, `engineering`, `drive_bay`, `cargo_bay`) with live `pressure_kpa` (`0..101.3`), `o2_pct`, `temp_k`, `fire_level`, `breach_rate`, `coolant_leak`, `hatch_sealed`, `vent_open`/`pressurizing`, and mobile Damage Control crew (`dc_team`).
  2. Combat decompression protocol (`vent <deck|all>`, `pressurize <deck|all>`, `hatch <deck|all> <seal|open>`, `dc <deck|none>`): pressurized kinetic hits (`> 15 kPa`) inflict `+0.22` overpressure spall damage, fire ignition, and breaches; combat vacuum (`<= 15 kPa`) extinguishes oxygen fires (`-0.65/s`) and eliminates spall/fire on hits at the cost of `0.60x` DC repair speed and `0.70x` engineering `field_patch` speed when Engineering is evacuated. Sealed bulkhead hatches isolate adjacent compartments against pressure bleed.
  3. Unattended fires slowly degrade mapped subsystems and add reactor thermal waste load until vented or extinguished by `dc_team`; docked `repair` service clears all compartment breaches/fires/leaks and restores `101.3 kPa`.
- **High-G Crash Couches & "Juice" (`flight_lab/systems.py`, `flight_lab/stations.py`, `cockpit/helm_nav_panel.gd`):**
  1. `inject_juice` action (`3` doses per sortie, available to any held station in multi-crew or solo mode, ShipOS `juice` / Helm `JCE` / Engineering `INJECT JUICE`) raises `effective_max_safe_g()` (`1.75x`, e.g. `1.50G -> 2.625G`) for `240` ticks (`4.0 s` active combat window at 60 Hz) while adding `+0.36` `stim_load` per injection (`>= 0.99` rapid stacking triggers stim overdose G-LOC until metabolized `<= 0.65`). Refilled on docked `repair`.
- **UI & ShipOS (`cockpit/engineering_panel.gd`, `cockpit/helm_nav_panel.gd`, `cockpit/instruments.gd`, `flight_lab/shipos.py`, `flight_lab/nl_bridge.py`, `tools/agy_crew_agent.py`):**
  - `[SYSTEMS]` / `[DECKS & DC]` sub-tab switcher inside `EngineeringPanel` showing all 6 deck cards (`VENT/PRESS`, `SEAL/OPEN`, `SEND DC/RECALL`, ship-wide `VENT ALL (COMBAT VAC)` / `PRESS ALL`, and `INJECT JUICE`), `JCE` crash-couch trigger on `HelmNavPanel`, HUD atmo/vacuum/juice indicator pill in `instruments.gd`, and full ShipOS / `nl_bridge` / `agy_crew_agent` / Wire `v=3` parity.

## 2. Acceptance Matrix
| Gate | Required Proof |
|---|---|
| Spall differential, fire suffocation, G-juice & replay | Unit tests prove pressurized vs vented railgun overpressure differential, rapid fire extinguishment on `vent`, `dc_team` repair convergence, G-juice sustained `2.5G` burn + stim recovery, and deterministic `replay()` / Wire `v=3` snapshot parity. |
| Cockpit Deck UI & regression suite | `test_cockpit.gd` verifies Deck Schematic controls & atmo/juice HUD pills (`0` `SCRIPT ERROR`s); all existing unit & native smoke suites pass. |
