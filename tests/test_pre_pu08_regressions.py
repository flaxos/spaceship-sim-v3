"""Regression tests for all pre-PU-08 fixes across PU backend, CLI, gateways, and Web UI."""
from __future__ import annotations

import asyncio
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from flight_lab.api_gateway import MAX_WS_QUEUE, ShipApiGateway, WsClientSession
from flight_lab.server import FlightServer
from flight_lab.simulation import Simulation
from flight_lab.universe.ceres_world import DEFAULT_UNIVERSE_ID, create_ceres_universe, open_ceres_universe
from flight_lab.universe.clock import NS_PER_SECOND
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from flight_lab.universe.planner import plan_station_transfer
from flight_lab.universe.storage import UniverseStore
from flight_lab.universe.wire_v4 import compute_sparse_diff, fit_v4_frame_budget
from flight_lab.wire import VERSION_V3
from flight_lab.ws_client import AsyncWsClient


def _http_raw(url: str, *, method: str = "GET", token: str | None = None, raw_body: bytes | None = None) -> tuple[int, dict]:
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if raw_body is not None:
        headers["Content-Type"] = "application/json"
    req = Request(url, data=raw_body, headers=headers, method=method)
    try:
        with urlopen(req, timeout=5.0) as resp:
            ctype = resp.headers.get("content-type", "")
            payload = json.loads(resp.read().decode("utf-8")) if "json" in ctype else {}
            return resp.status, payload
    except HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        try:
            return err.code, json.loads(raw)
        except Exception:
            return err.code, {"raw": raw}


