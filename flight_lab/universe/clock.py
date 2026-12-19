"""Exact integer-nanosecond universe clock with rational shared rates and debt tracking (ADR-078)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import math
import time
from typing import Callable

NS_PER_SECOND = 1_000_000_000
TICK_HZ = 60
MAX_SIM_TIME_NS = (1 << 63) - 1  # Signed 64-bit SQLite INTEGER ceiling (~292.47 years)
DEFAULT_ALLOWED_RATES = ((0, 1), (1, 1), (4, 1), (8, 1), (16, 1), (64, 1), (256, 1))


def boundary_ns_for_tick(tick_index: int) -> int:
    """Exact 60 Hz boundary n -> floor(n * 10^9 / 60) ns without rounded-tick drift."""
    if type(tick_index) is not int or tick_index < 0:
        raise ValueError(f"invalid_tick_index:{tick_index!r}")
    ns = (tick_index * NS_PER_SECOND) // TICK_HZ
    if ns > MAX_SIM_TIME_NS:
        raise OverflowError(f"sim_time_ns_overflow:{ns}")
    return ns


def tick_for_sim_ns(sim_time_ns: int) -> int:
    """Largest integer 60 Hz tick boundary n with boundary_ns_for_tick(n) <= sim_time_ns."""
    if type(sim_time_ns) is not int or sim_time_ns < 0 or sim_time_ns > MAX_SIM_TIME_NS:
        raise ValueError(f"invalid_sim_time_ns:{sim_time_ns!r}")
    n = (sim_time_ns * TICK_HZ) // NS_PER_SECOND
    while boundary_ns_for_tick(n + 1) <= sim_time_ns:
        n += 1
    while n > 0 and boundary_ns_for_tick(n) > sim_time_ns:
        n -= 1
    return n


def default_utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


@dataclass
class UniverseClock:
    """Shared universe clock separating monotonic wall anchors, integer logical time, and UTC logs."""

    sim_time_ns: int = 0
    tick_index: int = 0
    rate_num: int = 1
    rate_den: int = 1
    requested_rate_num: int = 1
    requested_rate_den: int = 1
    ephemeris_epoch_utc: str = "2026-01-01T00:00:00Z"
    ephemeris_j2000_tdb_s: float = 820_497_669.184  # 2026-01-01T00:00:00 TDB approx past J2000
    allowed_rates: tuple[tuple[int, int], ...] = DEFAULT_ALLOWED_RATES
    monotonic_ns_fn: Callable[[], int] = field(default=time.monotonic_ns, repr=False)
    utc_now_fn: Callable[[], str] = field(default=default_utc_iso, repr=False)
    last_wall_utc: str = ""
    rate_history: list[dict] = field(default_factory=list)
    subtick_rem_ns: int = 0

    # Ephemeral in-process monotonic anchor (NEVER persisted across restart!)
    _sim_anchor_ns: int = field(default=0, init=False, repr=False)
    _mono_anchor_ns: int = field(default=0, init=False, repr=False)
    _wall_rem_num: int = field(default=0, init=False, repr=False)
    _debt_ns: int = field(default=0, init=False, repr=False)
    _last_mono_ns: int = field(default=0, init=False, repr=False)

    def __post_init__(self) -> None:
        self._validate_time(self.sim_time_ns)
        self.subtick_rem_ns = int(self.subtick_rem_ns)
        if self.subtick_rem_ns < 0 or self.subtick_rem_ns > NS_PER_SECOND:
            raise ValueError(f"invalid_subtick_rem_ns:{self.subtick_rem_ns!r}")
        self._validate_rate(self.rate_num, self.rate_den)
        self._validate_rate(self.requested_rate_num, self.requested_rate_den)
        if self.tick_index == 0 and self.sim_time_ns > 0:
            self.tick_index = tick_for_sim_ns(self.sim_time_ns)
        now_m = int(self.monotonic_ns_fn())
        self._sim_anchor_ns = int(self.sim_time_ns) + int(self.subtick_rem_ns)
        self._mono_anchor_ns = now_m
        self._last_mono_ns = now_m
        self._wall_rem_num = 0
        self._debt_ns = 0
        if not self.last_wall_utc:
            self.last_wall_utc = str(self.utc_now_fn())

    @staticmethod
    def _validate_time(ns: int) -> None:
        if type(ns) is not int or ns < 0 or ns > MAX_SIM_TIME_NS:
            raise ValueError(f"invalid_sim_time_ns:{ns!r}")

    def _validate_rate(self, num: int, den: int) -> tuple[int, int]:
        if type(num) is not int or type(den) is not int or num < 0 or den <= 0:
            raise ValueError(f"invalid_rate:{num}/{den}")
        g = math.gcd(num, den)
        rn, rd = (0, 1) if num == 0 else (num // g, den // g)
        if self.allowed_rates and (rn, rd) not in self.allowed_rates:
            raise ValueError(f"rate_not_qualified:{rn}/{rd}")
        return rn, rd

    @property
    def paused(self) -> bool:
        return self.rate_num == 0

    @property
    def effective_rate(self) -> float:
        return float(self.rate_num) / float(self.rate_den)

    @property
    def requested_rate(self) -> float:
        return float(self.requested_rate_num) / float(self.requested_rate_den)

    @property
    def sim_time_s(self) -> float:
        return float(self.sim_time_ns) / float(NS_PER_SECOND)

    @property
    def debt_ns(self) -> int:
        return int(self._debt_ns)

    def dynamical_time_j2000_s(self) -> float:
        """Convert logical elapsed seconds + configured reference epoch to dynamical time past J2000."""
        return float(self.ephemeris_j2000_tdb_s) + self.sim_time_s

    def reanchor_now(self) -> None:
        """Anchor current committed logical time to the live monotonic clock without moving sim_time_ns."""
        now_m = int(self.monotonic_ns_fn())
        self._sim_anchor_ns = int(self.sim_time_ns) + int(self.subtick_rem_ns)
        self._mono_anchor_ns = now_m
        self._last_mono_ns = now_m
        self._wall_rem_num = 0
        self._debt_ns = 0
        self.last_wall_utc = str(self.utc_now_fn())

    def target_sim_time_ns(self) -> int:
        """Map live monotonic time to target logical time; immune to UTC/NTP clock jumps."""
        now_m = int(self.monotonic_ns_fn())
        # Guard against non-monotonic test clock glitches: never move backwards
        if now_m < self._last_mono_ns:
            now_m = self._last_mono_ns
        self._last_mono_ns = now_m
        if self.rate_num == 0:
            self._debt_ns = 0
            return int(self.sim_time_ns)
        elapsed_wall_ns = max(0, now_m - self._mono_anchor_ns)
        scaled_num = elapsed_wall_ns * self.rate_num + self._wall_rem_num
        delta_sim_ns = scaled_num // self.rate_den
        target = min(MAX_SIM_TIME_NS, self._sim_anchor_ns + delta_sim_ns)
        self._debt_ns = max(0, target - self.sim_time_ns)
        return target

    def set_rate(self, rate_num: int, rate_den: int = 1, *, reason: str = "admin", update_requested: bool = True) -> dict:
        """Commit a rational rate change at current committed logical time and re-anchor preserving remainder."""
        rn, rd = self._validate_rate(rate_num, rate_den)
        now_m = int(self.monotonic_ns_fn())
        if now_m < self._last_mono_ns:
            now_m = self._last_mono_ns
        self._last_mono_ns = now_m
        prev_num, prev_den = self.rate_num, self.rate_den
        # Preserve accumulated wall progress & rational remainder across rate transitions
        if prev_num > 0:
            elapsed_wall_ns = max(0, now_m - self._mono_anchor_ns)
            total_num = elapsed_wall_ns * prev_num + self._wall_rem_num
            delta_sim_ns = total_num // prev_den
            new_rem_prev = total_num % prev_den
            unpaid_target_ns = min(MAX_SIM_TIME_NS, self._sim_anchor_ns + delta_sim_ns)
            # Rescale remainder into new denominator cleanly: floor(rem / prev_den * rd)
            self._wall_rem_num = (new_rem_prev * rd) // prev_den
        else:
            unpaid_target_ns = int(self.sim_time_ns) + int(self.subtick_rem_ns)
            self._wall_rem_num = 0
        self._sim_anchor_ns = max(int(self.sim_time_ns) + int(self.subtick_rem_ns), unpaid_target_ns)
        self._mono_anchor_ns = now_m
        self.rate_num = rn
        self.rate_den = rd
        if update_requested:
            self.requested_rate_num = rn
            self.requested_rate_den = rd
        self._debt_ns = max(0, self._sim_anchor_ns - int(self.sim_time_ns)) if rn > 0 else 0
        self.last_wall_utc = str(self.utc_now_fn())
        entry = {
            "sim_time_ns": str(self.sim_time_ns),
            "tick_index": int(self.tick_index),
            "from_rate": f"{prev_num}/{prev_den}",
            "to_rate": f"{rn}/{rd}",
            "reason": str(reason),
            "wall_utc": self.last_wall_utc,
        }
        self.rate_history.append(entry)
        if len(self.rate_history) > 128:
            del self.rate_history[:-128]
        return entry

    def advance_to_tick(self, next_tick: int) -> int:
        """Commit logical time exactly to 60 Hz boundary `next_tick`."""
        if next_tick < self.tick_index:
            raise ValueError(f"clock_cannot_rewind:{next_tick}<{self.tick_index}")
        ns = boundary_ns_for_tick(next_tick)
        self.tick_index = int(next_tick)
        self.sim_time_ns = int(ns)
        self.last_wall_utc = str(self.utc_now_fn())
        self._debt_ns = max(0, self.target_sim_time_ns() - self.sim_time_ns) if self.rate_num > 0 else 0
        return ns

    def advance_to_ns(self, target_ns: int) -> int:
        """Commit logical time to an arbitrary non-decreasing nanosecond epoch (for hybrid event cuts)."""
        self._validate_time(target_ns)
        if target_ns < self.sim_time_ns:
            raise ValueError(f"clock_cannot_rewind:{target_ns}<{self.sim_time_ns}")
        self.sim_time_ns = int(target_ns)
        self.tick_index = tick_for_sim_ns(target_ns)
        self.subtick_rem_ns = 0
        self.last_wall_utc = str(self.utc_now_fn())
        return self.sim_time_ns

    def next_tick_boundary_ns(self) -> int:
        return boundary_ns_for_tick(self.tick_index + 1)

    def snapshot_dict(self) -> dict:
        return {
            "sim_time_ns": str(self.sim_time_ns),
            "sim_time_s": round(self.sim_time_s, 6),
            "tick_index": int(self.tick_index),
            "subtick_rem_ns": int(self.subtick_rem_ns),
            "rate": {"num": int(self.rate_num), "den": int(self.rate_den)},
            "requested_rate": {"num": int(self.requested_rate_num), "den": int(self.requested_rate_den)},
            "effective_rate": self.effective_rate,
            "paused": self.paused,
            "debt_ns": str(self._debt_ns),
            "last_wall_utc": self.last_wall_utc,
            "ephemeris_epoch_utc": self.ephemeris_epoch_utc,
        }

    def export_state(self) -> dict:
        """Persist logical clock & UTC anchor ONLY; never persist monotonic clock readings."""
        return {
            "sim_time_ns": int(self.sim_time_ns),
            "tick_index": int(self.tick_index),
            "subtick_rem_ns": int(self.subtick_rem_ns),
            "rate_num": int(self.rate_num),
            "rate_den": int(self.rate_den),
            "requested_rate_num": int(self.requested_rate_num),
            "requested_rate_den": int(self.requested_rate_den),
            "ephemeris_epoch_utc": self.ephemeris_epoch_utc,
            "ephemeris_j2000_tdb_s": float(self.ephemeris_j2000_tdb_s),
            "last_wall_utc": self.last_wall_utc,
            "rate_history": [dict(x) for x in self.rate_history],
        }

    @classmethod
    def from_state(
        cls,
        data: dict,
        *,
        monotonic_ns_fn: Callable[[], int] = time.monotonic_ns,
        utc_now_fn: Callable[[], str] = default_utc_iso,
        allowed_rates: tuple[tuple[int, int], ...] = DEFAULT_ALLOWED_RATES,
    ) -> "UniverseClock":
        clk = cls(
            sim_time_ns=int(data["sim_time_ns"]),
            tick_index=int(data.get("tick_index", tick_for_sim_ns(int(data["sim_time_ns"])))),
            rate_num=int(data.get("rate_num", 1)),
            rate_den=int(data.get("rate_den", 1)),
            requested_rate_num=int(data.get("requested_rate_num", data.get("rate_num", 1))),
            requested_rate_den=int(data.get("requested_rate_den", data.get("rate_den", 1))),
            ephemeris_epoch_utc=str(data.get("ephemeris_epoch_utc", "2026-01-01T00:00:00Z")),
            ephemeris_j2000_tdb_s=float(data.get("ephemeris_j2000_tdb_s", 820_497_669.184)),
            allowed_rates=allowed_rates,
            monotonic_ns_fn=monotonic_ns_fn,
            utc_now_fn=utc_now_fn,
            last_wall_utc=str(data.get("last_wall_utc", "")),
            rate_history=[dict(x) for x in data.get("rate_history", ())],
            subtick_rem_ns=int(data.get("subtick_rem_ns", 0)),
        )
        return clk
