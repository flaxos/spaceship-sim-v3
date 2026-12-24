"""PU-35 End-to-End Automated Verification: Career Logbook, Zero-Sum Crew Credit Transfers,
Autonomous Multi-Ship Fleet Charters, Strict RBAC, ShipOS & Live Web CDP (ADR-123).
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import unittest
import urllib.error
import urllib.request

from flight_lab.motion import add
from flight_lab.universe.ceres_world import create_ceres_universe, open_ceres_universe
from flight_lab.universe.gateway_v2 import PersistentApiGateway


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_json(
    url: str,
    *,
    method: str = "GET",
    token: str | None = None,
    payload: dict | None = None,
) -> tuple[int, dict]:
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            return int(resp.status), json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            body = json.loads(raw)
        except Exception:
            body = {"raw": raw}
        return int(e.code), body


def _find_chrome() -> str | None:
    for cand in ("google-chrome", "chromium", "chromium-browser", "google-chrome-stable"):
        p = shutil.which(cand)
        if p:
            return p
    return None


def _seed_hangar_ice_via_mining(world, ship_id: str, amount_kg: float = 100.0) -> None:
    """Conserved PU-33 mining -> PU-34 hangar deposit at ceres_low_depot."""
    now_ns = int(world.runtime.clock.sim_time_ns)
    dep_st = world.mining.get_deposit_state_bci("belt_ceres_ice_01", now_ns)
    assert dep_st is not None
    _dep, d_pos, d_vel = dep_st
    node = world.scheduler.nodes[ship_id]
    node.fidelity = "COAST_NUMERIC"
    node.docked_station_id = None
    node.docked_berth_id = None
    node.position_m = add(d_pos, (100.0, 0.0, 0.0))
    node.velocity_mps = d_vel
    node.epoch_ns = now_ns
    world.sync_ship_actors_from_nodes([ship_id])

    rp = world.prospect_ship_deposit(ship_id, deposit_id="belt_ceres_ice_01", principal_id="acc_captain")
    assert rp["ok"], rp
    re = world.extract_ship_deposit(
        ship_id, deposit_id="belt_ceres_ice_01", amount_kg=amount_kg,
        principal_id="acc_captain", session="acc_captain:mine",
    )
    assert re["ok"], re

    port_s = world.catalogue.port_state_bci("ceres_low_depot", "berth_alpha", int(world.runtime.clock.sim_time_ns))
    node.fidelity = "DOCKED"
    node.docked_station_id = "ceres_low_depot"
    node.docked_berth_id = "berth_alpha"
    node.position_m = port_s.position_m
    node.velocity_mps = port_s.velocity_mps
    world.sync_ship_actors_from_nodes([ship_id])

    rd = world.transfer_ship_hangar(
        ship_id, action="deposit", commodity_id="water_ice_kg",
        amount_kg=amount_kg, principal_id="acc_captain",
    )
    assert rd["ok"], rd


class TestPu35CareerLedgerAndFleetCharters(unittest.TestCase):
    def test_01_zero_sum_crew_payments_career_logbook_isolation_and_autonomous_hangar_shuttle_charter(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pu35_core_") as td:
            db = Path(td) / "ceres_pu35.db"
            world, _tokens = create_ceres_universe(db, starter_drive="epstein_torch")
            try:
                world.runtime.start()

                # 1. Zero-sum crew credit transfer + idempotency + guards
                cap_w0 = int(world.trade.wallets["wallet_acct_acc_captain"]["balance_minor"])
                crew_w0 = int(world.trade.wallets["wallet_acct_acc_crew"]["balance_minor"])
                seed0 = int(world.trade.seed_capital_minor)

                r_self = world.transfer_credits(from_account_id="acc_captain", to_account_id="acc_captain", amount_cr=100.0)
                self.assertFalse(r_self["ok"])
                self.assertEqual(r_self["reason"], "cannot_pay_self")

                r_unk = world.transfer_credits(from_account_id="acc_captain", to_account_id="acc_ghost", amount_cr=100.0)
                self.assertFalse(r_unk["ok"])
                self.assertEqual(r_unk["reason"], "unknown_recipient")
                self.assertEqual(r_unk["http_status"], 404)

                r_pay = world.transfer_credits(
                    from_account_id="acc_captain", to_account_id="acc_crew",
                    amount_cr=750.0, memo="Belt mining split", command_id="pay-split-1",
                )
                self.assertTrue(r_pay["ok"], r_pay)
                self.assertEqual(int(world.trade.wallets["wallet_acct_acc_captain"]["balance_minor"]), cap_w0 - 75_000)
                self.assertEqual(int(world.trade.wallets["wallet_acct_acc_crew"]["balance_minor"]), crew_w0 + 75_000)
                self.assertEqual(int(world.trade.seed_capital_minor), seed0)

                # Replay idempotency
                r_pay2 = world.transfer_credits(
                    from_account_id="acc_captain", to_account_id="acc_crew",
                    amount_cr=750.0, memo="Belt mining split", command_id="pay-split-1",
                )
                self.assertEqual(r_pay2["receipt_id"], r_pay["receipt_id"])
                self.assertEqual(int(world.trade.wallets["wallet_acct_acc_captain"]["balance_minor"]), cap_w0 - 75_000)
                self.assertTrue(world.trade.reconcile_ledger()["ok"])

                # 2. Seed conserved 100 kg water_ice_kg in ceres_low_depot Personal Hangar via PU-33 + PU-34
                _seed_hangar_ice_via_mining(world, "hesper_01", amount_kg=100.0)

                # 3. Strict A21 owner isolation on Career Logbook
                inv_r = world.auth.create_invitation("acc_admin", target_role="MEMBER")
                world.auth.redeem_invitation(inv_r["invite_code"], account_id="acc_rival", display_name="Rival")
                car_cap = world.get_account_career("acc_captain")
                car_riv = world.get_account_career("acc_rival")
                self.assertTrue(car_cap["ok"])
                self.assertGreaterEqual(car_cap["stats"]["asteroids_mined_kg"], 100.0)
                self.assertGreaterEqual(car_cap["stats"]["crew_payments_sent_cr"], 750.0)
                self.assertEqual(car_riv["stats"]["asteroids_mined_kg"], 0.0)
                self.assertEqual(car_riv["stats"]["owned_ship_count"], 0)
                self.assertEqual(car_riv["recent_receipts"], [])

                # 4. Strict human pilot yield: claiming Helm immediately pauses Fleet Charter!
                world.runtime.dispatch({"type": "claim", "ship_id": "hesper_01", "seat": "helm", "principal_id": "acc_captain", "session": "acc_captain:s1"})
                r_ch_held = world.manage_ship_charter(
                    "hesper_01",
                    payload={
                        "action": "start",
                        "mode": "HANGAR_SHUTTLE",
                        "source_station_id": "ceres_low_depot",
                        "dest_station_id": "ceres_high_depot",
                        "commodity_id": "water_ice_kg",
                        "amount_kg": 100.0,
                        "max_runs": 1,
                    },
                    principal_id="acc_captain",
                )
                self.assertTrue(r_ch_held["ok"], r_ch_held)
                self.assertEqual(r_ch_held["charter"]["status"], "PAUSED")
                self.assertEqual(r_ch_held["charter"]["pause_reason"], "human_helm_control")

                # 5. Release Helm & resume -> charter withdraws 100 kg from low depot hangar & dispatches real AutonomyController flight!
                world.runtime.dispatch({"type": "release", "ship_id": "hesper_01", "seat": "helm", "principal_id": "acc_captain", "session": "acc_captain:s1"})
                r_res = world.manage_ship_charter("hesper_01", payload={"action": "resume"}, principal_id="acc_captain")
                self.assertTrue(r_res["ok"], r_res)
                ch_live = r_res["charter"]
                self.assertEqual(ch_live["status"], "ACTIVE", ch_live)
                self.assertEqual(ch_live["phase"], "TRANSIT_OUTBOUND")
                self.assertIsNotNone(ch_live["active_plan_id"])
                self.assertEqual(world.trade.hangar_storage.get(("ceres_low_depot", "acc_captain", "water_ice_kg"), 0), 0)
                self.assertAlmostEqual(float(world.scheduler.nodes["hesper_01"].engineering.cargo_mass_kg), 100.0, delta=0.2)

                # Persist mid-charter to SQLite, close, reopen!
                world.persist(clean_shutdown=True, create_checkpoint=True)
            finally:
                world.store.close()

            world2 = open_ceres_universe(db, require_recovery_if_unclean=True)
            try:
                world2.runtime.start()
                ch2 = world2.get_ship_charter("hesper_01")["charter"]
                self.assertIsNotNone(ch2)
                self.assertEqual(ch2["status"], "ACTIVE")
                self.assertEqual(ch2["phase"], "TRANSIT_OUTBOUND")

                # 6. Advance shared universe clock through the real orbital transfer until arrival & auto-deposit at ceres_high_depot!
                for _ in range(80):
                    world2.advance_by_seconds(180.0)
                    ch_now = world2.get_ship_charter("hesper_01")["charter"]
                    if ch_now["status"] == "COMPLETED":
                        break
                ch_final = world2.get_ship_charter("hesper_01")["charter"]
                self.assertEqual(ch_final["status"], "COMPLETED", ch_final)
                self.assertEqual(ch_final["runs_completed"], 1)
                self.assertAlmostEqual(ch_final["total_moved_kg"], 100.0, delta=0.2)
                self.assertEqual(world2.scheduler.nodes["hesper_01"].docked_station_id, "ceres_high_depot")
                self.assertEqual(
                    world2.trade.hangar_storage.get(("ceres_high_depot", "acc_captain", "water_ice_kg"), 0),
                    100_000,
                )

                car_after = world2.get_account_career("acc_captain")
                self.assertEqual(car_after["stats"]["charter_runs_completed"], 1)
                rec_ok = world2.trade.reconcile_ledger()
                self.assertTrue(rec_ok["ok"], rec_ok)
                self.assertEqual(rec_ok["phantom_replenishments"], 0)
            finally:
                world2.store.close()

    def test_02_gateway_v2_career_pay_charter_strict_rbac_and_shipos_parity(self) -> None:
        async def _run() -> None:
            with tempfile.TemporaryDirectory(prefix="pu35_gw_") as td:
                db = Path(td) / "ceres_pu35_gw.db"
                world, tokens = create_ceres_universe(db, starter_drive="epstein_torch")
                inv_obs = world.auth.create_invitation("acc_admin", target_role="MEMBER")
                obs = world.auth.redeem_invitation(inv_obs["invite_code"], account_id="acc_obs", display_name="Observer")
                world.auth.grant_ship_role("acc_captain", "hesper_01", "acc_obs", "OBSERVER")

                inv_ops = world.auth.create_invitation("acc_admin", target_role="MEMBER")
                ops_acct = world.auth.redeem_invitation(inv_ops["invite_code"], account_id="acc_ops", display_name="Ops")
                world.auth.grant_ship_role("acc_captain", "hesper_01", "acc_ops", "OPS")

                inv_riv = world.auth.create_invitation("acc_admin", target_role="MEMBER")
                riv = world.auth.redeem_invitation(inv_riv["invite_code"], account_id="acc_riv", display_name="Rival")

                world.runtime.start()
                world.persist(clean_shutdown=False, create_checkpoint=False)

                port = _free_port()
                gw = PersistentApiGateway(
                    world.runtime,
                    world.store,
                    world.auth,
                    world.catalogue,
                    bind_host="127.0.0.1",
                    port=port,
                    autonomy_handler=world.autonomy,
                    service_handler=world.trade,
                    comms_handler=world.comms,
                    combat_handler=world.combat,
                )
                await gw.start()
                base = f"http://127.0.0.1:{port}"
                cap_tok = tokens["accounts"]["captain"]["token"]
                crew_tok = tokens["accounts"]["crew"]["token"]  # HELM + ENGINEERING (not CAPTAIN/LOGISTICS!)
                obs_tok = obs["token"]
                ops_tok = ops_acct["token"]
                riv_tok = riv["token"]
                try:
                    # 1. Server capabilities
                    c_u, udoc = await asyncio.to_thread(_http_json, f"{base}/api/v2/universe", token=cap_tok)
                    self.assertEqual(c_u, 200)
                    caps = udoc.get("server_capabilities") or {}
                    self.assertTrue(str(caps.get("server_build", "")).startswith("pu-"))
                    self.assertTrue(caps.get("pu_career_logbook"))
                    self.assertTrue(caps.get("pu_fleet_charters"))

                    # 2. GET /api/v2/career & POST /api/v2/wallet/transfer
                    c_pay, r_pay = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/wallet/transfer",
                        method="POST", token=cap_tok,
                        payload={"to_account_id": "acc_crew", "amount_cr": 300.0, "memo": "Bonus"},
                    )
                    self.assertEqual(c_pay, 200, r_pay)
                    c_car, r_car = await asyncio.to_thread(_http_json, f"{base}/api/v2/career", token=cap_tok)
                    self.assertEqual(c_car, 200, r_car)
                    self.assertEqual(r_car["stats"]["crew_payments_sent_cr"], 300.0)

                    c_rcar, r_rcar = await asyncio.to_thread(_http_json, f"{base}/api/v2/career", token=riv_tok)
                    self.assertEqual(c_rcar, 200)
                    self.assertEqual(r_rcar["recent_receipts"], [])

                    # 3. GET /charter: 200 for OBSERVER, 404 for ungranted rival
                    c_co, _ = await asyncio.to_thread(_http_json, f"{base}/api/v2/ships/hesper_01/charter", token=obs_tok)
                    self.assertEqual(c_co, 200)
                    c_cr, _ = await asyncio.to_thread(_http_json, f"{base}/api/v2/ships/hesper_01/charter", token=riv_tok)
                    self.assertEqual(c_cr, 404)

                    # 4. POST /charter strict CAPTAIN/LOGISTICS RBAC: 403 for OBSERVER, OPS-only, AND ENGINEERING-only!
                    for bad_tok in (obs_tok, ops_tok, crew_tok):
                        c_b, _ = await asyncio.to_thread(
                            _http_json, f"{base}/api/v2/ships/hesper_01/charter",
                            method="POST", token=bad_tok,
                            payload={"action": "start", "mode": "SPOT_TRADE", "dest_station_id": "ceres_high_depot", "commodity_id": "water_ice_kg", "max_runs": 2},
                        )
                        self.assertEqual(c_b, 403)

                    c_ch, r_ch = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/ships/hesper_01/charter",
                        method="POST", token=cap_tok,
                        payload={"action": "start", "mode": "SPOT_TRADE", "dest_station_id": "ceres_high_depot", "commodity_id": "water_ice_kg", "amount_kg": 40.0, "max_runs": 2},
                    )
                    self.assertEqual(c_ch, 200, r_ch)
                    self.assertEqual(r_ch["charter"]["status"], "ACTIVE")

                    # 5. PU ShipOS parity
                    c_sc, r_sc = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/ships/hesper_01/shipos",
                        method="POST", token=obs_tok, payload={"line": "career"},
                    )
                    self.assertEqual(c_sc, 200, r_sc)
                    self.assertTrue(any("CAREER LOGBOOK" in ln for ln in r_sc.get("lines", [])))

                    c_sch_bad, _ = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/ships/hesper_01/shipos",
                        method="POST", token=crew_tok, payload={"line": "stopcharter"},
                    )
                    self.assertEqual(c_sch_bad, 403)

                    c_sch_ok, r_sch_ok = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/ships/hesper_01/shipos",
                        method="POST", token=cap_tok, payload={"line": "stopcharter"},
                    )
                    self.assertEqual(c_sch_ok, 200, r_sch_ok)
                    self.assertEqual(r_sch_ok["result"]["charter"]["status"], "CANCELLED")
                    self.assertTrue(world.trade.reconcile_ledger()["ok"])
                finally:
                    await gw.close()
                    world.store.close()

        asyncio.run(_run())

    def test_03_live_web_universe_cdp_career_pay_and_charter_desktop_and_mobile(self) -> None:
        chrome = _find_chrome()
        if not chrome:
            self.skipTest("Headless Chrome/Chromium binary not installed")

        async def _run() -> None:
            with tempfile.TemporaryDirectory(prefix="pu35_cdp_") as td:
                db = Path(td) / "ceres_pu35_cdp.db"
                world, tokens = create_ceres_universe(db, starter_drive="epstein_torch")
                world.runtime.start()
                world.persist(clean_shutdown=False, create_checkpoint=False)

                port = _free_port()
                gw = PersistentApiGateway(
                    world.runtime,
                    world.store,
                    world.auth,
                    world.catalogue,
                    bind_host="127.0.0.1",
                    port=port,
                    autonomy_handler=world.autonomy,
                    service_handler=world.trade,
                    comms_handler=world.comms,
                    combat_handler=world.combat,
                )
                await gw.start()
                cdp_port = _free_port()
                user_dir = Path(td) / "chrome_profile"
                proc = subprocess.Popen(
                    [
                        chrome,
                        "--headless=new",
                        "--disable-gpu",
                        "--no-sandbox",
                        "--disable-dev-shm-usage",
                        f"--remote-debugging-port={cdp_port}",
                        f"--user-data-dir={user_dir}",
                        "about:blank",
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                try:
                    ws_url = ""
                    for _ in range(40):
                        try:
                            with urllib.request.urlopen(f"http://127.0.0.1:{cdp_port}/json/list", timeout=1.0) as r:
                                tabs = json.loads(r.read().decode("utf-8"))
                            for t in tabs:
                                if t.get("type") == "page" and t.get("webSocketDebuggerUrl"):
                                    ws_url = str(t["webSocketDebuggerUrl"])
                                    break
                            if ws_url:
                                break
                        except Exception:
                            pass
                        await asyncio.sleep(0.15)
                    self.assertTrue(ws_url, "Chrome CDP tab did not open")

                    import websockets

                    cap_tok = tokens["accounts"]["captain"]["token"]
                    url = f"http://127.0.0.1:{port}/universe?token={cap_tok}"
                    errors: list[str] = []
                    msg_id = 0
                    crew_bal0 = int(world.trade.wallets["wallet_acct_acc_crew"]["balance_minor"])

                    async with websockets.connect(ws_url, max_size=8_000_000) as ws:
                        async def cdp(method: str, params: dict | None = None) -> dict:
                            nonlocal msg_id
                            msg_id += 1
                            cid = msg_id
                            await ws.send(json.dumps({"id": cid, "method": method, "params": params or {}}))
                            while True:
                                raw = await asyncio.wait_for(ws.recv(), timeout=10.0)
                                msg = json.loads(raw)
                                if msg.get("method") == "Runtime.exceptionThrown":
                                    errors.append(f"exception:{msg.get('params')}")
                                elif msg.get("method") == "Log.entryAdded":
                                    ent = (msg.get("params") or {}).get("entry") or {}
                                    if ent.get("level") == "error":
                                        errors.append(f"console_error:{ent.get('text')}")
                                if msg.get("id") == cid:
                                    return msg.get("result") or {}

                        await cdp("Page.enable")
                        await cdp("Runtime.enable")
                        await cdp("Log.enable")
                        await cdp("Emulation.setDeviceMetricsOverride", {"width": 1440, "height": 960, "deviceScaleFactor": 1, "mobile": False})
                        await cdp("Page.navigate", {"url": url})

                        for _ in range(50):
                            res = await cdp("Runtime.evaluate", {
                                "expression": "document.getElementById('puCareerReadout')?.textContent || ''",
                                "returnByValue": True,
                            })
                            if "WALLET" in str((res.get("result") or {}).get("value") or ""):
                                break
                            await asyncio.sleep(0.15)

                        # Open #puCareerDetails & submit crew payment of 250 Cr to acc_crew
                        await cdp("Runtime.evaluate", {
                            "expression": """
                            (() => {
                              const d = document.getElementById('puCareerDetails');
                              if (d) d.open = true;
                              document.getElementById('puPayTargetInput').value = 'acc_crew';
                              document.getElementById('puPayAmountInput').value = '250';
                              document.getElementById('puPayMemoInput').value = 'Watch pay';
                              document.getElementById('puPayCrewBtn')?.click();
                            })()
                            """,
                            "returnByValue": True,
                        })
                        for _ in range(30):
                            if int(world.trade.wallets["wallet_acct_acc_crew"]["balance_minor"]) == crew_bal0 + 25_000:
                                break
                            await asyncio.sleep(0.15)
                        self.assertEqual(int(world.trade.wallets["wallet_acct_acc_crew"]["balance_minor"]), crew_bal0 + 25_000)

                        # Start & stop a SPOT_TRADE Fleet Charter via DOM form
                        await cdp("Runtime.evaluate", {
                            "expression": """
                            (() => {
                              document.getElementById('puCharterModeSelect').value = 'SPOT_TRADE';
                              document.getElementById('puCharterDestSelect').value = 'ceres_high_depot';
                              document.getElementById('puCharterCommSelect').value = 'water_ice_kg';
                              document.getElementById('puCharterRunsInput').value = '2';
                              document.getElementById('puCharterStartBtn')?.click();
                            })()
                            """,
                            "returnByValue": True,
                        })
                        for _ in range(35):
                            ch_cur = world.get_ship_charter("hesper_01")["charter"]
                            if ch_cur and ch_cur["status"] == "ACTIVE":
                                break
                            await asyncio.sleep(0.15)
                        self.assertEqual(world.get_ship_charter("hesper_01")["charter"]["status"], "ACTIVE")

                        # Desktop overflow <= 2 px
                        ov_d = await cdp("Runtime.evaluate", {
                            "expression": "({sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth})",
                            "returnByValue": True,
                        })
                        dv = (ov_d.get("result") or {}).get("value") or {}
                        self.assertLessEqual(int(dv.get("sw", 0)), int(dv.get("cw", 0)) + 2, dv)

                        # Mobile 390x844 overflow <= 2 px
                        await cdp("Emulation.setDeviceMetricsOverride", {"width": 390, "height": 844, "deviceScaleFactor": 2, "mobile": True})
                        await asyncio.sleep(0.2)
                        ov_m = await cdp("Runtime.evaluate", {
                            "expression": "({sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth})",
                            "returnByValue": True,
                        })
                        mv = (ov_m.get("result") or {}).get("value") or {}
                        self.assertLessEqual(int(mv.get("sw", 0)), int(mv.get("cw", 0)) + 2, mv)

                        # Cancel charter cleanly
                        await cdp("Runtime.evaluate", {
                            "expression": "document.getElementById('puCharterStopBtn')?.click()",
                            "returnByValue": True,
                        })
                        for _ in range(30):
                            ch_cur = world.get_ship_charter("hesper_01")["charter"]
                            if ch_cur and ch_cur["status"] == "CANCELLED":
                                break
                            await asyncio.sleep(0.15)
                        self.assertEqual(world.get_ship_charter("hesper_01")["charter"]["status"], "CANCELLED")
                        self.assertTrue(world.trade.reconcile_ledger()["ok"])
                        self.assertEqual(errors, [], f"Browser errors: {errors}")
                finally:
                    proc.terminate()
                    try:
                        proc.wait(timeout=3.0)
                    except Exception:
                        proc.kill()
                    await gw.close()
                    world.store.close()

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
