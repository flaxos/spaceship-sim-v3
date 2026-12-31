# Living Sol A4 · Passenger and freight watch briefs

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

## Second voyage · Ceres Low to Hygiea

Belt Foundry Technician Rotation, seed 2026, Epstein starter ship and Balanced transfer. Four disposable full-Sol saves pair uninterrupted and restarted runs for **Keep stores** and for leaving the request unanswered. The normal gateway handles booking, boarding, plan approval and disembarkation. The isolated test advances the simulation in hour increments with ambient events and crises disabled.

| Check | Observed result |
| --- | --- |
| Voyage and settlement | Three technicians added 285 kg. The first docked sample was at 2,142,000 simulation seconds, at Slipway Alpha, with 2,101.57 kg of propellant burned. The 72-hour fare window elapsed in transit. Disembarkation settled 2,040 Cr once after the 15% late-arrival rebate. A repeat was rejected and the ledger reconciled. |
| Disconnect, restart and authority | The ship advanced offline. At nine simulation hours the crew client saw the same pending brief and was refused the captain's action. After an unclean checkpoint, SIGKILL and Freeze recovery, the captain returned at the same epoch with the same pending brief. |
| Godot desktop to Chrome phone viewport | The captain opened the brief from Trade after joining via Godot's Main Menu. After recovery, Chrome joined the live stream. At 390 × 844, emulated touch tapped **Keep stores**. The control fit the viewport and met the 44 px check. After leaving the page and rejoining the stream, the receipt was still present and the meal actions were closed. |
| Reference and expiry | Restarted runs matched their uninterrupted references at the pending checkpoint and at settlement. The brief recorded opt-in, castoff, the request, the response when given, hard latch and disembarkation in order. Keeping stores caused no extra draw or crew change. An unanswered meal closed at hard latch and a late attempt was rejected. The two choices had identical final stores, crew, berth and settlement. |

## Paid freight · Titan to Enceladus

A loaded, paying cargo or resupply contract can open the same watch brief before arrival. The captain starts it from the browser mission card or Godot Trade. After 30 minutes underway, the watch officer proposes a meal break. Only fatigued off-watch crew are eligible on freight. Serving uses the same per-diner provisions and full-day reserve as passenger service. Keeping stores or leaving the offer unanswered takes no extra provisions. The request closes at the destination hard latch. The brief points the captain to contract delivery and records the amount paid by the normal freight settlement.

| Check | Observed result |
| --- | --- |
| Route and payout | Seed 2026, Titan–Enceladus Filtration & Pump Spares Return Load, Balanced planner transfer and disposable full-Sol saves. Gateway acceptance, load and delivery settled 2,400 Cr once. The ledger reconciled, and a repeat delivery was rejected. |
| Offline and restart | The pending brief, simulation time, crew and stores matched at the nine-hour checkpoint in both saves. A crew client could read the brief and was refused the captain's action. The restarted save recovered from SIGKILL in Freeze mode. In the uninterrupted save, landing closed the unanswered request. |
| Desktop and emulated touch | The captain started the freight brief in headless Godot through the production Main Menu and Trade control. After recovery, Chrome joined the live stream and at 390 × 844 tapped **Serve the meal** using emulated touch. The action cost 0.75 kg water and 0.35 kg rations and reduced crew fatigue without advancing the clock. A second serving was refused. |

## Destination preparation, coast updates, grouped notices & return brief

A4 now completes the full voyage-life and return experience on top of the opt-in passenger and paid freight watch briefs:

