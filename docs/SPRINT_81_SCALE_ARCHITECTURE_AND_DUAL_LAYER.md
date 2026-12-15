# Sprint 81 — 1:1 Realistic Scale Architecture: Hull Geometry Specs, Dual-Layer Depth Renderer & Optical Zoom

**Status:** Complete (Automated, RTX 3060 Visual Proof & Smokes Verified; Human UAT & Physical Dual-VKB Open)  
**ADR:** `ADR-075`  
**Branch:** `antigravity/sprint-81-1to1-scale-dual-layer-zoom` (branched from clean `main` @ `f3ffe10`)  
**Scope Guard:** Single checkout `~/games/spaceship-sim-v3`. Preserve all Wire v=3 protocol keys, scenario IDs, authoritative center-of-mass docking/grapple physics, multi-crew seat rules, Fog-of-War, and `sector_sandbox_v2` idle snapshot `<= 15,000 B`.

---

## Deliverables

### 1. Canonical 1:1 Physical Geometry Specs & Scale Registry (`flight_lab/hulls/`, `flight_lab/scale_registry.py`, `flight_lab/sensors.py`)
- Add canonical `1 Godot unit = 1.0 m` `"geometry"` blocks (`dimensions_m`, `bounding_radius_m`, `bridge_class`, `bridge_eye_offset_m`, `dock_collar_offset_m`, `drive_bell_offset_m`, `tether_hardpoint_m`, `muzzle_offsets_m`) to all 6 hull manifests (`kestrel_recon` `28 m`, `lab_courier` `32 m`, `morrigan_patrol` `36 m`, `corvette_escort` `46 m`, `heavy_tug` `58 m`, `bastion_gunship` `108 m`).
- Validate every `"geometry"` field strictly at load time in `flight_lab/hulls/schema.py`.
- Create `flight_lab/scale_registry.py` holding canonical 1:1 specs for all 6 playable hulls, exterior vessels/structures (`freighter_hull` `185 m`, `wreck_hulk` `42 m`, `salvage_pod` `14 m`, `nav_beacon` `10 m`, `belt_station` `640 m` spine / `260 m Ø` rotating drum with `18 m` docking bay collar), 3-class bridge interiors, collar-flush visual docking offsets, and hull-proportional exterior orbit distances.
- Forward `hull_id` on `LOCKED` ship tracks in `flight_lab/sensors.py` (`0 B` added to idle `sector_sandbox_v2`, Fog-of-War preserved).

### 2. Godot Scale Registry & Extended 1:1 LODs (`cockpit/scale_registry.gd`, `cockpit/asset_loader.gd`)
- Create `cockpit/scale_registry.gd` syncing 1:1 hull & structure geometry directly from `flight_lab/hulls/manifests/*.json` (with embedded canonical fallback for packaged builds).
- Add `AssetLoader.measure_node_length_m()` and `AssetLoader.scale_to_target_length()` so both current Sprint 37 GLBs and upcoming Sprint 82 natively 1:1 Blender GLBs automatically render at exact physical meter dimensions (`scale = 1.0` once native 1:1 GLBs drop in).
- Upgrade `AssetLoader` LOD ranges for 1:1 space scale (`LOD0: 0..450 m`, `LOD1: 450..4,500 m`, `LOD2: 4,500..250,000 m`).

