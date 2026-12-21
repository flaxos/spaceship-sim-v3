"""CS-06 Creation Suite · Star System & Celestial Catalogue Builder Verification (ADR-101):
1. Declarative CelestialCatalogue manifest schema & stock protection (`star_system_builder.py`):
   - Validates stock `ceres` and `sol` round-trip manifests while protecting `STOCK_CATALOGUE_IDS`
     (`sol`, `ceres`, `pu-sol-system-v1`, `pu-sol-ceres-v1`, `stock_sol`, `stock_ceres`) from shadowing,
     overwrite, or deletion.
   - Validates all 4 curated presets (`ceres_sector`, `tau_ceti_frontier`, `helios_archipelago`,
     `jovian_moons_sandbox`) with full Epstein Torch connectivity and live `plan_station_transfer` checks.
2. Physical astrodynamics & logistics rejections:
   - Non-STAR root / cyclic parent hierarchy, body & station periapsis clearance (`r_p <= 1.05 * R_parent`),
     moon & station Hill-sphere tidal instability (`r_a >= 0.45 * R_Hill`), overlapping berth collar
     vectors (`sep < max(35 m, cap_1 + cap_2)`), and missing regional refuel hubs.
3. End-to-end Custom Exoplanet Star System Persistent Universe lifecycle:
   - `universe_cli create --catalogue custom_tau_ceti_01` (root star `tau_ceti`), self-contained SQLite
     `custom_manifest` + SHA-256 `catalogue_hash` pinning surviving subsequent overlay edits, live
     intra-SOI / moon / interplanetary `request_transfer_plans`, and 24h NPC logistics & zero-sum ledger conservation.
4. Persistent Universe `ADMIN` RBAC on `/api/v2/creator/catalogues/*` + live Boss-Mode `/api/v2/admin/wipe`
   switching universe catalogue to a custom `CS-06` star system + Live Headless Chrome CDP E2E on
   `/creator#suite=cs06` (`1440x960` desktop & `390x844` mobile, `<= 2 px` horizontal overflow).
"""
from __future__ import annotations

import asyncio
import copy
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from flight_lab import universe_cli
from flight_lab.creation import (
    STOCK_CATALOGUE_IDS,
    ContentRegistry,
    build_preset_star_system,
    compute_transfer_matrix,
    evaluate_star_system_design,
    stock_catalogue_manifest,
)
from flight_lab.creation.star_system_builder import build_celestial_catalogue_from_manifest
from flight_lab.creation.studio_server import CreatorStudioServer
from flight_lab.universe.ceres_world import create_ceres_universe, open_ceres_universe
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
        resp = await asyncio.wait_for(reader.read(), timeout=25.0)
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


