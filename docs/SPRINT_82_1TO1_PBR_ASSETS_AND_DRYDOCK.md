# Sprint 82 — 1:1 High-Poly PBR Asset Rebuild: 28–185 m Ships, 640 m Ring Stations & 3-Class Bridges

**Status:** Complete (Automated, Asset QA, RTX 3060 Visual & 60 FPS Proof & Smokes Verified; Human UAT & Physical Dual-VKB Open)  
**ADR:** `ADR-076`  
**Branch:** `antigravity/sprint-82-1to1-pbr-assets-bridges-drydock` (branched from clean `main` @ `6775c54`)  
**Scope Guard:** Single checkout `~/games/spaceship-sim-v3`. Preserve all Wire v=3 contracts, authoritative docking/salvage physics, Fog-of-War, multi-crew seat rules, `<= 75 MiB` total model+texture binary budget, and existing 2K PBR texture atlas architecture.

---

## Deliverables

### 1. Native 1:1 Blender 4.2 High-Poly PBR Pipeline (`tools/assets_hd/{mesh_kit,builders}.py`, `tools/build_assets.py`)
- Re-author every spacecraft, structure, and bridge `.glb` natively at **`1.0 Blender unit = 1.0 Godot unit = 1.0 real-world meter`** (`+Y` forward in Blender → `-Z` forward in Godot via glTF `export_yup=True`), with architectural meter-scaled UV tiling and named glTF Empty hardpoint sockets (`Socket_BridgeEye`, `Socket_DockCollar`, `Socket_DriveBell`, `Socket_TetherWinch`, `Socket_RailMuzzle`, `Socket_TowRing`):
  - `kestrel_recon.glb` — **`28.0 m`** L × `8 m` core beam × `6 m` H (`SMALL_CANOPY` stealth recon)
  - `lab_courier.glb` — **`32.0 m`** L × `9 m` W × `7 m` H (`MEDIUM_DECK` blockade courier)
  - `morrigan_patrol.glb` — **`36.0 m`** L × `10 m` W × `8 m` H (`MEDIUM_DECK` patrol destroyer)
  - `corvette_escort.glb` — **`46.0 m`** L × `12 m` W × `12 m` H (`MEDIUM_DECK` Meridian escort corvette with `12 m` spinal railgun, 4 rotary PDC turret pods, recessed VLS bays, nose docking collar & Epstein bell)
  - `heavy_tug.glb` — **`58.0 m`** L × `20 m` W × `16 m` H (`LARGE_CIC` Belt salvage tug with `8 m` hydraulic grapple claws, bow tow winch drum & 4 propellant drums)
  - `bastion_gunship.glb` — **`108.0 m`** L × `28 m` W × `24 m` H (`LARGE_CIC` heavy siege gunship with twin `28 m` railguns, 4 heavy PDCs, broadside VLS banks & twin Epstein bells)
  - `freighter_hull.glb` — **`185.0 m`** L × `36 m` W × `32 m` H (bulk ore hauler with modular `14 m`-class cargo containers)
  - `wreck_hulk.glb` — **`42.0 m`** L × `16 m` W × `14 m` H (sheared derelict hull + glowing reactor ember)
  - `salvage_pod.glb` *(new 22nd GLB)* — **`14.0 m`** L × `5.0 m` Ø dedicated Belt pressurized cargo container with bumper cage, hazard bands & bow tow ring (`Socket_TowRing`)
  - `nav_beacon.glb` — **`10.0 m`** H × `4 m` W solar-winged orbital telemetry buoy
  - `belt_station.glb` — **`640.0 m`** axial spine (`y ∈ [-640, 0]`, `Socket_DockCollar` at `0.0 m` with **`18.0 m` Ø** open armored docking bay collar & illuminated guide rails) + **`260.0 m` Ø** rotating `CentrifugeDrum` habitat ring with illuminated multi-deck windows, 4 radial elevator spokes & 16 habitat modules!
- Upgrade `bridge_courier.glb` (`SMALL_CANOPY`), `bridge_corvette.glb` (`MEDIUM_DECK`), and `bridge_tug.glb` (`LARGE_CIC`) to true human-ergonomic 3-class interior scale inside Layer 2 (`0.04..20.0 m`) with zero center-sightline clutter.

