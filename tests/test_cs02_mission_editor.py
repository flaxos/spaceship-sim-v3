"""CS-02 Creation Suite · Visual Mission & Encounter Editor Verification (ADR-096):
1. 1:1 physical oriented-box spawn clearance & auto-deconfliction, planetoid surface collision &
   circular Keplerian orbit solver, raw underscore sanitization, campaign duplicate-berth & short-hail
   loophole rejection, hull capability verification, stock scenario immutability, and 50/50 stock
   scenario 10-tick round-trip certification.
2. End-to-end custom CS-01 ship inside a custom CS-02 orbital combat scenario (30-tick Simulation,
   is_valid_scenario, audit_scenarios --include-custom, /api/v2/creator/missions/* REST & PU ADMIN RBAC).
3. Live headless Chrome CDP E2E on /creator#suite=cs02 at 1440x960 desktop & 390x844 mobile
   (<= 2 px horizontal overflow, preset switching, stock clone, CS-01 custom hull assignment,
   circular orbit snap, 10-tick Wire budget certification & overlay save).
"""
from __future__ import annotations

import asyncio
import copy
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from flight_lab.creation import (
    ContentRegistry,
    build_preset_mission,
    compute_circular_orbit_state,
    dispatch_creator_api,
    evaluate_mission_design,
    evaluate_shipyard_design,
)
from flight_lab.creation.studio_server import CreatorStudioServer as StudioServer
from flight_lab.motion import norm
from flight_lab.scenarios import VALID_SCENARIOS, is_valid_scenario, list_all_scenarios, load_scenario
from flight_lab.simulation import Simulation
from flight_lab.universe.ceres_world import create_sol_universe
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from tools.tactical_browser_smoke import chrome as cdp_chrome


REPO_ROOT = Path(__file__).resolve().parents[1]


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