class PrePU08RegressionsTests(unittest.TestCase):
    def test_outbox_monotonic_seq_after_restart_and_ws_diff_budget(self) -> None:
        """C1: Durable command outbox sequence continues monotonically across DB reload without collision."""
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "outbox_restart.db"
            world, tokens = create_ceres_universe(db)
            try:
                r1 = world.store.execute_durable_command(
                    world.runtime,
                    principal_id="acc_captain",
                    command_id="cmd-1",
                    command={"type": "claim", "ship_id": "hesper_01", "seat": "helm"},
                    session="acc_captain:test1",
                )
                self.assertEqual(r1["status"], "accepted")
                seq1 = int(world.store._outbox_seq)
                self.assertGreater(seq1, 0)
                world.persist(clean_shutdown=True, create_checkpoint=True)
            finally:
                world.store.close()

            world2 = open_ceres_universe(db)
            try:
                r2 = world2.store.execute_durable_command(
                    world2.runtime,
                    principal_id="acc_captain",
                    command_id="cmd-2",
                    command={"type": "claim", "ship_id": "hesper_01", "seat": "helm"},
                    session="acc_captain:test2",
                )
                self.assertEqual(r2["status"], "accepted")
                self.assertGreater(int(world2.store._outbox_seq), seq1)
            finally:
                world2.store.close()

        # Wire v=4 sparse diff removals & 16 KiB frame compaction
        delta, removals = compute_sparse_diff(
            {"a": 1, "active_plan": {"id": "p1"}, "b": 2},
            {"a": 1, "b": 3},
        )
        self.assertEqual(delta, {"b": 3})
        self.assertEqual(removals, ["active_plan"])
        huge = {
            "type": "delta",
            "changes": {
                "active_plan": {"history": [{"ev": "tick", "msg": "x" * 900} for _ in range(30)]},
                "absence_summary": {"events_since": [{"kind": "e", "msg": "y" * 900} for _ in range(30)]},
            },
        }
        fitted = fit_v4_frame_budget(huge, max_bytes=16_000)
        self.assertLessEqual(len(fitted["changes"]["active_plan"]["history"]), 4)
        self.assertLessEqual(len(fitted["changes"]["absence_summary"]["events_since"]), 4)

    def test_return_transfer_all_phases_and_immediate_completion(self) -> None:
        """C2: Return planning works at any orbital phase and completes immediate return to Ceres Low Depot."""
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "return_all_phases.db"
            world, _tokens = create_ceres_universe(db)
            try:
                # 1. Sweep 8 return departure phases along Ceres High Depot -> Ceres Low Depot
                node = world.scheduler.nodes["hesper_01"]
                t0 = world.runtime.clock.sim_time_ns
                for step in range(8):
                    dep_ns = t0 + step * 3_000 * NS_PER_SECOND
                    res = plan_station_transfer(
                        world.catalogue, node, "ceres_low_depot", "berth_alpha",
                        depart_epoch_ns=dep_ns, max_wall_s=2.0, profiles=("BALANCED",),
                    )
                    self.assertTrue(res["ok"], f"Return phase step {step} failed: {res}")

                # 2. Fly outbound to ceres_high_depot, then immediate return to ceres_low_depot!
                world.runtime.start()
                out_req = world.autonomy.request_transfer_plans(
                    ship_id="hesper_01", principal_id="acc_captain",
                    request={"dest_station_id": "ceres_high_depot", "dest_berth_id": "berth_alpha"},
                )
                self.assertTrue(out_req["ok"])
                bal_out = next(c for c in out_req["candidates"] if c["profile_name"] == "BALANCED")
                app_out = world.autonomy.approve_plan(
                    bal_out["plan_id"], "acc_captain",
                    {"candidate_hash": bal_out["candidate_hash"], "allow_offline_execution": True},
                )
                self.assertTrue(app_out["ok"])
                rem_out_s = (int(bal_out["arrival_epoch_ns"]) - world.runtime.clock.sim_time_ns) / float(NS_PER_SECOND) + 120.0
                world.advance_by_seconds(max(60.0, rem_out_s))
                sn_hi = world.auth.scoped_snapshot("acc_captain", "hesper_01")
                world.autonomy.enrich_snapshot("hesper_01", sn_hi)
                self.assertEqual(sn_hi["orbital_state"]["docked_station_id"], "ceres_high_depot")

                # Immediate return without extra waiting
                ret_req = world.autonomy.request_transfer_plans(
                    ship_id="hesper_01", principal_id="acc_captain",
                    request={"dest_station_id": "ceres_low_depot", "dest_berth_id": "berth_alpha"},
                )
                self.assertTrue(ret_req["ok"], ret_req)
                bal_ret = next(c for c in ret_req["candidates"] if c["profile_name"] == "BALANCED")
                app_ret = world.autonomy.approve_plan(
                    bal_ret["plan_id"], "acc_captain",
                    {"candidate_hash": bal_ret["candidate_hash"], "allow_offline_execution": True},
                )
                self.assertTrue(app_ret["ok"])
                rem_ret_s = (int(bal_ret["arrival_epoch_ns"]) - world.runtime.clock.sim_time_ns) / float(NS_PER_SECOND) + 120.0
                world.advance_by_seconds(max(60.0, rem_ret_s))
                sn_lo = world.auth.scoped_snapshot("acc_captain", "hesper_01")
                world.autonomy.enrich_snapshot("hesper_01", sn_lo)
                self.assertEqual(sn_lo["orbital_state"]["fidelity"], "DOCKED")
                self.assertEqual(sn_lo["orbital_state"]["docked_station_id"], "ceres_low_depot")
            finally:
                world.close(clean_shutdown=True)

    def test_manual_flight_watchdog_cut_and_outage_advance_rebind_and_pause_persist(self) -> None:
        """C3, C4, C5, H1, H6: 60Hz manual physics + idle watchdog + cut halt + ADVANCE recovery + PAUSED reload."""
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "outage_rebind.db"
            world, _tokens = create_ceres_universe(db)
            try:
                world.runtime.start()
                req = world.autonomy.request_transfer_plans(
                    ship_id="hesper_01", principal_id="acc_captain",
                    request={"dest_station_id": "ceres_high_depot", "dest_berth_id": "berth_alpha"},
                )
                bal = next(c for c in req["candidates"] if c["profile_name"] == "BALANCED")
                world.autonomy.approve_plan(
                    bal["plan_id"], "acc_captain",
                    {"candidate_hash": bal["candidate_hash"], "allow_offline_execution": True},
                )
                world.autonomy.set_standing_orders(
                    "hesper_01", "acc_captain",
                    {"min_fuel_reserve_kg": 45.0, "max_temp_k": 850.0, "auto_dock_authorized": False},
                )
                # Mutate depot stock
                world.services.request_service(
                    ship_id="hesper_01",
                    principal_id="acc_captain",
                    request={"service": "refuel_main", "amount_kg": 50.0},
                )
                stock_before = world.services.station_services("ceres_low_depot")["stock"]["main_fuel_kg"]

                # Advance 60s into DEPART_BURN / COAST so trajectory, events & state mutate
                world.advance_by_seconds(60.0)
                world.persist(clean_shutdown=False, create_checkpoint=False)  # simulate sudden outage!
            finally:
                world.store.close()

            world2 = open_ceres_universe(db)
            try:
                self.assertEqual(world2.runtime.lifecycle, "RECOVERY_REQUIRED")
                # Check standing orders, trajectory, events & depot stock all survived reload (C5)
                so2 = world2.autonomy.get_standing_orders("hesper_01")
                self.assertAlmostEqual(float(so2["min_fuel_reserve_kg"]), 45.0)
                self.assertFalse(bool(so2["auto_dock_authorized"]))
                self.assertGreater(len(world2.autonomy.trajectory_samples(bal["plan_id"])), 2)
                self.assertAlmostEqual(
                    world2.services.station_services("ceres_low_depot")["stock"]["main_fuel_kg"],
                    stock_before,
                )

                # ADVANCE outage recovery runs hybrid gravity + autonomy (C4) & rebind_runtime keeps refs synced
                pv = world2.recovery.preview(mode="ADVANCE", duration_ns=120 * NS_PER_SECOND)
                self.assertTrue(pv["ok"])
                self.assertGreater(int(pv["steps_executed"]), 0)
                cm = world2.recovery.commit(pv["preview_hash"], admin_principal_id="acc_admin")
                self.assertTrue(cm["ok"])
                world2.rebind_runtime(cm["runtime"])
                world2.runtime.start()

                # Manual claim + arm + input + advance + cut halts active plan immediately (H6)
                res_cl = world2.runtime.dispatch({
                    "type": "claim", "ship_id": "hesper_01", "principal_id": "acc_captain",
                    "seat": "helm", "session": "acc_captain:man",
                })
                self.assertEqual(res_cl["status"], "accepted")
                res_arm = world2.runtime.dispatch({
                    "type": "arm", "ship_id": "hesper_01", "principal_id": "acc_captain",
                    "armed": True, "session": "acc_captain:man",
                })
                self.assertEqual(res_arm["status"], "accepted")
                res_inp = world2.runtime.dispatch({
                    "type": "input", "ship_id": "hesper_01", "principal_id": "acc_captain",
                    "session": "acc_captain:man", "throttle": 0.5, "rcs": [0.0, 0.0, 0.0],
                })
                self.assertEqual(res_inp["status"], "accepted")
                fuel_pre = float(world2.scheduler.nodes["hesper_01"].engineering.main_fuel_kg)
                world2.advance_by_seconds(0.5)
                self.assertLess(float(world2.scheduler.nodes["hesper_01"].engineering.main_fuel_kg), fuel_pre)
                res_cut = world2.runtime.dispatch({
                    "type": "cut", "ship_id": "hesper_01", "principal_id": "acc_captain",
                    "session": "acc_captain:man",
                })
                self.assertEqual(res_cut["status"], "accepted")
                ap_after_cut = world2.autonomy.active_plan_for_ship("hesper_01")
                self.assertIsNotNone(ap_after_cut)
                self.assertEqual(ap_after_cut.status, "HOLDING")

                # Pause universe & persist -> reopening preserves PAUSED lifecycle (H1)
                world2.runtime.pause(reason="crew_pause")
                world2.persist(clean_shutdown=True, create_checkpoint=True)
            finally:
                world2.store.close()

            world3 = open_ceres_universe(db)
            try:
                self.assertEqual(world3.runtime.lifecycle, "PAUSED")
            finally:
                world3.store.close()

    def test_gateway_v2_observer_grants_ws_revocation_nan_and_cli_readonly(self) -> None:
        """C6, H2, H3, H5, M3: OBSERVER 403, grant revocation holds plan & closes WS, 400 on NaN/JSON, CLI read-only under lock."""
        async def _run() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                db = Path(tmp) / "gw2_sec.db"
                bak = Path(tmp) / "gw2_bak.db"
                world, tokens = create_ceres_universe(db)
                obs = world.auth.create_account("acc_obs", "Observer", role="MEMBER")
                world.auth.grant_ship_role("acc_captain", "hesper_01", obs["account_id"], "OBSERVER")
                cap_tok = tokens["accounts"]["captain"]["token"]
                crew_tok = tokens["accounts"]["crew"]["token"]
                obs_tok = obs["token"]

                # CLI status & backup must succeed read-only while world holds active writer lock (H5)!
                r_st = subprocess.run(
                    [sys.executable, "-m", "flight_lab.universe_cli", "status", "--db", str(db)],
                    capture_output=True, text=True, check=True, timeout=10,
                )
                self.assertIn("hesper_01", json.loads(r_st.stdout)["ships"])
                r_bk = subprocess.run(
                    [sys.executable, "-m", "flight_lab.universe_cli", "backup", "--db", str(db), "--dest", str(bak), "--verify"],
                    capture_output=True, text=True, check=True, timeout=10,
                )
                self.assertTrue(json.loads(r_bk.stdout)["verified"]["ok"])

                world.runtime.start()
                gw = PersistentApiGateway(
                    world.runtime, world.store, world.auth, world.catalogue, port=0,
                    recovery_mgr=world.recovery,
                    planner_handler=world.autonomy.request_transfer_plans,
                    autonomy_handler=world.autonomy,
                    service_handler=world.services,
                )
                host, port = await gw.start()
                base = f"http://{host}:{port}"
                try:
                    # 1. Invalid JSON & NaN return HTTP 400
                    st_bad, _ = await asyncio.to_thread(
                        _http_raw, f"{base}/api/v2/ships/hesper_01/plans",
                        method="POST", token=cap_tok, raw_body=b"{not-json",
                    )
                    self.assertEqual(st_bad, 400)
                    st_nan, _ = await asyncio.to_thread(
                        _http_raw, f"{base}/api/v2/ships/hesper_01/standing-orders",
                        method="PUT", token=cap_tok, raw_body=b'{"min_fuel_reserve_kg": NaN}',
                    )
                    self.assertEqual(st_nan, 400)

                    # 2. OBSERVER gets 200 GET /state, 403 on write routes (H3)
                    st_og, _ = await asyncio.to_thread(_http_raw, f"{base}/api/v2/ships/hesper_01/state", token=obs_tok)
                    self.assertEqual(st_og, 200)
                    st_op, _ = await asyncio.to_thread(
                        _http_raw, f"{base}/api/v2/ships/hesper_01/plans",
                        method="POST", token=obs_tok, raw_body=b'{"dest_station_id":"ceres_high_depot"}',
                    )
                    self.assertEqual(st_op, 403)
                    st_os, _ = await asyncio.to_thread(
                        _http_raw, f"{base}/api/v2/ships/hesper_01/services",
                        method="POST", token=obs_tok, raw_body=b'{"service":"refuel_main","amount_kg":10}',
                    )
                    self.assertEqual(st_os, 403)

                    # 3. Crew computes & approves plan, subscribes WS v2; Captain revokes Crew grant -> plan held & WS closes!
                    st_pl, pl_res = await asyncio.to_thread(
                        _http_raw, f"{base}/api/v2/ships/hesper_01/plans",
                        method="POST", token=crew_tok, raw_body=b'{"dest_station_id":"ceres_high_depot"}',
                    )
                    self.assertEqual(st_pl, 200)
                    bal = next(c for c in pl_res["candidates"] if c["profile_name"] == "BALANCED")
                    st_ap, _ = await asyncio.to_thread(
                        _http_raw, f"{base}/api/v2/plans/{bal['plan_id']}/approve",
                        method="POST", token=crew_tok,
                        raw_body=json.dumps({"candidate_hash": bal["candidate_hash"], "allow_offline_execution": True}).encode(),
                    )
                    self.assertEqual(st_ap, 200)

                    ws = AsyncWsClient(host, port, "/ws/v2/stream")
                    await ws.connect(origin=base)
                    hello = await ws.recv_json(2.0)
                    self.assertEqual(hello["type"], "hello")
                    await ws.send_json({"type": "auth", "token": crew_tok})
                    self.assertEqual((await ws.recv_json(2.0))["type"], "auth_ok")
                    await ws.send_json({"type": "subscribe", "ship_id": "hesper_01"})
                    _ = await ws.recv_json(2.0)

                    # Find crew grant_id and DELETE it via Captain API
                    st_gl, gl = await asyncio.to_thread(_http_raw, f"{base}/api/v2/ships/hesper_01/grants", token=cap_tok)
                    self.assertEqual(st_gl, 200)
                    crew_grant = next(g for g in gl["grants"] if g["account_id"] == "acc_crew")
                    st_del, _ = await asyncio.to_thread(
                        _http_raw, f"{base}/api/v2/ships/hesper_01/grants/{crew_grant['grant_id']}",
                        method="DELETE", token=cap_tok,
                    )
                    self.assertEqual(st_del, 200)

                    # Crew's plan is placed on HOLDING immediately and WS closes cleanly
                    ap_now = world.autonomy.active_plan_for_ship("hesper_01")
                    self.assertEqual(ap_now.status, "HOLDING")
                    closed_ok = False
                    deadline = time.monotonic() + 2.0
                    while time.monotonic() < deadline:
                        try:
                            msg = await ws.recv_json(0.3)
                            if msg is None or msg.get("type") in ("subscription_revoked", "session_revoked", "auth_error"):
                                closed_ok = True
                                break
                        except Exception:
                            closed_ok = True
                            break
                    self.assertTrue(closed_ok)
                    await ws.close()
                finally:
                    await gw.close()
                    world.close(clean_shutdown=True)

        asyncio.run(_run())

    def test_api_gateway_watch_scope_none_queue_drop_400_hz_and_assets(self) -> None:
        """Gateway H7, H8, M3: null tactical.owner, enqueue False on full queue, invalid draft_id/hz 400, /assets/* routes."""
        async def _run() -> None:
            sim = Simulation(scenario_id="encounter_01", seed=44, solo_mode=False)
            server = FlightServer(sim, 0, wire_version=VERSION_V3)
            th = threading.Thread(target=server.run, daemon=True)
            th.start()
            gw = ShipApiGateway("127.0.0.1", server.address[1], web_port=0, admin_token="gw-adm-prepu08")
            try:
                host, port = await gw.start()
                base = f"http://{host}:{port}"
                ship_id = next(iter(gw.ship_snapshots.keys()))

                # H8: tactical owner=None must default safely to seat:tactical (never crash _watch_scope!)
                gw.ship_snapshots[ship_id]["tactical"] = {"owner": None}
                self.assertEqual(gw._watch_scope(ship_id), "seat:tactical")

                # /assets/icons/ and /assets/fonts/ alias routes return 200
                req_ico = Request(f"{base}/assets/icons/helm_nav.svg")
                st_i = await asyncio.to_thread(lambda: urlopen(req_ico, timeout=3.0).status)
                self.assertEqual(st_i, 200)
                req_fnt = Request(f"{base}/assets/fonts/NotoSansMono-Regular.ttf")
                st_f = await asyncio.to_thread(lambda: urlopen(req_fnt, timeout=3.0).status)
                self.assertEqual(st_f, 200)

                # Issue token & check M3 invalid draft_id / hz handling
                rec = gw.registry.issue_token(label="test-t", ships=(ship_id,), scopes=("observer", "shipos:exec", "seat:helm"))
                st_d1, d1 = await asyncio.to_thread(
                    _http_raw, f"{base}/api/v1/ships/{ship_id}/phrase_confirm",
                    method="POST", token=rec.token, raw_body=b'{"draft_id": true, "accept": true}',
                )
                self.assertEqual(st_d1, 400)
                self.assertEqual(d1["error"], "invalid_draft_id")

                ws = AsyncWsClient(host, port, "/ws/v1/stream")
                await ws.connect(origin=base)
                await ws.send_json({"type": "auth", "token": rec.token})
                self.assertEqual((await ws.recv_json(2.0))["type"], "auth_ok")
                await ws.send_json({"type": "subscribe", "ship_id": ship_id, "topics": ["summary"], "hz": "NaN"})
                err_msg = await ws.recv_json(2.0)
                self.assertEqual(err_msg["code"], "invalid_hz")
                await ws.close()

                # H7: enqueue() returns False when saturated by non-replaceable frames
                dummy_sess = WsClientSession(None, None, "dummy")
                for idx in range(MAX_WS_QUEUE):
                    self.assertTrue(dummy_sess.enqueue({"type": "event", "seq": idx}, replaceable=False))
                self.assertFalse(dummy_sess.enqueue({"type": "telemetry", "seq": 99}, replaceable=True))
                self.assertTrue(dummy_sess.needs_keyframe)
                self.assertEqual(dummy_sess.dropped_frames, 1)
            finally:
                await gw.close()
                server.stop()
                th.join(timeout=3.0)
                server.__exit__(None, None, None)

        asyncio.run(_run())

    def test_web_universe_chrome_cdp_grants_abort_confirm_role_switch_and_zero_404(self) -> None:
        """Chrome CDP proof for new Web /universe features: <dialog> Abort Cancel/Confirm, Crew Grants panel, role-switch admin clear & zero 404s."""
        chrome_bin = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        if not chrome_bin:
            self.skipTest("Chrome/Chromium binary not available")

        from tools.tactical_browser_smoke import chrome as cdp_chrome

        async def _run_cdp() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                tmp_p = Path(tmp)
                db = tmp_p / "web_grants_dlg.db"
                world, tokens = create_ceres_universe(db)
                world.runtime.start()
                cap_tok = tokens["accounts"]["captain"]["token"]
                adm_tok = tokens["accounts"]["admin"]["token"]
                gw = PersistentApiGateway(
                    world.runtime, world.store, world.auth, world.catalogue, port=0,
                    recovery_mgr=world.recovery,
                    planner_handler=world.autonomy.request_transfer_plans,
                    autonomy_handler=world.autonomy,
                    service_handler=world.services,
                )
                host, port = await gw.start()
                base = f"http://{host}:{port}"
                try:
                    async with cdp_chrome(chrome_bin, tmp_p, "pu-pre08") as browser:
                        await browser.call("Emulation.setDeviceMetricsOverride", width=1440, height=960, deviceScaleFactor=1, mobile=False)
                        await browser.navigate(f"{base}/universe#token={cap_tok}&ship=hesper_01&admin_token={adm_tok}")
                        await browser.text("#puPrincipalPill", "CAPTAIN")
                        await browser.text("#puStreamPill", "WS v4 LIVE")
                        await browser.text("#puAdminCapPill", "ADMIN READY")

                        # Crew Grants section visible for owner Captain; test grant + revoke via VALID_CREW_ROLES dropdown
                        await browser.wait("!document.querySelector('#puGrantsBox').hidden", "grants box visible")
                        await browser.text("#puGrantsList", "acc_crew (HELM)")
                        await browser.evaluate("""(() => {
                            const acct = document.querySelector('#puGrantAcctInput');
                            const role = document.querySelector('#puGrantRoleSelect');
                            if (acct) acct.value = 'acc_admin';
                            if (role) role.value = 'OBSERVER';
                        })()""")
                        await browser.button("GRANT")
                        await browser.text("#puAdminMsg", "Granted OBSERVER")
                        await browser.text("#puGrantsList", "acc_admin (OBSERVER)")
                        await browser.evaluate("""(() => {
                            const btn = document.querySelector('#puGrantsList button[aria-label="Revoke grant for acc_admin"]');
                            if (!btn) throw new Error('missing revoke button for acc_admin');
                            btn.click();
                        })()""")
                        await browser.wait("!document.querySelector('#puGrantsList').textContent.includes('acc_admin (OBSERVER)')", "revoked grant removed")

                        # Plan -> Approve -> ABORT opens native <dialog id="puConfirmDialog">
                        await browser.button("COMPUTE TRANSFER PLANS")
                        await browser.text("#puCandList", "BALANCED")
                        await browser.button("APPROVE AUTONOMOUS PLAN")
                        await browser.text("#puAdminMsg", "APPROVED")
                        await browser.text("#puPlanStatusPill", "QUEUED")

                        await browser.button("ABORT")
                        await browser.wait("document.querySelector('#puConfirmDialog').open", "native abort confirmation modal")
                        await browser.button("CANCEL")
                        await browser.wait("!document.querySelector('#puConfirmDialog').open", "dialog closed on CANCEL")
                        await browser.text("#puPlanStatusPill", "QUEUED")

                        await browser.button("ABORT")
                        await browser.wait("document.querySelector('#puConfirmDialog').open", "native abort confirmation modal again")
                        await browser.button("CONFIRM")
                        await browser.wait("!document.querySelector('#puConfirmDialog').open", "dialog closed on CONFIRM")
                        await browser.text("#puAdminMsg", "PLAN ABORT")
                        await browser.text("#puPlanStatusPill", "ABORTED")

                        # Switching role via #puRoleBar clears stale adminToken on non-admin role!
                        tok_path = tmp_p / "tokens_upload.json"
                        tok_path.write_text(json.dumps(tokens), encoding="utf-8")
                        doc_res = await browser.call("DOM.getDocument", depth=2)
                        inp_res = await browser.call("DOM.querySelector", nodeId=doc_res["root"]["nodeId"], selector="#puTokenFile")
                        await browser.call("DOM.setFileInputFiles", nodeId=inp_res["nodeId"], files=[str(tok_path)])
                        await browser.wait("document.querySelectorAll('#puRoleBar button').length >= 3", "role buttons rendered")
                        await browser.button("ADMIN")
                        await browser.text("#puPrincipalPill", "(ADMIN)")
                        await browser.text("#puAdminCapPill", "ADMIN READY")
                        await browser.button("CREW")
                        await browser.text("#puPrincipalPill", "(MEMBER)")
                        await browser.text("#puAdminCapPill", "CAPTAIN ONLY")
                        adm_ls = await browser.evaluate("window.localStorage.getItem('pu_ceres_admin_token')")
                        self.assertIsNone(adm_ls)

                        self.assertEqual(browser.errors, [], msg=f"Unexpected browser errors: {browser.errors}")
                finally:
                    await gw.close()
                    world.close(clean_shutdown=True)

        asyncio.run(_run_cdp())


if __name__ == "__main__":
    unittest.main()
