import contextlib
import json
import socket
import tempfile
import time
import unittest

from flight_lab.motion import norm, sub
from flight_lab.replay import replay
from flight_lab.server import FlightServer
from flight_lab.simulation import Simulation


class TetherTests(unittest.TestCase):
    def test_tether_attach_haul_overload_snap_and_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            trace_path = f"{tmp}/tether_server.jsonl"
            sim = Simulation("rescue_01", epoch="tet1", solo_mode=False)
            with open(trace_path, "w", encoding="utf-8") as trace_f:
                with contextlib.ExitStack() as stack:
                    server = stack.enter_context(FlightServer(sim, trace=trace_f))
                    client = stack.enter_context(socket.create_connection(server.address, timeout=2))
                    eng_cli = stack.enter_context(socket.create_connection(server.address, timeout=2))
                    client.setblocking(False)
                    eng_cli.setblocking(False)
                    server._poll(0.05)
                    sessions = list(server.peers)
                    h_sess, e_sess = sessions[0], sessions[1]
                    seqs = {h_sess: 0, e_sess: 0}
                    clock = [time.monotonic()]

                    def drain():
                        server._poll(0.0)
                        for sock in (client, eng_cli):
                            while True:
                                try:
                                    if not sock.recv(65536):
                                        break
                                except BlockingIOError:
                                    break

                    def step_idle(n=1):
                        for _ in range(n):
                            clock[0] += 1.0 / 60.0
                            server._poll(0.0)
                            server._advance(clock[0], 0.0)
                            drain()

                    def send(sock, sess, kind, **fields):
                        seqs[sess] += 1
                        msg = {"v": 2, "type": kind, "epoch": sim.epoch, "session": sess, "seq": seqs[sess], "seen_tick": sim.tick}
                        if kind in ("input", "arm"):
                            msg = {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0], **msg}
                        msg.update(fields)
                        sock.sendall((json.dumps(msg) + "\n").encode())
                        clock[0] += 1.0 / 60.0
                        server._poll(0.01)
                        res = server._advance(clock[0], 0.0)
                        drain()
                        return res

                    send(client, h_sess, "claim", seat="helm")
                    send(eng_cli, e_sess, "claim", seat="engineering")

                    # Too far initially & cross-seat denied
                    send(client, h_sess, "tether", action="attach", target_id="strander_01")
                    self.assertEqual(sim.tether.state, "FREE")
                    send(eng_cli, e_sess, "tether", action="attach", target_id="strander_01")
                    self.assertEqual(sim.tether.state, "FREE")

                    # Fly honestly via GOTO_TARGET into tether envelope (<= 22 m, <= 0.55 m/s)
                    send(client, h_sess, "input")
                    send(client, h_sess, "arm")
                    send(client, h_sess, "assist", mode="GOTO_TARGET", target_id="strander_01")
                    for _ in range(6000):
                        step_idle()
                        s = sim.snapshot()
                        if s["range_m"] <= 20.0 and s["speed_mps"] <= 0.45:
                            break
                    self.assertLessEqual(sim.snapshot()["range_m"], 20.0)

                    # Cut assist, attach physical tether
                    send(client, h_sess, "cut")
                    send(client, h_sess, "tether", action="attach", target_id="strander_01")
                    self.assertEqual(sim.tether.state, "ATTACHED")

                    # Gentle 0.25 tow burn pulls cable taut and moves strander symmetrically without snapping
                    strander = sim._find_contact("strander_01")
                    v0 = tuple(strander["velocity_mps"])
                    send(client, h_sess, "input")
                    send(client, h_sess, "arm")
                    for i in range(1800):
                        if i % 8 == 0:
                            send(client, h_sess, "input", throttle=0.25, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])
                        else:
                            step_idle()
                        if norm(sub(tuple(strander["velocity_mps"]), v0)) > 0.25 and sim.tether.last_tension_n > 20.0:
                            break
                    self.assertEqual(sim.tether.state, "ATTACHED")
                    self.assertGreater(norm(sub(tuple(strander["velocity_mps"]), v0)), 0.25)

                    # Full 1.0 burn exceeds max_tension_n (450 N) and snaps cable safely
                    for i in range(1800):
                        if i % 8 == 0:
                            send(client, h_sess, "input", throttle=1.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])
                        else:
                            step_idle()
                        if sim.tether.state == "SNAPPED":
                            break
                    self.assertEqual(sim.tether.state, "SNAPPED")

            replayed = replay(trace_path)
            self.assertGreater(replayed, 500)
