# Sprint 14 · Planetoid LOS Occlusion, Gravity-Curved Ballistics, Torpedo Salvos & Cockpit Sync

Status: **IMPLEMENTED LOCALLY (`Sprint 14`; Horizon Stage 6 · planetoid line-of-sight radar/IR occlusion, Verlet gravity-curved railgun projectiles + tidal gravity lead solver, symmetric ship/NPC forward-launched guided torpedoes with CM/PD counterplay, ShipOS/OpsPanel/Helm torpedo controls, `EngineeringPanel` service countdown fix, and `OpsMap3D` target/edge scaling per [DECISIONS.md](DECISIONS.md) `ADR-018` & [HORIZON_ARCHITECTURE.md](HORIZON_ARCHITECTURE.md); human UAT / HOTAS / Astra contract review pending).**

## 1. Outcome & Scope
Close the remaining hard-sci-fi orbital combat, sensor line-of-sight, and tactical cockpit gaps cleanly inside authoritative Python + GDScript without breaking Wire `v=1`/`v=2`/`v=3` framing or adding external dependencies:
- **Planetoid Line-of-Sight Sensor & Threat Occlusion (`gravity.py`, `sensors.py`, `simulation.py`, `ai.py`):**
  1. Add `segment_occluded_by_gravity(p1, p2, sources)` in `flight_lab/gravity.py` testing closed line segment intersection against solid active `GravitySource` spheres (`r <= src.radius_m`).
  2. Feed `gravity_sources` cleanly into `SensorSuite.update(...)`: any contact masked behind a solid gravity body becomes `LOST` with `"occluded": True` (`subsystems: None`, `"uncertainty_m": 9999.0`), even on `ACTIVE` radar.
  3. Enforce `segment_occluded_by_gravity` on hostile NPC salvo firing (`simulation.py`) and `raider_expanse` tracking (`ai.py`) so hostiles obey the exact same solid-rock masking as players.
- **Gravity-Curved Railgun Ballistics & Tidal Lead Solver (`simulation.py`, `policy.py`, `assist.py`, `fleet.py`):**
  1. When `gravity_sources` is non-empty, step active railgun projectiles (`_step_projectiles`) via symplectic `verlet_step` (`gravity.py`) and terminate slugs impacting a planetoid sphere (`"projectile_surface_impact"`). Keep flat-patch (`gravity_sources == []`) slugs bit-for-bit unchanged.
  2. Include differential free-fall drop `+0.5 * (g(target) - g(mid)) * t_flight^2` in `ballistic_lead_position` / `forward_boresight` / `ALIGN_TARGET` when `gravity_sources` is active, keeping flat-patch lead unchanged.
- **Fixed-Forward Guided Torpedoes & Symmetric PD/CM Warfare (`systems.py`, `hulls/`, `sector.py`, `fleet.py`, `simulation.py`, `ai.py`, `shipos.py`, `wire.py`):**
  1. Extend hull hardpoints cleanly with optional `torpedo_tubes` and `torpedo_ammo_cap` (`corvette_escort`: `2` / `8`; `lab_courier`: `1` / `4`; `heavy_tug`: `0` / `0`), expose `torpedo_ammo` / `torpedo_ammo_cap` in `ShipSystems` snapshots/checkpoints and `V3_STATIC_SHIP_KEYS`, and replenish `torpedo_ammo` on docked `rearm` service.
  2. Add `ops` action `"launch_torpedo"` (via `OpsPanel` `FIRE TORP`, Helm `[ / ]` when Ops-claimed, and ShipOS `torpedo [target]` / `parse_phrase` `"fire torpedo [at <id>]"`) requiring unlatched hull, `torpedo_tubes >= 1`, `torpedo_ammo > 0`, `pd_capacitor_mj >= 1.5`, `sensors_online`, and non-lost track `target_id`. Launches cold along fixed nose `+X` (`v_ship + 45 m/s * fwd`), arms at `15` ticks (`0.25 s`), homes proportionally (`max 24 m/s^2`, `450 m/s` cap, `ttl 720`, `verlet_step` inside gravity wells), spoofable by target active CM decoys (`<= 420 m`, `"cm_spoof"`), interceptable by ship `DEFEND_POINT` / `escort_friendly` / `raider_expanse` PD, and terminated on asteroid impact.
- **Cockpit Bug Fixes & Tactical HUD/Holomap Polish (`cockpit/`):**
  1. Fix `EngineeringPanel` active berth service progress label to read `kind` and `ticks_left` matching `SectorController`.
  2. Add torpedo launch control (`OpsPanel` `FIRE TORP`, `Helm` `KEY_SLASH` gated on `"ops" in held_seats`) and `TORP` ammo telemetry (`OpsPanel` + `instruments.gd` reticle).
  3. Stack `TRACK LOST` / `TRACK OCCLUDED` warnings cleanly without text overlap in `instruments.gd`, highlight the locked target pip and clamp weapon pips in `ops_map_3d.gd`.

## 2. Acceptance Matrix

| Gate | Required Proof (`make flight-test` + `test_cockpit.gd` + full smoke suite) |
|---|---|
| Planetoid LOS occlusion | `tests/test_occlusion_and_torpedoes.py` proves contacts behind `ceres_rock` drop to `lost=True, occluded=True` on both passive & active sensors, AI hostiles hold fire across solid rock, and clear LOS reacquires automatically. |
| Gravity-curved railguns & surface impact | `tests/test_occlusion_and_torpedoes.py` proves railgun slugs bend radially in Ceres gravity via `verlet_step`, `projectile_surface_impact` stops slugs hitting `ceres_rock`, and gravity-aware `ballistic_lead_position` accounts for tidal drop. |
| Symmetric guided torpedoes & counterplay | `tests/test_occlusion_and_torpedoes.py` proves `launch_torpedo` requires `ops` seat & non-lost track, homes onto `raider_corsair` / `opfor_corvette`, is spoofed by active CM flares (`cm_spoof`) and intercepted by `DEFEND_POINT` / NPC `pd_turret`, denies `heavy_tug` (`no_torpedo_tubes`), and preserves Wire `v=3` + checkpoint parity. |
| Cockpit fixes & regression parity | `cockpit/tests/test_cockpit.gd` verifies `EngineeringPanel` service countdown formatting (`kind`/`ticks_left`), `OpsPanel` `TORP` readout, `instruments.gd` stacked `OCCLUDED`/`LOST` & torpedo telemetry, `ops_map_3d.gd` target highlight & clamping; S1–S13 unit tests and all 7 native smoke suites pass on clean committed `main`. |
