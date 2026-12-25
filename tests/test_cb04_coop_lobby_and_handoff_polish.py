"""CB-04 · Multi-crew co-op lobby & seat handoff clarity tests (ADR-142)."""
from __future__ import annotations

import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestCb04CoopLobbyAndHandoffPolish(unittest.TestCase):
    def test_web_and_godot_coop_lobby_guidance(self) -> None:
        html = (REPO_ROOT / "web_cockpit" / "universe.html").read_text(encoding="utf-8")
        js = (REPO_ROOT / "web_cockpit" / "js" / "pages" / "universe.js").read_text(encoding="utf-8")
        gd = (REPO_ROOT / "cockpit" / "lobby_panel.gd").read_text(encoding="utf-8")

        self.assertIn("puLobbyGuideBanner", html)
        self.assertIn("puLobbyGuideBanner", js)
        self.assertIn("INCOMING HANDOFF OFFER", js)
        self.assertIn("switchActiveShip(s.ship_id)", js)
        self.assertIn("OFFER HANDOFF", gd)
        self.assertIn("ACCEPT HANDOFF", gd)
        self.assertIn("CANCEL HANDOFF", gd)
        self.assertIn("_pu_lobby_hint_lbl", gd)


if __name__ == "__main__":
    unittest.main()
