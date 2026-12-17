"""Authoritative kinematic navigation guidance, flip-and-burn envelope & CPA threats (ADR-050).

Pure read-only projections derived from live rigid-body, propulsion, thermal, and
Fog-of-War scoped sensor track state. Never mutates simulation state.
"""
from __future__ import annotations

import math

from .motion import ZERO, add, clamp, dot, norm, normalize, rotate, scale, sub

MAX_SLEW_RATE_RAD_S = math.pi / 6.0  # Matches assist.MAX_RATE_RAD_S (30 deg/s)
RETRO_LOCK_TOL_DEG = 3.0
FLYING_AFT_MIN_DEG = 115.0
FLYING_AFT_MIN_SPEED_MPS = 1.5
CPA_TRACK_KINDS = frozenset({"ship", "hostile", "station", "berth", "salvage"})


def compute_flip_time_s(angle_deg: float, motion, systems) -> float:
    """Estimate realistic RCS rotational slew duration (seconds) for an attitude change."""
    if angle_deg <= RETRO_LOCK_TOL_DEG:
        return 0.0
    rad = math.radians(clamp(float(angle_deg), 0.0, 180.0))
    if getattr(systems, "physics_model", "kinematic") == "expanse_v1":
        inertia = getattr(motion, "inertia_diag", (1800.0, 2600.0, 2600.0))
        i_axis = max(1.0, float(inertia[1]), float(inertia[2]))
        rcs_torque = max(1.0, float(getattr(systems, "rcs_torque_nm", 2200.0)))
        alpha = max(0.05, rcs_torque / i_axis)
        ramp_angle = (MAX_SLEW_RATE_RAD_S * MAX_SLEW_RATE_RAD_S) / alpha
        if rad <= ramp_angle:
            t_min = 2.0 * math.sqrt(rad / alpha)
        else:
            t_ramp = MAX_SLEW_RATE_RAD_S / alpha
            t_min = 2.0 * t_ramp + (rad - ramp_angle) / MAX_SLEW_RATE_RAD_S
        return round(t_min * 1.15, 1)
    return round((rad / MAX_SLEW_RATE_RAD_S) * 1.05, 1)


def compute_cpa_threats(
    ship_pos,
    ship_vel,
    tracks: dict,
    *,
    max_horizon_s: float = 300.0,
    max_items: int = 3,
) -> list[dict]:
    """Compute Closest Point of Approach (CPA) threats strictly from Fog-of-War scoped tracks."""
    candidates: list[dict] = []
    if not isinstance(tracks, dict):
        return candidates

    for tid, tr in tracks.items():
        if not isinstance(tr, dict):
            continue
        if tr.get("lost", False) or tr.get("bearing_only", False):
            continue
        if str(tr.get("kind", "")) not in CPA_TRACK_KINDS:
            continue
        raw_p = tr.get("position_m")
        raw_v = tr.get("velocity_mps")
        if not (isinstance(raw_p, (list, tuple)) and len(raw_p) == 3):
            continue
        if not (isinstance(raw_v, (list, tuple)) and len(raw_v) == 3):
            continue
        tp = (float(raw_p[0]), float(raw_p[1]), float(raw_p[2]))
        tv = (float(raw_v[0]), float(raw_v[1]), float(raw_v[2]))

        rp = sub(tp, ship_pos)
        rv = sub(tv, ship_vel)
        range_m = norm(rp)
        v2 = dot(rv, rv)
        rel_speed = math.sqrt(v2)
        closing_mps = -dot(rp, rv) / max(1.0, range_m)
        if not ((v2 > 0.04 and closing_mps > 0.25) or (range_m <= 150.0 and rel_speed > 0.5)):
            continue

        t_cpa = clamp(-dot(rp, rv) / max(1e-6, v2), 0.0, max_horizon_s) if v2 > 1e-6 else 0.0
        cpa_vec = add(rp, scale(rv, t_cpa))
        cpa_m = norm(cpa_vec)
        cpa_pos = add(ship_pos, scale(ship_vel, t_cpa))
        if cpa_m <= 150.0 and t_cpa <= 60.0:
            risk = "CRITICAL"
        elif cpa_m <= 400.0 and t_cpa <= 120.0:
            risk = "CAUTION"
        else:
            risk = "LOW"

        entry = {
            "id": str(tid),
            "cpa_m": round(cpa_m, 1),
            "t_cpa_s": round(t_cpa, 1),
            "closing_mps": round(closing_mps, 1),
            "range_m": round(range_m, 1),
            "rel_alt_m": round(tp[2] - float(ship_pos[2]), 1),
            "risk": risk,
            "hostile": bool(tr.get("hostile", False)),
        }
        if risk == "CRITICAL":
            entry["cpa_pos_m"] = [round(cpa_pos[0], 1), round(cpa_pos[1], 1), round(cpa_pos[2], 1)]
        candidates.append(entry)

    rank = {"CRITICAL": 0, "CAUTION": 1, "LOW": 2}
    candidates.sort(key=lambda item: (rank[item["risk"]], item["cpa_m"], item["t_cpa_s"], item["id"]))
    priority = [c for c in candidates if c["risk"] in ("CRITICAL", "CAUTION")]
    return priority[:max_items]


