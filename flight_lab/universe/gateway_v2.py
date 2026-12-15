"""Persistent Universe REST /api/v2 & RFC-6455 /ws/v2/stream gateway (zero external deps, PU-04)."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import mimetypes
from pathlib import Path
import struct
import uuid
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

from .auth import AuthService, Principal
from .ephemeris import CelestialCatalogue
from .recovery import OutageRecoveryManager
from .runtime import UniverseRuntime
from .storage import UniverseStore
from .wire_v4 import (
    ScopedReplicationChannel,
    build_minimal_hello,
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


def _ws_encode_text(payload: dict[str, Any]) -> bytes:
    data = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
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
    except (asyncio.IncompleteReadError, ConnectionError, OSError):
        return None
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
        allowed_origins: set[str] | None = None,
    ) -> None:
        self.runtime = runtime
        self.store = store
        self.auth = auth
        self.catalogue = catalogue
        self.bind_host = str(bind_host)
        self.port = int(port)
        self.bound_port = int(port)
        self.recovery_mgr = recovery_mgr or OutageRecoveryManager(
            store, runtime.universe_id, expected_catalogue_hash=catalogue.catalogue_hash
        )
        self.planner_handler = planner_handler
        self.autonomy_handler = autonomy_handler
        self.service_handler = service_handler
        self.allowed_origins = set(allowed_origins or ())
        self._server: asyncio.AbstractServer | None = None
        # Active WS subscriptions: ws_id -> {"writer", "account_id", "channels": {ship_id: ScopedReplicationChannel}}
        self._ws_sessions: dict[str, dict[str, Any]] = {}
        self.auth.on_revocation = self._on_auth_revocation

    def _on_auth_revocation(self, ship_id: str, account_id: str) -> None:
        """Immediately invalidate active WS subscriptions when a grant or credential is revoked!"""
        for wsid, sess in list(self._ws_sessions.items()):
            if sess.get("account_id") != account_id:
                continue
            channels: dict[str, ScopedReplicationChannel] = sess.get("channels", {})
            if ship_id == "*":
                channels.clear()
                writer: asyncio.StreamWriter = sess["writer"]
                try:
                    writer.write(_ws_encode_text({"v": 4, "type": "session_revoked", "reason": "credential_rotated"}))
                except Exception:
                    pass
                self._ws_sessions.pop(wsid, None)
            elif ship_id in channels:
                channels.pop(ship_id, None)
                writer = sess["writer"]
                try:
                    writer.write(_ws_encode_text({"v": 4, "type": "subscription_revoked", "ship_id": ship_id, "reason": "grant_revoked"}))
                except Exception:
                    pass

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
            await self._server.wait_closed()
            self._server = None

    def _origin_allowed(self, origin: str | None) -> bool:
        if not origin:
            return True  # Non-browser native/CLI clients send no Origin
        if origin in self.allowed_origins:
            return True
        parsed = urlparse(origin)
        return parsed.hostname in ("127.0.0.1", "localhost", "::1")

    def _bearer_principal(self, headers: dict[str, str]) -> Principal | None:
        auth_h = headers.get("authorization", "")
        if not auth_h.lower().startswith("bearer "):
            return None
        return self.auth.authenticate_token(auth_h[7:].strip())

    async def _send_http(
        self,
        writer: asyncio.StreamWriter,
        status: int,
        reason: str,
        body: bytes,
        *,
        content_type: str = "application/json; charset=utf-8",
    ) -> None:
        hdr = (
            f"HTTP/1.1 {status} {reason}\r\n"
            f"Content-Type: {content_type}\r\n"
            f"Content-Length: {len(body)}\r\n"
            f"Cache-Control: no-store\r\n"
            f"Connection: close\r\n\r\n"
        ).encode("ascii")
        writer.write(hdr + body)
        await writer.drain()

    async def _send_json(self, writer: asyncio.StreamWriter, status: int, payload: Any, reason: str = "OK") -> None:
        raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        await self._send_http(writer, status, reason, raw)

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
        for ln in lines[1:]:
            if ":" in ln:
                k, v = ln.split(":", 1)
                headers[k.strip().lower()] = v.strip()

        parsed = urlparse(raw_target)
        path = parsed.path
        query = parse_qs(parsed.query)

        # WebSocket upgrade check for /ws/v2/stream
        if method == "GET" and path == "/ws/v2/stream" and headers.get("upgrade", "").lower() == "websocket":
            await self._handle_ws(reader, writer, headers)
            return

        content_len = int(headers.get("content-length", "0") or "0")
        if content_len > MAX_HTTP_BODY_BYTES:
            await self._send_json(writer, 413, {"error": "payload_too_large"}, "Payload Too Large")
            writer.close()
            return
        body = await reader.readexactly(content_len) if content_len > 0 else b""

        try:
            await self._dispatch_http(writer, method.upper(), path, query, headers, body)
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
            await self._send_json(writer, 200, build_minimal_hello(
                universe_id=self.runtime.universe_id,
                epoch=self.runtime.epoch,
                catalogue_hash=self.catalogue.catalogue_hash,
                lifecycle=self.runtime.lifecycle,
            ))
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

        if method == "GET" and not path.startswith("/api/"):
            await self._serve_static(writer, path)
            return

        # 2. Authenticate bearer principal for all remaining /api/v2/* routes
        principal = self._bearer_principal(headers)
        if principal is None:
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
            await self._send_json(writer, 200, {
                "universe_id": self.runtime.universe_id,
                "name": self.runtime.name,
                "epoch": self.runtime.epoch,
                "lifecycle": self.runtime.lifecycle,
                "catalogue_hash": self.catalogue.catalogue_hash,
                "clock": self.runtime.clock.snapshot_dict(),
                "principal": {
                    "account_id": principal.account_id,
                    "display_name": principal.display_name,
                    "role": principal.membership_role,
                },
            })
            return

        if method == "GET" and path == "/api/v2/catalogue/bodies":
            page = int((query.get("page") or ["0"])[0])
            await self._send_json(writer, 200, paginate_catalogue(self.catalogue, page=page))
            return

        if method == "GET" and path == "/api/v2/ships":
            vis = self.auth.visible_ship_ids(principal.account_id)
            ships = []
            for sid in vis:
                sn = self.auth.scoped_snapshot(principal.account_id, sid)
                if sn is not None:
                    ships.append({
                        "ship_id": sid,
                        "hull_id": sn.get("hull_id"),
                        "lifecycle": sn.get("entity_lifecycle"),
                        "frame": sn.get("frame"),
                        "roles": sorted(self.auth.roles_for_ship(principal.account_id, sid)),
                    })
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
                sn = self.auth.scoped_snapshot(principal.account_id, ship_id)
                if sn is None:
                    await self._send_json(writer, 404, {"error": "not_visible"}, "Not Found")
                    return
                if self.autonomy_handler is not None and hasattr(self.autonomy_handler, "enrich_snapshot"):
                    self.autonomy_handler.enrich_snapshot(ship_id, sn)
                await self._send_json(writer, 200, sn)
                return

            if method == "GET" and sub == ["events"]:
                after_seq = int((query.get("after_seq") or ["0"])[0])
                evs = [
                    e for e in self.runtime.events_log
                    if e.get("entity_id") == ship_id and int(e.get("event_seq", 0)) > after_seq
                ]
                await self._send_json(writer, 200, {"ship_id": ship_id, "events": evs})
                return

            if method == "POST" and sub == ["commands"]:
                cmd_id = str(data.get("command_id") or headers.get("idempotency-key") or uuid.uuid4().hex)
                cmd = dict(data.get("command") or data)
                cmd["ship_id"] = ship_id
                kind = str(cmd.get("type", "")).lower()
                if kind in ("claim", "release", "arm", "input", "cut"):
                    seat = str(cmd.get("seat", "helm")).lower()
                    if not self.auth.can_claim_seat(principal.account_id, ship_id, seat):
                        await self._send_json(writer, 403, {"error": "forbidden_role", "seat": seat}, "Forbidden")
                        return
                sess_id = str(data.get("session") or f"{principal.account_id}:http")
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

            if method == "POST" and sub == ["grants"]:
                res = self.auth.grant_ship_role(
                    principal.account_id, ship_id,
                    str(data.get("account_id", "")), str(data.get("role", "")),
                )
                await self._send_json(writer, 200 if res.get("ok") else 403, res)
                return

            if method == "DELETE" and len(sub) == 2 and sub[0] == "grants":
                res = self.auth.revoke_grant(principal.account_id, ship_id, sub[1])
                await self._send_json(writer, 200 if res.get("ok") else 404, res)
                return

            if method == "POST" and sub == ["plans"] and self.planner_handler is not None:
                res = self.planner_handler(ship_id=ship_id, principal_id=principal.account_id, request=data)
                await self._send_json(writer, 200 if res.get("ok") else 400, res)
                return

            if method == "POST" and sub == ["services"] and self.service_handler is not None:
                res = self.service_handler.request_service(ship_id=ship_id, principal_id=principal.account_id, request=data)
                await self._send_json(writer, 200 if res.get("ok") else 400, res)
                return

            if sub == ["standing-orders"] and self.autonomy_handler is not None:
                if method == "GET":
                    await self._send_json(writer, 200, self.autonomy_handler.get_standing_orders(ship_id))
                    return
                if method == "PUT":
                    res = self.autonomy_handler.set_standing_orders(ship_id, principal.account_id, data)
                    await self._send_json(writer, 200 if res.get("ok") else 400, res)
                    return

        # Plan approval / trajectory / actions endpoints (PU-06 integration hooks)
        if len(parts) >= 4 and parts[0] == "api" and parts[1] == "v2" and parts[2] == "plans" and self.autonomy_handler is not None:
            plan_id = parts[3]
            plan_ship = self.autonomy_handler.ship_for_plan(plan_id)
            if not plan_ship or not self.auth.can_view_ship(principal.account_id, plan_ship):
                await self._send_json(writer, 404, {"error": "not_visible"}, "Not Found")
                return
            sub = parts[4:]
            if method == "GET" and sub == ["trajectory"]:
                page = int((query.get("page") or ["0"])[0])
                samples = self.autonomy_handler.trajectory_samples(plan_id)
                await self._send_json(writer, 200, paginate_trajectory_samples(plan_id, samples, page=page))
                return
            if method == "POST" and sub == ["approve"]:
                res = self.autonomy_handler.approve_plan(plan_id, principal.account_id, data)
                await self._send_json(writer, 200 if res.get("ok") else 400, res)
                return
            if method == "POST" and sub == ["actions"]:
                res = self.autonomy_handler.plan_action(plan_id, principal.account_id, data)
                await self._send_json(writer, 200 if res.get("ok") else 400, res)
                return

        if len(parts) == 5 and parts[:3] == ["api", "v2", "stations"] and parts[4] == "services" and self.service_handler is not None:
            await self._send_json(writer, 200, self.service_handler.station_services(parts[3]))
            return

        # 4. Admin-only clock & outage recovery endpoints
        if path.startswith("/api/v2/admin/"):
            if not self.auth.is_admin(principal.account_id):
                await self._send_json(writer, 403, {"error": "admin_required"}, "Forbidden")
                return
            if method == "POST" and path == "/api/v2/admin/clock":
                action = str(data.get("action", "set_rate")).lower()
                if self.runtime.lifecycle not in ("RUNNING", "PAUSED", "READY"):
                    await self._send_json(
                        writer, 409,
                        {"ok": False, "error": "lifecycle_blocks_clock", "lifecycle": self.runtime.lifecycle},
                        "Conflict",
                    )
                    return
                if action == "pause":
                    if self.runtime.lifecycle == "PAUSED":
                        await self._send_json(writer, 200, {"ok": True, "lifecycle": self.runtime.lifecycle, "clock": self.runtime.clock.snapshot_dict()})
                        return
                    ev = self.runtime.pause(principal_id=principal.account_id, reason=str(data.get("reason", "admin_pause")))
                    await self._send_json(writer, 200, {"ok": True, "lifecycle": self.runtime.lifecycle, "clock": self.runtime.clock.snapshot_dict(), "event_seq": ev["event_seq"]})
                    return
                rate_num = int(data.get("rate_num", 1))
                rate_den = int(data.get("rate_den", 1))
                if action == "resume":
                    if self.runtime.lifecycle in ("PAUSED", "READY"):
                        ev = self.runtime.resume(
                            rate_num=rate_num,
                            rate_den=rate_den,
                            principal_id=principal.account_id,
                        )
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
                    ev = self.runtime.resume(rate_num=rate_num, rate_den=rate_den, principal_id=principal.account_id)
                    await self._send_json(writer, 200, {"ok": True, "lifecycle": self.runtime.lifecycle, "clock": self.runtime.clock.snapshot_dict(), "event_seq": ev["event_seq"]})
                    return
                res = self.runtime.set_shared_rate(rate_num, rate_den, principal_id=principal.account_id)
                await self._send_json(writer, 200 if res.get("status") == "accepted" else 400, res)
                return
            if method == "GET" and path == "/api/v2/admin/recovery":
                await self._send_json(writer, 200, self.recovery_mgr.inspect_outage())
                return
            if method == "POST" and path == "/api/v2/admin/recovery/preview":
                res = self.recovery_mgr.preview(
                    mode=str(data.get("mode", "FREEZE")),
                    admin_principal_id=principal.account_id,
                    duration_ns=data.get("duration_ns"),
                    rate_num=int(data.get("rate_num", 1)),
                    rate_den=int(data.get("rate_den", 1)),
                )
                await self._send_json(writer, 200 if res.get("ok") else 400, res)
                return
            if method == "POST" and path == "/api/v2/admin/recovery/commit":
                res = self.recovery_mgr.commit(str(data.get("preview_hash", "")), admin_principal_id=principal.account_id)
                if res.get("ok"):
                    self.runtime = res["runtime"]
                    self.auth.runtime = self.runtime
                    res_out = {k: v for k, v in res.items() if k != "runtime"}
                    await self._send_json(writer, 200, res_out)
                else:
                    await self._send_json(writer, 400, res)
                return
            if method == "POST" and path == "/api/v2/admin/recovery/cancel":
                res = self.recovery_mgr.cancel(data.get("preview_hash"))
                await self._send_json(writer, 200, res)
                return

        await self._send_json(writer, 404, {"error": "not_found"}, "Not Found")

    async def _serve_static(self, writer: asyncio.StreamWriter, path: str) -> None:
        if path in ("/", "/universe"):
            target = WEB_ROOT / "universe.html"
            if not target.exists():
                target = WEB_ROOT / "index.html"
        elif path.startswith("/assets/icons/"):
            target = ICONS_DIR / Path(path).name
        elif path.startswith("/assets/fonts/"):
            target = FONTS_DIR / Path(path).name
        else:
            rel = path.lstrip("/")
            if ".." in rel:
                await self._send_json(writer, 403, {"error": "forbidden"}, "Forbidden")
                return
            target = WEB_ROOT / rel
            if not target.exists() and not rel.endswith(".html"):
                target = WEB_ROOT / f"{rel}.html"
        if not target.exists() or not target.is_file():
            await self._send_json(writer, 404, {"error": "not_found"}, "Not Found")
            return
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        await self._send_http(writer, 200, "OK", target.read_bytes(), content_type=ctype)

    async def _handle_ws(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, headers: dict[str, str]) -> None:
        if not self._origin_allowed(headers.get("origin")):
            await self._send_json(writer, 403, {"error": "origin_forbidden"}, "Forbidden")
            writer.close()
            return
        ws_key = headers.get("sec-websocket-key", "")
        if not ws_key:
            await self._send_json(writer, 400, {"error": "missing_ws_key"}, "Bad Request")
            writer.close()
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

        ws_id = f"ws_{uuid.uuid4().hex[:8]}"
        principal: Principal | None = None
        channels: dict[str, ScopedReplicationChannel] = {}
        try:
            while True:
                frame = await asyncio.wait_for(_ws_read_frame(reader), timeout=15.0)
                if frame is None:
                    break
                opcode, payload = frame
                if opcode == 0x8:  # Close
                    break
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
                mtype = str(msg.get("type", "")).lower()
                if mtype == "auth":
                    principal = self.auth.authenticate_token(msg.get("token"))
                    if principal is None:
                        writer.write(_ws_encode_text({"v": 4, "type": "auth_error", "reason": "unauthorized"}))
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

                if principal is None:
                    writer.write(_ws_encode_text({"v": 4, "type": "error", "reason": "auth_required"}))
                    await writer.drain()
                    continue

                if mtype == "subscribe":
                    sid = str(msg.get("ship_id", ""))
                    if not self.auth.can_view_ship(principal.account_id, sid):
                        writer.write(_ws_encode_text({"v": 4, "type": "subscribe_error", "ship_id": sid, "reason": "not_visible"}))
                        await writer.drain()
                        continue
                    ch = channels.setdefault(sid, ScopedReplicationChannel(principal.account_id, sid))
                    sn = self.auth.scoped_snapshot(principal.account_id, sid)
                    if sn is not None:
                        if self.autonomy_handler is not None and hasattr(self.autonomy_handler, "enrich_snapshot"):
                            self.autonomy_handler.enrich_snapshot(sid, sn)
                        ch.push_snapshot(sn, force_keyframe=True)
                        for out in ch.drain_outbound():
                            writer.write(_ws_encode_text(out))
                        await writer.drain()
                elif mtype == "poll":
                    for sid, ch in list(channels.items()):
                        if not self.auth.can_view_ship(principal.account_id, sid):
                            channels.pop(sid, None)
                            writer.write(_ws_encode_text({"v": 4, "type": "subscription_revoked", "ship_id": sid, "reason": "not_visible"}))
                            continue
                        sn = self.auth.scoped_snapshot(principal.account_id, sid)
                        if sn is not None:
                            if self.autonomy_handler is not None and hasattr(self.autonomy_handler, "enrich_snapshot"):
                                self.autonomy_handler.enrich_snapshot(sid, sn)
                            ch.push_snapshot(sn)
                            for out in ch.drain_outbound():
                                writer.write(_ws_encode_text(out))
                    await writer.drain()
        except (asyncio.TimeoutError, ConnectionError, OSError):
            pass
        finally:
            self._ws_sessions.pop(ws_id, None)
            try:
                writer.close()
            except Exception:
                pass
