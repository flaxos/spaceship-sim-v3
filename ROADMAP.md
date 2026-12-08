# Spaceship Sim V3 · Delivery Roadmap (Now / Next / Horizon)

Status: **Sprints 1–10 local implementation & automated/native verification complete; human UAT, HOTAS hardware & browser/Android companion UI deferred per `AGENTS.md`.** Sprints 1–10 vertical slices (`flight_lab_01` through `fleet_coop_01`/`skirmish_pvp_01`, declarative hulls, Velocity Verlet gravity, safe cruise compression, multi-ship Fog-of-War fleet play, continuous mid-burn checkpoints, Horizon Wire `v=3` static `hello` metadata & lossless keyframe/delta streaming, non-blocking opt-in local-LLM `nl_bridge` HTTP adapter, standby policies, ShipOS chat/phrase confirm, 3D Ops holomap, 3D enclosed cockpit `SubViewport` monitors, and fixed forward non-gimballed railgun / RCS flip-and-burn) are implemented locally on `main` and verified via Python `unittest` and headless Godot smoke harnesses (see [TEST_EVIDENCE.md](TEST_EVIDENCE.md)). Human keyboard/crew/cold-start playtesting, physical HOTAS hardware spikes, graphical focus-clean runs, Astra independent contract review, and Sprint 0 V2 baseline runs remain visibly **NOT RUN / PENDING**. Remaining browser/Android touch UI stays **PROPOSED**.

## 1. Remaining human, graphical & hardware verification gates

Automated Python unit tests (`make flight-test`), cockpit unit checks (`test_cockpit.gd`), and headless native smoke harnesses (`flight-smoke`, `crew-smoke`, `scenario-smoke`, `expanse-smoke`, `bridge-smoke`, `sector-smoke`, `fleet-smoke`) run locally against clean commits. The following non-automated / environment gates remain explicitly open in [TEST_EVIDENCE.md](TEST_EVIDENCE.md):

1. **Uninterrupted graphical approach (optional local check):** Run `make flight-smoke ARGS="--approach --graphical"` without changing window focus on `DISPLAY=:0.0` (earlier `23:24` run failed at `T2314` due to desktop focus changes).
2. **Human solo & uncoached onboarding UAT:** Fly `tutorial_01` (5-min cold-start) and `flight_lab_01`/`02` (`make cockpit`), verify assist takeover feel, declutter readability, and confirm or adjust [ADR-002](DECISIONS.md) arrival bounds (`25 m`, `< 0.5 m/s`, `180` ticks dwell).
3. **Human multi-station UAT (`last_berth_01` & `encounter_01`):** Complete 1 solo multi-panel run and 1 two/three-human run using `python3 -m flight_lab.host --crew`.
4. **Physical HOTAS spike & hot-unplug test:** Run `make cockpit ARGS="-- --device-profile <path>"` on `flax-lab` when physical stick/throttle hardware is connected.
5. **Sprint 0 V2 baseline disposition:** Local V2 baseline probes (`test_rendezvous.py`, `07_docking_test` scripted & two-human) are formally archived as **Superseded / Reference-Only** (`de20f5e` kept untouched; see [TEST_EVIDENCE.md](TEST_EVIDENCE.md)).

## 2. Now / Next / Horizon · Sprint progression from basics to polish

