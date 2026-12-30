# Living Sol A3 · Bread and Water

Start at **Titan Industrial Ring** in full Sol with the economy running while Enceladus is below its 60 kg filter reserve, or visit Titan to read back an earlier relief case. Open **Imani’s dispatch** from the browser journey card or **Faction Story Arcs** in the desktop Orbital panel. The ship owner answers in Comms. The shortage appears on the Sector Crises board for 14 simulation days. Freight and market sales pay through their existing settlement paths.

| Beat | At the controls |
| --- | --- |
| Choose a carrier | **Carry the filters personally** opens the personal route in Freight. Accept and load the Emergency Filter Shipment from Titan's available stock, hard latch at Enceladus and deliver it. **Assign a fleet charter** leads to the existing Fleet Charter controls. Switch to an eligible idle company ship berthed at Titan, select **Spot Trade**, Enceladus Ice Harvester, filtration spares, the outstanding kg and one run. Use a drive that can fly between Saturn's moons. The charter buys and sells the actual commodity. |
| Keep space for the rotation | Passenger Services at Titan lists **Enceladus Waterworks Crew Rotation** for three workers. It needs three suitable berths. Boarding adds 285 kg and draws provisions. The route planner and flight assistance use the combined passenger, crew, cargo and fuel constraints. A separate charter keeps filter mass and flight obligations on the freight ship. At Enceladus, disembark the rotation for its normal fare. |
| Check the intake | Other captains and civilian freighters contribute through physical deliveries. The refinery consumes 2 kg of spares and 30 kg of ice per 28 kg potable batch, with an eight-hour nominal cycle. Check the live market and **Production** in Station Services. Imani calls once the relief intake and a batch are recorded, or when the relief deadline has passed. |
| File and return | File the actual result at Enceladus. After a water batch the public board opens a 28 kg potable-water return run to Titan, subject to source stock, destination space and the issuer’s budget. Cast off and hard latch again at Enceladus for the final Comms readback. |

Declining the dispatch keeps the public relief offer in circulation. Resume to select either route. A rejected or cancelled charter leaves the ordinary freight and market paths available. Part deliveries count by actual kg, and unused freight is withdrawn when the requested intake is reached. An accepted delivery keeps its existing terms. An expired relief case can still be filed and revisited. The readback names the intake and workshop outcome, including an expiry with zero deliveries. An unfunded water order can be retried from the journal once funds or stock are available.

## Author in Creator

Open **Story & Campaigns → Civilian Encounters** and select the Saturn region. For `saturn_bread_and_water`, rehearse `carry,file,log` and `charter,file,log`. Try `decline` or `@expire` to inspect interruptions. The validator requires a refinery beat and a return before completion. The companion `waterworks_crew_readback` uses the ordinary passenger-arrival evidence at Enceladus. Together they bring the current shipped catalogue to twelve templates. Both are in [civilian_encounters.json](../../flight_lab/universe/civilian_encounters.json).

## Verification

Seed 2026, disposable full-Sol SQLite saves starting at Titan. The harness advances shared simulation time between ordinary inputs. No live save or host was used.

- **Desktop Chrome** opened the journey, booked and delivered 60 kg of filters, boarded and discharged the three workers, declined and resumed the intake, filed the report and closed the journal after a second hard latch. The outbound leg took 64,800 simulation seconds and burned 280.43 kg. The return latch after casting off took 90 seconds and burned 0.02 kg. Both latches used Plume Dock. The spares ask fell from 22.00 to 21.50 Cr/kg at the return.
- **Headless desktop Godot** joined through Main Menu and completed the personal freight and passenger route through the Orbital planner, Freight, Passenger Services and F2 Comms. After the 60 kg delivery and crew disembarkation, Imani resumed the deferred intake report in a recovered save. The captain filed it, cast off and closed the journal at the second Plume Dock latch. The outbound and revisit burns matched the Chrome measurements.
- **Gateway and SQLite** check physical freight, passenger mass, restart of finite production, public water order, an offline expired hail and a completed expiry report. The personal shipment moves 60 kg and settles 2,400 Cr once. A repeated delivery is rejected after recovery. A separate v2 run assigned a company ship a 20 kg spot charter, recovered its in-flight save, then counted an actual Saturn regional NPC freight delivery toward the same shortage. The captain flew to Enceladus, filed the shared result and closed the journal on the second latch.
- **Creator.** The live Chrome editor copied the stock JSON, accepted an authored Saturn draft, and rehearsed it through charter, refinery and return. The same draft with an edge bypassing intake was rejected. The focused tests cover both stock branches.
- Physical Android and human play remain open. The alternate company charter was verified through the gateway.

```sh
journey=tests.test_sol_bread_and_water.BreadAndWaterTests
python3 -m unittest tests.test_sol_bread_and_water tests.test_sol_last_shift tests.test_sol_quiet_lantern tests.test_cs03_story_campaign_editor -v
SOL_A2_CLIENT=chrome SOL_A2_JOURNEY_EVIDENCE=1 python3 -m unittest "$journey.test_personal_freight_passengers_and_second_latch" -v
SOL_A2_CLIENT=native SOL_A2_JOURNEY_EVIDENCE=1 python3 -m unittest "$journey.test_personal_freight_passengers_and_second_latch" -v
```
