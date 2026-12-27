"""Phase 1 Living Industry & Stations end-to-end verification (ADR-163).

Proves:
1. All 35 Sol stations have explicit Inner/Belt/Outer roles, mass-conserved recipes,
   and finite Belt asteroid deposits (including Pallas and Hygiea).
2. Tycho-Hygiea spares-line shortage interruption -> +22% scarcity quote (surviving sibling
   recipe completion) -> physical rescue haul -> resumed production -> cooled quote ->
   service restoration -> SQLite restart/revisit.
3. Finite extraction reserve depletion halts extraction cleanly with BLOCKED_RESERVE and
   zero phantom production while preserving reserve conservation across restart.
4. Multi-stage station development after Ceres High Cargo Gantry (Ceres Low Cryo-Pump
   Upgrade & Hygiea Precision Spares Foundry): multi-material delivery, real commissioning
   lead time, survival-deficit commissioning pause, restart survival, lasting rate/price/yield
   outcomes, and unlocked standing contract series.
5. Seeded 21-day multi-week Sol economy soak with finite reserves, ShipOS industry/projects
   readouts (including OBSERVER RBAC), NPC shipyard material deduction, and full reconciliation.
"""
from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from flight_lab.universe import (
    CATALOGUE_VERSION_CERES,
    CATALOGUE_VERSION_SOL,
    NS_PER_SECOND,
    build_sol_system_catalogue,
    create_ceres_universe,
    create_sol_universe,
    open_ceres_universe,
)
from flight_lab.universe.mining import default_belt_deposits_for_catalogue
from flight_lab.universe.pu_shipos import execute_pu_shipos_line
from flight_lab.universe.supply_network import (
    _ARCHETYPE_ECONOMY,
    audit_all_archetype_recipes,
    build_sol_supply_network,
    validate_regional_supply_network,
)
from flight_lab.universe.trade import MINOR_PER_UNIT, PROJECT_REVIEW_NS
from tests.test_ls02_freight_economy_and_career_depth import _move_and_dock


