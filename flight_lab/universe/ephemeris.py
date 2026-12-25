"""Versioned offline celestial catalogue, safeguarded Kepler ephemeris & Ceres depots (PU-02)."""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import math
from typing import Any

from ..motion import ZERO, add, cross, norm, normalize, rotate, scale
from .clock import NS_PER_SECOND
from .frames import (
    AU_M,
    SOL_ICRF,
    FrameResolver,
    FrameTransform,
    StateVector,
    build_rtn_transform,
    q_from_axis_angle,
    q_from_basis,
)

# Normative Ceres Dawn constants (PERSISTENT_UNIVERSE_TDD.md §19.1)
CERES_GM_M3_S2 = 62.62905e9       # 62.62905 km^3/s^2 (NASA Dawn mission)
CERES_RADIUS_M = 469_730.0        # 469.73 km mean radius
CERES_SPIN_PERIOD_S = 9.07417 * 3600.0
CERES_LOW_DEPOT_RADIUS_M = 700_000.0
CERES_HIGH_DEPOT_RADIUS_M = 1_000_000.0

TWO_PI = 2.0 * math.pi


def solve_kepler_elliptic(mean_anomaly_rad: float, e: float, *, tol: float = 1e-14, max_iter: int = 64) -> float:
    """Safeguarded Halley/Newton + bracketed bisection solver for Kepler's equation E - e*sin(E) = M."""
    if not (0.0 <= e < 1.0):
        raise ValueError(f"elliptic_eccentricity_out_of_range:{e}")
    M = math.fmod(mean_anomaly_rad if type(mean_anomaly_rad) is float else float(mean_anomaly_rad), TWO_PI)
    if M > math.pi:
        M -= TWO_PI
    elif M < -math.pi:
        M += TWO_PI
    abs_m = M if M >= 0.0 else -M
    if e < 1e-15 or abs_m < 1e-15:
        return M

    sin_fn = math.sin
    cos_fn = math.cos
    if M >= 0.0:
        lo = 0.0
        hi = math.pi
        if e > 0.8:
            E = math.pi if M > 0.5 * math.pi else (M if M > 0.5 * math.pi else 0.5 * math.pi)
        else:
            E = M + e * sin_fn(M) + 0.5 * e * e * sin_fn(2.0 * M)
    else:
        lo = -math.pi
        hi = 0.0
        if e > 0.8:
            E = -math.pi if M < -0.5 * math.pi else (M if M < -0.5 * math.pi else -0.5 * math.pi)
        else:
            E = M + e * sin_fn(M) + 0.5 * e * e * sin_fn(2.0 * M)

    if E < lo:
        E = lo
    elif E > hi:
        E = hi
    for _ in range(max_iter):
        sE = sin_fn(E)
        cE = cos_fn(E)
        f = E - e * sE - M
        if f < 0.0:
            if E > lo:
                lo = E
            abs_f = -f
        else:
            if E < hi:
                hi = E
            abs_f = f
        if abs_f <= tol:
            return E
        fp = 1.0 - e * cE
        fpp = e * sE
        denom = fp - 0.5 * f * fpp / (fp if fp > 1e-15 else 1e-15)
        if denom > 1e-15 or denom < -1e-15:
            cand = E - f / denom
        else:
            cand = 0.5 * (lo + hi)
        if not (lo < cand < hi):
            cand = 0.5 * (lo + hi)
        diff = cand - E
        if diff < 0.0:
            diff = -diff
        abs_e = E if E >= 0.0 else -E
        if diff <= tol * (1.0 + abs_e):
            return cand
        E = cand
    return 0.5 * (lo + hi)


@dataclass(frozen=True)
class OrbitalElements:
    """Keplerian osculating/mean orbital elements relative to parent BCI frame at `epoch_ns`."""

    a_m: float
    e: float = 0.0
    i_rad: float = 0.0
    raan_rad: float = 0.0
    argp_rad: float = 0.0
    m0_rad: float = 0.0
    epoch_ns: int = 0
    _pqw: tuple[float, float, float, float, float, float, float] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self.a_m <= 0.0 or not math.isfinite(self.a_m):
            raise ValueError(f"invalid_semi_major_axis:{self.a_m}")
        if not (0.0 <= self.e < 1.0):
            raise ValueError(f"invalid_eccentricity:{self.e}")
        sqrt_1me2 = math.sqrt(max(0.0, 1.0 - self.e * self.e))
        cO, sO = math.cos(self.raan_rad), math.sin(self.raan_rad)
        co, so = math.cos(self.argp_rad), math.sin(self.argp_rad)
        ci, si = math.cos(self.i_rad), math.sin(self.i_rad)
        p1 = cO * co - sO * so * ci
        p2 = sO * co + cO * so * ci
        p3 = so * si
        q1 = -cO * so - sO * co * ci
        q2 = -sO * so + cO * co * ci
        q3 = co * si
        object.__setattr__(self, "_pqw", (p1, p2, p3, q1, q2, q3, sqrt_1me2))

    def period_s(self, mu: float) -> float:
        return TWO_PI * math.sqrt((self.a_m ** 3) / float(mu))

    def mean_motion_rad_s(self, mu: float) -> float:
        return math.sqrt(float(mu) / (self.a_m ** 3))

    def r_at(self, epoch_ns: int, mu: float) -> tuple[float, float, float]:
        """Evaluate exact inertial position r_m in parent BCI frame at `epoch_ns`."""
        dt_s = (int(epoch_ns) - int(self.epoch_ns)) / float(NS_PER_SECOND)
        M = self.m0_rad + math.sqrt(float(mu) / (self.a_m ** 3)) * dt_s
        E = M if self.e == 0.0 else solve_kepler_elliptic(M, self.e)
        cE = math.cos(E)
        sE = math.sin(E)
        p1, p2, p3, q1, q2, q3, sqrt_1me2 = self._pqw
        x_p = self.a_m * (cE - self.e)
        y_p = self.a_m * sqrt_1me2 * sE
        return (p1 * x_p + q1 * y_p, p2 * x_p + q2 * y_p, p3 * x_p + q3 * y_p)

    def rv_at(self, epoch_ns: int, mu: float) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
        """Evaluate exact inertial (r_m, v_mps) in parent BCI frame at `epoch_ns`."""
        dt_s = (int(epoch_ns) - int(self.epoch_ns)) / float(NS_PER_SECOND)
        n = math.sqrt(float(mu) / (self.a_m ** 3))
        M = self.m0_rad + n * dt_s
        E = M if self.e == 0.0 else solve_kepler_elliptic(M, self.e)
        cE = math.cos(E)
        sE = math.sin(E)
        p1, p2, p3, q1, q2, q3, sqrt_1me2 = self._pqw
        one_m_ecE = 1.0 - self.e * cE

        x_p = self.a_m * (cE - self.e)
        y_p = self.a_m * sqrt_1me2 * sE
        fac = math.sqrt(mu * self.a_m) / (self.a_m * one_m_ecE)
        vx_p = -fac * sE
        vy_p = fac * sqrt_1me2 * cE

        r = (p1 * x_p + q1 * y_p, p2 * x_p + q2 * y_p, p3 * x_p + q3 * y_p)
        v = (p1 * vx_p + q1 * vy_p, p2 * vx_p + q2 * vy_p, p3 * vx_p + q3 * vy_p)
        return r, v

    def to_dict(self) -> dict[str, Any]:
        return {
            "a_m": float(self.a_m),
            "e": float(self.e),
            "i_rad": float(self.i_rad),
            "raan_rad": float(self.raan_rad),
            "argp_rad": float(self.argp_rad),
            "m0_rad": float(self.m0_rad),
            "epoch_ns": str(self.epoch_ns),
        }


@dataclass(frozen=True)
class BodySpec:
    body_id: str
    name: str
    kind: str  # STAR | PLANET | DWARF_PLANET | ASTEROID | MOON
    parent_id: str | None
    gm_m3_s2: float
    radius_m: float
    spin_rate_rad_s: float = 0.0
    pole_axis_icrf: tuple[float, float, float] = (0.0, 0.0, 1.0)
    prime_meridian_rad: float = 0.0
    elements: OrbitalElements | None = None
    citation: str = ""
    region_id: str = ""
    reference_frame: str = ""
    designation: str = ""
    moon_class: str = ""
    provenance: str = ""
    uncertainty: str = ""
    is_gravity_perturber: bool = True

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "body_id": self.body_id,
            "name": self.name,
            "kind": self.kind,
            "parent_id": self.parent_id,
            "gm_m3_s2": float(self.gm_m3_s2),
            "radius_m": float(self.radius_m),
            "spin_rate_rad_s": float(self.spin_rate_rad_s),
            "pole_axis_icrf": list(self.pole_axis_icrf),
            "prime_meridian_rad": float(self.prime_meridian_rad),
            "elements": self.elements.to_dict() if self.elements else None,
            "citation": self.citation,
        }
        if self.region_id:
            out["region_id"] = str(self.region_id)
        if self.reference_frame:
            out["reference_frame"] = str(self.reference_frame)
        if self.designation:
            out["designation"] = str(self.designation)
        if self.moon_class:
            out["moon_class"] = str(self.moon_class)
        if self.provenance:
            out["provenance"] = str(self.provenance)
        if self.uncertainty:
            out["uncertainty"] = str(self.uncertainty)
        if not self.is_gravity_perturber:
            out["is_gravity_perturber"] = False
        return out


@dataclass(frozen=True)
class PortSpec:
    berth_id: str
    offset_m: tuple[float, float, float]
    approach_axis_local: tuple[float, float, float] = (1.0, 0.0, 0.0)
    capture_radius_m: float = 25.0
    max_rel_speed_mps: float = 1.5

    def to_dict(self) -> dict[str, Any]:
        return {
            "berth_id": self.berth_id,
            "offset_m": list(self.offset_m),
            "approach_axis_local": list(self.approach_axis_local),
            "capture_radius_m": float(self.capture_radius_m),
            "max_rel_speed_mps": float(self.max_rel_speed_mps),
        }


@dataclass(frozen=True)
class StationSpec:
    station_id: str
    name: str
    parent_body_id: str
    elements: OrbitalElements
    spin_rate_rad_s: float = 0.0
    spin_axis_local: tuple[float, float, float] = (0.0, 0.0, 1.0)
    prime_angle_rad: float = 0.0
    ports: tuple[PortSpec, ...] = ()
    fictional: bool = True
    region_id: str = ""
    archetype: str = ""
    faction: str = ""
    public_visible: bool = True
    service_rates: dict[str, float] | None = None
    initial_stocks: dict[str, float] | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "station_id": self.station_id,
            "name": self.name,
            "parent_body_id": self.parent_body_id,
            "elements": self.elements.to_dict(),
            "spin_rate_rad_s": float(self.spin_rate_rad_s),
            "spin_axis_local": list(self.spin_axis_local),
            "prime_angle_rad": float(self.prime_angle_rad),
            "ports": [p.to_dict() for p in self.ports],
            "fictional": bool(self.fictional),
        }
        has_meta = (
            bool(self.region_id)
            or bool(self.archetype)
            or bool(self.faction)
            or not bool(self.public_visible)
            or self.service_rates is not None
            or self.initial_stocks is not None
        )
        if has_meta:
            out["region_id"] = str(self.region_id)
            out["archetype"] = str(self.archetype)
            out["faction"] = str(self.faction)
            out["public_visible"] = bool(self.public_visible)
            out["berth_capacity"] = len(self.ports)
            if self.service_rates is not None:
                out["service_rates"] = {str(k): float(v) for k, v in sorted(self.service_rates.items())}
            if self.initial_stocks is not None:
                out["initial_stocks"] = {str(k): float(v) for k, v in sorted(self.initial_stocks.items())}
        return out


