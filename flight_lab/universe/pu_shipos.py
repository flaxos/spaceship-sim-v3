"""Authoritative Persistent Universe ShipOS backup terminal & synced crew chat (PU-24, ADR-112).

Zero forked authority and zero physics cheats:
  - Read-only queries (`help`, `status`, `alerts`, `targets`) are pure read projections strictly
    filtered by A21 Fog-of-War (`build_bridge_view`) and permitted for `OBSERVER` accounts.
  - Every mutating command (`cut`, `undock`, `dock`, `hold`, `killvel`, `retro`, `flipburn`,
    `align`, `dockalign`, `abort`, `target`, `claim`, `release`, `arm`, `breaker hud reset`,
    `patch`, `rad`, `seal`, `open`, `vent`, `press`, `dc`, `juice`, `ping`, `fire`, `torp`,
    `chaff`, `pdc`, `targetsub`, `jam`, `salvage`, and `plan <phrase>` / direct phrases) routes
    through the exact same `AuthService` RBAC + `UniverseRuntime` / `PersistentCombatEngine`
    checks as visual Godot and Web controls.
"""
from __future__ import annotations

import math
from typing import Any

from ..fleet import ShipActor
from ..shipos import parse_line, parse_phrase
from ..subsystems import SUBSYSTEM_KEYS
from .bridge_view import build_bridge_view


PU_SHIPOS_HELP_LINES: tuple[str, ...] = (
    "PU SHIPOS COMMANDS (identical seat RBAC & physics rules as 3D Bridge):",
    "  READ-ONLY: help | status | alerts | targets | comms | blackbox | crew | crewops | maint | belt | hangar | career | charter | industry | projects | pins | c2 | tether | drydock | standing | watchbrief | portnews [station_id]",
    "  WATCH:     watchbrief | watchbrief open | watchbrief quiet <on|off> | watchbrief book <refuel_main|resupply_provisions|dockyard_inspection> | watchbrief fulfill <booking_id> | watchbrief cancel <booking_id> | watchbrief meal <serve|keep> | watchbrief practice <conservative|balanced> | watchbrief rest | watchbrief dismiss",
    "  CREW/MAINT: crewops | maint | practice <conservative|balanced|overdrive> | inspect | overhaul <drive|reactor|rcs|life_support|hull_overhaul> | cancelmaint <order_id> | provisions | rest <crew_id>",
    "  COMPANY:    company | company create <name> [capital_cr] | company assign [ship_id] | company route <src> <dst> <commodity> [kg] [runs]",
    "  CAREER:    career | pay <account_id> <cr> [memo] | charter [dest_st] [commodity] [shuttle|trade] [runs] | stopcharter",
    "  MINING:    belt | prospect [deposit_id] | mine [deposit_id] [kg]",
    "  HANGAR:    hangar | stash <commodity> [kg] | unstash <commodity> [kg] | pump <main_fuel_kg|rcs_fuel_kg|o2_kg> [kg]",
    "  REFINERY:  refine <recipe_id> [batches] | cancelrefine <job_id>",
    "  COMMS:     comms | reply <choice_id|1..4> | blackbox | decode <box_id>",
    "  LOBBY:     crew | handoff <seat> [account|any] | accept <seat> | cancelhandoff <seat> | ready [on|off]",
    "  CREW CHAT: say <message> (synced across ship crew in Godot & Web)",
    "  HELM: claim [seat] | release [seat] | arm | cut | undock | dock",
    "        hold | killvel | retro | flipburn [sec|mark] | align [tgt] | dockalign | abort | target <id>",
    "        tether <attach [tgt]|detach|reel|payout|hold|deliver [station]> | grapple [tgt] | winch <reel|payout|hold> | deliver [station]",
    "  DOCK: drydock | standing | refit <loadout_id> | buyship <hull_id> [drive_profile]",
    "  ENG:  breaker hud reset | patch <subsys> | rad <ext|ret> | juice",
    "        seal <deck> | open <deck> | vent <deck|all> | press <deck|all> | dc <deck|recall>",
    "        resupply <ship_id> <fuel|rcs|o2|battery|rail|torp|cm|pdc|probe> [amount]",
    "  OPS:  ping | probe [tgt] | pulseprobe [id] | fire [tgt] | torp [tgt] | chaff",
    "        pdc <hold|intercept|strafe|both> | targetsub <subsys|auto> | jam <on|off> | salvage [wreck_id]",
    "  CIC:  pin <label> [waypoint|threat|brake|rendezvous] [tgt | x y z] | unpin <id> | clearpins",
    "  CMD:  condition <green|yellow|red> | dcprio <deck|auto> | iff <dark|merchant|coalition>",
    "        watch <eng|ops> <on|off> [conservative|aggressive|stealth]",
    "        c2 <ally> <waypoint|flank|hold|target|tot> [tgt | x y z] [tot_s] | c2ack <id> <accept|override> | c2cancel <id>",
    "  PLAN: plan <natural phrase> (preview intent) | or type natural phrase directly",
)


def _format_pu_status(
    *,
    ship_id: str,
    account_id: str,
    world: Any,
) -> list[str]:
    node = world.scheduler.nodes.get(ship_id)
    rec = world.runtime.registry.get(ship_id)
    if node is None or rec is None or not isinstance(rec.actor, ShipActor):
        return [f"ERR: unknown ship {ship_id}"]
    actor: ShipActor = rec.actor
    eng = node.engineering
    bv = build_bridge_view(
        account_id=account_id,
        ship_id=ship_id,
        runtime=world.runtime,
        auth=world.auth,
        catalogue=world.catalogue,
        scheduler=world.scheduler,
        active_plan=world.autonomy.active_plan_for_ship(ship_id),
        combat=world.combat,
        trade=world.trade,
    ) or {}
    tel = bv.get("telemetry") if isinstance(bv.get("telemetry"), dict) else {}
    cbt = bv.get("combat") if isinstance(bv.get("combat"), dict) else {}
    comps = cbt.get("compartments") if isinstance(cbt.get("compartments"), dict) else {}
    hud_ok = bool(getattr(actor.systems, "hud_bus_online", True))
    seats_s = " ".join(f"{k}:{v.split(':')[0] if v else 'OPEN'}" for k, v in actor.pilot.seats.items() if k in ("helm", "engineering", "ops", "command"))
    dock_s = f"DOCKED@{node.docked_station_id}/{node.docked_berth_id}" if node.docked_station_id else str(node.fidelity)
    wos = cbt.get("watch_officers") if isinstance(cbt.get("watch_officers"), dict) else {}
    wo_s = " ".join(
        f"{k[:3].upper()}:{'ON/' + str(v.get('doctrine', 'CON'))[:3] if v.get('enabled') else 'OFF'}"
        for k, v in wos.items()
        if isinstance(v, dict)
    ) or "OFF"
    fuel_pct = (100.0 * eng.main_fuel_kg / max(1.0, eng.main_fuel_cap_kg))
    hull_pct = eng.hull_integrity * 100.0
    state_label = f"Docked at {node.docked_station_id}" if node.docked_station_id else ("Powered burn" if str(node.fidelity) == "POWERED" else "Coasting")
    summary_line = (
        f"SUMMARY {ship_id} · {state_label} · Fuel {fuel_pct:.0f}% ({eng.main_fuel_kg:.0f} kg) · "
        f"Hull {hull_pct:.0f}% · Drive {eng.temp_k:.0f} K · Condition {str(cbt.get('alert_condition', 'GREEN')).capitalize()}"
    )
    lines = [
        summary_line,
        f"SHIP {ship_id} ({actor.systems.hull_id} / FIT {getattr(actor.systems, 'loadout_id', 'standard')}) · {dock_s} · FRAME {node.frame_id} · COND {cbt.get('alert_condition', 'GREEN')} · HUD {'ONLINE' if hud_ok else 'TRIPPED [run: breaker hud reset]'}",
        f"NAV  SPD {float(tel.get('speed_mps', 0.0)):.1f} m/s ({tel.get('velocity_frame', 'BODY_ORBIT')}) · ALT {float(tel.get('altitude_m', 0.0))/1000.0:.1f} km · ASSIST {actor.assist.mode}/{actor.assist.phase} · TGT {bv.get('selected_target_id') or 'NONE'} · TETH {str((cbt.get('tether') or {}).get('state', 'FREE'))}",
        f"ENG  FUEL {eng.main_fuel_kg:.0f}/{eng.main_fuel_cap_kg:.0f} kg · RCS {eng.rcs_fuel_kg:.0f} kg · BAT {eng.battery_j/1e6:.1f}/{eng.battery_cap_j/1e6:.0f} MJ · TEMP {eng.temp_k:.0f} K · RAD {'EXT' if eng.radiator_deployed else 'STEALTH'} · HULL {eng.hull_integrity*100.0:.0f}%",
        f"ATMO {comps.get('atmo_status', 'PRESSURIZED')} ({float(comps.get('mean_pressure_kpa', 101.3)):.0f} kPa) · O2 {eng.o2_kg:.1f} kg (LEAK {eng.o2_leak_kg_s*3600.0:.2f} kg/h) · JUICE {cbt.get('juice_doses', 3)}/{cbt.get('juice_doses_cap', 3)} · DC {comps.get('dc_deck') or 'IDLE'} (PRIO {cbt.get('dc_priority_deck') or 'AUTO'})",
        f"OPS  RAIL {cbt.get('railgun_ammo', 0)}/{cbt.get('railgun_ammo_cap', 0)} · TORP {cbt.get('torpedo_ammo', 0)} · CM {cbt.get('cm_ammo', 0)} · PRB {cbt.get('probe_ammo', 0)}/{cbt.get('probe_ammo_cap', 0)} · PDC {cbt.get('pd_ammo', 0)} ({cbt.get('pdc_mode', 'HOLD')}) · JAM {'ON' if cbt.get('jammer_active') else 'OFF'} · SUB {(cbt.get('target_subsystem') or 'auto').upper()} · IFF {cbt.get('iff_mode', 'COALITION')}",
        f"CMD  WO {wo_s} · PINS {len(bv.get('cic_pins') or ())} · C2 {len(bv.get('c2_orders') or ())} (PEND {len(bv.get('c2_pending_for_me') or ())}) · SEATS {seats_s}",
    ]
    return lines


def _format_pu_alerts(*, ship_id: str, account_id: str, world: Any) -> list[str]:
    node = world.scheduler.nodes.get(ship_id)
    rec = world.runtime.registry.get(ship_id)
    if node is None or rec is None or not isinstance(rec.actor, ShipActor):
        return [f"ERR: unknown ship {ship_id}"]
    actor: ShipActor = rec.actor
    eng = node.engineering
    alerts: list[str] = []
    if not bool(getattr(actor.systems, "hud_bus_online", True)):
        alerts.append("[CRITICAL] HUD BUS TRIPPED — run `breaker hud reset` (0.5 MJ battery)")
    if eng.thermal_tripped or eng.temp_k >= eng.t_warn_k:
        alerts.append(f"[WARN] THERMAL {eng.temp_k:.0f} K (trip {eng.t_trip_k:.0f} K) — extend radiators (`rad ext`)")
    if eng.o2_leak_kg_s > 1e-6:
        alerts.append(f"[CRITICAL] HULL BREACH O2 LEAK {eng.o2_leak_kg_s*3600.0:.2f} kg/h — dispatch DC team (`dc <deck>`)")
    for sk, sn in actor.subsystems.nodes.items():
        if sn.status != "NOMINAL" or float(sn.health) < 0.99:
            alerts.append(f"[SUBSYS] {sk}: {sn.status} ({float(sn.health)*100.0:.0f}%)")
    for cid, comp in actor.compartments.compartments.items():
        if comp.fire_level > 0.05 or comp.breach_rate > 0.05 or comp.coolant_leak > 0.05 or comp.is_vacuum():
            alerts.append(
                f"[DECK] {cid}: {comp.state_tag()} {comp.pressure_kpa:.0f} kPa "
                f"(fire {comp.fire_level*100:.0f}%, breach {comp.breach_rate*100:.0f}%, sealed={comp.hatch_sealed}, dc={comp.dc_team})"
            )
    if eng.main_fuel_kg <= 50.0:
        alerts.append(f"[WARN] LOW MAIN FUEL ({eng.main_fuel_kg:.1f} kg)")
    if hasattr(world, "comms") and hasattr(world.comms, "active_hail_for_ship"):
        ah = world.comms.active_hail_for_ship(ship_id, account_id=account_id)
        if ah is not None:
            alerts.append(f"[COMMS] INCOMING HAIL from {ah.sender}: `{ah.text[:80]}` — run `comms` or `reply <1..{len(ah.choices)}>`")
    ho_s = getattr(world.runtime, "handoff_offers", {}).get(ship_id) or {}
    for h_seat, h_info in sorted(ho_s.items()):
        alerts.append(f"[HANDOFF] {h_seat.upper()} offered by {h_info.get('from', '?')} -> {h_info.get('to', 'ANY')} (run `accept {h_seat}`)")
    if not alerts:
        return ["ALERTS: CLEAR — all ship buses, subsystems, and 6 decks nominal."]
    return alerts


def _format_pu_targets(*, ship_id: str, account_id: str, world: Any) -> list[str]:
    bv = build_bridge_view(
        account_id=account_id,
        ship_id=ship_id,
        runtime=world.runtime,
        auth=world.auth,
        catalogue=world.catalogue,
        scheduler=world.scheduler,
        active_plan=world.autonomy.active_plan_for_ship(ship_id),
        combat=world.combat,
        trade=world.trade,
    ) or {}
    lines: list[str] = []
    for st in bv.get("local_stations") or ():
        lines.append(f"[STATION] {st['station_id']} · {float(st.get('range_m', 0.0))/1000.0:.1f} km")
    for ns in bv.get("nearby_ships") or ():
        tag = "HOSTILE" if ns.get("hostile") else "SHIP"
        vis = str(ns.get("visibility", "CLEAR"))
        umb = " [UMBILICAL READY]" if ns.get("umbilical_ready") else ""
        lines.append(f"[{tag}] {ns['ship_id']} · {float(ns.get('range_m', 0.0))/1000.0:.2f} km · {vis}{umb}")
    for wk in bv.get("nearby_wrecks") or ():
        rdy = " [SALVAGE READY]" if wk.get("salvage_ready") else ""
        lines.append(f"[WRECK] {wk['wreck_id']} ({wk.get('origin_entity_id', '')}) · {float(wk.get('range_m', 0.0)):.0f} m{rdy}")
    if not lines:
        return ["CONTACTS: None in local sensor range (use `ping` for 30 km active LIDAR sweep)."]
    return lines


