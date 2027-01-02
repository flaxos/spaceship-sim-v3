"""A6M M2/M3 real-touch Android civilian parity, role RBAC, reconnect & Chrome state agreement test."""

from __future__ import annotations

import asyncio
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from flight_lab.universe.ceres_world import create_ceres_universe, open_ceres_universe
from flight_lab.universe.ephemeris import CATALOGUE_VERSION_CERES
from tests.test_ceres_freight_midflight import GODOT, ROOT, serve
from tests.test_ls02_freight_economy_and_career_depth import _http_json
from tools.tactical_browser_smoke import chrome

CHROME_BIN = shutil.which("google-chrome") or shutil.which("chromium")


class A6MM2ContractAndRbacTests(unittest.TestCase):
    """Fast stdlib contract checks that run on headless CI even when Godot is absent."""

    def test_m2_observer_rbac_and_civilian_contracts_enforced_server_side(self) -> None:
        with tempfile.TemporaryDirectory(prefix="a6m_m2_rbac_") as tmp:
            db = Path(tmp) / "m2_rbac.db"
            world, creds = create_ceres_universe(db, seed=6103, catalogue_version=CATALOGUE_VERSION_CERES, npc_count=0)
            try:
                cap_id = creds["accounts"]["captain"]["account_id"]
                obs = world.auth.create_account("acc_obs_ci", "CI Observer")
                obs_id = obs["account_id"]
                self.assertTrue(world.auth.grant_ship_role(cap_id, "hesper_01", obs_id, "OBSERVER")["ok"])
                self.assertFalse(world.auth.can_command_ship(obs_id, "hesper_01"))
                self.assertFalse(world.auth.can_claim_seat(obs_id, "hesper_01", "helm"))
                self.assertTrue(world.auth.can_view_ship(obs_id, "hesper_01"))

                # Verify new M2 actions exist and enforce server authority
                node = world.scheduler.nodes["hesper_01"]
                node.engineering.radiation_dose_msv = 95.0
                denied = world.crew_ops.handle_action(
                    ship_id="hesper_01", principal_id=obs_id, payload={"action": "decontaminate_crew"}
                )
                self.assertFalse(denied.get("ok"))
                self.assertEqual(denied.get("http_status"), 403)

                ok_rad = world.phase_b.handle_ship_action(
                    ship_id="hesper_01", principal_id=cap_id, payload={"action": "decontaminate_crew"}
                )
                self.assertTrue(ok_rad.get("ok"), ok_rad)
                self.assertAlmostEqual(float(ok_rad.get("radiation_dose_msv", 99.0)), 0.0, places=2)

                # Verify ambient event cadence bounds match Android/Chrome selectors (5m..2h)
                now_ns = world.runtime.clock.sim_time_ns
                for cadence_s in (300.0, 900.0, 1800.0, 3600.0, 7200.0):
                    cfg_res = world.ambient_events.configure(now_ns=now_ns, cadence_s=cadence_s)
                    self.assertTrue(cfg_res.get("ok"), (cadence_s, cfg_res))

                # Verify hull_overhaul subsystem is valid in crew maintenance (and not rejected as invalid_subsystem)
                node.engineering.hull_integrity = 0.72
                oh_res = world.crew_ops.handle_action(
                    ship_id="hesper_01",
                    principal_id=cap_id,
                    payload={"action": "start_maintenance", "subsystem": "hull_overhaul"},
                )
                self.assertTrue(
                    oh_res.get("ok") or oh_res.get("reason") in ("insufficient_station_stock", "subsystem_does_not_need_overhaul"),
                    oh_res,
                )
                self.assertTrue(world.trade.reconcile_ledger()["ok"])
            finally:
                world.close(clean_shutdown=True)


