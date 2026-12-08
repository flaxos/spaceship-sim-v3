"""Version 1 and Version 2 of the local flight lab's newline-delimited JSON protocol."""

import json
import math


VERSION = 1
VERSION_V2 = 2
MAX_LINE_BYTES = 16 * 1024
REQUEST_TYPES = frozenset({"claim", "release", "input", "cut", "arm"})
ENVELOPE_FIELDS = frozenset({"v", "type", "epoch", "session", "seq", "seen_tick"})
DEMAND_FIELDS = frozenset({"throttle", "translation", "rate"})

V2_EXTRA_FIELDS = {
    "auth": frozenset({"token"}),
    "claim": frozenset({"seat"}),
    "release": frozenset({"seat"}),
    "switch_seat": frozenset({"seat"}),
    "handoff_offer": frozenset({"seat", "to_session"}),
    "handoff_accept": frozenset({"seat"}),
    "input": DEMAND_FIELDS,
    "arm": DEMAND_FIELDS,
    "cut": frozenset(),
    "assist": frozenset({"mode", "target_id"}),
    "abort_assist": frozenset(),
    "shipos": frozenset({"line"}),
    "engineering": frozenset({"action", "params"}),
    "dock_latch": frozenset(),
    "undock": frozenset(),
    "sas": frozenset({"enabled"}),
    "tether": frozenset({"action", "target_id"}),
    "eng_policy": frozenset({"policy"}),
    "chat": frozenset({"text"}),
    "phrase_draft": frozenset({"line"}),
    "phrase_confirm": frozenset({"draft_id", "accept"}),
    "fire": frozenset(),
    "cruise_skip": frozenset({"rate"}),
    "service": frozenset({"action", "params"}),
    "select_berth": frozenset({"berth_id"}),
    "contract": frozenset({"contract_id"}),
    "sector_save": frozenset(),
    "select_ship": frozenset({"ship_id"}),
    "ops": frozenset({"action", "params"}),
    "alert_ack": frozenset({"target"}),
}
REQUEST_TYPES_V2 = frozenset(V2_EXTRA_FIELDS)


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


def request_type(record, version=VERSION):
    value = record.get("type")
    allowed = REQUEST_TYPES_V2 if version == VERSION_V2 else REQUEST_TYPES
    return value if isinstance(value, str) and value in allowed else None


def request_sequence(record):
    value = record.get("seq")
    return value if type(value) is int and value > 0 else None


def _valid_version(value, version=VERSION):
    return type(value) is int and value == version


def _valid_identity(value):
    return isinstance(value, str) and bool(value)


def _valid_tick(value):
    return type(value) is int and value >= 0


def _valid_params(value):
    if not isinstance(value, dict) or len(value) > 16:
        return False
    for k, v in value.items():
        if not isinstance(k, str) or not k:
            return False
        if v is None or isinstance(v, (bool, str)):
            continue
        if type(v) in (int, float) and math.isfinite(v):
            continue
        if isinstance(v, dict) and _valid_params(v):
            continue
        return False
    return True


def invalid_command_reason(record, version=VERSION):
    """Validate wire fields before the simulation considers identity or demand."""
    if not _valid_version(record.get("v"), version):
        return "unsupported_version"
    message_type = request_type(record, version)
    if message_type is None:
        return "unknown_request"
    extra = V2_EXTRA_FIELDS[message_type] if version == VERSION_V2 else (
        DEMAND_FIELDS if message_type in ("input", "arm") else frozenset()
    )
    expected = ENVELOPE_FIELDS | extra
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
    if message_type in ("input", "arm"):
        if not _number_in_range(record["throttle"], 0.0, 1.0):
            return "invalid_throttle"
        if not _valid_vector(record["translation"]):
            return "invalid_translation"
        if not _valid_vector(record["rate"]):
            return "invalid_rate"
    elif version == VERSION_V2:
        if message_type in ("claim", "release", "switch_seat", "handoff_accept"):
            if not _valid_identity(record["seat"]):
                return "invalid_seat"
        elif message_type == "handoff_offer":
            if not _valid_identity(record["seat"]) or not _valid_identity(record["to_session"]):
                return "invalid_handoff"
        elif message_type == "auth":
            if not _valid_identity(record["token"]):
                return "invalid_token"
        elif message_type == "assist":
            if not _valid_identity(record["mode"]):
                return "invalid_assist"
            if record["target_id"] is not None and not _valid_identity(record["target_id"]):
                return "invalid_target"
        elif message_type == "shipos":
            if not isinstance(record["line"], str) or not record["line"].strip() or len(record["line"]) > 256:
                return "invalid_shipos"
        elif message_type == "sas":
            if not isinstance(record["enabled"], bool):
                return "invalid_sas"
        elif message_type == "tether":
            if record["action"] not in ("attach", "detach"):
                return "invalid_tether"
            if record["target_id"] is not None and not _valid_identity(record["target_id"]):
                return "invalid_target"
        elif message_type == "eng_policy":
            if not _valid_identity(record["policy"]):
                return "invalid_eng_policy"
        elif message_type == "chat":
            if not isinstance(record["text"], str) or not record["text"].strip() or len(record["text"]) > 160:
                return "invalid_chat"
        elif message_type == "phrase_draft":
            if not isinstance(record["line"], str) or not record["line"].strip() or len(record["line"]) > 256:
                return "invalid_phrase"
        elif message_type == "phrase_confirm":
            if type(record["draft_id"]) is not int or record["draft_id"] < 1 or not isinstance(record["accept"], bool):
                return "invalid_confirm"
        elif message_type == "cruise_skip":
            if type(record["rate"]) is not int or record["rate"] not in (1, 4, 8):
                return "invalid_cruise_rate"
        elif message_type == "service":
            if not _valid_identity(record["action"]) or not _valid_params(record["params"]):
                return "invalid_service"
        elif message_type == "select_berth":
            if not _valid_identity(record["berth_id"]):
                return "invalid_berth"
        elif message_type == "contract":
            if not _valid_identity(record["contract_id"]):
                return "invalid_contract"
        elif message_type == "select_ship":
            if not _valid_identity(record["ship_id"]):
                return "invalid_ship"
        elif message_type in ("engineering", "ops"):
            if not _valid_identity(record["action"]) or not _valid_params(record["params"]):
                return "invalid_action"
        elif message_type == "alert_ack":
            if not _valid_identity(record["target"]):
                return "invalid_target"
    return None


def invalid_command_for_simulation(record, reason, version=VERSION):
    """Allow arbitration to check and consume the sequence of an invalid request."""
    seq = request_sequence(record)
    if (seq is None or not _valid_version(record.get("v"), version)
            or not _valid_identity(record.get("epoch")) or not _valid_identity(record.get("session"))):
        return None
    seen_tick = record.get("seen_tick")
    return {
        "v": version, "type": "invalid", "epoch": record["epoch"], "session": record["session"],
        "seq": seq, "seen_tick": seen_tick if _valid_tick(seen_tick) else None,
        "request_type": request_type(record, version), "reason": reason,
    }
