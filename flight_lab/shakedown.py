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
        "id": "M0.1", "short": "STARTUP", "title": "Cold-Ship Startup & Bus Diagnostics",
        "hud_tier": 0, "target_id": "nav_buoy_alpha",
        "what": "Master Arm & Seat Authority Interlock",
        "measures": "Helm seat ownership, neutral stick check, and weapon/drive arming bus.",
        "why": "Hard-sci-fi vessels block main-drive ignition until controls read neutral.",
        "action_kb": "Press ENTER to claim Helm, verify zero input, then ENTER again to ARM.",
        "action_hotas": "Center both VKB sticks, squeeze Trigger to claim Helm, then ARM.",
        "confirm": "HELM OWNED · NEUTRAL OK · ARMED",
        "if_wrong": "Any held thrust key or uncentered axis blocks arming until released.",
    },
    {
        "id": "M0.2", "short": "HUD CAL", "title": "Cockpit Optics & HUD Calibration",
        "hud_tier": 1, "target_id": "nav_buoy_alpha",
        "what": "Fixed Ship Nose Reticle & Compass Tape",
        "measures": "Where your ship's physical bow and forward railgun boresight point.",
        "why": "Nose orientation and travel velocity are independent in vacuum.",
        "action_kb": "Slew nose >= 5 deg (Arrow keys) or type 'shakedown cal' / click CAL ACK.",
        "action_hotas": "Deflect Right VKB stick >= 5 deg or press Calibration Acknowledge.",
        "confirm": "OPTICS SLEW VERIFIED · HUD CALIBRATED",
        "if_wrong": "Skipping calibration leaves boresight reference unverified.",
    },
    {
        "id": "M0.3", "short": "PYR & SAS", "title": "Rotational Authority: Pitch, Yaw, Roll & SAS",
        "hud_tier": 1, "target_id": "nav_buoy_alpha",
        "what": "3D Navball, Angular Rate (deg/s) & SAS Stabilizer",
        "measures": "Ship attitude quaternion and body spin rates around pitch, yaw, and roll.",
        "why": "Without SAS damping, rotational inertia keeps your hull spinning forever.",
        "action_kb": "Rotate >= 20 deg (Arrows / Q-E), toggle SAS OFF [Y] for 1.5s, then SAS ON [Y] to damp.",
        "action_hotas": "Rotate >= 20 deg on Right VKB, cycle SAS OFF 1.5s, then re-enable SAS.",
        "confirm": "PYR >= 20 deg · RAW SPIN OBSERVED · RATE < 2 deg/s",
        "if_wrong": "Spinning fast with SAS OFF disorients; tap [Y] anytime to zero rotation.",
    },
    {
        "id": "M0.4", "short": "RCS 6-DOF", "title": "Precision RCS Translation & Station-Keeping",
        "hud_tier": 2, "target_id": "nav_buoy_alpha",
        "what": "Cyan Prograde Velocity Marker & 6-DOF RCS Thrusters",
        "measures": "True direction of ship travel relative to Ceres Drydock.",
        "why": "RCS translates your ship sideways/up/down for precision docking without rotating.",
        "action_kb": "Translate >= 8m with W/S/A/D/R/F (keep throttle 0%), then null drift < 0.35 m/s.",
        "action_hotas": "Translate >= 8m using Left Angled VKB Omni-Stick, then counter-thrust to stop.",
        "confirm": "RCS SHIFT >= 8m · ZERO MAIN DRIVE · DRIFT < 0.35 m/s",
        "if_wrong": "Drifting too far? Thrust opposite the cyan Prograde circle to stop.",
    },
    {
        "id": "M0.5", "short": "INERTIA", "title": "Main Drive, Acceleration, Inertia & Coasting",
        "hud_tier": 3, "target_id": "nav_buoy_alpha",
        "what": "Main Drive Throttle Arc & Predicted Trajectory",
        "measures": "Forward Epstein drive thrust and free-space Newtonian momentum.",
        "why": "In vacuum there is zero drag: cutting throttle lets you cruise indefinitely for free.",
        "action_kb": "Advance throttle (] or 1) past 28 m/s toward Buoy Alpha, then CUT [SPACE] and coast 4s.",
        "action_hotas": "Push Left VKB Omni-Throttle past 28 m/s, then pull Cut Guard and coast 4s.",
        "confirm": "SPEED >= 28 m/s · ZERO THROTTLE COAST 4.0s",
        "if_wrong": "Burning continuously toward a buoy wastes fuel and doubles stopping distance.",
    },
    {
        "id": "M0.6", "short": "DECOUPLE", "title": "Heading vs. Velocity Decoupling",
        "hud_tier": 3, "target_id": "nav_buoy_alpha",
        "what": "Nose-vs-Prograde Separation & PiP Orientation Ghost",
        "measures": "Angular separation between where you look (NOSE) and where you move (PROGRADE).",
        "why": "Mastering decoupled attitude is the foundation of every flip-and-burn manoeuvre.",
        "action_kb": "At 0% throttle while coasting, yaw >= 35 deg off Prograde and hold for 2.5s.",
        "action_hotas": "While coasting at 0% throttle, yaw Right VKB >= 35 deg off Prograde for 2.5s.",
        "confirm": "COASTING · NOSE-VELOCITY SEPARATION >= 35 deg (2.5s)",
        "if_wrong": "Firing main drive while turned sideways bends your path instead of braking.",
    },
    {
        "id": "M0.7", "short": "FLIP-BURN", "title": "180-Degree Flip-and-Burn & Controlled Braking",
        "hud_tier": 3, "target_id": "nav_buoy_alpha",
        "what": "Coral Retrograde (X), Emerald Lock Ring & Braking-Margin Ladder",
        "measures": "Exact aft braking axis and real stopping distance including flip time.",
        "why": "Spaceships brake by flipping tail-first and firing the main drive into their travel path.",
        "action_kb": "Rotate 180 deg onto Coral Retrograde [B or Arrows], burn tail-first, stop <= 150m of Buoy Alpha.",
        "action_hotas": "Flip 180 deg onto Coral Retrograde, advance throttle tail-first, cut <= 150m of Buoy Alpha.",
        "confirm": "TAIL-FIRST BURN · STOP < 1.2 m/s WITHIN 150m OF BUOY ALPHA",
        "if_wrong": "Overshot Buoy Alpha? No penalty—flip back, burn gently toward the buoy, flip & stop.",
    },
    {
        "id": "M0.8", "short": "RENDEZVOUS", "title": "Navigation, Target Acquisition & Relative Motion",
        "hud_tier": 4, "target_id": "buoy_beta",
        "what": "Unified 3D CIC Holotable (SHIP-REL / TGT-REL) & Course Plotter",
        "measures": "3D target bearing, elevation stem (+380m), and relative closing velocity.",
        "why": "Matching a moving target's velocity requires killing relative speed, not zeroing sector speed.",
        "action_kb": "Open 3D Holotable [\\], acquire BUOY_BETA, and match motion within 180m (< 2.0 m/s rel).",
        "action_hotas": "Plot or manually fly to moving BUOY_BETA (+380m) and match velocity (< 2.0 m/s rel).",
        "confirm": "WITHIN 180m OF BUOY_BETA · REL SPEED < 2.0 m/s",
        "if_wrong": "Check the solid upward stem (+380m) on the 3D Holotable so you pitch up to match altitude.",
    },
    {
        "id": "M0.9", "short": "THERMAL", "title": "Power Distribution, Thermal & Radiator Envelope",
        "hud_tier": 4, "target_id": "buoy_beta",
        "what": "Drive Thermal Gauge (K), Radiators & Engineering Power Bus",
        "measures": "Waste heat accumulated under sustained drive load vs radiator rejection.",
        "why": "Overheating derates braking thrust first, then trips drive banks offline.",
        "action_kb": "Burn hard to heat drive >= 365K, then open Engineering [F6] / COOL_PURGE to stabilize <= 345K.",
        "action_hotas": "Push sustained throttle >= 365K, then engage radiator cooling / purge below 345K.",
        "confirm": "THERMAL LOAD >= 365K · COOLED <= 345K WITHOUT TRIP",
        "if_wrong": "Hitting thermal trip cuts main drive until cooled and banks are reset.",
    },
    {
        "id": "M0.10", "short": "SENSORS", "title": "Passive/Active Sensors, Contacts & EMCON",
        "hud_tier": 4, "target_id": "drift_03",
        "what": "Sensor Mode (PASSIVE/ACTIVE), LIDAR Ping & CPA Collision Risk",
        "measures": "Thermal IR visibility, active radar lock resolution, and closest-approach risk.",
        "why": "Active radar resolves cold contacts like DRIFT_03, but broadcasts your location to hostiles.",
        "action_kb": "Pulse Active Sensor / LIDAR Ping (Ops [F7] or PING) to lock DRIFT_03, then return PASSIVE.",
        "action_hotas": "Trigger LIDAR Ping or Active Radar to lock DRIFT_03, then restore PASSIVE EMCON.",
        "confirm": "DRIFT_03 LOCKED · EMCON PASSIVE RESTORED · SAFE CPA",
        "if_wrong": "Watch TUG-12's dashed downward stem (-240m) and red CPA diamond to avoid collision.",
    },
    {
        "id": "M0.11", "short": "DOCKING", "title": "Rendezvous, Approach Corridor & Hard-Latch Docking",
        "hud_tier": 4, "target_id": "drydock_collar_02",
        "what": "Docking Alignment Scope & Final Approach Corridor",
        "measures": "Axial alignment, lateral offset, roll error, and terminal closing speed.",
        "why": "Hard-latch capture requires precision RCS alignment at < 0.6 m/s to avoid collar damage.",
        "action_kb": "Approach DRYDOCK_COLLAR_02 (manual or [I] DOCK_ALIGN), center box, press [L] to LATCH.",
        "action_hotas": "Align docking scope on DRYDOCK_COLLAR_02 at < 0.5 m/s and engage Hard Latch [L].",
        "confirm": "HARD LATCH ENGAGED · ZERO COLLAR DAMAGE",
        "if_wrong": "Approaching > 1.5 m/s inside 40m risks collar impact—pulse reverse RCS to slow.",
    },
    {
        "id": "M0.12", "short": "FAULT/SOS", "title": "Induced HUD Blackout & ShipOS Emergency Recovery",
        "hud_tier": 5, "target_id": "drydock_collar_02",
        "what": "ShipOS Emergency Backup Terminal & Bus Breaker Reset",
        "measures": "Low-level bus health when primary glass displays lose power.",
        "why": "ShipOS remains live on emergency battery so you can recover a dark cockpit under fire.",
        "action_kb": "HUD breaker tripped! Open ShipOS [~ or F1], run 'breaker hud reset' (or 'hud on'), damp drift.",
        "action_hotas": "Open ShipOS [~], restore HUD breaker ('hud on'), then null residual drift < 0.8 m/s.",
        "confirm": "HUD BUS RESTORED VIA SHIPOS · DRIFT DAMPED · CERTIFIED",
        "if_wrong": "Primary glass stays dark until you command ShipOS or Engineering to reset the HUD breaker.",
    },
)

