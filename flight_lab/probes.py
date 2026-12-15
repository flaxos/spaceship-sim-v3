"""Sprint 87: Authoritative launchable ballistic Recon / Sensor Probes.

Finite per-hull probe rack launched on a Newtonian vector along a bearing, distant
thermal flare, or 3D point. Each active probe provides a moving forward remote
sensor bubble (~3.5 km passive, optional one-shot 5.5 km pulse) that evaluates line
of sight from its own 3D position to see behind asteroid/planetoid occlusion shadows
and resolve distant thermal flares. Hostile PDC batteries can intercept probes
inside 900 m.
"""
from __future__ import annotations

from .gravity import dominant_source, segment_occluded_by_gravity, verlet_step
from .motion import ZERO, add, clamp, norm, normalize, scale, sub

PROBE_PASSIVE_RANGE_M = 3500.0
PROBE_PULSE_RANGE_M = 5500.0
PROBE_PULSE_TICKS = 180          # 3.0 s active pulse
PROBE_POST_PULSE_TTL_TICKS = 60  # 1.0 s capacitor drain after pulse completes
PROBE_TTL_TICKS = 5400           # 90.0 s endurance
PROBE_BOOST_TICKS = 90           # 1.5 s cold-gas boost -> ~180 m/s relative delta-v
PROBE_BOOST_ACCEL_MPS2 = 120.0
PROBE_CAP_COST_MJ = 0.4
PROBE_PDC_INTERCEPT_RANGE_M = 900.0
MAX_ACTIVE_PROBES_PER_SHIP = 6


def make_probe(
    probe_id: str,
    owner_ship: str,
    faction: str,
    launch_pos: tuple[float, float, float],
    launch_vel: tuple[float, float, float],
    dir_world: tuple[float, float, float],
    tick: int,
    *,
    label: str = "",
) -> dict:
    u_dir = normalize(tuple(float(c) for c in dir_world), fallback=(1.0, 0.0, 0.0))
    # Clear own-ship hull slightly on ejection
    start_pos = add(tuple(float(c) for c in launch_pos), scale(u_dir, 32.0))
    start_vel = add(tuple(float(c) for c in launch_vel), scale(u_dir, 24.0))
    return {
        "id": str(probe_id),
        "owner_ship": str(owner_ship),
        "faction": str(faction),
        "position_m": [round(float(c), 3) for c in start_pos],
        "velocity_mps": [round(float(c), 3) for c in start_vel],
        "dir_world": [round(float(c), 5) for c in u_dir],
        "launch_tick": int(tick),
        "boost_ticks": PROBE_BOOST_TICKS,
        "ttl_ticks": PROBE_TTL_TICKS,
        "max_ttl_ticks": PROBE_TTL_TICKS,
        "pulse_ticks": 0,
        "pulse_used": False,
        "range_m": PROBE_PASSIVE_RANGE_M,
        "emission": 0.65,
        "active": True,
        "label": str(label or probe_id.upper())[:24],
    }


def trigger_probe_pulse(probe: dict) -> str | None:
    if not probe.get("active", False):
        return "probe_inactive"
    if probe.get("pulse_used", False):
        return "probe_pulse_used"
    probe["pulse_used"] = True
    probe["pulse_ticks"] = PROBE_PULSE_TICKS
    probe["range_m"] = PROBE_PULSE_RANGE_M
    probe["emission"] = 1.65
    return None


