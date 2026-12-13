"""Physical ballistic rotary point-defense turrets, hull firing arcs, and strafe control."""

from __future__ import annotations

from dataclasses import dataclass
import math

from .motion import ZERO, add, angle_between_vectors, clamp, dot, norm, normalize, rotate, rotate_inv, scale, sub
from .policy import ballistic_lead_position


VALID_PDC_MODES = frozenset({"HOLD", "INTERCEPT", "STRAFE", "BOTH"})

PDC_INTERCEPT_RANGE_M = 900.0
PDC_STRAFE_RANGE_M = 1500.0
PDC_TRACER_SPEED_MPS = 2400.0
PDC_SLEW_RATE_DEG_S = 240.0
PDC_FIRE_CONE_DEG = 8.0
PDC_ARC_COS_LIMIT = -0.15


def _rotate_toward(cur: tuple[float, float, float], target: tuple[float, float, float], max_step_rad: float) -> tuple[tuple[float, float, float], float]:
    """Rotate unit vector `cur` toward `target` by up to `max_step_rad`; return (new_unit, remaining_deg)."""
    cur_u = normalize(cur, fallback=(1.0, 0.0, 0.0))
    tgt_u = normalize(target, fallback=(1.0, 0.0, 0.0))
    ang = angle_between_vectors(cur_u, tgt_u)
    if ang <= max_step_rad or ang <= 1e-6:
        return tgt_u, 0.0
    d = clamp(dot(cur_u, tgt_u), -1.0, 1.0)
    if ang >= math.pi - 1e-4:
        basis = (0.0, 1.0, 0.0) if abs(cur_u[1]) < 0.9 else (0.0, 0.0, 1.0)
        ortho = normalize(sub(basis, scale(cur_u, dot(basis, cur_u))), fallback=(0.0, 0.0, 1.0))
    else:
        ortho = normalize(sub(tgt_u, scale(cur_u, d)), fallback=(0.0, 1.0, 0.0))
    stepped = normalize(add(scale(cur_u, math.cos(max_step_rad)), scale(ortho, math.sin(max_step_rad))))
    return stepped, math.degrees(ang - max_step_rad)


def _apply_flak_jitter(aim_world: tuple[float, float, float], seed: int, tick: int, seq: int, max_rad: float = 0.008) -> tuple[float, float, float]:
    """Deterministic micro-dispersion perpendicular to `aim_world` for tracer & strafe spread."""
    base = normalize(aim_world, fallback=(1.0, 0.0, 0.0))
    ref = (0.0, 1.0, 0.0) if abs(base[1]) < 0.9 else (0.0, 0.0, 1.0)
    u = normalize(sub(ref, scale(base, dot(ref, base))), fallback=(0.0, 1.0, 0.0))
    # Cross product base x u
    v = normalize((
        base[1] * u[2] - base[2] * u[1],
        base[2] * u[0] - base[0] * u[2],
        base[0] * u[1] - base[1] * u[0],
    ), fallback=(0.0, 0.0, 1.0))
    phase = (int(seed) + 3) * 1.37 + int(tick) * 0.73 + int(seq) * 2.11
    j_u = math.sin(phase) * max_rad
    j_v = math.cos(phase * 1.61) * max_rad
    return normalize(add(base, add(scale(u, j_u), scale(v, j_v))), fallback=base)


@dataclass
class PdcTurret:
    mount_id: str
    normal_body: tuple[float, float, float]
    aim_body: tuple[float, float, float] = (1.0, 0.0, 0.0)
    cooldown_ticks: int = 0
    burst_ticks: int = 0
    last_target_id: str | None = None
    last_status: str = "IDLE"

    def snapshot_dict(self) -> dict[str, object]:
        return {
            "mount_id": self.mount_id,
            "normal_body": [round(float(c), 3) for c in self.normal_body],
            "aim_body": [round(float(c), 3) for c in self.aim_body],
            "cooldown_ticks": int(self.cooldown_ticks),
            "burst_ticks": int(self.burst_ticks),
            "last_target_id": self.last_target_id,
            "status": self.last_status,
        }

    def export_state(self) -> dict[str, object]:
        return {
            "mount_id": self.mount_id,
            "normal_body": [float(c) for c in self.normal_body],
            "aim_body": [float(c) for c in self.aim_body],
            "cooldown_ticks": int(self.cooldown_ticks),
            "burst_ticks": int(self.burst_ticks),
            "last_target_id": self.last_target_id,
            "last_status": self.last_status,
        }

    def restore_state(self, state: dict[str, object]) -> None:
        aim = state.get("aim_body")
        if isinstance(aim, (list, tuple)) and len(aim) == 3:
            self.aim_body = normalize(tuple(float(x) for x in aim), fallback=(1.0, 0.0, 0.0))
        self.cooldown_ticks = max(0, int(state.get("cooldown_ticks", 0)))
        self.burst_ticks = max(0, int(state.get("burst_ticks", 0)))
        tid = state.get("last_target_id")
        self.last_target_id = str(tid) if tid is not None else None
        self.last_status = str(state.get("last_status", "IDLE"))


