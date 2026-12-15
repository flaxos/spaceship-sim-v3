"""Deterministic Command Policy engine for Ops/Command authorization and defense."""
import math

from .gravity import gravity_accel
from .motion import ZERO, add, angle_between_vectors, bounded, clamp, norm, normalize, rotate, rotate_inv, scale, sub

FIXED_BORE_CONE_RAD = 0.045  # ~2.58 deg hard-fixed forward nose cone (0 deg gimbal)
PRECISION_BORE_CONE_RAD = 0.031416  # ~1.80 deg precision subsystem-aiming cone (ADR-074)
PRECISION_DAMAGE_MULT = 1.35  # +35% component damage on precision subsystem hits
RAILGUN_SLUG_SPEED_MPS = 6000.0


def ballistic_lead_position(ship_pos, ship_vel, target_pos, target_vel=ZERO, slug_speed=RAILGUN_SLUG_SPEED_MPS, *, gravity_sources=()):
    """Solve two-iteration inertial/tidal intercept position for unguided fixed-forward railgun slugs."""
    rel_v = sub(target_vel, ship_vel)
    est_pos = target_pos
    for _ in range(2):
        dist = norm(sub(est_pos, ship_pos))
        t_flight = clamp(dist / max(1.0, float(slug_speed)), 0.0, 4.0)
        est_pos = add(target_pos, scale(rel_v, t_flight))
        if gravity_sources:
            g_tgt = gravity_accel(est_pos, gravity_sources)
            g_mid = gravity_accel(scale(add(ship_pos, est_pos), 0.5), gravity_sources)
            est_pos = add(est_pos, scale(sub(g_tgt, g_mid), 0.5 * t_flight * t_flight))
    return est_pos


def forward_boresight_solution(motion, tracks, preferred_id=None, *, lead_speed=RAILGUN_SLUG_SPEED_MPS, gravity_sources=(), gimbal_deg=0.0):
    """Return authoritative lead/precision solution dict against public sensor tracks (or None)."""
    tid = preferred_id if (preferred_id and preferred_id in tracks and not tracks[preferred_id].get("lost")) else None
    if tid is None:
        for cid, tr in tracks.items():
            if tr.get("hostile") and not tr.get("lost"):
                tid = cid
                break
    if tid is None:
        return None
    tr = tracks[tid]
    if tr.get("position_m") is None or tr.get("bearing_only"):
        return {"target_id": tid, "err_rad": None, "err_deg": None, "aligned": False, "precision": False, "lead_pos_m": None, "tof_s": None}
    fwd = rotate(motion.q, (1.0, 0.0, 0.0))
    t_pos = tuple(tr["position_m"])
    t_vel = tuple(tr.get("velocity_mps") or ZERO)
    aim_pos = ballistic_lead_position(motion.position, motion.velocity, t_pos, t_vel, lead_speed, gravity_sources=gravity_sources)
    rel = sub(aim_pos, motion.position)
    dist = norm(rel)
    t_flight = clamp(dist / max(1.0, float(lead_speed)), 0.0, 4.0)
    err_rad = angle_between_vectors(fwd, rel)
    g_deg = float(gimbal_deg)
    cone_rad = max(FIXED_BORE_CONE_RAD, math.radians(g_deg)) if g_deg > 0.0 else FIXED_BORE_CONE_RAD
    prec_rad = max(PRECISION_BORE_CONE_RAD, math.radians(g_deg)) if g_deg > 0.0 else PRECISION_BORE_CONE_RAD
    return {
        "target_id": tid,
        "err_rad": err_rad,
        "err_deg": round(math.degrees(err_rad), 2),
        "aligned": err_rad <= cone_rad,
        "precision": err_rad <= prec_rad,
        "lead_pos_m": [round(float(x), 2) for x in aim_pos],
        "tof_s": round(float(t_flight), 2),
    }


def forward_boresight(motion, tracks, preferred_id=None, *, lead_speed=RAILGUN_SLUG_SPEED_MPS, gravity_sources=(), gimbal_deg=0.0):
    """Return (target_id, err_rad, err_deg, aligned) with ballistic lead strictly against public sensor tracks."""
    sol = forward_boresight_solution(
        motion, tracks, preferred_id, lead_speed=lead_speed,
        gravity_sources=gravity_sources, gimbal_deg=gimbal_deg,
    )
    if sol is None:
        return None, None, None, False
    return sol["target_id"], sol["err_rad"], sol["err_deg"], sol["aligned"]

VALID_POLICIES = frozenset({
    "SILENT_COAST",
    "TRACK_ONLY",
    "EVADE_INCOMING",
    "DEFEND_POINT",
    "ENGAGE_AUTHORIZED",
})


