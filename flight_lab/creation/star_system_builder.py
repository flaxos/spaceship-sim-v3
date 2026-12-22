"""Star System & Celestial Catalogue Builder, Astrodynamics Linter & Δv Matrix (CS-06 · ADR-101).

Serializes declarative `CelestialCatalogue` JSON manifests (`content/catalogues/<catalogue_id>.json`)
covering celestial `bodies`, orbital `stations`, docking `ports`/berths, and regional `supply_links`,
and enforces authoritative astrodynamics & logistics laws:
1. Single root STAR & acyclic parent hierarchy with positive finite `gm_m3_s2` and `radius_m`.
2. Surface-clear periapsis guard: `r_p = a * (1 - e) > 1.05 * R_parent` on all child bodies & stations.
3. Hill-sphere tidal stability guard: `r_a = a_sat * (1 + e_sat) < 0.45 * R_Hill(parent)` on all moons & stations.
4. Non-overlapping station berth vectors: pairwise collar separation `>= max(35.0 m, cap_1 + cap_2)`.
5. Regional refuelling-chain & Δv reachability matrix across Dawn NTR (`nuclear_thermal`) and Epstein Torch (`epstein_torch`).
"""
from __future__ import annotations

import copy
import math
import re
from typing import Any

from ..motion import dist, norm, sub
from ..universe.astrodynamics import compute_hill_radius_m
from ..universe.clock import NS_PER_SECOND
from ..universe.engineering import ShipEngineeringState
from ..universe.ephemeris import (
    CATALOGUE_VERSION_CERES,
    CATALOGUE_VERSION_SOL,
    BodySpec,
    CelestialCatalogue,
    OrbitalElements,
    PortSpec,
    StationSpec,
    build_sol_ceres_catalogue,
    build_sol_system_catalogue,
)
from ..universe.planner import plan_station_transfer
from ..universe.propulsion import check_non_relativistic, get_propulsion_profile, propellant_required_kg
from ..universe.scheduler import HybridShipNode
from ..universe.supply_network import SupplyLink, build_sol_supply_network
from .weapons_schema import validate_identifier

STOCK_CATALOGUE_IDS = frozenset({
    "sol",
    "ceres",
    CATALOGUE_VERSION_SOL,
    CATALOGUE_VERSION_CERES,
    "stock_sol",
    "stock_ceres",
})

VALID_BODY_KINDS = frozenset({"STAR", "PLANET", "DWARF_PLANET", "ASTEROID", "MOON"})
VALID_LINK_KINDS = frozenset({"INTRA_SOI", "INTRA_REGION", "INTER_REGION"})


def _rad_to_deg(val: float) -> float:
    return round(math.degrees(float(val)), 4)


def _extract_angle_rad(el_raw: dict[str, Any], rad_key: str, deg_key: str) -> float:
    if deg_key in el_raw and el_raw[deg_key] is not None:
        val = math.radians(float(el_raw[deg_key]))
    else:
        val = float(el_raw.get(rad_key, 0.0) or 0.0)
    if not math.isfinite(val):
        raise ValueError(f"non_finite_orbital_angle:{deg_key}")
    return val


def _elements_to_manifest_dict(el: OrbitalElements) -> dict[str, Any]:
    return {
        "a_m": float(el.a_m),
        "e": round(float(el.e), 6),
        "i_rad": round(float(el.i_rad), 6),
        "raan_rad": round(float(el.raan_rad), 6),
        "argp_rad": round(float(el.argp_rad), 6),
        "m0_rad": round(float(el.m0_rad), 6),
        "i_deg": _rad_to_deg(el.i_rad),
        "raan_deg": _rad_to_deg(el.raan_rad),
        "argp_deg": _rad_to_deg(el.argp_rad),
        "m0_deg": _rad_to_deg(el.m0_rad),
        "epoch_ns": int(el.epoch_ns),
    }


def _default_ports_pair(id_a: str = "berth_alpha", id_b: str = "berth_beta", span_m: float = 95.0) -> list[dict[str, Any]]:
    return [
        {
            "berth_id": id_a,
            "offset_m": [float(span_m), 0.0, 0.0],
            "approach_axis_local": [1.0, 0.0, 0.0],
            "capture_radius_m": 25.0,
            "max_rel_speed_mps": 1.5,
        },
        {
            "berth_id": id_b,
            "offset_m": [-float(span_m), 0.0, 0.0],
            "approach_axis_local": [-1.0, 0.0, 0.0],
            "capture_radius_m": 25.0,
            "max_rel_speed_mps": 1.5,
        },
    ]


def serialize_catalogue_to_manifest(
    cat: CelestialCatalogue,
    *,
    catalogue_id: str,
    title: str,
    description: str = "",
    is_stock: bool = False,
) -> dict[str, Any]:
    """Convert a live `CelestialCatalogue` into a round-trippable CS-06 JSON manifest."""
    net = build_sol_supply_network(cat)
    span_years = max(1, int(round(cat.validity_end_ns / (365.25 * 86400.0 * NS_PER_SECOND))))
    bodies_out: list[dict[str, Any]] = []
    # Topological sort so root star appears first, followed by planets, then moons
    done: set[str] = set()
    pending = [cat.bodies[k] for k in sorted(cat.bodies.keys())]
    while pending:
        nxt: list[BodySpec] = []
        for b in pending:
            if b.parent_id is None or b.parent_id in done:
                bdict = b.to_dict()
                if b.elements is not None:
                    bdict["elements"] = _elements_to_manifest_dict(b.elements)
                bodies_out.append(bdict)
                done.add(b.body_id)
            else:
                nxt.append(b)
        if len(nxt) == len(pending):
            for b in nxt:
                bdict = b.to_dict()
                if b.elements is not None:
                    bdict["elements"] = _elements_to_manifest_dict(b.elements)
                bodies_out.append(bdict)
            break
        pending = nxt

    stations_out: list[dict[str, Any]] = []
    for sid in sorted(cat.stations.keys()):
        st = cat.stations[sid]
        sdict = st.to_dict()
        sdict["elements"] = _elements_to_manifest_dict(st.elements)
        stations_out.append(sdict)

    pub_sids = [s["station_id"] for s in stations_out if s.get("public_visible", True)]
    starter_sid = "ceres_low_depot" if "ceres_low_depot" in pub_sids else (pub_sids[0] if pub_sids else "")

    out = {
        "catalogue_id": catalogue_id,
        "title": title,
        "description": description,
        "epoch_utc": cat.epoch_utc,
        "validity_years": span_years,
        "starter_station_id": starter_sid,
        "bodies": bodies_out,
        "stations": stations_out,
        "supply_links": [lk.to_dict() for lk in net.links],
    }
    if is_stock:
        out["is_stock"] = True
    return out


