# Sprint 39 · Ultra-Detailed 3D Cockpit Interiors, Curved Glass MFDs & Dynamic Bridge Lighting (`ADR-043`)

Status: **IMPLEMENTED LOCALLY & VERIFIED ON `27a39b8` (Human UAT & independent Astra review pending).**

## 1. Outcome & Scope
- **High-Poly Role-Specific 3D Bridges (`tools/assets_hd/builders.py`):**
  - Built high-detail PBR `bridge_corvette.glb`, `bridge_courier.glb`, and `bridge_tug.glb` (`27,168` tris `LOD0` each + 2K `bridge_pbr` Normal/ORM/Emissive atlases, loaded with `force_lod0=true`) featuring chamfered canopy struts, gasket rails, non-slip deck grating, crash-couch gimbal frames, conduit cable looms, overhead circuit breakers, and clear central HUD sightlines (`|X| < 0.72`).
- **Articulated Dual-VKB HOTAS Rig, Curved Glass MFDs & Reactive Lighting (`cockpit/flight_view.gd`, `cockpit/shaders/cockpit_glass.gdshader`):**
  - Replaced primitive stick/throttle/bezel boxes with sculpted multi-part PBR Left Angled VKB Omni-Throttle + Right VKB Gladiator Flight Stick meshes pivoting cleanly above stationary machined gimbal plates and 4-ring rubber accordion dust boots, driven by live pilot `throttle`, `translation`, and `rate` (`pitch/roll/yaw`).
  - Added `cockpit/shaders/cockpit_glass.gdshader` for subtle Fresnel anti-glare cover glass on all 3 chamfered PBR `SubViewport` MFD bezels (`ShipOS`, `Engineering`, `Ops`) plus outer canopy perimeter glass wings, paired with `_bridge_console_light` (instrument bus + drive/overdrive + solar-sweep bounce) and `_bridge_vac_strobe_light` (rapid amber-red decompression emergency strobe).

## 2. Acceptance Matrix
| Gate | Observed Proof (`27a39b8`) |
|---|---|
| Multi-angle interior Vulkan proof | Inspected `1080p Vulkan Forward+` captures (`s39_bridge_hd_cockpit_1080p.png` & `s39_bridge_red_alert_vac_1080p.png`) verifying dark metallic PBR bridge struts, unobstructed central HUD, curved-glass MFDs, sculpted Dual-VKB rigs, and `Condition RED` + decompression strobes at **`203.8 FPS`** (`4.907 ms`, `HIGH` `>= 100 FPS`). |
| Automated cockpit suite | `test_cockpit.gd` PASS (`0` `SCRIPT ERROR`s) and `make bridge-smoke` PASS (`clean_worktree: true`, `headless_matched: true`, `reconnect_verified: true`, `bridge_3d` `129`t + `expanse_combat` `1152`t -> `VICTORY`). |
