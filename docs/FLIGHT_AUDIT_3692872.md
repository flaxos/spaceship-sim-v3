# Spaceship Sim V3 · Flight Dynamics, Burn Envelopes & Navigation Clarity Audit (`3692872`)

- **Audit baseline:** Clean `main` at `369287297a1ee1e3fafedc701f84976a08a2c252` (`3692872`)
- **Remediation status:** **ALL P0 (`F1.1`–`F1.5`), P1 (`F2.1`–`F4.2`), and P2 (`F4.3`) findings are resolved, clean-commit verified, and merged into `main` (`8b6eb59`)** with `flight_lab/universe/propulsion.py` untouched: P0 on `c6fdd8b` (`PR #53`), P1 Slice 1 (`F2.1`–`F2.3` Crew Envelope & Burn Caps) on `a1c4ace` (`PR #54`), P1 Slice 2 (`F3.1`–`F3.4` Frame & Helm Truth + Destination `SOI_ENTRY`) on `e3440b1` (`PR #55`), P1 Slice 3 (`F4.1`–`F4.2` Course Accuracy, Dynamic ETA, Pre-Dock Corridor Logging & Berth Occupancy) on `8a76511` (`PR #56`), and P2 (`F4.3` Contact Visibility & FoW-Preserving Taxonomy + live RTX 3060 `Vulkan Forward+` & Chromium pixel proof) on `99149aa` (`PR #57`; see `TEST_EVIDENCE.md` and `DECISIONS.md` `ADR-097`). Baseline `3692872` diagnostic observations below are preserved verbatim for historical traceability; only non-CI gates (physical Dual-VKB hardware, human play UAT sign-off, and independent Astra review) remain open.
- **Recovered diagnostic archive:** `~/Documents/Spaceship-V3-Astra-flight-audit-3692872.tar.gz` (`tests.log`, `stall.log`, `earth.log`, `local.log`, `extras.log`, `native.log`, `probe.log` + disposable probe scripts)
- **Scope:** Audit & roadmap prioritization only — **no flight-code patches, no drive-spec rebalancing, no worktree changes, no real save edits, no merges/pushes.** Existing `arrival-review` and `cockpit-review` worktrees were left untouched.
- **Document discipline:** **Observed results** (verified runs on `3692872`), **Accepted decisions** (existing ADRs), and **Proposed designs / regression checks** are explicitly separated below.

---

## 0. Verification Ledger & Baseline Separation (`3692872`)

Per `AGENTS.md`, automated baseline tests, diagnostic probes, headless client checks, live browser runs, graphical GPU runs, hardware trials, and human UAT are recorded in separate rows. **Baseline tests passing does not negate diagnostic failures; snapshot ingestion is not rendered visual proof.**

| Layer | Commit | Scope / Command | Outcome | Notes / Separation |
|---|---|---|---|---|
| **Automated baseline (existing focused Python suite)** | `3692872` | `tests.log`: `test_pu02` (4), `test_pu05` (5), `test_pu06` (3), `test_pu19` (2), `test_s46` (5), `test_s19` (2), `test_replay` (1) | **PASS (`22/22` in `19.029 s`)** | Carried forward verbatim from baseline `tests.log`. Separate from diagnostic probes below. |
| **Diagnostic Python probes (recovered + bounded follow-ups)** | `3692872` | Recovered `stall.log`, `earth.log`, `local.log`, `extras.log`, `probe.log` + bounded subprocess stall sweep, hash-only reserve check, Sol `1800 s` coarse-step overshoot, `LOW_G`/assist G checks, `SOI_ENTRY` milestone probe, flip/mid-turn/brake/pre-dock-snap & FoW trace | **DEFECTS REPRODUCED** | Temporary scratch DBs only; zero real save or repo edits. |
| **Native Godot headless integration checks** | `3692872` | Recovered `native.log` (`PuClient` `t=0/60`) + headless Godot `4.4.1` against real `PuClient`, `FlightView`, `Instruments`, `CicTacticalScene3D` (`snap0`/`snap60`, camera frustum, exact-aft `_project`, selected-ship `velocity_mps`) | **DEFECTS REPRODUCED** | Proves client ingestion, 3D rig/frustum geometry, and HUD math; **not** rendered GPU pixel proof. |
| **Browser / Web Cockpit integration checks** | `3692872` | Node VM (`web_cockpit/js/pages/universe.js` `LOCAL` & `SOL` at `t=0/60`) + live headless Chromium (`1440×900`) against temp loopback `PersistentApiGateway` (`/universe`, `hesper_01`, `meridian_02`, `kestrel_03`) + visual inspection of `universe_local_t0.png` | **DEFECT REPRODUCED (`0` console errors)** | Confirms `meridian_02` is in Python `bridge_view.nearby_ships` (`160.0 m`) and `#puShipSelect`, but `0` reads/renders on canvas or bridge DOM. |
| **Live GPU (`Vulkan Forward+`) graphical visual check** | `3692872` | Godot 3D Bridge (aft/turned/`ORBIT_EXTERIOR` at `t=0` and `t=60`), 3D CIC `[\]` holotable, HUD marker stacking | **NOT RUN** | Required before closing contact-visibility / HUD visual fixes. |
| **Physical Dual-VKB / pit hardware** | `3692872` | — | **NOT RUN** | Outside this audit pass. |
| **Human flight / UAT play** | `3692872` | — | **NOT RUN** | Required before accepting crew-envelope feel or HUD clarity changes. |

---

## Summary Finding Matrix (Prioritised)

