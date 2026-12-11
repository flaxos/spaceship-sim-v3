# Sprint 37 · High-Poly `LOD0–LOD2` Hulls, Stations, Asteroids & 2K PBR Pipeline (`ADR-041`)

Status: **IMPLEMENTED LOCALLY (`7a0d57d`; PBR emissive multiply & final clean-commit proof verified on `27a39b8` — Human UAT & independent Astra review pending).**

## 1. Outcome & Scope
- **Hard-Surface Blender `4.2.23 LTS` Builder Pipeline (`tools/assets_hd/`, `tools/build_assets.py`):**
  - Replaced all low-poly primitive meshes with modular hard-surface builders (`textures.py`, `mesh_kit.py`, `builders.py`): beveled armored hulls, spinal trusses, propellant spheres, cryo radiator wings, 40mm PDC rotary pods, VLS launchers, RCS quad blisters, docking collars, multi-ring Epstein drive bells, and rotating `CentrifugeDrum` station hierarchy.
  - Built **21** validated `.glb` models (`19.118 MiB`) with `LOD0` (`0–150 m` / Drydock `force_lod0`), `LOD1` (`150–1,200 m`), and `LOD2` (`1,200–36,000 m`): `corvette_escort` (`43,400` tris `LOD0`), `heavy_tug` (`23,712`), `lab_courier` (`43,400`), `kestrel_recon` (`36,336`), `morrigan_patrol` (`43,400`), `bastion_gunship` (`51,398`), `freighter_hull` (`43,400`), `belt_station` (`64,688`), `bridge_{corvette,tug,courier}` (`27,168` each), `wreck_hulk` (`20,800`), `nav_beacon` (`21,040`), and 8 displaced cratered `asteroid_01..08` variants (`7,680` each).
- **Shared 2K PBR Texture Atlases & Runtime Binding (`cockpit/assets/textures/`, `cockpit/asset_loader.gd`):**
  - Generated **15** PBR PNG maps (`7.826 MiB`; combined models + textures **`26.944 MiB <= 75 MiB`**): `hull_pbr`, `bridge_pbr`, `station_pbr` (`2048×2048` Albedo/Normal/ORM/Emissive) and `asteroid_pbr` (`1024×1024` Albedo/Normal/ORM).
  - Upgraded `cockpit/asset_loader.gd` with static `ImageTexture` mipmap caching (skipped in headless mode), `EMISSION_OP_MULTIPLY` masking so only painted emissive windows/strips glow, automatic `LOD0/1/2` visibility ranges, `force_lod0`, and `extract_mesh` powering all 8 asteroid variants in `cockpit/flight_view.gd`.

## 2. Acceptance Matrix
| Gate | Observed Proof (`27a39b8`) |
|---|---|
| Asset pipeline & LOD integrity check | `python3 -m tools.verify_assets_hd` PASS (`21` models, `15` textures, `26.944 MiB <= 75 MiB`); `tests/test_s37_assets_hd.py` & `test_cockpit.gd` PASS (`0` `SCRIPT ERROR`s). |
| Clean regression & visual close-up | `make flight-test` (`143` tests OK), all 7 native smokes (`clean_worktree: true`), and inspected `1080p Vulkan Forward+` Drydock hero render (`s37_drydock_hd_corvette_1080p.png`). |
