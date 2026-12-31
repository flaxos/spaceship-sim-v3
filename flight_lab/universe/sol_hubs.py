"""Distinct inhabited Sol hub identities, simulation-derived port news, real traffic, and visual profiles (Living Sol A5).

Pure deterministic projection over existing authoritative simulation records (`trade`, `scheduler`,
`autonomy`, `passengers`, `crises`, `catalogue`). Creates zero decorative entities and never alters
`catalogue_hash`, physics, or economy authority.
"""
from __future__ import annotations

from typing import Any

from .trade import CURRENCY_MINOR_PER_CR, MINOR_PER_UNIT

_COMMODITY_NAMES: dict[str, str] = {
    "main_fuel_kg": "reaction propellant",
    "rcs_fuel_kg": "RCS monopropellant",
    "o2_kg": "breathable oxygen",
    "he3_kg": "He-3 fusion pellets",
    "water_ice_kg": "water ice",
    "potable_water_kg": "potable water",
    "rations_kg": "ship rations",
    "medical_kg": "medical supplies",
    "volatiles_kg": "cryo volatiles",
    "refined_ore_kg": "refined alloys",
    "raw_ore_kg": "raw ore",
    "machine_parts_kg": "machine spares",
    "filtration_spares_kg": "filtration spares",
    "repair_units": "repair plates",
    "hab_upgrades_lot": "hab modules",
}

_SERVICE_NAMES: dict[str, str] = {
    "refuel_main": "propellant pumps",
    "refuel_rcs": "RCS fueling",
    "resupply_o2": "oxygen manifolds",
    "repair_hull": "hull repair bay",
    "drydock_refit": "drydock refit slip",
}

# Distinct inhabited hub identities across Sol's four anchor hubs (plus clean fallback for other ports).
_HUB_THEMES: dict[str, dict[str, Any]] = {
    "ceres": {
        "hub_id": "ceres",
        "hub_theme": "ceres_amber",
        "hub_name": "Ceres Belt Exchange",
        "tagline": "Ice clearinghouse, crew rotation port, and Belt freight crossroads.",
        "accent_hex": "#ffb275",
        "window_hex": "#ffd39b",
        "beacon_hex": "#ff9f43",
        "beacon_period_s": 1.6,
        "silhouette_label": "Twin-gantry industrial centrifuge",
        "local_specialty": "Ice haulage, cryo-propellant bunkering, and short-leg Belt rotations",
    },
    "tycho": {
        "hub_id": "tycho",
        "hub_theme": "tycho_cyan",
        "hub_name": "Tycho-Hygiea Shipworks",
        "tagline": "Heavy drydock slipways, precision spares foundry, and engineering outfitting.",
        "accent_hex": "#6ce8ff",
        "window_hex": "#b7f4ff",
        "beacon_hex": "#38d9ff",
        "beacon_period_s": 0.9,
        "silhouette_label": "Slipway truss drydock & foundry bridge",
        "local_specialty": "Drydock hull refits, precision machine spares, and heavy engineering overhauls",
    },
    "saturn": {
        "hub_id": "saturn",
        "hub_theme": "saturn_gold",
        "hub_name": "Saturn Ring & Waterworks Corridor",
        "tagline": "Titan petrochemical cracking rings linked to Enceladus plume harvesters.",
        "accent_hex": "#ffd166",
        "window_hex": "#ffe6a3",
        "beacon_hex": "#f5b700",
        "beacon_period_s": 2.2,
        "silhouette_label": "Concentric cryo-tank ring & refinery flare mast",
        "local_specialty": "Filtration spares, hydrocarbon volatiles, Enceladus ice harvest, and ring crew shifts",
    },
    "jupiter": {
        "hub_id": "jupiter",
        "hub_theme": "jovian_emerald",
        "hub_name": "Jovian Agricultural & Cryo Spine",
        "tagline": "Ganymede shielded hydro-rings feeding Europa volatiles rigs and deep-Sol liners.",
        "accent_hex": "#62f5a8",
        "window_hex": "#a8ffd2",
        "beacon_hex": "#2ee58f",
        "beacon_period_s": 1.2,
        "silhouette_label": "Illuminated hydro-dome ring & shielded collector booms",
        "local_specialty": "Hydroponic provisions, Europa cryo volatiles, radiation-belt tenders, and outer-Sol logistics",
    },
    "sol": {
        "hub_id": "sol",
        "hub_theme": "sol_standard",
        "hub_name": "Sol Regional Port",
        "tagline": "Orbital commerce and refueling depot.",
        "accent_hex": "#8de4dd",
        "window_hex": "#cfeff0",
        "beacon_hex": "#8de4dd",
        "beacon_period_s": 1.8,
        "silhouette_label": "Standard orbital ring depot",
        "local_specialty": "Regional freight, fueling, and berthing services",
    },
}

