# Sprint 9 · Horizon Fleet, Fog-of-War & Continuous Save

Status: **IMPLEMENTED LOCALLY (Horizon Stage 1 · automated `flight-test`, `test_cockpit.gd`, and headless `make fleet-smoke` verified; human/HOTAS UAT & Astra review pending, per [DECISIONS.md](DECISIONS.md) `ADR-013` & [HORIZON_ARCHITECTURE.md](HORIZON_ARCHITECTURE.md)).**

## 1. Outcome & Scope
Execute Stage 1 of [HORIZON_ARCHITECTURE.md](HORIZON_ARCHITECTURE.md) cleanly on top of the verified `v=2` single-pass simulation without breaking any Sprint 1–8 benchmark or introducing external language/UI/model dependencies:
- **Multi-Ship Fleet Simulation (`flight_lab/fleet.py`, `flight_lab/simulation.py`):**
  Every player-crewed or hostile fleet ship in `"ships": [...]` instantiates the exact same `ShipActor` runtime (`Motion`/Velocity Verlet, `ShipSystems`, `SubsystemSet`, `StationManager` per-ship seat registry, `FlightAssist`, `DockingController`, `TetherController`, `SensorSuite`, `CommandPolicy`, `EngineeringStandby`, `SectorController`, fixed-forward 0°-gimbal railgun, and PD/countermeasures) — zero separate minigame physics.
- **Anti-Cheat Fog-of-War Filtering (`Simulation.snapshot_for`, `FlightServer._view`, `sensors.py`):**
  Clients receive **only** their currently selected ship's internal state (`main_fuel_kg`, `drive_temp_k`, `reactor_cap`, `banks`, `subsystems`, `seat_owners`, `chat_log`, `draft_plan`, private ShipOS replies) plus sensor-resolved `tracks` of other vessels (`LOST` hides live kinematics & subsystems; `COARSE` hides exact subsystems; retracted `SILENT_COAST` radiators genuinely blind opposing passive sensors).
- **Multi-Ship Hosting & Ship Binding (`select_ship`, `--ship`):**
  Single host serves multiple player-crewed ships (`fleet_coop_01` and `skirmish_pvp_01`) with per-ship independent dead-man watchdogs, shared `sequences` & `join_token` auth across seat switches, `--ship <ship_id>` launch/Godot flags, and 3D exterior tracked ship/salvo rendering (`flight_view.gd`).
- **Continuous Mid-Burn Checkpoints (`export_checkpoint(continuous=True)`):**
  Upgrade Sprint 8's dock/rest checkpoint so `"continuous_save": true` scenarios (or explicit `continuous=True`) serialize and cleanly resume full mid-burn multi-ship kinematics, propellant, thermal state, assist plans, projectiles/salvos, and sector contracts.
- **Stdlib-Only Advisory `nl_bridge` Adapter Boundary (`flight_lab/nl_bridge.py`):**
  Provide a zero-dependency typed translator boundary (`translate_intent(..., translator=None)`) feeding existing `phrase_draft` -> `draft_plan` preview -> explicit `[ENTER]`/`phrase_confirm` without allowing external models to touch ticks, auth, or ship truth.

## 2. Architecture & Build Order

### Step 1 · `ShipActor` Decomposition & Fleet Scenarios (`flight_lab/fleet.py`, `flight_lab/scenarios/schema.py`)
1. Wrap per-ship state & methods in `ShipActor` while keeping single-ship scenario manifests (`"ship": {...}`) 100% backwards-compatible via primary-ship delegation properties on `Simulation`.
2. Extend `validate_manifest` cleanly for `"ships": [...]` (unique `id`, `hull_id`, `faction`, `enabled_seats`, kinematics), `"continuous_save"`, and fleet objectives (`fleet_coop`, `fleet_skirmish`).
3. Keep `StationManager` `sequences` & `authenticated` shared across a `Simulation`'s ships so `select_ship` never replays a sequence number or bypasses `--join-token`.

