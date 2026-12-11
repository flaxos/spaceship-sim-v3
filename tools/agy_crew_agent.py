"""External TCP AI Crewmate sidecar using ShipOSClient and opt-in Antigravity SDK."""
import argparse
import asyncio
import inspect
import json
import shlex
import sys
import time

from flight_lab.nl_bridge import summarize_bridge_context
from flight_lab.shipos_cli import ShipOSClient

ALLOWED_CREW_SEATS = ("engineering", "ops", "command")
SEAT_ALLOWED_VERBS = {
    "engineering": frozenset({
        "status", "alerts", "ack", "say", "power", "split", "coolant",
        "radiator", "bank", "breaker", "patch", "overdrive", "service", "loadout", "standby",
        "vent", "pressurize", "hatch", "dc", "juice", "theater",
    }),
    "ops": frozenset({
        "status", "alerts", "ack", "say", "sensor", "ping", "targetsub", "policy",
        "chaff", "torpedo", "wingman", "pdc", "jammer", "iff", "theater",
    }),
    "command": frozenset({
        "status", "alerts", "ack", "say", "alert", "dcprio", "hail", "override",
        "watch", "c2", "iff", "juice", "theater",
    }),
}
CREW_TOOL_NAMES = (
    "get_bridge_telemetry",
    "run_crew_command",
    "send_bridge_chat",
    "ack_bridge_alerts",
    "yield_seat_to_human",
)
HUMAN_YIELD_PHRASES = (
    "stand down",
    "step down",
    "yield seat",
)


def validate_crew_command(seat, line):
    """Ensure crewmate agent never sends Helm, multi-line, or out-of-seat ShipOS commands."""
    seat_key = str(seat).lower()
    if seat_key == "helm":
        raise ValueError("crew_agent_helm_forbidden")
    if seat_key not in ALLOWED_CREW_SEATS:
        raise ValueError(f"invalid_crew_seat:{seat}")
    if not isinstance(line, str) or not line.strip() or len(line) > 200 or "\n" in line or "\r" in line:
        raise ValueError("invalid_crew_command_format")
    try:
        tokens = shlex.split(line.strip())
    except ValueError as err:
        raise ValueError("invalid_crew_command_format") from err
    if not tokens:
        raise ValueError("invalid_crew_command_format")
    verb = tokens[0].lower()
    if verb not in SEAT_ALLOWED_VERBS[seat_key]:
        raise ValueError(f"disallowed_crew_command:{seat_key}:{verb}")
    return line.strip()


def detect_human_yield(seat, snap, own_session, last_chat_id):
    """Detect human seat claim or chat stand-down request without mutating state."""
    seat_key = str(seat).lower()
    owners = snap.get("seat_owners") or {}
    owner = owners.get(seat_key)
    max_cid = int(last_chat_id)
    phrases = HUMAN_YIELD_PHRASES + (f"release {seat_key}", f"yield {seat_key}", f"i got {seat_key}", f"my {seat_key}")
    chat_yield = False
    for entry in (snap.get("chat_log") or ()):
        if not isinstance(entry, dict):
            continue
        cid = int(entry.get("id", 0))
        if cid > max_cid:
            max_cid = cid
        if cid <= int(last_chat_id) or entry.get("session") == own_session:
            continue
        txt = str(entry.get("text", "")).lower()
        if any(p in txt for p in phrases):
            chat_yield = True
    if owner is not None and owner != own_session:
        return (True, "seat_claimed_by_other", max_cid)
    if chat_yield:
        return (True, "human_chat_yield", max_cid)
    return (False, "", max_cid)


