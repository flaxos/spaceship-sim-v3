"""Run the authoritative flight lab on one nonblocking loopback listener."""

import argparse
from collections import deque
from dataclasses import dataclass, field
import json
import math
import os
import platform
import selectors
import signal
import socket
import sys
import time
import uuid

from .wire import (
    FrameError,
    LineBuffer,
    VERSION,
    invalid_command_for_simulation,
    invalid_command_reason,
    request_sequence,
    request_type,
    send_frame,
)


HOST = "127.0.0.1"
TICK_HZ = 60
PUBLICATION_TICKS = 3
SAFETY_TIMEOUT_S = 0.250
STALL_TIMEOUT_S = 1.0
MAX_PEERS = 8
MAX_PENDING_REQUESTS = 128
MAX_QUEUED_BYTES = 128 * 1024
SOCKET_IO_BYTES = 32 * 1024
TIMING_SAMPLE_TICKS = 18_000


@dataclass
class Outbound:
    data: bytes
    replaceable: bool
    offset: int = 0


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


@dataclass
class Pending:
    session: str
    record: dict
    wire_rejection: str | None
    raw_rejected: str | None


class Timing:
    def __init__(self):
        self.ticks = 0
        self.cost_s = 0.0
        self.cost_samples = deque(maxlen=TIMING_SAMPLE_TICKS)
        self.max_debt_s = 0.0
        self.backlog_ticks = 0
        self.window_debt_s = 0.0
        self.windows = deque(maxlen=TIMING_SAMPLE_TICKS // TICK_HZ)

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
        return {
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


class FlightServer:
    def __init__(self, flight, port=0, *, bind_host=HOST, trace=None, stats=None):
        self.flight = flight
        self.version = getattr(flight, "protocol_version", VERSION)
        self.trace = trace
        self.stats = stats
        self.timing = Timing() if stats is not None else None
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

    @property
    def address(self):
        return self.listener.getsockname()

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        for peer in tuple(self.peers.values()):
            self._drop(peer)
        self.selector.close()
        self.listener.close()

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
            self._queue(peer, hello)
            self._queue(peer, self._view(peer, current))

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

    def _queue(self, peer, record, *, replaceable=False):
        data = send_frame(record)
        had_output = bool(peer.output)
        if record["type"] == "snapshot":
            for queued in peer.output:
                if queued.replaceable and queued.offset == 0:
                    peer.output.remove(queued)
                    peer.output_bytes -= len(queued.data)
                    break
        if peer.output_bytes + len(data) > MAX_QUEUED_BYTES:
            self._drop(peer)
            return
        peer.output.append(Outbound(data, replaceable))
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
            return {**base, "session": peer.session, "role": role, "held_seats": held, "draft_plan": draft}
        role = "pilot" if self.flight.owner == peer.session else "observer"
        return {**current, "session": peer.session, "role": role}

    def _step_once(self, now, debt_s, pending, commands, disconnected, wall_expired, backlog, *, force_urgent=False):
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
        engine_acks = iter(acks)
        wire_acks = []
        for item in pending:
            if item.wire_rejection is None:
                ack = next(engine_acks)
            else:
                ack = {
                    "v": self.version, "type": "ack", "epoch": self.flight.epoch, "session": item.session,
                    "seq": item.record["seq"], "request_type": item.record["type"], "tick": tick,
                    "revision": current["revision"], "status": "denied", "reason": item.wire_rejection,
                }
                wire_acks.append(ack)
            peer = self.peers.get(item.session)
            if peer is not None:
                self._queue(peer, ack)
        has_fleet = len(getattr(self.flight, "ships", ())) > 1 and hasattr(self.flight, "peer_ship")
        for event in events:
            ev_ship = event.get("ship_id")
            is_global = event.get("visibility") == "global"
            for peer in tuple(self.peers.values()):
                if not has_fleet or is_global or ev_ship is None or self.flight.peer_ship(peer.session) == ev_ship:
                    self._queue(peer, event)
        if publish:
            for peer in tuple(self.peers.values()):
                self._queue(peer, self._view(peer, current), replaceable=not urgent)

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
            self.trace.write(json.dumps(row, allow_nan=False, separators=(",", ":")) + "\n")

    def _advance(self, now, debt_s, *, wall_expired=None, backlog=None):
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
        sector = getattr(self.flight, "sector", None)
        if not getattr(self, "_playback_mode", False) and sector is not None and sector.cruise_rate > 1:
            extra = sector.cruise_rate - 1
            for idx in range(extra):
                if sector.cruise_rate <= 1 or self.stopping or getattr(self.flight, "finished", False):
                    break
                self._step_once(now, 0.0, (), [], [], False, False, force_urgent=(idx == extra - 1))


def main():
    from contextlib import ExitStack

    from .engine import Flight
    from .simulation import Simulation

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=0, help="loopback port, or 0 for an OS-assigned port")
    parser.add_argument("--bind", default=HOST, help="bind address (defaults to 127.0.0.1)")
    parser.add_argument("--join-token", help="session auth token (required when binding beyond 127.0.0.1)")
    parser.add_argument("--scenario", "--fixture", dest="scenario", default="flight_lab_01")
    parser.add_argument("--hull", help="optional declarative hull manifest ID (e.g. lab_courier, heavy_tug, corvette_escort)")
    parser.add_argument("--sector-save", help="optional JSON checkpoint output path for sector saves")
    parser.add_argument("--load-save", help="resume from a previously saved sector checkpoint JSON")
    parser.add_argument("--seed", type=int)
    parser.add_argument("--crew", action="store_true", help="enforce one seat per connected session")
    parser.add_argument("--ceiling", type=float, default=1.0, help="fraction of rated main drive available")
    parser.add_argument("--trace", help="write a replayable JSON Lines record per tick")
    parser.add_argument("--stats", help="write a timing summary at shutdown")
    parser.add_argument("--ticks", type=int, help="stop after this many simulation ticks")
    args = parser.parse_args()
    if args.ticks is not None and args.ticks < 1:
        parser.error("--ticks must be positive")
    if args.bind != HOST and not args.join_token:
        parser.error("--join-token is required when binding beyond 127.0.0.1")

    if args.load_save:
        flight = Simulation.from_checkpoint(args.load_save, solo_mode=not args.crew, join_token=args.join_token)
        flight.sector_save_path = args.sector_save
    elif args.scenario == "flight_lab_01" and args.bind == HOST and not args.crew and not args.join_token and args.seed is None and not args.hull:
        flight = Flight(ceiling=args.ceiling)
    else:
        flight = Simulation(
            scenario_id=args.scenario,
            ceiling=args.ceiling,
            seed=args.seed,
            solo_mode=not args.crew,
            join_token=args.join_token,
            hull_id=args.hull,
            sector_save_path=args.sector_save,
        )

    with ExitStack() as resources:
        trace = resources.enter_context(open(args.trace, "w", encoding="utf-8")) if args.trace else None
        stats = resources.enter_context(open(args.stats, "w", encoding="utf-8")) if args.stats else None
        server = resources.enter_context(FlightServer(flight, args.port, bind_host=args.bind, trace=trace, stats=stats))
        signal.signal(signal.SIGTERM, lambda *_: server.stop())
        signal.signal(signal.SIGINT, lambda *_: server.stop())
        host, port = server.address
        print(json.dumps({"host": host, "port": port, "v": server.version, "scenario": args.scenario}), flush=True)
        server.run(args.ticks)


if __name__ == "__main__":
    main()
