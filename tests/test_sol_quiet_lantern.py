"""The Quiet Lantern through the normal flight, Comms, Freight and Science entry points."""
import asyncio
from copy import deepcopy
import json
import math
import os
from pathlib import Path
import tempfile
import unittest

from flight_lab.creation.studio_server import dispatch_creator_api
from flight_lab.universe import quiet_lantern as lantern
from flight_lab.universe.ceres_world import create_sol_universe
from flight_lab.universe.civilian_encounters import CONTENT_PATH, validate_catalogue
from flight_lab.universe.clock import NS_PER_SECOND
from flight_lab.universe.fleet_ops_phase_b import SURVEY_CAP_COST_MJ
from flight_lab.universe.local_assist import _resolve_reference_target
from flight_lab.universe.trade import CURRENCY_MINOR_PER_CR, MINOR_PER_UNIT
from tests import test_sol_last_shift as harness

SHIP, CAPTAIN, SHIP_PATH, ARC = harness.SHIP, harness.CAPTAIN, harness.SHIP_PATH, harness.ARC
CARD = f'#puJourneyCard [data-journey-id="{lantern.ARC_ID}"]'
FLEET = SHIP_PATH + "/fleet-ops"
SURVEY_TITLE = "Lantern Beacon Echo"


class QuietLanternTests(unittest.TestCase):
    _journey = harness.LastShiftTests._journey
    advance = harness.LastShiftTests.advance
    reopen = harness.LastShiftTests.reopen
    start = harness.LastShiftTests.start
    hear = harness.LastShiftTests.hear
    reply = harness.LastShiftTests.reply
    trade = harness.LastShiftTests.trade

    def fresh(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / "lantern.sqlite"
        self.world, credentials = create_sol_universe(self.db, seed=2026, starter_drive="epstein_torch")
        self.token = credentials["accounts"]["captain"]["token"]
        self.crew_token = credentials["accounts"]["crew"]["token"]
        self.addCleanup(lambda: self.world.close(clean_shutdown=True))
        self.start()

    async def journal(self, api):
        result = await api(f"{ARC}?ship_id={SHIP}")
        return next(row for row in result["journeys"] if row["arc_id"] == lantern.ARC_ID)

    async def dispatch(self, api, browser, *, native=None):
        if browser:
            await browser.button("Open Sera’s dispatch", CARD + " button")
            await browser.text(CARD, "Answer in Comms")
        elif native:
            await native("journey", lantern.ARC_ID)
        else:
            await api(f"{ARC}/{lantern.ARC_ID}/start", ship_id=SHIP)
        self.assertEqual((await api(f"{ARC}?ship_id={SHIP}", token=self.crew_token))["journeys"], [])
        return await self.hear(api, "LANTERN_RECOVERY")

    async def fly(self, station, api, browser, *, crossing_fuel_floor_kg=1000, native=None):
        node = self.world.scheduler.nodes[SHIP]
        crossing = node.primary_body_id != self.world.catalogue.stations[station].parent_body_id
        if browser:
            await browser.evaluate("""document.getElementById('puDeckAllBtn').click()""")
            await browser.button("FULL ROUTE PLANNER", "#puModePlannerBtn")
            await browser.wait(f"Array.from(document.getElementById('puDestSelect').options).some(o => o.value === {json.dumps(station)})",
                               f"{station} in the route planner")
            await browser.evaluate(f"""(() => {{
                const select = document.getElementById('puDestSelect');
                select.value = {json.dumps(station)};
                select.dispatchEvent(new Event('change'));
                setTimeout(() => document.getElementById('puPlanBtn').click(), 300);
            }})()""")
            await asyncio.sleep(1)
            await browser.button("APPROVE AUTONOMOUS PLAN", "#puApproveBtn")
            await browser.text("#puAdminMsg", "APPROVED BALANCED")
        elif native:
            await native("transfer", station)
        else:
            result = await api(SHIP_PATH + "/plans", dest_station_id=station)
            plan = next(row for row in result["candidates"] if row["profile_name"] == "BALANCED")
            await api(f"/api/v2/plans/{plan['plan_id']}/approve",
                      candidate_hash=plan["candidate_hash"], allow_offline_execution=True)
        active = self.world.autonomy.active_plan_for_ship(SHIP)
        self.assertEqual(active.candidate.dest_station_id, station)
        if crossing:
            self.assertIn(active.candidate.transfer_kind, ("INTERPLANETARY", "BRACHISTOCHRONE"))
        clock = self.world.runtime.clock
        fuel = node.engineering.main_fuel_kg
        start_ns = clock.sim_time_ns
        arrival = int(active.candidate.arrival_epoch_ns)
        while clock.sim_time_ns < arrival + 180 * NS_PER_SECOND and active.status in ("QUEUED", "EXECUTING", "APPROVED"):
            left = (arrival - clock.sim_time_ns) / NS_PER_SECOND
            self.advance(min(21_600, max(90, left - 3600)) if crossing else 90)
        self.assertEqual(active.status, "COMPLETED", active.to_dict())
        self.assertEqual(node.docked_station_id, station)
        self.assertEqual(node.docked_berth_id, active.candidate.dest_berth_id)
        self.assertLess(node.engineering.main_fuel_kg, fuel - (crossing_fuel_floor_kg if crossing else 0))
        self.world.persist()
        if browser:
            await browser.text("#puDockPill", "DOCKED")
        if os.environ.get("SOL_A2_JOURNEY_EVIDENCE"):
            print(f"Transfer to {station}: {(clock.sim_time_ns - start_ns) / NS_PER_SECOND:,.0f} sim seconds, "
                  f"{fuel - node.engineering.main_fuel_kg:.2f} kg propellant, latch {node.docked_berth_id}")

    async def recover(self):
        async with self._journey("lantern-recovery") as (api, command, native, browser, session):
            hail = await self.dispatch(api, browser, native=native)
            await self.reply(api, hail, "recover", browser=browser, native=native, note="Use FLY TO SITE")
            wreck = self.world.runtime.registry.get(lantern.RECOVERY.wreck_id)
            node = self.world.scheduler.nodes[SHIP]
            initial_range = math.dist(node.position_m, wreck.manifest["position_m"])
            self.assertGreater(initial_range, 17_000)
            if browser:
                await browser.button("COMBAT & OPS", "#puDeckCombatBtn")
                await browser.button("CLAIM OPS", "#puClaimOpsBtn")
                await browser.evaluate("document.getElementById('puDeckAllBtn').click()")
                await self.cast_off(command, browser)
                await browser.button("Open Sector Events", CARD + " button")
                await browser.text("#puCrisesActiveList", "Abandoned Beacon Tender")
                await browser.wait("""Array.from(document.querySelectorAll("#puCrisesActiveList button"))
                    .some(b => b.textContent === 'FLY TO SITE' && b.getClientRects().length && !b.disabled)""",
                    "enabled Quiet Lantern rendezvous")
                await browser.evaluate("""(() => {
                    const button = [...document.querySelectorAll("#puCrisesActiveList button")]
                        .find(b => b.textContent === 'FLY TO SITE');
                    setTimeout(() => button.click(), 300);
                })()""")
                await asyncio.sleep(1)
                await browser.wait(f"document.getElementById('puAdminMsg').textContent.includes('ON_STATION -> {wreck.entity_id}')",
                                   "rendezvous at Quiet Lantern", timeout=30)
                await browser.button("COMBAT & OPS", "#puDeckCombatBtn")
                await browser.button("SALVAGE READY (1) [T]", "#puSalvageWreckBtn")
                await browser.text("#puAdminMsg", "salvage_recovered")
                await browser.button("ABORT ASSIST", "#puAssistAbortBtn")
            elif native:
                await self.cast_off(command, browser, native=native)
                await native("rescue", wreck.entity_id)
            else:
                await command("claim", seat="ops")
                await self.cast_off(command, None)
                visit = await api(SHIP_PATH + "/rendezvous", target_id=wreck.entity_id, advance=True, session=session)
                self.assertTrue(visit["reached"], visit)
                await command("salvage_wreck", wreck_id=wreck.entity_id)
                await command("abort_assist")
            final_range = math.dist(node.position_m, wreck.manifest["position_m"])
            self.assertLessEqual(final_range, 120)
            if os.environ.get("SOL_A2_JOURNEY_EVIDENCE"):
                print(f"Lantern salvage approach: {initial_range:.1f} m to {final_range:.1f} m")
            await self.fly(lantern.LOW, api, browser, native=native)
        self.reopen()

    async def decode(self, api, browser, *, native=None):
        self.assertFalse(self.world.comms.black_boxes[lantern.BOX_ID].decoded)
        if browser:
            await browser.button("COMBAT & OPS", "#puDeckCombatBtn")
            await browser.evaluate("document.getElementById('puCommsDeckDetails').open = true")
            await browser.button("DECODE (+2 REP)", f"#puBlackBoxList [data-decode-box-id='{lantern.BOX_ID}']")
            await browser.text("#puAdminMsg", "BLACK BOX DECODED")
        elif native:
            await native("decode", lantern.BOX_ID)
        else:
            await api(SHIP_PATH + "/comms/blackbox-decode", box_id=lantern.BOX_ID)
        duplicate = await api(SHIP_PATH + "/comms/blackbox-decode", box_id=lantern.BOX_ID, expect=409)
        self.assertEqual(duplicate["reason"], "already_decoded")
        return await self.hear(api, "LANTERN_RECORDER")

    async def cast_off(self, command, browser, *, native=None):
        if browser:
            await browser.button("SPLIT BRIDGE", "#puModeSplitBtn")
            await browser.evaluate("document.getElementById('puDeckAllBtn').click()")
            helm_label = await browser.evaluate("document.getElementById('puClaimHelmBtn').textContent")
            if not await browser.evaluate("document.getElementById('puClaimHelmBtn').disabled"):
                await browser.button(helm_label, "#puClaimHelmBtn")
            await browser.button("UNDOCK", "#puUndockBtn")
            await browser.text("#puDockPill", "IN ORBIT")
        elif native:
            await native("undock", "")
        else:
            await command("claim", seat="helm")
            await command("undock")

    async def revisit(self, api, command, browser, project, rate_key, multiplier, return_kind, *, native=None):
        old_rate = self.world.trade.station_services(lantern.TYCHO)["service_rates"][rate_key]
        self.assertFalse((await self.journal(api))["revisit_recognized"])
        self.assertNotIn(project, self.world.trade.commissioned_station_projects)
        self.advance(1810)
        station = self.world.trade.station_services(lantern.TYCHO)
        self.assertAlmostEqual(station["service_rates"][rate_key], old_rate * multiplier)
        self.assertIn(project, self.world.trade.commissioned_station_projects)
        self.assertFalse((await self.journal(api))["revisit_recognized"])
        if os.environ.get("SOL_A2_JOURNEY_EVIDENCE"):
            print(f"{rate_key} {old_rate:g} → {station['service_rates'][rate_key]:g} kg/s")
        await self.cast_off(command, browser, native=native)
        await self.fly(lantern.TYCHO, api, browser, native=native)
        hail = await self.hear(api, return_kind)
        await self.reply(api, hail, "log", browser=browser, native=native, note="Return logged")
        self.assertTrue((await self.journal(api))["revisit_recognized"])
        self.assertEqual((await self.journal(api))["status"], "completed")

    def test_freight_cradle_and_second_latch(self):
        self.fresh()
        asyncio.run(self.recover())

        async def freight():
            async with self._journey("lantern-freight") as (api, command, _, browser, _):
                hail = await self.decode(api, browser)
                await self.reply(api, hail, "parts", browser=browser, note="Accept the Lantern handling cradle")
                project = self.world.trade.station_project_states[lantern.PARTS_PROJECT]
                contract_id = project["contract_id"]
                field = (lantern.LOW, "machine_parts_kg")
                before = self.world.trade.inventory[field].quantity_minor
                await self.trade(api, browser, "accept", contract_id)
                await self.trade(api, browser, "load_contract", contract_id)
                self.advance(30)
                kit = self.world.trade.contracts[contract_id]
                self.assertEqual(kit.quantity_minor, 180 * MINOR_PER_UNIT)
                self.assertEqual(before - self.world.trade.inventory[field].quantity_minor, kit.quantity_minor)
                self.assertEqual(kit.loaded_minor, kit.quantity_minor)
                await self.fly(lantern.TYCHO, api, browser)
                await self.trade(api, browser, "deliver_contract", contract_id)
                self.advance(30)
                self.assertEqual(project["status"], "AWAITING_RELEASE")
                self.assertEqual(project["materials_consumed_minor"], {"machine_parts_kg": kit.quantity_minor})
                self.assertEqual(kit.status, "COMPLETED")
                return contract_id

        contract_id = asyncio.run(freight())
        self.reopen()

        async def terms():
            async with self._journey("lantern-return") as (api, command, _, browser, _):
                hail = await self.hear(api, "LANTERN_PARTS_TERMS")
                await self.reply(api, hail, "decline", browser=browser, note="cargo receipt stands")
                self.assertEqual((await self.journal(api))["status"], "declined")
                self.assertEqual(lantern.parts_state(self.world)["status"], "AWAITING_RELEASE")
                if browser:
                    await browser.button("Resume journey", CARD + " button")
                else:
                    await api(f"{ARC}/{lantern.ARC_ID}/start", ship_id=SHIP)
                hail = await self.hear(api, "LANTERN_PARTS_TERMS")
                await self.reply(api, hail, "release", browser=browser, note="accepted the handling terms")
                await self.revisit(api, command, browser, lantern.PARTS_PROJECT, "cargo_kg_s", 1.2, "LANTERN_PARTS_RETURN")
                if browser:
                    await browser.text("#puStationProjects", "Cargo transfers run 20% faster")
                denied = await api(SHIP_PATH + "/trade", action="deliver_contract", contract_id=contract_id, expect=400)
                self.assertEqual(denied["reason"], "contract_status_blocks_trade:COMPLETED")

        asyncio.run(terms())
        self.reopen()
        record = self.world.ambient_events.civilian_watch.journal[CAPTAIN][lantern.ARC_ID]
        self.assertEqual(record.phase, "completed")
        receipt, = (row for row in self.world.trade.custody_receipts.values()
                    if row.get("contract_id") == contract_id)
        self.assertEqual(receipt["delivered_minor"], 180 * MINOR_PER_UNIT)
        self.assertEqual(receipt["payout_minor"], self.world.trade.contracts[contract_id].reward_minor)
        self.assertTrue(self.world.trade.reconcile_ledger()["ok"])

    async def science_button(self, browser, label, confirmation):
        await browser.evaluate("document.getElementById('puFleetOpsDetails').open = true")
        await browser.wait(f"""(() => {{
            const row = [...document.getElementById('puScienceList').children]
                .find(r => r.textContent.includes({json.dumps(SURVEY_TITLE)}));
            const button = [...(row?.querySelectorAll('button') ?? [])]
                .find(b => b.textContent === {json.dumps(label)} && !b.disabled && b.getClientRects().length);
            if (!button) return false;
            button.click();
            return true;
        }})()""", f"{SURVEY_TITLE}: {label}")
        await browser.wait(
            f"document.getElementById('puAdminMsg').textContent.includes({json.dumps(confirmation)})",
            confirmation, timeout=30,
        )

    @unittest.skipUnless(os.environ.get("SOL_A2_CLIENT") in ("chrome", "native"), "requires a player client")
    def test_physical_sample_delivery_then_pump_release(self):
        self.fresh()
        asyncio.run(self.recover())

        async def collect():
            async with self._journey("lantern-science") as (api, command, native, browser, _):
                hail = await self.decode(api, browser, native=native)
                if browser:
                    await browser.button("FULL MARKET & FREIGHT", "#puModeMarketBtn")
                    await browser.evaluate("document.getElementById('puDrydockDetails').open = true")
                    await browser.wait(
                        "Array.from(document.getElementById('puLoadoutSelect').options)"
                        ".some(o => o.value === 'survey_sensor_pod')",
                        "survey sensor pod is listed at Low Depot",
                    )
                    await browser.evaluate("document.getElementById('puLoadoutSelect').value = 'survey_sensor_pod'")
                    await browser.button("REFIT LOADOUT", "#puRefitLoadoutBtn")
                    await browser.text("#puStandingReadout", "FIT SURVEY SENSOR POD")
                else:
                    await native("refit", "survey_sensor_pod")
                await self.reply(api, hail, "survey", browser=browser, native=native, note="Lantern Beacon Echo")
                survey, = (row for row in self.world.phase_b.surveys.values() if row.title == SURVEY_TITLE)
                survey_id = survey.survey_id

                if browser:
                    await self.science_button(browser, "ACCEPT SURVEY", "SURVEY ACCEPTED")
                else:
                    await native("survey_accept", SURVEY_TITLE)
                self.assertEqual((survey.status, survey.assigned_ship_id, survey.assigned_account_id),
                                 ("ACTIVE", SHIP, CAPTAIN))
                self.assertEqual(survey.escrow_minor, survey.bounty_minor)
                self.assertNotIn(lantern.PARTS_PROJECT, self.world.trade.station_project_states)
                await self.fly(lantern.TYCHO, api, browser, native=native)
                await self.cast_off(command, browser, native=native)
                denied = await api(FLEET + "/action", action="collect_sample", survey_id=survey_id, expect=400)
                self.assertEqual(denied["reason"], "outside_survey_range")
                actor = self.world.runtime.registry.get(SHIP).actor
                if browser:
                    await self.science_button(browser, "FLY TO SITE", "ON_STATION -> survey:" + survey_id)
                else:
                    await native("survey_fly", SURVEY_TITLE)
                self.assertEqual((actor.assist.phase, actor.assist.target_id), ("ON_STATION", "survey:" + survey_id))
                now = self.world.runtime.clock.sim_time_ns
                node = self.world.scheduler.nodes[SHIP]
                target = _resolve_reference_target(node, self.world.catalogue, now,
                                                   target_id=actor.assist.target_id, phase_b=self.world.phase_b)
                sample_range = math.dist(node.position_m, target["position_m"])
                self.assertLess(sample_range, survey.survey_range_m)
                capacitor = actor.systems.pd_capacitor_mj
                if browser:
                    await self.science_button(browser, "COLLECT SAMPLE", "SAMPLE COLLECTED")
                else:
                    await native("survey_collect", SURVEY_TITLE)
                self.assertAlmostEqual(capacitor - actor.systems.pd_capacitor_mj, SURVEY_CAP_COST_MJ)
                self.assertEqual((survey.status, survey.sampled_ns, survey.settled_minor),
                                 ("SAMPLED", self.world.runtime.clock.sim_time_ns, 0))
                if os.environ.get("SOL_A2_JOURNEY_EVIDENCE"):
                    print(f"Beacon sample at {sample_range:.1f} m, {SURVEY_CAP_COST_MJ:g} MJ, "
                          f"{survey.escrow_minor / CURRENCY_MINOR_PER_CR:.0f} Cr held through reconnect")
                self.world.persist()
                return survey_id, survey.sampled_ns

        survey_id, sampled_ns = asyncio.run(collect())
        self.reopen()

        async def deliver():
            async with self._journey("lantern-sample-delivery") as (api, command, native, browser, _):
                survey = self.world.phase_b.surveys[survey_id]
                self.assertEqual((survey.status, survey.sampled_ns, survey.assigned_ship_id, survey.escrow_minor),
                                 ("SAMPLED", sampled_ns, SHIP, survey.bounty_minor))
                if browser:
                    await browser.button("SPLIT BRIDGE", "#puModeSplitBtn")
                    await browser.button("ABORT ASSIST", "#puAssistAbortBtn")
                else:
                    await native("abort", "")
                await self.fly(lantern.TYCHO, api, browser, native=native, crossing_fuel_floor_kg=0)
                if browser:
                    await browser.button("FULL MARKET & FREIGHT", "#puModeMarketBtn")
                    label = f"DELIVER ({survey.bounty_minor / CURRENCY_MINOR_PER_CR:.0f} Cr)"
                    await self.science_button(browser, label, "SAMPLE DELIVERED")
                else:
                    await native("survey_deliver", SURVEY_TITLE)
                self.assertEqual((survey.status, survey.settled_minor, survey.escrow_minor),
                                 ("COMPLETED", survey.bounty_minor, 0))
                duplicate = await api(FLEET + "/action", action="deliver_sample", survey_id=survey_id, expect=409)
                self.assertEqual(duplicate["reason"], "survey_not_sampled:COMPLETED")
                hail = await self.hear(api, "LANTERN_SURVEY_TERMS")
                self.assertIn("physical sample", hail["text"].lower())
                before = self.world.trade.available_stock_minor(lantern.TYCHO, "machine_parts_kg")
                await self.reply(api, hail, "release", browser=browser, native=native, note="calibration")
                self.assertEqual(before - self.world.trade.available_stock_minor(
                    lantern.TYCHO, "machine_parts_kg"), 60 * MINOR_PER_UNIT)
                await self.revisit(api, command, browser, lantern.SURVEY_PROJECT, "refuel_main", 1.15,
                                   "LANTERN_SURVEY_RETURN", native=native)
                if browser:
                    await browser.text("#puStationProjects", "Propellant transfer rates are 15% higher")
                else:
                    await native("project", "Propellant transfer rates are 15% higher")

        asyncio.run(deliver())
        self.reopen()
        survey = self.world.phase_b.surveys[survey_id]
        payout, = (row for row in self.world.trade.money_ledger
                   if row["reason"] == f"science_deliver_sample:{survey.code}")
        self.assertEqual(payout["amount_minor"], survey.bounty_minor)
        self.assertEqual(self.world.ambient_events.civilian_watch.journal[CAPTAIN][lantern.ARC_ID].phase, "completed")
        self.assertTrue(self.world.trade.reconcile_ledger()["ok"])

    def test_survey_partial_settlement_then_pump_release(self):
        self.fresh()
        asyncio.run(self.recover())

        async def survey():
            async with self._journey() as (api, command, _, _, session):
                hail = await self.decode(api, None)
                outcome = await self.reply(api, hail, "survey")
                self.assertIn("tier-1 lab", outcome["outcome_note"])
                self.assertEqual((await self.journal(api))["status"], "partial")
                await api(SHIP_PATH + "/drydock/refit", loadout_id="survey_sensor_pod")
                await api(f"{ARC}/{lantern.ARC_ID}/start", ship_id=SHIP)
                hail = await self.hear(api, "LANTERN_RECORDER")
                await self.reply(api, hail, "survey")
                surveys = (await api(FLEET))["surveys"]
                sv, = (row for row in surveys if row["title"] == SURVEY_TITLE)
                survey_id = sv["survey_id"]
                crew_surveys = (await api(FLEET, token=self.crew_token))["surveys"]
                self.assertNotIn(survey_id, [row["survey_id"] for row in crew_surveys])
                self.assertEqual((await api(FLEET + "/action", action="accept_survey",
                                            survey_id=survey_id, token=self.crew_token, expect=404))["reason"],
                                 "unknown_survey")
                await api(FLEET + "/action", action="accept_survey", survey_id=survey_id)
                self.assertNotIn(lantern.PARTS_PROJECT, self.world.trade.station_project_states)
                await self.fly(lantern.TYCHO, api, None)
                await command("claim", seat="helm")
                await command("undock")
                denied = await api(FLEET + "/action", action="collect_sample", survey_id=survey_id, expect=400)
                self.assertEqual(denied["reason"], "outside_survey_range")
                result = await api(SHIP_PATH + "/rendezvous", target_id=f"survey:{survey_id}", advance=True, session=session)
                self.assertTrue(result["reached"], result)
                await api(FLEET + "/action", action="collect_sample", survey_id=survey_id)
                receipt = await api(FLEET + "/action", action="transmit_data", survey_id=survey_id)
                self.assertEqual(receipt["settled_minor"], round(sv["bounty_minor"] * 0.65))
                self.assertEqual(receipt["survey"]["escrow_minor"], 0)
                self.assertEqual(receipt["survey"]["status"], "TRANSMITTED")
                await command("abort_assist")
                await self.fly(lantern.TYCHO, api, None)
                return survey_id

        survey_id = asyncio.run(survey())
        self.reopen()

        async def terms():
            async with self._journey() as (api, command, _, _, _):
                hail = await self.hear(api, "LANTERN_SURVEY_TERMS")
                self.assertIn("65% of the bounty", hail["text"])
                before = self.world.trade.available_stock_minor(lantern.TYCHO, "machine_parts_kg")
                receipt = await self.reply(api, hail, "release")
                self.assertTrue(receipt["ok"], receipt)
                self.assertEqual(await self.reply(api, hail, "release"), {**receipt, "replayed": True})
                self.assertEqual(before - self.world.trade.available_stock_minor(
                    lantern.TYCHO, "machine_parts_kg"), 60 * MINOR_PER_UNIT)
                duplicate = await api(FLEET + "/action", action="transmit_data", survey_id=survey_id, expect=409)
                self.assertEqual(duplicate["reason"], "survey_not_sampled:TRANSMITTED")
                await self.revisit(api, command, None, lantern.SURVEY_PROJECT,
                                   "refuel_main", 1.15, "LANTERN_SURVEY_RETURN")

        asyncio.run(terms())
        self.reopen()
        self.assertEqual(self.world.ambient_events.civilian_watch.journal[CAPTAIN][lantern.ARC_ID].phase, "completed")
        self.assertTrue(self.world.trade.reconcile_ledger()["ok"])

    def test_offline_expiry_keeps_recovery_resumable(self):
        self.fresh()

        async def start():
            async with self._journey() as (api, _, _, _, _):
                return await self.dispatch(api, None)

        hail = asyncio.run(start())
        self.reopen()
        self.advance(920)

        async def resume():
            async with self._journey() as (api, _, _, _, _):
                self.assertEqual((await self.journal(api))["status"], "expired")
                response = await api(SHIP_PATH + "/comms/reply", hail_id=hail["id"], choice_id="recover", expect=409)
                self.assertEqual(response["reason"], "hail_not_active:expired")
                await api(f"{ARC}/{lantern.ARC_ID}/start", ship_id=SHIP)
                card = await self.journal(api)
                self.assertEqual((card["beat"], card["status"], card["action"]), ("recorder", "awaiting_follow_up", "rescue"))

        asyncio.run(resume())

    def test_creator_rehearses_both_results_and_rejects_early_completion(self):
        for branch in ("parts", "survey"):
            code, data = dispatch_creator_api("POST", "/api/v2/creator/encounters/rehearse", {
                "template_id": lantern.ARC_ID, "choices": ["recover", branch, "release", "log"],
            })
            self.assertEqual(code, 200, data)
            self.assertEqual([beat["id"] for beat in data["preview"]["beats"]],
                             ["recovery", "recorder", f"{branch}_terms", f"{branch}_return"])
        stock = json.loads(CONTENT_PATH.read_text())
        template = deepcopy(next(row for row in stock["templates"] if row["id"] == lantern.ARC_ID))
        choice = template["beats"]["survey_terms"]["choices"][0]
        choice.pop("next")
        choice.pop("follow_up_s")
        choice.pop("action")
        choice["terminal"] = "completed"
        with self.assertRaisesRegex(ValueError, "only complete after a revisit"):
            validate_catalogue({"schema_version": 1, "templates": [template]})

    @unittest.skipUnless(os.environ.get("SOL_A2_CLIENT") == "native", "desktop Godot explicitly selected")
    def test_native_journal(self):
        self.fresh()

        async def open_native():
            async with self._journey() as (api, _, native, _, _):
                await native("journey", lantern.ARC_ID)
                await self.hear(api, "LANTERN_RECOVERY")

        asyncio.run(open_native())
