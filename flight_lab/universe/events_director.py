"""Autonomous Persistent Universe Ambient Event Director (PU-36, ADR-124).

Provides an O(1)-idle, deterministic, zero-sum conserved background world-event
director so solo and co-op remote Persistent Universe sessions experience organic
Sol events over long-format multi-day play:
  1. DISTRESS_BEACON      — real PU-31 interactive hail with legal CIC pin & standing reward.
  2. CUSTOMS_INSPECTION   — real PU-31 faction patrol hail (comply vs refuse standing tradeoff).
  3. MARKET_BOOM_CONTRACT — refreshes conserved station trade contracts & posts regional bulletin
                            (zero phantom commodity minting; reconcile_ledger()['ok'] == True).
  4. PIRATE_AMBUSH        — free-flight ONLY (never attacks docked ships!): spawns a live
                            Pallas Syndicate raider at 22 km standoff & triggers a PIRATE_TOLL
                            interactive hail (pay toll, Coalition IFF bluff, or engage & salvage).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import math
from time import monotonic
from typing import Any, Callable
import uuid

from ..motion import add, norm, scale, sub
from .clock import NS_PER_SECOND
from . import rations_watch as rations

EVENTS_CONFIG_KEY = "_pu_ambient_events"
DEFAULT_EVENT_CADENCE_S = 900.0  # 15 sim-minutes between organic ambient events
MIN_EVENT_CADENCE_S = 120.0
MAX_EVENT_CADENCE_S = 7200.0
MAX_STORED_AMBIENT_EVENTS = 24
WATCH_CHECK_NS = 60 * NS_PER_SECOND
WATCH_PRESENCE_NS = 600 * NS_PER_SECOND
WATCH_PRESENCE_WALL_S = 30
AMBIENT_EVENT_CYCLE = (
    "DISTRESS_BEACON",
    "CUSTOMS_INSPECTION",
    "MARKET_BOOM_CONTRACT",
    "PIRATE_AMBUSH",
)


@dataclass
class AmbientEventRecord:
    """Persisted record of one ambient world event triggered by AmbientEventDirector."""

    event_id: str
    kind: str
    title: str
    summary: str
    target_ship_id: str | None
    body_id: str
    epoch_ns: int
    metadata: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "kind": self.kind,
            "title": self.title,
            "summary": self.summary,
            "target_ship_id": self.target_ship_id,
            "body_id": self.body_id,
            "epoch_ns": int(self.epoch_ns),
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "AmbientEventRecord":
        return cls(
            event_id=str(raw.get("event_id") or f"aev_{uuid.uuid4().hex[:8]}"),
            kind=str(raw.get("kind") or "DISTRESS_BEACON"),
            title=str(raw.get("title") or "Sector Event"),
            summary=str(raw.get("summary") or ""),
            target_ship_id=str(raw["target_ship_id"]) if raw.get("target_ship_id") else None,
            body_id=str(raw.get("body_id") or "ceres"),
            epoch_ns=int(raw.get("epoch_ns", 0)),
            metadata=dict(raw.get("metadata") or {}),
        )


class AmbientEventDirector:
    """O(1)-idle autonomous storyteller driving organic PU world events safely."""

    def __init__(
        self,
        world: Any,
        *,
        enabled: bool = True,
        cadence_s: float = DEFAULT_EVENT_CADENCE_S,
        on_mutated: Callable[[], None] | None = None,
    ) -> None:
        self.world = world
        self.enabled: bool = bool(enabled)
        self.cadence_s: float = max(MIN_EVENT_CADENCE_S, min(MAX_EVENT_CADENCE_S, float(cadence_s)))
        self.next_event_ns: int = int(round(self.cadence_s * NS_PER_SECOND))
        self.cycle_index: int = 0
        self.total_triggered: int = 0
        self.events: list[AmbientEventRecord] = []
        self.revision: int = 1
        self.on_mutated = on_mutated
        self.rations_watches: dict[str, rations.RationsWatch] = {}
        self._watch_presence: dict[str, tuple[str, int, float]] = {}
        self._next_watch_check_ns = 0

    def note_captain_watch(self, account_id: str, ship_id: str) -> None:
        """Transient activity from an authenticated owner viewing this bridge."""
        runtime = self.world.runtime
        rec = runtime.registry.get(ship_id)
        contract = self.world.trade.contracts.get(rations.CONTRACT_ID)
        watch = self.rations_watches.get(account_id)
        if (rec is not None and rec.owner_account_id == account_id and contract is not None
                and contract.assigned_ship_id == ship_id and contract.assigned_account_id == account_id
                and (watch is None or watch.phase == "awaiting_delivery")):
            self._watch_presence[account_id] = (
                ship_id, int(runtime.clock.sim_time_ns) + WATCH_PRESENCE_NS,
                monotonic() + WATCH_PRESENCE_WALL_S,
            )

    def _watch_hail_busy(self, ship_id: str) -> bool:
        return any(h.ship_id == ship_id and h.status in ("ACTIVE", "QUEUED_IN_TRANSIT")
                   for h in self.world.comms.hails)

    def watch_summary(self, account_id: str, ship_id: str) -> str:
        rec = self.world.runtime.registry.get(ship_id)
        if rec is None or rec.owner_account_id != account_id:
            return ""
        node = self.world.scheduler.nodes.get(ship_id)
        if node is None or node.primary_body_id != "ceres" or rations.CONTRACT_ID not in self.world.trade.contracts:
            return ""
        if not self.enabled:
            return "Civilian watch opportunities are paused."
        watch = self.rations_watches.get(account_id)
        if watch is not None:
            if watch.ship_id != ship_id:
                return "The receiving watch belongs to the ship that carried the rations."
            phase = watch.phase
            if phase == "awaiting_delivery" and self.world.runtime.clock.sim_time_ns >= watch.follow_up_until_ns:
                phase = "expired"
            return {
                "offered": watch.reason,
                "awaiting_delivery": "Report logged. Deliver the full rations load at Low Depot to hear back.",
                "receipt_offered": "Low Depot received the rations. The receiving log is ready to sign.",
                "completed": "Low Depot receiving log signed. Your help was recorded with the Ceres Combine.",
                "declined": "You left Receiving to the regular manifest.",
                "expired": "Receiving closed the watch. No additional action was taken.",
            }[phase]
        reason, _ = rations.report_context(self.world, account_id, ship_id)
        if reason:
            return reason
        if self._watch_hail_busy(ship_id):
            return "Current radio traffic takes priority over the optional receiving watch."
        return "The civilian watch listens for Low Depot Receiving during this coast."

    def guard_watch_reply(self, hail: Any, now_ns: int) -> str | None:
        if now_ns >= hail.expires_epoch_ns:
            return "hail_not_active:expired"
        if any(h.ship_id == hail.ship_id and h.status == "ACTIVE" and not h.metadata.get("private_offer")
               for h in self.world.comms.hails):
            return "other_radio_traffic_takes_priority"
        if hail.encounter_kind == rations.REPORT:
            reason, _ = rations.report_context(self.world, hail.principal_id, hail.ship_id)
            if reason:
                return "receiving_watch_window_closed"
        elif not rations.receipt_context(self.world, hail.principal_id, hail.ship_id):
            return "receiving_log_requires_completed_delivery_at_berth"
        return None

    def record_watch_reply(self, hail: Any) -> None:
        watch = self.rations_watches.get(hail.principal_id)
        if watch is None:
            return
        if hail.hail_id == watch.report_id:
            if hail.resolved_choice_id == "confirm":
                watch.phase = "awaiting_delivery"
                watch.follow_up_until_ns = rations.follow_up_deadline(hail.resolved_ns)
            else:
                watch.phase = "declined"
        elif hail.hail_id == watch.receipt_id:
            watch.phase = "completed" if hail.resolved_choice_id == "sign" else "declined"

    def _advance_watches(self, now_ns: int) -> None:
        if now_ns < self._next_watch_check_ns:
            return
        self._next_watch_check_ns = now_ns + WATCH_CHECK_NS
        wall_now = monotonic()
        changed_ships = set()
        for account_id, (ship_id, until_ns, until_wall) in sorted(self._watch_presence.items()):
            if now_ns >= until_ns or wall_now >= until_wall:
                del self._watch_presence[account_id]
                continue
            rec = self.world.runtime.registry.get(ship_id)
            if rec is None or rec.owner_account_id != account_id:
                continue
            watch = self.rations_watches.get(account_id)
            if watch is not None and watch.phase == "awaiting_delivery" and now_ns >= watch.follow_up_until_ns:
                watch.phase = "expired"
                del self._watch_presence[account_id]
                changed_ships.add(ship_id)
                continue
            if self._watch_hail_busy(ship_id):
                continue
            if watch is None and self.enabled:
                reason, seconds = rations.report_context(self.world, account_id, ship_id)
                if reason:
                    continue
                watch = rations.new_watch(self.world.runtime.seed, account_id, ship_id)
                watch.report_id = rations.queue_beat(self.world, account_id, watch, rations.REPORT, now_ns, seconds)
                if watch.report_id:
                    self.rations_watches[account_id] = watch
                    del self._watch_presence[account_id]
                    changed_ships.add(ship_id)
            elif (
                self.enabled and watch is not None and watch.ship_id == ship_id
                and watch.phase == "awaiting_delivery"
                and rations.receipt_context(self.world, account_id, ship_id)
            ):
                watch.receipt_id = rations.queue_beat(
                    self.world, account_id, watch, rations.RECEIPT, now_ns, rations.RECEIPT_WINDOW_S,
                )
                if watch.receipt_id:
                    watch.phase = "receipt_offered"
                    del self._watch_presence[account_id]
                    changed_ships.add(ship_id)
        for ship_id in sorted(changed_ships):
            self.world._on_comms_mutated(ship_id)

    def expire_watch_hail(self, hail: Any) -> None:
        watch = self.rations_watches.get(hail.principal_id)
        if watch is not None and hail.hail_id in (watch.report_id, watch.receipt_id):
            watch.phase = "expired"

    def _player_ships(self) -> list[tuple[str, Any, Any]]:
        out: list[tuple[str, Any, Any]] = []
        rt = getattr(self.world, "runtime", None)
        sched = getattr(self.world, "scheduler", None)
        if rt is None or sched is None:
            return out
        for sid, rec in sorted(rt.registry._records.items()):
            if rec.kind != "SHIP":
                continue
            if str(sid).startswith("npc_") or str(rec.owner_account_id or "").startswith("npc_"):
                continue
            nd = sched.nodes.get(sid)
            if nd is None or nd.fidelity == "DESTROYED" or nd.engineering.destroyed:
                continue
            out.append((sid, rec, nd))
        return out

    def _has_nearby_hostile(self, ship_node: Any, range_m: float = 100_000.0) -> bool:
        rt = getattr(self.world, "runtime", None)
        sched = getattr(self.world, "scheduler", None)
        if rt is None or sched is None:
            return False
        for oid, orec in rt.registry._records.items():
            if orec.kind != "SHIP" or oid == ship_node.ship_id:
                continue
            if str(orec.faction or "").lower() != "pallas_syndicate":
                continue
            ond = sched.nodes.get(oid)
            if ond is None or ond.fidelity == "DESTROYED" or ond.primary_body_id != ship_node.primary_body_id:
                continue
            if norm(sub(ond.position_m, ship_node.position_m)) <= range_m:
                return True
        return False

    def _pick_faction_for_body(self, body_id: str) -> str:
        cat = getattr(self.world, "catalogue", None)
        if cat is not None:
            for st in cat.stations.values():
                if st.public_visible and st.parent_body_id == body_id and st.faction:
                    return str(st.faction)
        return "ceres_combine"

    def _has_active_ambush_raider(self, body_id: str) -> bool:
        sched = getattr(self.world, "scheduler", None)
        if sched is None:
            return False
        for oid, ond in sched.nodes.items():
            if not str(oid).startswith("npc_raider_ambush_"):
                continue
            if ond.fidelity == "DESTROYED" or ond.engineering.destroyed:
                continue
            if str(ond.primary_body_id) == str(body_id):
                return True
        return False

    def _ship_has_active_autopilot(self, ship_id: str) -> bool:
        aut = getattr(self.world, "autonomy", None)
        if aut is not None and aut.active_plan_for_ship(ship_id) is not None:
            return True
        ch = getattr(self.world, "charters", None)
        if ch is not None:
            rec = getattr(ch, "charters", {}).get(ship_id)
            if rec is not None and str(getattr(rec, "status", "")) == "ACTIVE":
                return True
        return False

    def _pending_hails_count(self, ship_id: str) -> int:
        comms = getattr(self.world, "comms", None)
        hails = getattr(comms, "hails", None) if comms is not None else None
        if not isinstance(hails, dict):
            return 0
        return sum(
            1 for h in hails.values()
            if str(getattr(h, "ship_id", "")) == str(ship_id)
            and str(getattr(h, "status", "")) in ("PENDING", "DELIVERED", "OPEN")
        )

    def _ship_is_safe_for_ambush(self, ship_id: str, node: Any, body_id: str) -> bool:
        if node.fidelity == "DOCKED":
            return False
        if str(body_id).lower() == "sol":
            return False
        if self._ship_has_active_autopilot(ship_id):
            return False
        if self._has_nearby_hostile(node) or self._has_active_ambush_raider(body_id):
            return False
        return True

    def trigger_event(
        self,
        now_ns: int,
        *,
        kind: str | None = None,
        ship_id: str | None = None,
        manual: bool = True,
    ) -> dict[str, Any]:
        """Deterministically execute one real, conserved ambient event."""
        pships = self._player_ships()
        if not pships:
            self.next_event_ns = int(now_ns) + int(round(self.cadence_s * NS_PER_SECOND))
            return {"ok": False, "reason": "no_active_player_ships"}

        chosen_entry = None
        if ship_id:
            for item in pships:
                if item[0] == str(ship_id):
                    chosen_entry = item
                    break
        if chosen_entry is None:
            # Prefer a free-flying ship not on an automated transit plan; otherwise first active ship.
            free_fly = [
                x for x in pships
                if x[2].fidelity != "DOCKED"
                and str(x[2].primary_body_id or "").lower() != "sol"
                and not self._ship_has_active_autopilot(x[0])
            ]
            if free_fly:
                chosen_entry = free_fly[self.cycle_index % len(free_fly)]
            else:
                chosen_entry = pships[self.cycle_index % len(pships)]

        sid, _rec, node = chosen_entry
        body_id = str(node.primary_body_id or "ceres")

        req_kind = str(kind or "").strip().upper()
        if req_kind not in AMBIENT_EVENT_CYCLE:
            req_kind = AMBIENT_EVENT_CYCLE[self.cycle_index % len(AMBIENT_EVENT_CYCLE)]

        # Strict safety: NEVER launch a pirate ambush against a docked ship, a ship on an active
        # autonomous transfer/charter, a ship in heliocentric cruise, or when a raider is already present!
        if req_kind == "PIRATE_AMBUSH" and not self._ship_is_safe_for_ambush(sid, node, body_id):
            req_kind = "DISTRESS_BEACON"

        # Background O(1) anti-spam / zero-SQLite-thrash guard during multi-day time skips or offline periods:
        # never flood unread hails or disturb ships mid-automated-transfer/heliocentric cruise.
        if not manual:
            if str(body_id).lower() == "sol" or self._ship_has_active_autopilot(sid):
                self.next_event_ns = int(now_ns) + int(round(self.cadence_s * NS_PER_SECOND))
                return {"ok": False, "reason": "deferred_during_automated_transit"}
            if req_kind in ("DISTRESS_BEACON", "CUSTOMS_INSPECTION") and self._pending_hails_count(sid) >= 2:
                self.next_event_ns = int(now_ns) + int(round(self.cadence_s * NS_PER_SECOND))
                return {"ok": False, "reason": "pending_hail_cap_reached"}

        ev_id = f"aev_{uuid.uuid4().hex[:8]}"
        meta: dict[str, Any] = {"ship_id": sid, "body_id": body_id}
        title = "Sector Bulletin"
        summary = ""

        if req_kind == "DISTRESS_BEACON":
            hres = self.world.comms.trigger_encounter(
                ship_id=sid,
                encounter_kind="DISTRESS_BEACON",
                now_ns=int(now_ns),
                respect_light_delay=False,
            )
            title = "Orbital Distress Beacon"
            summary = f"Automated SOS relay received on {sid} in {body_id.upper()} orbit (open Comms Deck to pin or respond)."
            meta["hail_id"] = (hres.get("hail") or {}).get("hail_id")
        elif req_kind == "CUSTOMS_INSPECTION":
            fac = self._pick_faction_for_body(body_id)
            hres = self.world.comms.trigger_encounter(
                ship_id=sid,
                encounter_kind="CUSTOMS_INSPECTION",
                now_ns=int(now_ns),
                respect_light_delay=False,
            )
            title = f"Patrol Inspection ({fac.replace('_', ' ').title()})"
            summary = f"Local traffic patrol hailed {sid} around {body_id.upper()} for manifest verification."
            meta["faction_id"] = fac
            meta["hail_id"] = (hres.get("hail") or {}).get("hail_id")
        elif req_kind == "PIRATE_AMBUSH":
            # Spawn a live Pallas Syndicate raider 22 km ahead along orbital tangent & trigger PIRATE_TOLL hail!
            from .engineering import ShipEngineeringState
            from .propulsion import get_propulsion_profile, is_valid_propulsion_profile, starter_engineering_specs_for_drive
            from .scheduler import HybridShipNode

            r_dir = (1.0, 0.0, 0.0)
            p_mag = norm(node.position_m)
            if p_mag > 1.0:
                r_dir = (-node.position_m[1] / p_mag, node.position_m[0] / p_mag, 0.0)
            spawn_pos = add(node.position_m, scale(r_dir, 22_000.0))
            base_rid = f"npc_raider_ambush_{self.total_triggered + 1:02d}"
            actual_rid = base_rid
            idx = 1
            while actual_rid in self.world.scheduler.nodes or self.world.runtime.registry.get(actual_rid) is not None:
                idx += 1
                actual_rid = f"{base_rid}_{idx}"
            if self.world.auth.get_account("npc_director") is None:
                self.world.auth.create_account("npc_director", "Live Director OPFOR/Contacts", role="MEMBER")
            drive_id = "epstein_torch" if is_valid_propulsion_profile("epstein_torch") else "ceres_courier_ntr"
            self.world.runtime.spawn_ship(
                actual_rid,
                "morrigan_patrol",
                owner_account_id="npc_director",
                position_m=list(spawn_pos),
                velocity_mps=list(node.velocity_mps),
                frame_id=f"BCI:{body_id}",
                drive_profile=drive_id,
                faction="pallas_syndicate",
            )
            r_rec = self.world.runtime.registry.get(actual_rid)
            if r_rec is not None:
                r_rec.is_npc = True
            eng = ShipEngineeringState(**starter_engineering_specs_for_drive(drive_id))
            r_node = HybridShipNode(
                ship_id=actual_rid,
                primary_body_id=body_id,
                epoch_ns=int(now_ns),
                position_m=spawn_pos,
                velocity_mps=tuple(node.velocity_mps),
                fidelity="COAST_ANALYTIC",
                profile=get_propulsion_profile(drive_id),
                engineering=eng,
                faction="pallas_syndicate",
                hostile_to={sid},
            )
            self.world.scheduler.add_node(r_node)
            self.world.sync_ship_actors_from_nodes(ship_ids={actual_rid})
            hres = self.world.comms.trigger_pirate_toll_if_needed(actual_rid, sid, int(now_ns))
            title = "Syndicate Raider Intercept"
            summary = f"Pallas Syndicate raider {actual_rid} dropped on intercept vector 22 km from {sid} in {body_id.upper()} orbit."
            meta["raider_id"] = actual_rid
            meta["hail_id"] = (hres.get("hail") or {}).get("hail_id") if isinstance(hres, dict) else None
        else:
            # MARKET_BOOM_CONTRACT — zero-sum conserved: refreshes station contracts/bounties from real inventory only!
            try:
                self.world.trade.refresh_dynamic_contracts(int(now_ns))
            except Exception:
                pass
            try:
                self.world.trade.ensure_default_bounties()
            except Exception:
                pass
            open_ctrs = sum(1 for c in self.world.trade.contracts.values() if c.status == "OFFERED")
            open_bty = sum(1 for b in self.world.trade.bounties.values() if str(b.get("status", "")) == "OPEN")
            title = "Regional Freight & Bounty Bulletin"
            summary = f"{body_id.upper()} dispatch refreshed conserved contracts ({open_ctrs} open freight, {open_bty} open bounties)."
            meta["open_contracts"] = open_ctrs
            meta["open_bounties"] = open_bty

        rec = AmbientEventRecord(
            event_id=ev_id,
            kind=req_kind,
            title=title,
            summary=summary,
            target_ship_id=sid,
            body_id=body_id,
            epoch_ns=int(now_ns),
            metadata=meta,
        )
        self.events.append(rec)
        if len(self.events) > MAX_STORED_AMBIENT_EVENTS:
            self.events = self.events[-MAX_STORED_AMBIENT_EVENTS:]
        self.cycle_index += 1
        self.total_triggered += 1
        self.next_event_ns = int(now_ns) + int(round(self.cadence_s * NS_PER_SECOND))
        self.revision += 1
        if manual and self.on_mutated is not None:
            self.on_mutated()
        return {"ok": True, "event": rec.to_dict()}

    def advance_to(self, now_ns: int) -> list[dict[str, Any]]:
        """O(1) idle fast-path step firing at most one ambient world event when due."""
        if self._watch_presence:
            self._advance_watches(int(now_ns))
        if not self.enabled:
            return []
        now_i = int(now_ns)
        if now_i < int(self.next_event_ns):
            return []
        res = self.trigger_event(now_i, manual=False)
        if not res.get("ok"):
            return []
        ev = dict(res["event"])
        return [{
            "kind": "pu_ambient_event",
            "event_id": ev["event_id"],
            "ambient_kind": ev["kind"],
            "title": ev["title"],
            "summary": ev["summary"],
            "ship_id": ev.get("target_ship_id"),
            "body_id": ev.get("body_id"),
        }]

    def configure(
        self,
        *,
        enabled: bool | None = None,
        cadence_s: float | None = None,
        trigger_now: bool = False,
        kind: str | None = None,
        ship_id: str | None = None,
        now_ns: int = 0,
    ) -> dict[str, Any]:
        if enabled is not None:
            self.enabled = bool(enabled)
        if cadence_s is not None:
            c = float(cadence_s)
            if not math.isfinite(c) or c < MIN_EVENT_CADENCE_S or c > MAX_EVENT_CADENCE_S:
                return {
                    "ok": False,
                    "reason": "invalid_cadence_s",
                    "min_cadence_s": MIN_EVENT_CADENCE_S,
                    "max_cadence_s": MAX_EVENT_CADENCE_S,
                    "http_status": 400,
                }
            self.cadence_s = c
            self.next_event_ns = int(now_ns) + int(round(self.cadence_s * NS_PER_SECOND))
        triggered_ev = None
        if trigger_now:
            t_res = self.trigger_event(int(now_ns), kind=kind, ship_id=ship_id)
            if not t_res.get("ok"):
                return {**t_res, "http_status": 400}
            triggered_ev = t_res["event"]
        else:
            self.revision += 1
            if self.on_mutated is not None:
                self.on_mutated()
        out = self.get_state(int(now_ns))
        if triggered_ev is not None:
            out["triggered_event"] = triggered_ev
        return out

    def get_state(self, now_ns: int) -> dict[str, Any]:
        eta_s = max(0.0, (int(self.next_event_ns) - int(now_ns)) / float(NS_PER_SECOND)) if self.enabled else None
        return {
            "ok": True,
            "enabled": bool(self.enabled),
            "cadence_s": round(float(self.cadence_s), 1),
            "next_event_eta_s": round(eta_s, 1) if eta_s is not None else None,
            "total_triggered": int(self.total_triggered),
            "revision": int(self.revision),
            "events": [e.to_dict() for e in reversed(self.events[-16:])],
        }

    def export_state(self) -> dict[str, Any]:
        return {
            "enabled": bool(self.enabled),
            "cadence_s": float(self.cadence_s),
            "next_event_ns": int(self.next_event_ns),
            "cycle_index": int(self.cycle_index),
            "total_triggered": int(self.total_triggered),
            "revision": int(self.revision),
            "events": [e.to_dict() for e in self.events[-MAX_STORED_AMBIENT_EVENTS:]],
            "rations_watch_v1": {account: asdict(watch) for account, watch in self.rations_watches.items()},
        }

    def restore_state(self, saved: dict[str, Any]) -> None:
        if not isinstance(saved, dict):
            return
        self.enabled = bool(saved.get("enabled", True))
        self.cadence_s = max(MIN_EVENT_CADENCE_S, min(MAX_EVENT_CADENCE_S, float(saved.get("cadence_s", DEFAULT_EVENT_CADENCE_S))))
        self.next_event_ns = max(0, int(saved.get("next_event_ns", int(round(self.cadence_s * NS_PER_SECOND)))))
        self.cycle_index = max(0, int(saved.get("cycle_index", 0)))
        self.total_triggered = max(0, int(saved.get("total_triggered", 0)))
        self.revision = max(1, int(saved.get("revision", 1)))
        self.events = [
            AmbientEventRecord.from_dict(item)
            for item in (saved.get("events") or ())
            if isinstance(item, dict)
        ][-MAX_STORED_AMBIENT_EVENTS:]
        self.rations_watches = {
            account: rations.RationsWatch(**watch)
            for account, watch in saved.get("rations_watch_v1", {}).items()
        }
        self._watch_presence.clear()
        self._next_watch_check_ns = 0
