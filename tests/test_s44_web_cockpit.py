"""Sprint 44 (ADR-048) tests: Multi-Station Web Cockpit static integrity, security hygiene & mixed Godot+Web E2E."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request

from flight_lab.api_gateway import ShipApiGateway
from flight_lab.replay import replay
from flight_lab.server import FlightServer
from flight_lab.simulation import Simulation
from flight_lab.wire import VERSION_V3
from flight_lab.ws_client import AsyncWsClient, http_json

ROOT = Path(__file__).resolve().parents[1]
WEB_ROOT = ROOT / "web_cockpit"


class WebCockpitTests(unittest.TestCase):
    def test_zero_unsafe_dom_sinks_and_static_routes(self):
        # Modern Web Guidance §1.2 security hygiene: zero .innerHTML/.outerHTML/eval/document.write sinks
        js_files = sorted(WEB_ROOT.rglob("*.js"))
        self.assertGreaterEqual(len(js_files), 8)
        for jf in js_files:
            txt = jf.read_text(encoding="utf-8")
            for forbidden in (".innerHTML", ".outerHTML", "document.write(", "eval("):
                self.assertNotIn(forbidden, txt, f"unsafe DOM sink {forbidden!r} found in {jf}")

        async def run():
            sim = Simulation(scenario_id="encounter_01", seed=11, solo_mode=False)
            server = FlightServer(sim, 0, wire_version=VERSION_V3)
            t = threading.Thread(target=server.run, daemon=True)
            t.start()
            gw = ShipApiGateway("127.0.0.1", server.address[1], web_port=0, admin_token="s44-admin")
            try:
                _h, port = await gw.start()
                base = f"http://127.0.0.1:{port}"
                for route, want_ctype in (
                    ("/", "text/html"),
                    ("/term", "text/html"),
                    ("/engineering", "text/html"),
                    ("/ops", "text/html"),
                    ("/helm", "text/html"),
                    ("/command", "text/html"),
                    ("/css/expanse.css", "text/css"),
                    ("/js/ship_client.js", "application/javascript"),
                    ("/js/shell.js", "application/javascript"),
                    ("/js/components.js", "application/javascript"),
                    ("/js/pages/hub.js", "application/javascript"),
                    ("/js/pages/term.js", "application/javascript"),
                    ("/js/pages/engineering.js", "application/javascript"),
                    ("/js/pages/ops.js", "application/javascript"),
                    ("/js/pages/helm.js", "application/javascript"),
                    ("/js/pages/command.js", "application/javascript"),
                    ("/icons/reactor.svg", "image/svg+xml"),
                    ("/fonts/NotoSansMono-Regular.ttf", "font/ttf"),
                ):
                    def fetch(url):
                        with urllib.request.urlopen(url, timeout=3.0) as resp:
                            return resp.status, dict(resp.headers.items()), resp.read()

                    status, hdrs, body = await asyncio.to_thread(fetch, f"{base}{route}")
                    hdrs_l = {k.lower(): v for k, v in hdrs.items()}
                    self.assertEqual(status, 200, route)
                    self.assertIn(want_ctype, hdrs_l.get("content-type", ""), route)
                    self.assertEqual(hdrs_l.get("x-content-type-options"), "nosniff")
                    self.assertGreater(len(body), 64, route)
            finally:
                await gw.close()
                server.stop()
                t.join(timeout=3.0)
                server.__exit__(None, None, None)

        asyncio.run(run())

    def test_mixed_godot_and_multi_station_web_e2e_replay(self):
        """Mixed headless Godot Helm + concurrent Web /engineering, /ops, /term & /command converge with 100% replay match."""
        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                trace_path = Path(tmp) / "mixed_s44.jsonl"
                godot_script = Path(tmp) / "godot_helm.json"
                # Godot claims helm, holds briefly while Web stations operate, then exits cleanly
                godot_script.write_text(json.dumps([
                    {"wait": {"role": "observer"}},
                    {"key": "Enter", "down": True},
                    {"key": "Enter", "down": False, "wait": {"role": "pilot"}},
                    {"after_ms": 1400, "quit": True},
                ]), encoding="utf-8")

                sim = Simulation(scenario_id="encounter_01", seed=44, solo_mode=False)
                trace_f = open(trace_path, "w", encoding="utf-8")
                server = FlightServer(sim, 0, trace=trace_f, wire_version=VERSION_V3)
                sim_port = server.address[1]
                t = threading.Thread(target=server.run, daemon=True)
                t.start()
                gw = ShipApiGateway("127.0.0.1", sim_port, web_port=0, admin_token="s44-e2e")
                godot_proc = None
                try:
                    _h, web_port = await gw.start()
                    ship_id = sorted(gw.ship_snapshots.keys())[0]

                    # Spawn real headless Godot Helm client connected to the same FlightServer
                    godot_proc = subprocess.Popen(
                        [
                            "godot", "--headless", "--path", str(ROOT / "cockpit"), "--",
                            "--host", "127.0.0.1", "--port", str(sim_port),
                            "--station", "helm", "--fps", "60",
                            "--key-script", str(godot_script),
                        ],
                        cwd=ROOT,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )

                    # Concurrent Web Station clients: Engineering, Ops, Command, Term
                    tok_eng = gw.registry.issue_token(label="web-eng", ships=[ship_id], scopes=["seat:engineering", "shipos:exec"]).token
                    tok_ops = gw.registry.issue_token(label="web-ops", ships=[ship_id], scopes=["seat:ops", "shipos:exec"]).token
                    tok_cmd = gw.registry.issue_token(label="web-cmd", ships=[ship_id], scopes=["seat:command", "shipos:exec"]).token
                    tok_trm = gw.registry.issue_token(label="web-term", ships=[ship_id], scopes=["shipos:exec"]).token

                    ws_eng = AsyncWsClient("127.0.0.1", web_port)
                    ws_ops = AsyncWsClient("127.0.0.1", web_port)
                    ws_cmd = AsyncWsClient("127.0.0.1", web_port)
                    ws_trm = AsyncWsClient("127.0.0.1", web_port)
                    origin = f"http://127.0.0.1:{web_port}"

                    for client_ws, tok in ((ws_eng, tok_eng), (ws_ops, tok_ops), (ws_cmd, tok_cmd), (ws_trm, tok_trm)):
                        self.assertEqual(await client_ws.connect(origin=origin), 101)
                        await client_ws.send_json({"type": "auth", "token": tok})
                        ok = await client_ws.recv_json()
                        self.assertEqual(ok["type"], "auth_ok")

                    # Wait briefly so Godot Helm has connected and claimed helm
                    await asyncio.sleep(0.55)

                    # Concurrent actions from 4 web stations
                    await ws_eng.send_json({"type": "cmd", "cmd_id": "e1", "ship_id": ship_id, "action": "claim", "payload": {"seat": "engineering"}})
                    await ws_ops.send_json({"type": "cmd", "cmd_id": "o1", "ship_id": ship_id, "action": "claim", "payload": {"seat": "ops"}})
                    await ws_cmd.send_json({"type": "cmd", "cmd_id": "c1", "ship_id": ship_id, "action": "claim", "payload": {"seat": "command"}})
                    await ws_trm.send_json({"type": "shipos", "cmd_id": "t1", "ship_id": ship_id, "line": "say Web terminal online"})

                    async def wait_ack(cws, cid):
                        deadline = time.monotonic() + 2.5
                        while time.monotonic() < deadline:
                            m = await cws.recv_json(timeout=1.0)
                            if m and m.get("type") == "cmd_ack" and m.get("cmd_id") == cid:
                                return m
                        raise AssertionError(f"missing cmd_ack {cid}")

                    self.assertTrue((await wait_ack(ws_eng, "e1"))["ok"])
                    self.assertTrue((await wait_ack(ws_ops, "o1"))["ok"])
                    self.assertTrue((await wait_ack(ws_cmd, "c1"))["ok"])
                    self.assertTrue((await wait_ack(ws_trm, "t1"))["ok"])

                    # Station state mutations: Eng caps reactor to 80%, Ops pings LIDAR, Command sets RED alert
                    await ws_eng.send_json({"type": "cmd", "cmd_id": "e2", "ship_id": ship_id, "action": "engineering", "payload": {"action": "reactor_cap", "params": {"fraction": 0.8}}})
                    await ws_ops.send_json({"type": "cmd", "cmd_id": "o2", "ship_id": ship_id, "action": "ops", "payload": {"action": "sensor_ping", "params": {}}})
                    await ws_cmd.send_json({"type": "cmd", "cmd_id": "c2", "ship_id": ship_id, "action": "command", "payload": {"action": "battle_stations", "params": {"condition": "RED"}}})
                    self.assertTrue((await wait_ack(ws_eng, "e2"))["ok"])
                    self.assertTrue((await wait_ack(ws_ops, "o2"))["ok"])
                    self.assertTrue((await wait_ack(ws_cmd, "c2"))["ok"])

                    await asyncio.sleep(0.15)
                    code, _, snap = await asyncio.to_thread(
                        http_json, f"http://127.0.0.1:{web_port}/api/v1/ships/{ship_id}/snapshot", token="s44-e2e"
                    )
                    self.assertEqual(code, 200)
                    self.assertAlmostEqual(float(snap["reactor_cap"]), 0.8, places=2)
                    self.assertEqual(snap["alert_condition"], "RED")
                    self.assertTrue(any("Web terminal online" in str(c.get("text", "")) for c in snap.get("chat_log", [])))

                    for cws in (ws_eng, ws_ops, ws_cmd, ws_trm):
                        await cws.close()
                    godot_proc.wait(timeout=8.0)
                finally:
                    if godot_proc is not None and godot_proc.poll() is None:
                        godot_proc.terminate()
                        godot_proc.wait(timeout=3.0)
                    await gw.close()
                    server.stop()
                    t.join(timeout=3.0)
                    server.__exit__(None, None, None)
                    trace_f.close()

                # Bit-exact deterministic flight_lab.replay verification across mixed Godot + Web trace!
                replayed = replay(trace_path)
                self.assertGreater(replayed, 30)

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