class CelestialCatalogue:
    """Validated offline ephemeris catalogue with acyclic hierarchy, SHA-256 integrity & FrameResolver."""

    def __init__(
        self,
        *,
        version: str,
        epoch_utc: str,
        validity_start_ns: int,
        validity_end_ns: int,
        bodies: list[BodySpec],
        stations: list[StationSpec] | None = None,
    ) -> None:
        self.version = str(version)
        self.epoch_utc = str(epoch_utc)
        self.validity_start_ns = int(validity_start_ns)
        self.validity_end_ns = int(validity_end_ns)
        if self.validity_start_ns >= self.validity_end_ns:
            raise ValueError(f"invalid_validity_span:{self.validity_start_ns}>={self.validity_end_ns}")
        self.bodies: dict[str, BodySpec] = {}
        for b in bodies:
            if not str(b.body_id).strip():
                raise ValueError("empty_body_id")
            if b.body_id in self.bodies:
                raise ValueError(f"duplicate_body_id:{b.body_id}")
            if not math.isfinite(b.gm_m3_s2) or not math.isfinite(b.radius_m) or b.gm_m3_s2 <= 0.0 or b.radius_m <= 0.0:
                raise ValueError(f"non_positive_body_constants:{b.body_id}")
            if not math.isfinite(b.spin_rate_rad_s) or not math.isfinite(b.prime_meridian_rad):
                raise ValueError(f"non_finite_body_spin:{b.body_id}")
            if norm(b.pole_axis_icrf) <= 1e-12:
                raise ValueError(f"degenerate_pole_axis:{b.body_id}")
            self.bodies[b.body_id] = b
        self.stations: dict[str, StationSpec] = {}
        for st in (stations or []):
            if not str(st.station_id).strip():
                raise ValueError("empty_station_id")
            if st.station_id in self.stations:
                raise ValueError(f"duplicate_station_id:{st.station_id}")
            if not math.isfinite(st.spin_rate_rad_s) or not math.isfinite(st.prime_angle_rad):
                raise ValueError(f"non_finite_station_spin:{st.station_id}")
            seen_berths: set[str] = set()
            for p in st.ports:
                bid = str(p.berth_id).strip()
                if not bid:
                    raise ValueError(f"empty_berth_id:{st.station_id}")
                if bid in seen_berths:
                    raise ValueError(f"duplicate_berth_id:{st.station_id}:{bid}")
                seen_berths.add(bid)
            self.stations[st.station_id] = st
        self._validate_hierarchy()
        self.catalogue_hash = self._compute_hash()
        self._sol_state_cache: dict[int, dict[str, StateVector]] = {}
        self._sol_pos_cache: dict[int, dict[str, tuple[float, float, float]]] = {}
        self._primary_pos_cache: dict[tuple[str, int], dict[str, tuple[float, float, float]]] = {}
        self._parent_rv_cache: dict[int, dict[str, tuple[tuple[float, float, float], tuple[float, float, float]]]] = {}
        self._topo_pos_specs = self._build_topo_pos_specs()
        self._perturbers_by_primary = self._build_perturber_map()
        self._pos_specs_by_primary = self._build_primary_pos_specs()
        self.frames = self._build_frame_resolver()

    def _root_planet(self, bid: str) -> str:
        root_star = getattr(self, "root_body_id", "sol")
        cur = str(bid)
        while cur in self.bodies:
            pid = self.bodies[cur].parent_id
            if pid is None:
                return cur
            if pid == root_star:
                return cur
            cur = pid
        return cur

    def _build_perturber_map(self) -> dict[str, tuple[tuple[str, float], ...]]:
        """Precompute relevant N-body perturbers per primary (active gravity perturbers only, zero minor-moon bloat)."""
        root_star = getattr(self, "root_body_id", "sol")
        out: dict[str, tuple[tuple[str, float], ...]] = {}
        sol_specs = tuple(
            (b.body_id, float(b.gm_m3_s2))
            for b in self.bodies.values()
            if b.is_gravity_perturber and (b.parent_id in (None, root_star) or b.body_id in ("luna", "charon"))
        )
        out[root_star] = sol_specs
        for prim_id in self.bodies.keys():
            if prim_id == root_star:
                continue
            prim_root = self._root_planet(prim_id)
            plist: list[tuple[str, float]] = []
            for bid, b in self.bodies.items():
                if bid == prim_id or not b.is_gravity_perturber:
                    continue
                if b.parent_id is None or b.parent_id == root_star or self._root_planet(bid) == prim_root:
                    plist.append((bid, float(b.gm_m3_s2)))
            out[prim_id] = tuple(plist)
        return out

    def _build_primary_pos_specs(self) -> dict[str, tuple[tuple[str, str | None, float, float, OrbitalElements | None], ...]]:
        """Precompute minimal topological subset of bodies needed for each primary's perturbers."""
        out: dict[str, tuple[tuple[str, str | None, float, float, OrbitalElements | None], ...]] = {}
        for prim_id, plist in self._perturbers_by_primary.items():
            needed: set[str] = {prim_id}
            for bid, _ in plist:
                cur: str | None = bid
                while cur is not None and cur not in needed:
                    needed.add(cur)
                    b = self.bodies.get(cur)
                    cur = b.parent_id if b is not None else None
            out[prim_id] = tuple(spec for spec in self._topo_pos_specs if spec[0] in needed)
        return out

    def body_positions_for_primary(self, primary_body_id: str, epoch_ns: int) -> dict[str, tuple[float, float, float]]:
        ep = int(epoch_ns)
        cached = self._sol_pos_cache.get(ep)
        if cached is not None:
            return cached
        p_key = (primary_body_id, ep)
        p_cached = self._primary_pos_cache.get(p_key)
        if p_cached is not None:
            return p_cached
        specs = self._pos_specs_by_primary.get(primary_body_id)
        if specs is None:
            return self.body_positions_sol(ep)
        self.check_validity_epoch(ep)
        pos_map: dict[str, tuple[float, float, float]] = {}
        for bid, pid, _mu_b, mu_p, el in specs:
            if pid is None or el is None:
                pos_map[bid] = ZERO
            else:
                rx, ry, rz = el.r_at(ep, mu_p)
                px, py, pz = pos_map[pid]
                pos_map[bid] = (px + rx, py + ry, pz + rz)
        if len(self._primary_pos_cache) >= 4096:
            self._primary_pos_cache.clear()
        self._primary_pos_cache[p_key] = pos_map
        return pos_map

    def _build_topo_pos_specs(self) -> tuple[tuple[str, str | None, float, float, OrbitalElements | None], ...]:
        ordered: list[tuple[str, str | None, float, float, OrbitalElements | None]] = []
        done: set[str] = set()
        pending = list(self.bodies.values())
        while pending:
            nxt = []
            for b in pending:
                if b.parent_id is None or b.parent_id in done:
                    p_gm = self.bodies[b.parent_id].gm_m3_s2 if b.parent_id is not None else 0.0
                    ordered.append((b.body_id, b.parent_id, float(b.gm_m3_s2), float(p_gm), b.elements))
                    done.add(b.body_id)
                else:
                    nxt.append(b)
            pending = nxt
        return tuple(ordered)

    def body_positions_sol(self, epoch_ns: int) -> dict[str, tuple[float, float, float]]:
        ep = int(epoch_ns)
        cached = self._sol_pos_cache.get(ep)
        if cached is not None:
            return cached
        self.check_validity_epoch(ep)
        pos_map: dict[str, tuple[float, float, float]] = {}
        for bid, pid, _mu_b, mu_p, el in self._topo_pos_specs:
            if pid is None or el is None:
                pos_map[bid] = ZERO
            else:
                rx, ry, rz = el.r_at(ep, mu_p)
                px, py, pz = pos_map[pid]
                pos_map[bid] = (px + rx, py + ry, pz + rz)
        if len(self._sol_pos_cache) >= 2048:
            self._sol_pos_cache.clear()
        self._sol_pos_cache[ep] = pos_map
        return pos_map

    def _validate_hierarchy(self) -> None:
        roots = [b.body_id for b in self.bodies.values() if b.parent_id is None]
        if len(roots) != 1:
            raise ValueError(f"catalogue_requires_single_root:{roots}")
        root_id = roots[0]
        self.root_body_id: str = str(root_id)
        for bid, b in self.bodies.items():
            if b.reference_frame:
                rf = str(b.reference_frame)
                if b.parent_id is None:
                    if rf != SOL_ICRF:
                        raise ValueError(f"unknown_reference_frame:{bid}:{rf}")
                else:
                    if rf not in (SOL_ICRF, f"BCI:{b.parent_id}"):
                        raise ValueError(f"unknown_reference_frame:{bid}:{rf}")
            if b.parent_id is not None:
                if b.parent_id not in self.bodies:
                    raise ValueError(f"missing_parent_body:{bid}->{b.parent_id}")
                if b.elements is None:
                    raise ValueError(f"missing_elements:{bid}")
                el = b.elements
                if (
                    not math.isfinite(el.a_m)
                    or el.a_m <= 0.0
                    or not math.isfinite(el.e)
                    or not (0.0 <= el.e < 1.0)
                    or not all(math.isfinite(v) for v in (el.i_rad, el.raan_rad, el.argp_rad, el.m0_rad))
                ):
                    raise ValueError(f"invalid_body_elements:{bid}")
            # Cycle check
            cur = b.parent_id
            seen = {bid}
            while cur is not None:
                if cur in seen:
                    raise ValueError(f"cyclic_body_hierarchy:{bid}")
                if cur not in self.bodies:
                    raise ValueError(f"missing_parent_body:{bid}->{cur}")
                seen.add(cur)
                cur = self.bodies[cur].parent_id
            if b.parent_id is not None and b.elements is not None:
                parent = self.bodies[b.parent_id]
                peri_b = b.elements.a_m * (1.0 - b.elements.e)
                if peri_b <= parent.radius_m:
                    raise ValueError(f"body_periapsis_inside_parent:{bid}:{peri_b}<={parent.radius_m}")
        if self.bodies[root_id].parent_id is not None:
            raise ValueError(f"invalid_root_body:{root_id}")
        for sid, st in self.stations.items():
            if st.parent_body_id not in self.bodies:
                raise ValueError(f"station_missing_parent:{sid}->{st.parent_body_id}")
            if (
                not math.isfinite(st.elements.a_m)
                or st.elements.a_m <= 0.0
                or not math.isfinite(st.elements.e)
                or not (0.0 <= st.elements.e < 1.0)
            ):
                raise ValueError(f"invalid_station_elements:{sid}")
            parent = self.bodies[st.parent_body_id]
            peri = st.elements.a_m * (1.0 - st.elements.e)
            if peri <= parent.radius_m:
                raise ValueError(f"station_periapsis_inside_body:{sid}:{peri}<={parent.radius_m}")

    def body_region(self, body_id: str) -> str:
        """Resolve canonical region ID for a body (metadata or ancestral fallback)."""
        b = self.bodies.get(str(body_id))
        if b is None:
            return ""
        if b.region_id:
            return str(b.region_id)
        cur = b
        while cur is not None:
            if cur.region_id:
                return str(cur.region_id)
            if cur.parent_id is None or cur.parent_id == getattr(self, "root_body_id", "sol"):
                return str(cur.body_id)
            cur = self.bodies.get(cur.parent_id)
        return str(body_id)

    def _compute_hash(self) -> str:
        payload = {
            "version": self.version,
            "epoch_utc": self.epoch_utc,
            "validity_start_ns": str(self.validity_start_ns),
            "validity_end_ns": str(self.validity_end_ns),
            "bodies": [self.bodies[k].to_dict() for k in sorted(self.bodies.keys())],
            "stations": [self.stations[k].to_dict() for k in sorted(self.stations.keys())],
        }
        blob = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(blob).hexdigest()

    def check_validity_epoch(self, epoch_ns: int) -> None:
        if not (self.validity_start_ns <= int(epoch_ns) <= self.validity_end_ns):
            raise ValueError(
                f"epoch_outside_catalogue_validity:{epoch_ns} not in [{self.validity_start_ns},{self.validity_end_ns}]"
            )

    def body_state_parent_bci(self, body_id: str, epoch_ns: int) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
        ep = int(epoch_ns)
        ep_cache = self._parent_rv_cache.get(ep)
        if ep_cache is not None:
            hit = ep_cache.get(body_id)
            if hit is not None:
                return hit
        self.check_validity_epoch(ep)
        b = self.bodies[body_id]
        if b.parent_id is None or b.elements is None:
            res = (ZERO, ZERO)
        else:
            parent = self.bodies[b.parent_id]
            res = b.elements.rv_at(ep, parent.gm_m3_s2)
        if ep_cache is None:
            if len(self._parent_rv_cache) >= 256:
                self._parent_rv_cache.clear()
            ep_cache = {}
            self._parent_rv_cache[ep] = ep_cache
        ep_cache[body_id] = res
        return res

    def body_state_sol(self, body_id: str, epoch_ns: int) -> StateVector:
        ep = int(epoch_ns)
        ep_cache = self._sol_state_cache.get(ep)
        if ep_cache is not None:
            hit = ep_cache.get(body_id)
            if hit is not None:
                return hit
        self.check_validity_epoch(ep)
        b = self.bodies[body_id]
        if b.parent_id is None:
            res = StateVector(SOL_ICRF, ep, ZERO, ZERO)
        else:
            r_rel, v_rel = self.body_state_parent_bci(body_id, ep)
            p_state = self.body_state_sol(b.parent_id, ep)
            res = StateVector(
                SOL_ICRF,
                ep,
                add(p_state.position_m, r_rel),
                add(p_state.velocity_mps, v_rel),
            )
        if ep_cache is None:
            if len(self._sol_state_cache) >= 256:
                self._sol_state_cache.clear()
            ep_cache = {}
            self._sol_state_cache[ep] = ep_cache
        ep_cache[body_id] = res
        return res

    def station_state_bci(self, station_id: str, epoch_ns: int) -> StateVector:
        self.check_validity_epoch(epoch_ns)
        st = self.stations[station_id]
        parent = self.bodies[st.parent_body_id]
        r_rel, v_rel = st.elements.rv_at(epoch_ns, parent.gm_m3_s2)
        dt_s = (int(epoch_ns) - int(st.elements.epoch_ns)) / float(NS_PER_SECOND)
        angle = st.prime_angle_rad + st.spin_rate_rad_s * dt_s
        axis = normalize(st.spin_axis_local, fallback=(0.0, 0.0, 1.0))
        q_st = q_from_axis_angle(axis, angle)
        omega_st = scale(axis, st.spin_rate_rad_s)
        return StateVector(
            frame_id=f"BCI:{st.parent_body_id}",
            epoch_ns=epoch_ns,
            position_m=r_rel,
            velocity_mps=v_rel,
            q_wxyz=q_st,
            omega_rad_s=omega_st,
        )

    def port_state_bci(self, station_id: str, berth_id: str, epoch_ns: int) -> StateVector:
        """Return the exact rotating port pose & inertial velocity in the parent body's BCI frame."""
        st = self.stations[station_id]
        zero_port = StateVector(f"PORT:{station_id}:{berth_id}", epoch_ns, ZERO, ZERO)
        return self.frames.transform(zero_port, f"BCI:{st.parent_body_id}")

    def _build_frame_resolver(self) -> FrameResolver:
        res = FrameResolver()

        # Register bodies in topological order (parents before children)
        registered = {SOL_ICRF}
        remaining = list(self.bodies.values())
        while remaining:
            progressed = False
            next_rem: list[BodySpec] = []
            for b in remaining:
                parent_frame = SOL_ICRF if b.parent_id is None else f"BCI:{b.parent_id}"
                if parent_frame not in registered:
                    next_rem.append(b)
                    continue
                bci_id = f"BCI:{b.body_id}"
                bcf_id = f"BCF:{b.body_id}"

                def _make_bci(body: BodySpec, pframe: str):
                    def _prov(epoch_ns: int) -> FrameTransform:
                        r, v = self.body_state_parent_bci(body.body_id, epoch_ns)
                        return FrameTransform(
                            frame_id=f"BCI:{body.body_id}",
                            parent_frame_id=pframe,
                            epoch_ns=epoch_ns,
                            origin_m=r,
                            velocity_mps=v,
                            q_wxyz=(1.0, 0.0, 0.0, 0.0),
                            omega_rad_s=ZERO,
                        )
                    return _prov

                def _make_bcf(body: BodySpec):
                    axis = normalize(body.pole_axis_icrf, fallback=(0.0, 0.0, 1.0))

                    def _prov(epoch_ns: int) -> FrameTransform:
                        dt_s = int(epoch_ns) / float(NS_PER_SECOND)
                        ang = body.prime_meridian_rad + body.spin_rate_rad_s * dt_s
                        return FrameTransform(
                            frame_id=f"BCF:{body.body_id}",
                            parent_frame_id=f"BCI:{body.body_id}",
                            epoch_ns=epoch_ns,
                            origin_m=ZERO,
                            velocity_mps=ZERO,
                            q_wxyz=q_from_axis_angle(axis, ang),
                            omega_rad_s=scale(axis, body.spin_rate_rad_s),
                        )
                    return _prov

                res.register(bci_id, parent_frame, _make_bci(b, parent_frame))
                res.register(bcf_id, bci_id, _make_bcf(b))
                if b.parent_id is not None:
                    rtn_id = f"RTN:{b.body_id}"

                    def _make_body_rtn(body: BodySpec, pframe: str):
                        def _prov(epoch_ns: int) -> FrameTransform:
                            r, v = self.body_state_parent_bci(body.body_id, epoch_ns)
                            return build_rtn_transform(f"RTN:{body.body_id}", pframe, epoch_ns, r, v)
                        return _prov

                    res.register(rtn_id, parent_frame, _make_body_rtn(b, parent_frame))
                registered.add(bci_id)
                registered.add(bcf_id)
                progressed = True
            if not progressed:
                raise RuntimeError("unresolvable_body_frame_hierarchy")
            remaining = next_rem

        # Register stations (body-fixed station frame, RTN frame, and rotating docking ports)
        for st in self.stations.values():
            p_bci = f"BCI:{st.parent_body_id}"
            st_frame = f"STATION:{st.station_id}"
            st_rtn = f"RTN:{st.station_id}"

            def _make_st(spec: StationSpec, parent_bci: str):
                def _prov(epoch_ns: int) -> FrameTransform:
                    sv = self.station_state_bci(spec.station_id, epoch_ns)
                    return FrameTransform(
                        frame_id=f"STATION:{spec.station_id}",
                        parent_frame_id=parent_bci,
                        epoch_ns=epoch_ns,
                        origin_m=sv.position_m,
                        velocity_mps=sv.velocity_mps,
                        q_wxyz=sv.q_wxyz,
                        omega_rad_s=sv.omega_rad_s,
                    )
                return _prov

            def _make_st_rtn(spec: StationSpec, parent_bci: str):
                def _prov(epoch_ns: int) -> FrameTransform:
                    sv = self.station_state_bci(spec.station_id, epoch_ns)
                    return build_rtn_transform(f"RTN:{spec.station_id}", parent_bci, epoch_ns, sv.position_m, sv.velocity_mps)
                return _prov

            res.register(st_frame, p_bci, _make_st(st, p_bci))
            res.register(st_rtn, p_bci, _make_st_rtn(st, p_bci))

            for port in st.ports:
                pfid = f"PORT:{st.station_id}:{port.berth_id}"
                # Align port +X with approach_axis_local
                ax = normalize(port.approach_axis_local, fallback=(1.0, 0.0, 0.0))
                up = (0.0, 0.0, 1.0) if abs(ax[2]) < 0.9 else (0.0, 1.0, 0.0)
                y_ax = normalize(cross(up, ax))
                z_ax = normalize(cross(ax, y_ax))
                q_port = q_from_basis(ax, y_ax, z_ax)

                def _make_port(fid: str, sframe: str, pspec: PortSpec, qp: tuple[float, float, float, float]):
                    def _prov(epoch_ns: int) -> FrameTransform:
                        return FrameTransform(
                            frame_id=fid,
                            parent_frame_id=sframe,
                            epoch_ns=epoch_ns,
                            origin_m=pspec.offset_m,
                            velocity_mps=ZERO,
                            q_wxyz=qp,
                            omega_rad_s=ZERO,
                        )
                    return _prov

                res.register(pfid, st_frame, _make_port(pfid, st_frame, port, q_port))
        return res

    def public_summary(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "catalogue_hash": self.catalogue_hash,
            "epoch_utc": self.epoch_utc,
            "validity_start_ns": str(self.validity_start_ns),
            "validity_end_ns": str(self.validity_end_ns),
            "bodies": [self.bodies[k].to_dict() for k in sorted(self.bodies.keys())],
            "stations": [self.stations[k].to_dict() for k in sorted(self.stations.keys())],
        }


