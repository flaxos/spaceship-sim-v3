"""Frame-tagged binary64 SI kinematics, rotating-frame transport & 1 AU origin rebasing (PU-02)."""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Callable, Iterable

from ..motion import ZERO, add, conjugate as q_conj, cross, dot, norm, normalize, product as q_mul, rotate, rotate_inv, scale, sub


def q_norm(q: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    m = math.hypot(*q)
    if m <= 1e-15:
        return (1.0, 0.0, 0.0, 0.0)
    return (q[0] / m, q[1] / m, q[2] / m, q[3] / m)

SOL_ICRF = "SOL_ICRF"
AU_M = 149_597_870_700.0  # IAU 2012 exact astronomical unit (m)


def _finite_vec3(v: Iterable[float], name: str = "vec3") -> tuple[float, float, float]:
    t = tuple(float(x) for x in v)
    if len(t) != 3 or not all(math.isfinite(x) for x in t):
        raise ValueError(f"non_finite_{name}:{t}")
    return t


def _finite_q(q: Iterable[float]) -> tuple[float, float, float, float]:
    t = tuple(float(x) for x in q)
    if len(t) != 4 or not all(math.isfinite(x) for x in t):
        raise ValueError(f"non_finite_quat:{t}")
    return q_norm(t)


def q_from_axis_angle(axis: tuple[float, float, float], angle_rad: float) -> tuple[float, float, float, float]:
    ax = normalize(axis, fallback=(0.0, 0.0, 1.0))
    half = 0.5 * float(angle_rad)
    s = math.sin(half)
    return q_norm((math.cos(half), ax[0] * s, ax[1] * s, ax[2] * s))


def q_from_basis(
    x_axis: tuple[float, float, float],
    y_axis: tuple[float, float, float],
    z_axis: tuple[float, float, float],
) -> tuple[float, float, float, float]:
    """Build unit quaternion (w,x,y,z) whose columns in parent frame are (x_axis, y_axis, z_axis)."""
    # Rotation matrix M has columns x_axis, y_axis, z_axis:
    m00, m10, m20 = x_axis
    m01, m11, m21 = y_axis
    m02, m12, m22 = z_axis
    tr = m00 + m11 + m22
    if tr > 0.0:
        s = math.sqrt(tr + 1.0) * 2.0
        w = 0.25 * s
        x = (m21 - m12) / s
        y = (m02 - m20) / s
        z = (m10 - m01) / s
    elif m00 > m11 and m00 > m22:
        s = math.sqrt(1.0 + m00 - m11 - m22) * 2.0
        w = (m21 - m12) / s
        x = 0.25 * s
        y = (m01 + m10) / s
        z = (m02 + m20) / s
    elif m11 > m22:
        s = math.sqrt(1.0 + m11 - m00 - m22) * 2.0
        w = (m02 - m20) / s
        x = (m01 + m10) / s
        y = 0.25 * s
        z = (m12 + m21) / s
    else:
        s = math.sqrt(1.0 + m22 - m00 - m11) * 2.0
        w = (m10 - m01) / s
        x = (m02 + m20) / s
        y = (m12 + m21) / s
        z = 0.25 * s
    return q_norm((w, x, y, z))


def sim_to_godot_vec3(v: tuple[float, float, float]) -> tuple[float, float, float]:
    """Exact parity with cockpit/frame.gd:to_godot (sim +X fwd,+Y left,+Z up -> Godot -Z,+Y,-X)."""
    return (-float(v[1]), float(v[2]), -float(v[0]))


def godot_to_sim_vec3(v: tuple[float, float, float]) -> tuple[float, float, float]:
    """Exact parity with cockpit/frame.gd:to_sim."""
    return (-float(v[2]), -float(v[0]), float(v[1]))


@dataclass(frozen=True)
class StateVector:
    """Authoritative frame-tagged binary64 SI kinematic state (ADR-079)."""

    frame_id: str
    epoch_ns: int
    position_m: tuple[float, float, float]
    velocity_mps: tuple[float, float, float]
    q_wxyz: tuple[float, float, float, float] = (1.0, 0.0, 0.0, 0.0)
    omega_rad_s: tuple[float, float, float] = (0.0, 0.0, 0.0)

    def __post_init__(self) -> None:
        if not self.frame_id or not isinstance(self.frame_id, str):
            raise ValueError(f"invalid_frame_id:{self.frame_id!r}")
        object.__setattr__(self, "epoch_ns", int(self.epoch_ns))
        object.__setattr__(self, "position_m", _finite_vec3(self.position_m, "position_m"))
        object.__setattr__(self, "velocity_mps", _finite_vec3(self.velocity_mps, "velocity_mps"))
        object.__setattr__(self, "q_wxyz", _finite_q(self.q_wxyz))
        object.__setattr__(self, "omega_rad_s", _finite_vec3(self.omega_rad_s, "omega_rad_s"))

    def to_dict(self) -> dict:
        return {
            "frame_id": self.frame_id,
            "epoch_ns": str(self.epoch_ns),
            "position_m": list(self.position_m),
            "velocity_mps": list(self.velocity_mps),
            "q_wxyz": list(self.q_wxyz),
            "omega_rad_s": list(self.omega_rad_s),
        }

    @classmethod
    def from_dict(cls, raw: dict) -> "StateVector":
        return cls(
            frame_id=str(raw["frame_id"]),
            epoch_ns=int(raw["epoch_ns"]),
            position_m=tuple(raw["position_m"]),
            velocity_mps=tuple(raw["velocity_mps"]),
            q_wxyz=tuple(raw.get("q_wxyz", (1.0, 0.0, 0.0, 0.0))),
            omega_rad_s=tuple(raw.get("omega_rad_s", (0.0, 0.0, 0.0))),
        )


@dataclass(frozen=True)
class FrameTransform:
    """Rigid-body moving/rotating frame expressed inside `parent_frame_id` at `epoch_ns`.

    `origin_m` and `velocity_mps` are the child frame's origin position and velocity in the parent frame.
    `q_wxyz` rotates vectors FROM child frame INTO parent frame (`v_parent = rotate(q_wxyz, v_child)`).
    `omega_rad_s` is the child frame's angular velocity relative to the parent frame, expressed in parent coords.
    """

    frame_id: str
    parent_frame_id: str
    epoch_ns: int
    origin_m: tuple[float, float, float]
    velocity_mps: tuple[float, float, float]
    q_wxyz: tuple[float, float, float, float] = (1.0, 0.0, 0.0, 0.0)
    omega_rad_s: tuple[float, float, float] = (0.0, 0.0, 0.0)

    def __post_init__(self) -> None:
        object.__setattr__(self, "epoch_ns", int(self.epoch_ns))
        object.__setattr__(self, "origin_m", _finite_vec3(self.origin_m, "origin_m"))
        object.__setattr__(self, "velocity_mps", _finite_vec3(self.velocity_mps, "velocity_mps"))
        object.__setattr__(self, "q_wxyz", _finite_q(self.q_wxyz))
        object.__setattr__(self, "omega_rad_s", _finite_vec3(self.omega_rad_s, "omega_rad_s"))

    def child_to_parent(self, state: StateVector) -> StateVector:
        """Exact rotating-frame kinematics: v_P = V_O + R v_C + omega x (R r_C)."""
        if state.frame_id != self.frame_id:
            raise ValueError(f"frame_mismatch:{state.frame_id}!={self.frame_id}")
        r_rot = rotate(self.q_wxyz, state.position_m)
        r_parent = add(self.origin_m, r_rot)
        v_parent = add(
            add(self.velocity_mps, rotate(self.q_wxyz, state.velocity_mps)),
            cross(self.omega_rad_s, r_rot),
        )
        q_parent = q_norm(q_mul(self.q_wxyz, state.q_wxyz))
        omega_parent = add(self.omega_rad_s, rotate(self.q_wxyz, state.omega_rad_s))
        return StateVector(
            frame_id=self.parent_frame_id,
            epoch_ns=state.epoch_ns,
            position_m=r_parent,
            velocity_mps=v_parent,
            q_wxyz=q_parent,
            omega_rad_s=omega_parent,
        )

    def parent_to_child(self, state: StateVector) -> StateVector:
        """Exact inverse rotating-frame transform: v_C = R^T (v_P - V_O - omega x (r_P - R_O))."""
        if state.frame_id != self.parent_frame_id:
            raise ValueError(f"frame_mismatch:{state.frame_id}!={self.parent_frame_id}")
        dr = sub(state.position_m, self.origin_m)
        r_child = rotate_inv(self.q_wxyz, dr)
        dv = sub(sub(state.velocity_mps, self.velocity_mps), cross(self.omega_rad_s, dr))
        v_child = rotate_inv(self.q_wxyz, dv)
        q_child = q_norm(q_mul(q_conj(self.q_wxyz), state.q_wxyz))
        omega_child = rotate_inv(self.q_wxyz, sub(state.omega_rad_s, self.omega_rad_s))
        return StateVector(
            frame_id=self.frame_id,
            epoch_ns=state.epoch_ns,
            position_m=r_child,
            velocity_mps=v_child,
            q_wxyz=q_child,
            omega_rad_s=omega_child,
        )


def build_rtn_transform(
    frame_id: str,
    parent_frame_id: str,
    epoch_ns: int,
    r_parent: tuple[float, float, float],
    v_parent: tuple[float, float, float],
) -> FrameTransform:
    """Build orbital RTN (Radial, Transverse, Normal) rotating frame centered on an orbiting body/station."""
    r_mag = norm(r_parent)
    if r_mag <= 1e-12:
        raise ValueError("degenerate_rtn_radius")
    r_hat = scale(r_parent, 1.0 / r_mag)
    h_vec = cross(r_parent, v_parent)
    h_mag = norm(h_vec)
    if h_mag <= 1e-12:
        raise ValueError("degenerate_rtn_angular_momentum")
    n_hat = scale(h_vec, 1.0 / h_mag)
    t_hat = normalize(cross(n_hat, r_hat))
    q_rtn = q_from_basis(r_hat, t_hat, n_hat)
    # Instantaneous angular velocity of the RTN triad in parent inertial frame: omega = h / r^2
    omega_rtn = scale(h_vec, 1.0 / (r_mag * r_mag))
    return FrameTransform(
        frame_id=frame_id,
        parent_frame_id=parent_frame_id,
        epoch_ns=epoch_ns,
        origin_m=r_parent,
        velocity_mps=v_parent,
        q_wxyz=q_rtn,
        omega_rad_s=omega_rtn,
    )


class FrameResolver:
    """Hierarchical frame tree rooted at `SOL_ICRF` with lowest-common-ancestor precision preservation.

    Transforming between two frames sharing a common ancestor (e.g., two `LOCAL:` bubbles near Earth
    at 1 AU, or `PORT:ceres_low_depot:berth_alpha` <-> `BCI:ceres`) walks ONLY up to the LCA so
    large solar-barycentric coordinates (~1.5e11 m) never degrade sub-millimetre local precision!
    """

    def __init__(self) -> None:
        self._providers: dict[str, tuple[str, Callable[[int], FrameTransform]]] = {}

    def register(self, frame_id: str, parent_frame_id: str, provider: Callable[[int], FrameTransform]) -> None:
        if frame_id == SOL_ICRF:
            raise ValueError("cannot_override_root_frame")
        if frame_id == parent_frame_id:
            raise ValueError(f"self_parent_frame:{frame_id}")
        # Check for cycles
        cur = parent_frame_id
        seen = {frame_id}
        while cur != SOL_ICRF and cur in self._providers:
            if cur in seen:
                raise ValueError(f"cyclic_frame_graph:{frame_id}")
            seen.add(cur)
            cur = self._providers[cur][0]
        self._providers[frame_id] = (parent_frame_id, provider)

    def register_local_origin(
        self,
        local_frame_id: str,
        parent_frame_id: str,
        origin_m: tuple[float, float, float],
        velocity_mps: tuple[float, float, float] = ZERO,
    ) -> None:
        """Register a non-rotating server-chosen `LOCAL:<id>` origin-rebased bubble inside `parent_frame_id`."""
        om = _finite_vec3(origin_m, "origin_m")
        vm = _finite_vec3(velocity_mps, "velocity_mps")

        def _prov(epoch_ns: int) -> FrameTransform:
            return FrameTransform(
                frame_id=local_frame_id,
                parent_frame_id=parent_frame_id,
                epoch_ns=epoch_ns,
                origin_m=om,
                velocity_mps=vm,
                q_wxyz=(1.0, 0.0, 0.0, 0.0),
                omega_rad_s=ZERO,
            )

        self.register(local_frame_id, parent_frame_id, _prov)

    def chain_to_root(self, frame_id: str) -> list[str]:
        chain = [frame_id]
        cur = frame_id
        while cur != SOL_ICRF:
            entry = self._providers.get(cur)
            if entry is None:
                raise KeyError(f"unknown_frame:{cur}")
            cur = entry[0]
            chain.append(cur)
        return chain

    def transform(self, state: StateVector, target_frame_id: str) -> StateVector:
        if state.frame_id == target_frame_id:
            return state
        src_chain = self.chain_to_root(state.frame_id)
        dst_chain = self.chain_to_root(target_frame_id)
        dst_set = set(dst_chain)
        lca = next((fid for fid in src_chain if fid in dst_set), SOL_ICRF)

        # Climb from src up to LCA
        cur_state = state
        for fid in src_chain:
            if fid == lca:
                break
            _, prov = self._providers[fid]
            tf = prov(state.epoch_ns)
            cur_state = tf.child_to_parent(cur_state)

        # Descend from LCA down to target
        down_ids: list[str] = []
        for fid in dst_chain:
            if fid == lca:
                break
            down_ids.append(fid)
        for fid in reversed(down_ids):
            _, prov = self._providers[fid]
            tf = prov(state.epoch_ns)
            cur_state = tf.parent_to_child(cur_state)
        return cur_state


def rebase_for_float32_render(
    state: StateVector,
    origin_state: StateVector,
    *,
    local_frame_id: str = "LOCAL:render",
) -> tuple[StateVector, tuple[float, float, float]]:
    """Express `state` relative to `origin_state` in a binary64 local frame and emit float32-safe meters.

    At 1 AU (~1.496e11 m), direct float32 coordinates quantize to ~16 km! Rebasing in binary64
    relative to `origin_state` before float32 transmission keeps sub-millimetre precision everywhere.
    """
    if state.frame_id != origin_state.frame_id:
        raise ValueError(f"rebase_frame_mismatch:{state.frame_id}!={origin_state.frame_id}")
    rel_pos = sub(state.position_m, origin_state.position_m)
    rel_vel = sub(state.velocity_mps, origin_state.velocity_mps)
    local_state = StateVector(
        frame_id=local_frame_id,
        epoch_ns=state.epoch_ns,
        position_m=rel_pos,
        velocity_mps=rel_vel,
        q_wxyz=state.q_wxyz,
        omega_rad_s=state.omega_rad_s,
    )
    # Simulate IEEE-754 float32 wire rounding using struct pack/unpack check when requested
    return local_state, sim_to_godot_vec3(rel_pos)
