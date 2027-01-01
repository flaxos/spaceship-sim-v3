# Living Sol A6 · Civilian careers

## Delivered

- Freight cards show local jobs and cross-body asynchronous voyages, the issuer's deadline rationale, and wall time at the current shared rate. The freight board offers session-local **Conservative**, **Demanding**, and **Off** coaching. Conservative adds a planning reserve of 25% of estimated loaded travel plus berth queues, with a 30 sim minute minimum. Demanding shows the same estimate and applies zero coaching reserve. All three display the same published deadline. The estimates exclude travel to the pickup and advise checking the plotted route. Passenger offers identify the route type and the browser board explains the fare deduction for arriving late.
- Public science boards wait 30 sim minutes after a settlement before reposting the same survey. Other survey codes and private story offers remain available under their existing rules. This gives the starter plume survey a useful place in the career without an immediate transmit loop.
- Paid race finishes put that circuit's purse on a 24 sim hour cooldown for the captain or ship. Race admission checks that the sponsor can fund its share before taking the entry fee. Insufficient sponsor funds and an out-of-system ship both refuse entry before charging. Unused escrow returns to the recorded sponsor and a lost ship releases the race escrow. The race board surfaces entry fees and prizes after the fee, before operating costs. Older race records can still use the existing funding wallet selection when settling a saved run.

## Recorded economy

Five fresh seeds (2026–2030) per career used the Lab Courier with the Epstein test fit and the standard authenticated gateway actions in a fresh Sol save for each run. The scenarios hold equipment and route geometry constant, which explains the identical financial results across seeds. Each completion produced one ledger payout. The company ran the local rotation using 500 Cr of opening working capital, an internal transfer excluded from the operating margin.

| Career and route | Gross received | Cash expenses | Cash net | Fuel still to buy | Net after fuel reserve | Total / unattended sim minutes | Entry friction and meaningful choice | Viable next goal |
| --- | ---: | ---: | ---: | ---: | ---: | --- | --- | --- |
| Ceres ice freight, Low → High | 2,200.00 Cr | 11.94 Cr refuel | 2,188.06 Cr | 0.00 Cr | 2,188.06 Cr | 23 / 20 | 450 kg of free hold, load and hard latch. Approve the plotted route and check whether a return load covers the next leg. | Return with rations or compare a precision spares order and its berth constraints. |
| Ceres plume science, transmit | 780.00 Cr | 0.00 Cr | 780.00 Cr | 0.43 Cr | 779.57 Cr | 0.36 / 0 | Tier 0 entry, rendezvous and collect in range. Transmit at 65% of bounty or return the physical sample for 1,200 Cr and more standing. | Deliver a physical sample and earn archive calibration, or fit a survey pod for higher-tier work. |
| Company passenger rotation, Low → High | 850.00 Cr | 11.74 Cr refuel | 838.26 Cr | 0.00 Cr | 838.26 Cr | 21 / 20 | Compatible cabin and enough berths, accept then board. Trade arrival margin against passenger comfort and choose whether to reinvest in the company. | Take the return rotation or try the cross-body Saturn watch with an offline-approved plan. |
| Ceres Open orbital race, bronze | 180.00 Cr | 100.00 Cr entry fee | 80.00 Cr | 77.47 Cr | 2.53 Cr | 48.31 / 0 | Open hull class, at Ceres, and enough cash for entry. Pilot or navigate three gates in order. Route and thrust change both fuel burn and time. | Improve the line before paying another entry or try light class on a racing hull. |

One additional seed-2026 run used the default Ceres Courier NTR starter drive. It cleared 2,133.64 Cr after a 66.36 Cr refuel over 163 sim minutes.

Cash expenses are actual debits. Science and racing end in flight. Their reserve prices the measured propellant burn at Ceres Low; return burns, scheduled wages outside the observed interval, repairs, refits and depreciation still affect lifetime margin. Observed script wall times were 1.16–2.13 s for freight, 0.29–0.35 s for science, 1.14–1.23 s for company transport, and 7.75–8.46 s for racing. They measure the script and host. Human hands-on time remains an open gate. The freight and company scripts leave the entire plotted transfer unattended, with boarding or custody and settlement requiring player actions. Science and racing used player-issued rendezvous commands with simulator advancement and ordinary sample and gate rules.

## Verification and remaining A6 gates

| Gate | Evidence |
| --- | --- |
| Five-seed replay and cash accounting | The matrix completed 20 journeys through a disposable localhost gateway and one follow-up on the default starter drive. The optional client pass opens Chrome's Persistent Universe Freight board and the native Godot Main Menu → Freight board and switches all three coaching settings. The clock and deadline stay fixed during that interaction. |
| Economy soak and schema | Seed 2026 with six initial NPC ships ran three simulated days with a clean SQLite close and reopen after day two. Schema remained 4, the clock resumed at the same epoch, inventory and money reconciled, and all four sampled hubs retained open work. There were 40 money ledger entries and one custody receipt at day three. Refueling remained available at the sampled hubs. |
| Shortages and async consequences | The adjacent A5 Ceres shortage regression drains fuel, delists refuel, flies a real relief shipment, restores availability and lowers the ask. The adjacent A4 Saturn run covers offline-approved voyage, forced restart, return brief and captain-confirmed berth service with zero offline spend. These are exercised scenarios, with wider regional and longer-horizon stability still open. |
| Fewer repeat payouts | Public science refuses an immediate repost and the same transmit command replays without a second payment. After a paid race, immediate re-entry is refused. An unfunded sponsor can't charge an entry fee. The bronze run pays once and returns the remainder of the purse. |
| Career progression and demanding work | Partial. The five-seed comparison covers entry work. Measured follow-up is still needed for larger cargo and cabins, a Kepler lab in deep Sol, and real silver/gold on a Zephyr. The assistant-driven Open gauntlet needs about 48 sim minutes against the current gold/silver limits of 5 and 8⅔ minutes. Measure a manual or optimized line before changing medal times. Bronze profit can disappear after return burn or upkeep. |
| Human time, preference breadth and long-horizon abuse | Open. Time active inputs with Flax on one local route and one check-in voyage. Then compare an upgraded hull and a starter on the same loaded route including fuel, wages and upkeep, and rerun the matrix under active NPC competition. Extend the soak through a survey held by an absent or destroyed ship, repeated recovery work, and a race beyond its purse cooldown. The current presets tune freight coaching for the session. Career-wide offer or difficulty presets and physical Android play remain open. |

Run from the normal checkout with Python 3.12, Chrome and Godot 4.4.1. The gateway listens only on loopback and the tests use temporary saves and client profiles.

```sh
SOL_A6_FULL=1 SOL_A6_CLIENTS=1 python3 -m unittest tests.test_sol_a6_civilian_careers -v
SOL_A4_CLIENTS=1 SOL_A5_CLIENTS=1 python3 -m unittest tests.test_sol_a4_voyage_life_complete tests.test_sol_a5_distinctive_sol -v
```
