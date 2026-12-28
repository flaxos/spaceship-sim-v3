"""Sprint 82 (ADR-076) verification: native 1:1 physical meter GLBs, named hardpoint sockets, salvage_pod.glb & 3-class bridges."""
from __future__ import annotations

import json
from pathlib import Path
import unittest

from flight_lab.scale_registry import STRUCTURE_GEOMETRY, all_hull_geometries
from tools.verify_assets_hd import MODELS_DIR, parse_glb_stats, verify_all


class Sprint82AssetsAndDrydockTests(unittest.TestCase):
    def test_verify_all_22_native_1to1_assets_and_budget(self) -> None:
        rep = verify_all()
        self.assertEqual(rep["models_count"], 22)
        self.assertEqual(rep["textures_count"], 15)
        self.assertLessEqual(rep["total_mib"], 75.0)

        # Dedicated 14 m salvage_pod.glb
        pod = rep["models"]["salvage_pod.glb"]
        self.assertAlmostEqual(pod["size_m"][2], 14.0, delta=0.2)
        self.assertIn("Socket_TowRing", pod["sockets"])
        self.assertGreaterEqual(pod["LOD0"], 12000)

        # Colossal 640 m / 260 m Ø belt_station.glb with origin collar
        sta = parse_glb_stats(MODELS_DIR / "belt_station.glb")
        self.assertAlmostEqual(sta["size_m"][2], 640.0, delta=1.0)
        self.assertAlmostEqual(sta["bounds_min_m"][2], 0.0, delta=0.5)
        self.assertIn("CentrifugeDrum", sta["node_names"])
        drum_sz = sta["node_bounds_m"]["Drum_LOD0"]
        self.assertAlmostEqual(max(drum_sz[0], drum_sz[1]), 260.0, delta=6.0)
        self.assertEqual(sta["sockets"]["Socket_DockCollar"], [0.0, 0.0, 0.0])

    def test_all_six_playable_hulls_match_manifest_length_and_named_sockets(self) -> None:
        hulls = all_hull_geometries()
        core_glb_hulls = (
            "bastion_gunship",
            "corvette_escort",
            "heavy_tug",
            "kestrel_recon",
            "lab_courier",
            "morrigan_patrol",
        )
        self.assertGreaterEqual(len(hulls), 6)
        for hid in core_glb_hulls:
            self.assertIn(hid, hulls)
            spec = hulls[hid]
            target_len = float(spec["dimensions_m"][0])
            st = parse_glb_stats(MODELS_DIR / f"{hid}.glb")
            # Axial length is Godot/glTF Z axis
            self.assertAlmostEqual(
                st["size_m"][2], target_len, delta=target_len * 0.02,
                msg=f"{hid}.glb native Z length mismatch: {st['size_m']}",
            )
            # Centered symmetrically around CoM
            self.assertAlmostEqual(st["bounds_min_m"][2], -target_len * 0.5, delta=target_len * 0.02)
            self.assertAlmostEqual(st["bounds_max_m"][2], target_len * 0.5, delta=target_len * 0.02)
            for req_sock in ("Socket_BridgeEye", "Socket_DockCollar", "Socket_DriveBell", "Socket_TetherWinch"):
                self.assertIn(req_sock, st["sockets"], f"{hid}.glb missing {req_sock}")
            # Verify Socket_BridgeEye matches exact sim_to_godot conversion (-sy, sz, -sx)
            ex, ey, ez = [float(v) for v in spec["bridge_eye_offset_m"]]
            got_eye = st["sockets"]["Socket_BridgeEye"]
            self.assertAlmostEqual(got_eye[0], -ey, delta=0.05)
            self.assertAlmostEqual(got_eye[1], ez, delta=0.05)
            self.assertAlmostEqual(got_eye[2], -ex, delta=0.05)
            if spec.get("muzzle_offsets_m", {}).get("railgun"):
                self.assertIn("Socket_RailMuzzle", st["sockets"])
        # Extended role hulls must resolve `visual_model` cleanly to a validated core .glb with sockets
        for hid, spec in hulls.items():
            vis = str(spec.get("visual_model", hid))
            self.assertTrue((MODELS_DIR / f"{vis}.glb").exists(), f"{hid} visual_model {vis}.glb missing")
            vis_st = parse_glb_stats(MODELS_DIR / f"{vis}.glb")
            for req_sock in ("Socket_BridgeEye", "Socket_DockCollar", "Socket_DriveBell", "Socket_TetherWinch"):
                self.assertIn(req_sock, vis_st["sockets"], f"{hid} visual_model {vis}.glb missing {req_sock}")

    def test_exterior_structures_and_three_class_bridges_monotonic_scale(self) -> None:
        for sid in ("freighter_hull", "wreck_hulk", "salvage_pod"):
            target = float(STRUCTURE_GEOMETRY[sid]["dimensions_m"][0])
            st = parse_glb_stats(MODELS_DIR / f"{sid}.glb")
            self.assertAlmostEqual(st["size_m"][2], target, delta=target * 0.02)
        bcn = parse_glb_stats(MODELS_DIR / "nav_beacon.glb")
        self.assertAlmostEqual(max(bcn["size_m"]), 10.0, delta=0.2)

        sm = parse_glb_stats(MODELS_DIR / "bridge_courier.glb")["size_m"]
        md = parse_glb_stats(MODELS_DIR / "bridge_corvette.glb")["size_m"]
        lg = parse_glb_stats(MODELS_DIR / "bridge_tug.glb")["size_m"]
        self.assertLess(sm[0], md[0], "SMALL_CANOPY must be narrower than MEDIUM_DECK")
        self.assertLess(md[0], lg[0], "MEDIUM_DECK must be narrower than LARGE_CIC")
        self.assertLess(sm[2], md[2], "SMALL_CANOPY must be shorter than MEDIUM_DECK")
        self.assertLess(md[2], lg[2], "MEDIUM_DECK must be shorter than LARGE_CIC")

    def test_asset_manifest_json_in_sync_with_all_22_glbs(self) -> None:
        manifest_path = MODELS_DIR / "asset_manifest.json"
        self.assertTrue(manifest_path.is_file())
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(len(manifest), 22)
        self.assertIn("salvage_pod.glb", manifest)
        for fname, meta in manifest.items():
            p = MODELS_DIR / fname
            self.assertTrue(p.is_file())
            self.assertEqual(int(meta["bytes"]), p.stat().st_size)
            self.assertIn("size_m", meta)
            self.assertEqual(len(meta["size_m"]), 3)


if __name__ == "__main__":
    unittest.main()
