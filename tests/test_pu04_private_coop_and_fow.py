"""PU-04 tests: private co-op accounts, single-use invites, seat handoffs, revocation, Wire v4 & REST/WS v2 FoW (A10, A21, A22, A28)."""
from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path
import secrets
import struct
import tempfile
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from flight_lab.universe.auth import AuthService
from flight_lab.universe.ephemeris import build_sol_ceres_catalogue
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from flight_lab.universe.runtime import UniverseRuntime
from flight_lab.universe.storage import UniverseStore
from flight_lab.universe.wire_v4 import (
    MAX_WIRE_V4_FRAME_BYTES,
    ScopedReplicationChannel,
    WireV4LineDecoder,
    build_minimal_hello,
    encode_v4_frame,
    paginate_catalogue,
    paginate_trajectory_samples,
)


def _http_json(url: str, *, method: str = "GET", token: str | None = None, body: dict | None = None) -> tuple[int, dict]:
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    raw = None
    if body is not None:
        raw = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = Request(url, data=raw, headers=headers, method=method)
    try:
        with urlopen(req, timeout=3.0) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except HTTPError as err:
        return err.code, json.loads(err.read().decode("utf-8"))


def _ws_mask_text(obj: dict) -> bytes:
    payload = json.dumps(obj).encode("utf-8")
    mask = secrets.token_bytes(4)
    n = len(payload)
    if n < 126:
        hdr = bytes([0x81, 0x80 | n])
    else:
        hdr = struct.pack("!BBH", 0x81, 0x80 | 126, n)
    masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    return hdr + mask + masked


async def _ws_recv_json(reader: asyncio.StreamReader) -> dict:
    hdr = await asyncio.wait_for(reader.readexactly(2), timeout=3.0)
    length = hdr[1] & 0x7F
    if length == 126:
        length = struct.unpack("!H", await reader.readexactly(2))[0]
    elif length == 127:
        length = struct.unpack("!Q", await reader.readexactly(8))[0]
    data = await asyncio.wait_for(reader.readexactly(length), timeout=3.0)
    return json.loads(data.decode("utf-8"))


