"""Sprint 43 (ADR-047) tests: Ship API Gateway, auth/pairing, FoW isolation, CSWSH & slow-WS resilience."""
from __future__ import annotations

import asyncio
import io
import json
from pathlib import Path
import threading
import time
import unittest

from flight_lab.api_gateway import ShipApiGateway
from flight_lab.qr_svg import render_qr_svg
from flight_lab.server import FlightServer
from flight_lab.simulation import Simulation
from flight_lab.wire import VERSION_V3, apply_dict_delta
from flight_lab.ws_client import AsyncWsClient, http_json

ROOT = Path(__file__).resolve().parents[1]


class _LiveSimAndGateway:
    """Context manager running FlightServer (Wire v=3) in a background thread + ShipApiGateway on asyncio."""

    def __init__(self, scenario: str = "squadron_2v2_01", *, crew: bool = True, stats_buf: io.StringIO | None = None):
        self.scenario = scenario
        self.crew = crew
        self.stats_buf = stats_buf
        self.sim: Simulation | None = None
        self.server: FlightServer | None = None
        self.thread: threading.Thread | None = None
        self.gateway: ShipApiGateway | None = None
        self.sim_port = 0
        self.web_port = 0
        self.admin_token = "test-admin-token-43"

    async def __aenter__(self) -> "_LiveSimAndGateway":
        self.sim = Simulation(scenario_id=self.scenario, seed=330, solo_mode=not self.crew)
        self.server = FlightServer(self.sim, 0, stats=self.stats_buf, wire_version=VERSION_V3)
        self.sim_port = self.server.address[1]
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()

        self.gateway = ShipApiGateway(
            "127.0.0.1",
            self.sim_port,
            web_bind="127.0.0.1",
            web_port=0,
            admin_token=self.admin_token,
        )
        _host, self.web_port = await self.gateway.start()
        return self

    async def __aexit__(self, *_exc) -> None:
        if self.gateway is not None:
            await self.gateway.close()
        if self.server is not None:
            self.server.stop()
        if self.thread is not None:
            self.thread.join(timeout=3.0)
        if self.server is not None:
            self.server.__exit__(None, None, None)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.web_port}"


