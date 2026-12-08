# Simulation & Wire Contract Addendum (`v=2` Active & Horizon `v=3` Compression)

Pairs with [SIM_CONTRACT.md](SIM_CONTRACT.md) (Sprint 1 frozen `v=1` baseline). Part 1 documents the exact **`v=2`** runtime implemented across Sprints 2–13 in [simulation.py](flight_lab/simulation.py), [fleet.py](flight_lab/fleet.py), [ai.py](flight_lab/ai.py), [wire.py](flight_lab/wire.py), [systems.py](flight_lab/systems.py), [stations.py](flight_lab/stations.py), [docking.py](flight_lab/docking.py), [sensors.py](flight_lab/sensors.py), [policy.py](flight_lab/policy.py), [gravity.py](flight_lab/gravity.py), [sector.py](flight_lab/sector.py), [nl_bridge.py](flight_lab/nl_bridge.py), and [hulls/schema.py](flight_lab/hulls/schema.py). Part 2 summarizes additive **`ADR-008..013`** extensions, and Part 3 documents **`VERSION_V3 = 3`** (`--wire-v3`) keyframe/delta wire compression & off-tick async `nl_bridge` (`ADR-014`), **`ADR-015`** orbital hold (`ORBIT_HOLD`), planetoid surface impact safety (`gravity_impact` / `gravity_proximity`), and ballistic railgun lead with LOS angular-rate feedforward (`ballistic_lead_position`), **`ADR-016`** deterministic NPC tactical AI (`raider_expanse` / `escort_friendly`) and `gravity_bound` Keplerian contact physics, plus **`ADR-017`** Hill differential-gravity orbital rendezvous (`g_rel`) and active decoy CM sensor spoofing.

---

## Part 1 · Active `v=2` Runtime Contract (`Sprints 2–5`)

### 1.1 Fixed `60 Hz` Tick Order (`Simulation.step`)
`flight_lab_01` continues running [engine.py](flight_lab/engine.py) (`v=1`) untouched. All other scenarios run [simulation.py](flight_lab/simulation.py) (`v=2`) at `DT = 1/60 s` (`HZ = 60`) in a single deterministic pass:
1. Advance `self.tick += 1`; update contact positions (`contacts[*].position_m += velocity_mps * DT`), update berth pose if attached, trigger scheduled scenario `faults` (`thermal_spike`, `hud_trip`), advance hostile cooldowns & active `salvos`, and refresh initial `self.tracks` via [sensors.py](flight_lab/sensors.py).
2. Arbitrate disconnects, backlog/wall expiry (`wall_expired`), authenticators (`auth`), seat management (`claim`, `release`, `switch_seat`, `handoff_offer`, `handoff_accept`), ShipOS parser actions (`parse_line`), and pilot/crew requests inside `StationManager.resolve(...)`.
3. Apply accepted discrete actions (`abort_assist`, `manual_input_takeover`, `assist`, `_apply_engineering`, `_apply_ops`, `dock_latch`, `undock`, `alert_ack`, `shipos_*`). Mutations affecting `breaker` (`sensors`), `bus_split`, `sensor_mode`, or `SILENT_COAST` immediately call `_refresh_tracks()`.
4. Step `CommandPolicy.step(...)` (`SILENT_COAST`, `DEFEND_POINT` PD intercept, `EVADE_INCOMING` RCS vector, `ENGAGE_AUTHORIZED` fire & target hit events) independently of Helm manual arming (`evade_rcs` applies to thrusters only when `pilot.armed` and `not docking.latched`).
5. Compute propulsion availability (`ShipSystems.available_limits(DT)`), resolve either `docked_latched` pose lock, `pilot.armed` flight (`FlightAssist` or manual inputs + `evade_rcs`), or cut/unarmed zero-thrust integration (`Motion.advance`), then debit propellant, thermal balance, and PD capacitor (`step_after_forces`).
6. Evaluate `DockingController.evaluate`, emit threshold transitions into `self.reasons`, and evaluate scenario `objective` (`beacon_dwell`, `rescue_hold`, `dock_or_abort`, `encounter_survive_or_neutralize`). Snapshot reads remain pure.

