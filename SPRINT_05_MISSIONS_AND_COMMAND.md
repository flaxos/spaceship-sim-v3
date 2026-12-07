# Sprint 5 · More actual game (Missions, Sensors & Command Policy)

Status: **PROPOSED PLAN (not authorized for implementation until Sprint 4 exits).**

## 1. Entry prerequisites
- Sprint 4 signed off with cold-start 5-minute onboarding UAT, 10–15 minute *Last Berth* mission, HUD-out ShipOS recovery, and physical HOTAS unplug/replug evidence in [TEST_EVIDENCE.md](TEST_EVIDENCE.md).

## 2. Player-visible outcome
Three distinct missions run on the exact same ship simulation, stations, and rules:
1. **Dock under pressure (`last_berth_01`):** Sprint 3 baseline.
2. **Time-sensitive Rescue / Inspection (`rescue_01`):** Intercept a drifting/tumbling stranded vessel, match relative velocity and rotation within a proximity inspection/tether envelope before its beacon/life-support clock expires, then manage remaining propellant and heat.
3. **Stylized Fictional Encounter (`encounter_01`):** Navigate a contested zone introducing **sensors & emissions**, deterministic **Command Policy** (`"track"`, `"evade"`, `"defend us"`, `"engage"`), and a third crew seat (**`Ops / Tactical`**). Playable solo (via policies and seat switching) or with up to 3 humans (`Helm + Engineering + Ops`) producing meaningfully different tactical outcomes.

Also adds data-driven scenario manifests, camera inspection options, and a clean single-host offline/LAN runner.

**Out of scope for Sprint 5:** multi-ship fleet battles (`Horizon`), orbital planetary gravity wells (`Horizon`), external LLM integration (`Horizon`), or cloud matchmaking (`Horizon`).

## 3. Architecture & build order

### Step 1 · Declarative scenario engine & strict schema (`flight_lab/scenarios/`)
Close V2 `#397` permanently by validating every ship/mission manifest at startup:

1. **JSON scenario schema (`schema_v1`):**
   - Declares `scenario_id`, `seed`, `ships[]` (initial pose, velocity, `q`, angular rate, hull config, initial faults/reserves), `beacons[]`, `berths[]`, `fault_schedule[]`, `objectives[]`, and `debrief_rules`.
   - Zero arbitrary Python code per mission; `flight_lab_01`, `flight_lab_02`, `tutorial_01`, `last_berth_01`, `rescue_01`, and `encounter_01` all validate and load through one loader.
   - Schema validator rejects missing required systems (e.g., an encounter referencing countermeasures on a hull lacking a dispenser) before tick 0!

### Step 2 · Moving/tumbling targets & Mission 2 `rescue_01`
1. **Dynamic multi-entity kinematics:**
   - Extend `Engine` from one ship + static `BEACON` to a deterministic entity list updated on the same fixed `60 Hz` tick (`beacon_velocity_mps` and rotating/tumbling target `q` already fit the existing snapshot model!).
2. **`rescue_01` gameplay loop:**
   - Stranded hull drifts at nonzero velocity with slow tumble; mission clock ticks down on stranded hull's power/O2 timer.
   - Helm & Engineering balance high-burn intercept (building drive heat!) vs propellant reserve needed to brake, match drift, hold inside the `30 m` inspection/tether corridor for `10 s`, and stabilize.

### Step 3 · Sensors, emissions & Command Policy (`flight_lab/sensors.py`, `flight_lab/policy.py`, `ADR-007`)
1. **Honest sensor truth vs display tracks (`GDD.md`):**
   - Ships emit thermal plume (proportional to active drive thrust + radiator dump) and optional active radar ping (increases detection range while revealing own position!).
   - Damaged/unpowered sensors drop track update rate, widen range/velocity uncertainty error bounds, or lose lock (`track_state: LOCKED | COARSE | LOST`). Stations read **sensor tracks**, never raw ground-truth enemy states.
2. **Third seat: `ops` (`Ops / Tactical`) + Command Policy engine:**
   - `ops` owns sensor mode (`PASSIVE | ACTIVE`), target designation, countermeasures/point-defense (`PD`) allocation, and **Command Policy** selection (`SILENT_COAST`, `TRACK_AND_WARN`, `EVADE_INCOMING`, `DEFEND_POINT`, `ENGAGE_AUTHORIZED`).
   - Typed/button command orders echo: **interpreted policy**, **authorizer session & seat**, **active constraints (ammo/capacitor/heat)**, and **refusal/abort reason** (`"no_sensor_lock"`, `"capacitor_low"`, `"policy_cancelled"`).
   - Deterministic Python policy execution only — no external model/network dependency.

### Step 4 · Mission 3 `encounter_01`, cameras & single-host packaging
1. **Stylized encounter (`encounter_01`):**
   - One NPC patrol/raider entity running deterministic behavior (patrol -> sensor detect -> warn/intercept -> kinetic/salvo burst) in Python.
   - Exercises thermal emission discipline (coast cold vs burn bright), Engineering power routing between Drive vs PD Capacitor vs Sensors, and Ops/Helm coordination (`EVADE_INCOMING` vs `DEFEND_POINT` vs `ENGAGE_AUTHORIZED`).
2. **Camera options (`cockpit/flight_view.gd`):**
   - Read-only camera modes (`HELM_COCKPIT | ORBIT_EXTERIOR | TARGET_TRACK`) with zoom/freelook — strictly client-side presentation of authoritative snapshot poses, zero physics mutation.
3. **Single-host launch & replay archive (`flight_lab/host.py`):**
   - Clean offline/LAN CLI (`python3 -m flight_lab.host --scenario rescue_01 --bind 127.0.0.1`) generating session join codes, deterministic seed logs, and compact replay traces.

## 4. Proposed entrypoints & exit gates

- **Planned entrypoints:**
  - `make flight-test`: schema validation tests, multi-entity kinematics, sensor degradation/uncertainty tests, Command Policy authorization/abort tests, and deterministic scenario replays (`rescue_01`, `encounter_01`).
  - `make scenario-smoke`: headless + attached scripted completions of `rescue_01` and `encounter_01` (including solo policy run and 3-seat `helm + engineering + ops` run).
  - `make cockpit SCENARIO=rescue_01` and `make cockpit SCENARIO=encounter_01`.

| Gate | Required verification |
|---|---|
| Scenario schema integrity | All 6 fixtures/scenarios (`flight_lab_01` .. `encounter_01`) load through one validated schema; invalid hull/mission specs fail cleanly at startup. |
| Sensor honesty | Degrading/cutting sensor bus visibly degrades track fidelity/updates on `Ops` and `Helm` without leaking ground-truth target telemetry. |
| Command Policy transparency | Every policy order echoes authorizer, target, active constraints, and abort/denial reason; `Ops` cannot fire Helm drive, and `Helm` cannot override `Ops` ROE without seat ownership. |
| Rescue mission UAT | Solo human (with assist/policies) and multi-seat crew both complete `rescue_01` on identical physics rules. |
| Encounter UAT | Solo play completes `encounter_01` using deterministic policies, and 2–3 human crew play demonstrates meaningfully different tactical decisions (e.g., thermal silent coast vs overclocked PD defense). |
