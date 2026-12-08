"""Deterministic fixed-step flight-assist controller behind pilot authority."""
import math

from .gravity import dominant_source, gravity_accel
from .motion import (
    ZERO,
    add,
    attitude_rate_cmd,
    attitude_torque_cmd,
    bounded,
    clamp,
    cross,
    dot,
    norm,
    normalize,
    rotate,
    rotate_inv,
    scale,
    sub,
)
from .policy import RAILGUN_SLUG_SPEED_MPS, ballistic_lead_position

ASSIST_MODES = frozenset({
    "MANUAL",
    "HOLD_ATTITUDE",
    "KILL_VELOCITY",
    "GOTO_TARGET",
    "DOCK_ALIGN",
    "FLIP_RETROGRADE",
    "ALIGN_TARGET",
    "ORBIT_HOLD",
})
MAX_RATE_RAD_S = math.pi / 6.0


def _gravity_hover_cmd(motion, systems, dt, desired_v, v_rel, g_rel, align_dir):
    """Vector main drive against static planetoid gravity when RCS hover authority is exceeded."""
    a_max_h = max(0.01, systems.max_acceleration(dt))
    a_des = sub(scale(sub(desired_v, v_rel), 1.5), g_rel)
    h_dir = normalize(a_des, fallback=align_dir)
    h_rate, h_err = _rot_cmd(motion, systems, h_dir)
    h_thr = clamp(norm(a_des) / a_max_h, 0.08, 1.0) if h_err < 0.2 else 0.0
    return h_thr, ZERO, h_rate


def _rot_cmd(motion, systems, fwd_world, up_world=None, target_omega_world=None):
    if getattr(systems, "physics_model", "kinematic") == "expanse_v1":
        return attitude_torque_cmd(
            motion.q, motion.omega_body, fwd_world,
            motion.inertia_diag, systems.rcs_torque_nm, MAX_RATE_RAD_S,
            target_up_world=up_world, target_omega_world=target_omega_world,
        )
    return attitude_rate_cmd(
        motion.q, fwd_world, MAX_RATE_RAD_S,
        target_up_world=up_world, target_omega_world=target_omega_world,
    )


