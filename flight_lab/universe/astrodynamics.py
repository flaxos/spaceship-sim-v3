"""Astrodynamics: singular-safe elements, universal-variable propagator, multi-body gravity & Dormand-Prince RK5(4) (PU-02)."""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Callable

from ..motion import ZERO, add, cross, dot, norm, scale, sub
from .clock import NS_PER_SECOND
from .ephemeris import (
    CERES_GM_M3_S2,
    CERES_HIGH_DEPOT_RADIUS_M,
    CERES_LOW_DEPOT_RADIUS_M,
    CelestialCatalogue,
)
from .propulsion import C_MPS


def stumpff_c_s(z: float) -> tuple[float, float]:
    """Numerically stable Stumpff functions C(z) and S(z) across elliptic, parabolic & hyperbolic regimes."""
    z = float(z)
    if abs(z) < 1e-2:
        # 6-term Maclaurin series: < 1e-16 relative error for |z| < 1e-2
        z2 = z * z
        z3 = z2 * z
        z4 = z2 * z2
        z5 = z4 * z
        c = 0.5 - z / 24.0 + z2 / 720.0 - z3 / 40320.0 + z4 / 3628800.0 - z5 / 479001600.0
        s = (
            1.0 / 6.0
            - z / 120.0
            + z2 / 5040.0
            - z3 / 362880.0
            + z4 / 39916800.0
            - z5 / 6227020800.0
        )
        return c, s
    if z > 0.0:
        sz = math.sqrt(z)
        return (1.0 - math.cos(sz)) / z, (sz - math.sin(sz)) / (sz * z)
    sz = math.sqrt(-z)
    if sz > 500.0:
        raise OverflowError(f"stumpff_hyperbolic_overflow:z={z}")
    return (math.cosh(sz) - 1.0) / (-z), (math.sinh(sz) - sz) / (sz * (-z))


@dataclass(frozen=True)
class OrbitalSummary:
    regime: str  # CIRCULAR | ELLIPTIC | PARABOLIC | HYPERBOLIC | RADIAL
    specific_energy_j_kg: float
    h_vec_m2_s: tuple[float, float, float]
    h_mag_m2_s: float
    e_vec: tuple[float, float, float]
    eccentricity: float
    semi_latus_rectum_m: float
    semi_major_axis_m: float | None  # None when parabolic (infinite)
    periapsis_m: float
    apoapsis_m: float | None         # None when unbound or radial-escape
    period_s: float | None           # None when unbound or radial
    inclination_rad: float
    raan_rad: float | None
    argp_rad: float | None
    true_anomaly_rad: float | None


def orbital_elements(
    r: tuple[float, float, float],
    v: tuple[float, float, float],
    mu: float,
) -> OrbitalSummary:
    """Singular-safe orbital invariants & elements handling circular, equatorial, parabolic, hyperbolic & radial orbits."""
    mu = float(mu)
    if mu <= 0.0 or not math.isfinite(mu):
        raise ValueError(f"invalid_mu:{mu}")
    r_mag = norm(r)
    if r_mag <= 1e-12 or not math.isfinite(r_mag):
        raise ValueError(f"degenerate_radius:{r}")
    v2 = dot(v, v)
    if not math.isfinite(v2):
        raise ValueError(f"non_finite_velocity:{v}")

    h_vec = cross(r, v)
    h_mag = norm(h_vec)
    eps = 0.5 * v2 - mu / r_mag
    p = (h_mag * h_mag) / mu

    # Eccentricity vector: e = ((v^2 - mu/r)*r - (r.v)*v) / mu
    rv = dot(r, v)
    e_vec = scale(sub(scale(r, v2 - mu / r_mag), scale(v, rv)), 1.0 / mu)
    e = norm(e_vec)

    # Degenerate rectilinear / radial check
    radial_tol = 1e-10 * math.sqrt(mu * r_mag)
    if h_mag <= radial_tol:
        if eps < -1e-12 * mu / r_mag:
            a_val = -mu / (2.0 * eps)
            apo = 2.0 * a_val
        elif eps > 1e-12 * mu / r_mag:
            a_val = -mu / (2.0 * eps)
            apo = None
        else:
            a_val = None
            apo = None
        return OrbitalSummary(
            regime="RADIAL",
            specific_energy_j_kg=eps,
            h_vec_m2_s=h_vec,
            h_mag_m2_s=h_mag,
            e_vec=e_vec,
            eccentricity=e,
            semi_latus_rectum_m=0.0,
            semi_major_axis_m=a_val,
            periapsis_m=0.0,
            apoapsis_m=apo,
            period_s=None,
            inclination_rad=0.0,
            raan_rad=None,
            argp_rad=None,
            true_anomaly_rad=None,
        )

    inc = math.acos(max(-1.0, min(1.0, h_vec[2] / h_mag)))
    n_vec = (-h_vec[1], h_vec[0], 0.0)
    n_mag = norm(n_vec)

    parabolic_tol = 1e-7
    circular_tol = 1e-8
    if abs(1.0 - e) <= parabolic_tol and abs(eps) <= 1e-7 * (mu / r_mag):
        regime = "PARABOLIC"
        a_val = None
        r_peri = 0.5 * p
        r_apo = None
        period = None
    elif e < 1.0 - parabolic_tol:
        regime = "CIRCULAR" if e < circular_tol else "ELLIPTIC"
        a_val = -mu / (2.0 * eps)
        r_peri = p / (1.0 + e)
        r_apo = p / (1.0 - e)
        period = 2.0 * math.pi * math.sqrt((a_val ** 3) / mu)
    else:
        regime = "HYPERBOLIC"
        a_val = -mu / (2.0 * eps)  # negative for hyperbola
        r_peri = p / (1.0 + e)
        r_apo = None
        period = None

    # Angles (gracefully None when undefined at zero inclination or zero eccentricity)
    raan: float | None = None
    if n_mag > 1e-10 * h_mag:
        raan = math.atan2(n_vec[1], n_vec[0]) % (2.0 * math.pi)

    argp: float | None = None
    if e >= circular_tol:
        if n_mag > 1e-10 * h_mag:
            cos_w = max(-1.0, min(1.0, dot(n_vec, e_vec) / (n_mag * e)))
            w = math.acos(cos_w)
            if e_vec[2] < 0.0:
                w = 2.0 * math.pi - w
            argp = w % (2.0 * math.pi)
        else:
            # Equatorial non-circular: longitude of periapsis
            argp = math.atan2(e_vec[1], e_vec[0]) % (2.0 * math.pi)

    nu: float | None = None
    if e >= circular_tol:
        cos_nu = max(-1.0, min(1.0, dot(e_vec, r) / (e * r_mag)))
        nu = math.acos(cos_nu)
        if rv < 0.0:
            nu = 2.0 * math.pi - nu
        nu = nu % (2.0 * math.pi)
    elif n_mag > 1e-10 * h_mag:
        # Circular inclined: argument of latitude u
        cos_u = max(-1.0, min(1.0, dot(n_vec, r) / (n_mag * r_mag)))
        nu = math.acos(cos_u)
        if r[2] < 0.0:
            nu = 2.0 * math.pi - nu
        nu = nu % (2.0 * math.pi)
    else:
        # Circular equatorial: true longitude
        nu = math.atan2(r[1], r[0]) % (2.0 * math.pi)

    return OrbitalSummary(
        regime=regime,
        specific_energy_j_kg=eps,
        h_vec_m2_s=h_vec,
        h_mag_m2_s=h_mag,
        e_vec=e_vec,
        eccentricity=e,
        semi_latus_rectum_m=p,
        semi_major_axis_m=a_val,
        periapsis_m=r_peri,
        apoapsis_m=r_apo,
        period_s=period,
        inclination_rad=inc,
        raan_rad=raan,
        argp_rad=argp,
        true_anomaly_rad=nu,
    )


