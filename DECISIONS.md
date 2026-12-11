# Architecture Decision Records (DECISIONS)

Tracks cross-sprint rules and architectural choices. **Accepted** decisions govern the active codebase; **Proposed** decisions require Flax's review (with Astra xhigh contract review) before the dependent sprint starts.

| ID | Sprint | Status | Title & decision summary |
|---|---|---|---|
| ADR-000 | S0/S1 | **Accepted** | Authoritative 60 Hz Python simulation (`flight_lab`), thin Godot 4.4 GL Compatibility client (`cockpit`), NDJSON loopback TCP v1, `C(x,y,z) = (-y,z,-x)` boundary conversion, 20 Hz + urgent snapshots, 50 ms delayed slerp, 250 ms stale freeze. |
| ADR-001 | S1 | **Accepted** | Synthetic manual-flight fixture `flight_lab_01`: fixed `1,000 kg` mass, `1,000 N` main drive with `120 s` reserve, `100 N` RCS with `60 s` reserve, kinematic `pi/6 rad/s` rotation costing neither reserve. |
| ADR-002 | S1 Exit | **Proposed (provisional active)** | Confirm or tune provisional arrival thresholds (`25 m` radius, `< 0.5 m/s` relative speed, `180` consecutive ticks dwell) after human keyboard UAT on `make cockpit`. |
| ADR-003 | S2 | **Implemented locally (pending UAT / Astra review)** | Coupled mass, propellant, power, and thermal law (`flight_lab_02`). |
| ADR-004 | S2 | **Implemented locally (pending UAT / Astra review)** | Flight-assist manual takeover and interruption semantics. |
| ADR-005 | S2 | **Implemented locally (pending UAT / Astra review)** | Wire protocol `v=2` extension and ShipOS terminal adapter path. |
| ADR-006 | S3 | **Implemented locally (pending UAT / Astra review)** | Multi-seat network security boundary and Engineering client form factor. |
| ADR-007 | S5 | **Implemented locally (pending UAT / Astra review)** | Sensor uncertainty and Command Policy combat/defense abstraction. |
| ADR-008 | S6 | **Implemented locally (pending UAT / Astra review)** | Hybrid *Expanse* sector scale (`20–150 km` + `1–4 km`), torch drive thrust/Isp, rigid-body RCS torque inertia + `SAS` damping (`expanse_transit_01`). |
| ADR-009 | S6 | **Implemented locally (pending UAT / Astra review)** | Replaced abstract NPC `hp` with symmetric physical subsystem mission-kills (`drive`, `reactor`, `sensors`, `pd_turret`, `radiators`, `rcs_quad`) + `accel_g` stress. |
| ADR-010 | S7 | **Implemented locally (pending UAT / Astra review)** | Keep 3 seats (`Helm+Nav`, `Engineering`, `Ops`), deterministic `Engineering Standby Policies`, ShipOS chat & confirmed phrase preview, plus manual Expanse RCS `FLIP_RETROGRADE`/`ALIGN_TARGET` and hull-fixed (0° gimbal) spinal railgun (`FIXED_FORWARD`). |
| ADR-011 | S6/S7 | **Implemented locally (pending UAT / Astra review)** | Retractable stealth radiators / heatsink soak, countermeasures, physical salvage/tow tethers (S6), and 3D `Ops` tactical sensor map (`ops_map_3d.gd`, S7). |
| ADR-012 | S7/S8 | **Implemented locally (pending UAT / Astra review)** | Enclosed 3D cockpit canopy + `SubViewport` panel mounts + Godot LAN (`--host`/`--token`) (S7), plus declarative `hulls/*.json`, Velocity Verlet gravity, connected `sector_01`, safe cruise compression, and dock checkpoints (S8). |
| ADR-013 | S9 | **Implemented locally (pending UAT / Astra review)** | Multi-ship fleet (`ShipActor` per hull on identical `60 Hz` rules), strict per-ship Fog-of-War snapshot & event filtering, shared sequence/token binding across `select_ship`, continuous mid-burn save/restore, and stdlib-only advisory `nl_bridge` hook. |
| ADR-014 | S10 | **Implemented locally (pending UAT / Astra review)** | Horizon Wire `v=3` (`hello` static metadata + safe `replaceable`-coalescing keyframe/delta streaming), non-blocking off-tick local-LLM HTTP `nl_bridge` adapter (`nl_proposal` deterministic replay injection), symmetric ship-to-ship tether reaction, and `LOST` contact beacon FOW closure. |
| ADR-015 | S11 | **Implemented locally (pending UAT / Astra review)** | Orbital autopilot `ORBIT_HOLD` + gravity feedforward assist & planetoid surface impact safety (`gravity.py`, `assist.py`, `fleet.py`), 2-iteration `6 km/s` ballistic lead solver in `forward_boresight` & `ALIGN_TARGET`, functional `[O]` HUD orbital frames, and client-side 3D planetoids/hull silhouettes/6-DOF RCS plumes/tow cable (`flight_view.gd`, `instruments.gd`). |
| ADR-016 | S12 | **Implemented locally (pending UAT / Astra review)** | Deterministic NPC tactical AI (`raider_expanse`, `escort_friendly` in `ai.py`), `gravity_bound` Verlet contact physics & `orbital_skirmish_01` (`simulation.py`, `schema.py`), full interactive Cockpit target/cruise/service/contract/fleet controls (`helm.gd`, `ops_panel.gd`, `engineering_panel.gd`), HUD CPA intercept box, and 3D berth collar + countermeasure flare rendering (`flight_view.gd`, `instruments.gd`). |
| ADR-017 | S13 | **Implemented locally (pending UAT / Astra review)** | Hill differential-gravity orbital rendezvous & docking (`g_rel` in `assist.py`), active decoy CM sensor-track spoofing (`sensors.py`, `fleet.py`, `simulation.py`), `[I]` `DOCK_ALIGN` & `[;]` alert acknowledgment (`helm.gd`, `shipos_panel.gd`), and HUD alert strip / subsystem health / orbital altitude instrumentation (`instruments.gd`). |
| ADR-018 | S14 | **Implemented locally (pending UAT / Astra review)** | Planetoid solid-body LOS occlusion (`gravity.py`, `sensors.py`, `ai.py`), Verlet gravity-curved railgun projectiles + tidal lead drop (`simulation.py`, `policy.py`), symmetric forward-ejected guided torpedo salvos with CM/PD counterplay (`systems.py`, `fleet.py`, `simulation.py`, `hulls/`), `V3_STATIC_SHIP_KEYS` `torpedo_ammo_cap`, and Cockpit service/torpedo/holomap telemetry sync (`cockpit/`). |
| ADR-019 | S15 | **Implemented locally (pending UAT / Astra review)** | Underway Engineering `field_patch` recovery (`0.75` cap on non-destroyed subsystems), Expanse `crew_stress` warning + `g_loc` sustained overdrive drive cap (`systems.py`, `fleet.py`), opt-in same-faction `wingman` standing orders yielding on human `helm` claim (`fleet.py`, `simulation.py`, `ops_panel.gd`), `main_max_n` static Wire `v=3` key + client Brachistochrone `BRK` margin HUD & 3D weapon FX (`cockpit/`). |
| ADR-020 | S16 | **Implemented locally (pending UAT / Astra review)** | Opt-in lazy-imported Google Antigravity SDK `nl_bridge` translator (`agy_bridge.py`) + standalone TCP `Engineering`/`Ops` AI crewmate sidecar (`tools/agy_crew_agent.py`) locked by `policy.deny_all()`, explicit allowlists, `BudgetConfig`, loopback URL checks, and offline replay parity. |
| ADR-021 | S17 | **Implemented locally (pending UAT / Astra review)** | Rocinante CIC Helm Bridge, 3D Spatial Awareness, Heading Director & Course Plotter: clockwise navigation compass (`attitude_euler_deg`), `SET_HEADING`/`ALIGN_PROGRADE`/`PLOT_COURSE` (`RENDEZVOUS|FLYBY|ORBIT|DOCK`, throttle cap, staged while cut, armed/cut-guarded execution), `Navball` + `SpatialPlot3D` flanking CIC panels (`F11`) & 360° compass tape (`cockpit/`). |

