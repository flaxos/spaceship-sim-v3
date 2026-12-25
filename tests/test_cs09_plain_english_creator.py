"""CS-09 Verification: Creation Studio Plain-English UX Copy Pass (ADR-135)."""
from __future__ import annotations

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class TestCs09PlainEnglishCreator(unittest.TestCase):
    def test_creator_html_and_godot_use_plain_english_titles(self) -> None:
        html = (ROOT / "web_cockpit" / "creator.html").read_text(encoding="utf-8")
        gd = (ROOT / "cockpit" / "menu" / "creation_suite_workspace.gd").read_text(encoding="utf-8")

        for expected in (
            "CREATION STUDIO · SHIPS, MISSIONS &amp; WORLDS",
            "01 · SHIPS &amp; HULLS",
            "02 · MISSIONS",
            "04 · GAME MASTER",
            "05 · GAME BALANCE",
            "07 · 3D &amp; EFFECTS",
            "08 · PLAYTEST &amp; PACKS",
            "SHIP VALIDATION &amp; STATS CHECK",
            "MISSION DRY-RUN CHECK",
            "STORY FLOW CHECK",
            "PLAYTEST BENCHMARK &amp; MOD PACK MANAGER",
        ):
            self.assertIn(expected, html, f"Missing CS-09 plain-English heading: {expected}")

        for old in (
            "OMNISCIENT GOD-VIEW &amp; GM CONTROLS",
            "DAG LINTER AUDIT",
            "STOCK-VS-MODIFIED DIFF &amp; CONSERVATION",
            "CERTIFIED · CONSERVATION LAWS SATISFIED",
        ):
            self.assertNotIn(old, html, f"Stale jargon remained in creator.html: {old}")

        self.assertIn("CREATION STUDIO · SHIPS, MISSIONS & WORLDS", gd)
        self.assertIn("01 · SHIPS & HULLS", gd)


if __name__ == "__main__":
    unittest.main()
