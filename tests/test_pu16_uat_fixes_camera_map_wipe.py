"""PU-16 UAT fixes regression & E2E verification:
1. Missing-DB `universe_cli serve`/`status` clean error (no raw KeyError, no zombie DB file).
2. Live Sol (105 NPCs) transfer -> Hard Cut -> 3D Bridge live Godot manual helm stays armed
   without false `manual_wall_timeout` auto-cut, while still enforcing ADR-078 dead-man safety.
3. Admin-only / Boss-Mode server wipe (`POST /api/v2/admin/wipe` + CLI `wipe`) with pre-wipe
   SQLite backup, strict 403 rejection for non-admin players, and docked T+0s reset.
4. Live Chrome `/universe` E2E proof: Admin Wipe UI hidden from Captain/Crew & visible only to
   Admin; pure-2D interactive Sol/Local map click-to-select, pan, zoom, recenter (1440x960 & 390x844).
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import tempfile
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from flight_lab.universe.ceres_world import create_ceres_universe, open_ceres_universe
from flight_lab.universe.clock import NS_PER_SECOND
from flight_lab.universe.ephemeris import CATALOGUE_VERSION_CERES, CATALOGUE_VERSION_SOL
from flight_lab.universe.gateway_v2 import PersistentApiGateway

ROOT = Path(__file__).resolve().parents[1]
GODOT_BIN = Path("/home/flax/bin/godot")
CHROME_BIN = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_json(url: str, *, method: str = "GET", token: str | None = None, body: dict | None = None, timeout: float = 10.0) -> tuple[int, dict]:
    headers: dict[str, str] = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")
    req = Request(url, data=data, headers=headers, method=method)
    try:
        with urlopen(req, timeout=timeout) as resp:
            return int(resp.status), json.loads(resp.read().decode("utf-8"))
    except HTTPError as err:
        raw = err.read().decode("utf-8", errors="ignore")
        try:
            parsed = json.loads(raw) if raw else {}
        except Exception:
            parsed = {"raw": raw}
        return int(err.code), parsed


def _wait_ready(port: int, timeout_s: float = 12.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            code, data = _http_json(f"http://127.0.0.1:{port}/ready", timeout=1.0)
            if code == 200 and data.get("ready"):
                return
        except Exception:
            pass
        time.sleep(0.1)
    raise AssertionError(f"PU server on port {port} did not become ready in {timeout_s}s")


class TestPu16MissingDbAndAdminWipe(unittest.TestCase):
    def test_missing_db_serve_and_status_fail_cleanly_without_creating_zombie_file(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            missing_db = Path(td) / "does_not_exist" / "ceres_pu.db"
            port = _free_port()
            proc = subprocess.run(
                ["python3", "-m", "flight_lab.universe_cli", "serve", "--db", str(missing_db), "--port", str(port)],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertEqual(proc.returncode, 2)
            self.assertNotIn("Traceback", proc.stderr)
            self.assertNotIn("KeyError", proc.stderr)
            err_doc = json.loads(proc.stderr)
            self.assertEqual(err_doc["error"], "universe_db_not_found")
            self.assertIn("create", err_doc["hint"])
            # Crucially, serve MUST NOT leave an empty zombie SQLite DB behind!
            self.assertFalse(missing_db.exists())

            st_proc = subprocess.run(
                ["python3", "-m", "flight_lab.universe_cli", "status", "--db", str(missing_db)],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertEqual(st_proc.returncode, 2)
            self.assertFalse(missing_db.exists())

    def test_admin_only_server_wipe_rest_and_offline_cli(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "sol_wipe.db"
            w, toks = create_ceres_universe(db, catalogue_version=CATALOGUE_VERSION_SOL, npc_count=105)
            cap_tok = toks["accounts"]["captain"]["token"]
            crew_tok = toks["accounts"]["crew"]["token"]
            adm_tok = toks["accounts"]["admin"]["token"]
            w.close(clean_shutdown=True)

            port = _free_port()
            srv = subprocess.Popen(
                ["python3", "-m", "flight_lab.universe_cli", "serve", "--db", str(db), "--port", str(port), "--rate", "4"],
                cwd=str(ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                _wait_ready(port)
                base = f"http://127.0.0.1:{port}"
                # Claim & undock hesper_01 so state diverges cleanly from docked T+0s
                c_code, _ = _http_json(
                    f"{base}/api/v2/ships/hesper_01/commands",
                    method="POST",
                    token=cap_tok,
                    body={"command_id": "wipe-test-claim", "session": "acc_captain:test", "command": {"type": "claim", "seat": "helm"}},
                )
                self.assertEqual(c_code, 200)
                u_code, _ = _http_json(
                    f"{base}/api/v2/ships/hesper_01/commands",
                    method="POST",
                    token=cap_tok,
                    body={"command_id": "wipe-test-undock", "session": "acc_captain:test", "command": {"type": "undock"}},
                )
                self.assertEqual(u_code, 200)
                _, st_pre = _http_json(f"{base}/api/v2/ships/hesper_01/state", token=cap_tok)
                self.assertIsNone(st_pre["orbital_state"]["docked_station_id"])
                old_epoch = st_pre["epoch"]

                # Non-admin players (Captain & Crew) MUST get strict 403 admin_required!
                for non_adm_tok in (cap_tok, crew_tok):
                    code_forb, d_forb = _http_json(
                        f"{base}/api/v2/admin/wipe",
                        method="POST",
                        token=non_adm_tok,
                        body={"confirm": "WIPE_UNIVERSE", "catalogue": "sol"},
                    )
                    self.assertEqual(code_forb, 403)
                    self.assertEqual(d_forb.get("error"), "admin_required")

                # Admin without explicit confirm="WIPE_UNIVERSE" gets 400
                code_bad, d_bad = _http_json(
                    f"{base}/api/v2/admin/wipe",
                    method="POST",
                    token=adm_tok,
                    body={"confirm": "nope"},
                )
                self.assertEqual(code_bad, 400)
                self.assertEqual(d_bad.get("error"), "wipe_confirm_required")

                # Admin with confirm="WIPE_UNIVERSE" wipes cleanly, takes backup & respawns docked!
                code_ok, d_ok = _http_json(
                    f"{base}/api/v2/admin/wipe",
                    method="POST",
                    token=adm_tok,
                    body={"confirm": "WIPE_UNIVERSE", "catalogue": "sol", "preserve_credentials": True},
                )
                self.assertEqual(code_ok, 200, d_ok)
                self.assertTrue(d_ok["ok"])
                self.assertTrue(d_ok["wiped"])
                self.assertEqual(d_ok["docked_station_id"], "ceres_low_depot")
                self.assertEqual(d_ok["npc_count"], 105)
                self.assertNotEqual(d_ok["epoch"], old_epoch)
                self.assertTrue(Path(d_ok["backup_path"]).exists())

                # Existing Captain & Crew credentials still authenticate cleanly & see fresh docked ship!
                st_code, st_post = _http_json(f"{base}/api/v2/ships/hesper_01/state", token=cap_tok)
                self.assertEqual(st_code, 200)
                self.assertEqual(st_post["orbital_state"]["docked_station_id"], "ceres_low_depot")
                self.assertEqual(st_post["orbital_state"]["docked_berth_id"], "berth_alpha")
                self.assertAlmostEqual(float(st_post["main_fuel_kg"]), 620.0, places=1)
                cr_code, _ = _http_json(f"{base}/api/v2/ships/hesper_01/state", token=crew_tok)
                self.assertEqual(cr_code, 200)
            finally:
                srv.terminate()
                try:
                    srv.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    srv.kill()
                for pipe in (srv.stdout, srv.stderr):
                    if pipe is not None:
                        pipe.close()

            # Offline CLI wipe (switching cleanly to Ceres local catalogue)
            cli_wipe = subprocess.run(
                [
                    "python3", "-m", "flight_lab.universe_cli", "wipe",
                    "--db", str(db), "--catalogue", "ceres", "--confirm", "WIPE_UNIVERSE",
                ],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(cli_wipe.returncode, 0, cli_wipe.stderr)
            w_out = json.loads(cli_wipe.stdout)
            self.assertTrue(w_out["ok"])
            self.assertEqual(w_out["catalogue_version"], CATALOGUE_VERSION_CERES)
            self.assertEqual(w_out["npc_count"], 0)
            self.assertTrue(Path(w_out["backup_path"]).exists())


@unittest.skipUnless(GODOT_BIN.exists(), "Godot 4.4 binary required")
class TestPu16LiveSolManualHelmAndGodotUi(unittest.TestCase):
    def test_sol_105_npc_transfer_cut_and_live_godot_manual_helm_holds_without_autocut(self) -> None:
        """Reproduces exact UAT scenario: Sol 105 NPCs @ 4x -> plan/approve transfer -> Hard Cut -> Godot arm + fly."""
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "sol_manual.db"
            w, toks = create_ceres_universe(db, catalogue_version=CATALOGUE_VERSION_SOL, npc_count=105)
            cap_tok = toks["accounts"]["captain"]["token"]
            adm_tok = toks["accounts"]["admin"]["token"]
            w.close(clean_shutdown=True)

            port = _free_port()
            srv = subprocess.Popen(
                ["python3", "-m", "flight_lab.universe_cli", "serve", "--db", str(db), "--port", str(port), "--rate", "4"],
                cwd=str(ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                _wait_ready(port)
                base = f"http://127.0.0.1:{port}"
                # Let 105 Sol NPCs start autonomous logistics at 4x just like real UAT
                time.sleep(1.2)
                # Compute & approve transfer from Ceres Low Depot -> Ceres High Depot
                p_code, p_doc = _http_json(
                    f"{base}/api/v2/ships/hesper_01/plans",
                    method="POST",
                    token=cap_tok,
                    body={"dest_station_id": "ceres_high_depot", "dest_berth_id": "berth_alpha", "arrival_mode": "DOCK"},
                )
                self.assertEqual(p_code, 200, p_doc)
                cand = p_doc["candidates"][0]
                a_code, a_doc = _http_json(
                    f"{base}/api/v2/plans/{cand['plan_id']}/approve",
                    method="POST",
                    token=cap_tok,
                    body={"candidate_hash": cand["candidate_hash"], "allow_offline_execution": True, "supersede_existing": True},
                )
                self.assertEqual(a_code, 200, a_doc)
                time.sleep(0.8)  # Let autopilot depart into transit!

                # Kill autopilot via HARD CUT (Flax's exact workflow!)
                cut_code, _ = _http_json(
                    f"{base}/api/v2/plans/{cand['plan_id']}/actions",
                    method="POST",
                    token=cap_tok,
                    body={"action": "cut"},
                )
                self.assertEqual(cut_code, 200)

                # Launch live headless Godot PuClient: claim -> arm -> fly manually for 3.5s, then drop heartbeats to verify watchdog!
                gd = Path(td) / "verify_manual_hold_and_watchdog.gd"
                gd.write_text(f"""extends SceneTree
