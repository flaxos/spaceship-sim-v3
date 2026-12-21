"""Run the authoritative flight lab on one nonblocking loopback listener."""

import argparse
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import copy
from dataclasses import dataclass, field
import json
import math
import os
from pathlib import Path
import platform
import secrets
import selectors
import signal
import socket
import sys
import time
import uuid

from .wire import (
    FrameError,
    KEYFRAME_INTERVAL,
    LineBuffer,
    MAX_LINE_BYTES,
    V3_STATIC_SCENARIO_KEYS,
    V3_STATIC_SHIP_KEYS,
    VERSION,
    VERSION_V2,
    VERSION_V3,
    invalid_command_for_simulation,
    invalid_command_reason,
    make_v3_delta,
    make_v3_keyframe,
    request_sequence,
    request_type,
    send_frame,
    strip_static_snapshot,
)


HOST = "127.0.0.1"
TICK_HZ = 60
PUBLICATION_TICKS = 3
SAFETY_TIMEOUT_S = 0.250
STALL_TIMEOUT_S = 1.0
MAX_PEERS = 16
MAX_PENDING_REQUESTS = 128
MAX_QUEUED_BYTES = 128 * 1024
SOCKET_IO_BYTES = 32 * 1024
TIMING_SAMPLE_TICKS = 18_000


@dataclass
class Outbound:
    data: bytes
    replaceable: bool
    offset: int = 0
    full_snap: dict | None = None


@dataclass
class Peer:
    sock: socket.socket
    session: str
    input: LineBuffer = field(default_factory=LineBuffer)
    output: deque[Outbound] = field(default_factory=deque)
    output_bytes: int = 0
    pending_requests: int = 0
    send_progress_at: float = 0.0
    has_stepped: bool = False
    last_sent_snap: dict | None = None
    deltas_since_keyframe: int = 0


@dataclass
class Pending:
    session: str
    record: dict
    wire_rejection: str | None
    raw_rejected: str | None


