# Sprint 11 · Orbital Autopilot, Ballistic Lead & 3D Exterior / HUD Fidelity

Status: **IMPLEMENTED LOCALLY (`2b4da97`; Horizon Stage 3 · `ORBIT_HOLD` orbital stationkeeping & gravity surface impact safety, gravity-compensated assist, ballistic railgun lead + LOS angular-rate feedforward for high-speed intercepts, functional `[O]` HUD orbital frames & lead pipper, and 3D exterior hulls/planetoids/6-DOF RCS plumes/tow cable per [DECISIONS.md](DECISIONS.md) `ADR-015` & [HORIZON_ARCHITECTURE.md](HORIZON_ARCHITECTURE.md); human UAT / HOTAS / Astra contract review pending).**

## 1. Outcome & Scope
Close the remaining orbital flight, fast-target gunnery, and 3D cockpit/exterior fidelity gaps purely within authoritative Python + GDScript without changing the NDJSON wire schema or adding external dependencies:
- **Orbital Guidance & Planetoid Safety (`gravity.py`, `assist.py`, `fleet.py`, `shipos.py`, `helm.gd`):**
  1. Add `dominant_source()` and `orbital_summary()` in `flight_lab/gravity.py` computing circular orbital speed $v_{\text{circ}} = \sqrt{\mu / r}$, escape speed $v_{\text{esc}}$, radial/tangential speeds, specific orbital energy, and periapsis/apoapsis estimate $(r_p, r_a)$.
  2. Add `ORBIT_HOLD` (`J` key / ShipOS `orbit [body_id]` / `parse_phrase` `"circularize"`, `"hold orbit"`) to `ASSIST_MODES`: injects a circular orbital burn -> RCS trim -> zero-drive Keplerian coast around any `GravitySource`, faulting cleanly (`no_gravity_source`) in flat space (`mu == 0`).
  3. Feed `world.gravity_sources` into `FlightAssist.compute` for gravity feedforward compensation during `GOTO_TARGET` / `DOCK_ALIGN` / `KILL_VELOCITY` inside active SOIs while leaving flat-patch (`mu == 0`) trajectories bit-for-bit identical.
  4. Enforce physical body surface collision and proximity warning (`r <= src.radius_m` bounce/restitution + `"gravity_impact"` alert/hull hit; `r <= 1.25 * radius_m` `"gravity_proximity"` warning).
- **Ballistic Railgun Lead Solver (`policy.py`, `assist.py`):**
  1. Add 2-iteration ballistic intercept lead solve `ballistic_lead_position(motion, target_pos, target_vel, slug_speed=6000.0)` inside `flight_lab/policy.py`.
  2. Route `forward_boresight` and `ALIGN_TARGET` cleanly through `ballistic_lead_position` plus instantaneous line-of-sight angular-velocity feedforward (`target_omega_world` in `attitude_rate_cmd` / `attitude_torque_cmd`) when target telemetry is valid and non-lost so fast lateral intercepts (`> 100 m/s`) score direct railgun hits instead of lagging behind target velocity, while keeping stationary/slow encounters unchanged.
- **Functional `[O]` Orbital HUD Frames & Ballistic Lead Pipper (`cockpit/instruments.gd`):**
  1. Make `[O]` frame cycling (`TARGET_REL`, `SECTOR_INERTIAL`, `BODY_ORBIT`) drive live sight velocity markers, trajectory prediction integration (`16`-step symplectic Verlet arc in `BODY_ORBIT`), and orbital telemetry (`v_orb`, `v_circ`, `PE/AP` or `ESCAPE`).
  2. Render a live ballistic lead reticle and target-to-lead pipper tether for locked railgun targets.
- **3D Exterior Hulls, Gravity Bodies, 6-DOF RCS Plumes & Tow Cable (`cockpit/flight_view.gd`):**
  1. Render 3D `GravitySource` rocky spheres + SOI equatorial wire rings from `snapshot.gravity_sources` using angular-diameter horizon distance clamping (`<= 22,000 m`) so distant belt planetoids stay crisp out the canopy.
  2. Differentiate `_ship_rig` silhouettes cleanly by `hull_id` (`corvette_escort`, `heavy_tug`, `lab_courier`), add exterior subsystem damage tinting, replace single-box `_rcs_puff` with 6-DOF directional RCS jets (`_rcs_jets`), render a tension-colored 3D tow cable (`_tether_beam`) when `tether_state == "ATTACHED"` to a visible target, and upgrade railgun tracers (`_proj_meshes`) to omnidirectional sabot spheres so projectiles never inherit local ship rotation.

## 2. Acceptance Matrix

| Gate | Required Proof (`make flight-test` + `test_cockpit.gd` + full smoke suite) |
|---|---|
| `ORBIT_HOLD` & gravity safety | Ship stabilizes from off-circular offset into bound circular orbit (`eccentricity < 0.05`) around `ceres_rock` (`BODY_ORBIT`), faults `no_gravity_source` when `mu == 0`, warns/impacts safely at `r <= radius_m`, and preserves flat-patch parity. |
| Fast-target ballistic lead | Transverse moving target (`180 m/s` at `4.5 km`) is acquired, led by `ALIGN_TARGET` + `forward_boresight`, and struck directly by zero-gimbal railgun slug. |
| HUD `[O]` frames & 3D exterior | `test_cockpit.gd` verifies 3D planetoid nodes, hull-specific mesh variants (`corvette_escort` / `heavy_tug` / `lab_courier`), 6-DOF RCS plumes, 3D tow cable visibility on `ATTACHED`, `BODY_ORBIT` / `SECTOR_INERTIAL` HUD switching, and lead pipper cleanly with zero `SCRIPT ERROR`. |
| Regression & parity | All S1–S10 tests and native smoke harnesses (`flight`, `crew`, `scenario`, `expanse`, `bridge`, `sector`, `fleet` over Wire `v=3`) pass cleanly on committed SHA (`clean_worktree: true`). |
