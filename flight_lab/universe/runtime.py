"""Authoritative Persistent Universe runtime boundary, lifecycle FSM & deterministic stepping (PU-01)."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import math
import time
import uuid
from typing import Any, Callable

from ..fleet import DT, ShipActor
from ..motion import ZERO, norm, normalize, rotate, scale
from .clock import NS_PER_SECOND, UniverseClock, boundary_ns_for_tick, default_utc_iso
from .registry import EntityRecord, UniverseRegistry

MANUAL_WATCHDOG_WALL_NS = 250_000_000  # 250 ms real monotonic deadline
MANUAL_WATCHDOG_ACTIVE_TICKS = 15       # 15 active 60 Hz ticks

VALID_UNIVERSE_LIFECYCLES = frozenset({
    "NEW", "INITIALISING", "READY", "RUNNING", "PAUSED",
    "STOPPING", "STOPPED", "RECOVERY_REQUIRED", "PREVIEW", "RECOVERING", "QUARANTINED",
})

FORBIDDEN_PERSISTENT_COMMANDS = {
    "cruise_skip": "SHARED_TIME_REQUIRED",
    "theater_jump": "FORBIDDEN_IN_PERSISTENT_MODE",
    "restart_scenario": "FORBIDDEN_IN_PERSISTENT_MODE",
    "reset": "FORBIDDEN_IN_PERSISTENT_MODE",
    "set_unlimited_rcs": "TRAINING_EXEMPTION_FORBIDDEN",
    "autopilot_legacy": "AUTONOMOUS_PLAN_OR_MANUAL_REQUIRED",
}

PU_ALLOWED_ASSIST_MODES = frozenset({
    "HOLD_ATTITUDE",
    "KILL_VELOCITY",
    "FLIP_RETROGRADE",
    "HARD_FLIP_BURN",
    "ALIGN_TARGET",
    "DOCK_ALIGN",
})


def clear_pu_assist_meta(actor: ShipActor) -> None:
    actor.pu_assist_berth_id = None
    actor.pu_assist_hold_q = None
    actor.pu_assist_countdown_until_ns = None
    actor.pu_assist_fallback_dir = None
    actor.pu_assist_burned_once = False


class UniverseRuntime:
    """Single-writer authoritative Persistent Universe runtime (ADR-078)."""

    def __init__(
        self,
        universe_id: str,
        *,
        name: str = "Sol Private Universe",
        seed: int = 1,
        catalogue_hash: str = "sol-ceres-v1",
        model_version: str = "pu-1.0",
        ephemeris_epoch_utc: str = "2026-01-01T00:00:00Z",
        monotonic_ns_fn: Callable[[], int] = time.monotonic_ns,
        utc_now_fn: Callable[[], str] = default_utc_iso,
        config: dict[str, Any] | None = None,
        epoch: str | None = None,
    ) -> None:
        self.universe_id = str(universe_id)
        self.name = str(name)
        self.seed = int(seed)
        self.catalogue_hash = str(catalogue_hash)
        self.model_version = str(model_version)
        self.epoch = epoch or uuid.uuid4().hex
        self.config = dict(config or {})
        self.monotonic_ns_fn = monotonic_ns_fn
        self.utc_now_fn = utc_now_fn

        self.lifecycle = "NEW"
        self.revision = 0
        self.event_seq = 0
        self.events_log: list[dict[str, Any]] = []
        self.consumed_event_ids: set[str] = set()
        self.scheduled_events: list[dict[str, Any]] = []
        self.grants: dict[str, dict[str, set[str]]] = {}  # ship_id -> account_id -> roles
        self.admins: set[str] = set()
        self.clean_shutdown = False

        # Manual control watchdog tracking per (ship_id) -> {"session", "last_mono_ns", "last_tick"}
        self._manual_watchdogs: dict[str, dict[str, Any]] = {}
        self._pending_commands: list[dict[str, Any]] = []
        self._disconnected_sessions: set[str] = set()
        # Ephemeral live client WS / UI subscriptions per ship_id (NEVER persisted across restart)
        self._online_ship_sessions: dict[str, set[str]] = {}
        # Ephemeral live multi-crew seat handoff offers & sortie readiness (PU-32, ADR-120)
        self.handoff_offers: dict[str, dict[str, dict[str, Any]]] = {}
        self.ready_accounts: set[str] = set()
        self.on_urgent_cut: Callable[[str, str, str], None] | None = None
        self.on_undock: Callable[[str, str, str], dict[str, Any]] | None = None
        self.on_dock: Callable[[str, str | None, str | None, str, str], dict[str, Any]] | None = None
        self.on_seat_claimed: Callable[[str, str, str], None] | None = None
        self.on_seat_released: Callable[[str, str, str], None] | None = None
        self.on_assist_engaged: Callable[[str, str, str | None, str | None, str, str], dict[str, Any]] | None = None
        self.on_select_target: Callable[[str, str | None, str | None, str], dict[str, Any]] | None = None
        self.on_combat_action: Callable[[str, str, dict[str, Any], str, str], dict[str, Any]] | None = None
        self.on_salvage_wreck: Callable[[str, str | None, str, str], dict[str, Any]] | None = None
        self.on_engineering_action: Callable[[str, str, dict[str, Any], str, str], dict[str, Any]] | None = None
        self.on_ops_action: Callable[[str, str, dict[str, Any], str, str], dict[str, Any]] | None = None
        self.on_command_action: Callable[[str, str, dict[str, Any], str, str], dict[str, Any]] | None = None
        self.on_watch_officer: Callable[[str, str, bool, str | None, str, str], dict[str, Any]] | None = None
        self.on_resupply_ship: Callable[[str, str, str, float | None, str, str], dict[str, Any]] | None = None
        self.on_cic_pin: Callable[[str, dict[str, Any], str, str], dict[str, Any]] | None = None
        self.on_c2_order: Callable[[str, dict[str, Any], str, str], dict[str, Any]] | None = None
        self.on_c2_response: Callable[[str, str, str, str, str], dict[str, Any]] | None = None
        self.on_c2_cancel: Callable[[str, str, str, str], dict[str, Any]] | None = None
        self.on_tether_action: Callable[[str, str, dict[str, Any], str, str], dict[str, Any]] | None = None
        self.on_hail_reply: Callable[[str, str | None, str, str, str], dict[str, Any]] | None = None
        self.on_black_box_decode: Callable[[str, str, str, str], dict[str, Any]] | None = None
        self.on_prospect_deposit: Callable[[str, str | None, str, str], dict[str, Any]] | None = None
        self.on_extract_deposit: Callable[[str, str | None, float | None, str, str], dict[str, Any]] | None = None
        self._combat_engine: Any | None = None
        self._mining_engine: Any | None = None

        self.clock = UniverseClock(
            sim_time_ns=0,
            tick_index=0,
            rate_num=1,
            rate_den=1,
            ephemeris_epoch_utc=ephemeris_epoch_utc,
            monotonic_ns_fn=monotonic_ns_fn,
            utc_now_fn=utc_now_fn,
        )
        self.registry = UniverseRegistry(self.seed, epoch=self.epoch)
        self.gravity_sources: list = []
        self.contacts: list = []
        self.countermeasures: list = []
        self.probes: list = []
        self.projectiles: list = []
        self.proj_seq: int = 0
        self.transfer_completed_count: int = 0

    @classmethod
    def create(
        cls,
        universe_id: str,
        *,
        name: str = "Sol Private Universe",
        seed: int = 1,
        catalogue_hash: str = "sol-ceres-v1",
        ephemeris_epoch_utc: str = "2026-01-01T00:00:00Z",
        monotonic_ns_fn: Callable[[], int] = time.monotonic_ns,
        utc_now_fn: Callable[[], str] = default_utc_iso,
        config: dict[str, Any] | None = None,
    ) -> "UniverseRuntime":
        rt = cls(
            universe_id,
            name=name,
            seed=seed,
            catalogue_hash=catalogue_hash,
            ephemeris_epoch_utc=ephemeris_epoch_utc,
            monotonic_ns_fn=monotonic_ns_fn,
            utc_now_fn=utc_now_fn,
            config=config,
        )
        rt.lifecycle = "INITIALISING"
        rt.lifecycle = "READY"
        return rt

    def start(self) -> None:
        if self.lifecycle not in ("READY", "PAUSED"):
            raise RuntimeError(f"cannot_start_from:{self.lifecycle}")
        self.lifecycle = "RUNNING"
        self.clean_shutdown = False
        self.clock.reanchor_now()

    def pause(self, *, principal_id: str = "system", reason: str = "admin_pause") -> dict[str, Any]:
        if self.lifecycle not in ("RUNNING", "READY"):
            raise RuntimeError(f"cannot_pause_from:{self.lifecycle}")
        self.clock.set_rate(0, 1, reason=reason, update_requested=True)
        self.lifecycle = "PAUSED"
        return self._record_event(
            kind="universe_paused",
            priority=0,
            entity_id=None,
            principal_id=principal_id,
            payload={"reason": reason},
        )

    def resume(self, *, rate_num: int = 1, rate_den: int = 1, principal_id: str = "system", reason: str = "admin_resume") -> dict[str, Any]:
        if self.lifecycle not in ("PAUSED", "READY"):
            raise RuntimeError(f"cannot_resume_from:{self.lifecycle}")
        rn, rd = self.clock._validate_rate(rate_num, rate_den)
        if rn <= 0:
            raise ValueError("resume_requires_positive_rate")
        if rn > rd and self._has_manual_control_or_hazard():
            raise ValueError("unsafe_rate_manual_or_hazard_active")
        self.clock.set_rate(rn, rd, reason=reason, update_requested=True)
        self.lifecycle = "RUNNING"
        return self._record_event(
            kind="universe_resumed",
            priority=0,
            entity_id=None,
            principal_id=principal_id,
            payload={"rate": f"{rn}/{rd}", "reason": reason},
        )

    def shutdown(self) -> dict[str, Any]:
        self.lifecycle = "STOPPING"
        # Cut all active human manual demands cleanly on shutdown
        for rec in self.registry.active_ships():
            if isinstance(rec.actor, ShipActor):
                rec.actor.pilot.clear_demand()
                rec.actor.pilot.armed = False
                rec.actor.assist.abort("shutdown")
        self._manual_watchdogs.clear()
        self.clean_shutdown = True
        self.lifecycle = "STOPPED"
        self.clock.last_wall_utc = str(self.utc_now_fn())
        return self.export_snapshot_bundle()

    def grant_admin(self, account_id: str) -> None:
        self.admins.add(str(account_id))

    def grant_ship_role(self, ship_id: str, account_id: str, role: str) -> None:
        self.grants.setdefault(str(ship_id), {}).setdefault(str(account_id), set()).add(str(role).upper())

    def revoke_ship_role(self, ship_id: str, account_id: str, role: str | None = None) -> None:
        by_acc = self.grants.get(str(ship_id))
        if not by_acc or str(account_id) not in by_acc:
            return
        if role is None:
            by_acc.pop(str(account_id), None)
        else:
            by_acc[str(account_id)].discard(str(role).upper())
            if not by_acc[str(account_id)]:
                by_acc.pop(str(account_id), None)

    def has_ship_access(self, principal_id: str | None, ship_id: str) -> bool:
        if not principal_id:
            return False
        rec = self.registry.get(ship_id)
        if rec is None or rec.kind != "SHIP":
            return False
        if rec.owner_account_id == principal_id:
            return True
        roles = self.grants.get(ship_id, {}).get(principal_id)
        return bool(roles)

    def spawn_ship(self, ship_id: str, hull_id: str, **kwargs) -> EntityRecord:
        rec = self.registry.spawn_ship(ship_id, hull_id, created_ns=self.clock.sim_time_ns, **kwargs)
        self.revision += 1
        self._record_event(
            kind="entity_spawned",
            priority=20,
            entity_id=ship_id,
            payload={"kind": "SHIP", "hull_id": hull_id, "owner_account_id": rec.owner_account_id},
        )
        return rec

    def spawn_entity(self, entity_id: str, kind: str, **kwargs) -> EntityRecord:
        rec = self.registry.spawn_entity(entity_id, kind, created_ns=self.clock.sim_time_ns, **kwargs)
        self.revision += 1
        self._record_event(
            kind="entity_spawned",
            priority=20,
            entity_id=entity_id,
            payload={"kind": rec.kind},
        )
        return rec

    def destroy_entity(self, entity_id: str, *, reason: str = "destroyed", spawn_wreck: bool = True) -> tuple[EntityRecord, EntityRecord | None]:
        rec, wreck = self.registry.destroy_entity(
            entity_id,
            destroyed_ns=self.clock.sim_time_ns,
            reason=reason,
            spawn_wreck=spawn_wreck,
        )
        self._manual_watchdogs.pop(entity_id, None)
        self.revision += 1
        self._record_event(
            kind="entity_destroyed",
            priority=10,
            entity_id=entity_id,
            payload={"reason": reason, "wreck_id": wreck.entity_id if wreck else None},
        )
        return rec, wreck

    def schedule_event(self, event_id: str, due_ns: int, kind: str, *, priority: int = 30, entity_id: str | None = None, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        if event_id in self.consumed_event_ids:
            raise ValueError(f"event_already_consumed:{event_id}")
        item = {
            "event_id": str(event_id),
            "due_ns": int(due_ns),
            "priority": int(priority),
            "entity_id": entity_id,
            "kind": str(kind),
            "status": "PENDING",
            "payload": deepcopy(payload or {}),
        }
        self.scheduled_events.append(item)
        return item

    def _has_manual_control_or_hazard(self) -> bool:
        for rec in self.registry.active_ships():
            if not isinstance(rec.actor, ShipActor):
                continue
            if rec.actor.pilot.owner is not None and (
                rec.actor.pilot.armed
                or rec.actor.assist.mode != "MANUAL"
                or rec.actor.pilot.throttle > 0.0
                or any(rec.actor.pilot.translation)
                or any(rec.actor.pilot.rate)
            ):
                return True
            if rec.actor.salvos:
                return True
        ce = getattr(self, "_combat_engine", None)
        if ce is not None and ce.has_active_combat_work(int(self.clock.sim_time_ns)):
            return True
        return False

    def set_shared_rate(self, rate_num: int, rate_den: int = 1, *, principal_id: str, reason: str = "admin_rate") -> dict[str, Any]:
        if principal_id not in self.admins:
            return {"status": "denied", "reason": "admin_required"}
        try:
            rn, rd = self.clock._validate_rate(rate_num, rate_den)
        except ValueError as exc:
            return {"status": "denied", "reason": str(exc)}
        if rn > rd and self._has_manual_control_or_hazard():
            return {"status": "denied", "reason": "unsafe_rate_manual_or_hazard_active"}
        entry = self.clock.set_rate(rn, rd, reason=reason, update_requested=True)
        if rn == 0 and self.lifecycle == "RUNNING":
            self.lifecycle = "PAUSED"
        elif rn > 0 and self.lifecycle == "PAUSED":
            self.lifecycle = "RUNNING"
        self.revision += 1
        ev = self._record_event(
            kind="clock_rate_changed",
            priority=0,
            entity_id=None,
            principal_id=principal_id,
            payload=entry,
        )
        return {"status": "accepted", "reason": "rate_updated", "rate": entry, "event_seq": ev["event_seq"]}

    def set_ship_session_online(self, ship_id: str, session_id: str, online: bool) -> None:
        sid = str(ship_id)
        sess = str(session_id)
        if online:
            self._online_ship_sessions.setdefault(sid, set()).add(sess)
        else:
            s = self._online_ship_sessions.get(sid)
            if s is not None:
                s.discard(sess)
                if not s:
                    self._online_ship_sessions.pop(sid, None)

    def build_squadron_state(
        self,
        account_id: str,
        auth: Any,
        *,
        scheduler: Any | None = None,
        combat: Any | None = None,
    ) -> dict[str, Any]:
        """Pure read-only, A21 FoW-safe multi-ship squadron roster, seat status & handoff offers (PU-32)."""
        acct = str(account_id or "")
        ships_out: list[dict[str, Any]] = []
        shared_accounts: set[str] = {acct} if acct else set()
        sched_nodes = getattr(scheduler, "nodes", {}) if scheduler is not None else {}
        wo_map = getattr(combat, "watch_officers", {}) if combat is not None else {}

        for rec in sorted(self.registry.records(kind="SHIP"), key=lambda r: r.entity_id):
            if rec.lifecycle == "DESTROYED" or bool(getattr(rec, "is_npc", False)):
                continue
            if not auth.can_view_ship(acct, rec.entity_id):
                continue
            actor = rec.actor
            if not isinstance(actor, ShipActor):
                continue
            sid = rec.entity_id
            if rec.owner_account_id:
                shared_accounts.add(str(rec.owner_account_id))
            for g_acc in self.grants.get(sid, {}).keys():
                shared_accounts.add(str(g_acc))
            node = sched_nodes.get(sid)
            fid = str(getattr(node, "fidelity", "ACTIVE")) if node is not None else "ACTIVE"
            dock_st = getattr(node, "docked_station_id", None) if node is not None else None
            wo_ship = wo_map.get(sid, {}) if isinstance(wo_map, dict) else {}
            enabled_seats = ["helm", "engineering", "ops", "command"]
            seats_status: dict[str, str] = {}
            seat_owners: dict[str, str | None] = {}
            doctrines: dict[str, str] = {}
            for st in enabled_seats:
                owner = actor.pilot.seats.get(st)
                seat_owners[st] = str(owner) if owner is not None else None
                wo_entry = wo_ship.get(st) if isinstance(wo_ship, dict) else None
                if owner is not None:
                    seats_status[st] = "HUMAN"
                elif isinstance(wo_entry, dict) and bool(wo_entry.get("enabled", False)):
                    seats_status[st] = "AI"
                else:
                    seats_status[st] = "OPEN"
                if isinstance(wo_entry, dict):
                    doctrines[st] = str(wo_entry.get("doctrine", "CONSERVATIVE")).upper()
                else:
                    doctrines[st] = "CONSERVATIVE"
            offers = {
                str(sk): dict(ov)
                for sk, ov in (self.handoff_offers.get(sid) or {}).items()
            }
            hull_id_str = str(rec.manifest.get("hull_id") or getattr(actor, "hull_id", "") or getattr(node, "hull_id", "") or "")
            ships_out.append({
                "ship_id": sid,
                "hull_id": hull_id_str,
                "faction": str(rec.faction or "belt"),
                "fidelity": fid,
                "docked_station_id": dock_st,
                "enabled_seats": enabled_seats,
                "seats": seats_status,
                "seat_owners": seat_owners,
                "doctrines": doctrines,
                "handoff_offers": offers,
                "online_crew": len(self._online_ship_sessions.get(sid, set())),
            })

        visible_ready = sorted(a for a in self.ready_accounts if a in shared_accounts)
        return {
            "ok": True,
            "ships": ships_out,
            "ready_accounts": visible_ready,
            "ready_count": len(visible_ready),
            "you_ready": acct in self.ready_accounts,
        }

    def is_ship_online(self, ship_id: str) -> bool:
        sid = str(ship_id)
        rec = self.registry.get(sid)
        if rec is not None and isinstance(rec.actor, ShipActor):
            if any(owner is not None for owner in rec.actor.pilot.seats.values()):
                return True
        return bool(self._online_ship_sessions.get(sid))

    def notify_disconnect(self, session: str) -> None:
        sess = str(session)
        self._disconnected_sessions.add(sess)
        for sid in list(self._online_ship_sessions.keys()):
            self.set_ship_session_online(sid, sess, False)

    def dispatch(self, command: dict[str, Any]) -> dict[str, Any]:
        """Authoritative command intake; urgent cuts execute immediately even when paused."""
        kind = str(command.get("type", "")).lower()
        if kind in FORBIDDEN_PERSISTENT_COMMANDS:
            return {"status": "denied", "reason": FORBIDDEN_PERSISTENT_COMMANDS[kind]}

        principal_id = command.get("principal_id")
        ship_id = command.get("ship_id")
        session = str(command.get("session") or principal_id or "")

        if kind == "set_rate":
            return self.set_shared_rate(
                int(command.get("rate_num", 1)),
                int(command.get("rate_den", 1)),
                principal_id=str(principal_id or ""),
                reason=str(command.get("reason", "admin_rate")),
            )

        if not ship_id or not self.has_ship_access(principal_id, str(ship_id)):
            return {"status": "denied", "reason": "not_visible_or_unauthorized"}

        rec = self.registry.get(str(ship_id))
        if rec is None or rec.lifecycle != "ACTIVE" or not isinstance(rec.actor, ShipActor):
            return {"status": "denied", "reason": "ship_not_active"}

        # Reject training exemptions anywhere in payload
        if command.get("unlimited_rcs"):
            return {"status": "denied", "reason": "TRAINING_EXEMPTION_FORBIDDEN"}

        # Urgent cut is ALWAYS honored immediately, even while PAUSED or under backlog!
        if kind == "cut":
            return self._apply_urgent_cut(rec, session=session, principal_id=str(principal_id), reason="manual_cut")

        if self.lifecycle not in ("READY", "RUNNING", "PAUSED"):
            return {"status": "denied", "reason": f"universe_unavailable:{self.lifecycle}"}

        # Manual flight input / arming / proximity docking / local bridge assist forces shared-clock return to 1x if >1x!
        if kind in ("input", "arm", "claim", "undock", "dock", "assist") and self.clock.rate_num > self.clock.rate_den:
            self.clock.set_rate(1, 1, reason="auto_downgrade_manual_control", update_requested=False)
            self._record_event(
                kind="clock_auto_downgraded",
                priority=0,
                entity_id=rec.entity_id,
                principal_id=str(principal_id),
                payload={"to_rate": "1/1", "reason": "manual_control"},
            )

        # Apply immediately at current boundary via StationManager semantics
        return self._apply_ship_command(rec, command, session=session, principal_id=str(principal_id))

    def _apply_urgent_cut(self, rec: EntityRecord, *, session: str, principal_id: str, reason: str) -> dict[str, Any]:
        actor: ShipActor = rec.actor
        actor.pilot.latch(self.clock.tick_index, reason)
        actor.delivered = 0.0
        actor.assist.abort(reason)
        clear_pu_assist_meta(actor)
        self._manual_watchdogs.pop(rec.entity_id, None)
        if self.on_urgent_cut is not None:
            self.on_urgent_cut(rec.entity_id, principal_id, reason)
        rec.revision += 1
        self.revision += 1
        ev = self._record_event(
            kind="urgent_cut",
            priority=0,
            entity_id=rec.entity_id,
            principal_id=principal_id,
            payload={"session": session, "reason": reason},
        )
        return {"status": "accepted", "reason": "cut_latched", "revision": rec.revision, "event_seq": ev["event_seq"]}

    def _apply_ship_command(self, rec: EntityRecord, command: dict[str, Any], *, session: str, principal_id: str) -> dict[str, Any]:
        actor: ShipActor = rec.actor
        kind = str(command.get("type", "")).lower()
        now_m = int(self.monotonic_ns_fn())
        tick = int(self.clock.tick_index)

        if kind == "claim":
            seat = str(command.get("seat", "helm")).lower()
            if seat not in actor.pilot.seats:
                return {"status": "denied", "reason": f"invalid_seat:{seat}"}
            cur = actor.pilot.seats.get(seat)
            if cur is not None and cur != session:
                return {"status": "denied", "reason": "occupied"}
            actor.pilot.seats[seat] = session
            if seat == "helm":
                actor.pilot.latch(tick, "claimed")
                self._manual_watchdogs[rec.entity_id] = {
                    "session": session, "last_mono_ns": now_m, "last_tick": tick,
                }
            if self.on_seat_claimed is not None:
                self.on_seat_claimed(rec.entity_id, seat, str(principal_id))
            rec.revision += 1
            self.revision += 1
            ev = self._record_event(kind="seat_claimed", priority=20, entity_id=rec.entity_id, principal_id=principal_id, payload={"seat": seat, "session": session})
            return {"status": "accepted", "reason": "claimed", "seat": seat, "revision": rec.revision, "event_seq": ev["event_seq"]}

        if kind == "release":
            seat = str(command.get("seat", "helm")).lower()
            if actor.pilot.seats.get(seat) != session:
                return {"status": "denied", "reason": "wrong_seat"}
            actor.pilot.seats[seat] = None
            offers_s = self.handoff_offers.get(rec.entity_id)
            if isinstance(offers_s, dict) and seat in offers_s:
                offers_s.pop(seat, None)
                if not offers_s:
                    self.handoff_offers.pop(rec.entity_id, None)
            if seat == "helm":
                actor.pilot.latch(tick, "unowned")
                actor.assist.abort("seat_released")
                clear_pu_assist_meta(actor)
                self._manual_watchdogs.pop(rec.entity_id, None)
            if self.on_seat_released is not None:
                self.on_seat_released(rec.entity_id, seat, str(principal_id))
            rec.revision += 1
            self.revision += 1
            ev = self._record_event(kind="seat_released", priority=20, entity_id=rec.entity_id, principal_id=principal_id, payload={"seat": seat, "session": session})
            return {"status": "accepted", "reason": "released", "seat": seat, "revision": rec.revision, "event_seq": ev["event_seq"]}

        if kind == "undock":
            if actor.pilot.seats.get("helm") is not None and actor.pilot.seats.get("helm") != session:
                return {"status": "denied", "reason": "occupied"}
            if self.on_undock is None:
                return {"status": "denied", "reason": "undock_unavailable"}
            res = self.on_undock(rec.entity_id, str(principal_id), session)
            if not res.get("ok"):
                return {"status": "denied", "reason": str(res.get("reason", "undock_rejected"))}
            rec.revision += 1
            self.revision += 1
            ev = self._record_event(kind="ship_undocked", priority=20, entity_id=rec.entity_id, principal_id=principal_id, payload=res)
            return {"status": "accepted", "reason": "undocked", "revision": rec.revision, "event_seq": ev["event_seq"], **res}

        if kind == "dock":
            if actor.pilot.seats.get("helm") is not None and actor.pilot.seats.get("helm") != session:
                return {"status": "denied", "reason": "occupied"}
            if self.on_dock is None:
                return {"status": "denied", "reason": "dock_unavailable"}
            st_req = command.get("station_id")
            b_req = command.get("berth_id")
            res = self.on_dock(
                rec.entity_id,
                str(st_req) if st_req else None,
                str(b_req) if b_req else None,
                str(principal_id),
                session,
            )
            if not res.get("ok"):
                denied = {"status": "denied", "reason": str(res.get("reason", "dock_rejected"))}
                for k in ("distance_m", "rel_speed_mps", "axial_m", "lateral_m", "max_lateral_m", "angle_deg", "roll_deg", "attitude_err_deg", "station_id", "berth_id"):
                    if k in res:
                        denied[k] = res[k]
                return denied
            actor.pilot.latch(tick, "docked_latched")
            actor.assist.abort("docked_latched")
            clear_pu_assist_meta(actor)
            actor.delivered = 0.0
            actor.rcs_force = ZERO
            self._manual_watchdogs.pop(rec.entity_id, None)
            rec.revision += 1
            self.revision += 1
            ev = self._record_event(kind="ship_docked", priority=20, entity_id=rec.entity_id, principal_id=principal_id, payload=res)
            return {"status": "accepted", "reason": "docked_latched", "revision": rec.revision, "event_seq": ev["event_seq"], **res}

        if kind == "arm":
            if actor.pilot.seats.get("helm") != session:
                return {"status": "denied", "reason": "wrong_seat"}
            raw_tr_val = command.get("translation", command.get("rcs", [0.0, 0.0, 0.0]))
            try:
                thr = float(command.get("throttle", 0.0))
                tr = tuple(float(x) for x in raw_tr_val)
                rt = tuple(float(x) for x in command.get("rate", [0.0, 0.0, 0.0]))
            except (TypeError, ValueError):
                return {"status": "denied", "reason": "invalid_control_vector"}
            if len(tr) != 3 or len(rt) != 3 or not math.isfinite(thr) or not all(math.isfinite(x) for x in tr) or not all(math.isfinite(x) for x in rt):
                return {"status": "denied", "reason": "non_finite_control_vector"}
            if abs(thr) > 1e-6 or any(abs(x) > 1e-6 for x in tr) or any(abs(x) > 1e-6 for x in rt):
                return {"status": "denied", "reason": "not_neutral"}
            if self.clock.rate_num > self.clock.rate_den:
                self.clock.set_rate(1, 1, reason="auto_downgrade_manual_arm", update_requested=False)
            actor.pilot.armed = True
            actor.pilot.throttle = 0.0
            actor.pilot.translation = ZERO
            actor.pilot.rate = ZERO
            self._manual_watchdogs[rec.entity_id] = {
                "session": session, "last_mono_ns": now_m, "last_tick": tick,
            }
            rec.revision += 1
            self.revision += 1
            ev = self._record_event(kind="helm_armed", priority=20, entity_id=rec.entity_id, principal_id=principal_id, payload={"session": session})
            return {"status": "accepted", "reason": "armed", "revision": rec.revision, "event_seq": ev["event_seq"]}

        if kind == "input":
            if actor.pilot.seats.get("helm") != session:
                return {"status": "denied", "reason": "wrong_seat"}
            if not actor.pilot.armed:
                return {"status": "denied", "reason": "not_armed"}
            raw_tr_val = command.get("translation", command.get("rcs", [0.0, 0.0, 0.0]))
            try:
                raw_thr = float(command.get("throttle", 0.0))
                raw_tr = [float(x) for x in raw_tr_val]
                raw_rt = [float(x) for x in command.get("rate", [0.0, 0.0, 0.0])]
            except (TypeError, ValueError):
                return {"status": "denied", "reason": "invalid_control_vector"}
            if len(raw_tr) != 3 or len(raw_rt) != 3 or not math.isfinite(raw_thr) or not all(math.isfinite(x) for x in raw_tr) or not all(math.isfinite(x) for x in raw_rt):
                return {"status": "denied", "reason": "non_finite_control_vector"}
            thr = max(0.0, min(1.0, raw_thr))
            tr = tuple(max(-1.0, min(1.0, x)) for x in raw_tr)
            rt = tuple(max(-1.0, min(1.0, x)) for x in raw_rt)
            non_zero = abs(thr) > 1e-6 or any(abs(x) > 1e-6 for x in tr) or any(abs(x) > 1e-6 for x in rt)
            if non_zero and actor.assist.mode != "MANUAL":
                prev_mode = actor.assist.mode
                actor.assist.abort("manual_takeover")
                clear_pu_assist_meta(actor)
                self._record_event(
                    kind="assist_aborted",
                    priority=10,
                    entity_id=rec.entity_id,
                    principal_id=principal_id,
                    payload={"from_mode": prev_mode, "reason": "manual_takeover"},
                )
            actor.pilot.throttle = thr
            actor.pilot.translation = tr
            actor.pilot.rate = rt
            self._manual_watchdogs[rec.entity_id] = {
                "session": session, "last_mono_ns": now_m, "last_tick": tick,
            }
            rec.revision += 1
            self.revision += 1
            return {"status": "accepted", "reason": "input_applied", "revision": rec.revision}

        if kind == "assist":
            if actor.pilot.seats.get("helm") != session:
                return {"status": "denied", "reason": "wrong_seat"}
            mode_u = str(command.get("mode", "")).strip().upper()
            if mode_u not in PU_ALLOWED_ASSIST_MODES:
                if not mode_u or mode_u in ("GOTO_TARGET", "ORBIT_HOLD", "PLOT_COURSE", "SET_HEADING", "ALIGN_PROGRADE"):
                    return {"status": "denied", "reason": "AUTONOMOUS_PLAN_OR_MANUAL_REQUIRED"}
                return {"status": "denied", "reason": f"unsupported_assist_mode:{mode_u}"}
            raw_tid = command.get("target_id")
            target_id = str(raw_tid).strip() if raw_tid else getattr(actor, "pu_selected_target_id", None)
            raw_bid = command.get("berth_id")
            berth_id = str(raw_bid).strip() if raw_bid else getattr(actor, "pu_selected_berth_id", None)
            raw_cd = command.get("countdown_s")
            countdown_s = 0.0
            if raw_cd is not None:
                if isinstance(raw_cd, bool):
                    return {"status": "denied", "reason": "invalid_countdown"}
                try:
                    countdown_s = float(raw_cd)
                except (TypeError, ValueError):
                    return {"status": "denied", "reason": "invalid_countdown"}
                if not math.isfinite(countdown_s) or countdown_s < 0.0 or countdown_s > 30.0:
                    return {"status": "denied", "reason": "invalid_countdown"}
            if self.on_assist_engaged is not None:
                res = self.on_assist_engaged(rec.entity_id, mode_u, target_id, berth_id, str(principal_id), session)
                if not res.get("ok"):
                    return {"status": "denied", "reason": str(res.get("reason", "assist_rejected"))}
                target_id = res.get("target_id", target_id)
                berth_id = res.get("berth_id", berth_id)
            actor.pilot.throttle = 0.0
            actor.pilot.translation = ZERO
            actor.pilot.rate = ZERO
            cur_fwd = normalize(rotate(actor.motion.q, (1.0, 0.0, 0.0)), fallback=(1.0, 0.0, 0.0))
            early_mark = (
                mode_u == "HARD_FLIP_BURN"
                and actor.assist.mode == "HARD_FLIP_BURN"
                and actor.assist.phase == "BRACE"
                and countdown_s <= 0.0
            )
            actor.assist.engage(mode_u, target_id=target_id, countdown_s=countdown_s, current_fwd_world=cur_fwd)
            actor.pu_assist_berth_id = berth_id
            actor.pu_assist_hold_q = tuple(actor.motion.q)
            if mode_u == "HARD_FLIP_BURN":
                if early_mark or countdown_s <= 0.0:
                    actor.pu_assist_countdown_until_ns = None
                else:
                    actor.pu_assist_countdown_until_ns = int(self.clock.sim_time_ns) + int(round(countdown_s * NS_PER_SECOND))
                if not early_mark:
                    actor.pu_assist_fallback_dir = scale(cur_fwd, -1.0)
                    actor.pu_assist_burned_once = False
            else:
                actor.pu_assist_countdown_until_ns = None
                actor.pu_assist_fallback_dir = None
                actor.pu_assist_burned_once = False
            self._manual_watchdogs[rec.entity_id] = {
                "session": session, "last_mono_ns": now_m, "last_tick": tick,
            }
            rec.revision += 1
            self.revision += 1
            ev_payload = {"mode": mode_u, "target_id": target_id, "berth_id": berth_id, "session": session}
            if mode_u == "HARD_FLIP_BURN" and countdown_s > 0.0:
                ev_payload["countdown_s"] = round(countdown_s, 2)
            ev = self._record_event(
                kind="assist_engaged",
                priority=20,
                entity_id=rec.entity_id,
                principal_id=principal_id,
                payload=ev_payload,
            )
            res_out = {
                "status": "accepted",
                "reason": "assist_engaged",
                "mode": mode_u,
                "target_id": target_id,
                "berth_id": berth_id,
                "revision": rec.revision,
                "event_seq": ev["event_seq"],
            }
            if mode_u == "HARD_FLIP_BURN" and countdown_s > 0.0:
                res_out["countdown_s"] = round(countdown_s, 2)
            return res_out

        if kind == "abort_assist":
            if actor.pilot.seats.get("helm") != session:
                return {"status": "denied", "reason": "wrong_seat"}
            prev_mode = actor.assist.mode
            actor.assist.abort("pilot_abort")
            clear_pu_assist_meta(actor)
            actor.requested = 0.0
            actor.delivered = 0.0
            actor.rcs_force = ZERO
            rec.revision += 1
            self.revision += 1
            ev = self._record_event(
                kind="assist_aborted",
                priority=20,
                entity_id=rec.entity_id,
                principal_id=principal_id,
                payload={"from_mode": prev_mode, "reason": "pilot_abort", "session": session},
            )
            return {
                "status": "accepted",
                "reason": "assist_aborted",
                "previous_mode": prev_mode,
                "revision": rec.revision,
                "event_seq": ev["event_seq"],
            }

        if kind == "select_target":
            raw_tid = command.get("target_id")
            target_id = str(raw_tid).strip() if raw_tid else None
            raw_bid = command.get("berth_id")
            berth_id = str(raw_bid).strip() if raw_bid else None
            if self.on_select_target is not None:
                res = self.on_select_target(rec.entity_id, target_id, berth_id, str(principal_id))
                if not res.get("ok"):
                    return {"status": "denied", "reason": str(res.get("reason", "not_visible"))}
                target_id = res.get("target_id", target_id)
                berth_id = res.get("berth_id", berth_id)
            actor.pu_selected_target_id = target_id
            actor.pu_selected_berth_id = berth_id
            rec.revision += 1
            self.revision += 1
            ev = self._record_event(
                kind="target_selected",
                priority=25,
                entity_id=rec.entity_id,
                principal_id=principal_id,
                payload={"target_id": target_id, "berth_id": berth_id},
            )
            return {
                "status": "accepted",
                "reason": "target_selected",
                "target_id": target_id,
                "berth_id": berth_id,
                "revision": rec.revision,
                "event_seq": ev["event_seq"],
            }

        if kind in (
            "fire",
            "launch_torpedo",
            "launch_ordnance",
            "launch_countermeasure",
            "set_pdc_mode",
            "sensor_ping",
        ):
            if self.on_combat_action is None:
                return {"status": "denied", "reason": "combat_engine_unavailable"}
            res = self.on_combat_action(rec.entity_id, kind, command, str(principal_id), str(session))
            if not res.get("ok"):
                extra = {k: v for k, v in res.items() if k not in ("ok", "reason")}
                return {"status": "denied", "reason": str(res.get("reason", "combat_action_denied")), **extra}
            rec.revision += 1
            self.revision += 1
            out = {k: v for k, v in res.items() if k != "ok"}
            out.update({"status": "accepted", "reason": f"{kind}_ok", "revision": rec.revision})
            return out

        if kind == "salvage_wreck":
            if self.on_salvage_wreck is None:
                return {"status": "denied", "reason": "salvage_unavailable"}
            raw_wid = command.get("wreck_id")
            wreck_id = str(raw_wid).strip() if raw_wid else None
            res = self.on_salvage_wreck(rec.entity_id, wreck_id, str(principal_id), str(session))
            if not res.get("ok"):
                extra = {k: v for k, v in res.items() if k not in ("ok", "reason")}
                return {"status": "denied", "reason": str(res.get("reason", "salvage_denied")), **extra}
            rec.revision += 1
            self.revision += 1
            out = {k: v for k, v in res.items() if k != "ok"}
            out.update({"status": "accepted", "reason": "salvage_recovered", "revision": rec.revision})
            return out

        if kind == "engineering":
            if self.on_engineering_action is None:
                return {"status": "denied", "reason": "engineering_unavailable"}
            action_name = str(command.get("action", "")).strip().lower()
            params = command.get("params") if isinstance(command.get("params"), dict) else {}
            res = self.on_engineering_action(rec.entity_id, action_name, params, str(principal_id), str(session))
            if not res.get("ok"):
                extra = {k: v for k, v in res.items() if k not in ("ok", "reason")}
                return {"status": "denied", "reason": str(res.get("reason", "engineering_denied")), **extra}
            rec.revision += 1
            self.revision += 1
            out = {k: v for k, v in res.items() if k != "ok"}
            out.update({"status": "accepted", "reason": str(res.get("reason", f"engineering_{action_name}_ok")), "revision": rec.revision})
            return out

        if kind == "ops":
            if self.on_ops_action is None:
                return {"status": "denied", "reason": "ops_unavailable"}
            action_name = str(command.get("action", "")).strip().lower()
            params = command.get("params") if isinstance(command.get("params"), dict) else {}
            res = self.on_ops_action(rec.entity_id, action_name, params, str(principal_id), str(session))
            if not res.get("ok"):
                extra = {k: v for k, v in res.items() if k not in ("ok", "reason")}
                return {"status": "denied", "reason": str(res.get("reason", "ops_denied")), **extra}
            rec.revision += 1
            self.revision += 1
            out = {k: v for k, v in res.items() if k != "ok"}
            out.update({"status": "accepted", "reason": str(res.get("reason", f"ops_{action_name}_ok")), "revision": rec.revision})
            return out

        if kind == "command":
            if self.on_command_action is None:
                return {"status": "denied", "reason": "command_unavailable"}
            action_name = str(command.get("action", "")).strip().lower()
            params = command.get("params") if isinstance(command.get("params"), dict) else {}
            res = self.on_command_action(rec.entity_id, action_name, params, str(principal_id), str(session))
            if not res.get("ok"):
                extra = {k: v for k, v in res.items() if k not in ("ok", "reason")}
                return {"status": "denied", "reason": str(res.get("reason", "command_denied")), **extra}
            rec.revision += 1
            self.revision += 1
            out = {k: v for k, v in res.items() if k != "ok"}
            out.update({"status": "accepted", "reason": str(res.get("reason", f"command_{action_name}_ok")), "revision": rec.revision})
            return out

        if kind == "watch_officer":
            if self.on_watch_officer is None:
                return {"status": "denied", "reason": "watch_officer_unavailable"}
            seat_w = str(command.get("seat", "")).strip().lower()
            en_w = bool(command.get("enabled", False))
            doc_w = command.get("doctrine")
            res = self.on_watch_officer(rec.entity_id, seat_w, en_w, str(doc_w) if doc_w is not None else None, str(principal_id), str(session))
            if not res.get("ok"):
                extra = {k: v for k, v in res.items() if k not in ("ok", "reason")}
                return {"status": "denied", "reason": str(res.get("reason", "watch_officer_denied")), **extra}
            rec.revision += 1
            self.revision += 1
            out = {k: v for k, v in res.items() if k != "ok"}
            out.update({"status": "accepted", "reason": str(res.get("reason", "watch_officer_updated")), "revision": rec.revision})
            return out

        if kind == "resupply_ship":
            if self.on_resupply_ship is None:
                return {"status": "denied", "reason": "resupply_unavailable"}
            tgt_sid = str(command.get("target_ship_id") or command.get("target_ship") or "").strip()
            res_name = str(command.get("resource", "")).strip()
            amt_raw = command.get("amount")
            res = self.on_resupply_ship(rec.entity_id, tgt_sid, res_name, amt_raw, str(principal_id), str(session))
            if not res.get("ok"):
                extra = {k: v for k, v in res.items() if k not in ("ok", "reason")}
                return {"status": "denied", "reason": str(res.get("reason", "resupply_denied")), **extra}
            rec.revision += 1
            self.revision += 1
            out = {k: v for k, v in res.items() if k != "ok"}
            out.update({"status": "accepted", "reason": str(res.get("reason", "umbilical_transfer_complete")), "revision": rec.revision})
            return out

        if kind == "cic_pin":
            if self.on_cic_pin is None:
                return {"status": "denied", "reason": "cic_pin_unavailable"}
            res = self.on_cic_pin(rec.entity_id, dict(command), str(principal_id), str(session))
            if not res.get("ok"):
                extra = {k: v for k, v in res.items() if k not in ("ok", "reason")}
                return {"status": "denied", "reason": str(res.get("reason", "cic_pin_denied")), **extra}
            rec.revision += 1
            self.revision += 1
            out = {k: v for k, v in res.items() if k != "ok"}
            out.update({"status": "accepted", "reason": str(res.get("reason", "cic_pin_ok")), "revision": rec.revision})
            return out

        if kind == "c2_order":
            if self.on_c2_order is None:
                return {"status": "denied", "reason": "c2_unavailable"}
            res = self.on_c2_order(rec.entity_id, dict(command), str(principal_id), str(session))
            if not res.get("ok"):
                extra = {k: v for k, v in res.items() if k not in ("ok", "reason")}
                return {"status": "denied", "reason": str(res.get("reason", "c2_order_denied")), **extra}
            rec.revision += 1
            self.revision += 1
            out = {k: v for k, v in res.items() if k != "ok"}
            out.update({"status": "accepted", "reason": str(res.get("reason", "c2_order_issued")), "revision": rec.revision})
            return out

        if kind == "c2_response":
            if self.on_c2_response is None:
                return {"status": "denied", "reason": "c2_unavailable"}
            res = self.on_c2_response(
                rec.entity_id,
                str(command.get("order_id", "")).strip(),
                str(command.get("decision", "")).strip(),
                str(principal_id),
                str(session),
            )
            if not res.get("ok"):
                extra = {k: v for k, v in res.items() if k not in ("ok", "reason")}
                return {"status": "denied", "reason": str(res.get("reason", "c2_response_denied")), **extra}
            rec.revision += 1
            self.revision += 1
            out = {k: v for k, v in res.items() if k != "ok"}
            out.update({"status": "accepted", "reason": str(res.get("reason", "c2_response_ok")), "revision": rec.revision})
            return out

        if kind == "c2_cancel":
            if self.on_c2_cancel is None:
                return {"status": "denied", "reason": "c2_unavailable"}
            res = self.on_c2_cancel(
                rec.entity_id,
                str(command.get("order_id", "")).strip(),
                str(principal_id),
                str(session),
            )
            if not res.get("ok"):
                extra = {k: v for k, v in res.items() if k not in ("ok", "reason")}
                return {"status": "denied", "reason": str(res.get("reason", "c2_cancel_denied")), **extra}
            rec.revision += 1
            self.revision += 1
            out = {k: v for k, v in res.items() if k != "ok"}
            out.update({"status": "accepted", "reason": str(res.get("reason", "c2_order_cancelled")), "revision": rec.revision})
            return out

        if kind == "tether":
            if self.on_tether_action is None:
                return {"status": "denied", "reason": "tether_unavailable"}
            action_name = str(command.get("action", "")).strip().lower()
            params = command.get("params") if isinstance(command.get("params"), dict) else {k: v for k, v in command.items() if k not in ("type", "ship_id", "action", "principal_id", "session")}
            res = self.on_tether_action(rec.entity_id, action_name, params, str(principal_id), str(session))
            if not res.get("ok"):
                extra = {k: v for k, v in res.items() if k not in ("ok", "reason")}
                return {"status": "denied", "reason": str(res.get("reason", "tether_denied")), **extra}
            rec.revision += 1
            self.revision += 1
            out = {k: v for k, v in res.items() if k != "ok"}
            out.update({"status": "accepted", "reason": str(res.get("reason", f"tether_{action_name}_ok")), "revision": rec.revision})
            return out

        if kind == "hail_reply":
            if self.on_hail_reply is None:
                return {"status": "denied", "reason": "comms_unavailable"}
            hid = str(command.get("hail_id") or "").strip() or None
            cid = str(command.get("choice") or command.get("choice_id") or "").strip()
            res = self.on_hail_reply(rec.entity_id, hid, cid, str(principal_id), str(session))
            if not res.get("ok"):
                extra = {k: v for k, v in res.items() if k not in ("ok", "reason")}
                return {"status": "denied", "reason": str(res.get("reason", "hail_reply_denied")), **extra}
            rec.revision += 1
            self.revision += 1
            out = {k: v for k, v in res.items() if k != "ok"}
            out.update({"status": "accepted", "reason": str(res.get("reason", "hail_resolved")), "revision": rec.revision})
            return out

        if kind == "handoff_offer":
            seat = str(command.get("seat", "helm")).lower()
            if seat not in actor.pilot.seats:
                return {"status": "denied", "reason": f"invalid_seat:{seat}"}
            if actor.pilot.seats.get(seat) != session:
                return {"status": "denied", "reason": "wrong_seat"}
            raw_to = str(command.get("target_account") or command.get("to") or "").strip()
            target_to = raw_to if raw_to else "ANY"
            offer = {
                "seat": seat,
                "from": str(session),
                "from_account": str(principal_id),
                "to": target_to,
                "offered_ns": int(self.clock.sim_time_ns),
            }
            self.handoff_offers.setdefault(rec.entity_id, {})[seat] = offer
            rec.revision += 1
            self.revision += 1
            ev = self._record_event(
                kind="seat_handoff_offered",
                priority=15,
                entity_id=rec.entity_id,
                principal_id=principal_id,
                payload={"seat": seat, "from": session, "to": target_to},
            )
            return {
                "status": "accepted",
                "reason": "handoff_offered",
                "seat": seat,
                "offer": dict(offer),
                "revision": rec.revision,
                "event_seq": ev["event_seq"],
            }

        if kind == "handoff_accept":
            seat = str(command.get("seat", "helm")).lower()
            if seat not in actor.pilot.seats:
                return {"status": "denied", "reason": f"invalid_seat:{seat}"}
            offers_s = self.handoff_offers.get(rec.entity_id) or {}
            offer = offers_s.get(seat)
            if not isinstance(offer, dict):
                return {"status": "denied", "reason": "no_handoff_offer"}
            from_sess = str(offer.get("from", ""))
            if actor.pilot.seats.get(seat) != from_sess:
                offers_s.pop(seat, None)
                if not offers_s:
                    self.handoff_offers.pop(rec.entity_id, None)
                return {"status": "denied", "reason": "handoff_stale"}
            if str(session) == from_sess:
                return {"status": "denied", "reason": "already_owner"}
            target_to = str(offer.get("to", "ANY"))
            if target_to != "ANY" and target_to not in (str(principal_id), str(session)):
                return {"status": "denied", "reason": "handoff_not_for_you"}
            # Atomic zero-gap transfer: preserves helm armed/assist/thrust continuity without cutting drive!
            actor.pilot.seats[seat] = str(session)
            if seat == "helm":
                self._manual_watchdogs[rec.entity_id] = {
                    "session": str(session),
                    "last_mono_ns": now_m,
                    "last_tick": tick,
                }
            offers_s.pop(seat, None)
            if not offers_s:
                self.handoff_offers.pop(rec.entity_id, None)
            if self.on_seat_claimed is not None:
                self.on_seat_claimed(rec.entity_id, seat, str(principal_id))
            rec.revision += 1
            self.revision += 1
            ev = self._record_event(
                kind="seat_handoff_accepted",
                priority=15,
                entity_id=rec.entity_id,
                principal_id=principal_id,
                payload={"seat": seat, "from": from_sess, "to_session": session, "to_account": principal_id},
            )
            return {
                "status": "accepted",
                "reason": "handoff_accepted",
                "seat": seat,
                "from": from_sess,
                "to": str(session),
                "revision": rec.revision,
                "event_seq": ev["event_seq"],
            }

        if kind == "handoff_cancel":
            seat = str(command.get("seat", "helm")).lower()
            if seat not in actor.pilot.seats:
                return {"status": "denied", "reason": f"invalid_seat:{seat}"}
            offers_s = self.handoff_offers.get(rec.entity_id) or {}
            offer = offers_s.get(seat)
            if not isinstance(offer, dict):
                return {"status": "denied", "reason": "no_handoff_offer"}
            if str(offer.get("from", "")) != str(session) and str(offer.get("from_account", "")) != str(principal_id):
                return {"status": "denied", "reason": "wrong_seat"}
            offers_s.pop(seat, None)
            if not offers_s:
                self.handoff_offers.pop(rec.entity_id, None)
            rec.revision += 1
            self.revision += 1
            ev = self._record_event(
                kind="seat_handoff_cancelled",
                priority=20,
                entity_id=rec.entity_id,
                principal_id=principal_id,
                payload={"seat": seat, "session": session},
            )
            return {
                "status": "accepted",
                "reason": "handoff_cancelled",
                "seat": seat,
                "revision": rec.revision,
                "event_seq": ev["event_seq"],
            }

        if kind == "lobby_ready":
            rdy = bool(command.get("ready", True))
            if rdy:
                self.ready_accounts.add(str(principal_id))
            else:
                self.ready_accounts.discard(str(principal_id))
            rec.revision += 1
            self.revision += 1
            ev = self._record_event(
                kind="crew_ready_updated",
                priority=25,
                entity_id=rec.entity_id,
                principal_id=principal_id,
                payload={"ready": rdy, "account_id": str(principal_id)},
            )
            return {
                "status": "accepted",
                "reason": "ready_set" if rdy else "ready_cleared",
                "ready": rdy,
                "ready_count": len(self.ready_accounts),
                "revision": rec.revision,
                "event_seq": ev["event_seq"],
            }

        if kind == "decode_black_box":
            if self.on_black_box_decode is None:
                return {"status": "denied", "reason": "comms_unavailable"}
            bid = str(command.get("box_id") or "").strip()
            res = self.on_black_box_decode(rec.entity_id, bid, str(principal_id), str(session))
            if not res.get("ok"):
                extra = {k: v for k, v in res.items() if k not in ("ok", "reason")}
                return {"status": "denied", "reason": str(res.get("reason", "black_box_decode_denied")), **extra}
            rec.revision += 1
            self.revision += 1
            out = {k: v for k, v in res.items() if k != "ok"}
            out.update({"status": "accepted", "reason": str(res.get("reason", "black_box_decoded")), "revision": rec.revision})
            return out

        if kind == "prospect_deposit":
            if self.on_prospect_deposit is None:
                return {"status": "denied", "reason": "mining_unavailable"}
            did = str(command.get("deposit_id") or "").strip() or None
            res = self.on_prospect_deposit(rec.entity_id, did, str(principal_id), str(session))
            if not res.get("ok"):
                extra = {k: v for k, v in res.items() if k not in ("ok", "reason")}
                return {"status": "denied", "reason": str(res.get("reason", "prospect_denied")), **extra}
            rec.revision += 1
            self.revision += 1
            out = {k: v for k, v in res.items() if k != "ok"}
            out.update({"status": "accepted", "reason": str(res.get("reason", "deposit_prospected")), "revision": rec.revision})
            return out

        if kind == "extract_deposit":
            if self.on_extract_deposit is None:
                return {"status": "denied", "reason": "mining_unavailable"}
            did = str(command.get("deposit_id") or "").strip() or None
            raw_amt = command.get("amount_kg")
            amt_kg = float(raw_amt) if raw_amt is not None else None
            res = self.on_extract_deposit(rec.entity_id, did, amt_kg, str(principal_id), str(session))
            if not res.get("ok"):
                extra = {k: v for k, v in res.items() if k not in ("ok", "reason")}
                return {"status": "denied", "reason": str(res.get("reason", "extract_denied")), **extra}
            rec.revision += 1
            self.revision += 1
            out = {k: v for k, v in res.items() if k != "ok"}
            out.update({"status": "accepted", "reason": str(res.get("reason", "asteroid_extracted")), "revision": rec.revision})
            return out

        return {"status": "denied", "reason": f"unsupported_command:{kind}"}

    def _record_event(
        self,
        *,
        kind: str,
        priority: int,
        entity_id: str | None,
        principal_id: str | None = None,
        command_id: str | None = None,
        payload: dict[str, Any] | None = None,
        event_id: str | None = None,
    ) -> dict[str, Any]:
        self.event_seq += 1
        eid = event_id or f"ev_{self.event_seq}"
        ev = {
            "event_seq": int(self.event_seq),
            "event_id": eid,
            "effective_ns": int(self.clock.sim_time_ns),
            "priority": int(priority),
            "entity_id": entity_id,
            "principal_id": principal_id,
            "command_id": command_id,
            "kind": str(kind),
            "payload": deepcopy(payload or {}),
        }
        self.events_log.append(ev)
        self.consumed_event_ids.add(eid)
        if len(self.events_log) > 2048:
            del self.events_log[:-2048]
        return ev

    def _step_one_boundary(self) -> list[dict[str, Any]]:
        """Execute one deterministic 60 Hz boundary in strict ADR-078 phase order."""
        next_tick = self.clock.tick_index + 1
        self.clock.advance_to_tick(next_tick)
        now_ns = self.clock.sim_time_ns
        now_m = int(self.monotonic_ns_fn())
        emitted: list[dict[str, Any]] = []

        # Phase 0: Safety, Disconnects & Manual Watchdog Expiry (min(250 ms real, 15 active ticks))
        if self._disconnected_sessions:
            disc = set(self._disconnected_sessions)
            self._disconnected_sessions.clear()
            for rec in self.registry.active_ships():
                actor: ShipActor = rec.actor
                changed = False
                for sname, owner in list(actor.pilot.seats.items()):
                    if owner in disc:
                        actor.pilot.seats[sname] = None
                        offers_d = self.handoff_offers.get(rec.entity_id)
                        if isinstance(offers_d, dict) and sname in offers_d:
                            offers_d.pop(sname, None)
                            if not offers_d:
                                self.handoff_offers.pop(rec.entity_id, None)
                        changed = True
                        if sname == "helm":
                            actor.pilot.latch(next_tick, "disconnected")
                            actor.assist.abort("disconnected")
                            self._manual_watchdogs.pop(rec.entity_id, None)
                if changed:
                    rec.revision += 1
                    self.revision += 1
                    emitted.append(self._record_event(kind="session_disconnected", priority=0, entity_id=rec.entity_id, payload={"sessions": sorted(disc)}))

        for rec in self.registry.active_ships():
            wd = self._manual_watchdogs.get(rec.entity_id)
            actor: ShipActor = rec.actor
            if wd is not None and actor.pilot.armed and actor.assist.mode == "MANUAL":
                wall_elapsed = now_m - int(wd["last_mono_ns"])
                tick_elapsed = next_tick - int(wd["last_tick"])
                if wall_elapsed >= MANUAL_WATCHDOG_WALL_NS or tick_elapsed >= MANUAL_WATCHDOG_ACTIVE_TICKS:
                    why = "manual_wall_timeout" if wall_elapsed >= MANUAL_WATCHDOG_WALL_NS else "manual_tick_timeout"
                    actor.pilot.latch(next_tick, why)
                    self._manual_watchdogs.pop(rec.entity_id, None)
                    rec.revision += 1
                    self.revision += 1
                    emitted.append(self._record_event(
                        kind="manual_watchdog_expired",
                        priority=0,
                        entity_id=rec.entity_id,
                        payload={"reason": why, "wall_elapsed_ns": wall_elapsed, "tick_elapsed": tick_elapsed},
                    ))

        # Phase 1: Scheduled due events in deterministic tie order (due_ns, priority, entity_id, event_id)
        due = [
            ev for ev in self.scheduled_events
            if ev["status"] == "PENDING" and int(ev["due_ns"]) <= now_ns
        ]
        due.sort(key=lambda e: (int(e["due_ns"]), int(e["priority"]), str(e["entity_id"] or ""), str(e["event_id"])))
        for sev in due:
            if sev["event_id"] in self.consumed_event_ids:
                sev["status"] = "APPLIED"
                continue
            sev["status"] = "APPLIED"
            emitted.append(self._apply_scheduled_event(sev))

        # Phase 2 & 3: Physical dynamics for active ships in deterministic sorted ID order
        step_events: list[dict[str, Any]] = []
        for rec in self.registry.active_ships():
            actor: ShipActor = rec.actor
            actor.systems.unlimited_rcs = False
            # Never permit unapproved ownerless legacy assist in PU-01!
            if actor.pilot.owner is None and actor.assist.mode != "MANUAL":
                actor.assist.abort("ownerless_unapproved")
            alerts_before = len(actor.alerts)
            actor.step_dynamics(
                next_tick,
                self,
                step_events,
                alerts_before,
                multi_ship=True,
            )
            rec.epoch_ns = now_ns
            rec.revision += 1

        self.revision += 1
        return emitted

    def _apply_scheduled_event(self, sev: dict[str, Any]) -> dict[str, Any]:
        eid = sev.get("entity_id")
        kind = sev["kind"]
        payload = sev.get("payload", {})
        if kind == "thermal_spike" and eid:
            rec = self.registry.get(eid)
            if rec and rec.lifecycle == "ACTIVE" and isinstance(rec.actor, ShipActor):
                rec.actor.systems.drive_temp_k += float(payload.get("delta_k", 120.0))
                rec.revision += 1
        return self._record_event(
            kind=kind,
            priority=int(sev["priority"]),
            entity_id=eid,
            payload=payload,
            event_id=sev["event_id"],
        )

    # Minimal world shim attributes required by ShipActor.step_dynamics()
    def _find_contact(self, cid):
        return None

    def find_entity(self, tid, exclude_ship=None):
        return None

    def primary_target_id(self, ship):
        return None

    @property
    def ships(self) -> dict[str, ShipActor]:
        return {r.entity_id: r.actor for r in self.registry.active_ships() if isinstance(r.actor, ShipActor)}

    @property
    def balance(self) -> dict[str, float]:
        return {"incoming_damage_scale": 1.0, "hostile_cooldown_scale": 1.0}

    def advance_until(self, target_sim_ns: int, *, max_steps: int | None = None) -> dict[str, Any]:
        """Advance logical time to `target_sim_ns` across exact 60 Hz boundaries without skipping ticks."""
        if target_sim_ns < self.clock.sim_time_ns:
            raise ValueError(f"cannot_rewind:{target_sim_ns}<{self.clock.sim_time_ns}")
        if self.lifecycle not in ("READY", "RUNNING"):
            return {"steps": 0, "sim_time_ns": self.clock.sim_time_ns, "events": []}
        if self.lifecycle == "READY":
            self.lifecycle = "RUNNING"
        steps = 0
        all_events: list[dict[str, Any]] = []
        while self.clock.next_tick_boundary_ns() <= target_sim_ns:
            if max_steps is not None and steps >= max_steps:
                break
            all_events.extend(self._step_one_boundary())
            steps += 1
        return {"steps": steps, "sim_time_ns": self.clock.sim_time_ns, "tick_index": self.clock.tick_index, "events": all_events}

    def step_live(self, *, max_steps: int = 60) -> dict[str, Any]:
        """Advance bounded work toward live monotonic clock target; preserves unpaid debt cleanly."""
        if self.lifecycle != "RUNNING" or self.clock.paused:
            return {"steps": 0, "sim_time_ns": self.clock.sim_time_ns, "debt_ns": 0, "events": []}
        target_ns = self.clock.target_sim_time_ns()
        res = self.advance_until(target_ns, max_steps=max_steps)
        res["debt_ns"] = self.clock.debt_ns
        return res

    def snapshot_for(self, principal_id: str | None, ship_id: str) -> dict[str, Any] | None:
        """Pure read-only scoped projection. NEVER falls back to another ship or mutates state!"""
        if not self.has_ship_access(principal_id, ship_id):
            return None
        rec = self.registry.get(ship_id)
        if rec is None or rec.kind != "SHIP":
            return None
        out: dict[str, Any] = {
            "universe_id": self.universe_id,
            "epoch": self.epoch,
            "lifecycle": self.lifecycle,
            "universe_revision": int(self.revision),
            "event_seq": int(self.event_seq),
            "clock": self.clock.snapshot_dict(),
            "ship_id": rec.entity_id,
            "entity_lifecycle": rec.lifecycle,
            "entity_revision": int(rec.revision),
            "owner_account_id": rec.owner_account_id,
            "faction": rec.faction,
            "frame": {"id": rec.frame_id, "revision": int(rec.frame_revision)},
            "epoch_ns": str(rec.epoch_ns),
            "fidelity": rec.fidelity,
            "destroyed_ns": str(rec.destroyed_ns) if rec.destroyed_ns is not None else None,
            "destroy_reason": rec.destroy_reason,
        }
        if isinstance(rec.actor, ShipActor):
            a = rec.actor
            out.update({
                "hull_id": a.systems.hull_id,
                "loadout_id": a.systems.loadout_id,
                "position_m": [float(x) for x in a.motion.position],
                "velocity_mps": [float(v) for v in a.motion.velocity],
                "q_wxyz": [float(c) for c in a.motion.q],
                "omega_body_rad_s": [float(w) for w in a.motion.omega_body],
                "armed": bool(a.pilot.armed),
                "seat_owners": dict(a.pilot.seats),
                "requested": float(a.requested),
                "available": float(a.available),
                "delivered": float(a.delivered),
                "main_fuel_kg": float(a.systems.main_fuel_kg),
                "rcs_fuel_kg": float(a.systems.rcs_fuel_kg),
                "unlimited_rcs": False,
                "drive_temp_k": float(a.systems.drive_temp_k),
                "mass_kg": float(a.systems.mass_kg),
                "assist_mode": a.assist.mode,
                "assist_target_id": a.assist.target_id,
                "assist_phase": a.assist.phase,
                "selected_target_id": getattr(a, "pu_selected_target_id", None),
            })
            cd_until = getattr(a, "pu_assist_countdown_until_ns", None)
            if cd_until is not None and int(cd_until) > int(self.clock.sim_time_ns):
                out["hard_flip_countdown_s"] = round((int(cd_until) - int(self.clock.sim_time_ns)) / float(NS_PER_SECOND), 2)
            if a.systems.visual_model:
                from ..scale_registry import hull_geometry
                out["visual_model"] = a.systems.visual_model
                out["hull_geometry"] = hull_geometry(a.systems.hull_id)
                out["bridge_class"] = a.systems.bridge_class()
        return out

    def export_snapshot_bundle(self, *, copy_data: bool = True) -> dict[str, Any]:
        return {
            "format_version": 1,
            "universe_id": self.universe_id,
            "name": self.name,
            "seed": int(self.seed),
            "catalogue_hash": self.catalogue_hash,
            "model_version": self.model_version,
            "lifecycle": self.lifecycle,
            "revision": int(self.revision),
            "event_seq": int(self.event_seq),
            "clean_shutdown": bool(self.clean_shutdown),
            "config": deepcopy(self.config) if copy_data else self.config,
            "clock": self.clock.export_state(),
            "registry": self.registry.export_state(continuous=True, copy_data=copy_data),
            "consumed_event_ids": sorted(self.consumed_event_ids),
            "scheduled_events": deepcopy(self.scheduled_events) if copy_data else self.scheduled_events,
            "grants": {
                sid: {acc: sorted(roles) for acc, roles in sorted(accs.items())}
                for sid, accs in sorted(self.grants.items())
            },
            "admins": sorted(self.admins),
        }

    def canonical_state_hash(self, *, bundle: dict[str, Any] | None = None) -> str:
        """Deterministic SHA-256 over canonical logical state (excluding volatile UTC/host-shutdown fields)."""
        src = bundle if bundle is not None else self.export_snapshot_bundle()
        h_bundle = dict(src)
        h_bundle.pop("generation", None)
        h_bundle["clean_shutdown"] = False
        clk = dict(src["clock"])
        clk["last_wall_utc"] = ""
        clk["rate_history"] = [
            {**entry, "wall_utc": ""} for entry in clk.get("rate_history", ())
        ]
        h_bundle["clock"] = clk
        raw = json.dumps(h_bundle, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()

    @classmethod
    def from_snapshot_bundle(
        cls,
        bundle: dict[str, Any],
        *,
        monotonic_ns_fn: Callable[[], int] = time.monotonic_ns,
        utc_now_fn: Callable[[], str] = default_utc_iso,
        epoch: str | None = None,
    ) -> "UniverseRuntime":
        rt = cls(
            str(bundle["universe_id"]),
            name=str(bundle.get("name", "Sol Private Universe")),
            seed=int(bundle["seed"]),
            catalogue_hash=str(bundle.get("catalogue_hash", "sol-ceres-v1")),
            model_version=str(bundle.get("model_version", "pu-1.0")),
            monotonic_ns_fn=monotonic_ns_fn,
            utc_now_fn=utc_now_fn,
            config=deepcopy(bundle.get("config") or {}),
            epoch=epoch,
        )
        rt.clock = UniverseClock.from_state(
            bundle["clock"], monotonic_ns_fn=monotonic_ns_fn, utc_now_fn=utc_now_fn,
        )
        rt.registry = UniverseRegistry.from_state(bundle["registry"], epoch=rt.epoch)
        rt.lifecycle = "READY"
        rt.revision = int(bundle.get("revision", 0))
        rt.event_seq = int(bundle.get("event_seq", 0))
        rt.clean_shutdown = bool(bundle.get("clean_shutdown", False))
        rt.consumed_event_ids = set(bundle.get("consumed_event_ids", ()))
        rt.scheduled_events = deepcopy(bundle.get("scheduled_events", []))
        rt.grants = {
            str(sid): {str(acc): set(roles) for acc, roles in accs.items()}
            for sid, accs in (bundle.get("grants") or {}).items()
        }
        rt.admins = set(bundle.get("admins", ()))
        return rt