---

## ADR-002 · Arrival threshold calibration (Sprint 1 exit gate)
- **Status:** Proposed (provisional values active in `flight_lab/engine.py`).
- **Context:** `flight_lab_01` currently defines finish as `distance <= 25 m` and `speed < 0.5 m/s` for `180` ticks (`3 s`). Timed automated tests finish cleanly (`2.04 m`, `0.017 m/s`), but human manual braking on keyboard/HOTAS has not yet been playtested.
- **Decision needed:** After human UAT, Flax confirms `(25 m, 0.5 m/s, 180 ticks)` or tunes them before Sprint 2's `GOTO_APPROACH` controller targets the same envelope.

## ADR-003 · Propellant mass coupling, power bus, and drive thermal model (Sprint 2)
- **Status:** Proposed (required before Sprint 2 code).
- **Context:** Sprint 1 intentionally froze mass at `1,000 kg` using abstract effort-seconds. Sprint 2 introduces real stakes where Engineering/Helm margins matter (`GDD.md`: *"A hot drive underperforms; ... Preserve 3D inertia, mass ... finite resources, power/thermal budgets"*).
- **Options:**
  1. **Real mass-depleting propellant (`kg`) + Isp + thermal/power coupling (Recommended):**
     - `mass(t) = dry_mass_kg + main_fuel_kg(t) + rcs_fuel_kg(t)` (e.g., `850 kg` dry + `120 kg` drive + `30 kg` RCS = `1,000 kg` wet at launch so early handling matches `flight_lab_01`, while late-mission dry mass increases acceleration `F/m(t)`!).
     - Fuel burn `dm/dt = delivered_thrust_n / v_exhaust`, zero when cut or zero-delivered.
     - Reactor/bus cap clamps `power_available_frac`; drive temperature `T` heats with `delivered^2` (or `delivered`) and cools via active/passive radiator flux, applying a deterministic soft derating ramp above `T_warn` and hard thermal trip at `T_trip`.
  2. **Fixed mass with separate fuel kg + thermal cap:** Simpler integration tests, but hides rocket mass-ratio feel (`Tsiolkovsky` acceleration change as tanks empty).
