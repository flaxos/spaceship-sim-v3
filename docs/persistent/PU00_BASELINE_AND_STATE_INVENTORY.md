# PU-00 Baseline Audit, State Inventory & Contract Map

**Pinned baseline commit:** `f334f4a3ef468370a6cf2eee1f73aac0586d7be2` (`main`, post-Phase 20 Sprints 86–90)  
**Host environment:** `flax-lab` · Python `3.12.3` · SQLite `3.45.1` (`libsqlite3-0` `3.45.1-1ubuntu2.12`) · Godot `4.4.1.stable.official.49a5bc7b6` · `2.8 GiB` free on `/` · `50` validated scenario manifests  
**Scope:** PU-00 characterization and cross-sprint contracts only — zero changes to legacy scenario behavior.

---

## 1. Legacy Runtime Call Graph & Tick Order

```text
FlightServer.run() [flight_lab/server.py]
 ├─ selectors.DefaultSelector poll (nonblocking TCP, <= 16 peers, 128 KiB output cap, 16 KiB NDJSON lines)
 ├─ Wire v1/v2/v3 frame intake -> invalid_command_for_simulation() [flight_lab/wire.py]
 ├─ Fixed 60 Hz monotonic step deadline (SAFETY_TIMEOUT_S = 0.250 s wall, 15-tick active expiry)
 ├─ Simulation.step(commands, disconnected, wall_expired_ships, backlog) [flight_lab/simulation.py]
 │   1. _step_environment(events): comms delivery -> _sync_ephemeris(tick * DT) -> NPC AI -> faults
 │      -> countermeasures -> step_probes() -> hostile salvos -> outbound salvos -> _step_projectiles()
 │   2. _dispatch_commands(): StationManager.resolve() per ship (claim/release/handoff/cut/arm/input/ops/eng/cmd/tac)
 │   3. _step_tethers(): symmetric two-body spring/damper forces
 │   4. ShipActor.step_dynamics() per ship: watch officers -> eng_standby -> FlightAssist -> ShipSystems (power/heat/mass)
 │      -> Motion (Verlet / rigid RCS) -> DockingController -> SensorSuite -> CommandPolicy/PDC/FireControl/_step_rail_align
 │   5. _step_transfers() -> FleetC2 -> Narrative -> Operation.step() -> ShakedownDirector -> Scenario objective
 └─ Publication every 3 ticks (20 Hz) or urgent event (keyframe/delta via Wire v3; ShipApiGateway /api/v1 & /ws/v1)
```

---

## 2. Authoritative State-Field Inventory