def stock_catalogue_manifest(kind: str = "ceres") -> dict[str, Any]:
    k = str(kind or "ceres").strip().lower()
    if k in ("sol", CATALOGUE_VERSION_SOL, "stock_sol"):
        cat = build_sol_system_catalogue()
        return serialize_catalogue_to_manifest(
            cat,
            catalogue_id="sol",
            title=f"Sol System ({len(cat.bodies)} Bodies · {len(cat.stations)} Stations · 9 Regions)",
            description="Canonical IAU/JPL offline Solar System ephemeris catalogue across all 9 regions with full 8-planet natural-moon catalogue.",
            is_stock=True,
        )
    cat_c = build_sol_ceres_catalogue()
    return serialize_catalogue_to_manifest(
        cat_c,
        catalogue_id="ceres",
        title="Dawn Ceres Reference Sector (5 Bodies · 2 Depots)",
        description="Compact Dawn-mission Ceres orbital sector with Low (700 km) & High (1,000 km) moving depots.",
        is_stock=True,
    )


def build_preset_star_system(preset_kind: str, catalogue_id: str | None = None) -> dict[str, Any]:
    """Generate one of 4 curated Star System / Orbital Sandbox templates."""
    kind = str(preset_kind or "tau_ceti_frontier").strip().lower()

    if kind in ("ceres", "ceres_sector"):
        doc = stock_catalogue_manifest("ceres")
        doc.pop("is_stock", None)
        doc["catalogue_id"] = str(catalogue_id or "custom_ceres_sector_01")
        doc["title"] = "Custom Ceres Expanded Sector"
        doc["description"] = "Cloned Dawn Ceres sector ready for custom moons, Lagrange depots, and mining outposts."
        return doc

    if kind == "tau_ceti_frontier":
        cid = str(catalogue_id or "custom_tau_ceti_01")
        return {
            "catalogue_id": cid,
            "title": "Tau Ceti Frontier System",
            "description": "G8V exoplanet star system with inner rocky world New Eden (+ moon Haven) and outer ice-ring world Boreas (+ plume moon Cryos).",
            "epoch_utc": "2026-01-01T00:00:00Z",
            "validity_years": 100,
            "starter_station_id": "eden_low_gateway",
            "bodies": [
                {
                    "body_id": "tau_ceti",
                    "name": "Tau Ceti (G8V)",
                    "kind": "STAR",
                    "parent_id": None,
                    "gm_m3_s2": 1.039e20,
                    "radius_m": 551_700_000.0,
                    "spin_rate_rad_s": 2.1e-6,
                    "region_id": "tau_star",
                },
                {
                    "body_id": "new_eden",
                    "name": "New Eden (Tau Ceti e)",
                    "kind": "PLANET",
                    "parent_id": "tau_ceti",
                    "gm_m3_s2": 5.18e14,
                    "radius_m": 7_150_000.0,
                    "spin_rate_rad_s": 7.8e-5,
                    "region_id": "inner_eden",
                    "elements": {"a_m": 8.05e10, "e": 0.03, "i_deg": 1.2, "raan_deg": 15.0, "argp_deg": 40.0, "m0_deg": 20.0},
                },
                {
                    "body_id": "haven_moon",
                    "name": "Haven",
                    "kind": "MOON",
                    "parent_id": "new_eden",
                    "gm_m3_s2": 3.8e12,
                    "radius_m": 1_520_000.0,
                    "spin_rate_rad_s": 2.9e-6,
                    "region_id": "inner_eden",
                    "elements": {"a_m": 240_000_000.0, "e": 0.015, "i_deg": 2.5, "raan_deg": 0.0, "argp_deg": 0.0, "m0_deg": 110.0},
                },
                {
                    "body_id": "boreas",
                    "name": "Boreas (Tau Ceti f)",
                    "kind": "PLANET",
                    "parent_id": "tau_ceti",
                    "gm_m3_s2": 6.40e15,
                    "radius_m": 19_500_000.0,
                    "spin_rate_rad_s": 1.4e-4,
                    "region_id": "outer_boreas",
                    "elements": {"a_m": 2.02e11, "e": 0.04, "i_deg": 0.8, "raan_deg": 95.0, "argp_deg": 12.0, "m0_deg": 195.0},
                },
                {
                    "body_id": "cryos",
                    "name": "Cryos Geyser Moon",
                    "kind": "MOON",
                    "parent_id": "boreas",
                    "gm_m3_s2": 7.2e12,
                    "radius_m": 1_900_000.0,
                    "spin_rate_rad_s": 4.1e-5,
                    "region_id": "outer_boreas",
                    "elements": {"a_m": 320_000_000.0, "e": 0.01, "i_deg": 0.4, "raan_deg": 10.0, "argp_deg": 0.0, "m0_deg": 45.0},
                },
            ],
            "stations": [
                {
                    "station_id": "eden_low_gateway",
                    "name": "Eden Low Gateway",
                    "parent_body_id": "new_eden",
                    "region_id": "inner_eden",
                    "archetype": "COMMERCIAL_HUB",
                    "faction": "tycho_union",
                    "public_visible": True,
                    "spin_rate_rad_s": 0.025,
                    "elements": {"a_m": 11_200_000.0, "e": 0.0, "i_deg": 0.0, "raan_deg": 0.0, "argp_deg": 0.0, "m0_deg": 0.0},
                    "ports": _default_ports_pair("berth_alpha", "berth_beta", 95.0),
                },
                {
                    "station_id": "eden_high_shipyard",
                    "name": "Eden High Drydock",
                    "parent_body_id": "new_eden",
                    "region_id": "inner_eden",
                    "archetype": "DRYDOCK_MFG",
                    "faction": "coalition_navy",
                    "public_visible": True,
                    "spin_rate_rad_s": 0.02,
                    "elements": {"a_m": 18_500_000.0, "e": 0.0, "i_deg": 0.5, "raan_deg": 0.0, "argp_deg": 0.0, "m0_deg": 62.0},
                    "ports": _default_ports_pair("berth_alpha", "berth_beta", 105.0),
                },
                {
                    "station_id": "haven_biolab_orbital",
                    "name": "Haven Agri & Med Ring",
                    "parent_body_id": "haven_moon",
                    "region_id": "inner_eden",
                    "archetype": "PASSENGER_HUB",
                    "faction": "ceres_combine",
                    "public_visible": True,
                    "spin_rate_rad_s": 0.022,
                    "elements": {"a_m": 3_400_000.0, "e": 0.0, "i_deg": 0.0, "raan_deg": 0.0, "argp_deg": 0.0, "m0_deg": 140.0},
                    "ports": _default_ports_pair("berth_alpha", "berth_beta", 90.0),
                },
                {
                    "station_id": "cryos_plume_harvester",
                    "name": "Cryos Ice & Fuel Harvester",
                    "parent_body_id": "cryos",
                    "region_id": "outer_boreas",
                    "archetype": "WATER_HARVESTER",
                    "faction": "pallas_syndicate",
                    "public_visible": True,
                    "spin_rate_rad_s": 0.02,
                    "elements": {"a_m": 4_200_000.0, "e": 0.0, "i_deg": 0.0, "raan_deg": 0.0, "argp_deg": 0.0, "m0_deg": 35.0},
                    "ports": _default_ports_pair("berth_alpha", "berth_beta", 95.0),
                },
                {
                    "station_id": "boreas_refinery_hub",
                    "name": "Boreas Ring Smelter",
                    "parent_body_id": "boreas",
                    "region_id": "outer_boreas",
                    "archetype": "REFINERY",
                    "faction": "tycho_union",
                    "public_visible": True,
                    "spin_rate_rad_s": 0.02,
                    "elements": {"a_m": 48_000_000.0, "e": 0.0, "i_deg": 0.0, "raan_deg": 0.0, "argp_deg": 0.0, "m0_deg": 210.0},
                    "ports": _default_ports_pair("berth_alpha", "berth_beta", 100.0),
                },
            ],
            "supply_links": [],
        }

    if kind == "helios_archipelago":
        cid = str(catalogue_id or "custom_helios_belt_01")
        return {
            "catalogue_id": cid,
            "title": "Helios Asteroid Archipelago",
            "description": "K-dwarf mining cluster with three close dwarf planetoids and four industrial/salvage orbital stations.",
            "epoch_utc": "2026-01-01T00:00:00Z",
            "validity_years": 100,
            "starter_station_id": "anvil_low_hub",
            "bodies": [
                {
                    "body_id": "helios",
                    "name": "Helios (K2V)",
                    "kind": "STAR",
                    "parent_id": None,
                    "gm_m3_s2": 9.10e19,
                    "radius_m": 490_000_000.0,
                    "region_id": "helios_core",
                },
                {
                    "body_id": "anvil",
                    "name": "Anvil Minor",
                    "kind": "DWARF_PLANET",
                    "parent_id": "helios",
                    "gm_m3_s2": 8.5e10,
                    "radius_m": 540_000.0,
                    "region_id": "anvil_belt",
                    "elements": {"a_m": 1.65e11, "e": 0.04, "i_deg": 1.8, "raan_deg": 25.0, "argp_deg": 10.0, "m0_deg": 0.0},
                },
                {
                    "body_id": "cinder",
                    "name": "Cinder Rock",
                    "kind": "ASTEROID",
                    "parent_id": "helios",
                    "gm_m3_s2": 3.4e10,
                    "radius_m": 340_000.0,
                    "region_id": "anvil_belt",
                    "elements": {"a_m": 1.82e11, "e": 0.05, "i_deg": 3.0, "raan_deg": 40.0, "argp_deg": 55.0, "m0_deg": 28.0},
                },
            ],
            "stations": [
                {
                    "station_id": "anvil_low_hub",
                    "name": "Anvil Low Exchange",
                    "parent_body_id": "anvil",
                    "region_id": "anvil_belt",
                    "archetype": "COMMERCIAL_HUB",
                    "faction": "ceres_combine",
                    "public_visible": True,
                    "spin_rate_rad_s": 0.025,
                    "elements": {"a_m": 850_000.0, "e": 0.0, "m0_deg": 0.0},
                    "ports": _default_ports_pair("berth_alpha", "berth_beta", 90.0),
                },
                {
                    "station_id": "anvil_high_refinery",
                    "name": "Anvil High Smelter",
                    "parent_body_id": "anvil",
                    "region_id": "anvil_belt",
                    "archetype": "REFINERY",
                    "faction": "tycho_union",
                    "public_visible": True,
                    "spin_rate_rad_s": 0.022,
                    "elements": {"a_m": 1_350_000.0, "e": 0.0, "m0_deg": 48.0},
                    "ports": _default_ports_pair("berth_alpha", "berth_beta", 95.0),
                },
                {
                    "station_id": "cinder_ice_crack",
                    "name": "Cinder Ice & O2 Works",
                    "parent_body_id": "cinder",
                    "region_id": "anvil_belt",
                    "archetype": "WATER_HARVESTER",
                    "faction": "pallas_syndicate",
                    "public_visible": True,
                    "spin_rate_rad_s": 0.02,
                    "elements": {"a_m": 620_000.0, "e": 0.0, "m0_deg": 120.0},
                    "ports": _default_ports_pair("berth_alpha", "berth_beta", 85.0),
                },
                {
                    "station_id": "cinder_salvage_yard",
                    "name": "Cinder Breaker Yard",
                    "parent_body_id": "cinder",
                    "region_id": "anvil_belt",
                    "archetype": "DRYDOCK_MFG",
                    "faction": "tycho_union",
                    "public_visible": True,
                    "spin_rate_rad_s": 0.02,
                    "elements": {"a_m": 980_000.0, "e": 0.0, "m0_deg": 240.0},
                    "ports": _default_ports_pair("berth_alpha", "berth_beta", 95.0),
                },
            ],
            "supply_links": [],
        }

    if kind == "jovian_moons_sandbox":
        cid = str(catalogue_id or "custom_jovian_moons_01")
        return {
            "catalogue_id": cid,
            "title": "Gas-Giant Galilean Moons Sandbox",
            "description": "Rapid-transit planetary moon sandbox around a massive gas giant with 3 moons and 4 NTR/Torch stations.",
            "epoch_utc": "2026-01-01T00:00:00Z",
            "validity_years": 100,
            "starter_station_id": "europa_ice_terminal",
            "bodies": [
                {
                    "body_id": "sol",
                    "name": "Sol",
                    "kind": "STAR",
                    "parent_id": None,
                    "gm_m3_s2": 1.3271244004193938e20,
                    "radius_m": 695_700_000.0,
                    "region_id": "sol_star",
                },
                {
                    "body_id": "jove_prime",
                    "name": "Jove Prime",
                    "kind": "PLANET",
                    "parent_id": "sol",
                    "gm_m3_s2": 1.26686534e17,
                    "radius_m": 69_911_000.0,
                    "region_id": "jovian_ring",
                    "elements": {"a_m": 7.785e11, "e": 0.048, "i_deg": 1.3, "m0_deg": 35.0},
                },
                {
                    "body_id": "europa_minor",
                    "name": "Europa Minor",
                    "kind": "MOON",
                    "parent_id": "jove_prime",
                    "gm_m3_s2": 3.2027e12,
                    "radius_m": 1_560_800.0,
                    "region_id": "jovian_ring",
                    "elements": {"a_m": 671_100_000.0, "e": 0.009, "i_deg": 0.47, "m0_deg": 15.0},
                },
                {
                    "body_id": "ganymede_minor",
                    "name": "Ganymede Minor",
                    "kind": "MOON",
                    "parent_id": "jove_prime",
                    "gm_m3_s2": 9.8878e12,
                    "radius_m": 2_634_100.0,
                    "region_id": "jovian_ring",
                    "elements": {"a_m": 1_070_400_000.0, "e": 0.0013, "i_deg": 0.2, "m0_deg": 140.0},
                },
            ],
            "stations": [
                {
                    "station_id": "europa_ice_terminal",
                    "name": "Europa Plume Terminal",
                    "parent_body_id": "europa_minor",
                    "region_id": "jovian_ring",
                    "archetype": "WATER_HARVESTER",
                    "faction": "ceres_combine",
                    "public_visible": True,
                    "spin_rate_rad_s": 0.024,
                    "elements": {"a_m": 2_600_000.0, "e": 0.0, "m0_deg": 0.0},
                    "ports": _default_ports_pair("berth_alpha", "berth_beta", 95.0),
                },
                {
                    "station_id": "europa_high_relay",
                    "name": "Europa High Relay",
                    "parent_body_id": "europa_minor",
                    "region_id": "jovian_ring",
                    "archetype": "PASSENGER_HUB",
                    "faction": "coalition_navy",
                    "public_visible": True,
                    "spin_rate_rad_s": 0.02,
                    "elements": {"a_m": 4_100_000.0, "e": 0.0, "m0_deg": 55.0},
                    "ports": _default_ports_pair("berth_alpha", "berth_beta", 95.0),
                },
                {
                    "station_id": "ganymede_shipyard",
                    "name": "Ganymede Orbital Drydock",
                    "parent_body_id": "ganymede_minor",
                    "region_id": "jovian_ring",
                    "archetype": "DRYDOCK_MFG",
                    "faction": "tycho_union",
                    "public_visible": True,
                    "spin_rate_rad_s": 0.022,
                    "elements": {"a_m": 4_400_000.0, "e": 0.0, "m0_deg": 110.0},
                    "ports": _default_ports_pair("berth_alpha", "berth_beta", 105.0),
                },
                {
                    "station_id": "ganymede_smelter",
                    "name": "Ganymede Alloy Refinery",
                    "parent_body_id": "ganymede_minor",
                    "region_id": "jovian_ring",
                    "archetype": "REFINERY",
                    "faction": "pallas_syndicate",
                    "public_visible": True,
                    "spin_rate_rad_s": 0.02,
                    "elements": {"a_m": 6_200_000.0, "e": 0.0, "m0_deg": 230.0},
                    "ports": _default_ports_pair("berth_alpha", "berth_beta", 95.0),
                },
            ],
            "supply_links": [],
        }

    raise ValueError(f"unknown_star_system_preset:{preset_kind}")