class Timing:
    def __init__(self, *, wire_version=VERSION):
        self.wire_version = int(wire_version)
        self.ticks = 0
        self.cost_s = 0.0
        self.cost_samples = deque(maxlen=TIMING_SAMPLE_TICKS)
        self.max_debt_s = 0.0
        self.backlog_ticks = 0
        self.window_debt_s = 0.0
        self.windows = deque(maxlen=TIMING_SAMPLE_TICKS // TICK_HZ)
        self.wire_keyframes = 0
        self.wire_deltas = 0
        self.wire_bytes_sent = 0
        self.wire_full_equiv_bytes = 0

    def add_wire(self, wire_bytes, full_bytes, *, is_delta):
        if is_delta:
            self.wire_deltas += 1
        else:
            self.wire_keyframes += 1
        self.wire_bytes_sent += int(wire_bytes)
        self.wire_full_equiv_bytes += int(full_bytes)

    def wire_summary(self):
        saved = self.wire_full_equiv_bytes - self.wire_bytes_sent
        pct = (100.0 * saved / self.wire_full_equiv_bytes) if self.wire_full_equiv_bytes > 0 else 0.0
        return {
            "wire_version": self.wire_version,
            "keyframes": self.wire_keyframes,
            "deltas": self.wire_deltas,
            "wire_bytes_sent": self.wire_bytes_sent,
            "wire_full_equiv_bytes": self.wire_full_equiv_bytes,
            "wire_bytes_saved_pct": round(pct, 2),
        }

    def add(self, tick, cost_s, debt_s):
        self.ticks += 1
        self.cost_s += cost_s
        self.cost_samples.append(cost_s)
        self.max_debt_s = max(self.max_debt_s, debt_s)
        self.backlog_ticks += debt_s >= SAFETY_TIMEOUT_S
        self.window_debt_s = max(self.window_debt_s, debt_s)
        if self.ticks % TICK_HZ == 0:
            self.windows.append({"end_tick": tick, "max_debt_s": self.window_debt_s})
            self.window_debt_s = 0.0

    def summary(self, elapsed_s, end_tick):
        samples = sorted(self.cost_samples)
        windows = list(self.windows)
        if self.ticks % TICK_HZ:
            windows.append({"end_tick": end_tick, "max_debt_s": self.window_debt_s})
        out = {
            "host": platform.node(),
            "platform": platform.platform(),
            "machine": platform.machine(),
            "cpu_count": os.cpu_count(),
            "ticks": self.ticks,
            "elapsed_s": elapsed_s,
            "step_avg_s": self.cost_s / self.ticks if self.ticks else None,
            "step_p99_s": samples[math.ceil(0.99 * len(samples)) - 1] if samples else None,
            "step_p99_sample_ticks": len(samples),
            "max_debt_s": self.max_debt_s,
            "backlog_ticks": self.backlog_ticks,
            "debt_window_ticks": TICK_HZ,
            "debt_windows": windows,
        }
        if self.wire_keyframes or self.wire_deltas:
            out["wire"] = self.wire_summary()
        return out


class FlightServer:
    def __init__(self, flight, port=0, *, bind_host=HOST, trace=None, stats=None,
                 wire_version=None, async_nl_translator=None, parent_pid: int = 0,
                 director_token: str | None = None):
        self.flight = flight
        self.parent_pid = int(parent_pid or 0)
        self.director_token = director_token if director_token is not None else (os.environ.get("SSV3_DIRECTOR_TOKEN") or None)
        self._director = None
        self.version = int(wire_version) if wire_version is not None else getattr(flight, "protocol_version", VERSION)
        if self.version >= VERSION_V3 and getattr(flight, "protocol_version", VERSION) < VERSION_V2:
            raise ValueError("Wire v=3 requires Simulation protocol_version >= 2")
        self.static_meta = self._build_static_meta() if self.version >= VERSION_V3 else None
        self.async_nl_translator = async_nl_translator
        self._nl_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="nl-bridge") if async_nl_translator is not None else None
        self._nl_futures = deque()
        if async_nl_translator is not None and hasattr(flight, "defer_async_nl"):
            flight.defer_async_nl = True
        self.trace = trace
        self._trace_origin = self._checkpoint_trace_origin() if trace is not None else None
        self.stats = stats
        self.timing = Timing(wire_version=self.version) if stats is not None else None
        self._wire_metrics = Timing(wire_version=self.version)
        self.selector = selectors.DefaultSelector()
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            self.listener.bind((bind_host, port))
            self.listener.listen(MAX_PEERS)
            self.listener.setblocking(False)
            self.selector.register(self.listener, selectors.EVENT_READ)
        except OSError:
            self.listener.close()
            self.selector.close()
            raise
        self.peers = {}
        self.pending = []
        self.disconnected = []
        self.last_refresh_at = None
        self.ship_refresh_at = {}
        self.in_backlog = False
        self.stopping = False

    def wire_stats(self):
        return self._wire_metrics.wire_summary()

    def _checkpoint_trace_origin(self):
        origin = getattr(self.flight, "_trace_checkpoint_origin", None)
        if origin is None:
            return None
        saved, resume_armed = origin
        if self.flight.tick != int(saved.get("tick", 0)):
            return None
        # Limit provenance to the existing save format. Restore consumes neither
        # arbitrary file metadata nor live station/authentication state.
        shape = self.flight.export_checkpoint(continuous=True)
        checkpoint = {key: val for key, val in saved.items() if key in shape}
        if isinstance(checkpoint.get("ships"), dict):
            checkpoint["ships"] = {
                sid: {key: val for key, val in saved_ship.items() if key in shape["ships"][sid]}
                for sid, saved_ship in checkpoint["ships"].items() if sid in shape["ships"]
            }
        operation = checkpoint.get("operation")
        if isinstance(operation, dict) and operation.get("pending"):
            # The restore path only needs to know a decision was interrupted.
            pending = operation["pending"]
            marker = {"action": pending.get("action")} if isinstance(pending, dict) else True
            checkpoint["operation"] = {**operation, "pending": marker}
        return {
            "checkpoint": checkpoint,
            "resume_armed": resume_armed,
            "auth_required": self.flight.pilot.join_token is not None,
        }

    def _build_static_meta(self):
        current = self.flight.snapshot()
        scenario_meta = {k: copy.deepcopy(current[k]) for k in V3_STATIC_SCENARIO_KEYS if k in current}
        if hasattr(self.flight, "mission_brief") and "mission_brief" not in scenario_meta:
            scenario_meta["mission_brief"] = copy.deepcopy(self.flight.mission_brief())
        ships_meta = {}
        if hasattr(self.flight, "ships"):
            for sid in self.flight.ships:
                s_snap = self.flight.snapshot_for(sid)
                ships_meta[sid] = {k: copy.deepcopy(s_snap[k]) for k in V3_STATIC_SHIP_KEYS if k in s_snap}
        else:
            sid = current.get("ship_id", "lab_ship")
            ships_meta[sid] = {k: copy.deepcopy(current[k]) for k in V3_STATIC_SHIP_KEYS if k in current}
        return {"scenario": scenario_meta, "ships": ships_meta}

    def _stamp_v(self, record):
        if record.get("v") == self.version:
            return record
        return {**record, "v": self.version}

    @property
    def address(self):
        return self.listener.getsockname()

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        for peer in tuple(self.peers.values()):
            self._drop(peer)
        if self._nl_executor is not None:
            self._nl_executor.shutdown(wait=False, cancel_futures=True)
        self.selector.close()
        self.listener.close()

    def _run_nl_job(self, prompt, context):
        return self.async_nl_translator(prompt, context)

    def _submit_nl_jobs(self):
        jobs = getattr(self.flight, "pending_nl_jobs", None)
        if not jobs or self._nl_executor is None:
            return
        nl_advisor = getattr(self.async_nl_translator, "advisor_name", "nl_bridge")
        while jobs:
            job = jobs.pop(0)
            if len(self._nl_futures) >= 8:
                self.pending.append(Pending(
                    job["session"],
                    {
                        "v": self.flight.protocol_version, "type": "nl_result",
                        "epoch": self.flight.epoch, "session": job["session"],
                        "seq": job["seq"], "ship_id": job["ship_id"],
                        "prompt": job["prompt"], "actions": None, "error": "nl_queue_full",
                        "advisor": nl_advisor,
                    },
                    None, None,
                ))
                continue
            fut = self._nl_executor.submit(self._run_nl_job, job["prompt"], job["context"])
            self._nl_futures.append((job, fut))

    def _collect_nl_results(self):
        if not self._nl_futures:
            return
        nl_advisor = getattr(self.async_nl_translator, "advisor_name", "nl_bridge")
        remaining = deque()
        while self._nl_futures:
            job, fut = self._nl_futures.popleft()
            if not fut.done():
                remaining.append((job, fut))
                continue
            actions, error = None, None
            try:
                actions = fut.result()
            except ValueError as err:
                error = str(err)
            except Exception:
                error = "nl_bridge_internal_error"
            self.pending.append(Pending(
                job["session"],
                {
                    "v": self.flight.protocol_version, "type": "nl_result",
                    "epoch": self.flight.epoch, "session": job["session"],
                    "seq": job["seq"], "ship_id": job["ship_id"],
                    "prompt": job["prompt"], "actions": actions, "error": error,
                    "advisor": nl_advisor,
                },
                None, None,
            ))
        self._nl_futures = remaining

    def _parent_alive(self) -> bool:
        if self.parent_pid <= 0:
            return True
        if os.getppid() == 1:
            return False
        try:
            os.kill(self.parent_pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True

    def stop(self):
        self.stopping = True

    def run(self, max_ticks=None):
        started = time.monotonic()
        starting_tick = self.flight.tick
        wall_step = 0
        try:
            while not self.stopping:
                wall_step += 1
                deadline = started + wall_step / TICK_HZ
                while True:
                    wait_s = max(0.0, deadline - time.monotonic())
                    self._poll(wait_s)
                    now = time.monotonic()
                    if now >= deadline or self.stopping:
                        break
                if not self.stopping:
                    if self.parent_pid > 0 and wall_step % 30 == 0:
                        if not self._parent_alive():
                            self.stop()
                            break
                    self._advance(now, now - deadline)
                    if max_ticks is not None and (self.flight.tick - starting_tick) >= max_ticks:
                        self._poll(0)
                        break
        finally:
            if self.stats is not None:
                report = self.timing.summary(time.monotonic() - started, self.flight.tick)
                json.dump(report, self.stats, indent=2, allow_nan=False)
                self.stats.write("\n")

    def _poll(self, timeout):
        for key, mask in self.selector.select(timeout):
            peer = key.data
            if peer is None:
                self._accept()
                continue
            if mask & selectors.EVENT_READ:
                self._read(peer)
            if mask & selectors.EVENT_WRITE and peer.session in self.peers:
                self._flush(peer)

    def _accept(self):
        for _ in range(MAX_PEERS):
            try:
                sock, _address = self.listener.accept()
            except BlockingIOError:
                return
            if len(self.peers) >= MAX_PEERS:
                sock.close()
                continue
            sock.setblocking(False)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, SOCKET_IO_BYTES)
            peer = Peer(sock, uuid.uuid4().hex)
            self.peers[peer.session] = peer
            self.selector.register(sock, selectors.EVENT_READ, peer)
            current = self.flight.snapshot()
            hello = {
                **{key: current[key] for key in ("epoch", "tick", "revision", "fixture", "seed")},
                "v": self.version, "type": "hello", "session": peer.session, "role": "observer",
            }
            if self.version >= 2:
                hello["held_seats"] = []
                hello["enabled_seats"] = current.get("enabled_seats", ["helm"])
                hello["solo_mode"] = current.get("solo_mode", True)
                hello["auth_required"] = bool(getattr(self.flight.pilot, "join_token", None))
            if self.version >= VERSION_V3:
                hello["keyframe_interval"] = KEYFRAME_INTERVAL
                hello["static_meta"] = self.static_meta
                if hasattr(self.flight, "squadron_state_for"):
                    hello["squadron_state"] = self.flight.squadron_state_for(None, None)
            self._queue(peer, hello)
            self._queue_view(peer, current, replaceable=False)

    def _on_director_sim_replaced(self, new_sim):
        self.flight = new_sim
        if self.version >= VERSION_V3:
            self.static_meta = self._build_static_meta()

    def _get_director(self):
        from .simulation import Simulation

        if self._director is None and isinstance(self.flight, Simulation):
            from .creation.director import SimulationLiveDirector

            self._director = SimulationLiveDirector(
                self.flight,
                mode_label="standalone_simulation",
                allow_scenario_switch=False,
                on_sim_replaced=self._on_director_sim_replaced,
            )
        return self._director

    def _handle_director_packet(self, peer, record):
        seq = record.get("seq", 0)
        tok_in = str(record.get("director_token") or "")
        if not self.director_token or not secrets.compare_digest(tok_in, str(self.director_token)):
            self._queue(peer, {
                "v": self.version,
                "type": "ack",
                "epoch": self.flight.epoch,
                "session": peer.session,
                "seq": seq,
                "request_type": "director",
                "status": "denied",
                "reason": "director_admin_token_required",
            })
            return
        from .creation.director import dispatch_director_api

        method = str(record.get("method") or "GET").upper()
        path = str(record.get("path") or "/api/v2/admin/director/state")
        payload_in = record.get("payload") if isinstance(record.get("payload"), dict) else {}
        principal_id = str(record.get("principal_id") or "web_admin")
        res = dispatch_director_api(
            method,
            path,
            payload_in,
            director=self._get_director(),
            is_admin=True,
            admin_principal_id=principal_id,
        )
        code, dir_payload = res if res is not None else (404, {"ok": False, "error": "unknown_director_route"})
        self._queue(peer, {
            "v": self.version,
            "type": "ack",
            "epoch": self.flight.epoch,
            "session": peer.session,
            "seq": seq,
            "request_type": "director",
            "status": "accepted",
            "http_status": int(code),
            "director_payload": dir_payload,
        })
        if method != "GET":
            if self.version >= VERSION_V3:
                self.static_meta = self._build_static_meta()
            current = self.flight.snapshot()
            for p in tuple(self.peers.values()):
                self._queue_view(p, current, replaceable=False)

    def _read(self, peer):
        remaining = SOCKET_IO_BYTES
        try:
            while remaining:
                data = peer.sock.recv(min(8192, remaining))
                if not data:
                    self._drop(peer)
                    return
                remaining -= len(data)
                for record, raw in peer.input.feed(data):
                    if isinstance(record, dict) and record.get("type") == "director":
                        self._handle_director_packet(peer, record)
                        continue
                    peer.pending_requests += 1
                    if peer.pending_requests > MAX_PENDING_REQUESTS:
                        self._drop(peer)
                        return
                    reason = invalid_command_reason(record, version=self.version)
                    raw_rejected = raw if self.trace is not None and reason is not None else None
                    if reason is not None:
                        invalid = invalid_command_for_simulation(record, reason, version=self.version)
                        if invalid is not None:
                            record, reason = invalid, None
                        else:
                            record = {"seq": request_sequence(record), "type": request_type(record, version=self.version)}
                    self.pending.append(Pending(peer.session, record, reason, raw_rejected))
        except BlockingIOError:
            return
        except (FrameError, OSError):
            self._drop(peer)

    def _queue(self, peer, record, *, replaceable=False, full_snap=None):
        data = send_frame(record)
        had_output = bool(peer.output)
        if record["type"] in ("snapshot", "snapshot_delta"):
            for queued in peer.output:
                if queued.replaceable and queued.offset == 0:
                    peer.output.remove(queued)
                    peer.output_bytes -= len(queued.data)
                    break
        if peer.output_bytes + len(data) > MAX_QUEUED_BYTES:
            self._drop(peer)
            return
        peer.output.append(Outbound(data, replaceable, full_snap=full_snap))
        peer.output_bytes += len(data)
        if not had_output:
            peer.send_progress_at = time.monotonic()
            self.selector.modify(peer.sock, selectors.EVENT_READ | selectors.EVENT_WRITE, peer)

    def _queue_view(self, peer, current, *, replaceable=False):
        view = self._view(peer, current)
        if self.version < VERSION_V3:
            self._queue(peer, view, replaceable=replaceable)
            return
        # Remove any unsent replaceable snapshot BEFORE resolving committed delta baseline.
        for queued in peer.output:
            if queued.replaceable and queued.offset == 0:
                peer.output.remove(queued)
                peer.output_bytes -= len(queued.data)
                break
        base_snap = peer.last_sent_snap
        for queued in reversed(peer.output):
            if queued.full_snap is not None:
                base_snap = queued.full_snap
                break
        wire_target = strip_static_snapshot(view, self.static_meta)
        if "mission_status" not in wire_target and hasattr(self.flight, "mission_status_for"):
            wire_target["mission_status"] = self.flight.mission_status_for(wire_target.get("ship_id"))
        wire_target["v"] = self.version
        key_rec = make_v3_keyframe(wire_target)
        key_raw_len = len(json.dumps(key_rec, allow_nan=False, separators=(",", ":")).encode("utf-8")) + 1
        full_len = len(json.dumps(view, separators=(",", ":"), allow_nan=False).encode("utf-8")) + 1
        force_key = (
            base_snap is None
            or base_snap.get("ship_id") != wire_target.get("ship_id")
            or base_snap.get("sector_id") != wire_target.get("sector_id")
            or base_snap.get("loadout_id") != wire_target.get("loadout_id")
            or (peer.deltas_since_keyframe >= KEYFRAME_INTERVAL and key_raw_len <= MAX_LINE_BYTES)
        )
        if not force_key:
            delta_rec = make_v3_delta(base_snap, wire_target)
            delta_bytes = send_frame(delta_rec)
            if len(delta_bytes) < key_raw_len or key_raw_len > MAX_LINE_BYTES:
                rec, data, is_delta = delta_rec, delta_bytes, True
                peer.deltas_since_keyframe += 1
            else:
                rec, data, is_delta = key_rec, send_frame(key_rec), False
                peer.deltas_since_keyframe = 0
        else:
            rec, data, is_delta = key_rec, send_frame(key_rec), False
            peer.deltas_since_keyframe = 0

        self._wire_metrics.add_wire(len(data), full_len, is_delta=is_delta)
        if self.timing is not None:
            self.timing.add_wire(len(data), full_len, is_delta=is_delta)

        had_output = bool(peer.output)
        if peer.output_bytes + len(data) > MAX_QUEUED_BYTES:
            self._drop(peer)
            return
        peer.output.append(Outbound(data, replaceable, full_snap=wire_target))
        peer.output_bytes += len(data)
        if not had_output:
            peer.send_progress_at = time.monotonic()
            self.selector.modify(peer.sock, selectors.EVENT_READ | selectors.EVENT_WRITE, peer)

    def _flush(self, peer):
        remaining = SOCKET_IO_BYTES
        try:
            while peer.output and remaining:
                queued = peer.output[0]
                buffer = memoryview(queued.data)[queued.offset:queued.offset + remaining]
                sent = peer.sock.send(buffer)
                if not sent:
                    self._drop(peer)
                    return
                peer.send_progress_at = time.monotonic()
                remaining -= sent
                queued.offset += sent
                if queued.offset == len(queued.data):
                    peer.output.popleft()
                    peer.output_bytes -= len(queued.data)
                    if queued.full_snap is not None:
                        peer.last_sent_snap = queued.full_snap
        except BlockingIOError:
            return
        except OSError:
            self._drop(peer)
            return
        if not peer.output:
            self.selector.modify(peer.sock, selectors.EVENT_READ, peer)

    def _drop(self, peer):
        self.selector.unregister(peer.sock)
        peer.sock.close()
        del self.peers[peer.session]
        self.pending = [pending for pending in self.pending if pending.session != peer.session]
        if peer.has_stepped:
            self.disconnected.append(peer.session)

    def _view(self, peer, current):
        if self.version >= 2:
            base = current
            if "fleet" in current and hasattr(self.flight, "peer_ship"):
                bound_sid = self.flight.peer_ship(peer.session)
                base = dict(current["fleet"].get(bound_sid, current))
            elif "fleet" in current:
                base = dict(current)
                base.pop("fleet", None)
            held = self.flight.held_seats_for(peer.session) if hasattr(self.flight, "held_seats_for") else self.flight.pilot.held_seats(peer.session)
            role = "pilot" if "helm" in held else (held[0] if held else "observer")
            draft = self.flight.draft_for(peer.session, base) if hasattr(self.flight, "draft_for") else (
                self.flight.draft_plans.get(peer.session) if hasattr(self.flight, "draft_plans") else base.get("draft_plan")
            )
            out = {**base, "v": self.version, "session": peer.session, "role": role, "held_seats": held, "draft_plan": draft}
            if "squadron_state" in out and isinstance(out["squadron_state"], dict) and hasattr(self.flight, "session_ready"):
                sq = dict(out["squadron_state"])
                sq["you_ready"] = bool(self.flight.session_ready.get(peer.session, False))
                out["squadron_state"] = sq
            return out
        role = "pilot" if self.flight.owner == peer.session else "observer"
        return {**current, "session": peer.session, "role": role}

    def _step_once(self, now, debt_s, pending, commands, disconnected, wall_expired, backlog, *, force_urgent=False):
        if self._director is not None and self._director.paused and not commands and not disconnected:
            return
        started = time.perf_counter() if self.timing is not None else None
        acks, events = self.flight.step(commands, disconnected, wall_expired=wall_expired, backlog=backlog)
        tick = self.flight.tick
        if self.timing is not None:
            self.timing.add(tick, time.perf_counter() - started, debt_s)
        if hasattr(self.flight, "last_refresh_ticks"):
            for sid, lrt in self.flight.last_refresh_ticks().items():
                if lrt is None:
                    self.ship_refresh_at.pop(sid, None)
                elif lrt == tick:
                    self.ship_refresh_at[sid] = now
            primary_sid = getattr(self.flight, "primary_ship_id", "lab_ship")
            self.last_refresh_at = self.ship_refresh_at.get(primary_sid)
        else:
            if self.flight.last_refresh_tick is None:
                self.last_refresh_at = None
            elif self.flight.last_refresh_tick == tick:
                self.last_refresh_at = now

        urgent = force_urgent or bool(events) or any(
            ack["status"] == "denied" or ack["request_type"] not in ("input",)
            for ack in acks
        ) or any(item.wire_rejection is not None for item in pending)
        publish = urgent or tick % PUBLICATION_TICKS == 0
        current = self.flight.snapshot() if publish or self.trace is not None else None
        acks_by_session = {}
        for ack in acks:
            acks_by_session.setdefault(ack.get("session"), deque()).append(ack)
        wire_acks = []
        for item in pending:
            if item.wire_rejection is None:
                if item.record.get("type") == "nl_result":
                    continue
                queue = acks_by_session.get(item.session)
                if not queue:
                    continue
                ack = queue.popleft()
            else:
                ack = {
                    "v": self.version, "type": "ack", "epoch": self.flight.epoch, "session": item.session,
                    "seq": item.record["seq"], "request_type": item.record["type"], "tick": tick,
                    "revision": current["revision"], "status": "denied", "reason": item.wire_rejection,
                }
                wire_acks.append(ack)
            peer = self.peers.get(item.session)
            if peer is not None:
                self._queue(peer, self._stamp_v(ack))
        for sess, remaining in acks_by_session.items():
            peer = self.peers.get(sess)
            if peer is not None:
                for ack in remaining:
                    self._queue(peer, self._stamp_v(ack))
        has_fleet = len(getattr(self.flight, "ships", ())) > 1 and hasattr(self.flight, "peer_ship")
        for event in events:
            ev_ship = event.get("ship_id")
            is_global = event.get("visibility") == "global"
            for peer in tuple(self.peers.values()):
                if not has_fleet or is_global or ev_ship is None or self.flight.peer_ship(peer.session) == ev_ship:
                    self._queue(peer, self._stamp_v(event))
        if publish:
            for peer in tuple(self.peers.values()):
                self._queue_view(peer, current, replaceable=not urgent)

        if self.trace is not None:
            rejected = [{"session": item.session, "raw": item.raw_rejected}
                        for item in pending if item.raw_rejected is not None]
            trace_wall = bool(wall_expired)
            row = {
                "tick": tick, "monotonic_s": now, "debt_s": debt_s, "commands": commands,
                "disconnected": disconnected, "wall_expired": trace_wall, "backlog": backlog,
                "acks": acks, "wire_acks": wire_acks, "rejected": rejected, "events": events,
                "snapshot": current,
            }
            if isinstance(wall_expired, (set, list, tuple)):
                row["wall_expired_ships"] = sorted(wall_expired)
            if self.version >= 2:
                row["ceiling"] = getattr(self.flight, "ceiling", 1.0)
                if getattr(self.flight, "defer_async_nl", False):
                    row["defer_async_nl"] = True
                if getattr(self.flight, "comms_delay", False):
                    row["comms_delay"] = True
                    row["comms_scale_mps"] = getattr(self.flight, "comms_scale_mps", 15000.0)
                if hasattr(self.flight, "primary_ship") and getattr(self.flight.primary_ship.systems, "loadout_id", "standard") != "standard":
                    row["loadout_id"] = self.flight.primary_ship.systems.loadout_id
            if self._trace_origin is not None:
                row["checkpoint_origin"] = self._trace_origin
            self.trace.write(json.dumps(row, allow_nan=False, separators=(",", ":")) + "\n")
            self._trace_origin = None

    def _advance(self, now, debt_s, *, wall_expired=None, backlog=None):
        self._collect_nl_results()
        for peer in tuple(self.peers.values()):
            if peer.output and now - peer.send_progress_at >= STALL_TIMEOUT_S:
                self._drop(peer)

        pending, self.pending = self.pending, []
        disconnected, self.disconnected = self.disconnected, []
        for peer in self.peers.values():
            peer.has_stepped = True
            peer.pending_requests = 0
        commands = [(item.session, item.record) for item in pending if item.wire_rejection is None]
        if wall_expired is None:
            if len(getattr(self.flight, "ships", ())) > 1:
                wall_expired = sorted(sid for sid, ts in self.ship_refresh_at.items() if now - ts >= SAFETY_TIMEOUT_S)
            else:
                wall_expired = self.last_refresh_at is not None and now - self.last_refresh_at >= SAFETY_TIMEOUT_S
        if backlog is None:
            backlog = debt_s >= SAFETY_TIMEOUT_S
        if backlog and not self.in_backlog:
            print(f"flight lab backlog {debt_s * 1000:.1f} ms at tick {self.flight.tick + 1}",
                  file=sys.stderr, flush=True)
        self.in_backlog = backlog
        self._step_once(now, debt_s, pending, commands, disconnected, wall_expired, backlog)
        self._submit_nl_jobs()
        sector = getattr(self.flight, "sector", None)
        if not getattr(self, "_playback_mode", False) and sector is not None and sector.cruise_rate > 1:
            extra = sector.cruise_rate - 1
            for idx in range(extra):
                if sector.cruise_rate <= 1 or self.stopping or getattr(self.flight, "finished", False):
                    break
                self._step_once(now, 0.0, (), [], [], False, False, force_urgent=(idx == extra - 1))