class CrewToolBridge:
    """Strict TCP tool bridge bound to a single non-Helm crew seat via ShipOSClient."""

    def __init__(self, client, seat):
        seat_key = str(seat).lower()
        if seat_key == "helm":
            raise ValueError("crew_agent_helm_forbidden")
        if seat_key not in ALLOWED_CREW_SEATS:
            raise ValueError(f"invalid_crew_seat:{seat}")
        self.client = client
        self.seat = seat_key
        self.audit_log = []
        self.yielded = False
        self.yield_reason = ""
        self.last_chat_id = 0
        self.wingman_ordered = False

    def get_bridge_telemetry(self) -> str:
        """Poll latest fog-of-war ship snapshot and seat status over Wire v2/v3 TCP.

        Returns compact JSON describing this ship's subsystems, heat/stress,
        ammo, active patch/orders, visible tracks, and unread alerts.
        """
        snap = self.client.poll(0.03) or self.client.latest or {}
        ctx = summarize_bridge_context(snap)
        ctx["seat"] = self.seat
        ctx["seat_owners"] = snap.get("seat_owners", {})
        ctx["yielded"] = self.yielded
        ctx["has_incoming_salvo"] = bool(snap.get("salvos"))
        return json.dumps(ctx, separators=(",", ":"))

    def run_crew_command(self, command: str) -> str:
        """Submit one seat-scoped ShipOS command for Engineering or Ops.

        Args:
            command: Single-line ShipOS command allowed for the bound seat.
        """
        if self.yielded:
            return json.dumps({"status": "denied", "reason": "agent_yielded"})
        cleaned = validate_crew_command(self.seat, command)
        ack, reply = self.client.run_line(cleaned)
        if cleaned.lower().startswith("wingman "):
            self.wingman_ordered = True
        self.audit_log.append({
            "seat": self.seat,
            "command": cleaned,
            "status": ack.get("status"),
            "reason": ack.get("reason"),
        })
        return json.dumps({
            "status": ack.get("status"),
            "reason": ack.get("reason"),
            "reply": reply.get("text") if reply else None,
        }, separators=(",", ":"))

    def send_bridge_chat(self, message: str) -> str:
        """Broadcast a concise status line on the synced bridge chat channel.

        Args:
            message: Short single-line crew status note (<= 140 chars).
        """
        clean = " ".join(str(message).split())[:140]
        if not clean:
            return json.dumps({"status": "denied", "reason": "empty_chat"})
        ack, _ = self.client.run_line(f"say {clean}")
        self.audit_log.append({"seat": self.seat, "command": f"say {clean}", "status": ack.get("status")})
        return json.dumps({"status": ack.get("status"), "reason": ack.get("reason")}, separators=(",", ":"))

    def ack_bridge_alerts(self, target: str = "all") -> str:
        """Acknowledge unread bridge alerts cleanly.

        Args:
            target: Either 'all' or a positive integer alert ID string.
        """
        tgt = str(target).strip().lower()
        if tgt != "all" and (not tgt.isdigit() or int(tgt) <= 0):
            raise ValueError("invalid_alert_ack_target")
        ack, _ = self.client.run_line(f"ack {tgt}")
        self.audit_log.append({"seat": self.seat, "command": f"ack {tgt}", "status": ack.get("status")})
        return json.dumps({"status": ack.get("status"), "reason": ack.get("reason")}, separators=(",", ":"))

    def yield_seat_to_human(self, reason: str = "human_requested") -> str:
        """Release the AI crewmate's seat immediately so a human crew member can take over.

        Args:
            reason: Brief explanation recorded in bridge chat and audit log.
        """
        self.yielded = True
        self.yield_reason = str(reason)
        try:
            self.client.run_line(f"say Yielding {self.seat.upper()} to human crew ({self.yield_reason}).")
        except (OSError, ConnectionError, ValueError):
            pass
        try:
            self.client.run_line(f"release {self.seat}")
        except (OSError, ConnectionError, ValueError):
            pass
        self.audit_log.append({"seat": self.seat, "command": f"release {self.seat}", "reason": self.yield_reason})
        return json.dumps({"yielded": True, "seat": self.seat, "reason": self.yield_reason}, separators=(",", ":"))

    def tools(self):
        return [
            self.get_bridge_telemetry,
            self.run_crew_command,
            self.send_bridge_chat,
            self.ack_bridge_alerts,
            self.yield_seat_to_human,
        ]


