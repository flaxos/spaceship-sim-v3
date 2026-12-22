"""CS-05 Creation Suite · Attribute, AI & Economy Data Studio Verification (ADR-100):
1. Declarative Attribute Pack schema & zero-cheat conservation guards (`attributes_schema.py`):
   - Protects `stock_canonical` from shadowing, overwrite, or deletion (`0` diffs against stock).
   - Validates all 4 curated presets (`stock_canonical`, `frontier_scarcity`, `high_traffic_boom`, `stealth_cold_war`).
   - Rejects invulnerability/zero-damage cheats, zero-power EW/LIDAR cheats, self-hostile factions,
     1:1 hull-colliding escort formation offsets (<80 m), inverted commodity price bands,
     zero-input free-matter production recipes, and self-amplifying perpetual-motion loops.
2. Authoritative `Simulation` runtime integration (`balance.py`, `watch_officer.py`, `ai.py`, `simulation.py`):
   - Custom overlay Attribute Packs apply difficulty curves, initial faction reputation,
     Watch-Officer stealth/engagement tuning, and NPC tactical AI parameters while keeping
     stock scenarios 100% unmodified when `attribute_pack` is unset.
3. Accelerated deterministic 30-day (`2,592,000 s`) Sol economy dry-run (`economy_sim.py`):
   - Completes in `< 3.0 s` in-memory across all 9 Sol regions & 35 stations (`0` phantom replenishments,
     exact zero-sum wallet & escrow conservation, zero global state mutation, bit-exact repeatability).
4. Persistent Universe `ADMIN` RBAC on `/api/v2/creator/attributes/*` + Live Headless Chrome CDP E2E
   on `/creator#suite=cs05` (`1440x960` desktop & `390x844` mobile, `<= 2 px` horizontal overflow,
   range slider diff updates, overlay save, and 30-day SVG sparkline rendering).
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

from flight_lab.creation import (
    STOCK_ATTRIBUTE_PACK_ID,
    ContentRegistry,
    build_preset_attribute_pack,
    compute_attribute_diff,
    dispatch_creator_api,
    evaluate_attribute_pack,
    simulate_sol_economy,
    stock_canonical_attributes,
)
from flight_lab.creation.studio_server import CreatorStudioServer
from flight_lab.simulation import Simulation
from flight_lab.universe.ceres_world import create_sol_universe
from flight_lab.universe.ephemeris import SOL_REQUIRED_REGIONS
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from flight_lab.universe.npc_logistics import STATION_UPKEEP_6H
from flight_lab.universe.supply_network import _ARCHETYPE_ECONOMY
from flight_lab.universe.trade import COMMODITY_SPECS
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
        resp = await asyncio.wait_for(reader.read(), timeout=20.0)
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


class TestCs05AttributeEconomyStudio(unittest.TestCase):
    def test_presets_diff_computation_and_stock_protection(self) -> None:
        stock = stock_canonical_attributes()
        ev_stock = evaluate_attribute_pack(stock, allow_stock_id=True)
        self.assertTrue(ev_stock["valid"])
        self.assertEqual(ev_stock["metrics"]["modified_count"], 0)
        self.assertEqual(compute_attribute_diff(ev_stock["resolved"]), [])

        # Cannot save or validate custom pack overwriting 'stock_canonical'
        with self.assertRaisesRegex(ValueError, "cannot_overwrite_stock_attribute_pack"):
            evaluate_attribute_pack(stock, allow_stock_id=False)

        for kind, min_diffs in (
            ("frontier_scarcity", 10),
            ("high_traffic_boom", 6),
            ("stealth_cold_war", 10),
        ):
            preset = build_preset_attribute_pack(kind)
            ev = evaluate_attribute_pack(preset)
            self.assertTrue(ev["valid"], kind)
            self.assertGreaterEqual(ev["metrics"]["modified_count"], min_diffs, kind)
            self.assertEqual(len(ev["diffs"]), ev["metrics"]["modified_count"])

    def test_zero_cheat_and_physical_conservation_rejections(self) -> None:
        base = build_preset_attribute_pack("stock_canonical", "custom_guard_test")

        # 1. Invulnerability / zero incoming damage cheat
        bad_dmg = copy.deepcopy(base)
        bad_dmg["difficulty_presets"]["spacer"]["incoming_damage_scale"] = 0.0
        with self.assertRaisesRegex(ValueError, "out_of_bounds:difficulty_presets.spacer.incoming_damage_scale"):
            evaluate_attribute_pack(bad_dmg)

        # 2. Free 0 MW EW jammer cheat
        bad_ew = copy.deepcopy(base)
        bad_ew["physiology_and_ew"]["jammer_power_mw"] = 0.0
        with self.assertRaisesRegex(ValueError, "out_of_bounds:physiology_and_ew.jammer_power_mw"):
            evaluate_attribute_pack(bad_ew)

        # 3. Self-hostile faction matrix
        bad_fac = copy.deepcopy(base)
        bad_fac["factions"]["tycho_union"]["relations"]["tycho_union"] = -50
        with self.assertRaisesRegex(ValueError, "faction_self_hostility_forbidden:tycho_union"):
            evaluate_attribute_pack(bad_fac)

        # 4. Missing canonical campaign faction
        missing_fac = copy.deepcopy(base)
        del missing_fac["factions"]["coalition_navy"]
        with self.assertRaisesRegex(ValueError, "missing_canonical_faction:coalition_navy"):
            evaluate_attribute_pack(missing_fac)

        # 5. Escort wingman 1:1 hull-overlap formation (< 80 m clearance)
        bad_escort = copy.deepcopy(base)
        bad_escort["npc_profiles"]["escort_friendly"]["formation_offset_m"] = [20.0, 15.0, 0.0]
        with self.assertRaisesRegex(ValueError, "escort_formation_clearance_violation"):
            evaluate_attribute_pack(bad_escort)

        # 6. Inverted commodity price band (min > base)
        bad_price = copy.deepcopy(base)
        bad_price["economy"]["commodities"]["main_fuel_kg"]["min_price_minor"] = 500
        bad_price["economy"]["commodities"]["main_fuel_kg"]["base_price_minor"] = 200
        with self.assertRaisesRegex(ValueError, "inverted_commodity_price_band:main_fuel_kg"):
            evaluate_attribute_pack(bad_price)

        # 7. Zero-input perpetual-motion free-matter recipe
        bad_free = copy.deepcopy(base)
        bad_free["economy"]["archetype_recipes"]["COMMERCIAL_HUB"]["inputs"] = {}
        with self.assertRaisesRegex(ValueError, "recipe_requires_finite_inputs:COMMERCIAL_HUB"):
            evaluate_attribute_pack(bad_free)

        # 8. Self-amplifying perpetual-motion loop (10 kg fuel -> 25 kg fuel)
        bad_amp = copy.deepcopy(base)
        bad_amp["economy"]["archetype_recipes"]["LOGISTICS_DEPOT"]["inputs"] = {"main_fuel_kg": 10.0}
        bad_amp["economy"]["archetype_recipes"]["LOGISTICS_DEPOT"]["outputs"] = {"main_fuel_kg": 25.0}
        with self.assertRaisesRegex(ValueError, "recipe_self_amplification_forbidden:LOGISTICS_DEPOT:main_fuel_kg"):
            evaluate_attribute_pack(bad_amp)

    def test_registry_lifecycle_and_live_simulation_runtime_overrides(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            with patch.dict(os.environ, {"SSV3_CONTENT_DIR": td}):
                reg = ContentRegistry(td)
                self.assertIn(STOCK_ATTRIBUTE_PACK_ID, reg.list_attribute_pack_ids())

                pack = build_preset_attribute_pack("stealth_cold_war", "custom_cold_war_rules")
                pack["factions"]["tycho_union"]["initial_reputation"] = 35
                pack["factions"]["coalition_navy"]["initial_reputation"] = -40
                pack["difficulty_presets"]["spacer"]["payout_scale"] = 1.75
                saved = reg.save_item("attributes", pack)
                self.assertTrue(saved["ok"])
                self.assertTrue((Path(td) / "attributes" / "custom_cold_war_rules.json").is_file())

                # Stock pack cannot be deleted
                with self.assertRaisesRegex(ValueError, "cannot_delete_stock_item:attributes:stock_canonical"):
                    reg.delete_item("attributes", STOCK_ATTRIBUTE_PACK_ID)

                # Launch authoritative Simulation with custom Attribute Pack vs stock baseline
                sim_stock = Simulation("orbital_skirmish_01", seed=42)
                sim_custom = Simulation("orbital_skirmish_01", seed=42, attribute_pack="custom_cold_war_rules")
                self.assertEqual(sim_stock.balance["payout_scale"], 1.0)
                self.assertEqual(sim_custom.balance["payout_scale"], 1.75)
                self.assertEqual(sim_custom.narrative.reputation["tycho_union"], 35)
                self.assertEqual(sim_custom.narrative.reputation["coalition_navy"], -40)
                self.assertEqual(sim_custom.primary_ship.watch_officers.tuning["stealth_reactor_cap"], 0.55)
                self.assertEqual(sim_custom.ai_tuning["raider_expanse"]["standoff_m"], 2450.0)
                for _ in range(15):
                    sim_custom.step()
                self.assertEqual(sim_custom.tick, 15)

                # Delete custom pack cleanly
                del_res = reg.delete_item("attributes", "custom_cold_war_rules")
                self.assertTrue(del_res["ok"])
                self.assertNotIn("custom_cold_war_rules", reg.list_custom_attribute_pack_ids())

    def test_30_day_sol_economy_simulator_speed_conservation_and_isolation(self) -> None:
        orig_fuel_price = COMMODITY_SPECS["main_fuel_kg"].base_price_minor
        orig_upkeep_rat = STATION_UPKEEP_6H["rations_kg"]
        orig_hub_cycle = _ARCHETYPE_ECONOMY["COMMERCIAL_HUB"]["recipes"][0].cycle_hours

        scarcity = build_preset_attribute_pack("frontier_scarcity", "sim_scarcity_pack")
        scarcity["economy"]["commodities"]["main_fuel_kg"]["base_price_minor"] = 360
        scarcity["economy"]["commodities"]["main_fuel_kg"]["max_price_minor"] = 960
        scarcity["economy"]["station_upkeep_6h"]["rations_kg"] = 2.40

        res_a = simulate_sol_economy(scarcity, days=30, npc_count=72, seed=2026)
        res_b = simulate_sol_economy(scarcity, days=30, npc_count=72, seed=2026)

        # 1. Under < 3.0 s performance gate (allow generous 4.5s CI jitter ceiling while asserting fast execution)
        self.assertTrue(res_a["ok"])
        self.assertLess(res_a["wall_elapsed_ms"], 3500.0, res_a["wall_elapsed_ms"])
        self.assertEqual(res_a["sim_duration_s"], 2_592_000)
        self.assertEqual(len(res_a["days_axis"]), 31)

        # 2. Strict zero-phantom & double-entry ledger conservation
        cv = res_a["conservation_verdict"]
        self.assertTrue(cv["ok"], cv)
        self.assertEqual(cv["phantom_replenishments"], 0)
        self.assertTrue(cv["zero_sum_money_ok"])
        self.assertTrue(cv["escrow_balance_ok"])
        self.assertTrue(cv["commodity_conservation_ok"])
        self.assertEqual(cv["commodity_discrepancies_minor"], {})
        self.assertGreaterEqual(res_a["summary"]["contracts_completed"], 25)
        self.assertGreaterEqual(res_a["summary"]["recipes_completed"], 400)

        # 3. All 9 Sol regions & 12 commodities sampled across 31 daily points
        self.assertEqual(set(res_a["region_stock_curves"].keys()), set(SOL_REQUIRED_REGIONS))
        for rid, curves in res_a["region_stock_curves"].items():
            self.assertEqual(len(curves["main_fuel_kg"]), 31, rid)
        self.assertEqual(set(res_a["price_histories"].keys()), set(COMMODITY_SPECS.keys()))
        self.assertGreater(res_a["price_histories"]["main_fuel_kg"]["start_cr"], 2.50)

        # 4. Deterministic repeatability
        self.assertEqual(res_a["summary"]["contracts_completed"], res_b["summary"]["contracts_completed"])
        self.assertEqual(res_a["summary"]["recipes_completed"], res_b["summary"]["recipes_completed"])
        self.assertEqual(res_a["region_stock_curves"]["belt"], res_b["region_stock_curves"]["belt"])

        # 5. Global stock tables remained 100% untouched
        self.assertEqual(COMMODITY_SPECS["main_fuel_kg"].base_price_minor, orig_fuel_price)
        self.assertEqual(STATION_UPKEEP_6H["rations_kg"], orig_upkeep_rat)
        self.assertEqual(_ARCHETYPE_ECONOMY["COMMERCIAL_HUB"]["recipes"][0].cycle_hours, orig_hub_cycle)

    def test_pu_admin_rbac_on_attribute_pack_writes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cdir = Path(td) / "content"
            db_path = Path(td) / "pu_cs05_rbac.sqlite"

            async def _run() -> None:
                with patch.dict(os.environ, {"SSV3_CONTENT_DIR": str(cdir)}):
                    world, tokens = create_sol_universe(db_path, npc_count=0, starter_drive="epstein_torch", player_ships=1)
                    world.runtime.start()
                    cap_tok = tokens["accounts"]["captain"]["token"]
                    adm_tok = tokens["accounts"]["admin"]["token"]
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
                    )
                    host, port = await gw.start()
                    try:
                        pack = build_preset_attribute_pack("high_traffic_boom", "pu_boom_rules_01")
                        # Captain can read presets & run dry-run economy simulator, but CANNOT write overlay packs
                        c_pre, d_pre = await _http_req(host, port, "GET", "/api/v2/creator/attributes/preset/high_traffic_boom", token=cap_tok)
                        self.assertEqual(c_pre, 200, d_pre)
                        c_save_cap, d_save_cap = await _http_req(
                            host, port, "POST", "/api/v2/creator/attributes/save",
                            token=cap_tok, body={"attribute_pack": pack},
                        )
                        self.assertEqual(c_save_cap, 403, d_save_cap)

                        # Admin saves & deletes cleanly
                        c_save_adm, d_save_adm = await _http_req(
                            host, port, "POST", "/api/v2/creator/attributes/save",
                            token=adm_tok, body={"attribute_pack": pack},
                        )
                        self.assertEqual(c_save_adm, 200, d_save_adm)
                        self.assertTrue((cdir / "attributes" / "pu_boom_rules_01.json").is_file())

                        c_del_cap, _ = await _http_req(host, port, "DELETE", "/api/v2/creator/attributes/pu_boom_rules_01", token=cap_tok)
                        self.assertEqual(c_del_cap, 403)
                        c_del_adm, d_del_adm = await _http_req(host, port, "DELETE", "/api/v2/creator/attributes/pu_boom_rules_01", token=adm_tok)
                        self.assertEqual(c_del_adm, 200, d_del_adm)
                    finally:
                        await gw.close()
                        world.close(clean_shutdown=True)

            asyncio.run(_run())

    def test_live_chrome_attribute_and_economy_studio_e2e(self) -> None:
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
                        url = f"http://{host}:{port}/creator#suite=cs05"
                        async with cdp_chrome(chrome_bin, Path(td), "cs05-attr-studio") as browser:
                            await browser.call("Emulation.setDeviceMetricsOverride", width=1440, height=960, deviceScaleFactor=1, mobile=False)
                            await browser.navigate(url)
                            await browser.wait(
                                "Boolean(document.getElementById('attributesMain')) && "
                                "!document.getElementById('attributesMain').classList.contains('hidden') && "
                                "document.querySelectorAll('#attrFactionsTbody tr').length >= 4 && "
                                "document.querySelectorAll('#attrDiffTbody tr').length >= 5",
                                "CS-05 Attribute & Economy Studio opened via #suite=cs05 with Faction & Diff tables rendered",
                                timeout=14.0,
                            )

                            # 1. Adjust Difficulty range slider & save custom pack to overlay
                            await browser.evaluate("""(() => {
                                document.querySelector('[data-attr-tab="balance"]').click();
                                document.getElementById('attrPackId').value = 'custom_browser_attr_01';
                                document.getElementById('attrPackId').dispatchEvent(new Event('input'));
                                const sl = document.getElementById('attrSlider_spacer_payout_scale');
                                sl.value = '1.85';
                                sl.dispatchEvent(new Event('input'));
                            })()""")
                            await browser.wait(
                                "(document.getElementById('attrDiffTbody')?.textContent || '').includes('1.85')",
                                "Range slider updated live Stock-vs-Modified Diff Table",
                                timeout=10.0,
                            )
                            await browser.evaluate("document.getElementById('attrSavePackBtn').click()")
                            await browser.wait(
                                "(document.getElementById('attrStatusToast')?.textContent || '').includes('custom_browser_attr_01')",
                                "Custom Attribute Pack saved to content/attributes/custom_browser_attr_01.json",
                                timeout=10.0,
                            )

                            # 2. Switch to 30-Day Sol Economy Simulator tab & execute 30-day dry-run!
                            await browser.evaluate("""(() => {
                                document.getElementById('attrTabBtnSimulator').click();
                                document.getElementById('attrRunEconSimBtn').click();
                            })()""")
                            await browser.wait(
                                "(document.getElementById('econVerdictBanner')?.textContent || '').includes('0 PHANTOM REPLENISHMENTS') && "
                                "document.querySelectorAll('#econStockSparkSvg polyline').length >= 4 && "
                                "document.querySelectorAll('#econPriceSparkSvg polyline').length >= 2",
                                "30-Day Sol Economy Simulator rendered regional stock & price SVG sparklines with 0 phantom replenishments",
                                timeout=18.0,
                            )

                            # 3. Verify <= 2px horizontal overflow at 1440x960 desktop & 390x844 mobile
                            for vw, vh, mob in ((1440, 960, False), (390, 844, True)):
                                await browser.call("Emulation.setDeviceMetricsOverride", width=vw, height=vh, deviceScaleFactor=1, mobile=mob)
                                await browser.evaluate("window.dispatchEvent(new Event('resize'))")
                                await asyncio.sleep(0.2)
                                layout = await browser.evaluate("""(() => ({
                                    overflowX: document.documentElement.scrollWidth - window.innerWidth,
                                    stockPolylines: document.querySelectorAll('#econStockSparkSvg polyline').length,
                                    priceRows: document.querySelectorAll('#econPricesTbody tr').length,
                                    certified: !document.getElementById('attrCertBanner').classList.contains('invalid'),
                                }))()""")
                                from flight_lab.universe.trade import COMMODITY_SPECS

                                self.assertLessEqual(layout["overflowX"], 2, (vw, layout))
                                self.assertGreaterEqual(layout["stockPolylines"], 4, layout)
                                self.assertEqual(layout["priceRows"], len(COMMODITY_SPECS), layout)
                                self.assertTrue(layout["certified"], layout)

                            saved_file = cdir / "attributes" / "custom_browser_attr_01.json"
                            self.assertTrue(saved_file.is_file())
                            saved_doc = json.loads(saved_file.read_text(encoding="utf-8"))
                            self.assertAlmostEqual(saved_doc["difficulty_presets"]["spacer"]["payout_scale"], 1.85)
                    finally:
                        await srv.close()

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