class PdcBattery:
    """Hull-mounted rotary PDC array enforcing physical mounting cones, slew limits, and tracer rounds."""

    def __init__(self, turret_count: int = 1):
        count = max(0, int(turret_count))
        if count == 0:
            self.turrets: list[PdcTurret] = []
        elif count == 1:
            self.turrets = [PdcTurret("dorsal", (0.0, 0.0, 1.0))]
        elif count == 2:
            self.turrets = [
                PdcTurret("dorsal", (0.0, 0.0, 1.0)),
                PdcTurret("ventral", (0.0, 0.0, -1.0)),
            ]
        elif count == 3:
            self.turrets = [
                PdcTurret("dorsal_fore", normalize((0.15, 0.0, 1.0))),
                PdcTurret("dorsal_aft", normalize((-0.15, 0.0, 1.0))),
                PdcTurret("ventral", (0.0, 0.0, -1.0)),
            ]
        else:
            self.turrets = [
                PdcTurret("dorsal_fore", normalize((0.15, 0.0, 1.0))),
                PdcTurret("dorsal_aft", normalize((-0.15, 0.0, 1.0))),
                PdcTurret("ventral_fore", normalize((0.15, 0.0, -1.0))),
                PdcTurret("ventral_aft", normalize((-0.15, 0.0, -1.0))),
            ]
        self.mode = "INTERCEPT"
        self.last_status = "nominal"
        self.blind_arc_active = False

    def set_mode(self, mode: str) -> str:
        upper = str(mode).upper()
        if upper not in VALID_PDC_MODES:
            raise ValueError(f"unknown_pdc_mode:{mode}")
        self.mode = upper
        self.last_status = f"mode:{upper.lower()}"
        return self.mode

    def operational_turrets(self, subsystems) -> list[PdcTurret]:
        if not self.turrets:
            return []
        if subsystems is None:
            return list(self.turrets)
        pd_status = subsystems.node("pd_turret").status
        if pd_status in ("OFFLINE", "DESTROYED"):
            for t in self.turrets:
                t.last_status = "OFFLINE"
            return []
        if pd_status == "DEGRADED" and len(self.turrets) >= 2:
            keep = max(1, len(self.turrets) // 2)
            for t in self.turrets[keep:]:
                t.last_status = "OFFLINE"
            return list(self.turrets[:keep])
        return list(self.turrets)

    @staticmethod
    def in_arc(turret: PdcTurret, dir_body: tuple[float, float, float]) -> bool:
        d_u = normalize(dir_body, fallback=(1.0, 0.0, 0.0))
        return dot(d_u, turret.normal_body) >= PDC_ARC_COS_LIMIT

    @staticmethod
    def slew_toward(turret: PdcTurret, dir_body: tuple[float, float, float], dt: float) -> float:
        max_step = math.radians(PDC_SLEW_RATE_DEG_S) * max(0.0, float(dt))
        new_aim, rem_deg = _rotate_toward(turret.aim_body, dir_body, max_step)
        turret.aim_body = new_aim
        return rem_deg

    def step(
        self,
        dt: float,
        tick: int,
        motion,
        systems,
        subsystems,
        policy,
        tracks: dict,
        salvos: list,
        *,
        ship_id: str,
        faction: str,
        seed: int = 0,
        target_subsystem: str | None = None,
        gravity_sources=(),
        projectiles=(),
    ) -> tuple[list[dict], list[dict]]:
        events: list[dict] = []
        spawned_projectiles: list[dict] = []
        self.blind_arc_active = False

        for t in self.turrets:
            if t.cooldown_ticks > 0:
                t.cooldown_ticks -= 1
            if t.burst_ticks > 0:
                t.burst_ticks -= 1

        if policy.policy == "SILENT_COAST" or self.mode == "HOLD":
            for t in self.turrets:
                if t.last_status != "OFFLINE":
                    t.last_status = "HOLD" if self.mode == "HOLD" else "IDLE"
            self.last_status = "hold" if self.mode == "HOLD" else "silent"
            return events, spawned_projectiles

        op_turrets = self.operational_turrets(subsystems)
        if not op_turrets:
            self.last_status = "pdc_offline"
            return events, spawned_projectiles

        busy_intercept: set[str] = set()

        # 1. Point-defense salvo & unguided rocket interception (physical hull arc + slew limits)
        if self.mode in ("INTERCEPT", "BOTH") and policy.policy in ("DEFEND_POINT", "ENGAGE_AUTHORIZED"):
            incoming = [
                s for s in salvos
                if s.get("active", True) and norm(sub(tuple(s["position_m"]), motion.position)) <= PDC_INTERCEPT_RANGE_M
            ] + [
                p for p in projectiles
                if p.get("active", True)
                and p.get("kind") == "rocket"
                and p.get("owner_ship") != ship_id
                and p.get("faction") != faction
                and norm(sub(tuple(p["position_m"]), motion.position)) <= PDC_INTERCEPT_RANGE_M
            ]
            incoming.sort(key=lambda s: norm(sub(tuple(s["position_m"]), motion.position)))
            if incoming:
                nearest = incoming[0]
                rel_world = sub(tuple(nearest["position_m"]), motion.position)
                dir_body = normalize(rotate_inv(motion.q, rel_world), fallback=(1.0, 0.0, 0.0))
                in_arc_list = [t for t in op_turrets if self.in_arc(t, dir_body)]
                if not in_arc_list:
                    self.blind_arc_active = True
                    self.last_status = "blind_arc"
                    policy.last_status = "pdc_blind_arc"
                    for t in op_turrets:
                        t.last_status = "BLIND_ARC"
                else:
                    turret = min(in_arc_list, key=lambda t: angle_between_vectors(t.aim_body, dir_body))
                    busy_intercept.add(turret.mount_id)
                    err_deg = self.slew_toward(turret, dir_body, dt)
                    if err_deg > PDC_FIRE_CONE_DEG:
                        turret.last_status = "SLEWING"
                        turret.last_target_id = nearest["id"]
                        self.last_status = "slewing"
                    elif turret.cooldown_ticks == 0:
                        if systems.pd_ammo <= 0:
                            policy.last_status = "out_of_ammo"
                            self.last_status = "out_of_ammo"
                            turret.last_status = "DRY"
                        elif systems.pd_capacitor_mj < 2.0:
                            policy.last_status = "capacitor_low"
                            self.last_status = "capacitor_low"
                            turret.last_status = "LOW_CAP"
                        else:
                            systems.pd_ammo -= 1
                            systems.pd_capacitor_mj -= 2.0
                            turret.cooldown_ticks = 30
                            turret.burst_ticks = 12
                            turret.last_status = "FIRING"
                            turret.last_target_id = nearest["id"]
                            nearest["active"] = False
                            policy.shots_fired += 1
                            policy.intercepts += 1
                            policy.last_status = "pd_intercept"
                            self.last_status = "pd_intercept"
                            events.append({"reason": "pd_intercept", "salvo_id": nearest["id"], "mount_id": turret.mount_id})
                            aim_world = rotate(motion.q, turret.aim_body)
                            tracer_dir = _apply_flak_jitter(aim_world, seed, tick, policy.shots_fired, max_rad=0.005)
                            spawned_projectiles.append({
                                "kind": "pdc_tracer",
                                "owner_ship": ship_id,
                                "faction": faction,
                                "position_m": list(motion.position),
                                "velocity_mps": list(add(motion.velocity, scale(tracer_dir, PDC_TRACER_SPEED_MPS))),
                                "ttl": 8,
                                "damage": 0.0,
                                "target_subsystem": None,
                                "active": True,
                            })

        # 2. Close-range offensive rotary PDC strafe (< 1.5 km) against locked hostiles
        if self.mode in ("STRAFE", "BOTH"):
            free_turrets = [t for t in op_turrets if t.mount_id not in busy_intercept]
            tid = None
            pref = policy.target_id
            if pref and pref in tracks:
                tr = tracks[pref]
                if not tr.get("lost") and tr.get("hostile") and tr.get("lock_quality") == "LOCKED" and (tr.get("range_m") or 99999.0) <= PDC_STRAFE_RANGE_M:
                    tid = pref
            if tid is None:
                cands = [
                    (tr.get("range_m", 99999.0), cid)
                    for cid, tr in tracks.items()
                    if not tr.get("lost") and tr.get("hostile") and tr.get("lock_quality") == "LOCKED" and (tr.get("range_m") or 99999.0) <= PDC_STRAFE_RANGE_M
                ]
                if cands:
                    cands.sort()
                    tid = cands[0][1]

            if tid and free_turrets:
                tr = tracks[tid]
                t_pos = tuple(tr["position_m"])
                t_vel = tuple(tr.get("velocity_mps") or ZERO)
                lead_pos = ballistic_lead_position(
                    motion.position, motion.velocity, t_pos, t_vel, PDC_TRACER_SPEED_MPS, gravity_sources=gravity_sources,
                )
                rel_lead = sub(lead_pos, motion.position)
                dir_body = normalize(rotate_inv(motion.q, rel_lead), fallback=(1.0, 0.0, 0.0))
                in_arc_list = [t for t in free_turrets if self.in_arc(t, dir_body)]
                if not in_arc_list:
                    self.blind_arc_active = True
                    if self.last_status == "nominal":
                        self.last_status = "blind_arc"
                else:
                    turret = min(in_arc_list, key=lambda t: angle_between_vectors(t.aim_body, dir_body))
                    err_deg = self.slew_toward(turret, dir_body, dt)
                    if err_deg > PDC_FIRE_CONE_DEG:
                        turret.last_status = "SLEWING"
                        turret.last_target_id = tid
                    elif turret.cooldown_ticks == 0:
                        if systems.pd_ammo >= 1 and systems.pd_capacitor_mj >= 0.6:
                            systems.pd_ammo -= 1
                            systems.pd_capacitor_mj -= 0.6
                            turret.cooldown_ticks = 10
                            turret.burst_ticks = 10
                            turret.last_status = "FIRING"
                            turret.last_target_id = tid
                            policy.shots_fired += 1
                            self.last_status = "pdc_strafe"
                            aim_world = rotate(motion.q, turret.aim_body)
                            shot_dir = _apply_flak_jitter(aim_world, seed, tick, policy.shots_fired, max_rad=0.008)
                            spawned_projectiles.append({
                                "kind": "pdc_round",
                                "owner_ship": ship_id,
                                "faction": faction,
                                "position_m": list(motion.position),
                                "velocity_mps": list(add(motion.velocity, scale(shot_dir, PDC_TRACER_SPEED_MPS))),
                                "ttl": 45,
                                "damage": 0.14,
                                "target_subsystem": target_subsystem or "radiators",
                                "active": True,
                            })
                            events.append({"reason": "pdc_strafe", "target_id": tid, "mount_id": turret.mount_id})
                        elif systems.pd_ammo <= 0:
                            turret.last_status = "DRY"
                        else:
                            turret.last_status = "LOW_CAP"

        if not busy_intercept and self.last_status not in ("blind_arc", "slewing", "pdc_intercept", "pdc_strafe", "out_of_ammo", "capacitor_low"):
            for t in op_turrets:
                if t.burst_ticks == 0 and t.last_status not in ("BLIND_ARC", "OFFLINE", "DRY", "LOW_CAP"):
                    t.last_status = "READY"
            self.last_status = "nominal"

        return events, spawned_projectiles

    def snapshot_dict(self) -> dict[str, object]:
        return {
            "pdc_mode": self.mode,
            "pdc_status": self.last_status,
            "pdc_blind_arc": bool(self.blind_arc_active),
            "pdc_turrets": [t.snapshot_dict() for t in self.turrets],
        }

    def export_state(self) -> dict[str, object]:
        return {
            "mode": self.mode,
            "last_status": self.last_status,
            "blind_arc_active": bool(self.blind_arc_active),
            "turrets": [t.export_state() for t in self.turrets],
        }

    def restore_state(self, state: dict[str, object]) -> None:
        if not isinstance(state, dict):
            return
        mode = str(state.get("mode", "INTERCEPT")).upper()
        self.mode = mode if mode in VALID_PDC_MODES else "INTERCEPT"
        self.last_status = str(state.get("last_status", "nominal"))
        self.blind_arc_active = bool(state.get("blind_arc_active", False))
        saved_turrets = state.get("turrets", ())
        if isinstance(saved_turrets, list):
            by_id = {str(item.get("mount_id")): item for item in saved_turrets if isinstance(item, dict)}
            for t in self.turrets:
                if t.mount_id in by_id:
                    t.restore_state(by_id[t.mount_id])
