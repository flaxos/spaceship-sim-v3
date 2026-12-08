"""Physical damped salvage/tow tether controller between ship and drifting vessel."""
from .motion import ZERO, dot, norm, normalize, scale, sub


class TetherController:
    def __init__(self, max_tension_n=450.0):
        self.state = "FREE"  # FREE | ATTACHED | SNAPPED
        self.target_id = None
        self.rest_length_m = 12.0
        self.max_tension_n = float(max_tension_n)
        self.k_spring = 100.0
        self.c_damp = 90.0
        self.last_tension_n = 0.0

    def try_attach(self, ship_motion, target_contact, *, max_range_m=22.0, max_speed_mps=0.55):
        if target_contact is None:
            return False, "missing_target"
        if self.state == "ATTACHED":
            return False, "already_attached"
        t_pos = tuple(float(x) for x in target_contact["position_m"])
        t_vel = tuple(float(x) for x in target_contact.get("velocity_mps", ZERO))
        dist_m, speed_mps, _ = ship_motion.relative(t_pos, t_vel)
        if dist_m > max_range_m:
            return False, "out_of_tether_range"
        if speed_mps > max_speed_mps:
            return False, "relative_speed_too_high"
        self.state = "ATTACHED"
        self.target_id = target_contact["id"]
        self.rest_length_m = max(6.0, dist_m)
        self.last_tension_n = 0.0
        return True, "tether_attached"

    def detach(self):
        if self.state != "ATTACHED":
            return False, "tether_not_attached"
        self.state = "FREE"
        self.target_id = None
        self.last_tension_n = 0.0
        return True, "tether_detached"

    def step(self, dt, ship_motion, target_contact):
        """Return (world_force_on_ship_n, event_reason_or_none) and accelerate target symmetrically."""
        if self.state != "ATTACHED" or target_contact is None:
            self.last_tension_n = 0.0
            return ZERO, None
        t_pos = tuple(float(x) for x in target_contact["position_m"])
        t_vel = tuple(float(x) for x in target_contact.get("velocity_mps", ZERO))
        r = sub(t_pos, ship_motion.position)
        dist_m = norm(r)
        if dist_m <= self.rest_length_m or dist_m < 1e-6:
            self.last_tension_n = 0.0
            return ZERO, None

        r_hat = normalize(r)
        rel_v = sub(t_vel, ship_motion.velocity)
        sep_rate = dot(rel_v, r_hat)
        tension = self.k_spring * (dist_m - self.rest_length_m) + max(0.0, self.c_damp * sep_rate)
        if tension > self.max_tension_n:
            self.state = "SNAPPED"
            self.target_id = None
            self.last_tension_n = tension
            return ZERO, "tether_snapped"

        self.last_tension_n = tension
        ship_force = scale(r_hat, tension)
        target_mass = max(100.0, float(target_contact.get("mass_kg", 900.0)))
        dv_target = scale(r_hat, -(tension / target_mass) * dt)
        new_t_vel = [t_vel[i] + dv_target[i] for i in range(3)]
        target_contact["velocity_mps"] = new_t_vel
        return ship_force, None

    def snapshot_dict(self):
        return {
            "tether_state": self.state,
            "tether_target": self.target_id,
            "tether_rest_m": self.rest_length_m,
            "tether_tension_n": round(self.last_tension_n, 2),
            "tether_max_n": self.max_tension_n,
        }
