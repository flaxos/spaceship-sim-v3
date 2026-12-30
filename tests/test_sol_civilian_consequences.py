"""Living Sol A2 dispatch consequences through the authoritative jobs and SQLite."""
import asyncio
import os
from pathlib import Path
import tempfile
import unittest

from flight_lab.universe.ceres_world import create_ceres_universe, open_ceres_universe
from flight_lab.universe.clock import NS_PER_SECOND
from tests.test_ls02_freight_economy_and_career_depth import _make_gateway, _move_and_dock
from tests.test_pu31_interactive_comms_and_blackbox import _spawn_wreck_near

from tools.sol_first_hour_trace import answer_chrome, answer_native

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

    def accept_and_reopen(self, hail_id, choice, expected):
        self.reopen()
        client = os.environ.get("SOL_A2_CLIENT")
        if client:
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
            receipt = self.reply(hail_id, choice, command_id="civilian-dispatch")
            self.assertTrue(receipt["ok"], receipt)
            self.assertIn(expected, receipt["outcome_note"])
            self.reopen()
            self.assertEqual(self.reply(hail_id, choice, command_id="civilian-dispatch"), {**receipt, "replayed": True})
        self.assertIn(expected, self.world.get_story_arcs(SHIP, account_id=CAPTAIN)["civilian_contacts"][0])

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
        def accept():
            survey = next(s for s in self.world.get_ship_fleet_ops(SHIP)["surveys"]
                          if s["code"] == "SCI-CERES-PLUME" and s["status"] == "OFFERED")
            return action("accept_survey", survey["survey_id"])["survey"]

        def action(name, sid):
            result = self.world.ship_fleet_ops_action(
                SHIP, principal_id=CAPTAIN, payload={"action": name, "survey_id": sid})
            self.assertTrue(result["ok"], result)
            return result

        survey = accept()
        now = self.world.runtime.clock.sim_time_ns
        _, pos, vel = self.world.mining.get_deposit_state_bci(survey["target_deposit_id"], now)
        node = self.world.scheduler.nodes[SHIP]
        node.fidelity, node.docked_station_id, node.docked_berth_id = "COAST_NUMERIC", None, None
        node.position_m, node.velocity_mps = pos, vel
        action("collect_sample", survey["survey_id"])
        _move_and_dock(self.world, SHIP, LOW)
        paid = action("deliver_sample", survey["survey_id"])
        self.assertEqual(paid["settled_minor"], survey["bounty_minor"])
        hail_id = self.offer("SURVEY_ARCHIVE_COPY")
        self.accept_and_reopen(hail_id, "archive", "20% more sampling range")
        calibrated = accept()
        self.assertAlmostEqual(calibrated["survey_range_m"], survey["survey_range_m"] * 1.2)
        self.assertEqual(calibrated["bounty_minor"], survey["bounty_minor"])
        self.assertTrue(self.world.trade.reconcile_ledger()["ok"])

        self.advance(1800)
        result = self.world.trigger_sector_crisis(kind="BELT_MINERAL_RUSH", station_id=LOW)
        self.assertTrue(result["ok"], result)
        bulletin = self.offer("ARCHIVE_RUSH_DISPATCH")
        reply = self.reply(bulletin, "read")
        self.assertIn(result["crisis"]["target_entity_id"], reply["outcome_note"])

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
