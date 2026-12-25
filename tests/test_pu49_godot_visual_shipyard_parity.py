"""PU-49 contract verification: Python drydock range_calculator & visual hull fields align with Godot UI."""
from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from tests.test_pu37_sector_crises_arbitrage_and_mining_charters import _LiveGwThread, _http_json


class TestPu49GodotVisualShipyardParity(unittest.TestCase):
    def test_sol_drydock_catalog_contains_all_godot_shipyard_and_range_fields(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pu49_dd_") as td:
            gw = _LiveGwThread(Path(td) / "pu49.db", seed=4901)
            gw.start()
            try:
                tok = gw.creds["accounts"]["captain"]["token"]
                st, dd = _http_json(
                    f"{gw.url}/api/v2/ships/hesper_01/drydock",
                    headers={"Authorization": f"Bearer {tok}"},
                )
            finally:
                gw.stop()

        self.assertEqual(st, 200, dd)
        self.assertTrue(dd.get("ok"))
        rc = dd.get("range_calculator") or {}
        self.assertIn("current_drive_profile", rc)
        self.assertIn("main_fuel_kg", rc)
        self.assertIn("main_fuel_cap_kg", rc)
        self.assertIn("current_dv_km_s", rc)
        self.assertIn("full_tank_dv_km_s", rc)
        dps = rc.get("drive_profiles") or []
        self.assertGreaterEqual(len(dps), 2)
        for dp in dps:
            self.assertIn("profile_id", dp)
            self.assertIn("name", dp)
            self.assertIn("equipped", dp)
            self.assertIn("cost_cr", dp)
            self.assertIn("current_dv_km_s", dp)
            self.assertIn("full_tank_dv_km_s", dp)
            reach = dp.get("reachability") or {}
            self.assertIn("local_orbit", reach)
            self.assertIn("mars", reach)
            self.assertIn("saturn", reach)
        hulls = dd.get("shipyard_hulls") or []
        self.assertGreaterEqual(len(hulls), 3)
        for h in hulls:
            self.assertIn("hull_id", h)
            self.assertIn("name", h)
            self.assertIn("recommended_role", h)
            self.assertIn("cargo_cap_kg", h)
            self.assertIn("fuel_cap_kg", h)
            self.assertIn("dry_mass_kg", h)
            self.assertIn("weapons_summary", h)
            self.assertIn("cost_cr", h)
            self.assertIn("eligible", h)


if __name__ == "__main__":
    unittest.main()
