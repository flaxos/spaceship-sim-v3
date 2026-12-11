# Sprint 37 · High-Poly `LOD0–LOD2` Hulls, Stations, Asteroids & 2K PBR Pipeline (`ADR-041`)

Status: **APPROVED V2.0 PLAN — NOT YET IMPLEMENTED (`ADR-041`; replaces primitive block meshes in `cockpit/assets/models/` with beveled hard-surface Blender `4.2.23 LTS` high-poly models, `LOD0–LOD2`, and baked 2048×2048 PBR Albedo/Normal/ORM/Emissive atlases).**

## 1. Outcome & Scope
- **Hard-Surface Blender `4.2.23 LTS` Builder Pipeline (`tools/assets_hd/`):**
  - Replace all flat box/cone primitives with modular hard-surface builders: weighted-normal bevels, structural spine trusses, propellant tanks, louvered cryo radiator arrays, gimballed 40mm PDC rotary turrets with ammo drums, recessed VLS torpedo hatches, RCS thruster blisters, docking collar petals, and painted hull registry markings (*ROCINANTE*, *MORRIGAN*, *TYCHO*, *BASTION*).
  - Generate `LOD0` (`< 150 m` / Drydock: `18k–45k` tris for ships, `45k–90k` tris for `belt_station`), `LOD1` (`150–1,200 m`: `5k–10k` tris), and `LOD2` (`> 1,200 m`: `1.2k–2.5k` tris) configured cleanly in `cockpit/asset_loader.gd`.
- **Shared 2K PBR Texture Atlases (`cockpit/assets/textures/`):**
  - Bake UV-unwrapped `2048×2048` PBR maps (Albedo + micrometeoroid wear/decals, Tangent Normal, packed `ORM` `R=AO, G=Roughness, B=Metallic`, Emissive) while staying within `<= 75 MiB` total repo binary budget (`verify_assets_hd.py`).
  - Sculpt 8 displaced cratered/fractured high-poly asteroid variants (`MultiMeshInstance3D`), high-detail `wreck_hulk`, `freighter_hull`, and `nav_beacon`.

## 2. Acceptance Matrix
| Gate | Required Proof |
|---|---|
| Asset pipeline & LOD integrity check | `tools/verify_assets_hd.py` verifies `LOD0/1/2` triangle budgets, valid UVs/Normal/ORM textures, `<= 75 MiB` footprint, and `0` `SCRIPT ERROR`s in `test_cockpit.gd`. |
| Clean regression & visual close-up | All `142+` tests and 7 smokes pass; Vulkan Drydock & exterior close-up renders show crisp bevels, seams, and PBR surface detail. |
