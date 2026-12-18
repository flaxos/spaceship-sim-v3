"""PU-13 Pre-Release Hardening: Independent Physics, Authority, Hybrid Lazy-Horizon, Mobile Label & Packaging Audit."""
from __future__ import annotations

import asyncio
import json
import math
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from flight_lab.motion import add, norm, sub
from flight_lab.universe.ceres_world import create_ceres_universe, create_sol_universe
from flight_lab.universe.clock import NS_PER_SECOND
from flight_lab.universe.engineering import ShipEngineeringState
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from flight_lab.universe.propulsion import get_propulsion_profile
from flight_lab.universe.scheduler import HybridShipNode
from flight_lab.ws_client import AsyncWsClient
from tools.package_release import _iter_dist_files, _launch_scripts
from tools.tactical_browser_smoke import chrome


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _find_chrome() -> str | None:
    for cand in ("google-chrome", "chromium", "chromium-browser"):
        found = shutil.which(cand)
        if found:
            return found
    return None


def _req(url: str, *, method: str = "GET", token: str | None = None, payload: dict | None = None) -> tuple[int, dict]:
    headers: dict[str, str] = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    req = Request(url, data=data, headers=headers, method=method)
    try:
        with urlopen(req, timeout=10.0) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else {}
    except HTTPError as err:
        raw = err.read().decode("utf-8")
        return err.code, json.loads(raw) if raw else {}


