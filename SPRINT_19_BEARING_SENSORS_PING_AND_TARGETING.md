# Sprint 19 · Passive IR `BEARING_ONLY` Contacts, Active LIDAR `PING` Sweep, Subsystem Targeting & 3D Holotable Pulse

Status: **IMPLEMENTED LOCALLY — PENDING CLEAN-COMMIT VERIFICATION (`ADR-023`; upgrades long-range sector sensing and tactical fire control with Fog-of-War-honest passive `BEARING_ONLY` IR directional lines, capacitor-costed active LIDAR `PING` sweep pulses with signature trade-off, called-shot `target_subsystem` railgun/torpedo precision, top compass bearing ticks, 3D expanding holotable ping rings, and `OpsPanel` / `HelmPlotPanel` / ShipOS controls). Physical Dual-VKB plug-in, human UAT, live Antigravity SDK UAT, and independent Astra review remain `NOT RUN / PENDING`.**

## 1. Outcome & Scope
Make long-range Expanse belt awareness and tactical combat genuinely sensor- and system-driven without violating Python truth ownership or Fog-of-War honesty:

- **Passive `BEARING_ONLY` IR Detection & Active LIDAR `PING` (`flight_lab/sensors.py`, `flight_lab/fleet.py`, `flight_lab/shipos.py`):**
  1. Unoccluded non-nav-aid contacts beyond nominal lock range but within `7.5x` (`~33.75 km * eff * emission`) emit `BEARING_ONLY` tracks (`lost: true`, `bearing_only: true`, normalized `bearing_unit`, `emission_band: "TORCH"|"MED"|"LOW"`, `range_m: null`, `velocity_mps: [0,0,0]`, `subsystems: null`).
  2. Cold-running stealth suppression or planetoid LOS occlusion drops contacts cleanly to `LOST` without leaking range or position.
  3. Triggering `sensor_ping` (ShipOS `ping`, Ops `LIDAR PING`, or Helm holotable `PING`) requires healthy sensors and `1.0 MJ` from `pd_capacitor_mj`, enforces `ping_cooling` (`300` ticks cooldown), spikes `ship_emission` (`2.5`) and `ir_signature_kw` (`+22 kW`, enemy IR detect floor `>= 9.5 km`) for `180` ticks (`3.0 s`), and expands `detect_range` to `10.0x` so distant sector contacts resolve cleanly to `LOCKED` before decaying back when the pulse ends.
- **Called-Shot Subsystem Targeting (`flight_lab/subsystems.py`, `flight_lab/fleet.py`, `flight_lab/simulation.py`, `flight_lab/shipos.py`):**
  1. Adds `ops` action `target_subsystem` and ShipOS `targetsub <auto|drive_a|drive_b|reactor|radiators|sensors|pd_turret|rcs_quad>` (`AUTO` clears back to heuristic prioritization).
  2. Stamps `target_subsystem` onto launched forward railgun slugs and guided torpedoes; kinetic and torpedo impacts apply targeted damage to the selected active subsystem node on both NPC contacts and PvP player hulls.
  3. Persists `sensor_ping_ticks`, `sensor_ping_cooldown_ticks`, and `target_subsystem` cleanly across `export_state(continuous=True)` checkpoints.
- **3D Holotable Pulse Wave, Bearing Rays, Compass Ticks & Ops UI (`cockpit/spatial_plot_3d.gd`, `cockpit/ops_map_3d.gd`, `cockpit/instruments.gd`, `cockpit/ops_panel.gd`, `cockpit/helm_plot_panel.gd`, `cockpit/helm.gd`):**
  1. Both `SpatialPlot3D` and `OpsMap3D` render `BEARING_ONLY` amber/crimson directional rays with rim markers and animate an expanding cyan LIDAR sweep ring (`TorusMesh`) while `sensor_ping_ticks > 0`.
  2. Top 360° compass tape adds `BEARING_ONLY` contact triangles, HUD track status renders `BRG xxx° (<band>)`, `OpsPanel` exposes `LIDAR PING` (with live cooldown countdown) and `SUB: <subsys>` cycler alongside `[BRG]` contact status, and `HelmPlotPanel` adds a compact top-bar `PING` trigger (`FOCUS_NONE`).

## 2. Acceptance Matrix

| Gate | Required Proof |
|---|---|
| `BEARING_ONLY`, LIDAR `PING`, subsystem targeting & replay | `tests/test_s19_sensors_and_targeting.py` proves `BEARING_ONLY` FoW honesty (`range_m=None`), cold-stealth & `ceres_rock` LOS suppression, `sensor_ping` capacitor/cooldown/IR trade-off & `180`-tick decay, `target_subsystem` railgun & torpedo precision on NPC + PvP ships + continuous checkpoint parity, and live Wire `v=3` `ShipOSClient` (`ping`, `targetsub`) + `replay()`. |
| Native 3D rays, ping sweep & Ops controls (`test_cockpit.gd`) | `cockpit/tests/test_cockpit.gd` verifies `OpsMap3D` & `SpatialPlot3D` `BEARING_ONLY` rays + LIDAR ping ring, `OpsPanel` `LIDAR PING`/`SUBSYS` emission & `[BRG]` formatting, and `HelmPlotPanel` `SWP` + `ping_requested` with `0` `SCRIPT ERROR`s. |
| Visual RTX 3060 verification & full regression parity | `DISPLAY=:0.0` (`--rendering-driver vulkan`) captures on `sector_01` confirm `BEARING_ONLY` directional rays + active LIDAR pulse sweep ring (`s19_bearing_and_ping.png`) and `F7` `OpsPanel` `LIDAR PING`/`SUBSYS` UI (`s19_ops_targeting.png`); `make flight-test`, `test_cockpit.gd`, and all 7 native smoke suites pass on committed `main` with `clean_worktree: true`. |
