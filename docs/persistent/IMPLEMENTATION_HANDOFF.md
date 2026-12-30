# Persistent Universe implementation handoff

**Historical handoff for PU-00 through PU-02, from 15 December 2026.** Gameplay implementation had yet to start when this was written. The [Living Sol sprint status and A3 handoff](LIVING_SOL_ADVENTURES_ROADMAP.md#current-sprint-status) supersede these assignments for current work.

Read [AGENTS.md](../../AGENTS.md), [README](../../README.md), [GDD extension](../../GDD.md#persistent-universe-and-careers), [roadmap](../../ROADMAP.md#persistent-universe) and the active sprint before writing. Use the [programme](PERSISTENT_UNIVERSE_PROGRAMME.md) for delivery decisions and the [technical design](PERSISTENT_UNIVERSE_TDD.md) for equations, content, interfaces and test cases. The three assignments below preserve the original implementation sequence.

## Context to carry forward

- Flax approved the full plan and confirmed the CIC handoff. The first playable transfer connects **two stations orbiting real Ceres**. Full acceptance extends through all inhabited regions and a sustained private career. Preserve D01–D10.
- The original audit used `b3be866` plus active Sprint 86 edits. At documentation handoff, the clean baseline was `006e4e196d65f794dd9c9a567e676830ba65a8f7`, PR #20. The Sprint 86 ledger supersedes its in-progress fixture failures. Sprints 87–90 were still listed as queued. Recheck actual main and incorporate later work without declaring queued features complete.
- Use only `~/games/spaceship-sim-v3`. Check status, active ownership, disk and HEAD before and after each assignment. Leave V2, existing review folders, saves and unrelated edits alone. At handoff there was about 3.1 GiB free. Recheck before packaging, importing datasets or collecting long traces.
- The prior [audit](PERSISTENT_UNIVERSE_PROGRAMME.md#checkout-audit) found four restore issues, tight full-thrust endurance and repeated snapshot construction. Do not use old timing numbers as a clean baseline. Human and hardware proof remain separate.
- Extend Python ShipActor, FlightAssist, nav_guidance, the existing Helm plots and full-screen CIC. Retain the manual arrival work, frozen lost tracks, quick-ping and web cockpit. Do not create a second cockpit or put physics in a client.
- Keep one writer. Astra owns foundations and cross-sprint decisions, Sol owns bounded code and tests, Antigravity can take a cockpit or fixture assignment against agreed interfaces. Use independent Astra review for timing, physics, authority and replay. Follow the normal repository review and merge workflow.
- Track implementation in the existing roadmap and evidence ledger. Associate each result with commit, scenario, seed, models, command and evidence type. Use the [release checks](PERSISTENT_UNIVERSE_PROGRAMME.md#release-evidence) and the complete TDD A01–A32 and P01–P10 definitions. Do not infer human acceptance.

## Design assumptions to review

Approval covers the programme and product scope. These are configurable starting points. Resolve cross-cutting contracts in the decision ledger before the relevant implementation.

| Decision | Recommended starting point | Effect of choosing differently |
|---|---|---|
| Epoch and lore | Barycentric ICRF axes, pinned modern ephemeris epoch and separately displayed fictional year. Reuse V3 factions and original names. | Another physical epoch requires validated coverage. Changing the displayed era primarily affects authored content. |
| Shared time | 1× default, pause and qualified 4×/8× with automatic return to 1× before critical interaction | Higher rates need new throughput and crew response evidence. |
| Private co-op | Default to no autonomous aggression against other players. Keep physical consequences for everyone. | Explicit PvP changes consent and standing-order policy. |
| Loss and replacement | Permanent ship loss, account history retained, configurable basic replacement at a registered berth | Uninsured play is harsher. Insurance requires funded rules and auditable transactions. |
| Revocation | Hold plans dependent on a revoked authorization for owner review | Surviving owner-ratified plans require separate approval provenance. |
| Drive and crew balance | Four main-drive families plus finite RCS. Tune from measured duty, reserves and travel times. | Faster transit changes logistics, supply demand and endurance. Keep physical distances. |
| Communications | Real light delay for distant in-world messages, immediate crew and account actions | Accelerated communications change how quickly information reaches remote ships. |
| Storage and hosting | Private Linux host, encrypted private network and local SQLite with a single writer. Check vendor patch status and disk first. | Another host changes operational costs, latency and backup procedures. Approve new dependencies explicitly. |
| Recovery | Zero acknowledged loss, five seconds active and 30 seconds quiet unjournalled progress targets, seven daily and four weekly verified backups initially | Tighter recovery and longer retention need measured I/O and storage headroom. Every downtime still requires a decision. |
| Physical scope | Orbital services and bounded non-relativistic propulsion | Surface flight or relativistic travel would require separate model and content review. |

## Copyable implementation assignments

### PU-00

**Sol high · Establish evidence and characterize persistence**

```text
Work only in ~/games/spaceship-sim-v3. Read AGENTS.md, README.md, GDD.md,
ROADMAP.md and the active sprint. Read docs/persistent/IMPLEMENTATION_HANDOFF.md,
PERSISTENT_UNIVERSE_PROGRAMME.md and PERSISTENT_UNIVERSE_TDD.md in that directory.
Use the proposed SQL only as a reference. Verify status, HEAD, other writers,
storage and the merged CIC/guidance baseline. Preserve all unrelated work,
existing saves, V2 and review folders. Use no other checkout.

Implement only PU-00 documentation and characterization tests. Leave gameplay
behavior unchanged. Build on the existing programme and roadmap. Record the
actual runtime call graph, state-field inventory, authoritative owners, timers,
RNG, save versions, unsupported relationships and role/intent pathways.
Map A01–A32 and P01–P10 to tests, evidence and open owners.

Reproduce in disposable fixtures the additional ship ID lost on manifest
restore, Last Berth's thermal spike repeated after tick 1200, mule_tug's
subsystem seed changing from 36 to 5, and ownerless thrust after a continuous
GOTO_TARGET restore versus a direct disconnect. Record any change from the
planning observations. Characterize legacy behavior separately from persistent
acceptance requirements. Never require a defect to persist to pass a future gate.

Run focused checks and feasible legacy baseline suites. Report build, scenario,
commands, evidence locations, failures, and checks not run. Prepare decisions
for time, event ordering, frames, state ownership, journal durability,
permissions and protocol compatibility. Hand off for Astra review. Do not
apply SQL, add dependencies, deploy or start PU-01 in this assignment.
```

### PU-01

**Sol high · Universe clock, registry and runtime boundary**

```text
Implement PU-01 after PU-00 handoff and contract review. Use the normal
~/games/spaceship-sim-v3 checkout, AGENTS.md, current active sprint, roadmap,
approved decisions and docs/persistent/. Check status, disk and sole writer.
Preserve all scenario entry points, Wire V1–V3, saves and replay.

Introduce a small opt-in authoritative Python runtime with a typed dynamic
registry, creation manifests, stable IDs, destruction, tombstones, lifecycle,
advance_until, dispatch and scoped read interfaces. Reuse the existing actor and
selector boundaries. Keep scenario objectives separate. Prove no-client ticking
using a test host without enabling a public listener.

Inject monotonic and UTC sources. Derive exact 60 Hz boundaries from integer
indices, preserve rational-rate remainder and expose requested/effective rate,
pause and debt. Reject per-player cruise, legacy gates, tutorial exemptions and
scenario restart paths in persistent mode. Preserve urgent cuts, the 250 ms
real-time manual watchdog and 15-active-tick expiry. Return to 1× before manual
control. No missing mandatory steps or double time scaling.

Test rate changes, 1×/4×/8× and pause, simulated wall-clock jumps, long-duration
drift, 14/15-tick silence, backlog, cut plus arm, disconnected input, arbitrary
registry order, pure reads and segmented versus uninterrupted runs. Recheck
the scenario baseline. Report measured outcomes and hand off for independent
timing and authority review. No migration, deployment or new dependencies.
```

### PU-02

**Sol high · Frames, ephemerides and the Ceres reference**

```text
Implement PU-02 in ~/games/spaceship-sim-v3 after frame contract review and
the previous writer's handoff. Read AGENTS.md, the current roadmap and sprint,
the approved programme and PU-1.0 sections 3, 5, 6 and 16. Inspect motion.py,
gravity.py, docking.py, fleet.py, cockpit/frame.gd and existing orbit tests.
Keep scenario physics compatible. No extra checkout or unapproved dependency.

Implement SI binary64 state tagged with frame, epoch and revision. Support the
barycentric root, body-centred inertial, body-fixed, RTN, rotating ports and
server-side local render origins. Transform velocity and attitude consistently,
including origin motion, spin and acceleration. Validate provider provenance,
hash, units, parent graph, time scale and valid intervals.

Build the Ceres reference with moving circular stations at 700 km and 1,000 km
centre radii. The ideal two-impulse seed is about 9,837.63 s, 38.94° destination
lead and 48.47 m/s total delta-v. These are reference values only. Implement
eccentric/inclined ephemerides, singular-safe diagnostics, universal variables
and a separate full-force numerical comparison path with continuous gravity.

Validate independently using analytical identities and documented JPL/NAIF
fixtures. Cover frame inverses, rotating-port release, 1 AU rebase, one and 100
orbits, hyperbolic, radial and near-parabolic cases, convergence failures and
SOI continuity. Report actual errors, unsupported cases and test evidence for
independent physics review. A reference solution cannot close the playable
route gate. Do not deploy or apply the proposal SQL.
```

Once PU-04 and PU-06 projections are agreed, Antigravity can extend the existing Helm/CIC shell with the Ceres regional plot, approval timeline and return report. Verify no leaked flight inputs, stale estimates, duplicated authority or hidden state. Continue PU-08 through PU-12 after the Ceres checkpoint.

## Original source inventory

The supplied implementation prompt informed workstream coverage and these bounded assignments. Its execution instructions are historical context. Use the current user request, repository rules, roadmap and accepted decisions to determine authorized work.

| Original input | SHA-256 of original | Repository use |
|---|---|---|
| PERSISTENT_UNIVERSE_TDD.md | `40160c3cbbb2092bf026973d23251cdb6f43110110238064a01768917186f14f` | [Technical specification](PERSISTENT_UNIVERSE_TDD.md) with a repository cover note and normalized whitespace |
| ASTRA_CODEX_IMPLEMENTATION_PROMPT.md | `e47636d27145ff8abd0607cdab8a1f78d3fa926ae84b0fa04751eb033bebc200` | Context summarized here and in the programme |
| persistent_schema.sql | `91e8fdc0d3cf0a3e86f5543b08977bfd3ee6bea5ee9d8706ca7dd42bd8ff4393` | [Unchanged proposal](persistent_schema.proposed.sql), outside migrations and unapplied |