class PU13ReleaseHardeningTests(unittest.TestCase):
    def test_physics_broadphase_cross_body_epoch_skew_chronology_and_reparent_burn(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "phys_audit.db"
            w, _ = create_sol_universe(db, universe_id="phys_audit", seed=931, npc_count=0)
            try:
                sched = w.scheduler
                prof = get_propulsion_profile("ceres_courier_ntr")
                mu_ceres = w.catalogue.bodies["ceres"].gm_m3_s2
                r_ceres_sol = w.catalogue.body_state_sol("ceres", 10 * NS_PER_SECOND)

                # 1. Cross-body epoch-skewed collision: A in BCI:ceres @ t=0, B in BCI:sol @ t=10s
                # Place A near Ceres outer edge, compute its SOL state at t=10s, and place B 200 m away closing at 20 m/s
                node_a = HybridShipNode(
                    ship_id="xb_a", primary_body_id="ceres", epoch_ns=0,
                    position_m=(5_000_000.0, 0.0, 0.0),
                    velocity_mps=(0.0, math.sqrt(mu_ceres / 5_000_000.0), 0.0),
                    fidelity="COAST_ANALYTIC", profile=prof, engineering=ShipEngineeringState(),
                )
                sched.add_node(node_a)
                # Propagate A in Ceres frame to 10s to get exact SOL position/velocity at t=10s
                from flight_lab.universe.astrodynamics import propagate_universal
                pa10 = propagate_universal(node_a.position_m, node_a.velocity_mps, 10.0, mu_ceres)
                a10_sol_r = add(r_ceres_sol.position_m, pa10.r)
                a10_sol_v = add(r_ceres_sol.velocity_mps, pa10.v)

                node_b = HybridShipNode(
                    ship_id="xb_b", primary_body_id="sol", epoch_ns=10 * NS_PER_SECOND,
                    position_m=(a10_sol_r[0] + 200.0, a10_sol_r[1], a10_sol_r[2]),
                    velocity_mps=(a10_sol_v[0] - 25.0, a10_sol_v[1], a10_sol_v[2]),
                    fidelity="COAST_ANALYTIC", profile=prof, engineering=ShipEngineeringState(),
                )
                sched.add_node(node_b)
                hits = sched._detect_swept_pair_encounters(25 * NS_PER_SECOND)
                xb_hits = [h for h in hits if {h[2], h[3]} == {"xb_a", "xb_b"}]
                self.assertTrue(xb_hits, f"Expected cross-body epoch-skewed collision, got {hits}")
                self.assertEqual(xb_hits[0][1], "collision")

                # 2. Absolute chronological ordering across staggered-epoch pairs:
                # Pair late: epoch 20s, collides at +2s => abs 22s
                # Pair early: epoch 0s, collides at +5s => abs 5s (MUST sort BEFORE abs 22s!)
                sched.nodes.clear()
                r0 = 800_000.0
                vc = math.sqrt(mu_ceres / r0)
                sched.add_node(HybridShipNode(
                    ship_id="p_late_1", primary_body_id="ceres", epoch_ns=20 * NS_PER_SECOND,
                    position_m=(r0, 0.0, 0.0), velocity_mps=(0.0, vc, 0.0),
                    fidelity="COAST_ANALYTIC", profile=prof, engineering=ShipEngineeringState(),
                ))
                sched.add_node(HybridShipNode(
                    ship_id="p_late_2", primary_body_id="ceres", epoch_ns=20 * NS_PER_SECOND,
                    position_m=(r0, 120.0, 0.0), velocity_mps=(0.0, vc - 60.0, 0.0),
                    fidelity="COAST_ANALYTIC", profile=prof, engineering=ShipEngineeringState(),
                ))
                sched.add_node(HybridShipNode(
                    ship_id="p_early_1", primary_body_id="ceres", epoch_ns=0,
                    position_m=(-r0, 0.0, 0.0), velocity_mps=(0.0, -vc, 0.0),
                    fidelity="COAST_ANALYTIC", profile=prof, engineering=ShipEngineeringState(),
                ))
                sched.add_node(HybridShipNode(
                    ship_id="p_early_2", primary_body_id="ceres", epoch_ns=0,
                    position_m=(-r0, -250.0, 0.0), velocity_mps=(0.0, -vc + 50.0, 0.0),
                    fidelity="COAST_ANALYTIC", profile=prof, engineering=ShipEngineeringState(),
                ))
                ordered = sched._detect_swept_pair_encounters(30 * NS_PER_SECOND)
                self.assertGreaterEqual(len(ordered), 2, ordered)
                self.assertEqual({ordered[0][2], ordered[0][3]}, {"p_early_1", "p_early_2"}, ordered)

                # Advance all and verify promotion_reasons tracks collision promotions cleanly
                sched.advance_all(30 * NS_PER_SECOND)
                self.assertGreaterEqual(sched.promotion_reasons.get("collision", 0), 1, sched.promotion_reasons)

                # 3. Powered sweep across Hill-sphere reparenting: must NEVER trigger false collision from origin mix!
                sched.nodes.clear()
                ceres_sv0 = w.catalogue.body_state_sol("ceres", 0)
                ceres_sv1 = w.catalogue.body_state_sol("ceres", 10 * NS_PER_SECOND)
                # Ship 'reparent_ship' starts in BCI:ceres at (1e7, 0, 0) and reparents to BCI:sol at t=10s
                n_rep = HybridShipNode(
                    ship_id="reparent_ship", primary_body_id="sol", epoch_ns=10 * NS_PER_SECOND,
                    position_m=add(ceres_sv1.position_m, (1.01e7, 0.0, 0.0)),
                    velocity_mps=ceres_sv1.velocity_mps,
                    fidelity="POWERED", profile=prof, engineering=ShipEngineeringState(),
                )
                # Ship 'far_sol_ship' is near Sol origin (1e7, 0, 0) — > 4e11 m away from Ceres!
                # Without start_bodies SOL_ICRF normalization, raw local coords (1e7,0,0) - (1e7,0,0) == 0 -> false collision!
                n_far = HybridShipNode(
                    ship_id="far_sol_ship", primary_body_id="sol", epoch_ns=10 * NS_PER_SECOND,
                    position_m=(1.0e7, 0.0, 0.0), velocity_mps=(0.0, 1000.0, 0.0),
                    fidelity="COAST_ANALYTIC", profile=prof, engineering=ShipEngineeringState(),
                )
                sched.add_node(n_rep)
                sched.add_node(n_far)
                false_hits = sched.sweep_powered_pairs(
                    start_positions={"reparent_ship": (1.0e7, 0.0, 0.0), "far_sol_ship": (1.0e7, 0.0, 0.0)},
                    start_velocities={"reparent_ship": (0.0, 0.0, 0.0), "far_sol_ship": (0.0, 1000.0, 0.0)},
                    t0_ns=0,
                    t1_ns=10 * NS_PER_SECOND,
                    powered_ids={"reparent_ship"},
                    start_bodies={"reparent_ship": "ceres", "far_sol_ship": "sol"},
                )
                self.assertEqual(false_hits, [], f"Mismatched primary body frames caused false collision: {false_hits}")
            finally:
                w.close(clean_shutdown=True)

    def test_independent_security_authority_secret_redaction_and_lazy_parity_audit(self) -> None:
        async def _run() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                db = Path(tmp) / "sec_audit.db"
                w, toks = create_ceres_universe(db, universe_id="sec_audit", seed=932)
                cap_tok = toks["accounts"]["captain"]["token"]
                crew_tok = toks["accounts"]["crew"]["token"]
                adm_tok = toks["accounts"]["admin"]["token"]
                inv = w.auth.create_invitation("acc_admin", target_role="MEMBER")
                raw_invite = inv["invite_code"]
                red = w.auth.redeem_invitation(raw_invite, account_id="acc_new", display_name="New Mate")
                new_tok = red["token"]
                rot = w.auth.rotate_credential("acc_new")
                rot_tok = rot["token"]
                w.runtime.start()
                w.persist(clean_shutdown=False, create_checkpoint=True)

                gw = PersistentApiGateway(
                    w.runtime, w.store, w.auth, w.catalogue, port=0,
                    recovery_mgr=w.recovery,
                    planner_handler=w.autonomy.request_transfer_plans,
                    autonomy_handler=w.autonomy,
                    service_handler=w.services,
                    comms_handler=w.comms,
                    logistics_handler=w.logistics,
                    metrics_handler=w.collect_operational_metrics,
                )
                host, port = await gw.start()
                base = f"http://{host}:{port}"
                try:
                    # 1. Verify zero plaintext secrets in SQLite tables or /api/v2/admin/metrics
                    st_m, m_doc = await asyncio.to_thread(_req, f"{base}/api/v2/admin/metrics", token=adm_tok)
                    self.assertEqual(st_m, 200)
                    metrics_blob = json.dumps(m_doc)
                    secrets_all = [cap_tok, crew_tok, adm_tok, raw_invite, new_tok, rot_tok]
                    for sec in secrets_all:
                        self.assertNotIn(sec, metrics_blob)

                    # Inspect every SQLite row text across tables for secret leakage
                    with sqlite3.connect(str(db)) as conn:
                        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
                        for tbl in tables:
                            rows = conn.execute(f"SELECT * FROM {tbl}").fetchall()
                            blob = str(rows)
                            for sec in secrets_all:
                                self.assertNotIn(sec, blob, f"Plaintext secret leaked in table {tbl}")

                    # 2. Verify DELETE /grants/{grant_id} holds crew-approved plan, vacates Helm seat & emits WS subscription_revoked!
                    st_p, pl = await asyncio.to_thread(
                        _req, f"{base}/api/v2/ships/hesper_01/plans",
                        method="POST", token=crew_tok,
                        payload={"dest_station_id": "ceres_high_depot", "dest_berth_id": "berth_alpha"},
                    )
                    self.assertEqual(st_p, 200, pl)
                    bal = next(c for c in pl["candidates"] if c["profile_name"] == "BALANCED")
                    st_ap, ap = await asyncio.to_thread(
                        _req, f"{base}/api/v2/plans/{bal['plan_id']}/approve",
                        method="POST", token=crew_tok,
                        payload={"candidate_hash": bal["candidate_hash"], "allow_offline_execution": True},
                    )
                    self.assertEqual(st_ap, 200, ap)
                    st_cl, _ = await asyncio.to_thread(
                        _req, f"{base}/api/v2/ships/hesper_01/commands",
                        method="POST", token=crew_tok,
                        payload={"command_id": "sec-claim", "session": "acc_crew:audit", "command": {"type": "claim", "seat": "helm"}},
                    )
                    self.assertEqual(st_cl, 200)

                    ws_crew = AsyncWsClient(host, port, path="/ws/v2/stream")
                    self.assertEqual(await ws_crew.connect(origin=base), 101)
                    await ws_crew.recv_json(timeout=3.0)
                    await ws_crew.send_json({"type": "auth", "token": crew_tok})
                    await ws_crew.recv_json(timeout=3.0)
                    await ws_crew.send_json({"type": "subscribe", "ship_id": "hesper_01"})
                    await ws_crew.recv_json(timeout=3.0)

                    st_gl, gl = await asyncio.to_thread(_req, f"{base}/api/v2/ships/hesper_01/grants", token=cap_tok)
                    self.assertEqual(st_gl, 200)
                    crew_grants = [g for g in gl["grants"] if g["account_id"] == "acc_crew"]
                    self.assertTrue(crew_grants)
                    for cg in crew_grants:
                        st_del, _ = await asyncio.to_thread(
                            _req, f"{base}/api/v2/ships/hesper_01/grants/{cg['grant_id']}",
                            method="DELETE", token=cap_tok,
                        )
                        self.assertEqual(st_del, 200)

                    ws_ev = await ws_crew.recv_json(timeout=3.0)
                    self.assertEqual(ws_ev.get("type"), "subscription_revoked", ws_ev)
                    await ws_crew.close()

                    mp = w.autonomy.plans[bal["plan_id"]]
                    self.assertEqual(mp.status, "HOLDING")
                    actor = w.runtime.registry.get("hesper_01").actor
                    self.assertIsNone(actor.pilot.seats["helm"])
                finally:
                    await gw.close()
                    w.close(clean_shutdown=True)

                # 3. Hybrid lazy-horizon vs eager parity on 50-ship fleet across 60 live 60Hz ticks + persist()
                db_a = Path(tmp) / "lazy_a.db"
                db_b = Path(tmp) / "eager_b.db"
                wa, _ = create_sol_universe(db_a, universe_id="par_a", seed=933, npc_count=0)
                wb, _ = create_sol_universe(db_b, universe_id="par_b", seed=933, npc_count=0)
                try:
                    mu_sol = wa.catalogue.bodies["sol"].gm_m3_s2
                    prof_ntr = get_propulsion_profile("ceres_courier_ntr")
                    for idx in range(45):
                        sid = f"par_cst_{idx:03d}"
                        r_m = 2.0e11 + idx * 5.0e8
                        v_m = math.sqrt(mu_sol / r_m)
                        ang = idx * 0.4
                        pos = (r_m * math.cos(ang), r_m * math.sin(ang), 0.0)
                        vel = (-v_m * math.sin(ang), v_m * math.cos(ang), 0.0)
                        for ww in (wa, wb):
                            ww.runtime.spawn_ship(sid, "lab_courier", owner_account_id="acc_captain", position_m=list(pos), velocity_mps=list(vel), frame_id="BCI:sol")
                            ww.scheduler.add_node(HybridShipNode(ship_id=sid, primary_body_id="sol", epoch_ns=0, position_m=pos, velocity_mps=vel, fidelity="COAST_ANALYTIC", profile=prof_ntr, engineering=ShipEngineeringState()))
                    wa.runtime.start()
                    wb.runtime.start()
                    # World A uses 60 individual 1/60s live ticks (lazy hybrid); World B advances 1.0 s eagerly
                    for _ in range(60):
                        wa.advance_by_seconds(1.0 / 60.0)
                    wb.advance_by_seconds(1.0)
                    wa.persist(clean_shutdown=False, create_checkpoint=False)
                    # After persist(), every node in World A must be synchronized to exact clock.sim_time_ns!
                    self.assertEqual(wa.runtime.clock.sim_time_ns, wb.runtime.clock.sim_time_ns)
                    for sid in ("hesper_01", "par_cst_000", "par_cst_044"):
                        na = wa.scheduler.nodes[sid]
                        nb = wb.scheduler.nodes[sid]
                        self.assertEqual(na.epoch_ns, wa.runtime.clock.sim_time_ns)
                        self.assertLess(norm(sub(na.position_m, nb.position_m)), 1e-3, sid)
                        self.assertLess(norm(sub(na.velocity_mps, nb.velocity_mps)), 1e-6, sid)
                finally:
                    wa.close(clean_shutdown=True)
                    wb.close(clean_shutdown=True)

        asyncio.run(_run())

    def test_mobile_and_desktop_canvas_zero_label_overlap_and_pu_bundle_manifest(self) -> None:
        # 1. Verify release tarball file iterator includes Web Cockpit, OpenAPI v2, Runbook & PU launcher scripts
        bundled = {rel for _, rel in _iter_dist_files()}
        self.assertIn("web_cockpit/universe.html", bundled)
        self.assertIn("web_cockpit/js/pages/universe.js", bundled)
        self.assertIn("docs/openapi_v2.json", bundled)
        self.assertIn("docs/persistent/PU_OPERATIONS_RUNBOOK.md", bundled)
        scripts = _launch_scripts("1.0.0-rc1")
        self.assertIn("run_universe_server.sh", scripts)
        self.assertIn("run_universe_server.bat", scripts)

        # 2. Verify zero orbital canvas label overlap at 1440x960 desktop AND 390x844 mobile co-orbital undock
        chrome_bin = _find_chrome()
        self.assertIsNotNone(chrome_bin, "Chrome executable required for PU-13 mobile/desktop label audit")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            db = tmp_dir / "sol_ui.db"
            tok_file = tmp_dir / "tokens.json"
            port = _free_port()
            subprocess.run(
                [
                    sys.executable, "-m", "flight_lab.universe_cli", "create",
                    "--db", str(db), "--universe-id", "sol_ui_13",
                    "--catalogue", "sol", "--out-tokens", str(tok_file),
                ],
                cwd=ROOT, capture_output=True, text=True, check=True, timeout=30,
            )
            toks = json.loads(tok_file.read_text(encoding="utf-8"))
            cap_tok = toks["accounts"]["captain"]["token"]
            crew_tok = toks["accounts"]["crew"]["token"]
            proc = subprocess.Popen(
                [
                    sys.executable, "-m", "flight_lab.universe_cli", "serve",
                    "--db", str(db), "--universe-id", "sol_ui_13",
                    "--port", str(port), "--rate", "4",
                ],
                cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            )
            base = f"http://127.0.0.1:{port}"
            proof_dir = ROOT / "build" / "pu13-mobile-proof"
            proof_dir.mkdir(parents=True, exist_ok=True)
            try:
                deadline = time.monotonic() + 15.0
                ready_ok = False
                while time.monotonic() < deadline:
                    try:
                        sc, body = _req(f"{base}/ready")
                        if sc == 200 and body.get("ready"):
                            ready_ok = True
                            break
                    except Exception:
                        pass
                    time.sleep(0.1)
                self.assertTrue(ready_ok, "Sol server failed to become READY")
                # Approve BALANCED transfer so HESPER_01 undocks right next to CERES LOW DEPOT at 0°
                st_p, pl = _req(
                    f"{base}/api/v2/ships/hesper_01/plans", method="POST", token=cap_tok,
                    payload={"dest_station_id": "ceres_high_depot", "dest_berth_id": "berth_alpha"},
                )
                self.assertEqual(st_p, 200, pl)
                bal = next(c for c in pl["candidates"] if c["profile_name"] == "BALANCED")
                st_ap, _ = _req(
                    f"{base}/api/v2/plans/{bal['plan_id']}/approve", method="POST", token=cap_tok,
                    payload={"candidate_hash": bal["candidate_hash"], "allow_offline_execution": True},
                )
                self.assertEqual(st_ap, 200)
                time.sleep(0.4)

                async def _check_viewports() -> None:
                    for label, w_px, h_px, tok, touch in (
                        ("desktop_1440x960", 1440, 960, cap_tok, False),
                        ("mobile_390x844", 390, 844, crew_tok, True),
                    ):
                        async with chrome(chrome_bin, proof_dir, f"pu13_{label}") as br:
                            if touch:
                                br.touch = True
                            await br.call(
                                "Emulation.setDeviceMetricsOverride",
                                width=w_px, height=h_px, deviceScaleFactor=(2 if touch else 1), mobile=touch,
                            )
                            if touch:
                                await br.call("Emulation.setTouchEmulationEnabled", enabled=True)
                            await br.navigate(f"{base}/universe#token={tok}&ship=hesper_01")
                            await br.wait(
                                "Array.isArray(window.__puCanvasLabelBoxes) && window.__puCanvasLabelBoxes.length >= 4",
                                f"{label} canvas labels drawn",
                            )
                            res = await br.evaluate("""(() => {
                                const c = document.querySelector('#ceresCanvas');
                                const r = c.getBoundingClientRect();
                                const boxes = window.__puCanvasLabelBoxes || [];
                                const overlaps = [];
                                for (let i = 0; i < boxes.length; i++) {
                                    for (let j = i + 1; j < boxes.length; j++) {
                                        const a = boxes[i], b = boxes[j];
                                        if (!(a.x + a.w <= b.x || b.x + b.w <= a.x || a.y + a.h <= b.y || b.y + b.h <= a.y)) {
                                            overlaps.push([a.text, b.text, a, b]);
                                        }
                                    }
                                }
                                const clipped = boxes.filter(b => b.x < 0 || b.y < 0 || b.x + b.w > r.width + 1 || b.y + b.h > r.height + 1);
                                return {sw: document.documentElement.scrollWidth, iw: innerWidth, count: boxes.length, overlaps, clipped};
                            })()""")
                            self.assertLessEqual(res["sw"], w_px, f"{label} horizontal overflow: {res}")
                            self.assertEqual(res["overlaps"], [], f"{label} canvas label overlap: {res}")
                            self.assertEqual(res["clipped"], [], f"{label} canvas label clipped: {res}")
                            await br.screenshot(proof_dir / f"pu13_web_{label}.png")

                asyncio.run(_check_viewports())
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=8.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                if proc.stdout:
                    proc.stdout.close()
                if proc.stderr:
                    proc.stderr.close()


if __name__ == "__main__":
    unittest.main()