| ID | Pri | Finding | Baseline Status (`3692872`) | Resolution (Merged to `main`) | Exact Source Reference(s) |
|---|---|---|---|---|---|
| **F1.1** | **P0** | `0.5 ms` burn-boundary infinite spin loop (`1 µs < rem <= 1 ms` dead zone) | **REPRODUCED** | **CLOSED** (`c6fdd8b`, PR `#53`) | `flight_lab/universe/autonomy.py:639, 716-718, 825-827, 916, 1410-1412` |
| **F1.2** | **P0** | Missing monotonic-progress invariant across burn executors & 6-decimal reload rounding drift | **SOURCE-ONLY** | **CLOSED** (`c6fdd8b`, PR `#53`) | `flight_lab/universe/autonomy.py:102, 639, 1549, 1888, 2105, 2564, 2741` |
| **F1.3** | **P0** | `approve_plan` approves plans infeasible under approved reserve (`37 kg` fuel / `35 kg` reserve -> held at `34.995786 kg`, stranded at `1,035.9 m/s`) | **REPRODUCED** | **CLOSED** (`c6fdd8b`, PR `#53`) | `flight_lab/universe/autonomy.py:466-483, 699, 1540` |
| **F1.4** | **P0** | Hash-only approval silently drops plot-specific `min_fuel_reserve_kg` | **REPRODUCED** | **CLOSED** (`c6fdd8b`, PR `#53`) | `flight_lab/universe/planner.py:182-234`; `autonomy.py:367, 466`; `cockpit/pu_client.gd:1392-1399`; `web_cockpit/js/pages/universe.js:2489-2495` |
| **F1.5** | **P0** | Executor checks reserve only *after* burning and omits inner-loop `max_propellant_kg` checks -> large coarse-step overshoots (`3.3×` local cap; `-5.67 kg` reserve & `+5.57 kg` prop cap in one `1800 s` Sol chunk) | **REPRODUCED** | **CLOSED** (`c6fdd8b`, PR `#53`) | `flight_lab/universe/autonomy.py:696-699, 1489-1545, 1822-1878, 2014-2081, 2191-2249, 2683-2735` |
| **F2.1** | **P1** | Cross-body `RENDEZVOUS` burns at uncapped `f_max` (`2.500 G` peak, `2.273 G` avg, `145.8°` turns) on `BALANCED` (`0.3 G`) and `LOW_G` (`0.1 G`) | **REPRODUCED** | **CLOSED** (`a1c4ace`, PR `#54`) | `flight_lab/universe/brachistochrone.py:608`; `autonomy.py:2922, 2961, 3018, 3086, 2014` |
| **F2.2** | **P1** | `brachistochrone_brake` (`1.0 G` floor + `1.8×`) and `brachistochrone_accel` (`0.5 G` floor + `1.35×`) override low-G plans | **REPRODUCED** | **CLOSED** (`a1c4ace`, PR `#54`) | `flight_lab/universe/autonomy.py:1470, 1683-1684` |
| **F2.3** | **P1** | Ballistic `INTRA_SOI`/`INTERPLANETARY` profiles and `local_assist` bypass crew G envelopes (`1.75 G` `FUEL_SAVER`, `1.38 G` `KILL_VELOCITY`, `1.90 G` `DOCK_ALIGN`); PU `engineering.py` has zero crew-G stress model | **REPRODUCED** | **CLOSED** (`a1c4ace`, PR `#54`) | `flight_lab/universe/planner.py:516-522`; `interplanetary.py:628-634`; `local_assist.py:259, 338`; `engineering.py` (absent vs `flight_lab/systems.py:84-88, 253, 324-335`) |
| **F3.1** | **P1** | Four velocity frames conflated across `bridge_view`, `local_assist`, `pu_client`, and `instruments` (rotating-berth `3.20 m/s` fight, `80 m` `50 km` split zone, `>50 km` station `+66%` closing error, `>50 km` selected-ship stale-berth speed, `pu_client` ignoring selected ship & breaking `[O]` `orbit_frame`) | **REPRODUCED** | **CLOSED** (`e3440b1`, PR `#55`) | `flight_lab/universe/bridge_view.py:237, 253-254, 327-337`; `local_assist.py:44, 236-249`; `cockpit/pu_client.gd:959-963, 1073-1082`; `cockpit/instruments.gd:974-990` |
| **F3.2** | **P1** | Fake `1.875 G` (`delivered = 0.75`) autopilot thrust readout + `nav_guidance` key mismatches (`stop_distance_m` vs `d_stop_m`, missing `retro_err_deg`/`brake_state`) + low-speed lock/marker threshold split (`0.001` / `0.05` / `0.12` / `0.25` / `1.0` / `1.5 m/s`) | **REPRODUCED** | **CLOSED** (`e3440b1`, PR `#55`) | `flight_lab/universe/bridge_view.py:346-356, 401-409`; `cockpit/instruments.gd:991-1003, 1295-1393, 2649-2653`; `flight_lab/nav_guidance.py:147-217` |
| **F3.3** | **P1** | Exact-aft HUD marker discontinuity (`0°` / `0.4°` pinned bottom -> `0.7°` snaps `420 px` to top edge) | **REPRODUCED** | **CLOSED** (`e3440b1`, PR `#55`) | `cockpit/instruments.gd:2409-2423` |
| **F3.4** | **P1** | `SOI_ENTRY` milestone fires on *departure* (`soi_entered:sol` `2.00 AU` from Earth) and fires outside Earth's Laplace SOI (`1,119.58 Mm` vs `924.65 Mm` Laplace / `1,471.55 Mm` Hill); unconditional/premature capture reparents in `autonomy.py` | **REPRODUCED** (milestone) + **SOURCE-ONLY** (`autonomy.py:2587, 2832`) | **CLOSED** (`e3440b1`, PR `#55`) | `flight_lab/universe/ceres_world.py:1307-1313`; `autonomy.py:1583, 2587, 2832`; `astrodynamics.py` |
| **F4.1** | **P1** | Conservative ETA padding (`250.2 s` on Ceres + static `absence_summary.eta_s`) masks genuine zero-g polyline prediction errors (`6.18–6.81 km` at Ceres flip/brake; `1.17M km` at Earth flip; `157.4 km` final sample on low-g NTR) | **REPRODUCED** | **CLOSED** (`8a76511`, PR `#56`) | `flight_lab/universe/brachistochrone.py:167-189, 598, 619`; `autonomy.py:1434-1439, 1641-1655, 3129` |
| **F4.2** | **P1** | Planner defaults to occupied `ports[0]` (`berth_alpha`, occupied by `kestrel_03`) without checking occupancy -> flies to `6.7 cm` before `HOLDING dock_rejected:berth_occupied` | **REPRODUCED** | **CLOSED** (`8a76511`, PR `#56`) | `flight_lab/universe/autonomy.py:362-363`; `brachistochrone.py:248-249`; `ceres_world.py:65` |
| **F4.3** | **P2** | Missing ships in rendered views: Web `/universe` (`0` reads of `nearby_ships`) & Godot 2D Orbital Map never render `nearby_ships`; Godot 3D Bridge renders rig behind camera & station-occluded at `t=0` (`180°` aft) with aft marker stacking; `wire_v4` silently truncates `nearby_ships`; live GPU 3D visual check still open | **REPRODUCED** (Web/Chromium + headless Godot 3D/CIC), **SOURCE-ONLY** (Godot 2D map, `wire_v4` truncation), **STILL UNKNOWN** (live Vulkan GPU 3D visual appearance) | **CLOSED** (`99149aa`, PR `#57` + live GPU visual proof) | `flight_lab/universe/bridge_view.py:288-325`; `wire_v4.py:202-203, 218`; `web_cockpit/js/pages/universe.js:886-1370`; `cockpit/orbital_transfer_panel.gd:415-694`; `cockpit/flight_view.gd:1434-1500`; `cockpit/cic_tactical_scene_3d.gd:1055, 1773` |

---

## 1. Clock Stall & Reserve Correctness (P0 — Implement First)

### F1.1 · `0.5 ms` Burn-Boundary Infinite Spin Loop — **REPRODUCED**
- **Root cause (`flight_lab/universe/autonomy.py`):**
  1. `advance_ship_to` loops `while node.epoch_ns < target_epoch_ns:` (`:639`).
  2. It computes `rem_stage_s = max(0.0, stage.duration_s - mp.progress.stage_elapsed_s)` (`:716`) and `step_end_ns = min(target_epoch_ns, node.epoch_ns + max(1, rem_stage_ns))` (`:718`).
  3. For `brachistochrone_accel`, it calls `_execute_brachistochrone_accel_chunk` (`:825-827`).
  4. Inside `_execute_brachistochrone_accel_chunk`, lines `:1410-1412` compute `t1_rem = max(0.0, stage.duration_s - mp.progress.stage_elapsed_s)` and immediately `if t1_rem <= 1e-3: break` **without advancing `node.epoch_ns` or `mp.progress.stage_elapsed_s`**.
  5. Back in `advance_ship_to`, stage completion only triggers when `mp.progress.stage_elapsed_s >= stage.duration_s - 1e-6` (`:916`).
  6. **Dead zone:** Whenever `1e-6 s < rem_stage_s <= 1e-3 s` (`1 µs < rem <= 1 ms`), neither branch makes progress and `advance_ship_to` (and `advance_universe_step`, `:1295`) spins forever, hanging the server clock. At `60 Hz` (`16.67 ms` ticks), any Brachistochrone leg has a ~6% chance per accel stage of landing directly in the dead zone.
- **Observed reproduction (recovered `stall.log` + bounded `1.5 s` subprocess sweep, never hanging harness):**
  - `offset = 2.0000 ms` (`2,000,000 ns`, `before_ns=419896923294`, `end_ns=419898923294`): **PROGRESSED** (`after_ns=420898923294`, `seq=2`)
  - `offset = 1.0000 ms` (`1,000,000 ns`, `rem_s=0.001000000018`): **PROGRESSED** (`after_ns=420898923294`, `seq=2`)
  - `offset = 0.5000 ms` (`500,000 ns`, `before_ns=419898423294`): **STALLED** (timed out at `1.5 s`, terminated cleanly; matches `stall.log` timeout inside `autonomy.py:683`)
  - `offset = 0.0100 ms` (`10,000 ns`): **STALLED** (timed out at `1.5 s`, terminated cleanly)
  - `offset = 0.0005 ms` (`500 ns`): **PROGRESSED** (`seq=2`, cleared by `<= 1e-6` completion guard)
- **Proposed regression test:** Run bounded-timeout (`<= 2 s` worker or step-iteration counter ceiling) stepping across a Brachistochrone `BURN` boundary at offsets `[2.0 ms, 1.0 ms, 0.99 ms, 0.5 ms, 0.01 ms, 0.001 ms, 0.0005 ms]` plus randomized 60 Hz cadence ticks; assert every step advances `node.epoch_ns` or stage `sequence` or transitions `mp.status` within bounded iterations and completes the flip transition without hanging.

