"""Generate deterministic high-poly LOD0-LOD2 PBR .glb assets via headless Blender 4.2 LTS (ADR-041/043).

Run with:
    python3 -m tools.assets_hd.textures
    blender --background --factory-startup --python tools/build_assets.py

Coordinate convention:
- Authors construct geometry in Blender space: +Y forward (nose), +X starboard, +Z dorsal.
- Exported via glTF 2.0 (export_yup=True), which maps into Godot space cleanly:
  -Z forward (nose), +X starboard, +Y dorsal.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.assets_hd.builders import (  # noqa: E402
    build_asteroid,
    build_bastion_gunship,
    build_belt_station,
    build_bridge_hd,
    build_corvette,
    build_freighter,
    build_heavy_tug,
    build_kestrel_recon,
    build_lab_courier,
    build_morrigan_patrol,
    build_nav_beacon,
    build_salvage_pod,
    build_wreck_hulk,
)
from tools.assets_hd.mesh_kit import ensure_materials, export_glb, reset_scene  # noqa: E402
from tools.verify_assets_hd import parse_glb_stats  # noqa: E402

OUT_DIR = ROOT / "cockpit" / "assets" / "models"


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    builders = [
        ("corvette_escort.glb", build_corvette),
        ("heavy_tug.glb", build_heavy_tug),
        ("lab_courier.glb", build_lab_courier),
        ("kestrel_recon.glb", build_kestrel_recon),
        ("morrigan_patrol.glb", build_morrigan_patrol),
        ("bastion_gunship.glb", build_bastion_gunship),
        ("freighter_hull.glb", build_freighter),
        ("wreck_hulk.glb", build_wreck_hulk),
        ("salvage_pod.glb", build_salvage_pod),
        ("nav_beacon.glb", build_nav_beacon),
        ("belt_station.glb", build_belt_station),
        ("bridge_corvette.glb", lambda m: build_bridge_hd("corvette", m)),
        ("bridge_tug.glb", lambda m: build_bridge_hd("tug", m)),
        ("bridge_courier.glb", lambda m: build_bridge_hd("courier", m)),
    ]
    for i in range(1, 9):
        builders.append((f"asteroid_{i:02d}.glb", (lambda idx: (lambda m: build_asteroid(idx, m)))(i)))

    manifest = {}
    total_bytes = 0
    for filename, fn in builders:
        reset_scene()
        mats = ensure_materials()
        t0, t1, t2 = fn(mats)
        target = OUT_DIR / filename
        sz = export_glb(target)
        st = parse_glb_stats(target)
        total_bytes += sz
        sz_m = st["size_m"]
        manifest[filename] = {
            "bytes": sz,
            "lod0_tris": t0,
            "lod1_tris": t1,
            "lod2_tris": t2,
            "size_m": [round(v, 3) for v in sz_m],
        }
        print(
            f"Built {target.relative_to(ROOT)} ({sz:,} B | "
            f"{sz_m[0]:.1f}x{sz_m[1]:.1f}x{sz_m[2]:.1f} m | "
            f"LOD0={t0:,} LOD1={t1:,} LOD2={t2:,} tris)"
        )

    print(f"Total .glb assets: {len(builders)} files, {total_bytes / (1024 * 1024):.3f} MiB")
    (OUT_DIR / "asset_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