@dataclass(frozen=True)
class PropagationResult:
    ok: bool
    r: tuple[float, float, float]
    v: tuple[float, float, float]
    iterations: int = 0
    reason: str = "ok"


def _propagate_universal_step(
    r0: tuple[float, float, float],
    v0: tuple[float, float, float],
    dt: float,
    mu: float,
    *,
    tol: float = 1e-13,
    max_iter: int = 64,
) -> PropagationResult:
    """Single safeguarded universal-variable Kepler step using Newton-Laguerre + bisection bracket."""
    if dt == 0.0:
        return PropagationResult(True, r0, v0, 0, "ok")
    r0_mag = norm(r0)
    if r0_mag <= 1e-12 or mu <= 0.0 or not math.isfinite(mu):
        return PropagationResult(False, r0, v0, 0, "degenerate_input")

    sqrt_mu = math.sqrt(mu)
    v0_sq = dot(v0, v0)
    rv0 = dot(r0, v0)
    vr0 = rv0 / sqrt_mu
    alpha = 2.0 / r0_mag - v0_sq / mu  # 1/a (>0 elliptic, 0 parabolic, <0 hyperbolic)
    target = sqrt_mu * dt

    # Initial guess for universal anomaly chi
    if alpha > 1e-12:
        chi = target * alpha
    elif alpha < -1e-12:
        a = 1.0 / alpha  # negative
        sgn = 1.0 if dt >= 0.0 else -1.0
        arg = max(
            1.0 + 1e-12,
            (-2.0 * mu * alpha * abs(dt))
            / (rv0 + sgn * math.sqrt(-mu * a) * (1.0 - r0_mag * alpha) + 1e-12 * sqrt_mu * math.sqrt(r0_mag)),
        )
        chi = sgn * math.sqrt(-a) * math.log(arg)
    else:
        # Near-parabolic Barker-style estimate
        p_est = max(r0_mag, norm(cross(r0, v0)) ** 2 / mu)
        chi = target / max(r0_mag, math.sqrt(p_est * r0_mag))

    # Bracket search around chi to guarantee monotone root convergence (dF/dchi = r >= 0 always!)
    def eval_f_df(x: float) -> tuple[float, float, float, float]:
        z = alpha * x * x
        C, S = stumpff_c_s(z)
        x2 = x * x
        f = vr0 * x2 * C + (1.0 - alpha * r0_mag) * x2 * x * S + r0_mag * x - target
        df = vr0 * x * (1.0 - z * S) + (1.0 - alpha * r0_mag) * x2 * C + r0_mag
        return f, df, C, S

    lo: float | None = None
    hi: float | None = None
    # Clamp initial chi so hyperbolic z stays well within overflow bounds
    if alpha < 0.0:
        max_chi = 200.0 / math.sqrt(-alpha)
        chi = max(-max_chi, min(max_chi, chi))

    f_val, df_val, C, S = eval_f_df(chi)
    if f_val < 0.0:
        lo = chi
    else:
        hi = chi

    converged = False
    iters = 0
    for it in range(1, max_iter + 1):
        iters = it
        scale_t = max(abs(target), r0_mag * abs(chi), 1.0)
        if abs(f_val) <= tol * scale_t:
            converged = True
            break
        if df_val > 1e-15 and math.isfinite(df_val):
            step = f_val / df_val
            cand = chi - step
        else:
            cand = 0.5 * (lo + hi) if (lo is not None and hi is not None) else chi + (1.0 if f_val < 0.0 else -1.0)

        # Keep inside hyperbolic safety bound
        if alpha < 0.0:
            max_chi = 220.0 / math.sqrt(-alpha)
            if abs(cand) > max_chi:
                cand = math.copysign(max_chi, cand)

        # Safeguard with bracket when available
        if lo is not None and hi is not None:
            if not (lo < cand < hi):
                cand = 0.5 * (lo + hi)
        elif lo is not None and cand <= lo:
            cand = lo + max(abs(chi) * 0.5, 1.0)
        elif hi is not None and cand >= hi:
            cand = hi - max(abs(chi) * 0.5, 1.0)

        try:
            f_new, df_new, C_new, S_new = eval_f_df(cand)
        except OverflowError:
            if lo is not None and hi is not None:
                cand = 0.5 * (lo + hi)
                f_new, df_new, C_new, S_new = eval_f_df(cand)
            else:
                return PropagationResult(False, r0, v0, iters, "universal_overflow")

        if f_new < 0.0:
            lo = cand if lo is None else max(lo, cand)
        else:
            hi = cand if hi is None else min(hi, cand)

        if abs(cand - chi) <= tol * (1.0 + abs(cand)) and abs(f_new) <= 1e-10 * scale_t:
            chi, f_val, df_val, C, S = cand, f_new, df_new, C_new, S_new
            converged = True
            break
        chi, f_val, df_val, C, S = cand, f_new, df_new, C_new, S_new

    if not converged:
        return PropagationResult(False, r0, v0, iters, "non_convergence")

    chi2 = chi * chi
    chi3 = chi2 * chi
    z = alpha * chi2
    f_lag = 1.0 - (chi2 / r0_mag) * C
    g_lag = dt - (chi3 / sqrt_mu) * S
    r_new = add(scale(r0, f_lag), scale(v0, g_lag))
    r_mag = norm(r_new)
    if r_mag <= 1e-12 or not math.isfinite(r_mag):
        return PropagationResult(False, r0, v0, iters, "impact_or_degenerate_r")
    f_dot = (sqrt_mu / (r_mag * r0_mag)) * (z * S - 1.0) * chi
    g_dot = 1.0 - (chi2 / r_mag) * C
    v_new = add(scale(r0, f_dot), scale(v0, g_dot))
    if not all(math.isfinite(x) for x in r_new + v_new):
        return PropagationResult(False, r0, v0, iters, "non_finite_result")
    return PropagationResult(True, r_new, v_new, iters, "ok")


