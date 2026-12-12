# Sprint 47 · PiP External Orientation Ghost & Unified 3D CIC Holotable (`ADR-051`)

Status: **Implemented & locally verified** (Phase 11 Sprint 2 of 6 from approved *Onboarding, Spatial Awareness, CIC & Bridge Architecture Review*; Human cold-start UAT, Physical Dual-VKB HOTAS & independent Astra review remain open).

## Scope & Acceptance Contract

1. **`OrientationGhostPiP` (`cockpit/orientation_ghost_pip.gd`):**
   - `30 Hz` GPU-paced (`UPDATE_ONCE`, `33.3 ms`) chamfered dark-glass Picture-in-Picture inset showing a hull-class-accurate holographic 3D own-ship wireframe (`kestrel_recon`, `corvette_escort`, `morrigan_patrol`, `lab_courier`, `heavy_tug`, `bastion_gunship`) in a fixed inertial reference frame.
   - Displays synchronized white `NOSE` arrow, cyan `TRAVEL` arrow (`TRV Xm/s`), and glowing amber Epstein exhaust plume (`BRK -Xm/s²` / `THR X%`), with dynamic border & badge emphasis (`RET LOCK` emerald, `TAIL-FIRST` coral, `DRIFT XX°` amber, `PROGRADE` teal).
   - Supports `PINNED` / `AUTO` / `HIDDEN` modes via `[PIP]` dock button or `[']` hotkey (`AUTO` surfaces automatically on `flying_aft` or `prograde_err_deg >= 45°`), adaptive `LayoutRails` placement (top-right corner when right CIC rail is hidden; upper-left clear pocket when CIC rails are visible), and `DEFAULT` / `HIGH_CONTRAST` / `TRITANOPIA` palette sync.

2. **Unified High-Resolution `TacticalHolotable3D` (`cockpit/tactical_holotable_3d.gd`) & Fullscreen CIC Overlay (`cockpit/cic_holotable_overlay.gd`):**
   - Consolidates `HelmPlotPanel`, `OpsPanel`, `CommandPanel`, and a new **Fullscreen CIC Tactical Plot (`[\]` / `[HOLO]` / `[FULL]`)** onto one reusable 3D holotable engine paced at `30 Hz` docked / `60 Hz` fullscreen.
   - Replaces legacy generic cones with a rotated holographic own-ship wireframe, distinct Nose / Velocity + dotted wake trail / Thrust / Python `nav_guidance` braking curve + amber `STOP PT` ring, **solid upward (`△`) vs dashed downward (`▽`) 3D elevation stems**, crimson double-outlined **CPA collision risk diamonds (`◈`)** from Python `nav_guidance.cpa_threats`, outer `360°` compass azimuth bezel with off-scale & passive IR rim chevrons, **continuous logarithmic zoom (`250 m ↔ 250 km`)**, **three reference frames (`SHIP-REL` / `TGT-REL` / `INERTIAL`)**, and smooth `ISO` / `TOP` / `SIDE` / `ORBIT` views.
   - Fullscreen CIC Overlay adds top `FRAME` / `VIEW` / `SCALE` / `LAYERS` (`VEC`/`CPA`/`SEN`) controls and a right-hand Tactical Contact Inspector Card (`RNG`, `CLOSING`, `CPA`, `REL ALT`, `BRG/ELV`, `STOP DIST`, `BRAKE MRG`, and 3D legend).

## Verification

- `tests/test_s47_holotable_and_pip.py` + `make flight-test` (`161` Python tests PASS).
- `cockpit/tests/test_cockpit.gd`: `LayoutRails` zero-overlap checks across `1280×760`, `1920×1080`, `2560×1440`, `3840×2160` with `OrientationGhostPiP` and `holotable_fullscreen`; 4-hull PiP silhouette & mode tests; `TacticalHolotable3D` smooth zoom, `SHIP-REL`/`TGT-REL`/`INERTIAL` frames, rim chevrons, CPA diamonds, and Inspector readouts.
- All 7 native Godot smoke suites (`flight`, `crew`, `scenario`, `expanse`, `bridge`, `sector`, `fleet`), 13-client `make web-smoke`, RTX 3060 `1920×1080 Vulkan Forward+ HIGH` GPU benchmark (`>= 120 FPS`), and live visual audit of both docked PiP + Holotable and Fullscreen CIC Holotable captures.