_STATION_CHARACTERS: dict[str, tuple[dict[str, str], ...]] = {
    "ceres_low_depot": (
        {"name": "Harbourmaster Taro Jin", "role": "Berth Control", "desk": "Collar Alpha"},
        {"name": "Mara Venn", "role": "Receiving Clerk", "desk": "Low Depot Receiving"},
        {"name": "Bram Solano", "role": "Cryo Yard Foreman", "desk": "Pump Manifold 2"},
    ),
    "ceres_high_depot": (
        {"name": "Joss Kael", "role": "Gantry Lead", "desk": "High Depot Handling"},
        {"name": "Nadia Okafor", "role": "Transfer Coordinator", "desk": "Outer Ring Desk"},
    ),
    "hygiea_shipyard": (
        {"name": "Chief Yardwright Soren Lind", "role": "Slipway Master", "desk": "Slipway Alpha"},
        {"name": "Leena Rook", "role": "Dockyard Shift Lead", "desk": "Outfitting Quay"},
        {"name": "Mina Osei", "role": "Foundry Clerk", "desk": "Precision Spares Vault"},
    ),
    "titan_industrial_hub": (
        {"name": "Refinery Boss Naima Patel", "role": "Cracking Ring Ops", "desk": "Methane Dock"},
        {"name": "Hana Solis", "role": "Passenger Desk", "desk": "Ring Concourse"},
    ),
    "titan_high_refinery": (
        {"name": "Refinery Boss Naima Patel", "role": "Polymer & Fuel Dispatch", "desk": "Polymer Collar"},
    ),
    "enceladus_plume_harvest": (
        {"name": "Tomasz Kowalski", "role": "Waterworks Chief", "desk": "Plume Dock"},
        {"name": "Rhea Park", "role": "Filter Bay Tech", "desk": "Intake Line 3"},
    ),
    "rhea_research_ring": (
        {"name": "Dr. Linnea Holm", "role": "Survey Archivist", "desk": "Science Arm"},
    ),
    "ganymede_central_station": (
        {"name": "Port Factor Dalia Vance", "role": "Hub Logistics", "desk": "Ganymede Gate"},
        {"name": "Oskar Benitez", "role": "Hydro-Dome Quartermaster", "desk": "Freight Pier B"},
    ),
    "ganymede_drydock_outer": (
        {"name": "Rico Delgado", "role": "Outer Yard Tugmaster", "desk": "Outer Slip"},
        {"name": "Port Factor Dalia Vance", "role": "Hub Logistics", "desk": "Ganymede Gate"},
    ),
    "europa_volatiles_rig": (
        {"name": "Dr. Kofi Mensah", "role": "Cryo Harvest Lead", "desk": "Cryo Berth 1"},
        {"name": "Sera Kwon", "role": "Ice Hopper Dispatch", "desk": "Hopper Dock"},
    ),
}


