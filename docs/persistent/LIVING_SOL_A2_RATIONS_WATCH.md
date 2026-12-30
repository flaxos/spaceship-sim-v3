# Living Sol A2 · Ceres rations receiving watch

First A2 slice on main `5cd4b97`, feature revision `2cf95b5`. [Programme roadmap](LIVING_SOL_ADVENTURES_ROADMAP.md) · [A0 and A1](LIVING_SOL_A0_A1.md).

## Play the pilot

From the usual checkout, start the local universe and join as the Hesper captain. Take the water-ice job to High Depot and settle it. Accept and fully load the rations return freight. Approve the Balanced route to Low Depot. During the return coast, Low Depot Receiving may ask for an optional cargo confirmation in the existing Comms Deck. Accept, decline or let its window close. The freight job proceeds in all three cases.

After confirming, hard latch at Low Depot and deliver the full load. While docked, Receiving can send a second hail. Signing its log records +2 Ceres Combine standing. The depot receives the same physical rations and pays the same freight escrow regardless of the radio choices. The accepted report, offer reason, follow-up deadline and terminal outcome survive save reopen. The second offer waits for full settlement, available Comms, and recent authenticated bridge activity from the ship owner. The return crosses sessions at local quickstart rates.

The Ambient Event Director evaluates personal opportunities on shared simulation time. It checks recently active ship owners at most once per simulation minute. Existing hails take priority. A personal offer is visible to its owner in the Comms Deck and respects the Command seat. The activity lease clears on restart. Hails expire on shared time, including when their captain is offline. Ceres freight still travels and settles through the existing trade ledger.

## Encounter catalogue

Eight templates share one scheduler and Comms history, including two dispatches that use prior work. Ceres Receiving reads actual freight custody and settlement. Signing still awards +2 Combine standing once per account. The other desks use the same jobs, settlements and public boards the captain already uses.

| Desk | Reply and consequence |
| --- | --- |
| Passenger Desk | Hold the existing paired return service for this captain and ship for 15 simulation minutes, if it is still open and the ship has suitable berths. Book it in Passenger Services, then board and fly as usual. The hold expires on the shared clock. |
| Dockyard Shift | File a preparation sheet. The captain's next overhaul for this ship at the same yard within 48 simulation hours requires 20% less workshop time. Ordinary spares and labor charges still apply. |
| Survey Archive | Keep the calibration. The same survey series has 20% more sampling range when next accepted by this captain for this ship within 48 simulation hours. A live rush at the sponsor port can also prompt a private dispatch for the public mining opportunity. |
| Harbour Records | File the decoded recorder with Rescue Dispatch. For 48 simulation hours, a public rescue at the filing port can prompt a private dispatch with the actual recovery brief. The ordinary recovery and settlement rules apply. |
| Relief Desk | Ask Port Control to extend the live shortage by 30 simulation minutes. Each shortage gets one extension across all captains. The goods, target quantity, escrow and settlement still come from Sector Crises. |

Active dispatch terms appear in **Faction Story Arcs**, and replies and dispositions appear in the existing **Comms Deck**. A shortage brief drops out of Story Arcs once the crisis closes. Declining or missing a request leaves the original service available through its normal board. A desk reply can also close with a partial outcome if the paired return was taken or Port Control already extended the crisis.

The director weighs only eligible templates in the destination region, selects a roster voice with the same seeded inputs, and persists the template version, source, ship, port, choices and outcomes. Each owner gets a single active opportunity across ships, a 30-simulation-minute quiet period after an outcome and a longer per-template cooldown. The Comms deck shows why civilian channels are quiet. A Ceres v1 receiving journal migrates on load, keeping its original hail IDs and any outstanding follow-up deadline. The owner journal retains the most recent encounter per template and the Comms deck displays the most recent eight entries across ordinary and civilian hails.

### Rehearse and validate

Open **Creator → Story & Campaigns → Civilian Encounters** on local Creator, or use an administrator session on a PU host. Pick a region, template and seed. Choose a reply or let the offer expire. The rehearsal uses declared evidence for each beat and exercises the same schema, graph and seeded selection. Its preview works in isolation from any PU store. The **Validate a draft catalogue** panel accepts JSON and can copy the stock document as a starting point. Use seeded regional selection to preview a custom template ID from a draft.

