"""Automated Sprint 37/39/82 High-Poly 1:1 Meter Asset, Socket & 2K PBR QA verifier (ADR-041 / ADR-043 / ADR-076)."""
from __future__ import annotations

import json
import math
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from flight_lab.scale_registry import STRUCTURE_GEOMETRY, all_hull_geometries  # noqa: E402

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
PLAYABLE_HULL_FILES = (
    "corvette_escort.glb",
    "heavy_tug.glb",
    "lab_courier.glb",
    "kestrel_recon.glb",
    "morrigan_patrol.glb",
    "bastion_gunship.glb",
)
BRIDGES = ("bridge_corvette.glb", "bridge_tug.glb", "bridge_courier.glb")
EXTRAS = ("wreck_hulk.glb", "salvage_pod.glb", "nav_beacon.glb", "belt_station.glb")
ASTEROIDS = tuple(f"asteroid_{i:02d}.glb" for i in range(1, 9))

REQUIRED_TEXTURES = (
    "hull_pbr_albedo.png", "hull_pbr_normal.png", "hull_pbr_orm.png", "hull_pbr_emissive.png",
    "station_pbr_albedo.png", "station_pbr_normal.png", "station_pbr_orm.png", "station_pbr_emissive.png",
    "bridge_pbr_albedo.png", "bridge_pbr_normal.png", "bridge_pbr_orm.png", "bridge_pbr_emissive.png",
    "asteroid_pbr_albedo.png", "asteroid_pbr_normal.png", "asteroid_pbr_orm.png",
)

# Canonical 1:1 physical meter target extents (axis, target_m, tolerance_pct)
SCALE_TARGETS: dict[str, tuple[str, float, float]] = {
    f"{hid}.glb": ("z", float(spec["dimensions_m"][0]), 0.05)
    for hid, spec in all_hull_geometries().items()
}
SCALE_TARGETS.update({
    "freighter_hull.glb": ("z", float(STRUCTURE_GEOMETRY["freighter_hull"]["dimensions_m"][0]), 0.05),
    "wreck_hulk.glb": ("z", float(STRUCTURE_GEOMETRY["wreck_hulk"]["dimensions_m"][0]), 0.05),
    "salvage_pod.glb": ("z", float(STRUCTURE_GEOMETRY["salvage_pod"]["dimensions_m"][0]), 0.05),
    "nav_beacon.glb": ("longest", max(float(v) for v in STRUCTURE_GEOMETRY["nav_beacon"]["dimensions_m"]), 0.05),
    "belt_station.glb": ("z", float(STRUCTURE_GEOMETRY["belt_station"]["dimensions_m"][0]), 0.05),
    "bridge_courier.glb": ("x", 2.2, 0.25),
    "bridge_corvette.glb": ("x", 4.8, 0.15),
    "bridge_tug.glb": ("x", 6.4, 0.15),
})

REQUIRED_PLAYABLE_SOCKETS = (
    "Socket_BridgeEye",
    "Socket_DockCollar",
    "Socket_DriveBell",
    "Socket_TetherWinch",
)


def _mat4_identity() -> list[float]:
    return [1.0, 0.0, 0.0, 0.0,
            0.0, 1.0, 0.0, 0.0,
            0.0, 0.0, 1.0, 0.0,
            0.0, 0.0, 0.0, 1.0]


def _mat4_mul(a: list[float], b: list[float]) -> list[float]:
    # Column-major 4x4 matrix multiply (glTF convention)
    out = [0.0] * 16
    for col in range(4):
        for row in range(4):
            out[col * 4 + row] = (
                a[0 * 4 + row] * b[col * 4 + 0]
                + a[1 * 4 + row] * b[col * 4 + 1]
                + a[2 * 4 + row] * b[col * 4 + 2]
                + a[3 * 4 + row] * b[col * 4 + 3]
            )
    return out


def _node_local_mat4(node: dict) -> list[float]:
    if "matrix" in node:
        return [float(v) for v in node["matrix"]]
    tx, ty, tz = [float(v) for v in node.get("translation", [0.0, 0.0, 0.0])]
    qx, qy, qz, qw = [float(v) for v in node.get("rotation", [0.0, 0.0, 0.0, 1.0])]
    sx, sy, sz = [float(v) for v in node.get("scale", [1.0, 1.0, 1.0])]
    xx, yy, zz = qx * qx, qy * qy, qz * qz
    xy, xz, yz = qx * qy, qx * qz, qy * qz
    wx, wy, wz = qw * qx, qw * qy, qw * qz
    return [
        (1.0 - 2.0 * (yy + zz)) * sx, (2.0 * (xy + wz)) * sx, (2.0 * (xz - wy)) * sx, 0.0,
        (2.0 * (xy - wz)) * sy, (1.0 - 2.0 * (xx + zz)) * sy, (2.0 * (yz + wx)) * sy, 0.0,
        (2.0 * (xz + wy)) * sz, (2.0 * (yz - wx)) * sz, (1.0 - 2.0 * (xx + yy)) * sz, 0.0,
        tx, ty, tz, 1.0,
    ]


def _mat4_transform_pt(m: list[float], p: tuple[float, float, float]) -> tuple[float, float, float]:
    x, y, z = p
    return (
        m[0] * x + m[4] * y + m[8] * z + m[12],
        m[1] * x + m[5] * y + m[9] * z + m[13],
        m[2] * x + m[6] * y + m[10] * z + m[14],
    )


