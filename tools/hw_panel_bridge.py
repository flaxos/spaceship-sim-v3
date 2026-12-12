"""Zero-dependency USB/Serial/MIDI/Macro Hardware Panel Bridge (Sprint 45 / ADR-049).

Translates physical switchboard events (stdin NDJSON, serial/TTY line stream,
or automated --simulate-script) into capability-scoped /ws/v1/stream RPC actions
while streaming real-time LED/annunciator feedback back to the hardware controller.
"""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import sys
import time
from typing import Any

from flight_lab.wire import apply_dict_delta
from flight_lab.ws_client import AsyncWsClient

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PROFILE_PATH = ROOT / "docs" / "hw_panel_profile_example.json"


def load_profile(path: str | Path | None = None) -> dict[str, Any]:
    p = Path(path) if path else DEFAULT_PROFILE_PATH
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data.get("bindings"), dict):
        raise ValueError("profile requires a 'bindings' dictionary")
    return data


def compute_led_state(snap: dict[str, Any]) -> dict[str, Any]:
    """Compute hardware annunciator LED booleans from live ship telemetry."""
    comp = snap.get("compartments") or {}
    return {
        "armed": bool(snap.get("armed", False)),
        "alert_red": str(snap.get("alert_condition", "GREEN")).upper() == "RED",
        "alert_yellow": str(snap.get("alert_condition", "GREEN")).upper() == "YELLOW",
        "drive_warn": float(snap.get("drive_temp_k", 300.0)) >= float(snap.get("t_warn_k", 650.0)),
        "rad_deployed": bool(snap.get("radiator_deployed", True)),
        "breach_or_fire": bool(comp.get("breach_count", 0) or comp.get("fire_count", 0)),
        "g_loc": bool(snap.get("g_loc_active", False)),
        "ping_ready": int(snap.get("sensor_ping_cooldown_ticks", 0)) == 0,
    }


def parse_hw_line(line: str) -> tuple[str, float] | None:
    """Parse either JSON {'button':'BTN_PING','value':1} or serial 'BTN_PING=1' / 'BTN_PING'."""
    s = line.strip()
    if not s or s.startswith("#"):
        return None
    if s.startswith("{"):
        obj = json.loads(s)
        btn = str(obj.get("button") or obj.get("key") or "").strip()
        val = float(obj.get("value", 1.0))
        return (btn, val) if btn else None
    if "=" in s:
        k, v = s.split("=", 1)
        return k.strip(), float(v.strip())
    return s, 1.0


