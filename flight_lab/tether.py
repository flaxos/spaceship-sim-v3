"""Physical damped salvage/tow tether & ship-to-ship underway umbilical transfer."""
from .motion import ZERO, dot, norm, normalize, scale, sub

VALID_TRANSFER_RESOURCES = ("main_fuel", "rcs", "coolant", "rail", "torp", "spare")
UMBILICAL_MAX_RANGE_M = 120.0
DEFAULT_TETHER_RANGE_M = 85.0
DEFAULT_TETHER_MAX_SPEED_MPS = 0.85


def step_umbilical_transfer(dt: float, xfer: dict, donor, receiver, dist_m: float) -> tuple[bool, str | None]:
    """Advance one 60 Hz umbilical resupply step with exact conservation. Returns (active, reason)."""
    if dist_m > UMBILICAL_MAX_RANGE_M:
        return False, "umbilical_snapped"
    res = str(xfer.get("resource", "")).lower()
    if res not in VALID_TRANSFER_RESOURCES:
        return False, "unknown_transfer_resource"
    donor_sys = donor.systems
    recv_sys = receiver.systems
    pump_scale = 1.5 if donor_sys.role_class == "tug" else 1.0
    rem = float(xfer.get("remaining", 0.0))

    if res == "main_fuel":
        cap_room = max(0.0, donor_sys.main_fuel_kg)
        recv_room = max(0.0, recv_sys.main_fuel_cap_kg - recv_sys.main_fuel_kg)
        rate = 12.0 * pump_scale * dt
        step_amt = min(rate, rem, cap_room, recv_room)
        if step_amt <= 1e-6:
            reason = "completed" if rem <= 1e-4 else ("receiver_full" if recv_room <= 1e-6 else "donor_empty")
            return False, reason
        donor_sys.main_fuel_kg -= step_amt
        recv_sys.main_fuel_kg += step_amt
        xfer["transferred"] = float(xfer.get("transferred", 0.0)) + step_amt
        xfer["remaining"] = max(0.0, rem - step_amt)
        return (True, None) if xfer["remaining"] > 1e-4 else (False, "completed")

    if res == "rcs":
        cap_room = max(0.0, donor_sys.rcs_fuel_kg)
        recv_room = max(0.0, recv_sys.rcs_fuel_cap_kg - recv_sys.rcs_fuel_kg)
        rate = 6.0 * pump_scale * dt
        step_amt = min(rate, rem, cap_room, recv_room)
        if step_amt <= 1e-6:
            reason = "completed" if rem <= 1e-4 else ("receiver_full" if recv_room <= 1e-6 else "donor_empty")
            return False, reason
        donor_sys.rcs_fuel_kg -= step_amt
        recv_sys.rcs_fuel_kg += step_amt
        xfer["transferred"] = float(xfer.get("transferred", 0.0)) + step_amt
        xfer["remaining"] = max(0.0, rem - step_amt)
        return (True, None) if xfer["remaining"] > 1e-4 else (False, "completed")

    if res == "coolant":
        recv_drop = min(18.0 * pump_scale * dt, max(0.0, recv_sys.drive_temp_k - recv_sys.ambient_k))
        donor_room = max(0.0, (donor_sys.heatsink_max_k - 15.0) - donor_sys.heatsink_temp_k)
        step_amt = min(recv_drop, rem, donor_room * 1.5)
        if step_amt <= 1e-5:
            reason = "completed" if rem <= 1e-4 else ("donor_heatsink_full" if donor_room <= 1e-4 else "receiver_cooled")
            return False, reason
        recv_sys.drive_temp_k -= step_amt
        donor_sys.heatsink_temp_k += step_amt * (2.0 / 3.0)
        xfer["transferred"] = float(xfer.get("transferred", 0.0)) + step_amt
        xfer["remaining"] = max(0.0, rem - step_amt)
        return (True, None) if xfer["remaining"] > 1e-4 else (False, "completed")

    if res == "rail":
        if donor_sys.railgun_ammo <= 0:
            return False, "donor_empty"
        if recv_sys.railgun_ammo >= recv_sys.railgun_ammo_cap:
            return False, "receiver_full"
        xfer["pulse_ticks"] = int(xfer.get("pulse_ticks", 0)) + 1
        if xfer["pulse_ticks"] >= 15:
            xfer["pulse_ticks"] = 0
            donor_sys.railgun_ammo -= 1
            recv_sys.railgun_ammo += 1
            xfer["transferred"] = float(xfer.get("transferred", 0.0)) + 1.0
            xfer["remaining"] = max(0.0, rem - 1.0)
        return (True, None) if xfer["remaining"] > 0.5 else (False, "completed")

    if res == "torp":
        if donor_sys.torpedo_ammo <= 0:
            return False, "donor_empty"
        if recv_sys.torpedo_ammo >= recv_sys.torpedo_ammo_cap:
            return False, "receiver_full"
        xfer["pulse_ticks"] = int(xfer.get("pulse_ticks", 0)) + 1
        if xfer["pulse_ticks"] >= 30:
            xfer["pulse_ticks"] = 0
            donor_sys.torpedo_ammo -= 1
            recv_sys.torpedo_ammo += 1
            xfer["transferred"] = float(xfer.get("transferred", 0.0)) + 1.0
            xfer["remaining"] = max(0.0, rem - 1.0)
        return (True, None) if xfer["remaining"] > 0.5 else (False, "completed")

    # res == "spare"
    if donor_sys.spare_parts <= 0:
        return False, "donor_empty"
    dmg_key = None
    dmg_node = None
    worst_h = 0.90
    for key, node in receiver.subsystems.nodes.items():
        if node.status != "DESTROYED" and node.health > 0.0 and node.health < worst_h:
            worst_h = node.health
            dmg_key = key
            dmg_node = node
    if dmg_node is None and recv_sys.spare_parts >= recv_sys.spare_parts_cap:
        return False, "receiver_full"
    xfer["pulse_ticks"] = int(xfer.get("pulse_ticks", 0)) + 1
    if xfer["pulse_ticks"] >= 20:
        xfer["pulse_ticks"] = 0
        donor_sys.spare_parts -= 1
        if dmg_node is not None:
            dmg_node.health = min(0.90, dmg_node.health + 0.20)
            dmg_node.restore()
            if hasattr(receiver, "sync_repaired_subsystem"):
                receiver.sync_repaired_subsystem(dmg_key, dmg_node)
        else:
            recv_sys.spare_parts += 1
        xfer["transferred"] = float(xfer.get("transferred", 0.0)) + 1.0
        xfer["remaining"] = max(0.0, rem - 1.0)
    return (True, None) if xfer["remaining"] > 0.5 else (False, "completed")


