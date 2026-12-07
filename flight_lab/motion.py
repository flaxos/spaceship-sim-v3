"""SI inertial motion. Hamilton quaternions rotate body vectors into the world."""
from dataclasses import dataclass
from math import acos, atan2, cos, dist, hypot, sin

ZERO = (0.0, 0.0, 0.0)
IDENTITY = (1.0, 0.0, 0.0, 0.0)


def clamp(value, minimum, maximum):
    return max(minimum, min(maximum, value))


def add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def norm(vector):
    return hypot(*vector)


def normalize(vector, fallback=ZERO):
    length = hypot(*vector)
    return tuple(c / length for c in vector) if length > 1e-12 else fallback


def bounded(vector):
    length = hypot(*vector)
    return tuple(component / max(1.0, length) for component in vector)


def scale(vector, factor):
    return tuple(component * factor for component in vector)


def conjugate(q):
    return (q[0], -q[1], -q[2], -q[3])


def product(p, q):
    w, x, y, z = p
    s, a, b, c = q
    return (w*s - x*a - y*b - z*c,
            w*a + x*s + y*c - z*b,
            w*b - x*c + y*s + z*a,
            w*c + x*b - y*a + z*s)


def rotate(q, vector):
    return product(product(q, (0.0, *vector)), conjugate(q))[1:]


def rotate_inv(q, vector):
    return product(product(conjugate(q), (0.0, *vector)), q)[1:]


def angle_between_vectors(a, b):
    na = normalize(a)
    nb = normalize(b)
    if na == ZERO or nb == ZERO:
        return 0.0
    return acos(clamp(dot(na, nb), -1.0, 1.0))


def quat_angle(p, q):
    return 2.0 * acos(clamp(abs(sum(a * b for a, b in zip(p, q))), 0.0, 1.0))


def attitude_rate_cmd(q, target_forward_world, max_rate_rad_s, target_up_world=None):
    """Return bounded dimensionless body rate [-1, 1]^3 and alignment error (rad)."""
    target_dir = normalize(target_forward_world)
    if target_dir == ZERO:
        return ZERO, 0.0
    bx, by, bz = rotate_inv(q, target_dir)
    perp = hypot(by, bz)
    theta = atan2(perp, bx)
    if theta < 1e-4:
        rate_xy_z = ZERO
    elif perp < 1e-6 and bx < 0.0:
        # 180-degree equilibrium: deterministic yaw turn around body +Z.
        rate_xy_z = (0.0, 0.0, 1.0)
    else:
        axis = normalize((0.0, -bz, by), fallback=(0.0, 0.0, 1.0))
        gain = clamp(2.2 * theta / max_rate_rad_s, 0.0, 1.0)
        rate_xy_z = scale(axis, gain)
    roll_cmd = 0.0
    if target_up_world is not None and theta < 0.35:
        up_dir = normalize(target_up_world)
        if up_dir != ZERO:
            ux, uy, uz = rotate_inv(q, up_dir)
            if hypot(uy, uz) > 1e-4:
                roll_err = atan2(-uy, uz)
                roll_cmd = clamp(1.8 * roll_err / max_rate_rad_s, -0.6, 0.6)
    return bounded((roll_cmd, rate_xy_z[1], rate_xy_z[2])), theta


@dataclass
class Motion:
    position: tuple = ZERO
    velocity: tuple = ZERO
    q: tuple = IDENTITY

    def advance(self, dt, body_force, mass, body_rate):
        acceleration = scale(rotate(self.q, body_force), 1 / mass)
        self.position = tuple(p + v*dt + a*dt*dt/2
                              for p, v, a in zip(self.position, self.velocity, acceleration))
        self.velocity = tuple(v + a*dt for v, a in zip(self.velocity, acceleration))
        speed = hypot(*body_rate)
        if speed:
            half_angle = speed * dt / 2
            dq = (cos(half_angle), *scale(body_rate, sin(half_angle) / speed))
            q = product(self.q, dq)
            self.q = scale(q, 1 / hypot(*q))

    def relative(self, target_position, target_velocity=ZERO):
        displacement = tuple(t - p for t, p in zip(target_position, self.position))
        relative_v = tuple(t - v for t, v in zip(target_velocity, self.velocity))
        distance = dist(target_position, self.position)
        closing = -sum(r*v for r, v in zip(displacement, relative_v)) / distance if distance else None
        return distance, hypot(*relative_v), closing
