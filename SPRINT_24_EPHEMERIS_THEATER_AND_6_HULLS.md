# Sprint 24 · Moving Orbital Ephemeris, Multi-Sector Theater & 6-Class Hulls (`ADR-028`)

Status: **APPROVED V1.0 PLAN — NOT YET IMPLEMENTED (`ADR-028`; advances Belt orbital dynamics with moving Keplerian bodies/stations, multi-sector persistent transit corridors, drydock module loadouts, and a 6-class asymmetric hull lineup).**

## 1. Outcome & Scope
Expand Belt operations from single fixed gravity pockets into an interconnected orbital theater with genuine ship-class diversity:

- **Moving Orbital Bodies & Station Ephemeris (`flight_lab/gravity.py`, `flight_lab/simulation.py`):**
  1. Support analytical/Verlet parent-child orbital motion (`orbit_parent`, semi-major axis, epoch phase) so moons and stations move continuously around primary bodies with exact lead solver & docking frame sync.
- **Multi-Sector Belt Theater (`flight_lab/theater.py`, `flight_lab/sector.py`):**
  1. Connect distinct sectors (`Tycho Yards`, `Ceres Ring`, `Pallas Smelters`, `Vesta Shadows`, `Ganymede Patrol`) via transit gate corridors while persisting ship state, fuel reserves, ammo magazines, credits, damage scars, and salvage cargo across sector transitions.
- **6 Asymmetric Playable Hulls & Drydock Loadouts (`flight_lab/hulls/manifests/*.json`, `flight_lab/hulls/schema.py`):**
  1. Expand from 3 hulls (`lab_courier`, `heavy_tug`, `corvette_escort`) to 6 distinct classes: `kestrel_recon` (stealth scout/EW), `lab_courier`, `heavy_tug` (*Mule* tender), `corvette_escort` (*Tachi* frigate), `morrigan_patrol` (light fast interceptor), and `bastion_gunship` (heavy twin-railgun/4-PDC cruiser).
  2. Declarative drydock module presets (`aux_fuel_tank`, `cargo_pod`, `jammer_pod`, `heavy_rail`, `torp_salvo_rack`) reflected authoritatively in mass, inertia tensor, bus draw, and hardpoint limits.

## 2. Acceptance Matrix
| Gate | Required Proof |
|---|---|
| Moving ephemeris conservation, 6-hull validation & multi-sector save | Unit tests prove orbital conservation across moving bodies, moving-berth docking match, strict validation & loadout limits across all 6 hulls, and lossless sector-jump persistence + replay. |
| Cockpit map/sector UI & smokes | `SpatialPlot3D`/`OpsMap3D` render moving orbital trajectories cleanly; `make flight-test`, `test_cockpit.gd`, `sector-smoke`, and `expanse-smoke` pass cleanly. |
