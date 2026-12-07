"""Standalone ShipOS terminal client using the exact wire v2 loopback session."""
import argparse
import json
import socket
import sys

from .wire import LineBuffer, VERSION_V2, send_frame


class ShipOSClient:
    def __init__(self, host, port, token=None, timeout=2.0):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.settimeout(timeout)
        self.buf = LineBuffer()
        self.epoch = None
        self.session = None
        self.seq = 0
        self.latest = None
        self.events = []
        self.acks = []
        self._pump_until(lambda: self.latest is not None)
        if token:
            self.send_auth(token)

    def close(self):
        self.sock.close()

    def _pump_once(self):
        data = self.sock.recv(8192)
        if not data:
            raise ConnectionError("server closed connection")
        for record, _ in self.buf.feed(data):
            kind = record["type"]
            if kind == "hello":
                self.epoch = record["epoch"]
                self.session = record["session"]
            elif kind == "snapshot":
                self.latest = record
            elif kind == "ack":
                self.acks.append(record)
            elif kind == "event":
                self.events.append(record)

    def _pump_until(self, pred):
        while not pred():
            self._pump_once()

    def send_auth(self, token):
        self.seq += 1
        self.sock.sendall(send_frame({
            "v": VERSION_V2, "type": "auth", "epoch": self.epoch, "session": self.session,
            "seq": self.seq, "seen_tick": self.latest["tick"], "token": token,
        }))
        target = self.seq
        self._pump_until(lambda: any(a["seq"] == target for a in self.acks))
        ack = next(a for a in self.acks if a["seq"] == target)
        if ack["status"] == "denied":
            raise PermissionError(f"auth denied: {ack['reason']}")

    def run_line(self, line):
        self.seq += 1
        req_seq = self.seq
        self.sock.sendall(send_frame({
            "v": VERSION_V2,
            "type": "shipos",
            "epoch": self.epoch,
            "session": self.session,
            "seq": req_seq,
            "seen_tick": self.latest["tick"],
            "line": line,
        }))
        self._pump_until(lambda: any(a["seq"] == req_seq for a in self.acks))
        ack = next(a for a in self.acks if a["seq"] == req_seq)
        # Drain any immediate events/snapshot emitted on the same tick.
        self.sock.settimeout(0.05)
        try:
            while True:
                self._pump_once()
        except TimeoutError:
            pass
        finally:
            self.sock.settimeout(2.0)
        replies = [e for e in self.events if e.get("seq") == req_seq and e.get("reason") == "shipos_reply"]
        return ack, replies[-1] if replies else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--token")
    parser.add_argument("--cmd", action="append", help="execute one non-interactive command and print result")
    args = parser.parse_args()

    client = ShipOSClient(args.host, args.port, token=args.token)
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
