# Sprint 38 · Deep-Space HDRI Sky, Cinematic Planetoids, Volumetric Plumes & `Forward+` Post-FX (`ADR-042`)

Status: **IMPLEMENTED LOCALLY (`4441c4e`; float-safe seamless `0.1031` noise hashes, uniform 3D Belt asteroid proportions & plume contrast polished and verified on `27a39b8` — Human UAT & independent Astra review pending).**

## 1. Outcome & Scope
- **Deep-Space HDRI Sky & Metallic IBL (`cockpit/shaders/deep_space_sky.gdshader`):**
  - Replaced flat background color with a seamless procedural HDR `SkyMaterial` (`PROCESS_MODE_QUALITY`) featuring Milky Way galactic dust bands, 3-layer spectral stars, and solar disc/corona synced to `_sun_light` for live metallic IBL reflections in both `FlightView` and `DrydockHangar`.
- **High-Definition Planetoids & Shadowed Rings (`cockpit/shaders/planetoid_surface.gdshader`, `cockpit/shaders/planetoid_ring.gdshader`):**
  - Upgraded planetoids to `96×48` spheres with 5-octave FBM + 2-layer Voronoi impact craters, analytical tangent-space terminator relief normals, sunlit-only Fresnel exosphere limb scattering, uniform-scale 8-variant 520-asteroid Belt debris rings, and a tilted Cassini-banded translucent dust ring casting an analytic cylindrical planetoid shadow.
- **Volumetric Drive Plumes, Billboard Combat VFX & Quality Tiers (`ULTRA` / `HIGH` / `COMPAT`):**
  - Upgraded `epstein_plume.gdshader` to dual-shell Fresnel-softened additive fusion cones with standing Mach shock diamonds, replaced boxy RCS proxies with tapered additive cones, upgraded `cockpit/vfx/combat_vfx.gd` (`vfx_particle.gdshader`) with soft radial billboard GPU quads + `spall_emitter` + oriented RCS plumes, and wired `apply_graphics_tier("high" | "ultra" | "compat")` through `SettingsPanel`, `helm.gd`, and `tools/soak_benchmark.py --quality`.

## 2. Acceptance Matrix
| Gate | Observed Proof (`27a39b8`) |
|---|---|
| RTX 3060 frame-budget verification | `DISPLAY=:0.0 python3 -m tools.soak_benchmark --gpu-bench` at `1920×1080 Vulkan Forward+`: **`HIGH` `212.6 FPS`** (`4.704 ms` wall, `4.123 ms` GPU `>= 120 FPS`), **`ULTRA` `141.1 FPS`** (`7.086 ms` wall, `6.581 ms` GPU `>= 90 FPS`), **`COMPAT` `307.3 FPS`** (`3.254 ms` wall, `0` shader errors). |
| Visual & fallback check | `test_cockpit.gd` PASS (`0` `SCRIPT ERROR`s) + inspected `1080p` Vulkan capture (`s38_belt_hdri_planetoid_plume_1080p.png`) verifying seamless Milky Way sky, crisp Voronoi craters, shadowed dust ring, 3D asteroids, and volumetric torch plume. |
