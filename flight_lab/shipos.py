"""ShipOS command parser and deterministic readout formatter."""
import shlex

HELP_TEXT = (
    "ShipOS commands: help | status | alerts | ack <all|id> | claim <seat> | release <seat> | "
    "arm | cut | sas <on|off> | hold | killvel | goto <target> | abort | dock | undock | tether <attach|detach> [id] | "
    "power <0..100> | split <d> <r> <c> <s> <p> | coolant <balanced|drive|purge> | radiator <deploy|retract> | "
    "bank <a|b> <isolate|restore|reset> | breaker <hud|drive|sensors> <trip|reset> | "
    "overdrive <on|off> | sensor <passive|active> | policy <mode> [target] | chaff"
)


def parse_line(line):
    """Parse a bounded ShipOS line -> (kind, params, required_seat) or raise ValueError."""
    if not isinstance(line, str) or len(line) > 256:
        raise ValueError("invalid_shipos_length")
    try:
        tokens = shlex.split(line.strip())
    except ValueError as err:
        raise ValueError("invalid_shipos_syntax") from err
    if not tokens:
        raise ValueError("empty_shipos_command")
    cmd = tokens[0].lower()
    args = tokens[1:]

    if cmd == "help" and not args:
        return ("help", {}, None)
    if cmd == "status" and not args:
        return ("status", {}, None)
    if cmd == "alerts" and not args:
        return ("alerts", {}, None)
    if cmd == "ack" and len(args) == 1:
        return ("ack", {"target": args[0]}, None)
    if cmd in ("claim", "release", "switch") and len(args) == 1:
        kind = "switch_seat" if cmd == "switch" else cmd
        return (kind, {"seat": args[0].lower()}, None)
    if cmd == "arm" and not args:
        return ("arm_neutral", {}, "helm")
    if cmd == "cut" and not args:
        return ("cut", {}, "helm")
    if cmd == "hold" and not args:
        return ("assist", {"mode": "HOLD_ATTITUDE", "target_id": None}, "helm")
    if cmd == "killvel" and not args:
        return ("assist", {"mode": "KILL_VELOCITY", "target_id": None}, "helm")
    if cmd == "goto" and len(args) == 1:
        return ("assist", {"mode": "GOTO_TARGET", "target_id": args[0]}, "helm")
    if cmd == "dockalign" and len(args) <= 1:
        return ("assist", {"mode": "DOCK_ALIGN", "target_id": args[0] if args else "berth_alpha"}, "helm")
    if cmd == "abort" and not args:
        return ("abort_assist", {}, "helm")
    if cmd == "dock" and not args:
        return ("dock_latch", {}, "helm")
    if cmd == "undock" and not args:
        return ("undock", {}, "helm")
    if cmd == "power" and len(args) == 1:
        try:
            pct = float(args[0])
        except ValueError as err:
            raise ValueError("invalid_shipos_args") from err
        if not 0.0 <= pct <= 100.0:
            raise ValueError("invalid_shipos_args")
        return ("engineering", {"action": "reactor_cap", "params": {"fraction": pct / 100.0}}, "engineering")
    if cmd == "split" and len(args) == 5:
        try:
            vals = [float(a) for a in args]
        except ValueError as err:
            raise ValueError("invalid_shipos_args") from err
        keys = ("drive", "rcs", "coolant", "sensors", "pd")
        return ("engineering", {"action": "bus_split", "params": dict(zip(keys, vals))}, "engineering")
    if cmd == "coolant" and len(args) == 1:
        mode = {"balanced": "BALANCED", "drive": "DRIVE_PRIORITY", "purge": "COOL_PURGE"}.get(args[0].lower())
        if mode is None:
            raise ValueError("invalid_shipos_args")
        return ("engineering", {"action": "radiator_mode", "params": {"mode": mode}}, "engineering")
    if cmd == "bank" and len(args) == 2:
        return ("engineering", {"action": "bank_state", "params": {"bank": args[0].lower(), "state": args[1].lower()}}, "engineering")
    if cmd == "breaker" and len(args) == 2:
        return ("engineering", {"action": "breaker", "params": {"target": args[0].lower(), "state": args[1].lower()}}, "engineering")
    if cmd == "overdrive" and len(args) == 1:
        val = {"on": True, "off": False}.get(args[0].lower())
        if val is None:
            raise ValueError("invalid_shipos_args")
        return ("engineering", {"action": "overdrive", "params": {"enabled": val}}, "engineering")
    if cmd == "sas" and len(args) == 1:
        val = {"on": True, "off": False}.get(args[0].lower())
        if val is None:
            raise ValueError("invalid_shipos_args")
        return ("sas", {"enabled": val}, "helm")
    if cmd == "tether" and len(args) in (1, 2):
        act = args[0].lower()
        if act not in ("attach", "detach"):
            raise ValueError("invalid_shipos_args")
        return ("tether", {"action": act, "target_id": args[1] if len(args) == 2 else None}, "helm")
    if cmd == "radiator" and len(args) == 1:
        val = {"deploy": True, "retract": False}.get(args[0].lower())
        if val is None:
            raise ValueError("invalid_shipos_args")
        return ("engineering", {"action": "radiator_deploy", "params": {"deployed": val}}, "engineering")
    if cmd in ("chaff", "flare", "cm") and not args:
        return ("ops", {"action": "launch_countermeasure", "params": {}}, "ops")
    if cmd == "sensor" and len(args) == 1:
        mode = args[0].upper()
        if mode not in ("PASSIVE", "ACTIVE"):
            raise ValueError("invalid_shipos_args")
        return ("ops", {"action": "sensor_mode", "params": {"mode": mode}}, "ops")
    if cmd == "policy" and len(args) in (1, 2):
        return ("ops", {"action": "set_policy", "params": {"policy": args[0].upper(), "target_id": args[1] if len(args) == 2 else None}}, "ops")
    raise ValueError("unknown_shipos_command")