class ApiGatewayTests(unittest.TestCase):
    def test_openapi_asyncapi_schemas_and_qr_svg(self):
        openapi = json.loads((ROOT / "docs" / "openapi_v1.json").read_text(encoding="utf-8"))
        asyncapi = json.loads((ROOT / "docs" / "asyncapi_v1.json").read_text(encoding="utf-8"))
        self.assertEqual(openapi["openapi"], "3.1.0")
        for req_path in (
            "/api/v1/health",
            "/api/v1/pair/create",
            "/api/v1/pair/claim",
            "/api/v1/ships",
            "/api/v1/ships/{ship_id}/snapshot",
            "/api/v1/ships/{ship_id}/sections/{section}",
            "/api/v1/ships/{ship_id}/seats/{seat}/claim",
            "/api/v1/ships/{ship_id}/actions",
            "/api/v1/ships/{ship_id}/shipos",
        ):
            self.assertIn(req_path, openapi["paths"])

        self.assertEqual(asyncapi["asyncapi"], "3.0.0")
        self.assertEqual(asyncapi["channels"]["stream"]["address"], "/ws/v1/stream")
        for msg_key in ("AuthRequest", "SubscribeRequest", "TelemetryFrame", "CommandRequest", "CommandAck"):
            self.assertIn(msg_key, asyncapi["channels"]["stream"]["messages"])

        svg = render_qr_svg("http://127.0.0.1:8765/engineering?pin=123456&ship=rocinante")
        self.assertTrue(svg.startswith("<svg "))
        self.assertIn("<rect ", svg)
        self.assertTrue(svg.endswith("</svg>"))

    def test_fow_isolation_scopes_pairing_revocation_and_cut_parity(self):
        async def run():
            async with _LiveSimAndGateway("squadron_2v2_01", crew=True) as env:
                # 1. Public health, schemas, tokens & security headers
                code, hdrs, health = await asyncio.to_thread(http_json, f"{env.base_url}/api/v1/health")
                self.assertEqual(code, 200)
                self.assertTrue(health["ok"])
                self.assertEqual(health["wire_version"], 3)
                self.assertEqual(health["ships_count"], 4)
                self.assertEqual(hdrs.get("x-content-type-options"), "nosniff")
                self.assertEqual(hdrs.get("x-frame-options"), "SAMEORIGIN")
                self.assertIn("object-src 'none'", hdrs.get("content-security-policy", ""))
                self.assertEqual(hdrs.get("cross-origin-resource-policy"), "same-origin")

                code, _, tokens_doc = await asyncio.to_thread(http_json, f"{env.base_url}/api/v1/theme/tokens.json")
                self.assertEqual(code, 200)
                self.assertIn("HIGH_CONTRAST", tokens_doc["palettes"])

                # Unauthenticated private endpoint -> 401
                code, _, _ = await asyncio.to_thread(http_json, f"{env.base_url}/api/v1/ships")
                self.assertEqual(code, 401)

                # 2. Pairing PIN + QR creation & single-use atomic claim
                code, _, pair_res = await asyncio.to_thread(
                    http_json,
                    f"{env.base_url}/api/v1/pair/create",
                    method="POST",
                    token=env.admin_token,
                    body={
                        "label": "roci-observer",
                        "ships": ["rocinante"],
                        "scopes": ["observer"],
                        "station": "engineering",
                        "rate_limit_hz": 10,
                    },
                )
                self.assertEqual(code, 200)
                self.assertEqual(len(pair_res["pin"]), 6)
                self.assertIn("<svg ", pair_res["qr_svg"])

                code, _, obs_claim = await asyncio.to_thread(
                    http_json,
                    f"{env.base_url}/api/v1/pair/claim",
                    method="POST",
                    body={"pin": pair_res["pin"]},
                )
                self.assertEqual(code, 200)
                obs_tok = obs_claim["token"]

                # Second claim of same PIN must fail 401
                code, _, _ = await asyncio.to_thread(
                    http_json,
                    f"{env.base_url}/api/v1/pair/claim",
                    method="POST",
                    body={"pin": pair_res["pin"]},
                )
                self.assertEqual(code, 401)

                # 3. FoW isolation: observer bound to rocinante sees ONLY rocinante (never opfor_lead!)
                code, _, ships_res = await asyncio.to_thread(http_json, f"{env.base_url}/api/v1/ships", token=obs_tok)
                self.assertEqual(code, 200)
                self.assertEqual([s["ship_id"] for s in ships_res["ships"]], ["rocinante"])

                code, _, denied_fow = await asyncio.to_thread(
                    http_json, f"{env.base_url}/api/v1/ships/opfor_lead/snapshot", token=obs_tok
                )
                self.assertEqual(code, 403)
                self.assertEqual(denied_fow["error"], "forbidden_ship")

                # Observer can read rocinante sections cleanly
                code, _, prop = await asyncio.to_thread(
                    http_json, f"{env.base_url}/api/v1/ships/rocinante/sections/propulsion", token=obs_tok
                )
                self.assertEqual(code, 200)
                self.assertEqual(prop["ship_id"], "rocinante")
                self.assertIn("main_fuel_kg", prop)

                # 4. Observer write attempts MUST return 403
                for url, payload in (
                    (f"{env.base_url}/api/v1/ships/rocinante/seats/engineering/claim", {}),
                    (f"{env.base_url}/api/v1/ships/rocinante/actions", {"type": "cut"}),
                    (f"{env.base_url}/api/v1/ships/rocinante/shipos", {"line": "status"}),
                ):
                    code, _, body = await asyncio.to_thread(
                        http_json, url, method="POST", token=obs_tok, body=payload
                    )
                    self.assertEqual(code, 403, f"expected 403 on {url}, got {code} {body}")

                # 5. Engineering-scoped token can claim engineering & patch/cap reactor, CANNOT cut/fire
                eng_rec = env.gateway.registry.issue_token(
                    label="roci-eng", ships=["rocinante"], scopes=["seat:engineering", "shipos:exec"]
                )
                code, _, res = await asyncio.to_thread(
                    http_json,
                    f"{env.base_url}/api/v1/ships/rocinante/seats/engineering/claim",
                    method="POST",
                    token=eng_rec.token,
                    body={},
                )
                self.assertEqual(code, 200)
                self.assertTrue(res["ok"])

                code, _, res = await asyncio.to_thread(
                    http_json,
                    f"{env.base_url}/api/v1/ships/rocinante/actions",
                    method="POST",
                    token=eng_rec.token,
                    body={"type": "engineering", "action": "reactor_cap", "params": {"fraction": 0.75}},
                )
                self.assertEqual(code, 200)
                self.assertTrue(res["ok"])

                # Cross-seat action & ShipOS cut denied with 403
                code, _, _ = await asyncio.to_thread(
                    http_json,
                    f"{env.base_url}/api/v1/ships/rocinante/actions",
                    method="POST",
                    token=eng_rec.token,
                    body={"type": "cut"},
                )
                self.assertEqual(code, 403)
                code, _, _ = await asyncio.to_thread(
                    http_json,
                    f"{env.base_url}/api/v1/ships/rocinante/shipos",
                    method="POST",
                    token=eng_rec.token,
                    body={"line": "cut"},
                )
                self.assertEqual(code, 403)

                # 6. Helm/CUT token claims helm, arms neutral, sends CUT, and revocation releases seats!
                helm_rec = env.gateway.registry.issue_token(
                    label="roci-helm", ships=["rocinante"], scopes=["seat:helm", "seat:cut", "shipos:exec"]
                )
                code, _, res = await asyncio.to_thread(
                    http_json,
                    f"{env.base_url}/api/v1/ships/rocinante/seats/helm/claim",
                    method="POST",
                    token=helm_rec.token,
                    body={},
                )
                self.assertEqual(code, 200)
                self.assertTrue(res["ok"])

                code, _, res = await asyncio.to_thread(
                    http_json,
                    f"{env.base_url}/api/v1/ships/rocinante/actions",
                    method="POST",
                    token=helm_rec.token,
                    body={"type": "cut"},
                )
                self.assertEqual(code, 200)
                self.assertTrue(res["ok"])
                self.assertEqual(res["ack"]["request_type"], "cut")

                # Revoking eng token closes its control link and vacates engineering seat on FlightServer
                code, _, rev = await asyncio.to_thread(
                    http_json,
                    f"{env.base_url}/api/v1/tokens/revoke",
                    method="POST",
                    token=env.admin_token,
                    body={"principal_id": eng_rec.principal_id},
                )
                self.assertEqual(code, 200)
                self.assertTrue(rev["revoked"])
                await asyncio.sleep(0.12)
                code, _, snap = await asyncio.to_thread(
                    http_json, f"{env.base_url}/api/v1/ships/rocinante/sections/summary", token=env.admin_token
                )
                self.assertEqual(code, 200)
                self.assertIsNone(snap["seat_owners"].get("engineering"))
                self.assertIsNotNone(snap["seat_owners"].get("helm"))

        asyncio.run(run())

    def test_ws_cswsh_origin_delta_rpc_slow_drop_and_sim_p99(self):
        async def run():
            stats_buf = io.StringIO()
            async with _LiveSimAndGateway("squadron_2v2_01", crew=True, stats_buf=stats_buf) as env:
                # 1. Cross-site Origin must be rejected 403 BEFORE handshake completes
                evil = AsyncWsClient("127.0.0.1", env.web_port)
                st = await evil.connect(origin="https://evil.attacker.invalid")
                self.assertEqual(st, 403)
                await evil.close()

                # 2. Valid loopback Origin + first-message auth + FoW denial + sparse delta + WS RPC
                alpha_tok = env.gateway.registry.issue_token(
                    label="alpha-ws", ships=["rocinante"], scopes=["seat:ops", "shipos:exec"], rate_limit_hz=20
                ).token
                ws = AsyncWsClient("127.0.0.1", env.web_port)
                st = await ws.connect(origin=f"http://127.0.0.1:{env.web_port}")
                self.assertEqual(st, 101)
                await ws.send_json({"type": "auth", "token": alpha_tok})
                auth_ok = await ws.recv_json()
                self.assertEqual(auth_ok["type"], "auth_ok")
                self.assertEqual(auth_ok["ships"], ["rocinante"])

                # Attempt to subscribe to OpFor ship -> forbidden_ship
                await ws.send_json({"type": "subscribe", "ship_id": "opfor_lead", "topics": ["summary"], "hz": 15})
                err_msg = await ws.recv_json()
                self.assertEqual(err_msg["type"], "error")
                self.assertEqual(err_msg["code"], "forbidden_ship")

                # Subscribe to rocinante propulsion + summary
                await ws.send_json({"type": "subscribe", "ship_id": "rocinante", "topics": ["summary", "tracks"], "hz": 20})
                sub_ack = await ws.recv_json()
                self.assertEqual(sub_ack["type"], "subscribed")

                # Receive initial full frame then exercise WS RPC (claim ops + active LIDAR ping!)
                seen_full = {}
                seen_delta = False
                deadline = time.monotonic() + 2.0
                while len(seen_full) < 2 and time.monotonic() < deadline:
                    msg = await ws.recv_json(timeout=1.0)
                    if msg and msg.get("type") == "telemetry" and msg.get("mode") == "full":
                        seen_full[msg["topic"]] = msg["data"]
                self.assertEqual(set(seen_full.keys()), {"summary", "tracks"})

                await ws.send_json({"type": "cmd", "cmd_id": "c1", "ship_id": "rocinante", "action": "claim", "payload": {"seat": "ops"}})
                await ws.send_json({"type": "cmd", "cmd_id": "c2", "ship_id": "rocinante", "action": "ops", "payload": {"action": "sensor_ping", "params": {}}})
                acks = {}
                deadline = time.monotonic() + 2.5
                while (len(acks) < 2 or not seen_delta) and time.monotonic() < deadline:
                    msg = await ws.recv_json(timeout=1.0)
                    if not msg:
                        break
                    if msg.get("type") == "cmd_ack":
                        acks[msg["cmd_id"]] = msg
                    elif msg.get("type") == "telemetry" and msg.get("mode") == "delta":
                        seen_delta = True
                        topic = msg["topic"]
                        seen_full[topic] = apply_dict_delta(seen_full[topic], msg["changed"])

                self.assertTrue(acks["c1"]["ok"])
                self.assertTrue(acks["c2"]["ok"])
                self.assertTrue(seen_delta, "expected sparse telemetry delta frame after state change")

                # 3. Slow consumer resilience: open a socket that never reads, verify healthy WS stays smooth
                slow = AsyncWsClient("127.0.0.1", env.web_port)
                self.assertEqual(await slow.connect(bearer_token=env.admin_token), 101)
                await slow.send_json({"type": "subscribe", "ship_id": "rocinante", "topics": ["full"], "hz": 30})
                # Let fanout push frames for 0.4s without slow reading while healthy ws receives pings cleanly
                await ws.send_json({"type": "ping", "ts": 99})
                got_pong = False
                deadline = time.monotonic() + 1.5
                while not got_pong and time.monotonic() < deadline:
                    msg = await ws.recv_json(timeout=0.5)
                    if msg and msg.get("type") == "pong" and msg.get("ts") == 99:
                        got_pong = True
                self.assertTrue(got_pong)

                await slow.close()
                await ws.close()

            # 4. Verify FlightServer sim tick stays well inside 60 Hz budget with 0 backlog under active REST/WS traffic
            stats = json.loads(stats_buf.getvalue())
            avg_ms = float(stats["step_avg_s"]) * 1000.0
            p99_ms = float(stats["step_p99_s"]) * 1000.0
            self.assertEqual(stats["backlog_ticks"], 0)
            self.assertLessEqual(avg_ms, 3.0, f"FlightServer avg {avg_ms:.3f} ms exceeded budget")
            self.assertLess(p99_ms, 16.67, f"FlightServer p99 {p99_ms:.3f} ms exceeded 60 Hz frame budget")

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