def build_crew_agent_config(
    bridge,
    *,
    backend="gemini",
    model=None,
    base_url=None,
    litert_model_path=None,
    api_key=None,
    vertex=False,
    project=None,
    location=None,
    allow_remote=False,
    max_model_calls=6,
    max_tool_calls=12,
    max_total_tokens=24000,
    sdk_module=None,
):
    """Build a seat-locked Antigravity SDK Agent config with deny-all baseline and 5 crew tools."""
    from flight_lab.agy_bridge import build_antigravity_config

    seat = bridge.seat
    role_desc = (
        "You are the Ship's AI Engineer sitting at the Engineering console. "
        "Keep reactor bus, cooling, radiators, and non-destroyed subsystem field patches nominal without interfering with Helm."
        if seat == "engineering"
        else "You are the Ship's AI Tactical Officer sitting at the Ops console. "
        "Manage sensor sweep modes, point defense policy, countermeasures against salvos, and allied wingman escort orders without touching Helm."
    )
    instructions = (
        f"{role_desc} Always call get_bridge_telemetry() first. Execute at most 2 concise seat commands via "
        "run_crew_command(), report major changes in send_bridge_chat(), and call yield_seat_to_human() immediately if "
        "asked by human crew or if the seat is needed."
    )
    return build_antigravity_config(
        backend=backend,
        model=model,
        base_url=base_url,
        litert_model_path=litert_model_path,
        api_key=api_key,
        vertex=vertex,
        project=project,
        location=location,
        allow_remote=allow_remote,
        system_instructions=instructions,
        tools=bridge.tools(),
        allowed_tool_names=CREW_TOOL_NAMES,
        max_model_calls=max_model_calls,
        max_tool_calls=max_tool_calls,
        max_total_tokens=max_total_tokens,
        sdk_module=sdk_module,
    )


def mock_crew_turn(bridge):
    """Deterministic offline crewmate turn using the exact same CrewToolBridge & TCP socket."""
    snap = json.loads(bridge.get_bridge_telemetry())
    actions_taken = []
    if bridge.seat == "engineering":
        if float(snap.get("drive_temp_k") or 300.0) >= 520.0 and snap.get("radiator_mode") != "COOL_PURGE":
            bridge.run_crew_command("coolant purge")
            actions_taken.append("coolant purge")
        if snap.get("active_patch") is None:
            for skey, sinfo in (snap.get("subsystems") or {}).items():
                if isinstance(sinfo, dict) and sinfo.get("status") in ("DEGRADED", "OFFLINE"):
                    bridge.run_crew_command(f"patch {skey}")
                    bridge.send_bridge_chat(f"Engineering patching {skey} underway.")
                    actions_taken.append(f"patch {skey}")
                    break
        if snap.get("unread_alerts"):
            bridge.ack_bridge_alerts("all")
            actions_taken.append("ack all")
    elif bridge.seat == "ops":
        tracks = snap.get("tracks") or {}
        hostiles = [tid for tid, tr in tracks.items() if isinstance(tr, dict) and tr.get("hostile")]
        if hostiles and snap.get("policy") != "DEFEND_POINT":
            bridge.run_crew_command("policy defend_point")
            bridge.send_bridge_chat(f"Ops PD armed vs {', '.join(hostiles[:2])}.")
            actions_taken.append("policy defend_point")
        ship_id = snap.get("ship_id")
        allies = [fid for fid in (snap.get("fleet_ids") or ()) if fid != ship_id and not tracks.get(fid, {}).get("hostile")]
        if allies and not bridge.wingman_ordered:
            bridge.run_crew_command(f"wingman {allies[0]} escort {ship_id}")
            actions_taken.append(f"wingman {allies[0]} escort {ship_id}")
        if snap.get("has_incoming_salvo") and int(snap.get("cm_ammo") or 0) > 0:
            bridge.run_crew_command("chaff")
            actions_taken.append("chaff")
        if snap.get("unread_alerts"):
            bridge.ack_bridge_alerts("all")
            actions_taken.append("ack all")
    return {"action": "mock_turn", "commands": actions_taken}


async def _sdk_crew_turn_async(bridge, sdk_kwargs):
    from flight_lab.agy_bridge import import_antigravity_sdk

    sdk = sdk_kwargs.get("sdk_module") or import_antigravity_sdk()
    config = build_crew_agent_config(bridge, **sdk_kwargs)
    prompt = f"Review telemetry for {bridge.seat} and handle urgent engineering/tactical actions concisely."
    async with sdk.Agent(config=config) as agent:
        resp = await agent.chat(prompt)
        text = await resp.text()
    return {"action": "sdk_turn", "text": text}


