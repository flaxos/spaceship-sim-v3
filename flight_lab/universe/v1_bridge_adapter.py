"""Unified remote station bridge adapter for Persistent Universe gateway `:8770` (Track H · G-02, ADR-161).

Exposes the standalone multi-station Web Cockpit REST (`/api/v1/*`) and RFC-6455 WebSocket
(`/ws/v1/stream`) contracts directly on `PersistentApiGateway` (`:8770`) so `/hub`, `/helm`,
`/ops`, `/engineering`, `/tactical`, `/command`, `/studio`, and `/term` work over ZeroTier/LAN
with identical A21 Fog-of-War, role RBAC, rate limiting, and origin protections as `/api/v2`.
"""
from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import secrets
import time
import uuid
from typing import Any

from ..api_gateway import (
    ACTION_REQUIRED_SCOPE,
    SECTION_KEYS,
    VALID_SCOPES,
    _scope_satisfies,
    extract_section,
)
from ..wire import diff_dict
from .auth import Principal
from .gateway_v2 import _ws_close_frame, _ws_encode_text, _ws_read_frame

DOCS_ROOT_NAME = "docs"
MAX_PAIR_PINS = 64
PAIR_PIN_TTL_S = 300.0
DEFAULT_V1_TOPICS = ("summary",)


def scopes_for_pu_roles(roles: set[str], *, is_admin: bool = False) -> frozenset[str]:
    """Map PU ship/account roles onto standalone bridge `v1` permission scopes."""
    rset = {str(r or "").upper() for r in roles}
    if is_admin or "ADMIN" in rset:
        return VALID_SCOPES
    scopes: set[str] = {"observer"}
    if "CAPTAIN" in rset:
        scopes.update({
            "seat:helm", "seat:engineering", "seat:ops",
            "seat:command", "seat:tactical", "seat:cut", "shipos:exec",
        })
    if "CREW" in rset:
        scopes.update({"seat:helm", "seat:engineering", "seat:ops", "seat:cut", "shipos:exec"})
    if "HELM" in rset:
        scopes.update({"seat:helm", "seat:cut", "shipos:exec"})
    if "ENGINEERING" in rset:
        scopes.update({"seat:engineering", "shipos:exec"})
    if "OPS" in rset:
        scopes.update({"seat:ops", "shipos:exec"})
    if "COMMAND" in rset:
        scopes.update({"seat:command", "seat:cut", "shipos:exec"})
    if "TACTICAL" in rset:
        scopes.update({"seat:tactical", "seat:ops", "shipos:exec"})
    return frozenset(scopes)


def _principal_all_scopes(gateway: Any, principal: Principal) -> frozenset[str]:
    if gateway.auth.is_admin(principal.account_id):
        return VALID_SCOPES
    union: set[str] = {"observer"}
    for sid in gateway.auth.visible_ship_ids(principal.account_id):
        if sid.startswith("npc_"):
            continue
        union.update(scopes_for_pu_roles(gateway.auth.roles_for_ship(principal.account_id, sid)))
    return frozenset(union)


def _principal_ship_scopes(gateway: Any, principal: Principal, ship_id: str) -> frozenset[str]:
    if gateway.auth.is_admin(principal.account_id):
        return VALID_SCOPES
    return scopes_for_pu_roles(gateway.auth.roles_for_ship(principal.account_id, ship_id))


def _visible_player_ships(gateway: Any, principal: Principal) -> list[str]:
    return [
        sid for sid in gateway.auth.visible_ship_ids(principal.account_id)
        if not str(sid).startswith("npc_")
    ]


