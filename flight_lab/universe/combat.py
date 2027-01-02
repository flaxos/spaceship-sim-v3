"""Authoritative 60 Hz Persistent Universe live combat, custom weapons/PDCs & wreck salvage (PU-21, ADR-109).

Implements symmetric real-physics spinal railguns (with exact Newton's 3rd law recoil, finite ammo,
capacitor & thermal load), guided torpedoes/missiles/rockets, countermeasure decoys, 40mm rotary
PDC turret interception/strafe obeying hull blind arcs (supporting stock and CS-01 custom specs),
active LIDAR sensor pings, physical subsystem/compartment mission-kills spawning orbiting wrecks,
and D04 private co-op consent + A21 Fog-of-War isolation.
"""
from __future__ import annotations

from copy import deepcopy
import math
from typing import Any, Callable

from ..fleet import ShipActor
from ..motion import (
    ZERO,
    add,
    angle_between_vectors,
    clamp,
    dot,
    norm,
    normalize,
    rotate,
    rotate_inv,
    scale,
    sub,
)
from ..pdc import VALID_PDC_MODES, _pdc_hit_roll, _rotate_toward
from ..policy import RAILGUN_SLUG_SPEED_MPS, ballistic_lead_position
from ..scale_registry import hull_geometry, resolve_contact_bounding_radius_m, tether_attach_range_m
from ..subsystems import SUBSYSTEM_KEYS
from .astrodynamics import multi_body_accel_bci
from .clock import NS_PER_SECOND
from .crew_envelope import G0_MPS2
from .engineering import advance_engineering_interval
from .ephemeris import CelestialCatalogue
from .propulsion import PROPULSION_PROFILES, get_propulsion_profile, starter_engineering_specs_for_drive
from .runtime import UniverseRuntime
from .scheduler import HybridPropagationScheduler, HybridShipNode

MAX_COMBAT_PROJ_RANGE_M = 60_000.0
SENSOR_PING_RANGE_M = 30_000.0
SENSOR_PING_DURATION_S = 30.0
SENSOR_PING_COOLDOWN_S = 8.0
SENSOR_PING_CAP_COST_MJ = 1.0
WEAPONS_HOT_REVEAL_S = 30.0
PIRATE_ENGAGE_RANGE_M = 20_000.0
WRECK_VISIBLE_RANGE_M = 50_000.0
SALVAGE_MAX_RANGE_M = 120.0
FIELD_PATCH_BATTERY_J = 1_500_000.0
FIELD_PATCH_CAP = 0.75
REPRESSURIZE_O2_KG_PER_DECK = 0.18
JAMMER_POWER_W = 1_200_000.0
JAMMER_WASTE_HEAT_W = 350_000.0
HUD_BREAKER_RESET_BATTERY_J = 500_000.0
MAX_SHIP_CHAT_MESSAGES = 24
SALVAGE_MAX_SPEED_MPS = 2.0
CAPACITOR_RECHARGE_MW_FRAC = 0.20  # fraction of reactor surplus recharging weapons capacitor
VALID_ALERT_CONDITIONS = ("GREEN", "YELLOW", "RED")
VALID_IFF_MODES = ("DARK", "MERCHANT", "COALITION", "CUSTOM")
VALID_WATCH_SEATS = ("engineering", "ops")
VALID_WATCH_DOCTRINES = ("CONSERVATIVE", "AGGRESSIVE", "STEALTH")
WATCH_OFFICER_CADENCE_NS = 500_000_000  # 0.5 s bounded deterministic AI cadence
UMBILICAL_MAX_RANGE_M = 150.0
UMBILICAL_MAX_REL_SPEED_MPS = 2.5
UMBILICAL_BATTERY_EFFICIENCY = 0.92  # 8% Joule line loss split into donor/receiver heatsinks
UMBILICAL_RESOURCE_SPECS: dict[str, tuple[str, float, str]] = {
    "fuel": ("main_fuel_kg", 100.0, "kg"),
    "main_fuel": ("main_fuel_kg", 100.0, "kg"),
    "main_fuel_kg": ("main_fuel_kg", 100.0, "kg"),
    "rcs": ("rcs_fuel_kg", 20.0, "kg"),
    "rcs_fuel": ("rcs_fuel_kg", 20.0, "kg"),
    "rcs_fuel_kg": ("rcs_fuel_kg", 20.0, "kg"),
    "o2": ("o2_kg", 10.0, "kg"),
    "o2_kg": ("o2_kg", 10.0, "kg"),
    "coolant": ("o2_kg", 10.0, "kg"),
    "battery": ("battery_mj", 2.0, "MJ"),
    "battery_mj": ("battery_mj", 2.0, "MJ"),
    "power": ("battery_mj", 2.0, "MJ"),
    "rail": ("railgun_ammo", 4.0, "slugs"),
    "railgun": ("railgun_ammo", 4.0, "slugs"),
    "railgun_ammo": ("railgun_ammo", 4.0, "slugs"),
    "torp": ("torpedo_ammo", 1.0, "torps"),
    "torpedo": ("torpedo_ammo", 1.0, "torps"),
    "torpedo_ammo": ("torpedo_ammo", 1.0, "torps"),
    "cm": ("cm_ammo", 4.0, "flares"),
    "chaff": ("cm_ammo", 4.0, "flares"),
    "cm_ammo": ("cm_ammo", 4.0, "flares"),
    "pdc": ("pd_ammo", 200.0, "rds"),
    "pd_ammo": ("pd_ammo", 200.0, "rds"),
    "probe": ("probe_ammo", 1.0, "probes"),
    "probes": ("probe_ammo", 1.0, "probes"),
    "probe_ammo": ("probe_ammo", 1.0, "probes"),
}
PU_PROBE_PASSIVE_RANGE_M = 12_000.0
PU_PROBE_PULSE_RANGE_M = 20_000.0
PU_PROBE_PULSE_DURATION_S = 12.0
PU_PROBE_POST_PULSE_TTL_S = 8.0
PU_PROBE_TTL_S = 300.0
PU_PROBE_EJECT_SPEED_MPS = 140.0
PU_PROBE_MASS_KG = 18.0
PU_PROBE_CAP_COST_MJ = 0.4
PU_PROBE_PDC_INTERCEPT_RANGE_M = 900.0
MAX_PU_PROBES_PER_SHIP = 6
VALID_CIC_PIN_KINDS = ("THREAT", "WAYPOINT", "BRAKE", "RENDEZVOUS")
MAX_PU_CIC_PINS_PER_SHIP = 6
MAX_PU_CIC_PIN_RANGE_M = 250_000.0
VALID_C2_KINDS = ("WAYPOINT", "HOLD_ELLIPSE", "FLANK_ARC", "TARGET_PRIORITY", "TOT_SALVO")
VALID_C2_RESPONSES = ("ACCEPT", "OVERRIDE")
NAV_C2_KINDS = frozenset({"WAYPOINT", "HOLD_ELLIPSE", "FLANK_ARC"})
TAC_C2_KINDS = frozenset({"TARGET_PRIORITY", "TOT_SALVO"})
MAX_PU_C2_ORDERS = 48
C2_LIGHT_SPEED_MPS = 299_792_458.0
C2_RELAY_SPEED_MPS = 2_500.0
C2_MAX_WAYPOINT_RANGE_M = 150_000.0
PU_TETHER_MAX_SPEED_MPS = 1.25
PU_TETHER_DEFAULT_MAX_TENSION_N = 12_000.0
PU_TETHER_TUG_MAX_TENSION_N = 36_000.0
PU_TETHER_K_SPRING = 450.0
PU_TETHER_C_DAMP = 650.0
PU_TETHER_MIN_REST_M = 18.0
PU_TETHER_SPOOL_RATE_MPS = 2.0
PU_TETHER_TUG_SPOOL_RATE_MPS = 3.5
PU_TETHER_DELIVER_RANGE_M = 350.0
PU_TETHER_DELIVER_SPEED_MPS = 3.0


def _segment_occluded_by_sphere(
    p0: tuple[float, float, float],
    p1: tuple[float, float, float],
    center: tuple[float, float, float],
    radius: float,
) -> bool:
    if radius <= 0.0:
        return False
    d = sub(p1, p0)
    dd = dot(d, d)
    if dd <= 1e-9:
        return False
    t = clamp(dot(sub(center, p0), d) / dd, 0.0, 1.0)
    closest = add(p0, scale(d, t))
    return norm(sub(closest, center)) < radius


def _segment_point_distance(
    p0: tuple[float, float, float],
    p1: tuple[float, float, float],
    pt: tuple[float, float, float],
) -> tuple[float, float]:
    """Return (min_distance_m, fraction_t) between segment [p0, p1] and point `pt`."""
    d = sub(p1, p0)
    dd = dot(d, d)
    if dd <= 1e-9:
        return norm(sub(pt, p0)), 0.0
    t = clamp(dot(sub(pt, p0), d) / dd, 0.0, 1.0)
    closest = add(p0, scale(d, t))
    return norm(sub(pt, closest)), t


def _slew_q_towards(
    q_cur: tuple[float, float, float, float],
    target_dir: tuple[float, float, float],
    max_step_rad: float,
) -> tuple[float, float, float, float]:
    """Rotate quaternion nose (+X) cleanly toward `target_dir` by at most `max_step_rad`."""
    from ..motion import cross, product

    u_des = normalize(target_dir, fallback=(1.0, 0.0, 0.0))
    fwd = rotate(q_cur, (1.0, 0.0, 0.0))
    ang = angle_between_vectors(fwd, u_des)
    if ang <= 1e-4 or max_step_rad <= 0.0:
        return q_cur
    step = min(ang, max_step_rad)
    ax = cross(fwd, u_des)
    if norm(ax) < 1e-6:
        ax = rotate(q_cur, (0.0, 0.0, 1.0))
    ax_body = normalize(rotate_inv(q_cur, ax), fallback=(0.0, 0.0, 1.0))
    half = step * 0.5
    dq = (math.cos(half), ax_body[0] * math.sin(half), ax_body[1] * math.sin(half), ax_body[2] * math.sin(half))
    q_next = product(q_cur, dq)
    qn = max(1e-12, math.hypot(*q_next))
    return (q_next[0] / qn, q_next[1] / qn, q_next[2] / qn, q_next[3] / qn)


