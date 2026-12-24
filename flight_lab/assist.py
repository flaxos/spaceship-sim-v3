"""Deterministic fixed-step flight-assist controller behind pilot authority."""
import math

from .gravity import dominant_source, gravity_accel, segment_clearance_hazard
from .motion import (
    ZERO,
    add,
    attitude_rate_cmd,
    attitude_torque_cmd,
    bounded,
    clamp,
    cross,
    dot,
    heading_pitch_roll_to_axes,
    norm,
    normalize,
    rotate,
    rotate_inv,
    scale,
    sub,
)
from .nav_guidance import compute_flip_time_s
from .policy import RAILGUN_SLUG_SPEED_MPS, ballistic_lead_position

ASSIST_MODES = frozenset({
    "MANUAL",
    "HOLD_ATTITUDE",
    "KILL_VELOCITY",
    "GOTO_TARGET",
    "DOCK_ALIGN",
    "FLIP_RETROGRADE",
    "HARD_FLIP_BURN",
    "ALIGN_PROGRADE",
    "ALIGN_TARGET",
    "ORBIT_HOLD",
    "SET_HEADING",
    "PLOT_COURSE",
    "RENDEZVOUS_TARGET",
})
MAX_RATE_RAD_S = math.pi / 6.0
MAX_HARD_FLIP_RATE_RAD_S = 1.35


def _gravity_hover_cmd(motion, systems, dt, desired_v, v_rel, g_rel, align_dir, *, thrust_open=None):
    """Vector main drive against static planetoid gravity when RCS hover authority is exceeded."""
    a_max_h = max(0.01, systems.max_acceleration(dt))
    a_des = sub(scale(sub(desired_v, v_rel), 1.5), g_rel)
    h_dir = normalize(a_des, fallback=align_dir)
    h_rate, h_err = _rot_cmd(motion, systems, h_dir)
    if thrust_open is None:
        allow = h_err < 0.2
    else:
        allow = thrust_open(h_err) if callable(thrust_open) else bool(thrust_open)
    # Prevent thermal trip under sustained gravity braking/hover.
    heat_cap = 1.0
    if systems.drive_temp_k >= systems.t_trip_k - 55.0:
        heat_cap = 0.22
    elif systems.drive_temp_k >= systems.t_trip_k - 105.0:
        heat_cap = 0.42
    elif systems.drive_temp_k >= systems.t_warn_k - 25.0:
        heat_cap = 0.55
    h_thr = clamp(norm(a_des) / a_max_h, 0.08, heat_cap) if (allow and norm(a_des) > 0.02) else 0.0
    return h_thr, ZERO, h_rate


def _rot_cmd(motion, systems, fwd_world, up_world=None, target_omega_world=None, *, max_rate=MAX_RATE_RAD_S):
    if getattr(systems, "physics_model", "kinematic") == "expanse_v1":
        return attitude_torque_cmd(
            motion.q, motion.omega_body, fwd_world,
            motion.inertia_diag, systems.rcs_torque_nm, max_rate,
            target_up_world=up_world, target_omega_world=target_omega_world,
        )
    return attitude_rate_cmd(
        motion.q, fwd_world, max_rate,
        target_up_world=up_world, target_omega_world=target_omega_world,
    )


