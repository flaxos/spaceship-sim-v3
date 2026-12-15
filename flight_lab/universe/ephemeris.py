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
    M = math.fmod(float(mean_anomaly_rad), TWO_PI)
    if M > math.pi:
        M -= TWO_PI
    elif M < -math.pi:
        M += TWO_PI
    if e < 1e-15 or abs(M) < 1e-15:
        return M

    lo = -math.pi
    hi = math.pi
    if M >= 0.0:
        lo = 0.0
        E = M + e * math.sin(M) + 0.5 * e * e * math.sin(2.0 * M)
        if e > 0.8:
            E = math.pi if M > 0.5 * math.pi else max(M, 0.5 * math.pi)
    else:
        hi = 0.0
        E = M + e * math.sin(M) + 0.5 * e * e * math.sin(2.0 * M)
        if e > 0.8:
            E = -math.pi if M < -0.5 * math.pi else min(M, -0.5 * math.pi)

    E = min(max(E, lo), hi)
    for _ in range(max_iter):
        sE = math.sin(E)
        cE = math.cos(E)
        f = E - e * sE - M
        if f < 0.0:
            lo = max(lo, E)
        else:
            hi = min(hi, E)
        if abs(f) <= tol:
            return E
        fp = 1.0 - e * cE
        fpp = e * sE
        # Halley step with safeguarded fallback to bisection
        denom = fp - 0.5 * f * fpp / max(fp, 1e-15)
        if abs(denom) > 1e-15:
            cand = E - f / denom
        else:
            cand = 0.5 * (lo + hi)
        if not (lo < cand < hi):
            cand = 0.5 * (lo + hi)
        if abs(cand - E) <= tol * (1.0 + abs(E)):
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

    def __post_init__(self) -> None:
        if self.a_m <= 0.0 or not math.isfinite(self.a_m):
            raise ValueError(f"invalid_semi_major_axis:{self.a_m}")
        if not (0.0 <= self.e < 1.0):
            raise ValueError(f"invalid_eccentricity:{self.e}")

    def period_s(self, mu: float) -> float:
        return TWO_PI * math.sqrt((self.a_m ** 3) / float(mu))

    def mean_motion_rad_s(self, mu: float) -> float:
        return math.sqrt(float(mu) / (self.a_m ** 3))

    def rv_at(self, epoch_ns: int, mu: float) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
        """Evaluate exact inertial (r_m, v_mps) in parent BCI frame at `epoch_ns`."""
        dt_s = (int(epoch_ns) - int(self.epoch_ns)) / float(NS_PER_SECOND)
        n = self.mean_motion_rad_s(mu)
        M = self.m0_rad + n * dt_s
        E = solve_kepler_elliptic(M, self.e)
        cE = math.cos(E)
        sE = math.sin(E)
        one_m_ecE = 1.0 - self.e * cE
        sqrt_1me2 = math.sqrt(max(0.0, 1.0 - self.e * self.e))

        # Perifocal position & velocity
        x_p = self.a_m * (cE - self.e)
        y_p = self.a_m * sqrt_1me2 * sE
        fac = math.sqrt(mu * self.a_m) / (self.a_m * one_m_ecE)
        vx_p = -fac * sE
        vy_p = fac * sqrt_1me2 * cE

        # Rotate PQW -> parent BCI via Rz(raan) * Rx(i) * Rz(argp)
        cO, sO = math.cos(self.raan_rad), math.sin(self.raan_rad)
        co, so = math.cos(self.argp_rad), math.sin(self.argp_rad)
        ci, si = math.cos(self.i_rad), math.sin(self.i_rad)

        p1 = cO * co - sO * so * ci
        p2 = sO * co + cO * so * ci
        p3 = so * si

        q1 = -cO * so - sO * co * ci
        q2 = -sO * so + cO * co * ci
        q3 = co * si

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
    kind: str  # STAR | PLANET | DWARF_PLANET | MOON
    parent_id: str | None
    gm_m3_s2: float
    radius_m: float
    spin_rate_rad_s: float = 0.0
    pole_axis_icrf: tuple[float, float, float] = (0.0, 0.0, 1.0)
    prime_meridian_rad: float = 0.0
    elements: OrbitalElements | None = None
    citation: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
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

    def to_dict(self) -> dict[str, Any]:
        return {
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
        self.bodies: dict[str, BodySpec] = {}
        for b in bodies:
            if b.body_id in self.bodies:
                raise ValueError(f"duplicate_body_id:{b.body_id}")
            if b.gm_m3_s2 <= 0.0 or b.radius_m <= 0.0:
                raise ValueError(f"non_positive_body_constants:{b.body_id}")
            self.bodies[b.body_id] = b
        self.stations: dict[str, StationSpec] = {}
        for st in (stations or []):
            if st.station_id in self.stations:
                raise ValueError(f"duplicate_station_id:{st.station_id}")
            self.stations[st.station_id] = st
        self._validate_hierarchy()
        self.catalogue_hash = self._compute_hash()
        self.frames = self._build_frame_resolver()

    def _validate_hierarchy(self) -> None:
        roots = [b.body_id for b in self.bodies.values() if b.parent_id is None]
        if len(roots) != 1:
            raise ValueError(f"catalogue_requires_single_root:{roots}")
        for bid, b in self.bodies.items():
            if b.parent_id is not None:
                if b.parent_id not in self.bodies:
                    raise ValueError(f"missing_parent_body:{bid}->{b.parent_id}")
                if b.elements is None:
                    raise ValueError(f"missing_elements:{bid}")
            # Cycle check
            cur = b.parent_id
            seen = {bid}
            while cur is not None:
                if cur in seen:
                    raise ValueError(f"cyclic_body_hierarchy:{bid}")
                seen.add(cur)
                cur = self.bodies[cur].parent_id
        for sid, st in self.stations.items():
            if st.parent_body_id not in self.bodies:
                raise ValueError(f"station_missing_parent:{sid}->{st.parent_body_id}")
            parent = self.bodies[st.parent_body_id]
            peri = st.elements.a_m * (1.0 - st.elements.e)
            if peri <= parent.radius_m:
                raise ValueError(f"station_periapsis_inside_body:{sid}:{peri}<={parent.radius_m}")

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
        self.check_validity_epoch(epoch_ns)
        b = self.bodies[body_id]
        if b.parent_id is None or b.elements is None:
            return ZERO, ZERO
        parent = self.bodies[b.parent_id]
        return b.elements.rv_at(epoch_ns, parent.gm_m3_s2)

    def body_state_sol(self, body_id: str, epoch_ns: int) -> StateVector:
        self.check_validity_epoch(epoch_ns)
        b = self.bodies[body_id]
        if b.parent_id is None:
            return StateVector(SOL_ICRF, epoch_ns, ZERO, ZERO)
        r_rel, v_rel = self.body_state_parent_bci(body_id, epoch_ns)
        p_state = self.body_state_sol(b.parent_id, epoch_ns)
        return StateVector(
            SOL_ICRF,
            epoch_ns,
            add(p_state.position_m, r_rel),
            add(p_state.velocity_mps, v_rel),
        )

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
    return CelestialCatalogue(
        version="pu-sol-ceres-v1",
        epoch_utc="2026-01-01T00:00:00Z",
        validity_start_ns=-span_ns,
        validity_end_ns=span_ns,
        bodies=bodies,
        stations=stations,
    )