class PersistentCombatEngine:
    """Single-writer authoritative live combat, PDC, sensor ping & wreck propagation engine for PU-21."""

    def __init__(
        self,
        catalogue: CelestialCatalogue,
        scheduler: HybridPropagationScheduler,
        runtime: UniverseRuntime,
        *,
        on_ship_destroyed: Callable[[str, int, str, str | None], None] | None = None,
        on_combat_hot: Callable[[str, str, int], None] | None = None,
    ) -> None:
        self.catalogue = catalogue
        self.scheduler = scheduler
        self.runtime = runtime
        self.on_ship_destroyed = on_ship_destroyed
        self.on_combat_hot = on_combat_hot
        self.on_hostile_proximity: Callable[[str, str, int], None] | None = None
        self.on_wreck_delivered: Callable[[str, str, str, dict[str, Any], int], None] | None = None

        self.proj_seq: int = 0
        self.salvo_seq: int = 0
        self.cm_seq: int = 0
        self.probe_seq: int = 0
        self.projectiles: list[dict[str, Any]] = []
        self.salvos: list[dict[str, Any]] = []
        self.countermeasures: list[dict[str, Any]] = []
        self.probes: list[dict[str, Any]] = []
        # Ephemeral sensor/combat timestamps keyed by ship_id (persisted cleanly in export_state)
        self.weapons_hot_until_ns: dict[str, int] = {}
        self.sensor_ping_until_ns: dict[str, int] = {}
        self.sensor_ping_cooldown_until_ns: dict[str, int] = {}
        self.last_ai_fire_ns: dict[str, int] = {}
        self.recent_fx: list[dict[str, Any]] = []
        self.recent_tracers: list[dict[str, Any]] = []
        self.tracer_seq: int = 0
        self.jammer_ships: set[str] = set()
        self.active_dc_ships: set[str] = set()
        self.chat_seq: int = 0
        self.ship_chat: dict[str, list[dict[str, Any]]] = {}
        self.watch_officer_ships: set[str] = set()
        self.watch_officers: dict[str, dict[str, dict[str, Any]]] = {}
        self._watch_last_eval_ns: dict[str, int] = {}
        self._watch_last_cm_ns: dict[str, int] = {}
        self._watch_last_fire_ns: dict[str, int] = {}
        self.cic_pin_seq: int = 0
        self.cic_pins: dict[str, list[dict[str, Any]]] = {}
        self.c2_seq: int = 0
        self.c2_orders: list[dict[str, Any]] = []
        self.tethers: dict[str, dict[str, Any]] = {}
        self.truce_pairs: set[tuple[str, str]] = set()

    def _emit_fx(self, ship_id: str, reason: str, now_ns: int) -> None:
        if not ship_id or not reason:
            return
        self.recent_fx.append({
            "ship_id": str(ship_id),
            "reason": str(reason),
            "tick": int(self.runtime.clock.tick_index),
            "expires_ns": int(now_ns) + int(0.40 * NS_PER_SECOND),
        })
        if len(self.recent_fx) > 48:
            self.recent_fx = self.recent_fx[-48:]

    def c2_active_ship_ids(self) -> set[str]:
        """Return subordinate ship IDs currently running active Squadron C2 orders (O(1) empty when idle)."""
        if not self.c2_orders:
            return set()
        return {
            str(o["target_ship"])
            for o in self.c2_orders
            if o.get("status") in ("QUEUED", "ACCEPTED") and o.get("target_ship")
        }

    def tether_active_ship_ids(self) -> set[str]:
        """Return both towing and towed ship IDs for active physical tow tethers (O(1) empty when idle)."""
        if not self.tethers:
            return set()
        out: set[str] = set()
        for sid, td in self.tethers.items():
            if td.get("state") == "ATTACHED":
                out.add(str(sid))
                if td.get("target_kind") == "ship" and td.get("target_id"):
                    out.add(str(td["target_id"]))
        return out

    def has_active_combat_work(self, now_ns: int) -> bool:
        """O(1) guard keeping peaceful 1,100-ship ticks fast."""
        if (
            self.projectiles
            or self.salvos
            or self.countermeasures
            or self.probes
            or self.jammer_ships
            or self.active_dc_ships
            or self.watch_officer_ships
        ):
            return True
        if self.tethers and any(t.get("state") == "ATTACHED" for t in self.tethers.values()):
            return True
        if self.c2_orders and any(o.get("status") in ("QUEUED", "ACCEPTED") for o in self.c2_orders):
            return True
        if any(ts > now_ns for ts in self.weapons_hot_until_ns.values()):
            return True
        if any(ts > now_ns for ts in self.sensor_ping_until_ns.values()):
            return True
        return False

    def add_truce_pair(self, ship_a: str, ship_b: str) -> None:
        """Record a diplomatic stand-down truce between two ships (PU-31); broken if either opens fire."""
        a, b = str(ship_a or ""), str(ship_b or "")
        if a and b and a != b:
            self.truce_pairs.add((a, b) if a < b else (b, a))

    def break_truce_pair(self, ship_a: str, ship_b: str) -> None:
        a, b = str(ship_a or ""), str(ship_b or "")
        if a and b and a != b:
            self.truce_pairs.discard((a, b) if a < b else (b, a))

    def is_hostile_pair(self, ship_a: str, ship_b: str) -> bool:
        if ship_a == ship_b:
            return False
        key = (ship_a, ship_b) if ship_a < ship_b else (ship_b, ship_a)
        if key in self.truce_pairs:
            return False
        na = self.scheduler.nodes.get(ship_a)
        nb = self.scheduler.nodes.get(ship_b)
        ra = self.runtime.registry.get(ship_a)
        rb = self.runtime.registry.get(ship_b)
        if na is None or nb is None or ra is None or rb is None:
            return False
        if ship_b in na.hostile_to or ship_a in nb.hostile_to:
            return True
        fa = str(ra.faction or "").lower()
        fb = str(rb.faction or "").lower()
        if fa and fb and fa != fb:
            if "syndicate" in fa or "syndicate" in fb or "pirate" in fa or "pirate" in fb:
                return True
        return False

    def is_pvp_permitted(self, attacker_id: str, target_id: str) -> tuple[bool, str]:
        """Enforce D04 private co-op consent: NPC/hostile combat always allowed; player-vs-player requires consent/pvp."""
        ra = self.runtime.registry.get(attacker_id)
        rb = self.runtime.registry.get(target_id)
        if ra is None or rb is None:
            return False, "unknown_ship"
        if bool(getattr(rb, "is_npc", False)) or bool(getattr(ra, "is_npc", False)):
            return True, "npc_engagement"
        if self.is_hostile_pair(attacker_id, target_id):
            return True, "hostile_pair"
        if bool(self.runtime.config.get("pvp_enabled", False)):
            return True, "pvp_enabled"
        if ra.owner_account_id and rb.owner_account_id and ra.owner_account_id == rb.owner_account_id:
            return False, "friendly_fire_blocked"
        return False, "pvp_disabled_consent_required"

    def is_probe_detected_by(
        self,
        observer_id: str,
        target_id: str,
    ) -> tuple[bool, str]:
        """Evaluate friendly active Recon Sensor Probes from each probe's own 3D position (sees around occlusion!)."""
        if not self.probes or observer_id == target_id:
            return False, "no_probe"
        n_obs = self.scheduler.nodes.get(observer_id)
        n_tgt = self.scheduler.nodes.get(target_id)
        if n_obs is None or n_tgt is None or n_tgt.fidelity == "DESTROYED":
            return False, "unknown"
        obs_rec = self.runtime.registry.get(observer_id)
        obs_fac = str(getattr(obs_rec, "faction", "") or n_obs.faction or "").lower()
        body = self.catalogue.bodies.get(n_tgt.primary_body_id)
        for prb in self.probes:
            if not prb.get("active", True):
                continue
            if str(prb.get("primary_body_id", "")) != n_tgt.primary_body_id:
                continue
            owner_s = str(prb.get("owner_ship", ""))
            prb_fac = str(prb.get("faction", "")).lower()
            if owner_s != observer_id and not (obs_fac and prb_fac and obs_fac == prb_fac):
                continue
            p_pos = tuple(float(c) for c in prb["position_m"])
            d_p = norm(sub(n_tgt.position_m, p_pos))
            prb_rng = float(prb.get("range_m", PU_PROBE_PASSIVE_RANGE_M))
            if d_p > prb_rng:
                continue
            if body is not None and _segment_occluded_by_sphere(p_pos, n_tgt.position_m, ZERO, float(body.radius_m) * 1.005):
                continue
            pulsing = float(prb.get("pulse_rem_s", 0.0)) > 0.0
            return True, ("RECON_PROBE_PULSE" if pulsing else "RECON_PROBE")
        return False, "out_of_probe_range"

    def is_sensor_detected_by(
        self,
        observer_id: str,
        target_id: str,
        now_ns: int,
    ) -> tuple[bool, str]:
        """Strict A21 FoW combat sensor visibility for dark/transponder-off ships."""
        if observer_id == target_id:
            return False, "self"
        n_obs = self.scheduler.nodes.get(observer_id)
        n_tgt = self.scheduler.nodes.get(target_id)
        if n_obs is None or n_tgt is None:
            return False, "unknown"
        if n_tgt.fidelity == "DESTROYED" or n_tgt.primary_body_id != n_obs.primary_body_id:
            return False, "different_body"
        # Check friendly forward Recon Sensor Probes FIRST (they evaluate LOS from their own 3D position!)
        p_det, p_src = self.is_probe_detected_by(observer_id, target_id)
        if p_det:
            return True, p_src
        dist_m = norm(sub(n_tgt.position_m, n_obs.position_m))
        if dist_m > SENSOR_PING_RANGE_M:
            return False, "out_of_sensor_range"
        body = self.catalogue.bodies.get(n_obs.primary_body_id)
        if body is not None and _segment_occluded_by_sphere(
            n_obs.position_m, n_tgt.position_m, ZERO, float(body.radius_m) * 1.005
        ):
            return False, "occluded"
        if target_id in self.jammer_ships:
            return True, "EM_JAMMER"
        if int(self.weapons_hot_until_ns.get(target_id, 0)) > int(now_ns):
            if bool(n_tgt.engineering.radiator_deployed) or dist_m <= 12_000.0:
                return True, "WEAPONS_HOT"
        if int(self.sensor_ping_until_ns.get(observer_id, 0)) > int(now_ns):
            return True, "LIDAR_PING"
        # Also detect incoming salvo owner targeting observer!
        for slv in self.salvos:
            if slv.get("active") and slv.get("owner_ship") == target_id and slv.get("target_id") == observer_id:
                return True, "INCOMING_SALVO"
        return False, "dark"

    def is_visible_for_targeting(
        self,
        observer_id: str,
        principal_id: str,
        target_id: str,
        now_ns: int,
        auth: Any,
    ) -> bool:
        """Check whether `observer_id` (controlled by `principal_id`) may legally target `target_id` (ship or wreck)."""
        n_obs = self.scheduler.nodes.get(observer_id)
        if n_obs is None:
            return False
        if target_id in self.scheduler.nodes:
            if target_id == observer_id:
                return False
            other = self.scheduler.nodes[target_id]
            if other.fidelity == "DESTROYED" or other.primary_body_id != n_obs.primary_body_id:
                return False
            if auth.can_view_ship(principal_id, target_id):
                return True
            det, _ = self.is_sensor_detected_by(observer_id, target_id, now_ns)
            return det
        rec = self.runtime.registry.get(target_id)
        if rec is not None and rec.kind == "WRECK" and not rec.manifest.get("delivered") and rec.lifecycle != "RETIRED":
            w_body = str(rec.manifest.get("primary_body_id") or rec.frame_id.replace("BCI:", ""))
            if w_body != n_obs.primary_body_id:
                return False
            w_pos = tuple(float(c) for c in rec.manifest.get("position_m", [0.0, 0.0, 0.0]))
            if norm(sub(w_pos, n_obs.position_m)) <= WRECK_VISIBLE_RANGE_M:
                body = self.catalogue.bodies.get(n_obs.primary_body_id)
                if body is None or not _segment_occluded_by_sphere(n_obs.position_m, w_pos, ZERO, float(body.radius_m) * 1.005):
                    return True
        return False

    def _check_weapon_prereqs(self, ship_id: str) -> tuple[HybridShipNode | None, ShipActor | None, str | None]:
        node = self.scheduler.nodes.get(ship_id)
        rec = self.runtime.registry.get(ship_id)
        if node is None or rec is None or not isinstance(rec.actor, ShipActor):
            return None, None, "unknown_ship"
        if node.fidelity == "DESTROYED" or rec.lifecycle == "DESTROYED":
            return None, None, "ship_destroyed"
        if node.fidelity == "DOCKED":
            return None, None, "docked_latched"
        return node, rec.actor, None

    def _mark_weapons_hot(self, ship_id: str, now_ns: int, reason: str = "weapons_fire") -> None:
        self.weapons_hot_until_ns[ship_id] = int(now_ns) + int(round(WEAPONS_HOT_REVEAL_S * NS_PER_SECOND))
        if self.on_combat_hot is not None:
            self.on_combat_hot(ship_id, reason, int(now_ns))

    def _compute_boresight_dir(
        self,
        node: HybridShipNode,
        actor: ShipActor,
        target_id: str | None,
        muzzle_mps: float,
    ) -> tuple[tuple[float, float, float], float | None, bool]:
        """Compute firing vector honoring real hull weapon_gimbal_deg (0° fixed vs tracking gimbal)."""
        fwd = normalize(rotate(node.q_wxyz, (1.0, 0.0, 0.0)), fallback=(1.0, 0.0, 0.0))
        gimbal_deg = max(0.0, float(getattr(actor.systems, "weapon_gimbal_deg", 0.0)))
        if not target_id or target_id not in self.scheduler.nodes:
            return fwd, None, True
        tgt = self.scheduler.nodes[target_id]
        if tgt.fidelity == "DESTROYED" or tgt.primary_body_id != node.primary_body_id:
            return fwd, None, True
        lead_pos = ballistic_lead_position(
            node.position_m, node.velocity_mps, tgt.position_m, tgt.velocity_mps, muzzle_mps
        )
        aim_dir = normalize(sub(lead_pos, node.position_m), fallback=fwd)
        err_deg = math.degrees(angle_between_vectors(fwd, aim_dir))
        tol_deg = max(2.6, gimbal_deg)
        aligned = err_deg <= tol_deg
        if gimbal_deg > 0.05 and err_deg <= gimbal_deg:
            return aim_dir, round(err_deg, 2), True
        if aligned:
            return aim_dir if gimbal_deg > 0.05 else fwd, round(err_deg, 2), True
        return fwd, round(err_deg, 2), False

    def fire_railgun(
        self,
        ship_id: str,
        *,
        principal_id: str,
        session: str,
        target_id: str | None = None,
        target_subsystem: str | None = None,
        now_ns: int,
        auth: Any | None = None,
        allow_off_boresight: bool = True,
    ) -> dict[str, Any]:
        """Fire stock or CS-01 custom spinal railgun with exact momentum conservation & thermal/cap debit."""
        node, actor, err = self._check_weapon_prereqs(ship_id)
        if err or node is None or actor is None:
            return {"ok": False, "reason": err or "unknown_ship"}
        sys_obj = actor.systems
        if str(getattr(sys_obj, "weapon_mount", "FIXED_FORWARD")).upper() == "ABSENT":
            return {"ok": False, "reason": "no_railgun_mount"}
        if actor.subsystems.node("pd_turret").status == "DESTROYED" and int(sys_obj.railgun_ammo_cap) <= 0:
            return {"ok": False, "reason": "weapon_destroyed"}
        if int(sys_obj.railgun_ammo) <= 0:
            return {"ok": False, "reason": "out_of_ammo"}
        cap_draw = max(0.5, float(getattr(sys_obj, "railgun_cap_draw_mj", 2.0)))
        if float(sys_obj.pd_capacitor_mj) < cap_draw:
            return {"ok": False, "reason": "capacitor_low"}
        if int(actor.policy.engage_cooldown_ticks) > 0:
            return {"ok": False, "reason": "weapon_cycling"}

        sel_tid = target_id or getattr(actor, "pu_selected_target_id", None)
        if sel_tid and sel_tid in self.scheduler.nodes:
            if auth is not None and not self.is_visible_for_targeting(ship_id, principal_id, sel_tid, now_ns, auth):
                sel_tid = None
            else:
                pvp_ok, pvp_rsn = self.is_pvp_permitted(ship_id, sel_tid)
                if not pvp_ok:
                    return {"ok": False, "reason": pvp_rsn}

        muzzle_mps = max(500.0, min(20_000.0, float(getattr(sys_obj, "railgun_muzzle_mps", RAILGUN_SLUG_SPEED_MPS))))
        recoil_ns = max(10.0, float(getattr(sys_obj, "railgun_recoil_ns", 180.0)))
        slug_mass_kg = recoil_ns / muzzle_mps
        dmg = max(0.05, float(getattr(sys_obj, "railgun_damage", 0.65)))
        raw_heat = float(getattr(sys_obj, "railgun_waste_heat_mj", 0.0))
        heat_mj = raw_heat if raw_heat > 0.05 else max(1.5, cap_draw * 1.6)
        raw_cd = int(getattr(sys_obj, "railgun_cooldown_ticks", 0))
        charge_ticks = max(6, raw_cd if raw_cd > 0 else 22)

        fire_dir, bore_err_deg, aligned = self._compute_boresight_dir(node, actor, sel_tid, muzzle_mps)
        if not allow_off_boresight and sel_tid and not aligned:
            return {"ok": False, "reason": "off_boresight", "boresight_err_deg": bore_err_deg}

        # Debit finite ammo, capacitor MJ, and add exact waste heat J to ship thermal ledger
        sys_obj.railgun_ammo = max(0, int(sys_obj.railgun_ammo) - 1)
        sys_obj.pd_capacitor_mj = max(0.0, float(sys_obj.pd_capacitor_mj) - cap_draw)
        actor.policy.engage_cooldown_ticks = charge_ticks
        actor.policy.shots_fired += 1
        d_temp_k = (heat_mj * 1_000_000.0) / max(1.0, float(node.engineering.heat_capacity_j_k))
        node.engineering.temp_k = float(node.engineering.temp_k) + d_temp_k
        sys_obj.drive_temp_k = node.engineering.temp_k

        # Exact Newton's 3rd Law kinetic recoil on HybridShipNode velocity: dp_ship = -railgun_recoil_ns * fire_dir
        ship_mass = max(1.0, float(node.engineering.total_mass_kg))
        recoil_dv = recoil_ns / ship_mass
        node.velocity_mps = add(node.velocity_mps, scale(fire_dir, -recoil_dv))
        actor.motion.velocity = node.velocity_mps
        if node.fidelity in ("COAST_ANALYTIC", "COAST_NUMERIC"):
            node.fidelity = "ACTIVE"

        self.proj_seq += 1
        pid = f"pu_slug_{self.proj_seq}"
        slug_pos = add(node.position_m, scale(fire_dir, max(12.0, float(node.collision_radius_m) + 4.0)))
        slug_vel = add(node.velocity_mps, scale(fire_dir, muzzle_mps))
        proj = {
            "id": pid,
            "kind": "railgun",
            "owner_ship": ship_id,
            "faction": str(self.runtime.registry.get(ship_id).faction),
            "primary_body_id": node.primary_body_id,
            "position_m": [float(c) for c in slug_pos],
            "velocity_mps": [float(c) for c in slug_vel],
            "dir_world": [float(c) for c in fire_dir],
            "mass_kg": slug_mass_kg,
            "damage": dmg,
            "target_subsystem": str(target_subsystem or actor.target_subsystem or "").lower() or None,
            "spawn_ns": int(now_ns),
            "ttl_s": 12.0,
            "active": True,
        }
        self.projectiles.append(proj)
        if sel_tid:
            self.break_truce_pair(ship_id, sel_tid)
        self._mark_weapons_hot(ship_id, now_ns, reason="railgun_fired")
        self._emit_fx(ship_id, "railgun_fired", now_ns)
        ev = self.runtime._record_event(
            kind="pu_railgun_fired",
            priority=10,
            entity_id=ship_id,
            principal_id=principal_id,
            payload={
                "projectile_id": pid,
                "target_id": sel_tid,
                "muzzle_mps": round(muzzle_mps, 1),
                "recoil_dv_mps": round(recoil_dv, 5),
                "railgun_ammo_left": int(sys_obj.railgun_ammo),
                "session": session,
            },
        )
        return {
            "ok": True,
            "projectile_id": pid,
            "target_id": sel_tid,
            "recoil_dv_mps": round(recoil_dv, 5),
            "railgun_ammo": int(sys_obj.railgun_ammo),
            "boresight_err_deg": bore_err_deg,
            "event_seq": ev["event_seq"],
        }

    def launch_ordnance(
        self,
        ship_id: str,
        *,
        principal_id: str,
        session: str,
        target_id: str | None = None,
        ordnance_kind: str = "auto",
        target_subsystem: str | None = None,
        now_ns: int,
        auth: Any | None = None,
    ) -> dict[str, Any]:
        """Cold-eject guided torpedo, interceptor missile, or rocket from hull +X with real ammo/cap cost."""
        node, actor, err = self._check_weapon_prereqs(ship_id)
        if err or node is None or actor is None:
            return {"ok": False, "reason": err or "unknown_ship"}
        sys_obj = actor.systems
        req = str(ordnance_kind or "auto").lower()
        if req == "auto":
            if int(sys_obj.torpedo_ammo) > 0:
                fam = "torpedo"
            elif sys_obj.ordnance_family in ("missile", "rocket") and int(sys_obj.ordnance_ammo) > 0:
                fam = str(sys_obj.ordnance_family)
            else:
                fam = "torpedo"
        else:
            fam = req

        if fam not in ("torpedo", "missile", "rocket"):
            return {"ok": False, "reason": f"unknown_ordnance_family:{fam}"}

        if fam == "torpedo":
            if int(sys_obj.torpedo_ammo) <= 0:
                return {"ok": False, "reason": "out_of_torpedoes"}
            cap_cost = 1.5
            if float(sys_obj.pd_capacitor_mj) < cap_cost:
                return {"ok": False, "reason": "capacitor_low"}
            if int(actor.policy.torpedo_cooldown_ticks) > 0:
                return {"ok": False, "reason": "weapon_cycling"}
        else:
            if int(sys_obj.ordnance_ammo) <= 0:
                return {"ok": False, "reason": "out_of_ordnance"}
            cap_cost = 1.0 if fam == "missile" else 0.8
            if float(sys_obj.pd_capacitor_mj) < cap_cost:
                return {"ok": False, "reason": "capacitor_low"}
            if int(actor.policy.ordnance_cooldown_ticks) > 0:
                return {"ok": False, "reason": "weapon_cycling"}

        sel_tid = target_id or getattr(actor, "pu_selected_target_id", None)
        if fam in ("torpedo", "missile"):
            if not sel_tid or sel_tid not in self.scheduler.nodes:
                return {"ok": False, "reason": "target_required"}
            if auth is not None and not self.is_visible_for_targeting(ship_id, principal_id, sel_tid, now_ns, auth):
                return {"ok": False, "reason": "target_lost"}
            pvp_ok, pvp_rsn = self.is_pvp_permitted(ship_id, sel_tid)
            if not pvp_ok:
                return {"ok": False, "reason": pvp_rsn}

        # Debit ammo & capacitor
        if fam == "torpedo":
            sys_obj.torpedo_ammo = max(0, int(sys_obj.torpedo_ammo) - 1)
            actor.policy.torpedo_cooldown_ticks = 45
        else:
            sys_obj.ordnance_ammo = max(0, int(sys_obj.ordnance_ammo) - 1)
            actor.policy.ordnance_cooldown_ticks = 24
        sys_obj.pd_capacitor_mj = max(0.0, float(sys_obj.pd_capacitor_mj) - cap_cost)

        fwd = normalize(rotate(node.q_wxyz, (1.0, 0.0, 0.0)), fallback=(1.0, 0.0, 0.0))
        eject_mps = 45.0 if fam == "torpedo" else (95.0 if fam == "missile" else 420.0)
        # Small real ejection recoil (~60 kg warhead)
        recoil_dv = (60.0 * eject_mps) / max(1.0, float(node.engineering.total_mass_kg))
        node.velocity_mps = add(node.velocity_mps, scale(fwd, -recoil_dv))
        actor.motion.velocity = node.velocity_mps

        self.salvo_seq += 1
        sid = f"pu_{fam[:4]}_{self.salvo_seq}"
        is_smart = str(getattr(sys_obj, "ordnance_variant", "guided")).lower() == "smart"
        salvo = {
            "id": sid,
            "kind": fam,
            "variant": "smart" if (fam == "torpedo" and is_smart) else ("unguided" if fam == "rocket" else "guided"),
            "owner_ship": ship_id,
            "faction": str(self.runtime.registry.get(ship_id).faction),
            "target_id": sel_tid,
            "primary_body_id": node.primary_body_id,
            "guided": fam in ("torpedo", "missile"),
            "arm_s": 0.20,
            "ttl_s": 45.0 if fam == "torpedo" else (30.0 if fam == "missile" else 14.0),
            "damage": 0.65 if fam == "torpedo" else (0.42 if fam == "missile" else 0.32),
            "max_accel": 85.0 if fam == "torpedo" else (95.0 if fam == "missile" else 0.0),
            "max_closing": 850.0,
            "cm_spoof_radius_m": 150.0 if is_smart else 320.0,
            "pdc_hp": 2 if (fam == "torpedo" and is_smart) else 1,
            "target_subsystem": str(target_subsystem or actor.target_subsystem or "").lower() or None,
            "position_m": [float(c) for c in add(node.position_m, scale(fwd, max(12.0, float(node.collision_radius_m) + 4.0)))],
            "velocity_mps": [float(c) for c in add(node.velocity_mps, scale(fwd, eject_mps))],
            "active": True,
        }
        self.salvos.append(salvo)
        if sel_tid:
            self.break_truce_pair(ship_id, sel_tid)
        self._mark_weapons_hot(ship_id, now_ns, reason=f"{fam}_launched")
        self._emit_fx(ship_id, "salvo_launched", now_ns)
        if sel_tid:
            self._emit_fx(sel_tid, "incoming_salvo", now_ns)
        ev = self.runtime._record_event(
            kind="pu_salvo_launched",
            priority=10,
            entity_id=ship_id,
            principal_id=principal_id,
            payload={
                "salvo_id": sid,
                "kind": fam,
                "target_id": sel_tid,
                "torpedo_ammo_left": int(sys_obj.torpedo_ammo),
                "session": session,
            },
        )
        return {
            "ok": True,
            "salvo_id": sid,
            "kind": fam,
            "target_id": sel_tid,
            "torpedo_ammo": int(sys_obj.torpedo_ammo),
            "ordnance_ammo": int(sys_obj.ordnance_ammo),
            "event_seq": ev["event_seq"],
        }

    def launch_countermeasure(
        self,
        ship_id: str,
        *,
        principal_id: str,
        session: str,
        now_ns: int,
    ) -> dict[str, Any]:
        node, actor, err = self._check_weapon_prereqs(ship_id)
        if err or node is None or actor is None:
            return {"ok": False, "reason": err or "unknown_ship"}
        if int(actor.systems.cm_ammo) <= 0:
            return {"ok": False, "reason": "out_of_countermeasures"}
        actor.systems.cm_ammo = max(0, int(actor.systems.cm_ammo) - 1)
        self.cm_seq += 1
        cid = f"pu_cm_{self.cm_seq}"
        side = normalize(rotate(node.q_wxyz, (0.0, 1.0 if (self.cm_seq % 2 == 0) else -1.0, 0.25)), fallback=(0.0, 1.0, 0.0))
        cm = {
            "id": cid,
            "owner_ship": ship_id,
            "primary_body_id": node.primary_body_id,
            "position_m": [float(c) for c in add(node.position_m, scale(side, 10.0))],
            "velocity_mps": [float(c) for c in add(node.velocity_mps, scale(side, 22.0))],
            "ttl_s": 15.0,
            "active": True,
        }
        self.countermeasures.append(cm)
        self._emit_fx(ship_id, "cm_spoof", now_ns)
        ev = self.runtime._record_event(
            kind="pu_countermeasure_launched",
            priority=15,
            entity_id=ship_id,
            principal_id=principal_id,
            payload={"cm_id": cid, "cm_ammo_left": int(actor.systems.cm_ammo), "session": session},
        )
        return {"ok": True, "cm_id": cid, "cm_ammo": int(actor.systems.cm_ammo), "event_seq": ev["event_seq"]}

    def set_pdc_mode(
        self,
        ship_id: str,
        *,
        mode: str,
        principal_id: str,
        session: str,
    ) -> dict[str, Any]:
        node, actor, err = self._check_weapon_prereqs(ship_id)
        if err or node is None or actor is None:
            return {"ok": False, "reason": err or "unknown_ship"}
        mode_u = str(mode or "").strip().upper()
        if mode_u not in VALID_PDC_MODES:
            return {"ok": False, "reason": f"invalid_pdc_mode:{mode_u}"}
        actor.pdc.mode = mode_u
        ev = self.runtime._record_event(
            kind="pu_pdc_mode_changed",
            priority=20,
            entity_id=ship_id,
            principal_id=principal_id,
            payload={"pdc_mode": mode_u, "session": session},
        )
        return {"ok": True, "pdc_mode": mode_u, "event_seq": ev["event_seq"]}

    def trigger_sensor_ping(
        self,
        ship_id: str,
        *,
        principal_id: str,
        session: str,
        now_ns: int,
    ) -> dict[str, Any]:
        """Emit an active 1.0 MJ LIDAR sweep revealing unoccluded dark contacts within 30 km for 30 s."""
        node, actor, err = self._check_weapon_prereqs(ship_id)
        if err or node is None or actor is None:
            return {"ok": False, "reason": err or "unknown_ship"}
        if int(self.sensor_ping_cooldown_until_ns.get(ship_id, 0)) > int(now_ns):
            return {"ok": False, "reason": "ping_cooling"}
        if float(actor.systems.pd_capacitor_mj) < SENSOR_PING_CAP_COST_MJ:
            return {"ok": False, "reason": "capacitor_low"}
        actor.systems.pd_capacitor_mj = max(0.0, float(actor.systems.pd_capacitor_mj) - SENSOR_PING_CAP_COST_MJ)
        self.sensor_ping_until_ns[ship_id] = int(now_ns) + int(round(SENSOR_PING_DURATION_S * NS_PER_SECOND))
        self.sensor_ping_cooldown_until_ns[ship_id] = int(now_ns) + int(round(SENSOR_PING_COOLDOWN_S * NS_PER_SECOND))
        # Active LIDAR sweep also briefly raises own emission visibility!
        self._mark_weapons_hot(ship_id, now_ns, reason="lidar_ping")
        # Count newly detected unoccluded contacts in 30 km
        detected_ids: list[str] = []
        for other_sid, other_n in self.scheduler.nodes.items():
            if other_sid == ship_id or other_n.fidelity == "DESTROYED" or other_n.primary_body_id != node.primary_body_id:
                continue
            det, _ = self.is_sensor_detected_by(ship_id, other_sid, now_ns)
            if det:
                detected_ids.append(other_sid)
        ev = self.runtime._record_event(
            kind="pu_sensor_ping",
            priority=15,
            entity_id=ship_id,
            principal_id=principal_id,
            payload={"range_m": SENSOR_PING_RANGE_M, "detected_count": len(detected_ids), "session": session},
        )
        return {
            "ok": True,
            "range_m": SENSOR_PING_RANGE_M,
            "duration_s": SENSOR_PING_DURATION_S,
            "detected_count": len(detected_ids),
            "event_seq": ev["event_seq"],
        }

    def apply_combat_hit(
        self,
        target_id: str,
        *,
        damage: float,
        attacker_id: str,
        weapon_label: str,
        now_ns: int,
        preferred_subsystem: str | None = None,
    ) -> dict[str, Any]:
        """Apply symmetric physical subsystem & compartment damage; destroy ship into orbiting WRECK on lethal kill."""
        node = self.scheduler.nodes.get(target_id)
        rec = self.runtime.registry.get(target_id)
        if node is None or rec is None or not isinstance(rec.actor, ShipActor):
            return {"hit": False, "destroyed": False}
        if node.fidelity == "DESTROYED" or rec.lifecycle == "DESTROYED":
            return {"hit": False, "destroyed": False}

        actor: ShipActor = rec.actor
        tick = int(self.runtime.clock.tick_index)
        hit_key, hit_node = actor.apply_incoming_hit(
            tick,
            float(damage),
            targeted=bool(preferred_subsystem),
            preferred_subsystem=preferred_subsystem,
            label=weapon_label,
        )
        # Sync physical subsystem/compartment consequences straight into HybridShipNode.engineering
        eng = node.engineering
        reactor_h = float(actor.subsystems.node("reactor").health)
        radiator_h = float(actor.subsystems.node("radiators").health)
        da_h = float(actor.subsystems.node("drive_a").health)
        db_h = float(actor.subsystems.node("drive_b").health)
        base_pwr = float(getattr(actor.systems, "reactor_max_mw", 50.0)) * 1_000_000.0
        if eng.reactor_power_w > 0.0:
            eng.reactor_power_w = max(eng.hotel_load_w * 0.5, min(eng.reactor_power_w, max(eng.reactor_power_w * max(0.25, reactor_h), base_pwr * 0.1)))
        if hit_key == "radiators":
            eng.radiator_area_m2 = max(2.0, float(eng.radiator_area_m2) * max(0.35, radiator_h))
        if hit_key in ("drive_a", "drive_b"):
            eng.wear = clamp(float(eng.wear) + float(damage) * 0.25, 0.0, 1.0)
        # Compartment breach introduces real O2 leak (D03 vulnerability!)
        breach_total = sum(float(getattr(c, "breach_rate", 0.0)) for c in actor.compartments.compartments.values())
        if breach_total > 0.0:
            eng.o2_leak_kg_s = max(float(eng.o2_leak_kg_s), min(0.008, breach_total * 0.004))
        self.active_dc_ships.add(str(target_id))
        # Physical structural integrity drops proportionally to kinetic/warhead damage (no arbitrary HP bar; reflects real damage)
        eng.hull_integrity = clamp(float(eng.hull_integrity) - float(damage) * 0.42, 0.0, 1.0)

        # Check lethal mission-kill conditions (reactor destroyed or hull shatter)
        destroy_reason: str | None = None
        if actor.subsystems.node("reactor").status == "DESTROYED":
            destroy_reason = "combat_reactor_breach"
        elif eng.hull_integrity <= 0.0 or (
            actor.subsystems.mission_kill() and da_h <= 0.0 and db_h <= 0.0 and eng.hull_integrity <= 0.20
        ):
            destroy_reason = "combat_hull_shatter"

        self.runtime._record_event(
            kind="pu_combat_hit",
            priority=5,
            entity_id=target_id,
            payload={
                "attacker_id": attacker_id,
                "weapon": weapon_label,
                "subsystem": hit_key,
                "subsystem_status": hit_node["status"] if hit_node else None,
                "damage": round(float(damage), 3),
                "hull_integrity": round(float(eng.hull_integrity), 3),
                "o2_leak_kg_s": round(float(eng.o2_leak_kg_s), 6),
            },
        )
        wreck_id: str | None = None
        if destroy_reason is not None:
            wreck_id = self._destroy_ship_in_combat(target_id, attacker_id=attacker_id, reason=destroy_reason, now_ns=now_ns)
            self._emit_fx(attacker_id, "target_neutralized", now_ns)
            self._emit_fx(target_id, "hull_impact", now_ns)
        else:
            self._emit_fx(attacker_id, "target_subsystem_hit", now_ns)
            self._emit_fx(target_id, "hull_impact", now_ns)
        rec.revision += 1
        return {
            "hit": True,
            "subsystem": hit_key,
            "hull_integrity": round(float(eng.hull_integrity), 3),
            "destroyed": destroy_reason is not None,
            "destroy_reason": destroy_reason,
            "wreck_id": wreck_id,
        }

    def _destroy_ship_in_combat(
        self,
        ship_id: str,
        *,
        attacker_id: str,
        reason: str,
        now_ns: int,
    ) -> str | None:
        node = self.scheduler.nodes.get(ship_id)
        rec = self.runtime.registry.get(ship_id)
        if node is None or rec is None:
            return None
        # Sync exact final kinematics onto actor before tombstone & wreck creation
        if isinstance(rec.actor, ShipActor):
            rec.actor.motion.position = tuple(node.position_m)
            rec.actor.motion.velocity = tuple(node.velocity_mps)
            rec.actor.motion.q = tuple(node.q_wxyz)
            rec.actor.requested = 0.0
            rec.actor.delivered = 0.0
            rec.actor.rcs_force = ZERO
        node.fidelity = "DESTROYED"
        node.engineering.destroyed = True
        node.engineering.destroy_reason = str(reason)
        node.last_delivered_thrust_n = 0.0
        node.thrust_controller = None
        self.jammer_ships.discard(str(ship_id))
        self.active_dc_ships.discard(str(ship_id))

        _, wreck = self.runtime.destroy_entity(ship_id, reason=reason, spawn_wreck=True)
        wreck_id = wreck.entity_id if wreck is not None else f"wreck_{ship_id}_{int(now_ns)}"
        if wreck is not None:
            hull_id = str(rec.actor.systems.hull_id) if isinstance(rec.actor, ShipActor) else "corvette_escort"
            dry_kg = float(node.engineering.dry_mass_kg)
            wreck.manifest.update({
                "origin_entity_id": ship_id,
                "attacker_id": attacker_id,
                "hull_id": hull_id,
                "reason": str(reason),
                "primary_body_id": str(node.primary_body_id),
                "position_m": [float(c) for c in node.position_m],
                "velocity_mps": [float(c) for c in node.velocity_mps],
                "epoch_ns": int(now_ns),
                "dry_mass_kg": round(dry_kg, 2),
                "salvage_alloy_kg": round(max(25.0, min(800.0, dry_kg * 0.12)), 2),
                "salvaged_alloy_kg": 0.0,
            })
            wreck.frame_id = f"BCI:{node.primary_body_id}"
            wreck.epoch_ns = int(now_ns)
            wreck.revision += 1

        if self.on_ship_destroyed is not None:
            self.on_ship_destroyed(ship_id, int(now_ns), reason, wreck_id)
        return wreck_id

    def handle_engineering_action(
        self,
        ship_id: str,
        action: str,
        params: dict[str, Any],
        *,
        principal_id: str,
        session: str,
        now_ns: int,
    ) -> dict[str, Any]:
        """Authoritative PU multi-crew Engineering & 6-deck Damage Control actions (PU-23, ADR-111)."""
        node = self.scheduler.nodes.get(ship_id)
        rec = self.runtime.registry.get(ship_id)
        if node is None or rec is None or not isinstance(rec.actor, ShipActor):
            return {"ok": False, "reason": "unknown_ship"}
        if node.fidelity == "DESTROYED" or rec.lifecycle == "DESTROYED":
            return {"ok": False, "reason": "ship_destroyed"}
        actor: ShipActor = rec.actor
        eng_owner = actor.pilot.seats.get("engineering")
        if eng_owner is not None and eng_owner != session:
            return {"ok": False, "reason": "occupied"}

        act = str(action or "").strip().lower()
        eng = node.engineering

        if act == "radiator_deploy":
            dep = bool(params.get("deployed", not bool(eng.radiator_deployed)))
            eng.radiator_deployed = dep
            actor.systems.radiator_deployed = dep
            ev = self.runtime._record_event(
                kind="pu_radiator_toggled",
                priority=20,
                entity_id=ship_id,
                principal_id=principal_id,
                payload={"deployed": dep, "session": session},
            )
            return {"ok": True, "reason": "radiator_deployed" if dep else "radiator_retracted", "radiator_deployed": dep, "event_seq": ev["event_seq"]}

        if act == "field_patch":
            tgt = str(params.get("target", "")).strip().lower()
            if tgt not in SUBSYSTEM_KEYS or tgt not in actor.subsystems.nodes:
                return {"ok": False, "reason": f"unknown_subsystem:{tgt}"}
            sn = actor.subsystems.nodes[tgt]
            if float(sn.health) <= 0.0 or sn.status == "DESTROYED":
                return {"ok": False, "reason": "subsystem_destroyed"}
            if float(sn.health) >= FIELD_PATCH_CAP - 1e-6:
                return {"ok": False, "reason": "already_at_field_cap"}
            if float(eng.battery_j) < FIELD_PATCH_BATTERY_J:
                return {"ok": False, "reason": "insufficient_battery"}
            eng.battery_j = max(0.0, float(eng.battery_j) - FIELD_PATCH_BATTERY_J)
            vac_pen = float(actor.compartments.engineering_vacuum_penalty())
            gain = 0.35 * vac_pen
            sn.health = clamp(min(FIELD_PATCH_CAP, float(sn.health) + gain), 0.0, FIELD_PATCH_CAP)
            sn.status = "NOMINAL" if sn.health >= 0.70 else ("DEGRADED" if sn.health >= 0.35 else "OFFLINE")
            base_specs = starter_engineering_specs_for_drive(node.profile.profile_id)
            if tgt == "reactor":
                eng.reactor_power_w = max(float(eng.reactor_power_w), float(base_specs["reactor_power_w"]) * float(sn.health))
            elif tgt == "radiators":
                eng.radiator_area_m2 = max(float(eng.radiator_area_m2), float(base_specs["radiator_area_m2"]) * float(sn.health))
            ev = self.runtime._record_event(
                kind="pu_field_patch",
                priority=20,
                entity_id=ship_id,
                principal_id=principal_id,
                payload={"target": tgt, "health": round(float(sn.health), 3), "status": sn.status, "session": session},
            )
            return {
                "ok": True,
                "reason": "field_patch_complete",
                "target": tgt,
                "health": round(float(sn.health), 3),
                "status": sn.status,
                "battery_j": round(float(eng.battery_j), 1),
                "event_seq": ev["event_seq"],
            }

        if act == "vent_comp":
            tgt = str(params.get("target", "all")).strip().lower()
            vent = bool(params.get("vent", True))
            comps = actor.compartments._resolve_targets(tgt)
            if not comps:
                return {"ok": False, "reason": f"unknown_compartment:{tgt}"}
            o2_spent = 0.0
            if not vent:
                need_decks = sum(1 for c in comps if float(c.pressure_kpa) < 95.0 or c.vent_open)
                o2_cost = need_decks * REPRESSURIZE_O2_KG_PER_DECK
                if o2_cost > 0.0 and float(eng.o2_kg) < o2_cost:
                    return {"ok": False, "reason": "insufficient_o2"}
                eng.o2_kg = max(0.0, float(eng.o2_kg) - o2_cost)
                o2_spent = o2_cost
            ok, msg, changed = actor.compartments.set_vent(tgt, vent)
            if not ok:
                return {"ok": False, "reason": msg}
            self.active_dc_ships.add(str(ship_id))
            ev = self.runtime._record_event(
                kind="pu_compartment_vent",
                priority=20,
                entity_id=ship_id,
                principal_id=principal_id,
                payload={"target": tgt, "vent": vent, "changed": changed, "o2_spent_kg": round(o2_spent, 3), "session": session},
            )
            return {"ok": True, "reason": msg, "changed": changed, "o2_spent_kg": round(o2_spent, 3), "event_seq": ev["event_seq"]}

        if act == "hatch_seal":
            tgt = str(params.get("target", "")).strip().lower()
            sealed = bool(params.get("sealed", True))
            ok, msg, changed = actor.compartments.set_hatch(tgt, sealed)
            if not ok:
                return {"ok": False, "reason": msg}
            self.active_dc_ships.add(str(ship_id))
            ev = self.runtime._record_event(
                kind="pu_hatch_seal",
                priority=20,
                entity_id=ship_id,
                principal_id=principal_id,
                payload={"target": tgt, "sealed": sealed, "changed": changed, "session": session},
            )
            return {"ok": True, "reason": msg, "changed": changed, "event_seq": ev["event_seq"]}

        if act == "dc_send":
            tgt = str(params.get("target", "")).strip().lower()
            ok, msg = actor.compartments.send_dc(tgt)
            if not ok:
                return {"ok": False, "reason": msg}
            if actor.compartments.active_dc_deck():
                self.active_dc_ships.add(str(ship_id))
            ev = self.runtime._record_event(
                kind="pu_dc_dispatched",
                priority=20,
                entity_id=ship_id,
                principal_id=principal_id,
                payload={"target": actor.compartments.active_dc_deck() or "recall", "session": session},
            )
            return {"ok": True, "reason": msg, "dc_deck": actor.compartments.active_dc_deck(), "event_seq": ev["event_seq"]}

        if act == "inject_juice":
            if int(actor.systems.juice_doses) <= 0:
                return {"ok": False, "reason": "no_juice_doses"}
            if float(eng.stim_load) >= 0.85:
                return {"ok": False, "reason": "stim_overdose_risk"}
            actor.systems.juice_doses = max(0, int(actor.systems.juice_doses) - 1)
            eng.juice_timer_s = max(float(eng.juice_timer_s), 60.0)
            actor.systems.juice_active_ticks = int(round(eng.juice_timer_s * 60.0))
            eng.stim_load = clamp(float(eng.stim_load) + 0.30, 0.0, 1.0)
            eng.crew_stress = max(0.0, float(eng.crew_stress) - 0.20)
            if eng.g_loc_active and eng.crew_stress <= 0.65:
                eng.g_loc_active = False
            ev = self.runtime._record_event(
                kind="pu_juice_injected",
                priority=20,
                entity_id=ship_id,
                principal_id=principal_id,
                payload={"juice_doses": int(actor.systems.juice_doses), "juice_timer_s": round(eng.juice_timer_s, 1), "stim_load": round(eng.stim_load, 3), "session": session},
            )
            return {
                "ok": True,
                "reason": "juice_injected",
                "juice_doses": int(actor.systems.juice_doses),
                "juice_timer_s": round(float(eng.juice_timer_s), 1),
                "stim_load": round(float(eng.stim_load), 3),
                "event_seq": ev["event_seq"],
            }

        if act == "breaker":
            tgt = str(params.get("target", "")).strip().lower()
            st = str(params.get("state", "reset")).strip().lower()
            if tgt != "hud":
                return {"ok": False, "reason": f"unknown_breaker:{tgt}"}
            if st in ("reset", "on", "restore"):
                if not bool(getattr(actor.systems, "hud_bus_online", True)):
                    if float(eng.battery_j) < HUD_BREAKER_RESET_BATTERY_J:
                        return {"ok": False, "reason": "insufficient_battery"}
                    eng.battery_j = max(0.0, float(eng.battery_j) - HUD_BREAKER_RESET_BATTERY_J)
                actor.systems.hud_bus_online = True
                ev = self.runtime._record_event(
                    kind="pu_breaker_reset",
                    priority=20,
                    entity_id=ship_id,
                    principal_id=principal_id,
                    payload={"target": "hud", "hud_bus_online": True, "session": session},
                )
                return {
                    "ok": True,
                    "reason": "hud_bus_restored",
                    "hud_bus_online": True,
                    "battery_j": round(float(eng.battery_j), 1),
                    "event_seq": ev["event_seq"],
                }
            if st in ("trip", "off"):
                actor.systems.hud_bus_online = False
                ev = self.runtime._record_event(
                    kind="pu_breaker_tripped",
                    priority=20,
                    entity_id=ship_id,
                    principal_id=principal_id,
                    payload={"target": "hud", "hud_bus_online": False, "session": session},
                )
                return {"ok": True, "reason": "hud_bus_tripped", "hud_bus_online": False, "event_seq": ev["event_seq"]}
            return {"ok": False, "reason": f"invalid_breaker_state:{st}"}

        return {"ok": False, "reason": f"unsupported_engineering_action:{act}"}

    def post_crew_chat(
        self,
        ship_id: str,
        *,
        principal_id: str,
        session: str,
        text: str,
        now_ns: int,
    ) -> dict[str, Any]:
        """Append a ship-private crew chat message synced live across Godot & Web clients (PU-24)."""
        rec = self.runtime.registry.get(ship_id)
        if rec is None or not isinstance(rec.actor, ShipActor):
            return {"ok": False, "reason": "unknown_ship"}
        clean = " ".join(str(text or "").strip().split())[:240]
        if not clean:
            return {"ok": False, "reason": "empty_chat_message"}
        actor: ShipActor = rec.actor
        seat_tag = "crew"
        for sname in ("helm", "engineering", "ops", "command", "tactical"):
            owner = actor.pilot.seats.get(sname)
            if owner and (owner == session or owner == principal_id or str(owner).startswith(f"{principal_id}:")):
                seat_tag = sname
                break
        self.chat_seq += 1
        msg = {
            "id": int(self.chat_seq),
            "sender": str(principal_id),
            "seat": seat_tag,
            "text": clean,
            "tick": int(self.runtime.clock.tick_index),
            "epoch_ns": int(now_ns),
        }
        buf = self.ship_chat.setdefault(str(ship_id), [])
        buf.append(msg)
        if len(buf) > MAX_SHIP_CHAT_MESSAGES:
            del buf[:-MAX_SHIP_CHAT_MESSAGES]
        rec.revision += 1
        self.runtime.revision += 1
        ev = self.runtime._record_event(
            kind="pu_crew_chat",
            priority=25,
            entity_id=ship_id,
            principal_id=principal_id,
            payload={"chat_id": msg["id"], "seat": seat_tag, "text": clean, "session": session},
        )
        return {"ok": True, "reason": "chat_posted", "message": msg, "event_seq": ev["event_seq"]}

    def handle_ops_action(
        self,
        ship_id: str,
        action: str,
        params: dict[str, Any],
        *,
        principal_id: str,
        session: str,
        now_ns: int,
        auth: Any | None = None,
    ) -> dict[str, Any]:
        """Authoritative PU multi-crew Ops fire-control, called-shot & EW jammer actions (PU-23, ADR-111)."""
        node = self.scheduler.nodes.get(ship_id)
        rec = self.runtime.registry.get(ship_id)
        if node is None or rec is None or not isinstance(rec.actor, ShipActor):
            return {"ok": False, "reason": "unknown_ship"}
        if node.fidelity == "DESTROYED" or rec.lifecycle == "DESTROYED":
            return {"ok": False, "reason": "ship_destroyed"}
        actor: ShipActor = rec.actor
        ops_owner = actor.pilot.seats.get("ops")
        if ops_owner is not None and ops_owner != session:
            return {"ok": False, "reason": "occupied"}

        act = str(action or "").strip().lower()
        if act == "target_subsystem":
            raw_sub = str(params.get("subsystem", "auto")).strip().lower()
            if raw_sub in ("", "auto", "none"):
                actor.target_subsystem = None
            elif raw_sub in SUBSYSTEM_KEYS:
                actor.target_subsystem = raw_sub
            else:
                return {"ok": False, "reason": f"unknown_subsystem:{raw_sub}"}
            ev = self.runtime._record_event(
                kind="pu_target_subsystem",
                priority=25,
                entity_id=ship_id,
                principal_id=principal_id,
                payload={"target_subsystem": actor.target_subsystem or "auto", "session": session},
            )
            return {"ok": True, "reason": "target_subsystem_set", "target_subsystem": actor.target_subsystem or "auto", "event_seq": ev["event_seq"]}

        if act == "set_jammer":
            enabled = bool(params.get("enabled", ship_id not in self.jammer_ships))
            if enabled:
                if float(node.engineering.battery_j) < 1_000_000.0:
                    return {"ok": False, "reason": "insufficient_battery"}
                self.jammer_ships.add(str(ship_id))
            else:
                self.jammer_ships.discard(str(ship_id))
            actor.systems.jammer_enabled = enabled
            ev = self.runtime._record_event(
                kind="pu_jammer_toggled",
                priority=20,
                entity_id=ship_id,
                principal_id=principal_id,
                payload={"enabled": enabled, "session": session},
            )
            return {"ok": True, "reason": "jammer_enabled" if enabled else "jammer_disabled", "jammer_active": enabled, "event_seq": ev["event_seq"]}

        if act == "sensor_ping":
            return self.trigger_sensor_ping(ship_id, principal_id=principal_id, session=session, now_ns=now_ns)
        if act in ("fire_forward", "fire"):
            tid = str(params.get("target_id") or "").strip() or None
            sub_t = str(params.get("target_subsystem") or "").strip().lower() or None
            return self.fire_railgun(ship_id, principal_id=principal_id, session=session, target_id=tid, target_subsystem=sub_t, now_ns=now_ns, auth=auth)
        if act in ("launch_torpedo", "launch_ordnance", "launch_salvo"):
            tid = str(params.get("target_id") or "").strip() or None
            okind = "torpedo" if act == "launch_torpedo" else str(params.get("ordnance_kind") or "auto")
            sub_t = str(params.get("target_subsystem") or "").strip().lower() or None
            return self.launch_ordnance(ship_id, principal_id=principal_id, session=session, target_id=tid, ordnance_kind=okind, target_subsystem=sub_t, now_ns=now_ns, auth=auth)
        if act == "launch_countermeasure":
            return self.launch_countermeasure(ship_id, principal_id=principal_id, session=session, now_ns=now_ns)
        if act == "set_pdc_mode":
            return self.set_pdc_mode(ship_id, mode=str(params.get("mode", "")), principal_id=principal_id, session=session)
        if act == "launch_probe":
            return self.launch_probe(
                ship_id,
                principal_id=principal_id,
                session=session,
                dir_world=params.get("dir_world"),
                point_m=params.get("point_m"),
                target_id=str(params.get("target_id") or "").strip() or None,
                now_ns=now_ns,
                auth=auth,
            )
        if act == "pulse_probe":
            return self.pulse_probe(
                ship_id,
                principal_id=principal_id,
                session=session,
                probe_id=str(params.get("probe_id") or "").strip() or None,
                now_ns=now_ns,
            )
        return {"ok": False, "reason": f"unsupported_ops_action:{act}"}

    def launch_probe(
        self,
        ship_id: str,
        *,
        principal_id: str,
        session: str,
        dir_world: Any | None = None,
        point_m: Any | None = None,
        target_id: str | None = None,
        now_ns: int,
        auth: Any | None = None,
    ) -> dict[str, Any]:
        """Cold-gas ballistic launch of a stealth Recon Sensor Probe (PU-27, ADR-115).

        Does NOT mark the launching ship weapons_hot (stealth cold-gas ejection), spends finite
        probe_ammo & 0.4 MJ capacitor, and applies real Newton's 3rd law recoil.
        """
        node, actor, err = self._check_weapon_prereqs(ship_id)
        if err or node is None or actor is None:
            return {"ok": False, "reason": err or "unknown_ship"}
        ops_owner = actor.pilot.seats.get("ops")
        if ops_owner is not None and ops_owner != session:
            return {"ok": False, "reason": "occupied"}
        sys_obj = actor.systems
        if int(getattr(sys_obj, "probe_ammo", 0)) <= 0:
            return {"ok": False, "reason": "out_of_probes"}
        if float(sys_obj.pd_capacitor_mj) < PU_PROBE_CAP_COST_MJ:
            return {"ok": False, "reason": "capacitor_low"}
        active_mine = sum(1 for p in self.probes if p.get("active", True) and p.get("owner_ship") == ship_id)
        if active_mine >= MAX_PU_PROBES_PER_SHIP:
            return {"ok": False, "reason": "max_active_probes_reached"}

        u_dir: tuple[float, float, float] | None = None
        if isinstance(dir_world, (list, tuple)) and len(dir_world) == 3:
            try:
                v = (float(dir_world[0]), float(dir_world[1]), float(dir_world[2]))
                if all(math.isfinite(c) for c in v) and norm(v) > 1e-6:
                    u_dir = normalize(v)
            except (TypeError, ValueError):
                u_dir = None
        if u_dir is None and isinstance(point_m, (list, tuple)) and len(point_m) == 3:
            try:
                # point_m from 3D CIC is ship-relative meters in server-subtracted PU bridge_view!
                v = (float(point_m[0]), float(point_m[1]), float(point_m[2]))
                if all(math.isfinite(c) for c in v) and norm(v) > 1e-3:
                    u_dir = normalize(v)
            except (TypeError, ValueError):
                u_dir = None
        if u_dir is None and target_id:
            if target_id in self.scheduler.nodes and (auth is None or self.is_visible_for_targeting(ship_id, principal_id, target_id, now_ns, auth)):
                rel = sub(self.scheduler.nodes[target_id].position_m, node.position_m)
                if norm(rel) > 1.0:
                    u_dir = normalize(rel)
            elif target_id in self.catalogue.stations and self.catalogue.stations[target_id].public_visible:
                st_sv = self.catalogue.station_state_bci(target_id, int(now_ns))
                if st_sv.frame_id == node.frame_id:
                    rel = sub(st_sv.position_m, node.position_m)
                    if norm(rel) > 1.0:
                        u_dir = normalize(rel)
        if u_dir is None:
            u_dir = normalize(rotate(node.q_wxyz, (1.0, 0.0, 0.0)), fallback=(1.0, 0.0, 0.0))

        sys_obj.probe_ammo = max(0, int(sys_obj.probe_ammo) - 1)
        sys_obj.pd_capacitor_mj = max(0.0, float(sys_obj.pd_capacitor_mj) - PU_PROBE_CAP_COST_MJ)
        recoil_dv = (PU_PROBE_MASS_KG * PU_PROBE_EJECT_SPEED_MPS) / max(1.0, float(node.engineering.total_mass_kg))
        node.velocity_mps = add(node.velocity_mps, scale(u_dir, -recoil_dv))
        actor.motion.velocity = node.velocity_mps
        if node.fidelity in ("COAST_ANALYTIC", "COAST_NUMERIC"):
            node.fidelity = "ACTIVE"

        self.probe_seq += 1
        pid = f"pu_prb_{self.probe_seq}"
        start_pos = add(node.position_m, scale(u_dir, max(24.0, float(node.collision_radius_m) + 6.0)))
        start_vel = add(node.velocity_mps, scale(u_dir, PU_PROBE_EJECT_SPEED_MPS))
        rec_s = self.runtime.registry.get(ship_id)
        prb = {
            "id": pid,
            "label": f"PRB-{self.probe_seq}",
            "owner_ship": str(ship_id),
            "faction": str(getattr(rec_s, "faction", "") or node.faction or ""),
            "primary_body_id": node.primary_body_id,
            "position_m": [float(c) for c in start_pos],
            "velocity_mps": [float(c) for c in start_vel],
            "dir_world": [round(float(c), 5) for c in u_dir],
            "ttl_s": PU_PROBE_TTL_S,
            "max_ttl_s": PU_PROBE_TTL_S,
            "pulse_rem_s": 0.0,
            "pulse_used": False,
            "range_m": PU_PROBE_PASSIVE_RANGE_M,
            "active": True,
        }
        self.probes.append(prb)
        self._emit_fx(ship_id, "probe_launched", now_ns)
        ev = self.runtime._record_event(
            kind="pu_probe_launched",
            priority=20,
            entity_id=ship_id,
            principal_id=principal_id,
            payload={"probe_id": pid, "probe_ammo_left": int(sys_obj.probe_ammo), "session": session},
        )
        return {
            "ok": True,
            "reason": "probe_launched",
            "probe_id": pid,
            "probe_ammo": int(sys_obj.probe_ammo),
            "recoil_dv_mps": round(recoil_dv, 5),
            "event_seq": ev["event_seq"],
        }

    def pulse_probe(
        self,
        ship_id: str,
        *,
        principal_id: str,
        session: str,
        probe_id: str | None = None,
        now_ns: int,
    ) -> dict[str, Any]:
        """Trigger one-shot 20 km active pulse on an active friendly Recon Probe without lighting up own ship."""
        node = self.scheduler.nodes.get(ship_id)
        rec = self.runtime.registry.get(ship_id)
        if node is None or rec is None or not isinstance(rec.actor, ShipActor):
            return {"ok": False, "reason": "unknown_ship"}
        if node.fidelity == "DESTROYED" or rec.lifecycle == "DESTROYED":
            return {"ok": False, "reason": "ship_destroyed"}
        actor: ShipActor = rec.actor
        ops_owner = actor.pilot.seats.get("ops")
        if ops_owner is not None and ops_owner != session:
            return {"ok": False, "reason": "occupied"}

        target_prb: dict[str, Any] | None = None
        if probe_id:
            for p in self.probes:
                if p.get("active", True) and p.get("owner_ship") == ship_id and str(p.get("id")) == probe_id:
                    target_prb = p
                    break
            if target_prb is None:
                return {"ok": False, "reason": "unknown_probe"}
            if bool(target_prb.get("pulse_used", False)):
                return {"ok": False, "reason": "probe_pulse_used"}
        else:
            for p in reversed(self.probes):
                if p.get("active", True) and p.get("owner_ship") == ship_id and not bool(p.get("pulse_used", False)):
                    target_prb = p
                    break
            if target_prb is None:
                has_any = any(p.get("active", True) and p.get("owner_ship") == ship_id for p in self.probes)
                return {"ok": False, "reason": "probe_pulse_used" if has_any else "no_active_probe"}

        target_prb["pulse_used"] = True
        target_prb["pulse_rem_s"] = PU_PROBE_PULSE_DURATION_S
        target_prb["range_m"] = PU_PROBE_PULSE_RANGE_M
        self._emit_fx(ship_id, "probe_pulsed", now_ns)
        ev = self.runtime._record_event(
            kind="pu_probe_pulsed",
            priority=20,
            entity_id=ship_id,
            principal_id=principal_id,
            payload={"probe_id": target_prb["id"], "range_m": PU_PROBE_PULSE_RANGE_M, "session": session},
        )
        return {
            "ok": True,
            "reason": "probe_pulsed",
            "probe_id": target_prb["id"],
            "range_m": PU_PROBE_PULSE_RANGE_M,
            "event_seq": ev["event_seq"],
        }

    def _step_probes(self, dt_s: float, now_ns: int) -> None:
        """Advance active Recon Probes under multi-body gravity & resolve hostile PDC intercepts."""
        if not self.probes:
            return
        for prb in self.probes:
            if not prb.get("active", True):
                continue
            prb["ttl_s"] = float(prb.get("ttl_s", 0.0)) - dt_s
            if float(prb.get("pulse_rem_s", 0.0)) > 0.0:
                prb["pulse_rem_s"] = max(0.0, float(prb["pulse_rem_s"]) - dt_s)
                if prb["pulse_rem_s"] <= 0.0:
                    prb["range_m"] = PU_PROBE_PASSIVE_RANGE_M
                    prb["ttl_s"] = min(float(prb["ttl_s"]), PU_PROBE_POST_PULSE_TTL_S)
            if prb["ttl_s"] <= 0.0:
                prb["active"] = False
                continue

            p0 = tuple(float(c) for c in prb["position_m"])
            vel = tuple(float(c) for c in prb["velocity_mps"])
            body_id = str(prb.get("primary_body_id", "ceres"))
            acc = multi_body_accel_bci(p0, body_id, int(now_ns), self.catalogue)
            vel1 = add(vel, scale(acc, dt_s))
            p1 = add(p0, scale(vel1, dt_s))
            body = self.catalogue.bodies.get(body_id)
            if body is not None and _segment_occluded_by_sphere(p0, p1, ZERO, float(body.radius_m)):
                prb["active"] = False
                continue
            prb["position_m"] = [float(c) for c in p1]
            prb["velocity_mps"] = [float(c) for c in vel1]

            # Hostile PDC batteries intercept enemy probes inside 900 m spending real finite PDC ammo!
            owner_s = str(prb.get("owner_ship", ""))
            for sid_h, node_h in self.scheduler.nodes.items():
                if sid_h == owner_s or node_h.fidelity in ("DESTROYED", "DOCKED") or node_h.primary_body_id != body_id:
                    continue
                if not self.is_hostile_pair(owner_s, sid_h):
                    continue
                d_h = norm(sub(p1, node_h.position_m))
                if d_h > PU_PROBE_PDC_INTERCEPT_RANGE_M:
                    continue
                rec_h = self.runtime.registry.get(sid_h)
                if rec_h is None or not isinstance(rec_h.actor, ShipActor):
                    continue
                a_h: ShipActor = rec_h.actor
                pdc_m = str(getattr(a_h.pdc, "mode", "HOLD")).upper()
                if pdc_m not in ("INTERCEPT", "BOTH") and not bool(getattr(rec_h, "is_npc", False)):
                    continue
                if int(a_h.systems.pd_ammo) >= 2 and float(a_h.systems.pd_capacitor_mj) >= 1.2:
                    a_h.systems.pd_ammo = max(0, int(a_h.systems.pd_ammo) - 2)
                    a_h.systems.pd_capacitor_mj = max(0.0, float(a_h.systems.pd_capacitor_mj) - 1.2)
                    prb["active"] = False
                    self.tracer_seq += 1
                    self.recent_tracers.append({
                        "id": f"pu_trc_{self.tracer_seq}",
                        "primary_body_id": body_id,
                        "owner_ship": sid_h,
                        "start_m": [float(c) for c in node_h.position_m],
                        "end_m": [float(c) for c in p1],
                        "expires_ns": int(now_ns) + int(0.30 * NS_PER_SECOND),
                    })
                    self._emit_fx(owner_s, "probe_intercepted", now_ns)
                    self.runtime._record_event(
                        kind="pu_probe_intercepted",
                        priority=20,
                        entity_id=owner_s,
                        payload={"probe_id": prb["id"], "interceptor_ship": sid_h, "range_m": round(d_h, 1)},
                    )
                    break
        self.probes = [p for p in self.probes if p.get("active", True)]

    def transfer_ship_supply(
        self,
        donor_ship_id: str,
        *,
        target_ship_id: str,
        resource: str,
        amount: float | None = None,
        principal_id: str,
        session: str,
        now_ns: int,
        auth: Any | None = None,
    ) -> dict[str, Any]:
        """Authoritative conserved ship-to-ship underway resupply umbilical (PU-26, ADR-114).

        Enforces:
          - 1:1 physical umbilical corridor (`<= 150 m`, `<= 2.5 m/s` relative speed), same primary body,
            unobstructed planetoid LOS, both ships undocked and alive.
          - Strict A21 FoW visibility + non-hostile target consent + live donor `engineering` seat ownership.
          - Exact mass/integer-ammo conservation (`donor + receiver == const`) and thermodynamic `92%`
            battery line transfer efficiency (`8%` real Joule waste heat into donor & receiver heatsinks).
        """
        d_sid = str(donor_ship_id or "").strip()
        r_sid = str(target_ship_id or "").strip()
        if not r_sid:
            return {"ok": False, "reason": "target_ship_required"}
        if d_sid == r_sid:
            return {"ok": False, "reason": "cannot_resupply_self"}

        d_node = self.scheduler.nodes.get(d_sid)
        d_rec = self.runtime.registry.get(d_sid)
        if d_node is None or d_rec is None or not isinstance(d_rec.actor, ShipActor):
            return {"ok": False, "reason": "unknown_ship"}
        if d_node.fidelity == "DESTROYED" or d_rec.lifecycle == "DESTROYED":
            return {"ok": False, "reason": "ship_destroyed"}
        d_actor: ShipActor = d_rec.actor
        eng_owner = d_actor.pilot.seats.get("engineering")
        if eng_owner is not None and eng_owner != session:
            return {"ok": False, "reason": "occupied"}

        r_node = self.scheduler.nodes.get(r_sid)
        r_rec = self.runtime.registry.get(r_sid)
        if r_node is None or r_rec is None or not isinstance(r_rec.actor, ShipActor):
            return {"ok": False, "reason": "target_not_visible"}
        if auth is not None and not auth.can_view_ship(principal_id, r_sid):
            return {"ok": False, "reason": "target_not_visible"}
        if r_node.fidelity == "DESTROYED" or r_rec.lifecycle == "DESTROYED":
            return {"ok": False, "reason": "target_destroyed"}
        if self.is_hostile_pair(d_sid, r_sid):
            return {"ok": False, "reason": "hostile_target_refused"}
        if d_node.fidelity == "DOCKED" or r_node.fidelity == "DOCKED":
            return {"ok": False, "reason": "ship_docked_use_station_services"}
        if d_node.primary_body_id != r_node.primary_body_id:
            return {"ok": False, "reason": "different_primary_body"}

        dist_m = norm(sub(r_node.position_m, d_node.position_m))
        rel_spd = norm(sub(r_node.velocity_mps, d_node.velocity_mps))
        if dist_m > UMBILICAL_MAX_RANGE_M:
            return {"ok": False, "reason": "outside_umbilical_range", "distance_m": round(dist_m, 2), "max_range_m": UMBILICAL_MAX_RANGE_M}
        if rel_spd > UMBILICAL_MAX_REL_SPEED_MPS:
            return {"ok": False, "reason": "relative_speed_too_high", "rel_speed_mps": round(rel_spd, 3), "max_rel_speed_mps": UMBILICAL_MAX_REL_SPEED_MPS}
        body = self.catalogue.bodies.get(d_node.primary_body_id)
        if body is not None and _segment_occluded_by_sphere(d_node.position_m, r_node.position_m, ZERO, float(body.radius_m) * 1.005):
            return {"ok": False, "reason": "line_of_sight_occluded"}

        res_key = str(resource or "").strip().lower()
        spec = UMBILICAL_RESOURCE_SPECS.get(res_key)
        if spec is None:
            return {"ok": False, "reason": f"unknown_resupply_resource:{res_key}"}
        canon_res, default_amt, unit = spec
        if amount is None:
            req_amt = float(default_amt)
        else:
            try:
                req_amt = float(amount)
            except (TypeError, ValueError):
                return {"ok": False, "reason": "invalid_amount"}
            if not math.isfinite(req_amt):
                return {"ok": False, "reason": "invalid_amount"}
            if req_amt <= 0.0:
                req_amt = float(default_amt)

        r_actor: ShipActor = r_rec.actor
        d_eng = d_node.engineering
        r_eng = r_node.engineering
        efficiency = 1.0
        waste_heat_j = 0.0

        if canon_res in ("main_fuel_kg", "rcs_fuel_kg", "o2_kg"):
            cap_attr = {"main_fuel_kg": "main_fuel_cap_kg", "rcs_fuel_kg": "rcs_fuel_cap_kg", "o2_kg": "o2_cap_kg"}[canon_res]
            d_avail = max(0.0, float(getattr(d_eng, canon_res, 0.0)))
            r_cur = max(0.0, float(getattr(r_eng, canon_res, 0.0)))
            r_cap = max(r_cur, float(getattr(r_eng, cap_attr, r_cur)))
            r_room = max(0.0, r_cap - r_cur)
            if d_avail <= 1e-6:
                return {"ok": False, "reason": "donor_insufficient_resource", "resource": canon_res}
            if r_room <= 1e-6:
                return {"ok": False, "reason": "receiver_already_full", "resource": canon_res}
            xfer = round(min(req_amt, d_avail, r_room), 6)
            if xfer <= 1e-6:
                return {"ok": False, "reason": "transfer_amount_zero", "resource": canon_res}
            new_d = round(max(0.0, d_avail - xfer), 6)
            new_r = round(min(r_cap, r_cur + xfer), 6)
            setattr(d_eng, canon_res, new_d)
            setattr(r_eng, canon_res, new_r)
            donor_rem = new_d
            recv_now = new_r
            transferred_out = round(xfer, 4)
        elif canon_res == "battery_mj":
            efficiency = UMBILICAL_BATTERY_EFFICIENCY
            d_avail_j = max(0.0, float(d_eng.battery_j))
            r_cur_j = max(0.0, float(r_eng.battery_j))
            r_cap_j = max(r_cur_j, float(r_eng.battery_cap_j))
            r_room_j = max(0.0, r_cap_j - r_cur_j)
            if d_avail_j < 10_000.0:
                return {"ok": False, "reason": "donor_insufficient_resource", "resource": canon_res}
            if r_room_j < 10_000.0:
                return {"ok": False, "reason": "receiver_already_full", "resource": canon_res}
            # Donor spends `spend_j`, receiver receives `spend_j * 0.92`, `0.08 * spend_j` heats both heatsinks
            spend_j = min(req_amt * 1_000_000.0, d_avail_j, r_room_j / efficiency)
            deliver_j = min(r_room_j, spend_j * efficiency)
            waste_heat_j = max(0.0, spend_j - deliver_j)
            d_eng.battery_j = max(0.0, d_avail_j - spend_j)
            r_eng.battery_j = min(r_cap_j, r_cur_j + deliver_j)
            d_eng.temp_k = float(d_eng.temp_k) + (0.5 * waste_heat_j) / max(1.0, float(d_eng.heat_capacity_j_k))
            r_eng.temp_k = float(r_eng.temp_k) + (0.5 * waste_heat_j) / max(1.0, float(r_eng.heat_capacity_j_k))
            donor_rem = round(d_eng.battery_j / 1_000_000.0, 3)
            recv_now = round(r_eng.battery_j / 1_000_000.0, 3)
            transferred_out = round(deliver_j / 1_000_000.0, 3)
        else:
            # Conserved integer ammunition transfer (railgun_ammo, torpedo_ammo, cm_ammo, pd_ammo)
            cap_map = {
                "railgun_ammo": "railgun_ammo_cap",
                "torpedo_ammo": "torpedo_ammo_cap",
                "cm_ammo": "cm_ammo_cap",
                "pd_ammo": "pd_ammo_cap",
                "probe_ammo": "probe_ammo_cap",
            }
            cap_k = cap_map[canon_res]
            d_avail_i = max(0, int(getattr(d_actor.systems, canon_res, 0)))
            r_cur_i = max(0, int(getattr(r_actor.systems, canon_res, 0)))
            r_cap_i = max(r_cur_i, int(getattr(r_actor.systems, cap_k, r_cur_i)))
            r_room_i = max(0, r_cap_i - r_cur_i)
            if d_avail_i <= 0:
                return {"ok": False, "reason": "donor_insufficient_resource", "resource": canon_res}
            if r_room_i <= 0:
                return {"ok": False, "reason": "receiver_already_full", "resource": canon_res}
            xfer_i = min(max(1, int(round(req_amt))), d_avail_i, r_room_i)
            setattr(d_actor.systems, canon_res, d_avail_i - xfer_i)
            setattr(r_actor.systems, canon_res, r_cur_i + xfer_i)
            donor_rem = d_avail_i - xfer_i
            recv_now = r_cur_i + xfer_i
            transferred_out = xfer_i

        r_rec.revision += 1
        self._emit_fx(d_sid, "umbilical_resupply", now_ns)
        self._emit_fx(r_sid, "umbilical_resupply", now_ns)
        ev = self.runtime._record_event(
            kind="pu_umbilical_resupply",
            priority=20,
            entity_id=d_sid,
            principal_id=principal_id,
            payload={
                "donor_ship_id": d_sid,
                "target_ship_id": r_sid,
                "resource": canon_res,
                "transferred": transferred_out,
                "unit": unit,
                "efficiency": efficiency,
                "distance_m": round(dist_m, 2),
                "rel_speed_mps": round(rel_spd, 3),
                "session": session,
            },
        )
        return {
            "ok": True,
            "reason": "umbilical_transfer_complete",
            "donor_ship_id": d_sid,
            "target_ship_id": r_sid,
            "resource": canon_res,
            "transferred": transferred_out,
            "unit": unit,
            "efficiency": efficiency,
            "waste_heat_kj": round(waste_heat_j / 1000.0, 2),
            "donor_remaining": donor_rem,
            "receiver_now": recv_now,
            "distance_m": round(dist_m, 2),
            "rel_speed_mps": round(rel_spd, 3),
            "event_seq": ev["event_seq"],
        }

    def _ensure_watch_roster(self, ship_id: str) -> dict[str, dict[str, Any]]:
        sid = str(ship_id)
        roster = self.watch_officers.get(sid)
        if roster is None:
            roster = {
                s: {"enabled": False, "doctrine": "CONSERVATIVE", "active": False, "last_action": "", "last_tick": 0}
                for s in VALID_WATCH_SEATS
            }
            self.watch_officers[sid] = roster
        return roster

    def get_watch_officers_snapshot(self, ship_id: str, actor: ShipActor | None = None) -> dict[str, dict[str, Any]]:
        roster = self.watch_officers.get(str(ship_id))
        out: dict[str, dict[str, Any]] = {}
        for s in VALID_WATCH_SEATS:
            e = (roster or {}).get(s) or {"enabled": False, "doctrine": "CONSERVATIVE", "active": False, "last_action": "", "last_tick": 0}
            en = bool(e.get("enabled", False))
            occupied = bool(actor is not None and actor.pilot.seats.get(s) is not None)
            act = bool(en and not occupied and bool(e.get("active", False)))
            out[s] = {
                "enabled": en,
                "doctrine": str(e.get("doctrine", "CONSERVATIVE")),
                "active": act,
                "last_action": "yielded_to_human" if (en and occupied) else str(e.get("last_action", "")),
                "last_tick": int(e.get("last_tick", 0)),
            }
        return out

    def on_human_seat_claimed(self, ship_id: str, seat: str) -> None:
        """Immediately yield any drop-in AI Watch-Officer or autonomous C2 order when a human claims that seat."""
        sk = str(seat or "").strip().lower()
        sid = str(ship_id)
        roster = self.watch_officers.get(sid)
        if roster and sk in roster:
            entry = roster[sk]
            entry["active"] = False
            if entry.get("enabled"):
                entry["last_action"] = "yielded_to_human"
        if self.c2_orders and sk in ("helm", "ops"):
            for o in self.c2_orders:
                if o.get("target_ship") != sid or o.get("status") != "ACCEPTED":
                    continue
                if (sk == "helm" and o.get("kind") in NAV_C2_KINDS) or (sk == "ops" and o.get("kind") == "TOT_SALVO"):
                    o["status"] = "OVERRIDDEN"
                    o["detail"] = "human_seat_claimed"
                    self.runtime._record_event(
                        kind="pu_c2_order_overridden",
                        priority=20,
                        entity_id=sid,
                        payload={"order_id": o["order_id"], "kind": o["kind"], "detail": "human_seat_claimed"},
                    )

    def handle_command_action(
        self,
        ship_id: str,
        action: str,
        params: dict[str, Any],
        *,
        principal_id: str,
        session: str,
        now_ns: int,
    ) -> dict[str, Any]:
        """Authoritative PU Command Seat actions: battle_stations, dc_priority, set_iff & watch_officer (PU-25, ADR-113)."""
        node = self.scheduler.nodes.get(ship_id)
        rec = self.runtime.registry.get(ship_id)
        if node is None or rec is None or not isinstance(rec.actor, ShipActor):
            return {"ok": False, "reason": "unknown_ship"}
        if node.fidelity == "DESTROYED" or rec.lifecycle == "DESTROYED":
            return {"ok": False, "reason": "ship_destroyed"}
        actor: ShipActor = rec.actor
        cmd_owner = actor.pilot.seats.get("command")
        if cmd_owner is not None and cmd_owner != session:
            return {"ok": False, "reason": "occupied"}

        act = str(action or "").strip().lower()
        if act == "battle_stations":
            cond = str(params.get("condition", "GREEN")).strip().upper()
            if cond not in VALID_ALERT_CONDITIONS:
                return {"ok": False, "reason": f"unknown_alert_condition:{cond}"}
            actor.alert_condition = cond
            self._emit_fx(ship_id, "battle_stations_red" if cond == "RED" else "battle_stations_changed", now_ns)
            ev = self.runtime._record_event(
                kind="pu_alert_condition_changed",
                priority=15 if cond == "RED" else 25,
                entity_id=ship_id,
                principal_id=principal_id,
                payload={"alert_condition": cond, "session": session},
            )
            return {"ok": True, "reason": f"alert_condition_{cond.lower()}", "alert_condition": cond, "event_seq": ev["event_seq"]}

        if act == "dc_priority":
            raw_dk = params.get("deck")
            if raw_dk is None or str(raw_dk).strip().lower() in ("", "auto", "none"):
                actor.dc_priority_deck = None
            else:
                dk = str(raw_dk).strip().lower()
                if dk not in actor.compartments.compartments:
                    return {"ok": False, "reason": f"unknown_deck:{dk}"}
                actor.dc_priority_deck = dk
            ev = self.runtime._record_event(
                kind="pu_dc_priority_changed",
                priority=25,
                entity_id=ship_id,
                principal_id=principal_id,
                payload={"deck": actor.dc_priority_deck, "session": session},
            )
            return {"ok": True, "reason": "dc_priority_set", "dc_priority_deck": actor.dc_priority_deck, "event_seq": ev["event_seq"]}

        if act == "set_iff":
            mode = str(params.get("mode", "COALITION")).strip().upper()
            if mode not in VALID_IFF_MODES:
                return {"ok": False, "reason": f"unknown_iff_mode:{mode}"}
            actor.iff_mode = mode
            ev = self.runtime._record_event(
                kind="pu_iff_changed",
                priority=25,
                entity_id=ship_id,
                principal_id=principal_id,
                payload={"iff_mode": mode, "session": session},
            )
            return {"ok": True, "reason": "iff_changed", "iff_mode": mode, "event_seq": ev["event_seq"]}

        if act == "watch_officer":
            return self.configure_watch_officer(
                ship_id,
                seat=str(params.get("seat", "")),
                enabled=bool(params.get("enabled", False)),
                doctrine=params.get("doctrine"),
                principal_id=principal_id,
                session=session,
                now_ns=now_ns,
            )

        if act == "c2_order":
            return self.issue_c2_order(
                ship_id,
                params,
                principal_id=principal_id,
                session=session,
                now_ns=now_ns,
            )

        if act == "c2_cancel":
            return self.cancel_c2_order(
                ship_id,
                order_id=str(params.get("order_id", "")),
                principal_id=principal_id,
                session=session,
                now_ns=now_ns,
            )

        return {"ok": False, "reason": f"unsupported_command_action:{act}"}

    def _resolve_fow_target_bci(
        self,
        observer_id: str,
        target_id: str,
        *,
        principal_id: str | None,
        now_ns: int,
        auth: Any | None = None,
    ) -> tuple[tuple[float, float, float], tuple[float, float, float], str] | None:
        """Resolve a target's BCI `(position_m, velocity_mps, kind)` strictly respecting A21 Fog-of-War."""
        n_obs = self.scheduler.nodes.get(observer_id)
        if n_obs is None or not target_id:
            return None
        tid = str(target_id).strip()
        # 1. Public stations on same primary body
        st = self.catalogue.stations.get(tid)
        if st is not None and st.public_visible and st.parent_body_id == n_obs.primary_body_id:
            sv = self.catalogue.station_state_bci(tid, now_ns)
            return sv.position_m, sv.velocity_mps, "station"
        # 2. Ships on same primary body (friendly / auth-visible or FoW sensor-detected)
        n_tgt = self.scheduler.nodes.get(tid)
        if n_tgt is not None and tid != observer_id and n_tgt.fidelity != "DESTROYED" and n_tgt.primary_body_id == n_obs.primary_body_id:
            r_obs = self.runtime.registry.get(observer_id)
            r_tgt = self.runtime.registry.get(tid)
            obs_fac = str(getattr(r_obs, "faction", "") or n_obs.faction or "").lower()
            tgt_fac = str(getattr(r_tgt, "faction", "") or n_tgt.faction or "").lower()
            same_fac = bool(obs_fac and tgt_fac and obs_fac == tgt_fac)
            visible = False
            if same_fac:
                visible = True
            elif auth is not None and principal_id is not None and auth.can_view_ship(principal_id, tid):
                # Owned/granted non-hostile ships are visible; dark hostile NPCs must still pass sensor detection!
                if not self.is_hostile_pair(observer_id, tid):
                    visible = True
            if not visible:
                det, _ = self.is_sensor_detected_by(observer_id, tid, now_ns)
                visible = det
            if visible:
                return n_tgt.position_m, n_tgt.velocity_mps, "ship"
            return None
        # 3. Wrecks within WRECK_VISIBLE_RANGE_M on same primary body (unoccluded, undelivered)
        wrec = self.runtime.registry.get(tid)
        if wrec is not None and wrec.kind == "WRECK" and not wrec.manifest.get("delivered") and wrec.lifecycle != "RETIRED":
            w_body = str(wrec.manifest.get("primary_body_id") or wrec.frame_id.replace("BCI:", ""))
            if w_body == n_obs.primary_body_id:
                wp = tuple(float(c) for c in wrec.manifest.get("position_m", [0.0, 0.0, 0.0]))
                wv = tuple(float(c) for c in wrec.manifest.get("velocity_mps", [0.0, 0.0, 0.0]))
                body = self.catalogue.bodies.get(n_obs.primary_body_id)
                if norm(sub(wp, n_obs.position_m)) <= WRECK_VISIBLE_RANGE_M:
                    if body is None or not _segment_occluded_by_sphere(n_obs.position_m, wp, ZERO, float(body.radius_m) * 1.005):
                        return wp, wv, "wreck"
        return None

    def handle_cic_pin(
        self,
        ship_id: str,
        payload: dict[str, Any],
        *,
        principal_id: str,
        session: str,
        now_ns: int,
        auth: Any | None = None,
    ) -> dict[str, Any]:
        """Manage shared multi-crew & squadron CIC tactical pins (PU-28, ADR-116; max 6/ship, A21 FoW-safe)."""
        node = self.scheduler.nodes.get(ship_id)
        rec = self.runtime.registry.get(ship_id)
        if node is None or rec is None or not isinstance(rec.actor, ShipActor):
            return {"ok": False, "reason": "unknown_ship"}
        if node.fidelity == "DESTROYED" or rec.lifecycle == "DESTROYED":
            return {"ok": False, "reason": "ship_destroyed"}

        act = str(payload.get("action") or "add").strip().lower()
        pins = self.cic_pins.setdefault(str(ship_id), [])
        if act == "clear":
            cleared = len(pins)
            pins.clear()
            ev = self.runtime._record_event(
                kind="pu_cic_pin_updated",
                priority=25,
                entity_id=ship_id,
                principal_id=principal_id,
                payload={"action": "clear", "cleared": cleared, "session": session},
            )
            return {"ok": True, "reason": "cic_pins_cleared", "action": "clear", "count": 0, "event_seq": ev["event_seq"]}

        if act == "remove":
            pid = str(payload.get("pin_id") or payload.get("id") or "").strip()
            before = len(pins)
            pins[:] = [p for p in pins if p.get("id") != pid]
            if len(pins) == before:
                return {"ok": False, "reason": f"unknown_pin:{pid}"}
            ev = self.runtime._record_event(
                kind="pu_cic_pin_updated",
                priority=25,
                entity_id=ship_id,
                principal_id=principal_id,
                payload={"action": "remove", "pin_id": pid, "session": session},
            )
            return {"ok": True, "reason": "cic_pin_removed", "action": "remove", "pin_id": pid, "count": len(pins), "event_seq": ev["event_seq"]}

        if act != "add":
            return {"ok": False, "reason": f"invalid_cic_pin_action:{act}"}

        kind = str(payload.get("kind") or "WAYPOINT").strip().upper()
        if kind not in VALID_CIC_PIN_KINDS:
            return {"ok": False, "reason": f"invalid_cic_pin_kind:{kind}"}

        tid_raw = payload.get("target_id")
        tid = str(tid_raw).strip() if tid_raw else None
        raw_pos = payload.get("position_m")
        coord_frame = str(payload.get("coord_frame") or "LOCAL").strip().upper()

        if tid:
            resolved = self._resolve_fow_target_bci(ship_id, tid, principal_id=principal_id, now_ns=now_ns, auth=auth)
            if resolved is None:
                return {"ok": False, "reason": "target_lost"}
            pin_pos, pin_vel, _ = resolved
        elif isinstance(raw_pos, (list, tuple)) and len(raw_pos) == 3:
            try:
                vec = tuple(float(c) for c in raw_pos)
            except (TypeError, ValueError):
                return {"ok": False, "reason": "invalid_pin_position"}
            if not all(math.isfinite(c) for c in vec):
                return {"ok": False, "reason": "non_finite_pin_position"}
            if coord_frame == "BCI":
                pin_pos = vec
                rel_d = norm(sub(pin_pos, node.position_m))
            else:
                rel_d = norm(vec)
                pin_pos = add(node.position_m, vec)
            if rel_d > MAX_PU_CIC_PIN_RANGE_M:
                return {"ok": False, "reason": "pin_out_of_range", "max_range_m": MAX_PU_CIC_PIN_RANGE_M}
            raw_vel = payload.get("velocity_mps")
            if isinstance(raw_vel, (list, tuple)) and len(raw_vel) == 3 and all(isinstance(c, (int, float)) and math.isfinite(float(c)) for c in raw_vel):
                pin_vel = tuple(float(c) for c in raw_vel)
            else:
                pin_vel = tuple(float(c) for c in node.velocity_mps)
        else:
            return {"ok": False, "reason": "pin_target_or_position_required"}

        seat_lbl = str(payload.get("seat") or "").strip().lower()
        if not seat_lbl:
            actor: ShipActor = rec.actor
            for sk in ("command", "ops", "helm", "engineering"):
                if actor.pilot.seats.get(sk) == session:
                    seat_lbl = sk
                    break
            if not seat_lbl:
                seat_lbl = "cic"
        raw_lbl = str(payload.get("label") or (tid.upper() if tid else kind)).strip()[:24]
        self.cic_pin_seq += 1
        pin = {
            "id": f"pin_{self.cic_pin_seq}",
            "kind": kind,
            "label": raw_lbl or kind,
            "seat": seat_lbl,
            "owner_ship": str(ship_id),
            "faction": str(getattr(rec, "faction", "") or node.faction or ""),
            "primary_body_id": str(node.primary_body_id),
            "target_id": tid,
            "position_m": [round(float(c), 2) for c in pin_pos],
            "velocity_mps": [round(float(c), 3) for c in pin_vel],
            "tick": int(self.runtime.clock.tick_index),
            "shared": bool(payload.get("shared", True)),
        }
        pins.append(pin)
        if len(pins) > MAX_PU_CIC_PINS_PER_SHIP:
            pins.pop(0)
        self._emit_fx(ship_id, "cic_pin_added", now_ns)
        ev = self.runtime._record_event(
            kind="pu_cic_pin_updated",
            priority=25,
            entity_id=ship_id,
            principal_id=principal_id,
            payload={"action": "add", "pin_id": pin["id"], "kind": kind, "label": pin["label"], "target_id": tid, "session": session},
        )
        return {"ok": True, "reason": "cic_pin_added", "pin": dict(pin), "count": len(pins), "event_seq": ev["event_seq"]}

    def evaluate_datalink(self, sender_id: str, receiver_id: str, now_ns: int) -> dict[str, Any]:
        """Evaluate optical-laser, station/ally radio-relay, or planetoid-occluded datalink between two ships."""
        n1 = self.scheduler.nodes.get(sender_id)
        n2 = self.scheduler.nodes.get(receiver_id)
        if n1 is None or n2 is None or n1.fidelity == "DESTROYED" or n2.fidelity == "DESTROYED":
            return {"mode": "OCCLUDED", "relay_id": None, "delay_s": None, "occluded_by": "unavailable"}
        if n1.primary_body_id != n2.primary_body_id:
            return {"mode": "OCCLUDED", "relay_id": None, "delay_s": None, "occluded_by": "different_body"}
        p1 = n1.position_m
        p2 = n2.position_m
        body = self.catalogue.bodies.get(n1.primary_body_id)
        occ_r = float(body.radius_m) * 1.005 if body is not None else 0.0
        if body is None or not _segment_occluded_by_sphere(p1, p2, ZERO, occ_r):
            dist = norm(sub(p2, p1))
            return {
                "mode": "OPTICAL_LASER",
                "relay_id": None,
                "delay_s": round(dist / C2_LIGHT_SPEED_MPS, 4),
                "occluded_by": None,
            }

        # Search same-faction non-destroyed ships + public stations on primary_body_id for a clear 2-hop relay
        r1 = self.runtime.registry.get(sender_id)
        f1 = str(getattr(r1, "faction", "") or n1.faction or "").lower()
        candidates: list[tuple[str, tuple[float, float, float]]] = []
        for sid_c, nc in self.scheduler.nodes.items():
            if sid_c in (sender_id, receiver_id) or nc.fidelity == "DESTROYED" or nc.primary_body_id != n1.primary_body_id:
                continue
            rc = self.runtime.registry.get(sid_c)
            fc = str(getattr(rc, "faction", "") or nc.faction or "").lower()
            if f1 and fc == f1:
                candidates.append((sid_c, nc.position_m))
        for st_id, st in self.catalogue.stations.items():
            if st.public_visible and st.parent_body_id == n1.primary_body_id:
                sv = self.catalogue.station_state_bci(st_id, now_ns)
                candidates.append((st_id, sv.position_m))

        best_id: str | None = None
        best_dist: float | None = None
        for cid, cpos in candidates:
            if _segment_occluded_by_sphere(p1, cpos, ZERO, occ_r):
                continue
            if _segment_occluded_by_sphere(cpos, p2, ZERO, occ_r):
                continue
            tot_d = norm(sub(cpos, p1)) + norm(sub(p2, cpos))
            if best_dist is None or tot_d < best_dist:
                best_dist = tot_d
                best_id = cid
        if best_id is not None and best_dist is not None:
            delay_s = max(0.3, min(30.0, best_dist / C2_RELAY_SPEED_MPS), best_dist / C2_LIGHT_SPEED_MPS)
            return {
                "mode": "RADIO_RELAY",
                "relay_id": best_id,
                "delay_s": round(delay_s, 2),
                "occluded_by": str(n1.primary_body_id),
            }
        return {
            "mode": "OCCLUDED",
            "relay_id": None,
            "delay_s": None,
            "occluded_by": str(n1.primary_body_id),
        }

    def estimate_pu_torpedo_flight_s(
        self,
        shooter_node: HybridShipNode,
        target_pos: tuple[float, float, float],
        target_vel: tuple[float, float, float],
        now_ns: int,
        *,
        max_accel: float = 80.0,
        max_closing: float = 800.0,
    ) -> float:
        """Forward-integrate guided PU torpedo travel time for synchronized TOT_SALVO scheduling."""
        fwd = rotate(shooter_node.q_wxyz, (1.0, 0.0, 0.0))
        pos = add(shooter_node.position_m, scale(fwd, max(20.0, float(shooter_node.collision_radius_m) + 12.0)))
        vel = add(shooter_node.velocity_mps, scale(fwd, 55.0))
        t_pos = tuple(float(c) for c in target_pos)
        t_vel = tuple(float(c) for c in target_vel)
        body_id = str(shooter_node.primary_body_id)
        dt = 0.25
        arm_s = 0.35
        for step_i in range(1, 361):  # up to 90 s
            acc = multi_body_accel_bci(pos, body_id, now_ns, self.catalogue)
            arm_s = max(0.0, arm_s - dt)
            r_vec = sub(t_pos, pos)
            r_mag = norm(r_vec)
            if r_mag > 1.0:
                v_des = add(t_vel, scale(normalize(r_vec, fallback=(1.0, 0.0, 0.0)), min(max_closing, max(80.0, r_mag * 0.85))))
                dv_req = sub(v_des, vel)
                a_cmd = scale(normalize(dv_req, fallback=ZERO), min(max_accel, norm(dv_req) / dt))
                acc = add(acc, a_cmd)
            vel = add(vel, scale(acc, dt))
            pos = add(pos, scale(vel, dt))
            t_acc = multi_body_accel_bci(t_pos, body_id, now_ns, self.catalogue)
            t_vel = add(t_vel, scale(t_acc, dt))
            t_pos = add(t_pos, scale(t_vel, dt))
            if arm_s <= 0.0 and norm(sub(t_pos, pos)) <= 60.0:
                return round(step_i * dt, 2)
        return 30.0

    def _c2_controlling_seat(self, kind: str) -> str:
        return "ops" if kind in TAC_C2_KINDS else "helm"

    def _compute_flank_via_bci(
        self,
        receiver_pos: tuple[float, float, float],
        dest_pos: tuple[float, float, float],
        offset_m: float,
    ) -> tuple[float, float, float]:
        d = sub(dest_pos, receiver_pos)
        perp = normalize((-d[1], d[0], 0.0), fallback=(0.0, 1.0, 0.0))
        mid = scale(add(receiver_pos, dest_pos), 0.5)
        return add(mid, scale(perp, float(offset_m)))

    def issue_c2_order(
        self,
        ship_id: str,
        payload: dict[str, Any],
        *,
        principal_id: str,
        session: str,
        now_ns: int,
        auth: Any | None = None,
    ) -> dict[str, Any]:
        """Issue an authoritative PU Squadron C2 fleet order (PU-28, ADR-116)."""
        sender_n = self.scheduler.nodes.get(ship_id)
        sender_r = self.runtime.registry.get(ship_id)
        if sender_n is None or sender_r is None or not isinstance(sender_r.actor, ShipActor):
            return {"ok": False, "reason": "unknown_ship"}
        if sender_n.fidelity == "DESTROYED" or sender_r.lifecycle == "DESTROYED":
            return {"ok": False, "reason": "ship_destroyed"}
        sender_actor: ShipActor = sender_r.actor
        cmd_owner = sender_actor.pilot.seats.get("command")
        if cmd_owner is not None and cmd_owner != session:
            return {"ok": False, "reason": "occupied"}

        kind = str(payload.get("kind") or "").strip().upper()
        if kind not in VALID_C2_KINDS:
            return {"ok": False, "reason": f"invalid_c2_kind:{kind}"}
        target_ship_id = str(payload.get("target_ship") or payload.get("target_ship_id") or "").strip()
        if not target_ship_id:
            return {"ok": False, "reason": "target_ship_required"}
        if target_ship_id == ship_id:
            return {"ok": False, "reason": "cannot_order_self"}
        recv_n = self.scheduler.nodes.get(target_ship_id)
        recv_r = self.runtime.registry.get(target_ship_id)
        if recv_n is None or recv_r is None or not isinstance(recv_r.actor, ShipActor):
            return {"ok": False, "reason": "unknown_target_ship"}
        if recv_n.fidelity == "DESTROYED" or recv_r.lifecycle == "DESTROYED":
            return {"ok": False, "reason": "target_ship_disabled"}
        if recv_n.docked_station_id is not None or recv_n.fidelity == "DOCKED":
            return {"ok": False, "reason": "target_ship_docked"}

        # Check A21 FoW authorization on target_ship (never leak unauthorized rival ships sharing default faction string!)
        if auth is not None and principal_id is not None and not auth.can_view_ship(principal_id, target_ship_id):
            return {"ok": False, "reason": "unknown_target_ship"}
        f_send = str(getattr(sender_r, "faction", "") or sender_n.faction or "").lower()
        f_recv = str(getattr(recv_r, "faction", "") or recv_n.faction or "").lower()
        if not f_send or f_send != f_recv or self.is_hostile_pair(ship_id, target_ship_id):
            return {"ok": False, "reason": "cross_faction_forbidden"}
        if recv_n.primary_body_id != sender_n.primary_body_id:
            return {"ok": False, "reason": "different_primary_body"}

        coord_frame = str(payload.get("coord_frame") or "LOCAL").strip().upper()
        tid_raw = payload.get("target_id")
        tid = str(tid_raw).strip() if tid_raw else None
        raw_pos = payload.get("position_m")
        order_pos: tuple[float, float, float] | None = None
        order_vel: tuple[float, float, float] = tuple(float(c) for c in sender_n.velocity_mps)

        body = self.catalogue.bodies.get(sender_n.primary_body_id)
        if kind in NAV_C2_KINDS:
            if isinstance(raw_pos, (list, tuple)) and len(raw_pos) == 3:
                try:
                    vec = tuple(float(c) for c in raw_pos)
                except (TypeError, ValueError):
                    return {"ok": False, "reason": "invalid_c2_position"}
                if not all(math.isfinite(c) for c in vec):
                    return {"ok": False, "reason": "non_finite_c2_position"}
                if coord_frame == "BCI":
                    order_pos = vec
                    rel_d = norm(sub(order_pos, sender_n.position_m))
                else:
                    rel_d = norm(vec)
                    order_pos = add(sender_n.position_m, vec)
                if rel_d > C2_MAX_WAYPOINT_RANGE_M:
                    return {"ok": False, "reason": "c2_waypoint_out_of_range", "max_range_m": C2_MAX_WAYPOINT_RANGE_M}
                raw_vel = payload.get("velocity_mps")
                if isinstance(raw_vel, (list, tuple)) and len(raw_vel) == 3 and all(isinstance(c, (int, float)) and math.isfinite(float(c)) for c in raw_vel):
                    order_vel = tuple(float(c) for c in raw_vel)
            elif tid:
                resolved = self._resolve_fow_target_bci(ship_id, tid, principal_id=principal_id, now_ns=now_ns, auth=auth)
                if resolved is None:
                    return {"ok": False, "reason": "unknown_c2_target"}
                order_pos, order_vel, _ = resolved
            else:
                return {"ok": False, "reason": "missing_c2_position"}
            if body is not None and norm(order_pos) < float(body.radius_m) * 1.015:
                return {"ok": False, "reason": "c2_waypoint_inside_body_hazard"}
        else:
            if not tid:
                tid = sender_n.selected_target_id
            if not tid:
                return {"ok": False, "reason": "unknown_c2_target"}
            resolved = self._resolve_fow_target_bci(ship_id, tid, principal_id=principal_id, now_ns=now_ns, auth=auth)
            if resolved is None:
                return {"ok": False, "reason": "unknown_c2_target"}
            order_pos, order_vel, tkind = resolved
            if tkind == "ship":
                ok_pvp, pvp_rsn = self.is_pvp_permitted(target_ship_id, tid)
                if not ok_pvp:
                    return {"ok": False, "reason": pvp_rsn}
            if kind == "TOT_SALVO":
                if int(getattr(recv_r.actor.systems, "torpedo_ammo", 0)) <= 0:
                    return {"ok": False, "reason": "out_of_torpedoes"}

        radius_m = clamp(float(payload.get("radius_m") or (250.0 if kind == "FLANK_ARC" else 350.0)), 50.0, 25_000.0)
        tot_ns: int | None = None
        est_flight_s: float | None = None
        if kind == "TOT_SALVO" and order_pos is not None:
            est_flight_s = self.estimate_pu_torpedo_flight_s(recv_n, order_pos, order_vel, now_ns)
            tot_s_raw = payload.get("tot_s")
            if tot_s_raw is not None:
                try:
                    tot_s = float(tot_s_raw)
                except (TypeError, ValueError):
                    return {"ok": False, "reason": "invalid_tot_s"}
                if not math.isfinite(tot_s) or tot_s < 1.0 or tot_s > 600.0:
                    return {"ok": False, "reason": "invalid_tot_s"}
                tot_ns = int(now_ns) + int(round(tot_s * NS_PER_SECOND))
            else:
                tot_ns = int(now_ns) + int(round((est_flight_s + 2.0) * NS_PER_SECOND))

        # Supersede any prior active order of the same category (NAV vs TAC) targeting the same ship
        same_cat = NAV_C2_KINDS if kind in NAV_C2_KINDS else TAC_C2_KINDS
        for prev in self.c2_orders:
            if prev.get("target_ship") == target_ship_id and prev.get("kind") in same_cat and prev.get("status") in ("QUEUED", "PROPOSED", "ACCEPTED"):
                prev["status"] = "SUPERSEDED"
                prev["detail"] = "superseded_by_new_order"

        link = self.evaluate_datalink(ship_id, target_ship_id, now_ns)
        delay_s = link.get("delay_s")
        deliver_ns = None if delay_s is None else int(now_ns) + int(round(float(delay_s) * NS_PER_SECOND))

        flank_via: list[float] | None = None
        if kind == "FLANK_ARC" and order_pos is not None:
            fv = self._compute_flank_via_bci(recv_n.position_m, order_pos, radius_m)
            if body is None or norm(fv) >= float(body.radius_m) * 1.015:
                flank_via = [round(float(c), 2) for c in fv]

        self.c2_seq += 1
        oid = f"c2_{self.c2_seq}"
        order: dict[str, Any] = {
            "order_id": oid,
            "faction": str(getattr(sender_r, "faction", "") or sender_n.faction or ""),
            "primary_body_id": str(sender_n.primary_body_id),
            "issuer_ship": str(ship_id),
            "target_ship": str(target_ship_id),
            "kind": kind,
            "position_m": [round(float(c), 2) for c in order_pos] if order_pos is not None else None,
            "velocity_mps": [round(float(c), 3) for c in order_vel],
            "flank_via_m": flank_via,
            "stage": "VIA" if flank_via is not None else "APPROACH",
            "target_id": tid,
            "radius_m": round(radius_m, 1),
            "tot_ns": tot_ns,
            "launch_ns": None,
            "est_flight_s": est_flight_s,
            "link_mode": str(link["mode"]),
            "relay_id": link.get("relay_id"),
            "occluded_by": link.get("occluded_by"),
            "delay_s": delay_s,
            "deliver_ns": deliver_ns,
            "status": "QUEUED",
            "detail": "",
            "issued_ns": int(now_ns),
            "issued_tick": int(self.runtime.clock.tick_index),
        }
        self.c2_orders.append(order)
        if len(self.c2_orders) > MAX_PU_C2_ORDERS:
            active_o = [o for o in self.c2_orders if o.get("status") in ("QUEUED", "PROPOSED", "ACCEPTED")]
            hist_o = [o for o in self.c2_orders if o.get("status") not in ("QUEUED", "PROPOSED", "ACCEPTED")][-24:]
            self.c2_orders = hist_o + active_o

        ev = self.runtime._record_event(
            kind="pu_c2_order_issued",
            priority=20,
            entity_id=ship_id,
            principal_id=principal_id,
            payload={
                "order_id": oid,
                "target_ship": target_ship_id,
                "kind": kind,
                "link_mode": link["mode"],
                "relay_id": link.get("relay_id"),
                "delay_s": delay_s,
            },
        )
        if link["mode"] == "OPTICAL_LASER" and (delay_s is None or float(delay_s) <= 0.02):
            self._deliver_c2_order(order, now_ns)
        return {
            "ok": True,
            "reason": f"c2_order_{order['status'].lower()}",
            "order": dict(order),
            "event_seq": ev["event_seq"],
        }

    def _deliver_c2_order(self, order: dict[str, Any], now_ns: int) -> None:
        recv_id = str(order["target_ship"])
        recv_r = self.runtime.registry.get(recv_id)
        recv_n = self.scheduler.nodes.get(recv_id)
        if recv_r is None or recv_n is None or not isinstance(recv_r.actor, ShipActor) or recv_n.fidelity == "DESTROYED":
            order["status"] = "CANCELLED"
            order["detail"] = "receiver_unavailable"
            return
        actor: ShipActor = recv_r.actor
        ctrl_seat = self._c2_controlling_seat(str(order["kind"]))
        human_owner = actor.pilot.seats.get(ctrl_seat)
        # Strict non-overriding human agency (ADR-031 / ADR-116): never seize stick/weapons from an active human crew!
        if human_owner is not None:
            order["status"] = "PROPOSED"
            order["detail"] = f"awaiting_{ctrl_seat}_response"
            self.runtime._record_event(
                kind="pu_c2_order_proposed",
                priority=20,
                entity_id=recv_id,
                payload={"order_id": order["order_id"], "kind": order["kind"], "issuer_ship": order["issuer_ship"], "seat": ctrl_seat},
            )
            return
        order["status"] = "ACCEPTED"
        order["detail"] = "auto_accepted_uncrewed"
        self.runtime._record_event(
            kind="pu_c2_order_accepted",
            priority=20,
            entity_id=recv_id,
            payload={"order_id": order["order_id"], "kind": order["kind"], "issuer_ship": order["issuer_ship"], "auto": True},
        )
        self._activate_c2_order(order, now_ns)

    def _activate_c2_order(self, order: dict[str, Any], now_ns: int) -> None:
        recv_id = str(order["target_ship"])
        recv_r = self.runtime.registry.get(recv_id)
        recv_n = self.scheduler.nodes.get(recv_id)
        if recv_r is None or recv_n is None or not isinstance(recv_r.actor, ShipActor) or recv_n.fidelity in ("DESTROYED", "DOCKED"):
            order["status"] = "CANCELLED"
            order["detail"] = "receiver_unavailable"
            return
        kind = str(order["kind"])
        if kind in NAV_C2_KINDS:
            order["stage"] = "VIA" if order.get("flank_via_m") else "APPROACH"
            order["detail"] = "nav_executing"
            return
        if kind == "TARGET_PRIORITY":
            tid = order.get("target_id")
            if tid:
                recv_n.selected_target_id = str(tid)
                actor: ShipActor = recv_r.actor
                if actor.pilot.seats.get("ops") is None:
                    roster = self._ensure_watch_roster(recv_id)
                    roster["ops"]["enabled"] = True
                    roster["ops"]["doctrine"] = "AGGRESSIVE"
                    roster["ops"]["active"] = True
                    roster["ops"]["last_action"] = f"c2_priority:{tid}"
                    self.watch_officer_ships.add(recv_id)
            order["status"] = "EXECUTED"
            order["detail"] = "target_prioritized"
            return
        if kind == "TOT_SALVO":
            tid = order.get("target_id")
            tgt_n = self.scheduler.nodes.get(str(tid)) if tid else None
            t_pos = tgt_n.position_m if tgt_n is not None else tuple(float(c) for c in (order.get("position_m") or recv_n.position_m))
            t_vel = tgt_n.velocity_mps if tgt_n is not None else ZERO
            est_s = self.estimate_pu_torpedo_flight_s(recv_n, t_pos, t_vel, now_ns)
            tot_ns = int(order.get("tot_ns") or (int(now_ns) + int(round((est_s + 2.0) * NS_PER_SECOND))))
            order["est_flight_s"] = est_s
            order["tot_ns"] = tot_ns
            order["launch_ns"] = max(int(now_ns) + 50_000_000, tot_ns - int(round(est_s * NS_PER_SECOND)))
            order["detail"] = "tot_armed"

    def respond_c2_order(
        self,
        ship_id: str,
        *,
        order_id: str,
        decision: str,
        principal_id: str,
        session: str,
        now_ns: int,
    ) -> dict[str, Any]:
        """Accept or override a Squadron C2 order targeting `ship_id` (preserves human crew agency)."""
        dec = str(decision or "").strip().upper()
        if dec in ("REJECT", "DECLINE", "CANCEL"):
            dec = "OVERRIDE"
        if dec not in VALID_C2_RESPONSES:
            return {"ok": False, "reason": f"invalid_c2_response:{dec}"}
        recv_r = self.runtime.registry.get(ship_id)
        if recv_r is None or not isinstance(recv_r.actor, ShipActor):
            return {"ok": False, "reason": "unknown_ship"}
        order = next((o for o in self.c2_orders if o.get("order_id") == str(order_id).strip()), None)
        if order is None or order.get("target_ship") != ship_id:
            return {"ok": False, "reason": "unknown_c2_order"}
        if order.get("status") not in ("PROPOSED", "ACCEPTED"):
            return {"ok": False, "reason": "c2_order_not_pending"}
        actor: ShipActor = recv_r.actor
        ctrl_seat = self._c2_controlling_seat(str(order["kind"]))
        owner = actor.pilot.seats.get(ctrl_seat)
        cmd_owner = actor.pilot.seats.get("command")
        if owner is not None and owner != session and cmd_owner != session:
            return {"ok": False, "reason": "occupied"}

        if dec == "OVERRIDE":
            order["status"] = "OVERRIDDEN"
            order["detail"] = "crew_override"
            ev = self.runtime._record_event(
                kind="pu_c2_order_overridden",
                priority=20,
                entity_id=ship_id,
                principal_id=principal_id,
                payload={"order_id": order["order_id"], "kind": order["kind"], "session": session},
            )
            return {"ok": True, "reason": "c2_order_overridden", "order": dict(order), "event_seq": ev["event_seq"]}

        order["status"] = "ACCEPTED"
        order["detail"] = "crew_accepted"
        self._activate_c2_order(order, now_ns)
        ev = self.runtime._record_event(
            kind="pu_c2_order_accepted",
            priority=20,
            entity_id=ship_id,
            principal_id=principal_id,
            payload={"order_id": order["order_id"], "kind": order["kind"], "session": session, "auto": False},
        )
        return {"ok": True, "reason": "c2_order_accepted", "order": dict(order), "event_seq": ev["event_seq"]}

    def cancel_c2_order(
        self,
        ship_id: str,
        *,
        order_id: str,
        principal_id: str,
        session: str,
        now_ns: int,
    ) -> dict[str, Any]:
        """Cancel a Squadron C2 order issued by `ship_id` (or targeting same faction)."""
        rec = self.runtime.registry.get(ship_id)
        if rec is None or not isinstance(rec.actor, ShipActor):
            return {"ok": False, "reason": "unknown_ship"}
        cmd_owner = rec.actor.pilot.seats.get("command")
        if cmd_owner is not None and cmd_owner != session:
            return {"ok": False, "reason": "occupied"}
        order = next((o for o in self.c2_orders if o.get("order_id") == str(order_id).strip()), None)
        if order is None:
            return {"ok": False, "reason": "unknown_c2_order"}
        f_req = str(getattr(rec, "faction", "") or "").lower()
        if order.get("issuer_ship") != ship_id and (not f_req or str(order.get("faction", "")).lower() != f_req):
            return {"ok": False, "reason": "unknown_c2_order"}
        if order.get("status") not in ("QUEUED", "PROPOSED", "ACCEPTED"):
            return {"ok": False, "reason": "c2_order_not_active"}
        order["status"] = "CANCELLED"
        order["detail"] = "cancelled_by_command"
        ev = self.runtime._record_event(
            kind="pu_c2_order_cancelled",
            priority=25,
            entity_id=ship_id,
            principal_id=principal_id,
            payload={"order_id": order["order_id"], "kind": order["kind"], "session": session},
        )
        return {"ok": True, "reason": "c2_order_cancelled", "order": dict(order), "event_seq": ev["event_seq"]}

    def snapshot_pins_and_c2_for_ship(
        self,
        ship_id: str,
        now_ns: int,
        *,
        account_id: str | None = None,
        auth: Any | None = None,
    ) -> dict[str, Any]:
        """Pure read-only projection of ship-relative CIC pins, datalink allies, and Squadron C2 orders (A21 FoW-safe)."""
        node = self.scheduler.nodes.get(ship_id)
        rec = self.runtime.registry.get(ship_id)
        if node is None or rec is None:
            return {"cic_pins": [], "c2_orders": [], "c2_pending_for_me": [], "datalink_allies": {}}
        own_body = str(node.primary_body_id)
        own_pos = node.position_m
        own_vel = node.velocity_mps
        own_fac = str(getattr(rec, "faction", "") or node.faction or "").lower()

        # 1. Datalink allies (strictly A21 FoW-authorized same-faction non-NPC ships on same primary body)
        allies: dict[str, dict[str, Any]] = {}
        ally_link_ok: set[str] = set()
        for sid_a, na in sorted(self.scheduler.nodes.items()):
            if sid_a == ship_id or na.fidelity == "DESTROYED" or na.primary_body_id != own_body:
                continue
            ra = self.runtime.registry.get(sid_a)
            if ra is None or not isinstance(ra.actor, ShipActor):
                continue
            if bool(getattr(ra, "is_npc", False)):
                continue
            if auth is not None and account_id is not None and not auth.can_view_ship(account_id, sid_a):
                continue
            fa = str(getattr(ra, "faction", "") or na.faction or "").lower()
            if not own_fac or fa != own_fac or self.is_hostile_pair(ship_id, sid_a):
                continue
            link = self.evaluate_datalink(ship_id, sid_a, now_ns)
            occ = link["mode"] == "OCCLUDED"
            if not occ:
                ally_link_ok.add(sid_a)
            allies[sid_a] = {
                "ship_id": sid_a,
                "hull_id": str(ra.actor.systems.hull_id),
                "docked": bool(na.docked_station_id is not None or na.fidelity == "DOCKED"),
                "mission_kill": bool(na.fidelity == "DESTROYED" or ra.actor.subsystems.mission_kill()),
                "link_mode": str(link["mode"]),
                "relay_id": link.get("relay_id"),
                "delay_s": link.get("delay_s"),
                "occluded_by": link.get("occluded_by"),
                "rel_position_m": None if occ else [round(float(c), 2) for c in sub(na.position_m, own_pos)],
                "rel_velocity_mps": None if occ else [round(float(c), 2) for c in sub(na.velocity_mps, own_vel)],
                "fuel_kg": None if occ else round(float(na.engineering.main_fuel_kg), 1),
                "torpedo_ammo": None if occ else int(getattr(ra.actor.systems, "torpedo_ammo", 0)),
            }

        # 2. Shared CIC pins (own ship's pins + unoccluded same-faction allies' shared pins on same body, max 6)
        pins_out: list[dict[str, Any]] = []
        seen_pid: set[str] = set()
        for p in self.cic_pins.get(ship_id, ()):
            if str(p.get("primary_body_id", "")) != own_body:
                continue
            pp = tuple(float(c) for c in p["position_m"])
            pins_out.append({
                "id": str(p["id"]),
                "kind": str(p["kind"]),
                "label": str(p["label"]),
                "seat": str(p.get("seat", "cic")),
                "owner_ship": str(p.get("owner_ship", ship_id)),
                "target_id": p.get("target_id"),
                "rel_position_m": [round(float(c), 2) for c in sub(pp, own_pos)],
                "tick": int(p.get("tick", 0)),
            })
            seen_pid.add(str(p["id"]))
        for sid_a in sorted(ally_link_ok):
            if len(pins_out) >= MAX_PU_CIC_PINS_PER_SHIP:
                break
            for p in self.cic_pins.get(sid_a, ()):
                if len(pins_out) >= MAX_PU_CIC_PINS_PER_SHIP:
                    break
                if not p.get("shared", True) or str(p.get("primary_body_id", "")) != own_body:
                    continue
                if str(p["id"]) in seen_pid:
                    continue
                pp = tuple(float(c) for c in p["position_m"])
                pins_out.append({
                    "id": str(p["id"]),
                    "kind": str(p["kind"]),
                    "label": str(p["label"]),
                    "seat": str(p.get("seat", "cic")),
                    "owner_ship": sid_a,
                    "target_id": p.get("target_id"),
                    "rel_position_m": [round(float(c), 2) for c in sub(pp, own_pos)],
                    "tick": int(p.get("tick", 0)),
                })
                seen_pid.add(str(p["id"]))

        # 3. Squadron C2 orders scoped strictly to own faction & A21 FoW-authorized ships on own primary body
        orders_out: list[dict[str, Any]] = []
        pending_out: list[dict[str, Any]] = []
        for o in self.c2_orders[-16:]:
            if str(o.get("faction", "")).lower() != own_fac or str(o.get("primary_body_id", "")) != own_body:
                continue
            iss_s = str(o.get("issuer_ship", ""))
            tgt_s = str(o.get("target_ship", ""))
            if auth is not None and account_id is not None:
                if iss_s != ship_id and not auth.can_view_ship(account_id, iss_s):
                    continue
                if tgt_s != ship_id and not auth.can_view_ship(account_id, tgt_s):
                    continue
            op = o.get("position_m")
            rel_op = (
                [round(float(c), 2) for c in sub(tuple(float(x) for x in op), own_pos)]
                if (isinstance(op, (list, tuple)) and len(op) == 3)
                else None
            )
            tot_rem = None
            if o.get("tot_ns") is not None:
                tot_rem = round(max(0.0, (int(o["tot_ns"]) - int(now_ns)) / float(NS_PER_SECOND)), 1)
            item = {
                "order_id": str(o["order_id"]),
                "issuer_ship": str(o["issuer_ship"]),
                "target_ship": str(o["target_ship"]),
                "kind": str(o["kind"]),
                "status": str(o["status"]),
                "detail": str(o.get("detail", "")),
                "target_id": o.get("target_id"),
                "rel_position_m": rel_op,
                "radius_m": float(o.get("radius_m", 250.0)),
                "link_mode": str(o.get("link_mode", "OPTICAL_LASER")),
                "relay_id": o.get("relay_id"),
                "occluded_by": o.get("occluded_by"),
                "delay_s": o.get("delay_s"),
                "tot_rem_s": tot_rem,
                "stage": str(o.get("stage", "")),
            }
            orders_out.append(item)
            if item["target_ship"] == ship_id and item["status"] == "PROPOSED":
                pending_out.append(item)
        if len(orders_out) > 12:
            orders_out = orders_out[-12:]
        return {
            "cic_pins": pins_out,
            "c2_orders": orders_out,
            "c2_pending_for_me": pending_out,
            "datalink_allies": allies,
        }

    def _station_delivery_metrics(
        self,
        body_id: str,
        tgt_pos: tuple[float, float, float],
        tgt_vel: tuple[float, float, float],
        now_ns: int,
        *,
        preferred_station_id: str | None = None,
    ) -> tuple[str | None, float, float]:
        """Return `(station_id, min_collar_dist_m, collar_rel_speed_mps)` for the closest public station on `body_id`."""
        best_sid: str | None = None
        best_d = math.inf
        best_v = math.inf
        cand_ids = (
            [str(preferred_station_id)]
            if (preferred_station_id and str(preferred_station_id) in self.catalogue.stations)
            else sorted(self.catalogue.stations.keys())
        )
        for st_id in cand_ids:
            st = self.catalogue.stations[st_id]
            if not st.public_visible or st.parent_body_id != body_id:
                continue
            sv = self.catalogue.station_state_bci(st_id, now_ns)
            d_center = norm(sub(tgt_pos, sv.position_m))
            v_center = norm(sub(tgt_vel, sv.velocity_mps))
            d_best_st = d_center
            v_best_st = v_center
            for p in (st.ports if st.ports else ()):
                ps = self.catalogue.port_state_bci(st_id, p.berth_id, now_ns)
                dp = norm(sub(tgt_pos, ps.position_m))
                if dp < d_best_st:
                    d_best_st = dp
                vp = norm(sub(tgt_vel, ps.velocity_mps))
                if vp < v_best_st:
                    v_best_st = vp
            if d_best_st < best_d:
                best_d = d_best_st
                best_v = v_best_st
                best_sid = st_id
        return best_sid, best_d, best_v

    def get_tether_snapshot_for_ship(self, ship_id: str, now_ns: int) -> dict[str, Any]:
        """Pure read-only projection of `ship_id`'s physical tow tether & berth delivery status (PU-29)."""
        rec = self.runtime.registry.get(ship_id)
        hull_id = str(rec.actor.systems.hull_id) if (rec is not None and isinstance(rec.actor, ShipActor)) else "lab_courier"
        is_tug = (hull_id == "heavy_tug") or (rec is not None and isinstance(rec.actor, ShipActor) and str(getattr(rec.actor.systems, "role_class", "")) == "tug")
        def_max = PU_TETHER_TUG_MAX_TENSION_N if is_tug else PU_TETHER_DEFAULT_MAX_TENSION_N
        td = self.tethers.get(str(ship_id))
        if not td:
            return {
                "state": "FREE",
                "target_id": None,
                "target_kind": None,
                "rest_length_m": 0.0,
                "min_rest_m": PU_TETHER_MIN_REST_M,
                "max_rest_m": 160.0,
                "spool_mode": "HOLD",
                "tension_n": 0.0,
                "max_tension_n": def_max,
                "peak_tension_n": 0.0,
                "deliver_ready": False,
                "deliver_station_id": None,
                "deliver_range_m": None,
            }
        state = str(td.get("state", "FREE"))
        tid = td.get("target_id")
        tkind = td.get("target_kind")
        deliver_ready = False
        deliver_sid: str | None = None
        deliver_rng: float | None = None
        if state == "ATTACHED" and tid:
            node = self.scheduler.nodes.get(ship_id)
            if node is not None:
                tgt_pos: tuple[float, float, float] | None = None
                tgt_vel: tuple[float, float, float] = ZERO
                if tkind == "ship" and str(tid) in self.scheduler.nodes:
                    tn = self.scheduler.nodes[str(tid)]
                    tgt_pos, tgt_vel = tn.position_m, tn.velocity_mps
                elif tkind == "wreck":
                    wr = self.runtime.registry.get(str(tid))
                    if wr is not None and wr.kind == "WRECK" and not wr.manifest.get("delivered"):
                        tgt_pos = tuple(float(c) for c in wr.manifest.get("position_m", [0.0, 0.0, 0.0]))
                        tgt_vel = tuple(float(c) for c in wr.manifest.get("velocity_mps", [0.0, 0.0, 0.0]))
                if tgt_pos is not None:
                    dsid, dd, dv = self._station_delivery_metrics(node.primary_body_id, tgt_pos, tgt_vel, now_ns)
                    if dsid is not None and math.isfinite(dd):
                        deliver_sid = dsid
                        deliver_rng = round(dd, 1)
                        deliver_ready = (dd <= PU_TETHER_DELIVER_RANGE_M and dv <= PU_TETHER_DELIVER_SPEED_MPS)
        return {
            "state": state,
            "target_id": tid,
            "target_kind": tkind,
            "rest_length_m": round(float(td.get("rest_length_m", 0.0)), 2),
            "min_rest_m": round(float(td.get("min_rest_m", PU_TETHER_MIN_REST_M)), 2),
            "max_rest_m": round(float(td.get("max_rest_m", 160.0)), 2),
            "spool_mode": str(td.get("spool_mode", "HOLD")),
            "tension_n": round(float(td.get("tension_n", 0.0)), 1),
            "max_tension_n": round(float(td.get("max_tension_n", def_max)), 1),
            "peak_tension_n": round(float(td.get("peak_tension_n", 0.0)), 1),
            "deliver_ready": bool(deliver_ready),
            "deliver_station_id": deliver_sid,
            "deliver_range_m": deliver_rng,
        }

    def handle_tether_action(
        self,
        ship_id: str,
        action: str,
        params: dict[str, Any],
        *,
        principal_id: str,
        session: str,
        now_ns: int,
        auth: Any | None = None,
        trade: Any | None = None,
    ) -> dict[str, Any]:
        """Authoritative PU physical tow tether (`attach`, `detach`, `spool`, `deliver`) (PU-29, ADR-117)."""
        node = self.scheduler.nodes.get(ship_id)
        rec = self.runtime.registry.get(ship_id)
        if node is None or rec is None or not isinstance(rec.actor, ShipActor):
            return {"ok": False, "reason": "unknown_ship"}
        if node.fidelity == "DESTROYED" or rec.lifecycle == "DESTROYED":
            return {"ok": False, "reason": "ship_destroyed"}
        actor: ShipActor = rec.actor
        helm_owner = actor.pilot.seats.get("helm")
        if helm_owner is not None and helm_owner != session:
            return {"ok": False, "reason": "occupied"}

        act = str(action or "").strip().lower()
        if act in ("reel", "in", "payout", "out", "hold", "stop"):
            params = dict(params or {})
            params["mode"] = act
            act = "spool"

        if act == "detach":
            td = self.tethers.get(str(ship_id))
            if not td or td.get("state") != "ATTACHED":
                return {"ok": False, "reason": "tether_not_attached"}
            old_tid = td.get("target_id")
            self.tethers.pop(str(ship_id), None)
            self._emit_fx(ship_id, "tether_detached", now_ns)
            ev = self.runtime._record_event(
                kind="pu_tether_detached",
                priority=20,
                entity_id=ship_id,
                principal_id=principal_id,
                payload={"target_id": old_tid, "session": session},
            )
            return {"ok": True, "reason": "tether_detached", "target_id": old_tid, "tether": self.get_tether_snapshot_for_ship(ship_id, now_ns), "event_seq": ev["event_seq"]}

        if act == "spool":
            td = self.tethers.get(str(ship_id))
            if not td or td.get("state") != "ATTACHED":
                return {"ok": False, "reason": "tether_not_attached"}
            alias = {"REEL": "REEL", "IN": "REEL", "PAYOUT": "PAYOUT", "OUT": "PAYOUT", "HOLD": "HOLD", "STOP": "HOLD"}
            resolved = alias.get(str(params.get("mode") or "").strip().upper())
            if resolved is None:
                return {"ok": False, "reason": "invalid_spool_mode"}
            td["spool_mode"] = resolved
            self._emit_fx(ship_id, f"tether_spool_{resolved.lower()}", now_ns)
            ev = self.runtime._record_event(
                kind="pu_tether_spool",
                priority=25,
                entity_id=ship_id,
                principal_id=principal_id,
                payload={"target_id": td.get("target_id"), "spool_mode": resolved, "session": session},
            )
            return {"ok": True, "reason": f"tether_spool_{resolved.lower()}", "spool_mode": resolved, "tether": self.get_tether_snapshot_for_ship(ship_id, now_ns), "event_seq": ev["event_seq"]}

        if act == "deliver":
            td = self.tethers.get(str(ship_id))
            if not td or td.get("state") != "ATTACHED" or not td.get("target_id"):
                return {"ok": False, "reason": "tether_not_attached"}
            tid = str(td["target_id"])
            tkind = str(td.get("target_kind", "wreck"))
            pref_sid = str(params.get("station_id") or "").strip() or None
            if pref_sid is not None and pref_sid not in self.catalogue.stations:
                return {"ok": False, "reason": "unknown_station"}
            if tkind == "wreck":
                wrec = self.runtime.registry.get(tid)
                if wrec is None or wrec.kind != "WRECK" or wrec.manifest.get("delivered") or wrec.lifecycle == "RETIRED":
                    self.tethers.pop(str(ship_id), None)
                    return {"ok": False, "reason": "wreck_unavailable"}
                t_pos = tuple(float(c) for c in wrec.manifest.get("position_m", [0.0, 0.0, 0.0]))
                t_vel = tuple(float(c) for c in wrec.manifest.get("velocity_mps", [0.0, 0.0, 0.0]))
            else:
                tnode = self.scheduler.nodes.get(tid)
                if tnode is None or tnode.fidelity in ("DESTROYED", "DOCKED") or tnode.primary_body_id != node.primary_body_id:
                    self.tethers.pop(str(ship_id), None)
                    return {"ok": False, "reason": "target_unavailable"}
                t_pos, t_vel = tnode.position_m, tnode.velocity_mps

            dsid, dist_m, rel_v = self._station_delivery_metrics(node.primary_body_id, t_pos, t_vel, now_ns, preferred_station_id=pref_sid)
            if dsid is None or not math.isfinite(dist_m):
                return {"ok": False, "reason": "no_station_on_body"}
            if dist_m > PU_TETHER_DELIVER_RANGE_M:
                return {"ok": False, "reason": "outside_delivery_corridor", "station_id": dsid, "distance_m": round(dist_m, 1), "max_range_m": PU_TETHER_DELIVER_RANGE_M}
            if rel_v > PU_TETHER_DELIVER_SPEED_MPS:
                return {"ok": False, "reason": "delivery_speed_too_high", "station_id": dsid, "rel_speed_mps": round(rel_v, 2), "max_speed_mps": PU_TETHER_DELIVER_SPEED_MPS}

            if tkind == "wreck":
                if trade is None or not hasattr(trade, "deliver_towed_wreck_to_station"):
                    return {"ok": False, "reason": "trade_unavailable"}
                dres = trade.deliver_towed_wreck_to_station(
                    ship_id=ship_id,
                    wreck_record=self.runtime.registry.get(tid),
                    station_id=dsid,
                    principal_id=principal_id,
                    epoch_ns=now_ns,
                )
                if not dres.get("ok"):
                    return dres
                self.tethers.pop(str(ship_id), None)
                self._emit_fx(ship_id, "cargo_received", now_ns)
                if self.on_wreck_delivered is not None:
                    self.on_wreck_delivered(str(ship_id), str(tid), str(principal_id), dict(dres), int(now_ns))
                ev = self.runtime._record_event(
                    kind="pu_tether_wreck_delivered",
                    priority=15,
                    entity_id=ship_id,
                    principal_id=principal_id,
                    payload={"wreck_id": tid, "station_id": dsid, "payout_cr": dres.get("payout_cr", 0.0), "delivered_kg": dres.get("delivered_kg", 0.0)},
                )
                return {**dres, "tether": self.get_tether_snapshot_for_ship(ship_id, now_ns), "event_seq": ev["event_seq"]}

            # Case 2: Towed friendly ship emergency rescue dock into an open berth!
            st_spec = self.catalogue.stations[dsid]
            occupied_berths = {
                str(n.docked_berth_id)
                for n in self.scheduler.nodes.values()
                if n.docked_station_id == dsid and n.docked_berth_id and n.fidelity == "DOCKED"
            }
            open_berth: str | None = None
            for p in st_spec.ports:
                if p.berth_id in occupied_berths:
                    continue
                if self.scheduler.berth_reserved_by_fn is not None:
                    res_h = self.scheduler.berth_reserved_by_fn(dsid, p.berth_id, tid, int(now_ns))
                    if res_h is not None and res_h != tid:
                        continue
                open_berth = p.berth_id
                break
            if open_berth is None:
                return {"ok": False, "reason": "no_open_berth", "station_id": dsid}
            # Harbor collar transfer into the open berth prior to hard-latching via scheduler.dock_ship
            tnode_d = self.scheduler.nodes.get(tid)
            if tnode_d is None:
                return {"ok": False, "reason": "target_unavailable"}
            ps_open = self.catalogue.port_state_bci(dsid, open_berth, now_ns)
            tnode_d.position_m = ps_open.position_m
            tnode_d.velocity_mps = ps_open.velocity_mps
            tnode_d.q_wxyz = ps_open.q_wxyz
            tnode_d.omega_rad_s = ZERO
            dock_res = self.scheduler.dock_ship(tid, dsid, open_berth, now_ns)
            if not dock_res.get("ok"):
                return dock_res
            trec = self.runtime.registry.get(tid)
            # Only pay port rescue stipend/standing for genuinely distressed/disabled ships (prevents healthy-ship farming).
            t_eng = tnode_d.engineering
            is_distressed_ship = bool(
                (float(t_eng.main_fuel_kg) <= 0.5 and float(t_eng.rcs_fuel_kg) <= 0.5)
                or bool(t_eng.thermal_tripped)
                or float(getattr(t_eng, "hull_integrity", 1.0)) < 0.70
                or float(getattr(t_eng, "reactor_health", 1.0)) < 0.65
                or float(getattr(t_eng, "drive_health", 1.0)) < 0.65
                or (trec is not None and bool(trec.manifest.get("crisis_id")))
            )
            if trec is not None and isinstance(trec.actor, ShipActor):
                trec.actor.pilot.latch(int(self.runtime.clock.tick_index), "tow_rescue_docked")
                trec.actor.assist.abort("tow_rescue_docked")
                trec.revision += 1
            self.tethers.pop(str(ship_id), None)
            rcpt = None
            if trade is not None and hasattr(trade, "record_tow_rescue_receipt"):
                rcpt = trade.record_tow_rescue_receipt(
                    tug_ship_id=ship_id,
                    rescued_ship_id=tid,
                    station_id=dsid,
                    berth_id=open_berth,
                    principal_id=principal_id,
                    epoch_ns=now_ns,
                    eligible_for_stipend=is_distressed_ship,
                )
            self._emit_fx(ship_id, "docked_latched", now_ns)
            ev = self.runtime._record_event(
                kind="pu_tether_ship_rescued",
                priority=15,
                entity_id=ship_id,
                principal_id=principal_id,
                payload={"rescued_ship_id": tid, "station_id": dsid, "berth_id": open_berth, "receipt_id": rcpt.get("receipt_id") if rcpt else None},
            )
            return {
                "ok": True,
                "reason": "towed_ship_rescued_docked",
                "rescued_ship_id": tid,
                "station_id": dsid,
                "berth_id": open_berth,
                "receipt": rcpt,
                "tether": self.get_tether_snapshot_for_ship(ship_id, now_ns),
                "event_seq": ev["event_seq"],
            }

        if act != "attach":
            return {"ok": False, "reason": f"invalid_tether_action:{act}"}

        if node.docked_station_id is not None or node.fidelity == "DOCKED":
            return {"ok": False, "reason": "ship_is_docked"}
        existing = self.tethers.get(str(ship_id))
        if existing and existing.get("state") == "ATTACHED":
            return {"ok": False, "reason": "already_attached", "target_id": existing.get("target_id")}

        own_hull = str(actor.systems.hull_id)
        is_tug = (own_hull == "heavy_tug") or (str(getattr(actor.systems, "role_class", "")) == "tug")
        raw_tid = str(params.get("target_id") or "").strip() or None
        if not raw_tid:
            sel = node.selected_target_id
            if sel and (str(sel) in self.scheduler.nodes or (self.runtime.registry.get(str(sel)) is not None and self.runtime.registry.get(str(sel)).kind == "WRECK")):
                raw_tid = str(sel)
        if not raw_tid:
            # Pick closest eligible undelivered wreck or authorized friendly undocked ship on same body
            best_d = math.inf
            for r_c in self.runtime.registry._records.values():
                if r_c.kind == "WRECK" and not r_c.manifest.get("delivered") and r_c.lifecycle != "RETIRED":
                    wb = str(r_c.manifest.get("primary_body_id") or r_c.frame_id.replace("BCI:", ""))
                    if wb == node.primary_body_id:
                        wp = tuple(float(c) for c in r_c.manifest.get("position_m", [0.0, 0.0, 0.0]))
                        d_c = norm(sub(wp, node.position_m))
                        if d_c < best_d:
                            best_d = d_c
                            raw_tid = str(r_c.entity_id)
            for sid_c, nc in self.scheduler.nodes.items():
                if sid_c == ship_id or nc.fidelity in ("DESTROYED", "DOCKED") or nc.primary_body_id != node.primary_body_id:
                    continue
                if self.is_hostile_pair(ship_id, sid_c):
                    continue
                if auth is not None and not auth.can_view_ship(principal_id, sid_c):
                    continue
                d_c = norm(sub(nc.position_m, node.position_m))
                if d_c < best_d:
                    best_d = d_c
                    raw_tid = str(sid_c)
        if not raw_tid:
            return {"ok": False, "reason": "missing_target"}
        if raw_tid == ship_id:
            return {"ok": False, "reason": "cannot_tether_self"}

        # Ensure target is not already towed by another ship
        for other_tug, ot in self.tethers.items():
            if ot.get("state") == "ATTACHED" and ot.get("target_id") == raw_tid:
                return {"ok": False, "reason": "target_already_tethered", "towed_by": other_tug}

        body = self.catalogue.bodies.get(node.primary_body_id)
        tgt_kind = ""
        tgt_pos: tuple[float, float, float]
        tgt_vel: tuple[float, float, float]
        tgt_contact: dict[str, Any]
        if raw_tid in self.scheduler.nodes:
            tn = self.scheduler.nodes[raw_tid]
            tr = self.runtime.registry.get(raw_tid)
            if tn.fidelity == "DESTROYED" or tr is None or not isinstance(tr.actor, ShipActor):
                return {"ok": False, "reason": "target_unavailable"}
            if tn.docked_station_id is not None or tn.fidelity == "DOCKED":
                return {"ok": False, "reason": "target_is_docked"}
            if tn.primary_body_id != node.primary_body_id:
                return {"ok": False, "reason": "different_primary_body"}
            if self.is_hostile_pair(ship_id, raw_tid):
                return {"ok": False, "reason": "hostile_target_refused"}
            if auth is not None and not auth.can_view_ship(principal_id, raw_tid):
                return {"ok": False, "reason": "target_not_visible"}
            tgt_kind = "ship"
            tgt_pos, tgt_vel = tn.position_m, tn.velocity_mps
            tgt_contact = {"id": raw_tid, "kind": "ship", "hull_id": str(tr.actor.systems.hull_id)}
        else:
            wr = self.runtime.registry.get(raw_tid)
            if wr is None or wr.kind != "WRECK" or wr.manifest.get("delivered") or wr.lifecycle == "RETIRED":
                return {"ok": False, "reason": "unknown_target"}
            wb = str(wr.manifest.get("primary_body_id") or wr.frame_id.replace("BCI:", ""))
            if wb != node.primary_body_id:
                return {"ok": False, "reason": "different_primary_body"}
            tgt_kind = "wreck"
            tgt_pos = tuple(float(c) for c in wr.manifest.get("position_m", [0.0, 0.0, 0.0]))
            tgt_vel = tuple(float(c) for c in wr.manifest.get("velocity_mps", [0.0, 0.0, 0.0]))
            tgt_contact = {"id": raw_tid, "kind": "salvage", "hull_id": str(wr.manifest.get("hull_id", "wreck_hulk"))}

        if body is not None and _segment_occluded_by_sphere(node.position_m, tgt_pos, ZERO, float(body.radius_m) * 1.005):
            return {"ok": False, "reason": "target_occluded"}

        max_range_m = tether_attach_range_m(own_hull, raw_tid, tgt_contact, base_range_m=140.0 if is_tug else 85.0)
        dist_m = norm(sub(tgt_pos, node.position_m))
        rel_spd = norm(sub(tgt_vel, node.velocity_mps))
        if dist_m > max_range_m:
            return {"ok": False, "reason": "out_of_tether_range", "distance_m": round(dist_m, 1), "max_range_m": max_range_m}
        if rel_spd > PU_TETHER_MAX_SPEED_MPS:
            return {"ok": False, "reason": "relative_speed_too_high", "rel_speed_mps": round(rel_spd, 3), "max_speed_mps": PU_TETHER_MAX_SPEED_MPS}

        own_r = float(hull_geometry(own_hull).get("bounding_radius_m", 17.5))
        tgt_r = resolve_contact_bounding_radius_m(raw_tid, tgt_contact)
        min_rest = round(max(PU_TETHER_MIN_REST_M, own_r + tgt_r + 6.0), 1)
        max_rest = round(max(max_range_m + 60.0, dist_m + 40.0), 1)
        rest_len = round(max(min_rest, dist_m), 2)
        max_tens = PU_TETHER_TUG_MAX_TENSION_N if is_tug else PU_TETHER_DEFAULT_MAX_TENSION_N
        spool_r = PU_TETHER_TUG_SPOOL_RATE_MPS if is_tug else PU_TETHER_SPOOL_RATE_MPS

        self.tethers[str(ship_id)] = {
            "state": "ATTACHED",
            "target_id": raw_tid,
            "target_kind": tgt_kind,
            "primary_body_id": str(node.primary_body_id),
            "rest_length_m": rest_len,
            "min_rest_m": min_rest,
            "max_rest_m": max_rest,
            "spool_mode": "HOLD",
            "spool_rate_mps": spool_r,
            "tension_n": 0.0,
            "max_tension_n": max_tens,
            "peak_tension_n": 0.0,
            "attached_ns": int(now_ns),
        }
        self._emit_fx(ship_id, "tether_attached", now_ns)
        ev = self.runtime._record_event(
            kind="pu_tether_attached",
            priority=20,
            entity_id=ship_id,
            principal_id=principal_id,
            payload={"target_id": raw_tid, "target_kind": tgt_kind, "rest_length_m": rest_len, "max_tension_n": max_tens, "session": session},
        )
        return {
            "ok": True,
            "reason": "tether_attached",
            "target_id": raw_tid,
            "target_kind": tgt_kind,
            "tether": self.get_tether_snapshot_for_ship(ship_id, now_ns),
            "event_seq": ev["event_seq"],
        }

    def _step_tethers(self, dt_s: float, now_ns: int) -> None:
        """Advance physical damped spring-damper tow tethers with exact Newton's 3rd law momentum conservation."""
        if not self.tethers or dt_s <= 0.0:
            return
        for sid, td in list(self.tethers.items()):
            if td.get("state") != "ATTACHED":
                continue
            tug_n = self.scheduler.nodes.get(sid)
            tug_r = self.runtime.registry.get(sid)
            if tug_n is None or tug_r is None or not isinstance(tug_r.actor, ShipActor) or tug_n.fidelity in ("DESTROYED", "DOCKED"):
                self.tethers.pop(sid, None)
                continue
            tid = str(td.get("target_id") or "")
            tkind = str(td.get("target_kind") or "wreck")
            tgt_n: HybridShipNode | None = None
            tgt_r: Any = None
            if tkind == "ship":
                tgt_n = self.scheduler.nodes.get(tid)
                tgt_r = self.runtime.registry.get(tid)
                if tgt_n is None or tgt_r is None or not isinstance(tgt_r.actor, ShipActor) or tgt_n.fidelity in ("DESTROYED", "DOCKED") or tgt_n.primary_body_id != tug_n.primary_body_id:
                    self.tethers.pop(sid, None)
                    continue
            else:
                tgt_r = self.runtime.registry.get(tid)
                if tgt_r is None or tgt_r.kind != "WRECK" or tgt_r.manifest.get("delivered") or tgt_r.lifecycle == "RETIRED":
                    self.tethers.pop(sid, None)
                    continue
                w_body = str(tgt_r.manifest.get("primary_body_id") or tgt_r.frame_id.replace("BCI:", ""))
                if w_body != tug_n.primary_body_id:
                    self.tethers.pop(sid, None)
                    continue

            tug_mass = max(100.0, float(tug_n.engineering.total_mass_kg))
            if tkind == "ship" and tgt_n is not None:
                tgt_mass = max(100.0, float(tgt_n.engineering.total_mass_kg))
            else:
                dm = float(tgt_r.manifest.get("dry_mass_kg", 0.0))
                if dm <= 0.0:
                    dm = max(900.0, float(tgt_r.manifest.get("salvage_alloy_kg", 0.0)) * 8.0)
                tgt_mass = max(250.0, dm)

            rem = float(dt_s)
            min_rest = float(td.get("min_rest_m", PU_TETHER_MIN_REST_M))
            max_rest = float(td.get("max_rest_m", 180.0))
            spool_rate = float(td.get("spool_rate_mps", PU_TETHER_SPOOL_RATE_MPS))
            max_tens = float(td.get("max_tension_n", PU_TETHER_DEFAULT_MAX_TENSION_N))

            while rem > 1e-6 and td.get("state") == "ATTACHED":
                h = min(rem, 0.05)
                rem -= h
                sm = str(td.get("spool_mode", "HOLD"))
                if sm == "REEL":
                    td["rest_length_m"] = max(min_rest, float(td["rest_length_m"]) - spool_rate * h)
                    if float(td["rest_length_m"]) <= min_rest + 1e-6:
                        td["spool_mode"] = "HOLD"
                elif sm == "PAYOUT":
                    td["rest_length_m"] = min(max_rest, float(td["rest_length_m"]) + spool_rate * h)
                    if float(td["rest_length_m"]) >= max_rest - 1e-6:
                        td["spool_mode"] = "HOLD"

                tug_pos = tug_n.position_m
                tug_vel = tug_n.velocity_mps
                if tkind == "ship" and tgt_n is not None:
                    tgt_pos = tgt_n.position_m
                    tgt_vel = tgt_n.velocity_mps
                else:
                    tgt_pos = tuple(float(c) for c in tgt_r.manifest.get("position_m", [0.0, 0.0, 0.0]))
                    tgt_vel = tuple(float(c) for c in tgt_r.manifest.get("velocity_mps", [0.0, 0.0, 0.0]))

                r_vec = sub(tgt_pos, tug_pos)
                dist_m = norm(r_vec)
                rest_m = float(td["rest_length_m"])
                if dist_m <= rest_m or dist_m < 1e-6:
                    td["tension_n"] = 0.0
                    continue

                r_hat = normalize(r_vec)
                sep_rate = dot(sub(tgt_vel, tug_vel), r_hat)
                tension = PU_TETHER_K_SPRING * (dist_m - rest_m) + max(0.0, PU_TETHER_C_DAMP * sep_rate)
                td["peak_tension_n"] = max(float(td.get("peak_tension_n", 0.0)), tension)
                if tension > max_tens:
                    td["state"] = "SNAPPED"
                    td["target_id"] = None
                    td["spool_mode"] = "HOLD"
                    td["tension_n"] = tension
                    self._emit_fx(sid, "tether_snapped", now_ns)
                    self.runtime._record_event(
                        kind="pu_tether_snapped",
                        priority=15,
                        entity_id=sid,
                        payload={"target_id": tid, "tension_n": round(tension, 1), "max_tension_n": max_tens},
                    )
                    break

                td["tension_n"] = tension
                # Exact equal-and-opposite impulse J = T * h -> exact two-body momentum conservation!
                imp_j = tension * h
                dv_tug = scale(r_hat, imp_j / tug_mass)
                dv_tgt = scale(r_hat, -imp_j / tgt_mass)
                tug_n.velocity_mps = add(tug_vel, dv_tug)
                tug_n.position_m = add(tug_pos, scale(dv_tug, 0.5 * h))
                tug_r.actor.motion.velocity = tug_n.velocity_mps
                tug_r.actor.motion.position = tug_n.position_m
                if tkind == "ship" and tgt_n is not None and tgt_r is not None:
                    tgt_n.velocity_mps = add(tgt_vel, dv_tgt)
                    tgt_n.position_m = add(tgt_pos, scale(dv_tgt, 0.5 * h))
                    tgt_r.actor.motion.velocity = tgt_n.velocity_mps
                    tgt_r.actor.motion.position = tgt_n.position_m
                else:
                    new_w_vel = add(tgt_vel, dv_tgt)
                    new_w_pos = add(tgt_pos, scale(dv_tgt, 0.5 * h))
                    tgt_r.manifest["velocity_mps"] = [float(c) for c in new_w_vel]
                    tgt_r.manifest["position_m"] = [float(c) for c in new_w_pos]
                    tgt_r.manifest["epoch_ns"] = int(now_ns)
                    tgt_r.epoch_ns = int(now_ns)

    def _step_cic_pins(self, dt_s: float, now_ns: int) -> None:
        """Coast free-space orbital CIC pins along local gravity so tactical marks co-orbit with the fleet."""
        if not self.cic_pins:
            return
        for plist in self.cic_pins.values():
            for p in plist:
                vel = p.get("velocity_mps")
                if not (isinstance(vel, (list, tuple)) and len(vel) == 3):
                    continue
                v0 = tuple(float(c) for c in vel)
                if norm(v0) <= 1e-6:
                    continue
                p0 = tuple(float(c) for c in p["position_m"])
                body_id = str(p.get("primary_body_id", ""))
                acc = multi_body_accel_bci(p0, body_id, now_ns, self.catalogue)
                v1 = add(v0, scale(acc, dt_s))
                p1 = add(p0, scale(v1, dt_s))
                p["position_m"] = [round(float(c), 2) for c in p1]
                p["velocity_mps"] = [round(float(c), 3) for c in v1]

    def _step_c2_orders(self, dt_s: float, now_ns: int) -> None:
        """Step Squadron C2 datalink delivery, real-physics wingman maneuvers & synchronized TOT salvos."""
        if not self.c2_orders:
            return
        for o in self.c2_orders:
            st = str(o.get("status", ""))
            if st not in ("QUEUED", "ACCEPTED"):
                continue
            recv_id = str(o["target_ship"])
            send_id = str(o["issuer_ship"])
            recv_n = self.scheduler.nodes.get(recv_id)
            recv_r = self.runtime.registry.get(recv_id)
            if recv_n is None or recv_r is None or not isinstance(recv_r.actor, ShipActor) or recv_n.fidelity in ("DESTROYED", "DOCKED"):
                o["status"] = "CANCELLED"
                o["detail"] = "receiver_unavailable"
                continue

            # Coast co-orbital waypoint/flank coordinates in gravity field
            if o.get("kind") in NAV_C2_KINDS and o.get("position_m") is not None:
                p0 = tuple(float(c) for c in o["position_m"])
                v0 = tuple(float(c) for c in (o.get("velocity_mps") or ZERO))
                if norm(v0) > 1e-6:
                    body_id = str(o.get("primary_body_id", recv_n.primary_body_id))
                    acc_w = multi_body_accel_bci(p0, body_id, now_ns, self.catalogue)
                    v1 = add(v0, scale(acc_w, dt_s))
                    p1 = add(p0, scale(v1, dt_s))
                    o["position_m"] = [float(c) for c in p1]
                    o["velocity_mps"] = [float(c) for c in v1]
                    if o.get("flank_via_m") is not None:
                        fv0 = tuple(float(c) for c in o["flank_via_m"])
                        o["flank_via_m"] = [float(c) for c in add(fv0, scale(v1, dt_s))]

            if st == "QUEUED":
                link = self.evaluate_datalink(send_id, recv_id, now_ns)
                o["link_mode"] = str(link["mode"])
                o["relay_id"] = link.get("relay_id")
                o["occluded_by"] = link.get("occluded_by")
                o["delay_s"] = link.get("delay_s")
                if link["mode"] == "OPTICAL_LASER":
                    if o.get("deliver_ns") is None:
                        o["deliver_ns"] = int(now_ns) + int(round(float(link["delay_s"] or 0.0) * NS_PER_SECOND))
                    else:
                        o["deliver_ns"] = min(int(o["deliver_ns"]), int(now_ns) + int(round(float(link["delay_s"] or 0.0) * NS_PER_SECOND)))
                elif link["mode"] == "RADIO_RELAY" and o.get("deliver_ns") is None:
                    o["deliver_ns"] = int(now_ns) + int(round(float(link["delay_s"] or 0.3) * NS_PER_SECOND))
                elif link["mode"] == "OCCLUDED":
                    o["deliver_ns"] = None
                if o.get("deliver_ns") is not None and int(now_ns) >= int(o["deliver_ns"]):
                    self._deliver_c2_order(o, now_ns)
                continue

            # ACCEPTED execution
            actor: ShipActor = recv_r.actor
            kind = str(o["kind"])
            if kind == "TOT_SALVO":
                if actor.pilot.seats.get("ops") is not None and o.get("detail") == "auto_accepted_uncrewed":
                    o["status"] = "OVERRIDDEN"
                    o["detail"] = "human_seat_claimed"
                    continue
                lt_ns = int(o.get("launch_ns") or (int(now_ns) + 1))
                if int(now_ns) >= lt_ns:
                    tid = o.get("target_id")
                    res = self.launch_ordnance(
                        recv_id,
                        principal_id="c2_tot",
                        session="c2_tot",
                        target_id=str(tid) if tid else None,
                        ordnance_kind="torpedo",
                        now_ns=now_ns,
                        auth=None,
                    )
                    if res.get("ok"):
                        o["status"] = "EXECUTED"
                        o["detail"] = f"salvo_launched:{res.get('salvo_id', '')}"
                        self.runtime._record_event(
                            kind="pu_c2_tot_launched",
                            priority=15,
                            entity_id=recv_id,
                            payload={"order_id": o["order_id"], "target_id": tid, "salvo_id": res.get("salvo_id")},
                        )
                    else:
                        o["status"] = "CANCELLED"
                        o["detail"] = str(res.get("reason", "tot_aborted"))
                        self.runtime._record_event(
                            kind="pu_c2_tot_aborted",
                            priority=20,
                            entity_id=recv_id,
                            payload={"order_id": o["order_id"], "target_id": tid, "detail": o["detail"]},
                        )
                continue

            if kind in NAV_C2_KINDS and o.get("position_m") is not None:
                # Never fight an active human helm pilot
                if actor.pilot.seats.get("helm") is not None and (actor.pilot.armed or o.get("detail") != "crew_accepted"):
                    if actor.pilot.armed:
                        o["status"] = "OVERRIDDEN"
                        o["detail"] = "manual_helm"
                        continue
                eng = recv_n.engineering
                if eng.main_fuel_kg <= 1e-4 and eng.rcs_fuel_kg <= 1e-4:
                    o["status"] = "CANCELLED"
                    o["detail"] = "out_of_fuel"
                    continue
                prof = get_propulsion_profile(str(getattr(recv_n, "drive_profile", "epstein_torch")))
                if prof is None:
                    continue

                # Sub-step at <= 0.5 s for crisp braking & exact fuel/heat conservation across both 60 Hz & coarse ticks
                rem_s = float(dt_s)
                while rem_s > 1e-6 and o.get("status") == "ACCEPTED":
                    h = min(rem_s, 0.5)
                    rem_s -= h
                    if o.get("stage") == "VIA" and o.get("flank_via_m") is not None:
                        goal_p = tuple(float(c) for c in o["flank_via_m"])
                        goal_v = tuple(float(c) for c in (o.get("velocity_mps") or ZERO))
                        if norm(sub(goal_p, recv_n.position_m)) <= max(90.0, float(o.get("radius_m", 250.0)) * 0.45):
                            o["stage"] = "APPROACH"
                            goal_p = tuple(float(c) for c in o["position_m"])
                    else:
                        goal_p = tuple(float(c) for c in o["position_m"])
                        goal_v = tuple(float(c) for c in (o.get("velocity_mps") or ZERO))

                    r_err = sub(goal_p, recv_n.position_m)
                    v_rel = sub(recv_n.velocity_mps, goal_v)
                    dist_m = norm(r_err)
                    spd_rel = norm(v_rel)

                    if kind == "HOLD_ELLIPSE":
                        rad = float(o.get("radius_m", 350.0))
                        if dist_m <= rad + 45.0 and spd_rel <= 2.5:
                            o["stage"] = "HOLDING"
                            recv_n.last_delivered_thrust_n = 0.0
                            break
                    elif dist_m <= 65.0 and spd_rel <= 2.5:
                        o["status"] = "EXECUTED"
                        o["stage"] = "ARRIVED"
                        o["detail"] = "waypoint_reached"
                        recv_n.last_delivered_thrust_n = 0.0
                        self.runtime._record_event(
                            kind="pu_c2_order_executed",
                            priority=20,
                            entity_id=recv_id,
                            payload={"order_id": o["order_id"], "kind": kind, "dist_m": round(dist_m, 1)},
                        )
                        break

                    # Compute real crew-G-safe acceleration limit & flip-and-burn lead-compensated braking speed
                    mass_kg = max(100.0, float(eng.total_mass_kg))
                    g_cap_mps2 = max(0.5, float(eng.max_safe_g) * G0_MPS2)
                    a_max_main = min(float(prof.max_thrust_n) / mass_kg, g_cap_mps2)
                    slew_rate = 1.10
                    t_flip_lead = math.pi / slew_rate + 0.6
                    a_brake = max(0.4, 0.72 * a_max_main)
                    # Exact flip-lead braking envelope: include flip lead while prograde, drop to 0 once already flipped retrograde!
                    nose_cur = rotate(recv_n.q_wxyz, (1.0, 0.0, 0.0))
                    r_dir = normalize(r_err, fallback=(1.0, 0.0, 0.0))
                    eff_flip_lead = 0.0 if dot(nose_cur, r_dir) < -0.2 else t_flip_lead
                    eff_d = max(0.0, dist_m - 15.0)
                    v_cap = min(85.0, max(0.0, -a_brake * eff_flip_lead + math.sqrt((a_brake * eff_flip_lead) ** 2 + 2.0 * a_brake * eff_d)))
                    v_des = add(goal_v, scale(r_dir, v_cap)) if dist_m > 4.0 else goal_v
                    dv_vec = sub(v_des, recv_n.velocity_mps)
                    dv_mag = norm(dv_vec)
                    if dv_mag <= 0.12:
                        recv_n.last_delivered_thrust_n = 0.0
                        continue

                    burn_dir = normalize(dv_vec, fallback=(1.0, 0.0, 0.0))
                    # Use RCS fine translation only once main braking has brought relative speed <= 8 m/s inside 160 m
                    if dist_m <= 160.0 and spd_rel <= 8.0 and dv_mag <= 8.0 and eng.rcs_fuel_kg > 1e-4:
                        rcs_prof = PROPULSION_PROFILES["rcs_hydrazine"]
                        rcs_f_max = min(float(rcs_prof.max_thrust_n), mass_kg * 1.5)
                        f_req = min(rcs_f_max, mass_kg * (dv_mag / max(h, 0.25)))
                        out_e = advance_engineering_interval(eng, h, rcs_thrust_n=f_req, enforce_crew_g_limit=True)
                        imp_rcs = float(out_e.consumed_rcs_fuel_kg) * float(rcs_prof.exhaust_velocity_mps)
                        if imp_rcs > 0.0:
                            dv_step = scale(burn_dir, imp_rcs / max(100.0, float(eng.total_mass_kg)))
                            recv_n.position_m = add(recv_n.position_m, scale(dv_step, 0.5 * h))
                            recv_n.velocity_mps = add(recv_n.velocity_mps, dv_step)
                            actor.motion.position = recv_n.position_m
                            actor.motion.velocity = recv_n.velocity_mps
                        continue

                    # Slew nose toward burn vector at realistic rate (1.10 rad/s); zero main thrust while misaligned > 22 deg
                    recv_n.q_wxyz = _slew_q_towards(recv_n.q_wxyz, burn_dir, slew_rate * h)
                    actor.motion.q = recv_n.q_wxyz
                    nose_w = rotate(recv_n.q_wxyz, (1.0, 0.0, 0.0))
                    err_deg = math.degrees(angle_between_vectors(nose_w, burn_dir))
                    if err_deg > 22.0 or eng.thermal_tripped or eng.main_fuel_kg <= 1e-4:
                        recv_n.last_delivered_thrust_n = 0.0
                        continue
                    f_req = min(float(prof.max_thrust_n), mass_kg * a_max_main, mass_kg * (dv_mag / max(h, 0.2)))
                    out_e = advance_engineering_interval(
                        eng,
                        h,
                        requested_thrust_n=f_req,
                        profile=prof,
                        enforce_crew_g_limit=True,
                    )
                    imp_ns = float(out_e.delivered_impulse_n_s)
                    if imp_ns > 0.0:
                        dv_step = scale(nose_w, imp_ns / max(100.0, float(eng.total_mass_kg)))
                        recv_n.position_m = add(recv_n.position_m, scale(dv_step, 0.5 * h))
                        recv_n.velocity_mps = add(recv_n.velocity_mps, dv_step)
                        recv_n.last_delivered_thrust_n = imp_ns / h
                        actor.motion.position = recv_n.position_m
                        actor.motion.velocity = recv_n.velocity_mps
                    else:
                        recv_n.last_delivered_thrust_n = 0.0

    def configure_watch_officer(
        self,
        ship_id: str,
        *,
        seat: str,
        enabled: bool,
        doctrine: str | None = None,
        principal_id: str,
        session: str,
        now_ns: int,
    ) -> dict[str, Any]:
        """Enable, disable, or change doctrine for an authoritative drop-in PU Watch-Officer (PU-25, ADR-113)."""
        node = self.scheduler.nodes.get(ship_id)
        rec = self.runtime.registry.get(ship_id)
        if node is None or rec is None or not isinstance(rec.actor, ShipActor):
            return {"ok": False, "reason": "unknown_ship"}
        if node.fidelity == "DESTROYED" or rec.lifecycle == "DESTROYED":
            return {"ok": False, "reason": "ship_destroyed"}
        actor: ShipActor = rec.actor
        cmd_owner = actor.pilot.seats.get("command")
        if cmd_owner is not None and cmd_owner != session:
            return {"ok": False, "reason": "occupied"}

        sk = str(seat or "").strip().lower()
        if sk not in VALID_WATCH_SEATS:
            return {"ok": False, "reason": f"invalid_watch_seat:{sk}"}
        roster = self._ensure_watch_roster(ship_id)
        entry = roster[sk]
        if doctrine is not None and str(doctrine).strip():
            doc = str(doctrine).strip().upper()
            if doc not in VALID_WATCH_DOCTRINES:
                return {"ok": False, "reason": f"invalid_doctrine:{doc}"}
            entry["doctrine"] = doc
        entry["enabled"] = bool(enabled)
        occupied = actor.pilot.seats.get(sk) is not None
        if not entry["enabled"]:
            entry["active"] = False
            entry["last_action"] = "disabled"
        elif occupied:
            entry["active"] = False
            entry["last_action"] = "yielded_to_human"
        else:
            entry["active"] = True
            entry["last_action"] = f"armed:{str(entry['doctrine']).lower()}"

        if any(bool(v.get("enabled")) for v in roster.values()):
            self.watch_officer_ships.add(str(ship_id))
        else:
            self.watch_officer_ships.discard(str(ship_id))

        ev = self.runtime._record_event(
            kind="pu_watch_officer_updated",
            priority=20,
            entity_id=ship_id,
            principal_id=principal_id,
            payload={
                "seat": sk,
                "enabled": entry["enabled"],
                "doctrine": entry["doctrine"],
                "active": entry["active"],
                "session": session,
            },
        )
        return {
            "ok": True,
            "reason": f"watch_{sk}_{'enabled' if entry['enabled'] else 'disabled'}",
            "seat": sk,
            "watch_officer": dict(entry),
            "watch_officers": self.get_watch_officers_snapshot(ship_id, actor),
            "event_seq": ev["event_seq"],
        }

    def _step_watch_officers(self, now_ns: int) -> None:
        """Bounded deterministic AI Watch-Officers executing solely via real finite-resource actions (O(enabled))."""
        tick = int(self.runtime.clock.tick_index)
        for sid in list(self.watch_officer_ships):
            roster = self.watch_officers.get(sid)
            node = self.scheduler.nodes.get(sid)
            rec = self.runtime.registry.get(sid)
            if not roster or node is None or rec is None or not isinstance(rec.actor, ShipActor):
                self.watch_officer_ships.discard(sid)
                continue
            actor: ShipActor = rec.actor
            if node.fidelity == "DESTROYED" or rec.lifecycle == "DESTROYED" or actor.subsystems.mission_kill():
                for e in roster.values():
                    e["active"] = False
                self.watch_officer_ships.discard(sid)
                continue
            if not any(bool(e.get("enabled")) for e in roster.values()):
                self.watch_officer_ships.discard(sid)
                continue

            last_eval = int(self._watch_last_eval_ns.get(sid, -WATCH_OFFICER_CADENCE_NS))
            if (int(now_ns) - last_eval) < WATCH_OFFICER_CADENCE_NS:
                continue
            self._watch_last_eval_ns[sid] = int(now_ns)
            owner_aid = str(rec.owner_account_id or "watch_officer")
            wo_sess = "__watch_officer__"
            mutated = False

            # --- 1. Engineering Watch-Officer ---
            eng_e = roster["engineering"]
            if eng_e.get("enabled"):
                if actor.pilot.seats.get("engineering") is not None:
                    eng_e["active"] = False
                    eng_e["last_action"] = "yielded_to_human"
                else:
                    eng_e["active"] = True
                    doc = str(eng_e.get("doctrine", "CONSERVATIVE")).upper()
                    eng = node.engineering
                    did_eng = False

                    # Priority 1: G-Juice before G-LOC
                    if (
                        (bool(getattr(eng, "g_loc_active", False)) or float(getattr(eng, "crew_stress", 0.0)) >= 0.65)
                        and int(actor.systems.juice_doses) > 0
                        and float(getattr(eng, "stim_load", 0.0)) < 0.75
                    ):
                        r = self.handle_engineering_action(
                            sid, "inject_juice", {}, principal_id=owner_aid, session=wo_sess, now_ns=now_ns
                        )
                        if r.get("ok"):
                            eng_e["last_action"] = "inject_juice"
                            eng_e["last_tick"] = tick
                            did_eng = True
                            mutated = True

                    # Priority 2: 6-Deck Fires & Hull Breaches (honoring dc_priority_deck first!)
                    if not did_eng:
                        prio_dk = actor.dc_priority_deck
                        target_dk = None
                        target_comp = None
                        if prio_dk and prio_dk in actor.compartments.compartments:
                            pc = actor.compartments.compartments[prio_dk]
                            if pc.fire_level > 0.05 or pc.breach_rate > 0.05 or pc.coolant_leak > 0.05:
                                target_dk, target_comp = prio_dk, pc
                        if target_comp is None:
                            worst_score = 0.05
                            for cid, comp in actor.compartments.compartments.items():
                                score = max(float(comp.fire_level) * 1.2, float(comp.breach_rate) * 1.4, float(comp.coolant_leak))
                                if score > worst_score:
                                    worst_score = score
                                    target_dk, target_comp = cid, comp

                        if target_dk is not None and target_comp is not None:
                            if target_comp.fire_level > 0.12 and not target_comp.hatch_sealed:
                                r = self.handle_engineering_action(
                                    sid, "hatch_seal", {"target": target_dk, "sealed": True},
                                    principal_id=owner_aid, session=wo_sess, now_ns=now_ns,
                                )
                                if r.get("ok"):
                                    eng_e["last_action"] = f"seal:{target_dk}"
                                    eng_e["last_tick"] = tick
                                    did_eng = True
                                    mutated = True
                            elif (
                                doc != "CONSERVATIVE"
                                and target_comp.fire_level > 0.15
                                and target_comp.hatch_sealed
                                and target_comp.pressure_kpa > 15.0
                                and not target_comp.vent_open
                            ):
                                r = self.handle_engineering_action(
                                    sid, "vent_comp", {"target": target_dk, "vent": True},
                                    principal_id=owner_aid, session=wo_sess, now_ns=now_ns,
                                )
                                if r.get("ok"):
                                    eng_e["last_action"] = f"vent:{target_dk}"
                                    eng_e["last_tick"] = tick
                                    did_eng = True
                                    mutated = True
                            elif not target_comp.dc_team:
                                r = self.handle_engineering_action(
                                    sid, "dc_send", {"target": target_dk},
                                    principal_id=owner_aid, session=wo_sess, now_ns=now_ns,
                                )
                                if r.get("ok"):
                                    eng_e["last_action"] = f"dc:{target_dk}"
                                    eng_e["last_tick"] = tick
                                    did_eng = True
                                    mutated = True
                        else:
                            # Repressurize safe vented decks once fire/breach cleared
                            for cid, comp in actor.compartments.compartments.items():
                                if comp.vent_open and comp.fire_level < 0.02 and comp.breach_rate < 0.02 and float(eng.o2_kg) >= 0.5:
                                    r = self.handle_engineering_action(
                                        sid, "vent_comp", {"target": cid, "vent": False},
                                        principal_id=owner_aid, session=wo_sess, now_ns=now_ns,
                                    )
                                    if r.get("ok"):
                                        eng_e["last_action"] = f"press:{cid}"
                                        eng_e["last_tick"] = tick
                                        did_eng = True
                                        mutated = True
                                    break

                    # Priority 3: Thermal & Stealth Radiators
                    if not did_eng:
                        if (eng.thermal_tripped or float(eng.temp_k) >= float(eng.t_warn_k)) and not eng.radiator_deployed:
                            r = self.handle_engineering_action(
                                sid, "radiator_deploy", {"deployed": True},
                                principal_id=owner_aid, session=wo_sess, now_ns=now_ns,
                            )
                            if r.get("ok"):
                                eng_e["last_action"] = "rad:ext"
                                eng_e["last_tick"] = tick
                                did_eng = True
                                mutated = True
                        elif doc == "STEALTH" and eng.radiator_deployed and float(eng.temp_k) < float(eng.t_warn_k) - 120.0:
                            r = self.handle_engineering_action(
                                sid, "radiator_deploy", {"deployed": False},
                                principal_id=owner_aid, session=wo_sess, now_ns=now_ns,
                            )
                            if r.get("ok"):
                                eng_e["last_action"] = "rad:stealth"
                                eng_e["last_tick"] = tick
                                did_eng = True
                                mutated = True

                    # Priority 4: Auto-reset tripped HUD breaker when battery has safe margin
                    if not did_eng and not bool(getattr(actor.systems, "hud_bus_online", True)):
                        if float(eng.battery_j) >= HUD_BREAKER_RESET_BATTERY_J + 500_000.0:
                            r = self.handle_engineering_action(
                                sid, "breaker", {"target": "hud", "state": "reset"},
                                principal_id=owner_aid, session=wo_sess, now_ns=now_ns,
                            )
                            if r.get("ok"):
                                eng_e["last_action"] = "breaker:hud"
                                eng_e["last_tick"] = tick
                                did_eng = True
                                mutated = True

                    # Priority 5: Underway Field Patch for non-destroyed subsystems (< 0.74)
                    if not did_eng and float(eng.battery_j) >= FIELD_PATCH_BATTERY_J + 1_000_000.0:
                        best_sub = None
                        best_h = FIELD_PATCH_CAP - 0.01
                        for sk, sn in actor.subsystems.nodes.items():
                            if sn.status != "DESTROYED" and 0.0 < float(sn.health) < best_h:
                                best_h = float(sn.health)
                                best_sub = sk
                        if best_sub is not None:
                            r = self.handle_engineering_action(
                                sid, "field_patch", {"target": best_sub},
                                principal_id=owner_aid, session=wo_sess, now_ns=now_ns,
                            )
                            if r.get("ok"):
                                eng_e["last_action"] = f"patch:{best_sub}"
                                eng_e["last_tick"] = tick
                                mutated = True

            # --- 2. Ops Watch-Officer (Strict A21 FoW & D04 PvP Consent) ---
            ops_e = roster["ops"]
            if ops_e.get("enabled"):
                if actor.pilot.seats.get("ops") is not None:
                    ops_e["active"] = False
                    ops_e["last_action"] = "yielded_to_human"
                elif node.fidelity == "DOCKED":
                    ops_e["active"] = True
                else:
                    ops_e["active"] = True
                    doc = str(ops_e.get("doctrine", "CONSERVATIVE")).upper()
                    eng = node.engineering
                    did_ops = False

                    # Detect incoming active salvos targeting this ship within 25 km
                    nearest_salvo_m = float("inf")
                    for slv in self.salvos:
                        if slv.get("active") and slv.get("target_id") == sid and slv.get("primary_body_id") == node.primary_body_id:
                            d_s = norm(sub(tuple(float(c) for c in slv["position_m"]), node.position_m))
                            if d_s < nearest_salvo_m:
                                nearest_salvo_m = d_s

                    # Priority 1: Incoming Torpedo Defense (PDC INTERCEPT + Chaff + EW Jammer)
                    if nearest_salvo_m <= 25_000.0:
                        if str(actor.pdc.mode).upper() not in ("INTERCEPT", "BOTH"):
                            r = self.set_pdc_mode(sid, mode="INTERCEPT", principal_id=owner_aid, session=wo_sess)
                            if r.get("ok"):
                                ops_e["last_action"] = "pdc:intercept"
                                ops_e["last_tick"] = tick
                                did_ops = True
                                mutated = True
                        if (
                            not did_ops
                            and nearest_salvo_m <= 6_500.0
                            and int(actor.systems.cm_ammo) > 0
                            and (int(now_ns) - int(self._watch_last_cm_ns.get(sid, 0))) >= 4 * NS_PER_SECOND
                        ):
                            r = self.launch_countermeasure(sid, principal_id=owner_aid, session=wo_sess, now_ns=now_ns)
                            if r.get("ok"):
                                self._watch_last_cm_ns[sid] = int(now_ns)
                                ops_e["last_action"] = "chaff:defend"
                                ops_e["last_tick"] = tick
                                did_ops = True
                                mutated = True
                        if (
                            not did_ops
                            and nearest_salvo_m <= 12_000.0
                            and doc != "STEALTH"
                            and sid not in self.jammer_ships
                            and float(eng.battery_j) >= 3_000_000.0
                        ):
                            r = self.handle_ops_action(
                                sid, "set_jammer", {"enabled": True},
                                principal_id=owner_aid, session=wo_sess, now_ns=now_ns,
                            )
                            if r.get("ok"):
                                ops_e["last_action"] = "jam:on"
                                ops_e["last_tick"] = tick
                                did_ops = True
                                mutated = True
                    elif sid in self.jammer_ships and (doc != "AGGRESSIVE" or float(eng.battery_j) < 1_500_000.0):
                        r = self.handle_ops_action(
                            sid, "set_jammer", {"enabled": False},
                            principal_id=owner_aid, session=wo_sess, now_ns=now_ns,
                        )
                        if r.get("ok"):
                            ops_e["last_action"] = "jam:off"
                            ops_e["last_tick"] = tick
                            did_ops = True
                            mutated = True

                    # Priority 2: AGGRESSIVE Doctrine Return/Engagement Fire (ONLY on A21-detected hostiles!)
                    if (
                        not did_ops
                        and doc == "AGGRESSIVE"
                        and (str(actor.alert_condition).upper() == "RED" or int(self.weapons_hot_until_ns.get(sid, 0)) > int(now_ns))
                        and (int(now_ns) - int(self._watch_last_fire_ns.get(sid, 0))) >= 3 * NS_PER_SECOND
                    ):
                        best_tid = None
                        best_dist = 25_000.0
                        for cand_id, cand_n in self.scheduler.nodes.items():
                            if cand_id == sid or cand_n.fidelity in ("DESTROYED", "DOCKED") or cand_n.primary_body_id != node.primary_body_id:
                                continue
                            if not self.is_hostile_pair(sid, cand_id):
                                continue
                            if not self.is_pvp_permitted(sid, cand_id)[0]:
                                continue
                            det, _ = self.is_sensor_detected_by(sid, cand_id, now_ns)
                            if not det:
                                continue
                            d_c = norm(sub(cand_n.position_m, node.position_m))
                            if d_c < best_dist:
                                best_dist = d_c
                                best_tid = cand_id
                        if best_tid is not None:
                            r_rail = self.fire_railgun(
                                sid,
                                principal_id=owner_aid,
                                session=wo_sess,
                                target_id=best_tid,
                                now_ns=now_ns,
                                allow_off_boresight=False,
                            )
                            if r_rail.get("ok"):
                                self._watch_last_fire_ns[sid] = int(now_ns)
                                ops_e["last_action"] = f"rail:{best_tid}"
                                ops_e["last_tick"] = tick
                                mutated = True
                            elif r_rail.get("reason") == "off_boresight" and int(actor.systems.torpedo_ammo) > 0:
                                r_torp = self.launch_ordnance(
                                    sid,
                                    principal_id=owner_aid,
                                    session=wo_sess,
                                    target_id=best_tid,
                                    ordnance_kind="torpedo",
                                    now_ns=now_ns,
                                )
                                if r_torp.get("ok"):
                                    self._watch_last_fire_ns[sid] = int(now_ns)
                                    ops_e["last_action"] = f"torp:{best_tid}"
                                    ops_e["last_tick"] = tick
                                    mutated = True

            if mutated:
                rec.revision += 1
                self.runtime.revision += 1

    def _step_engineering_dc(self, dt_s: float, now_ns: int) -> None:
        """Advance live 6-deck damage control, compartment O2 leaks & 1.2 MW EW jammer draw (O(active))."""
        for sid in list(self.active_dc_ships):
            node = self.scheduler.nodes.get(sid)
            rec = self.runtime.registry.get(sid)
            if node is None or rec is None or node.fidelity == "DESTROYED" or not isinstance(rec.actor, ShipActor):
                self.active_dc_ships.discard(sid)
                continue
            actor: ShipActor = rec.actor
            actor.compartments.step(dt_s, subsystems=actor.subsystems, systems=actor.systems)
            eng = node.engineering
            breach_total = sum(float(c.breach_rate) for c in actor.compartments.compartments.values())
            fire_total = sum(float(c.fire_level) for c in actor.compartments.compartments.values())
            leak_total = sum(float(c.coolant_leak) for c in actor.compartments.compartments.values())
            eng.o2_leak_kg_s = min(0.008, breach_total * 0.004) if breach_total > 1e-4 else 0.0
            if fire_total > 0.01 or leak_total > 0.01:
                heat_w = fire_total * 120_000.0 + leak_total * 80_000.0
                eng.temp_k = float(eng.temp_k) + (heat_w * dt_s) / max(1.0, float(eng.heat_capacity_j_k))
            # Prune ship once all decks are nominal and idle
            still_active = any(
                c.fire_level > 1e-4
                or c.breach_rate > 1e-4
                or c.coolant_leak > 1e-4
                or c.vent_open
                or c.pressurizing
                or c.dc_team
                or c.pressure_kpa < 101.2
                for c in actor.compartments.compartments.values()
            )
            if not still_active:
                self.active_dc_ships.discard(sid)

        for sid in list(self.jammer_ships):
            node = self.scheduler.nodes.get(sid)
            rec = self.runtime.registry.get(sid)
            if node is None or rec is None or node.fidelity in ("DESTROYED", "DOCKED") or not isinstance(rec.actor, ShipActor):
                self.jammer_ships.discard(sid)
                if rec is not None and isinstance(rec.actor, ShipActor):
                    rec.actor.systems.jammer_enabled = False
                continue
            eng = node.engineering
            draw_j = JAMMER_POWER_W * dt_s
            eng.battery_j = max(0.0, float(eng.battery_j) - draw_j)
            eng.temp_k = float(eng.temp_k) + (JAMMER_WASTE_HEAT_W * dt_s) / max(1.0, float(eng.heat_capacity_j_k))
            if eng.battery_j <= 1e-3:
                self.jammer_ships.discard(sid)
                rec.actor.systems.jammer_enabled = False
                self.runtime._record_event(
                    kind="pu_jammer_depleted",
                    priority=15,
                    entity_id=sid,
                    payload={"reason": "battery_depleted"},
                )

    def advance_wreck_to(self, rec: Any, now_ns: int) -> None:
        """Coast a live wreck to the current clock, including between accelerated rendezvous steps."""
        if rec.kind != "WRECK" or rec.manifest.get("delivered") or rec.lifecycle == "RETIRED":
            return
        dt_s = (int(now_ns) - rec.epoch_ns) / NS_PER_SECOND
        body_id = str(rec.manifest.get("primary_body_id") or rec.frame_id.replace("BCI:", ""))
        if dt_s <= 0.0 or body_id not in self.catalogue.bodies:
            return
        pos = tuple(float(c) for c in rec.manifest.get("position_m", [0.0, 0.0, 0.0]))
        vel = tuple(float(c) for c in rec.manifest.get("velocity_mps", [0.0, 0.0, 0.0]))
        acc = multi_body_accel_bci(pos, body_id, int(now_ns), self.catalogue)
        vel_n = add(vel, scale(acc, dt_s))
        rec.manifest["position_m"] = list(add(pos, scale(vel_n, dt_s)))
        rec.manifest["velocity_mps"] = list(vel_n)
        rec.manifest["epoch_ns"] = int(now_ns)
        rec.epoch_ns = int(now_ns)

    def _step_hostile_ai(self, dt_s: float, now_ns: int) -> None:
        """Let hostile NPC ships (e.g. CS-04 pirate_ambush) engage nearby targets using identical physics rules."""
        for sid, node in list(self.scheduler.nodes.items()):
            if node.fidelity in ("DESTROYED", "DOCKED"):
                continue
            rec = self.runtime.registry.get(sid)
            if rec is None or not bool(getattr(rec, "is_npc", False)) or not isinstance(rec.actor, ShipActor):
                continue
            if not node.hostile_to and "syndicate" not in str(rec.faction).lower() and "pirate" not in str(rec.faction).lower():
                continue
            # Find nearest live unoccluded hostile target within PIRATE_ENGAGE_RANGE_M
            best_tid: str | None = None
            best_d = PIRATE_ENGAGE_RANGE_M + 1.0
            body = self.catalogue.bodies.get(node.primary_body_id)
            for cand_id, cand_n in self.scheduler.nodes.items():
                if cand_id == sid or cand_n.fidelity in ("DESTROYED", "DOCKED") or cand_n.primary_body_id != node.primary_body_id:
                    continue
                if not self.is_hostile_pair(sid, cand_id):
                    continue
                d_m = norm(sub(cand_n.position_m, node.position_m))
                if d_m > PIRATE_ENGAGE_RANGE_M or d_m >= best_d:
                    continue
                if body is not None and _segment_occluded_by_sphere(
                    node.position_m, cand_n.position_m, ZERO, float(body.radius_m) * 1.005
                ):
                    continue
                best_d = d_m
                best_tid = cand_id
            if best_tid is None:
                continue
            if self.on_hostile_proximity is not None:
                cand_rec = self.runtime.registry.get(best_tid)
                if cand_rec is not None and not bool(getattr(cand_rec, "is_npc", False)):
                    self.on_hostile_proximity(str(sid), str(best_tid), int(now_ns))
            tgt_n = self.scheduler.nodes[best_tid]
            actor = rec.actor
            # Slew nose toward ballistic lead smoothly within realistic angular rate (0.85 rad/s)
            muzzle = max(1000.0, float(getattr(actor.systems, "railgun_muzzle_mps", RAILGUN_SLUG_SPEED_MPS)))
            lead = ballistic_lead_position(node.position_m, node.velocity_mps, tgt_n.position_m, tgt_n.velocity_mps, muzzle)
            aim_dir = normalize(sub(lead, node.position_m), fallback=(1.0, 0.0, 0.0))
            node.q_wxyz = _slew_q_towards(node.q_wxyz, aim_dir, 0.85 * dt_s)
            actor.motion.q = node.q_wxyz
            err_deg = math.degrees(angle_between_vectors(rotate(node.q_wxyz, (1.0, 0.0, 0.0)), aim_dir))
            last_f = int(self.last_ai_fire_ns.get(sid, 0))
            if (int(now_ns) - last_f) >= int(2.5 * NS_PER_SECOND):
                if err_deg <= max(3.5, float(getattr(actor.systems, "weapon_gimbal_deg", 0.0))) and int(actor.systems.railgun_ammo) > 0:
                    res = self.fire_railgun(
                        sid, principal_id="npc_director", session="npc_ai",
                        target_id=best_tid, now_ns=now_ns, auth=None, allow_off_boresight=False,
                    )
                    if res.get("ok"):
                        self.last_ai_fire_ns[sid] = int(now_ns)
                elif best_d >= 1200.0 and int(actor.systems.torpedo_ammo) > 0 and err_deg <= 20.0:
                    res = self.launch_ordnance(
                        sid, principal_id="npc_director", session="npc_ai",
                        target_id=best_tid, ordnance_kind="torpedo", now_ns=now_ns, auth=None,
                    )
                    if res.get("ok"):
                        self.last_ai_fire_ns[sid] = int(now_ns)

    def _step_pdcs(self, dt_s: float, now_ns: int) -> None:
        """Step rotary 40mm PDC interception & close-range strafe respecting real hull turret blind arcs."""
        tick = int(self.runtime.clock.tick_index)
        for sid, node in list(self.scheduler.nodes.items()):
            if node.fidelity in ("DESTROYED", "DOCKED"):
                continue
            rec = self.runtime.registry.get(sid)
            if rec is None or not isinstance(rec.actor, ShipActor):
                continue
            actor = rec.actor
            pdc = actor.pdc
            sys_obj = actor.systems
            # Recharge weapons/PDC capacitor from surplus reactor power (real physics energy budget!)
            cap_max = float(getattr(sys_obj, "pd_capacitor_max_mj", 12.0))
            surplus_mw = max(0.0, (float(node.engineering.reactor_power_w) - float(node.engineering.hotel_load_w)) / 1_000_000.0)
            recharge_mj = min(cap_max - float(sys_obj.pd_capacitor_mj), max(0.25, surplus_mw * CAPACITOR_RECHARGE_MW_FRAC) * dt_s)
            if recharge_mj > 0.0:
                sys_obj.pd_capacitor_mj = clamp(float(sys_obj.pd_capacitor_mj) + recharge_mj, 0.0, cap_max)

            # Tick cooldowns
            if actor.policy.engage_cooldown_ticks > 0:
                actor.policy.engage_cooldown_ticks = max(0, actor.policy.engage_cooldown_ticks - max(1, int(round(dt_s * 60.0))))
            if actor.policy.torpedo_cooldown_ticks > 0:
                actor.policy.torpedo_cooldown_ticks = max(0, actor.policy.torpedo_cooldown_ticks - max(1, int(round(dt_s * 60.0))))
            if actor.policy.ordnance_cooldown_ticks > 0:
                actor.policy.ordnance_cooldown_ticks = max(0, actor.policy.ordnance_cooldown_ticks - max(1, int(round(dt_s * 60.0))))

            if not pdc.turrets or pdc.mode == "HOLD" or actor.subsystems.node("pd_turret").status == "DESTROYED":
                continue
            if int(sys_obj.pd_ammo) < 2 or float(sys_obj.pd_capacitor_mj) < 1.2:
                continue

            max_step_rad = math.radians(max(60.0, float(pdc.slew_rate_deg_s))) * dt_s
            pdc.blind_arc_active = False

            # 1. Intercept incoming active salvos within intercept_range_m
            if pdc.mode in ("INTERCEPT", "BOTH"):
                incoming = [
                    slv for slv in self.salvos
                    if slv.get("active")
                    and slv.get("primary_body_id") == node.primary_body_id
                    and slv.get("target_id") == sid
                    and slv.get("owner_ship") != sid
                ]
                for slv in incoming:
                    s_pos = tuple(float(c) for c in slv["position_m"])
                    s_vel = tuple(float(c) for c in slv["velocity_mps"])
                    rng = norm(sub(s_pos, node.position_m))
                    if rng > float(pdc.intercept_range_m):
                        continue
                    lead = ballistic_lead_position(node.position_m, node.velocity_mps, s_pos, s_vel, float(pdc.tracer_speed_mps))
                    des_body = normalize(rotate_inv(node.q_wxyz, sub(lead, node.position_m)), fallback=(1.0, 0.0, 0.0))
                    any_arc = False
                    for t_idx, turret in enumerate(pdc.turrets):
                        if turret.cooldown_ticks > 0:
                            turret.cooldown_ticks = max(0, turret.cooldown_ticks - 1)
                        if dot(des_body, turret.normal_body) < float(pdc.arc_cos_limit):
                            turret.last_status = "BLIND_ARC"
                            continue
                        any_arc = True
                        new_aim, rem_deg = _rotate_toward(turret.aim_body, des_body, max_step_rad)
                        turret.aim_body = new_aim
                        turret.last_target_id = str(slv["id"])
                        if rem_deg <= float(pdc.fire_cone_deg) and turret.cooldown_ticks == 0 and int(sys_obj.pd_ammo) >= 2 and float(sys_obj.pd_capacitor_mj) >= 1.2:
                            sys_obj.pd_ammo = max(0, int(sys_obj.pd_ammo) - 2)
                            sys_obj.pd_capacitor_mj = max(0.0, float(sys_obj.pd_capacitor_mj) - 1.2)
                            turret.cooldown_ticks = 12
                            turret.last_status = "FIRING"
                            actor.policy.shots_fired += 1
                            p_hit = clamp(0.65 - 0.25 * (rng / max(1.0, float(pdc.intercept_range_m))), 0.25, 0.72)
                            pdc.last_intercept_prob = round(p_hit, 3)
                            roll = _pdc_hit_roll(int(rec.rng_seed), tick, actor.policy.shots_fired + t_idx, str(slv["id"]))
                            self._mark_weapons_hot(sid, now_ns, reason="pdc_intercept")
                            self._emit_fx(sid, "pd_intercept", now_ns)
                            self.tracer_seq += 1
                            aim_w = normalize(rotate(node.q_wxyz, turret.aim_body), fallback=(1.0, 0.0, 0.0))
                            self.recent_tracers.append({
                                "id": f"pu_pdc_{self.tracer_seq}",
                                "primary_body_id": node.primary_body_id,
                                "position_m": [float(c) for c in add(node.position_m, scale(aim_w, min(rng * 0.5, 180.0)))],
                                "dir_world": [float(c) for c in aim_w],
                                "ttl_s": 0.25,
                            })
                            if roll < p_hit:
                                slv["pdc_hp"] = int(slv.get("pdc_hp", 1)) - 1
                                if slv["pdc_hp"] <= 0:
                                    slv["active"] = False
                                    actor.policy.intercepts += 1
                                    self.runtime._record_event(
                                        kind="pu_pdc_intercept",
                                        priority=10,
                                        entity_id=sid,
                                        payload={"salvo_id": slv["id"], "turret": turret.mount_id, "range_m": round(rng, 1)},
                                    )
                                    break
                    if not any_arc:
                        pdc.blind_arc_active = True

            # 2. Close-range PDC strafe against hostile ships within strafe_range_m
            if pdc.mode in ("STRAFE", "BOTH"):
                body = self.catalogue.bodies.get(node.primary_body_id)
                for other_sid, other_n in self.scheduler.nodes.items():
                    if other_sid == sid or other_n.fidelity in ("DESTROYED", "DOCKED") or other_n.primary_body_id != node.primary_body_id:
                        continue
                    if not self.is_hostile_pair(sid, other_sid):
                        continue
                    rng = norm(sub(other_n.position_m, node.position_m))
                    if rng > float(pdc.strafe_range_m):
                        continue
                    if body is not None and _segment_occluded_by_sphere(node.position_m, other_n.position_m, ZERO, float(body.radius_m) * 1.005):
                        continue
                    des_body = normalize(rotate_inv(node.q_wxyz, sub(other_n.position_m, node.position_m)), fallback=(1.0, 0.0, 0.0))
                    for turret in pdc.turrets:
                        if dot(des_body, turret.normal_body) < float(pdc.arc_cos_limit):
                            continue
                        new_aim, rem_deg = _rotate_toward(turret.aim_body, des_body, max_step_rad)
                        turret.aim_body = new_aim
                        if rem_deg <= float(pdc.fire_cone_deg) and turret.cooldown_ticks == 0 and int(sys_obj.pd_ammo) >= 2 and float(sys_obj.pd_capacitor_mj) >= 1.2:
                            sys_obj.pd_ammo = max(0, int(sys_obj.pd_ammo) - 2)
                            sys_obj.pd_capacitor_mj = max(0.0, float(sys_obj.pd_capacitor_mj) - 1.2)
                            turret.cooldown_ticks = 12
                            turret.last_status = "STRAFE"
                            self._mark_weapons_hot(sid, now_ns, reason="pdc_strafe")
                            self._emit_fx(sid, "pd_intercept", now_ns)
                            self.tracer_seq += 1
                            aim_w = normalize(rotate(node.q_wxyz, turret.aim_body), fallback=(1.0, 0.0, 0.0))
                            self.recent_tracers.append({
                                "id": f"pu_pdc_{self.tracer_seq}",
                                "primary_body_id": node.primary_body_id,
                                "position_m": [float(c) for c in add(node.position_m, scale(aim_w, min(rng * 0.45, 180.0)))],
                                "dir_world": [float(c) for c in aim_w],
                                "ttl_s": 0.25,
                            })
                            self.apply_combat_hit(
                                other_sid,
                                damage=float(pdc.strafe_damage),
                                attacker_id=sid,
                                weapon_label="40mm PDC strafe",
                                now_ns=now_ns,
                            )
                            break

    def advance_step(self, dt_s: float, now_ns: int) -> None:
        """Advance all live PU projectiles, salvos, countermeasures, PDCs, hostile AI & wrecks by `dt_s`."""
        if dt_s <= 0.0:
            return
        # Prune expired transient FX & PDC tracers cheaply
        if self.recent_fx:
            self.recent_fx = [fx for fx in self.recent_fx if int(fx.get("expires_ns", 0)) > int(now_ns)]
        if self.recent_tracers:
            for tr in self.recent_tracers:
                tr["ttl_s"] = float(tr.get("ttl_s", 0.0)) - dt_s
            self.recent_tracers = [tr for tr in self.recent_tracers if float(tr.get("ttl_s", 0.0)) > 0.0]
        # Always coast any existing wrecks & co-orbital CIC pins cleanly
        for rec in self.runtime.registry._records.values():
            if rec.kind == "WRECK":
                self.advance_wreck_to(rec, now_ns)
        if self.cic_pins:
            self._step_cic_pins(dt_s, now_ns)

        # Step hostile NPC AI & ship PDC/capacitor/cooldowns
        has_hostiles = any(
            n.fidelity not in ("DESTROYED", "DOCKED")
            and (bool(n.hostile_to) or "syndicate" in str(n.faction).lower() or "pirate" in str(n.faction).lower())
            for n in self.scheduler.nodes.values()
        )
        if not has_hostiles and not self.has_active_combat_work(now_ns):
            # Still recharge capacitor/cooldowns lightly only when non-full
            for sid, node in self.scheduler.nodes.items():
                if node.fidelity == "DESTROYED":
                    continue
                rec = self.runtime.registry.get(sid)
                if rec is None or not isinstance(rec.actor, ShipActor):
                    continue
                a = rec.actor
                if a.policy.engage_cooldown_ticks > 0 or a.policy.torpedo_cooldown_ticks > 0 or a.policy.ordnance_cooldown_ticks > 0 or a.systems.pd_capacitor_mj < a.systems.pd_capacitor_max_mj - 1e-4:
                    break
            else:
                return

        if has_hostiles:
            self._step_hostile_ai(dt_s, now_ns)
        if self.active_dc_ships or self.jammer_ships:
            self._step_engineering_dc(dt_s, now_ns)
        if self.watch_officer_ships:
            self._step_watch_officers(now_ns)
        if self.probes:
            self._step_probes(dt_s, now_ns)
        if self.c2_orders:
            self._step_c2_orders(dt_s, now_ns)
        if self.tethers:
            self._step_tethers(dt_s, now_ns)
        self._step_pdcs(dt_s, now_ns)

        # 1. Step Countermeasures
        for cm in self.countermeasures:
            if not cm.get("active"):
                continue
            cm["ttl_s"] = float(cm["ttl_s"]) - dt_s
            if cm["ttl_s"] <= 0.0:
                cm["active"] = False
                continue
            pos = tuple(float(c) for c in cm["position_m"])
            vel = tuple(float(c) for c in cm["velocity_mps"])
            cm["position_m"] = [float(c) for c in add(pos, scale(vel, dt_s))]
        self.countermeasures = [c for c in self.countermeasures if c.get("active")]

        # 2. Step Ballistic Railgun Projectiles with swept segment-sphere hit detection & planetoid occlusion
        for proj in self.projectiles:
            if not proj.get("active"):
                continue
            proj["ttl_s"] = float(proj["ttl_s"]) - dt_s
            if proj["ttl_s"] <= 0.0:
                proj["active"] = False
                continue
            p0 = tuple(float(c) for c in proj["position_m"])
            vel = tuple(float(c) for c in proj["velocity_mps"])
            body_id = str(proj["primary_body_id"])
            acc = multi_body_accel_bci(p0, body_id, int(now_ns), self.catalogue)
            vel1 = add(vel, scale(acc, dt_s))
            p1 = add(p0, scale(vel1, dt_s))
            body = self.catalogue.bodies.get(body_id)
            if body is not None and _segment_occluded_by_sphere(p0, p1, ZERO, float(body.radius_m)):
                proj["active"] = False
                continue
            # Check swept hit against all live ships on same primary body
            hit_sid: str | None = None
            hit_t = 2.0
            for cand_id, cand_n in self.scheduler.nodes.items():
                if cand_id == proj["owner_ship"] or cand_n.fidelity in ("DESTROYED", "DOCKED") or cand_n.primary_body_id != body_id:
                    continue
                if not self.is_pvp_permitted(str(proj["owner_ship"]), cand_id)[0]:
                    continue
                d_min, frac = _segment_point_distance(p0, p1, cand_n.position_m)
                hit_r = max(18.0, float(cand_n.collision_radius_m))
                if d_min <= hit_r and frac < hit_t:
                    hit_t = frac
                    hit_sid = cand_id
            if hit_sid is not None:
                proj["active"] = False
                self.apply_combat_hit(
                    hit_sid,
                    damage=float(proj["damage"]),
                    attacker_id=str(proj["owner_ship"]),
                    weapon_label="Railgun slug",
                    now_ns=now_ns,
                    preferred_subsystem=proj.get("target_subsystem"),
                )
                continue
            proj["position_m"] = [float(c) for c in p1]
            proj["velocity_mps"] = [float(c) for c in vel1]
        self.projectiles = [p for p in self.projectiles if p.get("active")]

        # 3. Step Guided Torpedoes / Missiles / Rockets (with CM spoofing & proportional guidance)
        for slv in self.salvos:
            if not slv.get("active"):
                continue
            slv["ttl_s"] = float(slv["ttl_s"]) - dt_s
            if slv["ttl_s"] <= 0.0:
                slv["active"] = False
                continue
            slv["arm_s"] = max(0.0, float(slv.get("arm_s", 0.0)) - dt_s)
            p0 = tuple(float(c) for c in slv["position_m"])
            vel = tuple(float(c) for c in slv["velocity_mps"])
            body_id = str(slv["primary_body_id"])
            acc = multi_body_accel_bci(p0, body_id, int(now_ns), self.catalogue)
            tid = slv.get("target_id")
            if slv.get("guided") and tid and tid in self.scheduler.nodes:
                tgt_n = self.scheduler.nodes[tid]
                if tgt_n.fidelity == "DESTROYED" or tgt_n.primary_body_id != body_id:
                    slv["guided"] = False
                else:
                    # Check countermeasure decoys near target/salvo (active EW jammer expands decoy spoof & degrades guidance!)
                    tgt_jammed = str(tid) in self.jammer_ships
                    spoof_r = float(slv.get("cm_spoof_radius_m", 240.0)) * (1.65 if tgt_jammed else 1.0)
                    decoy_pos = None
                    for cm in self.countermeasures:
                        if cm.get("active") and cm.get("primary_body_id") == body_id:
                            cm_p = tuple(float(c) for c in cm["position_m"])
                            if norm(sub(cm_p, p0)) <= spoof_r and norm(sub(cm_p, tgt_n.position_m)) <= spoof_r * 1.5:
                                decoy_pos = cm_p
                                break
                    aim_pt = decoy_pos if decoy_pos is not None else tgt_n.position_m
                    aim_v = ZERO if decoy_pos is not None else tgt_n.velocity_mps
                    r_vec = sub(aim_pt, p0)
                    r_mag = norm(r_vec)
                    v_des = add(aim_v, scale(normalize(r_vec, fallback=(1.0, 0.0, 0.0)), min(float(slv.get("max_closing", 800.0)), max(80.0, r_mag * 0.85))))
                    dv_req = sub(v_des, vel)
                    eff_max_a = float(slv.get("max_accel", 80.0)) * (0.55 if tgt_jammed else 1.0)
                    a_cmd = scale(normalize(dv_req, fallback=ZERO), min(eff_max_a, norm(dv_req) / max(dt_s, 0.1)))
                    acc = add(acc, a_cmd)
            vel1 = add(vel, scale(acc, dt_s))
            p1 = add(p0, scale(vel1, dt_s))
            body = self.catalogue.bodies.get(body_id)
            if body is not None and _segment_occluded_by_sphere(p0, p1, ZERO, float(body.radius_m)):
                slv["active"] = False
                continue
            if float(slv["arm_s"]) <= 0.0:
                hit_sid = None
                for cand_id, cand_n in self.scheduler.nodes.items():
                    if cand_id == slv["owner_ship"] or cand_n.fidelity in ("DESTROYED", "DOCKED") or cand_n.primary_body_id != body_id:
                        continue
                    if not self.is_pvp_permitted(str(slv["owner_ship"]), cand_id)[0]:
                        continue
                    d_min, _ = _segment_point_distance(p0, p1, cand_n.position_m)
                    if d_min <= max(24.0, float(cand_n.collision_radius_m) + 6.0):
                        hit_sid = cand_id
                        break
                if hit_sid is not None:
                    slv["active"] = False
                    self.apply_combat_hit(
                        hit_sid,
                        damage=float(slv["damage"]),
                        attacker_id=str(slv["owner_ship"]),
                        weapon_label=f"Guided {slv['kind']}",
                        now_ns=now_ns,
                        preferred_subsystem=slv.get("target_subsystem"),
                    )
                    continue
            slv["position_m"] = [float(c) for c in p1]
            slv["velocity_mps"] = [float(c) for c in vel1]
        self.salvos = [s for s in self.salvos if s.get("active")]

        # Prune expired timestamps
        self.weapons_hot_until_ns = {k: v for k, v in self.weapons_hot_until_ns.items() if v > now_ns}
        self.sensor_ping_until_ns = {k: v for k, v in self.sensor_ping_until_ns.items() if v > now_ns}
        self.sensor_ping_cooldown_until_ns = {k: v for k, v in self.sensor_ping_cooldown_until_ns.items() if v > now_ns}

    def export_state(self) -> dict[str, Any]:
        ship_dc_state: dict[str, Any] = {}
        for rec in self.runtime.registry.records(kind="SHIP"):
            if not isinstance(rec.actor, ShipActor):
                continue
            a: ShipActor = rec.actor
            non_def_sub = any(float(sn.health) < 0.999 or sn.status != "NOMINAL" for sn in a.subsystems.nodes.values())
            non_def_comp = any(
                c.pressure_kpa < 101.2 or c.fire_level > 1e-4 or c.breach_rate > 1e-4 or c.coolant_leak > 1e-4 or c.hatch_sealed or c.vent_open or c.dc_team
                for c in a.compartments.compartments.values()
            )
            non_def_j = int(a.systems.juice_doses) != int(a.systems.juice_doses_cap)
            non_def_tgt = bool(a.target_subsystem)
            non_def_hud = not bool(getattr(a.systems, "hud_bus_online", True))
            non_def_cmd = (
                str(getattr(a, "alert_condition", "GREEN")).upper() != "GREEN"
                or bool(getattr(a, "dc_priority_deck", None))
                or str(getattr(a, "iff_mode", "COALITION")).upper() != "COALITION"
            )
            non_def_ammo = (
                int(getattr(a.systems, "railgun_ammo", 0)) != int(getattr(a.systems, "railgun_ammo_cap", 0))
                or int(getattr(a.systems, "torpedo_ammo", 0)) != int(getattr(a.systems, "torpedo_ammo_cap", 0))
                or int(getattr(a.systems, "ordnance_ammo", 0)) != int(getattr(a.systems, "ordnance_ammo_cap", 0))
                or int(getattr(a.systems, "cm_ammo", 0)) != int(getattr(a.systems, "cm_ammo_cap", 0))
                or int(getattr(a.systems, "pd_ammo", 0)) != int(getattr(a.systems, "pd_ammo_cap", 0))
                or int(getattr(a.systems, "probe_ammo", 0)) != int(getattr(a.systems, "probe_ammo_cap", 0))
            )
            if non_def_sub or non_def_comp or non_def_j or non_def_tgt or non_def_hud or non_def_cmd or non_def_ammo or rec.entity_id in self.jammer_ships:
                ship_dc_state[rec.entity_id] = {
                    "subsystems": {k: {"health": float(sn.health), "status": str(sn.status)} for k, sn in a.subsystems.nodes.items()},
                    "compartments": a.compartments.export_state(),
                    "juice_doses": int(a.systems.juice_doses),
                    "target_subsystem": a.target_subsystem,
                    "jammer_enabled": rec.entity_id in self.jammer_ships,
                    "hud_bus_online": bool(getattr(a.systems, "hud_bus_online", True)),
                    "alert_condition": str(getattr(a, "alert_condition", "GREEN")).upper(),
                    "dc_priority_deck": getattr(a, "dc_priority_deck", None),
                    "iff_mode": str(getattr(a, "iff_mode", "COALITION")).upper(),
                    "ammo": {
                        "railgun_ammo": int(getattr(a.systems, "railgun_ammo", 0)),
                        "torpedo_ammo": int(getattr(a.systems, "torpedo_ammo", 0)),
                        "ordnance_ammo": int(getattr(a.systems, "ordnance_ammo", 0)),
                        "cm_ammo": int(getattr(a.systems, "cm_ammo", 0)),
                        "pd_ammo": int(getattr(a.systems, "pd_ammo", 0)),
                        "probe_ammo": int(getattr(a.systems, "probe_ammo", 0)),
                    },
                }
        return {
            "proj_seq": int(self.proj_seq),
            "salvo_seq": int(self.salvo_seq),
            "cm_seq": int(self.cm_seq),
            "probe_seq": int(self.probe_seq),
            "projectiles": deepcopy(self.projectiles),
            "salvos": deepcopy(self.salvos),
            "countermeasures": deepcopy(self.countermeasures),
            "probes": deepcopy(self.probes),
            "weapons_hot_until_ns": {str(k): int(v) for k, v in self.weapons_hot_until_ns.items()},
            "sensor_ping_until_ns": {str(k): int(v) for k, v in self.sensor_ping_until_ns.items()},
            "sensor_ping_cooldown_until_ns": {str(k): int(v) for k, v in self.sensor_ping_cooldown_until_ns.items()},
            "last_ai_fire_ns": {str(k): int(v) for k, v in self.last_ai_fire_ns.items()},
            "jammer_ships": sorted(self.jammer_ships),
            "active_dc_ships": sorted(self.active_dc_ships),
            "ship_dc_state": ship_dc_state,
            "chat_seq": int(self.chat_seq),
            "ship_chat": {str(k): deepcopy(v[-MAX_SHIP_CHAT_MESSAGES:]) for k, v in self.ship_chat.items() if v},
            "watch_officers": {
                str(sid_w): deepcopy(roster)
                for sid_w, roster in self.watch_officers.items()
                if any(bool(e.get("enabled")) or str(e.get("doctrine", "CONSERVATIVE")) != "CONSERVATIVE" for e in roster.values())
            },
            "cic_pin_seq": int(self.cic_pin_seq),
            "cic_pins": {str(sid_p): deepcopy(plist[-MAX_PU_CIC_PINS_PER_SHIP:]) for sid_p, plist in self.cic_pins.items() if plist},
            "c2_seq": int(self.c2_seq),
            "c2_orders": deepcopy(self.c2_orders[-MAX_PU_C2_ORDERS:]),
            "tethers": {str(sid_t): deepcopy(td) for sid_t, td in self.tethers.items() if td.get("state") in ("ATTACHED", "SNAPPED")},
            "truce_pairs": [list(p) for p in sorted(self.truce_pairs)],
        }

    def restore_state(self, saved: dict[str, Any]) -> None:
        self.proj_seq = int(saved.get("proj_seq", 0))
        self.salvo_seq = int(saved.get("salvo_seq", 0))
        self.cm_seq = int(saved.get("cm_seq", 0))
        self.probe_seq = int(saved.get("probe_seq", 0))
        self.projectiles = [dict(p) for p in saved.get("projectiles", ()) if isinstance(p, dict) and p.get("active", True)]
        self.salvos = [dict(s) for s in saved.get("salvos", ()) if isinstance(s, dict) and s.get("active", True)]
        self.countermeasures = [dict(c) for c in saved.get("countermeasures", ()) if isinstance(c, dict) and c.get("active", True)]
        self.probes = [dict(pr) for pr in saved.get("probes", ()) if isinstance(pr, dict) and pr.get("active", True)]
        self.weapons_hot_until_ns = {str(k): int(v) for k, v in (saved.get("weapons_hot_until_ns") or {}).items()}
        self.sensor_ping_until_ns = {str(k): int(v) for k, v in (saved.get("sensor_ping_until_ns") or {}).items()}
        self.sensor_ping_cooldown_until_ns = {str(k): int(v) for k, v in (saved.get("sensor_ping_cooldown_until_ns") or {}).items()}
        self.last_ai_fire_ns = {str(k): int(v) for k, v in (saved.get("last_ai_fire_ns") or {}).items()}
        self.jammer_ships = {str(s) for s in (saved.get("jammer_ships") or ())}
        self.active_dc_ships = {str(s) for s in (saved.get("active_dc_ships") or ())}
        ship_dc = saved.get("ship_dc_state") or {}
        if isinstance(ship_dc, dict):
            for sid, sd in ship_dc.items():
                rec = self.runtime.registry.get(str(sid))
                if rec is None or not isinstance(rec.actor, ShipActor) or not isinstance(sd, dict):
                    continue
                a: ShipActor = rec.actor
                subs = sd.get("subsystems")
                if isinstance(subs, dict):
                    for k, v in subs.items():
                        if k in a.subsystems.nodes and isinstance(v, dict):
                            a.subsystems.nodes[k].health = clamp(float(v.get("health", 1.0)), 0.0, 1.0)
                            a.subsystems.nodes[k].status = str(v.get("status", "NOMINAL"))
                comps = sd.get("compartments")
                if isinstance(comps, dict):
                    a.compartments.restore_state(comps)
                if "juice_doses" in sd:
                    a.systems.juice_doses = max(0, int(sd["juice_doses"]))
                a.target_subsystem = str(sd["target_subsystem"]) if sd.get("target_subsystem") else None
                a.systems.jammer_enabled = bool(sd.get("jammer_enabled", False))
                a.systems.hud_bus_online = bool(sd.get("hud_bus_online", True))
                ac = str(sd.get("alert_condition", "GREEN")).upper()
                a.alert_condition = ac if ac in VALID_ALERT_CONDITIONS else "GREEN"
                dcp = sd.get("dc_priority_deck")
                a.dc_priority_deck = str(dcp) if (dcp and str(dcp) in a.compartments.compartments) else None
                iff_m = str(sd.get("iff_mode", "COALITION")).upper()
                a.iff_mode = iff_m if iff_m in VALID_IFF_MODES else "COALITION"
                ammo_d = sd.get("ammo")
                if isinstance(ammo_d, dict):
                    for ak in ("railgun_ammo", "torpedo_ammo", "ordnance_ammo", "cm_ammo", "pd_ammo", "probe_ammo"):
                        if ak in ammo_d:
                            cap_ak = int(getattr(a.systems, f"{ak}_cap", int(ammo_d[ak])))
                            setattr(a.systems, ak, max(0, min(cap_ak, int(ammo_d[ak]))))
        self.chat_seq = int(saved.get("chat_seq", 0))
        raw_chat = saved.get("ship_chat") or {}
        self.ship_chat = {}
        if isinstance(raw_chat, dict):
            for sid_c, msgs in raw_chat.items():
                if isinstance(msgs, list):
                    self.ship_chat[str(sid_c)] = [dict(m) for m in msgs[-MAX_SHIP_CHAT_MESSAGES:] if isinstance(m, dict)]
        self.watch_officers = {}
        self.watch_officer_ships = set()
        raw_wo = saved.get("watch_officers") or {}
        if isinstance(raw_wo, dict):
            for sid_w, r_raw in raw_wo.items():
                if not isinstance(r_raw, dict):
                    continue
                roster = self._ensure_watch_roster(str(sid_w))
                for sk in VALID_WATCH_SEATS:
                    ev_w = r_raw.get(sk)
                    if isinstance(ev_w, dict):
                        doc = str(ev_w.get("doctrine", "CONSERVATIVE")).upper()
                        roster[sk] = {
                            "enabled": bool(ev_w.get("enabled", False)),
                            "doctrine": doc if doc in VALID_WATCH_DOCTRINES else "CONSERVATIVE",
                            "active": bool(ev_w.get("active", False)),
                            "last_action": str(ev_w.get("last_action", "")),
                            "last_tick": int(ev_w.get("last_tick", 0)),
                        }
                if any(bool(e.get("enabled")) for e in roster.values()):
                    self.watch_officer_ships.add(str(sid_w))
        self.cic_pin_seq = int(saved.get("cic_pin_seq", 0))
        self.cic_pins = {}
        raw_pins = saved.get("cic_pins") or {}
        if isinstance(raw_pins, dict):
            for sid_p, plist in raw_pins.items():
                if isinstance(plist, list):
                    self.cic_pins[str(sid_p)] = [dict(p) for p in plist[-MAX_PU_CIC_PINS_PER_SHIP:] if isinstance(p, dict)]
        self.c2_seq = int(saved.get("c2_seq", 0))
        raw_c2 = saved.get("c2_orders") or ()
        self.c2_orders = [dict(o) for o in raw_c2 if isinstance(o, dict)][-MAX_PU_C2_ORDERS:]
        raw_teth = saved.get("tethers") or {}
        self.tethers = {}
        if isinstance(raw_teth, dict):
            for sid_t, td in raw_teth.items():
                if isinstance(td, dict) and td.get("state") in ("ATTACHED", "SNAPPED"):
                    self.tethers[str(sid_t)] = dict(td)
        self.truce_pairs = set()
        for pair in saved.get("truce_pairs") or ():
            if isinstance(pair, (list, tuple)) and len(pair) == 2:
                a, b = str(pair[0]), str(pair[1])
                if a and b and a != b:
                    self.truce_pairs.add((a, b) if a < b else (b, a))
