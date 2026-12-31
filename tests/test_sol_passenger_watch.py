"""Passenger voyage through the gateway, with a hard process restart and reference run."""
import asyncio
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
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


@dataclass(frozen=True)
class Rotation:
    source: str
    destination: str
    service: str
    title: str
    berth: str
    latest_hour: int
    fare_minor: int


SATURN = Rotation(bread.SOURCE, bread.PORT, "SATURN-FILTER-CREW", "Enceladus Waterworks Crew Rotation",
                  "plume_dock", 25, 185_000)
BELT = Rotation("ceres_low_depot", "hygiea_shipyard", "CERES-HYGIEA-SHIFT", "Belt Foundry Technician Rotation",
                "slipway_alpha", 720, 204_000)


async def _host(pipe, db, recover, source):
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
                          side_effect=lambda catalogue, **_: station(catalogue, preferred_station_id=source)):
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
                "oxygen": node.engineering.o2_kg,
                "mass": node.engineering.passenger_mass_kg,
                "crew": [(m.name, m.status, m.fatigue, m.health) for m in world.crew_ops.rosters.get(SHIP, ())],
                "plan": plan.progress.phase if plan else None,
                "ledger_ok": world.trade.reconcile_ledger()["ok"],
                "freight_payouts": [row["amount_minor"] for row in world.trade.money_ledger
                                    if row["settlement_ref"].startswith("contract_payout:")],
                "payouts": [row["amount_minor"] for row in world.trade.money_ledger
                            if row["settlement_ref"].startswith("pax_payout:")],
            })
    finally:
        await gateway.close()
        world.close(clean_shutdown=True)


def _run_host(pipe, db, recover, source):
    asyncio.run(_host(pipe, db, recover, source))