The stock catalogue is in [civilian_encounters.json](../../flight_lab/universe/civilian_encounters.json). Define a new `version` for a changed graph and keep previous versions for active saves. Version 1 supports a short acyclic dialogue graph with explicit decline and expiry in every beat and a completed or partial terminal outcome. Every beat names its authoritative evidence type and a compatible berth or coast mode. Fixed stations must have a public stock berth and an eligible region. Follow-ups retain the same port and source, including the loaded-to-delivered transition for the supported rations contract. A draft cannot issue cargo or credit payouts. The stock desk actions are server rules bound to their template, version and reply. Creator previews dialogue against fixture evidence. Saved version 1 offers retain their original choices.

## Evidence

| Check | Observed result |
| --- | --- |
| Fresh seed 2026, real Ceres flight integrator, SQLite and REST v2 | Quiet outbound for this pilot. The return report appeared at T+9h06m during coast. The report survived SQLite reopen. Cargo settlement came first at Low Depot, then the receipt hail. A crew credential could read ship Comms and got an unknown-hail response when trying the private offer ID. Repeats after reopen produced no second decision or standing increase. |
| Chrome desktop, production `/universe` UI pointed at an isolated gateway | Clicked both Comms choices and saw both outcomes in the hail history. The flight trace advances an isolated clock in small increments and uses the ordinary plan, load, and settlement requests. |
| Conservation and alternatives | Accept, decline, expiry and offline traces delivered 250 kg and paid exactly 1,400 Cr once. Every run reconciled. Only signing added +2 to the post-freight standing. Seeded shift selection covered both dispatchers. |
| Existing client entry and related regression | Local quickstart launched an isolated PU and Godot joined from the real Main Menu. The 9 targeted freight, PU-31 Comms and PU-36 director tests passed, including their Chrome desktop and mobile-viewport checks. Headless Godot Comms, lore lint and the strict 50-scenario audit passed. |

Reproduce the interactive trace with `python3 -m tools.sol_first_hour_trace --career freight --watch accept --screenshots /tmp/sol-a2-proof`. Use `decline`, `expire` or `offline` in place of `accept` for the alternative paths. The browser is optional for the automated fixture. The A1 quiet-voyage comparison remains reproducible with the same trace.

## Catalogue checkpoint evidence

| Surface | Observed result |
| --- | --- |
| Normal `/universe` in desktop Chrome and native Godot 4.4.1 | Seed 2026 offered the same Ivo Marek report at T+9h06m. Both clients confirmed the report and signed after the real Low Depot settlement. The native run opened the actual Main Menu, selected the Persistent Universe, entered the 3D bridge with F1, and answered both through F2 Comms in headless Godot. |
| Seeded replay, recovery and conservation | Two seed-2026 runs matched the report ID, voice, offer time and final result. Seed 2029 chose Mara Venn. Accept, decline, expiry and offline fixtures each delivered 250 kg and paid exactly 1,400 Cr once. Only signing added +2 standing. Replies repeated with the same command ID across reopen replayed the original result. The crew credential could read ordinary Comms but could not see or resolve the captain's private hail. A migrated awaiting-delivery record expired while offline. |
| Regional selection, workload and related systems | The 128-seed fixture exercised different eligible selections and regional distributions. A real sector shortage offer waited for owner presence and busy Comms to clear, then recorded an acknowledgment with the ledger unchanged. New shortage evidence during the template cooldown stayed quiet. The ordinary passenger route still completed both legs. Lore lint and the strict 50-scenario audit passed. |
| Creator in desktop Chrome | The Story editor rehearsed both rations beats and the expiry branch through the actual Civilian Encounters controls. Validation tests rejected a dangling beat, cycle, unreachable beat, unknown anchor, incompatible context and unauthorized payout. A non-admin PU request could not rehearse. |

Run `python3 -m tools.sol_first_hour_trace --career freight --watch accept --native` for native controls. Use `--screenshots /tmp/sol-a2-catalogue` in place of `--native` for Chrome. Use `--seed 2029 --watch decline`, `expire` or `offline` for alternative dispositions. The traces advance a disposable SQLite universe through the real flight integrator with ordinary plan, trade and Comms requests. Run `python3 -m unittest tests.test_sol_first_hour tests.test_cs03_story_campaign_editor` for replay, migration, validation, cooldown and Creator checks.

