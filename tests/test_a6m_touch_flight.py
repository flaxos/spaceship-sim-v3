"""Synthetic Godot touch events on the normal mobile Helm entry and a disposable PU."""

import asyncio
import os
import tempfile
import unittest
from pathlib import Path

from flight_lab.universe.ceres_world import create_ceres_universe
from tests.test_ceres_freight_midflight import GODOT, ROOT, serve


@unittest.skipUnless(GODOT, "Native Godot required")
class AndroidTouchFlightTests(unittest.IsolatedAsyncioTestCase):
    async def test_mobile_touch_navigation_and_flight(self) -> None:
        with tempfile.TemporaryDirectory(prefix="a6m_touch_") as tmp:
            folder = Path(tmp)
            db = folder / "universe.db"
            world, creds = create_ceres_universe(db, seed=6006, npc_count=0, starter_drive="epstein_torch")
            captain = creds["accounts"]["captain"]["token"]
            world.close(clean_shutdown=True)
            async with serve(db, rate=1) as (_, url, _):
                proc = await asyncio.create_subprocess_exec(
                    GODOT, "--headless", "--resolution", "844x390",
                    "--rendering-method", "gl_compatibility", "--path", str(ROOT / "cockpit"),
                    "--script", "res://tests/test_a6m_touch_flight.gd", "--", "--mobile-ui", "1",
                    env={
                        **os.environ,
                        "XDG_DATA_HOME": str(folder / "data"),
                        "XDG_CACHE_HOME": str(folder / "cache"),
                        "SSV3_TEST_PU_URL": url,
                        "SSV3_TEST_PU_TOKEN": captain,
                    },
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT,
                )
                try:
                    output, _ = await asyncio.wait_for(proc.communicate(), timeout=45)
                finally:
                    if proc.returncode is None:
                        proc.kill()
                        await proc.wait()
                log = output.decode(errors="replace")
                self.assertEqual(proc.returncode, 0, log)
                self.assertIn("A6M_TOUCH_NAV (844, 390)", log)
                self.assertIn("A6M_TOUCH_NAV (915, 412)", log)
                self.assertIn("A6M_TOUCH_ROUTE destination=ceres_high_depot", log)
                self.assertIn("A6M_TOUCH_FLIGHT failures=0", log)
                self.assertNotIn("SCRIPT ERROR", log)
