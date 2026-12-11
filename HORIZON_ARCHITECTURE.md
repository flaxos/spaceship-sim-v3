# Horizon · Long-Horizon Architecture & Expansion Blueprint

Status: **`v1.0.0-rc1` (Sprints 1–36 / Phases 1–7) VERIFIED LOCALLY (`bb22b67` / docs `8c39149`); VERSION 2.0 RUNWAY (`ROADMAP.md` Phases 8–10 / Sprints `37–45`, `ADR-041`–`ADR-049`: Blender 4.2 high-poly PBR GFX, *Expanse* Glass UI/UX uplift, and zero-dep `api_gateway.py` + `web_cockpit/`) APPROVED AND READY FOR EXECUTION.**

This document keeps core physics and Wire boundaries uniform as V3 scales from Sprints 1–21 through the Version 1.0 4-layer / multi-crewed fleet release (`Sprints 22–36`) and post-`1.0` companion clients.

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

1. **In-world 3D cockpit consoles (Phase 2 priority before browser/mobile):**
   - Because `Engineering`, `Ops`, and `ShipOS` are built in Godot as clean self-contained `Control` scenes (`Sprints 2–5`), build an enclosed 3D cockpit shell & exterior ship silhouette first and mount those exact scenes onto physical `SubViewport` cockpit monitors while keeping flat/popout station views functional. Keep Godot LAN (`--host`/`--token`) as the crew client until live friend play proves a browser or mobile tablet station is needed.
   - Add exterior ship hulls, articulated RCS plumes, retractable radiator heat-soak states and radiator glow driven directly by authoritative thermal/emission snapshots without altering the `local_link` snapshot contract.
2. **Belt Sector sandbox before multi-ship PvP & full save/load:**
   - First link missions into a connected local Belt Sector (named outposts/depots, `20–150 km` brachistochrone torch corridors + optional orbital gravity wells, refuel/repair persistence on hard docking latch, salvage/tow tethers, and `hulls/*.json`) before staging multi-ship PvP and serialized mid-mission checkpoints.
3. **Mobile / browser companion station path (later):**
   - Keep `cockpit/` rendering in `GL Compatibility`, avoid desktop-only OS hooks in shared station `Control` panels, and size touch targets cleanly so either an Android companion build or a lightweight web station client (`Engineering`/`Ops`/`ShipOS`) can connect later over local Wi-Fi + join token without duplicating simulation code.

## 6. Staged expansion rule

Do **not** pull Horizon components backward into Sprints 2–5 unless an active playtest proves a dependency is blocking the current playable loop. Each Horizon capability ships as its own playable slice with dedicated unit tests, scripted soak/bandwidth gates, and human playtest evidence in [TEST_EVIDENCE.md](TEST_EVIDENCE.md).
