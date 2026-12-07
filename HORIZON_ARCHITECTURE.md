# Horizon · Long-Horizon Architecture & Expansion Blueprint

Status: **ARCHITECTURAL RUNWAY (strictly out of active sprint scope until Sprints 1–5 are complete and proven fun).**

This document keeps Sprints 2–5 clean so long-term goals from [GDD.md](GDD.md) slot onto the same authoritative simulation boundary without rewriting the flight core or cockpit client.

## 1. Authoritative simulation scaling (`flight_lab` core)

1. **Invariant fixed-tick pipeline (`60 Hz`):**
   Every future feature fits inside the deterministic single-pass step order established in Sprints 1–5:
   1. Network disconnects, seat timeouts, and epoch/mission boundaries.
   2. Command ingress validation, sequence consumption, and seat-scoped arbitration (`manual`, `assist`, `shipos`, `ops`).
   3. Deterministic controllers (`Ship AI` / crew policies / flight assist) emitting bounded intents through the **exact same rules** as humans.
   4. Subsystem graph solver (reactor -> power bus -> thermal network -> propulsion/RCS/sensors/hardpoints).
   5. Dynamics & environment step (forces, variable mass/inertia tensor, local gravity wells, collisions, projectiles).
   6. Sensor visibility pass (emissions, occlusion, detection confidence per observer ship).
   7. Pure read-only snapshot projection (interest-filtered per ship/seat) and monotonic `revision` emission.
2. **Local gravity & orbital frames (replacing single flat patch when needed):**
   - Introduce `GravitySource` bodies (`mu`, position, epoch ephemeris) using symplectic / fixed-step RK4 integration at `dt = 1/60 s` so energy conservation holds across multi-hour transits.
   - Keep `InertialPatch` (`mu = 0`) as a valid special case so all Sprint 1–5 regression fixtures continue passing bit-for-bit.
   - Add client HUD reference-frame selectors (`TARGET_REL`, `ORBITAL_PROGRADE`, `BODY_SURFACE`) computed purely from snapshot vectors without mutating server truth.

## 2. Declarative hull & fleet schema

Horizon ships in a fleet run the **exact same simulation** — never a separate minigame:
- **Hull manifest (`hulls/<hull_id>.json`):**
  - Dry mass, principal inertia tensor `[Ix, Iy, Iz]`, structural limits (`max_g`), seat definitions (`helm`, `engineering`, `ops`, `command`), thruster pods (position + direction + thrust + Isp), power buses, thermal loops/radiators, sensor suites, docking collars, and hardpoints.
- **Single-ship to multi-ship parity:**
  - `lab_ship` (`flight_lab_01`/`02`) becomes one validated hull manifest alongside future frigates, tugs, shuttles, and stations.
  - Adding a second ship in a fleet scenario instantiates the exact same `Ship` simulation graph and per-ship seat registry.

## 3. Multi-ship coop, PvP & hosted networking

Scaling from 1 ship on loopback/LAN to friendly multi-ship missions or PvP requires three strict network boundaries:

1. **Fog-of-war snapshot filtering (anti-cheat by architecture):**
   - Never send raw global entity state to clients. Each ship receives its **own authoritative internal state** (power, heat, fuel, seat owners) plus **only sensor-resolved tracks** (`TrackRecord` with estimated position, velocity, uncertainty radius, and emission type) produced by step 6.
2. **Bandwidth & queue scaling:**
   - Move from verbose full JSON snapshots (`~1 KiB` each) to optional static hull metadata sent once on `hello` + compact delta/keyframe state records over the same authenticated session protocol, keeping bounded per-peer outbound queues and slow-reader eviction from `flight_lab/server.py`.
3. **Dedicated headless host & rejoin resilience:**
   - Package `flight_lab` as an isolated headless server process with explicit `--bind`, TLS/token auth for non-loopback rooms, deterministic seed + replay logging per match, and stateless observer/seat reconnect tokens.

## 4. Ship AI & optional LLM phrasing boundary

`GDD.md` states the bright line for Ship AI:
- **Zero runtime LLM dependency for flying, assisting, or crew play:** all autopilots, tactical policies, and solo fill-in crewmates run deterministically inside Python (`Step 3` above).
- **Optional future LLM translator (`nl_bridge`, strictly advisory):**
  - If ever enabled as an optional sidecar/plugin, it translates natural-language bridge phrasing (*"Take us into Tycho, cap drive at 60%, tell Engineering to prioritize cooling"*) into **proposed typed wire commands**.
  - The cockpit/ShipOS displays the exact interpreted commands, seat ownership requirements, and delta-v/thermal impact for explicit pilot confirmation before submission.
  - The translator never owns a tick, never reads hidden truth, and cannot grant permissions or bypass cut/authority limits.

## 5. 3D cockpit, exterior art & mobile/Android companion path

1. **In-world 3D cockpit consoles:**
   - Because `Engineering`, `ShipOS`, and `Ops` are built in Godot as clean self-contained `Control` scenes (`Sprints 2–5`), Horizon mounts those exact scenes onto 3D cockpit `MeshInstance3D` + `SubViewport` displays while keeping flat/popout station views functional.
   - Add exterior ship hulls, articulated RCS plumes, radiator glow driven directly by authoritative `drive_temp_k`, and station structures without altering the `local_link` snapshot contract.
2. **Mobile / Android station path:**
   - Keep `cockpit/` rendering in `GL Compatibility`, avoid desktop-only OS hooks in shared station `Control` panels, and size touch targets cleanly in future station layouts so a companion Android build (`Engineering` / `ShipOS` / `Ops` on a tablet over local Wi-Fi + join token) can connect as a normal authenticated station client without duplicating simulation code.

## 6. Staged expansion rule

Do **not** pull Horizon components backward into Sprints 2–5 unless an active playtest proves a dependency is blocking the current playable loop. Each Horizon capability ships as its own playable slice with dedicated unit tests, scripted soak/bandwidth gates, and human playtest evidence in [TEST_EVIDENCE.md](TEST_EVIDENCE.md).
