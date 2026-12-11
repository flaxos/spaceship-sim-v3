"""Layer-3 Squadron Command & Control (C2): optical/radio datalinks, TOT salvos, and human-Helm agency."""
import math

from .gravity import segment_occluded_by_gravity, verlet_step
from .motion import ZERO, add, clamp, cross, dot, norm, normalize, rotate, scale, sub

HZ = 60
DT = 1.0 / HZ
COMMS_RELAY_SPEED_MPS = 2500.0
VALID_C2_KINDS = ("WAYPOINT", "HOLD_ELLIPSE", "FLANK_ARC", "TARGET_PRIORITY", "TOT_SALVO")
VALID_C2_RESPONSES = ("ACCEPT", "OVERRIDE")
NAV_C2_KINDS = frozenset({"WAYPOINT", "HOLD_ELLIPSE", "FLANK_ARC"})
TAC_C2_KINDS = frozenset({"TARGET_PRIORITY", "TOT_SALVO"})


def evaluate_datalink(sender_ship, receiver_ship, world):
    """Return optical laser, radio-relayed, or gravity-occluded datalink assessment between allied ships."""
    p1 = sender_ship.motion.position
    p2 = receiver_ship.motion.position
    gravs = getattr(world, "gravity_sources", ())
    blocker = segment_occluded_by_gravity(p1, p2, gravs)
    if blocker is None:
        return {"mode": "OPTICAL_LASER", "relay_id": None, "delay_ticks": 0, "occluded_by": None}

    candidates = []
    for s in world.ships.values():
        if s.ship_id in (sender_ship.ship_id, receiver_ship.ship_id):
            continue
        if s.faction != sender_ship.faction or s.subsystems.mission_kill():
            continue
        candidates.append((s.ship_id, s.motion.position))
    for c in getattr(world, "contacts", ()):
        if c.get("hostile", False):
            continue
        if c.get("kind") in ("beacon", "berth", "gate"):
            candidates.append((str(c["id"]), tuple(float(x) for x in c["position_m"])))

    best_id = None
    best_dist = None
    for cid, cpos in candidates:
        if segment_occluded_by_gravity(p1, cpos, gravs) is not None:
            continue
        if segment_occluded_by_gravity(cpos, p2, gravs) is not None:
            continue
        tot_d = norm(sub(cpos, p1)) + norm(sub(p2, cpos))
        if best_dist is None or tot_d < best_dist:
            best_dist = tot_d
            best_id = cid

    if best_id is not None and best_dist is not None:
        delay = max(18, int(round((best_dist / COMMS_RELAY_SPEED_MPS) * HZ)))
        return {
            "mode": "RADIO_RELAY",
            "relay_id": best_id,
            "delay_ticks": delay,
            "occluded_by": blocker.id,
        }

    return {"mode": "OCCLUDED", "relay_id": None, "delay_ticks": None, "occluded_by": blocker.id}


def estimate_torpedo_flight_ticks(shooter_ship, target_pos, target_vel, gravity_sources=()):
    """Forward-integrate guided torpedo travel time matching Simulation._step_salvo."""
    pos = tuple(float(x) for x in shooter_ship.motion.position)
    fwd = rotate(shooter_ship.motion.q, (1.0, 0.0, 0.0))
    vel = add(shooter_ship.motion.velocity, scale(fwd, 45.0))
    t_pos = tuple(float(x) for x in target_pos)
    t_vel = tuple(float(x) for x in target_vel)
    for t in range(1, 721):
        acc = ZERO
        if t > 15:
            if not gravity_sources or segment_occluded_by_gravity(pos, t_pos, gravity_sources) is None:
                r_to = sub(t_pos, pos)
                d_to = norm(r_to)
                if d_to > 1.0:
                    closing_spd = clamp(d_to * 0.70, 160.0, 650.0)
                    des_vel = add(t_vel, scale(r_to, closing_spd / d_to))
                    dv = sub(des_vel, vel)
                    dv_m = norm(dv)
                    if dv_m > 1e-6:
                        acc = scale(dv, min(65.0, dv_m * 4.0) / dv_m)
        if gravity_sources:
            pos, vel = verlet_step(pos, vel, acc, gravity_sources, DT)
        else:
            vel = tuple(vel[i] + acc[i] * DT for i in range(3))
            pos = tuple(pos[i] + vel[i] * DT for i in range(3))
        t_pos = add(t_pos, scale(t_vel, DT))
        if norm(sub(t_pos, pos)) <= 40.0:
            return t
    return 720


