"""SI inertial motion. Hamilton quaternions rotate body vectors into the world."""
from dataclasses import dataclass
from math import cos, dist, hypot, sin

ZERO = (0.0, 0.0, 0.0)
IDENTITY = (1.0, 0.0, 0.0, 0.0)


def bounded(vector):
    length = hypot(*vector)
    return tuple(component / max(1.0, length) for component in vector)


def scale(vector, factor):
    return tuple(component * factor for component in vector)


def product(p, q):
    w, x, y, z = p
    s, a, b, c = q
    return (w*s - x*a - y*b - z*c,
            w*a + x*s + y*c - z*b,
            w*b - x*c + y*s + z*a,
            w*c + x*b - y*a + z*s)


def rotate(q, vector):
    inverse = (q[0], -q[1], -q[2], -q[3])
    return product(product(q, (0.0, *vector)), inverse)[1:]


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