def format_status(snapshot):
    """Format an authoritative v2 snapshot into a concise ShipOS terminal report."""
    reasons = ", ".join(snapshot["reasons"]) if snapshot["reasons"] else "nominal"
    seats = ", ".join(f"{k}:{'CLAIMED' if v else 'OPEN'}" for k, v in snapshot["seat_owners"].items())
    rad = "DEPLOYED" if snapshot.get("radiator_deployed", True) else f"RETRACTED (SINK {snapshot.get('heatsink_temp_k', 295.0):.0f}K)"
    lines = [
        f"SHIP {snapshot['ship_id']} | SCENARIO {snapshot['fixture']} T{snapshot['tick']} ({snapshot['sim_time_s']:.1f}s)",
        f"SEATS {seats} | ARMED {snapshot['armed']} | SAS {snapshot.get('sas_enabled', True)} | DOCK {snapshot['dock_state']} | HUD {snapshot['hud_bus_online']}",
        f"RANGE {snapshot['range_m']:.1f}m | SPD {snapshot['speed_mps']:.2f}m/s | G {snapshot.get('accel_g', 0.0):.2f} | MASS {snapshot['mass_kg']:.1f}kg | dV {snapshot['remaining_dv_mps']:.1f}m/s",
        f"FUEL {snapshot['main_fuel_kg']:.1f}/{snapshot['rcs_fuel_kg']:.1f}kg | TEMP {snapshot['drive_temp_k']:.0f}K | RAD {rad} | BUS {snapshot['reactor_cap']*100:.0f}% | STATUS {reasons}",
        f"ASSIST {snapshot['assist_mode']} ({snapshot['assist_phase']}) | TARGET {snapshot['target_id']} | POLICY {snapshot['policy']} | TETHER {snapshot.get('tether_state', 'FREE')}",
    ]
    return "\n".join(lines)
