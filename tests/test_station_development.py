"""Station construction exercises real freight custody, stock, escrow and checkpoints."""
from pathlib import Path
import tempfile
import unittest

from flight_lab.universe import NS_PER_SECOND, create_ceres_universe, open_ceres_universe
from flight_lab.universe.trade import PROJECT_REVIEW_NS
from tests.test_ls02_freight_economy_and_career_depth import _move_and_dock
from tests.test_pu10_physical_trade import _spawn_ship

LOW = "ceres_low_depot"
HIGH = "ceres_high_depot"
PARTS = "machine_parts_kg"
CONTRACT = "ctr_ceres_parts_02"
PROJECT = "ceres_high_cargo_gantry"
SHIP = "hesper_01"
CAPTAIN = "acc_captain"


class StationDevelopmentTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.db = Path(folder) / "world.sqlite"
        self.world, _ = create_ceres_universe(self.db)
        self.addCleanup(lambda: self.world.close(clean_shutdown=True))

    @property
    def trade(self):
        return self.world.trade

    def reopen(self):
        self.world.close(clean_shutdown=True)
        self.world = open_ceres_universe(self.db)

    def project(self, station=HIGH):
        return self.trade.station_services(station)["station_projects"][0]

    def freight(self, action, command, **kwargs):
        return self.trade.execute_trade(
            ship_id=SHIP, principal_id=CAPTAIN, action=action, contract_id=CONTRACT,
            command_id=command, immediate=True, **kwargs,
        )

    def test_physical_freight_idempotency_and_durable_commissioning(self):
        trade = self.trade
        self.assertEqual(self.project(LOW)["status"], "SUPPLYING")
        self.assertEqual(self.project()["cargo_kg_s"], 25)
        self.assertEqual(self.project()["available_minor"], 0)
        self.assertEqual(trade.advance_to(0), [])
        self.assertFalse(any(c.source == "STATION_PROJECT" for c in trade.contracts.values()))
        wid = trade.account_wallet_id(CAPTAIN)
        balance = trade.wallets[wid]["balance_minor"]
        args = dict(contract_id=CONTRACT, ship_id=SHIP, principal_id=CAPTAIN, command_id="take")
        first = trade.accept_contract(**args)
        self.assertTrue(first["ok"], first)
        self.assertEqual(trade.accept_contract(**args), {**first, "replayed": True})
        self.assertTrue(self.freight("load_contract", "load")["ok"])
        rejected = self.freight("unload_contract", "wrong-dock")
        self.assertFalse(rejected["ok"], rejected)
        self.assertEqual(trade.wallets[wid]["balance_minor"], balance)
        _move_and_dock(self.world, SHIP, HIGH)
        self.assertTrue(self.freight("unload_contract", "first-half", amount_kg=150)["ok"])
        trade.advance_to(NS_PER_SECOND)
        self.assertEqual(self.project()["available_minor"], 150_000)
        self.assertEqual(trade.wallets[wid]["balance_minor"], balance)

        self.reopen()
        self.assertEqual(self.project()["available_minor"], 150_000)
        delivered = self.freight("unload_contract", "remaining")
        self.assertTrue(delivered["ok"], delivered)
        self.assertEqual(self.freight("unload_contract", "remaining"), {**delivered, "replayed": True})
        self.trade.advance_to(2 * NS_PER_SECOND)
        self.assertEqual(self.project()["status"], "COMMISSIONED")
        self.assertEqual(self.trade.available_stock_minor(HIGH, PARTS), 0)
        self.assertEqual(self.trade.wallets[wid]["balance_minor"], balance + 310_000)
        self.reopen()
        self.assertEqual(self.project()["cargo_kg_s"], 50)
        rejected = self.freight("unload_contract", "different-retry")
        self.assertFalse(rejected["ok"], rejected)
        self.trade.advance_to(3 * NS_PER_SECOND)
        self.assertEqual(self.trade.wallets[wid]["balance_minor"], balance + 310_000)
        receipts = [r for r in self.trade.custody_receipts.values() if r["contract_id"] == CONTRACT]
        self.assertEqual(len(receipts), 1)
        self.assertEqual(receipts[0]["payout_minor"], 310_000)
        construction = [m for m in self.trade.commodity_ledger if m["reason"] == f"station_construction:{PROJECT}"]
        self.assertEqual([m["quantity_minor"] for m in construction], [300_000])

        # A different ship's normal station job uses the new rate and physically moves twice as much.
        _spawn_ship(self.world, ship_id="return_visit", owner_account_id=CAPTAIN, station_id=HIGH)
        node = self.world.scheduler.nodes["return_visit"]
        job = self.trade.execute_trade(
            ship_id=node.ship_id, principal_id=CAPTAIN, action="buy", commodity_id="rations_kg", amount_kg=100,
        )
        self.assertTrue(job["ok"], job)
        self.trade.advance_to(node.epoch_ns + NS_PER_SECOND)
        self.assertEqual(node.engineering.cargo_mass_kg, 50)
        self.assertTrue(self.trade.reconcile_ledger()["ok"], self.trade.reconcile_ledger())

    def test_replacement_offer_uses_actual_stock_and_market_sell_cancels_it(self):
        trade = self.trade
        trade.contracts[CONTRACT].deadline_ns = 0
        trade.set_station_stock_minor(LOW, PARTS, 0)
        trade.advance_to(0)
        self.assertEqual(len([c for c in trade.contracts.values() if c.source == "STATION_PROJECT"]), 0)
        trade.set_station_stock_minor(LOW, PARTS, 400_000)
        trade.set_station_stock_minor(HIGH, "o2_kg", 0)
        trade.advance_to(PROJECT_REVIEW_NS)
        self.assertEqual(self.project()["status"], "DEFERRED")
        self.assertFalse(any(c.source == "STATION_PROJECT" for c in trade.contracts.values()))
        trade.set_station_stock_minor(HIGH, "o2_kg", 800_000)
        trade.advance_to(2 * PROJECT_REVIEW_NS)
        offers = [c for c in trade.contracts.values() if c.source == "STATION_PROJECT"]
        self.assertEqual(len(offers), 1)
        self.assertEqual(offers[0].quantity_minor, 300_000)
        self.assertEqual(offers[0].reward_minor, 310_000)
        trade.advance_to(3 * PROJECT_REVIEW_NS)
        self.assertEqual(len([c for c in trade.contracts.values() if c.source == "STATION_PROJECT"]), 1)

        bought = trade.execute_trade(
            ship_id=SHIP, principal_id=CAPTAIN, action="buy", commodity_id=PARTS, amount_kg=300, immediate=True,
        )
        self.assertTrue(bought["ok"], bought)
        _move_and_dock(self.world, SHIP, HIGH)
        sold = trade.execute_trade(
            ship_id=SHIP, principal_id=CAPTAIN, action="sell", commodity_id=PARTS, amount_kg=300,
            immediate=True, command_id="sell-parts",
        )
        self.assertTrue(sold["ok"], sold)
        trade.advance_to(3 * PROJECT_REVIEW_NS)
        self.assertEqual(self.project()["status"], "COMMISSIONED")
        self.assertEqual(offers[0].status, "CANCELLED")
        self.assertEqual(trade.available_stock_minor(HIGH, PARTS), 0)
        self.assertFalse(trade.custody_receipts)
        self.assertEqual(len([m for m in trade.money_ledger if m["reason"] == f"spot_sell:{PARTS}"]), 1)
        self.assertTrue(trade.reconcile_ledger()["ok"])

    def test_fleet_spot_trade_can_supply_the_project(self):
        self.world.runtime.start()
        charter = self.world.manage_ship_charter(
            SHIP, principal_id=CAPTAIN,
            payload={
                "action": "start", "mode": "SPOT_TRADE", "source_station_id": LOW,
                "dest_station_id": HIGH, "commodity_id": PARTS, "amount_kg": 300.0, "max_runs": 1,
            },
        )
        self.assertTrue(charter["ok"], charter)
        for _ in range(80):
            self.world.advance_by_seconds(180)
            if self.project()["status"] == "COMMISSIONED":
                break
        final = self.world.get_ship_charter(SHIP)["charter"]
        self.assertEqual(final["status"], "COMPLETED", final)
        self.assertEqual(final["total_moved_kg"], 300)
        self.assertEqual(self.project()["status"], "COMMISSIONED")
        self.assertFalse(self.trade.custody_receipts)
        self.assertTrue(self.trade.reconcile_ledger()["ok"])

    def test_npc_dispatches_and_settles_the_same_construction_freight(self):
        trade = self.trade
        for contract in trade.contracts.values():
            contract.status = "CANCELLED"
        trade.advance_to(0)
        project_order, = [c for c in trade.contracts.values() if c.source == "STATION_PROJECT"]
        npc = self.world.logistics._spawn_npc_vessel(
            ship_id="npc_gantry_courier", home_station_id=LOW, ship_class="COURIER",
            faction="belt_freight", epoch_ns=0,
        )
        self.assertIsNotNone(npc)
        # Leave upkeep active and isolate this one dispatch from unrelated shortage offers.
        self.world.logistics.next_demand_ns = project_order.deadline_ns
        for seconds in range(300, 43_201, 300):
            self.world.logistics.advance_to(seconds * NS_PER_SECOND, runtime=self.world.runtime)
            if self.project()["status"] == "COMMISSIONED":
                break
        self.assertEqual(self.project()["status"], "COMMISSIONED", (npc.status, project_order.status))
        self.assertEqual(project_order.status, "COMPLETED")
        self.assertEqual(project_order.assigned_ship_id, npc.ship_id)
        receipts = list(trade.custody_receipts.values())
        self.assertEqual([(r["account_id"], r["payout_minor"]) for r in receipts], [(npc.principal_id, 310_000)])
        self.assertTrue(trade.reconcile_ledger()["ok"])

    def test_legacy_state_retains_stock_and_waits_for_unreserved_materials(self):
        trade = self.trade
        trade.set_station_stock_minor(HIGH, PARTS, 300_000)
        state = trade.export_state()
        state.pop("commissioned_station_projects")
        state.pop("next_station_project_review_ns")
        trade.restore_state(state)
        self.assertEqual(self.project()["status"], "SUPPLYING")
        _move_and_dock(self.world, SHIP, HIGH)
        buy = trade.execute_trade(
            ship_id=SHIP, principal_id=CAPTAIN, action="buy", commodity_id=PARTS, amount_kg=1,
        )
        self.assertTrue(buy["ok"], buy)
        trade.advance_to(0)
        self.assertEqual(self.project()["available_minor"], 299_000)
        self.assertEqual(self.project()["status"], "SUPPLYING")
        trade.cancel_active_transfers(ship_id=SHIP, principal_id=CAPTAIN)
        trade.advance_to(NS_PER_SECOND)
        self.assertEqual(self.project()["status"], "COMMISSIONED")
        self.assertTrue(trade.reconcile_ledger()["ok"])
        trade.restore_legacy_stocks({HIGH: {PARTS: 0}})
        self.assertEqual(self.project()["status"], "SUPPLYING")
        self.assertEqual(self.project()["cargo_kg_s"], 25)


if __name__ == "__main__":
    unittest.main()
