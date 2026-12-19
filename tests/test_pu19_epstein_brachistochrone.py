"""PU-19 Verification Suite: Epstein Inertial Fusion Torch, Brachistochrone Flip-and-Burn,
64x/256x Clock, Event-Bounded Milestone Advance, Drydock Drive Refit & Live Web UX (ADR-093)."""
from __future__ import annotations

import asyncio
import json
import math
from pathlib import Path
import shutil
import tempfile
import unittest

from flight_lab.universe.ceres_world import create_sol_universe, open_ceres_universe
from flight_lab.universe.clock import DEFAULT_ALLOWED_RATES, NS_PER_SECOND
from flight_lab.universe.engineering import ShipEngineeringState, advance_engineering_interval
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from flight_lab.universe.propulsion import (
    DRIVE_REFIT_COST_MINOR,
    G0_MPS2,
    NON_RELATIVISTIC_SPEED_LIMIT_MPS,
    get_propulsion_profile,
    starter_engineering_specs_for_drive,
    tsiolkovsky_dv,
)
from tools.tactical_browser_smoke import chrome as cdp_chrome


def _find_chrome() -> str | None:
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return found
    return None


async def _http_req(
    host: str,
    port: int,
    method: str,
    path: str,
    *,
    token: str | None = None,
    body: dict | None = None,
) -> tuple[int, dict]:
    reader, writer = await asyncio.open_connection(host, port)
    try:
        payload = json.dumps(body).encode("utf-8") if body is not None else b""
        hdrs = [
            f"{method} {path} HTTP/1.1",
            f"Host: {host}:{port}",
            "Connection: close",
        ]
        if token:
            hdrs.append(f"Authorization: Bearer {token}")
        if body is not None:
            hdrs.append("Content-Type: application/json")
            hdrs.append(f"Content-Length: {len(payload)}")
        raw = ("\r\n".join(hdrs) + "\r\n\r\n").encode("latin1") + payload
        writer.write(raw)
        await writer.drain()
        resp = await asyncio.wait_for(reader.read(), timeout=15.0)
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass
    head, _, raw_body = resp.partition(b"\r\n\r\n")
    status_line = head.decode("latin1").split("\r\n", 1)[0]
    code = int(status_line.split(" ")[1])
    data = json.loads(raw_body.decode("utf-8")) if raw_body else {}
    return code, data