class TetherController:
    def __init__(self, max_tension_n=450.0):
        self.state = "FREE"  # FREE | ATTACHED | SNAPPED
        self.target_id = None
        self.rest_length_m = 12.0
        self.min_rest_m = 6.0
        self.max_rest_m = 200.0
        self.spool_mode = "HOLD"  # HOLD | REEL | PAYOUT
        self.spool_rate_mps = 0.50
        self.max_tension_n = float(max_tension_n)
        self.k_spring = 100.0
        self.c_damp = 90.0
        self.last_tension_n = 0.0
        self.peak_tension_n = 0.0

    def try_attach(
        self,
        ship_motion,
        target_contact,
        *,
        max_range_m=DEFAULT_TETHER_RANGE_M,
        max_speed_mps=DEFAULT_TETHER_MAX_SPEED_MPS,
    ):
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
        self.max_rest_m = max(self.max_rest_m, float(max_range_m) + 35.0)
        self.rest_length_m = max(self.min_rest_m, dist_m)
        self.spool_mode = "HOLD"
        self.last_tension_n = 0.0
        self.peak_tension_n = 0.0
        return True, "tether_attached"

    def detach(self):
        if self.state != "ATTACHED":
            return False, "tether_not_attached"
        self.state = "FREE"
        self.target_id = None
        self.spool_mode = "HOLD"
        self.last_tension_n = 0.0
        return True, "tether_detached"

    def set_spool(self, mode):
        alias = {
            "REEL": "REEL",
            "IN": "REEL",
            "PAYOUT": "PAYOUT",
            "OUT": "PAYOUT",
            "HOLD": "HOLD",
            "STOP": "HOLD",
        }
        resolved = alias.get(str(mode or "").strip().upper())
        if resolved is None:
            return False, "invalid_tether"
        if self.state != "ATTACHED":
            return False, "tether_not_attached"
        self.spool_mode = resolved
        return True, f"tether_spool_{resolved.lower()}"

    def step(self, dt, ship_motion, target_contact):
        """Return (world_force_on_ship_n, event_reason_or_none) and accelerate target symmetrically."""
        if self.state != "ATTACHED" or target_contact is None:
            self.last_tension_n = 0.0
            self.spool_mode = "HOLD"
            return ZERO, None
        if self.spool_mode == "REEL":
            self.rest_length_m = max(self.min_rest_m, self.rest_length_m - self.spool_rate_mps * dt)
            if self.rest_length_m <= self.min_rest_m + 1e-6:
                self.spool_mode = "HOLD"
        elif self.spool_mode == "PAYOUT":
            self.rest_length_m = min(self.max_rest_m, self.rest_length_m + self.spool_rate_mps * dt)
            if self.rest_length_m >= self.max_rest_m - 1e-6:
                self.spool_mode = "HOLD"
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
        self.peak_tension_n = max(self.peak_tension_n, tension)
        if tension > self.max_tension_n:
            self.state = "SNAPPED"
            self.target_id = None
            self.spool_mode = "HOLD"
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
        out = {
            "tether_state": self.state,
            "tether_target": self.target_id,
            "tether_rest_m": round(self.rest_length_m, 3),
            "tether_tension_n": round(self.last_tension_n, 2),
            "tether_max_n": self.max_tension_n,
        }
        if self.state == "ATTACHED":
            out["tether_spool"] = self.spool_mode
            out["tether_peak_n"] = round(self.peak_tension_n, 1)
        return out
