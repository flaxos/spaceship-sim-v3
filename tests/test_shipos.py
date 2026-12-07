import contextlib
import io
import json
import tempfile
from pathlib import Path
import unittest

from flight_lab.replay import replay
from flight_lab.server import FlightServer
from flight_lab.shipos import parse_line
from flight_lab.shipos_cli import ShipOSClient
from flight_lab.simulation import Simulation


class ShipOSTests(unittest.TestCase):
    def test_parser_guards(self):
        self.assertEqual(parse_line("goto approach_beacon"), ("assist", {"mode": "GOTO_TARGET", "target_id": "approach_beacon"}, "helm"))
        self.assertEqual(parse_line("power 50"), ("engineering", {"action": "reactor_cap", "params": {"fraction": 0.5}}, "engineering"))
        with self.assertRaises(ValueError):
            parse_line("x" * 300)
        with self.assertRaises(ValueError):
            parse_line("power 150")
        with self.assertRaises(ValueError):
            parse_line("bogus_cmd")

    def test_shipos_cli_authority_parity_and_replay(self):
        trace = io.StringIO()
        sim = Simulation("flight_lab_02", epoch="s2shipos")
        with contextlib.ExitStack() as stack:
            server = stack.enter_context(FlightServer(sim, trace=trace))
            import threading
            stop = threading.Event()

            def pump():
                while not stop.is_set():
                    server._poll(0.01)
                    server._advance(0.0, 0.0)

            # Use explicit single-threaded pumping around client requests instead
            client = stack.enter_context(
                __import__("socket").create_connection(server.address, timeout=2)
            )
            server._poll(0.1)
            session = next(iter(server.peers))

            def send_and_step(line):
                seq = getattr(self, "_seq", 0) + 1
                self._seq = seq
                msg = {"v": 2, "type": "shipos", "epoch": "s2shipos", "session": session,
                       "seq": seq, "seen_tick": sim.tick, "line": line}
                client.sendall((json.dumps(msg) + "\n").encode())
                server._poll(0.1)
                return server._advance(seq / 60.0, 0.0)

            # Observer denied helm/eng commands
            send_and_step("goto approach_beacon")
            send_and_step("claim helm")
            send_and_step("status")
            # Need neutral input before arming via ShipOS
            self._seq += 1
            client.sendall((json.dumps({
                "v": 2, "type": "input", "epoch": "s2shipos", "session": session,
                "seq": self._seq, "seen_tick": sim.tick,
                "throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0],
            }) + "\n").encode())
            server._poll(0.1)
            server._advance(0.1, 0.0)
            send_and_step("arm")
            send_and_step("power 40")
            send_and_step("goto approach_beacon")
            send_and_step("cut")

        rows = [json.loads(line) for line in trace.getvalue().splitlines()]
        self.assertEqual(rows[0]["acks"][0]["reason"], "unowned")
        self.assertEqual(rows[2]["events"][0]["reason"], "shipos_reply")
        self.assertIn("SCENARIO flight_lab_02", rows[2]["events"][0]["text"])
        self.assertEqual(rows[-2]["snapshot"]["assist_mode"], "GOTO_TARGET")
        self.assertAlmostEqual(rows[-2]["snapshot"]["reactor_cap"], 0.4)
        self.assertFalse(rows[-1]["snapshot"]["armed"])
        self.assertEqual(rows[-1]["snapshot"]["assist_mode"], "MANUAL")

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "s2.jsonl"
            p.write_text(trace.getvalue(), encoding="utf-8")
            summary = replay(p, return_summary=True)
            self.assertEqual(summary["ticks"], len(rows))
