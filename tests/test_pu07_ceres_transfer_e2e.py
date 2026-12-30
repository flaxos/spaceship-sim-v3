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
                    self.assertIn("ORBITAL MAP", html)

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
                adm_tok = qs["accounts"]["admin"]["token"]
                srv_url = qs["server_url"]
                self.assertTrue(qs.get("verified_live"))
                self.assertIn("#token=", qs["web_url"])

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
                g_env["HOME"] = tmp
                g_env["XDG_DATA_HOME"] = tmp
                g_env["XDG_CONFIG_HOME"] = tmp
                launcher = Path(tmp) / "godot-headless"
                launcher.write_text(
                    '#!/bin/sh\nexec godot --headless --script res://tests/run_pu07_live_godot_client.gd "$@"\n',
                    encoding="utf-8",
                )
                launcher.chmod(0o700)
                g_env["GODOT"] = str(launcher)
                g_env["PU_TEST_URL"] = srv_url
                g_env["PU_TEST_TOKEN"] = cap_tok
                g_env["PU_TEST_ADMIN_TOKEN"] = adm_tok
                g_env["PU_TEST_SHIP"] = "hesper_01"
                g_res = subprocess.run(
                    ["./play.sh"],
                    env=g_env,
                    capture_output=True, text=True, timeout=25,
                )
                self.assertEqual(g_res.returncode, 0, msg=f"Godot live PU test failed:\n{g_res.stdout}\n{g_res.stderr}")
                self.assertIn("[PASS] Live Godot PuClient caught 401 cleanly", g_res.stdout)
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

    def test_quickstart_reuses_external_server_and_detects_token_mismatch(self) -> None:
        """Regression for Flax's live playtest bug: external serve DB on port must NEVER get mismatched 401 tokens!"""
        import os
        import socket
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            port = int(s.getsockname()[1])

        with tempfile.TemporaryDirectory() as tmp:
            ext_dir = Path(tmp) / "manual_home"
            ext_dir.mkdir()
            ext_db = ext_dir / "ceres_pu.db"
            ext_tok = ext_dir / "ceres_tokens.json"
            pu_fresh_dir = Path(tmp) / "fresh_pu"
            empty_home = Path(tmp) / "empty_home"
            empty_home.mkdir()

            subprocess.run(
                [sys.executable, "-m", "flight_lab.universe_cli", "create", "--db", str(ext_db), "--out-tokens", str(ext_tok)],
                capture_output=True, text=True, check=True, timeout=15,
            )
            srv_proc = subprocess.Popen(
                [sys.executable, "-m", "flight_lab.universe_cli", "serve", "--db", str(ext_db), "--port", str(port), "--rate", "4"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            try:
                # Wait for manual server to listen
                import time
                deadline = time.monotonic() + 8.0
                while time.monotonic() < deadline:
                    try:
                        st, _ = _http_json(f"http://127.0.0.1:{port}/health")
                        if st == 200:
                            break
                    except Exception:
                        time.sleep(0.1)

                # 1. Calling quickstart from a brand-new empty pu_dir with HOME=ext_dir MUST discover ext_tok (ZERO 401 & NO stray DB!)
                env_match = dict(os.environ)
                env_match["HOME"] = str(ext_dir)
                r_match = subprocess.run(
                    [sys.executable, "-m", "flight_lab.universe_cli", "quickstart", "--dir", str(pu_fresh_dir), "--port", str(port)],
                    env=env_match, capture_output=True, text=True, check=True, timeout=10,
                )
                qm = json.loads(r_match.stdout)
                self.assertTrue(qm["ok"])
                self.assertTrue(qm["already_running"])
                self.assertTrue(qm["verified_live"])
                self.assertFalse((pu_fresh_dir / "ceres_pu.db").exists())  # Must NOT create duplicate conflicting DB!
                self.assertEqual(Path(qm["tokens_path"]).resolve(), ext_tok.resolve())
                st_ok, _ = _http_json(f"http://127.0.0.1:{port}/api/v2/ships/hesper_01/state", token=qm["accounts"]["captain"]["token"])
                self.assertEqual(st_ok, 200)

                # A different endpoint with the same save must report ownership before spawning.
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as unused:
                    unused.bind(("127.0.0.1", 0))
                    unused_port = unused.getsockname()[1]
                    lock_path = ext_db.with_suffix(".db.lock")
                    lock_before = lock_path.read_bytes()
                    blocked = subprocess.run(
                        [sys.executable, "-m", "flight_lab.universe_cli", "quickstart",
                         "--dir", str(pu_fresh_dir), "--db", str(ext_db), "--port", str(unused_port)],
                        env=env_match, capture_output=True, text=True, timeout=10,
                    )
                self.assertEqual(blocked.returncode, 4, blocked.stderr)
                blocked_result = json.loads(blocked.stdout)
                self.assertEqual(blocked_result["reason"], "universe_db_locked")
                self.assertIn("CONNECT PERSISTENT UNIVERSE", blocked_result["message"])
                self.assertEqual(lock_path.read_bytes(), lock_before)
                self.assertFalse(pu_fresh_dir.exists())
                self.assertEqual(_http_json(f"http://127.0.0.1:{port}/health")[0], 200)

                # 2. Calling quickstart when NO matching token file exists MUST fail cleanly with port_in_use_token_mismatch (NOT silent 401!)
                env_miss = dict(os.environ)
                env_miss["HOME"] = str(empty_home)
                r_miss = subprocess.run(
                    [sys.executable, "-m", "flight_lab.universe_cli", "quickstart", "--dir", str(pu_fresh_dir), "--port", str(port)],
                    env=env_miss, capture_output=True, text=True, timeout=10,
                )
                self.assertEqual(r_miss.returncode, 3)
                qmiss = json.loads(r_miss.stdout)
                self.assertFalse(qmiss["ok"])
                self.assertEqual(qmiss["reason"], "port_in_use_token_mismatch")

                # 3. discover reports matched=True vs matched=False cleanly
                r_disc_ok = subprocess.run(
                    [sys.executable, "-m", "flight_lab.universe_cli", "discover", "--url", f"http://127.0.0.1:{port}"],
                    env=env_match, capture_output=True, text=True, check=True, timeout=10,
                )
                self.assertTrue(json.loads(r_disc_ok.stdout)["matched"])
                r_disc_no = subprocess.run(
                    [sys.executable, "-m", "flight_lab.universe_cli", "discover", "--url", f"http://127.0.0.1:{port}"],
                    env=env_miss, capture_output=True, text=True, check=True, timeout=10,
                )
                self.assertFalse(json.loads(r_disc_no.stdout)["matched"])
            finally:
                srv_proc.terminate()
                srv_proc.wait(timeout=5)

    def test_web_universe_live_chrome_interactive_and_401_recovery(self) -> None:
        """Drive real headless Google Chrome (CDP) through /universe: 401 banner recovery + full live interactive flow!"""
        import shutil
        chrome_bin = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        if not chrome_bin:
            self.skipTest("Chrome/Chromium binary not available")

        from tools.tactical_browser_smoke import chrome as cdp_chrome

        async def _run_browser_e2e() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                tmp_p = Path(tmp)
                db = tmp_p / "web_e2e.db"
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
                    async with cdp_chrome(chrome_bin, tmp_p, "pu-web") as browser:
                        await browser.call(
                            "Emulation.setDeviceMetricsOverride",
                            width=1440, height=960, deviceScaleFactor=1, mobile=False,
                        )
                        # 1. Navigate with bogus token -> MUST display explicit 401 banner & clear localStorage!
                        await browser.navigate(f"{base}/universe#token=bogus_401_token&ship=hesper_01")
                        await browser.text("#puAuthAlertTitle", "AUTHENTICATION REJECTED (HTTP 401)")
                        alert_visible = await browser.evaluate("!document.querySelector('#puAuthAlert').hidden")
                        self.assertTrue(alert_visible)
                        cleared_ls = await browser.evaluate("window.localStorage.getItem('pu_ceres_bearer_token')")
                        self.assertIsNone(cleared_ls)

                        # 2. Navigate with verified Captain + Admin URL fragment -> zero 401, clean URL scrub, WS v4 LIVE!
                        browser.errors.clear()
                        await browser.navigate(f"{base}/universe#token={cap_tok}&ship=hesper_01&admin_token={adm_tok}&ui=advanced")
                        await browser.text("#puPrincipalPill", "CAPTAIN")
                        await browser.text("#puAbsenceHeadline", "HESPER 01")
                        await browser.text("#puStreamPill", "WS v4 LIVE")
                        alert_hidden = await browser.evaluate("Boolean(document.querySelector('#puAuthAlert').hidden)")
                        self.assertTrue(alert_hidden)
                        clean_url = await browser.evaluate("({hash: location.hash, search: location.search})")
                        self.assertEqual(clean_url, {"hash": "", "search": ""})

                        # 3. Interactive clicks: compute plans -> approve -> switch clock 8x -> claim helm -> save standing orders -> sign out!
                        await browser.button("COMPUTE TRANSFER PLANS")
                        await browser.text("#puCandList", "BALANCED")
                        await browser.button("APPROVE AUTONOMOUS PLAN")
                        await browser.text("#puAdminMsg", "APPROVED")

                        await browser.button("ADVANCED")
                        await browser.button("8x")
                        await browser.text("#puClockPill", "8x")
                        self.assertEqual(world.runtime.clock.rate_num, 8)

                        await browser.button("PAUSE (0x)")
                        await browser.text("#puClockPill", "PAUSED")
                        self.assertEqual(world.runtime.lifecycle, "PAUSED")

                        await browser.button("4x")
                        await browser.text("#puClockPill", "4x")
                        self.assertEqual(world.runtime.lifecycle, "RUNNING")
                        self.assertEqual(world.runtime.clock.rate_num, 4)

                        await browser.button("CLAIM HELM SEAT")
                        await browser.text("#puSeatsRow", "HELM: Captain")

                        await browser.button("SAVE ORDERS")
                        await browser.text("#puAdminMsg", "Standing orders saved")

                        await browser.button("⚙ MENU")
                        await browser.button("SIGN OUT")
                        await browser.text("#puAuthAlertTitle", "SIGNED OUT")

                        # ZERO unexpected console/runtime/404 errors (only expected /ready 503 during deliberate PAUSE!)
                        unexpected = [e for e in browser.errors if "/ready" not in e or "503" not in e]
                        self.assertEqual(unexpected, [], msg=f"Unexpected browser errors: {unexpected}")
                finally:
                    await gw.close()
                    world.close(clean_shutdown=True)

        asyncio.run(_run_browser_e2e())


if __name__ == "__main__":
    unittest.main()
