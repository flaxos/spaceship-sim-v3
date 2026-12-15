"""Sprint 37 tests: high-poly Blender LOD0-2 assets & 2K PBR texture atlas verification (ADR-041)."""
from __future__ import annotations

import unittest

from tools.verify_assets_hd import verify_all


class Sprint37AssetsHdTests(unittest.TestCase):
    def test_high_poly_lod_hierarchy_and_2k_pbr_budget(self) -> None:
        rep = verify_all()
        self.assertGreaterEqual(rep["models_count"], 21)
        self.assertEqual(rep["textures_count"], 15)
        self.assertLessEqual(rep["total_mib"], 75.0)
        self.assertGreaterEqual(rep["models"]["corvette_escort.glb"]["LOD0"], 18000)
        self.assertGreaterEqual(rep["models"]["belt_station.glb"]["LOD0"], 45000)
        self.assertGreaterEqual(rep["models"]["bridge_corvette.glb"]["LOD0"], 25000)
        self.assertGreaterEqual(rep["models"]["asteroid_01.glb"]["LOD0"], 3800)