def hub_key_for_station(station_id: str, *, region_id: str = "", parent_body_id: str = "") -> str:
    sid = str(station_id or "").strip().lower()
    rid = str(region_id or "").strip().lower()
    pbody = str(parent_body_id or "").strip().lower()
    if sid in ("ceres_low_depot", "ceres_high_depot") or pbody == "ceres":
        return "ceres"
    if sid == "hygiea_shipyard" or pbody == "hygiea":
        return "tycho"
    if rid == "saturn" or pbody in ("saturn", "titan", "enceladus", "rhea"):
        return "saturn"
    if rid == "jupiter" or pbody in ("jupiter", "ganymede", "europa", "io", "callisto"):
        return "jupiter"
    return "sol"


def _plain_comm(cid: str) -> str:
    return _COMMODITY_NAMES.get(str(cid), str(cid).replace("_kg", "").replace("_", " "))


def _plain_svc(svc_id: str) -> str:
    return _SERVICE_NAMES.get(str(svc_id), str(svc_id).replace("_", " "))


def _human_ship_name(ship_id: str) -> str:
    raw = str(ship_id or "").strip()
    if not raw:
        return "Unregistered vessel"
    if raw.startswith("npc_"):
        return "Merchant " + raw.removeprefix("npc_").replace("_", "-").upper()
    return raw.replace("_", "-").title()


def _collect_real_traffic(trade: Any, station_id: str, world: Any | None) -> dict[str, Any]:
    """Read real docked and inbound ships (player + NPC) directly from authoritative scheduler & autonomy."""
    sched = getattr(world, "scheduler", None) if world is not None else getattr(trade, "scheduler", None)
    autonomy = getattr(world, "autonomy", None) if world is not None else None
    reg = getattr(world, "runtime", None)
    registry = getattr(reg, "registry", None) if reg is not None else getattr(trade, "registry", None)

    docked: list[dict[str, Any]] = []
    inbound: list[dict[str, Any]] = []
    if sched is not None and hasattr(sched, "nodes"):
        for sid, node in sorted(sched.nodes.items()):
            if getattr(node, "fidelity", "") == "DESTROYED":
                continue
            is_npc = str(sid).startswith("npc_")
            hull_id = "lab_courier"
            if registry is not None:
                rec = registry.get(sid)
                if rec is not None and getattr(rec, "actor", None) is not None:
                    hull_id = str(getattr(rec.actor.systems, "hull_id", "lab_courier"))
            if node.fidelity == "DOCKED" and node.docked_station_id == station_id:
                docked.append({
                    "ship_id": str(sid),
                    "callsign": _human_ship_name(sid),
                    "is_npc": is_npc,
                    "hull_id": hull_id,
                    "berth_id": str(node.docked_berth_id or ""),
                })
            elif autonomy is not None and hasattr(autonomy, "active_plan_for_ship"):
                ap = autonomy.active_plan_for_ship(sid)
                if ap is not None and getattr(getattr(ap, "candidate", None), "dest_station_id", None) == station_id:
                    inbound.append({
                        "ship_id": str(sid),
                        "callsign": _human_ship_name(sid),
                        "is_npc": is_npc,
                        "hull_id": hull_id,
                        "phase": str(getattr(getattr(ap, "progress", None), "phase", "TRANSIT")),
                    })

    total = len(docked) + len(inbound)
    if total >= 4:
        level = "BUSY"
    elif total >= 1:
        level = "STEADY"
    else:
        level = "QUIET"
    return {
        "docked_ships": docked[:12],
        "inbound_ships": inbound[:12],
        "docked_count": len(docked),
        "inbound_count": len(inbound),
        "traffic_level": level,
    }


