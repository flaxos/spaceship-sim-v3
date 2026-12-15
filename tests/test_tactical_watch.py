"""Decision, authority, checkpoint and transport gates for the Tactical track."""
import asyncio
import json
import threading
import unittest

from flight_lab.api_gateway import ShipApiGateway
from flight_lab.hulls import VALID_HULLS
from flight_lab.scenarios import load_scenario, validate_manifest
from flight_lab.server import FlightServer
from flight_lab.simulation import Simulation
from flight_lab.wire import (apply_v3_frame, invalid_command_reason, make_v3_keyframe,
                             send_frame, strip_static_snapshot)
from flight_lab.ws_client import http_json

QUALIFICATION = "tactical_qualification_01"
QUALIFY = ("check_in", "read_kite", "report_12", "protect", "dummy", "service_check",
           "read_eng", "pause", "resume", "protect", "dummy", "stand_down")


def packet(sim, session, command, **fields):
    return session, dict(v=2, type=command, session=session, epoch=sim.epoch,
                         seq=sim._shared_sequences.get(session, 0) + 1, seen_tick=sim.tick, **fields)


class WatchCase(unittest.TestCase):
    def start(self, fixture=QUALIFICATION, *, seat="tactical", solo=False):
        self.sim = Simulation(fixture, solo_mode=solo)
        self.send("claim", seat=seat)

    @property
    def view(self):
        return self.sim.snapshot_for(self.sim.operation.active_ship)["tactical"]

    def send(self, command, player="t", *, denied=None, **fields):
        cmd = packet(self.sim, player, command, **fields)
        self.assertIsNone(invalid_command_reason(cmd[1], version=2))
        acks, events = self.sim.step([cmd])
        ack, = acks
        self.assertEqual(ack["status"], "denied" if denied else "accepted", (cmd, ack))
        if denied:
            self.assertEqual(ack["reason"], denied)
        return events

    def act(self, choice, player="t", *, denied=None, settle=True):
        events = self.send("tactical", player, action=choice, serial=self.view["serial"], denied=denied)
        if not denied and settle:
            self.wait_until(lambda: not self.sim.operation.pending, 600)
        return events

    def wait_until(self, predicate, ticks=900):
        for _ in range(ticks + 1):
            if predicate():
                return
            self.sim.step()
        self.fail(f"tick limit {ticks}: {self.view}")

    def do(self, *choices):
        for key in choices:
            self.act(key)

    def restore(self):
        checkpoint = json.loads(json.dumps(self.sim.export_checkpoint(continuous=True)))
        self.sim = Simulation.from_checkpoint(checkpoint, solo_mode=self.sim.solo_mode)


