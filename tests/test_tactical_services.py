"""Heat conservation, shared incident costs and explicit recovery boundaries."""
from test_tactical_watch import WatchCase
from flight_lab.wire import send_frame


class ServiceTests(WatchCase):
    def assert_balanced(self):
        ledger = self.sim.operation
        self.assertAlmostEqual(ledger.opening + sum(ledger.sources.values()) - ledger.rejected,
                               ledger.stored, places=9)
        self.assertGreaterEqual(ledger.coolant, 0)
        self.assertLess(len(send_frame(self.sim.snapshot())), 15000)

    def test_grants_compete_and_restore_mid_recovery(self):
        self.start("thermal_debt_01")
        self.send("claim", "e", seat="engineering")
        self.act("baseline", denied="wrong_seat")
        self.act("baseline", "e")
        self.act("request")
        self.act("defer", "e")
        self.act("defer", "e", denied="already_deferred")
        self.act("grant", "e")
        record = self.sim.operation.results
        self.assertEqual(record["decision"], "partial")
        self.assertAlmostEqual(record["delivered"], self.sim.operation.sources["Watch"])
        self.assertLess(record["delivered"], record["requested"])
        self.assertGreater(self.sim.operation.stored, 26.0)
        self.act("ack")
        self.assertGreater(self.sim.operation.stored, 26.0)
        self.act("close", "e", denied="choice_unavailable")
        self.assert_balanced()
        original = self.sim
        self.restore()
        for _ in range(120):
            original.step()
            self.sim.step()
        self.assertEqual(original.operation.export_state(), self.sim.operation.export_state())
        self.send("claim", seat="tactical")
        self.wait_until(lambda: "close" in dict(self.view["options"]), 1200)
        self.act("close")
        self.assertEqual(self.sim.outcome, "RECOVERED")
        self.assert_balanced()

    def test_compartment_and_denied_service(self):
        self.start("thermal_debt_01")
        self.sim.primary_ship.compartments.get("engineering").coolant_leak = 0.2
        self.do("baseline", "request", "decline", "ack")
        ledger = self.sim.operation
        self.assertGreater(ledger.sources["Decks"], 5.0)
        self.assertLess(ledger.coolant, 3.0)
        self.assertEqual(ledger.sources["Watch"], 0)
        self.assertEqual(ledger.results["decision"], "declined")
        self.assert_balanced()

    def test_inspection_receipts_and_live_event(self):
        for choices, outcome in [(("clean", "submit", "review"), "COMPLIANT"),
                                 (("sample", "file", "approve"), "EXCEPTION"),
                                 (("sample", "submit", "review"), "BREACH")]:
            self.start("quiet_passage_01")
            self.do("sign", *choices)
            self.assertEqual(self.sim.outcome, outcome)
            self.assertEqual(self.sim.debrief["tactical"]["fee"], 25 if outcome == "BREACH" else 0)
        self.start("quiet_passage_01")
        self.send("claim", "o", seat="ops")
        self.act("sign")
        self.send("ops", "o", action="sensor_ping", params={})
        self.assertEqual(self.sim.operation.results["events"], 1)
        self.assertEqual(len(self.view["thermal"]["events"]), 1)
        self.restore()
        self.assertEqual(self.sim.operation.results["events"], 1)
        self.sim.operation.expiry = self.sim.tick + 1
        self.sim.step()
        self.assertEqual(self.sim.outcome, "EXPIRED")

    def test_bad_reception_roles_recovery_and_expiry(self):
        for key, count in (("voucher", 1), ("suite", 2)):
            self.start("bad_reception_01")
            self.send("claim", "o", seat="ops")
            self.act("compare", "o")
            self.act("review", "o", denied="wrong_seat")
            self.act("review")
            self.assertEqual(self.sim.operation.results["cost"], 0)
            self.act("reserve")
            self.act(key, settle=False)
            self.act(key, denied="request_pending")
            self.wait_until(lambda: not self.sim.operation.pending)
            self.act("continue")
            self.assertEqual(self.sim.outcome, "CONFIRMED")
            self.assertEqual(self.sim.operation.results["stores"], count)
            self.assertEqual(self.sim.operation.sources["Watch"], 4.0)
            self.assert_balanced()
        self.start("bad_reception_01")
        self.do("compare", "review", "reserve")
        self.act("voucher", settle=False)
        self.sim.operation.expiry = self.sim.tick + 1
        self.sim.step()
        self.assertEqual(self.sim.outcome, "EXPIRED")
        self.assertEqual(self.sim.operation.results["stores"], 2)
        self.assertEqual(self.sim.operation.results["cost"], 0)

    def test_separate_display_service_and_crew_conditions(self):
        self.start("reserve_watch_01")
        self.do("feed", "ack")
        self.assertEqual(self.sim.operation.results["service"], "ready")
        self.act("relieve", denied="choice_unavailable")
        self.do("refresh", "abort")
        self.assertEqual(self.sim.outcome, "ABANDONED")
        self.start("reserve_watch_01")
        self.do("service", "ack", "relieve", "partial")
        self.assertEqual(self.sim.outcome, "PARTIAL")
        self.start("reserve_watch_01")
        self.do("both", "ack", "refresh")
        self.assertEqual(self.sim.operation.results["service"], "limited")
        self.act("relieve")
        self.sim.step()
        self.assertTrue(self.sim.primary_ship.watch_officers.is_active("engineering"))
        self.send("claim", "e", seat="engineering")
        self.assertFalse(self.sim.primary_ship.watch_officers.is_active("engineering"))
        self.wait_until(lambda: self.view["step"] == 5)
        self.assertEqual(self.sim.operation.results["crew"], "resting")
        self.act("return")
        self.assertEqual(self.sim.outcome, "RETURNED")
        self.assert_balanced()
