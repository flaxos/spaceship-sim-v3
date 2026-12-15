"""PU-07 End-to-End Acceptance Suite: Playable Persistent Ceres Orbital Transfer over SQLite + REST/WS v2 + CLI."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from flight_lab.universe.ceres_world import (
    DEFAULT_UNIVERSE_ID,
    create_ceres_universe,
    open_ceres_universe,
)
from flight_lab.universe.clock import NS_PER_SECOND
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from flight_lab.universe.storage import UniverseStore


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
        with urlopen(req, timeout=5.0) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except HTTPError as err:
        return err.code, json.loads(err.read().decode("utf-8"))


class PU07CeresTransferE2ETests(unittest.TestCase):
    def test_full_persistent_ceres_transfer_outage_recovery_crew_and_station_refuel(self) -> None:
        async def _scenario() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                db = Path(tmp) / "ceres_pu07.db"
                bak = Path(tmp) / "ceres_pu07_backup.db"

                # 1. Create persisted Dawn Ceres universe with Captain, Crew, Admin & hesper_01 @ Ceres Low Depot (700 km)
                world, tokens = create_ceres_universe(db)
                cap_tok = tokens["accounts"]["captain"]["token"]
                crew_tok = tokens["accounts"]["crew"]["token"]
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
                    # Verify Web UI /universe is served cleanly (200 HTML)
                    req_html = Request(f"{base}/universe")
                    html = await asyncio.to_thread(lambda: urlopen(req_html, timeout=3.0).read().decode("utf-8"))
                    self.assertIn("DAWN CERES ORBITAL MAP", html)

                    # Captain & Crew both inspect hesper_01; non-granted Admin gets 404 not_visible (FoW!)
                    st_cap, sn0 = await asyncio.to_thread(_http_json, f"{base}/api/v2/ships/hesper_01/state", token=cap_tok)
                    self.assertEqual(st_cap, 200)
                    self.assertEqual(sn0["orbital_state"]["docked_station_id"], "ceres_low_depot")
                    st_crew, _ = await asyncio.to_thread(_http_json, f"{base}/api/v2/ships/hesper_01/state", token=crew_tok)
                    self.assertEqual(st_crew, 200)
                    st_adm, _ = await asyncio.to_thread(_http_json, f"{base}/api/v2/ships/hesper_01/state", token=adm_tok)
                    self.assertEqual(st_adm, 404)

                    # Captain computes Ceres Low -> High transfer candidates & approves BALANCED with offline autonomy
                    st_p, plans_res = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/ships/hesper_01/plans",
                        method="POST", token=cap_tok,
                        body={"dest_station_id": "ceres_high_depot", "dest_berth_id": "berth_alpha"},
                    )
                    self.assertEqual(st_p, 200)
                    bal = next(c for c in plans_res["candidates"] if c["profile_name"] == "BALANCED")
                    st_a, _ = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/plans/{bal['plan_id']}/approve",
                        method="POST", token=cap_tok,
                        body={"candidate_hash": bal["candidate_hash"], "allow_offline_execution": True},
                    )
                    self.assertEqual(st_a, 200)

                    # Crew updates standing orders via REST v2
                    st_so, so_res = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/ships/hesper_01/standing-orders",
                        method="PUT", token=crew_tok,
                        body={"min_fuel_reserve_kg": 45.0, "max_temp_k": 880.0},
                    )
                    self.assertEqual(st_so, 200)
                    self.assertEqual(so_res["standing_orders"]["min_fuel_reserve_kg"], 45.0)

                    # Unattended departure & first 1,200 s (20 min) with ZERO clients connected!
                    world.runtime.start()
                    world.advance_by_seconds(1200.0)
                    self.assertNotEqual(world.scheduler.nodes["hesper_01"].fidelity, "DOCKED")
                    # Simulate abrupt process crash (clean_shutdown=False)!
                    world.persist(clean_shutdown=False, create_checkpoint=True)
                finally:
                    await gw.close()
                    world.store.close()

                # 2. Restart after unclean crash -> MUST enter RECOVERY_REQUIRED (/ready == 503!)
                world2 = open_ceres_universe(db, require_recovery_if_unclean=True)
                self.assertEqual(world2.runtime.lifecycle, "RECOVERY_REQUIRED")
                gw2 = PersistentApiGateway(
                    world2.runtime, world2.store, world2.auth, world2.catalogue, port=0,
                    recovery_mgr=world2.recovery,
                    planner_handler=world2.autonomy.request_transfer_plans,
                    autonomy_handler=world2.autonomy,
                    service_handler=world2.services,
                )
                h2, p2 = await gw2.start()
                base2 = f"http://{h2}:{p2}"
                try:
                    st_r0, _ = await asyncio.to_thread(_http_json, f"{base2}/ready")
                    self.assertEqual(st_r0, 503)

                    # Admin previews FREEZE first, then previews ADVANCE 10s & commits via REST v2!
                    st_pf, pf = await asyncio.to_thread(
                        _http_json, f"{base2}/api/v2/admin/recovery/preview",
                        method="POST", token=adm_tok, body={"mode": "FREEZE"},
                    )
                    self.assertEqual(st_pf, 200)
                    self.assertEqual(pf["steps_executed"], 0)

                    st_pa, pa = await asyncio.to_thread(
                        _http_json, f"{base2}/api/v2/admin/recovery/preview",
                        method="POST", token=adm_tok, body={"mode": "ADVANCE", "duration_ns": 10 * NS_PER_SECOND},
                    )
                    self.assertEqual(st_pa, 200)
                    st_cm, cm = await asyncio.to_thread(
                        _http_json, f"{base2}/api/v2/admin/recovery/commit",
                        method="POST", token=adm_tok, body={"preview_hash": pa["preview_hash"]},
                    )
                    self.assertEqual(st_cm, 200)
                    self.assertEqual(cm["lifecycle"], "READY")
                    world2.runtime = gw2.runtime

                    st_r1, _ = await asyncio.to_thread(_http_json, f"{base2}/ready")
                    self.assertEqual(st_r1, 200)

                    # Advance unattended to arrival + hard latch at moving Ceres High Depot (1,000 km)!
                    world2.runtime.start()
                    rem_s = (int(bal["arrival_epoch_ns"]) - world2.runtime.clock.sim_time_ns) / float(NS_PER_SECOND) + 120.0
                    world2.advance_by_seconds(max(60.0, rem_s))

                    # Captain reconnects -> verifies Return-After-Absence Summary & DOCKED @ Ceres High Depot!
                    st_fin, sn_fin = await asyncio.to_thread(_http_json, f"{base2}/api/v2/ships/hesper_01/state", token=cap_tok)
                    self.assertEqual(st_fin, 200)
                    self.assertEqual(sn_fin["orbital_state"]["fidelity"], "DOCKED")
                    self.assertEqual(sn_fin["orbital_state"]["docked_station_id"], "ceres_high_depot")
                    self.assertEqual(sn_fin["absence_summary"]["plan_status"], "COMPLETED")
                    self.assertGreater(sn_fin["absence_summary"]["consumed_propellant_kg"], 20.0)

                    # Finite station refuelling at Ceres High Depot strictly conserves propellant mass!
                    st_sv0, sv0 = await asyncio.to_thread(_http_json, f"{base2}/api/v2/stations/ceres_high_depot/services", token=cap_tok)
                    self.assertEqual(st_sv0, 200)
                    depot_before = sv0["stock"]["main_fuel_kg"]
                    ship_before = sn_fin["orbital_state"]["engineering"]["main_fuel_kg"]

                    st_ref, ref_res = await asyncio.to_thread(
                        _http_json, f"{base2}/api/v2/ships/hesper_01/services",
                        method="POST", token=crew_tok,
                        body={"service": "refuel_main", "amount_kg": 100.0},
                    )
                    self.assertEqual(st_ref, 200)
                    self.assertAlmostEqual(ref_res["transferred_kg"], 100.0, places=3)
                    self.assertAlmostEqual(ref_res["ship_main_fuel_kg"] - ship_before, 100.0, places=3)
                    self.assertAlmostEqual(depot_before - ref_res["station_main_fuel_kg"], 100.0, places=3)

                    world2.persist(clean_shutdown=True, create_checkpoint=True)
                    # Online backup & isolated restore check
                    world2.store.backup_to(bak)
                    v_bak = UniverseStore.verify_backup(bak, DEFAULT_UNIVERSE_ID, expected_catalogue_hash=world2.catalogue.catalogue_hash)
                    self.assertTrue(v_bak["ok"])
                finally:
                    await gw2.close()
                    world2.store.close()

        asyncio.run(_scenario())

    def test_universe_cli_create_status_backup_smoke(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "cli_ceres.db"
            tok = Path(tmp) / "tokens.json"
            bak = Path(tmp) / "cli_bak.db"

            r1 = subprocess.run(
                [sys.executable, "-m", "flight_lab.universe_cli", "create", "--db", str(db), "--out-tokens", str(tok)],
                capture_output=True, text=True, check=True,
            )
            created = json.loads(r1.stdout)
            self.assertEqual(created["ship_id"], "hesper_01")
            self.assertTrue(tok.exists())

            r2 = subprocess.run(
                [sys.executable, "-m", "flight_lab.universe_cli", "status", "--db", str(db)],
                capture_output=True, text=True, check=True,
            )
            st = json.loads(r2.stdout)
            self.assertEqual(st["ships"]["hesper_01"]["docked_station_id"], "ceres_low_depot")

            r3 = subprocess.run(
                [sys.executable, "-m", "flight_lab.universe_cli", "backup", "--db", str(db), "--dest", str(bak), "--verify"],
                capture_output=True, text=True, check=True,
            )
            b = json.loads(r3.stdout)
            self.assertTrue(b["verified"]["ok"])

    def test_quickstart_detached_server_and_live_godot_join_persistent_e2e(self) -> None:
        """Prove 1-click quickstart + real Godot MainMenu join_persistent_requested -> PuClient -> server -> clean stop!"""
        import socket
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            port = int(s.getsockname()[1])

        with tempfile.TemporaryDirectory() as tmp:
            pu_dir = Path(tmp) / "pu_local"
            try:
                r_qs = subprocess.run(
                    [sys.executable, "-m", "flight_lab.universe_cli", "quickstart", "--dir", str(pu_dir), "--port", str(port), "--rate", "4"],
                    capture_output=True, text=True, check=True, timeout=15,
                )
                qs = json.loads(r_qs.stdout)
                self.assertTrue(qs["ok"])
                self.assertTrue(qs["created_now"])
                cap_tok = qs["accounts"]["captain"]["token"]
                srv_url = qs["server_url"]

                # Second quickstart call detects already_running cleanly without crashing or locking!
                r_qs2 = subprocess.run(
                    [sys.executable, "-m", "flight_lab.universe_cli", "quickstart", "--dir", str(pu_dir), "--port", str(port), "--rate", "4"],
                    capture_output=True, text=True, check=True, timeout=10,
                )
                qs2 = json.loads(r_qs2.stdout)
                self.assertTrue(qs2["ok"])
                self.assertTrue(qs2["already_running"])

                # Run real headless Godot Helm scene connecting via join_persistent_requested -> PuClient -> real HTTP!
                import os
                g_env = dict(os.environ)
                g_env["PU_TEST_URL"] = srv_url
                g_env["PU_TEST_TOKEN"] = cap_tok
                g_env["PU_TEST_SHIP"] = "hesper_01"
                g_res = subprocess.run(
                    [
                        "godot", "--headless", "--path", "cockpit",
                        "--script", "res://tests/run_pu07_live_godot_client.gd",
                    ],
                    env=g_env,
                    capture_output=True, text=True, timeout=25,
                )
                self.assertEqual(g_res.returncode, 0, msg=f"Godot live PU test failed:\n{g_res.stdout}\n{g_res.stderr}")
                self.assertIn("[PASS] Live Godot APPROVE AUTONOMOUS PLAN committed on persistent server", g_res.stdout)

                # Confirm persistent server is STILL running & advancing unattended after Godot closed!
                st_after, sn_after = _http_json(f"{srv_url}/api/v2/ships/hesper_01/state", token=cap_tok)
                self.assertEqual(st_after, 200)
                self.assertIsNotNone(sn_after.get("active_plan"))
            finally:
                r_stop = subprocess.run(
                    [sys.executable, "-m", "flight_lab.universe_cli", "stop", "--dir", str(pu_dir)],
                    capture_output=True, text=True, timeout=10,
                )
                self.assertEqual(r_stop.returncode, 0)


if __name__ == "__main__":
    unittest.main()
