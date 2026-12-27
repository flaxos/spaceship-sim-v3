"""Pilot a real Ceres round trip through Chrome and native Godot Trade and Service."""
import asyncio
import os
from pathlib import Path
import tempfile
import unittest

from flight_lab.universe import create_ceres_universe, open_ceres_universe
from flight_lab.ws_client import http_json
from tests.test_ceres_freight_midflight import CHROME, GODOT, RETURN_LOAD, ROOT, WATER, chrome, serve
from tests.test_station_development import CONTRACT, HIGH, LOW, SHIP


@unittest.skipUnless(CHROME and GODOT, "Chrome/Chromium and native Godot required")
class StationDevelopmentClients(unittest.IsolatedAsyncioTestCase):
    async def test_commission_and_return(self):
        with tempfile.TemporaryDirectory(prefix="ceres_gantry_") as tmp:
            await self.voyage(Path(tmp))

    async def voyage(self, folder):
        db = folder / "gantry.db"
        world, creds = create_ceres_universe(db, seed=2026, starter_drive="epstein_torch")
        observer = world.auth.create_account("acc_obs", "Station observer")["token"]
        world.auth.grant_ship_role("acc_captain", SHIP, "acc_obs", "OBSERVER")
        world.close(clean_shutdown=True)
        captain = creds["accounts"]["captain"]["token"]
        admin = creds["accounts"]["admin"]["token"]

        async def request(path, *, body=None, token=captain, status=200):
            code, _, data = await asyncio.to_thread(
                http_json, f"{url}/api/v2/{path}", token=token, body=body,
                method="GET" if body is None else "POST",
            )
            self.assertEqual(code, status, (path, data))
            return data

        async def wait_for_state(predicate, timeout=24):
            async with asyncio.timeout(timeout):
                while True:
                    state = await request(f"ships/{SHIP}/state")
                    if predicate(state):
                        return state
                    await asyncio.sleep(0.18)

        async def warp():
            await request("admin/clock", token=admin, body={"action": "set_rate", "rate_num": 64})

        async def native(action):
            proc = await asyncio.create_subprocess_exec(
                GODOT, "--headless", "--rendering-method", "gl_compatibility",
                "--path", str(ROOT / "cockpit"), "--script", "res://tests/test_station_development.gd",
                "--", "--mobile-ui", "1",
                env={**os.environ, "XDG_DATA_HOME": str(folder / "godot"), "SSV3_TEST_PU_URL": url,
                     "SSV3_TEST_PU_TOKEN": captain, "SSV3_TEST_PROJECT_ACTION": action},
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            )
            try:
                output, _ = await asyncio.wait_for(proc.communicate(), 28)
            finally:
                if proc.returncode is None:
                    proc.kill()
                    await proc.wait()
            log = output.decode(errors="replace")
            self.assertEqual(proc.returncode, 0, log)
            self.assertNotIn("SCRIPT ERROR", log)
            self.assertIn("50 kg/s (was 25 kg/s)", log)
            print(action, log.split("HIGH DEPOT SERVICE: ", 1)[1].splitlines()[0], flush=True)

        async def click(browser, selector):
            # Drive the production event handlers while the sticky cockpit panels reflow.
            await browser.wait(f"Boolean(document.querySelector('{selector}:enabled'))", f"{selector} enabled")
            await browser.evaluate(f"document.querySelector('{selector}').click()")

        async def load_and_fly(browser, contract, mass, destination):
            await browser.wait(f"Boolean(document.querySelector('#puContractSelect option[value={contract}]'))",
                               f"{contract} on freight board")
            await browser.evaluate(f"document.querySelector('#puContractSelect').value = '{contract}';"
                                   "document.querySelector('#puContractSelect').dispatchEvent(new Event('change'))")
            if contract == CONTRACT:
                await browser.text("#puStationProjects", "0 of 300 kg")
                await browser.text("#puContractCard", "second drive bank")
            await click(browser, "#puCtrAcceptBtn")
            await browser.text("#puMissionPrimaryBtn", "LOAD")
            await click(browser, "#puMissionPrimaryBtn")
            await wait_for_state(lambda s: s["cargo_summary"]["cargo_mass_kg"] == mass)
            await browser.text("#puMissionPrimaryBtn", "PLOT COURSE TO DROPOFF")
            await click(browser, "#puMissionPrimaryBtn")
            await click(browser, "#puPlanBtn")
            await browser.wait(
                "Array.from(document.querySelectorAll('#puCandList .pu-cand-card')).some(el => el.innerText.startsWith('FAST'))",
                "fast civilian transfer candidate",
            )
            await browser.evaluate("""
                Array.from(document.querySelectorAll('#puCandList .pu-cand-card'))
                    .find(el => el.innerText.startsWith('FAST')).querySelector('button').click()
            """)
            await browser.wait(
                "document.querySelector('#puCandList .pu-cand-card.selected')?.innerText.startsWith('FAST')",
                "fast transfer selected",
            )
            await click(browser, "#puApproveBtn")
            await warp()
            departed = await wait_for_state(lambda s: bool(s.get("active_plan")) and not s["orbital_state"]["docked_station_id"])
            print(f"Departed for {destination} at {departed['clock']['sim_time_ns']} ns with {mass} kg", flush=True)
            await click(browser, "#puSkipApproachBtn")
            await browser.wait(
                "document.querySelector('#puAdminMsg')?.textContent.startsWith('ADVANCED +')",
                "deterministic flight advanced to approach", timeout=22,
            )
            try:
                arrived = await wait_for_state(
                    lambda s: s["orbital_state"]["docked_station_id"] == destination, timeout=260,
                )
            except TimeoutError:
                state = await request(f"ships/{SHIP}/state")
                self.fail(f"Missing hard latch at {destination}; clock {state['clock']}; "
                          f"plan {(state.get('active_plan') or {}).get('progress')}")

            self.assertEqual(arrived["orbital_state"]["fidelity"], "DOCKED")
            self.assertEqual(arrived["cargo_summary"]["cargo_mass_kg"], mass)
            return arrived

        async def connect(browser):
            await browser.navigate(f"{url}/universe#token={captain}&ship={SHIP}")
            await browser.text("#puShipPill", "HESPER")

        async with serve(db, rate=16) as (_, url, _):
            await request(f"contracts/{CONTRACT}/accept", token=observer, body={"ship_id": SHIP}, status=403)
            async with chrome(CHROME, folder, "gantry") as browser:
                await connect(browser)
                await browser.text("#puStationProjects", "Ceres High Cargo Gantry")
                arrived = await load_and_fly(browser, CONTRACT, 300, HIGH)
                balance = arrived["cargo_summary"]["wallet_balance_minor"]
                await request("admin/clock", token=admin, body={"action": "set_rate", "rate_num": 8})
                await asyncio.gather(
                    native("deliver"),
                    browser.wait(
                        "document.querySelector('#puPayoffMetrics')?.textContent.includes('3100.00 Cr')",
                        "the 3,100 Cr payday during native unloading", timeout=25,
                    ),
                )
                await browser.text("#puStationProjects", "50 kg/s (was 25 kg/s)")
                paid = await wait_for_state(lambda s: s["cargo_summary"]["cargo_mass_kg"] == 0)
                self.assertEqual(paid["cargo_summary"]["wallet_balance_minor"], balance + 310_000)
                await load_and_fly(browser, RETURN_LOAD, 250, LOW)
                await click(browser, "#puCtrDeliverBtn")
                await wait_for_state(lambda s: s["cargo_summary"]["cargo_mass_kg"] == 0)
                await warp()
                await load_and_fly(browser, WATER, 450, HIGH)
                await browser.text("#puStationProjects", "50 kg/s (was 25 kg/s)")
                await native("revisit")
                await browser.text("#puMissionPrimaryBtn", "DELIVER CARGO")
                await click(browser, "#puMissionPrimaryBtn")
                await wait_for_state(lambda s: s["cargo_summary"]["cargo_mass_kg"] == 0)

        world = open_ceres_universe(db)
        try:
            self.assertEqual(world.trade.station_services(HIGH)["service_rates"]["cargo_kg_s"], 50)
            self.assertTrue(world.trade.reconcile_ledger()["ok"])
            payouts = [r for r in world.trade.custody_receipts.values() if r["contract_id"] == CONTRACT]
            self.assertEqual([r["payout_minor"] for r in payouts], [310_000])
            water_delivery, = [
                job for job in world.trade.transfer_jobs.values() if job.contract_id == WATER and job.direction == "UNLOAD"
            ]
            self.assertEqual(water_delivery.moved_minor, 450_000)
            self.assertEqual(water_delivery.rate_minor_s, 50_000)
        finally:
            world.close(clean_shutdown=True)
