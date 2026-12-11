# Sprint 31 · Narrative Comms Director, Branching Hails & Campaign Ledger (`ADR-035`)

Status: **IMPLEMENTED LOCALLY (`0451ed0` / `6efea71`, `ADR-035`; pending Physical Dual-VKB HOTAS, live Antigravity SDK/Ollama UAT, uninterrupted graphical `--approach`, interactive Human playtest UAT, and independent Astra review).**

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
| Branching hail determinism & campaign persistence | **PASS (`0451ed0` / `6efea71`)** — `tests/test_s31_narrative_and_campaign.py` (`3` tests) verifies proximity/ping/IFF triggers, timed auto-timeout resolution, `MERCHANT` bluff success vs hostile escalation, black-box recovery, multi-mission `CampaignLedger` save/load, and Wire `v=3` `hail_reply` + `replay()` parity. |
| Comms Drawer UI & smoke parity | **PASS (`0451ed0` / `6efea71`)** — `cockpit/comms_panel.gd` (`F2` / `[COM]`) renders timed hails, `[1]..[3]` choices, `BLACK BOX` tab, and faction standings with strict `FOCUS_NONE`; `test_cockpit.gd`, `135` Python tests (`75.705 s`), RTX 3060 `s31_comms_hail_drawer.png`, and all 7 clean smoke suites pass. |
