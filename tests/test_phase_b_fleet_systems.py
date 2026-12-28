"""Phase-B Fleet Role Systems tests: Berth Size/Tenders, Dual-Propellant He-3, Science/Radiation, Racing & Escorts (ADR-170)."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import socket
import tempfile
import unittest
import urllib.error
import urllib.request

from flight_lab.motion import add
from flight_lab.universe.ceres_world import create_ceres_universe, open_ceres_universe
from flight_lab.universe.clock import NS_PER_SECOND
from flight_lab.universe.crew_ops import ambient_radiation_msv_per_hr
from flight_lab.universe.engineering import ShipEngineeringState, advance_engineering_interval
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from flight_lab.universe.propulsion import get_propulsion_profile
from flight_lab.universe.trade import MINOR_PER_UNIT
from tests.test_ceres_freight_midflight import CHROME, chrome, serve


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_json(
    url: str,
    *,
    method: str = "GET",
    token: str | None = None,
    payload: dict | None = None,
) -> tuple[int, dict]:
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            return int(resp.status), json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            body = json.loads(raw)
        except Exception:
            body = {"raw": raw}
        return int(e.code), body


def _seed_captain_and_yard(world, *, credits_minor: int = 4_000_000, standing: int = 55) -> None:
    now_ns = int(world.runtime.clock.sim_time_ns)
    src_wid = "wallet_treasury_sol" if "wallet_treasury_sol" in world.trade.wallets else "wallet_station_ceres_low_depot"
    world.trade._transfer_money(
        debit_wallet_id=src_wid,
        credit_wallet_id="wallet_player_acc_captain",
        amount_minor=credits_minor,
        settlement_ref=f"test_seed_pb_{now_ns}_{credits_minor}",
        reason="test_seed",
        epoch_ns=now_ns,
    )
    world.trade.award_standing("acc_captain", "ceres_combine", standing)
    for cid, kg in (("machine_parts_kg", 1_000.0), ("repair_units", 100.0), ("he3_kg", 50.0)):
        add_m = int(round(kg * MINOR_PER_UNIT))
        slot = world.trade.inventory[("ceres_low_depot", cid)]
        slot.quantity_minor += add_m
        slot.capacity_minor = max(slot.capacity_minor, slot.quantity_minor + add_m)
        world.trade.baseline_inventory_minor[cid] += add_m


def _place_near_station(world, ship_id: str, station_id: str, offset_m: tuple[float, float, float]) -> None:
    now_ns = int(world.runtime.clock.sim_time_ns)
    sv = world.catalogue.station_state_bci(station_id, now_ns)
    node = world.scheduler.nodes[ship_id]
    node.fidelity = "COAST_NUMERIC"
    node.docked_station_id = None
    node.docked_berth_id = None
    node.primary_body_id = world.catalogue.stations[station_id].parent_body_id
    node.position_m = add(sv.position_m, offset_m)
    node.velocity_mps = sv.velocity_mps
    node.epoch_ns = now_ns
    world.sync_ship_actors_from_nodes([ship_id])


class PhaseBFleetSystemsTests(unittest.TestCase):
    def test_01_berth_size_enforcement_and_orbital_tender_lightering(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "pb_berth_tender.db"
            world, _boot = create_ceres_universe(db_path, universe_id="pb_berth_01")
            try:
                _seed_captain_and_yard(world)
                # Buy Canton Ice Hauler (185m, CAPITAL) at CAPITAL ceres_low_depot
                r_buy = world.purchase_ship_at_station(
                    "hesper_01", hull_id="canton_ice_hauler", principal_id="acc_captain", command_id="buy-canton-pb1"
                )
                self.assertTrue(r_buy["ok"], r_buy)
                canton_id = str(r_buy["new_ship_id"])
                self.assertEqual(world.phase_b.ship_berth_size_class(canton_id), "CAPITAL")

                # Direct docking at LARGE ceres_high_depot must be refused cleanly!
                _place_near_station(world, canton_id, "ceres_high_depot", (10.0, 0.0, 0.0))
                now_ns = int(world.runtime.clock.sim_time_ns)
                r_dock = world.scheduler.dock_ship(canton_id, "ceres_high_depot", "berth_alpha", now_ns)
                self.assertFalse(r_dock["ok"])
                self.assertEqual(r_dock["reason"], "hull_exceeds_station_berth_size")
                self.assertEqual(r_dock["hull_berth_size"], "CAPITAL")
                self.assertEqual(r_dock["station_max_berth_size"], "LARGE")

                # Standoff too far (4 km) refuses Orbital Tender
                _place_near_station(world, canton_id, "ceres_high_depot", (4_000.0, 0.0, 0.0))
                r_far = world.ship_fleet_ops_action(
                    canton_id,
                    principal_id="acc_captain",
                    payload={"action": "tender_service", "service": "refuel_main", "station_id": "ceres_high_depot", "amount_kg": 200.0},
                )
                self.assertFalse(r_far["ok"])
                self.assertEqual(r_far["reason"], "tender_out_of_standoff_range")

                # Hold standoff at 1,200 m -> Orbital Tender refuels main propellant & lighters mined ice cargo!
                n_c = world.scheduler.nodes[canton_id]
                n_c.engineering.main_fuel_kg = 500.0
                _place_near_station(world, canton_id, "ceres_high_depot", (1_200.0, 0.0, 0.0))
                r_ref = world.ship_fleet_ops_action(
                    canton_id,
                    principal_id="acc_captain",
                    payload={"action": "tender_service", "service": "refuel_main", "station_id": "ceres_high_depot", "amount_kg": 200.0, "command_id": "tnd-ref-1"},
                )
                self.assertTrue(r_ref["ok"], r_ref)
                self.assertAlmostEqual(float(r_ref["tender"]["transferred_kg"]), 200.0, places=1)
                self.assertGreater(int(r_ref["tender"]["surcharge_minor"]), 0)
                self.assertAlmostEqual(float(n_c.engineering.main_fuel_kg), 700.0, places=1)

                # Extract 300 kg water ice from Ceres belt & lighter-sell to ceres_high_depot from 1,200 m standoff
                dep_st = world.mining.get_deposit_state_bci("belt_ceres_ice_01", now_ns)
                assert dep_st is not None
                _d, d_pos, d_vel = dep_st
                n_c.position_m = add(d_pos, (100.0, 0.0, 0.0))
                n_c.velocity_mps = d_vel
                world.sync_ship_actors_from_nodes([canton_id])
                self.assertTrue(world.prospect_ship_deposit(canton_id, deposit_id="belt_ceres_ice_01", principal_id="acc_captain")["ok"])
                r_ext = world.extract_ship_deposit(canton_id, deposit_id="belt_ceres_ice_01", amount_kg=300.0, principal_id="acc_captain", session="acc_captain:pb1")
                self.assertTrue(r_ext["ok"], r_ext)
                self.assertAlmostEqual(float(n_c.engineering.cargo_mass_kg), 300.0, places=1)

                _place_near_station(world, canton_id, "ceres_high_depot", (1_200.0, 0.0, 0.0))
                r_off = world.ship_fleet_ops_action(
                    canton_id,
                    principal_id="acc_captain",
                    payload={"action": "tender_service", "service": "offload_cargo", "station_id": "ceres_high_depot", "commodity_id": "water_ice_kg", "amount_kg": 300.0},
                )
                self.assertTrue(r_off["ok"], r_off)
                self.assertAlmostEqual(float(r_off["tender"]["transferred_kg"]), 300.0, places=1)
                self.assertGreater(int(r_off["tender"]["net_payout_minor"]), 0)
                self.assertAlmostEqual(float(n_c.engineering.cargo_mass_kg), 0.0, places=1)
                self.assertTrue(world.trade.reconcile_ledger()["ok"])
            finally:
                world.store.close()

    def test_02_dual_propellant_he3_fusion_pellets_and_station_refuel(self) -> None:
        # A. Physics law: fusion drive consumes He-3 pellets at 0.002 kg/kg reaction mass & derates to 15% when dry
        fus = get_propulsion_profile("fusion_torch")
        ntr = get_propulsion_profile("ceres_courier_ntr")

        eng_ntr = ShipEngineeringState(dry_mass_kg=3_800.0, main_fuel_kg=900.0, main_fuel_cap_kg=1_200.0, fusion_pellets_kg=12.0)
        advance_engineering_interval(eng_ntr, 600.0, requested_thrust_n=1_200.0, profile=ntr)
        self.assertAlmostEqual(eng_ntr.fusion_pellets_kg, 12.0, places=4)  # NTR uses zero He-3 pellets

        eng_f = ShipEngineeringState(
            dry_mass_kg=4_000.0, main_fuel_kg=2_400.0, main_fuel_cap_kg=2_400.0,
            reactor_power_w=80_000_000.0, radiator_area_m2=240.0, fusion_pellets_kg=1.0, fusion_pellets_cap_kg=12.0,
        )
        out1 = advance_engineering_interval(eng_f, 120.0, requested_thrust_n=80_000.0, profile=fus)
        self.assertGreater(out1.consumed_main_fuel_kg, 10.0)
        self.assertLess(eng_f.fusion_pellets_kg, 1.0)
        self.assertAlmostEqual(1.0 - eng_f.fusion_pellets_kg, out1.consumed_main_fuel_kg * 0.002, places=4)

        # Dry pellets -> severe 0.15x emergency thermal derate + fusion_pellets_exhausted event
        eng_dry = ShipEngineeringState(
            dry_mass_kg=4_000.0, main_fuel_kg=2_400.0, main_fuel_cap_kg=2_400.0,
            reactor_power_w=80_000_000.0, radiator_area_m2=240.0, fusion_pellets_kg=0.0, fusion_pellets_cap_kg=12.0,
        )
        out_dry = advance_engineering_interval(eng_dry, 60.0, requested_thrust_n=180_000.0, profile=fus)
        self.assertTrue(any(e["kind"] == "fusion_pellets_exhausted" for e in out_dry.events))
        self.assertLess(out_dry.delivered_impulse_n_s, 180_000.0 * 60.0 * 0.20)

        # B. Station refuel_fusion_pellets service consumes finite station he3_kg zero-sum
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "pb_he3.db"
            world, _boot = create_ceres_universe(db_path, universe_id="pb_he3_01")
            try:
                _seed_captain_and_yard(world)
                n_h = world.scheduler.nodes["hesper_01"]
                n_h.engineering.fusion_pellets_kg = 2.0
                r_he3 = world.ship_fleet_ops_action(
                    "hesper_01",
                    principal_id="acc_captain",
                    payload={"action": "refuel_fusion_pellets", "amount_kg": 4.0, "command_id": "he3-ref-1"},
                )
                self.assertTrue(r_he3["ok"], r_he3)
                self.assertAlmostEqual(float(r_he3["transferred_kg"]), 4.0, places=2)
                self.assertAlmostEqual(float(n_h.engineering.fusion_pellets_kg), 6.0, places=2)
                self.assertTrue(world.trade.reconcile_ledger()["ok"])
            finally:
                world.store.close()

    def test_03_deep_sol_science_surveys_radiation_belts_and_decontamination(self) -> None:
        # Physical Jovian belt > 20 mSv/hr vs Ceres < 0.2 mSv/hr
        self.assertGreater(ambient_radiation_msv_per_hr("jupiter", 5.0 * 71_492_000.0), 20.0)
        self.assertLess(ambient_radiation_msv_per_hr("ceres", 700_000.0), 0.2)

        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "pb_science.db"
            world, _boot = create_ceres_universe(db_path, universe_id="pb_sci_01")
            try:
                _seed_captain_and_yard(world)
                r_buy = world.purchase_ship_at_station(
                    "hesper_01", hull_id="kepler_research", principal_id="acc_captain", command_id="buy-kepler-pb3"
                )
                self.assertTrue(r_buy["ok"], r_buy)
                kepler_id = str(r_buy["new_ship_id"])

                view = world.get_ship_fleet_ops("hesper_01")
                by_code = {s["code"]: s for s in view["surveys"]}
                self.assertIn("SCI-CERES-PLUME", by_code)
                self.assertIn("SCI-BELT-CORE", by_code)

                # Tier-0 hesper_01 cannot accept tier-1 SCI-BELT-CORE
                r_rej = world.ship_fleet_ops_action(
                    "hesper_01", principal_id="acc_captain", payload={"action": "accept_survey", "survey_id": by_code["SCI-BELT-CORE"]["survey_id"]}
                )
                self.assertFalse(r_rej["ok"])
                self.assertEqual(r_rej["reason"], "insufficient_science_lab_tier")

                # Kepler (tier 2) accepts & collects SCI-BELT-CORE from 15 km (within 10 km * 1.85 = 18.5 km!)
                core_id = by_code["SCI-BELT-CORE"]["survey_id"]
                self.assertTrue(world.ship_fleet_ops_action(kepler_id, principal_id="acc_captain", payload={"action": "accept_survey", "survey_id": core_id})["ok"])
                now_ns = int(world.runtime.clock.sim_time_ns)
                dep_st = world.mining.get_deposit_state_bci(by_code["SCI-BELT-CORE"]["target_deposit_id"], now_ns)
                assert dep_st is not None
                _d, d_pos, d_vel = dep_st
                nk = world.scheduler.nodes[kepler_id]
                nk.fidelity = "COAST_NUMERIC"
                nk.docked_station_id = None
                nk.docked_berth_id = None
                nk.position_m = add(d_pos, (15_000.0, 0.0, 0.0))
                nk.velocity_mps = d_vel
                world.sync_ship_actors_from_nodes([kepler_id])

                r_samp = world.ship_fleet_ops_action(kepler_id, principal_id="acc_captain", payload={"action": "collect_sample", "survey_id": core_id})
                self.assertTrue(r_samp["ok"], r_samp)
                self.assertEqual(r_samp["survey"]["status"], "SAMPLED")

                # Deliver sample at sponsor station (standoff ok!) for 100% bounty + 4 standing
                _place_near_station(world, kepler_id, by_code["SCI-BELT-CORE"]["sponsor_station_id"], (800.0, 0.0, 0.0))
                r_del = world.ship_fleet_ops_action(kepler_id, principal_id="acc_captain", payload={"action": "deliver_sample", "survey_id": core_id})
                self.assertTrue(r_del["ok"], r_del)
                self.assertEqual(r_del["settled_minor"], by_code["SCI-BELT-CORE"]["bounty_minor"])
                self.assertEqual(r_del["standing_awarded"], 4)

                # Also verify 65% instant transmit path on SCI-CERES-PLUME (zero-sum 35% rebate to treasury!)
                plume_id = by_code["SCI-CERES-PLUME"]["survey_id"]
                self.assertTrue(world.ship_fleet_ops_action("hesper_01", principal_id="acc_captain", payload={"action": "accept_survey", "survey_id": plume_id})["ok"])
                dep_ice = world.mining.get_deposit_state_bci("belt_ceres_ice_01", now_ns)
                assert dep_ice is not None
                nh = world.scheduler.nodes["hesper_01"]
                nh.fidelity = "COAST_NUMERIC"
                nh.docked_station_id = None
                nh.docked_berth_id = None
                nh.position_m = add(dep_ice[1], (4_000.0, 0.0, 0.0))
                nh.velocity_mps = dep_ice[2]
                world.sync_ship_actors_from_nodes(["hesper_01"])
                self.assertTrue(world.ship_fleet_ops_action("hesper_01", principal_id="acc_captain", payload={"action": "collect_sample", "survey_id": plume_id})["ok"])
                r_tx = world.ship_fleet_ops_action("hesper_01", principal_id="acc_captain", payload={"action": "transmit_data", "survey_id": plume_id})
                self.assertTrue(r_tx["ok"], r_tx)
                self.assertEqual(r_tx["settled_minor"], int(round(by_code["SCI-CERES-PLUME"]["bounty_minor"] * 0.65)))

                # Radiation accumulation + Watch-Officer callout + underway medical decontamination
                nh.engineering.radiation_dose_msv = 140.0
                atm = world.get_ship_atmosphere("hesper_01")
                self.assertTrue(any(c.get("id") == "co_rad_belt" for c in atm.get("callouts", ())), atm)
                r_dec = world.ship_fleet_ops_action("hesper_01", principal_id="acc_captain", payload={"action": "decontaminate_crew"})
                self.assertTrue(r_dec["ok"], r_dec)
                self.assertLess(float(nh.engineering.radiation_dose_msv), 30.0)
                self.assertTrue(world.trade.reconcile_ledger()["ok"])
            finally:
                world.store.close()

    def test_04_slingshot_racing_3d_gates_structural_fatigue_and_leaderboard(self) -> None:
        # High-G structural fatigue check (> 2.0 G burn builds fatigue on 3.0 G fusion torch)
        eng_r = ShipEngineeringState(
            dry_mass_kg=540.0, main_fuel_kg=300.0, main_fuel_cap_kg=300.0,
            reactor_power_w=80_000_000.0, radiator_area_m2=240.0, max_safe_g=4.5,
        )
        advance_engineering_interval(eng_r, 3_600.0, requested_thrust_n=28_000.0, profile=get_propulsion_profile("fusion_torch"))
        self.assertGreater(eng_r.structural_fatigue, 0.05)

        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "pb_race.db"
            world, _boot = create_ceres_universe(db_path, universe_id="pb_race_01")
            try:
                _seed_captain_and_yard(world)
                # Buy Canton Ice Hauler -> ineligible for RACING_LIGHT
                r_c = world.purchase_ship_at_station("hesper_01", hull_id="canton_ice_hauler", principal_id="acc_captain", command_id="buy-canton-r")
                canton_id = str(r_c["new_ship_id"])
                r_rej = world.ship_fleet_ops_action(canton_id, principal_id="acc_captain", payload={"action": "enter_race", "circuit_id": "ceres_slingshot_sprint"})
                self.assertFalse(r_rej["ok"])
                self.assertEqual(r_rej["reason"], "hull_class_ineligible_for_race")

                # Undock Canton to free berth & buy Zephyr Racer -> enter & cross all 3 orbital gates for GOLD!
                _place_near_station(world, canton_id, "ceres_low_depot", (1_500.0, 0.0, 0.0))
                r_z = world.purchase_ship_at_station("hesper_01", hull_id="zephyr_racer", principal_id="acc_captain", command_id="buy-zephyr-r")
                self.assertTrue(r_z["ok"], r_z)
                zeph_id = str(r_z["new_ship_id"])

                r_ent = world.ship_fleet_ops_action(zeph_id, principal_id="acc_captain", payload={"action": "enter_race", "circuit_id": "ceres_slingshot_sprint"})
                self.assertTrue(r_ent["ok"], r_ent)
                gates = r_ent["circuit"]["gates"]
                nz = world.scheduler.nodes[zeph_id]
                nz.fidelity = "COAST_NUMERIC"
                nz.docked_station_id = None
                nz.docked_berth_id = None

                t_ns = int(world.runtime.clock.sim_time_ns)
                for idx, g in enumerate(gates):
                    t_ns += 45 * NS_PER_SECOND
                    nz.position_m = tuple(float(v) for v in g["position_bci_m"])
                    nz.engineering.last_accel_g = 3.4
                    evs = world.phase_b.advance_to(t_ns)
                    self.assertTrue(any(e["kind"] == "race_gate_crossed" and e["gate_index"] == idx for e in evs), evs)

                view_after = world.get_ship_fleet_ops(zeph_id)
                self.assertIsNone(view_after["active_race"])
                self.assertEqual(len(view_after["race_leaderboard"]), 1)
                self.assertEqual(view_after["race_leaderboard"][0]["medal"], "GOLD")
                self.assertAlmostEqual(float(view_after["race_leaderboard"][0]["elapsed_s"]), 135.0, places=1)
                self.assertTrue(world.trade.reconcile_ledger()["ok"])
            finally:
                world.store.close()

    def test_05_capital_min_crew_convoy_escorts_gateway_rbac_shipos_and_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "pb_escort_crew.db"
            world, boot = create_ceres_universe(db_path, universe_id="pb_esc_01")
            try:
                _seed_captain_and_yard(world)
                # Buy Aegis Cruiser (min_crew=10) -> starts undercrewed (3/10) with co_undercrewed alert
                r_cru = world.purchase_ship_at_station("hesper_01", hull_id="aegis_cruiser", principal_id="acc_captain", command_id="buy-aegis-pb5")
                self.assertTrue(r_cru["ok"], r_cru)
                aegis_id = str(r_cru["new_ship_id"])
                world.crew_ops.ensure_ship_roster(aegis_id, now_ns=int(world.runtime.clock.sim_time_ns))
                rd0 = world.crew_ops.crew_readiness_for_ship(aegis_id)
                self.assertEqual(rd0["min_crew"], 10)
                self.assertEqual(rd0["crew_shortfall"], 7)
                self.assertLess(rd0["readiness"], 1.0)
                atm_a = world.get_ship_atmosphere(aegis_id)
                self.assertTrue(any(c.get("id") == "co_undercrewed" for c in atm_a.get("callouts", ())), atm_a)

                # Hire a relief crew member from the expanded 6-candidate pool & verify readiness rises
                pool = world.get_station_crew_pool("ceres_low_depot")
                self.assertEqual(len(pool["candidates"]), 6)
                cand = next(c for c in pool["candidates"] if c["available"])
                r_hire = world.ship_crew_ops_action(aegis_id, principal_id="acc_captain", payload={"action": "hire_crew", "candidate_id": cand["candidate_id"]})
                self.assertTrue(r_hire["ok"], r_hire)
                rd1 = world.crew_ops.crew_readiness_for_ship(aegis_id)
                self.assertEqual(rd1["crew_shortfall"], 6)

                # Player-posted Convoy Escort: hesper_01 posts 300 Cr escort -> ceres_high_depot, aegis_id escorts it!
                r_post = world.ship_fleet_ops_action(
                    "hesper_01",
                    principal_id="acc_captain",
                    payload={"action": "post_escort", "dest_station_id": "ceres_high_depot", "reward_cr": 300.0},
                )
                self.assertTrue(r_post["ok"], r_post)
                esc_id = str(r_post["escort"]["escort_id"])

                # Cannot escort self
                r_self = world.ship_fleet_ops_action("hesper_01", principal_id="acc_captain", payload={"action": "accept_escort", "escort_id": esc_id})
                self.assertFalse(r_self["ok"])
                self.assertEqual(r_self["reason"], "cannot_escort_self")

                # Aegis accepts escort, flies in formation (<= 15 km) for 45 s, then hesper arrives docked at ceres_high_depot -> settles!
                r_acc = world.ship_fleet_ops_action(aegis_id, principal_id="acc_captain", payload={"action": "accept_escort", "escort_id": esc_id})
                self.assertTrue(r_acc["ok"], r_acc)
                _place_near_station(world, "hesper_01", "ceres_high_depot", (3_000.0, 0.0, 0.0))
                _place_near_station(world, aegis_id, "ceres_high_depot", (4_500.0, 0.0, 0.0))
                t_ns = int(world.runtime.clock.sim_time_ns) + 45 * NS_PER_SECOND
                world.phase_b.advance_to(t_ns)
                self.assertGreaterEqual(world.phase_b.escorts[esc_id].in_formation_s, 40.0)

                # Dock hesper_01 at ceres_high_depot -> escort auto-settles exact-once!
                nh = world.scheduler.nodes["hesper_01"]
                nh.fidelity = "DOCKED"
                nh.docked_station_id = "ceres_high_depot"
                nh.docked_berth_id = "berth_alpha"
                evs_fin = world.phase_b.advance_to(t_ns + 5 * NS_PER_SECOND)
                self.assertTrue(any(e["kind"] == "escort_completed" and e["escort_id"] == esc_id for e in evs_fin), evs_fin)
                self.assertEqual(world.phase_b.escorts[esc_id].status, "COMPLETED")
                self.assertEqual(world.phase_b.escorts[esc_id].settled_minor, 30_000)

                # ShipOS read + OBSERVER RBAC via live REST v2 gateway
                r_sos = world.execute_shipos(aegis_id, principal_id="acc_captain", session="acc_captain:pb5", line="fleetops")
                self.assertTrue(r_sos["ok"], r_sos)
                self.assertTrue(any("FLEET OPS" in ln for ln in r_sos["lines"]))

                async def _check_gateway() -> None:
                    port = _free_port()
                    gw = PersistentApiGateway(
                        runtime=world.runtime,
                        auth=world.auth,
                        store=world.store,
                        catalogue=world.catalogue,
                        autonomy_handler=world.autonomy,
                        service_handler=world.trade,
                        logistics_handler=world.logistics,
                        bind_host="127.0.0.1",
                        port=port,
                    )
                    await gw.start()
                    try:
                        base = f"http://127.0.0.1:{port}"
                        cap_tok = str(boot["accounts"]["captain"]["token"])
                        obs_tok = str(world.auth.create_account("acc_obs_pb5", "Phase B Observer")["token"])
                        world.auth.grant_ship_role("acc_captain", "hesper_01", "acc_obs_pb5", "OBSERVER")
                        st_h, d_h = await asyncio.to_thread(_http_json, f"{base}/api/v2/hello", token=cap_tok)
                        self.assertEqual(st_h, 200)
                        self.assertTrue(d_h.get("server_capabilities", {}).get("pu_fleet_ops_phase_b"), d_h)

                        st_g, d_g = await asyncio.to_thread(_http_json, f"{base}/api/v2/ships/hesper_01/fleet-ops", token=obs_tok)
                        self.assertEqual(st_g, 200)
                        self.assertTrue(d_g.get("ok"))

                        st_obs, _ = await asyncio.to_thread(
                            _http_json,
                            f"{base}/api/v2/ships/hesper_01/fleet-ops/action",
                            method="POST",
                            token=obs_tok,
                            payload={"action": "enter_race", "circuit_id": "ceres_open_gauntlet"},
                        )
                        self.assertEqual(st_obs, 403)

                        st_ok, d_ok = await asyncio.to_thread(
                            _http_json,
                            f"{base}/api/v2/ships/hesper_01/fleet-ops/action",
                            method="POST",
                            token=cap_tok,
                            payload={"action": "enter_race", "circuit_id": "ceres_open_gauntlet", "command_id": "gw-race-1"},
                        )
                        self.assertEqual(st_ok, 200, d_ok)
                        # Idempotent replay
                        st_rep, d_rep = await asyncio.to_thread(
                            _http_json,
                            f"{base}/api/v2/ships/hesper_01/fleet-ops/action",
                            method="POST",
                            token=cap_tok,
                            payload={"action": "enter_race", "circuit_id": "ceres_open_gauntlet", "command_id": "gw-race-1"},
                        )
                        self.assertEqual(st_rep, 200)
                        self.assertTrue(d_rep.get("replayed"))
                    finally:
                        await gw.close()

                asyncio.run(_check_gateway())

                # Persist & reload SQLite cleanly
                world.persist(clean_shutdown=True, create_checkpoint=True)
                self.assertTrue(world.trade.reconcile_ledger()["ok"])
            finally:
                world.store.close()

            world2 = open_ceres_universe(db_path, universe_id="pb_esc_01")
            try:
                self.assertEqual(world2.phase_b.escorts[esc_id].status, "COMPLETED")
                self.assertTrue(any(r.ship_id == "hesper_01" and r.status == "ACTIVE" for r in world2.phase_b.race_runs.values()))
                self.assertTrue(world2.trade.reconcile_ledger()["ok"])
            finally:
                world2.store.close()


@unittest.skipUnless(CHROME, "Chrome/Chromium required for live browser verification")
class PhaseBWebClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_06_live_chrome_fleet_ops_drawer_and_race_entry(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pb_web_") as tmp:
            folder = Path(tmp)
            db = folder / "phase_b_web.db"
            world, boot = create_ceres_universe(db, npc_count=0)
            cap_tok = str(boot["accounts"]["captain"]["token"])
            world.close(clean_shutdown=True)

            async with serve(db, rate=1) as (_, url, _):
                async with chrome(CHROME, folder, "phase-b-web") as browser:
                    await browser.navigate(f"{url}/universe#token={cap_tok}&ship=hesper_01")
                    await browser.evaluate("document.querySelector('#puFleetOpsDetails').open = true")
                    await browser.text("#puFleetOpsReadout", "BERTH CLASS")
                    await browser.text("#puScienceList", "Ceres Cryovolcanic Plume Spectroscopy")
                    await browser.text("#puRacingList", "Ceres Slingshot Sprint")
                    await browser.text("#puEscortList", "Convoy Escort")
                    await browser.evaluate(
                        "Array.from(document.querySelectorAll('#puRacingList button')).find((b) => b.textContent === 'ENTER RACE' && !b.disabled).click();"
                    )
                    await browser.text("#puRacingList", "[ACTIVE RACE]")


if __name__ == "__main__":
    unittest.main()