def _collect_recent_deliveries(trade: Any, station_id: str) -> list[dict[str, Any]]:
    """Extract genuine recent physical deliveries into `station_id` from `trade.commodity_ledger`."""
    out: list[dict[str, Any]] = []
    ledger = getattr(trade, "commodity_ledger", ()) or ()
    for row in reversed(ledger):
        if str(row.get("dest_entity_id") or "") != station_id:
            continue
        reason = str(row.get("reason") or "")
        if reason not in (
            "deliver_contract",
            "contract_delivery",
            "sell_spot",
            "spot_sell",
            "npc_deliver",
            "npc_sell",
            "company_route_deliver",
            "charter_deliver",
            "station_project_delivery",
        ) and not reason.startswith(("deliver", "sell", "npc_", "project", "charter")):
            continue
        qty_m = int(row.get("quantity_minor", 0))
        if qty_m <= 0:
            continue
        comm = str(row.get("commodity_id", ""))
        src = str(row.get("source_entity_id") or "")
        out.append({
            "movement_id": str(row.get("movement_id", "")),
            "ship_id": src,
            "callsign": _human_ship_name(src),
            "commodity_id": comm,
            "commodity_name": _plain_comm(comm),
            "quantity_kg": round(qty_m / float(MINOR_PER_UNIT), 1),
            "reason": reason,
            "epoch_ns": int(row.get("epoch_ns", 0)),
        })
        if len(out) >= 6:
            break
    return out


def build_hub_visual_profile(trade: Any, station_id: str, *, world: Any | None = None) -> dict[str, Any]:
    """Return compact simulation-driven visual profile for 3D Godot, 2D map, and mobile UI."""
    sid = str(station_id)
    cat = getattr(trade, "catalogue", None)
    st = cat.stations.get(sid) if (cat is not None and hasattr(cat, "stations")) else None
    rid = str(st.region_id) if st is not None else ""
    pbody = str(st.parent_body_id) if st is not None else ""
    hkey = hub_key_for_station(sid, region_id=rid, parent_body_id=pbody)
    theme = _HUB_THEMES[hkey]

    ind = trade.station_industry_status(sid) if hasattr(trade, "station_industry_status") else {}
    halted = list(ind.get("halted_services") or ())
    core_halted = [s for s in halted if s in ("refuel_main", "refuel_rcs", "resupply_o2", "repair_hull")]
    surv_def = False
    if hasattr(trade, "station_has_survival_deficit"):
        surv_def, _ = trade.station_has_survival_deficit(sid)
    shortage_alert = bool(core_halted or surv_def)

    commissioned: list[str] = []
    if hasattr(trade, "_station_projects") and hasattr(trade, "commissioned_station_projects"):
        for pid, proj in sorted(trade._station_projects.items()):
            if proj.station_id == sid and pid in trade.commissioned_station_projects:
                commissioned.append(pid)

    traffic = _collect_real_traffic(trade, sid, world)
    active_cranes = max(1, min(4, 1 + len(commissioned) + min(2, traffic["docked_count"])))

    return {
        "station_id": sid,
        "hub_id": theme["hub_id"],
        "hub_theme": theme["hub_theme"],
        "hub_name": theme["hub_name"],
        "accent_hex": theme["accent_hex"],
        "window_hex": "#ff9e66" if shortage_alert else theme["window_hex"],
        "beacon_hex": "#ff5d5d" if shortage_alert else theme["beacon_hex"],
        "beacon_period_s": 0.65 if shortage_alert else float(theme["beacon_period_s"]),
        "silhouette_label": theme["silhouette_label"],
        "active_cranes": active_cranes,
        "commissioned_modules": commissioned,
        "shortage_alert": shortage_alert,
        "halted_services": halted,
        "traffic_level": traffic["traffic_level"],
        "docked_count": traffic["docked_count"],
        "inbound_count": traffic["inbound_count"],
    }


