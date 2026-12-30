"""Opt-in watch officer brief for a single passenger voyage per ship."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from .clock import NS_PER_SECOND
from .crew_ops import PROVISION_FOOD_KG_PER_DAY, PROVISION_WATER_KG_PER_DAY

WATCH_DELAY_NS = 30 * 60 * NS_PER_SECOND
MEAL_FATIGUE_RELIEF = 0.12


@dataclass
class PassengerWatch:
    manifest_id: str
    started_ns: int
    water_kg: float
    food_kg: float
    peak_fatigue: float
    underway_ns: int | None = None
    arrived_ns: int | None = None
    offered_ns: int | None = None
    closed: bool = False
    dismissed: bool = False
    decision: str = ""
    entries: list[tuple[int, str]] = field(default_factory=list)


def _status(watch):
    if watch.dismissed:
        return "dismissed"
    if watch.closed:
        return "closed"
    return "active"


def _meal(director, sid, manifest):
    world = director.world
    roster = world.crew_ops.rosters.get(sid, ())
    resting = [member for member in roster if member.status == "RESTING" and member.fatigue >= 0.05]
    diners = manifest.pax_count + len(resting)
    water, food = round(0.75 * diners, 2), round(0.35 * diners, 2)
    souls = 1 + len(roster) + director.boarded_provisions_equivalent(sid)
    eng = world.scheduler.nodes[sid].engineering
    # Preserve a full day of normal shipboard consumption after the extra service.
    stocked = (eng.water_kg - water >= souls * PROVISION_WATER_KG_PER_DAY
               and eng.food_kg - food >= souls * PROVISION_FOOD_KG_PER_DAY)
    return resting, water, food, stocked


def _pending(watch, node):
    return (_status(watch) == "active" and not watch.decision and watch.arrived_ns is None
            and watch.offered_ns is not None and not node.docked_station_id
            and node.fidelity != "DESTROYED")


def _elapsed_label(epoch_ns, started_ns):
    minutes = (epoch_ns - started_ns) // (60 * NS_PER_SECOND)
    hours, minutes = divmod(minutes, 60)
    return f"+{hours}h {minutes:02d}m" if hours else f"+{minutes} min"


def watch_brief(director, sid):
    watch = director.watch_briefs.get(sid)
    node = director.world.scheduler.nodes.get(sid)
    if watch is None or node is None or watch.dismissed:
        return None
    manifest = director.manifests[watch.manifest_id]
    eng = node.engineering
    destination = director.world.catalogue.stations[manifest.dest_station_id].name
    if watch.closed:
        next_step = "Watch closed."
    elif node.docked_station_id == manifest.dest_station_id:
        next_step = "Disembark the rotation to settle the fare."
    else:
        next_step = f"Hard latch at {destination}, then disembark the rotation to settle the fare."

    pending = _pending(watch, node)
    crew = director.world.crew_ops.rosters.get(sid, ())
    on_watch = ", ".join(member.name for member in crew if member.status == "ON_WATCH") or "Captain"
    fatigue = max((member.fatigue for member in crew), default=0.0)
    fatigue_change = (fatigue - watch.peak_fatigue) * 100
    lines = [f"On watch: {on_watch}. Peak crew fatigue {fatigue:.0%} ({fatigue_change:+.0f} points since opening).",
             f"Stores: {eng.water_kg:.1f} kg water ({eng.water_kg - watch.water_kg:+.1f}), "
             f"{eng.food_kg:.1f} kg rations ({eng.food_kg - watch.food_kg:+.1f}) since opening this brief."]
    if pending:
        resting, water, food, stocked = _meal(director, sid, manifest)
        crew_effect = (f"{', '.join(member.name for member in resting)} can recover up to 12 fatigue points each."
                       if resting else "The meal is available to the passengers. No fatigued crew are off watch.")
        lines.append(f"Optional meal: {water:g} kg water and {food:g} kg rations. {crew_effect}")
        if not stocked:
            lines.append("Meal unavailable until stores can cover it and leave a full day of provisions.")
    else:
        stocked = False
    return {
        "manifest_id": manifest.manifest_id,
        "title": manifest.title,
        "status": _status(watch),
        "entries": [{"epoch_ns": str(epoch), "text": f"{_elapsed_label(epoch, watch.started_ns)} · {note}"}
                    for epoch, note in watch.entries],
        "lines": lines,
        "next_step": next_step,
        "meal_pending": pending,
        "can_serve_meal": pending and stocked,
        "decision": watch.decision,
    }


def watch_action(director, sid, node, manifest, action, now_ns):
    watch = director.watch_briefs.get(sid)
    if action == "watch_open":
        if (manifest.kind != "WORKER_ROTATION" or manifest.status != "BOARDED"
                or manifest.assigned_ship_id != sid or node.docked_station_id == manifest.dest_station_id):
            return "watch_requires_boarded_rotation"
        if manifest.watch_opened or (watch and _status(watch) == "active"):
            return "watch_already_open"
        roster = director.world.crew_ops.ensure_ship_roster(sid, now_ns=now_ns)
        watch = PassengerWatch(
            manifest_id=manifest.manifest_id,
            started_ns=now_ns,
            water_kg=node.engineering.water_kg,
            food_kg=node.engineering.food_kg,
            peak_fatigue=max((member.fatigue for member in roster), default=0.0),
            underway_ns=None if node.docked_station_id else now_ns,
        )
        watch.entries.append((now_ns, f"Brief opened with {manifest.pax_count} passengers aboard."))
        manifest.watch_opened = True
        director.watch_briefs[sid] = watch
        return None
    if watch is None or watch.dismissed or watch.manifest_id != manifest.manifest_id:
        return "watch_not_open"
    if action == "watch_dismiss":
        watch.dismissed = True
        if not watch.decision:
            watch.decision = "dismissed"
        return None
    if not _pending(watch, node):
        return "meal_request_closed"
    if action == "watch_keep_stores":
        watch.decision = "kept_stores"
        watch.entries.append((now_ns, "Captain kept the water and rations in reserve."))
        return None
    crew, water, food, stocked = _meal(director, sid, manifest)
    if not stocked:
        return "provisions_reserve_required"
    eng = node.engineering
    eng.water_kg = round(eng.water_kg - water, 4)
    eng.food_kg = round(eng.food_kg - food, 4)
    for member in crew:
        member.fatigue = max(0.0, member.fatigue - MEAL_FATIGUE_RELIEF)
    watch.decision = "served"
    crew_note = f" Off-watch crew who took a break: {', '.join(member.name for member in crew)}." if crew else ""
    watch.entries.append((now_ns, f"Served the rotation a meal ({water:g} kg water and {food:g} kg rations)."
                          + crew_note))
    return None


def note_port(director, sid, station_id, epoch_ns, *, departed):
    watch = director.watch_briefs.get(sid)
    if not watch or watch.dismissed:
        return False
    manifest = director.manifests[watch.manifest_id]
    if manifest.status != "BOARDED" or manifest.assigned_ship_id != sid:
        return False
    station = director.world.catalogue.stations[station_id].name
    if watch.arrived_ns is not None:
        return False
    if departed:
        watch.underway_ns = epoch_ns
        watch.entries.append((epoch_ns, f"Cast off from {station}."))
        return True
    _offer_meal(watch, epoch_ns)
    watch.underway_ns = None
    if station_id == manifest.dest_station_id:
        watch.arrived_ns = epoch_ns
        note = " The meal request is closed." if watch.offered_ns is not None and not watch.decision else ""
        watch.entries.append((epoch_ns, f"Hard latch at {station}." + note))
    else:
        watch.entries.append((epoch_ns, f"Stopped at {station}."))
    return True


def _offer_meal(watch, epoch_ns):
    if (watch.dismissed or watch.closed or watch.arrived_ns is not None
            or watch.offered_ns is not None or watch.underway_ns is None
            or epoch_ns < watch.underway_ns + WATCH_DELAY_NS):
        return False
    watch.offered_ns = watch.underway_ns + WATCH_DELAY_NS
    watch.entries.append((watch.offered_ns, "The rotation asked to share a meal with the crew."))
    return True


def offer_meals(director, epoch_ns):
    changed = False
    for sid, watch in director.watch_briefs.items():
        node = director.world.scheduler.nodes.get(sid)
        if node is not None and not node.docked_station_id and node.fidelity != "DESTROYED":
            changed = _offer_meal(watch, epoch_ns) or changed
    return changed


def close_watch(director, sid, manifest, epoch_ns):
    watch = director.watch_briefs.get(sid)
    if watch is None or watch.manifest_id != manifest.manifest_id or watch.closed:
        return
    watch.closed = True
    if manifest.status == "COMPLETED":
        note = f"{manifest.pax_count} passengers disembarked. Settled {manifest.settled_minor / 100:,.2f} Cr."
    else:
        note = f"Passenger service ended on this ship ({manifest.status.lower()})."
    watch.entries.append((epoch_ns, note))


def restore_briefs(saved, manifests):
    return {sid: PassengerWatch(**row) for sid, row in saved.items()
            if row["manifest_id"] in manifests}


def export_briefs(briefs):
    return {sid: asdict(brief) for sid, brief in briefs.items()}
