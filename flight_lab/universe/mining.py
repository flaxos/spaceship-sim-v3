"""Authoritative Persistent Universe Belt Asteroid & Orbital Ice Prospecting & Mining (PU-33, ADR-121).

Implements zero-tick Keplerian belt asteroid deposits, active LIDAR/spectrometer prospecting with
per-ship/per-account survey fog-of-war, finite-mass thermal laser extraction tied to real ship
capacitor energy, thermal load, and wet cargo mass, and exact zero-sum commodity conservation.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any, Callable

from ..motion import ZERO, add, clamp, dot, norm, scale, sub
from .ephemeris import (
    CERES_HIGH_DEPOT_RADIUS_M,
    CERES_LOW_DEPOT_RADIUS_M,
    CelestialCatalogue,
    OrbitalElements,
)
from .scheduler import HybridPropagationScheduler
from .trade import COMMODITY_SPECS, MINOR_PER_UNIT, station_faction_id

PROSPECT_MAX_RANGE_M = 5_000.0
PROSPECT_CAP_COST_MJ = 0.6
EXTRACT_MAX_RANGE_M = 250.0
EXTRACT_MAX_REL_SPEED_MPS = 3.0
EXTRACT_CAP_MJ_PER_KG = 0.04
EXTRACT_MIN_CAP_COST_MJ = 0.5
EXTRACT_HEAT_K_PER_KG = 0.65
EXTRACT_BASE_MAX_PULSE_KG = 120.0
EXTRACT_INDUSTRIAL_MAX_PULSE_KG = 180.0
NEARBY_DEPOSIT_RANGE_M = 100_000.0
MAX_BRIDGE_NEARBY_DEPOSITS = 6
SURVEY_DISCOVERY_STANDING_PTS = 1


def _segment_occluded_by_sphere(
    a: tuple[float, float, float],
    b: tuple[float, float, float],
    center: tuple[float, float, float],
    radius_m: float,
) -> bool:
    ab = sub(b, a)
    ab2 = dot(ab, ab)
    if ab2 <= 1e-6 or radius_m <= 0.0:
        return False
    t_param = dot(sub(center, a), ab) / ab2
    if t_param <= 0.02 or t_param >= 0.98:
        return False
    closest = add(a, scale(ab, t_param))
    return norm(sub(closest, center)) < radius_m


@dataclass
class BeltDeposit:
    """Finite-mass orbital belt asteroid or cryo-fragment propagated on demand via binary64 Keplerian elements."""

    deposit_id: str
    name: str
    parent_body_id: str
    elements: OrbitalElements
    commodity_id: str
    composition_grade: str
    initial_minor: int
    remaining_minor: int
    radius_m: float = 22.0
    model_key: str = "asteroid_01"
    surveyed_by_accounts: list[str] = field(default_factory=list)
    surveyed_by_ships: list[str] = field(default_factory=list)
    first_surveyed_by: str | None = None
    extracted_total_minor: int = 0

    def is_surveyed(self, account_id: str | None = None, ship_id: str | None = None) -> bool:
        if account_id and str(account_id) in self.surveyed_by_accounts:
            return True
        if ship_id and str(ship_id) in self.surveyed_by_ships:
            return True
        return False

    def position_and_velocity(
        self,
        epoch_ns: int,
        catalogue: CelestialCatalogue,
    ) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
        body = catalogue.bodies.get(self.parent_body_id)
        if body is None:
            return ZERO, ZERO
        return self.elements.rv_at(int(epoch_ns), float(body.gm_m3_s2))

    def to_dict(self) -> dict[str, Any]:
        return {
            "deposit_id": str(self.deposit_id),
            "name": str(self.name),
            "parent_body_id": str(self.parent_body_id),
            "elements": self.elements.to_dict(),
            "commodity_id": str(self.commodity_id),
            "composition_grade": str(self.composition_grade),
            "initial_minor": int(self.initial_minor),
            "remaining_minor": int(self.remaining_minor),
            "radius_m": float(self.radius_m),
            "model_key": str(self.model_key),
            "surveyed_by_accounts": list(self.surveyed_by_accounts),
            "surveyed_by_ships": list(self.surveyed_by_ships),
            "first_surveyed_by": str(self.first_surveyed_by) if self.first_surveyed_by else None,
            "extracted_total_minor": int(self.extracted_total_minor),
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "BeltDeposit":
        el = raw.get("elements") or {}
        oe = OrbitalElements(
            a_m=float(el.get("a_m", CERES_LOW_DEPOT_RADIUS_M)),
            e=float(el.get("e", 0.0)),
            i_rad=float(el.get("i_rad", 0.0)),
            raan_rad=float(el.get("raan_rad", 0.0)),
            argp_rad=float(el.get("argp_rad", 0.0)),
            m0_rad=float(el.get("m0_rad", 0.0)),
            epoch_ns=int(el.get("epoch_ns", 0)),
        )
        init_m = max(0, int(raw.get("initial_minor", 0)))
        rem_m = max(0, min(init_m, int(raw.get("remaining_minor", init_m))))
        ext_m = max(0, int(raw.get("extracted_total_minor", init_m - rem_m)))
        return cls(
            deposit_id=str(raw["deposit_id"]),
            name=str(raw.get("name", raw["deposit_id"])),
            parent_body_id=str(raw.get("parent_body_id", "ceres")),
            elements=oe,
            commodity_id=str(raw.get("commodity_id", "water_ice_kg")),
            composition_grade=str(raw.get("composition_grade", "STANDARD")),
            initial_minor=init_m,
            remaining_minor=rem_m,
            radius_m=float(raw.get("radius_m", 22.0)),
            model_key=str(raw.get("model_key", "asteroid_01")),
            surveyed_by_accounts=[str(x) for x in (raw.get("surveyed_by_accounts") or [])],
            surveyed_by_ships=[str(x) for x in (raw.get("surveyed_by_ships") or [])],
            first_surveyed_by=str(raw["first_surveyed_by"]) if raw.get("first_surveyed_by") else None,
            extracted_total_minor=ext_m,
        )


def default_belt_deposits_for_catalogue(catalogue: CelestialCatalogue) -> list[BeltDeposit]:
    """Build deterministic finite-mass orbital belt deposits anchored to catalogue bodies."""
    deposits: list[BeltDeposit] = []
    if "ceres" in catalogue.bodies:
        hi_st = catalogue.stations.get("ceres_high_depot")
        hi_m0 = float(hi_st.elements.m0_rad) if hi_st is not None else math.radians(38.9426)
        deposits.extend([
            BeltDeposit(
                deposit_id="belt_ceres_ice_01",
                name="Occator Cryo-Fragment C-01",
                parent_body_id="ceres",
                elements=OrbitalElements(
                    a_m=CERES_LOW_DEPOT_RADIUS_M,
                    e=0.0,
                    i_rad=0.0,
                    raan_rad=0.0,
                    argp_rad=0.0,
                    m0_rad=math.radians(0.18),
                ),
                commodity_id="water_ice_kg",
                composition_grade="RICH",
                initial_minor=600 * MINOR_PER_UNIT,
                remaining_minor=600 * MINOR_PER_UNIT,
                radius_m=22.0,
                model_key="asteroid_01",
            ),
            BeltDeposit(
                deposit_id="belt_ceres_ore_02",
                name="Haulani Metallic Monolith C-02",
                parent_body_id="ceres",
                elements=OrbitalElements(
                    a_m=CERES_LOW_DEPOT_RADIUS_M + 4_500.0,
                    e=0.002,
                    i_rad=math.radians(0.25),
                    raan_rad=0.0,
                    argp_rad=0.0,
                    m0_rad=math.radians(0.65),
                ),
                commodity_id="refined_ore_kg",
                composition_grade="RICH",
                initial_minor=900 * MINOR_PER_UNIT,
                remaining_minor=900 * MINOR_PER_UNIT,
                radius_m=28.0,
                model_key="asteroid_03",
            ),
            BeltDeposit(
                deposit_id="belt_ceres_vol_03",
                name="Ahuna Carbonaceous Shard C-03",
                parent_body_id="ceres",
                elements=OrbitalElements(
                    a_m=CERES_HIGH_DEPOT_RADIUS_M,
                    e=0.001,
                    i_rad=math.radians(0.15),
                    raan_rad=0.0,
                    argp_rad=0.0,
                    m0_rad=hi_m0 + math.radians(0.22),
                ),
                commodity_id="volatiles_kg",
                composition_grade="STANDARD",
                initial_minor=500 * MINOR_PER_UNIT,
                remaining_minor=500 * MINOR_PER_UNIT,
                radius_m=20.0,
                model_key="asteroid_05",
            ),
        ])
    if "vesta" in catalogue.bodies:
        v_r = float(catalogue.bodies["vesta"].radius_m)
        deposits.append(
            BeltDeposit(
                deposit_id="belt_vesta_ore_01",
                name="Rheasilvia Nickel-Iron Core V-01",
                parent_body_id="vesta",
                elements=OrbitalElements(
                    a_m=max(420_000.0, v_r * 1.65),
                    e=0.002,
                    i_rad=math.radians(0.3),
                    raan_rad=0.0,
                    argp_rad=0.0,
                    m0_rad=math.radians(2.0),
                ),
                commodity_id="refined_ore_kg",
                composition_grade="RICH",
                initial_minor=1_200 * MINOR_PER_UNIT,
                remaining_minor=1_200 * MINOR_PER_UNIT,
                radius_m=32.0,
                model_key="asteroid_04",
            )
        )
    if "pallas" in catalogue.bodies:
        p_r = float(catalogue.bodies["pallas"].radius_m)
        deposits.append(
            BeltDeposit(
                deposit_id="belt_pallas_ore_01",
                name="Pallas Metallic Vein P-01",
                parent_body_id="pallas",
                elements=OrbitalElements(
                    a_m=max(430_000.0, p_r * 1.70),
                    e=0.002,
                    i_rad=math.radians(0.35),
                    raan_rad=0.0,
                    argp_rad=0.0,
                    m0_rad=math.radians(1.2),
                ),
                commodity_id="refined_ore_kg",
                composition_grade="RICH",
                initial_minor=1_500 * MINOR_PER_UNIT,
                remaining_minor=1_500 * MINOR_PER_UNIT,
                radius_m=34.0,
                model_key="asteroid_03",
            )
        )
    if "hygiea" in catalogue.bodies:
        h_r = float(catalogue.bodies["hygiea"].radius_m)
        deposits.extend([
            BeltDeposit(
                deposit_id="belt_hygiea_ore_01",
                name="Hygiea Outer-Belt Alloy Fragment H-01",
                parent_body_id="hygiea",
                elements=OrbitalElements(
                    a_m=max(360_000.0, h_r * 1.75),
                    e=0.002,
                    i_rad=math.radians(0.25),
                    raan_rad=0.0,
                    argp_rad=0.0,
                    m0_rad=math.radians(0.9),
                ),
                commodity_id="refined_ore_kg",
                composition_grade="RICH",
                initial_minor=1_100 * MINOR_PER_UNIT,
                remaining_minor=1_100 * MINOR_PER_UNIT,
                radius_m=29.0,
                model_key="asteroid_04",
            ),
            BeltDeposit(
                deposit_id="belt_hygiea_vol_01",
                name="Hygiea Carbonaceous Ice Clast H-02",
                parent_body_id="hygiea",
                elements=OrbitalElements(
                    a_m=max(380_000.0, h_r * 1.85),
                    e=0.001,
                    i_rad=math.radians(0.20),
                    raan_rad=0.0,
                    argp_rad=0.0,
                    m0_rad=math.radians(2.1),
                ),
                commodity_id="volatiles_kg",
                composition_grade="STANDARD",
                initial_minor=700 * MINOR_PER_UNIT,
                remaining_minor=700 * MINOR_PER_UNIT,
                radius_m=23.0,
                model_key="asteroid_05",
            ),
        ])
    if "mars" in catalogue.bodies:
        m_r = float(catalogue.bodies["mars"].radius_m)
        deposits.append(
            BeltDeposit(
                deposit_id="belt_mars_vol_01",
                name="Phobos-Trojan Carbonaceous Clast M-01",
                parent_body_id="mars",
                elements=OrbitalElements(
                    a_m=max(9_420_000.0, m_r * 2.75),
                    e=0.003,
                    i_rad=math.radians(0.4),
                    raan_rad=0.0,
                    argp_rad=0.0,
                    m0_rad=math.radians(1.0),
                ),
                commodity_id="volatiles_kg",
                composition_grade="STANDARD",
                initial_minor=750 * MINOR_PER_UNIT,
                remaining_minor=750 * MINOR_PER_UNIT,
                radius_m=24.0,
                model_key="asteroid_06",
            )
        )
    if "enceladus" in catalogue.bodies:
        e_r = float(catalogue.bodies["enceladus"].radius_m)
        deposits.append(
            BeltDeposit(
                deposit_id="belt_saturn_he3_01",
                name="Enceladus Plume Ice & He3 Clast S-01",
                parent_body_id="enceladus",
                elements=OrbitalElements(
                    a_m=max(420_000.0, e_r * 1.65),
                    e=0.001,
                    i_rad=math.radians(0.2),
                    raan_rad=0.0,
                    argp_rad=0.0,
                    m0_rad=math.radians(1.5),
                ),
                commodity_id="he3_kg",
                composition_grade="RICH",
                initial_minor=320 * MINOR_PER_UNIT,
                remaining_minor=320 * MINOR_PER_UNIT,
                radius_m=19.0,
                model_key="asteroid_07",
            )
        )
    if "europa" in catalogue.bodies:
        eu_r = float(catalogue.bodies["europa"].radius_m)
        deposits.append(
            BeltDeposit(
                deposit_id="belt_europa_ice_01",
                name="Conamara Cryo-Cluster J-01",
                parent_body_id="europa",
                elements=OrbitalElements(
                    a_m=max(2_350_000.0, eu_r * 1.50),
                    e=0.001,
                    i_rad=math.radians(0.2),
                    raan_rad=0.0,
                    argp_rad=0.0,
                    m0_rad=math.radians(0.8),
                ),
                commodity_id="water_ice_kg",
                composition_grade="RICH",
                initial_minor=1_100 * MINOR_PER_UNIT,
                remaining_minor=1_100 * MINOR_PER_UNIT,
                radius_m=26.0,
                model_key="asteroid_02",
            )
        )
    if not deposits and catalogue.stations:
        first_sid = sorted(catalogue.stations.keys())[0]
        st0 = catalogue.stations[first_sid]
        a0 = float(st0.elements.a_m)
        m0 = float(st0.elements.m0_rad)
        deposits.extend([
            BeltDeposit(
                deposit_id="belt_custom_ice_01",
                name="Orbital Cryo-Fragment B-01",
                parent_body_id=st0.parent_body_id,
                elements=OrbitalElements(a_m=a0, e=0.0, m0_rad=m0 + math.radians(0.18)),
                commodity_id="water_ice_kg",
                composition_grade="RICH",
                initial_minor=600 * MINOR_PER_UNIT,
                remaining_minor=600 * MINOR_PER_UNIT,
                radius_m=22.0,
                model_key="asteroid_01",
            ),
            BeltDeposit(
                deposit_id="belt_custom_ore_02",
                name="Orbital Metallic Shard B-02",
                parent_body_id=st0.parent_body_id,
                elements=OrbitalElements(a_m=a0 + 4_500.0, e=0.002, m0_rad=m0 + math.radians(0.65)),
                commodity_id="refined_ore_kg",
                composition_grade="STANDARD",
                initial_minor=800 * MINOR_PER_UNIT,
                remaining_minor=800 * MINOR_PER_UNIT,
                radius_m=26.0,
                model_key="asteroid_03",
            ),
        ])
    return deposits


class BeltMiningEngine:
    """Authoritative belt asteroid prospecting & thermal laser extraction subsystem (PU-33)."""

    def __init__(
        self,
        catalogue: CelestialCatalogue,
        scheduler: HybridPropagationScheduler,
        *,
        universe_id: str = "ceres_persistent_01",
        on_mining_mutated: Callable[[str], None] | None = None,
    ) -> None:
        self.catalogue = catalogue
        self.scheduler = scheduler
        self.universe_id = str(universe_id)
        self.on_mining_mutated = on_mining_mutated
        self.deposits: dict[str, BeltDeposit] = {}
        self.revision: int = 1
        self._seed_defaults()

    def _seed_defaults(self) -> None:
        for dep in default_belt_deposits_for_catalogue(self.catalogue):
            if dep.deposit_id not in self.deposits:
                self.deposits[dep.deposit_id] = dep

    def merge_catalogue_deposits(self, catalogue: CelestialCatalogue) -> None:
        """Preserve existing deposit depletion & survey records while adding any newly introduced body deposits."""
        self.catalogue = catalogue
        self._seed_defaults()

    def get_deposit(self, deposit_id: str) -> BeltDeposit | None:
        return self.deposits.get(str(deposit_id or "").strip())

    def get_deposit_state_bci(
        self,
        deposit_id: str,
        now_ns: int,
    ) -> tuple[BeltDeposit, tuple[float, float, float], tuple[float, float, float]] | None:
        dep = self.get_deposit(deposit_id)
        if dep is None or dep.parent_body_id not in self.catalogue.bodies:
            return None
        pos, vel = dep.position_and_velocity(int(now_ns), self.catalogue)
        return dep, pos, vel

    def _nearest_station_id_on_body(self, body_id: str) -> str:
        for sid in sorted(self.catalogue.stations.keys()):
            st = self.catalogue.stations[sid]
            if st.public_visible and st.parent_body_id == body_id:
                return sid
        return "ceres_low_depot"

    def _hull_id_for_ship(self, rec: Any) -> str:
        if rec is None:
            return "lab_courier"
        man = getattr(rec, "manifest", None)
        man_hid = str(man.get("hull_id") or "") if isinstance(man, dict) else ""
        sys_o = getattr(getattr(rec, "actor", None), "systems", None)
        sys_hid = str(getattr(sys_o, "hull_id", "") or "") if sys_o is not None else ""
        if man_hid and (man_hid != "lab_courier" or not sys_hid):
            return man_hid
        if sys_hid:
            return sys_hid
        if getattr(rec, "hull_id", None):
            return str(rec.hull_id)
        return "lab_courier"

    def _fitted_hull_for_ship(self, rec: Any) -> dict[str, Any]:
        from ..hulls.loadouts import apply_loadout_to_hull
        from ..hulls.schema import load_hull

        hull_id = self._hull_id_for_ship(rec)
        sys_o = getattr(getattr(rec, "actor", None), "systems", None)
        loadout_id = str(getattr(sys_o, "loadout_id", "standard")) if sys_o is not None else "standard"
        try:
            return apply_loadout_to_hull(load_hull(hull_id), loadout_id)
        except Exception:
            return {}

    def _max_pulse_kg_for_ship(self, rec: Any) -> tuple[float, bool]:
        from ..hulls.schema import hull_mining_yield_multiplier

        hull_id = self._hull_id_for_ship(rec)
        sys_o = getattr(getattr(rec, "actor", None), "systems", None)
        loadout_id = str(getattr(sys_o, "loadout_id", "standard")) if sys_o is not None else "standard"
        fitted = self._fitted_hull_for_ship(rec)
        mult = hull_mining_yield_multiplier(fitted) if fitted else 1.0
        if loadout_id == "cargo_pod" and mult < 1.5:
            mult = 1.5
        if hull_id == "heavy_tug" and mult < 1.5:
            mult = 1.5
        max_kg = round(EXTRACT_BASE_MAX_PULSE_KG * mult, 1)
        bonus = mult > 1.05
        return max_kg, bonus

    def _prospect_max_range_m_for_ship(self, rec: Any) -> float:
        from ..hulls.schema import hull_sensor_range_multiplier

        fitted = self._fitted_hull_for_ship(rec)
        mult = hull_sensor_range_multiplier(fitted) if fitted else 1.0
        return round(PROSPECT_MAX_RANGE_M * mult, 1)

    def _format_deposit_view(
        self,
        dep: BeltDeposit,
        *,
        ship_id: str,
        account_id: str,
        ship_pos: tuple[float, float, float],
        ship_vel: tuple[float, float, float],
        now_ns: int,
        occluded: bool,
        prospect_max_range_m: float = PROSPECT_MAX_RANGE_M,
    ) -> dict[str, Any]:
        pos, vel = dep.position_and_velocity(int(now_ns), self.catalogue)
        rel_p = sub(pos, ship_pos)
        rel_v = sub(vel, ship_vel)
        dist_m = norm(rel_p)
        rel_spd = norm(rel_v)
        surveyed = dep.is_surveyed(account_id=account_id, ship_id=ship_id)
        spec = COMMODITY_SPECS.get(dep.commodity_id)
        kg_per = float(spec.kg_per_minor_unit) if spec is not None else 0.001
        rem_kg = round(dep.remaining_minor * kg_per, 2)
        init_kg = round(dep.initial_minor * kg_per, 2)
        depleted = dep.remaining_minor <= 0
        prospect_ready = bool((not occluded) and dist_m <= prospect_max_range_m)
        extract_ready = bool(
            surveyed
            and (not depleted)
            and (not occluded)
            and dist_m <= EXTRACT_MAX_RANGE_M
            and rel_spd <= EXTRACT_MAX_REL_SPEED_MPS
        )
        return {
            "deposit_id": dep.deposit_id,
            "name": dep.name,
            "parent_body_id": dep.parent_body_id,
            "model_key": dep.model_key,
            "radius_m": round(float(dep.radius_m), 1),
            "range_m": round(dist_m, 2),
            "rel_speed_mps": round(rel_spd, 3),
            "rel_position_m": [round(rel_p[0], 2), round(rel_p[1], 2), round(rel_p[2], 2)],
            "rel_velocity_mps": [round(rel_v[0], 3), round(rel_v[1], 3), round(rel_v[2], 3)],
            "occluded": bool(occluded),
            "surveyed": bool(surveyed),
            "depleted": bool(depleted),
            "commodity_id": dep.commodity_id if surveyed else "UNKNOWN",
            "commodity_name": (spec.name if spec is not None else dep.commodity_id) if surveyed else "Unsurveyed Asteroid",
            "composition_grade": dep.composition_grade if surveyed else "UNKNOWN",
            "remaining_kg": rem_kg if surveyed else None,
            "initial_kg": init_kg if surveyed else None,
            "prospect_ready": prospect_ready,
            "extract_ready": extract_ready,
        }

    def nearby_deposits_for_bridge(
        self,
        *,
        ship_id: str,
        account_id: str,
        now_ns: int,
        max_range_m: float = NEARBY_DEPOSIT_RANGE_M,
        max_items: int = MAX_BRIDGE_NEARBY_DEPOSITS,
    ) -> list[dict[str, Any]]:
        """Project compact nearby orbiting asteroid deposits for `bridge_view['nearby_deposits']`."""
        node = self.scheduler.nodes.get(str(ship_id))
        if node is None or node.fidelity == "DESTROYED":
            return []
        body = self.catalogue.bodies.get(node.primary_body_id)
        ship_pos = tuple(node.position_m)
        ship_vel = tuple(node.velocity_mps)
        cands: list[tuple[float, str, BeltDeposit]] = []
        for did, dep in self.deposits.items():
            if dep.parent_body_id != node.primary_body_id:
                continue
            pos, _vel = dep.position_and_velocity(int(now_ns), self.catalogue)
            dist_m = norm(sub(pos, ship_pos))
            if dist_m > float(max_range_m):
                continue
            if body is not None and _segment_occluded_by_sphere(ship_pos, pos, ZERO, float(body.radius_m) * 1.005):
                continue
            cands.append((dist_m, did, dep))
        cands.sort(key=lambda item: (item[0], item[1]))
        out: list[dict[str, Any]] = []
        for _d, _did, dep in cands[:max_items]:
            out.append(
                self._format_deposit_view(
                    dep,
                    ship_id=ship_id,
                    account_id=account_id,
                    ship_pos=ship_pos,
                    ship_vel=ship_vel,
                    now_ns=int(now_ns),
                    occluded=False,
                )
            )
        return out

    def list_deposits_for_ship(
        self,
        ship_id: str,
        *,
        account_id: str,
        now_ns: int,
        runtime: Any,
        trade: Any | None = None,
    ) -> dict[str, Any]:
        """Return full mining scanner & shipboard extraction capability telemetry for `GET /api/v2/ships/{id}/mining`."""
        node = self.scheduler.nodes.get(str(ship_id))
        rec = runtime.registry.get(str(ship_id)) if runtime is not None else None
        if node is None or rec is None:
            return {"ok": False, "reason": "unknown_ship", "http_status": 404}
        body = self.catalogue.bodies.get(node.primary_body_id)
        ship_pos = tuple(node.position_m)
        ship_vel = tuple(node.velocity_mps)
        items: list[dict[str, Any]] = []
        for did in sorted(self.deposits.keys()):
            dep = self.deposits[did]
            if dep.parent_body_id != node.primary_body_id:
                continue
            pos, _vel = dep.position_and_velocity(int(now_ns), self.catalogue)
            occ = bool(
                body is not None and _segment_occluded_by_sphere(ship_pos, pos, ZERO, float(body.radius_m) * 1.005)
            )
            items.append(
                self._format_deposit_view(
                    dep,
                    ship_id=ship_id,
                    account_id=account_id,
                    ship_pos=ship_pos,
                    ship_vel=ship_vel,
                    now_ns=int(now_ns),
                    occluded=occ,
                )
            )
        items.sort(key=lambda d: (float(d["range_m"]), str(d["deposit_id"])))
        max_pulse_kg, ind_bonus = self._max_pulse_kg_for_ship(rec)
        prospect_range_m = self._prospect_max_range_m_for_ship(rec)
        for it in items:
            it["prospect_ready"] = bool((not bool(it.get("occluded", False))) and float(it.get("range_m", 1e12)) <= prospect_range_m)
        sys_o = getattr(getattr(rec, "actor", None), "systems", None)
        cap_mj = float(getattr(sys_o, "pd_capacitor_mj", 0.0)) if sys_o is not None else 0.0
        cap_max_mj = float(getattr(sys_o, "pd_capacitor_max_mj", 12.0)) if sys_o is not None else 12.0
        cargo_kg = float(node.engineering.cargo_mass_kg)
        cargo_cap_kg = float(node.engineering.cargo_cap_kg)
        return {
            "ok": True,
            "ship_id": str(ship_id),
            "primary_body_id": str(node.primary_body_id),
            "docked": bool(node.fidelity == "DOCKED"),
            "hull_id": self._hull_id_for_ship(rec),
            "loadout_id": str(getattr(sys_o, "loadout_id", "standard")) if sys_o is not None else "standard",
            "max_pulse_kg": round(max_pulse_kg, 1),
            "industrial_bonus": bool(ind_bonus),
            "prospect_max_range_m": prospect_range_m,
            "prospect_cap_cost_mj": PROSPECT_CAP_COST_MJ,
            "extract_max_range_m": EXTRACT_MAX_RANGE_M,
            "extract_max_rel_speed_mps": EXTRACT_MAX_REL_SPEED_MPS,
            "pd_capacitor_mj": round(cap_mj, 2),
            "pd_capacitor_max_mj": round(cap_max_mj, 2),
            "temp_k": round(float(node.engineering.temp_k), 1),
            "max_temp_k": round(float(node.engineering.t_trip_k), 1),
            "thermal_tripped": bool(node.engineering.thermal_tripped),
            "cargo_mass_kg": round(cargo_kg, 2),
            "cargo_cap_kg": round(cargo_cap_kg, 2),
            "free_hold_kg": round(max(0.0, cargo_cap_kg - cargo_kg), 2),
            "deposits": items,
            "conservation": self.conservation_summary(trade=trade),
            "revision": int(self.revision),
        }

    def prospect_deposit(
        self,
        ship_id: str,
        deposit_id: str | None,
        *,
        principal_id: str,
        now_ns: int,
        runtime: Any,
        trade: Any | None = None,
        combat: Any | None = None,
    ) -> dict[str, Any]:
        """Run an active LIDAR/spectrometer prospect scan on an orbiting belt asteroid deposit."""
        node = self.scheduler.nodes.get(str(ship_id))
        rec = runtime.registry.get(str(ship_id)) if runtime is not None else None
        if node is None or rec is None:
            return {"ok": False, "reason": "unknown_ship", "http_status": 404}
        if node.fidelity == "DESTROYED":
            return {"ok": False, "reason": "ship_destroyed", "http_status": 400}
        if node.fidelity == "DOCKED":
            return {"ok": False, "reason": "ship_is_docked", "http_status": 400}

        did = str(deposit_id or "").strip()
        if not did:
            # Resolve nearest deposit on primary body within prospect range if none passed
            best_d = math.inf
            best_id = ""
            for cid, d_obj in sorted(self.deposits.items()):
                if d_obj.parent_body_id != node.primary_body_id:
                    continue
                dp, _ = d_obj.position_and_velocity(int(now_ns), self.catalogue)
                dm = norm(sub(dp, node.position_m))
                if dm < best_d:
                    best_d = dm
                    best_id = cid
            did = best_id

        dep = self.get_deposit(did)
        if dep is None:
            return {"ok": False, "reason": "unknown_deposit", "http_status": 404}
        if dep.parent_body_id != node.primary_body_id:
            return {"ok": False, "reason": "different_body", "http_status": 400}

        body = self.catalogue.bodies.get(node.primary_body_id)
        pos, vel = dep.position_and_velocity(int(now_ns), self.catalogue)
        dist_m = norm(sub(pos, node.position_m))
        if body is not None and _segment_occluded_by_sphere(node.position_m, pos, ZERO, float(body.radius_m) * 1.005):
            return {"ok": False, "reason": "deposit_occluded", "deposit_id": dep.deposit_id, "http_status": 400}
        prospect_range_m = self._prospect_max_range_m_for_ship(rec)
        if dist_m > prospect_range_m:
            return {
                "ok": False,
                "reason": "outside_prospect_range",
                "deposit_id": dep.deposit_id,
                "range_m": round(dist_m, 2),
                "max_range_m": prospect_range_m,
                "http_status": 400,
            }

        sys_o = getattr(getattr(rec, "actor", None), "systems", None)
        if sys_o is None:
            return {"ok": False, "reason": "systems_unavailable", "http_status": 400}
        cap_now = float(getattr(sys_o, "pd_capacitor_mj", 0.0))
        if cap_now + 1e-6 < PROSPECT_CAP_COST_MJ:
            return {
                "ok": False,
                "reason": "capacitor_low",
                "required_mj": PROSPECT_CAP_COST_MJ,
                "available_mj": round(cap_now, 2),
                "http_status": 400,
            }
        sys_o.pd_capacitor_mj = max(0.0, cap_now - PROSPECT_CAP_COST_MJ)

        acct = str(principal_id)
        if acct not in dep.surveyed_by_accounts:
            dep.surveyed_by_accounts.append(acct)
        if str(ship_id) not in dep.surveyed_by_ships:
            dep.surveyed_by_ships.append(str(ship_id))

        standing_awarded = 0
        standing_faction: str | None = None
        if dep.first_surveyed_by is None:
            dep.first_surveyed_by = acct
            if trade is not None and hasattr(trade, "award_standing"):
                st_ref = self._nearest_station_id_on_body(dep.parent_body_id)
                fac_id = station_faction_id(st_ref, self.catalogue)
                trade.award_standing(acct, fac_id, SURVEY_DISCOVERY_STANDING_PTS)
                standing_awarded = SURVEY_DISCOVERY_STANDING_PTS
                standing_faction = fac_id

        if combat is not None and hasattr(combat, "_emit_fx"):
            combat._emit_fx(ship_id, "prospect_scan", int(now_ns))

        self.revision += 1
        if self.on_mining_mutated is not None:
            self.on_mining_mutated(ship_id)

        spec = COMMODITY_SPECS.get(dep.commodity_id)
        kg_per = float(spec.kg_per_minor_unit) if spec is not None else 0.001
        return {
            "ok": True,
            "reason": "deposit_prospected",
            "deposit_id": dep.deposit_id,
            "name": dep.name,
            "commodity_id": dep.commodity_id,
            "commodity_name": spec.name if spec is not None else dep.commodity_id,
            "composition_grade": dep.composition_grade,
            "remaining_kg": round(dep.remaining_minor * kg_per, 2),
            "initial_kg": round(dep.initial_minor * kg_per, 2),
            "range_m": round(dist_m, 2),
            "prospect_max_range_m": round(prospect_range_m, 1),
            "rel_speed_mps": round(norm(sub(vel, node.velocity_mps)), 3),
            "capacitor_spent_mj": PROSPECT_CAP_COST_MJ,
            "pd_capacitor_mj": round(float(sys_o.pd_capacitor_mj), 2),
            "first_discovery": bool(standing_awarded > 0),
            "standing_awarded": int(standing_awarded),
            "standing_faction": standing_faction,
        }

    def extract_deposit(
        self,
        ship_id: str,
        deposit_id: str | None,
        *,
        amount_kg: float | None = None,
        principal_id: str,
        session: str,
        now_ns: int,
        runtime: Any,
        trade: Any,
        combat: Any | None = None,
    ) -> dict[str, Any]:
        """Fire a conserved thermal mining laser pulse from a surveyed orbiting belt deposit into ship hold."""
        node = self.scheduler.nodes.get(str(ship_id))
        rec = runtime.registry.get(str(ship_id)) if runtime is not None else None
        if node is None or rec is None:
            return {"ok": False, "reason": "unknown_ship", "http_status": 404}
        if node.fidelity == "DESTROYED":
            return {"ok": False, "reason": "ship_destroyed", "http_status": 400}
        if node.fidelity == "DOCKED":
            return {"ok": False, "reason": "ship_is_docked", "http_status": 400}

        actor = getattr(rec, "actor", None)
        if actor is None or not hasattr(actor, "systems"):
            return {"ok": False, "reason": "systems_unavailable", "http_status": 400}

        # Seat contention check: if another session holds the engineering seat, deny with 409.
        eng_owner = actor.pilot.seats.get("engineering") if hasattr(actor, "pilot") else None
        if eng_owner is not None and str(eng_owner) != str(session):
            return {
                "ok": False,
                "reason": "seat_occupied_by_other",
                "seat": "engineering",
                "owner": str(eng_owner),
                "http_status": 409,
            }

        did = str(deposit_id or "").strip()
        if not did:
            best_d = math.inf
            best_id = ""
            for cid, d_obj in sorted(self.deposits.items()):
                if d_obj.parent_body_id != node.primary_body_id:
                    continue
                dp, _ = d_obj.position_and_velocity(int(now_ns), self.catalogue)
                dm = norm(sub(dp, node.position_m))
                if dm < best_d:
                    best_d = dm
                    best_id = cid
            did = best_id

        dep = self.get_deposit(did)
        if dep is None:
            return {"ok": False, "reason": "unknown_deposit", "http_status": 404}
        if dep.parent_body_id != node.primary_body_id:
            return {"ok": False, "reason": "different_body", "http_status": 400}
        if not dep.is_surveyed(account_id=principal_id, ship_id=ship_id):
            return {"ok": False, "reason": "deposit_not_surveyed", "deposit_id": dep.deposit_id, "http_status": 400}
        if dep.remaining_minor <= 0:
            return {"ok": False, "reason": "deposit_depleted", "deposit_id": dep.deposit_id, "http_status": 400}

        body = self.catalogue.bodies.get(node.primary_body_id)
        pos, vel = dep.position_and_velocity(int(now_ns), self.catalogue)
        dist_m = norm(sub(pos, node.position_m))
        rel_spd = norm(sub(vel, node.velocity_mps))
        if body is not None and _segment_occluded_by_sphere(node.position_m, pos, ZERO, float(body.radius_m) * 1.005):
            return {"ok": False, "reason": "deposit_occluded", "deposit_id": dep.deposit_id, "http_status": 400}
        if dist_m > EXTRACT_MAX_RANGE_M:
            return {
                "ok": False,
                "reason": "outside_extract_range",
                "deposit_id": dep.deposit_id,
                "range_m": round(dist_m, 2),
                "max_range_m": EXTRACT_MAX_RANGE_M,
                "http_status": 400,
            }
        if rel_spd > EXTRACT_MAX_REL_SPEED_MPS:
            return {
                "ok": False,
                "reason": "relative_speed_too_high",
                "deposit_id": dep.deposit_id,
                "rel_speed_mps": round(rel_spd, 3),
                "max_rel_speed_mps": EXTRACT_MAX_REL_SPEED_MPS,
                "http_status": 400,
            }

        if node.engineering.thermal_tripped or float(node.engineering.temp_k) >= float(node.engineering.t_trip_k):
            return {
                "ok": False,
                "reason": "thermal_tripped",
                "temp_k": round(float(node.engineering.temp_k), 1),
                "max_temp_k": round(float(node.engineering.t_trip_k), 1),
                "http_status": 400,
            }

        spec = COMMODITY_SPECS.get(dep.commodity_id)
        if spec is None:
            return {"ok": False, "reason": f"unknown_commodity:{dep.commodity_id}", "http_status": 400}
        kg_per = float(spec.kg_per_minor_unit)

        max_pulse_kg, ind_bonus = self._max_pulse_kg_for_ship(rec)
        req_kg = clamp(float(amount_kg if amount_kg is not None else 60.0), 1.0, max_pulse_kg)
        rem_kg = float(dep.remaining_minor) * kg_per
        free_kg = max(0.0, float(node.engineering.cargo_cap_kg) - float(node.engineering.cargo_mass_kg))
        if free_kg < 1.0:
            return {
                "ok": False,
                "reason": "cargo_hold_full",
                "cargo_mass_kg": round(float(node.engineering.cargo_mass_kg), 2),
                "cargo_cap_kg": round(float(node.engineering.cargo_cap_kg), 2),
                "http_status": 400,
            }

        target_kg = min(req_kg, rem_kg, free_kg)
        take_minor = min(dep.remaining_minor, int(math.floor((target_kg + 1e-9) / kg_per)))
        if take_minor <= 0:
            return {"ok": False, "reason": "cargo_hold_full", "http_status": 400}

        actual_kg = float(take_minor) * kg_per
        cap_cost_mj = max(EXTRACT_MIN_CAP_COST_MJ, actual_kg * EXTRACT_CAP_MJ_PER_KG)
        sys_o = actor.systems
        cap_now = float(getattr(sys_o, "pd_capacitor_mj", 0.0))
        if cap_now + 1e-6 < cap_cost_mj:
            return {
                "ok": False,
                "reason": "capacitor_low",
                "required_mj": round(cap_cost_mj, 2),
                "available_mj": round(cap_now, 2),
                "http_status": 400,
            }

        dep_res = trade.deposit_mined_cargo(
            ship_id=ship_id,
            commodity_id=dep.commodity_id,
            amount_minor=take_minor,
            deposit_id=dep.deposit_id,
            principal_id=str(principal_id),
            epoch_ns=int(now_ns),
        )
        if not dep_res.get("ok"):
            return {
                "ok": False,
                "reason": str(dep_res.get("reason", "extraction_deposit_failed")),
                "http_status": 400,
            }

        moved_minor = int(dep_res["quantity_minor"])
        moved_kg = float(dep_res["mass_kg"])
        dep.remaining_minor = max(0, int(dep.remaining_minor) - moved_minor)
        dep.extracted_total_minor = int(dep.extracted_total_minor) + moved_minor

        actual_cap_spent = max(EXTRACT_MIN_CAP_COST_MJ, moved_kg * EXTRACT_CAP_MJ_PER_KG)
        sys_o.pd_capacitor_mj = max(0.0, cap_now - actual_cap_spent)

        heat_added_k = moved_kg * EXTRACT_HEAT_K_PER_KG
        node.engineering.temp_k = float(node.engineering.temp_k) + heat_added_k
        if node.engineering.temp_k >= float(node.engineering.t_trip_k):
            node.engineering.thermal_tripped = True
        sys_o.drive_temp_k = float(node.engineering.temp_k)
        sys_o.cargo_kg = float(dep_res["cargo_mass_kg"])

        if combat is not None and hasattr(combat, "_emit_fx"):
            combat._emit_fx(ship_id, "mining_beam", int(now_ns))

        self.revision += 1
        if self.on_mining_mutated is not None:
            self.on_mining_mutated(ship_id)

        return {
            "ok": True,
            "reason": "asteroid_extracted",
            "deposit_id": dep.deposit_id,
            "name": dep.name,
            "commodity_id": dep.commodity_id,
            "commodity_name": spec.name,
            "extracted_kg": round(moved_kg, 2),
            "quantity_minor": moved_minor,
            "lot_id": dep_res["lot_id"],
            "receipt_id": dep_res["receipt_id"],
            "remaining_kg": round(dep.remaining_minor * kg_per, 2),
            "depleted": bool(dep.remaining_minor <= 0),
            "capacitor_spent_mj": round(actual_cap_spent, 2),
            "pd_capacitor_mj": round(float(sys_o.pd_capacitor_mj), 2),
            "heat_added_k": round(heat_added_k, 1),
            "temp_k": round(float(node.engineering.temp_k), 1),
            "thermal_tripped": bool(node.engineering.thermal_tripped),
            "cargo_mass_kg": round(float(dep_res["cargo_mass_kg"]), 2),
            "cargo_cap_kg": round(float(node.engineering.cargo_cap_kg), 2),
            "max_pulse_kg": round(max_pulse_kg, 1),
            "industrial_bonus": bool(ind_bonus),
        }

    def conservation_summary(self, *, trade: Any | None = None) -> dict[str, Any]:
        """Verify exact gram-for-gram conservation between depleted asteroid deposits and trade ledger."""
        dep_extracted_by_cid: dict[str, int] = {}
        deposit_balance_ok = True
        for dep in self.deposits.values():
            if dep.remaining_minor < 0 or dep.remaining_minor > dep.initial_minor:
                deposit_balance_ok = False
            if (dep.initial_minor - dep.remaining_minor) != dep.extracted_total_minor:
                deposit_balance_ok = False
            dep_extracted_by_cid[dep.commodity_id] = (
                dep_extracted_by_cid.get(dep.commodity_id, 0) + int(dep.extracted_total_minor)
            )
        trade_match = True
        if trade is not None and hasattr(trade, "mined_extracted_minor"):
            tmap = getattr(trade, "mined_extracted_minor") or {}
            all_cids = set(dep_extracted_by_cid.keys()) | set(tmap.keys())
            for cid in all_cids:
                if int(dep_extracted_by_cid.get(cid, 0)) != int(tmap.get(cid, 0)):
                    trade_match = False
                    break
        return {
            "ok": bool(deposit_balance_ok and trade_match),
            "deposit_balance_ok": bool(deposit_balance_ok),
            "trade_ledger_match": bool(trade_match),
            "extracted_by_commodity_minor": dep_extracted_by_cid,
            "deposit_count": len(self.deposits),
        }

    def export_state(self) -> dict[str, Any]:
        return {
            "universe_id": self.universe_id,
            "revision": int(self.revision),
            "deposits": [
                dep.to_dict()
                for _did, dep in sorted(self.deposits.items())
            ],
        }

    def restore_state(self, saved: dict[str, Any]) -> None:
        if not isinstance(saved, dict):
            return
        self.revision = max(1, int(saved.get("revision", 1)))
        restored: dict[str, BeltDeposit] = {}
        for item in saved.get("deposits", ()):
            if isinstance(item, dict) and item.get("deposit_id"):
                dep = BeltDeposit.from_dict(item)
                restored[dep.deposit_id] = dep
        if restored:
            self.deposits = restored
            self._seed_defaults()
