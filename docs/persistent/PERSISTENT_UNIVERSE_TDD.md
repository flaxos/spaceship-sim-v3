# Spaceship V3 — Persistent Universe
## Technical design specification | PU-1.0

**Programme approved 15 December 2026 (Australia/Sydney).** D01–D10 are requirements. Engineering choices and benchmark thresholds remain proposals until reviewed and measured.

This is the supplied PU-1.0 specification. Section 1 records its author's earlier remote inspection. The [original programme](PERSISTENT_UNIVERSE_PROGRAMME.md) and [PU-00–PU-02 handoff](IMPLEMENTATION_HANDOFF.md) record the design-era baseline. See the [current sprint status](LIVING_SOL_ADVENTURES_ROADMAP.md#current-sprint-status) for sequencing, [accepted decisions](../../DECISIONS.md) for later engineering contracts, and the [checked-in V2 API schema](../openapi_v2.json) for implemented HTTP interfaces. The original implementation prompt supplied context only. References below to `persistent_schema.sql` refer to the [unapplied schema proposal](persistent_schema.proposed.sql).

## 0. Executive direction

Convert the existing Python-authoritative, Godot-presented ship simulator into a continuously running, real-scale Solar System with durable ship identities, orbital dynamics, multi-stage autonomous navigation, physical vulnerability while disconnected, cooperative multiplayer, and an economy driven by NPC transport and station demand. A player may launch, approve a burn and coast plan, close every client, and return hours or days later to a ship whose position, mass, thermal state, navigation progress and operational history are correct. A ship can be lost while offline; it is never removed from physical reality to protect the player.

This is a system-wide development programme, not a separate throwaway orbital sandbox. Existing scenarios, ship systems, flight controls, tutorials, campaign, skirmishes, Godot bridge, web cockpit, HOTAS, replay and Fog-of-War remain supported. Build in dependency order and integrate continuously, but do not arbitrarily cap the solution at one region, one ship, one transfer or one playable slice.

### Approved product decisions (normative)

| ID | Decision | Consequence |
|---|---|---|
| D01 | Real-scale Solar System | SI distances, realistic celestial parameters; no compressed or instant physical travel in persistent mode. |
| D02 | Server-configurable time | One shared clock per universe; rates selected by administrator, no individual warp. |
| D03 | Persistent physical vulnerability | Offline ships remain detectable, damageable, subject to collisions, depletion and destruction. |
| D04 | Private cooperative server | Persistent accounts, invites, per-ship ownership and crew permissions; no public MMO required. |
| D05 | Multiple propulsion technologies | Data-driven engine families with distinct performance, propellant and thermal models. |
| D06 | Analytical + numerical gravity | Analytic ephemerides/qualified coasts, adaptive numerical transit and existing fixed-step local dynamics. |
| D07 | Approved multistage offline plans | Explicit durable autonomy authority independent of human input sessions. |
| D08 | Admin chooses outage recovery | Freeze or advance selected elapsed time after preview; never silently decide. |
| D09 | Entire populated Solar System | All eight planets and their principal moons, Belt and outer-system settlements represented, connected by physical routes. |
| D10 | Persistent NPC logistics/supply | Finite inventories, economic production/consumption, NPC routes, cargo and emergent contracts. |

**Proposed implementation defaults** (not owner-approved balance decisions): epoch anchored to a configured physical ephemeris date, private Linux host, SQLite single writer, 1× default rate with 4×/8× optional under safety constraints, no atmospheric entry or surface landing requirement, non-relativistic drive regime, fictional settlement layer atop real celestial distances; price/fuel/crew difficulty tuneable. Define configuration and ADRs before changing them. Universe simulation is independent of a physical ephemeris calendar: setting a fictional in-game year does not require pretending current ephemeris data cover that year.

## 1. Repository evidence and integration constraints

Selected `main` files were read via GitHub, not a local checkout. These are blob SHA prefixes, not commit identifiers. Re-audit actual target branch before implementation; latest unmerged work and all call sites are not verified. No repository changes or game tests were performed for this design.