| Domain | Legacy Owner | Authoritative Fields | Timers / Cadence | RNG / Determinism | Persistence Status (Legacy v1/v2) | Persistent Universe Requirement (PU-01..07) |
|---|---|---|---|---|---|---|
| **Clock & Epoch** | `FlightServer` + `Simulation.tick` | `tick` (int), `epoch` (uuid), `sector.cruise_rate` (`1/4/8x`) | `DT = 1/60 s`, wall monotonic `0.250 s`, `PUBLICATION_TICKS = 3` | N/A | `tick` saved; `epoch` regenerated; cruise rate not shared | Single shared integer `sim_time_ns`, exact `floor(n * 1e9 / 60)`, rational rate, injected clocks, no individual `cruise_skip` (`ADR-078`). |
| **Entity Registry** | `Simulation.ships`, `Simulation.contacts` | `ships` dict keyed by manifest `id`; `contacts` list | Per-tick iteration of all ships & contacts | Entity index `idx` used in `SubsystemSet(seed + idx * 31)` | **Gap (Probe 1 & 3):** `from_checkpoint` rebuilds from manifest, dropping extra ship IDs and resetting `mule_tug` seed `36 -> 5` | Typed dynamic `UniverseRegistry` with stable IDs, creation manifests, permanent `DESTROYED` tombstones, per-entity persisted RNG state (`ADR-080`). |
| **Kinematics & Frames** | `ShipActor.motion`, `GravitySource` | `position`, `velocity`, `q` (Hamilton body→world), `omega_body` | 60 Hz Velocity Verlet (SOI-clipped) | Deterministic | Flat/local synthetic coords; circular parent-child ephemeris capped at depth 4 | Binary64 SI state tagged `(frame_id, frame_revision, epoch_ns)`, smooth multi-body gravity, eccentric/inclined Kepler + universal variables + adaptive RK (`ADR-079`). |
| **Propulsion & Stores** | `ShipActor.systems` (`ShipSystems`) | `main_fuel_kg`, `rcs_fuel_kg`, `unlimited_rcs`, `drive_temp_k`, `heatsink_temp_k`, `bus_split`, `banks`, `pd_capacitor_mj`, `cargo_kg`, ammo caps (`railgun`, `torpedo`, `ordnance`, `pd`, `cm`, `probe`), `spare_parts` | Continuous 60 Hz burn/cool/recharge; `active_patch` countdown | Deterministic | Saved in `ShipActor.export_state()`; `unlimited_rcs` persisted for `shakedown_00` | Declarative multi-drive `PropulsionProfile`s (`chemical`, `electric_ion`, `nuclear_thermal`, `fusion_torch`, finite `rcs`), interval advancement on `[t0, t1)` with exact threshold roots, `unlimited_rcs` forbidden in PU (`ADR-082`). |
| **Damage & Compartments** | `ShipActor.subsystems`, `ShipActor.compartments` | 7 subsystem nodes (`health`, `status`), 6 deck compartments (`pressure_kpa`, `integrity`, `fire_intensity`, `dc_assigned`), `crew_stress`, `g_loc_active`, `juice_*` | Per-tick leak/fire/DC/G-stress | `SubsystemSet` PRNG (`seed`) | `subsystems` & `compartments` saved; PRNG state NOT preserved (`Probe 3`) | Persist per-entity RNG & compartment/life-support interval rules; offline ships remain damageable and permanently destructible (`D03`, `ADR-082`). |
| **Docking & Tethers** | `ShipActor.docking`, `ShipActor.tether`, `Simulation.active_transfers` | `berth`, `state`, `latched_offset_m`, `capture_ticks`; `tether` state/spool/tension; umbilical transfers | 60 Hz corridor evaluation (`30` ticks soft capture) | Deterministic | Saved in `continuous=True`; moving port spin not modelled | Frame-exact rotating docking ports inheriting port velocity on undock; unique berth occupancy + transactional reservations (`ADR-079`, `ADR-080`). |
| **Sensors, Probes & Combat** | `ShipActor.sensors`, `ShipActor.pdc`, `ShipActor.policy`, `Simulation.{probes,projectiles,outbound_salvos,countermeasures}` | `tracks`, `last_known`, `thermal_flares`, `probes`, `fc_state/progress`, `rail_align_request`, `pdc`, `salvo_queue` | 60 Hz updates; tick-indexed TTLs & cooldowns | Deterministic sensor noise (smooth drift since S86) | Saved in `continuous=True`; `snapshot_for` falls back to primary ship on unknown IDs | Strict principal-scoped observations (`404` on unknown/hidden ships, no primary fallback), swept encounter promotion, offline vulnerability (`ADR-081`). |
| **Scheduled Events & Faults** | `Simulation.faults` | Manifest fault triggers (`thermal_spike`, `hud_trip`) | `tick >= f["tick"]` | N/A | **Gap (Probe 2):** `faults` rebuilt from manifest with `triggered=False`, firing `+120 K` twice | Durable `scheduled_events` & `events` journal with unique causal `event_id`s preventing duplicate firing (`ADR-078`, `ADR-080`). |
| **Seat Authority & Autonomy** | `ShipActor.pilot` (`StationManager`), `ShipActor.assist`, `ShipActor.watch_officers` | Ephemeral `seats`, `armed`, `throttle/translation/rate`; `FlightAssist` mode/phase/course; `watch_officers` | `0.250 s` wall / `15` tick manual watchdog | N/A | **Gap (Probe 4):** continuous `GOTO_TARGET` restore burns while `pilot.owner=None, armed=False`, unlike direct disconnect | Strict separation of ephemeral manual leases vs durable `StandingOrders` & immutable approved `FlightPlan` revisions with exact-once progress cursors (`ADR-081`, `ADR-083`). |

---

## 3. Reproduced Restore & Access Probes (Measured on `f334f4a`)

Verified by automated read-only suite [`tests/test_pu00_baseline_characterization.py`](../../tests/test_pu00_baseline_characterization.py) (`5/5 PASS`, `0.249 s`):

1. **Probe 1 — Extra arbitrary ship ID omitted:** Injecting `dyn_freighter_99` into a continuous `fleet_coop_01` checkpoint and loading via `Simulation.from_checkpoint()` restores only `["mule_tug", "vanguard"]`; `dyn_freighter_99` is silently dropped.
2. **Probe 2 — Repeated scheduled fault (`last_berth_01`, seed 0):** Saving immediately after tick `1200`'s thermal spike yields `432.85 K` at tick `1201` on the uninterrupted run vs `572.84 K` (`+139.98 K` delta) on the restored copy because `self.faults` resets `triggered=False`.
3. **Probe 3 — Changed subsystem PRNG seed (`fleet_coop_01`, seed 5):** `mule_tug`'s `SubsystemSet` seed changes from `36` (`5 + 1*31`) to `5` after `from_checkpoint()`.
4. **Probe 4 — Ownerless thrust after continuous `GOTO_TARGET` restore (`fleet_coop_01`, seed 5):** Restoring with default `resume_armed=False` yields `pilot.owner=None`, `pilot.armed=False`, yet advances `25` ticks with peak delivered throttle `0.4242`, `0.150148 kg` fuel consumed, and `3.897189 m` travelled — whereas direct `disconnected=["p1"]` cleanly aborts to `MANUAL` and `0.0` delivered thrust.
5. **Access Fallback Probe:** `Simulation.snapshot_for("nonexistent_secret_ship_xyz")` silently returns `primary_ship` (`vanguard`). PU-01/PU-04 forbid any primary fallback.

