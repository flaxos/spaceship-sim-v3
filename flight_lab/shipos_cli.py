"""Standalone ShipOS terminal client using the exact wire v2 loopback session."""
import argparse
import json
import socket
import sys
import time

from .wire import LineBuffer, VERSION_V2, apply_v3_frame, send_frame


class ShipOSClient:
    def __init__(self, host, port, token=None, timeout=2.0, *, ship_id=None):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.settimeout(timeout)
        self.buf = LineBuffer()
        self.version = VERSION_V2
        self.static_meta = {}
        self.epoch = None
        self.session = None
        self.seq = 0
        self.latest = None
        self._last_rx_at = 0.0
        self.events = []
        self.acks = []
        self._pump_until(lambda: self.latest is not None)
        if token:
            self.send_auth(token)
        if ship_id and self.version >= 2:
            ack, _ = self.send_packet("select_ship", ship_id=ship_id)
            if ack["status"] != "accepted":
                raise ValueError(f"select_ship denied: {ack['reason']}")

    def close(self):
        self.sock.close()

    def _pump_once(self):
        data = self.sock.recv(8192)
        if not data:
            raise ConnectionError("server closed connection")
        for record, _ in self.buf.feed(data):
            kind = record["type"]
            if kind == "hello":
                self.version = int(record.get("v", VERSION_V2))
                self.static_meta = record.get("static_meta", {})
                self.epoch = record["epoch"]
                self.session = record["session"]
            elif kind in ("snapshot", "snapshot_delta"):
                if self.version >= 3:
                    self.latest = apply_v3_frame(self.latest, record, self.static_meta)
                elif kind == "snapshot":
                    self.latest = record
                self._last_rx_at = time.monotonic()
            elif kind == "ack":
                self.acks.append(record)
            elif kind == "event":
                self.events.append(record)

    def _pump_until(self, pred):
        while not pred():
            self._pump_once()

    def poll(self, timeout=0.05):
        """Drain waiting telemetry/events bounded strictly by wall-clock timeout."""
        prev = self.sock.gettimeout()
        deadline = time.monotonic() + max(0.0, float(timeout))
        try:
            while True:
                rem = deadline - time.monotonic()
                if rem <= 0.0:
                    break
                self.sock.settimeout(min(rem, 0.015))
                try:
                    self._pump_once()
                except TimeoutError:
                    break
        finally:
            self.sock.settimeout(prev)
        return self.latest

    def send_auth(self, token):
        self.seq += 1
        self.sock.sendall(send_frame({
            "v": self.version, "type": "auth", "epoch": self.epoch, "session": self.session,
            "seq": self.seq, "seen_tick": self.latest["tick"], "token": token,
        }))
        target = self.seq
        self._pump_until(lambda: any(a["seq"] == target for a in self.acks))
        ack = next(a for a in self.acks if a["seq"] == target)
        if ack["status"] == "denied":
            raise PermissionError(f"auth denied: {ack['reason']}")

    def send_packet(self, kind, **fields):
        self.poll(0.06 if (time.monotonic() - self._last_rx_at) > 0.12 else 0.005)
        self.seq += 1
        req_seq = self.seq
        self.sock.sendall(send_frame({
            "v": self.version, "type": kind, "epoch": self.epoch, "session": self.session,
            "seq": req_seq, "seen_tick": self.latest["tick"], **fields,
        }))
        self._pump_until(lambda: any(a["seq"] == req_seq for a in self.acks))
        ack = next(a for a in self.acks if a["seq"] == req_seq)
        drain_until = time.monotonic() + 0.035
        self.sock.settimeout(0.02)
        try:
            while time.monotonic() < drain_until:
                self._pump_once()
        except (TimeoutError, ConnectionError):
            pass
        finally:
            self.sock.settimeout(2.0)
        replies = [e for e in self.events if e.get("seq") == req_seq and e.get("reason") == "shipos_reply"]
        return ack, replies[-1] if replies else None

    def run_line(self, line):
        return self.send_packet("shipos", line=line)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--token")
    parser.add_argument("--ship", help="initial ship_id to bind in fleet scenarios")
    parser.add_argument("--cmd", action="append", help="execute one non-interactive command and print result")
    args = parser.parse_args()

    client = ShipOSClient(args.host, args.port, token=args.token, ship_id=args.ship)
    try:
        if args.cmd:
            for line in args.cmd:
                ack, reply = client.run_line(line)
                print(json.dumps({"ack": ack, "reply": reply}, indent=2))
            return 0
        print(f"ShipOS connected to {args.host}:{args.port} (session {client.session[:8]})")
        while True:
            try:
                line = input("shipos> ")
            except EOFError:
                break
            if line.strip().lower() in ("exit", "quit"):
                break
            if not line.strip():
                continue
            ack, reply = client.run_line(line)
            if reply and reply.get("text"):
                print(reply["text"])
            else:
                print(f"[{ack['status']}] {ack['reason']}")
        return 0
    finally:
        client.close()


if __name__ == "__main__":
    sys.exit(main())