GATE_IDS: tuple[str, ...] = tuple(g["id"] for g in SHAKEDOWN_GATES)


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
            self.progress_detail = "ALL 12 GATES CERTIFIED"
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
            self.progress_detail = f"HELM:{'OK' if owned else 'WAIT'} · NEUTRAL:{'OK' if neutral else 'CENTER'} · ARM:{'OK' if armed else 'SAFE'}"
            if owned and not neutral:
                self.coaching = {"code": "STICK_NOT_NEUTRAL", "severity": "CAUTION", "text": "Center sticks and release all thrust keys to verify neutral arming interlock."}
            if owned and neutral and armed:
                self._pass_current(ship, tick, events)

        elif gid == "M0.2":
            # Passes via explicit calibration ack, opening inspector/cal, or slewing nose >= 5 deg across laser target
            if self.experience_mode == "VETERAN" or self._cal_acked or rot_from_start_deg >= 5.0:
                self.progress = 1.0
                self.progress_detail = "OPTICS CALIBRATED"
                self._pass_current(ship, tick, events)
            else:
                self.progress = min(0.95, rot_from_start_deg / 5.0)
                self.progress_detail = f"SLEW {rot_from_start_deg:.1f}/5.0 deg OR CAL ACK"

        elif gid == "M0.3":
            if rot_from_start_deg >= 20.0:
                self._pyr_rotated = True
            if not ship.systems.sas_enabled:
                self._sas_off_ticks += 1
                if math.degrees(omega_norm) >= 45.0:
                    self.coaching = {"code": "UNDAMPED_SPIN", "severity": "CAUTION", "text": "High un-damped spin rate — tap [Y] (SAS ON) so RCS zeros your rotation."}
            elif self._pyr_rotated and self._sas_off_ticks >= 90 and omega_norm <= 0.03:
                self._damp_ticks += 1
            else:
                self._damp_ticks = 0
            p_rot = 1.0 if self._pyr_rotated else min(1.0, rot_from_start_deg / 20.0)
            p_raw = min(1.0, self._sas_off_ticks / 90.0)
            p_dmp = min(1.0, self._damp_ticks / 60.0)
            self.progress = (p_rot + p_raw + p_dmp) / 3.0
            self.progress_detail = f"ROT:{'OK' if self._pyr_rotated else f'{rot_from_start_deg:.0f}/20°'} · RAW:{min(1.5, self._sas_off_ticks / 60.0):.1f}/1.5s · DAMP:{self._damp_ticks / 60.0:.1f}/1.0s"
            if self._pyr_rotated and self._sas_off_ticks >= 90 and self._damp_ticks >= 60:
                self._pass_current(ship, tick, events)

        elif gid == "M0.4":
            if deliv >= 0.05:
                self.coaching = {"code": "USE_RCS_ONLY", "severity": "CAUTION", "text": "Cut main drive [SPACE] — this station-keeping gate uses pure 6-DOF RCS translation (W/A/S/D/R/F)."}
            if disp_from_start >= 8.0 and deliv < 0.02:
                self._rcs_shifted = True
            if self._rcs_shifted and speed <= 0.35 and deliv < 0.02:
                self._damp_ticks += 1
            else:
                self._damp_ticks = 0
            self.progress = 0.5 * min(1.0, disp_from_start / 8.0) + 0.5 * min(1.0, self._damp_ticks / 90.0)
            self.progress_detail = f"SHIFT:{disp_from_start:.1f}/8.0m · DRIFT:{speed:.2f} m/s ({self._damp_ticks / 60.0:.1f}/1.5s)"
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
                self.coaching = {"code": "CUT_TO_COAST", "severity": "INFO", "text": "Target cruise speed reached — press [SPACE] or 0% throttle to experience zero-fuel Newtonian coast."}
            self.progress = 0.5 * (1.0 if self._boost_reached else min(1.0, speed / 28.0)) + 0.5 * min(1.0, self._coast_ticks / 240.0)
            self.progress_detail = f"SPD:{speed:.1f}/28 m/s · COAST:{self._coast_ticks / 60.0:.1f}/4.0s"
            if self._boost_reached and self._coast_ticks >= 240:
                self._pass_current(ship, tick, events)

        elif gid == "M0.6":
            if deliv >= 0.05 and pro_err >= 25.0:
                self.coaching = {"code": "OFF_AXIS_BURN", "severity": "CAUTION", "text": "Thrusting sideways bends your trajectory — cut throttle [SPACE] to watch pure nose-vs-velocity decoupling."}
            if speed >= 20.0 and deliv < 0.02 and pro_err >= 35.0:
                self._decouple_ticks += 1
            else:
                self._decouple_ticks = 0
            self.progress = 0.4 * min(1.0, pro_err / 35.0) + 0.6 * min(1.0, self._decouple_ticks / 150.0)
            self.progress_detail = f"SEP:{pro_err:.0f}/35° · HOLD:{self._decouple_ticks / 60.0:.1f}/2.5s"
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
                    self.coaching = {"code": "OFF_RETRO_BURN", "severity": "CAUTION", "text": "Off-retrograde burn pushes sideways — center white NOSE inside Coral X before burning."}
            elif b_cls < -1.5 and self._min_buoy_range < 400.0 and b_dist > 150.0:
                self.sub_state = "OVERSHOOT_RECOVERY"
                self.coaching = {"code": "OVERSHOOT_RECOVERY", "severity": "CAUTION", "text": "Overshot Buoy Alpha — flip back toward Buoy Alpha, gentle 15 m/s return burn, then flip & stop."}
            elif b_dist <= 150.0 and b_spd <= 1.2:
                self._damp_ticks += 1
            else:
                self._damp_ticks = 0
            p_burn = min(1.0, self._retro_burn_ticks / 90.0)
            p_stop = 1.0 if (b_dist <= 150.0 and b_spd <= 1.2) else max(0.0, 1.0 - min(1.0, b_dist / 1200.0)) * 0.7
            self.progress = 0.45 * p_burn + 0.55 * p_stop
            self.progress_detail = f"RETRO:{self._retro_burn_ticks / 60.0:.1f}/1.5s · BUOY:{b_dist:.0f}m · SPD:{b_spd:.1f}m/s"
            if self._retro_burn_ticks >= 90 and b_dist <= 150.0 and b_spd <= 1.2:
                self._pass_current(ship, tick, events)

        elif gid == "M0.8":
            beta = next((c for c in contacts if c["id"] == "buoy_beta"), None)
            if beta is not None:
                dist_m, rel_spd, _ = ship.motion.relative(tuple(beta["position_m"]), tuple(beta.get("velocity_mps", ZERO)))
            else:
                dist_m, rel_spd = 0.0, speed
            if dist_m <= 180.0 and rel_spd <= 2.0:
                self._damp_ticks += 1
            else:
                self._damp_ticks = 0
            p_rng = 1.0 if dist_m <= 180.0 else max(0.0, 1.0 - (dist_m - 180.0) / 3000.0)
            p_vel = 1.0 if rel_spd <= 2.0 else max(0.0, 1.0 - (rel_spd - 2.0) / 40.0)
            self.progress = 0.6 * p_rng + 0.4 * p_vel
            self.progress_detail = f"BUOY_BETA:{dist_m:.0f}/180m · VREL:{rel_spd:.1f}/2.0 m/s"
            if dist_m <= 180.0 and rel_spd <= 2.0 and self._damp_ticks >= 30:
                self._pass_current(ship, tick, events)

        elif gid == "M0.9":
            temp_k = float(ship.systems.drive_temp_k)
            self._heat_peak_k = max(self._heat_peak_k, temp_k)
            if ship.systems.thermal_trip:
                self.coaching = {"code": "THERMAL_TRIP", "severity": "WARNING", "text": "Thermal trip triggered! Cut throttle, deploy radiators, set COOL_PURGE, and reset drive bank."}
            elif self._heat_peak_k >= 365.0:
                if temp_k <= 345.0 and ship.systems.radiator_deployed and not ship.systems.thermal_trip:
                    self._cool_ticks += 1
                else:
                    self._cool_ticks = 0
                    self.coaching = {"code": "COOL_DRIVE", "severity": "INFO", "text": "Heat envelope reached — cut drive & deploy radiators / COOL_PURGE [F6] to cool below 345 K."}
            p_heat = min(1.0, max(0.0, (self._heat_peak_k - 300.0) / 65.0))
            p_cool = min(1.0, self._cool_ticks / 60.0) if self._heat_peak_k >= 365.0 else 0.0
            self.progress = 0.5 * p_heat + 0.5 * p_cool
            self.progress_detail = f"PEAK:{self._heat_peak_k:.0f}/365K · NOW:{temp_k:.0f}K (COOL <345K)"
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
                self.coaching = {"code": "TRAFFIC_CPA", "severity": "WARNING", "text": "Close traffic proximity to TUG-12 — apply lateral RCS separation."}
            done = (1 if self._active_sensor_used else 0) + (1 if self._drift_locked else 0) + (1 if (self._drift_locked and emcon_ok) else 0)
            self.progress = done / 3.0
            self.progress_detail = f"PING/ACT:{'OK' if self._active_sensor_used else 'WAIT'} · DRIFT_03:{'LOCK' if self._drift_locked else 'SCAN'} · PASSIVE:{'OK' if emcon_ok else 'RESTORE'}"
            if self._active_sensor_used and self._drift_locked and emcon_ok:
                self._pass_current(ship, tick, events)

        elif gid == "M0.11":
            if ship.docking.latched:
                self.progress = 1.0
                self.progress_detail = "HARD LATCH VERIFIED"
                self._pass_current(ship, tick, events)
            else:
                berth = ship.docking.berth
                if berth is not None:
                    b_dist, b_spd, b_cls = ship.motion.relative(berth.position_m, berth.velocity_mps)
                else:
                    b_dist, b_spd, b_cls = 999.0, speed, 0.0
                if b_dist <= 60.0 and b_cls > 1.5:
                    self.coaching = {"code": "FAST_DOCK_APPROACH", "severity": "WARNING", "text": "Closing too fast inside 60m — pulse reverse RCS to drop below 0.5 m/s before latching."}
                self.progress = 0.0 if b_dist > 1000.0 else max(0.05, 1.0 - (b_dist / 1000.0)) * 0.9
                self.progress_detail = f"COLLAR:{b_dist:.0f}m · SPD:{b_spd:.2f} m/s · PRESS [L] IN CORRIDOR"

        elif gid == "M0.12":
            if not self._fault_injected:
                self._fault_injected = True
                if ship.docking.latched:
                    ship.docking.undock()
                ship.systems.hud_bus_online = False
                if speed < 1.2:
                    # Gentle residual drift so player proves control after restoring HUD via ShipOS
                    ship.motion.velocity = (ship.motion.velocity[0] + 1.8, ship.motion.velocity[1] + 0.6, ship.motion.velocity[2])
                ship.add_alert(tick, "CRITICAL", "SHK_HUD_TRIP", "COMMISSIONING FAULT: HUD BUS TRIPPED — RESTORE VIA SHIPOS")
                events.append(ship.event(tick, "shakedown_fault_injected", extra={"fault": "hud_bus_trip"}))
            if not ship.systems.hud_bus_online:
                self._blackout_ticks += 1
                if self._blackout_ticks >= 360:
                    self.coaching = {"code": "HUD_BLACKOUT_HINT", "severity": "WARNING", "text": "Primary HUD offline — press [~] or [F1] to open ShipOS and run 'breaker hud reset' or 'hud on'."}
            else:
                self._fault_restored = True
                if speed <= 0.8:
                    self._final_damp_ticks += 1
                else:
                    self._final_damp_ticks = 0
                    if not ship.pilot.armed:
                        self.coaching = {"code": "REARM_AFTER_FAULT", "severity": "INFO", "text": "HUD restored! Re-arm [ENTER] and zero drift with RCS (or engage [X] KILL VELOCITY)."}
            self.progress = (0.5 if self._fault_restored else 0.1) + (0.5 * min(1.0, self._final_damp_ticks / 90.0) if self._fault_restored else 0.0)
            self.progress_detail = f"HUD BUS:{'ONLINE' if self._fault_restored else 'OFFLINE (~ SHIPOS)'} · DRIFT:{speed:.2f}/0.8 m/s"
            if self._fault_restored and self._final_damp_ticks >= 90:
                self._pass_current(ship, tick, events)

    def snapshot_dict(self) -> dict:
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
            "guide": {
                "what": g["what"],
                "measures": g["measures"],
                "why": g["why"],
                "action_kb": g["action_kb"],
                "action_hotas": g["action_hotas"],
                "confirm": g["confirm"],
                "if_wrong": g["if_wrong"],
            },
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
