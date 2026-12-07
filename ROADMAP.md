# Spaceship Sim V3 · Delivery Roadmap (Now / Next / Horizon)

Status: **Planning index.** Sprint 1 (`SPRINT_01_MANUAL_FLIGHT.md`) closes onto a local baseline commit before Sprint 2 starts (see [TEST_EVIDENCE.md](TEST_EVIDENCE.md); human UAT, physical HOTAS, and Sprint 0 V2 baseline remain visibly pending). All Sprint 2–5 and Horizon documents are **PROPOSED** blueprints guiding the `/goal` delivery sequence.

## 1. Sprint 1 baseline & remaining non-automated gates

Sprint 1's automated Python suite (`make flight-test`), headless native smoke (`make flight-smoke`), and 18,000-tick timed headless approach (`make flight-smoke ARGS="--approach-only"`) all pass. Remaining human/hardware gates stay visibly tracked in [TEST_EVIDENCE.md](TEST_EVIDENCE.md):

1. **Uninterrupted graphical approach (optional local check):** Run `make flight-smoke ARGS="--approach --graphical"` without changing window focus on `DISPLAY=:0.0` (earlier `23:24` run failed at `T2314` due to desktop focus changes).
2. **Human keyboard UAT:** Fly `make cockpit` (`flight_lab_01`, uncapped and `CEILING=0.3`), verify readability/feel, and confirm or adjust [ADR-002](DECISIONS.md) arrival bounds (`25 m`, `< 0.5 m/s`, `180` ticks dwell).
3. **Physical HOTAS spike:** Run `make cockpit ARGS="-- --device-profile <path>"` on `flax-lab` when physical stick/throttle hardware is connected.
4. **Sprint 0 V2 baseline disposition:** Local V2 baseline probes (`test_rendezvous.py`, `07_docking_test` scripted & two-human) remain visibly `NOT RUN` in [TEST_EVIDENCE.md](TEST_EVIDENCE.md).

## 2. Now / Next / Horizon · Sprint progression from basics to polish

| Horizon | Sprint & brief | Core player outcome | Acceptance fixture & entrypoints | Blocking exit gate |
|---|---|---|---|---|
| **Baseline** | [Sprint 0 · Foundation](SPRINT_00_FOUNDATION.md) | Pin V2 (`de20f5e`), verify budget/workspace, map salvage behavior, freeze Sprint 1 contract | Read-only preflight + isolated V2 probes (`NOT RUN`) | Evidence pack + signed synthetic fixture (approved for S1; V2 local probes pending) |
| **Now (Active)** | [Sprint 1 · The ship moves](SPRINT_01_MANUAL_FLIGHT.md) | One 3D cockpit, manual inertial flight, cut/coast/yaw/RCS/brake to beacon | `flight_lab_01` (`seed 0`) · `make flight-test`, `make flight-smoke`, `make cockpit` | 24 Python tests + full headless/graphical smoke + human keyboard UAT + clean SHA |
| **Next** | [Sprint 2 · The ship helps](SPRINT_02_ASSIST_AND_SYSTEMS.md) *(Proposed)* | Assisted transit (`GOTO`/`HOLD`/`BRAKE`), instant manual takeover, real power/thermal/propellant limits, ShipOS backup terminal | `flight_lab_02` · `make flight-test`, `make flight-smoke`, `make cockpit`, `shipos` CLI | Assist arrives or faults cleanly; manual takeover within 1 tick; thermal/power derating changes thrust; ShipOS shares identical rules |
| **Next** | [Sprint 3 · The crew improves it](SPRINT_03_CREW_AND_LAST_BERTH.md) *(Proposed)* | Two seats (`Helm` + `Engineering`) on two clients sharing one ship; *Last Berth* degraded-bank dock/abort scenario | `last_berth_01` · `make crew-smoke`, two-device `make cockpit` + `--station engineering` | Scripted two-seat contention/handoff/latch + **1 solo** & **1 genuine two-human completion**; 0 thrust/burn on hard latch |
| **Polish** | [Sprint 4 · Make it feel finished](SPRINT_04_POLISH_AND_ONBOARDING.md) *(Proposed)* | Polished HUD hierarchy, audio/visual thrust & fault feedback, HOTAS curves + hot-plug recovery, keyboard navigation, HUD-out ShipOS drill, 5-min onboarding | `tutorial_01` & `last_berth_01` · cold-start UAT + fault-injection smoke | Independent 5-min cold-start flight, 10–15 min *Last Berth*, recorded HUD-out ShipOS recovery & HOTAS unplug/replug |
| **Expansion** | [Sprint 5 · More actual game](SPRINT_05_MISSIONS_AND_COMMAND.md) *(Proposed)* | Data-driven scenarios: Mission 2 (*Rescue/Inspection*) + Mission 3 (*Stylized Encounter* with sensors, Command Policy & `Ops` seat); single-host packaging | `rescue_01`, `encounter_01` · schema validator + scenario smoke + solo/crew UAT | Second & third missions share identical physics/authority; sensor degradation affects tracks; Command Policy enforces authorization |
| **Long-Term** | [Horizon · Complete the vision](HORIZON_ARCHITECTURE.md) *(Blueprint)* | Multi-hull fleet schema, local gravity & orbital frames, multi-ship coop/PvP interest filtering, optional NL phrasing adapter, full 3D art & mobile station path | Dedicated server + multi-ship headless harness + Godot 3D cockpit | Staged per-milestone only after Sprints 2–5 prove the single-ship loop fun |

