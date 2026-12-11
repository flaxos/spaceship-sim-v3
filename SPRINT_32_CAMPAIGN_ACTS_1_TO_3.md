# Sprint 32 · Story Campaign Acts I–III: *"Iron in the Dust"* (Missions 1–8) (`ADR-036`)

Status: **IMPLEMENTED LOCALLY (`acfbe00` / `6efea71`, `ADR-036`; Acts I–III Missions 1–8 shipped across solo, multi-seat, and 2-ship co-op; pending Physical Dual-VKB HOTAS, live Antigravity SDK/Ollama UAT, uninterrupted graphical `--approach`, interactive Human playtest UAT, and independent Astra review).**

## 1. Outcome & Scope
Deliver the first 8 narrative missions of **"Iron in the Dust"** — teaching every hard-sci-fi ship system naturally through escalating Belter drama:

1. **Act I · *Margin of Error*:**
   - **M1 · *Shakedown on Three Thrusters*** (*Courier*): Cold launch around Ceres + unplanned salvage tow of a drifting prospect barge.
   - **M2 · *Blackout at Tycho Dock*** (*Courier*): EMP-induced HUD blackout + degraded reactor bank approach solved cleanly via ShipOS & Engineering triage.
   - **M3 · *The Ice Hauler's Debt*** (*Heavy Tug*): Delicate mass-coupled cryo-tanker tow past orbital debris & Ceres gravity well before thermal runaway.
2. **Act II · *False Flags*:**
   - **M4 · *Silent Freight*** (*Courier / Kestrel*): Spoof civilian IFF + retracted-radiator stealth run through asteroid shadows using `BEARING_ONLY` passive IR.
   - **M5 · *Ash on Pallas*** (*Tachi Corvette*): Syndicate inspection trap — dump deck atmo, inject G-Juice, punch a `3G` flip-and-burn escape while disabling pursuer `drive_a`.
   - **M6 · *Long Shot at Dawn*** (*Corvette*): Hunt an occluded sniper ship in Vesta shadow, trading `1.0 MJ` active LIDAR `PING` spikes against counter-battery slugs.
3. **Act III · *Fracture*:**
   - **M7 · *Two Hulls, One Wire*** (*Corvette + Tug Co-op*): Escort screens under PDC fire while Tug pumps propellant and hauls a crippled courier clear.
   - **M8 · *Ring Siege*** (*Squadron*): Multi-phase orbital station defense juggling incoming torpedo waves, C2 coordination, and subsystem triage.

## 2. Acceptance Matrix
| Gate | Required Proof |
|---|---|
| Strict schema validation & deterministic branching walkthrough | **PASS (`acfbe00` / `6efea71`)** — `tests/test_s32_campaign_acts_1_to_3.py` (`5` tests) validates `campaign_m01..campaign_m08` manifests, M2 EMP blackout/degraded Bank B start & ShipOS breaker restore, M4 `MERCHANT` IFF bluff pass vs failure, M5 defy/comply branches + `replay()` parity, M7 co-op umbilical transfer victory, and `CampaignLedger` carryover. |
| Visual spot-check on flagship mission | **PASS (`6efea71`)** — RTX 3060 `Vulkan Forward+` captures (`s31_comms_hail_drawer.png` on `campaign_m05` + `s32_m08_ring_siege.png` on `campaign_m08`) inspected cleanly with zero HUD overlap or script errors. |
