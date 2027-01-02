"""Persistent Universe REST /api/v2 & RFC-6455 /ws/v2/stream gateway (zero external deps, PU-04)."""
from __future__ import annotations

from collections import deque
import asyncio
import base64
import hashlib
import ipaddress
import json
import math
import mimetypes
from pathlib import Path
import re
import struct
import time
import uuid
from typing import Any, Callable
from urllib.parse import parse_qs, unquote, urlparse

from .auth import AuthService, Principal, VALID_CREW_ROLES
from .bridge_view import build_bridge_view
from .ephemeris import CelestialCatalogue
from .recovery import OutageRecoveryManager
from .supply_network import build_sol_supply_network
from .runtime import UniverseRuntime
from .storage import UniverseStore
from .wire_v4 import (
    MAX_WIRE_V4_FRAME_BYTES,
    ScopedReplicationChannel,
    build_minimal_hello,
    fit_v4_frame_budget,
    paginate_catalogue,
    paginate_trajectory_samples,
)

ROOT = Path(__file__).resolve().parents[2]
WEB_ROOT = ROOT / "web_cockpit"
DOCS_ROOT = ROOT / "docs"
THEME_TOKENS_PATH = ROOT / "cockpit" / "theme" / "tokens.json"
ICONS_DIR = ROOT / "cockpit" / "assets" / "icons"
FONTS_DIR = ROOT / "cockpit" / "assets" / "fonts"

WS_MAGIC_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_HTTP_BODY_BYTES = 256 * 1024


def _ws_close_frame(code: int = 1000, reason: str = "") -> bytes:
    payload = struct.pack("!H", int(code)) + str(reason)[:100].encode("utf-8")
    n = len(payload)
    return bytes([0x88, n]) + payload


def _ws_encode_text(payload: dict[str, Any]) -> bytes:
    msg = fit_v4_frame_budget(payload)
    data = json.dumps(msg, separators=(",", ":"), sort_keys=True, allow_nan=False).encode("utf-8")
    if len(data) > MAX_WIRE_V4_FRAME_BYTES:
        fallback = {"v": 4, "type": str(payload.get("type", "error")), "truncated": True, "reason": "frame_oversize"}
        data = json.dumps(fallback, separators=(",", ":"), sort_keys=True).encode("utf-8")
    n = len(data)
    if n < 126:
        hdr = bytes([0x81, n])
    elif n < 65536:
        hdr = struct.pack("!BBH", 0x81, 126, n)
    else:
        hdr = struct.pack("!BBQ", 0x81, 127, n)
    return hdr + data


async def _ws_read_frame(reader: asyncio.StreamReader, *, max_bytes: int = 65536) -> tuple[int, bytes] | None:
    try:
        hdr = await reader.readexactly(2)
        b1, b2 = hdr[0], hdr[1]
        opcode = b1 & 0x0F
        masked = bool(b2 & 0x80)
        length = b2 & 0x7F
        if length == 126:
            length = struct.unpack("!H", await reader.readexactly(2))[0]
        elif length == 127:
            length = struct.unpack("!Q", await reader.readexactly(8))[0]
        if length > max_bytes:
            return (0x8, b"oversize")
        mask = await reader.readexactly(4) if masked else b""
        payload = await reader.readexactly(length) if length else b""
    except (asyncio.IncompleteReadError, ConnectionError, OSError, struct.error):
        return None
    if masked:
        payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    return opcode, payload