## 3. Anti-regression invariants (closing V2 failure classes permanently)

Every sprint inherits these non-negotiable gates from `GDD.md` ("What V2 taught us") and [SALVAGE_MATRIX.md](SALVAGE_MATRIX.md):

| V2 failure class | V3 structural invariant | Enforcement across Sprints 2–Horizon |
|---|---|---|
| Silent autopilot/target loss & overnight drift (`#204`, `#205`, `#225`) | Assisted modes and Command Policies emit bounded intents inside Python's tick and must terminate in goal reached, manual takeover, or an explicit reasoned fault within fixture limits. | `assist`/`policy` state machines require terminal reasons; smoke tests verify `target_lost`, `insufficient_fuel`, and `timeout` faults. |
| Multiple views with inert controls & missing hull systems (`#395`, `#396`, `#397`) | Add new station panels only when a role creates distinct physical decisions; validate every hull/scenario manifest at load time against required systems. | One vertical slice per station (`Helm` S1, `ShipOS` S2, `Engineering` S3, `Ops` S5); automated input→server→display correlation per panel. |
| Stale reconnect poll loops & seat state disagreement (`#393`, `#417`) | One subscriber lifecycle per TCP connection; `epoch` + monotonic `revision`; pure read projections; public ship state identical across every connected seat. | Multi-client smoke compares `Helm` and `Engineering` snapshots field-by-field after claim, handoff, disconnect, reconnect, and restart. |
| Stored-energy drift & 0% display / 20% thrust (`#419`, `#426`) | Single authoritative ledger in Python; `requested`, `available`, and `delivered` remain distinct fields; cut and hard docking latch zero all outputs and halt fuel debits. | Analytic conservation tests (`fuel_start - fuel_end == integral(burn_rate * dt)`) and post-cut / post-latch zero-debit assertions. |
| Earned vs inferred human proof (`#418`, `#429`) | Automated sim, native injected smoke, hardware tests, and human UAT live in separate rows of `TEST_EVIDENCE.md` tied to exact commit SHAs. | No sprint exits on CI/scripts alone; human playtest notes (`saw / felt / blocked`) required per milestone. |
| Implicit tick order & state-mutating caches (`simulator.py` / `ship.py` / `runner`) | Fixed single-pass tick order (`disconnects -> arbitration -> assist/policy -> power/thermal -> propulsion -> integrate -> sensors -> snapshot`); snapshots never mutate simulation state. | Double-read purity tests and deterministic replay (`flight_lab.replay`) at 30/60/120 FPS remain mandatory gates. |

## 4. Governance, workflow and ownership split

- **Branch & scope discipline:** Keep work local until Flax explicitly requests branch publication. Never track `build/`, `.godot/`, `.venv/`, or vendored dependency trees. Keep V2 untouched.
- **Anti-loop rail:** After two bounded attempts on the same symptom, stop editing blindly — save traces, compare against known-good baselines, run an independent review, and choose `repair`, `narrow redesign`, or `park with owner/date`.
- **ADR discipline:** Any change crossing sprint boundaries (wire version, mass/propellant law, takeover rules, network auth, scenario schema) requires an entry in [DECISIONS.md](DECISIONS.md) before implementation.
- **Role / model split (per `AGENTS.md`):**
  - `GPT-6.2 Astra xhigh`: architecture, contracts, ADR decisions, independent timing/authority/physics reviews, and root-cause analysis on stalled symptoms.
  - `GPT-6.2 Sol high`: bounded Python/Godot vertical-slice implementation, fixtures, and integration wiring.
  - `Antigravity`: bounded cockpit, HUD, tool/smoke, or test slices matching agreed contracts and acceptance evidence.
  - `Flax`: flight-feel sign-off, threshold decisions, hardware testing, and milestone priority shifts.

## 5. Living document map

- Vision & north star: [GDD.md](GDD.md)
- Quickstart & UAT guide: [README.md](README.md)
- Architecture & cross-sprint decisions: [DECISIONS.md](DECISIONS.md)
- Simulation & wire contract: [SIM_CONTRACT.md](SIM_CONTRACT.md)
- Pilot controls & HOTAS profiles: [INPUT_AND_ASSIST.md](INPUT_AND_ASSIST.md)
- V2 salvage traceability: [SALVAGE_MATRIX.md](SALVAGE_MATRIX.md)
- Verification ledger: [TEST_EVIDENCE.md](TEST_EVIDENCE.md)
- Sprint briefs: [Sprint 0](SPRINT_00_FOUNDATION.md) · [Sprint 1](SPRINT_01_MANUAL_FLIGHT.md) · [Sprint 2](SPRINT_02_ASSIST_AND_SYSTEMS.md) · [Sprint 3](SPRINT_03_CREW_AND_LAST_BERTH.md) · [Sprint 4](SPRINT_04_POLISH_AND_ONBOARDING.md) · [Sprint 5](SPRINT_05_MISSIONS_AND_COMMAND.md)
- Long-horizon technical runway: [HORIZON_ARCHITECTURE.md](HORIZON_ARCHITECTURE.md)
