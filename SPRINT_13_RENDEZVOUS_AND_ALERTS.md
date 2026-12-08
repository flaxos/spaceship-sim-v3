# Sprint 13 · Hill Orbital Rendezvous/Docking, Decoy Sensor Spoofing & Cockpit Alerts / Systems HUD

Status: **IMPLEMENTED LOCALLY (`7d0e2b4`; Horizon Stage 5 · Clohessy-Wiltshire / Hill orbital rendezvous & docking compensation (`g_rel`) inside `GOTO_TARGET` / `DOCK_ALIGN`, active decoy countermeasure sensor track spoofing (`COARSE` + uncertainty bloom), HUD unacked alert strip, live subsystem health pills, orbital surface altitude / low-altitude sink caution, and `[I]` `DOCK_ALIGN` + `[;]` / `ShipOSPanel` alert acknowledgment per [DECISIONS.md](DECISIONS.md) `ADR-017` & [HORIZON_ARCHITECTURE.md](HORIZON_ARCHITECTURE.md); human UAT / HOTAS / Astra contract review pending).**

## 1. Outcome & Scope
Close the remaining orbital docking/rendezvous accuracy, sensor warfare, and cockpit situational-awareness gaps purely within authoritative Python + GDScript without changing the NDJSON wire schema or adding external dependencies:
- **Hill / Orbital Rendezvous & Docking (`flight_lab/assist.py`):**
  1. Compute target-frame differential gravity `g_rel`: inside an active `GravitySource` SOI, check whether `target_state` is itself in orbital motion (`norm(t_vel) >= 0.45 * v_circ(t_pos)`). For orbiting stations/vessels (`ceres_orbit_hub`, `escort_wingman`, `raider_corsair`), feed ONLY tidal differential gravity `g_rel = g(ship) - g(target)` into `GOTO_TARGET` / `DOCK_ALIGN` burn, brake, and close-range RCS hold instead of blasting against full body gravity. For inertially fixed beacons/berths inside an SOI (`ceres_relay`), retain full `g_rel = g(ship)` gravity compensation; keep flat-patch (`mu == 0`) trajectories bit-for-bit identical.
- **Active Decoy Countermeasure Track Spoofing (`flight_lab/sensors.py`, `flight_lab/fleet.py`, `flight_lab/simulation.py`):**
  1. Pass active `world.countermeasures` into `SensorSuite.update(...)` cleanly across all `refresh_tracks` call sites.
  2. When a non-nav-aid target deploys an active decoy flare (`owner_ship == cid` within `700 m` of contact `cid`), degrade its track lock (`LOCKED -> COARSE`, `uncertainty_m >= 75.0 m`, `velocity_mps` jitter `>= 8.0 m/s`), realistically stalling automated `ENGAGE_AUTHORIZED` bursts (`coarse_lock_hold`) until flares burn out (`ttl = 120` = `2 s` for NPC flares).
- **Cockpit HUD Alerts, Subsystem Health Pills, Orbit Altitude & Dock Align (`cockpit/instruments.gd`, `cockpit/shipos_panel.gd`, `cockpit/helm.gd`):**
  1. Bind `[I]` (`KEY_I`) on Helm to engage `DOCK_ALIGN` on the active selected target, and `[;]` (`KEY_SEMICOLON`) to acknowledge all unacked alerts (`alert_ack` `"all"`).
  2. Add an unread Alert counter banner and `[ACK ALL]` button (`"ack all"`) to `ShipOSPanel`.
  3. Add an HUD Unread Alert Strip (`[!] SEVERITY · text  [;] ACK`), compact 7-node Subsystem Health indicator bar (`DA DB RC RD SN PD CS`), Euler Attitude (`HDG / PIT / ROL`), and `BODY_ORBIT` / SOI surface altitude (`ALT`) + `"LOW ALT · SINK"` caution in `cockpit/instruments.gd`.

## 2. Acceptance Matrix

| Gate | Required Proof (`make flight-test` + `test_cockpit.gd` + full smoke suite) |
|---|---|
| Hill orbital rendezvous & docking | `tests/test_rendezvous_and_decoys.py` proves `GOTO_TARGET` & `DOCK_ALIGN` rendezvous into the corridor (`<= 5 m`, `corridor_ok`) onto orbiting `ceres_orbit_hub` without radial gravity waste, while static beacon transit compensates `g_vec` and flat-patch parity holds. |
| Decoy sensor spoofing & tactical loop | `tests/test_rendezvous_and_decoys.py` proves `owner_ship == cid` active flares drop `lock_quality` to `COARSE` with `uncertainty_m >= 75.0`, pause `ENGAGE_AUTHORIZED` with `coarse_lock_hold`, and restore `LOCKED` after `ttl` expires cleanly. |
| Cockpit alerts, subsystems & `[I]`/`[;]` | `cockpit/tests/test_cockpit.gd` proves `ShipOSPanel` unread alert counter + `ACK ALL` submit, and `instruments.gd` redraws unacked alerts, subsystem health pills, low-altitude warning, and `DOCK_ALIGN` corridor HUD cleanly. |
| Regression & parity gates | `make flight-test`, `test_cockpit.gd`, `flight-smoke`, `crew-smoke`, `scenario-smoke`, `expanse-smoke` (including `orbital_skirmish_01` with live CM spoofing), `bridge-smoke`, `sector-smoke`, and `fleet-smoke` all pass on clean committed `main`. |
| Deferred human/hardware/Astra gates | Human `orbital_skirmish_01` orbital docking & interactive Cockpit UAT, `--nl-endpoint` UAT, graphical `--approach`, physical HOTAS, and independent Astra review remain **NOT RUN / PENDING** in [TEST_EVIDENCE.md](TEST_EVIDENCE.md). |
