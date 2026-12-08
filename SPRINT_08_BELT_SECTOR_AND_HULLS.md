# Sprint 8 · Belt Sector Sandbox, Declarative Hulls & Persistence

Status: **IMPLEMENTED LOCALLY (Phase 2 Wave 3 · automated `flight-test`, `test_cockpit.gd`, and headless `make sector-smoke` pass; human/HOTAS UAT & Astra timing review pending, per [DECISIONS.md](DECISIONS.md) `ADR-012` & [HORIZON_ARCHITECTURE.md](HORIZON_ARCHITECTURE.md)).**

## 1. Outcome & Scope
Transform discrete resettable exercises into a repeatable **multi-station Belt Sector sandbox** across distinct player/NPC hull classes while keeping every physics & seat-authority invariant intact:
- **Declarative Ship Hulls (`flight_lab/hulls/*.json`):** Separate hull architecture (`lab_courier`, `heavy_tug`, `corvette_escort`) from mission placement.
- **Connected Local Belt Sector (`sector_01`):** Multiple named Belt stations & beacons (`tycho_depot`, `ceres_relay`, `pallas_refinery`, `dead_rock_salvage`) spanning `30–180 km` legs with optional localized orbital gravity wells.
- **Docking Loop & Persistent Contract State:** Hard-latching at a friendly station unlocks authentic **refuel / coolant refill / repair / contract turn-in / hull switch** inside authoritative Python, allowing multi-leg outings to end only on ship destruction or crew save/retire.
- **Zero-Cheat Safe Cruise Compression & Sector Host:** Fast-forward long empty inertial legs safely under deterministic rules while hardening `flight_lab.host` for persistent multi-session crew play.

## 2. Architecture & Build Order

### Step 1 · Declarative Hull Schema (`flight_lab/hulls/schema.py`, `flight_lab/hulls/manifests/*.json`)
Close V2 `#397` permanently across multiple ship archetypes:
1. **Validated hull manifest fields:**
   - `hull_id`, `role_class` (`courier | tug | escort`), `dry_mass_kg`, `inertia_diag_kg_m2` (`[Ix, Iy, Iz]`), `main_fuel_cap_kg`, `rcs_fuel_cap_kg`, `main_max_n`, `main_ve`, `rcs_max_n`, `rcs_torque_nm`, `max_safe_g`, `reactor_max_mw`, `heatsink_max_k`, `radiator_area_m2`, `banks`, `hardpoints` (`pd_turrets`, `cm_racks`, `tether_winch`), `enabled_seats`.
   - Startup validator verifies scenario constraints match hull capabilities (e.g., rejects a `rescue_tether` contract on a hull lacking `tether_winch`, or `ENGAGE_AUTHORIZED` without `pd_turrets` / offensive mounts).
2. **Baseline hulls:**
   - `lab_courier`: balanced starter courier (`1,000 kg` dry+wet options, `1.5G` torch, dual banks, tether winch).
   - `heavy_tug`: high inertia (`2,800 kg`), massive fuel reserves & high-tension winch, lower `0.8G` acceleration — rewards throttle/heat planning when hauling wrecks.
   - `corvette_escort`: `2.5G` high-heat torch, dual PD capacitors, high-gain active radar — demands tight crew coordination between Helm, Engineering, and Ops.

### Step 2 · Localized Orbital Gravity & Symplectic Integration (`flight_lab/gravity.py`, `flight_lab/motion.py`)
1. **Optional `GravitySource` list (`mu`, `position_m`, `radius_m`, `soi_radius_m`):**
   - Existing Sprint 1–7 exercises retain `gravity_sources = []` (`mu = 0`) so flat-patch analytic tests remain bit-for-bit identical.
   - Belt Sector bodies (`station_asteroid` low-mu wells or orbital anchor frame) integrate via fixed `60 Hz` **Velocity Verlet** (`v_{1/2} = v + 0.5*(a_grav + a_thrust)*dt`, `p' = p + v_{1/2}*dt`, `v' = v_{1/2} + 0.5*(a_grav' + a_thrust)*dt`), maintaining orbital energy stability without timestep bloat.
