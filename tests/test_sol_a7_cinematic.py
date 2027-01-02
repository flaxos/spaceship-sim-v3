"""Living Sol A7 Gameplay-Derived Cinematic Opening & Menu Lifecycle Verification."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
PROVENANCE_DIR = ROOT / "docs" / "persistent" / "a7_cinematic"
ASSET_DIR = ROOT / "cockpit" / "assets" / "cinematics"
OGV_PATH = ASSET_DIR / "a7_opening_sequence.ogv"
POSTER_PATH = ASSET_DIR / "a7_opening_poster.png"
SHOT_LIST_PATH = PROVENANCE_DIR / "shot_list.json"
PROVENANCE_PATH = PROVENANCE_DIR / "provenance.json"


class A7CinematicOpeningTests(unittest.TestCase):
    def test_01_reproducible_manifests_provenance_and_bounded_media_assets(self) -> None:
        self.assertTrue(SHOT_LIST_PATH.is_file(), SHOT_LIST_PATH)
        self.assertTrue(PROVENANCE_PATH.is_file(), PROVENANCE_PATH)
        self.assertTrue(OGV_PATH.is_file(), OGV_PATH)
        self.assertTrue(POSTER_PATH.is_file(), POSTER_PATH)

        spec = json.loads(SHOT_LIST_PATH.read_text(encoding="utf-8"))
        prov = json.loads(PROVENANCE_PATH.read_text(encoding="utf-8"))

        # Multi-manifest 12s 3-shot proof preserved exact replay state across two distinct camera manifests
        proof = prov["proof_12s_3shot"]
        self.assertTrue(proof["replay_unchanged"])
        self.assertEqual(len(proof["primary_manifest"]["shots"]), 3)
        self.assertEqual(len(proof["alternate_manifest"]["shots"]), 3)
        self.assertNotEqual(proof["frame0_primary_sha256"], proof["frame0_alternate_sha256"])
        self.assertGreaterEqual(float(proof["duration_s"]), 11.5)

        # 36s 6-shot gameplay-derived master asset checks
        master = prov["master_36s_6shot"]
        self.assertEqual(len(spec["full_6shot_manifest"]["shots"]), 6)
        self.assertGreaterEqual(float(master["duration_s"]), 30.0)
        self.assertLessEqual(float(master["duration_s"]), 45.0)
        self.assertLessEqual(OGV_PATH.stat().st_size, 15 * 1024 * 1024, "Keep shipped OGV bounded for Git")
        self.assertLessEqual(POSTER_PATH.stat().st_size, 512 * 1024, "Keep poster fallback lightweight")

        # Three provenance source screenshots checked in
        for still_name in ("shot_01_planet_limb.png", "shot_03_torpedo_volley.png", "shot_06_title_horizon.png"):
            sp = PROVENANCE_DIR / still_name
            self.assertTrue(sp.is_file(), sp)
            self.assertGreater(sp.stat().st_size, 8_000)

        # Validate Ogg Theora + Vorbis streams via ffprobe when installed
        ffprobe = shutil.which("ffprobe")
        if ffprobe:
            out = subprocess.check_output(
                [ffprobe, "-v", "error", "-show_format", "-show_streams", "-of", "json", str(OGV_PATH)],
                text=True,
            )
            info = json.loads(out)
            dur = float(info["format"]["duration"])
            self.assertGreaterEqual(dur, 30.0)
            self.assertLessEqual(dur, 45.0)
            codecs = {s["codec_type"]: s["codec_name"] for s in info.get("streams", [])}
            self.assertEqual(codecs.get("video"), "theora")
            self.assertEqual(codecs.get("audio"), "vorbis")

    def test_02_godot_main_menu_intro_controls_fallback_and_lifecycle(self) -> None:
        godot = shutil.which("godot") or shutil.which("godot4")
        if not godot:
            self.skipTest("Godot binary not available in PATH")
        with tempfile.TemporaryDirectory(prefix="a7-menu-test-") as td:
            env = {
                **os.environ,
                "XDG_DATA_HOME": str(Path(td) / "data"),
                "XDG_CONFIG_HOME": str(Path(td) / "config"),
            }
            proc = subprocess.run(
                [godot, "--headless", "--path", str(ROOT / "cockpit"), "--script", "res://tests/test_a7_cinematic_menu.gd"],
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                timeout=60,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout[-2500:])
            self.assertIn("FAILS=0", proc.stdout)


if __name__ == "__main__":
    unittest.main()
