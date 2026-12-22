"""Version 1, 2, and 3 (Horizon keyframe/delta) of the flight lab's NDJSON protocol."""

import copy
import json
import math


VERSION = 1
VERSION_V2 = 2
VERSION_V3 = 3
KEYFRAME_INTERVAL = 60
V3_STATIC_SCENARIO_KEYS = (
    "fixture", "seed", "gravity_sources", "berth_ids", "fleet_ids",
    "narrative_briefing", "narrative_mission_id", "sandbox_enabled", "sandbox_seed", "difficulty",
    "mission_brief",
)
V3_STATIC_SHIP_KEYS = (
    "hull_id", "role_class", "bridge_class", "visual_model", "hull_geometry",
    "faction", "enabled_seats", "solo_mode",
    "dry_mass_kg", "main_max_n", "t_warn_k", "t_trip_k", "heatsink_max_k",
    "tether_max_n", "weapon_mount", "weapon_gimbal_deg", "torpedo_ammo_cap", "physics_model",
)
V3_DELTA_HEADER_KEYS = frozenset({"v", "type", "epoch", "session", "tick", "revision", "ship_id", "keyframe"})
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
    "set_heading": frozenset({"heading_deg", "pitch_deg", "roll_deg"}),
    "plot_course": frozenset({"destination", "target_id", "max_throttle", "arrival_mode", "execute"}),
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
    "theater_jump": frozenset({"sector_id"}),
    "loadout": frozenset({"loadout_id"}),
    "select_ship": frozenset({"ship_id"}),
    "ops": frozenset({"action", "params"}),
    "command": frozenset({"action", "params"}),
    "watch_officer": frozenset({"seat", "enabled", "doctrine"}),
    "lobby_ready": frozenset({"ready"}),
    "alert_ack": frozenset({"target"}),
    "c2_order": frozenset({"target_ship", "kind"}),
    "c2_response": frozenset({"order_id", "decision"}),
    "hail_reply": frozenset({"hail_id", "choice"}),
    "tactical": frozenset({"action", "serial"}),
    "shakedown": frozenset({"action"}),
    "cic_pin": frozenset({"action"}),
}
V2_OPTIONAL_FIELDS = {
    "assist": frozenset({"countdown_s"}),
    "plot_course": frozenset({"via"}),
    "c2_order": frozenset({"position_m", "target_id", "radius_m", "tot_s"}),
    "shakedown": frozenset({"mode"}),
    "cic_pin": frozenset({"pin_id", "kind", "label", "target_id", "position_m"}),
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
    allowed = REQUEST_TYPES_V2 if version >= VERSION_V2 else REQUEST_TYPES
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
        if isinstance(v, list) and 1 <= len(v) <= 4 and all(type(x) in (int, float) and math.isfinite(x) for x in v):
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
    extra = V2_EXTRA_FIELDS[message_type] if version >= VERSION_V2 else (
        DEMAND_FIELDS if message_type in ("input", "arm") else frozenset()
    )
    optional = V2_OPTIONAL_FIELDS.get(message_type, frozenset()) if version >= VERSION_V2 else frozenset()
    required = ENVELOPE_FIELDS | extra
    if record.keys() - (required | optional):
        return "unknown_fields"
    if required - record.keys():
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
    elif version >= VERSION_V2:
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
            cd_val = record.get("countdown_s")
            if cd_val is not None and not _number_in_range(cd_val, 0.0, 30.0):
                return "invalid_countdown"
        elif message_type == "set_heading":
            if (
                not _number_in_range(record["heading_deg"], -360.0, 360.0)
                or not _number_in_range(record["pitch_deg"], -90.0, 90.0)
                or not _number_in_range(record["roll_deg"], -180.0, 180.0)
            ):
                return "invalid_heading"
        elif message_type == "plot_course":
            dest = record["destination"]
            if dest is not None and not (
                isinstance(dest, list) and len(dest) == 3
                and all(_number_in_range(c, -1e8, 1e8) for c in dest)
            ):
                return "invalid_destination"
            via = record.get("via")
            if via is not None and not (
                isinstance(via, list) and len(via) <= 4
                and all(
                    isinstance(wp, list) and len(wp) == 3
                    and all(_number_in_range(c, -1e8, 1e8) for c in wp)
                    for wp in via
                )
            ):
                return "invalid_via"
            if record["target_id"] is not None and not _valid_identity(record["target_id"]):
                return "invalid_target"
            if not _number_in_range(record["max_throttle"], 0.1, 1.0):
                return "invalid_throttle"
            if str(record["arrival_mode"]).upper() not in ("RENDEZVOUS", "FLYBY", "ORBIT", "DOCK"):
                return "invalid_arrival_mode"
            if not isinstance(record["execute"], bool):
                return "invalid_execute"
        elif message_type == "shipos":
            if not isinstance(record["line"], str) or not record["line"].strip() or len(record["line"]) > 256:
                return "invalid_shipos"
        elif message_type == "sas":
            if not isinstance(record["enabled"], bool):
                return "invalid_sas"
        elif message_type == "tether":
            if record["action"] not in ("attach", "detach", "reel", "payout", "hold"):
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
        elif message_type == "theater_jump":
            if not _valid_identity(record["sector_id"]):
                return "invalid_sector"
        elif message_type == "loadout":
            if not _valid_identity(record["loadout_id"]):
                return "invalid_loadout"
        elif message_type == "select_ship":
            if not _valid_identity(record["ship_id"]):
                return "invalid_ship"
        elif message_type in ("engineering", "ops", "command"):
            if not _valid_identity(record["action"]) or not _valid_params(record["params"]):
                return "invalid_action"
        elif message_type == "watch_officer":
            if not _valid_identity(record["seat"]) or record["seat"].lower() not in ("helm", "engineering", "ops", "command", "tactical"):
                return "invalid_seat"
            if not isinstance(record["enabled"], bool):
                return "invalid_watch_officer"
            if not _valid_identity(record["doctrine"]) or record["doctrine"].upper() not in ("CONSERVATIVE", "AGGRESSIVE", "STEALTH"):
                return "invalid_doctrine"
        elif message_type == "lobby_ready":
            if not isinstance(record["ready"], bool):
                return "invalid_lobby_ready"
        elif message_type == "c2_order":
            if not _valid_identity(record["target_ship"]):
                return "invalid_target_ship"
            if not _valid_identity(record["kind"]) or record["kind"].upper() not in (
                "WAYPOINT", "HOLD_ELLIPSE", "FLANK_ARC", "TARGET_PRIORITY", "TOT_SALVO",
            ):
                return "invalid_c2_kind"
            pos = record.get("position_m")
            if pos is not None and not (
                isinstance(pos, list) and len(pos) == 3
                and all(_number_in_range(c, -1e8, 1e8) for c in pos)
            ):
                return "invalid_c2_position"
            tid = record.get("target_id")
            if tid is not None and not _valid_identity(tid):
                return "invalid_target"
            rad = record.get("radius_m")
            if rad is not None and not _number_in_range(rad, 50.0, 250000.0):
                return "invalid_c2_radius"
            tot_s = record.get("tot_s")
            if tot_s is not None and not _number_in_range(tot_s, 0.5, 600.0):
                return "invalid_c2_tot"
        elif message_type == "c2_response":
            if not _valid_identity(record["order_id"]):
                return "invalid_c2_order"
            if not _valid_identity(record["decision"]) or record["decision"].upper() not in ("ACCEPT", "OVERRIDE"):
                return "invalid_c2_decision"
        elif message_type == "cic_pin":
            act = str(record["action"]).lower()
            if act not in ("add", "remove", "clear"):
                return "invalid_cic_pin_action"
            if record.get("pin_id") is not None and not _valid_identity(record["pin_id"]):
                return "invalid_pin_id"
            if record.get("kind") is not None and str(record["kind"]).upper() not in ("THREAT", "WAYPOINT", "BRAKE", "RENDEZVOUS"):
                return "invalid_pin_kind"
            if record.get("label") is not None and (not isinstance(record["label"], str) or len(record["label"]) > 24):
                return "invalid_pin_label"
            if record.get("target_id") is not None and not _valid_identity(record["target_id"]):
                return "invalid_target"
            pos = record.get("position_m")
            if pos is not None and not (
                isinstance(pos, list) and len(pos) == 3
                and all(_number_in_range(c, -1e8, 1e8) for c in pos)
            ):
                return "invalid_pin_position"
        elif message_type == "hail_reply":
            if not isinstance(record["hail_id"], str) or not record["hail_id"].strip() or len(record["hail_id"]) > 64:
                return "invalid_hail"
            ch = record["choice"]
            if not ((isinstance(ch, str) and ch.strip() and len(ch) <= 64) or (type(ch) is int and 1 <= ch <= 12)):
                return "invalid_hail_choice"
        elif message_type == "alert_ack":
            if not _valid_identity(record["target"]):
                return "invalid_target"
        elif message_type == "tactical":
            if not _valid_identity(record["action"]) or not _valid_tick(record["serial"]):
                return "invalid_tactical_request"
        elif message_type == "shakedown":
            if record["action"] not in ("skip_gate", "replay_gate", "ack_cal", "set_mode", "hud_reset"):
                return "invalid_shakedown_action"
            if record["action"] == "set_mode":
                m = record.get("mode")
                if not isinstance(m, str) or m.upper() not in ("CADET", "QUALIFIED", "VETERAN"):
                    return "invalid_shakedown_mode"
            elif "mode" in record and record["mode"] is not None:
                if not isinstance(record["mode"], str) or record["mode"].upper() not in ("CADET", "QUALIFIED", "VETERAN"):
                    return "invalid_shakedown_mode"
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


def _strict_equal(a, b):
    if isinstance(a, bool) != isinstance(b, bool):
        return False
    return a == b


def strip_static_snapshot(snap, static_meta):
    """Strip unchanging scenario & hull keys already sent once in v=3 hello."""
    out = dict(snap)
    sc = static_meta.get("scenario", {})
    for k in V3_STATIC_SCENARIO_KEYS:
        if k in out and k in sc and _strict_equal(out[k], sc[k]):
            del out[k]
    sid = out.get("ship_id")
    sh = static_meta.get("ships", {}).get(sid, {})
    for k in V3_STATIC_SHIP_KEYS:
        if k in out and k in sh and _strict_equal(out[k], sh[k]):
            del out[k]
    return out


def restore_static_snapshot(snap, static_meta):
    """Re-hydrate full snapshot dictionary using static metadata from v=3 hello."""
    out = copy.deepcopy(snap)
    sc = static_meta.get("scenario", {})
    for k, v in sc.items():
        if k not in out:
            out[k] = copy.deepcopy(v)
    sid = out.get("ship_id")
    sh = static_meta.get("ships", {}).get(sid, {})
    for k, v in sh.items():
        if k not in out:
            out[k] = copy.deepcopy(v)
    return out


def diff_dict(prev_d, next_d):
    """Compute recursive sparse JSON-safe diff mapping (using '__del__' for removed keys)."""
    changed = {}
    deleted = [k for k in prev_d if k not in next_d]
    if deleted:
        changed["__del__"] = deleted
    for k, nv in next_d.items():
        if k == "__del__":
            raise ValueError("reserved delta key '__del__'")
        if k not in prev_d:
            changed[k] = copy.deepcopy(nv)
        else:
            pv = prev_d[k]
            if isinstance(pv, dict) and isinstance(nv, dict):
                sub = diff_dict(pv, nv)
                if sub:
                    changed[k] = sub
            elif not _strict_equal(pv, nv):
                changed[k] = copy.deepcopy(nv)
    return changed


def apply_dict_delta(base_d, changed_d):
    """Apply recursive sparse diff cleanly onto a copy of base_d."""
    out = copy.deepcopy(base_d)
    for dk in changed_d.get("__del__", ()):
        out.pop(dk, None)
    for k, dv in changed_d.items():
        if k == "__del__":
            continue
        if isinstance(dv, dict) and isinstance(out.get(k), dict) and "__del__" not in out[k]:
            out[k] = apply_dict_delta(out[k], dv)
        else:
            out[k] = copy.deepcopy(dv)
    return out


def make_v3_keyframe(wire_snap):
    return {**wire_snap, "v": VERSION_V3, "type": "snapshot", "keyframe": True}


def make_v3_delta(prev_wire_snap, next_wire_snap):
    prev_body = {k: v for k, v in prev_wire_snap.items() if k not in V3_DELTA_HEADER_KEYS}
    next_body = {k: v for k, v in next_wire_snap.items() if k not in V3_DELTA_HEADER_KEYS}
    return {
        "v": VERSION_V3,
        "type": "snapshot_delta",
        "epoch": next_wire_snap["epoch"],
        "session": next_wire_snap["session"],
        "tick": next_wire_snap["tick"],
        "revision": next_wire_snap["revision"],
        "base_revision": prev_wire_snap["revision"],
        "ship_id": next_wire_snap["ship_id"],
        "changed": diff_dict(prev_body, next_body),
    }


def apply_v3_frame(prev_full_snap, record, static_meta):
    """Reconstruct complete authoritative snapshot dict from a v=3 keyframe or delta."""
    rtype = record.get("type")
    if rtype == "snapshot":
        clean = {k: v for k, v in record.items() if k != "keyframe"}
        return restore_static_snapshot(clean, static_meta)
    if rtype == "snapshot_delta":
        if prev_full_snap is None:
            raise ValueError("delta_without_keyframe")
        if record.get("base_revision") != prev_full_snap.get("revision") or record.get("ship_id") != prev_full_snap.get("ship_id"):
            raise ValueError("delta_baseline_mismatch")
        prev_stripped = strip_static_snapshot(prev_full_snap, static_meta)
        merged = apply_dict_delta(prev_stripped, record["changed"])
        merged.update({
            "v": record["v"],
            "type": "snapshot",
            "epoch": record["epoch"],
            "session": record["session"],
            "tick": record["tick"],
            "revision": record["revision"],
            "ship_id": record["ship_id"],
        })
        return restore_static_snapshot(merged, static_meta)
    raise ValueError(f"unexpected_frame_type:{rtype}")
