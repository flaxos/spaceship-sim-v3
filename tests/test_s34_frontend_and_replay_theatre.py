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

    def test_main_menu_end_to_end_mission_launch_switch_and_restart(self) -> None:
        """Launch real missions from MainMenu -> embedded Python server -> solo multi-seat -> Return -> Switch -> Restart."""
        with tempfile.TemporaryDirectory() as tmp:
            ks_path = Path(tmp) / "menu_e2e.json"
            ks_path.write_text(json.dumps([
                {"after_ms": 150, "wait": {"menu_visible": True}, "menu_action": {"op": "select_scenario", "scenario": "campaign_m01"}},
                {"after_ms": 50, "menu_action": {"op": "launch"}},
                {"after_ms": 200, "timeout_ms": 12000, "wait": {"online": True, "menu_visible": False, "fixture": "campaign_m01"}, "seat": {"action": "claim", "seat": "helm"}},
                {"after_ms": 150, "timeout_ms": 5000, "wait": {"role": "pilot"}, "seat": {"action": "claim", "seat": "engineering"}},
                {"after_ms": 200, "timeout_ms": 5000, "wait": {"held_seats.0": "helm", "held_seats.1": "engineering"}, "key": "Escape", "down": True},
                {"after_ms": 100, "key": "Escape", "down": False},
                {"after_ms": 100, "timeout_ms": 5000, "wait": {"pause_visible": True}, "key": "Escape", "down": True},
                {"after_ms": 100, "key": "Escape", "down": False},
                {"after_ms": 100, "timeout_ms": 5000, "wait": {"pause_visible": False}, "menu_action": {"op": "return_to_menu"}},
                {"after_ms": 150, "timeout_ms": 5000, "wait": {"menu_visible": True}, "menu_action": {"op": "select_tab", "tab": "skirmish"}},
                {"after_ms": 50, "menu_action": {"op": "select_scenario", "scenario": "rescue_01"}},
                {"after_ms": 50, "menu_action": {"op": "launch"}},
                {"after_ms": 200, "timeout_ms": 12000, "wait": {"online": True, "menu_visible": False, "fixture": "rescue_01"}, "menu_action": {"op": "restart"}},
                {"after_ms": 250, "timeout_ms": 12000, "wait": {"online": True, "menu_visible": False, "fixture": "rescue_01"}, "wait_min": {"tick": 1}, "quit": True},
            ]), encoding="utf-8")

            env = dict(os.environ, XDG_DATA_HOME=str(Path(tmp) / "xdg"))
            proc = subprocess.run(
                ["godot", "--headless", "--path", str(ROOT / "cockpit"), "--", "--menu", "1", "--key-script", str(ks_path)],
                cwd=ROOT, env=env, capture_output=True, text=True, timeout=45,
            )
            self.assertEqual(proc.returncode, 0, msg=f"MainMenu E2E launch failed: {proc.stdout}\n{proc.stderr}")
            self.assertNotIn("SCRIPT ERROR", proc.stdout + proc.stderr)
            self.assertNotIn("SERVER ERROR", proc.stdout + proc.stderr)

    def test_all_main_menu_scenarios_boot_cleanly_in_solo_mode(self) -> None:
        from flight_lab.simulation import Simulation
        scenarios = (
            "campaign_m01", "campaign_m02", "campaign_m03", "campaign_m04", "campaign_m05",
            "campaign_m06", "campaign_m07", "campaign_m08", "campaign_m09", "campaign_m10",
            "campaign_m11", "campaign_m12", "campaign_m13", "campaign_m14",
            "sector_sandbox_v2",
            "tutorial_01", "flight_lab_02", "last_berth_01", "rescue_01", "encounter_01",
            "orbital_skirmish_01", "belt_theater_01", "fleet_coop_01", "skirmish_pvp_01", "squadron_2v2_01",
        )
        for sc in scenarios:
            sim = Simulation(scenario_id=sc, seed=330, solo_mode=True, difficulty="spacer")
            sim.step(())
            snap = sim.snapshot()
            self.assertEqual(snap["fixture"], sc)