def main():
    from contextlib import ExitStack

    from .balance import VALID_DIFFICULTIES
    from .engine import Flight
    from .nl_bridge import create_nl_translator
    from .simulation import Simulation

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=0, help="loopback port, or 0 for an OS-assigned port")
    parser.add_argument("--bind", default=HOST, help="bind address (defaults to 127.0.0.1)")
    parser.add_argument("--join-token", help="session auth token (required when binding beyond 127.0.0.1)")
    parser.add_argument("--scenario", "--fixture", dest="scenario", default="flight_lab_01")
    parser.add_argument("--hull", help="optional declarative hull manifest ID (e.g. lab_courier, heavy_tug, corvette_escort, kestrel_recon, morrigan_patrol, bastion_gunship)")
    parser.add_argument("--loadout", help="optional drydock loadout preset (e.g. standard, aux_fuel_tank, cargo_pod, jammer_pod, heavy_rail, torp_salvo_rack)")
    parser.add_argument("--sector-save", help="optional JSON checkpoint output path for sector saves")
    parser.add_argument("--load-save", help="resume from a previously saved sector checkpoint JSON")
    parser.add_argument("--seed", type=int)
    parser.add_argument("--difficulty", choices=VALID_DIFFICULTIES, default="spacer", help="combat/stealth/economy difficulty preset")
    parser.add_argument("--attribute-pack", default=None, help="optional Creation Suite attribute override pack ID (content/attributes/<id>.json)")
    parser.add_argument("--crew", action="store_true", help="enforce one seat per connected session")
    parser.add_argument("--ceiling", type=float, default=1.0, help="fraction of rated main drive available")
    parser.add_argument("--wire-v3", action="store_true", help="enable Horizon Wire v=3 static hello + keyframe/delta streaming")
    parser.add_argument("--comms-delay", action="store_true", help="enable distance-scaled comms light delay and planetoid occlusion")
    parser.add_argument("--nl-provider", choices=["http", "antigravity"], default="http", help="advisory ShipOS ask provider")
    parser.add_argument("--nl-backend", choices=["gemini", "local_openai", "litert"], default="gemini", help="Antigravity SDK backend")
    parser.add_argument("--nl-endpoint", help="optional loopback local-LLM endpoint URL for advisory ShipOS ask")
    parser.add_argument("--nl-model", default=None, help="model name for local-LLM or Antigravity advisory endpoint")
    parser.add_argument("--nl-litert-model", help="local .litertlm checkpoint path when using --nl-backend litert")
    parser.add_argument("--nl-vertex", action="store_true", help="use Gemini Enterprise Agent Platform (Vertex AI)")
    parser.add_argument("--nl-timeout", type=float, default=3.0, help="timeout (s) for advisory translator")
    parser.add_argument("--allow-remote-nl", action="store_true", help="explicitly permit non-loopback nl_bridge endpoint")
    parser.add_argument("--trace", help="write a replayable JSON Lines record per tick")
    parser.add_argument("--stats", help="write a timing summary at shutdown")
    parser.add_argument("--ready-file", help="atomically write JSON readiness payload once bound")
    parser.add_argument("--parent-pid", type=int, default=0, help="exit cleanly if embedding parent PID disappears")
    parser.add_argument("--ticks", type=int, help="stop after this many simulation ticks")
    args = parser.parse_args()
    if args.ticks is not None and args.ticks < 1:
        parser.error("--ticks must be positive")
    if args.bind != HOST and not args.join_token:
        parser.error("--join-token is required when binding beyond 127.0.0.1")

    if args.load_save:
        flight = Simulation.from_checkpoint(args.load_save, solo_mode=not args.crew, join_token=args.join_token)
        flight.sector_save_path = args.sector_save
    elif args.scenario == "flight_lab_01" and args.bind == HOST and not args.crew and not args.join_token and args.seed is None and not args.hull and not args.loadout and not args.wire_v3 and args.difficulty == "spacer" and not args.attribute_pack:
        flight = Flight(ceiling=args.ceiling)
    else:
        flight = Simulation(
            scenario_id=args.scenario,
            ceiling=args.ceiling,
            seed=args.seed,
            solo_mode=not args.crew,
            join_token=args.join_token,
            hull_id=args.hull,
            loadout_id=args.loadout,
            sector_save_path=args.sector_save,
            comms_delay=args.comms_delay,
            difficulty=args.difficulty,
            attribute_pack=args.attribute_pack,
        )

    nl_translator = create_nl_translator(
        provider=args.nl_provider,
        endpoint=args.nl_endpoint,
        model=args.nl_model,
        timeout_s=args.nl_timeout,
        allow_remote=args.allow_remote_nl,
        backend=args.nl_backend,
        litert_model_path=args.nl_litert_model,
        vertex=args.nl_vertex,
    ) if (args.nl_endpoint or args.nl_provider == "antigravity") else None

    with ExitStack() as resources:
        trace = resources.enter_context(open(args.trace, "w", encoding="utf-8", buffering=1024 * 1024)) if args.trace else None
        stats = resources.enter_context(open(args.stats, "w", encoding="utf-8")) if args.stats else None
        server = resources.enter_context(
            FlightServer(flight, args.port, bind_host=args.bind, trace=trace, stats=stats,
                         wire_version=VERSION_V3 if args.wire_v3 else None,
                         async_nl_translator=nl_translator,
                         parent_pid=args.parent_pid)
        )
        signal.signal(signal.SIGTERM, lambda *_: server.stop())
        signal.signal(signal.SIGINT, lambda *_: server.stop())
        host, port = server.address
        ready_payload = {"host": host, "port": port, "pid": os.getpid(), "v": server.version, "scenario": args.scenario}
        if args.ready_file:
            rf = Path(args.ready_file).resolve()
            rf.parent.mkdir(parents=True, exist_ok=True)
            tmp_rf = rf.with_name(f".{rf.name}.{os.getpid()}.tmp")
            tmp_rf.write_text(json.dumps(ready_payload), encoding="utf-8")
            os.replace(tmp_rf, rf)
        print(json.dumps({"host": host, "port": port, "v": server.version, "scenario": args.scenario}), flush=True)
        server.run(args.ticks)


if __name__ == "__main__":
    main()
