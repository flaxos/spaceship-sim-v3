"""Ceres freight continuity through Chrome, the Godot mobile HUD and the PU CLI."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import json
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
LOW = "ceres_low_depot"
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


async def tap_mission_button(browser, selector, label):
    # On a narrow reload, asynchronous mission sections can move the button.
    # Let Chrome paint the scroll and require its hit point to hold across frames.
    result = await browser.call("Runtime.evaluate", awaitPromise=True, returnByValue=True, expression=f"""
        (async () => {{
          const button = document.querySelector({json.dumps(selector)});
          const frame = () => new Promise(requestAnimationFrame);
          const hitPoint = () => {{
            if (!button?.matches(':enabled') || button.textContent.trim() !== {json.dumps(label)}) return null;
            const rect = button.getBoundingClientRect();
            const x = rect.left + rect.width / 2;
            const y = rect.top + rect.height / 2;
            return button.contains(document.elementFromPoint(x, y)) ? {{x, y}} : null;
          }};
          const deadline = performance.now() + 8000;
          while (performance.now() < deadline) {{
            button?.scrollIntoView({{block: 'center', behavior: 'instant'}});
            await frame();
            const before = hitPoint();
            await frame();
            const after = hitPoint();
            if (before && after && before.x === after.x && before.y === after.y) return after;
          }}
          return null;
        }})()
    """)
    point = result.get("result", {}).get("value")
    if point is None:
        raise AssertionError(f"Expected a stable touch target for {label!r} ({selector}). Browser result {result}")
    await browser.call("Input.dispatchTouchEvent", type="touchStart", touchPoints=[point])
    await browser.call("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])


@unittest.skipUnless(GODOT and CHROME, "Chrome/Chromium and Godot required")
class TestCeresFreightMidflight(unittest.IsolatedAsyncioTestCase):
    async def test_browser_to_mobile_and_crash_recovery(self):
        with tempfile.TemporaryDirectory(prefix="ceres_midflight_") as folder:
            await self._voyage(Path(folder))

    async def test_mobile_tabs_share_live_freight_with_chrome(self):
        with tempfile.TemporaryDirectory(prefix="ceres_mobile_tabs_") as tmp:
            folder = Path(tmp)
            db = folder / "tabs.db"
            world, creds = create_ceres_universe(db, seed=2026, starter_drive="epstein_torch")
            world.close(clean_shutdown=True)
            captain = creds["accounts"]["captain"]["token"]

            async with serve(db, rate=16) as (_, url, _):
                native = await asyncio.create_subprocess_exec(
                    GODOT, "--headless", "--rendering-method", "gl_compatibility",
                    "--path", str(ROOT / "cockpit"), "--script", "res://tests/test_mobile_freight_midflight.gd",
                    "--", "--mobile-ui", "1",
                    env={
                        **os.environ, "XDG_DATA_HOME": str(folder / "godot"), "SSV3_TEST_PU_URL": url,
                        "SSV3_TEST_PU_TOKEN": captain, "SSV3_TEST_MOBILE_ACTION": "load",
                    },
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                )
                try:
                    output, _ = await asyncio.wait_for(native.communicate(), 27)
                finally:
                    if native.returncode is None:
                        native.kill()
                        await native.wait()
                log = output.decode(errors="replace")
                self.assertEqual(native.returncode, 0, log)
                self.assertNotIn("SCRIPT ERROR", log)
                self.assertIn("450 kg loaded; transfer candidates shown for ceres_high_depot", log)

                async with chrome(CHROME, folder, "read_native_freight") as browser:
                    await browser.navigate(f"{url}/universe#token={captain}&ship={SHIP}")
                    await browser.text("#puShipPill", "HESPER")
                    await browser.text("#puMissionPrimaryBtn", "Plot route to dropoff")
                    await browser.evaluate("document.querySelector('#puMissionPrimaryBtn').click()")
                    await browser.wait(
                        "document.querySelector('#puDestSelect').value === 'ceres_high_depot' "
                        "&& document.querySelector('#puPlanBtn:enabled') !== null",
                        "same freight route can be planned",
                    )
                code, _, snapshot = await asyncio.to_thread(
                    http_json, f"{url}/api/v2/ships/{SHIP}/state", token=captain,
                )
                self.assertEqual(code, 200)
                self.assertEqual(snapshot["cargo_summary"]["cargo_mass_kg"], 450)
                self.assertEqual(snapshot["orbital_state"]["docked_station_id"], LOW)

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

        async def arrive_at(port, *, seconds=240):
            try:
                return await wait_for(
                    state, lambda s: s["orbital_state"]["docked_station_id"] == port, seconds=seconds,
                )
            except TimeoutError:
                stalled = await state()
                plan = stalled.get("active_plan") or {}
                self.fail(f"Expected hard latch at {port}. Clock {stalled['clock']}; "
                          f"plan {plan.get('status')}: {plan.get('progress')}; "
                          f"ETA {stalled.get('absence_summary', {}).get('eta_s')} s")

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
                await browser.text("#puMissionPrimaryBtn", "Underway to dropoff")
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
                await browser.text("#puMissionPrimaryBtn", "Underway to dropoff")
                await set_rate(64)
                # The host automatically returns to 1× near the station.
                arrived = await arrive_at(HIGH)
                self.assertEqual(arrived["orbital_state"]["fidelity"], "DOCKED")
                self.assertEqual(arrived["cargo_summary"]["cargo_mass_kg"], 450)
                await browser.text("#puPayoffKind", "ARRIVAL")
                await browser.text("#puPayoffTitle", "Ceres High Depot")
                await browser.text("#puMissionPrimaryBtn", "Deliver cargo")
                await click(browser, "#puMissionPrimaryBtn")
                # Cargo transfer is physical and runs at the current shared rate.
                paid = await wait_for(
                    state, lambda s: s["cargo_summary"]["cargo_mass_kg"] == 0, seconds=35,
                )
                await browser.text("#puPayoffKind", "PAYDAY")
                await browser.text("#puPayoffMetrics", "2200.00 Cr")
                self.assertEqual(paid["cargo_summary"]["wallet_balance_minor"], start_balance + 220_000)

                await browser.text("#puMissionReturnText", "Ceres Low Depot")
                await browser.text("#puMissionReturnText", "250 kg")
                await browser.text("#puMissionReturnText", "1,400 Cr gross")

                # Reopen the shipped page at a narrow touch viewport before taking the next job.
                await browser.call("Emulation.setDeviceMetricsOverride", width=390, height=844,
                                   deviceScaleFactor=2, mobile=True)
                await browser.call("Emulation.setTouchEmulationEnabled", enabled=True)
                await browser.call("Page.reload")
                await browser.wait(
                    """(() => {
                      const row = document.querySelector('#puMissionReturn');
                      const button = document.querySelector('#puMissionReturnBtn');
                      return row && !row.hidden && row.scrollWidth <= row.clientWidth + 1 &&
                        button.getBoundingClientRect().height >= 44;
                    })()""",
                    "return offer fits the mobile mission card with a 44 px touch target",
                )
                await tap_mission_button(browser, "#puMissionReturnBtn", "Accept return load")
                await browser.text("#puMissionTitle", "250 kg")
                await tap_mission_button(browser, "#puMissionPrimaryBtn", "Load cargo (250\u00a0kg)")
                await wait_for(state, lambda s: s["cargo_summary"]["cargo_mass_kg"] == 250, seconds=35)
                await tap_mission_button(browser, "#puMissionPrimaryBtn", "Plot route to dropoff")
                await click(browser, "#puPlanBtn")
                await click(browser, "#puApproveBtn")
                await set_rate(64)
                # The return profile can spend longer at the safety-limited 1× rate.
                returned = await arrive_at(LOW, seconds=330)
                self.assertEqual(returned["orbital_state"]["fidelity"], "DOCKED")
                self.assertEqual(returned["cargo_summary"]["cargo_mass_kg"], 250)
                await browser.text("#puPayoffTitle", "Ceres Low Depot")
                await tap_mission_button(browser, "#puMissionPrimaryBtn", "Deliver cargo (1,400\u00a0Cr)")
                settled = await wait_for(
                    state, lambda s: s["cargo_summary"]["cargo_mass_kg"] == 0, seconds=35,
                )
                self.assertEqual(settled["cargo_summary"]["wallet_balance_minor"], start_balance + 360_000)
                await browser.text("#puPayoffKind", "PAYDAY")
                await browser.text("#puPayoffMetrics", "1400.00 Cr")
                await browser.text("#puMissionBadge", "No active mission")
                await browser.wait(
                    f"document.querySelector('#puMissionReturnBtn').dataset.contractId !== '{RETURN_LOAD}'",
                    "the settled rations contract is no longer offered",
                )
                print(f"Ceres High latch T+{int(arrived['clock']['sim_time_ns']) / 1e9:.1f}s; 2200 Cr. "
                      f"Ceres Low latch T+{int(returned['clock']['sim_time_ns']) / 1e9:.1f}s; 1400 Cr.")

        world = open_ceres_universe(db)
        try:
            for cid, quantity, reward in [(WATER, 450_000, 220_000), (RETURN_LOAD, 250_000, 140_000)]:
                payouts = [entry["amount_minor"] for entry in world.trade.money_ledger
                           if entry["reason"] == f"contract_payout:{cid}"]
                self.assertEqual(payouts, [reward])
                receipts = [receipt for receipt in world.trade.custody_receipts.values()
                            if receipt["contract_id"] == cid]
                self.assertEqual(len(receipts), 1)
                contract = world.trade.contracts[cid]
                self.assertEqual((contract.status, contract.delivered_minor, contract.assigned_ship_id),
                                 ("COMPLETED", quantity, SHIP))
                self.assertEqual(world.trade.cargo_lots[contract.lot_id].quantity_minor, 0)
            self.assertTrue(world.trade.reconcile_ledger()["ok"])
        finally:
            world.store.close()
