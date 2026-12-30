# Persistent Universe programme

**Historical programme approved by Flax on 15 December 2026.** Implementation was pending at approval. The [delivery ledger](../../ROADMAP.md#persistent-universe) tracks the original PU sprints. The [Living Sol sprint status](LIVING_SOL_ADVENTURES_ROADMAP.md#current-sprint-status) supersedes this programme for current sequencing.

A crew leaves a real berth, approves a voyage and closes every client. Hours later the bridge shows where the ship actually went, what it consumed and what decisions remain. The crew may find a changed market, a damaged ship or a permanent loss. A complete career spans the populated Solar System.

[Roadmap and status](../../ROADMAP.md#persistent-universe) · [Game design](../../GDD.md#persistent-universe-and-careers) · [Technical design](PERSISTENT_UNIVERSE_TDD.md) · [Original PU-00–PU-02 assignments](IMPLEMENTATION_HANDOFF.md)

## What was approved

The programme, its ordering and the first playable route are approved. The [ten product requirements](PERSISTENT_UNIVERSE_TDD.md#approved-product-decisions-normative) govern every sprint. The engineering choices below are the starting design for review. Record accepted contracts in [DECISIONS.md](../../DECISIONS.md) and measured results in [TEST_EVIDENCE.md](../../TEST_EVIDENCE.md). Approval of a plan supplies no test evidence.

| Requirement | Required outcome | Primary proof |
|---|---|---|
| D01 · Real scale | SI distances, physical ephemerides and no instantaneous travel | A02–A05, A17–A18 |
| D02 · Shared time | One configurable universe clock with administrator control | A10, A20, A31 |
| D03 · Vulnerability | Offline ships remain detectable, damageable and destructible with finite stores | A08, A14, A16, A30 |
| D04 · Private co-op | Invites, persistent ownership, revocable grants and exclusive seats | A10, A21–A22, A28 |
| D05 · Propulsion | Multiple technologies with distinct limits, resources and trade-offs | A06, A16–A19 |
| D06 · Hybrid gravity | Qualified analytical coasts, numerical transit and local fixed steps | A02–A08 |
| D07 · Approved autonomy | Explicit bounded offline execution, intervention and progress history | A09–A12, A27 |
| D08 · Outage choice | Administrator previews and chooses freeze or a specific advance | A12–A14, A26 |
| D09 · Populated Sol | All eight planets, principal moons, Belt and frontier have reachable work | A17, A24, A32 |
| D10 · NPC supply | Physical freight, finite production, consumption, services and demand | A23–A24, A32 |

## Checkout audit

The planning audit ran on the changing Sprint 86 branch at `b3be866341d9663009ca56cd1f272678db03b0fd`. Its four tracked changes concerned the CIC scene, overlay, Helm and sensing. The two untracked tests changed during inspection. The handoff check found clean `main` and remote `main` at `006e4e196d65f794dd9c9a567e676830ba65a8f7`, [PR #20](https://github.com/flaxos/spaceship-sim-v3/pull/20). The merged diff adds the Sprint 86 tests, capture fixture, roadmap and evidence. Flax confirmed the CIC handoff. Sprints 87–90 still carry queued status at that revision. Check for later changes at PU-00 without inferring that those rows passed.

**Working** means demonstrated in scenario scope. **Partial** identifies a reusable piece with a gap. **Missing** means the persistent capability was absent at inspection. **Unverified** marks an outstanding acceptance question.

| Capability | Status | Evidence and consequence |
|---|---|---|
| Dedicated scenario process | Working | [dedicated](../../flight_lab/dedicated.py) forwards to [server](../../flight_lab/server.py) and can launch the gateway. [host](../../flight_lab/host.py) also accepts JSON save options. A 60-tick loopback run with no commands demonstrated unattended ticking. Its primary ship stayed stationary. |
| Persistent host lifecycle | Missing | [launch](../../flight_lab/launch.py) and [Helm](../../cockpit/helm.gd) own local sortie processes and restart paths. Persistent clients must join an independent host. |
| Fixed local clock | Working | FlightServer.run polls to monotonic 60 Hz deadlines. Publication normally occurs every third tick with urgent exceptions. [Transport tests](../../tests/test_wire.py) cover backlog, fragmentation and expiry. |
| Shared rate and outage choice | Partial / Missing | FlightServer._advance adds steps from the primary [sector](../../flight_lab/sector.py) cruise setting. No universe anchor, administrative rate arbitration or staged recovery exists. |
| Actor and engineering | Working | [ShipActor.step_dynamics](../../flight_lab/fleet.py) shares motion, limits, docking, tethers, compartments and damage. [ShipSystems](../../flight_lab/systems.py) computes mass, available thrust and actual burn. [Systems tests](../../tests/test_systems.py) exercise consumption and derating. |
| Long-duration systems | Partial | Per-tick state needs classified interval rules for heat, power, battery, crew, leaks, life support, repair, maintenance, timers and sensors. |
| Scenario save, campaign and replay | Working | [Simulation.export_checkpoint](../../flight_lab/simulation.py), [CampaignLedger](../../flight_lab/campaign.py) and [replay](../../flight_lab/replay.py) serve different purposes. [Tactical replay tests](../../tests/test_tactical_replay.py) demonstrate checkpoint provenance and invalidated pending decisions. |
| Arbitrary actor restore | Partial | Simulation.from_checkpoint constructs the manifest first. It can rebuild contacts but only restores saved ships with matching IDs. See the four probes below. |
| Local gravity and docking | Working | [Gravity](../../flight_lab/gravity.py) has circular parent ephemerides, a depth guard and SOI clipping. [Motion](../../flight_lab/motion.py) supports Verlet. [Sprint 24](../../tests/test_s24_ephemeris_theater_and_hulls.py) checks a moving moon and a collar after positioning the ship near it. |
| Real catalogue and multi-body transit | Missing | [Belt theater](../../flight_lab/theater.py) uses local synthetic coordinates and gates. Persistent travel needs physical orbits, smooth forces, adaptive integration and qualified analytical segments. |
| Local assist and manual guidance | Working | [FlightAssist](../../flight_lab/assist.py) stages courses and flies local modes. [Guidance](../../flight_lab/nav_guidance.py) provides braking, flip and scoped CPA projections. [Course tests](../../tests/test_helm_cic_nav.py) cover waypoints, takeover, checkpoint and replay. |
| Strategic planning and approved offline execution | Missing | Nominal acceleration, a fixed flip allowance and up to four via points cannot certify finite interplanetary burns. Saved assist lacks a durable authorization record. |
| Session seats and handoff | Working | [StationManager](../../flight_lab/stations.py) handles claims, neutral arming, cuts and disconnect. [Sprint 74 tests](../../tests/test_s74_multi_client_sync_and_handoff.py) cover gateway recovery, grace, seat transfer and slow readers. |
| Durable ship rights | Missing | Session token checks and selection by existing ship ID do not enforce an account's grants. Simulation.snapshot_for falls back to the primary ship for unknown IDs. Exclude this fallback from persistent access. |
| Existing native and browser transport | Working | [Wire](../../flight_lab/wire.py), [LocalLink](../../cockpit/local_link.gd) and [gateway](../../flight_lab/api_gateway.py) support strict framing, deltas, REST/WS and pairing. [Gateway tests](../../tests/test_api_gateway.py) cover scopes and revocation. |
| World-scale replication | Partial | V3 sends static fleet metadata and an initial view before authentication. The gateway discovers all ships, opens per-ship telemetry and per-principal control links. Current budgets are 16 peers, 128 KiB queued output and 16 KiB lines. |
| Helm and CIC | Working | [Sprint 85 sensing](../../tests/test_s85_fullscreen_cic_and_sensing.py), [Sprint 86 sensing](../../tests/test_s86_smooth_sensing_and_cic.py) and [CIC presentation](../../cockpit/tests/test_s86_smooth_cic_vfx_and_ping.gd) cover scoped observations, frozen tracks, smoothing and quick-ping. |
| Vulnerability and supply | Partial | Existing loaded ships evolve, consume supplies and sustain damage. [Sandbox](../../flight_lab/sandbox.py) uses seeded templates and [salvage tests](../../tests/test_s73_salvage_job.py) prove scenario receipts. Permanent loss, economic dispatch and interstation stock ledgers are missing. |
| Scenarios, tutorials and campaign | Working | The audit loaded 48 [manifests](../../flight_lab/scenarios/manifests), including all 14 campaign missions. [Sprint 84 tests](../../tests/test_s84_onboarding_tactical_pacing.py) separate training RCS from finite stores. |
| Human, hardware and career acceptance | Unverified | The [playbook](../../UAT_PLAYBOOK.md) and evidence ledger distinguish human outcomes from automation. A reported Last Berth dock lacks an exact build and input path. No PU career has been tested. |

### Reproduce before changing behavior

These observations came from disposable in-memory probes on the planning tree. Repeat at a pinned post-CIC revision. Preserve the scenario contract and specify separate persistent expectations.

1. **Extra actor omitted.** Add an extra ship record with a new ID to a continuous fleet checkpoint. Only the two manifest ships return. Restore a typed registry before resolving relationships.
2. **Repeated event.** Save `last_berth_01`, seed 0, immediately after the tick-1200 thermal spike. At 1201 the original measured 432.85 K and the restored copy 572.84 K. The manifest rebuilt the triggered flag. Persist consumed event identities.
3. **Changed random stream.** In `fleet_coop_01`, seed 5, the subsystem seed on `mule_tug` changed from 36 to 5 on restore. Construction uses actor index. Preserve per-entity seeds and stream state across ordering changes.
4. **Unapproved thrust.** In the same fleet, claim, neutralize, arm, engage GOTO_TARGET and advance 40 ticks. Restore a continuous save with default manual disarm. After another 25 ticks the ownerless actor delivered 0.3470 throttle, used 0.150148 kg and travelled 3.897189 m. A direct disconnect yielded MANUAL and zero throttle. Check the ownerless assist path in ShipActor and the explicit resume option in [the fleet test](../../tests/test_fleet.py).

### Evidence boundaries

During planning, 88 existing focused Python tests passed across two runs. Arrival timing, docking guidance and Sprint 85 headless CIC passed. A changing Sprint 86 Python fixture still had one failing assertion at the last planning run. Its later merged [Sprint 86 ledger](../../TEST_EVIDENCE.md) records 307/307 Python tests, 21/21 Godot suites, graphical inspection, three-session crew and reload checks. Use that record for Sprint 86, with human and physical checks still open. Re-establish the full baseline on the implementation commit.

A diagnostic on Python 3.12.3 and an i7-7700K used 120 warm-up steps, 1,200 measured steps, no clients or database, and one snapshot per three steps. Results are preliminary, from the working tree before merge.

| Fixture and seed | Ships | Step p99 | Snapshot p99 |
|---|---:|---:|---:|
| sector_01 · 4 | 1 | 0.489 ms | 0.411 ms |
| fleet_coop_01 · 5 | 2 | 0.729 ms | 1.288 ms |
| squadron_2v2_01 · 27 | 4 | 1.858 ms | 2.780 ms |

A separate 300-step four-ship profile spent 0.381 s refreshing tracks and 0.354 s constructing 100 full snapshots. Each snapshot projected the primary twice. Profile observation candidates and publication as well as physics. The six hull manifests give approximately 187–525 s ideal full-thrust endurance and 4.58–7.07 km/s ideal unloaded main-drive capability with full RCS. Establish a suitable long-duty profile for the 45-minute test.

## Delivery sequence

PU-00 through PU-12 correspond to the approved M0–M12 milestones. W00–W11 refer to workstreams in [PU-1.0 §15](PERSISTENT_UNIVERSE_TDD.md#15-implementation-programme-and-dependency-gates). Parallel preparation permits independent analysis, fixture design and review. Integrate changes serially in the normal checkout under [AGENTS.md](../../AGENTS.md).

### PU-00

**Baseline and contracts · W00 · After CIC handoff.** Reuse the evidence ledger, test harnesses and current source. Trace actor lifecycle, session and ship authority, state ownership, save fields and tick deadlines. Reproduce the four probes. Reconcile CIC and flight guidance on actual main. Prepare independent timing, authority and physics review in parallel. Exit with a clean commit, command list, state inventory, recorded failures, storage budget and reviewed cross-sprint decisions. A01 stays open for repeated checks.

### PU-01

**Runtime and shared clock · W01 · Requires 00.** Retain the selector and scenario adapter. Introduce a separate universe lifecycle, typed registry, tombstones, injectable clock, shared rate arbitration and bounded advancement without clients. Prepare frame fixtures and serializer contracts in parallel. Prove equivalent continuous and segmented runs, rate changes, manual expiry, pause and debt without skipped active boundaries. Reject per-player jumps, scenario resets and training exemptions. A10, A15, A20, A31.

### PU-02

**Frames and astrodynamics · W02 · Requires 00.** Build on SI vectors, quaternions, geometry and local integration. Add the versioned provider, frame transforms, orbital diagnostics, smooth forces, numerical reference path and qualified two-body solver. Prepare regional map inputs and catalogue provenance in parallel. Run independent orbit, singularity, rotation, large-distance and convergence checks. G1 requires these results and the legacy baseline. A01–A05.

### PU-03

**Durable world · W03 · Requires 01.** Reuse serializer coverage and replay fixtures. Add migrations, registry reconstruction, transactional journal, backup, import and staged administrative recovery. Prepare access-control and inventory invariants in parallel. Spawn 100 arbitrary ships, destroy a subset, restore identities and interactions, test two writers, storage failures and corruption, then verify a backup on isolated storage. A11–A15, A25–A26, A31. Repeat recovery with actual burns in 06.

### PU-04

**Private cooperative play · W07 · Requires 01 and 03.** Extend seat arbitration, gateway and client contracts. Add invite membership, ownership, capability grants, revocation, scoped Wire and HTTP/WS, paging and reconnect baselines. Prepare UI fixtures against common schemas in parallel. Prove two accounts can share a ship and transfer a seat. Deny stale commands and unauthorized reads through every transport and cache. A10, A21–A22, A28.

### PU-05

**Hybrid propagation and engineering · W04 plus W05 drive models · Requires 01–03.** Reuse ShipActor, Motion, ShipSystems, compartment, tether and docking rules. Add all six propagation modes, swept encounters, resource intervals and distinct drives. Prepare independent endurance references and profiling workloads in parallel. Compare 24-hour coasts, finite burns, rapid encounters, repeated transitions, service release, offline damage, depletion and permanent loss. A06–A08, A14, A16, A18, A30.

### PU-06

**Navigation and approved autonomy · W05–W06 · Requires 03–05.** Feed the strategic solver through existing terminal controllers. Add immutable candidate versions, bounded approvals, progress cursors, intervention and fallbacks. Prepare timeline projections and recovery injection cases in parallel. G2 requires reconnect and restart with arbitrary ships and approved plans. G3 requires equivalent physical outcomes through a 45-minute disconnected burn, crash, correction, forced hold and restart at stage boundaries. A09–A14, A17–A20, A31.

### PU-07

**Playable Ceres transfer · W08 integration · Requires 06.** Reuse one courier, two station assets, the bridge, Helm plotting, CIC, Engineering and web monitoring. Integrate the [Ceres flight](#ceres-flight) from berth to berth, with a finite service fixture pending full commerce. Prepare interplanetary routes and the human checklist in parallel. Prove real motion, unattended continuation, readable progress, crew intervention and physical capture. Record solo and two-human trials separately. A09, A13, A18–A19, A27–A28, A30.

### PU-08

**Populated system content · W09 · Prepare after 02, integrate after 07.** Reuse assets, hulls, factions and narrative vocabulary. Author the [complete catalogue and regional network](PERSISTENT_UNIVERSE_TDD.md#31-celestial-catalogue), including settlement orbits, ports, visibility, spin, services, producers and consumers. Prepare economic recipes and regional validation in parallel. Check hashes, epoch coverage, hierarchy, sources and viable route candidates for every region. A02, A05, A17, A24.

### PU-09

**Interplanetary careers · W05, W06, W08, W09 · Requires 07–08.** Extend the same journey to departure windows, low thrust, multi-revolution transfers, escape, capture, corrected encounters, alternate stops and moving destinations. Prepare long-route visualization and communications tests in parallel. G4 measures actual arrival position and velocity on Earth–Luna, Earth–Mars, Ceres–Pallas, a Jovian moon rendezvous, Saturn–Neptune and an outer depot. Include multiple drive families and infeasible cases. A17–A19, A27, A32.

### PU-10

**Physical trade · W10 foundation · Prepare after 03, integrate with 05–07.** Carry berth, transfer and salvage receipt rules into finite stores, services, reservations, escrow and settlement. Prepare adversarial transaction tests and station balance in parallel. Convert the Ceres trip to paid freight. Contend for the same berth, stock and payment, interrupt partial service and retry after a crash. Reconcile custody, mass and balances. A16, A23, A25, A31.

### PU-11

**NPC supply and careers · W10 completion · Requires 08–10.** Use the same flight, service and engineering rules for durable commercial actors. Adapt sandbox archetypes to real demand. Prepare regional tuning, narrative consequences and human careers in parallel. G5 requires physical freight, failures, persistent consequences and reconciled 30/90-day supply simulations in every region. A17, A23–A24, A30–A32.

### PU-12

**Integrated acceptance · W08 and W11 · Requires 00–11.** Extend existing smoke, browser, packaging and UAT practices. Finish operations, private hosting guidance, monitoring and rollback. Independently review authority, physics, timing, durability and commerce. G6 requires complete scoped co-op and human desktop/web acceptance. G7 requires performance, soak, upgrade, restore and recovery proof. Reconcile every A01–A32 row and P01–P10 result before release. A26–A32.

## Engineering contracts for review

### One world and one clock

Keep the existing scenario runtime, including its objective order and campaign behavior. Introduce a Python UniverseRuntime with create/load, advance_until, dispatch, snapshot_for(principal, ship_id), checkpoint, preview_recovery, commit_recovery and shutdown boundaries. The runtime owns the world, registry and durable writer. Planners receive immutable snapshots. Clients submit intentions and interpolate authorized projections.

Use an integer logical epoch, rational rates and a fixed boundary index. Derive boundary n as `floor(n × 1,000,000,000 / 60)` ns. Preserve fractional remainder in rate mapping and use 1/60 s for the fixed physics step. Avoid accumulated rounded tick lengths. Convert logical elapsed time to the provider's declared dynamical time using its pinned reference epoch. Display the fictional calendar separately.

- Map monotonic time to a live target. Commit rate changes at the current logical boundary and re-anchor. UTC supplies logs and outage estimates. Never reuse a monotonic reading across reboot.
- Display requested rate, effective rate and debt. Start with 1× and pause. Qualify 4× and 8× under load. Downgrade before close interactions and manual control, reject unsafe acceleration and keep urgent cuts responsive even while paused. At 8× a continuously active group needs 480 updates per wall second, roughly 2.08 ms per update before other costs.
- Consume time and resources once per logical interval. Preserve unpaid scheduling debt, bound catch-up work between network polls and pause visibly if capacity is exhausted. Reject individual cruise skip and theater jumps through every adapter.
- Preserve the legacy order of environment, tracks, command resolution, watch, tethers, actor dynamics, transfers, fleet, narrative and objective. For PU, stage endpoint events by logical time, priority, stable entity ID and durable event sequence. Account for continuous effects on half-open intervals [start, end).
- At each PU boundary resolve safety and revoked rights first, then physical consequences and resource limits, eligible commands, authorized control, service and economic outcomes, commit and publication. A cut precludes new thrust at that boundary. Destruction precludes delivery. Fuel exhaustion cannot duplicate burn completion. Check berth reservations against the service boundary.
- Preserve RNG stream state by universe, stable entity and subsystem. Journal effective inputs, expiry, rate decisions, dependency revisions and accepted planner outputs. Give NPC jobs deterministic selection windows and budgets. Replay the accepted outcome independently of worker latency. Never consume randomness twice on retries.
- Compare a fixed input history through segmented, accelerated, live, unattended, checkpointed and recovered execution. Require exact canonical state and event equality for the same fixed-step build. Across adaptive paths require measured numerical tolerance and identical discrete outcomes. Verify that rendering, projection frequency and subscriber order cannot alter truth.

### Frames and fidelity handoffs

Use one frame-tagged binary64 SI pose per entity at an explicit epoch and frame revision. Prefer a barycentric root with ICRF axes, body-centred inertial and body-fixed frames, orbital radial/along-track/normal axes, port, ship and render-local frames. Catalogue entries carry GM, radius, parent, spin, source, units, validity interval and hash. Pin offline data. Reject cycles, mass double counts and unsupported epochs. Compare with independent [NAIF geometric states](https://naif.jpl.nasa.gov/pub/naif/toolkit_docs/C/cspice/spkezr_c.html).

Keep +X forward, +Y left, +Z up, active Hamilton body-to-world quaternions and the existing [Godot mapping](../../cockpit/frame.gd). Given local-to-root rotation R, translate position by O and velocity by origin velocity plus the transport term ω × (R r). Include origin acceleration and rotating-frame terms in local derivatives. Transform attitude and angular rate at the same epoch. Retain relative precision near a collar. Subtract local origins in Python before packing vectors for Godot. Rebase camera, tracks and predictions together.

| Mode | Rule for entry and advancement |
|---|---|
| ACTIVE | Resolve manual control, docking, close hazards, tethers and complex faults in common-time groups at 60 Hz. Evaluate moving gravity sources at both Verlet endpoints. |
| POWERED | Isolated approved finite burn with qualified engineering and controller samples. Adapt numerical steps between control changes. Integrate delivered thrust, attitude, mass and stores. |
| COAST_ANALYTIC | Qualified two-body motion with safeguarded universal variables, perturbation bounds, cumulative position and velocity budgets and no intervening event. |
| COAST_NUMERIC | Use adaptive full-force dynamics with component tolerances and dense event evaluation when perturbations or uncertainty exceed the analytical budget. |
| DOCKED | Derive pose from port translation and spin. Keep services, crew and engineering active. Inherit port velocity on release. Promote on danger. |
| DESTROYED | Retain a permanent tombstone, model wreck motion and settle physical cargo disposition. Never respawn the same ship identity. |

Use smooth gravity through sphere-of-influence labels. Do not continue through a solid body. Compare analytical segments against [independent two-body cases](https://naif.jpl.nasa.gov/pub/naif/toolkit_docs/C/cspice/prop2b_c.html) and full-force references. Begin with conservative qualification and an independent check. Replace expensive checks with certified bounds and deterministic audits only after measured evidence and an ADR.

Choose the next horizon from scheduled changes, resource limits, solver confidence and swept interaction bounds. Bracket the earliest event, including grazing and double crossings. Materialize every connected actor to that time before resolving interactions. Carry pose, mass, stores, controller state, timers, RNG, damage, relationships, pending effects and plan progress together. Preserve active tick phase. Use processed event IDs and hysteresis to prevent repeated roots and oscillation. Promote uncertain states or pause with a reason. Player presence alone never determines fidelity.

Initial comparison targets are 1 mm and 0.000001 m/s for representable local handoffs, 0.1 m and 0.01 m/s over ten minutes of rendezvous prediction, and max(100 m, 10⁻⁷ of distance travelled) plus 0.1 m/s for 24-hour transit. For analytical two-body cases test relative energy and angular momentum drift ≤10⁻⁹ and period closure ≤10⁻⁷. Separate integration error from frame conversion. Use convergence studies for numerical dynamics, including singular and unbound orbits. Tighten margins near encounters.

### Propulsion, planning and approval

Version chemical, electric/ion, nuclear thermal or advanced, fictional fusion torch and RCS profiles. Validate compatible hulls, propellants, tank masses, power, heat, spool, duty, restart, torque and crew limits. Account for actual force divided by effective exhaust velocity as mass flow. Use the rocket equation only for ideal capability. Bound electric thrust by available power. Retain engineering derating, rotational RCS and G stress. Reject routes outside the documented speed regime.

Classify every timer and store as analytically advanceable, numerically integrated or active-only. Carry battery, heat, leaks, crew demand, oxygen, water, food, repairs, wear and cooldowns through coasts. Split on exact threshold events. Unsupported states promote to higher fidelity. Keep unlimited RCS confined to qualifying legacy lessons.

Use Hohmann and phasing estimates, Lambert branches and departure search as seeds. Refine with constrained finite-thrust shooting, low-thrust spirals, plane changes, escape, capture, gravity assists, corrections and diversions. Validate against moving destinations under full forces and actual ship limits. Match velocity, position and attitude at arrival. Reuse FlightAssist terminal modes and the physical latch controller.

Return bounded, cancellable jobs with time, fuel, balanced, crew comfort and signature alternatives. Expose confidence, uncertainty, reserve margin and expiry. A failed solve must say why. Revalidate the projected current state against the permitted envelope at approval. Expected coasting alone need not invalidate a candidate. Compare controller improvements on matched hulls and conditions using fuel, time, overshoot, reversals, jerk, G, residual and success. Treat 10% median fuel or settling improvement as provisional and reject safety regressions.

Store immutable plan revisions. Move drafts through solving, proposed, approved, queued and executing states. Support holding, completion, rejection, abort, failure, supersession and expiry. Permit one active plan per ship. Approval binds the candidate digest, ship, approver, policy and dependency revisions, time window, offline permission, maximum fuel, impulse, G and temperature, reserves, allowed deviations, emergency options and arrival posture.

Each ALIGN, BURN, COAST, CORRECT, INSERT, RENDEZVOUS, DOCK or HOLD stage needs a stable ID, limits, completion guards and fallback. Persist actual start time, last accounted epoch, delivered impulse, resource use, remaining target, controller state and event cursor. Log every correction. Outside the envelope, alert and use only feasible authorized responses. Cutting thrust cannot guarantee a safe orbit.

### Reconnect and private authority

Separate durable membership, ship grants, ephemeral seat leases and durable plan authority. Retain Helm, Engineering, Ops, Command and Tactical seats. Treat navigation approval and logistics as capabilities. Owners delegate command explicitly. The simulation checks every request, including those from ShipOS, the gateway and watch officers. Advisory language output remains a draft requiring confirmation.

| Situation | Persistent outcome |
|---|---|
| Manual loss, input expiry or backlog | Clear demand, latch cut and invalidate arm. Release disconnected leases and drafts. Expire at the earlier of 250 ms real time or 15 active ticks. Browser refresh grace cannot extend propulsion. |
| Ordinary assist loses its owner | Suspend unapproved control. Continue physical motion and engineering. |
| Approved autonomous burn loses clients | Continue only within durable authorization. Watching or reconnecting must not seize control. |
| Join or restart | Authenticate a fresh session, filter permitted ships, select, receive a scoped keyframe and history, observe, explicitly claim and neutral-arm. Reject stale epochs, sequences, drafts and leases. |
| Hard cut or manual takeover | Zero autonomous thrust, suspend the plan, require deliberate takeover or revalidated resume. A released key cannot resume it. |
| Grant revoked | Invalidate affected sessions, subscriptions, jobs and caches. Default to holding dependent plans for owner review. |
| Destruction | Show durable loss, causes, cargo disposition and eligible replacement. Retain the account and history. |

Propose Wire v4 for persistent connections because V3 validators require strict fields. Keep V1–V3 for scenarios. Send a minimal handshake, authenticate before ship views and page public catalogue and route samples under the 16 KiB budget. Include keyframe, base revision, frame revision and epoch. Resync on gaps or rebase. Preserve acknowledgements and safety events. Coalesce replaceable telemetry only.

Use the [§10 interfaces](PERSISTENT_UNIVERSE_TDD.md#10-protocol-api-and-command-semantics) for REST v2 and WS v2 alongside v1. Include OpenAPI, AsyncAPI and contract tests. Encode long timestamps as decimal strings. Keep out-of-world crew controls immediate and in-world comms separately timed. Use authorized scoped subscriptions instead of opening a gateway link for every NPC.

Use private encrypted transport, hashed revocable credentials and protected gateway identity. Redact secrets. Bound paging, requests and job queues. Test leaks across connection metadata, guessed IDs, stale sessions, caches, browser subscriptions, plans, logs, full-world replay, errors and camera overlays. Keep public ephemerides separate from private contacts. Do not give administrators unrestricted tactical intelligence in ordinary play.

### Storage and outage recovery

The [reference schema](persistent_schema.proposed.sql) is an unapplied proposal. Use numbered, checksummed migrations against disposable copies during future implementation. Review the deployed SQLite library and vendor backports against [SQLite's WAL guidance](https://sqlite.org/wal.html#the_wal_reset_bug). The observed Python library reported 3.45.1. Verify its patch status before qualification.

| Proposal lines | Preserve or change before production |
|---|---|
| 10–33 | Retain universe and catalogue identities. Add generation, exact clock phase, rate history, approved recovery choice and model compatibility. Validate ancestry and data hashes. |
| 34–67 | Add invitation and rotation history, grant IDs, capability revisions, Tactical mapping, revocation and owner membership checks. |
| 68–99 | Kinematics owns pose. Actor state owns controllers, engineering and tank contents. Inventory owns cargo and station stock. Derive mass. Keep berth uniqueness and add reservations, motion and service progress. |
| 100–133 | Version plan identity, manoeuvres, approvals and progress together. The current plan key cannot retain multiple immutable revisions under a single ID. |
| 134–159 | Retain principal-scoped digests. Add aggregate identity, causal and applied-event uniqueness, effective input history, generation and post-commit notification outbox. |
| 160–219 | Add hold capacity across commodities, quantity reservations, lot custody, demand IDs, explicit account owners, escrow and unique business settlement references. |
| 220–242 | Preserve scoped observation provenance and expiry, checkpoint compatibility, recovery generations and checksummed migration history. A user_version stamp alone is insufficient. |

Prefer one local database per universe, one writer and an exclusive process lock. Verify foreign keys, WAL, full sync, integrity, disk budget and catalogue before admission. Keep transactions short. Isolate all new data from disposable build output. Make online or coordinated closed backups, verify restoration separately and retain enough journal for every retained checkpoint.

Validate the principal and request identity first. Return the stored result of an authorized identical retry. Reject changed content under the same key. For new actions check revision and dependencies, stage the transition, then atomically commit command result, changes, events, cursors and affected balances. Acknowledge durable actions only after commit. On failure discard the staged change and pause if continuing is unsafe. Do not publish a rejected state or consume RNG twice.

**Disconnect and outage are distinct.** A running server continues without clients. After any process downtime, remain unavailable to players. Load a verified checkpoint, replay committed history from its high-water mark, invalidate old sessions and present the admin with committed sim time, UTC anchor, unresolved interactions, elapsed estimate and real recovery choices.

1. Preview **freeze** at the recovered boundary or **advance** by an explicit duration or selected rate and elapsed estimate. **Cancel** leaves the server unavailable. A backward clock requires an explicit duration.
2. Run the preview in an isolated generation with the same seeds, dependencies, initial hash and chronology. Report fuel, damage, collisions, losses, deliveries and unresolved work. Suppress external effects. Audit the choice and bind commit to the preview hash.
3. Advance all coupled actors together. Keep active fidelity during close interactions. If capacity runs out, preserve exact staged progress and let the admin continue or freeze there. Never admit players to partial recovery.
4. Publish one verified generation atomically and issue a fresh epoch. Readiness follows committed recovery. Quarantine invalid data and report the loss window when restoring a backup.

For mid-burn recovery commit the accounting cursor, actual delivered impulse, stores, controller remainder and stage state together. Replay confirmed intervals once, continue from the last accounted epoch and never repeat ignition or completion. Kill the process before and after approval, at ignition, mid-burn, at thermal or reserve limits, at stage completion and during staging and publication. Compare against an uninterrupted run with equivalent inputs.

Target zero lost acknowledged actions, at most 30 seconds of unjournalled quiet progress and a five-second active target pending measurement. Track actual loss separately. Never discard a committed settlement to satisfy a checkpoint interval.

### Logistics and settlement

Model finite recipes, station power, workforce, storage, service rates, demand, spoilage where defined and bounded stock-responsive prices. Represent money and commodities in integer minor units. Preserve fractional production and consumption remainders. Derive ship mass from stores. Tank refuelling transfers mass out of inventory once. Explicitly account for manufacturing, waste, relief, losses, rewards and insurance.

The current sector convoy condition can use a global transfer count. Require a specific ship, lot, quantity, contract and destination in persistent play. Reserve source availability, destination capacity, ship hold, berth and funded reward. Load and unload at physical service rates. Persist the custodian and transfer cursor. Expiry or cancellation releases the unused amount once.

Protect three independent identities. A command key handles network retries. A movement key binds an actual transfer interval or receipt. A unique universe, contract, fulfilment and settlement-kind key prevents two users or two different command IDs from paying twice. Settle final movement, receipt, escrow debit, wallet credit and contract completion in one transaction. Preserve cumulative partial deliveries and default to full payment on completion. Failed cargo never appears at destination.

Dispatch persistent NPCs using stock deficits, available suppliers, compatible drives, cost, arrival windows, risks and reserves. Revalidate cached routes against actual departure state. Bound population, planner work and route generation. Construction, retirement, failure and rescue have durable consequences. Adapt cargo, resupply, passenger, salvage, rescue, escort, patrol, survey and maintenance work to actual events.

Require functional traffic at Mercury, Venus, Earth/Luna, Mars and its moons, Ceres/Pallas/Vesta/Hygiea, the Galilean system, Saturn's principal moons, Uranus and its principal moons, Neptune/Triton and Pluto/Charon with outer depots. Verify at least one workable refuelling chain per inhabited region. Begin balance trials around 30–60 facilities and 100–250 NPCs. These are workload proposals. Measure stockouts, waiting times, route failures, economic concentration and commodity and currency flows. Model relief or shutdown when supply fails.

## Ceres flight

**Confirmed first integration route:** two fictional stations orbiting real Ceres. Use a courier with a validated finite persistent drive. For the analytical reference, propose circular coplanar centre radii of 700 km and 1,000 km and GM of 62.62905 km³/s² from [Dawn-derived measurements](https://www.sciencedirect.com/science/article/pii/S0019103518302835). This gives an ideal departure phase lead of 38.94°, transfer time of about 9,837.63 s (2 h 44 min) and combined impulsive Δv of 48.47 m/s. These are test seeds. Finite burns, clearances and arrival must be solved and flown.

1. Join a private universe and select the authorized ship at Ceres Low Depot. Review damage, supplies, available crew and the current clock.
2. Select Ceres High Depot. Compare profiles, reserve margins, course confidence, departure windows and sim/wall arrival estimates. Explicitly approve the offline limits.
3. Undock, clear the moving port, align and burn. Close every client. Rejoin at different stages and compare actual pose, stores and history against a continuously observed control run.
4. Accept a permitted correction or intervene. Let Engineering change a constraint. Take Helm manually or allow the approved final approach. Match position, velocity and attitude and latch using the existing corridor checks.
5. Refuel from finite supplies, exercise both recovery choices on separate test runs and resume the same career. Repeat with paid freight under PU-10.

Exercise unavailable berth, missed window, insufficient reserves, cooling fault, revoked delegation and loss during transfer. A crew must understand how to stop autonomous thrust, what the ship will do next and whether a safe alternative exists.

### Reuse the cockpit

Keep the existing [full-screen CIC](../../cockpit/cic_holotable_overlay.gd) and [3D scene](../../cockpit/cic_tactical_scene_3d.gd). Preserve free pivot, role controls, frozen lost contacts, smoothing, label stability and quick-ping. A waypoint can start a draft. A camera action cannot approve a route. Invalidate interpolation on frame changes and retain authorized selection.

Offer three distinct full-screen contexts in the same shell. The scaled Solar System shows published destinations and opportunities. The orbital view shows regional planes, apsides, manoeuvres, ports and predicted tracks. The tactical view remains sensor-scoped, including uncertainty and age. Keep predicted, observed and stale states visibly distinct.

Extend [Helm plotting](../../cockpit/helm_plot_panel.gd), [BurnTimeline](../../cockpit/burn_timeline.gd) and [DockingScope](../../cockpit/docking_scope.gd). Keep the guidance merged in `1edadf9` and the [native](../../cockpit/arrival_timing.gd) and [browser](../../web_cockpit/js/pages/helm.js) timing semantics. A closing coast estimate assumes no stop. A staged total is measured from staging. A live countdown needs current server progress and a fresh prediction. Suppress unsupported comparisons and stale latch invitations. Extend the existing Python predictor for flip margin, steering, intercept miss, braking reserve, thrust limits and actual versus planned motion.

### Returning after an absence

Use the bridge as the primary return surface. Show elapsed wall and simulation time, effective rate, current location and authority, completed and remaining stages, planned versus actual usage, next event, confidence, alerts and available actions. Keep an account-specific read cursor and a scoped history on desktop and mobile. Suppress advancing estimates during pause or recovery.

> **Hesper · Approaching Ceres High Depot**
> Away 2 h 14 min · Universe running at 1×
> **Coasting · Stage 3 of 6**
> Departure burn complete. One correction used 2.1 kg more than planned.
> Next burn in 18 min 42 s · Estimated docking in 36 min
> Arrival reserves 31% main and 44% RCS. Engineering reports reduced cooling.
> **Review correction** · **Hold plan** · **Take Helm**

Illustrative copy only. Derive the live report from committed events and attributed predictions. Include departure delays, missed windows, approvals, losses and any administrator recovery interval.

## Release evidence

Use the full [A01–A32 acceptance matrix](PERSISTENT_UNIVERSE_TDD.md#16-acceptance-tests-and-evidence-matrix) and [P01–P10 benchmarks](PERSISTENT_UNIVERSE_TDD.md#14-performance-observability-and-operational-targets). All PU cases start unverified. Keep a per-case record with requirement, implementation, exact commit, scenario, seed, machine, versions, command, log, measured outcome and outstanding owner. Record automated simulation, live native integration, graphical output, hardware and human play separately.

- **Compatibility** — keep make play/cockpit, host and dedicated scenario commands, F5 and F9, --sector-save and --load-save, custom paths, `build/saves/<scenario>.json`, campaign ledger, Wire V1–V3, API v1, replays, tutorials and local gates. Run the existing flight, crew, scenario, expanse, bridge, sector, fleet, web and tactical checks. Preserve the Sprint 1 fixture.
- **Import** — use a read-only v1/v2 converter with source hash, validation, explicit frame placement and ownership mapping. Preview totals and unsupported interactions. Reject ambiguity, discard session authority, hold old plans and verify idempotence. Write a new store only after validation. Keep backups with compatible binaries.
- **Performance** — profile legacy and mixed 1× operation, 1,000-body coasts, numerical and powered loads, recovery, planner latency, input-to-display latency, stream sizes, database growth and debt. Report p50/p95/p99 and peaks with the qualified mix. Run seven days at 1×, a 30-day accelerated mix, 30/90-day economies and a real multi-hour unattended trip. Record misses and evidence for any changed target.
- **Reliability** — test crashes, invalid catalogues, disk full, lock contention, corrupt state, interrupted migrations, replay divergence and duplicate requests. Separate health from readiness. Monitor checkpoint age, promotion reasons, solver work, queue age, ledger reconciliation, database and WAL growth, storage pressure, denial counts and recovery progress.
- **Human gates** — repeat onboarding and Last Berth, then solo and two-human Ceres flights. Ask the player to explain overnight outcomes and respond to a fault or loss. Demonstrate mobile monitoring, crew revocation, manual takeover, multiple regional contracts, paid services and continuation after restart. Test 30/60/120 render FPS, 1280×760 and 1920×1080, enlarged text, palette modes, keyboard and physical HOTAS hot-unplug separately.
- **Operations** — document private installation, initialization, invites, credential rotation, backups, restore, recovery, upgrade, rollback and quarantine. Watch storage before long runs. Preserve the failing trace after two bounded attempts and compare with a known-good baseline before choosing repair, redesign or a named deferral.

Completion requires an installable private server and functioning Godot and web clients across the full populated system. A rendering, a successful Ceres trip or a green unit suite alone cannot close the programme.