class PU04PrivateCoopAndFowTests(unittest.TestCase):
    def test_a21_a10_invites_hashed_credentials_handoff_and_revocation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "coop.db"
            cat = build_sol_ceres_catalogue()
            rt = UniverseRuntime.create("u-coop", seed=5, catalogue_hash=cat.catalogue_hash)

            with UniverseStore(db) as store:
                store.save_runtime(rt, create_checkpoint=True, clean_shutdown=True)
                auth = AuthService(store, rt)

                admin = auth.create_account("acc_admin", "Host Admin", role="ADMIN")
                inv1 = auth.create_invitation("acc_admin", target_role="MEMBER")
                self.assertTrue(inv1["ok"])
                inv2 = auth.create_invitation("acc_admin", target_role="MEMBER")
                self.assertTrue(inv2["ok"])

                cap = auth.redeem_invitation(inv1["invite_code"], account_id="acc_cap", display_name="Captain")
                self.assertTrue(cap["ok"])
                # Single-use invite MUST reject second redemption!
                dup = auth.redeem_invitation(inv1["invite_code"], account_id="acc_evil", display_name="Evil")
                self.assertFalse(dup["ok"])
                self.assertEqual(dup["reason"], "invite_already_redeemed")

                crew = auth.redeem_invitation(inv2["invite_code"], account_id="acc_crew", display_name="Helmsman")
                self.assertTrue(crew["ok"])

                # Zero plaintext secrets or invite codes anywhere in SQLite DB!
                raw_db = db.read_bytes()
                self.assertNotIn(cap["token"].split(".", 1)[1].encode("utf-8"), raw_db)
                self.assertNotIn(crew["token"].split(".", 1)[1].encode("utf-8"), raw_db)
                self.assertNotIn(inv1["invite_code"].encode("utf-8"), raw_db)

                # Captain owns hesper_01 and grants HELM to crew
                rt.spawn_ship("hesper_01", "lab_courier", owner_account_id="acc_cap", frame_id="BCI:ceres")
                g = auth.grant_ship_role("acc_cap", "hesper_01", "acc_crew", "HELM")
                self.assertTrue(g["ok"])
                self.assertTrue(auth.can_claim_seat("acc_crew", "hesper_01", "helm"))
                self.assertFalse(auth.can_claim_seat("acc_crew", "hesper_01", "engineering"))

                # Captain claims helm, offers atomic handoff to crew, crew accepts
                c1 = rt.dispatch({"type": "claim", "ship_id": "hesper_01", "seat": "helm", "principal_id": "acc_cap", "session": "acc_cap:s1"})
                self.assertEqual(c1["status"], "accepted")
                off = auth.offer_seat_handoff(ship_id="hesper_01", seat="helm", from_account_id="acc_cap", from_session="acc_cap:s1", to_account_id="acc_crew")
                self.assertTrue(off["ok"])
                acc_h = auth.accept_seat_handoff(ship_id="hesper_01", seat="helm", to_account_id="acc_crew", to_session="acc_crew:s2")
                self.assertTrue(acc_h["ok"])
                self.assertEqual(rt.snapshot_for("acc_cap", "hesper_01")["seat_owners"]["helm"], "acc_crew:s2")

                # Insert an executing flight plan approved by acc_crew -> revoking grant MUST put it on HOLDING & evict helm!
                store.conn.execute(
                    """
                    INSERT INTO flight_plans(universe_id, plan_id, revision, ship_id, candidate_hash, status, approved_by, request_json, authority_json)
                    VALUES('u-coop', 'plan_1', 1, 'hesper_01', 'h1', 'EXECUTING', 'acc_crew', '{}', '{}')
                    """
                )
                rev = auth.revoke_grant("acc_cap", "hesper_01", g["grant_id"])
                self.assertTrue(rev["ok"])
                self.assertFalse(auth.can_view_ship("acc_crew", "hesper_01"))
                self.assertIsNone(rt.snapshot_for("acc_cap", "hesper_01")["seat_owners"]["helm"])
                p_status = store.conn.execute("SELECT status FROM flight_plans WHERE plan_id='plan_1'").fetchone()["status"]
                self.assertEqual(p_status, "HOLDING")

    def test_a28_wire_v4_fragmentation_oversize_paging_rebase_and_non_droppable_acks(self) -> None:
        cat = build_sol_ceres_catalogue()
        hello = build_minimal_hello(universe_id="u-1", epoch="ep1", catalogue_hash=cat.catalogue_hash, lifecycle="READY")
        self.assertNotIn("fleet_ids", hello)
        self.assertNotIn("ships", hello)
        self.assertTrue(hello["requires_auth"])

        # Catalogue & trajectory paging strictly < 16 KiB per frame
        page0 = paginate_catalogue(cat, page=0, max_frame_bytes=4096)
        raw0 = encode_v4_frame(page0)
        self.assertLessEqual(len(raw0), MAX_WIRE_V4_FRAME_BYTES)

        samples = [{"t_ns": str(i * 1000), "r": [float(i), 0.0, 0.0], "v": [0.0, 1.0, 0.0]} for i in range(400)]
        tp0 = paginate_trajectory_samples("plan_x", samples, page=0, max_frame_bytes=4096)
        self.assertTrue(tp0["has_more"])
        self.assertLessEqual(len(encode_v4_frame(tp0)), MAX_WIRE_V4_FRAME_BYTES)

        # Fragmentation & strict 16 KiB overflow rejection
        dec = WireV4LineDecoder()
        f1 = encode_v4_frame({"type": "ack", "seq": 1})
        f2 = encode_v4_frame({"type": "ack", "seq": 2})
        combined = f1 + f2
        got = []
        for idx in range(0, len(combined), 7):
            got.extend(dec.feed(combined[idx : idx + 7]))
        self.assertEqual(len(got), 2)
        with self.assertRaises(ValueError):
            dec.feed(b"x" * (MAX_WIRE_V4_FRAME_BYTES + 16))

        # ScopedReplicationChannel: keyframe -> delta -> frame rebase auto-resync -> non-droppable ACKs
        ch = ScopedReplicationChannel("acc1", "hesper_01")
        s1 = {"epoch": "e1", "entity_revision": 1, "frame": {"id": "BCI:ceres", "revision": 0}, "clock": {"sim_time_ns": "100"}, "x": 1.0}
        s2 = {"epoch": "e1", "entity_revision": 2, "frame": {"id": "BCI:ceres", "revision": 0}, "clock": {"sim_time_ns": "200"}, "x": 2.0}
        s3 = {"epoch": "e1", "entity_revision": 3, "frame": {"id": "LOCAL:depot", "revision": 1}, "clock": {"sim_time_ns": "300"}, "x": 0.1}
        self.assertEqual(ch.push_snapshot(s1)["type"], "keyframe")
        out1 = ch.drain_outbound()
        self.assertEqual(out1[0]["type"], "keyframe")
        self.assertEqual(ch.push_snapshot(s2)["type"], "delta")
        out2 = ch.drain_outbound()
        self.assertEqual(out2[0]["type"], "delta")
        self.assertEqual(out2[0]["base_revision"], 1)

        # Queue reliable safety ACK + push 2 frames before draining: reliable ACK preserved & telemetry coalesced with resync!
        ch.enqueue_reliable({"type": "ack", "reason": "urgent_cut"})
        ch.push_snapshot(s3)
        ch.push_snapshot({**s3, "entity_revision": 4, "x": 0.2})
        out3 = ch.drain_outbound()
        self.assertEqual(out3[0]["type"], "ack")
        self.assertEqual(out3[0]["reason"], "urgent_cut")
        self.assertEqual(out3[1]["type"], "keyframe")
        self.assertEqual(out3[1]["frame_id"], "LOCAL:depot")
        self.assertEqual(ch.dropped_telemetry_count, 1)

    def test_a22_rest_v2_and_ws_v2_adversarial_fow_readiness_and_revocation(self) -> None:
        async def _scenario() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                db = Path(tmp) / "gw.db"
                cat = build_sol_ceres_catalogue()
                rt = UniverseRuntime.create("u-gw", seed=13, catalogue_hash=cat.catalogue_hash)
                with UniverseStore(db) as store:
                    store.save_runtime(rt, create_checkpoint=True, clean_shutdown=True)
                    auth = AuthService(store, rt)
                    admin = auth.create_account("acc_admin", "Admin", role="ADMIN")
                    cap = auth.create_account("acc_cap", "Captain", role="MEMBER")
                    crew = auth.create_account("acc_crew", "Crew", role="MEMBER")
                    outsider = auth.create_account("acc_out", "Outsider", role="MEMBER")

                    rt.spawn_ship("hesper_01", "lab_courier", owner_account_id="acc_cap", frame_id="BCI:ceres")
                    g = auth.grant_ship_role("acc_cap", "hesper_01", "acc_crew", "HELM")
                    self.assertTrue(g["ok"])

                    gw = PersistentApiGateway(rt, store, auth, cat, port=0)
                    host, port = await gw.start()
                    base = f"http://{host}:{port}"
                    try:
                        # 1. /ready returns 200 when READY, 503 when PAUSED or RECOVERY_REQUIRED
                        st, body = await asyncio.to_thread(_http_json, f"{base}/ready")
                        self.assertEqual(st, 200)
                        self.assertTrue(body["ready"])
                        rt.lifecycle = "RECOVERY_REQUIRED"
                        st_nr, body_nr = await asyncio.to_thread(_http_json, f"{base}/ready")
                        self.assertEqual(st_nr, 503)
                        self.assertFalse(body_nr["ready"])
                        rt.lifecycle = "READY"

                        # 2. Unauthenticated hello & OpenAPI/AsyncAPI leak ZERO ship IDs
                        st_h, hello = await asyncio.to_thread(_http_json, f"{base}/api/v2/hello")
                        self.assertEqual(st_h, 200)
                        self.assertNotIn("hesper_01", json.dumps(hello))
                        st_oa, oa = await asyncio.to_thread(_http_json, f"{base}/api/v2/openapi.json")
                        self.assertEqual(st_oa, 200)
                        self.assertEqual(oa["openapi"], "3.1.0")

                        # 3. Adversarial FoW: outsider AND non-granted ADMIN get uniform 404 not_visible (identical to unknown ship!)
                        for tok in (outsider["token"], admin["token"]):
                            st_list, ships_b = await asyncio.to_thread(_http_json, f"{base}/api/v2/ships", token=tok)
                            self.assertEqual(st_list, 200)
                            self.assertEqual(ships_b["ships"], [])
                            st_real, b_real = await asyncio.to_thread(_http_json, f"{base}/api/v2/ships/hesper_01/state", token=tok)
                            st_fake, b_fake = await asyncio.to_thread(_http_json, f"{base}/api/v2/ships/no_such_ship_999/state", token=tok)
                            self.assertEqual(st_real, 404)
                            self.assertEqual(st_fake, 404)
                            self.assertEqual(b_real, b_fake)  # Zero existence oracle!

                        # 4. Captain sees ship, can execute idempotent durable command, 409 on payload mismatch
                        st_cap, sn_cap = await asyncio.to_thread(_http_json, f"{base}/api/v2/ships/hesper_01/state", token=cap["token"])
                        self.assertEqual(st_cap, 200)
                        self.assertEqual(sn_cap["ship_id"], "hesper_01")
                        st_c1, out_c1 = await asyncio.to_thread(
                            _http_json, f"{base}/api/v2/ships/hesper_01/commands",
                            method="POST", token=cap["token"],
                            body={"command_id": "http-cmd-1", "command": {"type": "claim", "seat": "helm"}},
                        )
                        self.assertEqual(st_c1, 200)
                        self.assertEqual(out_c1["status"], "accepted")
                        st_c2, out_c2 = await asyncio.to_thread(
                            _http_json, f"{base}/api/v2/ships/hesper_01/commands",
                            method="POST", token=cap["token"],
                            body={"command_id": "http-cmd-1", "command": {"type": "claim", "seat": "engineering"}},
                        )
                        self.assertEqual(st_c2, 409)

                        # 5. Live RFC-6455 /ws/v2/stream: bad Origin blocked (403); good Origin authenticates, receives keyframe, and gets instant revocation push!
                        r_bad, w_bad = await asyncio.open_connection(host, port)
                        ws_key = base64.b64encode(secrets.token_bytes(16)).decode("ascii")
                        w_bad.write((
                            f"GET /ws/v2/stream HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
                            f"Connection: Upgrade\r\nSec-WebSocket-Key: {ws_key}\r\nSec-WebSocket-Version: 13\r\n"
                            f"Origin: https://evil.attacker\r\n\r\n"
                        ).encode("ascii"))
                        await w_bad.drain()
                        first_line = (await r_bad.readline()).decode("latin1")
                        self.assertIn("403", first_line)
                        w_bad.close()

                        r_ws, w_ws = await asyncio.open_connection(host, port)
                        w_ws.write((
                            f"GET /ws/v2/stream HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
                            f"Connection: Upgrade\r\nSec-WebSocket-Key: {ws_key}\r\nSec-WebSocket-Version: 13\r\n"
                            f"Origin: http://127.0.0.1:{port}\r\n\r\n"
                        ).encode("ascii"))
                        await w_ws.drain()
                        resp_hdr = await r_ws.readuntil(b"\r\n\r\n")
                        self.assertIn(b"101 Switching Protocols", resp_hdr)

                        ws_hello = await _ws_recv_json(r_ws)
                        self.assertEqual(ws_hello["type"], "hello")
                        self.assertNotIn("hesper_01", json.dumps(ws_hello))

                        w_ws.write(_ws_mask_text({"type": "auth", "token": crew["token"]}))
                        await w_ws.drain()
                        auth_ok = await _ws_recv_json(r_ws)
                        self.assertEqual(auth_ok["type"], "auth_ok")
                        self.assertEqual(auth_ok["visible_ships"], ["hesper_01"])

                        w_ws.write(_ws_mask_text({"type": "subscribe", "ship_id": "hesper_01"}))
                        await w_ws.drain()
                        kf = await _ws_recv_json(r_ws)
                        self.assertEqual(kf["type"], "keyframe")
                        self.assertEqual(kf["ship_id"], "hesper_01")

                        # Captain revokes crew grant via REST -> crew's live WS IMMEDIATELY receives subscription_revoked!
                        st_rev, _ = await asyncio.to_thread(
                            _http_json, f"{base}/api/v2/ships/hesper_01/grants/{g['grant_id']}",
                            method="DELETE", token=cap["token"],
                        )
                        self.assertEqual(st_rev, 200)
                        rev_msg = await _ws_recv_json(r_ws)
                        self.assertEqual(rev_msg["type"], "subscription_revoked")
                        self.assertEqual(rev_msg["ship_id"], "hesper_01")
                        w_ws.close()
                    finally:
                        await gw.close()

        asyncio.run(_scenario())


if __name__ == "__main__":
    unittest.main()
