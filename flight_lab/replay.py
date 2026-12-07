"""Verify a live JSONL trace using recorded inputs and safety events at their ticks."""
import argparse
import json

from .engine import Flight
from .wire import invalid_command_for_simulation, invalid_command_reason, request_sequence, request_type


def check(tick, field, actual, expected):
    if actual != expected:
        raise ValueError(f"first difference tick {tick} {field}: {actual!r} vs {expected!r}")


def check_boundary(flight, row, acks, events):
    # Same implementation on one machine: exact float and discrete equality
    # is stronger than the specified cross-runtime numeric tolerances.
    expected = row["snapshot"]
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
        reason = invalid_command_reason(message)
        if reason is None:
            raise ValueError(f"first difference tick {tick}: valid raw message recorded as rejected")
        command = invalid_command_for_simulation(message, reason)
        if command is None:
            wire_acks.append(dict(v=1, type="ack", epoch=flight.epoch, session=session,
                                  seq=request_sequence(message), request_type=request_type(message),
                                  tick=tick, revision=tick, status="denied", reason=reason))
        else:
            invalid.append([session, command])
    check(tick, "invalid", invalid, [pair for pair in row["commands"] if pair[1]["type"] == "invalid"])
    check(tick, "wire_acks", wire_acks, row["wire_acks"])


def replay(path):
    with open(path, encoding="utf-8") as records:
        count = 0
        for line in records:
            row = json.loads(line)
            expected = row["snapshot"]
            if not count:
                flight = Flight(epoch=expected["epoch"], ceiling=expected["available"])
            result = flight.step(row["commands"], row["disconnected"],
                                 wall_expired=row["wall_expired"], backlog=row["backlog"])
            check_boundary(flight, row, *result)
            count += 1
    if not count:
        raise ValueError("no recorded boundaries")
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace")
    arguments = parser.parse_args()
    print(f"{replay(arguments.trace)} boundaries matched")