| Existing source | Observed behaviour | Required treatment |
|---|---|---|
| [README.md](https://github.com/flaxos/spaceship-sim-v3/blob/main/README.md) (`fb38230d`) | Local launch, dedicated/LAN, missions, fleet, web, checkpoint and regression commands. | Keep launch paths; add persistent universe mode and Join/Continue UI. |
| [SIM_CONTRACT.md](https://github.com/flaxos/spaceship-sim-v3/blob/main/SIM_CONTRACT.md) (`072ae297`) | Original SI, binary64 Python, 60 Hz, 20 Hz snapshots, Hamilton body-to-world quaternion and basis mapping. | Preserve axes and local protocol; audit later ADRs for superseding behaviour. |
| [simulation.py](https://github.com/flaxos/spaceship-sim-v3/blob/main/flight_lab/simulation.py) (`da345e85`) | `Simulation` loads manifest, owns ships, contacts, gravity, narrative, sandbox, projectiles, transfers. `step` advances all ships, then objective. | Extract/inject world lifecycle, keep phase ordering and shared actor rules. |
| `simulation.py:2141–2330` | `export_checkpoint(continuous=True)` includes fleet, projectiles, salvos, transfers, narrative, comms; `from_checkpoint` constructs manifest first and restores only matching ship IDs. | New versioned universe registry/serializer must construct arbitrary persisted actors before restoring. Do not restore only the original manifest ships. |
| [fleet.py](https://github.com/flaxos/spaceship-sim-v3/blob/main/flight_lab/fleet.py) (`57b3720b`) | `ShipActor`, `DT=1/60`, `FlightAssist`, systems, sensors, docking, tethers, watch officers, fire control; `restore_state` restores many subsystems. | Reuse actor and system models, add adapters for interval advancement and durable authority; verify every timer/store. |
| [gravity.py](https://github.com/flaxos/spaceship-sim-v3/blob/main/flight_lab/gravity.py) (`83830943`) | Parent-child circular ephemerides, SOI-clipped acceleration, Velocity Verlet, occlusion and safety shells. | Retain legacy profile; persistent profile uses smooth force model, new ephemerides and event-aware propagation. |
| [server.py](https://github.com/flaxos/spaceship-sim-v3/blob/main/flight_lab/server.py) (`614869b2`) | Nonblocking selector, 60 Hz loop, 3-tick publication, 250 ms safety timeout, max 16 peers, 128 KiB queued output. | Retain local adapter; introduce scheduler/clock injection and persistent filtered streaming; measure peer budgets. |
| [host.py](https://github.com/flaxos/spaceship-sim-v3/blob/main/flight_lab/host.py) (`79e349eb`) | `--sector-save`, `--load-save`, `Simulation.from_checkpoint`. | Retain CLI; explicit universe import/create/serve separate from legacy checkpoint load. |
| [dedicated.py](https://github.com/flaxos/spaceship-sim-v3/blob/main/flight_lab/dedicated.py) (`b2ff63a2`) | Scenario host wrapper, token auth, ready file, optional gateway subprocess. | Extend with mutually exclusive universe arguments and robust recovery readiness. |
| [wire.py](https://github.com/flaxos/spaceship-sim-v3/blob/main/flight_lab/wire.py) | NDJSON versions 1–3, static hello fields (including fleet IDs/gravity sources), keyframe/delta, 16 KiB max line. | Negotiate persistent capabilities/new version; dynamic catalogue paging, scoped IDs, bounded chunks. Never send all state in hello. |
| [nav_guidance.py](https://github.com/flaxos/spaceship-sim-v3/blob/main/flight_lab/nav_guidance.py) (`1c0ac696`) | Pure read-only flip-time estimates and CPA computed from scoped tracks. | Extend shared predictor and guidance without exposing hidden state. |
| [theater.py](https://github.com/flaxos/spaceship-sim-v3/blob/main/flight_lab/theater.py) (`4e2dac17`) | Five-sector Belt topology with gate jumps and synthetic local coordinates. | Retain for scenarios; author physical locations in universe; no teleport via legacy gates. |
| [sandbox.py](https://github.com/flaxos/spaceship-sim-v3/blob/main/flight_lab/sandbox.py) (`3f30804a`) | Seeded procedural contract archetypes and escalation. | Reuse narrative/contract templates, generate from real inventory/traffic facts. |
| [api_gateway.py](https://github.com/flaxos/spaceship-sim-v3/blob/main/flight_lab/api_gateway.py) (`671dfc92`) | REST `/api/v1`, WS `/ws/v1/stream`, one telemetry link per ship, per-principal control links, bounded queues and scope checks. | Extend with account/ship grants, async plan jobs and scoped universe data; avoid one connection per NPC. |
| [INPUT_AND_ASSIST.md](https://github.com/flaxos/spaceship-sim-v3/blob/main/INPUT_AND_ASSIST.md) (`94131bb`) | Explicit claim, neutral arm, cutoff, input expiry and reconnect safety; later assist, nav plot and HOTAS. | Never weaken manual safety. Add separate durable autonomy policy rather than persisting a session arm. |

Audit `assist.py`, `systems.py`, `motion.py`, `docking.py`, `sensors.py`, `operations.py`, `sector.py`, `replay.py`, `scenarios.py`, `hulls.py`, watch officers, Godot `cockpit/`, `web_cockpit/`, API specs and tests before patching. Inspect all current code, not solely the old Sprint 1 contract. Check how `unlimited_rcs`, mission timers, tick counters, contact maps and cruise skip are implemented; tutorial exemptions must never leak into persistent propulsion. Preserve existing test fixtures and evidence. Do not reintroduce fixed scenario scope assumptions in new code.

## 2. System architecture

```mermaid
flowchart TD
  G[Godot cockpit / full-screen nav and CIC] --> W[Versioned Wire transport]
  B[Browser ShipOS / remote management] --> A[API gateway and identity]
  A --> W
  W --> C[Command intake / permissions / durable acknowledgement]
  C --> U[Authoritative UniverseRuntime]
  U --> S[Clock and event scheduler]
  S --> P[Astrodynamics and trajectory service]
  S --> F[Existing ShipActor and systems / combat]
  S --> L[Logistics / stations / missions]
  S --> N[Autonomous plan executor]
  P --> N
  N --> F
  U --> D[(SQLite state + event journal + checkpoints)]
  U --> R[Scoped replication / alerts / read models]
  R --> W
  R --> A
```

One authoritative process owns mutations. The gateway and clients are adapters, not independent simulations. Pure planners run on immutable snapshots in bounded worker pools; results carry dependency revisions and validity time, cannot mutate ship state until explicitly accepted at a simulation boundary. A single writer controls SQLite; reads via immutable projections or short read transactions. Do not require Kubernetes, Redis, microservices or a second physics engine. A private server is the target; optimise profiling-driven hot spots, not hypothetical MMO infrastructure.

### 2.1 Contracts and module responsibilities

Paths are suggestions; use existing names where appropriate. Establish stable interfaces before directory changes.

| Module/service | Interface / responsibility |
|---|---|
| `universe.runtime` | `create/load`, `advance_until(t)`, `dispatch(command)`, `snapshot_for(principal,ship)`, `checkpoint`, `shutdown`; owns registry. |
| `universe.clock` | Monotonic real-time mapping, logical epoch, rate, pause, recovery anchor; integer nanoseconds or exact tick rational. |
| `universe.registry` | Stable UUIDs, typed entity factories, spatial index, interaction groups, ownership. |
| `universe.scheduler` | Ordered event heap, due times, promotion boundaries, deterministic ordering, no missed interactions. |
| `astrodynamics` | `state(body,t,frame)`, frame transforms, gravity, universal-variable propagation, numerical propagation, event roots. |
| `navigation` | `plan(request,snapshot)`, `validate`, `predict`, `replan`; finite burn and rendezvous; shared local guidance. |
| `autonomy` | Durable plans and per-seat standing orders; converts authorised plan to existing commands/control demands. |
| `persistence` | Migrations, repositories, transactional command ledger, snapshots, backups, imports, recovery. |
| `economy` | Commodity ledgers, production, consumption, routing, reservations and contracts. |
| `replication` | Authorised read models, catalogue/trajectory paging, filtered telemetry, reconnect cursors. |
| Existing `ShipActor` | Sole canonical local physics/control/system rules; interval adapters must agree with it. |

Invariants: one authoritative state per entity; one time coordinate per event; unique stable IDs; no negative stores, double payments or duplicated cargo; no hidden target data in client responses; every physical action passes authority and safety checks; no changes to scenario results unless deliberate, documented and separately approved. Pure predictions never debit resources.

## 3. Universe content and real scale

### 3.1 Celestial catalogue

Immutable versioned catalogue, referenced by universe save, includes Sol, Mercury, Venus, Earth/Luna, Mars/Phobos/Deimos, Ceres, Pallas, Vesta, Hygiea, Jupiter/Io/Europa/Ganymede/Callisto, Saturn/Titan/Enceladus/Rhea/Iapetus, Uranus/Titania/Oberon/Ariel/Umbriel/Miranda, Neptune/Triton, Pluto/Charon and configurable outer-system minor bodies. Additional moons/asteroids are content data, not custom code. Use source citations, GM (m³/s²), mean/shape radius, parent, rotation, epoch, reference frame, orbital elements or kernel identifier, ephemeris validity span, and catalogue version/hash. Validate parent graph acyclic, positive GM/radius, known frame and non-overlapping stable IDs. Use JPL Horizons/SPICE as reference/import source [R1–R3]; cache data locally; no live network dependency during sim. At startup verify exact data hash. Real-scale distances, not necessarily exact future planetary positions: author a documented reference epoch and use deterministic trajectories.

Initial release content must represent all regions, with at least the following functional station archetypes and physical connections. Counts are provisional tuning baselines, not limits on content generation.

| Region | Example functional facilities and traffic |
|---|---|
| Mercury & Venus | High-energy industrial/solar facilities, orbital logistics; no mandatory atmosphere. |
| Earth/Luna | Passenger hubs, drydocks, manufacturing, food/medical exports. |
| Mars | Civil/military stations, ore/parts/food demand, Phobos/Deimos depots. |
| Belt | Ceres commercial hub, Pallas refinery, Vesta salvage, mobile miners, Tycho-style shipyard. |
| Jupiter | Galilean moon stations, fuel and volatiles, local freighters and exploration. |
| Saturn | Titan industrial hub, Enceladus supply, research/long-haul trade. |
| Uranus | Ice/volatile and research outposts, resupply depots. |
| Neptune | Triton frontier station, long-range freight, rescue services. |
| Pluto/outer system | Relay, research and frontier depot; deep-space missions. |

Station orbit definitions include parent, elements, epoch, docking-port transforms, spin/attitude, berth capacities, commodity stores, service rates, faction and public visibility. Surface-bound facilities may be represented as rotating-body anchors/remote service points; actual atmospheric flight/terrain is separate scope. No `theater_jump` or hidden warp between physical positions; legacy scenarios retain gates. NPC populations tier by activity, not zero outside Belt. Author representative traffic in every region and inter-region trade routes, seed deterministic additional content, avoid unbounded generation. Start with one or more stations per listed region, with depot/consumer/producer coverage and interregional route feasibility audited against propulsion capabilities.

### 3.2 Play loop and persistence

Create/join universe → authenticate → select owned/authorised ship → inspect status/log → accept contract or select destination → compare routes → approve bounded plan → fly manually or autonomously → disconnect/reconnect → handle events → arrive/orbit/dock → deliver/refuel/repair → continue career. Ship identity, cargo, reputation, damage and mission progress persist. NPCs can create shortages or deliveries during absence. New player spawns at a safe registered berth, not random coordinates. Destroyed ships become durable wrecks/tombstones; no resurrection on reconnect. Recovery/insurance/crew replacement are configurable game rules, not rollbacks of physical history.

## 4. Time model and lifecycle

### 4.1 Clock

Use a logical integer `sim_time_ns` from universe epoch (or exact tick rational plus sub-tick remainder). Signed SQLite integer nanoseconds support about 292 years from epoch; validate range. 60 Hz has nonintegral nanoseconds per tick: derive boundaries using floor(n × 10^9 / 60) or store integer tick + rational, never accumulate rounded 16,666,667 ns. `sim_time_s` is a derived presentation value. Physical ephemeris time is explicitly converted from logical elapsed seconds + configured reference epoch to required dynamical time scale (e.g. TDB seconds past J2000), not naive UTC subtraction across leap seconds. Wall time is UTC ISO-8601 for logs and outage estimation, never physics. Use monotonic clock in process, anchored as `(sim_anchor, monotonic_anchor, rate)`. Rate represented rational; changing it commits a new anchor at current logical time. Never persist monotonic readings across reboot. NTP jumps do not change live physical time.

Server rate is shared and configured by administrator; proposal 1× default, 0 pause and 4×/8× permitted when no active manual/critical interactions and CPU can safely sustain them. A rate change does not multiply thrust or elapsed fuel independently. Rate transition events are durable; clients show rate and estimated real time until next manoeuvre. Reject/queue rate increases during hazards, manual control, close approach, weapons, tethers or pending sensitive operations; automatic downgrade to 1× before promotion if configured. No individual cruise skip in persistent mode (`cruise_skip` returns `SHARED_TIME_REQUIRED`); scenarios unchanged. Manual watchdog remains real monotonic 250 ms or existing logical input limit, whichever applies; do not accidentally grant 8× wall control lifespan. If server cannot keep up, report time debt and pause/rate-limit rather than drop physics ticks. No fake wall-clock advancement.

### 4.2 Lifecycle state machine

`NEW → INITIALISING → READY → RUNNING ↔ PAUSED → STOPPING → STOPPED`; unexpected crash or stopped restart enters `RECOVERY_REQUIRED → PREVIEW → RECOVERING → READY`, or `QUARANTINED` on invalid data. One process lease and OS lock per database, reject second writer. Start with schema/integrity check, catalogue validation and checkpoint hash verification. Only signal ready after chosen recovery commits. New sessions/epochs on restart; stable universe/ship IDs unchanged. When stopping, stop intake, finish boundary, cut human demands, commit checkpoint and wall anchor, close connections. Persist dirty/clean shutdown marker.

### 4.3 Disconnect vs outage

Disconnect is not an outage. Server advances with no clients. Release session-owned seat, latch manual cut, invalidate input/drafts. Only preapproved durable plan can continue; a hard cut or manual takeover explicitly suspends that plan and requires new approval/resume. No reconnect auto-arm, no resurrecting previous throttle. Ship remains in world and visible to legitimate sensors. No offline invulnerability, damage reduction, or instant docking.

On every restart after downtime, present administrator with committed sim time, UTC last anchor, elapsed wall estimate, unresolved interactions, and options: `FREEZE` (resume at committed/replayed time), `ADVANCE` (explicit logical duration or wall elapsed × selected rate, cap configured), `CANCEL` (remain not ready). Preview on cloned checkpoint/dry-run with no side effects, report collision, fuel, market, combat outcomes/unsupported regions. For advance, replay committed journal first, then advance chronologically with identical rules and all coupled actors. Full fidelity for active combat/docking; if computation exceeds budget pause at exact boundary and allow continue/freeze there, not fabricated resolution. No retroactive manual commands, no random reroll by choosing preview outcome; preview is audit-scoped, same deterministic seeds, choice logged. Backwards wall time treated as zero/ambiguous; ask admin for duration. Recovery progress persisted in idempotent batches or staging DB then atomic publish; no partial state admission. All client tokens invalidated after restart except separately validated durable account credentials.

## 5. Mathematical architecture

### 5.1 Frames and precision

Keep SI and binary64 authoritative Python state; preserve current +X forward, +Y left, +Z up, Hamilton active body-to-world `[w,x,y,z]`. Existing Godot transform C(x,y,z)=(-y,z,-x); quaternion mapping (-y,z,-x,w). Define inertial root `SOL_ICRF` (barycentric preferred when using compatible kernels; heliocentric inertial approximation acceptable only if documented), body-centred inertial `BCI:<id>`, body-fixed `BCF:<id>`, orbital RTN (radial outward, along-track, normal), docking-port frame, ship body and render-local. Root origin and axes cannot silently change; ephemeris provider declares frame/time. For rotating frame with origin O, rotation R local→root, angular velocity ω in root:

```
r_root = O + R r_local
v_root = V_O + R v_local + ω × (R r_local)
r_local = Rᵀ (r_root - O)
v_local = Rᵀ (v_root - V_O - ω × (r_root - O))
```

For body-centred translating inertial axes, subtract parent position and velocity and account for parent acceleration in local derivatives. Prefer authoritative relative coordinates + frame origin at common epoch for precision near docking, not independent lossy conversions back and forth. Canonical per-entity frame-tagged r,v plus authoritative epoch; root positions derived for broad phase. Transform both position and velocity (and attitude/angular velocity where relevant) atomically on reparenting, preserve physical state. At 1 AU binary64 resolution is on order tens of micrometres but Godot float32 is kilometres; subtract origin in Python before packing local vectors. Godot renderer uses camera-relative/local origin rebasing and separate scaled astronomical scene; no physics across astronomical render coordinates. Use double-precision builds only if measured benefit [R4]. Store all units explicitly; reject NaN/Inf, zero quaternions, stale frame revision. Never round physical state for presentation or storage. Time, position, velocity and frame metadata travel together.

### 5.2 Ephemerides

`EphemerisProvider.state(body_id, t, frame) -> {r,v, optionally a, valid_interval, data_version}`. Analytic Kepler mode for authored orbits: n=√(μ/a³), M=M0+nΔt; solve E−e sin E=M with safeguarded Newton/bracket for 0≤e<1. Perifocal r=(a(cos E−e), a√(1−e²) sin E,0); v=(a n/(1−e cos E)) (−sin E,√(1−e²) cos E,0). Rotate Rz(Ω) Rx(i) Rz(ω_arg), then add parent r,v. Use parent+child GM for two-body relative catalogue if relevant; avoid double count barycentres and individual masses. Validate body-fixed spin and port attitude; no arbitrary 4-level nesting cap. Cache at shared evaluation times, not at stale ticks. Handle high-e and angle wrapping. Later or initial imported SPICE/Horizons dataset available offline, versioned and validated; compare authored approximation against independent samples, label accuracy/valid range rather than call it exact future ephemeris. No interpolation across invalid windows; reject or choose explicit fallback catalogue at universe creation, not mid-flight.

### 5.3 Orbital state and diagnostics

For body-relative r,v and μ>0:

```
h = r × v                         specific angular momentum
ε = |v|²/2 − μ/|r|                 specific energy
 e_vec = (v × h)/μ − r/|r|
 a = −μ/(2ε)                       if ε != 0
 p = |h|²/μ
 r_peri = p/(1+e)
 r_apo = p/(1−e)                   ellipse only
 T = 2π√(a³/μ)                    bound orbit only
```

Derive inclination, nodes, anomaly with robust atan2 and near-equatorial/circular singularity handling; use nonsingular elements or explicitly undefined angles. Hyperbolic/parabolic states have no apoapsis/period. Radial, near-zero h states require fallback. Surface altitude uses radius/shape; osculating elements are instantaneous approximations under perturbations, not guarantee of future safe orbit. Store r,v as truth, elements as read-only derived display. Use relative velocity to parent, not root velocity.

### 5.4 Gravity force and regime choice

`a_root = Σ μ_i (r_i−r)/|r_i−r|³ + F_root/m + other_modelled_accels`. In non-barycentric translating frame subtract origin acceleration. For relative motion near a body use stable tidal differential terms when needed; do not subtract huge nearly equal floats indiscriminately. Persistent model includes Sun and relevant body contributions; no hard cutoff at SOI. SOI/Hill sphere is a navigation label and approximation boundary, not physical gravity switch. Use full catalogue of major sources initially, optimise minor-body pruning only using error bounds and continuity. Do not sum parent barycentre mass and all its constituents twice. Collision at actual surface/hazard envelope; do not integrate singular points or clamp inside solid bodies and continue. Existing SOI-clipped gravity remains available in scenario compatibility profile. Distinguish prescribed moving ephemerides (ship energy not globally conserved) from test two-body conservation.

### 5.5 Ballistic propagation — universal variables

For central two-body coast r0,v0, μ, dt, α=2/|r0|−|v0|²/μ, z=αχ². Solve:

```
(r0·v0/√μ) χ² C(z) + (1−α|r0|) χ³ S(z) + |r0|χ − √μ Δt = 0
f = 1 − χ² C(z)/|r0|
g = Δt − χ³ S(z)/√μ
r = f r0 + g v0
fdot = √μ/(|r||r0|) (αχ³ S(z) − χ)
gdot = 1 − χ² C(z)/|r|
v = fdot r0 + gdot v0
```

Stumpff C(z)=(1−cos√z)/z for z>0, (cosh√(−z)−1)/(−z) for z<0; S(z)=(√z−sin√z)/(√z)³ for z>0, (sinh√(−z)−√(−z))/(√(−z))³ for z<0; near zero use series (C=1/2−z/24+…, S=1/6−z/120+…). Use safeguarded root solver, overflow handling/subintervals, negative dt for test, near-parabolic/radial cases and convergence status. Reference NAIF PROP2B [R3]. Never use this solution as exact for multi-body or powered flight. Qualify every segment by perturbation estimate and independent full-force numerical check, e.g. conservative 0.5 a_pert,max Δt² plus velocity bound and model-specific safety margins. If bound/validation fails, shorten segment or promote to numerical mode. Track accumulated error budget and reset by accurate integration as necessary; do not repeatedly propagate from rounded elements. No analytical jumps across collision, close encounter or scheduled event.

### 5.6 Numerical dynamics

Use existing fixed-step Velocity Verlet/local rigid-body integration for active actors; ensure start/end ephemeris times consistent. For quiet numerical coast/long powered transit, use adaptive high-order method (e.g. DOP853, independently reference SciPy [R5]) over continuous state `(r,v,q,ω,m,resources...)`, with component-scaled absolute tolerances, relative tolerance, error estimates, dense output, max step and event bracketing. A dependency may be approved via ADR; do not force SciPy into current stdlib-only runtime without evaluating packaging/CI. A pure-Python integrator with independent SciPy tests is valid. Use symplectic methods for appropriate conservative fixed-step orbit cases; do not call arbitrary variable-step or thrust integration symplectic. For powered transit, integrate actual delivered thrust, not requested thrust, along body +X (or authorised gimbals), with time-varying mass, orientation and subsystem limits. For q body-to-world, qdot=0.5 q⊗(0,ω_body), normalize at controlled steps; Euler rigid-body Iωdot=τ−ω×Iω, existing actor torque/SAS preserved. If control or systems change at boundaries, split integration there; use deterministic controller sample cadence, not solver substep count. No large step over nonlinear thermal transitions, resource exhaustion, collision or rate change.

Tolerance proposal: local position error ≤0.1 m and velocity ≤0.01 m/s for rendezvous prediction over 10 min, far transit ≤max(100 m,1e−7 distance travelled) position and ≤0.1 m/s velocity against high-accuracy reference over 24h, tighten near encounters. Two-body analytic relative energy/angular momentum error ≤1e−9 and one-period state closure ≤1e−7 relative (excluding singular cases). Numerical fixed-step baseline separate tolerances derived by convergence study, not same as analytic. Use mixed absolute/relative tolerances and report error budgets; precise terminal tolerance comes from existing docking scenario and hull limits. These are proposed benchmark gates, validate and justify adjustments by evidence.

### 5.7 Events and encounters

Define continuous event functions for surface clearance, periapsis/radial turning, SOI labels, range/CPA, docking envelope, fuel reserve/depletion, battery depletion, heat trip, mass transfer complete, burn start/stop, comms receipt. Root-find earliest sign crossing using dense output plus swept conservative bounds and max-step restrictions; endpoints alone can miss two crossings or grazing events. For pairs, swept volumes/spatial hierarchy and relative-motion root checks; interact as connected groups. Register deterministic tie order `(time_ns, priority, stable entity ID, event_id)`; coalesce true simultaneity into one boundary; process safety/cut → collision/damage and resource limits → accepted commands → planned events/control → services/economic settlement → publication (reconcile with existing phase order for local physics; define exact priorities in ADR). Detect zero-time root loops; hysteresis and processed event IDs. No skip of hidden hostile approaches, projectiles, sensor crossings or communications. Conservative broad phase promotion before encounter; if uncertain, use higher fidelity. Predictive CPA shown only from permitted tracks; physics detection may use ground truth privately, without exposing it.

## 6. Hybrid scheduler and fidelity transitions

| Mode | Eligibility | Work |
|---|---|---|
| ACTIVE | Manual control, docking, collisions, tactical contacts/weapon projectiles, coupled tethers, complex faults, short precision manoeuvres | Existing 60 Hz dynamics, fixed ticks, shared interacting group. |
| POWERED | Approved isolated burn, known controller/system model, no near-term interactions | Bounded controller samples + adaptive numerical integration; integrate resources; promote before terminal approach. |
| COAST_ANALYTIC | No thrust/torque requiring active dynamics, perturbation/error budget validated, no event within interval | Universal-variable or certified analytic coast; separate exact/validated resource advance. |
| COAST_NUMERIC | Ballistic but multi-body/perturbation significant or analytic not qualified | Adaptive full-force integration and event detection. |
| DOCKED | Physically latched, no active hazard | Derive pose from parent station/port; event-driven inventory/services/engineering; release with correct port velocity. |
| DESTROYED | Terminal state | Persistent wreck with motion/decay if modelled; tombstone prevents respawn duplicate. |

Use a priority queue for due events, indexed swept trajectories and active groups. `advance_until(target)` repeatedly chooses earliest command/event/interaction/scheduler bound, advances affected entities from their last epoch, applies transitions once, recomputes dependencies and publishes. Maintain a consistent world cut for reads and checkpoints (lazy states tagged with epochs are materialised read-only or checkpointed with exact anchors). Do not iterate all ships at 60 Hz; do not advance one entity past an unresolved interaction with another. When a group becomes active, materialise all members to common time, reconstruct exact actor state, establish appropriate tick phase, run existing per-step rules. Demote only after safe horizon + hysteresis; never switch solely because no user is connected. On any uncertainty/fault, fail closed to ACTIVE or pause with visible diagnostic. Transition preserves r,v,q,ω,m, stores, timers, controller internal state, dock/tether relation, RNG streams, plan phase, damage and projectiles. No duplicate resource debit at boundary; use half-open time intervals [t0,t1) for accounting, explicit endpoint event.

Clock/scheduler separation: real loop polls networking, updates target logical time, executes bounded work, preserves debt, allows urgent cut handling at legal boundary. At accelerated rates, never skip required active ticks. Promotion can reduce rate before boundary; admin pause and cut must remain responsive. Existing wall safety events recorded for replay. Offline and online identical physical inputs/approved orders produce equivalent outcomes; connected rendering alone must not change simulation.

## 7. Propulsion and long-duration engineering

### 7.1 Drive families

A declarative `PropulsionProfile` contains tech ID, propellant commodity, thrust curve, exhaust velocity or Isp, efficiency, minimum throttle, spool up/down, max continuous duty, restart constraints, power curve, heat deposition, cooling, gimbal limits, dry mass, tank capacity, operational envelope, engine failures. Hull/loadout chooses compatible units. All values balance-tuned and versioned; no hardcoded infinite fuel.

| Family | Intended gameplay | Model |
|---|---|---|
| Chemical/high-thrust | Local launches, rendezvous, short boosts | High thrust, low exhaust velocity, finite propellant, restart/duty limits. |
| Electric/ion | Efficient long low-thrust freight/probes | Power-limited, high exhaust velocity, low acceleration, long burn. |
| Nuclear thermal/advanced | Medium-range transfers | Moderate thrust/exhaust velocity, reactor/thermal constraints. |
| Fusion torch (fictional) | Fast interplanetary crew and military trips | High exhaust velocity/thrust, severe power/heat/fuel and G limits; explicitly fictional parameter set. |
| RCS | Torque and local translation | Separate compatible propellant or shared tank according to profile. |

`v_e=Isp*g0`, `ṁ_prop=F/v_e` for ideal effective exhaust velocity; `Δv=v_e ln(m0/mf)` is ideal impulsive capability excluding gravity/drag/rotation. For ideal constant thrust and v_e, burn duration `(m0−mf)v_e/F`; integration uses actual delivered thrust and changing total mass. Power-limited electric drive `F≤2ηP/v_e` for ideal kinetic exhaust relation; account for waste heat/power via system model, not independent unlimited thrust. Fictional torch profiles must remain internally consistent; no unsupported extrapolation into relativistic speeds: flag >0.01c and reject plans outside configured nonrelativistic model until relativistic mode explicitly implemented. Fuel mass conserved across burns/transfers; use reserve constraints for navigation and emergency manoeuvres. Separate fuel and reaction mass if drive technology requires it. RCS torque/translation consumption and slew must count; preserve current G-LOC, engineering banks, radiator/thermal caps and cargo effects. Scenario tutorial RCS override remains scenario-local.

### 7.2 Engineering advancement

Inventory resource units kg, J, W, K, mol or defined units; derive mass from authoritative stores (no duplicate cargo/mass truth). Thermal model C dT/dt=Q_in−Q_out; radiation model εσA(T⁴−T_env⁴) where compatible, or integrate existing heat equations rather than silently change balance. Battery E_dot=P_gen−P_load with conversion efficiencies and bounds; life support O2/water/food draw from crew demand, CO2 scrubber capacity and leaks where modelled; radiator occlusion and sunlight optional explicitly versioned perturbations. Resource depletion triggers exact event, not negative store clamped after a long step. Track wear/maintenance and damage progression in intervals; preserve timer semantics with deadline conversion from ticks. Classify each subsystem as analytic, numerical, or requires active mode. Do not freeze crew life support, heat, sensor cooldowns, field patches or G stress offline. If an adapter cannot faithfully advance a subsystem, promote rather than approximate arbitrarily. Active ship engine remains truth; use pure functions shared between interval and tick implementations. Provide endurance report and reserve-at-arrival, constraints, fault reasons, estimate confidence.

## 8. Navigation and autonomous flight

### 8.1 Three layers

Strategic planner determines full transfer given origin state, destination ephemeris, constraints and arrival mode. Manoeuvre executor runs durable sequence with preconditions and completion guards. Existing flight controller delivers thrust/attitude using actual limits. Keep `FlightAssist` local functions (`GOTO_TARGET`, `ORBIT_HOLD`, `DOCK_ALIGN`, `KILL_VELOCITY`, etc.) and adapt them as terminal controllers. Avoid chasing current target position on interplanetary scale. `nav_guidance.py` projections become consumer of same predictor; UI and ShipOS must not compute conflicting trajectories.

### 8.2 Solver portfolio

1. Analytical Hohmann transfer as seed for circular coplanar cases: a_t=(r1+r2)/2, t=π√(a_t³/μ), v=√[μ(2/r−1/a_t)], Δv differences with circular velocities; account for target phasing. Plane change ideal Δv=2v sin(Δi/2); combine burns by vector difference where appropriate. Not universal planner.
2. Lambert solver: r_depart and predicted r_arrive at chosen times; enumerate short/long, prograde/retrograde, feasible multi-revolution branches; handle collinear/near-parabolic edge cases and failure reason. Scan departure window and time of flight, refine promising candidates. Use impulsive solution only as seed and cost lower bound; validate finite burns in actual dynamics.
3. Finite-thrust transfers: direct shooting/multiple shooting or collocation with piecewise thrust direction/throttle and time segments; enforce terminal r,v and engine, propellant, thermal, attitude slew, G, power and collision inequalities. Optimise time/fuel/risk/heat/signature, explicit weights and units (normalised costs), return Pareto alternatives. For torch seed, d=a t²/4, t=2√(d/a), v_peak=√(ad) only rest-to-rest, constant a, no gravity; real solver corrects moving targets and varying mass. For ion, long spiral/continuous trajectories with thrust/power/slew constraints; no instantaneous circularisation assumption.
4. Multi-body transfers: patched-conic seed for SOI transitions, then full numerical refinement; capture/escape and periapsis constraints. Gravity assist candidates validate encounter radius, timing and outgoing trajectory, no free energy invention. Deep-space midcourse correction and alternate station selection.
5. Close orbital rendezvous: Hill/Clohessy–Wiltshire only for small offsets near circular orbit: xddot−2n ydot−3n²x=ax, yddot+2n xdot=ay, zddot+n²z=az. Verify current RTN convention; general numerical relative dynamics for eccentric/large offsets. Match position AND velocity; final docking uses moving port position/attitude/velocity and existing latch rules.

Planner request includes departure time/window, destination body/station/known track/waypoint, arrival (`FLYBY`, `ORBIT`, `RENDEZVOUS`, `DOCK`), orbit target elements or port, fuel reserve, max g/throttle, allowed drive, max duration, thermal/visibility constraints and profile. Return candidate trajectories with state samples, manoeuvres, expected resources, uncertainty, constraint margins, validity horizon and hash of dependencies. Planner may use public ephemerides and authorised own/crew states; unknown hostile contacts only from scoped observations. Full simulation safety uses hidden truth privately. Planning jobs time-boxed, cancellable, bounded CPU/memory; never block live tick; return `NO_FEASIBLE_ROUTE`, `TIME_BUDGET_EXCEEDED`, `STALE_INPUT`, `TARGET_UNCERTAIN`, `OUTSIDE_MODEL`, `INSUFFICIENT_RESOURCES` with useful diagnostics. No route is approved on a failed solve; no automatic optimistic fallback through a planet.

### 8.3 Flight plan lifecycle

`DRAFT → SOLVING → PROPOSED → APPROVED → QUEUED → EXECUTING ↔ HOLDING → COMPLETED`; terminal `REJECTED`, `ABORTED`, `FAILED`, `SUPERSEDED`, `EXPIRED`. Approval binds plan hash, ship revision, principal, allowed deviation and validity time. One active plan per ship; revisions immutable. Each manoeuvre: UUID, sequence, type (`ALIGN`, `BURN`, `COAST`, `CORRECT`, `INSERT`, `RENDEZVOUS`, `DOCK`, `HOLD`), earliest/latest start, stop/terminal condition, desired state/profile, max impulse/fuel/time, guard predicates and fallback. Runtime state includes phase, start time, cumulative delivered impulse and resource use, remaining target, controller integrator state, event cursor. `BURN_STARTED`, `BURN_LIMITED`, `BURN_COMPLETED`, `PLAN_HELD`, `ARRIVAL`, `REPLAN_REQUIRED` durable events. Exactly-once transitions by command IDs and journal/checkpoint cursor. After reconnect, show progress and outcome history, not reset plan.

Autonomy approval is not a session arm. Captain or delegated navigator explicitly authorises a plan with max propellant, min reserve, allowed thrust/G/temperature, permitted reroute deviations, emergency options, defensive policy, time window and arrival posture. On manual takeover or hard cut, suspend plan and zero autonomous thrust; no auto-rearm on released key. Manual authority expiry/disconnect cuts manual inputs; if plan was already executing under autonomous authority it continues independently. On explicit resume revalidate constraints. On drift > configured error or changed target, replan asynchronously; autoaccept only inside approved envelope and logged. Otherwise safe holding/coast/diversion depending on physical feasibility, raise alert; never assume 'stop in space' equals safe orbit. Emergency actions authorised by standing orders only; infeasible corrections may result in loss.

### 8.4 Guidance and optimisation quality

Generate time-tagged reference r,v,q,thrust with prediction. Feedforward gravity and nominal thrust; feedback on position/velocity, anti-windup, acceleration/jerk limits and hysteresis. Consider constrained MPC for demanding terminal guidance, prove improvement vs current controllers before replacement. Smooth quaternion target/slew; respect forward-only engine. RCS allocation solves limited thruster forces/torques; no fictional lateral main thrust. Replan only on prediction error/constraints, not each frame. Expose manual prograde/retrograde/normal/radial markers, attitude lead, flip margin, time-to-burn, remaining Δv, projected intercept miss, braking reserve and burn countdown. Use readable terminology, no invented 'ticks/credits' in player copy. Evaluate at same hull, fuel, target and scenario: fuel used, time to arrival, lateral RCS, overshoot, number of corrective reversals, final residual, peak jerk/G and solver time. Proposed improvement gate median ≥10% reduction in fuel OR settling time without degrading safety or success; retain existing controller when improvement not demonstrated.

## 9. Durable state and database contract

### 9.1 Storage approach

SQLite on local durable disk, one writer, WAL, `foreign_keys=ON`, `synchronous=FULL`, bounded busy timeout, short read transactions [R6]. Do not put WAL on network filesystems. Acknowledge durable commands only after commit; continuous manual demand is ephemeral unless accepted as a recorded simulation input, never restored as armed. DB schema version distinct from save format, protocol, catalogue, hull and physics model versions. Check database integrity, disk capacity and migration compatibility before ready. Use online backup API or coordinated closed snapshot; do not copy only `.db` while WAL is active. Verify restored backup on another path; encrypt private backup and restrict filesystem ownership. Keep a documented retention policy, rotate traces and logs but never delete events needed to replay from retained checkpoint. PostgreSQL considered only when measured single-writer constraints justify it.

`persistent_schema.sql` is a runnable illustrative SQLite schema with keys, checks and indices, validated for creation only; agent must extend and adapt to existing serializers. Proposed entity model:

| Table | Key and contents | Integrity |
|---|---|---|
| universes | universe_id; seed, model/catalogue hash, clock, revision, event high-water, shutdown anchor | one writer lease; monotonic revision |
| celestial_bodies | universe/body ID; parent, GM, radius, elements/kernel reference | immutable catalogue version; parent acyclic at validation |
| accounts, crew_grants | account and ship IDs; role and capability | revoke per ship; no persisted bearer secrets |
| entities, ships | universe/entity ID; type, lifecycle, faction; hull/loadout/owner | stable UUID; no reuse of destroyed IDs |
| kinematics | entity/frame/epoch; r,v,q, angular velocity, fidelity | finite validation and quaternion norm in app |
| ship_state | versioned full actor state incl. systems, controllers, RNG, timers | canonical serialised actor; indexed projections derived |
| stations, berths | station/port ID; services, dock transform, capacity | one occupant per berth and one berth per ship |
| flight_plans, manoeuvres, plan_progress | plan revision/hash and phase, bounds, approval, progress | at most one active plan per ship |
| commands, events, scheduled_events | idempotency, outcome, ordering, effective time | append-only accepted-command/event journal; stable causal IDs |
| commodities, inventory, reservations, ledger | stores, resource unit, balanced movements, reservation expiry | integer quantities in declared minor units; no negative balances |
| accounts_balance, money_ledger | integer currency amounts and balanced settlements | invariant and idempotent reference |
| contracts, npc_orders | objective, ownership, deadlines, cargo, source/dest, assigned plan | unique active assignment/reservation; state transitions |
| sensor_tracks | observer scope, opaque track, timestamp, covariance/confidence | no cross-principal access |
| checkpoints | consistent world snapshot, event cursor, versions, hash | atomic immutable save and verification |

SQLite constraints supplement, not replace, service checks (finite values, grant semantics, conservation, consistency between projections). Prefer authoritative actor payload plus transactional projections, not two independent editable representations of position/resources. Schema sample includes a kinematics table for authoritative frame state and `ship_state` payload for other subsystems; remove duplicated motion fields from canonical payload or derive/check them at serialization. Same for physical cargo: inventory is canonical for commodities, actor mass projection computed from it. Store propulsion fuel in exact actor resource fields or unified inventory, never debit both. Select one design in ADR. Do not store unbounded trajectory sample arrays in hot rows; use compact versioned blobs or paged immutable samples with expiry.

### 9.2 Command and checkpoint ordering

At boundary: validate principal, expected revision, idempotency key and plan dependencies; stage deterministic transition on authoritative state (or reversible transaction buffer); commit command record + domain events + affected durable projections atomically; publish applied revision/ack after commit. If commit fails, do not publish or mutate visible truth; pause/retry safely. Idempotency key scoped to universe/principal; store payload digest. Same ID and digest returns stored outcome, different digest returns conflict. For manual streams preserve existing sequence, epoch and cut priority, persist effective inputs only to replay extent required by recovery policy. Never restore an old session from a checkpoint. Every command/event has causal link and stable order; retries do not consume RNG twice. Sequence counters unique per universe, allocation in transaction. External side effects (alerts/export) use outbox/event cursor; no side effect before commit.

Checkpoints at consistent world time (proposal every 30 s wall, also on clean shutdown and significant actions as needed). Include full actor registry and creation manifests, all resources, active interactions (projectiles/salvos/tethers/transfers), pending comms, RNG streams, scheduler events, NPC/economy/order states, catalogue and schema hashes, clock anchor, command/event high-water, payload digest. State of lazy entities must contain exact local epoch/propagator anchor and dependencies, sufficient to recover same world. Replay journal from cursor using recorded effective events and inputs; do not regenerate wall decisions. If active fixed-step replay data are not durable, explicitly limit crash RPO to last checkpoint, never claim zero loss; acknowledged durable transactions must be replayed regardless. Proposed targets: zero lost acknowledged durable commands/ledger transactions, ≤30 s loss of unjournalled continuous simulation progress on power loss, ≤5 s for active interaction if practical after measurement. Store generation marker with projection/checkpoint commit. On recovery use latest verified checkpoint plus journal; on corruption quarantine and restore last good backup, show lost range. Compare canonical state hashes in deterministic fixed-step tests; for adaptive integration require tolerance-equivalence and identical discrete outcomes, not bitwise equality across platforms.

### 9.3 Migration

1. Capture current baseline branch/commit and tests; do not destroy uncommitted work. Add new universe mode behind explicit flags. Legacy saves remain readable and unchanged.
2. Audit continuous checkpoint fields against actual live state and restore coverage (including dynamic ships, timers, seed, sensors, projectiles, dock port, queued commands). Document gaps and close before importing. Add versioned serializers independent of scenario constructors.
3. Import v1/v2 legacy checkpoint through read-only converter: validate version, source hash, scenario/hull manifests, units and finite values; assign stable mapping IDs and retain original payload. Synthetic local coordinates require explicit placement in real-system frame, e.g. selected station-relative transform preserving r/v/attitude; do not pretend synthetic Ceres is physically real Ceres. Report unmapped contacts and unsupported interactions; reject ambiguous active combat import instead of silently dropping it. Discard live session authority, default imported plans held pending approval.
4. Dry-run migration with manifest diff, counts, resource totals, ownership map and placement preview; write new DB atomically only after validation. Original untouched. Idempotent import keyed by source hash and target universe.
5. Schema upgrades with numbered scripts, backup, transactional migration and compatibility checks. Upgrade copies first; rollback is restoring backup and compatible binary, not blindly reversing destructive DDL. Never downgrade silently. Feature flag fallback to legacy scenarios does not reinterpret universe DB.

## 10. Protocol, API and command semantics

### 10.1 Wire compatibility

Existing Wire V1/V2/V3 remain functional for scenarios. Persistent mode negotiates explicit capability/version (`persistent_universe`, `catalogue_paging`, `frame_local`, `durable_commands`, `plan_jobs`) or new Wire V4 if incompatible. Do not send new keys into strict old validators without negotiation. Preserve current input/seat/cut semantics, keyframe/delta logic, bounded queues and reconnect baseline. New persistent hello contains only universe ID, session/epoch, permitted ship summary, catalogue/version digest, clock state, capabilities; no global `fleet_ids`, hidden gravity/contacts, account list or NPC state. Public celestial catalogue paginated; ship lists limited to authorised own/crew ships plus scoped tracks, not global registry. Dynamic ship creation/removal via events, not static hello. Chunk trajectory and catalogue pages below current 16 KiB NDJSON limit or introduce negotiated bounded framing with max size, compression limits and parser tests. Every delta has base revision, keyframe ID, frame ID/revision and sim epoch. On gap/rebase, request new keyframe; never apply delta against wrong origin. Control ACKs and safety events non-droppable; superseded telemetry coalescible. Server validates malformed/oversized/non-finite payloads and rejects unknown capabilities.

### 10.2 HTTP interface (proposed `/api/v2` persistent namespace)

Keep `/api/v1` existing web cockpit APIs; add versioned OpenAPI and AsyncAPI definitions and generated contract tests. All endpoints return authorised views. JSON timestamps use integer nanoseconds as decimal strings to avoid browser JS precision loss; vectors as numeric SI values with frame ID/epoch; UUIDs as strings. Requests modifying durable state require idempotency key and expected aggregate revision (or explicit semantics for commutative action). Authenticate account/session separately from ship seat. HTTP status: 200 read/replay, 201 created, 202 accepted job, 400 invalid, 401 unauthenticated, 403 unauthorised, 404 unknown/not visible, 409 revision/idempotency/conflict, 422 infeasible, 429 rate-limited, 503 recovering/paused unavailable (reads may be stale-labelled). Do not reveal hidden entities through distinct error details.

| Method/path | Contract and authority |
|---|---|
| `GET /api/v2/universe` | Public universe metadata, sim clock/rate/status, catalogue version, own grants; authenticated member. |
| `GET /api/v2/catalogue/bodies?cursor=` | Public celestial and published station catalogue, page limit and revision. |
| `GET /api/v2/ships` | Owned/granted ship summaries only. |
| `GET /api/v2/ships/{id}/state` | Own ship detail, frame-local pose, stores, status, plan, next event; scoped read. |
| `POST /api/v2/ships/{id}/plans` | Start asynchronous route job from immutable snapshot; navigation grant. |
| `GET /api/v2/plan-jobs/{id}` | Job status, candidates and diagnostics scoped to creator/grant. |
| `GET /api/v2/plans/{id}/trajectory?cursor=` | Bounded samples, predicted state/uncertainty; authorised. |
| `POST /api/v2/plans/{id}/approve` | Bind candidate hash and limits; captain/delegated navigation; durable. |
| `POST /api/v2/plans/{id}/actions` | `hold`, `resume`, `abort`, `request_replan`; enforce safety, plan rev. |
| `PUT /api/v2/ships/{id}/standing-orders` | Versioned autonomy policy; captain only by default. |
| `GET /api/v2/ships/{id}/events?after=` | Paged retained scoped events, resync marker if cursor expired. |
| `GET /api/v2/stations/{id}/services` | Public prices/availability from authorised station info, as-of timestamp. |
| `POST /api/v2/ships/{id}/services` | Request berth/refuel/repair; require physical eligibility; transactional reservation. |
| `GET /api/v2/contracts?region=` | Public/authorised contract offers with pagination. |
| `POST /api/v2/contracts/{id}/actions` | Accept/abandon/deliver; role checks; no remote cargo teleport. |
| `POST /api/v2/admin/clock` | Rate/pause change, explicit admin grant, audit event. |
| `POST /api/v2/admin/recovery/preview` | Freeze/advance proposal on staged state; admin-only. |
| `POST /api/v2/admin/recovery/commit` | Explicit preview hash and duration, atomic publish. |
| `WS /ws/v2/stream` | Scoped subscriptions, keyframes/deltas, plan/events, resync and backpressure. |

Existing hard-cut endpoint/command remains urgent and subject to seat authority, not routed through slow planner or ordinary deferred job. Gateway is not trusted by default: backend rechecks principal and permissions; use authenticated local IPC or service credential mapped to real account. Remote ShipOS commands route through same intake, not direct DB edits. Optional physical communication light delay applies to in-world remote orders; player account/UI traffic is out-of-world, local crew input remains immediate; existing comms scale (15,000 m/s default in constructor) is a gameplay setting, not physical c. Persistent default real c for in-world light delay is proposed, configurable and labelled. Durable scheduled receipts obey transmission causality; no hidden instant tactical intelligence.

### 10.3 Example request/response contracts

Illustrative JSON; identifiers/times are fixtures, not actual database rows or verified route results. Full schemas generated and tested by implementation agent.

```json
{
  "command_id": "3a0201de-9a29-4a5e-91a0-47f095394176",
  "expected_ship_revision": 42,
  "destination": {"kind": "station", "id": "sol.mars.phobos.depot"},
  "departure_not_before_ns": "3600000000000",
  "arrival_mode": "DOCK",
  "profile": "BALANCED",
  "constraints": {"min_main_propellant_kg": 1200.0, "min_rcs_kg": 20.0,
    "max_accel_mps2": 2.943, "max_throttle": 0.8,
    "max_duration_s": 2592000, "allow_offline": true}
}
```

```json
{
  "job_id": "nav-job-17", "status": "QUEUED", "ship_revision": 42,
  "input_sim_time_ns": "3600000000000", "catalogue_version": "sol-1",
  "model_version": "pu-1", "expires_sim_time_ns": "3660000000000"
}
```

```json
{
  "command_id": "5feb11a4-747a-43d7-b8ca-33955b99ee1f",
  "expected_plan_revision": 1, "candidate_hash": "sha256:fixture-hash",
  "standing_order_revision": 3,
  "authority": {"max_main_propellant_kg": 9000.0, "min_reserve_kg": 1200.0,
    "max_accel_mps2": 2.943, "allow_offline": true,
    "max_arrival_slip_s": 3600, "allow_emergency_diversion": true}
}
```

```json
{
  "type": "command_ack", "command_id": "5feb11a4-747a-43d7-b8ca-33955b99ee1f",
  "status": "APPLIED", "reason": "PLAN_APPROVED", "durable": true,
  "effective_sim_time_ns": "3601000000000", "revision": 43,
  "event_seq": 812, "plan_id": "plan-17", "plan_revision": 2
}
```

```json
{
  "type": "ship_keyframe", "universe_id": "sol-private-1",
  "session_epoch": "epoch-2", "revision": 57, "base_revision": null,
  "sim_time_ns": "9000000000000", "clock_rate": {"num": 1, "den": 1},
  "ship_id": "ship-17", "frame": {"id": "BCI:ceres", "revision": 9},
  "position_m": [560000.0, 0.0, 0.0], "velocity_mps": [0.0, 335.0, 0.0],
  "q_wxyz": [1.0, 0.0, 0.0, 0.0], "angular_velocity_body_rad_s": [0.0, 0.0, 0.0],
  "fidelity": "COAST_NUMERIC", "authority": "AUTONOMOUS",
  "plan": {"id": "plan-17", "phase": "COAST", "next_event_ns": "9900000000000"},
  "tracks": [], "events_after": 812
}
```

Define `status` and `reason` enums; distinguish `QUEUED`, `APPLIED`, `DENIED`, `SUPERSEDED`, `FAILED`, `DUPLICATE` (return original outcome). Revisions monotonic per aggregate; global event cursor for journal, not interchangeable with tick. Rate limits for expensive planners and paging; cancellable jobs; reconnect resumes event stream after valid cursor or keyframe+bounded history. Use revision compare and reject stale approvals when dependencies change outside authorised tolerance; do not force invalidation merely because ship coasted for a second if predictor validates remaining plan.

## 11. Godot, CIC and ShipOS experience

Keep existing main menu, scenarios and HOTAS controls. Add `Create Universe`, `Join Private Universe`, `Continue Career`, `Server Status`, `Select Ship`, `Restore/Recovery` (admin). Launching persistent client must not spawn/kill server. New profiles store server address and account token securely, no plain text secrets in logs. Connection workflow: capability negotiation → auth → authorised ship list → select → scoped keyframe → claim or observe. Reconnect after packet loss or server restart with new session, render latest state; user explicitly re-arms manual control. Offline summary shows time elapsed, plan transitions, alerts, resources, damage, delivery/service status; no fake completion if recovery frozen.

Three distinct full-screen contexts, accessible from bridge/CIC and independent camera pivot: strategic Solar System map (public ephemerides, routes, transfer windows, scaled rendering), regional orbital plot (planet/moons/ports, apsides, orbital plane, future trajectories, departure/insertion/rendezvous markers, physical distances), tactical sensor map (high-definition 3D orbit/pan/zoom, selectable detected tracks, bearing cones, uncertainty, occlusion, age and thermal emissions). Do not reveal hidden ships, actual target velocity for bearing-only detections, or ground truth via camera, trajectory APIs, logs, minimaps, debug overlays or fleet lists. Public body positions remain visible. Own future path may display safety warnings without identifying hidden source. Distinguish predicted/detected/known/stale. Use separate rendering scales and local origins; preserve selection across rebases and delta updates; rendering interpolation must not modify state.

Navigation screen: destination browser; profile selector, time/fuel/risk trade-offs; route timeline; burn start/duration, fuel/reserve, arrival time in sim/wall terms, confidence and constraints; visual controls for orbit target and departure window; approve/hold/resume/abort with clear authority and reason. Helm guidance: pro/retro/radial/normal indicators, attitude error, thrust limit, flip/brake margin and planned vs actual path. Engineering endurance: stores, predicted depletion and constraints, repair/maintenance tasks. Tactical offline standing orders: defend/evade/hold/report within permission and rules; no automatic player-target aggression by default (proposed co-op setting), physical vulnerability remains.

Web cockpit reuses same data/API; remote command limited by grants, explicit approve dialogue, mobile-friendly timeline/log. Player-friendly language (e.g. 'Main engine stopped: coolant limit', not 'tick budget exhausted'). Administrative diagnostics separate. Accessibility: scalable text, high contrast and colourblind tokens, no colour-only status, keyboard/HOTAS path where appropriate, sensible defaults. Godot test across 30/60/120 render FPS and reconnect/origin changes; web test mobile and desktop. Do not implement separate client-side astrodynamics as truth; client may render interpolated server samples and label estimates.

## 12. NPC simulation, economy and missions

### 12.1 Physical economic model

Station is producer/consumer/storage, with service berths and workforce/power constraints; NPC agents own ships and route cargo using same flight planner, drive limits, fuel, capacity, arrival conditions and damage. Model commodities in integer minor units: propellant, reaction mass, water, oxygen, food, ore, refined metals, parts, medical supplies, manufactured goods, etc. Each commodity has density/mass conversion, storage category, unit scale and optional perishability. Recipes consume inputs and produce outputs at finite rates; include explicit production/destruction accounts for conservation and waste (do not confuse commodity conservation with mass conservation in manufacturing). Station consumption/depletion and deliveries change stock; ledger records every movement. Production stops when input/power/storage unavailable; interval advancement uses fractional remainder accumulator, deterministic round policy. Price proposal bounded by target stock ratio and recent deliveries, e.g. p=clamp(p_base×(target/max(stock, floor))^k, p_min,p_max); smoothed revisions and bounded volatility; avoid runaway feedback. Integer minor currency units, separate ledger with balanced debit/credit; mint/sink explicitly recorded for mission rewards/services. Reconcile inventories and payments at checkpoints.

### 12.2 NPC orders and contract lifecycle

Generate demand from stock deficits, production inputs and service needs; evaluate available suppliers, transport cost, travel time, docking, reserves and risk. Choose profitable/priority routes, reserve source quantity and destination capacity, assign compatible hull and approve NPC plan through same validator. NPC ship existence continuous: no teleport, no arbitrary reappearance at source. Cargo loaded only while physically docked at appropriate port/service, transferred at rate, mass updates, inventory and wallet changes transactional. NPCs handle faults/diversion, failed deliveries release reservation once and generate shortages/rescue contracts. Quiet NPCs use same fidelity tiers; interactive ones promoted. Route planner caching keyed by actual departure phase, hull/constraints/catalogue; validate cache against current state; budget NPC jobs fairly and prioritise safety/player requests. Prevent trade loops without economic value; enforce capacity and storage. Maintain bounded population, explicit construction/retirement and persistent tombstones.

Contracts (`OFFERED → RESERVED → ACCEPTED → IN_PROGRESS → COMPLETED/FAILED/EXPIRED/CANCELLED`) refer to actual stock, source/destination/target, objective, deadline, reward escrow, required cargo and risk. Existing archetypes adapted: cargo/resupply, salvage, rescue, escort, survey, patrol, passenger and maintenance logistics. Completion based on physical events (dock, inventory transfer, target rescue/tow, sensor scan) and scoped objectives, not arbitrary button from deep space. Payment exactly once; partial delivery policy explicit. Mission narratives are authored content or deterministic templates informed by facts; no fake market activity or instant NPC transit. Contract generation limits and dedup keyed by demand, station and cargo. Ensure every populated region has viable routes and meaningful local activities; outer-system trips may span days/weeks, balanced by drive choice and shared rate, not distance compression. Private co-op can have friends share assets, contracts and crew without forced public PvP.

### 12.3 Balance and initial world validation

Seeded default universe: proposal 30–60 public facilities, 100–250 NPC ships distributed across all regions with varying drives, expandable to ≥1,000 coasting test ships. Counts not a hard cap. Validate network graph: every inhabited region reachable by at least one supported hull/drive and planned refuelling chain under configured reserves; supply chains have producers/consumers; starting ship has safe path to work/refuel; no permanent shortage deadlock in normal seed. Simulate 30/90 days at accelerated test time, measure stockouts, average wait, NPC failures, fuel/currency flow, throughput, route completion and economic concentration. Make balance data editable, avoid random free resources to hide broken logistics. Offer emergency relief or explicitly model station shutdown if all supplies fail.

## 13. Identity, security and private hosting

Persistent accounts (UUID, display name, password hash/secure invitation or existing authenticated identity) separate from ephemeral connection/session. Invite-only, administrator creates/revokes; prefer well-reviewed auth libraries/Argon2id or secure token credentials; store hashes and rotation, never plaintext invite/bearer secrets. Scope: account owner/captain, helm, navigation, engineering, ops, observer, logistics and admin. Owner may delegate per ship, admin operations not automatic tactical omniscience for ordinary sessions. Enforce access at authoritative command validation, API and replication. Crew station leases exclusive, disconnect releases only lease; standing orders remain if authorised. Revocation immediately invalidates affected sessions and grants, re-evaluates durable plans according to recorded policy. Plan authorisation granted on behalf of ship owner, not dependent on creator still logged in; revocation policy explicit.

Deploy on private Linux host via systemd, local writable DB and backups, loopback gateway behind private WireGuard/Tailscale-style VPN or TLS reverse proxy (choose by ADR, don't force cloud). Do not expose current unauthenticated or LAN token interfaces to internet. Bind appropriately; enforce TLS or private encrypted tunnel, Origin/CSRF protections, rate limits, bounded requests and job queues, password brute-force controls, log redaction, dependency pinning and audit. Never run third-party LLM output as command automatically: keep existing advisory draft/confirm policy, validate deterministic structured actions, no autonomous weapon or helm authority granted to LLM. Audit administrative clock, grants, recovery, migration, imports. Private co-op role checks and Fog-of-War include negative tests for guessable IDs, cached responses, stale sessions, WebSocket subscriptions, static metadata and errors. Avoid exposing raw server traces to normal clients.

## 14. Performance, observability and operational targets

Targets below are proposed, not measured results. Benchmark on declared Linux machine (initial reference proposal 4 physical/8 logical CPU cores, 16 GB RAM, SSD), report CPU model, Python build, data version, workload, p50/p95/p99 and peak. Current server max peers=16; count actual gateway telemetry/control connections, not just players. Make configurable only with bounded resource tests.

| ID | Benchmark | Proposed acceptance |
|---|---|---|
| P01 | Existing 60 Hz local scenario | p99 step <8 ms per historical contract; no new regression >10% vs same machine/baseline without justification. |
| P02 | 4 active ships in proximity, 100 powered, 1,000 quiet/coasting, 8 players with mixed seats | 1× stable, p99 active step <12 ms, no sustained debt >250 ms, no unbounded queue; publish 20 Hz active. |
| P03 | Isolated 1,000 coasting ships, 24 h logical advancement | ≤60 s wall target on reference host (analytic-qualified mix documented); report numeric cases separately. |
| P04 | 1,000 mixed coasts + 50 powered + 20 due logistics events, 24 h recovery | ≤10 min wall target; full active combat excluded from speed promise, correctness always wins. |
| P05 | Local route planning (moving station) | p95 <500 ms standard, interplanetary candidate set p95 <5 s, difficult low-thrust jobs bounded at configured 60 s then status. |
| P06 | Local input → ack → displayed effect | p95 ≤150 ms legacy target; private remote measure latency separately, no additional avoidable >50 ms gateway overhead. |
| P07 | Cold restart 1,000 entities, freeze | ≤30 s to ready after admin decision, excluding restore from remote backup. |
| P08 | Durability | RPO 0 acknowledged durable events, ≤30 s unjournalled physics; crash replay test; recovery time logged. |
| P09 | Networking | p95 own active ship stream ≤100 KiB/s/peer initial target, bounded paging, no >16 KiB frames on old Wire; no cross-scope data. |
| P10 | 7-day 1× soak + 30-day accelerated mixed simulation | No unbounded memory growth (>10% post-warm steady state without explained workload), DB growth bounded by documented retention, no unexpected crashes/invariant violations. |

Metrics: active/quiet counts, promotion reasons, integrator steps/rejections and errors, tick p99/debt, event queue age/depth, missed deadline, worker queue/timeouts, DB commit latency/WAL size/checkpoint age, state hash mismatch, bytes/peer/drop/resync, auth denial, plan success/fail/replan, orbital miss, fuel/heat margins, station stockouts, ledger reconciliation. Expose structured logs, `/health` liveness and `/ready` readiness; readiness false during recovery, migration, data invalidity. Alert on debt, disk low, stale checkpoints, planner backlog, repeated faults. Per-event trace IDs connect command/plan/manoeuvre/ledger; no secrets. Use `make universe-test`, `make universe-smoke`, `make universe-bench` as proposed targets; retain existing targets. Operational runbook: initialise, create account, backup/restore, stop/restart/recovery decision, upgrade rollback, rotate token, diagnose divergence, quarantine corrupted save. Example intended CLI (not current commands): `python -m flight_lab.dedicated --universe-db data/sol.sqlite --bind 127.0.0.1 --web-gateway`; separate `universe create/import/backup/recovery` admin commands. Actual names reconcile with repo conventions.

## 15. Implementation programme and dependency gates

Build in parallel where interfaces permit. Gates are verification checkpoints, not instructions to stop after a thin slice. Deliver a coherent entire Solar System programme; if a blocker prevents completion, report precisely and continue independent work rather than silently dropping scope.

| WP | Workstream | Dependencies / deliverables |
|---|---|---|
| W00 | Repository audit & ADRs | Baseline tests, call graph, state inventory, performance profiles, constraints, branch/commit. |
| W01 | Universe runtime & clock | W00; lifecycle, dynamic registry, server adapters, shared rates, scenario compatibility. |
| W02 | Astrodynamics core | W00; frame contract, catalogue, analytic and numerical solvers, independent oracle suite. |
| W03 | Durable persistence | W00/W01 contracts; schema/migrations, registry restore, journal, backup, import and recovery. |
| W04 | Hybrid scheduler & engineering | W01/W02; fidelity transitions, event roots, active groups, interval resources, no missed events. |
| W05 | Strategic nav & controller improvements | W02/W04 interfaces; Lambert, finite burn, low-thrust, route selection, local guidance comparisons. |
| W06 | Offline autonomy & plan execution | W03/W04/W05; durable authority, exact-once plan lifecycle, emergency policies. |
| W07 | Protocol/auth/replication | W01/W03; scopes, identity, API version, dynamic pages, reconnect, FOW. |
| W08 | Godot/CIC/web UX | W02/W05/W06/W07 contracts; full-screen navigation, tactical view, remote management, UAT. |
| W09 | Full populated system data | W02 catalogue contract; all regions, physical stations/ports, factions, routes, asset reuse and provenance. |
| W10 | Logistics/markets/contracts | W03/W05/W06/W09; ledger, NPC traffic, recipe/stock, missions, balance simulation. |
| W11 | Operational hardening | W01–W10; soak, crash injection, migrations, deploy docs, security and performance. |

Integration gates: G1 existing regression and independent orbit reference; G2 restart/reconnect across arbitrary entities and approved plans; G3 hybrid parity and mid-burn recovery; G4 strategic routes incl. inner/outer system and multiple propulsion; G5 all regions populated and economic ledger reconciles; G6 co-op/auth/FOW and complete desktop/web UAT; G7 performance/soak/backup restoration. Maintain traceability matrix requirements→code→test→evidence. Each workstream commits reviewed changes and updates docs. No unsupported 'done' based solely on code generated or agent self-report. Feature flags allow staged integration while preserving legacy play, not perpetual placeholders in required functionality.

## 16. Acceptance tests and evidence matrix

All thresholds provisional until baseline measurement; any change requires reason, before/after numbers and updated ADR. Use independent fixtures from JPL/NAIF or analytic identities, not implementation-generated expected values. Tests include negative and failure modes. Fixed-step deterministic replay compare accepted tick traces; across adaptive methods compare numerical tolerances plus identical event order/outcomes. Use seeded property tests and convergence sweeps, not only happy path. Record commit, test command, machine, seed, model/catalogue version, log path and status (automated/headless/graphical/human/hardware). Do not claim graphical or HOTAS validation without actual evidence.

| Test ID | Scenario / requirement | Acceptance |
|---|---|---|
| A01 | Legacy launch & all existing scenarios | `make flight-test`, flight/crew/scenario/expanse/bridge/sector/fleet/web smoke, Godot headless; no unexpected baseline failure. |
| A02 | Coordinate/frame transforms | Root↔BCI↔BCF↔body, rotating port velocity, 1 AU render rebase; relative local round-trip ≤1 mm when representable, velocity ≤1e−6 m/s; no visible jump. |
| A03 | Circular/eccentric/inclined coast | Analytic energy/h conservation and period closure per §5.6 over 1/100 orbits; independent reference; no false apsis for unbound. |
| A04 | Hyperbolic/parabolic/high-e/radial | Convergence or explicit unsupported/failed result, no NaN/false bound status; compare NAIF cases. |
| A05 | Multi-body & SOI | Numerical crossing with smooth acceleration; convergence and 24h far tolerance; no velocity discontinuity at frame change. |
| A06 | Long finite burn | Delivered impulse/mass/temperature/crew constraints vs independent solution and fixed-step baseline; fuel mass conserved within declared precision. |
| A07 | Fidelity transitions | ACTIVE↔POWERED↔COAST↔DOCKED, same boundary state (≤1 mm, ≤1e−6 m/s except integration error declared); same resources/event count. |
| A08 | Grazing and fast encounter | Collision, close approach, projectile, sensor crossing within large proposed step detected; no tunnelling or unseen avoidance leak. |
| A09 | Autonomous disconnect during 45-min burn | Continue approved plan with no client; reconnect current pose/phase/stores; compare continuously connected control-free run. |
| A10 | Manual disconnect and cut | 250 ms real-time expiry under 1×/8× and backlog; no old input/rearm; durable plan suspended after hard cut. |
| A11 | Crash before/after approval commit | Idempotent command retry; exactly one plan and durable ack; stale revision denied. |
| A12 | Crash mid-burn/at endpoint | Restore progress; no duplicate impulse/resource debit; discrete outcomes match replay within RPO. |
| A13 | Outage admin choice | Restart requires decision, freeze preserves logical state, advance same result as uninterrupted equivalent inputs, preview no mutation, cancellation safe. |
| A14 | Outage active combat | All coupled entities retained; correct fixed-step recovery or halt at unsupported boundary, never approximation that removes damage. |
| A15 | Dynamic actor registry | Spawn 100 arbitrary NPC/ships after start, destroy subset; checkpoint restore all surviving and tombstones, no manifest-only loss. |
| A16 | Resource thresholds | Depletion/thermal trip/battery/life support at proper root/time; exact-once reservations and service. |
| A17 | Route solver portfolio | Earth–Luna, Earth–Mars, Ceres–Pallas, Jupiter moon rendezvous, Saturn–Neptune, outer depot; feasible validated routes across drive families; impossible case rejects. |
| A18 | Terminal moving port | Match r/v/attitude, hold if unavailable, latch under existing thresholds, depart inheriting port motion. |
| A19 | Manual guidance/controller A/B | Report fuel, settling, overshoot, reversals, jerk, success; no regression vs baseline safety. |
| A20 | Shared time | Rate transitions maintain epoch/chronology, no individual warp; 8× auto downgrade/deny for tactical danger, NTP perturbation no live jump. |
| A21 | Fog-of-War & permissions | Hidden NPC IDs absent from hello, telemetry, route jobs, cache, errors, events; unauthorised ship/seat denied; bearing-only data incomplete. |
| A22 | Protocol compatibility | Old Wire scenarios unaffected; fragmented/oversized/invalid messages rejected; paging/keyframe/delta/rebase/resync tested. |
| A23 | Ledger atomicity | Concurrent berth/cargo/contract claims; no negative inventory, duplicate payment, capacity violation; crash/retry exact once. |
| A24 | NPC economy | 30/90 day simulation, all regions functioning, physical delivery affects stock; failures generate demand, no phantom replenishment. |
| A25 | Migration | Read legacy v1/v2 samples, source unchanged; explicit placement and unsupported cases; idempotent import, rollback restore. |
| A26 | Corruption and backups | Invalid schema/hash/disk-full/lock contention fail closed; restore verified backup and report loss window. |
| A27 | Godot client UAT | Create/join, select ship, plot, approve, burn, log out, return, manual takeover, orbit/dock; full-screen maps and frame rebases. |
| A28 | Web co-op UAT | Second user joins own seat, checks progress on mobile, grants/revokes, reconnects; no hidden truth and no accidental remote cut. |
| A29 | Performance | P01–P10 with published workloads and traces, explain misses and tune before release claim. |
| A30 | Physical offline vulnerability | Offline ship can be detected, collide, sustain damage/destroyed, run out of supplies; reconnect reflects permanent outcome; no invulnerability exploit. |
| A31 | Save/replay integrity | Canonical state hash, RNG/event ordering across repeat seed, schema/model versions; test clock/rate/async plan result replay. |
| A32 | End-to-end career | Player completes multiple regional and interplanetary contracts, buys fuel/repairs and resumes across server restart; NPC logistics and account persist. |

Release evidence requires a real server process, two Godot clients where possible, actual HTTP/WS gateway, real persisted DB, process kill/restart and independent verification. Accelerated test harness may advance logical days without waiting days, but test at least one real-time multi-hour run. Do not call simulated headless execution human playtest. For target machine/hardware not available, mark `NOT RUN` and provide exact command and blocker.

## 17. Risk register and open decisions

| Risk | Mitigation / decision |
|---|---|
| Scenario assumptions buried in actors | Audit tick deadlines, manifest dependencies, shared state and objective code; adapters, regression gates. |
| Inaccurate analytical coast | Qualification/error bound, independent reference, numeric promotion; never silently ignore perturbation. |
| Large-world precision | Frame-tagged state, local difference before Godot conversion, rendering rebase tests. |
| Offline death unfair but approved | Explicit warnings, standing orders, reserve planning, rescue; no immunity; balance co-op aggression separately. |
| Torch travel/real distance mismatch | Tune drive catalogue using feasible route benchmarks, allow offline travel and shared rate, no compressed distances. |
| Economic deadlocks | Feasibility graph, seeded stock, NPC failures/relief policy, 90-day simulations. |
| Recovery too expensive | Admin freeze/advance, staged replay, active groups; pause at safe known boundary rather than skipping. |
| Duplicate payments/burns | Transactional ledger, command digests, durable plan progress, fault injection. |
| Security & FOW | Backend grants, filtered projections, private network, scope tests. |
| Overengineering | One writer/process, reuse actor, profiler-driven complexity; whole programme not gratuitous microservices. |

Owner decisions remaining: fictional era and initial real ephemeris epoch; exact station names and faction lore; drive performance/propellant and crew endurance balance; max configured shared time rate; policy for player-vs-player aggression within private co-op; death/insurance and crew replacement; communication delay defaults; real-time server host; recovery retention and acceptable active-physics RPO. Implement documented configurable defaults where safe, record ADRs, do not block independent engineering. Do not alter ten approved decisions without explicit owner approval.

## 18. Definition of done

An installable private server and Godot/web clients support persistent careers across the entire populated real-scale Solar System. Ships continue physical evolution without players, execute explicitly approved multi-stage plans, remain vulnerable, and survive process restarts with auditable recovery. The clock is configurable and shared. Multiple drives produce feasible routes using validated orbital mathematics. NPCs physically move inventory, consume resources and create actual economic demand. Existing scenario play and all working systems remain available. Tests demonstrate integration, independent physics accuracy, offline parity, durable state/ledger, FOW, performance and operational recovery. Remaining limitations are explicit and documented, not concealed by placeholders, fabricated test evidence or silent feature removal.

## 19. References

Repository sources are linked in §1. External technical references checked for this design on 15 December 2026:

- [R1] NASA/JPL Horizons System manual — ephemeris sources, output and frames: https://ssd.jpl.nasa.gov/horizons/manual.html
- [R2] NASA/JPL ephemeris downloads — SPK datasets and NAIF tooling: https://ssd.jpl.nasa.gov/ephem.html
- [R3] NAIF SPICE PROP2B — two-body universal-variable reference: https://naif.jpl.nasa.gov/pub/naif/toolkit_docs/FORTRAN/spicelib/prop2b.html
- [R4] Godot 4.4 large world coordinates — precision and origin shifting: https://docs.godotengine.org/en/4.4/tutorials/physics/large_world_coordinates.html
- [R5] SciPy `solve_ivp` — adaptive integration, dense output and event interfaces: https://docs.scipy.org/doc/scipy/reference/generated/scipy.integrate.solve_ivp.html
- [R6] SQLite WAL and durability — https://sqlite.org/wal.html and https://www.sqlite.org/pragma.html#pragma_synchronous

These references provide independent mathematical and engineering baselines, not proof of completed game implementation. Verify actual dependency versions, catalogue validity and test coverage on target branch.