| Horizon | Sprint & brief | Core player outcome | Acceptance fixture & entrypoints | Status / remaining gate |
|---|---|---|---|---|
| **Baseline** | [Sprint 0 · Foundation](SPRINT_00_FOUNDATION.md) | Pin V2 (`de20f5e`), verify budget/workspace, map salvage behavior, freeze Sprint 1 contract | Read-only preflight + archived V2 probes (`Superseded / Reference-Only`) | Closed as reference-only; V2 repo untouched |
| **Sprint 1** | [Sprint 1 · The ship moves](SPRINT_01_MANUAL_FLIGHT.md) | One 3D cockpit, manual inertial flight, cut/coast/yaw/RCS/brake to beacon | `flight_lab_01` (`seed 0`) · `make flight-test`, `make flight-smoke`, `make cockpit` | Automated & headless approach pass; human keyboard UAT & HOTAS pending |
| **Sprint 2** | [Sprint 2 · The ship helps](SPRINT_02_ASSIST_AND_SYSTEMS.md) | Assisted transit (`GOTO`/`HOLD`/`BRAKE`), instant manual takeover, real power/thermal/propellant limits, ShipOS backup terminal | `flight_lab_02` · `make flight-test`, `make flight-smoke`, `make cockpit`, `flight_lab.shipos_cli` | Automated & native headless smoke pass; human feel UAT pending |
| **Sprint 3** | [Sprint 3 · The crew improves it](SPRINT_03_CREW_AND_LAST_BERTH.md) | Two seats (`Helm` + `Engineering`) on two clients sharing one ship; *Last Berth* degraded-bank dock/abort scenario | `last_berth_01` · `make crew-smoke`, two-device `make cockpit` + `--station engineering` | Automated & 2-process Godot `crew-smoke` pass; solo & two-human UAT pending |
| **Sprint 4** | [Sprint 4 · Make it feel finished](SPRINT_04_POLISH_AND_ONBOARDING.md) | HUD hierarchy (`V`), audio/visual thrust & fault feedback, HOTAS curves + hot-plug fallback (`F8`), keyboard nav, HUD-out ShipOS drill, 5-min onboarding | `tutorial_01` & `last_berth_01` · `make flight-smoke`, `test_cockpit.gd` | Automated, `test_cockpit.gd` & HUD-out ShipOS smoke pass; cold-start UAT & physical HOTAS pending |
| **Sprint 5** | [Sprint 5 · More actual game](SPRINT_05_MISSIONS_AND_COMMAND.md) | Data-driven scenarios: Mission 2 (*Rescue/Inspection*) + Mission 3 (*Encounter* with sensor uncertainty, Command Policy & `Ops` seat); single-host runner | `rescue_01`, `encounter_01` · `make flight-test`, `make scenario-smoke`, `flight_lab.host` | Automated & 3-seat `scenario-smoke` pass; crew UAT pending |
| **Sprint 6** | [Sprint 6 · Expanse Flight & Damage](SPRINT_06_EXPANSE_FLIGHT_AND_DAMAGE.md) *([ADR-008/009/011](DECISIONS.md))* | Rigid-body RCS torque + `SAS`, `60 km` `1.2G` torch sector (`expanse_transit_01`) feeding `1–4 km` terminal zone, symmetric subsystem mission-kills (no `hp`), retractable stealth radiators & heat soak, countermeasures, physical salvage/tow tethers | `expanse_transit_01`, `rescue_01`, `encounter_01` · `make flight-test`, `make expanse-smoke` | **Automated & headless `expanse-smoke` pass**; human feel & physical HOTAS UAT pending |
| **Sprint 7** | [Sprint 7 · Standby, Chat & 3D Bridge](SPRINT_07_STANDBY_CHAT_AND_3D_BRIDGE.md) *([ADR-010/011/012](DECISIONS.md))* | Deterministic `Engineering Standby Policies`, ShipOS synced chat + phrase-preview confirmation, 3D `Ops` holomap, enclosed 3D cockpit `SubViewport` panels, manual Expanse RCS `FLIP_RETROGRADE`/`ALIGN_TARGET`, and hull-fixed 0°-gimbal forward railgun | `last_berth_01`, `encounter_01`, `ops_map_3d.gd` · `make flight-test`, `make bridge-smoke` | **Automated & headless `bridge-smoke` pass**; human feel & physical HOTAS UAT pending |
| **Sprint 8** | [Sprint 8 · Belt Sector & Hulls](SPRINT_08_BELT_SECTOR_AND_HULLS.md) *([ADR-012](DECISIONS.md))* | Declarative `hulls/*.json`, multi-station Belt Sector (`30–180 km`), optional Velocity-Verlet local gravity wells, dock refuel/repair persistence, deterministic safe-cruise skip, sector contracts | `sector_01` (`lab_courier`, `heavy_tug`, `corvette_escort`) · `make sector-smoke` | **Automated & headless `sector-smoke` pass**; human multi-leg UAT & Astra review pending |
| **Sprint 9** | [Sprint 9 · Horizon Fleet & FoW](SPRINT_09_HORIZON_FLEET_AND_FOW.md) *([ADR-013](DECISIONS.md))* | Shared `ShipActor` multi-ship fleet (`fleet_coop_01`, `skirmish_pvp_01`), strict TCP Fog-of-War snapshot & event filtering, continuous mid-burn save/restore, stdlib-only `nl_bridge` hook, multi-ship 3D exterior tracks | `fleet_coop_01`, `skirmish_pvp_01` · `make fleet-smoke` | **Automated & headless `fleet-smoke` pass**; human PvP/coop UAT & Astra review pending |
| **Sprint 10** | [Sprint 10 · Wire v=3, Async `nl_bridge` & Audit](SPRINT_10_WIRE_V3_AND_AUDIT.md) *([ADR-014](DECISIONS.md))* | Horizon Wire `v=3` (`hello` static metadata + coalescing-safe keyframe/delta streaming), non-blocking opt-in stdlib HTTP local-LLM `nl_bridge` adapter (`nl_result` deterministic replay), `shipos_cli --ship`, companion `--station` centering, Sprint 9 FOW/tether/buffer audit fixes | `fleet_coop_01`, `skirmish_pvp_01`, `last_berth_01` · `make flight-test`, `test_cockpit.gd`, `make fleet-smoke` | **Automated & headless `fleet-smoke` pass**; human UAT, live LLM UAT, HOTAS & Astra review pending |
| **Long-Term** | [Horizon · Remaining runway](HORIZON_ARCHITECTURE.md) | Browser / Android touch companion station clients (`GL Compatibility` touch presets / optional HTML frontend) | Pending human UAT & explicit UI-stack scope approval | **Proposed runway — staged after human UAT** |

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
- Simulation & wire contract: [Sprint 1 `v=1`](SIM_CONTRACT.md) · [`v=2` Active & `v=3` Phase 2 Addendum](SIM_CONTRACT_V2.md)
- Pilot controls & HOTAS profiles: [INPUT_AND_ASSIST.md](INPUT_AND_ASSIST.md)
- V2 salvage traceability: [SALVAGE_MATRIX.md](SALVAGE_MATRIX.md)
- Verification ledger: [TEST_EVIDENCE.md](TEST_EVIDENCE.md)
- Sprint briefs: [Sprint 0](SPRINT_00_FOUNDATION.md) · [Sprint 1](SPRINT_01_MANUAL_FLIGHT.md) · [Sprint 2](SPRINT_02_ASSIST_AND_SYSTEMS.md) · [Sprint 3](SPRINT_03_CREW_AND_LAST_BERTH.md) · [Sprint 4](SPRINT_04_POLISH_AND_ONBOARDING.md) · [Sprint 5](SPRINT_05_MISSIONS_AND_COMMAND.md) · [Sprint 6](SPRINT_06_EXPANSE_FLIGHT_AND_DAMAGE.md) · [Sprint 7](SPRINT_07_STANDBY_CHAT_AND_3D_BRIDGE.md) · [Sprint 8](SPRINT_08_BELT_SECTOR_AND_HULLS.md) · [Sprint 9](SPRINT_09_HORIZON_FLEET_AND_FOW.md) · [Sprint 10](SPRINT_10_WIRE_V3_AND_AUDIT.md)
- Long-horizon technical runway: [HORIZON_ARCHITECTURE.md](HORIZON_ARCHITECTURE.md)
