"""Version 1 of the local flight lab's newline-delimited JSON protocol."""

import json
import math


VERSION = 1
MAX_LINE_BYTES = 16 * 1024
REQUEST_TYPES = frozenset({"claim", "release", "input", "cut", "arm"})
ENVELOPE_FIELDS = frozenset({"v", "type", "epoch", "session", "seq", "seen_tick"})
DEMAND_FIELDS = frozenset({"throttle", "translation", "rate"})


class FrameError(ValueError):
    """The connection has lost framing or sent an unreadable record."""


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise FrameError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


class LineBuffer:
    """Retain a partial line across nonblocking socket reads."""

    def __init__(self):
        self.pending = bytearray()

    def feed(self, data):
        self.pending.extend(data)
        while (end := self.pending.find(b"\n")) != -1:
            if end > MAX_LINE_BYTES:
                raise FrameError("line too long")
            line = bytes(self.pending[:end])
            del self.pending[:end + 1]
            try:
                raw = line.decode("utf-8")
                record = json.loads(raw, object_pairs_hook=_unique_object)
            except (UnicodeError, ValueError, RecursionError) as error:
                raise FrameError("invalid JSON object") from error
            if not isinstance(record, dict):
                raise FrameError("expected a JSON object")
            yield record, raw
        if len(self.pending) > MAX_LINE_BYTES:
            raise FrameError("line too long")


def send_frame(record):
    line = json.dumps(record, allow_nan=False, separators=(",", ":")).encode("utf-8")
    if len(line) > MAX_LINE_BYTES:
        raise FrameError("line too long")
    return line + b"\n"


def _number_in_range(value, minimum, maximum):
    # Check the bounds first so huge JSON integers are never converted to floats.
    return type(value) in (int, float) and minimum <= value <= maximum and math.isfinite(value)


def _valid_vector(value):
    return isinstance(value, list) and len(value) == 3 and all(
        _number_in_range(item, -1.0, 1.0) for item in value
    )


def request_type(record):
    value = record.get("type")
    return value if isinstance(value, str) and value in REQUEST_TYPES else None


def request_sequence(record):
    value = record.get("seq")
    return value if type(value) is int and value > 0 else None


def _valid_version(value):
    return type(value) is int and value == VERSION


def _valid_identity(value):
    return isinstance(value, str) and bool(value)


def _valid_tick(value):
    return type(value) is int and value >= 0


def invalid_command_reason(record):
    """Validate wire fields before the simulation considers identity or demand."""
    if not _valid_version(record.get("v")):
        return "unsupported_version"
    message_type = request_type(record)
    if message_type is None:
        return "unknown_request"
    has_demand = message_type in ("input", "arm")
    expected = ENVELOPE_FIELDS | DEMAND_FIELDS if has_demand else ENVELOPE_FIELDS
    if record.keys() - expected:
        return "unknown_fields"
    if expected - record.keys():
        return "missing_fields"
    if not _valid_identity(record["epoch"]):
        return "invalid_epoch"
    if not _valid_identity(record["session"]):
        return "invalid_session"
    if request_sequence(record) is None:
        return "invalid_sequence"
    if not _valid_tick(record["seen_tick"]):
        return "invalid_seen_tick"
    if has_demand:
        # A parseable NaN or infinity gets a correlated denial at the boundary.
        if not _number_in_range(record["throttle"], 0.0, 1.0):
            return "invalid_throttle"
        if not _valid_vector(record["translation"]):
            return "invalid_translation"
        if not _valid_vector(record["rate"]):
            return "invalid_rate"
    return None


def invalid_command_for_simulation(record, reason):
    """Allow arbitration to check and consume the sequence of an invalid request."""
    seq = request_sequence(record)
    if (seq is None or not _valid_version(record.get("v"))
            or not _valid_identity(record.get("epoch")) or not _valid_identity(record.get("session"))):
        return None
    seen_tick = record.get("seen_tick")
    return {
        "v": VERSION, "type": "invalid", "epoch": record["epoch"], "session": record["session"],
        "seq": seq, "seen_tick": seen_tick if _valid_tick(seen_tick) else None,
        "request_type": request_type(record), "reason": reason,
    }