### 2. Strict 1:1 Meter-Bounds & Socket QA Verifier (`tools/verify_assets_hd.py`)
- Parse exact glTF global 3D bounding boxes across node transforms & accessors, verifying all **22** GLBs + `15` textures remain `<= 75.0 MiB`, satisfy LOD0 > LOD1 > LOD2 hero triangle budgets, match `flight_lab/scale_registry.py` physical meter lengths (`±5%`), verify `CentrifugeDrum` `260 m Ø` (`±5%`), and enforce required named hardpoint sockets.

### 3. 1:1 Drydock Hangar, MainMenu Backdrop & 3-Class Bridge Polish (`cockpit/menu/{drydock_hangar,main_menu}.gd`, `cockpit/flight_view.gd`, `cockpit/bridge_rig_factory.gd`)
- **`DrydockHangar`:** Mount native 1:1 hulls at `1.0×` scale, scale hardpoint orbit presets & scroll-zoom proportionally to `ScaleRegistry.hull_spec(hid).length_m`, add a **`10 m` illuminated hangar floor scale grid** + **`1.8 m` EVA technician scale figure**, and display exact `L × W × H` dimensions + bridge class badge.
- **`MainMenu`:** Re-frame live 3D orbital backdrop natively at 1:1 scale (1:1 foreground ship station-keeping outside the colossal `640 m` spinning Tycho Ring Station & ringed planetoid).
- **`FlightView` / `BridgeRigFactory`:** Verify `AssetLoader.fit_node_to_length_m()` converges to `~1.00×` (`0.95..1.05`) on all native 1:1 GLBs, mount `salvage_pod.glb` automatically for salvage pod tracks, and map `bastion_gunship` + `heavy_tug` cleanly to the armored windowless `LARGE_CIC` interior.

---

## Exit Gate

- [x] `blender --background --factory-startup --python tools/build_assets.py` builds all **22** native 1:1 GLBs cleanly (`19.879 MiB` models, `27.705 MiB` total with `15` 2K PBR textures `<= 75 MiB`); `python3 tools/verify_assets_hd.py` passes all triangle, budget, 1:1 meter-bounds, `CentrifugeDrum` `260 m Ø`, `salvage_pod.glb` `14 m`, and named socket checks.
- [x] Full Python suite (`python3 -m unittest discover -s tests`) passes 100% (`291/291` OK in `145.310 s`, including `tests/test_s82_1to1_assets_and_drydock.py`).
- [x] All **18** headless Godot suites pass 100% (`18/18` PASS, including `cockpit/tests/test_s82_1to1_models_drydock_bridges.gd`, with every native 1:1 GLB converging to `fit=1.0000`).
- [x] Live RTX 3060 visual & FPS proof (`DISPLAY=:0.0 python3 tools/assets_1to1_proof.py`) verifies **`60.0 FPS`** (`avg_ms 16.67 ms`, `p95_ms 17.80 ms` across 90 live `1920×1080` Vulkan Forward+ frames) and visually inspects all 8 renders (`build/sprint82-1to1-assets-proof/`):
  1. Drydock 1:1 scale progression (`28 m` Kestrel, `46 m` Meridian, `108 m` Bastion) with `10 m` floor grid & foreground `1.8 m` EVA technician figure
  2. Live 1:1 `MainMenu` backdrop with `46 m` Meridian + `640 m / 260 m Ø` spinning Tycho Ring Station & ringed planetoid
  3. `46 m` Meridian approaching the `18 m Ø` open collar of the `640 m` Ring Station + `58 m` Tug & native `14 m` `salvage_pod.glb`
  4. All 3 bridge classes (`SMALL_CANOPY`, `MEDIUM_DECK`, `LARGE_CIC`) inside Layer 2 Dual-Layer renderer.
- [x] Multi-process regression smokes (`make web-smoke`, `make expanse-smoke`, `make fleet-smoke`) pass (`3/3`, including `fleet_2v2` deterministic C2 claim-barrier fix in `tools/fleet_smoke.py`).
- [x] `ROADMAP.md`, `TEST_EVIDENCE.md`, and this brief updated cleanly.
- [ ] Human playtest sign-off (`./play.sh` Drydock inspection, MainMenu backdrop, 3 bridge classes & `640 m` station approach).
- [ ] Physical Dual-VKB HOTAS hardware verification.
