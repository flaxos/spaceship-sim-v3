# Sprint 27 · `Command` Theater C2 Holotable & Symmetric `2v2` Multi-Crew Skirmish (`ADR-031`)

Status: **IMPLEMENTED LOCALLY (`7104cc0`, `7fc18ba`, `84540b2`) — AUTOMATED, HEADLESS `2v2` SYMMETRIC `fleet-smoke` & DESKTOP VULKAN C2 VISUALS PASS (`ADR-031`; HOTAS, Human UAT, Live SDK UAT & Astra review pending).**

## 1. Outcome & Scope
Give the Squadron Commander (or solo fleet skipper) real operational control across multiple player-crewed and AI ships without stripping individual Helmmates of agency:

- **Squadron C2 Order Packets & Optical/Radio Datalink (`flight_lab/fleet_c2.py`, `flight_lab/fleet.py`):**
  1. Flagship `Command` draws squadron routes, holding ellipses, flank arcs, target priorities, and synchronized **Time-On-Target (TOT)** salvo schedules (`c2_order`).
  2. Orders propagate cleanly across allied ships via line-of-sight laser coms (instant) or planetoid-relayed radio (subject to occlusion/comms delay); receiving ships show proposed C2 vectors directly on their own `SpatialPlot3D` with explicit **ACCEPT / OVERRIDE** controls for human Helmmates (never overriding a human stick unasked!).
- **Theater-Scale `FleetMap3D` (`cockpit/command_panel.gd`, `cockpit/fleet_map_3d.gd`):**
  - Sector-wide tactical holomap tracking friendlies, passive IR lines, known jamming bubbles, optical relay links, and TOT impact countdowns.

## 2. Acceptance Matrix
| Gate | Required Proof |
|---|---|
| C2 datalink occlusion, TOT synchronization & human override priority | Unit tests prove C2 waypoint propagation, laser-LOS fallback on asteroid blockage, synchronized dual-ship torpedo TOT convergence, and non-overriding human Helm agency. |
| Symmetric `2v2` multi-crew FoW smoke | Multi-process `fleet-smoke` `2v2` squadron skirmish validates zero opposing-team FOW leaks, C2 tactical coordination, and `VICTORY` termination. |
