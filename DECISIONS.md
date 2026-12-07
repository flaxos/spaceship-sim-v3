# Architecture Decision Records (DECISIONS)

Tracks cross-sprint rules and architectural choices. **Accepted** decisions govern the active codebase; **Proposed** decisions require Flax's review (with Astra xhigh contract review) before the dependent sprint starts.

| ID | Sprint | Status | Title & decision summary |
|---|---|---|---|
| ADR-000 | S0/S1 | **Accepted** | Authoritative 60 Hz Python simulation (`flight_lab`), thin Godot 4.4 GL Compatibility client (`cockpit`), NDJSON loopback TCP v1, `C(x,y,z) = (-y,z,-x)` boundary conversion, 20 Hz + urgent snapshots, 50 ms delayed slerp, 250 ms stale freeze. |
| ADR-001 | S1 | **Accepted** | Synthetic manual-flight fixture `flight_lab_01`: fixed `1,000 kg` mass, `1,000 N` main drive with `120 s` reserve, `100 N` RCS with `60 s` reserve, kinematic `pi/6 rad/s` rotation costing neither reserve. |
| ADR-002 | S1 Exit | **Proposed (provisional active)** | Confirm or tune provisional arrival thresholds (`25 m` radius, `< 0.5 m/s` relative speed, `180` consecutive ticks dwell) after human keyboard UAT on `make cockpit`. |
| ADR-003 | S2 | **Implemented locally (pending UAT / Astra review)** | Coupled mass, propellant, power, and thermal law (`flight_lab_02`). |
| ADR-004 | S2 | **Implemented locally (pending UAT / Astra review)** | Flight-assist manual takeover and interruption semantics. |
| ADR-005 | S2 | **Implemented locally (pending UAT / Astra review)** | Wire protocol `v=2` extension and ShipOS terminal adapter path. |
| ADR-006 | S3 | **Implemented locally (pending UAT / Astra review)** | Multi-seat network security boundary and Engineering client form factor. |
| ADR-007 | S5 | **Implemented locally (pending UAT / Astra review)** | Sensor uncertainty and Command Policy combat/defense abstraction. |

---

## ADR-002 · Arrival threshold calibration (Sprint 1 exit gate)
- **Status:** Proposed (provisional values active in `flight_lab/engine.py`).
- **Context:** `flight_lab_01` currently defines finish as `distance <= 25 m` and `speed < 0.5 m/s` for `180` ticks (`3 s`). Timed automated tests finish cleanly (`2.04 m`, `0.017 m/s`), but human manual braking on keyboard/HOTAS has not yet been playtested.
- **Decision needed:** After human UAT, Flax confirms `(25 m, 0.5 m/s, 180 ticks)` or tunes them before Sprint 2's `GOTO_APPROACH` controller targets the same envelope.

## ADR-003 · Propellant mass coupling, power bus, and drive thermal model (Sprint 2)
- **Status:** Proposed (required before Sprint 2 code).
- **Context:** Sprint 1 intentionally froze mass at `1,000 kg` using abstract effort-seconds. Sprint 2 introduces real stakes where Engineering/Helm margins matter (`GDD.md`: *"A hot drive underperforms; ... Preserve 3D inertia, mass ... finite resources, power/thermal budgets"*).
- **Options:**
  1. **Real mass-depleting propellant (`kg`) + Isp + thermal/power coupling (Recommended):**
     - `mass(t) = dry_mass_kg + main_fuel_kg(t) + rcs_fuel_kg(t)` (e.g., `850 kg` dry + `120 kg` drive + `30 kg` RCS = `1,000 kg` wet at launch so early handling matches `flight_lab_01`, while late-mission dry mass increases acceleration `F/m(t)`!).
     - Fuel burn `dm/dt = delivered_thrust_n / v_exhaust`, zero when cut or zero-delivered.
     - Reactor/bus cap clamps `power_available_frac`; drive temperature `T` heats with `delivered^2` (or `delivered`) and cools via active/passive radiator flux, applying a deterministic soft derating ramp above `T_warn` and hard thermal trip at `T_trip`.
  2. **Fixed mass with separate fuel kg + thermal cap:** Simpler integration tests, but hides rocket mass-ratio feel (`Tsiolkovsky` acceleration change as tanks empty).
