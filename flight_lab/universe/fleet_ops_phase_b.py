"""Authoritative Persistent Universe Phase-B Fleet Role Systems (ADR-170).

Owns four tightly integrated, zero-sum, SQLite-persisted role gameplay loops built
on top of the 16-hull Sol fleet (ADR-169) without modifying Sol `catalogue_hash`:
1. Station Berth Size Classes (`SMALL` / `MEDIUM` / `LARGE` / `CAPITAL`) &
   co-orbital Orbital Tender Lightering shuttles (refuel water/RCS/O2/He-3,
   provisions, and spot cargo offload from `<= 2.5 km`, `<= 8.0 m/s` standoff).
2. Deep-Sol Science Survey Contracts (`kepler_research` / `survey_sensor_pod` /
   `horizon_scout`) with real range checks, `science_lab_tier` gating, radiation
   telemetry, instant `65%` radio data transmission vs `100%` physical sample return.
3. Slingshot Racing Circuits (`zephyr_racer` + Open Gauntlet) with real 3D orbital
   checkpoint gates, exact split timing, zero-sum escrowed prize pools, and a
   persistent time-trial leaderboard.
4. Armed Convoy Escort Contracts (both NPC-posted and player-issued escrowed
   escorts linking `canton_ice_hauler` / `helios_yacht` to escort warships).
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import math
from typing import Any, Callable
import uuid

from ..hulls.loadouts import apply_loadout_to_hull
from ..hulls.schema import (
    hull_sensor_range_multiplier,
    load_hull,
)
from ..motion import norm, sub
from .clock import NS_PER_SECOND
from .crew_ops import ambient_radiation_msv_per_hr
from .trade import CURRENCY_MINOR_PER_CR, MINOR_PER_UNIT

PHASE_B_CONFIG_KEY = "_pu_phase_b_fleet_ops"
PHASE_B_ESCROW_WALLET_ID = "wallet_phase_b_escrow"

BERTH_SIZE_RANK: dict[str, int] = {
    "SMALL": 1,
    "MEDIUM": 2,
    "LARGE": 3,
    "CAPITAL": 4,
}
CAPITAL_STATIONS: frozenset[str] = frozenset({
    "ceres_low_depot",
    "earth_leo_gateway",
    "earth_meo_drydock",
    "earth_leo_hub",
    "mars_ares_hub",
    "mars_deimos_dock",
    "ganymede_central_station",
    "ganymede_drydock_outer",
    "ganymede_agro_hub",
    "pallas_refinery",
    "tycho_station",
    "titan_industrial_hub",
    "saturn_titan_hub",
    "hygiea_shipyard",
})
CAPITAL_ARCHETYPES: frozenset[str] = frozenset({
    "SHIPYARD",
    "SOL_HUB",
    "AGRO_HUB",
    "CORRIDOR_HUB",
    "COMMERCIAL_HUB",
    "REGIONAL_HUB",
    "INDUSTRIAL_HUB",
    "DRYDOCK_MFG",
    "CIVIL_MILITARY_HUB",
})
LARGE_STATIONS: frozenset[str] = frozenset({
    "ceres_high_depot",
    "luna_shackleton_orbital",
    "luna_gateway",
    "mars_sync_yard",
    "venus_cloud_logistics",
    "mercury_solar_foundry",
    "vesta_salvage_yard",
    "vesta_refinery",
    "pallas_mining_hub",
    "europa_volatiles_rig",
    "europa_science_station",
    "callisto_outer_port",
    "callisto_fuel_depot",
    "jupiter_halo_depot",
    "titan_high_refinery",
    "enceladus_plume_harvest",
    "rhea_research_ring",
})
MEDIUM_ARCHETYPES: frozenset[str] = frozenset({
    "RESEARCH_OUTPOST",
    "RELAY_DEPOT",
    "DEEP_TRADE_RELAY",
    "RELAY_RESEARCH",
    "EXPLORATION_BASE",
    "ORBITAL_DEPOT",
    "VOLATILE_DEPOT",
    "RESUPPLY_DEPOT",
    "RESCUE_DEPOT",
})
SMALL_ARCHETYPES: frozenset[str] = frozenset({
    "ICE_OUTPOST",
    "FRONTIER_STATION",
    "FRONTIER_DEPOT",
    "DEEP_FRONTIER_DEPOT",
})

TENDER_MAX_RANGE_M = 2_500.0
TENDER_MAX_REL_SPEED_MPS = 8.0
TENDER_SERVICE_SURCHARGE = 0.15
TENDER_CARGO_FEE_FRAC = 0.10

SURVEY_CAP_COST_MJ = 0.8
RACE_PURSE_COOLDOWN_S = 86_400
PUBLIC_SURVEY_RESAMPLE_S = 1_800
ESCORT_FORMATION_MAX_M = 15_000.0
RACING_LIGHT_ROLES: frozenset[str] = frozenset({"racing", "recon", "scout", "courier"})


def _canonical_digest(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def station_max_berth_size_class(station: Any) -> str:
    """Deterministically derive station berth size class without mutating `catalogue_hash`."""
    sid = str(getattr(station, "station_id", "") or "").lower()
    arch = str(getattr(station, "archetype", "") or "").upper()
    ports = getattr(station, "ports", ()) or ()
    n_ports = len(ports)
    if sid in CAPITAL_STATIONS or arch in CAPITAL_ARCHETYPES:
        return "CAPITAL"
    if sid in LARGE_STATIONS:
        return "LARGE"
    if arch in SMALL_ARCHETYPES or n_ports <= 1:
        return "SMALL"
    if arch in MEDIUM_ARCHETYPES or n_ports == 2:
        return "MEDIUM"
    return "LARGE"


@dataclass
class ScienceSurveyContract:
    survey_id: str
    code: str
    title: str
    target_body_id: str
    target_deposit_id: str | None
    sponsor_station_id: str
    required_lab_tier: int = 0
    survey_range_m: float = 12_000.0
    sample_mass_kg: float = 25.0
    bounty_minor: int = 140_000
    escrow_minor: int = 0
    settled_minor: int = 0
    standing_faction: str = "tycho_union"
    status: str = "OFFERED"  # OFFERED | ACTIVE | SAMPLED | TRANSMITTED | COMPLETED | CANCELLED
    assigned_ship_id: str | None = None
    assigned_account_id: str | None = None
    private_offer: bool = False
    sampled_radiation_msv_hr: float = 0.0
    sampled_ns: int | None = None
    completed_ns: int | None = None
    revision: int = 1
    created_ns: int = 0
    updated_ns: int = 0

    def is_visible_to(self, ship_id: str, account_id: str | None) -> bool:
        return not self.private_offer or (self.assigned_ship_id, self.assigned_account_id) == (ship_id, account_id)

    def to_dict(self) -> dict[str, Any]:
        return {
            "private_offer": self.private_offer,
            "survey_id": self.survey_id,
            "code": self.code,
            "title": self.title,
            "target_body_id": self.target_body_id,
            "target_deposit_id": self.target_deposit_id,
            "sponsor_station_id": self.sponsor_station_id,
            "required_lab_tier": int(self.required_lab_tier),
            "survey_range_m": float(self.survey_range_m),
            "sample_mass_kg": float(self.sample_mass_kg),
            "bounty_minor": int(self.bounty_minor),
            "bounty_cr": round(int(self.bounty_minor) / float(CURRENCY_MINOR_PER_CR), 2),
            "transmit_payout_cr": round((int(self.bounty_minor) * 0.65) / float(CURRENCY_MINOR_PER_CR), 2),
            "escrow_minor": int(self.escrow_minor),
            "settled_minor": int(self.settled_minor),
            "standing_faction": self.standing_faction,
            "status": self.status,
            "assigned_ship_id": self.assigned_ship_id,
            "assigned_account_id": self.assigned_account_id,
            "sampled_radiation_msv_hr": round(float(self.sampled_radiation_msv_hr), 3),
            "sampled_ns": self.sampled_ns,
            "completed_ns": self.completed_ns,
            "revision": int(self.revision),
            "created_ns": int(self.created_ns),
            "updated_ns": int(self.updated_ns),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ScienceSurveyContract":
        return cls(
            survey_id=str(d["survey_id"]),
            code=str(d.get("code", "")),
            title=str(d.get("title", "Orbital Science Survey")),
            target_body_id=str(d.get("target_body_id", "ceres")),
            target_deposit_id=d.get("target_deposit_id"),
            sponsor_station_id=str(d.get("sponsor_station_id", "ceres_low_depot")),
            required_lab_tier=int(d.get("required_lab_tier", 0)),
            survey_range_m=float(d.get("survey_range_m", 12_000.0)),
            sample_mass_kg=float(d.get("sample_mass_kg", 25.0)),
            bounty_minor=int(d.get("bounty_minor", 140_000)),
            escrow_minor=int(d.get("escrow_minor", 0)),
            settled_minor=int(d.get("settled_minor", 0)),
            standing_faction=str(d.get("standing_faction", "tycho_union")),
            status=str(d.get("status", "OFFERED")).upper(),
            assigned_ship_id=d.get("assigned_ship_id"),
            assigned_account_id=d.get("assigned_account_id"),
            private_offer=bool(d.get("private_offer", False)),
            sampled_radiation_msv_hr=float(d.get("sampled_radiation_msv_hr", 0.0)),
            sampled_ns=int(d["sampled_ns"]) if d.get("sampled_ns") is not None else None,
            completed_ns=int(d["completed_ns"]) if d.get("completed_ns") is not None else None,
            revision=int(d.get("revision", 1)),
            created_ns=int(d.get("created_ns", 0)),
            updated_ns=int(d.get("updated_ns", 0)),
        )


@dataclass
class RaceGate:
    gate_index: int
    label: str
    position_bci_m: tuple[float, float, float]
    radius_m: float = 1_500.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "gate_index": int(self.gate_index),
            "label": self.label,
            "position_bci_m": [round(float(v), 2) for v in self.position_bci_m],
            "radius_m": float(self.radius_m),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "RaceGate":
        pos = d.get("position_bci_m", [0.0, 0.0, 0.0])
        return cls(
            gate_index=int(d.get("gate_index", 0)),
            label=str(d.get("label", "Gate")),
            position_bci_m=(float(pos[0]), float(pos[1]), float(pos[2])),
            radius_m=float(d.get("radius_m", 1_500.0)),
        )


@dataclass
class RaceCircuit:
    circuit_id: str
    title: str
    body_id: str
    race_class: str  # RACING_LIGHT | OPEN
    entry_fee_minor: int
    gold_payout_minor: int
    silver_payout_minor: int
    bronze_payout_minor: int
    gold_time_s: float
    silver_time_s: float
    gates: list[RaceGate] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "circuit_id": self.circuit_id,
            "title": self.title,
            "body_id": self.body_id,
            "race_class": self.race_class,
            "entry_fee_minor": int(self.entry_fee_minor),
            "entry_fee_cr": round(int(self.entry_fee_minor) / float(CURRENCY_MINOR_PER_CR), 2),
            "gold_payout_cr": round(int(self.gold_payout_minor) / float(CURRENCY_MINOR_PER_CR), 2),
            "silver_payout_cr": round(int(self.silver_payout_minor) / float(CURRENCY_MINOR_PER_CR), 2),
            "bronze_payout_cr": round(int(self.bronze_payout_minor) / float(CURRENCY_MINOR_PER_CR), 2),
            "gold_time_s": float(self.gold_time_s),
            "silver_time_s": float(self.silver_time_s),
            "purse_cooldown_s": RACE_PURSE_COOLDOWN_S,
            "gate_count": len(self.gates),
            "gates": [g.to_dict() for g in self.gates],
        }


@dataclass
class RaceRun:
    run_id: str
    circuit_id: str
    ship_id: str
    hull_id: str
    account_id: str
    status: str = "ACTIVE"  # ACTIVE | FINISHED | ABANDONED
    next_gate_index: int = 0
    started_ns: int = 0
    finished_ns: int | None = None
    split_times_s: list[float] = field(default_factory=list)
    peak_g: float = 0.0
    entry_fee_minor: int = 0
    prize_escrow_minor: int = 0
    payout_minor: int = 0
    medal: str = ""
    elapsed_s: float = 0.0
    purse_wallet_id: str | None = None

    def to_dict(self, *, now_ns: int = 0) -> dict[str, Any]:
        cur_elapsed = (
            float(self.elapsed_s)
            if self.status != "ACTIVE"
            else max(0.0, (int(now_ns) - int(self.started_ns)) / float(NS_PER_SECOND)) if now_ns > 0 else 0.0
        )
        return {
            "run_id": self.run_id,
            "circuit_id": self.circuit_id,
            "ship_id": self.ship_id,
            "hull_id": self.hull_id,
            "account_id": self.account_id,
            "status": self.status,
            "next_gate_index": int(self.next_gate_index),
            "started_ns": int(self.started_ns),
            "finished_ns": self.finished_ns,
            "split_times_s": [round(float(t), 2) for t in self.split_times_s],
            "peak_g": round(float(self.peak_g), 2),
            "entry_fee_minor": int(self.entry_fee_minor),
            "prize_escrow_minor": int(self.prize_escrow_minor),
            "payout_minor": int(self.payout_minor),
            "payout_cr": round(int(self.payout_minor) / float(CURRENCY_MINOR_PER_CR), 2),
            "medal": self.medal,
            "elapsed_s": round(cur_elapsed, 2),
            "purse_wallet_id": self.purse_wallet_id,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "RaceRun":
        return cls(
            run_id=str(d["run_id"]),
            circuit_id=str(d["circuit_id"]),
            ship_id=str(d["ship_id"]),
            hull_id=str(d.get("hull_id", "lab_courier")),
            account_id=str(d.get("account_id", "acc_captain")),
            status=str(d.get("status", "ACTIVE")).upper(),
            next_gate_index=int(d.get("next_gate_index", 0)),
            started_ns=int(d.get("started_ns", 0)),
            finished_ns=int(d["finished_ns"]) if d.get("finished_ns") is not None else None,
            split_times_s=[float(x) for x in d.get("split_times_s", ())],
            peak_g=float(d.get("peak_g", 0.0)),
            entry_fee_minor=int(d.get("entry_fee_minor", 0)),
            prize_escrow_minor=int(d.get("prize_escrow_minor", 0)),
            payout_minor=int(d.get("payout_minor", 0)),
            medal=str(d.get("medal", "")),
            elapsed_s=float(d.get("elapsed_s", 0.0)),
            purse_wallet_id=d.get("purse_wallet_id"),
        )


@dataclass
class EscortContract:
    escort_id: str
    code: str
    title: str
    issuer_kind: str  # NPC_CONVOYS | PLAYER_POSTED
    issuer_account_id: str
    issuer_wallet_id: str
    convoy_ship_id: str
    origin_station_id: str
    dest_station_id: str
    reward_minor: int
    escrow_minor: int = 0
    settled_minor: int = 0
    standing_faction: str = "coalition_navy"
    status: str = "OFFERED"  # OFFERED | ACTIVE | COMPLETED | FAILED | CANCELLED
    escort_ship_id: str | None = None
    escort_account_id: str | None = None
    in_formation_s: float = 0.0
    total_tracked_s: float = 0.0
    min_formation_s: float = 30.0
    last_distance_m: float = 0.0
    revision: int = 1
    created_ns: int = 0
    updated_ns: int = 0
    completed_ns: int | None = None

    def to_dict(self) -> dict[str, Any]:
        cov_pct = (
            100.0 * min(1.0, self.in_formation_s / max(1.0, self.total_tracked_s))
            if self.total_tracked_s > 0.0
            else 100.0
        )
        return {
            "escort_id": self.escort_id,
            "code": self.code,
            "title": self.title,
            "issuer_kind": self.issuer_kind,
            "issuer_account_id": self.issuer_account_id,
            "convoy_ship_id": self.convoy_ship_id,
            "origin_station_id": self.origin_station_id,
            "dest_station_id": self.dest_station_id,
            "reward_minor": int(self.reward_minor),
            "reward_cr": round(int(self.reward_minor) / float(CURRENCY_MINOR_PER_CR), 2),
            "escrow_minor": int(self.escrow_minor),
            "settled_minor": int(self.settled_minor),
            "standing_faction": self.standing_faction,
            "status": self.status,
            "escort_ship_id": self.escort_ship_id,
            "escort_account_id": self.escort_account_id,
            "in_formation_s": round(float(self.in_formation_s), 1),
            "total_tracked_s": round(float(self.total_tracked_s), 1),
            "formation_coverage_pct": round(cov_pct, 1),
            "last_distance_m": round(float(self.last_distance_m), 1),
            "revision": int(self.revision),
            "created_ns": int(self.created_ns),
            "updated_ns": int(self.updated_ns),
            "completed_ns": self.completed_ns,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "EscortContract":
        return cls(
            escort_id=str(d["escort_id"]),
            code=str(d.get("code", "")),
            title=str(d.get("title", "Convoy Escort")),
            issuer_kind=str(d.get("issuer_kind", "NPC_CONVOYS")),
            issuer_account_id=str(d.get("issuer_account_id", "sys_sol")),
            issuer_wallet_id=str(d.get("issuer_wallet_id", "wallet_treasury_sol")),
            convoy_ship_id=str(d.get("convoy_ship_id", "")),
            origin_station_id=str(d.get("origin_station_id", "ceres_low_depot")),
            dest_station_id=str(d.get("dest_station_id", "ceres_high_depot")),
            reward_minor=int(d.get("reward_minor", 45_000)),
            escrow_minor=int(d.get("escrow_minor", 0)),
            settled_minor=int(d.get("settled_minor", 0)),
            standing_faction=str(d.get("standing_faction", "coalition_navy")),
            status=str(d.get("status", "OFFERED")).upper(),
            escort_ship_id=d.get("escort_ship_id"),
            escort_account_id=d.get("escort_account_id"),
            in_formation_s=float(d.get("in_formation_s", 0.0)),
            total_tracked_s=float(d.get("total_tracked_s", 0.0)),
            min_formation_s=float(d.get("min_formation_s", 30.0)),
            last_distance_m=float(d.get("last_distance_m", 0.0)),
            revision=int(d.get("revision", 1)),
            created_ns=int(d.get("created_ns", 0)),
            updated_ns=int(d.get("updated_ns", 0)),
            completed_ns=int(d["completed_ns"]) if d.get("completed_ns") is not None else None,
        )


class PhaseBFleetOpsDirector:
    """Authoritative director for Phase-B Berth/Tender, Science Survey, Slingshot Racing & Escort systems."""

    def __init__(
        self,
        *,
        world: Any = None,
        on_mutated: Callable[[str | None], None] | None = None,
    ) -> None:
        self.world = world
        self.on_mutated = on_mutated
        self.surveys: dict[str, ScienceSurveyContract] = {}
        self.race_runs: dict[str, RaceRun] = {}
        self.race_leaderboard: list[dict[str, Any]] = []
        self.escorts: dict[str, EscortContract] = {}
        self.tender_receipts: list[dict[str, Any]] = []
        self.last_step_ns: int = 0
        self._seq: int = 0
        self._command_cache: dict[tuple[str, str], tuple[str, dict[str, Any]]] = {}

    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

    def _ensure_escrow_wallet(self) -> str:
        self.world.trade.ensure_wallet(PHASE_B_ESCROW_WALLET_ID, owner_entity_id="phase_b_escrow", initial_minor=0)
        return PHASE_B_ESCROW_WALLET_ID

    def _funding_wallet_id(self, preferred_station_id: str | None = None) -> str:
        if preferred_station_id:
            sw = f"wallet_station_{preferred_station_id}"
            if sw in self.world.trade.wallets and int(self.world.trade.wallets[sw].get("balance_minor", 0)) > 0:
                return sw
        if "wallet_treasury_sol" in self.world.trade.wallets and int(self.world.trade.wallets["wallet_treasury_sol"].get("balance_minor", 0)) > 0:
            return "wallet_treasury_sol"
        best_wid = ""
        best_bal = -1
        for wid, w in sorted(self.world.trade.wallets.items()):
            if (wid.startswith("wallet_station_") or wid == "wallet_treasury_sol") and int(w.get("balance_minor", 0)) > best_bal:
                best_bal = int(w.get("balance_minor", 0))
                best_wid = wid
        if best_wid:
            return best_wid
        fallback = f"wallet_station_{preferred_station_id}" if preferred_station_id else "wallet_station_ceres_low_depot"
        self.world.trade.ensure_wallet(fallback, owner_entity_id=preferred_station_id or "ceres_low_depot")
        return fallback

    def _ship_fitted_hull(self, ship_id: str) -> dict[str, Any]:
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

    def ship_berth_size_class(self, ship_id: str) -> str:
        fitted = self._ship_fitted_hull(ship_id)
        raw = str(fitted.get("berth_size_class", "MEDIUM")).upper() if fitted else "MEDIUM"
        return raw if raw in BERTH_SIZE_RANK else "MEDIUM"

    def check_ship_berth_size(self, ship_id: str, station_id: str) -> dict[str, Any] | None:
        """Return refusal dict if `ship_id` exceeds `station_id`'s physical docking collar class."""
        if self.world is None or str(station_id) not in self.world.catalogue.stations:
            return None
        st = self.world.catalogue.stations[str(station_id)]
        st_cls = station_max_berth_size_class(st)
        hull_cls = self.ship_berth_size_class(ship_id)
        if BERTH_SIZE_RANK.get(hull_cls, 2) > BERTH_SIZE_RANK.get(st_cls, 3):
            return {
                "ok": False,
                "reason": "hull_exceeds_station_berth_size",
                "ship_id": str(ship_id),
                "station_id": str(station_id),
                "hull_berth_size": hull_cls,
                "station_max_berth_size": st_cls,
                "hint": f"{hull_cls} vessel cannot berth directly at {st_cls} station {st.name}; hold standoff <= 2.5 km and request an Orbital Tender shuttle.",
                "http_status": 409,
            }
        return None

    def _resolve_payer_wallet(self, ship_id: str, principal_id: str) -> tuple[str, bool]:
        if hasattr(self.world, "companies"):
            co = self.world.companies.company_for_ship(ship_id)
            if co is not None:
                return co.wallet_id, True
        return self.world.trade.account_wallet_id(principal_id), False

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
                oldest = next(iter(self._command_cache))
                del self._command_cache[oldest]
        return result

    def _cooldown_multiplier(self) -> float:
        if self.world is not None and hasattr(self.world, "career_profile_multipliers"):
            try:
                return max(0.25, float(self.world.career_profile_multipliers().get("cooldown_mult", 1.0)))
            except Exception:
                pass
        return 1.0

    def _circuits_for_catalogue(self) -> dict[str, RaceCircuit]:
        out: dict[str, RaceCircuit] = {}
        if self.world is None:
            return out
        cat = self.world.catalogue
        if "ceres" in cat.bodies:
            r_c = float(cat.bodies["ceres"].radius_m)
            r_low = r_c + 215_000.0
            r_mid = r_c + 305_000.0
            out["ceres_slingshot_sprint"] = RaceCircuit(
                circuit_id="ceres_slingshot_sprint",
                title="Ceres Slingshot Sprint (Light Racing Class)",
                body_id="ceres",
                race_class="RACING_LIGHT",
                entry_fee_minor=15_000,
                gold_payout_minor=110_000,
                silver_payout_minor=65_000,
                bronze_payout_minor=32_000,
                gold_time_s=1_050.0,
                silver_time_s=1_320.0,
                gates=[
                    RaceGate(0, "Gate 1 · Occator Spire", (r_low, 0.0, 0.0), 2_000.0),
                    RaceGate(1, "Gate 2 · Ahuna Apex", (r_mid * 0.72, r_mid * 0.70, 14_000.0), 2_000.0),
                    RaceGate(2, "Gate 3 · Haulani Finish", (r_low * 0.05, r_low * 1.02, 0.0), 2_200.0),
                ],
            )
            out["ceres_open_gauntlet"] = RaceCircuit(
                circuit_id="ceres_open_gauntlet",
                title="Ceres Open Orbital Gauntlet (All Hulls)",
                body_id="ceres",
                race_class="OPEN",
                entry_fee_minor=10_000,
                gold_payout_minor=90_000,
                silver_payout_minor=55_000,
                bronze_payout_minor=36_000,
                gold_time_s=960.0,
                silver_time_s=1_260.0,
                gates=[
                    RaceGate(0, "Gate 1 · Dawn Beacon", (r_low + 25_000.0, 35_000.0, 0.0), 2_400.0),
                    RaceGate(1, "Gate 2 · Polar Slingshot", (r_mid * 0.55, r_mid * 0.35, r_mid * 0.75), 2_400.0),
                    RaceGate(2, "Gate 3 · High Orbit Gate", (0.0, r_low + 35_000.0, 20_000.0), 2_600.0),
                ],
            )
        if "jupiter" in cat.bodies:
            r_j = float(cat.bodies["jupiter"].radius_m)
            # Local Jupiter Halo Slingshot strictly within MAX_RENDEZVOUS_RANGE_M (< 1,500 km total arc)
            base_pos = (r_j * 2.55, 0.0, 0.0)
            if "jupiter_halo_depot" in cat.stations:
                try:
                    t_ref = int(self.world.runtime.clock.sim_time_ns)
                    base_pos = tuple(float(v) for v in cat.station_state_bci("jupiter_halo_depot", t_ref).position_m)
                except Exception:
                    pass
            bx, by, bz = base_pos
            b_mag = max(1.0, math.sqrt(bx * bx + by * by + bz * bz))
            rx, ry, rz = bx / b_mag, by / b_mag, bz / b_mag
            # Tangent & normal vectors around the station's halo orbit so all 3 gates sit within ~1,100 km
            tx, ty, tz = -ry, rx, 0.0
            t_mag = max(1e-6, math.hypot(tx, ty))
            tx, ty = tx / t_mag, ty / t_mag
            g0 = (bx + tx * 240_000.0 + rx * 40_000.0, by + ty * 240_000.0 + ry * 40_000.0, bz)
            g1 = (bx + tx * 680_000.0 + rx * 180_000.0, by + ty * 680_000.0 + ry * 180_000.0, bz + 60_000.0)
            g2 = (bx + tx * 1_050_000.0 + rx * 20_000.0, by + ty * 1_050_000.0 + ry * 20_000.0, bz)
            out["jovian_moon_slingshot"] = RaceCircuit(
                circuit_id="jovian_moon_slingshot",
                title="Jovian Halo Slingshot Circuit",
                body_id="jupiter",
                race_class="OPEN",
                entry_fee_minor=25_000,
                gold_payout_minor=220_000,
                silver_payout_minor=130_000,
                bronze_payout_minor=65_000,
                gold_time_s=900.0,
                silver_time_s=1_260.0,
                gates=[
                    RaceGate(0, "Gate 1 · Halo Beacon East", g0, 3_500.0),
                    RaceGate(1, "Gate 2 · Radiation Ridge", g1, 3_500.0),
                    RaceGate(2, "Gate 3 · Amalthea Finish", g2, 4_000.0),
                ],
            )
        return out

    def ensure_boards_populated(self, now_ns: int) -> None:
        if self.world is None:
            return
        sts = self.world.catalogue.stations
        bods = self.world.catalogue.bodies
        deposits = getattr(self.world.mining, "deposits", {}) if hasattr(self.world, "mining") else {}

        # 1. Seed Science Survey Contracts
        resample_s = max(60, int(round(PUBLIC_SURVEY_RESAMPLE_S * self._cooldown_multiplier())))
        resample_cutoff_ns = now_ns - resample_s * NS_PER_SECOND
        unavailable_survey_codes = {
            s.code for s in self.surveys.values()
            if not s.private_offer and (
                s.status in ("OFFERED", "ACTIVE", "SAMPLED")
                or (s.completed_ns is not None and s.completed_ns > resample_cutoff_ns)
            )
        }
        survey_templates: list[tuple[str, str, str, str | None, str, int, float, float, int, str]] = []
        if "ceres" in bods and "ceres_low_depot" in sts:
            dep_ice = "belt_ceres_ice_01" if "belt_ceres_ice_01" in deposits else None
            dep_ore = "belt_ceres_ore_01" if "belt_ceres_ore_01" in deposits else dep_ice
            survey_templates.append((
                "SCI-CERES-PLUME",
                "Ceres Cryovolcanic Plume Spectroscopy",
                "ceres",
                dep_ice,
                "ceres_low_depot",
                0,
                14_000.0,
                20.0,
                120_000,
                "ceres_combine",
            ))
            survey_templates.append((
                "SCI-BELT-CORE",
                "Belt Carbonaceous Core-Sample Assay",
                "ceres",
                dep_ore,
                "ceres_high_depot" if "ceres_high_depot" in sts else "ceres_low_depot",
                1,
                10_000.0,
                35.0,
                220_000,
                "tycho_union",
            ))
        europa_st = "europa_volatiles_rig" if "europa_volatiles_rig" in sts else (
            "europa_science_station" if "europa_science_station" in sts else None
        )
        if "europa" in bods and europa_st is not None:
            dep_eu = "belt_europa_ice_01" if "belt_europa_ice_01" in deposits else None
            survey_templates.append((
                "SCI-JOVIAN-RAD",
                "Europa Cryo-Plume & Magnetometry Assay",
                "europa",
                dep_eu,
                europa_st,
                2,
                30_000.0 if dep_eu else 50_000_000.0,
                40.0,
                580_000,
                "tycho_union",
            ))
        io_st = "io_flux_observatory" if "io_flux_observatory" in sts else (
            "ganymede_central_station" if "ganymede_central_station" in sts else None
        )
        if "io" in bods and io_st is not None:
            survey_templates.append((
                "SCI-IO-TORUS",
                "Io Flux-Tube Plasma & Deep Radiation Core Assay",
                "io",
                None,
                io_st,
                3,
                60_000_000.0,
                45.0,
                820_000,
                "tycho_union",
            ))
        titan_st = "titan_industrial_hub" if "titan_industrial_hub" in sts else (
            "saturn_titan_hub" if "saturn_titan_hub" in sts else None
        )
        if "enceladus" in bods and titan_st is not None:
            dep_sat = "belt_saturn_he3_01" if "belt_saturn_he3_01" in deposits else None
            survey_templates.append((
                "SCI-SATURN-RING",
                "Enceladus Ring-Ice & He-3 Isotope Survey",
                "enceladus",
                dep_sat,
                titan_st,
                1,
                30_000.0 if dep_sat else 50_000_000.0,
                30.0,
                420_000,
                "tycho_union",
            ))

        for code, title, body_id, dep_id, sponsor_st, req_tier, rng_m, mass_kg, bounty_m, fac in survey_templates:
            if code in unavailable_survey_codes:
                continue
            sid = f"sci_{code.lower()}_{self._next_seq()}"
            self.surveys[sid] = ScienceSurveyContract(
                survey_id=sid,
                code=code,
                title=title,
                target_body_id=body_id,
                target_deposit_id=dep_id,
                sponsor_station_id=sponsor_st,
                required_lab_tier=req_tier,
                survey_range_m=rng_m,
                sample_mass_kg=mass_kg,
                bounty_minor=bounty_m,
                standing_faction=fac,
                created_ns=int(now_ns),
                updated_ns=int(now_ns),
            )

        # 2. Seed Recurring NPC Convoy Escort Contract
        active_esc_codes = {e.code for e in self.escorts.values() if e.status in ("OFFERED", "ACTIVE")}
        if "ceres_low_depot" in sts and "ceres_high_depot" in sts and "ESC-CERES-ICE" not in active_esc_codes:
            convoy_cand = next(
                (
                    nid for nid in sorted(self.world.scheduler.nodes.keys())
                    if nid.startswith("npc_") and self.world.scheduler.nodes[nid].fidelity != "DESTROYED"
                ),
                "meridian_02" if "meridian_02" in self.world.scheduler.nodes else "hesper_01",
            )
            eid = f"esc_ceres_ice_{self._next_seq()}"
            self.escorts[eid] = EscortContract(
                escort_id=eid,
                code="ESC-CERES-ICE",
                title="Convoy Escort: Ceres Ice Hauler Corridor",
                issuer_kind="NPC_CONVOYS",
                issuer_account_id="sys_sol",
                issuer_wallet_id=self._funding_wallet_id("ceres_low_depot"),
                convoy_ship_id=convoy_cand,
                origin_station_id="ceres_low_depot",
                dest_station_id="ceres_high_depot",
                reward_minor=55_000,
                standing_faction="coalition_navy",
                created_ns=int(now_ns),
                updated_ns=int(now_ns),
            )

    def _standoff_check(self, ship_id: str, station_id: str, now_ns: int) -> tuple[bool, float, float, str]:
        node = self.world.scheduler.nodes.get(ship_id)
        if node is None:
            return False, math.inf, math.inf, "unknown_ship"
        if station_id not in self.world.catalogue.stations:
            return False, math.inf, math.inf, "unknown_station"
        st = self.world.catalogue.stations[station_id]
        if not st.public_visible:
            return False, math.inf, math.inf, "unknown_station"
        if node.fidelity == "DOCKED" and node.docked_station_id == station_id:
            return True, 0.0, 0.0, "docked"
        if node.primary_body_id != st.parent_body_id:
            return False, math.inf, math.inf, "different_orbital_body"
        sv = self.world.catalogue.station_state_bci(station_id, now_ns)
        dist = float(norm(sub(node.position_m, sv.position_m)))
        vrel = float(norm(sub(node.velocity_mps, sv.velocity_mps)))
        if dist > TENDER_MAX_RANGE_M:
            return False, dist, vrel, "tender_out_of_standoff_range"
        if vrel > TENDER_MAX_REL_SPEED_MPS:
            return False, dist, vrel, "tender_rel_speed_too_high"
        return True, dist, vrel, "standoff_ok"

    def _dispatch_orbital_tender(
        self,
        *,
        ship_id: str,
        principal_id: str,
        payload: dict[str, Any],
        now_ns: int,
    ) -> dict[str, Any]:
        node = self.world.scheduler.nodes[ship_id]
        station_id = str(payload.get("station_id") or "").strip()
        if not station_id:
            # Auto-pick nearest public station on same parent body
            best_d = math.inf
            for cand_sid, st in sorted(self.world.catalogue.stations.items()):
                if not st.public_visible or st.parent_body_id != node.primary_body_id:
                    continue
                sv = self.world.catalogue.station_state_bci(cand_sid, now_ns)
                d = float(norm(sub(node.position_m, sv.position_m)))
                if d < best_d:
                    best_d = d
                    station_id = cand_sid
        if not station_id or station_id not in self.world.catalogue.stations:
            return {"ok": False, "reason": "no_nearby_station", "http_status": 400}

        ok_st, dist_m, vrel_mps, st_reason = self._standoff_check(ship_id, station_id, now_ns)
        if not ok_st:
            return {
                "ok": False,
                "reason": st_reason,
                "station_id": station_id,
                "distance_m": round(dist_m, 1) if math.isfinite(dist_m) else None,
                "max_range_m": TENDER_MAX_RANGE_M,
                "rel_speed_mps": round(vrel_mps, 2) if math.isfinite(vrel_mps) else None,
                "max_rel_speed_mps": TENDER_MAX_REL_SPEED_MPS,
                "http_status": 409,
            }

        service = str(payload.get("service") or "refuel_main").strip().lower()
        payer_wid, is_company = self._resolve_payer_wallet(ship_id, principal_id)
        self.world.trade.ensure_wallet(payer_wid, initial_minor=0)
        st_wid = f"wallet_station_{station_id}"
        self.world.trade.ensure_wallet(st_wid, owner_entity_id=station_id)
        eng = node.engineering

        if service in ("refuel_main", "refuel_rcs", "resupply_o2", "refuel_fusion_pellets"):
            svc_map = {
                "refuel_main": (250.0, "main_fuel_kg", "main_fuel_kg", "main_fuel_cap_kg", "station_out_of_fuel"),
                "refuel_rcs": (50.0, "rcs_fuel_kg", "rcs_fuel_kg", "rcs_fuel_cap_kg", "station_out_of_rcs"),
                "resupply_o2": (25.0, "o2_kg", "o2_kg", "o2_cap_kg", "station_out_of_o2"),
                "refuel_fusion_pellets": (4.0, "he3_kg", "fusion_pellets_kg", "fusion_pellets_cap_kg", "station_out_of_he3"),
            }
            def_amt, comm, attr, cap_attr, oos_err = svc_map[service]
            req_kg = max(0.1, float(payload.get("amount_kg") or def_amt))
            cur_kg = float(getattr(eng, attr, 0.0))
            cap_kg = float(getattr(eng, cap_attr, 0.0))
            room_kg = max(0.0, cap_kg - cur_kg)
            avail_m = self.world.trade.available_stock_minor(station_id, comm)
            if avail_m <= 0:
                return {"ok": False, "reason": oos_err, "station_id": station_id, "http_status": 409}
            transfer_kg = min(req_kg, room_kg, avail_m / float(MINOR_PER_UNIT))
            qty_m = min(avail_m, max(0, int(round(transfer_kg * MINOR_PER_UNIT))))
            if qty_m <= 0:
                return {"ok": False, "reason": "tanks_already_full", "http_status": 400}
            transfer_kg = qty_m / float(MINOR_PER_UNIT)
            base_cost = (qty_m * self.world.trade.unit_price_minor(station_id, comm)) // MINOR_PER_UNIT
            surcharge = int(round(base_cost * TENDER_SERVICE_SURCHARGE))
            total_cost = max(100, base_cost + surcharge)
            if int(self.world.trade.wallets[payer_wid]["balance_minor"]) < total_cost:
                return {"ok": False, "reason": "insufficient_funds", "required_minor": total_cost, "http_status": 400}
            sref = f"tender:{self.world.trade.universe_id}:{station_id}:{ship_id}:{self._next_seq()}"
            ok_p, err_p = self.world.trade._transfer_money(
                debit_wallet_id=payer_wid,
                credit_wallet_id=st_wid,
                amount_minor=total_cost,
                settlement_ref=sref,
                reason=f"orbital_tender:{service}",
                epoch_ns=now_ns,
            )
            if not ok_p:
                return {"ok": False, "reason": err_p or "tender_payment_failed", "http_status": 400}
            slot = self.world.trade.inventory[(station_id, comm)]
            slot.quantity_minor = max(0, slot.quantity_minor - qty_m)
            self.world.trade.service_consumed_minor[comm] = self.world.trade.service_consumed_minor.get(comm, 0) + qty_m
            setattr(eng, attr, round(cur_kg + transfer_kg, 6))
            self.world.trade._record_commodity_move(
                movement_id=f"tnd_{uuid.uuid4().hex[:10]}",
                commodity_id=comm,
                source_entity_id=station_id,
                dest_entity_id=ship_id,
                quantity_minor=qty_m,
                reason=f"orbital_tender:{service}",
                epoch_ns=now_ns,
            )
            self.world.trade._dirty_sql = True
            if is_company and hasattr(self.world, "companies"):
                self.world.companies.record_ship_expense(ship_id, "FUEL", total_cost, f"Orbital Tender {service} @ {station_id}", now_ns)
            rcpt = {
                "receipt_id": f"tndrcpt_{self._next_seq()}",
                "ship_id": ship_id,
                "station_id": station_id,
                "service": service,
                "commodity_id": comm,
                "transferred_kg": round(transfer_kg, 3),
                "distance_m": round(dist_m, 1),
                "cost_minor": total_cost,
                "cost_cr": round(total_cost / float(CURRENCY_MINOR_PER_CR), 2),
                "surcharge_minor": surcharge,
                "epoch_ns": now_ns,
            }
            self.tender_receipts.append(rcpt)
            if len(self.tender_receipts) > 40:
                self.tender_receipts = self.tender_receipts[-30:]
            return {"ok": True, "action": "tender_service", "tender": rcpt}

        if service == "offload_cargo":
            comm = str(payload.get("commodity_id") or "").strip()
            lots = [
                lot for lot in self.world.trade.cargo_lots.values()
                if lot.custodian_entity_id == ship_id
                and lot.status == "HOLD"
                and lot.quantity_minor > 0
                and (not comm or lot.commodity_id == comm)
                and lot.contract_id is None
            ]
            if not lots:
                return {"ok": False, "reason": "no_spot_cargo_to_lighter", "http_status": 409}
            lot = lots[0]
            req_kg = float(payload.get("amount_kg") or (lot.quantity_minor / float(MINOR_PER_UNIT)))
            move_m = min(lot.quantity_minor, max(1, int(round(req_kg * MINOR_PER_UNIT))))
            slot = self.world.trade.inventory.get((station_id, lot.commodity_id))
            if slot is None:
                return {"ok": False, "reason": "station_does_not_trade_commodity", "http_status": 400}
            room_m = max(0, slot.capacity_minor - slot.quantity_minor)
            move_m = min(move_m, room_m)
            if move_m <= 0:
                return {"ok": False, "reason": "station_storage_full", "http_status": 409}
            unit_p = self.world.trade.unit_price_minor(station_id, lot.commodity_id)
            gross_m = (move_m * unit_p) // MINOR_PER_UNIT
            fee_m = int(round(gross_m * TENDER_CARGO_FEE_FRAC))
            net_m = max(0, gross_m - fee_m)
            if net_m > 0:
                sref = f"tender_sell:{self.world.trade.universe_id}:{station_id}:{ship_id}:{self._next_seq()}"
                ok_p, err_p = self.world.trade._transfer_money(
                    debit_wallet_id=st_wid,
                    credit_wallet_id=payer_wid,
                    amount_minor=net_m,
                    settlement_ref=sref,
                    reason=f"orbital_tender_offload:{lot.commodity_id}",
                    epoch_ns=now_ns,
                )
                if not ok_p:
                    return {"ok": False, "reason": err_p or "station_funds_unavailable", "http_status": 400}
            lot.quantity_minor -= move_m
            if lot.quantity_minor <= 0:
                lot.quantity_minor = 0
                lot.status = "RELEASED"
            lot.updated_ns = now_ns
            slot.quantity_minor += move_m
            moved_kg = move_m / float(MINOR_PER_UNIT)
            eng.cargo_mass_kg = max(0.0, round(float(eng.cargo_mass_kg) - moved_kg, 4))
            self.world.trade._record_commodity_move(
                movement_id=f"tnd_off_{uuid.uuid4().hex[:10]}",
                commodity_id=lot.commodity_id,
                source_entity_id=ship_id,
                dest_entity_id=station_id,
                quantity_minor=move_m,
                reason="orbital_tender_offload",
                epoch_ns=now_ns,
            )
            self.world.trade._dirty_sql = True
            if is_company and hasattr(self.world, "companies") and net_m > 0:
                self.world.companies.record_ship_revenue(ship_id, "CARGO_SALE", net_m, f"Orbital Tender offload {lot.commodity_id} @ {station_id}", now_ns)
            rcpt = {
                "receipt_id": f"tndrcpt_{self._next_seq()}",
                "ship_id": ship_id,
                "station_id": station_id,
                "service": "offload_cargo",
                "commodity_id": lot.commodity_id,
                "transferred_kg": round(moved_kg, 3),
                "distance_m": round(dist_m, 1),
                "net_payout_minor": net_m,
                "net_payout_cr": round(net_m / float(CURRENCY_MINOR_PER_CR), 2),
                "fee_minor": fee_m,
                "epoch_ns": now_ns,
            }
            self.tender_receipts.append(rcpt)
            return {"ok": True, "action": "tender_service", "tender": rcpt}

        return {"ok": False, "reason": f"unsupported_tender_service:{service}", "http_status": 400}

    def _close_abandoned_race(self, run: RaceRun, now_ns: int) -> bool:
        if run.prize_escrow_minor > 0:
            ok, _ = self.world.trade._transfer_money(
                debit_wallet_id=self._ensure_escrow_wallet(),
                credit_wallet_id=run.purse_wallet_id or self._funding_wallet_id(),
                amount_minor=run.prize_escrow_minor,
                settlement_ref=f"race_abandon:{self.world.trade.universe_id}:{run.run_id}",
                reason=f"slingshot_race_abandoned:{run.circuit_id}",
                epoch_ns=now_ns,
            )
            if not ok:
                return False
            run.prize_escrow_minor = 0
        run.status = "ABANDONED"
        run.finished_ns = now_ns
        return True

    def _cancel_survey_record(self, sv: ScienceSurveyContract, now_ns: int, reason: str = "survey_cancelled") -> bool:
        if self.world is None or sv.status not in ("ACTIVE", "SAMPLED"):
            return False
        if sv.escrow_minor > 0:
            esc_wid = self._ensure_escrow_wallet()
            sponsor_wid = self._funding_wallet_id(sv.sponsor_station_id)
            self.world.trade.ensure_wallet(sponsor_wid, initial_minor=0)
            ok_r, _ = self.world.trade._transfer_money(
                debit_wallet_id=esc_wid,
                credit_wallet_id=sponsor_wid,
                amount_minor=int(sv.escrow_minor),
                settlement_ref=f"sci_cancel:{self.world.trade.universe_id}:{sv.survey_id}",
                reason=f"{reason}:{sv.code}",
                epoch_ns=int(now_ns),
            )
            if not ok_r:
                return False
            sv.escrow_minor = 0
        sv.status = "CANCELLED"
        sv.updated_ns = int(now_ns)
        sv.revision += 1
        return True

    def _refund_escort_to_issuer(self, esc: EscortContract, now_ns: int, *, tag: str, reason: str) -> bool:
        if self.world is None or esc.escrow_minor <= 0:
            return True
        esc_wid = self._ensure_escrow_wallet()
        self.world.trade.ensure_wallet(esc.issuer_wallet_id, initial_minor=0)
        amt = int(esc.escrow_minor)
        ok_r, err_r = self.world.trade._transfer_money(
            debit_wallet_id=esc_wid,
            credit_wallet_id=esc.issuer_wallet_id,
            amount_minor=amt,
            settlement_ref=f"{tag}:{self.world.trade.universe_id}:{esc.escort_id}",
            reason=reason,
            epoch_ns=int(now_ns),
        )
        if not ok_r:
            return False
        esc.escrow_minor = 0
        if err_r != "already_settled" and hasattr(self.world, "companies"):
            co = self.world.companies.company_for_wallet(esc.issuer_wallet_id)
            if co is not None:
                self.world.companies.record_ledger_entry(
                    co,
                    category="OTHER_REVENUE",
                    signed_minor=amt,
                    memo=f"Escort Escrow Refund: {esc.code}",
                    epoch_ns=int(now_ns),
                    ship_id=esc.convoy_ship_id,
                )
        return True

    def on_ship_destroyed(self, ship_id: str, now_ns: int, reason: str = "ship_destroyed") -> list[dict[str, Any]]:
        """Release escrowed surveys, active races, and convoy escorts held by a destroyed ship (A6)."""
        sid = str(ship_id)
        t_ns = int(now_ns)
        events: list[dict[str, Any]] = []
        if self.world is None:
            return events
        repopulate = False
        for sv in sorted(self.surveys.values(), key=lambda s: s.survey_id):
            if sv.status in ("ACTIVE", "SAMPLED") and sv.assigned_ship_id == sid:
                if self._cancel_survey_record(sv, t_ns, reason=f"ship_destroyed:{reason}"):
                    repopulate = True
                    events.append({"kind": "survey_cancelled_ship_lost", "survey_id": sv.survey_id, "code": sv.code, "ship_id": sid, "epoch_ns": t_ns})
        for run in sorted(self.race_runs.values(), key=lambda r: r.run_id):
            if run.status == "ACTIVE" and run.ship_id == sid:
                if self._close_abandoned_race(run, t_ns):
                    events.append({"kind": "race_abandoned_ship_lost", "run_id": run.run_id, "ship_id": sid, "epoch_ns": t_ns})
        for esc in sorted(self.escorts.values(), key=lambda e: e.escort_id):
            if esc.status not in ("OFFERED", "ACTIVE"):
                continue
            if esc.convoy_ship_id == sid:
                if self._refund_escort_to_issuer(esc, t_ns, tag="escort_fail_refund", reason="convoy_lost_escrow_refund"):
                    esc.status = "FAILED"
                    esc.updated_ns = t_ns
                    esc.revision += 1
                    repopulate = True
                    events.append({"kind": "escort_failed", "escort_id": esc.escort_id, "ship_id": sid, "epoch_ns": t_ns})
            elif esc.status == "ACTIVE" and esc.escort_ship_id == sid:
                # Guard ship lost: reopen escort contract for another guard while keeping issuer escrow intact.
                esc.status = "OFFERED"
                esc.escort_ship_id = None
                esc.escort_account_id = None
                esc.in_formation_s = 0.0
                esc.updated_ns = t_ns
                esc.revision += 1
                events.append({"kind": "escort_guard_lost_reopened", "escort_id": esc.escort_id, "ship_id": sid, "epoch_ns": t_ns})
        if repopulate:
            self.ensure_boards_populated(t_ns)
        return events

    def advance_to(self, target_ns: int) -> list[dict[str, Any]]:
        """Step active 3D Slingshot Racing gate crossings and Convoy Escort proximity tracking."""
        t_ns = int(target_ns)
        if self.world is None:
            self.last_step_ns = max(self.last_step_ns, t_ns)
            return []
        if not self.surveys or not self.escorts:
            self.ensure_boards_populated(t_ns)
        if t_ns <= self.last_step_ns:
            return []
        dt_s = (t_ns - self.last_step_ns) / float(NS_PER_SECOND)
        self.last_step_ns = t_ns
        events: list[dict[str, Any]] = []
        circuits = self._circuits_for_catalogue()

        # 1. Advance active Slingshot Racing Runs (real 3D gate crossing)
        for run in sorted(self.race_runs.values(), key=lambda r: r.run_id):
            if run.status != "ACTIVE":
                continue
            circ = circuits.get(run.circuit_id)
            node = self.world.scheduler.nodes.get(run.ship_id)
            if circ is None or node is None or node.fidelity == "DESTROYED" or node.engineering.destroyed:
                self._close_abandoned_race(run, t_ns)
                continue
            run.peak_g = max(float(run.peak_g), float(getattr(node.engineering, "last_accel_g", 0.0)))
            if node.primary_body_id != circ.body_id:
                continue
            if run.next_gate_index < len(circ.gates):
                gate = circ.gates[run.next_gate_index]
                dist_g = float(norm(sub(node.position_m, gate.position_bci_m)))
                if dist_g <= float(gate.radius_m):
                    split_s = max(0.0, (t_ns - int(run.started_ns)) / float(NS_PER_SECOND))
                    run.split_times_s.append(round(split_s, 2))
                    run.next_gate_index += 1
                    events.append({
                        "kind": "race_gate_crossed",
                        "run_id": run.run_id,
                        "ship_id": run.ship_id,
                        "circuit_id": run.circuit_id,
                        "gate_index": gate.gate_index,
                        "gate_label": gate.label,
                        "split_s": round(split_s, 2),
                        "epoch_ns": t_ns,
                    })
                    if run.next_gate_index >= len(circ.gates):
                        run.status = "FINISHED"
                        run.finished_ns = t_ns
                        run.elapsed_s = round(split_s, 2)
                        if split_s <= circ.gold_time_s:
                            run.medal = "GOLD"
                            payout_m = circ.gold_payout_minor
                        elif split_s <= circ.silver_time_s:
                            run.medal = "SILVER"
                            payout_m = circ.silver_payout_minor
                        else:
                            run.medal = "BRONZE"
                            payout_m = circ.bronze_payout_minor
                        esc_wid = self._ensure_escrow_wallet()
                        payer_wid, is_co = self._resolve_payer_wallet(run.ship_id, run.account_id)
                        self.world.trade.ensure_wallet(payer_wid, initial_minor=0)
                        pay_now = min(int(run.prize_escrow_minor), int(payout_m))
                        if pay_now > 0:
                            ok_p, err_p = self.world.trade._transfer_money(
                                debit_wallet_id=esc_wid,
                                credit_wallet_id=payer_wid,
                                amount_minor=pay_now,
                                settlement_ref=f"race_win:{self.world.trade.universe_id}:{run.run_id}",
                                reason=f"slingshot_race_prize:{circ.circuit_id}:{run.medal}",
                                epoch_ns=t_ns,
                            )
                            if ok_p and err_p != "already_settled":
                                run.payout_minor = pay_now
                                run.prize_escrow_minor -= pay_now
                                if is_co and hasattr(self.world, "companies"):
                                    self.world.companies.record_ship_revenue(run.ship_id, "FREIGHT_REVENUE", pay_now, f"Slingshot Race {run.medal}: {circ.title}", t_ns)
                        # Return any unspent prize escrow back to host funding wallet cleanly (zero-sum)
                        if run.prize_escrow_minor > 0:
                            rem = int(run.prize_escrow_minor)
                            ok_r, _ = self.world.trade._transfer_money(
                                debit_wallet_id=esc_wid,
                                credit_wallet_id=run.purse_wallet_id or self._funding_wallet_id(),
                                amount_minor=rem,
                                settlement_ref=f"race_unused_escrow:{self.world.trade.universe_id}:{run.run_id}",
                                reason=f"slingshot_race_unused_prize:{circ.circuit_id}",
                                epoch_ns=t_ns,
                            )
                            if ok_r:
                                run.prize_escrow_minor = 0
                        self.race_leaderboard.append({
                            "run_id": run.run_id,
                            "circuit_id": run.circuit_id,
                            "ship_id": run.ship_id,
                            "hull_id": run.hull_id,
                            "account_id": run.account_id,
                            "elapsed_s": run.elapsed_s,
                            "peak_g": round(run.peak_g, 2),
                            "medal": run.medal,
                            "payout_cr": round(run.payout_minor / float(CURRENCY_MINOR_PER_CR), 2),
                            "epoch_ns": t_ns,
                        })
                        self.race_leaderboard.sort(key=lambda e: (str(e["circuit_id"]), float(e["elapsed_s"])))
                        if len(self.race_leaderboard) > 60:
                            self.race_leaderboard = self.race_leaderboard[:60]
                        events.append({
                            "kind": "race_finished",
                            "run_id": run.run_id,
                            "ship_id": run.ship_id,
                            "circuit_id": run.circuit_id,
                            "title": circ.title,
                            "medal": run.medal,
                            "elapsed_s": run.elapsed_s,
                            "payout_minor": run.payout_minor,
                            "epoch_ns": t_ns,
                        })

        # 2. Advance active Convoy Escort Contracts (real formation proximity & arrival settlement)
        for esc in sorted(self.escorts.values(), key=lambda e: e.escort_id):
            if esc.status != "ACTIVE" or not esc.escort_ship_id:
                continue
            conv = self.world.scheduler.nodes.get(esc.convoy_ship_id)
            guard = self.world.scheduler.nodes.get(esc.escort_ship_id)
            if conv is None or conv.fidelity == "DESTROYED" or conv.engineering.destroyed:
                # Convoy lost — refund escrow to issuer (and reconcile company P&L if company-funded)
                self._refund_escort_to_issuer(esc, t_ns, tag="escort_fail_refund", reason="convoy_lost_escrow_refund")
                esc.status = "FAILED"
                esc.updated_ns = t_ns
                esc.revision += 1
                events.append({"kind": "escort_failed", "escort_id": esc.escort_id, "ship_id": esc.escort_ship_id, "epoch_ns": t_ns})
                continue
            if guard is None or guard.fidelity == "DESTROYED" or guard.engineering.destroyed:
                esc.status = "OFFERED"
                esc.escort_ship_id = None
                esc.escort_account_id = None
                esc.in_formation_s = 0.0
                esc.updated_ns = t_ns
                esc.revision += 1
                events.append({"kind": "escort_guard_lost_reopened", "escort_id": esc.escort_id, "epoch_ns": t_ns})
                continue
            esc.total_tracked_s += dt_s
            if guard.primary_body_id == conv.primary_body_id:
                dist = float(norm(sub(guard.position_m, conv.position_m)))
                esc.last_distance_m = dist
                if dist <= ESCORT_FORMATION_MAX_M:
                    esc.in_formation_s += dt_s
            # Auto-settle when convoy reaches destination station with guard having maintained formation
            if conv.fidelity == "DOCKED" and conv.docked_station_id == esc.dest_station_id and esc.in_formation_s >= esc.min_formation_s:
                ev = self._settle_escort(esc, t_ns)
                if ev is not None:
                    events.append(ev)

        # 3. Sweep orphaned surveys held by missing or destroyed ships so public boards never deadlock
        repop = False
        for sv in sorted(self.surveys.values(), key=lambda s: s.survey_id):
            if sv.status not in ("ACTIVE", "SAMPLED") or not sv.assigned_ship_id:
                continue
            snode = self.world.scheduler.nodes.get(sv.assigned_ship_id)
            if snode is None or snode.fidelity == "DESTROYED" or snode.engineering.destroyed:
                if self._cancel_survey_record(sv, t_ns, reason="orphan_survey_ship_lost"):
                    repop = True
                    events.append({"kind": "survey_cancelled_ship_lost", "survey_id": sv.survey_id, "code": sv.code, "epoch_ns": t_ns})
        if repop:
            self.ensure_boards_populated(t_ns)

        return events

    def _settle_escort(self, esc: EscortContract, now_ns: int) -> dict[str, Any] | None:
        if esc.status != "ACTIVE" or not esc.escort_ship_id or not esc.escort_account_id:
            return None
        esc_wid = self._ensure_escrow_wallet()
        payer_wid, is_co = self._resolve_payer_wallet(esc.escort_ship_id, esc.escort_account_id)
        self.world.trade.ensure_wallet(payer_wid, initial_minor=0)
        pay_m = int(esc.escrow_minor)
        if pay_m > 0:
            ok_p, err_p = self.world.trade._transfer_money(
                debit_wallet_id=esc_wid,
                credit_wallet_id=payer_wid,
                amount_minor=pay_m,
                settlement_ref=f"escort_pay:{self.world.trade.universe_id}:{esc.escort_id}",
                reason=f"convoy_escort_completed:{esc.code}",
                epoch_ns=now_ns,
            )
            if not ok_p:
                return None
            if err_p != "already_settled":
                esc.escrow_minor = 0
                esc.settled_minor = pay_m
                if is_co and hasattr(self.world, "companies"):
                    self.world.companies.record_ship_revenue(esc.escort_ship_id, "FREIGHT_REVENUE", pay_m, f"Escort Completed: {esc.title}", now_ns)
        self.world.trade.award_standing(esc.escort_account_id, esc.standing_faction, 5)
        esc.status = "COMPLETED"
        esc.completed_ns = now_ns
        esc.updated_ns = now_ns
        esc.revision += 1
        self.ensure_boards_populated(now_ns)
        return {
            "kind": "escort_completed",
            "escort_id": esc.escort_id,
            "ship_id": esc.escort_ship_id,
            "title": esc.title,
            "settled_minor": esc.settled_minor,
            "epoch_ns": now_ns,
        }

    def handle_ship_action(
        self,
        *,
        ship_id: str,
        principal_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        sid = str(ship_id)
        pid = str(principal_id)
        if self.world is None or sid not in self.world.scheduler.nodes:
            return {"ok": False, "reason": "unknown_ship", "http_status": 404}
        node = self.world.scheduler.nodes[sid]
        if node.fidelity == "DESTROYED" or node.engineering.destroyed:
            return {"ok": False, "reason": "ship_destroyed", "http_status": 409}

        action = str(payload.get("action", "")).strip().lower()
        cmd_id = payload.get("command_id")
        cid_k, dig, replay = self._check_idempotent(
            pid, str(cmd_id) if cmd_id else None, {"ship_id": sid, "action": action, **{k: v for k, v in payload.items() if k != "command_id"}}
        )
        if replay is not None:
            return replay

        now_ns = int(self.world.runtime.clock.sim_time_ns)
        self.ensure_boards_populated(now_ns)
        fitted = self._ship_fitted_hull(sid)
        lab_tier = max(0, int(fitted.get("science_lab_tier", 0))) if fitted else 0
        sens_mult = hull_sensor_range_multiplier(fitted) if fitted else 1.0
        role_cls = str(fitted.get("role_class", "courier")).lower() if fitted else "courier"
        hull_id = str(fitted.get("hull_id", "lab_courier")) if fitted else "lab_courier"

        # 1. Orbital Tender Lightering
        if action == "tender_service":
            res = self._dispatch_orbital_tender(ship_id=sid, principal_id=pid, payload=payload, now_ns=now_ns)
            if res.get("ok") and self.on_mutated:
                self.on_mutated(sid)
            return self._store_idempotent(pid, cid_k, dig, res)

        # 2. Science Survey Contracts
        if action == "accept_survey":
            sv_id = str(payload.get("survey_id", "")).strip()
            sv = self.surveys.get(sv_id)
            if sv is None or not sv.is_visible_to(sid, pid):
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": "unknown_survey", "http_status": 404})
            if sv.status != "OFFERED":
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": f"survey_not_offered:{sv.status}", "http_status": 409})
            if lab_tier < sv.required_lab_tier:
                return self._store_idempotent(pid, cid_k, dig, {
                    "ok": False,
                    "reason": "insufficient_science_lab_tier",
                    "required_lab_tier": sv.required_lab_tier,
                    "ship_lab_tier": lab_tier,
                    "http_status": 409,
                })
            esc_wid = self._ensure_escrow_wallet()
            sponsor_wid = self._funding_wallet_id(sv.sponsor_station_id)
            ok_e, err_e = self.world.trade._transfer_money(
                debit_wallet_id=sponsor_wid,
                credit_wallet_id=esc_wid,
                amount_minor=sv.bounty_minor,
                settlement_ref=f"sci_escrow:{self.world.trade.universe_id}:{sv.survey_id}",
                reason=f"science_survey_escrow:{sv.code}",
                epoch_ns=now_ns,
            )
            if not ok_e:
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": err_e or "escrow_failed", "http_status": 400})
            if err_e != "already_settled":
                sv.escrow_minor = sv.bounty_minor
            calibration = self.world.story_arcs.civilian_contact(pid, "survey", sid, sv.sponsor_station_id, now_ns)
            if calibration and calibration["target_id"] == sv.code:
                sv.survey_range_m *= 1.2
                self.world.story_arcs.use_civilian_contact(calibration, sv.survey_id)
            sv.status = "ACTIVE"
            sv.assigned_ship_id = sid
            sv.assigned_account_id = pid
            sv.revision += 1
            sv.updated_ns = now_ns
            if self.on_mutated:
                self.on_mutated(sid)
            return self._store_idempotent(pid, cid_k, dig, {"ok": True, "action": action, "survey": sv.to_dict()})

        if action == "collect_sample":
            sv_id = str(payload.get("survey_id", "")).strip()
            sv = self.surveys.get(sv_id)
            if sv is None or not sv.is_visible_to(sid, pid):
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": "unknown_survey", "http_status": 404})
            if sv.status != "ACTIVE" or sv.assigned_ship_id != sid:
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": f"survey_not_active_for_ship:{sv.status}", "http_status": 409})
            if node.fidelity == "DOCKED":
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": "must_undock_to_survey", "http_status": 400})
            if node.primary_body_id != sv.target_body_id:
                return self._store_idempotent(pid, cid_k, dig, {
                    "ok": False,
                    "reason": "wrong_survey_body",
                    "required_body_id": sv.target_body_id,
                    "http_status": 400,
                })
            max_rng = sv.survey_range_m * sens_mult
            sample_pos = None
            if sv.private_offer:
                from .local_assist import _resolve_reference_target

                target = _resolve_reference_target(
                    node, self.world.catalogue, now_ns, target_id=f"survey:{sv_id}", phase_b=self,
                )
                if target is None:
                    return self._store_idempotent(pid, cid_k, dig, {
                        "ok": False, "reason": "survey_target_unavailable", "http_status": 409,
                    })
                sample_pos = target["position_m"]
            elif sv.target_deposit_id and hasattr(self.world, "mining"):
                dep_st = self.world.mining.get_deposit_state_bci(sv.target_deposit_id, now_ns)
                if dep_st is not None:
                    sample_pos = dep_st[1]
            if sample_pos is not None:
                dist = float(norm(sub(node.position_m, sample_pos)))
                if dist > max_rng:
                    return self._store_idempotent(pid, cid_k, dig, {
                        "ok": False, "reason": "outside_survey_range", "distance_m": round(dist, 1),
                        "max_range_m": round(max_rng, 1), "http_status": 400,
                    })
            rec = self.world.runtime.registry.get(sid)
            sys_o = getattr(getattr(rec, "actor", None), "systems", None) if rec is not None else None
            if sys_o is not None:
                if float(sys_o.pd_capacitor_mj) < SURVEY_CAP_COST_MJ:
                    return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": "capacitor_low", "http_status": 400})
                sys_o.pd_capacitor_mj = max(0.0, float(sys_o.pd_capacitor_mj) - SURVEY_CAP_COST_MJ)
            r_dist = math.sqrt(sum(float(x) * float(x) for x in node.position_m))
            sv.sampled_radiation_msv_hr = ambient_radiation_msv_per_hr(node.primary_body_id, r_dist)
            sv.sampled_ns = now_ns
            sv.status = "SAMPLED"
            sv.revision += 1
            sv.updated_ns = now_ns
            if self.on_mutated:
                self.on_mutated(sid)
            return self._store_idempotent(pid, cid_k, dig, {"ok": True, "action": action, "survey": sv.to_dict()})

        if action in ("transmit_data", "deliver_sample"):
            sv_id = str(payload.get("survey_id", "")).strip()
            sv = self.surveys.get(sv_id)
            if sv is None or not sv.is_visible_to(sid, pid):
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": "unknown_survey", "http_status": 404})
            if sv.status != "SAMPLED" or sv.assigned_ship_id != sid:
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": f"survey_not_sampled:{sv.status}", "http_status": 409})
            if action == "deliver_sample":
                ok_st, _d, _v, st_reason = self._standoff_check(sid, sv.sponsor_station_id, now_ns)
                if not ok_st:
                    return self._store_idempotent(pid, cid_k, dig, {
                        "ok": False,
                        "reason": "must_dock_or_standoff_at_sponsor_station",
                        "sponsor_station_id": sv.sponsor_station_id,
                        "detail": st_reason,
                        "http_status": 400,
                    })
            frac = 0.65 if action == "transmit_data" else 1.0
            pay_m = min(sv.escrow_minor, int(round(sv.bounty_minor * frac)))
            rem_m = max(0, sv.escrow_minor - pay_m)
            esc_wid = self._ensure_escrow_wallet()
            payer_wid, is_co = self._resolve_payer_wallet(sid, pid)
            self.world.trade.ensure_wallet(payer_wid, initial_minor=0)
            if pay_m > 0:
                ok_p, err_p = self.world.trade._transfer_money(
                    debit_wallet_id=esc_wid,
                    credit_wallet_id=payer_wid,
                    amount_minor=pay_m,
                    settlement_ref=f"sci_pay:{self.world.trade.universe_id}:{sv.survey_id}",
                    reason=f"science_{action}:{sv.code}",
                    epoch_ns=now_ns,
                )
                if not ok_p:
                    return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": err_p or "settlement_failed", "http_status": 500})
                if err_p != "already_settled":
                    sv.escrow_minor -= pay_m
                    sv.settled_minor = pay_m
                    if is_co and hasattr(self.world, "companies"):
                        self.world.companies.record_ship_revenue(sid, "FREIGHT_REVENUE", pay_m, f"Science {action}: {sv.title}", now_ns)
            if rem_m > 0:
                ok_r, _ = self.world.trade._transfer_money(
                    debit_wallet_id=esc_wid,
                    credit_wallet_id=self._funding_wallet_id(sv.sponsor_station_id),
                    amount_minor=rem_m,
                    settlement_ref=f"sci_rem:{self.world.trade.universe_id}:{sv.survey_id}",
                    reason=f"science_transmit_rebate:{sv.code}",
                    epoch_ns=now_ns,
                )
                if ok_r:
                    sv.escrow_minor = max(0, sv.escrow_minor - rem_m)
            st_pts = 2 if action == "transmit_data" else 4
            self.world.trade.award_standing(pid, sv.standing_faction, st_pts)
            sv.status = "TRANSMITTED" if action == "transmit_data" else "COMPLETED"
            sv.completed_ns = now_ns
            sv.revision += 1
            sv.updated_ns = now_ns
            if hasattr(self.world, "atmosphere") and hasattr(self.world.atmosphere, "emit_payoff"):
                self.world.atmosphere.emit_payoff(
                    sid,
                    kind="PAYDAY",
                    title="Science Survey Settled" if action == "deliver_sample" else "Science Telemetry Transmitted",
                    subtitle=sv.title,
                    metrics=[
                        {"label": "PAYOUT", "value": f"+{sv.settled_minor / float(CURRENCY_MINOR_PER_CR):.0f} Cr"},
                        {"label": "STANDING", "value": f"+{st_pts}"},
                        {"label": "RAD", "value": f"{sv.sampled_radiation_msv_hr:.1f} mSv/h"},
                    ],
                    epoch_ns=now_ns,
                )
            self.ensure_boards_populated(now_ns)
            if self.on_mutated:
                self.on_mutated(sid)
            return self._store_idempotent(pid, cid_k, dig, {
                "ok": True,
                "action": action,
                "survey": sv.to_dict(),
                "settled_minor": sv.settled_minor,
                "standing_awarded": st_pts,
            })

        if action == "cancel_survey":
            sv_id = str(payload.get("survey_id", "")).strip()
            sv = self.surveys.get(sv_id)
            if sv is None or not sv.is_visible_to(sid, pid):
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": "unknown_survey", "http_status": 404})
            if sv.status not in ("ACTIVE", "SAMPLED"):
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": f"cannot_cancel_survey:{sv.status}", "http_status": 409})
            if sv.assigned_ship_id != sid and sv.assigned_account_id != pid and not self.world.auth.is_admin(pid):
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": "not_survey_assignee", "http_status": 403})
            if not self._cancel_survey_record(sv, now_ns, reason="survey_cancelled"):
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": "survey_escrow_refund_failed", "http_status": 500})
            self.ensure_boards_populated(now_ns)
            if self.on_mutated:
                self.on_mutated(sid)
            return self._store_idempotent(pid, cid_k, dig, {"ok": True, "action": action, "survey": sv.to_dict()})

        # 3. Slingshot Racing Circuits
        if action == "enter_race":
            circ_id = str(payload.get("circuit_id", "")).strip()
            circuits = self._circuits_for_catalogue()
            circ = circuits.get(circ_id)
            if circ is None:
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": "unknown_circuit", "http_status": 404})
            if circ.race_class == "RACING_LIGHT" and role_cls not in RACING_LIGHT_ROLES:
                return self._store_idempotent(pid, cid_k, dig, {
                    "ok": False,
                    "reason": "hull_class_ineligible_for_race",
                    "required_class": circ.race_class,
                    "ship_role": role_cls,
                    "http_status": 409,
                })
            if any(r.ship_id == sid and r.status == "ACTIVE" for r in self.race_runs.values()):
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": "ship_already_in_active_race", "http_status": 409})
            if node.primary_body_id != circ.body_id:
                return self._store_idempotent(pid, cid_k, dig, {
                    "ok": False, "reason": "wrong_race_body", "http_status": 409,
                })
            cooldown_s = max(600, int(round(RACE_PURSE_COOLDOWN_S * self._cooldown_multiplier())))
            for prior in self.race_runs.values():
                if prior.circuit_id != circ_id or (prior.account_id != pid and prior.ship_id != sid):
                    continue
                if prior.status == "ACTIVE":
                    return self._store_idempotent(pid, cid_k, dig, {
                        "ok": False, "reason": "captain_already_in_active_circuit", "http_status": 409,
                    })
                if prior.status == "FINISHED" and prior.payout_minor > 0 and prior.finished_ns is not None:
                    next_entry_ns = prior.finished_ns + cooldown_s * NS_PER_SECOND
                    if now_ns < next_entry_ns:
                        return self._store_idempotent(pid, cid_k, dig, {
                            "ok": False, "reason": "circuit_purse_cooldown",
                            "retry_in_sim_s": math.ceil((next_entry_ns - now_ns) / NS_PER_SECOND),
                            "http_status": 409,
                        })
            esc_wid = self._ensure_escrow_wallet()
            payer_wid, is_co = self._resolve_payer_wallet(sid, pid)
            self.world.trade.ensure_wallet(payer_wid, initial_minor=0)
            if int(self.world.trade.wallets[payer_wid]["balance_minor"]) < circ.entry_fee_minor:
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": "insufficient_funds", "required_minor": circ.entry_fee_minor, "http_status": 400})
            supp_m = max(0, circ.gold_payout_minor - circ.entry_fee_minor)
            funding_wid = self._funding_wallet_id()
            if int(self.world.trade.wallets[funding_wid]["balance_minor"]) < supp_m:
                return self._store_idempotent(pid, cid_k, dig, {
                    "ok": False, "reason": "prize_pool_unavailable", "http_status": 409,
                })
            run_id = f"race_{circ_id[:12]}_{self._next_seq()}"
            ok_fee, err_fee = self.world.trade._transfer_money(
                debit_wallet_id=payer_wid,
                credit_wallet_id=esc_wid,
                amount_minor=circ.entry_fee_minor,
                settlement_ref=f"race_entry:{self.world.trade.universe_id}:{run_id}",
                reason=f"slingshot_race_entry:{circ_id}",
                epoch_ns=now_ns,
            )
            if not ok_fee:
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": err_fee or "entry_fee_failed", "http_status": 400})
            if err_fee != "already_settled" and is_co and hasattr(self.world, "companies"):
                self.world.companies.record_ship_expense(sid, "OTHER", circ.entry_fee_minor, f"Slingshot Race Entry: {circ.title}", now_ns)
            if supp_m > 0:
                ok_s, err_s = self.world.trade._transfer_money(
                    debit_wallet_id=funding_wid,
                    credit_wallet_id=esc_wid,
                    amount_minor=supp_m,
                    settlement_ref=f"race_pool:{self.world.trade.universe_id}:{run_id}",
                    reason=f"slingshot_race_pool:{circ_id}",
                    epoch_ns=now_ns,
                )
                if not ok_s:
                    return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": err_s or "prize_pool_failed", "http_status": 500})
            run = RaceRun(
                run_id=run_id,
                circuit_id=circ_id,
                ship_id=sid,
                hull_id=hull_id,
                account_id=pid,
                started_ns=now_ns,
                entry_fee_minor=circ.entry_fee_minor,
                prize_escrow_minor=circ.entry_fee_minor + supp_m,
                purse_wallet_id=funding_wid,
            )
            self.race_runs[run_id] = run
            if self.on_mutated:
                self.on_mutated(sid)
            return self._store_idempotent(pid, cid_k, dig, {"ok": True, "action": action, "race_run": run.to_dict(now_ns=now_ns), "circuit": circ.to_dict()})

        if action == "abandon_race":
            run_id = str(payload.get("run_id", "")).strip()
            run = self.race_runs.get(run_id) or next((r for r in self.race_runs.values() if r.ship_id == sid and r.status == "ACTIVE"), None)
            if run is None or run.status != "ACTIVE" or run.ship_id != sid:
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": "no_active_race_run", "http_status": 404})
            if not self._close_abandoned_race(run, now_ns):
                return self._store_idempotent(pid, cid_k, dig, {
                    "ok": False, "reason": "race_escrow_return_failed", "http_status": 500,
                })
            if self.on_mutated:
                self.on_mutated(sid)
            return self._store_idempotent(pid, cid_k, dig, {"ok": True, "action": action, "race_run": run.to_dict(now_ns=now_ns)})

        # 4. Armed Convoy Escort Contracts
        if action == "post_escort":
            dest_st = str(payload.get("dest_station_id", "")).strip()
            if dest_st not in self.world.catalogue.stations:
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": "unknown_destination_station", "http_status": 400})
            reward_cr = max(50.0, min(5_000.0, float(payload.get("reward_cr") or 300.0)))
            reward_m = int(round(reward_cr * CURRENCY_MINOR_PER_CR))
            payer_wid, is_co = self._resolve_payer_wallet(sid, pid)
            self.world.trade.ensure_wallet(payer_wid, initial_minor=0)
            if int(self.world.trade.wallets[payer_wid]["balance_minor"]) < reward_m:
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": "insufficient_funds", "required_minor": reward_m, "http_status": 400})
            eid = f"esc_plr_{self._next_seq()}"
            esc_wid = self._ensure_escrow_wallet()
            ok_e, err_e = self.world.trade._transfer_money(
                debit_wallet_id=payer_wid,
                credit_wallet_id=esc_wid,
                amount_minor=reward_m,
                settlement_ref=f"escort_post:{self.world.trade.universe_id}:{eid}",
                reason=f"player_escort_escrow:{sid}",
                epoch_ns=now_ns,
            )
            if not ok_e:
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": err_e or "escrow_failed", "http_status": 400})
            orig_st = str(node.docked_station_id or "ceres_low_depot")
            title = str(payload.get("title") or f"Escort {sid} ({hull_id}) -> {dest_st}").strip()[:80]
            if err_e != "already_settled" and is_co and hasattr(self.world, "companies"):
                self.world.companies.record_ship_expense(sid, "OTHER", reward_m, f"Convoy Escort Posted: {title}", now_ns)
            esc = EscortContract(
                escort_id=eid,
                code=f"ESC-PLR-{self._seq}",
                title=title,
                issuer_kind="PLAYER_POSTED",
                issuer_account_id=pid,
                issuer_wallet_id=payer_wid,
                convoy_ship_id=sid,
                origin_station_id=orig_st,
                dest_station_id=dest_st,
                reward_minor=reward_m,
                escrow_minor=reward_m,
                created_ns=now_ns,
                updated_ns=now_ns,
            )
            self.escorts[eid] = esc
            if self.on_mutated:
                self.on_mutated(sid)
            return self._store_idempotent(pid, cid_k, dig, {"ok": True, "action": action, "escort": esc.to_dict()})

        if action == "accept_escort":
            eid = str(payload.get("escort_id", "")).strip()
            esc = self.escorts.get(eid)
            if esc is None:
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": "unknown_escort", "http_status": 404})
            if esc.status != "OFFERED":
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": f"escort_not_offered:{esc.status}", "http_status": 409})
            if esc.convoy_ship_id == sid:
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": "cannot_escort_self", "http_status": 400})
            if esc.escrow_minor <= 0:
                esc_wid = self._ensure_escrow_wallet()
                ok_e, err_e = self.world.trade._transfer_money(
                    debit_wallet_id=esc.issuer_wallet_id,
                    credit_wallet_id=esc_wid,
                    amount_minor=esc.reward_minor,
                    settlement_ref=f"escort_escrow:{self.world.trade.universe_id}:{esc.escort_id}",
                    reason=f"convoy_escort_escrow:{esc.code}",
                    epoch_ns=now_ns,
                )
                if not ok_e:
                    return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": err_e or "escrow_failed", "http_status": 400})
                if err_e != "already_settled":
                    esc.escrow_minor = esc.reward_minor
            esc.status = "ACTIVE"
            esc.escort_ship_id = sid
            esc.escort_account_id = pid
            esc.revision += 1
            esc.updated_ns = now_ns
            if self.on_mutated:
                self.on_mutated(sid)
            return self._store_idempotent(pid, cid_k, dig, {"ok": True, "action": action, "escort": esc.to_dict()})

        if action == "cancel_escort":
            eid = str(payload.get("escort_id", "")).strip()
            esc = self.escorts.get(eid)
            if esc is None:
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": "unknown_escort", "http_status": 404})
            if esc.status not in ("OFFERED", "ACTIVE"):
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": f"cannot_cancel_escort:{esc.status}", "http_status": 409})
            if esc.issuer_account_id != pid and esc.escort_account_id != pid and not self.world.auth.is_admin(pid):
                return self._store_idempotent(pid, cid_k, dig, {"ok": False, "reason": "not_escort_party", "http_status": 403})
            if esc.escrow_minor > 0:
                self._refund_escort_to_issuer(
                    esc,
                    now_ns,
                    tag="escort_cancel",
                    reason=f"convoy_escort_cancelled:{esc.code}",
                )
            esc.status = "CANCELLED"
            esc.updated_ns = now_ns
            esc.revision += 1
            if self.on_mutated:
                self.on_mutated(sid)
            return self._store_idempotent(pid, cid_k, dig, {"ok": True, "action": action, "escort": esc.to_dict()})

        # Convenience forwarders for He-3 fusion pellet refueling & crew radiation decontamination
        if action == "refuel_fusion_pellets":
            payer_wid, _is_co = self._resolve_payer_wallet(sid, pid)
            req_d: dict[str, Any] = {"service": "refuel_fusion_pellets", "amount_kg": payload.get("amount_kg", 4.0)}
            if cmd_id:
                req_d["command_id"] = cmd_id
            return self.world.trade.request_service(
                ship_id=sid,
                principal_id=pid,
                request=req_d,
                payer_wallet_id=payer_wid,
            )

        if action == "decontaminate_crew":
            return self.world.crew_ops.handle_action(
                ship_id=sid,
                principal_id=pid,
                payload={"action": "decontaminate_crew", "command_id": cmd_id},
            )

        return {"ok": False, "reason": f"unsupported_fleet_ops_action:{action}", "http_status": 400}

    def build_ship_view(self, ship_id: str, *, account_id: str | None = None) -> dict[str, Any]:
        sid = str(ship_id)
        now_ns = int(self.world.runtime.clock.sim_time_ns) if self.world is not None else 0
        self.ensure_boards_populated(now_ns)
        node = self.world.scheduler.nodes.get(sid) if self.world is not None else None
        eng = node.engineering if node is not None else None
        fitted = self._ship_fitted_hull(sid)
        hull_cls = self.ship_berth_size_class(sid)
        lab_tier = max(0, int(fitted.get("science_lab_tier", 0))) if fitted else 0
        sens_mult = hull_sensor_range_multiplier(fitted) if fitted else 1.0
        readiness = self.world.crew_ops.crew_readiness_for_ship(sid) if (self.world is not None and hasattr(self.world, "crew_ops")) else {}

        # Station berth compatibility & nearest tender standoff info
        station_berths: list[dict[str, Any]] = []
        tender_target: dict[str, Any] | None = None
        if node is not None and self.world is not None:
            for st_id, st in sorted(self.world.catalogue.stations.items()):
                if not st.public_visible or st.parent_body_id != node.primary_body_id:
                    continue
                st_cls = station_max_berth_size_class(st)
                fits = BERTH_SIZE_RANK.get(hull_cls, 2) <= BERTH_SIZE_RANK.get(st_cls, 3)
                ok_st, dist_m, vrel_mps, st_reason = self._standoff_check(sid, st_id, now_ns)
                row = {
                    "station_id": st_id,
                    "name": st.name,
                    "max_berth_size": st_cls,
                    "direct_dock_allowed": fits,
                    "tender_in_range": ok_st and node.fidelity != "DOCKED",
                    "tender_target_id": f"tender:{st_id}",
                    "distance_m": round(dist_m, 1) if math.isfinite(dist_m) else None,
                    "rel_speed_mps": round(vrel_mps, 2) if math.isfinite(vrel_mps) else None,
                    "status_reason": st_reason,
                }
                station_berths.append(row)
                if row["tender_in_range"] and tender_target is None:
                    tender_target = row

        r_dist = math.sqrt(sum(float(x) * float(x) for x in node.position_m)) if node is not None else 1_000_000.0
        amb_rad = ambient_radiation_msv_per_hr(node.primary_body_id, r_dist) if node is not None else 0.0
        active_run = next((r for r in self.race_runs.values() if r.ship_id == sid and r.status == "ACTIVE"), None)
        circuits_map = self._circuits_for_catalogue()
        circuits = [c.to_dict() for c in circuits_map.values()]
        active_race_dict: dict[str, Any] | None = None
        if active_run is not None:
            active_race_dict = active_run.to_dict(now_ns=now_ns)
            circ_a = circuits_map.get(active_run.circuit_id)
            if circ_a is not None:
                active_race_dict["circuit_title"] = circ_a.title
                active_race_dict["body_id"] = circ_a.body_id
                active_race_dict["gate_count"] = len(circ_a.gates)
                active_race_dict["gates"] = [g.to_dict() for g in circ_a.gates]
                if 0 <= int(active_run.next_gate_index) < len(circ_a.gates):
                    ng = circ_a.gates[int(active_run.next_gate_index)]
                    active_race_dict["next_gate_label"] = ng.label
                    active_race_dict["next_gate_target_id"] = f"race_gate:{circ_a.circuit_id}:{ng.gate_index}"
                    active_race_dict["next_gate_position_bci_m"] = [round(float(v), 2) for v in ng.position_bci_m]
                    active_race_dict["next_gate_radius_m"] = float(ng.radius_m)

        surveys_out: list[dict[str, Any]] = []
        for s in sorted(self.surveys.values(), key=lambda x: (not x.private_offer, x.created_ns, x.survey_id)):
            if not s.is_visible_to(sid, account_id) or s.status not in ("OFFERED", "ACTIVE", "SAMPLED"):
                continue
            sd = s.to_dict()
            sd["rendezvous_target_id"] = f"survey:{s.survey_id}"
            if node is not None and s.target_body_id == node.primary_body_id and s.target_deposit_id and hasattr(self.world, "mining"):
                dep_st = self.world.mining.get_deposit_state_bci(s.target_deposit_id, now_ns)
                if dep_st is not None:
                    sd["position_bci_m"] = [round(float(v), 1) for v in dep_st[1]]
            surveys_out.append(sd)

        escorts_out: list[dict[str, Any]] = []
        for e in sorted(self.escorts.values(), key=lambda x: (x.created_ns, x.escort_id)):
            if e.status not in ("OFFERED", "ACTIVE"):
                continue
            ed = e.to_dict()
            ed["rendezvous_target_id"] = f"escort:{e.escort_id}"
            ed["formation_radius_m"] = float(ESCORT_FORMATION_MAX_M)
            conv_n = self.world.scheduler.nodes.get(e.convoy_ship_id) if self.world is not None else None
            if conv_n is not None and conv_n.fidelity != "DESTROYED":
                ed["convoy_body_id"] = conv_n.primary_body_id
                ed["convoy_position_bci_m"] = [round(float(v), 1) for v in conv_n.position_m]
            escorts_out.append(ed)

        return {
            "ok": True,
            "ship_id": sid,
            "hull_berth_size": hull_cls,
            "science_lab_tier": lab_tier,
            "sensor_range_multiplier": sens_mult,
            "crew_readiness": readiness,
            "propellant": {
                "main_fuel_kg": round(float(eng.main_fuel_kg), 2) if eng else 0.0,
                "main_fuel_cap_kg": round(float(eng.main_fuel_cap_kg), 2) if eng else 0.0,
                "fusion_pellets_kg": round(float(getattr(eng, "fusion_pellets_kg", 12.0)), 3) if eng else 12.0,
                "fusion_pellets_cap_kg": round(float(getattr(eng, "fusion_pellets_cap_kg", 12.0)), 3) if eng else 12.0,
                "drive_family": str(getattr(node.profile, "family", "")) if node is not None else "",
            },
            "environment": {
                "ambient_radiation_msv_hr": round(amb_rad, 3),
                "radiation_dose_msv": round(float(getattr(eng, "radiation_dose_msv", 0.0)), 2) if eng else 0.0,
                "structural_fatigue": round(float(getattr(eng, "structural_fatigue", 0.0)), 4) if eng else 0.0,
            },
            "station_berths": station_berths[:12],
            "tender_ready_station": tender_target,
            "surveys": surveys_out,
            "public_survey_resample_s": max(60, int(round(PUBLIC_SURVEY_RESAMPLE_S * self._cooldown_multiplier()))),
            "race_purse_cooldown_s": max(600, int(round(RACE_PURSE_COOLDOWN_S * self._cooldown_multiplier()))),
            "circuits": circuits,
            "active_race": active_race_dict,
            "race_leaderboard": list(self.race_leaderboard[:12]),
            "escorts": escorts_out,
            "recent_tenders": list(self.tender_receipts[-6:]),
        }

    def ship_summary_compact(self, ship_id: str) -> dict[str, Any]:
        sid = str(ship_id)
        if self.world is None or sid not in self.world.scheduler.nodes:
            return {}
        now_ns = int(self.world.runtime.clock.sim_time_ns)
        node = self.world.scheduler.nodes[sid]
        eng = node.engineering
        readiness = self.world.crew_ops.crew_readiness_for_ship(sid) if hasattr(self.world, "crew_ops") else {}
        act_sv = next((s for s in self.surveys.values() if not s.private_offer and s.assigned_ship_id == sid and s.status in ("ACTIVE", "SAMPLED")), None)
        act_rc = next((r for r in self.race_runs.values() if r.ship_id == sid and r.status == "ACTIVE"), None)
        act_es = next((e for e in self.escorts.values() if e.escort_ship_id == sid and e.status == "ACTIVE"), None)
        circuits_map = self._circuits_for_catalogue()
        rc_circ = circuits_map.get(act_rc.circuit_id) if act_rc is not None else None
        rc_next_tid = ""
        rc_next_lbl = ""
        rc_gates: list[dict[str, Any]] = []
        if act_rc is not None and rc_circ is not None:
            rc_gates = [g.to_dict() for g in rc_circ.gates]
            if 0 <= int(act_rc.next_gate_index) < len(rc_circ.gates):
                ng = rc_circ.gates[int(act_rc.next_gate_index)]
                rc_next_tid = f"race_gate:{rc_circ.circuit_id}:{ng.gate_index}"
                rc_next_lbl = ng.label
        es_conv = self.world.scheduler.nodes.get(act_es.convoy_ship_id) if (act_es is not None) else None
        st_berth_map = {
            st_id: station_max_berth_size_class(st)
            for st_id, st in sorted(self.world.catalogue.stations.items())
            if st.public_visible and st.parent_body_id == node.primary_body_id
        }
        sv_pos: list[float] | None = None
        if act_sv is not None and act_sv.target_body_id == node.primary_body_id and act_sv.target_deposit_id and hasattr(self.world, "mining"):
            dep_st = self.world.mining.get_deposit_state_bci(act_sv.target_deposit_id, now_ns)
            if dep_st is not None:
                sv_pos = [round(float(v), 1) for v in dep_st[1]]
        return {
            "hull_berth_size": self.ship_berth_size_class(sid),
            "min_crew": int(readiness.get("min_crew", 2)),
            "crew_shortfall": int(readiness.get("crew_shortfall", 0)),
            "readiness": float(readiness.get("readiness", 1.0)),
            "fusion_pellets_kg": round(float(getattr(eng, "fusion_pellets_kg", 12.0)), 2),
            "radiation_dose_msv": round(float(getattr(eng, "radiation_dose_msv", 0.0)), 1),
            "structural_fatigue": round(float(getattr(eng, "structural_fatigue", 0.0)), 3),
            "station_berth_classes": st_berth_map,
            "active_survey": act_sv.title if act_sv else "",
            "active_survey_id": act_sv.survey_id if act_sv else "",
            "active_survey_status": act_sv.status if act_sv else "",
            "active_survey_target_id": f"survey:{act_sv.survey_id}" if act_sv else "",
            "active_survey_body_id": act_sv.target_body_id if act_sv else "",
            "active_survey_sponsor_station_id": act_sv.sponsor_station_id if act_sv else "",
            "active_survey_bounty_cr": round(int(act_sv.bounty_minor) / float(CURRENCY_MINOR_PER_CR), 2) if act_sv else 0.0,
            "active_survey_pos_m": sv_pos,
            "active_race": act_rc.circuit_id if act_rc else "",
            "active_race_run_id": act_rc.run_id if act_rc else "",
            "active_race_title": rc_circ.title if rc_circ else "",
            "active_race_body_id": rc_circ.body_id if rc_circ else "",
            "active_race_next_gate_idx": int(act_rc.next_gate_index) if act_rc else 0,
            "active_race_gate_count": len(rc_circ.gates) if rc_circ else 0,
            "active_race_next_gate_label": rc_next_lbl,
            "active_race_next_gate_target_id": rc_next_tid,
            "active_race_gates": rc_gates,
            "active_escort": act_es.title if act_es else "",
            "active_escort_id": act_es.escort_id if act_es else "",
            "active_escort_target_id": f"escort:{act_es.escort_id}" if act_es else "",
            "active_escort_convoy_id": act_es.convoy_ship_id if act_es else "",
            "active_escort_dest_station_id": act_es.dest_station_id if act_es else "",
            "active_escort_reward_cr": round(int(act_es.reward_minor) / float(CURRENCY_MINOR_PER_CR), 2) if act_es else 0.0,
            "active_escort_distance_m": round(float(act_es.last_distance_m), 1) if act_es else 0.0,
            "active_escort_body_id": es_conv.primary_body_id if es_conv is not None else "",
            "active_escort_convoy_pos_m": [round(float(v), 1) for v in es_conv.position_m] if es_conv is not None else None,
        }

    def export_state(self) -> dict[str, Any]:
        return {
            "last_step_ns": int(self.last_step_ns),
            "seq": int(self._seq),
            "surveys": [self.surveys[k].to_dict() for k in sorted(self.surveys.keys())],
            "race_runs": [self.race_runs[k].to_dict() for k in sorted(self.race_runs.keys())],
            "race_leaderboard": list(self.race_leaderboard[:60]),
            "escorts": [self.escorts[k].to_dict() for k in sorted(self.escorts.keys())],
            "tender_receipts": list(self.tender_receipts[-30:]),
            "command_cache": {
                f"{k[0]}::{k[1]}": [v[0], v[1]] for k, v in sorted(self._command_cache.items())
            },
        }

    def restore_state(self, saved: dict[str, Any]) -> None:
        if not isinstance(saved, dict):
            return
        self.last_step_ns = int(saved.get("last_step_ns", 0))
        self._seq = int(saved.get("seq", 0))
        self.surveys = {
            str(s["survey_id"]): ScienceSurveyContract.from_dict(s)
            for s in saved.get("surveys", ())
            if isinstance(s, dict) and s.get("survey_id")
        }
        self.race_runs = {
            str(r["run_id"]): RaceRun.from_dict(r)
            for r in saved.get("race_runs", ())
            if isinstance(r, dict) and r.get("run_id")
        }
        self.race_leaderboard = [dict(x) for x in saved.get("race_leaderboard", ()) if isinstance(x, dict)]
        self.escorts = {
            str(e["escort_id"]): EscortContract.from_dict(e)
            for e in saved.get("escorts", ())
            if isinstance(e, dict) and e.get("escort_id")
        }
        self.tender_receipts = [dict(x) for x in saved.get("tender_receipts", ()) if isinstance(x, dict)]
        self._command_cache = {}
        for k, pair in (saved.get("command_cache") or {}).items():
            if "::" in str(k) and isinstance(pair, list) and len(pair) == 2:
                pid, cid = str(k).split("::", 1)
                self._command_cache[(pid, cid)] = (str(pair[0]), dict(pair[1]))
