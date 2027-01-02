"""Mission 0 — Ship Shakedown (shakedown_00) authoritative 12-gate commissioning engine (ADR-052).

Evaluates real Python rigid-body, RCS, propulsion, thermal, sensor, docking, and ShipOS
recovery state each 60 Hz tick. Drives progressive HUD unlock tiers (TIER 0..5) and
telemetry-reactive coaching without artificial physics cheats or client-side heuristics.
"""
from __future__ import annotations

import math

from .motion import ZERO, dot, norm, normalize, rotate, sub

EXPERIENCE_MODES = ("CADET", "QUALIFIED", "VETERAN")

# Declarative 12-gate commissioning syllabus (feeds both Sprint 48 HUD tiers and Sprint 49 Spotlights)
SHAKEDOWN_GATES: tuple[dict, ...] = (
    {
        "id": "M0.1", "short": "STARTUP", "title": "Start the ship",
        "hud_tier": 0, "target_id": "nav_buoy_alpha",
        "what": "Helm controls",
        "measures": "The helm shows who can steer and whether the drive is armed.",
        "why": "The drive waits for neutral controls to prevent a sudden burn.",
        "action_kb": "Press Enter to take the helm.",
        "action_hotas": "Press Enter to take the helm.",
        "confirm": "Look for ‘Helm is yours’ on the display.",
        "if_wrong": "If arming is refused, return the throttle and sticks to neutral.",
    },
    {
        "id": "M0.2", "short": "HUD CAL", "title": "Check the flight display",
        "hud_tier": 1, "target_id": "nav_buoy_alpha",
        "what": "Nose marker and compass",
        "measures": "The direction the ship is pointing.",
        "why": "Heading and direction of travel can differ.",
        "action_kb": "Turn 5° with an arrow key or select Check display.",
        "action_hotas": "Turn 5° with the stick or select Check display.",
        "confirm": "The lesson advances to turning and stability.",
        "if_wrong": "The nose marker still works when the ship is stationary.",
    },
    {
        "id": "M0.3", "short": "PYR & SAS", "title": "Turn and settle",
        "hud_tier": 1, "target_id": "nav_buoy_alpha",
        "what": "Turning and attitude hold",
        "measures": "How fast the ship is turning.",
        "why": "Attitude hold stops rotation after you release the controls.",
        "action_kb": "Use an arrow key to turn the nose 20°.",
        "action_hotas": "Use the stick to turn the nose 20°.",
        "confirm": "When the turn counts, the next step is attitude hold.",
        "if_wrong": "If the ship keeps turning, switch attitude hold back on and let it settle.",
    },
    {
        "id": "M0.4", "short": "RCS 6-DOF", "title": "Slide without turning",
        "hud_tier": 2, "target_id": "nav_buoy_alpha",
        "what": "Maneuvering thrusters and travel marker",
        "measures": "How far you moved and how much drift remains.",
        "why": "You can move sideways without changing heading.",
        "action_kb": "Hold A or D to slide 8 m. Keep the main drive at 0%.",
        "action_hotas": "Slide 8 m with the translation stick. Keep the drive at idle.",
        "confirm": "Watch the distance rise while the nose stays steady.",
        "if_wrong": "If you used Space, release the controls and press Enter to re-arm.",
    },
    {
        "id": "M0.5", "short": "INERTIA", "title": "Build speed and coast",
        "hud_tier": 3, "target_id": "nav_buoy_alpha",
        "what": "Main drive and speed",
        "measures": "How much thrust the ship delivers and how fast it moves.",
        "why": "With the drive idle, the ship keeps moving.",
        "action_kb": "Face Buoy Alpha. Tap ] once and watch speed rise to 28 m/s.",
        "action_hotas": "Face Buoy Alpha and ease the throttle up to reach 28 m/s.",
        "confirm": "At 28 m/s, return the throttle to idle to start the coast.",
        "if_wrong": "Leave the drive idle so the coast timer can run.",
    },
    {
        "id": "M0.6", "short": "DECOUPLE", "title": "Point away from your travel",
        "hud_tier": 3, "target_id": "nav_buoy_alpha",
        "what": "Nose marker and travel arrow",
        "measures": "Where the nose points and where momentum carries you.",
        "why": "Turning changes your heading. Your travel stays steady while you coast.",
        "action_kb": "Use an arrow key to turn 35° away from the travel marker.",
        "action_hotas": "Turn the nose 35° away from the travel marker.",
        "confirm": "Hold the two directions apart for 2.5 s.",
        "if_wrong": "If thrust is bending your path, idle the main drive.",
    },
    {
        "id": "M0.7", "short": "FLIP-BURN", "title": "Turn around and brake",
        "hud_tier": 3, "target_id": "nav_buoy_alpha",
        "what": "Braking marker and stopping distance",
        "measures": "Where to point to slow down and how much room you need.",
        "why": "Thrust against your travel slows the ship.",
        "action_kb": "Press B at idle to turn the nose towards the coral X.",
        "action_hotas": "At idle, turn the nose towards the coral X.",
        "confirm": "The X marks the direction opposite your travel.",
        "if_wrong": "If you pass Buoy Alpha, return gently and brake again before reaching it.",
    },
    {
        "id": "M0.8", "short": "RENDEZVOUS", "title": "Match Buoy Beta",
        "hud_tier": 4, "target_id": "buoy_beta",
        "what": "Range and relative speed",
        "measures": "Distance to Buoy Beta and how fast you move past it.",
        "why": "When your velocities match, the buoy stays beside you.",
        "action_kb": "Press G to approach Buoy Beta or fly there manually.",
        "action_hotas": "Approach Buoy Beta by hand or press G for assist.",
        "confirm": "Stay within 180 m and at 2 m/s or less relative to the buoy for half a second.",
        "if_wrong": "Press F11 for the map. The line to Buoy Beta shows its height above the map.",
    },
    {
        "id": "M0.9", "short": "THERMAL", "title": "Heat and cool the drive",
        "hud_tier": 4, "target_id": "buoy_beta",
        "what": "Drive temperature and radiator controls",
        "measures": "Current drive temperature and the highest temperature reached.",
        "why": "A hot drive can lose thrust.",
        "action_kb": "Use 1 to heat the drive to 365 K. Press 0 at 365 K.",
        "action_hotas": "Raise thrust to heat the drive. Idle at 365 K.",
        "confirm": "Watch the temperature rise. Cooling practice starts at 365 K.",
        "if_wrong": "If the drive trips, cool it and reset the affected bank in Engineering.",
    },
    {
        "id": "M0.10", "short": "SENSORS", "title": "Find the inspection marker",
        "hud_tier": 4, "target_id": "drift_03",
        "what": "Ops sensor readout",
        "measures": "Whether the inspection marker has a confirmed track.",
        "why": "A confirmed track gives you a position to read back.",
        "action_kb": "Select Lidar Ping to find Drift 03.",
        "action_hotas": "Select Lidar Ping to find Drift 03.",
        "confirm": "Drift 03 is confirmed. Sensors read Passive and the ping has ended.",
        "if_wrong": "If the button is refused, check who holds Ops.",
    },
    {
        "id": "M0.11", "short": "DOCKING", "title": "Dock at Collar 02",
        "hud_tier": 4, "target_id": "drydock_collar_02",
        "what": "Docking scope",
        "measures": "Closing speed, sideways drift and alignment at the collar.",
        "why": "The latch needs a slow, centred approach.",
        "action_kb": "Press I to line up with Drydock Collar 02.",
        "action_hotas": "Align with Drydock Collar 02 or press I for assist.",
        "confirm": "Watch the docking scope for the latch signal.",
        "if_wrong": "If L is refused, read the scope and correct speed, position or alignment.",
    },
    {
        "id": "M0.12", "short": "FAULT/SOS", "title": "Bring the display back",
        "hud_tier": 5, "target_id": "drydock_collar_02",
        "what": "ShipOS backup terminal",
        "measures": "Whether the main flight display has power.",
        "why": "The backup terminal works during the display fault.",
        "action_kb": "Press F1 to open ShipOS. Type hud on and press Enter.",
        "action_hotas": "Press F1 to open ShipOS. Type hud on and press Enter.",
        "confirm": "With the display back, hold at 0.8 m/s or less for 1.5 s.",
        "if_wrong": "X cancels assist. K cancels drift when Helm is armed.",
    },
)

