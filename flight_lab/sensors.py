"""Deterministic emissions, sensor degradation, and honest track uncertainty."""
import math

from .gravity import segment_occluded_by_gravity
from .motion import ZERO, add, clamp, norm, scale, sub


def ship_emission(systems, delivered_drive=0.0, sensor_mode="PASSIVE"):
    """Map ship thermal/radar output into SensorSuite's detection multiplier [0.35, 2.5]."""
    ir_kw = systems.ir_signature_kw(delivered_drive)
    if sensor_mode == "ACTIVE":
        base = max(2.0, 0.85 + ir_kw * 0.08)
    elif not systems.radiator_deployed and delivered_drive <= 0.01:
        base = 0.35
    else:
        base = 0.85 + ir_kw * 0.08
    return clamp(base, 0.35, 2.5)


class SensorSuite:
    def __init__(self, seed=0):
        self.seed = int(seed)
        self.mode = "PASSIVE"  # PASSIVE | ACTIVE
        self.health = 1.0
        self.tracks = {}

    def set_mode(self, mode):
        upper = str(mode).upper()
        if upper not in ("PASSIVE", "ACTIVE"):
            raise ValueError(f"unknown sensor mode {mode}")
        self.mode = upper

    def _noise_vec(self, tick, idx, magnitude):
        if magnitude <= 0.0:
            return ZERO
        # Deterministic trigonometric hash keyed on seed, tick, and entity index.
        phase = (self.seed + 1) * 1.13 + tick * 0.37 + idx * 2.17
        return (
            math.sin(phase) * magnitude,
            math.cos(phase * 1.7) * magnitude,
            math.sin(phase * 2.3 + 0.7) * magnitude,
        )

    def own_ir_detect_range_m(self, systems, delivered_drive=0.0):
        """Return how far an enemy passive sensor sees our ship (reduced steeply when stealth-soaked)."""
        sig_kw = systems.ir_signature_kw(delivered_drive)
        base = 900.0 + sig_kw * 140.0
        if self.mode == "ACTIVE":
            base = max(base, 5500.0)
        return clamp(base, 450.0, 12000.0)

    def update(self, tick, ship_pos, ship_vel, systems, contacts, countermeasures=(), gravity_sources=()):
        """Return track dict keyed by contact id; degraded/unpowered/occluded sensors obscure truth."""
        bus_frac = clamp(systems.bus_mw("sensors") / 0.35, 0.0, 1.0)
        eff = bus_frac * self.health if systems.sensors_online else 0.0
        range_mult = 3.0 if self.mode == "ACTIVE" else 1.0
        max_range = 4500.0 * range_mult * max(0.0, eff)

        tracks = {}
        for idx, contact in enumerate(contacts):
            cid = contact["id"]
            cpos = tuple(contact["position_m"])
            cvel = tuple(contact.get("velocity_mps", ZERO))
            dist_m = norm(sub(cpos, ship_pos))
            emission = float(contact.get("emission", 1.0))
            detect_range = max_range * clamp(emission, 0.35, 2.5)
            # Static beacons/berths remain registered nav aids inside nominal sensor power,
            # while solid gravity bodies still mask direct line of sight cleanly.
            is_nav_aid = contact.get("kind") in ("beacon", "berth")
            occluded = segment_occluded_by_gravity(ship_pos, cpos, gravity_sources) is not None

            if eff <= 0.05 or occluded or (not is_nav_aid and dist_m > detect_range):
                tracks[cid] = {
                    "id": cid,
                    "kind": contact.get("kind", "contact"),
                    "lock_quality": "LOST",
                    "lost": True,
                    "occluded": occluded,
                    "position_m": list(self.tracks[cid]["position_m"]) if cid in self.tracks else list(ship_pos),
                    "velocity_mps": list(ZERO),
                    "uncertainty_m": 9999.0,
                    "range_m": None,
                    "hostile": bool(contact.get("hostile", False)),
                    "subsystems": None,
                }
                continue

            if eff >= 0.75 and (is_nav_aid or self.mode == "ACTIVE" or dist_m <= detect_range * 0.65):
                quality = "LOCKED"
                unc_m = 0.0 if is_nav_aid and eff >= 0.75 else max(0.0, (1.0 - eff) * 20.0)
                vel_noise = 0.0
            else:
                quality = "COARSE"
                unc_m = max(12.0, (1.0 - eff) * 140.0 + dist_m * (0.025 if self.mode == "PASSIVE" else 0.008))
                vel_noise = unc_m * 0.04

            if not is_nav_aid and countermeasures:
                for cm in countermeasures:
                    if not cm.get("active", True):
                        continue
                    if cm.get("owner_ship") == cid and norm(sub(tuple(cm["position_m"]), cpos)) <= 700.0:
                        quality = "COARSE"
                        unc_m = max(unc_m, 75.0)
                        vel_noise = max(vel_noise, 8.0)
                        break

            est_pos = add(cpos, self._noise_vec(tick, idx, unc_m))
            est_vel = add(cvel, self._noise_vec(tick, idx + 17, vel_noise))
            tracks[cid] = {
                "id": cid,
                "kind": contact.get("kind", "contact"),
                "lock_quality": quality,
                "lost": False,
                "occluded": False,
                "position_m": list(est_pos),
                "velocity_mps": list(est_vel),
                "uncertainty_m": unc_m,
                "range_m": norm(sub(est_pos, ship_pos)),
                "hostile": bool(contact.get("hostile", False)),
                "forward_world": contact.get("forward_world"),
                "up_world": contact.get("up_world"),
                "subsystems": contact["subsystems"].snapshot_dict() if ("subsystems" in contact and quality == "LOCKED") else None,
            }
        self.tracks = tracks
        return tracks
