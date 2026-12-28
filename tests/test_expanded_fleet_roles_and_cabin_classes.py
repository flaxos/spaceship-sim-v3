"""Expanded Fleet Roles, 3-Class Human Transport, Bulk Mining, Stealth & Research tests (ADR-169)."""
from __future__ import annotations

import math
from pathlib import Path
import tempfile
import unittest

from flight_lab.hulls.loadouts import LOADOUT_PRESETS, apply_loadout_to_hull
from flight_lab.hulls.schema import (
    VALID_HULLS,
    hull_cabin_class,
    hull_mining_yield_multiplier,
    hull_sensor_range_multiplier,
    hull_signature_multiplier,
    load_hull,
    validate_hull,
)
from flight_lab.motion import add
from flight_lab.scale_registry import all_hull_geometries, orbit_camera_distance_m
from flight_lab.simulation import Simulation
from flight_lab.universe.ceres_world import create_ceres_universe, open_ceres_universe
from flight_lab.universe.stealth_and_consequences import compute_ship_stealth_profile


REPO_ROOT = Path(__file__).resolve().parents[1]
MODELS_DIR = REPO_ROOT / "cockpit" / "assets" / "models"


def _place_ship_near_deposit(
    world,
    ship_id: str,
    deposit_id: str,
    *,
    offset_m: tuple[float, float, float],
) -> None:
    now_ns = int(world.runtime.clock.sim_time_ns)
    dep_st = world.mining.get_deposit_state_bci(deposit_id, now_ns)
    assert dep_st is not None, f"missing deposit {deposit_id}"
    _dep, d_pos, d_vel = dep_st
    node = world.scheduler.nodes[ship_id]
    node.fidelity = "COAST_NUMERIC"
    node.docked_station_id = None
    node.docked_berth_id = None
    node.position_m = add(d_pos, offset_m)
    node.velocity_mps = d_vel
    node.epoch_ns = now_ns
    world.sync_ship_actors_from_nodes([ship_id])


