"""PU-50 parity verification: Python /api/v2/story-arcs & fire_solution contracts align with Godot UI."""
from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from tests.test_pu37_sector_crises_arbitrage_and_mining_charters import _LiveGwThread, _http_json

REPO_ROOT = Path(__file__).resolve().parents[1]


class TestPu50GodotStoryAndCombatParity(unittest.TestCase):
    def test_story_arcs_rest_and_fire_solution_fow_contracts_match_godot(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pu50_parity_") as td:
            gw = _LiveGwThread(Path(td) / "pu50.db", seed=5001)
            gw.start()
            try:
                tok = gw.creds["accounts"]["captain"]["token"]
                hdr = {"Authorization": f"Bearer {tok}"}

                st0, sa0 = _http_json(f"{gw.url}/api/v2/story-arcs?ship_id=hesper_01", headers=hdr)
                self.assertEqual(st0, 200, sa0)
                self.assertTrue(sa0.get("ok"))
                self.assertGreaterEqual(len(sa0.get("arcs") or []), 3)

                st1, sa1 = _http_json(
                    f"{gw.url}/api/v2/story-arcs/arc_ceres_water_compact/start",
                    method="POST",
                    headers=hdr,
                    body={"ship_id": "hesper_01"},
                )
                self.assertEqual(st1, 200, sa1)
                act = sa1.get("active_arc") or {}
                self.assertEqual(act.get("arc_id"), "arc_ceres_water_compact")
                ch = act.get("current_chapter") or {}
                self.assertIn("objective_met", ch)
                self.assertTrue(ch.get("objective_met"))
                self.assertGreaterEqual(len(ch.get("choices") or []), 2)

                st2, sa2 = _http_json(
                    f"{gw.url}/api/v2/story-arcs/arc_ceres_water_compact/choose",
                    method="POST",
                    headers=hdr,
                    body={"ship_id": "hesper_01", "choice_id": "priority_dispatch"},
                )
                self.assertEqual(st2, 200, sa2)
                self.assertEqual((sa2.get("active_arc") or {}).get("selected_choice_id"), "priority_dispatch")

                st3, sa3 = _http_json(
                    f"{gw.url}/api/v2/story-arcs/arc_ceres_water_compact/claim",
                    method="POST",
                    headers=hdr,
                    body={"ship_id": "hesper_01", "choice_id": "priority_dispatch"},
                )
                self.assertEqual(st3, 200, sa3)
                self.assertGreater(float(sa3.get("paid_cr", 0.0)), 0.0)
                self.assertGreater(int(sa3.get("standing_pts", 0)), 0)

                # Calm state omits fire_solution
                st_b0, st_json = _http_json(
                    f"{gw.url}/api/v2/ships/hesper_01/state",
                    headers=hdr,
                )
                self.assertEqual(st_b0, 200, st_json)
                bv0 = st_json.get("bridge_view") or {}
                self.assertNotIn("fire_solution", (bv0.get("combat") or {}))
            finally:
                gw.stop()

    def test_godot_source_wiring_complete(self) -> None:
        pc_src = (REPO_ROOT / "cockpit" / "pu_client.gd").read_text(encoding="utf-8")
        op_src = (REPO_ROOT / "cockpit" / "orbital_transfer_panel.gd").read_text(encoding="utf-8")
        ops_src = (REPO_ROOT / "cockpit" / "ops_panel.gd").read_text(encoding="utf-8")
        inst_src = (REPO_ROOT / "cockpit" / "instruments.gd").read_text(encoding="utf-8")
        helm_src = (REPO_ROOT / "cockpit" / "helm.gd").read_text(encoding="utf-8")

        for sym in ("fetch_story_arcs", "start_story_arc", "choose_story_arc_option", "claim_story_arc_reward", '"fire_solution"'):
            self.assertIn(sym, pc_src)
        for sym in ("PuStoryArcsToggleBtn", "PuStoryArcsBox", "PuStoryArcCardsGrid", "PuFireSolutionBanner", "story_arc_claim_requested"):
            self.assertIn(sym, op_src)
        self.assertIn("OpsFireSolutionBanner", ops_src)
        self.assertIn("fire_solution_strip", inst_src)
        for sig in ("story_arc_start_requested", "story_arc_choice_requested", "story_arc_claim_requested"):
            self.assertIn(sig, helm_src)


if __name__ == "__main__":
    unittest.main()
