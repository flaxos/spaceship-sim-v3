# Sprint 18 · Multi-Leg Waypoint Routing, Planetoid Hazard Avoidance, Interactive 3D Holotable & Dual-VKB Role Binding

Status: **IMPLEMENTED LOCALLY — PENDING CLEAN-COMMIT VERIFICATION (`ADR-022`; extends the Sprint 17 *Rocinante* CIC navigation deck with authoritative multi-leg `via` waypoints, planetoid safety-shell hazard warnings + tangent `AVOID` doglegs, interactive `SpatialPlot3D` mouse-orbit/zoom & planetoid spheres, and Dual-VKB GUID/role binding with explicit reconnect disambiguation in `F8`). Physical Dual-VKB hardware plug-in verification, human UAT, live Antigravity SDK UAT, and independent Astra review remain `NOT RUN / PENDING`.**

## 1. Outcome & Scope
Close the real-world navigation, spatial interaction, and hardware-readiness gaps right behind Sprint 17 without weakening Python simulation authority or desktop X11 stability:

- **Authoritative Multi-Leg Waypoints & Planetoid Clearance (`flight_lab/gravity.py`, `flight_lab/wire.py`, `flight_lab/assist.py`, `flight_lab/stations.py`, `flight_lab/fleet.py`, `flight_lab/simulation.py`, `flight_lab/shipos.py`):**
  1. `segment_clearance_hazard(p1, p2, sources, margin_factor=1.15, avoid_factor=1.45)` scans every plotted leg against localized `GravitySource` bodies, returning `(worst_src, min_clearance_m, suggested_via_m)` when a corridor intersects a `1.15x` safety shell and computing a deterministic tangent bypass point (`1.45x` radius).
  2. `V2_OPTIONAL_FIELDS = {"plot_course": frozenset({"via"})}` adds optional `via` (up to `4` finite 3D coordinates, strictly bounded in `[-1e8, 1e8]`, else `invalid_via`) while keeping all existing Sprint 17 clients compatible.
  3. `compute_course_plan(..., via_waypoints=(), gravity_sources=())` sums multi-leg range/Δv/fuel/ETA across `[position, *via, dest]`, flags `hazard_body` / `PLANETOID_HAZARD` (`feasible=False`) + `suggested_via_m`, and exports `via_waypoints_m`, `leg_index`, and `leg_count`.
  4. `FlightAssist.compute()` flies intermediate `via` legs with corner-aware speed pacing and off-axis braking capture before handing off to `ORBIT_HOLD`, `DOCK_ALIGN`, or final `PLOT_COURSE` arrival; mid-leg state (`course_via_waypoints`, `course_leg_index`) persists across `continuous=True` checkpoints.
  5. ShipOS adds `addwpt <x,y,z>`, `avoid`, and `clearwpt` verbs (stageable while cut/docked).
- **Interactive 3D CIC Holotable (`cockpit/spatial_plot_3d.gd`, `cockpit/helm_plot_panel.gd`, `cockpit/instruments.gd`):**
  1. Left-mouse drag orbits `SpatialPlot3D` freely (`ORB` mode, `FOCUS_NONE` preserves keyboard flight), scroll wheel cycles zoom scale (`AUTO / 1..250 km`), and `VIEW` resets cleanly to `ISO`/`TOP`/`SIDE`.
  2. Renders localized planetoid spheres with equator rings (red-amber highlight when flagged as `hazard_body`), cyan `via` waypoint pips + vertical drop-stems, and HUD `W1`..`W4` markers.
  3. `HelmPlotPanel` adds `ADD WPT`, `AVOID` (auto-enabled on hazard), `CLR WPT`, and `L<cur>/<total>` progress readout.
- **Dual-Stick / Dual-VKB HOTAS Role Binding & Reconnect Choice (`cockpit/pilot_input.gd`, `cockpit/calibration_panel.gd`, `cockpit/helm.gd`):**
  1. Supports optional `"guid"` and `"role"` (`"flight_stick"` | `"throttle"`) in HOTAS JSON profiles, plus `build_dual_vkb_profile(flight_id, throttle_id)` mapping right stick (`roll/pitch/yaw`) and angled left omni-throttle (`throttle inverted`, `left/forward/up`).
  2. `resolve_devices()` persists roles cleanly across USB numeric ID swaps using unique hardware GUIDs, clears stale assignments on disconnect, and flags `needs_role_confirm = true` (`Ambiguous device`, keyboard remains active) whenever identical sticks cannot be uniquely identified without explicit confirmation.
  3. `F8` CalibrationPanel displays connected joypads + short GUIDs + `[FLT]`/`[THR]` badges alongside `NEXT FLT`, `NEXT THR`, `SWAP ROLES`, `DUAL VKB PRESET`, and `CONFIRM ROLES`.
- **Desktop X11 Launch Hardening (`flight_lab/launch.py`):**
  - Default `--single-window` and `__GL_THREADED_OPTIMIZATIONS=0` on desktop Linux X11 plus `--rendering-driver opengl3|vulkan` opt-in (`60df60d`) to prevent NVIDIA GLX XCB sequence aborts (`#75308`).

## 2. Acceptance Matrix

| Gate | Required Proof |
|---|---|
| Multi-leg routing, hazard detection, checkpoint & replay | `tests/test_helm_cic_nav.py` proves `invalid_via` bounds, `ceres_rock` `PLANETOID_HAZARD` detection & ShipOS `avoid` tangent dogleg, multi-leg progression (`leg_index 0 -> 1`) + mid-leg continuous checkpoint parity + `< 25 m` rendezvous convergence, and live Wire `v=3` `ShipOSClient` (`addwpt`/`clearwpt`/`exec`) + `replay()`. |
| Dual-VKB roles & interactive CIC UI (`test_cockpit.gd`) | `cockpit/tests/test_cockpit.gd` verifies GUID-based USB ID swap stability, duplicate-GUID ambiguity -> `needs_role_confirm` -> `assign_role`/`confirm_roles`/`swap_roles`, `SpatialPlot3D` drag orbit (`ORB`) & planetoids, and `HelmPlotPanel` `HAZARD:`/`L1/2`/`via` emission with `0` `SCRIPT ERROR`s. |
| Visual RTX 3060 verification & full regression parity | `DISPLAY=:0.0` (`--rendering-driver vulkan`) captures on `sector_01` confirm planetoid spheres + staged multi-leg plot + `F8` Dual-VKB panel readability; `make flight-test`, `test_cockpit.gd`, and all 7 native smoke suites pass on committed `main` with `clean_worktree: true`. |