class HardwarePanelBridge:
    """Async bridge between physical pit-builder hardware and Ship API Gateway."""

    def __init__(
        self,
        gateway_host: str,
        gateway_port: int,
        token: str,
        ship_id: str,
        *,
        profile: dict[str, Any],
        claim_seats: tuple[str, ...] = (),
        led_out=None,
    ):
        self.gateway_host = gateway_host
        self.gateway_port = int(gateway_port)
        self.token = token
        self.ship_id = ship_id
        self.bindings: dict[str, dict[str, Any]] = dict(profile["bindings"])
        self.claim_seats = tuple(claim_seats)
        self.led_out = led_out
        self.ws = AsyncWsClient(gateway_host, gateway_port)
        self.state: dict[str, Any] = {}
        self.last_leds: dict[str, Any] | None = None
        self._seq = 0
        self._pending_acks: dict[str, asyncio.Future] = {}
        self._rx_task: asyncio.Task | None = None
        self.acks: list[dict[str, Any]] = []

    async def connect(self) -> None:
        st = await self.ws.connect(bearer_token=self.token)
        if st != 101:
            raise ConnectionError(f"ws_upgrade_failed:{st}")
        auth_ok = await self.ws.recv_json(timeout=4.0)
        if not auth_ok or auth_ok.get("type") != "auth_ok":
            raise PermissionError(f"hw_bridge_auth_failed:{auth_ok}")
        await self.ws.send_json({
            "type": "subscribe",
            "ship_id": self.ship_id,
            "topics": ["summary", "thermal", "propulsion", "compartments", "tracks"],
            "hz": 10,
        })
        self._rx_task = asyncio.create_task(self._rx_loop(), name="hw-bridge-rx")
        for seat in self.claim_seats:
            await self.send_raw("claim", {"seat": seat})

    async def close(self) -> None:
        if self._rx_task is not None and not self._rx_task.done():
            self._rx_task.cancel()
            try:
                await self._rx_task
            except asyncio.CancelledError:
                pass
        await self.ws.close()

    async def _rx_loop(self) -> None:
        try:
            while True:
                msg = await self.ws.recv_json(timeout=30.0)
                if msg is None:
                    break
                mtype = msg.get("type")
                if mtype == "cmd_ack":
                    self.acks.append(msg)
                    fut = self._pending_acks.pop(msg.get("cmd_id"), None)
                    if fut is not None and not fut.done():
                        fut.set_result(msg)
                elif mtype == "telemetry" and msg.get("ship_id") == self.ship_id:
                    if msg.get("mode") == "full" and isinstance(msg.get("data"), dict):
                        self.state.update(msg["data"])
                    elif msg.get("mode") == "delta" and isinstance(msg.get("changed"), dict):
                        self.state = apply_dict_delta(self.state, msg["changed"])
                    leds = compute_led_state(self.state)
                    if leds != self.last_leds:
                        self.last_leds = leds
                        if self.led_out is not None:
                            self.led_out.write(json.dumps({"type": "leds", "ship_id": self.ship_id, "leds": leds}) + "\n")
                            self.led_out.flush()
        except asyncio.CancelledError:
            raise
        except Exception:
            pass

    async def send_raw(self, action: str, payload: dict[str, Any], *, timeout: float = 3.0) -> dict[str, Any]:
        self._seq += 1
        cmd_id = f"hw-{self._seq}"
        loop = asyncio.get_running_loop()
        fut: asyncio.Future = loop.create_future()
        self._pending_acks[cmd_id] = fut
        await self.ws.send_json({
            "type": "cmd",
            "cmd_id": cmd_id,
            "ship_id": self.ship_id,
            "action": action,
            "payload": payload,
        })
        return await asyncio.wait_for(fut, timeout=timeout)

    async def trigger_button(self, button_name: str, value: float = 1.0) -> dict[str, Any]:
        spec = self.bindings.get(button_name)
        if spec is None:
            return {"ok": False, "error": f"unbound_button:{button_name}"}
        if value <= 0.0:
            return {"ok": True, "ignored": "release_edge"}
        action = str(spec["action"])
        payload = dict(spec.get("payload") or {})
        return await self.send_raw(action, payload)

    async def run_simulate_script(self, events: list[dict[str, Any]]) -> list[dict[str, Any]]:
        results = []
        started = time.monotonic()
        for ev in events:
            delay_s = float(ev.get("at_ms", 0)) / 1000.0
            rem = delay_s - (time.monotonic() - started)
            if rem > 0:
                await asyncio.sleep(rem)
            btn = str(ev.get("button", ""))
            val = float(ev.get("value", 1.0))
            res = await self.trigger_button(btn, val)
            results.append({"button": btn, "result": res})
        return results


async def _run_cli(args: argparse.Namespace) -> int:
    profile = load_profile(args.profile)
    seats = tuple(s.strip() for s in (args.claim_seats or "").split(",") if s.strip())
    bridge = HardwarePanelBridge(
        args.host,
        args.port,
        args.token,
        args.ship,
        profile=profile,
        claim_seats=seats,
        led_out=sys.stdout if args.emit_leds else None,
    )
    await bridge.connect()
    try:
        if args.simulate_script:
            events = json.loads(Path(args.simulate_script).read_text(encoding="utf-8"))
            results = await bridge.run_simulate_script(events)
            print(json.dumps({"ok": all(r["result"].get("ok") for r in results), "results": results, "leds": bridge.last_leds}, indent=2))
            return 0
        if args.device:
            src = open(args.device, "r", encoding="utf-8", errors="ignore")
        else:
            src = sys.stdin
        try:
            loop = asyncio.get_running_loop()
            while True:
                line = await loop.run_in_executor(None, src.readline)
                if not line:
                    break
                parsed = parse_hw_line(line)
                if parsed is not None:
                    res = await bridge.trigger_button(parsed[0], parsed[1])
                    print(json.dumps({"button": parsed[0], "ack": res}), flush=True)
        finally:
            if args.device:
                src.close()
        return 0
    finally:
        await bridge.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--token", required=True)
    parser.add_argument("--ship", required=True)
    parser.add_argument("--profile", default=str(DEFAULT_PROFILE_PATH))
    parser.add_argument("--claim-seats", default="", help="comma-separated seats to claim on connect (e.g. engineering,ops)")
    parser.add_argument("--device", default=None, help="optional serial/TTY device path (defaults to stdin NDJSON)")
    parser.add_argument("--simulate-script", default=None, help="JSON array of {at_ms, button, value} hardware switch events")
    parser.add_argument("--emit-leds", action="store_true", help="emit live LED annunciator JSON frames on stdout")
    args = parser.parse_args(argv)
    return asyncio.run(_run_cli(args))


if __name__ == "__main__":
    raise SystemExit(main())
