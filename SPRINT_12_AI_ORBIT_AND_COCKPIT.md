# Sprint 12 · Autonomous NPC Tactics, Keplerian Contacts & Interactive Cockpit Controls

Status: **IMPLEMENTED LOCALLY (`b376e77`; Horizon Stage 4 · deterministic NPC tactical AI (`raider_expanse` & `escort_friendly`), `gravity_bound` Keplerian contact kinematics, `orbital_skirmish_01` orbital combat scenario, full interactive Cockpit target/cruise/service/contract/fleet controls (`Tab`, `,`/`.`, `F9`, `F10`, `EngineeringPanel`, `OpsPanel`), client-side CPA intercept HUD telemetry, and 3D berth collar + countermeasure flare visuals per [DECISIONS.md](DECISIONS.md) `ADR-016` & [HORIZON_ARCHITECTURE.md](HORIZON_ARCHITECTURE.md); human UAT / HOTAS / Astra contract review pending).**

## 1. Outcome & Scope
Close the remaining tactical simulation depth and cockpit interactivity gaps purely within authoritative Python + GDScript without changing the NDJSON wire schema or adding external dependencies:
- **Deterministic NPC Tactical AI & Keplerian Contacts (`flight_lab/ai.py`, `flight_lab/simulation.py`, `flight_lab/scenarios/schema.py`, `orbital_skirmish_01.json`):**
  1. Add `flight_lab/ai.py` (`step_npc_contact`) supporting manifest-declared `ai_profile` (`"raider_expanse"` and `"escort_friendly"`) with zero runtime LLM/randomness dependency:
     - `"raider_expanse"` couples thrust authority directly to `SubsystemSet` (`reactor`, `drive_a`, `drive_b`, `rcs_quad`), aligns `forward_world` toward target/maneuver vector, pursues or holds orbital standoff, jinks laterally when railgun projectiles close within intercept window, and deploys decoy countermeasures when threatened.
     - `"escort_friendly"` maintains escort station near its designated protected vessel/berth and fires automated defensive PD intercepts (`pd_turret` + `pd_ammo`) against incoming salvos.
  2. Support optional `gravity_bound: true` on scenario contacts inside `Simulation._step_environment`, integrating `(position_m, velocity_mps)` through `verlet_step` (`gravity.py`) and preserving `ai_profile`, `gravity_bound`, `cm_ammo`, `pd_ammo`, `ai_cm_cooldown`, `forward_world`, and `up_world` across `export_checkpoint` / `from_checkpoint`.
  3. Add validated `orbital_skirmish_01` scenario around `ceres_rock` (`corvette_escort`, `gravity_bound` orbiting hub `ceres_orbit_hub`, allied `escort_wingman`, and maneuvering `raider_corsair`) while keeping existing S1–S11 manifests deterministic and unchanged.
- **Full Interactive Cockpit Target, Cruise, Service, Contract & Fleet Controls (`cockpit/helm.gd`, `cockpit/ops_panel.gd`, `cockpit/engineering_panel.gd`):**
  1. Add `[Tab]` target cycling on Helm (`_selected_target_id`) across visible `hostile`, `ship`, `salvage`, `berth`, and `beacon_id` tracks, routing `[G]` (`GOTO_TARGET`), `[N]` (`ALIGN_TARGET`), and `[T]` (`tether`) to the active selection and keeping `OpsPanel` & `instruments.gd` synchronized.
  2. Add `[F9]` quick checkpoint (`sector_save`), `[F10]` fleet vessel switcher (`select_ship`), and `[,]`/`[.]` safe cruise rate stepping (`cruise_skip` `1x / 4x / 8x`).
  3. Fix `OpsPanel` auto-overwrite of `_selected_target`, add `CYCLE TGT`, `BERTH`, `CONTRACT`, `CRUISE`, and `SAVE CKPT` interactive controls to `OpsPanel`, and add `BERTH SERVICES` (`REFUEL`, `COOLANT`, `REPAIR`, `REARM`) interactive controls to `EngineeringPanel`.
- **Tactical HUD CPA Telemetry & 3D Berth / Countermeasure Visuals (`cockpit/instruments.gd`, `cockpit/flight_view.gd`):**
  1. Add top-right Selected Target Intercept & CPA box (`TGT`, `RNG`, `V_REL`, `CLS`, client-side `CPA` closest-approach distance and `t_cpa`) plus diamond lock reticle on `selected_target_id`.
  2. Orient `_berth` docking collar cleanly along berth `forward_world` with lit alignment rails, render decoy flare lights (`_cm_meshes`) from `snapshot.countermeasures`, and mark the locked 3D track.

## 2. Acceptance Matrix

| Gate | Required Proof (`make flight-test` + `test_cockpit.gd` + full smoke suite) |
|---|---|
| NPC AI & Keplerian contacts | `tests/test_ai_and_orbital_skirmish.py` proves `raider_expanse` subsystem-scaled maneuvering, slug evasion, CM decoy spoof, `escort_friendly` PD intercept, `gravity_bound` Verlet station orbit, checkpoint replay parity on `orbital_skirmish_01`, and schema validation. |
| Interactive cockpit & 3D visuals | `cockpit/tests/test_cockpit.gd` proves `OpsPanel` explicit target cycling without auto-overwrite, `EngineeringPanel` berth service signal emission, `Helm` target/cruise/ship routing, `instruments.gd` CPA HUD redraw, and `FlightView` `_cm_meshes` + oriented `_berth`. |
| Regression & parity gates | `make flight-test`, `test_cockpit.gd`, `flight-smoke`, `crew-smoke`, `scenario-smoke`, `expanse-smoke`, `bridge-smoke`, `sector-smoke`, and `fleet-smoke` all pass on clean committed `main`. |
| Deferred human/hardware/Astra gates | Human `orbital_skirmish_01` & interactive Cockpit UAT, live `--nl-endpoint` UAT, graphical `--approach`, physical HOTAS testing, and independent Astra contract review remain explicitly **NOT RUN / PENDING** in [TEST_EVIDENCE.md](TEST_EVIDENCE.md). |
