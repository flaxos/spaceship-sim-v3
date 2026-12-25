"""CB-03 · Tow tether, wreck salvage step guidance & blockade interaction tests (ADR-141)."""
from __future__ import annotations

import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestCb03TowSalvageAndBlockades(unittest.TestCase):
    def test_web_and_godot_tether_salvage_and_blockade_guidance(self) -> None:
        html = (REPO_ROOT / "web_cockpit" / "universe.html").read_text(encoding="utf-8")
        js = (REPO_ROOT / "web_cockpit" / "js" / "pages" / "universe.js").read_text(encoding="utf-8")
        gd = (REPO_ROOT / "cockpit" / "orbital_transfer_panel.gd").read_text(encoding="utf-8")

        self.assertIn("puTetherStepsBanner", html)
        self.assertIn("puTetherRendezvousBtn", html)
        self.assertIn("puTetherStepsBanner", js)
        self.assertIn("puTetherRendezvousBtn", js)
        self.assertIn("LOCK RAIDER", js)
        self.assertIn("PLOT TO ", js)
        self.assertIn("Close <=120m & <=1.25 m/s, attach tow & deliver to berth", gd)
        self.assertIn("Lock & neutralize blockade raider", gd)


if __name__ == "__main__":
    unittest.main()
