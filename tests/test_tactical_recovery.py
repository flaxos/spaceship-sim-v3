"""Physical load handling and durable, unique industrial receipts."""
from test_tactical_watch import WatchCase
from flight_lab.wire import send_frame
from flight_lab.operations.recovery import MODULE, TUG


class IndustrialTests(WatchCase):
    def haul(self):
        self.do("approach", "tow", "grapple", "reel")

    def test_tension_moves_both_bodies_conserves_momentum_and_restores(self):
        self.start("dead_weight_01")
        self.haul()
        for _ in range(140):
            self.sim.step()
        tug = self.sim.primary_ship
        module = self.sim._find_contact(MODULE)
        self.assertGreater(tug.motion.position[0], 0.0)
        self.assertLess(module["position_m"][0], 16.0)
        self.assertGreater(tug.tether.last_tension_n, 0)
        self.assertAlmostEqual(tug.motion.velocity[0] * tug.systems.mass_kg +
                               module["velocity_mps"][0] * module["mass_kg"], 0.0, places=7)
        original = self.sim
        self.restore()
        self.assertEqual(tug.tether.last_tension_n, self.sim.primary_ship.tether.last_tension_n)
        for _ in range(1000):
            self.sim.step()
            original.step()
            if self.sim.operation.captured:
                break
        self.assertTrue(self.sim.operation.captured)
        self.assertEqual(original.operation.export_state(), self.sim.operation.export_state())
        self.assertEqual(original.primary_ship.motion.position, self.sim.primary_ship.motion.position)
        self.assertIsNone(self.sim._find_contact(MODULE))
        self.assertEqual(self.sim.operation.results["custody"], "resolute (south_berth collar)")
        self.restore()
        self.assertIsNone(self.sim._find_contact(MODULE))
        self.send("claim", seat="tactical")
        self.act("north", denied="wrong_receiving_berth")
        self.assertEqual(self.sim.operation.item["location"], "collar")
        self.assertEqual(self.sim.operation.results["custody"], "resolute (south_berth collar)")
        shared_view = self.sim.snapshot()["tactical"]
        self.assertIn(["Custody", "resolute (south_berth collar)"], shared_view["metrics"])
        self.assertTrue(any("Transfer rejected (wrong receiving berth)" in entry[1]
                            and "Custody: resolute (south_berth collar)" in entry[1]
                            for entry in shared_view["log"]))
        self.restore()
        self.assertTrue(any("Transfer rejected (wrong receiving berth)" in entry[1]
                            for entry in self.sim.snapshot()["tactical"]["log"]))
        self.send("claim", seat="tactical")
        self.act("south")
        self.assertEqual(self.sim.outcome, "DELIVERED")
        self.assertEqual(self.sim.operation.results["custody"], "south_berth")
        delivered_metrics = dict(self.sim.snapshot()["tactical"]["metrics"])
        self.assertEqual(delivered_metrics["Custody"], "south_berth")
        self.assertEqual(delivered_metrics["Receipt"], "issued once")
        self.assertNotIn("Net", delivered_metrics)
        self.assertEqual(self.sim.primary_ship.sector.credits, 0)

    def test_separation_does_not_zero_velocity(self):
        for action in ("release", "separate"):
            self.start("dead_weight_01")
            self.haul()
            for _ in range(120):
                self.sim.step()
            cargo = self.sim._find_contact(MODULE)
            before = list(cargo["velocity_mps"])
            self.assertLess(before[0], 0)
            self.act(action)
            self.assertEqual(cargo["velocity_mps"], before)
            self.assertEqual(self.sim.operation.stage, "rig")
            self.assertEqual(self.sim.primary_ship.tether.state, "FREE" if action == "release" else "SNAPPED")
            self.restore()
            self.send("claim", seat="tactical")
            self.act("grapple")
            self.act("grapple", denied="choice_unavailable")
            self.act("reel")
            self.wait_until(lambda: self.sim.operation.captured, 1500)

    def test_actual_overload_and_wrong_line(self):
        self.start("dead_weight_01")
        self.send("claim", "pilot", seat="helm")
        self.act("approach", "pilot")
        self.act("tow")
        self.send("tether", "pilot", action="attach", target_id="south_berth", denied="industrial_job_only")
        self.send("tether", "pilot", action="attach", target_id=MODULE)
        self.sim.primary_ship.tether.rest_length_m = 7.0
        _, events = self.sim.step()
        self.assertTrue(any(e["reason"] == "tether_snapped" for e in events))
        self.assertEqual(self.sim.operation.stage, "rig")
        self.assertEqual(self.sim.primary_ship.tether.state, "SNAPPED")

    def test_disputed_expired_and_declined_claims(self):
        self.start("finders_keepers_01")
        self.do("survey", "rescue", "contest")
        self.send("claim", "h", seat="helm")
        self.send("tether", "h", action="attach", target_id=MODULE, denied="recovery_not_permitted")
        self.act("defer")
        self.assertEqual(self.sim.outcome, "DISPUTED")
        self.assertEqual(self.sim.debrief["tactical"]["rescued"], 3)
        self.assertEqual(self.sim.primary_ship.sector.credits, 0)
        self.start("finders_keepers_01")
        self.do("survey", "rescue", "permit")
        self.haul()
        self.sim.operation.expiry = self.sim.tick + 1
        self.sim.step()
        self.assertEqual(self.sim.outcome, "EXPIRED")
        self.assertIsNone(self.sim.primary_ship.tether.target_id)
        self.assertEqual(self.sim.primary_ship.sector.credits, 0)

    def test_pod_stock_and_one_receipt(self):
        self.start("finders_keepers_01")
        self.do("survey", "rescue", "contest", "adjudicate", "approach")
        tug = self.sim.primary_ship
        tug.systems.cargo_kg = tug.systems.cargo_cap_kg
        self.act("pod", denied="insufficient_hold_space")
        tug.systems.cargo_kg = 0.0
        self.act("pod")
        self.assertEqual(tug.systems.cargo_kg, 80)
        self.assertEqual(self.sim._find_contact(MODULE)["mass_kg"], 260)
        self.restore()
        self.assertEqual(self.sim._find_contact(MODULE)["mass_kg"], 260)
        self.send("claim", seat="tactical")
        self.do("south")
        self.assertEqual(self.sim.primary_ship.systems.cargo_kg, 0)
        self.restore()
        self.send("claim", seat="tactical")
        self.act("settle")
        self.assertEqual(self.sim.outcome, "PARTIAL")
        self.assertEqual(self.sim.primary_ship.sector.credits, 46)
        self.assertEqual(self.sim.operation.item["licence"], "review required")
        self.restore()
        self.send("claim", seat="tactical")
        self.act("settle", denied="watch_complete")
        self.assertEqual(self.sim.primary_ship.sector.credits, 46)
        self.assertEqual(self.sim.narrative.reputation["ceres_combine"], 1)

    def test_valid_receipt_survives_expiry_but_late_delivery_never_pays(self):
        for offset in (-1, 0, 1):
            with self.subTest(expiry_minus_delivery=offset):
                self.start("finders_keepers_01")
                self.do("survey", "rescue", "permit", "approach", "pod")
                self.sim.operation.expiry = self.sim.tick + 2 + offset
                self.sim.step()
                if offset > 0:
                    self.act("south")
                    self.sim.step()
                    self.act("settle")
                    self.assertEqual(self.sim.outcome, "PARTIAL")
                    self.assertEqual(self.sim.primary_ship.sector.credits, 66)
                    self.assertEqual(self.sim.primary_ship.systems.cargo_kg, 0)
                else:
                    events = self.act("south", denied="watch_complete")
                    self.assertFalse(any(e["reason"] == "cargo_received" for e in events))
                    self.assertEqual(self.sim.outcome, "EXPIRED")
                    self.assertIsNone(self.sim.operation.last_receipt)
                    self.assertEqual(self.sim.primary_ship.systems.cargo_kg, 80)
                    self.assertEqual(self.sim.operation.item["location"], "hold")
                    self.restore()
                    self.send("claim", seat="tactical")
                    self.act("settle", denied="watch_complete")
                    self.assertEqual(self.sim.primary_ship.sector.credits, 0)

    def test_expiry_during_collar_transfer_releases_moving_module(self):
        self.start("finders_keepers_01")
        self.do("survey", "rescue", "permit")
        self.haul()
        self.wait_until(lambda: self.sim.operation.berthing, 1200)
        op = self.sim.operation
        cargo = self.sim._find_contact(MODULE)
        last_velocity = list(cargo["velocity_mps"])
        self.assertLess(last_velocity[0], 0)
        op.expiry = self.sim.tick + 1
        self.sim.step()
        self.assertEqual(self.sim.outcome, "EXPIRED")
        self.assertFalse(op.berthing or op.captured or op.reeling)
        self.assertEqual(op.results["custody"], "adrift")
        self.assertIsNone(op.last_receipt)
        self.assertEqual(cargo["velocity_mps"], last_velocity)
        self.restore()
        before = self.sim._find_contact(MODULE)["position_m"][0]
        self.sim.step()
        self.assertLess(self.sim._find_contact(MODULE)["position_m"][0], before)
        self.assertEqual(self.sim.debrief["tactical"]["custody"], "adrift")

    def test_all_five_roles_change_ships_then_settle_once(self):
        self.start("after_silence_01")
        roles = {"c": "command", "o": "ops", "h": "helm", "e": "engineering", "t": "tactical"}
        for player, seat in roles.items():
            if player != "t":
                self.send("claim", player, seat=seat)
        self.assertEqual(set(self.sim.primary_ship.pilot.seats.values()), set(roles))
        for player, choice in (("c", "campaign"), ("o", "confirm"), ("e", "rotate"), ("o", "survey"),
                               ("t", "rescue"), ("c", "permit"), ("c", "transfer")):
            self.assertEqual(self.view["owner"], roles[player])
            self.act(choice, player)
        self.assertEqual(self.sim.operation.active_ship, TUG)
        for player, seat in roles.items():
            self.send("release", player, seat=seat)
            self.send("select_ship", player, ship_id=TUG)
            self.send("claim", player, seat=seat)
        self.assertFalse(any(self.sim.primary_ship.pilot.seats.values()))
        tug = self.sim.ships[TUG]
        self.assertEqual(tug.pilot.seats, {role: player for player, role in roles.items()})
        self.act("approach", "h")
        self.act("tow", "e")
        self.act("grapple", "e")
        self.act("reel", "e")
        self.wait_until(lambda: self.sim.operation.captured, 1200)
        self.act("south", "h")
        self.act("settle", "e", denied="wrong_seat")
        paid = self.act("settle", "c")
        self.assertEqual(sum(e["reason"] == "recovery_paid" for e in paid), 1)
        self.act("settle", "c", denied="watch_complete")
        self.assertEqual(self.sim.outcome, "RECOVERED")
        self.assertEqual(self.sim.debrief["tactical"]["rescued"], 3)
        self.assertEqual(tug.sector.credits, 255)
        self.assertEqual(self.sim.primary_ship.sector.credits, 0)

    def test_escort_to_tug_across_checkpoint_and_mixed_roles(self):
        self.start("after_silence_01")
        self.send("claim", "c", seat="command")
        self.send("claim", "o", seat="ops")
        self.send("claim", "e", seat="engineering")
        self.send("claim", "h", seat="helm")
        self.act("campaign", "c")
        self.act("confirm", "o")
        self.act("rotate", "e")
        self.act("survey", "o")
        self.act("rescue")
        self.act("permit", "c")
        self.act("transfer", "c")
        self.act("approach", denied="watch_transferred")
        self.send("select_ship", ship_id=TUG, denied="release_seats_first")
        self.assertEqual(self.sim.primary_ship.systems.hardpoints["tether_winch"], 0)
        self.restore()
        self.assertEqual(self.sim.operation.active_ship, TUG)
        self.send("select_ship", ship_id=TUG)
        self.act("approach", denied="unowned")
        self.send("claim", seat="tactical")
        self.haul()
        self.wait_until(lambda: self.sim.operation.captured, 1200)
        self.do("south", "settle")
        self.assertEqual(self.sim.ships[TUG].sector.credits, 255)
        self.assertEqual(self.sim.primary_ship.sector.credits, 0)
        self.assertEqual(self.sim.debrief["tactical"]["world"], "campaign")
        self.assertEqual(self.sim.debrief["tactical"]["rescued"], 3)
        for sid in self.sim.ships:
            self.assertLess(len(send_frame(self.sim.snapshot_for(sid))), 15000)
        self.restore()
        self.assertEqual(self.sim.debrief["tactical"]["net"], 255)
        self.assertIsNone(self.sim._find_contact(MODULE))

    def test_rescue_only_preserves_property(self):
        self.start("after_silence_01")
        self.do("sandbox", "confirm", "contract", "survey", "rescue", "decline")
        self.assertEqual(self.sim.outcome, "RESCUE_ONLY")
        self.assertEqual(self.sim.debrief["tactical"]["world"], "sandbox")
        self.assertIsNotNone(self.sim._find_contact(MODULE))
        self.assertEqual(self.sim.operation.results["net"], 0)