GATE_IDS: tuple[str, ...] = tuple(g["id"] for g in SHAKEDOWN_GATES)


def _elapsed(ticks: int) -> str:
    """Show only completed tenths at 60 Hz so 89 ticks never reads as 1.5 seconds."""
    return f"{ticks // 6 / 10:.1f}"


class ShakedownDirector:
    """Authoritative Python Mission 0 certification state machine."""

    def __init__(self, mode: str = "CADET") -> None:
        self.experience_mode: str = mode.upper() if mode.upper() in EXPERIENCE_MODES else "CADET"
        self.gate_index: int = 0
        self.statuses: dict[str, str] = {g["id"]: "PENDING" for g in SHAKEDOWN_GATES}
        self.statuses[GATE_IDS[0]] = "ACTIVE"
        self.completed: bool = False
        self.gate_enter_tick: int = 0
        self.sub_state: str = "NOMINAL"
        self.coaching: dict | None = None
        self.progress: float = 0.0
        self.progress_detail: str = ""
        # Per-gate stateful accumulators (all deterministic & checkpoint-serializable)
        self._reset_gate_trackers()

    def _reset_gate_trackers(self) -> None:
        self.sub_state = "NOMINAL"
        self.progress = 0.0
        self.progress_detail = ""
        self._cal_acked: bool = False
        self._origin_pos: list[float] | None = None
        self._origin_fwd: list[float] | None = None
        self._pyr_rotated: bool = False
        self._sas_off_ticks: int = 0
        self._damp_ticks: int = 0
        self._rcs_shifted: bool = False
        self._boost_reached: bool = False
        self._coast_ticks: int = 0
        self._decouple_ticks: int = 0
        self._retro_burn_ticks: int = 0
        self._min_buoy_range: float = 1e9
        self._heat_peak_k: float = 300.0
        self._cool_ticks: int = 0
        self._active_sensor_used: bool = False
        self._drift_locked: bool = False
        self._fault_injected: bool = False
        self._blackout_ticks: int = 0
        self._fault_restored: bool = False
        self._final_damp_ticks: int = 0

    @property
    def active_gate(self) -> dict:
        idx = min(self.gate_index, len(SHAKEDOWN_GATES) - 1)
        return SHAKEDOWN_GATES[idx]

    @property
    def active_target_id(self) -> str:
        return str(self.active_gate["target_id"])

    def hud_tier(self) -> int:
        if self.completed or self.experience_mode in ("QUALIFIED", "VETERAN"):
            return 5
        return int(self.active_gate["hud_tier"])

    def hud_unlock_mask(self) -> int:
        tier = self.hud_tier()
        return (1 << (tier + 1)) - 1

    def set_mode(self, mode: str) -> str:
        upper = str(mode).upper()
        if upper not in EXPERIENCE_MODES:
            raise ValueError(f"invalid_shakedown_mode:{mode}")
        self.experience_mode = upper
        return self.experience_mode

    def ack_calibration(self) -> None:
        self._cal_acked = True

    def skip_gate(self, ship, tick: int) -> str:
        if self.completed:
            return "ALREADY_COMPLETE"
        gid = self.active_gate["id"]
        self.statuses[gid] = "SKIPPED"
        if gid == "M0.12":
            ship.systems.hud_bus_online = True
        self._advance_gate(ship, tick)
        return gid

    def replay_gate(self, ship, tick: int) -> str:
        if self.completed:
            self.completed = False
            self.gate_index = len(SHAKEDOWN_GATES) - 1
        gid = self.active_gate["id"]
        self.statuses[gid] = "ACTIVE"
        self.gate_enter_tick = tick
        self._reset_gate_trackers()
        if gid == "M0.12":
            ship.systems.hud_bus_online = True
        return gid

    def _advance_gate(self, ship, tick: int) -> None:
        if self.gate_index + 1 >= len(SHAKEDOWN_GATES):
            self.completed = True
            self.progress = 1.0
            self.progress_detail = f"{sum(status == 'CERTIFIED' for status in self.statuses.values())} of {len(GATE_IDS)} lessons passed"
            self.coaching = None
            return
        self.gate_index += 1
        self.statuses[self.active_gate["id"]] = "ACTIVE"
        self.gate_enter_tick = tick
        self._reset_gate_trackers()

    def _pass_current(self, ship, tick: int, events: list) -> None:
        gid = self.active_gate["id"]
        self.statuses[gid] = "CERTIFIED"
        events.append(ship.event(tick, "shakedown_gate_certified", extra={"gate_id": gid, "title": self.active_gate["title"]}))
        self._advance_gate(ship, tick)
        if self.completed:
            events.append(ship.event(tick, "shakedown_complete", extra={"certified_count": sum(1 for v in self.statuses.values() if v == "CERTIFIED")}))

    def step(self, tick: int, ship, contacts: list, nav_guidance: dict, events: list) -> None:
        """Advance active Mission 0 certification gate against live authoritative physics."""
        if self.completed:
            self.coaching = None
            return

        gid = self.active_gate["id"]
        pos = ship.motion.position
        vel = ship.motion.velocity
        fwd = normalize(rotate(ship.motion.q, (1.0, 0.0, 0.0)), fallback=(1.0, 0.0, 0.0))
        omega_norm = norm(ship.motion.omega_body)
        speed = norm(vel)
        deliv = float(ship.delivered)
        pro_err = float(nav_guidance.get("prograde_err_deg", 0.0))
        ret_err = float(nav_guidance.get("retro_err_deg", 180.0))
        flying_aft = bool(nav_guidance.get("flying_aft", False))

        if self._origin_pos is None:
            self._origin_pos = [float(pos[0]), float(pos[1]), float(pos[2])]
        if self._origin_fwd is None:
            self._origin_fwd = [float(fwd[0]), float(fwd[1]), float(fwd[2])]
        rot_from_start_deg = math.degrees(math.acos(max(-1.0, min(1.0, dot(fwd, tuple(self._origin_fwd))))))
        disp_from_start = norm(sub(pos, tuple(self._origin_pos)))

        self.coaching = None

        if gid == "M0.1":
            owned = ship.pilot.owner is not None
            armed = bool(ship.pilot.armed)
            neutral = (ship.pilot.neutral_tick is not None) or armed
            done = (1 if owned else 0) + (1 if neutral else 0) + (1 if armed else 0)
            self.progress = done / 3.0
            self.progress_detail = "Armed" if armed else ("Helm open" if not owned else "Controls neutral" if neutral else "Checking controls")
            if owned and not neutral:
                self.coaching = {"code": "STICK_NOT_NEUTRAL", "severity": "CAUTION", "text": "Release the flight controls and set the throttle to idle."}
            if owned and neutral and armed:
                self._pass_current(ship, tick, events)

        elif gid == "M0.2":
            # Passes via explicit calibration ack, opening inspector/cal, or slewing nose >= 5 deg across laser target
            if self.experience_mode == "VETERAN" or self._cal_acked or rot_from_start_deg >= 5.0:
                self.progress = 1.0
                self.progress_detail = "Display confirmed"
                self._pass_current(ship, tick, events)
            else:
                self.progress = min(0.95, rot_from_start_deg / 5.0)
                self.progress_detail = f"Turned {rot_from_start_deg:.1f}° of 5°"

        elif gid == "M0.3":
            if rot_from_start_deg >= 20.0:
                self._pyr_rotated = True
            if not ship.systems.sas_enabled:
                self._sas_off_ticks += 1
                if math.degrees(omega_norm) >= 45.0:
                    self.coaching = {"code": "UNDAMPED_SPIN", "severity": "CAUTION", "text": "Turning fast. Press Y to restore attitude hold, then release the turn controls."}
            elif self._pyr_rotated and self._sas_off_ticks >= 90 and omega_norm <= 0.03:
                self._damp_ticks += 1
            else:
                self._damp_ticks = 0
            p_rot = 1.0 if self._pyr_rotated else min(1.0, rot_from_start_deg / 20.0)
            p_raw = min(1.0, self._sas_off_ticks / 90.0)
            p_dmp = min(1.0, self._damp_ticks / 60.0)
            self.progress = (p_rot + p_raw + p_dmp) / 3.0
            if not self._pyr_rotated:
                self.progress_detail = f"Turned {rot_from_start_deg:.1f}° of 20°"
            elif self._sas_off_ticks < 90:
                state = "on" if ship.systems.sas_enabled else "off"
                self.progress_detail = f"Hold {state} · Time off {_elapsed(self._sas_off_ticks)} / 1.5 s"
            elif not ship.systems.sas_enabled:
                self.progress_detail = "Hold off · 1.5 s reached"
            else:
                self.progress_detail = f"Hold on · Settled {_elapsed(self._damp_ticks)} / 1 s"
            if self._pyr_rotated and self._sas_off_ticks >= 90 and self._damp_ticks >= 60:
                self._pass_current(ship, tick, events)

        elif gid == "M0.4":
            if deliv >= 0.05:
                self.coaching = {"code": "USE_RCS_ONLY", "severity": "CAUTION", "text": "Press 0. Move with W/S, A/D or R/F while the main drive is idle."}
            if disp_from_start >= 8.0 and deliv < 0.02:
                self._rcs_shifted = True
            if self._rcs_shifted and speed <= 0.35 and deliv < 0.02:
                self._damp_ticks += 1
            else:
                self._damp_ticks = 0
            self.progress = 0.5 * min(1.0, disp_from_start / 8.0) + 0.5 * min(1.0, self._damp_ticks / 90.0)
            self.progress_detail = (f"Drift {speed:.2f} m/s · Steady {_elapsed(self._damp_ticks)} / 1.5 s"
                                    if self._rcs_shifted else f"Moved {disp_from_start:.1f} / 8 m · Drift {speed:.2f} m/s")
            if self._rcs_shifted and self._damp_ticks >= 90:
                self._pass_current(ship, tick, events)

        elif gid == "M0.5":
            if speed >= 28.0 and deliv >= 0.15:
                self._boost_reached = True
            elif speed >= 28.0:
                self._boost_reached = True
            if self._boost_reached and deliv < 0.02 and speed >= 25.0:
                self._coast_ticks += 1
            else:
                self._coast_ticks = 0
            if self._boost_reached and deliv >= 0.05:
                self.coaching = {"code": "CUT_TO_COAST", "severity": "INFO", "text": "Speed reached. Press 0 and let the ship coast for 4 seconds."}
            self.progress = 0.5 * (1.0 if self._boost_reached else min(1.0, speed / 28.0)) + 0.5 * min(1.0, self._coast_ticks / 240.0)
            self.progress_detail = (f"Speed {speed:.1f} m/s · Coast {_elapsed(self._coast_ticks)} / 4 s"
                                    if self._boost_reached else f"Speed {speed:.1f} / 28 m/s")
            if self._boost_reached and self._coast_ticks >= 240:
                self._pass_current(ship, tick, events)

        elif gid == "M0.6":
            if deliv >= 0.05 and pro_err >= 25.0:
                self.coaching = {"code": "OFF_AXIS_BURN", "severity": "CAUTION", "text": "Press 0 to coast. Turning the nose leaves your direction of travel steady."}
            if speed >= 20.0 and deliv < 0.02 and pro_err >= 35.0:
                self._decouple_ticks += 1
            else:
                self._decouple_ticks = 0
            self.progress = 0.4 * min(1.0, pro_err / 35.0) + 0.6 * min(1.0, self._decouple_ticks / 150.0)
            self.progress_detail = f"Nose to travel {pro_err:.0f}° · {_elapsed(self._decouple_ticks)} / 2.5 s"
            if self._decouple_ticks >= 150:
                self._pass_current(ship, tick, events)

        elif gid == "M0.7":
            buoy = next((c for c in contacts if c["id"] == "nav_buoy_alpha"), None)
            if buoy is not None:
                b_dist, b_spd, b_cls = ship.motion.relative(tuple(buoy["position_m"]), tuple(buoy.get("velocity_mps", ZERO)))
            else:
                b_dist, b_spd, b_cls = 0.0, speed, 0.0
            self._min_buoy_range = min(self._min_buoy_range, b_dist)
            if flying_aft and deliv >= 0.08:
                if ret_err <= 8.0:
                    self._retro_burn_ticks += 1
                else:
                    self.coaching = {"code": "OFF_RETRO_BURN", "severity": "CAUTION", "text": "Press 0, then line the nose marker up with the coral X before braking."}
            elif b_cls < -1.5 and self._min_buoy_range < 400.0 and b_dist > 150.0:
                self.sub_state = "OVERSHOOT_RECOVERY"
                self.coaching = {"code": "OVERSHOOT_RECOVERY", "severity": "CAUTION", "text": "You passed Buoy Alpha. Slow down before returning."}
            elif b_dist <= 150.0 and b_spd <= 1.2:
                self._damp_ticks += 1
            else:
                self._damp_ticks = 0
            p_burn = min(1.0, self._retro_burn_ticks / 90.0)
            p_stop = 1.0 if (b_dist <= 150.0 and b_spd <= 1.2) else max(0.0, 1.0 - min(1.0, b_dist / 1200.0)) * 0.7
            self.progress = 0.45 * p_burn + 0.55 * p_stop
            self.progress_detail = (f"Buoy Alpha {b_dist:.0f} m · {b_spd:.1f} m/s" if self._retro_burn_ticks >= 90
                                    else f"Braking {_elapsed(self._retro_burn_ticks)} / 1.5 s · {b_spd:.1f} m/s")
            if self._retro_burn_ticks >= 90 and b_dist <= 150.0 and b_spd <= 1.2:
                self._pass_current(ship, tick, events)

        elif gid == "M0.8":
            beta = next((c for c in contacts if c["id"] == "buoy_beta"), None)
            if beta is not None:
                dist_m, rel_spd, rel_cls = ship.motion.relative(tuple(beta["position_m"]), tuple(beta.get("velocity_mps", ZERO)))
            else:
                dist_m, rel_spd, rel_cls = 0.0, speed, 0.0
            if dist_m <= 180.0 and rel_spd <= 2.0:
                self._damp_ticks += 1
            else:
                self._damp_ticks = 0
                if ship.assist.mode == "GOTO_TARGET" and ship.assist.target_id and ship.assist.target_id != "buoy_beta":
                    self.coaching = {"code": "WRONG_RENDEZVOUS_TARGET", "severity": "CAUTION", "text": "Approach assist is locked on the wrong contact. Press X to cancel, Tab to Buoy Beta, then G."}
                elif dist_m > 180.0 and rel_cls < -2.0 and ship.assist.mode == "MANUAL":
                    self.coaching = {"code": "BETA_OVERSHOOT", "severity": "INFO", "text": "Moving past Buoy Beta. Press G for approach assist or turn to the relative braking cue (cyan X)."}
            p_rng = 1.0 if dist_m <= 180.0 else max(0.0, 1.0 - (dist_m - 180.0) / 3000.0)
            p_vel = 1.0 if rel_spd <= 2.0 else max(0.0, 1.0 - (rel_spd - 2.0) / 40.0)
            self.progress = 0.6 * p_rng + 0.4 * p_vel
            self.progress_detail = f"Buoy Beta {dist_m:.0f} m · {rel_spd:.1f} m/s relative"
            if dist_m <= 180.0 and rel_spd <= 2.0 and self._damp_ticks >= 30:
                self._pass_current(ship, tick, events)

        elif gid == "M0.9":
            temp_k = float(ship.systems.drive_temp_k)
            self._heat_peak_k = max(self._heat_peak_k, temp_k)
            if ship.systems.thermal_trip:
                self.coaching = {"code": "THERMAL_TRIP", "severity": "WARNING", "text": "Drive tripped. Idle the throttle, extend radiators, use Purge and reset the affected bank."}
            elif self._heat_peak_k >= 365.0:
                if temp_k <= 345.0 and ship.systems.radiator_deployed and not ship.systems.thermal_trip:
                    self._cool_ticks += 1
                else:
                    self._cool_ticks = 0
                    self.coaching = {"code": "COOL_DRIVE", "severity": "INFO", "text": "365 K reached. Press 0, then open F6 Engineering and use Purge with radiators extended."}
            p_heat = min(1.0, max(0.0, (self._heat_peak_k - 300.0) / 65.0))
            p_cool = min(1.0, self._cool_ticks / 60.0) if self._heat_peak_k >= 365.0 else 0.0
            self.progress = 0.5 * p_heat + 0.5 * p_cool
            self.progress_detail = (f"Drive {temp_k:.1f} K · Cool {_elapsed(self._cool_ticks)} / 1 s"
                                    if self._heat_peak_k >= 365.0 else f"Drive {temp_k:.1f} K · Goal 365 K")
            if self._heat_peak_k >= 365.0 and self._cool_ticks >= 60 and not ship.systems.thermal_trip:
                self._pass_current(ship, tick, events)

        elif gid == "M0.10":
            if ship.sensors.mode == "ACTIVE" or ship.sensors.ping_active_ticks > 0:
                self._active_sensor_used = True
            drift_tr = ship.tracks.get("drift_03")
            if drift_tr and not drift_tr.get("lost", False) and str(drift_tr.get("lock_quality", "")) == "LOCKED":
                self._drift_locked = True
            emcon_ok = (ship.sensors.mode == "PASSIVE") and (ship.sensors.ping_active_ticks == 0)
            tug_tr = ship.tracks.get("tug_12")
            if tug_tr and not tug_tr.get("lost", False) and float(tug_tr.get("range_m", 9999.0)) < 150.0:
                self.coaching = {"code": "TRAFFIC_CPA", "severity": "WARNING", "text": "Tug 12 is close. Slide sideways to give it room."}
            done = (1 if self._active_sensor_used else 0) + (1 if self._drift_locked else 0) + (1 if (self._drift_locked and emcon_ok) else 0)
            self.progress = done / 3.0
            self.progress_detail = ("Drift 03 confirmed" if self._drift_locked else "Searching for Drift 03")
            if self._active_sensor_used and self._drift_locked and emcon_ok:
                self._pass_current(ship, tick, events)

        elif gid == "M0.11":
            if ship.docking.latched:
                self.progress = 1.0
                self.progress_detail = "Docked"
                self._pass_current(ship, tick, events)
            else:
                berth = ship.docking.berth
                if berth is not None:
                    b_dist, b_spd, b_cls = ship.motion.relative(berth.position_m, berth.velocity_mps)
                else:
                    b_dist, b_spd, b_cls = 999.0, speed, 0.0
                if b_dist <= 60.0 and b_cls > 1.5:
                    self.coaching = {"code": "FAST_DOCK_APPROACH", "severity": "WARNING", "text": "Closing fast. Slow below 0.35 m/s and check the docking scope."}
                self.progress = 0.0 if b_dist > 1000.0 else max(0.05, 1.0 - (b_dist / 1000.0)) * 0.9
                self.progress_detail = f"Collar {b_dist:.0f} m · {b_spd:.2f} m/s relative"

        elif gid == "M0.12":
            if not self._fault_injected:
                self._fault_injected = True
                if ship.docking.latched:
                    ship.docking.undock()
                ship.systems.hud_bus_online = False
                if speed < 1.2:
                    # Gentle residual drift so player proves control after restoring HUD via ShipOS
                    ship.motion.velocity = (ship.motion.velocity[0] + 1.8, ship.motion.velocity[1] + 0.6, ship.motion.velocity[2])
                ship.add_alert(tick, "CRITICAL", "SHK_HUD_TRIP", "Training fault. Enter hud on in ShipOS to restore the display.")
                events.append(ship.event(tick, "shakedown_fault_injected", extra={"fault": "hud_bus_trip"}))
            if not ship.systems.hud_bus_online:
                self._blackout_ticks += 1
                if self._blackout_ticks >= 360:
                    self.coaching = {"code": "HUD_BLACKOUT_HINT", "severity": "WARNING", "text": "Display offline. Press F1, type hud on, then press Enter."}
            else:
                self._fault_restored = True
                if speed <= 0.8:
                    self._final_damp_ticks += 1
                else:
                    self._final_damp_ticks = 0
                    if not ship.pilot.armed:
                        self.coaching = {"code": "REARM_AFTER_FAULT", "severity": "INFO", "text": "Display restored. Release the controls, press Enter to re-arm, then press K to slow the drift."}
            self.progress = (0.5 if self._fault_restored else 0.1) + (0.5 * min(1.0, self._final_damp_ticks / 90.0) if self._fault_restored else 0.0)
            self.progress_detail = f"Drift {speed:.2f} m/s · Steady {_elapsed(self._final_damp_ticks)} / 1.5 s"
            if self._fault_restored and self._final_damp_ticks >= 90:
                self._pass_current(ship, tick, events)

    def _guide(self, readings: dict | None) -> dict:
        """Project existing lesson milestones into the two input prompts. Never advance a gate here."""
        g = self.active_gate
        guide = {k: g[k] for k in ("what", "measures", "why", "action_kb", "action_hotas", "confirm", "if_wrong")}

        def cue(action: str, check: str, stick: str | None = None) -> dict:
            return {**guide, "action_kb": action, "action_hotas": stick or action, "confirm": check}

        if self.completed:
            return cue("Shakedown complete.", self.progress_detail)
        if not readings:
            return guide

        gid = g["id"]
        idle = readings["delivered"] < 0.02
        speed = readings["speed_mps"]
        assist = readings["assist_mode"]
        if gid == "M0.1" and readings["owner"] is not None:
            if not readings["neutral_ready"]:
                return cue("Release the flight keys. Leave the throttle at zero.",
                           "Wait for ‘Controls neutral’.", "Centre both sticks and idle the throttle.")
            return cue("Press Enter again to arm the drive.", "The drive reads Armed and the display check begins.")
        if gid == "M0.3" and self._pyr_rotated:
            if self._sas_off_ticks < 90:
                if readings["sas_enabled"]:
                    return cue("Release the arrows. Press Y to turn attitude hold off.",
                               "The time with hold off counts up to 1.5 s.", "Centre the stick. Press Y to turn attitude hold off.")
                return cue("Keep attitude hold off. Wait until the timer reaches 1.5 s.",
                           "The prompt will tell you when to press Y again.")
            if not readings["sas_enabled"]:
                return cue("Press Y to turn attitude hold back on.", "Look for ‘Hold on’ and a settling timer.")
            return cue("Release the turn controls and let the ship settle.", "Stay steady for 1 s to start the slide lesson.")
        if gid == "M0.4" and assist == "KILL_VELOCITY":
            return cue("Let drift assist slow the ship. Press X to take over.", "Wait for 1.5 s of steady drift with the drive idle.")
        if gid == "M0.6" and speed < 20.0:
            return cue("Reach 20 m/s with ], then press 0 to coast.", "You need speed for the travel marker to count.",
                       "Raise speed to 20 m/s and coast.")
        if gid in ("M0.4", "M0.6") and not idle:
            return cue("Press 0 to idle the main drive.", "Thrust should read 0%. Space cuts the drive and requires rearming.",
                       "Return the throttle to idle.")
        if gid == "M0.4" and self._rcs_shifted:
            if self._damp_ticks:
                return cue("Release the thrusters. Keep drift at or below 0.35 m/s.", "Stay steady for 1.5 s.")
            return cue("Push the other way to slow down. If you used A, use D.",
                       "At 0.35 m/s or less the 1.5 s timer starts.", "Push gently against the drift, then centre the stick.")
        if gid == "M0.5" and not self._boost_reached and not idle:
            return cue("Watch speed rise to 28 m/s.", "At 28 m/s press 0 to coast. Leave the drive armed.",
                       "Hold the throttle steady until 28 m/s, then idle.")
        if gid == "M0.5" and self._boost_reached:
            if speed < 25.0:
                return cue("Use ] to get back to 25 m/s, then press 0.", "The coast timer restarts at 25 m/s with the drive idle.",
                           "Raise speed to 25 m/s and idle the throttle.")
            if not idle:
                return cue("Press 0 to coast. Leave the drive armed.", "Watch thrust drop to 0% while speed stays high.",
                           "Idle the throttle. Leave the drive armed.")
            return cue("Leave the drive at idle and coast at 25 m/s or faster.", "The coast timer must reach 4 s.")
        if gid == "M0.6" and self._decouple_ticks:
            return cue("Keep the nose at least 35° from travel. Coast for 2.5 s.",
                       "The travel marker stays on your path as the nose turns.")
        if gid == "M0.7":
            if self._retro_burn_ticks >= 90:
                check = "Finish within 150 m of Alpha at 1.2 m/s or less."
                if assist == "GOTO_TARGET" and readings["target_id"] == g["target_id"]:
                    return cue("Let the ship approach Buoy Alpha. X returns control to you.", check)
                if assist != "MANUAL":
                    return cue("Press X to take over before approaching Buoy Alpha.", check)
                if not idle:
                    return cue("Press 0 to stop braking.", check, "Return the throttle to idle.")
                return cue("With Buoy Alpha selected, press G to approach.", check)
            if assist == "FLIP_RETROGRADE" and readings["assist_phase"] != "HOLD":
                return cue("Let the ship turn. Keep the drive idle.", "Wait for the coral X to settle on the nose marker.")
            if assist not in ("MANUAL", "FLIP_RETROGRADE"):
                return cue("Press X to take over and practise braking.", "Turn towards the coral X before applying thrust.")
            if speed < 1.2:
                return cue("Build some speed towards Buoy Alpha, then coast.", "You need to be moving to practise braking.")
            if readings["nav_guidance"].get("retro_err_deg", 180.0) <= 8.0:
                if readings["delivered"] >= 0.08:
                    return cue("Keep the X centred until the timer reaches 1.5 s.", "Watch speed fall as the ship brakes.")
                return cue("Keep the X centred. Tap ] for at least 10% thrust.",
                           "Watch speed fall as the braking timer reaches 1.5 s.", "Hold the X centred and apply at least 10% thrust.")
            if not idle:
                return cue("Press 0 before turning to brake.", "Line up with the coral X before adding thrust.",
                           "Idle the throttle before turning to brake.")
        if gid == "M0.8" and self._damp_ticks:
            return cue("Keep matching Buoy Beta for half a second.", "Stay within 180 m at 2 m/s or less relative to Beta.")
        if gid == "M0.9":
            if readings["thermal_trip"]:
                return cue("Idle the drive. Open Engineering with F6 to cool it.", "Clear the heat warning before continuing.")
            if self._heat_peak_k >= 365.0:
                check = "Keep the radiators out at 345 K or cooler for 1 s."
                if not idle:
                    return cue("Press 0 to cool the drive.", check, "Idle the throttle to cool the drive.")
                if not readings["radiator_deployed"]:
                    return cue("In Engineering, choose RAD EXT to extend the radiators.", check)
                if readings["radiator_mode"] != "COOL_PURGE" and not self._cool_ticks:
                    return cue("In Engineering, choose Purge to speed up cooling.", check)
                return cue("Leave the radiators out and let the drive cool.", check)
        if gid == "M0.10" and self._drift_locked and self._active_sensor_used:
            if readings["sensor_mode"] != "PASSIVE":
                return cue("Select Passive in Ops.", "Wait for the ping to end.")
            return cue("Leave sensors on Passive and wait for the ping to end.", "Docking practice begins when the ping ends.")
        if gid == "M0.11":
            if readings["dock_metrics"].get("corridor_ok"):
                return cue("Press L to dock at Collar 02.", "After docking, the display goes dark for a recovery drill.")
            if assist == "DOCK_ALIGN":
                return cue("Watch the docking scope as the ship lines up.", "Wait for the latch signal before pressing L.")
        if gid == "M0.12" and self._fault_restored:
            if self._final_damp_ticks:
                return cue("Hold the ship steady for 1.5 s.", "Keep drift at or below 0.8 m/s to finish.")
            if not readings["armed"]:
                return cue("Release the controls, then press Enter to rearm.", "Wait for the drive to read Armed before pressing K.")
            if assist == "KILL_VELOCITY":
                return cue("Let the ship slow the drift.", "Hold at 0.8 m/s or less for 1.5 s.")
            return cue("Press K to cancel the remaining drift.", "The timer starts at 0.8 m/s or less.",
                       "Use the sticks to slow your drift or press K.")
        return guide

    def snapshot_dict(self, readings: dict | None = None) -> dict:
        g = self.active_gate
        return {
            "active": True,
            "completed": self.completed,
            "mode": self.experience_mode,
            "gate_index": self.gate_index,
            "gate_count": len(SHAKEDOWN_GATES),
            "gate_id": g["id"],
            "gate_short": g["short"],
            "gate_title": g["title"],
            "target_id": g["target_id"],
            "hud_tier": self.hud_tier(),
            "hud_unlock_mask": self.hud_unlock_mask(),
            "sub_state": self.sub_state,
            "progress": round(self.progress, 3),
            "progress_detail": self.progress_detail,
            "coaching": dict(self.coaching) if isinstance(self.coaching, dict) else None,
            "statuses": dict(self.statuses),
            "guide": self._guide(readings),
        }

    def export_state(self) -> dict:
        return {
            "experience_mode": self.experience_mode,
            "gate_index": self.gate_index,
            "statuses": dict(self.statuses),
            "completed": self.completed,
            "gate_enter_tick": self.gate_enter_tick,
            "sub_state": self.sub_state,
            "coaching": dict(self.coaching) if isinstance(self.coaching, dict) else None,
            "progress": self.progress,
            "progress_detail": self.progress_detail,
            "_cal_acked": self._cal_acked,
            "_origin_pos": list(self._origin_pos) if self._origin_pos is not None else None,
            "_origin_fwd": list(self._origin_fwd) if self._origin_fwd is not None else None,
            "_pyr_rotated": self._pyr_rotated,
            "_sas_off_ticks": self._sas_off_ticks,
            "_damp_ticks": self._damp_ticks,
            "_rcs_shifted": self._rcs_shifted,
            "_boost_reached": self._boost_reached,
            "_coast_ticks": self._coast_ticks,
            "_decouple_ticks": self._decouple_ticks,
            "_retro_burn_ticks": self._retro_burn_ticks,
            "_min_buoy_range": self._min_buoy_range,
            "_heat_peak_k": self._heat_peak_k,
            "_cool_ticks": self._cool_ticks,
            "_active_sensor_used": self._active_sensor_used,
            "_drift_locked": self._drift_locked,
            "_fault_injected": self._fault_injected,
            "_blackout_ticks": self._blackout_ticks,
            "_fault_restored": self._fault_restored,
            "_final_damp_ticks": self._final_damp_ticks,
        }

    def restore_state(self, data: dict) -> None:
        self.experience_mode = str(data.get("experience_mode", "CADET"))
        self.gate_index = int(data.get("gate_index", 0))
        if isinstance(data.get("statuses"), dict):
            self.statuses = {str(k): str(v) for k, v in data["statuses"].items()}
        self.completed = bool(data.get("completed", False))
        self.gate_enter_tick = int(data.get("gate_enter_tick", 0))
        self.sub_state = str(data.get("sub_state", "NOMINAL"))
        self.coaching = dict(data["coaching"]) if isinstance(data.get("coaching"), dict) else None
        self.progress = float(data.get("progress", 0.0))
        self.progress_detail = str(data.get("progress_detail", ""))
        self._cal_acked = bool(data.get("_cal_acked", False))
        self._origin_pos = list(data["_origin_pos"]) if isinstance(data.get("_origin_pos"), list) else None
        self._origin_fwd = list(data["_origin_fwd"]) if isinstance(data.get("_origin_fwd"), list) else None
        self._pyr_rotated = bool(data.get("_pyr_rotated", False))
        self._sas_off_ticks = int(data.get("_sas_off_ticks", 0))
        self._damp_ticks = int(data.get("_damp_ticks", 0))
        self._rcs_shifted = bool(data.get("_rcs_shifted", False))
        self._boost_reached = bool(data.get("_boost_reached", False))
        self._coast_ticks = int(data.get("_coast_ticks", 0))
        self._decouple_ticks = int(data.get("_decouple_ticks", 0))
        self._retro_burn_ticks = int(data.get("_retro_burn_ticks", 0))
        self._min_buoy_range = float(data.get("_min_buoy_range", 1e9))
        self._heat_peak_k = float(data.get("_heat_peak_k", 300.0))
        self._cool_ticks = int(data.get("_cool_ticks", 0))
        self._active_sensor_used = bool(data.get("_active_sensor_used", False))
        self._drift_locked = bool(data.get("_drift_locked", False))
        self._fault_injected = bool(data.get("_fault_injected", False))
        self._blackout_ticks = int(data.get("_blackout_ticks", 0))
        self._fault_restored = bool(data.get("_fault_restored", False))
        self._final_damp_ticks = int(data.get("_final_damp_ticks", 0))