def build_sol_ceres_catalogue(
    *,
    high_depot_phase_deg: float = 38.9426,
    validity_years: int = 100,
    extra_bodies: list[BodySpec | dict[str, Any]] | None = None,
    extra_stations: list[StationSpec | dict[str, Any]] | None = None,
) -> CelestialCatalogue:
    """Build the validated PU-02/PU-07 offline catalogue with real Dawn Ceres & major Sol anchors."""
    span_ns = int(validity_years * 365.25 * 86400.0 * NS_PER_SECOND)
    bodies = [
        BodySpec(
            body_id="sol",
            name="Sol",
            kind="STAR",
            parent_id=None,
            gm_m3_s2=1.3271244004193938e20,
            radius_m=695_700_000.0,
            spin_rate_rad_s=TWO_PI / (25.05 * 86400.0),
            citation="IAU 2015 / JPL DE440 nominal solar GM & radius",
        ),
        BodySpec(
            body_id="earth",
            name="Earth",
            kind="PLANET",
            parent_id="sol",
            gm_m3_s2=3.986004418e14,
            radius_m=6_371_008.4,
            spin_rate_rad_s=7.2921150e-5,
            elements=OrbitalElements(
                a_m=1.00000011 * AU_M,
                e=0.01671022,
                i_rad=0.0,
                raan_rad=0.0,
                argp_rad=math.radians(102.94719),
                m0_rad=math.radians(100.46435),
            ),
            citation="JPL Standish / IAU J2000 reference",
        ),
        BodySpec(
            body_id="luna",
            name="Luna",
            kind="MOON",
            parent_id="earth",
            gm_m3_s2=4.9048695e12,
            radius_m=1_737_400.0,
            spin_rate_rad_s=TWO_PI / (27.321661 * 86400.0),
            elements=OrbitalElements(
                a_m=384_400_000.0,
                e=0.0549,
                i_rad=math.radians(5.145),
                raan_rad=math.radians(125.08),
                argp_rad=math.radians(318.15),
                m0_rad=math.radians(135.27),
            ),
            citation="NASA Lunar Fact Sheet / JPL DE440",
        ),
        BodySpec(
            body_id="mars",
            name="Mars",
            kind="PLANET",
            parent_id="sol",
            gm_m3_s2=4.282837e13,
            radius_m=3_389_500.0,
            spin_rate_rad_s=TWO_PI / 88642.6848,
            elements=OrbitalElements(
                a_m=1.52367934 * AU_M,
                e=0.09341233,
                i_rad=math.radians(1.85061),
                raan_rad=math.radians(49.57854),
                argp_rad=math.radians(286.4623),
                m0_rad=math.radians(19.41248),
            ),
            citation="JPL DE440 Mars reference",
        ),
        BodySpec(
            body_id="ceres",
            name="1 Ceres",
            kind="DWARF_PLANET",
            parent_id="sol",
            gm_m3_s2=CERES_GM_M3_S2,
            radius_m=CERES_RADIUS_M,
            spin_rate_rad_s=TWO_PI / CERES_SPIN_PERIOD_S,
            elements=OrbitalElements(
                a_m=2.7675059 * AU_M,
                e=0.0758227,
                i_rad=math.radians(10.59339),
                raan_rad=math.radians(80.30553),
                argp_rad=math.radians(73.59764),
                m0_rad=math.radians(77.37209),
            ),
            citation="NASA Dawn mission (Park et al. 2016): GM=62.62905 km^3/s^2, R=469.73 km",
        ),
        BodySpec(
            body_id="jupiter",
            name="Jupiter",
            kind="PLANET",
            parent_id="sol",
            gm_m3_s2=1.26686534e17,
            radius_m=69_911_000.0,
            spin_rate_rad_s=TWO_PI / (9.9250 * 3600.0),
            elements=OrbitalElements(
                a_m=5.20336301 * AU_M,
                e=0.04839266,
                i_rad=math.radians(1.30530),
                raan_rad=math.radians(100.55615),
                argp_rad=math.radians(274.1977),
                m0_rad=math.radians(20.0202),
            ),
            citation="JPL DE440 Jupiter reference",
        ),
    ]
    stations = [
        StationSpec(
            station_id="ceres_low_depot",
            name="Ceres Low Depot",
            parent_body_id="ceres",
            elements=OrbitalElements(
                a_m=CERES_LOW_DEPOT_RADIUS_M,
                e=0.0,
                i_rad=0.0,
                raan_rad=0.0,
                argp_rad=0.0,
                m0_rad=0.0,
            ),
            spin_rate_rad_s=0.04,
            spin_axis_local=(0.0, 0.0, 1.0),
            ports=(
                PortSpec(berth_id="berth_alpha", offset_m=(80.0, 0.0, 0.0), approach_axis_local=(1.0, 0.0, 0.0)),
                PortSpec(berth_id="berth_beta", offset_m=(-80.0, 0.0, 0.0), approach_axis_local=(-1.0, 0.0, 0.0)),
            ),
            fictional=True,
        ),
        StationSpec(
            station_id="ceres_high_depot",
            name="Ceres High Depot",
            parent_body_id="ceres",
            elements=OrbitalElements(
                a_m=CERES_HIGH_DEPOT_RADIUS_M,
                e=0.0,
                i_rad=0.0,
                raan_rad=0.0,
                argp_rad=0.0,
                m0_rad=math.radians(high_depot_phase_deg),
            ),
            spin_rate_rad_s=0.03,
            spin_axis_local=(0.0, 0.0, 1.0),
            ports=(
                PortSpec(berth_id="berth_alpha", offset_m=(90.0, 0.0, 0.0), approach_axis_local=(1.0, 0.0, 0.0)),
                PortSpec(berth_id="berth_beta", offset_m=(-90.0, 0.0, 0.0), approach_axis_local=(-1.0, 0.0, 0.0)),
            ),
            fictional=True,
        ),
    ]
    if extra_bodies:
        bodies.extend(coerce_body_spec(b) for b in extra_bodies)
    if extra_stations:
        stations.extend(coerce_station_spec(s) for s in extra_stations)
    return CelestialCatalogue(
        version=CATALOGUE_VERSION_CERES,
        epoch_utc="2026-01-01T00:00:00Z",
        validity_start_ns=-span_ns,
        validity_end_ns=span_ns,
        bodies=bodies,
        stations=stations,
    )


