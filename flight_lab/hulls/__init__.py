"""Declarative ship hull manifests, drydock loadouts, and startup capability validation."""
from .loadouts import (
    LOADOUT_PRESETS,
    VALID_LOADOUTS,
    apply_loadout_to_hull,
    get_loadout_preset,
    is_valid_loadout,
    list_all_loadouts,
)
from .schema import (
    VALID_HULLS,
    is_valid_hull,
    list_all_hulls,
    load_hull,
    validate_hull,
    validate_scenario_capabilities,
)

__all__ = [
    "LOADOUT_PRESETS",
    "VALID_HULLS",
    "VALID_LOADOUTS",
    "apply_loadout_to_hull",
    "get_loadout_preset",
    "is_valid_hull",
    "is_valid_loadout",
    "list_all_hulls",
    "list_all_loadouts",
    "load_hull",
    "validate_hull",
    "validate_scenario_capabilities",
]
