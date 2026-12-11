"""Sprint 34 tests: zero-CLI --ready-file handshake, MainMenu & 3D Replay Theatre headless launch."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Sprint34FrontendAndReplayTests(unittest.TestCase):
    def test_server_ready_file_atomic_write_and_clean_sigterm(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ready_file = Path(tmp) / "server_ready.json"
            proc = subprocess.Popen(
                [
                    sys.executable, "-m", "flight_lab.server",
                    "--port", "0", "--wire-v3", "--scenario", "campaign_m01",
                    "--ready-file", str(ready_file),
                ],
                cwd=ROOT,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                deadline = time.monotonic() + 8.0
                while not ready_file.exists() and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertTrue(ready_file.exists(), "server did not write --ready-file")
                data = json.loads(ready_file.read_text(encoding="utf-8"))
                self.assertGreater(int(data["port"]), 0)
                self.assertEqual(data["pid"], proc.pid)
                self.assertEqual(data["v"], 3)
                self.assertEqual(data["scenario"], "campaign_m01")
            finally:
                proc.terminate()
                rc = proc.wait(timeout=5.0)
                if proc.stdout:
                    proc.stdout.close()
                if proc.stderr:
                    proc.stderr.close()
                self.assertIn(rc, (0, -15))

    def test_headless_menu_and_replay_boot_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp) / "sample_replay.jsonl"
            tpath.write_text(json.dumps({
                "tick": 1,
                "snapshot": {
                    "v": 2, "epoch": "s34u", "session": "rep", "revision": 1,
                    "tick": 1, "ship_id": "rocinante", "hull_id": "corvette_escort",
                    "position_m": [0.0, 0.0, 0.0], "velocity_mps": [0.0, 0.0, 0.0],
                    "q": [1.0, 0.0, 0.0, 0.0], "beacon_position_m": [1000.0, 0.0, 0.0],
                    "relative_velocity_mps": [0.0, 0.0, 0.0], "tracks": {},
                },
            }) + "\n", encoding="utf-8")

            ks_menu = Path(tmp) / "menu_keys.json"
            ks_menu.write_text(json.dumps([
                {"after_ms": 200, "wait": {"menu_visible": True}, "quit": True},
            ]), encoding="utf-8")

            ks_replay = Path(tmp) / "replay_keys.json"
            ks_replay.write_text(json.dumps([
                {"after_ms": 200, "wait": {"replay_visible": True}, "quit": True},
            ]), encoding="utf-8")

            env = dict(os.environ, XDG_DATA_HOME=str(Path(tmp) / "xdg"))
            for extra_args in (
                ["--menu", "1", "--palette", "HIGH_CONTRAST", "--key-script", str(ks_menu)],
                ["--replay", str(tpath), "--key-script", str(ks_replay)],
            ):
                proc = subprocess.run(
                    ["godot", "--headless", "--path", str(ROOT / "cockpit"), "--", *extra_args],
                    cwd=ROOT, env=env, capture_output=True, text=True, timeout=25,
                )
                self.assertEqual(proc.returncode, 0, msg=f"{extra_args} failed: {proc.stdout}\n{proc.stderr}")
                self.assertNotIn("SCRIPT ERROR", proc.stdout + proc.stderr)
