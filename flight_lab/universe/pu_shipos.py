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
    "  READ-ONLY: help | status | alerts | targets",
    "  CREW CHAT: say <message> (synced across ship crew in Godot & Web)",
    "  HELM: claim [seat] | release [seat] | arm | cut | undock | dock",
    "        hold | killvel | retro | flipburn [sec|mark] | align [tgt] | dockalign | abort | target <id>",
    "  ENG:  breaker hud reset | patch <subsys> | rad <ext|ret> | juice",
    "        seal <deck> | open <deck> | vent <deck|all> | press <deck|all> | dc <deck|recall>",
    "        resupply <ship_id> <fuel|rcs|o2|battery|rail|torp|cm|pdc> [amount]",
    "  OPS:  ping | probe [tgt] | pulseprobe [id] | fire [tgt] | torp [tgt] | chaff",
    "        pdc <hold|intercept|strafe|both> | targetsub <subsys|auto> | jam <on|off> | salvage [wreck_id]",
    "  CMD:  condition <green|yellow|red> | dcprio <deck|auto> | iff <dark|merchant|coalition>",
    "        watch <eng|ops> <on|off> [conservative|aggressive|stealth]",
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
    lines = [
        f"SHIP {ship_id} ({actor.systems.hull_id}) · {dock_s} · FRAME {node.frame_id} · COND {cbt.get('alert_condition', 'GREEN')} · HUD {'ONLINE' if hud_ok else 'TRIPPED [run: breaker hud reset]'}",
        f"NAV  SPD {float(tel.get('speed_mps', 0.0)):.1f} m/s ({tel.get('velocity_frame', 'BODY_ORBIT')}) · ALT {float(tel.get('altitude_m', 0.0))/1000.0:.1f} km · ASSIST {actor.assist.mode}/{actor.assist.phase} · TGT {bv.get('selected_target_id') or 'NONE'}",
        f"ENG  FUEL {eng.main_fuel_kg:.0f}/{eng.main_fuel_cap_kg:.0f} kg · RCS {eng.rcs_fuel_kg:.0f} kg · BAT {eng.battery_j/1e6:.1f}/{eng.battery_cap_j/1e6:.0f} MJ · TEMP {eng.temp_k:.0f} K · RAD {'EXT' if eng.radiator_deployed else 'STEALTH'} · HULL {eng.hull_integrity*100.0:.0f}%",
        f"ATMO {comps.get('atmo_status', 'PRESSURIZED')} ({float(comps.get('mean_pressure_kpa', 101.3)):.0f} kPa) · O2 {eng.o2_kg:.1f} kg (LEAK {eng.o2_leak_kg_s*3600.0:.2f} kg/h) · JUICE {cbt.get('juice_doses', 3)}/{cbt.get('juice_doses_cap', 3)} · DC {comps.get('dc_deck') or 'IDLE'} (PRIO {cbt.get('dc_priority_deck') or 'AUTO'})",
        f"OPS  RAIL {cbt.get('railgun_ammo', 0)}/{cbt.get('railgun_ammo_cap', 0)} · TORP {cbt.get('torpedo_ammo', 0)} · CM {cbt.get('cm_ammo', 0)} · PRB {cbt.get('probe_ammo', 0)}/{cbt.get('probe_ammo_cap', 0)} · PDC {cbt.get('pd_ammo', 0)} ({cbt.get('pdc_mode', 'HOLD')}) · JAM {'ON' if cbt.get('jammer_active') else 'OFF'} · SUB {(cbt.get('target_subsystem') or 'auto').upper()} · IFF {cbt.get('iff_mode', 'COALITION')}",
        f"CMD  WO {wo_s} · SEATS {seats_s}",
    ]
    return lines


def _format_pu_alerts(*, ship_id: str, world: Any) -> list[str]:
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


def _required_seat_for_pu_cmd(cmd: dict[str, Any]) -> str | None:
    kind = str(cmd.get("type", "")).lower()
    if kind in ("arm", "input", "cut", "undock", "dock", "assist", "abort_assist"):
        return "helm"
    if kind in ("claim", "release"):
        return str(cmd.get("seat", "helm")).lower()
    if kind in ("engineering", "resupply_ship"):
        return "engineering"
    if kind in ("command", "watch_officer"):
        return "command"
    if kind in ("ops", "fire", "launch_torpedo", "launch_ordnance", "launch_countermeasure", "set_pdc_mode", "sensor_ping"):
        return "ops"
    if kind in ("select_target", "salvage_wreck"):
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
            return {"ok": True, "http_status": 200, "mode": "read", "lines": _format_pu_alerts(ship_id=ship_id, world=world)}
        if rk == "targets":
            return {"ok": True, "http_status": 200, "mode": "read", "lines": _format_pu_targets(ship_id=ship_id, account_id=principal_id, world=world)}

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