class PuV1BridgeAdapter:
    """Projects authoritative PU state onto `/api/v1/*` and `/ws/v1/stream` with zero extra server port."""

    def __init__(self, gateway: Any) -> None:
        self.gw = gateway
        # 6-digit pairing PIN -> {principal_id, account_id, label, ships, scopes, expires_at, consumed}
        self._pins: dict[str, dict[str, Any]] = {}
        # issued pairing session token -> {principal_id, label, ships, scopes, expires_at}
        self._paired_tokens: dict[str, dict[str, Any]] = {}

    def _purge_expired(self) -> None:
        now = time.time()
        for k in [k for k, v in self._pins.items() if v.get("consumed") or float(v.get("expires_at", 0.0)) <= now]:
            self._pins.pop(k, None)
        for k in [k for k, v in self._paired_tokens.items() if float(v.get("expires_at", 0.0)) <= now]:
            self._paired_tokens.pop(k, None)

    def _authenticate(self, token: str | None) -> tuple[Principal | None, frozenset[str] | None, frozenset[str] | None, str]:
        """Return `(principal, ship_allowlist_override, scope_override, label)`."""
        raw = str(token or "").strip()
        if not raw:
            return None, None, None, ""
        self._purge_expired()
        p = self.gw.auth.authenticate_token(raw)
        if p is not None:
            return p, None, None, p.display_name or p.account_id
        pt = self._paired_tokens.get(raw)
        if pt is not None:
            acc = self.gw.auth.get_account(str(pt["account_id"]))
            if acc is not None:
                pr = Principal(
                    account_id=str(pt["account_id"]),
                    display_name=str(pt.get("label") or acc.get("display_name") or pt["account_id"]),
                    membership_role=str(acc.get("membership_role") or acc.get("role") or "MEMBER"),
                    rotation_seq=int(acc.get("rotation_seq") or 0),
                )
                return pr, frozenset(pt["ships"]), frozenset(pt["scopes"]), pr.display_name
        return None, None, None, ""

    def _bearer_ctx(self, headers: dict[str, str]) -> tuple[Principal | None, frozenset[str] | None, frozenset[str] | None, str]:
        auth_h = headers.get("authorization", "")
        if not auth_h.lower().startswith("bearer "):
            return None, None, None, ""
        return self._authenticate(auth_h[7:].strip())

    def _allowed_ships(self, principal: Principal, ship_override: frozenset[str] | None) -> list[str]:
        vis = _visible_player_ships(self.gw, principal)
        if ship_override is None:
            return vis
        return [s for s in vis if s in ship_override]

    def _scopes_for(self, principal: Principal, ship_id: str | None, scope_override: frozenset[str] | None) -> frozenset[str]:
        base = _principal_ship_scopes(self.gw, principal, ship_id) if ship_id else _principal_all_scopes(self.gw, principal)
        if scope_override is None:
            return base
        return base & scope_override

    def _session_id(self, principal: Principal) -> str:
        return f"v1:{principal.account_id}"

    def build_v1_snapshot(self, principal: Principal, ship_id: str, ship_override: frozenset[str] | None = None) -> dict[str, Any] | None:
        if ship_id.startswith("npc_"):
            return None
        if ship_override is not None and ship_id not in ship_override:
            return None
        if not self.gw.auth.can_view_ship(principal.account_id, ship_id):
            return None
        pu_sn = self.gw._build_ship_snapshot(principal.account_id, ship_id)
        if pu_sn is None:
            return None
        rec = self.gw.runtime.registry.get(ship_id)
        actor = getattr(rec, "actor", None) if rec is not None else None
        if actor is None:
            return None

        bv = pu_sn.get("bridge_view") if isinstance(pu_sn.get("bridge_view"), dict) else {}
        tel = bv.get("telemetry") if isinstance(bv.get("telemetry"), dict) else {}
        ref_st = bv.get("reference_station") if isinstance(bv.get("reference_station"), dict) else {}
        pbody = bv.get("primary_body") if isinstance(bv.get("primary_body"), dict) else {}
        cbt = bv.get("combat") if isinstance(bv.get("combat"), dict) else {}
        cdeck = bv.get("comms_deck") if isinstance(bv.get("comms_deck"), dict) else {}
        orb = pu_sn.get("orbital_state") if isinstance(pu_sn.get("orbital_state"), dict) else {}
        eng_o = orb.get("engineering") if isinstance(orb.get("engineering"), dict) else {}
        csum = pu_sn.get("cargo_summary") if isinstance(pu_sn.get("cargo_summary"), dict) else {}
        clk = pu_sn.get("clock") if isinstance(pu_sn.get("clock"), dict) else {}

        sys_snap = actor.systems.snapshot_dict() if hasattr(actor, "systems") and hasattr(actor.systems, "snapshot_dict") else {}
        sub_snap = actor.subsystems.snapshot_dict() if hasattr(actor, "subsystems") and hasattr(actor.subsystems, "snapshot_dict") else {}
        cmp_snap = actor.compartments.snapshot_dict() if hasattr(actor, "compartments") and hasattr(actor.compartments, "snapshot_dict") else {}

        sim_ns = int(str(clk.get("sim_time_ns", orb.get("epoch_ns", "0"))) or "0")
        sim_s = sim_ns / 1e9
        tick_i = int(clk.get("tick_index", round(sim_s * 60.0)))
        rev_i = int(pu_sn.get("entity_revision", 0))

        # Project FoW-filtered contacts/stations into v1 `tracks` dict keyed by id
        tracks: dict[str, dict[str, Any]] = {}
        ref_sid = str(ref_st.get("station_id", "") or "")
        ref_bid = str(ref_st.get("berth_id", "") or "")
        if ref_sid and ref_bid and isinstance(ref_st.get("berth_rel_position_m"), list):
            tracks[ref_bid] = {
                "id": ref_bid,
                "name": str(ref_st.get("name", ref_sid)),
                "kind": "berth",
                "position_m": ref_st["berth_rel_position_m"],
                "velocity_mps": [0.0, 0.0, 0.0],
                "range_m": float(ref_st.get("range_m", 0.0) or 0.0),
                "hostile": False,
                "lost": False,
            }
        for st_item in bv.get("local_stations") or []:
            if isinstance(st_item, dict) and st_item.get("station_id") and st_item["station_id"] != ref_sid:
                stid = str(st_item["station_id"])
                tracks[stid] = {
                    "id": stid,
                    "name": str(st_item.get("name", stid)),
                    "kind": "station",
                    "position_m": st_item.get("rel_position_m", [0.0, 0.0, 0.0]),
                    "velocity_mps": st_item.get("rel_velocity_mps", [0.0, 0.0, 0.0]),
                    "range_m": float(st_item.get("range_m", 0.0) or 0.0),
                    "hostile": False,
                    "lost": False,
                }
        for ns_item in bv.get("nearby_ships") or []:
            if isinstance(ns_item, dict) and ns_item.get("ship_id"):
                nsid = str(ns_item["ship_id"])
                tracks[nsid] = {
                    "id": nsid,
                    "name": nsid.replace("_", " ").title(),
                    "kind": "ship",
                    "hull_id": str(ns_item.get("hull_id", "lab_courier")),
                    "position_m": ns_item.get("rel_position_m", [0.0, 0.0, 0.0]),
                    "velocity_mps": ns_item.get("rel_velocity_mps", [0.0, 0.0, 0.0]),
                    "range_m": float(ns_item.get("range_m", 0.0) or 0.0),
                    "hostile": bool(ns_item.get("hostile", False)),
                    "occluded": bool(ns_item.get("occluded", False)),
                    "lost": False,
                }

        gravs = []
        if pbody and isinstance(pbody.get("rel_position_m"), list):
            gravs.append({
                "id": str(pbody.get("body_id", "ceres")),
                "name": str(pbody.get("name", "Ceres")),
                "position_m": pbody["rel_position_m"],
                "radius_m": float(pbody.get("radius_m", 473000.0) or 473000.0),
                "mu": float(pbody.get("mu", 6.26284e10) or 6.26284e10),
            })

        seat_owners = dict(getattr(actor.pilot, "seats", {}) or {}) if hasattr(actor, "pilot") else {}
        handoffs = dict(getattr(actor.pilot, "handoff_offers", {}) or {}) if hasattr(actor, "pilot") and hasattr(actor.pilot, "handoff_offers") else {}
        teth = cbt.get("tether") if isinstance(cbt.get("tether"), dict) else {}
        salvos = list(bv.get("salvos") or [])
        threats = [s for s in salvos if isinstance(s, dict) and s.get("incoming")]
        fs = cbt.get("fire_solution") if isinstance(cbt.get("fire_solution"), dict) else {}
        alert_cond = "RED" if threats else ("YELLOW" if cbt.get("pdc_mode", "HOLD") not in ("HOLD", "") and cbt.get("hostile_in_range") else "GREEN")
        dock_state = str(ref_st.get("dock_state") or ("HARD_LATCH" if orb.get("fidelity") == "DOCKED" else "FREE"))
        vel_hud = tel.get("hud_rel_velocity_mps") or [0.0, 0.0, 0.0]

        snap: dict[str, Any] = {
            "tick": tick_i,
            "revision": rev_i,
            "epoch": str(self.gw.runtime.epoch),
            "fixture": "persistent_universe",
            "ship_id": ship_id,
            "hull_id": str(sys_snap.get("hull_id") or pu_sn.get("hull_id") or "lab_courier"),
            "role_class": str(getattr(actor, "role_class", "courier")),
            "loadout_id": str(sys_snap.get("loadout_id") or "standard"),
            "faction": str(getattr(actor, "faction", "ceres_combine")),
            "bridge_class": str(getattr(actor, "bridge_class", "MEDIUM_DECK")),
            "bridge_shutter_closed": bool(getattr(actor, "bridge_shutter_closed", False)),
            "cam_wall_mode": str(getattr(actor, "cam_wall_mode", "OPTICAL")),
            "optics_status": str(sys_snap.get("optics_status", "NOMINAL")),
            "sector_id": str(pbody.get("body_id", "ceres")),
            "sector_title": f"{pbody.get('name', 'Ceres')} Orbital Sector",
            "armed": bool(pu_sn.get("armed", False)),
            "mode": str(pu_sn.get("assist_mode") or "MANUAL"),
            "assist_mode": str(pu_sn.get("assist_mode") or "MANUAL"),
            "assist_phase": str(pu_sn.get("assist_phase") or "IDLE"),
            "alert_condition": alert_cond,
            "finished": False,
            "outcome": None,
            "dock_state": dock_state,
            "dock_metrics": ref_st.get("dock_metrics") or {},
            "berth_id": ref_bid,
            "beacon_id": ref_sid or str(pbody.get("body_id", "ceres")),
            "beacon_position_m": ref_st.get("berth_rel_position_m") or pbody.get("rel_position_m") or [0.0, 0.0, 0.0],
            "beacon_velocity_mps": [0.0, 0.0, 0.0],
            "position_m": [0.0, 0.0, 0.0],
            "velocity_mps": list(vel_hud) if isinstance(vel_hud, list) else [0.0, 0.0, 0.0],
            "q": list(pu_sn.get("q_wxyz") or orb.get("q_wxyz") or [1.0, 0.0, 0.0, 0.0]),
            "heading_deg": float(tel.get("heading_deg", 0.0) or 0.0),
            "pitch_deg": float(tel.get("pitch_deg", 0.0) or 0.0),
            "roll_deg": float(tel.get("roll_deg", 0.0) or 0.0),
            "rate_rad_s": list(pu_sn.get("omega_body_rad_s") or [0.0, 0.0, 0.0]),
            "omega_body_rad_s": list(pu_sn.get("omega_body_rad_s") or [0.0, 0.0, 0.0]),
            "range_m": float(tel.get("range_m", 0.0) or 0.0),
            "speed_mps": float(tel.get("speed_mps", 0.0) or 0.0),
            "closing_mps": float(tel.get("closing_mps", 0.0) or 0.0),
            "enabled_seats": ["helm", "engineering", "ops", "command", "tactical"],
            "seat_owners": seat_owners,
            "handoff_offers": handoffs,
            "solo_mode": False,
            "fleet_ids": _visible_player_ships(self.gw, principal),
            "sim_time_s": sim_s,
            "cruise_rate": int(clk.get("rate_num", 1) or 1),
            "credits": float(csum.get("wallet_cr", 0.0) or 0.0),
            "requested": float(orb.get("throttle", 0.0) or 0.0),
            "available": 1.0,
            "delivered": float(sys_snap.get("delivered", orb.get("throttle", 0.0)) or 0.0),
            "delivered_n": float(sys_snap.get("delivered_n", 0.0) or 0.0),
            "main_max_n": float(sys_snap.get("main_max_n", 0.0) or 0.0),
            "main_fuel_kg": float(eng_o.get("main_fuel_kg", sys_snap.get("main_fuel_kg", 0.0)) or 0.0),
            "main_fuel_cap_kg": float(eng_o.get("main_fuel_cap_kg", sys_snap.get("main_fuel_cap_kg", 500.0)) or 500.0),
            "rcs_fuel_kg": float(eng_o.get("rcs_fuel_kg", sys_snap.get("rcs_fuel_kg", 0.0)) or 0.0),
            "rcs_fuel_cap_kg": float(eng_o.get("rcs_fuel_cap_kg", sys_snap.get("rcs_fuel_cap_kg", 100.0)) or 100.0),
            "remaining_dv_mps": float(tel.get("remaining_dv_mps", sys_snap.get("remaining_dv_mps", 0.0)) or 0.0),
            "mass_kg": float(sys_snap.get("mass_kg", 0.0) or 0.0),
            "dry_mass_kg": float(sys_snap.get("dry_mass_kg", 0.0) or 0.0),
            "accel_g": float(tel.get("accel_g", sys_snap.get("accel_g", 0.0)) or 0.0),
            "drive_temp_k": float(eng_o.get("drive_temp_k", sys_snap.get("drive_temp_k", 300.0)) or 300.0),
            "t_warn_k": float(sys_snap.get("t_warn_k", 650.0) or 650.0),
            "t_trip_k": float(sys_snap.get("t_trip_k", 950.0) or 950.0),
            "t_reset_k": float(sys_snap.get("t_reset_k", 500.0) or 500.0),
            "radiator_deployed": bool(eng_o.get("radiator_deployed", sys_snap.get("radiator_deployed", True))),
            "radiator_mode": str(sys_snap.get("radiator_mode", "DEPLOYED" if eng_o.get("radiator_deployed", True) else "RETRACTED")),
            "heatsink_temp_k": float(eng_o.get("heatsink_temp_k", sys_snap.get("heatsink_temp_k", 300.0)) or 300.0),
            "reactor_cap": float(sys_snap.get("reactor_cap", 10.0) or 10.0),
            "reactor_mw": float(sys_snap.get("reactor_mw", 5.0) or 5.0),
            "banks": sys_snap.get("banks") or {},
            "bus_split": sys_snap.get("bus_split") or {},
            "hud_bus_online": bool(sys_snap.get("hud_bus_online", True)),
            "subsystems": sub_snap.get("subsystems", sub_snap) if isinstance(sub_snap, dict) else {},
            "compartments": cmp_snap if isinstance(cmp_snap, dict) else {},
            "tracks": tracks,
            "salvos": salvos,
            "threats": threats,
            "gravity_sources": gravs,
            "pdc_mode": str(cbt.get("pdc_mode", "HOLD")),
            "pdc_blind_arc": bool(cbt.get("pdc_blind_arc", False)),
            "railgun_ammo": int(cbt.get("railgun_ammo", getattr(actor, "railgun_ammo", 0)) or 0),
            "railgun_ammo_cap": int(cbt.get("railgun_ammo_cap", 20) or 20),
            "torpedo_ammo": int(cbt.get("torpedo_ammo", getattr(actor, "torpedo_ammo", 0)) or 0),
            "torpedo_ammo_cap": int(cbt.get("torpedo_ammo_cap", 6) or 6),
            "cm_ammo": int(cbt.get("cm_ammo", getattr(actor, "cm_ammo", 0)) or 0),
            "cm_ammo_cap": int(cbt.get("cm_ammo_cap", 6) or 6),
            "pd_ammo": int(cbt.get("pd_ammo", getattr(actor, "pd_ammo", 0)) or 0),
            "pd_ammo_cap": int(cbt.get("pd_ammo_cap", 400) or 400),
            "target_id": str(cbt.get("selected_target_id") or ""),
            "fire_control": fs if fs else {"state": "IDLE"},
            "cic_pins": list(bv.get("cic_pins") or []),
            "c2_orders": list(bv.get("c2_orders") or []),
            "active_hail": cdeck.get("active_hail"),
            "comms_history": list(cdeck.get("comms_history") or []),
            "black_boxes": list(cdeck.get("black_boxes") or []),
            "reputation": dict(cdeck.get("reputation") or {}),
            "tether_state": str(teth.get("state", "FREE")),
            "tether_target": str(teth.get("target_id", "") or ""),
            "tether_rest_m": float(teth.get("rest_length_m", 0.0) or 0.0),
            "tether_spool": str(teth.get("spool_mode", "HOLD")),
            "tether_tension_n": float(teth.get("tension_n", 0.0) or 0.0),
            "tether_max_n": float(teth.get("max_tension_n", 12000.0) or 12000.0),
            "alerts": list(pu_sn.get("alerts") or []),
            "chat_log": list(pu_sn.get("chat_log") or getattr(actor, "chat_log", []) or []),
            "reasons": list(pu_sn.get("reasons") or []),
            "mission_brief": (pu_sn.get("pilot_summary") or {}).get("next_action", ""),
            "mission_status": (pu_sn.get("pilot_summary") or {}).get("situation", ""),
        }
        return snap

    def _translate_v1_action(self, action_type: str, payload: dict[str, Any], ship_id: str) -> dict[str, Any]:
        act = str(action_type or "").lower()
        p = dict(payload or {})
        p.pop("type", None)
        p["ship_id"] = ship_id
        if act == "dock_latch":
            p["type"] = "dock"
        elif act == "hail_reply":
            p["type"] = "hail_reply"
            if "choice" in p and "choice_id" not in p:
                p["choice_id"] = p.pop("choice")
        else:
            p["type"] = act
        return p

    def _execute_v1_action(
        self,
        principal: Principal,
        ship_id: str,
        action_type: str,
        payload: dict[str, Any],
        scopes: frozenset[str],
    ) -> tuple[int, dict[str, Any]]:
        act = str(action_type or "").lower()
        if act in ("claim", "release", "handoff_offer", "handoff_accept", "handoff_cancel"):
            seat = str(payload.get("seat", "helm")).lower()
            req_scope = f"seat:{seat}"
        else:
            req_scope = ACTION_REQUIRED_SCOPE.get(act, "seat:helm")
        if not _scope_satisfies(scopes, req_scope, action_kind=act, action_payload=payload):
            return 403, {"ok": False, "error": "forbidden_scope", "required_scope": req_scope}

        sess = self._session_id(principal)
        if act == "shipos":
            fn_s = getattr(self.gw.runtime, "_shipos_handler", None)
            if fn_s is None:
                return 503, {"ok": False, "error": "shipos_unavailable"}
            r_s = fn_s(
                ship_id,
                principal_id=principal.account_id,
                session=sess,
                line=str(payload.get("line", "")),
                command_id=str(payload.get("command_id") or "") or None,
            )
            return (200 if r_s.get("ok") else 400), {"ok": bool(r_s.get("ok")), "ack": r_s, "session": sess, **r_s}

        cmd = self._translate_v1_action(act, payload, ship_id)
        cmd["principal_id"] = principal.account_id
        cmd["session"] = sess
        out = self.gw.runtime.dispatch(cmd)
        ok = out.get("status") == "accepted"
        return (200 if ok else 400), {"ok": ok, "ack": out, "session": sess, **out}

    async def handle_http(
        self,
        writer: asyncio.StreamWriter,
        method: str,
        path: str,
        query: dict[str, list[str]],
        headers: dict[str, str],
        body: bytes,
    ) -> bool:
        """Handle `/api/v1/*` routes on `:8770`. Returns `True` if handled."""
        if not path.startswith("/api/v1/"):
            return False

        # Public v1 discovery endpoints
        if method == "GET" and path == "/api/v1/health":
            await self.gw._send_json(writer, 200, {
                "ok": True,
                "gateway": "pu-v1-adapter",
                "universe_id": self.gw.runtime.universe_id,
                "lifecycle": self.gw.runtime.lifecycle,
                "sim_online": True,
            })
            return True

        if method == "GET" and path == "/api/v1/openapi.json":
            from pathlib import Path
            p = Path(__file__).resolve().parents[2] / DOCS_ROOT_NAME / "openapi_v1.json"
            if p.exists():
                await self.gw._send_http(writer, 200, "OK", p.read_bytes())
            else:
                await self.gw._send_json(writer, 200, {"openapi": "3.1.0", "info": {"title": "Spaceship Sim V3 v1 Bridge"}})
            return True

        if method == "GET" and path == "/api/v1/asyncapi.json":
            from pathlib import Path
            p = Path(__file__).resolve().parents[2] / DOCS_ROOT_NAME / "asyncapi_v1.json"
            if p.exists():
                await self.gw._send_http(writer, 200, "OK", p.read_bytes())
            else:
                await self.gw._send_json(writer, 200, {"asyncapi": "3.0.0", "info": {"title": "Spaceship Sim V3 v1 Stream"}})
            return True

        if method == "POST" and path == "/api/v1/pair/claim":
            if self.gw.public_hardening:
                client_ip = self.gw._client_ip(writer, headers)
                ok_auth, retry_s = self.gw._check_rate_limit(self.gw._auth_hits, client_ip, self.gw.auth_rate_limit_per_min)
                if not ok_auth:
                    await self.gw._send_json(
                        writer, 429, {"error": "rate_limited", "retry_after_s": retry_s},
                        extra_headers={"Retry-After": str(retry_s)},
                    )
                    return True
            try:
                data = json.loads(body.decode("utf-8")) if body else {}
            except Exception:
                await self.gw._send_json(writer, 400, {"error": "invalid_json"}, "Bad Request")
                return True
            pin = str(data.get("pin") or "").strip()
            self._purge_expired()
            rec = self._pins.get(pin)
            if rec is None or rec.get("consumed"):
                await self.gw._send_json(writer, 401, {"error": "invalid_or_expired_pin"}, "Unauthorized")
                return True
            rec["consumed"] = True
            tok = f"v1p_{secrets.token_urlsafe(24)}"
            self._paired_tokens[tok] = {
                "account_id": rec["account_id"],
                "label": rec["label"],
                "ships": rec["ships"],
                "scopes": rec["scopes"],
                "expires_at": time.time() + 12 * 3600.0,
            }
            await self.gw._send_json(writer, 200, {
                "ok": True,
                "token": tok,
                "label": rec["label"],
                "ships": sorted(rec["ships"]),
                "scopes": sorted(rec["scopes"]),
            })
            return True

        # Authenticate bearer principal for all remaining /api/v1/* endpoints
        if self.gw.public_hardening:
            client_ip = self.gw._client_ip(writer, headers)
            ok_peek, retry_p = self.gw._check_rate_limit(self.gw._auth_hits, client_ip, self.gw.auth_rate_limit_per_min, record=False)
            if not ok_peek:
                await self.gw._send_json(
                    writer, 429, {"error": "rate_limited", "retry_after_s": retry_p},
                    extra_headers={"Retry-After": str(retry_p)},
                )
                return True
        principal, ship_override, scope_override, label = self._bearer_ctx(headers)
        if principal is None:
            if self.gw.public_hardening:
                client_ip = self.gw._client_ip(writer, headers)
                ok_auth, retry_s = self.gw._check_rate_limit(self.gw._auth_hits, client_ip, self.gw.auth_rate_limit_per_min)
                if not ok_auth:
                    await self.gw._send_json(
                        writer, 429, {"error": "rate_limited", "retry_after_s": retry_s},
                        extra_headers={"Retry-After": str(retry_s)},
                    )
                    return True
            await self.gw._send_json(writer, 401, {"error": "unauthorized"}, "Unauthorized")
            return True

        allowed_ships = self._allowed_ships(principal, ship_override)
        all_scopes = self._scopes_for(principal, None, scope_override)
        sess = self._session_id(principal)

        data: dict[str, Any] = {}
        if body:
            try:
                parsed = json.loads(body.decode("utf-8"))
                if not isinstance(parsed, dict):
                    await self.gw._send_json(writer, 400, {"error": "json_object_required"}, "Bad Request")
                    return True
                data = parsed
            except Exception:
                await self.gw._send_json(writer, 400, {"error": "invalid_json"}, "Bad Request")
                return True

        if method == "GET" and path == "/api/v1/me":
            await self.gw._send_json(writer, 200, {
                "principal_id": principal.account_id,
                "label": label,
                "role": principal.membership_role,
                "scopes": sorted(all_scopes),
                "ships": allowed_ships,
                "sim_sessions": {s: sess for s in allowed_ships},
                "pu_unified_v1": True,
            })
            return True

        if method == "POST" and path == "/api/v1/pair/create":
            if all_scopes <= {"observer"}:
                await self.gw._send_json(writer, 403, {"error": "forbidden_scope"}, "Forbidden")
                return True
            self._purge_expired()
            if len(self._pins) >= MAX_PAIR_PINS:
                await self.gw._send_json(writer, 429, {"error": "too_many_active_pins"})
                return True
            req_ships = [str(s).strip() for s in (data.get("ships") or allowed_ships) if str(s).strip()]
            eff_ships = frozenset(s for s in req_ships if s in allowed_ships)
            if not eff_ships:
                await self.gw._send_json(writer, 403, {"error": "forbidden_ship"}, "Forbidden")
                return True
            req_scopes = [str(s).strip() for s in (data.get("scopes") or ["observer"]) if str(s).strip()]
            eff_scopes = frozenset(s for s in req_scopes if s in all_scopes and s in VALID_SCOPES)
            if not eff_scopes:
                await self.gw._send_json(writer, 403, {"error": "forbidden_scope"}, "Forbidden")
                return True
            pin = f"{secrets.randbelow(900000) + 100000:06d}"
            while pin in self._pins:
                pin = f"{secrets.randbelow(900000) + 100000:06d}"
            exp = time.time() + max(15.0, min(PAIR_PIN_TTL_S, float(data.get("ttl_s", PAIR_PIN_TTL_S))))
            self._pins[pin] = {
                "account_id": principal.account_id,
                "label": str(data.get("label") or f"{label} Tablet")[:64],
                "ships": eff_ships,
                "scopes": eff_scopes,
                "expires_at": exp,
                "consumed": False,
            }
            await self.gw._send_json(writer, 200, {
                "ok": True,
                "pin": pin,
                "label": self._pins[pin]["label"],
                "ships": sorted(eff_ships),
                "scopes": sorted(eff_scopes),
                "expires_in_s": round(exp - time.time(), 1),
            })
            return True

        if method == "GET" and path == "/api/v1/ships":
            ships_out = []
            for sid in allowed_ships:
                snap = self.build_v1_snapshot(principal, sid, ship_override)
                if snap is None:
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
                    "sim_online": True,
                    "alert_condition": snap.get("alert_condition", "GREEN"),
                    "tick": snap.get("tick", 0),
                })
            await self.gw._send_json(writer, 200, {"scenario": "persistent_universe", "ships": ships_out})
            return True

        parts = [p for p in path.split("/") if p]
        if len(parts) >= 4 and parts[:3] == ["api", "v1", "ships"]:
            ship_id = parts[3]
            if ship_id.startswith("npc_") or (ship_override is not None and ship_id not in ship_override):
                await self.gw._send_json(writer, 403, {"error": "forbidden_ship"}, "Forbidden")
                return True
            if not self.gw.auth.can_view_ship(principal.account_id, ship_id):
                await self.gw._send_json(writer, 403, {"error": "forbidden_ship"}, "Forbidden")
                return True
            snap = self.build_v1_snapshot(principal, ship_id, ship_override)
            if snap is None:
                await self.gw._send_json(writer, 404, {"error": "unknown_ship"}, "Not Found")
                return True
            tail = parts[4:]
            ship_scopes = self._scopes_for(principal, ship_id, scope_override)

            if method == "GET" and tail == ["snapshot"]:
                sec_param = query.get("sections", [])
                if sec_param:
                    req_secs = [s.strip() for item in sec_param for s in item.split(",") if s.strip()]
                    out: dict[str, Any] = {"ship_id": ship_id, "tick": snap.get("tick"), "revision": snap.get("revision"), "sections": {}}
                    for sname in req_secs:
                        if sname not in SECTION_KEYS and sname != "full":
                            await self.gw._send_json(writer, 400, {"error": f"unknown_section:{sname}"}, "Bad Request")
                            return True
                        out["sections"][sname] = extract_section(snap, sname)
                    await self.gw._send_json(writer, 200, out)
                    return True
                await self.gw._send_json(writer, 200, snap)
                return True

            if method == "GET" and len(tail) == 2 and tail[0] == "sections":
                sec_name = tail[1]
                if sec_name not in SECTION_KEYS and sec_name != "full":
                    await self.gw._send_json(writer, 404, {"error": f"unknown_section:{sec_name}"}, "Not Found")
                    return True
                await self.gw._send_json(writer, 200, extract_section(snap, sec_name))
                return True

            if method == "GET" and tail == ["crew"]:
                seats = snap.get("seat_owners") or {}
                await self.gw._send_json(writer, 200, {
                    "ship_id": ship_id,
                    "my_session": sess,
                    "sim_online": True,
                    "seat_owners": seats,
                    "handoff_offers": snap.get("handoff_offers") or {},
                    "members": [{"principal_id": principal.account_id, "label": label, "session": sess, "seats": [k for k, v in seats.items() if v == sess]}],
                })
                return True

            if method == "POST" and len(tail) == 3 and tail[0] == "seats" and tail[2] in ("claim", "release"):
                st_code, res = self._execute_v1_action(principal, ship_id, tail[2], {"seat": tail[1]}, ship_scopes)
                await self.gw._send_json(writer, st_code, res)
                return True

            if method == "POST" and len(tail) == 3 and tail[0] == "seats" and tail[2] == "handoff":
                pl = {"seat": tail[1], **data}
                st_code, res = self._execute_v1_action(principal, ship_id, "handoff_offer", pl, ship_scopes)
                await self.gw._send_json(writer, st_code, res)
                return True

            if method == "POST" and len(tail) == 4 and tail[0] == "seats" and tail[2] == "handoff" and tail[3] == "accept":
                st_code, res = self._execute_v1_action(principal, ship_id, "handoff_accept", {"seat": tail[1]}, ship_scopes)
                await self.gw._send_json(writer, st_code, res)
                return True

            if method == "POST" and tail == ["actions"]:
                act_type = str(data.get("type") or "").strip().lower()
                st_code, res = self._execute_v1_action(principal, ship_id, act_type, data, ship_scopes)
                await self.gw._send_json(writer, st_code, res)
                return True

            if method == "POST" and tail == ["shipos"]:
                st_code, res = self._execute_v1_action(principal, ship_id, "shipos", data, ship_scopes)
                await self.gw._send_json(writer, st_code, res)
                return True

        await self.gw._send_json(writer, 404, {"error": "not_found"}, "Not Found")
        return True

    async def handle_ws(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        headers: dict[str, str],
    ) -> None:
        """Handle RFC-6455 `/ws/v1/stream` matching `web_cockpit/js/ship_client.js`."""
        if not self.gw._origin_allowed(headers.get("origin"), headers.get("host")):
            await self.gw._send_json(writer, 403, {"error": "origin_forbidden"}, "Forbidden")
            writer.close()
            return
        client_ip = self.gw._client_ip(writer, headers)
        if self.gw.public_hardening and self.gw._ws_ip_counts.get(client_ip, 0) >= self.gw.max_ws_per_ip:
            await self.gw._send_json(
                writer, 429, {"error": "too_many_ws_connections"},
                extra_headers={"Retry-After": "10"},
            )
            writer.close()
            return
        self.gw._ws_ip_counts[client_ip] = self.gw._ws_ip_counts.get(client_ip, 0) + 1

        import base64
        from .gateway_v2 import WS_MAGIC_GUID

        principal: Principal | None = None
        ship_override: frozenset[str] | None = None
        scope_override: frozenset[str] | None = None
        subs: dict[str, dict[str, Any]] = {}
        fanout_task: asyncio.Task | None = None
        closed = False

        try:
            ws_key = headers.get("sec-websocket-key", "")
            if not ws_key or not ws_key.isascii():
                await self.gw._send_json(writer, 400, {"error": "missing_ws_key" if not ws_key else "invalid_ws_key"}, "Bad Request")
                return
            accept = base64.b64encode(hashlib.sha1((ws_key + WS_MAGIC_GUID).encode("ascii")).digest()).decode("ascii")
            writer.write((
                "HTTP/1.1 101 Switching Protocols\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
            ).encode("ascii"))
            await writer.drain()

            async def _push_telemetry(force_full: bool = False) -> None:
                if principal is None:
                    return
                for sid, sub in list(subs.items()):
                    snap = self.build_v1_snapshot(principal, sid, ship_override)
                    if snap is None:
                        continue
                    for topic in list(sub["topics"]):
                        if topic not in SECTION_KEYS and topic != "full":
                            continue
                        cur = extract_section(snap, topic)
                        prev = sub["last"].get(topic)
                        if force_full or prev is None:
                            writer.write(_ws_encode_text({
                                "type": "telemetry",
                                "mode": "full",
                                "ship_id": sid,
                                "topic": topic,
                                "epoch": snap["epoch"],
                                "tick": snap["tick"],
                                "revision": snap["revision"],
                                "data": cur,
                            }))
                            sub["last"][topic] = copy.deepcopy(cur)
                        else:
                            delta = diff_dict(prev, cur)
                            if delta:
                                writer.write(_ws_encode_text({
                                    "type": "telemetry",
                                    "mode": "delta",
                                    "ship_id": sid,
                                    "topic": topic,
                                    "epoch": snap["epoch"],
                                    "tick": snap["tick"],
                                    "revision": snap["revision"],
                                    "changed": delta,
                                }))
                                sub["last"][topic] = copy.deepcopy(cur)
                await writer.drain()

            async def _fanout() -> None:
                while not closed:
                    await asyncio.sleep(0.25)
                    if subs and principal is not None:
                        try:
                            await _push_telemetry(force_full=False)
                        except (ConnectionError, OSError):
                            break

            while True:
                try:
                    frame = await asyncio.wait_for(_ws_read_frame(reader), timeout=20.0)
                except asyncio.TimeoutError:
                    if principal is None:
                        break
                    writer.write(b"\x89\x00")
                    await writer.drain()
                    continue
                if frame is None:
                    break
                opcode, payload = frame
                if opcode == 0x8:
                    writer.write(_ws_close_frame(1000, ""))
                    await writer.drain()
                    break
                if opcode == 0xA:
                    continue
                if opcode == 0x9:
                    writer.write(b"\x8a\x00")
                    await writer.drain()
                    continue
                if opcode != 0x1:
                    continue
                try:
                    msg = json.loads(payload.decode("utf-8"))
                except Exception:
                    continue
                if not isinstance(msg, dict):
                    continue
                mtype = str(msg.get("type", "")).lower()
                if mtype == "ping":
                    writer.write(_ws_encode_text({"type": "pong", "ts": msg.get("ts")}))
                    await writer.drain()
                    continue
                if mtype == "auth":
                    if self.gw.public_hardening:
                        ok_peek, retry_p = self.gw._check_rate_limit(self.gw._auth_hits, client_ip, self.gw.auth_rate_limit_per_min, record=False)
                        if not ok_peek:
                            writer.write(_ws_encode_text({"type": "auth_error", "reason": "rate_limited", "retry_after_s": retry_p}))
                            writer.write(_ws_close_frame(4429, "rate_limited"))
                            await writer.drain()
                            break
                    pr, so, sco, _lbl = self._authenticate(msg.get("token"))
                    if pr is None:
                        if self.gw.public_hardening:
                            self.gw._check_rate_limit(self.gw._auth_hits, client_ip, self.gw.auth_rate_limit_per_min)
                        writer.write(_ws_encode_text({"type": "auth_error", "reason": "unauthorized"}))
                        writer.write(_ws_close_frame(4401, "unauthorized"))
                        await writer.drain()
                        break
                    principal, ship_override, scope_override = pr, so, sco
                    allowed = self._allowed_ships(principal, ship_override)
                    sess = self._session_id(principal)
                    writer.write(_ws_encode_text({
                        "type": "auth_ok",
                        "principal_id": principal.account_id,
                        "ships": allowed,
                        "sim_sessions": {s: sess for s in allowed},
                        "sim_online": {s: True for s in allowed},
                    }))
                    await writer.drain()
                    if fanout_task is None:
                        fanout_task = asyncio.create_task(_fanout())
                    continue

                if principal is None:
                    writer.write(_ws_encode_text({"type": "auth_error", "reason": "auth_required"}))
                    await writer.drain()
                    continue

                if mtype == "subscribe":
                    sid = str(msg.get("ship_id", ""))
                    if sid in self._allowed_ships(principal, ship_override):
                        topics = [str(t) for t in (msg.get("topics") or DEFAULT_V1_TOPICS) if str(t) in SECTION_KEYS or str(t) == "full"]
                        subs[sid] = {"topics": topics or list(DEFAULT_V1_TOPICS), "last": {}}
                        await _push_telemetry(force_full=True)
                elif mtype == "unsubscribe":
                    subs.pop(str(msg.get("ship_id", "")), None)
                elif mtype == "resync":
                    await _push_telemetry(force_full=True)
                elif mtype == "cmd":
                    sid = str(msg.get("ship_id", ""))
                    cmd_id = str(msg.get("cmd_id", ""))
                    act = str(msg.get("action", "")).lower()
                    pl = msg.get("payload") if isinstance(msg.get("payload"), dict) else {}
                    if sid not in self._allowed_ships(principal, ship_override):
                        writer.write(_ws_encode_text({"type": "cmd_ack", "cmd_id": cmd_id, "ok": False, "error": "forbidden_ship"}))
                    else:
                        sc, res = self._execute_v1_action(principal, sid, act, pl, self._scopes_for(principal, sid, scope_override))
                        writer.write(_ws_encode_text({"type": "cmd_ack", "cmd_id": cmd_id, "http_status": sc, **res}))
                    await writer.drain()
                elif mtype == "shipos":
                    sid = str(msg.get("ship_id", ""))
                    cmd_id = str(msg.get("cmd_id", ""))
                    if sid not in self._allowed_ships(principal, ship_override):
                        writer.write(_ws_encode_text({"type": "cmd_ack", "cmd_id": cmd_id, "ok": False, "error": "forbidden_ship"}))
                    else:
                        sc, res = self._execute_v1_action(principal, sid, "shipos", {"line": str(msg.get("line", ""))}, self._scopes_for(principal, sid, scope_override))
                        writer.write(_ws_encode_text({"type": "cmd_ack", "cmd_id": cmd_id, "http_status": sc, **res}))
                    await writer.drain()
        except (ConnectionError, OSError):
            pass
        finally:
            closed = True
            if fanout_task is not None and not fanout_task.done():
                fanout_task.cancel()
                try:
                    await fanout_task
                except (asyncio.CancelledError, Exception):
                    pass
            rem_ip = self.gw._ws_ip_counts.get(client_ip, 1) - 1
            if rem_ip <= 0:
                self.gw._ws_ip_counts.pop(client_ip, None)
            else:
                self.gw._ws_ip_counts[client_ip] = rem_ip
            try:
                writer.close()
            except Exception:
                pass