CATALOGUE_VERSION_CERES = "pu-sol-ceres-v1"
CATALOGUE_VERSION_SOL = "pu-sol-system-v1"

SOL_REQUIRED_REGIONS: tuple[str, ...] = (
    "mercury_venus",
    "earth_luna",
    "mars",
    "belt",
    "jupiter",
    "saturn",
    "uranus",
    "neptune",
    "pluto_outer",
)


def _coerce_elements(raw: OrbitalElements | dict[str, Any] | None) -> OrbitalElements | None:
    if raw is None or isinstance(raw, OrbitalElements):
        return raw
    return OrbitalElements(
        a_m=float(raw["a_m"]),
        e=float(raw.get("e", 0.0)),
        i_rad=float(raw.get("i_rad", 0.0)),
        raan_rad=float(raw.get("raan_rad", 0.0)),
        argp_rad=float(raw.get("argp_rad", 0.0)),
        m0_rad=float(raw.get("m0_rad", 0.0)),
        epoch_ns=int(raw.get("epoch_ns", 0)),
    )


def coerce_body_spec(raw: BodySpec | dict[str, Any]) -> BodySpec:
    if isinstance(raw, BodySpec):
        return raw
    pole_raw = raw.get("pole_axis_icrf", (0.0, 0.0, 1.0))
    return BodySpec(
        body_id=str(raw["body_id"]),
        name=str(raw["name"]),
        kind=str(raw.get("kind", "ASTEROID")),
        parent_id=str(raw["parent_id"]) if raw.get("parent_id") is not None else None,
        gm_m3_s2=float(raw["gm_m3_s2"]),
        radius_m=float(raw["radius_m"]),
        spin_rate_rad_s=float(raw.get("spin_rate_rad_s", 0.0)),
        pole_axis_icrf=(float(pole_raw[0]), float(pole_raw[1]), float(pole_raw[2])),
        prime_meridian_rad=float(raw.get("prime_meridian_rad", 0.0)),
        elements=_coerce_elements(raw.get("elements")),
        citation=str(raw.get("citation", "")),
        region_id=str(raw.get("region_id", "")),
        reference_frame=str(raw.get("reference_frame", "")),
        designation=str(raw.get("designation", "")),
        moon_class=str(raw.get("moon_class", "")),
        provenance=str(raw.get("provenance", "")),
        uncertainty=str(raw.get("uncertainty", "")),
        is_gravity_perturber=bool(raw.get("is_gravity_perturber", True)),
    )


def coerce_station_spec(raw: StationSpec | dict[str, Any]) -> StationSpec:
    if isinstance(raw, StationSpec):
        return raw
    axis_raw = raw.get("spin_axis_local", (0.0, 0.0, 1.0))
    ports = tuple(
        p if isinstance(p, PortSpec) else PortSpec(
            berth_id=str(p["berth_id"]),
            offset_m=(float(p["offset_m"][0]), float(p["offset_m"][1]), float(p["offset_m"][2])),
            approach_axis_local=(
                float(p.get("approach_axis_local", (1.0, 0.0, 0.0))[0]),
                float(p.get("approach_axis_local", (1.0, 0.0, 0.0))[1]),
                float(p.get("approach_axis_local", (1.0, 0.0, 0.0))[2]),
            ),
            capture_radius_m=float(p.get("capture_radius_m", 25.0)),
            max_rel_speed_mps=float(p.get("max_rel_speed_mps", 1.5)),
        )
        for p in (raw.get("ports") or ())
    )
    el = _coerce_elements(raw.get("elements"))
    if el is None:
        raise ValueError(f"missing_station_elements:{raw.get('station_id')}")
    srv_rates = raw.get("service_rates")
    init_stk = raw.get("initial_stocks")
    return StationSpec(
        station_id=str(raw["station_id"]),
        name=str(raw["name"]),
        parent_body_id=str(raw["parent_body_id"]),
        elements=el,
        spin_rate_rad_s=float(raw.get("spin_rate_rad_s", 0.0)),
        spin_axis_local=(float(axis_raw[0]), float(axis_raw[1]), float(axis_raw[2])),
        prime_angle_rad=float(raw.get("prime_angle_rad", 0.0)),
        ports=ports,
        fictional=bool(raw.get("fictional", True)),
        region_id=str(raw.get("region_id", "")),
        archetype=str(raw.get("archetype", "")),
        faction=str(raw.get("faction", "")),
        public_visible=bool(raw.get("public_visible", True)),
        service_rates={str(k): float(v) for k, v in srv_rates.items()} if isinstance(srv_rates, dict) else None,
        initial_stocks={str(k): float(v) for k, v in init_stk.items()} if isinstance(init_stk, dict) else None,
    )


