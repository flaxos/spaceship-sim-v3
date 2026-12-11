# Sprint 23 · Ballistic Rotary PDCs, Layered EW, Transponders & Comms Delay (`ADR-027`)

Status: **CLEAN-COMMIT VERIFIED ON `1475769` (`ADR-027`; `make flight-test` `103` tests, `test_cockpit.gd`, all 7 native smoke suites & RTX 3060 Vulkan visual inspection pass; physical Dual-VKB plug-in, human playtest UAT, live Antigravity SDK UAT & independent Astra review remain open).**

## 1. Outcome & Scope
Transform combat range and sensor deception from discrete cooldowns into kinetic geometry and electronic warfare:

- **Physical Ballistic PDCs & Firing Arcs (`flight_lab/pdc.py`, `flight_lab/policy.py`, `flight_lab/fleet.py`, `flight_lab/simulation.py`):**
  1. Replaced instant cooldown torpedo interception with turret slew limits (`240 deg/s`, `8°` fire cone), hull mounting normals (`1`-dome dorsal `(0, 0, +1)` with `-0.15` cos limit exposing a genuine ventral blind cone until rolling, `2`-dome dorsal/ventral on `corvette_escort` degrading to dorsal-only when `pd_turret` is `DEGRADED`), visual intercept tracers (`pdc_tracer`), and PDC magazine/capacitor draw.
  2. Added `set_pdc_mode` (`HOLD | INTERCEPT | STRAFE | BOTH`), enabling close-range (`<= 1500 m`) ballistic `pdc_round` strafe bursts with deterministic micro-flak spread (`0.14` damage to `target_subsystem` / `radiators`) and requiring hull roll maneuvers when incoming salvos approach an uncovered blind arc.
- **Layered Electronic Warfare & IFF Transponders (`flight_lab/systems.py`, `flight_lab/sensors.py`, `flight_lab/fleet.py`):**
  1. Separated expendable Thermal Chaff/Flare bundles from active **EM/IR Jammer Pods** (`set_jammer`, `1.2 MW` reactor bus draw when active, `+18 kW` IR signature & `>= 2.1` emission spike, forcing hostile tracks to `COARSE` with `jammed=True` and bloated `uncertainty_m` beyond `2.5 km` LIDAR lock).
  2. Added **IFF Transponder (`DARK | MERCHANT | COALITION | CUSTOM`)** (`set_iff`): conceals hostility on passive sensors and deceives distant (`> 1200 m`, quiet emission `< 1.65`) NPC patrols until active `sensor_ping`, `< 1200 m` close ID, high-G torch plume, active jammer, or weapons fire (`iff_compromised`) unmasks the contact (`classification: SPOOFED_HOSTILE`).
- **Optional Sector Comms Light-Delay / Relay Occlusion (`flight_lab/simulation.py`, `flight_lab/server.py`, `flight_lab/host.py`, `flight_lab/launch.py`, `flight_lab/replay.py`):**
  - `--comms-delay` / `Simulation(..., comms_delay=True)` queues remote `chat`/`relay_chat` and `fleet_order` C2 packets by physical range (`max(12, round(dist / comms_scale_mps * 60))` ticks) and holds delivery across planetoid radio blackouts (`occluded=True`) with visible `pending_comms` ETA counters, continuous checkpoint round-trip parity, and exact `flight_lab.replay` trace parity.
- **Cockpit UI & Crew Commands (`cockpit/ops_panel.gd`, `cockpit/flight_view.gd`, `cockpit/instruments.gd`, `cockpit/shipos_panel.gd`, `flight_lab/shipos.py`, `flight_lab/nl_bridge.py`, `tools/agy_crew_agent.py`):**
  - Compact EW control row (`PDC:`, `JAM:`, `IFF:`) and `[JAM]` / `[SPOOF!]` / `[MRCH]` track tags inside `OpsPanel` (`720×424`), amber PDC tracer VFX (`pdc_strafe`) in `FlightView`, compact EW/Comms HUD status pill in `instruments.gd`, `TX Q` readout in `ShipOSPanel`, and ShipOS / `nl_bridge` / AI crewmate `pdc` / `jammer` / `iff` parity.

## 2. Acceptance Matrix
| Gate | Required Proof |
|---|---|
| PDC arcs, EM jamming, IFF unmasking & delay determinism | Unit tests prove PDC hull blind-zone miss -> roll exposure intercept, EM jammer track bloat vs reactor bus cost, transponder deception -> `sensor_ping` unmask, and deterministic `replay()` under comms delay. |
| HUD/Ops UI & full smoke parity | `OpsPanel` exposes `pdc_mode`, Jammer toggle, and Transponder state; `test_cockpit.gd`, `make flight-test`, and all smoke suites pass cleanly. |