def propagate_universal(
    r0: tuple[float, float, float],
    v0: tuple[float, float, float],
    dt: float,
    mu: float,
    *,
    tol: float = 1e-13,
    max_iter: int = 64,
) -> PropagationResult:
    """Safeguarded Universal-Variable Two-Body Propagator across all conic sections, negative dt & multi-orbit spans."""
    dt = float(dt)
    mu = float(mu)
    if not math.isfinite(dt) or not math.isfinite(mu) or mu <= 0.0:
        return PropagationResult(False, r0, v0, 0, "invalid_parameters")
    r0_mag = norm(r0)
    if r0_mag <= 1e-12 or not all(math.isfinite(x) for x in r0 + v0):
        return PropagationResult(False, r0, v0, 0, "degenerate_state")
    if dt == 0.0:
        return PropagationResult(True, r0, v0, 0, "ok")

    v0_sq = dot(v0, v0)
    alpha = 2.0 / r0_mag - v0_sq / mu

    # For bound elliptic orbits over long durations, reduce modulo exact Keplerian period
    # to eliminate secular phase rounding over 100+ orbits!
    if alpha > 1e-12:
        a = 1.0 / alpha
        period = 2.0 * math.pi * math.sqrt((a ** 3) / mu)
        if abs(dt) > 0.5 * period:
            # Modulo exact period keeps universal chi inside [-pi/sqrt(alpha), +pi/sqrt(alpha)]!
            dt_rem = math.fmod(dt, period)
            if dt_rem > 0.5 * period:
                dt_rem -= period
            elif dt_rem < -0.5 * period:
                dt_rem += period
            return _propagate_universal_step(r0, v0, dt_rem, mu, tol=tol, max_iter=max_iter)

    # For hyperbolic / parabolic long steps, subdivide adaptively if single step risks overflow or fails
    res = _propagate_universal_step(r0, v0, dt, mu, tol=tol, max_iter=max_iter)
    if res.ok:
        return res

    # Subinterval fallback (up to 32 chunks)
    r_cur, v_cur = r0, v0
    n_sub = 16
    sub_dt = dt / n_sub
    total_it = res.iterations
    for _ in range(n_sub):
        step_res = _propagate_universal_step(r_cur, v_cur, sub_dt, mu, tol=tol, max_iter=max_iter)
        total_it += step_res.iterations
        if not step_res.ok:
            return PropagationResult(False, r_cur, v_cur, total_it, step_res.reason)
        r_cur, v_cur = step_res.r, step_res.v
    return PropagationResult(True, r_cur, v_cur, total_it, "ok")


def multi_body_accel_sol(
    r_sol: tuple[float, float, float],
    epoch_ns: int,
    catalogue: CelestialCatalogue,
    *,
    exclude_body_id: str | None = None,
) -> tuple[float, float, float]:
    """Smooth N-body point-mass gravitational acceleration in `SOL_ICRF` with zero SOI cutoffs or double counting."""
    pos_map = catalogue.body_positions_sol(epoch_ns)
    rx0, ry0, rz0 = r_sol
    ax = ay = az = 0.0
    for bid, _pid, mu_k, _mu_p, _el in catalogue._topo_pos_specs:
        if bid == exclude_body_id:
            continue
        bx, by, bz = pos_map[bid]
        dx = bx - rx0
        dy = by - ry0
        dz = bz - rz0
        d2 = dx * dx + dy * dy + dz * dz
        if d2 <= 1e-6:
            continue
        inv_d3 = mu_k / (d2 * math.sqrt(d2))
        ax += dx * inv_d3
        ay += dy * inv_d3
        az += dz * inv_d3
    return (ax, ay, az)


def multi_body_accel_bci(
    r_bci: tuple[float, float, float],
    primary_body_id: str,
    epoch_ns: int,
    catalogue: CelestialCatalogue,
) -> tuple[float, float, float]:
    """Smooth multi-body acceleration in `BCI:<primary_body_id>` using direct primary + third-body tidal form.

    Exact equivalence: a_bci = -mu_p * r / |r|^3 + sum_{k != p} mu_k * ( (r_kp - r)/|r_kp - r|^3 - r_kp/|r_kp|^3 ).
    Avoids subtracting two nearly-equal large solar accelerations while maintaining zero SOI cutoffs!
    """
    primary = catalogue.bodies[primary_body_id]
    rx, ry, rz = r_bci
    r2 = rx * rx + ry * ry + rz * rz
    if r2 <= 1e-6:
        ax = ay = az = 0.0
    else:
        inv_r3 = -primary.gm_m3_s2 / (r2 * math.sqrt(r2))
        ax, ay, az = rx * inv_r3, ry * inv_r3, rz * inv_r3

    pos_map = catalogue.body_positions_for_primary(primary_body_id, epoch_ns)
    px, py, pz = pos_map[primary_body_id]
    perturbers = catalogue._perturbers_by_primary.get(primary_body_id)
    if perturbers is None:
        perturbers = tuple((b.body_id, float(b.gm_m3_s2)) for b in catalogue.bodies.values() if b.body_id != primary_body_id)
    for bid, mu_k in perturbers:
        bx, by, bz = pos_map[bid]
        rkx = bx - px
        rky = by - py
        rkz = bz - pz
        rk2 = rkx * rkx + rky * rky + rkz * rkz
        if rk2 <= 1e-6:
            continue
        dx = rkx - rx
        dy = rky - ry
        dz = rkz - rz
        d2 = dx * dx + dy * dy + dz * dz
        if d2 <= 1e-6:
            continue
        inv_d3 = mu_k / (d2 * math.sqrt(d2))
        inv_rk3 = mu_k / (rk2 * math.sqrt(rk2))
        ax += dx * inv_d3 - rkx * inv_rk3
        ay += dy * inv_d3 - rky * inv_rk3
        az += dz * inv_d3 - rkz * inv_rk3
    return (ax, ay, az)