def build_sol_system_catalogue(
    *,
    high_depot_phase_deg: float = 38.9426,
    validity_years: int = 100,
    extra_bodies: list[BodySpec | dict[str, Any]] | None = None,
    extra_stations: list[StationSpec | dict[str, Any]] | None = None,
    include_minor_moons: bool = True,
) -> CelestialCatalogue:
    """Build the validated PU-08/LS-03 offline full Sol catalogue (307 bodies including 293 natural moons across all 8 planets + Pluto)."""
    from .sol_moons_data import CORE_MOON_METADATA, build_sol_additional_moons

    span_ns = int(validity_years * 365.25 * 86400.0 * NS_PER_SECOND)
    bodies: list[BodySpec] = [
        # Root star
        BodySpec(
            body_id="sol", name="Sol", kind="STAR", parent_id=None,
            gm_m3_s2=1.3271244004193938e20, radius_m=695_700_000.0,
            spin_rate_rad_s=TWO_PI / (25.05 * 86400.0),
            citation="IAU 2015 / JPL DE440 nominal solar GM & radius",
            region_id="sol_star", reference_frame=SOL_ICRF,
        ),
        # Region: mercury_venus
        BodySpec(
            body_id="mercury", name="Mercury", kind="PLANET", parent_id="sol",
            gm_m3_s2=2.2031868551e13, radius_m=2_439_700.0,
            spin_rate_rad_s=TWO_PI / (58.6462 * 86400.0),
            elements=OrbitalElements(
                a_m=0.38709893 * AU_M, e=0.20563069, i_rad=math.radians(7.00487),
                raan_rad=math.radians(48.33167), argp_rad=math.radians(29.12478), m0_rad=math.radians(174.7948),
            ),
            citation="JPL DE440 / NASA Mercury Fact Sheet",
            region_id="mercury_venus", reference_frame="BCI:sol",
        ),
        BodySpec(
            body_id="venus", name="Venus", kind="PLANET", parent_id="sol",
            gm_m3_s2=3.24858592e14, radius_m=6_051_800.0,
            spin_rate_rad_s=-TWO_PI / (243.025 * 86400.0),
            elements=OrbitalElements(
                a_m=0.72333199 * AU_M, e=0.00677323, i_rad=math.radians(3.39471),
                raan_rad=math.radians(76.68069), argp_rad=math.radians(54.85229), m0_rad=math.radians(50.4161),
            ),
            citation="JPL DE440 / NASA Venus Fact Sheet",
            region_id="mercury_venus", reference_frame="BCI:sol",
        ),
        # Region: earth_luna
        BodySpec(
            body_id="earth", name="Earth", kind="PLANET", parent_id="sol",
            gm_m3_s2=3.986004418e14, radius_m=6_371_008.4,
            spin_rate_rad_s=7.2921150e-5,
            elements=OrbitalElements(
                a_m=1.00000011 * AU_M, e=0.01671022, i_rad=0.0,
                raan_rad=0.0, argp_rad=math.radians(102.94719), m0_rad=math.radians(100.46435),
            ),
            citation="JPL Standish / IAU J2000 reference",
            region_id="earth_luna", reference_frame="BCI:sol",
        ),
        BodySpec(
            body_id="luna", name="Luna", kind="MOON", parent_id="earth",
            gm_m3_s2=4.9048695e12, radius_m=1_737_400.0,
            spin_rate_rad_s=TWO_PI / (27.321661 * 86400.0),
            elements=OrbitalElements(
                a_m=384_400_000.0, e=0.0549, i_rad=math.radians(5.145),
                raan_rad=math.radians(125.08), argp_rad=math.radians(318.15), m0_rad=math.radians(135.27),
            ),
            citation="NASA Lunar Fact Sheet / JPL DE440",
            region_id="earth_luna", reference_frame="BCI:earth",
        ),
        # Region: mars
        BodySpec(
            body_id="mars", name="Mars", kind="PLANET", parent_id="sol",
            gm_m3_s2=4.282837e13, radius_m=3_389_500.0,
            spin_rate_rad_s=TWO_PI / 88642.6848,
            elements=OrbitalElements(
                a_m=1.52367934 * AU_M, e=0.09341233, i_rad=math.radians(1.85061),
                raan_rad=math.radians(49.57854), argp_rad=math.radians(286.4623), m0_rad=math.radians(19.41248),
            ),
            citation="JPL DE440 Mars reference",
            region_id="mars", reference_frame="BCI:sol",
        ),
        BodySpec(
            body_id="phobos", name="Phobos", kind="MOON", parent_id="mars",
            gm_m3_s2=7.087e5, radius_m=11_266.7,
            spin_rate_rad_s=TWO_PI / (0.31891023 * 86400.0),
            elements=OrbitalElements(
                a_m=9_376_000.0, e=0.0151, i_rad=math.radians(1.093),
                raan_rad=math.radians(169.2), argp_rad=math.radians(150.2), m0_rad=math.radians(42.0),
            ),
            citation="JPL MAR097 / NASA Mars Fact Sheet",
            region_id="mars", reference_frame="BCI:mars",
        ),
        BodySpec(
            body_id="deimos", name="Deimos", kind="MOON", parent_id="mars",
            gm_m3_s2=9.615e4, radius_m=6_200.0,
            spin_rate_rad_s=TWO_PI / (1.263 * 86400.0),
            elements=OrbitalElements(
                a_m=23_463_200.0, e=0.00033, i_rad=math.radians(0.93),
                raan_rad=math.radians(79.4), argp_rad=math.radians(260.7), m0_rad=math.radians(118.0),
            ),
            citation="JPL MAR097 / NASA Mars Fact Sheet",
            region_id="mars", reference_frame="BCI:mars",
        ),
        # Region: belt
        BodySpec(
            body_id="ceres", name="1 Ceres", kind="DWARF_PLANET", parent_id="sol",
            gm_m3_s2=CERES_GM_M3_S2, radius_m=CERES_RADIUS_M,
            spin_rate_rad_s=TWO_PI / CERES_SPIN_PERIOD_S,
            elements=OrbitalElements(
                a_m=2.7675059 * AU_M, e=0.0758227, i_rad=math.radians(10.59339),
                raan_rad=math.radians(80.30553), argp_rad=math.radians(73.59764), m0_rad=math.radians(77.37209),
            ),
            citation="NASA Dawn mission (Park et al. 2016): GM=62.62905 km^3/s^2, R=469.73 km",
            region_id="belt", reference_frame="BCI:sol",
        ),
        BodySpec(
            body_id="pallas", name="2 Pallas", kind="ASTEROID", parent_id="sol",
            gm_m3_s2=1.36e10, radius_m=256_500.0,
            spin_rate_rad_s=TWO_PI / (7.8132 * 3600.0),
            elements=OrbitalElements(
                a_m=2.7716 * AU_M, e=0.2305, i_rad=math.radians(34.837),
                raan_rad=math.radians(173.08), argp_rad=math.radians(310.05), m0_rad=math.radians(248.9),
            ),
            citation="JPL SBDB / Vernazza et al. 2020 (2 Pallas)",
            region_id="belt", reference_frame="BCI:sol",
        ),
        BodySpec(
            body_id="vesta", name="4 Vesta", kind="ASTEROID", parent_id="sol",
            gm_m3_s2=1.728824e10, radius_m=262_700.0,
            spin_rate_rad_s=TWO_PI / (5.3421 * 3600.0),
            elements=OrbitalElements(
                a_m=2.3618 * AU_M, e=0.08874, i_rad=math.radians(7.1404),
                raan_rad=math.radians(103.85), argp_rad=math.radians(151.19), m0_rad=math.radians(95.4),
            ),
            citation="NASA Dawn mission / Russell et al. 2012 (4 Vesta)",
            region_id="belt", reference_frame="BCI:sol",
        ),
        BodySpec(
            body_id="hygiea", name="10 Hygiea", kind="ASTEROID", parent_id="sol",
            gm_m3_s2=5.8e9, radius_m=217_000.0,
            spin_rate_rad_s=TWO_PI / (13.8256 * 3600.0),
            elements=OrbitalElements(
                a_m=3.1415 * AU_M, e=0.1125, i_rad=math.radians(3.831),
                raan_rad=math.radians(283.2), argp_rad=math.radians(312.3), m0_rad=math.radians(161.2),
            ),
            citation="JPL SBDB / Vernazza et al. 2020 (10 Hygiea)",
            region_id="belt", reference_frame="BCI:sol",
        ),
        # Region: jupiter
        BodySpec(
            body_id="jupiter", name="Jupiter", kind="PLANET", parent_id="sol",
            gm_m3_s2=1.26686534e17, radius_m=69_911_000.0,
            spin_rate_rad_s=TWO_PI / (9.9250 * 3600.0),
            elements=OrbitalElements(
                a_m=5.20336301 * AU_M, e=0.04839266, i_rad=math.radians(1.30530),
                raan_rad=math.radians(100.55615), argp_rad=math.radians(274.1977), m0_rad=math.radians(20.0202),
            ),
            citation="JPL DE440 Jupiter reference",
            region_id="jupiter", reference_frame="BCI:sol",
        ),
        BodySpec(
            body_id="io", name="Io", kind="MOON", parent_id="jupiter",
            gm_m3_s2=5.959916e12, radius_m=1_821_600.0,
            spin_rate_rad_s=TWO_PI / (1.769138 * 86400.0),
            elements=OrbitalElements(
                a_m=421_700_000.0, e=0.0041, i_rad=math.radians(0.050),
                raan_rad=math.radians(43.98), argp_rad=math.radians(84.13), m0_rad=math.radians(342.0),
            ),
            citation="JPL JUP365 / NASA Jovian Satellite Fact Sheet",
            region_id="jupiter", reference_frame="BCI:jupiter",
        ),
        BodySpec(
            body_id="europa", name="Europa", kind="MOON", parent_id="jupiter",
            gm_m3_s2=3.202739e12, radius_m=1_560_800.0,
            spin_rate_rad_s=TWO_PI / (3.551181 * 86400.0),
            elements=OrbitalElements(
                a_m=671_034_000.0, e=0.0094, i_rad=math.radians(0.470),
                raan_rad=math.radians(219.11), argp_rad=math.radians(88.97), m0_rad=math.radians(171.0),
            ),
            citation="JPL JUP365 / NASA Jovian Satellite Fact Sheet",
            region_id="jupiter", reference_frame="BCI:jupiter",
        ),
        BodySpec(
            body_id="ganymede", name="Ganymede", kind="MOON", parent_id="jupiter",
            gm_m3_s2=9.887834e12, radius_m=2_634_100.0,
            spin_rate_rad_s=TWO_PI / (7.154553 * 86400.0),
            elements=OrbitalElements(
                a_m=1_070_412_000.0, e=0.0013, i_rad=math.radians(0.204),
                raan_rad=math.radians(63.55), argp_rad=math.radians(192.42), m0_rad=math.radians(317.5),
            ),
            citation="JPL JUP365 / NASA Jovian Satellite Fact Sheet",
            region_id="jupiter", reference_frame="BCI:jupiter",
        ),
        BodySpec(
            body_id="callisto", name="Callisto", kind="MOON", parent_id="jupiter",
            gm_m3_s2=7.179289e12, radius_m=2_410_300.0,
            spin_rate_rad_s=TWO_PI / (16.689018 * 86400.0),
            elements=OrbitalElements(
                a_m=1_882_709_000.0, e=0.0074, i_rad=math.radians(0.192),
                raan_rad=math.radians(298.85), argp_rad=math.radians(52.64), m0_rad=math.radians(181.4),
            ),
            citation="JPL JUP365 / NASA Jovian Satellite Fact Sheet",
            region_id="jupiter", reference_frame="BCI:jupiter",
        ),
        # Region: saturn
        BodySpec(
            body_id="saturn", name="Saturn", kind="PLANET", parent_id="sol",
            gm_m3_s2=3.7931187e16, radius_m=58_232_000.0,
            spin_rate_rad_s=TWO_PI / (10.656 * 3600.0),
            elements=OrbitalElements(
                a_m=9.53707032 * AU_M, e=0.05415060, i_rad=math.radians(2.48446),
                raan_rad=math.radians(113.71504), argp_rad=math.radians(338.7169), m0_rad=math.radians(317.0207),
            ),
            citation="JPL DE440 / NASA Saturn Fact Sheet",
            region_id="saturn", reference_frame="BCI:sol",
        ),
        BodySpec(
            body_id="enceladus", name="Enceladus", kind="MOON", parent_id="saturn",
            gm_m3_s2=7.211e9, radius_m=252_100.0,
            spin_rate_rad_s=TWO_PI / (1.370218 * 86400.0),
            elements=OrbitalElements(
                a_m=237_948_000.0, e=0.0047, i_rad=math.radians(0.019),
                raan_rad=math.radians(169.5), argp_rad=0.0, m0_rad=math.radians(200.0),
            ),
            citation="JPL SAT427 / Jacobson et al. (Enceladus)",
            region_id="saturn", reference_frame="BCI:saturn",
        ),
        BodySpec(
            body_id="rhea", name="Rhea", kind="MOON", parent_id="saturn",
            gm_m3_s2=1.5394e11, radius_m=763_800.0,
            spin_rate_rad_s=TWO_PI / (4.518212 * 86400.0),
            elements=OrbitalElements(
                a_m=527_108_000.0, e=0.00126, i_rad=math.radians(0.345),
                raan_rad=math.radians(351.0), argp_rad=math.radians(241.0), m0_rad=math.radians(54.0),
            ),
            citation="JPL SAT427 / NASA Saturnian Satellite Fact Sheet",
            region_id="saturn", reference_frame="BCI:saturn",
        ),
        BodySpec(
            body_id="titan", name="Titan", kind="MOON", parent_id="saturn",
            gm_m3_s2=8.978138e12, radius_m=2_574_730.0,
            spin_rate_rad_s=TWO_PI / (15.945 * 86400.0),
            elements=OrbitalElements(
                a_m=1_221_870_000.0, e=0.0288, i_rad=math.radians(0.34854),
                raan_rad=math.radians(28.06), argp_rad=math.radians(180.53), m0_rad=math.radians(163.3),
            ),
            citation="JPL SAT427 / NASA Saturnian Satellite Fact Sheet",
            region_id="saturn", reference_frame="BCI:saturn",
        ),
        BodySpec(
            body_id="iapetus", name="Iapetus", kind="MOON", parent_id="saturn",
            gm_m3_s2=1.2050e11, radius_m=734_500.0,
            spin_rate_rad_s=TWO_PI / (79.3215 * 86400.0),
            elements=OrbitalElements(
                a_m=3_560_820_000.0, e=0.0286, i_rad=math.radians(15.47),
                raan_rad=math.radians(81.1), argp_rad=math.radians(271.6), m0_rad=math.radians(310.0),
            ),
            citation="JPL SAT427 / NASA Saturnian Satellite Fact Sheet",
            region_id="saturn", reference_frame="BCI:saturn",
        ),
        # Region: uranus
        BodySpec(
            body_id="uranus", name="Uranus", kind="PLANET", parent_id="sol",
            gm_m3_s2=5.793939e15, radius_m=25_362_000.0,
            spin_rate_rad_s=-TWO_PI / (17.24 * 3600.0),
            elements=OrbitalElements(
                a_m=19.19126393 * AU_M, e=0.04716771, i_rad=math.radians(0.76986),
                raan_rad=math.radians(74.22988), argp_rad=math.radians(96.73436), m0_rad=math.radians(142.5905),
            ),
            citation="JPL DE440 / NASA Uranus Fact Sheet",
            region_id="uranus", reference_frame="BCI:sol",
        ),
        BodySpec(
            body_id="miranda", name="Miranda", kind="MOON", parent_id="uranus",
            gm_m3_s2=4.4e9, radius_m=235_800.0,
            spin_rate_rad_s=TWO_PI / (1.413479 * 86400.0),
            elements=OrbitalElements(
                a_m=129_390_000.0, e=0.0013, i_rad=math.radians(4.232),
                raan_rad=math.radians(326.4), argp_rad=math.radians(68.3), m0_rad=math.radians(311.3),
            ),
            citation="JPL URA111 / NASA Uranian Satellite Fact Sheet",
            region_id="uranus", reference_frame="BCI:uranus",
        ),
        BodySpec(
            body_id="ariel", name="Ariel", kind="MOON", parent_id="uranus",
            gm_m3_s2=8.64e10, radius_m=578_900.0,
            spin_rate_rad_s=TWO_PI / (2.520 * 86400.0),
            elements=OrbitalElements(
                a_m=191_020_000.0, e=0.0012, i_rad=math.radians(0.260),
                raan_rad=math.radians(22.4), argp_rad=math.radians(115.3), m0_rad=math.radians(156.2),
            ),
            citation="JPL URA111 / NASA Uranian Satellite Fact Sheet",
            region_id="uranus", reference_frame="BCI:uranus",
        ),
        BodySpec(
            body_id="umbriel", name="Umbriel", kind="MOON", parent_id="uranus",
            gm_m3_s2=8.15e10, radius_m=584_700.0,
            spin_rate_rad_s=TWO_PI / (4.144 * 86400.0),
            elements=OrbitalElements(
                a_m=266_000_000.0, e=0.0039, i_rad=math.radians(0.128),
                raan_rad=math.radians(33.5), argp_rad=math.radians(84.7), m0_rad=math.radians(12.7),
            ),
            citation="JPL URA111 / NASA Uranian Satellite Fact Sheet",
            region_id="uranus", reference_frame="BCI:uranus",
        ),
        BodySpec(
            body_id="titania", name="Titania", kind="MOON", parent_id="uranus",
            gm_m3_s2=2.282e11, radius_m=788_400.0,
            spin_rate_rad_s=TWO_PI / (8.706234 * 86400.0),
            elements=OrbitalElements(
                a_m=435_910_000.0, e=0.0011, i_rad=math.radians(0.340),
                raan_rad=math.radians(99.8), argp_rad=math.radians(284.4), m0_rad=math.radians(24.6),
            ),
            citation="JPL URA111 / NASA Uranian Satellite Fact Sheet",
            region_id="uranus", reference_frame="BCI:uranus",
        ),
        BodySpec(
            body_id="oberon", name="Oberon", kind="MOON", parent_id="uranus",
            gm_m3_s2=1.924e11, radius_m=761_400.0,
            spin_rate_rad_s=TWO_PI / (13.463234 * 86400.0),
            elements=OrbitalElements(
                a_m=583_520_000.0, e=0.0014, i_rad=math.radians(0.058),
                raan_rad=math.radians(279.8), argp_rad=math.radians(104.4), m0_rad=math.radians(283.1),
            ),
            citation="JPL URA111 / NASA Uranian Satellite Fact Sheet",
            region_id="uranus", reference_frame="BCI:uranus",
        ),
        # Region: neptune
        BodySpec(
            body_id="neptune", name="Neptune", kind="PLANET", parent_id="sol",
            gm_m3_s2=6.836529e15, radius_m=24_622_000.0,
            spin_rate_rad_s=TWO_PI / (16.11 * 3600.0),
            elements=OrbitalElements(
                a_m=30.06896348 * AU_M, e=0.00858587, i_rad=math.radians(1.76917),
                raan_rad=math.radians(131.72169), argp_rad=math.radians(273.24966), m0_rad=math.radians(259.90868),
            ),
            citation="JPL DE440 / NASA Neptune Fact Sheet",
            region_id="neptune", reference_frame="BCI:sol",
        ),
        BodySpec(
            body_id="triton", name="Triton", kind="MOON", parent_id="neptune",
            gm_m3_s2=1.4276e12, radius_m=1_353_400.0,
            spin_rate_rad_s=-TWO_PI / (5.876854 * 86400.0),
            elements=OrbitalElements(
                a_m=354_759_000.0, e=0.000016, i_rad=math.radians(156.885),
                raan_rad=math.radians(177.6), argp_rad=math.radians(220.5), m0_rad=math.radians(264.0),
            ),
            citation="JPL NEP097 / NASA Neptunian Satellite Fact Sheet",
            region_id="neptune", reference_frame="BCI:neptune",
        ),
        # Region: pluto_outer
        BodySpec(
            body_id="pluto", name="134340 Pluto", kind="DWARF_PLANET", parent_id="sol",
            gm_m3_s2=8.696e11, radius_m=1_188_300.0,
            spin_rate_rad_s=-TWO_PI / (6.38723 * 86400.0),
            elements=OrbitalElements(
                a_m=39.48168677 * AU_M, e=0.24880766, i_rad=math.radians(17.14175),
                raan_rad=math.radians(110.30347), argp_rad=math.radians(113.76329), m0_rad=math.radians(14.86205),
            ),
            citation="NASA New Horizons / JPL PLU058",
            region_id="pluto_outer", reference_frame="BCI:sol",
        ),
        BodySpec(
            body_id="charon", name="Charon", kind="MOON", parent_id="pluto",
            gm_m3_s2=1.058e11, radius_m=606_000.0,
            spin_rate_rad_s=-TWO_PI / (6.38723 * 86400.0),
            elements=OrbitalElements(
                a_m=19_591_400.0, e=0.00005, i_rad=math.radians(0.080),
                raan_rad=math.radians(223.046), argp_rad=math.radians(157.0), m0_rad=math.radians(90.0),
            ),
            citation="NASA New Horizons / JPL PLU058",
            region_id="pluto_outer", reference_frame="BCI:pluto",
        ),
    ]

    def _ports_pair(a: str, b: str, d: float = 95.0) -> tuple[PortSpec, PortSpec]:
        return (
            PortSpec(berth_id=a, offset_m=(d, 0.0, 0.0), approach_axis_local=(1.0, 0.0, 0.0)),
            PortSpec(berth_id=b, offset_m=(-d, 0.0, 0.0), approach_axis_local=(-1.0, 0.0, 0.0)),
        )

    stations: list[StationSpec] = [
        # Mercury & Venus region
        StationSpec(
            station_id="mercury_solar_foundry", name="Mercury Solar Foundry", parent_body_id="mercury",
            elements=OrbitalElements(a_m=3_200_000.0, m0_rad=math.radians(15.0)),
            spin_rate_rad_s=0.025, ports=_ports_pair("solar_collar", "foundry_slip", 110.0),
            region_id="mercury_venus", archetype="SOLAR_INDUSTRIAL", faction="HELIOS_SMELTING",
            service_rates={"refuel_main": 18.0, "refuel_rcs": 6.0, "repair_hull": 0.4},
        ),
        StationSpec(
            station_id="mercury_hermes_relay", name="Hermes Perihelion Relay", parent_body_id="mercury",
            elements=OrbitalElements(a_m=4_400_000.0, m0_rad=math.radians(145.0)),
            spin_rate_rad_s=0.02, ports=_ports_pair("relay_east", "relay_west", 85.0),
            region_id="mercury_venus", archetype="LOGISTICS_RELAY", faction="INNER_TRANSIT",
            service_rates={"refuel_main": 15.0, "refuel_rcs": 5.0, "repair_hull": 0.3},
        ),
        StationSpec(
            station_id="venus_cloud_logistics", name="Venus Orbital Logistics", parent_body_id="venus",
            elements=OrbitalElements(a_m=7_600_000.0, m0_rad=math.radians(60.0)),
            spin_rate_rad_s=0.022, ports=_ports_pair("cloud_dock", "cargo_slip", 105.0),
            region_id="mercury_venus", archetype="ORBITAL_LOGISTICS", faction="CYTHEREA_GUILDS",
            service_rates={"refuel_main": 22.0, "refuel_rcs": 7.0, "repair_hull": 0.5},
        ),
        # Earth / Luna region
        StationSpec(
            station_id="earth_leo_gateway", name="Terra Low Gateway", parent_body_id="earth",
            elements=OrbitalElements(a_m=7_000_000.0, m0_rad=math.radians(20.0)),
            spin_rate_rad_s=0.018, ports=_ports_pair("passenger_ring_a", "transit_dock_b", 120.0),
            region_id="earth_luna", archetype="PASSENGER_HUB", faction="UN_TERRAN_AUTHORITY",
            service_rates={"refuel_main": 30.0, "refuel_rcs": 10.0, "repair_hull": 0.8},
        ),
        StationSpec(
            station_id="earth_meo_drydock", name="Terra High Drydock", parent_body_id="earth",
            elements=OrbitalElements(a_m=8_400_000.0, m0_rad=math.radians(82.0)),
            spin_rate_rad_s=0.015, ports=_ports_pair("gantry_north", "drydock_south", 140.0),
            region_id="earth_luna", archetype="DRYDOCK_MFG", faction="ORBITAL_WORKS",
            service_rates={"refuel_main": 28.0, "refuel_rcs": 9.0, "repair_hull": 1.2},
        ),
        StationSpec(
            station_id="luna_shackleton_orbital", name="Luna Shackleton Hub", parent_body_id="luna",
            elements=OrbitalElements(a_m=2_400_000.0, m0_rad=math.radians(110.0)),
            spin_rate_rad_s=0.03, ports=_ports_pair("lunex_berth_1", "medical_quay", 95.0),
            region_id="earth_luna", archetype="MEDICAL_EXPORT_HUB", faction="LUNAR_FREEPORT",
            service_rates={"refuel_main": 24.0, "refuel_rcs": 8.0, "repair_hull": 0.6},
        ),
        # Mars region
        StationSpec(
            station_id="mars_ares_hub", name="Ares Orbital Hub", parent_body_id="mars",
            elements=OrbitalElements(a_m=4_200_000.0, m0_rad=math.radians(30.0)),
            spin_rate_rad_s=0.025, ports=_ports_pair("ares_prime", "fleet_tender", 115.0),
            region_id="mars", archetype="CIVIL_MILITARY_HUB", faction="MARS_CONGRESSIONAL",
            service_rates={"refuel_main": 26.0, "refuel_rcs": 8.5, "repair_hull": 0.9},
        ),
        StationSpec(
            station_id="mars_sync_yard", name="Syrtis Orbit Yard", parent_body_id="mars",
            elements=OrbitalElements(a_m=5_800_000.0, m0_rad=math.radians(95.0)),
            spin_rate_rad_s=0.02, ports=_ports_pair("syrtis_slip", "berth_alpha", 110.0),
            region_id="mars", archetype="ORBITAL_DEPOT", faction="MARS_CONGRESSIONAL",
            service_rates={"refuel_main": 20.0, "refuel_rcs": 7.0, "repair_hull": 0.6},
        ),
        StationSpec(
            station_id="phobos_ore_depot", name="Phobos Volatile Depot", parent_body_id="phobos",
            elements=OrbitalElements(a_m=15_000.0, m0_rad=math.radians(15.0)),
            spin_rate_rad_s=0.04, ports=_ports_pair("tether_clamp", "ore_barge_slip", 60.0),
            region_id="mars", archetype="VOLATILE_DEPOT", faction="MARTIAN_MINERS",
            service_rates={"refuel_main": 25.0, "refuel_rcs": 8.0, "repair_hull": 0.4},
        ),
        StationSpec(
            station_id="deimos_sensor_outpost", name="Deimos Relay Outpost", parent_body_id="deimos",
            elements=OrbitalElements(a_m=12_000.0, m0_rad=math.radians(200.0)),
            spin_rate_rad_s=0.035, ports=_ports_pair("relay_collar", "recon_pad", 55.0),
            region_id="mars", archetype="RELAY_DEPOT", faction="MARS_CONGRESSIONAL",
            service_rates={"refuel_main": 14.0, "refuel_rcs": 5.0, "repair_hull": 0.35},
        ),
        # Asteroid Belt region (preserving Ceres Low & High Depots!)
        StationSpec(
            station_id="ceres_low_depot", name="Ceres Low Depot", parent_body_id="ceres",
            elements=OrbitalElements(a_m=CERES_LOW_DEPOT_RADIUS_M, m0_rad=0.0),
            spin_rate_rad_s=0.04, ports=_ports_pair("berth_alpha", "berth_beta", 80.0),
            region_id="belt", archetype="COMMERCIAL_HUB", faction="BELT_COMMONWEALTH",
            service_rates={"refuel_main": 25.0, "refuel_rcs": 8.0, "repair_hull": 0.7},
        ),
        StationSpec(
            station_id="ceres_high_depot", name="Ceres High Depot", parent_body_id="ceres",
            elements=OrbitalElements(a_m=CERES_HIGH_DEPOT_RADIUS_M, m0_rad=math.radians(high_depot_phase_deg)),
            spin_rate_rad_s=0.03, ports=_ports_pair("berth_alpha", "berth_beta", 90.0),
            region_id="belt", archetype="LOGISTICS_DEPOT", faction="BELT_COMMONWEALTH",
            service_rates={"refuel_main": 22.0, "refuel_rcs": 7.5, "repair_hull": 0.6},
        ),
        StationSpec(
            station_id="pallas_refinery", name="Pallas Ore Refinery", parent_body_id="pallas",
            elements=OrbitalElements(a_m=420_000.0, m0_rad=math.radians(55.0)),
            spin_rate_rad_s=0.03, ports=_ports_pair("ore_slip_01", "slag_collar", 95.0),
            region_id="belt", archetype="REFINERY", faction="BELT_EXTRACTORS",
            service_rates={"refuel_main": 24.0, "refuel_rcs": 7.0, "repair_hull": 0.55},
        ),
        StationSpec(
            station_id="vesta_salvage_yard", name="Vesta Salvage Yard", parent_body_id="vesta",
            elements=OrbitalElements(a_m=450_000.0, m0_rad=math.radians(170.0)),
            spin_rate_rad_s=0.028, ports=_ports_pair("breaker_slip", "parts_dock", 100.0),
            region_id="belt", archetype="SALVAGE_YARD", faction="VESTA_BREAKERS",
            service_rates={"refuel_main": 18.0, "refuel_rcs": 6.5, "repair_hull": 1.1},
        ),
        StationSpec(
            station_id="hygiea_shipyard", name="Tycho-Hygiea Shipyard", parent_body_id="hygiea",
            elements=OrbitalElements(a_m=400_000.0, m0_rad=math.radians(295.0)),
            spin_rate_rad_s=0.016, ports=_ports_pair("slipway_alpha", "outfitting_quay", 130.0),
            region_id="belt", archetype="SHIPYARD", faction="TYCHO_ENGINEERING",
            service_rates={"refuel_main": 28.0, "refuel_rcs": 9.0, "repair_hull": 1.4},
        ),
        # Jupiter region
        StationSpec(
            station_id="jupiter_halo_depot", name="Jovian Halo Fuel Depot", parent_body_id="jupiter",
            elements=OrbitalElements(a_m=140_000_000.0, m0_rad=math.radians(40.0)),
            spin_rate_rad_s=0.018, ports=_ports_pair("he3_skimmer_dock", "volatile_slip", 115.0),
            region_id="jupiter", archetype="FUEL_HARVESTER", faction="JOVIAN_COLLECTIVE",
            service_rates={"refuel_main": 32.0, "refuel_rcs": 10.0, "repair_hull": 0.5},
        ),
        StationSpec(
            station_id="io_flux_observatory", name="Io Plasma Observatory", parent_body_id="io",
            elements=OrbitalElements(a_m=2_600_000.0, m0_rad=math.radians(85.0)),
            spin_rate_rad_s=0.03, ports=_ports_pair("flux_collar", "sulfur_quay", 85.0),
            region_id="jupiter", archetype="RESEARCH_OUTPOST", faction="JOVIAN_SCIENCE",
            service_rates={"refuel_main": 14.0, "refuel_rcs": 5.0, "repair_hull": 0.4},
        ),
        StationSpec(
            station_id="europa_volatiles_rig", name="Europa Cryo Volatiles", parent_body_id="europa",
            elements=OrbitalElements(a_m=2_200_000.0, m0_rad=math.radians(150.0)),
            spin_rate_rad_s=0.025, ports=_ports_pair("cryo_berth_1", "ice_hopper_dock", 95.0),
            region_id="jupiter", archetype="VOLATILE_PRODUCER", faction="JOVIAN_COLLECTIVE",
            service_rates={"refuel_main": 26.0, "refuel_rcs": 9.0, "repair_hull": 0.5},
        ),
        StationSpec(
            station_id="ganymede_central_station", name="Ganymede Central Port", parent_body_id="ganymede",
            elements=OrbitalElements(a_m=3_400_000.0, m0_rad=math.radians(25.0)),
            spin_rate_rad_s=0.02, ports=_ports_pair("ganymede_gate", "freight_pier_b", 125.0),
            region_id="jupiter", archetype="REGIONAL_HUB", faction="JOVIAN_COLLECTIVE",
            service_rates={"refuel_main": 30.0, "refuel_rcs": 10.0, "repair_hull": 0.9},
        ),
        StationSpec(
            station_id="ganymede_drydock_outer", name="Ganymede Outer Yard", parent_body_id="ganymede",
            elements=OrbitalElements(a_m=4_800_000.0, m0_rad=math.radians(102.0)),
            spin_rate_rad_s=0.02, ports=_ports_pair("outer_slip", "berth_alpha", 110.0),
            region_id="jupiter", archetype="FREIGHT_DEPOT", faction="JOVIAN_COLLECTIVE",
            service_rates={"refuel_main": 22.0, "refuel_rcs": 7.0, "repair_hull": 0.8},
        ),
        StationSpec(
            station_id="callisto_outer_port", name="Callisto Frontier Port", parent_body_id="callisto",
            elements=OrbitalElements(a_m=3_200_000.0, m0_rad=math.radians(235.0)),
            spin_rate_rad_s=0.022, ports=_ports_pair("callisto_east", "rescue_quay", 100.0),
            region_id="jupiter", archetype="EXPLORATION_BASE", faction="OUTER_SURVEY",
            service_rates={"refuel_main": 20.0, "refuel_rcs": 6.5, "repair_hull": 0.6},
        ),
        # Saturn region
        StationSpec(
            station_id="titan_industrial_hub", name="Titan Industrial Ring", parent_body_id="titan",
            elements=OrbitalElements(a_m=3_500_000.0, m0_rad=math.radians(48.0)),
            spin_rate_rad_s=0.02, ports=_ports_pair("methane_dock", "foundry_quay", 120.0),
            region_id="saturn", archetype="INDUSTRIAL_HUB", faction="SATURN_SYNDICATE",
            service_rates={"refuel_main": 32.0, "refuel_rcs": 10.0, "repair_hull": 1.0},
        ),
        StationSpec(
            station_id="titan_high_refinery", name="Titan High Refinery", parent_body_id="titan",
            elements=OrbitalElements(a_m=5_000_000.0, m0_rad=math.radians(130.0)),
            spin_rate_rad_s=0.018, ports=_ports_pair("polymer_collar", "tanker_berth", 105.0),
            region_id="saturn", archetype="PETROCHEM_REFINERY", faction="SATURN_SYNDICATE",
            service_rates={"refuel_main": 26.0, "refuel_rcs": 8.0, "repair_hull": 0.65},
        ),
        StationSpec(
            station_id="enceladus_plume_harvest", name="Enceladus Ice Harvester", parent_body_id="enceladus",
            elements=OrbitalElements(a_m=420_000.0, m0_rad=math.radians(72.0)),
            spin_rate_rad_s=0.032, ports=_ports_pair("plume_dock", "o2_tanker_slip", 80.0),
            region_id="saturn", archetype="WATER_HARVESTER", faction="SATURN_SYNDICATE",
            service_rates={"refuel_main": 28.0, "refuel_rcs": 9.5, "repair_hull": 0.45},
        ),
        StationSpec(
            station_id="rhea_research_ring", name="Rhea Long-Haul Ring", parent_body_id="rhea",
            elements=OrbitalElements(a_m=1_150_000.0, m0_rad=math.radians(190.0)),
            spin_rate_rad_s=0.024, ports=_ports_pair("ring_alpha", "science_arm", 95.0),
            region_id="saturn", archetype="RESEARCH_TRADE", faction="CASSINI_ACADEMIC",
            service_rates={"refuel_main": 18.0, "refuel_rcs": 6.0, "repair_hull": 0.55},
        ),
        StationSpec(
            station_id="iapetus_long_haul_gate", name="Iapetus Outer Gate", parent_body_id="iapetus",
            elements=OrbitalElements(a_m=1_100_000.0, m0_rad=math.radians(305.0)),
            spin_rate_rad_s=0.02, ports=_ports_pair("outer_gate_1", "fuel_bunker_2", 100.0),
            region_id="saturn", archetype="DEEP_TRADE_RELAY", faction="SATURN_SYNDICATE",
            service_rates={"refuel_main": 22.0, "refuel_rcs": 7.0, "repair_hull": 0.5},
        ),
        # Uranus region
        StationSpec(
            station_id="titania_volatiles_outpost", name="Titania Volatiles Outpost", parent_body_id="titania",
            elements=OrbitalElements(a_m=1_200_000.0, m0_rad=math.radians(32.0)),
            spin_rate_rad_s=0.025, ports=_ports_pair("ice_collar_north", "research_dock", 90.0),
            region_id="uranus", archetype="ICE_OUTPOST", faction="URANIAN_PIONEERS",
            service_rates={"refuel_main": 20.0, "refuel_rcs": 6.5, "repair_hull": 0.5},
        ),
        StationSpec(
            station_id="titania_high_depot", name="Titania Cryo Resupply", parent_body_id="titania",
            elements=OrbitalElements(a_m=1_800_000.0, m0_rad=math.radians(118.0)),
            spin_rate_rad_s=0.022, ports=_ports_pair("cryo_slip_a", "resupply_b", 85.0),
            region_id="uranus", archetype="RESUPPLY_DEPOT", faction="URANIAN_PIONEERS",
            service_rates={"refuel_main": 18.0, "refuel_rcs": 6.0, "repair_hull": 0.45},
        ),
        StationSpec(
            station_id="oberon_resupply_depot", name="Oberon Outer Depot", parent_body_id="oberon",
            elements=OrbitalElements(a_m=1_150_000.0, m0_rad=math.radians(210.0)),
            spin_rate_rad_s=0.022, ports=_ports_pair("oberon_dock", "tanker_quay", 85.0),
            region_id="uranus", archetype="RESUPPLY_DEPOT", faction="URANIAN_PIONEERS",
            service_rates={"refuel_main": 16.0, "refuel_rcs": 5.5, "repair_hull": 0.4},
        ),
        StationSpec(
            station_id="ariel_research_station", name="Ariel Rift Observatory", parent_body_id="ariel",
            elements=OrbitalElements(a_m=920_000.0, m0_rad=math.radians(164.0)),
            spin_rate_rad_s=0.026, ports=_ports_pair("rift_collar", "lab_berth", 80.0),
            region_id="uranus", archetype="RESEARCH_OUTPOST", faction="OUTER_SURVEY",
            service_rates={"refuel_main": 14.0, "refuel_rcs": 5.0, "repair_hull": 0.35},
        ),
        # Neptune region
        StationSpec(
            station_id="triton_frontier_base", name="Triton Frontier Base", parent_body_id="triton",
            elements=OrbitalElements(a_m=2_000_000.0, m0_rad=math.radians(40.0)),
            spin_rate_rad_s=0.024, ports=_ports_pair("nitrogen_wharf", "rescue_bay", 95.0),
            region_id="neptune", archetype="FRONTIER_STATION", faction="NEPTUNE_WATCH",
            service_rates={"refuel_main": 20.0, "refuel_rcs": 7.0, "repair_hull": 0.6},
        ),
        StationSpec(
            station_id="triton_rescue_depot", name="Triton Rescue & Fuel", parent_body_id="triton",
            elements=OrbitalElements(a_m=3_000_000.0, m0_rad=math.radians(140.0)),
            spin_rate_rad_s=0.02, ports=_ports_pair("beacon_collar", "tender_slip", 90.0),
            region_id="neptune", archetype="RESCUE_DEPOT", faction="NEPTUNE_WATCH",
            service_rates={"refuel_main": 18.0, "refuel_rcs": 6.5, "repair_hull": 0.7},
        ),
        # Pluto / Outer Kuiper region
        StationSpec(
            station_id="pluto_styx_relay", name="Styx Outer Relay", parent_body_id="pluto",
            elements=OrbitalElements(a_m=1_800_000.0, m0_rad=math.radians(25.0)),
            spin_rate_rad_s=0.02, ports=_ports_pair("kuiper_collar", "deep_telemetry_dock", 90.0),
            region_id="pluto_outer", archetype="RELAY_RESEARCH", faction="KUIPER_CARTOGRAPHY",
            service_rates={"refuel_main": 16.0, "refuel_rcs": 6.0, "repair_hull": 0.5},
        ),
        StationSpec(
            station_id="pluto_outer_archive", name="Tombaugh Deep Depot", parent_body_id="pluto",
            elements=OrbitalElements(a_m=2_800_000.0, m0_rad=math.radians(132.0)),
            spin_rate_rad_s=0.018, ports=_ports_pair("archive_quay", "long_haul_slip", 95.0),
            region_id="pluto_outer", archetype="FRONTIER_DEPOT", faction="KUIPER_CARTOGRAPHY",
            service_rates={"refuel_main": 15.0, "refuel_rcs": 5.5, "repair_hull": 0.45},
        ),
        StationSpec(
            station_id="charon_frontier_depot", name="Charon Canyon Depot", parent_body_id="charon",
            elements=OrbitalElements(a_m=1_050_000.0, m0_rad=math.radians(250.0)),
            spin_rate_rad_s=0.022, ports=_ports_pair("mordor_slip", "pellet_bunker", 85.0),
            region_id="pluto_outer", archetype="DEEP_FRONTIER_DEPOT", faction="KUIPER_CARTOGRAPHY",
            service_rates={"refuel_main": 16.0, "refuel_rcs": 5.0, "repair_hull": 0.5},
        ),
    ]
    # Attach versioned designation/class/provenance/uncertainty to the 18 core moons (preserving exact IDs & orbital physics)
    enriched_bodies: list[BodySpec] = []
    for b in bodies:
        meta = CORE_MOON_METADATA.get(b.body_id)
        if meta is not None:
            enriched_bodies.append(
                BodySpec(
                    body_id=b.body_id,
                    name=b.name,
                    kind=b.kind,
                    parent_id=b.parent_id,
                    gm_m3_s2=b.gm_m3_s2,
                    radius_m=b.radius_m,
                    spin_rate_rad_s=b.spin_rate_rad_s,
                    pole_axis_icrf=b.pole_axis_icrf,
                    prime_meridian_rad=b.prime_meridian_rad,
                    elements=b.elements,
                    citation=b.citation,
                    region_id=b.region_id,
                    reference_frame=b.reference_frame,
                    designation=meta["designation"],
                    moon_class=meta["moon_class"],
                    provenance=meta["provenance"],
                    uncertainty=meta["uncertainty"],
                    is_gravity_perturber=True,
                )
            )
        else:
            enriched_bodies.append(b)
    bodies = enriched_bodies
    if include_minor_moons:
        existing_ids = {b.body_id for b in bodies}
        for mb in build_sol_additional_moons():
            if mb.body_id not in existing_ids:
                bodies.append(mb)
                existing_ids.add(mb.body_id)
    if extra_bodies:
        bodies.extend(coerce_body_spec(b) for b in extra_bodies)
    if extra_stations:
        stations.extend(coerce_station_spec(s) for s in extra_stations)
    return CelestialCatalogue(
        version=CATALOGUE_VERSION_SOL,
        epoch_utc="2026-01-01T00:00:00Z",
        validity_start_ns=-span_ns,
        validity_end_ns=span_ns,
        bodies=bodies,
        stations=stations,
    )


