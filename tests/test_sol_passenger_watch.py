"""Passenger voyage through the gateway, with a hard process restart and reference run."""
import asyncio
from contextlib import asynccontextmanager, suppress
import multiprocessing
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from flight_lab.universe import bread_and_water as bread, ceres_world
from flight_lab.universe.clock import NS_PER_SECOND
from tests.test_ls02_freight_economy_and_career_depth import _http_json, _make_gateway
from tests.test_sol_last_shift import SHIP, SHIP_PATH
from tools.tactical_browser_smoke import chrome

PAX = SHIP_PATH + "/passengers"


async def _host(pipe, db, recover):
    if recover:
        world = ceres_world.open_ceres_universe(db, require_recovery_if_unclean=True)
        assert world.runtime.lifecycle == "RECOVERY_REQUIRED"
        preview = world.recovery.preview(mode="FREEZE", admin_principal_id="acc_admin")
        result = world.recovery.commit(preview["preview_hash"], admin_principal_id="acc_admin")
        assert result["ok"], result
        world.rebind_runtime(result["runtime"])
        tokens = {}
    else:
        station = ceres_world._resolve_starter_station_and_berth
        with patch.object(ceres_world, "_resolve_starter_station_and_berth",
                          side_effect=lambda catalogue, **_: station(catalogue, preferred_station_id=bread.SOURCE)):
            world, credentials = ceres_world.create_sol_universe(db, seed=2026, starter_drive="epstein_torch",
                                                                npc_count=0)
        tokens = {name: credentials["accounts"][name]["token"] for name in ("captain", "crew")}

    world.runtime.start()
    world.ambient_events.enabled = False
    world.ambient_events.next_event_ns = 86400 * NS_PER_SECOND
    world.crises.enabled = False
    world.crises.next_crisis_ns = 86400 * NS_PER_SECOND
    gateway = _make_gateway(world)
    await gateway.start()
    pipe.send((f"http://127.0.0.1:{gateway.bound_port}", tokens))
    try:
        while True:
            operation, value = await asyncio.to_thread(pipe.recv)
            if operation == "stop":
                break
            if operation == "advance":
                world.advance_by_seconds(value)
            if operation == "checkpoint":
                world.persist(clean_shutdown=False, create_checkpoint=False)
            node = world.scheduler.nodes[SHIP]
            plan = world.autonomy.active_plan_for_ship(SHIP)
            pipe.send({
                "time": world.runtime.clock.sim_time_ns,
                "berth": node.docked_berth_id,
                "fuel": node.engineering.main_fuel_kg,
                "water": node.engineering.water_kg,
                "food": node.engineering.food_kg,
                "mass": node.engineering.passenger_mass_kg,
                "crew": [(m.name, m.status, m.fatigue, m.health) for m in world.crew_ops.rosters.get(SHIP, ())],
                "plan": plan.progress.phase if plan else None,
                "ledger_ok": world.trade.reconcile_ledger()["ok"],
                "payouts": [row["amount_minor"] for row in world.trade.money_ledger
                            if row["settlement_ref"].startswith("pax_payout:")],
            })
    finally:
        await gateway.close()
        world.close(clean_shutdown=True)


def _run_host(pipe, db, recover):
    asyncio.run(_host(pipe, db, recover))


@asynccontextmanager
async def _server(db, *, recover=False, kill=False):
    context = multiprocessing.get_context("spawn")
    here, there = context.Pipe()
    process = context.Process(target=_run_host, args=(there, db, recover))
    process.start()
    there.close()

    async def receive():
        if not await asyncio.to_thread(here.poll, 90):
            raise AssertionError("Disposable gateway host stopped responding")
        return here.recv()

    started = False
    try:
        base, tokens = await receive()
        started = True

        async def host(operation="facts", value=None):
            here.send((operation, value))
            return await receive()

        yield base, tokens, host
    finally:
        if process.is_alive():
            if kill:
                process.kill()
            else:
                with suppress(BrokenPipeError):
                    here.send(("stop", None))
            await asyncio.to_thread(process.join, 10)
        if process.is_alive():
            process.kill()
            await asyncio.to_thread(process.join)
        here.close()
        if kill and started:
            assert process.exitcode == -9, process.exitcode