class FlightAssist:
    def __init__(self):
        self.reset()

    def reset(self):
        self.mode = "MANUAL"
        self.phase = "IDLE"
        self.plan_id = 0
        self.target_id = None
        self.eta_s = None
        self.est_fuel_kg = 0.0
        self.fault_reason = ""
        self.max_ticks = 0
        self.active_ticks = 0

    def engage(self, mode, target_id=None, max_ticks=24_000):
        upper = str(mode).upper()
        if upper not in ASSIST_MODES:
            raise ValueError(f"unknown assist mode {mode}")
        if upper == "MANUAL":
            self.abort("manual_request")
            return
        self.plan_id += 1
        self.mode = upper
        self.phase = "ALIGN"
        self.target_id = target_id
        self.eta_s = None
        self.est_fuel_kg = 0.0
        self.fault_reason = ""
        self.max_ticks = max_ticks
        self.active_ticks = 0

    def abort(self, reason="manual_takeover"):
        if self.mode != "MANUAL":
            self.mode = "MANUAL"
            self.phase = "IDLE"
            self.eta_s = None
            self.fault_reason = reason
            return True
        return False

    def fault(self, reason):
        self.mode = "MANUAL"
        self.phase = "FAULTED"
        self.eta_s = None
        self.fault_reason = reason

    def compute(self, dt, motion, systems, target_state, *, arrival_radius=25.0, arrival_speed=0.5, gravity_sources=()):
        """Return (throttle, translation, rate, event_reason_or_none)."""
        if self.mode == "MANUAL":
            return 0.0, ZERO, ZERO, None

        self.active_ticks += 1
        if self.max_ticks and self.active_ticks > self.max_ticks:
            self.fault("timeout")
            return 0.0, ZERO, ZERO, "timeout"

        if self.mode == "ORBIT_HOLD":
            return self._compute_orbit_hold(dt, motion, systems, gravity_sources)

        if self.target_id and target_state is None and self.mode in ("GOTO_TARGET", "DOCK_ALIGN", "ALIGN_TARGET"):
            self.fault("target_lost")
            return 0.0, ZERO, ZERO, "target_lost"

        if target_state is None and self.mode in ("GOTO_TARGET", "DOCK_ALIGN", "ALIGN_TARGET"):
            self.fault("target_lost")
            return 0.0, ZERO, ZERO, "target_lost"

        if target_state is not None and target_state.get("lost", False) and self.mode in ("GOTO_TARGET", "DOCK_ALIGN", "ALIGN_TARGET"):
            self.fault("target_lost")
            return 0.0, ZERO, ZERO, "target_lost"

        drive_avail, rcs_avail, _ = systems.available_limits(dt)
        t_pos = target_state["position_m"] if target_state else motion.position
        t_vel = target_state["velocity_mps"] if target_state else ZERO
        r = sub(t_pos, motion.position)
        d = norm(r)
        r_hat = normalize(r, fallback=(1.0, 0.0, 0.0))
        v_rel = sub(motion.velocity, t_vel)
        speed = norm(v_rel)
        v_along = dot(v_rel, r_hat)
        v_lat = sub(v_rel, scale(r_hat, v_along))

        if self.mode == "HOLD_ATTITUDE":
            self.phase = "HOLD"
            rate, err = _rot_cmd(motion, systems, r_hat if d > 1.0 else rotate(motion.q, (1.0, 0.0, 0.0)))
            if err < 0.02 and norm(motion.omega_body) < 0.02:
                rate = ZERO
            self.eta_s = 0.0
            self.est_fuel_kg = 0.0
            return 0.0, ZERO, rate, None

        if self.mode == "FLIP_RETROGRADE":
            if speed <= 0.25:
                fwd = rotate(motion.q, (1.0, 0.0, 0.0))
                rate, _ = _rot_cmd(motion, systems, fwd)
                if norm(motion.omega_body) < 0.02:
                    rate = ZERO
                self.phase = "HOLD"
                self.eta_s = 0.0
                self.est_fuel_kg = 0.0
                return 0.0, ZERO, rate, None
            retro_dir = scale(normalize(v_rel), -1.0)
            rate, err = _rot_cmd(motion, systems, retro_dir)
            settled = err <= 0.08 and norm(motion.omega_body) <= 0.04
            self.phase = "HOLD" if settled else "FLIP"
            if err < 0.02 and norm(motion.omega_body) < 0.02:
                rate = ZERO
            self.eta_s = max(0.0, err / max(0.1, MAX_RATE_RAD_S))
            self.est_fuel_kg = 0.0
            return 0.0, ZERO, rate, None

        if self.mode == "ALIGN_TARGET":
            aim_pos = ballistic_lead_position(
                motion.position, motion.velocity, t_pos, t_vel, RAILGUN_SLUG_SPEED_MPS,
                gravity_sources=gravity_sources,
            )
            aim_rel = sub(aim_pos, motion.position)
            r_lead = normalize(aim_rel, fallback=r_hat)
            r_sq = dot(aim_rel, aim_rel)
            omega_los = scale(cross(aim_rel, sub(t_vel, motion.velocity)), 1.0 / max(1.0, r_sq)) if r_sq > 1.0 else ZERO
            rate, err = _rot_cmd(motion, systems, r_lead, target_omega_world=omega_los)
            omega_err = norm(sub(motion.omega_body, rotate_inv(motion.q, omega_los)))
            settled = err <= 0.045 and omega_err <= 0.04
            self.phase = "BORE_LOCK" if settled else "ALIGN"
            if err < 0.015 and omega_err < 0.02 and norm(omega_los) < 0.005:
                rate = ZERO
            self.eta_s = max(0.0, err / max(0.1, MAX_RATE_RAD_S))
            self.est_fuel_kg = 0.0
            return 0.0, ZERO, rate, None

        g_vec = gravity_accel(motion.position, gravity_sources) if gravity_sources else ZERO

        if self.mode == "KILL_VELOCITY":
            if speed <= 0.04 and norm(g_vec) < 0.02:
                self.phase = "HOLD"
                self.eta_s = 0.0
                self.est_fuel_kg = 0.0
                return 0.0, ZERO, ZERO, None
            if speed <= 1.25 and rcs_avail > 0.0 and norm(g_vec) < 0.15:
                self.phase = "BRAKE"
                v_body = rotate_inv(motion.q, v_rel)
                rcs_cmd = bounded(scale(v_body, -2.5))
                a_rcs = max(0.01, (systems.rcs_max_n * rcs_avail) / systems.mass_kg)
                self.eta_s = speed / a_rcs
                self.est_fuel_kg = (speed * systems.mass_kg) / systems.rcs_ve
                return 0.0, rcs_cmd, ZERO, None
            if drive_avail <= 0.0:
                reason = "thermal_trip" if systems.thermal_trip else "power_unavailable" if systems.main_fuel_kg > 0 else "insufficient_fuel"
                self.fault(reason)
                return 0.0, ZERO, ZERO, reason
            if systems.remaining_dv_mps < speed - 0.5:
                self.fault("insufficient_fuel")
                return 0.0, ZERO, ZERO, "insufficient_fuel"
            a_des = sub(scale(v_rel, -1.0), g_vec) if g_vec != ZERO else scale(v_rel, -1.0)
            brake_dir = normalize(a_des, fallback=scale(normalize(v_rel), -1.0))
            rate, err = _rot_cmd(motion, systems, brake_dir)
            self.phase = "ALIGN" if err > 0.1 else "BRAKE"
            a_req_mag = norm(a_des) if g_vec != ZERO else speed / 2.0
            throttle = clamp(a_req_mag / max(0.1, systems.max_acceleration(dt)), 0.15, 1.0) if (err < 0.09 and (speed > 0.04 or norm(g_vec) > 0.05)) else 0.0
            self.eta_s = speed / max(0.05, systems.max_acceleration(dt))
            self.est_fuel_kg = (speed * systems.mass_kg) / systems.main_ve
            return throttle, ZERO, rate, None

        # GOTO_TARGET / DOCK_ALIGN (Hill differential gravity g_rel when target itself orbits)
        g_rel = g_vec
        if gravity_sources and g_vec != ZERO and target_state is not None:
            dom = dominant_source(motion.position, gravity_sources)
            if dom is not None:
                rt_mag = max(norm(sub(t_pos, dom.position_m)), dom.radius_m)
                v_circ_t = math.sqrt(dom.mu / rt_mag) if rt_mag <= dom.soi_radius_m else 0.0
                if v_circ_t > 0.0 and norm(t_vel) >= 0.45 * v_circ_t:
                    g_rel = sub(g_vec, gravity_accel(t_pos, gravity_sources))

        is_dock_berth = self.mode == "DOCK_ALIGN" and target_state is not None and target_state.get("forward_world") is not None
        if is_dock_berth:
            # Match contact epoch t_N already stepped by _step_environment before ship motion integration.
            r = sub(t_pos, add(motion.position, scale(motion.velocity, dt)))
            d = norm(r)
            r_hat = normalize(r, fallback=(1.0, 0.0, 0.0))
            v_along = dot(v_rel, r_hat)
            v_lat = sub(v_rel, scale(r_hat, v_along))
        eff_arrival_r = 3.2 if is_dock_berth else arrival_radius
        eff_arrival_spd = 0.28 if is_dock_berth else arrival_speed

        hold_target_ok = (d <= eff_arrival_r and speed < eff_arrival_spd)
        if is_dock_berth:
            b_fwd_chk = target_state["forward_world"]
            ship_next = add(motion.position, scale(motion.velocity, dt))
            ax_vec = sub(ship_next, t_pos)
            ax = dot(ax_vec, b_fwd_chk)
            lat_chk = norm(sub(ax_vec, scale(b_fwd_chk, ax)))
            hold_target_ok = (2.2 <= d <= 4.0 and lat_chk <= 0.45 and speed < eff_arrival_spd)

        g_rel_mag = norm(g_rel)
        rcs_a_max = (systems.rcs_max_n * rcs_avail) / max(1.0, systems.mass_kg)
        if hold_target_ok:
            self.phase = "HOLD"
            self.eta_s = 0.0
            self.est_fuel_kg = 0.0
            rate = ZERO
            if is_dock_berth:
                rate, _ = _rot_cmd(motion, systems, scale(target_state["forward_world"], -1.0), target_state.get("up_world"))
            if g_rel_mag > max(0.25, rcs_a_max * 0.8) and drive_avail > 0.0:
                h_thr, h_rcs, h_rate = _gravity_hover_cmd(motion, systems, dt, ZERO, v_rel, g_rel, r_hat)
                return h_thr, h_rcs, h_rate if not is_dock_berth else rate, None
            if (speed > 0.02 or g_rel_mag > 0.01) and rcs_avail > 0.0:
                a_hover = sub(scale(v_rel, -2.0), scale(g_rel, 0.25))
                return 0.0, bounded(rotate_inv(motion.q, a_hover)), rate, None
            return 0.0, ZERO, rate, None

        # Close-range precision RCS approach (also used by DOCK_ALIGN).
        close_threshold = 80.0 if is_dock_berth else (50.0 if self.mode == "DOCK_ALIGN" else 35.0)
        if (d <= close_threshold and speed <= 1.6) or (self.mode == "DOCK_ALIGN" and d <= 20.0 and speed <= 2.0) or (is_dock_berth and d <= 220.0 and speed <= 3.5 and rcs_avail > 0.0):
            if is_dock_berth:
                b_fwd = target_state["forward_world"]
                align_dir = scale(b_fwd, -1.0) if d <= close_threshold else r_hat
                up_dir = target_state.get("up_world") if d <= close_threshold else None
                rate, _ = _rot_cmd(motion, systems, align_dir, up_dir)
                funnel_dist = clamp(d * 0.45, 2.8, 14.0) if d > 7.0 else 2.8
                aim_pt = add(t_pos, scale(b_fwd, funnel_dist)) if d <= 160.0 else t_pos
                ship_next = add(motion.position, scale(motion.velocity, dt))
                r_aim = sub(aim_pt, ship_next)
                d_aim = norm(r_aim)
                aim_hat = scale(r_aim, 1.0 / d_aim) if d_aim > 1e-6 else r_hat
                max_close = 3.5 if d > 35.0 else 1.1
                desired_along = clamp(0.14 * max(0.0, d_aim), 0.0, max_close)
                desired_v = scale(aim_hat, desired_along)
            else:
                if self.mode == "DOCK_ALIGN" and target_state and "forward_world" in target_state:
                    align_dir = scale(target_state["forward_world"], -1.0)
                    up_dir = target_state.get("up_world")
                else:
                    align_dir = r_hat
                    up_dir = None
                desired_along = clamp(0.10 * max(0.0, d - 2.0), 0.0, 1.4 if self.mode == "DOCK_ALIGN" else 1.5)
                desired_v = scale(r_hat, desired_along)
                if g_rel_mag > max(0.25, rcs_a_max * 0.8) and drive_avail > 0.0:
                    h_thr, h_rcs, h_rate = _gravity_hover_cmd(motion, systems, dt, desired_v, v_rel, g_rel, align_dir)
                    self.phase = "BRAKE" if v_along > desired_along + 0.1 else "ALIGN"
                    self.eta_s = d / max(0.25, abs(v_along))
                    self.est_fuel_kg = (norm(sub(desired_v, v_rel)) * systems.mass_kg) / systems.main_ve
                    return h_thr, h_rcs, h_rate, None
                rate, _ = _rot_cmd(motion, systems, align_dir, up_dir)
            dv_world = sub(desired_v, v_rel)
            if g_rel != ZERO:
                dv_world = sub(dv_world, scale(g_rel, 0.45))
            if norm(dv_world) > 0.02 and rcs_avail <= 0.0 and drive_avail <= 0.0:
                self.fault("insufficient_fuel")
                return 0.0, ZERO, ZERO, "insufficient_fuel"
            dv_body = rotate_inv(motion.q, dv_world)
            rcs_cmd = bounded(scale(dv_body, 2.0)) if norm(dv_world) > 0.02 else ZERO
            self.phase = "BRAKE" if v_along > desired_along + 0.1 else "ALIGN"
            self.eta_s = d / max(0.25, abs(v_along))
            self.est_fuel_kg = (norm(dv_world) * systems.mass_kg) / systems.rcs_ve
            return 0.0, rcs_cmd, rate, None

        # Far transit: align -> burn -> coast/flip -> brake
        a_max = max(0.01, systems.max_acceleration(dt))
        a_safe = a_max * 0.85
        flip_lead = 9.0 if getattr(systems, "physics_model", "kinematic") == "expanse_v1" else 7.2
        d_stop = (max(0.0, v_along) ** 2) / (2.0 * a_safe) + max(0.0, v_along) * flip_lead + 20.0

        if v_along > 0.5 and d <= d_stop:
            # Must brake now!
            if drive_avail <= 0.0:
                reason = "thermal_trip" if systems.thermal_trip else "power_unavailable" if systems.main_fuel_kg > 0 else "insufficient_fuel"
                self.fault(reason)
                return 0.0, ZERO, ZERO, reason
            if systems.remaining_dv_mps < speed - 0.5:
                self.fault("insufficient_fuel")
                return 0.0, ZERO, ZERO, "insufficient_fuel"
            brake_dir = scale(normalize(v_rel), -1.0)
            a_req = (v_along ** 2) / (2.0 * max(5.0, d - 12.0))
            if g_rel != ZERO:
                brake_vec = sub(scale(brake_dir, a_req), g_rel)
                brake_dir = normalize(brake_vec, fallback=brake_dir)
                a_req = norm(brake_vec)
            rate, err = _rot_cmd(motion, systems, brake_dir)
            if err > 0.12:
                self.phase = "FLIP"
                self.eta_s = d / max(0.5, v_along)
                return 0.0, ZERO, rate, None
            self.phase = "BRAKE"
            throttle = clamp(a_req / a_max, 0.08, 1.0)
            self.eta_s = speed / max(0.05, a_max * throttle)
            self.est_fuel_kg = (speed * systems.mass_kg) / systems.main_ve
            return throttle, ZERO, rate, None

        # Check if we should still burn toward target or coast/flip
        if d > 5000.0:
            cruise_target = math.sqrt(d * a_safe * 0.90)
        else:
            cruise_target = clamp(math.sqrt(d * a_safe * 0.65), 6.0, 30.0)
        burn_buf = 12.0 if g_rel_mag > max(0.25, rcs_a_max * 0.8) else 120.0
        if v_along < cruise_target - 1.0 and d > d_stop + burn_buf:
            if drive_avail <= 0.0:
                reason = "thermal_trip" if systems.thermal_trip else "power_unavailable" if systems.main_fuel_kg > 0 else "insufficient_fuel"
                self.fault(reason)
                return 0.0, ZERO, ZERO, reason
            # Aim slightly ahead to compensate lateral drift and uncompensated radial gravity
            aim_world = normalize(sub(r, scale(v_lat, 6.0)), fallback=r_hat)
            heat_margin = 1.0 if systems.drive_temp_k < systems.t_warn_k - 25.0 else 0.55
            throttle = clamp((cruise_target - v_along) / max(0.5, a_max * 2.0), 0.25, heat_margin)
            if g_rel != ZERO:
                burn_vec = sub(scale(aim_world, throttle * a_max), g_rel)
                aim_world = normalize(burn_vec, fallback=aim_world)
                throttle = clamp(norm(burn_vec) / a_max, 0.25, heat_margin)
            rate, err = _rot_cmd(motion, systems, aim_world)
            dv_needed = max(0.0, cruise_target - v_along) + cruise_target
            if systems.remaining_dv_mps < dv_needed * 0.5:
                self.fault("insufficient_fuel")
                return 0.0, ZERO, ZERO, "insufficient_fuel"
            if err > 0.09:
                self.phase = "ALIGN"
                self.eta_s = d / max(1.0, cruise_target)
                return 0.0, ZERO, rate, None
            self.phase = "BURN"
            self.eta_s = d / max(1.0, max(v_along, cruise_target * 0.6))
            self.est_fuel_kg = (dv_needed * systems.mass_kg) / systems.main_ve
            return throttle, ZERO, rate, None

        # Coast and pre-rotate retrograde; if inside static gravity well, maintain main-drive hover closure
        if g_rel_mag > max(0.25, rcs_a_max * 0.8) and drive_avail > 0.0:
            desired_along = clamp(0.14 * max(0.0, d - 2.0), 0.2, 4.0)
            h_thr, h_rcs, h_rate = _gravity_hover_cmd(motion, systems, dt, scale(r_hat, desired_along), v_rel, g_rel, r_hat)
            self.phase = "BRAKE" if v_along > desired_along + 0.2 else "BURN"
            self.eta_s = d / max(0.5, abs(v_along))
            self.est_fuel_kg = (speed * systems.mass_kg) / systems.main_ve
            return h_thr, h_rcs, h_rate, None
        flip_dir = scale(normalize(v_rel), -1.0) if speed > 0.5 else r_hat
        rate, flip_err = _rot_cmd(motion, systems, flip_dir)
        self.phase = "FLIP" if (speed > 0.5 and flip_err > 0.12) else "COAST"
        rcs_cmd = ZERO
        if norm(v_lat) > 0.04 and rcs_avail > 0.0:
            rcs_cmd = bounded(scale(rotate_inv(motion.q, v_lat), -2.0))
        self.eta_s = d / max(0.5, v_along) if v_along > 0.5 else None
        self.est_fuel_kg = (speed * systems.mass_kg) / systems.main_ve
        return 0.0, rcs_cmd, rate, None

    def _compute_orbit_hold(self, dt, motion, systems, gravity_sources):
        """Circularize into a Keplerian orbit around target_id or dominant GravitySource."""
        src = dominant_source(motion.position, gravity_sources, target_id=self.target_id, allow_outside_soi=True)
        if src is None:
            self.fault("no_gravity_source")
            return 0.0, ZERO, ZERO, "no_gravity_source"

        drive_avail, rcs_avail, _ = systems.available_limits(dt)
        r_vec = sub(motion.position, src.position_m)
        r = max(1.0, norm(r_vec))
        r_hat = scale(r_vec, 1.0 / r)
        r_floor = max(src.radius_m * 1.45, 500.0)
        v_radial = dot(motion.velocity, r_hat)
        v_tan_vec = sub(motion.velocity, scale(r_hat, v_radial))
        v_tan = norm(v_tan_vec)
        if v_tan > 0.5:
            t_hat = scale(v_tan_vec, 1.0 / v_tan)
        else:
            ref = (0.0, 1.0, 0.0) if abs(r_hat[2]) > 0.9 else (0.0, 0.0, 1.0)
            t_hat = normalize(cross(ref, r_hat), fallback=(1.0, 0.0, 0.0))

        if r > src.soi_radius_m * 0.95:
            # Outside SOI: approach capture radius with tangential bias
            approach_v = min(80.0, math.sqrt(src.mu / max(r_floor, src.radius_m * 3.0)))
            v_target = add(scale(r_hat, -approach_v * 0.7), scale(t_hat, approach_v * 0.7))
        else:
            v_circ = math.sqrt(src.mu / max(r, r_floor))
            v_rad_bias = clamp((r_floor - r) * 0.08, 0.0, 25.0)
            v_target = add(scale(t_hat, v_circ), scale(r_hat, v_rad_bias))

        dv_vec = sub(v_target, motion.velocity)
        dv_mag = norm(dv_vec)
        a_max = max(0.01, systems.max_acceleration(dt))
        self.eta_s = dv_mag / a_max if dv_mag > 0.25 else 0.0
        self.est_fuel_kg = (dv_mag * systems.mass_kg) / systems.main_ve

        if dv_mag <= 0.25 and r >= r_floor and r <= src.soi_radius_m:
            rate, _ = _rot_cmd(motion, systems, t_hat)
            self.phase = "HOLD"
            return 0.0, ZERO, rate, None

        rcs_max_accel = (systems.rcs_max_n * rcs_avail) / max(1.0, systems.mass_kg)
        if dv_mag <= 2.5 and r >= r_floor and r <= src.soi_radius_m and rcs_avail > 0.0 and rcs_max_accel > 0.05:
            rate, _ = _rot_cmd(motion, systems, t_hat)
            self.phase = "TRIM"
            return 0.0, bounded(scale(rotate_inv(motion.q, dv_vec), 2.5)), rate, None

        if drive_avail <= 0.0:
            reason = "thermal_trip" if systems.thermal_trip else "power_unavailable" if systems.main_fuel_kg > 0 else "insufficient_fuel"
            self.fault(reason)
            return 0.0, ZERO, ZERO, reason
        if systems.remaining_dv_mps < dv_mag * 0.85:
            self.fault("insufficient_fuel")
            return 0.0, ZERO, ZERO, "insufficient_fuel"

        burn_dir = normalize(dv_vec, fallback=t_hat)
        rate, err = _rot_cmd(motion, systems, burn_dir)
        if err > 0.10:
            self.phase = "ALIGN"
            return 0.0, ZERO, rate, None
        self.phase = "BURN"
        throttle = clamp(dv_mag / max(0.25, a_max * 2.0), 0.18, 1.0)
        return throttle, ZERO, rate, None

    def snapshot_dict(self):
        return {
            "assist_mode": self.mode,
            "plan_id": self.plan_id,
            "assist_phase": self.phase,
            "target_id": self.target_id,
            "eta_s": self.eta_s,
            "est_fuel_kg": self.est_fuel_kg,
            "assist_fault": self.fault_reason,
        }