### F1.2 · Missing Monotonic-Progress Invariant Across All Burn Boundaries & Save-Rounding Drift — **SOURCE-ONLY**
- **Root cause (`flight_lab/universe/autonomy.py`):**
  - `advance_ship_to` (`:639`) has no post-iteration progress invariant asserting that at least one of `(node.epoch_ns, mp.progress.sequence, mp.status, mp.progress.stage_elapsed_s)` strictly advanced across every executor (`_execute_brachistochrone_accel_chunk`, `_execute_brachistochrone_brake_chunk` `:1549`, `_execute_finite_burn_chunk` `:1888`, `_execute_rendezvous_chunk` `:2105`, `_execute_dynamic_capture_chunk` `:2564`, `_execute_interplanetary_rendezvous_chunk` `:2741`).
  - `PlanProgress.to_dict()` (`:94-105`, specifically `:102`) rounds `stage_elapsed_s` to 6 decimal places (`1 µs`) on SQLite persistence, which can nudge a boundary residual across a microsecond guard on save/reload.
- **Proposed regression test:** Parameterized boundary sweep (offsets `5 ms`, `1 ms`, `0.5 ms`, `1 µs`, `100 ns`, `0 ns`) + mid-boundary SQLite checkpoint/reload across *every* stage kind (`ALIGN`, `COAST`, `BURN` finite, `BURN` brachistochrone accel & brake, `INSERT`, `RENDEZVOUS` intra-SOI & interplanetary, `DOCK`), asserting monotonic epoch/stage/status progress on every iteration and zero infinite loops.

### F1.3 · Approval of Reserve-Infeasible Plans & Reserve Floor Breach (`37 kg` / `35 kg` -> `34.995786 kg`) — **REPRODUCED**
- **Root cause (`flight_lab/universe/autonomy.py`):**
  - `approve_plan` (`:466-483`) validates only that `min_res >= 0.0` and `max_prop > 0.0`. It never checks whether `node.engineering.main_fuel_kg - min_res >= mp.candidate.estimated_propellant_kg` or whether `max_prop >= mp.candidate.estimated_propellant_kg` (or even `main_fuel_kg > min_res`).
  - During execution, the outer check (`:699`) only guards entry into a stage, and the inner check (`:1540`) triggers only *after* `advance_engineering_interval` has already debited propellant.
- **Observed reproduction (`local.log:131-139` + Probe 1B `[37kg/35kg]`):**
  - Ship mass `6,467.0 kg` (`2,000 kg` cargo), `main_fuel_kg = 37.0 kg`. Plotted under default `30.0 kg` reserve (`BALANCED`, `estimated_propellant_kg = 4.981934 kg`, leaving `32.018 kg`).
  - Approved with `min_fuel_reserve_kg = 35.0` (only `2.0 kg` usable fuel — `2.98 kg` short of completing the plan!).
  - `approve_plan` returned `ok=True`. Ship accelerated to `1,035.92 m/s`, then emitted `plan_held_reserve_limit` at `t = 320.0 s` (`360.0 s` step) with `main_fuel_kg = 34.995786 kg` — **violating the `35.0 kg` floor by `0.004214 kg`** (`consumed = 2.004214 kg`) and stranding the ship mid-transfer with zero braking margin above reserve.
- **Proposed regression test:** With `37.0 kg` fuel and a `4.98 kg` plotted plan, attempt `approve_plan(..., min_fuel_reserve_kg=35.0)`: assert approval is **rejected** (`ok=False`, explicit reason e.g. `insufficient_fuel_for_reserve` / `exceeds_approved_propellant`) without starting the plan or stranding the ship. Separately, when a feasible plan unexpectedly approaches its approved reserve mid-flight (e.g., perturbations/mass change), assert execution clamps the burn step cleanly so `main_fuel_kg >= min_fuel_reserve_kg` (within float epsilon `<= 1e-9 kg`) and never crosses below `35.0 kg`.

### F1.4 · Hash-Only Approval Drops Plot-Specific `min_fuel_reserve_kg` — **REPRODUCED**
- **Root cause:**
  - `request_transfer_plans` (`autonomy.py:367`) passes the caller's `min_fuel_reserve_kg` into planning only to filter feasibility (`planner.py:309, 339, 356`).
  - `PlanCandidate` (`planner.py:182-234`) does **not** store `min_fuel_reserve_kg` as a field and does **not** include it in `candidate_hash` (`planner.py:217-233`).
  - `approve_plan` (`autonomy.py:466`) resolves `raw_min_res = approval.get("min_fuel_reserve_kg", orders.get("min_fuel_reserve_kg", 30.0))`.
  - Both Godot (`cockpit/pu_client.gd:1392-1399`) and Web (`web_cockpit/js/pages/universe.js:2489-2495`) send hash-only approvals omitting `min_fuel_reserve_kg`.
- **Observed reproduction (Probe 1B):**
  - Standing orders `min_fuel_reserve_kg = 30.0`.
  - Case A: Plotted with `min_fuel_reserve_kg = 31.5`, approved with hash only (`{"candidate_hash": ..., "allow_offline_execution": True}`) -> `hasattr(mp.candidate, "min_fuel_reserve_kg") == False`, `mp.authority_limits["min_fuel_reserve_kg"] == 30.0` (dropped `31.5`).
  - Case B: Plotted with `min_fuel_reserve_kg = 2796.0` on a `2,800 kg` tank (`BALANCED` est `2.556 kg`, remaining `2,797.444 kg`), approved hash-only -> `mp.authority_limits["min_fuel_reserve_kg"] == 30.0` (plot reserve silently discarded; matches `extras.log:26-41`).
- **Proposed regression test:** Plot with non-default `min_fuel_reserve_kg = 31.5` (and `2796.0`) while standing orders remain `30.0`. Confirm `PlanCandidate` records `planned_min_fuel_reserve_kg` (and includes it in `candidate_hash` / persistence), hash-only `approve_plan` inherits `max(plot_reserve, standing_order_reserve)` (or explicit stricter override, never silently loosening below the plotted reserve without explicit intent), and executing the plan enforces the preserved reserve.

### F1.5 · Post-Spend Checks & Missing Inner-Loop `max_propellant_kg` Guard Cause Coarse-Step Overshoots — **REPRODUCED**
- **Root cause (`flight_lab/universe/autonomy.py`):**
  - Outer check `:699` checks `main_fuel_kg <= min_res or consumed_propellant_kg >= max_prop` only at stage-chunk entry.
  - Inside **all five** inner burn loops (`:1489-1545`, `:1822-1878`, `:2014-2081`, `:2191-2249`, `:2683-2735`), **`max_propellant_kg` is never checked at all**, and `dt_s` / `requested_thrust_n` is **never clamped before calling `advance_engineering_interval`** against remaining usable fuel `min(main_fuel_kg - min_res, max_prop - consumed_propellant_kg)`.
  - In Sol cruise (`:1475-1476`), `chunk_s = 1,800.0 s` burns `~12.9 kg` per step on `epstein_torch` (`0.3 G`), so a single chunk easily blasts through both caps by `> 5 kg`.
- **Observed reproductions (`extras.log:17-25` + Probe 1B + `audit_probe4.py`):**
  - **Local Ceres `budget` (`extras.log:17-25`):** `max_propellant_kg = 0.1 kg` -> burned `45 s` (`3 × 15 s` chunks), held at `t = 60 s` having consumed **`0.330511 kg`** (**`3.3×` cap**, `+0.230511 kg` overshoot).
  - **Interplanetary Sol `1800 s` chunk, `min_fuel_reserve_kg = 2705.0`:** Held at `t = 14,400 s` (`body=sol`) with `main_fuel_kg = 2699.328415 kg` (**`-5.671585 kg` below reserve floor** in one chunk).
  - **Interplanetary Sol `1800 s` chunk, `max_propellant_kg = 110.0`:** Held at `t = 18,000 s` (`body=sol`) having consumed **`115.570282 kg`** (**`+5.570282 kg` over approved propellant cap** in one chunk).
