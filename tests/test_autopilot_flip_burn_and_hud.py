"""Regression tests for single-pass autopilot flip-burn, RCS thrift, nav guidance sync, and PU attitude/rendezvous."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from flight_lab.assist import FlightAssist
from flight_lab.motion import ZERO, norm, sub
from flight_lab.nav_guidance import compute_flip_time_s, compute_nav_guidance
from flight_lab.simulation import Simulation
from flight_lab.universe.ceres_world import create_ceres_universe
from flight_lab.wire import VERSION_V2


def _cmd(sim: Simulation, seq: int, kind: str, **fields):
    msg = {"v": VERSION_V2, "type": kind, "epoch": sim.epoch, "session": "p1", "seq": seq, "seen_tick": sim.tick}
    if kind in ("input", "arm"):
        msg = {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0], **msg}
    msg.update(fields)
    return ("p1", msg)


class AutopilotFlipBurnAndHudTests(unittest.TestCase):
    def _run_assist_scenario(
        self,
        scenario: str,
        *,
        mode: str = "GOTO_TARGET",
        target: str,
        hull: str | None = None,
        physics: str | None = None,
        init_vel: tuple[float, float, float] | None = None,
        max_ticks: int = 22000,
    ) -> dict:
        sim = Simulation(scenario, solo_mode=True, seed=0)
        sh = sim.primary_ship
        if physics:
            sh.systems.physics_model = physics
        if hull and hull != sh.systems.hull_id:
            sh.apply_drydock_loadout(hull, require_docked=False)
        if init_vel is not None:
            sh.motion.velocity = init_vel
        sim.step([_cmd(sim, 1, "claim", seat="helm")])
        sim.step([_cmd(sim, 2, "input")])
        sim.step([_cmd(sim, 3, "arm")])
        f0, r0 = sh.systems.main_fuel_kg, sh.systems.rcs_fuel_kg
        sim.step([_cmd(sim, 4, "assist", mode=mode, target_id=target)])

        flips = burns = brakes = 0
        prev_ph = None
        hold_tick = None
        for _ in range(max_ticks):
            sim.step()
            ph = sh.assist.phase
            if ph != prev_ph:
                if ph == "FLIP":
                    flips += 1
                elif ph == "BURN":
                    burns += 1
                elif ph == "BRAKE":
                    brakes += 1
                prev_ph = ph
            if ph == "HOLD" and hold_tick is None:
                hold_tick = sim.tick
                break
            if ph == "FAULTED":
                break
        rcs_at_hold = sh.systems.rcs_fuel_kg
        if hold_tick is not None:
            for _ in range(300):
                sim.step()
        tr = sh.tracks.get(target)
        rng = norm(sub(tr["position_m"], sh.motion.position))
        spd = norm(sub(sh.motion.velocity, tr["velocity_mps"]))
        return {
            "phase": sh.assist.phase,
            "fault": sh.assist.fault_reason,
            "hold_tick": hold_tick,
            "flips": flips,
            "burns": burns,
            "brakes": brakes,
            "rng_m": rng,
            "spd_mps": spd,
            "main_used_kg": f0 - sh.systems.main_fuel_kg,
            "rcs_used_kg": r0 - sh.systems.rcs_fuel_kg,
            "rcs_hold_300_kg": rcs_at_hold - sh.systems.rcs_fuel_kg,
        }

    def test_single_pass_flip_burn_and_oblique_intercept(self) -> None:
        head_on = self._run_assist_scenario("flight_lab_02", target="approach_beacon")
        self.assertEqual(head_on["phase"], "HOLD")
        self.assertLessEqual(head_on["flips"], 2)
        self.assertLessEqual(head_on["burns"], 2)
        self.assertLessEqual(head_on["brakes"], 2)
        self.assertLessEqual(head_on["rng_m"], 5.0)
        self.assertLessEqual(head_on["spd_mps"], 0.5)

        oblique = self._run_assist_scenario(
            "flight_lab_02",
            init_vel=(30.0, 42.0, -14.0),
            target="approach_beacon",
        )
        self.assertEqual(oblique["phase"], "HOLD")
        self.assertEqual(oblique["fault"], "")
        self.assertLessEqual(oblique["flips"], 2)
        self.assertLessEqual(oblique["brakes"], 3)
        self.assertLessEqual(oblique["rng_m"], 5.0)
        self.assertLessEqual(oblique["spd_mps"], 0.5)

    def test_last_berth_dock_align_rcs_thrift(self) -> None:
        res = self._run_assist_scenario("last_berth_01", mode="DOCK_ALIGN", target="berth_alpha")
        self.assertEqual(res["phase"], "HOLD")
        self.assertEqual(res["fault"], "")
        self.assertLessEqual(res["flips"], 2)
        self.assertGreaterEqual(res["rng_m"], 2.15)
        self.assertLessEqual(res["rng_m"], 4.05)
        self.assertLess(res["rcs_used_kg"], 12.0)
        self.assertLess(res["rcs_hold_300_kg"], 0.5)

    def test_sector01_gravity_no_chatter_or_thermal_trip(self) -> None:
        res = self._run_assist_scenario(
            "sector_01",
            physics="expanse_v1",
            target="ceres_relay",
            max_ticks=20000,
        )
        self.assertIsNotNone(res["hold_tick"])
        self.assertIn(res["phase"], ("HOLD", "IDLE"))
        self.assertLessEqual(res["flips"], 4)
        self.assertLessEqual(res["brakes"], 4)
        self.assertLess(res["main_used_kg"], 75.0)
        self.assertLess(res["rcs_used_kg"], 10.0)

    def test_nav_guidance_flip_lead_and_rcs_finish_sync(self) -> None:
        sim = Simulation("flight_lab_02", solo_mode=True, seed=0)
        sh = sim.primary_ship
        # Closing forward vs retrograde at same range must require higher throttle before flip!
        sh.motion.position = (0.0, 0.0, 0.0)
        sh.motion.velocity = (40.0, 0.0, 0.0)
        sh.motion.q = (1.0, 0.0, 0.0, 0.0)  # prograde (+X)
        ng_fwd = compute_nav_guidance(
            sh.motion, sh.systems, (1200.0, 0.0, 0.0), ZERO, [],
            dt=1.0 / 60.0,
        )
        sh.motion.q = (0.0, 0.0, 0.0, 1.0)  # retrograde (-X)
        ng_ret = compute_nav_guidance(
            sh.motion, sh.systems, (1200.0, 0.0, 0.0), ZERO, [],
            dt=1.0 / 60.0,
        )
        self.assertGreater(ng_fwd["d_flip_lead_m"], 0.0)
        self.assertAlmostEqual(ng_ret["d_flip_lead_m"], 0.0, delta=0.1)
        self.assertGreater(ng_fwd["recommended_brake_throttle"], ng_ret["recommended_brake_throttle"])

        # Inside 70m & low relative velocity triggers rcs_finish HUD cue while staying < 650 bytes
        sh.motion.position = (1150.0, 0.0, 0.0)
        sh.motion.velocity = (1.4, 0.0, 0.0)
        ng_close = compute_nav_guidance(
            sh.motion, sh.systems, (1200.0, 0.0, 0.0), ZERO, [],
            dt=1.0 / 60.0,
        )
        self.assertTrue(ng_close.get("rcs_finish"))
        self.assertLess(len(json.dumps(ng_close, separators=(",", ":")).encode("utf-8")), 650)

        # FlightAssist course plan flip_time aligns dynamically with compute_flip_time_s
        assist = FlightAssist()
        plan = assist.compute_course_plan(sh.motion, sh.systems, destination_m=(2000.0, 0.0, 0.0))
        self.assertGreater(plan["eta_s"], compute_flip_time_s(180.0, sh.motion, sh.systems))

    def test_pu_ceres_attitude_and_all_profiles_dock(self) -> None:
        for prof_name in ("BALANCED", "FUEL_SAVER", "LOW_SIG"):
            with tempfile.TemporaryDirectory() as tmp:
                world, _ = create_ceres_universe(Path(tmp) / f"ceres_{prof_name}.db")
                sh = world.scheduler.nodes["hesper_01"]
                plans = world.autonomy.request_transfer_plans(
                    ship_id="hesper_01",
                    principal_id="acc_captain",
                    request={"dest_station_id": "ceres_high_depot", "dest_berth_id": "berth_alpha"},
                )
                cand = next(c for c in plans["candidates"] if c["profile_name"] == prof_name)
                world.autonomy.approve_plan(
                    cand["plan_id"],
                    "acc_captain",
                    {"candidate_hash": cand["candidate_hash"], "allow_offline_execution": True},
                )
                q_hist = set()
                for _ in range(45):
                    world.advance_by_seconds(300.0)
                    q_hist.add(tuple(round(c, 3) for c in sh.q_wxyz))
                    if sh.docked_station_id == "ceres_high_depot":
                        break
                self.assertEqual(sh.docked_station_id, "ceres_high_depot", msg=prof_name)
                self.assertGreaterEqual(len(q_hist), 2, msg=prof_name)
                world.close(clean_shutdown=True)
