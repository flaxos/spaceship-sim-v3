import math
import unittest

from flight_lab.engine import BEACON, DT, Flight
from flight_lab.motion import Motion, ZERO, rotate


class Boundary:
    def __init__(self, ceiling=1.0):
        self.flight = Flight(ceiling, epoch="lab")
        self.session = "pilot1"
        self.seq = 0

    def command(self, kind="input", throttle=0.0, translation=ZERO, rate=ZERO, **overrides):
        self.seq += 1
        msg = dict(v=1, type=kind, epoch="lab", session=self.session, seq=self.seq, seen_tick=self.flight.tick)
        if kind in ("input", "arm"):
            msg.update(throttle=throttle, translation=list(translation), rate=list(rate))
        msg.update(overrides)
        return self.session, msg

    def apply(self, *args, **kwargs):
        acks, _ = self.flight.step([self.command(*args, **kwargs)])
        return acks[0]

    def claim_and_arm(self):
        assert self.apply("claim")["reason"] == "claimed"
        assert self.apply()["reason"] == "neutral"
        assert self.apply("arm")["reason"] == "armed"

    def hold(self, ticks, **demand):
        for index in range(ticks):
            commands = [self.command(**demand)] if index % 3 == 0 else []
            self.flight.step(commands)


class FlightTests(unittest.TestCase):
    def test_drive_sanity(self):
        for ceiling, expected in [(1.0, 5.0), (0.5, 2.5)]:
            lab = Boundary(ceiling)
            lab.claim_and_arm()
            lab.hold(300, throttle=1)
            state = lab.flight.snapshot()
            self.assertAlmostEqual(state["velocity_mps"][0], expected)
            self.assertAlmostEqual(state["position_m"][0], 2.5*expected)
            self.assertAlmostEqual(state["drive_s"], 120 - expected)

    def test_cap_read_projection_cut_and_coast(self):
        lab = Boundary(0.3)
        lab.claim_and_arm()
        ack = lab.apply(throttle=0.6, translation=(0, 1, 0), rate=(0, 0, 1))
        self.assertEqual((ack["reason"], ack["status"]), ("cap", "limited"))
        before = lab.flight.snapshot()
        self.assertEqual(before, lab.flight.snapshot())
        self.assertEqual((before["requested"], before["available"], before["delivered_n"]), (.6, .3, 300))
        self.assertEqual(before["rcs_delivered_n"], [0, 100, 0])
        acks, _ = lab.flight.step([lab.command(throttle=1), lab.command("cut"), lab.command(throttle=1)])
        self.assertEqual([a["status"] for a in acks], ["superseded", "accepted", "superseded"])
        state = lab.flight.snapshot()
        for field in ("q", "velocity_mps", "drive_s", "rcs_s"):
            self.assertEqual(state[field], before[field])
        self.assertEqual((state["delivered"], state["rcs_delivered_n"], state["rate_rad_s"]), (0, list(ZERO), list(ZERO)))
        lab.hold(30)
        self.assertGreater(lab.flight.motion.position[0], before["position_m"][0])
        self.assertEqual(lab.flight.drive_s, before["drive_s"])

    def test_yaw_during_coast_lateral_rcs_and_bounded_axes(self):
        lab = Boundary()
        lab.claim_and_arm()
        lab.flight.motion.velocity = (3.0, -2.0, 0.0)
        lab.hold(180, rate=(0, 0, 1))
        self.assertEqual(lab.flight.motion.velocity, (3.0, -2.0, 0.0))
        self.assertAlmostEqual(rotate(lab.flight.motion.q, (1, 0, 0))[1], 1)
        lab.hold(60, translation=(0, 1, 0))
        self.assertAlmostEqual(lab.flight.motion.velocity[0], 2.9)
        lab.apply(translation=(1, 1, 1), rate=(1, 1, 1))
        self.assertAlmostEqual(math.hypot(*lab.flight.rcs_force), 100)
        self.assertAlmostEqual(math.hypot(*lab.flight.angular_rate), math.pi/6)

    def test_final_partial_reserves(self):
        lab = Boundary()
        lab.claim_and_arm()
        lab.flight.drive_s = lab.flight.rcs_s = DT/2
        lab.apply(throttle=1, translation=(0, 1, 0))
        s = lab.flight.snapshot()
        self.assertEqual((s["delivered_n"], s["rcs_delivered_n"], s["drive_s"], s["rcs_s"]),
                         (500, [0, 50, 0], 0, 0))
        lab.flight.step()
        self.assertEqual(lab.flight.snapshot()["velocity_mps"], s["velocity_mps"])
        self.assertEqual(lab.flight.reasons, ["drive_exhausted", "rcs_exhausted"])

    def test_timed_benchmark_route(self):
        lab = Boundary()
        lab.claim_and_arm()
        lab.hold(900)  # 15 s for orientation before the exercise
        lab.hold(300, translation=(0, 1, 0))
        lab.hold(300)
        lab.hold(300, translation=(0, -1, 0))
        lab.hold(1800, throttle=1)
        lab.hold(5040)
        lab.hold(360, rate=(0, 0, 1))
        self.assertAlmostEqual(lab.flight.motion.velocity[0], 30)
        lab.hold(1800, throttle=1)
        lab.apply("cut")
        first_finish = None
        for _ in range(179):
            _, events = lab.flight.step()
            if any(e["reason"] == "finished" for e in events):
                first_finish = lab.flight.tick
        state = lab.flight.snapshot()
        self.assertTrue(state["finished"])
        self.assertEqual(state["dwell_ticks"], 180)
        self.assertLess(state["range_m"], 1e-6)
        self.assertLess(state["speed_mps"], 1e-8)
        self.assertAlmostEqual(state["drive_s"], 60)
        self.assertAlmostEqual(state["rcs_s"], 50)
        print(f"approach: finish tick {first_finish}, end tick {lab.flight.tick}, "
              f'range {state["range_m"]:.3g} m, relative speed {state["speed_mps"]:.3g} m/s')

    def test_relative_speed_and_dwell_edges(self):
        ship = Motion(velocity=(2, 0, 0))
        self.assertEqual(ship.relative((10, 0, 0)), (10, 2, 2))
        self.assertEqual(ship.relative((0, 10, 0)), (10, 2, 0))
        self.assertIsNone(ship.relative(ZERO)[2])
        flight = Flight()
        flight.motion.position = BEACON
        flight.dwell_ticks = 179
        flight.motion.velocity = (0, 0.5, 0)
        flight.step()
        self.assertEqual(flight.dwell_ticks, 0)
        flight.motion.velocity = ZERO
        for _ in range(179):
            flight.step()
        self.assertFalse(flight.finished)
        flight.motion.position = (BEACON[0]+25.01, 5, 0)
        flight.step()
        self.assertEqual(flight.dwell_ticks, 0)