def step_probes(
    probes: list[dict],
    tick: int,
    dt: float,
    gravity_sources,
    contacts: list[dict],
    ships: dict,
    events: list[dict],
) -> None:
    """Advance active recon probes on Newtonian/orbital motion and resolve PDC intercepts."""
    if not probes:
        return

    for prb in probes:
        if not prb.get("active", True):
            continue

        pos = tuple(float(c) for c in prb["position_m"])
        vel = tuple(float(c) for c in prb["velocity_mps"])
        u_dir = tuple(float(c) for c in prb.get("dir_world", (1.0, 0.0, 0.0)))

        # 1. Cold-gas initial boost then cold ballistic coast
        boost = int(prb.get("boost_ticks", 0))
        if boost > 0:
            acc = scale(u_dir, PROBE_BOOST_ACCEL_MPS2)
            prb["boost_ticks"] = boost - 1
            base_em = 0.65
        else:
            acc = ZERO
            base_em = 0.25

        if gravity_sources:
            pos, vel = verlet_step(pos, vel, acc, gravity_sources, dt)
        else:
            vel = add(vel, scale(acc, dt))
            pos = add(pos, scale(vel, dt))

        prb["position_m"] = [round(float(c), 3) for c in pos]
        prb["velocity_mps"] = [round(float(c), 3) for c in vel]

        # 2. Pulse & battery lifecycle
        p_ticks = int(prb.get("pulse_ticks", 0))
        if p_ticks > 0:
            p_ticks -= 1
            prb["pulse_ticks"] = p_ticks
            prb["range_m"] = PROBE_PULSE_RANGE_M
            prb["emission"] = 1.65
            if p_ticks == 0:
                prb["range_m"] = PROBE_PASSIVE_RANGE_M
                prb["ttl_ticks"] = min(int(prb.get("ttl_ticks", 0)), PROBE_POST_PULSE_TTL_TICKS)
        else:
            prb["range_m"] = PROBE_PASSIVE_RANGE_M
            prb["emission"] = base_em

        prb["ttl_ticks"] = int(prb.get("ttl_ticks", 0)) - 1
        owner_ship = ships.get(prb.get("owner_ship"))

        # 3. Gravity body impact
        if gravity_sources:
            src = dominant_source(pos, gravity_sources)
            if src is not None and norm(sub(pos, src.position_m)) <= src.radius_m:
                prb["active"] = False
                if owner_ship is not None:
                    owner_ship.add_alert(tick, "INFO", "probe_lost", f"Recon probe {prb['id']} impacted {src.id}")
                    events.append(owner_ship.event(
                        tick, "probe_lost", seat="ops",
                        extra={"probe_id": prb["id"], "reason": "terrain_impact", "body_id": src.id},
                    ))
                continue

        # 4. Battery expiry
        if prb["ttl_ticks"] <= 0:
            prb["active"] = False
            if owner_ship is not None:
                owner_ship.add_alert(tick, "INFO", "probe_expired", f"Recon probe {prb['id']} battery depleted")
                events.append(owner_ship.event(
                    tick, "probe_expired", seat="ops",
                    extra={"probe_id": prb["id"]},
                ))
            continue

        # 5. Hostile NPC PDC counterplay inside 900 m (unoccluded LOS)
        intercepted = False
        for c in contacts:
            if not c.get("hostile", False):
                continue
            subs = c.get("subsystems")
            if subs is not None and subs.mission_kill():
                continue
            if subs is not None and subs.node("pd_turret").status in ("OFFLINE", "DESTROYED"):
                continue
            if int(c.get("pd_ammo", 0)) <= 0 or int(c.get("ai_pd_cooldown", 0)) > 0:
                continue
            cpos = tuple(float(x) for x in c["position_m"])
            if norm(sub(pos, cpos)) > PROBE_PDC_INTERCEPT_RANGE_M:
                continue
            if gravity_sources and segment_occluded_by_gravity(cpos, pos, gravity_sources) is not None:
                continue
            c["pd_ammo"] = max(0, int(c.get("pd_ammo", 0)) - 1)
            c["ai_pd_cooldown"] = 35
            prb["active"] = False
            intercepted = True
            if owner_ship is not None:
                owner_ship.add_alert(
                    tick, "WARNING", "probe_destroyed",
                    f"Recon probe {prb['id']} shot down by {c['id']} PDC",
                )
                events.append(owner_ship.event(
                    tick, "probe_destroyed", seat="ops",
                    extra={
                        "probe_id": prb["id"],
                        "interceptor_id": c["id"],
                        "position_m": list(prb["position_m"]),
                    },
                ))
            break
        if intercepted:
            continue

        # 6. Opposing-faction player ship PDC counterplay inside 900 m
        prb_fac = str(prb.get("faction", "alpha"))
        for other in ships.values():
            if str(other.faction) == prb_fac:
                continue
            if other.pdc.mode not in ("INTERCEPT", "BOTH"):
                continue
            if not other.pdc.operational_turrets(other.subsystems):
                continue
            if other.systems.pd_ammo < 1 or other.systems.pd_capacitor_mj < 0.4:
                continue
            if norm(sub(pos, other.motion.position)) > PROBE_PDC_INTERCEPT_RANGE_M:
                continue
            if gravity_sources and segment_occluded_by_gravity(other.motion.position, pos, gravity_sources) is not None:
                continue
            other.systems.pd_ammo -= 1
            other.systems.pd_capacitor_mj = max(0.0, other.systems.pd_capacitor_mj - 0.4)
            prb["active"] = False
            if owner_ship is not None:
                owner_ship.add_alert(
                    tick, "WARNING", "probe_destroyed",
                    f"Recon probe {prb['id']} intercepted by {other.ship_id} PDC",
                )
                events.append(owner_ship.event(
                    tick, "probe_destroyed", seat="ops",
                    extra={
                        "probe_id": prb["id"],
                        "interceptor_id": other.ship_id,
                        "position_m": list(prb["position_m"]),
                    },
                ))
            events.append(other.event(
                tick, "pd_intercept", seat="ops",
                extra={"probe_id": prb["id"], "target_kind": "probe"},
            ))
            break

    # Compact expired/destroyed probes out of the live list
    probes[:] = [p for p in probes if p.get("active", False)]