class QualificationTests(WatchCase):
    def test_solo_and_combined(self):
        for fixture, seat in [(QUALIFICATION, "tactical"), ("tactical_qualification_combined_01", "ops")]:
            self.start(fixture, seat=seat, solo=True)
            self.assertEqual(self.view["owner"], seat)
            self.act("mode_qualified")
            self.do(*QUALIFY)
            self.assertEqual(self.sim.outcome, "QUALIFIED")
            receipt = self.sim.debrief["tactical"]
            self.assertEqual((receipt["protection"], receipt["dummy"], receipt["spent"]), (2, 2, 10))
            self.assertTrue(receipt["stood_down"])
            self.assertEqual(self.view["mode"], "QUALIFIED")
            self.act("stand_down", denied="watch_complete")
            self.restore()
            self.assertEqual(receipt, self.sim.debrief["tactical"])
            self.assertTrue(self.sim.finished)
            self.assertFalse(self.view["options"])

    def test_authority_and_combined_policy(self):
        self.start()
        self.act("check_in", "observer", denied="unowned")
        self.send("claim", "ops", seat="ops")
        self.act("check_in", "ops", denied="wrong_seat")
        self.send("handoff_offer", seat="tactical", to_session="ops")
        self.send("handoff_accept", "ops", seat="tactical", denied="already_seated")
        self.send("release", seat="tactical")
        self.act("check_in", "ops", denied="wrong_seat")
        self.assertEqual(self.view["step"], 1)
        cfg = load_scenario(QUALIFICATION)
        cfg["objective"]["watch"] = "combined"
        with self.assertRaisesRegex(ValueError, "watch seats"):
            validate_manifest(cfg)
        legacy = Simulation("shakedown_00")
        self.assertNotIn("tactical", legacy.snapshot())
        self.assertNotIn("tactical", legacy.pilot.seats)
        self.assertEqual(legacy.manifest["objective"]["gate_count"], 12)

    def test_readback_replay_skip_and_terminal_state(self):
        self.start()
        self.send("shipos", line="tactical 1 check_in")
        self.assertEqual(self.sim.primary_ship.cic_pins[-1]["target_id"], "kite_07")
        self.act("read_mica", denied="check_pin")
        self.send("cic_pin", action="clear")
        self.act("read_kite", denied="choice_unavailable")
        self.do("remark", "read_kite", "repeat")
        self.act("report_6", denied="check_instruments")
        self.do("skip", *QUALIFY[3:])
        self.assertEqual(self.sim.outcome, "PRACTICE")
        self.assertEqual(self.sim.debrief["tactical"]["skipped"], [3])
        self.assertEqual(self.sim.debrief["tactical"]["replays"], 1)

    def test_only_delivered_results_count(self):
        self.start()
        self.do(*QUALIFY[:3])
        self.act("protect", settle=False)
        self.assertEqual(self.view["state"], "WAITING")
        self.assertEqual(self.sim.operation.results["spent"], 0)
        self.sim.step(disconnected=["t"])
        self.assertEqual(self.view["state"], "ACTIVE")
        self.send("claim", seat="tactical")
        self.act("protect", settle=False)
        self.restore()
        self.assertEqual(self.sim.operation.results["spent"], 0)
        self.send("claim", seat="tactical")
        self.act("protect")
        self.assertEqual(self.sim.operation.results["spent"], 2)
        self.send("tactical", action="protect", serial=4, denied="stale_decision")
        self.assertEqual(self.sim.operation.results["spent"], 2)

    def test_same_tick_release_then_reclaim_invalidates_pending_input(self):
        self.start()
        batch = []
        for seq, kind in enumerate(("tactical", "release", "claim"), 2):
            fields = {"action": "check_in", "serial": 1} if kind == "tactical" else {"seat": "tactical"}
            cmd = packet(self.sim, "t", kind, **fields)
            cmd[1]["seq"] = seq
            batch.append(cmd)
        acks, _ = self.sim.step(batch)
        self.assertEqual(acks[0]["reason"], "wrong_seat")
        self.assertEqual(self.view["step"], 1)
        self.act("check_in")

    def test_wire_budget_and_validation(self):
        self.start()
        for bad in (None, False, -1, 3.5, "1"):
            msg = packet(self.sim, "t", "tactical", action="check_in", serial=bad)[1]
            self.assertEqual(invalid_command_reason(msg, 2), "invalid_tactical_request")
        for fixture in (QUALIFICATION, "sector_sandbox_v2"):
            self.sim = Simulation(fixture, seed=7)
            for _ in range(30):
                self.sim.step()
            self.assertLessEqual(len(send_frame(self.sim.snapshot())), 15000)
            self.send("claim", seat="helm")
            for i in range(6):
                self.send("cic_pin", action="add", label=f"WP{i}", kind="WAYPOINT", position_m=[i, i, 1])
            view = dict(self.sim.snapshot(), session="peer", role="pilot", held_seats=["helm"])
            with FlightServer(self.sim, 0, wire_version=3) as server:
                frame = make_v3_keyframe(strip_static_snapshot(view, server.static_meta))
                self.assertLessEqual(len(send_frame(frame)), 15000)
                self.assertLessEqual(len(send_frame(view)), 16385)
                restored = apply_v3_frame(None, frame, server.static_meta)
                self.assertEqual(restored["cic_pins"], view["cic_pins"])
                self.assertEqual(restored.get("tactical"), view.get("tactical"))


class CheckpointTests(WatchCase):
    def test_continuous_restore_preserves_hull_fit_and_stores(self):
        fixtures = [("tactical_qualification_combined_01", hull) for hull in VALID_HULLS]
        fixtures.extend((fixture, "bastion_gunship") for fixture in
                        ("drydock_fit_01", "dead_weight_01", "finders_keepers_01", "after_silence_01"))
        for fixture, hull in fixtures:
            with self.subTest(fixture=fixture, hull=hull):
                self.sim = Simulation(fixture, hull_id=hull, loadout_id="cargo_pod")
                ship = self.sim.primary_ship
                ship.systems.cargo_kg = ship.systems.cargo_cap_kg - 12
                ship.systems.main_fuel_kg -= 4
                ship.systems.drive_temp_k += 5
                self.sim.step()
                self.restore()
                restored = self.sim.primary_ship
                self.assertEqual(restored.systems.hull_id, hull)
                self.assertEqual(restored.systems.loadout_id, "cargo_pod")
                self.assertEqual(restored.motion.inertia_diag, ship.motion.inertia_diag)
                for field in ("mass_kg", "main_fuel_kg", "cargo_cap_kg", "cargo_kg", "drive_temp_k"):
                    self.assertEqual(getattr(restored.systems, field), getattr(ship.systems, field), field)
                if fixture == "after_silence_01":
                    self.assertEqual(self.sim.ships["resolute"].systems.hull_id, "heavy_tug")


