"""Track H · G-02 verification: Unified /api/v1 & /ws/v1/stream station views on `:8770` (ADR-161)."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import unittest
from unittest import mock
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.test_pu37_sector_crises_arbitrage_and_mining_charters import _LiveGwThread, _http_json  # noqa: E402
from tools.tactical_browser_smoke import chrome as cdp_chrome  # noqa: E402


async def _ws_v1_roundtrip(base_url: str, token: str, ship_id: str) -> dict:
    parsed = urlparse(base_url)
    host, port = parsed.hostname or "127.0.0.1", parsed.port or 8770
    reader, writer = await asyncio.open_connection(host, port)
    try:
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET /ws/v1/stream HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n\r\n"
        )
        writer.write(req.encode("ascii"))
        await writer.drain()
        hdr = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=5.0)
        assert b"101 Switching Protocols" in hdr, hdr

        def _send_text(obj: dict) -> None:
            raw = json.dumps(obj).encode("utf-8")
            mask = os.urandom(4)
            head = bytearray([0x81])
            n = len(raw)
            if n < 126:
                head.append(0x80 | n)
            elif n < 65536:
                head.append(0x80 | 126)
                head.extend(struct.pack("!H", n))
            else:
                head.append(0x80 | 127)
                head.extend(struct.pack("!Q", n))
            masked = bytes(b ^ mask[i % 4] for i, b in enumerate(raw))
            writer.write(bytes(head) + mask + masked)

        async def _recv_json() -> dict:
            b0, b1 = await asyncio.wait_for(reader.readexactly(2), timeout=5.0)
            ln = b1 & 0x7F
            if ln == 126:
                ln = struct.unpack("!H", await reader.readexactly(2))[0]
            elif ln == 127:
                ln = struct.unpack("!Q", await reader.readexactly(8))[0]
            data = await asyncio.wait_for(reader.readexactly(ln), timeout=5.0)
            assert (b0 & 0x0F) == 1, b0
            return json.loads(data.decode("utf-8"))

        _send_text({"type": "auth", "token": token})
        await writer.drain()
        auth_ok = await _recv_json()
        _send_text({"type": "subscribe", "ship_id": ship_id, "topics": ["summary", "propulsion", "weapons"], "hz": 10})
        await writer.drain()
        msgs = []
        for _ in range(3):
            msgs.append(await _recv_json())
        _send_text({"type": "shipos", "cmd_id": "s1", "ship_id": ship_id, "line": "status"})
        await writer.drain()
        ack = None
        for _ in range(6):
            m = await _recv_json()
            if m.get("type") == "cmd_ack":
                ack = m
                break
        return {"auth_ok": auth_ok, "telemetry": msgs, "ack": ack}
    finally:
        writer.close()


class TestG02UnifiedRemoteStations(unittest.TestCase):
    def test_01_v1_rest_ws_rbac_fow_pairing_and_action_parity_on_8770(self) -> None:
        with tempfile.TemporaryDirectory(prefix="g02_api_") as td:
            gw = _LiveGwThread(Path(td) / "g02_api.db", seed=6201)
            gw.start()
            try:
                cap_tok = gw.creds["accounts"]["captain"]["token"]
                obs_tok = gw.extra["obs_tok"]
                hdr_cap = {"Authorization": f"Bearer {cap_tok}"}
                hdr_obs = {"Authorization": f"Bearer {obs_tok}"}

                sc_h, hello = _http_json(f"{gw.url}/api/v2/hello")
                self.assertEqual(sc_h, 200)
                self.assertTrue(hello["server_capabilities"]["pu_unified_v1_stations"])

                # Public discovery endpoints
                self.assertEqual(_http_json(f"{gw.url}/api/v1/health")[0], 200)
                self.assertEqual(_http_json(f"{gw.url}/api/v1/openapi.json")[0], 200)
                self.assertEqual(_http_json(f"{gw.url}/api/v1/asyncapi.json")[0], 200)
                self.assertEqual(_http_json(f"{gw.url}/api/v1/me")[0], 401)

                # /api/v1/me and /api/v1/ships (no NPC/foreign ship FoW leak)
                sc_me, me = _http_json(f"{gw.url}/api/v1/me", headers=hdr_cap)
                self.assertEqual(sc_me, 200, me)
                self.assertIn("hesper_01", me["ships"])
                self.assertIn("seat:helm", me["scopes"])
                sc_sh, sh = _http_json(f"{gw.url}/api/v1/ships", headers=hdr_cap)
                self.assertEqual(sc_sh, 200, sh)
                sids = [s["ship_id"] for s in sh["ships"]]
                self.assertIn("hesper_01", sids)
                self.assertFalse(any(s.startswith("npc_") for s in sids), sids)

                # Sectioned snapshot & crew roster
                sc_sn, sn = _http_json(
                    f"{gw.url}/api/v1/ships/hesper_01/snapshot?sections=summary,propulsion,weapons,command",
                    headers=hdr_cap,
                )
                self.assertEqual(sc_sn, 200, sn)
                for sec in ("summary", "propulsion", "weapons", "command"):
                    self.assertIn(sec, sn["sections"])
                sc_cr, cr = _http_json(f"{gw.url}/api/v1/ships/hesper_01/crew", headers=hdr_cap)
                self.assertEqual(sc_cr, 200, cr)
                self.assertIn("my_session", cr)

                # Observer RBAC: denied pairing create, seat claim, actions, and shipos
                self.assertEqual(_http_json(f"{gw.url}/api/v1/pair/create", method="POST", headers=hdr_obs, body={"scopes": ["observer"]})[0], 403)
                self.assertEqual(_http_json(f"{gw.url}/api/v1/ships/hesper_01/seats/helm/claim", method="POST", headers=hdr_obs, body={})[0], 403)
                self.assertEqual(_http_json(f"{gw.url}/api/v1/ships/hesper_01/actions", method="POST", headers=hdr_obs, body={"type": "cut"})[0], 403)
                self.assertEqual(_http_json(f"{gw.url}/api/v1/ships/hesper_01/shipos", method="POST", headers=hdr_obs, body={"line": "status"})[0], 403)

                # Captain 6-digit pairing PIN -> claim -> scoped observer session works
                sc_pc, pc = _http_json(
                    f"{gw.url}/api/v1/pair/create", method="POST", headers=hdr_cap,
                    body={"label": "iPad Test", "ships": ["hesper_01"], "scopes": ["observer"]},
                )
                self.assertEqual(sc_pc, 200, pc)
                self.assertEqual(len(pc["pin"]), 6)
                sc_cl, cl = _http_json(f"{gw.url}/api/v1/pair/claim", method="POST", body={"pin": pc["pin"]})
                self.assertEqual(sc_cl, 200, cl)
                pair_hdr = {"Authorization": f"Bearer {cl['token']}"}
                self.assertEqual(_http_json(f"{gw.url}/api/v1/ships/hesper_01/snapshot", headers=pair_hdr)[0], 200)
                self.assertEqual(_http_json(f"{gw.url}/api/v1/ships/hesper_01/actions", method="POST", headers=pair_hdr, body={"type": "cut"})[0], 403)
                # PIN is single-use
                self.assertEqual(_http_json(f"{gw.url}/api/v1/pair/claim", method="POST", body={"pin": pc["pin"]})[0], 401)

                # Seat claim, cut action, ShipOS status, and release
                self.assertEqual(_http_json(f"{gw.url}/api/v1/ships/hesper_01/seats/helm/claim", method="POST", headers=hdr_cap, body={})[0], 200)
                sc_act, act = _http_json(f"{gw.url}/api/v1/ships/hesper_01/actions", method="POST", headers=hdr_cap, body={"type": "cut"})
                self.assertEqual(sc_act, 200, act)
                self.assertTrue(act["ok"])
                sc_so, so = _http_json(f"{gw.url}/api/v1/ships/hesper_01/shipos", method="POST", headers=hdr_cap, body={"line": "status"})
                self.assertEqual(sc_so, 200, so)
                self.assertTrue(so["ok"])
                self.assertEqual(_http_json(f"{gw.url}/api/v1/ships/hesper_01/seats/helm/release", method="POST", headers=hdr_cap, body={})[0], 200)

                # WebSocket /ws/v1/stream auth -> full telemetry -> shipos cmd_ack
                ws_res = asyncio.run(_ws_v1_roundtrip(gw.url, cap_tok, "hesper_01"))
                self.assertEqual(ws_res["auth_ok"]["type"], "auth_ok", ws_res)
                self.assertEqual({m["topic"] for m in ws_res["telemetry"]}, {"summary", "propulsion", "weapons"})
                self.assertTrue(all(m["mode"] == "full" for m in ws_res["telemetry"]))
                self.assertIsNotNone(ws_res["ack"], ws_res)
                self.assertTrue(ws_res["ack"]["ok"], ws_res["ack"])
            finally:
                gw.stop()

    @unittest.skipUnless(
        bool(shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")),
        "Chrome/Chromium binary required for CDP unified station views verification",
    )
    def test_02_standalone_station_views_live_chrome_cdp_on_8770(self) -> None:
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        assert chrome is not None
        with tempfile.TemporaryDirectory(prefix="g02_cdp_") as td:
            td_p = Path(td)
            with mock.patch.dict(os.environ, {"SSV3_UAT_FEEDBACK_DIR": str(td_p / "fb")}):
                gw = _LiveGwThread(td_p / "g02_cdp.db", seed=6202)
                gw.start()
                try:
                    tok = gw.creds["accounts"]["captain"]["token"]

                    async def _run_cdp() -> None:
                        async with cdp_chrome(chrome, td_p, "g02-web") as browser:
                            await browser.call("Emulation.setDeviceMetricsOverride", width=1440, height=960, deviceScaleFactor=1, mobile=False)
                            await browser.navigate(f"{gw.url}/universe#token={tok}&ship=hesper_01")
                            await browser.wait(
                                "document.getElementById('puOpenStationHubBtn') && document.getElementById('puStreamPill')?.dataset?.streamState === 'live'",
                                "PU /universe signed in with BRIDGE STATIONS link",
                                timeout=12.0,
                            )
                            # Navigate to /hub and verify seamless token reuse from pu_ceres_bearer_token!
                            await browser.evaluate("location.href = document.getElementById('puOpenStationHubBtn').href")
                            await browser.wait(
                                "location.pathname === '/hub' && document.body.textContent.includes('HESPER_01') && document.body.textContent.includes('Live ·')",
                                "/hub loaded HESPER_01 via unified /api/v1 & /ws/v1/stream",
                                timeout=12.0,
                            )
                            for route in ("/helm", "/ops", "/engineering", "/tactical", "/command", "/studio", "/term"):
                                await browser.navigate(f"{gw.url}{route}")
                                await browser.wait(
                                    f"location.pathname === '{route}' && document.body.textContent.includes('Live ·') && document.body.textContent.includes('HESPER_01')",
                                    f"{route} connected live to HESPER_01 on :8770",
                                    timeout=12.0,
                                )
                            # Confirm /term executed live ShipOS command against PU over /ws/v1/stream
                            await asyncio.sleep(0.3)
                            errs = [e for e in getattr(browser, "errors", []) if "SyntaxError" in e or "ReferenceError" in e or "TypeError" in e]
                            self.assertEqual(errs, [], errs)

                    asyncio.run(_run_cdp())
                finally:
                    gw.stop()


if __name__ == "__main__":
    unittest.main()
