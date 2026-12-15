"""Deterministic emissions, sensor degradation, and honest track uncertainty."""
import math

from .gravity import segment_occluded_by_gravity
from .motion import ZERO, add, clamp, norm, scale, sub


VALID_IFF_MODES = frozenset({"DARK", "MERCHANT", "COALITION", "CUSTOM"})


def ship_emission(systems, delivered_drive=0.0, sensor_mode="PASSIVE", ping_active=False):
    """Map ship thermal/radar output into SensorSuite's detection multiplier [0.35, 2.5]."""
    if ping_active:
        return 2.5
    ir_kw = systems.ir_signature_kw(delivered_drive)
    if sensor_mode == "ACTIVE":
        base = max(2.0, 0.85 + ir_kw * 0.08)
    elif not systems.radiator_deployed and delivered_drive <= 0.01 and not systems.jammer_active():
        base = 0.35
    else:
        base = 0.85 + ir_kw * 0.08
    if systems.jammer_active():
        base = max(base, 2.1)
    return clamp(base, 0.35, 2.5)


class SensorSuite:
    def __init__(self, seed=0):
        self.seed = int(seed)
        self.mode = "PASSIVE"  # PASSIVE | ACTIVE
        self.health = 1.0
        self.tracks = {}
        self.ping_active_ticks = 0
        self.ping_cooldown_ticks = 0
        self.unmasked_ids = set()

    def start_ping(self, active_ticks=180, cooldown_ticks=300):
        self.ping_active_ticks = max(1, int(active_ticks))
        self.ping_cooldown_ticks = max(self.ping_active_ticks, int(cooldown_ticks))

    def step_ping(self):
        if self.ping_active_ticks > 0:
            self.ping_active_ticks -= 1
        if self.ping_cooldown_ticks > 0:
            self.ping_cooldown_ticks -= 1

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
        if self.ping_active_ticks > 0:
            base = max(base, 9500.0)
        elif systems.jammer_active():
            base = max(base, 7200.0)
        elif self.mode == "ACTIVE":
            base = max(base, 5500.0)
        return clamp(base, 450.0, 12000.0)

    def update(self, tick, ship_pos, ship_vel, systems, contacts, countermeasures=(), gravity_sources=(), *, sensor_scale=1.0):
        """Return track dict keyed by contact id; degraded/unpowered/occluded sensors obscure truth."""
        bus_frac = clamp(systems.bus_mw("sensors") / 0.35, 0.0, 1.0)
        eff = bus_frac * self.health if systems.sensors_online else 0.0
        range_mult = 10.0 if self.ping_active_ticks > 0 else (3.0 if self.mode == "ACTIVE" else 1.0)
        max_range = 4500.0 * range_mult * max(0.0, eff) * float(sensor_scale)

        tracks = {}
        for idx, contact in enumerate(contacts):
            cid = contact["id"]
            cpos = tuple(contact["position_m"])
            cvel = tuple(contact.get("velocity_mps", ZERO))
            dist_m = norm(sub(cpos, ship_pos))
            emission = float(contact.get("emission", 1.0))
            em_clamped = clamp(emission, 0.35, 2.5)
            detect_range = max_range * em_clamped
            bearing_range = 4500.0 * 7.5 * max(0.0, eff) * em_clamped
            # Static beacons/berths/gates remain registered nav aids inside nominal sensor power,
            # while solid gravity bodies still mask direct line of sight cleanly.
            is_nav_aid = contact.get("kind") in ("beacon", "berth", "gate")
            occluded = segment_occluded_by_gravity(ship_pos, cpos, gravity_sources) is not None
            iff_mode = str(contact.get("iff_mode", "COALITION")).upper()
            iff_code = str(contact.get("iff_code", ""))
            true_hostile = bool(contact.get("hostile", False))
            spoofable = (not is_nav_aid) and iff_mode in ("MERCHANT", "CUSTOM")
            jam_on = bool(contact.get("jammer_active", False))

            if eff > 0.05 and not occluded and not is_nav_aid and dist_m > detect_range and dist_m <= bearing_range:
                if spoofable and (self.ping_active_ticks > 0 or emission >= 1.65 or jam_on):
                    self.unmasked_ids.add(cid)
                unmasked = (not spoofable) or (cid in self.unmasked_ids)
                shown_hostile = true_hostile if unmasked else False
                rel = sub(cpos, ship_pos)
                raw_dir = scale(rel, 1.0 / max(1e-6, dist_m))
                jitter = self._noise_vec(tick, idx + 31, max(0.0, (1.0 - eff) * 0.14))
                b_dir = add(raw_dir, jitter)
                b_n = max(1e-6, norm(b_dir))
                b_unit = [round(c / b_n, 4) for c in b_dir]
                band = "TORCH" if emission >= 1.7 else ("MED" if emission >= 0.9 else "LOW")
                tracks[cid] = {
                    "id": cid,
                    "kind": contact.get("kind", "contact"),
                    "lock_quality": "BEARING_ONLY",
                    "lost": True,
                    "bearing_only": True,
                    "occluded": False,
                    "bearing_unit": b_unit,
                    "emission_band": band,
                    "position_m": list(self.tracks[cid]["position_m"]) if cid in self.tracks else list(ship_pos),
                    "velocity_mps": list(ZERO),
                    "uncertainty_m": 9999.0,
                    "range_m": None,
                    "hostile": shown_hostile,
                    "jammed": False,
                    "iff_mode": iff_mode,
                    "iff_code": iff_code,
                    "iff_unmasked": bool(unmasked),
                    "classification": iff_mode if not unmasked else ("SPOOFED_HOSTILE" if (spoofable and true_hostile) else ("HOSTILE" if true_hostile else iff_mode)),
                    "subsystems": None,
                }
                continue

            if eff <= 0.05 or occluded or (not is_nav_aid and dist_m > detect_range):
                unmasked = (not spoofable) or (cid in self.unmasked_ids)
                shown_hostile = true_hostile if unmasked else False
                tracks[cid] = {
                    "id": cid,
                    "kind": contact.get("kind", "contact"),
                    "lock_quality": "LOST",
                    "lost": True,
                    "bearing_only": False,
                    "occluded": occluded,
                    "position_m": list(self.tracks[cid]["position_m"]) if cid in self.tracks else list(ship_pos),
                    "velocity_mps": list(ZERO),
                    "uncertainty_m": 9999.0,
                    "range_m": None,
                    "hostile": shown_hostile,
                    "jammed": False,
                    "iff_mode": iff_mode,
                    "iff_code": iff_code,
                    "iff_unmasked": bool(unmasked),
                    "classification": "NAV_AID" if is_nav_aid else (iff_mode if not unmasked else ("HOSTILE" if true_hostile else iff_mode)),
                    "subsystems": None,
                }
                continue

            if spoofable and (self.ping_active_ticks > 0 or dist_m <= 1200.0 or emission >= 1.65 or jam_on):
                self.unmasked_ids.add(cid)
            unmasked = (not spoofable) or (cid in self.unmasked_ids)
            shown_hostile = true_hostile if unmasked else False

            if self.ping_active_ticks > 0 and eff >= 0.50:
                quality = "LOCKED"
                unc_m = 0.0 if eff >= 0.75 else max(0.0, (1.0 - eff) * 16.0)
                vel_noise = 0.0
            elif eff >= 0.75 and (is_nav_aid or self.mode == "ACTIVE" or dist_m <= detect_range * 0.65):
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

            jammed = False
            if not is_nav_aid and jam_on and not (self.ping_active_ticks > 0 and dist_m <= 2500.0):
                quality = "COARSE"
                unc_m = max(unc_m, 140.0 + dist_m * 0.035)
                vel_noise = max(vel_noise, 14.0)
                jammed = True

            est_pos = add(cpos, self._noise_vec(tick, idx, unc_m))
            est_vel = add(cvel, self._noise_vec(tick, idx + 17, vel_noise))
            fw_raw = contact.get("forward_world")
            uw_raw = contact.get("up_world")
            tr_entry = {
                "id": cid,
                "kind": contact.get("kind", "contact"),
                "lock_quality": quality,
                "lost": False,
                "bearing_only": False,
                "occluded": False,
                "position_m": [round(float(x), 3) for x in est_pos],
                "velocity_mps": [round(float(x), 3) for x in est_vel],
                "uncertainty_m": round(unc_m, 2),
                "range_m": round(norm(sub(est_pos, ship_pos)), 2),
                "hostile": shown_hostile,
                "jammed": jammed,
                "iff_mode": iff_mode,
                "iff_code": iff_code,
                "iff_unmasked": bool(unmasked),
                "classification": "NAV_AID" if is_nav_aid else (iff_mode if not unmasked else ("SPOOFED_HOSTILE" if (spoofable and true_hostile) else ("HOSTILE" if true_hostile else iff_mode))),
                "forward_world": [round(float(x), 4) for x in fw_raw] if fw_raw is not None else None,
                "up_world": [round(float(x), 4) for x in uw_raw] if uw_raw is not None else None,
                "subsystems": contact["subsystems"].compact_snapshot_dict() if ("subsystems" in contact and quality == "LOCKED") else None,
            }
            if quality == "LOCKED" and contact.get("hull_id"):
                tr_entry["hull_id"] = str(contact["hull_id"])
            tracks[cid] = tr_entry
        self.tracks = tracks
        return tracks
