"""Deterministic fixed-tick NPC tactical AI controllers (zero LLM/randomness dependencies)."""
import math

from .gravity import segment_occluded_by_gravity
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


def _threat_objects(contact_pos, contact_vel, contact_id, projectiles, outbound_salvos=()):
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
    for s in outbound_salvos:
        if not s.get("active", True) or s.get("target_id") != contact_id:
            continue
        s_pos = tuple(s["position_m"])
        s_vel = tuple(s["velocity_mps"])
        rel_p = sub(contact_pos, s_pos)
        if norm(rel_p) <= 1500.0:
            rel_v = sub(s_vel, contact_vel)
            t_est = norm(rel_p) / max(30.0, norm(rel_v))
            if t_est < best_t:
                best_t = t_est
                closest = (rel_v if norm(rel_v) > 1.0 else rel_p, 0.0, t_est)
    return closest


def step_npc_contact(contact, ships, contacts, projectiles, gravity_sources, dt, tick, *, outbound_salvos=(), ai_tuning=None):
    """Compute deterministic (accel_world, forward_world, deploy_cm, pd_salvo_id) for an AI contact."""
    profile = contact.get("ai_profile")
    if profile not in VALID_AI_PROFILES:
        return ZERO, None, False, None

    prof_cfg = (ai_tuning.get(profile) or {}) if isinstance(ai_tuning, dict) else {}

    subs = contact.get("subsystems")
    drive_frac, rcs_frac, pd_frac = _subsystem_scale(subs)
    pos = tuple(contact["position_m"])
    vel = tuple(contact["velocity_mps"])
    max_accel = float(contact.get("ai_max_accel", 6.0))
    living_ships = [s for s in ships if not s.subsystems.mission_kill()]

    if profile == "raider_expanse":
        if subs and subs.mission_kill():
            return ZERO, contact.get("forward_world"), False, None
        visible_targets = [
            s for s in living_ships
            if not gravity_sources or segment_occluded_by_gravity(pos, s.motion.position, gravity_sources) is None
        ]

        deploy_cm = False
        pd_salvo_id = None
        raider_pd_m = float(prof_cfg.get("pd_intercept_range_m", 900.0))
        if pd_frac > 0.0 and contact.get("pd_ammo", 0) > 0 and contact.get("ai_pd_cooldown", 0) == 0:
            close_torps = [
                s for s in outbound_salvos
                if s.get("active", True) and s.get("target_id") == contact["id"]
                and norm(sub(tuple(s["position_m"]), pos)) <= raider_pd_m
            ]
            if close_torps:
                best_torp = min(close_torps, key=lambda s: norm(sub(tuple(s["position_m"]), pos)))
                pd_salvo_id = best_torp["id"]

        threat = _threat_objects(pos, vel, contact["id"], projectiles, outbound_salvos)
        if threat is not None:
            rel_v, _, _ = threat
            if contact.get("ai_cm_cooldown", 0) == 0 and contact.get("cm_ammo", 0) > 0:
                deploy_cm = True
            if rcs_frac > 0.0:
                fallback_v = visible_targets[0].motion.position if visible_targets else add(pos, (1.0, 0.0, 0.0))
                r_fb = normalize(sub(fallback_v, pos), fallback=(1.0, 0.0, 0.0))
                fwd_ev = list(r_fb) if visible_targets else contact.get("forward_world")
                rv_hat = normalize(rel_v, fallback=r_fb)
                jink_period = max(15, int(prof_cfg.get("jink_period_ticks", 90)))
                max_evade = float(prof_cfg.get("max_evade_accel_mps2", 5.5))
                sign = -1.0 if (tick // jink_period) % 2 else 1.0
                jink_dir = normalize((-rv_hat[1] * sign, rv_hat[0] * sign, 0.28), fallback=(0.0, 1.0, 0.0))
                evade_acc = scale(jink_dir, min(max_accel * max(0.35, drive_frac) + 2.0 * rcs_frac, max_evade))
                return evade_acc, fwd_ev, deploy_cm, pd_salvo_id

        if not visible_targets:
            return ZERO, contact.get("forward_world"), deploy_cm, pd_salvo_id

        target = min(visible_targets, key=lambda s: norm(sub(s.motion.position, pos)))
        r = sub(target.motion.position, pos)
        dist = max(1.0, norm(r))
        r_hat = scale(r, 1.0 / dist)
        fwd = list(r_hat) if rcs_frac > 0.0 else contact.get("forward_world")

        if drive_frac <= 0.0:
            return ZERO, fwd, deploy_cm, pd_salvo_id

        default_standoff = float(prof_cfg.get("standoff_m", 1800.0))
        standoff = float(contact.get("standoff_m", default_standoff))
        tangent = normalize((-r_hat[1], r_hat[0], 0.12), fallback=(0.0, 1.0, 0.0))
        if dist > standoff + 250.0:
            radial_spd = clamp((dist - standoff) * 0.035, 10.0, 120.0)
            v_des = add(target.motion.velocity, add(scale(r_hat, radial_spd), scale(tangent, 25.0)))
        else:
            radial_corr = clamp((dist - standoff) * 0.05, -35.0, 35.0)
            v_des = add(target.motion.velocity, add(scale(r_hat, radial_corr), scale(tangent, 60.0)))
        dv_err = sub(v_des, vel)
        accel = _clamp_vec(scale(dv_err, 0.25), max_accel * drive_frac)
        return accel, fwd, deploy_cm, pd_salvo_id

    # profile == "escort_friendly"
    if subs and subs.mission_kill():
        return ZERO, contact.get("forward_world"), False, None

    pd_salvo_id = None
    if pd_frac > 0.0 and contact.get("pd_ammo", 0) > 0 and contact.get("ai_pd_cooldown", 0) == 0:
        best_s = None
        best_d = float(prof_cfg.get("pd_intercept_range_m", 950.0))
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

    raw_form = prof_cfg.get("formation_offset_m")
    if isinstance(raw_form, (list, tuple)) and len(raw_form) == 3:
        form_offset = (float(raw_form[0]), float(raw_form[1]), float(raw_form[2]))
    else:
        form_offset = (-220.0, 180.0, 0.0)
    form_pos = add(anchor_pos, form_offset)
    err_p = sub(form_pos, pos)
    err_v = sub(anchor_vel, vel)
    des_acc = add(scale(err_p, 0.03), scale(err_v, 0.35))
    accel = _clamp_vec(des_acc, max_accel * drive_frac)
    if rcs_frac > 0.0:
        fwd_vec = normalize(sub(anchor_pos, pos), fallback=normalize(vel, fallback=(1.0, 0.0, 0.0)))
        fwd = list(fwd_vec)
    return accel, fwd, False, pd_salvo_id
