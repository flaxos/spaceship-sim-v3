"""SI inertial motion. Hamilton quaternions rotate body vectors into the world."""
from dataclasses import dataclass
from math import acos, asin, atan2, cos, degrees, dist, hypot, radians, sin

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


def heading_pitch_roll_to_axes(heading_deg, pitch_deg, roll_deg=0.0):
    """Convert clockwise navigation (heading, pitch, roll) deg into world (forward, up) unit axes."""
    h = radians(float(heading_deg) % 360.0)
    p = radians(clamp(float(pitch_deg), -90.0, 90.0))
    r = radians(float(roll_deg))
    ch, sh = cos(h), sin(h)
    cp, sp = cos(p), sin(p)
    fwd = normalize((cp * ch, -cp * sh, sp), fallback=(1.0, 0.0, 0.0))
    right_flat = (-sh, -ch, 0.0)
    up0 = normalize(cross(right_flat, fwd), fallback=(0.0, 0.0, 1.0))
    up = normalize(add(scale(up0, cos(r)), scale(right_flat, sin(r))), fallback=up0)
    return fwd, up


def attitude_euler_deg(q):
    """Return clockwise (heading_deg [0, 360), pitch_deg [-90, 90], roll_deg (-180, 180])."""
    fwd = rotate(q, (1.0, 0.0, 0.0))
    up_body = rotate(q, (0.0, 0.0, 1.0))
    pitch_deg = degrees(asin(clamp(fwd[2], -1.0, 1.0)))
    horiz = hypot(fwd[0], fwd[1])
    if horiz > 1e-4:
        heading_deg = degrees(atan2(-fwd[1], fwd[0])) % 360.0
    else:
        ref = scale(up_body, -1.0 if fwd[2] > 0.0 else 1.0)
        heading_deg = degrees(atan2(-ref[1], ref[0])) % 360.0 if hypot(ref[0], ref[1]) > 1e-4 else 0.0
    h = radians(heading_deg)
    right_flat = (-sin(h), -cos(h), 0.0)
    up0 = normalize(cross(right_flat, fwd), fallback=(0.0, 0.0, 1.0))
    roll_deg = degrees(atan2(dot(up_body, right_flat), dot(up_body, up0)))
    return heading_deg, pitch_deg, roll_deg


def _ff_omega_body(q, target_omega_world, target_up_world):
    if target_omega_world is None:
        return ZERO
    fb = rotate_inv(q, target_omega_world)
    return (fb[0] if target_up_world is not None else 0.0, fb[1], fb[2])


def attitude_rate_cmd(q, target_forward_world, max_rate_rad_s, target_up_world=None, target_omega_world=None):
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
    ff = _ff_omega_body(q, target_omega_world, target_up_world)
    inv_max = 1.0 / max(1e-4, max_rate_rad_s)
    return bounded((roll_cmd + ff[0] * inv_max, rate_xy_z[1] + ff[1] * inv_max, rate_xy_z[2] + ff[2] * inv_max)), theta


def attitude_torque_cmd(q, omega_body, target_forward_world, inertia_diag, max_torque_nm,
                        max_omega_rad_s, target_up_world=None, target_omega_world=None):
    """Return bounded dimensionless body torque [-1, 1]^3 and alignment error (rad)."""
    target_dir = normalize(target_forward_world)
    if target_dir == ZERO:
        return ZERO, 0.0
    bx, by, bz = rotate_inv(q, target_dir)
    perp = hypot(by, bz)
    theta = atan2(perp, bx)
    if theta < 1e-4:
        err_vec = ZERO
    elif perp < 1e-6 and bx < 0.0:
        err_vec = (0.0, 0.0, theta)
    else:
        axis = normalize((0.0, -bz, by), fallback=(0.0, 0.0, 1.0))
        err_vec = scale(axis, theta)

    roll_err = 0.0
    if target_up_world is not None and theta < 0.35:
        up_dir = normalize(target_up_world)
        if up_dir != ZERO:
            ux, uy, uz = rotate_inv(q, up_dir)
            if hypot(uy, uz) > 1e-4:
                roll_err = atan2(-uy, uz)
    full_err = (roll_err, err_vec[1], err_vec[2])
    e_norm = hypot(*full_err)
    if e_norm > 0.04:
        a_rot_min = max_torque_nm / max(1.0, max(inertia_diag))
        w_mag = min(max_omega_rad_s, (2.0 * 0.72 * a_rot_min * e_norm) ** 0.5)
    else:
        w_mag = min(max_omega_rad_s, 3.0 * e_norm)
    ff = _ff_omega_body(q, target_omega_world, target_up_world)
    w_des = add(scale(normalize(full_err), w_mag) if e_norm > 1e-5 else ZERO, ff)
    w_norm = norm(w_des)
    if w_norm > max_omega_rad_s:
        w_des = scale(w_des, max_omega_rad_s / w_norm)
    t_scale = max(1.0, float(max_torque_nm))
    raw = tuple(inertia_diag[i] * (w_des[i] - omega_body[i]) * 4.5 / t_scale for i in range(3))
    return bounded(raw), theta