def _format_pu_pins(*, ship_id: str, account_id: str, world: Any) -> list[str]:
    bv = build_bridge_view(
        account_id=account_id,
        ship_id=ship_id,
        runtime=world.runtime,
        auth=world.auth,
        catalogue=world.catalogue,
        scheduler=world.scheduler,
        active_plan=world.autonomy.active_plan_for_ship(ship_id),
        combat=world.combat,
        trade=world.trade,
    ) or {}
    pins = bv.get("cic_pins") or []
    if not pins:
        return ["CIC PINS: 0/6 active (use `pin <label> [kind] [tgt|x y z]`)."]
    lines: list[str] = [f"CIC PINS ({len(pins)}/6):"]
    for p in pins:
        rp = p.get("rel_position_m") or [0.0, 0.0, 0.0]
        dist_m = math.sqrt(float(rp[0]) ** 2 + float(rp[1]) ** 2 + float(rp[2]) ** 2)
        lines.append(
            f"  [{p['id']}] {p['kind']} · {p['label']} · {dist_m/1000.0:.2f} km · by {p.get('owner_ship', ship_id)}/{p.get('seat', 'cic')}"
        )
    return lines


def _format_pu_c2(*, ship_id: str, account_id: str, world: Any) -> list[str]:
    bv = build_bridge_view(
        account_id=account_id,
        ship_id=ship_id,
        runtime=world.runtime,
        auth=world.auth,
        catalogue=world.catalogue,
        scheduler=world.scheduler,
        active_plan=world.autonomy.active_plan_for_ship(ship_id),
        combat=world.combat,
        trade=world.trade,
    ) or {}
    allies = bv.get("datalink_allies") or {}
    orders = bv.get("c2_orders") or []
    pending = bv.get("c2_pending_for_me") or []
    lines: list[str] = []
    if allies:
        lines.append(f"SQUADRON DATALINK ALLIES ({len(allies)}):")
        for aid, info in sorted(allies.items()):
            lm = str(info.get("link_mode", "OCCLUDED"))
            extra = f" via {info['relay_id']}" if info.get("relay_id") else (f" blocked by {info['occluded_by']}" if lm == "OCCLUDED" else "")
            st_tag = "DOCKED" if info.get("docked") else "FREE"
            lines.append(f"  {aid} ({info.get('hull_id', '')}, {st_tag}) · {lm}{extra}")
    else:
        lines.append("SQUADRON DATALINK ALLIES: none on current primary body.")
    if pending:
        lines.append(f"PENDING C2 PROPOSALS FOR {ship_id} ({len(pending)} — run `c2ack <id> <accept|override>`):")
        for o in pending:
            lines.append(f"  [{o['order_id']}] {o['kind']} from {o['issuer_ship']} ({o.get('target_id') or o.get('rel_position_m')})")
    if orders:
        lines.append(f"SQUADRON C2 ORDERS ({len(orders)}):")
        for o in orders[-6:]:
            lines.append(
                f"  [{o['order_id']}] {o['issuer_ship']} -> {o['target_ship']} · {o['kind']} · {o['status']} ({o.get('link_mode', '')})"
            )
    else:
        lines.append("SQUADRON C2 ORDERS: none active.")
    return lines


def _format_pu_tether(*, ship_id: str, account_id: str, world: Any) -> list[str]:
    bv = build_bridge_view(
        account_id=account_id,
        ship_id=ship_id,
        runtime=world.runtime,
        auth=world.auth,
        catalogue=world.catalogue,
        scheduler=world.scheduler,
        active_plan=world.autonomy.active_plan_for_ship(ship_id),
        combat=world.combat,
        trade=world.trade,
    ) or {}
    t = (bv.get("combat") or {}).get("tether") or {}
    st = str(t.get("state", "FREE"))
    if st != "ATTACHED":
        return [
            f"TOW TETHER: {st} (max {float(t.get('max_tension_n', 12000.0)):.0f} N) — close within grapple range & <= 1.25 m/s, then run `tether attach [target]`."
        ]
    deliv = f" · DELIVER READY @ {t['deliver_station_id']}" if t.get("deliver_ready") else (
        f" · nearest station {t['deliver_station_id']} ({t['deliver_range_m']} m)" if t.get("deliver_station_id") else ""
    )
    return [
        f"TOW TETHER: ATTACHED -> {t.get('target_id')} ({t.get('target_kind')}) · REST {float(t.get('rest_length_m', 0.0)):.1f} m · SPOOL {t.get('spool_mode', 'HOLD')} · TENSION {float(t.get('tension_n', 0.0)):.0f}/{float(t.get('max_tension_n', 12000.0)):.0f} N{deliv}"
    ]


def _format_pu_standing(*, account_id: str, world: Any) -> list[str]:
    st_map = world.trade.get_account_standing(account_id) if hasattr(world.trade, "get_account_standing") else {}
    if not st_map:
        return ["STANDING: unavailable."]
    lines = ["CAREER FACTION STANDING:"]
    for fid, info in st_map.items():
        lines.append(
            f"  {info['name']} ({fid}): {info['points']} pts · {info['tier']} ({info['discount_pct']}% drydock discount)"
        )
    return lines


def _format_pu_drydock(*, ship_id: str, account_id: str, world: Any) -> list[str]:
    doc = world.get_ship_drydock(ship_id, account_id=account_id) if hasattr(world, "get_ship_drydock") else {"ok": False}
    if not doc.get("ok"):
        return [f"DRYDOCK: unavailable ({doc.get('reason', 'err')})"]
    st_info = doc.get("station_standing") or {}
    lines = [
        f"DRYDOCK [{doc['ship_id']} · {doc['hull_id']} · FIT {doc['loadout_id']} · MOUNT {doc['weapon_mount']} ({doc['weapon_gimbal_deg']:.0f}deg)]",
        f"  STATION {doc.get('docked_station_id') or 'UNDOCKED'} · FACTION {doc.get('station_faction_name')} ({st_info.get('points', 0)} pts {st_info.get('tier', 'NEUTRAL')}, {st_info.get('discount_pct', 0)}% off) · WALLET {doc.get('wallet_cr', 0):.0f} Cr · OPEN BERTHS {doc.get('open_berths', 0)}",
    ]
    elig_fits = [f"{r['loadout_id']}({r['cost_cr']:.0f}Cr)" for r in doc.get("loadouts", ()) if r.get("eligible")]
    lines.append(f"  ELIGIBLE REFITS: {', '.join(elig_fits) if elig_fits else 'NONE (dock or check hull/standing)'}")
    elig_hulls = [f"{h['hull_id']}({h['cost_cr']:.0f}Cr)" for h in doc.get("shipyard_hulls", ()) if h.get("eligible")]
    lines.append(f"  SHIPYARD HULLS: {', '.join(elig_hulls) if elig_hulls else 'NONE (dock/berth/standing)'}")
    return lines


def _format_pu_comms(*, ship_id: str, account_id: str, world: Any) -> list[str]:
    if not hasattr(world, "comms") or not hasattr(world.comms, "comms_deck_for_ship"):
        return ["COMMS: unavailable"]
    deck = world.comms.comms_deck_for_ship(
        ship_id,
        now_ns=int(world.runtime.clock.sim_time_ns),
        account_id=account_id,
        trade=getattr(world, "trade", None),
    )
    lines: list[str] = []
    ah = deck.get("active_hail")
    if isinstance(ah, dict):
        lines.append(f"ACTIVE HAIL [{ah['id']}] · {ah['sender']} ({ah.get('remaining_s', 0):.0f}s left):")
        lines.append(f"  {ah['text']}")
        for idx, ch in enumerate(ah.get("choices") or ()):
            extra = f" [IFF:{ch['require_iff']}]" if ch.get("require_iff") else ""
            extra += f" [{ch['toll_cr']:.0f} Cr]" if ch.get("toll_cr") else ""
            lines.append(f"    [{idx + 1}] {ch['id']}: {ch['label']}{extra}")
    else:
        lines.append("COMMS DECK: No active interactive hail.")
    if deck.get("civilian_watch"):
        lines.append(deck["civilian_watch"])
    hist = deck.get("comms_history") or ()
    if hist:
        lines.append("RECENT HAILS:")
        for h in hist[-4:]:
            lines.append(f"  {h['sender']} [{h['status']}]: {h.get('outcome_note') or h.get('text', '')[:70]}")
    return lines


def _format_pu_blackbox(*, ship_id: str, account_id: str, world: Any) -> list[str]:
    if not hasattr(world, "comms") or not hasattr(world.comms, "comms_deck_for_ship"):
        return ["BLACK BOX: unavailable"]
    deck = world.comms.comms_deck_for_ship(
        ship_id,
        now_ns=int(world.runtime.clock.sim_time_ns),
        account_id=account_id,
        trade=getattr(world, "trade", None),
    )
    boxes = deck.get("black_boxes") or ()
    if not boxes:
        return ["BLACK BOX RECORDERS: none recovered yet (salvage or tow-deliver a wreck)."]
    lines = [f"BLACK BOX RECORDERS ({len(boxes)}):"]
    for b in boxes:
        st_tag = f"DECODED@{b.get('decoded_station_id')}" if b.get("decoded") else "UNDECODED (dock & run `decode " + b["box_id"] + "`)"
        lines.append(f"  {b['box_id']} · {b['title']} [{str(b.get('method', '')).upper()}] · {st_tag}")
    return lines


def _format_pu_crew(*, account_id: str, world: Any) -> list[str]:
    sq = world.runtime.build_squadron_state(account_id, world.auth, scheduler=world.scheduler, combat=world.combat)
    lines = [f"SQUADRON LOBBY · READY CREW: {sq['ready_count']} ({'YOU: READY' if sq['you_ready'] else 'YOU: NOT READY'})"]
    for s in sq.get("ships", ()):
        seats = s.get("seats", {})
        st_str = " ".join(f"{k[:3].upper()}:{v}" for k, v in seats.items())
        ho = s.get("handoff_offers") or {}
        ho_str = (" · HOF:" + ",".join(f"{k}->{v.get('to', 'ANY')}" for k, v in ho.items())) if ho else ""
        lines.append(f"  {s['ship_id']} ({s['hull_id']}, {s['fidelity']}) · {st_str}{ho_str}")
    return lines


def _format_pu_belt(*, ship_id: str, account_id: str, world: Any) -> list[str]:
    info = world.get_ship_mining(ship_id, account_id=account_id)
    if not info.get("ok"):
        return [f"BELT SCANNER UNAVAILABLE: {info.get('reason', 'error')}"]
    lines = [
        f"BELT MINING SCANNER ({info['primary_body_id'].upper()}) · HOLD {info['cargo_mass_kg']:.0f}/{info['cargo_cap_kg']:.0f} kg · "
        f"CAP {info['pd_capacitor_mj']:.1f}/{info['pd_capacitor_max_mj']:.0f} MJ · MAX PULSE {info['max_pulse_kg']:.0f} kg"
    ]
    deps = info.get("deposits") or []
    if not deps:
        lines.append("  No orbital belt deposits around this body.")
        return lines
    for d in deps:
        if d.get("surveyed"):
            comp = f"{d.get('commodity_id')} ({d.get('composition_grade')}, {float(d.get('remaining_kg') or 0.0):.0f} kg rem)"
        else:
            comp = "UNSURVEYED (prospect <=5km)"
        st_tag = "EXTRACT READY" if d.get("extract_ready") else ("PROSPECT READY" if d.get("prospect_ready") else ("DEPLETED" if d.get("depleted") else ("OCCLUDED" if d.get("occluded") else "CLOSING")))
        lines.append(f"  {d['deposit_id']} · {d['name']} · {float(d['range_m']):.0f}m · {float(d['rel_speed_mps']):.1f}m/s · {comp} · [{st_tag}]")
    return lines


def _format_pu_hangar(*, ship_id: str, account_id: str, world: Any) -> list[str]:
    info = world.get_ship_hangar(ship_id, account_id=account_id)
    if not info.get("ok"):
        return [f"STATION HANGAR UNAVAILABLE: {info.get('reason', 'error')}"]
    lines = [
        f"STATION HANGAR · {info['station_name']} ({'DOCKED' if info['docked'] else 'REMOTE VIEW'}) · "
        f"LOCKER {info['used_kg']:.0f}/{info['capacity_kg']:.0f} kg · WALLET {info['wallet_cr']:.0f} Cr (-{info['discount_pct']}%)"
    ]
    items = info.get("items") or []
    if items:
        lines.append("  STORED: " + ", ".join(f"{it['commodity_id']}={it['mass_kg']:.0f}kg" for it in items))
    else:
        lines.append("  STORED: (empty locker)")
    jobs = info.get("jobs") or []
    if jobs:
        for j in jobs[:4]:
            lines.append(f"  JOB {j['job_id']} · {j['recipe_id']} x{j['batches']} · {j['status']} ({int(round(float(j['progress']) * 100))}%, {float(j['remaining_s']):.0f}s rem)")
    else:
        lines.append("  REFINERY: idle (recipes: " + ", ".join(r["recipe_id"] for r in (info.get("recipes") or [])) + ")")
    return lines


def _format_pu_career(*, account_id: str, world: Any) -> list[str]:
    info = world.get_account_career(account_id)
    if not info.get("ok"):
        return ["CAREER LOGBOOK UNAVAILABLE"]
    st = info.get("stats") or {}
    lines = [
        f"CAREER LOGBOOK · {info['display_name']} ({info['rank']} · Score {info['career_score']}/{info['next_rank_score']})",
        f"  WALLET: {info['wallet_cr']:.0f} Cr · EARNED {info['total_earned_cr']:.0f} Cr · SPENT {info['total_spent_cr']:.0f} Cr · NET {info['net_profit_cr']:+.0f} Cr",
        f"  OPS: {st.get('contracts_completed', 0)} contracts · {st.get('bounties_claimed', 0)} bounties · "
        f"{float(st.get('asteroids_mined_kg', 0)):.0f}kg mined · {st.get('refinery_batches_completed', 0)} refinery · "
        f"{st.get('charter_runs_completed', 0)} charters · {st.get('owned_ship_count', 0)} ships · {float(st.get('hangar_total_kg', 0)):.0f}kg stored",
    ]
    for r in (info.get("recent_receipts") or [])[:4]:
        lines.append(f"  RCPT {r.get('receipt_id', '')} · {r.get('kind', '')}")
    return lines


