# Sprint 6 · Expanse Torch Transit, Torque Inertia & Subsystem Consequence

Status: **IMPLEMENTED LOCALLY — Python unit & headless Godot native checks pass; human & physical HOTAS UAT pending (see [TEST_EVIDENCE.md](TEST_EVIDENCE.md)).**

## 1. Outcome & Entry Prerequisites
Move V3 from gentle `0.1G` / kinematic-yaw exercises into true *Expanse* flight weight while keeping `flight_lab_01` (`v=1`) intact as the manual benchmark baseline:
- Ships rotate via **rigid-body rotational inertia (`I·α = τ`)** with RCS propellant cost and toggleable **SAS angular damping**.
- Core tactical/transit scenarios span **`20–150 km` brachistochrone torch legs (`0.5G–2.5G`)** feeding cleanly into V3's existing **`1–4 km` terminal RCS & docking envelope**.
- Abstract enemy `hp` counters and scripted fixed salvo penalties are replaced with **symmetric subsystem mission-kills**, **G-load/thermal stress**, **retractable stealth radiators**, and **physical salvage/tow tethers**.

**Entry gate:** Human keyboard + physical HOTAS UAT (`saw/felt/blocked` log + [ADR-002](DECISIONS.md) arrival check) recorded against `af9043e` before implementation starts.

## 2. Physics, Subsystems & Wire Design

### Step 1 · Rigid-body rotational dynamics & SAS (`flight_lab/motion.py`, `flight_lab/systems.py`)
1. **Euler rigid-body integrator (`Motion.advance_rigid`):**
   - Extend `Motion` with `omega_body: tuple = ZERO` and configurable `inertia_diag: tuple = (420.0, 950.0, 950.0)` (`kg·m²`) while preserving Sprint 1 `Motion.advance(...)` cleanly for `v=1` (`flight_lab_01`).
   - Convert dimensionless pilot rate demand `rate_cmd ∈ [-1,1]^3` into body torque `τ_cmd` with maximum moment `rcs_torque_nm` (e.g., `240 N·m`).
   - **SAS mode (`sas_enabled`, default `True`):** When `|rate_cmd| <= 0.01`, active damping commands opposing RCS torque `-k_d * ω_b` (bounded by available RCS torque & fuel) to arrest flip overshoot cleanly; pilots can toggle `SAS OFF` for pure unassisted Newtonian spin/coast.
   - **Coupled propellant debit:** Total RCS fuel burn per tick equals `(|F_trans_rcs| + |τ_actual| / rcs_moment_arm_m) * dt / rcs_ve`, clamping both translation and rotation fairly when reserves near zero.
2. **High-Isp torch scaling & G-stress (`systems.py`):**
   - Support hull-parameterized `main_max_n`, `main_ve`, and `max_safe_g` (`1.5G` sustained, `2.5G–3.0G` overdrive).
   - Accumulate `crew_stress ∈ [0.0, 1.0]` and `structural_stress` when `accel_g > max_safe_g`. High `crew_stress` triggers vignette/audio breathing cues on Godot and soft G-limiter warnings (optional safety limiter unless overridden).

### Step 2 · Brachistochrone Assist & Hybrid Expanse Legs (`flight_lab/assist.py`)
1. **Flip-and-burn planning with rotational inertia:**
   - Replace instant-angle `attitude_rate_cmd` assumptions in `FlightAssist` with inertia-aware braking angle lead: estimate rotational flip time `t_flip ≈ π / max_omega + settle_s` and start pre-flipping `t_flip + margin` before the brachistochrone midpoint (`v_rel² / (2 * a_eff)`), using real `available` acceleration (`mass(t)`, `reactor_cap`, thermal derate).
   - Transition smoothly from `ALIGN -> BURN -> FLIP -> BRAKE` at `20–150 km` straight into the existing `DOCK_ALIGN` / `KILL_VELOCITY` close-in RCS law (`<= 50 m`).
2. **Legacy regression parity:** Keep `flight_lab_01` and `flight_lab_02` passing cleanly; add new `expanse_transit_01` (`60 km` `1.2G` flip-and-burn to `station_ceres_outpost`).

