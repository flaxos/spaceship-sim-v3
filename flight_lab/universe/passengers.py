"""Authoritative Persistent Universe Passengers & Scheduled Civilian Services (Living Sol Phase 4 · ADR-166).

Owns:
- Finite certified passenger `hab_berths` derived from each ship's hull and drydock cabin refit.
- Scheduled civilian passenger & worker rotation services (starting with Ceres Low <-> Ceres High
  crew rotations and return shifts, plus full-Sol corridor services when present in catalogue).
- `PassengerManifest` lifecycle (`OFFERED`, `ACCEPTED`, `BOARDED`, `DIVERTED`, `COMPLETED`, `REFUNDED`,
  `LOST`) with idempotent `command_id` replay protection and monotonic revision CAS so retries,
  disconnects, server restarts, and multiplayer handoffs can never duplicate passengers or revenue.
- Zero-sum escrow in `wallet_pax_escrow` (100% reconciled inside `PhysicalTradeEngine.reconcile_ledger()`),
  automatic company P&L routing (`PASSENGER_REVENUE`), station project labour acceleration
  (`trade.credit_station_project_labour`) on worker-rotation arrivals, real passenger mass (`95 kg/pax`),
  provisions/O2 consumption (`crew_ops.passenger_count_fn`), G-comfort tracking, and safe diversion,
  refund reconciliation, and multi-ship rescue handoff.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
from typing import Any, Callable

from ..hulls.loadouts import apply_loadout_to_hull
from ..hulls.schema import CABIN_CLASS_RANK, hull_cabin_class, hull_hab_berths, load_hull
from .clock import NS_PER_SECOND
from . import passenger_watch
from .trade import CURRENCY_MINOR_PER_CR

PASSENGER_CONFIG_KEY = "_pu_passengers_state"
PASSENGER_ESCROW_WALLET_ID = "wallet_pax_escrow"
PASSENGER_MASS_KG_PER_PAX = 95.0
HOUR_NS = 3_600 * NS_PER_SECOND
COMFORT_G_LIMIT = 1.25

CABIN_CLASS_LABELS: dict[str, str] = {
    "THIRD_CLASS": "3rd Class (Steerage)",
    "SECOND_CLASS": "2nd Class (Standard)",
    "FIRST_CLASS": "1st Class (Executive)",
}
CABIN_CLASS_COMFORT_G: dict[str, float] = {
    "THIRD_CLASS": 1.45,
    "SECOND_CLASS": 1.10,
    "FIRST_CLASS": 0.65,
}
CABIN_CLASS_PROVISIONS_MULT: dict[str, float] = {
    "THIRD_CLASS": 1.0,
    "SECOND_CLASS": 1.25,
    "FIRST_CLASS": 1.65,
}
CABIN_CLASS_COMFORT_PENALTY_FRAC: dict[str, float] = {
    "THIRD_CLASS": 0.05,
    "SECOND_CLASS": 0.10,
    "FIRST_CLASS": 0.15,
}

_ROTATION_NAMES: tuple[tuple[str, ...], ...] = (
    ("Nadia Okafor (Cryo Tech)", "Kenji Takahashi (Dock rigger)", "Sora Lindqvist (Power Spec)"),
    ("Elena Morales (Life-Support Tech)", "Darius Vance (Valve Fitter)", "Mina Cho (Control Operator)"),
    ("Hector Silva (Refinery Lead)", "Priya Nair (Dockmaster Asst)", "Owen Brooks (Hydroponics Tech)"),
    ("Talia Reyes (Transfer Coord)", "Rohan Patel (Hull Welder)", "Freya Holm (Reactor Watch)"),
)


def _canonical_digest(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


@dataclass
class PassengerManifest:
    manifest_id: str
    service_code: str
    title: str
    kind: str  # WORKER_ROTATION | SCHEDULED_SHUTTLE | CHARTER_PAX
    origin_station_id: str
    dest_station_id: str
    pax_count: int
    cabin_class: str = "SECOND_CLASS"  # THIRD_CLASS | SECOND_CLASS | FIRST_CLASS
    pax_names: list[str] = field(default_factory=list)
    fare_minor: int = 85_000
    escrow_minor: int = 0
    refunded_minor: int = 0
    settled_minor: int = 0
    comfort_penalty_minor: int = 0
    high_g_exposure_s: float = 0.0
    labour_bonus_hours: float = 1.5
    scheduled_departure_ns: int = 0
    scheduled_arrival_ns: int = 0
    status: str = "OFFERED"  # OFFERED | ACCEPTED | BOARDED | DIVERTED | COMPLETED | REFUNDED | LOST
    assigned_ship_id: str | None = None
    assigned_account_id: str | None = None
    current_station_id: str | None = None
    diverted_station_id: str | None = None
    divert_reason: str | None = None
    rescued_by_ship_id: str | None = None
    was_delayed: bool = False
    paired_return_code: str | None = None
    revision: int = 1
    created_ns: int = 0
    updated_ns: int = 0
    completed_ns: int | None = None
    watch_opened: bool = False

    def to_dict(self, *, now_ns: int = 0) -> dict[str, Any]:
        overdue_s = max(0.0, (int(now_ns) - int(self.scheduled_arrival_ns)) / float(NS_PER_SECOND)) if (now_ns > 0 and self.scheduled_arrival_ns > 0) else 0.0
        eta_window_s = max(0.0, (int(self.scheduled_arrival_ns) - int(now_ns)) / float(NS_PER_SECOND)) if (now_ns > 0 and self.scheduled_arrival_ns > 0) else 0.0
        return {
            "manifest_id": self.manifest_id,
            "service_code": self.service_code,
            "title": self.title,
            "kind": self.kind,
            "origin_station_id": self.origin_station_id,
            "dest_station_id": self.dest_station_id,
            "pax_count": int(self.pax_count),
            "cabin_class": str(self.cabin_class),
            "cabin_class_label": CABIN_CLASS_LABELS.get(str(self.cabin_class), "2nd Class (Standard)"),
            "comfort_g_limit": float(CABIN_CLASS_COMFORT_G.get(str(self.cabin_class), COMFORT_G_LIMIT)),
            "pax_names": list(self.pax_names),
            "fare_minor": int(self.fare_minor),
            "fare_cr": round(int(self.fare_minor) / float(CURRENCY_MINOR_PER_CR), 2),
            "escrow_minor": int(self.escrow_minor),
            "escrow_cr": round(int(self.escrow_minor) / float(CURRENCY_MINOR_PER_CR), 2),
            "refunded_minor": int(self.refunded_minor),
            "refunded_cr": round(int(self.refunded_minor) / float(CURRENCY_MINOR_PER_CR), 2),
            "settled_minor": int(self.settled_minor),
            "settled_cr": round(int(self.settled_minor) / float(CURRENCY_MINOR_PER_CR), 2),
            "comfort_penalty_minor": int(self.comfort_penalty_minor),
            "high_g_exposure_s": round(float(self.high_g_exposure_s), 2),
            "labour_bonus_hours": round(float(self.labour_bonus_hours), 2),
            "scheduled_departure_ns": int(self.scheduled_departure_ns),
            "scheduled_arrival_ns": int(self.scheduled_arrival_ns),
            "window_remaining_s": round(eta_window_s, 1),
            "overdue_s": round(overdue_s, 1),
            "status": self.status,
            "assigned_ship_id": self.assigned_ship_id,
            "assigned_account_id": self.assigned_account_id,
            "current_station_id": self.current_station_id,
            "diverted_station_id": self.diverted_station_id,
            "divert_reason": self.divert_reason,
            "rescued_by_ship_id": self.rescued_by_ship_id,
            "was_delayed": bool(self.was_delayed),
            "paired_return_code": self.paired_return_code,
            "revision": int(self.revision),
            "created_ns": int(self.created_ns),
            "updated_ns": int(self.updated_ns),
            "completed_ns": int(self.completed_ns) if self.completed_ns is not None else None,
            "watch_opened": self.watch_opened,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "PassengerManifest":
        return cls(
            manifest_id=str(d["manifest_id"]),
            service_code=str(d.get("service_code", "CERES-ROT")),
            title=str(d.get("title", "Scheduled Civilian Transfer")),
            kind=str(d.get("kind", "WORKER_ROTATION")).upper(),
            origin_station_id=str(d["origin_station_id"]),
            dest_station_id=str(d["dest_station_id"]),
            pax_count=max(1, int(d.get("pax_count", 2))),
            cabin_class=str(d.get("cabin_class", "SECOND_CLASS")).upper()
            if str(d.get("cabin_class", "SECOND_CLASS")).upper() in CABIN_CLASS_RANK
            else "SECOND_CLASS",
            pax_names=[str(x) for x in d.get("pax_names", ())],
            fare_minor=max(0, int(d.get("fare_minor", 85_000))),
            escrow_minor=max(0, int(d.get("escrow_minor", 0))),
            refunded_minor=max(0, int(d.get("refunded_minor", 0))),
            settled_minor=max(0, int(d.get("settled_minor", 0))),
            comfort_penalty_minor=max(0, int(d.get("comfort_penalty_minor", 0))),
            high_g_exposure_s=max(0.0, float(d.get("high_g_exposure_s", 0.0))),
            labour_bonus_hours=max(0.0, float(d.get("labour_bonus_hours", 0.0))),
            scheduled_departure_ns=int(d.get("scheduled_departure_ns", 0)),
            scheduled_arrival_ns=int(d.get("scheduled_arrival_ns", 0)),
            status=str(d.get("status", "OFFERED")).upper(),
            assigned_ship_id=d.get("assigned_ship_id"),
            assigned_account_id=d.get("assigned_account_id"),
            current_station_id=d.get("current_station_id"),
            diverted_station_id=d.get("diverted_station_id"),
            divert_reason=d.get("divert_reason"),
            rescued_by_ship_id=d.get("rescued_by_ship_id"),
            was_delayed=bool(d.get("was_delayed", False)),
            paired_return_code=d.get("paired_return_code"),
            revision=max(1, int(d.get("revision", 1))),
            created_ns=int(d.get("created_ns", 0)),
            updated_ns=int(d.get("updated_ns", 0)),
            completed_ns=int(d["completed_ns"]) if d.get("completed_ns") is not None else None,
            watch_opened=bool(d.get("watch_opened", False)),
        )


class PassengerServiceDirector:
    """Authoritative director for certified hab berths, passenger manifests, worker rotations & rescue transfers."""

    def __init__(
        self,
        *,
        world: Any = None,
        on_mutated: Callable[[str | None], None] | None = None,
    ) -> None:
        self.world = world
        self.on_mutated = on_mutated
        self.manifests: dict[str, PassengerManifest] = {}
        self.watch_briefs: dict[str, passenger_watch.PassengerWatch] = {}
        self.ship_watch_quiet_mode: dict[str, bool] = {}
        self.opened_freight_watches: set[str] = set()
        self.station_arrivals: dict[str, list[dict[str, Any]]] = {}
        self.civilian_holds: dict[str, tuple[str, str, int]] = {}
        self.last_step_ns: int = 0
        self._seq: int = 0
        self._command_cache: dict[tuple[str, str], tuple[str, dict[str, Any]]] = {}

    def hold_paired_service(self, arrived: PassengerManifest, account: str, ship: str,
                            now_ns: int) -> tuple[PassengerManifest, int] | None:
        if not arrived.paired_return_code:
            return None
        for service in self.manifests.values():
            if (service.status == "OFFERED" and service.origin_station_id == arrived.dest_station_id
                    and service.dest_station_id == arrived.origin_station_id
                    and service.service_code == arrived.paired_return_code
                    and service.manifest_id not in self.civilian_holds
                    and self.committed_passenger_count(ship) + service.pax_count <= self.ship_hab_berths(ship)
                    and CABIN_CLASS_RANK[self.ship_cabin_class(ship)] >= CABIN_CLASS_RANK[service.cabin_class]):
                until_ns = now_ns + 15 * 60 * NS_PER_SECOND
                self.civilian_holds[service.manifest_id] = (account, ship, until_ns)
                return service, until_ns
        return None

    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

    def _check_idempotent(
        self,
        principal_id: str,
        command_id: str | None,
        payload: dict[str, Any],
    ) -> tuple[str | None, str | None, dict[str, Any] | None]:
        if not command_id:
            return None, None, None
        key = (str(principal_id), str(command_id))
        dig = _canonical_digest(payload)
        prev = self._command_cache.get(key)
        if prev is not None:
            prev_dig, prev_res = prev
            if prev_dig != dig:
                return key[1], dig, {"ok": False, "reason": "command_id_conflict", "http_status": 409}
            return key[1], dig, {**prev_res, "replayed": True}
        return key[1], dig, None

    def _store_idempotent(
        self,
        principal_id: str,
        cmd_id: str | None,
        dig: str | None,
        result: dict[str, Any],
    ) -> dict[str, Any]:
        if cmd_id and dig and not result.get("replayed") and result.get("reason") != "command_id_conflict":
            self._command_cache[(str(principal_id), str(cmd_id))] = (dig, dict(result))
            if len(self._command_cache) > 512:
                self._command_cache.pop(next(iter(self._command_cache)), None)
        return result

    def _ensure_escrow_wallet(self) -> str:
        if self.world is not None:
            self.world.trade.ensure_wallet(PASSENGER_ESCROW_WALLET_ID, owner_account_id=None, owner_entity_id="pax_escrow", initial_minor=0)
        return PASSENGER_ESCROW_WALLET_ID

    def ship_hab_berths(self, ship_id: str) -> int:
        if self.world is None:
            return 4
        rec = self.world.runtime.registry.get(str(ship_id))
        if rec is None or getattr(rec, "actor", None) is None:
            return 4
        sys_o = rec.actor.systems
        hull_id = str(getattr(sys_o, "hull_id", "lab_courier"))
        loadout_id = str(getattr(sys_o, "loadout_id", "standard"))
        try:
            base = load_hull(hull_id)
            fitted = apply_loadout_to_hull(base, loadout_id)
            return int(fitted.get("hab_berths", hull_hab_berths(fitted)))
        except Exception:
            return 4

    def ship_cabin_class(self, ship_id: str) -> str:
        if self.world is None:
            return "SECOND_CLASS"
        rec = self.world.runtime.registry.get(str(ship_id))
        if rec is None or getattr(rec, "actor", None) is None:
            return "SECOND_CLASS"
        sys_o = rec.actor.systems
        hull_id = str(getattr(sys_o, "hull_id", "lab_courier"))
        loadout_id = str(getattr(sys_o, "loadout_id", "standard"))
        try:
            base = load_hull(hull_id)
            fitted = apply_loadout_to_hull(base, loadout_id)
            return hull_cabin_class(fitted)
        except Exception:
            return "SECOND_CLASS"

    def boarded_provisions_equivalent(self, ship_id: str) -> float:
        """Weighted passenger provisions demand (1.0x 3rd, 1.25x 2nd, 1.65x 1st class)."""
        sid = str(ship_id)
        total = 0.0
        for m in self.manifests.values():
            if m.assigned_ship_id == sid and m.status == "BOARDED":
                mult = float(CABIN_CLASS_PROVISIONS_MULT.get(str(m.cabin_class), 1.0))
                total += float(m.pax_count) * mult
        return round(total, 3)

    def highest_active_cabin_class(self, ship_id: str) -> str | None:
        sid = str(ship_id)
        best: str | None = None
        best_rank = 0
        for m in self.manifests.values():
            if m.assigned_ship_id == sid and m.status in ("ACCEPTED", "BOARDED"):
                rk = int(CABIN_CLASS_RANK.get(str(m.cabin_class), 2))
                if rk > best_rank:
                    best_rank = rk
                    best = str(m.cabin_class)
        return best

    def boarded_passenger_count(self, ship_id: str) -> int:
        sid = str(ship_id)
        return sum(
            int(m.pax_count)
            for m in self.manifests.values()
            if m.assigned_ship_id == sid and m.status == "BOARDED"
        )

    def committed_passenger_count(self, ship_id: str) -> int:
        sid = str(ship_id)
        return sum(
            int(m.pax_count)
            for m in self.manifests.values()
            if m.assigned_ship_id == sid and m.status in ("ACCEPTED", "BOARDED")
        )

    def _sync_ship_passenger_mass(self, ship_id: str) -> float:
        sid = str(ship_id)
        if self.world is None:
            return 0.0
        node = self.world.scheduler.nodes.get(sid)
        if node is None:
            return 0.0
        pax_n = self.boarded_passenger_count(sid)
        mass = round(float(pax_n) * PASSENGER_MASS_KG_PER_PAX, 2)
        node.engineering.passenger_mass_kg = mass
        return mass

    def _spawn_service(
        self,
        *,
        service_code: str,
        title: str,
        kind: str,
        origin_station_id: str,
        dest_station_id: str,
        pax_count: int,
        cabin_class: str = "SECOND_CLASS",
        fare_minor: int,
        window_hours: float,
        labour_bonus_hours: float,
        paired_return_code: str | None,
        now_ns: int,
    ) -> PassengerManifest:
        seq = self._next_seq()
        names_pool = _ROTATION_NAMES[seq % len(_ROTATION_NAMES)]
        names = [names_pool[i % len(names_pool)] for i in range(pax_count)]
        mid = f"pax_{service_code.lower().replace('-', '_')}_{seq:04d}"
        c_cls = str(cabin_class or "SECOND_CLASS").upper()
        if c_cls not in CABIN_CLASS_RANK:
            c_cls = "SECOND_CLASS"
        win_mult = 1.0
        if self.world is not None and hasattr(self.world, "career_profile_multipliers"):
            try:
                win_mult = max(0.5, float(self.world.career_profile_multipliers().get("window_mult", 1.0)))
            except Exception:
                win_mult = 1.0
        eff_window_hours = max(4.0, float(window_hours) * win_mult)
        m = PassengerManifest(
            manifest_id=mid,
            service_code=service_code,
            title=title,
            kind=kind,
            origin_station_id=origin_station_id,
            dest_station_id=dest_station_id,
            pax_count=pax_count,
            cabin_class=c_cls,
            pax_names=names,
            fare_minor=fare_minor,
            labour_bonus_hours=labour_bonus_hours,
            scheduled_departure_ns=int(now_ns) + 1 * HOUR_NS,
            scheduled_arrival_ns=int(now_ns) + int(round(eff_window_hours * HOUR_NS)),
            status="OFFERED",
            current_station_id=origin_station_id,
            paired_return_code=paired_return_code,
            created_ns=int(now_ns),
            updated_ns=int(now_ns),
        )
        self.manifests[mid] = m
        return m

    def ensure_scheduled_services(self, now_ns: int | None = None) -> None:
        if self.world is None:
            return
        t_ns = int(self.world.runtime.clock.sim_time_ns if now_ns is None else now_ns)
        stations = self.world.catalogue.stations
        templates: list[dict[str, Any]] = [
            {
                "service_code": "CERES-ROT-OUT",
                "title": "Ceres Orbital Crew Rotation (Outbound)",
                "kind": "WORKER_ROTATION",
                "origin": "ceres_low_depot",
                "dest": "ceres_high_depot",
                "pax_count": 3,
                "fare_minor": 85_000,
                "window_hours": 18.0,
                "labour_bonus_hours": 1.5,
                "paired_return_code": "CERES-ROT-RET",
            },
            {
                "service_code": "CERES-ROT-RET",
                "title": "Ceres Orbital Crew Rotation (Return Shift)",
                "kind": "WORKER_ROTATION",
                "origin": "ceres_high_depot",
                "dest": "ceres_low_depot",
                "pax_count": 3,
                "fare_minor": 85_000,
                "window_hours": 18.0,
                "labour_bonus_hours": 1.5,
                "paired_return_code": "CERES-ROT-OUT",
            },
            {
                "service_code": "CERES-HIGH-COMMUTE",
                "title": "Ceres High Cabin Express (6 Berths)",
                "kind": "SCHEDULED_SHUTTLE",
                "origin": "ceres_low_depot",
                "dest": "ceres_high_depot",
                "pax_count": 6,
                "fare_minor": 165_000,
                "window_hours": 20.0,
                "labour_bonus_hours": 2.0,
                "paired_return_code": None,
            },
            {
                "service_code": "CERES-HYGIEA-SHIFT",
                "title": "Belt Foundry Technician Rotation",
                "kind": "WORKER_ROTATION",
                "origin": "ceres_low_depot",
                "dest": "hygiea_shipyard",
                "pax_count": 3,
                "fare_minor": 240_000,
                "window_hours": 72.0,
                "labour_bonus_hours": 3.0,
                "paired_return_code": None,
            },
            {
                "service_code": "CERES-STEERAGE-SHIFT",
                "title": "Belt Bulk Steerage Worker Shift (3rd Class · 12 Pax)",
                "kind": "WORKER_ROTATION",
                "origin": "ceres_low_depot",
                "dest": "ceres_high_depot",
                "pax_count": 12,
                "cabin_class": "THIRD_CLASS",
                "fare_minor": 220_000,
                "window_hours": 24.0,
                "labour_bonus_hours": 3.5,
                "paired_return_code": "CERES-STEERAGE-RET",
            },
            {
                "service_code": "CERES-STEERAGE-RET",
                "title": "Belt Bulk Steerage Return Shift (3rd Class · 12 Pax)",
                "kind": "WORKER_ROTATION",
                "origin": "ceres_high_depot",
                "dest": "ceres_low_depot",
                "pax_count": 12,
                "cabin_class": "THIRD_CLASS",
                "fare_minor": 220_000,
                "window_hours": 24.0,
                "labour_bonus_hours": 3.5,
                "paired_return_code": "CERES-STEERAGE-SHIFT",
            },
            {
                "service_code": "CERES-STEERAGE-BULK",
                "title": "Ceres High-Capacity Mine Shift Transfer (3rd Class · 20 Pax)",
                "kind": "WORKER_ROTATION",
                "origin": "ceres_low_depot",
                "dest": "ceres_high_depot",
                "pax_count": 20,
                "cabin_class": "THIRD_CLASS",
                "fare_minor": 390_000,
                "window_hours": 26.0,
                "labour_bonus_hours": 5.0,
                "paired_return_code": "CERES-STEERAGE-RET",
            },
            {
                "service_code": "CERES-STANDARD-LINER",
                "title": "Ceres Corridor Standard Liner (2nd Class · 8 Pax)",
                "kind": "SCHEDULED_SHUTTLE",
                "origin": "ceres_low_depot",
                "dest": "ceres_high_depot",
                "pax_count": 8,
                "cabin_class": "SECOND_CLASS",
                "fare_minor": 380_000,
                "window_hours": 22.0,
                "labour_bonus_hours": 1.0,
                "paired_return_code": "CERES-LINER-RET",
            },
            {
                "service_code": "CERES-LINER-RET",
                "title": "Ceres Corridor Return Liner (2nd Class · 8 Pax)",
                "kind": "SCHEDULED_SHUTTLE",
                "origin": "ceres_high_depot",
                "dest": "ceres_low_depot",
                "pax_count": 8,
                "cabin_class": "SECOND_CLASS",
                "fare_minor": 380_000,
                "window_hours": 22.0,
                "labour_bonus_hours": 1.0,
                "paired_return_code": "CERES-STANDARD-LINER",
            },
            {
                "service_code": "CERES-VIP-CHARTER",
                "title": "Executive Diplomatic Charter (1st Class · 4 Suites)",
                "kind": "CHARTER_PAX",
                "origin": "ceres_low_depot",
                "dest": "ceres_high_depot",
                "pax_count": 4,
                "cabin_class": "FIRST_CLASS",
                "fare_minor": 440_000,
                "window_hours": 28.0,
                "labour_bonus_hours": 0.0,
                "paired_return_code": "CERES-VIP-RET",
            },
            {
                "service_code": "CERES-VIP-RET",
                "title": "Executive Return Charter (1st Class · 4 Suites)",
                "kind": "CHARTER_PAX",
                "origin": "ceres_high_depot",
                "dest": "ceres_low_depot",
                "pax_count": 4,
                "cabin_class": "FIRST_CLASS",
                "fare_minor": 440_000,
                "window_hours": 28.0,
                "labour_bonus_hours": 0.0,
                "paired_return_code": "CERES-VIP-CHARTER",
            },
            {
                "service_code": "CERES-HYGIEA-LINER",
                "title": "Ceres–Hygiea Scheduled Belt Liner (2nd Class · 8 Pax)",
                "kind": "SCHEDULED_SHUTTLE",
                "origin": "ceres_low_depot",
                "dest": "hygiea_shipyard",
                "pax_count": 8,
                "cabin_class": "SECOND_CLASS",
                "fare_minor": 1_150_000,
                "window_hours": 660.0,
                "labour_bonus_hours": 4.0,
                "paired_return_code": "TYCHO-YARD-SHIFT",
            },
            {
                "service_code": "SOL-FIRST-CLASS-EXPRESS",
                "title": "Inner-Belt Executive Stateroom Express (1st Class · 6 Suites)",
                "kind": "CHARTER_PAX",
                "origin": "earth_leo_gateway",
                "dest": "ceres_high_depot",
                "pax_count": 6,
                "cabin_class": "FIRST_CLASS",
                "fare_minor": 980_000,
                "window_hours": 280.0,
                "labour_bonus_hours": 0.0,
                "paired_return_code": "CERES-VIP-RET",
            },
            {
                "service_code": "SATURN-FILTER-CREW",
                "title": "Enceladus Waterworks Crew Rotation",
                "kind": "WORKER_ROTATION",
                "origin": "titan_industrial_hub",
                "dest": "enceladus_plume_harvest",
                "pax_count": 3,
                "fare_minor": 185_000,
                "window_hours": 168.0,
                "labour_bonus_hours": 1.5,
                "paired_return_code": None,
            },
            {
                "service_code": "JOVIAN-EUROPA-SHIFT",
                "title": "Europa Cryo Rig Technician Rotation",
                "kind": "WORKER_ROTATION",
                "origin": "ganymede_central_station",
                "dest": "europa_volatiles_rig",
                "pax_count": 3,
                "fare_minor": 195_000,
                "window_hours": 120.0,
                "labour_bonus_hours": 2.0,
                "paired_return_code": "JOVIAN-EUROPA-RET",
            },
            {
                "service_code": "JOVIAN-EUROPA-RET",
                "title": "Europa Cryo Rig Return Shift to Ganymede",
                "kind": "WORKER_ROTATION",
                "origin": "europa_volatiles_rig",
                "dest": "ganymede_central_station",
                "pax_count": 3,
                "fare_minor": 195_000,
                "window_hours": 120.0,
                "labour_bonus_hours": 2.0,
                "paired_return_code": "JOVIAN-EUROPA-SHIFT",
            },
            {
                "service_code": "TYCHO-YARD-SHIFT",
                "title": "Tycho-Hygiea Slipway Specialist Transfer",
                "kind": "WORKER_ROTATION",
                "origin": "hygiea_shipyard",
                "dest": "ceres_low_depot",
                "pax_count": 3,
                "fare_minor": 760_000,
                "window_hours": 660.0,
                "labour_bonus_hours": 2.5,
                "paired_return_code": "CERES-HYGIEA-LINER",
            },
            {
                "service_code": "EARTH-LUNA-SHUTTLE",
                "title": "Cislunar Scheduled Passenger Liner",
                "kind": "SCHEDULED_SHUTTLE",
                "origin": "earth_leo_gateway",
                "dest": "luna_shackleton_orbital",
                "pax_count": 4,
                "cabin_class": "SECOND_CLASS",
                "fare_minor": 180_000,
                "window_hours": 36.0,
                "labour_bonus_hours": 1.0,
                "paired_return_code": None,
            },
        ]
        for tpl in templates:
            if tpl["origin"] not in stations or tpl["dest"] not in stations:
                continue
            has_open = any(
                m.service_code == tpl["service_code"] and m.status in ("OFFERED", "ACCEPTED", "BOARDED")
                for m in self.manifests.values()
            )
            if not has_open:
                self._spawn_service(
                    service_code=tpl["service_code"],
                    title=tpl["title"],
                    kind=tpl["kind"],
                    origin_station_id=tpl["origin"],
                    dest_station_id=tpl["dest"],
                    pax_count=tpl["pax_count"],
                    cabin_class=str(tpl.get("cabin_class", "SECOND_CLASS")),
                    fare_minor=tpl["fare_minor"],
                    window_hours=tpl["window_hours"],
                    labour_bonus_hours=tpl["labour_bonus_hours"],
                    paired_return_code=tpl["paired_return_code"],
                    now_ns=t_ns,
                )

    def _refund_escrow(self, m: PassengerManifest, amount_minor: int, *, tag: str, epoch_ns: int) -> int:
        amt = min(max(0, int(amount_minor)), int(m.escrow_minor))
        if amt <= 0 or self.world is None:
            return 0
        esc_wid = self._ensure_escrow_wallet()
        orig_wid = f"wallet_station_{m.origin_station_id}"
        self.world.trade.ensure_wallet(orig_wid, owner_entity_id=m.origin_station_id)
        sref = f"pax_refund:{self.world.trade.universe_id}:{m.manifest_id}:{tag}"
        ok, err = self.world.trade._transfer_money(
            debit_wallet_id=esc_wid,
            credit_wallet_id=orig_wid,
            amount_minor=amt,
            settlement_ref=sref,
            reason=f"passenger_refund:{tag}",
            epoch_ns=int(epoch_ns),
        )
        if ok and err != "already_settled":
            m.escrow_minor -= amt
            m.refunded_minor += amt
            return amt
        return 0

    def _resolve_payout_wallet(self, ship_id: str, owner_account_id: str) -> tuple[str, bool]:
        if self.world is not None and hasattr(self.world, "companies"):
            co = self.world.companies.company_for_ship(ship_id)
            if co is not None:
                self.world.trade.ensure_wallet(co.wallet_id, owner_entity_id=co.company_id, initial_minor=0)
                return co.wallet_id, True
        return self.world.trade.account_wallet_id(owner_account_id), False

    def handle_ship_action(
        self,
        *,
        ship_id: str,
        principal_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        sid = str(ship_id)
        pid = str(principal_id)
        if self.world is None:
            return {"ok": False, "reason": "world_unavailable", "http_status": 503}
        if not (self.world.auth.can_trade_ship(pid, sid) or self.world.auth.can_command_ship(pid, sid)):
            return {"ok": False, "reason": "forbidden_role", "http_status": 403}
        node = self.world.scheduler.nodes.get(sid)
        rec = self.world.runtime.registry.get(sid)
        if node is None or rec is None:
            return {"ok": False, "reason": "unknown_ship", "http_status": 404}
        if node.fidelity == "DESTROYED" or node.engineering.destroyed:
            return {"ok": False, "reason": "ship_destroyed", "http_status": 400}

        action = str(payload.get("action", "")).strip().lower()
        is_watch_action = action in passenger_watch.WATCH_ACTIONS
        if is_watch_action and "CAPTAIN" not in self.world.auth.roles_for_ship(pid, sid):
            return {"ok": False, "reason": "watch_requires_captain", "http_status": 403}
        cmd_id = payload.get("command_id")
        cid_k, dig, replay = self._check_idempotent(
            pid, str(cmd_id) if cmd_id else None, {"ship_id": sid, "action": action, **{k: v for k, v in payload.items() if k != "command_id"}}
        )
        if replay is not None:
            return replay

        now_ns = int(self.world.runtime.clock.sim_time_ns)
        self.ensure_scheduled_services(now_ns)
        mid = str(payload.get("manifest_id", "")).strip()
        if is_watch_action and not mid and action == "watch_set_quiet_mode":
            active_w = self.watch_briefs.get(sid)
            mid = active_w.manifest_id if active_w is not None else ""
        freight_watch = is_watch_action and mid.startswith(passenger_watch.FREIGHT_PREFIX)
        m = passenger_watch.freight_contract(self, mid) if freight_watch else self.manifests.get(mid)
        if m is None and not freight_watch and action != "watch_set_quiet_mode":
            return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": "unknown_manifest", "http_status": 404})

        exp_rev = payload.get("expected_revision")
        if exp_rev is not None and m is not None and int(exp_rev) != int(m.revision):
            return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": "revision_conflict", "current_revision": m.revision, "http_status": 409})

        if is_watch_action:
            reason = passenger_watch.watch_action(
                self, sid, node, mid, action, now_ns, principal_id=pid, payload=payload
            )
            if reason:
                return {"ok": False, "reason": reason, "http_status": 409}
            res = self._store_idempotent(pid, cid_k, dig, {"ok": True, "action": action, "watch_brief": passenger_watch.watch_brief(self, sid)})
            if self.on_mutated:
                self.on_mutated(sid)
            return res

        berths = self.ship_hab_berths(sid)
        ship_cls = self.ship_cabin_class(sid)
        ship_cls_rank = int(CABIN_CLASS_RANK.get(ship_cls, 2))
        dock_st = str(node.docked_station_id or "") if node.fidelity == "DOCKED" else ""

        if action == "accept":
            if m.status != "OFFERED":
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": f"manifest_not_offered:{m.status}", "http_status": 409})
            hold = self.civilian_holds.get(mid)
            if hold and now_ns < hold[2] and (pid, sid) != tuple(hold[:2]):
                return self._store_idempotent(pid, cid_k, dig, {
                    "ok": False, "reason": "manifest_temporarily_held_by_passenger_desk", "http_status": 409,
                })
            req_cls_rank = int(CABIN_CLASS_RANK.get(str(m.cabin_class), 2))
            if ship_cls_rank < req_cls_rank:
                return self._store_idempotent(pid, cid_k, dig, {
                    "ok": False,
                    "reason": "insufficient_cabin_class",
                    "required_cabin_class": m.cabin_class,
                    "ship_cabin_class": ship_cls,
                    "http_status": 409,
                })
            committed = self.committed_passenger_count(sid)
            if committed + m.pax_count > berths:
                return self._store_idempotent(pid, cid_k, dig, {
                    "ok": False,
                    "reason": "insufficient_hab_berths",
                    "required_berths": committed + m.pax_count,
                    "available_berths": berths,
                    "http_status": 409,
                })
            esc_wid = self._ensure_escrow_wallet()
            orig_wid = f"wallet_station_{m.origin_station_id}"
            self.world.trade.ensure_wallet(orig_wid, owner_entity_id=m.origin_station_id)
            sref = f"pax_escrow:{self.world.trade.universe_id}:{m.manifest_id}"
            ok_e, err_e = self.world.trade._transfer_money(
                debit_wallet_id=orig_wid,
                credit_wallet_id=esc_wid,
                amount_minor=m.fare_minor,
                settlement_ref=sref,
                reason=f"passenger_escrow:{m.service_code}",
                epoch_ns=now_ns,
            )
            if not ok_e:
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": err_e or "station_escrow_unavailable", "http_status": 400})
            if err_e != "already_settled":
                m.escrow_minor = m.fare_minor
            m.status = "ACCEPTED"
            if self.civilian_holds.pop(mid, None):
                contact = self.world.story_arcs.civilian_contact(pid, "passengers", sid, m.origin_station_id, now_ns)
                if contact and contact["target_id"] == mid:
                    self.world.story_arcs.use_civilian_contact(contact, mid)
            m.assigned_ship_id = sid
            m.assigned_account_id = pid
            m.revision += 1
            m.updated_ns = now_ns
            res = {"ok": True, "action": action, "manifest": m.to_dict(now_ns=now_ns), "ship_passengers": self.build_ship_view(sid)}
            if self.on_mutated:
                self.on_mutated(sid)
            return self._store_idempotent(pid, cid_k, dig, res)

        if action == "board":
            if m.status == "OFFERED":
                # Convenience: allow single-step accept+board only when docked at origin with room
                acc_res = self.handle_ship_action(ship_id=sid, principal_id=pid, payload={"action": "accept", "manifest_id": mid})
                if not acc_res.get("ok"):
                    return self._store_idempotent(pid, cid_k, dig, acc_res)
            if m.status != "ACCEPTED" or m.assigned_ship_id != sid:
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": f"manifest_not_accepted_for_ship:{m.status}", "http_status": 409})
            if not dock_st or dock_st != str(m.current_station_id or m.origin_station_id):
                return self._store_idempotent(pid, cid_k, dig, {
                    "ok": False,
                    "reason": "must_be_docked_at_boarding_station",
                    "required_station_id": m.current_station_id or m.origin_station_id,
                    "http_status": 400,
                })
            if self.boarded_passenger_count(sid) + m.pax_count > berths:
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": "insufficient_hab_berths", "http_status": 409})
            req_cls_rank_b = int(CABIN_CLASS_RANK.get(str(m.cabin_class), 2))
            if ship_cls_rank < req_cls_rank_b:
                return self._store_idempotent(pid, cid_k, dig, {
                    "ok": False,
                    "reason": "insufficient_cabin_class",
                    "required_cabin_class": m.cabin_class,
                    "ship_cabin_class": ship_cls,
                    "http_status": 409,
                })
            if float(node.engineering.water_kg) < 5.0 or float(node.engineering.o2_kg) < 5.0:
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": "insufficient_life_support_supplies", "http_status": 400})
            m.status = "BOARDED"
            m.current_station_id = None
            m.revision += 1
            m.updated_ns = now_ns
            self._sync_ship_passenger_mass(sid)
            res = {"ok": True, "action": action, "manifest": m.to_dict(now_ns=now_ns), "ship_passengers": self.build_ship_view(sid)}
            if self.on_mutated:
                self.on_mutated(sid)
            return self._store_idempotent(pid, cid_k, dig, res)

        if action == "disembark":
            if m.status != "BOARDED" or m.assigned_ship_id != sid:
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": f"manifest_not_boarded:{m.status}", "http_status": 409})
            if not dock_st or dock_st != m.dest_station_id:
                return self._store_idempotent(pid, cid_k, dig, {
                    "ok": False,
                    "reason": "must_be_docked_at_destination",
                    "dest_station_id": m.dest_station_id,
                    "http_status": 400,
                })
            # Reconcile schedule delay & G-comfort rebates from escrow before final exact-once payout
            late_rebate = 0
            if m.scheduled_arrival_ns > 0 and now_ns > m.scheduled_arrival_ns:
                m.was_delayed = True
                late_rebate = int(round(m.escrow_minor * 0.15))
                if late_rebate > 0:
                    self._refund_escrow(m, late_rebate, tag="late_arrival", epoch_ns=now_ns)
            comfort_rebate = min(int(m.comfort_penalty_minor), int(round(m.escrow_minor * 0.15)))
            if comfort_rebate > 0:
                self._refund_escrow(m, comfort_rebate, tag="comfort_rebate", epoch_ns=now_ns)

            payout_minor = int(m.escrow_minor)
            owner_acc = str(rec.owner_account_id or pid)
            payee_wid, is_company = self._resolve_payout_wallet(sid, owner_acc)
            esc_wid = self._ensure_escrow_wallet()
            settled_now = 0
            if payout_minor > 0:
                sref = f"pax_payout:{self.world.trade.universe_id}:{m.manifest_id}"
                ok_p, err_p = self.world.trade._transfer_money(
                    debit_wallet_id=esc_wid,
                    credit_wallet_id=payee_wid,
                    amount_minor=payout_minor,
                    settlement_ref=sref,
                    reason=f"passenger_fare:{m.service_code}",
                    epoch_ns=now_ns,
                )
                if not ok_p:
                    return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": err_p or "fare_settlement_failed", "http_status": 500})
                if err_p != "already_settled":
                    settled_now = payout_minor
                    m.escrow_minor -= payout_minor
                    m.settled_minor += payout_minor
                    if is_company and hasattr(self.world, "companies"):
                        self.world.companies.record_ship_revenue(
                            sid,
                            "PASSENGER_REVENUE",
                            payout_minor,
                            f"{m.title} ({m.pax_count} pax -> {m.dest_station_id})",
                            now_ns,
                        )

            m.status = "COMPLETED"
            passenger_watch.close_watch(self, sid, m, now_ns)
            m.current_station_id = m.dest_station_id
            m.completed_ns = now_ns
            m.revision += 1
            m.updated_ns = now_ns
            self._sync_ship_passenger_mass(sid)

            # Worker rotations directly accelerate active Phase 1 station commissioning projects!
            labour_credited: list[dict[str, Any]] = []
            if m.kind == "WORKER_ROTATION" and m.labour_bonus_hours > 0.0:
                bonus_ns = int(round(m.labour_bonus_hours * HOUR_NS))
                labour_credited = self.world.trade.credit_station_project_labour(m.dest_station_id, bonus_ns, epoch_ns=now_ns)

            # Record visible passenger arrival at destination station
            arr_list = self.station_arrivals.setdefault(m.dest_station_id, [])
            arr_list.append({
                "manifest_id": m.manifest_id,
                "service_code": m.service_code,
                "title": m.title,
                "origin_station_id": m.origin_station_id,
                "ship_id": sid,
                "pax_count": m.pax_count,
                "pax_names": list(m.pax_names),
                "was_delayed": m.was_delayed,
                "rescued": bool(m.rescued_by_ship_id),
                "epoch_ns": now_ns,
            })
            if len(arr_list) > 24:
                self.station_arrivals[m.dest_station_id] = arr_list[-20:]

            # Ensure paired return service is available immediately upon completing outbound shift
            self.ensure_scheduled_services(now_ns)
            res = {
                "ok": True,
                "action": action,
                "manifest": m.to_dict(now_ns=now_ns),
                "settled_minor": settled_now,
                "settled_cr": round(settled_now / float(CURRENCY_MINOR_PER_CR), 2),
                "labour_credited": labour_credited,
                "ship_passengers": self.build_ship_view(sid),
            }
            if self.on_mutated:
                self.on_mutated(sid)
            return self._store_idempotent(pid, cid_k, dig, res)

        if action == "divert":
            if m.status != "BOARDED" or m.assigned_ship_id != sid:
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": f"manifest_not_boarded:{m.status}", "http_status": 409})
            if not dock_st:
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": "must_be_docked_to_divert", "http_status": 400})
            if dock_st == m.dest_station_id:
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": "already_at_destination_use_disembark", "http_status": 400})
            reason_s = str(payload.get("reason") or "operational_diversion").strip()[:80]
            # Refund 35% of escrowed fare for diversion inconvenience; remaining 65% stays escrowed for rescue completion!
            divert_refund = int(round(m.escrow_minor * 0.35))
            refunded = self._refund_escrow(m, divert_refund, tag="diversion", epoch_ns=now_ns)
            m.status = "DIVERTED"
            passenger_watch.close_watch(self, sid, m, now_ns)
            m.diverted_station_id = dock_st
            m.current_station_id = dock_st
            m.divert_reason = reason_s
            m.assigned_ship_id = None
            m.revision += 1
            m.updated_ns = now_ns
            self._sync_ship_passenger_mass(sid)
            res = {
                "ok": True,
                "action": action,
                "manifest": m.to_dict(now_ns=now_ns),
                "refunded_minor": refunded,
                "remaining_escrow_minor": m.escrow_minor,
                "ship_passengers": self.build_ship_view(sid),
            }
            if self.on_mutated:
                self.on_mutated(sid)
            return self._store_idempotent(pid, cid_k, dig, res)

        if action == "rescue":
            if m.status != "DIVERTED":
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": f"manifest_not_diverted:{m.status}", "http_status": 409})
            if not dock_st or dock_st != str(m.diverted_station_id or ""):
                return self._store_idempotent(pid, cid_k, dig, {
                    "ok": False,
                    "reason": "must_be_docked_at_diverted_station",
                    "diverted_station_id": m.diverted_station_id,
                    "http_status": 400,
                })
            if self.boarded_passenger_count(sid) + m.pax_count > berths:
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": "insufficient_hab_berths", "http_status": 409})
            # Transfers the EXACT SAME manifest_id onto the rescue vessel — zero duplicate people or escrow!
            m.status = "BOARDED"
            m.assigned_ship_id = sid
            m.assigned_account_id = pid
            m.rescued_by_ship_id = sid
            m.current_station_id = None
            m.revision += 1
            m.updated_ns = now_ns
            self._sync_ship_passenger_mass(sid)
            res = {"ok": True, "action": action, "manifest": m.to_dict(now_ns=now_ns), "ship_passengers": self.build_ship_view(sid)}
            if self.on_mutated:
                self.on_mutated(sid)
            return self._store_idempotent(pid, cid_k, dig, res)

        if action == "cancel":
            if m.status == "BOARDED":
                if m.assigned_ship_id != sid:
                    return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": "not_assigned_ship", "http_status": 403})
                if not dock_st:
                    return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": "cannot_cancel_passengers_in_space", "http_status": 400})
                m.current_station_id = dock_st
            elif m.status == "ACCEPTED":
                if m.assigned_ship_id != sid:
                    return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": "not_assigned_ship", "http_status": 403})
            elif m.status == "DIVERTED":
                pass
            else:
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": f"cannot_cancel_status:{m.status}", "http_status": 409})

            refunded = self._refund_escrow(m, m.escrow_minor, tag="cancel", epoch_ns=now_ns)
            m.status = "REFUNDED"
            passenger_watch.close_watch(self, sid, m, now_ns)
            m.assigned_ship_id = None
            m.revision += 1
            m.updated_ns = now_ns
            self._sync_ship_passenger_mass(sid)
            self.ensure_scheduled_services(now_ns)
            res = {"ok": True, "action": action, "manifest": m.to_dict(now_ns=now_ns), "refunded_minor": refunded, "ship_passengers": self.build_ship_view(sid)}
            if self.on_mutated:
                self.on_mutated(sid)
            return self._store_idempotent(pid, cid_k, dig, res)

        return {"ok": False, "reason": f"unsupported_passenger_action:{action}", "http_status": 400}

    def on_ship_destroyed(self, ship_id: str, epoch_ns: int, reason: str) -> None:
        sid = str(ship_id)
        for m in self.manifests.values():
            if m.assigned_ship_id != sid:
                continue
            if m.status in ("ACCEPTED", "BOARDED"):
                self._refund_escrow(m, m.escrow_minor, tag="ship_lost", epoch_ns=epoch_ns)
                m.status = "LOST"
                passenger_watch.close_watch(self, sid, m, int(epoch_ns))
                m.assigned_ship_id = None
                m.divert_reason = f"ship_destroyed:{reason}"
                m.revision += 1
                m.updated_ns = int(epoch_ns)

    def advance_to(self, target_ns: int) -> list[dict[str, Any]]:
        for manifest_id, (_, _, until_ns) in tuple(self.civilian_holds.items()):
            if target_ns >= until_ns:
                del self.civilian_holds[manifest_id]
        t_ns = int(target_ns)
        if self.world is None:
            self.last_step_ns = max(self.last_step_ns, t_ns)
            return []
        if not self.manifests:
            self.ensure_scheduled_services(t_ns)
        if t_ns <= self.last_step_ns:
            return []
        dt_s = (t_ns - self.last_step_ns) / float(NS_PER_SECOND)
        self.last_step_ns = t_ns
        if passenger_watch.offer_meals(self, t_ns) and self.on_mutated:
            self.on_mutated(None)
        events: list[dict[str, Any]] = []

        # Track sustained high-G comfort exposure for boarded passengers using class-specific G-limits
        for m in self.manifests.values():
            if m.status != "BOARDED" or not m.assigned_ship_id:
                continue
            node = self.world.scheduler.nodes.get(m.assigned_ship_id)
            if node is None:
                continue
            g_now = float(getattr(node.engineering, "last_accel_g", 0.0))
            g_limit = float(CABIN_CLASS_COMFORT_G.get(str(m.cabin_class), COMFORT_G_LIMIT))
            if g_now > g_limit:
                m.high_g_exposure_s += dt_s
                if m.high_g_exposure_s >= 30.0 and m.comfort_penalty_minor == 0:
                    pen_frac = float(CABIN_CLASS_COMFORT_PENALTY_FRAC.get(str(m.cabin_class), 0.10))
                    m.comfort_penalty_minor = int(round(m.fare_minor * pen_frac))
                    events.append({
                        "kind": "passenger_high_g_warning",
                        "manifest_id": m.manifest_id,
                        "ship_id": m.assigned_ship_id,
                        "cabin_class": m.cabin_class,
                        "comfort_g_limit": g_limit,
                        "accel_g": round(g_now, 2),
                        "epoch_ns": t_ns,
                    })
        return events

    def build_services_board(self, *, station_id: str | None = None) -> dict[str, Any]:
        now_ns = int(self.world.runtime.clock.sim_time_ns) if self.world is not None else 0
        self.ensure_scheduled_services(now_ns)
        st_f = str(station_id or "").strip()
        rows: list[dict[str, Any]] = []
        for m in sorted(self.manifests.values(), key=lambda x: (x.created_ns, x.manifest_id)):
            if m.status not in ("OFFERED", "DIVERTED"):
                continue
            if st_f and m.current_station_id != st_f and m.origin_station_id != st_f and m.diverted_station_id != st_f:
                continue
            rows.append(m.to_dict(now_ns=now_ns))
        arrivals = list(self.station_arrivals.get(st_f, ())) if st_f else [
            item for arr in self.station_arrivals.values() for item in arr[-4:]
        ]
        return {
            "ok": True,
            "station_id": st_f or None,
            "services": rows,
            "recent_arrivals": arrivals[-12:],
        }

    def _manifest_route_view(self, manifest: PassengerManifest, now_ns: int) -> dict[str, Any]:
        view = manifest.to_dict(now_ns=now_ns)
        if manifest.scheduled_arrival_ns > 0:
            view["window_remaining_s"] = round(max(0, manifest.scheduled_arrival_ns - now_ns) / NS_PER_SECOND, 1)
        if self.world is not None:
            stations = self.world.catalogue.stations
            origin = stations.get(manifest.origin_station_id)
            dest = stations.get(manifest.dest_station_id)
            if origin is not None and dest is not None:
                view["route_pace"] = "Local job" if origin.parent_body_id == dest.parent_body_id else "Async voyage"
        view["window_reason"] = "Arrive by the published schedule to avoid a late fare deduction."
        return view

    def build_ship_view(self, ship_id: str) -> dict[str, Any]:
        sid = str(ship_id)
        now_ns = int(self.world.runtime.clock.sim_time_ns) if self.world is not None else 0
        self.ensure_scheduled_services(now_ns)
        berths = self.ship_hab_berths(sid)
        cabin_cls = self.ship_cabin_class(sid)
        boarded_n = self.boarded_passenger_count(sid)
        committed_n = self.committed_passenger_count(sid)
        node = self.world.scheduler.nodes.get(sid) if self.world is not None else None
        dock_st = str(node.docked_station_id or "") if (node is not None and node.fidelity == "DOCKED") else ""
        active = [
            self._manifest_route_view(m, now_ns)
            for m in sorted(self.manifests.values(), key=lambda x: (x.created_ns, x.manifest_id))
            if m.assigned_ship_id == sid and m.status in ("ACCEPTED", "BOARDED")
        ]
        diverted_here = [
            m.to_dict(now_ns=now_ns)
            for m in sorted(self.manifests.values(), key=lambda x: (x.created_ns, x.manifest_id))
            if m.status == "DIVERTED" and (not dock_st or m.diverted_station_id == dock_st)
        ]
        offered_here = [
            self._manifest_route_view(m, now_ns)
            for m in sorted(self.manifests.values(), key=lambda x: (x.created_ns, x.manifest_id))
            if m.status == "OFFERED" and (not dock_st or m.origin_station_id == dock_st)
        ]
        watch_brief = passenger_watch.watch_brief(self, sid) if node is not None else None
        watch_candidate = None
        if watch_brief is None:
            watch_candidate = next((
                {"manifest_id": m["manifest_id"], "title": m["title"]}
                for m in active if m["kind"] == "WORKER_ROTATION" and m["status"] == "BOARDED"
                and not m["watch_opened"] and m["dest_station_id"] != dock_st
            ), None)
            if watch_candidate is None and node is not None and node.fidelity != "DESTROYED":
                watch_candidate = passenger_watch.freight_candidate(self, sid, dock_st)
        return {
            "ok": True,
            "ship_id": sid,
            "hab_berths": berths,
            "watch_brief": watch_brief,
            "watch_candidate": watch_candidate,
            "watch_quiet_mode": bool(self.ship_watch_quiet_mode.get(sid, False)),
            "cabin_class": cabin_cls,
            "cabin_class_label": CABIN_CLASS_LABELS.get(cabin_cls, "2nd Class (Standard)"),
            "comfort_g_limit": float(CABIN_CLASS_COMFORT_G.get(cabin_cls, COMFORT_G_LIMIT)),
            "boarded_pax": boarded_n,
            "committed_pax": committed_n,
            "free_berths": max(0, berths - committed_n),
            "passenger_mass_kg": round(boarded_n * PASSENGER_MASS_KG_PER_PAX, 1),
            "docked_station_id": dock_st or None,
            "active_manifests": active,
            "diverted_rescues": diverted_here,
            "available_services": offered_here,
            "station_arrivals": list(self.station_arrivals.get(dock_st, ()))[-6:] if dock_st else [],
        }

    def ship_passenger_summary_compact(self, ship_id: str) -> dict[str, Any]:
        sid = str(ship_id)
        berths = self.ship_hab_berths(sid)
        cabin_cls = self.ship_cabin_class(sid)
        boarded = self.boarded_passenger_count(sid)
        active = [m for m in self.manifests.values() if m.assigned_ship_id == sid and m.status in ("ACCEPTED", "BOARDED")]
        lead = active[0] if active else None
        diverted_cnt = sum(1 for m in self.manifests.values() if m.status == "DIVERTED")
        return {
            "hab_berths": berths,
            "cabin_class": cabin_cls,
            "cabin_class_label": CABIN_CLASS_LABELS.get(cabin_cls, "2nd Class (Standard)"),
            "comfort_g_limit": float(CABIN_CLASS_COMFORT_G.get(cabin_cls, COMFORT_G_LIMIT)),
            "boarded_pax": boarded,
            "free_berths": max(0, berths - self.committed_passenger_count(sid)),
            "active_count": len(active),
            "lead_title": lead.title if lead else "",
            "lead_status": lead.status if lead else "IDLE",
            "lead_dest": lead.dest_station_id if lead else "",
            "diverted_rescues_count": diverted_cnt,
        }

    def export_state(self) -> dict[str, Any]:
        return {
            "last_step_ns": int(self.last_step_ns),
            "seq": int(self._seq),
            "manifests": [self.manifests[k].to_dict() for k in sorted(self.manifests.keys())],
            "station_arrivals": {k: list(v[-20:]) for k, v in sorted(self.station_arrivals.items())},
            "civilian_holds": self.civilian_holds,
            "watch_briefs": passenger_watch.export_briefs(self.watch_briefs),
            "ship_watch_quiet_mode": {k: bool(v) for k, v in sorted(self.ship_watch_quiet_mode.items())},
            "opened_freight_watches": sorted(self.opened_freight_watches),
            "command_cache": {
                f"{k[0]}::{k[1]}": [v[0], v[1]] for k, v in sorted(self._command_cache.items())
            },
        }

    def restore_state(self, saved: dict[str, Any]) -> None:
        if not isinstance(saved, dict):
            return
        self.last_step_ns = int(saved.get("last_step_ns", 0))
        self._seq = int(saved.get("seq", 0))
        self.manifests = {
            str(m["manifest_id"]): PassengerManifest.from_dict(m)
            for m in saved.get("manifests", ())
            if isinstance(m, dict) and m.get("manifest_id")
        }
        self.opened_freight_watches = set(saved.get("opened_freight_watches", ()))
        self.ship_watch_quiet_mode = {
            str(k): bool(v) for k, v in (saved.get("ship_watch_quiet_mode") or {}).items()
        }
        self.watch_briefs = passenger_watch.restore_briefs(saved.get("watch_briefs", {}), self.manifests)
        self.civilian_holds = {mid: (str(a), str(s), int(until))
                               for mid, (a, s, until) in saved.get("civilian_holds", {}).items()}
        self.station_arrivals = {
            str(k): [dict(x) for x in v if isinstance(x, dict)]
            for k, v in (saved.get("station_arrivals") or {}).items()
            if isinstance(v, list)
        }
        self._command_cache = {}
        for k, pair in (saved.get("command_cache") or {}).items():
            if "::" in str(k) and isinstance(pair, list) and len(pair) == 2:
                pid, cid = str(k).split("::", 1)
                self._command_cache[(pid, cid)] = (str(pair[0]), dict(pair[1]))
        # Re-sync passenger wet mass on restored ships
        if self.world is not None:
            for sid in self.world.scheduler.nodes:
                self._sync_ship_passenger_mass(sid)
