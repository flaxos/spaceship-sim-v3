# Sprint 38 · Deep-Space HDRI Sky, Cinematic Planetoids, Volumetric Plumes & `Forward+` Post-FX (`ADR-042`)

Status: **APPROVED V2.0 PLAN — NOT YET IMPLEMENTED (`ADR-042`; introduces HDRI Milky Way / solar corona IBL, Voronoi-cratered high-subdivision planetoids with analytical normals, layered volumetric Epstein plumes, upgraded combat VFX, and `ULTRA` / `HIGH` / `COMPAT` rendering profiles).**

## 1. Outcome & Scope
- **Deep-Space HDRI Sky & Metallic IBL (`cockpit/shaders/deep_space_sky.gdshader`):**
  - Replace flat `#060b17` void with a procedural/4K HDR `SkyMaterial` featuring Milky Way dust bands, faint nebula emission, multi-temperature spectral stars, and solar corona synced to `_sun_light` for real IBL reflections on alloy/titanium hulls.
- **High-Definition Planetoids & Rings (`cockpit/shaders/planetoid_surface.gdshader` v2):**
  - Increase planetoid sphere tessellation (`96×48`) with FBM + Voronoi impact craters, raised rims, basalt/regolith slope blending, fragment-space analytical `NORMAL_MAP` terminator relief, planetary ring shadow projection, and thin exosphere Fresnel scattering.
- **Volumetric Drive Plumes, Combat VFX & Quality Tiers (`ULTRA` / `HIGH` / `COMPAT`):**
  - Layered additive Epstein fusion shells (`throat -> magnetic pinch cone -> animated standing Mach diamonds`), oriented cold-gas RCS plumes, 40mm PDC muzzle/tracer/flak bursts, railgun EM coil arc + spall sparks, and hull breach venting ice plumes.
  - Add `ULTRA` (`>= 90 FPS` RTX 3060 `1080p`: 4x MSAA + TAA, `SSAO`, `SSIL`, `SSR`, ACES, softlight HDR bloom) and default **`HIGH`** (`>= 120 FPS` @ `1080p`) alongside `GL Compatibility` (`COMPAT`).

## 2. Acceptance Matrix
| Gate | Required Proof |
|---|---|
| RTX 3060 frame-budget verification | `tools.soak_benchmark --gpu-bench` at `1920×1080 Vulkan Forward+` measures `>= 120 FPS` on default `HIGH` and `>= 90 FPS` on `ULTRA` across dense 6-ship + ring + combat scenes. |
| Visual & fallback check | `test_cockpit.gd` + Vulkan `1080p` captures verify crisp planetoid craters, Milky Way IBL reflections, multi-shell torch plumes, and zero shader errors under `COMPAT`. |