class EscortTests(WatchCase):
    def test_transient_support_claim_interrupts_delegation(self):
        for already_pending in (True, False):
            with self.subTest(already_pending=already_pending):
                self.start("tactical_watch_01")
                self.act("annotate")
                batch = [packet(self.sim, "o", "claim", seat="ops"),
                         packet(self.sim, "o", "release", seat="ops")]
                batch[-1][1]["seq"] += 1
                if already_pending:
                    self.act("inspect", settle=False)
                else:
                    batch.insert(0, packet(self.sim, "t", "tactical", action="inspect", serial=self.view["serial"]))
                acks, events = self.sim.step(batch)
                self.assertEqual([a["status"] for a in acks[-2:]], ["accepted", "accepted"])
                if already_pending:
                    self.assertTrue(any(e["reason"] == "tactical_result" and e["cancelled"] for e in events))
                else:
                    self.assertEqual(acks[0]["reason"], "wrong_seat")
                self.assertIsNone(self.sim.operation.pending)
                self.assertEqual(self.sim.operation.results["cost"], 0)
                self.assertEqual(self.view["step"], 2)
                self.act("inspect")
                self.assertEqual(self.sim.operation.results["cost"], 1)

    def test_berth_receipt_waits_for_service_and_survives_late_report(self):
        self.start("tactical_escort_01")
        self.do("pier", "lark_17")
        self.wait_until(lambda: self.sim.operation._distance(self.sim) == 0)
        self.assertFalse(self.sim.operation.results["arrived"])
        self.assertEqual(self.sim.operation.results["disembarked"], 0)
        self.act("support", settle=False)
        receipts = []
        while self.sim.operation.pending:
            _, events = self.sim.step()
            receipts.extend(e for e in events if e["reason"] == "civilian_berthed")
        self.assertEqual([r["disembarked"] for r in receipts], [18])
        self.assertEqual(self.sim.operation.results["arrival_tick"], self.sim.tick)
        self.act("rotate")
        self.restore()
        self.send("claim", seat="tactical")
        for _ in range(180):
            _, events = self.sim.step()
            self.assertFalse(any(e["reason"] == "civilian_berthed" for e in events))
        self.assertEqual(self.sim._find_contact("lark_17")["position_m"],
                         self.sim._find_contact("pier")["position_m"])
        self.assertEqual(self.sim._find_contact("lark_17")["velocity_mps"], [0, 0, 0])
        self.act("deliver")
        self.assertEqual(self.sim.debrief["tactical"]["disembarked"], 18)
        self.assertEqual(self.sim.outcome, "SUCCESS")

    def test_incident_timeout_precedes_relief_and_delayed_report(self):
        self.start("tactical_escort_01")
        self.do("pier", "lark_17")
        self.sim.operation.incident_deadline = self.sim.tick + 1
        self.act("relief", denied="watch_complete")
        self.assertEqual(self.sim.outcome, "FAILED")
        self.start("tactical_escort_01")
        self.do("pier", "lark_17")
        self.act("support", settle=False)
        self.sim.operation.incident_deadline = self.sim.operation.pending["until"]
        self.wait_until(lambda: self.sim.finished)
        self.assertEqual(self.sim.outcome, "FAILED")
        self.assertEqual(self.sim.debrief["tactical"]["reserve"], 3)
        self.assertIsNone(self.sim.operation.pending)

    def test_legacy_crossing_is_not_presented_as_a_new_passenger_receipt(self):
        self.start("tactical_escort_01")
        self.do("pier", "lark_17", "support", "rotate")
        self.wait_until(lambda: self.sim.operation.results["arrived"])
        self.act("deliver")
        checkpoint = self.sim.export_checkpoint(continuous=True)
        for record in (checkpoint["operation"]["results"], checkpoint["debrief"]["tactical"]):
            del record["arrival_tick"], record["disembarked"]
        self.sim = Simulation.from_checkpoint(checkpoint)
        self.assertEqual(self.sim.outcome, "SUCCESS")
        metrics = dict(self.view["metrics"])
        self.assertIn("18 on record", metrics["Civilian"])
        self.assertIn("unverified", metrics["Passage"])
        self.assertNotIn("disembarked", self.sim.debrief["tactical"])

    def test_civilian_travels_with_two_real_roles_and_receipt_survives(self):
        self.start("tactical_escort_01")
        self.send("claim", "pilot", seat="helm")
        self.act("pier", denied="wrong_seat")
        self.act("pier", "pilot")
        self.act("lark_71", denied="manifest_mismatch")
        self.act("lark_17")
        self.assertEqual(self.sim.primary_ship.cic_pins[0]["target_id"], "lark_17")
        self.do("support", "rotate")
        self.act("deliver", "pilot", denied="choice_unavailable")
        self.wait_until(lambda: self.sim.operation.results["arrived"])
        self.assertGreater(self.sim._find_contact("lark_17")["position_m"][0], 62)
        self.act("deliver", "pilot")
        self.assertEqual(self.sim.outcome, "SUCCESS")
        self.assertEqual(self.sim.debrief["tactical"]["people"], 18)
        self.restore()
        self.assertEqual(self.sim.debrief["tactical"]["duty"], "delivered")

    def test_alternate_endings(self):
        for actions, outcome in [(("relief", "handover"), "PARTIAL"),
                                 (("withdraw", "authorise"), "WITHDRAWN"),
                                 (("support", "limited"), "PARTIAL")]:
            self.start("tactical_escort_01", solo=True)
            self.do("pier", "lark_17", *actions)
            if actions[-1] == "limited":
                self.wait_until(lambda: self.sim.operation.results["arrived"])
                self.act("deliver")
            self.assertEqual(self.sim.outcome, outcome)
        self.start("tactical_escort_01")
        self.do("haven", "lark_17")
        self.sim.operation.incident_deadline = self.sim.tick + 1
        self.sim.step()
        self.assertEqual(self.sim.outcome, "FAILED")
        self.assertEqual(self.sim.debrief["tactical"]["people"], 0)

    def test_bookmark_and_actual_release(self):
        for choice in ("inspect", "delegate"):
            self.start("tactical_watch_01")
            self.do("annotate", choice)
            ev = self.act("bookmark")
            mark, = [e for e in ev if e["reason"] == "tactical_bookmark"]
            self.assertEqual(mark["tick"], self.sim.operation.results["bookmark"])
            self.assertFalse(self.sim.finished)
            self.send("release", seat="tactical")
            self.assertEqual(self.sim.outcome, "WATCH_RETURNED")
            self.assertTrue(self.sim.primary_ship.watch_officers.is_active("tactical"))
            self.assertEqual(self.sim.debrief["tactical"]["cost"], 1)
            self.send("claim", "replacement", seat="tactical")
            self.assertFalse(self.sim.primary_ship.watch_officers.is_active("tactical"))