def _format_pu_charter(*, ship_id: str, world: Any) -> list[str]:
    info = world.get_ship_charter(ship_id)
    ch = info.get("charter")
    if not ch:
        return [f"FLEET CHARTER ({ship_id}): NONE ACTIVE (use `charter <dest_station> <commodity> [shuttle|trade] [runs]`)"]
    pr = f" · REASON: {ch['pause_reason']}" if ch.get("pause_reason") else ""
    return [
        f"FLEET CHARTER ({ship_id}): {ch['status']} [{ch['mode']}] · {ch['source_station_id']} <-> {ch['dest_station_id']} · "
        f"{ch['commodity_id']} · RUNS {ch['runs_completed']}/{ch['max_runs']} ({float(ch['total_moved_kg']):.0f} kg){pr}"
    ]


def _resolve_station_for_ship(world: Any, ship_id: str, explicit_station: str = "") -> str | None:
    if explicit_station and explicit_station in world.catalogue.stations:
        st = world.catalogue.stations[explicit_station]
        if st.public_visible:
            return explicit_station
    node = world.scheduler.nodes.get(ship_id)
    if node is not None and node.docked_station_id:
        return str(node.docked_station_id)
    if node is not None:
        same_body = [
            sid for sid, st in sorted(world.catalogue.stations.items())
            if st.public_visible and st.parent_body_id == node.primary_body_id
        ]
        if same_body:
            return same_body[0]
    pub = [sid for sid, st in sorted(world.catalogue.stations.items()) if st.public_visible]
    return pub[0] if pub else None


def _format_pu_industry(*, ship_id: str, world: Any, station_id: str = "") -> list[str]:
    sid = _resolve_station_for_ship(world, ship_id, station_id)
    if not sid or not hasattr(world.trade, "station_industry_status"):
        return ["INDUSTRY: no station industry telemetry available."]
    ind = world.trade.station_industry_status(sid)
    st = world.catalogue.stations.get(sid)
    st_name = st.name if st is not None else sid
    lines = [
        f"INDUSTRY @ {st_name} ({sid}) · {ind.get('region_role', '')} · {ind.get('economic_role', '')}",
    ]
    halted_svc = ind.get("halted_services") or []
    lines.append(
        "  SERVICES: " + ("ALL ONLINE" if not halted_svc else f"HALTED ({', '.join(halted_svc)})")
    )
    for r in ind.get("recipes") or ():
        miss = f" [MISSING: {', '.join(r['missing_inputs'])}]" if r.get("missing_inputs") else ""
        res_s = f" · reserve {float(r['reserve_remaining_kg'])/1000.0:.1f} t" if r.get("reserve_remaining_kg") is not None else ""
        lines.append(
            f"  RECIPE {r['recipe_id']}: {r['status']} (runs {r['runs_completed']}, blocked {r['runs_blocked_input']}){miss}{res_s}"
        )
    for res in ind.get("reserves") or ():
        lines.append(
            f"  RESERVE {res['source']}: {float(res['remaining_kg'])/1000.0:.1f}/{float(res['baseline_kg'])/1000.0:.1f} t ({res['pct_remaining']}%)"
        )
    return lines


def _format_pu_projects(*, ship_id: str, world: Any, station_id: str = "") -> list[str]:
    sid = _resolve_station_for_ship(world, ship_id, station_id)
    if not sid:
        return ["STATION PROJECTS: no station selected."]
    svc = world.trade.station_services(sid)
    projs = svc.get("station_projects") or []
    st = world.catalogue.stations.get(sid)
    st_name = st.name if st is not None else sid
    if not projs:
        return [f"STATION PROJECTS @ {st_name}: no active expansion projects at this station."]
    lines = [f"STATION PROJECTS @ {st_name} ({len(projs)}):"]
    for p in projs:
        lines.append(f"  [{p['status']}] {p['title']} — {p['summary']}")
    return lines


def _format_pu_passengers(*, ship_id: str, world: Any) -> list[str]:
    if not hasattr(world, "get_ship_passengers"):
        return ["PASSENGERS: unavailable."]
    st = world.get_ship_passengers(ship_id)
    lines = [
        f"PASSENGERS ({ship_id}) · BERTHS {st['boarded_pax']}/{st['hab_berths']} (Free {st['free_berths']}) · Mass {st['passenger_mass_kg']:.0f} kg",
    ]
    for m in st.get("active_manifests") or ():
        lines.append(f"  [{m['status']}] {m['manifest_id']} · {m['title']} ({m['pax_count']} pax -> {m['dest_station_id']} · {m['fare_cr']:.0f} Cr)")
    for m in st.get("diverted_rescues") or ():
        lines.append(f"  [RESCUE NEEDED] {m['manifest_id']} @ {m['diverted_station_id']} -> {m['dest_station_id']} ({m['pax_count']} pax · escrow {m['escrow_cr']:.0f} Cr)")
    for m in (st.get("available_services") or ())[:5]:
        lines.append(f"  [SCHEDULED] {m['manifest_id']} · {m['title']} ({m['origin_station_id']} -> {m['dest_station_id']} · {m['pax_count']} pax · {m['fare_cr']:.0f} Cr)")
    return lines


def _format_pu_fleet_ops(*, ship_id: str, world: Any, account_id: str) -> list[str]:
    if not hasattr(world, "get_ship_fleet_ops"):
        return ["FLEET OPS: unavailable."]
    st = world.get_ship_fleet_ops(ship_id, account_id=account_id)
    pr = st.get("propellant") or {}
    env = st.get("environment") or {}
    cr = st.get("crew_readiness") or {}
    lines = [
        f"FLEET OPS ({ship_id}) · Berth {st.get('hull_berth_size', 'MEDIUM')} · Lab T{st.get('science_lab_tier', 0)} · "
        f"Crew {cr.get('active_crew', 1)}/{cr.get('min_crew', 2)} ({cr.get('status', 'FULL')}) · "
        f"He-3 {pr.get('fusion_pellets_kg', 0):.2f}/{pr.get('fusion_pellets_cap_kg', 12):.0f} kg · "
        f"Rad {env.get('radiation_dose_msv', 0):.1f} mSv · Fatigue {env.get('structural_fatigue', 0)*100:.0f}%",
    ]
    for sv in (st.get("surveys") or ())[:3]:
        lines.append(f"  [SCIENCE/{sv['status']}] {sv['survey_id']} · {sv['title']} (T{sv['required_lab_tier']} · {sv['bounty_cr']:.0f} Cr · nav: `rendezvous {sv.get('rendezvous_target_id', '')}`)")
    if st.get("active_race"):
        ar = st["active_race"]
        ng_hint = f" · nav: `rendezvous {ar['next_gate_target_id']}`" if ar.get("next_gate_target_id") else ""
        lines.append(f"  [ACTIVE RACE] {ar['circuit_id']} · Gate {ar['next_gate_index']} · {ar['elapsed_s']:.1f}s{ng_hint}")
    for c in (st.get("circuits") or ())[:3]:
        lines.append(f"  [CIRCUIT] {c['circuit_id']} · {c['title']} ({c['race_class']} · Entry {c['entry_fee_cr']:.0f} Cr · Gold {c['gold_payout_cr']:.0f} Cr)")
    for e in (st.get("escorts") or ())[:3]:
        lines.append(f"  [ESCORT/{e['status']}] {e['escort_id']} · {e['title']} ({e['reward_cr']:.0f} Cr · nav: `rendezvous {e.get('rendezvous_target_id', '')}`)")
    return lines


def _format_pu_company(*, account_id: str, world: Any) -> list[str]:
    if not hasattr(world, "list_companies"):
        return ["COMPANY: unavailable."]
    info = world.list_companies(account_id=account_id)
    cos = info.get("companies") or []
    if not cos:
        return ["COMPANY: Not a member of any shipping company (use `company create <name> [capital_cr]`)."]
    lines: list[str] = []
    for co in cos:
        pnl = co.get("pnl") or {}
        lines.append(
            f"COMPANY [{co['company_id']}] {co['name']} ({co['your_role']}) · Capital {pnl.get('working_capital_cr', 0):.0f} Cr · "
            f"Rev +{pnl.get('revenue_cr', 0):.0f} / Exp -{pnl.get('operating_expenses_cr', 0):.0f} / Net {pnl.get('net_operating_profit_cr', 0):+.0f} Cr · "
            f"Fleet {len(co.get('ship_ids') or ())} · Reconciled={pnl.get('books_reconciled')}"
        )
        for rt in co.get("routes") or ():
            lines.append(
                f"  ROUTE [{rt['route_id']}] {rt['title']}: {rt['status']} · Runs {rt['runs_completed']}/{rt['target_runs']} ({rt['total_moved_kg']:.0f} kg) · Ships {len(rt.get('assignments') or ())}"
            )
    return lines


def _format_pu_crew_ops(*, ship_id: str, world: Any) -> list[str]:
    if not hasattr(world, "get_ship_crew_ops"):
        return ["CREW & MAINTENANCE: unavailable."]
    st = world.get_ship_crew_ops(ship_id)
    if not st.get("ok"):
        return [f"CREW & MAINTENANCE: {st.get('reason', 'unavailable')}"]
    prov = st["provisions"]
    w = st["wear"]
    pay = st["payroll"]
    lines = [
        f"CREW & MAINTENANCE ({ship_id}) · PRACTICE {st['engineering_practice']} · SOULS {st['souls_aboard']} · PAYROLL {pay['daily_wage_cr']:.0f} Cr/day",
        f"  PROVISIONS: Water {prov['water_kg']:.0f}/{prov['water_cap_kg']:.0f} kg ({prov['days_water_remaining']:.1f}d) · Rations {prov['food_kg']:.0f}/{prov['food_cap_kg']:.0f} kg ({prov['days_food_remaining']:.1f}d) · Med {prov['medical_kg']:.0f} kg",
        f"  WEAR: Drive {w['drive']*100:.0f}% · Reactor {w['reactor']*100:.0f}% · RCS {w['rcs']*100:.0f}% · Life Support {w['life_support']*100:.0f}% · Hours {w['operating_hours']:.1f}h",
    ]
    for cm in st.get("crew") or ():
        tasks_s = ",".join(cm.get("delegated_tasks") or ()) or "none"
        lines.append(
            f"  CREW [{cm['crew_id']}] {cm['name']} ({cm['role']}, skill {cm['skill']:.2f}) · Watch {cm['watch_slot']} ({cm['status']}) · Fatigue {cm['fatigue']*100:.0f}% · Health {cm['health']*100:.0f}% · Tasks: {tasks_s}"
        )
    for wo in st.get("work_orders") or ():
        if wo["status"] in ("IN_PROGRESS", "PAUSED"):
            lines.append(
                f"  ORDER [{wo['order_id']}] {wo['subsystem_label']} @ {wo['station_id']}: {wo['status']} {wo['progress_pct']:.0f}% (owner {wo['created_by_account_id']})"
            )
    return lines


def _required_seat_for_pu_cmd(cmd: dict[str, Any]) -> str | None:
    kind = str(cmd.get("type", "")).lower()
    if kind in ("arm", "input", "cut", "undock", "dock", "assist", "abort_assist", "tether"):
        return "helm"
    if kind in ("claim", "release", "handoff_offer", "handoff_accept", "handoff_cancel"):
        return str(cmd.get("seat", "helm")).lower()
    if kind in ("engineering", "resupply_ship", "extract_deposit"):
        return "engineering"
    if kind in ("command", "watch_officer", "c2_order", "c2_cancel"):
        return "command"
    if kind in ("ops", "fire", "launch_torpedo", "launch_ordnance", "launch_countermeasure", "set_pdc_mode", "sensor_ping"):
        return "ops"
    if kind in ("select_target", "salvage_wreck", "cic_pin", "c2_response", "hail_reply", "decode_black_box", "lobby_ready", "prospect_deposit"):
        return "__command_ship__"
    return None