def build_catalogue_params(
    *,
    version: str = CATALOGUE_VERSION_CERES,
    high_depot_phase_deg: float = 38.9426,
    validity_years: int = 100,
    extra_bodies: list[BodySpec | dict[str, Any]] | None = None,
    extra_stations: list[StationSpec | dict[str, Any]] | None = None,
    custom_manifest: dict[str, Any] | None = None,
    content_dir: str | Any | None = None,
) -> dict[str, Any]:
    """Build deterministic config payload for pinning a versioned or custom catalogue into DB config."""
    ver = str(version).strip()
    if ver.lower() == "sol":
        ver = CATALOGUE_VERSION_SOL
    elif ver.lower() == "ceres":
        ver = CATALOGUE_VERSION_CERES
    out: dict[str, Any] = {
        "version": ver,
        "high_depot_phase_deg": float(high_depot_phase_deg),
        "validity_years": int(validity_years),
    }
    if extra_bodies:
        out["extra_bodies"] = [b.to_dict() if isinstance(b, BodySpec) else dict(b) for b in extra_bodies]
    if extra_stations:
        out["extra_stations"] = [s.to_dict() if isinstance(s, StationSpec) else dict(s) for s in extra_stations]
    if custom_manifest is not None:
        out["custom_manifest"] = json.loads(json.dumps(custom_manifest))
    elif ver not in (CATALOGUE_VERSION_CERES, CATALOGUE_VERSION_SOL):
        from ..creation.registry import ContentRegistry, get_content_registry

        reg = ContentRegistry(content_dir) if content_dir is not None else get_content_registry()
        doc = reg.get_catalogue_manifest(ver)
        if doc is None:
            raise ValueError(f"unknown_catalogue_version:{ver}")
        out["custom_manifest"] = doc
    return out