- **Impact:** Affects `SIM_CONTRACT.md`, `flight_lab/engine.py`, snapshot schema, and `assist` burn/braking predictions (assist must account for `m(t)` or re-integrate!).

## ADR-004 · Manual takeover semantics while flight assist is active (Sprint 2)
- **Status:** Proposed (Flax decision required per `INPUT_AND_ASSIST.md` line 34).
- **Context:** When an assisted transit (`GOTO`, `HOLD`, `BRAKE`) is active and the pilot touches controls, the transition must be unambiguous, safe against accidental micro-jitter, and identical in authority rules to manual flight.
- **Options:**
  1. **Axis Override -> Manual + Dedicated `Space` Hard Cut (Recommended):**
     - `Space` **always** cancels assist, latches `cut`, zeroes all outputs on that tick, and requires neutral re-arm.
     - Pressing any manual rotation/RCS/throttle key, or moving a calibrated HOTAS axis past a deliberate takeover deadzone (e.g. `> 12%` deflection or throttle delta `> 5%` held for `2` ticks), immediately exits assist to `MANUAL` with a visible `"MANUAL TAKEOVER"` event/tone — never fighting the pilot.
  2. **Explicit Mode Button Only (`Space` cuts; sticks ignored during assist):** Prevents accidental bump overrides, but violates instinctive *"grab the stick to take over"* cockpit feel.
- **Impact:** Governs `flight_lab/pilot.py`, `cockpit/pilot_input.gd`, and `SPRINT_02` takeover acceptance tests.