class GatewayTests(unittest.TestCase):
    def test_per_principal_projection_and_permissions(self):
        async def run():
            sim = Simulation(QUALIFICATION, solo_mode=False)
            with FlightServer(sim, 0, wire_version=3) as server:
                thread = threading.Thread(target=server.run, daemon=True)
                thread.start()
                gw = ShipApiGateway("127.0.0.1", server.address[1], web_port=0)
                try:
                    _, port = await gw.start()
                    sid = sim.primary_ship_id
                    base = f"http://127.0.0.1:{port}/api/v1/ships/{sid}/"
                    def issue(scope):
                        return gw.registry.issue_token(label=scope, ships=[sid], scopes=[scope]).token
                    officer, observer, other = issue("seat:tactical"), issue("observer"), issue("seat:ops")

                    async def request(token, endpoint, payload=None):
                        method = "POST" if payload is not None else "GET"
                        status, _, data = await asyncio.to_thread(http_json, base + endpoint,
                                                                 method=method, token=token, body=payload)
                        return status, data
                    _, claim = await request(officer, "seats/tactical/claim", {})
                    self.assertTrue(claim["ok"], claim)
                    _, section = await request(officer, "sections/tactical")
                    self.assertEqual(section["control_session"], claim["ack"]["session"])
                    _, other_section = await request(observer, "sections/tactical")
                    self.assertIsNone(other_section["control_session"])
                    payload = {"type": "tactical", "action": "check_in", "serial": 1}
                    for token in (observer, other):
                        self.assertEqual((await request(token, "actions", payload))[0], 403)
                        self.assertEqual((await request(token, "shipos", {"line": "tactical 1 check_in"}))[0], 403)
                    _, res = await request(officer, "actions", payload)
                    self.assertTrue(res["ok"], res)
                    _, res = await request(officer, "actions", payload)
                    self.assertEqual(res["ack"]["reason"], "stale_decision")
                finally:
                    await gw.close()
                    server.stop()
                    thread.join(timeout=3)
        asyncio.run(run())
