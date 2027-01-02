"""Track G · F-04 verification: Expanded 6 faction story arcs, cross-faction consequences & persisted unlocks (ADR-159)."""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from flight_lab.universe.ceres_world import create_ceres_universe, open_ceres_universe  # noqa: E402
from tests.test_pu37_sector_crises_arbitrage_and_mining_charters import _LiveGwThread, _http_json  # noqa: E402
from tools.tactical_browser_smoke import chrome as cdp_chrome  # noqa: E402


class TestF04ExpandedStoryArcs(unittest.TestCase):
    def test_01_six_arcs_cross_faction_consequences_unlock_effects_and_reload_persistence(self) -> None:
        with tempfile.TemporaryDirectory(prefix="f04_sim_") as td:
            db = Path(td) / "f04.db"
            world, creds = create_ceres_universe(db, seed=5401)
            cap_id = creds["accounts"]["captain"]["account_id"]
            now_ns = int(world.runtime.clock.sim_time_ns)
            node = world.scheduler.nodes["hesper_01"]
            actor = world.runtime.registry.get("hesper_01").actor

            # 1. Verify 6 total arcs and 4 chapters on each new Track G arc
            sa0 = world.get_story_arcs("hesper_01", account_id=cap_id)
            self.assertTrue(sa0["ok"])
            self.assertEqual(len(sa0["arcs"]), 6)
            by_id = {a["arc_id"]: a for a in sa0["arcs"]}
            for new_aid in ("arc_tycho_shipwright_guild", "arc_pallas_shadow_lanes", "arc_ganymede_breadbasket"):
                self.assertIn(new_aid, by_id)
                self.assertEqual(by_id[new_aid]["total_chapters"], 4)

            # Baseline drydock catalog price before Tycho Shipwright Voucher unlock
            base_cat = world.trade.drydock_catalog_for_ship("hesper_01", account_id=cap_id)
            base_loadout_cost = {r["loadout_id"]: r["cost_cr"] for r in base_cat["loadouts"]}["cargo_pod"]
            base_eff_disc = world.trade.get_account_standing(cap_id)["ceres_combine"]["effective_discount_pct"]

            # 2. Complete arc_tycho_shipwright_guild (4 chapters) -> unlock_tycho_refit_discount
            node.engineering.main_fuel_kg = max(float(node.engineering.main_fuel_kg), 250.0)
            node.engineering.hull_integrity = 1.0
            world.trade.custody_receipts["f04_seed_rcpt"] = {"receipt_id": "f04_seed_rcpt", "kind": "TEST"}

            self.assertTrue(world.start_story_arc("arc_tycho_shipwright_guild", account_id=cap_id, ship_id="hesper_01")["ok"])
            c1 = world.claim_story_arc_chapter("arc_tycho_shipwright_guild", account_id=cap_id, ship_id="hesper_01", choice_id="combine_expedite")
            self.assertTrue(c1["ok"], c1)
            self.assertEqual(c1["rival_faction_id"], "ceres_combine")
            self.assertEqual(c1["rival_standing_delta"], 2)

            c2 = world.claim_story_arc_chapter("arc_tycho_shipwright_guild", account_id=cap_id, ship_id="hesper_01", choice_id="strict_log")
            self.assertTrue(c2["ok"], c2)
            c3 = world.claim_story_arc_chapter("arc_tycho_shipwright_guild", account_id=cap_id, ship_id="hesper_01", choice_id="open_assay")
            self.assertTrue(c3["ok"], c3)
            c4 = world.claim_story_arc_chapter("arc_tycho_shipwright_guild", account_id=cap_id, ship_id="hesper_01", choice_id="guild_voucher")
            self.assertTrue(c4["ok"], c4)
            self.assertTrue(c4["arc_completed"])
            self.assertEqual(c4["granted_unlock"], "unlock_tycho_refit_discount")

            # Verify +10% drydock discount takes effect immediately
            after_eff_disc = world.trade.get_account_standing(cap_id)["ceres_combine"]["effective_discount_pct"]
            self.assertEqual(after_eff_disc, base_eff_disc + 10)
            after_cat = world.trade.drydock_catalog_for_ship("hesper_01", account_id=cap_id)
            after_loadout_cost = {r["loadout_id"]: r["cost_cr"] for r in after_cat["loadouts"]}["cargo_pod"]
            self.assertLess(after_loadout_cost, base_loadout_cost)

            # 3. Complete arc_pallas_shadow_lanes (with running-cold gate & cross-faction heat/standing)
            self.assertTrue(world.start_story_arc("arc_pallas_shadow_lanes", account_id=cap_id, ship_id="hesper_01")["ok"])
            # Undock so ch1 comms_or_undock passes
            node.fidelity = "COAST_ANALYTIC"
            node.docked_station_id = None
            p1 = world.claim_story_arc_chapter("arc_pallas_shadow_lanes", account_id=cap_id, ship_id="hesper_01", choice_id="quiet_burst")
            self.assertTrue(p1["ok"], p1)
            self.assertEqual(p1["heat_delta"], 5)
            self.assertEqual(world.trade.get_faction_heat(cap_id, "coalition_navy"), 5)

            # ch2 running_cold_check fails when HOT
            node.engineering.radiator_deployed = True
            actor.radiator_deployed = True
            node.last_delivered_thrust_n = 4000.0
            actor.delivered_thrust_n = 4000.0
            p2_blk = world.claim_story_arc_chapter("arc_pallas_shadow_lanes", account_id=cap_id, ship_id="hesper_01", choice_id="ghost_pass")
            self.assertFalse(p2_blk["ok"])
            self.assertEqual(p2_blk["reason"], "objective_incomplete")

            # ch2 passes when COLD and applies rival_standing_delta + heat_delta
            node.engineering.radiator_deployed = False
            actor.radiator_deployed = False
            node.last_delivered_thrust_n = 0.0
            actor.delivered_thrust_n = 0.0
            node.engineering.drive_temp_k = 400.0
            p2 = world.claim_story_arc_chapter("arc_pallas_shadow_lanes", account_id=cap_id, ship_id="hesper_01", choice_id="ghost_pass")
            self.assertTrue(p2["ok"], p2)
            self.assertEqual(p2["rival_faction_id"], "coalition_navy")
            self.assertEqual(p2["rival_standing_delta"], -2)
            self.assertEqual(world.trade.get_faction_heat(cap_id, "coalition_navy"), 15)

            p3 = world.claim_story_arc_chapter("arc_pallas_shadow_lanes", account_id=cap_id, ship_id="hesper_01", choice_id="skim_manifest")
            self.assertTrue(p3["ok"], p3)
            self.assertEqual(world.trade.get_faction_heat(cap_id, "ceres_combine"), 10)

            # ch4 high_depot_or_haul
            node.fidelity = "DOCKED"
            node.docked_station_id = "ceres_high_depot"
            p4 = world.claim_story_arc_chapter("arc_pallas_shadow_lanes", account_id=cap_id, ship_id="hesper_01", choice_id="keep_shadow_codes")
            self.assertTrue(p4["ok"], p4)
            self.assertTrue(p4["arc_completed"])
            self.assertEqual(p4["granted_unlock"], "unlock_shadow_manifest")

            # Verify unlock_shadow_manifest reduces failed customs evade_cold heat from +25 to +15
            node.engineering.radiator_deployed = True
            actor.radiator_deployed = True
            node.last_delivered_thrust_n = 4000.0
            actor.delivered_thrust_n = 4000.0
            h_hot = world.comms.trigger_encounter(
                ship_id="hesper_01", encounter_kind="CUSTOMS_INSPECTION",
                station_id="ceres_low_depot", now_ns=now_ns + 10, respect_light_delay=False,
            )
            r_hot = world.comms.reply_to_hail(
                ship_id="hesper_01", hail_id=h_hot["hail"]["id"], choice_id="evade_cold",
                principal_id=cap_id, session="s1", now_ns=now_ns + 10,
                trade=world.trade, combat=world.combat, runtime=world.runtime,
            )
            self.assertTrue(r_hot["ok"])
            self.assertEqual(r_hot["heat_delta"], 15)  # 25 - 10 Shadow Manifest reduction
            self.assertEqual(world.trade.get_faction_heat(cap_id, "ceres_combine"), 25)

            # 4. Verify reload persistence of unlocks & unlock_jovian_priority_berth tariff waiver
            world.persist(clean_shutdown=True)
            world.close(clean_shutdown=True)

            w2 = open_ceres_universe(db, universe_id=world.runtime.universe_id)
            try:
                sa2 = w2.get_story_arcs("hesper_01", account_id=cap_id)
                self.assertEqual(sa2["unlock_ids"], ["unlock_shadow_manifest", "unlock_tycho_refit_discount"])
                self.assertEqual(w2.trade.get_account_standing(cap_id)["ceres_combine"]["refit_bonus_pct"], 10)

                # Before Jovian Priority Berth: WATCHLIST charges +15% tariff
                self.assertEqual(w2.trade.get_port_consequence(cap_id, "ceres_low_depot")["port_status"], "WATCHLIST")
                self.assertEqual(w2.trade.get_port_consequence(cap_id, "ceres_low_depot")["tariff_surcharge_pct"], 15)

                # Complete arc_ganymede_breadbasket (4 chapters) -> waives WATCHLIST tariff, still denies >= 60
                n2 = w2.scheduler.nodes["hesper_01"]
                n2.fidelity = "DOCKED"
                n2.docked_station_id = "ceres_low_depot"
                self.assertTrue(w2.start_story_arc("arc_ganymede_breadbasket", account_id=cap_id, ship_id="hesper_01")["ok"])
                self.assertTrue(w2.claim_story_arc_chapter("arc_ganymede_breadbasket", account_id=cap_id, ship_id="hesper_01")["ok"])
                n2.docked_station_id = "ceres_high_depot"
                self.assertTrue(w2.claim_story_arc_chapter("arc_ganymede_breadbasket", account_id=cap_id, ship_id="hesper_01")["ok"])
                from dataclasses import replace as dc_replace
                n2.profile = dc_replace(n2.profile, profile_id="epstein_torch")
                n2.engineering.main_fuel_cap_kg = 600.0
                n2.engineering.main_fuel_kg = 400.0
                self.assertTrue(w2.claim_story_arc_chapter("arc_ganymede_breadbasket", account_id=cap_id, ship_id="hesper_01")["ok"])
                g4 = w2.claim_story_arc_chapter("arc_ganymede_breadbasket", account_id=cap_id, ship_id="hesper_01")
                self.assertTrue(g4["ok"], g4)
                self.assertEqual(g4["granted_unlock"], "unlock_jovian_priority_berth")

                pc_waived = w2.trade.get_port_consequence(cap_id, "ceres_low_depot")
                self.assertEqual(pc_waived["port_status"], "WATCHLIST")
                self.assertEqual(pc_waived["tariff_surcharge_pct"], 0)
                self.assertTrue(pc_waived["priority_berth_waiver"])

                # DENIED (>= 60 heat) still rejects manual docking even with Jovian Priority Berth
                w2.trade.adjust_faction_heat(cap_id, "ceres_combine", 40)
                self.assertEqual(w2.trade.get_port_consequence(cap_id, "ceres_low_depot")["port_status"], "DENIED")
                d_rej = w2._on_manual_dock("hesper_01", "ceres_low_depot", "berth_alpha", cap_id, "s1")
                self.assertFalse(d_rej["ok"])
                self.assertEqual(d_rej["reason"], "port_access_denied_hostile_heat")

                self.assertTrue(w2.trade.reconcile_ledger()["ok"])
            finally:
                w2.close(clean_shutdown=True)

    @unittest.skipUnless(
        bool(shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")),
        "Chrome/Chromium binary required for CDP expanded story arcs verification",
    )
    def test_02_rest_and_web_cdp_six_arcs_and_unlocks(self) -> None:
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        assert chrome is not None
        with tempfile.TemporaryDirectory(prefix="f04_cdp_") as td:
            td_p = Path(td)
            with mock.patch.dict(os.environ, {"SSV3_UAT_FEEDBACK_DIR": str(td_p / "fb")}):
                gw = _LiveGwThread(td_p / "f04_cdp.db", seed=5402)
                gw.start()
                try:
                    tok = gw.creds["accounts"]["captain"]["token"]
                    cap_id = gw.creds["accounts"]["captain"]["account_id"]
                    sc_h, hello = _http_json(f"{gw.url}/api/v2/hello")
                    self.assertEqual(sc_h, 200)
                    self.assertTrue(hello["server_capabilities"]["pu_story_arcs_expanded"])

                    # Grant an unlock so the Active Career Unlocks badge renders cleanly in Web UI
                    gw.world.story_arcs._unlocks[cap_id] = ["unlock_tycho_refit_discount"]
                    gw.world.story_arcs.revision += 1

                    async def _run_cdp() -> None:
                        async with cdp_chrome(chrome, td_p, "f04-web") as browser:
                            await browser.call("Emulation.setDeviceMetricsOverride", width=1440, height=960, deviceScaleFactor=1, mobile=False)
                            await browser.navigate(f"{gw.url}/universe#token={tok}&ship=hesper_01")
                            await browser.wait(
                                "document.getElementById('puStoryArcsDetails') && document.querySelectorAll('#puStoryArcsList .pu-fleet-card').length === 6",
                                "6 expanded story arc cards loaded",
                                timeout=12.0,
                            )
                            ev = await browser.call("Runtime.evaluate", expression="""(() => {
                                const det = document.getElementById('puStoryArcsDetails');
                                det.open = true;
                                const uRow = document.getElementById('puStoryArcsUnlocksRow');
                                return {
                                    arcCount: document.querySelectorAll('#puStoryArcsList .pu-fleet-card').length,
                                    unlockText: uRow ? uRow.textContent : '',
                                    hasLabels: (document.getElementById('puStoryArcsList')?.textContent || '').includes('COMPLETION UNLOCK:'),
                                };
                            })()""", returnByValue=True)
                            self.assertNotIn("exceptionDetails", ev, ev)
                            info = ev["result"].get("value") or {}
                            self.assertEqual(info["arcCount"], 6, info)
                            self.assertIn("Wick Yard Shipwright Voucher", info["unlockText"], info)
                            self.assertTrue(info["hasLabels"], info)
                            self.assertEqual(getattr(browser, "page_errors", []), [])

                    asyncio.run(_run_cdp())
                finally:
                    gw.stop()


if __name__ == "__main__":
    unittest.main()
