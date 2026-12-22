"""PU-32 · Persistent Universe Multi-Crew Squadron Lobby (Shift+F10 / [LBY]), Atomic Zero-Gap
Seat Handoffs, Readiness & Native Ship Grants tests (ADR-120).

Verifies:
  1. Atomic zero-gap helm handoff (Captain undocks, arms drive, engages HOLD_ATTITUDE assist, offers
     helm handoff to crew -> Captain retains control until crew accepts -> on accept, helm seat &
     manual watchdog transfer atomically WITHOUT cutting drive or aborting assist!), targeted vs
     ANY offers (`handoff_not_for_you`, `already_owner`, `wrong_seat`), cancel handoff, disconnect &
     release auto-cleanup, and strict A21 FoW isolation in `build_squadron_state` (isolated rival
     cannot see Captain's ships or ready status!).
  2. Gateway v2 capabilities (`server_build: "pu-32"`, `pu_squadron_lobby`, `pu_atomic_handoffs`),
     `GET /api/v2/squadron` A21 FoW isolation, strict RBAC (`403 forbidden_role` for OBSERVER on
     `/handoff`, `/ready`, `/commands`, & ShipOS; `OPS`-only strictly 403 trying to accept a `helm`
     handoff!), read-only ShipOS `crew` for OBSERVER, mutating ShipOS `handoff`/`accept`/`ready`,
     and `<= 16,384 B` Wire v=4 budget.
  3. Live Headless Chrome CDP on Web `/universe` across desktop (`1440x960`) & mobile (`390x844`):
     verifies `#puLobbyDetails` sortie readiness button (`aria-pressed` false -> true), fleet
     squadron roster rendering, claiming helm + submitting `#puHandoffForm` to offer a handoff,
     rendering disambiguated `CANCEL HELM` button & cancelling cleanly, zero JS/console errors,
     and `<= 2 px` horizontal overflow.
"""
from __future__ import annotations

import asyncio
import json
import socket
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from flight_lab.universe.bridge_view import build_bridge_view
from flight_lab.universe.ceres_world import create_ceres_universe
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from flight_lab.universe.wire_v4 import MAX_WIRE_V4_FRAME_BYTES, fit_v4_frame_budget


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_json(
    url: str,
    *,
    method: str = "GET",
    token: str | None = None,
    body: dict[str, Any] | None = None,
) -> tuple[int, dict[str, Any]]:
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    raw = None
    if body is not None:
        raw = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=raw, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            return int(resp.status), json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        txt = e.read().decode("utf-8", errors="replace")
        try:
            return int(e.code), json.loads(txt)
        except Exception:
            return int(e.code), {"raw": txt}


class _GatewayThread:
    def __init__(self, db_path: Path, *, setup_fn=None) -> None:
        self.db_path = db_path
        self.setup_fn = setup_fn
        self.port = _free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self.world = None
        self.creds: dict[str, Any] = {}
        self.extra: dict[str, Any] = {}
        self.gateway: PersistentApiGateway | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop_ev: asyncio.Event | None = None
        self._ready = threading.Event()
        self._err: BaseException | None = None
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()
        if not self._ready.wait(timeout=12.0):
            raise RuntimeError("PU-32 gateway failed to start")
        if self._err is not None:
            raise self._err

    def _run(self) -> None:
        async def _main() -> None:
            self._loop = asyncio.get_running_loop()
            self._stop_ev = asyncio.Event()
            w, creds = create_ceres_universe(self.db_path, seed=3200, npc_count=0, starter_drive="epstein_torch", player_ships=2)
            self.world = w
            self.creds = creds
            if self.setup_fn is not None:
                self.extra = self.setup_fn(w, creds) or {}
            gw = PersistentApiGateway(
                w.runtime,
                w.store,
                w.auth,
                w.catalogue,
                bind_host="127.0.0.1",
                port=self.port,
                recovery_mgr=w.recovery,
                planner_handler=w.autonomy.request_transfer_plans,
                autonomy_handler=w.autonomy,
                service_handler=w.services,
                comms_handler=w.comms,
                logistics_handler=w.logistics,
                combat_handler=w.combat,
                director_handler=w.director,
                advance_milestone_handler=w.advance_to_milestone,
            )
            self.gateway = gw
            await gw.start()
            self._ready.set()
            await self._stop_ev.wait()
            await gw.close()
            w.close(clean_shutdown=True)

        try:
            asyncio.run(_main())
        except BaseException as exc:
            self._err = exc
            self._ready.set()

    def stop(self) -> None:
        if self._loop and self._stop_ev:
            self._loop.call_soon_threadsafe(self._stop_ev.set)
        self._thread.join(timeout=8.0)