@unittest.skipUnless(GODOT, "Native Godot required")
class A6MM2CivilianParityTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_touch_civilian_parity_rbac_reconnect_and_chrome_agreement(self) -> None:
        with tempfile.TemporaryDirectory(prefix="a6m_m2_parity_") as tmp:
            folder = Path(tmp)
            db = folder / "a6m_m2.db"
            world, creds = create_ceres_universe(
                db,
                seed=6102,
                catalogue_version=CATALOGUE_VERSION_CERES,
                npc_count=1,
                starter_drive="epstein_torch",
            )
            cap_id = creds["accounts"]["captain"]["account_id"]
            cap_tok = creds["accounts"]["captain"]["token"]
            obs_acc = world.auth.create_account("acc_obs_m2", "Deck Observer")
            obs_id = obs_acc["account_id"]
            obs_tok = obs_acc["token"]
            grant_res = world.auth.grant_ship_role(cap_id, "hesper_01", obs_id, "OBSERVER")
            self.assertTrue(grant_res.get("ok"), grant_res)

            # Seed realistic live conditions for M2 touch flows:
            # 1. Active incoming civilian hail (same path used by civilian encounters & distress calls)
            now_ns = world.runtime.clock.sim_time_ns
            hail_res = world.comms.queue_interactive_hail(
                ship_id="hesper_01",
                sender="Ceres Low Dock Control",
                text="Berth telemetry check — confirm manifest readiness before departure.",
                choices=[
                    {"id": "confirm_ready", "label": "Confirm Manifest Ready", "standing_delta": 1},
                    {"id": "standby", "label": "Request 10-Min Hold"},
                ],
                now_ns=now_ns,
                faction_id="ceres_combine",
                encounter_kind="CUSTOMS_INSPECTION",
                timeout_s=900.0,
            )
            self.assertTrue(hail_res.get("ok"), hail_res)

            # 2. Recovered undecoded black-box recorder aboard hesper_01
            bb = world.comms.record_black_box(
                wreck_id="wreck_a6m_probe",
                title="Survey Buoy Flight Recorder",
                summary="Recorded high-orbit thruster surge near Ceres Low.",
                method="salvage",
                faction_id="ceres_combine",
                ship_id="hesper_01",
                account_id=cap_id,
                epoch_ns=now_ns,
            )
            self.assertEqual(bb.box_id, "bbox_wreck_a6m_probe")

            # 3. Moderate radiation dose so RAD TREATMENT is eligible while docked
            node = world.scheduler.nodes["hesper_01"]
            node.engineering.radiation_dose_msv = 110.0

            world.persist(create_checkpoint=False)
            world.close(clean_shutdown=True)

            async with serve(db, rate=1) as (_, url, _):
                proc = await asyncio.create_subprocess_exec(
                    GODOT,
                    "--headless",
                    "--resolution",
                    "844x390",
                    "--rendering-method",
                    "gl_compatibility",
                    "--path",
                    str(ROOT / "cockpit"),
                    "--script",
                    "res://tests/test_a6m_m2_civilian_parity.gd",
                    "--",
                    "--mobile-ui",
                    "1",
                    env={
                        **os.environ,
                        "XDG_DATA_HOME": str(folder / "data"),
                        "XDG_CACHE_HOME": str(folder / "cache"),
                        "SSV3_TEST_PU_URL": url,
                        "SSV3_TEST_CAP_TOKEN": cap_tok,
                        "SSV3_TEST_OBS_TOKEN": obs_tok,
                    },
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT,
                )
                try:
                    output, _ = await asyncio.wait_for(proc.communicate(), timeout=90)
                finally:
                    if proc.returncode is None:
                        proc.kill()
                        await proc.wait()
                log = output.decode(errors="replace")
                self.assertEqual(proc.returncode, 0, log)
                self.assertIn("A6M_M2_COMMS_OK=true", log, log)
                self.assertIn("A6M_M2_SERVICE_OK=true", log, log)
                self.assertIn("A6M_M2_TRADE_OK=true", log, log)
                self.assertIn("A6M_M2_CAREER_OK=true", log, log)
                self.assertIn("A6M_M2_RECONNECT_OK=true", log, log)
                self.assertIn("A6M_M2_OBSERVER_RBAC_OK=true", log, log)
                self.assertIn("A6M_M2_PARITY failures=0", log, log)
                self.assertNotIn("SCRIPT ERROR", log, log)

                # Verify authoritative Python server state reflects EVERY touch-driven mutation
                st_code, so_doc = await asyncio.to_thread(_http_json, url, "/api/v2/ships/hesper_01/standing-orders", token=cap_tok)
                self.assertEqual(st_code, 200, so_doc)
                self.assertNotEqual(float(so_doc.get("max_temp_k", 850.0)), 850.0, so_doc)

                cm_code, cm_doc = await asyncio.to_thread(_http_json, url, "/api/v2/ships/hesper_01/comms", token=cap_tok)
                self.assertEqual(cm_code, 200, cm_doc)
                self.assertIsNone(cm_doc.get("active_hail"), cm_doc)
                boxes = [b for b in cm_doc.get("black_boxes", []) if b.get("box_id") == "bbox_wreck_a6m_probe"]
                self.assertTrue(boxes and boxes[0].get("decoded"), cm_doc)

                fo_code, fo_doc = await asyncio.to_thread(_http_json, url, "/api/v2/ships/hesper_01/fleet-ops", token=cap_tok)
                self.assertEqual(fo_code, 200, fo_doc)
                self.assertLess(float(fo_doc["environment"]["radiation_dose_msv"]), 50.0, fo_doc)
                my_escorts = [e for e in fo_doc.get("escorts", []) if e.get("convoy_ship_id") == "hesper_01"]
                self.assertGreaterEqual(len(my_escorts), 1, fo_doc)

                co_code, co_doc = await asyncio.to_thread(_http_json, url, "/api/v2/companies", token=cap_tok)
                self.assertEqual(co_code, 200, co_doc)
                cos = co_doc.get("companies", [])
                self.assertTrue(cos and cos[0].get("name") == "Belt Touch Co", co_doc)
                pnl = cos[0].get("pnl", {})
                self.assertAlmostEqual(float(pnl.get("working_capital_cr", 0.0)), 1800.0, delta=25.0)
                self.assertTrue(pnl.get("books_reconciled"), co_doc)

                # Verify server independently rejects forced OBSERVER write (never trust UI alone)
                obs_code, obs_err = await asyncio.to_thread(
                    _http_json,
                    url,
                    "/api/v2/ships/hesper_01/fleet-ops/action",
                    token=obs_tok,
                    method="POST",
                    body={"action": "decontaminate_crew"},
                )
                self.assertEqual(obs_code, 403, obs_err)

                # Cross-client Chrome authoritative state agreement check
                if CHROME_BIN and os.environ.get("SOL_A6M_CHROME", "1") == "1":
                    async with chrome(CHROME_BIN, folder, "a6m-m2-chrome") as browser:
                        await browser.navigate(f"{url}/universe#token={cap_tok}&ship=hesper_01")
                        await browser.text("#puStreamPill", "WS v4 LIVE")
                        await browser.text("#puCompanyDetails", "Belt Touch Co")
                        self.assertFalse(browser.errors, browser.errors)

            # Reopen SQLite after clean shutdown and confirm exact double-entry reconciliation
            reopened = open_ceres_universe(db)
            try:
                rec = reopened.trade.reconcile_ledger()
                self.assertTrue(rec.get("ok"), rec)
            finally:
                reopened.close(clean_shutdown=True)


if __name__ == "__main__":
    unittest.main()
