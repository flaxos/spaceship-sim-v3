"""Living Sol A2 dispatch consequences through the authoritative jobs and SQLite."""
import asyncio
from contextlib import AsyncExitStack, asynccontextmanager
import json
import math
import os
import shutil
from pathlib import Path
import tempfile
from time import perf_counter, process_time
import unittest

from flight_lab.hulls.schema import hull_sensor_range_multiplier
from flight_lab.universe.ceres_world import create_ceres_universe, create_sol_universe, open_ceres_universe
from flight_lab.universe.clock import NS_PER_SECOND
from flight_lab.universe.crew_ops import _MAINT_SPEC
from tests.test_ls02_freight_economy_and_career_depth import _http_json, _make_gateway, _move_and_dock
from tests.test_pu31_interactive_comms_and_blackbox import _spawn_wreck_near

from tools.sol_first_hour_trace import answer_chrome, answer_native
from tools.tactical_browser_smoke import chrome

SHIP = "hesper_01"
CAPTAIN = "acc_captain"
LOW = "ceres_low_depot"
HIGH = "ceres_high_depot"


class CivilianConsequencesTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / "consequences.db"
        self.world, creds = create_ceres_universe(self.db, seed=2026, npc_count=0)
        self.token = creds["accounts"]["captain"]["token"]
        self.crew_token = creds["accounts"]["crew"]["token"]
        self.addCleanup(lambda: self.world.close(clean_shutdown=True))
        self.start()

    def start(self):
        self.world.runtime.start()
        for director, attr in ((self.world.ambient_events, "next_event_ns"), (self.world.crises, "next_crisis_ns")):
            setattr(director, attr, 86400 * NS_PER_SECOND)

    def reopen(self):
        self.world.store.close()
        self.world = open_ceres_universe(self.db, require_recovery_if_unclean=True)
        self.assertEqual(self.world.runtime.lifecycle, "RECOVERY_REQUIRED")
        preview = self.world.recovery.preview(mode="FREEZE", admin_principal_id="acc_admin")
        self.assertTrue(preview["ok"], preview)
        commit = self.world.recovery.commit(preview["preview_hash"], admin_principal_id="acc_admin")
        self.assertTrue(commit["ok"], commit)
        self.world.rebind_runtime(commit["runtime"])
        self.start()

    def advance(self, seconds):
        self.world.advance_by_seconds(seconds)

    def offer(self, kind):
        self.world.ambient_events.civilian_watch.note_presence(CAPTAIN, SHIP)
        self.advance(65)
        self.advance(2)
        hail = self.world.comms.active_hail_for_ship(SHIP, account_id=CAPTAIN)
        self.assertIsNotNone(hail)
        self.assertEqual(hail.encounter_kind, kind)
        return hail.hail_id

    def reply(self, hail_id, choice, **kwargs):
        return self.world.reply_ship_hail(SHIP, hail_id=hail_id, choice_id=choice, principal_id=CAPTAIN, **kwargs)

    def accept_and_reopen(self, hail_id, choice, expected, *, contact=True):
        self.reopen()
        client = os.environ.get("SOL_A2_CLIENT", "rest")
        if client != "rest":
            async def answer():
                gateway = _make_gateway(self.world)
                await gateway.start()
                try:
                    base = f"http://127.0.0.1:{gateway.bound_port}"
                    if client == "native":
                        await answer_native(base, self.token, SHIP, hail_id, choice, expected, self.db.parent)
                    else:
                        self.assertEqual(client, "chrome")
                        hail = self.world.comms.active_hail_for_ship(SHIP, account_id=CAPTAIN)
                        await answer_chrome(base, self.token, SHIP, hail.to_public_dict(
                            self.world.runtime.clock.sim_time_ns), choice, expected, self.db.parent)
                finally:
                    await gateway.close()
            asyncio.run(answer())
            self.reopen()
            self.assertEqual(self.reply(hail_id, choice)["reason"], "hail_not_active:resolved")
        else:
            command_id = f"civilian-dispatch-{hail_id}"
            receipt = self.reply(hail_id, choice, command_id=command_id)
            self.assertTrue(receipt["ok"], receipt)
            self.assertIn(expected, receipt["outcome_note"])
            self.reopen()
            self.assertEqual(self.reply(hail_id, choice, command_id=command_id), {**receipt, "replayed": True})
        if contact:
            self.assertIn(expected, self.world.get_story_arcs(SHIP, account_id=CAPTAIN)["civilian_contacts"][0])
        else:
            deck = self.world.comms.comms_deck_for_ship(
                SHIP, account_id=CAPTAIN, now_ns=self.world.runtime.clock.sim_time_ns)
            history = deck["comms_history"]
            outcome = next(row for row in history if row["id"] == hail_id)
            self.assertIn(expected, outcome["outcome_note"])

    @asynccontextmanager
    async def _journey(self, stage=None):
        client = os.environ.get("SOL_A2_CLIENT", "rest")
        self.assertIn(client, ("rest", "chrome", "native"))
        session = f"{CAPTAIN}:" + {"rest": "http", "chrome": "web", "native": "godot"}[client]
        path = f"/api/v2/ships/{SHIP}"
        gateway = _make_gateway(self.world)
        await gateway.start()
        async with AsyncExitStack() as stack:
            stack.push_async_callback(gateway.close)
            base = f"http://127.0.0.1:{gateway.bound_port}"

            async def api(route, *, expect=200, token=self.token, **body):
                status, data = await asyncio.to_thread(
                    _http_json, base, route, method="POST" if body else "GET", token=token, body=body or None,
                )
                self.assertEqual(status, expect, data)
                return data

            async def command(kind, *, expect=200, **fields):
                return await api(path + "/commands", expect=expect, session=session, command={"type": kind, **fields})

            async def native(action, target, *, choice=None, note=None):
                if action == "reply":
                    await answer_native(base, self.token, SHIP, target, choice, note, self.db.parent)
                    return
                godot = shutil.which("godot") or shutil.which("godot4")
                self.assertIsNotNone(godot)
                cockpit = Path(__file__).resolve().parents[1] / "cockpit"
                process = await asyncio.create_subprocess_exec(
                    godot, "--headless", "--path", str(cockpit), "--script", "res://tests/run_a2_rescue_yard.gd",
                    env={**os.environ, "XDG_DATA_HOME": str(self.db.parent / "native-data"),
                         "XDG_CONFIG_HOME": str(self.db.parent / "native-config"),
                         "PU_TEST_URL": base, "PU_TEST_TOKEN": self.token, "PU_TEST_SHIP": SHIP,
                         "PU_TEST_ACTION": action, "PU_TEST_TARGET": target},
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                )
                try:
                    out, err = await asyncio.wait_for(process.communicate(), timeout=150 if action == "tow" else 50)
                    self.assertEqual(process.returncode, 0, (out.decode(), err.decode()))
                    self.assertIn(f"PASS Main Menu join and native {action}: {target}".encode(), out)
                finally:
                    if process.returncode is None:
                        process.kill()
                        await process.wait()

            browser = None
            if client == "chrome" and stage is not None:
                executable = shutil.which("google-chrome") or shutil.which("chromium")
                self.assertIsNotNone(executable)
                browser = await stack.enter_async_context(chrome(executable, self.db.parent, stage))
                await browser.call("Emulation.setDeviceMetricsOverride", width=1440, height=960,
                                   deviceScaleFactor=1, mobile=False)
                await browser.navigate(f"{base}/universe#token={self.token}&ship={SHIP}")
                await browser.text("#puStreamPill", "WS v4 LIVE")
                await browser.evaluate("document.getElementById('puUiAdvancedBtn').click()")

            yield api, command, native if client == "native" else None, browser, session

    def bridge_offer(self, kind):
        async def offer():
            async with self._journey() as (api, _, _, _, _):
                path = f"/api/v2/ships/{SHIP}"
                await api(path + "/state")
                self.advance(65)
                self.advance(2)
                hail = (await api(path + "/comms"))["active_hail"]
                self.assertIsNotNone(hail)
                self.assertEqual(hail["encounter_kind"], kind)
                return hail["id"]

        return asyncio.run(offer())

    async def _fly_yard(self, destination, api, native, browser):
        path = f"/api/v2/ships/{SHIP}"
        node = self.world.scheduler.nodes[SHIP]
        if browser:
            await browser.wait(f"Array.from(document.getElementById('puDestSelect').options).some(o => o.value === {json.dumps(destination)})",
                               f"{destination} in the route planner")
            await browser.evaluate(f"""(() => {{
                const select = document.getElementById('puDestSelect');
                select.value = {json.dumps(destination)};
                select.dispatchEvent(new Event('change'));
            }})()""")
            await browser.button("COMPUTE TRANSFER PLANS", "#puPlanBtn")
            await browser.button("APPROVE AUTONOMOUS PLAN", "#puApproveBtn")
            await browser.text("#puAdminMsg", "APPROVED BALANCED")
        elif os.environ.get("SOL_A2_CLIENT") == "native":
            await native("transfer", destination)
        else:
            plans = await api(path + "/plans", dest_station_id=destination)
            plan = next(p for p in plans["candidates"] if p["profile_name"] == "BALANCED")
            await api(f"/api/v2/plans/{plan['plan_id']}/approve",
                      candidate_hash=plan["candidate_hash"], allow_offline_execution=True)
        plan = self.world.autonomy.active_plan_for_ship(SHIP)
        self.assertIsNotNone(plan)
        self.assertEqual(plan.candidate.dest_station_id, destination)
        departure_propellant = node.engineering.main_fuel_kg
        clock = self.world.runtime.clock
        started_ns = clock.sim_time_ns
        end_ns = int(plan.candidate.arrival_epoch_ns) + 180 * NS_PER_SECOND
        while clock.sim_time_ns < end_ns and node.docked_station_id != destination:
            self.advance(90)
        self.assertEqual(node.docked_station_id, destination, (plan.status, plan.to_dict()))
        self.assertEqual(node.docked_berth_id, plan.candidate.dest_berth_id)
        self.assertEqual(plan.status, "COMPLETED")
        self.assertLess(node.engineering.main_fuel_kg, departure_propellant)
        latch, = (event for event in self.world.autonomy.events
                  if event["kind"] == "plan_docked" and event["ship_id"] == SHIP
                  and event["epoch_ns"] > started_ns and event["payload"]["station_id"] == destination)
        metrics = latch["payload"]["pre_dock_metrics"]
        self.assertTrue(metrics["corridor_ok"], metrics)
        self.world.persist()
        if browser:
            await browser.text("#puDockPill", "DOCKED")
        if os.environ.get("SOL_A2_JOURNEY_EVIDENCE"):
            print(f"Real transfer to {destination}/{node.docked_berth_id}: "
                  f"{departure_propellant - node.engineering.main_fuel_kg:.2f} kg main propellant, "
                  f"latch at {metrics['range_m']:.2f} m and {metrics['rel_speed_mps']:.3f} m/s")

    def test_yard_prep_waits_for_return_and_is_used_once(self):
        path = f"/api/v2/ships/{SHIP}"
        node = self.world.scheduler.nodes[SHIP]
        # Set the starting wear on a disposable used ship. Flight and all later wear are simulated.
        for key in ("drive_wear", "reactor_wear", "rcs_wear", "life_support_wear"):
            setattr(node.engineering, key, 0.15)
        self.world.persist()

        async def overhaul(subsystem, *, prepared=False):
            node = self.world.scheduler.nodes[SHIP]
            spec = _MAINT_SPEC[subsystem]
            severity = getattr(node.engineering, spec["wear_field"])
            scale = max(0.2, severity)
            stock_time = max(spec["min_work_s"], round(spec["base_work_s"] * scale, 1))
            stock_parts = {cid: round(max(0.5 if cid == "repair_units" else 2.0, round(amount * scale, 1)) * 1000)
                           for cid, amount in spec["parts_kg"].items()}
            stock_labor = max(2000, round(spec["labor_minor_per_full"] * scale))
            seen = set(self.world.crew_ops.work_orders)
            async with self._journey(f"overhaul-{subsystem}") as (api, _, native, browser, _):
                if browser:
                    await browser.evaluate("document.getElementById('puModeMarketBtn').click()")
                    await browser.text("#puCrewMaintSummary", "WEAR:")
                    await browser.evaluate(f"""(() => {{
                        document.getElementById('puCrewMaintDetails').open = true;
                        document.getElementById('puOverhaulSubSelect').value = {json.dumps(subsystem)};
                    }})()""")
                    try:
                        await browser.button("START OVERHAUL", "#puStartOverhaulBtn")
                    except AssertionError as error:
                        state = await browser.evaluate("""(() => {
                            const button = document.getElementById('puStartOverhaulBtn');
                            const {x, y, width, height} = button.getBoundingClientRect();
                            return {disabled: button.disabled, x, y, width, height,
                                    covering: document.elementFromPoint(x + width/2, y + height/2)?.outerHTML.slice(0, 300),
                                    dialog: document.querySelector('dialog[open]')?.id};
                        })()""")
                        self.fail(f"{error}\nOverhaul control: {state}")
                    await browser.text("#puCrewMaintOrders", "[IN_PROGRESS]")
                elif os.environ.get("SOL_A2_CLIENT") == "native":
                    await native("overhaul", subsystem)
                else:
                    await api(path + "/crew-ops/action", action="start_maintenance", subsystem=subsystem,
                              command_id=f"journey-overhaul-{subsystem}")
                order_id, = set(self.world.crew_ops.work_orders) - seen
                order = self.world.crew_ops.work_orders[order_id]
                self.assertEqual(order.station_id, node.docked_station_id)
                self.assertEqual(order.required_work_s, round(stock_time * 0.8, 1) if prepared else stock_time)
                self.assertEqual(order.reserved_parts_minor, stock_parts)
                self.assertEqual(order.labor_fee_minor, stock_labor)
                if os.environ.get("SOL_A2_JOURNEY_EVIDENCE"):
                    print(f"{subsystem} at {order.station_id}: {order.required_work_s:.0f}/{stock_time:.0f} s, "
                          f"{stock_labor / 100:.2f} Cr labor, {stock_parts} spares")
                self.advance(6000)
                self.assertEqual(order.status, "COMPLETED")
                payment, = (row for row in self.world.trade.money_ledger if order_id in row["settlement_ref"])
                self.assertEqual(payment["amount_minor"], stock_labor)
                self.assertFalse(any(key[0] == order_id for key in self.world.trade.maintenance_reserved_minor))
                return order_id

        asyncio.run(overhaul("drive"))
        hail = self.bridge_offer("YARD_RELEASE_NOTE")
        self.accept_and_reopen(hail, "readback", "20% less workshop time")

        async def fly(station):
            async with self._journey(station) as (api, _, native, browser, _):
                await self._fly_yard(station, api, native, browser)

        asyncio.run(fly(HIGH))
        other = asyncio.run(overhaul("life_support"))
        contact = self.world.story_arcs.civilian_contact(CAPTAIN, "yard", SHIP, LOW, self.world.runtime.clock.sim_time_ns)
        self.assertIsNotNone(contact)
        self.assertNotEqual(contact.get("used_id"), other)
        self.reopen()
        asyncio.run(fly(LOW))
        discounted = asyncio.run(overhaul("rcs", prepared=True))
        self.reopen()
        contact = self.world.story_arcs.civilian_contact(
            CAPTAIN, "yard", SHIP, LOW, self.world.runtime.clock.sim_time_ns, include_used=True)
        self.assertEqual(contact["used_id"], discounted)
        self.assertEqual(self.world.crew_ops.work_orders[discounted].status, "COMPLETED")
        self.assertEqual(sum(discounted in row["settlement_ref"] for row in self.world.trade.money_ledger), 1)
        self.assertEqual(sum(discounted in row["receipt_id"] for row in self.world.trade.custody_receipts.values()), 1)
        if os.environ.get("SOL_A2_CLIENT", "rest") == "rest":
            retry = self.world.ship_crew_ops_action(
                SHIP, principal_id=CAPTAIN, payload={"action": "start_maintenance", "subsystem": "rcs",
                                                    "command_id": "journey-overhaul-rcs"})
            self.assertTrue(retry["ok"], retry)
            self.assertEqual(retry["work_order"]["order_id"], discounted)
            self.assertEqual(len(self.world.crew_ops.work_orders), 3)
        asyncio.run(overhaul("reactor"))
        self.assertTrue(self.world.trade.reconcile_ledger()["ok"])

    def test_yard_release_decline_preserves_ordinary_service(self):
        eng = self.world.scheduler.nodes[SHIP].engineering
        eng.drive_wear = eng.reactor_wear = 0.15

        def overhaul(subsystem):
            result = self.world.ship_crew_ops_action(
                SHIP, principal_id=CAPTAIN, payload={"action": "start_maintenance", "subsystem": subsystem})
            self.assertTrue(result["ok"], result)
            order = result["work_order"]
            self.advance(6000)
            self.assertEqual(self.world.crew_ops.work_orders[order["order_id"]].status, "COMPLETED")
            return order

        first = overhaul("drive")
        hail = self.bridge_offer("YARD_RELEASE_NOTE")
        self.assertTrue(self.reply(hail, "decline")["ok"])
        self.reopen()
        self.assertFalse(self.world.get_story_arcs(SHIP, account_id=CAPTAIN)["civilian_contacts"])
        self.assertEqual(self.world.crew_ops.work_orders[first["order_id"]].status, "COMPLETED")
        self.assertEqual(overhaul("reactor")["required_work_s"], 1440)
        self.assertTrue(self.world.trade.reconcile_ledger()["ok"])

    def test_real_sample_settlement_calibrates_the_next_survey(self):
        client = os.environ.get("SOL_A2_CLIENT", "rest")
        self.assertIn(client, ("rest", "chrome", "native"))
        path = f"/api/v2/ships/{SHIP}"
        session = f"{CAPTAIN}:" + {"rest": "http", "chrome": "web", "native": "godot"}[client]

        async def play_survey(*, deliver, public_crisis=None):
            gateway = _make_gateway(self.world)
            await gateway.start()
            async with AsyncExitStack() as stack:
                stack.push_async_callback(gateway.close)
                base = f"http://127.0.0.1:{gateway.bound_port}"
                node = self.world.scheduler.nodes[SHIP]
                actor = self.world.runtime.registry.get(SHIP).actor
                original = next(s for s in self.world.get_ship_fleet_ops(SHIP)["surveys"]
                                if s["code"] == "SCI-CERES-PLUME" and s["status"] == "OFFERED")
                survey_id = original["survey_id"]
                target = original["rendezvous_target_id"]
                survey = self.world.phase_b.surveys[survey_id]

                async def api(route, *, expect=200, **body):
                    status, data = await asyncio.to_thread(
                        _http_json, base, route, method="POST" if body else "GET",
                        token=self.token, body=body or None,
                    )
                    self.assertEqual(status, expect, data)
                    return data

                async def job(action):
                    return await api(path + "/fleet-ops/action", action=action, survey_id=survey_id)

                async def command(kind, *, expect=200, **fields):
                    return await api(path + "/commands", expect=expect, session=session,
                                     command={"type": kind, **fields})

                async def visit(destination, *, advance=True):
                    result = await api(path + "/rendezvous", target_id=destination, advance=advance, session=session)
                    if advance:
                        self.assertTrue(result["reached"], result)
                    return result

                async def native(stage):
                    godot = shutil.which("godot") or shutil.which("godot4")
                    self.assertIsNotNone(godot)
                    cockpit = Path(__file__).resolve().parents[1] / "cockpit"
                    process = await asyncio.create_subprocess_exec(
                        godot, "--headless", "--path", str(cockpit),
                        "--script", "res://tests/run_a2_survey.gd",
                        env={**os.environ, "XDG_DATA_HOME": str(self.db.parent / "native-data"),
                             "XDG_CONFIG_HOME": str(self.db.parent / "native-config"),
                             "PU_TEST_URL": base, "PU_TEST_TOKEN": self.token, "PU_TEST_SHIP": SHIP,
                             "PU_TEST_SURVEY_STAGE": stage,
                             "PU_TEST_RUSH_TITLE": public_crisis["title"] if public_crisis else ""},
                        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                    )
                    try:
                        out, err = await asyncio.wait_for(process.communicate(), timeout=45)
                        self.assertEqual(process.returncode, 0, (out.decode(), err.decode()))
                        self.assertIn(f"PASS Main Menu join and native survey stage: {stage}".encode(), out)
                    finally:
                        if process.returncode is None:
                            process.kill()
                            await process.wait()

                def start_approach():
                    self.assertIsNone(node.docked_station_id)
                    self.assertEqual(actor.pilot.owner, session)
                    self.assertEqual(actor.assist.target_id, LOW)
                    self.world.advance_by_seconds(8)

                def finish_approach():
                    for _ in range(160):
                        self.world.advance_by_seconds(0.5)
                        if actor.assist.phase == "READY_TO_LATCH":
                            break
                    self.assertEqual(actor.assist.phase, "READY_TO_LATCH")

                if client == "chrome":
                    executable = shutil.which("google-chrome") or shutil.which("chromium")
                    self.assertIsNotNone(executable)
                    browser = await stack.enter_async_context(chrome(executable, self.db.parent, survey_id))
                    await browser.navigate(f"{base}/universe#token={self.token}&ship={SHIP}")
                    await browser.text("#puScienceList", original["title"])
                    await browser.evaluate("""(() => {
                        document.getElementById('puUiAdvancedBtn').click();
                        document.getElementById('puFleetOpsDetails').open = true;
                    })()""")
                    await browser.button("ACCEPT SURVEY", "#puScienceList button")
                    await browser.text("#puScienceList", "[SCIENCE · ACTIVE")
                elif client == "rest":
                    await job("accept_survey")
                elif not deliver:
                    await native("accept")

                if deliver:
                    if client == "native":
                        run = asyncio.create_task(native("first"))
                        try:
                            async with asyncio.timeout(30):
                                while actor.assist.mode != "DOCK_ALIGN" and not run.done():
                                    await asyncio.sleep(0.05)
                            if run.done():
                                await run
                            start_approach()
                            async with asyncio.timeout(15):
                                while not any(e["kind"] == "assist_aborted" and e["payload"].get("from_mode") == "DOCK_ALIGN"
                                              for e in self.world.runtime.events_log) and not run.done():
                                    await asyncio.sleep(0.05)
                                while actor.assist.mode != "DOCK_ALIGN" and not run.done():
                                    await asyncio.sleep(0.05)
                            if run.done():
                                await run
                            finish_approach()
                            await run
                        finally:
                            if not run.done():
                                run.cancel()
                                await asyncio.gather(run, return_exceptions=True)
                    else:
                        if client == "chrome":
                            await browser.button("FLY TO SITE", "#puScienceList button")
                            await browser.text("#puAdminMsg", f"RENDEZVOUS ON_STATION -> {target}")
                            self.assertEqual(actor.pilot.owner, session)
                            await browser.button("COLLECT SAMPLE", "#puScienceList button")
                            await browser.text("#puScienceList", "[SCIENCE · SAMPLED")
                        else:
                            await visit(target)
                            await job("collect_sample")
                        await visit(LOW)
                        self.assertIsNone(node.docked_station_id)
                        if client == "chrome":
                            await browser.text("#puStreamPill", "WS v4 LIVE")
                            await browser.button("DOCK LATCH [L]", "#puDockLatchBtn")
                            await browser.text("#puAdminMsg", "outside_capture_radius")
                            await browser.button("DOCK ALIGN [I]", "#puAssistDockBtn")
                            await browser.text("#puAssistPill", "DOCK_ALIGN")
                            start_approach()
                            await browser.button("ABORT ASSIST", "#puAssistAbortBtn")
                            await browser.text("#puAssistPill", "MANUAL")
                            await browser.button("DOCK ALIGN [I]", "#puAssistDockBtn")
                            await browser.text("#puAssistPill", "DOCK_ALIGN")
                            finish_approach()
                            await browser.text("#puBridgeReadout", "READY [L]")
                            await browser.button("DOCK LATCH [L]", "#puDockLatchBtn")
                            await browser.text("#puBridgeReadout", "HARD_LATCH")
                            await browser.button("DELIVER (1200 Cr)", "#puScienceList button")
                            await browser.text("#puAdminMsg", "SAMPLE DELIVERED")
                        else:
                            early = await command("dock", expect=400)
                            self.assertEqual(early["reason"], "outside_capture_radius", early)
                            await command("assist", mode="DOCK_ALIGN")
                            start_approach()
                            await command("abort_assist")
                            await command("assist", mode="DOCK_ALIGN")
                            finish_approach()
                            await command("dock")
                            await job("deliver_sample")
                    events = (await api(path + "/events"))["events"]
                    latch, = (e for e in events if e["kind"] == "ship_docked")
                    self.assertEqual((node.docked_station_id, node.docked_berth_id), (LOW, "berth_alpha"))
                    metrics = latch["payload"]["pre_dock_metrics"]
                    self.assertTrue(metrics["corridor_ok"], metrics)
                    interruption, = (e for e in events if e["kind"] == "assist_aborted"
                                     and e["payload"].get("from_mode") == "DOCK_ALIGN")
                    self.assertGreater(int(latch["effective_ns"]), int(interruption["effective_ns"]))
                    self.assertEqual(survey.status, "COMPLETED")
                    self.assertEqual(survey.settled_minor, original["bounty_minor"])
                    if os.environ.get("SOL_A2_SURVEY_EVIDENCE"):
                        print(f"{client}: real Low Depot berth_alpha latch at {metrics['range_m']} m, "
                              f"{metrics['rel_speed_mps']} m/s after Dock Align interruption")
                    return survey.to_dict()

                board = await api("/api/v2/crises")
                rush = next(c for c in board["active_crises"] if c["crisis_id"] == public_crisis["crisis_id"])
                deposit = rush["target_entity_id"]
                self.assertEqual(deposit, public_crisis["target_entity_id"])
                if client == "chrome":
                    await browser.evaluate("document.getElementById('puCrisesDetails').open = true")
                    await browser.text("#puCrisesActiveList", deposit)
                    await browser.button("FLY TO SITE", "#puCrisesActiveList button")
                    await browser.text("#puAdminMsg", f"RENDEZVOUS ON_STATION -> {deposit}")
                else:
                    await visit(deposit)
                self.assertEqual(actor.assist.target_id, deposit)
                prospect = await command("prospect_deposit", deposit_id=deposit)
                self.assertEqual((prospect["reason"], prospect["deposit_id"]), ("deposit_prospected", deposit))

                # Fly out on an ordinary rendezvous across Ceres orbit.
                # Pause logical advancement inside the added sampling band for the player's collection.
                await visit("belt_ceres_vol_03", advance=False)
                self.assertIsNone(node.docked_station_id)
                multiplier = hull_sensor_range_multiplier(self.world.phase_b._ship_fitted_hull(SHIP))
                stock_limit = original["survey_range_m"] * multiplier
                calibrated_limit = survey.survey_range_m * multiplier
                midpoint = (stock_limit + calibrated_limit) / 2

                def sample_distance(epoch_ns):
                    _, position, _ = self.world.mining.get_deposit_state_bci(survey.target_deposit_id, epoch_ns)
                    return math.dist(position, node.position_m)

                for _ in range(420):
                    self.world.advance_by_seconds(1)
                    if sample_distance(self.world.runtime.clock.sim_time_ns) >= midpoint:
                        break
                ready_distance = sample_distance(self.world.runtime.clock.sim_time_ns)
                self.assertLess(stock_limit, ready_distance)
                self.assertLessEqual(ready_distance, calibrated_limit)
                if client == "native":
                    await native("collect")
                elif client == "chrome":
                    # The live stream replaces science rows while the approach snapshots catch up.
                    self.assertTrue(await browser.evaluate("""(() => {
                        const button = [...document.querySelectorAll('#puScienceList button')].find(
                            b => b.textContent === 'COLLECT SAMPLE' && !b.disabled && b.getClientRects().length
                        );
                        if (!button) return false;
                        button.click();
                        return true;
                    })()"""))
                    try:
                        await browser.text("#puScienceList", "[SCIENCE · SAMPLED")
                    except AssertionError as error:
                        status = await browser.evaluate("document.getElementById('puAdminMsg').textContent")
                        self.fail(f"{error}\nChrome survey status at {ready_distance:.1f} m: {status}")
                else:
                    await job("collect_sample")
                self.assertEqual(survey.status, "SAMPLED")
                self.assertEqual(survey.sampled_ns, self.world.runtime.clock.sim_time_ns)
                sampled_at = sample_distance(survey.sampled_ns)
                self.assertLess(stock_limit, sampled_at)
                self.assertLessEqual(sampled_at, calibrated_limit)
                if os.environ.get("SOL_A2_SURVEY_EVIDENCE"):
                    print(f"{client}: sampled at {sampled_at:.1f} m ({stock_limit:.0f}–{calibrated_limit:.0f} m), "
                          f"prospected public rush {rush['crisis_id']} -> {deposit}")
                return survey.to_dict()

        async def activate_hail(kind, *, trigger_rush=False):
            gateway = _make_gateway(self.world)
            await gateway.start()
            try:
                base = f"http://127.0.0.1:{gateway.bound_port}"
                crisis = None
                if trigger_rush:
                    status, response = await asyncio.to_thread(
                        _http_json, base, "/api/v2/crises/trigger", method="POST", token=self.token,
                        body={"kind": "BELT_MINERAL_RUSH", "station_id": LOW},
                    )
                    self.assertEqual(status, 200, response)
                    crisis = response["crisis"]
                status, _ = await asyncio.to_thread(_http_json, base, path + "/state", token=self.token)
                self.assertEqual(status, 200)
                self.advance(65)
                self.advance(2)
                status, deck = await asyncio.to_thread(_http_json, base, path + "/comms", token=self.token)
                self.assertEqual(status, 200)
                self.assertIsNotNone(deck["active_hail"], deck)
                self.assertEqual(deck["active_hail"]["encounter_kind"], kind)
                return deck["active_hail"]["id"], crisis
            finally:
                await gateway.close()

        wallet_id = self.world.trade.account_wallet_id(CAPTAIN)
        opening_balance = self.world.trade.wallets[wallet_id]["balance_minor"]
        first = asyncio.run(play_survey(deliver=True))
        hail_id, _ = asyncio.run(activate_hail("SURVEY_ARCHIVE_COPY"))
        self.accept_and_reopen(hail_id, "archive", "20% more sampling range")
        completed = self.world.phase_b.surveys[first["survey_id"]]
        self.assertEqual(completed.status, "COMPLETED")
        self.assertEqual(completed.settled_minor, first["bounty_minor"])

        self.advance(1800)
        bulletin, crisis = asyncio.run(activate_hail("ARCHIVE_RUSH_DISPATCH", trigger_rush=True))
        self.accept_and_reopen(bulletin, "read", crisis["target_entity_id"], contact=False)

        calibrated = asyncio.run(play_survey(deliver=False, public_crisis=crisis))
        self.assertAlmostEqual(calibrated["survey_range_m"], first["survey_range_m"] * 1.2)
        self.assertEqual(calibrated["bounty_minor"], first["bounty_minor"])
        self.reopen()
        persisted = self.world.phase_b.surveys[calibrated["survey_id"]]
        self.assertEqual(persisted.status, "SAMPLED")
        self.assertEqual(persisted.sampled_ns, calibrated["sampled_ns"])
        self.assertEqual(persisted.survey_range_m, calibrated["survey_range_m"])
        contact = self.world.story_arcs.civilian_contact(
            CAPTAIN, "survey", SHIP, LOW, self.world.runtime.clock.sim_time_ns, include_used=True)
        self.assertEqual(contact["used_id"], calibrated["survey_id"])
        self.assertEqual(self.world.trade.wallets[wallet_id]["balance_minor"],
                         opening_balance + first["bounty_minor"])
        self.assertTrue(self.world.trade.reconcile_ledger()["ok"])

    def test_recovered_recorder_opens_a_later_rescue_dispatch(self):
        self._play_recorder_rescue(expire_dispatch=False)

    def test_public_rescue_still_settles_after_private_dispatch_expires(self):
        self._play_recorder_rescue(expire_dispatch=True)

    def _play_recorder_rescue(self, *, expire_dispatch):
        path = f"/api/v2/ships/{SHIP}"
        initial = _spawn_wreck_near(self.world, SHIP, "wreck_a2_courier", (0.0, 4000.0, 0.0))
        self.world.persist()
        wallet = self.world.trade.account_wallet_id(CAPTAIN)
        balance = self.world.trade.wallets[wallet]["balance_minor"]

        async def recover(target, *, public_case=False):
            async with self._journey(f"recover-{target}") as (api, command, native, browser, session):
                wreck = self.world.runtime.registry.get(target)
                node = self.world.scheduler.nodes[SHIP]
                original_range = math.dist(node.position_m, wreck.manifest["position_m"])
                self.assertGreater(original_range, 3900)
                await command("claim", seat="helm")
                await command("claim", seat="ops")
                await command("undock")
                too_far = await command("salvage_wreck", wreck_id=target, expect=400)
                self.assertEqual(too_far["reason"], "outside_salvage_range", too_far)
                if browser:
                    if public_case:
                        await browser.evaluate("document.getElementById('puCrisesDetails').open = true")
                        await browser.text("#puCrisesActiveList", target)
                        await browser.button("FLY TO SITE", "#puCrisesActiveList button")
                    else:
                        await browser.evaluate("document.getElementById('puTetherDetails').open = true")
                        await browser.wait(f"!!document.querySelector('#puTetherTargetSelect option[value={target}]')",
                                           "the starting wreck in the salvage controls")
                        await browser.evaluate(f"document.getElementById('puTetherTargetSelect').value = {json.dumps(target)}")
                        await browser.button("FLY TO WRECK", "#puTetherRendezvousBtn")
                    await browser.wait(f"document.getElementById('puAdminMsg').textContent.includes('ON_STATION -> {target}')",
                                       f"rendezvous at {target}", timeout=20)
                    await browser.button("SALVAGE READY (1) [T]", "#puSalvageWreckBtn")
                    await browser.text("#puAdminMsg", "salvage_recovered")
                    await browser.button("ABORT ASSIST", "#puAssistAbortBtn")
                    await browser.text("#puAssistPill", "MANUAL")
                elif os.environ.get("SOL_A2_CLIENT") == "native":
                    await native("rescue" if public_case else "recover", target)
                else:
                    visit = await api(path + "/rendezvous", target_id=target, advance=True, session=session)
                    self.assertTrue(visit["reached"], visit)
                    await command("salvage_wreck", wreck_id=target)
                    await command("abort_assist")
                box_id = f"bbox_{target}"
                box = self.world.comms.black_boxes[box_id]
                self.assertEqual((box.recovered_by_account_id, box.recovered_by_ship_id), (CAPTAIN, SHIP))
                self.assertFalse(box.decoded)
                self.assertIsNone(node.docked_station_id)
                self.assertLessEqual(math.dist(node.position_m, wreck.manifest["position_m"]), 120)
                self.assertLessEqual(math.dist(node.velocity_mps, wreck.manifest["velocity_mps"]), 2)
                duplicate = await command("salvage_wreck", wreck_id=target, expect=400)
                self.assertEqual(duplicate["reason"], "wreck_already_stripped", duplicate)
                at_sea = await api(path + "/comms/blackbox-decode", box_id=box_id, expect=409)
                self.assertEqual(at_sea["reason"], "ship_must_be_docked", at_sea)
                if os.environ.get("SOL_A2_JOURNEY_EVIDENCE"):
                    print(f"Real approach {original_range:.1f} m -> "
                          f"{math.dist(node.position_m, wreck.manifest['position_m']):.2f} m at "
                          f"{math.dist(node.velocity_mps, wreck.manifest['velocity_mps']):.3f} m/s to {target}")
                await self._fly_yard(LOW, api, native, browser)
                return box_id

        async def decode(box_id):
            async with self._journey(f"decode-{box_id}") as (api, _, native, browser, _):
                if browser:
                    await browser.button("COMBAT & OPS", "#puDeckCombatBtn")
                    await browser.evaluate("document.getElementById('puCommsDeckDetails').open = true")
                    await browser.button("DECODE (+2 REP)", f"#puBlackBoxList [data-decode-box-id='{box_id}']")
                    await browser.text("#puAdminMsg", "BLACK BOX DECODED")
                elif os.environ.get("SOL_A2_CLIENT") == "native":
                    await native("decode", box_id)
                else:
                    await api(path + "/comms/blackbox-decode", box_id=box_id)
                self.assertTrue(self.world.comms.black_boxes[box_id].decoded)

        case_box = asyncio.run(recover(initial.entity_id))
        self.reopen()
        asyncio.run(decode(case_box))
        hail = self.bridge_offer("RECORDER_CASE_NOTE")
        self.accept_and_reopen(hail, "note", "filed your case")
        self.advance(1800)

        async def open_public_rescue():
            async with self._journey() as (api, _, _, _, _):
                result = await api("/api/v2/crises/trigger", kind="SOL_RESCUE_EXPEDITION", station_id=LOW)
                return result["crisis"]

        crisis = asyncio.run(open_public_rescue())
        target = crisis["target_entity_id"]
        bulletin = self.bridge_offer("RESCUE_DESK_DISPATCH")
        self.assertIsNone(self.world.comms.active_hail_for_ship(SHIP, account_id="acc_crew"))
        if expire_dispatch:
            self.reopen()
            self.advance(610)
            expired = self.reply(bulletin, "read")
            self.assertEqual(expired["reason"], "hail_not_active:expired", expired)
            public = self.world.crises.active_crises[crisis["crisis_id"]]
            self.assertEqual((public.deadline_ns, public.reward_minor, public.progress_kg),
                             (crisis["deadline_ns"], crisis["reward_minor"], 0))
        else:
            self.accept_and_reopen(bulletin, "read", target, contact=False)
        rescue_box = asyncio.run(recover(target, public_case=True))
        crisis_id = crisis["crisis_id"]
        self.assertIn(crisis_id, self.world.crises.active_crises)
        self.assertEqual(self.world.trade.wallets[wallet]["balance_minor"], balance)
        self.reopen()
        self.assertFalse(self.world.comms.black_boxes[rescue_box].decoded)
        self.assertTrue(self.world.auth.grant_ship_role(CAPTAIN, SHIP, "acc_crew", "CAPTAIN")["ok"])
        async def check_decode_authority():
            async with self._journey() as (api, _, _, _, _):
                deck = await api(path + "/comms", token=self.crew_token)
                recorder = next(box for box in deck["black_boxes"] if box["box_id"] == rescue_box)
                self.assertFalse(recorder["can_decode"])
                denied = await api(path + "/comms/blackbox-decode", box_id=rescue_box,
                                   token=self.crew_token, expect=404)
                self.assertEqual(denied["reason"], "unknown_black_box", denied)

        asyncio.run(check_decode_authority())
        asyncio.run(decode(rescue_box))
        self.reopen()
        settled, = (c for c in self.world.crises.history if c.crisis_id == crisis_id)
        self.assertEqual((settled.status, settled.resolved_by_account, settled.progress_kg), ("RESOLVED", CAPTAIN, 1))
        payment, = (row for row in self.world.trade.money_ledger if row["reason"] == f"crisis_resolved:{crisis_id}")
        self.assertEqual(payment["amount_minor"], crisis["reward_minor"])
        receipt, = (row for row in self.world.trade.custody_receipts.values() if row.get("crisis_id") == crisis_id)
        self.assertEqual((receipt["owner_account_id"], receipt["payout_minor"]), (CAPTAIN, crisis["reward_minor"]))
        salvage, = (lot for lot in self.world.trade.cargo_lots.values() if lot.wreck_id == initial.entity_id)
        self.assertEqual((salvage.custodian_entity_id, salvage.quantity_minor), (SHIP, 180000))
        self.assertTrue(self.world.comms.black_boxes[rescue_box].decoded)
        repeat = self.world.decode_ship_black_box(SHIP, box_id=rescue_box, principal_id=CAPTAIN)
        self.assertEqual(repeat["reason"], "already_decoded", repeat)
        self.assertEqual(self.world.trade.wallets[wallet]["balance_minor"], balance + crisis["reward_minor"])
        self.assertTrue(self.world.trade.reconcile_ledger()["ok"])

    def test_dock_align_from_recorder_return_bearing(self):
        wreck = _spawn_wreck_near(self.world, SHIP, "wreck_a2_dock_bearing", (0.0, 4000.0, 0.0))
        actor = self.world.runtime.registry.get(SHIP).actor
        session = f"{CAPTAIN}:http"

        def dispatch(kind, **fields):
            result = self.world.runtime.dispatch(dict(
                type=kind, ship_id=SHIP, principal_id=CAPTAIN, session=session, **fields,
            ))
            self.assertEqual(result["status"], "accepted", result)
            return result

        def fly(target):
            result = self.world.start_ship_rendezvous(
                SHIP, target_id=target, principal_id=CAPTAIN, session=session, advance=True,
            )
            self.assertTrue(result.get("reached"), result)

        fly(wreck.entity_id)
        dispatch("claim", seat="ops")
        dispatch("salvage_wreck", wreck_id=wreck.entity_id)
        fly(LOW)
        dispatch("assist", mode="DOCK_ALIGN", target_id=LOW)
        for _ in range(360):
            self.advance(0.5)
            if actor.assist.phase == "READY_TO_LATCH":
                break
        self.assertEqual(actor.assist.phase, "READY_TO_LATCH")
        latch = dispatch("dock", target_id=LOW)
        self.assertEqual((latch["station_id"], latch["berth_id"]), (LOW, "berth_alpha"))
        self.assertTrue(latch["pre_dock_metrics"]["corridor_ok"])
        if os.environ.get("SOL_A2_JOURNEY_EVIDENCE"):
            print(f"Recorder return hard latch at {latch['berth_id']}: {latch['pre_dock_metrics']}")

    def test_public_rescue_tows_wreck_to_collar_and_hard_latches(self):
        path = f"/api/v2/ships/{SHIP}"
        client = os.environ.get("SOL_A2_CLIENT", "rest")
        wallet = self.world.trade.account_wallet_id(CAPTAIN)
        opening_balance = self.world.trade.wallets[wallet]["balance_minor"]
        delivery_command_id = "a2-public-tow-delivery"

        async def play():
            async with self._journey("tow") as (api, command, native, browser, session):
                crisis = (await api("/api/v2/crises/trigger", kind="SOL_RESCUE_EXPEDITION", station_id=LOW))["crisis"]
                target = crisis["target_entity_id"]
                wreck = self.world.runtime.registry.get(target)
                node = self.world.scheduler.nodes[SHIP]
                actor = self.world.runtime.registry.get(SHIP).actor
                original_range = math.dist(node.position_m, wreck.manifest["position_m"])
                self.assertGreater(original_range, 17_000)

                def tether():
                    return self.world.combat.get_tether_snapshot_for_ship(SHIP, node.epoch_ns)

                async def fly_to_collar():
                    start_range = tether()["deliver_range_m"]
                    self.assertGreater(start_range, 17_000)
                    for _ in range(60):
                        self.advance(15)
                        tow = tether()
                        self.assertEqual((tow["state"], tow["target_id"]), ("ATTACHED", target), tow)
                        if tow["deliver_ready"]:
                            break
                        await asyncio.sleep(0)
                    self.assertTrue(tow["deliver_ready"], tow)
                    self.assertEqual(tow["deliver_station_id"], LOW)
                    self.assertGreater(tow["peak_tension_n"], 0)
                    self.assertLessEqual(tow["deliver_range_m"], 350)
                    self.assertIsNone(node.docked_station_id)
                    self.assertEqual(self.world.trade.wallets[wallet]["balance_minor"], opening_balance)
                    self.assertIn(crisis["crisis_id"], self.world.crises.active_crises)
                    if os.environ.get("SOL_A2_JOURNEY_EVIDENCE"):
                        print(f"Tow to {LOW}: {start_range:.1f} m -> {tow['deliver_range_m']:.1f} m, "
                              f"peak {tow['peak_tension_n']:.1f} N")

                async def align():
                    self.assertEqual(tether()["state"], "FREE")
                    self.assertIsNone(node.docked_station_id)
                    for _ in range(480):
                        self.advance(0.5)
                        if actor.assist.phase == "READY_TO_LATCH":
                            return
                        await asyncio.sleep(0)
                    self.fail(f"Dock Align did not reach the corridor: {actor.assist.mode}/{actor.assist.phase}")

                if client == "native":
                    run = asyncio.create_task(native("tow", target))
                    try:
                        async with asyncio.timeout(25):
                            while actor.assist.target_id != LOW and not run.done():
                                await asyncio.sleep(0.05)
                        if run.done():
                            await run
                        await fly_to_collar()
                        async with asyncio.timeout(15):
                            while actor.assist.mode != "DOCK_ALIGN" and not run.done():
                                await asyncio.sleep(0.05)
                        if run.done():
                            await run
                        await align()
                        await run
                    finally:
                        if not run.done():
                            run.cancel()
                            await asyncio.gather(run, return_exceptions=True)
                elif browser:
                    await browser.evaluate("""(() => {
                        for (const id of ['puCrisesDetails', 'puTetherDetails', 'puShipOsDetails'])
                            document.getElementById(id).open = true;
                    })()""")
                    await browser.text("#puCrisesActiveList", target)
                    await browser.button("FLY TO SITE", "#puCrisesActiveList button")
                    await browser.text("#puAdminMsg", f"ON_STATION -> {target}")
                    await browser.wait(f"!!document.querySelector('#puTetherTargetSelect option[value={target}]')",
                                       "public wreck in the tow controls")
                    await browser.evaluate(f"document.getElementById('puTetherTargetSelect').value = {json.dumps(target)}")
                    await browser.button("ATTACH TETHER", "#puTetherAttachBtn")
                    await browser.text("#puAdminMsg", "tether_attached")
                    await browser.evaluate(f"document.getElementById('puShipOsInput').value = 'rendezvous {LOW}'")
                    await browser.button("RUN", "#puShipOsSubmitBtn")
                    await browser.text("#puShipOsLog", f"RENDEZVOUS ENGAGED: {SHIP} -> {LOW}")
                    await fly_to_collar()
                    await browser.button("DELIVER TO BERTH", "#puTetherDeliverBtn")
                    await browser.text("#puAdminMsg", "wreck_delivered_to_station")
                    await browser.button("DOCK ALIGN [I]", "#puAssistDockBtn")
                    await browser.text("#puAssistPill", "DOCK_ALIGN")
                    await align()
                    await browser.button("DOCK LATCH [L]", "#puDockLatchBtn")
                    await browser.text("#puBridgeReadout", "HARD_LATCH")
                else:
                    visit = await api(path + "/rendezvous", target_id=target, advance=True, session=session)
                    self.assertTrue(visit["reached"], visit)
                    await api(path + "/tether", action="attach", target_id=target, session=session)
                    early = await api(path + "/tether", action="deliver", session=session, expect=400)
                    self.assertEqual(early["reason"], "outside_delivery_corridor", early)
                    await api(path + "/rendezvous", target_id=LOW, advance=False, session=session)
                    await fly_to_collar()
                    await api(path + "/tether", action="deliver", session=session, command_id=delivery_command_id)
                    await command("assist", mode="DOCK_ALIGN")
                    await align()
                    await command("dock")

                self.assertEqual(node.docked_station_id, LOW)
                dock, = (e for e in (await api(path + "/events"))["events"] if e["kind"] == "ship_docked")
                metrics = dock["payload"]["pre_dock_metrics"]
                self.assertTrue(metrics["corridor_ok"], metrics)
                if os.environ.get("SOL_A2_JOURNEY_EVIDENCE"):
                    print(f"Tow return hard latch at {node.docked_berth_id}: "
                          f"{metrics['range_m']} m at {metrics['rel_speed_mps']} m/s")
                return crisis, node.docked_berth_id

        crisis, berth = asyncio.run(play())
        self.reopen()
        target, crisis_id = crisis["target_entity_id"], crisis["crisis_id"]
        wreck = self.world.runtime.registry.get(target)
        self.assertEqual((wreck.lifecycle, wreck.manifest["delivered_station_id"]), ("RETIRED", LOW))
        self.assertNotIn(SHIP, self.world.combat.tethers)
        node = self.world.scheduler.nodes[SHIP]
        self.assertEqual((node.docked_station_id, node.docked_berth_id), (LOW, berth))
        recorder = self.world.comms.black_boxes[f"bbox_{target}"]
        self.assertEqual((recorder.method, recorder.recovered_by_account_id, recorder.recovered_by_ship_id),
                         ("tow_custody", CAPTAIN, SHIP))
        self.assertFalse(recorder.decoded)
        settled, = (c for c in self.world.crises.history if c.crisis_id == crisis_id)
        self.assertEqual((settled.status, settled.resolved_by_account, settled.progress_kg), ("RESOLVED", CAPTAIN, 1))
        tow, = (r for r in self.world.trade.custody_receipts.values() if r.get("wreck_id") == target)
        grant, = (r for r in self.world.trade.custody_receipts.values() if r.get("crisis_id") == crisis_id)
        self.assertEqual((tow["kind"], tow["station_id"], tow["account_id"], tow["delivered_kg"]),
                         ("HULL_SALVAGE_DELIVERY", LOW, CAPTAIN, 1050))
        self.assertEqual((grant["owner_account_id"], grant["payout_minor"]), (CAPTAIN, 350_000))

        async def retry_after_reopen():
            async with self._journey() as (api, _, _, _, session):
                if client == "rest":
                    replay = await api(path + "/tether", action="deliver", session=session, command_id=delivery_command_id)
                    self.assertTrue(replay["replayed"], replay)
                    self.assertEqual(replay["receipt"], tow)
                duplicate = await api(path + "/tether", action="deliver", session=session, expect=400)
                self.assertEqual(duplicate["reason"], "tether_not_attached", duplicate)
                # The retained recorder is readable at port without paying the grant again.
                await api(path + "/comms/blackbox-decode", box_id=recorder.box_id)

        asyncio.run(retry_after_reopen())
        self.reopen()
        for reason, amount in ((f"tow_wreck_delivery:{target}", tow["payout_minor"]),
                               (f"crisis_resolved:{crisis_id}", grant["payout_minor"])):
            payment, = (r for r in self.world.trade.money_ledger if r["reason"] == reason)
            self.assertEqual(payment["amount_minor"], amount)
        self.assertEqual(self.world.trade.wallets[wallet]["balance_minor"],
                         opening_balance + tow["payout_minor"] + grant["payout_minor"])
        self.assertTrue(self.world.trade.reconcile_ledger()["ok"])

    def test_relief_handoff_extends_existing_escrow_once_and_real_cargo_settles(self):
        result = self.world.trigger_sector_crisis(kind="STATION_SHORTAGE_CRISIS", station_id=LOW,
                                                 commodity_id="water_ice_kg")
        self.assertTrue(result["ok"], result)
        crisis_id = result["crisis"]["crisis_id"]
        deadline = result["crisis"]["deadline_ns"]
        escrow = result["crisis"]["reward_minor"]
        hail = self.offer("RELIEF_BOARD_READBACK")

        mate = "acc_crew"
        self.world.auth.grant_ship_role(CAPTAIN, SHIP, mate, "CAPTAIN")

        def command(kind, account, **extra):
            res = self.world.runtime.dispatch({"type": kind, "ship_id": SHIP, "seat": "command",
                                               "principal_id": account, "session": account, **extra})
            self.assertEqual(res["status"], "accepted", res)

        command("claim", CAPTAIN)
        command("handoff_offer", CAPTAIN, target_account=mate)
        command("handoff_accept", mate)
        self.assertEqual(self.reply(hail, "read", session=CAPTAIN)["reason"], "occupied")
        other = self.world.reply_ship_hail(SHIP, hail_id=hail, choice_id="read", principal_id=mate, session=mate)
        self.assertEqual(other["reason"], "unknown_hail")
        command("handoff_offer", mate, target_account=CAPTAIN)
        command("handoff_accept", CAPTAIN)
        self.assertIsNotNone(self.world.comms.active_hail_for_ship(SHIP, account_id=CAPTAIN))
        command("release", CAPTAIN)

        self.accept_and_reopen(hail, "read", "by thirty minutes")
        crisis = self.world.crises.active_crises[crisis_id]
        self.assertEqual(crisis.deadline_ns, deadline + 1800 * NS_PER_SECOND)
        self.assertEqual(crisis.reward_minor, escrow)
        self.assertEqual(crisis.progress_kg, 0)
        for kind in ("buy", "sell"):
            trade = self.world.trade.execute_trade(
                ship_id=SHIP, principal_id=CAPTAIN, action=kind, commodity_id="water_ice_kg",
                amount_kg=240.0, immediate=True)
            self.assertTrue(trade["ok"], trade)
        self.assertNotIn(crisis_id, self.world.crises.active_crises)
        self.assertEqual(self.world.crises.history[-1].progress_kg, 240.0)
        self.assertFalse(self.world.get_story_arcs(SHIP, account_id=CAPTAIN)["civilian_contacts"])
        self.assertTrue(self.world.trade.reconcile_ledger()["ok"])

    def test_relief_declines_and_expires_across_offline_advance(self):
        for choice in ("decline", "expire"):
            with self.subTest(choice=choice):
                result = self.world.trigger_sector_crisis(kind="STATION_SHORTAGE_CRISIS", station_id=LOW)
                self.assertTrue(result["ok"], result)
                crisis_id = result["crisis"]["crisis_id"]
                hail_id = self.offer("RELIEF_BOARD_READBACK")
                if choice == "decline":
                    self.assertTrue(self.reply(hail_id, choice)["ok"])
                    self.advance(43200)
                else:
                    self.reopen()
                    self.advance(610)
                    self.assertEqual(self.reply(hail_id, "read")["reason"], "hail_not_active:expired")
                record = self.world.crises.active_crises.get(crisis_id)
                if record is None:
                    record = next(cr for cr in self.world.crises.history if cr.crisis_id == crisis_id)
                self.assertEqual(record.deadline_ns, result["crisis"]["deadline_ns"])
                self.assertFalse(self.world.get_story_arcs(SHIP, account_id=CAPTAIN)["civilian_contacts"])


