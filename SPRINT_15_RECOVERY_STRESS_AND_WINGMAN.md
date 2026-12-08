# Sprint 15 · Underway Field Damage Recovery, Expanse G-LOC Physiology, Flip-Margin HUD & Wingman Orders

Status: **AUTOMATED & HEADLESS NATIVE SUITES PASS ON `d8b9caf` — HUMAN UAT, HOTAS & INDEPENDENT ASTRA REVIEW PENDING (`Horizon Stage 7`; underway Engineering `field_patch` recovery up to `0.75` cap on non-destroyed subsystems, Expanse high-G `crew_stress` warning + `g_loc` sustained overdrive drive cap, opt-in unclaimed same-faction `wingman` standing orders yielding immediately on human claim, manual Brachistochrone stopping/flip-margin HUD estimator, and 3D PD/railgun muzzle flash feedback per [DECISIONS.md](DECISIONS.md) `ADR-019` & [HORIZON_ARCHITECTURE.md](HORIZON_ARCHITECTURE.md)).**

## 1. Outcome & Scope
Turn already-tracked simulation telemetry (`SubsystemNode.restore()`, `crew_stress`, `main_max_n`, multi-ship `fleet_ids`) into active crew stakes, solo fleet usability, and readable manual flight cues cleanly inside Python + GDScript without breaking Wire `v=1`/`v=2`/`v=3` or adding external dependencies:
- **Underway Engineering Field Patch (`subsystems.py`, `systems.py`, `fleet.py`, `shipos.py`, `nl_bridge.py`):**
  1. Wire `engineering` action `"field_patch"` (`params: {"target": <subsystem_key>}`) via `EngineeringPanel`, ShipOS `patch <subsystem>`, and `nl_bridge` phrase/LLM actions.
  2. Denies `DESTROYED` (`health <= 0.0` -> `"subsystem_destroyed"`, still requiring shipyard dock `repair`) or healthy (`status == "NOMINAL" and health >= 0.75` -> `"subsystem_already_nominal"`) targets.
  3. Runs deterministically for `90` ticks (`1.5 s`, recorded in `systems.active_patch` & persisted in checkpoints), restoring damaged node health up to `0.75`, calling `SubsystemNode.restore()`, and syncing coupled system limits (`sensors.health`, `radiator_health`, `rcs_health`, `reactor_health`, `hud_bus_online`, non-overheated drive bank).
- **Expanse High-G Crew Stress & G-LOC Envelope (`systems.py`, `fleet.py`, `cockpit/instruments.gd`):**
  1. Emit `"g_stress_high"` alert (`>= 0.75`) and enforce deterministic `g_loc_active` (`crew_stress >= 0.99` latching `drive_avail` cap `0.25` with `"g_loc"` reason + `"CRITICAL"` alert until `crew_stress <= 0.65`) inside `ShipSystems`, preserving `crew_stress` and `g_loc_active` in checkpoints.
  2. Display live `STRESS` meter in `_drive_panel` and peripheral G-LOC tunnel vignette in `cockpit/instruments.gd` when `crew_stress >= 0.75` or `g_loc_active`.
- **Opt-In Same-Faction Wingman Standing Orders (`fleet.py`, `simulation.py`, `shipos.py`, `ops_panel.gd`):**
  1. Add `ops` action `"fleet_order"` (`params: {"ship_id": <allied_id>, "order": "ESCORT"|"DOCK"|"MANUAL", "target_id": optional}`) and ShipOS `wingman <ship_id> <escort|dock|manual> [target]`.
  2. Enforces strict same-faction authorization (`wrong_faction`) and only drives unowned allied `ShipActor`s (`pilot.owner is None`, `fleet_order != "MANUAL"`) through their own `ShipSystems` / `Motion` rules, yielding automatically (`fleet_order_yielded`) whenever any human claims `helm`.
- **Manual Brachistochrone Turn-Over HUD & 3D Combat Flash (`wire.py`, `instruments.gd`, `flight_view.gd`, `helm.gd`):**
  1. Expose `main_max_n` cleanly inside `ShipSystems.snapshot_dict()` and `V3_STATIC_SHIP_KEYS` (`hello` static metadata only).
  2. Compute client-side closing braking distance `d_stop` and `"FLIP & BRAKE"` margin readout in `cockpit/instruments.gd` during high-speed closing manual approaches (`closing_mps > 2.0`), plus transient 3D muzzle/PD flash cone (`_fx_beam`) in `cockpit/flight_view.gd` on weapon/PD events.

## 2. Acceptance Matrix

| Gate | Required Proof (`make flight-test` + `test_cockpit.gd` + full smoke suite) |
|---|---|
| Field damage patch | `tests/test_recovery_stress_and_wingman.py` proves `field_patch` requires `engineering` seat, denies `DESTROYED`/`NOMINAL`, completes in `90` ticks up to `0.75`, restores `sensors`/`hud_bus`/`radiators`/`rcs`/`banks`, preserves dock `repair` exclusivity for `1.0`/`DESTROYED`, and replays identically across checkpoints. |
| G-stress & G-LOC envelope | `tests/test_recovery_stress_and_wingman.py` proves sustained high-G above `max_safe_g` triggers `g_stress_high`, latches `g_loc_active` (`drive_avail <= 0.25`, `"g_loc"` reason), and recovers cleanly once `crew_stress <= 0.65`. |
| Allied wingman orders | `tests/test_recovery_stress_and_wingman.py` proves `fleet_order` validates same-faction `ops`, drives unowned allied `mule_tug` to escort `vanguard` or align berth under normal fuel/physics laws, denies cross-faction PvP targetting, and yields cleanly when a human claims `helm`. |
| Cockpit HUD/panels & regression | `cockpit/tests/test_cockpit.gd` verifies `EngineeringPanel` field-patch buttons/countdown, `OpsPanel` wingman order controls, `instruments.gd` `G-STRESS`/G-LOC vignette & `BRK` flip margin display, and `FlightView` transient weapon flash; S1–S14 unit tests and all 7 native smoke suites pass on clean committed `main`. |
