"""Persistent Universe authoritative Python runtime package (PU-01+).

Strictly opt-in and isolated from legacy scenario Simulation behavior so all
existing scenarios, tutorials, campaign missions, Wire V1-V3, and replays
remain untouched.
"""
from .astrodynamics import (
    NumericIntegrationResult,
    OrbitalSummary,
    PropagationResult,
    ceres_hohmann_reference,
    compute_hill_radius_m,
    effective_navigation_radius_m,
    light_delay_seconds,
    multi_body_accel_bci,
    multi_body_accel_sol,
    navigation_primary_body,
    orbital_elements,
    propagate_numeric_adaptive,
    propagate_universal,
    solve_lambert_multi_rev,
    stumpff_c_s,
    third_body_perturbation_bci,
)
from .comms import CommsMessage, CommsRelayService
from .interplanetary import plan_interplanetary_transfer
from .clock import (
    MAX_SIM_TIME_NS,
    NS_PER_SECOND,
    TICK_HZ,
    UniverseClock,
    boundary_ns_for_tick,
    tick_for_sim_ns,
)
from .ephemeris import (
    CATALOGUE_VERSION_CERES,
    CATALOGUE_VERSION_SOL,
    CERES_GM_M3_S2,
    CERES_HIGH_DEPOT_RADIUS_M,
    CERES_LOW_DEPOT_RADIUS_M,
    CERES_RADIUS_M,
    SOL_REQUIRED_REGIONS,
    BodySpec,
    CelestialCatalogue,
    OrbitalElements,
    PortSpec,
    StationSpec,
    build_catalogue_params,
    build_sol_ceres_catalogue,
    build_sol_system_catalogue,
    resolve_catalogue_from_config,
    solve_kepler_elliptic,
)
from .sol_moons_data import (
    CORE_MOON_METADATA,
    PLANET_EXPECTED_MOON_COUNTS,
    build_sol_additional_moons,
    sol_moon_catalogue_summary,
)
from .frames import (
    AU_M,
    SOL_ICRF,
    FrameResolver,
    FrameTransform,
    StateVector,
    rebase_for_float32_render,
)
from .auth import AuthService, Principal, hash_secret, verify_secret
from .autonomy import AutonomyController, ManagedFlightPlan, PlanProgress
from .ceres_world import (
    DEFAULT_UNIVERSE_ID,
    CeresPersistentWorld,
    StationServiceLedger,
    create_ceres_universe,
    create_sol_universe,
    migrate_universe_catalogue,
    open_ceres_universe,
)
from .supply_network import (
    ProductionRecipe,
    RegionalSupplyNetwork,
    StationSupplyProfile,
    SupplyLink,
    audit_all_archetype_recipes,
    audit_recipe_conservation,
    build_sol_supply_network,
    default_station_stocks_for_catalogue,
    validate_regional_supply_network,
)
from .engineering import ENGINEERING_CLASSIFICATION, ShipEngineeringState, advance_engineering_interval
from .gateway_v2 import PersistentApiGateway
from .importer import import_legacy_checkpoint
from .migrations import SCHEMA_VERSION_LATEST, apply_migrations
from .planner import (
    LambertSolution,
    ManoeuvreStage,
    PlanCandidate,
    plan_continuous_burn,
    plan_station_transfer,
    solve_lambert_universal,
)
from .propulsion import (
    PROPULSION_PROFILES,
    PropulsionProfile,
    check_non_relativistic,
    get_propulsion_profile,
    propellant_required_kg,
    tsiolkovsky_dv,
)
from .recovery import OutageRecoveryManager
from .npc_logistics import DEFAULT_SOL_NPC_COUNT, NpcLogisticsDirector
from .trade import COMMODITY_SPECS, PhysicalTradeEngine
from .scheduler import VALID_FIDELITIES, HybridPropagationScheduler, HybridShipNode
from .wire_v4 import (
    MAX_WIRE_V4_FRAME_BYTES,
    WIRE_V4,
    ScopedReplicationChannel,
    WireV4LineDecoder,
    build_minimal_hello,
    encode_v4_frame,
    paginate_catalogue,
    paginate_trajectory_samples,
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
from .storage import (
    DatabaseQuarantineError,
    SingleWriterLockError,
    StorageBudgetError,
    UniverseStore,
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
    "COMMODITY_SPECS",
    "PhysicalTradeEngine",
    "DEFAULT_SOL_NPC_COUNT",
    "NpcLogisticsDirector",
]