class CivilianSchedulerSoakTests(unittest.TestCase):
    def test_seeded_mixed_work_recurrence_across_sol_regions(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        first = self.run_sol_watch(Path(folder.name) / "first.db", reverse_presence=False)
        second = self.run_sol_watch(Path(folder.name) / "second.db", reverse_presence=True)
        self.assertEqual(first, second)

    def run_sol_watch(self, db, *, reverse_presence, npc_count=8):
        start_wall, start_cpu = perf_counter(), process_time()
        world, _ = create_sol_universe(db, seed=2026, player_ships=3, npc_count=npc_count)
        self.addCleanup(lambda: world.close(clean_shutdown=True))
        titan = "titan_industrial_hub"
        captains = ((CAPTAIN, SHIP, LOW), ("acc_pilot2", "kestrel_03", titan))
        _move_and_dock(world, "kestrel_03", titan)

        def start():
            world.runtime.start()
            # Keep unrelated organic offers out of the scripted workload.
            world.ambient_events.next_event_ns = 7 * 86400 * NS_PER_SECOND
            world.crises.next_crisis_ns = 7 * 86400 * NS_PER_SECOND

        def scan():
            watch = world.ambient_events.civilian_watch
            for account, ship, _ in (reversed(captains) if reverse_presence else captains):
                watch.note_presence(account, ship)
            world.advance_by_seconds(65)
            world.advance_by_seconds(2)
            return watch

        def shortage(station):
            result = world.trigger_sector_crisis(kind="STATION_SHORTAGE_CRISIS", station_id=station,
                                                 commodity_id="water_ice_kg")
            self.assertTrue(result["ok"], result)
            return result["crisis"]

        def reconcile():
            result = world.trade.reconcile_ledger()
            self.assertTrue(result["ok"], result)

        def assert_settlement(crisis):
            crisis_id = crisis["crisis_id"]
            receipt = [r for r in world.trade.custody_receipts.values() if r.get("crisis_id") == crisis_id]
            self.assertEqual(len(receipt), 1)
            self.assertEqual(receipt[0]["payouts_by_account"], {CAPTAIN: crisis["reward_minor"]})
            payments = world.store.conn.execute(
                "SELECT amount_minor FROM money_ledger WHERE reason=?",
                (f"crisis_resolved:{crisis_id}",),
            ).fetchall()
            self.assertEqual([row[0] for row in payments], [crisis["reward_minor"]])

        def save_sizes():
            wal = db.with_name(db.name + "-wal")
            return db.stat().st_size, wal.stat().st_size

        start()
        regions = {world.catalogue.stations[station].region_id for _, _, station in captains}
        self.assertEqual(regions, {"belt", "saturn"})
        world.scheduler.nodes[SHIP].engineering.drive_wear = 0.35
        overhaul = world.ship_crew_ops_action(
            SHIP, principal_id=CAPTAIN,
            payload={"action": "start_maintenance", "subsystem": "drive", "command_id": "soak-overhaul"},
        )
        self.assertTrue(overhaul["ok"], overhaul)
        world.advance_by_seconds(6000)
        self.assertEqual(scan().active[CAPTAIN].template_id, "yard_release_note")
        yard = world.comms.active_hail_for_ship(SHIP, account_id=CAPTAIN)
        self.assertIsNotNone(yard)
        self.assertTrue(world.reply_ship_hail(
            SHIP, hail_id=yard.hail_id, choice_id="readback", principal_id=CAPTAIN,
        )["ok"])
        world.advance_by_seconds(1800)

        trace = []
        sizes = []
        for cycle in range(3):
            if cycle == 0:
                crises = [shortage(port) for _, _, port in captains]
            else:
                # Leave enough room for a scan both before and after the 12h template cooldown.
                world.advance_by_seconds(43200 - 240)
                crises = [shortage(port) for _, _, port in captains]
                watch = scan()
                self.assertFalse(watch.active)
                for account, ship, _ in captains:
                    self.assertIn("between watches", watch.watch_summary(account, ship))
                world.advance_by_seconds(240)

            watch = scan()
            self.assertEqual(set(watch.active), {account for account, _, _ in captains})
            receipts = []
            for (account, ship, station), crisis in zip(captains, crises):
                record = watch.active[account]
                self.assertEqual((record.template_id, record.station_id, record.evidence_id),
                                 ("relief_board_readback", station, crisis["crisis_id"]))
                hail = world.comms.active_hail_for_ship(ship, account_id=account)
                self.assertIsNotNone(hail)
                trace.append((record.instance_id, record.ordinal, record.sender, record.created_ns, hail.hail_id))
                request = dict(hail_id=hail.hail_id, choice_id="read", principal_id=account,
                               command_id=f"relief-{account}-{cycle}")
                receipt = world.reply_ship_hail(ship, **request)
                self.assertTrue(receipt["ok"], receipt)
                receipts.append((ship, request, receipt))
                self.assertEqual(world.crises.active_crises[record.evidence_id].deadline_ns,
                                 crisis["deadline_ns"] + 1800 * NS_PER_SECOND)

            self.assertGreater(crises[0]["reward_minor"], 0)
            trade_receipts = []
            for action in ("buy", "sell"):
                request = dict(
                    ship_id=SHIP, principal_id=CAPTAIN, action=action, commodity_id="water_ice_kg",
                    amount_kg=240.0, immediate=True, command_id=f"relief-cargo-{action}-{cycle}",
                )
                trade = world.trade.execute_trade(**request)
                self.assertTrue(trade["ok"], trade)
                trade_receipts.append((request, trade))
            self.assertNotIn(crises[0]["crisis_id"], world.crises.active_crises)
            self.assertEqual(world.crises.history[-1].progress_kg, 240.0)
            reconcile()
            world.persist()
            assert_settlement(crises[0])
            sizes.append(save_sizes())
            journal = watch.export_state()
            world.close(clean_shutdown=True)
            world = open_ceres_universe(db, require_recovery_if_unclean=True)
            start()
            watch = world.ambient_events.civilian_watch
            self.assertFalse(watch.presence)
            self.assertEqual(watch.export_state(), journal)
            for ship, request, receipt in receipts:
                self.assertEqual(world.reply_ship_hail(ship, **request), {**receipt, "replayed": True})
            ledger_before_replay = world.trade.reconcile_ledger()
            for request, receipt in trade_receipts:
                self.assertEqual(world.trade.execute_trade(**request), {**receipt, "replayed": True})
            self.assertEqual(world.trade.reconcile_ledger(), ledger_before_replay)
            self.assertEqual(world.crises.active_crises[crises[1]["crisis_id"]].deadline_ns,
                             crises[1]["deadline_ns"] + 1800 * NS_PER_SECOND)
            assert_settlement(crises[0])
            reconcile()

        self.assertEqual({account: len(rows) for account, rows in watch.journal.items()},
                         {CAPTAIN: 2, "acc_pilot2": 1})
        for account, ship, _ in captains:
            deck = world.comms.comms_deck_for_ship(
                ship, account_id=account, now_ns=world.runtime.clock.sim_time_ns,
            )
            history = [row["id"] for row in deck["comms_history"]]
            self.assertLessEqual(len(history), 8)
            self.assertEqual(len(history), len(set(history)))
            self.assertIsNone(deck["active_hail"])
        self.assertEqual([len(watch.history_for_ship(account, ship)) for account, ship, _ in captains], [2, 1])
        self.assertEqual(len({row[0] for row in trace}), len(trace))
        if os.environ.get("SOL_A2_SOAK_METRICS"):
            print(f"A2 soak: {world.runtime.clock.sim_time_ns / NS_PER_SECOND / 3600:.2f} sim h, "
                  f"{perf_counter() - start_wall:.2f}s wall, {process_time() - start_cpu:.2f}s CPU, "
                  f"SQLite (DB, WAL) bytes by cycle: {sizes}")
        return trace