- **Required executor invariant (for P0 implementation):** Before every `advance_engineering_interval` call in every burn executor, compute `remaining_budget_kg = max(0.0, min(node.engineering.main_fuel_kg - min_res, max_prop - mp.progress.consumed_propellant_kg))`. If `remaining_budget_kg <= 1e-9`, hold immediately without burning (`0.0 kg` spent). Otherwise, compute `mdot_max = req_f / node.profile.exhaust_velocity_mps` and clamp `dt_s <= remaining_budget_kg / mdot_max` (or split the chunk at the exact budget-exhaustion timestamp) before stepping physics, then re-verify `main_fuel_kg >= min_res - 1e-9` and `consumed_propellant_kg <= max_prop + 1e-9`.
- **Proposed regression test:**
  1. Local Ceres `max_propellant_kg = 0.1 kg` -> holds at `consumed <= 0.1 kg` (never `0.33 kg`).
  2. Sol `1800 s` coarse-chunk `min_fuel_reserve_kg = 2705.0 kg` -> holds at `main_fuel_kg >= 2705.0 kg` (exact boundary split, `0.0 kg` below floor).
  3. Sol `1800 s` coarse-chunk `max_propellant_kg = 110.0 kg` -> holds at `consumed_propellant_kg <= 110.0 kg`.
  4. Same pre-spend clamping verified for finite burns, brachistochrone accel & brake, dynamic capture, and rendezvous executors.

---

## 2. Crew Envelope & Burn Caps (P1 — No Drive-Spec Rebalancing in This Pass)

### Observed Phase-by-Phase Acceleration Cap Trace (`3692872`)

Existing Brachistochrone profile constants (`brachistochrone.py:31-35`): `FAST = 1.0 G`, `BALANCED = 0.3 G`, `LOW_G = 0.1 G`. Hardware drive ceiling for `epstein_torch` (`propulsion.py:174-186`): `max_thrust_n = 180,000 N`, `max_accel_g = 2.5` (`177.26 kN` at `7,230 kg`, scaling down with mass loss to `125.82 kN` at `5,154 kg`).

| Phase / Controller | Code Reference | Effective Cap Formula | Observed Peak G (`epstein_torch`) | Status |
|---|---|---|---|---|
| **PU Engineering Crew Model** | `flight_lab/universe/engineering.py` (vs standalone `flight_lab/systems.py:84-88, 253, 324-335`) | **None** (`crew_stress`, `g_loc_active`, `max_safe_g` absent in PU) | Unlimited up to `drive.max_accel_g` (`2.5 G`) | **SOURCE-ONLY** |
| **Brachistochrone Planner (`ACCEL`/`BRAKE`)** | `brachistochrone.py:31-35, 320, 466` | `min(0.92 * a_ship_max, req_g * g0)` (`FAST 1.0G`, `BALANCED 0.3G`, `LOW_G 0.1G`) | Plans `0.1 / 0.3 / 1.0 G` | **REPRODUCED** |
| **Brachistochrone `ACCEL` Execution** | `autonomy.py:1470` | `min(f_max/m0, max(a_nom * 1.35, 0.5 * g0))` (**`0.5 G` floor + `+35%`**) | Ceres `LOW_G (0.1G)`: **`0.1209 G`**; Ceres `BALANCED`: `0.3052 G`; Ceres `FAST`: `1.0057 G` | **REPRODUCED** |
| **Brachistochrone `BRAKE` Execution** | `autonomy.py:1683-1684` | `min(a_ship_max, max(a_nom * 1.8, 1.0 * g0))` (**`1.0 G` floor + `+80%`**) | Earth `BALANCED (0.3G)`: **`1.000 G`** (`3.3×` plan, `earth.log:19`); Earth `LOW_G (0.1G)`: **`1.000 G`** (`10×` plan); Ceres `FAST`: **`1.059 G`** (`local.log:32`) | **REPRODUCED** |
| **Cross-Body `RENDEZVOUS` (`brachistochrone_rendezvous`)** | `brachistochrone.py:608` -> `autonomy.py:2922, 2961, 3018, 3086, 2014` | `thrust_n = f_max` on `src_body != dst_body` (**no crew/profile cap**) | Earth `BALANCED (0.3G)` stage 5: **avg `2.273 G`, peak `2.500 G`** (`115` steps, `64` turns `>1°`, max **`145.8°`**, `earth.log:20`); Earth `LOW_G (0.1G)` stage 5: **`2.500 G`** (`25×` plan, `209` steps) | **REPRODUCED** |
| **Intra-SOI `RENDEZVOUS`** | `brachistochrone.py:608` | `min(f_burn, 24_000.0)` | Ceres `BALANCED`/`FAST`/`LOW_G`: `0.10–0.13 G`, but `26–29` turns `>1°` up to `123.0°` (`local.log:16,33`) | **REPRODUCED** |
| **Ballistic `INTRA_SOI` & `INTERPLANETARY`** | `planner.py:516-522`; `interplanetary.py:628-634, 1084` | Throttle fractions of `f_max` (`1.00/0.85/0.70/0.35/0.25`); **no crew G cap** | Ceres `FUEL_SAVER` on `epstein_torch`: **`1.750 G`** (`local.log:46-47`) | **REPRODUCED** |
| **Proximity Assists (`KILL_VELOCITY`, `DOCK_ALIGN`)** | `local_assist.py:259, 338` | `0.95 * a_main_max` (`2.375 G`), `0.90 * a_main_max` (`2.25 G`); **no crew G cap** | `KILL_VELOCITY` (`20 m/s`): **`1.377 G`**; `DOCK_ALIGN` (`500 m`, `30 m/s`): **`1.900 G`** | **REPRODUCED** |

> **Key conclusion (Observed):** `BALANCED (0.3 G)` and `LOW_G (0.1 G)` currently cap *only* the nominal planner solve. Execution silently lifts the ceiling to `1.0 G` during braking and drops the cap completely to hardware maximum (`2.500 G`) during interplanetary rendezvous/capture — while whipping the thrust vector up to `145.8°` between steps — and proximity assists / ballistic `FUEL_SAVER` burns also ignore crew G limits.

### Proposed Crew Envelope Architecture (**PROPOSED DESIGN — Not Yet Accepted; Drive Specs Unchanged**)

Keep existing `propulsion.py` drive specs untouched in this pass; enforce a single authoritative **Crew Acceleration Envelope** shared by planning, autonomous execution (including approach/rendezvous), and proximity assists:

1. **Three explicit G-bands (opt-in escalation only):**
   - **`COMFORT` (default, `<= ~1.0 G` sustained where drive permits):** Default envelope for all routine plans, braking, orbital capture, rendezvous, and proximity assists. Profile caps (`LOW_G 0.1 G`, `BALANCED 0.3 G`, `FAST 1.0 G`) remain hard ceilings — closed-loop guidance headroom must come from **planning margin** (e.g., planning at `0.85 × band_cap` so closed-loop corrections stay `<= band_cap`), never by punching through the crew cap.
   - **`HARD_BURN` (explicit opt-in, e.g., `> 1.0 G` to `~1.8–2.0 G`, bounded duration):** Requires explicit captain approval flag (never auto-engaged by braking or rendezvous fallback); visibly badged in plan summary and HUD; enforces finite cumulative exposure budget.
   - **`EMERGENCY` (explicit opt-in override, up to drive/hull max e.g. `2.5 G` on `epstein_torch`):** Reserved for combat evasion or abort; requires explicit override / G-juice policy; triggers crew-stress accumulation and G-LOC derate matching standalone `flight_lab/systems.py` semantics.
2. **Explicit direction & slew coupling:**
   - High-G burns (`> 0.3 G`) are permitted **only axially (`+X` eyeballs-in)** along the thrust deck.
   - Attitude-change gating: when required thrust-vector turn exceeds a threshold (e.g. `> 5°` at `> 0.3 G`, or `> 15°` at any throttle), throttle down to `0` (or `<= 0.1 G` vernier) during the slew before resuming burn — eliminating `145.8°` whips at `2.5 G`.