### 1.2 Coupled Systems & Propellant Laws ([systems.py](flight_lab/systems.py))
- **Dynamic mass (`kg`):** `mass_kg = dry_mass_kg + max(0.0, main_fuel_kg) + max(0.0, rcs_fuel_kg)` (`850 + 120 + 30 = 1000.0 kg` nominal). Δv estimate follows Tsiolkovsky: `main_ve * ln(mass_kg / (dry_mass_kg + rcs_fuel_kg))`.
- **Power bus (`reactor_max_mw = 10.0`):** `usable_mw = max(0.0, reactor_max_mw * reactor_cap - avionics_mw)` (`avionics_mw = 0.5`). Splits normalize across `VALID_BUS_KEYS = ("drive", "rcs", "coolant", "sensors", "pd")`.
- **Thermal model:** `t_warn_k = 650.0`, `t_trip_k = 850.0`, `t_reset_k = 550.0`. Cooling scales by `bus_coolant_mw` and `radiator_mode` (`BALANCED | DRIVE_PRIORITY | COOL_PURGE`). Exceeding `t_trip_k` latches `thermal_trip = True` until cooled below `t_reset_k` and explicitly reset (`breaker drive reset` / `bank <a|b> reset`).
- **Dual drive banks (`a`, `b`):** `VALID_BANK_STATES = {"NOMINAL", "DEGRADED", "TRIPPED", "ISOLATED"}`. Each contributes `0.5` rated thrust (`500 N` nominal; total `1,000 N`).

### 1.3 Wire `v=2` Framing & Message Schema ([wire.py](flight_lab/wire.py))
Shared NDJSON limits from `v=1` remain enforced (`MAX_LINE_BYTES = 16 KiB`, strict UTF-8 JSON object without duplicate keys, finite floats only, unknown/missing field rejection, `15`-tick / `250 ms` dead-man watchdog, stalled-reader drop).

- **Client requests (`ENVELOPE_FIELDS | V2_EXTRA_FIELDS[type]`):**
  - Core motion & authority: `claim(seat)`, `release(seat)`, `switch_seat(seat)`, `handoff_offer(seat, to_session)`, `handoff_accept(seat)`, `auth(token)`, `input(DEMAND)`, `arm(DEMAND)`, `cut()`.
  - Assist, docking & weapons: `assist(mode, target_id)` (`MANUAL | HOLD_ATTITUDE | KILL_VELOCITY | GOTO_TARGET | DOCK_ALIGN | FLIP_RETROGRADE | ALIGN_TARGET | ORBIT_HOLD`), `abort_assist()`, `dock_latch()`, `undock()`, `sas(enabled)`, `tether(action, target_id)`, `fire()`.
  - Station, bridge, sector & fleet: `shipos(line)`, `engineering(action, params)`, `ops(action, params)`, `eng_policy(policy)`, `chat(text)`, `phrase_draft(line)`, `phrase_confirm(draft_id, accept)`, `alert_ack(target)`, `cruise_skip(rate)`, `service(action, params)`, `select_berth(berth_id)`, `contract(contract_id)`, `sector_save()`, `select_ship(ship_id)`.
