"""Physical ballistic rotary point-defense turrets, hull firing arcs, and strafe control."""

from __future__ import annotations

from dataclasses import dataclass
import math

from .motion import ZERO, add, angle_between_vectors, clamp, dot, norm, normalize, rotate, rotate_inv, scale, sub
from .policy import ballistic_lead_position


VALID_PDC_MODES = frozenset({"HOLD", "INTERCEPT", "STRAFE", "BOTH"})

PDC_INTERCEPT_RANGE_M = 900.0
PDC_MANUAL_FLAK_RANGE_M = 1150.0
PDC_STRAFE_RANGE_M = 1500.0
PDC_TRACER_SPEED_MPS = 2400.0
PDC_SLEW_RATE_DEG_S = 240.0
PDC_FIRE_CONE_DEG = 8.0
PDC_ARC_COS_LIMIT = -0.15


def _pdc_hit_roll(seed: int, tick: int, shot_seq: int, salvo_id: str) -> float:
    """Process-independent deterministic pseudo-random roll in [0.0, 1.0) for PDC hit solutions."""
    acc = (int(seed) * 1103515245 + int(tick) * 2654435761 + int(shot_seq) * 40503) & 0xFFFFFFFF
    for idx, ch in enumerate(str(salvo_id)):
        acc = (acc ^ ((ord(ch) + idx * 31) * 2246822519)) & 0xFFFFFFFF
        acc = ((acc << 13) | (acc >> 19)) & 0xFFFFFFFF
    acc = (acc * 1664525 + 1013904223) & 0xFFFFFFFF
    return (acc & 0xFFFFFF) / float(0x1000000)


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

    def __init__(self, turret_count: int = 1, pdc_spec: dict | None = None):
        spec = pdc_spec if isinstance(pdc_spec, dict) else {}
        self.pdc_id: str = str(spec.get("pdc_id", ""))
        self.intercept_range_m: float = float(spec.get("intercept_range_m", PDC_INTERCEPT_RANGE_M))
        self.manual_flak_range_m: float = float(spec.get("manual_flak_range_m", PDC_MANUAL_FLAK_RANGE_M))
        self.strafe_range_m: float = float(spec.get("strafe_range_m", PDC_STRAFE_RANGE_M))
        self.tracer_speed_mps: float = float(spec.get("tracer_speed_mps", PDC_TRACER_SPEED_MPS))
        self.slew_rate_deg_s: float = float(spec.get("slew_rate_deg_s", PDC_SLEW_RATE_DEG_S))
        self.fire_cone_deg: float = float(spec.get("fire_cone_deg", PDC_FIRE_CONE_DEG))
        self.arc_cos_limit: float = float(spec.get("arc_cos_limit", PDC_ARC_COS_LIMIT))
        self.strafe_damage: float = float(spec.get("strafe_damage", 0.14))

        count = max(0, int(turret_count))
        custom_normals = spec.get("turret_normals")
        if count == 0:
            self.turrets: list[PdcTurret] = []
        elif isinstance(custom_normals, list) and custom_normals:
            self.turrets = [
                PdcTurret(
                    f"mount_{idx + 1}",
                    normalize(tuple(float(c) for c in custom_normals[idx % len(custom_normals)]), fallback=(0.0, 0.0, 1.0)),
                )
                for idx in range(count)
            ]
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
            extra_mounts = (
                ("port_dorsal", (0.0, 1.0, 0.35)),
                ("starboard_dorsal", (0.0, -1.0, 0.35)),
                ("port_ventral", (0.0, 1.0, -0.35)),
                ("starboard_ventral", (0.0, -1.0, -0.35)),
            )
            for idx in range(4, min(8, count)):
                mid, nvec = extra_mounts[idx - 4]
                self.turrets.append(PdcTurret(mid, normalize(nvec)))
        self.mode = "INTERCEPT"
        self.last_status = "nominal"
        self.blind_arc_active = False
        self.priority_target_id: str | None = None
        self.last_intercept_prob: float | None = None
        self._manual_burst_requested: bool = False
        self._manual_burst_target: str | None = None

    def set_mode(self, mode: str) -> str:
        upper = str(mode).upper()
        if upper not in VALID_PDC_MODES:
            raise ValueError(f"unknown_pdc_mode:{mode}")
        self.mode = upper
        self.last_status = f"mode:{upper.lower()}"
        return self.mode

    def set_priority_target(self, target_id: str | None) -> str | None:
        raw = str(target_id or "").strip()
        if not raw or raw.lower() in ("none", "clear", "auto"):
            self.priority_target_id = None
        else:
            self.priority_target_id = raw
        return self.priority_target_id

    def request_manual_burst(self, target_id: str | None = None) -> None:
        raw = str(target_id or "").strip()
        self._manual_burst_requested = True
        self._manual_burst_target = raw if raw and raw.lower() not in ("none", "auto") else None

    @staticmethod
    def compute_intercept_prob(
        motion,
        threat: dict,
        *,
        jammed: bool = False,
        intercept_range_m: float = PDC_INTERCEPT_RANGE_M,
    ) -> float:
        """Compute deterministic rotary PDC single-burst hit probability [0.28, 0.96]."""
        spos = tuple(threat["position_m"])
        svel = tuple(threat.get("velocity_mps") or ZERO)
        rel = sub(spos, motion.position)
        rng = max(1.0, norm(rel))
        r_hat = normalize(rel, fallback=(1.0, 0.0, 0.0))
        rel_v = sub(svel, motion.velocity)
        v_close = max(0.0, -dot(rel_v, r_hat))
        v_rad = scale(r_hat, dot(rel_v, r_hat))
        v_perp = norm(sub(rel_v, v_rad))
        omega_cross = v_perp / max(90.0, rng)
        prob = (
            0.90
            - 0.08 * clamp(rng / max(1.0, float(intercept_range_m)), 0.0, 1.0)
            - 0.16 * clamp(v_close / 900.0, 0.0, 1.0)
            - 0.34 * clamp(omega_cross / 1.2, 0.0, 1.0)
        )
        if threat.get("variant") == "smart":
            prob -= 0.10
        if jammed:
            prob -= 0.16
        return round(clamp(prob, 0.28, 0.96), 2)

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
    def in_arc(turret: PdcTurret, dir_body: tuple[float, float, float], *, arc_cos_limit: float = PDC_ARC_COS_LIMIT) -> bool:
        d_u = normalize(dir_body, fallback=(1.0, 0.0, 0.0))
        return dot(d_u, turret.normal_body) >= float(arc_cos_limit)

    @staticmethod
    def slew_toward(
        turret: PdcTurret,
        dir_body: tuple[float, float, float],
        dt: float,
        *,
        slew_rate_deg_s: float = PDC_SLEW_RATE_DEG_S,
    ) -> float:
        max_step = math.radians(float(slew_rate_deg_s)) * max(0.0, float(dt))
        new_aim, rem_deg = _rotate_toward(turret.aim_body, dir_body, max_step)
        turret.aim_body = new_aim
        return rem_deg

    def _spawn_tracer_burst(
        self,
        spawned_projectiles: list[dict],
        motion,
        aim_world: tuple[float, float, float],
        *,
        ship_id: str,
        faction: str,
        seed: int,
        tick: int,
        shot_seq: int,
        count: int = 3,
        kind: str = "pdc_tracer",
        ttl: int = 12,
        damage: float = 0.0,
        target_subsystem: str | None = None,
        max_rad: float = 0.007,
        muzzle_offset_m: float = 16.0,
    ) -> None:
        base_off = max(12.0, float(muzzle_offset_m)) if kind == "pdc_tracer" else max(4.0, min(14.0, float(muzzle_offset_m) * 0.5))
        for idx in range(count):
            t_dir = _apply_flak_jitter(aim_world, seed, tick, shot_seq * 7 + idx, max_rad=max_rad)
            # Clear 1:1 hull geometry cleanly so tracer streams never spawn inside cockpit glass
            pos = add(motion.position, scale(t_dir, base_off + idx * 14.0))
            spawned_projectiles.append({
                "kind": kind,
                "owner_ship": ship_id,
                "faction": faction,
                "position_m": list(pos),
                "velocity_mps": list(add(motion.velocity, scale(t_dir, self.tracer_speed_mps))),
                "ttl": ttl,
                "damage": damage,
                "target_subsystem": target_subsystem,
                "active": True,
            })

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
        jammed: bool = False,
        muzzle_offset_m: float = 16.0,
    ) -> tuple[list[dict], list[dict]]:
        events: list[dict] = []
        spawned_projectiles: list[dict] = []
        self.blind_arc_active = False

        for t in self.turrets:
            if t.cooldown_ticks > 0:
                t.cooldown_ticks -= 1
            if t.burst_ticks > 0:
                t.burst_ticks -= 1

        if self.priority_target_id:
            active_ids = {str(s.get("id")) for s in salvos if s.get("active", True)} | {
                str(p.get("id")) for p in projectiles if p.get("active", True) and p.get("kind") == "rocket"
            }
            if self.priority_target_id not in active_ids:
                self.priority_target_id = None

        manual_req = self._manual_burst_requested
        manual_tgt = self._manual_burst_target
        self._manual_burst_requested = False
        self._manual_burst_target = None

        if policy.policy == "SILENT_COAST":
            for t in self.turrets:
                if t.last_status != "OFFLINE":
                    t.last_status = "IDLE"
            self.last_status = "silent"
            self.last_intercept_prob = None
            return events, spawned_projectiles

        op_turrets = self.operational_turrets(subsystems)
        if not op_turrets:
            self.last_status = "pdc_offline"
            self.last_intercept_prob = None
            return events, spawned_projectiles

        busy_intercept: set[str] = set()

        # 0. Direct manual PDC flak / CQB burst (overrides HOLD and TRACK_ONLY standby when ordered)
        if manual_req:
            flak_cands = [
                s for s in salvos
                if s.get("active", True) and norm(sub(tuple(s["position_m"]), motion.position)) <= self.manual_flak_range_m
            ] + [
                p for p in projectiles
                if p.get("active", True)
                and p.get("kind") == "rocket"
                and p.get("owner_ship") != ship_id
                and p.get("faction") != faction
                and norm(sub(tuple(p["position_m"]), motion.position)) <= self.manual_flak_range_m
            ]
            pref_flak = manual_tgt or self.priority_target_id
            flak_cands.sort(key=lambda s: (0 if str(s.get("id")) == pref_flak else 1, norm(sub(tuple(s["position_m"]), motion.position))))

            if flak_cands:
                tgt = flak_cands[0]
                rel_world = sub(tuple(tgt["position_m"]), motion.position)
                dir_body = normalize(rotate_inv(motion.q, rel_world), fallback=(1.0, 0.0, 0.0))
                in_arc_list = [t for t in op_turrets if self.in_arc(t, dir_body, arc_cos_limit=self.arc_cos_limit)]
                if not in_arc_list:
                    self.blind_arc_active = True
                    self.last_status = "blind_arc"
                    policy.last_status = "pdc_blind_arc"
                elif systems.pd_ammo < 2:
                    self.last_status = "out_of_ammo"
                    policy.last_status = "out_of_ammo"
                elif systems.pd_capacitor_mj < 1.2:
                    self.last_status = "capacitor_low"
                    policy.last_status = "capacitor_low"
                else:
                    turret = min(in_arc_list, key=lambda t: angle_between_vectors(t.aim_body, dir_body))
                    turret.aim_body = dir_body
                    busy_intercept.add(turret.mount_id)
                    systems.pd_ammo -= 2
                    systems.pd_capacitor_mj -= 1.2
                    turret.cooldown_ticks = 12
                    turret.burst_ticks = 12
                    turret.last_status = "FIRING"
                    turret.last_target_id = str(tgt.get("id"))
                    policy.shots_fired += 1
                    aim_world = rotate(motion.q, turret.aim_body)
                    self._spawn_tracer_burst(
                        spawned_projectiles, motion, aim_world,
                        ship_id=ship_id, faction=faction, seed=seed, tick=tick,
                        shot_seq=policy.shots_fired, count=3, kind="pdc_tracer", ttl=12, max_rad=0.008,
                        muzzle_offset_m=muzzle_offset_m,
                    )
                    prob = round(min(0.96, self.compute_intercept_prob(motion, tgt, jammed=jammed, intercept_range_m=self.intercept_range_m) + 0.12), 2)
                    self.last_intercept_prob = prob
                    hp = int(tgt.get("pdc_hp", 1))
                    hit = True if hp <= 1 else (_pdc_hit_roll(seed, tick, policy.shots_fired, str(tgt.get("id"))) <= prob)
                    events.append({"reason": "pdc_manual_burst", "target_id": tgt.get("id"), "mount_id": turret.mount_id, "mode": "flak"})
                    if hit:
                        hp -= 1
                        tgt["pdc_hp"] = max(0, hp)
                        if hp <= 0:
                            tgt["active"] = False
                            policy.intercepts += 1
                            policy.last_status = "pd_intercept"
                            self.last_status = "pd_intercept"
                            events.append({"reason": "pd_intercept", "salvo_id": tgt["id"], "mount_id": turret.mount_id, "prob": prob, "manual": True})
                        else:
                            policy.last_status = "pdc_flak_hit"
                            self.last_status = "pdc_flak_hit"
                            events.append({"reason": "pdc_flak_hit", "salvo_id": tgt["id"], "mount_id": turret.mount_id, "hp_left": hp, "prob": prob})
                    else:
                        self.last_status = "pdc_miss"
                        events.append({"reason": "pdc_miss", "salvo_id": tgt["id"], "mount_id": turret.mount_id, "prob": prob})
            else:
                # Try close-range CQB strafe burst against nearest hostile within PDC_STRAFE_RANGE_M
                tid = None
                for cand in (manual_tgt, policy.target_id):
                    if cand and cand in tracks:
                        tr = tracks[cand]
                        if not tr.get("lost") and tr.get("hostile") and (tr.get("range_m") or 99999.0) <= self.strafe_range_m:
                            tid = cand
                            break
                if tid is None:
                    hcands = [
                        (tr.get("range_m", 99999.0), cid)
                        for cid, tr in tracks.items()
                        if not tr.get("lost") and tr.get("hostile") and (tr.get("range_m") or 99999.0) <= self.strafe_range_m
                    ]
                    if hcands:
                        hcands.sort()
                        tid = hcands[0][1]
                if tid is not None:
                    tr = tracks[tid]
                    lead_pos = ballistic_lead_position(
                        motion.position, motion.velocity,
                        tuple(tr["position_m"]), tuple(tr.get("velocity_mps") or ZERO),
                        self.tracer_speed_mps, gravity_sources=gravity_sources,
                    )
                    dir_body = normalize(rotate_inv(motion.q, sub(lead_pos, motion.position)), fallback=(1.0, 0.0, 0.0))
                else:
                    dir_body = (1.0, 0.0, 0.0)
                in_arc_list = [t for t in op_turrets if self.in_arc(t, dir_body, arc_cos_limit=self.arc_cos_limit)] or op_turrets
                if systems.pd_ammo < 2:
                    self.last_status = "out_of_ammo"
                elif systems.pd_capacitor_mj < 1.2:
                    self.last_status = "capacitor_low"
                else:
                    turret = min(in_arc_list, key=lambda t: angle_between_vectors(t.aim_body, dir_body))
                    turret.aim_body = dir_body
                    busy_intercept.add(turret.mount_id)
                    systems.pd_ammo -= 2
                    systems.pd_capacitor_mj -= 1.2
                    turret.cooldown_ticks = 12
                    turret.burst_ticks = 12
                    turret.last_status = "FIRING"
                    turret.last_target_id = tid
                    policy.shots_fired += 1
                    aim_world = rotate(motion.q, turret.aim_body)
                    self._spawn_tracer_burst(
                        spawned_projectiles, motion, aim_world,
                        ship_id=ship_id, faction=faction, seed=seed, tick=tick,
                        shot_seq=policy.shots_fired, count=3,
                        kind="pdc_round" if tid is not None else "pdc_tracer",
                        ttl=45 if tid is not None else 16,
                        damage=self.strafe_damage if tid is not None else 0.0,
                        target_subsystem=(target_subsystem or "radiators") if tid is not None else None,
                        max_rad=0.008,
                        muzzle_offset_m=muzzle_offset_m,
                    )
                    self.last_status = "pdc_strafe" if tid is not None else "pdc_manual_burst"
                    events.append({"reason": "pdc_manual_burst", "target_id": tid, "mount_id": turret.mount_id, "mode": "strafe" if tid else "curtain"})
                    if tid is not None:
                        events.append({"reason": "pdc_strafe", "target_id": tid, "mount_id": turret.mount_id})

        if self.mode == "HOLD":
            for t in op_turrets:
                if t.mount_id not in busy_intercept and t.last_status != "OFFLINE":
                    t.last_status = "HOLD"
            if not manual_req:
                self.last_status = "hold"
                self.last_intercept_prob = None
            return events, spawned_projectiles

        # 1. Point-defense salvo & unguided rocket interception (physical hull arc + slew + multi-turret saturation)
        if self.mode in ("INTERCEPT", "BOTH") and policy.policy in ("DEFEND_POINT", "ENGAGE_AUTHORIZED"):
            incoming = [
                s for s in salvos
                if s.get("active", True) and norm(sub(tuple(s["position_m"]), motion.position)) <= self.intercept_range_m
            ] + [
                p for p in projectiles
                if p.get("active", True)
                and p.get("kind") == "rocket"
                and p.get("owner_ship") != ship_id
                and p.get("faction") != faction
                and norm(sub(tuple(p["position_m"]), motion.position)) <= self.intercept_range_m
            ]
            incoming.sort(key=lambda s: (0 if str(s.get("id")) == self.priority_target_id else 1, norm(sub(tuple(s["position_m"]), motion.position))))
            if not incoming and not manual_req:
                self.last_intercept_prob = None
            for idx_inc, threat in enumerate(incoming):
                rel_world = sub(tuple(threat["position_m"]), motion.position)
                dir_body = normalize(rotate_inv(motion.q, rel_world), fallback=(1.0, 0.0, 0.0))
                free_in_arc = [t for t in op_turrets if t.mount_id not in busy_intercept and self.in_arc(t, dir_body, arc_cos_limit=self.arc_cos_limit)]
                if not free_in_arc:
                    any_in_arc = any(self.in_arc(t, dir_body, arc_cos_limit=self.arc_cos_limit) for t in op_turrets)
                    if not any_in_arc and idx_inc == 0:
                        self.blind_arc_active = True
                        self.last_status = "blind_arc"
                        policy.last_status = "pdc_blind_arc"
                        for t in op_turrets:
                            if t.mount_id not in busy_intercept:
                                t.last_status = "BLIND_ARC"
                    continue
                turret = min(free_in_arc, key=lambda t: angle_between_vectors(t.aim_body, dir_body))
                busy_intercept.add(turret.mount_id)
                err_deg = self.slew_toward(turret, dir_body, dt, slew_rate_deg_s=self.slew_rate_deg_s)
                prob = self.compute_intercept_prob(motion, threat, jammed=jammed, intercept_range_m=self.intercept_range_m)
                if idx_inc == 0:
                    self.last_intercept_prob = prob
                if err_deg > self.fire_cone_deg:
                    turret.last_status = "SLEWING"
                    turret.last_target_id = threat["id"]
                    if idx_inc == 0:
                        self.last_status = "slewing"
                elif turret.cooldown_ticks == 0:
                    hp = int(threat.get("pdc_hp", 1))
                    cap_cost = 1.4 if hp >= 2 else 2.0
                    if systems.pd_ammo <= 0:
                        policy.last_status = "out_of_ammo"
                        self.last_status = "out_of_ammo"
                        turret.last_status = "DRY"
                    elif systems.pd_capacitor_mj < cap_cost:
                        policy.last_status = "capacitor_low"
                        self.last_status = "capacitor_low"
                        turret.last_status = "LOW_CAP"
                    else:
                        systems.pd_ammo -= 1
                        systems.pd_capacitor_mj -= cap_cost
                        turret.cooldown_ticks = 14 if hp >= 2 else 30
                        turret.burst_ticks = 12
                        turret.last_status = "FIRING"
                        turret.last_target_id = threat["id"]
                        policy.shots_fired += 1
                        aim_world = rotate(motion.q, turret.aim_body)
                        self._spawn_tracer_burst(
                            spawned_projectiles, motion, aim_world,
                            ship_id=ship_id, faction=faction, seed=seed, tick=tick,
                            shot_seq=policy.shots_fired, count=3, kind="pdc_tracer", ttl=12, max_rad=0.006,
                            muzzle_offset_m=muzzle_offset_m,
                        )
                        hit = True if hp <= 1 else (_pdc_hit_roll(seed, tick, policy.shots_fired, str(threat["id"])) <= prob)
                        if hit:
                            hp -= 1
                            threat["pdc_hp"] = max(0, hp)
                            if hp <= 0:
                                threat["active"] = False
                                policy.intercepts += 1
                                policy.last_status = "pd_intercept"
                                self.last_status = "pd_intercept"
                                events.append({"reason": "pd_intercept", "salvo_id": threat["id"], "mount_id": turret.mount_id, "prob": prob})
                            else:
                                policy.last_status = "pdc_flak_hit"
                                self.last_status = "pdc_flak_hit"
                                events.append({"reason": "pdc_flak_hit", "salvo_id": threat["id"], "mount_id": turret.mount_id, "hp_left": hp, "prob": prob})
                        else:
                            self.last_status = "pdc_miss"
                            events.append({"reason": "pdc_miss", "salvo_id": threat["id"], "mount_id": turret.mount_id, "prob": prob})

        # 2. Close-range offensive rotary PDC strafe (< 1.5 km) against locked hostiles
        if self.mode in ("STRAFE", "BOTH"):
            free_turrets = [t for t in op_turrets if t.mount_id not in busy_intercept]
            tid = None
            pref = policy.target_id
            if pref and pref in tracks:
                tr = tracks[pref]
                if not tr.get("lost") and tr.get("hostile") and tr.get("lock_quality") == "LOCKED" and (tr.get("range_m") or 99999.0) <= self.strafe_range_m:
                    tid = pref
            if tid is None:
                cands = [
                    (tr.get("range_m", 99999.0), cid)
                    for cid, tr in tracks.items()
                    if not tr.get("lost") and tr.get("hostile") and tr.get("lock_quality") == "LOCKED" and (tr.get("range_m") or 99999.0) <= self.strafe_range_m
                ]
                if cands:
                    cands.sort()
                    tid = cands[0][1]

            if tid and free_turrets:
                tr = tracks[tid]
                t_pos = tuple(tr["position_m"])
                t_vel = tuple(tr.get("velocity_mps") or ZERO)
                lead_pos = ballistic_lead_position(
                    motion.position, motion.velocity, t_pos, t_vel, self.tracer_speed_mps, gravity_sources=gravity_sources,
                )
                rel_lead = sub(lead_pos, motion.position)
                dir_body = normalize(rotate_inv(motion.q, rel_lead), fallback=(1.0, 0.0, 0.0))
                in_arc_list = [t for t in free_turrets if self.in_arc(t, dir_body, arc_cos_limit=self.arc_cos_limit)]
                if not in_arc_list:
                    self.blind_arc_active = True
                    if self.last_status == "nominal":
                        self.last_status = "blind_arc"
                else:
                    turret = min(in_arc_list, key=lambda t: angle_between_vectors(t.aim_body, dir_body))
                    err_deg = self.slew_toward(turret, dir_body, dt, slew_rate_deg_s=self.slew_rate_deg_s)
                    if err_deg > self.fire_cone_deg:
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
                                "velocity_mps": list(add(motion.velocity, scale(shot_dir, self.tracer_speed_mps))),
                                "ttl": 45,
                                "damage": self.strafe_damage,
                                "target_subsystem": target_subsystem or "radiators",
                                "active": True,
                            })
                            events.append({"reason": "pdc_strafe", "target_id": tid, "mount_id": turret.mount_id})
                        elif systems.pd_ammo <= 0:
                            turret.last_status = "DRY"
                        else:
                            turret.last_status = "LOW_CAP"

        if not busy_intercept and self.last_status not in (
            "blind_arc", "slewing", "pd_intercept", "pdc_flak_hit", "pdc_miss",
            "pdc_strafe", "pdc_manual_burst", "out_of_ammo", "capacitor_low",
        ):
            for t in op_turrets:
                if t.burst_ticks == 0 and t.last_status not in ("BLIND_ARC", "OFFLINE", "DRY", "LOW_CAP"):
                    t.last_status = "READY"
            self.last_status = "nominal"

        return events, spawned_projectiles

    def snapshot_dict(self) -> dict[str, object]:
        out: dict[str, object] = {
            "pdc_mode": self.mode,
            "pdc_status": self.last_status,
            "pdc_blind_arc": bool(self.blind_arc_active),
            "pdc_turrets": [t.snapshot_dict() for t in self.turrets],
        }
        if self.priority_target_id is not None:
            out["pdc_priority_target"] = self.priority_target_id
        if self.last_intercept_prob is not None:
            out["pdc_intercept_prob"] = self.last_intercept_prob
        return out

    def export_state(self) -> dict[str, object]:
        data: dict[str, object] = {
            "mode": self.mode,
            "last_status": self.last_status,
            "blind_arc_active": bool(self.blind_arc_active),
            "turrets": [t.export_state() for t in self.turrets],
        }
        if self.priority_target_id is not None:
            data["priority_target_id"] = self.priority_target_id
        if self.last_intercept_prob is not None:
            data["last_intercept_prob"] = self.last_intercept_prob
        if self._manual_burst_requested:
            data["manual_burst_requested"] = True
            data["manual_burst_target"] = self._manual_burst_target
        return data

    def restore_state(self, state: dict[str, object]) -> None:
        if not isinstance(state, dict):
            return
        mode = str(state.get("mode", "INTERCEPT")).upper()
        self.mode = mode if mode in VALID_PDC_MODES else "INTERCEPT"
        self.last_status = str(state.get("last_status", "nominal"))
        self.blind_arc_active = bool(state.get("blind_arc_active", False))
        prio = state.get("priority_target_id")
        self.priority_target_id = str(prio) if prio else None
        lp = state.get("last_intercept_prob")
        self.last_intercept_prob = float(lp) if lp is not None else None
        self._manual_burst_requested = bool(state.get("manual_burst_requested", False))
        mt = state.get("manual_burst_target")
        self._manual_burst_target = str(mt) if mt else None
        saved_turrets = state.get("turrets", ())
        if isinstance(saved_turrets, list):
            by_id = {str(item.get("mount_id")): item for item in saved_turrets if isinstance(item, dict)}
            for t in self.turrets:
                if t.mount_id in by_id:
                    t.restore_state(by_id[t.mount_id])