- **Impact:** Affects `SIM_CONTRACT.md`, `flight_lab/engine.py`, snapshot schema, and `assist` burn/braking predictions (assist must account for `m(t)` or re-integrate!).

## ADR-004 · Manual takeover semantics while flight assist is active (Sprint 2)
- **Status:** Proposed (Flax decision required per `INPUT_AND_ASSIST.md` line 34).
- **Context:** When an assisted transit (`GOTO`, `HOLD`, `BRAKE`) is active and the pilot touches controls, the transition must be unambiguous, safe against accidental micro-jitter, and identical in authority rules to manual flight.
- **Options:**
  1. **Axis Override -> Manual + Dedicated `Space` Hard Cut (Recommended):**
     - `Space` **always** cancels assist, latches `cut`, zeroes all outputs on that tick, and requires neutral re-arm.
     - Pressing any manual rotation/RCS/throttle key, or moving a calibrated HOTAS axis past a deliberate takeover deadzone (e.g. `> 12%` deflection or throttle delta `> 5%` held for `2` ticks), immediately exits assist to `MANUAL` with a visible `"MANUAL TAKEOVER"` event/tone — never fighting the pilot.
  2. **Explicit Mode Button Only (`Space` cuts; sticks ignored during assist):** Prevents accidental bump overrides, but violates instinctive *"grab the stick to take over"* cockpit feel.
- **Impact:** Governs `flight_lab/pilot.py`, `cockpit/pilot_input.gd`, and `SPRINT_02` takeover acceptance tests.

## ADR-005 · Wire protocol `v=2` & ShipOS command path (Sprint 2)
- **Status:** Proposed.
- **Context:** Wire `v=1` validates exact field sets (`ENVELOPE_FIELDS | DEMAND_FIELDS`), rejecting unknown fields (`unknown_fields`). Adding assist orders, ShipOS typed commands, and power/thermal telemetry requires evolving the wire cleanly without breaking strict validation.
- **Options:**
  1. **Explicit `v=2` strict schema + unified `command` / `order` types (Recommended):** Keep `v=1` strictness philosophy (reject unknown fields, non-finite floats, duplicate keys), bump `VERSION = 2` for Sprint 2+, add explicit request types (`assist`, `abort_assist`, `shipos`, and in S3 `power_set`, `handoff`) and expanded typed snapshot fields. Keep an internal `ShipOS` parser in Python so **both** the Godot terminal drawer and a headless CLI/test client share the exact parser, help text, and authority errors.
  2. **Optional extension dict in `v=1`:** Weakens strict boundary validation.
- **Impact:** `flight_lab/wire.py`, `cockpit/local_link.gd`, and all smoke harnesses.

## ADR-006 · Multi-seat networking boundary & second station client (Sprint 3)
- **Status:** Proposed.
- **Context:** Sprint 3 puts two real people (`Helm` and `Engineering`) on one ship. Loopback-only (`127.0.0.1`) suffices for single-machine split tests, whereas two physical devices on a home LAN need an explicit host listener without violating the "no unauthenticated public listener" guardrail.
- **Decision points:**
  1. Keep `127.0.0.1` default; allow `--bind <lan-ip>` **only** when `--join-token <secret>` (or auto-generated one-time local token printed to host stdout, never logged in committed files) is supplied, verified on a `hello`/`auth` handshake before seat claims.
  2. Ship the `Engineering` station first as a Godot `Control` scene (`make station ROLE=engineering` or cockpit tab), keeping the same protocol clean enough to evaluate a lightweight browser client later **only** if two-device testing shows Godot binary friction for friends.

## ADR-007 · Sensor degradation & Command Policy abstraction (Sprint 5)
- **Status:** Proposed.
- **Context:** `GDD.md` requires failed sensors to actually change what a station knows, and tactical orders (`"defend us"`, `"engage that contact"`) to run through deterministic policies with visible authorization, rather than arcade manual turrets or omniscient radar.
- **Decision points:** Define emission signatures (drive thermal plume + active radar ping), track confidence decay when sensors are damaged/unpowered, and limit Sprint 5 combat to deterministic policy engagement (PD bursts / countermeasure / guided intercept envelope) so `Helm + Engineering + Ops` remain cohesive.
