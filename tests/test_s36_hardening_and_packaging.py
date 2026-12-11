"""Sprint 36 tests: v1.0.0-rc1 dedicated server, soak determinism & clean-room release packaging."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

from flight_lab.shipos_cli import ShipOSClient
from flight_lab.wire import VERSION_V3
from tools.package_release import build_packages, verify_clean_room
from tools.soak_benchmark import run_soak

ROOT = Path(__file__).resolve().parents[1]


class Sprint36HardeningAndPackagingTests(unittest.TestCase):
    def test_version_file_and_short_soak_determinism(self) -> None:
        self.assertEqual((ROOT / "VERSION").read_text(encoding="utf-8").strip(), "1.0.0-rc1")
        res = run_soak(ticks=1200)
        self.assertEqual(res["ticks"], 1200)
        self.assertLessEqual(res["tick_p99_ms"], 8.0)
        self.assertLessEqual(res["mem_growth_mib"], 8.0)
        self.assertGreaterEqual(res["wire_v3_saved_pct"], 75.0)
        self.assertEqual(res["replay_verified_ticks"], 60)

    def test_dedicated_server_cli_boot_and_clean_room_package_verify(self) -> None:
        # 1. Direct flight_lab.dedicated Wire v=3 boot & ShipOS status
        with tempfile.TemporaryDirectory() as tmp:
            rf = Path(tmp) / "ded_ready.json"
            proc = subprocess.Popen(
                [
                    sys.executable, "-m", "flight_lab.dedicated",
                    "--port", "0", "--scenario", "squadron_2v2_01", "--crew",
                    "--difficulty", "spacer", "--ready-file", str(rf),
                ],
                cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            )
            try:
                deadline = time.monotonic() + 8.0
                while not rf.exists() and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertTrue(rf.exists())
                info = json.loads(rf.read_text(encoding="utf-8"))
                self.assertEqual(info["v"], VERSION_V3)
                cli = ShipOSClient("127.0.0.1", int(info["port"]))
                try:
                    self.assertEqual(cli.version, VERSION_V3)
                    ack, rep = cli.run_line("status")
                    self.assertEqual(ack["status"], "accepted")
                    self.assertIn("rocinante", rep["text"].lower())
                finally:
                    cli.close()
            finally:
                proc.terminate()
                rc = proc.wait(timeout=5.0)
                if proc.stdout:
                    proc.stdout.close()
                if proc.stderr:
                    proc.stderr.close()
                self.assertIn(rc, (0, -15))

        # 2. Release archives + SHA256SUMS + extracted clean-room Linux boot
        pkg = build_packages()
        self.assertTrue(Path(pkg["linux_tar"]).exists())
        self.assertTrue(Path(pkg["windows_zip"]).exists())
        self.assertTrue(Path(pkg["checksums"]).exists())
        cr = verify_clean_room(pkg["linux_tar"])
        self.assertTrue(cr["clean_room_verified"])