3. **Duration & recovery curve:**
   - Track authoritative `crew_stress` (`0.0–1.0`) and recovery rate in PU `ShipEngineeringState` (persisted across restarts and outage advance): `<= 1.0 G` sustained has zero net stress accumulation (healthy crew recovers toward `0.0` during coast / `<= 0.3 G` / docked); `> 1.0 G` integrates time-weighted G-dose above threshold and requires coast/low-G recovery before another hard burn.
4. **Thermal coupling:**
   - Planner and executor evaluate steady-state and peak radiator temperature (`temp_k <= max_temp_k - margin_k`) at the *actual* commanded G-band across accel, brake, and rendezvous so thermal trips do not ambush braking.
5. **Explicit braking reserve:**
   - Planning and approval verify not just total Δv, but **arrival braking reserve**: propellant, thermal headroom, and crew G-budget remaining at flip/arrival must be sufficient to brake and rendezvous within the *same* approved crew envelope (no relying on an unapproved `2.5 G` final capture to salvage an undersized brake).

### Proposed Regression Tests (Area 2)
- **`test_crew_envelope_planning_and_execution_all_phases`:** Run Earth `BALANCED (0.3 G)`, Earth `LOW_G (0.1 G)`, Ceres `FAST (1.0 G)`, Ceres `FUEL_SAVER` ballistic, and `local_assist` (`KILL_VELOCITY` & `DOCK_ALIGN`) on `epstein_torch`. Assert peak delivered acceleration never exceeds the approved envelope cap (`<= approved_max_g + 1e-3`, and default routine `<= 1.0 G`) in **every** stage including `BURN` brake, `RENDEZVOUS`, `INSERT`, and proximity assists, and assert zero high-G (`> 0.3 G`) vector slews `> 15°` without throttle-down.
- **`test_hard_and_emergency_envelope_opt_in_and_braking_reserve`:** Verify default `COMFORT` rejects/clamps plans needing `> 1.0 G`; opt-in `HARD_BURN`/`EMERGENCY` permits higher G with `crew_stress` accumulation, recovery during coast, thermal check, and guaranteed braking reserve within approved limits.

---

## 3. Frame & Helm Truth + SOI Continuity & `SOI_ENTRY` Milestone (P1)

### Four Distinct Velocity Frames (Must Never Be Silently Equated)

At `t = 0` (`hesper_01` at `ceres_low_depot:berth_alpha`, `r = 700,080 m`, station radius `700,000 m`, `arm = 80 m`, `omega = 0.04 rad/s`):
1. **Body-orbit velocity (`BCI:<body_id>`):** `node.velocity_mps = 302.3155 m/s` (inertial around Ceres).
2. **Station-center orbital velocity (non-rotating):** `st_sv.velocity_mps = 299.1155 m/s` (`3.2000 m/s` slower than `berth_alpha` due to the rotating `80 m` arm).
3. **Rotating-berth velocity:** `ps.velocity_mps = 302.3155 m/s` at `berth_alpha`, `295.9155 m/s` at `berth_beta` (`6.4000 m/s` apart across the station).
4. **Selected-ship relative velocity:** `ship_vel - sel_ship.velocity_mps` (`6.401 m/s` to `meridian_02` at `160 m`; `189.190 m/s` to `kestrel_03` at `633.3 km`).

### Consumer Frame & Readout Matrix (`3692872`, All Verified by Source + Reproduction)

| UI / Control Consumer | Code Reference | Frame Actually Used Today | Observed Defect (`3692872`) |
|---|---|---|---|
| **HUD Speed Readout (`telemetry.speed_mps`)** | `bridge_view.py:237, 253-254, 327-333` | Selected ship `<= 50 km` -> **Selected-ship rel**; Station `<= 50 km` or `DOCKED` -> **Rotating-berth**; Station `> 50 km` -> **Body-orbit**; **Selected ship `> 50 km` while near station -> STALE nearby rotating-berth!** | **REPRODUCED (Probe 3):** Selecting `kestrel_03` (`633,336.5 m`) near `ceres_low_depot` shows `target_id=kestrel_03`, `range=633.3 km`, **`hud_spd=0.100 m/s`** (the unselected local berth speed!) instead of `189.190 m/s` ship-rel or `302.315 m/s` body-orbit, because `:330` omits `else: ref_vel_for_hud = ZERO` (or `sel_ship.velocity_mps`). |
| **HUD Closing Rate (`telemetry.closing_mps`)** | `bridge_view.py:337` | `dot(ref_rel_pos, ship_vel - ref_vel_for_hud) / range_m` | **REPRODUCED (`probe.log:15-36`):** Beyond `50 km` from `ceres_high_depot`, `ref_vel_for_hud == ZERO` (body-orbit), so closing rate ignores the station's orbital motion: at `t=60 s`, HUD shows **`433.129 m/s`** vs true closing **`260.521 m/s`** (**`+172.6 m/s` / `+66%` error**). |
| **HUD Velocity Marker (`PRO` / `RET`) & `[O]` `orbit_frame`** | `cockpit/pu_client.gd:959-963, 1073, 1082`; `snapshot_buffer.gd:37-39`; `cockpit/instruments.gd:974-991` | Rotating-berth `<= 50 km` (station-center range) or `HARD_LATCH`, else body-orbit. **Never checks `selected_target_id`.** Sets `beacon_velocity_mps = [0,0,0]`. | **REPRODUCED (Godot headless):** Selecting `meridian_02` (`160 m`) yields `telemetry.speed_mps = 6.4` while `snapshot.velocity_mps = [0.0, 0.0, 0.0]` — **speed readout and velocity marker show two different frames simultaneously.** Also `[O]` `BODY_ORBIT` / `SECTOR_INERTIAL` (`instruments.gd:977-990`) read `snapshot.velocity_mps` which `pu_client.gd` already replaced with berth-relative velocity, breaking frame switching. |
| **Retro Lock Indicator (`retro_locked` & label)** | `bridge_view.py:353-356, 408`; `instruments.gd:995, 1000-1003`; `nav_guidance.py:147-155` | `bridge_view`: `speed_mps > 0.25`, `8°` tol (`rel_vel_hud`). `instruments`: draws prograde at `> 0.001 m/s`, retrograde ONLY at `> 1.0 m/s`, defaults missing `retro_err_deg` to `180.0°`. Standalone `nav_guidance`: `>= 1.5 m/s`, `3°` tol. | **REPRODUCED (Probe 3 + source):** At `0.30–0.90 m/s` berth-rel, `bridge_view.retro_locked = True` while `instruments.gd` suppresses the retrograde marker (`<= 1.0 m/s`). Above `1.0 m/s`, missing `retro_err_deg` causes label `"Ready to brake 180.0°"` while locked. |
| **Autopilot Thrust / G Readout & Braking Guidance** | `bridge_view.py:346-349, 401-409`; `instruments.gd:1295-1393, 2649-2653` | Hardcoded `delivered = 0.75` (`:347`) whenever `POWERED` + active plan; emits `stop_distance_m` instead of `d_stop_m`; omits `brake_state`/`brake_capable`. | **REPRODUCED (`probe.log:15`, `native.log:4`):** Reports fake **`1.875 G` (`132.9 kN`)** during `0.3 G` (`21.6 kN`) `BALANCED` autopilot burns. Missing `d_stop_m` makes `instruments.gd:2650` fall back to `420 N / 1000 kg` math and disables PU flip-burn banner & braking ladder. |
| **Proximity Assists (`local_assist.py`)** | `local_assist.py:44, 135, 179, 236-259` | **Station-center (non-rotating) velocity** when **berth** distance `<= 50 km`, else body-orbit. Deadbands: `FLIP <= 0.12 m/s`, `KILL <= 0.05 m/s`. | **REPRODUCED (`probe.log:43-45` + Probe 3):** (1) After undocking from rotating `berth_alpha` at `+0.10 m/s` berth-rel, HUD shows `0.100 m/s`, while `local_assist` sees the `3.2000 m/s` rotating-arm offset and commands `FLIP_RETROGRADE -> SLEW` and `KILL_VELOCITY -> FLIP_BRAKE` (firing main torch!). (2) At `delta = 49,950 m` (`berth_dist = 49,950 <= 50 km`, `station_dist = 50,030 > 50 km`), an **`80 m` split zone** flips `bridge_view`/`pu_client` to body-orbit (`302.315 m/s`) while `local_assist` stays in station-center frame. |
| **Exact-Aft HUD Marker Projection** | `cockpit/instruments.gd:2409-2423` | `behind := local_direction.z >= -0.001`; if `tangent.length_squared() < 0.0001` (`< ~0.57°` off exact aft), falls back to `Vector2.DOWN`. | **REPRODUCED (Godot headless, `1280×720`):** `exact_aft (0°)` -> bottom edge `(640.0, 548.0)`; `0.4° up` -> STILL bottom edge `(640.0, 548.0)`; **`0.7° up` -> instantaneous `420 px` snap to top edge `(640.0, 128.0)`**; `0.7° left` -> left edge `(258.0, 360.0)`. |

