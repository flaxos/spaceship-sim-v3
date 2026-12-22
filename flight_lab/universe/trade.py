"""Physical trade, finite station/ship inventories, berth/stock reservations, escrow & ledger settlement (PU-10, A16, A23, A25, A31)."""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import math
import sqlite3
from typing import Any, Callable
import uuid

from .clock import NS_PER_SECOND
from .ephemeris import CelestialCatalogue
from .propulsion import (
    DRIVE_REFIT_COST_MINOR,
    G0_MPS2,
    REFITTABLE_DRIVE_PROFILES,
    get_propulsion_profile,
    is_refittable_drive_profile,
    list_refittable_drive_profiles,
    starter_engineering_specs_for_drive,
)
from .scheduler import HybridPropagationScheduler


MINOR_PER_UNIT = 1_000       # 1 unit = 1,000 minor units (gram resolution for kg commodities)
CURRENCY_MINOR_PER_CR = 100  # 1.00 Cr = 100 minor credits


def _canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class CommoditySpec:
    commodity_id: str
    name: str
    unit: str
    kg_per_minor_unit: float
    base_price_minor: int        # minor credits per whole unit (1,000 minor_units)
    min_price_minor: int
    max_price_minor: int
    target_stock_minor: int
    default_station_cap_minor: int = 50_000_000
    storable_in_cargo: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "commodity_id": self.commodity_id,
            "name": self.name,
            "unit": self.unit,
            "kg_per_minor_unit": float(self.kg_per_minor_unit),
            "base_price_minor": int(self.base_price_minor),
            "min_price_minor": int(self.min_price_minor),
            "max_price_minor": int(self.max_price_minor),
            "target_stock_minor": int(self.target_stock_minor),
        }


COMMODITY_SPECS: dict[str, CommoditySpec] = {
    "main_fuel_kg": CommoditySpec("main_fuel_kg", "Main Reaction Propellant", "kg", 0.001, 200, 80, 700, 10_000_000),
    "rcs_fuel_kg": CommoditySpec("rcs_fuel_kg", "RCS Monopropellant", "kg", 0.001, 300, 120, 900, 2_400_000),
    "o2_kg": CommoditySpec("o2_kg", "Breathable Oxygen", "kg", 0.001, 160, 60, 500, 1_500_000),
    "repair_units": CommoditySpec("repair_units", "Structural Repair Modules", "unit", 0.010, 4_000, 1_500, 12_000, 60_000),
    "water_ice_kg": CommoditySpec("water_ice_kg", "Refined Water Ice", "kg", 0.001, 140, 50, 480, 5_000_000),
    "volatiles_kg": CommoditySpec("volatiles_kg", "Industrial Volatiles", "kg", 0.001, 240, 90, 780, 3_000_000),
    "refined_ore_kg": CommoditySpec("refined_ore_kg", "Refined Structural Alloy", "kg", 0.001, 360, 140, 1_100, 3_000_000),
    "rations_kg": CommoditySpec("rations_kg", "Crew Rations", "kg", 0.001, 280, 100, 850, 2_500_000),
    "medical_kg": CommoditySpec("medical_kg", "Medical & Rad-Chelation Packs", "kg", 0.001, 650, 250, 1_900, 1_200_000),
    "machine_parts_kg": CommoditySpec("machine_parts_kg", "Precision Drive & Reactor Spares", "kg", 0.001, 820, 320, 2_400, 1_500_000),
    "he3_kg": CommoditySpec("he3_kg", "D-He3 Fusion Feedstock", "kg", 0.001, 2_200, 900, 6_500, 900_000),
    "reactor_pellets_kg": CommoditySpec("reactor_pellets_kg", "Inertial Confinement Pellets", "kg", 0.001, 1_500, 600, 4_500, 1_000_000),
}

SERVICE_PRICES_MINOR: dict[str, tuple[str, int]] = {
    "refuel_main": ("main_fuel_kg", 200),
    "refuel_rcs": ("rcs_fuel_kg", 300),
    "resupply_o2": ("o2_kg", 160),
    "repair_hull": ("repair_units", 4_000),
}


@dataclass
class InventorySlot:
    entity_id: str
    commodity_id: str
    quantity_minor: int
    capacity_minor: int


@dataclass
class ReservationRecord:
    reservation_id: str
    entity_id: str
    commodity_id: str
    direction: str          # OUT | IN
    quantity_minor: int
    expires_ns: int
    status: str = "ACTIVE"  # ACTIVE | CONSUMED | RELEASED | EXPIRED
    contract_id: str | None = None


@dataclass
class CargoLot:
    lot_id: str
    commodity_id: str
    quantity_minor: int
    custodian_entity_id: str
    owner_account_id: str
    contract_id: str | None = None
    status: str = "HOLD"    # HOLD | RESERVED | TRANSIT | DELIVERED | LOST | SALVAGED | RELEASED
    wreck_id: str | None = None
    created_ns: int = 0
    updated_ns: int = 0

    def to_dict(self) -> dict[str, Any]:
        spec = COMMODITY_SPECS[self.commodity_id]
        return {
            "lot_id": self.lot_id,
            "commodity_id": self.commodity_id,
            "quantity_minor": int(self.quantity_minor),
            "mass_kg": round(self.quantity_minor * spec.kg_per_minor_unit, 6),
            "custodian_entity_id": self.custodian_entity_id,
            "owner_account_id": self.owner_account_id,
            "contract_id": self.contract_id,
            "status": self.status,
            "wreck_id": self.wreck_id,
            "created_ns": str(self.created_ns),
            "updated_ns": str(self.updated_ns),
        }


@dataclass
class BerthReservation:
    berth_res_id: str
    station_id: str
    berth_id: str
    ship_id: str
    account_id: str
    purpose: str
    expires_ns: int
    status: str = "ACTIVE"  # ACTIVE | DOCKED | RELEASED | EXPIRED
    created_ns: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "berth_res_id": self.berth_res_id,
            "station_id": self.station_id,
            "berth_id": self.berth_id,
            "ship_id": self.ship_id,
            "account_id": self.account_id,
            "purpose": self.purpose,
            "expires_ns": str(self.expires_ns),
            "status": self.status,
            "created_ns": str(self.created_ns),
        }


@dataclass
class TransferJob:
    transfer_id: str
    ship_id: str
    station_id: str
    berth_id: str
    direction: str                  # LOAD | UNLOAD | SERVICE
    commodity_id: str | None
    service_kind: str | None
    target_minor: int
    moved_minor: int = 0
    unit_price_minor: int = 0
    rate_minor_s: float = 25_000.0  # 25.0 kg/s default
    contract_id: str | None = None
    lot_id: str | None = None
    reservation_id: str | None = None
    command_id: str | None = None
    principal_id: str = ""
    status: str = "ACTIVE"          # ACTIVE | COMPLETED | PAUSED | CANCELLED | FAILED
    remainder_minor: float = 0.0
    last_epoch_ns: int = 0
    movement_seq: int = 0
    paid_minor: int = 0
    settlement_ref: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "transfer_id": self.transfer_id,
            "ship_id": self.ship_id,
            "station_id": self.station_id,
            "berth_id": self.berth_id,
            "direction": self.direction,
            "commodity_id": self.commodity_id,
            "service_kind": self.service_kind,
            "target_minor": int(self.target_minor),
            "moved_minor": int(self.moved_minor),
            "pct": round(100.0 * self.moved_minor / max(1, self.target_minor), 2),
            "unit_price_minor": int(self.unit_price_minor),
            "rate_minor_s": float(self.rate_minor_s),
            "contract_id": self.contract_id,
            "lot_id": self.lot_id,
            "status": self.status,
            "last_epoch_ns": str(self.last_epoch_ns),
        }


@dataclass
class EscrowHold:
    contract_id: str
    holder_wallet_id: str
    issuer_wallet_id: str
    amount_minor: int
    released_minor: int = 0
    refunded_minor: int = 0
    status: str = "LOCKED"  # LOCKED | SETTLED | REFUNDED


@dataclass
class FreightContract:
    contract_id: str
    title: str
    source_station_id: str
    dest_station_id: str
    commodity_id: str
    quantity_minor: int
    reward_minor: int
    deadline_ns: int
    partial_policy: str = "ALL_OR_NOTHING"  # ALL_OR_NOTHING | PRO_RATA
    issuer_wallet_id: str = ""
    assigned_ship_id: str | None = None
    assigned_account_id: str | None = None
    source_res_id: str | None = None
    dest_res_id: str | None = None
    lot_id: str | None = None
    loaded_minor: int = 0
    delivered_minor: int = 0
    status: str = "OFFERED"  # OFFERED | RESERVED | ACCEPTED | IN_PROGRESS | COMPLETED | FAILED | EXPIRED | CANCELLED
    revision: int = 1
    mission_kind: str = "CARGO"  # CARGO | RESUPPLY | SALVAGE | RESCUE | ESCORT | PATROL | SURVEY | MAINTENANCE
    source: str = "SEED"  # SEED | DEMAND | FAILURE | RELIEF

    def to_dict(self) -> dict[str, Any]:
        spec = COMMODITY_SPECS[self.commodity_id]
        return {
            "contract_id": self.contract_id,
            "title": self.title,
            "source_station_id": self.source_station_id,
            "dest_station_id": self.dest_station_id,
            "commodity_id": self.commodity_id,
            "quantity_minor": int(self.quantity_minor),
            "quantity_kg": round(self.quantity_minor * spec.kg_per_minor_unit, 3),
            "mass_kg": round(self.quantity_minor * spec.kg_per_minor_unit, 3),
            "loaded_minor": int(self.loaded_minor),
            "loaded_kg": round(self.loaded_minor * spec.kg_per_minor_unit, 3),
            "delivered_minor": int(self.delivered_minor),
            "delivered_kg": round(self.delivered_minor * spec.kg_per_minor_unit, 3),
            "reward_minor": int(self.reward_minor),
            "reward_cr": round(self.reward_minor / float(CURRENCY_MINOR_PER_CR), 2),
            "deadline_ns": str(self.deadline_ns),
            "partial_policy": self.partial_policy,
            "assigned_ship_id": self.assigned_ship_id,
            "assigned_account_id": self.assigned_account_id,
            "lot_id": self.lot_id,
            "status": self.status,
            "revision": int(self.revision),
            "mission_kind": self.mission_kind,
            "source": self.source,
        }


