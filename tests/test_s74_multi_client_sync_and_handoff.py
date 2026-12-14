"""Sprint 74 tests: multi-client sync, disconnect grace, slow-WS keyframe resync, sim auto-reconnect & atomic handoff."""
from __future__ import annotations

import asyncio
import json
import socket
import threading
import time
import unittest

from flight_lab.api_gateway import MAX_WS_QUEUE, ShipApiGateway, SimWireLink
from flight_lab.server import FlightServer
from flight_lab.simulation import Simulation
from flight_lab.wire import VERSION_V3, apply_dict_delta, send_frame
from flight_lab.ws_client import AsyncWsClient, http_json


def _free_tcp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class _LiveStack:
    def __init__(self, scenario: str = "encounter_01", *, crew: bool = True, disconnect_grace_s: float = 5.0, sim_port: int = 0):
        self.scenario = scenario
        self.crew = crew
        self.disconnect_grace_s = disconnect_grace_s
        self.requested_sim_port = sim_port
        self.sim: Simulation | None = None
        self.server: FlightServer | None = None
        self.thread: threading.Thread | None = None
        self.gateway: ShipApiGateway | None = None
        self.sim_port = 0
        self.web_port = 0
        self.admin_token = "s74-admin-token"

    def start_sim(self, port: int | None = None, *, seed: int = 740) -> int:
        bind_port = self.sim_port if (port is None and self.sim_port) else (port if port is not None else self.requested_sim_port)
        self.sim = Simulation(scenario_id=self.scenario, seed=seed, solo_mode=not self.crew)
        self.server = FlightServer(self.sim, bind_port, wire_version=VERSION_V3)
        self.sim_port = self.server.address[1]
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        return self.sim_port

    def stop_sim(self) -> None:
        if self.server is not None:
            self.server.stop()
        if self.thread is not None:
            self.thread.join(timeout=3.0)
            self.thread = None
        if self.server is not None:
            self.server.__exit__(None, None, None)
            self.server = None

    async def __aenter__(self) -> "_LiveStack":
        self.start_sim()
        self.gateway = ShipApiGateway(
            "127.0.0.1",
            self.sim_port,
            web_bind="127.0.0.1",
            web_port=0,
            admin_token=self.admin_token,
            disconnect_grace_s=self.disconnect_grace_s,
        )
        _host, self.web_port = await self.gateway.start()
        return self

    async def __aexit__(self, *_exc) -> None:
        if self.gateway is not None:
            await self.gateway.close()
        self.stop_sim()

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.web_port}"


