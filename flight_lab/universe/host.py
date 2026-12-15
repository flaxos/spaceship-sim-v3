"""Loopback-only nonblocking Persistent Universe host proving unattended no-client ticking (PU-01)."""
from __future__ import annotations

import json
import selectors
import socket
import time
from typing import Any

from .runtime import UniverseRuntime

LOOPBACK = "127.0.0.1"


class PersistentTestHost:
    """Minimal loopback selector host running UniverseRuntime continuously with zero clients."""

    def __init__(self, runtime: UniverseRuntime, *, port: int = 0) -> None:
        self.runtime = runtime
        self.selector = selectors.DefaultSelector()
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.listener.bind((LOOPBACK, port))
        self.listener.listen(16)
        self.listener.setblocking(False)
        self.selector.register(self.listener, selectors.EVENT_READ)
        self.port = int(self.listener.getsockname()[1])
        self._peers: dict[socket.socket, bytearray] = {}
        self._closed = False

    def poll_once(self, *, timeout_s: float = 0.005, max_steps: int = 12) -> dict[str, Any]:
        """Poll loopback sockets and advance runtime toward live monotonic clock even with 0 peers."""
        for key, _mask in self.selector.select(timeout=timeout_s):
            sock = key.fileobj
            if sock is self.listener:
                try:
                    conn, _addr = self.listener.accept()
                    conn.setblocking(False)
                    self.selector.register(conn, selectors.EVENT_READ)
                    self._peers[conn] = bytearray()
                    self._read_peer(conn)
                except OSError:
                    pass
            else:
                self._read_peer(sock)
        return self.runtime.step_live(max_steps=max_steps)

    def _read_peer(self, conn: socket.socket) -> None:
        buf = self._peers.get(conn)
        if buf is None:
            return
        try:
            chunk = conn.recv(8192)
        except BlockingIOError:
            return
        except OSError:
            chunk = b""
        if not chunk:
            self._drop_peer(conn)
            return
        buf.extend(chunk)
        while b"\n" in buf:
            idx = buf.index(b"\n")
            line = bytes(buf[:idx]).strip()
            del buf[: idx + 1]
            if not line:
                continue
            try:
                msg = json.loads(line.decode("utf-8"))
                if isinstance(msg, dict) and msg.get("type") == "snapshot":
                    snap = self.runtime.snapshot_for(msg.get("principal_id"), str(msg.get("ship_id", "")))
                    resp = {"ok": snap is not None, "snapshot": snap} if snap is not None else {"ok": False, "reason": "not_visible"}
                elif isinstance(msg, dict):
                    resp = self.runtime.dispatch(msg)
                else:
                    resp = {"status": "denied", "reason": "invalid_message"}
            except (UnicodeDecodeError, json.JSONDecodeError):
                resp = {"status": "denied", "reason": "malformed_json"}
            try:
                conn.sendall((json.dumps(resp, separators=(",", ":")) + "\n").encode("utf-8"))
            except OSError:
                self._drop_peer(conn)
                return

    def _drop_peer(self, conn: socket.socket) -> None:
        try:
            self.selector.unregister(conn)
        except Exception:
            pass
        try:
            conn.close()
        except OSError:
            pass
        self._peers.pop(conn, None)

    def run_for(self, wall_seconds: float) -> int:
        deadline = time.monotonic() + float(wall_seconds)
        total_steps = 0
        while time.monotonic() < deadline and not self._closed:
            res = self.poll_once(timeout_s=0.004, max_steps=12)
            total_steps += int(res.get("steps", 0))
        return total_steps

    def close(self) -> None:
        self._closed = True
        for conn in list(self._peers.keys()):
            self._drop_peer(conn)
        try:
            self.selector.unregister(self.listener)
        except Exception:
            pass
        try:
            self.listener.close()
        except OSError:
            pass
        self.selector.close()
