import http.server
import json
from pathlib import Path
import socket
import tempfile
import threading
import time
import unittest

from flight_lab.engine import Flight
from flight_lab.nl_bridge import HttpJsonTranslator
from flight_lab.replay import replay
from flight_lab.server import FlightServer
from flight_lab.shipos_cli import ShipOSClient
from flight_lab.simulation import Simulation
from flight_lab.wire import KEYFRAME_INTERVAL, LineBuffer, VERSION_V3, apply_v3_frame, send_frame


class WireV3AndNlBridgeTests(unittest.TestCase):
    def test_v3_codec_lossless_backpressure_and_ship_switch(self):
        with self.assertRaisesRegex(ValueError, "Wire v=3"):
            FlightServer(Flight(), wire_version=VERSION_V3)

        sim = Simulation("skirmish_pvp_01", epoch="v3test", solo_mode=True)
        with FlightServer(sim, port=0, wire_version=VERSION_V3) as srv:
            port = srv.address[1]
            sock = socket.create_connection(("127.0.0.1", port), timeout=5.0)
            sock.settimeout(2.0)
            buf = LineBuffer()
            try:
                srv._poll(0.05)
                frames = []
                while len(frames) < 2:
                    srv._poll(0.02)
                    try:
                        data = sock.recv(16384)
                    except TimeoutError:
                        data = b""
                    if data:
                        for rec, _ in buf.feed(data):
                            frames.append(rec)
                hello, key0 = frames[0], frames[1]
                self.assertEqual(hello["v"], VERSION_V3)
                self.assertIn("static_meta", hello)
                self.assertEqual(hello["keyframe_interval"], KEYFRAME_INTERVAL)
                self.assertTrue(key0["keyframe"])
                # Static keys omitted from wire keyframe but reconstructed by apply_v3_frame
                self.assertNotIn("dry_mass_kg", key0)
                client_snap = apply_v3_frame(None, key0, hello["static_meta"])
                self.assertEqual(client_snap["dry_mass_kg"], sim.snapshot_for("rocinante")["dry_mass_kg"])
                self.assertEqual(client_snap["gravity_sources"], [])

                peer = next(iter(srv.peers.values()))
                # Step server enough ticks for periodic keyframes + deltas while simulating partial flush / replaceable drops
                for step_idx in range(1, 22):
                    if step_idx == 2:
                        sock.sendall(send_frame({
                            "v": VERSION_V3, "type": "claim", "epoch": sim.epoch,
                            "session": peer.session, "seq": 1, "seen_tick": sim.tick, "seat": "helm",
                        }))
                        sock.sendall(send_frame({
                            "v": VERSION_V3, "type": "input", "epoch": sim.epoch,
                            "session": peer.session, "seq": 2, "seen_tick": sim.tick,
                            "throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0],
                        }))
                    if step_idx == 3:
                        sock.sendall(send_frame({
                            "v": VERSION_V3, "type": "arm", "epoch": sim.epoch,
                            "session": peer.session, "seq": 3, "seen_tick": sim.tick,
                            "throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0],
                        }))
                    if step_idx == 4:
                        sock.sendall(send_frame({
                            "v": VERSION_V3, "type": "input", "epoch": sim.epoch,
                            "session": peer.session, "seq": 4, "seen_tick": sim.tick,
                            "throttle": 0.8, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.2],
                        }))
                    srv._poll(0.005)
                    srv._advance(time.monotonic(), 0.0)
                    # On steps 8..10 skip client socket drain to exercise server replaceable coalescing!
                    if step_idx not in (8, 9, 10):
                        srv._poll(0.01)

                # Now release helm and select_ship -> forces clean v3 keyframe on new ship
                sock.sendall(send_frame({
                    "v": VERSION_V3, "type": "release", "epoch": sim.epoch,
                    "session": peer.session, "seq": 5, "seen_tick": sim.tick, "seat": "helm",
                }))
                sock.sendall(send_frame({
                    "v": VERSION_V3, "type": "select_ship", "epoch": sim.epoch,
                    "session": peer.session, "seq": 6, "seen_tick": sim.tick, "ship_id": "opfor_corvette",
                }))
                for _ in range(6):
                    srv._poll(0.01)
                    srv._advance(time.monotonic(), 0.0)
                    srv._poll(0.01)

                sock.settimeout(0.2)
                delta_seen = 0
                switch_keyframes = 0
                while True:
                    try:
                        chunk = sock.recv(32768)
                    except TimeoutError:
                        break
                    if not chunk:
                        break
                    for rec, _ in buf.feed(chunk):
                        if rec["type"] == "snapshot_delta":
                            delta_seen += 1
                            client_snap = apply_v3_frame(client_snap, rec, hello["static_meta"])
                        elif rec["type"] == "snapshot":
                            client_snap = apply_v3_frame(client_snap, rec, hello["static_meta"])
                            if client_snap["ship_id"] == "opfor_corvette":
                                switch_keyframes += 1

                self.assertGreater(delta_seen, 0)
                self.assertGreater(switch_keyframes, 0)
                self.assertEqual(client_snap["ship_id"], "opfor_corvette")
                expected = sim.snapshot_for("opfor_corvette")
                for k in ("position_m", "velocity_mps", "q", "main_fuel_kg", "tracks", "gravity_sources"):
                    self.assertEqual(client_snap[k], expected[k])
                wstats = srv.wire_stats()
                self.assertGreater(wstats["wire_bytes_saved_pct"], 40.0)
            finally:
                sock.close()

    def test_async_http_nl_bridge_nonblocking_safe_and_replayable(self):
        with self.assertRaisesRegex(ValueError, "unsafe_nl_bridge_remote_endpoint"):
            HttpJsonTranslator("http://example.com:11434/api/chat")

        state = {"mode": "valid"}

        class MockLLMHandler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                _ = self.rfile.read(length)
                time.sleep(0.12)
                if state["mode"] == "unsafe":
                    content = json.dumps([{"kind": "eval_shell", "params": {"cmd": "rm -rf"}}])
                elif state["mode"] == "openai":
                    content = '```json\n[{"kind":"eng_policy","params":{"policy":"THERMAL_SAFE"},"summary":"Standby thermal"}]\n```'
                else:
                    content = json.dumps([{"kind": "engineering", "action": "reactor_cap", "params": {"fraction": 0.65}, "summary": "Cap reactor 65%"}])
                if "/api/chat" in self.path:
                    resp = {"message": {"role": "assistant", "content": content}}
                else:
                    resp = {"choices": [{"message": {"role": "assistant", "content": content}}]}
                body = json.dumps(resp).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args):
                return

        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), MockLLMHandler)
        srv_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        srv_thread.start()
        llm_port = httpd.server_address[1]

        with tempfile.TemporaryDirectory() as tmp:
            trace_path = Path(tmp) / "nl_server.jsonl"
            stats_path = Path(tmp) / "nl_stats.json"
            sim = Simulation("last_berth_01", epoch="nltest", solo_mode=True)
            translator = HttpJsonTranslator(f"http://127.0.0.1:{llm_port}/api/chat", model="qwen-test", timeout_s=2.0)

            with (trace_path.open("w", encoding="utf-8") as tf,
                  stats_path.open("w", encoding="utf-8") as sf,
                  FlightServer(sim, port=0, trace=tf, stats=sf, wire_version=VERSION_V3, async_nl_translator=translator) as fsrv):
                f_thread = threading.Thread(target=fsrv.run, kwargs={"max_ticks": 60}, daemon=True)
                f_thread.start()
                client = ShipOSClient("127.0.0.1", fsrv.address[1])
                try:
                    client.run_line("claim engineering")
                    ack, pending_rep = client.run_line("ask cap reactor to 65 percent")
                    self.assertEqual(ack["status"], "accepted")
                    self.assertIn("querying local advisor", pending_rep["text"])

                    # Wait up to 2.0 s for off-tick async draft event to arrive on-tick cleanly
                    deadline = time.monotonic() + 2.0
                    draft_evt = None
                    while time.monotonic() < deadline:
                        try:
                            client._pump_once()
                        except TimeoutError:
                            pass
                        cand = [e for e in client.events if e.get("reason") == "shipos_reply" and e.get("draft_id") == 1]
                        if cand:
                            draft_evt = cand[-1]
                            break
                        time.sleep(0.01)
                    self.assertIsNotNone(draft_evt, f"Missing async draft_id=1 event; got {client.events}")
                    self.assertAlmostEqual(sim.systems.reactor_cap, 1.0, places=6)

                    # Confirm draft -> reactor_cap updates cleanly on-tick
                    c_ack, c_rep = client.run_line("confirm")
                    self.assertEqual(c_ack["status"], "accepted")
                    self.assertIn("EXECUTED #1", c_rep["text"])
                    self.assertAlmostEqual(sim.systems.reactor_cap, 0.65, places=6)

                    # Also verify unsafe translator output is rejected cleanly on-tick without creating draft_id=2
                    state["mode"] = "unsafe"
                    client.run_line("ask run unsafe shell")
                    deadline = time.monotonic() + 2.0
                    rej_evt = None
                    while time.monotonic() < deadline:
                        try:
                            client._pump_once()
                        except TimeoutError:
                            pass
                        cand = [e for e in client.events if "unsafe_nl_bridge_action" in e.get("text", "")]
                        if cand:
                            rej_evt = cand[-1]
                            break
                        time.sleep(0.02)
                    self.assertIsNotNone(rej_evt)
                    self.assertEqual(sim.primary_ship.draft_seq, 1)
                finally:
                    client.close()
                    f_thread.join(timeout=5.0)

            stats = json.loads(stats_path.read_text(encoding="utf-8"))
            self.assertEqual(stats["backlog_ticks"], 0)
            self.assertLess(stats["max_debt_s"], 0.15)
            self.assertGreater(stats["wire"]["wire_bytes_saved_pct"], 40.0)

            # Shutdown mock HTTP server BEFORE replaying -> proves 100% deterministic offline replay of async LLM sessions!
            httpd.shutdown()
            httpd.server_close()
            replayed = replay(trace_path)
            self.assertEqual(replayed, 60)

        # Direct OpenAI-format extraction smoke check with separate mock server
        oai_httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), MockLLMHandler)
        oai_thread = threading.Thread(target=oai_httpd.serve_forever, daemon=True)
        oai_thread.start()
        try:
            state["mode"] = "openai"
            oai = HttpJsonTranslator(f"http://127.0.0.1:{oai_httpd.server_address[1]}/v1/chat/completions")
            res = oai("put standby in thermal", {"ship_id": "lab_ship"})
            self.assertEqual(res[0]["params"]["policy"], "THERMAL_SAFE")
        finally:
            oai_httpd.shutdown()
            oai_httpd.server_close()

    def test_shipos_cli_v3_and_ship_flag(self):
        sim = Simulation("fleet_coop_01", epoch="cli3", solo_mode=True)
        with FlightServer(sim, port=0, wire_version=VERSION_V3) as srv:
            th = threading.Thread(target=srv.run, kwargs={"max_ticks": 150}, daemon=True)
            th.start()
            cli = ShipOSClient("127.0.0.1", srv.address[1], ship_id="mule_tug")
            try:
                self.assertEqual(cli.version, VERSION_V3)
                self.assertEqual(cli.latest["ship_id"], "mule_tug")
                self.assertEqual(cli.latest["hull_id"], "heavy_tug")
                ack, rep = cli.run_line("status")
                self.assertEqual(ack["status"], "accepted")
                self.assertIn("mule_tug", rep["text"])
            finally:
                cli.close()
                th.join(timeout=3.0)

    def test_multiship_interleaved_acks_routed_to_owning_session(self):
        sim = Simulation("skirmish_pvp_01", epoch="ackroute", solo_mode=True)
        with FlightServer(sim, port=0, wire_version=VERSION_V3) as srv:
            port = srv.address[1]
            sock_a = socket.create_connection(("127.0.0.1", port), timeout=5.0)
            sock_b = socket.create_connection(("127.0.0.1", port), timeout=5.0)
            sock_a.settimeout(0.2)
            sock_b.settimeout(0.2)
            buf_a, buf_b = LineBuffer(), LineBuffer()

            def _drain(sock, buf):
                out = []
                while True:
                    try:
                        data = sock.recv(16384)
                    except TimeoutError:
                        break
                    if not data:
                        break
                    for rec, _ in buf.feed(data):
                        out.append(rec)
                return out

            try:
                frames_a, frames_b = [], []
                deadline = time.monotonic() + 2.0
                while (len(frames_a) < 2 or len(frames_b) < 2) and time.monotonic() < deadline:
                    srv._poll(0.02)
                    frames_a.extend(_drain(sock_a, buf_a))
                    frames_b.extend(_drain(sock_b, buf_b))
                sess_a = next(r["session"] for r in frames_a if r.get("type") == "hello")
                sess_b = next(r["session"] for r in frames_b if r.get("type") == "hello")

                # Bind sock_b to opfor_corvette while sock_a stays on rocinante.
                sock_b.sendall(send_frame({
                    "v": VERSION_V3, "type": "select_ship", "epoch": sim.epoch,
                    "session": sess_b, "seq": 1, "seen_tick": sim.tick, "ship_id": "opfor_corvette",
                }))
                for _ in range(3):
                    srv._poll(0.01)
                    srv._advance(time.monotonic(), 0.0)
                    srv._poll(0.01)
                _drain(sock_a, buf_a)
                _drain(sock_b, buf_b)

                # Interleave same-tick commands across two ships in exact arrival order:
                # roci(seq=1), opfor(seq=2), roci(seq=2), opfor(seq=3), roci(seq=3).
                # Simulation resolves per ship, reordering acks relative to arrival.
                interleaved = [
                    (sock_a, {"v": VERSION_V3, "type": "claim", "epoch": sim.epoch,
                              "session": sess_a, "seq": 1, "seen_tick": sim.tick, "seat": "helm"}),
                    (sock_b, {"v": VERSION_V3, "type": "claim", "epoch": sim.epoch,
                              "session": sess_b, "seq": 2, "seen_tick": sim.tick, "seat": "helm"}),
                    (sock_a, {"v": VERSION_V3, "type": "input", "epoch": sim.epoch,
                              "session": sess_a, "seq": 2, "seen_tick": sim.tick,
                              "throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]}),
                    (sock_b, {"v": VERSION_V3, "type": "input", "epoch": sim.epoch,
                              "session": sess_b, "seq": 3, "seen_tick": sim.tick,
                              "throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]}),
                    (sock_a, {"v": VERSION_V3, "type": "arm", "epoch": sim.epoch,
                              "session": sess_a, "seq": 3, "seen_tick": sim.tick,
                              "throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]}),
                ]
                for idx, (sock, payload) in enumerate(interleaved, start=1):
                    sock.sendall(send_frame(payload))
                    deadline = time.monotonic() + 1.0
                    while len(srv.pending) < idx and time.monotonic() < deadline:
                        srv._poll(0.005)
                self.assertEqual([p.session for p in srv.pending], [sess_a, sess_b, sess_a, sess_b, sess_a])

                srv._advance(time.monotonic(), 0.0)
                for _ in range(4):
                    srv._poll(0.01)

                acks_a = [r for r in _drain(sock_a, buf_a) if r.get("type") == "ack"]
                acks_b = [r for r in _drain(sock_b, buf_b) if r.get("type") == "ack"]
                self.assertEqual({a["seq"] for a in acks_a}, {1, 2, 3})
                self.assertEqual({a["seq"] for a in acks_b}, {2, 3})
                self.assertTrue(all(a["session"] == sess_a for a in acks_a), f"Misrouted acks on sock_a: {acks_a}")
                self.assertTrue(all(a["session"] == sess_b for a in acks_b), f"Misrouted acks on sock_b: {acks_b}")
            finally:
                sock_a.close()
                sock_b.close()

    def test_v3_queue_view_measures_unstripped_baseline_above_max_line(self):
        sim = Simulation("squadron_2v2_01", epoch="v3huge", solo_mode=False)
        sim.narrative.briefing = "B" * 5200
        with FlightServer(sim, port=0, wire_version=VERSION_V3) as srv:
            sock = socket.create_connection(("127.0.0.1", srv.address[1]), timeout=5.0)
            try:
                deadline = time.monotonic() + 2.0
                while not srv.peers and time.monotonic() < deadline:
                    srv._poll(0.01)
                self.assertTrue(srv.peers)
                peer = next(iter(srv.peers.values()))
                snap = sim.snapshot()
                srv._queue_view(peer, snap, replaceable=False)
                self.assertGreater(srv.wire_stats()["wire_full_equiv_bytes"], 16384)
                self.assertLess(srv.wire_stats()["wire_bytes_sent"], 16384)
            finally:
                sock.close()
