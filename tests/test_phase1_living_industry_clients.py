"""Phase 1 Living Industry live Chrome + Native Godot client proof (ADR-163)."""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
import tempfile
import unittest

from flight_lab.universe import CATALOGUE_VERSION_SOL, NS_PER_SECOND, create_ceres_universe
from flight_lab.universe.trade import MINOR_PER_UNIT
from flight_lab.ws_client import http_json
from tests.test_ceres_freight_midflight import CHROME, GODOT, ROOT, chrome, serve


@unittest.skipUnless(CHROME and GODOT, "Chrome/Chromium and native Godot required")
class Phase1LivingIndustryClientsTests(unittest.IsolatedAsyncioTestCase):
    async def test_chrome_and_godot_living_industry_shortages_and_commissioning(self) -> None:
        with tempfile.TemporaryDirectory(prefix="p1_clients_") as tmp:
            folder = Path(tmp)
            db = folder / "phase1_clients.db"
            world, creds = create_ceres_universe(db, seed=2026, catalogue_version=CATALOGUE_VERSION_SOL, npc_count=0)
            world.runtime.start()
            world.logistics.enable_economy(True)

            # 1. Commission Ceres High Cargo Gantry -> unlocks Ceres Low Cryo-Pump Upgrade!
            world.trade.set_station_stock_minor("ceres_high_depot", "machine_parts_kg", 300 * MINOR_PER_UNIT)
            world.trade.advance_to(NS_PER_SECOND)
            # Supply Ceres Low Cryo-Pump Upgrade materials -> enters 6h COMMISSIONING!
            world.trade.set_station_stock_minor("ceres_low_depot", "volatiles_kg", 240 * MINOR_PER_UNIT)
            world.trade.set_station_stock_minor("ceres_low_depot", "filtration_spares_kg", 80 * MINOR_PER_UNIT)
            world.trade.advance_to(2 * NS_PER_SECOND)
            world.trade.advance_to(2 * NS_PER_SECOND + 3 * 3_600 * NS_PER_SECOND)
            # Also induce a real water_ice_kg shortage on ceres_low_depot so blocked industry renders live!
            world.trade.set_station_stock_minor("ceres_low_depot", "water_ice_kg", 0)
            world.advance_by_seconds(6 * 3_600.0)
            world.close(clean_shutdown=True)

            captain = creds["accounts"]["captain"]["token"]
            async with serve(db, rate=1) as (_, url, _):
                # Verify gateway capabilities advertise pu_living_industry
                code, _, info = await asyncio.to_thread(http_json, f"{url}/api/v2/hello", token=captain)
                self.assertEqual(code, 200, info)
                self.assertTrue(info.get("server_capabilities", {}).get("pu_living_industry"))

                # Verify live Chrome renders station role, halted industry warning, commissioning/commissioned project, and Advanced market drivers
                async with chrome(CHROME, folder, "phase1-web") as browser:
                    await browser.navigate(f"{url}/universe#token={captain}&ship=hesper_01")
                    await browser.text("#puShipPill", "HESPER")
                    await browser.text("#puStationStock", "Belt Ice-Electrolysis & Commercial Freight Hub")
                    await browser.text("#puStationStock", "Production waiting on:")
                    await browser.text("#puStationProjects", "Ceres Low Cryo-Pump Upgrade")
                    await browser.text("#puStationProjects", "Online. Propellant pumping doubled")
                    await browser.evaluate("document.querySelector('#puMarketDetails').open = true")
                    await browser.text("#puMarketDrivers", "Role: Belt Ice-Electrolysis & Commercial Freight Hub")
                    await browser.text("#puMarketDrivers", "Industry:")

                # Verify native Godot MobilePuHud/OrbitalTransferPanel renders identical live role, shortage, and commissioned project
                proc = await asyncio.create_subprocess_exec(
                    GODOT,
                    "--headless",
                    "--rendering-method",
                    "gl_compatibility",
                    "--path",
                    str(ROOT / "cockpit"),
                    "--script",
                    "res://tests/test_phase1_living_industry.gd",
                    "--",
                    "--mobile-ui",
                    "1",
                    env={
                        **os.environ,
                        "XDG_DATA_HOME": str(folder / "godot"),
                        "SSV3_TEST_PU_URL": url,
                        "SSV3_TEST_PU_TOKEN": captain,
                        "SSV3_TEST_EXPECT_DOCK": "Belt Ice-Electrolysis & Commercial Freight Hub",
                        "SSV3_TEST_EXPECT_PROJECT": "Ceres Low Cryo-Pump Upgrade",
                    },
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT,
                )
                try:
                    output, _ = await asyncio.wait_for(proc.communicate(), 30)
                finally:
                    if proc.returncode is None:
                        proc.kill()
                        await proc.wait()
                log = output.decode(errors="replace")
                self.assertEqual(proc.returncode, 0, log)
                self.assertNotIn("SCRIPT ERROR", log)
                self.assertIn("Waiting on:", log)
                self.assertIn("Online. Propellant pumping doubled", log)


if __name__ == "__main__":
    unittest.main()
