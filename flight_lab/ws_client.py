"""Zero-dependency Python stdlib RFC-6455 WebSocket + HTTP JSON client for Ship API Gateway."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import secrets
import struct
from typing import Any
import urllib.error
import urllib.request

WS_MAGIC_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def http_json(
    url: str,
    *,
    method: str = "GET",
    token: str | None = None,
    body: dict[str, Any] | None = None,
    timeout: float = 4.0,
) -> tuple[int, dict[str, str], Any]:
    """Perform an HTTP/1.1 JSON request and return (status, lower_headers, parsed_body)."""
    data = json.dumps(body, separators=(",", ":"), allow_nan=False).encode("utf-8") if body is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            try:
                parsed = json.loads(raw.decode("utf-8")) if raw else None
            except ValueError:
                parsed = raw.decode("utf-8", errors="replace")
            return resp.status, hdrs, parsed
    except urllib.error.HTTPError as err:
        raw = err.read()
        hdrs = {k.lower(): v for k, v in err.headers.items()}
        try:
            parsed = json.loads(raw.decode("utf-8")) if raw else None
        except ValueError:
            parsed = raw.decode("utf-8", errors="replace")
        return err.code, hdrs, parsed


def encode_client_ws_frame(payload: bytes, *, opcode: int = 0x1) -> bytes:
    """Encode a masked RFC-6455 client-to-server WebSocket frame."""
    header = bytearray()
    header.append(0x80 | (opcode & 0x0F))
    length = len(payload)
    if length < 126:
        header.append(0x80 | length)
    elif length <= 0xFFFF:
        header.append(0x80 | 126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(0x80 | 127)
        header.extend(struct.pack("!Q", length))
    mask_key = os.urandom(4)
    header.extend(mask_key)
    masked = bytearray(payload)
    for i in range(length):
        masked[i] ^= mask_key[i & 3]
    return bytes(header) + bytes(masked)


class AsyncWsClient:
    """Minimal zero-dependency async RFC-6455 client for gateway tests, smoke & HW bridges."""

    def __init__(self, host: str, port: int, path: str = "/ws/v1/stream"):
        self.host = host
        self.port = int(port)
        self.path = path
        self.reader: asyncio.StreamReader | None = None
        self.writer: asyncio.StreamWriter | None = None
        self.status_code: int = 0

    async def connect(
        self,
        *,
        origin: str | None = None,
        bearer_token: str | None = None,
        timeout: float = 4.0,
    ) -> int:
        self.reader, self.writer = await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port), timeout=timeout
        )
        key = base64.b64encode(secrets.token_bytes(16)).decode("ascii")
        lines = [
            f"GET {self.path} HTTP/1.1",
            f"Host: {self.host}:{self.port}",
            "Upgrade: websocket",
            "Connection: Upgrade",
            f"Sec-WebSocket-Key: {key}",
            "Sec-WebSocket-Version: 13",
        ]
        if origin is not None:
            lines.append(f"Origin: {origin}")
        if bearer_token is not None:
            lines.append(f"Authorization: Bearer {bearer_token}")
        req = ("\r\n".join(lines) + "\r\n\r\n").encode("ascii")
        self.writer.write(req)
        await self.writer.drain()

        raw_head = await asyncio.wait_for(self.reader.readuntil(b"\r\n\r\n"), timeout=timeout)
        head_lines = raw_head.decode("iso-8859-1").split("\r\n")
        status_parts = head_lines[0].split(" ")
        self.status_code = int(status_parts[1]) if len(status_parts) >= 2 else 0
        if self.status_code != 101:
            return self.status_code

        hdrs = {}
        for ln in head_lines[1:]:
            if ":" in ln:
                k, v = ln.split(":", 1)
                hdrs[k.strip().lower()] = v.strip()
        expected = base64.b64encode(hashlib.sha1((key + WS_MAGIC_GUID).encode("ascii")).digest()).decode("ascii")
        if hdrs.get("sec-websocket-accept") != expected:
            raise ConnectionError("invalid_ws_accept_header")
        return 101

    async def send_json(self, obj: dict[str, Any]) -> None:
        assert self.writer is not None
        raw = json.dumps(obj, separators=(",", ":"), allow_nan=False).encode("utf-8")
        self.writer.write(encode_client_ws_frame(raw, opcode=0x1))
        await self.writer.drain()

    async def recv_json(self, timeout: float = 4.0) -> dict[str, Any] | None:
        assert self.reader is not None
        while True:
            try:
                hdr = await asyncio.wait_for(self.reader.readexactly(2), timeout=timeout)
            except (asyncio.IncompleteReadError, ConnectionError):
                return None
            b0, b1 = hdr[0], hdr[1]
            opcode = b0 & 0x0F
            masked = bool(b1 & 0x80)
            length = b1 & 0x7F
            if length == 126:
                length = struct.unpack("!H", await self.reader.readexactly(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", await self.reader.readexactly(8))[0]
            mask = await self.reader.readexactly(4) if masked else b""
            payload = bytearray(await self.reader.readexactly(length)) if length else bytearray()
            if masked and length:
                for i in range(length):
                    payload[i] ^= mask[i & 3]
            if opcode == 0x8:
                return None
            if opcode == 0x9:
                assert self.writer is not None
                self.writer.write(encode_client_ws_frame(bytes(payload), opcode=0xA))
                await self.writer.drain()
                continue
            if opcode == 0x1:
                return json.loads(payload.decode("utf-8"))

    async def close(self) -> None:
        if self.writer is not None:
            try:
                self.writer.write(encode_client_ws_frame(b"", opcode=0x8))
                await self.writer.drain()
            except Exception:
                pass
            try:
                self.writer.close()
                await self.writer.wait_closed()
            except Exception:
                pass