## ADR-005 · Wire protocol `v=2` & ShipOS command path (Sprint 2)
- **Status:** Proposed.
- **Context:** Wire `v=1` validates exact field sets (`ENVELOPE_FIELDS | DEMAND_FIELDS`), rejecting unknown fields (`unknown_fields`). Adding assist orders, ShipOS typed commands, and power/thermal telemetry requires evolving the wire cleanly without breaking strict validation.
- **Options:**
  1. **Explicit `v=2` strict schema + unified `command` / `order` types (Recommended):** Keep `v=1` strictness philosophy (reject unknown fields, non-finite floats, duplicate keys), bump `VERSION = 2` for Sprint 2+, add explicit request types (`assist`, `abort_assist`, `shipos`, and in S3 `power_set`, `handoff`) and expanded typed snapshot fields. Keep an internal `ShipOS` parser in Python so **both** the Godot terminal drawer and a headless CLI/test client share the exact parser, help text, and authority errors.
  2. **Optional extension dict in `v=1`:** Weakens strict boundary validation.
- **Impact:** `flight_lab/wire.py`, `cockpit/local_link.gd`, and all smoke harnesses.

## ADR-006 · Multi-seat networking boundary & second station client (Sprint 3)
- **Status:** Proposed.
- **Context:** Sprint 3 puts two real people (`Helm` and `Engineering`) on one ship. Loopback-only (`127.0.0.1`) suffices for single-machine split tests, whereas two physical devices on a home LAN need an explicit host listener without violating the "no unauthenticated public listener" guardrail.
- **Decision points:**
  1. Keep `127.0.0.1` default; allow `--bind <lan-ip>` **only** when `--join-token <secret>` (or auto-generated one-time local token printed to host stdout, never logged in committed files) is supplied, verified on a `hello`/`auth` handshake before seat claims.
  2. Ship the `Engineering` station first as a Godot `Control` scene (`make station ROLE=engineering` or cockpit tab), keeping the same protocol clean enough to evaluate a lightweight browser client later **only** if two-device testing shows Godot binary friction for friends.

## ADR-007 · Sensor degradation & Command Policy abstraction (Sprint 5)
- **Status:** Proposed.
- **Context:** `GDD.md` requires failed sensors to actually change what a station knows, and tactical orders (`"defend us"`, `"engage that contact"`) to run through deterministic policies with visible authorization, rather than arcade manual turrets or omniscient radar.
- **Decision points:** Define emission signatures (drive thermal plume + active radar ping), track confidence decay when sensors are damaged/unpowered, and limit Sprint 5 combat to deterministic policy engagement (PD bursts / countermeasure / guided intercept envelope) so `Helm + Engineering + Ops` remain cohesive.

---

## Phase 2 / Sprint 6–8 Implementation & Aligned Direction (`ADR-008` through `ADR-012`)

