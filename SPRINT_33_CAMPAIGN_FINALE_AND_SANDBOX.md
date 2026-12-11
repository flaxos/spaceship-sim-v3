# Sprint 33 · Story Campaign Acts IV–V (Missions 9–14 Finale) & Living Belt Sandbox (`ADR-037`)

Status: **IMPLEMENTED LOCALLY (`48795fa` / `bc0e261` / `6efea71`, `ADR-037`; Acts IV–V finale Missions 9–14 and Living Belt Sandbox `sector_sandbox_v2` shipped; pending Physical Dual-VKB HOTAS, live Antigravity SDK/Ollama UAT, uninterrupted graphical `--approach`, interactive Human playtest UAT, and independent Astra review).**

## 1. Outcome & Scope
Bring the *"Iron in the Dust"* narrative arc to a decisive multi-ending climax and pair it with endless replayable Belt operations:

- **Acts IV–V Finale (*Missions 9–14*):**
  1. **M9 · *Dead Channel*:** Relay sabotage enforcing comms light-delay tactical coordination across asteroid sectors.
  2. **M10 · *Salvage Rights*:** High-stakes black-box extraction off a drifting gunship mid-skirmish before Coalition scrappers arrive.
  3. **M11 · *Cold Knife*:** Asymmetric EM jamming & stealth orbital strike around Ganymede station lanes.
  4. **M12 · *The Longest Burn*:** Endurance crisis across 180 km on 22% reserve fuel with Engineering nursing leaking reactor coolant.
  5. **M13 · *Convoy Under Fire*:** Three-ship squadron escort & mid-flight tender resupply through staggered torpedo ambushes.
  6. **M14 · *Perihelion Fracture*:** Multi-phase orbital fleet battle with unlocked Belt allies & branching endings reflecting Acts I–IV choices and crew survival!
- **Living Belt Sandbox (`flight_lab/sandbox.py`, `sector_sandbox_v2`):**
  - Seed-deterministic endless contract generator (Bounty Rail Duels, Stealth Blockade Runs, Hazardous Gravity Salvage, Distress Rescues, Refuel/Rearm Convoys), dynamic patrol escalation, and persistent Belt depot economy.

## 2. Acceptance Matrix
| Gate | Required Proof |
|---|---|
| Finale completion branches & seeded sandbox reproducibility | **PASS (`48795fa` / `6efea71`)** — `tests/test_s33_campaign_finale_and_sandbox.py` (`5` tests) validates `campaign_m09..campaign_m14` + `sector_sandbox_v2`, M9 `comms_delay` + `replay()`, M12 22%-fuel reserve (`48.4 kg`) + degraded Bank B, M13 3-ship squadron transfer victory, M14 all 4 `CampaignLedger` endings, seed-deterministic 5-archetype sandbox contract generation/replenishment, `< 15 KB` Wire `v=2` frame budget, and continuous checkpoint parity. |
| Full campaign + fleet smoke parity | **PASS (`6efea71`)** — `test_cockpit.gd`, `135` Python tests (`75.705 s`), RTX 3060 `s33_sandbox_v2_board.png`, and all 7 native smoke suites pass (`clean_worktree: true`, `headless_matched: true`, `reconnect_verified: true`, Wire `v=3` `84.47%–90.09%` savings). |