def _translate_to_pu_commands(raw_line: str) -> tuple[str, list[dict[str, Any]], str | None]:
    """Translate a typed ShipOS command line into `(mode, pu_commands, error_msg)`.

    `mode` is one of: `"read"`, `"chat"`, `"plan_preview"`, `"exec"`, `"error"`.
    """
    text = str(raw_line or "").strip()
    if not text:
        return "error", [], "empty_command"
    parts = text.split()
    cmd = parts[0].lower()
    args = parts[1:]

    if cmd in ("help", "?"):
        return "read", [{"read_kind": "help"}], None
    if cmd in ("status", "stat", "diag"):
        return "read", [{"read_kind": "status"}], None
    if cmd in ("alerts", "damage", "faults"):
        return "read", [{"read_kind": "alerts"}], None
    if cmd in ("targets", "contacts", "scan"):
        return "read", [{"read_kind": "targets"}], None
    if cmd in ("pins", "cicpins"):
        return "read", [{"read_kind": "pins"}], None
    if cmd in ("squadron", "allies") or (cmd == "c2" and not args):
        return "read", [{"read_kind": "c2"}], None
    if cmd == "tether" and not args:
        return "read", [{"read_kind": "tether"}], None
    if cmd in ("drydock", "fit", "loadouts"):
        return "read", [{"read_kind": "drydock"}], None
    if cmd in ("standing", "rep", "reputation", "factions"):
        return "read", [{"read_kind": "standing"}], None
    if cmd in ("comms", "hails", "hail") and not args:
        return "read", [{"read_kind": "comms"}], None
    if cmd in ("blackbox", "blackboxes", "bbox"):
        return "read", [{"read_kind": "blackbox"}], None
    if cmd in ("crew", "roster", "lobby", "handoffs"):
        return "read", [{"read_kind": "crew"}], None
    if cmd in ("belt", "deposits", "mining", "asteroids"):
        return "read", [{"read_kind": "belt"}], None
    if cmd in ("hangar", "locker", "warehouse", "refinery"):
        return "read", [{"read_kind": "hangar"}], None
    if cmd in ("career", "ledger", "logbook", "receipts"):
        return "read", [{"read_kind": "career"}], None
    if cmd in ("industry", "factory", "reserves"):
        return "read", [{"read_kind": "industry", "station_id": args[0] if args else ""}], None
    if cmd in ("projects", "project", "expansion"):
        return "read", [{"read_kind": "projects", "station_id": args[0] if args else ""}], None
    if cmd in ("crewops", "maint", "maintenance", "watches"):
        return "read", [{"read_kind": "crewops"}], None
    if cmd == "practice":
        if not args:
            return "error", [], "usage: practice <conservative|balanced|overdrive>"
        return "crew_ops", [{"action": "set_practice", "practice": args[0].upper()}], None
    if cmd == "inspect":
        return "crew_ops", [{"action": "inspect"}], None
    if cmd == "provisions":
        return "crew_ops", [{"action": "resupply_provisions"}], None
    if cmd == "overhaul":
        if not args:
            return "error", [], "usage: overhaul <drive|reactor|rcs|life_support|hull_overhaul>"
        return "crew_ops", [{"action": "start_maintenance", "subsystem": args[0].lower()}], None
    if cmd == "cancelmaint":
        if not args:
            return "error", [], "usage: cancelmaint <order_id>"
        return "crew_ops", [{"action": "cancel_maintenance", "order_id": args[0]}], None
    if cmd == "rest":
        if not args:
            return "error", [], "usage: rest <crew_id>"
        return "crew_ops", [{"action": "set_watch", "crew_id": args[0], "watch_slot": "REST"}], None
    if cmd == "company":
        if not args:
            return "read", [{"read_kind": "company"}], None
        sub_c = args[0].lower()
        if sub_c == "create" and len(args) >= 2:
            cap_v = 0.0
            if len(args) >= 3:
                try:
                    cap_v = float(args[-1])
                    nm = " ".join(args[1:-1])
                except ValueError:
                    nm = " ".join(args[1:])
            else:
                nm = args[1]
            return "company_act", [{"action": "create", "name": nm, "initial_capital_cr": cap_v}], None
        if sub_c == "assign":
            return "company_act", [{"action": "assign_ship", "ship_id": args[1] if len(args) >= 2 else ""}], None
        if sub_c == "route" and len(args) >= 4:
            kg_v = float(args[4]) if len(args) >= 5 else 150.0
            runs_v = int(args[5]) if len(args) >= 6 else 4
            return "company_act", [{"action": "create_route", "source_station_id": args[1], "dest_station_id": args[2], "commodity_id": args[3], "amount_kg": kg_v, "target_runs": runs_v}], None
        return "error", [], "usage: company | company create <name> [capital_cr] | company assign [ship_id] | company route <src> <dst> <commodity> [kg] [runs]"
    if cmd in ("portnews", "hub", "port_news"):
        return "read", [{"read_kind": "port_news", "station_id": args[0] if args else ""}], None
    if cmd in ("watchbrief", "watch_brief", "voyage"):
        if not args:
            return "read", [{"read_kind": "watch_brief"}], None
        sub_w = args[0].lower()
        if sub_w == "open":
            return "watch_act", [{"action": "watch_open", "manifest_id": args[1] if len(args) >= 2 else ""}], None
        if sub_w == "dismiss":
            return "watch_act", [{"action": "watch_dismiss"}], None
        if sub_w == "quiet":
            if len(args) >= 2:
                qv = args[1].lower() in ("on", "true", "1", "yes", "quiet")
                return "watch_act", [{"action": "watch_set_quiet_mode", "quiet_mode": qv}], None
            return "watch_act", [{"action": "watch_set_quiet_mode"}], None
        if sub_w == "meal" and len(args) >= 2:
            mv = args[1].lower()
            if mv in ("serve", "yes", "share"):
                return "watch_act", [{"action": "watch_serve_meal"}], None
            if mv in ("keep", "reserve", "no"):
                return "watch_act", [{"action": "watch_keep_stores"}], None
            return "error", [], "usage: watchbrief meal <serve|keep>"
        if sub_w == "book" and len(args) >= 2:
            svc_w = args[1].lower()
            payload_b: dict[str, Any] = {"action": "watch_book_service", "service_kind": svc_w}
            if len(args) >= 3:
                try:
                    payload_b["amount_kg"] = float(args[2])
                except ValueError:
                    return "error", [], "usage: watchbrief book <refuel_main|resupply_provisions|dockyard_inspection> [amount_kg]"
            return "watch_act", [payload_b], None
        if sub_w == "fulfill" and len(args) >= 2:
            return "watch_act", [{"action": "watch_fulfill_booking", "booking_id": args[1]}], None
        if sub_w == "cancel" and len(args) >= 2:
            return "watch_act", [{"action": "watch_cancel_booking", "booking_id": args[1]}], None
        if sub_w == "practice" and len(args) >= 2:
            return "watch_act", [{"action": "watch_set_practice", "practice": args[1].upper()}], None
        if sub_w == "rest":
            return "watch_act", [{"action": "watch_rest_crew", "crew_id": args[1] if len(args) >= 2 else ""}], None
        return "error", [], "usage: watchbrief | watchbrief open|quiet|book|fulfill|cancel|meal|practice|rest|dismiss"
    if cmd in ("pax", "passengers"):
        if not args:
            return "read", [{"read_kind": "passengers"}], None
        sub_p = args[0].lower()
        if sub_p in ("accept", "board", "disembark", "divert", "rescue", "cancel") and len(args) >= 2:
            p_cmd: dict[str, Any] = {"action": sub_p, "manifest_id": args[1]}
            if sub_p == "divert" and len(args) >= 3:
                p_cmd["reason"] = " ".join(args[2:])
            return "pax_act", [p_cmd], None
        return "error", [], "usage: pax | pax accept|board|disembark|divert|rescue|cancel <manifest_id>"
    if cmd in ("fleetops", "science", "race", "escort", "tender", "he3", "decon"):
        if cmd == "fleetops" and not args:
            return "read", [{"read_kind": "fleet_ops"}], None
        if cmd == "he3":
            amt = float(args[0]) if args else 4.0
            return "fleet_ops_act", [{"action": "refuel_fusion_pellets", "amount_kg": amt}], None
        if cmd == "decon":
            return "fleet_ops_act", [{"action": "decontaminate_crew"}], None
        if cmd == "tender":
            if not args:
                return "read", [{"read_kind": "fleet_ops"}], None
            svc = args[0].lower()
            p_t: dict[str, Any] = {"action": "tender_service", "service": svc}
            if len(args) >= 2:
                p_t["station_id"] = args[1]
            if len(args) >= 3:
                p_t["amount_kg"] = float(args[2])
            return "fleet_ops_act", [p_t], None
        if cmd == "science":
            if not args:
                return "read", [{"read_kind": "fleet_ops"}], None
            sub_s = args[0].lower()
            s_map = {"accept": "accept_survey", "sample": "collect_sample", "transmit": "transmit_data", "deliver": "deliver_sample"}
            if sub_s in s_map and len(args) >= 2:
                return "fleet_ops_act", [{"action": s_map[sub_s], "survey_id": args[1]}], None
            return "error", [], "usage: science | science accept|sample|transmit|deliver <survey_id>"
        if cmd == "race":
            if not args:
                return "read", [{"read_kind": "fleet_ops"}], None
            sub_r = args[0].lower()
            if sub_r == "enter" and len(args) >= 2:
                return "fleet_ops_act", [{"action": "enter_race", "circuit_id": args[1]}], None
            if sub_r == "abandon":
                return "fleet_ops_act", [{"action": "abandon_race"}], None
            return "error", [], "usage: race | race enter <circuit_id> | race abandon"
        if cmd == "escort":
            if not args:
                return "read", [{"read_kind": "fleet_ops"}], None
            sub_e = args[0].lower()
            if sub_e == "accept" and len(args) >= 2:
                return "fleet_ops_act", [{"action": "accept_escort", "escort_id": args[1]}], None
            if sub_e == "cancel" and len(args) >= 2:
                return "fleet_ops_act", [{"action": "cancel_escort", "escort_id": args[1]}], None
            if sub_e == "post" and len(args) >= 2:
                rew = float(args[2]) if len(args) >= 3 else 300.0
                return "fleet_ops_act", [{"action": "post_escort", "dest_station_id": args[1], "reward_cr": rew}], None
            return "error", [], "usage: escort | escort accept|cancel <escort_id> | escort post <dest_station_id> [reward_cr]"
    if cmd in ("events", "worldevents") and not args:
        return "read", [{"read_kind": "events"}], None
    if cmd in ("events", "worldevents") and args:
        sub_ev = args[0].lower()
        if sub_ev in ("on", "enable"):
            return "events_config", [{"enabled": True}], None
        if sub_ev in ("off", "disable"):
            return "events_config", [{"enabled": False}], None
        if sub_ev in ("trigger", "now", "fire"):
            ev_kind = args[1].upper() if len(args) >= 2 else None
            return "events_config", [{"trigger_now": True, "kind": ev_kind}], None
        return "error", [], "usage: events [on|off|trigger [kind]]"
    if cmd in ("crises", "crisis") and not args:
        return "read", [{"read_kind": "crises"}], None
    if cmd in ("crises", "crisis") and args:
        sub_cr = args[0].lower()
        if sub_cr in ("trigger", "start", "now"):
            alias_map = {
                "shortage": "STATION_SHORTAGE_CRISIS",
                "blockade": "PIRATE_BLOCKADE",
                "pirate": "PIRATE_BLOCKADE",
                "rush": "BELT_MINERAL_RUSH",
                "mining": "BELT_MINERAL_RUSH",
                "rescue": "SOL_RESCUE_EXPEDITION",
            }
            raw_k = args[1].lower() if len(args) >= 2 else ""
            cr_kind = alias_map.get(raw_k, raw_k.upper() if raw_k else None)
            return "crisis_trigger", [{"kind": cr_kind}], None
        return "error", [], "usage: crises | crisis trigger [shortage|blockade|rush|rescue]"
    if cmd in ("story", "arcs", "arc"):
        if not args:
            return "read", [{"read_kind": "story"}], None
        sub_s = args[0].lower()
        if sub_s == "start" and len(args) >= 2:
            return "story_act", [{"action": "start", "arc_id": args[1]}], None
        if sub_s == "choose" and len(args) >= 3:
            return "story_act", [{"action": "choose", "arc_id": args[1], "choice_id": args[2]}], None
        if sub_s == "claim" and len(args) >= 2:
            return "story_act", [{"action": "claim", "arc_id": args[1], "choice_id": args[2] if len(args) >= 3 else None}], None
        return "error", [], "usage: story | story start <arc_id> | story choose <arc_id> <choice_id> | story claim <arc_id>"
    if cmd in ("arbitrage", "arb", "markets", "solmarkets"):
        q_filt = args[0].strip() if args else ""
        return "read", [{"read_kind": "arbitrage", "filter": q_filt}], None
    if cmd in ("rendezvous", "approach", "rv", "flyto"):
        if not args:
            return "error", [], "usage: rendezvous <target_id|race_gate:...|tender:...|escort:...|survey:...> [skip]"
        do_adv = len(args) >= 2 and args[1].lower() in ("skip", "now", "fast", "advance")
        return "rendezvous", [{"target_id": args[0], "advance": do_adv}], None
    if cmd == "charter" and not args:
        return "read", [{"read_kind": "charter"}], None
    if cmd == "charter":
        if args[0].lower() in ("mine", "mining", "belt", "belt_mining"):
            if len(args) < 2:
                return "error", [], "usage: charter mine <deposit_id> [home_station] [runs]"
            dep_c = args[1]
            st_c = None
            runs_c = 5
            if len(args) >= 3:
                try:
                    runs_c = int(args[2])
                except ValueError:
                    st_c = args[2]
                    if len(args) >= 4:
                        try:
                            runs_c = int(args[3])
                        except ValueError:
                            return "error", [], "usage: charter mine <deposit_id> [home_station] [runs]"
            return "charter_manage", [{"action": "start", "mode": "BELT_MINING", "deposit_id": dep_c, "source_station_id": st_c, "max_runs": runs_c}], None
        if len(args) < 2:
            return "error", [], "usage: charter <dest_station> <commodity_id> [shuttle|trade] [runs] | charter mine <deposit_id> [station] [runs]"
        mode_raw = args[2].lower() if len(args) >= 3 else "shuttle"
        mode_c = "SPOT_TRADE" if mode_raw in ("trade", "spot", "spot_trade") else "HANGAR_SHUTTLE"
        runs_c = 5
        if len(args) >= 4:
            try:
                runs_c = int(args[3])
            except ValueError:
                return "error", [], "usage: charter <dest_station> <commodity_id> [shuttle|trade] [runs]"
        return "charter_manage", [{"action": "start", "dest_station_id": args[0], "commodity_id": args[1], "mode": mode_c, "max_runs": runs_c}], None
    if cmd in ("stopcharter", "cancelcharter"):
        return "charter_manage", [{"action": "cancel"}], None
    if cmd == "pausecharter":
        return "charter_manage", [{"action": "pause"}], None
    if cmd == "resumecharter":
        return "charter_manage", [{"action": "resume"}], None
    if cmd == "pay":
        if len(args) < 2:
            return "error", [], "usage: pay <account_id> <credits> [memo]"
        try:
            amt_cr = float(args[1])
        except ValueError:
            return "error", [], "usage: pay <account_id> <credits> [memo]"
        memo_p = " ".join(args[2:]) if len(args) >= 3 else ""
        return "wallet_pay", [{"to_account_id": args[0], "amount_cr": amt_cr, "memo": memo_p}], None
    if cmd in ("stash", "unstash", "pump"):
        if not args:
            return "error", [], f"usage: {cmd} <commodity_id> [kg]"
        act_m = "deposit" if cmd == "stash" else ("withdraw" if cmd == "unstash" else "pump")
        amt_v: float | None = None
        if len(args) >= 2:
            try:
                amt_v = float(args[1])
            except ValueError:
                return "error", [], f"usage: {cmd} <commodity_id> [kg]"
        return "hangar_transfer", [{"action": act_m, "commodity_id": args[0], "amount_kg": amt_v}], None
    if cmd in ("refine", "smelt", "fab"):
        if not args:
            return "error", [], "usage: refine <recipe_id> [batches]"
        b_n = 1
        if len(args) >= 2:
            try:
                b_n = int(args[1])
            except ValueError:
                return "error", [], "usage: refine <recipe_id> [batches]"
        return "refinery_start", [{"recipe_id": args[0].lower(), "batches": b_n}], None
    if cmd in ("cancelrefine", "abortrefine"):
        if not args:
            return "error", [], "usage: cancelrefine <job_id>"
        return "refinery_cancel", [{"job_id": args[0]}], None
    if cmd in ("prospect", "survey"):
        pc: dict[str, Any] = {"type": "prospect_deposit"}
        if args:
            pc["deposit_id"] = args[0]
        return "exec", [pc], None
    if cmd in ("mine", "extract", "laser"):
        ec: dict[str, Any] = {"type": "extract_deposit"}
        if args:
            try:
                ec["amount_kg"] = float(args[0])
            except ValueError:
                ec["deposit_id"] = args[0]
                if len(args) >= 2:
                    try:
                        ec["amount_kg"] = float(args[1])
                    except ValueError:
                        return "error", [], "usage: mine [deposit_id] [kg]"
        return "exec", [ec], None
    if cmd == "handoff":
        if not args:
            return "error", [], "usage: handoff <helm|engineering|ops|command> [target_account|any]"
        hc: dict[str, Any] = {"type": "handoff_offer", "seat": args[0].lower()}
        if len(args) >= 2 and args[1].lower() not in ("any", "open", "*"):
            hc["target_account"] = args[1]
        return "exec", [hc], None
    if cmd == "accept":
        if not args:
            return "error", [], "usage: accept <helm|engineering|ops|command>"
        return "exec", [{"type": "handoff_accept", "seat": args[0].lower()}], None
    if cmd in ("cancelhandoff", "unhandoff"):
        if not args:
            return "error", [], "usage: cancelhandoff <helm|engineering|ops|command>"
        return "exec", [{"type": "handoff_cancel", "seat": args[0].lower()}], None
    if cmd == "ready":
        val = True if (not args or args[0].lower() in ("on", "true", "1", "yes", "ready")) else False
        return "exec", [{"type": "lobby_ready", "ready": val}], None
    if cmd == "reply":
        if not args:
            return "error", [], "usage: reply <choice_id_or_number> [hail_id]"
        rc: dict[str, Any] = {"type": "hail_reply", "choice": args[0]}
        if len(args) >= 2:
            rc["hail_id"] = args[1]
        return "exec", [rc], None
    if cmd == "decode":
        if not args:
            return "error", [], "usage: decode <box_id>"
        return "exec", [{"type": "decode_black_box", "box_id": args[0]}], None
    if cmd == "refit":
        if not args:
            return "error", [], "usage: refit <loadout_id>"
        return "drydock_refit", [{"loadout_id": args[0].lower()}], None
    if cmd in ("buyship", "buyhull", "shipyard"):
        if not args:
            return "error", [], "usage: buyship <hull_id> [drive_profile]"
        return "drydock_purchase", [{"hull_id": args[0].lower(), "drive_profile": args[1] if len(args) >= 2 else None}], None
    if cmd == "say":
        body = text[3:].strip()
        if not body:
            return "error", [], "usage: say <message>"
        return "chat", [{"type": "chat", "text": body}], None
    if cmd == "plan":
        phrase = text[4:].strip()
        if not phrase:
            return "error", [], "usage: plan <natural phrase>"
        return "plan_preview", _translate_phrase_actions(phrase), None

    # Direct PU ShipOS verbs
    if cmd in ("claim", "release"):
        seat = args[0].lower() if args else "helm"
        return "exec", [{"type": cmd, "seat": seat}], None
    if cmd in ("arm", "cut", "undock", "dock"):
        return "exec", [{"type": cmd}], None
    if cmd == "abort":
        return "exec", [{"type": "abort_assist"}], None
    if cmd == "hold":
        return "exec", [{"type": "assist", "mode": "HOLD_ATTITUDE"}], None
    if cmd in ("killvel", "brake", "stop"):
        return "exec", [{"type": "assist", "mode": "KILL_VELOCITY"}], None
    if cmd in ("retro", "flip"):
        return "exec", [{"type": "assist", "mode": "FLIP_RETROGRADE"}], None
    if cmd in ("flipburn", "hardflip"):
        cd = 0.0
        if args:
            if args[0].lower() in ("mark", "now"):
                cd = 0.0
            else:
                try:
                    cd = float(args[0])
                except ValueError:
                    return "error", [], "usage: flipburn [seconds|mark]"
                if not math.isfinite(cd) or cd < 0.0 or cd > 30.0:
                    return "error", [], "invalid_countdown: must be 0..30s"
        cdict: dict[str, Any] = {"type": "assist", "mode": "HARD_FLIP_BURN"}
        if cd > 0.0:
            cdict["countdown_s"] = cd
        return "exec", [cdict], None
    if cmd == "align":
        cdict = {"type": "assist", "mode": "ALIGN_TARGET"}
        if args:
            cdict["target_id"] = args[0]
        return "exec", [cdict], None
    if cmd in ("dockalign", "approach"):
        cdict = {"type": "assist", "mode": "DOCK_ALIGN"}
        if args:
            cdict["target_id"] = args[0]
        return "exec", [cdict], None
    if cmd in ("target", "lock", "select"):
        if not args:
            return "error", [], "usage: target <ship_or_station_or_wreck_id>"
        return "exec", [{"type": "select_target", "target_id": args[0]}], None
    if cmd in ("tether", "grapple", "untether", "winch", "deliver"):
        if cmd == "grapple":
            tp: dict[str, Any] = {}
            if args:
                tp["target_id"] = args[0]
            return "exec", [{"type": "tether", "action": "attach", "params": tp}], None
        if cmd == "untether":
            return "exec", [{"type": "tether", "action": "detach", "params": {}}], None
        if cmd == "winch":
            if not args:
                return "error", [], "usage: winch <reel|payout|hold>"
            return "exec", [{"type": "tether", "action": "spool", "params": {"mode": args[0].upper()}}], None
        if cmd == "deliver":
            dp: dict[str, Any] = {}
            if args:
                dp["station_id"] = args[0]
            return "exec", [{"type": "tether", "action": "deliver", "params": dp}], None
        sub_t = args[0].lower()
        rest_t = args[1:]
        if sub_t == "attach":
            tp = {"target_id": rest_t[0]} if rest_t else {}
            return "exec", [{"type": "tether", "action": "attach", "params": tp}], None
        if sub_t == "detach":
            return "exec", [{"type": "tether", "action": "detach", "params": {}}], None
        if sub_t in ("reel", "in", "payout", "out", "hold", "stop"):
            return "exec", [{"type": "tether", "action": "spool", "params": {"mode": sub_t.upper()}}], None
        if sub_t == "spool":
            if not rest_t:
                return "error", [], "usage: tether spool <reel|payout|hold>"
            return "exec", [{"type": "tether", "action": "spool", "params": {"mode": rest_t[0].upper()}}], None
        if sub_t == "deliver":
            dp = {"station_id": rest_t[0]} if rest_t else {}
            return "exec", [{"type": "tether", "action": "deliver", "params": dp}], None
        return "error", [], "usage: tether <attach [tgt]|detach|reel|payout|hold|deliver [station]>"

    # Engineering & 6-Deck DC
    if cmd == "breaker":
        if len(args) >= 2 and args[0].lower() == "hud" and args[1].lower() in ("reset", "on", "restore", "trip", "off"):
            st = "reset" if args[1].lower() in ("reset", "on", "restore") else "trip"
            return "exec", [{"type": "engineering", "action": "breaker", "params": {"target": "hud", "state": st}}], None
        return "error", [], "usage: breaker hud <reset|trip>"
    if cmd in ("patch", "fieldpatch"):
        if not args:
            return "error", [], f"usage: patch <{'|'.join(SUBSYSTEM_KEYS)}>"
        return "exec", [{"type": "engineering", "action": "field_patch", "params": {"target": args[0].lower()}}], None
    if cmd in ("rad", "radiator", "radiators"):
        if not args or args[0].lower() not in ("ext", "extend", "open", "on", "ret", "retract", "close", "off", "stealth"):
            return "error", [], "usage: rad <ext|ret>"
        dep = args[0].lower() in ("ext", "extend", "open", "on")
        return "exec", [{"type": "engineering", "action": "radiator_deploy", "params": {"deployed": dep}}], None
    if cmd in ("seal", "open"):
        if not args:
            return "error", [], f"usage: {cmd} <deck|all>"
        return "exec", [{"type": "engineering", "action": "hatch_seal", "params": {"target": args[0].lower(), "sealed": cmd == "seal"}}], None
    if cmd in ("vent", "press", "pressurize"):
        tgt = args[0].lower() if args else "all"
        return "exec", [{"type": "engineering", "action": "vent_comp", "params": {"target": tgt, "vent": cmd == "vent"}}], None
    if cmd == "dc":
        tgt = args[0].lower() if args else "recall"
        return "exec", [{"type": "engineering", "action": "dc_send", "params": {"target": tgt}}], None
    if cmd == "juice":
        return "exec", [{"type": "engineering", "action": "inject_juice", "params": {}}], None
    if cmd in ("resupply", "transfer", "umbilical"):
        if len(args) < 2:
            return "error", [], "usage: resupply <target_ship> <fuel|rcs|o2|battery|rail|torp|cm|pdc> [amount]"
        rcmd: dict[str, Any] = {"type": "resupply_ship", "target_ship_id": args[0], "resource": args[1].lower()}
        if len(args) >= 3:
            try:
                amt = float(args[2])
            except ValueError:
                return "error", [], "usage: resupply <target_ship> <resource> [numeric_amount]"
            if not math.isfinite(amt) or amt <= 0.0:
                return "error", [], "invalid_amount: must be positive"
            rcmd["amount"] = amt
        return "exec", [rcmd], None

    # Ops, Combat, EW & Salvage
    if cmd == "ping":
        return "exec", [{"type": "ops", "action": "sensor_ping", "params": {}}], None
    if cmd in ("probe", "launchprobe"):
        pp: dict[str, Any] = {}
        if args:
            pp["target_id"] = args[0]
        return "exec", [{"type": "ops", "action": "launch_probe", "params": pp}], None
    if cmd in ("pulseprobe", "probepulse"):
        pp = {}
        if args:
            pp["probe_id"] = args[0]
        return "exec", [{"type": "ops", "action": "pulse_probe", "params": pp}], None
    if cmd in ("fire", "rail", "railgun"):
        p: dict[str, Any] = {}
        if args:
            p["target_id"] = args[0]
        return "exec", [{"type": "ops", "action": "fire_forward", "params": p}], None
    if cmd in ("torp", "torpedo", "salvo", "missile", "rocket"):
        p = {"ordnance_kind": "torpedo" if cmd in ("torp", "torpedo") else ("auto" if cmd == "salvo" else cmd)}
        if args and not args[0].isdigit():
            p["target_id"] = args[0]
        return "exec", [{"type": "ops", "action": "launch_ordnance", "params": p}], None
    if cmd in ("chaff", "cm", "flare"):
        return "exec", [{"type": "ops", "action": "launch_countermeasure", "params": {}}], None
    if cmd == "pdc":
        if not args:
            return "error", [], "usage: pdc <hold|intercept|strafe|both>"
        return "exec", [{"type": "ops", "action": "set_pdc_mode", "params": {"mode": args[0].upper()}}], None
    if cmd in ("targetsub", "subsys"):
        sub = args[0].lower() if args else "auto"
        return "exec", [{"type": "ops", "action": "target_subsystem", "params": {"subsystem": sub}}], None
    if cmd in ("jam", "jammer"):
        if not args or args[0].lower() not in ("on", "off", "1", "0", "true", "false"):
            return "error", [], "usage: jam <on|off>"
        en = args[0].lower() in ("on", "1", "true")
        return "exec", [{"type": "ops", "action": "set_jammer", "params": {"enabled": en}}], None
    if cmd == "salvage":
        cdict = {"type": "salvage_wreck"}
        if args:
            cdict["wreck_id"] = args[0]
        return "exec", [cdict], None

    # Command Seat & Drop-In AI Watch-Officers (PU-25)
    if cmd in ("condition", "cond", "alert", "battlestations"):
        if not args or args[0].lower() not in ("green", "yellow", "red"):
            return "error", [], "usage: condition <green|yellow|red>"
        return "exec", [{"type": "command", "action": "battle_stations", "params": {"condition": args[0].upper()}}], None
    if cmd in ("careerprofile", "profile", "difficulty"):
        if not args:
            return "career_profile_info", [], None
        return "career_profile_set", [{"profile": args[0].strip().upper()}], None
    if cmd in ("dcprio", "dcpriority"):
        dk = args[0].lower() if args else "auto"
        return "exec", [{"type": "command", "action": "dc_priority", "params": {"deck": None if dk in ("auto", "none") else dk}}], None
    if cmd == "iff":
        if not args or args[0].lower() not in ("dark", "merchant", "coalition", "custom"):
            return "error", [], "usage: iff <dark|merchant|coalition|custom>"
        return "exec", [{"type": "command", "action": "set_iff", "params": {"mode": args[0].upper()}}], None
    if cmd in ("watch", "wo", "watchofficer"):
        if len(args) < 2:
            return "error", [], "usage: watch <eng|ops> <on|off> [conservative|aggressive|stealth]"
        raw_s = args[0].lower()
        seat_w = "engineering" if raw_s in ("eng", "engineering") else ("ops" if raw_s == "ops" else "")
        if not seat_w or args[1].lower() not in ("on", "off", "1", "0", "true", "false"):
            return "error", [], "usage: watch <eng|ops> <on|off> [conservative|aggressive|stealth]"
        en_w = args[1].lower() in ("on", "1", "true")
        wcmd: dict[str, Any] = {"type": "watch_officer", "seat": seat_w, "enabled": en_w}
        if len(args) >= 3:
            wcmd["doctrine"] = args[2].upper()
        return "exec", [wcmd], None

    # Shared CIC Tactical Pins & Squadron C2 Orders (PU-28)
    if cmd in ("clearpins", "pinsclear"):
        return "exec", [{"type": "cic_pin", "action": "clear"}], None
    if cmd in ("unpin", "rmpin"):
        if not args:
            return "error", [], "usage: unpin <pin_id>"
        return "exec", [{"type": "cic_pin", "action": "remove", "pin_id": args[0]}], None
    if cmd == "pin":
        if not args:
            return "error", [], "usage: pin <label> [waypoint|threat|brake|rendezvous] [target_id | x y z]"
        lbl = args[0]
        rest = args[1:]
        pkind = "WAYPOINT"
        if rest and rest[0].upper() in ("WAYPOINT", "THREAT", "BRAKE", "RENDEZVOUS"):
            pkind = rest[0].upper()
            rest = rest[1:]
        pcmd: dict[str, Any] = {"type": "cic_pin", "action": "add", "kind": pkind, "label": lbl}
        if len(rest) == 3:
            try:
                pcmd["position_m"] = [float(rest[0]), float(rest[1]), float(rest[2])]
            except ValueError:
                return "error", [], "usage: pin <label> [kind] <x> <y> <z>"
        elif len(rest) == 1:
            pcmd["target_id"] = rest[0]
        elif not rest:
            # Default: drop pin at own current local origin [0, 0, 0] (or if label looks like target, caller passes target)
            pcmd["position_m"] = [0.0, 0.0, 0.0]
        else:
            return "error", [], "usage: pin <label> [kind] [target_id | x y z]"
        return "exec", [pcmd], None
    if cmd == "c2":
        if len(args) < 2:
            return "error", [], "usage: c2 <ally_ship> <waypoint|flank|hold|target|tot> [target_id | x y z] [tot_s]"
        ally = args[0]
        kmap = {
            "waypoint": "WAYPOINT", "wpt": "WAYPOINT",
            "flank": "FLANK_ARC", "flank_arc": "FLANK_ARC", "flnk": "FLANK_ARC",
            "hold": "HOLD_ELLIPSE", "hold_ellipse": "HOLD_ELLIPSE",
            "target": "TARGET_PRIORITY", "tgt": "TARGET_PRIORITY", "target_priority": "TARGET_PRIORITY",
            "tot": "TOT_SALVO", "tot_salvo": "TOT_SALVO",
        }
        ckind = kmap.get(args[1].lower())
        if not ckind:
            return "error", [], "usage: c2 <ally_ship> <waypoint|flank|hold|target|tot> [target_id | x y z]"
        rest = args[2:]
        ccmd: dict[str, Any] = {"type": "c2_order", "target_ship": ally, "kind": ckind}
        if ckind in ("WAYPOINT", "FLANK_ARC", "HOLD_ELLIPSE"):
            if len(rest) >= 3:
                try:
                    ccmd["position_m"] = [float(rest[0]), float(rest[1]), float(rest[2])]
                except ValueError:
                    return "error", [], "usage: c2 <ally> <waypoint|flank|hold> <x> <y> <z>"
            elif len(rest) == 1:
                ccmd["target_id"] = rest[0]
            else:
                ccmd["position_m"] = [1000.0, 0.0, 0.0]
        else:
            if rest:
                ccmd["target_id"] = rest[0]
            if ckind == "TOT_SALVO" and len(rest) >= 2:
                try:
                    ccmd["tot_s"] = float(rest[1])
                except ValueError:
                    return "error", [], "usage: c2 <ally> tot <target_id> [tot_s]"
        return "exec", [ccmd], None
    if cmd in ("c2ack", "c2respond"):
        if len(args) < 2:
            return "error", [], "usage: c2ack <order_id> <accept|override>"
        return "exec", [{"type": "c2_response", "order_id": args[0], "decision": args[1].upper()}], None
    if cmd == "c2accept":
        if not args:
            return "error", [], "usage: c2accept <order_id>"
        return "exec", [{"type": "c2_response", "order_id": args[0], "decision": "ACCEPT"}], None
    if cmd in ("c2reject", "c2override"):
        if not args:
            return "error", [], "usage: c2override <order_id>"
        return "exec", [{"type": "c2_response", "order_id": args[0], "decision": "OVERRIDE"}], None
    if cmd == "c2cancel":
        if not args:
            return "error", [], "usage: c2cancel <order_id>"
        return "exec", [{"type": "c2_cancel", "order_id": args[0]}], None

    # Fallback: reuse deterministic standalone ShipOS parser & natural phrase translator!
    phrase_cmds = _translate_phrase_actions(text)
    if phrase_cmds:
        return "exec", phrase_cmds, None
    parsed = parse_line(text)
    if isinstance(parsed, dict) and parsed.get("type") in ("cut", "assist", "abort_assist", "engineering", "ops"):
        mapped = _map_standalone_action(parsed)
        if mapped is not None:
            return "exec", [mapped], None
    return "error", [], f"unknown_shipos_command:{cmd} (type `help`)"