class AuthorityTests(unittest.TestCase):
    def test_fresh_neutral_barriers_and_cut(self):
        lab = Boundary()
        lab.apply("claim")
        self.assertEqual(lab.apply("arm")["reason"], "neutral_required")
        self.assertEqual(lab.apply(throttle=.2)["reason"], "cut")
        lab.apply()
        acks, _ = lab.flight.step([lab.command("arm"), lab.command(throttle=1)])
        self.assertEqual([a["reason"] for a in acks], ["nonneutral", "cut"])
        lab.apply()
        lab.apply("arm")
        self.assertEqual(lab.apply(throttle=1, seen_tick=lab.flight.tick-1)["reason"], "before_barrier")
        lab.apply(throttle=.5)
        lab.hold(18, throttle=.5)
        cut_seq = lab.apply("cut", seen_tick=0)["seq"]
        acks, _ = lab.flight.step([lab.command(seq=cut_seq)])
        self.assertEqual(acks[0]["reason"], "replayed")
        self.assertEqual(lab.apply("arm")["reason"], "neutral_required")
        self.assertEqual(lab.apply(throttle=.5, seen_tick=0)["reason"], "stale_tick")

    def test_newest_valid_input_and_session_binding(self):
        lab = Boundary()
        lab.claim_and_arm()
        acks, _ = lab.flight.step([lab.command(throttle=.8), lab.command(throttle=.4)])
        self.assertEqual([ack["status"] for ack in acks], ["superseded", "accepted"])
        self.assertEqual(lab.flight.delivered, .4)
        bad = [lab.command(epoch="previous"), lab.command(session="other"), lab.command(seen_tick=999)]
        self.assertEqual([a["reason"] for a in lab.flight.step(bad)[0]], ["wrong_epoch", "wrong_session", "future_tick"])
        lab.session = "pilot2"
        self.assertEqual(lab.apply("claim")["reason"], "occupied")
        self.assertEqual(lab.apply("cut")["reason"], "unowned")
        lab.flight.step(disconnected=["pilot1"])
        pos = lab.flight.motion.position
        self.assertIsNone(lab.flight.owner)
        lab.apply("claim")
        self.assertGreater(lab.flight.motion.position[0], pos[0])
        self.assertFalse(lab.flight.pilot.armed)
        self.assertEqual(lab.apply(throttle=1)["reason"], "cut")
        self.assertEqual(lab.apply("release")["reason"], "released")
        self.assertIsNone(lab.flight.owner)

    def test_expiry_and_backlog(self):
        for mode in ("tick", "wall", "backlog"):
            lab = Boundary()
            lab.claim_and_arm()
            lab.apply(throttle=.5)
            motion_seq = lab.seq
            if mode == "tick":
                for _ in range(14):
                    lab.flight.step()
                self.assertTrue(lab.flight.pilot.armed)
            acks, events = lab.flight.step([lab.command(throttle=.5)], wall_expired=mode=="wall",
                                            backlog=mode=="backlog")
            self.assertEqual(events[0]["seq"], motion_seq)
            self.assertEqual(acks[0]["status"], "denied")
            self.assertEqual(lab.flight.delivered, 0)
            self.assertFalse(lab.flight.pilot.armed)
            self.assertEqual(lab.flight.owner, None if mode == "backlog" else "pilot1")

    def test_non_neutral_cancels_earlier_readiness_and_release_supersedes(self):
        lab = Boundary()
        lab.apply("claim")
        lab.flight.step([lab.command(), lab.command(throttle=1)])
        self.assertFalse(lab.flight.snapshot()["neutral_ready"])
        self.assertEqual(lab.apply("arm")["reason"], "neutral_required")
        lab.apply()
        lab.apply("arm")
        acks, _ = lab.flight.step([lab.command(throttle=1), lab.command("release")])
        self.assertEqual([a["status"] for a in acks], ["superseded", "accepted"])
        self.assertEqual(lab.flight.drive_s, 120)
