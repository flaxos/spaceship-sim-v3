"""Compare headless and attached 30/120 FPS playback against an authoritative trace."""
import json
import math
import os
import subprocess
import time
import uuid

from flight_lab.engine import Flight
from flight_lab.replay import replay
from flight_lab.server import FlightServer, Pending
from flight_lab.simulation import Simulation
from .flight_smoke import ROOT, read_rows, running

VECTOR_TOLERANCES = {
    "position_m": 1e-6,
    "velocity_mps": 1e-8,
    "rate_rad_s": 1e-9,
    "rcs_delivered_n": 1e-6,
    "beacon_position_m": 1e-9,
    "beacon_velocity_mps": 1e-9,
    "rcs_requested": 1e-9,
}
SCALAR_TOLERANCES = {
    "sim_time_s": 1e-9,
    "delivered_n": 1e-6,
    "requested": 1e-9,
    "available": 1e-9,
    "delivered": 1e-9,
    "drive_s": 1e-9,
    "rcs_s": 1e-9,
    "range_m": 1e-6,
    "speed_mps": 1e-8,
}
QUAT_TOLERANCE = 1e-9
EXACT_SNAPSHOT_FIELDS = (
    "tick", "revision", "fixture", "seed", "ship_id", "beacon_id", "mode",
    "armed", "neutral_ready", "last_applied_seq", "reasons", "dwell_ticks", "finished",
)


class PlaybackServer(FlightServer):
    """Feed recorded tick-indexed pilot sessions while real clients observe."""

    _playback_mode = True

    def __init__(self, flight, ref_rows, session_map, *, trace=None, stats=None, wire_version=None):
        super().__init__(flight, port=0, trace=trace, stats=stats, wire_version=wire_version)
        self.ref_rows = ref_rows
        self.session_map = session_map
        self._index = 0

    def _advance(self, now, debt_s):
        if self._index < len(self.ref_rows):
            row = self.ref_rows[self._index]
            self._index += 1
            for old_session, cmd in row["commands"]:
                mapped_session = self.session_map[old_session]
                mapped_cmd = dict(cmd, epoch=self.flight.epoch, session=mapped_session)
                self.pending.append(Pending(mapped_session, mapped_cmd, None, None))
            for old_session in row["disconnected"]:
                self.disconnected.append(self.session_map[old_session])
            w_exp = row["wall_expired_ships"] if "wall_expired_ships" in row else row["wall_expired"]
            super()._advance(now, debt_s, wall_expired=w_exp, backlog=row["backlog"])
            return
        super()._advance(now, debt_s)


def _ordered_sessions(rows):
    sessions = []
    for row in rows:
        for session, _ in row["commands"]:
            if session not in sessions:
                sessions.append(session)
        for session in row["disconnected"]:
            if session not in sessions:
                sessions.append(session)
        for record in (*row["events"], *row["acks"]):
            session = record.get("session")
            if session is not None and session not in sessions:
                sessions.append(session)
        owner = row["snapshot"].get("owner")
        if owner is not None and owner not in sessions:
            sessions.append(owner)
    return sessions


def _make_flight(first_snap, ceiling, defer_async_nl=False):
    if first_snap.get("v", 1) >= 2:
        hid = first_snap.get("hull_id")
        multi = len(first_snap.get("fleet_ids", ())) > 1
        sim = Simulation(
            scenario_id=first_snap["fixture"],
            ceiling=ceiling,
            seed=first_snap["seed"],
            solo_mode=first_snap.get("solo_mode", True),
            hull_id=hid if (hid not in (None, "lab_ship") and not multi) else None,
        )
        if defer_async_nl:
            sim.defer_async_nl = True
        return sim
    return Flight(ceiling=ceiling)


def _run_headless(ref_rows, ceiling, ref_sessions):
    flight = _make_flight(ref_rows[0]["snapshot"], ceiling, defer_async_nl=bool(ref_rows[0].get("defer_async_nl", False)))
    session_map = {old: uuid.uuid4().hex for old in ref_sessions}
    rows = []
    for row in ref_rows:
        commands = [
            (session_map[old_s], dict(cmd, epoch=flight.epoch, session=session_map[old_s]))
            for old_s, cmd in row["commands"]
        ]
        disconnected = [session_map[old_s] for old_s in row["disconnected"]]
        w_exp = row["wall_expired_ships"] if "wall_expired_ships" in row else row["wall_expired"]
        acks, events = flight.step(
            commands, disconnected,
            wall_expired=w_exp, backlog=row["backlog"],
        )
        rows.append({
            "tick": flight.tick,
            "commands": [[s, c] for s, c in commands],
            "disconnected": disconnected,
            "acks": acks,
            "events": events,
            "snapshot": flight.snapshot(),
        })
    return rows


def _canonical_records(records, epoch_map, session_map):
    out = []
    for record in records:
        item = dict(record)
        if "epoch" in item and item["epoch"] is not None:
            item["epoch"] = epoch_map.get(item["epoch"], item["epoch"])
        if "session" in item and item["session"] is not None:
            item["session"] = session_map.get(item["session"], item["session"])
        out.append(item)
    return out


