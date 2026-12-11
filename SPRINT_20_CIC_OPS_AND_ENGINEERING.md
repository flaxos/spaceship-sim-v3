# Sprint 20 · Rocinante CIC Ops & Engineering Consoles (`ADR-024`)

Status: **IMPLEMENTED LOCALLY — PENDING CLEAN-COMMIT VERIFICATION (`ADR-024`; upgrades `OpsPanel`, `OpsMap3D`, and `EngineeringPanel` to two-column *Rocinante*-style CIC consoles with interactive holomap contact picking & orbit, clickable contact roster, fire-control boresight/subsystem matrix, `EngMeters` visual gauges, interactive hull subsystem patch schematic, and mutually-exclusive non-overlapping `F6`/`F7`/`F11` bridge drawer switching inside `1280×760`). Physical Dual-VKB plug-in, human UAT, live Antigravity SDK UAT, and independent Astra review remain `NOT RUN / PENDING`.**

## Why Sprint 20 was needed

Sprints 17–19 upgraded **Helm** into a full 3D spatial CIC bridge (`HelmNavPanel`, `HelmPlotPanel`, compass tape, `SpatialPlot3D`), leaving `Ops` and `Engineering` as narrow single-column button lists that overlapped the right CIC wing when opened together and overflowed the right viewport edge at `1280×720`/`1280×760`.

## Delivered capabilities

1. **Interactive 3D Tactical Holomap ([`cockpit/ops_map_3d.gd`](cockpit/ops_map_3d.gd)):**
   - Left-drag 3D `ORB` orbit (`_custom_cam`), mouse-wheel zoom cycling, and `VIEW` cycling (`ISO` / `TOP` / `SIDE`).
   - Direct click picking (`pick_at()` / `contact_picked` signal) projecting visible tracks onto viewport space without rebuilding geometry on clicks.
2. **Rocinante `Ops / Tactical` CIC Console ([`cockpit/ops_panel.gd`](cockpit/ops_panel.gd)):**
   - Clean 2-column `720×424` layout (fits inside `1280×760` with zero clipping).
   - **Left column:** Interactive `OpsMap3D`, custom `_BoreGauge` (boresight error bar + `RL` / `TRP` / `PD` / `CM` readiness), direct clickable subsystem targeting row (`AUTO`, `DA`, `RC`, `PD`, `SN`, `RD`, `CS`) tinted by locked-target subsystem health, plus compact Policy and Weapons/Map rows.
   - **Right column:** In-place-updated clickable **Contact & Threat Roster** (`[LOCKED|BRG|OCC]`, range / bearing, closing speed `CLS`), sector/contract/cruise bar, and valid wingman orders (`WNG ESC`, `WNG DCK`, `WNG MAN`).
3. **Rocinante `Engineering` CIC Console ([`cockpit/eng_meters.gd`](cockpit/eng_meters.gd) + [`cockpit/engineering_panel.gd`](cockpit/engineering_panel.gd)):**
   - Custom-drawn 5-band **`EngMeters`** instrument block (`HELM THRUST` req/cap/deliv, `REACTOR BUS` split, `THERMAL / IR` + warn/sink bars, `MAIN FUEL / dV`, `RCS & CREW G`).
   - Two-column `700×424` layout featuring an **Interactive Hull Subsystem Schematic** (`SENSORS`/`RCS`, `PD TUR`/`REACTOR`/`RAD`, `DRIVE A`/`DRIVE B`) where clicking any node triggers `field_patch`, plus Standby policy, Berth services, and bus/breaker controls.
4. **Non-Overlapping Station Drawer Switching & 3D Monitor Sync ([`cockpit/helm.gd`](cockpit/helm.gd), [`cockpit/flight_view.gd`](cockpit/flight_view.gd)):**
   - `_toggle_station_panel` cleanly alternates between `HelmPlotPanel` (default Helm CIC right wing), `EngineeringPanel` (`F6`), and `OpsPanel` (`F7`), while tinting active CIC top-dock pills (`CIC`, `ENG`, `OPS`, `SHIPOS`, `HOTAS`) and sizing internal 3D bridge console `SubViewport`s to `700×424` / `720×424`.

## Architecture boundaries preserved

- Purely presentation/UI changes inside `cockpit/`: Python simulation owns 100% of state, wire protocol `v=2`/`v=3` stays untouched, and `--station engineering` / `--station ops` solo companion centering remains intact.
