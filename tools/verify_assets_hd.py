"""Automated Sprint 37/39 High-Poly Asset & 2K PBR QA verifier (ADR-041 / ADR-043)."""
from __future__ import annotations

import json
from pathlib import Path
import struct

ROOT = Path(__file__).resolve().parents[1]
MODELS_DIR = ROOT / "cockpit" / "assets" / "models"
TEX_DIR = ROOT / "cockpit" / "assets" / "textures"

HERO_HULLS = (
    "corvette_escort.glb",
    "heavy_tug.glb",
    "lab_courier.glb",
    "kestrel_recon.glb",
    "morrigan_patrol.glb",
    "bastion_gunship.glb",
    "freighter_hull.glb",
)
BRIDGES = ("bridge_corvette.glb", "bridge_tug.glb", "bridge_courier.glb")
EXTRAS = ("wreck_hulk.glb", "nav_beacon.glb", "belt_station.glb")
ASTEROIDS = tuple(f"asteroid_{i:02d}.glb" for i in range(1, 9))

REQUIRED_TEXTURES = (
    "hull_pbr_albedo.png", "hull_pbr_normal.png", "hull_pbr_orm.png", "hull_pbr_emissive.png",
    "station_pbr_albedo.png", "station_pbr_normal.png", "station_pbr_orm.png", "station_pbr_emissive.png",
    "bridge_pbr_albedo.png", "bridge_pbr_normal.png", "bridge_pbr_orm.png", "bridge_pbr_emissive.png",
    "asteroid_pbr_albedo.png", "asteroid_pbr_normal.png", "asteroid_pbr_orm.png",
)


def parse_glb_stats(path: Path) -> dict:
    raw = path.read_bytes()
    magic, version, _length = struct.unpack_from("<4sII", raw, 0)
    assert magic == b"glTF" and version == 2, f"Invalid glTF binary: {path}"
    chunk_len, chunk_type = struct.unpack_from("<I4s", raw, 12)
    assert chunk_type == b"JSON", f"Missing JSON chunk in {path}"
    doc = json.loads(raw[20:20 + chunk_len].decode("utf-8"))
    accessors = doc.get("accessors", [])
    meshes = doc.get("meshes", [])
    nodes = doc.get("nodes", [])

    lod_tris = {"LOD0": 0, "LOD1": 0, "LOD2": 0}
    has_uv = False
    has_norm = False
    node_names = set()

    for node in nodes:
        nm = str(node.get("name", ""))
        node_names.add(nm)
        if "mesh" not in node:
            continue
        mesh = meshes[node["mesh"]]
        tris = 0
        for prim in mesh.get("primitives", []):
            attrs = prim.get("attributes", {})
            if "TEXCOORD_0" in attrs:
                has_uv = True
            if "NORMAL" in attrs:
                has_norm = True
            if "indices" in prim:
                tris += int(accessors[prim["indices"]]["count"]) // 3
            elif "POSITION" in attrs:
                tris += int(accessors[attrs["POSITION"]]["count"]) // 3
        for tag in ("LOD0", "LOD1", "LOD2"):
            if nm.endswith(f"_{tag}") or nm == tag:
                lod_tris[tag] += tris
    return {
        "bytes": path.stat().st_size,
        "lod_tris": lod_tris,
        "has_uv": has_uv,
        "has_normal": has_norm,
        "node_names": sorted(node_names),
    }


def verify_all() -> dict:
    total_bytes = 0
    results = {}
    all_glbs = HERO_HULLS + BRIDGES + EXTRAS + ASTEROIDS
    for fname in all_glbs:
        p = MODELS_DIR / fname
        assert p.exists(), f"Missing model: {p}"
        st = parse_glb_stats(p)
        total_bytes += st["bytes"]
        assert st["has_uv"] and st["has_normal"], f"{fname} missing UV or NORMAL attributes"
        t0, t1, t2 = st["lod_tris"]["LOD0"], st["lod_tris"]["LOD1"], st["lod_tris"]["LOD2"]
        assert t0 > t1 > t2 > 0, f"{fname} invalid LOD hierarchy: {st['lod_tris']}"
        if fname in HERO_HULLS:
            assert 18000 <= t0 <= 60000, f"{fname} LOD0 out of hero range: {t0}"
            assert 4500 <= t1 <= 12000, f"{fname} LOD1 out of range: {t1}"
            assert 1000 <= t2 <= 3200, f"{fname} LOD2 out of range: {t2}"
        elif fname == "belt_station.glb":
            assert 45000 <= t0 <= 110000, f"{fname} LOD0 out of station range: {t0}"
            assert "CentrifugeDrum" in st["node_names"], "belt_station.glb missing CentrifugeDrum node"
        elif fname in BRIDGES:
            assert 25000 <= t0 <= 65000, f"{fname} LOD0 out of bridge range: {t0}"
        elif fname in ASTEROIDS:
            assert t0 >= 3800, f"{fname} asteroid LOD0 too low: {t0}"
        results[fname] = {"bytes": st["bytes"], **st["lod_tris"]}

    tex_bytes = 0
    for tname in REQUIRED_TEXTURES:
        tp = TEX_DIR / tname
        assert tp.exists() and tp.stat().st_size > 4096, f"Missing/empty texture: {tp}"
        tex_bytes += tp.stat().st_size

    combined_mib = (total_bytes + tex_bytes) / (1024.0 * 1024.0)
    assert combined_mib <= 75.0, f"Asset binary budget exceeded: {combined_mib:.2f} MiB > 75.0 MiB"
    return {
        "models_count": len(all_glbs),
        "textures_count": len(REQUIRED_TEXTURES),
        "models_mib": round(total_bytes / (1024.0 * 1024.0), 3),
        "textures_mib": round(tex_bytes / (1024.0 * 1024.0), 3),
        "total_mib": round(combined_mib, 3),
        "models": results,
    }


if __name__ == "__main__":
    print(json.dumps(verify_all(), indent=2))
