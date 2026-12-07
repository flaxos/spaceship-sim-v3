# Sprint 2 · The ship helps (Assist, Coupled Systems & ShipOS)

Status: **PROPOSED PLAN (not authorized for implementation until Sprint 1 exits and ADR-002, ADR-003, ADR-004, ADR-005 are signed).**

## 1. Entry prerequisites
- Sprint 1 clean commit with [TEST_EVIDENCE.md](TEST_EVIDENCE.md) closing timed approach, human keyboard UAT, and Sprint 0 baseline disposition.
- Decisions ratified in [DECISIONS.md](DECISIONS.md):
  - `ADR-002`: arrival zone thresholds (`25 m`, `< 0.5 m/s`, `180` ticks or updated values).
  - `ADR-003`: mass-depleting propellant + power bus + drive thermal derating law.
  - `ADR-004`: manual takeover rule while assist is active.
  - `ADR-005`: wire `v=2` extension and ShipOS command surface.

## 2. Player-visible outcome
Start `flight_lab_02` in the same Godot cockpit. A pilot can fly manually, or open a short plan to the beacon (`GOTO`, `HOLD`, `BRAKE`), see exactly what phase the ship computer is executing (`ALIGN -> BURN -> COAST -> FLIP -> BRAKE -> HOLD`), and watch **real coupled power, thermal, and propellant limits** constrain actual thrust. If the main drive overheats or a reactor cap changes mid-transit, `available` thrust visibly derates with an explicit reason (`THERMAL DERATE`, `POWER LIMITED`), letting a pilot either wait for cooling, adjust throttle, or take over manually on stick/keyboard (`Space` always hard-cuts within one tick). Pressing the ShipOS key opens the compact in-world terminal running on the exact same command/authority path as the HUD.

**Out of scope for Sprint 2:** two-human seats (`Sprint 3`), physical docking latch (`Sprint 3`), tactical combat (`Sprint 5`), LLM phrasing integration (`Horizon`), new UI frameworks, or browser clients.

## 3. Architecture & build order

### Step 1 · Coupled propulsion, mass, power, and thermal core (`flight_lab/systems.py`, `flight_lab/engine.py`)
Salvage validated behavioral patterns from V2 `hybrid/systems/propulsion_system.py` and `tests/systems/test_propulsion_refactor.py` without V2's implicit tick order or debug bypasses:

1. **Dynamic mass & propellant conservation:**
   - Replace Sprint 1's fixed `1,000 kg` / effort-seconds fixture (`flight_lab_01`) for `flight_lab_02` (while keeping `flight_lab_01` selectable as a regression fixture!).
   - Track `dry_mass_kg` (`850.0`), `main_fuel_kg` (`120.0`), `rcs_fuel_kg` (`30.0`), giving `1,000.0 kg` initial wet mass.
   - Main drive exhaust velocity `v_e` and RCS `v_e_rcs` set deterministic burn rate `dm = (F_delivered * dt) / v_e` (zero when cut or delivered force is zero; partial final tick scaled cleanly before integration).
   - Integrate `a = R(q) * F / current_mass` using start-of-step mass or exact constant-thrust impulse check documented in `SIM_CONTRACT.md` updates.
2. **Power bus & thermal loop:**
   - Single authoritative bus: `reactor_max_mw`, `reactor_cap` (`0..1`), `avionics_mw`, `drive_draw_mw` (proportional to requested/delivered main drive), `rcs_draw_mw`. Available power ceiling clamps `power_available`.
   - Drive thermal node: `drive_temp_k`, ambient/radiator dissipation `radiator_kw`, heat load proportional to `delivered^2` (punishing continuous 100% burns more than 50% sustained burns!).
   - Above `T_warn_k`, `thermal_available` ramps down deterministically; at `T_trip_k`, thermal lockout latches `thermal_trip` (`available = 0.0`) until `drive_temp_k <= T_reset_k` and neutral reset/re-arm.
3. **Tick order (fixed `60 Hz`, single pass):**
   - `disconnects -> backlog/expiry -> pilot/shipos command arbitration -> assist planner/controller -> power & thermal availability -> propellant clamp -> motion integration -> debits -> finish/dwell -> revision & snapshot`.
   - `snapshot()` remains pure (`reads twice == identical`).

### Step 2 · Deterministic Flight-Assist controller (`flight_lab/assist.py`)
Close V2 `#204/#205/#225` by construction:

1. **Same authority, same limits:**
   - Assist activates **only** when the seat is claimed, `armed == True`, and a valid order (`hold_attitude`, `kill_velocity`, `goto_beacon`, `brake`) is accepted.
   - Assist outputs `(throttle, translation, rate)` into the exact same power/thermal/propellant clamp and integrator as manual pilot commands — never directly writing `velocity` or `position`.
2. **Legible plan state in every snapshot:**
   - `assist_mode`, `plan_id` (monotonic per order), `target_id`, `assist_phase` (`IDLE | ALIGN | BURN | COAST | FLIP | BRAKE | HOLD | COMPLETE | FAULTED`), `eta_s`, `est_fuel_kg`, `fault_reason`.
   - Deterministic phase controller uses real current `mass(t)` and `available` drive cap so a thermal derate stretches braking distance and triggers an early flip/re-burn or explicit `insufficient_fuel` / `thermal_trip` fault rather than crashing silently!