class CommandPolicy:
    def __init__(self):
        self.policy = "TRACK_ONLY"
        self.target_id = None
        self.authorizer = None
        self.authorizer_seat = None
        self.last_status = "nominal"
        self.pd_cooldown_ticks = 0
        self.engage_cooldown_ticks = 0
        self.torpedo_cooldown_ticks = 0
        self.ordnance_cooldown_ticks = 0
        self.shots_fired = 0
        self.intercepts = 0

    def set_policy(self, policy, session, seat, target_id=None, tracks=None):
        upper = str(policy).upper()
        if upper not in VALID_POLICIES:
            raise ValueError(f"unknown_policy:{policy}")
        if upper == "ENGAGE_AUTHORIZED":
            if not target_id or not tracks or target_id not in tracks or tracks[target_id].get("lost"):
                self.last_status = "no_sensor_lock"
                return False, "no_sensor_lock"
        self.policy = upper
        self.target_id = target_id
        self.authorizer = session
        self.authorizer_seat = seat
        self.last_status = f"authorized:{upper.lower()}"
        return True, self.last_status

    def step(self, dt, motion, systems, sensors, tracks, salvor_list, countermeasures=(), *, bore_aligned=False, engage_range_m=3200.0, faction=None, pdc_battery=None):
        """Evaluate active policy & countermeasure spoofs -> (evade_rcs_body, events, target_damage_dealt)."""
        evade_rcs = ZERO
        events = []
        target_hits = []

        if self.pd_cooldown_ticks > 0:
            self.pd_cooldown_ticks -= 1
        if self.engage_cooldown_ticks > 0:
            self.engage_cooldown_ticks -= 1
        if self.torpedo_cooldown_ticks > 0:
            self.torpedo_cooldown_ticks -= 1
        if self.ordnance_cooldown_ticks > 0:
            self.ordnance_cooldown_ticks -= 1

        # Countermeasure decoys spoof incoming salvos within capture radius (same faction / friendly CM only)
        for cm in countermeasures:
            if not cm.get("active", True):
                continue
            cm_ok = (cm.get("faction") == faction) if (faction is not None and "faction" in cm) else (not cm.get("hostile", False))
            if not cm_ok:
                continue
            for s in salvor_list:
                spoof_r = float(s.get("cm_spoof_radius_m", 350.0))
                if s.get("active", True) and norm(sub(s["position_m"], cm["position_m"])) <= spoof_r:
                    s["active"] = False
                    self.intercepts += 1
                    self.last_status = "cm_spoof"
                    events.append({"reason": "cm_spoof", "salvo_id": s["id"]})
                    break

        if self.policy == "SILENT_COAST":
            if sensors.mode != "PASSIVE":
                sensors.set_mode("PASSIVE")
            self.last_status = "silent_passive"
            return ZERO, events, target_hits

        # Legacy point-defense path when caller runs CommandPolicy standalone without PdcBattery
        if pdc_battery is None and self.policy in ("DEFEND_POINT", "ENGAGE_AUTHORIZED"):
            incoming = [s for s in salvor_list if s.get("active", True)]
            incoming.sort(key=lambda s: norm(sub(s["position_m"], motion.position)))
            if incoming and self.pd_cooldown_ticks == 0:
                nearest = incoming[0]
                d = norm(sub(nearest["position_m"], motion.position))
                if d <= 900.0:
                    if systems.pd_ammo <= 0:
                        self.last_status = "out_of_ammo"
                    elif systems.pd_capacitor_mj < 2.0:
                        self.last_status = "capacitor_low"
                    else:
                        systems.pd_ammo -= 1
                        systems.pd_capacitor_mj -= 2.0
                        self.pd_cooldown_ticks = 30
                        self.shots_fired += 1
                        self.intercepts += 1
                        nearest["active"] = False
                        self.last_status = "pd_intercept"
                        events.append({"reason": "pd_intercept", "salvo_id": nearest["id"]})

        # Evade incoming threat using bounded RCS jink
        if self.policy == "EVADE_INCOMING":
            incoming = [s for s in salvor_list if s.get("active", True)]
            if incoming:
                nearest = min(incoming, key=lambda s: norm(sub(s["position_m"], motion.position)))
                rel = sub(nearest["position_m"], motion.position)
                if norm(rel) <= 1400.0:
                    # Lateral jink perpendicular to incoming vector
                    r_hat = normalize(rel, fallback=(1.0, 0.0, 0.0))
                    perp = (-r_hat[1], r_hat[0], 0.25)
                    evade_rcs = bounded(rotate_inv(motion.q, scale(normalize(perp), 1.0)))
                    self.last_status = "evading_threat"

        # Authorized offensive burst requires strict forward hull boresight alignment (0 deg gimbal).
        if self.policy == "ENGAGE_AUTHORIZED" and self.target_id:
            track = tracks.get(self.target_id)
            if not track or track.get("lost"):
                self.last_status = "no_sensor_lock"
            elif track.get("lock_quality") != "LOCKED":
                self.last_status = "coarse_lock_hold"
            elif not bore_aligned:
                self.last_status = "off_boresight_align_nose"
            elif self.engage_cooldown_ticks == 0:
                d = track["range_m"] or 99999.0
                if d <= engage_range_m:
                    if systems.railgun_ammo <= 0:
                        self.last_status = "out_of_ammo"
                    elif systems.pd_capacitor_mj < 2.5:
                        self.last_status = "capacitor_low"
                    else:
                        target_hits.append({"action": "fire_forward", "target_id": self.target_id, "damage": 0.65})
                        self.last_status = "salvo_launched"

        return evade_rcs, events, target_hits

    def snapshot_dict(self):
        return {
            "policy": self.policy,
            "policy_target": self.target_id,
            "policy_authorizer": self.authorizer,
            "policy_seat": self.authorizer_seat,
            "policy_status": self.last_status,
            "policy_shots": self.shots_fired,
            "policy_intercepts": self.intercepts,
        }