class PersistentApiGateway:
    """Loopback-default asyncio HTTP/1.1 REST v2 + RFC-6455 WS v2 server for Persistent Universe."""

    def __init__(
        self,
        runtime: UniverseRuntime,
        store: UniverseStore,
        auth: AuthService,
        catalogue: CelestialCatalogue,
        *,
        bind_host: str = "127.0.0.1",
        port: int = 0,
        recovery_mgr: OutageRecoveryManager | None = None,
        planner_handler: Callable[..., dict[str, Any]] | None = None,
        autonomy_handler: Any | None = None,
        service_handler: Any | None = None,
        comms_handler: Any | None = None,
        logistics_handler: Any | None = None,
        combat_handler: Any | None = None,
        commission_replacement_handler: Callable[..., dict[str, Any]] | None = None,
        metrics_handler: Callable[[], dict[str, Any]] | None = None,
        allowed_origins: set[str] | None = None,
        on_recovery_committed: Callable[[UniverseRuntime], None] | None = None,
        on_admin_wipe: Callable[..., dict[str, Any]] | None = None,
        on_admin_spawn_ship: Callable[..., dict[str, Any]] | None = None,
        director_handler: Any | None = None,
        advance_milestone_handler: Callable[..., dict[str, Any]] | None = None,
        before_clock_change: Callable[[], Any] | None = None,
        catalogue_page_bytes: int = 14_000,
        uat_feedback_dir: Path | None = None,
        public_hardening: bool = False,
        trusted_proxies: set[str] | None = None,
        auth_rate_limit_per_min: int = 10,
        http_rate_limit_per_min: int = 240,
        max_ws_per_ip: int = 8,
    ) -> None:
        self.runtime = runtime
        self.store = store
        self.auth = auth
        self.catalogue = catalogue
        self.bind_host = str(bind_host)
        self.port = int(port)
        self.bound_port = int(port)
        self.catalogue_page_bytes = max(1024, min(14_000, int(catalogue_page_bytes)))
        self.recovery_mgr = recovery_mgr or OutageRecoveryManager(
            store, runtime.universe_id, expected_catalogue_hash=catalogue.catalogue_hash
        )
        self.planner_handler = planner_handler
        self.autonomy_handler = autonomy_handler
        self.service_handler = service_handler
        self.comms_handler = comms_handler if comms_handler is not None else getattr(autonomy_handler, "comms_handler", None)
        self.logistics_handler = logistics_handler
        self.combat_handler = combat_handler if combat_handler is not None else getattr(runtime, "_combat_engine", None)
        self.commission_replacement_handler = (
            commission_replacement_handler
            if commission_replacement_handler is not None
            else getattr(runtime, "_commission_replacement_fn", None)
        )
        self.metrics_handler = metrics_handler
        self.allowed_origins = set(allowed_origins or ())
        self.on_recovery_committed = on_recovery_committed
        self.on_admin_wipe = on_admin_wipe
        self.on_admin_spawn_ship = on_admin_spawn_ship
        self.director_handler = director_handler
        self.advance_milestone_handler = advance_milestone_handler
        self.before_clock_change = before_clock_change
        self.uat_feedback_dir = uat_feedback_dir
        self.public_hardening = bool(public_hardening)
        self.trusted_proxies: set[str] = (
            set(trusted_proxies)
            if trusted_proxies is not None
            else ({"127.0.0.1", "::1"} if self.public_hardening else set())
        )
        self.auth_rate_limit_per_min = max(1, int(auth_rate_limit_per_min))
        self.http_rate_limit_per_min = max(1, int(http_rate_limit_per_min))
        self.max_ws_per_ip = max(1, int(max_ws_per_ip))
        self._http_hits: dict[str, deque[float]] = {}
        self._auth_hits: dict[str, deque[float]] = {}
        self._ws_ip_counts: dict[str, int] = {}
        self._server: asyncio.AbstractServer | None = None
        # Active WS subscriptions: ws_id -> {"writer", "account_id", "channels": {ship_id: ScopedReplicationChannel}}
        self._ws_sessions: dict[str, dict[str, Any]] = {}
        self._denial_counts: dict[str, int] = {}
        self._gw_planner_latencies_ms: deque[float] = deque(maxlen=256)
        from .v1_bridge_adapter import PuV1BridgeAdapter
        self.v1_adapter = PuV1BridgeAdapter(self)
        self.auth.on_revocation = self._on_auth_revocation

    def _on_auth_revocation(self, ship_id: str, account_id: str) -> None:
        """Immediately invalidate active WS subscriptions when a grant or credential is revoked!"""
        for wsid, sess in list(self._ws_sessions.items()):
            if sess.get("account_id") != account_id:
                continue
            channels: dict[str, ScopedReplicationChannel] = sess.get("channels", {})
            if ship_id == "*":
                for c_sid in list(channels.keys()):
                    self.runtime.set_ship_session_online(c_sid, wsid, False)
                channels.clear()
                sess["revoked"] = True
                writer: asyncio.StreamWriter = sess["writer"]
                try:
                    writer.write(_ws_encode_text({"v": 4, "type": "session_revoked", "reason": "credential_rotated"}))
                    writer.write(_ws_close_frame(4401, "credential_rotated"))
                    writer.close()
                except Exception:
                    pass
                self._ws_sessions.pop(wsid, None)
            elif ship_id in channels:
                channels.pop(ship_id, None)
                self.runtime.set_ship_session_online(ship_id, wsid, False)
                writer = sess["writer"]
                try:
                    writer.write(_ws_encode_text({"v": 4, "type": "subscription_revoked", "ship_id": ship_id, "reason": "grant_revoked"}))
                except Exception:
                    pass

    def rebind_from_world(self, world: Any, *, close_ws_reason: str = "director_rollback") -> None:
        """Refresh gateway handlers after a live wipe or Live Director SQLite bookmark rollback."""
        for wsid, sess in list(self._ws_sessions.items()):
            ws_w = sess["writer"]
            try:
                ws_w.write(_ws_close_frame(4000, close_ws_reason))
                ws_w.close()
            except Exception:
                pass
            self._ws_sessions.pop(wsid, None)
        self.runtime = world.runtime
        self.catalogue = world.catalogue
        self.auth = world.auth
        self.auth.on_revocation = self._on_auth_revocation
        self.recovery_mgr = world.recovery
        self.planner_handler = world.autonomy.request_transfer_plans
        self.autonomy_handler = world.autonomy
        self.service_handler = world.services
        self.comms_handler = world.comms
        self.logistics_handler = world.logistics
        self.combat_handler = getattr(world, "combat", getattr(world.runtime, "_combat_engine", None))
        self.commission_replacement_handler = getattr(world, "commission_replacement_ship", getattr(world.runtime, "_commission_replacement_fn", None))
        self.metrics_handler = world.collect_operational_metrics
        self.advance_milestone_handler = world.advance_to_milestone
        self.on_admin_spawn_ship = world.spawn_player_ship
        if hasattr(world, "director"):
            self.director_handler = world.director

    async def start(self) -> tuple[str, int]:
        self._server = await asyncio.start_server(self._handle_conn, self.bind_host, self.port)
        sock = self._server.sockets[0]
        self.bound_port = int(sock.getsockname()[1])
        return self.bind_host, self.bound_port

    async def close(self) -> None:
        for sess in list(self._ws_sessions.values()):
            try:
                sess["writer"].close()
            except Exception:
                pass
        self._ws_sessions.clear()
        if self._server is not None:
            self._server.close()
            if hasattr(self._server, "close_clients"):
                self._server.close_clients()
            try:
                await asyncio.wait_for(self._server.wait_closed(), timeout=1.5)
            except asyncio.TimeoutError:
                pass
            self._server = None

    def _client_ip(self, writer: asyncio.StreamWriter, headers: dict[str, str]) -> str:
        peer = writer.get_extra_info("peername")
        peer_ip = str(peer[0]) if isinstance(peer, (tuple, list)) and peer else "unknown"
        if peer_ip in self.trusted_proxies:
            xff = headers.get("x-forwarded-for", "")
            if xff:
                # Walk right-to-left skipping trusted proxies so spoofed leftmost hops cannot bypass limits.
                for raw_hop in reversed(xff.split(",")):
                    hop = raw_hop.strip()
                    if not hop:
                        continue
                    try:
                        ipaddress.ip_address(hop)
                    except ValueError:
                        continue
                    if hop not in self.trusted_proxies:
                        return hop
        return peer_ip

    def _check_rate_limit(self, bucket: dict[str, deque[float]], ip: str, limit_per_min: int, *, record: bool = True) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - 60.0
        dq = bucket.get(ip)
        if dq is None:
            if not record:
                return True, 0
            dq = deque()
            bucket[ip] = dq
        while dq and dq[0] <= cutoff:
            dq.popleft()
        if len(dq) >= limit_per_min:
            retry_s = max(1, int(math.ceil(60.0 - (now - dq[0]))))
            return False, retry_s
        if record:
            dq.append(now)
        if len(bucket) > 4096:
            stale_ips = [k for k, v in bucket.items() if not v or v[-1] <= cutoff]
            for sk in stale_ips:
                bucket.pop(sk, None)
        return True, 0

    def _origin_allowed(self, origin: str | None, host_header: str | None = None) -> bool:
        if not origin:
            return True  # Non-browser native/CLI clients send no Origin
        if origin in self.allowed_origins:
            return True
        parsed = urlparse(origin)
        if self.public_hardening:
            # Under --public-hardening require explicit allowed_origins (loopback only when bound to loopback).
            if self.bind_host in ("127.0.0.1", "localhost", "::1") and parsed.hostname in ("127.0.0.1", "localhost", "::1"):
                return True
            return False
        if parsed.hostname in ("127.0.0.1", "localhost", "::1"):
            return True
        # Same-origin remote bind allowance (e.g. ZeroTier IP 192.168.193.11:8770):
        # strictly requires Origin host to match bound address or explicit request Host (blocks cross-site CSWSH!)
        if self.bind_host not in ("127.0.0.1", "localhost", "::1"):
            if parsed.hostname == self.bind_host:
                return True
            if host_header:
                req_host = host_header.split(":", 1)[0].strip().lower()
                if parsed.hostname and parsed.hostname.lower() == req_host:
                    return True
        return False

    def _bearer_principal(self, headers: dict[str, str]) -> Principal | None:
        auth_h = headers.get("authorization", "")
        if not auth_h.lower().startswith("bearer "):
            return None
        return self.auth.authenticate_token(auth_h[7:].strip())

    def _build_ship_snapshot(self, account_id: str, ship_id: str) -> dict[str, Any] | None:
        sn = self.auth.scoped_snapshot(account_id, ship_id)
        if sn is None:
            return None
        if self.autonomy_handler is not None and hasattr(self.autonomy_handler, "enrich_snapshot"):
            self.autonomy_handler.enrich_snapshot(ship_id, sn)
            sched = getattr(self.autonomy_handler, "scheduler", None)
            if sched is not None:
                ap_obj = (
                    self.autonomy_handler.active_plan_for_ship(ship_id)
                    if hasattr(self.autonomy_handler, "active_plan_for_ship")
                    else None
                )
                bv = build_bridge_view(
                    account_id=account_id,
                    ship_id=ship_id,
                    runtime=self.runtime,
                    auth=self.auth,
                    catalogue=self.catalogue,
                    scheduler=sched,
                    active_plan=ap_obj,
                    combat=self.combat_handler or getattr(self.runtime, "_combat_engine", None),
                    trade=self.service_handler,
                    comms=self.comms_handler,
                )
                if bv is not None:
                    sn["bridge_view"] = bv
        if self.service_handler is not None and hasattr(self.service_handler, "ship_cargo_snapshot"):
            csnap = self.service_handler.ship_cargo_snapshot(ship_id, account_id=account_id)
            if csnap.get("ok"):
                sn["cargo_summary"] = {
                    "cargo_mass_kg": csnap["cargo_mass_kg"],
                    "cargo_cap_kg": csnap["cargo_cap_kg"],
                    "free_hold_kg": csnap["free_hold_kg"],
                    "wallet_balance_minor": csnap["wallet_balance_minor"],
                    "wallet_cr": csnap["wallet_cr"],
                    "active_transfers": [
                        {
                            "transfer_id": t["transfer_id"],
                            "direction": t["direction"],
                            "commodity_id": t["commodity_id"],
                            "moved_minor": t["moved_minor"],
                            "target_minor": t["target_minor"],
                            "contract_id": t["contract_id"],
                        }
                        for t in csnap["transfers"]
                        if t.get("status") == "ACTIVE"
                    ][:4],
                    "active_contracts": [
                        {
                            "contract_id": c["contract_id"],
                            "title": c.get("title", c["contract_id"]),
                            "status": c["status"],
                            "source_station_id": c["source_station_id"],
                            "dest_station_id": c["dest_station_id"],
                            "commodity_id": c["commodity_id"],
                            "loaded_minor": c["loaded_minor"],
                            "delivered_minor": c["delivered_minor"],
                            "quantity_minor": c["quantity_minor"],
                            "reward_minor": c["reward_minor"],
                            "deadline_ns": c.get("deadline_ns", "0"),
                            "card": c.get("card"),
                        }
                        for c in csnap["contracts"]
                        if c.get("status") in ("ACCEPTED", "IN_PROGRESS", "RESERVED")
                    ][:4],
                }
        fn_crew_sum = getattr(self.runtime, "_crew_ops_summary_fn", None)
        if fn_crew_sum is not None:
            cs_m = fn_crew_sum(ship_id)
            if cs_m:
                sn["crew_maintenance_summary"] = cs_m
        fn_co_sum = getattr(self.runtime, "_company_ship_summary_fn", None)
        if fn_co_sum is not None:
            co_m = fn_co_sum(ship_id, account_id)
            if co_m:
                sn["company_summary"] = co_m
        fn_pax_sum = getattr(self.runtime, "_passenger_ship_summary_fn", None)
        if fn_pax_sum is not None:
            px_m = fn_pax_sum(ship_id)
            if px_m:
                sn["passenger_summary"] = px_m
        fn_pb_sum = getattr(self.runtime, "_phase_b_ship_summary_fn", None)
        if fn_pb_sum is not None:
            pb_m = fn_pb_sum(ship_id)
            if pb_m:
                sn["phase_b_summary"] = pb_m
        sn["pilot_summary"] = self._build_pilot_summary(ship_id, sn)
        return sn

    def _build_pilot_summary(self, ship_id: str, sn: dict[str, Any]) -> dict[str, Any]:
        """Single authoritative Situation / Attention / Next-Action / Burn / Berth / Deadline projection (LS-01 · ADR-104)."""
        orb = sn.get("orbital_state") if isinstance(sn.get("orbital_state"), dict) else {}
        eng = orb.get("engineering") if isinstance(orb.get("engineering"), dict) else {}
        ap = sn.get("active_plan") if isinstance(sn.get("active_plan"), dict) else {}
        abs_sum = sn.get("absence_summary") if isinstance(sn.get("absence_summary"), dict) else {}
        csum = sn.get("cargo_summary") if isinstance(sn.get("cargo_summary"), dict) else {}
        clk = sn.get("clock") if isinstance(sn.get("clock"), dict) else {}
        sim_ns = int(str(clk.get("sim_time_ns", orb.get("epoch_ns", "0"))) or "0")

        def _human_tok(raw: Any) -> str:
            s = str(raw or "").strip()
            if not s:
                return ""
            return " ".join(p.capitalize() for p in s.replace("-", "_").split("_") if p)

        def _st_name(sid: str) -> str:
            if not sid:
                return ""
            st_obj = self.catalogue.stations.get(sid) if self.catalogue is not None else None
            return st_obj.name if st_obj is not None else _human_tok(sid)

        def _fmt_dur(sec_val: float) -> str:
            s = max(0.0, float(sec_val))
            if s >= 172_800.0:
                return f"{s / 86_400.0:.1f}d"
            if s >= 3_600.0:
                return f"{int(s // 3_600)}h {int((s % 3_600) // 60):02d}m"
            if s >= 60.0:
                return f"{int(s // 60)}m {int(round(s % 60)) % 60:02d}s"
            return f"{int(round(s))}s"

        dock_st = str(orb.get("docked_station_id") or "")
        dock_berth = str(orb.get("docked_berth_id") or "")
        fid = str(orb.get("fidelity") or "ACTIVE").upper()
        plan_status = str(ap.get("status") or abs_sum.get("plan_status") or "IDLE").upper()
        prog = ap.get("progress") if isinstance(ap.get("progress"), dict) else {}
        plan_phase = str(prog.get("phase") or abs_sum.get("plan_phase") or "IDLE").upper()
        has_active_plan = bool(ap) and plan_status not in ("IDLE", "COMPLETED", "ABORTED", "FAILED")

        # 1. Situation
        if dock_st:
            b_lbl = f" · {_human_tok(dock_berth)}" if dock_berth else ""
            situation = f"Docked at {_st_name(dock_st)}{b_lbl}"
        elif has_active_plan:
            dest_sid = str(ap.get("dest_station_id") or "")
            situation = f"En route to {_st_name(dest_sid) or 'destination'} · {_human_tok(plan_phase)} ({_human_tok(plan_status)})"
        else:
            pbody = str(orb.get("primary_body_id") or str(orb.get("frame_id") or "BCI:ceres").split(":")[-1])
            situation = f"In {_human_tok(pbody)} orbit · {_human_tok(fid)}"

        # 2. Active contracts & transfers
        act_ctrs = list(csum.get("active_contracts") or [])
        act_xfers = list(csum.get("active_transfers") or [])
        primary_ctr: dict[str, Any] | None = None
        if act_ctrs:
            act_ctrs_sorted = sorted(act_ctrs, key=lambda c: int(str(c.get("deadline_ns", "0")) or "0"))
            primary_ctr = act_ctrs_sorted[0]

        # 3. Next Burn (explicitly flagging Actual vs Est.)
        bt = ap.get("brachistochrone_telemetry") if isinstance(ap.get("brachistochrone_telemetry"), dict) else {}
        eta_s_val = abs_sum.get("eta_s")
        next_burn: dict[str, Any]
        if dock_st and not has_active_plan:
            next_burn = {"label": "None scheduled — docked at berth", "in_s": None, "is_estimate": False}
        elif has_active_plan:
            b_phase = str(bt.get("burn_phase") or plan_phase).upper()
            b_g = float(bt.get("accel_g", ap.get("accel_g", 0.30)) or 0.30)
            if bt.get("flip_in_s") is not None and not bool(bt.get("flip_passed", False)):
                fin_s = max(0.0, float(bt.get("flip_in_s") or 0.0))
                next_burn = {
                    "label": f"180° flip & brake burn in ~{_fmt_dur(fin_s)} (Est.) · {b_g:.1f}G",
                    "in_s": round(fin_s, 1),
                    "is_estimate": True,
                }
            elif b_phase in ("BRAKE", "INSERT", "BURN_2"):
                rem_lbl = f" · ~{_fmt_dur(float(eta_s_val))} left (Est.)" if eta_s_val is not None else ""
                next_burn = {
                    "label": f"Braking burn active · {b_g:.1f}G (Actual){rem_lbl}",
                    "in_s": 0.0,
                    "is_estimate": False,
                }
            elif b_phase in ("ACCEL", "BURN_1", "DEPART", "POWERED"):
                next_burn = {
                    "label": f"Departure burn active · {b_g:.1f}G (Actual)",
                    "in_s": 0.0,
                    "is_estimate": False,
                }
            elif eta_s_val is not None:
                next_burn = {
                    "label": f"Arrival / insertion burn in ~{_fmt_dur(float(eta_s_val))} (Est.)",
                    "in_s": round(max(0.0, float(eta_s_val)), 1),
                    "is_estimate": True,
                }
            else:
                next_burn = {"label": f"Autonomous {b_phase.lower()} phase active", "in_s": None, "is_estimate": True}
        else:
            next_burn = {"label": "No burn plotted — compute a transfer plan or fly manual Helm", "in_s": None, "is_estimate": False}

        # 4. Required Berth (from active contract pickup/delivery, active plan destination, or current dock)
        req_berth: dict[str, Any]
        ctr_loaded_minor = int(primary_ctr.get("loaded_minor", 0)) if primary_ctr else 0
        ctr_qty_minor = int(primary_ctr.get("quantity_minor", 0)) if primary_ctr else 0
        ctr_card = primary_ctr.get("card") if (primary_ctr and isinstance(primary_ctr.get("card"), dict)) else {}
        ctr_route = ctr_card.get("route") if isinstance(ctr_card.get("route"), dict) else {}
        if primary_ctr and ctr_loaded_minor < ctr_qty_minor:
            st_id = str(primary_ctr.get("source_station_id") or "")
            b_id = str(ctr_route.get("source_berth_id") or "berth_alpha")
            b_nm = str(ctr_route.get("source_berth_name") or _human_tok(b_id))
            st_nm = _st_name(st_id)
            req_berth = {
                "station_id": st_id,
                "station_name": st_nm,
                "berth_id": b_id,
                "berth_name": b_nm,
                "role": "PICKUP",
                "label": f"{st_nm} · {b_nm} (Cargo Pickup)",
            }
        elif primary_ctr:
            st_id = str(primary_ctr.get("dest_station_id") or "")
            b_id = str(ctr_route.get("dest_berth_id") or "berth_alpha")
            b_nm = str(ctr_route.get("dest_berth_name") or _human_tok(b_id))
            st_nm = _st_name(st_id)
            req_berth = {
                "station_id": st_id,
                "station_name": st_nm,
                "berth_id": b_id,
                "berth_name": b_nm,
                "role": "DELIVERY",
                "label": f"{st_nm} · {b_nm} (Cargo Delivery)",
            }
        elif has_active_plan and ap.get("dest_station_id"):
            st_id = str(ap.get("dest_station_id") or "")
            b_id = str(ap.get("dest_berth_id") or "berth_alpha")
            b_nm = _human_tok(b_id)
            st_nm = _st_name(st_id)
            req_berth = {
                "station_id": st_id,
                "station_name": st_nm,
                "berth_id": b_id,
                "berth_name": b_nm,
                "role": "DESTINATION",
                "label": f"{st_nm} · {b_nm} (Planned Arrival)",
            }
        elif dock_st:
            b_id = dock_berth or "berth_alpha"
            b_nm = _human_tok(b_id)
            st_nm = _st_name(dock_st)
            req_berth = {
                "station_id": dock_st,
                "station_name": st_nm,
                "berth_id": b_id,
                "berth_name": b_nm,
                "role": "DOCKED",
                "label": f"{st_nm} · {b_nm} (Current Berth)",
            }
        else:
            req_berth = {
                "station_id": "",
                "station_name": "",
                "berth_id": "",
                "berth_name": "",
                "role": "NONE",
                "label": "Select destination station & berth in Route Planner",
            }

        # 5. Cargo Deadline
        cargo_deadline: dict[str, Any]
        if primary_ctr:
            dl_ns = int(str(primary_ctr.get("deadline_ns", "0")) or "0")
            rem_dl_s = max(0.0, (dl_ns - sim_ns) / 1e9) if dl_ns > 0 else 0.0
            c_cargo = ctr_card.get("cargo") if isinstance(ctr_card.get("cargo"), dict) else {}
            comm_nm = str(c_cargo.get("commodity_name") or _human_tok(primary_ctr.get("commodity_id", "cargo")))
            qty_kg = float(c_cargo.get("quantity_kg", round(ctr_qty_minor / 1000.0, 1)))
            st_flag = "EXPIRED" if (dl_ns > 0 and sim_ns >= dl_ns) else ("URGENT" if rem_dl_s < 86_400.0 else "ON_TIME")
            cargo_deadline = {
                "has_active_contract": True,
                "contract_id": str(primary_ctr.get("contract_id", "")),
                "deadline_ns": str(dl_ns),
                "remaining_s": round(rem_dl_s, 1),
                "status": st_flag,
                "label": f"Due in {_fmt_dur(rem_dl_s)} ({qty_kg:.0f} kg {comm_nm} → {_st_name(str(primary_ctr.get('dest_station_id', '')))})",
            }
        else:
            open_cnt = 0
            if self.service_handler is not None and hasattr(self.service_handler, "contracts"):
                open_cnt = sum(1 for c in self.service_handler.contracts.values() if getattr(c, "status", "") == "OFFERED")
            cargo_deadline = {
                "has_active_contract": False,
                "contract_id": "",
                "deadline_ns": "0",
                "remaining_s": None,
                "status": "NONE",
                "label": f"No active cargo deadline ({open_cnt} freight offer{'s' if open_cnt != 1 else ''} available)",
            }

        # 6. Needs Attention & Next Action
        fuel_kg = float(eng.get("main_fuel_kg", sn.get("main_fuel_kg", 600.0)) or 0.0)
        temp_k = float(eng.get("temp_k", sn.get("drive_temp_k", 300.0)) or 300.0)
        hull_int = float(eng.get("hull_integrity", 1.0) or 1.0)
        attention_level = "OK"
        attention_text = "All ship systems within normal limits"
        if hull_int < 0.75:
            attention_level = "ALERT"
            attention_text = f"Hull integrity degraded ({hull_int * 100.0:.0f}%) — dock and run Hull Repair"
        elif temp_k >= 820.0:
            attention_level = "ALERT"
            attention_text = f"Drive heatsink hot ({temp_k:.0f} K Actual) — allow radiator cooldown"
        elif fuel_kg < 45.0:
            attention_level = "WARN"
            attention_text = f"Main propellant reserve low ({fuel_kg:.1f} kg Actual) — refuel at depot"
        elif cargo_deadline.get("status") == "URGENT":
            attention_level = "WARN"
            attention_text = f"Freight deadline under 24h ({cargo_deadline['label']})"
        elif act_xfers:
            xf0 = act_xfers[0]
            mv_kg = float(xf0.get("moved_minor", 0)) / 1000.0
            tg_kg = float(xf0.get("target_minor", 0)) / 1000.0
            attention_level = "OK"
            attention_text = f"Berth transfer active: {_human_tok(xf0.get('direction'))} {_human_tok(xf0.get('commodity_id'))} {mv_kg:.1f}/{tg_kg:.1f} kg (Actual)"

        if act_xfers:
            next_action = "Remain latched while cargo pumps finish (or click Stop Transfer)"
        elif primary_ctr and ctr_loaded_minor < ctr_qty_minor:
            src_sid = str(primary_ctr.get("source_station_id") or "")
            if dock_st == src_sid:
                next_action = f"Click LOAD CARGO to load freight at {_st_name(src_sid)}"
            elif has_active_plan and str(ap.get("dest_station_id") or "") == src_sid:
                next_action = f"Continue transit to {req_berth['label']} for pickup"
            else:
                next_action = f"Plot & approve transfer to {req_berth['label']} to load cargo"
        elif primary_ctr:
            dst_sid = str(primary_ctr.get("dest_station_id") or "")
            if dock_st == dst_sid:
                next_action = f"Click DELIVER to unload cargo at {_st_name(dst_sid)} and settle pay"
            elif has_active_plan and str(ap.get("dest_station_id") or "") == dst_sid:
                next_action = f"Monitor voyage toward {req_berth['label']} for delivery"
            else:
                next_action = f"Plot & approve transfer to {req_berth['label']} to deliver cargo"
        elif has_active_plan:
            if plan_status in ("HOLDING", "PAUSED"):
                next_action = "Click RESUME to continue voyage, or ABORT / TAKE HELM"
            else:
                next_action = "Monitor voyage progress (or click TAKE HELM for manual flight)"
        elif dock_st:
            next_action = "Accept a freight contract or select a destination and click COMPUTE TRANSFER PLANS"
        else:
            next_action = "Select a destination station & berth and click COMPUTE TRANSFER PLANS"

        return {
            "situation": situation,
            "attention_level": attention_level,
            "attention": attention_text,
            "next_action": next_action,
            "next_burn": next_burn,
            "required_berth": req_berth,
            "cargo_deadline": cargo_deadline,
        }

    @staticmethod
    def _command_id(data: dict[str, Any], headers: dict[str, str]) -> str | None:
        raw = data.get("command_id") or headers.get("idempotency-key")
        return str(raw) if raw else None

    @staticmethod
    def _trade_http_status(res: dict[str, Any]) -> int:
        if res.get("ok"):
            return 200
        if "http_status" in res:
            return int(res["http_status"])
        rsn = str(res.get("reason", ""))
        if rsn in ("unknown_contract", "unknown_station", "not_visible"):
            return 404
        if rsn.startswith(("command_id_conflict", "contract_unavailable:", "berth_occupied", "berth_reserved")):
            return 409
        return 400

    async def _send_http(
        self,
        writer: asyncio.StreamWriter,
        status: int,
        reason: str,
        body: bytes,
        *,
        content_type: str = "application/json; charset=utf-8",
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        xfo = "DENY" if self.public_hardening else "SAMEORIGIN"
        frame_anc = "'none'" if self.public_hardening else "'self'"
        extra_str = "".join(f"{k}: {v}\r\n" for k, v in (extra_headers or {}).items())
        hdr = (
            f"HTTP/1.1 {status} {reason}\r\n"
            f"Content-Type: {content_type}\r\n"
            "X-Content-Type-Options: nosniff\r\n"
            f"X-Frame-Options: {xfo}\r\n"
            "Referrer-Policy: no-referrer\r\n"
            "Cross-Origin-Resource-Policy: same-origin\r\n"
            "Permissions-Policy: camera=(), geolocation=(), microphone=()\r\n"
            "Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "connect-src 'self' ws: wss:; img-src 'self' data:; font-src 'self'; "
            f"object-src 'none'; base-uri 'none'; frame-ancestors {frame_anc}\r\n"
            f"{extra_str}"
            f"Content-Length: {len(body)}\r\n"
            f"Cache-Control: no-store\r\n"
            f"Connection: close\r\n\r\n"
        ).encode("ascii")
        writer.write(hdr + body)
        await writer.drain()

    @staticmethod
    def _status_reason(status: int, default: str = "OK") -> str:
        return {
            200: "OK",
            400: "Bad Request",
            401: "Unauthorized",
            403: "Forbidden",
            404: "Not Found",
            405: "Method Not Allowed",
            408: "Request Timeout",
            409: "Conflict",
            413: "Payload Too Large",
            429: "Too Many Requests",
            500: "Internal Server Error",
            503: "Service Unavailable",
        }.get(int(status), default)

    async def _send_json(
        self,
        writer: asyncio.StreamWriter,
        status: int,
        payload: Any,
        reason: str | None = None,
        *,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        if int(status) >= 400:
            key = str(int(status))
            self._denial_counts[key] = self._denial_counts.get(key, 0) + 1
        raw = json.dumps(payload, separators=(",", ":"), sort_keys=True, allow_nan=False).encode("utf-8")
        await self._send_http(writer, status, reason or self._status_reason(status), raw, extra_headers=extra_headers)

    @staticmethod
    def _parse_int(val: Any, *, field: str = "value") -> tuple[int | None, str | None]:
        if isinstance(val, bool):
            return None, f"invalid_{field}"
        try:
            return int(val), None
        except (TypeError, ValueError):
            return None, f"invalid_{field}"

    @staticmethod
    def _parse_float(val: Any, *, field: str = "value") -> tuple[float | None, str | None]:
        if isinstance(val, bool):
            return None, f"invalid_{field}"
        try:
            f = float(val)
        except (TypeError, ValueError):
            return None, f"invalid_{field}"
        if not math.isfinite(f):
            return None, f"non_finite_{field}"
        return f, None

    def _server_capabilities_dict(self) -> dict[str, Any]:
        return {
            "server_build": "pu-37",
            "epstein_torch": True,
            "refit_drive": True,
            "advance_milestone": self.advance_milestone_handler is not None,
            "controllable_ships_filter": True,
            "admin_spawn_ship": self.on_admin_spawn_ship is not None,
            "creation_suite": True,
            "live_director": self.director_handler is not None,
            "moon_catalogue": True,
            "combat_weapons": True,
            "wreck_salvage": True,
            "rearm_weapons": True,
            "bounty_contracts": True,
            "hull_replacement": True,
            "pu_engineering_dc": True,
            "pu_ops_ew": True,
            "pu_shipos": True,
            "pu_crew_chat": True,
            "pu_command_seat": True,
            "pu_watch_officers": True,
            "pu_umbilical_resupply": True,
            "pu_recon_probes": True,
            "pu_cic_pins": True,
            "pu_squadron_c2": True,
            "pu_tow_tether": True,
            "pu_drydock": True,
            "pu_faction_standing": True,
            "pu_interactive_comms": True,
            "pu_black_boxes": True,
            "pu_squadron_lobby": True,
            "pu_atomic_handoffs": True,
            "pu_belt_mining": True,
            "pu_station_hangar": True,
            "pu_player_refinery": True,
            "pu_career_logbook": True,
            "pu_fleet_charters": True,
            "pu_rendezvous_autopilot": True,
            "pu_ambient_events": True,
            "remote_origin_bind": True,
            "pu_sector_crises": True,
            "pu_sol_arbitrage": True,
            "pu_mining_charters": True,
            "pu_story_arcs": True,
            "pu_story_arcs_expanded": True,
            "pu_career_opener": True,
            "pu_atmosphere": True,
            "pu_stealth_and_consequences": True,
            "pu_remote_alerts_and_trim": True,
            "pu_unified_v1_stations": True,
            "pu_living_industry": True,
            "pu_crew_maintenance": True,
            "pu_company_logistics": True,
            "pu_passenger_services": True,
            "pu_fleet_ops_phase_b": True,
            "allowed_rates": [int(rn) for rn, rd in self.runtime.clock.allowed_rates if int(rd) == 1],
        }

    def _build_admin_metrics(self) -> dict[str, Any]:
        """Assemble structured admin-only operational metrics & alerts without leaking plaintext secrets."""
        if self.metrics_handler is not None:
            metrics = dict(self.metrics_handler())
        else:
            stor = self.store.storage_telemetry() if hasattr(self.store, "storage_telemetry") else {}
            ledger = (
                self.service_handler.reconcile_ledger()
                if (self.service_handler is not None and hasattr(self.service_handler, "reconcile_ledger"))
                else {"ok": True}
            )
            logistics = (
                self.logistics_handler.public_summary()
                if (self.logistics_handler is not None and hasattr(self.logistics_handler, "public_summary"))
                else {"ok": True, "enabled": False}
            )
            clk = self.runtime.clock
            alerts: list[str] = []
            if self.runtime.lifecycle in ("RECOVERY_REQUIRED", "QUARANTINED", "PREVIEW", "RECOVERING"):
                alerts.append(f"LIFECYCLE_{self.runtime.lifecycle}")
            if stor.get("low_headroom"):
                alerts.append("STORAGE_HEADROOM_LOW")
            if int(clk.debt_ns) > 5_000_000_000:
                alerts.append("CLOCK_DEBT_HIGH")
            if not ledger.get("ok"):
                alerts.append("LEDGER_MISMATCH")
            metrics = {
                "universe_id": self.runtime.universe_id,
                "generation": int(getattr(self.store, "generation", 1)),
                "epoch": self.runtime.epoch,
                "lifecycle": self.runtime.lifecycle,
                "ready": self.runtime.lifecycle in ("READY", "RUNNING"),
                "catalogue_version": self.catalogue.version,
                "catalogue_hash": self.catalogue.catalogue_hash,
                "clock": {
                    "sim_time_ns": str(clk.sim_time_ns),
                    "rate_num": int(clk.rate_num),
                    "rate_den": int(clk.rate_den),
                    "paused": bool(clk.paused),
                    "debt_ns": int(clk.debt_ns),
                    "debt_s": round(int(clk.debt_ns) / 1e9, 3),
                },
                "storage": stor,
                "ships": {
                    "total": len(self.runtime.registry.active_ships()),
                    "manual_watchdogs": len(self.runtime._manual_watchdogs),
                },
                "promotions": {"reasons": {}},
                "planner_latency_ms": {"count": 0, "p50": 0.0, "p95": 0.0, "p99": 0.0, "max": 0.0},
                "ledger": ledger,
                "logistics": logistics,
                "alerts": alerts,
            }
        if not metrics.get("planner_latency_ms", {}).get("count") and self._gw_planner_latencies_ms:
            lats = sorted(self._gw_planner_latencies_ms)
            n = len(lats)
            metrics["planner_latency_ms"] = {
                "count": n,
                "p50": lats[n // 2],
                "p95": lats[min(n - 1, int(0.95 * n))],
                "p99": lats[min(n - 1, int(0.99 * n))],
                "max": lats[-1],
            }
        metrics["sessions"] = {
            "ws_connected": len(self._ws_sessions),
            "ws_subscriptions": sum(len(s.get("channels", {})) for s in self._ws_sessions.values()),
            "outbox_seq": int(getattr(self.store, "_outbox_seq", 0)),
        }
        metrics["denial_counts"] = dict(self._denial_counts)
        return metrics

    async def _handle_conn(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            raw_hdr = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=5.0)
        except Exception:
            writer.close()
            return
        lines = raw_hdr.decode("latin1").split("\r\n")
        if not lines or len(lines[0].split(" ")) < 2:
            writer.close()
            return
        method, raw_target = lines[0].split(" ")[:2]
        headers: dict[str, str] = {}
        cl_values: list[str] = []
        for ln in lines[1:]:
            if ":" in ln:
                k, v = ln.split(":", 1)
                kl = k.strip().lower()
                vs = v.strip()
                if kl == "content-length":
                    cl_values.append(vs)
                headers[kl] = vs
        if len(cl_values) > 1 and len(set(cl_values)) > 1:
            await self._send_json(writer, 400, {"error": "conflicting_content_length"})
            writer.close()
            return

        parsed = urlparse(raw_target)
        path = unquote(parsed.path)
        query = parse_qs(parsed.query)

        client_ip = self._client_ip(writer, headers)
        if self.public_hardening:
            allowed_http, retry_s = self._check_rate_limit(self._http_hits, client_ip, self.http_rate_limit_per_min)
            if not allowed_http:
                await self._send_json(
                    writer, 429,
                    {"error": "rate_limited", "retry_after_s": retry_s},
                    extra_headers={"Retry-After": str(retry_s)},
                )
                writer.close()
                return
            if headers.get("origin") and not self._origin_allowed(headers.get("origin"), headers.get("host")):
                await self._send_json(writer, 403, {"error": "origin_forbidden"}, "Forbidden")
                writer.close()
                return

        # WebSocket upgrade check for /ws/v2/stream and unified /ws/v1/stream (G-02)
        if method == "GET" and path == "/ws/v2/stream" and headers.get("upgrade", "").lower() == "websocket":
            await self._handle_ws(reader, writer, headers)
            return
        if method == "GET" and path == "/ws/v1/stream" and headers.get("upgrade", "").lower() == "websocket":
            await self.v1_adapter.handle_ws(reader, writer, headers)
            return

        if "transfer-encoding" in headers:
            await self._send_json(writer, 400, {"error": "unsupported_transfer_encoding"})
            writer.close()
            return
        content_len_raw = headers.get("content-length", "0") or "0"
        if not re.fullmatch(r"[0-9]+", content_len_raw):
            await self._send_json(writer, 400, {"error": "invalid_content_length"})
            writer.close()
            return
        content_len = int(content_len_raw)
        max_body_bytes = MAX_HTTP_BODY_BYTES
        pre_authed: tuple[bool, Principal | None] = (False, None)
        if method.upper() == "POST":
            if path == "/api/v2/auth/redeem-invite":
                max_body_bytes = 16 * 1024
            else:
                # Peek auth rate limiter before PBKDF2 so already-capped IPs cannot force CPU work.
                p_check: Principal | None = None
                if path in ("/api/v2/creator/kitbash/upload-asset", "/api/v2/creator/packs/install", "/api/v2/uat/feedback") or self.public_hardening:
                    if headers.get("authorization") and self.public_hardening:
                        ok_peek, retry_p = self._check_rate_limit(self._auth_hits, client_ip, self.auth_rate_limit_per_min, record=False)
                        if not ok_peek:
                            await self._send_json(
                                writer, 429,
                                {"error": "rate_limited", "retry_after_s": retry_p},
                                extra_headers={"Retry-After": str(retry_p)},
                            )
                            writer.close()
                            return
                    p_check = self._bearer_principal(headers)
                    pre_authed = (True, p_check)
                if path in ("/api/v2/creator/kitbash/upload-asset", "/api/v2/creator/packs/install") and p_check is not None and p_check.membership_role == "ADMIN":
                    max_body_bytes = 48 * 1024 * 1024
                elif path == "/api/v2/uat/feedback" and p_check is not None:
                    max_body_bytes = 4 * 1024 * 1024
                elif self.public_hardening and p_check is None:
                    max_body_bytes = 16 * 1024
        if content_len > max_body_bytes:
            await self._send_json(writer, 413, {"error": "payload_too_large"})
            writer.close()
            return
        try:
            read_timeout = 15.0 if content_len > MAX_HTTP_BODY_BYTES else 5.0
            body = await asyncio.wait_for(reader.readexactly(content_len), timeout=read_timeout) if content_len > 0 else b""
        except Exception:
            try:
                await self._send_json(writer, 408, {"error": "request_body_timeout"})
            except Exception:
                pass
            writer.close()
            return

        try:
            await self._dispatch_http(writer, method.upper(), path, query, headers, body, pre_authed=pre_authed)
        except Exception as exc:
            try:
                await self._send_json(writer, 500, {"error": "internal_server_error", "detail": str(exc)})
            except Exception:
                pass
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass

    async def _dispatch_http(
        self,
        writer: asyncio.StreamWriter,
        method: str,
        path: str,
        query: dict[str, list[str]],
        headers: dict[str, str],
        body: bytes,
        *,
        pre_authed: tuple[bool, Principal | None] = (False, None),
    ) -> None:
        # 1. Public health, readiness & schema discovery (ZERO private world/ship leaks!)
        if method == "GET" and path in ("/health", "/api/v2/health"):
            await self._send_json(writer, 200, {
                "ok": True,
                "universe_id": self.runtime.universe_id,
                "lifecycle": self.runtime.lifecycle,
                "wire_v4": True,
            })
            return

        if method == "GET" and path in ("/ready", "/api/v2/ready"):
            ready = self.runtime.lifecycle in ("READY", "RUNNING")
            status = 200 if ready else 503
            await self._send_json(
                writer, status,
                {"ready": ready, "lifecycle": self.runtime.lifecycle, "sim_time_ns": str(self.runtime.clock.sim_time_ns)},
                "OK" if ready else "Service Unavailable",
            )
            return

        if method == "GET" and path == "/api/v2/hello":
            hello_doc = build_minimal_hello(
                universe_id=self.runtime.universe_id,
                epoch=self.runtime.epoch,
                catalogue_hash=self.catalogue.catalogue_hash,
                lifecycle=self.runtime.lifecycle,
            )
            hello_doc["server_capabilities"] = self._server_capabilities_dict()
            await self._send_json(writer, 200, hello_doc)
            return

        if method == "GET" and path == "/api/v2/openapi.json":
            p = DOCS_ROOT / "openapi_v2.json"
            if p.exists():
                await self._send_http(writer, 200, "OK", p.read_bytes())
            else:
                await self._send_json(writer, 404, {"error": "not_found"}, "Not Found")
            return

        if method == "GET" and path == "/api/v2/asyncapi.json":
            p = DOCS_ROOT / "asyncapi_v2.json"
            if p.exists():
                await self._send_http(writer, 200, "OK", p.read_bytes())
            else:
                await self._send_json(writer, 404, {"error": "not_found"}, "Not Found")
            return

        if method == "GET" and path == "/api/v1/theme/tokens.json" and THEME_TOKENS_PATH.exists():
            await self._send_http(writer, 200, "OK", THEME_TOKENS_PATH.read_bytes())
            return

        if path.startswith("/api/v1/"):
            handled = await self.v1_adapter.handle_http(writer, method, path, query, headers, body)
            if handled:
                return

        if method == "POST" and path == "/api/v2/auth/redeem-invite":
            client_ip = self._client_ip(writer, headers)
            if self.public_hardening:
                ok_auth, retry_s = self._check_rate_limit(self._auth_hits, client_ip, self.auth_rate_limit_per_min)
                if not ok_auth:
                    await self._send_json(
                        writer, 429,
                        {"ok": False, "error": "rate_limited", "retry_after_s": retry_s},
                        extra_headers={"Retry-After": str(retry_s)},
                    )
                    return
            try:
                inv_data = json.loads(body.decode("utf-8")) if body else {}
            except Exception:
                await self._send_json(writer, 400, {"ok": False, "error": "invalid_json"})
                return
            if not isinstance(inv_data, dict):
                await self._send_json(writer, 400, {"ok": False, "error": "invalid_json"})
                return
            raw_code = inv_data.get("invite_code")
            raw_name = inv_data.get("display_name")
            if raw_code is not None and not isinstance(raw_code, str):
                await self._send_json(writer, 400, {"ok": False, "error": "invalid_invite_code"})
                return
            if raw_name is not None and not isinstance(raw_name, str):
                await self._send_json(writer, 400, {"ok": False, "error": "invalid_display_name"})
                return
            inv_code = (raw_code or "").strip()
            disp_name = (raw_name or "").strip() or "Visiting Pilot"
            if not inv_code:
                await self._send_json(writer, 400, {"ok": False, "error": "invite_code_required"})
                return
            new_aid = f"acc_inv_{uuid.uuid4().hex[:8]}"
            res_inv = self.auth.redeem_invitation(inv_code, account_id=new_aid, display_name=disp_name[:48])
            if not res_inv.get("ok"):
                rsn = str(res_inv.get("reason", "invalid_invite_code"))
                code_st = 409 if rsn in ("invite_already_redeemed", "invite_revoked") else 400
                await self._send_json(writer, code_st, res_inv)
                return
            gmap = self.runtime.config.get("pu_invite_grants")
            inv_id_str = str(res_inv.get("invite_id", ""))
            grant_meta = gmap.pop(inv_id_str, None) if isinstance(gmap, dict) else None
            granted_ship_id = ""
            applied_roles: list[str] = []
            if isinstance(grant_meta, dict) and grant_meta.get("ship_id"):
                granted_ship_id = str(grant_meta["ship_id"])
                for r_name in (grant_meta.get("crew_roles") or ["HELM", "ENGINEERING", "OPS"]):
                    g_res = self.auth.apply_invite_ship_grant(res_inv["account_id"], granted_ship_id, str(r_name))
                    if g_res.get("ok"):
                        applied_roles.append(str(r_name).upper())
            if hasattr(self.store, "save_runtime") and not self.store.read_only:
                self.store.save_runtime(self.runtime, create_checkpoint=False)
            await self._send_json(writer, 200, {
                "ok": True,
                "account_id": res_inv["account_id"],
                "display_name": res_inv["display_name"],
                "role": res_inv["role"],
                "token": res_inv["token"],
                "ship_id": (granted_ship_id if applied_roles else None),
                "crew_roles": applied_roles,
            })
            return

        if method == "GET" and not path.startswith("/api/"):
            await self._serve_static(writer, path)
            return

        # 2. Authenticate bearer principal for all remaining /api/v2/* routes
        if pre_authed[0]:
            principal = pre_authed[1]
        else:
            if self.public_hardening:
                client_ip = self._client_ip(writer, headers)
                ok_peek, retry_p = self._check_rate_limit(self._auth_hits, client_ip, self.auth_rate_limit_per_min, record=False)
                if not ok_peek:
                    await self._send_json(
                        writer, 429,
                        {"error": "rate_limited", "retry_after_s": retry_p},
                        extra_headers={"Retry-After": str(retry_p)},
                    )
                    return
            principal = self._bearer_principal(headers)
        if principal is None:
            if self.public_hardening:
                client_ip = self._client_ip(writer, headers)
                ok_auth, retry_s = self._check_rate_limit(self._auth_hits, client_ip, self.auth_rate_limit_per_min)
                if not ok_auth:
                    await self._send_json(
                        writer, 429,
                        {"error": "rate_limited", "retry_after_s": retry_s},
                        extra_headers={"Retry-After": str(retry_s)},
                    )
                    return
            await self._send_json(writer, 401, {"error": "unauthorized"}, "Unauthorized")
            return

        data: dict[str, Any] = {}
        if body:
            try:
                parsed_body = json.loads(body.decode("utf-8"))
                if not isinstance(parsed_body, dict):
                    await self._send_json(writer, 400, {"error": "json_object_required"}, "Bad Request")
                    return
                data = parsed_body
            except Exception:
                await self._send_json(writer, 400, {"error": "invalid_json"}, "Bad Request")
                return

        if method == "GET" and path == "/api/v2/universe":
            cp_get = getattr(self.runtime, "_career_profile_get_fn", None)
            cp_payload = cp_get() if callable(cp_get) else {
                "profile_id": "STANDARD",
                "label": "Standard",
                "window_mult": 1.0,
                "cooldown_mult": 1.0,
                "default_coaching": "conservative",
            }
            await self._send_json(writer, 200, {
                "universe_id": self.runtime.universe_id,
                "name": self.runtime.name,
                "epoch": self.runtime.epoch,
                "lifecycle": self.runtime.lifecycle,
                "catalogue_version": self.catalogue.version,
                "catalogue_hash": self.catalogue.catalogue_hash,
                "clock": self.runtime.clock.snapshot_dict(),
                "career_profile": cp_payload,
                "server_capabilities": self._server_capabilities_dict(),
                "principal": {
                    "account_id": principal.account_id,
                    "display_name": principal.display_name,
                    "role": principal.membership_role,
                },
            })
            return

        if method == "GET" and path == "/api/v2/catalogue/bodies":
            raw_page = (query.get("page") or query.get("cursor") or ["0"])[0]
            page, err = self._parse_int(raw_page, field="page")
            if err or page is None or page < 0:
                await self._send_json(writer, 400, {"error": err or "invalid_page"})
                return
            parent_filt = str((query.get("parent_id") or [""])[0]).strip().lower() or None
            moon_filt = str((query.get("moon_filter") or ["ALL"])[0]).strip().upper()
            if moon_filt not in ("ALL", "MAJOR", "NAMED"):
                await self._send_json(writer, 400, {"error": f"invalid_moon_filter:{moon_filt}"})
                return
            await self._send_json(
                writer, 200,
                paginate_catalogue(
                    self.catalogue,
                    page=page,
                    max_frame_bytes=self.catalogue_page_bytes,
                    parent_id=parent_filt,
                    moon_filter=moon_filt,
                ),
            )
            return

        if method == "GET" and path == "/api/v2/catalogue/ephemeris":
            from .sol_moons_data import sol_moon_catalogue_summary

            raw_ep = (query.get("epoch_ns") or [""])[0].strip()
            if raw_ep:
                ep_ns, err = self._parse_int(raw_ep, field="epoch_ns")
                if err or ep_ns is None:
                    await self._send_json(writer, 400, {"error": err or "invalid_epoch_ns"})
                    return
            else:
                ep_ns = int(self.runtime.clock.sim_time_ns)
            try:
                self.catalogue.check_validity_epoch(ep_ns)
            except ValueError as exc:
                await self._send_json(writer, 400, {"error": str(exc)})
                return

            parent_filt = str((query.get("parent_id") or [""])[0]).strip().lower()
            raw_ids = str((query.get("body_ids") or [""])[0]).strip()
            want_ids = {s.strip().lower() for s in raw_ids.split(",") if s.strip()} if raw_ids else set()
            moon_filt = str((query.get("moon_filter") or ["ALL"])[0]).strip().upper()
            if moon_filt not in ("ALL", "MAJOR", "NAMED"):
                await self._send_json(writer, 400, {"error": f"invalid_moon_filter:{moon_filt}"})
                return

            rows_out: list[dict[str, Any]] = []
            for bid in sorted(self.catalogue.bodies.keys()):
                b = self.catalogue.bodies[bid]
                if want_ids and bid not in want_ids:
                    continue
                if parent_filt and bid != parent_filt and b.parent_id != parent_filt:
                    continue
                if not want_ids and b.kind == "MOON":
                    mc = str(b.moon_class or "MAJOR").upper()
                    if moon_filt == "MAJOR" and mc != "MAJOR" and not b.is_gravity_perturber:
                        continue
                    if moon_filt == "NAMED" and mc == "PROVISIONAL":
                        continue
                r_par, v_par = self.catalogue.body_state_parent_bci(bid, ep_ns)
                sv_sol = self.catalogue.body_state_sol(bid, ep_ns)
                period_s = None
                if b.parent_id is not None and b.elements is not None and b.parent_id in self.catalogue.bodies:
                    period_s = round(b.elements.period_s(self.catalogue.bodies[b.parent_id].gm_m3_s2), 3)
                rows_out.append({
                    "body_id": bid,
                    "name": b.name,
                    "kind": b.kind,
                    "parent_id": b.parent_id,
                    "designation": b.designation,
                    "moon_class": b.moon_class,
                    "provenance": b.provenance or b.citation,
                    "uncertainty": b.uncertainty or "WELL_DETERMINED",
                    "is_gravity_perturber": bool(b.is_gravity_perturber),
                    "radius_m": float(b.radius_m),
                    "gm_m3_s2": float(b.gm_m3_s2),
                    "period_s": period_s,
                    "position_parent_m": [round(c, 3) for c in r_par],
                    "velocity_parent_mps": [round(c, 6) for c in v_par],
                    "position_sol_m": [round(c, 3) for c in sv_sol.position_m],
                    "velocity_sol_mps": [round(c, 6) for c in sv_sol.velocity_mps],
                })
            await self._send_json(writer, 200, {
                "ok": True,
                "catalogue_version": self.catalogue.version,
                "catalogue_hash": self.catalogue.catalogue_hash,
                "sim_time_ns": str(self.runtime.clock.sim_time_ns),
                "epoch_ns": str(ep_ns),
                "summary": sol_moon_catalogue_summary(self.catalogue),
                "count": len(rows_out),
                "bodies": rows_out,
            })
            return

        if method == "GET" and path == "/api/v2/catalogue/network":
            net = build_sol_supply_network(self.catalogue)
            await self._send_json(writer, 200, net.public_summary())
            return

        if method == "GET" and path == "/api/v2/logistics/summary":
            if self.logistics_handler is not None and hasattr(self.logistics_handler, "public_summary"):
                await self._send_json(writer, 200, self.logistics_handler.public_summary())
                return
            net = build_sol_supply_network(self.catalogue)
            reg_rows = []
            by_reg: dict[str, int] = {}
            for p in net.stations.values():
                by_reg[p.region_id] = by_reg.get(p.region_id, 0) + 1
            for rid in sorted(by_reg.keys()):
                reg_rows.append({
                    "region_id": rid,
                    "station_count": by_reg[rid],
                    "active_vessels": 0,
                    "en_route_vessels": 0,
                    "npc_dispatches": 0,
                    "contracts_completed": 0,
                    "refuel_chain_ok": True,
                })
            await self._send_json(writer, 200, {
                "ok": True,
                "enabled": False,
                "sim_time_ns": int(self.runtime.clock.sim_time_ns),
                "total_npc_vessels": 0,
                "active_npc_vessels": 0,
                "trips_completed": 0,
                "contracts_generated": 0,
                "contracts_completed": 0,
                "recipes_completed": 0,
                "phantom_replenishments": 0,
                "refuelling_chains_ok": True,
                "regions": reg_rows,
            })
            return

        if method == "GET" and path == "/api/v2/ships":
            from ..mission_brief import humanize_id

            only_ctrl = str((query.get("controllable") or [""])[0]).strip().lower() in ("1", "true", "yes")
            vis = self.auth.visible_ship_ids(principal.account_id)
            ships = []
            for sid in vis:
                sn = self.auth.scoped_snapshot(principal.account_id, sid)
                if sn is None:
                    continue
                roles = sorted(self.auth.roles_for_ship(principal.account_id, sid))
                controllable = bool(self.auth.can_command_ship(principal.account_id, sid))
                if only_ctrl and not controllable:
                    continue
                rec = self.runtime.registry.get(sid)
                is_npc = bool(getattr(rec, "is_npc", False)) or str(sid).startswith("npc_")
                node = None
                if self.autonomy_handler is not None and hasattr(self.autonomy_handler, "scheduler"):
                    node = self.autonomy_handler.scheduler.nodes.get(sid)
                drive_profile = ""
                fidelity = str(sn.get("entity_lifecycle") or "ACTIVE")
                docked_station_id = sn.get("docked_station_id")
                primary_body_id = str(sn.get("primary_body_id") or "")
                if not primary_body_id:
                    f_raw = sn.get("frame")
                    f_id = str(f_raw.get("id") if isinstance(f_raw, dict) else (sn.get("frame_id") or "BCI:ceres"))
                    primary_body_id = f_id.split(":", 1)[-1] if ":" in f_id else f_id
                if node is not None:
                    if getattr(node, "profile", None) is not None:
                        drive_profile = str(node.profile.profile_id)
                    fidelity = str(getattr(node, "fidelity", fidelity))
                    docked_station_id = getattr(node, "docked_station_id", docked_station_id)
                    if getattr(node, "primary_body_id", ""):
                        primary_body_id = str(node.primary_body_id)

                docked_station_name = ""
                if docked_station_id and self.catalogue is not None:
                    st_obj = self.catalogue.stations.get(str(docked_station_id))
                    docked_station_name = st_obj.name if st_obj is not None else humanize_id(str(docked_station_id))

                eng_d = sn.get("engineering") if isinstance(sn.get("engineering"), dict) else {}
                main_fuel_kg = float(eng_d.get("main_fuel_kg", sn.get("main_fuel_kg", 0.0)) or 0.0)
                main_fuel_cap_kg = float(eng_d.get("main_fuel_cap_kg", sn.get("main_fuel_cap_kg", 600.0)) or 600.0)
                hull_integrity = float(eng_d.get("hull_integrity", 1.0) or 1.0)
                temp_k = float(eng_d.get("temp_k", sn.get("drive_temp_k", 300.0)) or 300.0)

                cargo_mass_kg = 0.0
                cargo_cap_kg = 2000.0
                active_contract_id = ""
                active_contract_title = ""
                if self.service_handler is not None and hasattr(self.service_handler, "ship_cargo_snapshot"):
                    csnap = self.service_handler.ship_cargo_snapshot(sid, account_id=principal.account_id)
                    if csnap.get("ok"):
                        cargo_mass_kg = float(csnap.get("cargo_mass_kg", 0.0) or 0.0)
                        cargo_cap_kg = float(csnap.get("cargo_cap_kg", 2000.0) or 2000.0)
                        for c_row in csnap.get("contracts") or []:
                            if c_row.get("assigned_ship_id") == sid and c_row.get("status") in ("ACCEPTED", "IN_PROGRESS", "RESERVED"):
                                active_contract_id = str(c_row.get("contract_id") or "")
                                active_contract_title = str(c_row.get("title") or active_contract_id)
                                break

                active_plan_status = "IDLE"
                active_plan_dest_id = ""
                active_plan_dest_name = ""
                if self.autonomy_handler is not None and hasattr(self.autonomy_handler, "active_plan_for_ship"):
                    ap_obj = self.autonomy_handler.active_plan_for_ship(sid)
                    if ap_obj is not None:
                        active_plan_status = str(getattr(ap_obj, "status", "IDLE") or "IDLE").upper()
                        active_plan_dest_id = str(getattr(ap_obj, "dest_station_id", "") or "")
                        if active_plan_dest_id and self.catalogue is not None:
                            d_obj = self.catalogue.stations.get(active_plan_dest_id)
                            active_plan_dest_name = d_obj.name if d_obj is not None else humanize_id(active_plan_dest_id)

                active_charter_status = "IDLE"
                active_charter_mode = ""
                fn_cg = getattr(self.runtime, "_charter_get_fn", None)
                if callable(fn_cg) and not is_npc:
                    try:
                        ch_res = fn_cg(sid)
                        ch_d = (ch_res or {}).get("charter") or {}
                        if isinstance(ch_d, dict) and ch_d.get("status"):
                            active_charter_status = str(ch_d.get("status") or "IDLE").upper()
                            active_charter_mode = str(ch_d.get("mode") or "")
                    except Exception:
                        pass

                attn_lvl = "OK"
                if hull_integrity < 0.75 or temp_k >= 820.0:
                    attn_lvl = "ALERT"
                elif main_fuel_kg < 45.0:
                    attn_lvl = "WARN"

                row_out: dict[str, Any] = {
                    "ship_id": sid,
                    "display_name": humanize_id(sid),
                    "hull_id": sn.get("hull_id"),
                    "drive_profile": drive_profile,
                    "fidelity": fidelity,
                    "primary_body_id": primary_body_id,
                    "docked_station_id": docked_station_id,
                    "docked_station_name": docked_station_name,
                    "main_fuel_kg": round(main_fuel_kg, 2),
                    "main_fuel_cap_kg": round(main_fuel_cap_kg, 2),
                    "hull_integrity": round(hull_integrity, 4),
                    "temp_k": round(temp_k, 1),
                    "cargo_mass_kg": round(cargo_mass_kg, 2),
                    "cargo_cap_kg": round(cargo_cap_kg, 2),
                    "active_contract_id": active_contract_id,
                    "active_contract_title": active_contract_title,
                    "active_plan_status": active_plan_status,
                    "active_plan_dest_id": active_plan_dest_id,
                    "active_plan_dest_name": active_plan_dest_name,
                    "active_charter_status": active_charter_status,
                    "active_charter_mode": active_charter_mode,
                    "attention_level": attn_lvl,
                    "lifecycle": sn.get("entity_lifecycle"),
                    "frame": sn.get("frame"),
                    "roles": roles,
                    "controllable": controllable,
                    "is_npc": is_npc,
                }
                if sn.get("visual_model"):
                    row_out["visual_model"] = sn.get("visual_model")
                ships.append(row_out)
            ships.sort(key=lambda row: (not row["controllable"], row["is_npc"], str(row["ship_id"])))
            await self._send_json(writer, 200, {"ships": ships})
            return

        # 3. Scoped Ship endpoints: uniform 404 {"error": "not_visible"} for BOTH unknown & unauthorized ships!
        parts = [p for p in path.split("/") if p]
        if len(parts) >= 4 and parts[0] == "api" and parts[1] == "v2" and parts[2] == "ships":
            ship_id = parts[3]
            if not self.auth.can_view_ship(principal.account_id, ship_id):
                await self._send_json(writer, 404, {"error": "not_visible"}, "Not Found")
                return

            sub = parts[4:]
            if method == "GET" and sub == ["state"]:
                note_watch = getattr(self.runtime, "_note_captain_watch_fn", None)
                if note_watch is not None:
                    note_watch(principal.account_id, ship_id)
                sn = self._build_ship_snapshot(principal.account_id, ship_id)
                if sn is None:
                    await self._send_json(writer, 404, {"error": "not_visible"}, "Not Found")
                    return
                await self._send_json(writer, 200, sn)
                return

            if method == "GET" and sub == ["events"]:
                after_seq, err = self._parse_int((query.get("after_seq") or ["0"])[0], field="after_seq")
                if err or after_seq is None or after_seq < 0:
                    await self._send_json(writer, 400, {"error": err or "invalid_after_seq"})
                    return
                evs = [
                    e for e in self.runtime.events_log
                    if e.get("entity_id") == ship_id and int(e.get("event_seq", 0)) > after_seq
                ]
                await self._send_json(writer, 200, {"ship_id": ship_id, "events": evs})
                return

            if method == "POST" and sub == ["commands"]:
                cmd_id = str(data.get("command_id") or headers.get("idempotency-key") or uuid.uuid4().hex)
                cmd_raw = data["command"] if "command" in data else data
                if not isinstance(cmd_raw, dict):
                    await self._send_json(writer, 400, {"error": "invalid_command_object"})
                    return
                cmd = dict(cmd_raw)
                cmd["ship_id"] = ship_id
                kind = str(cmd.get("type", "")).lower()
                if kind in ("shipos", "chat"):
                    raw_sess_h = str(data.get("session") or "http").strip() or "http"
                    sess_h = raw_sess_h if (raw_sess_h == principal.account_id or raw_sess_h.startswith(f"{principal.account_id}:")) else f"{principal.account_id}:{raw_sess_h}"
                    if kind == "shipos":
                        fn_s = getattr(self.runtime, "_shipos_handler", None)
                        if fn_s is None:
                            await self._send_json(writer, 501, {"status": "denied", "reason": "shipos_unavailable"})
                            return
                        r_s = fn_s(ship_id, principal_id=principal.account_id, session=sess_h, line=str(cmd.get("line", "")), command_id=cmd_id)
                        out_s = {"status": "accepted" if r_s.get("ok") else "denied", **r_s}
                        await self._send_json(writer, int(r_s.get("http_status", 200 if r_s.get("ok") else 400)), out_s)
                        return
                    if not self.auth.can_command_ship(principal.account_id, ship_id):
                        await self._send_json(writer, 403, {"status": "denied", "error": "forbidden_role", "reason": "observer_read_only"})
                        return
                    fn_c = getattr(self.runtime, "_chat_handler", None)
                    if fn_c is None:
                        await self._send_json(writer, 501, {"status": "denied", "reason": "chat_unavailable"})
                        return
                    r_c = fn_c(ship_id, principal_id=principal.account_id, session=sess_h, text=str(cmd.get("text", "")))
                    out_c = {"status": "accepted" if r_c.get("ok") else "denied", **r_c}
                    await self._send_json(writer, 200 if r_c.get("ok") else 400, out_c)
                    return
                if kind in ("claim", "release", "handoff_offer", "handoff_accept", "handoff_cancel", "arm", "input", "cut", "undock", "dock", "assist", "abort_assist", "tether", "engineering", "ops", "command", "watch_officer", "resupply_ship", "c2_order", "c2_cancel", "extract_deposit"):
                    if kind in ("engineering", "resupply_ship", "extract_deposit"):
                        seat = "engineering"
                    elif kind == "ops":
                        seat = "ops"
                    elif kind in ("command", "watch_officer", "c2_order", "c2_cancel"):
                        seat = "command"
                    elif kind in ("arm", "input", "cut", "undock", "dock", "assist", "abort_assist", "tether"):
                        seat = "helm"
                    else:
                        seat = str(cmd.get("seat", "helm")).lower()
                    if not self.auth.can_claim_seat(principal.account_id, ship_id, seat):
                        await self._send_json(writer, 403, {"error": "forbidden_role", "seat": seat})
                        return
                elif kind in (
                    "select_target",
                    "fire",
                    "launch_torpedo",
                    "launch_ordnance",
                    "launch_countermeasure",
                    "set_pdc_mode",
                    "sensor_ping",
                    "salvage_wreck",
                    "cic_pin",
                    "c2_response",
                    "hail_reply",
                    "decode_black_box",
                    "lobby_ready",
                    "prospect_deposit",
                ):
                    if not self.auth.can_command_ship(principal.account_id, ship_id):
                        await self._send_json(writer, 403, {"error": "forbidden_role", "reason": "observer_read_only"})
                        return
                raw_sess = str(data.get("session") or "http").strip() or "http"
                if raw_sess == principal.account_id or raw_sess.startswith(f"{principal.account_id}:"):
                    sess_id = raw_sess
                else:
                    sess_id = f"{principal.account_id}:{raw_sess}"
                out = self.store.execute_durable_command(
                    self.runtime,
                    principal_id=principal.account_id,
                    command_id=cmd_id,
                    command=cmd,
                    session=sess_id,
                )
                code = 409 if out.get("status") == "conflict" else (200 if out.get("status") == "accepted" else (404 if out.get("reason") == "not_visible" else 400))
                await self._send_json(writer, code, out)
                return

            if method == "GET" and sub == ["grants"]:
                res = self.auth.list_ship_grants(principal.account_id, ship_id)
                await self._send_json(writer, 200 if res.get("ok") else 403, res)
                return

            if method == "POST" and sub == ["grants"]:
                res = self.auth.grant_ship_role(
                    principal.account_id, ship_id,
                    str(data.get("account_id", "")), str(data.get("role", "")),
                )
                if res.get("ok"):
                    st_code = 200
                else:
                    rsn = str(res.get("reason", ""))
                    st_code = 400 if rsn.startswith("invalid_role") else (404 if rsn == "target_not_member" else 403)
                await self._send_json(writer, st_code, res)
                return

            if method == "DELETE" and len(sub) == 2 and sub[0] == "grants":
                res = self.auth.revoke_grant(principal.account_id, ship_id, sub[1])
                await self._send_json(writer, 200 if res.get("ok") else 404, res)
                return

            if method == "POST" and sub == ["plans"] and self.planner_handler is not None:
                if not self.auth.can_command_ship(principal.account_id, ship_id):
                    await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": "observer_read_only"})
                    return
                if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                    await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                    return
                t0_p = time.perf_counter()
                res = self.planner_handler(ship_id=ship_id, principal_id=principal.account_id, request=data)
                self._gw_planner_latencies_ms.append(round((time.perf_counter() - t0_p) * 1000.0, 3))
                await self._send_json(writer, 200 if res.get("ok") else 400, res)
                return

            if method == "POST" and sub == ["plans", "advance-to-milestone"]:
                if self.advance_milestone_handler is None:
                    await self._send_json(writer, 501, {"ok": False, "error": "advance_milestone_not_configured"})
                    return
                if not self.auth.can_command_ship(principal.account_id, ship_id):
                    await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": "observer_read_only"})
                    return
                if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                    await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                    return
                ms_name = str(data.get("milestone") or "NEXT_FLIP").strip().upper()
                res = self.advance_milestone_handler(
                    ship_id=ship_id,
                    principal_id=principal.account_id,
                    milestone=ms_name,
                )
                await self._send_json(writer, 200 if res.get("ok") else int(res.get("http_status", 400)), res)
                return

            if method == "POST" and sub == ["services"] and self.service_handler is not None:
                if not self.auth.can_command_ship(principal.account_id, ship_id):
                    await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": "observer_read_only"})
                    return
                if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                    await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                    return
                svc_req = dict(data)
                if "command_id" not in svc_req and headers.get("idempotency-key"):
                    svc_req["command_id"] = headers["idempotency-key"]
                res = self.service_handler.request_service(ship_id=ship_id, principal_id=principal.account_id, request=svc_req)
                await self._send_json(writer, 200 if res.get("ok") else int(res.get("http_status", 400)), res)
                return

            if method == "POST" and sub in (["engineering"], ["ops"], ["command"]):
                seat_req = sub[0]
                if not self.auth.can_claim_seat(principal.account_id, ship_id, seat_req):
                    await self._send_json(writer, 403, {"error": "forbidden_role", "seat": seat_req})
                    return
                cmd_id = str(data.get("command_id") or headers.get("idempotency-key") or uuid.uuid4().hex)
                raw_sess = str(data.get("session") or "http").strip() or "http"
                sess_id = raw_sess if (raw_sess == principal.account_id or raw_sess.startswith(f"{principal.account_id}:")) else f"{principal.account_id}:{raw_sess}"
                cmd = {
                    "type": seat_req,
                    "ship_id": ship_id,
                    "action": str(data.get("action", "")).strip(),
                    "params": data.get("params") if isinstance(data.get("params"), dict) else {k: v for k, v in data.items() if k not in ("action", "command_id", "session")},
                }
                out = self.store.execute_durable_command(
                    self.runtime,
                    principal_id=principal.account_id,
                    command_id=cmd_id,
                    command=cmd,
                    session=sess_id,
                )
                code = 409 if out.get("status") == "conflict" else (200 if out.get("status") == "accepted" else 400)
                await self._send_json(writer, code, out)
                return

            if method == "POST" and sub == ["resupply"]:
                if not self.auth.can_claim_seat(principal.account_id, ship_id, "engineering"):
                    await self._send_json(writer, 403, {"error": "forbidden_role", "seat": "engineering"})
                    return
                cmd_id = str(data.get("command_id") or headers.get("idempotency-key") or uuid.uuid4().hex)
                raw_sess = str(data.get("session") or "http").strip() or "http"
                sess_id = raw_sess if (raw_sess == principal.account_id or raw_sess.startswith(f"{principal.account_id}:")) else f"{principal.account_id}:{raw_sess}"
                cmd = {
                    "type": "resupply_ship",
                    "ship_id": ship_id,
                    "target_ship_id": str(data.get("target_ship_id") or data.get("target_ship") or "").strip(),
                    "resource": str(data.get("resource", "")).strip(),
                    "amount": data.get("amount"),
                }
                out = self.store.execute_durable_command(
                    self.runtime,
                    principal_id=principal.account_id,
                    command_id=cmd_id,
                    command=cmd,
                    session=sess_id,
                )
                code = 409 if out.get("status") == "conflict" else (200 if out.get("status") == "accepted" else 400)
                await self._send_json(writer, code, out)
                return

            if method == "POST" and sub == ["cic-pins"]:
                if not self.auth.can_command_ship(principal.account_id, ship_id):
                    await self._send_json(writer, 403, {"error": "forbidden_role", "reason": "observer_read_only"})
                    return
                cmd_id = str(data.get("command_id") or headers.get("idempotency-key") or uuid.uuid4().hex)
                raw_sess = str(data.get("session") or "http").strip() or "http"
                sess_id = raw_sess if (raw_sess == principal.account_id or raw_sess.startswith(f"{principal.account_id}:")) else f"{principal.account_id}:{raw_sess}"
                cmd = dict(data)
                cmd["type"] = "cic_pin"
                cmd["ship_id"] = ship_id
                out = self.store.execute_durable_command(
                    self.runtime,
                    principal_id=principal.account_id,
                    command_id=cmd_id,
                    command=cmd,
                    session=sess_id,
                )
                code = 409 if out.get("status") == "conflict" else (200 if out.get("status") == "accepted" else 400)
                await self._send_json(writer, code, out)
                return

            if method == "POST" and sub == ["c2", "orders"]:
                if not self.auth.can_claim_seat(principal.account_id, ship_id, "command"):
                    await self._send_json(writer, 403, {"error": "forbidden_role", "seat": "command"})
                    return
                cmd_id = str(data.get("command_id") or headers.get("idempotency-key") or uuid.uuid4().hex)
                raw_sess = str(data.get("session") or "http").strip() or "http"
                sess_id = raw_sess if (raw_sess == principal.account_id or raw_sess.startswith(f"{principal.account_id}:")) else f"{principal.account_id}:{raw_sess}"
                cmd = dict(data)
                cmd["type"] = "c2_order"
                cmd["ship_id"] = ship_id
                out = self.store.execute_durable_command(
                    self.runtime,
                    principal_id=principal.account_id,
                    command_id=cmd_id,
                    command=cmd,
                    session=sess_id,
                )
                code = 409 if out.get("status") == "conflict" else (200 if out.get("status") == "accepted" else 400)
                await self._send_json(writer, code, out)
                return

            if method == "POST" and sub == ["c2", "respond"]:
                if not self.auth.can_command_ship(principal.account_id, ship_id):
                    await self._send_json(writer, 403, {"error": "forbidden_role", "reason": "observer_read_only"})
                    return
                cmd_id = str(data.get("command_id") or headers.get("idempotency-key") or uuid.uuid4().hex)
                raw_sess = str(data.get("session") or "http").strip() or "http"
                sess_id = raw_sess if (raw_sess == principal.account_id or raw_sess.startswith(f"{principal.account_id}:")) else f"{principal.account_id}:{raw_sess}"
                cmd = {
                    "type": "c2_response",
                    "ship_id": ship_id,
                    "order_id": str(data.get("order_id", "")).strip(),
                    "decision": str(data.get("decision", "")).strip(),
                }
                out = self.store.execute_durable_command(
                    self.runtime,
                    principal_id=principal.account_id,
                    command_id=cmd_id,
                    command=cmd,
                    session=sess_id,
                )
                code = 409 if out.get("status") == "conflict" else (200 if out.get("status") == "accepted" else 400)
                await self._send_json(writer, code, out)
                return

            if method == "POST" and sub == ["c2", "cancel"]:
                if not self.auth.can_claim_seat(principal.account_id, ship_id, "command"):
                    await self._send_json(writer, 403, {"error": "forbidden_role", "seat": "command"})
                    return
                cmd_id = str(data.get("command_id") or headers.get("idempotency-key") or uuid.uuid4().hex)
                raw_sess = str(data.get("session") or "http").strip() or "http"
                sess_id = raw_sess if (raw_sess == principal.account_id or raw_sess.startswith(f"{principal.account_id}:")) else f"{principal.account_id}:{raw_sess}"
                cmd = {
                    "type": "c2_cancel",
                    "ship_id": ship_id,
                    "order_id": str(data.get("order_id", "")).strip(),
                }
                out = self.store.execute_durable_command(
                    self.runtime,
                    principal_id=principal.account_id,
                    command_id=cmd_id,
                    command=cmd,
                    session=sess_id,
                )
                code = 409 if out.get("status") == "conflict" else (200 if out.get("status") == "accepted" else 400)
                await self._send_json(writer, code, out)
                return

            if method == "POST" and sub == ["tether"]:
                if not self.auth.can_claim_seat(principal.account_id, ship_id, "helm"):
                    await self._send_json(writer, 403, {"error": "forbidden_role", "seat": "helm"})
                    return
                cmd_id = str(data.get("command_id") or headers.get("idempotency-key") or uuid.uuid4().hex)
                raw_sess = str(data.get("session") or "http").strip() or "http"
                sess_id = raw_sess if (raw_sess == principal.account_id or raw_sess.startswith(f"{principal.account_id}:")) else f"{principal.account_id}:{raw_sess}"
                cmd = {
                    "type": "tether",
                    "ship_id": ship_id,
                    "action": str(data.get("action", "")).strip(),
                    "params": data.get("params") if isinstance(data.get("params"), dict) else {k: v for k, v in data.items() if k not in ("action", "command_id", "session")},
                }
                out = self.store.execute_durable_command(
                    self.runtime,
                    principal_id=principal.account_id,
                    command_id=cmd_id,
                    command=cmd,
                    session=sess_id,
                )
                code = 409 if out.get("status") == "conflict" else (200 if out.get("status") == "accepted" else 400)
                await self._send_json(writer, code, out)
                return

            if method == "POST" and sub == ["shipos"]:
                fn = getattr(self.runtime, "_shipos_handler", None)
                if fn is None:
                    await self._send_json(writer, 501, {"ok": False, "error": "shipos_unavailable"})
                    return
                cmd_id = str(data.get("command_id") or headers.get("idempotency-key") or "") or None
                raw_sess = str(data.get("session") or "http").strip() or "http"
                sess_id = raw_sess if (raw_sess == principal.account_id or raw_sess.startswith(f"{principal.account_id}:")) else f"{principal.account_id}:{raw_sess}"
                res = fn(
                    ship_id,
                    principal_id=principal.account_id,
                    session=sess_id,
                    line=str(data.get("line", "")),
                    command_id=cmd_id,
                )
                await self._send_json(writer, int(res.get("http_status", 200 if res.get("ok") else 400)), res)
                return

            if method == "POST" and sub == ["chat"]:
                if not self.auth.can_command_ship(principal.account_id, ship_id):
                    await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": "observer_read_only"})
                    return
                fn = getattr(self.runtime, "_chat_handler", None)
                if fn is None:
                    await self._send_json(writer, 501, {"ok": False, "error": "chat_unavailable"})
                    return
                raw_sess = str(data.get("session") or "http").strip() or "http"
                sess_id = raw_sess if (raw_sess == principal.account_id or raw_sess.startswith(f"{principal.account_id}:")) else f"{principal.account_id}:{raw_sess}"
                res = fn(
                    ship_id,
                    principal_id=principal.account_id,
                    session=sess_id,
                    text=str(data.get("text", "")),
                )
                await self._send_json(writer, 200 if res.get("ok") else 400, res)
                return

            if method == "POST" and sub == ["commission-replacement"]:
                if not self.auth.can_command_ship(principal.account_id, ship_id):
                    await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": "observer_read_only"})
                    return
                if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                    await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                    return
                fn = self.commission_replacement_handler or getattr(self.runtime, "_commission_replacement_fn", None)
                if fn is None:
                    await self._send_json(writer, 501, {"ok": False, "error": "commission_unavailable"})
                    return
                res = fn(
                    ship_id,
                    station_id=data.get("station_id"),
                    principal_id=principal.account_id,
                    hull_id=data.get("hull_id"),
                    drive_profile=data.get("drive_profile"),
                )
                await self._send_json(writer, 200 if res.get("ok") else int(res.get("http_status", 400)), res)
                return

            if method == "GET" and sub == ["drydock"]:
                fn = getattr(self.runtime, "_drydock_get_fn", None)
                if fn is None:
                    await self._send_json(writer, 501, {"ok": False, "error": "drydock_unavailable"})
                    return
                res = fn(ship_id, account_id=principal.account_id)
                await self._send_json(writer, 200 if res.get("ok") else int(res.get("http_status", 400)), res)
                return

            if method == "POST" and sub == ["drydock", "refit"]:
                roles_d = self.auth.roles_for_ship(principal.account_id, ship_id)
                if not (roles_d & {"CAPTAIN", "ENGINEERING", "LOGISTICS"}):
                    await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": "drydock_refit_role_required"})
                    return
                if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                    await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                    return
                fn = getattr(self.runtime, "_drydock_refit_fn", None)
                if fn is None:
                    await self._send_json(writer, 501, {"ok": False, "error": "drydock_unavailable"})
                    return
                cmd_id = str(data.get("command_id") or headers.get("idempotency-key") or "") or None
                qrev = int(data["quote_revision"]) if data.get("quote_revision") is not None else None
                res = fn(
                    ship_id,
                    loadout_id=str(data.get("loadout_id", "")),
                    principal_id=principal.account_id,
                    command_id=cmd_id,
                    quote_revision=qrev,
                )
                await self._send_json(writer, 200 if res.get("ok") else int(res.get("http_status", 400)), res)
                return

            if method == "POST" and sub == ["drydock", "purchase-ship"]:
                roles_p = self.auth.roles_for_ship(principal.account_id, ship_id)
                if not (roles_p & {"CAPTAIN", "LOGISTICS"}):
                    await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": "shipyard_purchase_role_required"})
                    return
                if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                    await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                    return
                fn = getattr(self.runtime, "_drydock_purchase_fn", None)
                if fn is None:
                    await self._send_json(writer, 501, {"ok": False, "error": "drydock_unavailable"})
                    return
                cmd_id = str(data.get("command_id") or headers.get("idempotency-key") or "") or None
                res = fn(
                    ship_id,
                    hull_id=str(data.get("hull_id", "")),
                    drive_profile=data.get("drive_profile"),
                    loadout_id=str(data.get("loadout_id", "standard") or "standard"),
                    ship_id=data.get("ship_id"),
                    principal_id=principal.account_id,
                    command_id=cmd_id,
                )
                await self._send_json(writer, 200 if res.get("ok") else int(res.get("http_status", 400)), res)
                return

            if method == "GET" and sub == ["cargo"] and self.service_handler is not None:
                if not hasattr(self.service_handler, "ship_cargo_snapshot"):
                    await self._send_json(writer, 404, {"error": "trade_unavailable"})
                    return
                res = self.service_handler.ship_cargo_snapshot(ship_id, account_id=principal.account_id)
                await self._send_json(writer, 200 if res.get("ok") else 404, res)
                return

            if method == "POST" and sub == ["trade"] and self.service_handler is not None:
                if not hasattr(self.service_handler, "execute_trade"):
                    await self._send_json(writer, 404, {"error": "trade_unavailable"})
                    return
                if not self.auth.can_trade_ship(principal.account_id, ship_id):
                    rsn = "observer_read_only" if not self.auth.can_command_ship(principal.account_id, ship_id) else "trade_role_required"
                    await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": rsn})
                    return
                if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                    await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                    return
                amt_kg: float | None = None
                amt_units: float | None = None
                if data.get("amount_kg") is not None:
                    amt_kg, err_k = self._parse_float(data.get("amount_kg"), field="amount_kg")
                    if err_k:
                        await self._send_json(writer, 400, {"ok": False, "reason": err_k})
                        return
                if data.get("amount_units") is not None:
                    amt_units, err_u = self._parse_float(data.get("amount_units"), field="amount_units")
                    if err_u:
                        await self._send_json(writer, 400, {"ok": False, "reason": err_u})
                        return
                res = self.service_handler.execute_trade(
                    ship_id=ship_id,
                    principal_id=principal.account_id,
                    action=str(data.get("action", "")),
                    commodity_id=data.get("commodity_id"),
                    amount_kg=amt_kg,
                    amount_units=amt_units,
                    contract_id=data.get("contract_id"),
                    station_id=data.get("station_id"),
                    berth_id=data.get("berth_id"),
                    immediate=bool(data.get("immediate", False)),
                    settle_partial=bool(data.get("settle_partial", False)),
                    command_id=self._command_id(data, headers),
                )
                await self._send_json(writer, self._trade_http_status(res), res)
                return

            if sub == ["standing-orders"] and self.autonomy_handler is not None:
                if method == "GET":
                    await self._send_json(writer, 200, self.autonomy_handler.get_standing_orders(ship_id))
                    return
                if method == "PUT":
                    if not self.auth.can_command_ship(principal.account_id, ship_id):
                        await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": "observer_read_only"})
                        return
                    if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                        await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                        return
                    res = self.autonomy_handler.set_standing_orders(ship_id, principal.account_id, data)
                    await self._send_json(writer, 200 if res.get("ok") else 400, res)
                    return

            if sub == ["comms"]:
                comms = self.comms_handler or getattr(self.autonomy_handler, "comms_handler", None)
                if comms is None:
                    await self._send_json(writer, 404, {"ok": False, "error": "comms_unavailable"})
                    return
                if method == "GET":
                    raw_tgt = (query.get("target_id") or [""])[0]
                    tgt = raw_tgt.strip() or None
                    if tgt is not None and hasattr(comms, "_target_visible") and not comms._target_visible(principal.account_id, tgt):
                        await self._send_json(writer, 404, {"ok": False, "error": "not_visible"})
                        return
                    res = comms.list_ship_comms(ship_id, target_id=tgt, account_id=principal.account_id, trade=self.service_handler)
                    await self._send_json(writer, 200 if res.get("ok") else 404, res)
                    return
                if method == "POST":
                    if not self.auth.can_command_ship(principal.account_id, ship_id):
                        await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": "observer_read_only"})
                        return
                    if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                        await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                        return
                    res = comms.send_message(
                        ship_id=ship_id,
                        principal_id=principal.account_id,
                        target_id=str(data.get("target_id", "")),
                        body=str(data.get("body", "")),
                        kind=str(data.get("kind", "HAIL")),
                    )
                    if res.get("ok"):
                        st_code = 200
                    elif res.get("reason") in ("target_not_visible", "not_visible"):
                        st_code = 404
                    else:
                        st_code = 400
                    await self._send_json(writer, st_code, res)
                    return
                await self._send_json(writer, 405, {"error": "method_not_allowed"})
                return

            if method == "POST" and sub == ["comms", "reply"]:
                if not self.auth.can_command_ship(principal.account_id, ship_id):
                    await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": "observer_read_only"})
                    return
                if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                    await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                    return
                fn_r = getattr(self.runtime, "_comms_reply_fn", None)
                if fn_r is None:
                    await self._send_json(writer, 404, {"ok": False, "error": "comms_unavailable"})
                    return
                raw_sess = str(data.get("session") or "http").strip() or "http"
                sess_id = raw_sess if (raw_sess == principal.account_id or raw_sess.startswith(f"{principal.account_id}:")) else f"{principal.account_id}:{raw_sess}"
                res = fn_r(
                    ship_id,
                    hail_id=str(data.get("hail_id") or "").strip() or None,
                    choice_id=str(data.get("choice_id") or data.get("choice") or "").strip(),
                    principal_id=principal.account_id,
                    session=sess_id,
                    command_id=str(data.get("command_id") or "").strip() or None,
                )
                code = 200 if res.get("ok") else int(res.get("http_status", 400))
                await self._send_json(writer, code, res)
                return

            if method == "POST" and sub == ["handoff"]:
                act = str(data.get("action") or "offer").strip().lower()
                if act not in ("offer", "accept", "cancel"):
                    await self._send_json(writer, 400, {"ok": False, "error": f"invalid_handoff_action:{act}"})
                    return
                seat = str(data.get("seat") or "helm").strip().lower()
                if not self.auth.can_claim_seat(principal.account_id, ship_id, seat):
                    await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "seat": seat})
                    return
                if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                    await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                    return
                raw_sess = str(data.get("session") or "http").strip() or "http"
                sess_id = raw_sess if (raw_sess == principal.account_id or raw_sess.startswith(f"{principal.account_id}:")) else f"{principal.account_id}:{raw_sess}"
                cmd_h: dict[str, Any] = {"type": f"handoff_{act}", "ship_id": ship_id, "seat": seat}
                if data.get("target_account") or data.get("to"):
                    cmd_h["target_account"] = str(data.get("target_account") or data.get("to"))
                cmd_id = str(data.get("command_id") or f"hof-{uuid.uuid4().hex[:10]}")
                out = self.store.execute_durable_command(
                    self.runtime,
                    principal_id=principal.account_id,
                    command_id=cmd_id,
                    command=cmd_h,
                    session=sess_id,
                )
                ok = out.get("status") == "accepted"
                rsn = str(out.get("reason", ""))
                code = 200 if ok else (409 if rsn in ("wrong_seat", "handoff_not_for_you", "already_owner", "handoff_stale") else (404 if rsn == "no_handoff_offer" else 400))
                await self._send_json(writer, code, {"ok": ok, **out})
                return

            if method == "POST" and sub == ["ready"]:
                if not self.auth.can_command_ship(principal.account_id, ship_id):
                    await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": "observer_read_only"})
                    return
                if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                    await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                    return
                raw_sess = str(data.get("session") or "http").strip() or "http"
                sess_id = raw_sess if (raw_sess == principal.account_id or raw_sess.startswith(f"{principal.account_id}:")) else f"{principal.account_id}:{raw_sess}"
                cmd_id = str(data.get("command_id") or f"rdy-{uuid.uuid4().hex[:10]}")
                out = self.store.execute_durable_command(
                    self.runtime,
                    principal_id=principal.account_id,
                    command_id=cmd_id,
                    command={"type": "lobby_ready", "ship_id": ship_id, "ready": bool(data.get("ready", True))},
                    session=sess_id,
                )
                ok = out.get("status") == "accepted"
                await self._send_json(writer, 200 if ok else 400, {"ok": ok, **out})
                return

            if method == "POST" and sub == ["comms", "blackbox-decode"]:
                if not self.auth.can_command_ship(principal.account_id, ship_id):
                    await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": "observer_read_only"})
                    return
                if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                    await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                    return
                fn_b = getattr(self.runtime, "_comms_blackbox_decode_fn", None)
                if fn_b is None:
                    await self._send_json(writer, 404, {"ok": False, "error": "comms_unavailable"})
                    return
                res = fn_b(
                    ship_id,
                    box_id=str(data.get("box_id") or "").strip(),
                    principal_id=principal.account_id,
                )
                code = 200 if res.get("ok") else int(res.get("http_status", 400))
                await self._send_json(writer, code, res)
                return

            if method == "GET" and sub == ["mining"]:
                fn_ml = getattr(self.runtime, "_mining_list_fn", None)
                if fn_ml is None:
                    await self._send_json(writer, 404, {"ok": False, "error": "mining_unavailable"})
                    return
                res = fn_ml(ship_id, account_id=principal.account_id)
                code = 200 if res.get("ok") else int(res.get("http_status", 400))
                await self._send_json(writer, code, res)
                return

            if method == "POST" and sub == ["mining", "prospect"]:
                if not self.auth.can_command_ship(principal.account_id, ship_id):
                    await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": "observer_read_only"})
                    return
                if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                    await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                    return
                fn_mp = getattr(self.runtime, "_mining_prospect_fn", None)
                if fn_mp is None:
                    await self._send_json(writer, 404, {"ok": False, "error": "mining_unavailable"})
                    return
                raw_sess = str(data.get("session") or "http").strip() or "http"
                sess_id = raw_sess if (raw_sess == principal.account_id or raw_sess.startswith(f"{principal.account_id}:")) else f"{principal.account_id}:{raw_sess}"
                did_p = str(data.get("deposit_id") or "").strip() or None
                res = fn_mp(ship_id, deposit_id=did_p, principal_id=principal.account_id, session=sess_id)
                code = 200 if res.get("ok") else int(res.get("http_status", 400))
                await self._send_json(writer, code, res)
                return

            if method == "POST" and sub == ["mining", "extract"]:
                if not self.auth.can_claim_seat(principal.account_id, ship_id, "engineering"):
                    await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "seat": "engineering"})
                    return
                if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                    await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                    return
                fn_me = getattr(self.runtime, "_mining_extract_fn", None)
                if fn_me is None:
                    await self._send_json(writer, 404, {"ok": False, "error": "mining_unavailable"})
                    return
                raw_sess = str(data.get("session") or "http").strip() or "http"
                sess_id = raw_sess if (raw_sess == principal.account_id or raw_sess.startswith(f"{principal.account_id}:")) else f"{principal.account_id}:{raw_sess}"
                did_e = str(data.get("deposit_id") or "").strip() or None
                amt_e: float | None = None
                if data.get("amount_kg") is not None:
                    amt_e, amt_err = self._parse_float(data.get("amount_kg"), field="amount_kg")
                    if amt_err is not None:
                        await self._send_json(writer, 400, {"ok": False, "error": amt_err})
                        return
                res = fn_me(ship_id, deposit_id=did_e, amount_kg=amt_e, principal_id=principal.account_id, session=sess_id)
                code = 200 if res.get("ok") else int(res.get("http_status", 400))
                await self._send_json(writer, code, res)
                return

            if method == "GET" and sub == ["hangar"]:
                fn_hg = getattr(self.runtime, "_hangar_get_fn", None)
                if fn_hg is None:
                    await self._send_json(writer, 404, {"ok": False, "error": "hangar_unavailable"})
                    return
                st_q = (query.get("station_id") or [""])[0].strip() or None
                res = fn_hg(ship_id, account_id=principal.account_id, station_id=st_q)
                code = 200 if res.get("ok") else int(res.get("http_status", 400))
                await self._send_json(writer, code, res)
                return

            if method == "POST" and sub == ["hangar", "transfer"]:
                roles_h = self.auth.roles_for_ship(principal.account_id, ship_id)
                if not (roles_h & {"CAPTAIN", "ENGINEERING", "LOGISTICS"}):
                    await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": "hangar_role_required"})
                    return
                if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                    await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                    return
                fn_ht = getattr(self.runtime, "_hangar_transfer_fn", None)
                if fn_ht is None:
                    await self._send_json(writer, 404, {"ok": False, "error": "hangar_unavailable"})
                    return
                amt_h: float | None = None
                if data.get("amount_kg") is not None:
                    amt_h, amt_err = self._parse_float(data.get("amount_kg"), field="amount_kg")
                    if amt_err is not None:
                        await self._send_json(writer, 400, {"ok": False, "error": amt_err})
                        return
                res = fn_ht(
                    ship_id,
                    action=str(data.get("action") or "").strip().lower(),
                    commodity_id=str(data.get("commodity_id") or "").strip(),
                    amount_kg=amt_h,
                    principal_id=principal.account_id,
                    command_id=str(data.get("command_id") or "").strip() or None,
                )
                code = 200 if res.get("ok") else int(res.get("http_status", 400))
                await self._send_json(writer, code, res)
                return

            if method == "POST" and sub == ["refinery", "start"]:
                roles_r = self.auth.roles_for_ship(principal.account_id, ship_id)
                if not (roles_r & {"CAPTAIN", "ENGINEERING", "LOGISTICS"}):
                    await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": "refinery_role_required"})
                    return
                if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                    await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                    return
                fn_rs = getattr(self.runtime, "_refinery_start_fn", None)
                if fn_rs is None:
                    await self._send_json(writer, 404, {"ok": False, "error": "refinery_unavailable"})
                    return
                batches_r, b_err = self._parse_int(data.get("batches", 1), field="batches")
                if b_err is not None or batches_r is None:
                    await self._send_json(writer, 400, {"ok": False, "error": b_err or "invalid_batches"})
                    return
                res = fn_rs(
                    ship_id,
                    recipe_id=str(data.get("recipe_id") or "").strip().lower(),
                    batches=batches_r,
                    principal_id=principal.account_id,
                    command_id=str(data.get("command_id") or "").strip() or None,
                )
                code = 200 if res.get("ok") else int(res.get("http_status", 400))
                await self._send_json(writer, code, res)
                return

            if method == "POST" and sub == ["refinery", "cancel"]:
                roles_rc = self.auth.roles_for_ship(principal.account_id, ship_id)
                if not (roles_rc & {"CAPTAIN", "ENGINEERING", "LOGISTICS"}):
                    await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": "refinery_role_required"})
                    return
                if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                    await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                    return
                fn_rc = getattr(self.runtime, "_refinery_cancel_fn", None)
                if fn_rc is None:
                    await self._send_json(writer, 404, {"ok": False, "error": "refinery_unavailable"})
                    return
                res = fn_rc(
                    ship_id,
                    job_id=str(data.get("job_id") or "").strip(),
                    principal_id=principal.account_id,
                )
                code = 200 if res.get("ok") else int(res.get("http_status", 400))
                await self._send_json(writer, code, res)
                return

            if method == "GET" and sub == ["charter"]:
                fn_cg = getattr(self.runtime, "_charter_get_fn", None)
                if fn_cg is None:
                    await self._send_json(writer, 404, {"ok": False, "error": "charter_unavailable"})
                    return
                res = fn_cg(ship_id)
                await self._send_json(writer, 200 if res.get("ok") else 400, res)
                return

            if method == "POST" and sub == ["charter"]:
                roles_ch = self.auth.roles_for_ship(principal.account_id, ship_id)
                if not (roles_ch & {"CAPTAIN", "LOGISTICS"}):
                    await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": "charter_role_required"})
                    return
                if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                    await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                    return
                fn_ca = getattr(self.runtime, "_charter_action_fn", None)
                if fn_ca is None:
                    await self._send_json(writer, 404, {"ok": False, "error": "charter_unavailable"})
                    return
                res = fn_ca(ship_id, payload=dict(data), principal_id=principal.account_id)
                code = 200 if res.get("ok") else int(res.get("http_status", 400))
                await self._send_json(writer, code, res)
                return

            if method == "POST" and sub == ["rendezvous"]:
                if not self.auth.can_claim_seat(principal.account_id, ship_id, "helm"):
                    await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": "helm_role_required"})
                    return
                if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                    await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                    return
                fn_rv = getattr(self.runtime, "_rendezvous_fn", None)
                if fn_rv is None:
                    await self._send_json(writer, 404, {"ok": False, "error": "rendezvous_unavailable"})
                    return
                sess_rv = str(data.get("session") or f"{principal.account_id}:http")
                res = fn_rv(
                    ship_id,
                    target_id=str(data.get("target_id") or "").strip(),
                    principal_id=principal.account_id,
                    session=sess_rv,
                    auto_undock=bool(data.get("auto_undock", True)),
                    advance=bool(data.get("advance", False)),
                )
                code = 200 if res.get("ok") else int(res.get("http_status", 400))
                await self._send_json(writer, code, res)
                return
            if method == "GET" and sub == ["atmosphere"]:
                fn_at = getattr(self.runtime, "_atmosphere_get_fn", None)
                if fn_at is None:
                    await self._send_json(writer, 404, {"ok": False, "error": "atmosphere_unavailable"})
                    return
                await self._send_json(writer, 200, fn_at(ship_id))
                return
            if method == "POST" and sub == ["atmosphere", "ack"]:
                fn_ack = getattr(self.runtime, "_atmosphere_ack_fn", None)
                if fn_ack is None:
                    await self._send_json(writer, 404, {"ok": False, "error": "atmosphere_unavailable"})
                    return
                res_ack = fn_ack(ship_id, str(data.get("card_id") or ""))
                await self._send_json(writer, 200 if res_ack.get("ok") else int(res_ack.get("http_status", 400)), res_ack)
                return
            if method == "GET" and sub == ["stealth"]:
                fn_st = getattr(self.runtime, "_stealth_get_fn", None)
                if fn_st is None:
                    await self._send_json(writer, 404, {"ok": False, "error": "stealth_unavailable"})
                    return
                await self._send_json(writer, 200, fn_st(ship_id, account_id=principal.account_id))
                return
            if method == "GET" and sub == ["crew-ops"]:
                fn_co = getattr(self.runtime, "_crew_ops_get_fn", None)
                if fn_co is None:
                    await self._send_json(writer, 404, {"ok": False, "error": "crew_ops_unavailable"})
                    return
                res_co = fn_co(ship_id)
                await self._send_json(writer, 200 if res_co.get("ok") else int(res_co.get("http_status", 400)), res_co)
                return
            if method == "POST" and sub == ["crew-ops", "action"]:
                if not self.auth.can_command_ship(principal.account_id, ship_id):
                    await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": "observer_read_only"})
                    return
                if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                    await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                    return
                fn_ca = getattr(self.runtime, "_crew_ops_action_fn", None)
                if fn_ca is None:
                    await self._send_json(writer, 404, {"ok": False, "error": "crew_ops_unavailable"})
                    return
                body_ca = dict(data)
                if not body_ca.get("command_id") and headers.get("idempotency-key"):
                    body_ca["command_id"] = str(headers.get("idempotency-key"))
                res_ca = fn_ca(ship_id, principal_id=principal.account_id, payload=body_ca)
                await self._send_json(writer, 200 if res_ca.get("ok") else int(res_ca.get("http_status", 400)), res_ca)
                return
            if method == "GET" and sub == ["passengers"]:
                fn_pg = getattr(self.runtime, "_passengers_ship_get_fn", None)
                if fn_pg is None:
                    await self._send_json(writer, 404, {"ok": False, "error": "passengers_unavailable"})
                    return
                res_pg = fn_pg(ship_id)
                res_pg["can_manage_watch"] = "CAPTAIN" in self.auth.roles_for_ship(principal.account_id, ship_id)
                await self._send_json(writer, 200 if res_pg.get("ok") else int(res_pg.get("http_status", 400)), res_pg)
                return
            if method == "POST" and sub == ["passengers", "action"]:
                if not (self.auth.can_trade_ship(principal.account_id, ship_id) or self.auth.can_command_ship(principal.account_id, ship_id)):
                    await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": "observer_read_only"})
                    return
                if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                    await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                    return
                fn_pa = getattr(self.runtime, "_passengers_ship_action_fn", None)
                if fn_pa is None:
                    await self._send_json(writer, 404, {"ok": False, "error": "passengers_unavailable"})
                    return
                body_pa = dict(data)
                if not body_pa.get("command_id") and headers.get("idempotency-key"):
                    body_pa["command_id"] = str(headers.get("idempotency-key"))
                res_pa = fn_pa(ship_id, principal_id=principal.account_id, payload=body_pa)
                await self._send_json(writer, 200 if res_pa.get("ok") else int(res_pa.get("http_status", 400)), res_pa)
                return
            if method == "GET" and sub == ["fleet-ops"]:
                fn_fg = getattr(self.runtime, "_phase_b_ship_get_fn", None)
                if fn_fg is None:
                    await self._send_json(writer, 404, {"ok": False, "error": "fleet_ops_unavailable"})
                    return
                res_fg = fn_fg(ship_id, account_id=principal.account_id)
                await self._send_json(writer, 200 if res_fg.get("ok") else int(res_fg.get("http_status", 400)), res_fg)
                return
            if method == "POST" and sub == ["fleet-ops", "action"]:
                if not (self.auth.can_trade_ship(principal.account_id, ship_id) or self.auth.can_command_ship(principal.account_id, ship_id)):
                    await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": "observer_read_only"})
                    return
                if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                    await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                    return
                fn_fa = getattr(self.runtime, "_phase_b_ship_action_fn", None)
                if fn_fa is None:
                    await self._send_json(writer, 404, {"ok": False, "error": "fleet_ops_unavailable"})
                    return
                body_fa = dict(data)
                if not body_fa.get("command_id") and headers.get("idempotency-key"):
                    body_fa["command_id"] = str(headers.get("idempotency-key"))
                res_fa = fn_fa(ship_id, principal_id=principal.account_id, payload=body_fa)
                await self._send_json(writer, 200 if res_fa.get("ok") else int(res_fa.get("http_status", 400)), res_fa)
                return

        # Plan approval / trajectory / actions endpoints (PU-06 integration hooks)
        if len(parts) >= 4 and parts[0] == "api" and parts[1] == "v2" and parts[2] == "plans" and self.autonomy_handler is not None:
            plan_id = parts[3]
            plan_ship = self.autonomy_handler.ship_for_plan(plan_id)
            if not plan_ship or not self.auth.can_view_ship(principal.account_id, plan_ship):
                await self._send_json(writer, 404, {"error": "not_visible"})
                return
            sub = parts[4:]
            if method == "GET" and sub == ["trajectory"]:
                page, err = self._parse_int((query.get("page") or ["0"])[0], field="page")
                if err or page is None or page < 0:
                    await self._send_json(writer, 400, {"error": err or "invalid_page"})
                    return
                samples = self.autonomy_handler.trajectory_samples(plan_id)
                await self._send_json(writer, 200, paginate_trajectory_samples(plan_id, samples, page=page))
                return
            if method == "POST" and sub == ["approve"]:
                if not self.auth.can_command_ship(principal.account_id, plan_ship):
                    await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": "observer_read_only"})
                    return
                if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                    await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                    return
                res = self.autonomy_handler.approve_plan(plan_id, principal.account_id, data)
                await self._send_json(writer, 200 if res.get("ok") else 400, res)
                return
            if method == "POST" and sub == ["actions"]:
                if not self.auth.can_command_ship(principal.account_id, plan_ship):
                    await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": "observer_read_only"})
                    return
                if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                    await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                    return
                res = self.autonomy_handler.plan_action(plan_id, principal.account_id, data)
                await self._send_json(writer, 200 if res.get("ok") else 400, res)
                return

        if len(parts) == 5 and parts[:3] == ["api", "v2", "stations"] and parts[4] == "services" and self.service_handler is not None:
            if method != "GET":
                await self._send_json(writer, 405, {"error": "method_not_allowed"})
                return
            st_res = self.service_handler.station_services(parts[3])
            await self._send_json(writer, 200 if st_res.get("ok") else 404, st_res)
            return

        if len(parts) == 5 and parts[:3] == ["api", "v2", "stations"] and parts[4] == "hub" and self.service_handler is not None:
            if method != "GET":
                await self._send_json(writer, 405, {"error": "method_not_allowed"})
                return
            from .sol_hubs import build_hub_bulletin
            hub_res = build_hub_bulletin(
                self.service_handler, parts[3], world=getattr(self.service_handler, "_world_ref", None)
            )
            await self._send_json(writer, 200 if hub_res.get("ok") else 404, hub_res)
            return

        if len(parts) == 5 and parts[:3] == ["api", "v2", "stations"] and parts[4] == "crew-pool":
            if method != "GET":
                await self._send_json(writer, 405, {"error": "method_not_allowed"})
                return
            fn_cp = getattr(self.runtime, "_station_crew_pool_fn", None)
            if fn_cp is None:
                await self._send_json(writer, 404, {"ok": False, "error": "crew_pool_unavailable"})
                return
            cp_res = fn_cp(parts[3])
            await self._send_json(writer, 200 if cp_res.get("ok") else int(cp_res.get("http_status", 404)), cp_res)
            return

        if len(parts) == 5 and parts[:3] == ["api", "v2", "stations"] and parts[4] == "market" and self.service_handler is not None:
            if method != "GET":
                await self._send_json(writer, 405, {"error": "method_not_allowed"})
                return
            if hasattr(self.service_handler, "station_market"):
                try:
                    mkt = self.service_handler.station_market(parts[3], now_ns=int(self.runtime.clock.sim_time_ns))
                except TypeError:
                    mkt = self.service_handler.station_market(parts[3])
            else:
                mkt = {"ok": False, "reason": "trade_unavailable"}
            await self._send_json(writer, 200 if mkt.get("ok") else 404, mkt)
            return

        if parts == ["api", "v2", "passengers", "services"]:
            if method != "GET":
                await self._send_json(writer, 405, {"error": "method_not_allowed"})
                return
            fn_ps = getattr(self.runtime, "_passengers_services_fn", None)
            if fn_ps is None:
                await self._send_json(writer, 404, {"ok": False, "error": "passengers_unavailable"})
                return
            st_q = str(query.get("station_id", [""])[0] or "").strip() or None
            await self._send_json(writer, 200, fn_ps(station_id=st_q))
            return

        if parts == ["api", "v2", "companies"]:
            if method == "GET":
                fn_cl = getattr(self.runtime, "_companies_list_fn", None)
                if fn_cl is None:
                    await self._send_json(writer, 404, {"ok": False, "error": "companies_unavailable"})
                    return
                await self._send_json(writer, 200, fn_cl(account_id=principal.account_id))
                return
            if method == "POST":
                if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                    await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                    return
                fn_cc = getattr(self.runtime, "_companies_create_fn", None)
                if fn_cc is None:
                    await self._send_json(writer, 404, {"ok": False, "error": "companies_unavailable"})
                    return
                body_cc = dict(data)
                if not body_cc.get("command_id") and headers.get("idempotency-key"):
                    body_cc["command_id"] = str(headers.get("idempotency-key"))
                res_cc = fn_cc(principal_id=principal.account_id, payload=body_cc)
                await self._send_json(writer, 200 if res_cc.get("ok") else int(res_cc.get("http_status", 400)), res_cc)
                return
            await self._send_json(writer, 405, {"error": "method_not_allowed"})
            return

        if len(parts) in (4, 5) and parts[:3] == ["api", "v2", "companies"]:
            co_id = parts[3]
            if len(parts) == 4 and method == "GET":
                fn_cg = getattr(self.runtime, "_companies_get_fn", None)
                if fn_cg is None:
                    await self._send_json(writer, 404, {"ok": False, "error": "companies_unavailable"})
                    return
                res_cg = fn_cg(co_id, account_id=principal.account_id)
                await self._send_json(writer, 200 if res_cg.get("ok") else int(res_cg.get("http_status", 400)), res_cg)
                return
            if len(parts) == 5 and parts[4] == "action" and method == "POST":
                if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                    await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                    return
                fn_ca = getattr(self.runtime, "_companies_action_fn", None)
                if fn_ca is None:
                    await self._send_json(writer, 404, {"ok": False, "error": "companies_unavailable"})
                    return
                body_ca = dict(data)
                if not body_ca.get("command_id") and headers.get("idempotency-key"):
                    body_ca["command_id"] = str(headers.get("idempotency-key"))
                res_ca = fn_ca(co_id, principal_id=principal.account_id, payload=body_ca)
                await self._send_json(writer, 200 if res_ca.get("ok") else int(res_ca.get("http_status", 400)), res_ca)
                return
            await self._send_json(writer, 405, {"error": "method_not_allowed"})
            return

        if parts == ["api", "v2", "squadron"]:
            if method != "GET":
                await self._send_json(writer, 405, {"error": "method_not_allowed"})
                return
            sched = getattr(self.autonomy_handler, "scheduler", None)
            cbt = self.combat_handler or getattr(self.runtime, "_combat_engine", None)
            res = self.runtime.build_squadron_state(principal.account_id, self.auth, scheduler=sched, combat=cbt)
            await self._send_json(writer, 200, res)
            return

        if parts == ["api", "v2", "events"]:
            if method != "GET":
                await self._send_json(writer, 405, {"error": "method_not_allowed"})
                return
            fn_eg = getattr(self.runtime, "_events_get_fn", None)
            if fn_eg is None:
                await self._send_json(writer, 404, {"ok": False, "error": "events_unavailable"})
                return
            res = fn_eg()
            await self._send_json(writer, 200 if res.get("ok") else 400, res)
            return

        if parts == ["api", "v2", "events", "config"]:
            if method != "POST":
                await self._send_json(writer, 405, {"error": "method_not_allowed"})
                return
            if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                return
            is_adm = principal.membership_role == "ADMIN"
            has_cap_ship = any(
                "CAPTAIN" in self.auth.roles_for_ship(principal.account_id, s)
                for s in self.auth.visible_ship_ids(principal.account_id)
            )
            if not (is_adm or has_cap_ship):
                await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": "captain_or_admin_required"})
                return
            fn_ec = getattr(self.runtime, "_events_config_fn", None)
            if fn_ec is None:
                await self._send_json(writer, 404, {"ok": False, "error": "events_unavailable"})
                return
            cad_val = None
            if data.get("cadence_s") is not None:
                cad_val, cad_err = self._parse_float(data.get("cadence_s"), field="cadence_s")
                if cad_err is not None:
                    await self._send_json(writer, 400, {"ok": False, "error": cad_err})
                    return
            en_val = None
            if "enabled" in data and data.get("enabled") is not None:
                en_val = bool(data.get("enabled"))
            res = fn_ec(
                enabled=en_val,
                cadence_s=cad_val,
                trigger_now=bool(data.get("trigger_now", False)),
                kind=str(data.get("kind") or "").strip() or None,
                ship_id=str(data.get("ship_id") or "").strip() or None,
                principal_id=principal.account_id,
            )
            code = 200 if res.get("ok") else int(res.get("http_status", 400))
            await self._send_json(writer, code, res)
            return

        if parts == ["api", "v2", "crises"]:
            if method != "GET":
                await self._send_json(writer, 405, {"error": "method_not_allowed"})
                return
            fn_cg = getattr(self.runtime, "_crises_get_fn", None)
            if fn_cg is None:
                await self._send_json(writer, 404, {"ok": False, "error": "crises_unavailable"})
                return
            res = fn_cg()
            await self._send_json(writer, 200 if res.get("ok") else 400, res)
            return

        if parts == ["api", "v2", "crises", "trigger"]:
            if method != "POST":
                await self._send_json(writer, 405, {"error": "method_not_allowed"})
                return
            if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                return
            is_adm = principal.membership_role == "ADMIN"
            has_cap_ship = any(
                "CAPTAIN" in self.auth.roles_for_ship(principal.account_id, s)
                for s in self.auth.visible_ship_ids(principal.account_id)
            )
            if not (is_adm or has_cap_ship):
                await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": "captain_or_admin_required"})
                return
            fn_ct = getattr(self.runtime, "_crises_trigger_fn", None)
            if fn_ct is None:
                await self._send_json(writer, 404, {"ok": False, "error": "crises_unavailable"})
                return
            res = fn_ct(
                kind=str(data.get("kind") or "").strip() or None,
                body_id=str(data.get("body_id") or "").strip() or None,
                station_id=str(data.get("station_id") or "").strip() or None,
                commodity_id=str(data.get("commodity_id") or "").strip() or None,
                principal_id=principal.account_id,
            )
            code = 200 if res.get("ok") else int(res.get("http_status", 400))
            await self._send_json(writer, code, res)
            return

        if parts == ["api", "v2", "story-arcs"]:
            if method != "GET":
                await self._send_json(writer, 405, {"error": "method_not_allowed"})
                return
            fn_sa = getattr(self.runtime, "_story_arcs_get_fn", None)
            if fn_sa is None:
                await self._send_json(writer, 404, {"ok": False, "error": "story_arcs_unavailable"})
                return
            q_sid = str((query.get("ship_id") or [""])[0]).strip()
            if not q_sid:
                vis = [s for s in self.auth.visible_ship_ids(principal.account_id) if not str(s).startswith("npc_")]
                q_sid = vis[0] if vis else "hesper_01"
            elif not self.auth.can_view_ship(principal.account_id, q_sid):
                await self._send_json(writer, 404, {"error": "not_visible"}, "Not Found")
                return
            res = fn_sa(q_sid, account_id=principal.account_id)
            await self._send_json(writer, 200 if res.get("ok") else 400, res)
            return

        if len(parts) == 5 and parts[:3] == ["api", "v2", "story-arcs"] and parts[4] in ("start", "choose", "claim"):
            if method != "POST":
                await self._send_json(writer, 405, {"error": "method_not_allowed"})
                return
            if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                return
            arc_id = str(parts[3])
            action = str(parts[4])
            q_sid = str(data.get("ship_id") or "").strip()
            if not q_sid:
                vis = [s for s in self.auth.visible_ship_ids(principal.account_id) if self.auth.can_command_ship(principal.account_id, s)]
                q_sid = vis[0] if vis else ""
            if not q_sid or not self.auth.can_view_ship(principal.account_id, q_sid):
                if q_sid:
                    await self._send_json(writer, 404, {"error": "not_visible"}, "Not Found")
                    return
                await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": "ship_command_required"})
                return
            if not self.auth.can_command_ship(principal.account_id, q_sid):
                await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": "observer_read_only"})
                return
            if action == "start":
                fn = getattr(self.runtime, "_story_arcs_start_fn", None)
                res = fn(arc_id, account_id=principal.account_id, ship_id=q_sid) if fn else {"ok": False, "error": "story_arcs_unavailable", "http_status": 404}
            elif action == "choose":
                fn = getattr(self.runtime, "_story_arcs_choose_fn", None)
                res = fn(arc_id, str(data.get("choice_id") or ""), account_id=principal.account_id, ship_id=q_sid) if fn else {"ok": False, "error": "story_arcs_unavailable", "http_status": 404}
            else:
                fn = getattr(self.runtime, "_story_arcs_claim_fn", None)
                res = fn(arc_id, account_id=principal.account_id, ship_id=q_sid, choice_id=(str(data.get("choice_id") or "").strip() or None)) if fn else {"ok": False, "error": "story_arcs_unavailable", "http_status": 404}
            await self._send_json(writer, 200 if res.get("ok") else int(res.get("http_status", 400)), res)
            return

        if len(parts) == 5 and parts[:3] == ["api", "v2", "factions"] and parts[4] == "amnesty":
            if method != "POST":
                await self._send_json(writer, 405, {"error": "method_not_allowed"})
                return
            vis_cmd = [s for s in self.auth.visible_ship_ids(principal.account_id) if self.auth.can_command_ship(principal.account_id, s)]
            if not vis_cmd and not self.auth.is_admin(principal.account_id):
                await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": "observer_read_only"})
                return
            fn_am = getattr(self.runtime, "_amnesty_pay_fn", None)
            if fn_am is None:
                await self._send_json(writer, 404, {"ok": False, "error": "amnesty_unavailable"})
                return
            res_am = fn_am(str(parts[3]), account_id=principal.account_id)
            await self._send_json(writer, 200 if res_am.get("ok") else int(res_am.get("http_status", 400)), res_am)
            return

        if parts == ["api", "v2", "career-opener"]:
            if method != "GET":
                await self._send_json(writer, 405, {"error": "method_not_allowed"})
                return
            fn_co = getattr(self.runtime, "_career_opener_get_fn", None)
            if fn_co is None:
                await self._send_json(writer, 404, {"ok": False, "error": "career_opener_unavailable"})
                return
            q_sid = str((query.get("ship_id") or [""])[0]).strip()
            if not q_sid:
                vis = [s for s in self.auth.visible_ship_ids(principal.account_id) if not str(s).startswith("npc_")]
                q_sid = vis[0] if vis else "hesper_01"
            elif not self.auth.can_view_ship(principal.account_id, q_sid):
                await self._send_json(writer, 404, {"error": "not_visible"}, "Not Found")
                return
            res = fn_co(q_sid, account_id=principal.account_id)
            await self._send_json(writer, 200 if res.get("ok") else 400, res)
            return

        if parts == ["api", "v2", "career-opener", "action"]:
            if method != "POST":
                await self._send_json(writer, 405, {"error": "method_not_allowed"})
                return
            if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                return
            act_co = str(data.get("action") or "").strip().lower()
            q_sid = str(data.get("ship_id") or "").strip()
            if not q_sid:
                vis = [s for s in self.auth.visible_ship_ids(principal.account_id) if not str(s).startswith("npc_")]
                q_sid = vis[0] if vis else ""
            if not q_sid or not self.auth.can_view_ship(principal.account_id, q_sid):
                if q_sid:
                    await self._send_json(writer, 404, {"error": "not_visible"}, "Not Found")
                    return
                await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": "ship_access_required"})
                return
            if act_co == "claim_bonus" and not self.auth.can_command_ship(principal.account_id, q_sid):
                await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": "observer_read_only"})
                return
            fn_ca = getattr(self.runtime, "_career_opener_action_fn", None)
            if fn_ca is None:
                await self._send_json(writer, 404, {"ok": False, "error": "career_opener_unavailable"})
                return
            res = fn_ca(act_co, account_id=principal.account_id, ship_id=q_sid)
            await self._send_json(writer, 200 if res.get("ok") else int(res.get("http_status", 400)), res)
            return

        if parts == ["api", "v2", "uat", "feedback"]:
            from ..uat_feedback import list_feedback_entries, save_feedback_entry

            if method == "GET":
                st_f = str((query.get("status") or [""])[0]).strip() or None
                cat_f = str((query.get("category") or [""])[0]).strip() or None
                all_entries = list_feedback_entries(self.uat_feedback_dir, limit=0)
                entries = list_feedback_entries(self.uat_feedback_dir, status=st_f, category=cat_f, limit=100)
                open_cnt = sum(1 for e in all_entries if str(e.get("status", "OPEN")).upper() == "OPEN")
                await self._send_json(writer, 200, {"ok": True, "entries": entries, "open_count": open_cnt})
                return
            if method == "POST":
                res = save_feedback_entry(
                    data,
                    base_dir=self.uat_feedback_dir,
                    principal_id=principal.account_id,
                    principal_role=principal.membership_role,
                    server_build=str(self._server_capabilities_dict().get("server_build", "")),
                )
                await self._send_json(writer, 200 if res.get("ok") else int(res.get("http_status", 400)), res)
                return
            await self._send_json(writer, 405, {"error": "method_not_allowed"})
            return

        if len(parts) == 5 and parts[:3] == ["api", "v2", "uat"] and parts[3] == "feedback" and parts[4] == "status":
            await self._send_json(writer, 400, {"ok": False, "error": "entry_id_required"})
            return

        if len(parts) == 6 and parts[:4] == ["api", "v2", "uat", "feedback"] and parts[5] == "status":
            from ..uat_feedback import update_feedback_status

            if method != "POST":
                await self._send_json(writer, 405, {"error": "method_not_allowed"})
                return
            if principal.membership_role != "ADMIN":
                await self._send_json(writer, 403, {"ok": False, "error": "admin_required"}, "Forbidden")
                return
            res = update_feedback_status(
                str(parts[4]),
                str(data.get("status") or ""),
                resolution_note=str(data.get("resolution_note") or ""),
                base_dir=self.uat_feedback_dir,
            )
            await self._send_json(writer, 200 if res.get("ok") else int(res.get("http_status", 400)), res)
            return

        if parts == ["api", "v2", "uat", "checklist"]:
            from ..uat_feedback import UAT_CHECKLIST_TRACKS

            if method != "GET":
                await self._send_json(writer, 405, {"error": "method_not_allowed"})
                return
            await self._send_json(writer, 200, {"ok": True, "tracks": list(UAT_CHECKLIST_TRACKS)})
            return

        if parts == ["api", "v2", "uat", "sessions"]:
            from ..uat_feedback import list_uat_sessions, save_uat_session_report

            if method == "GET":
                await self._send_json(writer, 200, {"ok": True, "sessions": list_uat_sessions(self.uat_feedback_dir)})
                return
            if method == "POST":
                res = save_uat_session_report(
                    data,
                    base_dir=self.uat_feedback_dir,
                    principal_id=principal.account_id,
                    principal_role=principal.membership_role,
                    server_build=str(self._server_capabilities_dict().get("server_build", "")),
                )
                await self._send_json(writer, 200 if res.get("ok") else int(res.get("http_status", 400)), res)
                return
            await self._send_json(writer, 405, {"error": "method_not_allowed"})
            return

        if parts == ["api", "v2", "markets", "sol"]:
            if method != "GET":
                await self._send_json(writer, 405, {"error": "method_not_allowed"})
                return
            fn_sm = getattr(self.runtime, "_sol_markets_fn", None)
            if fn_sm is None:
                await self._send_json(writer, 404, {"ok": False, "error": "sol_markets_unavailable"})
                return
            q_body = (query.get("body_id") or [""])[0].strip() or None
            q_comm = (query.get("commodity_id") or [""])[0].strip() or None
            q_lim_raw = (query.get("limit") or ["16"])[0].strip()
            try:
                q_lim = max(1, min(40, int(q_lim_raw)))
            except ValueError:
                q_lim = 16
            res = fn_sm(body_id=q_body, commodity_id=q_comm, max_routes=q_lim)
            await self._send_json(writer, 200 if res.get("ok") else 400, res)
            return

        if parts == ["api", "v2", "career"]:
            if method != "GET":
                await self._send_json(writer, 405, {"error": "method_not_allowed"})
                return
            fn_car = getattr(self.runtime, "_career_get_fn", None)
            if fn_car is None:
                await self._send_json(writer, 404, {"ok": False, "error": "career_unavailable"})
                return
            res = fn_car(principal.account_id)
            await self._send_json(writer, 200 if res.get("ok") else 400, res)
            return

        if parts == ["api", "v2", "wallet", "transfer"]:
            if method != "POST":
                await self._send_json(writer, 405, {"error": "method_not_allowed"})
                return
            if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                return
            fn_wt = getattr(self.runtime, "_wallet_transfer_fn", None)
            if fn_wt is None:
                await self._send_json(writer, 404, {"ok": False, "error": "wallet_transfer_unavailable"})
                return
            amt_w, amt_err = self._parse_float(data.get("amount_cr"), field="amount_cr")
            if amt_err is not None or amt_w is None:
                await self._send_json(writer, 400, {"ok": False, "error": amt_err or "invalid_amount_cr"})
                return
            res = fn_wt(
                from_account_id=principal.account_id,
                to_account_id=str(data.get("to_account_id") or data.get("to") or "").strip(),
                amount_cr=amt_w,
                memo=str(data.get("memo") or "").strip(),
                command_id=str(data.get("command_id") or "").strip() or None,
            )
            code = 200 if res.get("ok") else int(res.get("http_status", 400))
            await self._send_json(writer, code, res)
            return

        if parts == ["api", "v2", "standing-contracts"] and self.service_handler is not None:
            if method != "GET":
                await self._send_json(writer, 405, {"error": "method_not_allowed"})
                return
            vis_ships = set(self.auth.visible_ship_ids(principal.account_id))
            st_filter = (query.get("station_id") or [""])[0].strip() or None
            ship_q = (query.get("ship_id") or [""])[0].strip() or None
            ship_for_q = ship_q if (ship_q and ship_q in vis_ships) else None
            series = (
                self.service_handler.list_standing_contracts(
                    visible_ship_ids=vis_ships,
                    station_id=st_filter,
                    ship_id=ship_for_q,
                )
                if hasattr(self.service_handler, "list_standing_contracts")
                else []
            )
            await self._send_json(writer, 200, {"ok": True, "standing_contracts": series})
            return

        if len(parts) == 5 and parts[:3] == ["api", "v2", "standing-contracts"] and parts[4] == "enroll" and self.service_handler is not None:
            if method != "POST":
                await self._send_json(writer, 405, {"error": "method_not_allowed"})
                return
            series_id = parts[3]
            ship_id = str(data.get("ship_id", ""))
            if not ship_id or not self.auth.can_view_ship(principal.account_id, ship_id):
                await self._send_json(writer, 404, {"error": "not_visible"}, "Not Found")
                return
            if not self.auth.can_trade_ship(principal.account_id, ship_id):
                rsn = "observer_read_only" if not self.auth.can_command_ship(principal.account_id, ship_id) else "trade_role_required"
                await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": rsn})
                return
            if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                return
            res = self.service_handler.enroll_standing_contract(
                series_id=series_id,
                ship_id=ship_id,
                principal_id=principal.account_id,
                command_id=self._command_id(data, headers),
            )
            await self._send_json(writer, self._trade_http_status(res), res)
            return

        if parts == ["api", "v2", "bounties"] and self.service_handler is not None:
            if method != "GET":
                await self._send_json(writer, 405, {"error": "method_not_allowed"}, "Method Not Allowed")
                return
            q_ship = (query.get("ship_id") or [None])[0]
            if q_ship and not self.auth.can_view_ship(principal.account_id, q_ship):
                await self._send_json(writer, 404, {"error": "not_visible"}, "Not Found")
                return
            blist = (
                self.service_handler.list_bounties(ship_id=q_ship, account_id=principal.account_id)
                if hasattr(self.service_handler, "list_bounties")
                else []
            )
            await self._send_json(writer, 200, {"ok": True, "bounties": blist})
            return

        if len(parts) == 5 and parts[:3] == ["api", "v2", "bounties"] and parts[4] in ("accept", "cancel") and self.service_handler is not None:
            if method != "POST":
                await self._send_json(writer, 405, {"error": "method_not_allowed"}, "Method Not Allowed")
                return
            if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                return
            bid = parts[3]
            act = parts[4]
            now_ns = int(self.runtime.clock.sim_time_ns)
            if act == "accept":
                sid = str(data.get("ship_id", "")).strip()
                if not sid or not self.auth.can_view_ship(principal.account_id, sid):
                    await self._send_json(writer, 404, {"ok": False, "error": "not_visible"}, "Not Found")
                    return
                if not self.auth.can_command_ship(principal.account_id, sid):
                    await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": "observer_read_only"})
                    return
                res = self.service_handler.accept_bounty(
                    bounty_id=bid,
                    ship_id=sid,
                    principal_id=principal.account_id,
                    epoch_ns=now_ns,
                    command_id=self._command_id(data, headers),
                )
            else:
                b_obj = getattr(self.service_handler, "bounties", {}).get(bid)
                b_sid = str(b_obj.get("assigned_ship_id", "")) if isinstance(b_obj, dict) else ""
                if b_sid and not self.auth.can_command_ship(principal.account_id, b_sid):
                    await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": "observer_read_only"})
                    return
                res = self.service_handler.cancel_bounty(
                    bounty_id=bid,
                    principal_id=principal.account_id,
                    epoch_ns=now_ns,
                    command_id=self._command_id(data, headers),
                )
            await self._send_json(writer, 200 if res.get("ok") else 400, res)
            return

        if parts == ["api", "v2", "contracts"] and self.service_handler is not None:
            if method != "GET":
                await self._send_json(writer, 405, {"error": "method_not_allowed"})
                return
            vis_ships = set(self.auth.visible_ship_ids(principal.account_id))
            st_filter = (query.get("station_id") or [""])[0].strip() or None
            ship_q = (query.get("ship_id") or [""])[0].strip() or None
            ship_for_cards = ship_q if (ship_q and ship_q in vis_ships) else None
            ctrs = (
                self.service_handler.list_contracts(
                    visible_ship_ids=vis_ships,
                    station_id=st_filter,
                    ship_id=ship_for_cards,
                )
                if hasattr(self.service_handler, "list_contracts")
                else []
            )
            wid = self.service_handler.account_wallet_id(principal.account_id) if hasattr(self.service_handler, "account_wallet_id") else None
            wbal = int(self.service_handler.wallets.get(wid, {}).get("balance_minor", 0)) if wid and hasattr(self.service_handler, "wallets") else 0
            await self._send_json(writer, 200, {
                "ok": True,
                "contracts": ctrs,
                "wallet_id": wid,
                "wallet_balance_minor": wbal,
                "wallet_cr": round(wbal / 100.0, 2),
            })
            return

        if len(parts) == 5 and parts[:3] == ["api", "v2", "contracts"] and parts[4] in ("accept", "cancel") and self.service_handler is not None:
            if method != "POST":
                await self._send_json(writer, 405, {"error": "method_not_allowed"})
                return
            cid = parts[3]
            act_name = parts[4]
            if act_name == "accept":
                ship_id = str(data.get("ship_id", ""))
                if not ship_id or not self.auth.can_view_ship(principal.account_id, ship_id):
                    await self._send_json(writer, 404, {"error": "not_visible"}, "Not Found")
                    return
                if not self.auth.can_trade_ship(principal.account_id, ship_id):
                    rsn = "observer_read_only" if not self.auth.can_command_ship(principal.account_id, ship_id) else "trade_role_required"
                    await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": rsn})
                    return
                if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                    await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                    return
                res = self.service_handler.accept_contract(
                    contract_id=cid,
                    ship_id=ship_id,
                    principal_id=principal.account_id,
                    partial_policy=str(data.get("partial_policy", "ALL_OR_NOTHING")),
                    command_id=self._command_id(data, headers),
                )
                await self._send_json(writer, self._trade_http_status(res), res)
                return
            ctr = self.service_handler.contracts.get(cid) if hasattr(self.service_handler, "contracts") else None
            c_ship = str(data.get("ship_id") or (ctr.assigned_ship_id if ctr else "") or "")
            if ctr is None or not c_ship or not self.auth.can_view_ship(principal.account_id, c_ship):
                await self._send_json(writer, 404, {"error": "not_visible"}, "Not Found")
                return
            if not self.auth.can_trade_ship(principal.account_id, c_ship):
                rsn = "observer_read_only" if not self.auth.can_command_ship(principal.account_id, c_ship) else "trade_role_required"
                await self._send_json(writer, 403, {"ok": False, "error": "forbidden_role", "reason": rsn})
                return
            if self.runtime.lifecycle not in ("READY", "RUNNING", "PAUSED"):
                await self._send_json(writer, 503, {"ok": False, "error": "universe_unavailable", "lifecycle": self.runtime.lifecycle})
                return
            res = self.service_handler.cancel_contract(
                contract_id=cid,
                ship_id=c_ship,
                principal_id=principal.account_id,
                command_id=self._command_id(data, headers),
            )
            await self._send_json(writer, self._trade_http_status(res), res)
            return

        # 4. Admin-only clock & outage recovery endpoints
        if path.startswith("/api/v2/admin/"):
            if not self.auth.is_admin(principal.account_id):
                await self._send_json(writer, 403, {"error": "admin_required"})
                return
            if method == "POST" and path == "/api/v2/admin/clock":
                action = str(data.get("action", "set_rate")).lower()
                if self.runtime.lifecycle not in ("RUNNING", "PAUSED", "READY"):
                    await self._send_json(
                        writer, 409,
                        {"ok": False, "error": "lifecycle_blocks_clock", "lifecycle": self.runtime.lifecycle},
                    )
                    return
                if self.before_clock_change is not None:
                    self.before_clock_change()
                if action == "pause":
                    if self.runtime.lifecycle == "PAUSED":
                        await self._send_json(writer, 200, {"ok": True, "lifecycle": self.runtime.lifecycle, "clock": self.runtime.clock.snapshot_dict()})
                        return
                    ev = self.runtime.pause(principal_id=principal.account_id, reason=str(data.get("reason", "admin_pause")))
                    await self._send_json(writer, 200, {"ok": True, "lifecycle": self.runtime.lifecycle, "clock": self.runtime.clock.snapshot_dict(), "event_seq": ev["event_seq"]})
                    return
                rate_num, err_rn = self._parse_int(data.get("rate_num", 1), field="rate_num")
                rate_den, err_rd = self._parse_int(data.get("rate_den", 1), field="rate_den")
                if err_rn or err_rd or rate_num is None or rate_den is None:
                    await self._send_json(writer, 400, {"ok": False, "error": err_rn or err_rd or "invalid_rate"})
                    return
                if action == "resume":
                    if self.runtime.lifecycle in ("PAUSED", "READY"):
                        try:
                            ev = self.runtime.resume(
                                rate_num=rate_num,
                                rate_den=rate_den,
                                principal_id=principal.account_id,
                            )
                        except (ValueError, RuntimeError) as exc:
                            await self._send_json(writer, 400, {"ok": False, "error": str(exc), "reason": str(exc)})
                            return
                        await self._send_json(writer, 200, {"ok": True, "lifecycle": self.runtime.lifecycle, "clock": self.runtime.clock.snapshot_dict(), "event_seq": ev["event_seq"]})
                        return
                    res = self.runtime.set_shared_rate(rate_num, rate_den, principal_id=principal.account_id)
                    await self._send_json(
                        writer,
                        200 if res.get("status") == "accepted" else 400,
                        {"ok": res.get("status") == "accepted", "lifecycle": self.runtime.lifecycle, "clock": self.runtime.clock.snapshot_dict(), **res},
                    )
                    return
                if self.runtime.lifecycle == "PAUSED" and rate_num > 0:
                    try:
                        ev = self.runtime.resume(rate_num=rate_num, rate_den=rate_den, principal_id=principal.account_id)
                    except (ValueError, RuntimeError) as exc:
                        await self._send_json(writer, 400, {"ok": False, "error": str(exc), "reason": str(exc)})
                        return
                    await self._send_json(writer, 200, {"ok": True, "lifecycle": self.runtime.lifecycle, "clock": self.runtime.clock.snapshot_dict(), "event_seq": ev["event_seq"]})
                    return
                res = self.runtime.set_shared_rate(rate_num, rate_den, principal_id=principal.account_id)
                await self._send_json(writer, 200 if res.get("status") == "accepted" else 400, res)
                return
            if method == "POST" and path == "/api/v2/admin/career-profile":
                cp_set = getattr(self.runtime, "_career_profile_set_fn", None)
                if not callable(cp_set):
                    await self._send_json(writer, 501, {"ok": False, "error": "career_profile_unsupported"})
                    return
                res = cp_set(str(data.get("profile", data.get("profile_id", ""))), principal_id=principal.account_id)
                await self._send_json(writer, int(res.get("http_status", 200 if res.get("ok") else 400)), res)
                return
            if method == "GET" and path == "/api/v2/admin/recovery":
                await self._send_json(writer, 200, self.recovery_mgr.inspect_outage())
                return
            if method == "POST" and path == "/api/v2/admin/recovery/preview":
                if self.runtime.lifecycle not in ("RECOVERY_REQUIRED", "PREVIEW", "RECOVERING"):
                    await self._send_json(writer, 409, {"ok": False, "reason": "recovery_not_required", "lifecycle": self.runtime.lifecycle})
                    return
                raw_dur = data.get("duration_ns")
                dur_ns: int | None = None
                if raw_dur is not None:
                    dur_ns, err_d = self._parse_int(raw_dur, field="duration_ns")
                    if err_d:
                        await self._send_json(writer, 400, {"ok": False, "error": err_d, "reason": err_d})
                        return
                r_num, err_rn = self._parse_int(data.get("rate_num", 1), field="rate_num")
                r_den, err_rd = self._parse_int(data.get("rate_den", 1), field="rate_den")
                if err_rn or err_rd or r_num is None or r_den is None:
                    await self._send_json(writer, 400, {"ok": False, "error": err_rn or err_rd or "invalid_rate"})
                    return
                res = self.recovery_mgr.preview(
                    mode=str(data.get("mode", "FREEZE")),
                    admin_principal_id=principal.account_id,
                    duration_ns=dur_ns,
                    rate_num=r_num,
                    rate_den=r_den,
                )
                await self._send_json(writer, 200 if res.get("ok") else 400, res)
                return
            if method == "POST" and path == "/api/v2/admin/recovery/commit":
                if self.runtime.lifecycle not in ("RECOVERY_REQUIRED", "PREVIEW", "RECOVERING"):
                    await self._send_json(writer, 409, {"ok": False, "reason": "recovery_not_required", "lifecycle": self.runtime.lifecycle})
                    return
                res = self.recovery_mgr.commit(str(data.get("preview_hash", "")), admin_principal_id=principal.account_id)
                if res.get("ok"):
                    self.runtime = res["runtime"]
                    self.auth.runtime = self.runtime
                    if self.on_recovery_committed is not None:
                        self.on_recovery_committed(self.runtime)
                    res_out = {k: v for k, v in res.items() if k != "runtime"}
                    await self._send_json(writer, 200, res_out)
                else:
                    await self._send_json(writer, 400, res)
                return
            if method == "POST" and path == "/api/v2/admin/recovery/cancel":
                if self.runtime.lifecycle not in ("RECOVERY_REQUIRED", "PREVIEW", "RECOVERING"):
                    await self._send_json(writer, 409, {"ok": False, "reason": "recovery_not_required", "lifecycle": self.runtime.lifecycle})
                    return
                res = self.recovery_mgr.cancel(data.get("preview_hash"))
                await self._send_json(writer, 200, res)
                return
            if method == "GET" and path == "/api/v2/admin/metrics":
                metrics = self._build_admin_metrics()
                await self._send_json(writer, 200, metrics)
                return
            if method == "POST" and path == "/api/v2/admin/wipe":
                if self.on_admin_wipe is None:
                    await self._send_json(writer, 501, {"ok": False, "error": "admin_wipe_not_configured"})
                    return
                if str(data.get("confirm", "")).strip() != "WIPE_UNIVERSE":
                    await self._send_json(
                        writer, 400,
                        {"ok": False, "error": "wipe_confirm_required", "expected_confirm": "WIPE_UNIVERSE"},
                    )
                    return
                raw_cat = data.get("catalogue", data.get("catalogue_version"))
                raw_npcs = data.get("npc_count")
                npcs_val: int | None = None
                if raw_npcs is not None and raw_npcs != "":
                    npcs_val, err_n = self._parse_int(raw_npcs, field="npc_count")
                    if err_n:
                        await self._send_json(writer, 400, {"ok": False, "error": err_n})
                        return
                raw_seed = data.get("seed")
                seed_val: int | None = None
                if raw_seed is not None and raw_seed != "":
                    seed_val, err_s = self._parse_int(raw_seed, field="seed")
                    if err_s:
                        await self._send_json(writer, 400, {"ok": False, "error": err_s})
                        return
                raw_drive = data.get("drive_profile", data.get("starter_drive"))
                raw_pships = data.get("player_ships")
                pships_val: int | None = None
                if raw_pships is not None and raw_pships != "":
                    pships_val, err_ps = self._parse_int(raw_pships, field="player_ships")
                    if err_ps or pships_val is None or pships_val < 1 or pships_val > 6:
                        await self._send_json(writer, 400, {"ok": False, "error": err_ps or "invalid_player_ships"})
                        return
                preserve_creds = bool(data.get("preserve_credentials", True))
                # Disconnect all active WS sessions cleanly so clients resync on fresh epoch
                for wsid, sess in list(self._ws_sessions.items()):
                    sess["revoked"] = True
                    ws_w: asyncio.StreamWriter = sess["writer"]
                    try:
                        ws_w.write(_ws_encode_text({"v": 4, "type": "session_revoked", "reason": "universe_wiped"}))
                        ws_w.write(_ws_close_frame(4401, "universe_wiped"))
                        ws_w.close()
                    except Exception:
                        pass
                    self._ws_sessions.pop(wsid, None)
                wipe_kwargs: dict[str, Any] = {
                    "catalogue_version": str(raw_cat) if raw_cat else None,
                    "npc_count": npcs_val,
                    "seed": seed_val,
                    "preserve_credentials": preserve_creds,
                    "admin_principal_id": principal.account_id,
                }
                if raw_drive:
                    wipe_kwargs["starter_drive"] = str(raw_drive).strip()
                if pships_val is not None:
                    wipe_kwargs["player_ships"] = pships_val
                res = self.on_admin_wipe(**wipe_kwargs)
                await self._send_json(writer, 200 if res.get("ok") else 400, res)
                return
            if method == "POST" and path == "/api/v2/admin/ships":
                if self.on_admin_spawn_ship is None:
                    await self._send_json(writer, 501, {"ok": False, "error": "admin_spawn_ship_not_configured"})
                    return
                res = self.on_admin_spawn_ship(
                    ship_id=data.get("ship_id"),
                    hull_id=str(data.get("hull_id") or "corvette_escort"),
                    station_id=str(data.get("station_id") or "ceres_low_depot"),
                    berth_id=data.get("berth_id"),
                    drive_profile=data.get("drive_profile"),
                    owner_account_id=str(data.get("owner_account_id") or "acc_captain"),
                    grant_accounts=data.get("grant_accounts"),
                    admin_principal_id=principal.account_id,
                )
                await self._send_json(writer, 200 if res.get("ok") else int(res.get("http_status", 400)), res)
                return
            if method == "POST" and path == "/api/v2/admin/tokens/rotate":
                aid = str(data.get("account_id") or "").strip()
                if not aid:
                    await self._send_json(writer, 400, {"ok": False, "error": "account_id_required"})
                    return
                try:
                    rotated = self.auth.rotate_credential(aid)
                except KeyError:
                    await self._send_json(writer, 404, {"ok": False, "error": "active_account_not_found", "account_id": aid})
                    return
                self.runtime._record_event(
                    kind="credential_rotated",
                    priority=0,
                    entity_id=None,
                    principal_id=principal.account_id,
                    payload={"account_id": aid},
                )
                if hasattr(self.store, "save_runtime") and not self.store.read_only:
                    self.store.save_runtime(self.runtime, create_checkpoint=False)
                await self._send_json(writer, 200, {
                    "ok": True,
                    "account_id": rotated["account_id"],
                    "token": rotated["token"],
                    "ws_disconnected": True,
                })
                return
            if method == "GET" and path == "/api/v2/admin/invites":
                grant_map = self.runtime.config.get("pu_invite_grants") or {}
                items = []
                for inv in self.auth.list_invitations():
                    inv["grant"] = grant_map.get(str(inv.get("invite_id", "")))
                    items.append(inv)
                await self._send_json(writer, 200, {"ok": True, "invites": items})
                return
            if method == "POST" and path == "/api/v2/admin/invites":
                t_role = str(data.get("target_role") or "MEMBER").upper()
                ship_id_g = str(data.get("ship_id") or "").strip()
                raw_roles = data.get("crew_roles")
                crew_roles: list[str] = []
                if ship_id_g:
                    rec_g = self.runtime.registry.get(ship_id_g)
                    if rec_g is None or rec_g.kind != "SHIP":
                        await self._send_json(writer, 400, {"ok": False, "error": "unknown_ship", "ship_id": ship_id_g})
                        return
                    if isinstance(raw_roles, list) and raw_roles:
                        crew_roles = [str(r).strip().upper() for r in raw_roles if str(r).strip()]
                    else:
                        crew_roles = ["HELM", "ENGINEERING", "OPS"]
                    bad_roles = [r for r in crew_roles if r not in VALID_CREW_ROLES]
                    if bad_roles:
                        await self._send_json(writer, 400, {"ok": False, "error": "invalid_crew_roles", "roles": bad_roles})
                        return
                inv_res = self.auth.create_invitation(principal.account_id, target_role=t_role)
                if not inv_res.get("ok"):
                    await self._send_json(writer, 400, inv_res)
                    return
                if ship_id_g:
                    gmap = self.runtime.config.setdefault("pu_invite_grants", {})
                    inv_id_k = str(inv_res["invite_id"])
                    gmap[inv_id_k] = {"ship_id": ship_id_g, "crew_roles": crew_roles}
                    if hasattr(self.store, "save_runtime") and not self.store.read_only:
                        try:
                            self.store.save_runtime(self.runtime, create_checkpoint=False)
                        except Exception:
                            gmap.pop(inv_id_k, None)
                            raise
                await self._send_json(writer, 200, {
                    "ok": True,
                    "invite_id": inv_res["invite_id"],
                    "invite_code": inv_res["invite_code"],
                    "target_role": inv_res["target_role"],
                    "ship_id": ship_id_g or None,
                    "crew_roles": crew_roles,
                })
                return
            if method == "POST" and path.startswith("/api/v2/admin/invites/") and path.endswith("/revoke"):
                iid = path[len("/api/v2/admin/invites/"):-len("/revoke")].strip("/")
                if not iid or "/" in iid:
                    await self._send_json(writer, 400, {"ok": False, "error": "invalid_invite_id"})
                    return
                rv = self.auth.revoke_invitation(principal.account_id, iid)
                if not rv.get("ok"):
                    rsn = str(rv.get("reason", "revoke_failed"))
                    st_rv = 404 if rsn == "invite_not_found" else (409 if rsn == "invite_already_redeemed" else 400)
                    await self._send_json(writer, st_rv, rv)
                    return
                await self._send_json(writer, 200, rv)
                return
            if path.startswith("/api/v2/admin/director/"):
                from ..creation.director import dispatch_director_api

                res_dir = dispatch_director_api(
                    method,
                    path,
                    data,
                    director=self.director_handler,
                    is_admin=True,
                    admin_principal_id=principal.account_id,
                )
                if res_dir is not None:
                    code, payload = res_dir
                    await self._send_json(writer, code, payload)
                    return

        if path.startswith("/api/v2/creator/"):
            from ..creation.studio_server import dispatch_creator_api

            is_loopback = self.bind_host in ("127.0.0.1", "::1", "localhost")
            res = dispatch_creator_api(
                method,
                path,
                data,
                can_write=(principal.membership_role == "ADMIN"),
                on_spawn_pu_ship=self.on_admin_spawn_ship,
                allow_playtest_launch=is_loopback,
                admin_principal_id=principal.account_id,
            )
            if res is not None:
                code, payload = res
                await self._send_json(writer, code, payload)
                return

        await self._send_json(writer, 404, {"error": "not_found"})

    async def _serve_static(self, writer: asyncio.StreamWriter, path: str) -> None:
        if ".." in path:
            await self._send_json(writer, 403, {"error": "forbidden"})
            return
        if path in ("/", "/universe"):
            target = WEB_ROOT / "universe.html"
            if not target.exists():
                target = WEB_ROOT / "index.html"
        elif path in ("/hub", "/index.html"):
            target = WEB_ROOT / "index.html"
        elif path.startswith("/assets/icons/") or path.startswith("/icons/"):
            target = ICONS_DIR / Path(path).name
        elif path.startswith("/assets/fonts/") or path.startswith("/fonts/"):
            target = FONTS_DIR / Path(path).name
        else:
            rel = path.lstrip("/")
            target = WEB_ROOT / rel
            if not target.exists() and not rel.endswith(".html"):
                target = WEB_ROOT / f"{rel}.html"
        if not target.exists() or not target.is_file():
            await self._send_json(writer, 404, {"error": "not_found"})
            return
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        await self._send_http(writer, 200, "OK", target.read_bytes(), content_type=ctype)

    async def _handle_ws(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, headers: dict[str, str]) -> None:
        if not self._origin_allowed(headers.get("origin"), headers.get("host")):
            await self._send_json(writer, 403, {"error": "origin_forbidden"}, "Forbidden")
            writer.close()
            return
        client_ip = self._client_ip(writer, headers)
        if self.public_hardening and self._ws_ip_counts.get(client_ip, 0) >= self.max_ws_per_ip:
            await self._send_json(
                writer, 429,
                {"error": "too_many_ws_connections"},
                extra_headers={"Retry-After": "10"},
            )
            writer.close()
            return
        self._ws_ip_counts[client_ip] = self._ws_ip_counts.get(client_ip, 0) + 1
        ws_id = f"ws_{uuid.uuid4().hex[:8]}"
        principal: Principal | None = None
        channels: dict[str, ScopedReplicationChannel] = {}
        ws_claimed_sessions: set[str] = set()
        ping_sent = False
        try:
            ws_key = headers.get("sec-websocket-key", "")
            if not ws_key or not ws_key.isascii():
                await self._send_json(writer, 400, {"error": "missing_ws_key" if not ws_key else "invalid_ws_key"}, "Bad Request")
                return
            accept = base64.b64encode(hashlib.sha1((ws_key + WS_MAGIC_GUID).encode("ascii")).digest()).decode("ascii")
            resp = (
                "HTTP/1.1 101 Switching Protocols\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
            ).encode("ascii")
            writer.write(resp)
            await writer.drain()

            # Send minimal Wire v=4 hello (ZERO ship/account leaks!)
            writer.write(_ws_encode_text(build_minimal_hello(
                universe_id=self.runtime.universe_id,
                epoch=self.runtime.epoch,
                catalogue_hash=self.catalogue.catalogue_hash,
                lifecycle=self.runtime.lifecycle,
            )))
            await writer.drain()

            while True:
                try:
                    frame = await asyncio.wait_for(_ws_read_frame(reader), timeout=15.0)
                except asyncio.TimeoutError:
                    if ping_sent or principal is None:
                        break
                    ping_sent = True
                    writer.write(b"\x89\x00")
                    await writer.drain()
                    continue
                ping_sent = False
                if frame is None:
                    break
                opcode, payload = frame
                if opcode == 0x8:  # Close
                    if payload == b"oversize":
                        writer.write(_ws_close_frame(1009, "frame_too_large"))
                    else:
                        writer.write(_ws_close_frame(1000, ""))
                    await writer.drain()
                    break
                if opcode == 0xA:  # Pong
                    continue
                if opcode == 0x9:  # Ping
                    writer.write(b"\x8a\x00")
                    await writer.drain()
                    continue
                if opcode != 0x1:
                    continue
                try:
                    msg = json.loads(payload.decode("utf-8"))
                except Exception:
                    writer.write(_ws_encode_text({"v": 4, "type": "error", "reason": "invalid_json"}))
                    await writer.drain()
                    continue
                if not isinstance(msg, dict):
                    writer.write(_ws_encode_text({"v": 4, "type": "error", "reason": "invalid_json_object"}))
                    await writer.drain()
                    continue
                mtype = str(msg.get("type", "")).lower()
                if mtype == "auth":
                    if self.public_hardening:
                        ok_peek, retry_p = self._check_rate_limit(self._auth_hits, client_ip, self.auth_rate_limit_per_min, record=False)
                        if not ok_peek:
                            self._denial_counts["ws_429"] = self._denial_counts.get("ws_429", 0) + 1
                            writer.write(_ws_encode_text({"v": 4, "type": "auth_error", "reason": "rate_limited", "retry_after_s": retry_p}))
                            writer.write(_ws_close_frame(4429, "rate_limited"))
                            await writer.drain()
                            break
                    principal = self.auth.authenticate_token(msg.get("token"))
                    if principal is None:
                        if self.public_hardening:
                            self._check_rate_limit(self._auth_hits, client_ip, self.auth_rate_limit_per_min)
                        self._denial_counts["ws_401"] = self._denial_counts.get("ws_401", 0) + 1
                        writer.write(_ws_encode_text({"v": 4, "type": "auth_error", "reason": "unauthorized"}))
                        writer.write(_ws_close_frame(4401, "unauthorized"))
                        await writer.drain()
                        break
                    self._ws_sessions[ws_id] = {"writer": writer, "account_id": principal.account_id, "channels": channels}
                    writer.write(_ws_encode_text({
                        "v": 4, "type": "auth_ok",
                        "account_id": principal.account_id,
                        "visible_ships": self.auth.visible_ship_ids(principal.account_id),
                    }))
                    await writer.drain()
                    continue

                if principal is None or ws_id not in self._ws_sessions or self._ws_sessions[ws_id].get("revoked"):
                    reason = "session_revoked" if principal is not None else "auth_required"
                    writer.write(_ws_encode_text({"v": 4, "type": "session_revoked" if principal is not None else "error", "reason": reason}))
                    if principal is not None:
                        writer.write(_ws_close_frame(4401, reason))
                        await writer.drain()
                        break
                    await writer.drain()
                    continue

                if mtype == "subscribe":
                    sid = str(msg.get("ship_id", ""))
                    if not self.auth.can_view_ship(principal.account_id, sid):
                        writer.write(_ws_encode_text({"v": 4, "type": "subscribe_error", "ship_id": sid, "reason": "not_visible"}))
                        await writer.drain()
                        continue
                    ch = channels.setdefault(sid, ScopedReplicationChannel(principal.account_id, sid))
                    self.runtime.set_ship_session_online(sid, ws_id, True)
                    sn = self._build_ship_snapshot(principal.account_id, sid)
                    if sn is not None:
                        ch.push_snapshot(sn, force_keyframe=True)
                        for out in ch.drain_outbound():
                            writer.write(_ws_encode_text(out))
                        await writer.drain()
                elif mtype == "command":
                    sid = str(msg.get("ship_id", ""))
                    if not sid or not self.auth.can_view_ship(principal.account_id, sid):
                        writer.write(_ws_encode_text({
                            "v": 4, "type": "command_ack", "ship_id": sid,
                            "command_id": str(msg.get("command_id", "")),
                            "result": {"status": "denied", "reason": "not_visible"},
                        }))
                        await writer.drain()
                        continue
                    cmd_raw = msg.get("command") if isinstance(msg.get("command"), dict) else {}
                    cmd = dict(cmd_raw)
                    cmd["ship_id"] = sid
                    kind = str(cmd.get("type", "")).lower()
                    if kind in ("shipos", "chat"):
                        raw_sess_sc = str(msg.get("session") or ws_id).strip() or ws_id
                        sess_sc = raw_sess_sc if (raw_sess_sc == principal.account_id or raw_sess_sc.startswith(f"{principal.account_id}:")) else f"{principal.account_id}:{raw_sess_sc}"
                        if kind == "shipos":
                            fn_s = getattr(self.runtime, "_shipos_handler", None)
                            if fn_s is None:
                                res_sc = {"status": "denied", "reason": "shipos_unavailable"}
                            else:
                                r_s = fn_s(
                                    sid,
                                    principal_id=principal.account_id,
                                    session=sess_sc,
                                    line=str(cmd.get("line", "")),
                                    command_id=str(msg.get("command_id") or "") or None,
                                )
                                res_sc = {"status": "accepted" if r_s.get("ok") else "denied", **r_s}
                        else:
                            if not self.auth.can_command_ship(principal.account_id, sid):
                                res_sc = {"status": "denied", "reason": "forbidden_role"}
                            else:
                                fn_c = getattr(self.runtime, "_chat_handler", None)
                                r_c = fn_c(sid, principal_id=principal.account_id, session=sess_sc, text=str(cmd.get("text", ""))) if fn_c else {"ok": False, "reason": "chat_unavailable"}
                                res_sc = {"status": "accepted" if r_c.get("ok") else "denied", **r_c}
                        writer.write(_ws_encode_text({
                            "v": 4, "type": "command_ack", "ship_id": sid,
                            "command_id": str(msg.get("command_id", "")),
                            "result": res_sc,
                        }))
                        await writer.drain()
                        continue
                    if kind in ("claim", "release", "handoff_offer", "handoff_accept", "handoff_cancel", "arm", "input", "cut", "undock", "dock", "assist", "abort_assist", "tether", "engineering", "ops", "command", "watch_officer", "resupply_ship", "c2_order", "c2_cancel", "extract_deposit"):
                        if kind in ("engineering", "resupply_ship", "extract_deposit"):
                            seat = "engineering"
                        elif kind == "ops":
                            seat = "ops"
                        elif kind in ("command", "watch_officer", "c2_order", "c2_cancel"):
                            seat = "command"
                        elif kind in ("arm", "input", "cut", "undock", "dock", "assist", "abort_assist", "tether"):
                            seat = "helm"
                        else:
                            seat = str(cmd.get("seat", "helm")).lower()
                        if not self.auth.can_claim_seat(principal.account_id, sid, seat):
                            writer.write(_ws_encode_text({
                                "v": 4, "type": "command_ack", "ship_id": sid,
                                "command_id": str(msg.get("command_id", "")),
                                "result": {"status": "denied", "reason": "forbidden_role", "seat": seat},
                            }))
                            await writer.drain()
                            continue
                    elif kind in (
                        "select_target",
                        "fire",
                        "launch_torpedo",
                        "launch_ordnance",
                        "launch_countermeasure",
                        "set_pdc_mode",
                        "sensor_ping",
                        "salvage_wreck",
                        "cic_pin",
                        "c2_response",
                        "hail_reply",
                        "decode_black_box",
                        "lobby_ready",
                        "prospect_deposit",
                    ):
                        if not self.auth.can_command_ship(principal.account_id, sid):
                            writer.write(_ws_encode_text({
                                "v": 4, "type": "command_ack", "ship_id": sid,
                                "command_id": str(msg.get("command_id", "")),
                                "result": {"status": "denied", "reason": "forbidden_role", "reason_detail": "observer_read_only"},
                            }))
                            await writer.drain()
                            continue
                    raw_sess = str(msg.get("session") or ws_id).strip() or ws_id
                    if raw_sess == principal.account_id or raw_sess.startswith(f"{principal.account_id}:"):
                        sess_id = raw_sess
                    else:
                        sess_id = f"{principal.account_id}:{raw_sess}"
                    cmd_id = str(msg.get("command_id") or "")
                    if kind == "input" and not cmd_id:
                        # High-frequency real-time pilot stick/key stream bypasses SQLite journal write amplification.
                        dispatch_msg = dict(cmd)
                        dispatch_msg["principal_id"] = principal.account_id
                        dispatch_msg["session"] = sess_id
                        out = self.runtime.dispatch(dispatch_msg)
                    else:
                        out = self.store.execute_durable_command(
                            self.runtime,
                            principal_id=principal.account_id,
                            command_id=cmd_id or uuid.uuid4().hex,
                            command=cmd,
                            session=sess_id,
                        )
                    if out.get("status") == "accepted":
                        if kind in ("claim", "arm", "input", "assist"):
                            ws_claimed_sessions.add(sess_id)
                        elif kind == "release" and str(cmd.get("seat", "helm")).lower() == "helm":
                            ws_claimed_sessions.discard(sess_id)
                    writer.write(_ws_encode_text({
                        "v": 4, "type": "command_ack", "ship_id": sid,
                        "command_id": cmd_id,
                        "command_type": kind,
                        "result": out,
                    }))
                    if out.get("status") == "accepted" and kind != "input" and sid in channels:
                        sn = self._build_ship_snapshot(principal.account_id, sid)
                        if sn is not None:
                            ch = channels[sid]
                            ch.push_snapshot(sn)
                            for frame_out in ch.drain_outbound():
                                if frame_out.get("type") == "delta" and not frame_out.get("changes") and not frame_out.get("removals"):
                                    continue
                                writer.write(_ws_encode_text(frame_out))
                    await writer.drain()
                elif mtype == "poll":
                    wrote = False
                    for sid, ch in list(channels.items()):
                        if not self.auth.can_view_ship(principal.account_id, sid):
                            channels.pop(sid, None)
                            self.runtime.set_ship_session_online(sid, ws_id, False)
                            writer.write(_ws_encode_text({"v": 4, "type": "subscription_revoked", "ship_id": sid, "reason": "not_visible"}))
                            wrote = True
                            continue
                        sn = self._build_ship_snapshot(principal.account_id, sid)
                        if sn is not None:
                            ch.push_snapshot(sn)
                            for out in ch.drain_outbound():
                                if out.get("type") == "delta" and not out.get("changes") and not out.get("removals"):
                                    continue
                                writer.write(_ws_encode_text(out))
                                wrote = True
                    if not wrote:
                        writer.write(_ws_encode_text({
                            "v": 4,
                            "type": "pong",
                            "sim_time_ns": str(self.runtime.clock.sim_time_ns),
                            "lifecycle": self.runtime.lifecycle,
                        }))
                    await writer.drain()
        except (ConnectionError, OSError):
            pass
        finally:
            for c_sid in list(channels.keys()):
                self.runtime.set_ship_session_online(c_sid, ws_id, False)
            for claimed_sess in list(ws_claimed_sessions):
                self.runtime.notify_disconnect(claimed_sess)
            self._ws_sessions.pop(ws_id, None)
            rem_ip = self._ws_ip_counts.get(client_ip, 1) - 1
            if rem_ip <= 0:
                self._ws_ip_counts.pop(client_ip, None)
            else:
                self._ws_ip_counts[client_ip] = rem_ip
            try:
                writer.close()
            except Exception:
                pass
