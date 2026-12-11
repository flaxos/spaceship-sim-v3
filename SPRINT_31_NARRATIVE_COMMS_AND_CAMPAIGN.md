# Sprint 31 · Narrative Comms Director, Branching Hails & Campaign Ledger (`ADR-035`)

Status: **APPROVED V1.0 PLAN — NOT YET IMPLEMENTED (`ADR-035`; creates the authoritative Python narrative event/comms director, branching in-world radio hails without flight cutscenes, black-box logs, and persistent multi-mission campaign saves).**

## 1. Outcome & Scope
Embed drama, mystery, and consequence directly into the live ship controls so story unfolds inside telemetry rather than blocking menus:

- **Authoritative Narrative & Hail Engine (`flight_lab/narrative.py`, `flight_lab/simulation.py`, `flight_lab/shipos.py`):**
  1. Event-triggered radio intercepts and timed hails driven by actual simulation telemetry (`range_m`, `sensor_ping`, `target_subsystem_disabled`, `hard_latched`, `breach_detected`, `iff_mode`).
  2. Branching tactical dialogue replies (`hail_reply 1..3` / Comms Drawer): *Comply with Inspection*, *Bluff Merchant Transponder*, *Blow Cold Radiators & Run Dark*, or *Threaten / Open Fire*, feeding real AI state transitions and faction standing!
  3. Recoverable black-box logs unlocked via docking tether/boarding or salvage hauls.
- **Persistent Campaign State (`flight_lab/campaign.py`) & In-Bridge Comms Drawer (`cockpit/comms_panel.gd`):**
  - Persists squadron hulls, battle damage/repairs, propellant & ordnance stocks, salvage credits, dead/surviving story contacts, and faction reputation (*Tycho Union*, *Ceres Combine*, *Pallas Syndicate*, *Coalition Navy*) across missions.

## 2. Acceptance Matrix
| Gate | Required Proof |
|---|---|
| Branching hail determinism & campaign persistence | Unit tests verify proximity/ping narrative triggers, branching outcome state shifts, persistent multi-mission hull/ammo carryover, and deterministic `replay()`. |
| Comms Drawer UI & smoke parity | `CommsPanel` renders timed hails & choices without stealing pilot flight keys (`FOCUS_NONE`); `test_cockpit.gd` & all smokes pass cleanly. |
