# Tactical Operations · Master Design

**Planning window** · [Roadmap](ROADMAP.md) phases 12–15, Sprints 52–67

**Status:** Sprint 51 handoff approved by Flax on 12 December 2026. Local development authorised for Sprints 52–67. Prior human and physical checks keep their recorded status.

**First playable · Sprint 52.** Take the Tactical watch aboard a corvette, qualify in both PDC roles and account for what happened. **Second gate · Sprint 53.** Bring a civilian ship home. Broader equipment work follows evidence that two players can share an incident, understand a restriction and make a consequential decision together.

This is the design baseline. [Sprint 51](SPRINT_51_WEB_PARITY_CIC_PINS_AND_UAT.md) records local verification with separate human, physical and independent review gates. See each sprint brief for implementation and evidence. Timings and balance targets remain provisional.

### Local contract decisions for activation

These local decisions accompany the working tree while Antigravity retains the central logs. They make no release or independent sign-off claim.

- **ADR-056 · Station ownership.** Only explicitly configured scenarios gain a Tactical watch. Dedicated and combined Ops/Tactical qualification use separate manifests. The server checks the displayed decision serial and current seat both at submission and before committing a delayed outcome. Training events use fictional range objects and exercise credits. Each scenario projects a bounded shared card through the existing ship snapshot. History belongs to checkpoints and replay.
- **ADR-057–058 · Live decisions.** Civilian motion, arrival and relief determine the escort ending. Delegation is explicit. Focused interaction and replay bookmarks use the same authoritative choices as the officer console.
- **ADR-059–062 · Services.** Use one ledger for the scenario service loop. Track cooling, expenditure, interruptions and incident age by simulation tick. Distinguish the on-screen report from the service it describes.
- **ADR-063–067 · Fitting.** Enforce hull eligibility and provenance before stock changes. Restricted choices need an explicit rule version and consent. Keep exercise stock separate from campaign property.
- **ADR-068–071 · Recovery and review.** Use the existing two-body tether. Require a named custodian, receiving berth and unique receipt. Preserve rescue status and claims when changing ships. Review the complete track before any release decision.

## 1. What the crew should experience

A civilian skipper asks for help. Helm has already flipped the ship, yet the convoy is still moving along the same path. Ops marks the caller. Tactical sees the same pin, a pending request and an Engineering limit. Command must decide whether to continue the contract or accept a costly diversion. At the end, a disabled vessel may need people evacuated and a different ship sent to collect it. The debrief should explain **who decided, what the ship actually delivered, who made it home and what remains in the world**.

- Keep the inertia, independent orientation, crew welfare and local subsystem consequences of the [GDD](GDD.md). A ship can be mobile with a failed display or stranded with survivors. A single hull health score would erase those distinctions.
- Make the ship a workplace. Every new display must support a decision, communicate a limit or explain a consequence. A solo captain should be able to delegate routine work and still understand what happened.
- Start with one hull and one new playable Tactical system. Reuse the existing simulation and station surfaces. Advanced interaction stays optional. Existing scenarios retain their layouts and progression.

### Research and design decisions

These are design readings of published descriptions, production interviews and project documents. They do not constitute playtest evidence. Use original ships, factions, art, dialogue and scenarios.

