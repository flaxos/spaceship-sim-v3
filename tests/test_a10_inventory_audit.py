"""A10.0 Surface Inventory & Baseline Verification Tests."""
from __future__ import annotations

import json
from pathlib import Path
import unittest

from tools.audit_a10_inventory import INVENTORY_PATH, ROOT, verify_inventory


class TestA10SurfaceInventory(unittest.TestCase):
    def test_inventory_matches_live_repository(self) -> None:
        ok, errors = verify_inventory(INVENTORY_PATH)
        self.assertTrue(ok, f"A10 surface inventory verification failed: {errors}")

    def test_ceres_pilot_and_conflict_ledger_complete(self) -> None:
        data = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
        self.assertEqual(data["schema_version"], "a10.inventory.v1")
        self.assertGreaterEqual(len(data["ceres_pilot_matrix"]), 16)
        self.assertEqual(len(data["prototype_conflicts"]), 7)
        for row in data["ceres_pilot_matrix"]:
            self.assertTrue(row["string_key"])
            self.assertTrue(row["endpoint_or_command"])
            self.assertTrue(row["success_evidence"])
            self.assertIn(row["classification"], ("copy_only", "behavior_unclear", "separate_product_request"))

    def test_baseline_visual_artifacts_present_and_bounded(self) -> None:
        baseline_dir = ROOT / "docs" / "persistent" / "a10_inventory" / "baseline"
        metrics_path = baseline_dir / "before_metrics.json"
        self.assertTrue(metrics_path.is_file(), "before_metrics.json missing")
        metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
        self.assertEqual(metrics["console_errors"], [])
        self.assertEqual(
            set(metrics["captures"].keys()),
            {"desktop_1440_bridge", "desktop_1280_route", "phone_390_portrait"},
        )
        total_bytes = 0
        for name, entry in metrics["captures"].items():
            png = baseline_dir / entry["file"]
            self.assertTrue(png.is_file(), f"Missing baseline PNG for {name}: {png}")
            total_bytes += png.stat().st_size
        # Keep checked-in baseline screenshots well under 1 MiB
        self.assertLess(total_bytes, 1024 * 1024)


if __name__ == "__main__":
    unittest.main()
