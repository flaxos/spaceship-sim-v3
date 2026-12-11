# Sprint 24 · Moving Orbital Ephemeris, Multi-Sector Theater & 6-Class Hulls (`ADR-028`)

Status: **CLEAN-COMMIT VERIFIED ON `fcb7303` (`ADR-028`; `make flight-test` `108` tests, `test_cockpit.gd`, all 7 native smoke suites & RTX 3060 Vulkan visual inspection pass; physical Dual-VKB plug-in, uninterrupted graphical `--approach`, human playtest UAT, live Antigravity SDK UAT & independent Astra review remain open).**

## 1. Outcome & Scope
Expand Belt operations from single fixed gravity pockets into an interconnected orbital theater with genuine ship-class diversity:

- **Moving Orbital Bodies & Station Ephemeris (`flight_lab/gravity.py`, `flight_lab/docking.py`, `flight_lab/assist.py`, `flight_lab/systems.py`, `flight_lab/simulation.py`):**
  1. Analytical/Verlet parent-child orbital motion (`orbit_parent`, `orbit_radius_m`, `orbit_phase_rad`, `orbit_omega_rad_s`, `orbit_inclination_rad`, `step_ephemeris`, `step_orbiting_contact`, `sources_next`) so moons and stations move continuously around primary bodies with moving-frame `ORBIT_HOLD` / `GOTO_TARGET` / `DOCK_ALIGN` Hill checks, moving-body relative collision velocity, and `latched_offset_m` for `0.0 m` collar drift while docked to orbiting stations.
- **Multi-Sector Belt Theater (`flight_lab/theater.py`, `flight_lab/scenarios/manifests/belt_theater_01.json`, `flight_lab/sector.py`, `flight_lab/sensors.py`, `flight_lab/wire.py`, `flight_lab/replay.py`):**
  1. Connected 5-sector theater (`tycho_yards`, `ceres_ring`, `pallas_smelters`, `vesta_shadows`, `ganymede_patrol`) linked via transit gate corridors (`is_nav_aid` includes `"gate"`, `theater_jump`) while persisting fuel, ammo, `credits`, `cargo_kg`, `loadout_id`, damage scars, and `theater_cache` across sector jumps, continuous checkpoints, Wire `v=3` keyframe-on-jump (`sector_id`/`loadout_id` change), and deterministic `replay()`.
- **6 Asymmetric Playable Hulls & Drydock Loadouts (`flight_lab/hulls/manifests/*.json`, `flight_lab/hulls/schema.py`, `flight_lab/hulls/loadouts.py`, `flight_lab/pdc.py`, `flight_lab/systems.py`):**
  1. Expanded `VALID_ROLES` from 3 hulls to 6 classes (`kestrel_recon`, `lab_courier`, `heavy_tug`, `corvette_escort`, `morrigan_patrol`, and `bastion_gunship` with 4 rotary `dorsal_fore`/`dorsal_aft`/`ventral_fore`/`ventral_aft` PDC turrets + twin-rail `24`-tick cycle).
  2. Added 6 drydock loadout presets (`standard`, `aux_fuel_tank`, `cargo_pod`, `jammer_pod`, `heavy_rail`, `torp_salvo_rack`) gated behind `HARD_LATCH` and hull compatibility (`loadout_incompatible_hull`), clamping capacities without auto-refilling and updating `mass_kg`, `remaining_dv_mps`, `inertia_diag_kg_m2`, and `cargo_cap_kg` authoritatively in Python.
- **Cockpit UI & Crew Commands (`cockpit/*.gd`, `flight_lab/shipos.py`, `flight_lab/nl_bridge.py`, `tools/agy_crew_agent.py`):**
  - `SpatialPlot3D` & `OpsMap3D` render moving orbital trajectory rings and gate pips; `FlightView` renders all 6 hull exteriors (`_hull_kestrel`, `_hull_morrigan`, `_hull_bastion`, etc.); `OpsPanel` adds `JMP>` & `SEC:` display; `EngineeringPanel` adds `LDT>` loadout cycler; `instruments.gd` displays sector/loadout footer badges; `SnapshotBuffer` resets interpolation smoothly across sector jumps.

## 2. Acceptance Matrix
| Gate | Required Proof |
|---|---|
| Moving ephemeris conservation, 6-hull validation & multi-sector save | Unit tests prove orbital conservation across moving bodies, moving-berth docking match, strict validation & loadout limits across all 6 hulls, and lossless sector-jump persistence + replay. |
| Cockpit map/sector UI & smokes | `SpatialPlot3D`/`OpsMap3D` render moving orbital trajectories cleanly; `make flight-test`, `test_cockpit.gd`, `sector-smoke`, and `expanse-smoke` pass cleanly. |