@dataclass
class Motion:
    position: tuple = ZERO
    velocity: tuple = ZERO
    q: tuple = IDENTITY
    omega_body: tuple = ZERO
    inertia_diag: tuple = (420.0, 950.0, 950.0)

    def advance(self, dt, body_force, mass, body_rate):
        acceleration = scale(rotate(self.q, body_force), 1 / mass)
        self.position = tuple(p + v*dt + a*dt*dt/2
                              for p, v, a in zip(self.position, self.velocity, acceleration))
        self.velocity = tuple(v + a*dt for v, a in zip(self.velocity, acceleration))
        self.omega_body = tuple(body_rate)
        speed = hypot(*body_rate)
        if speed:
            half_angle = speed * dt / 2
            dq = (cos(half_angle), *scale(body_rate, sin(half_angle) / speed))
            q = product(self.q, dq)
            self.q = scale(q, 1 / hypot(*q))

    def _integrate_rotation(self, dt, body_torque):
        ix, iy, iz = self.inertia_diag
        wx, wy, wz = self.omega_body
        iw = (ix * wx, iy * wy, iz * wz)
        gyro = cross(self.omega_body, iw)
        alpha = (
            (body_torque[0] - gyro[0]) / max(1.0, ix),
            (body_torque[1] - gyro[1]) / max(1.0, iy),
            (body_torque[2] - gyro[2]) / max(1.0, iz),
        )
        w_next = tuple(w + a * dt for w, a in zip(self.omega_body, alpha))
        if hypot(*body_torque) == 0.0 and hypot(*w_next) < 1e-6:
            w_next = ZERO
        w_avg = tuple(0.5 * (w0 + w1) for w0, w1 in zip(self.omega_body, w_next))
        self.omega_body = w_next
        speed = hypot(*w_avg)
        if speed:
            half_angle = speed * dt / 2.0
            dq = (cos(half_angle), *scale(w_avg, sin(half_angle) / speed))
            q = product(self.q, dq)
            self.q = scale(q, 1.0 / hypot(*q))

    def advance_rigid(self, dt, world_force, mass, body_torque):
        """Advance linear world motion and Euler rigid-body rotation in body frame."""
        acceleration = scale(world_force, 1.0 / mass)
        self.position = tuple(p + v*dt + a*dt*dt/2
                              for p, v, a in zip(self.position, self.velocity, acceleration))
        self.velocity = tuple(v + a*dt for v, a in zip(self.velocity, acceleration))
        self._integrate_rotation(dt, body_torque)

    def advance_verlet(self, dt, world_force, mass, body_torque, accel_fn=None):
        """Symplectic Velocity Verlet linear integration + Euler rigid-body rotation."""
        if accel_fn is None:
            return self.advance_rigid(dt, world_force, mass, body_torque)
        thrust_acc = scale(world_force, 1.0 / mass)
        g0 = accel_fn(self.position)
        a0 = add(thrust_acc, g0)
        v_half = tuple(v + 0.5 * a * dt for v, a in zip(self.velocity, a0))
        self.position = tuple(p + vh * dt for p, vh in zip(self.position, v_half))
        g1 = accel_fn(self.position)
        a1 = add(thrust_acc, g1)
        self.velocity = tuple(vh + 0.5 * a * dt for vh, a in zip(v_half, a1))
        self._integrate_rotation(dt, body_torque)

    def relative(self, target_position, target_velocity=ZERO):
        displacement = tuple(t - p for t, p in zip(target_position, self.position))
        relative_v = tuple(t - v for t, v in zip(target_velocity, self.velocity))
        distance = dist(target_position, self.position)
        closing = -sum(r*v for r, v in zip(displacement, relative_v)) / distance if distance else None
        return distance, hypot(*relative_v), closing
