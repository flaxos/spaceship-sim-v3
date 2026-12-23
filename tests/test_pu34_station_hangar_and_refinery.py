"""PU-34 End-to-End Automated Verification: Station Hangar Warehouses, Conserved Player
Refinery Work Orders, Offline Batch Completion, Strict RBAC, ShipOS & Live Web CDP (ADR-122).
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
from flight_lab.universe.refinery import PLAYER_REFINERY_RECIPES, audit_player_refinery_recipes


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


def _mine_and_redock_water_ice(world, ship_id: str, amount_kg: float = 200.0) -> None:
    """Run real PU-33 asteroid mining to harvest conserved water_ice_kg, then dock at ceres_low_depot."""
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

    rem = float(amount_kg)
    rec = world.runtime.registry.get(ship_id)
    while rem > 0.1:
        chunk = min(100.0, rem)
        rec.actor.systems.pd_capacitor_mj = 12.0
        node.engineering.temp_k = 310.0
        node.engineering.thermal_tripped = False
        re = world.extract_ship_deposit(
            ship_id, deposit_id="belt_ceres_ice_01", amount_kg=chunk,
            principal_id="acc_captain", session="acc_captain:mine",
        )
        assert re["ok"], re
        rem -= float(re["extracted_kg"])

    port_s = world.catalogue.port_state_bci("ceres_low_depot", "berth_alpha", int(world.runtime.clock.sim_time_ns))
    node.fidelity = "DOCKED"
    node.docked_station_id = "ceres_low_depot"
    node.docked_berth_id = "berth_alpha"
    node.position_m = port_s.position_m
    node.velocity_mps = port_s.velocity_mps
    world.sync_ship_actors_from_nodes([ship_id])


class TestPu34StationHangarAndRefinery(unittest.TestCase):
    def test_01_hangar_transfers_conserved_refinery_offline_completion_and_sqlite_survival(self) -> None:
        # 1. Exact mass conservation audit on every player refinery recipe (0.0 kg imbalance)
        audit = audit_player_refinery_recipes()
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(len(PLAYER_REFINERY_RECIPES), 6)
        for rid, chk in audit["recipes"].items():
            self.assertTrue(chk["ok"], f"{rid}: {chk}")
            self.assertAlmostEqual(float(chk["imbalance_kg"]), 0.0, places=5)

        with tempfile.TemporaryDirectory(prefix="pu34_core_") as td:
            db = Path(td) / "ceres_pu34.db"
            world, _tokens = create_ceres_universe(db, player_ships=2)
            try:
                world.runtime.start()
                # Undocked operations are strictly rejected
                node = world.scheduler.nodes["hesper_01"]
                node.fidelity = "COAST_NUMERIC"
                node.docked_station_id = None
                r_undock = world.transfer_ship_hangar(
                    "hesper_01", action="deposit", commodity_id="water_ice_kg",
                    amount_kg=50.0, principal_id="acc_captain",
                )
                self.assertFalse(r_undock["ok"])
                self.assertEqual(r_undock["reason"], "must_be_docked")

                # 2. Mine 200 kg conserved water_ice_kg from belt asteroid (PU-33 -> PU-34 chain) & redock
                _mine_and_redock_water_ice(world, "hesper_01", amount_kg=200.0)
                self.assertAlmostEqual(float(node.engineering.cargo_mass_kg), 200.0, delta=0.2)

                # 3. Deposit 100 kg water_ice_kg into Personal Station Hangar (with idempotency check)
                r_dep = world.transfer_ship_hangar(
                    "hesper_01", action="deposit", commodity_id="water_ice_kg",
                    amount_kg=100.0, principal_id="acc_captain", command_id="cmd-dep-100",
                )
                self.assertTrue(r_dep["ok"], r_dep)
                self.assertAlmostEqual(r_dep["moved_kg"], 100.0, delta=0.1)
                self.assertAlmostEqual(r_dep["hangar_used_kg"], 100.0, delta=0.1)
                self.assertAlmostEqual(float(node.engineering.cargo_mass_kg), 100.0, delta=0.1)
                self.assertIn(r_dep["receipt_id"], world.trade.custody_receipts)
                self.assertEqual(world.trade.custody_receipts[r_dep["receipt_id"]]["kind"], "HANGAR_DEPOSIT")

                # Idempotent replay returns same result without double-depositing
                r_dep_replay = world.transfer_ship_hangar(
                    "hesper_01", action="deposit", commodity_id="water_ice_kg",
                    amount_kg=100.0, principal_id="acc_captain", command_id="cmd-dep-100",
                )
                self.assertEqual(r_dep_replay["receipt_id"], r_dep["receipt_id"])
                self.assertAlmostEqual(float(node.engineering.cargo_mass_kg), 100.0, delta=0.1)

                rec1 = world.trade.reconcile_ledger()
                self.assertTrue(rec1["ok"], rec1)
                self.assertEqual(rec1["phantom_replenishments"], 0)

                # 4. Owner isolation: another ship owned by a different account sees empty hangar at ceres_low_depot
                inv_r = world.auth.create_invitation("acc_admin", target_role="MEMBER")
                world.auth.redeem_invitation(inv_r["invite_code"], account_id="acc_rival", display_name="Rival")
                world.trade.ensure_wallet("wallet_acct_acc_rival", owner_account_id="acc_rival", initial_minor=1_000_000)
                sp_r = world.spawn_player_ship(
                    ship_id="rival_01", hull_id="kestrel_recon", station_id="ceres_low_depot",
                    berth_id="berth_beta", owner_account_id="acc_rival", admin_principal_id="acc_admin",
                )
                self.assertTrue(sp_r["ok"], sp_r)
                hg_rival = world.get_ship_hangar("rival_01", account_id="acc_rival")
                self.assertTrue(hg_rival["ok"])
                self.assertAlmostEqual(hg_rival["used_kg"], 0.0, delta=0.01)

                # 5. Start conserved Refinery Work Order (ice_electrolysis x2: pulls 100 kg hangar + 100 kg ship HOLD!)
                wal_cap_pre = int(world.trade.wallets["wallet_acct_acc_captain"]["balance_minor"])
                wal_st_pre = int(world.trade.wallets["wallet_station_ceres_low_depot"]["balance_minor"])
                stand_pre = int(world.trade.get_account_standing("acc_captain")["ceres_combine"]["points"])

                r_ref = world.start_ship_refinery(
                    "hesper_01", recipe_id="ice_electrolysis", batches=2,
                    principal_id="acc_captain", command_id="cmd-ref-2",
                )
                self.assertTrue(r_ref["ok"], r_ref)
                job = r_ref["job"]
                self.assertEqual(job["status"], "IN_PROGRESS")
                self.assertEqual(job["batches"], 2)
                self.assertAlmostEqual(float(node.engineering.cargo_mass_kg), 0.0, delta=0.1)

                # Zero-sum fee settlement check
                wal_cap_post = int(world.trade.wallets["wallet_acct_acc_captain"]["balance_minor"])
                wal_st_post = int(world.trade.wallets["wallet_station_ceres_low_depot"]["balance_minor"])
                fee_paid = wal_cap_pre - wal_cap_post
                self.assertGreater(fee_paid, 0)
                self.assertEqual(wal_st_post - wal_st_pre, fee_paid)

                # Rival cannot cancel Captain's refinery job!
                r_riv_canc = world.cancel_ship_refinery("rival_01", job_id=job["job_id"], principal_id="acc_rival")
                self.assertFalse(r_riv_canc["ok"])
                self.assertEqual(r_riv_canc["reason"], "forbidden_job_owner")

                # Conservation holds strictly MID-REFINING!
                rec_mid = world.trade.reconcile_ledger()
                self.assertTrue(rec_mid["ok"], rec_mid)
                self.assertEqual(rec_mid["phantom_replenishments"], 0)

                # 6. Test cancel path on a second small batch -> 100% inputs refunded to hangar!
                _mine_and_redock_water_ice(world, "hesper_01", amount_kg=100.0)
                r_pur = world.start_ship_refinery("hesper_01", recipe_id="ice_purification", batches=1, principal_id="acc_captain")
                self.assertTrue(r_pur["ok"], r_pur)
                r_canc = world.cancel_ship_refinery("hesper_01", job_id=r_pur["job"]["job_id"], principal_id="acc_captain")
                self.assertTrue(r_canc["ok"], r_canc)
                self.assertEqual(r_canc["status"], "CANCELLED")
                self.assertAlmostEqual(r_canc["hangar_used_kg"], 100.0, delta=0.1)
                self.assertTrue(world.trade.reconcile_ledger()["ok"])

                # 7. Persist mid-refining job, close SQLite, reopen!
                world.persist(clean_shutdown=True, create_checkpoint=True)
            finally:
                world.store.close()

            world2 = open_ceres_universe(db, require_recovery_if_unclean=True)
            try:
                world2.runtime.start()
                hg_reopen = world2.get_ship_hangar("hesper_01", account_id="acc_captain")
                self.assertTrue(hg_reopen["ok"])
                self.assertEqual(hg_reopen["active_job_count"], 1)
                self.assertTrue(world2.trade.reconcile_ledger()["ok"])

                # 8. Advance shared universe clock 245s (> 2 * 120s) -> offline/clock completion!
                world2.advance_by_seconds(245.0)
                hg_done = world2.get_ship_hangar("hesper_01", account_id="acc_captain")
                self.assertEqual(hg_done["active_job_count"], 0)
                by_cid = {it["commodity_id"]: it["mass_kg"] for it in hg_done["items"]}
                # 100 kg cancelled water_ice + 120 kg refined main_fuel + 70 kg refined o2 = 290 kg!
                self.assertAlmostEqual(by_cid.get("main_fuel_kg", 0.0), 120.0, delta=0.1)
                self.assertAlmostEqual(by_cid.get("o2_kg", 0.0), 70.0, delta=0.1)
                self.assertAlmostEqual(by_cid.get("water_ice_kg", 0.0), 100.0, delta=0.1)
                self.assertEqual(
                    int(world2.trade.get_account_standing("acc_captain")["ceres_combine"]["points"]),
                    stand_pre + 2,
                )
                done_job = next(j for j in hg_done["jobs"] if j["job_id"] == job["job_id"])
                self.assertEqual(done_job["status"], "COMPLETED")
                self.assertIn(done_job["receipt_id"], world2.trade.custody_receipts)
                self.assertEqual(world2.trade.custody_receipts[done_job["receipt_id"]]["kind"], "REFINERY_OUTPUT")

                rec_done = world2.trade.reconcile_ledger()
                self.assertTrue(rec_done["ok"], rec_done)
                self.assertEqual(rec_done["phantom_replenishments"], 0)

                # 9. Pump 50 kg self-refined main_fuel_kg straight into ship tank (0 Cr cost!)
                node2 = world2.scheduler.nodes["hesper_01"]
                node2.engineering.main_fuel_kg = max(0.0, float(node2.engineering.main_fuel_cap_kg) - 80.0)
                fuel_pre = float(node2.engineering.main_fuel_kg)
                wal_pre_pump = int(world2.trade.wallets["wallet_acct_acc_captain"]["balance_minor"])
                r_pump = world2.transfer_ship_hangar(
                    "hesper_01", action="pump", commodity_id="main_fuel_kg",
                    amount_kg=50.0, principal_id="acc_captain",
                )
                self.assertTrue(r_pump["ok"], r_pump)
                self.assertAlmostEqual(float(node2.engineering.main_fuel_kg), fuel_pre + 50.0, delta=0.1)
                self.assertEqual(int(world2.trade.wallets["wallet_acct_acc_captain"]["balance_minor"]), wal_pre_pump)

                # Non-pumpable commodity rejected cleanly
                r_bad_pump = world2.transfer_ship_hangar(
                    "hesper_01", action="pump", commodity_id="water_ice_kg",
                    amount_kg=20.0, principal_id="acc_captain",
                )
                self.assertFalse(r_bad_pump["ok"])
                self.assertEqual(r_bad_pump["reason"], "commodity_not_pumpable")

                # 10. Withdraw 40 kg refined o2_kg from Hangar back to docked ship HOLD
                r_wd = world2.transfer_ship_hangar(
                    "hesper_01", action="withdraw", commodity_id="o2_kg",
                    amount_kg=40.0, principal_id="acc_captain",
                )
                self.assertTrue(r_wd["ok"], r_wd)
                self.assertAlmostEqual(float(node2.engineering.cargo_mass_kg), 40.0, delta=0.1)

                rec_final = world2.trade.reconcile_ledger()
                self.assertTrue(rec_final["ok"], rec_final)
                self.assertEqual(rec_final["phantom_replenishments"], 0)
            finally:
                world2.store.close()

    def test_02_gateway_v2_hangar_refinery_endpoints_strict_rbac_and_shipos_parity(self) -> None:
        async def _run() -> None:
            with tempfile.TemporaryDirectory(prefix="pu34_gw_") as td:
                db = Path(td) / "ceres_pu34_gw.db"
                world, tokens = create_ceres_universe(db)
                inv_obs = world.auth.create_invitation("acc_admin", target_role="MEMBER")
                obs = world.auth.redeem_invitation(inv_obs["invite_code"], account_id="acc_obs", display_name="Observer")
                world.auth.grant_ship_role("acc_captain", "hesper_01", "acc_obs", "OBSERVER")

                inv_ops = world.auth.create_invitation("acc_admin", target_role="MEMBER")
                ops_acct = world.auth.redeem_invitation(inv_ops["invite_code"], account_id="acc_ops", display_name="Ops")
                world.auth.grant_ship_role("acc_captain", "hesper_01", "acc_ops", "OPS")

                inv_riv = world.auth.create_invitation("acc_admin", target_role="MEMBER")
                riv = world.auth.redeem_invitation(inv_riv["invite_code"], account_id="acc_riv", display_name="Rival")

                world.runtime.start()
                _mine_and_redock_water_ice(world, "hesper_01", amount_kg=100.0)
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
                crew_tok = tokens["accounts"]["crew"]["token"]
                obs_tok = obs["token"]
                ops_tok = ops_acct["token"]
                riv_tok = riv["token"]
                try:
                    # 1. Server capabilities
                    c_u, udoc = await asyncio.to_thread(_http_json, f"{base}/api/v2/universe", token=cap_tok)
                    self.assertEqual(c_u, 200)
                    caps = udoc.get("server_capabilities") or {}
                    self.assertTrue(str(caps.get("server_build", "")).startswith("pu-"))
                    self.assertTrue(caps.get("pu_station_hangar"))
                    self.assertTrue(caps.get("pu_player_refinery"))

                    # 2. GET /hangar: 200 for OBSERVER, 404 for ungranted rival
                    c_ho, r_ho = await asyncio.to_thread(_http_json, f"{base}/api/v2/ships/hesper_01/hangar", token=obs_tok)
                    self.assertEqual(c_ho, 200, r_ho)
                    self.assertTrue(r_ho["ok"])
                    self.assertEqual(len(r_ho["recipes"]), 6)

                    c_hr, _ = await asyncio.to_thread(_http_json, f"{base}/api/v2/ships/hesper_01/hangar", token=riv_tok)
                    self.assertEqual(c_hr, 404)

                    # 3. Strict 403 RBAC for OBSERVER & OPS-only on transfer, refinery start & cancel
                    for bad_tok in (obs_tok, ops_tok):
                        c1, _ = await asyncio.to_thread(
                            _http_json, f"{base}/api/v2/ships/hesper_01/hangar/transfer",
                            method="POST", token=bad_tok, payload={"action": "deposit", "commodity_id": "water_ice_kg", "amount_kg": 50.0},
                        )
                        self.assertEqual(c1, 403)
                        c2, _ = await asyncio.to_thread(
                            _http_json, f"{base}/api/v2/ships/hesper_01/refinery/start",
                            method="POST", token=bad_tok, payload={"recipe_id": "ice_electrolysis", "batches": 1},
                        )
                        self.assertEqual(c2, 403)
                        c3, _ = await asyncio.to_thread(
                            _http_json, f"{base}/api/v2/ships/hesper_01/refinery/cancel",
                            method="POST", token=bad_tok, payload={"job_id": "ref_fake"},
                        )
                        self.assertEqual(c3, 403)

                    # 4. ENGINEERING crew succeeds on transfer + refinery start + cancel
                    c_dep, r_dep = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/ships/hesper_01/hangar/transfer",
                        method="POST", token=crew_tok, payload={"action": "deposit", "commodity_id": "water_ice_kg", "amount_kg": 100.0},
                    )
                    self.assertEqual(c_dep, 200, r_dep)
                    c_rs, r_rs = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/ships/hesper_01/refinery/start",
                        method="POST", token=crew_tok, payload={"recipe_id": "ice_electrolysis", "batches": 1},
                    )
                    self.assertEqual(c_rs, 200, r_rs)
                    jid = r_rs["job"]["job_id"]
                    c_rc, r_rc = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/ships/hesper_01/refinery/cancel",
                        method="POST", token=cap_tok, payload={"job_id": jid},
                    )
                    self.assertEqual(c_rc, 200, r_rc)

                    # 5. PU ShipOS parity: read-only `hangar` allowed for OBSERVER; mutating commands enforce 403 RBAC
                    c_sh, r_sh = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/ships/hesper_01/shipos",
                        method="POST", token=obs_tok, payload={"line": "hangar"},
                    )
                    self.assertEqual(c_sh, 200, r_sh)
                    self.assertTrue(any("STATION HANGAR" in ln for ln in r_sh.get("lines", [])))

                    for bad_tok in (obs_tok, ops_tok):
                        c_bad, _ = await asyncio.to_thread(
                            _http_json, f"{base}/api/v2/ships/hesper_01/shipos",
                            method="POST", token=bad_tok, payload={"line": "refine ice_electrolysis 1"},
                        )
                        self.assertEqual(c_bad, 403)

                    c_ok, r_ok = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/ships/hesper_01/shipos",
                        method="POST", token=cap_tok, payload={"line": "refine ice_electrolysis 1"},
                    )
                    self.assertEqual(c_ok, 200, r_ok)
                    self.assertTrue(r_ok["ok"])
                    self.assertTrue(world.trade.reconcile_ledger()["ok"])
                finally:
                    await gw.close()
                    world.store.close()

        asyncio.run(_run())

    def test_03_live_web_universe_cdp_hangar_and_refinery_desktop_and_mobile(self) -> None:
        chrome = _find_chrome()
        if not chrome:
            self.skipTest("Headless Chrome/Chromium binary not installed")

        async def _run() -> None:
            with tempfile.TemporaryDirectory(prefix="pu34_cdp_") as td:
                db = Path(td) / "ceres_pu34_cdp.db"
                world, tokens = create_ceres_universe(db)
                world.runtime.start()
                _mine_and_redock_water_ice(world, "hesper_01", amount_kg=100.0)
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

                        # Wait for hangar readout to sync
                        for _ in range(50):
                            res = await cdp("Runtime.evaluate", {
                                "expression": "document.getElementById('puHangarReadout')?.textContent || ''",
                                "returnByValue": True,
                            })
                            if "Ceres Low Depot" in str((res.get("result") or {}).get("value") or ""):
                                break
                            await asyncio.sleep(0.15)

                        # Open #puHangarDetails, deposit 100 kg water_ice_kg, then start ice_electrolysis!
                        await cdp("Runtime.evaluate", {
                            "expression": """
                            (() => {
                              const d = document.getElementById('puHangarDetails');
                              if (d) d.open = true;
                              document.getElementById('puHangarCommoditySelect').value = 'water_ice_kg';
                              document.getElementById('puHangarAmountInput').value = '100';
                              document.getElementById('puHangarDepositBtn')?.click();
                            })()
                            """,
                            "returnByValue": True,
                        })
                        for _ in range(30):
                            if world.trade.hangar_storage.get(("ceres_low_depot", "acc_captain", "water_ice_kg"), 0) == 100_000:
                                break
                            await asyncio.sleep(0.15)
                        self.assertEqual(world.trade.hangar_storage.get(("ceres_low_depot", "acc_captain", "water_ice_kg"), 0), 100_000)

                        await cdp("Runtime.evaluate", {
                            "expression": """
                            (() => {
                              document.getElementById('puRefineryRecipeSelect').value = 'ice_electrolysis';
                              document.getElementById('puRefineryBatchesInput').value = '1';
                              document.getElementById('puRefineryStartBtn')?.click();
                            })()
                            """,
                            "returnByValue": True,
                        })
                        has_prog = False
                        for _ in range(35):
                            res = await cdp("Runtime.evaluate", {
                                "expression": "Boolean(document.querySelector('#puRefineryJobsList progress') && document.querySelector('#puRefineryJobsList button[data-cancel-refinery-job]'))",
                                "returnByValue": True,
                            })
                            if (res.get("result") or {}).get("value"):
                                has_prog = True
                                break
                            await asyncio.sleep(0.15)
                        self.assertTrue(has_prog, "Refinery native <progress> and CANCEL button did not render")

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

                        # Cancel refinery job cleanly via DOM button
                        await cdp("Runtime.evaluate", {
                            "expression": "document.querySelector('#puRefineryJobsList button[data-cancel-refinery-job]')?.click()",
                            "returnByValue": True,
                        })
                        for _ in range(30):
                            if world.trade.hangar_storage.get(("ceres_low_depot", "acc_captain", "water_ice_kg"), 0) == 100_000:
                                break
                            await asyncio.sleep(0.15)
                        self.assertEqual(world.trade.hangar_storage.get(("ceres_low_depot", "acc_captain", "water_ice_kg"), 0), 100_000)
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
