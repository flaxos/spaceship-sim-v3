# Living Sol: Adventures & Consequences
## Spaceship Sim V3 — persistent universe gameplay, pacing and cinematic expansion

The [GDD](../../GDD.md) sets the product direction. The numbered sections preserve the design and acceptance criteria from the 30 December 2026 plan, based on main `bbbdcec` and [PR #145](https://github.com/flaxos/spaceship-sim-v3/pull/145). Tuning proposals remain provisional until measured.

## Current sprint status

| Sprint | Delivery status | Evidence or dependency |
| --- | --- | --- |
| [A0](#a0--experience-baseline-current-state-reconciliation-and-design-contracts) | Baseline recorded | Fresh Ceres freight and passenger traces with an isolated starting save and repeatable harness. [A0/A1 report](LIVING_SOL_A0_A1.md) |
| [A1](#a1--first-hour-career-progression-and-meaningful-decisions) | Starter career slice merged | Guided freight and passenger voyages with custody, settlement and SQLite rejoin. [PR #147](https://github.com/flaxos/spaceship-sim-v3/pull/147) |
| [A2](#a2--context-aware-encounter-orchestration) | Automated gate passed | Civilian encounter catalogue, schedule, outcomes, survey, rescue and repeat yard with live two-owner and native-render evidence. [A2 report](LIVING_SOL_A2_RATIONS_WATCH.md) |
| [A3](#a3--authored-journeys-and-systemic-aftermath) | Automated gate passed | Three complete desktop journeys and twelve reusable encounter templates. [A3 acceptance evidence](#a3-automated-acceptance) records client coverage and open human and physical Android checks. |
| [A4](#a4--voyage-life-crew-return-brief-and-interruption-handling) | Automated gate passed | [Titan–Enceladus, Ceres Low–Hygiea, and full A4 voyage life](LIVING_SOL_A4_PASSENGER_WATCH.md): destination-condition advice, captain-confirmed berth bookings (zero offline auto-spend), coast updates, significance-grouped notices, Quiet Mode, Return Brief, ShipOS parity, SIGKILL+Freeze restart equality, Chrome `390×844` touch, and native Godot Main Menu/Trade. Physical handset and human play remain open. |
| [A5](#a5--busier-distinctive-sol) | Automated gate passed | [Ceres, Tycho-Hygiea, Saturn & Jupiter hubs](LIVING_SOL_A5_DISTINCTIVE_SOL.md): recurring original people, simulation-derived port news/traffic/deliveries, Jovian & Saturn projects/rotations/contracts, 14 validated encounter templates, LOD-budgeted 3D hub silhouettes/cranes/commissioned bays (RTX 3060 `59.9 FPS` matched before/after proof), Chrome `390×844` & Godot/Android hub bulletins, and ShipOS `portnews`. Physical handset and human play remain open. |
| [A6](#a6--career-balancing-economies-of-attention-and-replayability) | Automated gate passed | [Full five-seed entry + upgraded career progression, 5-day NPC soak, anti-exploit hardening, real stock hull specs, deep-Sol T3 science, calibrated racing, and admin-controlled `RELAXED`/`STANDARD`/`DEMANDING` career profile](LIVING_SOL_A6_CIVILIAN_CAREERS.md). Human play and physical Android acceptance remain open. |
| [A6M](ANDROID_FLIGHT_PARITY_PLAN.md) | Automated & packaged gates passed — physical handset UAT open | M0–M3 touch navigation, momentary Helm, full role-by-role civilian parity (Comms/Encounters, Black-Box decode, Fleet Role Ops, Standing Orders, Observer RBAC, Reconnect), Chrome agreement, and signed `1.3.0-vc6` APK verified on host. Physical Android handset acceptance remains open before A8 release. |
| [A7](#a7--cinematic-title-sequence-a-ship-with-a-story) | Automated & native PC gates passed | [Gameplay-derived 36 s 6-shot opening sequence (`IRON IN THE DUST`)](LIVING_SOL_A7_CINEMATIC_OPENING.md): isolated CS-08 `seed=707` replay + 12 s 3-shot multi-manifest immutability proof, original in-repo audio/fonts, `5.57 MiB` Ogg Theora+Vorbis master + `243 KiB` poster fallback, responsive non-blocking Main Menu with skip/mute/reduced-motion/reduced-flash + clean hide/reopen lifecycle (RTX 3060 Vulkan `27/27` live playback). Physical Android & human review remain open. |
| [A8](#a8--vertical-campaign-integration-shakedown-release-and-handover) | Automated, native PC & packaged APK gates passed — human & physical handset UAT open | [End-to-end release shakedown & honest release ledger (`1.4.0-vc7`)](LIVING_SOL_A8_RELEASE_SHAKEDOWN.md): continuous fresh-to-developed Sol career (`The Last Shift`, declined encounter, earned `cargo_pod` refit, company founding, `SIGKILL`+`FREEZE` recovery, Return Brief, revisit aftermath, live Chrome + Godot Main Menu, `CAPTAIN`/`CREW`/`OBSERVER` RBAC, legacy save migration, 24 h NPC soak), original modes regressed, mobile observer stale-frame fix, RTX 3060 Vulkan baseline (`59.9–60.0 FPS`), signed upgrade-compatible `1.4.0-vc7` APK. Final release sign-off remains open pending human PC & physical Android UAT. |
| [A9](#a9--godot-engine-modernization) | Dual-compatible & `4.8-stable` verified — host cutover awaits SSD headroom; `GameDirector` parked | [Godot `4.4.1` -> `4.8-stable` audit, matched RTX 3060 benchmark, Android `36.1.0` export proof, rollback path & separate Linux `GameDirector` evaluation](LIVING_SOL_A9_GODOT_MODERNIZATION.md): explicitly pinned `GodotPhysics3D`, upgraded `export_android_apk.py` for `4.4`/`4.8` SDKs, verified zero regressions across all 8 shaders/touch/A7/A8 suites with `-30%` to `-73%` lower RTX 3060 `p99` frame times and signed `1.4.0-vc7` APK continuity on `/dev/shm` while keeping host `4.4.1` intact. MIT `GameDirector 0.1.0` verified deterministic frame capture on Linux but parked due to `gd take` post-capture hang (`RC=124`). |
| [A10](LIVING_SOL_A10_SHIPOS_MODERNISATION.md) | **Automated, native PC & packaged APK gates passed — human & physical handset UAT open** | [ShipOS Operational Interface & STE-300 Modernisation (`A10.0–A10.6`)](LIVING_SOL_A10_RELEASE_EVIDENCE.md): `A10.0` surface inventory (`PR #178`), `A10.1` STE-300 bank + Excel exporter (`PR #179`), `A10.2` unified ShipOS Industrial design system (`PR #180`), `A10.3a` primary `/universe` operational retrofit (`PR #181`), `A10.3b` Hull/Subsystem schematic, remaining web stations & ShipOS summary (`PR #182`), `A10.4` shared `shipos_messages_en.json`, `>= 48×48 dp` Android touch HUD, Godot/Android parity & signed `1.5.0-vc8` RC APK (`PR #183`), `A10.5` observable STE-300 tutorials, career opener, hubs, story arcs & encounters (`PR #184`), `A10.6` copy governance v2 (`lint_review_queue.json`, Web↔Godot SHA-256 sync, zero unsafe DOM sinks), CI wiring, `+40%`/`200%`/RTL Chrome gates, matched `after` visual proof (`0` sub-48px buttons, `0 px` overflow), and Living Sol shakedown (`PR #185`). Human 2-second trial and physical Android handset UAT remain explicitly OPEN. |

**Open acceptance and performance.** A2 human play and physical Android acceptance remain open. The sustained A2 load and desktop measurements passed their automated gate. Orbital frame hitches remain intermittent. [PR #159](https://github.com/flaxos/spaceship-sim-v3/pull/159) removed duplicate checkpoint serialization. Its merged-main CI passed the 120 ms median checkpoint budget, and the 80 ms local target remains open. See the [verification ledger](../../TEST_EVIDENCE.md#living-sol-adventures-a2-and-checkpoint-follow-up) for scope and results.

### A3 kickoff checklist

1. Start with **The Last Shift** at Ceres. Write its beat graph and role variants using existing freight, rescue, hails, receipts and dockyard services. Map the normal delivery, player assistance and relay branches, including decline, expiry, partial completion and reconnect.
2. Use one disposable Sol save and ordinary player entry points to prove the whole chain before expanding. Verify real movement, cargo and service changes, exactly-once rewards and a later arrival at the changed port. Record the commit, seed, entry point and observed results.
3. [The Quiet Lantern](LIVING_SOL_A3_QUIET_LANTERN.md) extends the same journal and validation to Ceres-to-Tycho science and freight. [Bread and Water](LIVING_SOL_A3_BREAD_AND_WATER.md) connects Saturn market, passenger and fleet work, and the catalogue now has twelve current templates. Record browser, native, physical and human evidence separately against the [A3 exit checks](#a3--authored-journeys-and-systemic-aftermath).

## 1. The experience we are building

A working captain living in a populated Solar System. You choose work, fly a believable spacecraft, meet people, build a reputation, come home with a story, and eventually operate a small fleet. Your friends can join the bridge or fly in company. You can check a long voyage from Android during the day and take the Helm on PC that evening. Routine operation may be delegated; the interesting decisions belong to the player.

**The design change:** the simulation has grown faster than the game loop. Weathering a difficult arrival, rescuing a stranger, negotiating a delay, deciding whether a detour is worth it, and watching a station change should be memorable events rather than merely successful API calls. The game must be enjoyable as a solo captain and richer with crew. Players who prefer quiet civilian careers should remain welcome.

### Four interlocking loops

1. **Minute to minute:** read the situation → choose an intent → see the ship respond → receive meaningful feedback → decide again. Fly manually or delegate routine piloting to ShipOS. No menu archaeology for the next obvious action.
2. **One voyage:** choose a contract and route → prepare people, cargo and supplies → depart → encounter an opportunity or problem (or have a peaceful transit) → arrive/resolve/abort → get paid or recover a partial result. See what changed.
3. **Several sessions:** earn trust and cash → learn a new route or recurring character → improve a ship/company → unlock better work → return to a changed port. Maintain meaningful tradeoffs and multiple viable professions.
4. **Persistent world:** real time and NPC movement cause deliveries, shortages, delays, relief work and changing local stories; player actions enter the same economy and reputation system. The player is a participant in Sol, not the centre of every event.

**Promise:** a fresh pilot can enjoy a satisfying first 15 minutes, a full hour has a beginning/choice/outcome/story, and returning the next day is interesting even when the destination has not yet been reached. Do not globally shorten physical journeys, fake a docking, invent resources, or create personal time acceleration in a shared PU.

## 2. Reuse, do not rebuild

| Existing capability (reported shipped) | Use in this expansion |
|---|---|
| PU-31: interactive hails, customs, distress, black boxes | Chain hails and recovered evidence into adventures; existing dialogue and permission rules |
| PU-36: SQLite-backed `AmbientEventDirector`, four ambient types, cadence/pause | Evolve candidate selection, variety, scheduling and outcome persistence; no second unrelated event scheduler |
| PU-37: `SectorCrisisDirector`, shortages, blockades, mineral rushes, rescue | Connect crises to real station/NPC state and player-visible opportunities |
| F-01–F-04: first-15-minute opener, chatter/payoff cards, risk/reward, six faction arcs | Review the actual player experience; connect and rebalance these first |
| Living Sol #137–142: finite economy, crews, maintenance, companies, passengers, parity | Real work, settlement consequences, crew motivations and mobile choices |
| #143–145: sixteen hulls, research/racing, escorts, tenders, map and Creation Suite | Distinct career styles and visible traffic; reuse the existing fleet |
| CS-02/03/04/08: mission editor, story graph, admin Director, Proving Grounds and Replay Director | Author and validate content, isolated rehearsal, recorded footage and camera paths |
| Sprint 42 live 3D title backdrop; Sprint 77 replay theatre | Extend current menu and replay presentation rather than replace launcher |

Primary code-entry map (inspect current implementations first): `flight_lab/universe/events_director.py`, `comms.py`, `crises.py`, `story_arcs.py`, `career_opener.py`, `atmosphere.py`, `npc_logistics.py`, `supply_network.py`, `crew_ops.py`, `company.py`, `passengers.py`, `trade.py`, `fleet_ops_phase_b.py`, `ceres_world.py`, `gateway_v2.py`, `pu_shipos.py`; `flight_lab/creation/{mission_editor,story_linter,director,proving_grounds,pack_manager}.py`; `cockpit/menu/main_menu.gd`, `cockpit/replay_theatre.gd`, `cockpit/orbital_transfer_panel.gd`, `cockpit/pu_client.gd`, `web_cockpit/js/pages/universe.js`. These are orientation points, not instructions to edit every file.

Read [GDD](../../GDD.md), [ROADMAP](../../ROADMAP.md), [working rules](../../AGENTS.md), [PU programme](PERSISTENT_UNIVERSE_PROGRAMME.md), [Living Station Development](LIVING_STATION_DEVELOPMENT.md), [Living Sol and Creator Parity](LIVING_SOL_AND_CREATOR_PARITY.md), [Creator parity matrix](CREATOR_PARITY_MATRIX.md), and current TEST_EVIDENCE. Distinguish code, CI, live game, mobile device and human acceptance. Do not assume all functionality is enjoyable or usable because automated checks passed.

## 3. Design contracts

### 3.1 Adventures as content, not random interruption

Use one authoritative lifecycle in the existing event/story machinery. Terminology below specifies semantic requirements, not a mandatory new schema.

- **Opportunity template:** stable id/version, authored narrative beats, region/anchor restrictions, eligible ship roles and crew capacity, prerequisites, local economic/traffic/faction context, tags, safety category, offer/decision windows, cooldown, resource/custody prerequisites, objectives, choices, explicit success/partial/decline/expiry outcomes, next-beat references, visible consequence and localisation copy.
- **Opportunity instance:** stable ID/seed, template version, actual participant/port IDs, created time, visible evidence, state (eligible, offered, accepted, active, resolved, declined, expired), assigned player(s), phase, optional negotiated intent, journal cursor, reward/reservation IDs, outcome, next follow-up. Never rewrite an active instance when content versions change.
- **Candidate selection:** use plausible services, ports and nearby discoverable entities as anchors; select contextual candidates on bounded scheduler intervals, with seeded randomness and persisted cooldown/history. Record why selected/rejected for diagnostics (admin only), and deterministic tie-breaking. Existing real NPC travel or seeded authored participants should be accounted for by the server; do not teleport contacts or show entities outside legitimate player knowledge.
- **Pacing:** peaceful routes, normal work and background chatter count as content. Limit the number of unresolved personal offers. An opportunity can be ignored. Avoid piling priority offers onto tutorials, difficult arrivals, or other high workload. Deduplicate across reconnection, two seats and multiple ships in an account.
- **Author and validate:** extend CS-02/03 content validation, rehearsal and packs where it fits. An authored set piece can be selected procedurally with different characters, locations, cargo and outcomes. New data, not duplicated Python conditionals, should deliver most future variety. Reject unreachable objectives, impossible roles, hidden prerequisites, impossible journeys, dangling IDs, unbacked rewards and cycles with no exit.
- **World vs personal:** world events continue on shared time; personal notification cadence/preferences affect presentation, not existence. High-risk choices are clearly signposted. Do not introduce punitive offline-only scripted surprises, pause the physical world for a personal prompt, disclose hidden contacts, or retroactively give an offline player a choice they did not make. Existing offline vulnerability remains. Default unattended policy holds, records, or defers decisions within previously authorised limits; expires safely when a deadline passes.

### 3.2 Encounter catalogue and authored chain starters

At least three authored multi-stage adventures and twelve modular opportunity templates by the end of the first content wave. Additional templates are welcome only when they contribute variety. Use existing credits, named crew, physical entities and economics rather than rewards that exist independently of the world.

| Family | Example situation | Meaningful choice | Real consequence |
|---|---|---|---|
| Routine commerce | Delayed consignment on same route | Wait, accept replacement work, return with different stock | Profit, delivery queue, recipient reserve |
| Salvage/rescue | Damaged courier calls for assistance | Respond, relay to a tug, or continue | Survivor/cargo custody and reputation |
| Science | Survey instrument detects unexpected anomaly | Investigate now, transmit a partial observation, return with specialist hull | New survey lead and payment based on existing objectives |
| Crew & ship | Watch officer reports fatigue or a developing maintenance issue | Reschedule, rest, take an affordable service stop, assign relief | Service cost, departure timing, crew condition |
| Civilians | Passenger missed a connection or a clinic needs supplies | Divert, delegate onward transport, decline | Passenger journey, fare/contract outcome, local service |
| Factions | Negotiation / inspection paperwork discrepancy | Explain, pay legitimate fee, decline or visit another port | Reputation, future access and contract options |
| Exploration | Unidentified but plausible beacon/chart entry | Investigate, mark it for later, share positionally available information | Discovery log and new opportunities |
| Celebration | A race, guild event, convoy arrival or relief success | Participate, work nearby, spectate | Port news, contracts, social texture |
| Hazard/weather-like space danger | Forecast radiation window or industrial accident | Change plans, choose shelter, wait, continue within approved constraints | Delays, equipment service, supply demand |
| Fictional conflict aftermath | Survivors and wreckage following a distant skirmish | Rescue, salvage with permission, leave area | Visible aftermath, repaired services, relationship change |

Do not use a distant event as an excuse to change combat physics or engineering rules. Existing conflict scenarios and consequences remain valid game abstractions.

Three example authored chains:

**A. The Last Shift (Ceres; accessible civilian).** A legitimate ice freight job normally pays on arrival. A message from a stranded service tender offers a time-bounded alternative; the player can offer assistance, relay it to an available NPC, or deliver freight as planned. On rescue, the recipient supplies a traceable black-box lead. Later the depot needs a real replacement component; supplying it commissions or restores service. On the second arrival a known worker recognises the player and the station actually operates differently. Decline path leaves a plausible NPC resolution or unresolved demand, not a mandatory penalty.

**B. The Quiet Lantern (Belt to Tycho; investigation).** Recover a damaged recorder from an existing wreck/event; dock and decode through established comms. A contact offers a choice of two legitimate follow-ups: a survey of a reported anomaly, or hauling replacement parts to a damaged facility. Both are substantive; the reward and follow-up depend on the chosen role. A later faction negotiation refers to the actual result. No scripted discovery reveals hidden state to unauthorised seats.

**C. Bread and Water (Saturn/Jovian commerce; company career).** A refinery or settlement's production interruptions create finite shortages and a temporary relief contract. The captain can move the load personally or charter an eligible company ship. Passenger and crew needs compete for existing capacity. NPCs also contribute. Real deliveries clear the shortage, unlock a follow-up job, and change port news, traffic and prices. A missed opportunity resolves with a documented partial/failure path, not an impossible world.

Each chain needs written beat graph, expected routes/duration, role variants, decline/expiry, interruption/recovery rules, presentation and tests. Use distinct original characters and locale-specific voice, not generic quest text or borrowed TV characters. Reuse existing original faction names.

### 3.3 Player-facing presentation

- One actionable mission card with current task, why it matters, next action, time/deadline and consequence. Show the source of new opportunities in Comms or Events; never require repeated attention to multiple drawers.
- **Watch log on return:** last completed leg, current location, noteworthy events, crew and reserves, offers that expired, choices that remain, and a direct action to continue. Filter notification severity and keep actionable items separate from chatter. Include a quiet-mode switch.
- A readable story journal with people, locations, past decisions and next leads. Explain why an offer is available; show delay/price impacts in everyday terms instead of internal IDs.
- All actionable features must function in native Godot, Chrome (crew stations / universe), Android touch and appropriate ShipOS backup commands via shared intents. Mobile use is concise and touch-first, not a desktop clone. No client-side duplicate state, private-data disclosure, dead buttons, or silent denials.
- Show station traffic and infrastructure progress in-world: recognizable hulls with distinct silhouettes, moving traffic along real world records, illuminated windows and beacon patterns, cargo cranes and commissioned project features. Scale rendering with distance and budget; do not add decorative simulated entities to the authority model. Art is original; existing assets first, then targeted high-quality hero assets.

## 4. Balance philosophy and proposed measurements

Preserve finite resources, inertial flight/orbits, shared clock, existing drive abstraction, persistent custody, wages, wear, passengers and meaningful ship capability. Balance experience through job availability, conservative autonomy, interface friction, pacing, pricing, recovery and choice of work. Use data/config for tuning; never quietly change established laws or save meaning to make a fixture pass.

| Measure | Proposed trial target | How to evaluate / caveat |
|---|---|---|
| First action | Within 60 s from fresh career start | Normal inputs; opening menus and reading brief counts |
| First rewarding milestone | Within 10–15 min of active play | Existing local opener; milestone may be paid delivery or substantive progress if a real transfer is longer |
| First-hour meaningful play | 3–6 deliberate decisions, at least one completed short loop and follow-up lead | Count meaningful route/job/crew choices, not clicks; not a timer that forces interruptions |
| Busywork | Routine 2–4 actions from arrival to next job, fewer on repeat routes | Compare novice and repeat run; don't eliminate deliberate authorisation |
| Quiet travel | No mandatory chore every minute; optional opportunities at relevant moments | Distinct quiet routes, active sessions, and real-world offline time |
| Early economics | A competent routine trip covers expected fuel, wages, fees and wear with a useful surplus | Compare actual net rather than gross; every profession has viable entry route; fair partial/no-double pay |
| Failure/recovery | Non-catastrophic mistakes usually have a plausible fallback | Explain cause and recovery option; high-risk losses remain possible |
| Difficulty | Three profiles for scenario/opportunity availability and coaching (Relaxed, Standard, Demanding proposal) | For shared PU, profile is offered contracts/assists, not individual physics/time. Admin controls global difficulty, existing saves keep defaults. |
| Replayability | Same start, different seeds yield varied but coherent paths | No unfair duplicate crises; authored arcs remain identifiable |
| Long-haul use | A returning player can interpret state and resume within 60 s | With an actual reconnect/restart and appropriate permissions |
| Co-op value | Two players have genuinely distinct simultaneous tasks during a complication | Solo delegation remains viable; testing with simulated clients separate from actual human crew |

Collect versioned opt-in local play traces (no raw secrets/chat content), structured timestamps, decisions, HUD affordance, trip cost, result, failure reason and story payoff. Start with paired baseline vs proposed profiles, test several seeds and three play styles (solo assisted, manual/crew, mobile check-in). Record observed values and report failed or untested goals honestly. Do not tune to hit all numeric targets mechanically; human playtest is the definitive comfort and fun check. Ship successive tested improvements without waiting for routine user UAT; preserve a queue of human tests.

## 5. Delivery sequence

A large programme, not a one-feature prototype. Each sprint is a full end-to-end loop with regressions, demonstrated input/output, save/reconnect and consequences. Dependencies are gates, not excuses to restart the architecture. Continue through approved sprints when budget permits; park a blocking issue after two bounded attempts and advance independent work.

### A0 — Experience baseline, current-state reconciliation and design contracts
**Depends:** current working main, read GDD/roadmap/evidence. **Outputs:** baseline report, explicit active sprint runway and a reusable experience-test harness against existing entry points.
- Inspect F-01–F-04, actual ambient/director/story lifecycle, schema/permissions, current native/mobile controls, latest working saves and PR #145; mark existing, deficient, absent rather than duplicate.
- Run a fresh Ceres starter career (15/30/60-minute checkpoints), routine voyage/rejoin, and representative escort/research/race through ordinary controls. Track actual play time vs accelerated isolated regression time. Observe normal menu readability and current visual backdrop.
- Produce prioritized findings, baseline trace and screenshot evidence; choose two representative starter character ships, use existing content.
**Exit:** a repeatable fresh start, measured friction and missing beats, baseline recorded on exact commit; no change to live saves. Human status recorded separately.

### A1 — First Hour, career progression and meaningful decisions
**Depends:** A0. **Outputs:** polished integrated starter progression, net-pay/next step feedback, compact onboarding, job variety.
- Make local entry career navigate, haul, arrive, return, upgrade or take next lead. A second path offers science/rescue or small transport work. Improve useful flight helpers and reduce unnecessary confirmations without bypassing consent.
- Distinct career entry points use current hull roles. Provide visible progression toward the first refit, company or relief crew, rather than a grind of identical jobs. Show expected net and actual outcome.
- Teach one optional complication inside normal play; the player may take the assisted route or perform manual flight. Give novice-readable in-universe copy.
**Exit:** from fresh saves on ordinary inputs, two viable starter routes demonstrate real travel, inventory/custody and payout, recovery from a missed task, different next choices; repeat via rejoin. Surface next action on Chrome/Godot/Android. Baseline versus candidate measurements, no invented grants or payouts.

### A2 — Context-aware encounter orchestration
**Depends:** A0/A1 contracts. **Outputs:** upgrade existing AmbientEventDirector and StoryArcDirector; content schema/versioning and validation; activity/cooldown journal; player encounter browser.
- Implement contextual eligibility, bounded seeded variation, quiet periods, regional opportunity weights, explicit offer state, declination, expiry and reconnect. Reuse the existing scheduling/clock/journal path. Add a diagnosable reason when the player sees no opportunities.
- Deliver at least six of the catalogue templates and a two-beat pilot using a lawful real-world-in-game state source, plus side-by-side variations. Admin can rehearse in isolation; normal players cannot spawn privileged content.
**Exit:** deterministic same-seed replay and different-seed variation; eligible/ineligible/cruise/docking/tutorial/busy/offline cases, two clients, duplicate request, recovery during offer and during completion; one visible consequence and exact stats/custody. A normal quiet transit remains quiet.

### A3 — Authored journeys and systemic aftermath
**Depends:** A2. **Outputs:** the three chains with twelve total reusable encounter templates and a data-driven story journal; tools to edit, validate and rehearse.
- Author and test branches with actual actors, cargo, existing hails and economy outcomes. Reuse story graph/campaign validation and independent world instance. All decline/partial outcomes recover. Link a resulting port change to finite resources or existing service recovery rather than set dressing.
- Each chain supports at least two relevant career roles, one reasonable alternative solution and one later revisit-visible effect. Do not require every ship to be good at every job.
**Exit:** three ordinary-input playthroughs; alternate branch + decline + reconnect for each; no dead-end, free resources, duplicate credits, lost actors, premature completion or unresolved mission journal. Test agent authors a new valid opportunity using documented tools; invalid pack rejected.

#### A3 automated acceptance

The seed-2026 playthroughs used disposable full-Sol saves and the production desktop controls. The test host advanced the shared simulation clock. Python checked flight, latches, resource custody, payments and journal state.

| Journey | Ordinary input and revisit | Alternate, decline and recovery |
| --- | --- | --- |
| [The Last Shift](LIVING_SOL_A3_LAST_SHIFT.md#evidence) | Chrome and headless Godot recovered Finch’s recorder and carried two loads. High Depot consumed 120 kg of parts once, commissioned 25% faster cargo transfer and recognized the later hard latch. | Ordinary ice freight and NPC relay passed through the gateway. Decline and offline expiry preserved the public rescue. SQLite rejoin preserved custody and single grant and freight settlements. |
| [The Quiet Lantern](LIVING_SOL_A3_QUIET_LANTERN.md#verification) | Chrome freight commissioned the Tycho cradle. Chrome and headless Godot collected a physical sample, rejoined with custody, delivered for the full bounty and closed the journal after a new latch. Pump throughput rose 15% after the yard consumed 60 kg of parts. | The gateway also verified 65% telemetry settlement. Declining the freight agreement preserved the receipt and allowed release on resume. An offline dispatch expiry remained recoverable. |
| [Bread and Water](LIVING_SOL_A3_BREAD_AND_WATER.md#verification) | Chrome and headless Godot delivered 60 kg of filters and the three-person rotation. The restored refinery posted the water return order. The second Enceladus latch recognized the captain, and the spares ask fell from 22.00 to 21.50 Cr/kg. | A gateway charter and an NPC delivered real filters against the same shortage. SQLite recovery preserved the charter and the deferred intake report. The zero-delivery expiry path could also close the journal. |

Creator rehearsed both routes and rejected invalid evidence transitions. In Chrome, the test authored a new Saturn draft in the Civilian Encounters JSON field, rehearsed it through return, then confirmed that a draft bypassing the refinery was rejected. Physical Android and human play remain open.

### A4 — Voyage life, crew, return brief and interruption handling
**Depends:** A2, integrates A3. **Outputs:** watch-officer context, bridge activity, meaningful optional mid-voyage work, return brief.
- When resting/coasting, deliver appropriate company updates, messages, route decisions, passenger requests and station news. Help the captain prepare for arrival, delegate routine duties or book service.
- Watch-log explains real simulated changes, impending milestones, approvals and available choices. Let the player acknowledge/decline optional content without altering physical time; updates across clients and switch seats.
- Contextual audio/UI feedback should communicate what's happening (notification grouping, subtle engine/crew atmosphere, accessible text). Reuse existing audio settings; no unlicensed recordings.
**Exit:** two multi-stage voyages with disconnect, two-client handoff and forced server restart; compare chronology, stores, crew, payout and pending decisions with reference run. Short mobile check-in actually completes a permitted action and reconnects. No surprise forced decision while away; no contradictory callouts.

The Titan–Enceladus and Ceres Low–Hygiea passenger runs cover serving the meal, keeping stores and letting the request expire at docking. The Titan–Enceladus freight run covers a crew meal break, unattended arrival and ordinary freight settlement. The completed A4 tranche adds destination-condition advice, honest service booking with zero offline auto-spend and berth confirmation, company/crew/manifest coast updates and optional mid-voyage work, significance-grouped notifications, Quiet Mode, contextual audio cues, accessible Return Brief, and ShipOS `watchbrief` backup commands across Chrome, Native Godot, and mobile layouts (`SOL_A4_CLIENTS=1` 6/6 pass). Physical Android and human play remain open. See [the A4 verification report](LIVING_SOL_A4_PASSENGER_WATCH.md).

### A5 — Busier, distinctive Sol
**Depends:** A3/A4. **Outputs:** regional opportunity packs, recognizable port identities and in-world activity that reflects simulation.
- Establish Ceres, Tycho, Saturn and at least one Jovian location as distinct economic and social hubs with recurring named characters, local news and believable job mixes. Each supports ordinary trade and optional adventure; avoid same quest with renamed station.
- Make visible state from existing ships, traffic, station projects and finite commerce. Use performance-budgeted LOD/instance representation on native; map and mobile equivalents are readable. Add hero visual upgrades for the most travelled locations and hulls; validate licences/provenance.
- Staging before/after screenshots at identical viewpoints; actual station action must affect geometry or activity, and NPC route completion or delay should be visible in the appropriate public information.
**Exit:** two ports with demonstrably different activity/cost/offer patterns; one same-location return visibly reflects a player or NPC delivery, one regional shortage changes work/pay then recovers; no render authority coupling or terrain/map catalogue drift. Live native PC frames and mobile layout evidence; profile before adding more assets.

### A6 — Career balancing, economies of attention, and replayability
**Depends:** A1–A5. **Outputs:** configurable offer/difficulty/coaching settings, documented economy and progression curves, experience test report.
- Compare a local civilian, explorer/scientist, transport/company and racing career. Include expenses, downtime, accessibility, profitability, equipment and player decision significance. Rebalance existing data and UI first; don't hide defects behind larger payouts.
- Ensure progression is broad: safe beginner work remains valuable; skilled crew handling harder optional scenarios earns appropriately; expensive ships offer capacity or role advantages rather than making early ones obsolete. Emergency/recovery work must not become a farming exploit; NPC competition and resource accounting remain honest.
- Distinguish short in-session jobs from asynchronous long routes. Use consistent real time and published deadline rationale. Provide progression preferences without personalized global-clock rules.
**Exit:** table with actual net results, active time, friction, decisions and viable next goal for each style across at least five deterministic seeds plus fresh ordinary-input runs. Multi-day simulated economy soak; no infinite-money, stuck shortage, permanent soft-lock or unexpected migration. Test conservative and demanding settings; list unresolved tuning explicitly.

### A7 — Cinematic title sequence: a ship with a story
**Depends:** can begin after A0 in an isolated replay workspace; integrate after A5's hero visual pass when practical. **Outputs:** edited 30–45 second gameplay-derived attract loop, source replay/camera manifest, menu mode/fallback and original title treatment.
- Start from an existing isolated Proving Grounds skirmish scenario or prior verified replay; use supplied game rules unchanged. Record the fictional scene with existing simulator and Godot renderer, without touching the live PU or a player's campaign. No AI-generated substitute footage presented as gameplay.
- Reuse CS-08 Replay Director/camera paths and the menu's current live backdrop. Capture real frames from existing replay with freely staged cinematic viewpoints, remove HUD through presentation-only settings, preserve the original replay for reproducibility. Use an authored shot list; edit for scale, drama, contrast and readability. For example:

| Approx. time | Visual beat |
|---|---|
| 0–5 s | Black → immense planet/ring limb. Tiny silhouettes, slowly emerging drive glow. |
| 5–11 s | Tight flyby past weathered hull plating and bridge lights; cut to the contrasting wide scale of a convoy. |
| 11–20 s | Distant fictional missile trails, sparks and bright abstract railgun flashes shown as existing game effects; cut between long and near views with natural visual continuity. |
| 20–27 s | Close-scale debris and a darkened ship drifting; small camera shake and brief silence give the action emotional weight. |
| 27–35 s | A ship emerges against a planet, empty space opens, game title appears. |
| 35–45 s | Fade into subdued background and 'Continue voyage' menu; loop seamlessly or remain quiet. |

The point is the visual language of grounded space opera: harsh light, scale, darkness, tension, crew stakes. Use original game art, original typography, and original soundtrack or actual licensed/owned game sounds. No copied show footage, score, logos or direct recreation. A silent version is acceptable. Accessibility: reduced motion, reduced flashes, independent volume/mute, skip from initial screen; no obligatory video every launch.
- Produce a 1080p desktop master if resource headroom allows, plus a smaller compressed fallback or poster for mobile/low-end. Use the game's available playback support; validate actual codec on target platforms rather than hard-code assumptions. Large raw captures/transcodes on spare storage; do not check huge render caches/video intermediates into Git. Keep bounded distribution asset; note exact build, replay seed/source and capture/edit commands.
- Keep menu input responsive immediately, no auto-connect or modify persistent state, settings and accessibility remain functional. Continue, careers, training, co-op and Creator access usable regardless of video.
**Exit:** actual recorded replay and playable edited clip, visual review at 1080p and smaller UI size, no overlays obscuring the title/navigation; skip/fallback/mute settings working; clean startup and repeated open/close without stale audio/video or resources. Test normal desktop and mobile UI, report actual Android hardware separately. Provide clip and three source screenshots with provenance. Do not require a new rendering engine or rewrite gameplay to produce a shot.

### A8 — Vertical campaign integration, shakedown, release and handover
**Depends:** A0–A7 plus [A6M Android flight-client parity](ANDROID_FLIGHT_PARITY_PLAN.md). **Outputs:** coherent release candidate, updated docs and replay evidence, follow-up list prioritized by actual friction.
- Fresh solo local career, one deeper authored chain, then a long-haul company/science/passenger journey. Show at least one missed/declined opportunity, logged return after reconnect, material port consequence, and a meaningful upgrade/new line of work.
- Run multi-seat web/native sessions with actual authorisation boundaries. Show mobile UI and approved actions in packaged build if feasible; export from spare drive if SSD low, bump visible build marker/version together, retain signing/install continuity. Do not replace a normal save.
- Native menu with intro and reduced-motion fallback. Provide launch instructions from usual checkout and specific playtest scenarios. Preserve original working training/sandbox/replay paths; no unrelated engine or weapon changes.
**Exit:** regression gates green, a full fresh-to-developed career trace, actual native and web integration, stable save/reload/long-run economy, title clip proof, explicit human/physical-device UAT pending if unavailable. Merge coherent PRs in order when authorised checks permit; leave a short next-sprint handoff.

### A9 — Godot engine modernization

**Depends on A8 and its verified release candidate.** Keep Godot 4.4.1 available as the pinned comparison and rollback baseline. At A9 kickoff, select the latest stable Godot 4.x. The planning reference is 4.8. Audit the incremental migration guides between those versions before changing the project.

- Keep Python authoritative for the simulation. Explicitly pin physics settings against the 4.4.1 baseline. Preserve renderer choices, scenes, shaders, input and HOTAS mappings, native and web UI, replay and cinematic capture.
- Verify existing saves and reconnect flows on disposable copies. Preserve Android package identity, signing and upgrade continuity. Check version progression, export and install-over-existing behavior with the normal packaging workflow.
- Run the focused regression matrix and representative ordinary-input gameplay on an RTX 3060. Compare before and after frame timings and visual evidence. Verify native Godot and Chromium, and check the packaged Android build and a physical device as available. Record deferred checks separately and roll back if the upgrade causes a material regression.
- After the upgrade baseline passes, evaluate GameDirector in an isolated replay sample for deterministic cinematic authoring. The candidate is MIT-licensed, requires Godot 4.6 or newer, and the project authors have yet to test it on Linux. Keep the sample outside the live PU.

**Exit.** Deliver the verified Godot upgrade with migration, evidence and rollback instructions. Record the GameDirector evaluation separately from the upgrade gate.

## 6. Cross-phase quality gates

**Correctness:** preserve single authoritative Python world, client command permissions, versioned content and saved IDs, finite inventory, finite time, actual transport, accounting, seat boundaries, no FoW leakage, monotonic journal and stable RNG across restart. Verify old and fresh saves on isolated copies. A duplicate callback cannot duplicate offers, decisions, custody or payment. Authored content never uses privileged live operations as a player shortcut.

**Simulation and UI:** keep scenario/regression tools already in repo; run focused tests first, then related cross-track suites, strict scenario audit, lore-copy lint, native layout checks and live Chrome/Godot where relevant. Add fixtures for paired outcomes and a seeded broad regression; no arbitrary snapshot-size growth. Use production event/card UI for actual gameplay drivers, not test-only functions. Record exact commands, commit, fixture, observed state, screenshots and whether CI/native/physical/human were run. If a failure predates the sprint, reproduce on clean baseline rather than ignoring it.

**Performance:** idle director should not scan the whole world every frame; bounded candidate queues, history and per-player active offers. Record baseline and after-change CPU/memory/db/WAL/traffic and rendered frame-time on representative hardware. Preserve existing telemetry cadence. Run faster soaks only on isolated fixtures; never advance a real world arbitrarily for a test. Set thresholds from A0 evidence. Keep <4 GiB system SSD threshold for heavy builds/exports; use spare volume when available, never delete active files/saves/log history without authorization.

**Content and aesthetics:** own the original setting. Each beat has a believable source, outcome and second-arrival consequence. Copy should sound like bridge or port personnel, not a developer. No out-of-context text walls. UI readability at desktop and phone sizes; warning, action and actual state distinct. Show meaningful changes on-screen and in actual world data. Prefer new authored content from existing templates and art kits over repeated V1 subsystems; polish the user-facing result.

**Definition of finished:** a player completes the loop through the normal UI, sees the response and its persistent effect on another system, returns to a changed situation, and can still play earlier careers. Verify the full loop with gameplay evidence. A9 also requires the baseline comparison, compatibility evidence and a documented rollback path.

## 7. Agentic workflow and handoff

- One writing agent, existing checkout `~/games/spaceship-sim-v3`; no routine new folders/worktrees, destructive stashes, resets, or forced merges. Check branch/status, local uncommitted changes, current writer, disk space and remote head. Preserve existing work. Use current authorised repo/branches; this planning-only PR does not authorize rewriting GDD or altering live save.
- Use a strong reasoning model for A0 architecture/ambiguity and critical review only. Use available Antigravity high-capability build model or fresh Codex Sol medium/high for bounded implementation. At phase boundaries start a fresh session with this doc, active sprint, relevant files and terse handoff. Check quotas; reserve capacity for verification and integrate incrementally. Avoid broad repeated repo scans and reusing huge old contexts.
- Each sprint: update sprint ledger with dependencies, concrete tasks, tests and art requirements; implement coherent complete flow; run tests; log evidence; commit and PR; advance only when automated gates pass. No waiting on user for ordinary reversible decisions; record human test checklist, ask only for genuine scope decisions or required approvals. Do not claim a human result from automated inputs.
- Maintain a compact running ledger: sprint ID, status, base/head, what player can now do, remaining defects, evidence links, live UAT caveats, next dependencies, migration compatibility, quota/disk guard. Preserve handoff if budget runs out. At two unsuccessful attempts on the same blocker, stop repeating, isolate cause, record repair/rethink/park decision and continue independent docs/content.
- Reconcile any existing roadmap changes, tests and decisions, do not overwrite ongoing development. At end of each phase provide actual proof to user with one concise PR update. Include no secrets or private access configuration in footage or docs.

## 8. Implementation kickoff

Work in the existing checkout. Use the [repository rules](../../AGENTS.md), [game design](../../GDD.md), [current sprint status](#current-sprint-status) and [verification ledger](../../TEST_EVIDENCE.md). Use the [A3 kickoff checklist](#a3-kickoff-checklist) for the next assignment. Recheck the current branch, other writers, disk and upstream before starting. Use disposable saves for proof and preserve the active player world. Keep Python authoritative and record the ordinary-input path through persistent aftermath. Use the sprint exit criteria to decide when to advance.