class PU19EpsteinBrachistochroneTests(unittest.TestCase):
    def test_epstein_profile_tsiolkovsky_thermal_and_speed_ceiling(self) -> None:
        ep = get_propulsion_profile("epstein_torch")
        self.assertEqual(ep.family, "EPSTEIN_TORCH")
        self.assertEqual(ep.isp_s, 300_000.0)
        self.assertLess(ep.exhaust_velocity_mps, NON_RELATIVISTIC_SPEED_LIMIT_MPS)
        self.assertEqual(ep.max_accel_g, 2.5)

        specs = starter_engineering_specs_for_drive("epstein_torch")
        m0 = specs["dry_mass_kg"] + specs["main_fuel_kg"] + specs["rcs_fuel_kg"] + 80.0
        mf = m0 - specs["main_fuel_kg"]
        dv = tsiolkovsky_dv(m0, mf, ep.isp_s)
        self.assertGreater(dv, 1_400_000.0)
        self.assertLess(dv, 1_650_000.0)

        # Thermal check: 0.3G & 1.0G steady burns stay well below t_warn_k=780K; 2.5G sprint enters warning zone!
        eng_03 = ShipEngineeringState(**specs)
        advance_engineering_interval(eng_03, 3600.0, requested_thrust_n=m0 * 0.3 * G0_MPS2, profile=ep)
        self.assertLess(eng_03.temp_k, 560.0)
        self.assertFalse(eng_03.thermal_tripped)

        eng_10 = ShipEngineeringState(**specs)
        advance_engineering_interval(eng_10, 3600.0, requested_thrust_n=m0 * 1.0 * G0_MPS2, profile=ep)
        self.assertLess(eng_10.temp_k, eng_10.t_warn_k - 80.0)
        self.assertFalse(eng_10.thermal_tripped)

        eng_25 = ShipEngineeringState(**specs)
        advance_engineering_interval(eng_25, 3600.0, requested_thrust_n=m0 * 2.5 * G0_MPS2, profile=ep)
        self.assertGreater(eng_25.temp_k, eng_25.t_warn_k)

    def test_ceres_local_brachistochrone_e2e_crash_recovery_and_manual_cut(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_cont = Path(td) / "cont.db"
            db_rec = Path(td) / "rec.db"
            db_cut = Path(td) / "cut.db"

            # 1. Continuous Ceres Low -> High 0.3G Brachistochrone E2E dock
            w1, _ = create_sol_universe(db_cont, npc_count=0, starter_drive="epstein_torch")
            w1.runtime.start()
            res1 = w1.autonomy.request_transfer_plans(
                ship_id="hesper_01", principal_id="acc_captain", request={"dest_station_id": "ceres_high_depot"}
            )
            self.assertTrue(res1["ok"], res1)
            cands = res1["candidates"]
            self.assertGreaterEqual(len(cands), 4)
            bal = next(c for c in cands if c["profile_name"] == "BALANCED")
            self.assertEqual(bal["transfer_kind"], "BRACHISTOCHRONE")
            self.assertAlmostEqual(bal["accel_g"], 0.3, places=2)
            self.assertIsNotNone(bal.get("flip_epoch_ns"))
            self.assertIsNotNone(bal.get("flip_point_m"))
            self.assertTrue(w1.autonomy.approve_plan(bal["plan_id"], "acc_captain", {"candidate_hash": bal["candidate_hash"]})["ok"])

            flip_count = 0
            for _ in range(45):
                mp = w1.autonomy.plans[bal["plan_id"]]
                if mp.status in ("COMPLETED", "FAILED", "HOLDING"):
                    break
                out = w1.advance_by_seconds(60.0)
                flip_count += sum(1 for e in out.get("events", []) if e.get("kind") == "flip_burn_started")
            n1 = w1.scheduler.nodes["hesper_01"]
            self.assertEqual(w1.autonomy.plans[bal["plan_id"]].status, "COMPLETED")
            self.assertEqual(n1.docked_station_id, "ceres_high_depot")
            self.assertEqual(flip_count, 1)
            fuel_cont = n1.engineering.main_fuel_kg
            w1.close(clean_shutdown=True)

            # 2. Crash-and-reopen mid-braking parity
            w2, _ = create_sol_universe(db_rec, npc_count=0, starter_drive="epstein_torch")
            w2.runtime.start()
            res2 = w2.autonomy.request_transfer_plans(
                ship_id="hesper_01", principal_id="acc_captain", request={"dest_station_id": "ceres_high_depot"}
            )
            bal2 = next(c for c in res2["candidates"] if c["profile_name"] == "BALANCED")
            self.assertTrue(w2.autonomy.approve_plan(bal2["plan_id"], "acc_captain", {"candidate_hash": bal2["candidate_hash"]})["ok"])
            # Advance past flip into braking phase, then clean persist + reopen
            w2.advance_by_seconds(480.0)
            w2.close(clean_shutdown=True)

            w2b = open_ceres_universe(db_rec, require_recovery_if_unclean=False)
            w2b.runtime.start()
            mp2 = w2b.autonomy.plans[bal2["plan_id"]]
            self.assertEqual(mp2.candidate.transfer_kind, "BRACHISTOCHRONE")
            self.assertIsNotNone(mp2.candidate.flip_epoch_ns)
            for _ in range(40):
                if mp2.status in ("COMPLETED", "FAILED", "HOLDING"):
                    break
                w2b.advance_by_seconds(60.0)
            n2 = w2b.scheduler.nodes["hesper_01"]
            self.assertEqual(mp2.status, "COMPLETED")
            self.assertEqual(n2.docked_station_id, "ceres_high_depot")
            self.assertAlmostEqual(n2.engineering.main_fuel_kg, fuel_cont, delta=1.0)
            w2b.close(clean_shutdown=True)

            # 3. Manual hard_cut() mid-braking halts autopilot cleanly
            w3, _ = create_sol_universe(db_cut, npc_count=0, starter_drive="epstein_torch")
            w3.runtime.start()
            res3 = w3.autonomy.request_transfer_plans(
                ship_id="hesper_01", principal_id="acc_captain", request={"dest_station_id": "ceres_high_depot"}
            )
            bal3 = next(c for c in res3["candidates"] if c["profile_name"] == "BALANCED")
            w3.autonomy.approve_plan(bal3["plan_id"], "acc_captain", {"candidate_hash": bal3["candidate_hash"]})
            w3.advance_by_seconds(480.0)
            w3.runtime.dispatch({"type": "claim", "principal_id": "acc_captain", "ship_id": "hesper_01", "seat": "helm", "session": "acc_captain:test"})
            cut_ack = w3.runtime.dispatch({"type": "cut", "principal_id": "acc_captain", "ship_id": "hesper_01", "session": "acc_captain:test"})
            self.assertEqual(cut_ack["status"], "accepted")
            self.assertEqual(w3.autonomy.plans[bal3["plan_id"]].status, "HOLDING")
            w3.close(clean_shutdown=True)

    def test_interplanetary_brachistochrone_earth_mars_and_pluto_fuel_limit(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            for dest_st, expected_body, max_days in [
                ("earth_leo_gateway", "earth", 11.0),
                ("mars_ares_hub", "mars", 18.0),
            ]:
                w, _ = create_sol_universe(Path(td) / f"{expected_body}.db", npc_count=0, starter_drive="epstein_torch")
                w.runtime.start()
                res = w.autonomy.request_transfer_plans(
                    ship_id="hesper_01", principal_id="acc_captain", request={"dest_station_id": dest_st}
                )
                self.assertTrue(res["ok"], f"{dest_st} failed: {res}")
                pick = next(c for c in res["candidates"] if c["profile_name"] == "BALANCED")
                self.assertEqual(pick["transfer_kind"], "BRACHISTOCHRONE")
                self.assertTrue(w.autonomy.approve_plan(pick["plan_id"], "acc_captain", {"candidate_hash": pick["candidate_hash"]})["ok"])
                flip_seen = False
                for _ in range(int(max_days * 24) + 24):
                    mp = w.autonomy.plans[pick["plan_id"]]
                    if mp.status in ("COMPLETED", "FAILED", "HOLDING"):
                        break
                    out = w.advance_by_seconds(3600.0)
                    if any(e.get("kind") == "flip_burn_started" for e in out.get("events", [])):
                        flip_seen = True
                n = w.scheduler.nodes["hesper_01"]
                mp = w.autonomy.plans[pick["plan_id"]]
                self.assertEqual(mp.status, "COMPLETED", f"{dest_st}: {mp.progress.suspended_reason}")
                self.assertEqual(n.docked_station_id, dest_st)
                self.assertEqual(n.primary_body_id, expected_body)
                self.assertTrue(flip_seen)
                self.assertLess(n.epoch_ns / 1e9 / 86400.0, max_days)
                self.assertGreater(n.engineering.main_fuel_kg, 400.0)
                w.close(clean_shutdown=True)

            # Outer frontier Pluto (~27.6 AU): exceeds single-tank Brachistochrone budget -> INSUFFICIENT_RESOURCES!
            wp, _ = create_sol_universe(Path(td) / "pluto.db", npc_count=0, starter_drive="epstein_torch")
            wp.runtime.start()
            res_p = wp.autonomy.request_transfer_plans(
                ship_id="hesper_01",
                principal_id="acc_captain",
                request={"dest_station_id": "pluto_styx_relay", "trajectory_mode": "brachistochrone"},
            )
            self.assertFalse(res_p["ok"])
            self.assertEqual(res_p["reason"], "INSUFFICIENT_RESOURCES")
            wp.close(clean_shutdown=True)

    def test_clock_64x_256x_auto_stepdown_and_advance_to_milestone_safety(self) -> None:
        self.assertIn((64, 1), DEFAULT_ALLOWED_RATES)
        self.assertIn((256, 1), DEFAULT_ALLOWED_RATES)

        async def _run() -> None:
            with tempfile.TemporaryDirectory() as td:
                w, tokens = create_sol_universe(Path(td) / "ms.db", npc_count=3, starter_drive="epstein_torch")
                w.runtime.start()
                inv_obs = w.auth.create_invitation("acc_admin", target_role="MEMBER")
                obs = w.auth.redeem_invitation(inv_obs["invite_code"], account_id="acc_obs", display_name="Observer")
                w.auth.grant_ship_role("acc_captain", "hesper_01", "acc_obs", "OBSERVER")

                gw = PersistentApiGateway(
                    w.runtime,
                    w.store,
                    w.auth,
                    w.catalogue,
                    bind_host="127.0.0.1",
                    port=0,
                    recovery_mgr=w.recovery,
                    planner_handler=w.autonomy.request_transfer_plans,
                    autonomy_handler=w.autonomy,
                    service_handler=w.services,
                    comms_handler=w.comms,
                    logistics_handler=w.logistics,
                    metrics_handler=w.collect_operational_metrics,
                    advance_milestone_handler=w.advance_to_milestone,
                )
                host, port = await gw.start()
                try:
                    cap_tok = tokens["accounts"]["captain"]["token"]
                    adm_tok = tokens["accounts"]["admin"]["token"]
                    obs_tok = obs["token"]

                    # 1. Admin sets 64x & 256x; non-admin denied 403
                    c_forb, _ = await _http_req(host, port, "POST", "/api/v2/admin/clock", token=cap_tok, body={"action": "resume", "rate_num": 64, "rate_den": 1})
                    self.assertEqual(c_forb, 403)
                    c_64, d_64 = await _http_req(host, port, "POST", "/api/v2/admin/clock", token=adm_tok, body={"action": "resume", "rate_num": 64, "rate_den": 1})
                    self.assertEqual(c_64, 200, d_64)
                    self.assertEqual(w.runtime.clock.rate_num, 64)
                    c_256, d_256 = await _http_req(host, port, "POST", "/api/v2/admin/clock", token=adm_tok, body={"action": "resume", "rate_num": 256, "rate_den": 1})
                    self.assertEqual(c_256, 200, d_256)
                    self.assertEqual(w.runtime.clock.rate_num, 256)

                    # 2. Plan & approve Ceres Low -> High 0.3G Brachistochrone
                    c_pl, d_pl = await _http_req(host, port, "POST", "/api/v2/ships/hesper_01/plans", token=cap_tok, body={"dest_station_id": "ceres_high_depot"})
                    self.assertEqual(c_pl, 200, d_pl)
                    bal = next(c for c in d_pl["candidates"] if c["profile_name"] == "BALANCED")
                    c_app, _ = await _http_req(
                        host, port, "POST", f"/api/v2/plans/{bal['plan_id']}/approve", token=cap_tok,
                        body={"candidate_hash": bal["candidate_hash"]},
                    )
                    self.assertEqual(c_app, 200)

                    # 3. OBSERVER -> 403 on advance-to-milestone
                    c_obs, _ = await _http_req(
                        host, port, "POST", "/api/v2/ships/hesper_01/plans/advance-to-milestone", token=obs_tok,
                        body={"milestone": "NEXT_FLIP"},
                    )
                    self.assertEqual(c_obs, 403)

                    # 4. Armed manual helm blocks skip with 409 other_player_active!
                    w.runtime.dispatch({"type": "claim", "principal_id": "acc_captain", "ship_id": "hesper_01", "seat": "helm", "session": "acc_captain:live"})
                    w.runtime.dispatch({"type": "arm", "principal_id": "acc_captain", "ship_id": "hesper_01", "session": "acc_captain:live"})
                    c_409, d_409 = await _http_req(
                        host, port, "POST", "/api/v2/ships/hesper_01/plans/advance-to-milestone", token=cap_tok,
                        body={"milestone": "NEXT_FLIP"},
                    )
                    self.assertEqual(c_409, 409, d_409)
                    self.assertEqual(d_409["reason"], "other_player_active")
                    w.runtime.dispatch({"type": "release", "principal_id": "acc_captain", "ship_id": "hesper_01", "seat": "helm", "session": "acc_captain:live"})

                    # 5. Advance to NEXT_FLIP succeeds deterministically, advances NPCs too & steps clock back to 1x!
                    c_64b, _ = await _http_req(host, port, "POST", "/api/v2/admin/clock", token=adm_tok, body={"action": "resume", "rate_num": 64, "rate_den": 1})
                    self.assertEqual(c_64b, 200)
                    npc_ids = [sid for sid in w.scheduler.nodes if sid.startswith("npc_")]
                    self.assertGreaterEqual(len(npc_ids), 1)
                    c_fl, d_fl = await _http_req(
                        host, port, "POST", "/api/v2/ships/hesper_01/plans/advance-to-milestone", token=cap_tok,
                        body={"milestone": "NEXT_FLIP"},
                    )
                    self.assertEqual(c_fl, 200, d_fl)
                    self.assertTrue(d_fl["reached"], d_fl)
                    self.assertGreater(d_fl["sim_advanced_s"], 60.0)
                    self.assertEqual(w.runtime.clock.rate_num, 1)
                    # Confirm NPCs advanced in lockstep to the exact same epoch (ZERO teleportation!)
                    for nid in npc_ids:
                        self.assertEqual(int(w.scheduler.nodes[nid].epoch_ns), int(w.runtime.clock.sim_time_ns))

                    # 6. Early safety stop: inject scheduled thermal_spike 45s ahead -> APPROACH_25KM halts early!
                    w.runtime.schedule_event(
                        "ev_thermal_spike_test",
                        int(w.runtime.clock.sim_time_ns) + 45 * NS_PER_SECOND,
                        "thermal_spike",
                        priority=0,
                        entity_id="hesper_01",
                        payload={"delta_k": 700.0},
                    )
                    c_er, d_er = await _http_req(
                        host, port, "POST", "/api/v2/ships/hesper_01/plans/advance-to-milestone", token=cap_tok,
                        body={"milestone": "APPROACH_25KM"},
                    )
                    self.assertEqual(c_er, 200, d_er)
                    self.assertTrue(d_er["stopped_early"], d_er)
                    self.assertIn("thermal", str(d_er["stop_reason"]))
                finally:
                    await gw.close()
                    w.close(clean_shutdown=True)

        asyncio.run(_run())

    def test_drydock_refit_drive_zero_sum_and_boss_mode_wipe_with_drive(self) -> None:
        async def _run() -> None:
            with tempfile.TemporaryDirectory() as td:
                db_path = Path(td) / "refit.db"
                w, tokens = create_sol_universe(db_path, npc_count=0, starter_drive="ceres_courier_ntr")
                w.runtime.start()
                gw: PersistentApiGateway | None = None

                def _on_wipe(**kw):
                    res = w.wipe_and_reinitialize(**kw)
                    if gw is not None and res.get("ok"):
                        gw.runtime = w.runtime
                        gw.catalogue = w.catalogue
                        gw.auth = w.auth
                        gw.recovery_mgr = w.recovery
                        gw.planner_handler = w.autonomy.request_transfer_plans
                        gw.autonomy_handler = w.autonomy
                        gw.service_handler = w.services
                    return res

                gw = PersistentApiGateway(
                    w.runtime,
                    w.store,
                    w.auth,
                    w.catalogue,
                    bind_host="127.0.0.1",
                    port=0,
                    recovery_mgr=w.recovery,
                    planner_handler=w.autonomy.request_transfer_plans,
                    autonomy_handler=w.autonomy,
                    service_handler=w.services,
                    on_admin_wipe=_on_wipe,
                )
                host, port = await gw.start()
                try:
                    cap_tok = tokens["accounts"]["captain"]["token"]
                    adm_tok = tokens["accounts"]["admin"]["token"]
                    w_before = int(w.trade.wallets["wallet_acct_acc_captain"]["balance_minor"])
                    fuel_before = float(w.scheduler.nodes["hesper_01"].engineering.main_fuel_kg)

                    # Docked refit_drive from NTR -> Epstein Torch (250 Cr zero-sum, no phantom fuel!)
                    c_rf, d_rf = await _http_req(
                        host, port, "POST", "/api/v2/ships/hesper_01/services", token=cap_tok,
                        body={"service": "refit_drive", "drive_profile": "epstein_torch", "command_id": "refit-1"},
                    )
                    self.assertEqual(c_rf, 200, d_rf)
                    self.assertTrue(d_rf["ok"])
                    self.assertEqual(d_rf["drive_profile"], "epstein_torch")
                    self.assertEqual(d_rf["cost_minor"], DRIVE_REFIT_COST_MINOR)
                    self.assertEqual(int(w.trade.wallets["wallet_acct_acc_captain"]["balance_minor"]), w_before - DRIVE_REFIT_COST_MINOR)
                    self.assertTrue(w.trade.reconcile_ledger()["ok"])
                    self.assertAlmostEqual(w.scheduler.nodes["hesper_01"].engineering.main_fuel_kg, fuel_before, places=3)
                    self.assertEqual(w.scheduler.nodes["hesper_01"].engineering.main_fuel_cap_kg, 2_800.0)
                    self.assertEqual(w.runtime.registry.get("hesper_01").drive_profile, "epstein_torch")

                    # Idempotent replay does NOT double charge!
                    c_rf2, d_rf2 = await _http_req(
                        host, port, "POST", "/api/v2/ships/hesper_01/services", token=cap_tok,
                        body={"service": "refit_drive", "drive_profile": "epstein_torch", "command_id": "refit-1"},
                    )
                    self.assertEqual(c_rf2, 200)
                    self.assertEqual(int(w.trade.wallets["wallet_acct_acc_captain"]["balance_minor"]), w_before - DRIVE_REFIT_COST_MINOR)

                    # Undocked refit must be rejected
                    w.scheduler.undock_ship("hesper_01", int(w.runtime.clock.sim_time_ns))
                    c_und, d_und = await _http_req(
                        host, port, "POST", "/api/v2/ships/hesper_01/services", token=cap_tok,
                        body={"service": "refit_drive", "drive_profile": "fusion_torch", "command_id": "refit-2"},
                    )
                    self.assertEqual(c_und, 400, d_und)
                    self.assertEqual(d_und["reason"], "must_be_docked")

                    # Boss-mode Wipe with explicit drive_profile=epstein_torch respawns full 2800kg tank docked!
                    c_wp, d_wp = await _http_req(
                        host, port, "POST", "/api/v2/admin/wipe", token=adm_tok,
                        body={"confirm": "WIPE_UNIVERSE", "catalogue": "sol", "npc_count": 0, "drive_profile": "epstein_torch"},
                    )
                    self.assertEqual(c_wp, 200, d_wp)
                    self.assertEqual(d_wp["drive_profile"], "epstein_torch")
                    self.assertEqual(w.scheduler.nodes["hesper_01"].profile.profile_id, "epstein_torch")
                    self.assertEqual(w.scheduler.nodes["hesper_01"].engineering.main_fuel_kg, 2_800.0)
                    self.assertEqual(w.scheduler.nodes["hesper_01"].fidelity, "DOCKED")
                finally:
                    await gw.close()
                    w.close(clean_shutdown=True)

                # Confirm persistence across SQLite reopen!
                w_re = open_ceres_universe(db_path, require_recovery_if_unclean=False)
                try:
                    self.assertEqual(w_re.scheduler.nodes["hesper_01"].profile.profile_id, "epstein_torch")
                    self.assertEqual(w_re.scheduler.nodes["hesper_01"].engineering.main_fuel_cap_kg, 2_800.0)
                finally:
                    w_re.close(clean_shutdown=True)

        asyncio.run(_run())

    def test_web_universe_chrome_flip_marker_64x_256x_skip_and_refit(self) -> None:
        chrome_bin = _find_chrome()
        if not chrome_bin:
            self.skipTest("Chrome/Chromium not installed")

        async def _run() -> None:
            with tempfile.TemporaryDirectory() as td:
                w, tokens = create_sol_universe(Path(td) / "web_pu19.db", npc_count=2, starter_drive="ceres_courier_ntr")
                w.runtime.start()
                gw = PersistentApiGateway(
                    w.runtime,
                    w.store,
                    w.auth,
                    w.catalogue,
                    bind_host="127.0.0.1",
                    port=0,
                    recovery_mgr=w.recovery,
                    planner_handler=w.autonomy.request_transfer_plans,
                    autonomy_handler=w.autonomy,
                    service_handler=w.services,
                    comms_handler=w.comms,
                    logistics_handler=w.logistics,
                    metrics_handler=w.collect_operational_metrics,
                    advance_milestone_handler=w.advance_to_milestone,
                    on_admin_wipe=w.wipe_and_reinitialize,
                )
                host, port = await gw.start()
                cap_tok = tokens["accounts"]["captain"]["token"]
                adm_tok = tokens["accounts"]["admin"]["token"]
                url = f"http://{host}:{port}/universe#token={cap_tok}&admin_token={adm_tok}&ship=hesper_01"
                try:
                    async with cdp_chrome(chrome_bin, Path(td), "pu19-web") as browser:
                        await browser.call("Emulation.setDeviceMetricsOverride", width=1440, height=960, deviceScaleFactor=1, mobile=False)
                        await browser.navigate(url)
                        await browser.wait("document.getElementById('puRefitDriveBtn') && !document.getElementById('puRefitDriveBtn').disabled", "docked refit ready", timeout=12.0)

                        # 1. Refit docked ship from NTR -> Epstein Torch via Web UI!
                        await browser.evaluate("""(() => {
                            const sel = document.getElementById('puDriveRefitSelect');
                            sel.value = 'epstein_torch';
                            sel.dispatchEvent(new Event('change'));
                            document.getElementById('puRefitDriveBtn').click();
                        })()""")
                        await browser.wait(
                            "document.getElementById('puAdminMsg') && document.getElementById('puAdminMsg').textContent.includes('DRIVE REFITTED')",
                            "drive refit toast",
                            timeout=8.0,
                        )
                        self.assertEqual(w.scheduler.nodes["hesper_01"].profile.profile_id, "epstein_torch")

                        # 2. Switch clock to 64x & 256x via Web UI Host Clock buttons
                        await browser.evaluate("document.querySelector('[data-rate=\"64\"]').click()")
                        await browser.wait("document.getElementById('puClockPill').textContent.includes('64x')", "64x clock active", timeout=8.0)
                        await browser.evaluate("document.querySelector('[data-rate=\"256\"]').click()")
                        await browser.wait("document.getElementById('puClockPill').textContent.includes('256x')", "256x clock active", timeout=8.0)

                        # 3. Compute Ceres Low -> High transfer, verify [0.3G FLIP] candidate & ◆ FLIP canvas marker + ZERO overlaps!
                        await browser.evaluate("""(() => {
                            const d = document.getElementById('puDestSelect');
                            d.value = 'ceres_high_depot';
                            d.dispatchEvent(new Event('change'));
                            document.getElementById('puPlanBtn').click();
                        })()""")
                        await browser.wait(
                            "document.getElementById('puCandList').textContent.includes('0.3G FLIP') && window.__puMapState && window.__puMapState.flipMarkerDrawn === true",
                            "Brachistochrone candidate and FLIP diamond marker",
                            timeout=10.0,
                        )
                        layout_1440 = await browser.evaluate("""(() => {
                            const boxes = window.__puCanvasLabelBoxes || [];
                            let overlaps = 0;
                            for (let i = 0; i < boxes.length; i++) {
                                for (let j = i + 1; j < boxes.length; j++) {
                                    const a = boxes[i], b = boxes[j];
                                    if (a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y) overlaps++;
                                }
                            }
                            return {
                                overlaps,
                                overflowX: document.documentElement.scrollWidth - window.innerWidth,
                                flipDrawn: Boolean(window.__puMapState && window.__puMapState.flipMarkerDrawn),
                                hasWipeDrive: Boolean(document.getElementById('puWipeDriveSelect')),
                            };
                        })()""")
                        self.assertEqual(layout_1440["overlaps"], 0, layout_1440)
                        self.assertLessEqual(layout_1440["overflowX"], 2, layout_1440)
                        self.assertTrue(layout_1440["flipDrawn"])
                        self.assertTrue(layout_1440["hasWipeDrive"])

                        # 4. Approve BALANCED & click SKIP TO FLIP -> advances cleanly to flip turnaround!
                        await browser.evaluate("document.getElementById('puApproveBtn').click()")
                        await browser.wait(
                            "document.getElementById('puSkipFlipBtn') && !document.getElementById('puSkipFlipBtn').disabled",
                            "Skip to Flip button enabled",
                            timeout=10.0,
                        )
                        await browser.evaluate("document.getElementById('puSkipFlipBtn').click()")
                        await browser.wait(
                            "document.getElementById('puAdminMsg') && document.getElementById('puAdminMsg').textContent.includes('ADVANCED +')",
                            "Skip to Flip completed",
                            timeout=12.0,
                        )
                        self.assertGreater(int(w.runtime.clock.sim_time_ns), 60 * NS_PER_SECOND)
                        self.assertEqual(w.runtime.clock.rate_num, 1)

                        # 5. Responsive 390x844 mobile viewport check (zero horizontal overflow & zero canvas label overlaps!)
                        await browser.call("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=2, mobile=True)
                        await browser.evaluate("window.dispatchEvent(new Event('resize'))")
                        await asyncio.sleep(0.35)
                        layout_390 = await browser.evaluate("""(() => {
                            const boxes = window.__puCanvasLabelBoxes || [];
                            let overlaps = 0;
                            for (let i = 0; i < boxes.length; i++) {
                                for (let j = i + 1; j < boxes.length; j++) {
                                    const a = boxes[i], b = boxes[j];
                                    if (a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y) overlaps++;
                                }
                            }
                            return {
                                overlaps,
                                overflowX: document.documentElement.scrollWidth - window.innerWidth,
                            };
                        })()""")
                        self.assertEqual(layout_390["overlaps"], 0, layout_390)
                        self.assertLessEqual(layout_390["overflowX"], 2, layout_390)

                        for width, height in ((1280, 760), (1920, 1080), (390, 844)):
                            await browser.call(
                                "Emulation.setDeviceMetricsOverride",
                                width=width, height=height, deviceScaleFactor=1, mobile=width == 390,
                            )
                            layout = await browser.evaluate("""(() => {
                                const select = document.getElementById("puTextSize");
                                select.value = "large";
                                select.dispatchEvent(new Event("change"));
                                const clipped = [...document.querySelectorAll(".pu-grid button, .pu-grid select")]
                                    .filter(control => control.getClientRects().length)
                                    .some(control => {
                                        const rect = control.getBoundingClientRect();
                                        return rect.left < 0 || rect.right > innerWidth + 1;
                                    });
                                return {
                                    font: getComputedStyle(document.documentElement).fontSize,
                                    overflow: document.documentElement.scrollWidth - innerWidth,
                                    clipped,
                                };
                            })()""")
                            self.assertEqual(layout["font"], "20px", layout)
                            self.assertLessEqual(layout["overflow"], 1, layout)
                            self.assertFalse(layout["clipped"], layout)
                        await browser.call("Page.reload")
                        await browser.wait(
                            "document.getElementById('puTextSize')?.value === 'large'",
                            "saved text size after reload",
                        )
                finally:
                    await gw.close()
                    w.close(clean_shutdown=True)

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