def third_body_perturbation_bci(
    r_bci: tuple[float, float, float],
    primary_body_id: str,
    epoch_ns: int,
    catalogue: CelestialCatalogue,
) -> tuple[float, float, float]:
    """Return ONLY the non-Keplerian third-body tidal acceleration in `BCI:<primary_body_id>`."""
    primary = catalogue.bodies[primary_body_id]
    tot = multi_body_accel_bci(r_bci, primary_body_id, epoch_ns, catalogue)
    r2 = dot(r_bci, r_bci)
    if r2 <= 1e-6:
        return tot
    inv_r3 = -primary.gm_m3_s2 / (r2 * math.sqrt(r2))
    return (tot[0] - r_bci[0] * inv_r3, tot[1] - r_bci[1] * inv_r3, tot[2] - r_bci[2] * inv_r3)


# Dormand-Prince RK5(4) Butcher tableau constants (Hairer, Norsett & Wanner)
_C2 = 1.0 / 5.0
_C3 = 3.0 / 10.0
_C4 = 4.0 / 5.0
_C5 = 8.0 / 9.0

_A21 = 1.0 / 5.0
_A31, _A32 = 3.0 / 40.0, 9.0 / 40.0
_A41, _A42, _A43 = 44.0 / 45.0, -56.0 / 15.0, 32.0 / 9.0
_A51, _A52, _A53, _A54 = 19372.0 / 6561.0, -25360.0 / 2187.0, 64448.0 / 6561.0, -212.0 / 729.0
_A61, _A62, _A63, _A64, _A65 = (
    9017.0 / 3168.0, -355.0 / 33.0, 46732.0 / 5247.0, 49.0 / 176.0, -5103.0 / 18656.0
)

_B1, _B3, _B4, _B5, _B6 = 35.0 / 384.0, 500.0 / 1113.0, 125.0 / 192.0, -2187.0 / 6784.0, 11.0 / 84.0
_E1 = 71.0 / 57600.0
_E3 = -71.0 / 16695.0
_E4 = 71.0 / 1920.0
_E5 = -17253.0 / 339200.0
_E6 = 22.0 / 525.0
_E7 = -1.0 / 40.0


@dataclass(frozen=True)
class NumericIntegrationResult:
    ok: bool
    t_end: float
    r: tuple[float, float, float]
    v: tuple[float, float, float]
    steps: int
    rejected_steps: int
    events: list[dict]
    reason: str = "ok"


