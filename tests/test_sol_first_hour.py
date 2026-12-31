"""Regression proof for Ceres guide recommendations and freight recovery."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from flight_lab.creation.studio_server import dispatch_creator_api
from flight_lab.universe.clock import NS_PER_SECOND
from flight_lab.universe.ceres_world import create_ceres_universe, open_ceres_universe
from flight_lab.universe.civilian_encounters import (
    CONTENT_PATH, RATIONS_ID, dispatch_voice, rehearse, select_template, stock_catalogue, validate_catalogue,
)
from tools.sol_first_hour_trace import trace


class CeresReceivingWatchTests(unittest.IsolatedAsyncioTestCase):
    async def test_quiet_outbound_and_receiving_watch_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = await trace(Path(tmp) / "watch.db", "freight", 2026, watch="accept")
            replay = await trace(Path(tmp) / "replay.db", "freight", 2026, watch="accept")
        self.assertEqual(first["receiving_watch"], replay["receiving_watch"])
        self.assertIn("receiving log signed", first["receiving_watch"]["receipt"])

    def test_receiving_shift_varies_reproducibly_with_seed(self):
        def sender(seed):
            return dispatch_voice(stock_catalogue()[(RATIONS_ID, 1)], seed, "acc_captain", 1)

        shifts = [sender(seed) for seed in range(16)]
        self.assertEqual(shifts, [sender(seed) for seed in range(16)])
        self.assertEqual(len(set(shifts)), 2)


class PassengerDeskTraceTests(unittest.IsolatedAsyncioTestCase):
    async def test_rotation_hold_is_booked_on_the_real_return(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = await trace(Path(tmp) / "passenger.db", "passengers", 2026, roll_call=True)
        self.assertTrue(result["rotation_hold"].startswith("pax_ceres_rot_ret_"))
        trace_rows = {row["beat"]: row for row in result["trace"]}
        self.assertEqual(trace_rows["outbound_settled"]["paid_cr"], 850)
        self.assertAlmostEqual(trace_rows["return_settled"]["paid_cr"]
                               - trace_rows["arrived_ceres_low_depot"]["paid_cr"], 850)


class CivilianEncounterCatalogueTests(unittest.TestCase):
    def test_seeded_selection_is_order_independent_and_region_weighted(self):
        catalogue = stock_catalogue()
        candidates = [catalogue[(key, 1)] for key in ("recorder_case_note", "survey_archive_copy")]

        def choices(region, options):
            return [select_template(seed, "acc_captain", 1, region, options).id for seed in range(128)]

        belt = choices("belt", candidates)
        jovian = choices("jupiter", candidates)
        self.assertEqual(belt, choices("belt", candidates[::-1]))
        self.assertEqual(set(belt), set(jovian))
        self.assertGreater(belt.count("recorder_case_note"), jovian.count("recorder_case_note") + 40)
        self.assertIsNone(select_template(3, "acc_captain", 1, "neptune", candidates))

    def test_validator_and_isolated_creator_rehearsal(self):
        draft = json.loads(CONTENT_PATH.read_text())
        self.assertEqual(set(validate_catalogue(draft)), {
            ("archive_rush_dispatch", 1),
            ("belt_quiet_lantern", 1),
            ("ceres_last_shift", 1),
            ("ceres_rations_watch", 1),
            ("ganymede_cryo_manifest", 1),
            ("recorder_case_note", 1),
            ("recorder_case_note", 2),
            ("relief_board_readback", 1),
            ("relief_board_readback", 2),
            ("rescue_desk_dispatch", 1),
            ("rotation_roll_call", 1),
            ("rotation_roll_call", 2),
            ("saturn_bread_and_water", 1),
            ("survey_archive_copy", 1),
            ("survey_archive_copy", 2),
            ("tycho_slipway_check", 1),
            ("waterworks_crew_readback", 1),
            ("yard_release_note", 1),
            ("yard_release_note", 2),
        })
        for change in ("unreachable", "dangling", "cycle", "mint", "unknown_station", "wrong_context"):
            with self.subTest(change=change):
                invalid = deepcopy(draft)
                template = invalid["templates"][0]
                report = template["beats"]["report"]
                choice = report["choices"][0]
                if change == "unreachable":
                    template["beats"]["orphan"] = deepcopy(report)
                elif change == "dangling":
                    choice["next"] = "missing"
                elif change == "cycle":
                    choice["next"] = "report"
                elif change == "mint":
                    choice["payout_minor"] = 50000
                elif change == "unknown_station":
                    report["station"] = "unknown_berth"
                else:
                    report["mode"] = "berth"
                with self.assertRaises(ValueError):
                    validate_catalogue(invalid)
        path = "/api/v2/creator/encounters/rehearse"
        request = {"template_id": RATIONS_ID, "choices": ["confirm", "sign"]}
        self.assertEqual(dispatch_creator_api("POST", path, request, can_write=False)[0], 403)
        code, out = dispatch_creator_api("POST", path, request)
        self.assertEqual(code, 200)
        self.assertEqual([row["state"] for row in out["preview"]["beats"]], ["awaiting_follow_up", "completed"])
        self.assertEqual(out["preview"]["beats"][1]["standing_delta"], 2)
        expired = rehearse(None, seed=2026, region="belt", template_id=RATIONS_ID, choices=["confirm", "@expire"])
        self.assertEqual(expired["beats"][1]["state"], "expired")

    def test_legacy_pending_followup_migrates_and_expires_offline(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "legacy.db"
            world, _ = create_ceres_universe(db)
            watch = world.ambient_events.civilian_watch
            watch.restore_state(None, {"acc_captain": {
                "ship_id": "hesper_01", "sender": "Mara Venn · Low Depot Receiving",
                "phase": "awaiting_delivery", "report_id": "legacy_report", "receipt_id": "",
                "follow_up_until_ns": 120 * NS_PER_SECOND,
            }})
            world.close()
            world = open_ceres_universe(db)
            try:
                world.runtime.start()
                watch = world.ambient_events.civilian_watch
                self.assertFalse(watch.presence)
                record = watch.active["acc_captain"]
                self.assertEqual((record.beat, record.phase), ("receipt", "awaiting_follow_up"))
                world.advance_by_seconds(125)
                self.assertEqual(record.phase, "expired")
                self.assertFalse(watch.active)
                history = world.comms.comms_deck_for_ship("hesper_01", account_id="acc_captain", now_ns=125 * NS_PER_SECOND)
                self.assertIn("follow-up window closed", history["comms_history"][-1]["outcome_note"])
                self.assertTrue(world.trade.reconcile_ledger()["ok"])
            finally:
                world.close()

    def test_shortage_offer_requires_presence_and_quiet_and_persists_outcome(self):
        captain, ship, station = "acc_captain", "hesper_01", "ceres_low_depot"
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "relief.db"
            world, _ = create_ceres_universe(db)
            world.runtime.start()
            watch = world.ambient_events.civilian_watch
            try:
                result = world.trigger_sector_crisis(kind="STATION_SHORTAGE_CRISIS", station_id=station,
                                                     commodity_id="rations_kg")
                self.assertTrue(result["ok"], result)
                world.advance_by_seconds(65)
                self.assertNotIn(captain, watch.active)
                world.comms.queue_interactive_hail(ship_id=ship, sender="Port Control", text="Berth check.",
                                                  choices=[], now_ns=world.runtime.clock.sim_time_ns, timeout_s=120)
                watch.note_presence(captain, ship)
                world.advance_by_seconds(65)
                self.assertNotIn(captain, watch.active)
                self.assertIn("traffic takes priority", watch.watch_summary(captain, ship))
                world.advance_by_seconds(70)
                record = watch.active[captain]
                world.advance_by_seconds(2)
                hail = world.comms.active_hail_for_ship(ship, account_id=captain)
                self.assertEqual(hail.encounter_kind, "RELIEF_BOARD_READBACK")
                self.assertEqual(record.evidence_id, result["crisis"]["crisis_id"])
                before = world.trade.reconcile_ledger()
                receipt = world.reply_ship_hail(ship, hail_id=hail.hail_id, choice_id="read", principal_id=captain)
                self.assertTrue(receipt["ok"], receipt)
                self.assertEqual(record.phase, "completed")
                self.assertEqual(world.trade.reconcile_ledger(), before)
            finally:
                world.close()
            world = open_ceres_universe(db)
            try:
                world.runtime.start()
                watch = world.ambient_events.civilian_watch
                watch.note_presence(captain, ship)
                world.advance_by_seconds(65)
                self.assertNotIn(captain, watch.active)
                self.assertIn("Relief lead logged", watch.history_for_ship(captain, ship)[-1]["outcome_note"])
                self.assertFalse(watch.history_for_ship("acc_crew", ship))

                # Let the account-wide quiet period pass before introducing fresh qualifying evidence.
                world.ambient_events.next_event_ns = 100_000 * NS_PER_SECOND
                world.crises.next_crisis_ns = 100_000 * NS_PER_SECOND
                world.advance_by_seconds(1800)
                second = world.trigger_sector_crisis(kind="STATION_SHORTAGE_CRISIS", station_id=station,
                                                     commodity_id="water_ice_kg")
                self.assertTrue(second["ok"], second)
                self.assertNotEqual(second["crisis"]["crisis_id"], result["crisis"]["crisis_id"])
                watch.note_presence(captain, ship)
                world.advance_by_seconds(65)
                self.assertNotIn(captain, watch.active)
                self.assertIn("between watches", watch.watch_summary(captain, ship))
            finally:
                world.close()


class CeresCareerRecoveryTests(unittest.TestCase):
    def test_closed_loaded_freight_is_returned_once_and_followup_survives_reload(self):
        ship, captain, contract = "hesper_01", "acc_captain", "ctr_ceres_water_01"
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "fresh.db"
            world, _ = create_ceres_universe(db, player_ships=3)
            try:
                world.runtime.start()
                guide = world.get_career_opener(ship, account_id=captain)["career_guide"]
                self.assertEqual([o["kind"] for o in guide["offers"]], ["freight", "passengers"])
                meridian = world.get_career_opener("meridian_02", account_id=captain)["career_guide"]
                self.assertEqual([o["kind"] for o in meridian["offers"]], ["passengers", "freight"])
                self.assertTrue(world.trade.accept_contract(
                    contract_id=contract, ship_id=ship, principal_id=captain,
                )["ok"])
                self.assertTrue(world.trade.execute_trade(
                    action="load_contract", contract_id=contract, ship_id=ship, principal_id=captain,
                )["ok"])
                world.advance_by_seconds(60)
                self.assertEqual(world.scheduler.nodes[ship].engineering.cargo_mass_kg, 450.0)
                self.assertTrue(world.trade.cancel_contract(
                    contract_id=contract, ship_id=ship, principal_id=captain,
                )["ok"])
                guide = world.get_career_opener(ship, account_id=captain)["career_guide"]
                self.assertEqual([o["kind"] for o in guide["offers"]], ["return_freight"])
            finally:
                world.close(clean_shutdown=True)

            world = open_ceres_universe(db)
            try:
                world.runtime.start()
                trade = world.trade
                key = ("ceres_low_depot", "water_ice_kg")
                stock = trade.inventory[key].quantity_minor
                wallet = trade.account_wallet_id(captain)
                balance = trade.wallets[wallet]["balance_minor"]
                command = dict(action="return_closed_freight", contract_id=contract, ship_id=ship,
                               principal_id=captain, command_id="return-ice")
                receipt = trade.execute_trade(**command)
                self.assertTrue(receipt["ok"], receipt)
                self.assertEqual(trade.execute_trade(**command), {**receipt, "replayed": True})
                self.assertEqual(trade.inventory[key].quantity_minor - stock, 450_000)
                self.assertEqual(world.scheduler.nodes[ship].engineering.cargo_mass_kg, 0)
                self.assertEqual(trade.wallets[wallet]["balance_minor"], balance)
                self.assertTrue(trade.reconcile_ledger()["ok"])
                guide = world.get_career_opener(ship, account_id=captain)["career_guide"]
                self.assertIn("last job closed", guide["message"])
                self.assertEqual([o["kind"] for o in guide["offers"]], ["passengers"])
            finally:
                world.close(clean_shutdown=True)