def compute_nav_guidance(
    motion,
    systems,
    t_pos,
    t_vel,
    tracks: dict,
    *,
    delivered: float = 0.0,
    docked: bool = False,
    dt: float = 1.0 / 60.0,
    target_id: str | None = None,
) -> dict:
    """Compute authoritative braking envelope, tail-first attitude state, and CPA threats."""
    ship_pos = tuple(float(x) for x in motion.position)
    ship_vel = tuple(float(x) for x in motion.velocity)
    tgt_pos = tuple(float(x) for x in (t_pos or ZERO))
    tgt_vel = tuple(float(x) for x in (t_vel or ZERO))

    r_vec = sub(tgt_pos, ship_pos)
    range_m = norm(r_vec)
    r_hat = normalize(r_vec, fallback=(1.0, 0.0, 0.0))
    v_rel = sub(ship_vel, tgt_vel)
    rel_speed = norm(v_rel)
    closing_mps = dot(v_rel, r_hat)

    # Prefer target-relative velocity when moving meaningfully relative to primary target,
    # falling back to inertial ship velocity so free-space flips remain accurate.
    if rel_speed >= 0.5:
        v_ref = v_rel
        v_ref_speed = rel_speed
    else:
        v_ref = ship_vel
        v_ref_speed = norm(ship_vel)

    nose_fwd = normalize(rotate(motion.q, (1.0, 0.0, 0.0)), fallback=(1.0, 0.0, 0.0))
    if v_ref_speed >= 0.5:
        v_hat = scale(v_ref, 1.0 / v_ref_speed)
        cos_pro = clamp(dot(nose_fwd, v_hat), -1.0, 1.0)
        prograde_err_deg = math.degrees(math.acos(cos_pro))
        retro_err_deg = 180.0 - prograde_err_deg
        flying_aft = (v_ref_speed >= FLYING_AFT_MIN_SPEED_MPS) and (prograde_err_deg >= FLYING_AFT_MIN_DEG)
        retro_locked = (v_ref_speed >= FLYING_AFT_MIN_SPEED_MPS) and (retro_err_deg <= RETRO_LOCK_TOL_DEG)
    else:
        v_hat = nose_fwd
        prograde_err_deg = 0.0
        retro_err_deg = 180.0
        flying_aft = False
        retro_locked = False

    a_max = float(systems.max_acceleration(dt))
    brake_capable = a_max > 1e-4
    t_flip_s = compute_flip_time_s(retro_err_deg, motion, systems) if v_ref_speed >= 0.5 else 0.0
    v_brake = closing_mps if closing_mps > 0.5 else v_ref_speed
    deliv = clamp(float(delivered), 0.0, 1.0)

    if brake_capable:
        d_brake_burn_m = (v_brake * v_brake) / (2.0 * a_max)
        d_flip_lead_m = max(0.0, closing_mps) * t_flip_s
        d_stop_m = d_brake_burn_m + d_flip_lead_m
        t_stop_s = (v_brake / a_max) + t_flip_s
        if flying_aft and deliv >= 0.02:
            cos_ret = max(0.0, math.cos(math.radians(retro_err_deg)))
            decel_live = a_max * deliv * cos_ret
            t_stop_live_s = (v_brake / decel_live) if decel_live > 0.05 else t_stop_s
        else:
            decel_live = 0.0
            t_stop_live_s = t_stop_s
        brake_margin_m = range_m - d_stop_m
        t_to_flip_s = max(0.0, brake_margin_m / closing_mps) if (closing_mps > 1.0 and not docked) else None
        if closing_mps > 1.0 and not docked:
            avail_dist = max(1.0, range_m - 25.0 - d_flip_lead_m)
            v_eff = v_ref_speed if (v_ref_speed > v_brake + 1.5) else v_brake
            recommended_brake_throttle = clamp((v_eff * v_eff) / (2.0 * a_max * avail_dist), 0.0, 1.0)
        else:
            recommended_brake_throttle = 0.0
        stop_pt = add(ship_pos, scale(v_hat, d_stop_m)) if v_ref_speed >= 0.5 else ship_pos
        stop_point_m = [round(stop_pt[0], 1), round(stop_pt[1], 1), round(stop_pt[2], 1)]
    else:
        d_brake_burn_m = None
        d_flip_lead_m = None
        d_stop_m = None
        t_stop_s = None
        t_stop_live_s = None
        decel_live = 0.0
        brake_margin_m = None
        t_to_flip_s = None
        recommended_brake_throttle = 0.0
        stop_point_m = None

    if docked:
        brake_state = "DOCKED"
    elif not brake_capable and v_ref_speed >= 1.0:
        brake_state = "NO_BRAKE"
    elif v_ref_speed < 0.5:
        brake_state = "STATIONARY"
    elif flying_aft and v_ref_speed <= 2.0 and deliv >= 0.02:
        brake_state = "CUT_READY"
    elif flying_aft and deliv >= 0.05:
        brake_state = "BRAKING"
    elif closing_mps > 1.0 and brake_margin_m is not None and brake_margin_m < 0.0:
        brake_state = "OVERSHOOT"
    elif (
        closing_mps > 1.0
        and brake_margin_m is not None
        and d_stop_m is not None
        and brake_margin_m <= max(40.0, d_stop_m * 0.18)
    ):
        brake_state = "BURN_NOW" if retro_locked else "FLIP_NOW"
    elif closing_mps <= 0.5 and not flying_aft:
        brake_state = "OPENING"
    else:
        brake_state = "COAST"

    cpa_threats = compute_cpa_threats(ship_pos, ship_vel, tracks, max_items=2)

    if brake_state in ("STATIONARY", "DOCKED") and not cpa_threats:
        return {
            "brake_state": brake_state,
            "brake_capable": brake_capable,
            "a_max_mps2": round(a_max, 3),
        }

    out = {
        "prograde_err_deg": round(prograde_err_deg, 1),
        "retro_err_deg": round(retro_err_deg, 1),
        "flying_aft": flying_aft,
        "retro_locked": retro_locked,
        "brake_capable": brake_capable,
        "a_max_mps2": round(a_max, 3),
        "t_flip_s": round(t_flip_s, 1),
        "d_stop_m": round(d_stop_m, 1) if d_stop_m is not None else None,
        "brake_margin_m": round(brake_margin_m, 1) if brake_margin_m is not None else None,
        "brake_state": brake_state,
    }
    if d_brake_burn_m is not None and d_stop_m is not None and d_stop_m > 0.0:
        out["d_brake_burn_m"] = round(d_brake_burn_m, 1)
        out["d_flip_lead_m"] = round(d_flip_lead_m, 1)
    if t_stop_s is not None and t_stop_s > 0.0:
        out["t_stop_s"] = round(t_stop_s, 1)
    if decel_live > 0.0 and t_stop_live_s is not None:
        out["decel_live_mps2"] = round(decel_live, 2)
        out["t_stop_live_s"] = round(t_stop_live_s, 1)
    if t_to_flip_s is not None:
        out["t_to_flip_s"] = round(t_to_flip_s, 1)
    if recommended_brake_throttle > 0.0:
        out["recommended_brake_throttle"] = round(recommended_brake_throttle, 2)
    if stop_point_m is not None and v_ref_speed >= 0.5:
        out["stop_point_m"] = stop_point_m
    if t_pos is not None and not docked and range_m <= 70.0 and v_ref_speed <= 2.2:
        out["rcs_finish"] = True
    if cpa_threats:
        out["cpa_threats"] = cpa_threats
    return out
