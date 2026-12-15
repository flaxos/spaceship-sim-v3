"""Persistent Universe authoritative Python runtime package (PU-01+).

Strictly opt-in and isolated from legacy scenario Simulation behavior so all
existing scenarios, tutorials, campaign missions, Wire V1-V3, and replays
remain untouched.
"""
from .clock import (
    MAX_SIM_TIME_NS,
    NS_PER_SECOND,
    TICK_HZ,
    UniverseClock,
    boundary_ns_for_tick,
    tick_for_sim_ns,
)
from .registry import (
    VALID_ENTITY_KINDS,
    VALID_ENTITY_LIFECYCLES,
    EntityRecord,
    UniverseRegistry,
)
from .runtime import (
    MANUAL_WATCHDOG_ACTIVE_TICKS,
    MANUAL_WATCHDOG_WALL_NS,
    VALID_UNIVERSE_LIFECYCLES,
    UniverseRuntime,
)

__all__ = [
    "MAX_SIM_TIME_NS",
    "NS_PER_SECOND",
    "TICK_HZ",
    "MANUAL_WATCHDOG_ACTIVE_TICKS",
    "MANUAL_WATCHDOG_WALL_NS",
    "VALID_ENTITY_KINDS",
    "VALID_ENTITY_LIFECYCLES",
    "VALID_UNIVERSE_LIFECYCLES",
    "UniverseClock",
    "boundary_ns_for_tick",
    "tick_for_sim_ns",
    "EntityRecord",
    "UniverseRegistry",
    "UniverseRuntime",
]