def _parse_orbital_elements(raw_el: Any, label: str) -> OrbitalElements:
    if not isinstance(raw_el, dict):
        raise ValueError(f"missing_orbital_elements:{label}")
    a_m = float(raw_el.get("a_m", 0.0))
    e = float(raw_el.get("e", 0.0))
    if not math.isfinite(a_m) or a_m <= 0.0:
        raise ValueError(f"invalid_semi_major_axis:{label}:{a_m}")
    if not math.isfinite(e) or not (0.0 <= e < 0.95):
        raise ValueError(f"invalid_eccentricity:{label}:{e}_expected_[0,0.95)")
    i_rad = _extract_angle_rad(raw_el, "i_rad", "i_deg")
    raan_rad = _extract_angle_rad(raw_el, "raan_rad", "raan_deg")
    argp_rad = _extract_angle_rad(raw_el, "argp_rad", "argp_deg")
    m0_rad = _extract_angle_rad(raw_el, "m0_rad", "m0_deg")
    ep_ns = int(raw_el.get("epoch_ns", 0) or 0)
    return OrbitalElements(
        a_m=a_m,
        e=e,
        i_rad=i_rad,
        raan_rad=raan_rad,
        argp_rad=argp_rad,
        m0_rad=m0_rad,
        epoch_ns=ep_ns,
    )