### 3. Dual-Layer Depth Renderer, Hull-Proportional Camera, Own-Ship Prow & Visual Collar/Winch Alignment (`cockpit/flight_view.gd`)
- **Layer 1 (Exterior 1:1 Space World):** Main `Camera3D` upgraded to `near = 1.0 m`, `far = 250,000.0 m` (Vulkan Reversed-Z precision across 250 km) and 4-split directional sun shadows out to `1,200 m`.
- **Layer 2 (Foreground Transparent Cockpit SubViewport):** Dedicated `_cockpit_vp` (`transparent_bg = true`, `own_world_3d = true`, composited on `CanvasLayer` layer `-1` strictly behind `SyntheticCamWall` and `Instruments`) with `_cockpit_camera` (`near = 0.04 m`, `far = 20.0 m`) synced to ship attitude, freelook, and railgun recoil kick — eliminating Z-fighting from `4 cm` switches out to `250 km` stations.
- **Own-Ship Forward Prow & Hull-Proportional Cameras:** Render scaled 1:1 own-ship prow forward of the pilot's `bridge_eye_offset_m` on `SMALL_CANOPY` & unshuttered `MEDIUM_DECK` bridges; scale `ORBIT_EXTERIOR` / `REPLAY_TACTICAL` / `REPLAY_TORPEDO` distances dynamically to `length_m * 1.45` with smooth mouse-wheel zoom (`0.45×..3.5×`).
- **Collar-Flush Visual Docking & Bow-Winch Salvage Anchoring:** Offset visual `_berth` station so its `18 m` collar sits flush with the ship's nose collar at authoritative `dist = 0 m` (zero physics/test breakage); anchor `_tether_beam` visually to `tether_hardpoint_m` with realistic pod clearance.
- **Per-Hull Contact Mounting & Long-Range Torch Flares:** Mount all 6 ship hull GLBs + freighter + wreck + station in `_track_rigs`, scaled to exact 1:1 meter sizes, with long-range drive torch flares for `4–25 km` visibility.

### 4. `4× / 12×` Optical Target Zoom PIP (`cockpit/synthetic_cam_wall.gd`, `cockpit/helm.gd`)
- Add toggleable `OFF -> 4× -> 12×` Optical Target Zoom (`Alt+Z`) rendering a `24 Hz` telephoto `SubViewport` (`fov 16.5° / 5.5°`) slewed onto the selected/locked target in the 1:1 exterior world, displaying magnification, target range, hull class, crosshairs, and optics-degradation fidelity without overlapping any HUD rails or panels.

---

## Exit Gate

- [x] Full Python suite (`python3 -m unittest discover -s tests`) passes 100% (`287/287` OK, including `tests/test_s81_scale_registry_and_geometry.py`).
- [x] All 17 headless Godot suites pass 100% (`17/17` PASS, including `cockpit/tests/test_s81_dual_layer_and_optical_zoom.gd` `54/54` PASS).
- [x] Live RTX 3060 visual proof (`DISPLAY=:0.0 python3 tools/scale_dual_layer_proof.py`) captures and visually verifies all 6 renders (`build/sprint81-scale-dual-layer-proof/`):
  1. Dual-Layer Cockpit (`0.04 m` foreground SubViewport) over 1:1 exterior space (`1.0..250,000 m`) + unobstructed canopy sightline (`1280×760` & `1920×1080`, `1.00×` & `1.45×`)
  2. Hull-proportional `ORBIT_EXTERIOR` showing `46 m` Meridian vs `108 m` Bastion vs `640 m` Ring Station (`1920×1080`)
  3. Live `4×` & `12×` Optical Target Zoom PIP (`Alt+Z`) locking distant hostile hulls (`1280×760` & `1920×1080`, `1.00×` & `1.45×`) cleanly in the Starboard Target Intel column
  4. Zero Z-fighting & zero HUD/panel/hotbar overlap across all 6 visually inspected PNGs.
- [x] Regression smokes (`make web-smoke`, `make expanse-smoke`, `make fleet-smoke`) pass (`3/3`).
- [x] `ROADMAP.md`, `TEST_EVIDENCE.md`, and this brief updated cleanly.
- [ ] Human playtest sign-off (`python3 -m flight_lab.launch --knife-fight` & `make play` checking Dual-Layer depth, `Alt+Z` Optical Zoom, mouse-wheel exterior orbit zoom, and `640 m` collar-flush docking feel).
- [ ] Physical Dual-VKB HOTAS hardware verification.