### Step 3 · Retractable Radiators, Subsystems & Countermeasures (`flight_lab/subsystems.py`, `flight_lab/sensors.py`, `flight_lab/policy.py`)
1. **Retractable radiators (`ADR-011`):**
   - Add `radiator_deployed: bool` (toggled by Engineering or ShipOS `radiator deploy|retract`).
   - **Deployed:** High external heat rejection, visible hot IR plume/radiator multiplier (`emission` scales sharply with `(drive_temp_k - ambient_k)` and `delivered`), exposing ship further on passive IR sensors.
   - **Retracted (`SILENT_SOAK` stealth):** Rejects external cooling and routes reactor/drive heat into finite internal `heatsink_temp_k`. Exceeding `heatsink_trip_k` forces emergency coolant vent or thermal lockout.
2. **Symmetric subsystem mission-kills (`ADR-009` — Zero Aggregate HP):**
   - Create `SubsystemSet` shared by both the player hull and NPC hulls (`drive_a`, `drive_b`, `reactor`, `radiators`, `sensors`, `pd_turret`, `rcs_quad`).
   - Replace `encounter_01`'s `hp: 2` and hardcoded salvo `-0.30 sensors + hud_trip` with probabilistic-deterministic (seeded!) kinetic/thermal hit allocation targeting exposed subsystems:
     - `radiators` hit degrades cooling capacity; `sensors` hit degrades `eff`; `pd_turret` hit drops PD cooldown/ammo feed; `drive_a/b` hit trips/damages thrust bank.
     - NPC neutralization occurs naturally when `drive` and `pd_turret` or `reactor` reach `OFFLINE/DESTROYED` (`mission_kill`), triggering surrender/adrift behavior rather than an arbitrary `hp == 0` counter.
3. **Countermeasures (`flares / chaff`):** `ops` `launch_countermeasure` releases timed thermal/RF decoys (`cm_ammo`) that spoof/pull incoming salvo guidance for bounded duration when deployed along lateral RCS EVADE vectors.

### Step 4 · Physical Salvage / Tow Tether (`flight_lab/tether.py`, `rescue_01`)
1. Extend `rescue_01` beyond passive `dwell_ticks` (`30 m`) to include optional/staged **physical tether lock** inside `15 m`, `< 0.35 m/s` relative speed:
   - `tether attach` couples ship and stranded vessel mass/inertia via a damped finite-length spring-cable (`rest_length_m = 12.0`, `max_tension_n`) — towing a tumbling/heavy hull visibly shifts center of pull, requiring gentle low-G burns (`> 0.6G` risks cable snap `tether_snapped`!) and lateral RCS trim to stabilize spin before hauling to a safe zone.

## 3. Acceptance & Verification Matrix

| Gate | Automated / Scripted Proof (`make expanse-smoke` + `flight-test`) |
|---|---|
| Torque & conservation | Constant RCS rotational torque matches analytical `ω = (τ/I)t`; `SAS ON` arrests spin to `< 1e-3 rad/s`; RCS fuel ledger accounts cleanly for both translation and rotation; `v=1` (`flight_lab_01`) untouched. |
| `60 km` flip-and-burn | Scripted `expanse_transit_01` executes `1.2G` flip-burn across `60 km`, handles `t_flip` inertia lead, and brakes cleanly inside `< 25 m`, `< 0.5 m/s` within 3 minutes wall-clock (`30/120 FPS` replay exact). |
| Thermal stealth & heatsink | Retracting radiators cuts ship IR detection range by `> 60%` while rising `heatsink_temp_k` triggers trip cleanly if unvented; redeploying restores cooling. |
| No-HP subsystem damage | `encounter_01` v3 finishes via `mission_kill` (`reactor` or `drive + pd` disabled) with zero `hp` field in ship/contact state; player salvos degrade specific targeted subsystems recoverable via Engineering breakers/isolation. |
| Physical tow tether | `rescue_01` v3 verifies coupled tether tow force, excessive thrust (`> max_tension_n`) cable snap fault, and stabilized haul arrival. |
