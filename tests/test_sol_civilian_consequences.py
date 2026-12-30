"""Living Sol A2 dispatch consequences through the authoritative jobs and SQLite."""
import asyncio
from contextlib import AsyncExitStack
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

    def test_yard_prep_waits_for_return_and_is_used_once(self):
        def overhaul(command_id):
            self.world.scheduler.nodes[SHIP].engineering.drive_wear = 0.35
            result = self.world.ship_crew_ops_action(
                SHIP, principal_id=CAPTAIN,
                payload={"action": "start_maintenance", "subsystem": "drive", "command_id": command_id})
            self.assertTrue(result["ok"], result)
            return result["work_order"]

        first = overhaul("initial")
        self.advance(6000)
        self.assertEqual(self.world.crew_ops.work_orders[first["order_id"]].status, "COMPLETED")
        hail_id = self.offer("YARD_RELEASE_NOTE")
        for kind in ("claim", "undock"):
            result = self.world.runtime.dispatch({"type": kind, "ship_id": SHIP, "seat": "helm",
                                                  "principal_id": CAPTAIN, "session": "yard"})
            self.assertEqual(result["status"], "accepted", result)
        self.assertEqual(self.reply(hail_id, "readback")["reason"], "civilian_opportunity_context_changed")
        _move_and_dock(self.world, SHIP, LOW)
        self.world.persist()
        self.accept_and_reopen(hail_id, "readback", "20% less workshop time")
        _move_and_dock(self.world, SHIP, HIGH)
        self.assertFalse(self.world.story_arcs.civilian_contact(
            CAPTAIN, "yard", SHIP, HIGH, self.world.runtime.clock.sim_time_ns))
        _move_and_dock(self.world, SHIP, LOW)
        second = overhaul("return")
        self.assertEqual(second["required_work_s"], round(first["required_work_s"] * 0.8, 1))
        for field in ("reserved_parts_minor", "labor_fee_minor"):
            self.assertEqual(first[field], second[field])
        self.reopen()
        self.assertFalse(self.world.get_story_arcs(SHIP, account_id=CAPTAIN)["civilian_contacts"])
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
        self.world.runtime.dispatch({"type": "claim", "ship_id": SHIP, "seat": "ops",
                                     "principal_id": CAPTAIN, "session": "recovery"})
        node = self.world.scheduler.nodes[SHIP]
        node.fidelity, node.docked_station_id, node.docked_berth_id = "COAST_NUMERIC", None, None
        _spawn_wreck_near(self.world, SHIP, "wreck_civilian_a2", (60.0, 0.0, 0.0))
        recovered = self.world.runtime.dispatch({"type": "salvage_wreck", "ship_id": SHIP,
                                                "wreck_id": "wreck_civilian_a2", "principal_id": CAPTAIN,
                                                "session": "recovery"})
        self.assertEqual(recovered["status"], "accepted", recovered)
        _move_and_dock(self.world, SHIP, LOW)
        decoded = self.world.decode_ship_black_box(
            SHIP, box_id=recovered["black_box"]["box_id"], principal_id=CAPTAIN)
        self.assertTrue(decoded["ok"], decoded)
        hail_id = self.offer("RECORDER_CASE_NOTE")
        self.accept_and_reopen(hail_id, "note", "filed your case")
        self.advance(1800)
        result = self.world.trigger_sector_crisis(kind="SOL_RESCUE_EXPEDITION", station_id=LOW)
        self.assertTrue(result["ok"], result)
        bulletin = self.offer("RESCUE_DESK_DISPATCH")
        reply = self.reply(bulletin, "read")
        self.assertIn(result["crisis"]["target_entity_id"], reply["outcome_note"])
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
