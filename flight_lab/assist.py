"""Deterministic fixed-step flight-assist controller behind pilot authority."""
import math

from .motion import (
    ZERO,
    attitude_rate_cmd,
    attitude_torque_cmd,
    bounded,
    clamp,
    dot,
    norm,
    normalize,
    rotate,
    rotate_inv,
    scale,
    sub,
)

ASSIST_MODES = frozenset({
    "MANUAL",
    "HOLD_ATTITUDE",
    "KILL_VELOCITY",
    "GOTO_TARGET",
    "DOCK_ALIGN",
    "FLIP_RETROGRADE",
    "ALIGN_TARGET",
})
MAX_RATE_RAD_S = math.pi / 6.0


def _rot_cmd(motion, systems, fwd_world, up_world=None):
    if getattr(systems, "physics_model", "kinematic") == "expanse_v1":
        return attitude_torque_cmd(
            motion.q, motion.omega_body, fwd_world,
            motion.inertia_diag, systems.rcs_torque_nm, MAX_RATE_RAD_S,
            target_up_world=up_world,
        )
    return attitude_rate_cmd(motion.q, fwd_world, MAX_RATE_RAD_S, target_up_world=up_world)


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

    def compute(self, dt, motion, systems, target_state, *, arrival_radius=25.0, arrival_speed=0.5):
        """Return (throttle, translation, rate, event_reason_or_none)."""
        if self.mode == "MANUAL":
            return 0.0, ZERO, ZERO, None

        self.active_ticks += 1
        if self.max_ticks and self.active_ticks > self.max_ticks:
            self.fault("timeout")
            return 0.0, ZERO, ZERO, "timeout"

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
            rate, err = _rot_cmd(motion, systems, r_hat)
            settled = err <= 0.045 and norm(motion.omega_body) <= 0.04
            self.phase = "BORE_LOCK" if settled else "ALIGN"
            if err < 0.015 and norm(motion.omega_body) < 0.02:
                rate = ZERO
            self.eta_s = max(0.0, err / max(0.1, MAX_RATE_RAD_S))
            self.est_fuel_kg = 0.0
            return 0.0, ZERO, rate, None

        if self.mode == "KILL_VELOCITY":
            if speed <= 0.04:
                self.phase = "HOLD"
                self.eta_s = 0.0
                self.est_fuel_kg = 0.0
                return 0.0, ZERO, ZERO, None
            if speed <= 1.25 and rcs_avail > 0.0:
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
            brake_dir = scale(normalize(v_rel), -1.0)
            rate, err = _rot_cmd(motion, systems, brake_dir)
            self.phase = "ALIGN" if err > 0.1 else "BRAKE"
            throttle = clamp(speed / max(0.1, systems.max_acceleration(dt) * 2.0), 0.15, 1.0) if err < 0.09 else 0.0
            self.eta_s = speed / max(0.05, systems.max_acceleration(dt))
            self.est_fuel_kg = (speed * systems.mass_kg) / systems.main_ve
            return throttle, ZERO, rate, None

        # GOTO_TARGET / DOCK_ALIGN
        if d <= arrival_radius and speed < arrival_speed:
            self.phase = "HOLD"
            self.eta_s = 0.0
            self.est_fuel_kg = 0.0
            if speed > 0.02 and rcs_avail > 0.0:
                v_body = rotate_inv(motion.q, v_rel)
                return 0.0, bounded(scale(v_body, -2.0)), ZERO, None
            return 0.0, ZERO, ZERO, None

        # Close-range precision RCS approach (also used by DOCK_ALIGN).
        close_threshold = 50.0 if self.mode == "DOCK_ALIGN" else 35.0
        if (d <= close_threshold and speed <= 1.6) or (self.mode == "DOCK_ALIGN" and d <= 20.0 and speed <= 2.0):
            if self.mode == "DOCK_ALIGN" and target_state and "forward_world" in target_state:
                align_dir = scale(target_state["forward_world"], -1.0)
                up_dir = target_state.get("up_world")
            else:
                align_dir = r_hat
                up_dir = None
            rate, _ = _rot_cmd(motion, systems, align_dir, up_dir)
            desired_along = clamp(0.10 * max(0.0, d - 2.0), 0.0, 1.4 if self.mode == "DOCK_ALIGN" else 1.5)
            desired_v = scale(r_hat, desired_along)
            dv_world = sub(desired_v, v_rel)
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
            rate, err = _rot_cmd(motion, systems, brake_dir)
            if err > 0.12:
                self.phase = "FLIP"
                self.eta_s = d / max(0.5, v_along)
                return 0.0, ZERO, rate, None
            self.phase = "BRAKE"
            a_req = (v_along ** 2) / (2.0 * max(5.0, d - 12.0))
            throttle = clamp(a_req / a_max, 0.08, 1.0)
            self.eta_s = speed / max(0.05, a_max * throttle)
            self.est_fuel_kg = (speed * systems.mass_kg) / systems.main_ve
            return throttle, ZERO, rate, None

        # Check if we should still burn toward target or coast/flip
        if d > 5000.0:
            cruise_target = math.sqrt(d * a_safe * 0.90)
        else:
            cruise_target = clamp(math.sqrt(d * a_safe * 0.65), 6.0, 30.0)
        if v_along < cruise_target - 1.0 and d > d_stop + 120.0:
            if drive_avail <= 0.0:
                reason = "thermal_trip" if systems.thermal_trip else "power_unavailable" if systems.main_fuel_kg > 0 else "insufficient_fuel"
                self.fault(reason)
                return 0.0, ZERO, ZERO, reason
            # Aim slightly ahead to compensate lateral drift
            aim_world = normalize(sub(r, scale(v_lat, 6.0)), fallback=r_hat)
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
            # Taper slightly near warning temp so assist avoids self-tripping unless needed
            heat_margin = 1.0 if systems.drive_temp_k < systems.t_warn_k - 25.0 else 0.55
            throttle = clamp((cruise_target - v_along) / max(0.5, a_max * 2.0), 0.25, heat_margin)
            self.eta_s = d / max(1.0, max(v_along, cruise_target * 0.6))
            self.est_fuel_kg = (dv_needed * systems.mass_kg) / systems.main_ve
            return throttle, ZERO, rate, None

        # Coast and pre-rotate retrograde; cancel lateral velocity via RCS
        flip_dir = scale(normalize(v_rel), -1.0) if speed > 0.5 else r_hat
        rate, flip_err = _rot_cmd(motion, systems, flip_dir)
        self.phase = "FLIP" if (speed > 0.5 and flip_err > 0.12) else "COAST"
        rcs_cmd = ZERO
        if norm(v_lat) > 0.04 and rcs_avail > 0.0:
            rcs_cmd = bounded(scale(rotate_inv(motion.q, v_lat), -2.0))
        self.eta_s = d / max(0.5, v_along) if v_along > 0.5 else None
        self.est_fuel_kg = (speed * systems.mass_kg) / systems.main_ve
        return 0.0, rcs_cmd, rate, None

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