def build_hub_bulletin(trade: Any, station_id: str, *, world: Any | None = None) -> dict[str, Any]:
    """Return full simulation-driven regional hub identity, recurring characters, traffic, and news."""
    sid = str(station_id)
    cat = getattr(trade, "catalogue", None)
    st = cat.stations.get(sid) if (cat is not None and hasattr(cat, "stations")) else None
    if st is None:
        return {"ok": False, "reason": "unknown_station"}

    w_ref = world if world is not None else getattr(trade, "_world_ref", None)
    hkey = hub_key_for_station(sid, region_id=st.region_id, parent_body_id=st.parent_body_id)
    theme = _HUB_THEMES[hkey]
    characters = [dict(c) for c in _STATION_CHARACTERS.get(sid, (
        {"name": f"{st.name} Dockmaster", "role": "Port Control", "desk": "Main Collar"},
    ))]
    lead = characters[0]

    ind = trade.station_industry_status(sid) if hasattr(trade, "station_industry_status") else {}
    halted = list(ind.get("halted_services") or ())
    blocked = list(ind.get("blocked_inputs") or ())
    traffic = _collect_real_traffic(trade, sid, w_ref)
    deliveries = _collect_recent_deliveries(trade, sid)
    visual = build_hub_visual_profile(trade, sid, world=w_ref)

    # Real open regional work anchored at this station
    open_contracts: list[dict[str, Any]] = []
    if hasattr(trade, "contracts"):
        for ctr in sorted(trade.contracts.values(), key=lambda c: c.contract_id):
            if ctr.status == "OFFERED" and (ctr.source_station_id == sid or ctr.dest_station_id == sid):
                open_contracts.append({
                    "contract_id": ctr.contract_id,
                    "title": ctr.title,
                    "commodity_id": ctr.commodity_id,
                    "reward_cr": round(int(ctr.reward_minor) / float(CURRENCY_MINOR_PER_CR), 2),
                    "direction": "OUTBOUND" if ctr.source_station_id == sid else "INBOUND",
                })

    open_pax: list[dict[str, Any]] = []
    recent_pax_arrivals: list[dict[str, Any]] = []
    if w_ref is not None and hasattr(w_ref, "passengers"):
        for m in sorted(w_ref.passengers.manifests.values(), key=lambda x: x.manifest_id):
            if m.status == "OFFERED" and m.origin_station_id == sid:
                open_pax.append({
                    "manifest_id": m.manifest_id,
                    "title": m.title,
                    "pax_count": int(m.pax_count),
                    "dest_station_id": m.dest_station_id,
                    "fare_cr": round(int(m.fare_minor) / float(CURRENCY_MINOR_PER_CR), 2),
                })
        recent_pax_arrivals = list(w_ref.passengers.station_arrivals.get(sid, ()))[-4:]

    # Live key prices at this port (so two hubs demonstrably differ and shortage recovery visibly changes quotes)
    key_prices_cr: dict[str, float] = {}
    if hasattr(trade, "unit_price_minor"):
        for cid in ("main_fuel_kg", "water_ice_kg", "volatiles_kg", "machine_parts_kg", "filtration_spares_kg", "rations_kg"):
            if cid in getattr(trade, "commodity_specs", {}):
                key_prices_cr[cid] = round(trade.unit_price_minor(sid, cid) / float(CURRENCY_MINOR_PER_CR), 2)

    projects_list = trade._station_project_notice(sid) if hasattr(trade, "_station_project_notice") else []
    commissioned_titles = [
        p["title"] for p in projects_list if str(p.get("status", "")).upper() == "COMMISSIONED"
    ]

    # Build grounded simulation-driven port news headlines (zero invented activity!)
    core_halted = [s for s in halted if s in ("refuel_main", "refuel_rcs", "resupply_o2", "repair_hull")]
    news_items: list[dict[str, str]] = []
    if core_halted:
        halted_txt = ", ".join(_plain_svc(s) for s in core_halted)
        news_items.append({
            "kind": "SHORTAGE",
            "headline": f"Service disruption: {halted_txt} halted at {st.name}.",
            "detail": (
                f"Depot reserves depleted; relief deliveries of {', '.join(_plain_comm(c) for c in blocked[:3])} restore normal rates."
                if blocked
                else "Depot tanks or repair bays require physical restocking before resuming normal service."
            ),
        })
    elif blocked:
        news_items.append({
            "kind": "DEMAND",
            "headline": f"Industrial demand: {st.name} lines waiting on {', '.join(_plain_comm(c) for c in blocked[:3])}.",
            "detail": "Spot buyers and relief contracts are quoting above baseline until local stocks recover.",
        })

    for title in commissioned_titles:
        news_items.append({
            "kind": "INFRASTRUCTURE",
            "headline": f"Commissioned upgrade online: {title}.",
            "detail": "Upgraded berthing machinery and improved service rates are now active on all arriving vessels.",
        })

    for d in deliveries[:2]:
        news_items.append({
            "kind": "DELIVERY",
            "headline": f"{d['callsign']} delivered {d['quantity_kg']:.0f} kg of {d['commodity_name']}.",
            "detail": f"Logged on the {st.name} receiving ledger; local depot reserves and market quotes updated.",
        })

    if recent_pax_arrivals:
        last_arr = recent_pax_arrivals[-1]
        news_items.append({
            "kind": "PASSENGERS",
            "headline": f"Crew shift landed: {last_arr.get('pax_count', 0)} passengers via {_human_ship_name(last_arr.get('ship_id', ''))}.",
            "detail": str(last_arr.get("title", "Scheduled station rotation completed.")),
        })

    if traffic["inbound_ships"]:
        inb_names = ", ".join(s["callsign"] for s in traffic["inbound_ships"][:3])
        news_items.append({
            "kind": "TRAFFIC",
            "headline": f"{traffic['inbound_count']} vessel(s) on inbound approach to {st.name}.",
            "detail": f"Tracked transponders on approach: {inb_names}.",
        })

    if not news_items:
        news_items.append({
            "kind": "OPERATIONS",
            "headline": f"{st.name} operating on normal shift schedule ({theme['hub_name']}).",
            "detail": f"{theme['local_specialty']}.",
        })

    # Contextual recurring-character greeting reacting to real port state
    if core_halted:
        halted_txt = ", ".join(_plain_svc(s) for s in core_halted)
        greeting = (
            f"{lead['name']} ({lead['desk']}): \"Heads up, skipper — {halted_txt} are down until fresh stock hits the piers. "
            f"Check the board if you can haul relief.\""
        )
    elif commissioned_titles and deliveries:
        greeting = (
            f"{lead['name']} ({lead['desk']}): \"Welcome back to {st.name}. {commissioned_titles[0]} is humming on the outer ring, "
            f"and {deliveries[0]['callsign']}'s {deliveries[0]['commodity_name']} drop kept the hoppers moving.\""
        )
    elif commissioned_titles:
        greeting = (
            f"{lead['name']} ({lead['desk']}): \"{commissioned_titles[0]} is online and turning cranes faster than last watch. "
            f"Good to have steady hands at {st.name}.\""
        )
    elif deliveries:
        greeting = (
            f"{lead['name']} ({lead['desk']}): \"Receiving just cleared {deliveries[0]['quantity_kg']:.0f} kg of "
            f"{deliveries[0]['commodity_name']} from {deliveries[0]['callsign']}. Berths are open and prices are live.\""
        )
    else:
        greeting = (
            f"{lead['name']} ({lead['desk']}): \"Welcome to {st.name}. {theme['tagline']} "
            f"{len(open_contracts)} freight job(s) and {len(open_pax)} passenger manifest(s) posted on the concourse.\""
        )

    return {
        "ok": True,
        "station_id": sid,
        "station_name": st.name,
        "region_id": st.region_id,
        "parent_body_id": st.parent_body_id,
        "hub_id": theme["hub_id"],
        "hub_theme": theme["hub_theme"],
        "hub_name": theme["hub_name"],
        "tagline": theme["tagline"],
        "local_specialty": theme["local_specialty"],
        "economic_role": str(ind.get("economic_role") or ""),
        "characters": characters,
        "character_greeting": greeting,
        "traffic": traffic,
        "recent_deliveries": deliveries,
        "news_items": news_items[:6],
        "open_contracts": open_contracts[:8],
        "open_passenger_services": open_pax[:6],
        "recent_passenger_arrivals": recent_pax_arrivals,
        "station_projects": projects_list,
        "key_prices_cr": key_prices_cr,
        "shortage_alert": visual["shortage_alert"],
        "halted_services": halted,
        "blocked_inputs": blocked,
        "visual_profile": visual,
    }