class PassengerWatchTests(unittest.IsolatedAsyncioTestCase):
    async def check_voyage(self, db, *, restart=False, client_checks=False, decision="serve"):
        token = ""

        async def api(base, path, *, expect=200, use_token=None, **body):
            status, result = await asyncio.to_thread(
                _http_json, base, path, method="POST" if body else "GET", token=use_token or token, body=body or None,
            )
            self.assertEqual(status, expect, result)
            return result

        @asynccontextmanager
        async def boarding_host():
            async with _server(db, kill=restart) as (base, tokens, host):
                nonlocal token
                token = tokens["captain"]
                crew_token = tokens["crew"]
                px = await api(base, PAX)
                manifest, = (m for m in px["available_services"] if m["service_code"] == "SATURN-FILTER-CREW")
                mid = manifest["manifest_id"]
                for action in ("accept", "board"):
                    await api(base, PAX + "/action", action=action, manifest_id=mid)
                await api(base, SHIP_PATH + "/crew-ops")
                before = await host()
                self.assertEqual(before["mass"], 285)
                self.assertIsNone((await api(base, PAX))["watch_brief"])
                denied = await api(base, PAX + "/action", action="watch_open", manifest_id=mid,
                                   use_token=crew_token, expect=403)
                self.assertEqual(denied["reason"], "watch_requires_captain")
                if client_checks:
                    await self.native(base, token, db.parent, "watch_open", mid)
                else:
                    await api(base, PAX + "/action", action="watch_open", manifest_id=mid)
                self.assertEqual(await host(), before)
                proposal = await api(base, SHIP_PATH + "/plans", dest_station_id=bread.PORT)
                plan = next(p for p in proposal["candidates"] if p["profile_name"] == "BALANCED")
                await api(base, f"/api/v2/plans/{plan['plan_id']}/approve",
                          candidate_hash=plan["candidate_hash"], allow_offline_execution=True)
                # There are no requests from either client as the offline ship advances.
                for _ in range(9):
                    checkpoint = await host("advance", 3600)
                pending = (await api(base, PAX, use_token=crew_token))
                self.assertFalse(pending["can_manage_watch"])
                self.assertTrue(pending["watch_brief"]["meal_pending"])
                self.assertTrue(pending["watch_brief"]["can_serve_meal"])
                self.assertLess(checkpoint["water"], before["water"])
                self.assertLess(checkpoint["fuel"], before["fuel"])
                self.assertIsNotNone(checkpoint["plan"])
                self.assertIsNone(checkpoint["berth"])
                self.assertEqual(checkpoint["payouts"], [])
                crew_view = pending["watch_brief"]
                self.assertEqual(crew_view, (await api(base, PAX))["watch_brief"])
                if restart:
                    checkpoint = await host("checkpoint")
                yield base, host, mid, before, checkpoint, crew_view

        async def finish(base, host, mid, before, checkpoint, pending):
            current = await host()
            self.assertEqual(current, checkpoint)
            self.assertEqual((await api(base, PAX))["watch_brief"], pending)
            if decision == "serve":
                if client_checks:
                    await self.phone(base, token, db.parent)
                else:
                    await api(base, PAX + "/action", action="watch_serve_meal", manifest_id=mid,
                              command_id="serve-rotation")
                    replay = await api(base, PAX + "/action", action="watch_serve_meal", manifest_id=mid,
                                       command_id="serve-rotation")
                    self.assertTrue(replay["replayed"])
                served = await host()
                self.assertEqual(served["time"], checkpoint["time"])
                self.assertLess(served["water"], checkpoint["water"])
                self.assertLess(served["food"], checkpoint["food"])
                self.assertTrue(any(new[2] < old[2] for old, new in zip(checkpoint["crew"], served["crew"])))
                await api(base, PAX + "/action", action="watch_serve_meal", manifest_id=mid, expect=409)
                self.assertEqual(await host(), served)
            elif decision == "keep":
                await api(base, PAX + "/action", action="watch_keep_stores", manifest_id=mid)
                self.assertFalse((await api(base, PAX))["watch_brief"]["meal_pending"])
                served = await host()
                self.assertEqual(served, checkpoint)
            else:
                served = checkpoint

            for _ in range(16):
                docked = await host("advance", 3600)
                if docked["berth"]:
                    break
            self.assertEqual(docked["berth"], "plume_dock")
            self.assertGreater(before["fuel"] - docked["fuel"], 200)
            arrival = (await api(base, PAX))["watch_brief"]
            self.assertFalse(arrival["meal_pending"])
            self.assertIn("Disembark", arrival["next_step"])
            denied = await api(base, PAX + "/action", action="watch_serve_meal", manifest_id=mid, expect=409)
            self.assertEqual(denied["reason"], "meal_request_closed")
            paid = await api(base, PAX + "/action", action="disembark", manifest_id=mid)
            self.assertGreater(paid["settled_minor"], 0)
            await api(base, PAX + "/action", action="disembark", manifest_id=mid, expect=409)
            brief = (await api(base, PAX))["watch_brief"]
            self.assertEqual(brief["status"], "closed")
            self.assertEqual(brief["decision"], {"serve": "served", "keep": "kept_stores", "ignore": ""}[decision])
            self.assertEqual(len(brief["entries"]), 5 if decision == "ignore" else 6)
            epochs = [int(entry["epoch_ns"]) for entry in brief["entries"]]
            self.assertEqual(sorted(epochs), epochs)
            state = await host()
            self.assertEqual(state["mass"], 0)
            self.assertTrue(state["ledger_ok"])
            self.assertEqual(state["payouts"], [paid["settled_minor"]])
            await api(base, PAX + "/action", action="watch_dismiss", manifest_id=mid)
            self.assertIsNone((await api(base, PAX))["watch_brief"])
            if client_checks:
                print(f"Titan to Enceladus: {(docked['time'] - before['time']) // NS_PER_SECOND:,} sim s, "
                      f"{before['fuel'] - docked['fuel']:.2f} kg propellant, {docked['berth']}; "
                      f"{paid['settled_cr']:,.2f} Cr. "
                      f"Meal used {checkpoint['water'] - served['water']:.2f} kg water and "
                      f"{checkpoint['food'] - served['food']:.2f} kg rations.")
            return {"state": state, "brief": brief, "served": served}

        async with boarding_host() as args:
            if not restart:
                return await finish(*args)
            _, _, mid, before, checkpoint, pending = args
        async with _server(db, recover=True) as (base, _, host):
            return await finish(base, host, mid, before, checkpoint, pending)

    async def test_restart_and_handoff_match_continuous_voyage(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            client_checks = os.environ.get("SOL_A4_CLIENTS") == "1"
            uninterrupted = await self.check_voyage(folder / "control.sqlite")
            interrupted = await self.check_voyage(folder / "restart.sqlite", restart=True, client_checks=client_checks)
            self.assertEqual(uninterrupted, interrupted)

    async def test_keep_stores_or_leave_request_unanswered(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            kept = await self.check_voyage(folder / "keep.sqlite", decision="keep")
            ignored = await self.check_voyage(folder / "ignore.sqlite", decision="ignore")
            self.assertEqual(kept["state"], ignored["state"])
            self.assertIn("meal request is closed", ignored["brief"]["entries"][-2]["text"])

    async def native(self, base, token, folder, action, mid):
        executable = shutil.which("godot") or shutil.which("godot4")
        self.assertIsNotNone(executable)
        process = await asyncio.create_subprocess_exec(
            executable, "--headless", "--path", str(Path(__file__).resolve().parents[1] / "cockpit"),
            "--script", "res://tests/run_a2_rescue_yard.gd",
            env={**os.environ, "XDG_DATA_HOME": str(folder / "native-data"),
                 "XDG_CONFIG_HOME": str(folder / "native-config"), "PU_TEST_URL": base,
                 "PU_TEST_TOKEN": token, "PU_TEST_SHIP": SHIP, "PU_TEST_ACTION": action, "PU_TEST_TARGET": mid},
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        try:
            out, err = await asyncio.wait_for(process.communicate(), timeout=50)
            self.assertEqual(process.returncode, 0, (out.decode(), err.decode()))
            self.assertIn(b"PASS Main Menu join and native watch_open", out)
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()

    async def phone(self, base, token, folder):
        executable = shutil.which("google-chrome") or shutil.which("chromium")
        self.assertIsNotNone(executable)
        async with chrome(executable, folder, "passenger-watch-phone") as browser:
            await browser.call("Emulation.setDeviceMetricsOverride", width=1440, height=960,
                               deviceScaleFactor=1, mobile=False)
            await browser.navigate(f"{base}/universe#token={token}&ship={SHIP}")
            await browser.text("#puStreamPill", "WS v4 LIVE")
            title = "Watch officer brief · Enceladus Waterworks Crew Rotation"
            await browser.button(title, "#puPassengerWatchTitle")
            await browser.text("#puPassengerWatchReadout", "Peak crew fatigue")
            await browser.button(title, "#puPassengerWatchTitle")

            await browser.call("Emulation.setDeviceMetricsOverride", width=390, height=844,
                               deviceScaleFactor=1, mobile=True)
            await browser.call("Emulation.setTouchEmulationEnabled", enabled=True)
            browser.touch = True
            await browser.button(title, "#puPassengerWatchTitle")
            await browser.text("#puPassengerWatchLog", "asked to share a meal")
            self.assertTrue(await browser.evaluate("""(() => {
                const panel = document.querySelector('#puPassengerWatch');
                const button = document.querySelector('#puWatchServe');
                const r = panel.getBoundingClientRect();
                return r.left >= 0 && r.right <= innerWidth && button.offsetHeight >= 44;
            })()"""))
            await browser.button("Serve the meal", "#puWatchServe")
            await browser.text("#puPassengerWatchLog", "Served the rotation a meal")
            self.assertFalse(browser.errors, browser.errors)
