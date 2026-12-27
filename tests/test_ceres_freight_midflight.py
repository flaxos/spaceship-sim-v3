"""Ceres freight continuity through Chrome, the Godot mobile HUD and the PU CLI."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys
import tempfile
import unittest

from flight_lab.universe.ceres_world import create_ceres_universe, open_ceres_universe
from flight_lab.ws_client import http_json
from tools.tactical_browser_smoke import ROOT, chrome

SHIP = "hesper_01"
WATER = "ctr_ceres_water_01"
RETURN_LOAD = "ctr_ceres_rations_return_03"
HIGH = "ceres_high_depot"
GODOT = shutil.which("godot")
CHROME = shutil.which("google-chrome") or shutil.which("chromium")


@asynccontextmanager
async def serve(db, *, rate, extra=()):
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "flight_lab.universe_cli", "serve",
        "--db", str(db), "--port", "0", "--rate", str(rate), *extra,
        cwd=ROOT, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
    )
    try:
        line = await asyncio.wait_for(proc.stdout.readline(), 12)
        match = re.search(rb" on (http://127\.0\.0\.1:\d+) ", line)
        if not match:
            tail, _ = await asyncio.wait_for(proc.communicate(), 3)
            raise AssertionError(f"PU server did not start: {(line + tail).decode(errors='replace')}")
        yield proc, match[1].decode(), line.decode()
    finally:
        if proc.returncode is None:
            proc.terminate()
        try:
            await asyncio.wait_for(proc.communicate(), 8)
        except TimeoutError:
            proc.kill()
            await proc.wait()


@unittest.skipUnless(GODOT and CHROME, "Chrome/Chromium and Godot required")
class TestCeresFreightMidflight(unittest.IsolatedAsyncioTestCase):
    async def test_browser_to_mobile_and_crash_recovery(self):
        with tempfile.TemporaryDirectory(prefix="ceres_midflight_") as folder:
            await self._voyage(Path(folder))

    async def _voyage(self, folder):
        db = folder / "voyage.db"
        world, creds = create_ceres_universe(db, seed=2026, starter_drive="epstein_torch")
        world.close(clean_shutdown=True)
        captain = creds["accounts"]["captain"]["token"]
        admin = creds["accounts"]["admin"]["token"]

        async def request(path, *, token=captain, body=None):
            code, _, result = await asyncio.to_thread(
                http_json, f"{url}/api/v2/{path}", token=token, body=body,
                method="GET" if body is None else "POST",
            )
            self.assertEqual(code, 200, (path, result))
            return result

        async def state():
            return await request(f"ships/{SHIP}/state")

        async def sessions():
            metrics = await request("admin/metrics", token=admin)
            return metrics["sessions"]["ws_connected"]

        async def set_rate(rate):
            await request("admin/clock", token=admin, body={"action": "set_rate", "rate_num": rate})

        async def wait_for(read, matches, *, seconds=15):
            async with asyncio.timeout(seconds):
                while True:
                    value = await read()
                    if matches(value):
                        return value
                    await asyncio.sleep(0.15)

        def in_flight(snapshot):
            return (
                (snapshot.get("active_plan") or {}).get("status") == "EXECUTING"
                and not snapshot["orbital_state"]["docked_station_id"]
            )

        async def click(browser, selector):
            await browser.wait(f"Boolean(document.querySelector('{selector}:enabled'))", f"{selector} enabled")
            await browser.evaluate(f"document.querySelector('{selector}').click()")

        async def connect(browser):
            await browser.navigate(f"{url}/universe#token={captain}&ship={SHIP}")
            await browser.wait("document.querySelector('#puShipPill')?.textContent.includes('HESPER')",
                               "Hesper web cockpit")

        async def select_job(browser, contract):
            await browser.wait(f"Boolean(document.querySelector('#puContractSelect option[value={contract}]'))",
                               f"{contract} displayed")
            await browser.evaluate(f"document.querySelector('#puContractSelect').value = '{contract}';"
                                   "document.querySelector('#puContractSelect').dispatchEvent(new Event('change'))")

        async with serve(db, rate=16) as (server, url, _):
            async with chrome(CHROME, folder, "outbound") as browser:
                await connect(browser)
                await select_job(browser, WATER)
                await click(browser, "#puCtrAcceptBtn")
                await click(browser, "#puCtrLoadBtn")
                loaded = await wait_for(state, lambda s: s["cargo_summary"]["cargo_mass_kg"] == 450)
                start_balance = loaded["cargo_summary"]["wallet_balance_minor"]
                await click(browser, "#puCtrPlotRouteBtn")
                await click(browser, "#puPlanBtn")
                await click(browser, "#puApproveBtn")
                # Keep the outbound leg well clear of arrival while both clients turn over.
                await set_rate(8)
                departed = await wait_for(state, in_flight)
                await browser.text("#puMissionPrimaryBtn", "EN ROUTE TO DROPOFF")
                await wait_for(sessions, lambda count: count > 0)
                plan_id = departed["active_plan"]["plan_id"]

            await wait_for(sessions, lambda count: count == 0)
            offline = await state()
            self.assertTrue(in_flight(offline))
            before_ns = int(offline["clock"]["sim_time_ns"])
            advanced = await wait_for(state, lambda s: int(s["clock"]["sim_time_ns"]) > before_ns + 4_000_000_000)
            self.assertTrue(in_flight(advanced))
            self.assertNotEqual(advanced["orbital_state"]["position_m"], offline["orbital_state"]["position_m"])

            native = await asyncio.create_subprocess_exec(
                GODOT, "--headless", "--rendering-method", "gl_compatibility", "--path", str(ROOT / "cockpit"),
                "--script", "res://tests/test_mobile_freight_midflight.gd", "--", "--mobile-ui", "1",
                env={
                    **os.environ, "XDG_DATA_HOME": str(folder / "godot"), "SSV3_TEST_PU_URL": url,
                    "SSV3_TEST_PU_TOKEN": captain, "SSV3_TEST_PLAN": plan_id,
                    "SSV3_TEST_CLOCK_S": str(before_ns / 1e9),
                },
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            )
            try:
                output, _ = await asyncio.wait_for(native.communicate(), 20)
            finally:
                if native.returncode is None:
                    native.kill()
                    await native.wait()
            log = output.decode(errors="replace")
            self.assertEqual(native.returncode, 0, log)
            self.assertNotIn("SCRIPT ERROR", log)
            self.assertIn("MOBILE FREIGHT MIDFLIGHT", log)

            async def checkpoint_time():
                with sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True) as conn:
                    return conn.execute("SELECT max(sim_time_ns) FROM checkpoints").fetchone()[0]

            checkpoint_ns = await wait_for(checkpoint_time, lambda ns: ns >= before_ns, seconds=65)
            interrupted = await state()
            self.assertTrue(in_flight(interrupted))
            self.assertEqual(interrupted["active_plan"]["plan_id"], plan_id)
            self.assertFalse(interrupted["seat_owners"].get("helm"))
            server.kill()
            await server.wait()

        async with serve(db, rate=8, extra=("--auto-recover", "freeze")) as (_, url, startup):
            self.assertIn("lifecycle=RUNNING", startup)
            restored = await state()
            self.assertTrue(in_flight(restored), restored.get("active_plan"))
            self.assertEqual(restored["active_plan"]["plan_id"], plan_id)
            self.assertGreaterEqual(int(restored["clock"]["sim_time_ns"]), checkpoint_ns)
            self.assertEqual(restored["cargo_summary"]["cargo_mass_kg"], 450)
            self.assertEqual(restored["cargo_summary"]["wallet_balance_minor"], start_balance)
            self.assertIsNone((await request(f"ships/{SHIP}/atmosphere"))["latest_payoff"])
            print(f"Midflight disconnect T+{before_ns / 1e9:.1f}s, checkpoint T+{checkpoint_ns / 1e9:.1f}s", flush=True)
            print(log.split("MOBILE FREIGHT MIDFLIGHT", 1)[1].strip(), flush=True)

            async with chrome(CHROME, folder, "recovered") as browser:
                await connect(browser)
                await browser.text("#puMissionPrimaryBtn", "EN ROUTE TO DROPOFF")
                await set_rate(64)
                # The host automatically returns to 1× near the station.
                try:
                    arrived = await wait_for(
                        state, lambda s: s["orbital_state"]["docked_station_id"] == HIGH, seconds=240,
                    )
                except TimeoutError:
                    stalled = await state()
                    plan = stalled.get("active_plan") or {}
                    self.fail(f"Expected hard latch. Clock {stalled['clock']}; "
                              f"plan {plan.get('status')}: {plan.get('progress')}; "
                              f"absence {stalled.get('absence_summary')}")
                self.assertEqual(arrived["orbital_state"]["fidelity"], "DOCKED")
                self.assertEqual(arrived["cargo_summary"]["cargo_mass_kg"], 450)
                await browser.text("#puPayoffKind", "ARRIVAL")
                await browser.text("#puPayoffTitle", "Ceres High Depot")
                await browser.text("#puMissionPrimaryBtn", "DELIVER CARGO")
                await click(browser, "#puMissionPrimaryBtn")
                # Cargo transfer is physical and runs at the current shared rate.
                paid = await wait_for(
                    state, lambda s: s["cargo_summary"]["cargo_mass_kg"] == 0, seconds=35,
                )
                await browser.text("#puPayoffKind", "PAYDAY")
                await browser.text("#puPayoffMetrics", "2200.00 Cr")
                self.assertEqual(paid["cargo_summary"]["wallet_balance_minor"], start_balance + 220_000)

                await select_job(browser, RETURN_LOAD)
                await click(browser, "#puCtrAcceptBtn")
                await browser.text("#puMissionTitle", "250 kg")
                await browser.text("#puMissionPrimaryBtn", "LOAD 250 KG CARGO")
                print(f"Hard latch T+{int(arrived['clock']['sim_time_ns']) / 1e9:.1f}s; 2200 Cr; return load accepted")

        world = open_ceres_universe(db)
        try:
            payouts = [entry["amount_minor"] for entry in world.trade.money_ledger
                       if entry["reason"] == f"contract_payout:{WATER}"]
            self.assertEqual(payouts, [220_000])
            receipts = [receipt for receipt in world.trade.custody_receipts.values()
                        if receipt["contract_id"] == WATER]
            self.assertEqual(len(receipts), 1)
            self.assertEqual(world.trade.contracts[WATER].delivered_minor, 450_000)
            self.assertEqual(world.trade.contracts[RETURN_LOAD].assigned_ship_id, SHIP)
            self.assertTrue(world.trade.reconcile_ledger()["ok"])
        finally:
            world.store.close()