def _map_standalone_action(act: dict[str, Any]) -> dict[str, Any] | None:
    t = str(act.get("type", "")).lower()
    if t in ("cut", "abort_assist", "undock", "dock", "arm", "claim", "release"):
        return dict(act)
    if t == "assist":
        mode = str(act.get("mode", "")).upper()
        if mode in ("HOLD_ATTITUDE", "KILL_VELOCITY", "FLIP_RETROGRADE", "HARD_FLIP_BURN", "ALIGN_TARGET", "DOCK_ALIGN"):
            out = {"type": "assist", "mode": mode}
            if act.get("target_id"):
                out["target_id"] = str(act["target_id"])
            if act.get("countdown_s"):
                out["countdown_s"] = float(act["countdown_s"])
            return out
        return None
    if t == "engineering":
        a_name = str(act.get("action", "")).lower()
        if a_name in ("radiator_deploy", "field_patch", "vent_comp", "hatch_seal", "dc_send", "inject_juice", "breaker"):
            return {"type": "engineering", "action": a_name, "params": dict(act.get("params") or {})}
        return None
    if t == "ops":
        a_name = str(act.get("action", "")).lower()
        if a_name in ("target_subsystem", "set_jammer", "sensor_ping", "fire_forward", "launch_torpedo", "launch_ordnance", "launch_countermeasure", "set_pdc_mode"):
            return {"type": "ops", "action": a_name, "params": dict(act.get("params") or {})}
        return None
    return None