def _cubic_hermite_rv(
    t0: float,
    t1: float,
    r0: tuple[float, float, float],
    v0: tuple[float, float, float],
    a0: tuple[float, float, float],
    r1: tuple[float, float, float],
    v1: tuple[float, float, float],
    a1: tuple[float, float, float],
    t: float,
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    h = t1 - t0
    if abs(h) <= 1e-15:
        return r0, v0
    s = (t - t0) / h
    s2 = s * s
    s3 = s2 * s
    h00 = 2.0 * s3 - 3.0 * s2 + 1.0
    h10 = s3 - 2.0 * s2 + s
    h01 = -2.0 * s3 + 3.0 * s2
    h11 = s3 - s2
    r = tuple(h00 * r0[i] + h10 * h * v0[i] + h01 * r1[i] + h11 * h * v1[i] for i in range(3))
    v = tuple(h00 * v0[i] + h10 * h * a0[i] + h01 * v1[i] + h11 * h * a1[i] for i in range(3))
    return r, v  # type: ignore[return-value]


def propagate_numeric_adaptive(
    r0: tuple[float, float, float],
    v0: tuple[float, float, float],
    t0: float,
    t1: float,
    accel_fn: Callable[[float, tuple[float, float, float], tuple[float, float, float]], tuple[float, float, float]],
    *,
    rtol: float = 1e-10,
    atol_pos: float = 1e-6,
    atol_vel: float = 1e-9,
    max_step: float | None = None,
    min_step: float = 1e-6,
    max_steps: int = 200_000,
    event_fns: dict[str, Callable[[float, tuple[float, float, float], tuple[float, float, float]], float]] | None = None,
    stop_on_event: bool = False,
) -> NumericIntegrationResult:
    """Adaptive Dormand-Prince RK5(4) propagator for multi-body gravity, finite burns & continuous event bracketing."""
    t = float(t0)
    t_target = float(t1)
    r = (float(r0[0]), float(r0[1]), float(r0[2]))
    v = (float(v0[0]), float(v0[1]), float(v0[2]))
    if t == t_target:
        return NumericIntegrationResult(True, t, r, v, 0, 0, [], "ok")

    direction = 1.0 if t_target > t else -1.0
    span = abs(t_target - t)
    h_max = span if max_step is None else min(span, float(max_step))
    h = direction * min(h_max, max(min_step, span / 32.0))

    a1 = accel_fn(t, r, v)
    steps = 0
    rejected = 0
    events_found: list[dict] = []
    ev_prev: dict[str, float] = {}
    if event_fns:
        for ename, efn in event_fns.items():
            ev_prev[ename] = float(efn(t, r, v))

    while (direction > 0.0 and t < t_target) or (direction < 0.0 and t > t_target):
        if steps >= max_steps:
            return NumericIntegrationResult(False, t, r, v, steps, rejected, events_found, "max_steps_exceeded")
        rem = t_target - t
        if abs(h) > abs(rem):
            h = rem

        # Stage 1: k1 = (v, a1)
        r2 = (r[0] + h * _A21 * v[0], r[1] + h * _A21 * v[1], r[2] + h * _A21 * v[2])
        v2 = (v[0] + h * _A21 * a1[0], v[1] + h * _A21 * a1[1], v[2] + h * _A21 * a1[2])
        a2 = accel_fn(t + _C2 * h, r2, v2)

        r3 = tuple(r[i] + h * (_A31 * v[i] + _A32 * v2[i]) for i in range(3))
        v3 = tuple(v[i] + h * (_A31 * a1[i] + _A32 * a2[i]) for i in range(3))
        a3 = accel_fn(t + _C3 * h, r3, v3)  # type: ignore[arg-type]

        r4 = tuple(r[i] + h * (_A41 * v[i] + _A42 * v2[i] + _A43 * v3[i]) for i in range(3))
        v4 = tuple(v[i] + h * (_A41 * a1[i] + _A42 * a2[i] + _A43 * a3[i]) for i in range(3))
        a4 = accel_fn(t + _C4 * h, r4, v4)  # type: ignore[arg-type]

        r5 = tuple(r[i] + h * (_A51 * v[i] + _A52 * v2[i] + _A53 * v3[i] + _A54 * v4[i]) for i in range(3))
        v5 = tuple(v[i] + h * (_A51 * a1[i] + _A52 * a2[i] + _A53 * a3[i] + _A54 * a4[i]) for i in range(3))
        a5 = accel_fn(t + _C5 * h, r5, v5)  # type: ignore[arg-type]

        r6 = tuple(r[i] + h * (_A61 * v[i] + _A62 * v2[i] + _A63 * v3[i] + _A64 * v4[i] + _A65 * v5[i]) for i in range(3))
        v6 = tuple(v[i] + h * (_A61 * a1[i] + _A62 * a2[i] + _A63 * a3[i] + _A64 * a4[i] + _A65 * a5[i]) for i in range(3))
        a6 = accel_fn(t + h, r6, v6)  # type: ignore[arg-type]

        r_new = tuple(r[i] + h * (_B1 * v[i] + _B3 * v3[i] + _B4 * v4[i] + _B5 * v5[i] + _B6 * v6[i]) for i in range(3))
        v_new = tuple(v[i] + h * (_B1 * a1[i] + _B3 * a3[i] + _B4 * a4[i] + _B5 * a5[i] + _B6 * a6[i]) for i in range(3))
        a7 = accel_fn(t + h, r_new, v_new)  # type: ignore[arg-type]

        # Embedded 4th-order error estimate
        err_sq = 0.0
        for i in range(3):
            er = h * (_E1 * v[i] + _E3 * v3[i] + _E4 * v4[i] + _E5 * v5[i] + _E6 * v6[i] + _E7 * v_new[i])
            ev = h * (_E1 * a1[i] + _E3 * a3[i] + _E4 * a4[i] + _E5 * a5[i] + _E6 * a6[i] + _E7 * a7[i])
            sr = atol_pos + rtol * max(abs(r[i]), abs(r_new[i]))
            sv = atol_vel + rtol * max(abs(v[i]), abs(v_new[i]))
            err_sq += (er / sr) ** 2 + (ev / sv) ** 2
        err = math.sqrt(err_sq / 6.0)

        if err <= 1.0 or abs(h) <= min_step * 1.01:
            t_next = t + h
            if event_fns:
                step_hits: list[tuple[float, str, tuple[float, float, float], tuple[float, float, float]]] = []
                for ename, efn in event_fns.items():
                    g0 = ev_prev[ename]
                    g1 = float(efn(t_next, r_new, v_new))  # type: ignore[arg-type]
                    if (g0 < 0.0 <= g1) or (g0 > 0.0 >= g1):
                        # Bisection root bracket on cubic Hermite dense interpolant
                        ta, tb = t, t_next
                        ga = g0
                        for _ in range(42):
                            tm = 0.5 * (ta + tb)
                            rm, vm = _cubic_hermite_rv(t, t_next, r, v, a1, r_new, v_new, a7, tm)  # type: ignore[arg-type]
                            gm = float(efn(tm, rm, vm))
                            if (ga < 0.0 and gm < 0.0) or (ga > 0.0 and gm > 0.0):
                                ta, ga = tm, gm
                            else:
                                tb = tm
                        t_hit = 0.5 * (ta + tb)
                        r_hit, v_hit = _cubic_hermite_rv(t, t_next, r, v, a1, r_new, v_new, a7, t_hit)  # type: ignore[arg-type]
                        step_hits.append((t_hit, ename, r_hit, v_hit))
                    ev_prev[ename] = g1
                if step_hits:
                    step_hits.sort(key=lambda item: item[0] * direction)
                    for t_hit, ename, r_hit, v_hit in step_hits:
                        events_found.append({"event": ename, "t": t_hit, "r": r_hit, "v": v_hit})
                    if stop_on_event:
                        t_hit, _ename, r_hit, v_hit = step_hits[0]
                        return NumericIntegrationResult(True, t_hit, r_hit, v_hit, steps + 1, rejected, events_found, "event_stop")

            t = t_next
            r = r_new  # type: ignore[assignment]
            v = v_new  # type: ignore[assignment]
            a1 = a7
            steps += 1
            fac = 5.0 if err == 0.0 else min(5.0, max(0.2, 0.9 * (err ** -0.2)))
            h = direction * min(h_max, max(min_step, abs(h) * fac))
        else:
            rejected += 1
            fac = max(0.1, min(0.5, 0.9 * (err ** -0.25)))
            h = direction * max(min_step, abs(h) * fac)

    return NumericIntegrationResult(True, t, r, v, steps, rejected, events_found, "ok")


def ceres_hohmann_reference(
    r1_m: float = CERES_LOW_DEPOT_RADIUS_M,
    r2_m: float = CERES_HIGH_DEPOT_RADIUS_M,
    mu: float = CERES_GM_M3_S2,
) -> dict[str, float]:
    """Analytical Hohmann reference seed for the Dawn Ceres 700 km <-> 1,000 km orbital transfer."""
    r1 = float(r1_m)
    r2 = float(r2_m)
    mu = float(mu)
    a_t = 0.5 * (r1 + r2)
    v_circ1 = math.sqrt(mu / r1)
    v_circ2 = math.sqrt(mu / r2)
    v_trans1 = math.sqrt(mu * (2.0 / r1 - 1.0 / a_t))
    v_trans2 = math.sqrt(mu * (2.0 / r2 - 1.0 / a_t))
    dv1 = abs(v_trans1 - v_circ1)
    dv2 = abs(v_circ2 - v_trans2)
    t_transfer = math.pi * math.sqrt((a_t ** 3) / mu)
    n2 = math.sqrt(mu / (r2 ** 3))
    phase_lead_rad = math.pi - n2 * t_transfer
    return {
        "r1_m": r1,
        "r2_m": r2,
        "mu_m3_s2": mu,
        "a_transfer_m": a_t,
        "v_circ1_mps": v_circ1,
        "v_circ2_mps": v_circ2,
        "dv1_mps": dv1,
        "dv2_mps": dv2,
        "dv_total_mps": dv1 + dv2,
        "t_transfer_s": t_transfer,
        "phase_lead_rad": phase_lead_rad,
        "phase_lead_deg": math.degrees(phase_lead_rad),
    }


def light_delay_seconds(distance_m: float) -> float:
    """One-way light propagation time in seconds across physical SI distance."""
    return max(0.0, float(distance_m)) / C_MPS


def light_delay_ns(distance_m: float) -> int:
    """One-way light propagation time rounded to integer nanoseconds."""
    return int(round(light_delay_seconds(distance_m) * NS_PER_SECOND))


def compute_hill_radius_m(catalogue: CelestialCatalogue, body_id: str) -> float:
    """Conservative Hill sphere radius R_H = a*(1-e)*(mu_b/(3*mu_p))^(1/3) around parent body."""
    b = catalogue.bodies.get(body_id)
    if b is None or b.parent_id is None or b.elements is None:
        return math.inf
    p = catalogue.bodies.get(b.parent_id)
    if p is None or p.gm_m3_s2 <= 0.0:
        return math.inf
    peri = b.elements.a_m * max(1e-6, 1.0 - b.elements.e)
    return peri * ((b.gm_m3_s2 / (3.0 * p.gm_m3_s2)) ** (1.0 / 3.0))


def compute_laplace_soi_m(catalogue: CelestialCatalogue, body_id: str) -> float:
    """Laplace sphere-of-influence radius R_SOI = a*(mu_b/mu_p)^(2/5)."""
    b = catalogue.bodies.get(body_id)
    if b is None or b.parent_id is None or b.elements is None:
        return math.inf
    p = catalogue.bodies.get(b.parent_id)
    if p is None or p.gm_m3_s2 <= 0.0:
        return math.inf
    return b.elements.a_m * ((b.gm_m3_s2 / p.gm_m3_s2) ** 0.4)


def effective_navigation_radius_m(catalogue: CelestialCatalogue, body_id: str) -> float:
    """Navigation label sphere enclosing Hill radius and any stations orbiting `body_id`."""
    sig = (len(catalogue.bodies), len(catalogue.stations))
    cache = getattr(catalogue, "_nav_radius_cache", None)
    if cache is None or getattr(catalogue, "_nav_radius_sig", None) != sig:
        cache = {}
        catalogue._nav_radius_cache = cache  # type: ignore[attr-defined]
        catalogue._nav_radius_sig = sig      # type: ignore[attr-defined]
    cached = cache.get(body_id)
    if cached is not None:
        return cached
    b = catalogue.bodies.get(body_id)
    if b is None or b.parent_id is None:
        cache[body_id] = math.inf
        return math.inf
    r_hill = compute_hill_radius_m(catalogue, body_id)
    max_st_apo = b.radius_m * 1.25
    for st in catalogue.stations.values():
        if st.parent_body_id == body_id:
            max_st_apo = max(max_st_apo, st.elements.a_m * (1.0 + st.elements.e))
    val = max(r_hill, max_st_apo * 1.65)
    cache[body_id] = val
    return val


def body_ancestors(catalogue: CelestialCatalogue, body_id: str) -> list[str]:
    """Return chain `[body_id, parent, ..., root]` in `catalogue.bodies`."""
    chain: list[str] = []
    cur: str | None = body_id
    seen: set[str] = set()
    while cur is not None and cur not in seen and cur in catalogue.bodies:
        seen.add(cur)
        chain.append(cur)
        cur = catalogue.bodies[cur].parent_id
    return chain


def lowest_common_body_ancestor(catalogue: CelestialCatalogue, body_a: str, body_b: str) -> str:
    """Lowest common parent body ID shared by `body_a` and `body_b` (always terminates at root e.g. `sol`)."""
    ca = body_ancestors(catalogue, body_a)
    cb = set(body_ancestors(catalogue, body_b))
    for bid in ca:
        if bid in cb:
            return bid
    roots = [b.body_id for b in catalogue.bodies.values() if b.parent_id is None]
    return roots[0] if roots else "sol"


def navigation_primary_body(
    catalogue: CelestialCatalogue,
    r_sol: tuple[float, float, float],
    epoch_ns: int,
    *,
    current_body_id: str | None = None,
) -> str:
    """Select deepest dominant navigation body at `r_sol` using [0.92, 1.08] R_eff hysteresis (hierarchical O(perturbers))."""
    sig = (len(catalogue.bodies), len(catalogue.stations))
    meta = getattr(catalogue, "_nav_body_meta", None)
    if meta is None or getattr(catalogue, "_nav_body_meta_sig", None) != sig:
        roots = [b.body_id for b in catalogue.bodies.values() if b.parent_id is None]
        root_id = roots[0] if roots else "sol"
        root_depth = len(body_ancestors(catalogue, root_id))
        station_parents = {st.parent_body_id for st in catalogue.stations.values()}
        core_entries: list[tuple[str, int, float]] = []
        minor_by_parent: dict[str, list[tuple[str, int, float]]] = {}
        for bid in sorted(catalogue.bodies.keys()):
            if bid == root_id:
                continue
            bspec = catalogue.bodies[bid]
            entry = (bid, len(body_ancestors(catalogue, bid)), effective_navigation_radius_m(catalogue, bid))
            if bspec.is_gravity_perturber or bid in station_parents or bspec.parent_id == root_id:
                core_entries.append(entry)
            elif bspec.parent_id is not None:
                minor_by_parent.setdefault(bspec.parent_id, []).append(entry)
        # Precompute topological position specs for core navigation bodies only
        core_ids = {root_id} | {e[0] for e in core_entries}
        core_specs = tuple(spec for spec in catalogue._topo_pos_specs if spec[0] in core_ids)
        meta = (
            root_id,
            root_depth,
            tuple(core_entries),
            {k: tuple(v) for k, v in minor_by_parent.items()},
            core_specs,
        )
        catalogue._nav_body_meta = meta          # type: ignore[attr-defined]
        catalogue._nav_body_meta_sig = sig       # type: ignore[attr-defined]

    root_id, best_depth, core_entries, minor_by_parent, core_specs = meta
    ep = int(epoch_ns)
    pos_map = catalogue._sol_pos_cache.get(ep)
    if pos_map is None:
        catalogue.check_validity_epoch(ep)
        pos_map = {}
        for bid, pid, _mu_b, mu_p, el in core_specs:
            if pid is None or el is None:
                pos_map[bid] = ZERO
            else:
                rx_b, ry_b, rz_b = el.r_at(ep, mu_p)
                px_b, py_b, pz_b = pos_map[pid]
                pos_map[bid] = (px_b + rx_b, py_b + ry_b, pz_b + rz_b)

    best_id = root_id
    rx, ry, rz = r_sol
    for bid, d, r_eff in core_entries:
        if d <= best_depth:
            continue
        thresh = r_eff * (1.08 if bid == current_body_id else 0.92)
        bx, by, bz = pos_map[bid]
        dx = rx - bx
        dy = ry - by
        dz = rz - bz
        if dx * dx + dy * dy + dz * dz <= thresh * thresh:
            best_depth = d
            best_id = bid

    # Pass 2: If inside a planet's SOI that hosts minor/provisional moons, evaluate only that planet's minor moons
    minor_kids = minor_by_parent.get(best_id)
    if minor_kids:
        p_pos = pos_map[best_id]
        p_mu = catalogue.bodies[best_id].gm_m3_s2
        rel_x = rx - p_pos[0]
        rel_y = ry - p_pos[1]
        rel_z = rz - p_pos[2]
        r_ship_p = math.sqrt(rel_x * rel_x + rel_y * rel_y + rel_z * rel_z)
        for bid, d, r_eff in minor_kids:
            if d <= best_depth:
                continue
            b_el = catalogue.bodies[bid].elements
            if b_el is None:
                continue
            thresh = r_eff * (1.08 if bid == current_body_id else 0.92)
            # Fast radial shell reject before solving Kepler's equation!
            rp_m = b_el.a_m * (1.0 - b_el.e) - thresh
            ra_m = b_el.a_m * (1.0 + b_el.e) + thresh
            if r_ship_p < rp_m or r_ship_p > ra_m:
                continue
            mx, my, mz = b_el.r_at(ep, p_mu)
            dx = rel_x - mx
            dy = rel_y - my
            dz = rel_z - mz
            if dx * dx + dy * dy + dz * dz <= thresh * thresh:
                best_depth = d
                best_id = bid
    return best_id


@dataclass(frozen=True)
class MultiRevLambertBranch:
    ok: bool
    n_rev: int
    branch: str  # SINGLE | SHORT | LONG
    v1_mps: tuple[float, float, float]
    v2_mps: tuple[float, float, float]
    iterations: int = 0
    reason: str = "ok"


def _izzo_tof(x: float, lam: float, n_rev: int) -> float:
    """Dimensionless Izzo-Lancaster transfer time T(x; lam, n_rev)."""
    psi = 1.0 - x * x
    lam2 = lam * lam
    lam3 = lam2 * lam
    if abs(psi) < 1e-4:
        g_p = (
            2.0 / 3.0
            + psi / 5.0
            + (3.0 / 28.0) * psi * psi
            + (5.0 / 72.0) * (psi ** 3)
            + (35.0 / 704.0) * (psi ** 4)
        )
        psi_b = lam2 * psi
        g_b = (
            2.0 / 3.0
            + psi_b / 5.0
            + (3.0 / 28.0) * psi_b * psi_b
            + (5.0 / 72.0) * (psi_b ** 3)
            + (35.0 / 704.0) * (psi_b ** 4)
        )
        base = g_p - lam3 * g_b
        return base if n_rev == 0 or psi <= 0.0 else (base + n_rev * math.pi / max(1e-18, psi * math.sqrt(psi)))
    if psi > 0.0:
        u = math.sqrt(psi)
        y = math.sqrt(max(0.0, 1.0 - lam2 * psi))
        alpha = 2.0 * math.atan2(u, x)
        beta = 2.0 * math.atan2(lam * u, y)
        return ((alpha - math.sin(alpha)) - (beta - math.sin(beta)) + 2.0 * n_rev * math.pi) / (2.0 * psi * u)
    # Hyperbolic (psi < 0, x > 1)
    u_h = math.sqrt(-psi)
    y_h = math.sqrt(max(0.0, 1.0 - lam2 * psi))
    alpha_h = 2.0 * math.asinh(u_h)
    beta_h = 2.0 * math.asinh(lam * u_h)
    return ((math.sinh(beta_h) - beta_h) - (math.sinh(alpha_h) - alpha_h)) / (2.0 * psi * u_h)


def _izzo_reconstruct_v(
    x: float,
    lam: float,
    ir1: tuple[float, float, float],
    ir2: tuple[float, float, float],
    it1: tuple[float, float, float],
    it2: tuple[float, float, float],
    r1_m: float,
    r2_m: float,
    gamma: float,
    rho: float,
    sigma: float,
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    y = math.sqrt(max(0.0, 1.0 - lam * lam * (1.0 - x * x)))
    vr1 = gamma * ((lam * y - x) - rho * (lam * y + x)) / r1_m
    vr2 = -gamma * ((lam * y - x) + rho * (lam * y + x)) / r2_m
    vt_fac = gamma * sigma * (y + lam * x)
    vt1 = vt_fac / r1_m
    vt2 = vt_fac / r2_m
    v1 = add(scale(ir1, vr1), scale(it1, vt1))
    v2 = add(scale(ir2, vr2), scale(it2, vt2))
    return v1, v2


def solve_lambert_multi_rev(
    r1_vec: tuple[float, float, float],
    r2_vec: tuple[float, float, float],
    tof_s: float,
    mu: float,
    *,
    prograde: bool = True,
    max_revs: int = 2,
    tol: float = 1e-13,
) -> list[MultiRevLambertBranch]:
    """Enumerate 0-rev and multi-rev (short & long period) Lambert solutions via Izzo's x-formulation."""
    tof = float(tof_s)
    mu = float(mu)
    if tof <= 0.0 or mu <= 0.0 or not (math.isfinite(tof) and math.isfinite(mu)):
        return []
    r1_m = norm(r1_vec)
    r2_m = norm(r2_vec)
    if r1_m <= 1e-6 or r2_m <= 1e-6:
        return []

    c_vec = sub(r2_vec, r1_vec)
    c_m = norm(c_vec)
    if c_m <= 1e-6:
        # Full integer revolutions from r1 back to r1 -> skip degenerate chord
        return []
    s = 0.5 * (r1_m + r2_m + c_m)
    ir1 = scale(r1_vec, 1.0 / r1_m)
    ir2 = scale(r2_vec, 1.0 / r2_m)
    h_vec = cross(ir1, ir2)
    h_mag = norm(h_vec)
    if h_mag <= 1e-11:
        # Collinear (~0 or pi): construct deterministic orthogonal transfer plane normal
        ref = (0.0, 0.0, 1.0) if abs(ir1[2]) < 0.9 else (0.0, 1.0, 0.0)
        ih_base = scale(cross(ir1, ref), 1.0 / norm(cross(ir1, ref)))
        cos_a = max(-1.0, min(1.0, dot(ir1, ir2)))
        if cos_a > 0.0:
            return []
        ih = ih_base if prograde else scale(ih_base, -1.0)
        lam = 0.0
    else:
        ih_raw = scale(h_vec, 1.0 / h_mag)
        if prograde:
            ih = ih_raw if ih_raw[2] >= 0.0 else scale(ih_raw, -1.0)
            short_way = ih_raw[2] >= 0.0
        else:
            ih = scale(ih_raw, -1.0) if ih_raw[2] >= 0.0 else ih_raw
            short_way = ih_raw[2] < 0.0
        lam_mag = math.sqrt(max(0.0, 1.0 - c_m / s))
        lam = lam_mag if short_way else -lam_mag

    it1 = cross(ih, ir1)
    it2 = cross(ih, ir2)
    gamma = math.sqrt(0.5 * mu * s)
    rho = (r1_m - r2_m) / c_m
    sigma = math.sqrt(max(0.0, 1.0 - rho * rho))
    T_tgt = math.sqrt((2.0 * mu) / (s ** 3)) * tof

    solutions: list[MultiRevLambertBranch] = []

    def _bisect_monotone(lo: float, hi: float, decreasing: bool, n_rev: int) -> tuple[float, int] | None:
        a_x, b_x = lo, hi
        it_used = 0
        for it in range(1, 90):
            it_used = it
            mid = 0.5 * (a_x + b_x)
            tm = _izzo_tof(mid, lam, n_rev)
            err = tm - T_tgt
            if abs(err) <= tol * max(1.0, T_tgt) or (b_x - a_x) <= 1e-14:
                return mid, it_used
            if (err > 0.0 and decreasing) or (err < 0.0 and not decreasing):
                a_x = mid
            else:
                b_x = mid
        return 0.5 * (a_x + b_x), it_used

    # 1. Zero-rev unique branch: T(x) is strictly decreasing over (-1, +inf)
    t_par = (2.0 / 3.0) * (1.0 - (lam ** 3))
    if T_tgt >= t_par:
        lo0 = -1.0 + 1e-12
        while _izzo_tof(lo0, lam, 0) < T_tgt and lo0 > -1.0 + 1e-15:
            lo0 = -1.0 + 0.1 * (lo0 + 1.0)
        res0 = _bisect_monotone(lo0, 1.0, True, 0)
        if res0 is not None:
            x0, it0 = res0
            v1, v2 = _izzo_reconstruct_v(x0, lam, ir1, ir2, it1, it2, r1_m, r2_m, gamma, rho, sigma)
            if all(math.isfinite(val) for val in v1 + v2):
                solutions.append(MultiRevLambertBranch(True, 0, "SINGLE", v1, v2, it0, "ok"))
    else:
        lo0 = 1.0
        hi0 = 2.0
        while _izzo_tof(hi0, lam, 0) > T_tgt and hi0 < 1e6:
            hi0 *= 2.0
        res0 = _bisect_monotone(lo0, hi0, True, 0)
        if res0 is not None:
            x0, it0 = res0
            v1, v2 = _izzo_reconstruct_v(x0, lam, ir1, ir2, it1, it2, r1_m, r2_m, gamma, rho, sigma)
            if all(math.isfinite(val) for val in v1 + v2):
                solutions.append(MultiRevLambertBranch(True, 0, "SINGLE", v1, v2, it0, "ok"))

    # 2. Multi-rev elliptic branches (n_rev >= 1): T(x) convex on (-1, 1) -> LONG (left) & SHORT (right)
    max_possible_revs = int(T_tgt / math.pi)
    for m_rev in range(1, min(int(max_revs), max_possible_revs) + 1):
        # Golden-section search for unique interior minimum T_min(x_min) on (-1, 1)
        phi = 0.6180339887498949
        ga, gb = -0.999999, 0.999999
        gx1 = gb - phi * (gb - ga)
        gx2 = ga + phi * (gb - ga)
        fx1 = _izzo_tof(gx1, lam, m_rev)
        fx2 = _izzo_tof(gx2, lam, m_rev)
        for _ in range(52):
            if fx1 < fx2:
                gb, gx2, fx2 = gx2, gx1, fx1
                gx1 = gb - phi * (gb - ga)
                fx1 = _izzo_tof(gx1, lam, m_rev)
            else:
                ga, gx1, fx1 = gx1, gx2, fx2
                gx2 = ga + phi * (gb - ga)
                fx2 = _izzo_tof(gx2, lam, m_rev)
        x_min = 0.5 * (ga + gb)
        t_min = _izzo_tof(x_min, lam, m_rev)
        if T_tgt < t_min * (1.0 - 1e-12):
            continue
        if T_tgt <= t_min * (1.0 + 1e-10):
            v1, v2 = _izzo_reconstruct_v(x_min, lam, ir1, ir2, it1, it2, r1_m, r2_m, gamma, rho, sigma)
            if all(math.isfinite(val) for val in v1 + v2):
                solutions.append(MultiRevLambertBranch(True, m_rev, "SHORT", v1, v2, 52, "ok"))
            continue

        # Left branch (LONG period, x in (-1, x_min), T decreasing toward x_min)
        lo_l = -1.0 + 1e-11
        res_l = _bisect_monotone(lo_l, x_min, True, m_rev)
        if res_l is not None:
            xl, itl = res_l
            v1_l, v2_l = _izzo_reconstruct_v(xl, lam, ir1, ir2, it1, it2, r1_m, r2_m, gamma, rho, sigma)
            if all(math.isfinite(val) for val in v1_l + v2_l):
                solutions.append(MultiRevLambertBranch(True, m_rev, "LONG", v1_l, v2_l, itl, "ok"))

        # Right branch (SHORT period, x in (x_min, 1), T increasing toward +1)
        hi_r = 1.0 - 1e-11
        res_r = _bisect_monotone(x_min, hi_r, False, m_rev)
        if res_r is not None:
            xr, itr = res_r
            v1_r, v2_r = _izzo_reconstruct_v(xr, lam, ir1, ir2, it1, it2, r1_m, r2_m, gamma, rho, sigma)
            if all(math.isfinite(val) for val in v1_r + v2_r):
                solutions.append(MultiRevLambertBranch(True, m_rev, "SHORT", v1_r, v2_r, itr, "ok"))

    return solutions
