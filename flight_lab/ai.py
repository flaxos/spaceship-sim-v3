"""Deterministic fixed-tick NPC tactical AI controllers (zero LLM/randomness dependencies)."""
import math

from .motion import ZERO, add, clamp, dot, norm, normalize, scale, sub

VALID_AI_PROFILES = frozenset({"raider_expanse", "escort_friendly"})


def _subsystem_scale(subs):
    if subs is None:
        return 1.0, 1.0, 1.0
    if subs.mission_kill():
        return 0.0, 0.0, 0.0

    def _fac(node_name, degraded=0.5):
        st = subs.node(node_name).status
        return 1.0 if st == "NOMINAL" else (degraded if st == "DEGRADED" else 0.0)

    reactor = _fac("reactor", 0.6)
    drive = 0.5 * (_fac("drive_a", 0.5) + _fac("drive_b", 0.5))
    rcs = _fac("rcs_quad", 0.45)
    pd = 1.0 if subs.node("pd_turret").status != "DESTROYED" else 0.0
    return reactor * drive, rcs, pd


def _clamp_vec(vec, max_mag):
    m = norm(vec)
    if m <= max_mag or m <= 1e-9:
        return vec
    return scale(vec, max_mag / m)


def _threat_projectiles(contact_pos, contact_vel, contact_id, projectiles):
    closest = None
    best_t = 999.0
    for p in projectiles:
        if not p.get("active", True) or p.get("owner_ship") == contact_id:
            continue
        p_pos = tuple(p["position_m"])
        p_vel = tuple(p["velocity_mps"])
        rel_p = sub(contact_pos, p_pos)
        rel_v = sub(p_vel, contact_vel)
        v2 = dot(rel_v, rel_v)
        if v2 < 1.0:
            continue
        t_cpa = dot(rel_p, rel_v) / v2
        if 0.0 <= t_cpa <= 0.85:
            miss = norm(sub(rel_p, scale(rel_v, t_cpa)))
            if miss <= 145.0 and t_cpa < best_t:
                best_t = t_cpa
                closest = (rel_v, miss, t_cpa)
    return closest


def step_npc_contact(contact, ships, contacts, projectiles, gravity_sources, dt, tick):
    """Compute deterministic (accel_world, forward_world, deploy_cm, pd_salvo_id) for an AI contact."""
    profile = contact.get("ai_profile")
    if profile not in VALID_AI_PROFILES:
        return ZERO, None, False, None

    subs = contact.get("subsystems")
    drive_frac, rcs_frac, pd_frac = _subsystem_scale(subs)
    pos = tuple(contact["position_m"])
    vel = tuple(contact["velocity_mps"])
    max_accel = float(contact.get("ai_max_accel", 6.0))
    living_ships = [s for s in ships if not s.subsystems.mission_kill()]

    if profile == "raider_expanse":
        if subs and subs.mission_kill():
            return ZERO, contact.get("forward_world"), False, None
        if not living_ships:
            return ZERO, contact.get("forward_world"), False, None
        target = min(living_ships, key=lambda s: norm(sub(s.motion.position, pos)))
        r = sub(target.motion.position, pos)
        dist = max(1.0, norm(r))
        r_hat = scale(r, 1.0 / dist)
        fwd = list(r_hat) if rcs_frac > 0.0 else contact.get("forward_world")

        deploy_cm = False
        threat = _threat_projectiles(pos, vel, contact["id"], projectiles)
        if threat is not None:
            rel_v, _, _ = threat
            if contact.get("ai_cm_cooldown", 0) == 0 and contact.get("cm_ammo", 0) > 0:
                deploy_cm = True
            if rcs_frac > 0.0:
                rv_hat = normalize(rel_v, fallback=r_hat)
                sign = -1.0 if (tick // 90) % 2 else 1.0
                jink_dir = normalize((-rv_hat[1] * sign, rv_hat[0] * sign, 0.28), fallback=(0.0, 1.0, 0.0))
                evade_acc = scale(jink_dir, min(max_accel * max(0.35, drive_frac) + 2.0 * rcs_frac, 5.5))
                return evade_acc, fwd, deploy_cm, None

        if drive_frac <= 0.0:
            return ZERO, fwd, deploy_cm, None

        standoff = float(contact.get("standoff_m", 1800.0))
        tangent = normalize((-r_hat[1], r_hat[0], 0.12), fallback=(0.0, 1.0, 0.0))
        if dist > standoff + 250.0:
            radial_spd = clamp((dist - standoff) * 0.035, 10.0, 120.0)
            v_des = add(target.motion.velocity, add(scale(r_hat, radial_spd), scale(tangent, 25.0)))
        else:
            radial_corr = clamp((dist - standoff) * 0.05, -35.0, 35.0)
            v_des = add(target.motion.velocity, add(scale(r_hat, radial_corr), scale(tangent, 60.0)))
        dv_err = sub(v_des, vel)
        accel = _clamp_vec(scale(dv_err, 0.25), max_accel * drive_frac)
        return accel, fwd, deploy_cm, None

    # profile == "escort_friendly"
    if subs and subs.mission_kill():
        return ZERO, contact.get("forward_world"), False, None

    pd_salvo_id = None
    if pd_frac > 0.0 and contact.get("pd_ammo", 0) > 0 and contact.get("ai_pd_cooldown", 0) == 0:
        best_s = None
        best_d = 950.0
        for ship in living_ships:
            for s in ship.salvos:
                if s.get("active", True):
                    sd = norm(sub(tuple(s["position_m"]), pos))
                    if sd <= best_d:
                        best_d = sd
                        best_s = s
        if best_s is not None:
            pd_salvo_id = best_s["id"]

    escort_id = contact.get("escort_target_id")
    anchor_pos, anchor_vel = None, ZERO
    if escort_id:
        for s in living_ships:
            if s.ship_id == escort_id:
                anchor_pos, anchor_vel = s.motion.position, s.motion.velocity
                break
        if anchor_pos is None:
            for other in contacts:
                if other["id"] == escort_id:
                    anchor_pos, anchor_vel = tuple(other["position_m"]), tuple(other["velocity_mps"])
                    break
    if anchor_pos is None and living_ships:
        anchor_pos, anchor_vel = living_ships[0].motion.position, living_ships[0].motion.velocity

    fwd = contact.get("forward_world")
    if anchor_pos is None or drive_frac <= 0.0:
        return ZERO, fwd, False, pd_salvo_id

    form_pos = add(anchor_pos, (-220.0, 180.0, 0.0))
    err_p = sub(form_pos, pos)
    err_v = sub(anchor_vel, vel)
    des_acc = add(scale(err_p, 0.03), scale(err_v, 0.35))
    accel = _clamp_vec(des_acc, max_accel * drive_frac)
    if rcs_frac > 0.0:
        fwd_vec = normalize(sub(anchor_pos, pos), fallback=normalize(vel, fallback=(1.0, 0.0, 0.0)))
        fwd = list(fwd_vec)
    return accel, fwd, False, pd_salvo_id