### SOI Inertial Continuity & `SOI_ENTRY` Milestone — **REPRODUCED**
- **Inertial continuity at both Earth-run switches (verified GOOD in `earth.log:7, 12`):**
  - `ceres -> sol` at `t = 12,300.0 s`: `pos_err = 0.0 m`, `vel_err = 0.0 m/s`.
  - `sol -> earth` at `t = 707,220.0 s`: `pos_err = 0.0 m`, `vel_err = 1.45519e-11 m/s`.
- **Defect 1 — `SOI_ENTRY` fires on DEPARTURE (`ceres_world.py:1307-1313`) — REPRODUCED:**
  - `advance_to_milestone("SOI_ENTRY")` triggers whenever `str(node.primary_body_id) != start_body` or any `primary_body_changed` event occurs, regardless of whether the ship exited its origin body into `sol` or actually entered `dest_body_id`.
  - **Observed (Probe 3):** On `ceres_low_depot -> earth_leo_gateway`, `advance_to_milestone("SOI_ENTRY")` Call #1 returned `reached=True, stop_reason="soi_entered:sol", primary_body_id="sol"` at **`t = 12,360.0 s`** (`dist_ceres = 226.39 Mm`, **`dist_earth = 298.941 Gm` / `2.00 AU` away**).
- **Defect 2 — `SOI_ENTRY` fires outside Earth's Laplace SOI & premature/unconditional reparents — REPRODUCED + SOURCE-ONLY:**
  - `effective_navigation_radius_m` uses Hill sphere (`R_Hill = R_nav`), not Laplace SOI (`R_Laplace_SOI = a * (m/M)^(2/5)`): for Earth, `R_Hill = 1,471.55 Mm` vs `R_Laplace_SOI = 924.65 Mm` (Ceres `206.55 Mm` vs `77.01 Mm`; Mars `982.79 Mm` vs `577.23 Mm`).
  - **Observed (Probe 3):** Call #2 from `sol` returned `reached=True, stop_reason="soi_entered:earth"` at `t = 708,960.0 s`, **`dist_earth = 1,119.58 Mm`** (triggered via `0.96 * R_nav = 1,412.69 Mm` at `autonomy.py:1583`) — **`194.93 Mm` (21%) outside Earth's Laplace SOI (`924.65 Mm`)**.
  - **SOURCE-ONLY:** `_execute_dynamic_capture_chunk` (`autonomy.py:2587`) reparents early at `1.25 * r_nav`, and `_execute_interplanetary_rendezvous_chunk` (`autonomy.py:2832`) calls `reparent_node(..., reason="rendezvous_frame_switch")` with **zero distance check**.

### Proposed Regression Tests (Area 3)
1. **Rotating-berth test:** Undock `hesper_01` from rotating `ceres_low_depot:berth_alpha` (`omega = 0.04 rad/s`, `arm = 80 m`, `3.20 m/s` tangential velocity) at `0.10 m/s` berth-rel. Verify HUD explicitly labels its velocity frame, `local_assist` (`HOLD`/`FLIP`/`KILL`/`DOCK_ALIGN`) agrees with the declared frame (no uncommanded `3.20 m/s` main-drive `FLIP_BRAKE` while hovering at the collar), and switching between station-center vs rotating-berth vs body-orbit is explicit and consistent.
2. **Target selection either side of `50 km` test:**
   - Station split-zone sweep at berth distances `49,850 m`, `49,950 m` (inside `50 km` berth, outside `50 km` station center), `50,050 m`, and `622.8 km`: verify single consistent boundary definition across `bridge_view`, `pu_client`, and `local_assist`, and verify `closing_mps` against the target station always reflects true relative closing (`~260.5 m/s`, never `433.1 m/s`).
   - Selected-ship test while docked/near `ceres_low_depot`: select `meridian_02` (`160 m`, `<= 50 km`) AND select `kestrel_03` (`633.3 km`, `> 50 km`). Assert `bridge_view.telemetry.speed_mps`, `closing_mps`, `pu_client` `snapshot.velocity_mps`, and `instruments.gd` velocity markers all use the exact same declared frame (never showing `0.100 m/s` from unselected `ceres_low_depot` for `kestrel_03`, and never desyncing `speed_mps=6.4` from `velocity_mps=[0,0,0]` for `meridian_02`), and assert `[O]` `orbit_frame` (`TARGET_REL` / `BODY_ORBIT` / `SECTOR_INERTIAL`) reads distinct server-provided vectors rather than an overwritten single vector.
3. **Low-speed test:** Sweep berth-relative / target-relative speeds `[0.04, 0.10, 0.20, 0.30, 0.90, 1.20] m/s` with nose retrograde-aligned and off-axis. Verify coherent thresholds across prograde marker, retrograde marker, `retro_locked`, `retro_err_deg`, `d_stop_m`/`brake_state`, and `local_assist` hold deadbands (and verify `delivered_n`/`accel_g` report real autopilot thrust, never fake `0.75 * f_max`).
4. **Exact-aft marker test (`cockpit/tests/`):** Drive `Instruments._project()` across off-aft angles `0.0°`, `0.2°`, `0.4°`, `0.6°`, `0.7°`, `1.0°` around exact aft (`+Z` camera-local) in up/down/left/right directions. Assert continuous edge/center placement (or explicit centered aft indicator / hysteretic azimuth memory) with zero sudden `420 px` opposite-edge jumps.
5. **SOI continuity & `SOI_ENTRY` milestone test:** On `ceres_low_depot -> earth_leo_gateway`, verify inertial `SOL_ICRF` position/velocity continuity at every reparent (`< 1e-6 m`, `< 1e-9 m/s`), and verify `advance_to_milestone("SOI_ENTRY")` **ignores departure into `sol`** (does not stop at `t=12,360 s`) and stops only upon actually entering the destination body's agreed SOI definition (explicitly specifying Laplace SOI vs Hill sphere in contract & UI, with no unconditional `rendezvous_frame_switch` outside that radius).

---

## 4. Course Accuracy & Contact Visibility (P1 / P2)

### 4A. Course Accuracy: Conservative ETA Padding vs Genuine Trajectory Error (`3692872`)

#### Ceres `1,206.11 s` Plotted / `955.90 s` (`956.11 s` in 60s steps) Docked Breakdown — **REPRODUCED**
Two completely different effects explain the `250.2 s` (`4 min 10 s`) Ceres arrival discrepancy:

1. **Conservative ETA Padding (`+250.2 s` net, NOT a physics bug — UX/schedule padding):**
   - `RENDEZVOUS` stage allocates a fixed **`240.0 s`** (`brachistochrone.py:598`), but actual terminal approach took **`40.8 s`** (`+199.2 s` pad).
   - `DOCK` stage adds a **`60.0 s`** arrival window (`latest_ns = t_cursor + 60s`, `brachistochrone.py:619`, despite `duration_s = 10.0`), while latch executes in **`0.0 s`** (`+60.0 s` pad).
   - Braking ran **`9.0 s`** longer than plotted (`915.11 s` vs `906.11 s`, `-9.0 s`).
   - Net padding: `199.2 + 60.0 - 9.0 = 250.2 s`.
   - Separately, `absence_summary.eta_s` (`autonomy.py:3129`) reports a static `arrival_epoch_ns - now_ns` countdown without live stage progress — so in `probe.log:41` it still reports **`eta_s = 246.1 s`** while the ship is hovering **`0.87 m`** from the berth!