def remote_observers_for_ship(probes: list[dict], ship_id: str, faction: str) -> list[dict]:
    """Return active friendly probes usable as remote sensor nodes for this ship (strict FoW)."""
    out = []
    for p in probes:
        if not p.get("active", False):
            continue
        if p.get("owner_ship") == ship_id or p.get("faction") == faction:
            out.append({
                "id": p["id"],
                "position_m": tuple(float(c) for c in p["position_m"]),
                "range_m": float(p.get("range_m", PROBE_PASSIVE_RANGE_M)),
                "pulsing": int(p.get("pulse_ticks", 0)) > 0,
            })
    return out


def public_probes_for_ship(probes: list[dict], ship_id: str, faction: str) -> list[dict]:
    """Compact Wire v3 representation of active friendly probes (strictly faction-scoped)."""
    out = []
    for p in probes:
        if not p.get("active", False):
            continue
        if p.get("owner_ship") != ship_id and p.get("faction") != faction:
            continue
        max_ttl = max(1, int(p.get("max_ttl_ticks", PROBE_TTL_TICKS)))
        batt = int(round(clamp(float(p.get("ttl_ticks", 0)) / float(max_ttl), 0.0, 1.0) * 100.0))
        out.append({
            "id": p["id"],
            "label": p.get("label", p["id"].upper()),
            "position_m": [round(float(c), 1) for c in p["position_m"]],
            "velocity_mps": [round(float(c), 1) for c in p["velocity_mps"]],
            "range_m": round(float(p.get("range_m", PROBE_PASSIVE_RANGE_M)), 0),
            "battery_pct": batt,
            "pulsing": int(p.get("pulse_ticks", 0)) > 0,
            "pulse_used": bool(p.get("pulse_used", False)),
        })
    return out


def export_probes(probes: list[dict]) -> list[dict]:
    return [dict(p) for p in probes if p.get("active", False)]


def restore_probes(raw) -> list[dict]:
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw:
        if isinstance(item, dict) and item.get("active", True):
            out.append(dict(item))
    return out