def _translate_phrase_actions(phrase: str) -> list[dict[str, Any]]:
    low = phrase.strip().lower()
    if "restore hud" in low or "reset hud" in low or "hud breaker" in low:
        return [{"type": "engineering", "action": "breaker", "params": {"target": "hud", "state": "reset"}}]
    parsed_list = parse_phrase(phrase)
    out: list[dict[str, Any]] = []
    if isinstance(parsed_list, list):
        for item in parsed_list:
            if isinstance(item, dict):
                mapped = _map_standalone_action(item)
                if mapped is not None:
                    out.append(mapped)
    return out


def execute_pu_shipos_line(
    world: Any,
    *,
    ship_id: str,
    principal_id: str,
    session: str,
    line: str,
    command_id: str | None = None,
) -> dict[str, Any]:
    """Execute one PU ShipOS line enforcing identical A21 FoW, seat ownership, and RBAC rules."""
    if not world.auth.can_view_ship(principal_id, ship_id):
        return {"ok": False, "http_status": 404, "reason": "not_visible", "lines": ["ERR: ship not visible."]}

    mode, cmds, err = _translate_to_pu_commands(line)
    if mode == "error":
        return {"ok": False, "http_status": 400, "reason": err or "invalid_command", "lines": [f"ERR: {err}"]}

    if mode == "read":
        rk = cmds[0]["read_kind"]
        if rk == "help":
            return {"ok": True, "http_status": 200, "mode": "read", "lines": list(PU_SHIPOS_HELP_LINES)}
        if rk == "status":
            return {"ok": True, "http_status": 200, "mode": "read", "lines": _format_pu_status(ship_id=ship_id, account_id=principal_id, world=world)}
        if rk == "alerts":
            return {"ok": True, "http_status": 200, "mode": "read",
                    "lines": _format_pu_alerts(ship_id=ship_id, account_id=principal_id, world=world)}
        if rk == "targets":
            return {"ok": True, "http_status": 200, "mode": "read", "lines": _format_pu_targets(ship_id=ship_id, account_id=principal_id, world=world)}
        if rk == "pins":
            return {"ok": True, "http_status": 200, "mode": "read", "lines": _format_pu_pins(ship_id=ship_id, account_id=principal_id, world=world)}
        if rk == "industry":
            return {"ok": True, "http_status": 200, "mode": "read", "lines": _format_pu_industry(ship_id=ship_id, world=world, station_id=str(cmds[0].get("station_id", "")))}
        if rk == "projects":
            return {"ok": True, "http_status": 200, "mode": "read", "lines": _format_pu_projects(ship_id=ship_id, world=world, station_id=str(cmds[0].get("station_id", "")))}
        if rk == "crewops":
            return {"ok": True, "http_status": 200, "mode": "read", "lines": _format_pu_crew_ops(ship_id=ship_id, world=world)}
        if rk == "company":
            return {"ok": True, "http_status": 200, "mode": "read", "lines": _format_pu_company(account_id=principal_id, world=world)}
        if rk == "passengers":
            return {"ok": True, "http_status": 200, "mode": "read", "lines": _format_pu_passengers(ship_id=ship_id, world=world)}
        if rk == "fleet_ops":
            return {"ok": True, "http_status": 200, "mode": "read", "lines": _format_pu_fleet_ops(ship_id=ship_id, world=world, account_id=principal_id)}
        if rk == "c2":
            return {"ok": True, "http_status": 200, "mode": "read", "lines": _format_pu_c2(ship_id=ship_id, account_id=principal_id, world=world)}
        if rk == "tether":
            return {"ok": True, "http_status": 200, "mode": "read", "lines": _format_pu_tether(ship_id=ship_id, account_id=principal_id, world=world)}
        if rk == "standing":
            return {"ok": True, "http_status": 200, "mode": "read", "lines": _format_pu_standing(account_id=principal_id, world=world)}
        if rk == "drydock":
            return {"ok": True, "http_status": 200, "mode": "read", "lines": _format_pu_drydock(ship_id=ship_id, account_id=principal_id, world=world)}
        if rk == "comms":
            return {"ok": True, "http_status": 200, "mode": "read", "lines": _format_pu_comms(ship_id=ship_id, account_id=principal_id, world=world)}
        if rk == "blackbox":
            return {"ok": True, "http_status": 200, "mode": "read", "lines": _format_pu_blackbox(ship_id=ship_id, account_id=principal_id, world=world)}
        if rk == "crew":
            return {"ok": True, "http_status": 200, "mode": "read", "lines": _format_pu_crew(account_id=principal_id, world=world)}
        if rk == "belt":
            return {"ok": True, "http_status": 200, "mode": "read", "lines": _format_pu_belt(ship_id=ship_id, account_id=principal_id, world=world)}
        if rk == "hangar":
            return {"ok": True, "http_status": 200, "mode": "read", "lines": _format_pu_hangar(ship_id=ship_id, account_id=principal_id, world=world)}
        if rk == "career":
            return {"ok": True, "http_status": 200, "mode": "read", "lines": _format_pu_career(account_id=principal_id, world=world)}
        if rk == "charter":
            return {"ok": True, "http_status": 200, "mode": "read", "lines": _format_pu_charter(ship_id=ship_id, world=world)}
        if rk == "events":
            ev_st = world.get_ambient_events()
            st_lbl = "ACTIVE" if ev_st.get("enabled") else "PAUSED"
            eta_txt = f"next in {ev_st['next_event_eta_s']:.0f}s" if ev_st.get("next_event_eta_s") is not None else "paused"
            out_l = [f"AMBIENT EVENT DIRECTOR [{st_lbl}] · cadence {ev_st.get('cadence_s', 900):.0f}s · {eta_txt} · total {ev_st.get('total_triggered', 0)}"]
            for e in (ev_st.get("events") or [])[:5]:
                out_l.append(f"  [{e.get('kind')}] {e.get('title')} — {e.get('summary')}")
            if not ev_st.get("events"):
                out_l.append("  No ambient sector events triggered yet.")
            return {"ok": True, "http_status": 200, "mode": "read", "lines": out_l}
        if rk == "crises":
            cr_st = world.get_sector_crises()
            act_l = cr_st.get("active_crises") or []
            out_l = [f"SOL SECTOR CRISES · ACTIVE {len(act_l)} · RESOLVED/HIST {len(cr_st.get('history') or [])}"]
            for cr in act_l:
                out_l.append(
                    f"  [{cr.get('kind')}] {cr.get('title')} · {cr.get('progress_pct', 0):.0f}% "
                    f"({cr.get('progress_kg', 0):.0f}/{cr.get('goal_kg', 0):.0f}) · {cr.get('reward_cr', 0):.0f} Cr"
                )
            if not act_l:
                out_l.append("  No active Sol sector crises (use 'crisis trigger [shortage|blockade|rush|rescue]').")
            return {"ok": True, "http_status": 200, "mode": "read", "lines": out_l}
        if rk == "port_news":
            from .sol_hubs import build_hub_bulletin
            node = world.scheduler.nodes.get(ship_id)
            req_st = str(cmds[0].get("station_id") or "").strip()
            if not req_st and node is not None:
                req_st = str(node.docked_station_id or "")
            if not req_st:
                ap = world.autonomy.active_plan_for_ship(ship_id)
                if ap is not None:
                    req_st = str(ap.candidate.dest_station_id or "")
            if not req_st:
                req_st = next(iter(sorted(world.catalogue.stations.keys())), "")
            hub = build_hub_bulletin(world.trade, req_st, world=world)
            if not hub.get("ok"):
                return {"ok": False, "http_status": 404, "reason": "unknown_station", "lines": [f"ERR: unknown station {req_st}"]}
            tr = hub["traffic"]
            out_l = [
                f"PORT BULLETIN · {hub['station_name']} ({hub['hub_name']}) · Traffic {tr['traffic_level']} ({tr['docked_count']} docked, {tr['inbound_count']} inbound)",
                f"  {hub['character_greeting']}",
            ]
            for ni in hub["news_items"][:4]:
                out_l.append(f"  [{ni['kind']}] {ni['headline']} — {ni['detail']}")
            return {"ok": True, "http_status": 200, "mode": "read", "lines": out_l}
        if rk == "watch_brief":
            pv = world.get_ship_passengers(ship_id)
            wb = pv.get("watch_brief") if isinstance(pv, dict) else None
            wc = pv.get("watch_candidate") if isinstance(pv, dict) else None
            if not wb:
                if wc:
                    return {
                        "ok": True,
                        "http_status": 200,
                        "mode": "read",
                        "lines": [
                            f"WATCH OFFICER BRIEF: Ready to open for {wc.get('title')} ({wc.get('manifest_id')}).",
                            "  Run `watchbrief open` (Captain only) to track crew, port conditions, and service preparation.",
                        ],
                    }
                return {
                    "ok": True,
                    "http_status": 200,
                    "mode": "read",
                    "lines": ["WATCH OFFICER BRIEF: No active voyage brief. Board a worker rotation or load paid freight first."],
                }
            rb = wb.get("return_brief") or {}
            gn = wb.get("grouped_notices") or {}
            da = wb.get("destination_advice") or {}
            q_lbl = "QUIET" if wb.get("quiet_mode") else "NORMAL"
            out_l = [
                f"WATCH OFFICER BRIEF · {wb.get('title')} [{str(wb.get('status', 'active')).upper()} · {q_lbl}]",
                f"  POSITION: {rb.get('current_position', '--')}",
                f"  LEG:      {rb.get('completed_leg', '--')}",
                f"  NEXT:     {rb.get('next_action', wb.get('next_step', '--'))} — {rb.get('next_action_reason', '')}",
                f"  PORT:     {da.get('port_condition_summary', '--')}",
            ]
            for n in (gn.get("actionable") or []):
                out_l.append(f"  [ACTION]  {n.get('title')}: {n.get('detail')}")
            for n in (gn.get("advisory") or []):
                out_l.append(f"  [ADVICE]  {n.get('title')}: {n.get('detail')}")
            if not wb.get("quiet_mode"):
                for n in (gn.get("chatter") or []):
                    out_l.append(f"  [NOTE]    {n.get('title')}: {n.get('detail')}")
            for bk in (wb.get("bookings") or []):
                out_l.append(f"  [BOOKING] {bk.get('booking_id')} · {bk.get('label')} [{bk.get('status')}] ~{bk.get('estimated_cost_cr', 0):,.2f} Cr")
            for exp_txt in (rb.get("expired_choices") or []):
                out_l.append(f"  [EXPIRED] {exp_txt}")
            return {"ok": True, "http_status": 200, "mode": "read", "lines": out_l}
        if rk == "story":
            sa = world.get_story_arcs(ship_id, account_id=principal_id)
            out_l = ["FACTION STORY ARCS:"]
            for arc in sa.get("arcs") or []:
                ch = arc.get("current_chapter") or {}
                ch_txt = f" | Ch {arc['chapter_index']+1}/{arc['total_chapters']}: {ch.get('title')} ({'READY' if ch.get('objective_met') else ch.get('objective_status')})" if ch else ""
                out_l.append(f"  [{arc['status']}] {arc['arc_id']} — {arc['title']} ({arc['faction_name']}){ch_txt}")
            return {"ok": True, "http_status": 200, "mode": "read", "lines": out_l}
        if rk == "arbitrage":
            filt = str(cmds[0].get("filter") or "").strip()
            comm_f = filt if filt in world.trade.commodity_specs else None
            body_f = filt.lower() if (filt and comm_f is None) else None
            mi = world.get_sol_market_intelligence(body_id=body_f, commodity_id=comm_f, max_routes=8)
            routes = mi.get("arbitrage_routes") or []
            out_l = [f"SOL ARBITRAGE BOARD ({mi.get('stations_scanned', 0)} stations scanned, {len(mi.get('shortages') or [])} shortages)"]
            for r in routes[:6]:
                c_tag = " [CRISIS]" if r.get("crisis_boost") else ""
                out_l.append(
                    f"  {r['commodity_id']}: {r['source_station_id']} ({r['buy_cr_per_unit']:.2f}) -> "
                    f"{r['dest_station_id']} ({r['sell_cr_per_unit']:.2f}) · +{r['est_100kg_profit_cr']:.0f} Cr/100kg{c_tag}"
                )
            if not routes:
                out_l.append("  No positive-margin routes matched current filter.")
            return {"ok": True, "http_status": 200, "mode": "read", "lines": out_l}

    if mode == "crisis_trigger":
        roles_cr = world.auth.roles_for_ship(principal_id, ship_id)
        acct_m = world.auth.get_account(principal_id) or {}
        if not ("CAPTAIN" in roles_cr or str(acct_m.get("role", "")) == "ADMIN"):
            return {"ok": False, "http_status": 403, "error": "forbidden_role", "reason": "captain_or_admin_required", "lines": ["DENIED: requires CAPTAIN or ADMIN role."]}
        p = cmds[0]
        res = world.trigger_sector_crisis(kind=p.get("kind"), principal_id=principal_id)
        if not res.get("ok"):
            rsn = str(res.get("reason", "crisis_trigger_denied"))
            return {"ok": False, "http_status": int(res.get("http_status", 400)), "reason": rsn, "lines": [f"DENIED (crisis): {rsn}"]}
        cr = res.get("crisis") or {}
        return {
            "ok": True,
            "http_status": 200,
            "mode": "exec",
            "result": res,
            "lines": [f"CRISIS LAUNCHED [{cr.get('kind')}]: {cr.get('title')} ({cr.get('reward_cr', 0):.0f} Cr Treasury Escrow)"],
        }

    if mode == "company_act":
        if not world.auth.can_command_ship(principal_id, ship_id):
            return {"ok": False, "http_status": 403, "error": "forbidden_role", "reason": "observer_read_only", "lines": ["DENIED: observer is read-only."]}
        p = dict(cmds[0])
        act = str(p.get("action", ""))
        if act == "create":
            res = world.create_company(principal_id=principal_id, payload={"name": p.get("name"), "initial_capital_cr": p.get("initial_capital_cr", 0.0), "ship_ids": [ship_id], "command_id": command_id})
            co = res.get("company") or {}
            line = f"COMPANY FOUNDED [{co.get('company_id')}]: {co.get('name')}" if res.get("ok") else f"DENIED: {res.get('reason')}"
            return {"ok": bool(res.get("ok")), "http_status": 200 if res.get("ok") else int(res.get("http_status", 400)), "mode": "exec", "result": res, "lines": [line]}
        cos = world.list_companies(account_id=principal_id).get("companies") or []
        if not cos:
            return {"ok": False, "http_status": 400, "reason": "no_company", "lines": ["ERR: create a company first (`company create <name> [capital_cr]`)."]}
        co_id = cos[0]["company_id"]
        if act == "assign_ship":
            target_s = str(p.get("ship_id") or ship_id)
            res = world.company_action(co_id, principal_id=principal_id, payload={"action": "assign_ship", "ship_id": target_s, "command_id": command_id})
            line = f"ASSIGNED {target_s} TO {co_id}" if res.get("ok") else f"DENIED: {res.get('reason')}"
            return {"ok": bool(res.get("ok")), "http_status": 200 if res.get("ok") else int(res.get("http_status", 400)), "mode": "exec", "result": res, "lines": [line]}
        res = world.company_action(
            co_id,
            principal_id=principal_id,
            payload={
                "action": "create_route",
                "source_station_id": p["source_station_id"],
                "dest_station_id": p["dest_station_id"],
                "commodity_id": p["commodity_id"],
                "amount_kg": p.get("amount_kg", 150.0),
                "target_runs": p.get("target_runs", 4),
                "ship_ids": cos[0].get("ship_ids") or [ship_id],
                "command_id": command_id,
            },
        )
        rt_d = res.get("route") or {}
        line = f"COMPANY ROUTE LAUNCHED [{rt_d.get('route_id')}]: {rt_d.get('title')}" if res.get("ok") else f"DENIED: {res.get('reason')}"
        return {"ok": bool(res.get("ok")), "http_status": 200 if res.get("ok") else int(res.get("http_status", 400)), "mode": "exec", "result": res, "lines": [line]}

    if mode == "watch_act":
        p = dict(cmds[0])
        pv = world.get_ship_passengers(ship_id)
        if not p.get("manifest_id"):
            if p.get("action") == "watch_open":
                wc = pv.get("watch_candidate") if isinstance(pv, dict) else None
                p["manifest_id"] = str(wc.get("manifest_id", "")) if isinstance(wc, dict) else ""
            else:
                wb = pv.get("watch_brief") if isinstance(pv, dict) else None
                p["manifest_id"] = str(wb.get("manifest_id", "")) if isinstance(wb, dict) else ""
        if command_id:
            p["command_id"] = command_id
        res = world.ship_passenger_action(ship_id, principal_id=principal_id, payload=p)
        if not res.get("ok"):
            return {
                "ok": False,
                "http_status": int(res.get("http_status", 400)),
                "reason": str(res.get("reason", "watch_denied")),
                "lines": [f"DENIED ({p.get('action')}): {res.get('reason')}"],
            }
        wb_now = res.get("watch_brief")
        summary_line = (
            f"WATCH BRIEF {str(p.get('action')).upper()}: OK · Quiet={'ON' if wb_now.get('quiet_mode') else 'OFF'}"
            if isinstance(wb_now, dict)
            else f"WATCH BRIEF {str(p.get('action')).upper()}: OK"
        )
        return {"ok": True, "http_status": 200, "mode": "exec", "result": res, "lines": [summary_line]}

    if mode == "pax_act":
        if not (world.auth.can_trade_ship(principal_id, ship_id) or world.auth.can_command_ship(principal_id, ship_id)):
            return {"ok": False, "http_status": 403, "error": "forbidden_role", "reason": "observer_read_only", "lines": ["DENIED: observer is read-only."]}
        p = dict(cmds[0])
        if command_id:
            p["command_id"] = command_id
        res = world.ship_passenger_action(ship_id, principal_id=principal_id, payload=p)
        if not res.get("ok"):
            return {"ok": False, "http_status": int(res.get("http_status", 400)), "reason": str(res.get("reason", "pax_denied")), "lines": [f"DENIED ({p.get('action')}): {res.get('reason')}"]}
        m = res.get("manifest") or {}
        return {"ok": True, "http_status": 200, "mode": "exec", "result": res, "lines": [f"PASSENGERS {str(p.get('action')).upper()} [{m.get('manifest_id')}]: {m.get('status')} ({m.get('pax_count')} pax)"]}

    if mode == "fleet_ops_act":
        if not (world.auth.can_trade_ship(principal_id, ship_id) or world.auth.can_command_ship(principal_id, ship_id)):
            return {"ok": False, "http_status": 403, "error": "forbidden_role", "reason": "observer_read_only", "lines": ["DENIED: observer is read-only."]}
        p = dict(cmds[0])
        if command_id:
            p["command_id"] = command_id
        res = world.ship_fleet_ops_action(ship_id, principal_id=principal_id, payload=p)
        if not res.get("ok"):
            return {"ok": False, "http_status": int(res.get("http_status", 400)), "reason": str(res.get("reason", "fleet_ops_denied")), "lines": [f"DENIED ({p.get('action')}): {res.get('reason')}"]}
        return {"ok": True, "http_status": 200, "mode": "exec", "result": res, "lines": [f"FLEET OPS {str(p.get('action')).upper()}: OK"]}

    if mode == "crew_ops":
        if not world.auth.can_command_ship(principal_id, ship_id):
            return {"ok": False, "http_status": 403, "error": "forbidden_role", "reason": "observer_read_only", "lines": ["DENIED: observer is read-only."]}
        p = dict(cmds[0])
        if command_id:
            p["command_id"] = command_id
        res = world.ship_crew_ops_action(ship_id, principal_id=principal_id, payload=p)
        if not res.get("ok"):
            rsn = str(res.get("reason", "crew_ops_denied"))
            return {"ok": False, "http_status": int(res.get("http_status", 400)), "reason": rsn, "lines": [f"DENIED ({p.get('action')}): {rsn}"]}
        act = str(p.get("action", ""))
        if act == "set_practice":
            msg = f"ENGINEERING PRACTICE: {res.get('engineering_practice')}"
        elif act == "inspect":
            msg = "INSPECTION COMPLETE: " + " | ".join(res.get("findings") or ("Nominal",))
        elif act == "resupply_provisions":
            msg = f"PROVISIONS RESUPPLIED ({float(res.get('cost_cr', 0.0)):.0f} Cr)"
        elif act == "start_maintenance":
            wo = res.get("work_order") or {}
            msg = f"MAINTENANCE STARTED [{wo.get('order_id')}]: {wo.get('subsystem_label')} ({float(wo.get('required_work_s', 0))/60.0:.0f} min)"
        elif act == "cancel_maintenance":
            wo = res.get("work_order") or {}
            msg = f"MAINTENANCE CANCELLED [{wo.get('order_id')}]: reserved spares returned to station"
        else:
            msg = f"CREW ACTION APPLIED: {act}"
        return {"ok": True, "http_status": 200, "mode": "exec", "result": res, "lines": [msg]}

    if mode == "story_act":
        if not world.auth.can_command_ship(principal_id, ship_id):
            return {"ok": False, "http_status": 403, "error": "forbidden_role", "reason": "observer_read_only", "lines": ["DENIED: observer is read-only."]}
        p = cmds[0]
        act = str(p.get("action") or "")
        aid = str(p.get("arc_id") or "")
        if act == "start":
            res = world.start_story_arc(aid, account_id=principal_id, ship_id=ship_id)
            line = f"STORY ARC STARTED: {aid}" if res.get("ok") else f"DENIED: {res.get('reason')}"
        elif act == "choose":
            res = world.choose_story_arc_option(aid, str(p.get("choice_id") or ""), account_id=principal_id, ship_id=ship_id)
            line = f"STORY CHOICE SAVED: {aid} -> {p.get('choice_id')}" if res.get("ok") else f"DENIED: {res.get('reason')}"
        else:
            res = world.claim_story_arc_chapter(aid, account_id=principal_id, ship_id=ship_id, choice_id=p.get("choice_id"))
            line = f"CHAPTER CLAIMED (+{res.get('paid_cr', 0):.0f} Cr, +{res.get('standing_pts', 0)} standing)" if res.get("ok") else f"CLAIM BLOCKED: {res.get('detail') or res.get('reason')}"
        return {"ok": bool(res.get("ok")), "http_status": 200 if res.get("ok") else int(res.get("http_status", 400)), "mode": "exec", "result": res, "lines": [line]}

    if mode == "events_config":
        roles_ev = world.auth.roles_for_ship(principal_id, ship_id)
        acct_m = world.auth.get_account(principal_id) or {}
        if not ("CAPTAIN" in roles_ev or str(acct_m.get("role", "")) == "ADMIN"):
            return {"ok": False, "http_status": 403, "error": "forbidden_role", "reason": "captain_or_admin_required", "lines": ["DENIED: requires CAPTAIN or ADMIN role."]}
        p = cmds[0]
        res = world.configure_ambient_events(
            enabled=p.get("enabled"),
            trigger_now=bool(p.get("trigger_now", False)),
            kind=p.get("kind"),
            ship_id=ship_id,
            principal_id=principal_id,
        )
        if not res.get("ok"):
            rsn = str(res.get("reason", "events_denied"))
            return {"ok": False, "http_status": int(res.get("http_status", 400)), "reason": rsn, "lines": [f"DENIED (events): {rsn}"]}
        if res.get("triggered_event"):
            te = res["triggered_event"]
            return {"ok": True, "http_status": 200, "mode": "exec", "result": res, "lines": [f"EVENT TRIGGERED [{te['kind']}]: {te['title']} — {te['summary']}"]}
        return {"ok": True, "http_status": 200, "mode": "exec", "result": res, "lines": [f"AMBIENT EVENTS {'ENABLED' if res.get('enabled') else 'PAUSED'} (cadence {res.get('cadence_s', 900):.0f}s)"]}

    if mode == "rendezvous":
        if not world.auth.can_claim_seat(principal_id, ship_id, "helm"):
            return {"ok": False, "http_status": 403, "error": "forbidden_role", "reason": "helm_role_required", "lines": ["DENIED: requires CAPTAIN or HELM role."]}
        p = cmds[0]
        res = world.start_ship_rendezvous(
            ship_id,
            target_id=str(p["target_id"]),
            principal_id=principal_id,
            session=session,
            auto_undock=True,
            advance=bool(p.get("advance", False)),
        )
        if not res.get("ok"):
            rsn = str(res.get("reason", "rendezvous_denied"))
            return {"ok": False, "http_status": int(res.get("http_status", 400)), "reason": rsn, "lines": [f"DENIED (rendezvous): {rsn}"]}
        return {
            "ok": True,
            "http_status": 200,
            "mode": "exec",
            "result": res,
            "lines": [f"RENDEZVOUS ENGAGED: {ship_id} -> {res['target_id']} ({res.get('assist_phase', 'ACTIVE')})"],
        }

    if mode == "wallet_pay":
        p = cmds[0]
        res = world.transfer_credits(
            from_account_id=principal_id,
            to_account_id=str(p["to_account_id"]),
            amount_cr=float(p["amount_cr"]),
            memo=str(p.get("memo") or ""),
            command_id=command_id,
        )
        if not res.get("ok"):
            rsn = str(res.get("reason", "payment_denied"))
            return {"ok": False, "http_status": int(res.get("http_status", 400)), "reason": rsn, "lines": [f"DENIED (pay): {rsn}"]}
        return {
            "ok": True,
            "http_status": 200,
            "mode": "exec",
            "result": res,
            "lines": [f"CREW PAYMENT SENT: {res['amount_cr']:.0f} Cr -> {res['to_account_id']} (bal {res['sender_wallet_cr']:.0f} Cr, {res['receipt_id']})"],
        }

    if mode == "charter_manage":
        roles_ch = world.auth.roles_for_ship(principal_id, ship_id)
        if not (roles_ch & {"CAPTAIN", "LOGISTICS"}):
            return {"ok": False, "http_status": 403, "error": "forbidden_role", "reason": "charter_role_required", "lines": ["DENIED: requires CAPTAIN or LOGISTICS role."]}
        res = world.manage_ship_charter(ship_id, payload=cmds[0], principal_id=principal_id)
        if not res.get("ok"):
            rsn = str(res.get("reason", "charter_denied"))
            return {"ok": False, "http_status": int(res.get("http_status", 400)), "reason": rsn, "lines": [f"DENIED (charter): {rsn}"]}
        ch = res.get("charter") or {}
        return {
            "ok": True,
            "http_status": 200,
            "mode": "exec",
            "result": res,
            "lines": [f"FLEET CHARTER {ch.get('status')}: {ship_id} [{ch.get('mode')}] {ch.get('source_station_id')} <-> {ch.get('dest_station_id')} ({ch.get('commodity_id')})"],
        }

    if mode == "hangar_transfer":
        roles_ht = world.auth.roles_for_ship(principal_id, ship_id)
        if not (roles_ht & {"CAPTAIN", "ENGINEERING", "LOGISTICS"}):
            return {"ok": False, "http_status": 403, "error": "forbidden_role", "reason": "hangar_role_required", "lines": ["DENIED: requires CAPTAIN, ENGINEERING, or LOGISTICS role."]}
        p = cmds[0]
        res = world.transfer_ship_hangar(
            ship_id,
            action=str(p["action"]),
            commodity_id=str(p["commodity_id"]),
            amount_kg=p.get("amount_kg"),
            principal_id=principal_id,
            command_id=command_id,
        )
        if not res.get("ok"):
            rsn = str(res.get("reason", "hangar_transfer_denied"))
            return {"ok": False, "http_status": int(res.get("http_status", 400)), "reason": rsn, "lines": [f"DENIED ({p['action']}): {rsn}"]}
        return {
            "ok": True,
            "http_status": 200,
            "mode": "exec",
            "result": res,
            "lines": [f"HANGAR {str(res['action']).upper()}: {res['moved_kg']:.1f} kg {res['commodity_id']} @ {res['station_id']} (locker {res['hangar_used_kg']:.0f} kg)"],
        }

    if mode == "refinery_start":
        roles_rs = world.auth.roles_for_ship(principal_id, ship_id)
        if not (roles_rs & {"CAPTAIN", "ENGINEERING", "LOGISTICS"}):
            return {"ok": False, "http_status": 403, "error": "forbidden_role", "reason": "refinery_role_required", "lines": ["DENIED: requires CAPTAIN, ENGINEERING, or LOGISTICS role."]}
        p = cmds[0]
        res = world.start_ship_refinery(
            ship_id,
            recipe_id=str(p["recipe_id"]),
            batches=int(p["batches"]),
            principal_id=principal_id,
            command_id=command_id,
        )
        if not res.get("ok"):
            rsn = str(res.get("reason", "refinery_start_denied"))
            return {"ok": False, "http_status": int(res.get("http_status", 400)), "reason": rsn, "lines": [f"DENIED (refine): {rsn}"]}
        job = res.get("job") or {}
        return {
            "ok": True,
            "http_status": 200,
            "mode": "exec",
            "result": res,
            "lines": [f"REFINERY STARTED: {job.get('job_id')} · {job.get('recipe_id')} x{job.get('batches')} ({res.get('fee_cr', 0):.0f} Cr, {float(job.get('remaining_s', 0)):.0f}s)"],
        }

    if mode == "refinery_cancel":
        roles_rc = world.auth.roles_for_ship(principal_id, ship_id)
        if not (roles_rc & {"CAPTAIN", "ENGINEERING", "LOGISTICS"}):
            return {"ok": False, "http_status": 403, "error": "forbidden_role", "reason": "refinery_role_required", "lines": ["DENIED: requires CAPTAIN, ENGINEERING, or LOGISTICS role."]}
        res = world.cancel_ship_refinery(ship_id, job_id=str(cmds[0]["job_id"]), principal_id=principal_id)
        if not res.get("ok"):
            rsn = str(res.get("reason", "refinery_cancel_denied"))
            return {"ok": False, "http_status": int(res.get("http_status", 400)), "reason": rsn, "lines": [f"DENIED (cancelrefine): {rsn}"]}
        return {
            "ok": True,
            "http_status": 200,
            "mode": "exec",
            "result": res,
            "lines": [f"REFINERY CANCELLED: {res['job_id']} · inputs returned to station hangar ({res['hangar_used_kg']:.0f} kg used)."],
        }

    if mode == "drydock_refit":
        roles_d = world.auth.roles_for_ship(principal_id, ship_id)
        if not (roles_d & {"CAPTAIN", "ENGINEERING", "LOGISTICS"}):
            return {"ok": False, "http_status": 403, "error": "forbidden_role", "reason": "drydock_refit_role_required", "lines": ["DENIED: requires CAPTAIN, ENGINEERING, or LOGISTICS role."]}
        lid = str(cmds[0]["loadout_id"])
        res = world.refit_ship_loadout(ship_id, loadout_id=lid, principal_id=principal_id, command_id=command_id)
        if not res.get("ok"):
            rsn = str(res.get("reason", "refit_denied"))
            return {"ok": False, "http_status": int(res.get("http_status", 400)), "reason": rsn, "lines": [f"DENIED (refit): {rsn}"]}
        return {
            "ok": True,
            "http_status": 200,
            "mode": "exec",
            "result": res,
            "lines": [f"DRYDOCK REFIT COMPLETE: {ship_id} -> {res['loadout_id']} ({res.get('cost_cr', 0):.0f} Cr)"],
        }

    if mode == "drydock_purchase":
        roles_p = world.auth.roles_for_ship(principal_id, ship_id)
        if not (roles_p & {"CAPTAIN", "LOGISTICS"}):
            return {"ok": False, "http_status": 403, "error": "forbidden_role", "reason": "shipyard_purchase_role_required", "lines": ["DENIED: requires CAPTAIN or LOGISTICS role."]}
        hid = str(cmds[0]["hull_id"])
        drv = cmds[0].get("drive_profile")
        res = world.purchase_ship_at_station(ship_id, hull_id=hid, drive_profile=drv, principal_id=principal_id, command_id=command_id)
        if not res.get("ok"):
            rsn = str(res.get("reason", "purchase_denied"))
            return {"ok": False, "http_status": int(res.get("http_status", 400)), "reason": rsn, "lines": [f"DENIED (buyship): {rsn}"]}
        return {
            "ok": True,
            "http_status": 200,
            "mode": "exec",
            "result": res,
            "lines": [f"SHIPYARD PURCHASE COMPLETE: {res['new_ship_id']} ({res['hull_id']}) docked @ {res['station_id']}/{res['berth_id']} ({res.get('cost_cr', 0):.0f} Cr)"],
        }

    if mode == "career_profile_info":
        cp = world.get_career_profile() if hasattr(world, "get_career_profile") else {"profile_id": "STANDARD", "label": "Standard", "window_mult": 1.0, "cooldown_mult": 1.0}
        return {
            "ok": True,
            "http_status": 200,
            "mode": "info",
            "career_profile": cp,
            "lines": [
                f"CAREER PROFILE: {cp['profile_id']} ({cp.get('label', cp['profile_id'])}) · window x{float(cp.get('window_mult', 1.0)):.2f} · cooldown x{float(cp.get('cooldown_mult', 1.0)):.2f}",
                str(cp.get("summary", "")),
            ],
        }

    if mode == "career_profile_set":
        prof = str(cmds[0]["profile"])
        res = world.set_career_profile(prof, principal_id=principal_id) if hasattr(world, "set_career_profile") else {"ok": False, "http_status": 501, "reason": "unsupported"}
        if not res.get("ok"):
            rsn = str(res.get("reason", "denied"))
            return {"ok": False, "http_status": int(res.get("http_status", 400)), "reason": rsn, "lines": [f"DENIED (careerprofile): {rsn}"]}
        cp = res["career_profile"]
        return {
            "ok": True,
            "http_status": 200,
            "mode": "exec",
            "result": res,
            "lines": [f"CAREER PROFILE SET: {cp['profile_id']} ({cp.get('label', cp['profile_id'])}) · window x{float(cp.get('window_mult', 1.0)):.2f}"],
        }

    if mode == "plan_preview":
        if not cmds:
            return {"ok": False, "http_status": 400, "reason": "unrecognized_phrase", "lines": [f"ERR: could not parse phrase `{line}`"]}
        summary = " -> ".join(f"{c.get('type')}:{c.get('action') or c.get('mode') or ''}" for c in cmds)
        return {
            "ok": True,
            "http_status": 200,
            "mode": "plan_preview",
            "planned_commands": cmds,
            "lines": [f"PLAN PREVIEW: {summary} (run phrase directly without `plan ` to execute)"],
        }

    if mode == "chat":
        # Any ship crew member with non-observer command access OR captain/member can post ship crew chat (Observer denied!)
        if not world.auth.can_command_ship(principal_id, ship_id):
            return {"ok": False, "http_status": 403, "error": "forbidden_role", "reason": "observer_read_only", "lines": ["DENIED: observer cannot transmit ship chat."]}
        res = world.combat.post_crew_chat(
            ship_id,
            principal_id=principal_id,
            session=session,
            text=str(cmds[0]["text"]),
            now_ns=int(world.runtime.clock.sim_time_ns),
        )
        if not res.get("ok"):
            return {"ok": False, "http_status": 400, "reason": str(res.get("reason", "chat_denied")), "lines": [f"ERR: {res.get('reason')}"]}
        return {"ok": True, "http_status": 200, "mode": "chat", "message": res["message"], "lines": [f"[{res['message']['sender']}] {res['message']['text']}"]}

    # Execute mutating PU commands enforcing exact seat RBAC per command!
    results: list[dict[str, Any]] = []
    out_lines: list[str] = []
    for idx, raw_cmd in enumerate(cmds):
        req_seat = _required_seat_for_pu_cmd(raw_cmd)
        if req_seat == "__command_ship__":
            if not world.auth.can_command_ship(principal_id, ship_id):
                return {"ok": False, "http_status": 403, "error": "forbidden_role", "reason": "observer_read_only", "lines": ["DENIED: observer read-only."]}
        elif req_seat is not None:
            if not world.auth.can_claim_seat(principal_id, ship_id, req_seat):
                return {"ok": False, "http_status": 403, "error": "forbidden_role", "seat": req_seat, "reason": f"forbidden_role:{req_seat}", "lines": [f"DENIED: requires {req_seat.upper()} role."]}
        cmd = dict(raw_cmd)
        cmd["ship_id"] = ship_id
        cid = f"{command_id}:{idx}" if command_id else None
        if cid:
            out = world.store.execute_durable_command(
                world.runtime,
                principal_id=principal_id,
                command_id=cid,
                command=cmd,
                session=session,
            )
        else:
            cmd["principal_id"] = principal_id
            cmd["session"] = session
            out = world.runtime.dispatch(cmd)
        results.append(out)
        if out.get("status") != "accepted":
            rsn = str(out.get("reason", "denied"))
            out_lines.append(f"DENIED ({cmd['type']}): {rsn}")
            return {"ok": False, "http_status": 400, "reason": rsn, "results": results, "lines": out_lines}
        out_lines.append(f"OK ({cmd['type']}): {out.get('reason', 'accepted')}")

    return {"ok": True, "http_status": 200, "mode": "exec", "results": results, "lines": out_lines}