## Consequence checkpoint

| Check | Observed result |
| --- | --- |
| Passenger arrival and return | Seed 2026 flew both Ceres legs with the real integrator. The completed outbound rotation produced a roll call. Chrome and native Godot F2 each held the existing return manifest, then the trace boarded and settled it using ordinary passenger requests. Each leg paid 850 Cr and each crew disembarked at the booked destination. |
| Yard, survey, recorder and relief | Fixtures use ordinary work orders, sample collection and settlement, wreck salvage and decode, and spot cargo delivery. Chrome and native F2 passed all four replies. Local positioning fixtures shorten the approach for these jobs. The yard scopes preparation to the original port and consumes it once. The survey range changes without changing the bounty. The recorder and archive contacts surface actual rescue and rush targets. The shortage extends and settles through one escrow with a reconciled ledger. |
| Authority and recovery | Tests hand Command to a second authorized captain and back while a private hail is active. The seat holder cannot read the owner's offer. Undocking interrupts the yard reply. Unclean reopen and administrative Freeze preserve the pending offer and the completed reply. Repeating an identical command returns its recorded result. Declining and expiring while offline leave the shortage deadline unchanged. |

Run `python3 -m tools.sol_first_hour_trace --career passengers --roll-call --native` for the native passenger trace, or replace `--native` with `--screenshots /tmp/sol-a2-passenger` for Chrome. Run `python3 -m unittest tests.test_sol_civilian_consequences` for the local workflow fixtures. Set `SOL_A2_CLIENT=native` or `SOL_A2_CLIENT=chrome` for the same fixtures with live Comms controls.

## Scheduler and settlement checkpoint

| Check | Observed result |
| --- | --- |
| Seeded multi-region recurrence | Two disposable full-Sol saves with seed 2026, three player ships and eight NPCs each ran for 26.28 simulation hours. Reversing the owner presence order produced the same relief offer IDs, ordinals, voices and creation times. Belt (Ceres Low Depot) and Saturn (Titan Industrial Hub) both withheld fresh shortage evidence on the last scripted scan before the 12-hour cooldown and offered it on the first scripted scan after it. |
| Mixed work and exact settlement | A real drive overhaul elicited the yard dispatch in the same run as three rounds of regional shortage work. Each Ceres sale delivered 240 kg and produced one persisted custody receipt and one treasury payout for the full posted reward. The Titan requests received one extension each. Replaying both Comms replies and the spot buy and sell command IDs after each SQLite reopen returned the original results and preserved ledger reconciliation. |
| Save and Comms observations | The journal held two templates for the Ceres owner and one for the Titan owner after three relief rounds. Both Comms histories stayed within eight unique entries. DB/WAL byte samples after each round were 1,323,008/4,544,392, 1,789,952/4,577,352, and 2,146,304/4,853,392 in both runs. Whole-fixture CPU was 1.76–1.85 seconds per run on Flax's devbox. These are short accelerated fixtures with scripted presence, seeded berths, and unrelated organic events deferred. The SQLite samples include ordinary ledger and checkpoint writes. |
| Representative NPC count | A separate run of the same fixture with the stock 105 NPCs and three player ships passed in 11.33 seconds wall and 7.59 seconds CPU. Timing the civilian watch callback measured 2.46 ms of CPU across 14 coarse-advance calls, including work triggered by those calls. The final sample was 8,101,888 DB bytes and 7,160,592 WAL bytes. This samples bulk simulator advancement with two scripted owners. |
| Native interruption | On the PR #150 baseline, the existing yard test used the real undock command and rejected the pending reply away from berth. It then fixture-positioned at the original yard and answered through native Godot F2 after admin Freeze recovery. |
| Local regressions | Six civilian consequence tests passed on this checkpoint. On the PR #150 baseline, the 16 consequence, first-hour and Creator tests passed, including the REST freight/passenger traces. Lore lint and the strict 50-scenario audit passed. |

Run `SOL_A2_SOAK_METRICS=1 python3 -m unittest tests.test_sol_civilian_consequences.CivilianSchedulerSoakTests -v` for the two seeded runs. Run `SOL_A2_CLIENT=native python3 -m unittest tests.test_sol_civilian_consequences.CivilianConsequencesTests.test_yard_prep_waits_for_return_and_is_used_once -v` for the native interruption fixture.

