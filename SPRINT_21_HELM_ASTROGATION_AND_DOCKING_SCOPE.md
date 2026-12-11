# Sprint 21 · Helm Click-to-Plot Holotable, Burn Timeline & Terminal Docking Scope (`ADR-025`)

Status: **IMPLEMENTED LOCALLY — PENDING CLEAN-COMMIT VERIFICATION (`ADR-025`; adds click-to-select & click-to-stage ecliptic destinations / right-click or Shift-click `via` waypoints directly on `SpatialPlot3D`, a visual brachistochrone `BurnTimeline` flip/Δv/G-stress strip inside `HelmPlotPanel`, and an automatic terminal `DockingScope` RCS translation/corridor reticle inside 250 m / `DOCK_ALIGN` / `HARD_LATCH`). Physical Dual-VKB plug-in, human UAT, live Antigravity SDK UAT, and independent Astra review remain `NOT RUN / PENDING`.**

## Delivered capabilities

1. **Click-to-Plot 3D Holotable ([`cockpit/spatial_plot_3d.gd`](cockpit/spatial_plot_3d.gd), [`cockpit/helm_plot_panel.gd`](cockpit/helm_plot_panel.gd)):**
   - Distinguishes short clicks (`< 5 px` drag) from camera `ORB` drags so clicking never jostles view orientation.
   - Left-click on a 3D target pip selects that target (`target_picked`) and updates destination; left-click on the ecliptic plane intersects the `y = 0` plane (`coord_picked`) and sets `CUSTOM XYZ` snapped to `10 m`; Shift-click or right-click drops a `via` waypoint (`<= 4`) and stages an updated `plot_course` preview.
2. **Visual Burn-Timeline & Flip Strip ([`cockpit/burn_timeline.gd`](cockpit/burn_timeline.gd)):**
   - Embedded inside `HelmPlotPanel` (`52 px` compact bar), drawing `ACCEL` / `FLIP` diamond / `BRAKE` segments (switching cleanly to single-leg `FLYBY`), live transit marker, Δv budget bar (`INSUFFICIENT_FUEL` alert coloring), and `G-LOC` / peak-G badge.
3. **Terminal RCS Docking Alignment Scope ([`cockpit/docking_scope.gd`](cockpit/docking_scope.gd), [`cockpit/helm.gd`](cockpit/helm.gd)):**
   - Automatically appears centered between `HelmNavPanel` and `HelmPlotPanel` when `dock_state != "FREE"`, `assist_mode == "DOCK_ALIGN"`, or range to `berth_position_m <= 250 m` (hidden when `ShipOS` or `F6`/`F7` drawers are open).
   - Projects berth lateral offset into ship-body `(right, up)` axes with transverse drift vector, concentric `0.75 m` safe latch corridor ring, right-edge closing-speed bar (`0.35 m/s` green / `0.65 m/s` impact limit), angle/roll error readout, and `[L] LATCH` readiness cue.
