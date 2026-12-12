"""Sprint 40 (ADR-044) Expanse Tactile Glass design system, MSDF fonts, SVG icons & palette contract tests."""
from __future__ import annotations

import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
COCKPIT = ROOT / "cockpit"


class Sprint40DesignSystemTests(unittest.TestCase):
    def test_zero_fallback_font_and_zero_system_font_in_cockpit(self) -> None:
        bad_fallback: list[str] = []
        bad_sysfont: list[str] = []
        for gd in sorted(COCKPIT.rglob("*.gd")):
            if "tests" in gd.parts:
                continue
            for lineno, line in enumerate(gd.read_text(encoding="utf-8").splitlines(), 1):
                code = line.split("#", 1)[0]
                if "fallback_font" in code:
                    bad_fallback.append(f"{gd.relative_to(ROOT)}:{lineno}")
                if "SystemFont.new()" in code:
                    bad_sysfont.append(f"{gd.relative_to(ROOT)}:{lineno}")
        self.assertEqual(bad_fallback, [], f"Found fallback_font references: {bad_fallback}")
        self.assertEqual(bad_sysfont, [], f"Found raw SystemFont references: {bad_sysfont}")

    def test_ofl_fonts_svg_icons_and_palette_tokens(self) -> None:
        fonts_dir = COCKPIT / "assets" / "fonts"
        expected_fonts = [
            "Quicksand-Regular.ttf",
            "Quicksand-Medium.ttf",
            "Quicksand-Bold.ttf",
            "NotoSansMono-Regular.ttf",
            "NotoSansMono-Bold.ttf",
            "OFL-LICENSE.txt",
        ]
        for fname in expected_fonts:
            p = fonts_dir / fname
            self.assertTrue(p.exists() and p.stat().st_size > 100, f"Missing font/license: {p}")

        icons_dir = COCKPIT / "assets" / "icons"
        svgs = sorted(icons_dir.glob("*.svg"))
        self.assertGreaterEqual(len(svgs), 36, f"Expected >= 36 SVG icons, got {len(svgs)}")
        for svg in svgs:
            txt = svg.read_text(encoding="utf-8")
            self.assertIn("<svg", txt)
            self.assertIn("</svg>", txt)

        tokens_path = COCKPIT / "theme" / "tokens.json"
        self.assertTrue(tokens_path.exists())
        data = json.loads(tokens_path.read_text(encoding="utf-8"))
        palettes = data.get("palettes", {})
        self.assertEqual(set(palettes.keys()), {"DEFAULT", "HIGH_CONTRAST", "TRITANOPIA"})
        base_keys = set(palettes["DEFAULT"].keys())
        self.assertGreaterEqual(len(base_keys), 18)
        for mode, pal in palettes.items():
            self.assertEqual(set(pal.keys()), base_keys, f"Token key mismatch for {mode}")

        shader_path = COCKPIT / "shaders" / "ui_glass_panel.gdshader"
        self.assertTrue(shader_path.exists() and "hint_screen_texture" in shader_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
