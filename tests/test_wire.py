import io
import json
import selectors
import socket
import time
import unittest
from unittest.mock import patch

from flight_lab.server import (
    FlightServer,
    MAX_PEERS,
    MAX_PENDING_REQUESTS,
    MAX_QUEUED_BYTES,
    Peer,
    STALL_TIMEOUT_S,
)
from flight_lab.wire import FrameError, LineBuffer, MAX_LINE_BYTES, invalid_command_reason, send_frame


def request(session="test", seq=1, message_type="input", **fields):
    record = {"v": 1, "type": message_type, "epoch": "epoch", "session": session, "seq": seq, "seen_tick": 0}
    if message_type in ("input", "arm"):
        record.update(throttle=0, rate=[0, 0, 0], translation=[0, 0, 0])
    return {**record, **fields}


class Frames(unittest.TestCase):
    def test_fragmentation_and_multiple_records(self):
        buffer = LineBuffer()
        data = '{"name":"Hélm"}\n{"v":1}\n'.encode()
        first = data.index(b"\xc3") + 1
        self.assertEqual(list(buffer.feed(data[:first])), [])
        self.assertEqual([record for record, _ in buffer.feed(data[first:])], [{"name": "Hélm"}, {"v": 1}])

    def test_exact_limit_and_overflow_with_or_without_newline(self):
        frame = send_frame({"value": "x" * (MAX_LINE_BYTES - len(b'{"value":""}'))})
        self.assertEqual(len(frame), MAX_LINE_BYTES + 1)
        buffer = LineBuffer()
        self.assertEqual(list(buffer.feed(frame[:-1])), [])
        self.assertEqual(len(list(buffer.feed(b"\n"))), 1)
        for too_long in (frame[:-1] + b"x", frame[:-1] + b"x\n"):
            with self.subTest(length=len(too_long)), self.assertRaises(FrameError):
                list(LineBuffer().feed(too_long))

    def test_unreadable_frames(self):
        for data in (b"\n", b"{} trailing\n", b"[]\n", b"null\n", b'{"x":"\xff"}\n',
                     b'{"v":1,"v":2}\n', b'{"outer":{"x":1,"x":2}}\n'):
            with self.subTest(data=data), self.assertRaises(FrameError):
                list(LineBuffer().feed(data))
        with self.assertRaises(ValueError):
            send_frame({"value": float("nan")})

    def test_strict_request_schema_and_boundaries(self):
        for kind in ("claim", "release", "input", "cut", "arm"):
            self.assertIsNone(invalid_command_reason(request(message_type=kind)))
        self.assertIsNone(invalid_command_reason(request(throttle=1, translation=[-1, 0, 1], rate=[1, 1, 1])))
        cases = [
            ({"v": 2}, "unsupported_version"), ({"v": True}, "unsupported_version"),
            ({"type": []}, "unknown_request"), ({"type": "reset"}, "unknown_request"),
            ({"role": "pilot"}, "unknown_fields"), ({"effective_tick": 11}, "unknown_fields"),
            ({"epoch": 1}, "invalid_epoch"), ({"session": ""}, "invalid_session"),
            ({"seq": True}, "invalid_sequence"), ({"seq": 0}, "invalid_sequence"),
            ({"seq": 1.0}, "invalid_sequence"), ({"seen_tick": -1}, "invalid_seen_tick"),
            ({"seen_tick": 0.0}, "invalid_seen_tick"), ({"throttle": True}, "invalid_throttle"),
            ({"throttle": 1.01}, "invalid_throttle"), ({"throttle": -0.01}, "invalid_throttle"),
            ({"throttle": float("nan")}, "invalid_throttle"),
            ({"rate": [0, float("inf"), 0]}, "invalid_rate"),
            ({"rate": [0, 2 ** 1000, 0]}, "invalid_rate"), ({"rate": [0, False, 0]}, "invalid_rate"),
            ({"translation": [0, 0]}, "invalid_translation"),
            ({"translation": [0, 0, -1.01]}, "invalid_translation"),
        ]
        for fields, reason in cases:
            with self.subTest(fields=fields):
                self.assertEqual(invalid_command_reason(request(**fields)), reason)
        missing = request()
        del missing["throttle"]
        self.assertEqual(invalid_command_reason(missing), "missing_fields")