## Civilian survey checkpoint

Seed 2026, one Hesper captain on `9c18d3e5a8e7d3345c31750b74b32112821c6ada` in three disposable Ceres SQLite saves. The trace advances the shared clock while the ordinary flight integrator moves the ship. The earlier [PR #152 checkpoint](https://github.com/flaxos/spaceship-sim-v3/pull/152) ended its return flight at sponsor standoff and positioned the ship at the berth for Comms.

| Surface | Observed result |
| --- | --- |
| Desktop Chrome 159 | The production `/universe` page accepted the plume survey, flew to the site and collected the first sample. The pilot returned to Low Depot standoff, where an early latch was rejected. Bridge controls engaged Dock Align, interrupted the approach, resumed it and hard-latched `berth_alpha` at 13.10 m and 1.205 m/s. Fleet Roles delivered the sample at the berth for 1,200 Cr. |
| Native Godot 4.4.1 | The headless desktop build joined from the normal Main Menu and used the science board to accept, fly to site and collect. The Orbital View rendezvous returned to Low Depot. The F1 bridge used I to begin Dock Align, X to interrupt it, I to resume and L for the same hard latch. The science board delivered at the berth for 1,200 Cr. |
| Archive and public rush | Authenticated play at the latched berth brought in the Survey Archive contact. Both Comms clients kept the calibration and read the later dispatch. An ordinary captain action triggered the live public rush. Both clients displayed it on the Sector Crises board. Chrome followed its Fly to Site button. The native trace used the player rendezvous command for that same target. Both traces reached and prospected the actual deposit named by the private dispatch, `belt_rush_ceres_001`. |
| Effective calibration and persistence | Both clients accepted a second plume survey and collected it at 15,444.4 m, inside the calibrated 16,800 m limit and beyond the 14,000 m stock limit. The trace used an ordinary outbound rendezvous and paused clock advancement inside the additional range for sampling. The sample, one-use calibration and unchanged bounty survived SQLite reopen. The wallet received one survey payout and the ledger reconciled. The REST run reproduced the latch, dispatch and sample. |

The clients now send the same Helm session on rendezvous and bridge commands. Native Godot also refreshes Sector Crises while docked, before the station services poll.

```sh
survey_test=tests.test_sol_civilian_consequences.CivilianConsequencesTests.test_real_sample_settlement_calibrates_the_next_survey
SOL_A2_CLIENT=chrome SOL_A2_SURVEY_EVIDENCE=1 python3 -m unittest "$survey_test" -v
SOL_A2_CLIENT=native SOL_A2_SURVEY_EVIDENCE=1 python3 -m unittest "$survey_test" -v
SOL_A2_SURVEY_EVIDENCE=1 python3 -m unittest "$survey_test" -v
```

## Civilian rescue and repeat-yard checkpoint

Seed 2026, Hesper at Ceres Low Depot, with separate disposable SQLite saves. The rescue save starts with a derelict 4 km from the berth. The yard save starts with wear on four subsystems. After setup, the ship moves through production rendezvous, transfer and docking commands while the harness advances the shared clock. Desktop Chrome 159.0.8154.58 and headless desktop Godot 4.4.1 ran both journeys on `e5b0a86bcb28eda3a90689e78e3923643dd1f5c7`. The REST run on `1bd8d171af270892b5c2515a5cc2a506c3d240f6` checks the authorized automatic latches against the scheduler's capture-corridor metrics. The four latches occurred at 1.17–3.39 m and 0.191–0.667 m/s.

| Surface | Observed result |
| --- | --- |
| Recorder and private dispatch | Both clients rendezvoused with the starting wreck at 79.16 m and 1.192 m/s, recovered its recorder and 180 kg of finite alloy, returned to Low Depot and decoded it. The captain filed the case through Comms and read the later private Rescue Desk dispatch for the same wreck listed on the public Sector Crises board. A crew account had no access to the private offer. |
| Public rescue and payment | Both clients used the public crisis action to approach the adrift vessel from 17,974.6 m to 79.11 m at 1.189 m/s. The live salvage controls recovered the recorder once. Station service decoded it after the return latch. SQLite recovery preserved the recorder, one custody receipt and one 3,500 Cr treasury payout. Another account with Captain authority on the same ship could view the recovered recorder and was denied decode. Repeat salvage and repeat decode were rejected. |
| Actual repeat-yard service | Both clients completed the first Low Depot overhaul and kept its preparation sheet through Comms. They flew to High Depot and completed a full-duration service there, then flew back and latched at the original Low Depot `berth_alpha`. The outbound and return transfers consumed 111.64 kg and 32.45 kg of main propellant. The Low Depot RCS overhaul took 576 of the standard 720 workshop seconds. It consumed the normal 3.6 kg of machine parts and 2 kg of filtration spares and incurred the normal 22 Cr labor charge. Its order, receipt and consumed preparation survived SQLite recovery. The next overhaul took the full workshop time. |
| Decline and expiry | The REST trace declined the yard release and completed another standard-price, standard-duration overhaul. A second rescue trace let the private dispatch expire across recovery. The public case kept its deadline and escrow. The captain then approached the wreck from 30.2 km, recovered the recorder and settled the same public grant. |
| Training isolation | Native Main Menu launches of `tutorial_01` and `shakedown_00` reached armed local Helm. An isolated PU gateway running alongside recorded zero sessions, PU Helm claims, owner presence or civilian journal entries during the two launches. |

Accelerated approach now coasts the target wreck to the flight clock. A research wreck can yield its recorder even when it has no recoverable cargo. Decode and the associated grant settle together. Workshop completion saves the finished order, spares and labor settlement together.

```sh
journeys=tests.test_sol_civilian_consequences.CivilianConsequencesTests
SOL_A2_CLIENT=chrome SOL_A2_JOURNEY_EVIDENCE=1 python3 -m unittest "$journeys.test_recovered_recorder_opens_a_later_rescue_dispatch" "$journeys.test_yard_prep_waits_for_return_and_is_used_once" -v
SOL_A2_CLIENT=native SOL_A2_JOURNEY_EVIDENCE=1 python3 -m unittest "$journeys.test_recovered_recorder_opens_a_later_rescue_dispatch" "$journeys.test_yard_prep_waits_for_return_and_is_used_once" -v
SOL_A2_JOURNEY_EVIDENCE=1 python3 -m unittest tests.test_sol_civilian_consequences -v
```

## Tow-collar rescue checkpoint

Seed 2026, Hesper at Ceres Low Depot in disposable saves. The public Sector Crises board provided the actual adrift research vessel. The captain flew to the wreck, attached the tether, then used an ordinary rendezvous to Low Depot with the tether attached and the clock advancing through the live 60 Hz flight loop. Use the ShipOS command `rendezvous ceres_low_depot` for the Chrome return. In native Godot, Shift+T attaches and delivers when the collar is ready. After delivery, engage Dock Align and manually issue the latch.

| Check | Observed result |
| --- | --- |
| Physical tow and return | The loaded tether closed from 17,515.3 m to 217.1 m from the delivery collar and reached 1,684.2 N peak tension. Delivery released the line and transferred the wreck to Low Depot. Chrome and headless desktop Godot hard-latched Hesper at `berth_beta`, 9.75 m from the collar at 1.159 m/s. |
| Custody and exact settlement | The station took 1,050 kg of hull alloy and paid its normal tow compensation once. The rescue treasury paid one 3,500 Cr grant. SQLite recovery retained the retired wreck, one receipt per settlement, the tow-custody recorder and Hesper's berth. Duplicate delivery was refused, and decoding the recorder after docking produced no second grant. The ledger reconciled. |
| Dock Align on the recorder return | On main `011b291`, two actual wreck returns reached station standoff but their manual latch attempts were denied at 73.19 m and 74.03 m. Intercept could drop into collar hover on a small velocity correction while still outside the final approach. Its rotating clearance waypoint also used the collar's velocity without the waypoint offset's rotation. Dock Align now tracks the moving intercept point using both main thrust and RCS until it can enter the final approach. The recorder return latched at `berth_alpha`, 8.89 m out at 1.059 m/s. |

The flow and regressions are in `24588339a64ed3261b1e39c9ffbd5b8315ac0393`. After tow delivery, the bridge targets the delivery station when its selected wreck has just retired. The world checkpoints the released tether, custody, recorder and grant together.

```sh
tow_test=tests.test_sol_civilian_consequences.CivilianConsequencesTests.test_public_rescue_tows_wreck_to_collar_and_hard_latches
SOL_A2_JOURNEY_EVIDENCE=1 python3 -m unittest "$tow_test" -v
SOL_A2_CLIENT=chrome SOL_A2_JOURNEY_EVIDENCE=1 python3 -m unittest "$tow_test" -v
SOL_A2_CLIENT=native SOL_A2_JOURNEY_EVIDENCE=1 python3 -m unittest "$tow_test" -v
python3 -m unittest tests.test_sol_civilian_consequences.CivilianConsequencesTests.test_dock_align_from_recorder_return_bearing -v
```

## Live owner concurrency checkpoint

The short benchmark from [PR #156](https://github.com/flaxos/spaceship-sim-v3/pull/156) ran against production code at `44604600fdd6eb7d485bb9af23d8e054beab8534`. Its original `python3 -m tools.sol_a2_live_soak` defaults used 65 idle seconds and 80 loaded seconds. It created a disposable SQLite file and ran the production `universe_cli serve` loop and gateway in-process. Seed 2026 used full Sol, 105 NPCs and three starter ships at a requested 4× rate on an i7-7700K with Python 3.12.3. Two authenticated owners (`hesper_01` and `kestrel_03`) used the same v4 WebSocket subscription and v2 ship state and Comms routes as `/universe`. They polled at roughly 1.2-second intervals. Two seeded depot shortages supplied real eligibility evidence. Each owner declined one private relief offer and replayed the same reply command ID. A fixture burst of 12 ordinary hails per ship after the replies exercised full and mixed Comms history.

| Measurement | Idle baseline, zero clients | Two owners on the same save |
| --- | ---: | ---: |
| Wall seconds / simulated seconds / logical ticks advanced | 65.000 / 260.000 / 15,600 | 80.149 / 320.583 / 19,235 |
| Serve scheduler wall time p50 / p99 / max per call, ms | 1.141 / 13.517 / 131.995 | 2.451 / 61.933 / 283.226 |
| Maximum recorded clock debt, ms of simulation time | 16.666 | 16.653 |
| Process CPU / serve scheduler thread CPU, seconds | 7.375 / 6.686 | 21.705 / 18.396 |
| Civilian callback thread CPU / calls | 0 / 0 | 13.115 ms / 3,654 |
| Process RSS start → end, KiB | 75,068 → 85,208 | 85,208 → 185,544 |
| SQLite DB bytes start → end | 3,686,400 → 3,686,400 | 3,686,400 → 5,685,248 |
| SQLite WAL bytes start → end | 0 → 3,164,192 | 3,164,192 → 6,002,872 |
| Authenticated HTTP requests / response-body bytes | 0 / 0 | 264 / 2,558,299 |
| WebSocket polls / snapshot frames / measured response frame bytes | 0 / 0 / 0 | 134 / 134 / 1,809,270 |
| Comms bounds | Empty | One civilian template per owner and 26 stored hails. Each client saw 63 full samples of eight unique history entries. |

The two HTTP client p99 times were 216.1 and 178.8 ms. The scheduler timings are per serve-loop call, which can advance a batch or coarse interval of logical ticks. Periodic checkpoints and HTTP handlers run outside that timer. Process CPU and RSS include the in-process harness and both clients. Traffic counts cover HTTP response bodies and re-encoded WebSocket response frames after subscription, including pongs. The focused suite overlapped part of this single devbox measurement. The run kept pace with the requested shared clock. The higher loaded scheduler tail and roughly 98 MiB increase in RSS warrant a longer run with repeated memory samples. SQLite endpoints include ordinary world and checkpoint writes. The short windows establish observed growth, and memory and storage stability over hours of real traffic remain unverified. The 26.28-simulation-hour fixture above provides separate accelerated evidence. This run exercised live protocol traffic and did not sample rendering.

Focused checks passed with `python3 -m unittest tests.test_sol_civilian_consequences tests.test_sol_first_hour tests.test_cs03_story_campaign_editor -q` (21 tests), `python3 -m tools.lint_lore_copy`, and `python3 -m tools.audit_scenarios --strict` (50/50).

## Sustained live performance and native frames

Production code at main `4d663d73168b449c766a7f0206bb502310aacb34`. Both runs used fresh disposable Sol saves, OS-assigned loopback ports, seed 2026, 105 NPCs, three starter ships and a requested shared rate of 4×. The devbox ran Linux with an i7-7700K and Python 3.12.3. The production PU service continued separately on its own listener and save.

```sh
python3 -m tools.sol_a2_live_soak > /tmp/sol-a2-server.json
python3 -m tools.sol_a2_live_soak --idle-seconds 65 --active-seconds 100 \
  --sample-seconds 50 --render-native > /tmp/sol-a2-native.json
```

The first command samples two idle minutes followed by ten loaded minutes. The same two authenticated owners stay subscribed over the production WebSocket throughout load, polling roughly every 1.2 seconds and fetching ship state and Comms via REST. Each owner declines one eligible shortage hail and repeats the request with the same command ID. Once both declines register, the fixture queues 12 ordinary hails per ship per sampling interval. The benchmark checks that each Comms response has up to eight unique history entries. The native command requires a working graphics session. It starts the real Helm scene through `./play.sh` with a disposable profile, enters through the Persistent Universe Main Menu and operates the live Orbital and 3D Bridge controls while both protocol clients continue. Both measured native views are at berth.

### Server-only run

Each row ends an approximately 60-second window. RSS, SQLite main-file size, WAL size and retained hails are endpoint samples. The scheduler timings cover each production serve step, including its batches. Persistence times cover calls to the world persistence wrapper, which can occur outside a timed serve step.

| Window | Clock rate | RSS MiB | SQLite DB / WAL MiB | Scheduler p99 / max ms | Persistence max ms | Stored hails |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Idle 1 | 3.999 | 80.8 | 3.52 / 0.00 | 13.6 / 112.5 | — | 0 |
| Idle 2 | 4.000 | 105.5 | 3.52 / 3.02 | 14.5 / 119.0 | 305.7 | 0 |
| Loaded 1 | 4.000 | 173.3 | 5.41 / 6.69 | 24.4 / 158.7 | 174.0 | 26 |
| Loaded 2 | 4.000 | 172.4 | 6.46 / 6.69 | 23.2 / 166.9 | 207.9 | 51 |
| Loaded 3 | 4.000 | 180.1 | 7.52 / 6.69 | 21.4 / 157.3 | 196.1 | 75 |
| Loaded 4 | 4.000 | 184.2 | 8.57 / 4.08 | 16.9 / 241.5 | 163.6 | 99 |
| Loaded 5 | 4.000 | 173.0 | 9.63 / 5.73 | 18.2 / 162.5 | 190.1 | 123 |
| Loaded 6 | 4.000 | 176.0 | 10.18 / 8.79 | 14.1 / 218.7 | 252.6 | 148 |
| Loaded 7 | 4.000 | 173.0 | 10.18 / 8.79 | 19.0 / 149.3 | 211.7 | 172 |
| Loaded 8 | 4.000 | 173.5 | 10.18 / 4.33 | 18.7 / 161.7 | 224.5 | 196 |
| Loaded 9 | 4.000 | 186.5 | 10.91 / 6.00 | 16.6 / 222.6 | 212.0 | 220 |
| Loaded 10 | 4.000 | 175.3 | 11.44 / 10.14 | 17.4 / 179.7 | 287.9 | 244 |

The idle baseline advanced 479.983 simulation seconds in 120.000 wall seconds. The two-owner phase advanced 2,400.017 simulation seconds in 599.993 measured wall seconds, with maximum post-step clock debt of 16.667 ms. Idle process CPU was 13.604 s and scheduler thread CPU was 12.164 s. Loaded process CPU was 126.943 s and scheduler thread CPU was 102.950 s, including 0.103 s across 29,917 civilian watch callbacks. Process CPU and RSS include the server, the harness and the two in-process protocol clients.

RSS started at 71.5 MiB, reached 105.5 MiB before the owners joined and ended at 175.3 MiB. Loaded endpoint samples ranged from 172.4 to 186.5 MiB while the fixture continued adding ordinary hails. The SQLite main file grew from 3.52 to 11.44 MiB and held at 10.18 MiB for three samples before growing again. WAL file size fell twice during load and ended at 10.14 MiB. The pattern is consistent with the store's existing periodic WAL truncation and checkpoint recycling. Longer sessions and workloads with more durable actions may have a different storage profile.

| Owner ship | HTTP requests / response bytes | HTTP p99 / max ms | WebSocket polls / snapshot frames / response bytes | Full Comms samples |
| --- | ---: | ---: | ---: | ---: |
| Hesper | 992 / 10,006,627 | 15.3 / 182.9 | 499 / 499 / 6,941,337 | 493 |
| Kestrel | 994 / 9,715,404 | 16.7 / 251.9 | 499 / 499 / 6,623,691 | 494 |

WebSocket byte counts are re-encoded response frames after subscription, including pongs. HTTP counts cover response bodies. Each authenticated owner stayed connected and declined exactly once, and the duplicate command returned the same result marked as replayed. Each owner’s Comms deck showed eight unique entries when full. The 244 stored hails sampled at the end include fixtures and ambient traffic. A clean read-only reopen recovered tick 172,800 and one civilian template per owner. The 26.28-simulation-hour fixture documented above complements this live sample with accelerated consequence and recovery coverage.

### Native rendered sample

Godot 4.4.1 official, Vulkan 1.4.329 Forward+ on the NVIDIA RTX 3060 (driver 595.112.07), X11, 1280×760 window, VSync enabled on a 59.95 Hz display. The probe warms each view for five seconds and measures about twenty seconds between render-completion callbacks. Those intervals include rendering, main-thread work and presentation cadence. Two protocol owners stay active throughout and the Godot process joins as a third session using the Hesper captain. The loop advances at 4× on the same host as the renderer.

| Build / live view | Frame intervals | Client state updates | Frame p50 / p95 / p99 / max ms |
| --- | ---: | ---: | ---: |
| Main / Orbital | 1,138 | 194 | 16.7 / 25.7 / 69.0 / 134.2 |
| Main / 3D Bridge | 894 | 429 | 21.8 / 41.2 / 91.9 / 151.5 |
| Candidate / Orbital | 1,143 | 195 | 16.7 / 24.6 / 73.9 / 191.8 |
| Candidate / 3D Bridge | 1,182 | 466 | 15.4 / 28.9 / 42.4 / 49.9 |

The initial Bridge trace prompted a review of the native state callback. It deep-copied and refreshed the Orbital workspace on each update even while the desktop workspace was hidden. The desktop overlay now retains one pending snapshot while hidden and applies the latest snapshot when Orbital becomes visible again.

On the candidate, live state advanced through 466 Bridge updates while the hidden desktop panel held its last displayed state. Returning to Orbital applied the latest state immediately. The run held 4× in both loaded windows and clean reopen verified the full civilian journal. The Bridge p99 fell from 91.9 to 42.4 ms in this paired sample. Orbital still showed intermittent long frame intervals. Candidate root-viewport GPU p95 times were 3.5 ms in Orbital and 4.8 ms in Bridge. Further Orbital pacing work belongs with the native cockpit performance track. The measurements characterize these desktop views at berth, with the server and renderer sharing the devbox.

The 22 focused A2 and launcher tests and the separate headless native yard-prep test passed. The candidate also passed all three live-loopback checks below, lore lint, and the strict audit (50/50, largest single-ship raw snapshot 14,911 bytes against the audit's existing 15,000-byte limit).

```sh
python3 -m unittest \
  tests.test_pu14_live_3d_pu_bridge.PU14Live3DBridgeTests.test_live_godot_pu14_3d_bridge_e2e \
  tests.test_pu07_ceres_transfer_e2e.PU07CeresTransferE2ETests.test_quickstart_detached_server_and_live_godot_join_persistent_e2e \
  tests.test_g03_android_companion.TestG03AndroidCompanion.test_03_godot_mobile_ui_loopback_pu_smoke -q
python3 -m tools.lint_lore_copy
python3 -m tools.audit_scenarios --strict
```

The sustained live-owner and native-render evidence closes the automated A2 measurement gate. Physical Android and human acceptance stay open.

## Remaining A2 acceptance

- Run the packaged Android client on a physical device through private Comms, reconnect and a visible job consequence.
- Record separate human UAT through the normal game entry points, including a quiet voyage, decline or expiry, a completed dispatch and a later consequence.
