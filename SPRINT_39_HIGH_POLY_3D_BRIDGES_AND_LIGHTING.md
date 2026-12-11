# Sprint 39 · Ultra-Detailed 3D Cockpit Interiors, Curved Glass MFDs & Dynamic Bridge Lighting (`ADR-043`)

Status: **APPROVED V2.0 PLAN — NOT YET IMPLEMENTED (`ADR-043`; upgrades `bridge_corvette`, `bridge_courier`, and `bridge_tug` to `25k–50k`-tri PBR interiors with bolted canopy ribs, crash-couch frames, curved glass MFD bezels, sculpted Dual-VKB sticks, and reactive lighting).**

## 1. Outcome & Scope
- **High-Poly Role-Specific 3D Bridges (`tools/assets_hd/`):**
  - Sculpt high-detail `bridge_corvette.glb`, `bridge_courier.glb`, and `bridge_tug.glb` (`25k–50k` tris + 2K PBR) featuring chamfered pressure-gasket canopy struts, non-slip deck grating, articulated acceleration crash-couch frames/harnesses, overhead grab rails & circuit breakers, backlit annunciator strips, and curved MFD console housings for physical `SubViewport` screens (`ShipOS`, `Engineering`, `Ops`).
- **Articulated HOTAS Controls, Glass Shaders & Interior Bounce Rig (`cockpit/flight_view.gd`, `cockpit/shaders/cockpit_glass.gdshader`):**
  - Upgrade stick/throttle proxies into multi-axis VKB Gladiator / angled Omni-Throttle meshes animated by live pilot `rate` & `throttle`.
  - Apply subtle Fresnel dust/anti-glare reflections on curved bezels/canopy (`cockpit_glass.gdshader`, keeping central HUD sightline crystal clear) plus dynamic interior fill lighting reacting to solar sweep angle, drive thrust, Battle-Stations red alert, and decompression warning strobes.

## 2. Acceptance Matrix
| Gate | Required Proof |
|---|---|
| Multi-angle interior Vulkan proof | `1080p` captures of `HELM_COCKPIT`, `CONSOLE_LOOK`, freelook sweep, and `RED` decompression verify rich PBR materials, unobstructed central HUD, and `>= 100 FPS` on `HIGH`. |
| Automated cockpit suite | `test_cockpit.gd` and `make bridge-smoke` pass with `0` `SCRIPT ERROR`s and `100%` 30/120 FPS replay parity. |