def _compare_traces(label, actual_rows, ref_rows, ref_epoch, ref_sessions):
    if len(actual_rows) != len(ref_rows):
        raise ValueError(f"{label} length mismatch: {len(actual_rows)} vs {len(ref_rows)}")
    actual_epoch = actual_rows[0]["snapshot"]["epoch"]
    actual_sessions = _ordered_sessions([
        {
            "commands": r["commands"],
            "disconnected": [],
            "events": r["events"],
            "acks": r["acks"],
            "snapshot": r["snapshot"],
        }
        for r in actual_rows
    ])
    if len(actual_sessions) != len(ref_sessions):
        raise ValueError(f"{label} session count mismatch: {len(actual_sessions)} vs {len(ref_sessions)}")
    epoch_map = {actual_epoch: ref_epoch}
    session_map = dict(zip(actual_sessions, ref_sessions))

    for actual, expected in zip(actual_rows, ref_rows):
        tick = expected["tick"]
        if actual["tick"] != tick:
            raise ValueError(f"{label} first difference tick {tick} tick: {actual['tick']!r} vs {tick!r}")
        a_acks = _canonical_records(actual["acks"], epoch_map, session_map)
        if a_acks != expected["acks"]:
            raise ValueError(f"{label} first difference tick {tick} acks: {a_acks!r} vs {expected['acks']!r}")
        a_events = _canonical_records(actual["events"], epoch_map, session_map)
        if a_events != expected["events"]:
            raise ValueError(f"{label} first difference tick {tick} events: {a_events!r} vs {expected['events']!r}")
        a_snap, e_snap = actual["snapshot"], expected["snapshot"]
        a_owner = session_map.get(a_snap["owner"], a_snap["owner"]) if a_snap["owner"] is not None else None
        if a_owner != e_snap["owner"]:
            raise ValueError(f"{label} first difference tick {tick} owner: {a_owner!r} vs {e_snap['owner']!r}")
        for field in EXACT_SNAPSHOT_FIELDS:
            if a_snap[field] != e_snap[field]:
                raise ValueError(f"{label} first difference tick {tick} {field}: {a_snap[field]!r} vs {e_snap[field]!r}")
        for field, tol in SCALAR_TOLERANCES.items():
            if abs(a_snap[field] - e_snap[field]) > tol:
                raise ValueError(f"{label} first difference tick {tick} {field}: {a_snap[field]!r} vs {e_snap[field]!r}")
        a_close, e_close = a_snap["closing_mps"], e_snap["closing_mps"]
        if (a_close is None) != (e_close is None) or (a_close is not None and abs(a_close - e_close) > 1e-8):
            raise ValueError(f"{label} first difference tick {tick} closing_mps: {a_close!r} vs {e_close!r}")
        for field, tol in VECTOR_TOLERANCES.items():
            for idx, (av, ev) in enumerate(zip(a_snap[field], e_snap[field])):
                if abs(av - ev) > tol:
                    raise ValueError(f"{label} first difference tick {tick} {field}[{idx}]: {a_snap[field]!r} vs {e_snap[field]!r}")
        for field in ("mass_kg", "main_fuel_kg", "rcs_fuel_kg", "drive_temp_k", "reactor_cap"):
            if field in e_snap and abs(a_snap[field] - e_snap[field]) > 1e-9:
                raise ValueError(f"{label} first difference tick {tick} {field}: {a_snap[field]!r} vs {e_snap[field]!r}")
        for field in ("assist_mode", "assist_phase", "outcome", "dock_state", "policy", "hud_bus_online"):
            if field in e_snap and a_snap[field] != e_snap[field]:
                raise ValueError(f"{label} first difference tick {tick} {field}: {a_snap[field]!r} vs {e_snap[field]!r}")
        aq, eq = a_snap["q"], e_snap["q"]
        q_dist = min(math.hypot(*(a - b for a, b in zip(aq, eq))),
                     math.hypot(*(a + b for a, b in zip(aq, eq))))
        if q_dist > QUAT_TOLERANCE:
            raise ValueError(f"{label} first difference tick {tick} q: {aq!r} vs {eq!r}")


def _is_published(row):
    return (row["tick"] % 3 == 0 or bool(row["events"]) or any(
        ack["status"] == "denied" or ack["request_type"] in ("claim", "release", "cut", "arm")
        for ack in row["acks"]
    ))


