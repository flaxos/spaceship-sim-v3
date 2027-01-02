"""Living Sol A9 Godot Modernization guards: 3D physics pin, dual 4.4/4.8 Android SDK resolution & docs."""
from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import export_android_apk

ROOT = Path(__file__).resolve().parents[1]


class A9GodotModernizationTests(unittest.TestCase):
    def test_01_project_godot_pins_physics_and_preserves_renderers(self) -> None:
        txt = (ROOT / "cockpit" / "project.godot").read_text(encoding="utf-8")
        self.assertIn('[physics]', txt)
        self.assertIn('3d/physics_engine="GodotPhysics3D"', txt)
        self.assertIn('renderer/rendering_method="forward_plus"', txt)
        self.assertIn('renderer/rendering_method.mobile="gl_compatibility"', txt)
        self.assertIn('config/features=PackedStringArray("4.4", "Forward Plus")', txt)

    def test_02_android_exporter_resolves_highest_valid_build_tools_and_editor_settings(self) -> None:
        with tempfile.TemporaryDirectory(prefix="a9-sdk-test-") as td:
            root = Path(td)
            sdk = root / "sdk"
            for ver in ("34.0.0", "36.1.0"):
                bt = sdk / "build-tools" / ver
                bt.mkdir(parents=True)
                for tool in ("zipalign", "apksigner", "aapt2"):
                    (bt / tool).write_text("#!/bin/sh\n", encoding="utf-8")
            # Incomplete newer folder should be ignored cleanly
            (sdk / "build-tools" / "37.0.0-incomplete").mkdir(parents=True)

            resolved = export_android_apk._resolve_build_tools_dir(sdk)
            self.assertEqual(resolved.name, "36.1.0")

            # Verify matching editor_settings-4.8.tres is preferred over 4.4 when Godot 4.8 is active
            cfg_home = root / "xdg_cfg"
            gdir = cfg_home / "godot"
            gdir.mkdir(parents=True)
            (gdir / "editor_settings-4.4.tres").write_text(
                'export/android/android_sdk_path = "/old/sdk-44"\n', encoding="utf-8",
            )
            (gdir / "editor_settings-4.8.tres").write_text(
                f'export/android/android_sdk_path = "{sdk}"\n'
                'export/android/debug_keystore = "/custom/debug.keystore"\n',
                encoding="utf-8",
            )
            env = {k: v for k, v in os.environ.items() if k not in ("ANDROID_SDK_ROOT", "ANDROID_HOME", "ANDROID_KEYSTORE_PATH")}
            env["XDG_CONFIG_HOME"] = str(cfg_home)
            with patch.dict(os.environ, env, clear=True):
                with patch.object(export_android_apk, "_godot_major_minor", return_value="4.8"):
                    cfg = export_android_apk._read_godot_android_settings("/fake/godot48")
            self.assertEqual(cfg["sdk"], str(sdk))
            self.assertEqual(cfg["keystore"], "/custom/debug.keystore")

    def test_03_a9_modernization_and_gamedirector_report_present(self) -> None:
        doc = ROOT / "docs" / "persistent" / "LIVING_SOL_A9_GODOT_MODERNIZATION.md"
        self.assertTrue(doc.exists())
        txt = doc.read_text(encoding="utf-8")
        for needle in ("4.8.stable", "4.4.1", "GodotPhysics3D", "build-tools/36.1.0", "Instant Rollback", "GameDirector"):
            self.assertIn(needle, txt)


if __name__ == "__main__":
    unittest.main()
