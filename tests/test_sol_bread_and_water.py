"""Bread and Water with a Saturn-start disposable full-Sol save."""

import asyncio
from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from flight_lab.creation.studio_server import dispatch_creator_api
from flight_lab.universe import bread_and_water as bread, ceres_world
from flight_lab.universe.civilian_encounters import CONTENT_PATH, current_templates, validate_catalogue
from flight_lab.universe.clock import NS_PER_SECOND
from flight_lab.universe.trade import MINOR_PER_UNIT
from tests import test_sol_last_shift as harness
from tests import test_sol_quiet_lantern as flight_harness

SHIP, CAPTAIN, SHIP_PATH, ARC = harness.SHIP, harness.CAPTAIN, harness.SHIP_PATH, harness.ARC
CARD = f'#puJourneyCard [data-journey-id="{bread.ARC_ID}"]'


class BreadAndWaterTests(unittest.TestCase):
    _journey = harness.LastShiftTests._journey
    advance = harness.LastShiftTests.advance
    reopen = harness.LastShiftTests.reopen
    start = harness.LastShiftTests.start
    hear = harness.LastShiftTests.hear
    reply = harness.LastShiftTests.reply
    trade = harness.LastShiftTests.trade
    cast_off = flight_harness.QuietLanternTests.cast_off

    def fresh(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / "bread.sqlite"
        station = ceres_world._resolve_starter_station_and_berth
        with patch.object(ceres_world, "_resolve_starter_station_and_berth",
                          side_effect=lambda catalogue, **_: station(catalogue, preferred_station_id=bread.SOURCE)):
            self.world, credentials = ceres_world.create_sol_universe(self.db, seed=2026, starter_drive="epstein_torch")
        self.token = credentials["accounts"]["captain"]["token"]
        self.crew_token = credentials["accounts"]["crew"]["token"]
        self.addCleanup(lambda: self.world.close(clean_shutdown=True))
        self.start()
        self.world.crises.enabled = False
        self.world.logistics.enable_economy()

    async def journal(self, api):
        result = await api(f"{ARC}?ship_id={SHIP}")
        return next(row for row in result["journeys"] if row["arc_id"] == bread.ARC_ID)

    async def dispatch(self, api, browser, *, resume=False, native=None):
        if browser:
            await browser.button("Resume journey" if resume else bread.START_LABEL, CARD + " button")
        elif native:
            await native("resume" if resume else "journey", bread.ARC_ID)
        else:
            await api(f"{ARC}/{bread.ARC_ID}/start", ship_id=SHIP)
        return await self.hear(api, "BREAD_WATER_DISPATCH")

    async def fly(self, destination, api, browser, *, native=None):
        await flight_harness.QuietLanternTests.fly(self, destination, api, browser,
                                                  crossing_fuel_floor_kg=0, native=native)

    async def passengers(self, api, browser, action, manifest_id, *, native=None):
        if native:
            await native("pax_" + action, manifest_id)
            return
        if not browser:
            return await api(SHIP_PATH + "/passengers/action", action=action, manifest_id=manifest_id)
        await browser.evaluate("""document.getElementById('puDeckAllBtn').click();
            document.getElementById('puPassengersDetails').open = true;""")
        section = "#puPaxServicesList" if action == "accept" else "#puPaxBoardedList"
        await browser.text(section, "Enceladus Waterworks Crew Rotation")
        target = json.dumps(action.upper())
        await browser.wait(f"""(() => {{
            const row = [...document.querySelector({json.dumps(section)}).children]
                .find(item => item.textContent.includes("Enceladus Waterworks Crew Rotation"));
            const button = [...(row?.querySelectorAll("button") ?? [])]
                .find(b => b.textContent === {target} && !b.disabled);
            if (!button) return false;
            button.click();
            return true;
        }})()""", f"Enceladus passenger {action} control")
        feedback = {"accept": "PASSENGER SERVICE ACCEPTED", "board": "PASSENGERS BOARDED",
                    "disembark": "PASSENGERS DISEMBARKED"}
        try:
            await browser.text("#puAdminMsg", feedback[action])
        except AssertionError as exc:
            status = await browser.evaluate("document.getElementById('puAdminMsg').textContent")
            self.fail(f"{exc} Status: {status}")

    def test_personal_freight_passengers_and_second_latch(self):
        self.fresh()
        field = (bread.PORT, bread.COMMODITY)
        initial_price = self.world.trade.unit_price_minor(*field)

        async def outbound():
            async with self._journey("bread-outbound") as (api, _, native, browser, _):
                hail = await self.dispatch(api, browser, native=native)
                await self.reply(api, hail, "carry", browser=browser, native=native, note="Emergency Filter Shipment")
                self.assertEqual((await api(f"{ARC}?ship_id={SHIP}", token=self.crew_token))["journeys"], [])
                order, = (c for c in self.world.trade.contracts.values() if c.title == bread.ORDER_TITLE)
                before = self.world.trade.inventory[(bread.SOURCE, bread.COMMODITY)].quantity_minor
                await self.trade(api, browser, "accept", order.contract_id, native=native)
                await self.trade(api, browser, "load_contract", order.contract_id, native=native)
                self.advance(15)
                self.assertEqual(before - self.world.trade.inventory[(bread.SOURCE, bread.COMMODITY)].quantity_minor,
                                 60 * MINOR_PER_UNIT)
                manifest, = (m for m in self.world.passengers.manifests.values()
                             if m.service_code == "SATURN-FILTER-CREW")
                node = self.world.scheduler.nodes[SHIP]
                mass_before = node.engineering.total_mass_kg
                await self.passengers(api, browser, "accept", manifest.manifest_id, native=native)
                await self.passengers(api, browser, "board", manifest.manifest_id, native=native)
                self.assertAlmostEqual(node.engineering.total_mass_kg - mass_before, 285.0)
                await self.fly(bread.PORT, api, browser, native=native)
                self.assertEqual(bread.batch_count(self.world), 0)
                await self.passengers(api, browser, "disembark", manifest.manifest_id, native=native)
                self.assertEqual(node.engineering.passenger_mass_kg, 0)
                await self.trade(api, browser, "deliver_contract", order.contract_id, native=native)
                self.advance(20)
                self.assertEqual(self.world.trade.inventory[field].quantity_minor, 60 * MINOR_PER_UNIT)
                self.assertEqual(bread.case_for(self.world).status, "RESOLVED")
                self.assertLess(self.world.trade.unit_price_minor(*field), initial_price)
                self.assertFalse((await self.journal(api))["revisit_recognized"])
                self.advance(8 * 3600)
                self.assertGreater(bread.batch_count(self.world), 0)
                return order.contract_id, manifest.manifest_id

        order_id, manifest_id = asyncio.run(outbound())
        self.reopen()

        async def log_return():
            async with self._journey("bread-return") as (api, command, native, browser, _):
                hail = await self.hear(api, "BREAD_WATER_INTAKE")
                await self.reply(api, hail, "decline", browser=browser, native=native, note="Resume at Enceladus")
                if browser:
                    await browser.button("Resume journey", CARD + " button")
                elif native:
                    await native("resume", bread.ARC_ID)
                else:
                    await api(f"{ARC}/{bread.ARC_ID}/start", ship_id=SHIP)
                hail = await self.hear(api, "BREAD_WATER_INTAKE")
                await self.reply(api, hail, "file", browser=browser, native=native, note="processed new water")
                self.assertFalse((await self.journal(api))["revisit_recognized"])
                follow = self.world.trade.contracts[bread.case_for(self.world).metadata["water_order_id"]]
                self.assertEqual(follow.title, bread.FOLLOW_UP)
                self.assertEqual(follow.quantity_minor, 28 * MINOR_PER_UNIT)
                await self.cast_off(command, browser, native=native)
                await self.fly(bread.PORT, api, browser, native=native)
                hail = await self.hear(api, "BREAD_WATER_RETURN")
                await self.reply(api, hail, "log", browser=browser, native=native, note="processed new water")
                self.assertEqual((await self.journal(api))["status"], "completed")
                return_price = self.world.trade.unit_price_minor(*field)
                self.assertLess(return_price, initial_price)
                if os.environ.get("SOL_A2_JOURNEY_EVIDENCE"):
                    print(f"Enceladus spares ask {initial_price / 100:.2f} → {return_price / 100:.2f} Cr/kg on return")
                denied = await api(SHIP_PATH + "/trade", action="deliver_contract", contract_id=order_id, expect=400)
                self.assertEqual(denied["reason"], "contract_status_blocks_trade:COMPLETED")

        asyncio.run(log_return())
        self.reopen()
        case = bread.case_for(self.world)
        self.assertEqual(case.contributions_by_account, {CAPTAIN: 60.0})
        receipt, = (row for row in self.world.trade.custody_receipts.values()
                    if row.get("contract_id") == order_id)
        self.assertEqual((receipt["delivered_minor"], receipt["payout_minor"]), (60 * MINOR_PER_UNIT, 240_000))
        manifest = self.world.passengers.manifests[manifest_id]
        fare_ref = f"pax_payout:{self.world.trade.universe_id}:{manifest_id}"
        fare, = (row for row in self.world.trade.money_ledger if row["settlement_ref"] == fare_ref)
        self.assertEqual(fare["amount_minor"], manifest.settled_minor)
        self.assertGreater(manifest.settled_minor, 0)
        self.assertEqual(manifest.escrow_minor, 0)
        self.assertEqual(sum(c.title == bread.FOLLOW_UP for c in self.world.trade.contracts.values()), 1)
        self.assertEqual(self.world.ambient_events.civilian_watch.journal[CAPTAIN][bread.ARC_ID].phase, "completed")
        self.assertTrue(self.world.trade.reconcile_ledger()["ok"])

    def test_company_charter_and_npc_share_public_intake(self):
        self.fresh()
        carrier = "filter_runner"
        self.assertTrue(self.world.spawn_player_ship(
            ship_id=carrier, hull_id="lab_courier", drive_profile="epstein_torch",
            station_id=bread.SOURCE,
        )["ok"])

        async def assign():
            async with self._journey() as (api, _, _, _, _):
                hail = await self.dispatch(api, None)
                await self.reply(api, hail, "charter")
                case = bread.case_for(self.world)
                await api("/api/v2/companies", name="Saturn Crew and Cargo", ship_ids=[carrier])
                result = await api(f"/api/v2/ships/{carrier}/charter", action="start", mode="SPOT_TRADE",
                                   source_station_id=bread.SOURCE, dest_station_id=bread.PORT,
                                   commodity_id=bread.COMMODITY, amount_kg=20, max_runs=1)
                self.assertEqual(result["charter"]["status"], "ACTIVE", result)
                self.assertEqual(case.progress_kg, 0)

        asyncio.run(assign())
        self.reopen()
        for _ in range(30):
            charter = self.world.charters.charters[carrier]
            if charter.status != "ACTIVE":
                break
            self.advance(3600)
        self.assertEqual(charter.status, "COMPLETED", charter.to_dict())
        self.assertEqual(charter.total_moved_kg, 20)
        self.assertEqual(bread.case_for(self.world).contributions_by_account, {CAPTAIN: 20})
        self.assertIsNotNone(self.world.companies.company_for_ship(carrier))
        freighter = self.world.logistics._spawn_npc_vessel(
            ship_id="npc_relieftest_01", home_station_id=bread.SOURCE, ship_class="REGIONAL_FREIGHTER",
            faction="SATURN_SYNDICATE", epoch_ns=self.world.runtime.clock.sim_time_ns, from_treasury=True,
        )
        self.assertIsNotNone(freighter)
        for _ in range(72):
            if bread.case_for(self.world).status == "RESOLVED":
                break
            self.advance(3600)
        case = bread.case_for(self.world)
        self.assertEqual(case.status, "RESOLVED", freighter.to_dict())
        self.assertGreaterEqual(case.contributions_by_account[freighter.principal_id], 40)
        self.assertEqual(case.reward_minor, 0)
        self.reopen()

        async def inspect_and_return():
            async with self._journey() as (api, command, _, _, _):
                self.assertEqual((await self.journal(api))["choices"][-1]["id"], "charter")
                await self.fly(bread.PORT, api, None)
                hail = await self.hear(api, "BREAD_WATER_INTAKE")
                await self.reply(api, hail, "file")
                await self.cast_off(command, None)
                await self.fly(bread.PORT, api, None)
                hail = await self.hear(api, "BREAD_WATER_RETURN")
                await self.reply(api, hail, "log")
                self.assertEqual((await self.journal(api))["status"], "completed")

        asyncio.run(inspect_and_return())
        self.assertTrue(self.world.trade.reconcile_ledger()["ok"])

    def test_offline_hail_and_public_expiry_can_be_logged(self):
        self.fresh()

        async def open_hail():
            async with self._journey() as (api, _, _, _, _):
                await self.dispatch(api, None)

        asyncio.run(open_hail())
        deadline = bread.case_for(self.world).deadline_ns
        self.world.logistics.enable_economy(False)
        self.advance(1900)
        self.reopen()

        async def decline_then_resume():
            async with self._journey() as (api, _, _, _, _):
                self.assertEqual((await self.journal(api))["status"], "expired")
                hail = await self.dispatch(api, None, resume=True)
                await self.reply(api, hail, "decline")
                self.assertEqual((await self.journal(api))["status"], "declined")
                hail = await self.dispatch(api, None, resume=True)
                await self.reply(api, hail, "carry")

        asyncio.run(decline_then_resume())
        clock = self.world.runtime.clock
        self.advance((deadline - clock.sim_time_ns) / NS_PER_SECOND + 30)

        async def close_expired_report():
            async with self._journey() as (api, command, _, _, _):
                self.assertEqual(bread.case_for(self.world).status, "EXPIRED")
                await self.fly(bread.PORT, api, None)
                hail = await self.hear(api, "BREAD_WATER_INTAKE")
                self.assertIn("window closed with 0 kg received", hail["text"])
                await self.reply(api, hail, "file")
                self.assertNotIn("water_order_id", bread.case_for(self.world).metadata)
                await self.cast_off(command, None)
                await self.fly(bread.PORT, api, None)
                hail = await self.hear(api, "BREAD_WATER_RETURN")
                self.assertIn("no new potable-water batch", hail["text"])
                await self.reply(api, hail, "log")
                self.assertEqual((await self.journal(api))["status"], "completed")

        asyncio.run(close_expired_report())

    @unittest.skipUnless(os.environ.get("SOL_A2_CLIENT") == "native", "desktop Godot explicitly selected")
    def test_native_journal(self):
        self.fresh()

        async def run():
            async with self._journey() as (api, _, native, _, _):
                await native("journey", bread.ARC_ID)
                await self.hear(api, "BREAD_WATER_DISPATCH")

        asyncio.run(run())

    def test_creator_rehearses_both_routes_and_rejects_skipping_refinery(self):
        content = json.loads(CONTENT_PATH.read_text())
        self.assertGreaterEqual(len(current_templates(validate_catalogue(content))), 12)
        endpoint = "/api/v2/creator/encounters/rehearse"
        for branch in ("carry", "charter"):
            code, response = dispatch_creator_api("POST", endpoint, {
                "seed": 2026, "region": "saturn", "template_id": bread.ARC_ID,
                "choices": [branch, "file", "log"],
            })
            self.assertEqual(code, 200, response)
            result = response["preview"]
            self.assertEqual([b["id"] for b in result["beats"]], ["dispatch", "intake", "return"])
            self.assertEqual(result["beats"][-1]["state"], "completed")
        template = deepcopy(next(row for row in content["templates"] if row["id"] == bread.ARC_ID))
        template.update(id="test_moon_works_dispatch", title="Moon Works Relief Dispatch",
                        senders=["Sana · Moon Works Desk"])
        document = {"schema_version": 1, "templates": [template]}
        request = {"document": document, "region": "saturn", "template_id": template["id"],
                   "choices": ["charter", "file", "log"]}
        status, preview = dispatch_creator_api("POST", endpoint, request)
        self.assertEqual(status, 200, preview)
        self.assertEqual(preview["preview"]["sender"], "Sana · Moon Works Desk")
        template["beats"]["dispatch"]["choices"][0]["next"] = "return"
        status, error = dispatch_creator_api("POST", endpoint, request)
        self.assertEqual(status, 400, error)
        self.assertIn("advance the journey evidence", error["error"])
