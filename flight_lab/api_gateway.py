"""Zero-dependency decoupled Ship API Gateway (Sprint 43 / ADR-047).

Connects to FlightServer over loopback Wire v=3 (or v=2) TCP links:
- One read-only telemetry fan-out link per ship (strict FlightServer Fog-of-War isolation,
  zero extra sim-loop load per browser/observer).
- One on-demand control TCP link per (principal_id, ship_id) for genuine single-owner
  seat arbitration, ShipOS drafts, and bit-exact flight_lab.replay traces.

Exposes:
- Versioned HTTP/1.1 REST API (/api/v1/...)
- Multiplexed RFC-6455 WebSocket stream (/ws/v1/stream) with first-message auth,
  strict Origin CSWSH protection, sparse deltas at 5/15/30 Hz, and slow-consumer shedding.
- Static zero-build Web Cockpit (/ , /term, /engineering, /ops, /helm, /command, /studio).
"""
from __future__ import annotations

import argparse
import asyncio
import base64
from collections import deque
import copy
from dataclasses import dataclass, field
import hashlib
import json
import math
import mimetypes
import os
from pathlib import Path
import secrets
import signal
import struct
import sys
import time
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from .qr_svg import render_qr_svg
from .shipos import parse_line as parse_shipos_line
from .wire import (
    LineBuffer,
    VERSION_V2,
    VERSION_V3,
    apply_v3_frame,
    diff_dict,
    send_frame,
)

ROOT = Path(__file__).resolve().parents[1]
WEB_ROOT = ROOT / "web_cockpit"
DOCS_ROOT = ROOT / "docs"
THEME_TOKENS_PATH = ROOT / "cockpit" / "theme" / "tokens.json"
ICONS_DIR = ROOT / "cockpit" / "assets" / "icons"
FONTS_DIR = ROOT / "cockpit" / "assets" / "fonts"

GATEWAY_VERSION = "2.0.0"
DEFAULT_WEB_BIND = "127.0.0.1"
DEFAULT_WEB_PORT = 8765
WS_MAGIC_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_HTTP_BODY_BYTES = 256 * 1024
MAX_WS_FRAME_BYTES = 64 * 1024
MAX_WS_QUEUE = 24
WS_WRITE_TIMEOUT_S = 1.5
WS_AUTH_TIMEOUT_S = 5.0
_STATUS_REASONS = {
    200: "OK",
    400: "Bad Request",
    401: "Unauthorized",
    403: "Forbidden",
    404: "Not Found",
    413: "Payload Too Large",
    500: "Internal Server Error",
    503: "Service Unavailable",
}

VALID_SCOPES = frozenset({
    "observer",
    "shipos:exec",
    "seat:helm",
    "seat:engineering",
    "seat:ops",
    "seat:command",
    "seat:tactical",
    "seat:cut",
    "hardware",
    "admin",
})

SECTION_KEYS: dict[str, tuple[str, ...]] = {
    "tactical": ("tick", "revision", "epoch", "ship_id", "seat_owners", "enabled_seats",
                 "solo_mode", "tactical"),
    "summary": (
        "tick", "revision", "epoch", "fixture", "ship_id", "hull_id", "role_class",
        "visual_model", "hull_geometry",
        "bridge_class", "bridge_shutter_closed", "cam_wall_mode", "optics_status",
        "loadout_id", "faction", "sector_id", "sector_title", "armed", "mode",
        "alert_condition", "finished", "outcome", "debrief", "dock_state", "berth_id",
        "enabled_seats", "seat_owners", "solo_mode", "watch_officers", "fleet_ids",
        "difficulty", "sim_time_s", "cruise_rate", "credits", "hud_bus_online",
        "main_fuel_kg", "drive_temp_k", "policy_shots", "policy_intercepts",
        "salvage_job", "salvage_receipt", "shakedown", "cic_pins", "handoff_offers",
        "fire_control", "mission_brief", "mission_status",
    ),
    "propulsion": (
        "tick", "revision", "ship_id", "armed", "mode", "requested", "available",
        "delivered", "delivered_n", "main_max_n", "main_fuel_kg", "main_fuel_cap_kg",
        "rcs_fuel_kg", "rcs_fuel_cap_kg", "unlimited_rcs", "rcs_requested", "rcs_delivered_n",
        "remaining_dv_mps", "mass_kg", "dry_mass_kg", "accel_g", "max_safe_g",
        "effective_max_safe_g", "crew_stress", "g_loc_active", "drive_s", "rcs_s",
        "overdrive", "sas_enabled", "tether_state", "tether_target",
        "tether_rest_m", "tether_spool", "tether_tension_n", "tether_peak_n",
        "tether_max_n", "reasons",
    ),
    "power": (
        "tick", "revision", "ship_id", "reactor_cap", "reactor_mw", "reactor_health",
        "banks", "bus_split", "bus_drive_mw", "bus_coolant_mw", "bus_sensors_mw",
        "bus_pd_mw", "drive_full_mw", "coolant_full_mw", "pd_capacitor_mj",
        "pd_capacitor_max_mj", "hud_bus_online", "eng_policy", "eng_policy_note",
        "available", "delivered", "reasons",
    ),
    "thermal": (
        "tick", "revision", "ship_id", "drive_temp_k", "drive_temp_rate_ks", "t_warn_k",
        "t_trip_k", "t_reset_k", "thermal_limit", "thermal_trip", "radiator_deployed",
        "radiator_mode", "radiator_health", "heatsink_temp_k", "heatsink_max_k",
        "ir_signature_kw", "overdrive",
    ),
    "compartments": (
        "tick", "revision", "ship_id", "compartments", "dc_priority_deck",
        "juice_doses", "juice_doses_cap", "juice_active", "juice_active_ticks",
        "stim_load", "stim_cooldown_ticks", "crew_stress", "g_loc_active",
        "effective_max_safe_g",
    ),
    "tracks": (
        "tick", "revision", "ship_id", "position_m", "velocity_mps", "heading_deg",
        "pitch_deg", "roll_deg", "tracks", "salvos", "threats", "projectiles", "projectile_kinds",
        "countermeasures", "gravity_sources", "beacon_id", "beacon_position_m",
        "beacon_velocity_mps", "berth_id", "berth_ids", "berth_position_m",
        "sensor_mode", "sensors_online", "sensor_health", "sensor_ping_ticks",
        "sensor_ping_cooldown_ticks", "jammer_enabled", "jammer_active", "jammer_mw",
        "jamming_zones", "iff_mode", "iff_code", "iff_compromised", "unmasked_ids",
        "datalink_allies", "target_id", "boresight_target_id", "boresight_aligned",
        "boresight_err_deg", "boresight_precision", "boresight_lead_pos_m",
        "boresight_tof_s", "target_subsystem", "nav_guidance", "cic_pins",
        "thermal_flares", "sensor_coverage", "probe_ammo", "probe_ammo_cap", "probes", "rail_align_request",
    ),
    "subsystems": (
        "tick", "revision", "ship_id", "subsystems", "active_patch", "spare_parts",
        "spare_parts_cap", "active_service", "transfer_manifold", "dock_state",
        "berth_id", "loadout_id", "hardpoints", "optics_status", "bridge_class",
        "bridge_shutter_closed", "cam_wall_mode",
    ),
    "alerts": (
        "tick", "revision", "ship_id", "alert_condition", "alerts", "reasons",
        "active_hail", "comms_history", "black_boxes", "reputation", "pending_comms",
        "comms_delay", "narrative_briefing", "narrative_mission_id",
    ),
    "shipos": (
        "tick", "revision", "ship_id", "chat_log", "draft_plan", "alerts",
        "alert_condition", "seat_owners", "enabled_seats", "hud_bus_online",
        "active_hail", "comms_history",
    ),
    "navigation": (
        "tick", "revision", "ship_id", "position_m", "velocity_mps", "q",
        "heading_deg", "pitch_deg", "roll_deg", "rate_rad_s", "omega_body_rad_s",
        "range_m", "speed_mps", "closing_mps", "beacon_id", "beacon_position_m",
        "beacon_velocity_mps", "berth_id", "berth_ids", "berth_position_m",
        "dock_state", "dock_metrics", "assist_mode", "assist_phase", "assist_fault",
        "hard_flip_countdown_s",
        "commanded_heading", "plotted_course", "eta_s", "est_fuel_kg",
        "remaining_dv_mps", "dwell_ticks", "gravity_sources", "cruise_rate",
        "cruise_reason", "contracts", "active_contract_id", "completed_contracts",
        "sector_id", "sector_title", "sector_jumps", "transit_gates",
        "nav_guidance", "cic_pins", "bridge_class", "bridge_shutter_closed",
        "cam_wall_mode", "optics_status", "shakedown", "salvage_receipt", "salvage_rejection",
    ),
    "weapons": (
        "tick", "revision", "ship_id", "railgun_ammo", "railgun_ammo_cap",
        "railgun_damage", "torpedo_ammo", "torpedo_ammo_cap",
        "ordnance_family", "ordnance_variant", "ordnance_ammo", "ordnance_ammo_cap",
        "cm_ammo", "cm_ammo_cap",
        "pd_ammo", "pd_ammo_cap", "pd_capacitor_mj", "pd_capacitor_max_mj", "pdc", "pdc_mode", "pdc_status",
        "pdc_turrets", "pdc_blind_arc", "pdc_priority_target", "pdc_intercept_prob",
        "policy", "policy_status", "policy_target",
        "policy_shots", "policy_intercepts", "boresight_target_id", "boresight_aligned",
        "boresight_err_deg", "boresight_precision", "boresight_lead_pos_m",
        "boresight_tof_s", "target_subsystem", "weapon_mount", "weapon_gimbal_deg",
        "threats", "fire_control", "rail_align_request", "available", "delivered", "reasons",
    ),
    "command": (
        "tick", "revision", "ship_id", "faction", "alert_condition", "dc_priority_deck",
        "command_overrides", "watch_officers", "c2_orders", "c2_pending_for_me",
        "datalink_allies", "fleet_ids", "fleet_order", "fleet_order_target",
        "squadron_state", "active_hail", "comms_history", "reputation", "seat_owners",
        "enabled_seats", "cic_pins", "nav_guidance", "handoff_offers",
    ),
}

ACTION_REQUIRED_SCOPE: dict[str, str] = {
    "cut": "seat:cut",
    "arm": "seat:helm",
    "input": "seat:helm",
    "assist": "seat:helm",
    "set_heading": "seat:helm",
    "plot_course": "seat:helm",
    "abort_assist": "seat:helm",
    "fire": "seat:helm",
    "sas": "seat:helm",
    "dock_latch": "seat:helm",
    "undock": "seat:helm",
    "tether": "seat:helm",
    "select_berth": "seat:helm",
    "contract": "seat:helm",
    "cruise_skip": "seat:helm",
    "theater_jump": "seat:helm",
    "c2_response": "seat:helm",
    "engineering": "seat:engineering",
    "eng_policy": "seat:engineering",
    "service": "seat:engineering",
    "loadout": "seat:engineering",
    "ops": "seat:ops",
    "command": "seat:command",
    "tactical": "seat:tactical",
    "c2_order": "seat:command",
    "hail_reply": "seat:command",
    "watch_officer": "seat:command",
    "alert_ack": "shipos:exec",
    "cic_pin": "shipos:exec",
    "chat": "shipos:exec",
    "lobby_ready": "shipos:exec",
    "sector_save": "shipos:exec",
    "shipos": "shipos:exec",
    "phrase_draft": "shipos:exec",
    "phrase_confirm": "shipos:exec",
}