def _resolve_target_state(ship, target_id, world):
    if not target_id:
        return None
    tr = ship.tracks.get(target_id)
    if tr and not tr.get("lost") and tr.get("position_m") is not None:
        return (
            tuple(float(x) for x in tr["position_m"]),
            tuple(float(x) for x in (tr.get("velocity_mps") or ZERO)),
        )
    ts = world.ships.get(target_id)
    if ts is not None:
        return ts.motion.position, ts.motion.velocity
    c = world._find_contact(target_id) if hasattr(world, "_find_contact") else None
    if c is not None:
        return tuple(float(x) for x in c["position_m"]), tuple(float(x) for x in c.get("velocity_mps", ZERO))
    return None


class FleetC2Manager:
    """Authoritative Squadron C2 order router enforcing datalink physics, FoW, and human agency."""

    def __init__(self):
        self.seq = 0
        self.orders = []

    def _find_order(self, order_id):
        for o in self.orders:
            if o["order_id"] == order_id:
                return o
        return None

    def _controlling_seat(self, kind):
        return "ops" if kind in TAC_C2_KINDS else "helm"

    def issue_order(self, tick, sender_ship, session, seat, payload, world, events):
        target_ship_id = str(payload.get("target_ship", ""))
        kind = str(payload.get("kind", "")).upper()
        if kind not in VALID_C2_KINDS:
            return "invalid_c2_kind"
        receiver = world.ships.get(target_ship_id)
        if receiver is None:
            return "unknown_target_ship"
        if receiver.faction != sender_ship.faction:
            return "cross_faction_forbidden"
        if receiver.subsystems.mission_kill():
            return "target_ship_disabled"

        pos = payload.get("position_m")
        tid = payload.get("target_id")
        if kind in NAV_C2_KINDS:
            if pos is None:
                st = _resolve_target_state(sender_ship, tid, world)
                if st is None:
                    return "missing_c2_position"
                pos = list(st[0])
            else:
                pos = [float(x) for x in pos]
        elif kind in TAC_C2_KINDS:
            if not tid:
                tid = world.primary_target_id(sender_ship)
            if not tid or _resolve_target_state(sender_ship, tid, world) is None:
                return "unknown_c2_target"
            if pos is None:
                st = _resolve_target_state(sender_ship, tid, world)
                pos = list(st[0]) if st else None

        radius_m = float(payload.get("radius_m") or (250.0 if kind == "FLANK_ARC" else 350.0))
        tot_s = payload.get("tot_s")
        tot_tick = None
        if kind == "TOT_SALVO":
            st = _resolve_target_state(sender_ship, tid, world)
            t_pos, t_vel = st if st is not None else (receiver.motion.position, ZERO)
            flight_ticks = estimate_torpedo_flight_ticks(receiver, t_pos, t_vel, world.gravity_sources)
            if tot_s is not None:
                tot_tick = max(tick + 16, tick + int(round(float(tot_s) * HZ)))
            else:
                tot_tick = tick + flight_ticks + 60

        link = evaluate_datalink(sender_ship, receiver, world)
        self.seq += 1
        oid = f"c2_{self.seq}"
        order = {
            "order_id": oid,
            "faction": sender_ship.faction,
            "issuer_ship": sender_ship.ship_id,
            "target_ship": receiver.ship_id,
            "kind": kind,
            "position_m": list(pos) if pos is not None else None,
            "target_id": str(tid) if tid else None,
            "radius_m": round(radius_m, 1),
            "tot_tick": tot_tick,
            "launch_tick": None,
            "link_mode": link["mode"],
            "relay_id": link["relay_id"],
            "occluded_by": link["occluded_by"],
            "deliver_tick": None if link["delay_ticks"] is None else tick + int(link["delay_ticks"]),
            "status": "QUEUED",
            "issued_tick": tick,
        }
        self.orders.append(order)
        if len(self.orders) > 48:
            # Prune oldest completed/overridden/rejected records deterministically
            active = [o for o in self.orders if o["status"] in ("QUEUED", "PROPOSED", "ACCEPTED")]
            hist = [o for o in self.orders if o["status"] not in ("QUEUED", "PROPOSED", "ACCEPTED")][-24:]
            self.orders = hist + active

        events.append(sender_ship.event(
            tick, "c2_order_issued", session=session, seat=seat,
            extra={"order_id": oid, "target_ship": receiver.ship_id, "c2_kind": kind, "link_mode": link["mode"], "relay_id": link["relay_id"]},
        ))
        if link["mode"] == "OPTICAL_LASER":
            self._deliver(tick, order, receiver, world, events)
        elif link["mode"] == "OCCLUDED":
            sender_ship.add_alert(tick, "INFO", "c2_occluded", f"C2 {kind} -> {receiver.ship_id.upper()} held: LOS occluded by {link['occluded_by']}")
        return None

    def _deliver(self, tick, order, receiver, world, events):
        ctrl_seat = self._controlling_seat(order["kind"])
        human_owner = receiver.pilot.seats.get(ctrl_seat)
        # Non-overriding human agency: never take stick/weapons unasked when a human holds the controlling seat.
        if human_owner is not None:
            order["status"] = "PROPOSED"
            receiver.add_alert(tick, "INFO", "c2_order_proposed", f"C2 {order['kind']} proposed from {order['issuer_ship'].upper()}")
            events.append(receiver.event(
                tick, "c2_order_received", session=human_owner, seat=ctrl_seat,
                extra={"order_id": order["order_id"], "c2_kind": order["kind"], "status": "PROPOSED"},
            ))
            return
        order["status"] = "ACCEPTED"
        events.append(receiver.event(
            tick, "c2_order_received", extra={"order_id": order["order_id"], "c2_kind": order["kind"], "status": "ACCEPTED"},
        ))
        self._execute_accepted(tick, order, receiver, world, events)

    def respond(self, tick, receiver, session, seat, order_id, decision, world, events):
        dec = str(decision).upper()
        if dec not in VALID_C2_RESPONSES:
            return "invalid_c2_response"
        order = self._find_order(str(order_id))
        if order is None or order["target_ship"] != receiver.ship_id or order["faction"] != receiver.faction:
            return "unknown_c2_order"
        if order["status"] not in ("PROPOSED", "ACCEPTED"):
            return "c2_order_not_pending"
        if dec == "OVERRIDE":
            order["status"] = "OVERRIDDEN"
            events.append(receiver.event(
                tick, "c2_order_overridden", session=session, seat=seat,
                extra={"order_id": order["order_id"], "c2_kind": order["kind"]},
            ))
            return None
        order["status"] = "ACCEPTED"
        events.append(receiver.event(
            tick, "c2_order_accepted", session=session, seat=seat,
            extra={"order_id": order["order_id"], "c2_kind": order["kind"]},
        ))
        self._execute_accepted(tick, order, receiver, world, events)
        return None

    def on_manual_override(self, tick, ship, events):
        for o in self.orders:
            if o["target_ship"] == ship.ship_id and o["status"] == "ACCEPTED" and o["kind"] in NAV_C2_KINDS:
                o["status"] = "OVERRIDDEN"
                events.append(ship.event(
                    tick, "c2_order_overridden", session=ship.pilot.owner, seat="helm",
                    extra={"order_id": o["order_id"], "c2_kind": o["kind"], "detail": "manual_helm"},
                ))

    def _compute_flank_via(self, receiver, dest_pos, offset_m):
        d = sub(dest_pos, receiver.motion.position)
        perp = normalize((-d[1], d[0], 0.0), fallback=(0.0, 1.0, 0.0))
        mid = scale(add(receiver.motion.position, dest_pos), 0.5)
        return [round(c, 1) for c in add(mid, scale(perp, float(offset_m)))]

    def _execute_accepted(self, tick, order, receiver, world, events):
        kind = order["kind"]
        if kind in NAV_C2_KINDS:
            dest = list(order["position_m"])
            vias = []
            arr_mode = "ORBIT" if kind == "HOLD_ELLIPSE" else "RENDEZVOUS"
            if kind == "FLANK_ARC":
                vias = [self._compute_flank_via(receiver, tuple(dest), order["radius_m"])]
            receiver.apply_course_action(
                tick, "c2_auto",
                {"destination": dest, "target_id": None, "via": vias, "max_throttle": 1.0, "arrival_mode": arr_mode, "execute": True},
                events, gravity_sources=world.gravity_sources,
            )
            return
        if kind == "TARGET_PRIORITY":
            tid = order["target_id"]
            if tid:
                receiver.policy.set_policy("ENGAGE_AUTHORIZED", tid)
                if receiver.pilot.seats.get("helm") is None and receiver.tracks.get(tid) and not receiver.tracks[tid].get("lost"):
                    receiver.assist.engage("ALIGN_TARGET", tid)
            order["status"] = "EXECUTED"
            return
        if kind == "TOT_SALVO":
            tid = order["target_id"]
            st = _resolve_target_state(receiver, tid, world)
            t_pos, t_vel = st if st is not None else (receiver.motion.position, ZERO)
            flight_ticks = estimate_torpedo_flight_ticks(receiver, t_pos, t_vel, world.gravity_sources)
            tot_tick = int(order["tot_tick"] or (tick + flight_ticks + 60))
            order["tot_tick"] = tot_tick
            order["launch_tick"] = max(tick + 1, tot_tick - flight_ticks)

    def step(self, tick, world, events):
        for o in self.orders:
            receiver = world.ships.get(o["target_ship"])
            sender = world.ships.get(o["issuer_ship"])
            if receiver is None or receiver.subsystems.mission_kill():
                if o["status"] in ("QUEUED", "PROPOSED", "ACCEPTED"):
                    o["status"] = "CANCELLED"
                continue
            if o["status"] == "QUEUED":
                if sender is not None and not sender.subsystems.mission_kill():
                    link = evaluate_datalink(sender, receiver, world)
                    o["link_mode"] = link["mode"]
                    o["relay_id"] = link["relay_id"]
                    o["occluded_by"] = link["occluded_by"]
                    if link["mode"] == "OPTICAL_LASER":
                        o["deliver_tick"] = tick
                    elif link["mode"] == "RADIO_RELAY" and o["deliver_tick"] is None:
                        o["deliver_tick"] = tick + int(link["delay_ticks"])
                    elif link["mode"] == "OCCLUDED":
                        o["deliver_tick"] = None
                if o["deliver_tick"] is not None and tick >= int(o["deliver_tick"]):
                    self._deliver(tick, o, receiver, world, events)
            elif o["status"] == "ACCEPTED":
                if o["kind"] == "TOT_SALVO":
                    lt = int(o["launch_tick"] or (tick + 1))
                    if tick >= lt:
                        tid = o["target_id"]
                        err = receiver.launch_forward_torpedo(tick, "c2_tot", "ops", tid, events, world)
                        if err is None:
                            o["status"] = "EXECUTED"
                        elif err in ("out_of_torpedoes", "no_torpedo_tubes", "target_lost", "invalid_torpedo_target", "no_sensor_lock"):
                            o["status"] = "CANCELLED"
                            events.append(receiver.event(
                                tick, "c2_tot_aborted", extra={"order_id": o["order_id"], "detail": err},
                            ))
                elif o["kind"] in NAV_C2_KINDS and o["position_m"] is not None:
                    dest = tuple(float(x) for x in o["position_m"])
                    if norm(sub(dest, receiver.motion.position)) <= 65.0 and norm(receiver.motion.velocity) <= 2.2:
                        o["status"] = "EXECUTED"

    def snapshot_for(self, viewer_ship, world):
        faction = viewer_ship.faction
        orders = [
            dict(o) for o in self.orders
            if o["faction"] == faction
        ]
        pending = [
            dict(o) for o in orders
            if o["target_ship"] == viewer_ship.ship_id and o["status"] == "PROPOSED"
        ]
        allies = {}
        for s in world.ships.values():
            if s.ship_id == viewer_ship.ship_id or s.faction != faction:
                continue
            link = evaluate_datalink(viewer_ship, s, world)
            occluded = link["mode"] == "OCCLUDED"
            allies[s.ship_id] = {
                "ship_id": s.ship_id,
                "hull_id": s.systems.hull_id,
                "mission_kill": bool(s.subsystems.mission_kill()),
                "link_mode": link["mode"],
                "relay_id": link["relay_id"],
                "delay_ticks": link["delay_ticks"],
                "occluded_by": link["occluded_by"],
                "position_m": None if occluded else [round(float(x), 2) for x in s.motion.position],
                "velocity_mps": None if occluded else [round(float(x), 2) for x in s.motion.velocity],
                "fuel_kg": None if occluded else round(float(s.systems.main_fuel_kg), 2),
                "torpedo_ammo": None if occluded else int(s.systems.torpedo_ammo),
                "policy": None if occluded else str(s.policy.policy),
            }
        jamming = []
        for s in world.ships.values():
            if not s.systems.jammer_active():
                continue
            if s.faction == faction:
                jamming.append({
                    "id": s.ship_id,
                    "hostile": False,
                    "position_m": [round(float(x), 1) for x in s.motion.position],
                    "radius_m": 6000.0,
                })
            else:
                tr = viewer_ship.tracks.get(s.ship_id)
                if tr and not tr.get("lost") and tr.get("position_m") is not None:
                    jamming.append({
                        "id": s.ship_id,
                        "hostile": True,
                        "position_m": [round(float(x), 1) for x in tr["position_m"]],
                        "radius_m": 6000.0,
                    })
        return {
            "c2_orders": orders,
            "c2_pending_for_me": pending,
            "datalink_allies": allies,
            "jamming_zones": jamming,
        }

    def export_state(self):
        return {
            "seq": int(self.seq),
            "orders": [dict(o) for o in self.orders],
        }

    def restore_state(self, data):
        if not isinstance(data, dict):
            return
        self.seq = int(data.get("seq", 0))
        self.orders = [dict(o) for o in data.get("orders", ())]
