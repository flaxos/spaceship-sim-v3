"""Localized Newtonian gravity sources and symplectic orbital helpers."""
from dataclasses import dataclass
import math

from .motion import ZERO, add, clamp, cross, dot, norm, scale, sub


@dataclass(frozen=True)
class GravitySource:
    id: str
    position_m: tuple
    mu: float
    radius_m: float
    soi_radius_m: float

    @classmethod
    def from_dict(cls, cfg):
        return cls(
            id=str(cfg["id"]),
            position_m=tuple(float(x) for x in cfg["position_m"]),
            mu=float(cfg["mu"]),
            radius_m=float(cfg["radius_m"]),
            soi_radius_m=float(cfg["soi_radius_m"]),
        )

    def to_dict(self):
        return {
            "id": self.id,
            "position_m": list(self.position_m),
            "mu": self.mu,
            "radius_m": self.radius_m,
            "soi_radius_m": self.soi_radius_m,
        }


def gravity_accel(position, sources):
    """Return total gravitational acceleration in m/s^2 at position; ZERO when flat-patch."""
    if not sources:
        return ZERO
    gx, gy, gz = 0.0, 0.0, 0.0
    for src in sources:
        if src.mu <= 0.0:
            continue
        dx = src.position_m[0] - position[0]
        dy = src.position_m[1] - position[1]
        dz = src.position_m[2] - position[2]
        r2 = dx * dx + dy * dy + dz * dz
        r = math.sqrt(r2)
        if r > src.soi_radius_m or r < 1e-3:
            continue
        r_eff = max(r, src.radius_m)
        inv_r3 = src.mu / (r_eff * r_eff * r)
        gx += dx * inv_r3
        gy += dy * inv_r3
        gz += dz * inv_r3
    return (gx, gy, gz)


def verlet_step(position, velocity, ext_accel, sources, dt):
    """Symplectic Velocity Verlet step under constant external acceleration and gravity sources."""
    g0 = gravity_accel(position, sources)
    a0 = add(ext_accel, g0)
    v_half = tuple(v + 0.5 * a * dt for v, a in zip(velocity, a0))
    next_pos = tuple(p + vh * dt for p, vh in zip(position, v_half))
    g1 = gravity_accel(next_pos, sources)
    a1 = add(ext_accel, g1)
    next_vel = tuple(vh + 0.5 * a * dt for vh, a in zip(v_half, a1))
    return next_pos, next_vel


def segment_occluded_by_gravity(p1, p2, sources):
    """Return obstructing GravitySource when segment p1->p2 intersects a solid planetoid sphere."""
    if not sources:
        return None
    d = sub(p2, p1)
    d2 = dot(d, d)
    if d2 <= 1e-9:
        return None
    for src in sources:
        if src.mu <= 0.0 or src.radius_m <= 0.0:
            continue
        t = clamp(dot(sub(src.position_m, p1), d) / d2, 0.0, 1.0)
        closest = add(p1, scale(d, t))
        if norm(sub(closest, src.position_m)) <= src.radius_m:
            return src
    return None


def segment_clearance_hazard(p1, p2, sources, *, margin_factor=1.15, avoid_factor=1.45):
    """Check if segment p1->p2 pierces any gravity body safety shell and suggest a tangent bypass."""
    if not sources:
        return None, None, None
    d = sub(p2, p1)
    d2 = dot(d, d)
    if d2 <= 1e-9:
        return None, None, None
    worst = None
    worst_ratio = float("inf")
    worst_clearance = None
    worst_closest = None
    for src in sources:
        if src.mu <= 0.0 or src.radius_m <= 0.0:
            continue
        t = clamp(dot(sub(src.position_m, p1), d) / d2, 0.0, 1.0)
        closest = add(p1, scale(d, t))
        dist = norm(sub(closest, src.position_m))
        ratio = dist / src.radius_m
        if dist < src.radius_m * margin_factor and ratio < worst_ratio:
            worst = src
            worst_ratio = ratio
            worst_clearance = dist - src.radius_m
            worst_closest = closest
    if worst is None:
        return None, None, None
    radial = sub(worst_closest, worst.position_m)
    rad_n = norm(radial)
    if rad_n > 1.0:
        dir_away = scale(radial, 1.0 / rad_n)
    else:
        perp = cross(d, (0.0, 0.0, 1.0))
        if norm(perp) <= 1e-6:
            perp = cross(d, (0.0, 1.0, 0.0))
        dir_away = scale(perp, 1.0 / max(1e-6, norm(perp)))
    via = add(worst.position_m, scale(dir_away, worst.radius_m * avoid_factor))
    return worst, round(worst_clearance, 2), [round(c, 2) for c in via]


