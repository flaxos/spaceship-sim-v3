# Sprint 10 · Horizon Wire `v=3`, Async `nl_bridge` Adapter & Fleet Audit Hardening

Status: **ACTIVE SPRINT (Horizon Stage 2 · Wire `v=3` static `hello` metadata & keyframe/delta compression, non-blocking opt-in local-LLM HTTP adapter for `nl_bridge`, standalone companion station layout polish, and independent Sprint 9 timing/authority/Fog-of-War audit fixes per [DECISIONS.md](DECISIONS.md) `ADR-014` & [HORIZON_ARCHITECTURE.md](HORIZON_ARCHITECTURE.md)).**

## 1. Outcome & Scope
Complete the pure-Python + GDScript Horizon engineering runway without adding external runtime dependencies, non-Godot UI stacks, or unauthenticated network listeners:
- **Sprint 9 Timing, Authority & Fog-of-War Hardening (`fleet.py`, `simulation.py`, `snapshot_buffer.gd`):**
  1. Close the Fog-of-War / sensor-blackout leak in `ShipActor.snapshot_dict`: when a primary tracked entity has `lost: True` (including non-ship hostile contacts or disabled sensors), `beacon_position_m`, `beacon_velocity_mps`, `range_m`, `speed_mps`, and `closing_mps` use the last-known track position (`ZERO` velocity) rather than leaking live contact ground truth.
  2. Fix symmetric ship-to-ship tow tethers (`mule_tug` <-> `vanguard` in `fleet_coop_01`): resolve mutual tether forces across `ShipActor` pairs synchronously before `step_dynamics` so both vessels accelerate under equal-and-opposite Newton-3rd-law forces, while preserving `tether.rest_length_m` and `sector.active_service` across continuous checkpoints.
  3. Unify single-ship and multi-ship `select_ship` / `shipos "ship <id>"` extraction in `Simulation._dispatch_commands` so `"ship <id>"` via ShipOS is never doubly queued on the same tick.
  4. Reset `SnapshotBuffer` pose history on `ship_id` or `cruise_rate` changes and scale interpolation playback time cleanly by `cruise_rate` so ship switches snap cleanly and `4x`/`8x` cruise displays remain synchronized.
- **Horizon Wire `v=3` Keyframe/Delta Streaming (`wire.py`, `server.py`, `local_link.gd`, `shipos_cli.py`):**
  1. Keep `v=1` (`flight_lab_01`) and `v=2` (`S2–S9` direct tests/tooling) 100% intact while adding strict `VERSION_V3 = 3` (`--wire-v3`).
  2. Emit static scenario & ship-catalog metadata once in `v=3` `hello` (`gravity_sources`, `berth_ids`, `fleet_meta`, `contracts_meta`, `keyframe_interval`) instead of repeating constant arrays at `20 Hz`.
  3. Stream `"snapshot_delta"` sparse diffs between `"snapshot"` keyframes (`"keyframe": true`) with committed-baseline coalescing in `FlightServer` so dropping an unsent `replaceable=True` frame under TCP backpressure never corrupts a peer's delta baseline; emit keyframe resets cleanly on connect, periodic interval, or `select_ship`. Record exact wire byte compression metrics in `--stats`.
- **Non-Blocking Opt-In Local-LLM `nl_bridge` Adapter (`nl_bridge.py`, `server.py`, `host.py`, `shipos_cli.py`, `shipos_panel.gd`):**
  1. Implement stdlib `urllib.request` `HttpJsonTranslator` supporting local Ollama (`/api/chat`) and OpenAI-compatible (`/v1/chat/completions`) endpoints (disabled by default; loopback-restricted unless `--allow-remote-nl` is explicitly supplied).
  2. Execute HTTP translation asynchronously off the `60 Hz` tick loop in `FlightServer` so slow LLM responses (`> 250 ms`) cause zero tick debt or dead-man drops, injecting validated advisory proposals back on the next tick boundary cleanly so `flight_lab.replay` remains 100% deterministic and offline.
  3. Add `--ship <ship_id>` and `v=3` delta reconstruction support to `flight_lab.shipos_cli` (and print `--ship` in `host.py`).
- **Companion Station Layout & Full Co-op Smoke (`helm.gd`, `fleet_smoke.py`):**
  1. Center/fit standalone `--station engineering` and `--station ops` panels neatly on narrow/companion viewports without altering desktop `--station helm` overlay coordinates.
  2. Expand `make fleet-smoke` (`tools/fleet_smoke.py`) to verify **both** `skirmish_pvp_01` and cooperative 2-ship `fleet_coop_01` (with continuous checkpoint + live `--wire-v3` keyframe/delta parity and compression metrics).

## 2. Acceptance Matrix

| Gate | Required Proof (`make flight-test` + `test_cockpit.gd` + `make fleet-smoke`) |
|---|---|
| Audit & physics hardening | `LOST` hostile contact does not leak ground-truth `beacon_*`/`range_m`/`speed_mps`; ship-to-ship tow tether accelerates towed `ShipActor` symmetrically; `shipos "ship <id>"` single-tick dispatch & `SnapshotBuffer` ship/cruise transitions pass tests. |
| Wire `v=3` lossless parity | Reconstructed client snapshots across keyframes, `snapshot_delta`, `replaceable=True` backpressure coalescing, `select_ship` swaps, and reconnect match full snapshots bit-for-bit while achieving measurable wire byte savings; `v=1` and `v=2` paths stay unchanged. |
| Non-blocking `nl_bridge` HTTP | Live server stays under tick budget while mock local-LLM HTTP endpoint sleeps `150 ms`; unsafe LLM proposals fail `validate_translator_actions`; valid proposals populate `draft_plan`, execute only on `phrase_confirm`, and replay identically via `flight_lab.replay` without HTTP. |
| Native `fleet_coop_01` + `v=3` | `make fleet-smoke` runs `fleet_skirmish` and `fleet_coop` cleanly on live Godot clients using `--wire-v3`, logging wire compression savings and `30/120 FPS` replay parity, plus all S1–S9 regression suites green. |