2. **Genuinely Inaccurate Trajectory Predictions (Zero-G Polyline vs Gravity-Compensated Closed-Loop Flight):**
   - `brachistochrone.py:167-189` computes `trajectory_samples` and `flip_point_m` from a **zero-gravity piecewise constant-acceleration polynomial** (`r0 + v0*t + 0.5*a*t^2`), while actual execution (`autonomy.py:1434-1439, 1500`) integrates multi-body gravity with closed-loop steering and triggers early capture handoff (`autonomy.py:1641-1655`).
   - **Observed checkpoint comparison across all 4 audited cases (`audit_probe4.py` + `local.log` + `extras.log` + `earth.log`):**

| Case | Plotted Arrival / Actual End | Start of Flip (err vs sample) | Mid-Turn `flip_epoch_ns` (err vs sample & `flip_point_m`) | Start of Braking (err vs sample) | End of Braking (actual vs planned) | Pre-Dock Snap Relative State & Outcome |
|---|---|---|---|---|---|---|
| **Ceres Local Empty Alpha** (`hesper_01 -> berth_alpha`) | `1,206.11 s` / **`955.90 s`** (`956.11 s` @60s) | `t=419.90 s`: **`6,183.05 m`**, `22.365 m/s` (`dist=336.63 km`, `vrel=1,326.6 m/s`) | `t=434.90 s`: **`6,507.09 m`**, `20.845 m/s` (`flip_point_m` err **`6,507.09 m`**) | `t=449.90 s`: **`6,808.59 m`**, `19.363 m/s` (`dist=296.83 km`, `vrel=1,327.6 m/s`) | `915.11 s` vs `906.11 s` (`dist=129.27 m`, `vrel=6.238 m/s`; plotted sample end **`2,622.5 m`** off) | `t=955.90 s`: `rng=0.067 m`, `axial=+0.038 m`, `lat=0.055 m`, `closing=+0.325 m/s`, `vrel=0.610 m/s`, `att=0.0°`, `corridor_ok=True`, `fuel=2,793.751 kg` -> **`COMPLETED` (`docked_latched`)** (snaps `6.7 cm / 0.61 m/s -> 0`) |
| **Ceres Fleet Occupied Alpha** (`kestrel_03` at `berth_alpha`) | `1,206.11 s` / **`955.90 s`** | Identical: **`6,183.05 m`**, `22.365 m/s` | Identical: **`6,507.09 m`**, `20.845 m/s` | Identical: **`6,808.59 m`**, `19.363 m/s` | Identical: `915.11 s` (`129.27 m`, `6.238 m/s`) | `t=955.90 s`: identical **`0.067 m`** / `0.610 m/s` / `corridor_ok=True` -> **`HOLDING dock_rejected:berth_occupied`** (`occupant=kestrel_03`) |
| **Ceres Fleet Explicit Beta** (`berth_beta`) | `1,205.05 s` / **`950.92 s`** (`951.05 s` @60s) | `t=419.92 s`: **`6,121.62 m`**, `22.087 m/s` | `t=434.92 s`: **`6,441.48 m`**, `20.565 m/s` (`flip_point_m` err **`6,441.48 m`**) | `t=449.92 s`: **`6,738.77 m`**, `19.082 m/s` | `915.05 s` vs `905.05 s` (`dist=132.41 m`, `vrel=6.592 m/s`; plotted sample end **`2,497.0 m`** off) | `t=950.92 s`: `rng=0.300 m`, `axial=+0.275 m`, `lat=0.120 m`, `closing=+0.589 m/s`, `vrel=0.741 m/s`, `att=0.0°`, `corridor_ok=True`, `fuel=2,793.763 kg` -> **`COMPLETED` (`docked_latched`)** |
| **Earth `BALANCED`** (`ceres_low -> earth_leo:passenger_ring_a`) | `786,406.19 s` / **`747,231.77 s`** (`39,174 s` early) | `t=582,349.9 s`: **`1,169,633 km`**, `1,794.5 m/s` | `t=582,364.9 s`: **`1,169,660 km`**, `1,794.5 m/s` (`flip_point_m` err **`1,169,660 km`**) | `t=582,379.9 s`: **`1,169,687 km`**, `1,794.4 m/s` | `726,024.9 s` vs `757,546.2 s` (**`8.76 h` early!** `dist=17,435 km`, `vrel=12,519.8 m/s`; plotted sample end **`33,980 km` / `14,715 m/s`** off) | `t=747,231.8 s`: `rng=0.447 m`, `axial=-0.404 m`, `lat=0.192 m`, `closing=-0.241 m/s`, `vrel=0.246 m/s`, `att=0.0°`, `corridor_ok=True`, `fuel=678.007 kg` -> **`COMPLETED` (`docked_latched`)** |
| **Low-Thrust `matched` NTR** (`local.log:63-78`, `0.015 G`) | `5,540.71 s` / `5,570.0 s` | — | — | — | Plotted sample end **`157,393.4 m`** (`157.4 km`) off target! | `t=5,570 s`: `rng=3.31 m`, `vrel=0.579 m/s` -> `COMPLETED` |

- **Occupied-berth planning defect (`F4.2`, REPRODUCED):** `ceres_world.py:65` spawns `kestrel_03` docked at `ceres_high_depot:berth_alpha`, while `autonomy.py:362-363` and `brachistochrone.py:248-249` default unspecified `dest_berth_id` to `ports[0]` (`berth_alpha`) without checking berth occupancy or active berth reservations. `hesper_01` therefore flies the entire transfer to **`6.7 cm`** from an occupied collar before holding with `dock_rejected:berth_occupied`.
- **Proposed regression tests (Course Accuracy & Pre-Dock):**
  1. **Gravity-propagated trajectory accuracy test:** Compare `trajectory_samples` and `flip_point_m` at start-of-flip, mid-turn, start-of-braking, and end-of-braking on Ceres (`epstein_torch` & low-g NTR) and Ceres->Earth; require plotted flip/brake points to track actual gravity-integrated trajectory within explicit tight tolerances (instead of `6.5 km` local / `1.17M km` interplanetary / `157 km` NTR) and require dynamic stage-aware `eta_s` (reporting separate `nominal_eta_s` vs `max_window_s`, never `246 s` at `0.87 m` hover).
  2. **Pre-dock occupancy & corridor-snap test:** In the 3-ship starter fleet (`kestrel_03` on `berth_alpha`), verify default-berth planning either selects unoccupied `berth_beta` or warns/refuses `berth_occupied` at plan time; verify pre-dock snap state is logged and meets corridor bounds (`corridor_ok=True`, `range <= capture_radius`, `rel_speed <= max_rel_speed`, attitude aligned) before latch.

### 4B. Contact Visibility Trace (`meridian_02`) & FoW-Preserving Visibility Taxonomy

Tracing one known permitted ship — **`meridian_02`** (`corvette_escort`, docked at `ceres_low_depot:berth_beta`, owned by `acc_captain`) — from `hesper_01` (`ceres_low_depot:berth_alpha`) across all 4 layers at `t = 0` (`160.0 m`) and `t = 60 s` (`3,272.31 m`):

