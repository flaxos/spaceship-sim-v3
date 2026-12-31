"""A5 Busier, Distinctive Sol verification: 4 distinct regional hubs, real shortage/recovery revisit, ShipOS & Web/Godot parity."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest

from flight_lab.universe import ceres_world
from flight_lab.universe.civilian_encounters import CONTENT_PATH, current_templates, validate_catalogue
from flight_lab.universe.clock import NS_PER_SECOND
from flight_lab.universe.sol_hubs import build_hub_bulletin
from flight_lab.universe.trade import MINOR_PER_UNIT
from tests.test_ls02_freight_economy_and_career_depth import _http_json, _make_gateway
from tests.test_sol_last_shift import SHIP, SHIP_PATH
from tools.tactical_browser_smoke import chrome


class A5DistinctiveSolTests(unittest.IsolatedAsyncioTestCase):
    def test_four_regional_hubs_distinct_identities_encounters_and_catalogue_hash_stable(self):
        with tempfile.TemporaryDirectory() as temp:
            db = Path(temp) / "a5-hubs.sqlite"
            world, _ = ceres_world.create_sol_universe(db, seed=2026, starter_drive="epstein_torch", npc_count=20)
            try:
                world.runtime.start()
                world.advance_by_seconds(1)
                # Sol catalogue hash must remain unchanged (zero decorative authoritative station edits)
                self.assertTrue(world.catalogue.catalogue_hash.startswith("9c514fb7"), world.catalogue.catalogue_hash)

                # Validate civilian encounter catalogue now has >= 14 valid templates including Jupiter & Tycho
                raw_enc = json.loads(CONTENT_PATH.read_text(encoding="utf-8"))
                tpls = current_templates(validate_catalogue(raw_enc))
                self.assertGreaterEqual(len(tpls), 14)
                tpl_ids = {t.id for t in tpls}
                self.assertIn("ganymede_cryo_manifest", tpl_ids)
                self.assertIn("tycho_slipway_check", tpl_ids)

                # Verify all 4 target inhabited hubs have distinct themes, recurring people, roles, offers, and visual profiles
                hub_stations = [
                    ("ceres_low_depot", "ceres", "ceres_amber", "Harbourmaster Taro Jin"),
                    ("hygiea_shipyard", "tycho", "tycho_cyan", "Chief Yardwright Soren Lind"),
                    ("titan_industrial_hub", "saturn", "saturn_gold", "Refinery Boss Naima Patel"),
                    ("ganymede_central_station", "jupiter", "jovian_emerald", "Port Factor Dalia Vance"),
                ]
                seen_themes = set()
                seen_accents = set()
                seen_people = set()
                bulletins = {}
                for sid, exp_hub, exp_theme, exp_person in hub_stations:
                    hb = build_hub_bulletin(world.trade, sid, world=world)
                    self.assertTrue(hb["ok"], hb)
                    self.assertEqual(hb["hub_id"], exp_hub)
                    self.assertEqual(hb["hub_theme"], exp_theme)
                    names = [c["name"] for c in hb["characters"]]
                    self.assertIn(exp_person, names)
                    seen_themes.add(hb["hub_theme"])
                    seen_accents.add(hb["visual_profile"]["accent_hex"])
                    seen_people.add(exp_person)
                    bulletins[sid] = hb

                    # Ensure zero invented traffic: docked_count must exactly equal real non-destroyed nodes docked here
                    real_docked = sum(
                        1 for n in world.scheduler.nodes.values()
                        if n.fidelity == "DOCKED" and n.docked_station_id == sid
                    )
                    self.assertEqual(hb["traffic"]["docked_count"], real_docked)
                    self.assertEqual(hb["visual_profile"]["docked_count"], real_docked)

                self.assertEqual(len(seen_themes), 4)
                self.assertEqual(len(seen_accents), 4)
                self.assertEqual(len(seen_people), 4)

                # Verify Jovian & Tycho passenger rotations and freight contracts are genuinely live in Sol
                pax_codes = {m.service_code for m in world.passengers.manifests.values()}
                self.assertIn("JOVIAN-EUROPA-SHIFT", pax_codes)
                self.assertIn("JOVIAN-EUROPA-RET", pax_codes)
                self.assertIn("TYCHO-YARD-SHIFT", pax_codes)
                self.assertIn("ctr_jovian_europa_volatiles_01", world.trade.contracts)
                self.assertIn("ctr_tycho_ceres_spares_01", world.trade.contracts)
                self.assertIn("ganymede_cryo_manifold", world.trade._station_projects)
                self.assertIn("saturn_plume_collector", world.trade._station_projects)

                # Demonstrably different offer/price profiles between Ceres and Ganymede/Tycho
                self.assertNotEqual(
                    bulletins["ceres_low_depot"]["key_prices_cr"],
                    bulletins["ganymede_central_station"]["key_prices_cr"],
                )
                self.assertNotEqual(
                    {c["contract_id"] for c in bulletins["ceres_low_depot"]["open_contracts"]},
                    {c["contract_id"] for c in bulletins["ganymede_central_station"]["open_contracts"]},
                )
            finally:
                world.close(clean_shutdown=True)

    async def test_same_location_shortage_delivery_commission_and_revisit_consequence(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            db = folder / "a5-revisit.sqlite"
            world, creds = ceres_world.create_sol_universe(db, seed=2026, starter_drive="epstein_torch", npc_count=0)
            world.runtime.start()
            world.ambient_events.enabled = False
            world.crises.enabled = False
            gw = _make_gateway(world)
            await gw.start()
            base = f"http://127.0.0.1:{gw.bound_port}"
            cap_tok = creds["accounts"]["captain"]["token"]
            try:
                async def api(path, *, expect=200, **body):
                    st, data = await asyncio.to_thread(
                        _http_json, base, path, method="POST" if body else "GET", token=cap_tok, body=body or None
                    )
                    self.assertEqual(st, expect, data)
                    return data

                # BEFORE state at Ceres High Depot: create a real propellant shortage (record drained stock as station service consumed so mass conservation holds)
                high_id = "ceres_high_depot"
                fuel_slot = world.trade.inventory[(high_id, "main_fuel_kg")]
                drained = int(fuel_slot.quantity_minor)
                fuel_slot.quantity_minor = 0
                world.trade.service_consumed_minor["main_fuel_kg"] = world.trade.service_consumed_minor.get("main_fuel_kg", 0) + drained

                before_svc = await api(f"/api/v2/stations/{high_id}/services")
                before_hub = await api(f"/api/v2/stations/{high_id}/hub")
                self.assertEqual(before_svc["hub_bulletin"]["station_id"], high_id)
                self.assertTrue(before_hub["shortage_alert"])
                self.assertIn("refuel_main", before_hub["halted_services"])
                self.assertEqual(before_hub["visual_profile"]["beacon_hex"], "#ff5d5d")
                self.assertEqual(before_hub["visual_profile"]["commissioned_modules"], [])
                before_fuel_price = before_hub["key_prices_cr"]["main_fuel_kg"]
                self.assertTrue(any(n["kind"] == "SHORTAGE" for n in before_hub["news_items"]))

                # Also verify ShipOS portnews backup command surfaces the real shortage
                sh_before = await api(SHIP_PATH + "/shipos", line=f"portnews {high_id}")
                self.assertTrue(sh_before["ok"])
                self.assertTrue(any("[SHORTAGE]" in ln for ln in sh_before["lines"]))

                # REAL PHYSICAL DELIVERY & COMMISSIONING:
                # 1. Load Ceres High Cargo Gantry machine parts (`ctr_ceres_parts_02`) + buy 400 kg propellant relief at Ceres Low Depot
                proj_ctr_id = "ctr_ceres_parts_02"
                await api(f"/api/v2/contracts/{proj_ctr_id}/accept", ship_id=SHIP)
                await api(SHIP_PATH + "/trade", action="load_contract", contract_id=proj_ctr_id)
                world.advance_by_seconds(60)
                await api(SHIP_PATH + "/trade", action="buy", commodity_id="main_fuel_kg", amount_kg=1200.0)
                world.advance_by_seconds(120)

                # 2. Fly real transfer from Ceres Low Depot -> Ceres High Depot
                prop = await api(SHIP_PATH + "/plans", dest_station_id=high_id)
                plan = next(p for p in prop["candidates"] if p["profile_name"] == "BALANCED")
                await api(f"/api/v2/plans/{plan['plan_id']}/approve", candidate_hash=plan["candidate_hash"], allow_offline_execution=True)
                for _ in range(18):
                    world.advance_by_seconds(1200)
                    if world.scheduler.nodes[SHIP].docked_station_id == high_id:
                        break
                self.assertEqual(world.scheduler.nodes[SHIP].docked_station_id, high_id)

                # 3. Deliver both the gantry machine parts AND sell the physical propellant relief to restore fueling!
                await api(SHIP_PATH + "/trade", action="deliver_contract", contract_id=proj_ctr_id)
                world.advance_by_seconds(60)
                await api(SHIP_PATH + "/trade", action="sell", commodity_id="main_fuel_kg", amount_kg=1200.0)
                # Advance commissioning window so Ceres High Cargo Gantry actually commissions!
                world.advance_by_seconds(120)
                world.advance_by_seconds(6 * 3600 + 120)

                # AFTER state at the exact same station: shortage recovered, price dropped, gantry commissioned,
                # delivery logged in public port news, hub visual shifted from caution red to commissioned amber + more cranes!
                after_hub = await api(f"/api/v2/stations/{high_id}/hub")
                self.assertFalse(after_hub["shortage_alert"])
                self.assertNotIn("refuel_main", after_hub["halted_services"])
                self.assertLess(after_hub["key_prices_cr"]["main_fuel_kg"], before_fuel_price)
                self.assertIn("ceres_high_cargo_gantry", after_hub["visual_profile"]["commissioned_modules"])
                self.assertEqual(after_hub["visual_profile"]["beacon_hex"], "#ff9f43")
                self.assertGreater(after_hub["visual_profile"]["active_cranes"], before_hub["visual_profile"]["active_cranes"])
                self.assertTrue(any(n["kind"] == "INFRASTRUCTURE" for n in after_hub["news_items"]))
                self.assertTrue(any(d["ship_id"] == SHIP for d in after_hub["recent_deliveries"]))
                self.assertIn("Ceres High Cargo Gantry", after_hub["character_greeting"])

                # Bridge view passes compact hub_visual matching after_hub
                st_view = await api(SHIP_PATH + "/state")
                ref_hv = st_view["bridge_view"]["reference_station"]["hub_visual"]
                self.assertEqual(ref_hv["hub_theme"], "ceres_amber")
                self.assertFalse(ref_hv["shortage_alert"])
                self.assertIn("ceres_high_cargo_gantry", ref_hv["commissioned_modules"])

                # Atmosphere chatter uses Ceres High recurring character name & live facility state
                cht = world.atmosphere.maybe_emit_chatter(SHIP, world.runtime.clock.sim_time_ns, force=True)
                self.assertIsNotNone(cht)
                self.assertIn("JOSS KAEL", cht["sender"])

                # Ledger conservation remains 100% balanced
                self.assertTrue(world.trade.reconcile_ledger()["ok"])

                # Live Chrome desktop & phone (390x844) layout verification when SOL_A5_CLIENTS=1
                if os.environ.get("SOL_A5_CLIENTS") == "1":
                    chrome_bin = shutil.which("google-chrome") or shutil.which("chromium")
                    self.assertIsNotNone(chrome_bin)
                    async with chrome(chrome_bin, folder, "a5-hub-phone") as browser:
                        await browser.call("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=1, mobile=True)
                        await browser.navigate(f"{base}/universe#token={cap_tok}&ship={SHIP}")
                        await browser.text("#puStreamPill", "WS v4 LIVE")
                        await browser.text("#puHubBulletin", "Ceres High Depot")
                        await browser.text("#puHubBulletin", "Ceres Belt Exchange")
                        await browser.text("#puHubBulletin", "Ceres High Cargo Gantry")
                        fits = await browser.evaluate("""(() => {
                            const el = document.getElementById('puHubBulletin');
                            const r = el.getBoundingClientRect();
                            return !el.hidden && r.left >= 0 && r.right <= innerWidth + 1 && r.height > 20;
                        })()""")
                        self.assertTrue(fits)
                        self.assertFalse(browser.errors, browser.errors)
            finally:
                await gw.close()
                world.close(clean_shutdown=True)


if __name__ == "__main__":
    unittest.main()