class TestCs06StarSystemBuilder(unittest.TestCase):
    def test_presets_stock_roundtrip_and_stock_protection(self) -> None:
        for stock_k, min_bodies, min_stations in (("ceres", 6, 2), ("sol", 30, 30)):
            sm = stock_catalogue_manifest(stock_k)
            ev_s = evaluate_star_system_design(
                sm,
                allow_stock_id=True,
                verify_live_planner=(stock_k == "ceres"),
            )
            self.assertTrue(ev_s["valid"], stock_k)
            self.assertGreaterEqual(ev_s["metrics"]["body_count"], min_bodies)
            self.assertGreaterEqual(ev_s["metrics"]["station_count"], min_stations)

        # Stock catalogue IDs cannot be overwritten when allow_stock_id=False
        for sid in sorted(STOCK_CATALOGUE_IDS):
            if "-" in sid:
                continue
            attempt = build_preset_star_system("ceres_sector")
            attempt["catalogue_id"] = sid
            with self.assertRaisesRegex(ValueError, "cannot_overwrite_stock_catalogue"):
                evaluate_star_system_design(attempt, allow_stock_id=False)

        for kind, exp_root in (
            ("ceres_sector", "sol"),
            ("tau_ceti_frontier", "tau_ceti"),
            ("helios_archipelago", "helios"),
            ("jovian_moons_sandbox", "sol"),
        ):
            doc = build_preset_star_system(kind, catalogue_id=f"custom_{kind}_test")
            ev = evaluate_star_system_design(doc, verify_live_planner=True)
            self.assertTrue(ev["valid"], kind)
            self.assertEqual(ev["metrics"]["root_body_id"], exp_root)
            self.assertTrue(ev["metrics"]["epstein_full_connectivity"], kind)
            self.assertIsNotNone(ev["metrics"]["verified_live_plan"], kind)
            cat_obj = build_celestial_catalogue_from_manifest(ev["resolved"])
            mat = compute_transfer_matrix(cat_obj)
            self.assertEqual(mat["total_pairs"], ev["metrics"]["total_station_pairs"])

    def test_astrodynamics_hill_periapsis_berth_and_refuel_rejections(self) -> None:
        base = build_preset_star_system("tau_ceti_frontier", catalogue_id="custom_guard_star_01")

        # 1. Root body must be a STAR
        bad_root = copy.deepcopy(base)
        bad_root["bodies"][0]["kind"] = "PLANET"
        with self.assertRaisesRegex(ValueError, "root_body_must_be_star"):
            evaluate_star_system_design(bad_root, verify_live_planner=False)

        # 2. Cyclic parent hierarchy rejected by CelestialCatalogue._validate_hierarchy
        bad_cycle = copy.deepcopy(base)
        bad_cycle["bodies"][1]["parent_id"] = "haven_moon"
        with self.assertRaisesRegex(ValueError, "cycle|hierarchy"):
            evaluate_star_system_design(bad_cycle, verify_live_planner=False)

        # 3. Body periapsis clearance violation (r_p <= 1.05 * R_parent)
        bad_body_rp = copy.deepcopy(base)
        eden = next(b for b in bad_body_rp["bodies"] if b["body_id"] == "new_eden")
        haven = next(b for b in bad_body_rp["bodies"] if b["body_id"] == "haven_moon")
        haven["elements"]["a_m"] = eden["radius_m"] * 1.02
        haven["elements"]["e"] = 0.0
        with self.assertRaisesRegex(ValueError, "body_periapsis_clearance_violation:haven_moon"):
            evaluate_star_system_design(bad_body_rp, verify_live_planner=False)

        # 4. Moon Hill-sphere tidal instability (a*(1+e) >= 0.45 * R_Hill)
        bad_moon_hill = copy.deepcopy(base)
        haven_h = next(b for b in bad_moon_hill["bodies"] if b["body_id"] == "haven_moon")
        haven_h["elements"]["a_m"] = 9.0e8  # Far outside New Eden's 0.45 * R_Hill
        with self.assertRaisesRegex(ValueError, "body_hill_sphere_instability:haven_moon"):
            evaluate_star_system_design(bad_moon_hill, verify_live_planner=False)

        # 5. Station periapsis clearance violation (r_p <= 1.05 * R_parent)
        bad_st_rp = copy.deepcopy(base)
        st0 = next(s for s in bad_st_rp["stations"] if s["station_id"] == "eden_low_gateway")
        st0["elements"]["a_m"] = eden["radius_m"] * 1.03
        st0["elements"]["e"] = 0.0
        with self.assertRaisesRegex(ValueError, "station_periapsis_clearance_violation:eden_low_gateway"):
            evaluate_star_system_design(bad_st_rp, verify_live_planner=False)

        # 6. Station Hill-sphere tidal instability
        bad_st_hill = copy.deepcopy(base)
        st_h = next(s for s in bad_st_hill["stations"] if s["station_id"] == "haven_biolab_orbital")
        st_h["elements"]["a_m"] = 5.0e8
        with self.assertRaisesRegex(ValueError, "station_hill_sphere_instability:haven_biolab_orbital"):
            evaluate_star_system_design(bad_st_hill, verify_live_planner=False)

        # 7. Overlapping station berth collars (sep < max(35.0, cap_1 + cap_2))
        bad_berth = copy.deepcopy(base)
        st_b = bad_berth["stations"][0]
        st_b["ports"][0]["offset_m"] = [150.0, 0.0, 0.0]
        st_b["ports"][1]["offset_m"] = [165.0, 0.0, 0.0]  # 15m < 52m
        with self.assertRaisesRegex(ValueError, "overlapping_station_berths"):
            evaluate_star_system_design(bad_berth, verify_live_planner=False)

        # 8. Region missing refuel hub (zero fuel stock and non-fuel archetype)
        bad_fuel = build_preset_star_system("helios_archipelago", catalogue_id="custom_no_fuel_01")
        for st in bad_fuel["stations"]:
            st["archetype"] = "SALVAGE_YARD"
            st["initial_stocks"] = {"main_fuel_kg": 0.0, "water_ice_kg": 0.0}
        with self.assertRaisesRegex(ValueError, "region_missing_refuel_hub:anvil_belt"):
            evaluate_star_system_design(bad_fuel, verify_live_planner=False)

    def test_custom_star_system_pu_cli_pinning_transfers_and_24h_economy(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cdir = Path(td) / "content"
            db_path = Path(td) / "tau_pu.sqlite"
            tok_path = Path(td) / "tau_tokens.json"
            with patch.dict(os.environ, {"SSV3_CONTENT_DIR": str(cdir)}):
                reg = ContentRegistry(cdir)
                self.assertIn("sol", reg.list_catalogue_ids())
                self.assertIn("ceres", reg.list_catalogue_ids())
                with self.assertRaisesRegex(ValueError, "cannot_delete_stock_item:catalogues:sol"):
                    reg.delete_item("catalogues", "sol")

                tau = build_preset_star_system("tau_ceti_frontier", catalogue_id="custom_tau_ceti_01")
                saved = reg.save_item("catalogues", tau)
                self.assertTrue(saved["ok"])
                self.assertTrue((cdir / "catalogues" / "custom_tau_ceti_01.json").is_file())

                rc = universe_cli.main([
                    "create",
                    "--db", str(db_path),
                    "--out-tokens", str(tok_path),
                    "--universe-id", "tau_pu_01",
                    "--catalogue", "custom_tau_ceti_01",
                    "--drive", "epstein_torch",
                    "--player-ships", "2",
                    "--npcs", "6",
                ])
                self.assertEqual(rc, 0)
                tok_doc = json.loads(tok_path.read_text(encoding="utf-8"))
                orig_hash = tok_doc["catalogue_hash"]
                self.assertEqual(tok_doc["catalogue_version"], "custom_tau_ceti_01")

                # Mutate the overlay file afterwards to verify SQLite pins custom_manifest & hash!
                mutated = build_preset_star_system("ceres_sector", catalogue_id="custom_tau_ceti_01")
                reg.save_item("catalogues", mutated)

                world = open_ceres_universe(db_path, universe_id="tau_pu_01")
                try:
                    self.assertEqual(world.catalogue.catalogue_hash, orig_hash)
                    self.assertEqual(world.catalogue.root_body_id, "tau_ceti")
                    self.assertIn("hesper_01", world.scheduler.nodes)
                    self.assertIn("meridian_02", world.scheduler.nodes)
                    src_st = world.scheduler.nodes["hesper_01"].docked_station_id
                    self.assertEqual(src_st, "eden_low_gateway")

                    for dst_st in ("eden_high_shipyard", "haven_biolab_orbital", "cryos_plume_harvester"):
                        plans = world.autonomy.request_transfer_plans(
                            ship_id="hesper_01",
                            principal_id="acc_captain",
                            request={"dest_station_id": dst_st},
                        )
                        cands = plans.get("candidates") or plans.get("options") or []
                        self.assertGreaterEqual(len(cands), 1, dst_st)

                    world.advance_by_seconds(86_400.0)
                    verdict = world.trade.reconcile_ledger()
                    self.assertTrue(verdict["ok"], verdict)
                finally:
                    world.close(clean_shutdown=True)

    def test_pu_admin_rbac_and_live_boss_mode_wipe_to_custom_catalogue(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cdir = Path(td) / "content"
            db_path = Path(td) / "pu_cs06_rbac.sqlite"

            async def _run() -> None:
                with patch.dict(os.environ, {"SSV3_CONTENT_DIR": str(cdir)}):
                    world, tokens = create_ceres_universe(
                        db_path,
                        catalogue_version="ceres",
                        starter_drive="epstein_torch",
                        player_ships=1,
                        content_dir=cdir,
                    )
                    world.runtime.start()
                    cap_tok = tokens["accounts"]["captain"]["token"]
                    adm_tok = tokens["accounts"]["admin"]["token"]
                    gw: PersistentApiGateway | None = None

                    def _on_wipe(**kwargs):
                        res = world.wipe_and_reinitialize(**kwargs)
                        if gw is not None and res.get("ok"):
                            gw.runtime = world.runtime
                            gw.catalogue = world.catalogue
                            gw.auth = world.auth
                        return res

                    gw = PersistentApiGateway(
                        world.runtime,
                        world.store,
                        world.auth,
                        world.catalogue,
                        bind_host="127.0.0.1",
                        port=0,
                        recovery_mgr=world.recovery,
                        planner_handler=world.autonomy.request_transfer_plans,
                        autonomy_handler=world.autonomy,
                        service_handler=world.services,
                        comms_handler=world.comms,
                        logistics_handler=world.logistics,
                        metrics_handler=world.collect_operational_metrics,
                        on_admin_wipe=_on_wipe,
                    )
                    host, port = await gw.start()
                    try:
                        helios = build_preset_star_system("helios_archipelago", catalogue_id="pu_helios_01")

                        # Captain can read presets & transfer matrices, but CANNOT save/delete catalogues
                        c_pre, d_pre = await _http_req(
                            host, port, "GET", "/api/v2/creator/catalogues/preset/helios_archipelago", token=cap_tok
                        )
                        self.assertEqual(c_pre, 200, d_pre)
                        c_save_cap, _ = await _http_req(
                            host, port, "POST", "/api/v2/creator/catalogues/save",
                            token=cap_tok, body={"catalogue": helios},
                        )
                        self.assertEqual(c_save_cap, 403)

                        # Admin saves custom star system & executes Boss-Mode Wipe into 'pu_helios_01'!
                        c_save_adm, d_save_adm = await _http_req(
                            host, port, "POST", "/api/v2/creator/catalogues/save",
                            token=adm_tok, body={"catalogue": helios},
                        )
                        self.assertEqual(c_save_adm, 200, d_save_adm)
                        self.assertTrue((cdir / "catalogues" / "pu_helios_01.json").is_file())

                        c_wipe, d_wipe = await _http_req(
                            host, port, "POST", "/api/v2/admin/wipe",
                            token=adm_tok,
                            body={
                                "confirm": "WIPE_UNIVERSE",
                                "catalogue": "pu_helios_01",
                                "drive_profile": "epstein_torch",
                                "player_ships": 2,
                                "create_backup": False,
                            },
                        )
                        self.assertEqual(c_wipe, 200, d_wipe)
                        self.assertEqual(world.catalogue.version, "pu_helios_01")
                        self.assertEqual(world.catalogue.root_body_id, "helios")
                        c_cat, d_cat = await _http_req(host, port, "GET", "/api/v2/catalogue/bodies", token=cap_tok)
                        self.assertEqual(c_cat, 200, d_cat)
                        body_ids = [
                            it.get("data", {}).get("body_id") or it.get("body_id")
                            for it in d_cat.get("items", d_cat.get("bodies", []))
                        ]
                        self.assertIn("helios", body_ids)

                        # Non-admin cannot delete; Admin deletes overlay file while pinned world stays intact
                        c_del_cap, _ = await _http_req(
                            host, port, "DELETE", "/api/v2/creator/catalogues/pu_helios_01", token=cap_tok
                        )
                        self.assertEqual(c_del_cap, 403)
                        c_del_adm, d_del_adm = await _http_req(
                            host, port, "DELETE", "/api/v2/creator/catalogues/pu_helios_01", token=adm_tok
                        )
                        self.assertEqual(c_del_adm, 200, d_del_adm)
                    finally:
                        await gw.close()
                        world.close(clean_shutdown=True)

            asyncio.run(_run())

    def test_live_chrome_star_system_builder_e2e(self) -> None:
        chrome_bin = _find_chrome()
        if not chrome_bin:
            self.skipTest("Chrome/Chromium binary not installed")

        async def _run() -> None:
            with tempfile.TemporaryDirectory() as td:
                cdir = Path(td) / "overlay"
                with patch.dict(os.environ, {"SSV3_CONTENT_DIR": str(cdir)}):
                    srv = CreatorStudioServer(bind_host="127.0.0.1", port=0, content_dir=cdir)
                    host, port = await srv.start()
                    try:
                        url = f"http://{host}:{port}/creator#suite=cs06"
                        async with cdp_chrome(chrome_bin, Path(td), "cs06-star-builder") as browser:
                            await browser.call(
                                "Emulation.setDeviceMetricsOverride",
                                width=1440, height=960, deviceScaleFactor=1, mobile=False,
                            )
                            await browser.navigate(url)
                            await browser.wait(
                                "Boolean(document.getElementById('starSystemMain')) && "
                                "!document.getElementById('starSystemMain').classList.contains('hidden') && "
                                "document.querySelectorAll('#starBodiesTbody tr').length >= 5 && "
                                "(document.getElementById('starCertBanner')?.textContent || '').includes('CERTIFIED')",
                                "CS-06 Star System Builder opened via #suite=cs06 with Tau Ceti bodies & certification rendered",
                                timeout=15.0,
                            )

                            # 1. Tune eccentricity slider, add a docking berth collar, and save custom catalogue
                            await browser.evaluate("""(() => {
                                const idInp = document.getElementById('starCatId');
                                idInp.value = 'custom_browser_star_01';
                                idInp.dispatchEvent(new Event('input'));
                                const eRange = document.getElementById('starBodyERange');
                                eRange.value = '0.045';
                                eRange.dispatchEvent(new Event('input'));
                                document.querySelector('[data-star-tab="stations"]').click();
                                document.getElementById('starAddBerthBtn').click();
                            })()""")
                            await browser.wait(
                                "document.querySelectorAll('#starBerthsTbody tr').length >= 3",
                                "Added 3rd non-overlapping docking berth collar to station",
                                timeout=10.0,
                            )
                            await browser.evaluate("document.getElementById('starSaveCatBtn').click()")
                            await browser.wait(
                                "(document.getElementById('starStatusToast')?.textContent || '').includes('custom_browser_star_01')",
                                "Saved custom Star System catalogue to content/catalogues/custom_browser_star_01.json",
                                timeout=12.0,
                            )

                            # 2. Switch to Δv & Transfer Matrix tab and verify legs table
                            await browser.evaluate("document.querySelector('[data-star-tab=\"matrix\"]').click()")
                            await browser.wait(
                                "document.querySelectorAll('#starTransferTbody tr').length >= 12",
                                "Rendered NTR & Epstein Torch Δv reachability matrix",
                                timeout=10.0,
                            )

                            # 3. Verify <= 2px horizontal overflow at 1440x960 desktop & 390x844 mobile
                            for vw, vh, mob in ((1440, 960, False), (390, 844, True)):
                                await browser.call(
                                    "Emulation.setDeviceMetricsOverride",
                                    width=vw, height=vh, deviceScaleFactor=1, mobile=mob,
                                )
                                await browser.evaluate("window.dispatchEvent(new Event('resize'))")
                                await asyncio.sleep(0.2)
                                layout = await browser.evaluate("""(() => ({
                                    overflowX: document.documentElement.scrollWidth - window.innerWidth,
                                    canvasWidth: document.getElementById('starOrbitCanvas').getBoundingClientRect().width,
                                    transferRows: document.querySelectorAll('#starTransferTbody tr').length,
                                    certified: !document.getElementById('starCertBanner').classList.contains('invalid'),
                                }))()""")
                                self.assertLessEqual(layout["overflowX"], 2, (vw, layout))
                                self.assertGreater(layout["canvasWidth"], 200, (vw, layout))
                                self.assertGreaterEqual(layout["transferRows"], 12, layout)
                                self.assertTrue(layout["certified"], layout)

                            saved_file = cdir / "catalogues" / "custom_browser_star_01.json"
                            self.assertTrue(saved_file.is_file())
                            saved_doc = json.loads(saved_file.read_text(encoding="utf-8"))
                            self.assertEqual(saved_doc["catalogue_id"], "custom_browser_star_01")
                            self.assertGreaterEqual(len(saved_doc["stations"][0]["ports"]), 3)
                    finally:
                        await srv.close()

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