| Reference | Lesson for V3 | Where to test it |
|---|---|---|
| Protected V2 [README](https://github.com/flaxos/Flaxos-Spaceshi_-Sim_0.01/blob/de20f5e777775e86283725200f261bc6d743c078/README.md) and [shared-ship playtest](https://github.com/flaxos/Flaxos-Spaceshi_-Sim_0.01/blob/de20f5e777775e86283725200f261bc6d743c078/docs/SHARED_SHIP_PLAYTEST.md) | Keep a recognisable Tactical job. Compare what two seats see after rejoining and require an actual ship outcome. Keep the pinned tree read-only. | 52–54 |
| Green Ronin’s licensed [Ships of the Expanse](https://greenroninstore.com/products/ships-of-the-expanse) | A crew invests in its ship and lives with its condition. Carry resource costs, obligations and faction relationships beyond a single scene. | 53, 59, 65–66 |
| [Rhys Yorke on screen graphics](https://www.pushing-pixels.org/2021/09/04/the-art-and-craft-of-screen-graphics-interview-with-rhys-yorke.html) and [The Expanse concept art](https://magazine.artstation.com/2016/02/scenes-concept-art-expanse/) | Distinguish builders through materials, display hardware and layout while retaining a common grammar for warnings. | 52, 62 |
| [EmptyEpsilon](https://daid.github.io/EmptyEpsilon/) and [PULSAR: Lost Colony](https://store.steampowered.com/app/252870/PULSAR_Lost_Colony/) | Support dedicated and combined stations, then test a short-handed crew with watch officers. | 52–54, 58 |
| [Objects in Space](https://store.steampowered.com/app/824070/Objects_in_Space/) and [Tin Can](https://store.steampowered.com/app/1315980/Tin_Can/) | Put the problem on an instrument the player can inspect. Show which other station is waiting on the outcome. | 55–58 |
| [NEBULOUS: Fleet Command](https://store.steampowered.com/app/887570/NEBULOUS_Fleet_Command/) | Make fitting choices visible in later subsystem availability and crew workload. | 59–63 |
| [Hardspace: Shipbreaker](https://www.playstation.com/en-us/games/hardspace-shipbreaker/) and [ΔV: Rings of Saturn](https://store.steampowered.com/app/846030/DV_Rings_of_Saturn/) | Treat industrial work as a complete play loop. A handling decision should change what reaches the berth and the settlement. | 64–66 |

### Inherited work and boundaries

| Existing foundation | Extension to plan |
|---|---|
| [Systems](SPRINT_02_ASSIST_AND_SYSTEMS.md), [flight and damage](SPRINT_06_EXPANSE_FLIGHT_AND_DAMAGE.md), [compartments](SPRINT_22_COMPARTMENTS_VAC_AND_JUICE.md) | Reconcile existing drive, sink, compartment and crew effects before adding heat sources. Preserve the flight model. |
| [Contacts](SPRINT_19_BEARING_SENSORS_PING_AND_TARGETING.md), [PDC, EW and IFF](SPRINT_23_PDC_BALLISTICS_EW_AND_IFF.md) | Extend the existing Ops integration and `set_pdc_mode` authority. Existing rail and torpedo scenarios stay playable. New equipment families wait until Phase 14. |
| [Six hulls](SPRINT_24_EPHEMERIS_THEATER_AND_6_HULLS.md), [Command and watch officers](SPRINT_25_COMMAND_SEAT_AND_WATCH_OFFICERS.md), [lobby and resupply](SPRINT_26_MULTI_CREW_LOBBY_AND_RESUPPLY.md), [Drydock and replay](SPRINT_42_CINEMATIC_MENU_DRYDOCK_AND_REPLAY_2.md) | Extend existing seats, saved presets, towing, inventory and review surfaces. Do not grant equipment through a screen choice. |
| [Gateway](SPRINT_43_SHIP_API_GATEWAY_AND_PAIRING.md), [Web](SPRINT_44_MULTI_CLIENT_WEB_COCKPIT.md) and [MFD studio](SPRINT_45_CUSTOM_MFD_STUDIO_AND_HW_BRIDGE.md) | Add one scoped station and reusable instruments to the current clients. ShipOS remains a backup. |
| [Holotable](SPRINT_47_PIP_GHOST_AND_CIC_HOLOTABLE.md), [Mission 0](SPRINT_48_MISSION0_SHAKEDOWN_AND_PROGRESSIVE_HUD.md), [inspector](SPRINT_49_CONTEXTUAL_GUIDE_GHOSTS_AND_INSPECTOR.md), [bridges](SPRINT_50_THREE_CLASS_BRIDGES_AND_WINDOWLESS_CIC.md) and [shared pins](SPRINT_51_WEB_PARITY_CIC_PINS_AND_UAT.md) | Reuse progressive help, three frames, six shared pins, camera fallback and accessibility modes. Keep the twelve original gates intact. |

## 2. Stations, authority and crew size

| Watch | Decisions it owns | Handoff other people can see |
|---|---|---|
| Helm | Flight, orientation, approach, docking and movement of a tow | Reports actual motion, approach state and whether a recovery manoeuvre is feasible. |
| Engineering | Power, cooling, heat, subsystem availability, industrial machinery and recovery work | Returns granted capacity, limiting reason, trend and recovery state. |
| Ops | Contact interpretation, identity assessment, communications work, electronic warfare (EW) and shared reports | Publishes an authorised contact or a question. Routes a request for Command’s response. |
| Tactical | Delegated encounter decisions, PDC role, defensive electronic counter-warfare (ECW) and countermeasure requests | Reports acceptance, delivered result, expenditure and stand-down. Requests resources from Engineering. |
| Command | Priorities, permissions, diplomacy, formal hail/IFF responses, mission decisions and salvage rights | Acknowledges a proposal, delegates or declines with a reason. Owns the contract outcome. |

**Crew presets.** Solo gets explicit multi-role access and deterministic support. Two players start with Helm and Tactical, three add Engineering, four add Ops and five add Command. Other vacant roles follow the scenario’s named watch policy. A human claim immediately ends the corresponding automated authority. A crew session holds one seat unless the existing solo contract applies.

**Combined watch.** Legacy scenarios keep Ops controls and their established permissions. A small-crew scenario can explicitly grant combined Ops/Tactical capabilities to one seated operator. Display both responsibilities and the active owner. When a dedicated fifth seat is active, the combined grant ends atomically. A vacant dedicated seat alone confers no new rights. Command permissions, shared pins and requests never silently transfer a seat. An observer can inspect only the authorised view.

**Transfer.** The server resolves competing claims, cancels uncommitted input from the previous owner and reports the reason to both parties. Already committed outcomes survive. Release, disconnect, rejoin and restart must identify the current owner and pending work. A stale session cannot resume an old request. A vacant post either enters the configured watch or displays an explicit vacancy.

## 3. Tactical console and tutorial language

| Area | Content and purpose |
|---|---|
| Header | Ship, watch, owner, current authority, connection age and scenario. Distinguish an unavailable system from a stale view. |
| Left | Mission objective, permitted contacts and shared pins with originator. Selection inspects a record. A pin is an annotation only. |
| Centre | Shared high-definition 3D holotable and linked mini-map. Keep own ship, heading, velocity, vertical separation, frame, scale and pin labels legible together. |
| Right | Installed equipment, assigned role, available resources and reasons for restrictions. Show requested, accepted and delivered states separately. |
| Lower strip | Prioritised crew requests, Engineering limits, acknowledgements and recent events. A crew reply and a simulation outcome have different labels. |
| Footer | Context help, training progress, delegation, handoff and stand-down. Restore focus when an overlay closes. |

**Orientation check.** In a coasting flip, the nose rotates while the inertial motion arrow keeps its direction. Show a hull silhouette, labelled velocity vector, prograde circle, retrograde cross and tail-first cue. Mark the selected `SHIP-REL`, `TGT-REL` or `INERTIAL` frame, range and elevation. A camera reversal changes the view label alone. Avoid a scale jump that makes a stationary pin appear to move. If the reference disappears, announce the fallback frame. Test the same moment in both clients.

**Bridge presentation.** The `kestrel_recon` canopy gets a compact overlay. The `corvette_escort`, `morrigan_patrol` and `lab_courier` deck uses a recessed console with tactile controls and shutter state. The `bastion_gunship` and `heavy_tug` windowless CIC gets a synthetic wall, labelled LCD/LED panels and holographic table. Preserve the wireframe fallback when camera imagery is lost. Give in-world buttons focus, pressed and unavailable feedback. A detail view remains available without walking to a screen.

**Teach one decision at a time.** The spotlight explains what this is, what it measures, why it matters, what to do, what confirms the result and what to check if it differs. Example copy for a coasting flip follows.

> **Where am I going?** The nose shows where you face. The circle marks where you travel in the selected frame. Watch both while Helm turns. When the nose points back and the circle stays on the original path, you are coasting tail-first. If the picture looks different, check the frame label and camera name.

Use `CADET` for guided disclosure, `QUALIFIED` for the full panel with gates and `VETERAN` for minimal prompts. Keep the `[?]` inspector available via keyboard, pointer and touch in all three. Warnings and authority remain visible. Each new instrument gets a first-use explanation in its own sprint. Do not introduce the full future catalogue on day one.

## 4. Phase 12 · Two playable gates before expansion

### Mission 0B · Range Day — Tactical Qualification

Offer `tactical_qualification_01` from Skirmish & Training Drills and as the next suggestion after `shakedown_00`. Keep direct entry, retry and return to menu. Use the `corvette_escort` at Ceres Drydock Training Annex with scripted training objects, an instructor and a separate qualification record. Budget 5–8 minutes provisionally. The only new Tactical equipment experience is dual-role PDC. The player acts as an officer. The exercise judges simulated outcomes.

| Gate | What the instructor introduces | Evidence required to advance |
|---|---|---|
| T0.1 | Who owns the watch? Claim Tactical and read diagnostics. | Authoritative owner, ship and live connection agree. A refused claim explains who holds the seat. |
| T0.2 | Which ship is the instructor referring to? Compare the shared pin and the training roster. | The authorised training record matches the instructor’s reference. A wrong selection prompts a retry without changing ship state. |
| T0.3 | What is available? Inspect readiness, remaining resources and the Engineering strip. | Confirm the current reported state in a short read-back. A stale answer refreshes the prompt. |
| T0.4 | What does the defensive role protect in this drill? | A scripted protection exercise resolves against a simulated event. The trainee can see the protected object’s outcome and cost. |
| T0.5 | How does the offensive exercise differ? | A marked range dummy records the exercise result. The log distinguishes it from protection and shows the resource delta. |
| T0.6 | Why did the instructor’s next request stall? | An instructor-imposed restriction appears on both stations. Identify the owning station and reason. No expenditure for a refusal. |
| T0.7 | Who is responsible after an interruption? | Pause the exercise, restore the authorised watch and resume the correct pending gate once. No duplicated outcome. |
| T0.8 | Can the crew complete a short mixed exercise and stand down? | Both training outcomes, final idle state, resource changes, interruptions and completion flags reconcile with the debrief. |

Use clear labelled practice, skipped and earned results. Replaying a gate preserves prior history and isolates the new attempt. Restarting begins a fresh attempt. Rejoining resumes the current one. A button press or receipt alone cannot certify an outcome. The qualification is independent of the original Mission 0 and existing campaign saves.

### Mission 1 of the Tactical track · The Long Way Home

Run `tactical_escort_01` as a live simulation with a civilian, an escort and a recoverable incident. Allow 10–15 minutes provisionally. Keep the same corvette and equipment. Run solo with predictable assistance and again with Godot Helm and Web Tactical. Players share consequences even if they choose to withdraw.

| Act | Playable decision | Evidence carried forward |
|---|---|---|
| Departure | Confirm the civilian contract and who holds each watch. | Starting crew, resources, commitments and named destination. |
| Uncertainty | Reconcile an ambiguous report with Ops and mark the correct civilian. | A common picture of the escort obligation and any unresolved question. |
| Encounter | Decide whether to maintain the commitment or request withdrawal while the incident unfolds. | A real simulated change to the civilian, escort or crew with attributable decisions. |
| Consequences | Account for a resource limit or service interruption. Reassign a duty if required. | Actual service availability, crew condition and civilian status. |
| Recovery | Deliver, arrange relief or leave under a declared outcome. | Final arrivals, welfare, expenditure, outstanding obligations and the reason for the result. |

**Outcome order.** Resolve a lost civilian or irrecoverable crew loss as failure. Otherwise record an authorised early exit as withdrawal. A safe arrival within agreed crew and contract conditions earns success. A rescue or relief with unmet terms earns partial completion. An expired unresolved incident ends with a reason. No kill score substitutes for the contract. Keep thresholds provisional through human review.

**Sprint 54 interaction.** Add an optional arcade-style, hands-on presentation and a watch transfer drill only after the escort works. Keyboard/mouse, controller and touch share the officer workflow and the same costs. Preserve a fully playable delegated path. Add crew acknowledgements, pin annotations and Replay Studio bookmarks so two people can review a disputed moment.

## 5. Phase 13 · Engineering, stealth and recovery

### Thermal accounting

Engineering should be able to tell another officer **what is constrained, how long the trend has held and what changed when capacity returned**. Start with the existing drive and sink records. Audit the conditional `thermal_load` path in `flight_lab/compartments.py` against `flight_lab/systems.py` before deciding which state receives a compartment event. A conditional field reference alone cannot establish a working transfer.

| Instrument | Player decision | Acceptance invariant |
|---|---|---|
| System heat map | Compare propulsion, power, electronics, Tactical loads, habitation and compartment events. Inspect contributions and affected services. | Every accepted event has one source, tick, unit and destination. Internal transfers cancel in the whole-ship total. |
| Shared capacity and cooling | Compare stored heat, available capacity, coolant reserve, heat rejection and recent trend. Review a competing request. | Closing stored heat equals opening heat plus additions less exported heat within a declared tolerance. Track coolant separately from energy and power. |
| Request queue | Grant, defer or decline a service within available capacity. Explain any partial delivery to the requesting watch. | Display requested, available and delivered quantities with consistent units. A denied or repeated request creates no second cost. |
| Alarms and recovery | Distinguish normal, constrained, degraded, unavailable and recovering services. Choose essential crew services when capacity is scarce. | Show cause, duration and recovery conditions. Acknowledging an alarm leaves the underlying condition unchanged. |

**Heat Debt** introduces a shared load, a conflicting crew request and a recovery period. Compare a baseline, an overlap, an interruption and a restore from mid-recovery. Preserve crew effects and existing limits. Fix units, tolerances, smoothing windows and threshold bands only after a repeatable measurement and a player read-back.

### Stealth and electronic operations

- **Quiet Passage** treats stealth as a fictional inspection contract. Engineering gets a time history of the ship’s own heat and authored signature events. Ops sees the agreement, event labels and review status. The existing `sensor_ping` event appears as LIDAR with LADAR as a glossary alias. One event yields one labelled spike, one cost and one history entry. A scripted exception can be declared and reviewed. The debrief distinguishes compliance, approved exception and breach. Display the crew’s own record and the inspector’s authored verdict only.
- **Bad Reception** introduces scripted electronic conditions such as delayed dispatches, inconsistent reports and unavailable channels. Ops owns EW reports. Tactical owns defensive ECW and countermeasure requests. Engineering reports shared service limits. Command owns the decision to proceed. Give each condition a source label, affected display, expiry or terminal reason, cost and recovery message. Keep the interaction at the level of fictional status cards and permissions.
- **Running on Reserve** combines a damaged service with unreliable presentation. Mark last known values and their age, suppress unavailable actions, keep an independent status summary and let a human relieve a watch officer. Service recovery, display refresh and crew readiness are separate events. Preserve partial outcomes, a safe return and explicit abandonment as distinct endings.

## 6. Phase 14 · Drydock and equipment catalogue

Separate **family**, **variant**, **mount**, **effect tag** and **individual inventory item**. A family describes a fictional equipment role. A variant changes presentation, eligibility and crew responsibility. A mount belongs to a hull. An effect tag selects a scenario-authored consequence. Each owned item retains one identity, condition, provenance, location and licence record. These are game design labels, with no real equipment specifications.

| Catalogue family | Planned choices | Player-facing distinction | First scope |
|---|---|---|---|
| PDC | Standard dual-role, defensive-only and licensed specialist | Range Day uses the standard training fit. Later presets disclose which exercises are available and why. | 52, fitting in 59 |
| Countermeasures | Consumable stores and reusable service | Count remaining versus service availability, a reason for any restriction and the outcome log. | 57 |
| EW / ECW | Ops suite and Tactical protection suite | Different watch permissions, shared Engineering cost and visible incident status. | 57 |
| Rockets | Unguided (“dumb”) and guided variants | Family badge, crew assignment, contract eligibility and inventory entry. | 60–61 |
| Missiles | Standard guided, smart and specialist variants | Distinct approval, delegation and debrief labels. | 60–61 |
| Torpedoes | Standard, guided, smart and specialist variants | Hull-specific availability, storage commitment and return obligation. | 60–61 |
| Rails | Fixed and tracking-gimbal mount classes | Different illustrated mount records, bridge indicators and inspection views. | 62 |
| Payload tags | Conventional, fictional EM, nuclear and original specialist effects | Restricted contract text, consent and campaign consequences. | 63 |
| Industrial recovery | Grapple, winch, salvage pod and cargo transfer kit | Line and berth state, cargo capacity, custody and delivery receipt. | 64–65 |

**Fitting order.** Select ship and contract, inspect available mounts and resources, compare eligible items, preview changes and cost, then confirm once. The server rechecks the hull, mount, resource budget, inventory, permissions and scenario before committing. Any failure leaves the prior fit and balance intact. Surface the first blocking reason and show alternatives that are actually available. A licence never creates a mount. Preserve the industrial `heavy_tug` without PDC and the `corvette_escort` without a winch. Verify winch-equipped `lab_courier`, `bastion_gunship` and `heavy_tug` against the handoff manifests. Preserve all six legacy presets with deterministic migration and a readable explanation for an unavailable item.

**Access.** Most compatible equipment can be earned through reputation, a licence, a contract loan or lawful salvage. A small, labelled set remains faction-exclusive. Ownership, installation permission and temporary mission access are separate. A salvaged restricted item can be held for adjudication without gaining permission. Treat the following as proposed catalogue identities for existing narrative factions. Keep simulation teams `alpha` and `bravo` independent.

| Faction | Catalogue identity | Example access story |
|---|---|---|
| `tycho_union` | Modular industrial and salvage fittings | A yard job grants a loan kit and later purchase eligibility. |
| `coalition_navy` | Standardised equipment and certification | A service contract lends a restricted preset that must be returned. |
| `ceres_combine` | Commercial reliability and logistics | Delivery history unlocks certified parts and predictable resupply. |
| `pallas_syndicate` | Unusual aftermarket stock | A recovered item needs provenance review before it can enter a saved fit. |

**Specialist contract.** Keep conventional content available by default. Restricted EM, nuclear and original fictional items are rare scenario-specific choices with advance disclosure and a decline path. Example authored consequences include temporary service disruption, a lasting political inquiry or a quarantined cargo claim. Record civilian welfare, faction reaction, liability and the next available job. In custom skirmishes the host must opt in and every participant must accept the disclosed rules before joining. A changed ruleset requires renewed consent. Skirmish state cannot grant a campaign licence, alter reputation or transfer inventory.

## 7. Phase 15 · Recovery is a job

**Dead Weight** isolates the physical interaction on a `heavy_tug` with a loose cargo module and receiving berth. **Finders Keepers** adds ownership, a wreck, a customer and payment. **After the Silence** connects a live escort incident to rescue and later work. Each layer can be replayed independently.

| Stage | Decision and owner | Durable outcome |
|---|---|---|
| Survey | Ops records identity, survivors, condition, claimants and estimated useful cargo. Command prioritises rescue. | One incident record separates people, property and outstanding hazards. Unknown ownership remains unresolved. |
| Authority | Command requests permission, accepts a recovery contract, waits for adjudication or walks away. | Named claimant, allowed work, destination, fees, expiry and refusal reason. Rescue is independent of title. |
| Grapple | Helm positions the tug. Engineering confirms a compatible winch and accepts the industrial job. | The simulation records both bodies, attachment state, line length, load, capacity and operator. A duplicate request cannot create a second line. |
| Tow or transfer | Compare carrying a pod with towing the entire object. Watch tension, relative motion, remaining space and berth compatibility. | Motion reflects both masses and the line constraint. A release or snap leaves two moving bodies, a visible line event and a recoverable object. No teleport or instant stop. |
| Receipt | Deliver the identified item at the named berth or record partial delivery, return or abandonment. | Transfer custody once. Mark the original object consumed or transferred only after the receipt. A rejected delivery leaves it accounted for. |
| Settlement | Review gross value, condition, recognised share, fees, penalties, net credits and faction change. | A single job receipt reconciles inventory and funds. A retry, reload or second claimant cannot duplicate a reward. |

**Integrated handoff.** Save the civilian roster, relief agreement, wreck identity, position, title, outstanding work and contract clock at the escort boundary. The corvette can call a tug or defer recovery. A later crew sees the same unresolved job. Rescue-only, disputed claim and completed recovery must all remain coherent. Campaign consequences stay within their save. Sandbox outcomes stay in that world. Training and skirmish attempts are isolated.

## 8. Technical contract for future implementation

1. **One simulation.** Python owns the 60 Hz clock, authorisation, physics, costs, mission progression, outcomes and saves. Manual, assisted, AI and backup ShipOS intentions pass through the same checks. Godot and browser views render authorised snapshots. A local animation, acknowledgement or pin is never a simulated result.
2. **One new station surface.** Plan a reusable Godot `TacticalPanel` in the drawer, lobby, dedicated `--station tactical` view and bridge `SubViewport`. Add a responsive `/tactical` hub entry with pairing and touch support. Propose `seat:tactical` for the gateway, registered in the station, scenario, lobby, pairing and schema contracts together. MFD and hardware bindings inherit the same permissions. No new listener, UI framework or dependency is assumed.
3. **Compatibility.** Retain [Wire v2 and v3](SIM_CONTRACT_V2.md) clients. Negotiate a compact optional station view for relevant peers. Keep static catalogue metadata out of per-tick traffic. Project only authorised tracks, pin visibility, own resources and crew reports. Preserve existing pin types and the six-pin limit. A disappearing track or stale view has a visible reason and cannot reveal hidden information.
4. **Budget.** Sprint 50 reported a busy sandbox snapshot of 14,938 B against 15,000 B. Re-measure the Sprint 51 baseline and busy `sector_sandbox_v2` with the new seat, six pins, alerts and handoff. Preserve the 15,000 B fixture ceiling and 16 KiB framing limit. Do not append unconditional detail to every peer. Review any contract change before implementation.
5. **Traceability.** Correlate epoch, session, sequence, effective tick and revision with the outcome or terminal reason. Persist enough state to restore mid-gate, pending requests, ownership decisions, thermal balances, cargo custody and settlement identity. On reconnect require a fresh authorised view. Replays show recorded decisions and results without reissuing commands or payments.
6. **Change control.** At activation, reconcile each brief against the current tree and reserve the next available ADR for cross-sprint contracts in [DECISIONS.md](DECISIONS.md). The numbered ADR candidates in the briefs are placeholders. Future schema work includes OpenAPI, AsyncAPI, older clients and save migration. Keep [TEST_EVIDENCE.md](TEST_EVIDENCE.md) for actual runs only.

## 9. Acceptance and release decisions

The following checks apply to every brief where relevant. All new checks are **planned, unrun**. The two mission timings are provisional pacing targets. Obtain human keyboard feedback before setting qualification or balance thresholds.

| Evidence row | Required observation |
|---|---|
| Automated simulation | Fixed fixture and seed, expected state transitions, denied and repeated inputs, resource accounting, terminal reasons and deterministic replay. Compare uninterrupted runs against checkpoint restore and input schedules at 30/60/120 render FPS. |
| Native integration | Exercise real station input through the server to a visible change in Godot. Compare competing claims, takeover, disconnect, reconnect and restart. A dashboard image cannot prove movement or outcome. |
| Web and mixed crew | Compare Godot and a rendered paired browser at the same revision. Use real clicks, focus and touch paths as applicable. Verify observer denial, stale session rejection and shared state. Separate API checks from visual interaction. |
| Presentation and performance | Review 1280×760 through 4K, 1024×768 tablet, keyboard focus, touch targets, captions, high contrast and tritanopia. Labels, shapes and text must carry colour meanings. Recheck 1080p RTX 3060 targets of HIGH ≥120 FPS and ULTRA ≥90 FPS with busy scenes. |
| Physical devices | Record paired tablet, Dual-VKB and panel hardware separately with device and mapping. Emulation and injected input remain separate. |
| Human play | Cold-start solo, two players with split clients, then a full crew. Capture what each saw, felt and found blocking. Ask them to explain heading versus velocity, owner versus requester, actual cost, a refused request and the final outcome without coaching. |
| Independent review | Review timing, shared authority, conservation, restore and migration before sign-off. Document residual blockers, owner and retest case. |

**Future regression suite.** Retain `make flight-test`, `godot --headless --path cockpit --script res://tests/test_cockpit.gd`, the seven `make` targets `flight-smoke`, `crew-smoke`, `scenario-smoke`, `expanse-smoke`, `bridge-smoke`, `sector-smoke`, `fleet-smoke` and the 13-client mixed baseline in `make web-smoke`. Propose a dedicated `make tactical-smoke` from Sprint 52. It is a future deliverable. Follow [the UAT playbook](UAT_PLAYBOOK.md) for cold starts and preserve the Phase 11 baseline.

**Record per exact commit and scenario.** Include seed, build, roles, transport, device, input, expected result, observed tick and revision, actual state change, timings, artefact location and verdict. Mark unrun rows explicitly. After two bounded failures preserve logs, compare a known-good run and choose repair, rethink or park with an owner. A failed authority, conservation, privacy, replay or settlement check blocks expansion of the affected feature.

**Decision points.** Sprint 52 requires both PDC exercises and a coherent debrief. Sprint 53 requires an understandable civilian outcome before further rollout. Sprint 58 requires recoverable shared constraints. Sprint 63 requires compatibility, provenance and consent. Sprint 67 requires a reviewed evidence matrix and explicit release decision. Local automation alone cannot close human or device gates.

## 10. Sprint index

Each row links to a planning brief. Sprint 67 reuses the full sequence, beginning with Mission 0B.

| Phase | Brief | Playable fixture | Status |
|---|---|---|---|
| 12 | [Sprint 52 · Tactical Station, Dual-Role PDC & Mission 0B](SPRINT_52_TACTICAL_STATION_AND_QUALIFICATION.md) | *Range Day — Tactical Qualification* · `tactical_qualification_01` | **Approved planning direction — awaiting Sprint 51 completion** |
| 12 | [Sprint 53 · Live Escort & Crew Consequences](SPRINT_53_LIVE_ESCORT.md) | *The Long Way Home* · `tactical_escort_01` | **Approved planning direction — awaiting Sprint 51 completion** |
| 12 | [Sprint 54 · Advanced Tactical Interaction & Handoff](SPRINT_54_ADVANCED_TACTICAL_INTERACTION.md) | *Taking the Watch* · `tactical_watch_01` | **Approved planning direction — awaiting Sprint 51 completion** |
| 13 | [Sprint 55 · Linked Thermal Systems & Engineering](SPRINT_55_LINKED_THERMAL_SYSTEMS.md) | *Heat Debt* · `thermal_debt_01` | **Approved planning direction — awaiting Sprint 51 completion** |
| 13 | [Sprint 56 · Stealth Contracts & Signature History](SPRINT_56_STEALTH_AND_SIGNATURES.md) | *Quiet Passage* · `quiet_passage_01` | **Approved planning direction — awaiting Sprint 51 completion** |
| 13 | [Sprint 57 · EW, ECW & Countermeasures](SPRINT_57_EW_ECW_AND_COUNTERMEASURES.md) | *Bad Reception* · `bad_reception_01` | **Approved planning direction — awaiting Sprint 51 completion** |
| 13 | [Sprint 58 · Degraded Operations & Recovery](SPRINT_58_DEGRADED_OPERATIONS.md) | *Running on Reserve* · `reserve_watch_01` | **Approved planning direction — awaiting Sprint 51 completion** |
| 14 | [Sprint 59 · Drydock 3.0, Faction Access & Fittings](SPRINT_59_DRYDOCK_AND_FACTIONS.md) | *Fit for Purpose* · `drydock_fit_01` | **Approved planning direction — awaiting Sprint 51 completion** |
| 14 | [Sprint 60 · Rocket, Missile & Torpedo Families](SPRINT_60_EQUIPMENT_FAMILIES.md) | *Proving Ground* · `family_trials_01` | **Approved planning direction — awaiting Sprint 51 completion** |
| 14 | [Sprint 61 · Unguided, Guided & Smart Variants](SPRINT_61_EQUIPMENT_VARIANTS.md) | *Factory Acceptance* · `variant_trials_01` | **Approved planning direction — awaiting Sprint 51 completion** |
| 14 | [Sprint 62 · Fixed & Tracking-Gimbal Rail Mounts](SPRINT_62_RAIL_MOUNTS.md) | *Fleet Trials* · `mount_trials_01` | **Approved planning direction — awaiting Sprint 51 completion** |
| 14 | [Sprint 63 · Restricted Fictional Payloads & Consequences](SPRINT_63_SPECIALIST_PAYLOADS.md) | *The Unmarked Cargo* · `unmarked_cargo_01` | **Approved planning direction — awaiting Sprint 51 completion** |
| 15 | [Sprint 64 · Industrial Grapple, Winch & Cargo Handling](SPRINT_64_INDUSTRIAL_GRAPPLING.md) | *Dead Weight* · `dead_weight_01` | **Approved planning direction — awaiting Sprint 51 completion** |
| 15 | [Sprint 65 · Salvage Rights, Recovery Jobs & Economy](SPRINT_65_SALVAGE_ECONOMY.md) | *Finders Keepers* · `finders_keepers_01` | **Approved planning direction — awaiting Sprint 51 completion** |
| 15 | [Sprint 66 · Integrated Missions & Persistent Aftermath](SPRINT_66_INTEGRATED_OPERATIONS.md) | *After the Silence* · `after_silence_01` | **Approved planning direction — awaiting Sprint 51 completion** |
| 15 | [Sprint 67 · Tactical Operations Release Candidate & Acceptance](SPRINT_67_TACTICAL_ACCEPTANCE.md) | *Full progression review* · `tactical_qualification_01` | **Approved planning direction — awaiting Sprint 51 completion** |
