# Living Sol A2 · Ceres rations receiving watch

First A2 slice on main `5cd4b97`, feature revision `2cf95b5`. [Programme roadmap](LIVING_SOL_ADVENTURES_ROADMAP.md) · [A0 and A1](LIVING_SOL_A0_A1.md).

## Play the pilot

From the usual checkout, start the local universe and join as the Hesper captain. Take the water-ice job to High Depot and settle it. Accept and fully load the rations return freight. Approve the Balanced route to Low Depot. During the return coast, Low Depot Receiving may ask for an optional cargo confirmation in the existing Comms Deck. Accept, decline or let its window close. The freight job proceeds in all three cases.

After confirming, hard latch at Low Depot and deliver the full load. While docked, Receiving can send a second hail. Signing its log records +2 Ceres Combine standing. The depot receives the same physical rations and pays the same freight escrow regardless of the radio choices. The accepted report, offer reason, follow-up deadline and terminal outcome survive save reopen. The second offer waits for full settlement, available Comms, and recent authenticated bridge activity from the ship owner. The return crosses sessions at local quickstart rates.

The Ambient Event Director evaluates this pilot at bounded intervals on shared simulation time. There is one pilot record per eligible account and two seeded dispatch voices. The first offer requires the stock-backed return load, its assigned owner and ship, and a coast with time before insertion. Existing hails take priority. Offers safely expire on shared time, and a closed browser can leave at most a brief activity lease. The lease clears on restart. A crew member can still use normal ship Comms and cannot read or answer this personal offer. Historic saves have an empty pilot journal until the first qualifying offer. This slice also fixes the Ceres guide's handling of mining custody rows, which carry no freight contract ID.

## Evidence

| Check | Observed result |
| --- | --- |
| Fresh seed 2026, real Ceres flight integrator, SQLite and REST v2 | Quiet outbound for this pilot. The return report appeared at T+9h06m during coast. The report survived SQLite reopen. Cargo settlement came first at Low Depot, then the receipt hail. A crew credential could read ship Comms and got an unknown-hail response when trying the private offer ID. Repeats after reopen produced no second decision or standing increase. |
| Chrome desktop, production `/universe` UI pointed at an isolated gateway | Clicked both Comms choices and saw both outcomes in the hail history. The flight trace advances an isolated clock in small increments and uses the ordinary plan, load, and settlement requests. |
| Conservation and alternatives | Accept, decline, expiry and offline traces delivered 250 kg and paid exactly 1,400 Cr once. Every run reconciled. Only signing added +2 to the post-freight standing. Seeded shift selection covered both dispatchers. |
| Existing client entry and related regression | Local quickstart launched an isolated PU and Godot joined from the real Main Menu. The 9 targeted freight, PU-31 Comms and PU-36 director tests passed, including their Chrome desktop and mobile-viewport checks. Headless Godot Comms, lore lint and the strict 50-scenario audit passed. |

Reproduce the interactive trace with `python3 -m tools.sol_first_hour_trace --career freight --watch accept --screenshots /tmp/sol-a2-proof`. Use `decline`, `expire` or `offline` in place of `accept` for the alternative paths. The browser is optional for the automated fixture. The A1 quiet-voyage comparison remains reproducible with the same trace.

## Remaining A2 gate

Five more distinct catalogue templates, regional weighting and cooldowns across repeated opportunities, generalized versioned authoring and graph validation, Creator rehearsal, and wider crisis and story-arc integration remain. The current Comms log is the pilot's browser and journal. Expand the seed tests to full replay and different eligible outcome sets, and cover command-seat handoff, interrupted recovery, and wider cargo, arrival and mixed workload combinations. Run the full pilot through native Godot and the packaged mobile client. Physical Android, human play and long-run scheduler measurements are unverified.
