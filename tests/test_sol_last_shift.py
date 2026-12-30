"""The Last Shift through approved flight, Comms, public trade and SQLite recovery."""
import asyncio
from copy import deepcopy
import json
import math
import os
from pathlib import Path
import tempfile
import unittest

from flight_lab.creation.studio_server import dispatch_creator_api
from flight_lab.universe import last_shift
from flight_lab.universe.ceres_world import create_sol_universe
from flight_lab.universe.civilian_encounters import CONTENT_PATH, validate_catalogue
from flight_lab.universe.clock import NS_PER_SECOND
from tests import test_sol_civilian_consequences as checks

SHIP, CAPTAIN, LOW, HIGH = checks.SHIP, checks.CAPTAIN, checks.LOW, checks.HIGH
SHIP_PATH = f"/api/v2/ships/{SHIP}"
ARC = "/api/v2/story-arcs"
ICE = "ctr_ceres_water_01"


class LastShiftTests(unittest.TestCase):
    _journey = checks.CivilianConsequencesTests._journey
    advance = checks.CivilianConsequencesTests.advance
    reopen = checks.CivilianConsequencesTests.reopen
    start = checks.CivilianConsequencesTests.start

    def fresh(self, npc_count=0):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / "last-shift.db"
        self.world, creds = create_sol_universe(self.db, seed=2026, npc_count=npc_count)
        self.token = creds["accounts"]["captain"]["token"]
        self.crew_token = creds["accounts"]["crew"]["token"]
        self.addCleanup(lambda: self.world.close(clean_shutdown=True))
        self.start()

    async def _fly_yard(self, destination, api, native, browser):
        if browser:
            await browser.evaluate("document.getElementById('puDeckAllBtn').click()")
            await browser.button("FULL ROUTE PLANNER", "#puModePlannerBtn")
        try:
            await checks.CivilianConsequencesTests._fly_yard(self, destination, api, native, browser)
        except AssertionError as exc:
            if browser:
                trace = await browser.evaluate("""({
                    status: document.getElementById('puAdminMsg').textContent,
                    destination: document.getElementById('puDestSelect').value,
                    approval: document.getElementById('puApproveBtn').disabled,
                })""")
                self.fail(f"{exc} {trace}")
            raise

    async def journal(self, api):
        return (await api(f"{ARC}?ship_id={SHIP}"))["journey"]

    async def hear(self, api, kind):
        for _ in range(6):
            await api(SHIP_PATH + "/state")
            self.advance(65)
            self.advance(2)
            hail = (await api(SHIP_PATH + "/comms"))["active_hail"]
            if hail and hail["encounter_kind"] == kind:
                return hail
        self.fail(f"Missing {kind}: {hail}; journal={await self.journal(api)}; "
                  f"watch={self.world.ambient_events.civilian_watch.reasons}")

    async def reply(self, api, hail, choice, *, browser=None, native=None, note=None):
        if browser:
            await browser.button("Open Comms", "#puJourneyCard button")
            number, label = next((i, row["label"]) for i, row in enumerate(hail["choices"], 1)
                                 if row["id"] == choice)
            await browser.button(f"[{number}] {label}", f"#puHailChoices [data-choice-id={choice}]")
            await browser.text("#puHailHistoryLog", note)
            await browser.evaluate("document.getElementById('puDeckAllBtn').click()")
            return
        if native:
            await native("reply", hail["id"], choice=choice, note=note)
            return
        return await api(SHIP_PATH + "/comms/reply", hail_id=hail["id"], choice_id=choice,
                         command_id=f"last-shift-{hail['id']}")

    async def trade(self, api, browser, action, contract_id, *, native=None):
        if native:
            await native(action, contract_id)
            return
        if not browser:
            if action == "accept":
                await api(f"/api/v2/contracts/{contract_id}/accept", ship_id=SHIP)
            else:
                await api(SHIP_PATH + "/trade", action=action, contract_id=contract_id)
            return
        await browser.button("FULL MARKET & FREIGHT", "#puModeMarketBtn")
        await browser.evaluate("document.getElementById('puDeckIndustryBtn').click()")
        await browser.wait(
            f"Array.from(document.getElementById('puContractSelect').options).some(o => o.value === {json.dumps(contract_id)})",
            f"{contract_id} on the freight board",
        )
        await browser.evaluate(f"""(() => {{
            const select = document.getElementById('puContractSelect');
            select.value = {json.dumps(contract_id)};
            select.dispatchEvent(new Event('change'));
        }})()""")
        label = {"accept": "ACCEPT", "load_contract": "LOAD", "deliver_contract": "DELIVER"}[action]
        await browser.button(label, f"#puCtr{label.title()}Btn")
        if action == "accept":
            await browser.text("#puAdminMsg", "ACCEPTED")
        else:
            await browser.text("#puAdminMsg", f"TRADE {action.upper()} ACCEPTED")
        await browser.evaluate("document.getElementById('puDeckAllBtn').click()")

    async def open_dispatch(self, api, browser, *, native=None):
        if browser:
            await browser.button("Open Mara’s dispatch", "#puJourneyCard button")
            await browser.text("#puJourneyCard", "Answer in Comms")
        elif native:
            await native("journey", last_shift.ARC_ID)
        else:
            await api(f"{ARC}/{last_shift.ARC_ID}/start", ship_id=SHIP)
        self.assertEqual((await self.journal(api))["beat"], "distress")
        self.assertIsNone((await api(f"{ARC}?ship_id={SHIP}", token=self.crew_token))["journey"])
        return await self.hear(api, "LAST_SHIFT_DISTRESS")

    async def recover(self, api, command, native, browser, session):
        wreck = self.world.runtime.registry.get(last_shift.WRECK_ID)
        node = self.world.scheduler.nodes[SHIP]
        initial_range = math.dist(node.position_m, wreck.manifest["position_m"])
        self.assertGreater(initial_range, 17_000)
        if browser:
            await browser.button("SPLIT BRIDGE", "#puModeSplitBtn")
            await browser.button("CLAIM HELM SEAT", "#puClaimHelmBtn")
            await browser.button("CLAIM OPS", "#puClaimOpsBtn")
            await browser.button("UNDOCK", "#puUndockBtn")
            await browser.text("#puDockPill", "IN ORBIT")
            await browser.button("Open Sector Events", "#puJourneyCard button")
            await browser.text("#puCrisesActiveList", "Finch")
            await browser.wait("""Array.from(document.querySelectorAll("#puCrisesActiveList button"))
                .some(b => b.textContent === 'FLY TO SITE' && b.getClientRects().length && !b.disabled)""",
                "enabled Finch rendezvous button")
            # Keep its synchronous simulation advance out of the CDP mouse acknowledgment.
            await browser.evaluate("""(() => {
                const fly = Array.from(document.querySelectorAll("#puCrisesActiveList button"))
                    .find(b => b.textContent === 'FLY TO SITE');
                setTimeout(() => fly.click(), 300);
                return true;
            })()""")
            await asyncio.sleep(1.0)
            await browser.wait(f"document.getElementById('puAdminMsg').textContent.includes('ON_STATION -> {wreck.entity_id}')",
                               "rendezvous at Finch", timeout=30)
            await browser.evaluate("document.getElementById('puDeckCombatBtn').click()")
            await browser.button("SALVAGE READY (1) [T]", "#puSalvageWreckBtn")
            await browser.text("#puAdminMsg", "salvage_recovered")
            await browser.button("ABORT ASSIST", "#puAssistAbortBtn")
        elif native:
            await native("undock", "")
            await native("rescue", wreck.entity_id)
        else:
            await command("claim", seat="helm")
            await command("claim", seat="ops")
            await command("undock")
            visit = await api(SHIP_PATH + "/rendezvous", target_id=wreck.entity_id, advance=True, session=session)
            self.assertTrue(visit["reached"], visit)
            await command("salvage_wreck", wreck_id=wreck.entity_id)
            await command("abort_assist")
        self.assertLessEqual(math.dist(node.position_m, wreck.manifest["position_m"]), 120)
        self.assertLessEqual(math.dist(node.velocity_mps, wreck.manifest["velocity_mps"]), 2)
        if os.environ.get("SOL_A2_JOURNEY_EVIDENCE"):
            print(f"Finch approach {initial_range:.1f} m to {math.dist(node.position_m, wreck.manifest['position_m']):.1f} m")
        await self._fly_yard(LOW, api, native, browser)

    def test_rescue_and_ice_then_commission_and_return(self):
        self.fresh()
        box_id = f"bbox_{last_shift.WRECK_ID}"

        async def dispatch_and_recover():
            async with self._journey("last-shift-distress") as (api, command, native, browser, session):
                await self.trade(api, browser, "accept", ICE, native=native)
                await self.trade(api, browser, "load_contract", ICE, native=native)
                self.advance(150)
                ice = self.world.trade.contracts[ICE]
                self.assertEqual(ice.loaded_minor, ice.quantity_minor)
                hail = await self.open_dispatch(api, browser, native=native)
                await self.reply(api, hail, "assist", browser=browser, native=native, note="Use FLY TO SITE")
                await self.recover(api, command, native, browser, session)

        async def decode_and_deliver():
            async with self._journey("last-shift-yard") as (api, _, native, browser, _):
                self.assertEqual((await self.journal(api))["beat"], "recorder")
                self.assertFalse(self.world.comms.black_boxes[box_id].decoded)
                old_rate = self.world.trade.station_services(HIGH)["service_rates"]["cargo_kg_s"]
                if browser:
                    await browser.button("COMBAT & OPS", "#puDeckCombatBtn")
                    await browser.evaluate("document.getElementById('puCommsDeckDetails').open = true")
                    await browser.button("DECODE (+2 REP)", f"#puBlackBoxList [data-decode-box-id='{box_id}']")
                    await browser.text("#puAdminMsg", "BLACK BOX DECODED")
                elif native:
                    await native("decode", box_id)
                else:
                    await api(SHIP_PATH + "/comms/blackbox-decode", box_id=box_id)
                result = await api(SHIP_PATH + "/comms/blackbox-decode", box_id=box_id, expect=409)
                self.assertEqual(result["reason"], "already_decoded")
                self.assertEqual(self.world.trade.station_services(HIGH)["service_rates"]["cargo_kg_s"], old_rate)
                project = self.world.trade.station_project_states[last_shift.PROJECT_ID]
                cid = project["contract_id"]
                self.assertEqual(project["source_ref"], box_id)
                hail = await self.hear(api, "LAST_SHIFT_RECORDER")
                await self.reply(api, hail, "carry", browser=browser, native=native, note="Accept and load")
                part_before = self.world.trade.inventory[(LOW, "machine_parts_kg")].quantity_minor
                await self.trade(api, browser, "accept", cid, native=native)
                await self.trade(api, browser, "load_contract", cid, native=native)
                self.advance(15)
                freight = self.world.trade.contracts[cid]
                self.assertEqual(part_before - self.world.trade.inventory[(LOW, "machine_parts_kg")].quantity_minor,
                                 freight.quantity_minor)
                self.assertEqual(freight.loaded_minor, freight.quantity_minor)
                await self._fly_yard(HIGH, api, native, browser)
                await self.trade(api, browser, "deliver_contract", cid, native=native)
                self.advance(30)
                self.assertEqual(project["status"], "COMMISSIONING")
                self.assertEqual(project["materials_consumed_minor"], {"machine_parts_kg": freight.quantity_minor})
                await self.trade(api, browser, "deliver_contract", ICE, native=native)
                self.advance(150)
                # The existing gantry can also be built by the economy. Measure this project's rate separately.
                self.assertNotIn(last_shift.PROJECT_ID, self.world.trade.commissioned_station_projects)
                before_release = self.world.trade.station_services(HIGH)["service_rates"]["cargo_kg_s"]
                self.advance(900)
                after_release = self.world.trade.station_services(HIGH)["service_rates"]["cargo_kg_s"]
                self.assertAlmostEqual(after_release, before_release * 1.25)
                hail = await self.hear(api, "LAST_SHIFT_YARD")
                await self.reply(api, hail, "revisit", browser=browser, native=native, note="hard latch here on a later visit")
                self.assertFalse((await self.journal(api))["revisit_recognized"])
                return cid

        async def revisit():
            async with self._journey("last-shift-return") as (api, _, native, browser, _):
                self.assertEqual((await self.journal(api))["beat"], "revisit")
                await self._fly_yard(LOW, api, native, browser)
                # A regular optional watch can be on frequency after this unrelated arrival.
                self.advance(3700)
                await self._fly_yard(HIGH, api, native, browser)
                hail = await self.hear(api, "LAST_SHIFT_RETURN")
                self.assertIn("I remember your call about Finch", hail["text"])
                await self.reply(api, hail, "log", browser=browser, native=native, note="Return logged")
                if browser:
                    await browser.text("#puJourneyCard", "Return logged")
                self.assertEqual((await self.journal(api))["status"], "completed")

        asyncio.run(dispatch_and_recover())
        self.reopen()
        cid = asyncio.run(decode_and_deliver())
        self.reopen()
        asyncio.run(revisit())
        self.reopen()
        async def reject_duplicate_deliveries():
            async with self._journey() as (api, _, _, _, _):
                self.assertEqual([choice["id"] for choice in (await self.journal(api))["choices"]],
                                 ["assist", "carry", "revisit", "log"])
                for contract_id in (cid, ICE):
                    response = await api(SHIP_PATH + "/trade", action="deliver_contract", contract_id=contract_id,
                                         expect=400)
                    self.assertEqual(response["reason"], "contract_status_blocks_trade:COMPLETED")

        asyncio.run(reject_duplicate_deliveries())
        case, = (row for row in self.world.crises.history if row.target_entity_id == last_shift.WRECK_ID)
        self.assertEqual(case.status, "RESOLVED")
        for reason in (f"crisis_resolved:{case.crisis_id}", f"contract_payout:{cid}", f"contract_payout:{ICE}"):
            self.assertEqual(sum(row["reason"] == reason for row in self.world.trade.money_ledger), 1, reason)
        self.assertTrue(self.world.trade.reconcile_ledger()["ok"])

    def test_relay_and_reply_replay_after_reconnect(self):
        self.fresh(npc_count=2)

        async def take_relay():
            async with self._journey() as (api, _, _, _, _):
                started = await api(f"{ARC}/{last_shift.ARC_ID}/start", ship_id=SHIP)
                self.assertTrue(started["ok"])
                # This is the first clock step, before the NPC fleet's periodic dispatch.
                self.advance(0.25)
                hail = (await api(SHIP_PATH + "/comms"))["active_hail"]
                case = last_shift.case_for(self.world)
                before = case.deadline_ns
                response = await self.reply(api, hail, "relay")
                self.assertIn("took the relay", response["outcome_note"])
                self.assertEqual(case.deadline_ns, before + 4 * 3600 * NS_PER_SECOND)
                return hail, response, case.deadline_ns

        hail, response, deadline = asyncio.run(take_relay())
        self.reopen()

        async def replay():
            async with self._journey() as (api, _, _, _, _):
                self.assertEqual(await self.reply(api, hail, "relay"), {**response, "replayed": True})
                case = last_shift.case_for(self.world)
                self.assertEqual(case.deadline_ns, deadline)
                self.assertIn(case.metadata["relay_ship_id"], self.world.logistics.npc_ships)
                self.assertEqual((await self.journal(api))["beat"], "recorder")
                self.assertNotIn(last_shift.PROJECT_ID, self.world.trade.station_project_states)

        asyncio.run(replay())

    def test_ordinary_freight_branch(self):
        self.fresh()

        async def fly_freight():
            async with self._journey() as (api, _, native, browser, _):
                await self.trade(api, browser, "accept", ICE)
                await self.trade(api, browser, "load_contract", ICE)
                self.advance(150)
                hail = await self.open_dispatch(api, browser)
                await self.reply(api, hail, "freight")
                self.assertEqual((await self.journal(api))["status"], "partial")
                await self._fly_yard(HIGH, api, native, browser)
                await self.trade(api, browser, "deliver_contract", ICE)
                self.advance(150)
                self.assertEqual(self.world.trade.contracts[ICE].status, "COMPLETED")
                self.assertIsNotNone(last_shift.case_for(self.world))
                self.assertNotIn(last_shift.PROJECT_ID, self.world.trade.station_project_states)

        asyncio.run(fly_freight())
        self.reopen()
        self.assertTrue(self.world.trade.reconcile_ledger()["ok"])

    def test_decline_and_offline_expiry_leave_public_rescue_open(self):
        for outcome in ("decline", "expired"):
            with self.subTest(outcome=outcome):
                with tempfile.TemporaryDirectory() as folder:
                    self.db = Path(folder) / "branches.db"
                    self.world, creds = create_sol_universe(self.db, seed=2026, npc_count=0)
                    self.token = creds["accounts"]["captain"]["token"]
                    self.crew_token = creds["accounts"]["crew"]["token"]
                    self.start()

                    async def pick():
                        async with self._journey() as (api, _, _, _, _):
                            hail = await self.open_dispatch(api, None)
                            if outcome == "decline":
                                await self.reply(api, hail, outcome)
                            return last_shift.case_for(self.world).deadline_ns

                    try:
                        deadline = asyncio.run(pick())
                        self.reopen()
                        if outcome == "expired":
                            self.advance(950)

                        async def verify():
                            async with self._journey() as (api, _, _, _, _):
                                self.assertEqual((await self.journal(api))["status"],
                                                 "declined" if outcome == "decline" else "expired")
                                case = last_shift.case_for(self.world)
                                self.assertEqual(case.deadline_ns, deadline)
                                self.assertEqual(case.progress_kg, 0)
                                self.assertEqual(self.world.trade.contracts[ICE].status, "OFFERED")
                                resumed = await api(f"{ARC}/{last_shift.ARC_ID}/start", ship_id=SHIP)
                                self.assertEqual(resumed["journey"]["beat"], "recorder")
                                self.assertEqual(resumed["journey"]["status"], "awaiting_follow_up")
                                self.assertEqual(case.deadline_ns, deadline)

                        asyncio.run(verify())
                    finally:
                        self.world.close()

    @unittest.skipUnless(os.environ.get("SOL_A2_CLIENT") == "native", "requires desktop Godot")
    def test_desktop_native_opens_the_journal(self):
        self.fresh()

        async def start_from_native():
            async with self._journey() as (api, _, native, _, _):
                await native("journey", last_shift.ARC_ID)
                self.assertEqual((await self.journal(api))["beat"], "distress")
                self.assertIsNotNone(last_shift.case_for(self.world))

        asyncio.run(start_from_native())

    def test_creator_rehearses_transitions_and_rejects_skipping_custody(self):
        path = "/api/v2/creator/encounters/rehearse"
        for choice in ("assist", "relay"):
            status, payload = dispatch_creator_api("POST", path, {
                "template_id": last_shift.ARC_ID, "choices": [choice, "carry", "revisit", "log"],
            })
            self.assertEqual(status, 200, payload)
            self.assertEqual([row["id"] for row in payload["preview"]["beats"]],
                             ["distress", "recorder", "commissioning", "revisit"])
        stock = json.loads(CONTENT_PATH.read_text())
        authored = deepcopy(next(row for row in stock["templates"] if row["id"] == last_shift.ARC_ID))
        authored["id"] = "depot_drill"
        self.assertIn(("depot_drill", 1), validate_catalogue({"schema_version": 1, "templates": [authored]}))
        authored["beats"]["distress"]["choices"][0]["next"] = "commissioning"
        with self.assertRaisesRegex(ValueError, "advance the journey evidence"):
            validate_catalogue({"schema_version": 1, "templates": [authored]})