class ExpandedFleetRolesAndCabinClassesTests(unittest.TestCase):
    def test_01_all_16_stock_hulls_validate_resolve_glb_and_populate_shipyard(self) -> None:
        self.assertEqual(len(VALID_HULLS), 16)
        geoms = all_hull_geometries()
        gd_reg = (REPO_ROOT / "cockpit" / "scale_registry.gd").read_text(encoding="utf-8")
        blueprint = (REPO_ROOT / "docs" / "FLEET_ROLES_AND_SHIP_CLASSES.md").read_text(encoding="utf-8")

        for hid in VALID_HULLS:
            doc = load_hull(hid)
            validate_hull(doc)
            self.assertIn(hid, geoms)
            vis = str(doc.get("visual_model") or geoms[hid].get("visual_model") or hid)
            self.assertTrue((MODELS_DIR / f"{vis}.glb").is_file(), f"{hid} visual_model {vis}.glb missing")
            self.assertIn(f'"{hid}"', gd_reg, f"{hid} missing from cockpit/scale_registry.gd")
            self.assertIn(hid, blueprint, f"{hid} missing from docs/FLEET_ROLES_AND_SHIP_CLASSES.md")

        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "fleet_catalog.db"
            world, _boot = create_ceres_universe(db_path, universe_id="fleet_cat_01")
            try:
                world.trade.award_standing("acc_captain", "ceres_combine", 55)
                cat = world.trade.drydock_catalog_for_ship(
                    "hesper_01",
                    account_id="acc_captain",
                )
                self.assertTrue(cat["ok"])
                hulls_by_id = {h["hull_id"]: h for h in cat["shipyard_hulls"]}
                loadouts_by_id = {lo["loadout_id"]: lo for lo in cat["loadouts"]}
                self.assertEqual(set(hulls_by_id.keys()), set(VALID_HULLS))
                self.assertEqual(set(loadouts_by_id.keys()), set(LOADOUT_PRESETS.keys()))

                # Licensing gates & specialist metadata
                self.assertEqual(hulls_by_id["umbra_stealth"]["min_standing"], 25)
                self.assertEqual(hulls_by_id["halberd_destroyer"]["min_standing"], 35)
                self.assertEqual(hulls_by_id["aegis_cruiser"]["min_standing"], 50)
                self.assertEqual(hulls_by_id["helios_yacht"]["cabin_class"], "FIRST_CLASS")
                self.assertEqual(hulls_by_id["belter_ferry"]["cabin_class"], "THIRD_CLASS")
                self.assertEqual(hulls_by_id["belter_ferry"]["hab_berths"], 24)
                self.assertAlmostEqual(hulls_by_id["canton_ice_hauler"]["mining_yield_multiplier"], 3.0, places=2)
                self.assertAlmostEqual(hulls_by_id["umbra_stealth"]["signature_multiplier"], 0.28, places=2)
                self.assertAlmostEqual(hulls_by_id["kepler_research"]["sensor_range_multiplier"], 1.85, places=2)
                self.assertEqual(hulls_by_id["kepler_research"]["science_lab_tier"], 2)
                self.assertEqual(hulls_by_id["aegis_cruiser"]["min_crew"], 10)
                self.assertTrue(bool(hulls_by_id["canton_ice_hauler"]["lore_summary"]))
                self.assertEqual(loadouts_by_id["luxury_staterooms"]["min_standing"], 10)
                self.assertEqual(loadouts_by_id["cryo_stealth_baffles"]["min_standing"], 15)
                self.assertEqual(loadouts_by_id["survey_sensor_pod"]["min_standing"], 5)
            finally:
                world.store.close()

    def test_02_three_class_human_transport_certification_g_limits_provisions_and_refit_guard(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "pax_tiers.db"
            world, _boot = create_ceres_universe(db_path, universe_id="pax_tiers_01")
            try:
                now_ns = int(world.runtime.clock.sim_time_ns)
                # Fund captain & stock station materials so we can purchase/refit all 3 passenger classes
                world.trade._transfer_money(
                    debit_wallet_id="wallet_treasury_sol",
                    credit_wallet_id="wallet_player_acc_captain",
                    amount_minor=2_000_000,
                    settlement_ref="test_seed_pax_tiers",
                    reason="test_seed",
                    epoch_ns=now_ns,
                )
                world.trade.award_standing("acc_captain", "ceres_combine", 30)
                for cid, kg in (("machine_parts_kg", 600.0), ("repair_units", 60.0), ("water_ice_kg", 400.0)):
                    add_m = int(round(kg * 1000.0))
                    slot = world.trade.inventory[("ceres_low_depot", cid)]
                    slot.quantity_minor += add_m
                    slot.capacity_minor = max(slot.capacity_minor, slot.quantity_minor + add_m)
                    world.trade.baseline_inventory_minor[cid] += add_m

                # Purchase Belter Ferry (3rd Class, 24 berths) into open berth_gamma
                r_ferry = world.purchase_ship_at_station(
                    "hesper_01",
                    hull_id="belter_ferry",
                    principal_id="acc_captain",
                    command_id="buy-ferry-1",
                )
                self.assertTrue(r_ferry["ok"], r_ferry)
                ferry_id = str(r_ferry["new_ship_id"])

                # Inspect Ceres Low scheduled services across all 3 tiers
                board = world.passengers.build_services_board(station_id="ceres_low_depot")
                by_code = {m["service_code"]: m for m in board["services"]}
                self.assertIn("CERES-STEERAGE-SHIFT", by_code)
                self.assertIn("CERES-STANDARD-LINER", by_code)
                self.assertIn("CERES-VIP-CHARTER", by_code)
                self.assertEqual(by_code["CERES-STEERAGE-SHIFT"]["cabin_class"], "THIRD_CLASS")
                self.assertEqual(by_code["CERES-STANDARD-LINER"]["cabin_class"], "SECOND_CLASS")
                self.assertEqual(by_code["CERES-VIP-CHARTER"]["cabin_class"], "FIRST_CLASS")

                # 1. Third-class ferry cannot accept 2nd or 1st class manifests
                rej_2nd = world.passengers.handle_ship_action(
                    ship_id=ferry_id,
                    principal_id="acc_captain",
                    payload={"action": "accept", "manifest_id": by_code["CERES-STANDARD-LINER"]["manifest_id"]},
                )
                self.assertFalse(rej_2nd["ok"])
                self.assertEqual(rej_2nd["reason"], "insufficient_cabin_class")
                self.assertEqual(rej_2nd["http_status"], 409)

                rej_1st = world.passengers.handle_ship_action(
                    ship_id=ferry_id,
                    principal_id="acc_captain",
                    payload={"action": "accept", "manifest_id": by_code["CERES-VIP-CHARTER"]["manifest_id"]},
                )
                self.assertFalse(rej_1st["ok"])
                self.assertEqual(rej_1st["reason"], "insufficient_cabin_class")

                # Ferry CAN accept & board 12-pax Steerage shift, then undock to free berth_gamma for Helios Yacht
                ok_steer = world.passengers.handle_ship_action(
                    ship_id=ferry_id,
                    principal_id="acc_captain",
                    payload={"action": "board", "manifest_id": by_code["CERES-STEERAGE-SHIFT"]["manifest_id"]},
                )
                self.assertTrue(ok_steer["ok"], ok_steer)
                self.assertAlmostEqual(world.passengers.boarded_provisions_equivalent(ferry_id), 12.0, places=2)
                world.scheduler.nodes[ferry_id].fidelity = "COAST_NUMERIC"
                world.scheduler.nodes[ferry_id].docked_station_id = None
                world.scheduler.nodes[ferry_id].docked_berth_id = None

                r_yacht = world.purchase_ship_at_station(
                    "hesper_01",
                    hull_id="helios_yacht",
                    principal_id="acc_captain",
                    command_id="buy-yacht-1",
                )
                self.assertTrue(r_yacht["ok"], r_yacht)
                yacht_id = str(r_yacht["new_ship_id"])
                self.assertEqual(world.passengers.ship_cabin_class(yacht_id), "FIRST_CLASS")
                self.assertEqual(world.passengers.ship_hab_berths(yacht_id), 8)

                # 2. Second-class hesper_01 (lab_courier) rejects VIP charter until refitted with luxury_staterooms
                rej_h = world.passengers.handle_ship_action(
                    ship_id="hesper_01",
                    principal_id="acc_captain",
                    payload={"action": "accept", "manifest_id": by_code["CERES-VIP-CHARTER"]["manifest_id"]},
                )
                self.assertFalse(rej_h["ok"])
                self.assertEqual(rej_h["reason"], "insufficient_cabin_class")

                # Refit hesper_01 with luxury_staterooms -> FIRST_CLASS (+4 berths = 8)
                ref_lux = world.refit_ship_loadout(
                    "hesper_01",
                    loadout_id="luxury_staterooms",
                    principal_id="acc_captain",
                    command_id="refit-lux-1",
                )
                self.assertTrue(ref_lux["ok"], ref_lux)
                self.assertEqual(world.passengers.ship_cabin_class("hesper_01"), "FIRST_CLASS")
                self.assertEqual(world.passengers.ship_hab_berths("hesper_01"), 8)

                # Board 4 VIPs on hesper_01 -> provisions-equivalent = 4 * 1.65 = 6.6 (exact integer soul headcount = +4)
                vip_mid = by_code["CERES-VIP-CHARTER"]["manifest_id"]
                ok_vip = world.passengers.handle_ship_action(
                    ship_id="hesper_01",
                    principal_id="acc_captain",
                    payload={"action": "board", "manifest_id": vip_mid},
                )
                self.assertTrue(ok_vip["ok"], ok_vip)
                self.assertEqual(world.passengers.boarded_passenger_count("hesper_01"), 4)
                self.assertAlmostEqual(world.passengers.boarded_provisions_equivalent("hesper_01"), 6.6, places=2)

                # Refit downgrade guard: cannot downgrade luxury_staterooms -> steerage_bunks while VIPs aboard!
                rej_down = world.refit_ship_loadout(
                    "hesper_01",
                    loadout_id="steerage_bunks",
                    principal_id="acc_captain",
                    command_id="refit-down-vip",
                )
                self.assertFalse(rej_down["ok"])
                self.assertEqual(rej_down["reason"], "passengers_require_higher_cabin_class")

                # 3. Class-specific G-comfort limit: 0.85 G triggers FIRST_CLASS (>0.65G) penalty after 35s, NOT THIRD_CLASS (<=1.45G)
                world.scheduler.nodes["hesper_01"].engineering.last_accel_g = 0.85
                world.scheduler.nodes[ferry_id].engineering.last_accel_g = 0.85
                ev = world.passengers.advance_to(now_ns + 40_000_000_000)
                self.assertTrue(any(e["ship_id"] == "hesper_01" and e["cabin_class"] == "FIRST_CLASS" for e in ev), ev)
                self.assertFalse(any(e["ship_id"] == ferry_id for e in ev), ev)
                self.assertGreater(world.passengers.manifests[vip_mid].comfort_penalty_minor, 0)
                self.assertEqual(world.passengers.manifests[by_code["CERES-STEERAGE-SHIFT"]["manifest_id"]].comfort_penalty_minor, 0)

                # 4. Persistence across SQLite close/reopen & zero-sum ledger check
                world.persist(clean_shutdown=True, create_checkpoint=True)
                rec = world.trade.reconcile_ledger()
                self.assertTrue(rec["ok"], rec)
            finally:
                world.store.close()

            world2 = open_ceres_universe(db_path, universe_id="pax_tiers_01")
            try:
                self.assertEqual(world2.passengers.ship_cabin_class("hesper_01"), "FIRST_CLASS")
                self.assertEqual(world2.passengers.boarded_passenger_count("hesper_01"), 4)
                self.assertGreater(world2.passengers.manifests[vip_mid].comfort_penalty_minor, 0)
                self.assertTrue(world2.trade.reconcile_ledger()["ok"])
            finally:
                world2.store.close()

    def test_03_bulk_mining_canton_ice_hauler_stealth_umbra_and_research_kepler_mechanics(self) -> None:
        # A. Stealth passive IR detection range & cryo-soak envelope
        sim_corv = Simulation("sector_sandbox_v2", hull_id="corvette_escort", epoch="t_corv")
        sim_umbra = Simulation("sector_sandbox_v2", hull_id="umbra_stealth", epoch="t_umbra")
        corv = sim_corv.ships[sim_corv.primary_ship_id]
        umbra = sim_umbra.ships[sim_umbra.primary_ship_id]
        corv.systems.radiators_deployed = False
        umbra.systems.radiators_deployed = False
        corv.sensors.set_mode("PASSIVE")
        umbra.sensors.set_mode("PASSIVE")
        d_corv = corv.sensors.own_ir_detect_range_m(corv.systems, 0.0)
        d_umbra = umbra.sensors.own_ir_detect_range_m(umbra.systems, 0.0)
        self.assertLessEqual(d_umbra / max(1.0, d_corv), 0.35, f"umbra={d_umbra}, corv={d_corv}")

        # Cryo baffles loadout refit also lowers signature and raises heatsink capacity
        fitted_baffles = apply_loadout_to_hull(load_hull("corvette_escort"), "cryo_stealth_baffles")
        self.assertAlmostEqual(hull_signature_multiplier(fitted_baffles), 0.55, places=2)
        self.assertGreater(float(fitted_baffles["heatsink_max_k"]), float(load_hull("corvette_escort")["heatsink_max_k"]))

        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "specialist_roles.db"
            world, _boot = create_ceres_universe(db_path, universe_id="spec_roles_01")
            try:
                now_ns = int(world.runtime.clock.sim_time_ns)
                world.trade._transfer_money(
                    debit_wallet_id="wallet_treasury_sol",
                    credit_wallet_id="wallet_player_acc_captain",
                    amount_minor=3_000_000,
                    settlement_ref="test_seed_spec",
                    reason="test_seed",
                    epoch_ns=now_ns,
                )
                world.trade.award_standing("acc_captain", "ceres_combine", 40)
                for cid, kg in (("machine_parts_kg", 800.0), ("repair_units", 80.0)):
                    add_m = int(round(kg * 1000.0))
                    slot = world.trade.inventory[("ceres_low_depot", cid)]
                    slot.quantity_minor += add_m
                    slot.capacity_minor = max(slot.capacity_minor, slot.quantity_minor + add_m)
                    world.trade.baseline_inventory_minor[cid] += add_m

                # Buy Canton Ice Hauler (3x mining), deploy to Belt (freeing berth), then buy Kepler Research (1.85x sensors), deploy to Belt, then buy Umbra Stealth
                dep_id = "belt_ceres_ice_01"
                r_canton = world.purchase_ship_at_station(
                    "hesper_01", hull_id="canton_ice_hauler", principal_id="acc_captain", command_id="buy-canton"
                )
                self.assertTrue(r_canton["ok"], r_canton)
                canton_id = str(r_canton["new_ship_id"])
                _place_ship_near_deposit(world, canton_id, dep_id, offset_m=(120.0, 0.0, 0.0))

                r_kepler = world.purchase_ship_at_station(
                    "hesper_01", hull_id="kepler_research", principal_id="acc_captain", command_id="buy-kepler"
                )
                self.assertTrue(r_kepler["ok"], r_kepler)
                kepler_id = str(r_kepler["new_ship_id"])
                _place_ship_near_deposit(world, kepler_id, dep_id, offset_m=(7000.0, 0.0, 0.0))

                r_umbra = world.purchase_ship_at_station(
                    "hesper_01", hull_id="umbra_stealth", principal_id="acc_captain", command_id="buy-umbra"
                )
                self.assertTrue(r_umbra["ok"], r_umbra)
                umbra_id = str(r_umbra["new_ship_id"])

                # Stealth cryo-soak check at 1020 K: Umbra stays running_cold=True, hesper_01 goes TORCH_HOT
                n_umbra = world.scheduler.nodes[umbra_id]
                a_umbra = world.runtime.registry.get(umbra_id).actor
                n_hesper = world.scheduler.nodes["hesper_01"]
                a_hesper = world.runtime.registry.get("hesper_01").actor
                n_umbra.engineering.drive_temp_k = 1020.0
                n_umbra.engineering.radiator_deployed = False
                a_umbra.systems.radiators_deployed = False
                a_umbra.systems.jammer_on = False
                n_hesper.engineering.drive_temp_k = 1020.0
                n_hesper.engineering.radiator_deployed = False
                a_hesper.systems.radiators_deployed = False
                a_hesper.systems.jammer_on = False
                p_umbra = compute_ship_stealth_profile(n_umbra, actor=a_umbra)
                p_hesper = compute_ship_stealth_profile(n_hesper, actor=a_hesper)
                self.assertTrue(p_umbra["running_cold"], p_umbra)
                self.assertTrue(p_umbra["stealth_hull_bonus"])
                self.assertFalse(p_hesper["running_cold"], p_hesper)

                # Kepler long-range prospecting (7,000 m) vs stock lab_courier (5,000 m cap)
                _place_ship_near_deposit(world, "hesper_01", dep_id, offset_m=(7000.0, 0.0, 0.0))
                _place_ship_near_deposit(world, kepler_id, dep_id, offset_m=(7000.0, 0.0, 0.0))

                rej_p = world.prospect_ship_deposit("hesper_01", deposit_id=dep_id, principal_id="acc_captain")
                self.assertFalse(rej_p["ok"])
                self.assertEqual(rej_p["reason"], "outside_prospect_range")

                ok_p = world.prospect_ship_deposit(kepler_id, deposit_id=dep_id, principal_id="acc_captain")
                self.assertTrue(ok_p["ok"], ok_p)
                self.assertAlmostEqual(float(ok_p["prospect_max_range_m"]), 9250.0, places=1)

                # Canton Ice Hauler bulk 360 kg industrial laser pulse extraction
                n_canton = world.scheduler.nodes[canton_id]
                n_canton.engineering.drive_temp_k = 320.0
                ok_mine = world.extract_ship_deposit(
                    canton_id,
                    deposit_id=dep_id,
                    amount_kg=360.0,
                    principal_id="acc_captain",
                    session="acc_captain:s1",
                )
                self.assertTrue(ok_mine["ok"], ok_mine)
                self.assertAlmostEqual(float(ok_mine["extracted_kg"]), 360.0, places=1)
                self.assertAlmostEqual(float(ok_mine["max_pulse_kg"]), 360.0, places=1)
                self.assertTrue(world.trade.reconcile_ledger()["ok"])
            finally:
                world.store.close()

    def test_04_combat_doctrine_hulls_zephyr_racer_and_scale_envelope(self) -> None:
        sim_h = Simulation("sector_sandbox_v2", hull_id="halberd_destroyer", epoch="t_halberd")
        sim_a = Simulation("sector_sandbox_v2", hull_id="aegis_cruiser", epoch="t_aegis")
        sim_z = Simulation("sector_sandbox_v2", hull_id="zephyr_racer", epoch="t_zephyr")
        halberd = sim_h.ships[sim_h.primary_ship_id]
        aegis = sim_a.ships[sim_a.primary_ship_id]
        zephyr = sim_z.ships[sim_z.primary_ship_id]

        self.assertEqual(halberd.systems.bridge_class(), "LARGE_CIC")
        self.assertEqual(int(halberd.base_hull["hardpoints"]["railguns"]), 2)
        self.assertEqual(int(halberd.base_hull["hardpoints"]["pd_turrets"]), 6)
        self.assertEqual(halberd.systems.torpedo_ammo_cap, 24)

        self.assertEqual(aegis.systems.bridge_class(), "LARGE_CIC")
        self.assertEqual(int(aegis.base_hull["hardpoints"]["railguns"]), 3)
        self.assertEqual(int(aegis.base_hull["hardpoints"]["pd_turrets"]), 8)
        self.assertEqual(aegis.systems.torpedo_ammo_cap, 36)
        self.assertEqual(aegis.systems.probe_ammo_cap, 12)

        self.assertEqual(zephyr.systems.bridge_class(), "SMALL_CANOPY")
        self.assertAlmostEqual(float(zephyr.base_hull["max_safe_g"]), 4.5, places=2)
        self.assertGreater(float(zephyr.base_hull["main_max_n"]) / (float(zephyr.base_hull["dry_mass_kg"]) * 9.80665), 7.0)

        # Loadout multiplier helpers
        self.assertAlmostEqual(hull_mining_yield_multiplier(apply_loadout_to_hull(load_hull("lab_courier"), "mining_laser_rig")), 2.0, places=2)
        self.assertAlmostEqual(hull_sensor_range_multiplier(apply_loadout_to_hull(load_hull("lab_courier"), "survey_sensor_pod")), 1.45, places=2)
        self.assertEqual(hull_cabin_class(apply_loadout_to_hull(load_hull("lab_courier"), "steerage_bunks")), "THIRD_CLASS")

        # Monotonic orbit camera scaling
        self.assertLess(orbit_camera_distance_m("zephyr_racer"), orbit_camera_distance_m("corvette_escort"))
        self.assertLess(orbit_camera_distance_m("corvette_escort"), orbit_camera_distance_m("halberd_destroyer"))
        self.assertLess(orbit_camera_distance_m("halberd_destroyer"), orbit_camera_distance_m("aegis_cruiser"))
        self.assertTrue(math.isfinite(orbit_camera_distance_m("canton_ice_hauler")))


if __name__ == "__main__":
    unittest.main()