| Layer | Reference | Observed Behaviour (`meridian_02`) | Status |
|---|---|---|---|
| **1. Authoritative State & Access** | `scheduler.nodes`, `auth.py:415-433` (`can_view_ship`) | `meridian_02` present at `160.0 m` (`t=0`) and `3,272.31 m` (`t=60`), `can_view_ship = True`. Companion probes: `kestrel_03` (`can_view=True`, `633.3 km` -> **out of `100 km` range**); `npc_ceres_high_001` placed at `500 m` (`can_view=False` -> **A21 FoW omitted**). | **REPRODUCED** |
| **2. Permitted Projection & Wire Budget** | `bridge_view.py:288-325`; `wire_v4.py:202-203, 218` | Emitted in `bridge_view.nearby_ships` at `t=0` (`[-160, 0, 0]`, `vrel=[0, -6.4, 0]`) and `t=60` (`[-6.76, -3272.31, 0]`); drops at `t=300` (`122.1 km > 100 km`). Keyframe `5,868 B <= 16 KiB` (kept), **but** `wire_v4.py:203, 218` silently truncates `nearby_ships` to `3` or `[]` under budget pressure without signalling truncation. | **REPRODUCED** (projection) + **SOURCE-ONLY** (`wire_v4` silent truncation) |
| **3a. Web `/universe` Client & Live Rendered Browser** | `web_cockpit/js/pages/universe.js:886-1370, 1685` | **Zero references to `nearby_ships` in `universe.js`.** Node VM verified `nearby_ships_property_reads === 0` in `LOCAL` & `SOL` at `t=0/60`. Live headless Chromium (`1440×900`, `0` console errors) + visual inspection of `universe_local_t0.png` confirmed canvas draws only `1 CERES`, `CERES LOW DEPOT`, `CERES HIGH DEPOT`, `HESPER 01`; `meridian_02` appears **only** in `#puShipSelect` dropdown (`body_text_has_meridian_outside_dropdown === false`). | **REPRODUCED** (Node VM + live Chromium pixel check) |
| **3b. Native Godot 2D Orbital Map** | `cockpit/pu_client.gd:901`; `cockpit/orbital_transfer_panel.gd:415-694` | `PuClient` forwards `bridge_view`, but `CeresOrbitCanvas._draw()` has `0` references to `nearby_ships` and renders only the active ship. | **SOURCE-ONLY** |
| **3c. Native Godot 3D CIC Holotable** | `cockpit/cic_tactical_scene_3d.gd:1055, 1773` | Headless Godot `CicTacticalScene3D.update_plot()` ingests `meridian_02` into `_smooth_tracks` at `(-160, 0, 0)` (`t=0`) and `(-6.76, -3272.31, 0)` (`t=60`). | **REPRODUCED (headless)**; live GPU visual **STILL UNKNOWN** |
| **3d. Native Godot 3D Bridge & HUD** | `cockpit/pu_client.gd:1002-1024`; `flight_view.gd:1434-1500`; `instruments.gd:1017-1053` | Headless Godot `FlightView` spawns `_track_rigs` (`corvette_escort`) and enables `_track_flares` at `t=60` (`3,272 m >= 260 m`), **BUT** in default forward `HELM_COCKPIT` view: (a) at `t=0`, `meridian_02` is at Godot `(0, 0, +160)` (`cam_local_dir=[0, 0, +1]`, **exact `180°` AFT / off-screen**, `behind=true`, `in_frustum=false`) **AND occluded by the `640 m` station mesh** (`_berth` at `(0, 0, +40)`); (b) at `t=60`, it is **`179.5°` AFT / off-screen** (`cam_local_dir=[-0.008, 0, +1]`); (c) on 2D HUD, exact-aft `Meridian 02 · AFT` clamps to `(center.x, bounds.end.y)` stacked on exact-aft `BEACON · AFT`. Turning the camera toward `meridian_02` places it cleanly in frustum (`behind=false, in_frustum=true`) at both `t=0` and `t=60`. | **REPRODUCED (headless geometry)**; live GPU pixel proof **STILL UNKNOWN** |

#### What Remains for Full Rendered Visual Proof (**NOT RUN / STILL UNKNOWN**)
Headless Godot verified rig transforms, frustum culling, and HUD projection math, and live headless Chromium verified Web `/universe` pixels (`universe_local_t0.png`). To close native rendered visibility completely, run on live GPU (`DISPLAY=:0`, `Vulkan Forward+`) with human visual sign-off:
1. Godot 3D Bridge capture at `t=0` in `HELM_COCKPIT`, `AFT_CAM`, and `ORBIT_EXTERIOR` (verifying `ceres_low_depot` occlusion between `berth_alpha` and `berth_beta`, plus readable non-stacked HUD markers).
2. Godot 3D Bridge capture at `t=60` looking aft toward `meridian_02` at `3.27 km` (verifying `corvette_escort` 1:1 LOD hull + torch flare + HUD contact diamond/label).
3. Godot 3D CIC `[\]` capture at `t=0` and `t=60` (verifying `meridian_02` stem/label visibility above station icon).

#### Required Contact-Visibility Taxonomy (Preserving Strict A21 FoW)
Never weaken A21 Fog-of-War (`bridge_view.py:299-302`, `auth.can_view_ship`) to make unauthorized ships appear via raw ownership leakage. Instead, preserve strict server-side FoW while surfacing explicit status distinctions for **permitted or sensor-detected** contacts:
1. **FoW / Unpermitted (server-omitted):** Never transmitted in `bridge_view.nearby_ships` (future non-allied ships must enter only via authoritative sensor/IR/transponder contact projection with uncertainty bounds, never raw `scheduler.nodes` leakage).
2. **Out-of-range (`> MAX_NEARBY_SHIP_RANGE_M` = `100 km`):** Distinguish from "no ships in system" via strategic orbital-map permitted-fleet markers (or explicit `nearby_ships_range_m` legend) so a player knows `kestrel_03` at `633 km` is beyond tactical `100 km` bridge range rather than vanished.
3. **Occluded (solid body / station hull LOS blocked):** Mark line-of-sight occlusion explicitly (e.g., `occluded_by: "station:ceres_low_depot"` or `"body:ceres"`) instead of silently hiding behind a 640 m station drum.
4. **Off-screen / Behind frustum:** Show non-overlapping edge chevron + distance + bearing (`AFT`) without exact-aft `Vector2.DOWN` stacking or `420 px` snap jumps.
5. **Wire-budget truncated:** If `wire_v4.py:203, 218` drops entries to stay under `16 KiB`, emit `nearby_ships_truncated: <count>` so clients show an honest truncation badge instead of silent disappearance.

#### Proposed Regression Tests (Area 4B)
- **`test_contact_visibility_end_to_end_fow_range_and_truncation`:** Assert `meridian_02` (`160 m`) is emitted in `bridge_view.nearby_ships`, `kestrel_03` (`633.3 km`) is out-of-range for local bridge but accounted for cleanly, ungranted `npc_ceres_high_001` (`500 m`) is strictly omitted (A21 FoW zero-leak), and forced `wire_v4` trimming emits explicit `nearby_ships_truncated` count.
- **Web `/universe` & Godot 2D Orbital Map contact tests:** Assert both render permitted `nearby_ships` markers/labels (e.g. `MERIDIAN 02`) in `LOCAL` view without leaking ungranted NPCs.
- **Godot 3D Bridge aft/occlusion HUD test:** Assert `meridian_02` at `t=0` (aft + station-occluded) and `t=60` (aft) produce distinct, non-overlapping HUD markers/tags and visible 3D rig/flare when in frustum.

#### Resolution Status (`F4.3` — Closed @ `99149aa`, see [TEST_EVIDENCE.md](../TEST_EVIDENCE.md))
- Implemented FoW-preserving contact visibility taxonomy (`CLEAR`, `OCCLUDED` against `body:<id>`/`station:<id>`, `OUT_OF_RANGE` `> 100 km`, and explicit `wire_v4` `nearby_ships_truncated`/`out_of_range_truncated`/`wire_truncated` flags), zero-overlap contact rendering + `#puContactsReadout` on Web `/universe` & Godot 2D Orbital Map, collision-free dashboard-bounded aft marker deconfliction + top-right `FLEET >100km` / `CONTACTS TRUNCATED` chips in `instruments.gd`, and `[OCC]` dashed rings/labels in 3D CIC (`cic_tactical_scene_3d.gd`).
- Verified directly on clean commit `99149aa` via `tests/test_pu_contact_visibility_p2.py`, `cockpit/tests/test_p2_contact_visibility_ui.gd`, and live RTX 3060 `Vulkan 1.4.329 - Forward+` GPU (`1920×1080`) + live Chromium (`1440×960` & `390×844`) captures (`cockpit/tests/capture_p2_contact_visibility_gpu.gd`, all 9 PNGs visually inspected with `0` overlaps & `0` FoW leaks). Physical HOTAS trials and human UAT play sign-off remain **NOT RUN / PENDING**.
