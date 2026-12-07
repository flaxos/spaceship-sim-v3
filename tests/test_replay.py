import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from flight_lab.engine import Flight
from flight_lab.replay import replay
from flight_lab.server import FlightServer
import socket


class ReplayTests(unittest.TestCase):
    def test_invalid_inputs_consume_sequence_without_motion_or_refresh(self):
        trace = io.StringIO()
        flight = Flight(epoch="test")
        with contextlib.ExitStack() as resources:
            server = resources.enter_context(FlightServer(flight, trace=trace))
            peer = resources.enter_context(socket.create_connection(server.address, timeout=2))
            server._poll(.1)
            session = next(iter(server.peers))
            for seq, kind in enumerate(("claim", "input", "arm", "input"), 1):
                message = dict(v=1, epoch="test", session=session, seq=seq, type=kind, seen_tick=flight.tick)
                if kind != "claim":
                    message.update(throttle=0, translation=[0]*3, rate=[0]*3)
                packet = json.dumps(message) + "\n"
                if seq == 4:
                    broken = {**message, "throttle": 2, "seq": 5}
                    invalid = {**message, "v": 2}
                    # The connection is bound and seq 5 is attributable. Seq 4
                    # arriving afterwards must be replayed; neither refreshes.
                    packet = "\n".join(map(json.dumps, (broken, invalid, {**message, "throttle": 1}))) + "\n"
                peer.sendall(packet.encode())
                server._poll(.1)
                server._advance(seq/60, 0)
        rows = [json.loads(line) for line in trace.getvalue().splitlines()]
        self.assertEqual([a["reason"] for a in rows[-1]["acks"]], ["invalid_throttle", "replayed"])
        self.assertEqual(rows[-1]["wire_acks"][0]["reason"], "unsupported_version")
        self.assertEqual(flight.last_refresh_tick, 3)
        self.assertEqual(flight.delivered, 0)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"flight.jsonl"
            path.write_text(trace.getvalue())
            self.assertEqual(replay(path), 4)
            rows[-1]["wire_acks"][0]["reason"] = "wrong_session"
            path.write_text("\n".join(map(json.dumps, rows)))
            with self.assertRaisesRegex(ValueError, "first difference tick 4 wire_acks"):
                replay(path)
