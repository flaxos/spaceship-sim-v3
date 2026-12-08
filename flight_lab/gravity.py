"""Localized Newtonian gravity sources and symplectic orbital helpers."""
from dataclasses import dataclass
import math

from .motion import ZERO, add, dot, scale, sub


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