const PuClient = preload("res://pu_client.gd")
var pu
var t := 0.0
var stage := 0
var inputs_sent := 0
var last_in_us := 0
var armed_at := -1.0
var disarmed_during_hold := false
var dropped_at := -1.0
var watchdog_tripped := false
func _init() -> void:
\tpu = PuClient.new()
\troot.add_child(pu)
\tpu.command_acknowledged.connect(func(ct, res):
\t\tif ct == "arm" and str(res.get("status", "")) == "accepted":
\t\t\tarmed_at = t
\t\t\tpu.send_manual_input({{"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]}})
\t\t\tlast_in_us = Time.get_ticks_usec()
\t\t\tinputs_sent += 1
\t)
\tpu.connect_to_server("http://127.0.0.1:{port}", "{cap_tok}", "hesper_01", "{adm_tok}")
\tpu.set_bridge_active(true)
func _process(delta: float) -> bool:
\tt += delta
\tvar now := Time.get_ticks_usec()
\tif stage == 0 and pu.is_online_fresh() and not pu.latest_raw_state.is_empty():
\t\tpu.claim_helm()
\t\tstage = 1
\telif stage == 1 and pu.is_helm_holder():
\t\tpu.arm_helm()
\t\tstage = 2
\telif stage == 2 and armed_at >= 0.0:
\t\tif not pu.is_armed():
\t\t\tdisarmed_during_hold = true
\t\tif (t - armed_at) < 3.5:
\t\t\tif pu.is_armed() and pu.is_online_fresh() and (now - last_in_us >= 50000):
\t\t\t\tpu.send_manual_input({{"throttle": 0.12, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.15, 0.0]}})
\t\t\t\tlast_in_us = now
\t\t\t\tinputs_sent += 1
\t\telse:
\t\t\tdropped_at = t
\t\t\tstage = 3
\telif stage == 3:
\t\tif not pu.is_armed():
\t\t\twatchdog_tripped = true
\t\t\tprint("RESULT_JSON=" + JSON.stringify({{
\t\t\t\t"ok": (not disarmed_during_hold) and watchdog_tripped and inputs_sent >= 50,
\t\t\t\t"inputs_sent": inputs_sent,
\t\t\t\t"disarmed_during_hold": disarmed_during_hold,
\t\t\t\t"watchdog_tripped": watchdog_tripped,
\t\t\t\t"watchdog_trip_delay_s": snappedf(t - dropped_at, 0.001),
\t\t\t}}))
\t\t\tquit(0)
\t\t\treturn true
\tif t > 9.0:
\t\tprint("RESULT_JSON=" + JSON.stringify({{
\t\t\t"ok": false,
\t\t\t"stage": stage,
\t\t\t"inputs_sent": inputs_sent,
\t\t\t"disarmed_during_hold": disarmed_during_hold,
\t\t\t"watchdog_tripped": watchdog_tripped,
\t\t}}))
\t\tquit(1)
\t\treturn true
\treturn false
""")
                res = subprocess.run(
                    [str(GODOT_BIN), "--headless", "--path", "cockpit", "--script", str(gd)],
                    cwd=str(ROOT),
                    capture_output=True,
                    text=True,
                    timeout=25,
                )
                self.assertEqual(res.returncode, 0, f"stdout={res.stdout}\nstderr={res.stderr}")
                marker = [ln for ln in res.stdout.splitlines() if ln.startswith("RESULT_JSON=")]
                self.assertTrue(marker, res.stdout)
                parsed = json.loads(marker[-1].split("=", 1)[1])
                self.assertTrue(parsed["ok"], parsed)
                self.assertFalse(parsed["disarmed_during_hold"], parsed)
                self.assertGreaterEqual(parsed["inputs_sent"], 50, parsed)
                self.assertTrue(parsed["watchdog_tripped"], parsed)
                self.assertLess(parsed["watchdog_trip_delay_s"], 1.0, parsed)
            finally:
                srv.terminate()
                try:
                    srv.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    srv.kill()
                for pipe in (srv.stdout, srv.stderr):
                    if pipe is not None:
                        pipe.close()

    def test_godot_exterior_camera_and_2d_map_ui_suite(self) -> None:
        res = subprocess.run(
            [str(GODOT_BIN), "--headless", "--path", "cockpit", "--script", "res://tests/test_pu16_uat_fixes.gd"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=25,
        )
        self.assertEqual(res.returncode, 0, f"stdout={res.stdout}\nstderr={res.stderr}")
        self.assertIn("PU16_UAT_GODOT_PASS", res.stdout)


@unittest.skipUnless(CHROME_BIN is not None, "Chrome/Chromium required for Web UI E2E")
class TestPu16WebUniverseBrowser(unittest.TestCase):
    def test_web_admin_wipe_visibility_and_interactive_2d_sol_map(self) -> None:
        import base64
        import os
        from tools.tactical_browser_smoke import chrome as cdp_chrome

        cap_dir = os.environ.get("PU16_CAPTURE_DIR", "").strip()
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "sol_web.db"
            w, toks = create_ceres_universe(db, catalogue_version=CATALOGUE_VERSION_SOL, npc_count=105)
            cap_tok = toks["accounts"]["captain"]["token"]
            adm_tok = toks["accounts"]["admin"]["token"]
            w.close(clean_shutdown=True)

            port = _free_port()
            srv = subprocess.Popen(
                ["python3", "-m", "flight_lab.universe_cli", "serve", "--db", str(db), "--port", str(port), "--rate", "1"],
                cwd=str(ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                _wait_ready(port)
                base = f"http://127.0.0.1:{port}"
                _http_json(
                    f"{base}/api/v2/ships/hesper_01/commands",
                    method="POST",
                    token=cap_tok,
                    body={"command_id": "web-pre-claim", "session": "acc_captain:web", "command": {"type": "claim", "seat": "helm"}},
                )
                _http_json(
                    f"{base}/api/v2/ships/hesper_01/commands",
                    method="POST",
                    token=cap_tok,
                    body={"command_id": "web-pre-undock", "session": "acc_captain:web", "command": {"type": "undock"}},
                )

                async def _run_browser() -> None:
                    async with cdp_chrome(CHROME_BIN, Path(td), "pu16-web") as browser:
                        await browser.call("Emulation.setDeviceMetricsOverride", width=1440, height=960, deviceScaleFactor=1, mobile=False)
                        # 1. Captain session (even with admin_token alongside): Boss-mode Wipe UI MUST stay hidden!
                        await browser.navigate(f"{base}/universe#token={cap_tok}&admin_token={adm_tok}&ship=hesper_01")
                        await browser.wait(
                            "Boolean(document.getElementById('puDestSelect')?.options?.length > 1) && Boolean(window.__puMapState)",
                            "Captain /universe loaded Sol catalogue & map",
                            timeout=15.0,
                        )
                        cap_check = await browser.evaluate("""(() => {
                          const wipeBox = document.getElementById('puAdminWipeBox');
                          const overflowX = document.documentElement.scrollWidth - window.innerWidth;
                          const boxes = Array.isArray(window.__puCanvasLabelBoxes) ? window.__puCanvasLabelBoxes : [];
                          let overlaps = 0;
                          for (let i = 0; i < boxes.length; i++) {
                            for (let j = i + 1; j < boxes.length; j++) {
                              const a = boxes[i], b = boxes[j];
                              if (!(a.x + a.w <= b.x || b.x + b.w <= a.x || a.y + a.h <= b.y || b.y + b.h <= a.y)) overlaps++;
                            }
                          }
                          return { wipeHidden: wipeBox ? wipeBox.hidden : null, overflowX, overlaps };
                        })()""")
                        self.assertTrue(cap_check["wipeHidden"], f"Wipe UI must be hidden from Captain player UI: {cap_check}")
                        self.assertLessEqual(cap_check["overflowX"], 0, cap_check)
                        self.assertEqual(cap_check["overlaps"], 0, cap_check)

                        # 2. Switch to 2D SOL map -> zoom (+) -> drag pan -> click Mars to select -> capture -> RECENTER!
                        await browser.evaluate("""(() => {
                          const sel = document.getElementById('puMapScaleSelect');
                          sel.value = 'SOL';
                          sel.dispatchEvent(new Event('change'));
                          document.getElementById('puMapZoomInBtn').click();
                          document.getElementById('puMapZoomInBtn').click();
                        })()""")
                        await asyncio.sleep(0.2)
                        map_res = await browser.evaluate("""(() => {
                          const c = document.getElementById('ceresCanvas');
                          const r = c.getBoundingClientRect();
                          const zAfterBtn = window.__puMapState.zoom;
                          c.dispatchEvent(new PointerEvent('pointerdown', {button: 0, pointerId: 1, clientX: r.left + 200, clientY: r.top + 200, bubbles: true}));
                          c.dispatchEvent(new PointerEvent('pointermove', {button: 0, pointerId: 1, clientX: r.left + 265, clientY: r.top + 170, bubbles: true}));
                          c.dispatchEvent(new PointerEvent('pointerup', {button: 0, pointerId: 1, clientX: r.left + 265, clientY: r.top + 170, bubbles: true}));
                          const panAfterDrag = { x: window.__puMapState.panX, y: window.__puMapState.panY };
                          const mars = (window.__puMapState.hitTargets || []).find(t => t.bodyId === 'mars');
                          if (mars) {
                            c.dispatchEvent(new PointerEvent('pointerdown', {button: 0, pointerId: 2, clientX: r.left + mars.x, clientY: r.top + mars.y, bubbles: true}));
                            c.dispatchEvent(new PointerEvent('pointerup', {button: 0, pointerId: 2, clientX: r.left + mars.x, clientY: r.top + mars.y, bubbles: true}));
                          }
                          return { zAfterBtn, panAfterDrag, hasMars: Boolean(mars), destAfterMarsClick: document.getElementById('puDestSelect')?.value || '' };
                        })()""")
                        self.assertGreater(map_res["zAfterBtn"], 1.5, map_res)
                        self.assertGreater(abs(map_res["panAfterDrag"]["x"]), 40, map_res)
                        self.assertTrue(map_res["hasMars"], map_res)
                        self.assertIn("mars", map_res["destAfterMarsClick"].lower(), map_res)

                        if cap_dir:
                            Path(cap_dir).mkdir(parents=True, exist_ok=True)
                            shot = await browser.call("Page.captureScreenshot", format="png")
                            (Path(cap_dir) / "pu16_web_sol_2d_map_captain.png").write_bytes(base64.b64decode(shot["data"]))

                        await browser.evaluate("document.getElementById('puMapRecenterBtn').click()")
                        after_rec = await browser.evaluate("({zoom: window.__puMapState.zoom, panX: window.__puMapState.panX, panY: window.__puMapState.panY})")
                        self.assertAlmostEqual(after_rec["zoom"], 1.0, places=3)
                        self.assertAlmostEqual(after_rec["panX"], 0.0, places=1)

                        # 3. Mobile 390x844 zero horizontal overflow
                        await browser.call("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=2, mobile=True)
                        await asyncio.sleep(0.25)
                        mob_ov = await browser.evaluate("document.documentElement.scrollWidth - window.innerWidth")
                        self.assertLessEqual(mob_ov, 0, f"Mobile horizontal overflow: {mob_ov}")

                        # 4. Boss Mode / Admin session: #puAdminWipeBox MUST be visible & wipe via confirmation modal!
                        await browser.call("Emulation.setDeviceMetricsOverride", width=1440, height=960, deviceScaleFactor=1, mobile=False)
                        await browser.navigate(f"{base}/universe#token={adm_tok}&admin_token={adm_tok}")
                        await browser.wait(
                            "document.getElementById('puAdminWipeBox') && document.getElementById('puAdminWipeBox').hidden === false",
                            "Boss Mode Admin Wipe UI became visible for Admin account",
                            timeout=15.0,
                        )
                        await browser.evaluate("document.getElementById('puAdminWipeBox').scrollIntoView({block: 'center'})")
                        await asyncio.sleep(0.15)
                        if cap_dir:
                            shot_adm = await browser.call("Page.captureScreenshot", format="png")
                            (Path(cap_dir) / "pu16_web_boss_admin_wipe.png").write_bytes(base64.b64decode(shot_adm["data"]))
                        await browser.evaluate("document.getElementById('puWipeServerBtn').click()")
                        await browser.wait("document.getElementById('puConfirmDialog').open === true", "Wipe confirm modal opened", timeout=5.0)
                        if cap_dir:
                            shot_dlg = await browser.call("Page.captureScreenshot", format="png")
                            (Path(cap_dir) / "pu16_web_boss_wipe_dialog.png").write_bytes(base64.b64decode(shot_dlg["data"]))
                        await browser.evaluate("document.getElementById('puConfirmOkBtn').click()")
                        await browser.wait(
                            "(document.getElementById('puAdminMsg')?.textContent || '').includes('SERVER WIPED')",
                            "Admin server wipe completed cleanly",
                            timeout=15.0,
                        )
                        self.assertEqual(browser.errors, [], browser.errors)

                asyncio.run(_run_browser())
                _, st_after = _http_json(f"{base}/api/v2/ships/hesper_01/state", token=cap_tok)
                self.assertEqual(st_after["orbital_state"]["docked_station_id"], "ceres_low_depot")
            finally:
                srv.terminate()
                try:
                    srv.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    srv.kill()
                for pipe in (srv.stdout, srv.stderr):
                    if pipe is not None:
                        pipe.close()


if __name__ == "__main__":
    unittest.main()
