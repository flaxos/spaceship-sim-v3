"""Physical docking corridor evaluation and zero-burn hard-latch state."""
from dataclasses import dataclass
import math

from .motion import ZERO, angle_between_vectors, dot, norm, rotate, sub


@dataclass
class Berth:
    id: str
    position_m: tuple
    velocity_mps: tuple = ZERO
    forward_world: tuple = (1.0, 0.0, 0.0)
    up_world: tuple = (0.0, 0.0, 1.0)
    max_range_m: float = 5.0
    max_lateral_m: float = 0.75
    max_angle_deg: float = 8.0
    max_roll_deg: float = 15.0
    max_closing_mps: float = 0.35
    max_lateral_mps: float = 0.15
    impact_speed_mps: float = 0.65


class DockingController:
    def __init__(self, berth=None):
        self.berth = berth
        self.state = "FREE"  # FREE | CORRIDOR | SOFT_CAPTURE | HARD_LATCH
        self.capture_ticks = 0
        self.latched_offset_m = None
        self.last_metrics = {
            "axial_m": 0.0,
            "lateral_m": 0.0,
            "angle_deg": 0.0,
            "roll_deg": 0.0,
            "closing_mps": 0.0,
            "lateral_mps": 0.0,
            "corridor_ok": False,
        }

    @property
    def latched(self):
        return self.state == "HARD_LATCH"

    def evaluate(self, motion):
        if self.berth is None:
            return None
        b = self.berth
        r = sub(motion.position, b.position_m)
        dist = norm(r)
        # Berth forward_world points INTO the berth collar; ship approaches from -forward_world
        # or approaches facing berth's -forward_world so nose opposes collar normal.
        axial = dot(r, b.forward_world)
        lat_vec = sub(r, tuple(c * axial for c in b.forward_world))
        lateral_m = norm(lat_vec)

        rel_v = sub(motion.velocity, b.velocity_mps)
        closing_mps = -dot(r, rel_v) / dist if dist > 1e-6 else 0.0
        lat_v = sub(rel_v, tuple(c * dot(rel_v, b.forward_world) for c in b.forward_world))
        lateral_mps = norm(lat_v)

        ship_fwd = rotate(motion.q, (1.0, 0.0, 0.0))
        ship_up = rotate(motion.q, (0.0, 0.0, 1.0))
        desired_nose = tuple(-c for c in b.forward_world)
        angle_deg = math.degrees(angle_between_vectors(ship_fwd, desired_nose))
        roll_deg = math.degrees(angle_between_vectors(ship_up, b.up_world))

        corridor_ok = (
            dist <= b.max_range_m
            and lateral_m <= b.max_lateral_m
            and angle_deg <= b.max_angle_deg
            and roll_deg <= b.max_roll_deg
            and abs(closing_mps) <= b.max_closing_mps
            and lateral_mps <= b.max_lateral_mps
        )
        self.last_metrics = {
            "axial_m": abs(axial),
            "lateral_m": lateral_m,
            "angle_deg": angle_deg,
            "roll_deg": roll_deg,
            "closing_mps": closing_mps,
            "lateral_mps": lateral_mps,
            "corridor_ok": corridor_ok,
        }
        if self.state == "HARD_LATCH":
            return None

        if dist <= 2.2 and norm(rel_v) > b.impact_speed_mps:
            self.capture_ticks = 0
            self.state = "FREE"
            return "collar_impact"

        if corridor_ok:
            self.capture_ticks += 1
            self.state = "SOFT_CAPTURE" if self.capture_ticks >= 30 else "CORRIDOR"
        else:
            self.capture_ticks = 0
            self.state = "FREE"
        return None

    def try_latch(self, motion):
        if self.berth is None:
            return False, "no_berth"
        if self.state == "HARD_LATCH":
            return False, "already_latched"
        if not self.last_metrics["corridor_ok"]:
            return False, "outside_dock_corridor"
        self.state = "HARD_LATCH"
        self.latched_offset_m = sub(motion.position, self.berth.position_m)
        motion.velocity = self.berth.velocity_mps
        return True, "docked_latched"

    def undock(self):
        if self.state != "HARD_LATCH":
            return False, "not_latched"
        self.state = "FREE"
        self.capture_ticks = 0
        self.latched_offset_m = None
        return True, "undocked"

    def hold_latched_pose(self, motion, dt):
        if self.state == "HARD_LATCH" and self.berth is not None:
            motion.velocity = self.berth.velocity_mps
            if self.latched_offset_m is not None:
                motion.position = tuple(bp + off for bp, off in zip(self.berth.position_m, self.latched_offset_m))
            else:
                motion.position = tuple(p + v * dt for p, v in zip(motion.position, motion.velocity))

    def snapshot_dict(self):
        return {
            "dock_state": self.state,
            "berth_id": self.berth.id if self.berth else None,
            "berth_position_m": list(self.berth.position_m) if self.berth else None,
            "dock_metrics": dict(self.last_metrics),
        }
