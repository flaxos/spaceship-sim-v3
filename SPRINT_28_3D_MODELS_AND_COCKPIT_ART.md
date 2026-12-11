# Sprint 28 · High-End 3D Hull Models, Articulated Hardpoints & 3D Bridges (`ADR-032`)

Status: **APPROVED V1.0 PLAN — NOT YET IMPLEMENTED (`ADR-032`; replaces unshaded primitive geometry with procedural/Blender glTF-2.0 `.glb` PBR ship hulls, articulated tracking PDCs & glowing radiators, spinning Belt stations, and role-specific 3D bridge interiors with freelook).**

## 1. Outcome & Scope
Deliver unmistakable hard-sci-fi spacecraft craft and lived-in bridge interiors while honoring `flax-lab`'s storage discipline (`<= 250 MiB` compressed asset ceiling):

- **Deterministic Blender/glTF-2.0 Pipeline (`tools/build_assets.py` -> `cockpit/assets/models/*.glb`):**
  1. All 6 hull classes (`kestrel_recon`, `lab_courier`, `heavy_tug`, `corvette_escort`, `morrigan_patrol`, `bastion_gunship`) + cargo freighters, derelict wrecks, beacons, and rotating centrifuge Belt stations (*Tycho Depot*, *Ceres Hub*, *Pallas Refinery*) with PBR metallic/roughness/normal/emissive trim materials.
  2. Ships modeled with authentic **thrust-axis skyscraper deck proportions**, armored fore whipple/rail shields, dorsal/ventral PDC turrets, and extendable docking collars.
- **Articulated Hardpoints & Role-Specific 3D Bridges (`cockpit/flight_view.gd`, `cockpit/helm.gd`):**
  1. Live telemetry-driven animation: PDC turrets swivel cleanly along ballistic aim vectors; telescoping graphene radiator sails shift from matte charcoal (`300 K`) through dull red to incandescent orange/white (`850 K`); hull zones display battle scorch/breach glow mapped directly from `subsystems` / `compartments`.
  2. Three distinct enclosed 3D bridge interiors (Corvette combat CIC well, Heavy Tug panoramic industrial cupola, Courier tight recon pod) with **mouse-freelook** (`Alt` / right-drag) over physical backlit warning annunciators and animated throttles/sticks/consoles.

## 2. Acceptance Matrix
| Gate | Required Proof |
|---|---|
| Asset disk ceiling & headless glTF integrity | Total `cockpit/assets/` footprint verified `<= 250 MiB`; `test_cockpit.gd` loads every hull `.glb` & bridge interior cleanly with `0` missing resources or `SCRIPT ERROR`s. |
| RTX 3060 `Vulkan Forward+` visual inspection | Captured renders verify all 6 exterior hulls, station docking centrifuge, heated radiator emissives, tracking PDC turrets, and 3D bridge freelook with crystal readability. |
