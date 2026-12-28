"""CS-01 Creation Suite · Content Overlay Registry & Shipyard Studio Verification (ADR-095):
1. Conservation laws & cheat-prevention (Newton's 3rd Law railgun recoil, kinetic capacitor minimum,
   non-relativistic & family Isp ceilings, electric jet-power bound, non-zero waste heat, PDC blind-arc
   hull floor, inertia triangle inequality, stock ID immutability, malformed/symlink quarantine).
2. End-to-end standalone Simulation with custom engine, custom gimbal railgun, custom high-slew PDC,
   custom drydock loadout & custom 64m 1:1 hull (exact muzzle velocity, recoil delta-v, cap draw, heat & Wire v=3 geometry).
3. Persistent Universe custom ship + custom drive live spawn (/api/v2/creator/shipyard/spawn-pu),
   ADMIN RBAC enforcement, custom drive refit & Brachistochrone planning, and SQLite close/reopen durability.
4. Live headless Chrome CDP E2E on /creator at 1440x960 desktop & 390x844 mobile (<=2px overflow, 4-tab authoring & save).
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from flight_lab.creation import (
    ContentRegistry,
    CreatorStudioServer,
    dispatch_creator_api,
    evaluate_shipyard_design,
    validate_custom_engine_spec,
    validate_pdc_spec,
    validate_weapon_spec,
)
from flight_lab.creation.studio_server import CreatorStudioServer as StudioServer
from flight_lab.motion import norm, sub
from flight_lab.scale_registry import all_hull_geometries, hull_geometry
from flight_lab.simulation import Simulation
from flight_lab.universe.ceres_world import create_sol_universe, open_ceres_universe
from flight_lab.universe.gateway_v2 import PersistentApiGateway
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


class TestCs01ShipyardStudio(unittest.TestCase):
    def test_conservation_laws_and_non_destructive_overlay_registry(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            with patch.dict(os.environ, {"SSV3_CONTENT_DIR": td}):
                reg = ContentRegistry(td)

                # 1. Zero-recoil cheat railgun rejected (Newton's 3rd Law p = m * v)
                with self.assertRaisesRegex(ValueError, "recoil_ns"):
                    validate_weapon_spec({
                        "weapon_id": "cheat_no_recoil",
                        "kind": "RAILGUN",
                        "projectile_mass_kg": 0.05,
                        "muzzle_velocity_mps": 8000.0,  # p = 400 N*s
                        "capacitor_draw_mj": 4.0,
                        "recoil_ns": 10.0,
                    })

                # 2. Perpetual-energy railgun (capacitor draw < E_k / 0.55) rejected
                with self.assertRaisesRegex(ValueError, "capacitor_draw_mj"):
                    validate_weapon_spec({
                        "weapon_id": "cheat_free_energy_rail",
                        "kind": "RAILGUN",
                        "projectile_mass_kg": 0.05,
                        "muzzle_velocity_mps": 8000.0,  # E_k = 1.60 MJ -> min cap = 2.91 MJ
                        "capacitor_draw_mj": 0.8,
                    })

                # 3. Propulsion ceilings: chemical >600s, NTR >2500s, relativistic >350k s, electric jet power, zero waste heat
                with self.assertRaisesRegex(ValueError, "chemical_isp"):
                    validate_custom_engine_spec({"profile_id": "bad_chem", "family": "CHEMICAL", "isp_s": 1200.0, "max_thrust_n": 50000.0})
                with self.assertRaisesRegex(ValueError, "ntr_isp"):
                    validate_custom_engine_spec({"profile_id": "bad_ntr", "family": "NUCLEAR_THERMAL", "isp_s": 5000.0, "max_thrust_n": 25000.0})
                with self.assertRaisesRegex(ValueError, "out_of_bounds:isp_s"):
                    validate_custom_engine_spec({"profile_id": "bad_rel", "family": "EPSTEIN_TORCH", "isp_s": 450000.0, "max_thrust_n": 180000.0})
                with self.assertRaisesRegex(ValueError, "electric_thrust"):
                    validate_custom_engine_spec({
                        "profile_id": "bad_ion",
                        "family": "ELECTRIC",
                        "isp_s": 4000.0,
                        "max_thrust_n": 5000.0,
                        "max_power_w": 100000.0,
                        "jet_efficiency": 0.70,
                    })
                with self.assertRaisesRegex(ValueError, "heat_fraction"):
                    validate_custom_engine_spec({
                        "profile_id": "bad_cold_torch",
                        "family": "EPSTEIN_TORCH",
                        "isp_s": 300000.0,
                        "max_thrust_n": 180000.0,
                        "heat_fraction": 0.0,
                    })

                # 4. 360-degree through-hull single PDC rejected (arc_cos_limit < -0.35)
                with self.assertRaisesRegex(ValueError, "arc_cos_limit"):
                    validate_pdc_spec({"pdc_id": "cheat_omni_pdc", "arc_cos_limit": -0.95})

                # 5. Unphysical rigid-body inertia tensor triangle inequality rejected
                with self.assertRaisesRegex(ValueError, "inertia_tensor_triangle_inequality"):
                    evaluate_shipyard_design({
                        "hull_id": "bad_inertia_ship",
                        "role_class": "escort",
                        "inertia_diag_kg_m2": [100.0, 100.0, 9000.0],
                    }, registry=reg)

                # 6. Stock IDs are 100% protected from overwrite or deletion
                with self.assertRaisesRegex(ValueError, "cannot_overwrite_stock_hull"):
                    reg.save_item("hull", {"hull_id": "corvette_escort", "role_class": "escort"})
                with self.assertRaisesRegex(ValueError, "cannot_overwrite_stock_engine"):
                    reg.save_item("engine", {"profile_id": "epstein_torch", "family": "EPSTEIN_TORCH", "isp_s": 300000.0, "max_thrust_n": 180000.0})
                with self.assertRaisesRegex(ValueError, "cannot_delete_stock_item"):
                    reg.delete_item("hulls", "corvette_escort")

                # 7. Malformed JSON & symlinks in overlay are quarantined cleanly without crashing
                hdir = Path(td) / "hulls"
                hdir.mkdir(parents=True, exist_ok=True)
                (hdir / "corrupt_hull.json").write_text("{not valid json", encoding="utf-8")
                outside = Path(td) / "outside.json"
                outside.write_text("{}", encoding="utf-8")
                (hdir / "symlink_hull.json").symlink_to(outside)

                reg.reload(force=True)
                cat = reg.full_catalogue()
                q_files = {q["file"] for q in cat["quarantined"]}
                self.assertIn("corrupt_hull.json", q_files)
                self.assertIn("symlink_hull.json", q_files)
                # All 16 stock hulls remain completely intact
                self.assertEqual(len(all_hull_geometries(include_custom=False)), 16)

    def test_custom_ship_engine_railgun_pdc_in_standalone_simulation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            with patch.dict(os.environ, {"SSV3_CONTENT_DIR": td}):
                reg = ContentRegistry(td)

                reg.save_item("engine", {
                    "profile_id": "custom_valkyrie_epstein",
                    "name": "Valkyrie Mk-II Torch",
                    "family": "EPSTEIN_TORCH",
                    "max_thrust_n": 65000.0,
                    "isp_s": 280000.0,
                    "max_power_w": 135000000.0,
                    "heat_fraction": 0.00004,
                })
                reg.save_item("weapon", {
                    "weapon_id": "custom_sabot_9000",
                    "title": "Sabot-9000 Hyper Railgun",
                    "kind": "RAILGUN",
                    "mount_type": "TRACKING_GIMBAL",
                    "gimbal_deg": 10.0,
                    "projectile_mass_kg": 0.050,
                    "muzzle_velocity_mps": 9000.0,  # E_k = 2.025 MJ, p = 450.0 N*s
                    "charge_ticks": 20,
                    "capacitor_draw_mj": 4.0,
                    "waste_heat_mj": 1.5,
                    "recoil_ns": 450.0,
                    "subsystem_damage": 0.92,
                })
                reg.save_item("pdc", {
                    "pdc_id": "custom_30mm_aegis",
                    "title": "Aegis 30mm Fast-Slew CIWS",
                    "caliber_mm": 30,
                    "tracer_speed_mps": 3000.0,
                    "slew_rate_deg_s": 360.0,
                    "intercept_range_m": 1250.0,
                    "strafe_range_m": 1650.0,
                    "fire_cone_deg": 6.0,
                    "arc_cos_limit": -0.20,
                    "bursts_per_turret": 30,
                })
                reg.save_item("loadout", {
                    "loadout_id": "custom_deep_patrol",
                    "title": "Deep Patrol Aux Fuel & Slugs",
                    "dry_mass_delta_kg": 100.0,
                    "main_fuel_cap_delta_kg": 150.0,
                    "railgun_ammo_cap_delta": 6,
                })
                saved_hull = reg.save_item("hull", {
                    "hull_id": "custom_valkyrie_cruiser",
                    "title": "Valkyrie Strike Cruiser",
                    "role_class": "gunship",
                    "visual_model": "bastion_gunship",
                    "dry_mass_kg": 2400.0,
                    "main_fuel_cap_kg": 650.0,
                    "rcs_fuel_cap_kg": 100.0,
                    "reactor_max_mw": 32.0,
                    "radiator_area_m2": 80.0,
                    "heatsink_max_k": 640.0,
                    "engine_profile_id": "custom_valkyrie_epstein",
                    "railgun_id": "custom_sabot_9000",
                    "pdc_id": "custom_30mm_aegis",
                    "hardpoints": {"pd_turrets": 4, "railguns": 2, "torpedo_tubes": 2, "cm_racks": 16, "tether_winch": 1},
                    "geometry": {"dimensions_m": [64.0, 18.0, 16.0], "bridge_class": "LARGE_CIC"},
                    "enabled_seats": ["helm", "engineering", "ops", "command", "tactical"],
                })
                self.assertTrue(saved_hull["ok"])
                self.assertGreater(saved_hull["metrics"]["pdc_coverage_pct"], 85.0)
                self.assertEqual(hull_geometry("custom_valkyrie_cruiser")["dimensions_m"], [64.0, 18.0, 16.0])

                # Boot authoritative standalone Simulation with custom hull & custom loadout
                sim = Simulation(
                    "encounter_01",
                    hull_id="custom_valkyrie_cruiser",
                    loadout_id="custom_deep_patrol",
                    seed=42,
                )
                snap0 = sim.snapshot()
                self.assertEqual(snap0["hull_id"], "custom_valkyrie_cruiser")
                self.assertEqual(snap0["visual_model"], "bastion_gunship")
                self.assertEqual(snap0["bridge_class"], "LARGE_CIC")
                self.assertEqual(snap0["hull_geometry"]["dimensions_m"], [64.0, 18.0, 16.0])
                self.assertEqual(snap0["weapon_mount"], "TRACKING_GIMBAL")
                self.assertAlmostEqual(snap0["weapon_gimbal_deg"], 10.0)
                self.assertEqual(snap0["pd_ammo_cap"], 120)  # 4 turrets * 30 bursts/turret

                ship = sim.ships[snap0["ship_id"]]
                self.assertAlmostEqual(ship.pdc.intercept_range_m, 1250.0)
                self.assertAlmostEqual(ship.pdc.tracer_speed_mps, 3000.0)
                self.assertAlmostEqual(ship.pdc.slew_rate_deg_s, 360.0)

                # Claim helm and fire the custom 9000 m/s railgun -> verify exact muzzle speed, cap draw, heat & Newtonian recoil!
                epoch = snap0["epoch"]
                sim.step(commands=[("s1", {"v": 2, "type": "claim", "epoch": epoch, "session": "s1", "seq": 1, "seen_tick": 0, "seat": "helm"})])
                v_before = ship.motion.velocity
                cap_before = ship.systems.pd_capacitor_mj
                heat_before = ship.systems.heatsink_temp_k
                mass_now = ship.systems.mass_kg

                _, evs = sim.step(commands=[("s1", {"v": 2, "type": "fire", "epoch": epoch, "session": "s1", "seq": 2, "seen_tick": 1})])
                reasons = [e.get("reason") for e in evs]
                self.assertIn("railgun_fired", reasons, evs)
                self.assertEqual(len(sim.projectiles), 1)
                slug = sim.projectiles[0]
                rel_slug_speed = norm(sub(tuple(slug["velocity_mps"]), v_before))
                self.assertAlmostEqual(rel_slug_speed, 9000.0, delta=1.0)

                recoil_dv = norm(sub(ship.motion.velocity, v_before))
                expected_dv = 450.0 / mass_now
                self.assertAlmostEqual(recoil_dv, expected_dv, delta=0.02)
                self.assertLess(ship.systems.pd_capacitor_mj, cap_before - 3.5)
                self.assertGreater(ship.systems.heatsink_temp_k, heat_before + 2.0)

                # Dry-run playtest dispatcher check
                code_pt, payload_pt = dispatch_creator_api(
                    "POST",
                    "/api/v2/creator/shipyard/playtest",
                    {"hull_id": "custom_valkyrie_cruiser", "scenario_id": "encounter_01", "loadout_id": "custom_deep_patrol", "dry_run": True},
                    registry=reg,
                    allow_playtest_launch=True,
                )
                self.assertEqual(code_pt, 200, payload_pt)
                self.assertEqual(payload_pt["hull_id"], "custom_valkyrie_cruiser")

    def test_persistent_universe_custom_ship_spawn_refit_and_sqlite_reopen(self) -> None:
        async def _run() -> None:
            with tempfile.TemporaryDirectory() as td:
                cdir = Path(td) / "overlay"
                db_path = Path(td) / "pu_cs01.db"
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
                        advance_milestone_handler=w.advance_to_milestone,
                        on_admin_wipe=w.wipe_and_reinitialize,
                        on_admin_spawn_ship=w.spawn_player_ship,
                    )
                    host, port = await gw.start()
                    cap_tok = tokens["accounts"]["captain"]["token"]
                    adm_tok = tokens["accounts"]["admin"]["token"]
                    try:
                        # 1. Member can read catalogue & validate, but gets 403 on save/spawn
                        rc_cat, d_cat = await _http_req(host, port, "GET", "/api/v2/creator/catalogue", token=cap_tok)
                        self.assertEqual(rc_cat, 200)
                        self.assertFalse(d_cat["can_write"])

                        rc_deny, _ = await _http_req(
                            host, port, "POST", "/api/v2/creator/shipyard/save",
                            token=cap_tok,
                            body={"category": "engine", "data": {"profile_id": "unauth_drv", "family": "EPSTEIN_TORCH"}},
                        )
                        self.assertEqual(rc_deny, 403)

                        # 2. Admin authors custom interplanetary torch & custom 72m frigate, then spawns it in PU!
                        rc_se, d_se = await _http_req(
                            host, port, "POST", "/api/v2/creator/shipyard/save",
                            token=adm_tok,
                            body={
                                "category": "engine",
                                "data": {
                                    "profile_id": "custom_mars_torch",
                                    "name": "Ares-IV Interplanetary Epstein",
                                    "family": "EPSTEIN_TORCH",
                                    "max_thrust_n": 210000.0,
                                    "isp_s": 320000.0,
                                    "max_power_w": 140000000.0,
                                    "heat_fraction": 0.00003,
                                },
                            },
                        )
                        self.assertEqual(rc_se, 200, d_se)

                        rc_sh, d_sh = await _http_req(
                            host, port, "POST", "/api/v2/creator/shipyard/save",
                            token=adm_tok,
                            body={
                                "category": "hull",
                                "data": {
                                    "hull_id": "custom_ares_frigate",
                                    "title": "Ares Long-Range Frigate",
                                    "role_class": "escort",
                                    "visual_model": "corvette_escort",
                                    "dry_mass_kg": 4500.0,
                                    "main_fuel_cap_kg": 3400.0,
                                    "rcs_fuel_cap_kg": 180.0,
                                    "engine_profile_id": "custom_mars_torch",
                                    "geometry": {"dimensions_m": [72.0, 20.0, 18.0], "bridge_class": "MEDIUM_DECK"},
                                },
                            },
                        )
                        self.assertEqual(rc_sh, 200, d_sh)

                        rc_sp, d_sp = await _http_req(
                            host, port, "POST", "/api/v2/creator/shipyard/spawn-pu",
                            token=adm_tok,
                            body={
                                "ship_id": "ares_01",
                                "hull_id": "custom_ares_frigate",
                                "station_id": "ceres_high_depot",
                            },
                        )
                        self.assertEqual(rc_sp, 200, d_sp)
                        self.assertEqual(d_sp["ship_id"], "ares_01")
                        self.assertEqual(d_sp["drive_profile"], "custom_mars_torch")
                        self.assertAlmostEqual(float(d_sp["main_fuel_cap_kg"]), 3400.0, places=1)

                        # 3. Captain sees ares_01 controllable with visual_model & plans Brachistochrone route to Mars!
                        rc_ls, d_ls = await _http_req(host, port, "GET", "/api/v2/ships?controllable=1", token=cap_tok)
                        self.assertEqual(rc_ls, 200)
                        by_id = {s["ship_id"]: s for s in d_ls["ships"]}
                        self.assertIn("ares_01", by_id)
                        self.assertEqual(by_id["ares_01"]["hull_id"], "custom_ares_frigate")
                        self.assertEqual(by_id["ares_01"]["visual_model"], "corvette_escort")
                        self.assertEqual(by_id["ares_01"]["drive_profile"], "custom_mars_torch")

                        rc_pl, d_pl = await _http_req(
                            host, port, "POST", "/api/v2/ships/ares_01/plans",
                            token=cap_tok,
                            body={"dest_station_id": "mars_ares_hub", "arrival_mode": "DOCK"},
                        )
                        self.assertEqual(rc_pl, 200, d_pl)
                        self.assertTrue(d_pl.get("ok"), d_pl)
                        cands = d_pl.get("candidates", [])
                        self.assertGreater(len(cands), 0, d_pl)
                        self.assertEqual(cands[0]["drive_profile_id"], "custom_mars_torch")
                        self.assertEqual(cands[0]["dest_station_id"], "mars_ares_hub")

                        # 4. Existing stock ship can also refit to custom_mars_torch at drydock
                        rc_rf, d_rf = await _http_req(
                            host, port, "POST", "/api/v2/ships/hesper_01/services",
                            token=cap_tok,
                            body={"command_id": "cs01-refit-custom", "service": "refit_drive", "drive_profile": "custom_mars_torch"},
                        )
                        self.assertEqual(rc_rf, 200, d_rf)
                        self.assertTrue(d_rf.get("ok"), d_rf)
                        self.assertEqual(d_rf.get("drive_profile"), "custom_mars_torch")
                    finally:
                        await gw.close()
                        w.close(clean_shutdown=True)

                    # 5. Reopen persisted SQLite DB and confirm custom hull & custom drive survive restart!
                    w2 = open_ceres_universe(db_path, require_recovery_if_unclean=True)
                    try:
                        self.assertIn("ares_01", w2.scheduler.nodes)
                        self.assertEqual(w2.scheduler.nodes["ares_01"].profile.profile_id, "custom_mars_torch")
                        self.assertEqual(w2.scheduler.nodes["hesper_01"].profile.profile_id, "custom_mars_torch")
                        rec2 = w2.runtime.registry.get("ares_01")
                        self.assertIsNotNone(rec2)
                        self.assertEqual(rec2.actor.systems.hull_id, "custom_ares_frigate")
                        self.assertEqual(rec2.actor.systems.visual_model, "corvette_escort")
                    finally:
                        w2.close(clean_shutdown=True)

        asyncio.run(_run())

    def test_live_chrome_creator_shipyard_studio_e2e(self) -> None:
        chrome_bin = _find_chrome()
        if not chrome_bin:
            self.skipTest("Chrome/Chromium not installed")

        async def _run() -> None:
            with tempfile.TemporaryDirectory() as td:
                cdir = Path(td) / "web_overlay"
                with patch.dict(os.environ, {"SSV3_CONTENT_DIR": str(cdir)}):
                    srv = StudioServer(bind_host="127.0.0.1", port=0, content_dir=cdir)
                    host, port = await srv.start()
                    url = f"http://{host}:{port}/creator"
                    try:
                        async with cdp_chrome(chrome_bin, Path(td), "cs01-creator") as browser:
                            await browser.call("Emulation.setDeviceMetricsOverride", width=1440, height=960, deviceScaleFactor=1, mobile=False)
                            await browser.navigate(url)
                            await browser.wait(
                                "document.getElementById('metricDvUnloaded') && document.getElementById('metricDvUnloaded').textContent !== '--'",
                                "Shipyard live certification telemetry populated",
                                timeout=12.0,
                            )

                            # 1. Save custom engine, weapon, PDC, and 68m hull through the real browser UI
                            await browser.evaluate("document.getElementById('tabBtnEngine').click()")
                            await browser.wait("!document.getElementById('paneEngine').classList.contains('hidden')", "engine tab visible")
                            await browser.evaluate("document.getElementById('saveEngineBtn').click()")
                            await browser.wait(
                                "document.getElementById('actionStatusToast').textContent.includes('custom_sol_epstein_mk2')",
                                "custom engine saved",
                            )

                            await browser.evaluate("document.getElementById('tabBtnWeapon').click()")
                            await browser.evaluate("document.getElementById('syncWeaponPhysicsBtn').click(); document.getElementById('saveWeaponBtn').click();")
                            await browser.wait(
                                "document.getElementById('actionStatusToast').textContent.includes('custom_hyper_rail_mk1')",
                                "custom weapon saved",
                            )

                            await browser.evaluate("document.getElementById('tabBtnPdc').click()")
                            await browser.evaluate("document.getElementById('savePdcBtn').click()")
                            await browser.wait(
                                "document.getElementById('actionStatusToast').textContent.includes('custom_35mm_aegis_ciws')",
                                "custom pdc saved",
                            )

                            await browser.evaluate("""(() => {
                                document.getElementById('tabBtnHull').click();
                                document.getElementById('hullLenM').value = '68';
                                document.getElementById('hullLenM').dispatchEvent(new Event('input'));
                                document.getElementById('saveHullBtn').click();
                            })()""")
                            await browser.wait(
                                "document.getElementById('actionStatusToast').textContent.includes('custom_valkyrie_cruiser')",
                                "custom hull saved",
                            )

                            # 2. Verify JSON modal & responsive overflow <= 2px at 1440x960 and 390x844
                            for vw, vh, mob in ((1440, 960, False), (390, 844, True)):
                                await browser.call("Emulation.setDeviceMetricsOverride", width=vw, height=vh, deviceScaleFactor=1, mobile=mob)
                                await browser.evaluate("window.dispatchEvent(new Event('resize'))")
                                await asyncio.sleep(0.2)
                                layout = await browser.evaluate("""(() => ({
                                    overflowX: document.documentElement.scrollWidth - window.innerWidth,
                                    invCount: document.querySelectorAll('#customInventoryList .inv-item').length,
                                    certified: !document.getElementById('certBanner').classList.contains('invalid'),
                                    dvText: document.getElementById('metricDvUnloaded').textContent,
                                    pdcText: document.getElementById('metricPdcCoverage').textContent,
                                }))()""")
                                self.assertLessEqual(layout["overflowX"], 2, (vw, layout))
                                self.assertEqual(layout["invCount"], 4, layout)
                                self.assertTrue(layout["certified"], layout)
                                self.assertIn("km/s", layout["dvText"], layout)
                                self.assertIn("%", layout["pdcText"], layout)

                            self.assertTrue((cdir / "hulls" / "custom_valkyrie_cruiser.json").is_file())
                            self.assertTrue((cdir / "engines" / "custom_sol_epstein_mk2.json").is_file())
                            self.assertTrue((cdir / "weapons" / "custom_hyper_rail_mk1.json").is_file())
                            self.assertTrue((cdir / "pdcs" / "custom_35mm_aegis_ciws.json").is_file())
                    finally:
                        await srv.close()

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