def _settled_rot_cmd(motion, systems, fwd_world, up_world=None, *, err_db=0.018, omega_db=0.015):
    """Command attitude rate with micro-thruster deadband once nose and roll are settled."""
    rate, err = _rot_cmd(motion, systems, fwd_world, up_world)
    if err < err_db and norm(motion.omega_body) < omega_db:
        if up_world is None or norm(sub(rotate(motion.q, (0.0, 0.0, 1.0)), up_world)) < err_db * 2.0:
            return ZERO, err
    return rate, err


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
        self.commanded_heading = None
        self.plotted_course = None
        self.course_destination_m = None
        self.course_max_throttle = 1.0
        self.course_arrival_mode = "RENDEZVOUS"
        self.course_via_waypoints = []
        self.course_leg_index = 0
        self._transit_stage = ""
        self._thrust_gate_open = False
        self.countdown_ticks = 0
        self._hard_flip_fallback_dir = None
        self._hard_flip_burned = False
        self._hard_flip_auto_juice = True
        self._hard_flip_juice_fired = False
        self._pending_auto_juice = False

    @property
    def hard_flip_countdown_s(self):
        return max(0.0, float(self.countdown_ticks) / 60.0)

    def consume_auto_juice_request(self):
        if self._pending_auto_juice:
            self._pending_auto_juice = False
            return True
        return False

    def _schmitt_gate(self, err, *, engage_rad=0.08, cut_rad=0.22):
        """Hysteresis gate on attitude error to prevent single-tick ALIGN/BURN chatter."""
        if err > cut_rad:
            self._thrust_gate_open = False
        elif err <= engage_rad:
            self._thrust_gate_open = True
        return self._thrust_gate_open

    def engage(self, mode, target_id=None, max_ticks=24_000, *, countdown_s=0.0, current_fwd_world=None, auto_juice=True):
        upper = str(mode).upper()
        if upper not in ASSIST_MODES:
            raise ValueError(f"unknown assist mode {mode}")
        if upper == "MANUAL":
            self.abort("manual_request")
            return
        cd_s = clamp(float(countdown_s or 0.0), 0.0, 30.0)
        # Re-engaging HARD_FLIP_BURN with countdown_s <= 0 during BRACE snaps immediately ("On My Mark!").
        if upper == "HARD_FLIP_BURN" and self.mode == "HARD_FLIP_BURN" and self.phase == "BRACE" and cd_s <= 0.0:
            self.countdown_ticks = 0
            self.phase = "HARD_FLIP"
            self.eta_s = None
            return
        self.plan_id += 1
        self.mode = upper
        if upper == "SET_HEADING":
            self.phase = "SLEW"
        elif upper == "HARD_FLIP_BURN":
            self.phase = "BRACE" if cd_s > 0.0 else "HARD_FLIP"
        else:
            self.phase = "ALIGN"
        self.target_id = target_id
        self.eta_s = round(cd_s, 2) if (upper == "HARD_FLIP_BURN" and cd_s > 0.0) else None
        self.est_fuel_kg = 0.0
        self.fault_reason = ""
        self.max_ticks = max_ticks
        self.active_ticks = 0
        self._transit_stage = ""
        self._thrust_gate_open = False
        self.countdown_ticks = int(round(cd_s * 60.0)) if upper == "HARD_FLIP_BURN" else 0
        if upper == "HARD_FLIP_BURN" and current_fwd_world is not None:
            fwd_n = normalize(tuple(float(c) for c in current_fwd_world), fallback=(1.0, 0.0, 0.0))
            self._hard_flip_fallback_dir = scale(fwd_n, -1.0)
        else:
            self._hard_flip_fallback_dir = None
        self._hard_flip_burned = False
        self._hard_flip_auto_juice = bool(auto_juice)
        self._hard_flip_juice_fired = False
        self._pending_auto_juice = False
        if upper != "SET_HEADING":
            self.commanded_heading = None
        if upper != "PLOT_COURSE":
            self.course_destination_m = None
            self.course_max_throttle = 1.0
            self.course_arrival_mode = "RENDEZVOUS"
            self.course_via_waypoints = []
            self.course_leg_index = 0
        if self.plotted_course is not None:
            self.plotted_course = dict(self.plotted_course, active=False)

    def engage_heading(self, heading_deg, pitch_deg, roll_deg=0.0, max_ticks=24_000):
        h = float(heading_deg) % 360.0
        p = clamp(float(pitch_deg), -90.0, 90.0)
        r = ((float(roll_deg) + 180.0) % 360.0) - 180.0
        self.engage("SET_HEADING", None, max_ticks=max_ticks)
        self.commanded_heading = {
            "heading_deg": round(h, 2),
            "pitch_deg": round(p, 2),
            "roll_deg": round(r, 2),
        }

    def compute_course_plan(
        self, motion, systems, *, destination_m=None, target_id=None,
        target_state=None, max_throttle=1.0, arrival_mode="RENDEZVOUS", dt=1.0 / 60.0,
        via_waypoints=(), gravity_sources=(),
    ):
        """Compute deterministic 3D CIC multi-leg burn, hazard & flip preview without mutating sim state."""
        if target_state is not None:
            dest = tuple(float(x) for x in target_state["position_m"])
            t_vel = tuple(float(x) for x in target_state.get("velocity_mps", ZERO))
        elif destination_m is not None:
            dest = tuple(float(x) for x in destination_m)
            t_vel = ZERO
        else:
            raise ValueError("missing_destination")

        thr = clamp(float(max_throttle), 0.1, 1.0)
        arr_mode = str(arrival_mode or "RENDEZVOUS").upper()
        if arr_mode not in ("RENDEZVOUS", "FLYBY", "ORBIT", "DOCK"):
            raise ValueError(f"unknown arrival_mode {arrival_mode}")

        via_list = [tuple(float(c) for c in wp) for wp in (via_waypoints or ())[:4]]
        a_max = max(0.01, systems.max_acceleration(dt))
        a_plan = max(0.01, a_max * thr)
        flip_overhead = compute_flip_time_s(180.0, motion, systems)

        vertices = [motion.position, *via_list, dest]
        total_range = 0.0
        total_dv = 0.0
        total_eta = 0.0
        cur_vel = motion.velocity
        final_flip_point = dest
        final_flip_range = 0.0
        final_flip_time = 0.0

        for idx in range(len(vertices) - 1):
            p0 = vertices[idx]
            p1 = vertices[idx + 1]
            is_last = idx == len(vertices) - 2
            end_vel = t_vel if is_last else ZERO
            leg_mode = arr_mode if is_last else "FLYBY"
            rel_r = sub(p1, p0)
            seg_len = norm(rel_r)
            total_range += seg_len
            r_hat = normalize(rel_r, fallback=rotate(motion.q, (1.0, 0.0, 0.0)))
            v_rel = sub(cur_vel, end_vel)
            v_along = dot(v_rel, r_hat)
            v_lat = sub(v_rel, scale(r_hat, v_along))

            if leg_mode == "FLYBY":
                v_pos = max(0.0, v_along)
                v_end = math.sqrt(v_pos * v_pos + 2.0 * a_plan * seg_len)
                seg_dv = max(0.0, v_end - v_along) + norm(v_lat) * 0.5
                seg_t = max(0.0, (v_end - v_along) / a_plan)
                total_dv += seg_dv
                total_eta += seg_t
                cur_vel = scale(r_hat, v_end)
                if is_last:
                    final_flip_point = p1
                    final_flip_range = 0.0
                    final_flip_time = round(total_eta, 1)
            else:
                v_close = max(0.0, v_along)
                v_lat_mag = norm(v_lat)
                d_stop_now = (v_close * v_close) / (2.0 * a_plan)
                leg_flip_oh = flip_overhead if seg_len > 35.0 else 0.0
                v_quad = (-leg_flip_oh + math.sqrt(leg_flip_oh * leg_flip_oh + 4.0 * max(0.0, seg_len + d_stop_now) / a_plan)) * (0.5 * a_plan)
                if v_quad > v_close:
                    v_turn = v_quad
                    flip_dist = clamp((v_turn * v_turn - v_close * v_close) / (2.0 * a_plan), 0.0, seg_len)
                    seg_flip_t = max(0.0, (v_turn - v_along) / a_plan)
                else:
                    v_turn = max(v_close, v_lat_mag)
                    flip_dist = 0.0
                    seg_flip_t = 0.0
                flip_rem = max(0.0, seg_len - flip_dist)
                seg_dv = max(0.0, v_turn - v_along) + math.hypot(v_turn, v_lat_mag)
                seg_eta = seg_flip_t + (leg_flip_oh if v_turn > 0.5 else 0.0) + (math.hypot(v_turn, v_lat_mag) / a_plan)
                total_dv += seg_dv
                total_eta += seg_eta
                if is_last:
                    final_flip_point = add(p0, scale(r_hat, flip_dist))
                    final_flip_range = flip_rem
                    final_flip_time = seg_flip_t if not via_list else max(0.0, total_eta - (math.hypot(v_turn, v_lat_mag) / a_plan))

        if not via_list:
            waypoints_m = []
            rel_r0 = sub(dest, motion.position)
            r_hat0 = normalize(rel_r0, fallback=rotate(motion.q, (1.0, 0.0, 0.0)))
            v_rel0 = sub(motion.velocity, t_vel)
            v_lat0 = sub(v_rel0, scale(r_hat0, dot(v_rel0, r_hat0)))
            lat_bow = scale(normalize(v_lat0, fallback=ZERO), min(total_range * 0.06, norm(v_lat0) * 4.0)) if norm(v_lat0) > 0.25 else ZERO
            for i in range(9):
                t = i / 8.0
                base = add(motion.position, scale(rel_r0, t))
                if lat_bow != ZERO:
                    base = add(base, scale(lat_bow, 4.0 * t * (1.0 - t)))
                waypoints_m.append([round(c, 2) for c in base])
            if arr_mode != "FLYBY" and total_range > 1.0:
                waypoints_m[4] = [round(c, 2) for c in final_flip_point]
        else:
            waypoints_m = []
            for idx in range(len(vertices) - 1):
                p0 = vertices[idx]
                p1 = vertices[idx + 1]
                is_last = idx == len(vertices) - 2
                steps = 4 if is_last else 3
                for s in range(steps):
                    t = s / float(steps)
                    pt = add(p0, scale(sub(p1, p0), t))
                    waypoints_m.append([round(c, 2) for c in pt])
                if is_last and arr_mode != "FLYBY" and norm(sub(p1, p0)) > 1.0 and len(waypoints_m) >= 2:
                    waypoints_m[-2] = [round(c, 2) for c in final_flip_point]
            waypoints_m.append([round(c, 2) for c in vertices[-1]])

        worst_hazard = None
        worst_clearance = None
        suggested_via = None
        if gravity_sources:
            for idx in range(len(vertices) - 1):
                src, clr_m, sugg = segment_clearance_hazard(vertices[idx], vertices[idx + 1], gravity_sources)
                if src is not None and (worst_clearance is None or clr_m < worst_clearance):
                    worst_hazard = src
                    worst_clearance = clr_m
                    suggested_via = sugg

        est_fuel_kg = min(systems.main_fuel_kg, (total_dv * systems.mass_kg) / max(1.0, systems.main_ve)) if total_dv > 0.0 else 0.0
        drive_avail, _, _ = systems.available_limits(dt)
        dv_ok = (systems.remaining_dv_mps >= total_dv * 0.95) and (drive_avail > 0.0 or systems.main_fuel_kg > 0.0)
        hazard_ok = worst_hazard is None
        feasible = dv_ok and hazard_ok
        if not hazard_ok:
            feasibility_note = "PLANETOID_HAZARD"
        elif dv_ok:
            feasibility_note = "NOMINAL"
        elif systems.remaining_dv_mps < total_dv * 0.95:
            feasibility_note = "INSUFFICIENT_DV"
        else:
            feasibility_note = "DRIVE_UNAVAILABLE"

        return {
            "destination_m": [round(c, 2) for c in dest],
            "target_id": target_id,
            "arrival_mode": arr_mode,
            "max_throttle": round(thr, 3),
            "range_m": round(total_range, 2),
            "burn_accel_mps2": round(a_plan, 3),
            "peak_g": round(a_plan / 9.80665, 3),
            "flip_point_m": [round(c, 2) for c in final_flip_point],
            "flip_range_m": round(final_flip_range, 2),
            "flip_time_s": round(max(0.0, final_flip_time), 1),
            "eta_s": round(total_eta, 1),
            "dv_mps": round(total_dv, 2),
            "est_fuel_kg": round(est_fuel_kg, 2),
            "feasible": bool(feasible),
            "feasibility_note": feasibility_note,
            "waypoints_m": waypoints_m,
            "via_waypoints_m": [[round(c, 2) for c in wp] for wp in via_list],
            "leg_index": 0,
            "leg_count": len(via_list) + 1,
            "hazard_body": worst_hazard.id if worst_hazard else None,
            "hazard_clearance_m": worst_clearance,
            "suggested_via_m": suggested_via,
            "active": False,
        }

    def stage_course(self, plan, *, execute=False):
        saved = dict(plan)
        saved["active"] = bool(execute)
        dest = tuple(float(c) for c in saved["destination_m"])
        via_wps = [tuple(float(c) for c in wp) for wp in saved.get("via_waypoints_m", ())]
        leg_idx = int(saved.get("leg_index", 0))
        thr = clamp(float(saved.get("max_throttle", 1.0)), 0.1, 1.0)
        arr_mode = str(saved.get("arrival_mode", "RENDEZVOUS")).upper()
        tid = saved.get("target_id")
        if execute:
            if via_wps or arr_mode not in ("ORBIT", "DOCK"):
                self.engage("PLOT_COURSE", tid)
                self.course_destination_m = dest
                self.course_max_throttle = thr
                self.course_arrival_mode = arr_mode
                self.course_via_waypoints = via_wps
                self.course_leg_index = leg_idx
            elif arr_mode == "ORBIT":
                self.engage("ORBIT_HOLD", tid)
            else:
                self.engage("DOCK_ALIGN", tid or "berth_alpha")
        else:
            self.course_via_waypoints = via_wps
            self.course_leg_index = leg_idx
        self.plotted_course = saved

    def clear_course(self):
        self.plotted_course = None
        self.course_destination_m = None
        self.course_max_throttle = 1.0
        self.course_arrival_mode = "RENDEZVOUS"
        self.course_via_waypoints = []
        self.course_leg_index = 0
        if self.mode == "PLOT_COURSE":
            self.abort("course_cleared")

    def abort(self, reason="manual_takeover"):
        if self.mode != "MANUAL":
            self.mode = "MANUAL"
            self.phase = "IDLE"
            self.eta_s = None
            self.fault_reason = reason
            self.commanded_heading = None
            self._transit_stage = ""
            self._thrust_gate_open = False
            self.countdown_ticks = 0
            self._hard_flip_fallback_dir = None
            self._hard_flip_burned = False
            self._hard_flip_juice_fired = False
            self._pending_auto_juice = False
            if self.plotted_course is not None:
                self.plotted_course = dict(self.plotted_course, active=False)
            return True
        return False

    def fault(self, reason):
        self.mode = "MANUAL"
        self.phase = "FAULTED"
        self.eta_s = None
        self.fault_reason = reason
        self.commanded_heading = None
        self._transit_stage = ""
        self._thrust_gate_open = False
        self.countdown_ticks = 0
        self._hard_flip_fallback_dir = None
        self._hard_flip_burned = False
        self._hard_flip_juice_fired = False
        self._pending_auto_juice = False
        if self.plotted_course is not None:
            self.plotted_course = dict(self.plotted_course, active=False)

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

        if self.mode == "SET_HEADING":
            if not self.commanded_heading:
                self.fault("missing_heading")
                return 0.0, ZERO, ZERO, "missing_heading"
            fwd, up = heading_pitch_roll_to_axes(
                self.commanded_heading["heading_deg"],
                self.commanded_heading["pitch_deg"],
                self.commanded_heading.get("roll_deg", 0.0),
            )
            rate, err = _rot_cmd(motion, systems, fwd, up)
            up_err = norm(sub(rotate(motion.q, (0.0, 0.0, 1.0)), up))
            settled = err <= 0.015 and up_err <= 0.012 and norm(motion.omega_body) <= 0.025
            self.phase = "LOCKED" if settled else "SLEW"
            if err < 0.006 and up_err < 0.006 and norm(motion.omega_body) < 0.015:
                rate = ZERO
            self.eta_s = max(0.0, max(err, up_err) / max(0.1, MAX_RATE_RAD_S))
            self.est_fuel_kg = 0.0
            return 0.0, ZERO, rate, None

        if self.mode == "PLOT_COURSE" and target_state is None and self.course_destination_m is not None:
            target_state = {"position_m": list(self.course_destination_m), "velocity_mps": list(ZERO), "lost": False}

        if self.target_id and target_state is None and self.mode in ("GOTO_TARGET", "DOCK_ALIGN", "ALIGN_TARGET", "PLOT_COURSE"):
            self.fault("target_lost")
            return 0.0, ZERO, ZERO, "target_lost"

        if target_state is None and self.mode in ("GOTO_TARGET", "DOCK_ALIGN", "ALIGN_TARGET", "PLOT_COURSE"):
            self.fault("target_lost")
            return 0.0, ZERO, ZERO, "target_lost"

        if target_state is not None and target_state.get("lost", False) and self.mode in ("GOTO_TARGET", "DOCK_ALIGN", "ALIGN_TARGET", "PLOT_COURSE"):
            self.fault("target_lost")
            return 0.0, ZERO, ZERO, "target_lost"

        drive_avail, rcs_avail, _ = systems.available_limits(dt)
        if self.mode == "PLOT_COURSE" and self.course_leg_index < len(self.course_via_waypoints):
            via_pt = self.course_via_waypoints[self.course_leg_index]
            r_via = sub(via_pt, motion.position)
            d_via = norm(r_via)
            hat_via = normalize(r_via, fallback=(1.0, 0.0, 0.0))
            v_along_via = dot(motion.velocity, hat_via)
            pass_r = max(arrival_radius * 2.5, 65.0)
            if d_via <= pass_r or (self.active_ticks > 15 and v_along_via < 0.0 and d_via < max(arrival_radius * 4.5, 140.0)):
                self.course_leg_index += 1
                if self.plotted_course is not None:
                    self.plotted_course = dict(self.plotted_course, leg_index=self.course_leg_index)
                if self.course_leg_index >= len(self.course_via_waypoints):
                    if self.course_arrival_mode == "ORBIT":
                        prev_pc = self.plotted_course
                        tid_or = self.target_id
                        self.engage("ORBIT_HOLD", tid_or)
                        if prev_pc is not None:
                            self.plotted_course = dict(prev_pc, active=True, leg_index=self.course_leg_index)
                        return self._compute_orbit_hold(dt, motion, systems, gravity_sources)
                    if self.course_arrival_mode == "DOCK":
                        prev_pc = self.plotted_course
                        tid_dk = self.target_id or "berth_alpha"
                        self.engage("DOCK_ALIGN", tid_dk)
                        if prev_pc is not None:
                            self.plotted_course = dict(prev_pc, active=True, leg_index=self.course_leg_index)
            else:
                v_lat_via = sub(motion.velocity, scale(hat_via, v_along_via))
                a_max = max(0.01, systems.max_acceleration(dt))
                thr_cap = clamp(self.course_max_throttle, 0.1, 1.0)
                a_safe = a_max * 0.85 * thr_cap
                if d_via > 2500.0:
                    via_cruise = math.sqrt(d_via * a_safe * 0.70)
                else:
                    via_cruise = clamp(math.sqrt(max(d_via, 20.0) * a_safe * 0.25), 3.5, 20.0)
                next_pt = (
                    self.course_via_waypoints[self.course_leg_index + 1]
                    if self.course_leg_index + 1 < len(self.course_via_waypoints)
                    else (target_state["position_m"] if target_state else self.course_destination_m)
                )
                pre_dir = normalize(sub(next_pt, via_pt), fallback=hat_via) if next_pt is not None else hat_via
                if dot(hat_via, pre_dir) < 0.85:
                    via_cruise = min(via_cruise, 5.5)
                if v_along_via < via_cruise - 0.8:
                    if drive_avail <= 0.0:
                        reason = "thermal_trip" if systems.thermal_trip else "power_unavailable" if systems.main_fuel_kg > 0 else "insufficient_fuel"
                        self.fault(reason)
                        return 0.0, ZERO, ZERO, reason
                    aim_world = normalize(sub(r_via, scale(v_lat_via, 6.0)), fallback=hat_via)
                    rate, err = _rot_cmd(motion, systems, aim_world)
                    self.eta_s = d_via / max(1.0, max(v_along_via, 2.0))
                    self.est_fuel_kg = (max(0.0, via_cruise - v_along_via) * systems.mass_kg) / max(1.0, systems.main_ve)
                    if err > 0.10:
                        self.phase = "ALIGN"
                        return 0.0, ZERO, rate, None
                    self.phase = "BURN"
                    heat_margin = min(thr_cap, 1.0 if systems.drive_temp_k < systems.t_warn_k - 25.0 else 0.55)
                    throttle = clamp((via_cruise - v_along_via) / max(0.5, a_max * 2.0), min(0.25, heat_margin), heat_margin)
                    return throttle, ZERO, rate, None
                # Coast at via_cruise while trimming lateral error and pre-aligning toward the next leg vertex
                rate, _ = _rot_cmd(motion, systems, pre_dir)
                self.phase = "COAST"
                rcs_cmd = bounded(scale(rotate_inv(motion.q, v_lat_via), -1.8)) if (norm(v_lat_via) > 0.15 and rcs_avail > 0.0) else ZERO
                self.eta_s = d_via / max(1.0, max(v_along_via, 2.0))
                self.est_fuel_kg = 0.0
                return 0.0, rcs_cmd, rate, None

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

        if self.mode == "ALIGN_PROGRADE":
            pro_dir = normalize(v_rel) if speed > 0.25 else (r_hat if d > 1.0 else rotate(motion.q, (1.0, 0.0, 0.0)))
            rate, err = _rot_cmd(motion, systems, pro_dir)
            settled = err <= 0.06 and norm(motion.omega_body) <= 0.04
            self.phase = "HOLD" if settled else "ALIGN"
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
                self._thrust_gate_open = False
                self.eta_s = 0.0
                self.est_fuel_kg = 0.0
                return 0.0, ZERO, ZERO, None
            if speed <= 1.25 and rcs_avail > 0.0 and norm(g_vec) < 0.15:
                self.phase = "BRAKE"
                self._thrust_gate_open = False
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
            burn_ok = self._schmitt_gate(err, engage_rad=0.08, cut_rad=0.22)
            self.phase = "BRAKE" if burn_ok else "ALIGN"
            a_req_mag = norm(a_des) if g_vec != ZERO else speed / 2.0
            throttle = clamp(a_req_mag / max(0.1, systems.max_acceleration(dt)), 0.15, 1.0) if (burn_ok and (speed > 0.04 or norm(g_vec) > 0.05)) else 0.0
            self.eta_s = speed / max(0.05, systems.max_acceleration(dt))
            self.est_fuel_kg = (speed * systems.mass_kg) / systems.main_ve
            return throttle, ZERO, rate, None

        if self.mode == "HARD_FLIP_BURN":
            cur_fwd = rotate(motion.q, (1.0, 0.0, 0.0))
            if self.countdown_ticks > 0:
                self.countdown_ticks -= 1
                self.phase = "BRACE"
                self._thrust_gate_open = False
                rate, _ = _rot_cmd(motion, systems, cur_fwd, max_rate=MAX_RATE_RAD_S)
                if norm(motion.omega_body) < 0.02:
                    rate = ZERO
                self.eta_s = round(self.countdown_ticks * dt, 2)
                self.est_fuel_kg = 0.0
                return 0.0, ZERO, rate, None

            # Standstill 180-degree combat reversal before settling to HOLD/RCS_TRIM
            if (
                not self._hard_flip_burned
                and self._hard_flip_fallback_dir is not None
                and speed <= 0.5
                and norm(g_vec) < 0.05
            ):
                rate, err = _rot_cmd(motion, systems, self._hard_flip_fallback_dir, max_rate=MAX_HARD_FLIP_RATE_RAD_S)
                settled = err <= 0.06 and norm(motion.omega_body) <= 0.05
                if settled:
                    self._hard_flip_fallback_dir = None
                    self._hard_flip_burned = True
                    if speed <= 0.08:
                        self.phase = "HOLD"
                        self.eta_s = 0.0
                        self.est_fuel_kg = 0.0
                        return 0.0, ZERO, ZERO, None
                else:
                    self.phase = "HARD_FLIP"
                    self.eta_s = max(0.0, err / max(0.1, MAX_HARD_FLIP_RATE_RAD_S))
                    self.est_fuel_kg = 0.0
                    return 0.0, ZERO, rate, None

            if speed <= 0.08 and norm(g_vec) < 0.05:
                self.phase = "HOLD"
                self._thrust_gate_open = False
                self._hard_flip_burned = True
                rate, _ = _rot_cmd(motion, systems, cur_fwd, max_rate=MAX_HARD_FLIP_RATE_RAD_S)
                if norm(motion.omega_body) < 0.02:
                    rate = ZERO
                self.eta_s = 0.0
                self.est_fuel_kg = 0.0
                return 0.0, ZERO, rate, None

            if speed <= 1.25 and rcs_avail > 0.0 and norm(g_vec) < 0.15:
                self.phase = "RCS_TRIM"
                self._thrust_gate_open = False
                self._hard_flip_burned = True
                v_body = rotate_inv(motion.q, v_rel)
                rcs_cmd = bounded(scale(v_body, -3.0))
                rate, _ = _rot_cmd(motion, systems, cur_fwd, max_rate=MAX_HARD_FLIP_RATE_RAD_S)
                if norm(motion.omega_body) < 0.02:
                    rate = ZERO
                a_rcs = max(0.01, (systems.rcs_max_n * rcs_avail) / systems.mass_kg)
                self.eta_s = speed / a_rcs
                self.est_fuel_kg = (speed * systems.mass_kg) / max(1.0, systems.rcs_ve)
                return 0.0, rcs_cmd, rate, None

            if drive_avail <= 0.0:
                reason = "thermal_trip" if systems.thermal_trip else "power_unavailable" if systems.main_fuel_kg > 0 else "insufficient_fuel"
                self.fault(reason)
                return 0.0, ZERO, ZERO, reason
            if systems.remaining_dv_mps < max(0.0, speed - 0.5):
                self.fault("insufficient_fuel")
                return 0.0, ZERO, ZERO, "insufficient_fuel"

            a_des = sub(scale(v_rel, -1.0), g_vec) if g_vec != ZERO else scale(v_rel, -1.0)
            brake_dir = normalize(a_des, fallback=scale(normalize(v_rel), -1.0))
            rate, err = _rot_cmd(motion, systems, brake_dir, max_rate=MAX_HARD_FLIP_RATE_RAD_S)
            burn_ok = self._schmitt_gate(err, engage_rad=0.175, cut_rad=0.35)
            a_max = max(0.05, systems.max_acceleration(dt))
            self.est_fuel_kg = (speed * systems.mass_kg) / max(1.0, systems.main_ve)
            if not burn_ok:
                self.phase = "HARD_FLIP"
                self.eta_s = (err / max(0.1, MAX_HARD_FLIP_RATE_RAD_S)) + (speed / a_max)
                return 0.0, ZERO, rate, None

            self.phase = "HARD_BURN"
            self._hard_flip_burned = True
            if (
                getattr(systems, "physics_model", "kinematic") == "expanse_v1"
                and self._hard_flip_auto_juice
                and not self._hard_flip_juice_fired
                and getattr(systems, "juice_doses", 0) > 0
                and getattr(systems, "juice_active_ticks", 0) <= 0
                and getattr(systems, "stim_load", 0.0) < 0.72
                and (a_max / 9.80665) >= 0.85 * float(getattr(systems, "max_safe_g", 1.5))
            ):
                self._hard_flip_juice_fired = True
                self._pending_auto_juice = True

            heat_cap = 0.35 if systems.drive_temp_k >= systems.t_trip_k - 35.0 else 1.0
            a_req_mag = max(norm(a_des), speed / 0.45) if g_vec != ZERO else (speed / 0.45)
            throttle = clamp(a_req_mag / a_max, min(0.25, heat_cap), heat_cap)
            self.eta_s = speed / a_max
            return throttle, ZERO, rate, None

        # GOTO_TARGET / DOCK_ALIGN (Hill differential gravity g_rel when target itself orbits)
        g_rel = g_vec
        if gravity_sources and g_vec != ZERO and target_state is not None:
            dom = dominant_source(motion.position, gravity_sources)
            if dom is not None:
                rt_mag = max(norm(sub(t_pos, dom.position_m)), dom.radius_m)
                v_circ_t = math.sqrt(dom.mu / rt_mag) if rt_mag <= dom.soi_radius_m else 0.0
                if v_circ_t > 0.0 and norm(sub(t_vel, dom.velocity_mps)) >= 0.45 * v_circ_t:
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

        in_hold = (self._transit_stage == "HOLD")
        hold_r = (eff_arrival_r + 1.0) if in_hold else eff_arrival_r
        hold_spd = (eff_arrival_spd + 0.14) if in_hold else eff_arrival_spd
        hold_target_ok = (d <= hold_r and speed < hold_spd)
        lat_chk = 0.0
        if is_dock_berth:
            b_fwd_chk = target_state["forward_world"]
            ship_next = add(motion.position, scale(motion.velocity, dt))
            ax_vec = sub(ship_next, t_pos)
            ax = dot(ax_vec, b_fwd_chk)
            lat_chk = norm(sub(ax_vec, scale(b_fwd_chk, ax)))
            if in_hold:
                hold_target_ok = (2.15 <= d <= 4.10 and lat_chk <= 0.55 and speed < eff_arrival_spd + 0.14)
            else:
                hold_target_ok = (2.2 <= d <= 4.0 and lat_chk <= 0.45 and speed < eff_arrival_spd)

        g_rel_mag = norm(g_rel)
        rcs_a_max = (systems.rcs_max_n * rcs_avail) / max(1.0, systems.mass_kg)
        if hold_target_ok:
            self.phase = "HOLD"
            self._transit_stage = "HOLD"
            self._thrust_gate_open = False
            self.eta_s = 0.0
            self.est_fuel_kg = 0.0
            rate = ZERO
            if is_dock_berth:
                rate, _ = _settled_rot_cmd(
                    motion, systems, scale(target_state["forward_world"], -1.0),
                    target_state.get("up_world"), err_db=0.025, omega_db=0.02,
                )
            if g_rel_mag > max(0.25, rcs_a_max * 0.8) and drive_avail > 0.0:
                h_thr, h_rcs, h_rate = _gravity_hover_cmd(
                    motion, systems, dt, ZERO, v_rel, g_rel, r_hat,
                    thrust_open=lambda e: self._schmitt_gate(e, engage_rad=0.10, cut_rad=0.25),
                )
                return h_thr, h_rcs, h_rate if not is_dock_berth else rate, None
            spd_db = 0.08 if is_dock_berth else 0.06
            if (speed > spd_db or g_rel_mag > 0.015) and rcs_avail > 0.0:
                a_hover = sub(scale(v_rel, -1.6), scale(g_rel, 0.25))
                return 0.0, bounded(rotate_inv(motion.q, a_hover)), rate, None
            return 0.0, ZERO, rate, None

        # Close-range precision RCS capture with safe stopping-speed cap and coast deadband.
        close_threshold = 70.0 if is_dock_berth else (75.0 if self.mode == "PLOT_COURSE" else (50.0 if self.mode == "DOCK_ALIGN" else 35.0))
        rcs_entry_spd = 1.75 if is_dock_berth else (1.55 if drive_avail > 0.0 else 2.2)
        in_rcs_capture = (
            (self._transit_stage == "RCS_CAPTURE" and d <= close_threshold * 1.45 and speed <= 2.4)
            or (d <= close_threshold and speed <= rcs_entry_spd)
            or (self.mode == "DOCK_ALIGN" and d <= 20.0 and speed <= 1.8)
            or (drive_avail <= 0.0 and d <= 160.0 and speed <= 2.4 and rcs_avail > 0.0)
        )
        if in_rcs_capture:
            self._transit_stage = "RCS_CAPTURE"
            self._thrust_gate_open = False
            rcs_a_safe = max(0.03, rcs_a_max * 0.65)
            rcs_dv_rem = (
                systems.rcs_ve * math.log(systems.mass_kg / max(1.0, systems.mass_kg - systems.rcs_fuel_kg))
                if (not getattr(systems, "unlimited_rcs", False) and systems.rcs_fuel_kg > 0.0)
                else 10.0
            )
            if is_dock_berth:
                b_fwd = target_state["forward_world"]
                align_dir = scale(b_fwd, -1.0) if d <= close_threshold else r_hat
                up_dir = target_state.get("up_world") if d <= close_threshold else None
                rate, _ = _settled_rot_cmd(motion, systems, align_dir, up_dir, err_db=0.022, omega_db=0.018)
                funnel_dist = clamp(d * 0.45, 2.8, 14.0) if d > 7.0 else 2.8
                aim_pt = add(t_pos, scale(b_fwd, funnel_dist)) if d <= 160.0 else t_pos
                ship_next = add(motion.position, scale(motion.velocity, dt))
                r_aim = sub(aim_pt, ship_next)
                d_aim = norm(r_aim)
                aim_hat = scale(r_aim, 1.0 / d_aim) if d_aim > 1e-6 else r_hat
                max_close = clamp(min(1.10 if d > 20.0 else 0.75, 0.32 * max(0.9, rcs_dv_rem)), 0.35, 1.15)
                v_rcs_stop = math.sqrt(2.0 * rcs_a_safe * max(0.0, d_aim - 0.35))
                desired_along = clamp(min(v_rcs_stop, 0.14 * max(0.0, d_aim)), 0.0, max_close)
                desired_v = scale(aim_hat, desired_along)
            else:
                if self.mode == "DOCK_ALIGN" and target_state and "forward_world" in target_state:
                    align_dir = scale(target_state["forward_world"], -1.0)
                    up_dir = target_state.get("up_world")
                else:
                    align_dir = r_hat
                    up_dir = None
                close_floor = 0.55 if (d > 5.0 and rcs_dv_rem >= 0.45) else 0.35
                max_close = clamp(min(1.50 if self.mode != "DOCK_ALIGN" else 1.10, 0.55 * max(0.9, rcs_dv_rem)), close_floor, 1.50)
                v_rcs_stop = math.sqrt(2.0 * max(0.03, rcs_a_max * 0.90) * max(0.0, d - 1.2))
                desired_along = clamp(min(v_rcs_stop, 0.13 * max(0.0, d - 1.1)), 0.0, max_close)
                desired_v = scale(r_hat, desired_along)
                if g_rel_mag > max(0.25, rcs_a_max * 0.8) and drive_avail > 0.0:
                    h_thr, h_rcs, h_rate = _gravity_hover_cmd(
                        motion, systems, dt, desired_v, v_rel, g_rel, align_dir,
                        thrust_open=lambda e: self._schmitt_gate(e, engage_rad=0.10, cut_rad=0.25),
                    )
                    self.phase = "BRAKE" if v_along > desired_along + 0.1 else "ALIGN"
                    self.eta_s = d / max(0.25, abs(v_along))
                    self.est_fuel_kg = (norm(sub(desired_v, v_rel)) * systems.mass_kg) / systems.main_ve
                    return h_thr, h_rcs, h_rate, None
                rate, _ = _settled_rot_cmd(motion, systems, align_dir, up_dir, err_db=0.022, omega_db=0.018)
            dv_world = sub(desired_v, v_rel)
            if g_rel != ZERO:
                dv_world = sub(dv_world, scale(g_rel, 0.45))
            dv_mag = norm(dv_world)
            if dv_mag > 0.02 and rcs_avail <= 0.0 and drive_avail <= 0.0:
                self.fault("insufficient_fuel")
                return 0.0, ZERO, ZERO, "insufficient_fuel"
            v_tgt_hat = normalize(desired_v, fallback=r_hat)
            excess_close = dot(v_rel, v_tgt_hat) - desired_along
            lat_err_spd = norm(sub(v_rel, scale(v_tgt_hat, dot(v_rel, v_tgt_hat))))
            tight_zone = (d <= 9.0) or (is_dock_berth and d <= 12.0)
            coast_ok = (
                g_rel == ZERO
                and (
                    (tight_zone and dv_mag <= 0.04 and excess_close <= 0.03)
                    or (not tight_zone and dv_mag <= 0.12 and excess_close <= 0.06 and lat_err_spd <= 0.06)
                )
            )
            if coast_ok or rcs_avail <= 0.0:
                rcs_cmd = ZERO
            else:
                gain = 1.2 if is_dock_berth else (2.0 if (tight_zone or excess_close > 0.05) else 1.6)
                dv_body = rotate_inv(motion.q, dv_world)
                rcs_cmd = bounded(scale(dv_body, gain))
            self.phase = "BRAKE" if v_along > desired_along + 0.1 else "ALIGN"
            self.eta_s = d / max(0.25, abs(v_along))
            self.est_fuel_kg = (dv_mag * systems.mass_kg) / systems.rcs_ve
            return 0.0, rcs_cmd, rate, None

        if self.mode == "PLOT_COURSE" and self.course_arrival_mode == "FLYBY":
            if d <= arrival_radius or (self.active_ticks > 20 and v_along < 0.0 and d < max(arrival_radius * 4.0, 120.0)):
                self.phase = "PASS"
                self.eta_s = 0.0
                self.est_fuel_kg = 0.0
                return 0.0, ZERO, ZERO, None
            if drive_avail <= 0.0:
                reason = "thermal_trip" if systems.thermal_trip else "power_unavailable" if systems.main_fuel_kg > 0 else "insufficient_fuel"
                self.fault(reason)
                return 0.0, ZERO, ZERO, reason
            thr_cap = clamp(self.course_max_throttle, 0.1, 1.0)
            aim_world = normalize(sub(r, scale(v_lat, 6.0)), fallback=r_hat)
            rate, err = _rot_cmd(motion, systems, aim_world)
            self.eta_s = d / max(1.0, max(v_along, 2.0))
            self.est_fuel_kg = (max(0.0, 15.0 - v_along) * systems.mass_kg) / max(1.0, systems.main_ve)
            if not self._schmitt_gate(err, engage_rad=0.08, cut_rad=0.22):
                self.phase = "ALIGN"
                return 0.0, ZERO, rate, None
            self.phase = "BURN"
            heat_margin = 1.0 if systems.drive_temp_k < systems.t_warn_k - 25.0 else 0.55
            return min(thr_cap, heat_margin), ZERO, rate, None

        # Single-pass far transit: ACCEL (with lateral intercept) -> COAST/PRE-FLIP -> BRAKE -> RCS_CAPTURE
        thr_cap = clamp(self.course_max_throttle, 0.1, 1.0) if self.mode == "PLOT_COURSE" else 1.0
        a_max = max(0.01, systems.max_acceleration(dt))
        # Thermal governor ceiling keeps sustained burns safely below t_trip_k
        if systems.drive_temp_k >= systems.t_trip_k - 55.0:
            heat_cap = 0.22
        elif systems.drive_temp_k >= systems.t_trip_k - 105.0:
            heat_cap = 0.42
        elif systems.drive_temp_k >= systems.t_warn_k - 25.0:
            heat_cap = 0.55
        else:
            heat_cap = 1.0
        # Account for sustainable thermal braking on long burns while letting short hops run crisp.
        cool_reserve_k = 60.0 if d >= 2000.0 else (25.0 if self.mode == "DOCK_ALIGN" else 0.0)
        a_safe_brake = a_max * min(0.85 * thr_cap, 0.52 if systems.drive_temp_k >= systems.t_warn_k - cool_reserve_k else 0.85)
        a_safe = a_max * 0.85 * thr_cap
        is_gravity_well = g_rel_mag > max(0.25, rcs_a_max * 0.8) and drive_avail > 0.0
        v_lat_mag = norm(v_lat)
        standoff = 26.0 if is_dock_berth else 20.5
        d_rem = max(3.5, d - standoff)
        v_cap_arrive = 1.1 if is_dock_berth else 1.0

        # 3D intercept braking vector kills both radial closure and lateral drift in one continuous burn.
        t_rem_stop = clamp((2.0 * d_rem) / max(speed, v_along, 2.0), 2.5, max(6.0, speed / max(0.1, a_safe_brake) * 2.2))
        a_along_req = max(0.0, (v_along * v_along - v_cap_arrive * v_cap_arrive) / (1.85 * d_rem)) if v_along > v_cap_arrive else 0.0
        # Hold brake direction rock-steady along -r_hat below 65 m so terminal flips/chatter cannot occur.
        lat_gain_den = clamp(t_rem_stop * 0.65, 2.8 if d < 60.0 else 1.8, 16.0)
        a_lat_req = scale(v_lat, -1.0 / lat_gain_den) if (d >= 65.0 and v_lat_mag > 0.25) or (v_lat_mag > 1.5) else ZERO
        a_brake_kin = add(scale(r_hat, -a_along_req), a_lat_req)
        a_brake_vec = sub(a_brake_kin, g_rel) if g_rel != ZERO else a_brake_kin
        if norm(a_brake_vec) > 0.04:
            brake_dir = normalize(a_brake_vec, fallback=scale(r_hat, -1.0))
        elif d < 65.0:
            brake_dir = normalize(sub(scale(r_hat, -1.0), scale(g_rel, 0.1)), fallback=scale(r_hat, -1.0))
        else:
            brake_dir = normalize(sub(scale(normalize(v_rel, fallback=r_hat), -1.0), g_rel), fallback=scale(r_hat, -1.0))

        fwd_world = rotate(motion.q, (1.0, 0.0, 0.0))
        retro_err_deg = math.degrees(math.acos(clamp(dot(fwd_world, brake_dir), -1.0, 1.0))) if speed > 0.5 else 0.0
        t_flip_rem = compute_flip_time_s(retro_err_deg, motion, systems) if speed > 0.5 else 0.0
        t_flip_180 = compute_flip_time_s(180.0, motion, systems)

        v_brake = speed if (v_lat_mag > 0.8 or self.mode == "PLOT_COURSE") else max(0.0, v_along)
        d_burn = (v_brake * v_brake) / (2.0 * max(0.05, a_safe_brake))
        d_brake_burn_only = d_burn + standoff
        d_brake_with_slew = d_burn + max(0.0, v_along) * t_flip_rem + standoff
        d_flip_180_gate = d_burn + max(0.0, v_along) * t_flip_180 + standoff

        v_pos = max(0.0, v_along)
        d_stop_cur = (v_pos * v_pos) / (2.0 * max(0.05, a_safe_brake))
        v_quad = (-t_flip_180 + math.sqrt(t_flip_180 * t_flip_180 + 4.0 * max(0.0, d_rem + d_stop_cur) / max(0.05, a_safe_brake))) * (0.5 * a_safe_brake)
        if d > 5000.0:
            dv_cruise_cap = max(8.0, systems.remaining_dv_mps * 0.35) if math.isfinite(systems.remaining_dv_mps) else 1e9
            cruise_target = min(v_quad * 0.80, math.sqrt(d * a_safe_brake * 0.85), dv_cruise_cap)
        else:
            dv_cruise_cap = max(8.0, 0.5 * (systems.remaining_dv_mps * 0.72 + v_pos)) if math.isfinite(systems.remaining_dv_mps) else 1e9
            cruise_target = min(v_quad * 0.94 if v_lat_mag <= 1.5 else v_quad * 0.82, clamp(math.sqrt(d * a_safe_brake * 0.72), 6.0, 38.0), dv_cruise_cap)
        cruise_target = max(cruise_target, min(6.0, d_rem * 0.25))

        # Strictly monotonic pipeline ACCEL -> COAST -> BRAKE (only release if target truly flees or stalls short).
        if self._transit_stage == "BRAKE":
            if (v_along < -1.5 and d > max(350.0, d_burn * 1.4)) or (not is_gravity_well and speed < 0.8 and d > close_threshold + 50.0):
                self._transit_stage = ""
                self._thrust_gate_open = False
        elif self._transit_stage == "COAST":
            if not is_gravity_well and v_along < -1.0 and d > max(350.0, d_flip_180_gate * 1.2):
                self._transit_stage = "ACCEL"
                self._thrust_gate_open = False

        if not self._transit_stage:
            if (v_along > 0.5 and d <= d_brake_with_slew) or (self.mode == "PLOT_COURSE" and speed > 1.2 and v_lat_mag > 0.8 and d <= max(120.0, d_burn * 1.15 + standoff)):
                self._transit_stage = "BRAKE"
            elif d <= d_flip_180_gate + 60.0 and v_along >= 0.75 * cruise_target and v_lat_mag <= 1.2:
                self._transit_stage = "COAST"
            else:
                self._transit_stage = "ACCEL"
            self._thrust_gate_open = False

        # Forward transitions ACCEL -> COAST -> BRAKE
        v_accel_target = max(cruise_target, min(v_quad * 0.90, max(0.0, v_along)))
        if self._transit_stage == "ACCEL":
            dv_accel = sub(scale(r_hat, v_accel_target), v_rel)
            burn_buf = 12.0 if is_gravity_well else 80.0
            on_fast_intercept = (v_along >= cruise_target - 0.5) and (v_lat_mag <= max(2.5, 0.12 * max(v_along, 1.0)))
            if (v_along > 0.5 and d <= d_brake_with_slew) or (self.mode == "PLOT_COURSE" and speed > 1.2 and v_lat_mag > 0.8 and d <= max(120.0, d_burn * 1.15 + standoff)):
                self._transit_stage = "BRAKE"
                self._thrust_gate_open = False
            elif d <= d_flip_180_gate + burn_buf or ((on_fast_intercept or norm(dv_accel) <= 1.2) and not is_gravity_well):
                self._transit_stage = "COAST"
                self._thrust_gate_open = False

        if self._transit_stage == "COAST":
            if (v_along > 0.5 and d <= d_brake_with_slew * 1.04) or (speed > 1.2 and v_lat_mag > 0.8 and d <= max(120.0, d_brake_with_slew)):
                self._transit_stage = "BRAKE"
                self._thrust_gate_open = False

        if self._transit_stage == "BRAKE":
            if drive_avail <= 0.0:
                reason = "thermal_trip" if systems.thermal_trip else "power_unavailable" if systems.main_fuel_kg > 0 else "insufficient_fuel"
                self.fault(reason)
                return 0.0, ZERO, ZERO, reason
            if systems.remaining_dv_mps < speed - 0.5:
                self.fault("insufficient_fuel")
                return 0.0, ZERO, ZERO, "insufficient_fuel"
            rate, err = _rot_cmd(motion, systems, brake_dir)
            if is_gravity_well and d <= 1200.0 and speed <= 40.0:
                desired_along = clamp(0.14 * max(0.0, d - 2.0), v_cap_arrive, max(4.0, math.sqrt(2.0 * a_safe_brake * d_rem)))
                h_thr, h_rcs, h_rate = _gravity_hover_cmd(
                    motion, systems, dt, scale(r_hat, desired_along), v_rel, g_rel, brake_dir,
                    thrust_open=lambda e: self._schmitt_gate(e, engage_rad=0.08, cut_rad=0.22),
                )
                self.phase = "FLIP" if err > 0.22 else ("BRAKE" if h_thr > 0.0 else "COAST")
                self.eta_s = d / max(0.5, max(v_along, 0.5))
                self.est_fuel_kg = (speed * systems.mass_kg) / systems.main_ve
                return h_thr, h_rcs, h_rate, None
            v_cap_prof = math.sqrt(v_cap_arrive * v_cap_arrive + 2.0 * max(0.05, a_safe_brake) * 0.92 * d_rem)
            coast_wait = (
                not is_gravity_well
                and v_along > 1.5
                and v_lat_mag <= 0.65
                and v_along < 0.72 * v_cap_prof
                and d > max(close_threshold + 25.0, d_brake_burn_only * 1.08)
            )
            if coast_wait:
                self._thrust_gate_open = False
                self.phase = "FLIP" if err > 0.12 else "COAST"
                self.eta_s = d / max(0.5, v_along)
                self.est_fuel_kg = (speed * systems.mass_kg) / systems.main_ve
                return 0.0, ZERO, rate, None
            if not self._schmitt_gate(err, engage_rad=0.08, cut_rad=0.22):
                self.phase = "FLIP"
                self.eta_s = d / max(0.5, max(v_along, 0.5))
                self.est_fuel_kg = (speed * systems.mass_kg) / systems.main_ve
                return 0.0, ZERO, rate, None
            self.phase = "BRAKE"
            a_req = norm(a_brake_vec) if norm(a_brake_vec) > 0.04 else (v_brake * v_brake) / (2.0 * max(5.0, d_rem))
            max_thr_now = heat_cap if (d > d_burn * 0.92 + standoff and systems.drive_temp_k >= systems.t_warn_k - 10.0) else 1.0
            throttle = clamp(a_req / a_max, 0.12, max_thr_now)
            self.eta_s = speed / max(0.05, a_max * throttle)
            self.est_fuel_kg = (speed * systems.mass_kg) / systems.main_ve
            return throttle, ZERO, rate, None

        if self._transit_stage == "ACCEL":
            if drive_avail <= 0.0:
                reason = "thermal_trip" if systems.thermal_trip else "power_unavailable" if systems.main_fuel_kg > 0 else "insufficient_fuel"
                self.fault(reason)
                return 0.0, ZERO, ZERO, reason
            dv_accel = sub(scale(r_hat, v_accel_target), v_rel)
            dv_mag = norm(dv_accel)
            dv_rem_needed = dv_mag + v_accel_target
            if systems.remaining_dv_mps < dv_rem_needed * 0.55 and v_along > 2.0:
                self._transit_stage = "COAST"
                self._thrust_gate_open = False
            else:
                if systems.remaining_dv_mps < dv_rem_needed * 0.5 and v_along < 1.0:
                    self.fault("insufficient_fuel")
                    return 0.0, ZERO, ZERO, "insufficient_fuel"
                aim_dir = normalize(dv_accel, fallback=r_hat)
                heat_margin = min(thr_cap, heat_cap)
                throttle = clamp(dv_mag / max(0.5, a_max * 2.0), min(0.25, heat_margin), heat_margin)
                if g_rel != ZERO:
                    burn_vec = sub(scale(aim_dir, throttle * a_max), g_rel)
                    aim_dir = normalize(burn_vec, fallback=aim_dir)
                    throttle = clamp(norm(burn_vec) / a_max, min(0.25, heat_margin), heat_margin)
                rate, err = _rot_cmd(motion, systems, aim_dir)
                if not self._schmitt_gate(err, engage_rad=0.08, cut_rad=0.22):
                    self.phase = "ALIGN"
                    self.eta_s = d / max(1.0, cruise_target)
                    self.est_fuel_kg = (dv_rem_needed * systems.mass_kg) / systems.main_ve
                    return 0.0, ZERO, rate, None
                self.phase = "BURN"
                self.eta_s = d / max(1.0, max(v_along, cruise_target * 0.6))
                self.est_fuel_kg = (dv_rem_needed * systems.mass_kg) / systems.main_ve
                return throttle, ZERO, rate, None

        # COAST stage: pre-flip smoothly toward brake_dir at zero main-drive cost (close gravity hover only at low range/speed)
        if is_gravity_well and d <= 900.0 and speed <= 30.0:
            desired_along = clamp(0.14 * max(0.0, d - 2.0), 0.2, 4.0)
            h_thr, h_rcs, h_rate = _gravity_hover_cmd(
                motion, systems, dt, scale(r_hat, desired_along), v_rel, g_rel, r_hat,
                thrust_open=lambda e: self._schmitt_gate(e, engage_rad=0.10, cut_rad=0.25),
            )
            if h_thr <= 0.0:
                self.phase = "ALIGN"
            elif v_along > desired_along + 0.45:
                self.phase = "BRAKE"
            elif v_along < desired_along - 0.45 or self.phase not in ("BRAKE", "BURN"):
                self.phase = "BURN"
            self.eta_s = d / max(0.5, abs(v_along))
            self.est_fuel_kg = (speed * systems.mass_kg) / systems.main_ve
            return h_thr, h_rcs, h_rate, None
        flip_dir = brake_dir if speed > 0.5 else r_hat
        rate, flip_err = _settled_rot_cmd(motion, systems, flip_dir, err_db=0.02, omega_db=0.018)
        self.phase = "FLIP" if (speed > 0.5 and flip_err > 0.12) else "COAST"
        rcs_cmd = ZERO
        if v_along < clamp(0.08 * d, 0.5, 1.6) and speed <= 2.2 and rcs_avail > 0.0:
            desired_v = scale(r_hat, clamp(0.10 * d, 0.8, 2.2))
            rcs_cmd = bounded(scale(rotate_inv(motion.q, sub(desired_v, v_rel)), 1.6))
        elif 0.12 < v_lat_mag <= 3.5 and rcs_avail > 0.0:
            rcs_cmd = bounded(scale(rotate_inv(motion.q, v_lat), -1.8))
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
        rel_v = sub(motion.velocity, src.velocity_mps)
        v_radial = dot(rel_v, r_hat)
        v_tan_vec = sub(rel_v, scale(r_hat, v_radial))
        v_tan = norm(v_tan_vec)
        if v_tan > 0.5:
            t_hat = scale(v_tan_vec, 1.0 / v_tan)
        else:
            ref = (0.0, 1.0, 0.0) if abs(r_hat[2]) > 0.9 else (0.0, 0.0, 1.0)
            t_hat = normalize(cross(ref, r_hat), fallback=(1.0, 0.0, 0.0))

        if r > src.soi_radius_m * 0.95:
            # Outside SOI: approach capture radius with tangential bias
            approach_v = min(80.0, math.sqrt(src.mu / max(r_floor, src.radius_m * 3.0)))
            v_target_rel = add(scale(r_hat, -approach_v * 0.7), scale(t_hat, approach_v * 0.7))
        else:
            v_circ = math.sqrt(src.mu / max(r, r_floor))
            v_rad_bias = clamp((r_floor - r) * 0.08, 0.0, 25.0)
            v_target_rel = add(scale(t_hat, v_circ), scale(r_hat, v_rad_bias))

        v_target = add(v_target_rel, src.velocity_mps)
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
        out = {
            "assist_mode": self.mode,
            "plan_id": self.plan_id,
            "assist_phase": self.phase,
            "target_id": self.target_id,
            "eta_s": self.eta_s,
            "est_fuel_kg": self.est_fuel_kg,
            "assist_fault": self.fault_reason,
            "commanded_heading": dict(self.commanded_heading) if self.commanded_heading else None,
            "plotted_course": dict(self.plotted_course) if self.plotted_course else None,
        }
        if self.countdown_ticks > 0:
            out["hard_flip_countdown_s"] = round(self.hard_flip_countdown_s, 2)
        return out
