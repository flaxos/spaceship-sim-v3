"""Verify a live JSONL trace using recorded inputs and safety events at their ticks."""
import argparse
import json

from .engine import Flight
from .simulation import Simulation
from .wire import invalid_command_for_simulation, invalid_command_reason, request_sequence, request_type


def check(tick, field, actual, expected):
    if actual != expected:
        raise ValueError(f"first difference tick {tick} {field}: {actual!r} vs {expected!r}")


def check_boundary(flight, row, acks, events):
    # Same implementation on one machine: exact float and discrete equality
    # is stronger than the specified cross-runtime numeric tolerances.
    expected = row["snapshot"]
    version = expected.get("v", 1)
    tick = flight.tick
    check(tick, "tick", tick, row["tick"])
    check(tick, "acks", acks, row["acks"])
    check(tick, "events", events, row["events"])
    for field, actual in flight.snapshot().items():
        check(tick, field, actual, expected[field])

    wire_acks, invalid = [], []
    for rejection in row["rejected"]:
        session = rejection["session"]
        message = json.loads(rejection["raw"])
        reason = invalid_command_reason(message, version=version)
        if reason is None:
            raise ValueError(f"first difference tick {tick}: valid raw message recorded as rejected")
        command = invalid_command_for_simulation(message, reason, version=version)
        if command is None:
            wire_acks.append(dict(v=version, type="ack", epoch=flight.epoch, session=session,
                                  seq=request_sequence(message), request_type=request_type(message, version=version),
                                  tick=tick, revision=tick, status="denied", reason=reason))
        else:
            invalid.append([session, command])
    check(tick, "invalid", invalid, [pair for pair in row["commands"] if pair[1]["type"] == "invalid"])
    check(tick, "wire_acks", wire_acks, row["wire_acks"])


def _find_join_token(rows):
    for row in rows:
        accepted_seqs = {(a["session"], a["seq"]) for a in row["acks"] if a["reason"] == "authenticated"}
        for session, cmd in row["commands"]:
            if cmd.get("type") == "auth" and (session, cmd.get("seq")) in accepted_seqs:
                return cmd.get("token")
    return None


def replay(path, *, join_token=None, return_summary=False):
    with open(path, encoding="utf-8") as records:
        rows = [json.loads(line) for line in records if line.strip()]
    if not rows:
        raise ValueError("no recorded boundaries")

    first_snap = rows[0]["snapshot"]
    version = first_snap.get("v", 1)
    token = join_token if join_token is not None else (_find_join_token(rows) if version >= 2 else None)

    origin = rows[0].get("checkpoint_origin")
    if origin is not None:
        if version < 2 or not isinstance(origin, dict) or not isinstance(origin.get("checkpoint"), dict):
            raise ValueError("invalid trace checkpoint origin")
        checkpoint = origin["checkpoint"]
        check(rows[0]["tick"], "checkpoint scenario", checkpoint.get("scenario_id"), first_snap["fixture"])
        check(rows[0]["tick"], "checkpoint tick", int(checkpoint.get("tick", 0)), rows[0]["tick"] - 1)
        if join_token is None:
            if not origin.get("auth_required"):
                token = None
            elif token is None:
                # Auth was required, but no credential was accepted in this segment.
                token = object()
        flight = Simulation.from_checkpoint(
            checkpoint, epoch=first_snap["epoch"], solo_mode=first_snap.get("solo_mode", True),
            join_token=token, resume_armed=bool(origin.get("resume_armed", False)),
        )
    elif version >= 2:
        flight = Simulation(
            scenario_id=first_snap["fixture"],
            epoch=first_snap["epoch"],
            ceiling=rows[0].get("ceiling", first_snap.get("reactor_cap", 1.0)),
            seed=first_snap["seed"],
            solo_mode=first_snap.get("solo_mode", True),
            join_token=token,
            hull_id=first_snap.get("hull_id"),
            loadout_id=rows[0].get("loadout_id"),
            comms_delay=bool(rows[0].get("comms_delay", False)),
            comms_scale_mps=float(rows[0].get("comms_scale_mps", 15000.0)),
            difficulty=first_snap.get("difficulty", "spacer"),
        )
    else:
        flight = Flight(epoch=first_snap["epoch"], ceiling=first_snap["available"])
    if version >= 2 and rows[0].get("defer_async_nl"):
        flight.defer_async_nl = True

    peak_temp = first_snap.get("drive_temp_k", 0.0)
    min_fuel = first_snap.get("main_fuel_kg", first_snap.get("drive_s", 0.0))
    timeline = []
    for row in rows:
        w_exp = row["wall_expired_ships"] if "wall_expired_ships" in row else row["wall_expired"]
        result = flight.step(row["commands"], row["disconnected"],
                             wall_expired=w_exp, backlog=row["backlog"])
        check_boundary(flight, row, *result)
        snap = row["snapshot"]
        peak_temp = max(peak_temp, snap.get("drive_temp_k", 0.0))
        min_fuel = min(min_fuel, snap.get("main_fuel_kg", snap.get("drive_s", 0.0)))
        for ev in row["events"]:
            timeline.append((row["tick"], ev["reason"], ev.get("seat")))

    if return_summary:
        last_snap = rows[-1]["snapshot"]
        return {
            "ticks": len(rows),
            "fixture": last_snap["fixture"],
            "outcome": last_snap.get("outcome", "FINISHED" if last_snap["finished"] else "IN_PROGRESS"),
            "peak_temp_k": peak_temp,
            "min_fuel": min_fuel,
            "range_m": last_snap["range_m"],
            "speed_mps": last_snap["speed_mps"],
            "events": timeline,
        }
    return len(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace")
    parser.add_argument("--summary", action="store_true", help="print compact timeline and peak metrics")
    arguments = parser.parse_args()
    if arguments.summary:
        print(json.dumps(replay(arguments.trace, return_summary=True), indent=2))
    else:
        print(f"{replay(arguments.trace)} boundaries matched")
