"""CS-12 · Creation Studio to Universe bridge & plain-English pack errors (ADR-138)."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from flight_lab.creation.pack_manager import explain_pack_error
from flight_lab.creation.registry import ContentRegistry
from flight_lab.creation.studio_server import dispatch_creator_api

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestCs12CreatorUniverseBridge(unittest.TestCase):
    def test_pack_error_explanations_and_api_field(self) -> None:
        self.assertIn("selected", explain_pack_error("pack_empty:select_at_least_one").lower())
        self.assertIn("semver" if False else "dots", explain_pack_error("invalid_pack_semver:1.0").lower())
        self.assertIn("security", explain_pack_error("pack_quarantined:symlink_entry_forbidden:foo").lower())

        with tempfile.TemporaryDirectory(prefix="cs12_pack_") as tmp:
            reg = ContentRegistry(Path(tmp) / "content")
            resp = dispatch_creator_api(
                "POST",
                "/api/v2/creator/packs/build",
                {"pack": {"pack_id": "empty_pack", "version": "1.0.0", "include": {}}},
                registry=reg,
                can_write=True,
            )
            self.assertIsNotNone(resp)
            self.assertEqual(resp[0], 400)
            self.assertIn("pack_empty", resp[1]["error"])
            self.assertTrue(resp[1].get("error_friendly"))

    def test_universe_bridge_links_and_handlers(self) -> None:
        html = (REPO_ROOT / "web_cockpit" / "creator.html").read_text(encoding="utf-8")
        js = (REPO_ROOT / "web_cockpit" / "js" / "pages" / "creator_shipyard.js").read_text(encoding="utf-8")
        self.assertIn("creatorPlayUniverseBtn", html)
        self.assertIn("spawnPuPlayLink", html)
        self.assertIn("buildUniverseHref", js)
        self.assertIn("syncUniverseBridgeLinks", js)


if __name__ == "__main__":
    unittest.main()
