"""Sprint 28 verification: procedural Blender .glb manifest, magic headers, CentrifugeDrum node, and asset budget."""
from __future__ import annotations

import json
from pathlib import Path
import struct
import unittest

ROOT = Path(__file__).resolve().parents[1]
MODELS_DIR = ROOT / "cockpit" / "assets" / "models"

EXPECTED_GLBS = (
    "corvette_escort.glb",
    "heavy_tug.glb",
    "lab_courier.glb",
    "kestrel_recon.glb",
    "morrigan_patrol.glb",
    "bastion_gunship.glb",
    "freighter_hull.glb",
    "wreck_hulk.glb",
    "nav_beacon.glb",
    "belt_station.glb",
    "bridge_corvette.glb",
    "bridge_tug.glb",
    "bridge_courier.glb",
)


def _read_glb_json(path: Path) -> dict[str, object]:
    data = path.read_bytes()
    assert len(data) >= 20, f"{path.name} truncated"
    magic, version, total_len = struct.unpack_from("<4sII", data, 0)
    assert magic == b"glTF", f"{path.name} bad glTF magic: {magic!r}"
    assert version == 2, f"{path.name} unexpected glTF version {version}"
    assert total_len <= len(data), f"{path.name} length mismatch"
    chunk_len, chunk_type = struct.unpack_from("<II", data, 12)
    assert chunk_type == 0x4E4F534A, f"{path.name} first chunk is not JSON"
    return json.loads(data[20:20 + chunk_len].decode("utf-8"))


class Sprint28AssetManifestTests(unittest.TestCase):
    def test_all_glb_models_exist_valid_and_within_budget(self) -> None:
        total_bytes = 0
        for fname in EXPECTED_GLBS:
            path = MODELS_DIR / fname
            self.assertTrue(path.is_file(), f"Missing Sprint 28 .glb asset: {path}")
            total_bytes += path.stat().st_size
            gltf = _read_glb_json(path)
            self.assertGreater(len(gltf.get("nodes", [])), 0, f"{fname} has no glTF nodes")
            self.assertGreater(len(gltf.get("meshes", [])), 0, f"{fname} has no glTF meshes")
        # ADR-041 high-poly LOD0-2 asset budget (<= 75 MiB total models + textures)
        self.assertLessEqual(total_bytes, 75 * 1024 * 1024)

    def test_belt_station_exposes_centrifuge_drum_node(self) -> None:
        gltf = _read_glb_json(MODELS_DIR / "belt_station.glb")
        node_names = {str(n.get("name", "")) for n in gltf.get("nodes", []) if isinstance(n, dict)}
        self.assertIn("CentrifugeDrum", node_names)


if __name__ == "__main__":
    unittest.main()