- **Destination-condition advice & opt-in service preparation:** Reads real destination port status (`station_industry_status`, depot propellant/provisions/spares inventory, unit quotes, berth size class vs Orbital Tender requirement) alongside the ship's propellant, provisions endurance, wear, and crew fatigue. Captains can prepare arrival bookings (`refuel_main`, `resupply_provisions`, `dockyard_inspection`) **only** where the destination port genuinely has stock and online service; halted services are refused (`409 destination_service_unavailable`) and flagged clearly.
- **Zero offline auto-spending:** Prepared bookings stay `BOOKED` in transit and transition to `READY_AT_BERTH` on hard latch without spending credits or deducting station inventory while the captain is offline. Credits and stock move only on explicit captain confirmation at berth (`watch_fulfill_booking`), backed by deterministic `command_id` idempotency and exact-once accounting through `trade.request_service` and `crew_ops.handle_action`. Unfulfilled bookings close as `EXPIRED` when the voyage settles and appear in the return brief.
- **Coast & rest updates + useful optional work:** Derives deterministic non-repetitive updates from real crew watches, fatigue, engineering practice, active company P&L/routes/dispatch alerts, passenger comfort limits, and port shortages. Captains can ease drive wear (`watch_set_practice` Conservative/Balanced) or rotate fatigued on-watch crew to rest (`watch_rest_crew`) without altering physics or shared time.
- **Grouped notifications, Quiet Mode, contextual feedback & Return Brief:** Groups notices by significance (`ACTION_REQUIRED`, `ADVISORY`, `LOG_CHATTER`). Persisted captain-only **Quiet Mode** (`watch_set_quiet_mode`) suppresses routine chatter from notification counts and suppresses contextual watch chimes (`PuBridgeAudio` in Chrome, `sound_engine.play_pu_cue` in Godot) while preserving actionable choices and return-brief state. Every active or closed brief exposes a structured `return_brief` (`current_position`, `completed_leg`, `pending_choices`, `expired_choices`, `next_action`, `next_action_reason`) synced across Chrome desktop/phone (`390×844`), Native Godot/Android (`Trade` -> `PuPassengerWatch`), and ShipOS backup commands (`watchbrief`, `watchbrief quiet <on|off>`, `watchbrief book|fulfill|cancel|practice|rest|meal|dismiss`).

| Check | Observed result |
| --- | --- |
| Destination shortage refusal & company/ShipOS parity | Seed 2026 Ceres Low–High rotation with real `Ceres Line Co` company alert and drained `ceres_high_depot` propellant tanks: `destination_advice` flagged `refuel_main` halted, refused `watch_book_service(refuel_main)` with `409 destination_service_unavailable`, surfaced `dest_port_shortage` + `company_alert`, enforced `403 watch_requires_captain` for crew across API & ShipOS, and mirrored `watchbrief` read/write state identically. |
| Restart recovery, zero offline spend & berth confirmation | Seed 2026 Titan–Enceladus rotation: booked `refuel_main` (`120 kg`) and `dockyard_inspection` underway, enabled `quiet_mode` and `CONSERVATIVE` practice, checkpointed + `SIGKILL` + `FREEZE` recovery, completed offline arrival at `plume_dock`. Wallet remained unchanged on arrival (`ZERO` offline auto-spend); bookings transitioned to `READY_AT_BERTH`; `return_brief` surfaced docked position, completed leg, expired meal choice, and pending berth confirmations. |
| Live Chrome phone (`390×844` touch) & Native Godot Main Menu/Trade | In Chrome emulated touch (`390×844`, `>= 44 px` controls, zero horizontal overflow, zero console errors), captain toggled Quiet Mode off and confirmed `refuel_main` at berth (`+120.0 kg`, `180.00 Cr`). In headless Godot Main Menu -> `Trade`, captain confirmed `dockyard_inspection` (`>= 44 px` controls), duplicate confirmation returned `409 booking_already_closed`, disembarkation settled `1,850.00 Cr` once, entries remained monotonic, and ledger reconciled. |
| Cross-track & mobile layout checks | `SOL_A4_CLIENTS=1` passed all 6 tests across `test_sol_a4_voyage_life_complete` + `test_sol_passenger_watch`; `test_g03_mobile_pu_companion_ui.gd` (`844×390` & `915×412`), `test_pu41_cockpit_parity_ui.gd` (`563/563`), `test_phase2..4`, `tools.lint_lore_copy`, and `tools.audit_scenarios --strict` (`50/50`) all passed. |
| Physical Android handset & human play | **Open (not run).** Physical handset sideload/touch and human voyage feel remain separate open gates. |

```sh
python3 -m unittest tests.test_sol_a4_voyage_life_complete tests.test_sol_passenger_watch -v
SOL_A4_CLIENTS=1 python3 -m unittest tests.test_sol_a4_voyage_life_complete tests.test_sol_passenger_watch -v
```