class StubFlight:
    """Record the transport inputs without depending on pilot or fixture rules."""

    epoch = "epoch"

    def __init__(self):
        self.tick = 0
        self.owner = None
        self.last_refresh_tick = None
        self.steps = []

    def snapshot(self):
        return {"v": 1, "type": "snapshot", "epoch": self.epoch, "tick": self.tick,
                "revision": self.tick, "fixture": "test", "seed": 0}

    def step(self, commands, disconnected, *, wall_expired, backlog):
        self.tick += 1
        self.steps.append((commands, disconnected, wall_expired, backlog))
        if wall_expired or backlog or self.owner in disconnected:
            self.owner = None
            self.last_refresh_tick = None
        acks = []
        for session, record in commands:
            reason, status = "test", "accepted"
            kind = record["type"]
            if record["session"] != session:
                reason, status = "wrong_session", "denied"
            elif kind == "invalid":
                reason, status = record["reason"], "denied"
            elif kind == "claim":
                self.owner = session
                self.last_refresh_tick = self.tick
            acks.append({"v": 1, "type": "ack", "epoch": self.epoch, "session": session,
                         "seq": record["seq"], "request_type": record.get("request_type", kind), "tick": self.tick,
                         "revision": self.tick, "reason": reason, "status": status})
        return acks, []


