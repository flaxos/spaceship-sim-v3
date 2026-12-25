"""PU-37 verification: Living Sol Sector Crises, Sol Arbitrage Intelligence & Autonomous BELT_MINING Charters (ADR-125)."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from flight_lab.universe.ceres_world import create_ceres_universe, create_sol_universe, open_ceres_universe
from flight_lab.universe.crises import CRISIS_ESCROW_WALLET_ID
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from tests.test_pu30_drydock_and_faction_standing import _cdp_cmd


def _http_json(
    url: str,
    *,
    method: str = "GET",
    body: dict | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict]:
    hdrs = dict(headers or {})
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    req = Request(url, data=data, headers=hdrs, method=method)
    try:
        with urlopen(req, timeout=10.0) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return int(resp.status), json.loads(raw) if raw.strip() else {}
    except HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        try:
            doc = json.loads(raw) if raw.strip() else {}
        except Exception:
            doc = {"raw": raw}
        return int(err.code), doc


class _LiveGwThread:
    def __init__(self, db_path: Path, *, seed: int = 3701) -> None:
        self.db_path = db_path
        self.seed = seed
        self.url = ""
        self.creds: dict = {}
        self.extra: dict = {}
        self.world = None
        self._ready = threading.Event()
        self._stop = threading.Event()
        self._err: BaseException | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        self._ready.wait(timeout=20.0)
        if self._err is not None:
            raise self._err

    def _run(self) -> None:
        try:
            asyncio.run(self._main())
        except BaseException as exc:
            self._err = exc
            self._ready.set()

    async def _main(self) -> None:
        world, creds = create_sol_universe(self.db_path, seed=self.seed, npc_count=0, starter_drive="epstein_torch")
        world.runtime.start()
        self.world = world
        self.creds = creds
        cap_id = creds["accounts"]["captain"]["account_id"]

        inv1 = world.auth.create_invitation("acc_admin", target_role="MEMBER")
        obs = world.auth.redeem_invitation(inv1["invite_code"], account_id="acc_obs_37", display_name="Obs37")
        inv2 = world.auth.create_invitation("acc_admin", target_role="MEMBER")
        ops = world.auth.redeem_invitation(inv2["invite_code"], account_id="acc_ops_37", display_name="Ops37")
        inv3 = world.auth.create_invitation("acc_admin", target_role="MEMBER")
        eng = world.auth.redeem_invitation(inv3["invite_code"], account_id="acc_eng_37", display_name="Eng37")
        world.auth.grant_ship_role(cap_id, "hesper_01", obs["account_id"], "OBSERVER")
        world.auth.grant_ship_role(cap_id, "hesper_01", ops["account_id"], "OPS")
        world.auth.grant_ship_role(cap_id, "hesper_01", eng["account_id"], "ENGINEERING")
        self.extra = {"obs_tok": obs["token"], "ops_tok": ops["token"], "eng_tok": eng["token"]}

        gw = PersistentApiGateway(
            world.runtime,
            world.store,
            world.auth,
            world.catalogue,
            port=0,
            recovery_mgr=world.recovery,
            planner_handler=world.autonomy.request_transfer_plans,
            autonomy_handler=world.autonomy,
            service_handler=world.services,
            comms_handler=world.comms,
            combat_handler=world.combat,
            logistics_handler=world.logistics,
            metrics_handler=world.collect_operational_metrics,
            advance_milestone_handler=world.advance_to_milestone,
            on_admin_spawn_ship=world.spawn_player_ship,
        )
        host, port = await gw.start()
        self.url = f"http://{host}:{port}"
        self._ready.set()
        try:
            while not self._stop.is_set():
                await asyncio.sleep(0.05)
        finally:
            await gw.close()
            world.close(clean_shutdown=True)

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=10.0)


class TestPu37SectorCrisesArbitrageAndMiningCharters(unittest.TestCase):
    def test_01_sector_crises_zero_sum_escrow_conservation_and_belt_mining_charter(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pu37_sim_") as td:
            db = Path(td) / "pu37_sim.db"
            world, _tokens = create_ceres_universe(db, seed=3701, starter_drive="epstein_torch")
            try:
                world.runtime.start()
                self.assertTrue(world.trade.reconcile_ledger()["ok"])
                self.assertEqual(world.trade.reconcile_ledger()["escrow_balance_minor"], 0)

                # 1. Launch STATION_SHORTAGE_CRISIS at ceres_low_depot for water_ice_kg
                cap_wid = world.trade.account_wallet_id("acc_captain")
                bal0 = int(world.trade.wallets[cap_wid]["balance_minor"])
                cr_res = world.trigger_sector_crisis(
                    kind="STATION_SHORTAGE_CRISIS",
                    station_id="ceres_low_depot",
                    commodity_id="water_ice_kg",
                    principal_id="acc_captain",
                )
                self.assertTrue(cr_res["ok"], cr_res)
                cr = cr_res["crisis"]
                self.assertEqual(cr["kind"], "STATION_SHORTAGE_CRISIS")
                self.assertGreater(int(cr["reward_minor"]), 0)
                self.assertEqual(
                    int(world.trade.wallets[CRISIS_ESCROW_WALLET_ID]["balance_minor"]),
                    int(cr["reward_minor"]),
                )
                # Strict zero-sum conservation & contract escrow remains 0
                aud_mid = world.trade.reconcile_ledger()
                self.assertTrue(aud_mid["ok"], aud_mid)
                self.assertEqual(aud_mid["escrow_balance_minor"], 0)
                self.assertEqual(aud_mid["phantom_replenishments"], 0)

                # Persist & reload mid-crisis to prove SQLite survival!
                world.close(clean_shutdown=True)
            except Exception:
                world.store.close()
                raise

            world = open_ceres_universe(db, require_recovery_if_unclean=True)
            try:
                world.runtime.start()
                st_cr = world.get_sector_crises()
                self.assertEqual(st_cr["active_count"], 1)
                self.assertEqual(st_cr["active_crises"][0]["crisis_id"], cr["crisis_id"])

                # Buy 240 kg water_ice_kg at ceres_low_depot & sell it back to fulfill the real crisis delivery!
                b_res = world.trade.execute_trade(
                    ship_id="hesper_01",
                    principal_id="acc_captain",
                    action="buy",
                    commodity_id="water_ice_kg",
                    amount_kg=240.0,
                    immediate=True,
                )
                self.assertTrue(b_res["ok"], b_res)
                s_res = world.trade.execute_trade(
                    ship_id="hesper_01",
                    principal_id="acc_captain",
                    action="sell",
                    commodity_id="water_ice_kg",
                    amount_kg=240.0,
                    immediate=True,
                )
                self.assertTrue(s_res["ok"], s_res)
                # Crisis must now be RESOLVED, escrow emptied cleanly to acc_captain, standing +12 awarded!
                st_cr_done = world.get_sector_crises()
                self.assertEqual(st_cr_done["active_count"], 0, st_cr_done)
                self.assertEqual(st_cr_done["history"][0]["status"], "RESOLVED")
                self.assertEqual(int(world.trade.wallets[CRISIS_ESCROW_WALLET_ID]["balance_minor"]), 0)
                self.assertGreater(int(world.trade.wallets[cap_wid]["balance_minor"]), bal0)
                car_after = world.get_account_career("acc_captain")
                self.assertEqual(int(car_after["stats"]["crises_resolved"]), 1, car_after)
                self.assertGreaterEqual(int(car_after["faction_standing"]["ceres_combine"]["points"]), 12)
                self.assertTrue(world.trade.reconcile_ledger()["ok"])

                # 2. Launch BELT_MINERAL_RUSH -> autonomous BELT_MINING Fleet Charter mines it into Station Hangar!
                rush_r = world.trigger_sector_crisis(
                    kind="BELT_MINERAL_RUSH",
                    body_id="ceres",
                    station_id="ceres_low_depot",
                    commodity_id="water_ice_kg",
                    principal_id="acc_captain",
                )
                self.assertTrue(rush_r["ok"], rush_r)
                rush_dep_id = str(rush_r["crisis"]["target_entity_id"])
                self.assertIn(rush_dep_id, world.mining.deposits)
                self.assertTrue(world.mining.conservation_summary(trade=world.trade)["ok"])

                # Start autonomous BELT_MINING charter on hesper_01 targeting the rush deposit (2 runs)
                node_h = world.scheduler.nodes["hesper_01"]
                fuel_before = float(node_h.engineering.main_fuel_kg)
                ch_r = world.manage_ship_charter(
                    "hesper_01",
                    payload={
                        "action": "start",
                        "mode": "BELT_MINING",
                        "deposit_id": rush_dep_id,
                        "source_station_id": "ceres_low_depot",
                        "amount_kg": 100.0,
                        "max_runs": 2,
                    },
                    principal_id="acc_captain",
                )
                self.assertTrue(ch_r["ok"], ch_r)
                self.assertEqual(ch_r["charter"]["mode"], "BELT_MINING")
                self.assertEqual(ch_r["charter"]["deposit_id"], rush_dep_id)

                # Advance simulation cleanly until both autonomous mining runs complete!
                for _ in range(60):
                    world.advance_by_seconds(300.0)
                    cur_ch = world.get_ship_charter("hesper_01")["charter"]
                    if cur_ch and cur_ch["status"] == "COMPLETED":
                        break

                fin_ch = world.get_ship_charter("hesper_01")["charter"]
                self.assertEqual(fin_ch["status"], "COMPLETED", fin_ch)
                self.assertEqual(fin_ch["runs_completed"], 2, fin_ch)
                self.assertGreaterEqual(float(fin_ch["total_moved_kg"]), 180.0, fin_ch)
                self.assertLess(float(node_h.engineering.main_fuel_kg), fuel_before, "BELT_MINING MUST burn real propellant (zero teleport!)")
                # Verify harvested ore landed in Personal Station Hangar AND resolved BELT_MINERAL_RUSH!
                hgr = world.get_ship_hangar("hesper_01", account_id="acc_captain")
                self.assertGreaterEqual(float(hgr["used_kg"]), 180.0, hgr)
                self.assertTrue(world.mining.conservation_summary(trade=world.trade)["ok"])
                self.assertEqual(world.get_sector_crises()["active_count"], 0)
                self.assertTrue(world.trade.reconcile_ledger()["ok"])

                # 3. Verify PIRATE_BLOCKADE deadline expiry refunds 100% of crisis escrow cleanly!
                blk_r = world.trigger_sector_crisis(kind="PIRATE_BLOCKADE", body_id="ceres", principal_id="acc_captain")
                self.assertTrue(blk_r["ok"], blk_r)
                blk_cr = blk_r["crisis"]
                self.assertGreater(int(world.trade.wallets[CRISIS_ESCROW_WALLET_ID]["balance_minor"]), 0)
                world.crises.active_crises[blk_cr["crisis_id"]].deadline_ns = int(world.runtime.clock.sim_time_ns) + 1_000_000_000
                world.advance_by_seconds(5.0)
                self.assertEqual(world.get_sector_crises()["active_count"], 0)
                self.assertEqual(world.get_sector_crises()["history"][0]["status"], "EXPIRED")
                self.assertEqual(int(world.trade.wallets[CRISIS_ESCROW_WALLET_ID]["balance_minor"]), 0)
                self.assertTrue(world.trade.reconcile_ledger()["ok"])

                # 4. Verify SOL_RESCUE_EXPEDITION settles cleanly via wreck recovery hook
                rsc_r = world.trigger_sector_crisis(kind="SOL_RESCUE_EXPEDITION", body_id="ceres", principal_id="acc_captain")
                self.assertTrue(rsc_r["ok"], rsc_r)
                wid = str(rsc_r["crisis"]["target_entity_id"])
                self.assertIsNotNone(world.runtime.registry.get(wid))
                world.crises.on_wreck_recovered(wid, "acc_captain", int(world.runtime.clock.sim_time_ns))
                self.assertEqual(world.get_sector_crises()["active_count"], 0)
                self.assertEqual(world.get_sector_crises()["history"][0]["status"], "RESOLVED")
                self.assertEqual(int(world.trade.wallets[CRISIS_ESCROW_WALLET_ID]["balance_minor"]), 0)
                self.assertTrue(world.trade.reconcile_ledger()["ok"])

                # 5. Verify BELT_MINING charter immediately yields when human claims Helm!
                ch2 = world.manage_ship_charter(
                    "hesper_01",
                    payload={"action": "start", "mode": "BELT_MINING", "deposit_id": "belt_ceres_ice_01", "max_runs": 3},
                    principal_id="acc_captain",
                )
                self.assertTrue(ch2["ok"], ch2)
                world.runtime.dispatch({"type": "claim", "seat": "helm", "ship_id": "hesper_01", "principal_id": "acc_captain", "session": "acc_captain:human"})
                world.advance_by_seconds(2.0)
                ch2_after = world.get_ship_charter("hesper_01")["charter"]
                self.assertEqual(ch2_after["status"], "PAUSED", ch2_after)
                self.assertEqual(ch2_after["pause_reason"], "human_helm_control", ch2_after)
            finally:
                world.close(clean_shutdown=True)

    def test_02_sol_arbitrage_board_gateway_rbac_and_shipos_parity(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pu37_gw_") as td:
            gw = _LiveGwThread(Path(td) / "pu37_gw.db", seed=3702)
            gw.start()
            try:
                cap_h = {"Authorization": f"Bearer {gw.creds['accounts']['captain']['token']}"}
                adm_h = {"Authorization": f"Bearer {gw.creds['accounts']['admin']['token']}"}
                obs_h = {"Authorization": f"Bearer {gw.extra['obs_tok']}"}
                ops_h = {"Authorization": f"Bearer {gw.extra['ops_tok']}"}
                eng_h = {"Authorization": f"Bearer {gw.extra['eng_tok']}"}

                # 1. Server capabilities
                c_u, udoc = _http_json(f"{gw.url}/api/v2/universe", headers=cap_h)
                self.assertEqual(c_u, 200)
                caps = udoc["server_capabilities"]
                self.assertEqual(caps["server_build"], "pu-37")
                self.assertTrue(caps["pu_sector_crises"])
                self.assertTrue(caps["pu_sol_arbitrage"])
                self.assertTrue(caps["pu_mining_charters"])

                # 2. Read-only GET /api/v2/crises & /api/v2/markets/sol allowed for OBSERVER (strict public-only A21!)
                c_co, dco = _http_json(f"{gw.url}/api/v2/crises", headers=obs_h)
                self.assertEqual(c_co, 200, dco)
                self.assertTrue(dco["ok"])
                c_mo, dmo = _http_json(f"{gw.url}/api/v2/markets/sol", headers=obs_h)
                self.assertEqual(c_mo, 200, dmo)
                self.assertTrue(dmo["ok"])
                self.assertGreaterEqual(int(dmo["stations_scanned"]), 20)
                self.assertGreater(len(dmo["arbitrage_routes"]), 0)
                c_mf, dmf = _http_json(f"{gw.url}/api/v2/markets/sol?commodity_id=water_ice_kg&limit=5", headers=cap_h)
                self.assertEqual(c_mf, 200, dmf)
                for r in dmf["arbitrage_routes"]:
                    self.assertEqual(r["commodity_id"], "water_ice_kg")

                # 3. Strict 403 RBAC on POST /api/v2/crises/trigger for OBSERVER, OPS-only, ENG-only
                for h in (obs_h, ops_h, eng_h):
                    code_d, _ = _http_json(f"{gw.url}/api/v2/crises/trigger", method="POST", body={"kind": "STATION_SHORTAGE_CRISIS"}, headers=h)
                    self.assertEqual(code_d, 403)

                # CAPTAIN & ADMIN succeed 200 OK
                c_tr, dtr = _http_json(f"{gw.url}/api/v2/crises/trigger", method="POST", body={"kind": "STATION_SHORTAGE_CRISIS"}, headers=cap_h)
                self.assertEqual(c_tr, 200, dtr)
                self.assertTrue(dtr["ok"])
                c_ta, dta = _http_json(f"{gw.url}/api/v2/crises/trigger", method="POST", body={"kind": "BELT_MINERAL_RUSH"}, headers=adm_h)
                self.assertEqual(c_ta, 200, dta)

                # 4. ShipOS parity & RBAC
                self.assertEqual(_http_json(f"{gw.url}/api/v2/ships/hesper_01/shipos", method="POST", body={"line": "crises"}, headers=obs_h)[0], 200)
                self.assertEqual(_http_json(f"{gw.url}/api/v2/ships/hesper_01/shipos", method="POST", body={"line": "arbitrage"}, headers=obs_h)[0], 200)
                self.assertEqual(_http_json(f"{gw.url}/api/v2/ships/hesper_01/shipos", method="POST", body={"line": "crisis trigger rescue"}, headers=obs_h)[0], 403)
                self.assertEqual(_http_json(f"{gw.url}/api/v2/ships/hesper_01/shipos", method="POST", body={"line": "charter mine belt_ceres_ice_01"}, headers=ops_h)[0], 403)
                c_sc, dsc = _http_json(f"{gw.url}/api/v2/ships/hesper_01/shipos", method="POST", body={"line": "charter mine belt_ceres_ice_01 ceres_low_depot 2"}, headers=cap_h)
                self.assertEqual(c_sc, 200, dsc)
                self.assertTrue(dsc["ok"], dsc)
            finally:
                gw.stop()

    def test_03_live_web_universe_cdp_crises_arbitrage_and_mining_charter_desktop_and_mobile(self) -> None:
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        self.assertIsNotNone(chrome, "Chrome/Chromium binary required for live CDP UI verification")
        with tempfile.TemporaryDirectory(prefix="pu37_cdp_") as td:
            gw = _LiveGwThread(Path(td) / "pu37_cdp.db", seed=3703)
            gw.start()
            prof_dir = Path(td) / "chrome_prof"
            prof_dir.mkdir(exist_ok=True)
            with socket.socket() as s_tmp:
                s_tmp.bind(("127.0.0.1", 0))
                dbg_port = s_tmp.getsockname()[1]
            proc = subprocess.Popen(
                [
                    chrome,
                    "--headless=new",
                    "--no-sandbox",
                    "--disable-gpu",
                    f"--remote-debugging-port={dbg_port}",
                    f"--user-data-dir={prof_dir}",
                    "--window-size=1440,960",
                    "about:blank",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                ws_url = ""
                for _ in range(50):
                    try:
                        with urlopen(f"http://127.0.0.1:{dbg_port}/json/list", timeout=1.0) as resp:
                            pages = json.loads(resp.read().decode("utf-8"))
                            if pages and pages[0].get("webSocketDebuggerUrl"):
                                ws_url = pages[0]["webSocketDebuggerUrl"]
                                break
                    except Exception:
                        time.sleep(0.1)
                self.assertTrue(ws_url, "Failed to obtain Chrome CDP websocket")
                tok = gw.creds["accounts"]["captain"]["token"]
                _cdp_cmd(ws_url, "Runtime.enable")
                _cdp_cmd(ws_url, "Page.enable")
                _cdp_cmd(ws_url, "Page.navigate", {"url": f"{gw.url}/universe#token={tok}&ship=hesper_01"})
                time.sleep(1.8)

                res_ui = _cdp_cmd(ws_url, "Runtime.evaluate", {
                    "awaitPromise": True,
                    "returnByValue": True,
                    "expression": """(async () => {
                        const errs = [];
                        window.addEventListener('error', (e) => errs.push(String(e.message || e)));
                        window.addEventListener('unhandledrejection', (e) => errs.push(String(e.reason || e)));

                        const crDet = document.getElementById('puCrisesDetails');
                        const arbDet = document.getElementById('puArbitrageDetails');
                        const carDet = document.getElementById('puCareerDetails');
                        if (!crDet || !arbDet || !carDet) return { err: 'missing_pu37_drawers' };
                        crDet.open = true;
                        arbDet.open = true;
                        carDet.open = true;

                        // 1. Launch BELT_MINERAL_RUSH crisis via UI form
                        const kSel = document.getElementById('puCrisisKindSelect');
                        kSel.value = 'BELT_MINERAL_RUSH';
                        document.getElementById('puCrisisTriggerBtn').click();
                        for (let i = 0; i < 30; i++) {
                            await new Promise(r => setTimeout(r, 150));
                            if ((document.getElementById('puCrisisReadout')?.textContent || '').includes('ACTIVE:')) break;
                        }
                        const crisisText = document.getElementById('puCrisisReadout')?.textContent || '';
                        const hasFlySite = (document.getElementById('puCrisesActiveList')?.textContent || '').includes('Mineral Rush');

                        // 2. Refresh & verify responsive Sol Arbitrage Table
                        document.getElementById('puArbRefreshBtn').click();
                        for (let i = 0; i < 20; i++) {
                            await new Promise(r => setTimeout(r, 120));
                            if ((document.getElementById('puArbTableBody')?.querySelectorAll('tr').length || 0) >= 1 &&
                                !(document.getElementById('puArbTableBody')?.textContent || '').includes('Scanning')) break;
                        }
                        const arbRows = document.getElementById('puArbTableBody')?.querySelectorAll('tr').length || 0;
                        const arbFirstBtn = document.getElementById('puArbTableBody')?.querySelector('button');
                        if (arbFirstBtn) arbFirstBtn.click();

                        // 3. Switch Fleet Charter to BELT_MINING & verify deposit picker unhides
                        const mSel = document.getElementById('puCharterModeSelect');
                        mSel.value = 'BELT_MINING';
                        mSel.dispatchEvent(new Event('change'));
                        const depHidden = document.getElementById('puCharterDepositSelect')?.hidden;
                        document.getElementById('puCharterStartBtn').click();
                        for (let i = 0; i < 20; i++) {
                            await new Promise(r => setTimeout(r, 150));
                            if ((document.getElementById('puCharterStatus')?.textContent || '').includes('BELT_MINING')) break;
                        }
                        const charterTxt = document.getElementById('puCharterStatus')?.textContent || '';

                        return {
                            crisisText,
                            hasFlySite,
                            arbRows,
                            depHidden,
                            charterTxt,
                            errs,
                            desktopOverflowPx: Math.max(0, document.documentElement.scrollWidth - window.innerWidth),
                        };
                    })()""",
                })
                val = res_ui.get("result", {}).get("value", {})
                self.assertNotIn("err", val, val)
                self.assertEqual(val.get("errs"), [], val)
                self.assertIn("ACTIVE:", val.get("crisisText", ""), val)
                self.assertTrue(val.get("hasFlySite"), val)
                self.assertGreaterEqual(int(val.get("arbRows", 0)), 1, val)
                self.assertFalse(val.get("depHidden"), val)
                self.assertIn("BELT_MINING", val.get("charterTxt", ""), val)
                self.assertLessEqual(float(val.get("desktopOverflowPx", 99)), 2.0, val)

                # Mobile 390x844 & compact 320x640 @ 145% overflow checks (verifies @container stacked table!)
                for w_px, h_px, fs in ((390, 844, "100%"), (320, 640, "145%")):
                    _cdp_cmd(ws_url, "Emulation.setDeviceMetricsOverride", {
                        "width": w_px, "height": h_px, "deviceScaleFactor": 2, "mobile": True,
                    })
                    _cdp_cmd(ws_url, "Runtime.evaluate", {"expression": f"document.documentElement.style.fontSize = '{fs}';"})
                    time.sleep(0.35)
                    ov = _cdp_cmd(ws_url, "Runtime.evaluate", {
                        "returnByValue": True,
                        "expression": "Math.max(0, document.documentElement.scrollWidth - window.innerWidth)",
                    }).get("result", {}).get("value", 99)
                    self.assertLessEqual(float(ov), 2.0, f"Mobile {w_px}x{h_px}@{fs} overflow: {ov}")
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5.0)
                except Exception:
                    proc.kill()
                gw.stop()


if __name__ == "__main__":
    unittest.main()
