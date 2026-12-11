# Sprint 26 · Multi-Crewed Squadron Server, Match Lobby & Underway Tender Resupply (`ADR-030`)

Status: **IMPLEMENTED LOCALLY (`b997f3c`, verified through `7fc18ba` / `84540b2`) — AUTOMATED, HEADLESS 4-CLIENT `fleet_coop` SMOKE & WIRE `v=3` FOW ISOLATION PASS (`ADR-030`; HOTAS, Human UAT, Live SDK UAT & Astra review pending).**

## 1. Outcome & Scope
Turn multi-ship co-op into a true signature *Expanse* experience where separate crewed ships depend on each other under combat pressure:

- **In-Game Squadron Lobby & Hot-Join Seat Routing (`flight_lab/server.py`, `cockpit/lobby_panel.gd`):**
  1. Extend Wire `v=3` pre-launch/hot-join handshake (`squadron_state`) listing all fleet ships, hull classes, and per-ship seats (`helm`, `engineering`, `ops`, `command` = `HUMAN | AI | OPEN`), enforcing strict per-ship Fog-of-War team isolation.
  2. Godot `LobbyPanel` lets players host or join (`--host`/`--token`/lobby UI), select their ship and station, toggle AI fill-ins on vacant seats, and enter play cleanly without raw CLI flags.
- **Ship-to-Ship Underway Umbilical & Tender Resupply (`flight_lab/tether.py`, `flight_lab/sector.py`, `flight_lab/fleet.py`):**
  1. When an allied *Mule Heavy Tug* or Tender latches/tethers to another crewed ship inside transfer corridor, both crews see the live transfer manifold (`service transfer <ship> <main_fuel|rcs|coolant|rail|torp|spare>`).
  2. Transfer rate scales with pressure/pumps while maneuvers exceeding tether tension snap the umbilical cleanly with sparks and alerts.

## 2. Acceptance Matrix
| Gate | Required Proof |
|---|---|
| Multi-ship FOW isolation & underway transfer conservation | Unit & multi-client tests verify `4+` live Godot clients across 2 allied ships with zero FOW leakage, exact conserved mass/ammo transfer between ships, and snap abort on high-G pull. |
| Native 4-client multi-ship smoke (`fleet-smoke`) | 4 simultaneous headless Godot clients (`2` ships × `2` crew) execute escort + refuel transfer + combat victory cleanly with `clean_worktree: true`. |