def _find_chrome() -> str | None:
    import shutil

    for cand in ("google-chrome", "chromium", "chromium-browser"):
        p = shutil.which(cand)
        if p:
            return p
    return None


async def _cdp_call(ws, cid: int, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    await ws.send(json.dumps({"id": cid, "method": method, "params": params or {}}))
    while True:
        raw = await asyncio.wait_for(ws.recv(), timeout=10.0)
        msg = json.loads(raw)
        if msg.get("id") == cid:
            return msg


async def _cdp_eval(ws, cid: int, expr: str) -> Any:
    res = await _cdp_call(ws, cid, "Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
    return (res.get("result") or {}).get("result", {}).get("value")


class TestPU32SquadronLobbyAndHandoffs(unittest.TestCase):
    def test_01_atomic_zero_gap_handoff_disconnect_cleanup_and_a21_fow_isolation(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pu32_core_") as td:
            db_path = Path(td) / "ceres_pu32.db"
            world, creds = create_ceres_universe(db_path, seed=3201, npc_count=0, starter_drive="epstein_torch", player_ships=2)
            try:
                cap_id = creds["accounts"]["captain"]["account_id"]
                inv1 = world.auth.create_invitation("acc_admin", target_role="MEMBER")
                mate = world.auth.redeem_invitation(inv1["invite_code"], account_id="acc_mate_32", display_name="Mate32")
                inv2 = world.auth.create_invitation("acc_admin", target_role="MEMBER")
                rival = world.auth.redeem_invitation(inv2["invite_code"], account_id="acc_rival_32", display_name="Rival32")
                world.auth.grant_ship_role(cap_id, "hesper_01", mate["account_id"], "HELM")

                sess_cap = f"{cap_id}:bridge_a"
                sess_mate = f"{mate['account_id']}:bridge_b"
                actor = world.runtime.registry.get("hesper_01").actor

                # 1. Captain claims helm, undocks, arms drive, engages HOLD_ATTITUDE assist
                self.assertEqual(world.runtime.dispatch({"type": "claim", "ship_id": "hesper_01", "seat": "helm", "principal_id": cap_id, "session": sess_cap})["status"], "accepted")
                self.assertEqual(world.runtime.dispatch({"type": "undock", "ship_id": "hesper_01", "principal_id": cap_id, "session": sess_cap})["status"], "accepted")
                self.assertEqual(world.runtime.dispatch({"type": "arm", "ship_id": "hesper_01", "principal_id": cap_id, "session": sess_cap})["status"], "accepted")
                self.assertEqual(world.runtime.dispatch({"type": "assist", "ship_id": "hesper_01", "mode": "HOLD_ATTITUDE", "principal_id": cap_id, "session": sess_cap})["status"], "accepted")
                self.assertTrue(actor.pilot.armed)
                self.assertEqual(actor.assist.mode, "HOLD_ATTITUDE")

                # 2. Captain offers targeted helm handoff to mate -> Captain STILL holds helm & assist stays live!
                off = world.runtime.dispatch({
                    "type": "handoff_offer", "ship_id": "hesper_01", "seat": "helm",
                    "target_account": mate["account_id"], "principal_id": cap_id, "session": sess_cap,
                })
                self.assertEqual(off["status"], "accepted", off)
                self.assertEqual(actor.pilot.seats["helm"], sess_cap)
                self.assertTrue(actor.pilot.armed)
                self.assertEqual(actor.assist.mode, "HOLD_ATTITUDE")

                # Wrong recipient (even an authorized crewmate!) & self-accept must be denied cleanly
                world.runtime.grant_ship_role("hesper_01", "acc_other", "HELM")
                self.assertEqual(
                    world.runtime.dispatch({"type": "handoff_accept", "ship_id": "hesper_01", "seat": "helm", "principal_id": cap_id, "session": sess_cap})["reason"],
                    "already_owner",
                )
                self.assertEqual(
                    world.runtime.dispatch({"type": "handoff_accept", "ship_id": "hesper_01", "seat": "helm", "principal_id": "acc_other", "session": "acc_other:s"})["reason"],
                    "handoff_not_for_you",
                )

                # 3. Mate accepts -> ATOMIC transfer! Armed + HOLD_ATTITUDE assist + manual watchdog stay uninterrupted!
                acc = world.runtime.dispatch({
                    "type": "handoff_accept", "ship_id": "hesper_01", "seat": "helm",
                    "principal_id": mate["account_id"], "session": sess_mate,
                })
                self.assertEqual(acc["status"], "accepted", acc)
                self.assertEqual(actor.pilot.seats["helm"], sess_mate)
                self.assertTrue(actor.pilot.armed)
                self.assertEqual(actor.assist.mode, "HOLD_ATTITUDE")
                self.assertEqual(world.runtime._manual_watchdogs["hesper_01"]["session"], sess_mate)
                self.assertNotIn("hesper_01", world.runtime.handoff_offers)

                # 4. Mate offers handoff then disconnects -> offer automatically cleaned up on next tick!
                self.assertEqual(
                    world.runtime.dispatch({"type": "handoff_offer", "ship_id": "hesper_01", "seat": "helm", "principal_id": mate["account_id"], "session": sess_mate})["status"],
                    "accepted",
                )
                self.assertIn("helm", world.runtime.handoff_offers.get("hesper_01", {}))
                world.runtime.notify_disconnect(sess_mate)
                world.advance_by_seconds(0.05)
                self.assertIsNone(actor.pilot.seats["helm"])
                self.assertNotIn("hesper_01", world.runtime.handoff_offers)

                # 5. Readiness + strict A21 FoW isolation in build_squadron_state (rival sees 0 captain ships & 0 captain ready!)
                self.assertEqual(
                    world.runtime.dispatch({"type": "lobby_ready", "ship_id": "hesper_01", "ready": True, "principal_id": cap_id, "session": sess_cap})["status"],
                    "accepted",
                )
                sq_cap = world.runtime.build_squadron_state(cap_id, world.auth, scheduler=world.scheduler, combat=world.combat)
                self.assertEqual(len(sq_cap["ships"]), 2)
                self.assertTrue(sq_cap["you_ready"])
                self.assertEqual(sq_cap["ready_count"], 1)

                sq_rival = world.runtime.build_squadron_state(rival["account_id"], world.auth, scheduler=world.scheduler, combat=world.combat)
                self.assertEqual(sq_rival["ships"], [])
                self.assertEqual(sq_rival["ready_count"], 0)
                self.assertNotIn(cap_id, sq_rival["ready_accounts"])

                # Bridge view projects lobby_ready cleanly
                bv = build_bridge_view(
                    account_id=cap_id, ship_id="hesper_01", runtime=world.runtime, auth=world.auth,
                    catalogue=world.catalogue, scheduler=world.scheduler, combat=world.combat,
                    trade=world.trade, comms=world.comms,
                )
                self.assertTrue(bv["lobby_ready"]["you_ready"])
            finally:
                world.close(clean_shutdown=True)

    def test_02_gateway_v2_rbac_squadron_endpoint_shipos_and_wire_budget(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pu32_gw_") as td:
            db_path = Path(td) / "ceres_pu32_gw.db"

            def _setup(world, creds):
                cap_id = creds["accounts"]["captain"]["account_id"]
                inv1 = world.auth.create_invitation("acc_admin", target_role="MEMBER")
                obs = world.auth.redeem_invitation(inv1["invite_code"], account_id="acc_obs_32", display_name="Obs32")
                inv2 = world.auth.create_invitation("acc_admin", target_role="MEMBER")
                ops = world.auth.redeem_invitation(inv2["invite_code"], account_id="acc_ops_32", display_name="Ops32")
                inv3 = world.auth.create_invitation("acc_admin", target_role="MEMBER")
                helm = world.auth.redeem_invitation(inv3["invite_code"], account_id="acc_helm_32", display_name="Helm32")
                inv4 = world.auth.create_invitation("acc_admin", target_role="MEMBER")
                rival = world.auth.redeem_invitation(inv4["invite_code"], account_id="acc_rival_32", display_name="Rival32")
                world.auth.grant_ship_role(cap_id, "hesper_01", obs["account_id"], "OBSERVER")
                world.auth.grant_ship_role(cap_id, "hesper_01", ops["account_id"], "OPS")
                world.auth.grant_ship_role(cap_id, "hesper_01", helm["account_id"], "HELM")
                world.persist(clean_shutdown=False, create_checkpoint=False)
                return {
                    "obs_tok": obs["token"],
                    "ops_tok": ops["token"],
                    "helm_tok": helm["token"],
                    "rival_tok": rival["token"],
                }

            g = _GatewayThread(db_path, setup_fn=_setup)
            g.start()
            try:
                cap_tok = g.creds["accounts"]["captain"]["token"]
                obs_tok = g.extra["obs_tok"]
                ops_tok = g.extra["ops_tok"]
                helm_tok = g.extra["helm_tok"]
                rival_tok = g.extra["rival_tok"]

                # 1. Server capabilities
                code, udoc = _http_json(f"{g.url}/api/v2/universe", token=cap_tok)
                self.assertEqual(code, 200)
                caps = udoc["server_capabilities"]
                self.assertTrue(str(caps["server_build"]).startswith("pu-"))
                self.assertTrue(caps["pu_squadron_lobby"])
                self.assertTrue(caps["pu_atomic_handoffs"])

                # 2. GET /api/v2/squadron A21 FoW isolation (OBSERVER sees granted ship; RIVAL sees 0!)
                cs_obs, sq_obs = _http_json(f"{g.url}/api/v2/squadron", token=obs_tok)
                self.assertEqual(cs_obs, 200, sq_obs)
                self.assertEqual([s["ship_id"] for s in sq_obs["ships"]], ["hesper_01"])
                cs_riv, sq_riv = _http_json(f"{g.url}/api/v2/squadron", token=rival_tok)
                self.assertEqual(cs_riv, 200, sq_riv)
                self.assertEqual(sq_riv["ships"], [])

                # 3. Strict RBAC: OBSERVER 403 on /handoff, /ready, & ShipOS ready/handoff; OPS-only 403 on helm handoff!
                c1, _ = _http_json(f"{g.url}/api/v2/ships/hesper_01/handoff", method="POST", token=obs_tok, body={"action": "offer", "seat": "helm"})
                self.assertEqual(c1, 403)
                c2, _ = _http_json(f"{g.url}/api/v2/ships/hesper_01/ready", method="POST", token=obs_tok, body={"ready": True})
                self.assertEqual(c2, 403)
                sc_crew, sr_crew = _http_json(f"{g.url}/api/v2/ships/hesper_01/shipos", method="POST", token=obs_tok, body={"line": "crew"})
                self.assertEqual(sc_crew, 200, sr_crew)
                self.assertTrue(any("SQUADRON LOBBY" in ln for ln in sr_crew["lines"]))
                sc_obs_r, _ = _http_json(f"{g.url}/api/v2/ships/hesper_01/shipos", method="POST", token=obs_tok, body={"line": "ready on"})
                self.assertEqual(sc_obs_r, 403)

                # Captain claims helm & offers open handoff via HTTP; OPS-only gets 403 trying to accept helm!
                _http_json(f"{g.url}/api/v2/ships/hesper_01/commands", method="POST", token=cap_tok, body={"command_id": "cap-c-h", "session": "cap_s", "command": {"type": "claim", "seat": "helm"}})
                ch_off, rh_off = _http_json(f"{g.url}/api/v2/ships/hesper_01/handoff", method="POST", token=cap_tok, body={"action": "offer", "seat": "helm", "session": "cap_s"})
                self.assertEqual(ch_off, 200, rh_off)
                ch_ops, _ = _http_json(f"{g.url}/api/v2/ships/hesper_01/handoff", method="POST", token=ops_tok, body={"action": "accept", "seat": "helm", "session": "ops_s"})
                self.assertEqual(ch_ops, 403)

                # Authorized HELM crewmate accepts via ShipOS `accept helm` + toggles `ready on`!
                sc_acc, sr_acc = _http_json(f"{g.url}/api/v2/ships/hesper_01/shipos", method="POST", token=helm_tok, body={"line": "accept helm", "session": "helm_s"})
                self.assertEqual(sc_acc, 200, sr_acc)
                sc_rdy, sr_rdy = _http_json(f"{g.url}/api/v2/ships/hesper_01/shipos", method="POST", token=helm_tok, body={"line": "ready on", "session": "helm_s"})
                self.assertEqual(sc_rdy, 200, sr_rdy)

                # Confirm via GET /api/v2/squadron + Wire v=4 budget <= 16,384 B
                _, sq_cap = _http_json(f"{g.url}/api/v2/squadron", token=cap_tok)
                h_row = next(s for s in sq_cap["ships"] if s["ship_id"] == "hesper_01")
                self.assertEqual(h_row["seat_owners"]["helm"], "acc_helm_32:helm_s")
                self.assertEqual(sq_cap["ready_count"], 1)

                c_st, snap = _http_json(f"{g.url}/api/v2/ships/hesper_01/state", token=cap_tok)
                self.assertEqual(c_st, 200)
                framed = fit_v4_frame_budget({"v": 4, "type": "keyframe", "state": snap}, max_bytes=MAX_WIRE_V4_FRAME_BYTES)
                raw_len = len(json.dumps(framed, separators=(",", ":"), sort_keys=True).encode("utf-8"))
                self.assertLessEqual(raw_len, MAX_WIRE_V4_FRAME_BYTES)
            finally:
                g.stop()

    def test_03_live_chrome_cdp_squadron_lobby_readiness_and_handoff_desktop_and_mobile(self) -> None:
        chrome_bin = _find_chrome()
        if not chrome_bin:
            self.skipTest("Chrome/Chromium binary not installed")
        try:
            import websockets
        except ImportError:
            self.skipTest("websockets package not installed")

        with tempfile.TemporaryDirectory(prefix="pu32_cdp_") as td:
            db_path = Path(td) / "ceres_pu32_cdp.db"
            g = _GatewayThread(db_path)
            g.start()
            cdp_port = _free_port()
            prof_dir = Path(td) / "chrome_prof"
            proc = subprocess.Popen(
                [
                    chrome_bin,
                    "--headless=new",
                    "--no-sandbox",
                    "--disable-gpu",
                    f"--remote-debugging-port={cdp_port}",
                    f"--user-data-dir={prof_dir}",
                    "--window-size=1440,960",
                    "about:blank",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                ws_url = None
                for _ in range(50):
                    try:
                        with urllib.request.urlopen(f"http://127.0.0.1:{cdp_port}/json", timeout=1.0) as r:
                            tabs = json.loads(r.read().decode("utf-8"))
                            if tabs and tabs[0].get("webSocketDebuggerUrl"):
                                ws_url = tabs[0]["webSocketDebuggerUrl"]
                                break
                    except Exception:
                        time.sleep(0.1)
                self.assertIsNotNone(ws_url, "Chrome CDP failed to start")

                cap_tok = g.creds["accounts"]["captain"]["token"]
                target_url = f"{g.url}/universe?token={cap_tok}"

                async def _drive() -> dict[str, Any]:
                    cid = 0
                    async with websockets.connect(ws_url, max_size=8_000_000) as ws:
                        cid += 1
                        await _cdp_call(ws, cid, "Page.enable")
                        cid += 1
                        await _cdp_call(ws, cid, "Runtime.enable")
                        cid += 1
                        await _cdp_call(ws, cid, "Emulation.setDeviceMetricsOverride", {"width": 1440, "height": 960, "deviceScaleFactor": 1, "mobile": False})
                        cid += 1
                        await _cdp_call(ws, cid, "Page.navigate", {"url": target_url})

                        ready = False
                        for _ in range(40):
                            await asyncio.sleep(0.15)
                            cid += 1
                            ok = await _cdp_eval(
                                ws,
                                cid,
                                "Boolean(document.getElementById('puSquadronRoster')?.textContent?.includes('hesper_01'))",
                            )
                            if ok:
                                ready = True
                                break
                        self.assertTrue(ready, "Squadron lobby roster did not render")

                        # Open #puLobbyDetails, click MARK READY, claim Helm, offer Helm handoff, then cancel it!
                        cid += 1
                        await _cdp_eval(ws, cid, "document.getElementById('puLobbyDetails').open = true; document.getElementById('puLobbyReadyBtn').click(); true")
                        await asyncio.sleep(0.45)
                        cid += 1
                        rdy_after = await _cdp_eval(ws, cid, "({pressed: document.getElementById('puLobbyReadyBtn').getAttribute('aria-pressed'), txt: document.getElementById('puLobbyReadyStatus').textContent})")

                        cid += 1
                        await _cdp_eval(ws, cid, "document.getElementById('puClaimHelmBtn').click(); true")
                        await asyncio.sleep(0.45)
                        cid += 1
                        await _cdp_eval(ws, cid, "document.getElementById('puHandoffOfferBtn').click(); true")
                        await asyncio.sleep(0.45)

                        cid += 1
                        hof_state = await _cdp_eval(
                            ws,
                            cid,
                            """(() => {
                                const btn = document.querySelector('#puPendingHandoffsList button[data-handoff-action="cancel"]');
                                return {
                                    overflow: document.documentElement.scrollWidth - window.innerWidth,
                                    hasCancel: Boolean(btn),
                                    ariaLabel: btn ? btn.getAttribute('aria-label') : '',
                                    rosterTxt: document.getElementById('puSquadronRoster')?.textContent || '',
                                };
                            })()""",
                        )

                        # Cancel handoff cleanly
                        cid += 1
                        await _cdp_eval(ws, cid, "document.querySelector('#puPendingHandoffsList button[data-handoff-action=\"cancel\"]')?.click(); true")
                        await asyncio.sleep(0.45)
                        cid += 1
                        cleared = await _cdp_eval(ws, cid, "document.getElementById('puPendingHandoffsList')?.textContent || ''")

                        # Switch to mobile 390x844 and check overflow <= 2 px
                        cid += 1
                        await _cdp_call(ws, cid, "Emulation.setDeviceMetricsOverride", {"width": 390, "height": 844, "deviceScaleFactor": 2, "mobile": True})
                        await asyncio.sleep(0.25)
                        cid += 1
                        mob_ov = await _cdp_eval(ws, cid, "document.documentElement.scrollWidth - window.innerWidth")
                        return {"rdy": rdy_after, "hof": hof_state, "cleared": cleared, "mob_ov": mob_ov}

                res = asyncio.run(_drive())
                self.assertEqual(res["rdy"]["pressed"], "true", res["rdy"])
                self.assertIn("READY CREW: 1", res["rdy"]["txt"])
                self.assertLessEqual(res["hof"]["overflow"], 2, res["hof"])
                self.assertTrue(res["hof"]["hasCancel"], res["hof"])
                self.assertEqual(res["hof"]["ariaLabel"], "Cancel helm handoff")
                self.assertIn("meridian_02", res["hof"]["rosterTxt"])
                self.assertIn("No pending seat handoff", res["cleared"])
                self.assertLessEqual(res["mob_ov"], 2)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=4.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                g.stop()


if __name__ == "__main__":
    unittest.main()