PAGE_ROUTES = {
    "/": "index.html",
    "/index.html": "index.html",
    "/term": "term.html",
    "/engineering": "engineering.html",
    "/ops": "ops.html",
    "/helm": "helm.html",
    "/command": "command.html",
    "/tactical": "tactical.html",
    "/studio": "studio.html",
    "/creator": "creator.html",
}


def extract_section(snapshot: dict[str, Any], section: str) -> dict[str, Any]:
    if section == "full":
        return copy.deepcopy(snapshot)
    keys = SECTION_KEYS.get(section)
    if keys is None:
        raise KeyError(f"unknown_section:{section}")
    return {k: copy.deepcopy(snapshot[k]) for k in keys if k in snapshot}


def _scope_satisfies(scopes: frozenset[str], required: str, *, action_kind: str = "", action_payload: dict | None = None) -> bool:
    if "admin" in scopes:
        return True
    if required == "observer":
        return bool(scopes)
    if required == "seat:cut":
        return ("seat:cut" in scopes) or ("seat:helm" in scopes)
    if required == "shipos:exec":
        return bool(scopes & {"shipos:exec", "seat:helm", "seat:engineering", "seat:ops", "seat:command", "seat:tactical"})
    if required == "seat:engineering" and action_kind == "engineering" and (action_payload or {}).get("action") in ("inject_juice", "bridge_shutter", "cam_wall_mode"):
        return bool(scopes & {"seat:engineering", "seat:helm", "seat:ops", "seat:command", "hardware"})
    if action_kind in ("hail_reply", "c2_response", "contract") and bool(scopes & {"seat:command", "seat:ops", "seat:helm"}):
        return True
    if action_kind in ("c2_order", "watch_officer") and bool(scopes & {"seat:command", "seat:helm"}):
        return True
    if required in scopes:
        return True
    return False


@dataclass
class TokenRecord:
    token: str
    principal_id: str
    label: str
    ships: frozenset[str]
    scopes: frozenset[str]
    rate_limit_hz: float = 15.0
    created_at: float = field(default_factory=time.time)
    expires_at: float | None = None
    revoked: bool = False

    def is_active(self) -> bool:
        if self.revoked:
            return False
        if self.expires_at is not None and time.time() >= self.expires_at:
            return False
        return True

    def allows_ship(self, ship_id: str) -> bool:
        return "*" in self.ships or ship_id in self.ships

    def public_dict(self) -> dict[str, Any]:
        return {
            "principal_id": self.principal_id,
            "label": self.label,
            "ships": sorted(self.ships),
            "scopes": sorted(self.scopes),
            "rate_limit_hz": self.rate_limit_hz,
            "created_at": round(self.created_at, 3),
            "expires_at": round(self.expires_at, 3) if self.expires_at is not None else None,
            "revoked": self.revoked,
        }


@dataclass
class PairingPin:
    pin: str
    label: str
    ships: frozenset[str]
    scopes: frozenset[str]
    rate_limit_hz: float
    expires_at: float
    consumed: bool = False


class TokenRegistry:
    """Manages capability-scoped bearer tokens and one-time 6-digit pairing PINs."""

    def __init__(self, admin_token: str | None = None):
        self.tokens: dict[str, TokenRecord] = {}
        self.by_principal: dict[str, TokenRecord] = {}
        self.pins: dict[str, PairingPin] = {}
        self.admin_token = admin_token or secrets.token_urlsafe(24)
        self.issue_token(
            label="gateway-admin",
            ships=("*",),
            scopes=("admin",),
            rate_limit_hz=30.0,
            explicit_token=self.admin_token,
            principal_id="admin",
        )

    def issue_token(
        self,
        *,
        label: str,
        ships: tuple[str, ...] | list[str] | frozenset[str],
        scopes: tuple[str, ...] | list[str] | frozenset[str],
        rate_limit_hz: float = 15.0,
        ttl_s: float | None = None,
        explicit_token: str | None = None,
        principal_id: str | None = None,
    ) -> TokenRecord:
        clean_scopes = frozenset(str(s).strip() for s in scopes if str(s).strip())
        invalid = clean_scopes - VALID_SCOPES
        if not clean_scopes or invalid:
            raise ValueError(f"invalid_scopes:{sorted(invalid)}")
        clean_ships = frozenset(str(s).strip() for s in ships if str(s).strip())
        if not clean_ships:
            raise ValueError("empty_ships")
        hz = max(1.0, min(30.0, float(rate_limit_hz)))
        tok = explicit_token or secrets.token_urlsafe(24)
        pid = principal_id or f"web-{secrets.token_hex(6)}"
        rec = TokenRecord(
            token=tok,
            principal_id=pid,
            label=str(label or "client")[:64],
            ships=clean_ships,
            scopes=clean_scopes,
            rate_limit_hz=hz,
            expires_at=(time.time() + float(ttl_s)) if ttl_s is not None else None,
        )
        self.tokens[tok] = rec
        self.by_principal[pid] = rec
        return rec

    def lookup(self, token: str | None) -> TokenRecord | None:
        if not token:
            return None
        rec = self.tokens.get(token)
        if rec is None or not rec.is_active():
            return None
        return rec

    def revoke(self, principal_id: str) -> bool:
        rec = self.by_principal.get(principal_id)
        if rec is None:
            return False
        rec.revoked = True
        return True

    def create_pin(
        self,
        *,
        label: str,
        ships: list[str] | tuple[str, ...],
        scopes: list[str] | tuple[str, ...],
        rate_limit_hz: float = 15.0,
        ttl_s: float = 300.0,
    ) -> PairingPin:
        clean_scopes = frozenset(str(s).strip() for s in scopes if str(s).strip())
        invalid = clean_scopes - VALID_SCOPES
        if not clean_scopes or invalid:
            raise ValueError(f"invalid_scopes:{sorted(invalid)}")
        clean_ships = frozenset(str(s).strip() for s in ships if str(s).strip())
        if not clean_ships:
            raise ValueError("empty_ships")
        # Purge expired pins
        now = time.time()
        for k in [k for k, p in self.pins.items() if p.consumed or p.expires_at <= now]:
            self.pins.pop(k, None)
        pin = f"{secrets.randbelow(900000) + 100000:06d}"
        while pin in self.pins:
            pin = f"{secrets.randbelow(900000) + 100000:06d}"
        rec = PairingPin(
            pin=pin,
            label=str(label or "paired-device")[:64],
            ships=clean_ships,
            scopes=clean_scopes,
            rate_limit_hz=max(1.0, min(30.0, float(rate_limit_hz))),
            expires_at=now + max(15.0, min(3600.0, float(ttl_s))),
        )
        self.pins[pin] = rec
        return rec

    def claim_pin(self, pin: str) -> TokenRecord | None:
        rec = self.pins.get(str(pin or "").strip())
        if rec is None or rec.consumed or time.time() >= rec.expires_at:
            return None
        rec.consumed = True
        return self.issue_token(
            label=rec.label,
            ships=rec.ships,
            scopes=rec.scopes,
            rate_limit_hz=rec.rate_limit_hz,
        )


