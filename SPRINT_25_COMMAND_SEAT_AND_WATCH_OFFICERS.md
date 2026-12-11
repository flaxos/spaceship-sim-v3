# Sprint 25 · 4th `Command` Station Seat & AI Watch-Officers per Seat (`ADR-029`)

Status: **APPROVED V1.0 PLAN — NOT YET IMPLEMENTED (`ADR-029`; adds the 4th `command` station seat for tactical oversight, comms/IFF, DC/juice coordination, and autonomous per-seat AI watch-officers across empty stations on any ship).**

## 1. Outcome & Scope
Allow solo players and 2–3 player partial crews to operate larger multi-station hulls seamlessly while carving out a genuine Command & Damage Control layer:

- **4th Station Seat (`command`) (`flight_lab/stations.py`, `flight_lab/hulls/schema.py`, `flight_lab/fleet.py`):**
  1. Add `"command"` to `VALID_SEATS` (while keeping 1–3 seat scenarios valid): owns theater C2 orders, hail/IFF transponder responses, battle-stations alert state, high-level Damage Control priority, and emergency cross-seat override delegation.
  2. Update cockpit `--station command` / `F12` drawer so Command cleanly oversees ship & squadron status without cluttering Helm's primary stick sight.
- **Drop-In AI Watch-Officers (`flight_lab/watch_officer.py` + `tools/agy_crew_agent.py`):**
  1. Deterministic per-seat AI watch-officers fill unclaimed `helm`, `engineering`, `ops`, or `command` stations using configured doctrines (`CONSERVATIVE`, `AGGRESSIVE`, `STEALTH`), executing strictly through standard wire queues (`StationManager` parity).
  2. Seamless instant yield whenever a human clicks **Claim Seat**; optional Antigravity SDK plug-in works identically as an external crewmate.

## 2. Acceptance Matrix
| Gate | Required Proof |
|---|---|
| 4-seat arbitration, AI watch-officer determinism & human yield | Unit tests verify 4-seat ownership/wrong-seat guards, Watch-Officer doctrine execution & instantaneous human takeover yield, and bit-for-bit `replay()` determinism. |
| Multi-process crew & cockpit checks | `crew-smoke` & `scenario-smoke` extended cleanly; `test_cockpit.gd` validates `Command` drawer signals and zero overlap. |
