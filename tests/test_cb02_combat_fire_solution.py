"""CB-02 · Combat feel & authoritative fire_solution guidance tests (ADR-140)."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from flight_lab.universe.bridge_view import build_bridge_view
from flight_lab.universe.ceres_world import create_ceres_universe

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestCb02CombatFireSolution(unittest.TestCase):
    def test_fire_solution_advice_and_fow_isolation(self) -> None:
        with tempfile.TemporaryDirectory(prefix="cb02_fs_") as tmp:
            db_path = Path(tmp) / "ceres_cb02.db"
            world, creds = create_ceres_universe(db_path, seed=42)
            cap_id = creds["accounts"]["captain"]["account_id"]
            adm_id = creds["accounts"]["admin"]["account_id"]
            try:
                # Calm docked baseline has no fire_solution clutter
                bv0 = build_bridge_view(
                    account_id=cap_id,
                    ship_id="hesper_01",
                    runtime=world.runtime,
                    auth=world.auth,
                    catalogue=world.catalogue,
                    scheduler=world.scheduler,
                    combat=world.combat,
                )
                self.assertIsNotNone(bv0)
                self.assertNotIn("fire_solution", bv0["combat"])

                # Spawn a dark pirate first -> FoW MUST NOT leak fire_solution before detection
                s_dark, res_dark = world.director.spawn_entity(
                    {
                        "entity_kind": "pirate_ambush",
                        "entity_id": "raider_dark_cb02",
                        "hull_id": "corvette_escort",
                        "placement_mode": "relative_ship",
                        "reference_ship_id": "hesper_01",
                        "distance_km": 15.0,
                        "broadcast_transponder": False,
                    },
                    admin_principal_id=adm_id,
                )
                self.assertEqual(s_dark, 200, res_dark)
                bv_dark = build_bridge_view(
                    account_id=cap_id,
                    ship_id="hesper_01",
                    runtime=world.runtime,
                    auth=world.auth,
                    catalogue=world.catalogue,
                    scheduler=world.scheduler,
                    combat=world.combat,
                )
                self.assertNotIn("fire_solution", bv_dark["combat"])

                # Spawn a transponder-lit hostile pirate corsair within 12 km
                s_code, res = world.director.spawn_entity(
                    {
                        "entity_kind": "pirate_ambush",
                        "entity_id": "raider_cb02",
                        "hull_id": "corvette_escort",
                        "placement_mode": "relative_ship",
                        "reference_ship_id": "hesper_01",
                        "distance_km": 12.0,
                        "broadcast_transponder": True,
                    },
                    admin_principal_id=adm_id,
                )
                self.assertEqual(s_code, 200, res)
                self.assertTrue(res["ok"], res)

                bv1_docked = build_bridge_view(
                    account_id=cap_id,
                    ship_id="hesper_01",
                    runtime=world.runtime,
                    auth=world.auth,
                    catalogue=world.catalogue,
                    scheduler=world.scheduler,
                    combat=world.combat,
                )
                self.assertIn("Undock", bv1_docked["combat"]["fire_solution"]["advice"])

                # Undock -> unlocked visible hostile prompts LOCK TGT
                world.scheduler.nodes["hesper_01"].fidelity = "ACTIVE"
                bv1 = build_bridge_view(
                    account_id=cap_id,
                    ship_id="hesper_01",
                    runtime=world.runtime,
                    auth=world.auth,
                    catalogue=world.catalogue,
                    scheduler=world.scheduler,
                    combat=world.combat,
                )
                fs = bv1["combat"].get("fire_solution")
                self.assertIsInstance(fs, dict)
                self.assertEqual(fs["target_id"], "raider_cb02")
                self.assertFalse(fs["locked"])
                self.assertIn("LOCK TGT", fs["advice"])
                self.assertGreater(fs["lead_time_s"], 0.0)

                # Lock the target -> fire_solution tracks locked target
                rec = world.runtime.registry.get("hesper_01")
                rec.actor.pu_selected_target_id = "raider_cb02"
                bv2 = build_bridge_view(
                    account_id=cap_id,
                    ship_id="hesper_01",
                    runtime=world.runtime,
                    auth=world.auth,
                    catalogue=world.catalogue,
                    scheduler=world.scheduler,
                    combat=world.combat,
                )
                fs2 = bv2["combat"].get("fire_solution")
                self.assertIsInstance(fs2, dict)
                self.assertTrue(fs2["locked"])
                self.assertIsNotNone(fs2["boresight_err_deg"])
                self.assertTrue(any(k in fs2["advice"] for k in ("FIRE RAIL", "ALIGN TGT", "TORPEDO", "Tracking")))
            finally:
                world.close()

    def test_web_combat_banner_present(self) -> None:
        html = (REPO_ROOT / "web_cockpit" / "universe.html").read_text(encoding="utf-8")
        js = (REPO_ROOT / "web_cockpit" / "js" / "pages" / "universe.js").read_text(encoding="utf-8")
        self.assertIn("puFireSolutionBanner", html)
        self.assertIn("puFireSolutionBanner", js)
        self.assertIn("cbt.fire_solution", js)


if __name__ == "__main__":
    unittest.main()