class AgyCrewSession:
    """Managed Wire v2/v3 TCP session for an external AI crewmate at Engineering or Ops."""

    def __init__(
        self,
        host,
        port,
        *,
        seat="engineering",
        token=None,
        ship_id=None,
        mode="sdk",
        turn_runner=None,
        sdk_kwargs=None,
    ):
        self.seat_req = str(seat).lower()
        if self.seat_req == "helm":
            raise ValueError("crew_agent_helm_forbidden")
        if self.seat_req not in ALLOWED_CREW_SEATS:
            raise ValueError(f"invalid_crew_seat:{seat}")
        self.mode = str(mode).lower()
        if self.mode not in ("sdk", "mock"):
            raise ValueError(f"invalid_crew_mode:{mode}")
        self.client = ShipOSClient(host, port, token=token, ship_id=ship_id)
        self.bridge = CrewToolBridge(self.client, self.seat_req)
        self.turn_runner = turn_runner
        self.sdk_kwargs = dict(sdk_kwargs or {})
        self.claimed = False

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.release_and_close()

    def claim_seat(self):
        ack, _ = self.client.run_line(f"claim {self.seat_req}")
        if ack.get("status") != "accepted":
            raise PermissionError(f"claim_{self.seat_req}_denied:{ack.get('reason')}")
        self.claimed = True
        return ack

    def step_once(self, *, force=False):
        snap = self.client.poll(0.03) or self.client.latest or {}
        should_yield, reason, new_cid = detect_human_yield(
            self.seat_req, snap, self.client.session, self.bridge.last_chat_id,
        )
        self.bridge.last_chat_id = new_cid
        if should_yield:
            self.bridge.yield_seat_to_human(reason)
            self.claimed = False
            return {"action": "yielded", "reason": reason}
        if self.bridge.yielded:
            return {"action": "idle", "reason": "yielded"}
        if not force and not (snap.get("alerts") or snap.get("subsystems") or snap.get("tracks")):
            return {"action": "idle", "reason": "nominal"}
        if self.turn_runner is not None:
            out = self.turn_runner(self.bridge)
            return asyncio.run(out) if inspect.isawaitable(out) else out
        if self.mode == "mock":
            return mock_crew_turn(self.bridge)
        return asyncio.run(_sdk_crew_turn_async(self.bridge, self.sdk_kwargs))

    def release_and_close(self):
        try:
            if self.claimed and not self.bridge.yielded:
                self.client.run_line(f"release {self.seat_req}")
                self.claimed = False
        except (OSError, ConnectionError, ValueError):
            pass
        finally:
            try:
                self.client.close()
            except OSError:
                pass


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--token")
    parser.add_argument("--ship", help="target ship_id in multi-ship scenarios")
    parser.add_argument("--seat", choices=ALLOWED_CREW_SEATS, default="engineering")
    parser.add_argument("--mode", choices=["sdk", "mock"], default="sdk")
    parser.add_argument("--backend", choices=["gemini", "local_openai", "litert"], default="gemini")
    parser.add_argument("--model", default=None)
    parser.add_argument("--base-url", default=None)
    parser.add_argument("--litert-model", default=None)
    parser.add_argument("--vertex", action="store_true")
    parser.add_argument("--allow-remote", action="store_true")
    parser.add_argument("--interval", type=float, default=1.0)
    parser.add_argument("--max-turns", type=int, default=30)
    parser.add_argument("--max-model-calls", type=int, default=6)
    parser.add_argument("--max-tool-calls", type=int, default=12)
    args = parser.parse_args(argv)

    sdk_kwargs = {
        "backend": args.backend,
        "model": args.model,
        "base_url": args.base_url,
        "litert_model_path": args.litert_model,
        "vertex": args.vertex,
        "allow_remote": args.allow_remote,
        "max_model_calls": args.max_model_calls,
        "max_tool_calls": args.max_tool_calls,
    }
    with AgyCrewSession(
        args.host,
        args.port,
        seat=args.seat,
        token=args.token,
        ship_id=args.ship,
        mode=args.mode,
        sdk_kwargs=sdk_kwargs,
    ) as session:
        session.claim_seat()
        for idx in range(args.max_turns):
            res = session.step_once(force=(idx == 0))
            if res.get("action") == "yielded":
                print(f"AI Crewmate [{args.seat}] yielded cleanly: {res.get('reason')}", file=sys.stderr)
                break
            time.sleep(max(0.05, args.interval))
    return 0


if __name__ == "__main__":
    sys.exit(main())
