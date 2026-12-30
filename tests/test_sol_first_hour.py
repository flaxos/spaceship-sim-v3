"""Regression proof for Ceres guide recommendations and freight recovery."""
from pathlib import Path
import tempfile
import unittest

from flight_lab.universe.ceres_world import create_ceres_universe, open_ceres_universe
from flight_lab.universe.rations_watch import new_watch
from tools.sol_first_hour_trace import trace


class CeresReceivingWatchTests(unittest.IsolatedAsyncioTestCase):
    async def test_quiet_outbound_and_receiving_watch_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = await trace(Path(tmp) / "watch.db", "freight", 2026, watch="accept")
        self.assertIn("receiving log signed", result["receiving_watch"]["receipt"])

    def test_receiving_shift_varies_reproducibly_with_seed(self):
        def sender(seed):
            return new_watch(seed, "acc_captain", "hesper_01").sender

        shifts = [sender(seed) for seed in range(16)]
        self.assertEqual(shifts, [sender(seed) for seed in range(16)])
        self.assertEqual(len(set(shifts)), 2)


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
