"""Sprint 49 (ADR-053): Contextual Spotlight Overlay, 3D Ghost Trajectories & [?] Inspector Contract Tests."""

import re
import unittest
from pathlib import Path

from flight_lab.shakedown import SHAKEDOWN_GATES

ROOT = Path(__file__).resolve().parents[1]
COCKPIT = ROOT / "cockpit"


class Sprint49ContextualGuideAndInspectorTests(unittest.TestCase):
    def test_contextual_guide_covers_all_12_gates_and_zero_fallback_fonts(self) -> None:
        guide_src = (COCKPIT / "contextual_guide.gd").read_text(encoding="utf-8")
        insp_src = (COCKPIT / "instrument_inspector.gd").read_text(encoding="utf-8")

        for name, src in (("contextual_guide.gd", guide_src), ("instrument_inspector.gd", insp_src)):
            self.assertNotIn("ThemeDB.fallback_font", src, f"{name} must use MSDF ExpanseTheme fonts")
            self.assertNotIn("SystemFont.new()", src, f"{name} must not construct SystemFont")

        for g in SHAKEDOWN_GATES:
            gid = g["id"]
            self.assertIn(f'"{gid}":', guide_src, f"Missing GATE_PHYSICS entry for {gid} in contextual_guide.gd")

        for field in ("what", "measures", "why", "controls_kb", "controls_hotas", "confirm", "if_wrong", "eq"):
            matches = re.findall(rf'"{field}":', insp_src)
            self.assertGreaterEqual(len(matches), 12, f"Expected >= 12 catalog entries with '{field}' in instrument_inspector.gd")

    def test_helm_flight_view_sound_and_settings_wired_with_safe_hotkeys(self) -> None:
        helm_src = (COCKPIT / "helm.gd").read_text(encoding="utf-8")
        fv_src = (COCKPIT / "flight_view.gd").read_text(encoding="utf-8")
        snd_src = (COCKPIT / "sound_engine.gd").read_text(encoding="utf-8")
        set_src = (COCKPIT / "menu" / "settings_panel.gd").read_text(encoding="utf-8")

        self.assertIn('preload("res://contextual_guide.gd")', helm_src)
        self.assertIn('preload("res://instrument_inspector.gd")', helm_src)
        self.assertIn("raw_code == KEY_SLASH and kev.shift_pressed", helm_src)
        self.assertIn("raw_code == KEY_F1 and kev.alt_pressed", helm_src)
        self.assertIn("raw_code == KEY_H and kev.alt_pressed", helm_src)
        self.assertIn('["?", "inspect",', helm_src)

        self.assertIn("_make_shakedown_ghosts", fv_src)
        self.assertIn("_update_shakedown_ghosts", fv_src)
        for gid in ("M0.3", "M0.4", "M0.6", "M0.7"):
            self.assertIn(f'"{gid}"', fv_src)

        self.assertIn("play_instructor_cue", snd_src)
        self.assertIn("VOICE+TEXT", snd_src)
        self.assertIn("TEXT ONLY", snd_src)
        self.assertIn("MINIMAL BEEP", snd_src)
        self.assertIn("instructor_audio_mode", set_src)


if __name__ == "__main__":
    unittest.main()