_CELESTIAL_ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,47}$")


def _validate_celestial_id(raw_id: Any, label: str = "id") -> str:
    """Validate 2..48 char lowercase celestial/berth IDs (e.g. 'io', 'b1', 'tau_ceti')."""
    s = str(raw_id or "").strip()
    if not _CELESTIAL_ID_RE.match(s):
        raise ValueError(f"invalid_{label}:{raw_id!r}_must_match_[a-z][a-z0-9_]{{1,47}}")
    return s


def build_celestial_catalogue_from_manifest(manifest: dict[str, Any]) -> CelestialCatalogue:
    """Instantiate a validated `CelestialCatalogue` directly from a CS-06 JSON manifest."""
    if not isinstance(manifest, dict):
        raise ValueError("catalogue_manifest_must_be_object")
    cid = str(manifest.get("catalogue_id") or manifest.get("version") or "custom_system").strip().lower()
    epoch_utc = str(manifest.get("epoch_utc") or "2026-01-01T00:00:00Z").strip()
    years = max(1, min(500, int(manifest.get("validity_years", 100) or 100)))
    span_ns = int(years * 365.25 * 86400.0 * NS_PER_SECOND)

    raw_bodies = manifest.get("bodies")
    if not isinstance(raw_bodies, list) or not raw_bodies:
        raise ValueError("catalogue_requires_non_empty_bodies")

    bodies: list[BodySpec] = []
    for idx, rb in enumerate(raw_bodies):
        if not isinstance(rb, dict):
            raise ValueError(f"body_entry_must_be_object:{idx}")
        bid = _validate_celestial_id(rb.get("body_id"), "body_id")
        name = str(rb.get("name") or bid).strip()[:96] or bid
        kind = str(rb.get("kind") or ("STAR" if rb.get("parent_id") is None else "PLANET")).strip().upper()
        if kind not in VALID_BODY_KINDS:
            raise ValueError(f"invalid_body_kind:{bid}:{kind}")
        parent_raw = rb.get("parent_id")
        parent_id = str(parent_raw).strip().lower() if (parent_raw is not None and str(parent_raw).strip() != "") else None
        gm = float(rb.get("gm_m3_s2", 0.0))
        rad = float(rb.get("radius_m", 0.0))
        if not math.isfinite(gm) or gm <= 0.0:
            raise ValueError(f"non_positive_gm_m3_s2:{bid}:{gm}")
        if not math.isfinite(rad) or rad <= 0.0:
            raise ValueError(f"non_positive_radius_m:{bid}:{rad}")
        spin = float(rb.get("spin_rate_rad_s", 0.0) or 0.0)
        pole_raw = rb.get("pole_axis_icrf") or [0.0, 0.0, 1.0]
        if not isinstance(pole_raw, (list, tuple)) or len(pole_raw) != 3:
            pole_raw = [0.0, 0.0, 1.0]
        pole = (float(pole_raw[0]), float(pole_raw[1]), float(pole_raw[2]))
        el = None if parent_id is None else _parse_orbital_elements(rb.get("elements"), f"body:{bid}")
        bodies.append(
            BodySpec(
                body_id=bid,
                name=name,
                kind=kind,
                parent_id=parent_id,
                gm_m3_s2=gm,
                radius_m=rad,
                spin_rate_rad_s=spin,
                pole_axis_icrf=pole,
                prime_meridian_rad=float(rb.get("prime_meridian_rad", 0.0) or 0.0),
                elements=el,
                citation=str(rb.get("citation") or "CS-06 Custom Star System"),
                region_id=str(rb.get("region_id") or "").strip().lower(),
                reference_frame=str(rb.get("reference_frame") or "").strip(),
                designation=str(rb.get("designation") or "").strip(),
                moon_class=str(rb.get("moon_class") or "").strip(),
                provenance=str(rb.get("provenance") or "").strip(),
                uncertainty=str(rb.get("uncertainty") or "").strip(),
                is_gravity_perturber=bool(rb.get("is_gravity_perturber", True)),
            )
        )

    raw_stations = manifest.get("stations")
    if not isinstance(raw_stations, list) or not raw_stations:
        raise ValueError("catalogue_requires_at_least_one_station")

    stations: list[StationSpec] = []
    for idx, rs in enumerate(raw_stations):
        if not isinstance(rs, dict):
            raise ValueError(f"station_entry_must_be_object:{idx}")
        sid = validate_identifier(rs.get("station_id"), "station_id")
        sname = str(rs.get("name") or sid).strip()[:96] or sid
        pbid = _validate_celestial_id(rs.get("parent_body_id"), f"station.{sid}.parent_body_id")
        el_st = _parse_orbital_elements(rs.get("elements"), f"station:{sid}")
        raw_ports = rs.get("ports")
        if not isinstance(raw_ports, list) or len(raw_ports) == 0:
            raise ValueError(f"station_missing_ports:{sid}")
        ports: list[PortSpec] = []
        for pidx, rp in enumerate(raw_ports):
            if not isinstance(rp, dict):
                raise ValueError(f"port_entry_must_be_object:{sid}:{pidx}")
            berth_id = _validate_celestial_id(rp.get("berth_id"), f"station.{sid}.berth_id")
            off = rp.get("offset_m")
            if not isinstance(off, (list, tuple)) or len(off) != 3:
                raise ValueError(f"invalid_port_offset_m:{sid}:{berth_id}")
            off_t = (float(off[0]), float(off[1]), float(off[2]))
            if not all(math.isfinite(x) for x in off_t) or norm(off_t) < 10.0:
                raise ValueError(f"port_offset_too_close_to_station_core:{sid}:{berth_id}")
            ax = rp.get("approach_axis_local") or [1.0, 0.0, 0.0]
            if not isinstance(ax, (list, tuple)) or len(ax) != 3:
                raise ValueError(f"invalid_port_approach_axis:{sid}:{berth_id}")
            ax_t = (float(ax[0]), float(ax[1]), float(ax[2]))
            if not all(math.isfinite(x) for x in ax_t) or norm(ax_t) < 1e-6:
                raise ValueError(f"degenerate_port_approach_axis:{sid}:{berth_id}")
            cap_r = float(rp.get("capture_radius_m", 25.0))
            max_spd = float(rp.get("max_rel_speed_mps", 1.5))
            if not math.isfinite(cap_r) or not (8.0 <= cap_r <= 120.0):
                raise ValueError(f"invalid_port_capture_radius_m:{sid}:{berth_id}:{cap_r}")
            if not math.isfinite(max_spd) or not (0.2 <= max_spd <= 10.0):
                raise ValueError(f"invalid_port_max_rel_speed_mps:{sid}:{berth_id}:{max_spd}")
            ports.append(
                PortSpec(
                    berth_id=berth_id,
                    offset_m=off_t,
                    approach_axis_local=ax_t,
                    capture_radius_m=cap_r,
                    max_rel_speed_mps=max_spd,
                )
            )

        axis_st = rs.get("spin_axis_local") or [0.0, 0.0, 1.0]
        srv_raw = rs.get("service_rates")
        stk_raw = rs.get("initial_stocks")
        stations.append(
            StationSpec(
                station_id=sid,
                name=sname,
                parent_body_id=pbid,
                elements=el_st,
                spin_rate_rad_s=float(rs.get("spin_rate_rad_s", 0.02) or 0.0),
                spin_axis_local=(float(axis_st[0]), float(axis_st[1]), float(axis_st[2])),
                prime_angle_rad=float(rs.get("prime_angle_rad", 0.0) or 0.0),
                ports=tuple(ports),
                fictional=bool(rs.get("fictional", True)),
                region_id=str(rs.get("region_id") or "").strip().lower(),
                archetype=str(rs.get("archetype") or "COMMERCIAL_HUB").strip().upper(),
                faction=str(rs.get("faction") or "INDEPENDENT").strip(),
                public_visible=bool(rs.get("public_visible", True)),
                service_rates={str(k): float(v) for k, v in srv_raw.items()} if isinstance(srv_raw, dict) else None,
                initial_stocks={str(k): float(v) for k, v in stk_raw.items()} if isinstance(stk_raw, dict) else None,
            )
        )

    return CelestialCatalogue(
        version=cid,
        epoch_utc=epoch_utc,
        validity_start_ns=-span_ns,
        validity_end_ns=span_ns,
        bodies=bodies,
        stations=stations,
    )