- **Status:** Sprints 6–8 (`ADR-008` through `ADR-012`, covering rigid-body Expanse torch & RCS flip/align, fixed 0°-gimbal forward railgun, standby policies, chat/phrase preview, 3D Ops holomap, 3D enclosed cockpit `SubViewport` panels, declarative `hulls/*.json`, Velocity Verlet localized gravity, `sector_01`, timed dock services, `4x`/`8x` safe cruise skip, and sector checkpoints) are implemented locally on `v=2` (pending human/HOTAS UAT & Astra timing/physics review); Horizon multi-ship PvP and companion specs remain aligned runway architecture.
- **`ADR-008` (Hybrid *Expanse* scale & torque physics):** Keep `flight_lab_01` intact (`1,000 kg / 1,000 N`) as the Sprint 1 benchmark fixture. Next physics slice adds rigid-body rotational inertia tensor + RCS torque arm + propellant consumption for rotation + toggleable `SAS` damping, alongside `0.5G–2.5G` torch sectors (`20–150 km` flip-and-burn leg feeding `1–4 km` terminal RCS/docking).
- **`ADR-009` (Symmetric subsystem mission-kills):** Remove `hp` counters (`corsair_01` `hp=2`) and fixed salvo penalties in favor of component health/states (`drive`, `reactor/power`, `sensors`, `PD turret`) across both player and NPC hulls plus G-load/thermal hull stress.
- **`ADR-010` (3-seat solo standby + ShipOS phrase confirm):** Keep 3 seats (`Helm` owns Nav/burn execution), add deterministic **Engineering Standby Policies** (`THERMAL_SAFE`, `COMBAT_POWER`), synced ShipOS crew chat (`say ...`), and forgiving local command-phrase preview/confirm (`[ENTER]`) ahead of any Horizon optional LLM sidecar.
- **`ADR-011` (Thermal stealth, tethers & 3D Ops map):** Add retractable radiators (IR stealth vs internal heat soak), countermeasures, a 3D tactical sensor map for `Ops`, and physical salvage/tow tethers (`rescue_01`).
- **`ADR-012` (3D cockpit monitors & Belt Sector sandbox):** Prioritize enclosed 3D cockpit (`SubViewport` mounts of existing panels) + Godot LAN (`--host`/`--token`) before web/Android companion stations, and connect contracts into a local Belt Sector sandbox (`hulls/*.json`, optional orbital gravity, dock refuel/repair) ahead of multi-ship PvP.
- **`ADR-013` (Horizon multi-ship fleet, Fog-of-War & continuous save):** Run every ship in `"ships": [...]` scenarios (`fleet_coop_01`, `skirmish_pvp_01`) through identical `ShipActor` simulation rules and per-ship independent dead-man timers; strip global `"fleet"` data over TCP via `snapshot_for(ship_id)` and ship-scoped events; keep sequence consumption and token auth shared across `select_ship`; support opt-in `continuous=True` mid-burn checkpoints without changing S8 dock-save enforcement; expose stdlib-only advisory `nl_bridge` translation strictly through confirmed `draft_plan` previews.
- **`ADR-019` (Sprint 15 recovery, G-LOC envelope, flip HUD & wingman orders):** Keep docked `repair` exclusive for `1.0` full overhauls and `DESTROYED` (`0.0`) rebuilds while adding `90`-tick Engineering `field_patch` (`<= 0.75`); latch `g_loc_active` (`0.25` drive cap) at `crew_stress >= 0.99` until `<= 0.65`; restrict `fleet_order` autonomy to unclaimed same-faction wingmen under identical ship physics (yielding immediately on human `helm` claim); expose `main_max_n` once in Wire `v=3` static metadata (`hello`) so HUD `BRK` margin calculation stays 100% read-only.
- **`ADR-020` (Sprint 16 opt-in Antigravity SDK `nl_bridge` & TCP AI crewmate sidecar):** Lazy-import `google.antigravity` and `pydantic` solely inside `agy_bridge.py` / `tools/agy_crew_agent.py` so zero mandatory runtime dependencies enter the core simulation; enforce `policy.deny_all()`, disabled subagents, bounded `BudgetConfig`, loopback URL guards on `local_openai`, default-unset Gemini model IDs, and mandatory `phrase_confirm` on off-tick structured `draft_plan` proposals; restrict external `ShipOSClient` AI crewmates strictly to `engineering` or `ops` (`helm` forbidden), seat-scoped ShipOS verb allowlists, fogged telemetry, immediate human yield, and deterministic offline `flight_lab.replay` parity.
- **`ADR-021` (Sprint 17 Rocinante CIC Helm Bridge, 3D Spatial Awareness & Course Plotter):** Keep Python as the sole owner of attitude targets and plotted trajectories via clockwise Euler helpers (`heading_deg`, `pitch_deg`, `roll_deg`), `SET_HEADING`/`ALIGN_PROGRADE`/`PLOT_COURSE` assist modes, and Wire `v=2`/`v=3` `set_heading` & `plot_course` requests; allow staging/clearing `plotted_course` (`execute=False`) while cut/docked while enforcing `armed`, `!docked_latched`, same-tick `cut` priority, and instant `manual_takeover` on execution; present orientation and 3D course depth natively through flanking `HelmNavPanel` (`Navball`), `HelmPlotPanel` (`SpatialPlot3D`), top 360° compass tape, and sensor-wall course overlays (`F11` toggle, auto-hidden on HUD blackout).
