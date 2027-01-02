"""A10.4 Verification: Shared ShipOS message registry hash parity, version continuity, and native Godot/Android HUD checks."""
from __future__ import annotations

import configparser
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
GODOT = shutil.which("godot")


class TestA10GodotAndroidParity(unittest.TestCase):
    def test_01_message_registry_hash_parity_and_schema(self) -> None:
        src = ROOT / "data" / "copy" / "shipos_messages_en.json"
        dst = ROOT / "cockpit" / "assets" / "copy" / "shipos_messages_en.json"
        self.assertTrue(src.exists(), "Canonical data/copy/shipos_messages_en.json missing")
        self.assertTrue(dst.exists(), "Synced cockpit/assets/copy/shipos_messages_en.json missing")

        src_bytes = src.read_bytes()
        dst_bytes = dst.read_bytes()
        self.assertEqual(
            hashlib.sha256(src_bytes).hexdigest(),
            hashlib.sha256(dst_bytes).hexdigest(),
            "Web/canonical and Godot/Android shipos_messages_en.json copies drifted!",
        )
        doc = json.loads(src_bytes.decode("utf-8"))
        msgs = doc.get("messages", {})
        self.assertGreaterEqual(len(msgs), 40)
        for key, entry in msgs.items():
            self.assertIn("text", entry, key)
            self.assertIn("placeholders", entry, key)
            for bad in ("Epstein", "Tycho", "MCRN", "UNN", "G-Juice", "Belter"):
                self.assertNotIn(bad, entry["text"], f"Franchise term {bad!r} in registry key {key}")

    def test_02_version_continuity_1_5_0_vc8(self) -> None:
        proj = (ROOT / "cockpit" / "project.godot").read_text(encoding="utf-8")
        self.assertIn('config/version="1.5.0"', proj)
        cfg = configparser.ConfigParser(interpolation=None)
        cfg.read(ROOT / "cockpit" / "export_presets.cfg", encoding="utf-8")
        opts = cfg["preset.0.options"]
        self.assertEqual(opts.getint("version/code"), 8)
        self.assertEqual(json.loads(opts["version/name"]), "1.5.0")
        self.assertEqual(json.loads(opts["package/unique_name"]), "com.flaxos.spaceshipsimv3")

    @unittest.skipUnless(GODOT, "Native Godot binary required")
    def test_03_headless_godot_and_android_parity_suite(self) -> None:
        res = subprocess.run(
            [
                GODOT, "--headless", "--rendering-method", "gl_compatibility",
                "--path", str(ROOT / "cockpit"),
                "--script", "res://tests/test_a10_godot_android_parity.gd",
            ],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("A10_GODOT_ANDROID_PARITY", res.stdout)
        self.assertIn("fails=0", res.stdout)


if __name__ == "__main__":
    unittest.main()