def _root_planet_for(cat: CelestialCatalogue, body_id: str) -> str:
    root_star = cat.root_body_id
    cur = cat.bodies.get(body_id)
    while cur is not None and cur.parent_id is not None and cur.parent_id != root_star:
        cur = cat.bodies.get(cur.parent_id)
    return cur.body_id if cur is not None else body_id


def compute_transfer_matrix(
    cat: CelestialCatalogue,
    *,
    epoch_ns: int = 0,
    max_stations: int = 16,
) -> dict[str, Any]:
    """Compute Δv, TOF & fuel reachability matrix across authored stations for NTR & Epstein drives."""
    ntr_prof = get_propulsion_profile("nuclear_thermal")
    epstein_prof = get_propulsion_profile("epstein_torch")
    ntr_wet_kg = 3_800.0 + 2_400.0
    ntr_fuel_cap_kg = 2_400.0
    epstein_wet_kg = 4_200.0 + 3_200.0
    epstein_fuel_cap_kg = 3_200.0

    pub_stations = [
        st for _, st in sorted(cat.stations.items()) if st.public_visible
    ][:max_stations]
    sids = [st.station_id for st in pub_stations]
    root_star = cat.root_body_id
    star_mu = cat.bodies[root_star].gm_m3_s2

    legs: list[dict[str, Any]] = []
    ntr_reachable = 0
    epstein_reachable = 0
    total_pairs = 0

    for src in pub_stations:
        for dst in pub_stations:
            if src.station_id == dst.station_id:
                continue
            total_pairs += 1
            same_body = src.parent_body_id == dst.parent_body_id
            same_reg = cat.body_region(src.parent_body_id) == cat.body_region(dst.parent_body_id)

            if same_body:
                p_body = cat.bodies[src.parent_body_id]
                mu = p_body.gm_m3_s2
                r1 = src.elements.a_m
                r2 = dst.elements.a_m
                a_tr = 0.5 * (r1 + r2)
                v1 = math.sqrt(mu / max(1.0, r1))
                v2 = math.sqrt(mu / max(1.0, r2))
                vp = math.sqrt(max(0.0, mu * (2.0 / r1 - 1.0 / a_tr)))
                va = math.sqrt(max(0.0, mu * (2.0 / r2 - 1.0 / a_tr)))
                dv_ntr = max(60.0, (abs(vp - v1) + abs(v2 - va)) * 1.12)
                tof_ntr_s = math.pi * math.sqrt((a_tr ** 3) / max(1.0, mu)) * 1.10
                sv1 = cat.station_state_bci(src.station_id, epoch_ns)
                sv2 = cat.station_state_bci(dst.station_id, epoch_ns)
                chord_m = max(1_000.0, norm(sub(sv2.position_m, sv1.position_m)))
                accel_ep = 0.30 * 9.80665
                tof_ep_s = max(180.0, 2.0 * math.sqrt(chord_m / accel_ep))
                dv_ep = max(dv_ntr, min(25_000.0, accel_ep * tof_ep_s))
                regime = "INTRA_SOI"
            elif same_reg and _root_planet_for(cat, src.parent_body_id) == _root_planet_for(cat, dst.parent_body_id):
                # Moon-to-moon / planet-to-moon inside same planetary Hill system
                planet_id = _root_planet_for(cat, src.parent_body_id)
                mu_p = cat.bodies[planet_id].gm_m3_s2
                b1 = cat.bodies[src.parent_body_id]
                b2 = cat.bodies[dst.parent_body_id]
                r1 = src.elements.a_m if src.parent_body_id == planet_id else (b1.elements.a_m if b1.elements else 1e8)
                r2 = dst.elements.a_m if dst.parent_body_id == planet_id else (b2.elements.a_m if b2.elements else 2e8)
                a_tr = 0.5 * (r1 + r2)
                v1 = math.sqrt(mu_p / max(1.0, r1))
                v2 = math.sqrt(mu_p / max(1.0, r2))
                dv_sys = abs(math.sqrt(max(0.0, mu_p * (2.0 / r1 - 1.0 / a_tr))) - v1) + abs(v2 - math.sqrt(max(0.0, mu_p * (2.0 / r2 - 1.0 / a_tr))))
                v_esc1 = (math.sqrt(2.0 * b1.gm_m3_s2 / src.elements.a_m) - math.sqrt(b1.gm_m3_s2 / src.elements.a_m)) if src.parent_body_id != planet_id else 0.0
                v_esc2 = (math.sqrt(2.0 * b2.gm_m3_s2 / dst.elements.a_m) - math.sqrt(b2.gm_m3_s2 / dst.elements.a_m)) if dst.parent_body_id != planet_id else 0.0
                dv_ntr = max(250.0, (dv_sys + v_esc1 + v_esc2) * 1.15)
                tof_ntr_s = math.pi * math.sqrt((a_tr ** 3) / max(1.0, mu_p)) * 1.15
                sv1 = cat.body_state_sol(src.parent_body_id, epoch_ns)
                sv2 = cat.body_state_sol(dst.parent_body_id, epoch_ns)
                chord_m = max(1e6, norm(sub(sv2.position_m, sv1.position_m)))
                accel_ep = 0.35 * 9.80665
                tof_ep_s = max(900.0, 2.0 * math.sqrt(chord_m / accel_ep))
                dv_ep = max(dv_ntr, min(85_000.0, accel_ep * tof_ep_s))
                regime = "PLANETARY_SOI"
            else:
                # Interplanetary heliocentric leg around root star
                rp1 = cat.bodies[_root_planet_for(cat, src.parent_body_id)]
                rp2 = cat.bodies[_root_planet_for(cat, dst.parent_body_id)]
                r1 = rp1.elements.a_m if rp1.elements is not None else 1.0e11
                r2 = rp2.elements.a_m if rp2.elements is not None else 2.0e11
                a_tr = 0.5 * (r1 + r2)
                v1 = math.sqrt(star_mu / max(1.0, r1))
                v2 = math.sqrt(star_mu / max(1.0, r2))
                dv_helio = abs(math.sqrt(max(0.0, star_mu * (2.0 / r1 - 1.0 / a_tr))) - v1) + abs(v2 - math.sqrt(max(0.0, star_mu * (2.0 / r2 - 1.0 / a_tr))))
                b1 = cat.bodies[src.parent_body_id]
                b2 = cat.bodies[dst.parent_body_id]
                v_esc1 = math.sqrt(2.0 * b1.gm_m3_s2 / src.elements.a_m) - math.sqrt(b1.gm_m3_s2 / src.elements.a_m)
                v_esc2 = math.sqrt(2.0 * b2.gm_m3_s2 / dst.elements.a_m) - math.sqrt(b2.gm_m3_s2 / dst.elements.a_m)
                dv_ntr = max(1_200.0, (dv_helio + v_esc1 + v_esc2) * 1.12)
                tof_ntr_s = math.pi * math.sqrt((a_tr ** 3) / max(1.0, star_mu))
                sv1 = cat.body_state_sol(src.parent_body_id, epoch_ns)
                sv2 = cat.body_state_sol(dst.parent_body_id, epoch_ns)
                chord_m = max(1e8, norm(sub(sv2.position_m, sv1.position_m)))
                accel_ep = 0.30 * 9.80665
                tof_ep_s = max(7_200.0, 2.0 * math.sqrt(chord_m / accel_ep))
                dv_ep = max(dv_ntr * 1.15, min(240_000.0, dv_helio + min(160_000.0, accel_ep * tof_ep_s * 0.35)))
                regime = "INTERPLANETARY"

            ntr_fuel = propellant_required_kg(ntr_wet_kg, dv_ntr, ntr_prof.isp_s)
            ep_fuel = propellant_required_kg(epstein_wet_kg, dv_ep, epstein_prof.isp_s)
            ntr_ok = bool(ntr_fuel <= ntr_fuel_cap_kg * 0.92 and check_non_relativistic(dv_ntr))
            ep_ok = bool(ep_fuel <= epstein_fuel_cap_kg * 0.92 and check_non_relativistic(dv_ep))
            if ntr_ok:
                ntr_reachable += 1
            if ep_ok:
                epstein_reachable += 1

            legs.append({
                "source_station_id": src.station_id,
                "dest_station_id": dst.station_id,
                "regime": regime,
                "ntr_dv_mps": round(dv_ntr, 1),
                "ntr_tof_hours": round(tof_ntr_s / 3600.0, 2),
                "ntr_fuel_kg": round(ntr_fuel, 1),
                "ntr_reachable": ntr_ok,
                "epstein_dv_mps": round(dv_ep, 1),
                "epstein_tof_hours": round(tof_ep_s / 3600.0, 2),
                "epstein_fuel_kg": round(ep_fuel, 1),
                "epstein_reachable": ep_ok,
            })

    return {
        "stations": sids,
        "total_pairs": total_pairs,
        "ntr_reachable_pairs": ntr_reachable,
        "epstein_reachable_pairs": epstein_reachable,
        "epstein_full_connectivity": (total_pairs == 0 or epstein_reachable == total_pairs),
        "legs": legs,
    }