---

## 4. Clean Performance, Hull Endurance & Storage Baseline (`f334f4a`)

### Step & Snapshot Timings (`120` warmup, `1,200` measured ticks, snapshot every `3` ticks, Python `3.12.3`)
| Fixture & Seed | Ships | Step p50 | Step p99 | Snapshot p99 | Note |
|---|---:|---:|---:|---:|---|
| `sector_01` · seed 4 | 1 | `0.201 ms` | `0.425 ms` | `0.365 ms` | Well under P01 `< 8.0 ms` |
| `fleet_coop_01` · seed 5 | 2 | `0.353 ms` | `0.706 ms` | `1.187 ms` | Note: `snapshot()` projects primary twice via `fleet` dict |
| `squadron_2v2_01` · seed 27 | 4 | `0.776 ms` | `1.481 ms` | `2.233 ms` | Clean headroom for 60 Hz active groups |

### Hull Unloaded Main-Drive Endurance (Legacy Manifests)
| Hull ID | Ideal Full-Thrust Burn | Ideal Unloaded Δv | PU-05 Implication |
|---|---:|---:|---|
| `lab_courier` | `321.4 s` | `4.58 km/s` | Add configurable persistent drive profiles (`chemical`, `ion`, `nuclear`, `torch`) for multi-hour / 45-min burns |
| `corvette_escort` | `234.7 s` | `5.56 km/s` | Same — Ceres `700 km -> 1,000 km` requires only `~48.5 m/s` Δv |
| `heavy_tug` | `525.0 s` | `4.60 km/s` | High tank ratio suitable for freight/tow |
| `kestrel_recon` | `330.3 s` | `7.07 km/s` | Highest Δv scout |
| `morrigan_patrol` | `186.8 s` | `5.50 km/s` | High-TWR short-burn interceptor |
| `bastion_gunship` | `330.0 s` | `4.77 km/s` | Heavy combatant |

### Storage & SQLite Budget (`flax-lab`)
- Available disk on `/`: **`2.8 GiB`** (`98%` used) — keep all PU test DBs in ephemeral tempdirs, enforce a pre-write free-space check (`min_free_bytes`, fail-closed on disk pressure), keep WAL checkpointing bounded, and avoid duplicating large artifacts in `build/`.
- Observed SQLite: **`3.45.1-1ubuntu2.12`** (Ubuntu Noble security-maintained package supporting `STRICT` tables, WAL, `PRAGMA synchronous=FULL`, `conn.backup()`, and `json_valid()`).

---

## 5. Acceptance (`A01–A32`) & Benchmark (`P01–P10`) Traceability Matrix

| ID | Milestone Owner | Target Verification Suite / Harness | Current Status (`f334f4a`) |
|---|---|---|---|
| `A01` | PU-00..PU-07 (continuous) | `make flight-test` (`321+`), 24 Godot suites, `flight-smoke`, `tactical-smoke`, `tactical-browser-smoke` | **BASELINE PASS** on `f334f4a` |
| `A02–A05` | PU-02 (Gate G1) | `tests/test_pu02_frames_and_astrodynamics.py` | Open (PU-02) |
| `A06–A08`, `A16`, `A30` | PU-05 | `tests/test_pu05_hybrid_propagation_and_drives.py` | Open (PU-05) |
| `A09`, `A17–A19` | PU-06 & PU-07 (Gates G2–G3) | `tests/test_pu06_navigation_and_autonomy.py`, `tools/pu07_ceres_transfer_proof.py` | Open (PU-06/07) |
| `A10`, `A20` | PU-01 & PU-04 | `tests/test_pu01_runtime_and_clock.py`, `tests/test_pu04_private_coop_and_fow.py` | Open (PU-01/04) |
| `A11–A15`, `A25–A26`, `A31` | PU-03 & PU-06 | `tests/test_pu03_durable_world.py`, `tests/test_pu06_navigation_and_autonomy.py` | Open (PU-03/06) |
| `A21–A22` | PU-04 | `tests/test_pu04_private_coop_and_fow.py` | Open (PU-04) |
| `A23–A24`, `A32` | PU-08..PU-12 | Post-Ceres career & economy sprints | Queued (PU-08+) |
| `A27–A28` | PU-07 (Ceres) & PU-12 | `cockpit/tests/test_pu07_ceres_ui.gd`, `tools/pu07_ceres_transfer_proof.py` + Human UAT | Open (PU-07 / Human) |
| `A29` / `P01–P10` | PU-00, PU-05, PU-07, PU-12 | `P01` measured (`0.425–1.481 ms` p99); `P03`/`P05`/`P07` profiled in PU-05..PU-07; 7d/30d soak in PU-12 | `P01` PASS; `P02–P10` open |
