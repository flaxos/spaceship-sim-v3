import json
from pathlib import Path
import tempfile
import threading
import unittest

from flight_lab.replay import replay
from flight_lab.server import FlightServer
from flight_lab.shipos_cli import ShipOSClient
from flight_lab.simulation import Simulation
from flight_lab.wire import VERSION_V3
from tools.agy_crew_agent import validate_crew_command


def _cmd(sim, sess, seq, kind, **fields):
    msg = {"v": 2, "type": kind, "epoch": sim.epoch, "session": sess, "seq": seq, "seen_tick": sim.tick}
    if kind in ("input", "arm"):
        msg = {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0], **msg}
    msg.update(fields)
    return sess, msg


class Sprint25CommandAndWatchOfficersTests(unittest.TestCase):
    def test_four_seat_ownership_and_emergency_override_yield(self):
        # 1..3 seat legacy scenario rejects command seat cleanly
        legacy = Simulation("last_berth_01", epoch="leg25", solo_mode=False)
        acks_leg, _ = legacy.step([_cmd(legacy, "c", 1, "claim", seat="command")])
        self.assertEqual(acks_leg[0]["reason"], "unknown_seat")

        # 4-seat encounter_01 arbitrates command seat and scoped emergency overrides
        sim = Simulation("encounter_01", epoch="cmd25", solo_mode=False)
        self.assertIn("command", sim.snapshot()["enabled_seats"])

        acks, _ = sim.step([
            _cmd(sim, "c", 1, "claim", seat="command"),
            _cmd(sim, "h", 1, "claim", seat="helm"),
        ])
        self.assertEqual([a["reason"] for a in acks], ["claimed", "claimed"])

        # Command cannot issue engineering action without delegate override active
        acks_deny, _ = sim.step([
            _cmd(sim, "c", 2, "engineering", action="reactor_cap", params={"fraction": 0.55}),
        ])
        self.assertEqual(acks_deny[0]["reason"], "wrong_seat")

        # Enable engineering override -> Command can now cap reactor power
        acks_ovr, _ = sim.step([
            _cmd(sim, "c", 3, "command", action="override_delegate", params={"seat": "engineering", "enabled": True}),
            _cmd(sim, "c", 4, "command", action="override_delegate", params={"seat": "ops", "enabled": True}),
        ])
        self.assertEqual([a["status"] for a in acks_ovr], ["accepted", "accepted"])
        acks_ok, _ = sim.step([
            _cmd(sim, "c", 5, "engineering", action="reactor_cap", params={"fraction": 0.55}),
        ])
        self.assertEqual(acks_ok[0]["status"], "accepted")
        self.assertAlmostEqual(sim.snapshot()["reactor_cap"], 0.55, places=6)

        # Human claim on engineering immediately revokes engineering override on exact tick
        acks_hum, _ = sim.step([
            _cmd(sim, "e", 1, "claim", seat="engineering"),
            _cmd(sim, "c", 6, "engineering", action="reactor_cap", params={"fraction": 0.30}),
            _cmd(sim, "c", 7, "command", action="override_delegate", params={"seat": "engineering", "enabled": True}),
        ])
        self.assertEqual([a["reason"] for a in acks_hum], ["claimed", "wrong_seat", "seat_claimed_by_human"])
        self.assertFalse(sim.snapshot()["command_overrides"]["engineering"])
        self.assertAlmostEqual(sim.snapshot()["reactor_cap"], 0.55, places=6)

        # Command disconnect clears remaining ops override automatically
        sim.step(disconnected=["c"])
        self.assertFalse(sim.snapshot()["command_overrides"]["ops"])

    def test_watch_officer_doctrines_determinism_and_human_yield(self):
        sim = Simulation("encounter_01", epoch="wo25", solo_mode=False)
        sim.step([_cmd(sim, "c", 1, "claim", seat="command")])
        acks, _ = sim.step([
            _cmd(sim, "c", 2, "watch_officer", seat="engineering", enabled=True, doctrine="STEALTH"),
            _cmd(sim, "c", 3, "watch_officer", seat="ops", enabled=True, doctrine="AGGRESSIVE"),
            _cmd(sim, "c", 4, "watch_officer", seat="helm", enabled=True, doctrine="CONSERVATIVE"),
        ])
        self.assertEqual([a["status"] for a in acks], ["accepted", "accepted", "accepted"])

        # Advance 45 ticks -> Watch-Officers configure stealth cooling, active AGGRESSIVE PDC/policy, & stabilize helm
        for _ in range(45):
            sim.step()
        snap = sim.snapshot()
        self.assertFalse(snap["radiator_deployed"])
        self.assertEqual(snap["sensor_mode"], "ACTIVE")
        self.assertEqual(snap["pdc_mode"], "BOTH")
        self.assertTrue(snap["watch_officers"]["engineering"]["active"])
        self.assertTrue(snap["watch_officers"]["ops"]["active"])
        self.assertTrue(snap["watch_officers"]["helm"]["active"])

        # Instant human claim yield on ops
        acks_claim, ev_claim = sim.step([_cmd(sim, "o", 1, "claim", seat="ops")])
        self.assertEqual(acks_claim[0]["reason"], "claimed")
        self.assertTrue(any(e["reason"] == "watch_officer_yielded" and e.get("seat") == "ops" for e in ev_claim))
        self.assertFalse(sim.snapshot()["watch_officers"]["ops"]["active"])

        # Verify command Watch-Officer alert condition & checkpoint round-trip
        sim.step([
            _cmd(sim, "c", 5, "command", action="dc_priority", params={"deck": "ops_deck"}),
            _cmd(sim, "c", 6, "command", action="battle_stations", params={"condition": "RED"}),
        ])
        ckpt = sim.export_checkpoint(continuous=True)
        restored = Simulation.from_checkpoint(ckpt, solo_mode=False, epoch="wo25")
        rs = restored.snapshot()
        self.assertEqual(rs["alert_condition"], "RED")
        self.assertEqual(rs["dc_priority_deck"], "ops_deck")
        self.assertTrue(rs["watch_officers"]["engineering"]["enabled"])
        self.assertEqual(rs["watch_officers"]["ops"]["doctrine"], "AGGRESSIVE")

    def test_agy_crew_agent_command_seat_and_live_wire_v3_replay(self):
        self.assertEqual(validate_crew_command("command", "alert red"), "alert red")
        self.assertEqual(validate_crew_command("command", "watch ops on stealth"), "watch ops on stealth")
        with self.assertRaisesRegex(ValueError, "disallowed_crew_command:command:arm"):
            validate_crew_command("command", "arm")
        with self.assertRaisesRegex(ValueError, "crew_agent_helm_forbidden"):
            validate_crew_command("helm", "arm")

        sim = Simulation("encounter_01", epoch="wire25", solo_mode=False)
        with tempfile.TemporaryDirectory() as tmp:
            trace = Path(tmp) / "s25.jsonl"
            with open(trace, "w", encoding="utf-8") as tf, FlightServer(sim, trace=tf, wire_version=VERSION_V3) as srv:
                t = threading.Thread(target=srv.run, daemon=True)
                t.start()
                cli = ShipOSClient("127.0.0.1", srv.address[1])
                try:
                    ack1, _ = cli.run_line("claim command")
                    self.assertEqual(ack1["status"], "accepted")
                    ack2, _ = cli.run_line("alert red")
                    self.assertEqual(ack2["status"], "accepted")
                    ack3, _ = cli.run_line("dcprio engineering")
                    self.assertEqual(ack3["status"], "accepted")
                    ack4, _ = cli.run_line("watch ops on stealth")
                    self.assertEqual(ack4["status"], "accepted")
                    ack5, _ = cli.run_line("hail corsair_01 Stand down for inspection")
                    self.assertEqual(ack5["status"], "accepted")
                    snap = cli.poll(0.15) or cli.latest
                    self.assertEqual(snap["alert_condition"], "RED")
                    self.assertEqual(snap["dc_priority_deck"], "engineering")
                    self.assertTrue(snap["watch_officers"]["ops"]["enabled"])
                    self.assertEqual(snap["watch_officers"]["ops"]["doctrine"], "STEALTH")
                finally:
                    cli.close()
                    srv.stop()
                    t.join(timeout=2.0)
            self.assertGreater(replay(trace), 5)
            rows = [json.loads(line) for line in trace.read_text(encoding="utf-8").splitlines() if line.strip()]
            self.assertEqual(rows[-1]["snapshot"]["alert_condition"], "RED")
