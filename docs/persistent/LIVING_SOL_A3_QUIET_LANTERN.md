# Living Sol A3 · The Quiet Lantern

Start at **Ceres Low Depot** in a full-Sol world. In the browser, use **Open Sera’s dispatch** on the journey card. In Godot, open **Faction Story Arcs** in the Orbital panel. The ship’s owner answers in Comms. Bring a long-haul drive and the fuel to reach Tycho-Hygiea. The seed-2026 Balanced torch plan took about 24 simulation days from Low Depot. Check the planner before loading. The short-range Ceres courier drive has insufficient delta-v for the measured departure. The journal and the cradle order give up to 60 simulation days for the cross-Belt leg.

| Beat | At the controls |
| --- | --- |
| Recover the recorder | Cast off at Low Depot, use **Fly to Site** in Sector Events, and use **Salvage Wreck** inside the recovery envelope. Return to Low and decode in Comms. The public rescue grant has its own 24-hour clock and pays once through the existing recovery ledger. After the grant closes, use **Open Salvage** to find the remaining wreck. The recorder still opens Sera’s follow-up. |
| Survey | Sera opens **Lantern Beacon Echo** for this ship and account. Fit a tier-1 lab, for example the survey sensor pod, and accept the contract in **Science**. Fly to Tycho-Hygiea. **Fly to Site** takes you to the echo near the shipyard. Collect a sample inside the instrument’s range. Deliver the sample at Tycho for the full bounty, or transmit after sampling for 65%. Both produce a report the Union accepts. The survey uses the existing science contract’s sample state and instrument cost. It leaves cargo inventory for freight and station parts. |
| Haul the cradle | Sera opens **Tycho Lantern Handling Cradle · Replacement Kit** in **Freight**. Accept the job, load 180 kg of machine parts at Low, and deliver them at Tycho-Hygiea. The yard consumes the kit against the full custody receipt and waits for release. Another hauler can carry the public order. The carrier earns the freight payment. An expired or cancelled order can be reissued from available stock, capacity and escrow. |
| Negotiate with the Union | Hard latch at Tycho. The survey call refers to the delivered sample or transmitted telemetry and asks permission to publish a berth-wide calibration table. That release consumes 60 kg of unreserved parts from Tycho stock. The freight call refers to the installed cradle and asks for the public inspection release. You can defer either decision and resume at the berth. |
| Return to Tycho | Allow at least 30 simulation minutes for the service test, subject to the yard’s life-support reserves. The cradle raises actual cargo throughput by 20%. Calibration raises actual propellant throughput by 15%. Check the online project in **Station Services**, cast off and hard latch again. Sera’s return hail is the journal’s completion step. |

**Resume journey** keeps the recorder, receipts, ship assignment, choices and public work. An under-equipped captain can resume at Low to choose freight or refit and try the survey again. When Tycho lacks the stock for calibration, the science payout remains settled and the release can be retried after restocking. Declining or missing a hail preserves the underlying work. The survey contract survives an offline journal timeout. If the ship is destroyed before settlement, the survey is cancelled and escrow goes back to its sponsor.

## Author in Creator

Open **Story & Campaigns → Civilian Encounters** and rehearse `belt_quiet_lantern` in the Belt. Try `recover,survey,release,log` and `recover,parts,release,log`. Use `decline` or `@expire` at any beat to inspect interruption copy. The original dialogue is in [civilian_encounters.json](../../flight_lab/universe/civilian_encounters.json). The existing validator checks public berth anchors, actionable tasks, explicit declines, the evidence path from recorder to release, and the required return before completion. Rehearsal runs the graph in isolation with fixture evidence. The live stock template reads real receipts and work from the Persistent Universe.

## Verification

Seed 2026, disposable full-Sol SQLite saves and the stock torch starter. The harness advances shared simulation time between normal commands. No player world or live host was changed.

- Desktop Chrome exercised the freight branch from the journal through Comms, the public wreck rendezvous, salvage, recorder decode, actual freight custody, a declined and resumed Union agreement and the final hard latch. The wreck approach closed from 17,954 m to 75.5 m. The cross-Belt leg used about 2,100 kg of propellant and hard-latched at slipway Alpha. The handling rate changed from 25 to 30 kg/s after the test. A later hard latch reopened Sera’s channel.
- On the science branch, the v2 gateway denied a sample outside instrument range and hid the survey from the crew principal. After fitting the existing survey pod, the captain flew and sampled at Hygiea. The telemetry payout was 65%, with the rest returned from escrow. The test recovered the save before negotiation, applied the calibration once, consumed exactly 60 kg of yard stock and raised the pump rate from 28 to 32.2 kg/s. A new latch and reply completed the journal.
- **Physical survey sample in desktop Chrome and headless desktop Godot.** Both clients recovered and decoded the recorder, fitted the survey pod at Low Depot, accepted the survey, flew to Hygiea and collected in range. The Chrome run sampled at 1,498.3 m and spent 0.8 MJ. The assigned ship held the sample and the sponsor held 2,850 Cr in escrow through SQLite recovery. Both clients hard-latched at Tycho and used the Science delivery control for the full bounty. Retrying delivery returned a settled-state rejection. At the second latch, Sera closed the journal and the station reported the calibrated pump rate, up from 28 to 32.2 kg/s after using 60 kg of yard stock.
- The focused checks also cover offline dispatch expiry, a failed lab requirement, duplicate decode and freight settlement, consent replay and release testing before completion. Creator rehearsed both branches and rejected completion before a return.
- Physical Android and human UAT remain open.

```sh
python3 -m unittest tests.test_sol_quiet_lantern tests.test_sol_last_shift tests.test_cs03_story_campaign_editor -v
journey=tests.test_sol_quiet_lantern.QuietLanternTests
SOL_A2_CLIENT=chrome SOL_A2_JOURNEY_EVIDENCE=1 python3 -m unittest "$journey.test_freight_cradle_and_second_latch" -v
for client in chrome native; do
  SOL_A2_CLIENT="$client" SOL_A2_JOURNEY_EVIDENCE=1 python3 -m unittest "$journey.test_physical_sample_delivery_then_pump_release" -v
done
```

This is A3’s second authored journey and the tenth current civilian encounter template. [Bread and Water](LIVING_SOL_A3_BREAD_AND_WATER.md) follows it and brings the current catalogue to twelve templates.