class SimWireLink:
    """Async Wire v=3 / v=2 loopback TCP link to FlightServer."""

    def __init__(
        self,
        host: str,
        port: int,
        *,
        sim_token: str | None = None,
        ship_id: str | None = None,
        on_snapshot=None,
        on_event=None,
        on_disconnect=None,
    ):
        self.host = host
        self.port = int(port)
        self.sim_token = sim_token
        self.target_ship_id = ship_id
        self.on_snapshot = on_snapshot
        self.on_event = on_event
        self.on_disconnect = on_disconnect
        self._explicit_close = False

        self.reader: asyncio.StreamReader | None = None
        self.writer: asyncio.StreamWriter | None = None
        self._buf = LineBuffer()
        self._rx_task: asyncio.Task | None = None
        self._write_lock = asyncio.Lock()

        self.version = VERSION_V2
        self.static_meta: dict[str, Any] = {}
        self.epoch: str | None = None
        self.session: str | None = None
        self.seq = 0
        self.latest: dict[str, Any] | None = None
        self.connected = False
        self.ready_ev = asyncio.Event()
        self._ack_waiters: dict[int, asyncio.Future] = {}
        self._reply_events: dict[int, list[dict[str, Any]]] = {}
        self.recent_events: deque[dict[str, Any]] = deque(maxlen=64)

    async def connect(self, timeout: float = 4.0) -> None:
        self.reader, self.writer = await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port), timeout=timeout
        )
        self.connected = True
        self._rx_task = asyncio.create_task(self._rx_loop(), name=f"sim-wire-{self.target_ship_id or 'root'}")
        await asyncio.wait_for(self.ready_ev.wait(), timeout=timeout)
        if self.sim_token:
            ack, _ = await self.send_packet("auth", token=self.sim_token)
            if ack.get("status") != "accepted":
                raise PermissionError(f"sim_auth_denied:{ack.get('reason')}")
        if self.target_ship_id and self.version >= VERSION_V2:
            cur_sid = (self.latest or {}).get("ship_id")
            if cur_sid != self.target_ship_id:
                ack, _ = await self.send_packet("select_ship", ship_id=self.target_ship_id)
                if ack.get("status") != "accepted":
                    raise ValueError(f"select_ship_denied:{ack.get('reason')}")
                # Wait briefly for a snapshot belonging to the target ship
                deadline = time.monotonic() + 1.5
                while (self.latest or {}).get("ship_id") != self.target_ship_id and time.monotonic() < deadline:
                    await asyncio.sleep(0.015)

    async def close(self) -> None:
        self._explicit_close = True
        self.connected = False
        if self._rx_task is not None and not self._rx_task.done():
            self._rx_task.cancel()
            try:
                await self._rx_task
            except asyncio.CancelledError:
                pass
        if self.writer is not None:
            try:
                self.writer.close()
                await self.writer.wait_closed()
            except Exception:
                pass
        for fut in self._ack_waiters.values():
            if not fut.done():
                fut.set_exception(ConnectionError("sim_wire_closed"))
        self._ack_waiters.clear()

    async def _rx_loop(self) -> None:
        assert self.reader is not None
        try:
            while True:
                chunk = await self.reader.read(8192)
                if not chunk:
                    break
                for record, _raw in self._buf.feed(chunk):
                    kind = record.get("type")
                    if kind == "hello":
                        self.version = int(record.get("v", VERSION_V2))
                        self.static_meta = record.get("static_meta", {}) or {}
                        self.epoch = record.get("epoch")
                        self.session = record.get("session")
                    elif kind in ("snapshot", "snapshot_delta"):
                        if self.version >= VERSION_V3:
                            self.latest = apply_v3_frame(self.latest, record, self.static_meta)
                        elif kind == "snapshot":
                            self.latest = record
                        if self.latest is not None:
                            if not self.ready_ev.is_set():
                                self.ready_ev.set()
                            if self.on_snapshot is not None:
                                self.on_snapshot(self.latest)
                    elif kind == "ack":
                        seq = record.get("seq")
                        fut = self._ack_waiters.pop(seq, None)
                        if fut is not None and not fut.done():
                            fut.set_result(record)
                    elif kind == "event":
                        self.recent_events.append(record)
                        seq = record.get("seq")
                        if seq is not None and record.get("reason") == "shipos_reply":
                            self._reply_events.setdefault(seq, []).append(record)
                        if self.on_event is not None:
                            self.on_event(record)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            print(f"[SimWireLink] rx_loop error ({self.session}): {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
        finally:
            self.connected = False
            if self.writer is not None and not self.writer.is_closing():
                try:
                    self.writer.close()
                except Exception:
                    pass
            for fut in self._ack_waiters.values():
                if not fut.done():
                    fut.set_exception(ConnectionError("sim_wire_disconnected"))
            self._ack_waiters.clear()
            if not self._explicit_close and self.on_disconnect is not None:
                try:
                    self.on_disconnect(self)
                except Exception:
                    pass

    async def send_packet(self, msg_type: str, /, *, _timeout: float = 3.0, **fields: Any) -> tuple[dict[str, Any], dict[str, Any] | None]:
        if not self.connected or self.writer is None or self.latest is None:
            raise ConnectionError("sim_not_connected")
        async with self._write_lock:
            self.seq += 1
            req_seq = self.seq
            loop = asyncio.get_running_loop()
            fut: asyncio.Future = loop.create_future()
            self._ack_waiters[req_seq] = fut
            payload = {
                "v": self.version,
                "type": msg_type,
                "epoch": self.epoch,
                "session": self.session,
                "seq": req_seq,
                "seen_tick": int(self.latest["tick"]),
                **fields,
            }
            frame = send_frame(payload)
            self.writer.write(frame)
            await self.writer.drain()
        ack = await asyncio.wait_for(fut, timeout=_timeout)
        # Allow a tiny window for a trailing shipos_reply event on the same tick
        if msg_type in ("shipos", "phrase_draft", "phrase_confirm") and req_seq not in self._reply_events:
            await asyncio.sleep(0.025)
        replies = self._reply_events.pop(req_seq, None)
        return ack, (replies[-1] if replies else None)


@dataclass
class WsSubscription:
    ship_id: str
    topics: set[str] = field(default_factory=lambda: {"summary"})
    hz: float = 15.0
    last_sent_at: float = 0.0
    last_state: dict[str, dict[str, Any]] = field(default_factory=dict)


class WsClientSession:
    """One authenticated RFC-6455 WebSocket subscriber with bounded backpressure queue."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, client_id: str):
        self.reader = reader
        self.writer = writer
        self.client_id = client_id
        self.token_rec: TokenRecord | None = None
        self.subs: dict[str, WsSubscription] = {}
        self.outbound: deque[tuple[bytes, bool]] = deque()
        self.wake_ev = asyncio.Event()
        self.closed = False
        self.dropped_frames = 0
        self.sent_frames = 0
        self.stalled = False
        self.needs_keyframe = False

    def enqueue(self, payload: dict[str, Any], *, replaceable: bool = False) -> bool:
        if self.closed:
            return False
        raw = json.dumps(payload, separators=(",", ":"), allow_nan=False).encode("utf-8")
        frame = encode_ws_frame(raw, opcode=0x1)
        if len(self.outbound) >= MAX_WS_QUEUE:
            if replaceable:
                # Shed oldest replaceable telemetry frame first & schedule lossless keyframe resync
                self.needs_keyframe = True
                for idx, (_data, is_rep) in enumerate(self.outbound):
                    if is_rep:
                        del self.outbound[idx]
                        self.dropped_frames += 1
                        break
                else:
                    self.dropped_frames += 1
                    return False
            else:
                # Shed one replaceable frame to make room for critical ack/event
                for idx, (_data, is_rep) in enumerate(self.outbound):
                    if is_rep:
                        del self.outbound[idx]
                        self.dropped_frames += 1
                        self.needs_keyframe = True
                        break
                else:
                    self.stalled = True
                    self.closed = True
                    self.wake_ev.set()
                    return False
        self.outbound.append((frame, replaceable))
        self.wake_ev.set()
        return True


def encode_ws_frame(payload: bytes, *, opcode: int = 0x1) -> bytes:
    header = bytearray()
    header.append(0x80 | (opcode & 0x0F))
    length = len(payload)
    if length < 126:
        header.append(length)
    elif length <= 0xFFFF:
        header.append(126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(127)
        header.extend(struct.pack("!Q", length))
    return bytes(header) + payload


async def read_ws_frame(reader: asyncio.StreamReader) -> tuple[int, bytes] | None:
    try:
        hdr = await reader.readexactly(2)
    except (asyncio.IncompleteReadError, ConnectionError):
        return None
    b0, b1 = hdr[0], hdr[1]
    opcode = b0 & 0x0F
    masked = bool(b1 & 0x80)
    length = b1 & 0x7F
    if length == 126:
        ext = await reader.readexactly(2)
        length = struct.unpack("!H", ext)[0]
    elif length == 127:
        ext = await reader.readexactly(8)
        length = struct.unpack("!Q", ext)[0]
    if length > MAX_WS_FRAME_BYTES:
        raise ValueError("ws_frame_too_large")
    mask_key = await reader.readexactly(4) if masked else b""
    payload = bytearray(await reader.readexactly(length)) if length else bytearray()
    if masked and length:
        for i in range(length):
            payload[i] ^= mask_key[i & 3]
    return opcode, bytes(payload)


class ShipApiGateway:
    """Decoupled stdlib asyncio HTTP/REST + RFC-6455 WebSocket gateway."""

    def __init__(
        self,
        sim_host: str,
        sim_port: int,
        *,
        sim_token: str | None = None,
        sim_director_token: str | None = None,
        web_bind: str = DEFAULT_WEB_BIND,
        web_port: int = DEFAULT_WEB_PORT,
        admin_token: str | None = None,
        allowed_origins: set[str] | None = None,
        disconnect_grace_s: float = 5.0,
    ):
        self.sim_host = sim_host
        self.sim_port = int(sim_port)
        self.sim_token = sim_token
        self.sim_director_token = sim_director_token if sim_director_token is not None else (os.environ.get("SSV3_DIRECTOR_TOKEN") or None)
        self.web_bind = web_bind
        self.web_port = int(web_port)
        self.registry = TokenRegistry(admin_token=admin_token)
        self.extra_allowed_origins = set(allowed_origins or ())
        self.disconnect_grace_s = max(0.0, float(disconnect_grace_s))

        self.telemetry_links: dict[str, SimWireLink] = {}
        self.sim_online: dict[str, bool] = {}
        self.sim_reconnect_count = 0
        self.ship_snapshots: dict[str, dict[str, Any]] = {}
        self.ship_events: dict[str, deque[dict[str, Any]]] = {}
        self.control_links: dict[tuple[str, str], SimWireLink] = {}
        self.ws_clients: dict[str, WsClientSession] = {}
        self._disconnect_timers: dict[str, asyncio.Task] = {}
        self._disconnect_deadlines: dict[str, float] = {}

        self._server: asyncio.AbstractServer | None = None
        self._fanout_task: asyncio.Task | None = None
        self._watchdog_task: asyncio.Task | None = None
        self._control_lock = asyncio.Lock()
        self.bound_host = web_bind
        self.bound_port = web_port
        self.scenario_id = "unknown"
        self.wire_version = VERSION_V2
        self._closing = False

    async def start(self) -> tuple[str, int]:
        # Connect initial telemetry link and discover all ships in fleet
        root_link = SimWireLink(
            self.sim_host,
            self.sim_port,
            sim_token=self.sim_token,
            on_snapshot=self._on_ship_snapshot,
            on_event=self._on_ship_event,
            on_disconnect=self._on_telemetry_disconnect,
        )
        await root_link.connect()
        assert root_link.latest is not None
        self.wire_version = root_link.version
        self.scenario_id = str(root_link.latest.get("fixture", "unknown"))
        first_sid = str(root_link.latest.get("ship_id", "lab_ship"))
        root_link.target_ship_id = first_sid
        self.telemetry_links[first_sid] = root_link
        self.sim_online[first_sid] = True
        self.ship_snapshots[first_sid] = copy.deepcopy(root_link.latest)
        self.ship_events.setdefault(first_sid, deque(maxlen=64))

        fleet_ids = list(root_link.latest.get("fleet_ids") or [first_sid])
        try:
            for sid in fleet_ids:
                if sid not in self.telemetry_links:
                    link = SimWireLink(
                        self.sim_host,
                        self.sim_port,
                        sim_token=self.sim_token,
                        ship_id=sid,
                        on_snapshot=self._on_ship_snapshot,
                        on_event=self._on_ship_event,
                        on_disconnect=self._on_telemetry_disconnect,
                    )
                    await link.connect()
                    self.telemetry_links[sid] = link
                    self.sim_online[sid] = True
                    if link.latest is not None:
                        self.ship_snapshots[sid] = copy.deepcopy(link.latest)
                    self.ship_events.setdefault(sid, deque(maxlen=64))
        except Exception:
            for l in list(self.telemetry_links.values()):
                await l.close()
            self.telemetry_links.clear()
            raise

        self._server = await asyncio.start_server(self._handle_connection, self.web_bind, self.web_port)
        sock = self._server.sockets[0]
        self.bound_host, self.bound_port = sock.getsockname()[:2]
        self._fanout_task = asyncio.create_task(self._ws_fanout_loop(), name="ws-fanout")
        self._watchdog_task = asyncio.create_task(self._telemetry_watchdog_loop(), name="sim-watchdog")
        return self.bound_host, self.bound_port

    async def close(self) -> None:
        self._closing = True
        for task in list(self._disconnect_timers.values()):
            task.cancel()
        for task in list(self._disconnect_timers.values()):
            try:
                await task
            except asyncio.CancelledError:
                pass
        self._disconnect_timers.clear()
        self._disconnect_deadlines.clear()
        if self._watchdog_task is not None:
            self._watchdog_task.cancel()
            try:
                await self._watchdog_task
            except asyncio.CancelledError:
                pass
        if self._fanout_task is not None:
            self._fanout_task.cancel()
            try:
                await self._fanout_task
            except asyncio.CancelledError:
                pass
        for ws in list(self.ws_clients.values()):
            ws.closed = True
            ws.wake_ev.set()
            try:
                ws.writer.close()
            except Exception:
                pass
        self.ws_clients.clear()
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
        for link in list(self.control_links.values()):
            await link.close()
        self.control_links.clear()
        for link in list(self.telemetry_links.values()):
            await link.close()
        self.telemetry_links.clear()

    def _principal_sim_sessions(self, principal_id: str) -> dict[str, str]:
        return {
            sid: link.session
            for (pid, sid), link in self.control_links.items()
            if pid == principal_id and link.connected and link.session
        }

    def _section_for(self, token_rec, ship_id, snap, topic):
        view = extract_section(snap, topic)
        if topic in ("summary", "tactical", "command", "full"):
            link = self.control_links.get((token_rec.principal_id, ship_id))
            view["control_session"] = link.session if link and link.connected else None
        if topic in ("summary", "command", "full"):
            view["handoff_offers"] = copy.deepcopy(snap.get("handoff_offers") or {})
        if topic in ("weapons", "tracks", "full"):
            view["threats"] = copy.deepcopy(snap.get("threats") or [])
        if topic in ("weapons", "summary", "full"):
            view["fire_control"] = copy.deepcopy(snap.get("fire_control"))
        if topic in ("weapons", "full"):
            view["pdc_priority_target"] = snap.get("pdc_priority_target")
            view["pdc_intercept_prob"] = snap.get("pdc_intercept_prob")
        if topic in ("summary", "full"):
            view["sim_online"] = self.sim_online.get(ship_id, True)
        return view

    def _watch_scope(self, ship_id: str) -> str:
        card = (self.ship_snapshots.get(ship_id) or {}).get("tactical") or {}
        owner = str(card.get("owner") or "tactical").strip().lower() or "tactical"
        return "seat:" + owner

    def _on_ship_snapshot(self, snap: dict[str, Any]) -> None:
        sid = str(snap.get("ship_id", "lab_ship"))
        self.ship_snapshots[sid] = copy.deepcopy(snap)

    def _on_ship_event(self, event: dict[str, Any]) -> None:
        sid = str(event.get("ship_id") or "")
        if not sid:
            # Broadcast global event to all known ships
            targets = list(self.ship_snapshots.keys())
        else:
            targets = [sid]
        for tsid in targets:
            self.ship_events.setdefault(tsid, deque(maxlen=64)).append(copy.deepcopy(event))
        # Forward event immediately to authorized WS subscribers subscribed to that ship
        for ws in list(self.ws_clients.values()):
            if ws.closed or ws.token_rec is None or not ws.token_rec.is_active():
                continue
            for tsid in targets:
                if tsid in ws.subs and ws.token_rec.allows_ship(tsid):
                    ws.enqueue({"type": "event", "ship_id": tsid, "event": event}, replaceable=False)

    def _on_telemetry_disconnect(self, link: SimWireLink) -> None:
        if self._closing:
            return
        sid = link.target_ship_id
        if sid is None or self.telemetry_links.get(sid) is not link:
            for k, v in list(self.telemetry_links.items()):
                if v is link:
                    sid = k
                    break
        if sid is None or self.telemetry_links.get(sid) is not link:
            return
        self.sim_online[sid] = False
        try:
            asyncio.get_running_loop().create_task(self._drop_ship_control_links(sid), name=f"drop-ctrl-{sid}")
        except RuntimeError:
            pass
        for ws in list(self.ws_clients.values()):
            if ws.closed or ws.token_rec is None or not ws.token_rec.is_active():
                continue
            if ws.token_rec.allows_ship(sid):
                ws.enqueue(
                    {"type": "sim_link", "ship_id": sid, "online": False, "reason": "sim_disconnected"},
                    replaceable=False,
                )
                sub = ws.subs.get(sid)
                if sub is not None:
                    sub.last_sent_at = 0.0

    def _on_control_disconnect(self, link: SimWireLink) -> None:
        if self._closing:
            return
        for key, cur in list(self.control_links.items()):
            if cur is link:
                self.control_links.pop(key, None)

    async def _drop_ship_control_links(self, ship_id: str, *, keep_epoch: str | None = None) -> None:
        stale: list[SimWireLink] = []
        async with self._control_lock:
            for key in [k for k in self.control_links if k[1] == ship_id]:
                cl = self.control_links[key]
                if keep_epoch is None or not cl.connected or cl.epoch != keep_epoch:
                    stale.append(self.control_links.pop(key))
        for cl in stale:
            await cl.close()

    async def _telemetry_watchdog_loop(self) -> None:
        backoff: dict[str, float] = {}
        next_try: dict[str, float] = {}
        try:
            while not self._closing:
                now = time.monotonic()
                for sid, link in list(self.telemetry_links.items()):
                    if self._closing:
                        break
                    if link.connected:
                        backoff.pop(sid, None)
                        next_try.pop(sid, None)
                        self.sim_online[sid] = True
                        continue
                    if now < next_try.get(sid, 0.0):
                        continue
                    new_link = SimWireLink(
                        self.sim_host,
                        self.sim_port,
                        sim_token=self.sim_token,
                        ship_id=sid,
                        on_snapshot=self._on_ship_snapshot,
                        on_event=self._on_ship_event,
                        on_disconnect=self._on_telemetry_disconnect,
                    )
                    try:
                        await new_link.connect(timeout=2.5)
                        if self._closing:
                            await new_link.close()
                            return
                        old_link = self.telemetry_links.get(sid)
                        self.telemetry_links[sid] = new_link
                        if old_link is not None and old_link is not new_link:
                            await old_link.close()
                        self.wire_version = new_link.version
                        if new_link.latest is not None:
                            self.scenario_id = str(new_link.latest.get("fixture", self.scenario_id))
                            self.ship_snapshots[sid] = copy.deepcopy(new_link.latest)
                        self.sim_online[sid] = True
                        self.sim_reconnect_count += 1
                        backoff.pop(sid, None)
                        next_try.pop(sid, None)
                        await self._drop_ship_control_links(sid, keep_epoch=new_link.epoch)
                        for ws in list(self.ws_clients.values()):
                            if ws.closed or ws.token_rec is None or not ws.token_rec.is_active():
                                continue
                            sub = ws.subs.get(sid)
                            if sub is not None:
                                sub.last_state.clear()
                                sub.last_sent_at = 0.0
                            if ws.token_rec.allows_ship(sid):
                                ws.enqueue(
                                    {
                                        "type": "sim_link",
                                        "ship_id": sid,
                                        "online": True,
                                        "epoch": new_link.epoch,
                                        "reconnect_count": self.sim_reconnect_count,
                                    },
                                    replaceable=False,
                                )
                    except asyncio.CancelledError:
                        await new_link.close()
                        raise
                    except Exception:
                        await new_link.close()
                        delay = min(2.0, max(0.25, backoff.get(sid, 0.125) * 2.0))
                        backoff[sid] = delay
                        next_try[sid] = time.monotonic() + delay
                await asyncio.sleep(0.15)
        except asyncio.CancelledError:
            raise

    def _active_ws_count(self, principal_id: str) -> int:
        return sum(
            1
            for ws in self.ws_clients.values()
            if not ws.closed and ws.token_rec is not None and ws.token_rec.principal_id == principal_id
        )

    def _cancel_disconnect_timer(self, principal_id: str) -> None:
        task = self._disconnect_timers.pop(principal_id, None)
        self._disconnect_deadlines.pop(principal_id, None)
        if task is not None and not task.done():
            task.cancel()

    def _schedule_disconnect_grace(self, principal_id: str) -> None:
        if self._closing or self._active_ws_count(principal_id) > 0:
            return
        if not any(pid == principal_id for pid, _sid in self.control_links):
            return
        self._cancel_disconnect_timer(principal_id)
        self._disconnect_deadlines[principal_id] = time.monotonic() + self.disconnect_grace_s
        self._disconnect_timers[principal_id] = asyncio.create_task(
            self._release_after_grace(principal_id), name=f"grace-{principal_id}"
        )

    async def _release_after_grace(self, principal_id: str) -> None:
        try:
            if self.disconnect_grace_s > 0.0:
                await asyncio.sleep(self.disconnect_grace_s)
            if self._closing or self._active_ws_count(principal_id) > 0:
                return
            stale: list[SimWireLink] = []
            async with self._control_lock:
                for key in [k for k in self.control_links if k[0] == principal_id]:
                    stale.append(self.control_links.pop(key))
            for link in stale:
                await link.close()
        except asyncio.CancelledError:
            raise
        finally:
            self._disconnect_deadlines.pop(principal_id, None)
            if self._disconnect_timers.get(principal_id) is asyncio.current_task():
                self._disconnect_timers.pop(principal_id, None)

    def _build_crew_roster(self, token_rec: TokenRecord, ship_id: str) -> dict[str, Any]:
        snap = self.ship_snapshots[ship_id]
        enabled_seats = list(snap.get("enabled_seats", ["helm"]))
        seat_owners = dict(snap.get("seat_owners", {}))
        handoff_offers = dict(snap.get("handoff_offers", {}))
        now = time.monotonic()

        gateway_sessions: dict[str, str] = {}
        crew: list[dict[str, Any]] = []
        for rec in self.registry.by_principal.values():
            if not rec.is_active() or not rec.allows_ship(ship_id):
                continue
            pid = rec.principal_id
            ws_count = self._active_ws_count(pid)
            cl = self.control_links.get((pid, ship_id))
            session_id = cl.session if cl is not None and cl.connected else None
            grace_dl = self._disconnect_deadlines.get(pid)
            grace_rem = round(max(0.0, grace_dl - now), 1) if grace_dl is not None else None
            if session_id:
                gateway_sessions[session_id] = pid
            # Show caller, active WS clients, active control-link holders, or clients in grace window
            if pid != token_rec.principal_id and ws_count == 0 and session_id is None and grace_rem is None:
                continue
            held = [s for s, owner in seat_owners.items() if session_id and owner == session_id]
            eligible = [s for s in enabled_seats if _scope_satisfies(rec.scopes, f"seat:{s}")]
            crew.append(
                {
                    "principal_id": pid,
                    "label": rec.label,
                    "is_self": pid == token_rec.principal_id,
                    "source": "gateway",
                    "session": session_id,
                    "seats": held,
                    "scopes": sorted(rec.scopes),
                    "eligible_seats": eligible,
                    "ws_count": ws_count,
                    "online": ws_count > 0 or session_id is not None,
                    "grace_remaining_s": grace_rem,
                }
            )

        # Include native cockpit (or direct TCP) sessions holding seats or named in offers
        native_sessions: set[str] = set()
        for owner in seat_owners.values():
            if owner and owner not in gateway_sessions:
                native_sessions.add(str(owner))
        for offer in handoff_offers.values():
            if isinstance(offer, dict):
                for end in (offer.get("from"), offer.get("to")):
                    if end and str(end) not in gateway_sessions:
                        native_sessions.add(str(end))
        for nsid in sorted(native_sessions):
            held = [s for s, owner in seat_owners.items() if owner == nsid]
            crew.append(
                {
                    "principal_id": None,
                    "label": f"Native Cockpit ({nsid})",
                    "is_self": False,
                    "source": "native",
                    "session": nsid,
                    "seats": held,
                    "scopes": [],
                    "eligible_seats": list(enabled_seats),
                    "ws_count": 0,
                    "online": True,
                    "grace_remaining_s": None,
                }
            )

        my_link = self.control_links.get((token_rec.principal_id, ship_id))
        tlink = self.telemetry_links.get(ship_id)
        return {
            "ship_id": ship_id,
            "sim_online": self.sim_online.get(ship_id, True),
            "epoch": snap.get("epoch") or (tlink.epoch if tlink is not None else None),
            "solo_mode": bool(snap.get("solo_mode", True)),
            "enabled_seats": enabled_seats,
            "seat_owners": seat_owners,
            "handoff_offers": handoff_offers,
            "my_principal_id": token_rec.principal_id,
            "my_session": my_link.session if my_link is not None and my_link.connected else None,
            "crew": crew,
        }

    async def _resolve_handoff_target(
        self,
        ship_id: str,
        seat: str,
        *,
        to_principal_id: str | None = None,
        to_session: str | None = None,
    ) -> tuple[int, str | None, str | None]:
        """Validate handoff recipient and return (http_status, target_session_or_None, error_code_or_None)."""
        if to_principal_id:
            target_rec = self.registry.by_principal.get(to_principal_id)
            if target_rec is None or not target_rec.is_active():
                return 404, None, "target_offline"
            if not target_rec.allows_ship(ship_id):
                return 403, None, "target_forbidden_ship"
            if not _scope_satisfies(target_rec.scopes, f"seat:{seat}"):
                return 403, None, "target_forbidden_scope"
            try:
                target_link = await self._get_control_link(to_principal_id, ship_id)
            except (ConnectionError, OSError, TimeoutError):
                return 503, None, "sim_disconnected"
            if not target_link.session:
                return 503, None, "sim_disconnected"
            return 200, target_link.session, None
        clean_sess = str(to_session or "").strip()
        if not clean_sess:
            return 400, None, "missing_handoff_target"
        return 200, clean_sess, None

    def _notify_handoff_target(
        self,
        *,
        ship_id: str,
        seat: str,
        from_rec: TokenRecord,
        from_session: str | None,
        to_principal_id: str | None,
        to_session: str,
    ) -> None:
        if not to_principal_id:
            return
        payload = {
            "type": "handoff_notice",
            "ship_id": ship_id,
            "seat": seat,
            "from_principal_id": from_rec.principal_id,
            "from_label": from_rec.label,
            "from_session": from_session,
            "to_principal_id": to_principal_id,
            "to_session": to_session,
        }
        for ws in list(self.ws_clients.values()):
            if ws.closed or ws.token_rec is None:
                continue
            if ws.token_rec.principal_id == to_principal_id:
                ws.enqueue(payload, replaceable=False)

    async def _get_control_link(self, principal_id: str, ship_id: str) -> SimWireLink:
        key = (principal_id, ship_id)
        async with self._control_lock:
            existing = self.control_links.get(key)
            if existing is not None and existing.connected:
                return existing
            if existing is not None:
                await existing.close()
                self.control_links.pop(key, None)
            link = SimWireLink(
                self.sim_host,
                self.sim_port,
                sim_token=self.sim_token,
                ship_id=ship_id,
                on_disconnect=self._on_control_disconnect,
            )
            await link.connect()
            self.control_links[key] = link
            return link

    async def _revoke_principal_sessions(self, principal_id: str) -> None:
        self._cancel_disconnect_timer(principal_id)
        # Close control links immediately so FlightServer vacates held seats
        for key in [k for k in self.control_links if k[0] == principal_id]:
            link = self.control_links.pop(key)
            await link.close()
        # Disconnect active WS clients belonging to revoked principal
        for ws in list(self.ws_clients.values()):
            if ws.token_rec and ws.token_rec.principal_id == principal_id:
                ws.closed = True
                ws.wake_ev.set()
                try:
                    ws.writer.write(encode_ws_frame(struct.pack("!H", 4401) + b"revoked", opcode=0x8))
                    ws.writer.close()
                except Exception:
                    pass

    async def _ws_fanout_loop(self) -> None:
        try:
            while not self._closing:
                now = time.monotonic()
                for ws in list(self.ws_clients.values()):
                    if ws.closed or ws.token_rec is None:
                        continue
                    if not ws.token_rec.is_active():
                        ws.closed = True
                        ws.wake_ev.set()
                        try:
                            ws.writer.write(encode_ws_frame(struct.pack("!H", 4401) + b"expired", opcode=0x8))
                            ws.writer.close()
                        except Exception:
                            pass
                        continue
                    # Reconcile slow-consumer delta drops with a lossless full keyframe once queue drains
                    if ws.needs_keyframe and len(ws.outbound) < max(4, MAX_WS_QUEUE // 2):
                        for sub in ws.subs.values():
                            sub.last_state.clear()
                            sub.last_sent_at = 0.0
                        ws.needs_keyframe = False
                    for sid, sub in list(ws.subs.items()):
                        if not ws.token_rec.allows_ship(sid):
                            continue
                        period = 1.0 / max(1.0, sub.hz)
                        if now - sub.last_sent_at < period:
                            continue
                        snap = self.ship_snapshots.get(sid)
                        if snap is None:
                            continue
                        tlink = self.telemetry_links.get(sid)
                        epoch = snap.get("epoch") or (tlink.epoch if tlink is not None else None)
                        sub.last_sent_at = now
                        for topic in list(sub.topics):
                            try:
                                cur_sec = self._section_for(ws.token_rec, sid, snap, topic)
                            except KeyError:
                                continue
                            prev_sec = sub.last_state.get(topic)
                            if prev_sec is None:
                                if ws.enqueue(
                                    {
                                        "type": "telemetry",
                                        "mode": "full",
                                        "ship_id": sid,
                                        "topic": topic,
                                        "epoch": epoch,
                                        "tick": snap.get("tick"),
                                        "revision": snap.get("revision"),
                                        "data": cur_sec,
                                    },
                                    replaceable=False,
                                ):
                                    sub.last_state[topic] = cur_sec
                            else:
                                delta = diff_dict(prev_sec, cur_sec)
                                if delta:
                                    if ws.enqueue(
                                        {
                                            "type": "telemetry",
                                            "mode": "delta",
                                            "ship_id": sid,
                                            "topic": topic,
                                            "epoch": epoch,
                                            "tick": snap.get("tick"),
                                            "revision": snap.get("revision"),
                                            "changed": delta,
                                        },
                                        replaceable=True,
                                    ):
                                        sub.last_state[topic] = cur_sec
                                    else:
                                        ws.needs_keyframe = True
                await asyncio.sleep(0.02)
        except asyncio.CancelledError:
            raise

    def _is_origin_allowed(self, origin: str, host_header: str) -> bool:
        if not origin:
            return False
        if origin in self.extra_allowed_origins:
            return True
        try:
            parsed = urlparse(origin)
        except Exception:
            return False
        if parsed.scheme not in ("http", "https"):
            return False
        origin_hostport = parsed.netloc.lower()
        if host_header and origin_hostport == host_header.lower():
            return True
        if parsed.hostname in ("127.0.0.1", "localhost", "::1") and (
            parsed.port == self.bound_port or parsed.port is None
        ):
            return True
        return False

    def _security_headers(self, *, content_type: str = "application/json; charset=utf-8") -> list[tuple[str, str]]:
        return [
            ("Content-Type", content_type),
            ("X-Content-Type-Options", "nosniff"),
            ("X-Frame-Options", "SAMEORIGIN"),
            ("Referrer-Policy", "no-referrer"),
            ("Cross-Origin-Resource-Policy", "same-origin"),
            ("Permissions-Policy", "camera=(), geolocation=(), microphone=()"),
            (
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                "connect-src 'self' ws: wss:; img-src 'self' data:; font-src 'self'; "
                "object-src 'none'; base-uri 'none'; frame-ancestors 'self'",
            ),
            ("Cache-Control", "no-store"),
        ]

    async def _send_http(
        self,
        writer: asyncio.StreamWriter,
        status_code: int,
        reason: str,
        body: bytes,
        *,
        content_type: str = "application/json; charset=utf-8",
        extra_headers: list[tuple[str, str]] | None = None,
    ) -> None:
        hdrs = self._security_headers(content_type=content_type)
        hdrs.append(("Content-Length", str(len(body))))
        hdrs.append(("Connection", "close"))
        if extra_headers:
            hdrs.extend(extra_headers)
        lines = [f"HTTP/1.1 {status_code} {reason}"] + [f"{k}: {v}" for k, v in hdrs]
        raw = ("\r\n".join(lines) + "\r\n\r\n").encode("ascii") + body
        writer.write(raw)
        await writer.drain()

    async def _send_json(self, writer: asyncio.StreamWriter, status_code: int, payload: Any, reason: str = "OK") -> None:
        data = json.dumps(payload, separators=(",", ":"), allow_nan=False).encode("utf-8")
        await self._send_http(writer, status_code, reason, data, content_type="application/json; charset=utf-8")

    async def _handle_connection(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            raw_head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=5.0)
        except Exception:
            writer.close()
            return
        try:
            head_text = raw_head.decode("iso-8859-1")
            lines = head_text.split("\r\n")
            req_line = lines[0].split(" ")
            if len(req_line) < 3:
                await self._send_json(writer, 400, {"error": "bad_request"}, "Bad Request")
                writer.close()
                return
            method, target = req_line[0].upper(), req_line[1]
            headers: dict[str, str] = {}
            for ln in lines[1:]:
                if ":" in ln:
                    k, v = ln.split(":", 1)
                    headers[k.strip().lower()] = v.strip()

            parsed_url = urlparse(target)
            path = unquote(parsed_url.path)
            query = parse_qs(parsed_url.query)

            # WebSocket upgrade check
            if headers.get("upgrade", "").lower() == "websocket" and path == "/ws/v1/stream":
                await self._handle_ws_upgrade(reader, writer, headers)
                return

            content_len = int(headers.get("content-length", "0") or "0")
            max_body_bytes = MAX_HTTP_BODY_BYTES
            if method == "POST" and path in ("/api/v2/creator/kitbash/upload-asset", "/api/v2/creator/packs/install"):
                tok_check = self._bearer_token(headers)
                if tok_check is not None and "admin" in tok_check.scopes:
                    max_body_bytes = 48 * 1024 * 1024
            if content_len < 0 or content_len > max_body_bytes:
                await self._send_json(writer, 413, {"error": "payload_too_large"}, "Payload Too Large")
                writer.close()
                return
            read_timeout = 15.0 if content_len > MAX_HTTP_BODY_BYTES else 5.0
            body = await asyncio.wait_for(reader.readexactly(content_len), timeout=read_timeout) if content_len > 0 else b""
            await self._dispatch_http(writer, method, path, query, headers, body)
        except Exception as err:
            try:
                await self._send_json(writer, 500, {"error": f"gateway_error:{type(err).__name__}"}, "Internal Server Error")
            except Exception:
                pass
        finally:
            try:
                if not writer.is_closing():
                    writer.close()
            except Exception:
                pass

    def _bearer_token(self, headers: dict[str, str]) -> TokenRecord | None:
        auth = headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            return self.registry.lookup(auth[7:].strip())
        return None

    async def _dispatch_http(
        self,
        writer: asyncio.StreamWriter,
        method: str,
        path: str,
        query: dict[str, list[str]],
        headers: dict[str, str],
        body: bytes,
    ) -> None:
        # 1. Public discovery, schemas, tokens & pairing claim
        if method == "GET" and path == "/api/v1/health":
            await self._send_json(
                writer,
                200,
                {
                    "ok": True,
                    "gateway_version": GATEWAY_VERSION,
                    "sim_connected": any(l.connected for l in self.telemetry_links.values()),
                    "sim_online": dict(self.sim_online),
                    "sim_reconnect_count": self.sim_reconnect_count,
                    "disconnect_grace_s": self.disconnect_grace_s,
                    "scenario": self.scenario_id,
                    "wire_version": self.wire_version,
                    "ships_count": len(self.ship_snapshots),
                    "ws_clients": len(self.ws_clients),
                },
            )
            return

        if method == "GET" and path == "/api/v1/openapi.json":
            if (DOCS_ROOT / "openapi_v1.json").exists():
                await self._send_http(writer, 200, "OK", (DOCS_ROOT / "openapi_v1.json").read_bytes())
            else:
                await self._send_json(writer, 404, {"error": "openapi_not_found"}, "Not Found")
            return

        if method == "GET" and path == "/api/v1/asyncapi.json":
            if (DOCS_ROOT / "asyncapi_v1.json").exists():
                await self._send_http(writer, 200, "OK", (DOCS_ROOT / "asyncapi_v1.json").read_bytes())
            else:
                await self._send_json(writer, 404, {"error": "asyncapi_not_found"}, "Not Found")
            return

        if method == "GET" and path == "/api/v1/theme/tokens.json":
            if THEME_TOKENS_PATH.exists():
                await self._send_http(writer, 200, "OK", THEME_TOKENS_PATH.read_bytes())
            else:
                await self._send_json(writer, 404, {"error": "tokens_not_found"}, "Not Found")
            return

        if method == "POST" and path == "/api/v1/pair/claim":
            try:
                data = json.loads(body.decode("utf-8")) if body else {}
            except ValueError:
                await self._send_json(writer, 400, {"error": "invalid_json"}, "Bad Request")
                return
            rec = self.registry.claim_pin(str(data.get("pin", "")))
            if rec is None:
                await self._send_json(writer, 401, {"error": "invalid_or_expired_pin"}, "Unauthorized")
                return
            await self._send_json(writer, 200, {"token": rec.token, **rec.public_dict()})
            return

        # 2. Static web cockpit routes & assets
        if method == "GET" and not path.startswith("/api/"):
            await self._serve_static(writer, path)
            return

        # 3. Authenticated /api/v1 endpoints
        token_rec = self._bearer_token(headers)
        if token_rec is None:
            await self._send_json(writer, 401, {"error": "unauthorized"}, "Unauthorized")
            return

        if method == "GET" and path == "/api/v1/me":
            payload = token_rec.public_dict()
            payload["sim_sessions"] = {
                sid: link.session
                for (pid, sid), link in self.control_links.items()
                if pid == token_rec.principal_id and link.connected and link.session
            }
            await self._send_json(writer, 200, payload)
            return

        if path.startswith("/api/v2/admin/director/"):
            if "admin" not in token_rec.scopes:
                await self._send_json(writer, 403, {"ok": False, "error": "admin_required"}, "Forbidden")
                return
            data_dir: dict[str, Any] = {}
            if body:
                try:
                    parsed_dir = json.loads(body.decode("utf-8"))
                    if not isinstance(parsed_dir, dict):
                        await self._send_json(writer, 400, {"ok": False, "error": "json_object_required"}, "Bad Request")
                        return
                    data_dir = parsed_dir
                except Exception:
                    await self._send_json(writer, 400, {"ok": False, "error": "invalid_json"}, "Bad Request")
                    return
            if not self.sim_director_token:
                await self._send_json(writer, 501, {"ok": False, "error": "sim_director_token_not_configured"})
                return
            root_link = next((lnk for lnk in self.telemetry_links.values() if lnk.connected), None)
            if root_link is None:
                await self._send_json(writer, 503, {"ok": False, "error": "sim_offline"})
                return
            try:
                ack, _ = await root_link.send_packet(
                    "director",
                    director_token=self.sim_director_token,
                    method=method,
                    path=path,
                    payload=data_dir,
                    principal_id=token_rec.principal_id,
                )
            except Exception as exc:
                await self._send_json(writer, 503, {"ok": False, "error": f"sim_director_rpc_failed:{exc}"})
                return
            if ack.get("status") != "accepted":
                await self._send_json(writer, 403, {"ok": False, "error": str(ack.get("reason") or "director_denied")}, "Forbidden")
                return
            code_dir = int(ack.get("http_status", 200))
            payload_dir = ack.get("director_payload") if isinstance(ack.get("director_payload"), dict) else {"ok": False}
            await self._send_json(writer, code_dir, payload_dir)
            return

        if path.startswith("/api/v2/creator/"):
            from .creation.studio_server import dispatch_creator_api

            data_in: dict[str, Any] = {}
            if body:
                try:
                    parsed_in = json.loads(body.decode("utf-8"))
                    if not isinstance(parsed_in, dict):
                        await self._send_json(writer, 400, {"ok": False, "error": "json_object_required"}, "Bad Request")
                        return
                    data_in = parsed_in
                except Exception:
                    await self._send_json(writer, 400, {"ok": False, "error": "invalid_json"}, "Bad Request")
                    return
            is_loopback = self.bound_host in ("127.0.0.1", "::1", "localhost")
            res = dispatch_creator_api(
                method,
                path,
                data_in,
                can_write=("admin" in token_rec.scopes),
                on_spawn_pu_ship=None,
                allow_playtest_launch=is_loopback,
                admin_principal_id=token_rec.principal_id,
            )
            if res is not None:
                code, payload = res
                await self._send_json(writer, code, payload)
                return

        # Admin pairing & token lifecycle
        if path == "/api/v1/pair/create" and method == "POST":
            if "admin" not in token_rec.scopes:
                await self._send_json(writer, 403, {"error": "forbidden_scope"}, "Forbidden")
                return
            try:
                data = json.loads(body.decode("utf-8")) if body else {}
                ships = data.get("ships") or list(self.ship_snapshots.keys())
                scopes = data.get("scopes") or ["observer"]
                station = str(data.get("station", "")).strip().lstrip("/")
                pin_rec = self.registry.create_pin(
                    label=str(data.get("label", "paired-tablet")),
                    ships=ships,
                    scopes=scopes,
                    rate_limit_hz=float(data.get("rate_limit_hz", 15.0)),
                    ttl_s=float(data.get("ttl_s", 300.0)),
                )
            except (ValueError, TypeError) as err:
                await self._send_json(writer, 400, {"error": str(err)}, "Bad Request")
                return
            host_hdr = headers.get("host") or f"{self.bound_host}:{self.bound_port}"
            route = f"/{station}" if station in ("term", "engineering", "ops", "helm", "command", "tactical", "studio", "creator") else "/"
            ship_q = f"&ship={sorted(pin_rec.ships)[0]}" if "*" not in pin_rec.ships and pin_rec.ships else ""
            pair_url = f"http://{host_hdr}{route}?pin={pin_rec.pin}{ship_q}"
            await self._send_json(
                writer,
                200,
                {
                    "pin": pin_rec.pin,
                    "expires_in_s": round(max(0.0, pin_rec.expires_at - time.time()), 1),
                    "ships": sorted(pin_rec.ships),
                    "scopes": sorted(pin_rec.scopes),
                    "rate_limit_hz": pin_rec.rate_limit_hz,
                    "pair_url": pair_url,
                    "qr_svg": render_qr_svg(pair_url),
                },
            )
            return

        if path == "/api/v1/tokens" and method == "GET":
            if "admin" not in token_rec.scopes:
                await self._send_json(writer, 403, {"error": "forbidden_scope"}, "Forbidden")
                return
            await self._send_json(writer, 200, {"tokens": [t.public_dict() for t in self.registry.by_principal.values()]})
            return

        if path == "/api/v1/tokens/revoke" and method == "POST":
            if "admin" not in token_rec.scopes:
                await self._send_json(writer, 403, {"error": "forbidden_scope"}, "Forbidden")
                return
            try:
                data = json.loads(body.decode("utf-8")) if body else {}
            except ValueError:
                await self._send_json(writer, 400, {"error": "invalid_json"}, "Bad Request")
                return
            pid = str(data.get("principal_id", ""))
            if not pid or pid == "admin":
                await self._send_json(writer, 400, {"error": "invalid_principal"}, "Bad Request")
                return
            ok = self.registry.revoke(pid)
            if ok:
                await self._revoke_principal_sessions(pid)
            await self._send_json(writer, 200 if ok else 404, {"revoked": ok, "principal_id": pid})
            return

        # Ship discovery (strictly filtered by token ship allowlist — ZERO FoW leak!)
        if method == "GET" and path == "/api/v1/ships":
            ships_out = []
            for sid, snap in sorted(self.ship_snapshots.items()):
                if not token_rec.allows_ship(sid):
                    continue
                ships_out.append({
                    "ship_id": sid,
                    "hull_id": snap.get("hull_id"),
                    "role_class": snap.get("role_class"),
                    "loadout_id": snap.get("loadout_id"),
                    "faction": snap.get("faction"),
                    "enabled_seats": snap.get("enabled_seats", ["helm"]),
                    "seat_owners": snap.get("seat_owners", {}),
                    "handoff_offers": snap.get("handoff_offers", {}),
                    "sim_online": self.sim_online.get(sid, True),
                    "alert_condition": snap.get("alert_condition", "GREEN"),
                    "tick": snap.get("tick", 0),
                })
            await self._send_json(writer, 200, {"scenario": self.scenario_id, "ships": ships_out})
            return

        # Ship-scoped endpoints: /api/v1/ships/{ship_id}/...
        parts = [p for p in path.split("/") if p]
        if len(parts) >= 4 and parts[0] == "api" and parts[1] == "v1" and parts[2] == "ships":
            ship_id = parts[3]
            if not token_rec.allows_ship(ship_id):
                await self._send_json(writer, 403, {"error": "forbidden_ship"}, "Forbidden")
                return
            if ship_id not in self.ship_snapshots:
                await self._send_json(writer, 404, {"error": "unknown_ship"}, "Not Found")
                return

            tail = parts[4:]
            snap = self.ship_snapshots[ship_id]

            if method == "GET" and tail == ["crew"]:
                await self._send_json(writer, 200, self._build_crew_roster(token_rec, ship_id))
                return

            if method == "GET" and tail == ["snapshot"]:
                sec_param = query.get("sections", [])
                if sec_param:
                    requested_secs = [s.strip() for item in sec_param for s in item.split(",") if s.strip()]
                    out: dict[str, Any] = {"ship_id": ship_id, "tick": snap.get("tick"), "revision": snap.get("revision"), "sections": {}}
                    for sname in requested_secs:
                        if sname not in SECTION_KEYS and sname != "full":
                            await self._send_json(writer, 400, {"error": f"unknown_section:{sname}"}, "Bad Request")
                            return
                        out["sections"][sname] = self._section_for(token_rec, ship_id, snap, sname)
                    await self._send_json(writer, 200, out)
                    return
                await self._send_json(writer, 200, snap)
                return

            if method == "GET" and len(tail) == 2 and tail[0] == "sections":
                sec_name = tail[1]
                if sec_name not in SECTION_KEYS and sec_name != "full":
                    await self._send_json(writer, 404, {"error": f"unknown_section:{sec_name}"}, "Not Found")
                    return
                await self._send_json(writer, 200, self._section_for(token_rec, ship_id, snap, sec_name))
                return

            if method == "POST" and len(tail) == 3 and tail[0] == "seats" and tail[2] in ("claim", "release"):
                seat = tail[1].lower()
                act_kind = tail[2]
                if seat not in ("helm", "engineering", "ops", "command", "tactical"):
                    await self._send_json(writer, 400, {"error": "invalid_seat"}, "Bad Request")
                    return
                if not _scope_satisfies(token_rec.scopes, f"seat:{seat}"):
                    await self._send_json(writer, 403, {"error": "forbidden_scope"}, "Forbidden")
                    return
                status, res = await self._execute_ship_command(token_rec, ship_id, act_kind, {"seat": seat})
                reason = {200: "OK", 400: "Bad Request", 403: "Forbidden", 404: "Not Found", 503: "Service Unavailable"}.get(status, "Error")
                await self._send_json(writer, status, res, reason)
                return

            if method == "POST" and len(tail) == 3 and tail[0] == "seats" and tail[2] == "handoff":
                seat = tail[1].lower()
                if seat not in ("helm", "engineering", "ops", "command", "tactical"):
                    await self._send_json(writer, 400, {"error": "invalid_seat"}, "Bad Request")
                    return
                if not _scope_satisfies(token_rec.scopes, f"seat:{seat}"):
                    await self._send_json(writer, 403, {"error": "forbidden_scope"}, "Forbidden")
                    return
                try:
                    data = json.loads(body.decode("utf-8")) if body else {}
                except ValueError:
                    await self._send_json(writer, 400, {"error": "invalid_json"}, "Bad Request")
                    return
                to_pid = str(data.get("to_principal_id") or "").strip() or None
                to_sess = str(data.get("to_session") or "").strip() or None
                payload: dict[str, Any] = {"seat": seat}
                if to_pid:
                    payload["to_principal_id"] = to_pid
                if to_sess:
                    payload["to_session"] = to_sess
                status, res = await self._execute_ship_command(token_rec, ship_id, "handoff_offer", payload)
                reason = {200: "OK", 400: "Bad Request", 403: "Forbidden", 404: "Not Found", 503: "Service Unavailable"}.get(status, "Error")
                await self._send_json(writer, status, res, reason)
                return

            if method == "POST" and len(tail) == 4 and tail[0] == "seats" and tail[2] == "handoff" and tail[3] == "accept":
                seat = tail[1].lower()
                if seat not in ("helm", "engineering", "ops", "command", "tactical"):
                    await self._send_json(writer, 400, {"error": "invalid_seat"}, "Bad Request")
                    return
                if not _scope_satisfies(token_rec.scopes, f"seat:{seat}"):
                    await self._send_json(writer, 403, {"error": "forbidden_scope"}, "Forbidden")
                    return
                status, res = await self._execute_ship_command(token_rec, ship_id, "handoff_accept", {"seat": seat})
                reason = {200: "OK", 400: "Bad Request", 403: "Forbidden", 404: "Not Found", 503: "Service Unavailable"}.get(status, "Error")
                await self._send_json(writer, status, res, reason)
                return

            if method == "POST" and tail == ["shipos"]:
                try:
                    data = json.loads(body.decode("utf-8")) if body else {}
                except ValueError:
                    await self._send_json(writer, 400, {"error": "invalid_json"}, "Bad Request")
                    return
                line = str(data.get("line", "")).strip()
                if not line:
                    await self._send_json(writer, 400, {"error": "empty_shipos_line"}, "Bad Request")
                    return
                status, res = await self._execute_shipos(token_rec, ship_id, line)
                await self._send_json(writer, status, res, _STATUS_REASONS.get(status, "Error"))
                return

            if method == "POST" and tail == ["phrase_draft"]:
                try:
                    data = json.loads(body.decode("utf-8")) if body else {}
                except ValueError:
                    await self._send_json(writer, 400, {"error": "invalid_json"}, "Bad Request")
                    return
                line = str(data.get("line", "")).strip()
                status, res = await self._execute_ship_command(token_rec, ship_id, "phrase_draft", {"line": line})
                await self._send_json(writer, status, res, _STATUS_REASONS.get(status, "Error"))
                return

            if method == "POST" and tail == ["phrase_confirm"]:
                try:
                    data = json.loads(body.decode("utf-8")) if body else {}
                except ValueError:
                    await self._send_json(writer, 400, {"error": "invalid_json"}, "Bad Request")
                    return
                raw_did = data.get("draft_id", 0)
                if isinstance(raw_did, bool):
                    await self._send_json(writer, 400, {"error": "invalid_draft_id"}, "Bad Request")
                    return
                try:
                    did = int(raw_did)
                except (TypeError, ValueError):
                    await self._send_json(writer, 400, {"error": "invalid_draft_id"}, "Bad Request")
                    return
                payload = {"draft_id": did, "accept": bool(data.get("accept", False))}
                status, res = await self._execute_ship_command(token_rec, ship_id, "phrase_confirm", payload)
                await self._send_json(writer, status, res, _STATUS_REASONS.get(status, "Error"))
                return

            if method == "POST" and tail == ["actions"]:
                try:
                    data = json.loads(body.decode("utf-8")) if body else {}
                except ValueError:
                    await self._send_json(writer, 400, {"error": "invalid_json"}, "Bad Request")
                    return
                kind = str(data.pop("type", "")).strip()
                if not kind:
                    await self._send_json(writer, 400, {"error": "missing_action_type"}, "Bad Request")
                    return
                status, res = await self._execute_ship_command(token_rec, ship_id, kind, data)
                await self._send_json(writer, status, res, _STATUS_REASONS.get(status, "Error"))
                return

        await self._send_json(writer, 404, {"error": "not_found"}, "Not Found")

    async def _execute_shipos(self, token_rec: TokenRecord, ship_id: str, line: str) -> tuple[int, dict[str, Any]]:
        if not _scope_satisfies(token_rec.scopes, "shipos:exec"):
            return 403, {"ok": False, "error": "forbidden_scope", "required": "shipos:exec"}
        # Enforce least-privilege seat scopes on ShipOS verbs before forwarding to FlightServer
        try:
            parsed_kind, parsed_params, req_seat = parse_shipos_line(line)
        except ValueError:
            parsed_kind, parsed_params, req_seat = None, {}, None
        if parsed_kind in ("claim", "release", "switch_seat"):
            target_seat = str(parsed_params.get("seat", "")).lower()
            if not _scope_satisfies(token_rec.scopes, f"seat:{target_seat}"):
                return 403, {"ok": False, "error": "forbidden_scope", "required": f"seat:{target_seat}"}
        elif parsed_kind == "tactical":
            required = self._watch_scope(ship_id)
            if not _scope_satisfies(token_rec.scopes, required):
                return 403, {"ok": False, "error": "forbidden_scope", "required": required}
        elif parsed_kind == "cut":
            if not _scope_satisfies(token_rec.scopes, "seat:cut"):
                return 403, {"ok": False, "error": "forbidden_scope", "required": "seat:cut"}
        elif req_seat is not None:
            if not _scope_satisfies(token_rec.scopes, f"seat:{req_seat}"):
                return 403, {"ok": False, "error": "forbidden_scope", "required": f"seat:{req_seat}"}

        try:
            link = await self._get_control_link(token_rec.principal_id, ship_id)
            ack, reply = await link.send_packet("shipos", line=line)
        except (ConnectionError, OSError, TimeoutError):
            return 503, {"ok": False, "error": "sim_disconnected"}
        return 200, {"ok": ack.get("status") == "accepted", "ack": ack, "reply": reply, "session": link.session}

    async def _execute_ship_command(
        self,
        token_rec: TokenRecord,
        ship_id: str,
        kind: str,
        fields: dict[str, Any],
    ) -> tuple[int, dict[str, Any]]:
        if kind in ("claim", "release", "handoff_offer", "handoff_accept"):
            seat = str(fields.get("seat", "")).lower()
            if seat not in ("helm", "engineering", "ops", "command", "tactical"):
                return 400, {"ok": False, "error": "invalid_seat"}
            req_scope = f"seat:{seat}"
        elif kind == "tactical":
            req_scope = self._watch_scope(ship_id)
            if set(fields) - {"action", "serial", "cmd_id"}:
                return 400, {"ok": False, "error": "invalid_tactical_request"}
        else:
            req_scope = ACTION_REQUIRED_SCOPE.get(kind)
            if req_scope is None:
                return 400, {"ok": False, "error": f"unsupported_action:{kind}"}
        if not _scope_satisfies(token_rec.scopes, req_scope, action_kind=kind, action_payload=fields):
            return 403, {"ok": False, "error": "forbidden_scope", "required": req_scope}

        if kind == "shipos":
            return await self._execute_shipos(token_rec, ship_id, str(fields.get("line", "")))

        wire_fields = {k: v for k, v in fields.items() if k != "cmd_id"}
        to_principal_id: str | None = None
        if kind == "handoff_offer":
            seat = str(wire_fields.get("seat", "")).lower()
            wire_fields["seat"] = seat
            to_principal_id = str(wire_fields.pop("to_principal_id", "") or "").strip() or None
            raw_to_sess = str(wire_fields.get("to_session", "") or "").strip() or None
            t_status, target_session, t_err = await self._resolve_handoff_target(
                ship_id, seat, to_principal_id=to_principal_id, to_session=raw_to_sess
            )
            if t_err or not target_session:
                return t_status, {"ok": False, "error": t_err or "invalid_handoff_target"}
            wire_fields["to_session"] = target_session

        try:
            link = await self._get_control_link(token_rec.principal_id, ship_id)
            ack, reply = await link.send_packet(kind, **wire_fields)
        except (ConnectionError, OSError, TimeoutError):
            return 503, {"ok": False, "error": "sim_disconnected"}

        ok = ack.get("status") == "accepted"
        res: dict[str, Any] = {"ok": ok, "ack": ack, "reply": reply, "session": link.session}
        if kind == "handoff_offer":
            res["seat"] = wire_fields["seat"]
            res["to_session"] = wire_fields["to_session"]
            if to_principal_id:
                res["to_principal_id"] = to_principal_id
            if ok:
                self._notify_handoff_target(
                    ship_id=ship_id,
                    seat=wire_fields["seat"],
                    from_rec=token_rec,
                    from_session=link.session,
                    to_principal_id=to_principal_id,
                    to_session=wire_fields["to_session"],
                )
        elif kind == "handoff_accept":
            res["seat"] = str(wire_fields.get("seat", "")).lower()
        return 200, res

    async def _serve_static(self, writer: asyncio.StreamWriter, path: str) -> None:
        if path == "/favicon.ico":
            svg = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="6" fill="#070e1c"/><path d="M16 5l9 20-9-5-9 5z" fill="#62f5a8"/></svg>'
            await self._send_http(writer, 200, "OK", svg, content_type="image/svg+xml")
            return
        if path in PAGE_ROUTES:
            fpath = WEB_ROOT / PAGE_ROUTES[path]
        elif path.startswith(("/icons/", "/assets/icons/")):
            rel = path[len("/assets/icons/"):] if path.startswith("/assets/icons/") else path[len("/icons/"):]
            fpath = (ICONS_DIR / rel).resolve()
            if not str(fpath).startswith(str(ICONS_DIR.resolve())):
                await self._send_json(writer, 403, {"error": "forbidden_path"}, "Forbidden")
                return
        elif path.startswith(("/fonts/", "/assets/fonts/")):
            rel = path[len("/assets/fonts/"):] if path.startswith("/assets/fonts/") else path[len("/fonts/"):]
            fpath = (FONTS_DIR / rel).resolve()
            if not str(fpath).startswith(str(FONTS_DIR.resolve())):
                await self._send_json(writer, 403, {"error": "forbidden_path"}, "Forbidden")
                return
        else:
            rel = path.lstrip("/")
            fpath = (WEB_ROOT / rel).resolve()
            if not str(fpath).startswith(str(WEB_ROOT.resolve())):
                await self._send_json(writer, 403, {"error": "forbidden_path"}, "Forbidden")
                return

        if not fpath.exists() or not fpath.is_file():
            await self._send_json(writer, 404, {"error": "file_not_found"}, "Not Found")
            return

        ctype, _ = mimetypes.guess_type(str(fpath))
        if fpath.suffix == ".js" or fpath.suffix == ".mjs":
            ctype = "application/javascript; charset=utf-8"
        elif fpath.suffix == ".css":
            ctype = "text/css; charset=utf-8"
        elif fpath.suffix == ".html":
            ctype = "text/html; charset=utf-8"
        elif fpath.suffix == ".svg":
            ctype = "image/svg+xml"
        elif fpath.suffix == ".ttf":
            ctype = "font/ttf"
        elif not ctype:
            ctype = "application/octet-stream"
        await self._send_http(writer, 200, "OK", fpath.read_bytes(), content_type=ctype)

    async def _handle_ws_upgrade(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        headers: dict[str, str],
    ) -> None:
        origin = headers.get("origin", "")
        host_hdr = headers.get("host", "")
        # Strict CSWSH protection: if an Origin header is present (all browsers), it MUST match allowlist
        if origin and not self._is_origin_allowed(origin, host_hdr):
            await self._send_json(writer, 403, {"error": "forbidden_origin"}, "Forbidden")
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

        cid = f"ws-{secrets.token_hex(6)}"
        session = WsClientSession(reader, writer, cid)
        # Optional Authorization: Bearer header for non-browser CLI/HW bridges
        hdr_tok = self._bearer_token(headers)
        if hdr_tok is not None:
            session.token_rec = hdr_tok
            self._cancel_disconnect_timer(hdr_tok.principal_id)
            session.enqueue(
                {
                    "type": "auth_ok",
                    "principal_id": hdr_tok.principal_id,
                    "label": hdr_tok.label,
                    "ships": sorted(self.ship_snapshots.keys()) if "*" in hdr_tok.ships else sorted(hdr_tok.ships),
                    "scopes": sorted(hdr_tok.scopes),
                    "rate_limit_hz": hdr_tok.rate_limit_hz,
                    "sim_sessions": self._principal_sim_sessions(hdr_tok.principal_id),
                    "sim_online": dict(self.sim_online),
                },
                replaceable=False,
            )
        self.ws_clients[cid] = session
        tx_task = asyncio.create_task(self._ws_writer_loop(session), name=f"ws-tx-{cid}")
        try:
            await self._ws_reader_loop(session)
        finally:
            session.closed = True
            session.wake_ev.set()
            tx_task.cancel()
            try:
                await tx_task
            except asyncio.CancelledError:
                pass
            self.ws_clients.pop(cid, None)
            if not self._closing and session.token_rec is not None:
                self._schedule_disconnect_grace(session.token_rec.principal_id)
            try:
                writer.close()
            except Exception:
                pass

    async def _ws_writer_loop(self, session: WsClientSession) -> None:
        try:
            while not session.closed:
                if not session.outbound:
                    session.wake_ev.clear()
                    await session.wake_ev.wait()
                    continue
                frame, _rep = session.outbound.popleft()
                session.writer.write(frame)
                try:
                    await asyncio.wait_for(session.writer.drain(), timeout=WS_WRITE_TIMEOUT_S)
                    session.sent_frames += 1
                except (TimeoutError, ConnectionError, OSError):
                    session.stalled = True
                    session.closed = True
                    break
        except asyncio.CancelledError:
            raise

    async def _ws_reader_loop(self, session: WsClientSession) -> None:
        # Require auth within WS_AUTH_TIMEOUT_S if not pre-authenticated via Bearer header
        auth_deadline = time.monotonic() + WS_AUTH_TIMEOUT_S
        while not session.closed:
            wait_s = max(0.05, auth_deadline - time.monotonic()) if session.token_rec is None else 60.0
            try:
                frame = await asyncio.wait_for(read_ws_frame(session.reader), timeout=wait_s)
            except TimeoutError:
                if session.token_rec is None:
                    session.enqueue({"type": "auth_error", "error": "auth_timeout"}, replaceable=False)
                    await asyncio.sleep(0.02)
                    break
                continue
            except Exception:
                break
            if frame is None:
                break
            opcode, payload = frame
            if opcode == 0x8:  # Close
                break
            if opcode == 0x9:  # Ping -> Pong
                session.outbound.append((encode_ws_frame(payload, opcode=0xA), False))
                session.wake_ev.set()
                continue
            if opcode != 0x1:  # Text only
                continue
            try:
                msg = json.loads(payload.decode("utf-8"))
            except ValueError:
                session.enqueue({"type": "error", "code": "invalid_json"}, replaceable=False)
                continue
            if not isinstance(msg, dict):
                session.enqueue({"type": "error", "code": "invalid_message"}, replaceable=False)
                continue

            mtype = str(msg.get("type", ""))
            if mtype == "ping":
                session.enqueue({"type": "pong", "ts": msg.get("ts")}, replaceable=False)
                continue

            if mtype == "auth":
                rec = self.registry.lookup(str(msg.get("token", "")))
                if rec is None:
                    session.enqueue({"type": "auth_error", "error": "invalid_token"}, replaceable=False)
                    await asyncio.sleep(0.02)
                    break
                session.token_rec = rec
                self._cancel_disconnect_timer(rec.principal_id)
                session.enqueue(
                    {
                        "type": "auth_ok",
                        "principal_id": rec.principal_id,
                        "label": rec.label,
                        "ships": sorted(self.ship_snapshots.keys()) if "*" in rec.ships else sorted(rec.ships),
                        "scopes": sorted(rec.scopes),
                        "rate_limit_hz": rec.rate_limit_hz,
                        "sim_sessions": self._principal_sim_sessions(rec.principal_id),
                        "sim_online": dict(self.sim_online),
                    },
                    replaceable=False,
                )
                continue

            if session.token_rec is None:
                session.enqueue({"type": "auth_error", "error": "auth_required"}, replaceable=False)
                await asyncio.sleep(0.02)
                break

            if not session.token_rec.is_active():
                session.enqueue({"type": "auth_error", "error": "token_revoked"}, replaceable=False)
                await asyncio.sleep(0.02)
                break

            if mtype == "resync":
                req_sid = str(msg.get("ship_id", "") or "")
                for sid, sub in session.subs.items():
                    if not req_sid or sid == req_sid:
                        sub.last_state.clear()
                        sub.last_sent_at = 0.0
                session.needs_keyframe = False
                session.enqueue({"type": "resync_ok", "ship_id": req_sid or "*"}, replaceable=False)
                continue

            if mtype == "subscribe":
                ship_id = str(msg.get("ship_id", ""))
                if not session.token_rec.allows_ship(ship_id):
                    session.enqueue({"type": "error", "code": "forbidden_ship", "ship_id": ship_id}, replaceable=False)
                    continue
                if ship_id not in self.ship_snapshots:
                    session.enqueue({"type": "error", "code": "unknown_ship", "ship_id": ship_id}, replaceable=False)
                    continue
                raw_topics = msg.get("topics") or ["summary"]
                valid_topics = {str(t) for t in raw_topics if str(t) in SECTION_KEYS or str(t) == "full"}
                if not valid_topics:
                    session.enqueue({"type": "error", "code": "invalid_topics"}, replaceable=False)
                    continue
                raw_hz = msg.get("hz", 15.0)
                if isinstance(raw_hz, bool):
                    session.enqueue({"type": "error", "code": "invalid_hz"}, replaceable=False)
                    continue
                try:
                    req_hz = float(raw_hz)
                except (TypeError, ValueError):
                    session.enqueue({"type": "error", "code": "invalid_hz"}, replaceable=False)
                    continue
                if not math.isfinite(req_hz):
                    session.enqueue({"type": "error", "code": "invalid_hz"}, replaceable=False)
                    continue
                hz = max(1.0, min(session.token_rec.rate_limit_hz, min(30.0, req_hz)))
                session.subs[ship_id] = WsSubscription(ship_id=ship_id, topics=valid_topics, hz=hz)
                session.enqueue(
                    {"type": "subscribed", "ship_id": ship_id, "topics": sorted(valid_topics), "hz": hz},
                    replaceable=False,
                )
                continue

            if mtype == "unsubscribe":
                ship_id = str(msg.get("ship_id", ""))
                session.subs.pop(ship_id, None)
                session.enqueue({"type": "unsubscribed", "ship_id": ship_id}, replaceable=False)
                continue

            if mtype in ("cmd", "shipos"):
                cmd_id = msg.get("cmd_id")
                ship_id = str(msg.get("ship_id", ""))
                if not session.token_rec.allows_ship(ship_id):
                    session.enqueue({"type": "cmd_ack", "cmd_id": cmd_id, "ok": False, "status_code": 403, "error": "forbidden_ship"}, replaceable=False)
                    continue
                if ship_id not in self.ship_snapshots:
                    session.enqueue({"type": "cmd_ack", "cmd_id": cmd_id, "ok": False, "status_code": 404, "error": "unknown_ship"}, replaceable=False)
                    continue
                try:
                    if mtype == "shipos":
                        status, res = await self._execute_shipos(session.token_rec, ship_id, str(msg.get("line", "")))
                    else:
                        action_kind = str(msg.get("action", "")).strip()
                        action_fields = dict(msg.get("payload") or {})
                        status, res = await self._execute_ship_command(session.token_rec, ship_id, action_kind, action_fields)
                    session.enqueue({"type": "cmd_ack", "cmd_id": cmd_id, "status_code": status, **res}, replaceable=False)
                except Exception as err:
                    session.enqueue({"type": "cmd_ack", "cmd_id": cmd_id, "ok": False, "status_code": 500, "error": str(err)}, replaceable=False)
                continue

            session.enqueue({"type": "error", "code": f"unknown_type:{mtype}"}, replaceable=False)


async def _run_cli(args: argparse.Namespace) -> int:
    gw = ShipApiGateway(
        args.sim_host,
        args.sim_port,
        sim_token=args.sim_token,
        web_bind=args.web_bind,
        web_port=args.web_port,
        admin_token=args.admin_token,
        disconnect_grace_s=args.disconnect_grace,
    )
    host, port = await gw.start()
    pin_rec = gw.registry.create_pin(
        label="initial-crew",
        ships=("*",),
        scopes=("admin",),
        rate_limit_hz=30.0,
        ttl_s=600.0,
    )
    ops_pin_rec = gw.registry.create_pin(
        label="cic-ops",
        ships=("*",),
        scopes=("seat:ops", "shipos:exec"),
        rate_limit_hz=20.0,
        ttl_s=1800.0,
    )
    eng_pin_rec = gw.registry.create_pin(
        label="engineering",
        ships=("*",),
        scopes=("seat:engineering", "shipos:exec"),
        rate_limit_hz=20.0,
        ttl_s=1800.0,
    )
    info = {
        "web_host": host,
        "web_port": port,
        "sim_host": args.sim_host,
        "sim_port": args.sim_port,
        "scenario": gw.scenario_id,
        "ships": sorted(gw.ship_snapshots.keys()),
        "admin_token": gw.registry.admin_token,
        "initial_pin": pin_rec.pin,
        "ops_pin": ops_pin_rec.pin,
        "engineering_pin": eng_pin_rec.pin,
        "ops_url": f"http://{host}:{port}/ops?pin={ops_pin_rec.pin}",
        "engineering_url": f"http://{host}:{port}/engineering?pin={eng_pin_rec.pin}",
        "url": f"http://{host}:{port}/",
    }
    if args.ready_file:
        rf = Path(args.ready_file).resolve()
        rf.parent.mkdir(parents=True, exist_ok=True)
        tmp = rf.with_name(f".{rf.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(info), encoding="utf-8")
        os.replace(tmp, rf)
    print(json.dumps(info), flush=True)
    print(
        f"Ship API Gateway ready at http://{host}:{port}/ (scenario={gw.scenario_id}, ships={','.join(info['ships'])})\n"
        f"  CIC / Ops Browser:    http://{host}:{port}/ops?pin={ops_pin_rec.pin}\n"
        f"  Engineering Browser:  http://{host}:{port}/engineering?pin={eng_pin_rec.pin}\n"
        f"  Hub (All Stations):   http://{host}:{port}/?pin={pin_rec.pin}\n"
        f"  Admin Bearer Token:   {gw.registry.admin_token}",
        file=sys.stderr,
        flush=True,
    )

    stop_ev = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_ev.set)
        except NotImplementedError:
            pass
    try:
        await stop_ev.wait()
    finally:
        await gw.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sim-host", default="127.0.0.1")
    parser.add_argument("--sim-port", type=int, required=True)
    parser.add_argument("--sim-token", default=None)
    parser.add_argument("--web-bind", default=DEFAULT_WEB_BIND, help="HTTP/WS bind address (default 127.0.0.1)")
    parser.add_argument("--web-port", type=int, default=DEFAULT_WEB_PORT, help="HTTP/WS port (0 = ephemeral)")
    parser.add_argument("--admin-token", default=None, help="explicit admin bearer token (random if omitted)")
    parser.add_argument("--disconnect-grace", type=float, default=5.0, help="seconds to hold browser seats after last WS closes (default 5.0)")
    parser.add_argument("--ready-file", default=None, help="atomically write gateway readiness JSON")
    args = parser.parse_args(argv)
    return asyncio.run(_run_cli(args))


if __name__ == "__main__":
    raise SystemExit(main())