class Transport(unittest.TestCase):
    def setUp(self):
        self.flight = StubFlight()
        self.trace = io.StringIO()
        self.stats = io.StringIO()
        self.server = self.enterContext(FlightServer(self.flight, trace=self.trace, stats=self.stats))

    def connect(self):
        client = self.enterContext(socket.create_connection(self.server.address, timeout=1))
        self.server._poll(1)
        self.server._poll(1)
        records = self.enterContext(client.makefile("rb"))
        hello = json.loads(records.readline())
        initial = json.loads(records.readline())
        self.assertEqual((hello["type"], initial["type"]), ("hello", "snapshot"))
        self.assertEqual(initial["session"], hello["session"])
        self.assertEqual(initial["role"], "observer")
        return client, records, hello["session"]

    def tick(self, debt=0.0):
        self.server._poll(1)
        self.server._advance(time.monotonic(), debt)
        self.server._poll(0)

    def test_loopback_safe_schema_denial_and_bound_identity(self):
        self.assertEqual(self.server.address[0], "127.0.0.1")
        client, records, session = self.connect()
        _, _, other = self.connect()
        self.assertNotEqual(session, other)
        claimed = request(session, 1, "claim")
        nan = request(session, 2, throttle=float("nan"))
        overflow = json.dumps(request(session, 3, rate=[0, 773, 0])).replace("[0, 773, 0]", "[0, 1e400, 0]")
        unsupported = request(session, 4, v=2)
        wrong = request(other, 5, "cut")
        client.sendall(send_frame(claimed) + json.dumps(nan).encode() + b"\n" +
                       overflow.encode() + b"\n" + send_frame(unsupported) + send_frame(wrong))
        self.tick()
        acks = [json.loads(records.readline()) for _ in range(5)]
        self.assertEqual([ack["seq"] for ack in acks], [1, 2, 3, 4, 5])
        self.assertEqual([ack["reason"] for ack in acks],
                         ["test", "invalid_throttle", "invalid_rate", "unsupported_version", "wrong_session"])
        self.assertTrue(all(ack["session"] == session for ack in acks))
        self.assertEqual(json.loads(records.readline())["role"], "pilot")
        accepted, invalid_throttle, invalid_rate, wrong_session = self.flight.steps[-1][0]
        self.assertEqual(accepted, (session, claimed))
        self.assertEqual(wrong_session, (session, wrong))
        self.assertEqual(invalid_throttle, (session, {
            "v": 1, "type": "invalid", "epoch": "epoch", "session": session, "seq": 2, "seen_tick": 0,
            "request_type": "input", "reason": "invalid_throttle",
        }))
        self.assertEqual(invalid_rate[1]["type"], "invalid")
        row = json.loads(self.trace.getvalue())
        self.assertEqual(row["acks"], [*acks[:3], acks[4]])
        self.assertEqual(row["wire_acks"], [acks[3]])
        self.assertEqual(row["rejected"][0]["session"], session)
        self.assertIn("NaN", row["rejected"][0]["raw"])

    def test_bad_framing_drops_queued_input_before_boundary(self):
        client, records, session = self.connect()
        client.sendall(send_frame(request(session)) + b'{"v":1,"v":1}\n')
        self.tick()
        self.assertEqual(records.read(), b"")
        self.assertEqual(self.flight.steps[-1][0], [])

    def test_early_disconnect_discards_pending_input_and_reconnects_as_observer(self):
        client, records, session = self.connect()
        client.sendall(send_frame(request(session, message_type="claim")))
        self.tick()
        json.loads(records.readline())
        json.loads(records.readline())
        client.sendall(send_frame(request(session, 2)))
        client.shutdown(socket.SHUT_WR)
        self.tick()
        self.assertEqual(self.flight.steps[-1][:2], ([], [session]))
        self.assertIsNone(self.flight.owner)
        _, _, fresh = self.connect()
        self.assertNotEqual(fresh, session)

    def test_connection_and_input_flood_limits(self):
        client, records, session = self.connect()
        for _ in range(MAX_PEERS - 1):
            self.connect()
        extra = self.enterContext(socket.create_connection(self.server.address, timeout=1))
        self.server._poll(1)
        self.assertEqual(extra.recv(1), b"")
        flood = b"".join(send_frame(request(session, seq=i, message_type="claim"))
                         for i in range(1, MAX_PENDING_REQUESTS + 2))
        client.sendall(flood)
        self.tick()
        self.assertEqual(records.read(), b"")
        self.assertEqual(self.flight.steps[-1][0], [])
        self.assertEqual(len(self.server.peers), MAX_PEERS - 1)

    def test_only_whole_unsent_ordinary_poses_are_superseded(self):
        _, _, session = self.connect()
        peer = self.server.peers[session]
        self.server._queue(peer, {"type": "snapshot", "revision": 3}, replaceable=True)
        peer.output[0].offset = 1
        self.server._queue(peer, {"type": "snapshot", "revision": 4})
        self.server._queue(peer, {"type": "snapshot", "revision": 6}, replaceable=True)
        self.server._queue(peer, {"type": "ack", "revision": 7})
        self.server._queue(peer, {"type": "snapshot", "revision": 9}, replaceable=True)
        self.assertEqual([json.loads(item.data)["revision"] for item in peer.output], [3, 4, 7, 9])
        self.assertEqual(peer.output_bytes, sum(len(item.data) for item in peer.output))

    def test_stalled_reader_disconnects_before_boundary_without_blocking_other_peer(self):
        sender, receiver = socket.socketpair()
        self.enterContext(sender)
        self.enterContext(receiver)
        sender.setblocking(False)
        sender.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
        with self.assertRaises(BlockingIOError):
            while True:
                sender.send(b"x" * 4096)
        peer = Peer(sender, "stalled", has_stepped=True)
        self.server.peers[peer.session] = peer
        self.server.selector.register(sender, selectors.EVENT_READ, peer)
        self.flight.owner = peer.session
        healthy, records, healthy_session = self.connect()
        self.server._queue(peer, {"type": "ack", "seq": 1})
        self.server._flush(peer)
        self.assertEqual(peer.output[0].offset, 0)
        healthy.sendall(send_frame(request(healthy_session, message_type="claim")))
        self.server._poll(1)
        self.server._advance(peer.send_progress_at + STALL_TIMEOUT_S + 0.01, 0.0)
        self.server._poll(0)
        self.assertEqual(json.loads(records.readline())["status"], "accepted")
        self.assertEqual(self.flight.steps[-1][1], [peer.session])
        self.assertEqual(self.flight.owner, healthy_session)

    def test_reliable_output_overflow_drops_instead_of_discarding_acks(self):
        _, records, session = self.connect()
        peer = self.server.peers[session]
        ack = {"type": "ack", "reason": "x" * (MAX_LINE_BYTES // 2)}
        count = MAX_QUEUED_BYTES // len(send_frame(ack))
        for _ in range(count):
            self.server._queue(peer, ack)
        self.assertEqual(len(peer.output), count)
        self.server._queue(peer, ack)
        self.assertNotIn(session, self.server.peers)
        self.assertEqual(records.read(), b"")

    def test_wall_expiry_is_passed_at_next_boundary(self):
        client, _, session = self.connect()
        client.sendall(send_frame(request(session, message_type="claim")))
        self.tick()
        applied = self.server.last_refresh_at
        self.server._advance(applied + 0.249, 0.0)
        self.assertFalse(self.flight.steps[-1][2])
        self.server._advance(applied + 0.251, 0.0)
        self.assertTrue(self.flight.steps[-1][2])
        self.assertIsNone(self.server.last_refresh_at)
        self.assertTrue(json.loads(self.trace.getvalue().splitlines()[-1])["wall_expired"])

    def test_monotonic_scheduler_catches_up_without_skipping_boundaries(self):
        clock = 100.0
        polls = []

        def poll(timeout):
            nonlocal clock
            clock += timeout + (0.30 if not polls else 0)
            polls.append(timeout)

        with (patch("flight_lab.server.time.monotonic", side_effect=lambda: clock),
              patch.object(self.server, "_poll", poll), patch("flight_lab.server.sys.stderr", io.StringIO())):
            self.server.run(max_ticks=24)
        rows = [json.loads(line) for line in self.trace.getvalue().splitlines()]
        self.assertEqual([row["tick"] for row in rows], list(range(1, 25)))
        self.assertTrue(rows[0]["backlog"])
        self.assertFalse(rows[-1]["backlog"])
        self.assertEqual(polls[1], 0)
        self.assertAlmostEqual(clock, 100.4)
        stats = json.loads(self.stats.getvalue())
        self.assertEqual(stats["ticks"], 24)
        self.assertAlmostEqual(stats["max_debt_s"], 0.30)
        self.assertAlmostEqual(stats["debt_windows"][0]["max_debt_s"], 0.30)


if __name__ == "__main__":
    unittest.main()