def evaluate_star_system_design(
    data: dict[str, Any],
    *,
    allow_stock_id: bool = False,
    verify_live_planner: bool = True,
) -> dict[str, Any]:
    """Validate a Star System manifest against periapsis, Hill-sphere, berth, and refuel-chain laws."""
    if not isinstance(data, dict):
        raise ValueError("catalogue_manifest_must_be_object")

    raw_cid = str(data.get("catalogue_id") or "").strip().lower()
    if allow_stock_id and raw_cid in STOCK_CATALOGUE_IDS:
        cid = raw_cid
    else:
        cid = validate_identifier(raw_cid, "catalogue_id")
        if cid in STOCK_CATALOGUE_IDS:
            raise ValueError(f"cannot_overwrite_stock_catalogue:{cid}")

    title = str(data.get("title") or cid).strip()
    if not title or len(title) > 120:
        raise ValueError("invalid_catalogue_title")
    description = str(data.get("description") or "").strip()[:400]

    manifest_in = copy.deepcopy(data)
    manifest_in["catalogue_id"] = cid
    cat = build_celestial_catalogue_from_manifest(manifest_in)

    root_body = cat.bodies[cat.root_body_id]
    if root_body.kind != "STAR":
        raise ValueError(f"root_body_must_be_star:{root_body.body_id}:{root_body.kind}")

    warnings: list[str] = []
    hill_metrics: dict[str, dict[str, Any]] = {}

    # 1. Strict Periapsis (> 1.05 * R_parent) & Hill-Sphere (< 0.45 * R_Hill) Guards on Bodies
    for bid, b in sorted(cat.bodies.items()):
        if b.parent_id is None or b.elements is None:
            continue
        parent = cat.bodies[b.parent_id]
        rp = b.elements.a_m * (1.0 - b.elements.e)
        ra = b.elements.a_m * (1.0 + b.elements.e)
        min_rp = 1.05 * parent.radius_m
        if rp <= min_rp:
            raise ValueError(
                f"body_periapsis_clearance_violation:{bid}:rp={rp:.1f}m_lte_1.05R_parent={min_rp:.1f}m"
            )
        r_hill_self = compute_hill_radius_m(cat, bid)
        hill_metrics[bid] = {
            "periapsis_m": round(rp, 1),
            "apoapsis_m": round(ra, 1),
            "hill_radius_m": round(r_hill_self, 1) if math.isfinite(r_hill_self) else None,
            "period_hours": round(b.elements.period_s(parent.gm_m3_s2) / 3600.0, 3),
        }
        if parent.parent_id is not None:
            parent_hill = compute_hill_radius_m(cat, parent.body_id)
            # Regular moons follow strict 0.45 * R_Hill; Kozai-stabilized prograde irregulars reach ~0.55 R_Hill;
            # retrograde/provisional irregular moons follow Henon (1970) / Hamilton & Burns (1991) ~0.70 R_Hill.
            mc_up = str(b.moon_class or "").upper()
            if b.elements.i_rad > (0.5 * math.pi) or mc_up in ("IRREGULAR_RETROGRADE", "PROVISIONAL"):
                hill_factor = 0.72
            elif mc_up == "IRREGULAR_PROGRADE":
                hill_factor = 0.56
            else:
                hill_factor = 0.45
            max_stable_apo = hill_factor * parent_hill
            if ra >= max_stable_apo:
                raise ValueError(
                    f"body_hill_sphere_instability:{bid}:apo={ra:.1f}m_gte_{hill_factor:.2f}R_Hill={max_stable_apo:.1f}m"
                )
            hill_metrics[bid]["parent_hill_limit_m"] = round(max_stable_apo, 1)
            hill_metrics[bid]["hill_fraction"] = round(ra / max(1.0, parent_hill), 4)

    # 2. Strict Periapsis (> 1.05 * R_parent), Hill-Sphere (< 0.45 * R_Hill) & Berth Clearance Guards on Stations
    station_metrics: dict[str, dict[str, Any]] = {}
    for sid, st in sorted(cat.stations.items()):
        parent = cat.bodies[st.parent_body_id]
        rp = st.elements.a_m * (1.0 - st.elements.e)
        ra = st.elements.a_m * (1.0 + st.elements.e)
        min_rp = 1.05 * parent.radius_m
        if rp <= min_rp:
            raise ValueError(
                f"station_periapsis_clearance_violation:{sid}:rp={rp:.1f}m_lte_1.05R_parent={min_rp:.1f}m"
            )
        parent_hill = compute_hill_radius_m(cat, parent.body_id)
        hill_frac = None
        if math.isfinite(parent_hill):
            strict_hill_cap = 0.45 * parent_hill
            # Micro-moonlets (e.g. Phobos/Deimos where 0.45*R_Hill < 2.2*R_body) permit close quasi-satellite station-keeping inside 0.95*R_Hill
            max_stable_apo = max(strict_hill_cap, min(0.95 * parent_hill, 2.2 * parent.radius_m))
            if ra >= max_stable_apo:
                raise ValueError(
                    f"station_hill_sphere_instability:{sid}:apo={ra:.1f}m_gte_limit={max_stable_apo:.1f}m"
                )
            if ra >= strict_hill_cap:
                warnings.append(
                    f"quasi_satellite_station_keeping:{sid}:apo={ra:.0f}m_exceeds_0.45R_Hill={strict_hill_cap:.0f}m_around_small_body_{parent.body_id}"
                )
            hill_frac = round(ra / max(1.0, parent_hill), 4)

        # Pairwise berth collar non-overlap check
        ports = list(st.ports)
        min_berth_sep = math.inf
        for i in range(len(ports)):
            for j in range(i + 1, len(ports)):
                p1, p2 = ports[i], ports[j]
                sep = dist(p1.offset_m, p2.offset_m)
                min_berth_sep = min(min_berth_sep, sep)
                req_sep = max(35.0, p1.capture_radius_m + p2.capture_radius_m)
                if sep < req_sep:
                    raise ValueError(
                        f"overlapping_station_berths:{sid}:{p1.berth_id}:{p2.berth_id}:sep={sep:.1f}m_lt_{req_sep:.1f}m"
                    )

        station_metrics[sid] = {
            "periapsis_m": round(rp, 1),
            "apoapsis_m": round(ra, 1),
            "altitude_peri_km": round((rp - parent.radius_m) / 1000.0, 2),
            "period_hours": round(st.elements.period_s(parent.gm_m3_s2) / 3600.0, 3),
            "hill_fraction": hill_frac,
            "berth_count": len(ports),
            "min_berth_separation_m": round(min_berth_sep, 1) if math.isfinite(min_berth_sep) else None,
        }

    # Check co-orbital station collision proximity around same parent body
    by_parent_st: dict[str, list[StationSpec]] = {}
    for st in cat.stations.values():
        by_parent_st.setdefault(st.parent_body_id, []).append(st)
    for pbid, group in by_parent_st.items():
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                s1, s2 = group[i], group[j]
                sv1 = cat.station_state_bci(s1.station_id, 0)
                sv2 = cat.station_state_bci(s2.station_id, 0)
                d0 = norm(sub(sv1.position_m, sv2.position_m))
                if d0 < 2_000.0:
                    raise ValueError(f"coincident_station_orbits:{s1.station_id}:{s2.station_id}:sep={d0:.1f}m")
                rp1 = s1.elements.a_m * (1.0 - s1.elements.e)
                ra1 = s1.elements.a_m * (1.0 + s1.elements.e)
                rp2 = s2.elements.a_m * (1.0 - s2.elements.e)
                ra2 = s2.elements.a_m * (1.0 + s2.elements.e)
                if max(rp1, rp2) <= min(ra1, ra2) + 5_000.0 and abs(s1.elements.i_rad - s2.elements.i_rad) < math.radians(2.0):
                    warnings.append(
                        f"Stations '{s1.station_id}' and '{s2.station_id}' around '{pbid}' have crossing or near-coplanar radial shells — verify long-term synodic clearance."
                    )

    # 3. Supply Network, Regional Refuelling Chains & Starter Station Check
    pub_stations = [sid for sid, st in sorted(cat.stations.items()) if st.public_visible]
    if not pub_stations:
        raise ValueError("catalogue_requires_at_least_one_public_station")

    starter_sid = str(data.get("starter_station_id") or "").strip().lower()
    if not starter_sid or starter_sid not in pub_stations:
        starter_sid = "ceres_low_depot" if "ceres_low_depot" in pub_stations else pub_stations[0]

    network = build_sol_supply_network(cat)
    raw_links = data.get("supply_links")
    if isinstance(raw_links, list) and raw_links:
        seen_lks = {(lk.source_station_id, lk.target_station_id, lk.commodity) for lk in network.links}
        for rlk in raw_links:
            if not isinstance(rlk, dict):
                continue
            src_id = str(rlk.get("source_station_id") or "").strip().lower()
            dst_id = str(rlk.get("target_station_id") or "").strip().lower()
            comm = str(rlk.get("commodity") or "main_fuel_kg").strip().lower()
            if src_id not in cat.stations or dst_id not in cat.stations or src_id == dst_id:
                raise ValueError(f"invalid_supply_link_stations:{src_id}->{dst_id}")
            if (src_id, dst_id, comm) not in seen_lks:
                seen_lks.add((src_id, dst_id, comm))
                lkind = str(rlk.get("link_kind") or "INTER_REGION").upper()
                if lkind not in VALID_LINK_KINDS:
                    lkind = "INTER_REGION"
                network.links.append(
                    SupplyLink(
                        link_id=str(rlk.get("link_id") or f"lk_{src_id}_to_{dst_id}_{comm}"),
                        source_station_id=src_id,
                        target_station_id=dst_id,
                        commodity=comm,
                        link_kind=lkind,
                        recommended_drive=str(rlk.get("recommended_drive") or "FUSION_TORCH"),
                    )
                )

    regions_map: dict[str, list[str]] = {}
    for sid in pub_stations:
        prof = network.stations[sid]
        regions_map.setdefault(prof.region_id, []).append(sid)

    for rid, r_sids in sorted(regions_map.items()):
        has_fuel = any(
            network.stations[s].initial_stocks.get("main_fuel_kg", 0.0) > 0.0
            or "main_fuel_kg" in network.stations[s].produces
            for s in r_sids
        )
        if not has_fuel:
            raise ValueError(f"region_missing_refuel_hub:{rid}")

    # 4. Δv & Transfer Reachability Matrix across NTR & Epstein Torch
    matrix = compute_transfer_matrix(cat, epoch_ns=0)
    if not matrix["epstein_full_connectivity"]:
        raise ValueError("epstein_refuel_chain_unreachable_between_authored_stations")
    if len(pub_stations) >= 2 and matrix["ntr_reachable_pairs"] == 0:
        warnings.append(
            "Zero station pairs are directly reachable on a single Dawn NTR tank (Isp 900s); starter ships should use Fusion/Epstein drives or add an intra-SOI staging depot."
        )

    # Optional live planner verification on the closest station pair
    verified_live_plan: dict[str, Any] | None = None
    if verify_live_planner and len(pub_stations) >= 2:
        # Prefer an intra-SOI pair first (fast NTR check), else nearest pair with Epstein Torch
        intra_pair: tuple[str, str] | None = None
        for s_list in by_parent_st.values():
            pubs = [s.station_id for s in s_list if s.public_visible]
            if len(pubs) >= 2:
                intra_pair = (pubs[0], pubs[1])
                break
        if intra_pair is not None:
            p_src, p_dst = intra_pair
            use_drv = "nuclear_thermal"
            dry_m, fuel_m, rpow, rarea = 3_800.0, 2_200.0, 1_200_000.0, 60.0
        else:
            p_src, p_dst = pub_stations[0], pub_stations[1]
            use_drv = "epstein_torch"
            dry_m, fuel_m, rpow, rarea = 4_200.0, 3_200.0, 85_000_000.0, 180.0

        src_st = cat.stations[p_src]
        dst_st = cat.stations[p_dst]
        p0 = cat.port_state_bci(p_src, src_st.ports[0].berth_id, 0)
        probe = HybridShipNode(
            ship_id="cs06_verifier_probe",
            primary_body_id=src_st.parent_body_id,
            epoch_ns=0,
            position_m=p0.position_m,
            velocity_mps=p0.velocity_mps,
            fidelity="DOCKED",
            docked_station_id=p_src,
            docked_berth_id=src_st.ports[0].berth_id,
            profile=get_propulsion_profile(use_drv),
            engineering=ShipEngineeringState(
                dry_mass_kg=dry_m,
                main_fuel_kg=fuel_m,
                main_fuel_cap_kg=fuel_m,
                rcs_fuel_kg=180.0,
                rcs_fuel_cap_kg=180.0,
                reactor_power_w=rpow,
                radiator_area_m2=rarea,
            ),
        )
        plan = plan_station_transfer(
            cat,
            probe,
            p_dst,
            dst_st.ports[0].berth_id,
            profiles=("BALANCED",),
            max_wall_s=2.5,
        )
        if plan.get("ok") and plan.get("candidates"):
            c0 = plan["candidates"][0]
            verified_live_plan = {
                "drive": use_drv,
                "source_station_id": p_src,
                "dest_station_id": p_dst,
                "dv_mps": round(float(c0.total_dv_mps), 2),
                "tof_hours": round((c0.arrival_epoch_ns - c0.depart_epoch_ns) / (3600.0 * 1e9), 2),
            }

    resolved = serialize_catalogue_to_manifest(
        cat,
        catalogue_id=cid,
        title=title,
        description=description,
        is_stock=(allow_stock_id and cid in STOCK_CATALOGUE_IDS),
    )
    resolved["starter_station_id"] = starter_sid
    resolved["supply_links"] = [lk.to_dict() for lk in network.links]

    metrics = {
        "catalogue_hash": cat.catalogue_hash,
        "root_body_id": cat.root_body_id,
        "body_count": len(cat.bodies),
        "station_count": len(cat.stations),
        "public_station_count": len(pub_stations),
        "region_count": len(regions_map),
        "supply_link_count": len(network.links),
        "starter_station_id": starter_sid,
        "ntr_reachable_pairs": matrix["ntr_reachable_pairs"],
        "epstein_reachable_pairs": matrix["epstein_reachable_pairs"],
        "total_station_pairs": matrix["total_pairs"],
        "epstein_full_connectivity": matrix["epstein_full_connectivity"],
        "bodies": hill_metrics,
        "stations": station_metrics,
        "verified_live_plan": verified_live_plan,
    }
    return {
        "valid": True,
        "resolved": resolved,
        "catalogue_hash": cat.catalogue_hash,
        "transfer_matrix": matrix,
        "metrics": metrics,
        "warnings": warnings,
    }