class Sprint74MultiClientSyncAndHandoffTests(unittest.TestCase):
    def test_wire_snapshot_size_zero_idle_bloat_and_conditional_handoff_offers(self):
        """sector_sandbox_v2 stays <= 15,000 B idle; handoff_offers is omitted when empty and emitted when active."""
        sim_sb = Simulation(scenario_id="sector_sandbox_v2", seed=42, solo_mode=True)
        snap_sb = sim_sb.snapshot()
        self.assertNotIn("handoff_offers", snap_sb)
        raw_bytes = len(send_frame(snap_sb))
        self.assertLessEqual(raw_bytes, 15000, f"sector_sandbox_v2 snapshot exceeded 15,000 B: {raw_bytes} B")

        sim = Simulation(scenario_id="encounter_01", seed=74, solo_mode=False)
        snap0 = sim.snapshot()
        self.assertNotIn("handoff_offers", snap0)
        def _msg(sess: str, seq: int, kind: str, **kw):
            return (sess, {"v": 2, "type": kind, "epoch": sim.epoch, "session": sess, "seq": seq, "seen_tick": sim.tick, **kw})
        sim.step([_msg("a", 1, "claim", seat="engineering")])
        sim.step([_msg("b", 1, "claim", seat="ops")])
        sim.step([_msg("b", 2, "release", seat="ops")])
        acks_offer, _ev = sim.step([_msg("a", 2, "handoff_offer", seat="engineering", to_session="b")])
        self.assertTrue(any(r.get("type") == "ack" and r.get("status") == "accepted" for r in acks_offer))
        snap1 = sim.snapshot()
        self.assertEqual(snap1.get("handoff_offers"), {"engineering": {"from": "a", "to": "b"}})

        acks_accept, _ev2 = sim.step([_msg("b", 3, "handoff_accept", seat="engineering")])
        self.assertTrue(any(r.get("type") == "ack" and r.get("status") == "accepted" for r in acks_accept))
        snap2 = sim.snapshot()
        self.assertEqual(snap2["seat_owners"]["engineering"], "b")
        self.assertNotIn("handoff_offers", snap2)

    def test_atomic_seat_handoff_crew_roster_scopes_and_helm_safety_cut(self):
        """Two-party atomic handoff via gateway REST + WS notices, scope checks, crew roster, and Helm safety cut."""
        async def run():
            async with _LiveStack("encounter_01", crew=True, disconnect_grace_s=5.0) as env:
                ship_id = sorted(env.gateway.ship_snapshots.keys())[0]

                # Simulate a native cockpit direct TCP client claiming Helm
                native_helm = SimWireLink("127.0.0.1", env.sim_port, ship_id=ship_id)
                await native_helm.connect()
                ack, _ = await native_helm.send_packet("claim", seat="helm")
                self.assertEqual(ack["status"], "accepted")

                # Issue scoped browser crew tokens
                eng_a = env.gateway.registry.issue_token(
                    label="eng-primary", ships=[ship_id], scopes=["seat:engineering", "shipos:exec"]
                )
                eng_b = env.gateway.registry.issue_token(
                    label="eng-relief", ships=[ship_id], scopes=["seat:engineering", "shipos:exec"]
                )
                ops_c = env.gateway.registry.issue_token(
                    label="ops-watch", ships=[ship_id], scopes=["seat:ops", "shipos:exec"]
                )

                # Connect relief WS BEFORE it has any control_link to prove target link auto-creation + handoff_notice
                ws_b = AsyncWsClient("127.0.0.1", env.web_port)
                self.assertEqual(await ws_b.connect(origin=env.base_url), 101)
                await ws_b.send_json({"type": "auth", "token": eng_b.token})
                auth_b = await ws_b.recv_json()
                self.assertEqual(auth_b["type"], "auth_ok")
                self.assertEqual(auth_b["sim_sessions"], {})
                await ws_b.send_json({"type": "subscribe", "ship_id": ship_id, "topics": ["summary"], "hz": 20})
                await ws_b.recv_json()  # subscribed

                # eng_a claims engineering
                code, _, res = await asyncio.to_thread(
                    http_json, f"{env.base_url}/api/v1/ships/{ship_id}/seats/engineering/claim",
                    method="POST", token=eng_a.token, body={},
                )
                self.assertEqual(code, 200)
                self.assertTrue(res["ok"])
                eng_a_sess = res["session"]

                # GET /crew lists eng_a, eng_b (WS online), and Native Cockpit holding helm
                await asyncio.sleep(0.08)
                code, _, crew_doc = await asyncio.to_thread(
                    http_json, f"{env.base_url}/api/v1/ships/{ship_id}/crew", token=eng_a.token
                )
                self.assertEqual(code, 200)
                self.assertTrue(crew_doc["sim_online"])
                labels = {c["label"] for c in crew_doc["crew"]}
                self.assertIn("eng-primary", labels)
                self.assertIn("eng-relief", labels)
                self.assertTrue(any(c["source"] == "native" and "helm" in c["seats"] for c in crew_doc["crew"]))

                # Unauthorized target scope (ops_c does NOT have seat:engineering) -> 403 target_forbidden_scope
                code, _, bad = await asyncio.to_thread(
                    http_json, f"{env.base_url}/api/v1/ships/{ship_id}/seats/engineering/handoff",
                    method="POST", token=eng_a.token, body={"to_principal_id": ops_c.principal_id},
                )
                self.assertEqual(code, 403)
                self.assertEqual(bad["error"], "target_forbidden_scope")

                # Valid offer from eng_a -> eng_b
                code, _, offer = await asyncio.to_thread(
                    http_json, f"{env.base_url}/api/v1/ships/{ship_id}/seats/engineering/handoff",
                    method="POST", token=eng_a.token, body={"to_principal_id": eng_b.principal_id},
                )
                self.assertEqual(code, 200)
                self.assertTrue(offer["ok"])
                eng_b_sess = offer["to_session"]

                # ws_b receives live handoff_notice AND summary telemetry containing handoff_offers
                got_notice = None
                got_offer_in_tel = False
                deadline = time.monotonic() + 2.0
                while (got_notice is None or not got_offer_in_tel) and time.monotonic() < deadline:
                    msg = await ws_b.recv_json(timeout=0.5)
                    if not msg:
                        break
                    if msg.get("type") == "handoff_notice":
                        got_notice = msg
                    elif msg.get("type") == "telemetry":
                        blob = msg.get("data") if msg.get("mode") == "full" else msg.get("changed", {})
                        if (blob.get("handoff_offers") or {}).get("engineering", {}).get("to") == eng_b_sess:
                            got_offer_in_tel = True
                self.assertIsNotNone(got_notice)
                self.assertEqual(got_notice["seat"], "engineering")
                self.assertEqual(got_notice["to_session"], eng_b_sess)
                self.assertTrue(got_offer_in_tel)

                # While offered (not yet accepted), eng_a still owns engineering (zero gap)
                code, _, snap_mid = await asyncio.to_thread(
                    http_json, f"{env.base_url}/api/v1/ships/{ship_id}/sections/summary", token=env.admin_token
                )
                self.assertEqual(snap_mid["seat_owners"]["engineering"], eng_a_sess)

                # eng_b accepts atomically
                code, _, acc = await asyncio.to_thread(
                    http_json, f"{env.base_url}/api/v1/ships/{ship_id}/seats/engineering/handoff/accept",
                    method="POST", token=eng_b.token, body={},
                )
                self.assertEqual(code, 200)
                self.assertTrue(acc["ok"])
                await asyncio.sleep(0.08)

                code, _, snap_after = await asyncio.to_thread(
                    http_json, f"{env.base_url}/api/v1/ships/{ship_id}/sections/summary", token=env.admin_token
                )
                self.assertEqual(snap_after["seat_owners"]["engineering"], eng_b_sess)
                self.assertEqual(snap_after["handoff_offers"], {})

                # eng_b can command immediately; eng_a is cleanly rejected with wrong_seat
                code, _, act_b = await asyncio.to_thread(
                    http_json, f"{env.base_url}/api/v1/ships/{ship_id}/actions",
                    method="POST", token=eng_b.token,
                    body={"type": "engineering", "action": "reactor_cap", "params": {"fraction": 0.8}},
                )
                self.assertEqual(code, 200)
                self.assertTrue(act_b["ok"])
                code, _, act_a = await asyncio.to_thread(
                    http_json, f"{env.base_url}/api/v1/ships/{ship_id}/actions",
                    method="POST", token=eng_a.token,
                    body={"type": "engineering", "action": "reactor_cap", "params": {"fraction": 0.9}},
                )
                self.assertEqual(code, 200)
                self.assertFalse(act_a["ok"])
                self.assertIn(act_a["ack"]["reason"], ("unowned", "wrong_seat"))

                # Crew-mode already_seated check: admin (holding ops) cannot accept engineering handoff
                multi = env.gateway.registry.issue_token(
                    label="multi-crew", ships=[ship_id], scopes=["seat:ops", "seat:engineering"]
                )
                code, _, r_ops = await asyncio.to_thread(
                    http_json, f"{env.base_url}/api/v1/ships/{ship_id}/seats/ops/claim",
                    method="POST", token=multi.token, body={},
                )
                self.assertTrue(r_ops["ok"])
                code, _, off2 = await asyncio.to_thread(
                    http_json, f"{env.base_url}/api/v1/ships/{ship_id}/seats/engineering/handoff",
                    method="POST", token=eng_b.token, body={"to_principal_id": multi.principal_id},
                )
                self.assertTrue(off2["ok"])
                code, _, acc_denied = await asyncio.to_thread(
                    http_json, f"{env.base_url}/api/v1/ships/{ship_id}/seats/engineering/handoff/accept",
                    method="POST", token=multi.token, body={},
                )
                self.assertEqual(code, 200)
                self.assertFalse(acc_denied["ok"])
                self.assertEqual(acc_denied["ack"]["reason"], "already_seated")

                # Helm handoff from native cockpit -> web helm automatically cuts drive & aborts assist
                helm_b = env.gateway.registry.issue_token(
                    label="web-helm", ships=[ship_id], scopes=["seat:helm", "seat:cut"]
                )
                # Arm native helm (neutral input first, then neutral arm) and engage hold-attitude assist
                ack_in, _ = await native_helm.send_packet(
                    "input", throttle=0.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0]
                )
                self.assertEqual(ack_in["status"], "accepted", f"input rejected: {ack_in}")
                ack_arm, _ = await native_helm.send_packet(
                    "arm", throttle=0.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0]
                )
                self.assertEqual(ack_arm["status"], "accepted", f"arm rejected: {ack_arm}")
                # Wait until client observes a snapshot strictly past the arm authority barrier tick
                arm_tick = int(ack_arm["tick"])
                deadline = time.monotonic() + 1.5
                while int((native_helm.latest or {}).get("tick", 0)) <= arm_tick and time.monotonic() < deadline:
                    await asyncio.sleep(0.015)
                ack_ast, _ = await native_helm.send_packet("assist", mode="HOLD_ATTITUDE", target_id=None)
                self.assertEqual(ack_ast["status"], "accepted", f"assist rejected: {ack_ast}")

                # Establish web-helm control link & offer from native -> web-helm
                web_helm_link = await env.gateway._get_control_link(helm_b.principal_id, ship_id)
                ack_ho, _ = await native_helm.send_packet("handoff_offer", seat="helm", to_session=web_helm_link.session)
                self.assertEqual(ack_ho["status"], "accepted")

                code, _, acc_h = await asyncio.to_thread(
                    http_json, f"{env.base_url}/api/v1/ships/{ship_id}/seats/helm/handoff/accept",
                    method="POST", token=helm_b.token, body={},
                )
                self.assertEqual(code, 200)
                self.assertTrue(acc_h["ok"])
                await asyncio.sleep(0.08)

                code, _, snap_h = await asyncio.to_thread(
                    http_json, f"{env.base_url}/api/v1/ships/{ship_id}/snapshot", token=env.admin_token
                )
                self.assertEqual(snap_h["seat_owners"]["helm"], web_helm_link.session)
                self.assertFalse(snap_h["armed"], "Helm handoff must safely cut armed drive")
                self.assertEqual(snap_h["assist_mode"], "MANUAL", "Helm handoff must safely abort assist")

                await ws_b.close()
                await native_helm.close()

        asyncio.run(run())

    def test_browser_disconnect_grace_preserves_brief_refresh_and_vacates_after_timeout(self):
        """Brief WS refresh inside grace keeps seat; full tab close past grace vacates seat & auto-cuts Helm."""
        async def run():
            async with _LiveStack("encounter_01", crew=True, disconnect_grace_s=0.4) as env:
                ship_id = sorted(env.gateway.ship_snapshots.keys())[0]
                helm_a = env.gateway.registry.issue_token(
                    label="helm-browser", ships=[ship_id], scopes=["seat:helm", "seat:cut"]
                )
                helm_b = env.gateway.registry.issue_token(
                    label="helm-relief", ships=[ship_id], scopes=["seat:helm", "seat:cut"]
                )

                # Connect WS, claim Helm, arm drive
                ws1 = AsyncWsClient("127.0.0.1", env.web_port)
                self.assertEqual(await ws1.connect(origin=env.base_url), 101)
                await ws1.send_json({"type": "auth", "token": helm_a.token})
                self.assertEqual((await ws1.recv_json())["type"], "auth_ok")

                code, _, cl = await asyncio.to_thread(
                    http_json, f"{env.base_url}/api/v1/ships/{ship_id}/seats/helm/claim",
                    method="POST", token=helm_a.token, body={},
                )
                self.assertTrue(cl["ok"])
                sess_a = cl["session"]
                code, _, in_res = await asyncio.to_thread(
                    http_json, f"{env.base_url}/api/v1/ships/{ship_id}/actions",
                    method="POST", token=helm_a.token,
                    body={"type": "input", "throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]},
                )
                self.assertTrue(in_res["ok"], f"input rejected: {in_res}")
                code, _, arm_res = await asyncio.to_thread(
                    http_json, f"{env.base_url}/api/v1/ships/{ship_id}/actions",
                    method="POST", token=helm_a.token,
                    body={"type": "arm", "throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]},
                )
                self.assertTrue(arm_res["ok"], f"arm rejected: {arm_res}")

                # 1. Brief F5 refresh: close WS and reconnect within 0.12 s (< 0.4 s grace)
                await ws1.close()
                await asyncio.sleep(0.12)
                ws2 = AsyncWsClient("127.0.0.1", env.web_port)
                self.assertEqual(await ws2.connect(origin=env.base_url), 101)
                await ws2.send_json({"type": "auth", "token": helm_a.token})
                auth2 = await ws2.recv_json()
                self.assertEqual(auth2["type"], "auth_ok")
                self.assertEqual(auth2["sim_sessions"].get(ship_id), sess_a)

                # Wait past original 0.4 s grace window to verify timer was properly cancelled!
                await asyncio.sleep(0.45)
                code, _, snap_kept = await asyncio.to_thread(
                    http_json, f"{env.base_url}/api/v1/ships/{ship_id}/sections/summary", token=env.admin_token
                )
                self.assertEqual(snap_kept["seat_owners"]["helm"], sess_a)

                # 2. Genuine tab close: close WS and wait 0.65 s (> 0.4 s grace)
                await ws2.close()
                await asyncio.sleep(0.65)
                code, _, snap_vac = await asyncio.to_thread(
                    http_json, f"{env.base_url}/api/v1/ships/{ship_id}/snapshot", token=env.admin_token
                )
                self.assertIsNone(snap_vac["seat_owners"].get("helm"), "Seat must vacate automatically after disconnect grace")
                self.assertFalse(snap_vac["armed"], "Helm disconnect must auto-cut drive")

                # Relief crewmate can claim Helm immediately
                code, _, cl_b = await asyncio.to_thread(
                    http_json, f"{env.base_url}/api/v1/ships/{ship_id}/seats/helm/claim",
                    method="POST", token=helm_b.token, body={},
                )
                self.assertEqual(code, 200)
                self.assertTrue(cl_b["ok"])

        asyncio.run(run())

    def test_slow_consumer_delta_shedding_recovers_via_lossless_keyframe(self):
        """When replaceable deltas are shed on backpressure, gateway sends a lossless full keyframe upon drain."""
        async def run():
            async with _LiveStack("encounter_01", crew=True) as env:
                ship_id = sorted(env.gateway.ship_snapshots.keys())[0]
                ws = AsyncWsClient("127.0.0.1", env.web_port)
                self.assertEqual(await ws.connect(bearer_token=env.admin_token), 101)
                await ws.recv_json()  # auth_ok
                await ws.send_json({"type": "subscribe", "ship_id": ship_id, "topics": ["summary"], "hz": 30})
                await ws.recv_json()  # subscribed

                # Wait for initial full frame
                state = None
                deadline = time.monotonic() + 2.0
                while state is None and time.monotonic() < deadline:
                    msg = await ws.recv_json(timeout=0.5)
                    if msg and msg.get("type") == "telemetry" and msg.get("mode") == "full":
                        state = msg["data"]
                self.assertIsNotNone(state)

                # Induce deterministic outbound queue overflow on the server-side WsClientSession
                ws_sess = next(iter(env.gateway.ws_clients.values()))
                for i in range(MAX_WS_QUEUE + 4):
                    ws_sess.enqueue({"type": "telemetry", "mode": "delta", "ship_id": ship_id, "topic": "summary", "changed": {"tick": i}}, replaceable=True)
                self.assertGreater(ws_sess.dropped_frames, 0)
                self.assertTrue(ws_sess.needs_keyframe)

                # Trigger a state mutation while consumer drains so we verify exact reconciliation
                code, _, cl = await asyncio.to_thread(
                    http_json, f"{env.base_url}/api/v1/ships/{ship_id}/seats/ops/claim",
                    method="POST", token=env.admin_token, body={},
                )
                self.assertTrue(cl["ok"])

                # Drain until the post-shedding lossless mode=full keyframe arrives
                saw_resync_full = False
                deadline = time.monotonic() + 3.0
                while time.monotonic() < deadline:
                    msg = await ws.recv_json(timeout=0.5)
                    if not msg:
                        break
                    if msg.get("type") == "telemetry":
                        if msg.get("mode") == "full":
                            state = msg["data"]
                            saw_resync_full = True
                            if state.get("seat_owners", {}).get("ops") == cl["session"]:
                                break
                        elif msg.get("mode") == "delta" and state is not None:
                            state = apply_dict_delta(state, msg["changed"])
                            if saw_resync_full and state.get("seat_owners", {}).get("ops") == cl["session"]:
                                break

                self.assertTrue(saw_resync_full, "Expected lossless mode=full keyframe after replaceable delta shedding")
                self.assertEqual(state["seat_owners"]["ops"], cl["session"])
                await ws.close()

        asyncio.run(run())

    def test_flight_server_restart_auto_reconnect_epoch_resync_and_command_recovery(self):
        """Stopping and restarting FlightServer triggers sim_link offline -> auto-reconnect -> epoch resync -> live command recovery."""
        async def run():
            # Use a SO_REUSEADDR TCP relay on a stable port so we can stop FlightServer #1 and launch FlightServer #2
            # without hitting Linux TIME_WAIT on server.py's raw listener socket.
            relay_target: list[int | None] = [None]
            relay_writers: set[asyncio.StreamWriter] = set()

            async def _pipe(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
                try:
                    while True:
                        chunk = await r.read(8192)
                        if not chunk:
                            break
                        w.write(chunk)
                        await w.drain()
                except Exception:
                    pass
                finally:
                    try:
                        w.close()
                    except Exception:
                        pass

            async def _handle_relay(cr: asyncio.StreamReader, cw: asyncio.StreamWriter) -> None:
                target_port = relay_target[0]
                if target_port is None:
                    cw.close()
                    return
                try:
                    ur, uw = await asyncio.open_connection("127.0.0.1", target_port)
                except Exception:
                    cw.close()
                    return
                relay_writers.add(cw)
                relay_writers.add(uw)
                try:
                    await asyncio.gather(_pipe(cr, uw), _pipe(ur, cw))
                finally:
                    relay_writers.discard(cw)
                    relay_writers.discard(uw)

            relay_srv = await asyncio.start_server(_handle_relay, "127.0.0.1", 0, reuse_address=True)
            relay_port = relay_srv.sockets[0].getsockname()[1]

            sim1 = Simulation(scenario_id="encounter_01", seed=740, solo_mode=False)
            srv1 = FlightServer(sim1, 0, wire_version=VERSION_V3)
            t1 = threading.Thread(target=srv1.run, daemon=True)
            t1.start()
            relay_target[0] = srv1.address[1]

            sim2 = None
            srv2 = None
            t2 = None
            gateway = ShipApiGateway(
                "127.0.0.1",
                relay_port,
                web_bind="127.0.0.1",
                web_port=0,
                admin_token="s74-admin",
            )
            try:
                _h, web_port = await gateway.start()
                base_url = f"http://127.0.0.1:{web_port}"
                ship_id = sorted(gateway.ship_snapshots.keys())[0]
                eng_tok = gateway.registry.issue_token(
                    label="eng-reconnect", ships=[ship_id], scopes=["seat:engineering", "shipos:exec"]
                ).token

                ws = AsyncWsClient("127.0.0.1", web_port)
                self.assertEqual(await ws.connect(origin=base_url), 101)
                await ws.send_json({"type": "auth", "token": eng_tok})
                await ws.recv_json()  # auth_ok
                await ws.send_json({"type": "subscribe", "ship_id": ship_id, "topics": ["summary"], "hz": 20})
                await ws.recv_json()  # subscribed

                epoch_1 = None
                deadline = time.monotonic() + 2.0
                while epoch_1 is None and time.monotonic() < deadline:
                    msg = await ws.recv_json(timeout=0.5)
                    if msg and msg.get("type") == "telemetry" and msg.get("mode") == "full":
                        epoch_1 = msg.get("epoch")
                self.assertTrue(epoch_1)

                # Claim engineering on epoch 1
                code, _, cl1 = await asyncio.to_thread(
                    http_json, f"{base_url}/api/v1/ships/{ship_id}/seats/engineering/claim",
                    method="POST", token=eng_tok, body={},
                )
                self.assertTrue(cl1["ok"])

                # Stop FlightServer #1 and tear down active relay sockets to simulate real backend outage
                relay_target[0] = None
                srv1.stop()
                t1.join(timeout=3.0)
                srv1.__exit__(None, None, None)
                srv1 = None
                for w in list(relay_writers):
                    try:
                        w.close()
                    except Exception:
                        pass

                # Client receives sim_link(online=False)
                saw_offline = False
                deadline = time.monotonic() + 2.5
                while not saw_offline and time.monotonic() < deadline:
                    msg = await ws.recv_json(timeout=0.5)
                    if msg and msg.get("type") == "sim_link" and msg.get("online") is False:
                        saw_offline = True
                self.assertTrue(saw_offline, "Expected sim_link(online=False) when FlightServer stopped")

                # Health reports sim_connected=False and commands return clean 503 sim_disconnected
                code, _, health_down = await asyncio.to_thread(http_json, f"{base_url}/api/v1/health")
                self.assertEqual(code, 200)
                self.assertFalse(health_down["sim_connected"])
                code, _, cmd_down = await asyncio.to_thread(
                    http_json, f"{base_url}/api/v1/ships/{ship_id}/seats/engineering/claim",
                    method="POST", token=eng_tok, body={},
                )
                self.assertEqual(code, 503)
                self.assertEqual(cmd_down["error"], "sim_disconnected")

                # Launch brand-new FlightServer #2 (fresh epoch!) behind the same port
                sim2 = Simulation(scenario_id="encounter_01", seed=741, solo_mode=False)
                srv2 = FlightServer(sim2, 0, wire_version=VERSION_V3)
                t2 = threading.Thread(target=srv2.run, daemon=True)
                t2.start()
                relay_target[0] = srv2.address[1]

                saw_online = None
                saw_new_epoch_full = None
                deadline = time.monotonic() + 5.0
                while (saw_online is None or saw_new_epoch_full is None) and time.monotonic() < deadline:
                    try:
                        msg = await ws.recv_json(timeout=0.5)
                    except TimeoutError:
                        continue
                    if not msg:
                        continue
                    if msg.get("type") == "sim_link" and msg.get("online") is True:
                        saw_online = msg
                    elif msg.get("type") == "telemetry" and msg.get("mode") == "full" and msg.get("epoch") != epoch_1:
                        saw_new_epoch_full = msg

                self.assertIsNotNone(saw_online, "Gateway failed to auto-reconnect to restarted FlightServer")
                self.assertIsNotNone(saw_new_epoch_full, "Expected full keyframe on new epoch after reconnect")
                self.assertNotEqual(saw_new_epoch_full["epoch"], epoch_1)
                self.assertIsNone(saw_new_epoch_full["data"]["control_session"])

                code, _, health_up = await asyncio.to_thread(http_json, f"{base_url}/api/v1/health")
                self.assertTrue(health_up["sim_connected"])
                self.assertGreaterEqual(health_up["sim_reconnect_count"], 1)

                # Browser cleanly re-claims and commands on epoch 2
                code, _, cl2 = await asyncio.to_thread(
                    http_json, f"{base_url}/api/v1/ships/{ship_id}/seats/engineering/claim",
                    method="POST", token=eng_tok, body={},
                )
                self.assertEqual(code, 200)
                self.assertTrue(cl2["ok"])
                code, _, act2 = await asyncio.to_thread(
                    http_json, f"{base_url}/api/v1/ships/{ship_id}/actions",
                    method="POST", token=eng_tok,
                    body={"type": "engineering", "action": "reactor_cap", "params": {"fraction": 0.7}},
                )
                self.assertEqual(code, 200)
                self.assertTrue(act2["ok"])

                await ws.close()
            finally:
                await gateway.close()
                relay_srv.close()
                await relay_srv.wait_closed()
                if srv1 is not None:
                    srv1.stop()
                    t1.join(timeout=3.0)
                    srv1.__exit__(None, None, None)
                if srv2 is not None:
                    srv2.stop()
                    if t2 is not None:
                        t2.join(timeout=3.0)
                    srv2.__exit__(None, None, None)

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
