"""CS-11 · Bundled Outer Frontier Starter Content Pack tests (ADR-137)."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from flight_lab.creation.pack_manager import list_packs_status
from flight_lab.creation.registry import ContentRegistry
from flight_lab.creation.starter_pack import (
    STARTER_HULL_IDS,
    STARTER_PACK_ID,
    STARTER_SCENARIO_IDS,
    describe_outer_frontier_starter_pack,
    install_outer_frontier_starter_pack,
)
from flight_lab.creation.studio_server import dispatch_creator_api

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestCs11StarterContentPack(unittest.TestCase):
    def test_starter_pack_install_and_api_wiring(self) -> None:
        with tempfile.TemporaryDirectory(prefix="cs11_starter_") as tmp:
            cdir = Path(tmp) / "content"
            reg = ContentRegistry(cdir)

            before = describe_outer_frontier_starter_pack(content_dir=cdir)
            self.assertFalse(before["installed"])
            self.assertEqual(before["pack_id"], STARTER_PACK_ID)

            # Observer / non-admin blocked on write
            blocked = dispatch_creator_api(
                "POST",
                "/api/v2/creator/starter-pack/install",
                {},
                registry=reg,
                can_write=False,
            )
            self.assertIsNotNone(blocked)
            self.assertEqual(blocked[0], 403)

            # Admin install creates 2 custom hulls, 2 custom scenarios, and registered .ssv3pack
            resp = dispatch_creator_api(
                "POST",
                "/api/v2/creator/starter-pack/install",
                {"overwrite": True},
                registry=reg,
                can_write=True,
            )
            self.assertIsNotNone(resp)
            status, payload = resp
            self.assertEqual(status, 200, payload)
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["pack_id"], STARTER_PACK_ID)
            self.assertEqual(tuple(payload["installed_hulls"]), STARTER_HULL_IDS)
            self.assertEqual(tuple(payload["installed_scenarios"]), STARTER_SCENARIO_IDS)
            self.assertGreater(payload["archive_bytes"], 500)

            after = dispatch_creator_api(
                "GET",
                "/api/v2/creator/starter-pack",
                {},
                registry=reg,
                can_write=True,
            )
            self.assertEqual(after[0], 200)
            self.assertTrue(after[1]["installed"])

            reg.reload(force=True)
            for hid in STARTER_HULL_IDS:
                self.assertIn(hid, reg.list_hull_ids())
                self.assertIsNotNone(reg.get_hull(hid))
            for sid in STARTER_SCENARIO_IDS:
                self.assertTrue(reg.has_scenario(sid))
                self.assertIsNotNone(reg.get_scenario(sid))

            packs = list_packs_status(cdir)
            inst_ids = {p["pack_id"] for p in packs["installed_packs"]}
            self.assertIn(STARTER_PACK_ID, inst_ids)

            # Idempotent re-install succeeds without duplicating or failing
            again = install_outer_frontier_starter_pack(content_dir=cdir, overwrite=False)
            self.assertTrue(again["ok"])

    def test_web_and_godot_hooks_present(self) -> None:
        html = (REPO_ROOT / "web_cockpit" / "creator.html").read_text(encoding="utf-8")
        js = (REPO_ROOT / "web_cockpit" / "js" / "pages" / "creator_proving.js").read_text(encoding="utf-8")
        gd_api = (REPO_ROOT / "cockpit" / "creator_api_client.gd").read_text(encoding="utf-8")
        gd_tab = (REPO_ROOT / "cockpit" / "menu" / "creator" / "proving_packs_tab.gd").read_text(encoding="utf-8")

        self.assertIn("pkInstallStarterBtn", html)
        self.assertIn("pkInstallStarterBtn", js)
        self.assertIn("/api/v2/creator/starter-pack/install", js)
        self.assertIn("starter_pack_install", gd_api)
        self.assertIn("install_starter_pack", gd_tab)


if __name__ == "__main__":
    unittest.main()