class PhysicalTradeEngine:
    """Authoritative persistent physical commerce, cargo custody, escrow, reservations & double-entry ledger."""

    def __init__(
        self,
        catalogue: CelestialCatalogue,
        scheduler: HybridPropagationScheduler,
        *,
        universe_id: str = "ceres",
        initial_stocks: dict[str, dict[str, float]] | None = None,
        on_trade_mutated: Callable[[str | None, bool], None] | None = None,
        commodity_specs: dict[str, CommoditySpec] | None = None,
    ) -> None:
        self.catalogue = catalogue
        self.scheduler = scheduler
        self.universe_id = str(universe_id)
        self.on_trade_mutated = on_trade_mutated
        self.on_service_applied: Callable[[str], None] | None = None
        self.commodity_specs: dict[str, CommoditySpec] = (
            dict(commodity_specs) if commodity_specs is not None else dict(COMMODITY_SPECS)
        )

        self.inventory: dict[tuple[str, str], InventorySlot] = {}
        self.reservations: dict[str, ReservationRecord] = {}
        self.cargo_lots: dict[str, CargoLot] = {}
        self.berth_reservations: dict[str, BerthReservation] = {}
        self.transfer_jobs: dict[str, TransferJob] = {}
        self.contracts: dict[str, FreightContract] = {}
        self.escrows: dict[str, EscrowHold] = {}

        # Double-entry financial ledger & wallets
        self.wallets: dict[str, dict[str, Any]] = {}
        self.seed_capital_minor: int = 0
        self.money_ledger: list[dict[str, Any]] = []
        self.settled_refs: set[str] = set()
        self.commodity_ledger: list[dict[str, Any]] = []
        self.baseline_inventory_minor: dict[str, int] = {cid: 0 for cid in self.commodity_specs}
        self.recipe_produced_minor: dict[str, int] = {cid: 0 for cid in self.commodity_specs}
        self.recipe_consumed_minor: dict[str, int] = {cid: 0 for cid in self.commodity_specs}
        self.upkeep_consumed_minor: dict[str, int] = {cid: 0 for cid in self.commodity_specs}
        self.service_consumed_minor: dict[str, int] = {cid: 0 for cid in self.commodity_specs}
        self.lost_cargo_minor: dict[str, int] = {cid: 0 for cid in self.commodity_specs}
        self.phantom_replenishments: int = 0
        self.command_cache: dict[tuple[str, str], tuple[str, dict[str, Any]]] = {}
        self._event_seq: int = 0
        self._dirty_sql: bool = True

        self._bootstrap_defaults(initial_stocks=initial_stocks)

    @classmethod
    def from_saved(
        cls,
        catalogue: CelestialCatalogue,
        scheduler: HybridPropagationScheduler,
        *,
        universe_id: str = "ceres",
        saved: Any = None,
        on_trade_mutated: Callable[[str | None, bool], None] | None = None,
    ) -> "PhysicalTradeEngine":
        if isinstance(saved, dict) and "inventory" in saved:
            eng = cls(catalogue, scheduler, universe_id=universe_id, on_trade_mutated=on_trade_mutated)
            eng.restore_state(saved)
            return eng
        legacy = saved if isinstance(saved, dict) else None
        return cls(catalogue, scheduler, universe_id=universe_id, initial_stocks=legacy, on_trade_mutated=on_trade_mutated)

    def _next_seq(self) -> int:
        self._event_seq += 1
        return self._event_seq

    def _bootstrap_defaults(self, *, initial_stocks: dict[str, dict[str, float]] | None = None) -> None:
        from .supply_network import default_station_stocks_for_catalogue

        self.ensure_wallet("wallet_escrow", owner_account_id=None, owner_entity_id=None, initial_minor=0)
        self.ensure_wallet("wallet_mint_sink", owner_account_id=None, owner_entity_id=None, initial_minor=10_000_000_000)

        seeded = default_station_stocks_for_catalogue(self.catalogue)
        if initial_stocks:
            for sid, vals in initial_stocks.items():
                seeded[str(sid)] = {k: float(v) for k, v in vals.items()}

        # Ensure every catalogue station has wallet + service & freight cargo inventory
        extra_freight_defaults: dict[str, dict[str, float]] = {
            "ceres_low_depot": {"water_ice_kg": 4_500.0, "machine_parts_kg": 1_200.0, "rations_kg": 1_800.0},
            "ceres_high_depot": {"volatiles_kg": 2_200.0, "water_ice_kg": 800.0, "rations_kg": 600.0},
        }
        for sid, st in sorted(self.catalogue.stations.items()):
            self.ensure_wallet(f"wallet_station_{sid}", owner_account_id=None, owner_entity_id=sid, initial_minor=50_000_000)
            st_stock = dict(seeded.get(sid, {}))
            for k, v in extra_freight_defaults.get(sid, {}).items():
                st_stock.setdefault(k, v)
            # Also seed any station archetype stock entries not yet present
            if st.initial_stocks:
                for k, v in st.initial_stocks.items():
                    st_stock.setdefault(k, float(v))
            for cid, spec in self.commodity_specs.items():
                qty_units = float(st_stock.get(cid, 0.0))
                if cid not in st_stock and cid in ("water_ice_kg", "rations_kg") and st.public_visible:
                    qty_units = 600.0
                qty_minor = max(0, int(round(qty_units * MINOR_PER_UNIT)))
                cap_minor = max(spec.default_station_cap_minor, qty_minor * 2)
                self.inventory[(sid, cid)] = InventorySlot(sid, cid, qty_minor, cap_minor)
                self.baseline_inventory_minor[cid] = self.baseline_inventory_minor.get(cid, 0) + qty_minor

        self.ensure_default_contracts(epoch_ns=0)

    def ensure_wallet(
        self,
        wallet_id: str,
        *,
        owner_account_id: str | None = None,
        owner_entity_id: str | None = None,
        initial_minor: int = 1_000_000,
    ) -> dict[str, Any]:
        wid = str(wallet_id)
        if wid not in self.wallets:
            amt = max(0, int(initial_minor))
            self.wallets[wid] = {
                "wallet_id": wid,
                "owner_account_id": owner_account_id,
                "owner_entity_id": owner_entity_id,
                "balance_minor": amt,
            }
            self.seed_capital_minor += amt
            self._dirty_sql = True
        return self.wallets[wid]

    def account_wallet_id(self, account_id: str) -> str:
        wid = f"wallet_acct_{account_id}"
        self.ensure_wallet(wid, owner_account_id=str(account_id), initial_minor=2_500_000)  # 25,000.00 Cr starter fund
        return wid

    def wallet_for_ship_owner(self, ship_id: str, fallback_account_id: str = "acc_captain") -> str:
        owner = str(fallback_account_id or "acc_captain")
        # Resolve ship owner from runtime if available via scheduler callbacks / auth
        return self.account_wallet_id(owner)

    def ensure_default_contracts(self, *, epoch_ns: int = 0) -> None:
        """Seed deterministic physical freight contracts anchored to real catalogue stations."""
        specs: list[tuple[str, str, str, str, str, float, int, float]] = [
            (
                "ctr_ceres_water_01",
                "Ceres Low → Ceres High Water-Ice Resupply",
                "ceres_low_depot", "ceres_high_depot", "water_ice_kg", 450.0, 220_000, 14.0 * 86_400.0,
            ),
            (
                "ctr_ceres_parts_02",
                "Ceres Low → Ceres High Drive Spares",
                "ceres_low_depot", "ceres_high_depot", "machine_parts_kg", 300.0, 310_000, 14.0 * 86_400.0,
            ),
        ]
        # Authored jobs draw on finite stock and skip the legacy starter-stock top-up.
        stock_backed_specs = (
            (
                "ctr_ceres_rations_return_03",
                "Ceres High → Ceres Low Crew Rations Return Load",
                "ceres_high_depot", "ceres_low_depot", "rations_kg", 250.0, 140_000, 14.0 * 86_400.0,
            ),
            (
                "ctr_saturn_titan_ice_01",
                "Enceladus → Titan Ice for the Industrial Ring",
                "enceladus_plume_harvest", "titan_industrial_hub", "water_ice_kg", 50.0, 160_000, 14.0 * 86_400.0,
            ),
        )
        for offer in stock_backed_specs:
            _, _, src, dst, commodity, quantity, _, _ = offer
            required = int(round(quantity * MINOR_PER_UNIT))
            if (
                self.available_stock_minor(src, commodity) >= required
                and self.available_capacity_minor(dst, commodity) >= required
            ):
                specs.append(offer)
        if "earth_leo_gateway" in self.catalogue.stations and "luna_shackleton_orbital" in self.catalogue.stations:
            specs.append((
                "ctr_earth_luna_med_01",
                "Earth LEO → Shackleton Medical Priority",
                "earth_leo_gateway", "luna_shackleton_orbital", "rations_kg", 350.0, 480_000, 30.0 * 86_400.0,
            ))
        if "earth_leo_gateway" in self.catalogue.stations and "mars_ares_hub" in self.catalogue.stations:
            specs.append((
                "ctr_earth_mars_parts_01",
                "Earth LEO → Ares Hub Reactor Spares",
                "earth_leo_gateway", "mars_ares_hub", "rations_kg", 400.0, 1_850_000, 360.0 * 86_400.0,
            ))
        if "ceres_low_depot" in self.catalogue.stations and "pallas_refinery" in self.catalogue.stations:
            specs.append((
                "ctr_ceres_pallas_ice_01",
                "Ceres → Pallas Refinery Coolant Ice",
                "ceres_low_depot", "pallas_refinery", "water_ice_kg", 600.0, 1_200_000, 360.0 * 86_400.0,
            ))

        # For CS-06 custom star systems without ceres_low_depot, seed conserved stock-backed starter contracts
        if "ceres_low_depot" not in self.catalogue.stations:
            pub_sids = [sid for sid, st in sorted(self.catalogue.stations.items()) if st.public_visible]
            if len(pub_sids) >= 2:
                s_a, s_b = pub_sids[0], pub_sids[1]
                for idx_c, (comm_c, qty_c, rew_c) in enumerate((("water_ice_kg", 200.0, 180_000), ("rations_kg", 150.0, 160_000))):
                    req_m = int(round(qty_c * MINOR_PER_UNIT))
                    if self.available_stock_minor(s_a, comm_c) >= req_m and self.available_capacity_minor(s_b, comm_c) >= req_m:
                        specs.append((
                            f"ctr_custom_seed_{idx_c + 1:02d}",
                            f"{self.catalogue.stations[s_a].name} → {self.catalogue.stations[s_b].name} ({COMMODITY_SPECS[comm_c].name})",
                            s_a, s_b, comm_c, qty_c, rew_c, 21.0 * 86_400.0,
                        ))
                    elif self.available_stock_minor(s_b, comm_c) >= req_m and self.available_capacity_minor(s_a, comm_c) >= req_m:
                        specs.append((
                            f"ctr_custom_seed_{idx_c + 1:02d}",
                            f"{self.catalogue.stations[s_b].name} → {self.catalogue.stations[s_a].name} ({COMMODITY_SPECS[comm_c].name})",
                            s_b, s_a, comm_c, qty_c, rew_c, 21.0 * 86_400.0,
                        ))

        for cid, title, src, dst, comm, qty_u, reward_minor, dur_s in specs:
            if cid in self.contracts:
                continue
            if src not in self.catalogue.stations or dst not in self.catalogue.stations:
                continue
            qty_m = int(round(qty_u * MINOR_PER_UNIT))
            slot = self.inventory.get((src, comm))
            if slot is None or slot.quantity_minor < qty_m:
                # Seed sufficient initial supply if station exists
                if slot is not None:
                    slot.quantity_minor = max(slot.quantity_minor, qty_m * 3)
            self.contracts[cid] = FreightContract(
                contract_id=cid,
                title=title,
                source_station_id=src,
                dest_station_id=dst,
                commodity_id=comm,
                quantity_minor=qty_m,
                reward_minor=int(reward_minor),
                deadline_ns=int(epoch_ns + round(dur_s * NS_PER_SECOND)),
                issuer_wallet_id=f"wallet_station_{dst}",
            )
        self._dirty_sql = True

    def _station_rate_minor_s(self, station_id: str, key: str, default_units_s: float) -> float:
        st = self.catalogue.stations.get(station_id)
        if st and st.service_rates and key in st.service_rates:
            val = float(st.service_rates[key])
            if math.isfinite(val) and val > 0.0:
                return val * MINOR_PER_UNIT
        return float(default_units_s) * MINOR_PER_UNIT

    def _ensure_live_indexes(self) -> None:
        if getattr(self, "_live_ready", False):
            return
        self._live_berths = {k: v for k, v in self.berth_reservations.items() if v.status == "ACTIVE"}
        self._live_reservations = {k: v for k, v in self.reservations.items() if v.status == "ACTIVE"}
        self._live_res_by_slot: dict[tuple[str, str], dict[str, ReservationRecord]] = {}
        for rid, r in self._live_reservations.items():
            self._live_res_by_slot.setdefault((r.entity_id, r.commodity_id), {})[rid] = r
        self._live_contracts = {
            k: v for k, v in self.contracts.items() if v.status in ("RESERVED", "ACCEPTED", "IN_PROGRESS")
        }
        self._live_jobs = {k: v for k, v in self.transfer_jobs.items() if v.status == "ACTIVE"}
        self._live_lots = {k: v for k, v in self.cargo_lots.items() if v.status in ("HOLD", "RESERVED", "TRANSIT")}
        self._next_expire_due_ns = 0
        self._live_ready = True

    def _track_berth(self, br: BerthReservation) -> None:
        self._ensure_live_indexes()
        self._live_berths[br.berth_res_id] = br
        if self._next_expire_due_ns == 0 or br.expires_ns < self._next_expire_due_ns:
            self._next_expire_due_ns = int(br.expires_ns)

    def _track_reservation(self, res: ReservationRecord) -> None:
        self._ensure_live_indexes()
        self._live_reservations[res.reservation_id] = res
        self._live_res_by_slot.setdefault((res.entity_id, res.commodity_id), {})[res.reservation_id] = res
        if self._next_expire_due_ns == 0 or res.expires_ns < self._next_expire_due_ns:
            self._next_expire_due_ns = int(res.expires_ns)

    def _track_contract(self, ctr: FreightContract) -> None:
        self._ensure_live_indexes()
        self._live_contracts[ctr.contract_id] = ctr
        if self._next_expire_due_ns == 0 or ctr.deadline_ns < self._next_expire_due_ns:
            self._next_expire_due_ns = int(ctr.deadline_ns)

    def _track_job(self, job: TransferJob) -> None:
        self._ensure_live_indexes()
        self._live_jobs[job.transfer_id] = job

    def _track_lot(self, lot: CargoLot) -> None:
        self._ensure_live_indexes()
        self._live_lots[lot.lot_id] = lot

    def available_stock_minor(self, station_id: str, commodity_id: str) -> int:
        slot = self.inventory.get((station_id, commodity_id))
        if slot is None:
            return 0
        self._ensure_live_indexes()
        slot_res = self._live_res_by_slot.get((station_id, commodity_id))
        if not slot_res:
            return max(0, slot.quantity_minor)
        res_out = 0
        for rid, r in list(slot_res.items()):
            if r.status != "ACTIVE":
                slot_res.pop(rid, None)
                self._live_reservations.pop(rid, None)
                continue
            if r.direction == "OUT":
                res_out += r.quantity_minor
        return max(0, slot.quantity_minor - res_out)

    def available_capacity_minor(self, station_id: str, commodity_id: str) -> int:
        slot = self.inventory.get((station_id, commodity_id))
        if slot is None:
            return 0
        self._ensure_live_indexes()
        slot_res = self._live_res_by_slot.get((station_id, commodity_id))
        if not slot_res:
            return max(0, slot.capacity_minor - slot.quantity_minor)
        res_in = 0
        for rid, r in list(slot_res.items()):
            if r.status != "ACTIVE":
                slot_res.pop(rid, None)
                self._live_reservations.pop(rid, None)
                continue
            if r.direction == "IN":
                res_in += r.quantity_minor
        return max(0, slot.capacity_minor - slot.quantity_minor - res_in)

    def unit_price_minor(self, station_id: str, commodity_id: str) -> int:
        spec = self.commodity_specs[commodity_id]
        avail = max(1, self.available_stock_minor(station_id, commodity_id))
        floor_m = max(1, spec.target_stock_minor // 8)
        ratio = float(spec.target_stock_minor) / float(max(avail, floor_m))
        raw = int(round(spec.base_price_minor * (ratio ** 0.45)))
        # Snap to nearest 10 minor credits so unit rates behave cleanly
        snapped = max(spec.min_price_minor, min(spec.max_price_minor, (raw // 10) * 10))
        return max(10, snapped)

    def recompute_ship_cargo_mass(self, ship_id: str, runtime: Any | None = None) -> float:
        node = self.scheduler.nodes.get(ship_id)
        if node is None:
            return 0.0
        self._ensure_live_indexes()
        total_kg = 0.0
        for lid, lot in list(self._live_lots.items()):
            if lot.status not in ("HOLD", "RESERVED", "TRANSIT"):
                self._live_lots.pop(lid, None)
                continue
            if lot.custodian_entity_id == ship_id:
                spec = COMMODITY_SPECS.get(lot.commodity_id)
                if spec is not None:
                    total_kg += float(lot.quantity_minor) * spec.kg_per_minor_unit
        node.engineering.cargo_mass_kg = round(total_kg, 6)
        if runtime is not None:
            rec = runtime.registry.get(ship_id)
            if rec is not None and rec.actor is not None:
                rec.actor.systems.cargo_kg = node.engineering.cargo_mass_kg
                rec.actor.systems.cargo_cap_kg = node.engineering.cargo_cap_kg
        return node.engineering.cargo_mass_kg

    def ship_reserved_inbound_kg(self, ship_id: str) -> float:
        self._ensure_live_indexes()
        in_kg = 0.0
        for jid, job in list(self._live_jobs.items()):
            if job.status != "ACTIVE":
                self._live_jobs.pop(jid, None)
                continue
            if job.ship_id == ship_id and job.direction == "LOAD" and job.commodity_id:
                rem = max(0, job.target_minor - job.moved_minor)
                in_kg += rem * COMMODITY_SPECS[job.commodity_id].kg_per_minor_unit
        return in_kg

    def ship_free_cargo_kg(self, ship_id: str) -> float:
        node = self.scheduler.nodes.get(ship_id)
        if node is None:
            return 0.0
        used = self.recompute_ship_cargo_mass(ship_id) + self.ship_reserved_inbound_kg(ship_id)
        return max(0.0, float(node.engineering.cargo_cap_kg) - used)

    # --- Berth Reservations ---
    def berth_reserved_by(self, station_id: str, berth_id: str, epoch_ns: int) -> str | None:
        self._expire_records(epoch_ns)
        self._ensure_live_indexes()
        for bid_k, br in list(self._live_berths.items()):
            if br.status != "ACTIVE":
                self._live_berths.pop(bid_k, None)
                continue
            if br.station_id == station_id and br.berth_id == berth_id and br.expires_ns > epoch_ns:
                return br.ship_id
        return None

    def berth_blocker_for_dock(self, station_id: str, berth_id: str, ship_id: str, epoch_ns: int) -> str | None:
        holder = self.berth_reserved_by(station_id, berth_id, epoch_ns)
        if holder is not None and holder != ship_id:
            return holder
        return None

    def _check_idempotent_command(
        self,
        principal_id: str,
        command_id: str | None,
        action_payload: dict[str, Any],
    ) -> tuple[str | None, str | None, dict[str, Any] | None]:
        if not command_id:
            return None, None, None
        key = (str(principal_id), str(command_id))
        digest = _sha256_text(_canonical_json(action_payload))
        prev = self.command_cache.get(key)
        if prev is not None:
            prev_hash, prev_out = prev
            if prev_hash != digest:
                return key[1], digest, {
                    "ok": False,
                    "reason": "command_id_conflict",
                    "http_status": 409,
                }
            return key[1], digest, {**prev_out, "replayed": True}
        return key[1], digest, None

    def _store_command_result(
        self,
        principal_id: str,
        command_id: str | None,
        digest: str | None,
        result: dict[str, Any],
    ) -> dict[str, Any]:
        if command_id and digest and not result.get("replayed") and result.get("reason") != "command_id_conflict":
            self.command_cache[(str(principal_id), str(command_id))] = (digest, dict(result))
            self._dirty_sql = True
        return result

    def _transfer_money(
        self,
        *,
        debit_wallet_id: str,
        credit_wallet_id: str,
        amount_minor: int,
        settlement_ref: str,
        reason: str,
        epoch_ns: int,
    ) -> tuple[bool, str | None]:
        amt = int(amount_minor)
        if amt <= 0:
            return True, None
        sref = str(settlement_ref)
        if sref in self.settled_refs:
            return True, "already_settled"
        if debit_wallet_id == credit_wallet_id:
            return False, "identical_wallets"
        dw = self.wallets.get(debit_wallet_id)
        cw = self.wallets.get(credit_wallet_id)
        if dw is None or cw is None:
            return False, "unknown_wallet"
        if int(dw["balance_minor"]) < amt:
            return False, "insufficient_funds"
        dw["balance_minor"] = int(dw["balance_minor"]) - amt
        cw["balance_minor"] = int(cw["balance_minor"]) + amt
        seq = self._next_seq()
        sid = f"stl_{uuid.uuid4().hex[:12]}"
        self.settled_refs.add(sref)
        self.money_ledger.append({
            "settlement_id": sid,
            "settlement_ref": sref,
            "event_seq": seq,
            "epoch_ns": int(epoch_ns),
            "debit_wallet": debit_wallet_id,
            "credit_wallet": credit_wallet_id,
            "amount_minor": amt,
            "reason": reason,
        })
        self._dirty_sql = True
        return True, None

    def _record_commodity_move(
        self,
        *,
        movement_id: str,
        commodity_id: str,
        source_entity_id: str | None,
        dest_entity_id: str | None,
        quantity_minor: int,
        reason: str,
        epoch_ns: int,
    ) -> None:
        if quantity_minor <= 0:
            return
        self.commodity_ledger.append({
            "movement_id": movement_id,
            "event_seq": self._next_seq(),
            "epoch_ns": int(epoch_ns),
            "commodity_id": commodity_id,
            "source_entity_id": source_entity_id,
            "dest_entity_id": dest_entity_id,
            "quantity_minor": int(quantity_minor),
            "reason": reason,
        })
        self._dirty_sql = True

    def reserve_berth(
        self,
        *,
        ship_id: str,
        station_id: str,
        berth_id: str | None,
        principal_id: str,
        duration_s: float = 3_600.0,
        purpose: str = "FREIGHT",
        command_id: str | None = None,
    ) -> dict[str, Any]:
        node = self.scheduler.nodes.get(str(ship_id))
        if node is None:
            return {"ok": False, "reason": "unknown_ship"}
        if node.fidelity == "DESTROYED":
            return {"ok": False, "reason": "ship_destroyed"}
        st = self.catalogue.stations.get(str(station_id))
        if st is None or not st.ports:
            return {"ok": False, "reason": "unknown_station"}
        bid = str(berth_id or st.ports[0].berth_id)
        if bid not in {p.berth_id for p in st.ports}:
            return {"ok": False, "reason": "unknown_berth"}

        cid_k, dig, replay = self._check_idempotent_command(
            principal_id, command_id, {"op": "reserve_berth", "ship_id": ship_id, "station_id": station_id, "berth_id": bid, "purpose": purpose},
        )
        if replay is not None:
            return replay

        now_ns = int(node.epoch_ns)
        self._expire_records(now_ns)

        # Check current physical occupant OR competing active berth reservation
        occ = next(
            (n.ship_id for n in self.scheduler.nodes.values() if n.ship_id != ship_id and n.fidelity == "DOCKED" and n.docked_station_id == station_id and n.docked_berth_id == bid),
            None,
        )
        if occ is not None:
            return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "berth_occupied", "occupant_ship_id": occ})

        self._ensure_live_indexes()
        for bid_k, br in list(self._live_berths.items()):
            if br.status != "ACTIVE":
                self._live_berths.pop(bid_k, None)
                continue
            if br.station_id == station_id and br.berth_id == bid:
                if br.ship_id != ship_id:
                    return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "berth_reserved", "reserved_ship_id": br.ship_id})
                # Extend own active reservation
                br.expires_ns = max(br.expires_ns, now_ns + int(round(max(60.0, float(duration_s)) * NS_PER_SECOND)))
                self._dirty_sql = True
                return self._store_command_result(principal_id, cid_k, dig, {"ok": True, "berth_reservation": br.to_dict()})

        br = BerthReservation(
            berth_res_id=f"bres_{uuid.uuid4().hex[:10]}",
            station_id=str(station_id),
            berth_id=bid,
            ship_id=str(ship_id),
            account_id=str(principal_id),
            purpose=str(purpose or "FREIGHT"),
            expires_ns=now_ns + int(round(max(60.0, float(duration_s)) * NS_PER_SECOND)),
            status="ACTIVE",
            created_ns=now_ns,
        )
        self.berth_reservations[br.berth_res_id] = br
        self._track_berth(br)
        self._dirty_sql = True
        if self.on_trade_mutated:
            self.on_trade_mutated(ship_id, True)
        return self._store_command_result(principal_id, cid_k, dig, {"ok": True, "berth_reservation": br.to_dict()})

    def release_berth_reservation(self, berth_res_id: str, ship_id: str) -> dict[str, Any]:
        br = self.berth_reservations.get(str(berth_res_id))
        if br is None or br.ship_id != str(ship_id):
            return {"ok": False, "reason": "unknown_berth_reservation"}
        if br.status == "ACTIVE":
            br.status = "RELEASED"
            self._dirty_sql = True
        return {"ok": True, "berth_reservation": br.to_dict()}

    # --- Contract Lifecycle & Unified LS-01 Contract Cards ---
    @staticmethod
    def _humanize_berth_label(raw: str) -> str:
        s = str(raw or "").strip()
        if not s:
            return "Berth Alpha"
        parts = [p for p in s.replace("-", "_").split("_") if p]
        out: list[str] = []
        for p in parts:
            pl = p.lower()
            if pl in ("l1", "l2", "l4", "l5", "hq", "leo", "geo"):
                out.append(p.upper())
            elif p.isdigit():
                out.append(p)
            else:
                out.append(p[:1].upper() + p[1:].lower())
        return " ".join(out) if out else s

    def _recommend_station_berth(self, station_id: str, *, for_ship_id: str | None = None) -> tuple[str, str, bool]:
        st = self.catalogue.stations.get(station_id)
        if st is None or not st.ports:
            return "berth_alpha", "Berth Alpha", True
        busy_berths: set[str] = set()
        for sid_n, nd in self.scheduler.nodes.items():
            if for_ship_id and sid_n == for_ship_id:
                continue
            if nd.fidelity == "DOCKED" and nd.docked_station_id == station_id and nd.docked_berth_id:
                busy_berths.add(str(nd.docked_berth_id))
        for br in self.berth_reservations.values():
            if br.status == "ACTIVE" and br.station_id == station_id:
                if not (for_ship_id and br.ship_id == for_ship_id):
                    busy_berths.add(str(br.berth_id))
        for port in st.ports:
            if port.berth_id not in busy_berths:
                return port.berth_id, self._humanize_berth_label(port.berth_id), True
        first_b = st.ports[0].berth_id
        return first_b, self._humanize_berth_label(first_b), False

    def build_contract_card(
        self,
        ctr: FreightContract,
        *,
        ship_id: str | None = None,
        now_ns: int | None = None,
    ) -> dict[str, Any]:
        """Authoritative 6-part Order & Contract Card shared identically across Godot and Web (LS-01 · ADR-104)."""
        spec = self.commodity_specs.get(ctr.commodity_id) or COMMODITY_SPECS[ctr.commodity_id]
        node = self.scheduler.nodes.get(str(ship_id)) if ship_id else None
        if now_ns is not None:
            t_ns = int(now_ns)
        elif node is not None:
            t_ns = int(node.epoch_ns)
        elif self.scheduler.nodes:
            t_ns = max(int(n.epoch_ns) for n in self.scheduler.nodes.values())
        else:
            t_ns = 0

        src_st = self.catalogue.stations.get(ctr.source_station_id)
        dst_st = self.catalogue.stations.get(ctr.dest_station_id)
        src_name = src_st.name if src_st else self._humanize_berth_label(ctr.source_station_id)
        dst_name = dst_st.name if dst_st else self._humanize_berth_label(ctr.dest_station_id)
        src_bid, src_bname, src_open = self._recommend_station_berth(ctr.source_station_id, for_ship_id=ship_id)
        dst_bid, dst_bname, dst_open = self._recommend_station_berth(ctr.dest_station_id, for_ship_id=ship_id)

        req_kg = round(ctr.quantity_minor * spec.kg_per_minor_unit, 3)
        loaded_kg = round(ctr.loaded_minor * spec.kg_per_minor_unit, 3)
        delivered_kg = round(ctr.delivered_minor * spec.kg_per_minor_unit, 3)
        gross_cr = round(ctr.reward_minor / float(CURRENCY_MINOR_PER_CR), 2)

        # 2. Plain in-universe reason for the job derived from live station stock / production state
        dst_slot = self.inventory.get((ctr.dest_station_id, ctr.commodity_id))
        dst_pct = round(100.0 * (dst_slot.quantity_minor / max(1, spec.target_stock_minor))) if dst_slot is not None else 50
        if "titan" in ctr.dest_station_id and ctr.commodity_id == "water_ice_kg":
            job_reason = f"Feedstock for 6h Titan Synth processing cycle ({dst_name} ice bin low)"
        elif "return" in ctr.contract_id or (ctr.commodity_id == "rations_kg" and "ceres_low" in ctr.dest_station_id):
            job_reason = f"Return-load crew rations for {dst_name} local life-support demand"
        elif ctr.source == "RELIEF" or dst_pct < 30:
            job_reason = f"Urgent shortage relief — {dst_name} {spec.name.lower()} reserve at {dst_pct}% of target"
        elif ctr.source == "FAILURE":
            job_reason = f"Replacement shipment after lost freight run toward {dst_name}"
        elif ctr.source == "DEMAND":
            job_reason = f"Regional supply replenishment — {dst_name} stock at {dst_pct}% of target"
        else:
            job_reason = f"Scheduled station resupply — {dst_name} {spec.name.lower()} reserve at {dst_pct}% of target"
        custom_title = str(getattr(ctr, "title", "") or "").strip()
        if custom_title and custom_title != ctr.contract_id:
            job_reason = f"{custom_title} — {job_reason}"

        # 4. Delivery window against authoritative simulation clock
        rem_s = max(0.0, (int(ctr.deadline_ns) - t_ns) / float(NS_PER_SECOND))
        if t_ns >= int(ctr.deadline_ns) or ctr.status == "EXPIRED":
            win_status = "EXPIRED"
        elif rem_s < 86_400.0:
            win_status = "URGENT"
        else:
            win_status = "ON_TIME"

        # 5. Expected costs & estimated net pay (explicitly distinguished from Actual gross payout)
        prof_id = str(
            getattr(getattr(node, "profile", None), "profile_id", None)
            or getattr(node, "profile_id", None)
            or "epstein_torch"
        )
        try:
            prof = get_propulsion_profile(prof_id)
            isp_s = float(prof.isp_s)
        except Exception:
            isp_s = 300_000.0
        ve_mps = max(1_200.0, isp_s * G0_MPS2)

        dist_m = 2_400_000.0
        same_body = bool(src_st and dst_st and src_st.parent_body_id == dst_st.parent_body_id)
        try:
            if src_st and dst_st:
                if same_body:
                    p1 = self.catalogue.station_state_bci(src_st.station_id, t_ns).position_m
                    p2 = self.catalogue.station_state_bci(dst_st.station_id, t_ns).position_m
                else:
                    p1 = self.catalogue.station_state_icrf(src_st.station_id, t_ns).position_m
                    p2 = self.catalogue.station_state_icrf(dst_st.station_id, t_ns).position_m
                dist_m = max(1_000.0, math.hypot(p2[0] - p1[0], p2[1] - p1[1], p2[2] - p1[2]))
        except Exception:
            dist_m = 2_400_000.0

        if isp_s >= 15_000.0:
            # Continuous-burn torch / fusion brachistochrone 0.3G estimate
            eff_d = min(dist_m, 9.0e11)
            dv_est_mps = min(140_000.0, max(220.0, 2.0 * math.sqrt(0.30 * G0_MPS2 * eff_d)))
        else:
            # NTR / chemical Hohmann-class estimate
            dv_est_mps = 680.0 if same_body else 8_400.0

        dry_kg = float(node.engineering.dry_mass_kg) if node is not None else 1_800.0
        cur_fuel_kg = float(node.engineering.main_fuel_kg) if node is not None else 600.0
        fuel_cap_kg = float(node.engineering.main_fuel_cap_kg) if node is not None else 1_200.0
        m0_kg = dry_kg + max(cur_fuel_kg, min(fuel_cap_kg, 200.0)) + req_kg
        est_fuel_kg = round(min(fuel_cap_kg * 2.0, m0_kg * (1.0 - math.exp(-dv_est_mps / ve_mps))), 2)
        src_rate_mult = float((src_st.service_rates or {}).get("refuel_main", 1.0)) if src_st else 1.0
        fuel_price_cr_per_kg = (SERVICE_PRICES_MINOR["refuel_main"][1] / float(CURRENCY_MINOR_PER_CR)) * src_rate_mult
        est_fuel_cost_cr = round(est_fuel_kg * fuel_price_cr_per_kg, 2)
        est_handling_cr = 0.0
        est_total_cost_cr = round(est_fuel_cost_cr + est_handling_cr, 2)
        est_net_cr = round(gross_cr - est_total_cost_cr, 2)

        # 6. Ship & cargo limits
        if node is not None:
            hold_cap_kg = round(float(node.engineering.cargo_cap_kg), 1)
            free_hold_kg = round(float(self.ship_free_cargo_kg(str(ship_id))), 1)
            already_aboard_for_this = loaded_kg if (ctr.assigned_ship_id == str(ship_id)) else 0.0
            needed_additional_kg = max(0.0, req_kg - already_aboard_for_this)
            fits_hold = free_hold_kg + 1e-6 >= needed_additional_kg
        else:
            hold_cap_kg = 2_000.0
            free_hold_kg = 2_000.0
            needed_additional_kg = req_kg
            fits_hold = free_hold_kg + 1e-6 >= req_kg

        limit_warnings: list[str] = []
        if not fits_hold:
            short_kg = round(max(0.0, needed_additional_kg - free_hold_kg), 1)
            limit_warnings.append(f"Hold short by {short_kg} kg (need {needed_additional_kg:.0f} kg free, {free_hold_kg:.0f} kg available)")
        if node is not None and cur_fuel_kg + 1e-6 < est_fuel_kg:
            limit_warnings.append(f"Est. burn uses ~{est_fuel_kg:.1f} kg propellant ({cur_fuel_kg:.1f} kg aboard — refuel before departure)")
        if not src_open:
            limit_warnings.append(f"Pickup berths at {src_name} currently occupied — queue or wait for berth clearance")
        if not dst_open:
            limit_warnings.append(f"Delivery berths at {dst_name} currently occupied — berth reservation will assign on arrival")

        partial_lbl = (
            "Full lot required (all-or-nothing)"
            if ctr.partial_policy == "ALL_OR_NOTHING"
            else "Partial delivery allowed (paid pro-rata)"
        )

        return {
            "cargo": {
                "commodity_id": ctr.commodity_id,
                "commodity_name": spec.name,
                "quantity_kg": req_kg,
                "unit": spec.unit,
                "loaded_kg": loaded_kg,
                "delivered_kg": delivered_kg,
                "progress_pct": round(100.0 * ctr.delivered_minor / max(1, ctr.quantity_minor), 1),
            },
            "job_reason": job_reason,
            "route": {
                "source_station_id": ctr.source_station_id,
                "source_station_name": src_name,
                "source_berth_id": src_bid,
                "source_berth_name": src_bname,
                "dest_station_id": ctr.dest_station_id,
                "dest_station_name": dst_name,
                "dest_berth_id": dst_bid,
                "dest_berth_name": dst_bname,
                "same_parent_body": same_body,
            },
            "delivery_window": {
                "deadline_ns": str(ctr.deadline_ns),
                "remaining_s": round(rem_s, 1),
                "deadline_sim_days": round(int(ctr.deadline_ns) / (86_400.0 * float(NS_PER_SECOND)), 2),
                "window_status": win_status,
            },
            "financials": {
                "gross_reward_cr": gross_cr,
                "gross_is_actual": True,
                "estimated_fuel_kg": est_fuel_kg,
                "estimated_fuel_cost_cr": est_fuel_cost_cr,
                "estimated_handling_fee_cr": est_handling_cr,
                "estimated_total_cost_cr": est_total_cost_cr,
                "estimated_net_pay_cr": est_net_cr,
                "costs_are_estimates": True,
                "drive_profile_used": prof_id,
            },
            "limits": {
                "required_hold_kg": req_kg,
                "ship_id": str(ship_id or ""),
                "ship_hold_cap_kg": hold_cap_kg,
                "ship_free_hold_kg": free_hold_kg,
                "fits_ship_hold": bool(fits_hold),
                "partial_policy": ctr.partial_policy,
                "partial_policy_label": partial_lbl,
                "berth_requirement": "Hard collar latch required at pickup & delivery berths",
                "limit_warnings": limit_warnings,
            },
        }

    def list_contracts(
        self,
        *,
        visible_ship_ids: set[str] | None = None,
        station_id: str | None = None,
        ship_id: str | None = None,
    ) -> list[dict[str, Any]]:
        ref_ship = str(ship_id).strip() if ship_id else ""
        if not ref_ship and visible_ship_ids:
            ref_ship = sorted(visible_ship_ids)[0]
        out: list[dict[str, Any]] = []
        for ctr in sorted(self.contracts.values(), key=lambda c: c.contract_id):
            src_st = self.catalogue.stations.get(ctr.source_station_id)
            dst_st = self.catalogue.stations.get(ctr.dest_station_id)
            if src_st and not src_st.public_visible:
                continue
            if dst_st and not dst_st.public_visible:
                continue
            if station_id and ctr.source_station_id != station_id and ctr.dest_station_id != station_id:
                continue
            if ctr.assigned_ship_id and visible_ship_ids is not None and ctr.assigned_ship_id not in visible_ship_ids:
                continue
            d = ctr.to_dict()
            d["card"] = self.build_contract_card(ctr, ship_id=(ctr.assigned_ship_id or ref_ship or None))
            out.append(d)
        return out

    def accept_contract(
        self,
        *,
        contract_id: str,
        ship_id: str,
        principal_id: str,
        partial_policy: str = "ALL_OR_NOTHING",
        command_id: str | None = None,
    ) -> dict[str, Any]:
        node = self.scheduler.nodes.get(str(ship_id))
        if node is None:
            return {"ok": False, "reason": "unknown_ship"}
        if node.fidelity == "DESTROYED" or node.engineering.destroyed:
            return {"ok": False, "reason": "ship_destroyed"}

        cid_k, dig, replay = self._check_idempotent_command(
            principal_id, command_id, {"op": "accept_contract", "contract_id": contract_id, "ship_id": ship_id, "partial_policy": partial_policy},
        )
        if replay is not None:
            return replay

        ctr = self.contracts.get(str(contract_id))
        if ctr is None:
            return {"ok": False, "reason": "unknown_contract"}
        src_st = self.catalogue.stations.get(ctr.source_station_id)
        dst_st = self.catalogue.stations.get(ctr.dest_station_id)
        if (src_st is not None and not src_st.public_visible) or (dst_st is not None and not dst_st.public_visible):
            return {"ok": False, "reason": "unknown_contract"}
        now_ns = int(node.epoch_ns)
        self._expire_records(now_ns)

        if ctr.status != "OFFERED":
            return self._store_command_result(principal_id, cid_k, dig, {
                "ok": False, "reason": f"contract_unavailable:{ctr.status}", "assigned_ship_id": ctr.assigned_ship_id,
            })
        if ctr.deadline_ns <= now_ns:
            ctr.status = "EXPIRED"
            self._dirty_sql = True
            return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "contract_expired"})

        spec = COMMODITY_SPECS[ctr.commodity_id]
        req_kg = float(ctr.quantity_minor) * spec.kg_per_minor_unit
        if self.ship_free_cargo_kg(ship_id) + 1e-6 < req_kg:
            return self._store_command_result(principal_id, cid_k, dig, {
                "ok": False, "reason": "insufficient_ship_hold", "required_kg": req_kg, "free_kg": self.ship_free_cargo_kg(ship_id),
            })

        avail_src = self.available_stock_minor(ctr.source_station_id, ctr.commodity_id)
        if avail_src < ctr.quantity_minor:
            return self._store_command_result(principal_id, cid_k, dig, {
                "ok": False, "reason": "insufficient_station_stock", "available_minor": avail_src, "required_minor": ctr.quantity_minor,
            })
        avail_cap_dst = self.available_capacity_minor(ctr.dest_station_id, ctr.commodity_id)
        if avail_cap_dst < ctr.quantity_minor:
            return self._store_command_result(principal_id, cid_k, dig, {
                "ok": False, "reason": "insufficient_dest_capacity", "available_cap_minor": avail_cap_dst,
            })

        issuer_wid = ctr.issuer_wallet_id or f"wallet_station_{ctr.dest_station_id}"
        self.ensure_wallet(issuer_wid)
        escrow_ref = f"escrow_lock:{self.universe_id}:{ctr.contract_id}:v{ctr.revision}"
        ok_esc, esc_err = self._transfer_money(
            debit_wallet_id=issuer_wid,
            credit_wallet_id="wallet_escrow",
            amount_minor=ctr.reward_minor,
            settlement_ref=escrow_ref,
            reason=f"escrow_lock:{ctr.contract_id}",
            epoch_ns=now_ns,
        )
        if not ok_esc:
            return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": esc_err or "escrow_failed"})

        src_res = ReservationRecord(
            reservation_id=f"res_out_{uuid.uuid4().hex[:10]}",
            entity_id=ctr.source_station_id,
            commodity_id=ctr.commodity_id,
            direction="OUT",
            quantity_minor=ctr.quantity_minor,
            expires_ns=ctr.deadline_ns,
            status="ACTIVE",
            contract_id=ctr.contract_id,
        )
        dst_res = ReservationRecord(
            reservation_id=f"res_in_{uuid.uuid4().hex[:10]}",
            entity_id=ctr.dest_station_id,
            commodity_id=ctr.commodity_id,
            direction="IN",
            quantity_minor=ctr.quantity_minor,
            expires_ns=ctr.deadline_ns,
            status="ACTIVE",
            contract_id=ctr.contract_id,
        )
        lot = CargoLot(
            lot_id=f"lot_{ctr.contract_id}_{uuid.uuid4().hex[:6]}",
            commodity_id=ctr.commodity_id,
            quantity_minor=0,
            custodian_entity_id=ship_id,
            owner_account_id=str(principal_id),
            contract_id=ctr.contract_id,
            status="HOLD",
            created_ns=now_ns,
            updated_ns=now_ns,
        )
        self.reservations[src_res.reservation_id] = src_res
        self.reservations[dst_res.reservation_id] = dst_res
        self.cargo_lots[lot.lot_id] = lot
        self._track_reservation(src_res)
        self._track_reservation(dst_res)
        self._track_lot(lot)
        self.escrows[ctr.contract_id] = EscrowHold(
            contract_id=ctr.contract_id,
            holder_wallet_id="wallet_escrow",
            issuer_wallet_id=issuer_wid,
            amount_minor=ctr.reward_minor,
        )
        ctr.status = "ACCEPTED"
        self._track_contract(ctr)
        ctr.assigned_ship_id = str(ship_id)
        ctr.assigned_account_id = str(principal_id)
        ctr.source_res_id = src_res.reservation_id
        ctr.dest_res_id = dst_res.reservation_id
        ctr.lot_id = lot.lot_id
        ctr.partial_policy = str(partial_policy).upper() if str(partial_policy).upper() in ("ALL_OR_NOTHING", "PRO_RATA") else "ALL_OR_NOTHING"
        ctr.revision += 1
        self._dirty_sql = True
        if self.on_trade_mutated:
            self.on_trade_mutated(ship_id, True)
        return self._store_command_result(principal_id, cid_k, dig, {"ok": True, "contract": ctr.to_dict()})

    def cancel_contract(self, *, contract_id: str, ship_id: str | None, principal_id: str, command_id: str | None = None) -> dict[str, Any]:
        cid_k, dig, replay = self._check_idempotent_command(
            principal_id, command_id, {"op": "cancel_contract", "contract_id": contract_id, "ship_id": ship_id},
        )
        if replay is not None:
            return replay
        ctr = self.contracts.get(str(contract_id))
        if ctr is None:
            return {"ok": False, "reason": "unknown_contract"}
        src_st = self.catalogue.stations.get(ctr.source_station_id)
        dst_st = self.catalogue.stations.get(ctr.dest_station_id)
        if (src_st is not None and not src_st.public_visible) or (dst_st is not None and not dst_st.public_visible):
            return {"ok": False, "reason": "unknown_contract"}
        if ship_id is not None and ctr.assigned_ship_id and ctr.assigned_ship_id != str(ship_id):
            return {"ok": False, "reason": "contract_owned_by_other_ship"}
        if ctr.status not in ("RESERVED", "ACCEPTED", "IN_PROGRESS"):
            return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": f"cannot_cancel:{ctr.status}"})

        now_ns = int(self.scheduler.nodes[ctr.assigned_ship_id].epoch_ns) if ctr.assigned_ship_id in self.scheduler.nodes else 0
        # Cancel active transfer jobs on this contract & release unused reservations/escrow ONCE
        for job in self.transfer_jobs.values():
            if job.contract_id == ctr.contract_id and job.status == "ACTIVE":
                job.status = "CANCELLED"
        self._release_contract_resources(ctr, new_status="CANCELLED", epoch_ns=now_ns)
        if self.on_trade_mutated:
            self.on_trade_mutated(ctr.assigned_ship_id, True)
        return self._store_command_result(principal_id, cid_k, dig, {"ok": True, "contract": ctr.to_dict()})

    def _release_contract_resources(self, ctr: FreightContract, *, new_status: str, epoch_ns: int) -> None:
        for rid in (ctr.source_res_id, ctr.dest_res_id):
            if rid and rid in self.reservations and self.reservations[rid].status == "ACTIVE":
                self.reservations[rid].status = "EXPIRED" if new_status == "EXPIRED" else "RELEASED"
        esc = self.escrows.get(ctr.contract_id)
        if esc is not None and esc.status == "LOCKED":
            rem_esc = max(0, esc.amount_minor - esc.released_minor - esc.refunded_minor)
            if rem_esc > 0:
                ref = f"escrow_refund:{self.universe_id}:{ctr.contract_id}:{new_status}"
                ok, _ = self._transfer_money(
                    debit_wallet_id=esc.holder_wallet_id,
                    credit_wallet_id=esc.issuer_wallet_id,
                    amount_minor=rem_esc,
                    settlement_ref=ref,
                    reason=f"escrow_refund:{ctr.contract_id}:{new_status}",
                    epoch_ns=epoch_ns,
                )
                if ok:
                    esc.refunded_minor += rem_esc
            esc.status = "REFUNDED"
        ctr.status = new_status
        ctr.revision += 1
        self._dirty_sql = True

    def return_contract_cargo_to_station(
        self,
        contract_id: str,
        ship_id: str,
        *,
        station_id: str,
        epoch_ns: int = 0,
    ) -> dict[str, Any]:
        """Safely offload loaded contract cargo back into station storage on departure abort (exact conservation)."""
        ctr = self.contracts.get(str(contract_id))
        if ctr is None or ctr.lot_id is None or ctr.lot_id not in self.cargo_lots:
            return {"ok": False, "reason": "unknown_contract_lot"}
        lot = self.cargo_lots[ctr.lot_id]
        qty_m = int(lot.quantity_minor)
        if qty_m <= 0:
            return {"ok": True, "returned_minor": 0}
        slot = self.inventory.get((str(station_id), lot.commodity_id))
        if slot is None:
            return {"ok": False, "reason": "unknown_station_inventory"}
        slot.quantity_minor += qty_m
        slot.capacity_minor = max(slot.capacity_minor, slot.quantity_minor)
        lot.quantity_minor = 0
        lot.status = "RELEASED"
        lot.updated_ns = int(epoch_ns)
        ctr.loaded_minor = 0
        ctr.revision += 1
        self.recompute_ship_cargo_mass(str(ship_id))
        self._record_commodity_move(
            movement_id=f"ret_{ctr.contract_id}_{self._next_seq()}",
            commodity_id=lot.commodity_id,
            source_entity_id=str(ship_id),
            dest_entity_id=str(station_id),
            quantity_minor=qty_m,
            reason=f"abort_return:{ctr.contract_id}",
            epoch_ns=int(epoch_ns),
        )
        self._dirty_sql = True
        return {"ok": True, "returned_minor": qty_m}

    def set_station_stock_minor(self, station_id: str, commodity_id: str, quantity_minor: int) -> None:
        """Adjust baseline fixture inventory cleanly during test/scenario setup while keeping conservation intact."""
        if commodity_id not in COMMODITY_SPECS:
            return
        spec = COMMODITY_SPECS[commodity_id]
        qty_m = max(0, int(quantity_minor))
        slot = self.inventory.get((str(station_id), str(commodity_id)))
        if slot is None:
            self.inventory[(str(station_id), str(commodity_id))] = InventorySlot(
                str(station_id), str(commodity_id), qty_m, max(spec.default_station_cap_minor, qty_m * 2)
            )
            self.baseline_inventory_minor[commodity_id] = self.baseline_inventory_minor.get(commodity_id, 0) + qty_m
        else:
            delta = qty_m - slot.quantity_minor
            slot.quantity_minor = qty_m
            slot.capacity_minor = max(slot.capacity_minor, qty_m)
            self.baseline_inventory_minor[commodity_id] = self.baseline_inventory_minor.get(commodity_id, 0) + delta
        self._dirty_sql = True

    def _settle_contract_payout(self, ctr: FreightContract, *, payout_minor: int, settlement_kind: str, epoch_ns: int) -> None:
        esc = self.escrows.get(ctr.contract_id)
        if esc is None or esc.status != "LOCKED":
            return
        recipient_wid = self.account_wallet_id(ctr.assigned_account_id or "acc_captain")
        amt = min(max(0, int(payout_minor)), max(0, esc.amount_minor - esc.released_minor - esc.refunded_minor))
        if amt > 0:
            sref = f"contract_payout:{self.universe_id}:{ctr.contract_id}:{settlement_kind}"
            ok, err = self._transfer_money(
                debit_wallet_id=esc.holder_wallet_id,
                credit_wallet_id=recipient_wid,
                amount_minor=amt,
                settlement_ref=sref,
                reason=f"contract_payout:{ctr.contract_id}",
                epoch_ns=epoch_ns,
            )
            if ok and err is None:
                esc.released_minor += amt
        # Refund any remainder on PRO_RATA short delivery
        leftover = max(0, esc.amount_minor - esc.released_minor - esc.refunded_minor)
        if leftover > 0:
            rref = f"escrow_refund:{self.universe_id}:{ctr.contract_id}:REM"
            ok_r, err_r = self._transfer_money(
                debit_wallet_id=esc.holder_wallet_id,
                credit_wallet_id=esc.issuer_wallet_id,
                amount_minor=leftover,
                settlement_ref=rref,
                reason=f"escrow_leftover_refund:{ctr.contract_id}",
                epoch_ns=epoch_ns,
            )
            if ok_r and err_r is None:
                esc.refunded_minor += leftover
        esc.status = "SETTLED"
        self._dirty_sql = True

    # --- Market & Contract Physical Loading / Unloading ---
    def execute_trade(
        self,
        *,
        ship_id: str,
        principal_id: str,
        action: str,
        commodity_id: str | None = None,
        amount_kg: float | None = None,
        amount_units: float | None = None,
        contract_id: str | None = None,
        station_id: str | None = None,
        berth_id: str | None = None,
        immediate: bool = False,
        command_id: str | None = None,
    ) -> dict[str, Any]:
        act = str(action or "").lower()
        if act == "reserve_berth":
            return self.reserve_berth(
                ship_id=ship_id,
                station_id=str(station_id or ""),
                berth_id=berth_id,
                principal_id=principal_id,
                command_id=command_id,
            )
        if act == "cancel_transfer":
            return self.cancel_active_transfers(ship_id=ship_id, principal_id=principal_id, command_id=command_id)

        node = self.scheduler.nodes.get(str(ship_id))
        if node is None:
            return {"ok": False, "reason": "unknown_ship"}
        if node.fidelity == "DESTROYED" or node.engineering.destroyed:
            return {"ok": False, "reason": "ship_destroyed"}
        if node.fidelity != "DOCKED" or not node.docked_station_id:
            return {"ok": False, "reason": "must_be_docked"}

        st_id = node.docked_station_id
        b_id = node.docked_berth_id or "berth_alpha"
        now_ns = int(node.epoch_ns)
        self._expire_records(now_ns)

        cid_k, dig, replay = self._check_idempotent_command(
            principal_id, command_id,
            {
                "op": f"trade_{act}", "ship_id": ship_id, "station_id": st_id,
                "commodity_id": commodity_id, "contract_id": contract_id,
                "amount_kg": amount_kg, "amount_units": amount_units, "immediate": bool(immediate),
            },
        )
        if replay is not None:
            return replay

        raw_amt = amount_units if amount_units is not None else amount_kg
        if act in ("load_contract", "unload_contract", "deliver_contract"):
            ctr = self.contracts.get(str(contract_id or ""))
            if ctr is None:
                return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "unknown_contract"})
            if ctr.assigned_ship_id != str(ship_id):
                return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "contract_not_assigned_to_ship"})
            if ctr.status not in ("ACCEPTED", "IN_PROGRESS"):
                return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": f"contract_status_blocks_trade:{ctr.status}"})
            if now_ns > ctr.deadline_ns:
                self._release_contract_resources(ctr, new_status="EXPIRED", epoch_ns=now_ns)
                return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "contract_expired"})

            comm = ctr.commodity_id
            if act == "load_contract":
                if st_id != ctr.source_station_id:
                    return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": f"must_dock_at_source:{ctr.source_station_id}"})
                queued_load = sum(
                    max(0, j.target_minor - j.moved_minor)
                    for j in self.transfer_jobs.values()
                    if j.status == "ACTIVE" and j.direction == "LOAD" and j.contract_id == ctr.contract_id
                )
                rem_load = max(0, ctr.quantity_minor - ctr.loaded_minor - queued_load)
                if raw_amt is not None:
                    req_m = int(round(float(raw_amt) * MINOR_PER_UNIT))
                    if req_m <= 0:
                        return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "invalid_amount"})
                    rem_load = min(rem_load, req_m)
                if rem_load <= 0:
                    return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "contract_already_loaded"})
                spec = COMMODITY_SPECS[comm]
                if self.ship_free_cargo_kg(ship_id) + 1e-6 < rem_load * spec.kg_per_minor_unit:
                    return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "insufficient_ship_hold"})
                slot = self.inventory.get((st_id, comm))
                if slot is None or slot.quantity_minor < rem_load:
                    return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "insufficient_station_stock"})
                job = TransferJob(
                    transfer_id=f"xfer_{uuid.uuid4().hex[:10]}",
                    ship_id=str(ship_id),
                    station_id=st_id,
                    berth_id=b_id,
                    direction="LOAD",
                    commodity_id=comm,
                    service_kind=None,
                    target_minor=rem_load,
                    unit_price_minor=0,
                    rate_minor_s=self._station_rate_minor_s(st_id, "cargo_kg_s", 25.0),
                    contract_id=ctr.contract_id,
                    lot_id=ctr.lot_id,
                    reservation_id=ctr.source_res_id,
                    command_id=command_id,
                    principal_id=str(principal_id),
                    last_epoch_ns=now_ns,
                )
                self.transfer_jobs[job.transfer_id] = job
                self._track_job(job)
                ctr.status = "IN_PROGRESS"
                if immediate:
                    self._apply_job_delta(job, job.target_minor, now_ns)
                    self._complete_job(job, now_ns)
                self._dirty_sql = True
                if self.on_trade_mutated:
                    self.on_trade_mutated(ship_id, True)
                return self._store_command_result(principal_id, cid_k, dig, {"ok": True, "transfer": job.to_dict(), "contract": ctr.to_dict()})

            else:  # unload_contract / deliver_contract
                if st_id != ctr.dest_station_id:
                    return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": f"must_dock_at_dest:{ctr.dest_station_id}"})
                lot = self.cargo_lots.get(ctr.lot_id or "")
                if lot is None or lot.custodian_entity_id != str(ship_id) or lot.quantity_minor <= 0:
                    return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "no_contract_cargo_aboard"})
                queued_del = sum(
                    max(0, j.target_minor - j.moved_minor)
                    for j in self.transfer_jobs.values()
                    if j.status == "ACTIVE" and j.direction == "UNLOAD" and j.contract_id == ctr.contract_id
                )
                rem_del = min(max(0, lot.quantity_minor - queued_del), max(0, ctr.quantity_minor - ctr.delivered_minor - queued_del))
                if raw_amt is not None:
                    req_m = int(round(float(raw_amt) * MINOR_PER_UNIT))
                    if req_m <= 0:
                        return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "invalid_amount"})
                    rem_del = min(rem_del, req_m)
                if rem_del <= 0:
                    return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "nothing_to_deliver"})
                job = TransferJob(
                    transfer_id=f"xfer_{uuid.uuid4().hex[:10]}",
                    ship_id=str(ship_id),
                    station_id=st_id,
                    berth_id=b_id,
                    direction="UNLOAD",
                    commodity_id=comm,
                    service_kind=None,
                    target_minor=rem_del,
                    unit_price_minor=0,
                    rate_minor_s=self._station_rate_minor_s(st_id, "cargo_kg_s", 25.0),
                    contract_id=ctr.contract_id,
                    lot_id=lot.lot_id,
                    reservation_id=ctr.dest_res_id,
                    command_id=command_id,
                    principal_id=str(principal_id),
                    last_epoch_ns=now_ns,
                )
                self.transfer_jobs[job.transfer_id] = job
                self._track_job(job)
                if immediate:
                    self._apply_job_delta(job, job.target_minor, now_ns)
                    self._complete_job(job, now_ns)
                self._dirty_sql = True
                if self.on_trade_mutated:
                    self.on_trade_mutated(ship_id, True)
                return self._store_command_result(principal_id, cid_k, dig, {"ok": True, "transfer": job.to_dict(), "contract": ctr.to_dict()})

        # Spot Market Buy / Sell
        comm = str(commodity_id or "")
        if comm not in COMMODITY_SPECS:
            return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": f"unknown_commodity:{comm}"})
        if isinstance(raw_amt, bool) or raw_amt is None:
            return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "invalid_amount"})
        try:
            amt_f = float(raw_amt)
        except (TypeError, ValueError):
            return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "invalid_amount"})
        if not math.isfinite(amt_f) or amt_f <= 0.0:
            return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "invalid_amount"})
        qty_m = int(round(amt_f * MINOR_PER_UNIT))
        if qty_m <= 0:
            return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "invalid_amount"})
        spec = COMMODITY_SPECS[comm]

        if act == "buy":
            avail = self.available_stock_minor(st_id, comm)
            if avail < qty_m:
                return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "insufficient_station_stock", "available_minor": avail})
            req_kg = qty_m * spec.kg_per_minor_unit
            if self.ship_free_cargo_kg(ship_id) + 1e-6 < req_kg:
                return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "insufficient_ship_hold", "free_kg": self.ship_free_cargo_kg(ship_id)})
            price = self.unit_price_minor(st_id, comm)
            total_cost = (qty_m * price) // MINOR_PER_UNIT
            buyer_wid = self.account_wallet_id(principal_id)
            if int(self.wallets[buyer_wid]["balance_minor"]) < total_cost:
                return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "insufficient_funds", "required_minor": total_cost})

            res = ReservationRecord(
                reservation_id=f"res_buy_{uuid.uuid4().hex[:10]}",
                entity_id=st_id,
                commodity_id=comm,
                direction="OUT",
                quantity_minor=qty_m,
                expires_ns=now_ns + 7_200 * NS_PER_SECOND,
                status="ACTIVE",
            )
            lot = CargoLot(
                lot_id=f"lot_spot_{uuid.uuid4().hex[:8]}",
                commodity_id=comm,
                quantity_minor=0,
                custodian_entity_id=str(ship_id),
                owner_account_id=str(principal_id),
                status="HOLD",
                created_ns=now_ns,
                updated_ns=now_ns,
            )
            self.reservations[res.reservation_id] = res
            self.cargo_lots[lot.lot_id] = lot
            self._track_reservation(res)
            self._track_lot(lot)
            job = TransferJob(
                transfer_id=f"xfer_{uuid.uuid4().hex[:10]}",
                ship_id=str(ship_id),
                station_id=st_id,
                berth_id=b_id,
                direction="LOAD",
                commodity_id=comm,
                service_kind=None,
                target_minor=qty_m,
                unit_price_minor=price,
                rate_minor_s=self._station_rate_minor_s(st_id, "cargo_kg_s", 25.0),
                lot_id=lot.lot_id,
                reservation_id=res.reservation_id,
                command_id=command_id,
                principal_id=str(principal_id),
                last_epoch_ns=now_ns,
            )
            self.transfer_jobs[job.transfer_id] = job
            self._track_job(job)
            if immediate:
                self._apply_job_delta(job, job.target_minor, now_ns)
                self._complete_job(job, now_ns)
            self._dirty_sql = True
            if self.on_trade_mutated:
                self.on_trade_mutated(ship_id, True)
            return self._store_command_result(principal_id, cid_k, dig, {"ok": True, "transfer": job.to_dict(), "lot": lot.to_dict()})

        if act == "sell":
            # Find spot-owned lot(s) aboard ship (contract_id is None), excluding quantities already queued
            queued_by_lot: dict[str, int] = {}
            for j in self.transfer_jobs.values():
                if j.status == "ACTIVE" and j.direction == "UNLOAD" and j.lot_id:
                    queued_by_lot[j.lot_id] = queued_by_lot.get(j.lot_id, 0) + max(0, j.target_minor - j.moved_minor)
            owned_lots = [
                l for l in sorted(self.cargo_lots.values(), key=lambda x: x.lot_id)
                if l.custodian_entity_id == str(ship_id) and l.commodity_id == comm and l.contract_id is None and l.status == "HOLD" and (l.quantity_minor - queued_by_lot.get(l.lot_id, 0)) > 0
            ]
            total_aboard = sum(max(0, l.quantity_minor - queued_by_lot.get(l.lot_id, 0)) for l in owned_lots)
            if total_aboard < qty_m:
                return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "insufficient_ship_cargo", "aboard_minor": total_aboard})
            avail_cap = self.available_capacity_minor(st_id, comm)
            if avail_cap < qty_m:
                return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "insufficient_station_capacity", "available_cap_minor": avail_cap})
            price = max(10, int(round(self.unit_price_minor(st_id, comm) * 0.90)))
            st_wid = f"wallet_station_{st_id}"
            self.ensure_wallet(st_wid)
            total_pay = (qty_m * price) // MINOR_PER_UNIT
            if int(self.wallets[st_wid]["balance_minor"]) < total_pay:
                return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "station_insufficient_funds"})

            # Consolidate into a single target sell lot if fragmented across multiple spot buys
            primary_lot = owned_lots[0]
            if primary_lot.quantity_minor < qty_m and len(owned_lots) > 1:
                needed = qty_m - primary_lot.quantity_minor
                for extra in owned_lots[1:]:
                    free_ex = max(0, extra.quantity_minor - queued_by_lot.get(extra.lot_id, 0))
                    take = min(needed, free_ex)
                    if take > 0:
                        extra.quantity_minor -= take
                        primary_lot.quantity_minor += take
                        needed -= take
                        if extra.quantity_minor <= 0:
                            extra.status = "DELIVERED"
                    if needed <= 0:
                        break
            use_qty = min(qty_m, max(0, primary_lot.quantity_minor - queued_by_lot.get(primary_lot.lot_id, 0)))
            res_in = ReservationRecord(
                reservation_id=f"res_sell_{uuid.uuid4().hex[:10]}",
                entity_id=st_id,
                commodity_id=comm,
                direction="IN",
                quantity_minor=use_qty,
                expires_ns=now_ns + 7_200 * NS_PER_SECOND,
                status="ACTIVE",
            )
            self.reservations[res_in.reservation_id] = res_in
            job = TransferJob(
                transfer_id=f"xfer_{uuid.uuid4().hex[:10]}",
                ship_id=str(ship_id),
                station_id=st_id,
                berth_id=b_id,
                direction="UNLOAD",
                commodity_id=comm,
                service_kind=None,
                target_minor=use_qty,
                unit_price_minor=price,
                rate_minor_s=self._station_rate_minor_s(st_id, "cargo_kg_s", 25.0),
                lot_id=primary_lot.lot_id,
                reservation_id=res_in.reservation_id,
                command_id=command_id,
                principal_id=str(principal_id),
                last_epoch_ns=now_ns,
            )
            self.transfer_jobs[job.transfer_id] = job
            if immediate:
                self._apply_job_delta(job, job.target_minor, now_ns)
                self._complete_job(job, now_ns)
            self._dirty_sql = True
            if self.on_trade_mutated:
                self.on_trade_mutated(ship_id, True)
            return self._store_command_result(principal_id, cid_k, dig, {"ok": True, "transfer": job.to_dict()})

        return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": f"unsupported_trade_action:{act}"})

    # --- Transfer Job Stepping & Interruptions ---
    def _apply_job_delta(self, job: TransferJob, delta_minor: int, epoch_ns: int) -> int:
        delta = min(max(0, int(delta_minor)), max(0, job.target_minor - job.moved_minor))
        if delta <= 0 or not job.commodity_id:
            return 0
        comm = job.commodity_id
        slot = self.inventory.get((job.station_id, comm))
        lot = self.cargo_lots.get(job.lot_id or "") if job.lot_id else None
        if slot is None or lot is None:
            return 0

        if job.direction == "LOAD":
            delta = min(delta, slot.quantity_minor)
            if delta <= 0:
                return 0
            # Settle money incrementally if spot purchase
            if job.unit_price_minor > 0:
                new_cum_pay = ((job.moved_minor + delta) * job.unit_price_minor) // MINOR_PER_UNIT
                inc_pay = max(0, new_cum_pay - job.paid_minor)
                if inc_pay > 0:
                    buyer_wid = self.account_wallet_id(job.principal_id or "acc_captain")
                    st_wid = f"wallet_station_{job.station_id}"
                    self.ensure_wallet(st_wid)
                    sref = f"spot_buy:{self.universe_id}:{job.transfer_id}:m{job.movement_seq}"
                    ok, _ = self._transfer_money(
                        debit_wallet_id=buyer_wid,
                        credit_wallet_id=st_wid,
                        amount_minor=inc_pay,
                        settlement_ref=sref,
                        reason=f"spot_buy:{comm}",
                        epoch_ns=epoch_ns,
                    )
                    if not ok:
                        job.status = "CANCELLED"
                        return 0
                    job.paid_minor += inc_pay
            slot.quantity_minor -= delta
            lot.quantity_minor += delta
            lot.updated_ns = int(epoch_ns)
            if job.contract_id and job.contract_id in self.contracts:
                self.contracts[job.contract_id].loaded_minor += delta
            if job.reservation_id and job.reservation_id in self.reservations:
                r = self.reservations[job.reservation_id]
                r.quantity_minor = max(0, r.quantity_minor - delta)
                if r.quantity_minor == 0 and r.status == "ACTIVE":
                    r.status = "CONSUMED"
            job.movement_seq += 1
            job.moved_minor += delta
            job.last_epoch_ns = int(epoch_ns)
            self._record_commodity_move(
                movement_id=f"{job.transfer_id}:m{job.movement_seq}",
                commodity_id=comm,
                source_entity_id=job.station_id,
                dest_entity_id=job.ship_id,
                quantity_minor=delta,
                reason="contract_load" if job.contract_id else "spot_buy",
                epoch_ns=epoch_ns,
            )
            self.recompute_ship_cargo_mass(job.ship_id)
            return delta

        else:  # UNLOAD (delivery or spot sell)
            delta = min(delta, lot.quantity_minor, max(0, slot.capacity_minor - slot.quantity_minor))
            if delta <= 0:
                return 0
            if job.unit_price_minor > 0:
                new_cum_pay = ((job.moved_minor + delta) * job.unit_price_minor) // MINOR_PER_UNIT
                inc_pay = max(0, new_cum_pay - job.paid_minor)
                if inc_pay > 0:
                    seller_wid = self.account_wallet_id(job.principal_id or "acc_captain")
                    st_wid = f"wallet_station_{job.station_id}"
                    self.ensure_wallet(st_wid)
                    sref = f"spot_sell:{self.universe_id}:{job.transfer_id}:m{job.movement_seq}"
                    ok, _ = self._transfer_money(
                        debit_wallet_id=st_wid,
                        credit_wallet_id=seller_wid,
                        amount_minor=inc_pay,
                        settlement_ref=sref,
                        reason=f"spot_sell:{comm}",
                        epoch_ns=epoch_ns,
                    )
                    if ok:
                        job.paid_minor += inc_pay
            lot.quantity_minor -= delta
            lot.updated_ns = int(epoch_ns)
            slot.quantity_minor += delta
            if job.contract_id and job.contract_id in self.contracts:
                self.contracts[job.contract_id].delivered_minor += delta
            if job.reservation_id and job.reservation_id in self.reservations:
                r = self.reservations[job.reservation_id]
                r.quantity_minor = max(0, r.quantity_minor - delta)
                if r.quantity_minor == 0 and r.status == "ACTIVE":
                    r.status = "CONSUMED"
            if lot.quantity_minor == 0 and lot.contract_id is None:
                lot.status = "DELIVERED"
            job.movement_seq += 1
            job.moved_minor += delta
            job.last_epoch_ns = int(epoch_ns)
            self._record_commodity_move(
                movement_id=f"{job.transfer_id}:m{job.movement_seq}",
                commodity_id=comm,
                source_entity_id=job.ship_id,
                dest_entity_id=job.station_id,
                quantity_minor=delta,
                reason="contract_deliver" if job.contract_id else "spot_sell",
                epoch_ns=epoch_ns,
            )
            self.recompute_ship_cargo_mass(job.ship_id)
            return delta

    def _complete_job(self, job: TransferJob, epoch_ns: int) -> None:
        if job.status != "ACTIVE":
            return
        job.status = "COMPLETED"
        if job.reservation_id and job.reservation_id in self.reservations:
            r = self.reservations[job.reservation_id]
            if r.status == "ACTIVE" and r.contract_id is None:
                r.status = "CONSUMED" if job.moved_minor >= job.target_minor else "RELEASED"
        if job.direction == "UNLOAD" and job.contract_id and job.contract_id in self.contracts:
            ctr = self.contracts[job.contract_id]
            if ctr.delivered_minor >= ctr.quantity_minor:
                lot = self.cargo_lots.get(ctr.lot_id or "")
                if lot is not None and lot.quantity_minor == 0:
                    lot.status = "DELIVERED"
                self._settle_contract_payout(ctr, payout_minor=ctr.reward_minor, settlement_kind="COMPLETED", epoch_ns=epoch_ns)
                ctr.status = "COMPLETED"
                ctr.revision += 1
                for rid in (ctr.source_res_id, ctr.dest_res_id):
                    if rid and rid in self.reservations and self.reservations[rid].status == "ACTIVE":
                        self.reservations[rid].status = "CONSUMED"
        self._dirty_sql = True

    def cancel_active_transfers(self, *, ship_id: str, principal_id: str = "", reason: str = "cancelled", command_id: str | None = None) -> dict[str, Any]:
        cid_k, dig, replay = self._check_idempotent_command(
            principal_id or "system", command_id, {"op": "cancel_transfer", "ship_id": ship_id},
        )
        if replay is not None:
            return replay
        now_ns = int(self.scheduler.nodes[ship_id].epoch_ns) if ship_id in self.scheduler.nodes else 0
        cancelled: list[str] = []
        for job in self.transfer_jobs.values():
            if job.ship_id == str(ship_id) and job.status == "ACTIVE":
                job.status = "CANCELLED"
                job.last_epoch_ns = now_ns
                # Release non-contract spot reservation remaining amount ONCE
                if job.reservation_id and job.reservation_id in self.reservations and job.contract_id is None:
                    r = self.reservations[job.reservation_id]
                    if r.status == "ACTIVE":
                        r.status = "RELEASED"
                cancelled.append(job.transfer_id)
        if cancelled:
            self._dirty_sql = True
        return self._store_command_result(principal_id, cid_k, dig, {"ok": True, "cancelled_transfers": cancelled})

    def _expire_records(self, epoch_ns: int) -> list[dict[str, Any]]:
        self._ensure_live_indexes()
        ep = int(epoch_ns)
        if self._next_expire_due_ns > 0 and ep < self._next_expire_due_ns:
            return []
        evs: list[dict[str, Any]] = []
        next_due: int | None = None
        for bid_k, br in list(self._live_berths.items()):
            if br.status != "ACTIVE":
                self._live_berths.pop(bid_k, None)
                continue
            if ep >= br.expires_ns:
                br.status = "EXPIRED"
                self._live_berths.pop(bid_k, None)
                self._dirty_sql = True
                evs.append({"kind": "berth_reservation_expired", "berth_res_id": br.berth_res_id, "ship_id": br.ship_id, "epoch_ns": ep})
            else:
                next_due = br.expires_ns if next_due is None else min(next_due, br.expires_ns)
        for cid_k, ctr in list(self._live_contracts.items()):
            if ctr.status not in ("RESERVED", "ACCEPTED", "IN_PROGRESS"):
                self._live_contracts.pop(cid_k, None)
                continue
            if ep > ctr.deadline_ns:
                for jid, job in list(self._live_jobs.items()):
                    if job.contract_id == ctr.contract_id and job.status == "ACTIVE":
                        job.status = "FAILED"
                        self._live_jobs.pop(jid, None)
                if ctr.partial_policy == "PRO_RATA" and ctr.delivered_minor > 0:
                    payout = (ctr.reward_minor * ctr.delivered_minor) // max(1, ctr.quantity_minor)
                    self._settle_contract_payout(ctr, payout_minor=payout, settlement_kind="PRO_RATA", epoch_ns=ep)
                    self._release_contract_resources(ctr, new_status="EXPIRED", epoch_ns=ep)
                else:
                    self._release_contract_resources(ctr, new_status="EXPIRED", epoch_ns=ep)
                self._live_contracts.pop(cid_k, None)
                evs.append({"kind": "contract_expired", "contract_id": ctr.contract_id, "ship_id": ctr.assigned_ship_id, "epoch_ns": ep})
            else:
                d_due = ctr.deadline_ns + 1
                next_due = d_due if next_due is None else min(next_due, d_due)
        for rid_k, r in list(self._live_reservations.items()):
            if r.status != "ACTIVE":
                self._live_reservations.pop(rid_k, None)
                continue
            if ep >= r.expires_ns:
                r.status = "EXPIRED"
                self._live_reservations.pop(rid_k, None)
                self._dirty_sql = True
            else:
                next_due = r.expires_ns if next_due is None else min(next_due, r.expires_ns)
        self._next_expire_due_ns = next_due if next_due is not None else (ep + 3_600 * NS_PER_SECOND)
        return evs

    def on_docked(self, ship_id: str, station_id: str, berth_id: str, epoch_ns: int) -> None:
        self._ensure_live_indexes()
        for bid_k, br in list(self._live_berths.items()):
            if br.status != "ACTIVE":
                self._live_berths.pop(bid_k, None)
                continue
            if br.ship_id == ship_id and br.station_id == station_id and br.berth_id == berth_id:
                br.status = "DOCKED"
                self._live_berths.pop(bid_k, None)
                self._dirty_sql = True

    def on_undocked(self, ship_id: str, station_id: str, berth_id: str, epoch_ns: int) -> None:
        self._ensure_live_indexes()
        for jid, job in list(self._live_jobs.items()):
            if job.status != "ACTIVE":
                self._live_jobs.pop(jid, None)
                continue
            if job.ship_id == ship_id:
                job.status = "CANCELLED"
                self._live_jobs.pop(jid, None)
                job.last_epoch_ns = int(epoch_ns)
                if job.reservation_id and job.reservation_id in self.reservations and job.contract_id is None:
                    r = self.reservations[job.reservation_id]
                    if r.status == "ACTIVE":
                        r.status = "RELEASED"
                self._dirty_sql = True

    def on_ship_destroyed(self, ship_id: str, epoch_ns: int, reason: str = "destroyed", wreck_id: str | None = None) -> list[dict[str, Any]]:
        self._ensure_live_indexes()
        evs: list[dict[str, Any]] = []
        w_id = wreck_id or f"wreck_{ship_id}_{int(epoch_ns)}"
        for jid, job in list(self._live_jobs.items()):
            if job.ship_id == ship_id and job.status == "ACTIVE":
                job.status = "FAILED"
                job.last_epoch_ns = int(epoch_ns)
                self._live_jobs.pop(jid, None)
        for lid, lot in list(self._live_lots.items()):
            if lot.status not in ("HOLD", "RESERVED", "TRANSIT"):
                self._live_lots.pop(lid, None)
                continue
            if lot.custodian_entity_id == ship_id and lot.quantity_minor > 0:
                lot.status = "LOST"
                lot.wreck_id = w_id
                lot.updated_ns = int(epoch_ns)
                self.lost_cargo_minor[lot.commodity_id] = self.lost_cargo_minor.get(lot.commodity_id, 0) + int(lot.quantity_minor)
                self._live_lots.pop(lid, None)
                evs.append({"kind": "cargo_lot_lost", "ship_id": ship_id, "lot_id": lot.lot_id, "wreck_id": w_id, "quantity_minor": lot.quantity_minor, "epoch_ns": int(epoch_ns)})
        for cid_k, ctr in list(self._live_contracts.items()):
            if ctr.assigned_ship_id == ship_id and ctr.status in ("RESERVED", "ACCEPTED", "IN_PROGRESS"):
                self._release_contract_resources(ctr, new_status="FAILED", epoch_ns=int(epoch_ns))
                self._live_contracts.pop(cid_k, None)
                evs.append({"kind": "contract_failed_ship_destroyed", "contract_id": ctr.contract_id, "ship_id": ship_id, "reason": reason, "epoch_ns": int(epoch_ns)})
        for bid_k, br in list(self._live_berths.items()):
            if br.ship_id == ship_id and br.status == "ACTIVE":
                br.status = "RELEASED"
                self._live_berths.pop(bid_k, None)
        self.recompute_ship_cargo_mass(ship_id)
        self._dirty_sql = True
        return evs

    def advance_to(self, target_epoch_ns: int, runtime: Any | None = None) -> list[dict[str, Any]]:
        """Advance all active docked physical transfers & expirations cleanly to `target_epoch_ns`."""
        self._ensure_live_indexes()
        t_ns = int(target_epoch_ns)
        evs: list[dict[str, Any]] = []
        # Detect any ships that became DESTROYED on runtime/scheduler
        if self._live_lots or self._live_contracts:
            for sid, node in self.scheduler.nodes.items():
                if node.fidelity == "DESTROYED" or node.engineering.destroyed:
                    has_unsettled = any(
                        l.custodian_entity_id == sid and l.status in ("HOLD", "RESERVED", "TRANSIT") and l.quantity_minor > 0
                        for l in self._live_lots.values()
                    ) or any(
                        c.assigned_ship_id == sid and c.status in ("RESERVED", "ACCEPTED", "IN_PROGRESS")
                        for c in self._live_contracts.values()
                    )
                    if has_unsettled:
                        evs.extend(self.on_ship_destroyed(sid, t_ns, str(node.engineering.destroy_reason or "destroyed")))

        # Advance ONLY active transfer jobs while ships remain docked
        for job in sorted(list(self._live_jobs.values()), key=lambda j: j.transfer_id):
            if job.status != "ACTIVE":
                self._live_jobs.pop(job.transfer_id, None)
                continue
            node = self.scheduler.nodes.get(job.ship_id)
            if node is None or node.fidelity != "DOCKED" or node.docked_station_id != job.station_id:
                job.status = "CANCELLED"
                job.last_epoch_ns = t_ns
                if job.reservation_id and job.reservation_id in self.reservations and job.contract_id is None:
                    r = self.reservations[job.reservation_id]
                    if r.status == "ACTIVE":
                        r.status = "RELEASED"
                self._dirty_sql = True
                continue
            # Also check deadline before finishing contract transfer
            if job.contract_id and job.contract_id in self.contracts and t_ns > self.contracts[job.contract_id].deadline_ns:
                continue
            dt_s = max(0.0, (t_ns - job.last_epoch_ns) / float(NS_PER_SECOND))
            if dt_s <= 0.0:
                continue
            raw_m = job.remainder_minor + dt_s * job.rate_minor_s
            delta = int(math.floor(raw_m + 1e-9))
            job.remainder_minor = raw_m - float(delta)
            if delta > 0:
                moved = self._apply_job_delta(job, delta, t_ns)
                if runtime is not None:
                    self.recompute_ship_cargo_mass(job.ship_id, runtime=runtime)
                if job.moved_minor >= job.target_minor:
                    self._complete_job(job, t_ns)
                    evs.append({
                        "kind": "cargo_transfer_completed",
                        "ship_id": job.ship_id,
                        "transfer_id": job.transfer_id,
                        "commodity_id": job.commodity_id,
                        "moved_minor": job.moved_minor,
                        "contract_id": job.contract_id,
                        "epoch_ns": t_ns,
                    })
                elif moved > 0:
                    job.last_epoch_ns = t_ns
            else:
                job.last_epoch_ns = t_ns

        evs.extend(self._expire_records(t_ns))
        return evs

    # --- Backward-Compatible StationServiceLedger API (PU-07/PU-08) ---
    def station_services(self, station_id: str) -> dict[str, Any]:
        sid = str(station_id)
        if sid not in self.catalogue.stations and (sid, "main_fuel_kg") not in self.inventory:
            return {"ok": False, "reason": "unknown_station"}
        stock: dict[str, float] = {}
        for (eid, cid), slot in sorted(self.inventory.items()):
            if eid == sid:
                stock[cid] = round(slot.quantity_minor / float(MINOR_PER_UNIT), 6)
        out: dict[str, Any] = {"ok": True, "station_id": sid, "stock": stock}
        if sid in self.catalogue.stations:
            st = self.catalogue.stations[sid]
            out["parent_body_id"] = st.parent_body_id
            out["name"] = st.name
            out["berth_ids"] = [p.berth_id for p in st.ports]
            if st.region_id:
                out["region_id"] = st.region_id
            if st.archetype:
                out["archetype"] = st.archetype
            if st.service_rates is not None:
                out["service_rates"] = dict(st.service_rates)
        return out

    def station_market(self, station_id: str) -> dict[str, Any]:
        sid = str(station_id)
        st = self.catalogue.stations.get(sid)
        if st is None or not st.public_visible:
            return {"ok": False, "reason": "unknown_station"}
        rows: list[dict[str, Any]] = []
        for cid, spec in sorted(COMMODITY_SPECS.items()):
            slot = self.inventory.get((sid, cid))
            qty = slot.quantity_minor if slot else 0
            cap = slot.capacity_minor if slot else spec.default_station_cap_minor
            avail = self.available_stock_minor(sid, cid)
            free_cap = self.available_capacity_minor(sid, cid)
            buy_p = self.unit_price_minor(sid, cid)
            sell_p = max(10, int(round(buy_p * 0.90)))
            rows.append({
                "commodity_id": cid,
                "name": spec.name,
                "unit": spec.unit,
                "stock_minor": qty,
                "available_minor": avail,
                "available_units": round(avail / float(MINOR_PER_UNIT), 3),
                "capacity_minor": cap,
                "free_capacity_minor": free_cap,
                "buy_price_minor": buy_p,
                "sell_price_minor": sell_p,
            })
        return {
            "ok": True,
            "station_id": sid,
            "name": st.name,
            "parent_body_id": st.parent_body_id,
            "station_wallet_minor": int(self.wallets.get(f"wallet_station_{sid}", {}).get("balance_minor", 0)),
            "commodities": rows,
        }

    def ship_cargo_snapshot(self, ship_id: str, account_id: str | None = None) -> dict[str, Any]:
        node = self.scheduler.nodes.get(str(ship_id))
        if node is None:
            return {"ok": False, "reason": "unknown_ship"}
        self.recompute_ship_cargo_mass(str(ship_id))
        lots = [
            l.to_dict() for l in sorted(self.cargo_lots.values(), key=lambda x: x.lot_id)
            if l.custodian_entity_id == str(ship_id) and (l.quantity_minor > 0 or l.status in ("HOLD", "LOST"))
        ]
        jobs = [j.to_dict() for j in sorted(self.transfer_jobs.values(), key=lambda x: x.transfer_id) if j.ship_id == str(ship_id)]
        ctrs = []
        for c in sorted(self.contracts.values(), key=lambda x: x.contract_id):
            if c.assigned_ship_id == str(ship_id):
                cd = c.to_dict()
                cd["card"] = self.build_contract_card(c, ship_id=str(ship_id), now_ns=int(node.epoch_ns))
                ctrs.append(cd)
        acct = account_id or "acc_captain"
        wid = self.account_wallet_id(acct)
        berth_res = [
            br.to_dict() for br in self.berth_reservations.values()
            if br.ship_id == str(ship_id) and br.status == "ACTIVE"
        ]
        ship_s = str(ship_id)
        money_tail = [
            m for m in self.money_ledger
            if m.get("debit_wallet") == wid
            or m.get("credit_wallet") == wid
            or f":{ship_s}:" in str(m.get("settlement_ref", ""))
        ][-12:]
        comm_tail = [
            cm for cm in self.commodity_ledger
            if cm.get("source_entity_id") == ship_s or cm.get("dest_entity_id") == ship_s
        ][-12:]
        return {
            "ok": True,
            "ship_id": ship_s,
            "cargo_mass_kg": round(node.engineering.cargo_mass_kg, 4),
            "cargo_cap_kg": round(node.engineering.cargo_cap_kg, 4),
            "free_hold_kg": round(self.ship_free_cargo_kg(ship_s), 4),
            "wallet_id": wid,
            "wallet_balance_minor": int(self.wallets[wid]["balance_minor"]),
            "wallet_cr": round(self.wallets[wid]["balance_minor"] / float(CURRENCY_MINOR_PER_CR), 2),
            "lots": lots,
            "transfers": jobs,
            "contracts": ctrs,
            "berth_reservations": berth_res,
            "money_ledger_tail": money_tail,
            "commodity_ledger_tail": comm_tail,
        }

    def request_service(
        self,
        *,
        ship_id: str,
        principal_id: str,
        request: dict[str, Any],
    ) -> dict[str, Any]:
        """Execute docked finite fuel/O2/repair service backed by unified inventory, payment & idempotency."""
        node = self.scheduler.nodes.get(str(ship_id))
        if node is None:
            return {"ok": False, "reason": "unknown_ship"}
        if node.fidelity != "DOCKED" or not node.docked_station_id:
            return {"ok": False, "reason": "must_be_docked"}
        sid = node.docked_station_id
        service = str(request.get("service", "refuel_main")).lower()
        cmd_id = request.get("command_id")
        cid_k, dig, replay = self._check_idempotent_command(
            principal_id,
            cmd_id,
            {
                "op": f"svc_{service}",
                "ship_id": ship_id,
                "station_id": sid,
                "amount_kg": request.get("amount_kg"),
                "drive_profile": request.get("drive_profile") or request.get("profile_id"),
            },
        )
        if replay is not None:
            return replay

        def _parse_pos(raw: Any, default_val: float) -> float | None:
            val = default_val if raw is None else raw
            if isinstance(val, bool):
                return None
            try:
                f = float(val)
            except (TypeError, ValueError):
                return None
            return f if (math.isfinite(f) and f > 0.0) else None

        now_ns = int(node.epoch_ns)
        payer_wid = self.account_wallet_id(principal_id or "acc_captain")
        st_wid = f"wallet_station_{sid}"
        self.ensure_wallet(st_wid)

        if service in ("refuel_main", "refuel_rcs", "resupply_o2"):
            defaults = {"refuel_main": (150.0, "main_fuel_kg"), "refuel_rcs": (40.0, "rcs_fuel_kg"), "resupply_o2": (20.0, "o2_kg")}
            def_amt, comm = defaults[service]
            req_kg = _parse_pos(request.get("amount_kg"), def_amt)
            if req_kg is None:
                return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "invalid_amount"})
            if service == "refuel_main":
                cur_kg, cap_kg, oos_err = node.engineering.main_fuel_kg, node.engineering.main_fuel_cap_kg, "station_out_of_fuel"
            elif service == "refuel_rcs":
                cur_kg, cap_kg, oos_err = node.engineering.rcs_fuel_kg, node.engineering.rcs_fuel_cap_kg, "station_out_of_rcs"
            else:
                cur_kg, cap_kg, oos_err = node.engineering.o2_kg, node.engineering.o2_cap_kg, "station_out_of_o2"

            room_kg = max(0.0, cap_kg - cur_kg)
            avail_m = self.available_stock_minor(sid, comm)
            if avail_m <= 0:
                return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": oos_err, "station_id": sid})
            avail_kg = avail_m / float(MINOR_PER_UNIT)
            transfer_kg = min(req_kg, room_kg, avail_kg)
            qty_m = min(avail_m, max(0, int(round(transfer_kg * MINOR_PER_UNIT))))
            transfer_kg = qty_m / float(MINOR_PER_UNIT)

            price = self.unit_price_minor(sid, comm)
            cost_minor = (qty_m * price) // MINOR_PER_UNIT if qty_m > 0 else 0
            if cost_minor > 0 and int(self.wallets[payer_wid]["balance_minor"]) < cost_minor:
                return self._store_command_result(principal_id, cid_k, dig, {
                    "ok": False, "reason": "insufficient_funds", "required_minor": cost_minor, "balance_minor": self.wallets[payer_wid]["balance_minor"],
                })
            if cost_minor > 0:
                sref = f"svc:{self.universe_id}:{sid}:{ship_id}:{self._next_seq()}:{uuid.uuid4().hex[:6]}"
                self._transfer_money(debit_wallet_id=payer_wid, credit_wallet_id=st_wid, amount_minor=cost_minor, settlement_ref=sref, reason=service, epoch_ns=now_ns)

            slot = self.inventory[(sid, comm)]
            slot.quantity_minor = max(0, slot.quantity_minor - qty_m)
            if qty_m > 0:
                self.service_consumed_minor[comm] = self.service_consumed_minor.get(comm, 0) + qty_m
            new_st_kg = round(slot.quantity_minor / float(MINOR_PER_UNIT), 6)
            if service == "refuel_main":
                node.engineering.main_fuel_kg = round(cur_kg + transfer_kg, 6)
                ship_val = round(node.engineering.main_fuel_kg, 4)
                ship_key, st_key = "ship_main_fuel_kg", "station_main_fuel_kg"
            elif service == "refuel_rcs":
                node.engineering.rcs_fuel_kg = round(cur_kg + transfer_kg, 6)
                ship_val = round(node.engineering.rcs_fuel_kg, 4)
                ship_key, st_key = "ship_rcs_fuel_kg", "station_rcs_fuel_kg"
            else:
                node.engineering.o2_kg = round(cur_kg + transfer_kg, 6)
                ship_val = round(node.engineering.o2_kg, 4)
                ship_key, st_key = "ship_o2_kg", "station_o2_kg"

            self._record_commodity_move(
                movement_id=f"svc_{uuid.uuid4().hex[:10]}",
                commodity_id=comm,
                source_entity_id=sid,
                dest_entity_id=str(ship_id),
                quantity_minor=qty_m,
                reason=service,
                epoch_ns=now_ns,
            )
            res = {
                "ok": True,
                "service": service,
                "station_id": sid,
                "ship_id": ship_id,
                "principal_id": principal_id,
                "transferred_kg": round(transfer_kg, 4),
                "cost_minor": cost_minor,
                "wallet_balance_minor": int(self.wallets[payer_wid]["balance_minor"]),
                ship_key: ship_val,
                st_key: round(new_st_kg, 4),
            }
            self._dirty_sql = True
            if self.on_service_applied:
                self.on_service_applied(ship_id)
            elif self.on_trade_mutated:
                self.on_trade_mutated(ship_id, True)
            return self._store_command_result(principal_id, cid_k, dig, res)

        if service == "repair_hull":
            missing = max(0.0, 1.0 - node.engineering.hull_integrity)
            avail_m = self.available_stock_minor(sid, "repair_units")
            needed_u = missing * 20.0
            used_u = min(avail_m / float(MINOR_PER_UNIT), needed_u)
            if used_u <= 0.0 and missing > 0.0:
                return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "station_out_of_repair_parts", "station_id": sid})
            qty_m = min(avail_m, max(0, int(round(used_u * MINOR_PER_UNIT))))
            used_u = qty_m / float(MINOR_PER_UNIT)
            price = self.unit_price_minor(sid, "repair_units")
            cost_minor = (qty_m * price) // MINOR_PER_UNIT if qty_m > 0 else 0
            if cost_minor > 0 and int(self.wallets[payer_wid]["balance_minor"]) < cost_minor:
                return self._store_command_result(principal_id, cid_k, dig, {"ok": False, "reason": "insufficient_funds", "required_minor": cost_minor})
            if cost_minor > 0:
                sref = f"svc:{self.universe_id}:{sid}:{ship_id}:{self._next_seq()}:{uuid.uuid4().hex[:6]}"
                self._transfer_money(debit_wallet_id=payer_wid, credit_wallet_id=st_wid, amount_minor=cost_minor, settlement_ref=sref, reason=service, epoch_ns=now_ns)

            slot = self.inventory[(sid, "repair_units")]
            slot.quantity_minor = max(0, slot.quantity_minor - qty_m)
            if qty_m > 0:
                self.service_consumed_minor["repair_units"] = self.service_consumed_minor.get("repair_units", 0) + qty_m
            node.engineering.hull_integrity = min(1.0, node.engineering.hull_integrity + used_u / 20.0)
            if used_u > 0.0:
                node.engineering.wear = max(0.0, node.engineering.wear - 0.1)
            self._record_commodity_move(
                movement_id=f"svc_{uuid.uuid4().hex[:10]}",
                commodity_id="repair_units",
                source_entity_id=sid,
                dest_entity_id=str(ship_id),
                quantity_minor=qty_m,
                reason="repair_hull",
                epoch_ns=now_ns,
            )
            res = {
                "ok": True,
                "service": "repair_hull",
                "station_id": sid,
                "ship_id": ship_id,
                "repair_units_used": round(used_u, 4),
                "cost_minor": cost_minor,
                "wallet_balance_minor": int(self.wallets[payer_wid]["balance_minor"]),
                "hull_integrity": round(node.engineering.hull_integrity, 4),
                "station_repair_units": round(slot.quantity_minor / float(MINOR_PER_UNIT), 4),
            }
            self._dirty_sql = True
            if self.on_service_applied:
                self.on_service_applied(ship_id)
            elif self.on_trade_mutated:
                self.on_trade_mutated(ship_id, True)
            return self._store_command_result(principal_id, cid_k, dig, res)

        if service == "refit_drive":
            target_drive = str(request.get("drive_profile") or request.get("profile_id") or "").strip()
            if not is_refittable_drive_profile(target_drive):
                return self._store_command_result(principal_id, cid_k, dig, {
                    "ok": False,
                    "reason": "unsupported_drive_profile",
                    "allowed_drives": list(list_refittable_drive_profiles()),
                })
            prev_drive = str(node.profile.profile_id)
            if prev_drive == target_drive:
                res = {
                    "ok": True,
                    "service": "refit_drive",
                    "station_id": sid,
                    "ship_id": ship_id,
                    "principal_id": principal_id,
                    "previous_drive_profile": prev_drive,
                    "drive_profile": target_drive,
                    "already_equipped": True,
                    "cost_minor": 0,
                    "wallet_balance_minor": int(self.wallets[payer_wid]["balance_minor"]),
                    "ship_main_fuel_kg": round(node.engineering.main_fuel_kg, 4),
                    "ship_main_fuel_cap_kg": round(node.engineering.main_fuel_cap_kg, 4),
                }
                return self._store_command_result(principal_id, cid_k, dig, res)
            cost_minor = int(DRIVE_REFIT_COST_MINOR)
            if cost_minor > 0 and int(self.wallets[payer_wid]["balance_minor"]) < cost_minor:
                return self._store_command_result(principal_id, cid_k, dig, {
                    "ok": False,
                    "reason": "insufficient_funds",
                    "required_minor": cost_minor,
                    "balance_minor": int(self.wallets[payer_wid]["balance_minor"]),
                })
            if cost_minor > 0:
                sref = f"svc:{self.universe_id}:{sid}:{ship_id}:{self._next_seq()}:{uuid.uuid4().hex[:6]}"
                self._transfer_money(
                    debit_wallet_id=payer_wid,
                    credit_wallet_id=st_wid,
                    amount_minor=cost_minor,
                    settlement_ref=sref,
                    reason="refit_drive",
                    epoch_ns=now_ns,
                )
            specs = starter_engineering_specs_for_drive(target_drive)
            node.profile = get_propulsion_profile(target_drive)
            node.engineering.dry_mass_kg = float(specs["dry_mass_kg"])
            node.engineering.main_fuel_cap_kg = float(specs["main_fuel_cap_kg"])
            node.engineering.rcs_fuel_cap_kg = float(specs["rcs_fuel_cap_kg"])
            node.engineering.reactor_power_w = float(specs["reactor_power_w"])
            node.engineering.radiator_area_m2 = float(specs["radiator_area_m2"])
            # Conservation: never mint phantom reaction mass on refit; clamp to new cap only if downsizing
            node.engineering.main_fuel_kg = round(min(node.engineering.main_fuel_kg, node.engineering.main_fuel_cap_kg), 6)
            node.engineering.rcs_fuel_kg = round(min(node.engineering.rcs_fuel_kg, node.engineering.rcs_fuel_cap_kg), 6)
            node.engineering.thermal_tripped = False
            node.engineering.temp_k = min(node.engineering.temp_k, node.engineering.t_ambient_k + 40.0)
            res = {
                "ok": True,
                "service": "refit_drive",
                "station_id": sid,
                "ship_id": ship_id,
                "principal_id": principal_id,
                "previous_drive_profile": prev_drive,
                "drive_profile": target_drive,
                "drive_name": node.profile.name,
                "already_equipped": False,
                "cost_minor": cost_minor,
                "wallet_balance_minor": int(self.wallets[payer_wid]["balance_minor"]),
                "ship_main_fuel_kg": round(node.engineering.main_fuel_kg, 4),
                "ship_main_fuel_cap_kg": round(node.engineering.main_fuel_cap_kg, 4),
                "radiator_area_m2": round(node.engineering.radiator_area_m2, 2),
                "reactor_power_w": round(node.engineering.reactor_power_w, 1),
            }
            self._dirty_sql = True
            if self.on_service_applied:
                self.on_service_applied(ship_id)
            elif self.on_trade_mutated:
                self.on_trade_mutated(ship_id, True)
            return self._store_command_result(principal_id, cid_k, dig, res)

        return {"ok": False, "reason": f"unsupported_service:{service}"}

    @property
    def stocks(self) -> dict[str, dict[str, float]]:
        """Compatibility view mapping station_id -> {commodity_id: float_units}."""
        out: dict[str, dict[str, float]] = {}
        for (eid, cid), slot in self.inventory.items():
            out.setdefault(eid, {})[cid] = round(slot.quantity_minor / float(MINOR_PER_UNIT), 6)
        return out

    def apply_recipe_exchange(
        self,
        *,
        station_id: str,
        recipe_id: str,
        inputs_minor: dict[str, int],
        outputs_minor: dict[str, int],
        epoch_ns: int,
    ) -> tuple[bool, str]:
        """Atomically execute a station production recipe using finite unreserved stock and bounded storage."""
        sid = str(station_id)
        for cid, req in inputs_minor.items():
            if cid not in COMMODITY_SPECS or req <= 0:
                continue
            if self.available_stock_minor(sid, cid) < req:
                return False, "BLOCKED_INPUT"
        for cid, out_m in outputs_minor.items():
            if cid not in COMMODITY_SPECS or out_m <= 0:
                continue
            if self.available_capacity_minor(sid, cid) < out_m:
                return False, "BLOCKED_CAP"
        for cid, req in inputs_minor.items():
            if cid not in COMMODITY_SPECS or req <= 0:
                continue
            self.inventory[(sid, cid)].quantity_minor -= req
            self.recipe_consumed_minor[cid] = self.recipe_consumed_minor.get(cid, 0) + req
            self._record_commodity_move(
                movement_id=f"rcp_in_{sid}_{recipe_id}_{self._next_seq()}_{uuid.uuid4().hex[:6]}",
                commodity_id=cid,
                source_entity_id=sid,
                dest_entity_id=None,
                quantity_minor=req,
                reason=f"recipe_consume:{recipe_id}",
                epoch_ns=epoch_ns,
            )
        for cid, out_m in outputs_minor.items():
            if cid not in COMMODITY_SPECS or out_m <= 0:
                continue
            slot = self.inventory[(sid, cid)]
            slot.quantity_minor += out_m
            self.recipe_produced_minor[cid] = self.recipe_produced_minor.get(cid, 0) + out_m
            self._record_commodity_move(
                movement_id=f"rcp_out_{sid}_{recipe_id}_{self._next_seq()}_{uuid.uuid4().hex[:6]}",
                commodity_id=cid,
                source_entity_id=None,
                dest_entity_id=sid,
                quantity_minor=out_m,
                reason=f"recipe_produce:{recipe_id}",
                epoch_ns=epoch_ns,
            )
        self._dirty_sql = True
        return True, "COMPLETED"

    def consume_station_upkeep(
        self,
        *,
        station_id: str,
        commodity_id: str,
        quantity_minor: int,
        epoch_ns: int,
        reason: str = "station_upkeep",
    ) -> int:
        """Consume finite unreserved station upkeep inventory strictly capped by availability (never < 0)."""
        avail = self.available_stock_minor(str(station_id), str(commodity_id))
        taken = min(max(0, int(quantity_minor)), avail)
        if taken <= 0:
            return 0
        self.inventory[(str(station_id), str(commodity_id))].quantity_minor -= taken
        self.upkeep_consumed_minor[str(commodity_id)] = self.upkeep_consumed_minor.get(str(commodity_id), 0) + taken
        self._record_commodity_move(
            movement_id=f"upk_{station_id}_{commodity_id}_{self._next_seq()}_{uuid.uuid4().hex[:6]}",
            commodity_id=str(commodity_id),
            source_entity_id=str(station_id),
            dest_entity_id=None,
            quantity_minor=taken,
            reason=reason,
            epoch_ns=epoch_ns,
        )
        self._dirty_sql = True
        return taken

    def create_dynamic_contract(
        self,
        *,
        title: str,
        source_station_id: str,
        dest_station_id: str,
        commodity_id: str,
        quantity_minor: int,
        reward_minor: int,
        deadline_ns: int,
        mission_kind: str = "CARGO",
        source: str = "DEMAND",
        epoch_ns: int = 0,
    ) -> FreightContract | None:
        if commodity_id not in COMMODITY_SPECS or quantity_minor <= 0 or reward_minor <= 0:
            return None
        if source_station_id not in self.catalogue.stations or dest_station_id not in self.catalogue.stations:
            return None
        issuer_wid = f"wallet_station_{dest_station_id}"
        self.ensure_wallet(issuer_wid)
        if int(self.wallets[issuer_wid]["balance_minor"]) < int(reward_minor):
            return None
        cid = f"ctr_{source.lower()}_{source_station_id[:6]}_{dest_station_id[:6]}_{self._next_seq()}_{uuid.uuid4().hex[:4]}"
        ctr = FreightContract(
            contract_id=cid,
            title=str(title),
            source_station_id=str(source_station_id),
            dest_station_id=str(dest_station_id),
            commodity_id=str(commodity_id),
            quantity_minor=int(quantity_minor),
            reward_minor=int(reward_minor),
            deadline_ns=int(deadline_ns),
            issuer_wallet_id=issuer_wid,
            mission_kind=str(mission_kind).upper(),
            source=str(source).upper(),
        )
        self.contracts[cid] = ctr
        self._dirty_sql = True
        return ctr

    # --- Conservation & Reconciliation Audit ---
    def reconcile_ledger(self) -> dict[str, Any]:
        """Verify strict wallet / escrow / commodity ledger conservation invariants."""
        total_wallet_minor = sum(int(w["balance_minor"]) for w in self.wallets.values())
        neg_inv = [k for k, v in self.inventory.items() if v.quantity_minor < 0 or v.quantity_minor > v.capacity_minor]
        neg_wallets = [wid for wid, w in self.wallets.items() if int(w["balance_minor"]) < 0]
        locked_escrow = sum(max(0, e.amount_minor - e.released_minor - e.refunded_minor) for e in self.escrows.values() if e.status == "LOCKED")
        escrow_bal = int(self.wallets.get("wallet_escrow", {}).get("balance_minor", 0))
        seed_bal_ok = (self.seed_capital_minor <= 0) or (total_wallet_minor == int(self.seed_capital_minor))
        comm_deltas: dict[str, int] = {}
        for cid in self.commodity_specs:
            expected_m = (
                self.baseline_inventory_minor.get(cid, 0)
                + self.recipe_produced_minor.get(cid, 0)
                - self.recipe_consumed_minor.get(cid, 0)
                - self.upkeep_consumed_minor.get(cid, 0)
                - self.service_consumed_minor.get(cid, 0)
                - self.lost_cargo_minor.get(cid, 0)
            )
            inv_now = sum(s.quantity_minor for (_, c), s in self.inventory.items() if c == cid)
            ship_now = sum(
                l.quantity_minor for l in self.cargo_lots.values()
                if l.commodity_id == cid and l.status in ("HOLD", "RESERVED", "TRANSIT")
            )
            diff = (inv_now + ship_now) - expected_m
            if diff != 0:
                comm_deltas[cid] = diff
        comm_ok = (len(comm_deltas) == 0) and (self.phantom_replenishments == 0)
        return {
            "ok": (not neg_inv and not neg_wallets and locked_escrow == escrow_bal and seed_bal_ok and comm_ok),
            "total_wallet_minor": total_wallet_minor,
            "seed_capital_minor": int(self.seed_capital_minor),
            "escrow_balance_minor": escrow_bal,
            "locked_escrow_minor": locked_escrow,
            "settlement_count": len(self.money_ledger),
            "movement_count": len(self.commodity_ledger),
            "negative_inventory": neg_inv,
            "negative_wallets": neg_wallets,
            "commodity_conservation_ok": comm_ok,
            "commodity_discrepancies_minor": comm_deltas,
            "phantom_replenishments": int(self.phantom_replenishments),
        }

    # --- Serialization & SQLite Table Synchronization ---
    def sync_to_sqlite(self, conn: sqlite3.Connection, universe_id: str) -> None:
        """Persist authoritative commerce tables into SQLite STRICT tables inside active transaction."""
        uid = str(universe_id)
        for cid, spec in COMMODITY_SPECS.items():
            conn.execute(
                """
                INSERT INTO commodities(universe_id, commodity_id, name, unit, kg_per_minor_unit)
                VALUES(?,?,?,?,?)
                ON CONFLICT(universe_id, commodity_id) DO UPDATE SET name=excluded.name, unit=excluded.unit, kg_per_minor_unit=excluded.kg_per_minor_unit
                """,
                (uid, cid, spec.name, spec.unit, spec.kg_per_minor_unit),
            )
        # Ensure station entities exist in `entities` so inventory FK holds cleanly
        for sid, st in self.catalogue.stations.items():
            conn.execute(
                """
                INSERT INTO entities(universe_id, entity_id, kind, lifecycle, faction, created_ns, manifest_json)
                VALUES(?,?,?,?,?,?,?)
                ON CONFLICT(universe_id, entity_id) DO NOTHING
                """,
                (uid, sid, "STATION", "ACTIVE", st.faction or None, 0, json.dumps({"station_id": sid})),
            )
        for (eid, cid), slot in self.inventory.items():
            has_ent = conn.execute("SELECT 1 FROM entities WHERE universe_id=? AND entity_id=?", (uid, eid)).fetchone() is not None
            if not has_ent:
                continue
            conn.execute(
                """
                INSERT INTO inventory(universe_id, entity_id, commodity_id, quantity_minor, capacity_minor)
                VALUES(?,?,?,?,?)
                ON CONFLICT(universe_id, entity_id, commodity_id) DO UPDATE SET
                  quantity_minor=excluded.quantity_minor, capacity_minor=excluded.capacity_minor
                """,
                (uid, eid, cid, int(slot.quantity_minor), int(slot.capacity_minor)),
            )
        for res in self.reservations.values():
            has_inv = conn.execute("SELECT 1 FROM inventory WHERE universe_id=? AND entity_id=? AND commodity_id=?", (uid, res.entity_id, res.commodity_id)).fetchone() is not None
            if not has_inv:
                continue
            q_sql = int(res.quantity_minor) if int(res.quantity_minor) > 0 else 1
            conn.execute(
                """
                INSERT INTO reservations(universe_id, reservation_id, entity_id, commodity_id, direction, quantity_minor, expires_ns, status)
                VALUES(?,?,?,?,?,?,?,?)
                ON CONFLICT(universe_id, reservation_id) DO UPDATE SET quantity_minor=excluded.quantity_minor, status=excluded.status
                """,
                (uid, res.reservation_id, res.entity_id, res.commodity_id, res.direction, q_sql, int(res.expires_ns), res.status),
            )
        for wid, w in self.wallets.items():
            conn.execute(
                """
                INSERT INTO wallets(universe_id, wallet_id, owner_account_id, owner_entity_id, balance_minor)
                VALUES(?,?,?,?,?)
                ON CONFLICT(universe_id, wallet_id) DO UPDATE SET balance_minor=excluded.balance_minor
                """,
                (uid, wid, w.get("owner_account_id"), w.get("owner_entity_id"), int(w["balance_minor"])),
            )
        for m in self.money_ledger[-1024:]:
            conn.execute(
                """
                INSERT INTO money_ledger(universe_id, settlement_id, settlement_ref, event_seq, debit_wallet, credit_wallet, amount_minor, reason)
                VALUES(?,?,?,?,?,?,?,?)
                ON CONFLICT DO NOTHING
                """,
                (uid, m["settlement_id"], m["settlement_ref"], int(m["event_seq"]), m["debit_wallet"], m["credit_wallet"], int(m["amount_minor"]), m["reason"]),
            )
        for cm in self.commodity_ledger[-2048:]:
            conn.execute(
                """
                INSERT INTO commodity_ledger(universe_id, movement_id, event_seq, commodity_id, source_entity_id, dest_entity_id, quantity_minor, reason)
                VALUES(?,?,?,?,?,?,?,?)
                ON CONFLICT DO NOTHING
                """,
                (uid, cm["movement_id"], int(cm["event_seq"]), cm["commodity_id"], cm["source_entity_id"], cm["dest_entity_id"], int(cm["quantity_minor"]), cm["reason"]),
            )
        for ctr in self.contracts.values():
            conn.execute(
                """
                INSERT INTO contracts(universe_id, contract_id, source_station_id, dest_station_id, assigned_ship_id, status, deadline_ns, reward_minor, revision, objective_json)
                VALUES(?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(universe_id, contract_id) DO UPDATE SET
                  assigned_ship_id=excluded.assigned_ship_id, status=excluded.status, revision=excluded.revision, objective_json=excluded.objective_json
                """,
                (uid, ctr.contract_id, ctr.source_station_id, ctr.dest_station_id, ctr.assigned_ship_id, ctr.status, int(ctr.deadline_ns), int(ctr.reward_minor), int(ctr.revision), _canonical_json(ctr.to_dict())),
            )
        for lot in self.cargo_lots.values():
            conn.execute(
                """
                INSERT INTO cargo_lots(universe_id, lot_id, commodity_id, contract_id, owner_account_id, custodian_entity_id, quantity_minor, status, wreck_id, created_ns, updated_ns)
                VALUES(?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(universe_id, lot_id) DO UPDATE SET
                  custodian_entity_id=excluded.custodian_entity_id, quantity_minor=excluded.quantity_minor, status=excluded.status, wreck_id=excluded.wreck_id, updated_ns=excluded.updated_ns
                """,
                (uid, lot.lot_id, lot.commodity_id, lot.contract_id, lot.owner_account_id, lot.custodian_entity_id, int(lot.quantity_minor), lot.status, lot.wreck_id, int(lot.created_ns), int(lot.updated_ns)),
            )
        # Clear inactive/expired rows before updating berth reservations so partial unique index updates cleanly
        conn.execute("DELETE FROM berth_reservations WHERE universe_id=?", (uid,))
        for br in self.berth_reservations.values():
            conn.execute(
                """
                INSERT INTO berth_reservations(universe_id, berth_res_id, station_id, berth_id, ship_id, account_id, purpose, expires_ns, status, created_ns)
                VALUES(?,?,?,?,?,?,?,?,?,?)
                """,
                (uid, br.berth_res_id, br.station_id, br.berth_id, br.ship_id, br.account_id, br.purpose, int(br.expires_ns), br.status, int(br.created_ns)),
            )
        for job in self.transfer_jobs.values():
            conn.execute(
                """
                INSERT INTO transfer_jobs(
                  universe_id, transfer_id, ship_id, station_id, berth_id, direction, commodity_id,
                  service_kind, target_minor, moved_minor, unit_price_minor, rate_minor_s,
                  contract_id, lot_id, reservation_id, command_id, status, remainder_minor,
                  last_epoch_ns, movement_seq, settlement_ref
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(universe_id, transfer_id) DO UPDATE SET
                  moved_minor=excluded.moved_minor, status=excluded.status, remainder_minor=excluded.remainder_minor,
                  last_epoch_ns=excluded.last_epoch_ns, movement_seq=excluded.movement_seq
                """,
                (
                    uid, job.transfer_id, job.ship_id, job.station_id, job.berth_id, job.direction,
                    job.commodity_id, job.service_kind, int(job.target_minor), int(job.moved_minor),
                    int(job.unit_price_minor), float(job.rate_minor_s), job.contract_id, job.lot_id,
                    job.reservation_id, job.command_id, job.status, float(job.remainder_minor),
                    int(job.last_epoch_ns), int(job.movement_seq), job.settlement_ref,
                ),
            )
        for esc in self.escrows.values():
            conn.execute(
                """
                INSERT INTO escrow_holds(universe_id, contract_id, holder_wallet_id, issuer_wallet_id, amount_minor, released_minor, refunded_minor, status)
                VALUES(?,?,?,?,?,?,?,?)
                ON CONFLICT(universe_id, contract_id) DO UPDATE SET
                  released_minor=excluded.released_minor, refunded_minor=excluded.refunded_minor, status=excluded.status
                """,
                (uid, esc.contract_id, esc.holder_wallet_id, esc.issuer_wallet_id, int(esc.amount_minor), int(esc.released_minor), int(esc.refunded_minor), esc.status),
            )
        self._dirty_sql = False

    def export_state(self) -> dict[str, Any]:
        return {
            "universe_id": self.universe_id,
            "event_seq": int(self._event_seq),
            "inventory": [
                {"entity_id": s.entity_id, "commodity_id": s.commodity_id, "quantity_minor": int(s.quantity_minor), "capacity_minor": int(s.capacity_minor)}
                for _, s in sorted(self.inventory.items())
            ],
            "reservations": [
                {
                    "reservation_id": r.reservation_id, "entity_id": r.entity_id, "commodity_id": r.commodity_id,
                    "direction": r.direction, "quantity_minor": int(r.quantity_minor), "expires_ns": int(r.expires_ns),
                    "status": r.status, "contract_id": r.contract_id,
                }
                for _, r in sorted(self.reservations.items())
            ],
            "cargo_lots": [
                {
                    "lot_id": l.lot_id, "commodity_id": l.commodity_id, "quantity_minor": int(l.quantity_minor),
                    "custodian_entity_id": l.custodian_entity_id, "owner_account_id": l.owner_account_id,
                    "contract_id": l.contract_id, "status": l.status, "wreck_id": l.wreck_id,
                    "created_ns": int(l.created_ns), "updated_ns": int(l.updated_ns),
                }
                for _, l in sorted(self.cargo_lots.items())
            ],
            "berth_reservations": [
                {
                    "berth_res_id": b.berth_res_id, "station_id": b.station_id, "berth_id": b.berth_id,
                    "ship_id": b.ship_id, "account_id": b.account_id, "purpose": b.purpose,
                    "expires_ns": int(b.expires_ns), "status": b.status, "created_ns": int(b.created_ns),
                }
                for _, b in sorted(self.berth_reservations.items())
            ],
            "transfer_jobs": [
                {
                    "transfer_id": j.transfer_id, "ship_id": j.ship_id, "station_id": j.station_id,
                    "berth_id": j.berth_id, "direction": j.direction, "commodity_id": j.commodity_id,
                    "service_kind": j.service_kind, "target_minor": int(j.target_minor), "moved_minor": int(j.moved_minor),
                    "unit_price_minor": int(j.unit_price_minor), "rate_minor_s": float(j.rate_minor_s),
                    "contract_id": j.contract_id, "lot_id": j.lot_id, "reservation_id": j.reservation_id,
                    "command_id": j.command_id, "principal_id": j.principal_id, "status": j.status,
                    "remainder_minor": float(j.remainder_minor), "last_epoch_ns": int(j.last_epoch_ns),
                    "movement_seq": int(j.movement_seq), "paid_minor": int(j.paid_minor), "settlement_ref": j.settlement_ref,
                }
                for _, j in sorted(self.transfer_jobs.items())
            ],
            "contracts": [
                {
                    "contract_id": c.contract_id, "title": c.title, "source_station_id": c.source_station_id,
                    "dest_station_id": c.dest_station_id, "commodity_id": c.commodity_id,
                    "quantity_minor": int(c.quantity_minor), "reward_minor": int(c.reward_minor),
                    "deadline_ns": int(c.deadline_ns), "partial_policy": c.partial_policy,
                    "issuer_wallet_id": c.issuer_wallet_id, "assigned_ship_id": c.assigned_ship_id,
                    "assigned_account_id": c.assigned_account_id, "source_res_id": c.source_res_id,
                    "dest_res_id": c.dest_res_id, "lot_id": c.lot_id,
                    "loaded_minor": int(c.loaded_minor), "delivered_minor": int(c.delivered_minor),
                    "status": c.status, "revision": int(c.revision),
                    "mission_kind": c.mission_kind, "source": c.source,
                }
                for _, c in sorted(self.contracts.items())
            ],
            "escrows": [
                {
                    "contract_id": e.contract_id, "holder_wallet_id": e.holder_wallet_id,
                    "issuer_wallet_id": e.issuer_wallet_id, "amount_minor": int(e.amount_minor),
                    "released_minor": int(e.released_minor), "refunded_minor": int(e.refunded_minor), "status": e.status,
                }
                for _, e in sorted(self.escrows.items())
            ],
            "wallets": {k: dict(v) for k, v in sorted(self.wallets.items())},
            "seed_capital_minor": int(self.seed_capital_minor),
            "baseline_inventory_minor": dict(self.baseline_inventory_minor),
            "recipe_produced_minor": dict(self.recipe_produced_minor),
            "recipe_consumed_minor": dict(self.recipe_consumed_minor),
            "upkeep_consumed_minor": dict(self.upkeep_consumed_minor),
            "service_consumed_minor": dict(self.service_consumed_minor),
            "lost_cargo_minor": dict(self.lost_cargo_minor),
            "phantom_replenishments": int(self.phantom_replenishments),
            "money_ledger": list(self.money_ledger[-256:]),
            "settled_refs": sorted(self.settled_refs),
            "commodity_ledger": list(self.commodity_ledger[-256:]),
            "commands": {f"{k[0]}::{k[1]}": [v[0], v[1]] for k, v in sorted(self.command_cache.items())},
        }

    def restore_state(self, saved: dict[str, Any]) -> None:
        self._event_seq = int(saved.get("event_seq", 0))
        self.inventory = {
            (str(s["entity_id"]), str(s["commodity_id"])): InventorySlot(
                str(s["entity_id"]), str(s["commodity_id"]), int(s["quantity_minor"]), int(s["capacity_minor"])
            )
            for s in saved.get("inventory", ())
        }
        self.reservations = {
            str(r["reservation_id"]): ReservationRecord(
                reservation_id=str(r["reservation_id"]), entity_id=str(r["entity_id"]),
                commodity_id=str(r["commodity_id"]), direction=str(r["direction"]),
                quantity_minor=int(r["quantity_minor"]), expires_ns=int(r["expires_ns"]),
                status=str(r["status"]), contract_id=r.get("contract_id"),
            )
            for r in saved.get("reservations", ())
        }
        self.cargo_lots = {
            str(l["lot_id"]): CargoLot(
                lot_id=str(l["lot_id"]), commodity_id=str(l["commodity_id"]),
                quantity_minor=int(l["quantity_minor"]), custodian_entity_id=str(l["custodian_entity_id"]),
                owner_account_id=str(l["owner_account_id"]), contract_id=l.get("contract_id"),
                status=str(l["status"]), wreck_id=l.get("wreck_id"),
                created_ns=int(l.get("created_ns", 0)), updated_ns=int(l.get("updated_ns", 0)),
            )
            for l in saved.get("cargo_lots", ())
        }
        self.berth_reservations = {
            str(b["berth_res_id"]): BerthReservation(
                berth_res_id=str(b["berth_res_id"]), station_id=str(b["station_id"]),
                berth_id=str(b["berth_id"]), ship_id=str(b["ship_id"]),
                account_id=str(b["account_id"]), purpose=str(b.get("purpose", "FREIGHT")),
                expires_ns=int(b["expires_ns"]), status=str(b["status"]),
                created_ns=int(b.get("created_ns", 0)),
            )
            for b in saved.get("berth_reservations", ())
        }
        self.transfer_jobs = {
            str(j["transfer_id"]): TransferJob(
                transfer_id=str(j["transfer_id"]), ship_id=str(j["ship_id"]),
                station_id=str(j["station_id"]), berth_id=str(j["berth_id"]),
                direction=str(j["direction"]), commodity_id=j.get("commodity_id"),
                service_kind=j.get("service_kind"), target_minor=int(j["target_minor"]),
                moved_minor=int(j.get("moved_minor", 0)), unit_price_minor=int(j.get("unit_price_minor", 0)),
                rate_minor_s=float(j.get("rate_minor_s", 25_000.0)), contract_id=j.get("contract_id"),
                lot_id=j.get("lot_id"), reservation_id=j.get("reservation_id"),
                command_id=j.get("command_id"), principal_id=str(j.get("principal_id", "")),
                status=str(j.get("status", "ACTIVE")), remainder_minor=float(j.get("remainder_minor", 0.0)),
                last_epoch_ns=int(j.get("last_epoch_ns", 0)), movement_seq=int(j.get("movement_seq", 0)),
                paid_minor=int(j.get("paid_minor", 0)), settlement_ref=j.get("settlement_ref"),
            )
            for j in saved.get("transfer_jobs", ())
        }
        self.contracts = {
            str(c["contract_id"]): FreightContract(
                contract_id=str(c["contract_id"]), title=str(c["title"]),
                source_station_id=str(c["source_station_id"]), dest_station_id=str(c["dest_station_id"]),
                commodity_id=str(c["commodity_id"]), quantity_minor=int(c["quantity_minor"]),
                reward_minor=int(c["reward_minor"]), deadline_ns=int(c["deadline_ns"]),
                partial_policy=str(c.get("partial_policy", "ALL_OR_NOTHING")),
                issuer_wallet_id=str(c.get("issuer_wallet_id", "")),
                assigned_ship_id=c.get("assigned_ship_id"), assigned_account_id=c.get("assigned_account_id"),
                source_res_id=c.get("source_res_id"), dest_res_id=c.get("dest_res_id"),
                lot_id=c.get("lot_id"), loaded_minor=int(c.get("loaded_minor", 0)),
                delivered_minor=int(c.get("delivered_minor", 0)), status=str(c.get("status", "OFFERED")),
                revision=int(c.get("revision", 1)),
                mission_kind=str(c.get("mission_kind", "CARGO")),
                source=str(c.get("source", "SEED")),
            )
            for c in saved.get("contracts", ())
        }
        self.escrows = {
            str(e["contract_id"]): EscrowHold(
                contract_id=str(e["contract_id"]), holder_wallet_id=str(e["holder_wallet_id"]),
                issuer_wallet_id=str(e["issuer_wallet_id"]), amount_minor=int(e["amount_minor"]),
                released_minor=int(e.get("released_minor", 0)), refunded_minor=int(e.get("refunded_minor", 0)),
                status=str(e.get("status", "LOCKED")),
            )
            for e in saved.get("escrows", ())
        }
        self.wallets = {str(k): dict(v) for k, v in (saved.get("wallets") or {}).items()}
        self.seed_capital_minor = int(saved.get("seed_capital_minor", sum(int(w["balance_minor"]) for w in self.wallets.values())))
        if isinstance(saved.get("baseline_inventory_minor"), dict):
            self.baseline_inventory_minor = {k: int(v) for k, v in saved["baseline_inventory_minor"].items()}
            self.recipe_produced_minor = {k: int(v) for k, v in (saved.get("recipe_produced_minor") or {}).items()}
            self.recipe_consumed_minor = {k: int(v) for k, v in (saved.get("recipe_consumed_minor") or {}).items()}
            self.upkeep_consumed_minor = {k: int(v) for k, v in (saved.get("upkeep_consumed_minor") or {}).items()}
            self.service_consumed_minor = {k: int(v) for k, v in (saved.get("service_consumed_minor") or {}).items()}
            self.lost_cargo_minor = {k: int(v) for k, v in (saved.get("lost_cargo_minor") or {}).items()}
            self.phantom_replenishments = int(saved.get("phantom_replenishments", 0))
        else:
            self.baseline_inventory_minor = {
                cid: sum(s.quantity_minor for (_, c), s in self.inventory.items() if c == cid)
                for cid in COMMODITY_SPECS
            }
            self.recipe_produced_minor = {cid: 0 for cid in COMMODITY_SPECS}
            self.recipe_consumed_minor = {cid: 0 for cid in COMMODITY_SPECS}
            self.upkeep_consumed_minor = {cid: 0 for cid in COMMODITY_SPECS}
            self.service_consumed_minor = {cid: 0 for cid in COMMODITY_SPECS}
            self.lost_cargo_minor = {cid: 0 for cid in COMMODITY_SPECS}
            self.phantom_replenishments = 0
        self.money_ledger = [dict(m) for m in saved.get("money_ledger", ())]
        self.settled_refs = {str(x) for x in saved.get("settled_refs", ())}
        self.commodity_ledger = [dict(cm) for cm in saved.get("commodity_ledger", ())]
        self.command_cache = {}
        for k, pair in (saved.get("commands") or {}).items():
            if "::" in k and isinstance(pair, list) and len(pair) == 2:
                pid, cid = k.split("::", 1)
                self.command_cache[(pid, cid)] = (str(pair[0]), dict(pair[1]))
        self._live_ready = False
        self._next_expire_due_ns = 0
        self._ensure_live_indexes()
        self._dirty_sql = True
        for sid in list(self.scheduler.nodes.keys()):
            self.recompute_ship_cargo_mass(sid)

    def restore_legacy_stocks(self, legacy: dict[str, dict[str, float]]) -> None:
        """Overlay legacy float station stocks onto inventory integer minor units."""
        for sid, vals in legacy.items():
            if not isinstance(vals, dict):
                continue
            for cid, qty in vals.items():
                if cid not in COMMODITY_SPECS:
                    continue
                spec = COMMODITY_SPECS[cid]
                qty_m = max(0, int(round(float(qty) * MINOR_PER_UNIT)))
                cap_m = max(spec.default_station_cap_minor, qty_m * 2)
                slot = self.inventory.get((str(sid), cid))
                if slot is None:
                    self.inventory[(str(sid), cid)] = InventorySlot(str(sid), cid, qty_m, cap_m)
                    self.baseline_inventory_minor[cid] = self.baseline_inventory_minor.get(cid, 0) + qty_m
                else:
                    self.baseline_inventory_minor[cid] = self.baseline_inventory_minor.get(cid, 0) + (qty_m - slot.quantity_minor)
                    slot.quantity_minor = qty_m
                    slot.capacity_minor = max(slot.capacity_minor, qty_m)
        self._dirty_sql = True

    def merge_catalogue_stations(self, target_cat: CelestialCatalogue, *, epoch_ns: int = 0) -> None:
        """Seed inventory, wallets & contracts for newly added stations during catalogue migration."""
        from .supply_network import default_station_stocks_for_catalogue

        self.catalogue = target_cat
        merged_defaults = default_station_stocks_for_catalogue(target_cat)
        for sid, st in sorted(target_cat.stations.items()):
            self.ensure_wallet(f"wallet_station_{sid}", owner_entity_id=sid, initial_minor=50_000_000)
            st_stock = dict(merged_defaults.get(sid, {}))
            if st.initial_stocks:
                for k, v in st.initial_stocks.items():
                    st_stock.setdefault(k, float(v))
            for cid, spec in self.commodity_specs.items():
                if (sid, cid) not in self.inventory:
                    qty_u = float(st_stock.get(cid, 0.0))
                    if qty_u <= 0.0 and cid in ("water_ice_kg", "rations_kg") and st.public_visible:
                        qty_u = 600.0
                    qty_m = max(0, int(round(qty_u * MINOR_PER_UNIT)))
                    self.inventory[(sid, cid)] = InventorySlot(sid, cid, qty_m, max(spec.default_station_cap_minor, qty_m * 2))
                    self.baseline_inventory_minor[cid] = self.baseline_inventory_minor.get(cid, 0) + qty_m
        self.ensure_default_contracts(epoch_ns=epoch_ns)
        self._dirty_sql = True
