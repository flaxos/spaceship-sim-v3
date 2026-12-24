"""End-to-end verification for PU-36: Remote ZeroTier Hosting Hardening, Bounded SQLite Persistence,
Browser Orbital Rendezvous Autopilot & Autonomous Ambient Event Director (ADR-124)."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import unittest
from urllib import error as urlerr
from urllib import request as urlreq

from flight_lab.universe.ceres_world import create_ceres_universe, open_ceres_universe
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from flight_lab.universe.trade import FreightContract, ReservationRecord, TransferJob


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_json(
    url: str,
    *,
    method: str = "GET",
    token: str | None = None,
    body: dict | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict]:
    hdrs = {"Accept": "application/json"}
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    if headers:
        hdrs.update(headers)
    data_b = None
    if body is not None:
        data_b = json.dumps(body).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    req = urlreq.Request(url, data=data_b, headers=hdrs, method=method)
    try:
        with urlreq.urlopen(req, timeout=20.0) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                return int(resp.status), json.loads(raw)
            except Exception:
                return int(resp.status), {"raw": raw}
    except urlerr.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            return int(e.code), json.loads(raw)
        except Exception:
            return int(e.code), {"raw": raw}


class TestPu36RemoteZtRendezvousAndEvents(unittest.TestCase):
    def test_01_bounded_sqlite_compaction_rendezvous_mining_and_ambient_events(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "pu36_core.db"
            world, _tokens = create_ceres_universe(
                db,
                seed=2036,
                catalogue_version="pu-sol-ceres-v1",
                starter_drive="epstein_torch",
                player_ships=2,
            )
            try:
                # 1. Pillar 1: Bounded SQLite Persistence & Conservation-Safe Compaction
                # Inject 160 closed historical NPC contracts + jobs + reservations + 16 checkpoints
                for i in range(160):
                    cid = f"npc_hist_ctr_{i:04d}"
                    world.trade.contracts[cid] = FreightContract(
                        contract_id=cid,
                        title="NPC Historical Haul",
                        source_station_id="ceres_low_depot",
                        dest_station_id="ceres_high_depot",
                        commodity_id="water_ice_kg",
                        quantity_minor=50_000,
                        reward_minor=5_000,
                        deadline_ns=1_000_000_000 * (i + 1),
                        partial_policy="ALL_OR_NOTHING",
                        issuer_wallet_id="wallet_station_ceres_low_depot",
                        assigned_ship_id=f"npc_hauler_{i % 5}",
                        assigned_account_id="npc_logistics",
                        status="COMPLETED",
                    )
                    world.trade.transfer_jobs[f"npc_job_{i:04d}"] = TransferJob(
                        transfer_id=f"npc_job_{i:04d}",
                        ship_id=f"npc_hauler_{i % 5}",
                        station_id="ceres_low_depot",
                        berth_id="berth_alpha",
                        direction="LOAD",
                        commodity_id="water_ice_kg",
                        service_kind=None,
                        target_minor=50_000,
                        moved_minor=50_000,
                        unit_price_minor=10,
                        rate_minor_s=25_000.0,
                        status="COMPLETED",
                        last_epoch_ns=1_000_000_000 * (i + 1),
                    )
                    world.trade.reservations[f"npc_res_{i:04d}"] = ReservationRecord(
                        reservation_id=f"npc_res_{i:04d}",
                        entity_id="ceres_low_depot",
                        commodity_id="water_ice_kg",
                        direction="OUT",
                        quantity_minor=50_000,
                        expires_ns=1_000_000_000 * (i + 1),
                        status="CONSUMED",
                        contract_id=cid,
                    )
                # Also add a completed PLAYER contract that MUST NEVER be pruned!
                world.trade.contracts["pl_keep_ctr_01"] = FreightContract(
                    contract_id="pl_keep_ctr_01",
                    title="Captain Completed Haul",
                    source_station_id="ceres_low_depot",
                    dest_station_id="ceres_high_depot",
                    commodity_id="water_ice_kg",
                    quantity_minor=50_000,
                    reward_minor=10_000,
                    deadline_ns=100,
                    partial_policy="ALL_OR_NOTHING",
                    issuer_wallet_id="wallet_station_ceres_low_depot",
                    assigned_ship_id="hesper_01",
                    assigned_account_id="acc_captain",
                    status="COMPLETED",
                )
                for _ in range(15):
                    world.persist(clean_shutdown=False, create_checkpoint=True)
                ck_cnt = int(world.store.conn.execute("SELECT COUNT(*) FROM checkpoints").fetchone()[0])
                self.assertLessEqual(ck_cnt, 12, f"Checkpoint retention failed: {ck_cnt}")
                self.assertIn("pl_keep_ctr_01", world.trade.contracts)
                self.assertLess(len(world.trade.contracts), 80, "Terminal NPC contracts should have been compacted")
                self.assertLess(len(world.trade.transfer_jobs), 80)
                self.assertTrue(world.trade.reconcile_ledger()["ok"])
                cmp_res = world.store.compact_database(universe_id=world.runtime.universe_id, keep_checkpoints=4, vacuum=True)
                self.assertTrue(cmp_res["ok"])
                self.assertLessEqual(int(world.store.conn.execute("SELECT COUNT(*) FROM checkpoints").fetchone()[0]), 4)

                # 2. Pillar 3: Newtonian Orbital Rendezvous Autopilot (docked -> belt_ceres_ice_01 -> prospect -> mine!)
                world.runtime.start()
                node = world.scheduler.nodes["hesper_01"]
                self.assertEqual(node.fidelity, "DOCKED")
                fuel0 = float(node.engineering.main_fuel_kg)
                rv = world.start_ship_rendezvous(
                    "hesper_01",
                    target_id="belt_ceres_ice_01",
                    principal_id="acc_captain",
                    session="acc_captain:test",
                    auto_undock=True,
                    advance=True,
                )
                self.assertTrue(rv["ok"], rv)
                self.assertTrue(rv.get("reached"), rv)
                self.assertEqual(rv.get("assist_phase"), "ON_STATION")
                self.assertLess(float(node.engineering.main_fuel_kg), fuel0, "Rendezvous MUST burn real fuel (zero teleport!)")
                self.assertLessEqual(float(rv["advance_result"]["range_m"]), 250.0, rv)

                # Immediately prospect & extract water_ice_kg from belt_ceres_ice_01!
                pr = world.prospect_ship_deposit("hesper_01", deposit_id="belt_ceres_ice_01", principal_id="acc_captain", session="acc_captain:test")
                self.assertTrue(pr["ok"], pr)
                self.assertEqual(pr["commodity_id"], "water_ice_kg")
                ex = world.extract_ship_deposit("hesper_01", deposit_id="belt_ceres_ice_01", amount_kg=60.0, principal_id="acc_captain", session="acc_captain:test")
                self.assertTrue(ex["ok"], ex)
                self.assertAlmostEqual(float(ex["extracted_kg"]), 60.0, places=1)
                self.assertTrue(world.trade.reconcile_ledger()["ok"])

                # Strict A21 FoW: cannot rendezvous to an invisible/occluded rival ship!
                world.auth.create_account("acc_rival", "Rival", role="MEMBER")
                world.spawn_player_ship(
                    ship_id="rival_ghost_01",
                    hull_id="lab_courier",
                    station_id="ceres_high_depot",
                    owner_account_id="acc_rival",
                    grant_accounts=[],
                    admin_principal_id="acc_admin",
                )
                # Undock & place rival_ghost_01 antipodal behind Ceres so it is occluded from hesper_01
                rnode = world.scheduler.nodes["rival_ghost_01"]
                rnode.fidelity = "COAST_ANALYTIC"
                rnode.docked_station_id = None
                rnode.docked_berth_id = None
                rnode.position_m = (-float(node.position_m[0]), -float(node.position_m[1]), 0.0)
                world.sync_ship_actors_from_nodes(ship_ids={"rival_ghost_01"})
                bad_rv = world.start_ship_rendezvous(
                    "hesper_01",
                    target_id="rival_ghost_01",
                    principal_id="acc_captain",
                    session="acc_captain:test",
                )
                self.assertFalse(bad_rv["ok"])
                self.assertEqual(bad_rv["reason"], "not_visible")

                # 3. Pillar 4: Autonomous Ambient Event Director + SQLite close/reopen survival
                ev0 = world.get_ambient_events()
                self.assertTrue(ev0["ok"])
                self.assertTrue(ev0["enabled"])
                # Trigger organic DISTRESS_BEACON & free-flight PIRATE_AMBUSH
                c1 = world.configure_ambient_events(trigger_now=True, kind="DISTRESS_BEACON", ship_id="hesper_01", principal_id="acc_captain")
                self.assertTrue(c1["ok"])
                self.assertEqual(c1["triggered_event"]["kind"], "DISTRESS_BEACON")
                c2 = world.configure_ambient_events(trigger_now=True, kind="PIRATE_AMBUSH", ship_id="hesper_01", principal_id="acc_captain")
                self.assertTrue(c2["ok"])
                self.assertEqual(c2["triggered_event"]["kind"], "PIRATE_AMBUSH")
                self.assertTrue(str(c2["triggered_event"]["metadata"].get("raider_id", "")).startswith("npc_raider_ambush_"))
                # Safety: PIRATE_AMBUSH against docked meridian_02 MUST downgrade to safe DISTRESS_BEACON!
                c3 = world.configure_ambient_events(trigger_now=True, kind="PIRATE_AMBUSH", ship_id="meridian_02", principal_id="acc_captain")
                self.assertTrue(c3["ok"])
                self.assertEqual(c3["triggered_event"]["kind"], "DISTRESS_BEACON")
                # Exact conservation preserved across all ambient events!
                self.assertTrue(world.trade.reconcile_ledger()["ok"])
                self.assertEqual(world.trade.reconcile_ledger()["phantom_replenishments"], 0)
                world.close(clean_shutdown=True)
            except Exception:
                world.store.close()
                raise

            # Reopen & verify bounded compaction + ambient events persisted cleanly
            world2 = open_ceres_universe(db, require_recovery_if_unclean=True)
            try:
                self.assertTrue(world2.trade.reconcile_ledger()["ok"])
                self.assertIn("pl_keep_ctr_01", world2.trade.contracts)
                ev2 = world2.get_ambient_events()
                self.assertGreaterEqual(int(ev2["total_triggered"]), 3)
                self.assertGreaterEqual(len(ev2["events"]), 3)
            finally:
                world2.close(clean_shutdown=True)

    def test_02_remote_zerotier_origin_security_gateway_rbac_and_shipos_parity(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "pu36_gw.db"
            world, tokens = create_ceres_universe(
                db,
                seed=2037,
                catalogue_version="pu-sol-ceres-v1",
                starter_drive="epstein_torch",
                player_ships=2,
            )
            world.runtime.start()
            # Add OBSERVER and OPS-only crew accounts for strict RBAC checks
            obs_acc = world.auth.create_account("acc_obs", "Observer", role="MEMBER")
            obs_tok = obs_acc["token"]
            world.auth.grant_ship_role("acc_captain", "hesper_01", "acc_obs", "OBSERVER")
            ops_acc = world.auth.create_account("acc_ops_only", "OpsOnly", role="MEMBER")
            ops_tok = ops_acc["token"]
            world.auth.grant_ship_role("acc_captain", "hesper_01", "acc_ops_only", "OPS")

            cap_tok = tokens["accounts"]["captain"]["token"]
            adm_tok = tokens["accounts"]["admin"]["token"]

            async def _run() -> None:
                port = _free_port()
                gw = PersistentApiGateway(
                    world.runtime,
                    world.store,
                    world.auth,
                    world.catalogue,
                    bind_host="127.0.0.1",
                    port=port,
                    allowed_origins={f"http://192.168.193.11:{port}"},
                    recovery_mgr=world.recovery,
                    planner_handler=world.autonomy.request_transfer_plans,
                    autonomy_handler=world.autonomy,
                    service_handler=world.services,
                    comms_handler=world.comms,
                    logistics_handler=world.logistics,
                    combat_handler=world.combat,
                    director_handler=world.director,
                    advance_milestone_handler=world.advance_to_milestone,
                )
                await gw.start()
                base = f"http://127.0.0.1:{port}"
                try:
                    # 1. Origin allowlist: ZeroTier allowed, third-party evil origin blocked (403 CSWSH guard!)
                    self.assertTrue(gw._origin_allowed(f"http://192.168.193.11:{port}"))
                    self.assertFalse(gw._origin_allowed("https://evil.example"))
                    # Verify real /ws/v2/stream rejects evil Origin with HTTP 403
                    import websockets
                    with self.assertRaises(Exception):
                        async with websockets.connect(
                            f"ws://127.0.0.1:{port}/ws/v2/stream",
                            additional_headers={"Origin": "https://evil.example"},
                        ):
                            pass
                    # Verify real /ws/v2/stream accepts ZeroTier Origin!
                    async with websockets.connect(
                        f"ws://127.0.0.1:{port}/ws/v2/stream",
                        additional_headers={"Origin": f"http://192.168.193.11:{port}"},
                    ) as ws:
                        hello = json.loads(await asyncio.wait_for(ws.recv(), timeout=5.0))
                        self.assertEqual(hello.get("type"), "hello")

                    # 2. Verify /creator route is served directly on PU gateway port (200 HTML!)
                    c_cr, r_cr = await asyncio.to_thread(_http_json, f"{base}/creator")
                    self.assertEqual(c_cr, 200)
                    self.assertIn("html", str(r_cr.get("raw", "")).lower())

                    # 3. Verify capabilities & server_build pu-36
                    c_u, r_u = await asyncio.to_thread(_http_json, f"{base}/api/v2/universe", token=cap_tok)
                    self.assertEqual(c_u, 200)
                    caps = r_u.get("server_capabilities") or {}
                    self.assertTrue(str(caps.get("server_build", "")).startswith("pu-"), caps)
                    self.assertTrue(caps.get("pu_rendezvous_autopilot"))
                    self.assertTrue(caps.get("pu_ambient_events"))
                    self.assertTrue(caps.get("remote_origin_bind"))

                    # 4. Strict RBAC on /api/v2/events & /api/v2/events/config & /api/v2/ships/{id}/rendezvous
                    c_ev_o, r_ev_o = await asyncio.to_thread(_http_json, f"{base}/api/v2/events", token=obs_tok)
                    self.assertEqual(c_ev_o, 200, r_ev_o)
                    c_ec_o, _ = await asyncio.to_thread(_http_json, f"{base}/api/v2/events/config", method="POST", token=obs_tok, body={"trigger_now": True})
                    self.assertEqual(c_ec_o, 403)
                    c_ec_ops, _ = await asyncio.to_thread(_http_json, f"{base}/api/v2/events/config", method="POST", token=ops_tok, body={"trigger_now": True})
                    self.assertEqual(c_ec_ops, 403)
                    c_ec_adm, r_ec_adm = await asyncio.to_thread(_http_json, f"{base}/api/v2/events/config", method="POST", token=adm_tok, body={"cadence_s": 300, "trigger_now": True})
                    self.assertEqual(c_ec_adm, 200, r_ec_adm)
                    self.assertEqual(float(r_ec_adm["cadence_s"]), 300.0)

                    c_rv_o, _ = await asyncio.to_thread(_http_json, f"{base}/api/v2/ships/hesper_01/rendezvous", method="POST", token=obs_tok, body={"target_id": "belt_ceres_ice_01"})
                    self.assertEqual(c_rv_o, 403)
                    c_rv_ops, _ = await asyncio.to_thread(_http_json, f"{base}/api/v2/ships/hesper_01/rendezvous", method="POST", token=ops_tok, body={"target_id": "belt_ceres_ice_01"})
                    self.assertEqual(c_rv_ops, 403)

                    # 5. ShipOS parity (read-only events for OBSERVER; mutating events/rendezvous for CAPTAIN)
                    c_so1, r_so1 = await asyncio.to_thread(_http_json, f"{base}/api/v2/ships/hesper_01/shipos", method="POST", token=obs_tok, body={"line": "events"})
                    self.assertEqual(c_so1, 200, r_so1)
                    self.assertIn("AMBIENT EVENT DIRECTOR", "\n".join(r_so1.get("lines", [])))
                    c_so2, _ = await asyncio.to_thread(_http_json, f"{base}/api/v2/ships/hesper_01/shipos", method="POST", token=obs_tok, body={"line": "rendezvous belt_ceres_ice_01"})
                    self.assertEqual(c_so2, 403)
                    c_so3, r_so3 = await asyncio.to_thread(_http_json, f"{base}/api/v2/ships/hesper_01/shipos", method="POST", token=cap_tok, body={"line": "rendezvous belt_ceres_ice_01 skip"})
                    self.assertEqual(c_so3, 200, r_so3)
                    self.assertIn("RENDEZVOUS ENGAGED", "\n".join(r_so3.get("lines", [])))
                finally:
                    await gw.close()

            try:
                asyncio.run(_run())
            finally:
                world.close(clean_shutdown=True)

    def test_03_live_web_universe_cdp_rendezvous_mining_and_ambient_events_desktop_and_mobile(self) -> None:
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        if not chrome:
            self.skipTest("Chrome/Chromium unavailable")

        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "pu36_cdp.db"
            world, tokens = create_ceres_universe(
                db,
                seed=2038,
                catalogue_version="pu-sol-ceres-v1",
                starter_drive="epstein_torch",
                player_ships=1,
            )
            world.runtime.start()
            cap_tok = tokens["accounts"]["captain"]["token"]

            async def _run() -> None:
                port = _free_port()
                cdp_port = _free_port()
                gw = PersistentApiGateway(
                    world.runtime,
                    world.store,
                    world.auth,
                    world.catalogue,
                    bind_host="127.0.0.1",
                    port=port,
                    recovery_mgr=world.recovery,
                    planner_handler=world.autonomy.request_transfer_plans,
                    autonomy_handler=world.autonomy,
                    service_handler=world.services,
                    comms_handler=world.comms,
                    logistics_handler=world.logistics,
                    combat_handler=world.combat,
                    director_handler=world.director,
                    advance_milestone_handler=world.advance_to_milestone,
                )
                await gw.start()
                prof = Path(td) / "chrome_prof"
                proc = subprocess.Popen(
                    [
                        chrome,
                        "--headless=new",
                        "--disable-gpu",
                        "--no-sandbox",
                        f"--remote-debugging-port={cdp_port}",
                        f"--user-data-dir={prof}",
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
                            st, tabs = await asyncio.to_thread(_http_json, f"http://127.0.0.1:{cdp_port}/json")
                            if st == 200 and isinstance(tabs, list) and tabs:
                                ws_url = tabs[0].get("webSocketDebuggerUrl")
                                if ws_url:
                                    break
                        except Exception:
                            pass
                        await asyncio.sleep(0.15)
                    self.assertTrue(ws_url, "Chrome CDP tab did not open")

                    import websockets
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
                                raw = await asyncio.wait_for(ws.recv(), timeout=15.0)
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

                        # Wait for Belt Mining + Ambient Events widgets to hydrate
                        for _ in range(50):
                            res = await cdp("Runtime.evaluate", {
                                "expression": "(document.getElementById('puMiningTargetSelect')?.options?.length || 0) > 1 && (document.getElementById('puEventsReadout')?.textContent || '').includes('AMBIENT EVENTS')",
                                "returnByValue": True,
                            })
                            if (res.get("result") or {}).get("value") is True:
                                break
                            await asyncio.sleep(0.15)

                        # 1. Full browser-only E2E: DOCKED -> FLY TO ASTEROID -> PROSPECT -> EXTRACT LASER!
                        await cdp("Runtime.evaluate", {
                            "expression": """
                            (() => {
                              const md = document.getElementById('puMiningDetails');
                              if (md) md.open = true;
                              document.getElementById('puMiningTargetSelect').value = 'belt_ceres_ice_01';
                              document.getElementById('puMiningRendezvousBtn')?.click();
                            })()
                            """,
                            "returnByValue": True,
                        })
                        for _ in range(60):
                            nd = world.scheduler.nodes["hesper_01"]
                            if nd.fidelity != "DOCKED" and world.runtime.registry.get("hesper_01").actor.assist.phase == "ON_STATION":
                                break
                            await asyncio.sleep(0.15)
                        self.assertEqual(world.runtime.registry.get("hesper_01").actor.assist.phase, "ON_STATION")

                        await cdp("Runtime.evaluate", {
                            "expression": "document.getElementById('puProspectBtn')?.click()",
                            "returnByValue": True,
                        })
                        for _ in range(30):
                            if "belt_ceres_ice_01" in world.mining.deposits and "acc_captain" in world.mining.deposits["belt_ceres_ice_01"].surveyed_by_accounts:
                                break
                            await asyncio.sleep(0.15)
                        self.assertIn("acc_captain", world.mining.deposits["belt_ceres_ice_01"].surveyed_by_accounts)

                        await cdp("Runtime.evaluate", {
                            "expression": "document.getElementById('puExtractBtn')?.click()",
                            "returnByValue": True,
                        })
                        for _ in range(30):
                            if world.trade._ship_free_hold_minor_by_cid("hesper_01").get("water_ice_kg", 0) > 0:
                                break
                            await asyncio.sleep(0.15)
                        self.assertGreater(world.trade._ship_free_hold_minor_by_cid("hesper_01").get("water_ice_kg", 0), 0)

                        # 2. Trigger an ambient world event from #puEventsDetails
                        await cdp("Runtime.evaluate", {
                            "expression": """
                            (() => {
                              const ed = document.getElementById('puEventsDetails');
                              if (ed) ed.open = true;
                              document.getElementById('puEventsTriggerBtn')?.click();
                            })()
                            """,
                            "returnByValue": True,
                        })
                        for _ in range(30):
                            if world.ambient_events.total_triggered >= 1:
                                break
                            await asyncio.sleep(0.15)
                        self.assertGreaterEqual(world.ambient_events.total_triggered, 1)

                        # 3. Desktop & Mobile overflow <= 2 px and zero JS errors
                        ov_d = await cdp("Runtime.evaluate", {
                            "expression": "({sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth})",
                            "returnByValue": True,
                        })
                        dv = (ov_d.get("result") or {}).get("value") or {}
                        self.assertLessEqual(int(dv.get("sw", 0)), int(dv.get("cw", 0)) + 2, dv)

                        await cdp("Emulation.setDeviceMetricsOverride", {"width": 390, "height": 844, "deviceScaleFactor": 2, "mobile": True})
                        await asyncio.sleep(0.2)
                        ov_m = await cdp("Runtime.evaluate", {
                            "expression": "({sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth})",
                            "returnByValue": True,
                        })
                        mv = (ov_m.get("result") or {}).get("value") or {}
                        self.assertLessEqual(int(mv.get("sw", 0)), int(mv.get("cw", 0)) + 2, mv)
                        self.assertEqual(errors, [], f"Browser errors: {errors}")
                finally:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5.0)
                    except Exception:
                        proc.kill()
                    await gw.close()

            try:
                asyncio.run(_run())
            finally:
                world.close(clean_shutdown=True)


if __name__ == "__main__":
    unittest.main()
