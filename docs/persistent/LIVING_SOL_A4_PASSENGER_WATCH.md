# Living Sol A4 · Passenger watch brief

Board a worker rotation and start its watch brief. In the browser, open **Watch officer brief** in the mission card. In Godot, open **Trade** and find the brief under the passenger summary. It stays available across sign-ins and seat changes until the captain dismisses it. Authorized crew can read the same brief. The captain makes the decisions.

The brief starts at opt-in and records castoff, the meal request, the captain’s response, hard latch and passenger settlement. It shows crew on watch, peak fatigue and the change in water and rations since it opened. An unanswered request closes at the destination hard latch. Disembarkation settles the existing fare.

A rotation can ask for a meal after 30 minutes underway. Serving spends **0.75 kg of water and 0.35 kg of rations per diner**. Passengers and fatigued off-watch crew are eligible, and crew who take the break recover up to **12 fatigue percentage points** each. Serving requires a full day of routine provisions left in reserve. **Keep stores** closes the request without a draw. Dismissing the brief ends the optional interaction for that rotation. The captain can leave it unanswered through arrival. These are initial tuning values. Meal service leaves flight, wages and the fare on their normal paths.

## Verification

Seed 2026, standard starting ship at Titan with an Epstein drive, disposable full-Sol saves and the scheduled Enceladus Waterworks Crew Rotation. The gateway handles normal booking, boarding, planner approval and disembarkation. The test host advances the shared clock. It checkpoints nine simulation hours into the trip, then is killed with SIGKILL. After outage recovery in Freeze mode, the captain returns in another client with the same unanswered request at the same sim time.

| Check | Observed result |
| --- | --- |
| Voyage and settlement | Three passengers added 285 kg. The ship burned 278.36 kg of propellant and latched at Plume Dock after 57,600 simulation seconds. Disembarkation yielded one 1,850 Cr fare and balanced books. |
| Restart and reference | The interrupted and continuous runs agreed on brief chronology, crew fatigue and health, water, rations, remaining propellant, berth, passenger mass and fare. The meal used 3.00 kg of water and 1.40 kg of rations. Maren Sato was off watch and recovered fatigue. A repeated action could not draw stores again. |
| Native Godot desktop | Joined through the production Main Menu at the start of the interrupted run. Started the brief using its Trade control. Headless layout checked wrapping and a 44 px minimum button height. |
| Chrome desktop and phone viewport | Opened the recovered brief on desktop and at 390 × 844. Emulated touch served the meal and confirmed the receipt and button fit. |
| Permission and unattended choices | Another crew account read the same pending brief and was refused a captain action. Keeping stores and ignoring the request through docking produced the same stores, crew and fare. |
| Physical Android and human play | Open. |

```sh
python3 -m unittest tests.test_sol_passenger_watch -v
SOL_A4_CLIENTS=1 python3 -m unittest tests.test_sol_passenger_watch -v
```

## A4 continuation

Use the existing Belt Foundry Technician Rotation from Ceres Low to Hygiea for a second distinct route. Verify a different outcome through two clients and a forced restart, preferably keeping stores or leaving the decision unanswered. Compare its crew, stores, timeline and fare with an uninterrupted run. Extend the existing watch officer feed to paid freight, destination conditions and service preparation, then verify grouped notices and physical Android check-in. Human play should evaluate whether the break reads clearly and whether its cost feels worth it during a long trip.