3. **Interruptibility & takeover (per `ADR-004`):**
   - `Space` (`cut`): unconditionally aborts assist (`fault_reason = "cut"`), zeroes outputs at that boundary, latches cut, requires neutral re-arm.
   - Manual stick/key input past takeover guard: aborts assist (`abort_reason = "manual_takeover"`), transfers clean `MANUAL` control immediately without re-arming or fighting pilot axes.
   - Loss of link, focus loss, backlog, or wall/tick expiry aborts assist and latches cut identically to manual flight.

### Step 3 · Wire `v=2` & ShipOS unified command path (`flight_lab/wire.py`, `flight_lab/shipos.py`)
1. **Strict `v=2` framing (`ADR-005`):**
   - Keep `v=1` checks intact for regression tests or migrate cleanly to `VERSION = 2` across client/server with strict unknown-field, NaN, and duplicate-key rejection.
   - Client packets add `assist` (`order`, `target_id`, `params`), `abort_assist`, and `shipos` (`line`: bounded ASCII/UTF-8 command <= 256 chars, parsed identically by Python).
   - Server snapshots add `mass_kg`, `main_fuel_kg`, `rcs_fuel_kg`, `bus_load_mw`, `bus_cap_mw`, `drive_temp_k`, `thermal_limit`, `assist_mode`, `plan_id`, `assist_phase`, `target_id`, `eta_s`, `alerts`, and `shipos_reply` events correlated by `seq`.
2. **ShipOS command parser & CLI (`flight_lab/shipos.py`, `flight_lab/shipos_cli.py`):**
   - Single Python parser validates `help`, `status`, `alerts`, `ack <id>`, `claim`, `release`, `arm`, `cut`, `hold`, `brake`, `goto <target>`, `abort`, `cap <0..1>` (for fault testing).
   - `shipos_cli.py` connects over `127.0.0.1:<port>` as a normal client (or headless smoke client) using the exact `v=2` session protocol — proving ShipOS cannot bypass seat claim, neutral barrier, or cut rules.

### Step 4 · Thin Godot HUD & ShipOS terminal drawer (`cockpit/`)
1. **Helm HUD additions (`instruments.gd`, `helm.gd`):**
   - Compact **Systems Strip** on `MAIN DRIVE` / `MOTION`: `TEMP K` bar with warn/trip markers, `BUS %` cap indicator, `FUEL kg` + `dV m/s` estimate, explicit limit badge (`THERMAL DERATE`, `THERMAL TRIP`, `POWER CAP`).
   - **Assist Strip**: active plan (`GOTO approach_beacon · BRAKE · ETA 42s`), quick-order keys (`G` goto / `H` hold / `B` brake / `X` abort assist — all echoed via server `ack`), clear takeover banner when manual input interrupts assist.
2. **ShipOS terminal drawer (`cockpit/shipos_panel.gd`):**
   - Toggled via `` ` `` / `F1` without obscuring `NOSE` reticle unless expanded; focuses text command line when open, preserves `Space` as global emergency hard cut!
   - Displays command history, server-returned `ack` reason/denial, and live alert log.

## 4. Proposed entrypoints & acceptance matrix

- **Planned entrypoints:**
  - `make flight-test`: Python analytic suites (`test_flight.py`, `test_systems.py`, `test_assist.py`, `test_shipos.py`, `test_wire.py`, `test_replay.py`).
  - `make flight-smoke` & `make flight-smoke ARGS="--approach --graphical"`: Sprint 1 regressions + Sprint 2 assist/takeover/thermal/ShipOS smoke + 30/120 FPS replay parity.
  - `make cockpit FIXTURE=flight_lab_02` and `python3 -m flight_lab.shipos_cli --port <port>`.

| Gate | Required verification (before Sprint 2 exits) |
|---|---|
| Coupled physics & conservation | Exact mass depletion `m(t)`, `F/m(t)` integration check, thermal heat/cool curve, soft derate & hard trip/cooldown, zero propellant burn during cut/coast/trip. |
| Assist completeness & faults | `GOTO` reaches `flight_lab_02` finish envelope deterministically; scripted `target_lost`, `insufficient_fuel`, and `thermal_trip` emit explicit fault reasons (`#204/#205/#225` prevented). |
| Manual takeover & cut priority | Same-tick `Space` cut vs `assist` yields `cut` (`0 N`, `armed=False`); manual axis deflection transitions cleanly to `MANUAL` within 1 tick without fighting input. |
| ShipOS authority parity | Observer `shipos` denied (`unowned`); `shipos` `goto`/`brake`/`cut` matches GUI behavior and updates HUD identically; `shipos` works when HUD widgets are toggled off. |
| 30/120 FPS & latency parity | Recorded assist + thermal derate + takeover trace replays within `SIM_CONTRACT.md` tolerances headless and attached at 30/120 FPS (`key->display p95 <= 150 ms`, `step_p99 < 8 ms`). |
| Human UAT | Novice launches `flight_lab_02`, runs `GOTO`, explains current phase (`BURN`/`COAST`/`BRAKE`), intentionally interrupts into manual braking, observes thermal derating, and finishes via ShipOS or HUD. |
