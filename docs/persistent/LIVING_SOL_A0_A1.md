# Living Sol A0 and A1 · Ceres first hour

A0 comparison point is GitHub main `42d1a430bca08e622050a0ba66f7f30e7da39261` ([roadmap PR #146](https://github.com/flaxos/spaceship-sim-v3/pull/146)). A1 builds on the existing Ceres work boards and Mission Card. [Programme roadmap](LIVING_SOL_ADVENTURES_ROADMAP.md).

## A0 · What happened from fresh saves

The two scripted captains submitted the same REST v2 accept, load/board, compute, approve, settle and service requests used by the clients. Both trips used the Balanced orbital plan and the regular simulation integrator. They ran in isolated Ceres SQLite saves with seed 2026. Checkpoints below are simulation minutes. The few seconds of wall time taken by the accelerated harness are a test measurement. The normal local quickstart runs at a shared 4× by default.

| Baseline | Hesper freight | Meridian passenger rotation |
| --- | --- | --- |
| First work | 450 kg raw water ice loaded; 2,200 Cr gross escrow | Three workers boarded; 850 Cr fare |
| 15 / 30 / 60 sim min | Underway at all three; ~604.05 kg main fuel, no settlement | Underway at all three; ~604.15 kg main fuel, no settlement |
| High Depot hard latch | 179 sim min; 35.60 kg main fuel consumed | 168 sim min; 33.26 kg main fuel consumed |
| First payday after reopening SQLite | +2,200 Cr; explicit deliver | +850 Cr; explicit disembark |
| Initial fill-tank action | 1,169.63 Cr debit; 1,030.37 Cr cash change after first payday | 1,165.19 Cr debit; −315.19 Cr cash change after first payday |
| Return and settlement at Low Depot | 721 sim min from start; total cash change +2,430.37 Cr | 728 sim min from start; total cash change +534.81 Cr |

At 4× the baseline outbound hard latches correspond to roughly 45 and 42 minutes of uninterrupted clock time before client interaction, settlement or pauses. Neither route completed by 60 simulation minutes. Both outbound loops can fit inside one real hour at local quickstart rate with prompt decisions. A human test is needed to establish whether they do. A two-leg return crosses later sessions at that rate.

- F-01 persisted opener beats and graduation already worked. The first call to action encouraged plotting before reserving and collecting cargo. Paid passenger work left the opener stuck at Paid Delivery. Main task guidance and the broader flight checklist competed on the same screen.
- F-02 emitted real ARRIVAL and PAYDAY feedback. The freight payoff showed gross credits. Filling the tank after arrival also bought roughly 580 kg of reserve that was already absent at fresh start, which obscured the profitability of both voyages. The base contract detail contains a general corridor fuel estimate; the launched plan is a better source for this leg.
- F-03 exposed actual faction heat, docking consequences and amnesty. F-04 exposed six persistent story arcs. Neither was necessary for this civilian start.
- PU-36 and PU-37 already own ambient cadence and crises. A1 projects the work already available at port; later contextual opportunities belong with those lifecycle owners.
- Independent representative regression paths launched the Newtonian three-gate Slingshot Sprint, close approach to a tender, physical survey sample collection, and ShipOS rendezvous into formation with a moving convoy. Those fixtures use role-appropriate seeded content. They establish ordinary flight/rendezvous behavior, separate from the fresh career timings above.

## A1 · What the captain can do now

1. Pick a real paying load or three-worker rotation on the Mission Card before departure. Hesper puts freight first. Meridian puts the compatible passenger rotation first. Hold space, finite source stock and certified berths govern which offers appear.
2. Accept, load or board, and compare transfer windows and reserves. The card reads the proposed Balanced option or the approved plan for the current job. It shows the time remaining and estimates the margin after replacing the forecast main propellant and allowing for a proportional share of wages. Maintenance and other expenditures are outside that estimate. Departure still requires the normal plan approval or manual Helm.
3. On arrival, settle at the berth. The closed job remains readable through the underlying freight receipt or passenger manifest. The card shows actual payout, measured main burn where a completed plan is available, and a local replacement quote. The optional top-up purchases the amount burned, subject to stock and tank room. Full service is still available in the station controls.
4. At High Depot, take rations back, carry the return rotation, or review reserves first. At Low Depot, review refits and crew or take more local work. If freight closes with cargo aboard, return it to the pickup berth without payout and choose another job. Returning custody restores conserved depot stock and clears the ship hold.

The same guide data drives Chrome, native desktop and the Android-layout Trade deck. Android layout also directs the cockpit watch to Trade for boarding and settlement. Existing job, passenger and service authorization govern all mutations.

| A1 seed 2026, same Balanced routes | Hesper freight | Meridian passenger rotation |
| --- | --- | --- |
| Outbound forecast after route approval | About 2,119 Cr after fuel and wage allowance | About 772 Cr after fuel and wage allowance |
| Outbound cash after replacing the measured burn | 2,132.36 Cr after a 67.64 Cr fuel purchase | 786.81 Cr after a 63.19 Cr fuel purchase |
| Cash after return settlement, before return refuel and any future payroll | 3,532.36 Cr | 1,636.81 Cr |
| Arrival and rejoin | Hard latch at High Depot; freight unload after reopening | Hard latch at High Depot; disembark after reopening |

No account received a test grant or injected payout. Both restored saves passed ledger reconciliation. A cancellation was checked independently through real loading, SQLite reopen, handback, an idempotent retry and a new passenger offer. A second probe let the freight deadline expire on the simulation clock at the pickup berth. Handback returned all 450 kg and the ledger reconciled. This run uses assisted flight; manual/crew route timing, human usability and physical Android remain unverified.

## Reproduce and continue

- `python3 -m tools.sol_first_hour_trace --screenshots /tmp/sol-shots` records both routes with an exact revision, optional Chrome screenshots, real desktop/touch starter acceptance, flight checkpoints, settlement, and a clean reopen. Omit screenshots for the lean loopback trace. Add `--seed` for another fresh save. On baseline code, the helper uses the original full-tank action.
- `python3 -m unittest tests.test_sol_first_hour -v` checks freight handback and conservation. The existing F-02 live mobile rejoin and PU-07 quickstart/Godot join tests exercise the normal client entry.
- For A2, start from shared simulated time and the existing AmbientEventDirector/crisis/story stores. Preserve trade and passenger priority during pickups, terminal approach and recovery. Reuse the route harness and add one opt-in quiet transit and one contextually eligible encounter, with reason, expiry and visible follow-up after rejoin. Keep the first pass focused on scheduling, authorization and persisted outcomes. The A0/A1 evidence leaves human pacing, manual/crew endurance, physical Android, and exact long-haul costs open.