- **Public snapshot contract (`Simulation.snapshot()` / `snapshot_for(ship_id)`):**
  - Motion & frame: `v=2`, `epoch`, `tick`, `revision`, `sim_time_s`, `fixture`, `seed`, `ship_id`, `faction`, `fleet_ids`, `hull_id`, `position_m`, `velocity_mps`, `q` (`[w,x,y,z]`), `rate_rad_s`, `omega_body_rad_s`, `beacon_id`, `beacon_position_m`, `beacon_velocity_mps`, `range_m`, `closing_mps`, `speed_mps`, `dwell_ticks`.
  - Seats & propulsion: `mode`, `owner`, `seat_owners`, `enabled_seats`, `solo_mode`, `armed`, `neutral_ready`, `last_applied_seq`, `requested`, `available`, `delivered`, `delivered_n`, `rcs_requested`, `rcs_delivered_n`, `drive_s`, `rcs_s`, `reasons`, `physics_model`, `sas_enabled`, `accel_g`, `crew_stress`.
  - Systems (`systems.snapshot_dict()`): `hull_id`, `mass_kg`, `dry_mass_kg`, `main_fuel_kg`, `rcs_fuel_kg`, `remaining_dv_mps`, `reactor_cap`, `reactor_mw`, `reactor_health`, `bus_split`, `bus_drive_mw`, `bus_coolant_mw`, `bus_sensors_mw`, `bus_pd_mw`, `radiator_mode`, `radiator_deployed`, `radiator_health`, `heatsink_temp_k`, `heatsink_max_k`, `drive_temp_k`, `t_warn_k`, `t_trip_k`, `thermal_limit`, `thermal_trip`, `overdrive`, `hud_bus_online`, `sensors_online`, `pd_capacitor_mj`, `pd_ammo`, `cm_ammo`, `weapon_mount` (`FIXED_FORWARD`), `weapon_gimbal_deg` (`0.0`), `railgun_ammo`, `banks`, `subsystems`.
  - Assist, Docking, Sensors, Policy, Standby, Bridge & Sector: `assist_mode`, `plan_id`, `assist_phase`, `target_id`, `eta_s`, `est_fuel_kg`, `assist_fault`, `dock_state`, `berth_id`, `berth_position_m`, `dock_metrics`, `tether_state`, `tether_target_id`, `tether_tension_n`, `tether_max_n`, `sensor_mode`, `sensor_health`, `ir_signature_kw`, `tracks`, `salvos`, `projectiles`, `boresight_target_id`, `boresight_err_deg`, `boresight_aligned`, `countermeasures`, `policy`, `policy_target`, `policy_authorizer`, `policy_seat`, `policy_status`, `policy_shots`, `policy_intercepts`, `eng_policy`, `eng_policy_note`, `chat_log`, `draft_plan`, `draft_plans`, `cruise_rate`, `cruise_reason`, `active_service`, `active_contract_id`, `completed_contracts`, `contracts`, `alerts`, `finished`, `outcome`, `debrief`.
- **Per-peer private projection (`Server._view` & `hello`):** `hello` includes static scenario `gravity_sources` for client-side orbital prediction (`O`); `Server._view` adds `held_seats`, `role` (compatibility alias `"pilot"` when holding `"helm"`, `"observer"` otherwise), and per-session `acks`. All connected stations see identical public ship state on identical `revision`.

---

## Part 2 · Additive `ADR-008..012` Runtime Extensions & Horizon Runway

> **Backwards-compatibility rule:** `flight_lab_01` stays `v=1`; existing S2–S8 scenarios run additively on `v=2` (`VERSION_V2 = 2` in [wire.py](flight_lab/wire.py)) while preserving deterministic replay parity (`gravity_sources = []` keeps flat-patch integration bit-for-bit identical). Multi-ship PvP / browser / companion `v=3` protocol extensions remain staged for Horizon ([HORIZON_ARCHITECTURE.md](HORIZON_ARCHITECTURE.md)).

### 2.1 Rotational Inertia & Torch Kinematics (`ADR-008`)
- **State additions in `Motion`:** `angular_velocity_body` (`ω_b` in `rad/s`), `inertia_diag_kg_m2` (`[Ix, Iy, Iz]`), and derived instantaneous acceleration magnitude `accel_g = |a_world| / 9.80665`.
- **Rotation law (`dt = 1/60 s`):**
  - Given dimensionless pilot/assist rate demand `u_rot ∈ [-1,1]^3` and `sas_enabled`:
    - When `sas_enabled == True` and `|u_rot| < eps`, torque opposes `ω_b` smoothly up to `max_rcs_torque_nm` until stopped (`|ω_b| < 1e-4 rad/s`).
    - Otherwise target body rate `ω_target = u_rot * max_rate_rad_s` drives bounded PID torque `τ_cmd`, clamped by available `rcs_avail` and actual remaining `rcs_fuel_kg` via `dm_rot = (|τ_actual| / rcs_moment_arm_m) * dt / rcs_ve`.
    - Semi-implicit Euler update in body frame: `ω̇_b = I^{-1} (τ_actual - ω_b × (I ω_b))`, `ω_b' = ω_b + ω̇_b dt`, followed by exact unit-quaternion increment `q' = normalize(q ⊗ dq(ω_avg * dt))`.
- **Expanse Torch Scale (`hull` overrideable):** High-Isp torch hulls scale rated thrust (`0.5G–2.5G`, e.g., `10–25 kN` on `1,000 kg` or proportional for larger `hulls/*.json`) with tuned `main_ve` (`15,000–40,000 m/s`) for `20–150 km` brachistochrone legs without changing the fixed `60 Hz` authority loop.