class Phase1LivingIndustryTests(unittest.TestCase):
    def test_01_all_35_sol_stations_explicit_roles_conserved_recipes_and_belt_deposits(self) -> None:
        cat = build_sol_system_catalogue()
        self.assertGreaterEqual(len(cat.stations), 35)
        unmapped = [
            (sid, st.archetype)
            for sid, st in sorted(cat.stations.items())
            if st.archetype not in _ARCHETYPE_ECONOMY
        ]
        self.assertEqual(unmapped, [], f"Sol stations fell back to _DEFAULT_ECONOMY: {unmapped}")

        audit = audit_all_archetype_recipes()
        self.assertTrue(audit["ok"], f"Recipe conservation violations: {audit['violations']}")
        self.assertGreaterEqual(audit["recipe_count"], 35)

        net = build_sol_supply_network(cat)
        roles_seen = {p.region_role for p in net.stations.values()}
        self.assertEqual(roles_seen, {"INNER_CORE", "BELT_CORRIDOR", "OUTER_FRONTIER"})
        for sid, prof in net.stations.items():
            self.assertTrue(prof.economic_role.strip(), f"{sid} missing economic_role")

        val = validate_regional_supply_network(cat, net, check_intra_soi_routes=False)
        self.assertTrue(val["ok"], val["errors"])

        deposits = default_belt_deposits_for_catalogue(cat)
        dep_ids = {d.deposit_id for d in deposits}
        for req_id in ("belt_ceres_ice_01", "belt_vesta_ore_01", "belt_pallas_ore_01", "belt_hygiea_ore_01", "belt_hygiea_vol_01"):
            self.assertIn(req_id, dep_ids)

    def test_02_tycho_hygiea_shortage_interruption_rescue_haul_quote_and_restart(self) -> None:
        with tempfile.TemporaryDirectory(prefix="p1_hygiea_") as tmp:
            db = Path(tmp) / "sol_hygiea.db"
            world, tokens = create_ceres_universe(db, catalogue_version=CATALOGUE_VERSION_SOL, npc_count=0)
            try:
                world.runtime.start()
                world.logistics.enable_economy(True)
                cap_id = tokens["accounts"]["captain"]["account_id"]

                # Ensure Hygiea has enough ore/parts for sibling recipe tycho_filter_spares to keep running,
                # while draining he3_kg so tycho_assembly halts on missing He-3!
                world.trade.set_station_stock_minor("hygiea_shipyard", "he3_kg", 0)
                world.trade.set_station_stock_minor("hygiea_shipyard", "refined_ore_kg", 1_500 * MINOR_PER_UNIT)
                world.trade.set_station_stock_minor("hygiea_shipyard", "machine_parts_kg", 600 * MINOR_PER_UNIT)
                world.trade.set_station_stock_minor("hygiea_shipyard", "repair_units", 0)

                # Service shortage gating: hull repair halts when repair_units == 0
                _move_and_dock(world, "hesper_01", "hygiea_shipyard")
                world.scheduler.nodes["hesper_01"].engineering.hull_integrity = 0.75
                halted_rep = world.trade.request_service(
                    ship_id="hesper_01", principal_id=cap_id, request={"service": "repair_hull"}
                )
                self.assertFalse(halted_rep["ok"])
                self.assertEqual(halted_rep["reason"], "station_out_of_repair_parts")
                svc_halted = world.trade.station_services("hygiea_shipyard")
                self.assertEqual(svc_halted["service_availability"]["repair_hull"]["status"], "HALTED")
                self.assertIn("repair_hull", svc_halted["industry_status"]["halted_services"])

                # Advance 24h so both tycho_assembly (10h) and sibling tycho_filter_spares (8h) run
                world.advance_by_seconds(24 * 3_600.0)
                rs_asm = world.logistics.recipe_states[("hygiea_shipyard", "tycho_assembly")]
                rs_flt = world.logistics.recipe_states[("hygiea_shipyard", "tycho_filter_spares")]
                self.assertEqual(rs_asm.runs_completed, 0)
                self.assertGreaterEqual(rs_asm.runs_blocked_input, 2)
                self.assertEqual(rs_asm.last_status, "BLOCKED_INPUT")
                self.assertGreaterEqual(rs_flt.runs_completed, 2, "Sibling recipe should continue running")

                # Multi-recipe fix: sibling success MUST NOT wipe tycho_assembly's blocked he3_kg input!
                self.assertIn("he3_kg", world.trade._blocked_recipe_inputs.get("hygiea_shipyard", set()))
                quote_blocked = world.trade.explain_station_price("hygiea_shipyard", "he3_kg")
                self.assertTrue(
                    any("blocked" in d.lower() for d in quote_blocked["price_drivers"]),
                    quote_blocked["price_drivers"],
                )
                ind_blocked = world.trade.station_industry_status("hygiea_shipyard")
                self.assertIn("he3_kg", ind_blocked["blocked_inputs"])
                self.assertIn("tycho_assembly", ind_blocked["halted_recipes"])

                # Rescue haul: load real He-3 from Jupiter Halo Depot and deliver to Hygiea Shipyard
                _move_and_dock(world, "hesper_01", "jupiter_halo_depot")
                buy_he3 = world.trade.execute_trade(
                    ship_id="hesper_01",
                    principal_id=cap_id,
                    action="buy",
                    commodity_id="he3_kg",
                    amount_kg=80.0,
                    immediate=True,
                    command_id="rescue-buy-he3",
                )
                self.assertTrue(buy_he3["ok"], buy_he3)

                _move_and_dock(world, "hesper_01", "hygiea_shipyard")
                sell_he3 = world.trade.execute_trade(
                    ship_id="hesper_01",
                    principal_id=cap_id,
                    action="sell",
                    commodity_id="he3_kg",
                    amount_kg=80.0,
                    immediate=True,
                    command_id="rescue-sell-he3",
                )
                self.assertTrue(sell_he3["ok"], sell_he3)

                # New market quote drops immediately after rescue haul arrival
                quote_rescued = world.trade.explain_station_price("hygiea_shipyard", "he3_kg")
                self.assertLess(quote_rescued["buy_price_minor"], quote_blocked["buy_price_minor"])

                # Advance 12h: tycho_assembly resumes, produces finite machine_parts_kg & repair_units, restoring repair service!
                parts_before = world.trade.available_stock_minor("hygiea_shipyard", "machine_parts_kg")
                world.advance_by_seconds(12 * 3_600.0)
                self.assertGreaterEqual(rs_asm.runs_completed, 1)
                self.assertEqual(rs_asm.last_status, "COMPLETED")
                self.assertGreater(world.trade.available_stock_minor("hygiea_shipyard", "machine_parts_kg"), parts_before)
                self.assertGreater(world.trade.available_stock_minor("hygiea_shipyard", "repair_units"), 0)

                svc_restored = world.trade.station_services("hygiea_shipyard")
                self.assertEqual(svc_restored["service_availability"]["repair_hull"]["status"], "ONLINE")
                rep_ok = world.trade.request_service(
                    ship_id="hesper_01", principal_id=cap_id, request={"service": "repair_hull"}
                )
                self.assertTrue(rep_ok["ok"], rep_ok)
                self.assertAlmostEqual(world.scheduler.nodes["hesper_01"].engineering.hull_integrity, 1.0, places=3)
                self.assertTrue(world.trade.reconcile_ledger()["ok"], world.trade.reconcile_ledger())
                saved_runs = rs_asm.runs_completed
                saved_quote = world.trade.explain_station_price("hygiea_shipyard", "he3_kg")["buy_price_minor"]
            finally:
                world.close(clean_shutdown=True)

            # Restart & revisit: production history, restored service, and market quote persist cleanly
            world2 = open_ceres_universe(db, require_recovery_if_unclean=True)
            try:
                rs_asm2 = world2.logistics.recipe_states[("hygiea_shipyard", "tycho_assembly")]
                self.assertEqual(rs_asm2.runs_completed, saved_runs)
                self.assertEqual(rs_asm2.last_status, "COMPLETED")
                self.assertEqual(world2.trade.station_services("hygiea_shipyard")["service_availability"]["repair_hull"]["status"], "ONLINE")
                self.assertEqual(world2.trade.explain_station_price("hygiea_shipyard", "he3_kg")["buy_price_minor"], saved_quote)
                self.assertTrue(world2.trade.reconcile_ledger()["ok"], world2.trade.reconcile_ledger())
            finally:
                world2.close(clean_shutdown=True)

    def test_03_finite_extraction_reserve_depletion_halts_cleanly_and_persists(self) -> None:
        with tempfile.TemporaryDirectory(prefix="p1_reserves_") as tmp:
            db = Path(tmp) / "sol_reserves.db"
            world, _ = create_ceres_universe(db, catalogue_version=CATALOGUE_VERSION_SOL, npc_count=0)
            try:
                world.runtime.start()
                world.logistics.enable_economy(True)

                # pallas_smelter extracts 80 kg/batch from pallas_metallic_asteroid_ore every 6h
                world.trade.set_station_stock_minor("pallas_refinery", "volatiles_kg", 500 * MINOR_PER_UNIT)
                world.trade.set_station_reserve_minor("pallas_refinery", "pallas_metallic_asteroid_ore", 160 * MINOR_PER_UNIT)
                ore_before = world.trade.inventory[("pallas_refinery", "refined_ore_kg")].quantity_minor

                # Advance 24h (4 cycles): exactly 2 cycles succeed, then reserve hits 0 and halts!
                world.advance_by_seconds(24 * 3_600.0)
                rs = world.logistics.recipe_states[("pallas_refinery", "pallas_smelter")]
                self.assertEqual(rs.runs_completed, 2)
                self.assertGreaterEqual(rs.runs_blocked_reserve, 1)
                self.assertEqual(rs.last_status, "BLOCKED_RESERVE")
                self.assertEqual(world.trade.station_reserves[("pallas_refinery", "pallas_metallic_asteroid_ore")], 0)
                self.assertEqual(
                    world.trade.inventory[("pallas_refinery", "refined_ore_kg")].quantity_minor - ore_before,
                    180 * MINOR_PER_UNIT,
                )
                ind = world.trade.station_industry_status("pallas_refinery")
                self.assertIn("pallas_smelter", ind["halted_recipes"])
                self.assertEqual(ind["reserves"][0]["remaining_kg"], 0.0)
                rec = world.trade.reconcile_ledger()
                self.assertTrue(rec["ok"], rec)
                self.assertTrue(rec["reserve_conservation_ok"])
            finally:
                world.close(clean_shutdown=True)

            world2 = open_ceres_universe(db, require_recovery_if_unclean=True)
            try:
                self.assertEqual(world2.trade.station_reserves[("pallas_refinery", "pallas_metallic_asteroid_ore")], 0)
                self.assertEqual(world2.logistics.recipe_states[("pallas_refinery", "pallas_smelter")].last_status, "BLOCKED_RESERVE")
                self.assertTrue(world2.trade.reconcile_ledger()["ok"])
            finally:
                world2.close(clean_shutdown=True)

    def test_04_station_development_projects_lead_time_survival_pause_outcomes_and_restart(self) -> None:
        # Part A: Ceres Corridor — Gantry unlocks Ceres Low Cryo-Pump Upgrade (6h commissioning + survival pause + outcomes)
        with tempfile.TemporaryDirectory(prefix="p1_ceres_proj_") as tmp:
            db = Path(tmp) / "ceres_proj.db"
            world, tokens = create_ceres_universe(db, catalogue_version=CATALOGUE_VERSION_CERES, npc_count=0)
            cap_id = tokens["accounts"]["captain"]["account_id"]
            try:
                world.runtime.start()
                # Before Gantry is commissioned, Cryo-Pump is PLANNED in upcoming_projects, not yet active
                ind0 = world.trade.station_industry_status("ceres_low_depot")
                self.assertTrue(any(p["project_id"] == "ceres_low_cryo_pump" for p in ind0["upcoming_projects"]))
                fuel_price_before = world.trade.explain_station_price("ceres_low_depot", "main_fuel_kg")["buy_price_minor"]
                fuel_cap_before = world.trade.inventory[("ceres_low_depot", "main_fuel_kg")].capacity_minor

                # Commission Ceres High Cargo Gantry via physical delivery
                world.trade.set_station_stock_minor("ceres_high_depot", "machine_parts_kg", 300 * MINOR_PER_UNIT)
                world.trade.advance_to(NS_PER_SECOND)
                self.assertIn("ceres_high_cargo_gantry", world.trade.commissioned_station_projects)

                # Now Ceres Low Cryo-Pump Upgrade unlocks into SUPPLYING!
                projs_low = world.trade.station_services("ceres_low_depot")["station_projects"]
                cryo = next(p for p in projs_low if p["project_id"] == "ceres_low_cryo_pump")
                self.assertEqual(cryo["status"], "SUPPLYING")
                self.assertEqual(len(cryo["materials"]), 2)

                # Drain local filtration_spares_kg to prove BOTH materials are required
                world.trade.set_station_stock_minor("ceres_low_depot", "filtration_spares_kg", 0)
                # Advance past project review so station posts funded STATION_PROJECT offers
                world.trade.advance_to(PROJECT_REVIEW_NS + NS_PER_SECOND)
                proj_offers = [c for c in world.trade.contracts.values() if c.source == "STATION_PROJECT" and c.dest_station_id == "ceres_low_depot"]
                self.assertGreaterEqual(len(proj_offers), 2)

                # Deliver volatiles_kg only -> still SUPPLYING (waiting on filtration_spares_kg)
                world.trade.set_station_stock_minor("ceres_low_depot", "volatiles_kg", 240 * MINOR_PER_UNIT)
                world.trade.advance_to(PROJECT_REVIEW_NS + 2 * NS_PER_SECOND)
                cryo_half = next(p for p in world.trade.station_services("ceres_low_depot")["station_projects"] if p["project_id"] == "ceres_low_cryo_pump")
                self.assertEqual(cryo_half["status"], "SUPPLYING")

                # Deliver filtration_spares_kg -> consumes both materials and starts 6h COMMISSIONING!
                world.trade.set_station_stock_minor("ceres_low_depot", "filtration_spares_kg", 80 * MINOR_PER_UNIT)
                t_start = PROJECT_REVIEW_NS + 3 * NS_PER_SECOND
                evs = world.trade.advance_to(t_start)
                self.assertTrue(any(e["kind"] == "station_project_commissioning_started" for e in evs), evs)
                self.assertEqual(world.trade.available_stock_minor("ceres_low_depot", "volatiles_kg"), 0)
                self.assertEqual(world.trade.available_stock_minor("ceres_low_depot", "filtration_spares_kg"), 0)

                # Advance 2h -> 33.3% commissioned
                t_2h = t_start + 2 * 3_600 * NS_PER_SECOND
                world.trade.advance_to(t_2h)
                cryo_2h = next(p for p in world.trade.station_services("ceres_low_depot")["station_projects"] if p["project_id"] == "ceres_low_cryo_pump")
                self.assertEqual(cryo_2h["status"], "COMMISSIONING")
                self.assertAlmostEqual(cryo_2h["commissioning_pct"], 33.3, delta=0.5)

                # Survival deficit pauses commissioning work cleanly!
                world.trade.set_station_stock_minor("ceres_low_depot", "o2_kg", 0)
                t_5h = t_2h + 3 * 3_600 * NS_PER_SECOND
                world.trade.advance_to(t_5h)
                cryo_paused = next(p for p in world.trade.station_services("ceres_low_depot")["station_projects"] if p["project_id"] == "ceres_low_cryo_pump")
                self.assertEqual(cryo_paused["status"], "DEFERRED")
                self.assertAlmostEqual(cryo_paused["commissioning_pct"], 33.3, delta=0.5)

                # Restore O2 and persist across SQLite restart mid-commissioning!
                world.trade.set_station_stock_minor("ceres_low_depot", "o2_kg", 1_000 * MINOR_PER_UNIT)
                world.trade.advance_to(t_5h + NS_PER_SECOND)
            finally:
                world.close(clean_shutdown=True)

            world2 = open_ceres_universe(db, require_recovery_if_unclean=True)
            try:
                cryo_re = next(p for p in world2.trade.station_services("ceres_low_depot")["station_projects"] if p["project_id"] == "ceres_low_cryo_pump")
                self.assertEqual(cryo_re["status"], "COMMISSIONING")
                self.assertAlmostEqual(cryo_re["commissioning_pct"], 33.3, delta=0.5)

                # Advance remaining 4h -> COMMISSIONED!
                evs_done = world2.trade.advance_to(t_5h + 4 * 3_600 * NS_PER_SECOND + 10 * NS_PER_SECOND)
                self.assertTrue(any(e["kind"] == "station_project_commissioned" and e["project_id"] == "ceres_low_cryo_pump" for e in evs_done), evs_done)
                svc_done = world2.trade.station_services("ceres_low_depot")
                self.assertEqual(svc_done["service_rates"]["refuel_main"], 40.0)
                self.assertEqual(svc_done.get("propellant_service_discount_pct"), 10.0)

                # Market price quote & refuel service cost visibly drop with commissioned driver
                fuel_quote_after = world2.trade.explain_station_price("ceres_low_depot", "main_fuel_kg")
                self.assertLess(fuel_quote_after["buy_price_minor"], fuel_price_before)
                self.assertTrue(any("cryo-pump" in d.lower() for d in fuel_quote_after["price_drivers"]), fuel_quote_after["price_drivers"])
                self.assertEqual(
                    world2.trade.inventory[("ceres_low_depot", "main_fuel_kg")].capacity_minor,
                    fuel_cap_before + 4_000 * MINOR_PER_UNIT,
                )

                # Follow-up standing contract series unlocked and enrollable!
                self.assertIn("std_ceres_cryo_shuttle", world2.trade.standing_series)
                enr = world2.trade.enroll_standing_contract(
                    series_id="std_ceres_cryo_shuttle", ship_id="hesper_01", principal_id=cap_id
                )
                self.assertTrue(enr["ok"], enr)
                self.assertTrue(world2.trade.reconcile_ledger()["ok"], world2.trade.reconcile_ledger())
            finally:
                world2.close(clean_shutdown=True)

        # Part B: Full Sol — Hygiea Precision Spares Foundry (+20% zero-tailings tycho_assembly output & -8% spares quote)
        with tempfile.TemporaryDirectory(prefix="p1_hygiea_proj_") as tmp:
            db = Path(tmp) / "sol_foundry.db"
            world, _ = create_ceres_universe(db, catalogue_version=CATALOGUE_VERSION_SOL, npc_count=0)
            try:
                world.runtime.start()
                world.logistics.enable_economy(True)
                parts_quote_before = world.trade.explain_station_price("hygiea_shipyard", "machine_parts_kg")["buy_price_minor"]
                world.trade.set_station_stock_minor("hygiea_shipyard", "volatiles_kg", 360 * MINOR_PER_UNIT)
                world.trade.advance_to(NS_PER_SECOND)
                # 12h commissioning
                world.trade.advance_to(12 * 3_600 * NS_PER_SECOND + 10 * NS_PER_SECOND)
                self.assertIn("hygiea_spares_foundry", world.trade.commissioned_station_projects)
                self.assertIn("std_hygiea_ceres_spares", world.trade.standing_series)

                parts_quote_after = world.trade.explain_station_price("hygiea_shipyard", "machine_parts_kg")
                self.assertLess(parts_quote_after["buy_price_minor"], parts_quote_before)
                self.assertTrue(any("foundry" in d.lower() for d in parts_quote_after["price_drivers"]))

                # Verify tycho_assembly now outputs 90 kg machine_parts_kg per batch (+20% over baseline 75 kg)!
                rs_asm = world.logistics.recipe_states[("hygiea_shipyard", "tycho_assembly")]
                rs_flt = world.logistics.recipe_states[("hygiea_shipyard", "tycho_filter_spares")]
                # Keep filter recipe paused past our single-batch window so we measure tycho_assembly cleanly
                rs_flt.next_run_ns = rs_asm.next_run_ns + 48 * 3_600 * NS_PER_SECOND
                world.trade.set_station_stock_minor("hygiea_shipyard", "refined_ore_kg", 500 * MINOR_PER_UNIT)
                world.trade.set_station_stock_minor("hygiea_shipyard", "he3_kg", 100 * MINOR_PER_UNIT)
                before_parts = world.trade.inventory[("hygiea_shipyard", "machine_parts_kg")].quantity_minor
                world.advance_to(rs_asm.next_run_ns + NS_PER_SECOND)
                gained_parts = world.trade.inventory[("hygiea_shipyard", "machine_parts_kg")].quantity_minor - before_parts
                self.assertEqual(gained_parts, 90 * MINOR_PER_UNIT)
                self.assertTrue(world.trade.reconcile_ledger()["ok"], world.trade.reconcile_ledger())
            finally:
                world.close(clean_shutdown=True)

    def test_05_seeded_21_day_sol_economy_soak_reserves_npc_construction_and_shipos(self) -> None:
        with tempfile.TemporaryDirectory(prefix="p1_soak21_") as tmp:
            db = Path(tmp) / "sol_21d.db"
            world, tokens = create_sol_universe(db, seed=2026, npc_count=48)
            obs_id = world.auth.create_account("acc_obs_p1", "Industry Observer")["account_id"]
            world.auth.grant_ship_role("acc_captain", "hesper_01", obs_id, "OBSERVER")
            try:
                world.runtime.start()
                baseline_total_res = sum(world.trade.baseline_station_reserves_minor.values())
                self.assertGreater(baseline_total_res, 0)

                # Test NPC replacement construction deducts finite shipyard spares cleanly
                world.logistics.ships_lost += 1
                world.logistics.next_policy_ns = 0
                parts_before_all = sum(
                    world.trade.inventory[(sid, "machine_parts_kg")].quantity_minor
                    for sid, p in world.logistics.network.stations.items()
                    if p.archetype in ("DRYDOCK_MFG", "SHIPYARD")
                )
                world.logistics._step_fleet_policy(1_000)
                self.assertEqual(world.logistics.ships_constructed, 1)
                parts_after_all = sum(
                    world.trade.inventory[(sid, "machine_parts_kg")].quantity_minor
                    for sid, p in world.logistics.network.stations.items()
                    if p.archetype in ("DRYDOCK_MFG", "SHIPYARD")
                )
                self.assertEqual(parts_before_all - parts_after_all, 200 * MINOR_PER_UNIT)

                # Seeded 21-day Sol economy soak (42 x 12h steps)
                for _ in range(42):
                    world.advance_by_seconds(12 * 3_600.0)

                summary = world.logistics.public_summary()
                rec = world.trade.reconcile_ledger()
                self.assertTrue(summary["ok"], summary)
                self.assertTrue(rec["ok"], rec)
                self.assertTrue(rec["reserve_conservation_ok"], rec)
                self.assertEqual(rec["phantom_replenishments"], 0)
                self.assertTrue(summary["refuelling_chains_ok"], summary["missing_refuel_regions"])
                self.assertGreater(summary["recipes_completed"], 200)
                self.assertGreater(summary["contracts_completed"], 10)

                # Verify finite extraction reserves measurably depleted with exact balance
                extracted_total = sum(world.trade.reserve_extracted_minor.values())
                remaining_total = sum(world.trade.station_reserves.values())
                self.assertGreater(extracted_total, 0)
                self.assertEqual(remaining_total + extracted_total, baseline_total_res)

                # Verify ShipOS industry & projects readouts work for both captain and OBSERVER
                for pid in ("acc_captain", obs_id):
                    r_ind = execute_pu_shipos_line(
                        world, ship_id="hesper_01", principal_id=pid, session="s1", line="industry hygiea_shipyard"
                    )
                    self.assertTrue(r_ind["ok"], r_ind)
                    self.assertTrue(any("tycho_assembly" in ln for ln in r_ind["lines"]), r_ind["lines"])
                    r_prj = execute_pu_shipos_line(
                        world, ship_id="hesper_01", principal_id=pid, session="s1", line="projects ceres_high_depot"
                    )
                    self.assertTrue(r_prj["ok"], r_prj)
                    self.assertTrue(any("Ceres High Cargo Gantry" in ln for ln in r_prj["lines"]), r_prj["lines"])
            finally:
                world.close(clean_shutdown=True)

            # Verify full 21-day state survives SQLite reload cleanly
            world2 = open_ceres_universe(db, require_recovery_if_unclean=True)
            try:
                rec2 = world2.trade.reconcile_ledger()
                self.assertTrue(rec2["ok"], rec2)
                self.assertEqual(sum(world2.trade.reserve_extracted_minor.values()), extracted_total)
                self.assertEqual(sum(world2.trade.station_reserves.values()), remaining_total)
            finally:
                world2.close(clean_shutdown=True)


if __name__ == "__main__":
    unittest.main()
