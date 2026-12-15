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
    ax = ay = az = 0.0
    for bid, body in catalogue.bodies.items():
        if bid == exclude_body_id:
            continue
        b_state = catalogue.body_state_sol(bid, epoch_ns)
        dx = b_state.position_m[0] - r_sol[0]
        dy = b_state.position_m[1] - r_sol[1]
        dz = b_state.position_m[2] - r_sol[2]
        d2 = dx * dx + dy * dy + dz * dz
        if d2 <= 1e-6:
            continue
        inv_d3 = body.gm_m3_s2 / (d2 * math.sqrt(d2))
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
    r2 = dot(r_bci, r_bci)
    if r2 <= 1e-6:
        ax = ay = az = 0.0
    else:
        inv_r3 = -primary.gm_m3_s2 / (r2 * math.sqrt(r2))
        ax, ay, az = r_bci[0] * inv_r3, r_bci[1] * inv_r3, r_bci[2] * inv_r3

    p_sol = catalogue.body_state_sol(primary_body_id, epoch_ns).position_m
    for bid, body in catalogue.bodies.items():
        if bid == primary_body_id:
            continue
        b_sol = catalogue.body_state_sol(bid, epoch_ns).position_m
        # Position of body k relative to primary p
        rkx = b_sol[0] - p_sol[0]
        rky = b_sol[1] - p_sol[1]
        rkz = b_sol[2] - p_sol[2]
        rk2 = rkx * rkx + rky * rky + rkz * rkz
        if rk2 <= 1e-6:
            continue
        # Position of body k relative to spacecraft
        dx = rkx - r_bci[0]
        dy = rky - r_bci[1]
        dz = rkz - r_bci[2]
        d2 = dx * dx + dy * dy + dz * dz
        if d2 <= 1e-6:
            continue
        mu_k = body.gm_m3_s2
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
