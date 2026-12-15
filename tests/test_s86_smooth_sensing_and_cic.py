"""Sprint 86: Zero-jitter smooth sensing (COARSE, JAMMED, thermal flares) and combat telemetry."""
import math
import unittest

from flight_lab.motion import dot, norm, sub
from flight_lab.sensors import SensorSuite
from flight_lab.simulation import Simulation
from flight_lab.systems import ShipSystems


def _unit(v):
    n = norm(v)
    return (v[0] / n, v[1] / n, v[2] / n) if n > 1e-9 else (1.0, 0.0, 0.0)


def _cmd(sim: Simulation, session: str, seq: int, kind: str, **extra):
    payload = {
        "v": 2,
        "type": kind,
        "session": session,
        "seq": seq,
        "epoch": sim.epoch,
        "seen_tick": sim.tick,
    }
    payload.update(extra)
    return (session, payload)


class TestSprint86SmoothSensingAndCic(unittest.TestCase):
    def test_coarse_track_drifts_smoothly_without_frame_teleporting(self) -> None:
        systems = ShipSystems()
        suite = SensorSuite(
            seed=86,
            config={
                "passive_range_m": 4500.0,
                "bearing_range_mult": 2.2,
            },
        )
        ship_pos = (0.0, 0.0, 0.0)
        ship_vel = (0.0, 0.0, 0.0)
        # Position at 78% of passive range -> COARSE track with real uncertainty_m
        true_pos = [3550.0, -420.0, 110.0]
        target = {
            "id": "skiff_coarse",
            "kind": "ship",
            "hostile": True,
            "position_m": list(true_pos),
            "velocity_mps": [0.0, 0.0, 0.0],
            "emission": 1.0,
        }

        prev_pos = None
        max_step_m = 0.0
        max_err_m = 0.0
        min_err_m = 1e9
        for tick in range(1, 121):
            tracks = suite.update(tick, ship_pos, ship_vel, systems, [target])
            tr = tracks["skiff_coarse"]
            self.assertFalse(tr["lost"])
            self.assertEqual(tr["lock_quality"], "COARSE")
            unc_m = float(tr["uncertainty_m"])
            self.assertGreater(unc_m, 40.0)
            obs_pos = tuple(tr["position_m"])
            err_m = norm(sub(obs_pos, tuple(true_pos)))
            self.assertLessEqual(err_m, unc_m + 1.5, f"tick={tick} err={err_m} > unc={unc_m}")
            max_err_m = max(max_err_m, err_m)
            min_err_m = min(min_err_m, err_m)
            if prev_pos is not None:
                step_m = norm(sub(obs_pos, prev_pos))
                max_step_m = max(max_step_m, step_m)
            prev_pos = obs_pos

        # Honest COARSE error exists, yet single-tick jump is smooth (< 2.5 m/tick vs old > 100 m/tick)
        self.assertGreater(max_err_m, 15.0)
        self.assertLess(max_step_m, 2.5, f"COARSE track jumped {max_step_m:.2f} m in one tick!")

    def test_jammed_track_drifts_smoothly_without_teleport_spikes(self) -> None:
        systems = ShipSystems()
        suite = SensorSuite(seed=86, config={"passive_range_m": 4500.0})
        ship_pos = (0.0, 0.0, 0.0)
        ship_vel = (0.0, 0.0, 0.0)
        true_pos = [1600.0, 200.0, -50.0]
        target = {
            "id": "jammer_frigate",
            "kind": "ship",
            "hostile": True,
            "position_m": list(true_pos),
            "velocity_mps": [0.0, 0.0, 0.0],
            "emission": 1.6,
            "jammer_active": True,
        }

        prev_pos = None
        max_step_m = 0.0
        for tick in range(1, 91):
            tracks = suite.update(tick, ship_pos, ship_vel, systems, [target])
            tr = tracks["jammer_frigate"]
            self.assertTrue(tr["jammed"])
            obs_pos = tuple(tr["position_m"])
            unc_m = float(tr["uncertainty_m"])
            self.assertGreater(unc_m, 120.0)
            self.assertLessEqual(norm(sub(obs_pos, tuple(true_pos))), unc_m + 2.0)
            if prev_pos is not None:
                max_step_m = max(max_step_m, norm(sub(obs_pos, prev_pos)))
            prev_pos = obs_pos

        self.assertLess(max_step_m, 4.0, f"Jammed track jumped {max_step_m:.2f} m in one tick!")

    def test_thermal_flare_bearing_smooth_zero_5hz_snap(self) -> None:
        systems = ShipSystems()
        suite = SensorSuite(
            seed=86,
            config={
                "passive_range_m": 3000.0,
                "bearing_range_mult": 2.0,
                "flare_detect_range_m": 40000.0,
                "flare_emission_threshold": 1.8,
            },
        )
        ship_pos = (0.0, 0.0, 0.0)
        ship_vel = (0.0, 0.0, 0.0)
        prev_u = None
        max_deg_step = 0.0
        for tick in range(1, 121):
            # Distant torch burn moving laterally at 60 m/s beyond bearing range
            target = {
                "id": "distant_torch",
                "kind": "ship",
                "hostile": True,
                "position_m": [16000.0, -500.0 + tick * 1.0, 200.0],
                "velocity_mps": [0.0, 60.0, 0.0],
                "emission": 3.4,
            }
            suite.update(tick, ship_pos, ship_vel, systems, [target])
            flares = suite.public_flares(tick)
            self.assertEqual(len(flares), 1)
            fl = flares[0]
            self.assertNotIn("position_m", fl)
            self.assertNotIn("target_id", fl)
            self.assertGreaterEqual(float(fl["cone_deg"]), 7.0)
            u = _unit(tuple(fl["bearing_unit"]))
            if prev_u is not None:
                c = max(-1.0, min(1.0, dot(prev_u, u)))
                ang_deg = math.degrees(math.acos(c))
                max_deg_step = max(max_deg_step, ang_deg)
            prev_u = u

        # Previously snapped by 5-8 degrees every 12 ticks (5 Hz); now smooth < 0.25 deg/tick!
        self.assertLess(max_deg_step, 0.25, f"Thermal flare bearing snapped {max_deg_step:.2f} deg in one tick!")

    def test_knife_fight_live_combat_streams_and_smooth_tracks(self) -> None:
        sim = Simulation("knife_fight_01")
        sess = "s86_tac"
        seq = 1
        sim.step([
            _cmd(sim, sess, seq, "claim", seat="helm"),
            _cmd(sim, sess, seq + 1, "claim", seat="ops"),
            _cmd(sim, sess, seq + 2, "arm", armed=True),
        ])
        seq += 3
        # Fire forward railgun + deploy countermeasure + LIDAR sensor ping
        sim.step([
            _cmd(sim, sess, seq, "ops", action="fire_forward", params={}),
            _cmd(sim, sess, seq + 1, "ops", action="launch_countermeasure", params={}),
            _cmd(sim, sess, seq + 2, "ops", action="sensor_ping", params={}),
        ])
        seq += 3
        saw_proj = False
        saw_cm = False
        saw_ping = False
        for _ in range(20):
            sim.step([])
            snap = sim.snapshot_for(sess)
            if snap.get("projectiles") and snap.get("projectile_kinds") and snap.get("projectile_dirs"):
                saw_proj = True
            if snap.get("countermeasures"):
                saw_cm = True
            if int(snap.get("sensor_ping_ticks", 0)) > 0:
                saw_ping = True
        self.assertTrue(saw_proj, "Expected railgun projectile + kind + dir in snapshot")
        self.assertTrue(saw_cm, "Expected countermeasure position in snapshot")
        self.assertTrue(saw_ping, "Expected active LIDAR sensor_ping_ticks in snapshot")


if __name__ == "__main__":
    unittest.main()
