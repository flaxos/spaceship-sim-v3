"""Authoritative Persistent Universe Crew, Watches, Provisions & Ship Maintenance (Living Sol Phase 2 · ADR-164).

Owns:
- Named civilian crew rosters per player ship (roles, skills, daily wages, watch rotations,
  fatigue, rest, health, medical care, and lawful civilian task delegation that always yields
  to human seat claims).
- Provisions consumption (potable water, rations, medical packs) and O2 draw scaled to total
  souls aboard (crew + optional passenger count callback for Phase 4).
- Operational wear inspection, engineering practice tradeoffs (CONSERVATIVE / BALANCED / OVERDRIVE),
  and timed dockyard maintenance work orders backed by atomically reserved finite station spares
  (`machine_parts_kg`, `filtration_spares_kg`, `repair_units`).
- Conflict-free multi-crew authority: atomic `(ship_id, subsystem)` work-order locking,
  idempotent `command_id` replay protection, preserved work/parts/owner across undock & restart,
  and exact-once zero-sum payroll and maintenance billing reconciled in `PhysicalTradeEngine`.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
import hashlib
import json
import math
from typing import Any, Callable
import uuid

from .clock import NS_PER_SECOND
from .trade import CURRENCY_MINOR_PER_CR, MINOR_PER_UNIT

CREW_OPS_CONFIG_KEY = "_pu_crew_ops_state"

VALID_CREW_ROLES = ("PILOT", "ENGINEER", "MEDIC", "DECKHAND", "MARINE", "SCIENCE")
VALID_WATCH_SLOTS = ("ALPHA", "BETA", "GAMMA", "REST")
VALID_ENGINEERING_PRACTICES = ("CONSERVATIVE", "BALANCED", "OVERDRIVE")
VALID_LAWFUL_TASKS = ("routine_inspection", "thermal_watch", "provisions_watch", "maintenance_assist")
VALID_MAINT_SUBSYSTEMS = ("drive", "reactor", "rcs", "life_support", "hull_overhaul")

DAY_NS = 86_400 * NS_PER_SECOND
PROVISION_WATER_KG_PER_DAY = 2.5
PROVISION_FOOD_KG_PER_DAY = 1.2
HOUR_NS = 3_600 * NS_PER_SECOND

# Watch windows (UTC / sim hour of day)
_WATCH_WINDOWS: dict[str, tuple[int, int]] = {
    "ALPHA": (0, 8),
    "BETA": (8, 16),
    "GAMMA": (16, 24),
}

# Maintenance subsystem bill of materials (per 100% wear overhaul; scaled proportionally with minimum floor)
_MAINT_SPEC: dict[str, dict[str, Any]] = {
    "drive": {
        "label": "Main Drive Assembly",
        "wear_field": "drive_wear",
        "base_work_s": 5_400.0,
        "min_work_s": 900.0,
        "parts_kg": {"machine_parts_kg": 40.0, "repair_units": 2.0},
        "labor_minor_per_full": 18_000,
    },
    "reactor": {
        "label": "Reactor & Thermal Loop",
        "wear_field": "reactor_wear",
        "base_work_s": 7_200.0,
        "min_work_s": 1_200.0,
        "parts_kg": {"machine_parts_kg": 35.0, "filtration_spares_kg": 15.0},
        "labor_minor_per_full": 22_000,
    },
    "rcs": {
        "label": "RCS Thruster Manifolds",
        "wear_field": "rcs_wear",
        "base_work_s": 3_600.0,
        "min_work_s": 600.0,
        "parts_kg": {"machine_parts_kg": 18.0, "filtration_spares_kg": 10.0},
        "labor_minor_per_full": 11_000,
    },
    "life_support": {
        "label": "Life-Support Scrubbers & Water Loop",
        "wear_field": "life_support_wear",
        "base_work_s": 3_600.0,
        "min_work_s": 600.0,
        "parts_kg": {"filtration_spares_kg": 24.0},
        "labor_minor_per_full": 10_000,
    },
    "hull_overhaul": {
        "label": "Hull & Structural Overhaul",
        "wear_field": "hull_integrity",
        "base_work_s": 6_000.0,
        "min_work_s": 900.0,
        "parts_kg": {"repair_units": 6.0, "machine_parts_kg": 20.0},
        "labor_minor_per_full": 20_000,
    },
}

_RELIEF_CANDIDATE_NAMES: tuple[tuple[str, str, float, int, str], ...] = (
    ("Nadia Okonkwo", "ENGINEER", 0.84, 3_600, "ALPHA"),
    ("Devon Halvorsen", "PILOT", 0.80, 3_400, "BETA"),
    ("Priya Nair", "MEDIC", 0.86, 3_200, "GAMMA"),
    ("Jules Moreau", "DECKHAND", 0.72, 2_400, "ALPHA"),
    ("Hana Al-Mansoor", "ENGINEER", 0.78, 3_100, "BETA"),
    ("Kieran Bell", "PILOT", 0.75, 2_900, "GAMMA"),
    ("Tessa Lindqvist", "MEDIC", 0.81, 3_000, "ALPHA"),
    ("Mateo Rojas", "DECKHAND", 0.74, 2_500, "BETA"),
    ("Sgt. Malik Vance", "MARINE", 0.85, 3_800, "ALPHA"),
    ("Dr. Evelyn Chen", "SCIENCE", 0.88, 3_900, "BETA"),
    ("Cpl. Soren Diaz", "MARINE", 0.79, 3_300, "GAMMA"),
    ("Dr. Amir Koury", "SCIENCE", 0.83, 3_500, "ALPHA"),
)


def ambient_radiation_msv_per_hr(body_id: str, radial_distance_m: float) -> float:
    """Physical planetary radiation-belt dose rate (mSv/hr) by parent body and orbital radius."""
    bid = str(body_id or "").lower()
    r = max(1_000.0, float(radial_distance_m))
    if bid in ("jupiter", "io", "europa", "ganymede", "callisto"):
        if bid == "io":
            return 34.0
        if bid == "europa":
            return 22.0
        if bid == "ganymede":
            return 6.5
        if bid == "callisto":
            return 1.2
        r_j = 71_492_000.0
        ratio = r / r_j
        if ratio <= 15.0:
            return round(max(1.5, 36.0 * math.exp(-max(0.0, ratio - 4.0) / 4.2)), 3)
        return 0.6
    if bid in ("saturn", "enceladus", "tethys", "dione", "rhea", "titan"):
        if bid in ("enceladus", "tethys", "dione"):
            return 4.5
        if bid == "titan":
            return 0.45
        r_s = 60_268_000.0
        ratio = r / r_s
        if ratio <= 8.0:
            return round(max(0.5, 8.5 * math.exp(-max(0.0, ratio - 2.0) / 2.8)), 3)
        return 0.35
    return 0.08


def _canonical_digest(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


@dataclass
class CrewMember:
    crew_id: str
    name: str
    role: str = "DECKHAND"
    skill: float = 0.75
    daily_wage_minor: int = 2_800
    watch_slot: str = "ALPHA"
    status: str = "ON_WATCH"  # ON_WATCH | RESTING | MEDICAL_LEAVE
    fatigue: float = 0.12
    health: float = 1.0
    delegated_tasks: list[str] = field(default_factory=list)
    shift_hours: float = 0.0
    last_wage_day: int = 0
    hired_station_id: str = "ceres_low_depot"

    def to_dict(self) -> dict[str, Any]:
        return {
            "crew_id": self.crew_id,
            "name": self.name,
            "role": self.role,
            "skill": round(float(self.skill), 3),
            "daily_wage_minor": int(self.daily_wage_minor),
            "daily_wage_cr": round(int(self.daily_wage_minor) / float(CURRENCY_MINOR_PER_CR), 2),
            "watch_slot": self.watch_slot,
            "status": self.status,
            "fatigue": round(float(self.fatigue), 4),
            "health": round(float(self.health), 4),
            "delegated_tasks": list(self.delegated_tasks),
            "shift_hours": round(float(self.shift_hours), 2),
            "last_wage_day": int(self.last_wage_day),
            "hired_station_id": self.hired_station_id,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "CrewMember":
        return cls(
            crew_id=str(d["crew_id"]),
            name=str(d.get("name", "Crew Member")),
            role=str(d.get("role", "DECKHAND")).upper(),
            skill=float(d.get("skill", 0.75)),
            daily_wage_minor=int(d.get("daily_wage_minor", 2_800)),
            watch_slot=str(d.get("watch_slot", "ALPHA")).upper(),
            status=str(d.get("status", "ON_WATCH")).upper(),
            fatigue=max(0.0, min(1.0, float(d.get("fatigue", 0.12)))),
            health=max(0.0, min(1.0, float(d.get("health", 1.0)))),
            delegated_tasks=[str(t) for t in d.get("delegated_tasks", ()) if str(t) in VALID_LAWFUL_TASKS],
            shift_hours=float(d.get("shift_hours", 0.0)),
            last_wage_day=int(d.get("last_wage_day", 0)),
            hired_station_id=str(d.get("hired_station_id", "ceres_low_depot")),
        )


@dataclass
class MaintenanceWorkOrder:
    order_id: str
    ship_id: str
    station_id: str
    subsystem: str
    status: str = "IN_PROGRESS"  # IN_PROGRESS | PAUSED | COMPLETED | CANCELLED
    created_by_account_id: str = "acc_captain"
    assigned_crew_id: str | None = None
    required_work_s: float = 1_800.0
    work_done_s: float = 0.0
    reserved_parts_minor: dict[str, int] = field(default_factory=dict)
    labor_fee_minor: int = 5_000
    pause_reason: str | None = None
    created_ns: int = 0
    updated_ns: int = 0
    completed_ns: int | None = None
    revision: int = 1

    def to_dict(self) -> dict[str, Any]:
        req_s = max(1.0, float(self.required_work_s))
        pct = min(100.0, max(0.0, 100.0 * float(self.work_done_s) / req_s))
        rem_s = max(0.0, float(self.required_work_s) - float(self.work_done_s))
        return {
            "order_id": self.order_id,
            "ship_id": self.ship_id,
            "station_id": self.station_id,
            "subsystem": self.subsystem,
            "subsystem_label": str(_MAINT_SPEC.get(self.subsystem, {}).get("label", self.subsystem)),
            "status": self.status,
            "created_by_account_id": self.created_by_account_id,
            "assigned_crew_id": self.assigned_crew_id,
            "required_work_s": round(float(self.required_work_s), 1),
            "work_done_s": round(float(self.work_done_s), 1),
            "remaining_work_s": round(rem_s, 1),
            "progress_pct": round(pct, 1),
            "reserved_parts_minor": {k: int(v) for k, v in sorted(self.reserved_parts_minor.items())},
            "reserved_parts_kg": {k: round(int(v) / float(MINOR_PER_UNIT), 2) for k, v in sorted(self.reserved_parts_minor.items())},
            "labor_fee_minor": int(self.labor_fee_minor),
            "labor_fee_cr": round(int(self.labor_fee_minor) / float(CURRENCY_MINOR_PER_CR), 2),
            "pause_reason": self.pause_reason,
            "created_ns": int(self.created_ns),
            "updated_ns": int(self.updated_ns),
            "completed_ns": int(self.completed_ns) if self.completed_ns is not None else None,
            "revision": int(self.revision),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "MaintenanceWorkOrder":
        return cls(
            order_id=str(d["order_id"]),
            ship_id=str(d["ship_id"]),
            station_id=str(d["station_id"]),
            subsystem=str(d["subsystem"]).lower(),
            status=str(d.get("status", "IN_PROGRESS")).upper(),
            created_by_account_id=str(d.get("created_by_account_id", "acc_captain")),
            assigned_crew_id=d.get("assigned_crew_id"),
            required_work_s=float(d.get("required_work_s", 1_800.0)),
            work_done_s=float(d.get("work_done_s", 0.0)),
            reserved_parts_minor={str(k): int(v) for k, v in (d.get("reserved_parts_minor") or {}).items()},
            labor_fee_minor=int(d.get("labor_fee_minor", 5_000)),
            pause_reason=d.get("pause_reason"),
            created_ns=int(d.get("created_ns", 0)),
            updated_ns=int(d.get("updated_ns", 0)),
            completed_ns=int(d["completed_ns"]) if d.get("completed_ns") is not None else None,
            revision=int(d.get("revision", 1)),
        )


class CrewAndMaintenanceDirector:
    """Authoritative ship crew, watch rotation, provisions, inspection & dockyard maintenance director."""

    def __init__(
        self,
        *,
        world: Any = None,
        on_mutated: Callable[[str | None], None] | None = None,
    ) -> None:
        self.world = world
        self.on_mutated = on_mutated
        self.rosters: dict[str, list[CrewMember]] = {}
        self.work_orders: dict[str, MaintenanceWorkOrder] = {}
        self.last_inspection_ns: dict[str, int] = {}
        self.last_inspection_findings: dict[str, list[str]] = {}
        self.wages_paid_minor_total: dict[str, int] = {}
        self.unpaid_wage_arrears_minor: dict[str, int] = {}
        self.last_step_ns: int = 0
        self._seq: int = 0
        self._command_cache: dict[tuple[str, str], tuple[str, dict[str, Any]]] = {}
        self.passenger_count_fn: Callable[[str], int] | None = None
        self.passenger_provisions_equiv_fn: Callable[[str], float] | None = None
        self.payer_wallet_fn: Callable[[str, str], str] | None = None
        self.expense_hook_fn: Callable[[str, str, int, str, int], None] | None = None

    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

    def _is_player_ship(self, ship_id: str) -> bool:
        if self.world is None:
            return not str(ship_id).startswith("npc_")
        node = self.world.scheduler.nodes.get(str(ship_id))
        if node is None:
            return False
        if getattr(node, "is_background_logistics", False) or str(ship_id).startswith("npc_"):
            return False
        rec = self.world.runtime.registry.get(str(ship_id))
        if rec is None or rec.kind != "SHIP":
            return False
        owner = str(rec.owner_account_id or "")
        return bool(owner) and not owner.startswith("npc_") and not owner.startswith("sys_")

    def _ship_owner_account(self, ship_id: str, fallback: str = "acc_captain") -> str:
        if self.world is not None:
            rec = self.world.runtime.registry.get(str(ship_id))
            if rec is not None and rec.owner_account_id:
                return str(rec.owner_account_id)
        return str(fallback or "acc_captain")

    def _resolve_payer_wallet(self, ship_id: str, account_id: str) -> str:
        if self.payer_wallet_fn is not None:
            wid = self.payer_wallet_fn(str(ship_id), str(account_id))
            if wid:
                return wid
        return self.world.trade.account_wallet_id(str(account_id))

    def _record_expense_hook(self, ship_id: str, category: str, amount_minor: int, memo: str, epoch_ns: int) -> None:
        if self.expense_hook_fn is not None and int(amount_minor) > 0:
            self.expense_hook_fn(str(ship_id), str(category), int(amount_minor), str(memo), int(epoch_ns))

    def ensure_ship_roster(self, ship_id: str, *, now_ns: int = 0) -> list[CrewMember]:
        sid = str(ship_id)
        if sid not in self.rosters:
            cur_day = int(max(0, int(now_ns)) // DAY_NS)
            self.rosters[sid] = [
                CrewMember(
                    crew_id=f"crew_{sid}_eng01",
                    name="Maren Sato",
                    role="ENGINEER",
                    skill=0.80,
                    daily_wage_minor=3_200,
                    watch_slot="ALPHA",
                    status="ON_WATCH",
                    fatigue=0.10,
                    health=1.0,
                    delegated_tasks=["routine_inspection", "thermal_watch", "maintenance_assist"],
                    last_wage_day=cur_day,
                ),
                CrewMember(
                    crew_id=f"crew_{sid}_deck01",
                    name="Tomasz Kowalski",
                    role="DECKHAND",
                    skill=0.72,
                    daily_wage_minor=2_400,
                    watch_slot="BETA",
                    status="RESTING",
                    fatigue=0.08,
                    health=1.0,
                    delegated_tasks=["provisions_watch"],
                    last_wage_day=cur_day,
                ),
            ]
        return self.rosters[sid]

    def total_souls_aboard(self, ship_id: str) -> int:
        sid = str(ship_id)
        roster = self.rosters.get(sid) or []
        crew_cnt = max(1, len(roster) + 1)  # captain + hired crew
        pax_cnt = int(self.passenger_count_fn(sid)) if self.passenger_count_fn is not None else 0
        return max(1, crew_cnt + max(0, pax_cnt))

    def _ship_fitted_hull(self, ship_id: str) -> dict[str, Any]:
        from ..hulls.loadouts import apply_loadout_to_hull
        from ..hulls.schema import load_hull

        if self.world is None:
            return {}
        rec = self.world.runtime.registry.get(str(ship_id))
        sys_o = getattr(getattr(rec, "actor", None), "systems", None) if rec is not None else None
        hid = str(getattr(sys_o, "hull_id", "lab_courier")) if sys_o is not None else "lab_courier"
        lid = str(getattr(sys_o, "loadout_id", "standard")) if sys_o is not None else "standard"
        try:
            return apply_loadout_to_hull(load_hull(hid), lid)
        except Exception:
            return {}

    def ship_min_crew(self, ship_id: str) -> int:
        from ..hulls.schema import hull_min_crew

        fitted = self._ship_fitted_hull(ship_id)
        return hull_min_crew(fitted) if fitted else 2

    def ship_science_lab_tier(self, ship_id: str) -> int:
        fitted = self._ship_fitted_hull(ship_id)
        return max(0, int(fitted.get("science_lab_tier", 0))) if fitted else 0

    def crew_readiness_for_ship(self, ship_id: str) -> dict[str, Any]:
        sid = str(ship_id)
        roster = self.rosters.get(sid) or []
        min_c = self.ship_min_crew(sid)
        active_crew = 1 + sum(1 for c in roster if c.status != "MEDICAL_LEAVE" and float(c.health) >= 0.45)
        shortfall = max(0, min_c - active_crew)
        readiness = 1.0 if shortfall == 0 else max(0.55, round(active_crew / float(max(1, min_c)), 3))
        marines = sum(1 for c in roster if c.role == "MARINE" and c.status != "MEDICAL_LEAVE")
        scientists = sum(1 for c in roster if c.role == "SCIENCE" and c.status != "MEDICAL_LEAVE")
        return {
            "min_crew": min_c,
            "active_crew": active_crew,
            "crew_shortfall": shortfall,
            "readiness": readiness,
            "status": "FULL_COMPLEMENT" if shortfall == 0 else "UNDERCREWED",
            "marines_aboard": marines,
            "scientists_aboard": scientists,
        }

    def station_crew_pool(self, station_id: str) -> dict[str, Any]:
        sid = str(station_id)
        if self.world is None or sid not in self.world.catalogue.stations:
            return {"ok": False, "reason": "unknown_station", "http_status": 404}
        st = self.world.catalogue.stations[sid]
        if not st.public_visible:
            return {"ok": False, "reason": "unknown_station", "http_status": 404}
        h = int(hashlib.sha256(sid.encode("utf-8")).hexdigest()[:8], 16)
        hired_names = {c.name for members in self.rosters.values() for c in members}
        cands: list[dict[str, Any]] = []
        for idx in range(6):
            name, role, skill, wage_m, wslot = _RELIEF_CANDIDATE_NAMES[(h + idx) % len(_RELIEF_CANDIDATE_NAMES)]
            cand_id = f"cand_{sid[:10]}_{idx + 1}"
            cands.append({
                "candidate_id": cand_id,
                "name": name,
                "role": role,
                "skill": skill,
                "daily_wage_minor": wage_m,
                "daily_wage_cr": round(wage_m / float(CURRENCY_MINOR_PER_CR), 2),
                "signing_fee_minor": wage_m,
                "signing_fee_cr": round(wage_m / float(CURRENCY_MINOR_PER_CR), 2),
                "watch_slot": wslot,
                "available": name not in hired_names,
            })
        return {
            "ok": True,
            "station_id": sid,
            "station_name": st.name,
            "candidates": cands,
        }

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
                # Keep cache bounded deterministically
                oldest = next(iter(self._command_cache))
                self._command_cache.pop(oldest, None)
        return result

    def _human_holds_seat(self, ship_id: str, seat: str) -> bool:
        if self.world is None:
            return False
        rec = self.world.runtime.registry.get(str(ship_id))
        if rec is None or rec.actor is None or not hasattr(rec.actor, "pilot"):
            return False
        return bool(rec.actor.pilot.seats.get(str(seat)))

    def on_ship_undocked(self, ship_id: str, epoch_ns: int) -> None:
        """Pause any active dockyard maintenance work orders cleanly on undock, preserving work & parts."""
        sid = str(ship_id)
        changed = False
        for wo in self.work_orders.values():
            if wo.ship_id == sid and wo.status == "IN_PROGRESS":
                wo.status = "PAUSED"
                wo.pause_reason = "undocked"
                wo.updated_ns = int(epoch_ns)
                wo.revision += 1
                changed = True
        if changed and self.on_mutated:
            self.on_mutated(sid)

    def _compute_inspection_findings(self, ship_id: str, eng: Any) -> list[str]:
        findings: list[str] = []
        if float(getattr(eng, "drive_wear", 0.0)) >= 0.25:
            findings.append(f"Main drive wear at {float(eng.drive_wear) * 100:.0f}% — schedule drive overhaul at a stocked yard.")
        if float(getattr(eng, "reactor_wear", 0.0)) >= 0.25:
            findings.append(f"Reactor thermal loop wear at {float(eng.reactor_wear) * 100:.0f}% — thermal margin narrowing.")
        if float(getattr(eng, "rcs_wear", 0.0)) >= 0.25:
            findings.append(f"RCS thruster manifold wear at {float(eng.rcs_wear) * 100:.0f}%.")
        if float(getattr(eng, "life_support_wear", 0.0)) >= 0.25:
            findings.append(f"Life-support scrubbers at {float(eng.life_support_wear) * 100:.0f}% wear — replacement filters advised.")
        if float(getattr(eng, "water_kg", 0.0)) < 25.0 or float(getattr(eng, "food_kg", 0.0)) < 20.0:
            findings.append("Low crew provisions — resupply potable water and rations at next berth.")
        if float(getattr(eng, "medical_kg", 0.0)) < 5.0:
            findings.append("Medical locker running low.")
        if float(getattr(eng, "hull_integrity", 1.0)) < 0.95:
            findings.append(f"Hull integrity at {float(eng.hull_integrity) * 100:.0f}% — structural repair needed.")
        if not findings:
            findings.append("All inspected drive, reactor, RCS, and life-support systems within service limits.")
        return findings

    def _maintenance_speed_mult(self, ship_id: str) -> float:
        roster = self.rosters.get(str(ship_id)) or []
        best_bonus = 0.0
        for cm in roster:
            if cm.status == "MEDICAL_LEAVE" or cm.fatigue >= 0.90:
                continue
            if cm.role == "ENGINEER" or "maintenance_assist" in cm.delegated_tasks:
                eff = float(cm.skill) * (1.0 - 0.5 * float(cm.fatigue))
                bonus = (0.35 if cm.role == "ENGINEER" else 0.15) * eff
                best_bonus = max(best_bonus, bonus)
        return 1.0 + best_bonus

    def _complete_work_order(self, wo: MaintenanceWorkOrder, epoch_ns: int) -> dict[str, Any]:
        node = self.world.scheduler.nodes.get(wo.ship_id) if self.world is not None else None
        spec = _MAINT_SPEC.get(wo.subsystem, {})
        # Consume atomically reserved parts from station inventory hold
        if self.world is not None and hasattr(self.world.trade, "consume_maintenance_parts"):
            self.world.trade.consume_maintenance_parts(
                order_id=wo.order_id,
                ship_id=wo.ship_id,
                epoch_ns=int(epoch_ns),
                reason=f"maintenance_overhaul:{wo.subsystem}",
            )
        # Settle labor fee exactly once (best-effort if payer short -> arrears; zero negative balances)
        paid_minor = 0
        if self.world is not None and wo.labor_fee_minor > 0:
            owner_acc = self._ship_owner_account(wo.ship_id, wo.created_by_account_id)
            payer_wid = self._resolve_payer_wallet(wo.ship_id, owner_acc)
            st_wid = f"wallet_station_{wo.station_id}"
            self.world.trade.ensure_wallet(st_wid, owner_entity_id=wo.station_id)
            sref = f"maint_labor:{self.world.trade.universe_id}:{wo.order_id}"
            ok_pay, _ = self.world.trade._transfer_money(
                debit_wallet_id=payer_wid,
                credit_wallet_id=st_wid,
                amount_minor=wo.labor_fee_minor,
                settlement_ref=sref,
                reason=f"maintenance_labor:{wo.subsystem}",
                epoch_ns=int(epoch_ns),
            )
            if ok_pay:
                paid_minor = wo.labor_fee_minor
                self._record_expense_hook(wo.ship_id, "MAINTENANCE", paid_minor, f"{spec.get('label', wo.subsystem)} overhaul", int(epoch_ns))
                self.world.trade.custody_receipts[sref] = {
                    "receipt_id": f"mrcpt_{wo.order_id}",
                    "settlement_ref": sref,
                    "kind": "MAINTENANCE_OVERHAUL",
                    "ship_id": wo.ship_id,
                    "station_id": wo.station_id,
                    "account_id": owner_acc,
                    "subsystem": wo.subsystem,
                    "cost_minor": paid_minor,
                    "cost_cr": round(paid_minor / float(CURRENCY_MINOR_PER_CR), 2),
                    "epoch_ns": int(epoch_ns),
                }

        # Apply physical overhaul restoration on ship engineering state
        if node is not None:
            eng = node.engineering
            wf = spec.get("wear_field")
            if wf == "hull_integrity":
                eng.hull_integrity = 1.0
                eng.o2_leak_kg_s = 0.0
                eng.structural_fatigue = 0.0
            elif wf and hasattr(eng, wf):
                setattr(eng, wf, 0.0)
                if wo.subsystem == "drive":
                    eng.structural_fatigue = 0.0
            eng.wear = round(
                0.45 * float(getattr(eng, "drive_wear", 0.0))
                + 0.25 * float(getattr(eng, "reactor_wear", 0.0))
                + 0.15 * float(getattr(eng, "rcs_wear", 0.0))
                + 0.15 * float(getattr(eng, "life_support_wear", 0.0)),
                6,
            )
            if wo.subsystem == "reactor":
                eng.thermal_tripped = False
            self.last_inspection_ns[wo.ship_id] = int(epoch_ns)
            self.last_inspection_findings[wo.ship_id] = self._compute_inspection_findings(wo.ship_id, eng)

        wo.work_done_s = float(wo.required_work_s)
        wo.status = "COMPLETED"
        wo.pause_reason = None
        wo.completed_ns = int(epoch_ns)
        wo.updated_ns = int(epoch_ns)
        wo.revision += 1
        return {
            "kind": "maintenance_order_completed",
            "order_id": wo.order_id,
            "ship_id": wo.ship_id,
            "station_id": wo.station_id,
            "subsystem": wo.subsystem,
            "labor_paid_minor": paid_minor,
            "epoch_ns": int(epoch_ns),
        }

    def advance_to(self, target_ns: int) -> list[dict[str, Any]]:
        """Advance crew watches, fatigue, provisions, daily payroll, delegated checks & dockyard repairs."""
        t_ns = int(target_ns)
        if self.world is None:
            self.last_step_ns = max(self.last_step_ns, t_ns)
            return []
        if t_ns <= self.last_step_ns:
            return []
        prev_ns = int(self.last_step_ns)
        dt_s = (t_ns - prev_ns) / float(NS_PER_SECOND)
        self.last_step_ns = t_ns
        if dt_s <= 0.0:
            return []

        events: list[dict[str, Any]] = []
        dt_hours = dt_s / 3_600.0
        dt_days = dt_s / 86_400.0
        cur_hour = int((t_ns // HOUR_NS) % 24)
        cur_day = int(t_ns // DAY_NS)

        # 1. Step player ships' crew watches, provisions, fatigue, lawful delegation & daily wages
        for sid in sorted(self.world.scheduler.nodes.keys()):
            if not self._is_player_ship(sid):
                continue
            node = self.world.scheduler.nodes[sid]
            if node.fidelity == "DESTROYED" or node.engineering.destroyed:
                continue
            roster = self.ensure_ship_roster(sid, now_ns=prev_ns)
            eng = node.engineering
            docked = node.fidelity == "DOCKED" and bool(node.docked_station_id)
            souls = self.total_souls_aboard(sid)

            # Scale O2 consumption realistically by total souls aboard (~0.864 kg/soul/day)
            eng.o2_consumption_kg_s = round(max(1, souls) * 0.00001, 8)

            # Consume finite water & rations only when undocked or actively crewed (docked ships draw shore umbilical when stocked!)
            if not docked:
                crew_only = max(1, len(roster) + 1)
                pax_equiv = (
                    float(self.passenger_provisions_equiv_fn(sid))
                    if self.passenger_provisions_equiv_fn is not None
                    else float(max(0, souls - crew_only))
                )
                prov_souls = float(crew_only) + max(0.0, pax_equiv)
                water_need = prov_souls * PROVISION_WATER_KG_PER_DAY * dt_days
                food_need = prov_souls * PROVISION_FOOD_KG_PER_DAY * dt_days
                eng.water_kg = max(0.0, round(float(eng.water_kg) - water_need, 4))
                eng.food_kg = max(0.0, round(float(eng.food_kg) - food_need, 4))

            provisions_short = (float(eng.water_kg) <= 0.5) or (float(eng.food_kg) <= 0.5)
            has_medic = any(
                cm.role == "MEDIC" and cm.status != "MEDICAL_LEAVE" and cm.fatigue < 0.85
                for cm in roster
            )
            readiness_info = self.crew_readiness_for_ship(sid)
            shortfall_frac = float(readiness_info["crew_shortfall"]) / float(max(1, int(readiness_info["min_crew"])))
            undercrew_fatigue_mult = 1.0 + 0.35 * shortfall_frac

            # Accumulate physical radiation belt dose when undocked (shielded by science lab tier)
            if not docked:
                r_dist = math.sqrt(sum(float(x) * float(x) for x in node.position_m))
                raw_rate = ambient_radiation_msv_per_hr(node.primary_body_id, r_dist)
                lab_tier = self.ship_science_lab_tier(sid)
                shield_mult = max(0.35, 1.0 - 0.275 * min(3, lab_tier))
                eng.radiation_dose_msv = round(
                    max(0.0, float(getattr(eng, "radiation_dose_msv", 0.0)) + raw_rate * shield_mult * dt_hours),
                    3,
                )
            elif float(getattr(eng, "radiation_dose_msv", 0.0)) > 0.0:
                eng.radiation_dose_msv = round(max(0.0, float(eng.radiation_dose_msv) - 12.0 * dt_hours), 3)
            rad_high = float(getattr(eng, "radiation_dose_msv", 0.0)) >= 120.0

            for cm in roster:
                # Watch schedule resolution
                if cm.health < 0.45:
                    cm.status = "MEDICAL_LEAVE"
                elif cm.watch_slot == "REST":
                    cm.status = "RESTING"
                else:
                    h_start, h_end = _WATCH_WINDOWS.get(cm.watch_slot, (0, 8))
                    cm.status = "ON_WATCH" if (h_start <= cur_hour < h_end) else "RESTING"

                # Fatigue & health evolution
                if cm.status == "ON_WATCH":
                    g_stress = max(0.0, float(getattr(eng, "last_accel_g", 0.0)) - 1.0) * 0.08
                    prov_pen = 0.03 if provisions_short else 0.0
                    fat_rate = (0.042 + g_stress + prov_pen) * (1.15 - 0.30 * float(cm.skill)) * undercrew_fatigue_mult
                    cm.fatigue = min(1.0, max(0.0, cm.fatigue + fat_rate * dt_hours))
                    cm.shift_hours += dt_hours
                else:
                    rest_rate = (0.085 if docked else 0.055) * (0.5 if provisions_short else 1.0)
                    cm.fatigue = max(0.0, cm.fatigue - rest_rate * dt_hours)

                # Medical / health evolution (including Jovian/Saturnian radiation belt exposure)
                if provisions_short or cm.fatigue >= 0.92 or float(eng.o2_kg) <= 0.5 or rad_high:
                    dmg_rate = 0.022 if rad_high else 0.015
                    cm.health = max(0.05, cm.health - dmg_rate * dt_hours)
                    if rad_high and has_medic and float(eng.medical_kg) >= 0.3:
                        med_draw = min(float(eng.medical_kg), 0.35 * dt_hours)
                        eng.medical_kg = max(0.0, round(float(eng.medical_kg) - med_draw, 4))
                        eng.radiation_dose_msv = round(max(0.0, float(eng.radiation_dose_msv) - 18.0 * dt_hours), 3)
                elif cm.health < 1.0 and (docked or (has_medic and float(eng.medical_kg) >= 0.2)):
                    heal = (0.06 if docked else 0.04) * dt_hours
                    if not docked and heal > 0.0:
                        med_use = min(float(eng.medical_kg), heal * 1.2)
                        eng.medical_kg = max(0.0, round(float(eng.medical_kg) - med_use, 4))
                    cm.health = min(1.0, cm.health + heal)
                    if cm.health >= 0.70 and cm.status == "MEDICAL_LEAVE":
                        cm.status = "RESTING"

                # Lawful civilian delegation (strictly yields if human holds Engineering seat!)
                if cm.status != "MEDICAL_LEAVE" and cm.fatigue < 0.85:
                    if "thermal_watch" in cm.delegated_tasks and not self._human_holds_seat(sid, "engineering"):
                        if not eng.radiator_deployed and float(eng.temp_k) >= float(eng.t_warn_k) - 120.0:
                            eng.radiator_deployed = True
                            events.append({
                                "kind": "crew_delegated_thermal_watch",
                                "ship_id": sid,
                                "crew_id": cm.crew_id,
                                "crew_name": cm.name,
                                "action": "extended_radiators",
                                "epoch_ns": t_ns,
                            })
                    if "routine_inspection" in cm.delegated_tasks:
                        last_insp = int(self.last_inspection_ns.get(sid, -1))
                        if last_insp < 0 or (t_ns - last_insp) >= 12 * HOUR_NS:
                            self.last_inspection_ns[sid] = t_ns
                            self.last_inspection_findings[sid] = self._compute_inspection_findings(sid, eng)

                # Exact-once daily payroll settlement (zero-sum transfer into station or sink wallet)
                if cur_day > int(cm.last_wage_day) and cm.daily_wage_minor > 0:
                    owner_acc = self._ship_owner_account(sid)
                    payer_wid = self._resolve_payer_wallet(sid, owner_acc)
                    sink_st = node.docked_station_id or cm.hired_station_id
                    if sink_st and sink_st in self.world.catalogue.stations:
                        cred_wid = f"wallet_station_{sink_st}"
                        self.world.trade.ensure_wallet(cred_wid, owner_entity_id=sink_st)
                    else:
                        cred_wid = "wallet_mint_sink"
                        self.world.trade.ensure_wallet(cred_wid)
                    for pay_day in range(int(cm.last_wage_day) + 1, cur_day + 1):
                        sref = f"crew_wage:{self.world.trade.universe_id}:{sid}:{cm.crew_id}:day{pay_day}"
                        ok_w, err_w = self.world.trade._transfer_money(
                            debit_wallet_id=payer_wid,
                            credit_wallet_id=cred_wid,
                            amount_minor=cm.daily_wage_minor,
                            settlement_ref=sref,
                            reason=f"crew_wage:{cm.crew_id}",
                            epoch_ns=t_ns,
                        )
                        if ok_w and err_w != "already_settled":
                            self.wages_paid_minor_total[sid] = self.wages_paid_minor_total.get(sid, 0) + cm.daily_wage_minor
                            self._record_expense_hook(sid, "WAGES", cm.daily_wage_minor, f"Daily crew wage: {cm.name}", t_ns)
                        elif not ok_w:
                            self.unpaid_wage_arrears_minor[sid] = self.unpaid_wage_arrears_minor.get(sid, 0) + cm.daily_wage_minor
                            events.append({
                                "kind": "crew_wage_arrears",
                                "ship_id": sid,
                                "crew_id": cm.crew_id,
                                "amount_minor": cm.daily_wage_minor,
                                "epoch_ns": t_ns,
                            })
                    cm.last_wage_day = cur_day

        # 2. Advance active docked maintenance work orders
        for wo in sorted(self.work_orders.values(), key=lambda o: o.order_id):
            if wo.status != "IN_PROGRESS":
                continue
            node = self.world.scheduler.nodes.get(wo.ship_id)
            if node is None or node.fidelity == "DESTROYED" or node.engineering.destroyed:
                wo.status = "PAUSED"
                wo.pause_reason = "ship_unavailable"
                wo.updated_ns = t_ns
                wo.revision += 1
                continue
            if node.fidelity != "DOCKED" or node.docked_station_id != wo.station_id:
                wo.status = "PAUSED"
                wo.pause_reason = "undocked"
                wo.updated_ns = t_ns
                wo.revision += 1
                continue
            speed = self._maintenance_speed_mult(wo.ship_id) * float(self.crew_readiness_for_ship(wo.ship_id)["readiness"])
            wo.work_done_s = min(float(wo.required_work_s), float(wo.work_done_s) + dt_s * speed)
            wo.updated_ns = t_ns
            if wo.work_done_s >= float(wo.required_work_s) - 1e-6:
                events.append(self._complete_work_order(wo, t_ns))

        return events

    def get_ship_state(self, ship_id: str) -> dict[str, Any]:
        sid = str(ship_id)
        if self.world is None or sid not in self.world.scheduler.nodes:
            return {"ok": False, "reason": "unknown_ship", "http_status": 404}
        node = self.world.scheduler.nodes[sid]
        eng = node.engineering
        now_ns = int(self.world.runtime.clock.sim_time_ns)
        roster = self.ensure_ship_roster(sid, now_ns=now_ns) if self._is_player_ship(sid) else []
        orders = [
            wo.to_dict()
            for wo in sorted(self.work_orders.values(), key=lambda o: (o.created_ns, o.order_id))
            if wo.ship_id == sid
        ]
        active_orders = [o for o in orders if o["status"] in ("IN_PROGRESS", "PAUSED")]
        findings = self.last_inspection_findings.get(sid) or self._compute_inspection_findings(sid, eng)
        souls = self.total_souls_aboard(sid)
        daily_wage_m = sum(int(c.daily_wage_minor) for c in roster)
        wear_map = {
            "overall": round(float(eng.wear), 4),
            "drive": round(float(getattr(eng, "drive_wear", 0.0)), 4),
            "reactor": round(float(getattr(eng, "reactor_wear", 0.0)), 4),
            "rcs": round(float(getattr(eng, "rcs_wear", 0.0)), 4),
            "life_support": round(float(getattr(eng, "life_support_wear", 0.0)), 4),
            "operating_hours": round(float(getattr(eng, "operating_hours", 0.0)), 2),
            "thermal_stress_hours": round(float(getattr(eng, "thermal_stress_hours", 0.0)), 2),
            "high_g_hours": round(float(getattr(eng, "high_g_hours", 0.0)), 2),
            "structural_fatigue": round(float(getattr(eng, "structural_fatigue", 0.0)), 4),
        }
        readiness = self.crew_readiness_for_ship(sid)
        return {
            "ok": True,
            "ship_id": sid,
            "docked_station_id": node.docked_station_id,
            "souls_aboard": souls,
            "crew_readiness": readiness,
            "radiation_dose_msv": round(float(getattr(eng, "radiation_dose_msv", 0.0)), 2),
            "fusion_pellets_kg": round(float(getattr(eng, "fusion_pellets_kg", 12.0)), 3),
            "fusion_pellets_cap_kg": round(float(getattr(eng, "fusion_pellets_cap_kg", 12.0)), 3),
            "engineering_practice": str(getattr(eng, "engineering_practice", "BALANCED")),
            "provisions": {
                "water_kg": round(float(eng.water_kg), 2),
                "water_cap_kg": round(float(getattr(eng, "water_cap_kg", 150.0)), 2),
                "food_kg": round(float(eng.food_kg), 2),
                "food_cap_kg": round(float(getattr(eng, "food_cap_kg", 120.0)), 2),
                "medical_kg": round(float(getattr(eng, "medical_kg", 20.0)), 2),
                "medical_cap_kg": round(float(getattr(eng, "medical_cap_kg", 30.0)), 2),
                "o2_kg": round(float(eng.o2_kg), 2),
                "o2_cap_kg": round(float(eng.o2_cap_kg), 2),
                "days_water_remaining": round(float(eng.water_kg) / max(0.1, souls * 2.5), 1),
                "days_food_remaining": round(float(eng.food_kg) / max(0.1, souls * 1.2), 1),
            },
            "wear": wear_map,
            "inspection": {
                "last_inspection_ns": int(self.last_inspection_ns.get(sid, 0)),
                "findings": list(findings),
            },
            "payroll": {
                "daily_wage_minor": daily_wage_m,
                "daily_wage_cr": round(daily_wage_m / float(CURRENCY_MINOR_PER_CR), 2),
                "wages_paid_total_minor": int(self.wages_paid_minor_total.get(sid, 0)),
                "arrears_minor": int(self.unpaid_wage_arrears_minor.get(sid, 0)),
            },
            "crew": [c.to_dict() for c in roster],
            "work_orders": orders,
            "active_work_order_count": len(active_orders),
        }

    def ship_summary_compact(self, ship_id: str) -> dict[str, Any]:
        """Compact Wire v4 / ship-state summary (< 260 B) for cockpit HUD & Android Service deck."""
        sid = str(ship_id)
        if self.world is None or sid not in self.world.scheduler.nodes:
            return {}
        eng = self.world.scheduler.nodes[sid].engineering
        roster = self.rosters.get(sid) or []
        active_wos = [
            wo for wo in self.work_orders.values()
            if wo.ship_id == sid and wo.status in ("IN_PROGRESS", "PAUSED")
        ]
        max_fat = max((float(c.fatigue) for c in roster), default=0.0)
        readiness = self.crew_readiness_for_ship(sid)
        return {
            "crew_count": len(roster),
            "souls_aboard": self.total_souls_aboard(sid),
            "min_crew": int(readiness["min_crew"]),
            "crew_shortfall": int(readiness["crew_shortfall"]),
            "readiness": float(readiness["readiness"]),
            "max_fatigue": round(max_fat, 2),
            "practice": str(getattr(eng, "engineering_practice", "BALANCED")),
            "drive_wear": round(float(getattr(eng, "drive_wear", 0.0)), 3),
            "reactor_wear": round(float(getattr(eng, "reactor_wear", 0.0)), 3),
            "life_support_wear": round(float(getattr(eng, "life_support_wear", 0.0)), 3),
            "structural_fatigue": round(float(getattr(eng, "structural_fatigue", 0.0)), 3),
            "radiation_dose_msv": round(float(getattr(eng, "radiation_dose_msv", 0.0)), 1),
            "fusion_pellets_kg": round(float(getattr(eng, "fusion_pellets_kg", 12.0)), 2),
            "water_kg": round(float(eng.water_kg), 1),
            "food_kg": round(float(eng.food_kg), 1),
            "medical_kg": round(float(getattr(eng, "medical_kg", 20.0)), 1),
            "active_orders": [
                {"order_id": wo.order_id, "subsystem": wo.subsystem, "status": wo.status, "progress_pct": wo.to_dict()["progress_pct"]}
                for wo in active_wos[:3]
            ],
        }

    def handle_action(
        self,
        *,
        ship_id: str,
        principal_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        """Execute an authorized crew, watch, provisions, inspection, practice, or maintenance action."""
        sid = str(ship_id)
        pid = str(principal_id)
        if self.world is None or sid not in self.world.scheduler.nodes:
            return {"ok": False, "reason": "unknown_ship", "http_status": 404}
        node = self.world.scheduler.nodes[sid]
        if node.fidelity == "DESTROYED" or node.engineering.destroyed:
            return {"ok": False, "reason": "ship_destroyed", "http_status": 409}

        action = str(payload.get("action", "")).strip().lower()
        cmd_id = payload.get("command_id")
        idem_body = {"ship_id": sid, "action": action, **{k: v for k, v in payload.items() if k != "command_id"}}
        cid_k, dig, replay = self._check_idempotent(pid, str(cmd_id) if cmd_id else None, idem_body)
        if replay is not None:
            return replay

        now_ns = int(self.world.runtime.clock.sim_time_ns)
        eng = node.engineering
        roster = self.ensure_ship_roster(sid, now_ns=now_ns)

        # RBAC checks: engineering/maintenance vs crew management
        is_owner = self._ship_owner_account(sid) == pid or self.world.auth.is_admin(pid)
        can_eng = is_owner or self.world.auth.can_claim_seat(pid, sid, "engineering")
        can_cmd = is_owner or self.world.auth.can_claim_seat(pid, sid, "command") or self.world.auth.can_claim_seat(pid, sid, "helm")

        if action == "set_practice":
            if not can_eng:
                return {"ok": False, "reason": "engineering_role_required", "http_status": 403}
            practice = str(payload.get("practice", "BALANCED")).strip().upper()
            if practice not in VALID_ENGINEERING_PRACTICES:
                return {"ok": False, "reason": "invalid_engineering_practice", "http_status": 400}
            eng.engineering_practice = practice
            res = {"ok": True, "action": action, "ship_id": sid, "engineering_practice": practice}
            if self.on_mutated:
                self.on_mutated(sid)
            return self._store_idempotent(pid, cid_k, dig, res)

        if action == "inspect":
            if not can_eng:
                return {"ok": False, "reason": "engineering_role_required", "http_status": 403}
            findings = self._compute_inspection_findings(sid, eng)
            self.last_inspection_ns[sid] = now_ns
            self.last_inspection_findings[sid] = findings
            res = {
                "ok": True,
                "action": action,
                "ship_id": sid,
                "inspected_ns": now_ns,
                "findings": findings,
                "wear": self.get_ship_state(sid)["wear"],
            }
            if self.on_mutated:
                self.on_mutated(sid)
            return self._store_idempotent(pid, cid_k, dig, res)

        if action == "resupply_provisions":
            if not can_eng and not can_cmd:
                return {"ok": False, "reason": "crew_role_required", "http_status": 403}
            if node.fidelity != "DOCKED" or not node.docked_station_id:
                return {"ok": False, "reason": "must_be_docked", "http_status": 400}
            st_id = str(node.docked_station_id)
            owner_acc = self._ship_owner_account(sid, pid)
            payer_wid = self._resolve_payer_wallet(sid, owner_acc)
            st_wid = f"wallet_station_{st_id}"
            self.world.trade.ensure_wallet(st_wid, owner_entity_id=st_id)
            targets = (
                ("potable_water_kg", "water_kg", float(getattr(eng, "water_cap_kg", 150.0))),
                ("rations_kg", "food_kg", float(getattr(eng, "food_cap_kg", 120.0))),
                ("medical_kg", "medical_kg", float(getattr(eng, "medical_cap_kg", 30.0))),
            )
            bought: dict[str, float] = {}
            total_cost_m = 0
            for comm, attr, cap_kg in targets:
                cur_kg = float(getattr(eng, attr, 0.0))
                need_kg = max(0.0, cap_kg - cur_kg)
                if need_kg < 0.5:
                    continue
                avail_m = self.world.trade.available_stock_minor(st_id, comm)
                if avail_m <= 0:
                    continue
                take_m = min(avail_m, int(round(need_kg * MINOR_PER_UNIT)))
                if take_m <= 0:
                    continue
                price_m = self.world.trade.unit_price_minor(st_id, comm)
                cost_m = (take_m * price_m) // MINOR_PER_UNIT
                if cost_m > int(self.world.trade.wallets[payer_wid]["balance_minor"]):
                    continue
                if cost_m > 0:
                    sref = f"provisions:{self.world.trade.universe_id}:{st_id}:{sid}:{comm}:{self._next_seq()}"
                    ok_m, _ = self.world.trade._transfer_money(
                        debit_wallet_id=payer_wid,
                        credit_wallet_id=st_wid,
                        amount_minor=cost_m,
                        settlement_ref=sref,
                        reason=f"resupply_provisions:{comm}",
                        epoch_ns=now_ns,
                    )
                    if not ok_m:
                        continue
                slot = self.world.trade.inventory[(st_id, comm)]
                slot.quantity_minor = max(0, slot.quantity_minor - take_m)
                self.world.trade.service_consumed_minor[comm] = self.world.trade.service_consumed_minor.get(comm, 0) + take_m
                self.world.trade._record_commodity_move(
                    movement_id=f"prov_{uuid.uuid4().hex[:10]}",
                    commodity_id=comm,
                    source_entity_id=st_id,
                    dest_entity_id=sid,
                    quantity_minor=take_m,
                    reason="resupply_provisions",
                    epoch_ns=now_ns,
                )
                add_kg = take_m / float(MINOR_PER_UNIT)
                setattr(eng, attr, round(min(cap_kg, cur_kg + add_kg), 3))
                bought[comm] = round(add_kg, 2)
                total_cost_m += cost_m
            self.world.trade._dirty_sql = True
            if total_cost_m > 0:
                self._record_expense_hook(sid, "PROVISIONS", total_cost_m, f"Provisions resupply at {st_id}", now_ns)
            res = {
                "ok": True,
                "action": action,
                "ship_id": sid,
                "station_id": st_id,
                "resupplied_kg": bought,
                "cost_minor": total_cost_m,
                "cost_cr": round(total_cost_m / float(CURRENCY_MINOR_PER_CR), 2),
                "provisions": self.get_ship_state(sid)["provisions"],
            }
            if self.on_mutated:
                self.on_mutated(sid)
            return self._store_idempotent(pid, cid_k, dig, res)

        if action == "set_watch":
            if not can_cmd and not can_eng:
                return {"ok": False, "reason": "crew_role_required", "http_status": 403}
            cid_crew = str(payload.get("crew_id", "")).strip()
            slot = str(payload.get("watch_slot", "ALPHA")).strip().upper()
            if slot not in VALID_WATCH_SLOTS:
                return {"ok": False, "reason": "invalid_watch_slot", "http_status": 400}
            member = next((c for c in roster if c.crew_id == cid_crew), None)
            if member is None:
                return {"ok": False, "reason": "unknown_crew_member", "http_status": 404}
            member.watch_slot = slot
            if slot == "REST":
                member.status = "RESTING"
            res = {"ok": True, "action": action, "ship_id": sid, "crew_member": member.to_dict()}
            if self.on_mutated:
                self.on_mutated(sid)
            return self._store_idempotent(pid, cid_k, dig, res)

        if action == "delegate_task":
            if not can_cmd and not can_eng:
                return {"ok": False, "reason": "crew_role_required", "http_status": 403}
            cid_crew = str(payload.get("crew_id", "")).strip()
            task = str(payload.get("task", "")).strip().lower()
            enable = bool(payload.get("enabled", True))
            if task not in VALID_LAWFUL_TASKS:
                return {"ok": False, "reason": "invalid_or_unlawful_task", "http_status": 400}
            member = next((c for c in roster if c.crew_id == cid_crew), None)
            if member is None:
                return {"ok": False, "reason": "unknown_crew_member", "http_status": 404}
            if enable and task not in member.delegated_tasks:
                member.delegated_tasks.append(task)
            elif not enable and task in member.delegated_tasks:
                member.delegated_tasks.remove(task)
            res = {"ok": True, "action": action, "ship_id": sid, "crew_member": member.to_dict()}
            if self.on_mutated:
                self.on_mutated(sid)
            return self._store_idempotent(pid, cid_k, dig, res)

        if action == "decontaminate_crew":
            if not can_cmd and not can_eng:
                return {"ok": False, "reason": "crew_role_required", "http_status": 403}
            cur_rad = float(getattr(eng, "radiation_dose_msv", 0.0))
            if cur_rad <= 0.1:
                return self._store_idempotent(pid, cid_k, dig, {
                    "ok": True,
                    "action": action,
                    "ship_id": sid,
                    "radiation_dose_msv": 0.0,
                    "scrubbed_msv": 0.0,
                    "note": "No significant radiation dose aboard.",
                })
            docked_st = str(node.docked_station_id or "") if node.fidelity == "DOCKED" else ""
            cost_minor = 0
            if docked_st:
                payer_wid = self._resolve_payer_wallet(sid, pid)
                st_wid = f"wallet_station_{docked_st}"
                self.world.trade.ensure_wallet(st_wid, owner_entity_id=docked_st)
                fee = 5_000  # 50 Cr station medbay anti-rad chelation
                sref = f"rad_decon:{self.world.trade.universe_id}:{sid}:{self._next_seq()}"
                ok_p, err_p = self.world.trade._transfer_money(
                    debit_wallet_id=payer_wid,
                    credit_wallet_id=st_wid,
                    amount_minor=fee,
                    settlement_ref=sref,
                    reason="crew_radiation_decontamination",
                    epoch_ns=now_ns,
                )
                if not ok_p:
                    return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": err_p or "insufficient_funds", "http_status": 400})
                cost_minor = fee
                self._record_expense_hook(sid, "PROVISIONS", fee, f"Medbay radiation treatment at {docked_st}", now_ns)
                scrubbed = cur_rad
                eng.radiation_dose_msv = 0.0
            else:
                if float(eng.medical_kg) < 2.0:
                    return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": "insufficient_medical_supplies", "required_kg": 2.0, "http_status": 409})
                eng.medical_kg = max(0.0, round(float(eng.medical_kg) - 2.0, 4))
                scrubbed = min(cur_rad, 120.0)
                eng.radiation_dose_msv = round(max(0.0, cur_rad - scrubbed), 3)
            for cm in roster:
                cm.health = min(1.0, cm.health + 0.12)
                if cm.health >= 0.70 and cm.status == "MEDICAL_LEAVE":
                    cm.status = "RESTING"
            res = {
                "ok": True,
                "action": action,
                "ship_id": sid,
                "scrubbed_msv": round(scrubbed, 2),
                "radiation_dose_msv": round(float(eng.radiation_dose_msv), 2),
                "medical_kg": round(float(eng.medical_kg), 2),
                "cost_minor": cost_minor,
            }
            if self.on_mutated:
                self.on_mutated(sid)
            return self._store_idempotent(pid, cid_k, dig, res)

        if action == "treat_crew":
            if not can_cmd and not can_eng:
                return {"ok": False, "reason": "crew_role_required", "http_status": 403}
            cid_crew = str(payload.get("crew_id", "")).strip()
            member = next((c for c in roster if c.crew_id == cid_crew), None)
            if member is None:
                return {"ok": False, "reason": "unknown_crew_member", "http_status": 404}
            if float(getattr(eng, "medical_kg", 0.0)) < 1.0:
                return {"ok": False, "reason": "insufficient_medical_supplies", "http_status": 400}
            eng.medical_kg = max(0.0, round(float(eng.medical_kg) - 1.0, 3))
            member.health = min(1.0, round(member.health + 0.35, 3))
            member.fatigue = max(0.0, round(member.fatigue - 0.20, 3))
            if member.health >= 0.70 and member.status == "MEDICAL_LEAVE":
                member.status = "RESTING"
            res = {"ok": True, "action": action, "ship_id": sid, "crew_member": member.to_dict(), "medical_kg": eng.medical_kg}
            if self.on_mutated:
                self.on_mutated(sid)
            return self._store_idempotent(pid, cid_k, dig, res)

        if action == "hire_crew":
            if not can_cmd:
                return {"ok": False, "reason": "command_role_required", "http_status": 403}
            if node.fidelity != "DOCKED" or not node.docked_station_id:
                return {"ok": False, "reason": "must_be_docked", "http_status": 400}
            if len(roster) >= 6:
                return {"ok": False, "reason": "crew_roster_full", "http_status": 400}
            st_id = str(node.docked_station_id)
            pool = self.station_crew_pool(st_id)
            cand_id = str(payload.get("candidate_id", "")).strip()
            cand = next((c for c in pool.get("candidates", ()) if c["candidate_id"] == cand_id), None)
            if cand is None:
                return {"ok": False, "reason": "unknown_crew_candidate", "http_status": 404}
            if not cand["available"]:
                return {"ok": False, "reason": "crew_candidate_already_hired", "http_status": 409}
            fee_m = int(cand["signing_fee_minor"])
            owner_acc = self._ship_owner_account(sid, pid)
            payer_wid = self._resolve_payer_wallet(sid, owner_acc)
            st_wid = f"wallet_station_{st_id}"
            self.world.trade.ensure_wallet(st_wid, owner_entity_id=st_id)
            sref = f"hire_crew:{self.world.trade.universe_id}:{sid}:{cand_id}:{self._next_seq()}"
            ok_pay, err_pay = self.world.trade._transfer_money(
                debit_wallet_id=payer_wid,
                credit_wallet_id=st_wid,
                amount_minor=fee_m,
                settlement_ref=sref,
                reason=f"hire_crew:{cand['name']}",
                epoch_ns=now_ns,
            )
            if not ok_pay:
                return {"ok": False, "reason": err_pay or "insufficient_funds", "http_status": 400}
            self._record_expense_hook(sid, "WAGES", fee_m, f"Crew signing fee: {cand['name']}", now_ns)
            default_tasks = ["routine_inspection", "thermal_watch", "maintenance_assist"] if cand["role"] == "ENGINEER" else (
                ["provisions_watch"] if cand["role"] in ("DECKHAND", "MEDIC") else []
            )
            cm = CrewMember(
                crew_id=f"crew_{sid}_{self._next_seq():04d}",
                name=str(cand["name"]),
                role=str(cand["role"]),
                skill=float(cand["skill"]),
                daily_wage_minor=int(cand["daily_wage_minor"]),
                watch_slot=str(cand["watch_slot"]),
                status="RESTING",
                fatigue=0.05,
                health=1.0,
                delegated_tasks=default_tasks,
                last_wage_day=int(now_ns // DAY_NS),
                hired_station_id=st_id,
            )
            roster.append(cm)
            res = {"ok": True, "action": action, "ship_id": sid, "crew_member": cm.to_dict(), "signing_fee_minor": fee_m}
            if self.on_mutated:
                self.on_mutated(sid)
            return self._store_idempotent(pid, cid_k, dig, res)

        if action == "discharge_crew":
            if not can_cmd:
                return {"ok": False, "reason": "command_role_required", "http_status": 403}
            if node.fidelity != "DOCKED" or not node.docked_station_id:
                return {"ok": False, "reason": "must_be_docked", "http_status": 400}
            cid_crew = str(payload.get("crew_id", "")).strip()
            idx = next((i for i, c in enumerate(roster) if c.crew_id == cid_crew), None)
            if idx is None:
                return {"ok": False, "reason": "unknown_crew_member", "http_status": 404}
            removed = roster.pop(idx)
            res = {"ok": True, "action": action, "ship_id": sid, "discharged_crew_id": removed.crew_id}
            if self.on_mutated:
                self.on_mutated(sid)
            return self._store_idempotent(pid, cid_k, dig, res)

        if action == "start_maintenance":
            if not can_eng:
                return {"ok": False, "reason": "engineering_role_required", "http_status": 403}
            if node.fidelity != "DOCKED" or not node.docked_station_id:
                return {"ok": False, "reason": "must_be_docked", "http_status": 400}
            sub = str(payload.get("subsystem", "drive")).strip().lower()
            if sub not in VALID_MAINT_SUBSYSTEMS:
                return {"ok": False, "reason": "invalid_maintenance_subsystem", "http_status": 400}
            st_id = str(node.docked_station_id)

            # Atomic per-(ship_id, subsystem) lock: prevent duplicate work orders & duplicate spare reservations!
            existing = next(
                (wo for wo in self.work_orders.values() if wo.ship_id == sid and wo.subsystem == sub and wo.status in ("IN_PROGRESS", "PAUSED")),
                None,
            )
            if existing is not None:
                return self._store_idempotent(pid, cid_k, dig, {
                    "ok": False,
                    "reason": "maintenance_already_in_progress",
                    "existing_order_id": existing.order_id,
                    "owner_account_id": existing.created_by_account_id,
                    "http_status": 409,
                })

            spec = _MAINT_SPEC[sub]
            wf = spec["wear_field"]
            severity = (1.0 - float(eng.hull_integrity)) if wf == "hull_integrity" else float(getattr(eng, wf, 0.0))
            if severity <= 0.01:
                return self._store_idempotent(pid, cid_k, dig, {
                    "ok": False, "reason": "subsystem_does_not_need_overhaul", "subsystem": sub, "http_status": 400,
                })

            scale_f = max(0.20, min(1.0, severity))
            req_work_s = max(float(spec["min_work_s"]), round(float(spec["base_work_s"]) * scale_f, 1))
            parts_minor: dict[str, int] = {}
            for p_cid, full_u in spec["parts_kg"].items():
                qty_u = max(0.5 if p_cid == "repair_units" else 2.0, round(float(full_u) * scale_f, 1))
                parts_minor[p_cid] = int(round(qty_u * MINOR_PER_UNIT))
            labor_m = max(2_000, int(round(int(spec["labor_minor_per_full"]) * scale_f)))

            oid = f"wo_{sid[:8]}_{sub[:4]}_{self._next_seq():04d}_{uuid.uuid4().hex[:4]}"
            ok_res, err_res = self.world.trade.reserve_maintenance_parts(
                order_id=oid,
                station_id=st_id,
                parts_minor=parts_minor,
            )
            if not ok_res:
                return self._store_idempotent(pid, cid_k, dig, {
                    "ok": False,
                    "reason": err_res or "station_insufficient_spares",
                    "station_id": st_id,
                    "required_parts_kg": {k: round(v / float(MINOR_PER_UNIT), 2) for k, v in parts_minor.items()},
                    "http_status": 400,
                })

            assigned_cid = str(payload.get("crew_id") or "").strip() or None
            if assigned_cid is None:
                eng_cm = next((c for c in roster if c.role == "ENGINEER" and c.status != "MEDICAL_LEAVE"), None)
                assigned_cid = eng_cm.crew_id if eng_cm is not None else None
            prep = self.world.story_arcs.civilian_contact(pid, "yard", sid, st_id, now_ns)
            if prep:
                req_work_s = round(req_work_s * 0.8, 1)
                self.world.story_arcs.use_civilian_contact(prep, oid)
            wo = MaintenanceWorkOrder(
                order_id=oid,
                ship_id=sid,
                station_id=st_id,
                subsystem=sub,
                status="IN_PROGRESS",
                created_by_account_id=pid,
                assigned_crew_id=assigned_cid,
                required_work_s=req_work_s,
                work_done_s=0.0,
                reserved_parts_minor=parts_minor,
                labor_fee_minor=labor_m,
                created_ns=now_ns,
                updated_ns=now_ns,
            )
            self.work_orders[oid] = wo
            res = self._store_idempotent(pid, cid_k, dig, {
                "ok": True, "action": action, "ship_id": sid, "work_order": wo.to_dict(),
            })
            if self.on_mutated:
                self.on_mutated(sid)
            return res

        if action == "resume_maintenance":
            if not can_eng:
                return {"ok": False, "reason": "engineering_role_required", "http_status": 403}
            oid = str(payload.get("order_id", "")).strip()
            wo = self.work_orders.get(oid)
            if wo is None or wo.ship_id != sid:
                return {"ok": False, "reason": "unknown_work_order", "http_status": 404}
            if wo.status != "PAUSED":
                return {"ok": False, "reason": f"work_order_not_paused:{wo.status}", "http_status": 400}
            if not is_owner and wo.created_by_account_id != pid:
                return {"ok": False, "reason": "work_order_owned_by_another_engineer", "http_status": 403}
            if node.fidelity != "DOCKED" or node.docked_station_id != wo.station_id:
                return {"ok": False, "reason": "must_be_docked_at_work_order_station", "station_id": wo.station_id, "http_status": 400}
            wo.status = "IN_PROGRESS"
            wo.pause_reason = None
            wo.updated_ns = now_ns
            wo.revision += 1
            res = {"ok": True, "action": action, "ship_id": sid, "work_order": wo.to_dict()}
            if self.on_mutated:
                self.on_mutated(sid)
            return self._store_idempotent(pid, cid_k, dig, res)

        if action == "cancel_maintenance":
            if not can_eng:
                return {"ok": False, "reason": "engineering_role_required", "http_status": 403}
            oid = str(payload.get("order_id", "")).strip()
            wo = self.work_orders.get(oid)
            if wo is None or wo.ship_id != sid:
                return {"ok": False, "reason": "unknown_work_order", "http_status": 404}
            if wo.status not in ("IN_PROGRESS", "PAUSED"):
                return {"ok": False, "reason": f"work_order_not_cancellable:{wo.status}", "http_status": 400}
            if not is_owner and wo.created_by_account_id != pid:
                return {"ok": False, "reason": "work_order_owned_by_another_engineer", "http_status": 403}
            self.world.trade.release_maintenance_parts(order_id=oid)
            wo.status = "CANCELLED"
            wo.pause_reason = "cancelled"
            wo.updated_ns = now_ns
            wo.revision += 1
            res = {"ok": True, "action": action, "ship_id": sid, "work_order": wo.to_dict()}
            if self.on_mutated:
                self.on_mutated(sid)
            return self._store_idempotent(pid, cid_k, dig, res)

        return {"ok": False, "reason": f"unsupported_crew_ops_action:{action}", "http_status": 400}

    def export_state(self) -> dict[str, Any]:
        return {
            "last_step_ns": int(self.last_step_ns),
            "seq": int(self._seq),
            "rosters": {
                sid: [asdict(member) for member in members]
                for sid, members in sorted(self.rosters.items())
            },
            "work_orders": [
                wo.to_dict() for _, wo in sorted(self.work_orders.items())
            ],
            "last_inspection_ns": {str(k): int(v) for k, v in sorted(self.last_inspection_ns.items())},
            "last_inspection_findings": {str(k): list(v) for k, v in sorted(self.last_inspection_findings.items())},
            "wages_paid_minor_total": {str(k): int(v) for k, v in sorted(self.wages_paid_minor_total.items())},
            "unpaid_wage_arrears_minor": {str(k): int(v) for k, v in sorted(self.unpaid_wage_arrears_minor.items())},
            "command_cache": {
                f"{k[0]}::{k[1]}": [v[0], v[1]] for k, v in sorted(self._command_cache.items())
            },
        }

    def restore_state(self, saved: dict[str, Any]) -> None:
        if not isinstance(saved, dict):
            return
        self.last_step_ns = int(saved.get("last_step_ns", 0))
        self._seq = int(saved.get("seq", 0))
        self.rosters = {
            str(sid): [CrewMember.from_dict(c) for c in clist if isinstance(c, dict)]
            for sid, clist in (saved.get("rosters") or {}).items()
            if isinstance(clist, list)
        }
        self.work_orders = {
            str(w["order_id"]): MaintenanceWorkOrder.from_dict(w)
            for w in saved.get("work_orders", ())
            if isinstance(w, dict) and w.get("order_id")
        }
        self.last_inspection_ns = {str(k): int(v) for k, v in (saved.get("last_inspection_ns") or {}).items()}
        self.last_inspection_findings = {
            str(k): [str(x) for x in v]
            for k, v in (saved.get("last_inspection_findings") or {}).items()
            if isinstance(v, list)
        }
        self.wages_paid_minor_total = {str(k): int(v) for k, v in (saved.get("wages_paid_minor_total") or {}).items()}
        self.unpaid_wage_arrears_minor = {str(k): int(v) for k, v in (saved.get("unpaid_wage_arrears_minor") or {}).items()}
        self._command_cache = {}
        for k, pair in (saved.get("command_cache") or {}).items():
            if "::" in str(k) and isinstance(pair, list) and len(pair) == 2:
                pid, cid = str(k).split("::", 1)
                self._command_cache[(pid, cid)] = (str(pair[0]), dict(pair[1]))
