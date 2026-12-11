# Sprint 29 · Dual-Tier `Vulkan Forward+` Lighting, Torch Plume Shaders & GPU VFX (`ADR-033`)

Status: **APPROVED V1.0 PLAN — NOT YET IMPLEMENTED (`ADR-033`; delivers dramatic hard-solar PBR lighting, volumetric shader Epstein torch plumes illuminating nearby geometry, GPU particle RCS/rail/PDC/breach VFX, and procedural asteroid rings, with clean `GL Compatibility` fallback).**

## 1. Outcome & Scope
Turn combat and orbital flight into a true visual spectacle without sacrificing low-latency HUD crispness or headless CI reliability:

- **Dual-Tier Rendering Pipeline (`cockpit/project.godot`, `cockpit/flight_view.gd`):**
  1. Desktop default **`Vulkan Forward+`** with ACES Filmic tonemapping, subtle selective HDR Bloom, crisp directional solar shadows, and planetoid bounce lighting (`GL Compatibility` profile preserved for low-end laptops/mobile companions).
- **Custom Shaders & GPU Particle Systems (`cockpit/shaders/`, `cockpit/vfx/`):**
  1. **Epstein-Style Torch Plume Shader:** Layered Mach diamonds + dynamic point-light radiance casting cyan-amber light onto nearby hulls, docking gantries, and asteroid cliffs, shifting to blinding blue-white under `overdrive`.
  2. **Vacuum Combat & Breach VFX (`GPUParticles3D`):** Cold-gas RCS thruster puffs, 40mm rotary PDC glowing tracer bolts + proximity flak clouds, hypersonic railgun plasma wakes + molten spall showers on hull impact, multi-stage torpedo burn trails, and condensing oxygen ice plumes spraying from hull breaches.
  3. **Procedural Belt Environment:** `MultiMeshInstance3D` instanced cratered asteroid debris rings & normal-mapped dwarf planetoids with sparse dust haze around stations.

## 2. Acceptance Matrix
| Gate | Required Proof |
|---|---|
| Performance ceiling & Dual-Tier parity | Desktop RTX 3060 `Vulkan Forward+` holds `<= 8.3 ms` frame time (`>= 120 FPS` at `1080p`) under multi-ship torch/PDC/torpedo fire; headless & `GL Compatibility` smoke profiles pass with `0` shader errors. |
| Vulkan VFX capture inspection | Desktop captures verify lit torch Mach-diamond plumes, PDC tracer arcs, asteroid debris belts, and unobstructed CIC readability. |
