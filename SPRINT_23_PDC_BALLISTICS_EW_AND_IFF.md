# Sprint 23 · Ballistic Rotary PDCs, Layered EW, Transponders & Comms Delay (`ADR-027`)

Status: **APPROVED V1.0 PLAN — NOT YET IMPLEMENTED (`ADR-027`; upgrades PD point defense to physically simulated rotary tracer streams with hull firing arcs, splits countermeasures into thermal flares vs EM jammer pods + IFF transponders, and adds sectorcomms light-delay/occlusion).**

## 1. Outcome & Scope
Transform combat range and sensor deception from discrete cooldowns into kinetic geometry and electronic warfare:

- **Physical Ballistic PDCs & Firing Arcs (`flight_lab/subsystems.py`, `flight_lab/simulation.py`, `flight_lab/ai.py`):**
  1. Replace instant cooldown torpedo interception with turret slew limits (`angular_rate_deg_s`), hull-defined mounting arcs (blind cones blocked by own hull!), tracer streams, flak spread, and PDC ammo magazine draw.
  2. Support `pdc_mode` (`HOLD | INTERCEPT | STRAFE | BOTH`), enabling devastating close-range (`< 1.5 km`) hull/radiator shredding against unarmored craft and forcing tactical ship **roll** maneuvers to keep surviving PDC domes rotated toward incoming salvos.
- **Layered Electronic Warfare & IFF Transponders (`flight_lab/sensors.py`, `flight_lab/fleet.py`):**
  1. Separate expendable **Thermal Chaff/Flare** bundles from active **EM/IR Jammer Pods** (drains bus MW and elevates own emissions while inflating hostile lock `uncertainty_m`).
  2. Add **IFF Transponder (`DARK | MERCHANT | COALITION | CUSTOM`)**: deceives passive patrol classification until active LIDAR `PING`, visual ID range, or thrust-curve signature unmasks the hull.
- **Optional Sector Comms Light-Delay / Relay Occlusion:** Distance-scaled message delay + planetoid radio blackout queueing remote chat and C2 packets cleanly with visible ETA timer (`--comms-delay` / sector difficulty toggle).

## 2. Acceptance Matrix
| Gate | Required Proof |
|---|---|
| PDC arcs, EM jamming, IFF unmasking & delay determinism | Unit tests prove PDC hull blind-zone miss -> roll exposure intercept, EM jammer track bloat vs reactor bus cost, transponder deception -> `sensor_ping` unmask, and deterministic `replay()` under comms delay. |
| HUD/Ops UI & full smoke parity | `OpsPanel` exposes `pdc_mode`, Jammer toggle, and Transponder state; `test_cockpit.gd`, `make flight-test`, and all smoke suites pass cleanly. |
