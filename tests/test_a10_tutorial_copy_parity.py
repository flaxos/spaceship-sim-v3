"""A10.5 Verification: STE-300 observable tutorial copy, opener/story/hub display-only lore pass, and strict scenario audit."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from flight_lab.shakedown import SHAKEDOWN_GATES
from flight_lab.universe.career_opener import OPENER_STEP_SPECS
from flight_lab.universe.sol_hubs import _HUB_THEMES
from flight_lab.universe.story_arcs import STORY_ARC_DEFINITIONS, UNLOCK_DESCRIPTIONS

FRANCHISE_DISPLAY_TERMS = ("Epstein", "Tycho", "MCRN", "UNN", "G-Juice", "Belter", "Rocinante")


class TestA10TutorialCopyParity(unittest.TestCase):
    def test_01_shakedown_gates_follow_observable_ste300_contract(self) -> None:
        self.assertEqual(len(SHAKEDOWN_GATES), 12)
        for gate in SHAKEDOWN_GATES:
            gid = gate["id"]
            for field in ("title", "what", "measures", "why", "action_kb", "action_hotas", "confirm", "if_wrong"):
                txt = str(gate.get(field, "")).strip()
                self.assertTrue(txt, f"Gate {gid} missing {field}")
                self.assertLessEqual(len(txt), 120, f"Gate {gid}.{field} too verbose ({len(txt)} chars): {txt}")
                for bad in FRANCHISE_DISPLAY_TERMS:
                    self.assertNotIn(bad, txt, f"Franchise term {bad!r} in gate {gid}.{field}")
            # Device-neutral STE-300 verb discipline (no mouse-only "Click" in actions)
            self.assertNotIn("click ", gate["action_kb"].lower(), f"Gate {gid} action_kb should use Select")
            self.assertNotIn("click ", gate["action_hotas"].lower(), f"Gate {gid} action_hotas should use Select")

    def test_02_career_opener_and_story_arcs_clean_display_copy_and_preserve_ids(self) -> None:
        self.assertEqual([s["step_id"] for s in OPENER_STEP_SPECS], ["undock", "flip_burn", "paid_delivery", "refuel", "mining_sensor"])
        for step in OPENER_STEP_SPECS:
            for field in ("title", "prompt", "action_label"):
                txt = str(step[field])
                for bad in FRANCHISE_DISPLAY_TERMS:
                    self.assertNotIn(bad, txt, f"Franchise term {bad!r} in opener {step['step_id']}.{field}: {txt}")
            # Action labels use STE-300 sentence case, not ALL-CAPS shouting
            self.assertNotEqual(step["action_label"], step["action_label"].upper(), step["action_label"])

        # Persistent unlock & arc IDs remain immutable while display copy uses Wick Yard / Belt Yard Union / Longburn drive
        self.assertIn("unlock_tycho_refit_discount", UNLOCK_DESCRIPTIONS)
        for uid, desc in UNLOCK_DESCRIPTIONS.items():
            for bad in FRANCHISE_DISPLAY_TERMS:
                self.assertNotIn(bad, desc["title"], f"{uid}.title")
                self.assertNotIn(bad, desc["effect"], f"{uid}.effect")

        arc_ids = {a["arc_id"] for a in STORY_ARC_DEFINITIONS}
        self.assertIn("arc_tycho_shipwright_guild", arc_ids)
        for arc in STORY_ARC_DEFINITIONS:
            for field in ("title", "faction_name", "summary", "completion_unlock_label"):
                txt = str(arc.get(field, ""))
                for bad in FRANCHISE_DISPLAY_TERMS:
                    self.assertNotIn(bad, txt, f"Arc {arc['arc_id']}.{field}: {txt}")
            for ch in arc.get("chapters", ()):
                for field in ("title", "objective_hint"):
                    txt = str(ch.get(field, ""))
                    for bad in FRANCHISE_DISPLAY_TERMS:
                        self.assertNotIn(bad, txt, f"Arc {arc['arc_id']}/{ch['chapter_id']}.{field}: {txt}")
                for choice in ch.get("choices", ()):
                    lbl = str(choice.get("label", ""))
                    for bad in FRANCHISE_DISPLAY_TERMS:
                        self.assertNotIn(bad, lbl, f"Choice {choice['choice_id']}: {lbl}")

    def test_03_hubs_and_civilian_encounters_clean_display_copy_and_preserve_ids(self) -> None:
        self.assertIn("tycho", _HUB_THEMES)
        for hid, prof in _HUB_THEMES.items():
            for field in ("hub_name", "tagline", "silhouette_label", "local_specialty"):
                txt = str(prof.get(field, ""))
                for bad in FRANCHISE_DISPLAY_TERMS:
                    self.assertNotIn(bad, txt, f"Hub {hid}.{field}: {txt}")

        enc = json.loads((ROOT / "flight_lab" / "universe" / "civilian_encounters.json").read_text(encoding="utf-8"))
        tids = {t["id"] for t in enc["templates"]}
        self.assertIn("belt_quiet_lantern", tids)
        self.assertIn("tycho_slipway_check", tids)
        for tmpl in enc["templates"]:
            for txt in [tmpl.get("title", ""), *tmpl.get("senders", [])]:
                for bad in FRANCHISE_DISPLAY_TERMS:
                    self.assertNotIn(bad, str(txt), f"Encounter {tmpl['id']}: {txt}")
            for bid, beat in (tmpl.get("beats") or {}).items():
                for field in ("reason", "task", "text", "expiry"):
                    txt = str(beat.get(field, ""))
                    for bad in FRANCHISE_DISPLAY_TERMS:
                        self.assertNotIn(bad, txt, f"Encounter {tmpl['id']}.{bid}.{field}: {txt}")
                for ch in beat.get("choices") or ():
                    for field in ("label", "outcome"):
                        txt = str(ch.get(field, ""))
                        for bad in FRANCHISE_DISPLAY_TERMS:
                            self.assertNotIn(bad, txt, f"Encounter {tmpl['id']}.{bid}.{ch['id']}.{field}: {txt}")

    def test_04_strict_50_scenario_audit_green(self) -> None:
        res = subprocess.run(
            [sys.executable, "-m", "tools.audit_scenarios", "--strict"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=90,
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)


if __name__ == "__main__":
    unittest.main()