def resolve_catalogue_from_config(config: dict[str, Any] | None) -> CelestialCatalogue:
    """Rebuild the exact pinned CelestialCatalogue described in universe config."""
    cfg = config or {}
    cat_params = cfg.get("_pu_catalogue_params")
    if cat_params is None:
        cat_params = {}
    if not isinstance(cat_params, dict):
        raise ValueError("invalid_catalogue_params")

    version = str(cat_params.get("version") or CATALOGUE_VERSION_CERES)
    phase = float(cat_params.get("high_depot_phase_deg", 38.9426))
    years = int(cat_params.get("validity_years", 100))
    extra_b = cat_params.get("extra_bodies")
    extra_s = cat_params.get("extra_stations")

    if version == CATALOGUE_VERSION_CERES:
        return build_sol_ceres_catalogue(
            high_depot_phase_deg=phase,
            validity_years=years,
            extra_bodies=extra_b,
            extra_stations=extra_s,
        )
    if version == CATALOGUE_VERSION_SOL:
        return build_sol_system_catalogue(
            high_depot_phase_deg=phase,
            validity_years=years,
            extra_bodies=extra_b,
            extra_stations=extra_s,
        )
    custom_doc = cat_params.get("custom_manifest")
    if isinstance(custom_doc, dict):
        from ..creation.star_system_builder import build_celestial_catalogue_from_manifest

        return build_celestial_catalogue_from_manifest(custom_doc)
    from ..creation.registry import get_content_registry
    from ..creation.star_system_builder import build_celestial_catalogue_from_manifest

    loaded = get_content_registry().get_catalogue_manifest(version)
    if loaded is not None:
        return build_celestial_catalogue_from_manifest(loaded)
    raise ValueError(f"unknown_catalogue_version:{version}")