2. **Client-side reference frame selector & trajectory arc (`cockpit/instruments.gd`):**
   - Purely client-side visual predictor (`TARGET_REL | SECTOR_INERTIAL | BODY_ORBIT`) plotting short ballistic arc + flip-point marker using public snapshots and known static `gravity_sources` metadata sent in `hello`.

### Step 3 · Multi-Station Belt Sector (`sector_01`), Dock Services & Contracts (`flight_lab/sector.py`)
1. **Sector topology (`30–180 km`):**
   - Multiple docked stations/depots (`type: "station_berth"`) plus dynamic roaming contacts (`freighter`, `strander`, `raider_patrol`) updating on the single `60 Hz` tick.
   - **Docking persistence on `HARD_LATCH`:** Landing at a friendly `station_berth` lets Helm/Engineering run `service refuel|coolant|repair|rearm` via Station/ShipOS UI (taking explicit sim seconds rather than instant magic teleports!) and accept/complete dynamic sector contracts:
     - `haul_salvage`: transit to drifting wreck -> tether stabilize -> haul back to `tycho_depot` berth within deadline.
     - `contested_delivery`: carry urgent reactor spare past a `raider_patrol` using `SILENT_COAST` heatsink stealth or Ops `DEFEND_POINT`.
     - `distress_escort`: intercept failing shuttle -> transfer coolant/repair or tow out of hazard zone.
2. **Explicit Safe Cruise Compression (`cruise_skip`):**
   - During long `50–150 km` mid-leg coasts with `throttle == 0`, `sas_enabled == True`, `dock_state == "FREE"`, zero `incoming` salvos, and zero active thermal lockouts:
     - `helm` (or crew vote when `--crew` is active) can toggle `cruise_skip(rate=4x|8x)` — which executes **deterministic sub-tick steps in Python** (`steps_per_wall_tick = rate` up to frame CPU budget, never skipping physics math!) and **instantly drops back to `1x`** on any pilot input, assist phase transition (`FLIP`), sensor contact change, or `ALERT`!

### Step 4 · Persistent Host State & Pre-PvP Separation (`flight_lab/host.py`)
1. Keep **single-player/coop Belt Sector** cleanly layered ahead of Horizon's **Multi-Ship PvP**:
   - Add `--sector-save <json>` snapshot checkpointing **only on `HARD_LATCH` or explicit pause-save** (saving authoritative hull state, reserves, contracts, and RNG seed cleanly, avoiding brittle mid-burn sub-tick desync until full continuous serialization is needed in Horizon).
   - Keep zero-trust fog-of-war snapshot structure (`self` internals + `tracks` sensor views) ready so expanding from `1` player ship + NPCs (`Sprint 8`) to `N` player-crewed ships (`Horizon §3`) requires zero protocol redesign.

## 3. Acceptance & Verification Matrix

| Gate | Required Proof (`make sector-smoke` + `flight-test`) |
|---|---|
| Multi-hull schema validation | All 3 hulls (`lab_courier`, `heavy_tug`, `corvette_escort`) validate and enforce capability constraints (`tether`, `pd_turrets`) at tick 0 before sim start. |
| Orbital energy & backwards parity | Symplectic Verlet conserves orbital energy within tolerance across `36,000` ticks (`10 min` orbit) when unpowered; `mu=0` fixtures match S1–S5 hashes identically. |
| Multi-leg sector loop | Scripted crew (`helm` + `engineering` + `ops`) undocks from Station A -> transits `40 km` at `4x` safe-cruise coast (breaking cleanly on contact alert) -> tethers salvage -> docks at Station B -> refuels/repairs -> completes contract -> checkpoint reloads identically. |
| LAN & ShipOS parity | `flight_lab.host --scenario sector_01 --crew --join-token` serves 3 Godot stations + `shipos_cli` identically across all shared fields, reconnects, and `30/120 FPS` parity checks. |