class TestCs02MissionEditor(unittest.TestCase):
    def test_linter_clearance_orbits_capabilities_immutability_and_50_stock_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            with patch.dict(os.environ, {"SSV3_CONTENT_DIR": td}):
                reg = ContentRegistry(td)

                # 1. Ship-to-ship 1:1 oriented-box spawn overlap rejected, auto_deconflict resolves cleanly
                fleet_doc = build_preset_mission("squadron_2v2", "custom_overlap_check")
                fleet_doc["ships"][1]["position_m"] = [
                    fleet_doc["ships"][0]["position_m"][0] + 10.0,
                    fleet_doc["ships"][0]["position_m"][1] + 2.0,
                    0.0,
                ]
                with self.assertRaisesRegex(ValueError, "hull_spawn_overlap"):
                    evaluate_mission_design(fleet_doc, registry=reg, run_10_tick_sim=False, auto_deconflict=False)

                fixed_ov = evaluate_mission_design(fleet_doc, registry=reg, run_10_tick_sim=True, auto_deconflict=True)
                self.assertTrue(fixed_ov["valid"])
                self.assertGreater(fixed_ov["metrics"]["min_spawn_clearance_m"], 0.0)
                self.assertLessEqual(fixed_ov["metrics"]["raw_snapshot_bytes"], 15000)

                # 2. Planetoid surface collision (< 1.02 * R) rejected + Keplerian circular orbit snap verified
                orb = build_preset_mission("orbital_dock", "custom_orbit_check")
                body = orb["gravity_sources"][0]  # radius 1,500 m at [0, 0, 0]
                orb_inside = copy.deepcopy(orb)
                orb_inside["ship"]["position_m"] = [1200.0, 0.0, 0.0]  # dist = 1200 m < 1.02 * 1500 m!
                with self.assertRaisesRegex(ValueError, "spawn_inside_gravity_body"):
                    evaluate_mission_design(orb_inside, registry=reg, run_10_tick_sim=False)

                r_expected = 15000.0
                snap_orb = compute_circular_orbit_state(
                    body,
                    orbit_radius_m=r_expected,
                    phase_deg=90.0,
                    inclination_deg=0.0,
                    prograde=True,
                )
                v_expected = math.sqrt(float(body["mu"]) / r_expected)
                self.assertAlmostEqual(snap_orb["orbital_speed_mps"], v_expected, places=3)
                self.assertAlmostEqual(norm(tuple(snap_orb["velocity_mps"])), v_expected, places=3)

                # 3. Raw underscore sanitization in briefing / role_hint / win_conditions / loss_conditions
                raw_txt = build_preset_mission("orbital_dock", "custom_underscore_clean")
                raw_txt["briefing"] = "Dock at berth_alpha near ceres_low_depot."
                raw_txt["role_hint"] = "helm_pilot aligns to dock_collar."
                raw_txt["win_conditions"] = ["Hard-latch onto berth_alpha"]
                raw_txt["loss_conditions"] = ["Hull loss at ceres_low_depot"]
                ev_txt = evaluate_mission_design(raw_txt, registry=reg, run_10_tick_sim=False)
                self.assertTrue(ev_txt["valid"])
                norm_doc = ev_txt["resolved"]
                for fld in ("briefing", "role_hint"):
                    self.assertNotIn("_", norm_doc[fld], norm_doc[fld])
                self.assertTrue(all("_" not in s for s in norm_doc["win_conditions"]), norm_doc["win_conditions"])
                self.assertTrue(all("_" not in s for s in norm_doc["loss_conditions"]), norm_doc["loss_conditions"])

                # 4. Campaign duplicate dock_berth loophole & short interactive hail (< 1800 ticks) rejected
                camp = build_preset_mission("orbital_dock", "custom_campaign_loophole")
                camp["objective"] = {
                    "type": "campaign_mission",
                    "victory_mode": "any",
                    "victory_conditions": [
                        {"kind": "dock_berth", "berth_id": "orbital_depot_alpha"},
                        {"kind": "dock_berth", "berth_id": "orbital_depot_alpha"},
                    ],
                }
                with self.assertRaisesRegex(ValueError, "duplicate_dock_berth_rule"):
                    evaluate_mission_design(camp, registry=reg, run_10_tick_sim=False)

                hail_doc = build_preset_mission("orbital_dock", "custom_short_hail")
                hail_doc["narrative"] = {
                    "hails": [
                        {
                            "id": "h1",
                            "speaker": "Vesta Control",
                            "text": "Identify your vessel immediately.",
                            "trigger": {"type": "tick_gte", "tick": 10},
                            "timeout_ticks": 600,
                            "choices": [{"id": "c1", "label": "Transmit transponder"}],
                        }
                    ]
                }
                with self.assertRaisesRegex(ValueError, "hail_timeout_too_short"):
                    evaluate_mission_design(hail_doc, registry=reg, run_10_tick_sim=False)

                # 5. Hull capability mismatches rejected (unarmed heavy_tug in combat; winchless corvette in rescue_hold)
                unarmed = build_preset_mission("combat_duel", "custom_unarmed_combat")
                unarmed["ship"]["hull_id"] = "heavy_tug"
                with self.assertRaisesRegex(ValueError, "offensive|hardpoint"):
                    evaluate_mission_design(unarmed, registry=reg, run_10_tick_sim=False)

                no_winch = copy.deepcopy(load_scenario("rescue_01"))
                no_winch["scenario_id"] = "custom_winchless_rescue"
                no_winch["ship"]["hull_id"] = "corvette_escort"
                with self.assertRaisesRegex(ValueError, "tether_winch"):
                    evaluate_mission_design(no_winch, registry=reg, run_10_tick_sim=False)

                # 6. Stock scenario immutability (cannot overwrite or delete stock manifests)
                with self.assertRaisesRegex(ValueError, "stock"):
                    reg.save_item("scenarios", build_preset_mission("combat_duel", "encounter_01"))
                with self.assertRaisesRegex(ValueError, "stock"):
                    reg.delete_item("scenarios", "encounter_01")

                # 7. All 50 stock scenarios pass round-trip 10-tick evaluation with 0 errors and <= 15,000 B Wire budget
                self.assertEqual(len(VALID_SCENARIOS), 50)
                for sid in VALID_SCENARIOS:
                    ev = evaluate_mission_design(load_scenario(sid), registry=reg, run_10_tick_sim=True)
                    self.assertTrue(ev["valid"], sid)
                    self.assertLessEqual(ev["metrics"]["raw_snapshot_bytes"], 15000, sid)

    def test_custom_cs01_ship_in_custom_cs02_mission_rest_playtest_audit_and_pu_rbac(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cdir = Path(td) / "overlay"
            with patch.dict(os.environ, {"SSV3_CONTENT_DIR": str(cdir)}):
                reg = ContentRegistry(cdir)

                # 1. Author and save a custom CS-01 54m interceptor hull
                saved_hull = reg.save_item(
                    "hull",
                    {
                        "hull_id": "custom_interceptor_54",
                        "title": "Stiletto 54m Interceptor",
                        "role_class": "escort",
                        "visual_model": "kestrel_recon",
                        "dry_mass_kg": 1350.0,
                        "main_fuel_cap_kg": 480.0,
                        "rcs_fuel_cap_kg": 80.0,
                        "reactor_max_mw": 24.0,
                        "radiator_area_m2": 58.0,
                        "heatsink_max_k": 600.0,
                        "hardpoints": {"pd_turrets": 2, "railguns": 1, "torpedo_tubes": 1, "cm_racks": 8, "tether_winch": 0},
                        "geometry": {"dimensions_m": [54.0, 14.0, 11.0], "bridge_class": "SMALL_CANOPY"},
                        "enabled_seats": ["helm", "engineering", "ops", "command", "tactical"],
                    },
                )
                self.assertTrue(saved_hull["ok"], saved_hull)

                # 2. Load stock encounter_01 via REST, clone as custom_ceres_intercept_01, assign custom_interceptor_54 & orbit snap
                rc_cl, cloned = dispatch_creator_api(
                    "GET",
                    "/api/v2/creator/missions/encounter_01",
                    {},
                    registry=reg,
                )
                self.assertEqual(rc_cl, 200, cloned)
                mission_doc = copy.deepcopy(cloned["scenario"])
                mission_doc["scenario_id"] = "custom_ceres_intercept_01"
                mission_doc["title"] = "Ceres High Intercept"
                mission_doc["briefing"] = "Intercept hostile raider in Ceres orbit aboard Stiletto 54m Interceptor."
                if isinstance(mission_doc.get("ships"), list) and mission_doc["ships"]:
                    target_ship = mission_doc["ships"][0]
                else:
                    target_ship = mission_doc["ship"]
                target_ship["hull_id"] = "custom_interceptor_54"

                g_src = {
                    "id": "ceres_core",
                    "mu": 6.263e10,
                    "radius_m": 250000.0,
                    "soi_radius_m": 650000.0,
                    "position_m": [-350000.0, 0.0, 0.0],
                }
                mission_doc["gravity_sources"] = [g_src]
                rc_os, orb_res = dispatch_creator_api(
                    "POST",
                    "/api/v2/creator/missions/orbit-snap",
                    {
                        "gravity_source": g_src,
                        "orbit_radius_m": 350000.0,
                        "phase_deg": 0.0,
                        "inclination_deg": 0.0,
                        "prograde": True,
                    },
                    registry=reg,
                )
                self.assertEqual(rc_os, 200, orb_res)
                target_ship["position_m"] = orb_res["position_m"]
                target_ship["velocity_mps"] = orb_res["velocity_mps"]

                # 3. Validate & save custom mission via REST API
                rc_val, val_res = dispatch_creator_api(
                    "POST",
                    "/api/v2/creator/missions/validate",
                    {"data": mission_doc, "auto_deconflict": True},
                    registry=reg,
                )
                self.assertEqual(rc_val, 200, val_res)
                self.assertTrue(val_res["valid"], val_res)

                rc_sv, saved_m = dispatch_creator_api(
                    "POST",
                    "/api/v2/creator/missions/save",
                    {"data": val_res["resolved"]},
                    registry=reg,
                )
                self.assertEqual(rc_sv, 200, saved_m)
                self.assertTrue(saved_m["ok"])
                self.assertTrue((cdir / "scenarios" / "custom_ceres_intercept_01.json").is_file())
                self.assertTrue(is_valid_scenario("custom_ceres_intercept_01"))
                self.assertIn("custom_ceres_intercept_01", list_all_scenarios())

                # 4. Run 30 ticks of authoritative Simulation on custom_ceres_intercept_01 + dry_run playtest
                sim = Simulation("custom_ceres_intercept_01", seed=77)
                for _ in range(30):
                    sim.step()
                snap = sim.snapshot()
                self.assertEqual(snap["hull_id"], "custom_interceptor_54")
                self.assertEqual(snap["visual_model"], "kestrel_recon")
                self.assertEqual(snap["hull_geometry"]["dimensions_m"], [54.0, 14.0, 11.0])
                self.assertFalse(sim.finished)
                self.assertIn("mission_status", snap)
                self.assertEqual(sim.mission_brief()["title"], "Ceres High Intercept")

                rc_pt, pt_res = dispatch_creator_api(
                    "POST",
                    "/api/v2/creator/missions/playtest",
                    {"scenario_id": "custom_ceres_intercept_01", "dry_run": True},
                    registry=reg,
                    allow_playtest_launch=True,
                )
                self.assertEqual(rc_pt, 200, pt_res)
                self.assertEqual(pt_res["hull_id"], "custom_interceptor_54")

                # 5. CLI audit_scenarios.py --strict --scenario custom_ceres_intercept_01 passes cleanly
                proc = subprocess.run(
                    [sys.executable, str(REPO_ROOT / "tools" / "audit_scenarios.py"), "--strict", "--scenario", "custom_ceres_intercept_01"],
                    env={**os.environ, "SSV3_CONTENT_DIR": str(cdir)},
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                self.assertIn("Scenario audit: 1/1 passed", proc.stdout)

            # 6. Persistent Universe ADMIN RBAC check on /api/v2/creator/missions/{save,delete}
            async def _check_pu_rbac() -> None:
                db_path = Path(td) / "pu_cs02.db"
                with patch.dict(os.environ, {"SSV3_CONTENT_DIR": str(cdir)}):
                    w, tokens = create_sol_universe(db_path, npc_count=0, starter_drive="epstein_torch", player_ships=1)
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
                    )
                    host, port = await gw.start()
                    cap_tok = tokens["accounts"]["captain"]["token"]
                    adm_tok = tokens["accounts"]["admin"]["token"]
                    try:
                        preset_doc = build_preset_mission("combat_duel", "custom_pu_admin_mission")
                        rc_cap, _ = await _http_req(
                            host, port, "POST", "/api/v2/creator/missions/save",
                            token=cap_tok,
                            body={"data": preset_doc},
                        )
                        self.assertEqual(rc_cap, 403)

                        rc_adm, d_adm = await _http_req(
                            host, port, "POST", "/api/v2/creator/missions/save",
                            token=adm_tok,
                            body={"data": preset_doc},
                        )
                        self.assertEqual(rc_adm, 200, d_adm)

                        rc_cap_del, _ = await _http_req(
                            host, port, "DELETE", "/api/v2/creator/missions/custom_pu_admin_mission",
                            token=cap_tok,
                        )
                        self.assertEqual(rc_cap_del, 403)

                        rc_adm_del, d_del = await _http_req(
                            host, port, "DELETE", "/api/v2/creator/missions/custom_pu_admin_mission",
                            token=adm_tok,
                        )
                        self.assertEqual(rc_adm_del, 200, d_del)
                    finally:
                        await gw.close()
                        w.close(clean_shutdown=True)

            asyncio.run(_check_pu_rbac())

    def test_live_chrome_creator_mission_editor_e2e(self) -> None:
        chrome_bin = _find_chrome()
        if not chrome_bin:
            self.skipTest("Chrome/Chromium not installed")

        async def _run() -> None:
            with tempfile.TemporaryDirectory() as td:
                cdir = Path(td) / "web_cs02_overlay"
                with patch.dict(os.environ, {"SSV3_CONTENT_DIR": str(cdir)}):
                    reg = ContentRegistry(cdir)
                    # Pre-seed a CS-01 custom hull so we verify CS-01 -> CS-02 hull dropdown integration
                    saved_h = reg.save_item(
                        "hull",
                        {
                            "hull_id": "custom_ares_corvette",
                            "title": "Ares Custom Corvette",
                            "role_class": "escort",
                            "visual_model": "corvette_escort",
                            "dry_mass_kg": 1950.0,
                            "main_fuel_cap_kg": 560.0,
                            "rcs_fuel_cap_kg": 95.0,
                            "geometry": {"dimensions_m": [52.0, 14.0, 12.0], "bridge_class": "MEDIUM_DECK"},
                            "enabled_seats": ["helm", "engineering", "ops", "command", "tactical"],
                        },
                    )
                    self.assertTrue(saved_h["ok"], saved_h)

                    srv = StudioServer(bind_host="127.0.0.1", port=0, content_dir=cdir)
                    host, port = await srv.start()
                    url = f"http://{host}:{port}/creator#suite=cs02"
                    try:
                        async with cdp_chrome(chrome_bin, Path(td), "cs02-mission-editor") as browser:
                            await browser.call("Emulation.setDeviceMetricsOverride", width=1440, height=960, deviceScaleFactor=1, mobile=False)
                            await browser.navigate(url)
                            await browser.wait(
                                "Boolean(document.getElementById('missionMain')) && "
                                "!document.getElementById('missionMain').classList.contains('hidden') && "
                                "(document.getElementById('msnMetricBytes')?.textContent || '').includes('B')",
                                "CS-02 Mission Editor opened via #suite=cs02 and 10-tick wire metrics populated",
                                timeout=14.0,
                            )

                            # 1. Clone stock encounter_01 via #msnCloneBtn, then switch to ORBIT DOCK preset
                            await browser.evaluate("""(() => {
                                const tSel = document.getElementById('msnTemplateSelect');
                                tSel.value = 'encounter_01';
                                document.getElementById('msnCloneBtn').click();
                            })()""")
                            await browser.wait(
                                "document.getElementById('msnId').value.includes('encounter_01')",
                                "Stock encounter_01 cloned as custom mission",
                                timeout=10.0,
                            )

                            await browser.evaluate("document.getElementById('msnPresetOrbitBtn').click()")
                            await browser.wait(
                                "document.getElementById('msnMetricCounts').textContent.includes('1G')",
                                "Orbital Dock preset loaded with gravity body",
                                timeout=10.0,
                            )

                            # 2. Switch to Ships tab, select CS-01 custom_ares_corvette hull for flagship
                            await browser.evaluate("""(() => {
                                document.getElementById('msnSubBtnShips').click();
                                const sel = document.getElementById('msnShipHull');
                                sel.value = 'custom_ares_corvette';
                                sel.dispatchEvent(new Event('change'));
                            })()""")
                            await browser.wait(
                                "document.getElementById('msnShipSelect').textContent.includes('custom_ares_corvette')",
                                "CS-01 custom_ares_corvette assigned to flagship in CS-02 roster",
                            )

                            # 3. Switch to Contacts & Orbits tab and snap selected flagship to circular Keplerian orbit
                            await browser.evaluate("""(() => {
                                document.getElementById('msnSubBtnContacts').click();
                                document.getElementById('msnSnapOrbitBtn').click();
                            })()""")
                            await browser.wait(
                                "document.getElementById('msnStatusToast').textContent.toLowerCase().includes('orbit')",
                                "Flagship snapped to circular Keplerian orbit",
                            )

                            # 4. Edit Briefing & scenario ID and save custom mission to overlay
                            await browser.evaluate("""(() => {
                                document.getElementById('msnSubBtnMeta').click();
                                const idEl = document.getElementById('msnId');
                                idEl.value = 'custom_browser_sortie_01';
                                idEl.dispatchEvent(new Event('input'));
                                const titleEl = document.getElementById('msnTitle');
                                titleEl.value = 'Ares Vesta Orbit Rendezvous';
                                titleEl.dispatchEvent(new Event('input'));
                            })()""")
                            await browser.wait(
                                "document.getElementById('msnBriefPreview').textContent.includes('Ares Vesta Orbit Rendezvous') && "
                                "!document.getElementById('msnCertBanner').classList.contains('invalid')",
                                "Player card preview & 10-tick certification green",
                                timeout=10.0,
                            )
                            await browser.evaluate("document.getElementById('saveMissionBtn').click()")
                            await browser.wait(
                                "document.getElementById('msnStatusToast').textContent.includes('custom_browser_sortie_01')",
                                "Custom mission saved to overlay via browser UI",
                                timeout=10.0,
                            )

                            # 5. Verify responsive layout overflow <= 2px at both 1440x960 and 390x844
                            for vw, vh, mob in ((1440, 960, False), (390, 844, True)):
                                await browser.call("Emulation.setDeviceMetricsOverride", width=vw, height=vh, deviceScaleFactor=1, mobile=mob)
                                await browser.evaluate("window.dispatchEvent(new Event('resize'))")
                                await asyncio.sleep(0.2)
                                layout = await browser.evaluate("""(() => ({
                                    overflowX: document.documentElement.scrollWidth - window.innerWidth,
                                    msnInvCount: document.querySelectorAll('#customMissionInventoryList .inv-item').length,
                                    certified: !document.getElementById('msnCertBanner').classList.contains('invalid'),
                                    wireText: document.getElementById('msnMetricBytes').textContent,
                                    hasCustomHullOpt: Array.from(document.getElementById('msnShipHull').options).some(o => o.value === 'custom_ares_corvette'),
                                }))()""")
                                self.assertLessEqual(layout["overflowX"], 2, (vw, layout))
                                self.assertEqual(layout["msnInvCount"], 1, layout)
                                self.assertTrue(layout["certified"], layout)
                                self.assertIn("15000 B", layout["wireText"], layout)
                                self.assertTrue(layout["hasCustomHullOpt"], layout)

                            saved_path = cdir / "scenarios" / "custom_browser_sortie_01.json"
                            self.assertTrue(saved_path.is_file())
                            saved_json = json.loads(saved_path.read_text(encoding="utf-8"))
                            ship_obj = saved_json["ships"][0] if isinstance(saved_json.get("ships"), list) else saved_json["ship"]
                            self.assertEqual(ship_obj["hull_id"], "custom_ares_corvette")
                            self.assertEqual(saved_json["title"], "Ares Vesta Orbit Rendezvous")
                    finally:
                        await srv.close()

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