def _compute_world_transforms(nodes: list[dict]) -> list[list[float]]:
    parent_of: dict[int, int] = {}
    for idx, node in enumerate(nodes):
        for ch in node.get("children", []):
            parent_of[int(ch)] = idx
    cache: dict[int, list[float]] = {}

    def _world(i: int) -> list[float]:
        if i in cache:
            return cache[i]
        loc = _node_local_mat4(nodes[i])
        if i in parent_of:
            res = _mat4_mul(_world(parent_of[i]), loc)
        else:
            res = loc
        cache[i] = res
        return res

    return [_world(i) for i in range(len(nodes))]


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
    world_mats = _compute_world_transforms(nodes)

    lod_tris = {"LOD0": 0, "LOD1": 0, "LOD2": 0}
    has_uv = False
    has_norm = False
    node_names = set()
    sockets: dict[str, list[float]] = {}
    node_bounds: dict[str, list[float]] = {}

    g_lo = [math.inf, math.inf, math.inf]
    g_hi = [-math.inf, -math.inf, -math.inf]
    any_lod0_bounds = False
    all_lo = [math.inf, math.inf, math.inf]
    all_hi = [-math.inf, -math.inf, -math.inf]

    for idx, node in enumerate(nodes):
        nm = str(node.get("name", ""))
        node_names.add(nm)
        wm = world_mats[idx]
        if nm.startswith("Socket_"):
            pt = _mat4_transform_pt(wm, (0.0, 0.0, 0.0))
            sockets[nm] = [round(v, 3) for v in pt]
        if "mesh" not in node:
            continue
        mesh = meshes[node["mesh"]]
        tris = 0
        n_lo = [math.inf, math.inf, math.inf]
        n_hi = [-math.inf, -math.inf, -math.inf]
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
            if "POSITION" in attrs:
                acc = accessors[attrs["POSITION"]]
                if "min" in acc and "max" in acc:
                    mn, mx = acc["min"], acc["max"]
                    for cx in (mn[0], mx[0]):
                        for cy in (mn[1], mx[1]):
                            for cz in (mn[2], mx[2]):
                                wx, wy, wz = _mat4_transform_pt(wm, (float(cx), float(cy), float(cz)))
                                for k, val in enumerate((wx, wy, wz)):
                                    n_lo[k] = min(n_lo[k], val)
                                    n_hi[k] = max(n_hi[k], val)
                                    all_lo[k] = min(all_lo[k], val)
                                    all_hi[k] = max(all_hi[k], val)
        if math.isfinite(n_lo[0]):
            node_bounds[nm] = [round(n_hi[k] - n_lo[k], 3) for k in range(3)]
            if nm.endswith("_LOD0") or nm == "LOD0":
                any_lod0_bounds = True
                for k in range(3):
                    g_lo[k] = min(g_lo[k], n_lo[k])
                    g_hi[k] = max(g_hi[k], n_hi[k])
        for tag in ("LOD0", "LOD1", "LOD2"):
            if nm.endswith(f"_{tag}") or nm == tag:
                lod_tris[tag] += tris

    lo = g_lo if any_lod0_bounds else all_lo
    hi = g_hi if any_lod0_bounds else all_hi
    size_m = [round(hi[k] - lo[k], 3) if math.isfinite(lo[k]) else 0.0 for k in range(3)]
    return {
        "bytes": path.stat().st_size,
        "lod_tris": lod_tris,
        "has_uv": has_uv,
        "has_normal": has_norm,
        "node_names": sorted(node_names),
        "bounds_min_m": [round(v, 3) if math.isfinite(v) else 0.0 for v in lo],
        "bounds_max_m": [round(v, 3) if math.isfinite(v) else 0.0 for v in hi],
        "size_m": size_m,
        "node_bounds_m": node_bounds,
        "sockets": sockets,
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
            assert "Socket_DockCollar" in st["sockets"], "belt_station.glb missing Socket_DockCollar"
            drum_sz = st["node_bounds_m"].get("Drum_LOD0", [0.0, 0.0, 0.0])
            drum_diam = max(drum_sz[0], drum_sz[1])
            assert abs(drum_diam - 260.0) <= 260.0 * 0.05, f"belt_station CentrifugeDrum Ø out of 1:1 range: {drum_diam} m (expected ~260 m)"
            collar_z = abs(st["sockets"]["Socket_DockCollar"][2])
            assert collar_z <= 0.5, f"belt_station Socket_DockCollar not at Z=0: {st['sockets']['Socket_DockCollar']}"
        elif fname == "salvage_pod.glb":
            assert 10000 <= t0 <= 45000, f"{fname} LOD0 out of range: {t0}"
            assert "Socket_TowRing" in st["sockets"], "salvage_pod.glb missing Socket_TowRing"
        elif fname in BRIDGES:
            assert 25000 <= t0 <= 65000, f"{fname} LOD0 out of bridge range: {t0}"
        elif fname in ASTEROIDS:
            assert t0 >= 3800, f"{fname} asteroid LOD0 too low: {t0}"

        # Enforce Sprint 82 (ADR-076) native 1:1 physical meter bounding boxes
        if fname in SCALE_TARGETS:
            axis, target_m, tol = SCALE_TARGETS[fname]
            sx, sy, sz = st["size_m"]
            measured = {"x": sx, "y": sy, "z": sz, "longest": max(sx, sy, sz)}[axis]
            err = abs(measured - target_m) / max(1e-4, target_m)
            assert err <= tol, (
                f"{fname} 1:1 meter bound violation on axis '{axis}': "
                f"measured={measured:.3f} m vs target={target_m:.3f} m (size_m={st['size_m']})"
            )

        # Enforce named hardpoint sockets on all 6 playable hulls
        if fname in PLAYABLE_HULL_FILES:
            for sk in REQUIRED_PLAYABLE_SOCKETS:
                assert sk in st["sockets"], f"{fname} missing required socket {sk}"

        results[fname] = {
            "bytes": st["bytes"],
            "size_m": st["size_m"],
            "sockets": sorted(st["sockets"].keys()),
            **st["lod_tris"],
        }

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
