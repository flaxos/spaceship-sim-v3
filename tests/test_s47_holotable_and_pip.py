"""Sprint 47 (ADR-051): PiP External Orientation Ghost & Unified 3D CIC Holotable contract tests."""
from __future__ import annotations

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
COCKPIT = ROOT / "cockpit"


class Sprint47HolotableAndPipTests(unittest.TestCase):
    def test_new_scripts_present_paced_and_zero_fallback_fonts(self) -> None:
        required = [
            COCKPIT / "orientation_ghost_pip.gd",
            COCKPIT / "tactical_holotable_3d.gd",
            COCKPIT / "cic_holotable_overlay.gd",
        ]
        for path in required:
            self.assertTrue(path.exists(), f"Missing Sprint 47 script: {path}")
            txt = path.read_text(encoding="utf-8")
            self.assertNotIn("fallback_font", txt)
            self.assertNotIn("SystemFont.new()", txt)

        pip_txt = (COCKPIT / "orientation_ghost_pip.gd").read_text(encoding="utf-8")
        self.assertIn("UPDATE_INTERVAL_USEC := 33_333", pip_txt)
        self.assertIn("SubViewport.UPDATE_ONCE", pip_txt)
        self.assertIn("ExpanseTokens.symbol_color", pip_txt)

        holo_txt = (COCKPIT / "tactical_holotable_3d.gd").read_text(encoding="utf-8")
        self.assertIn("DOCKED_UPDATE_USEC := 33_333", holo_txt)
        self.assertIn('FRAME_MODES := ["SHIP-REL", "TGT-REL", "INERTIAL"]', holo_txt)
        self.assertIn("MIN_ZOOM_M := 250.0", holo_txt)
        self.assertIn("MAX_ZOOM_M := 250_000.0", holo_txt)
        self.assertIn("_draw_elevation_stem", holo_txt)
        self.assertIn("cpa_threats", holo_txt)

    def test_panels_consolidated_onto_unified_holotable_and_helm_wired(self) -> None:
        for panel_name in ("helm_plot_panel.gd", "ops_panel.gd", "command_panel.gd"):
            txt = (COCKPIT / panel_name).read_text(encoding="utf-8")
            self.assertIn('preload("res://tactical_holotable_3d.gd")', txt, f"{panel_name} not using unified TacticalHolotable3D")

        helm_txt = (COCKPIT / "helm.gd").read_text(encoding="utf-8")
        self.assertIn('preload("res://orientation_ghost_pip.gd")', helm_txt)
        self.assertIn('preload("res://cic_holotable_overlay.gd")', helm_txt)
        self.assertIn("_toggle_holotable", helm_txt)
        self.assertIn("_propagate_palette", helm_txt)

        rails_txt = (COCKPIT / "theme" / "layout_rails.gd").read_text(encoding="utf-8")
        self.assertIn('"orientation_pip"', rails_txt)
        self.assertIn('"holotable_fullscreen"', rails_txt)


if __name__ == "__main__":
    unittest.main()
