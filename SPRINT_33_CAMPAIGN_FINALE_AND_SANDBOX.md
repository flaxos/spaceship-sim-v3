# Sprint 33 · Story Campaign Acts IV–V (Missions 9–14 Finale) & Living Belt Sandbox (`ADR-037`)

Status: **APPROVED V1.0 PLAN — NOT YET IMPLEMENTED (`ADR-037`; completes Acts IV–V finale Missions 9–14 with branching endings plus replayable procedural Living Belt Sandbox operations).**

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
| Finale completion branches & seeded sandbox reproducibility | Unit/campaign tests validate M9–M14 schemas, multiple ending branches, and seed-deterministic procedural sandbox contracts + checkpoint save/load. |
| Full campaign + fleet smoke parity | Headless smokes pass across multi-ship convoy & sandbox loops with `clean_worktree: true`. |
