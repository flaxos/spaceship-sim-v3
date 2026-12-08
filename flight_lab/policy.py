"""Deterministic Command Policy engine for Ops/Command authorization and defense."""
from .motion import ZERO, bounded, norm, normalize, rotate_inv, scale, sub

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

    def step(self, dt, motion, systems, sensors, tracks, salvor_list, countermeasures=()):
        """Evaluate active policy & countermeasure spoofs -> (evade_rcs_body, events, target_damage_dealt)."""
        evade_rcs = ZERO
        events = []
        target_hits = []

        if self.pd_cooldown_ticks > 0:
            self.pd_cooldown_ticks -= 1
        if self.engage_cooldown_ticks > 0:
            self.engage_cooldown_ticks -= 1

        # Countermeasure decoys spoof incoming salvos within capture radius
        for cm in countermeasures:
            if not cm.get("active", True):
                continue
            for s in salvor_list:
                if s.get("active", True) and norm(sub(s["position_m"], cm["position_m"])) <= 350.0:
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

        # Point defense against incoming hostile salvos when policy permits
        if self.policy in ("DEFEND_POINT", "ENGAGE_AUTHORIZED"):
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

        # Authorized offensive burst when target track locked & capacitor ready
        if self.policy == "ENGAGE_AUTHORIZED" and self.target_id:
            track = tracks.get(self.target_id)
            if not track or track.get("lost"):
                self.last_status = "no_sensor_lock"
            elif track.get("lock_quality") != "LOCKED":
                self.last_status = "coarse_lock_hold"
            elif self.engage_cooldown_ticks == 0:
                d = track["range_m"] or 99999.0
                if d <= 2600.0:
                    if systems.pd_ammo <= 0:
                        self.last_status = "out_of_ammo"
                    elif systems.pd_capacitor_mj < 3.5:
                        self.last_status = "capacitor_low"
                    else:
                        systems.pd_ammo -= 1
                        systems.pd_capacitor_mj -= 3.5
                        self.engage_cooldown_ticks = 45
                        self.shots_fired += 1
                        target_hits.append({"target_id": self.target_id, "damage": 0.65})
                        self.last_status = "salvo_launched"
                        events.append({"reason": "salvo_launched", "target_id": self.target_id})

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