def specific_orbital_energy(position, velocity, sources):
    """Specific mechanical energy v^2/2 - sum(mu/r) inside active SOIs."""
    v2 = dot(velocity, velocity)
    pot = 0.0
    for src in sources:
        if src.mu <= 0.0:
            continue
        r_vec = sub(position, src.position_m)
        r = math.hypot(*r_vec)
        if r <= src.soi_radius_m:
            pot -= src.mu / max(r, src.radius_m)
    return 0.5 * v2 + pot


def circular_orbit_speed(radius_m, mu):
    if radius_m <= 0.0 or mu <= 0.0:
        return 0.0
    return math.sqrt(mu / radius_m)


def dominant_source(position, sources, target_id=None, *, allow_outside_soi=False):
    """Return strongest active GravitySource inside SOI (or matching target_id / nearest if allowed)."""
    active = [s for s in sources if s.mu > 0.0]
    if not active:
        return None
    if target_id:
        for s in active:
            if s.id == target_id:
                return s
    best, best_score = None, -1.0
    for s in active:
        r = math.hypot(*sub(position, s.position_m))
        if r <= s.soi_radius_m:
            r_eff = max(r, s.radius_m)
            score = s.mu / (r_eff * r_eff)
            if score > best_score:
                best, best_score = s, score
    if best is not None or not allow_outside_soi:
        return best
    return min(active, key=lambda s: max(0.0, math.hypot(*sub(position, s.position_m)) - s.soi_radius_m))


def orbital_summary(position, velocity, src):
    """Compute circular speed, escape speed, energy, eccentricity, and periapsis/apoapsis vs src."""
    r_vec = sub(position, src.position_m)
    r = max(1.0, math.hypot(*r_vec))
    r_hat = scale(r_vec, 1.0 / r)
    v_rad = dot(velocity, r_hat)
    v_tan = math.hypot(*sub(velocity, scale(r_hat, v_rad)))
    v2 = dot(velocity, velocity)
    v_circ = math.sqrt(src.mu / max(r, src.radius_m))
    v_esc = math.sqrt(2.0) * v_circ
    energy = 0.5 * v2 - src.mu / max(r, src.radius_m)
    h_vec = cross(r_vec, velocity)
    h2 = dot(h_vec, h_vec)
    ecc = math.sqrt(max(0.0, 1.0 + (2.0 * energy * h2) / (src.mu * src.mu)))
    r_p = (h2 / src.mu) / (1.0 + ecc) if h2 > 0.0 else 0.0
    if energy < -1e-6 and ecc < 0.999999:
        a = -src.mu / (2.0 * energy)
        r_a = a * (1.0 + ecc)
    else:
        r_a = None
    return {
        "body_id": src.id,
        "radius_m": r,
        "surface_radius_m": src.radius_m,
        "soi_radius_m": src.soi_radius_m,
        "v_circ_mps": v_circ,
        "v_esc_mps": v_esc,
        "v_radial_mps": v_rad,
        "v_tan_mps": v_tan,
        "energy_j_kg": energy,
        "eccentricity": ecc,
        "periapsis_m": r_p,
        "apoapsis_m": r_a,
    }
