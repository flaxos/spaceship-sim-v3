"""Built-In Creation Suite, Shipyard Studio, Mission Editor & Content Overlay Registry (CS-01..CS-08 · ADR-095..ADR-096)."""
from .mission_editor import (
    auto_resolve_spawn_overlaps,
    build_preset_mission,
    compute_circular_orbit_state,
    evaluate_mission_design,
    oriented_box_overlap,
)
from .registry import ContentRegistry, get_content_registry, resolve_content_dir
from .shipyard_validator import (
    STOCK_VISUAL_MODELS,
    evaluate_shipyard_design,
    propulsion_profile_from_dict,
    validate_custom_engine_spec,
)
from .studio_server import CreatorStudioServer, dispatch_creator_api
from .weapons_schema import (
    STOCK_PDCS,
    STOCK_WEAPONS,
    compute_pdc_sphere_coverage_pct,
    validate_pdc_spec,
    validate_weapon_spec,
)

__all__ = [
    "ContentRegistry",
    "CreatorStudioServer",
    "STOCK_PDCS",
    "STOCK_VISUAL_MODELS",
    "STOCK_WEAPONS",
    "auto_resolve_spawn_overlaps",
    "build_preset_mission",
    "compute_circular_orbit_state",
    "compute_pdc_sphere_coverage_pct",
    "dispatch_creator_api",
    "evaluate_mission_design",
    "evaluate_shipyard_design",
    "get_content_registry",
    "oriented_box_overlap",
    "propulsion_profile_from_dict",
    "resolve_content_dir",
    "validate_custom_engine_spec",
    "validate_pdc_spec",
    "validate_weapon_spec",
]