### 2.2 Subsystems, Thermal Stealth & Tethers (`ADR-009`, `ADR-011`)
- **Symmetric subsystem table (player & trackable NPC hulls):** Replaces `hp` integer counters with named physical subsystems:
  - `drive_a`, `drive_b`, `reactor`, `radiators`, `sensors`, `pd_turret`, `rcs_quad` — each holding `health ∈ [0.0, 1.0]`, `status ∈ {NOMINAL, DEGRADED, OFFLINE, DESTROYED}`, `temp_k`, and `stress`.
  - Hull `mission_kill` evaluates true when `drive_a == DESTROYED and drive_b == DESTROYED` or `reactor == DESTROYED`; NPC surrender/disable ends active combat without an HP counter.
- **Retractable radiators & heat soak:** `radiator_deployed: bool`. Retracting lowers IR emission multiplier dramatically (enabling `SILENT_COAST` cold running) while routing rejected reactor/drive heat into `heatsink_temp_k` (capped by `heatsink_max_k`, triggering `heat_soak_trip` if not vented/deployed in time).
- **Physical tow/salvage tether:** `tether_request(target_id)` / `tether_release()` wires a finite-length elastic-damped constraint (`length_m`, `max_tension_n`) when inside capture envelope, transmitting tow force to both hulls and altering effective mass/torque during `rescue_01` recovery burns.

### 2.3 Wire Implementation & Replay Parity (`v=2` & Horizon `v=3`)
- **Shipped in `V2_EXTRA_FIELDS` (`wire.py`):** `sas(enabled)`, `tether(action, target_id)`, `eng_policy(policy)`, `chat(text)`, `phrase_draft(line)`, `phrase_confirm(draft_id, accept)`, `fire()`, `cruise_skip(rate)`, `service(action, params)`, `select_berth(berth_id)`, `contract(contract_id)`, `sector_save()`, `select_ship(ship_id)`, alongside `radiators` via `engineering(action, params)`, multi-ship `ShipActor` Fog-of-War snapshot/event filtering (`fleet.py`, `sensors.py`), continuous mid-burn checkpoint support (`export_checkpoint(continuous=True)`), and stdlib-only advisory translation (`nl_bridge.py`).
- **Horizon Wire `v=3` (`VERSION_V3 = 3`, `--wire-v3`, `ADR-014`):**
  - `hello` includes static scenario & hull catalog metadata ONCE (`keyframe_interval = 60`, `static_meta: {"scenario": ..., "ships": ...}` including `gravity_sources`, `berth_ids`, `fleet_ids`, `hull_id`, `dry_mass_kg`, thermal thresholds, hardpoints, and `physics_model`).
  - Periodic/urgent full states emit `"type": "snapshot"` with `"keyframe": true` (static keys stripped), while incremental states emit `"type": "snapshot_delta"` (`epoch`, `session`, `tick`, `revision`, `base_revision`, `ship_id`, `changed` recursive sparse diff with `"__del__"` removal sentinel).
  - `FlightServer` coalesces unsent `replaceable=True` packets strictly BEFORE resolving the committed baseline (`peer.last_sent_snap` or newest retained non-replaceable/partially-flushed outbound snapshot), resetting cleanly to a keyframe on `select_ship` or every `KEYFRAME_INTERVAL` frames.
- **Off-tick async local-LLM `nl_bridge` (`--nl-endpoint`, `--nl-model`):**
  - Opt-in `HttpJsonTranslator` (stdlib `urllib.request`, loopback-restricted by default) executes HTTP translation off the `60 Hz` loop cleanly and injects an internal `nl_result` command on the next tick boundary (`validate_translator_actions` + `build_plan_from_actions`). Because `nl_result` records into `server.jsonl`, `flight_lab.replay` and `check_playback` remain 100% deterministic without HTTP.
- **Remaining Horizon runway:** Browser/Android companion web/touch clients (`HORIZON_ARCHITECTURE.md`).
- **Replay parity guarantee:** Deterministic `v=2`/`v=3` logs (`hull_id`, `gravity_sources`, `cruise_skip`, `ships`, `defer_async_nl`) replay bit-for-bit across `flight_lab.replay` and `30/120 FPS` attached Godot clients identically to `v=1`.