@asynccontextmanager
async def _server(db, *, recover=False, kill=False, source=SATURN.source):
    context = multiprocessing.get_context("spawn")
    here, there = context.Pipe()
    process = context.Process(target=_run_host, args=(there, db, recover, source))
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
    async def check_voyage(self, db, *, restart=False, client_checks=False, decision="serve", route=SATURN):
        token = ""

        async def api(base, path, *, expect=200, use_token=None, **body):
            status, result = await asyncio.to_thread(
                _http_json, base, path, method="POST" if body else "GET", token=use_token or token, body=body or None,
            )
            self.assertEqual(status, expect, result)
            return result

        @asynccontextmanager
        async def boarding_host():
            async with _server(db, kill=restart, source=route.source) as (base, tokens, host):
                nonlocal token
                token = tokens["captain"]
                crew_token = tokens["crew"]
                px = await api(base, PAX)
                manifest, = (m for m in px["available_services"] if m["service_code"] == route.service)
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
                proposal = await api(base, SHIP_PATH + "/plans", dest_station_id=route.destination)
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
                denied = await api(base, PAX + "/action", action="watch_keep_stores", manifest_id=mid,
                                   use_token=crew_token, expect=403)
                self.assertEqual(denied["reason"], "watch_requires_captain")
                if restart:
                    checkpoint = await host("checkpoint")
                yield base, host, mid, before, checkpoint, crew_view

        async def finish(base, host, mid, before, checkpoint, pending):
            current = await host()
            self.assertEqual(current, checkpoint)
            self.assertEqual((await api(base, PAX))["watch_brief"], pending)
            if decision == "serve":
                if client_checks:
                    await self.phone(base, token, db.parent, route.title, decision)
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
                if client_checks:
                    await self.phone(base, token, db.parent, route.title, decision)
                else:
                    await api(base, PAX + "/action", action="watch_keep_stores", manifest_id=mid)
                self.assertFalse((await api(base, PAX))["watch_brief"]["meal_pending"])
                served = await host()
                self.assertEqual(served, checkpoint)
            else:
                served = checkpoint

            for _ in range(route.latest_hour - 9):
                docked = await host("advance", 3600)
                if docked["berth"]:
                    break
            self.assertEqual(docked["berth"], route.berth, docked)
            self.assertGreater(before["fuel"] - docked["fuel"], 200)
            arrival = (await api(base, PAX))["watch_brief"]
            self.assertFalse(arrival["meal_pending"])
            self.assertIn("Disembark", arrival["next_step"])
            denied = await api(base, PAX + "/action", action="watch_serve_meal", manifest_id=mid, expect=409)
            self.assertEqual(denied["reason"], "meal_request_closed")
            paid = await api(base, PAX + "/action", action="disembark", manifest_id=mid)
            self.assertEqual(paid["settled_minor"], route.fare_minor)
            await api(base, PAX + "/action", action="disembark", manifest_id=mid, expect=409)
            brief = (await api(base, PAX))["watch_brief"]
            self.assertEqual(brief["status"], "closed")
            self.assertEqual(brief["decision"], {"serve": "served", "keep": "kept_stores", "ignore": ""}[decision])
            entries = brief["entries"]
            expected_notes = ["Brief opened", "Cast off", "asked to share a meal"]
            if decision != "ignore":
                expected_notes.append("Served the rotation" if decision == "serve" else "Captain kept")
            expected_notes.extend(("Hard latch", "Settled"))
            self.assertEqual(len(entries), len(expected_notes))
            for note, entry in zip(expected_notes, entries):
                self.assertIn(note, entry["text"])
            self.assertEqual(docked["payouts"], [])
            epochs = [int(entry["epoch_ns"]) for entry in entries]
            self.assertEqual(sorted(epochs), epochs)
            state = await host()
            self.assertEqual(state["mass"], 0)
            self.assertTrue(state["ledger_ok"])
            self.assertEqual(state["payouts"], [paid["settled_minor"]])
            await api(base, PAX + "/action", action="watch_dismiss", manifest_id=mid)
            self.assertIsNone((await api(base, PAX))["watch_brief"])
            if client_checks or (route == BELT and restart):
                print(f"{route.title}: {(docked['time'] - before['time']) // NS_PER_SECOND:,} sim s, "
                      f"{before['fuel'] - docked['fuel']:.2f} kg propellant, {docked['berth']}; "
                      f"{paid['settled_cr']:,.2f} Cr ({decision}). "
                      f"Meal used {checkpoint['water'] - served['water']:.2f} kg water and "
                      f"{checkpoint['food'] - served['food']:.2f} kg rations.")
            return {"state": state, "brief": brief, "served": served, "pending": pending, "checkpoint": checkpoint}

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

    async def test_belt_rotation_restart_and_expiry_match_reference(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            client_checks = os.environ.get("SOL_A4_CLIENTS") == "1"
            kept_reference = await self.check_voyage(folder / "keep.sqlite", route=BELT, decision="keep")
            kept_restarted = await self.check_voyage(folder / "keep-restart.sqlite", route=BELT, decision="keep",
                                                   restart=True, client_checks=client_checks)
            self.assertEqual(kept_reference, kept_restarted)
            expired_reference = await self.check_voyage(folder / "expire.sqlite", route=BELT, decision="ignore")
            expired_restarted = await self.check_voyage(folder / "expire-restart.sqlite", route=BELT,
                                                      decision="ignore", restart=True)
            self.assertEqual(expired_reference, expired_restarted)
            self.assertEqual(kept_reference["state"], expired_reference["state"])
            self.assertIn("meal request is closed", expired_restarted["brief"]["entries"][-2]["text"])

    async def test_freight_watch_restart_and_unattended_arrival(self):
        contract_id = "ctr_saturn_enceladus_filters_return_02"
        watch_id = f"freight:{contract_id}"
        client_checks = os.environ.get("SOL_A4_CLIENTS") == "1"

        async def voyage(folder, *, serve):
            db = folder / ("freight-serve.sqlite" if serve else "freight-ignore.sqlite")
            token = ""

            async def api(base, path=PAX, *, expected=200, use_token=None, **body):
                status, result = await asyncio.to_thread(
                    _http_json, base, path, method="POST" if body else "GET",
                    token=use_token or token, body=body or None,
                )
                self.assertEqual(status, expected, result)
                return result

            @asynccontextmanager
            async def launch():
                async with _server(db, kill=serve) as (base, tokens, host):
                    nonlocal token
                    token = tokens["captain"]
                    action_path = PAX + "/action"
                    await api(base, f"/api/v2/contracts/{contract_id}/accept", ship_id=SHIP)
                    self.assertIsNone((await api(base))["watch_candidate"])
                    await api(base, action_path, action="watch_open", manifest_id=watch_id, expected=409)
                    await api(base, SHIP_PATH + "/trade", action="load_contract", contract_id=contract_id)
                    await host("advance", 60)
                    candidate = (await api(base))["watch_candidate"]
                    self.assertEqual(candidate["manifest_id"], watch_id)
                    if serve and client_checks:
                        await self.native(base, token, folder, "watch_open", watch_id)
                    else:
                        await api(base, action_path, action="watch_open", manifest_id=watch_id)
                    proposal = await api(base, SHIP_PATH + "/plans", dest_station_id=SATURN.destination)
                    plan = next(p for p in proposal["candidates"] if p["profile_name"] == "BALANCED")
                    await api(base, f"/api/v2/plans/{plan['plan_id']}/approve",
                              candidate_hash=plan["candidate_hash"], allow_offline_execution=True)
                    for _ in range(9):
                        pending_state = await host("advance", 3600)
                    crew_view = await api(base, use_token=tokens["crew"])
                    pending = crew_view["watch_brief"]
                    self.assertTrue(pending["meal_pending"])
                    self.assertTrue(pending["can_serve_meal"])
                    self.assertEqual(pending_state["freight_payouts"], [])
                    self.assertFalse(crew_view["can_manage_watch"])
                    await api(base, action_path, action="watch_serve_meal", manifest_id=watch_id,
                              use_token=tokens["crew"], expected=403)
                    if serve:
                        pending_state = await host("checkpoint")
                    yield base, host, pending, pending_state

            async def finish(base, host, pending, pending_state):
                self.assertEqual(await host(), pending_state)
                self.assertEqual((await api(base))["watch_brief"], pending)
                action_path = PAX + "/action"
                if serve:
                    if client_checks:
                        await self.phone(base, token, folder, pending["title"], "serve", freight=True)
                    else:
                        await api(base, action_path, action="watch_serve_meal", manifest_id=watch_id)
                    after = await host()
                    self.assertEqual(after["time"], pending_state["time"])
                    self.assertAlmostEqual(pending_state["water"] - after["water"], 0.75)
                    self.assertAlmostEqual(pending_state["food"] - after["food"], 0.35)
                    self.assertTrue(any(new[2] < old[2] for old, new in zip(pending_state["crew"], after["crew"])))
                    await api(base, action_path, action="watch_serve_meal", manifest_id=watch_id, expected=409)
                    self.assertEqual(await host(), after)
                for _ in range(SATURN.latest_hour - 9):
                    docked = await host("advance", 3600)
                    if docked["berth"]:
                        break
                self.assertEqual(docked["berth"], SATURN.berth, docked)
                self.assertEqual(docked["freight_payouts"], [])
                arrival = (await api(base))["watch_brief"]
                self.assertFalse(arrival["meal_pending"])
                self.assertIn("Deliver the contract cargo", arrival["next_step"])
                await api(base, action_path, action="watch_serve_meal", manifest_id=watch_id, expected=409)
                if not serve:
                    self.assertEqual(arrival["decision"], "")
                    self.assertIn("meal request is closed", arrival["entries"][-1]["text"])
                await api(base, SHIP_PATH + "/trade", action="deliver_contract", contract_id=contract_id)
                settled = await host("advance", 60)
                self.assertEqual(settled["freight_payouts"], [240_000])
                self.assertTrue(settled["ledger_ok"])
                brief = (await api(base))["watch_brief"]
                self.assertEqual(brief["status"], "closed")
                self.assertIn("Freight delivery settled 2,400.00 Cr", brief["entries"][-1]["text"])
                epochs = [int(entry["epoch_ns"]) for entry in brief["entries"]]
                self.assertEqual(epochs, sorted(epochs))
                rejected = await api(base, SHIP_PATH + "/trade", action="deliver_contract",
                                     contract_id=contract_id, expected=400)
                self.assertEqual(rejected["reason"], "contract_status_blocks_trade:COMPLETED")
                after_retry = await host("advance", 60)
                self.assertEqual(after_retry["freight_payouts"], [240_000])
                self.assertEqual((await api(base))["watch_brief"]["entries"], brief["entries"])
                return pending, pending_state

            async with launch() as args:
                if not serve:
                    return await finish(*args)
                _, _, pending, state = args
            async with _server(db, recover=True) as (base, _, host):
                return await finish(base, host, pending, state)

        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            ignored = await voyage(folder, serve=False)
            served = await voyage(folder, serve=True)
            self.assertEqual(ignored, served)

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

    async def phone(self, base, token, folder, voyage_title, decision, *, freight=False):
        executable = shutil.which("google-chrome") or shutil.which("chromium")
        self.assertIsNotNone(executable)
        async with chrome(executable, folder, "passenger-watch-phone") as browser:
            await browser.call("Emulation.setDeviceMetricsOverride", width=1440, height=960,
                               deviceScaleFactor=1, mobile=False)
            url = f"{base}/universe#token={token}&ship={SHIP}"
            await browser.navigate(url)
            await browser.text("#puStreamPill", "WS v4 LIVE")
            title = f"Watch officer brief · {voyage_title}"
            await browser.button(title, "#puPassengerWatchTitle")
            await browser.text("#puPassengerWatchReadout", "Peak crew fatigue")
            await browser.button(title, "#puPassengerWatchTitle")

            await browser.call("Emulation.setDeviceMetricsOverride", width=390, height=844,
                               deviceScaleFactor=1, mobile=True)
            await browser.call("Emulation.setTouchEmulationEnabled", enabled=True)
            browser.touch = True
            await browser.button(title, "#puPassengerWatchTitle")
            await browser.text("#puPassengerWatchLog", "proposed a meal break" if freight else "asked to share a meal")
            label, button_id, receipt = {
                "serve": ("Serve the meal", "puWatchServe",
                          "Served the off-watch crew a meal" if freight else "Served the rotation a meal"),
                "keep": ("Keep stores", "puWatchKeep", "Captain kept the water and rations in reserve"),
            }[decision]
            self.assertTrue(await browser.evaluate("""((buttonId) => {
                const panel = document.querySelector('#puPassengerWatch');
                const button = document.getElementById(buttonId);
                const r = panel.getBoundingClientRect();
                return r.left >= 0 && r.right <= innerWidth && button.offsetHeight >= 44;
            })(""" + repr(button_id) + ")"))
            await browser.button(label, "#" + button_id)
            await browser.text("#puPassengerWatchLog", receipt)
            if decision == "keep":
                await browser.navigate("about:blank")
                await browser.wait("location.href === 'about:blank'", "the previous cockpit to unload")
                await browser.navigate(url)
                await browser.text("#puStreamPill", "WS v4 LIVE")
                await browser.button(title, "#puPassengerWatchTitle")
                await browser.text("#puPassengerWatchLog", receipt)
                self.assertTrue(await browser.evaluate(
                    "document.getElementById('puWatchKeep').hidden && document.getElementById('puWatchServe').hidden"
                ))
            self.assertFalse(browser.errors, browser.errors)
