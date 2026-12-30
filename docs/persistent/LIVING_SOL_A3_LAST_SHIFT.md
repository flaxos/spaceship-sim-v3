# Living Sol A3 · The Last Shift

The first authored Ceres journey starts at **Low Depot**. In the browser, use **Open Mara’s dispatch** on the mission card. In the desktop cockpit, use **Faction Story Arcs** in the Orbital panel. The account that owns the ship opens the journal and answers in Comms. Freight, rescue, flight and port services still use their normal controls.

| Beat | At the controls |
| --- | --- |
| Finch distress | Take the regular water-ice contract if working freight, or open the dispatch without a load if working rescue. Mara Dain offers a fifteen-minute reply window. Keep the ice run, decline, take the call or relay it. An available civilian ship at Low Depot can repeat the call and secure a one-time four-hour extension on the existing public grant. The public response still needs a real recovery. |
| Recorder | Use **Fly to Site** in Sector Events, recover the recorder in salvage range or deliver Finch on the tow collar, and decode the recorder after docking. The public report identifies the failed cargo drive at High Depot. The original grant pays through rescue escrow. Following a grant expiry, the wreck remains in the salvage display and its recorder can still release the yard work. |
| Component freight and yard | Take **High Depot Cargo Drive Bank · Replacement Kit** in Freight at Low. Load its 120 kg of machine parts from station stock, fly to High, and settle the cargo. The High Depot project consumes the kit and runs a fifteen-simulation-minute load test when the depot has adequate reserves. Commissioning raises that depot’s actual cargo transfer rate by 25%. The public yard order can be carried by another hauler. |
| Return to High | Log Mara’s yard release. Cast off and later hard latch back at High. Mara recognizes the earlier call in Comms. Check the cargo rate in Station Services and close the journal. |

The private log records replies and missed windows. **Resume journey** continues from the public evidence and preserves prior choices, custody and deadlines. Cancelled or expired kit freight can be reissued from actual stock and the station’s budget. The ice contract follows its own custody and payout terms throughout. On seed 2026, the rescue and first return to Low fit comfortably inside the grant window. Allow several simulation hours for the depot transfers and later return.

## Author in Creator

In **Creator → Story & Campaigns → Civilian Encounters**, rehearse `ceres_last_shift` in the Belt or Ceres region. For a complete fixture path use `assist,carry,revisit,log`. Try `relay`, `freight`, `decline` or `@expire` at the first beat. The graph and original dialogue are in [civilian_encounters.json](../../flight_lab/universe/civilian_encounters.json). The same validator requires public berth anchors, actionable tasks, explicit declines and valid custody-to-commissioning-to-return transitions. Rehearsal uses declared evidence in an isolated preview. The stock runtime binds this template to Finch’s incident and the High Depot project. Future journeys should add their public evidence bindings to the existing watch and Story Arcs journal.

## Evidence

Seed 2026, full Sol catalogue and isolated SQLite saves. The freight and rescue commands passed through the v2 gateway. The harness advances shared simulation time between ordinary inputs. Actual integrator motion, hard latches, commodity movements and settled receipts are asserted.

- Hesper booked and loaded 450 kg of ice. On the assist branch, it closed from 17,928 m to 79 m from Finch, recovered its recorder, re-latched at Low, and decoded after SQLite recovery. The two loads landed at High. The kit’s 120 kg left Low stock, entered High custody and was consumed exactly once. The cargo rate rose only after commissioning. Two later depot transfers burned propellant and the next High latch opened Mara’s return hail.
- The freight branch paid its normal settlement. Decline and offline hail expiry kept the public distress case and original deadline. Resuming restored an actionable recorder step. Relay reached a seeded eligible civilian ship and extended the grant once across replay and recovery.
- Reopening and repeating the existing settlement and reply paths preserved one rescue grant, one ice payout and one kit payout. The commodity and wallet ledgers reconciled. Creator rehearsed assist and relay and rejected an edge skipping recorder custody.
- Desktop Chrome opened the dispatch and all four hails, flew the public rendezvous and all four depot transfers, decoded the recorder, and loaded and delivered both jobs using the production browser controls. The server verified the measured range, propellant use, hard latches, custody, commissioned rate and final return. The host stepped the shared clock between inputs.
- Headless desktop Godot joined through Main Menu and completed the assist-and-freight journey through Orbital, F2 Comms and the bridge shortcuts. The salvage approach closed from 17,931.8 m to 78.9 m. Each of the four berth transfers burned propellant and latched within the approach corridor. The crew decoded the recovered recorder after SQLite recovery, unloaded both shipments, filed the yard release and closed the journal after recognizing Mara’s later return hail.
- Physical Android and human play remain unverified.

```sh
python3 -m unittest tests.test_sol_last_shift tests.test_cs03_story_campaign_editor -v
journey=tests.test_sol_last_shift.LastShiftTests
SOL_A2_CLIENT=chrome SOL_A2_JOURNEY_EVIDENCE=1 python3 -m unittest "$journey.test_rescue_and_ice_then_commission_and_return" -v
SOL_A2_CLIENT=native SOL_A2_JOURNEY_EVIDENCE=1 python3 -m unittest "$journey.test_rescue_and_ice_then_commission_and_return" -v
```

This delivers the first journey. [The Quiet Lantern](LIVING_SOL_A3_QUIET_LANTERN.md) reuses the recorder evidence and journal for a survey or parts decision. [Bread and Water](LIVING_SOL_A3_BREAD_AND_WATER.md) binds a finite shortage and a passenger rotation to the same journal.