### Step 2 · True Per-Ship Fog-of-War & Ballistics (`sensors.py`, `simulation.py`, `server.py`)
1. Fix `SensorSuite.update` so `"LOST"` tracks expose `"subsystems": None` and `"COARSE"` tracks expose `"subsystems": None` (only `"LOCKED"` exposes target subsystem telemetry).
2. Add `"select_ship": frozenset({"ship_id"})` to `V2_EXTRA_FIELDS` (`wire.py`) and `--ship <ship_id>` support in `host.py`, `launch.py`, `shipos.py` (`ship <id>`), and `cockpit/helm.gd`.
3. In `FlightServer`: filter outgoing snapshots through `snapshot_for(peer_ship)` (stripping internal `"fleet"` map over TCP), filter outgoing events so internal ship events (`shipos_reply`, `chat`, `engineering_change`, `policy_change`, etc.) only reach peers bound to that `ship_id` (plus `"visibility": "global"` match end), and track per-ship `ship_refresh_at` dead-man timers independently.

### Step 3 · Continuous Mid-Burn Save & Advisory `nl_bridge` (`flight_lab/nl_bridge.py`, `simulation.py`)
1. Preserve `export_checkpoint()` dock/rest rule by default on S8 `sector_01`, and add `export_checkpoint(continuous=True)` / `continuous_save` manifest flag preserving active assist, propellant, thermal states, subsystems, projectiles, salvos, countermeasures, and multi-ship state identically across `from_checkpoint`.
2. Add `flight_lab/nl_bridge.py` + optional ShipOS `ask <phrase>` hook compiling into `phrase_draft` (`draft_plan`) with schema validation rejecting unapproved/malformed translator actions before preview/confirmation.

### Step 4 · 3D Exterior Fleet Rendering, Scenarios & `make fleet-smoke`
1. Upgrade `flight_view.gd` to render a pool of distinct 3D ship silhouettes + salvos driven strictly by public `tracks` (hiding lost tracks), and update `instruments.gd` & `ops_map_3d.gd` for active `ship_id` / fleet IDs.
2. Add `fleet_coop_01.json` (`vanguard` `corvette_escort` + `mule_tug` `heavy_tug` coop vs `raider_corvette`) and `skirmish_pvp_01.json` (`rocinante` vs `opfor_corvette` symmetric fixed-railgun & stealth duel), unit tests (`tests/test_fleet.py`), and `make fleet-smoke` (`tools/fleet_smoke.py`) verifying 2-ship live Godot sessions + `30/120 FPS` replay parity.

## 3. Acceptance & Verification Matrix

| Gate | Required Proof (`make flight-test` + `make fleet-smoke`) |
|---|---|
| Single-ship regression parity | All 57 prior Python tests + S1–S8 smoke suites (`flight`, `crew`, `scenario`, `expanse`, `bridge`, `sector`) + `test_cockpit.gd` continue passing unchanged. |
| Fog-of-war anti-cheat isolation | Live TCP clients bound to `rocinante` vs `opfor_corvette` never receive opposing ship internals (`"fleet"`, fuel, temp, chat, `shipos_reply`, lost subsystems); `SILENT_COAST` radiator retraction genuinely drops opposing track to `lost: true`. |
| Fleet PvP & fixed-forward railgun | Opposing player ships running identical `ShipActor` simulation + per-ship independent dead-man timers engage with `ALIGN_TARGET` + fixed 0°-gimbal railguns -> subsystem damage -> `VICTORY_ALPHA` / `VICTORY_BETA`. |
| Continuous mid-burn checkpoint | Mid-burn checkpoint exported during active torch thrust/assist reloads via `from_checkpoint` and produces bit-for-bit identical trajectories vs uninterrupted run. |
| Advisory `nl_bridge` boundary | Custom/stubbed translator proposals validate strictly against allowed commands, populate `draft_plan`, reject unsafe/malformed outputs cleanly, and never execute without confirmation. |
| Native fleet smoke + parity | `make fleet-smoke` launches real Godot clients across two fleet ships (`fleet_coop_01` / `skirmish_pvp_01`) via `flight_lab.host --crew --join-token`, passing `flight_lab.replay` and `30/120 FPS` `check_playback`. |