def _run_attached(godot, fps, ref_rows, ceiling, ref_sessions, output, tag="playback", wire_version=None):
    folder = output / f"{tag}-{fps}"
    folder.mkdir()
    published = [r["tick"] for r in ref_rows if _is_published(r)]
    early_published = [t for t in published if t <= max(1, len(ref_rows) - 9)]
    target_tick = early_published[-1] if early_published else published[-1]

    script = [{"wait": {"role": "observer", "online": True}, "marker": "connected"}]
    if any(r["snapshot"]["armed"] for r in ref_rows):
        script.append({"wait": {"armed": True}, "disconnect": True, "marker": "reconnecting"})
    else:
        script.append({"disconnect": True, "marker": "reconnecting"})
    script.extend([
        {"wait": {"role": "observer", "online": True, "stale": False}, "marker": "rejoined"},
        {"wait_min": {"tick": target_tick}, "timeout_ms": max(15_000, int(target_tick * 1000 / 60) + 10_000), "marker": "observed_end", "quit": True},
    ])
    keys_path = folder / "keys.json"
    keys_path.write_text(json.dumps(script, indent=2), encoding="utf-8")

    session_map = {old: uuid.uuid4().hex for old in ref_sessions}
    server_trace = folder / "server.jsonl"
    cockpit_trace = folder / "cockpit.jsonl"
    stats_path = folder / "timing.json"
    env = dict(os.environ, XDG_DATA_HOME=str(output / "godot-data"))

    print(f"Running {tag}-{fps}", flush=True)
    with (server_trace.open("w", encoding="utf-8") as strace,
          stats_path.open("w", encoding="utf-8") as stats_file,
          PlaybackServer(_make_flight(ref_rows[0]["snapshot"], ceiling, defer_async_nl=bool(ref_rows[0].get("defer_async_nl", False))), ref_rows, session_map, trace=strace, stats=stats_file, wire_version=wire_version) as server):
        port = server.address[1]
        cmd = [
            godot, "--headless", "--path", str(ROOT / "cockpit"),
            "--", "--port", str(port), "--fps", str(fps),
            "--key-script", str(keys_path), "--trace", str(cockpit_trace),
        ]
        with running(cmd, folder / "cockpit.log", env) as client:
            deadline = time.monotonic() + 15.0
            while not server.peers:
                if client.poll() is not None:
                    raise RuntimeError(f"playback-{fps} cockpit exited early ({client.returncode}); see {folder}")
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"playback-{fps} cockpit failed to connect")
                server._poll(0.02)
            flush_until = time.monotonic() + 0.1
            while any(p.output for p in server.peers.values()) and time.monotonic() < flush_until:
                server._poll(0.01)
            server.run(max_ticks=len(ref_rows))
            quit_deadline = time.monotonic() + 5.0
            while client.poll() is None and time.monotonic() < quit_deadline:
                server._poll(0.02)
            if client.poll() is None:
                raise TimeoutError(f"playback-{fps} cockpit stalled waiting for tick {target_tick}")
            if client.returncode != 0:
                raise RuntimeError(f"playback-{fps} cockpit exited with {client.returncode}; see {folder}")

    if "SCRIPT ERROR" in (folder / "cockpit.log").read_text(encoding="utf-8"):
        raise ValueError(f"playback-{fps} reported script errors")

    replayed = replay(server_trace)
    crows = read_rows(cockpit_trace)
    hellos = [r for r in crows if r["event"] == "hello"]
    if len(hellos) != 2 or hellos[0]["session"] == hellos[1]["session"]:
        raise ValueError(f"playback-{fps} did not complete observer reconnect with fresh session")
    markers = {r["marker"] for r in crows if r["event"] == "marker"}
    if not {"connected", "reconnecting", "rejoined", "observed_end"} <= markers:
        raise ValueError(f"playback-{fps} missing markers: {markers!r}")
    displays = [r for r in crows if r["event"] == "display"]
    if not displays or displays[-1]["tick"] < target_tick:
        raise ValueError(f"playback-{fps} did not display up to tick {target_tick}")

    return read_rows(server_trace), replayed, len(displays)


def check_playback(godot, trace_path, output, tag="playback", wire_version=None):
    ref_rows = read_rows(trace_path)
    if not ref_rows:
        raise ValueError("empty reference trace")
    ref_epoch = ref_rows[0]["snapshot"]["epoch"]
    ceiling = ref_rows[0].get("ceiling", ref_rows[0]["snapshot"].get("reactor_cap", ref_rows[0]["snapshot"]["available"]))
    ref_sessions = _ordered_sessions(ref_rows)

    headless_rows = _run_headless(ref_rows, ceiling, ref_sessions)
    _compare_traces("headless", headless_rows, ref_rows, ref_epoch, ref_sessions)

    rows_30, count_30, displays_30 = _run_attached(godot, 30, ref_rows, ceiling, ref_sessions, output, tag=tag, wire_version=wire_version)
    _compare_traces("attached-30fps", rows_30, ref_rows, ref_epoch, ref_sessions)

    rows_120, count_120, displays_120 = _run_attached(godot, 120, ref_rows, ceiling, ref_sessions, output, tag=tag, wire_version=wire_version)
    _compare_traces("attached-120fps", rows_120, ref_rows, ref_epoch, ref_sessions)
    _compare_traces("30fps-vs-120fps", rows_120, rows_30, rows_30[0]["snapshot"]["epoch"], _ordered_sessions([
        {
            "commands": r["commands"],
            "disconnected": [],
            "events": r["events"],
            "acks": r["acks"],
            "snapshot": r["snapshot"],
        }
        for r in rows_30
    ]))

    return {
        "ticks": len(ref_rows),
        "headless_matched": True,
        "fps_30_ticks": count_30,
        "fps_120_ticks": count_120,
        "fps_30_displays": displays_30,
        "fps_120_displays": displays_120,
        "reconnect_verified": True,
    }
