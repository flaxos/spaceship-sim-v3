"""Multi-seat pilot, engineering, ops, and ShipOS arbitration at a 60 Hz boundary."""
from .motion import ZERO, bounded
from .shipos import parse_line


def neutral(message):
    return message["throttle"] == 0 and not any(message["translation"]) and not any(message["rate"])


class StationManager:
    def __init__(self, epoch, enabled_seats=("helm",), solo_mode=True, join_token=None, *,
                 shared_sequences=None, shared_authenticated=None):
        self.epoch = epoch
        self.enabled_seats = tuple(enabled_seats)
        self.solo_mode = solo_mode
        self.join_token = join_token
        self.seats = {seat: None for seat in self.enabled_seats}
        self.grants = dict.fromkeys(self.enabled_seats, 0)
        self.command_overrides = {"engineering": False, "ops": False}
        self.authenticated = shared_authenticated if shared_authenticated is not None else set()
        self.sequences = shared_sequences if shared_sequences is not None else {}
        self.last_applied_seq = None
        self.handoff_offers = {}
        self.tick_had_manual_input = False
        self.latch(0, "unowned")

    @property
    def owner(self):
        return self.seats.get("helm")

    def held_seats(self, session):
        return [seat for seat, holder in self.seats.items() if holder == session]

    def _queue_tactical(self, session, msg, ack, actions):
        held = self.held_seats(session)
        if not held:
            ack["reason"] = "unowned"
            return
        ack.update(status="accepted", reason="tactical")
        actions.append({"kind": "tactical", "session": session, "seq": msg["seq"],
                        "action": msg["action"], "serial": msg["serial"],
                        "occupied": {seat for seat, owner in self.seats.items() if owner is not None},
                        # Include vacant support seats. A brief human takeover
                        # also changes the grant generation of a delegated duty.
                        "grants": self.grants.copy()})

    def can_set_eng_policy(self, session):
        if "engineering" not in self.seats:
            return False
        if self.seats.get("engineering") == session:
            return True
        if self.seats.get("command") == session and self.seats.get("engineering") is None and self.command_overrides.get("engineering", False):
            return True
        if self.seats.get("helm") == session and (self.seats.get("engineering") is None or self.solo_mode):
            return True
        return False

    def _has_seat_or_override(self, session, required_seat):
        req_seat = self._effective_seat(required_seat)
        if self.seats.get(req_seat) == session:
            return True
        if required_seat in ("engineering", "ops") and "command" in self.seats and self.seats.get("command") == session:
            if self.seats.get(required_seat) is None and self.command_overrides.get(required_seat, False):
                return True
        return False

    def can_configure_watch(self, session, target_seat):
        tgt = str(target_seat).lower()
        if tgt not in self.seats:
            return False, "unknown_seat"
        cmd_holder = self.seats.get("command")
        if cmd_holder is not None:
            if cmd_holder == session:
                return True, None
            return False, ("wrong_seat" if self.held_seats(session) else "unowned")
        helm_holder = self.seats.get("helm")
        if helm_holder is not None:
            if helm_holder == session:
                return True, None
            return False, ("wrong_seat" if self.held_seats(session) else "unowned")
        if self.seats.get(tgt) not in (None, session):
            return False, "occupied"
        return True, None

    def latch(self, tick, reason):
        self.armed = False
        self.neutral_tick = None
        self.barrier_tick = tick
        self.last_refresh_tick = None
        self.throttle, self.translation, self.rate = 0.0, ZERO, ZERO
        self.reason = reason

    def _effective_seat(self, required_seat):
        if required_seat is None:
            return None
        if required_seat in self.seats:
            return required_seat
        if required_seat == "ops" and "helm" not in self.seats and "tactical" in self.seats:
            return "tactical"
        return "helm"

    def resolve(self, tick, commands, disconnected=(), *, wall_expired=False, backlog=False,
                assist_active=False, docked_latched=False, cruise_rate=1, pop_auth=True):
        """Authenticate, enforce seat ownership, and return (acks, events, actions)."""
        acks, events, actions = [], [], []

        def event(reason, session=None, seat=None, extra=None):
            item = dict(v=2, type="event", epoch=self.epoch, session=session,
                        tick=tick, revision=tick, seq=self.last_applied_seq, reason=reason)
            if seat is not None:
                item["seat"] = seat
            if extra:
                item.update(extra)
            events.append(item)

        def vacate_seat(seat, reason, seq_override=None):
            holder = self.seats[seat]
            if holder is None:
                return
            self.seats[seat] = None
            self.handoff_offers.pop(seat, None)
            if seat == "command":
                self.command_overrides["engineering"] = False
                self.command_overrides["ops"] = False
            if seat == "helm":
                self.last_applied_seq = seq_override
                self.latch(tick, "unowned")
                actions.append({"kind": "abort_assist", "reason": reason})
            events.append(dict(v=2, type="event", epoch=self.epoch, session=holder,
                               tick=tick, revision=tick, seq=seq_override if seq_override is not None else self.last_applied_seq,
                               reason=reason, seat=seat))

        for session in disconnected:
            if pop_auth:
                self.sequences.pop(session, None)
                self.authenticated.discard(session)
            for seat in list(self.enabled_seats):
                if self.seats[seat] == session:
                    vacate_seat(seat, "disconnect")
                offer = self.handoff_offers.get(seat)
                if offer and session in offer:
                    self.handoff_offers.pop(seat, None)

        if backlog:
            for seat in list(self.enabled_seats):
                if self.seats[seat] is not None:
                    vacate_seat(seat, "backlog")

        # Dead-man watchdog applies to live manual flight; scale tick window cleanly with safe cruise rate.
        stale_limit = 15 * max(1, int(cruise_rate))
        manual_watch = self.armed and not assist_active
        expired = manual_watch and (wall_expired or (self.last_refresh_tick is not None and tick - self.last_refresh_tick >= stale_limit))
        if expired:
            self.latch(tick, "expired")
            actions.append({"kind": "abort_assist", "reason": "expired"})
            event("expired", session=self.owner, seat="helm")

        records = []
        for session, msg in commands:
            ack = dict(v=2, type="ack", epoch=self.epoch, session=session,
                       request_type=msg.get("request_type", msg["type"]), seq=msg["seq"], tick=tick,
                       revision=tick, status="denied", reason="")
            acks.append(ack)
            if session in disconnected or msg["session"] != session:
                ack["reason"] = "wrong_session"
            elif msg["epoch"] != self.epoch:
                ack["reason"] = "wrong_epoch"
            elif msg["seq"] <= self.sequences.get(session, 0):
                ack["reason"] = "replayed"
            else:
                self.sequences[session] = msg["seq"]
                if msg["type"] == "invalid":
                    ack["reason"] = msg["reason"]
                elif msg["seen_tick"] >= tick:
                    ack["reason"] = "future_tick"
                elif msg["type"] not in ("cut", "auth") and tick - 1 - msg["seen_tick"] > stale_limit:
                    ack["reason"] = "stale_tick"
                elif backlog:
                    ack["reason"] = "backlog"
                elif msg["type"] == "auth":
                    if self.join_token is not None and msg["token"] != self.join_token:
                        ack["reason"] = "invalid_token"
                    else:
                        self.authenticated.add(session)
                        ack.update(status="accepted", reason="authenticated")
                elif self.join_token is not None and session not in self.authenticated:
                    ack["reason"] = "auth_required"
                else:
                    records.append((session, msg, ack))

        helm_batch = []
        for session, msg, ack in records:
            kind = msg["type"]
            if kind == "shipos":
                self._resolve_shipos(tick, session, msg, ack, helm_batch, vacate_seat, event, acks, actions, expired, docked_latched)
                continue

            if kind in ("claim", "release", "switch_seat", "handoff_offer", "handoff_accept"):
                self._resolve_seat_cmd(tick, session, msg, ack, helm_batch, vacate_seat, event, actions, expired)
                continue

            if kind == "engineering":
                action_name = msg.get("action")
                if action_name in ("inject_juice", "bridge_shutter", "cam_wall_mode"):
                    if not self.held_seats(session):
                        ack["reason"] = "unowned"
                    else:
                        ack.update(status="accepted", reason="engineering")
                        actions.append({"kind": "engineering", "session": session, "seq": msg["seq"],
                                        "action": action_name, "params": msg["params"]})
                    continue
                if not self._has_seat_or_override(session, "engineering"):
                    ack["reason"] = "wrong_seat" if self.held_seats(session) else "unowned"
                else:
                    ack.update(status="accepted", reason="engineering")
                    actions.append({"kind": "engineering", "session": session, "seq": msg["seq"],
                                    "action": msg["action"], "params": msg["params"]})
                continue

            if kind == "ops":
                if not self._has_seat_or_override(session, "ops"):
                    ack["reason"] = "wrong_seat" if self.held_seats(session) else "unowned"
                else:
                    ack.update(status="accepted", reason="ops")
                    actions.append({"kind": "ops", "session": session, "seq": msg["seq"],
                                    "action": msg["action"], "params": msg["params"]})
                continue

            if kind == "command":
                req_seat = self._effective_seat("command")
                if self.seats.get(req_seat) != session:
                    ack["reason"] = "wrong_seat" if self.held_seats(session) else "unowned"
                else:
                    ack.update(status="accepted", reason="command")
                    actions.append({"kind": "command", "session": session, "seq": msg["seq"],
                                    "action": msg["action"], "params": msg["params"]})
                continue

            if kind == "watch_officer":
                ok_wo, err_wo = self.can_configure_watch(session, msg["seat"])
                if not ok_wo:
                    ack["reason"] = err_wo
                else:
                    ack.update(status="accepted", reason="watch_officer")
                    actions.append({"kind": "watch_officer", "session": session, "seq": msg["seq"],
                                    "seat": str(msg["seat"]).lower(), "enabled": bool(msg["enabled"]),
                                    "doctrine": str(msg["doctrine"]).upper()})
                continue

            if kind == "c2_order":
                cmd_holder = self.seats.get("command")
                allowed = (cmd_holder == session) if cmd_holder is not None else (self.seats.get("helm") == session)
                if not allowed:
                    ack["reason"] = "wrong_seat" if self.held_seats(session) else "unowned"
                else:
                    ack.update(status="accepted", reason="c2_order")
                    payload = {
                        k: msg[k] for k in ("target_ship", "kind", "position_m", "target_id", "radius_m", "tot_s")
                        if k in msg
                    }
                    actions.append({
                        "kind": "c2_order", "session": session, "seq": msg["seq"],
                        "seat": "command" if cmd_holder == session else "helm", "payload": payload,
                    })
                continue

            if kind == "c2_response":
                held = self.held_seats(session)
                allowed_seat = next((s for s in ("helm", "ops", "command") if s in held), None)
                if allowed_seat is None:
                    ack["reason"] = "wrong_seat" if held else "unowned"
                else:
                    ack.update(status="accepted", reason="c2_response")
                    actions.append({
                        "kind": "c2_response", "session": session, "seq": msg["seq"],
                        "seat": allowed_seat, "order_id": msg["order_id"], "decision": msg["decision"],
                    })
                continue

            if kind == "hail_reply":
                held = self.held_seats(session)
                allowed_seat = next((s for s in ("command", "ops", "helm") if s in held), None)
                if allowed_seat is None:
                    ack["reason"] = "wrong_seat" if held else "unowned"
                else:
                    ack.update(status="accepted", reason="hail_reply")
                    actions.append({
                        "kind": "hail_reply", "session": session, "seq": msg["seq"],
                        "seat": allowed_seat, "hail_id": msg["hail_id"], "choice": msg["choice"],
                    })
                continue

            if kind == "lobby_ready":
                ack.update(status="accepted", reason="lobby_ready")
                actions.append({"kind": "lobby_ready", "session": session, "seq": msg["seq"], "ready": bool(msg["ready"])})
                continue

            if kind == "tactical":
                self._queue_tactical(session, msg, ack, actions)
                continue

            if kind == "shakedown":
                ack.update(status="accepted", reason="shakedown")
                actions.append({
                    "kind": "shakedown", "session": session, "seq": msg["seq"],
                    "action": str(msg["action"]), "mode": msg.get("mode"),
                })
                continue

            if kind == "alert_ack":
                if not self.held_seats(session):
                    ack["reason"] = "unowned"
                else:
                    ack.update(status="accepted", reason="alert_ack")
                    actions.append({"kind": "alert_ack", "session": session, "seq": msg["seq"], "target": msg["target"]})
                continue

            if kind == "cic_pin":
                held = self.held_seats(session)
                if not held:
                    ack["reason"] = "unowned"
                else:
                    ack.update(status="accepted", reason="cic_pin")
                    payload = {
                        k: msg[k] for k in ("action", "pin_id", "kind", "label", "target_id", "position_m")
                        if k in msg
                    }
                    actions.append({
                        "kind": "cic_pin", "session": session, "seq": msg["seq"],
                        "seat": held[0], "payload": payload,
                    })
                continue

            if kind == "eng_policy":
                if not self.can_set_eng_policy(session):
                    ack["reason"] = "wrong_seat" if self.held_seats(session) else "unowned"
                else:
                    seat = "engineering" if self.seats.get("engineering") == session else "helm"
                    ack.update(status="accepted", reason="eng_policy")
                    actions.append({"kind": "eng_policy", "session": session, "seq": msg["seq"],
                                    "seat": seat, "policy": msg["policy"]})
                continue

            if kind == "chat":
                held = self.held_seats(session)
                seat = held[0] if held else "observer"
                ack.update(status="accepted", reason="chat")
                actions.append({"kind": "chat", "session": session, "seq": msg["seq"],
                                "seat": seat, "text": msg["text"].strip()})
                continue

            if kind == "phrase_draft":
                ack.update(status="accepted", reason="phrase_draft")
                actions.append({"kind": "phrase_draft", "session": session, "seq": msg["seq"],
                                "line": msg["line"].strip()})
                continue

            if kind == "phrase_confirm":
                ack.update(status="accepted", reason="phrase_confirm")
                actions.append({"kind": "phrase_confirm", "session": session, "seq": msg["seq"],
                                "draft_id": msg["draft_id"], "accept": bool(msg["accept"])})
                continue

            if kind == "service":
                if not self.can_set_eng_policy(session):
                    ack["reason"] = "wrong_seat" if self.held_seats(session) else "unowned"
                else:
                    seat = "engineering" if self.seats.get("engineering") == session else "helm"
                    ack.update(status="accepted", reason="service")
                    actions.append({"kind": "service", "session": session, "seq": msg["seq"],
                                    "seat": seat, "action": msg["action"], "params": msg["params"]})
                continue

            if kind == "sector_save":
                if not self.held_seats(session):
                    ack["reason"] = "unowned"
                else:
                    ack.update(status="accepted", reason="sector_save")
                    actions.append({"kind": "sector_save", "session": session, "seq": msg["seq"]})
                continue

            if kind == "loadout":
                if not self.can_set_eng_policy(session):
                    ack["reason"] = "wrong_seat" if self.held_seats(session) else "unowned"
                else:
                    seat = "engineering" if self.seats.get("engineering") == session else "helm"
                    ack.update(status="accepted", reason="loadout")
                    actions.append({"kind": "loadout", "session": session, "seq": msg["seq"],
                                    "seat": seat, "loadout_id": msg["loadout_id"]})
                continue

            if kind == "tether" and msg.get("action") in ("reel", "payout", "hold"):
                if self.seats.get("helm") != session and not self._has_seat_or_override(session, "engineering"):
                    ack["reason"] = "wrong_seat" if self.held_seats(session) else "unowned"
                else:
                    seat = "engineering" if self.seats.get("engineering") == session else "helm"
                    ack.update(status="accepted", reason="tether")
                    actions.append({"kind": "tether", "session": session, "seq": msg["seq"],
                                    "seat": seat, "action": msg["action"], "target_id": msg["target_id"]})
                continue

            # Helm-scoped flight, assist, and docking commands
            if self.seats.get("helm") != session:
                ack["reason"] = "wrong_seat" if self.held_seats(session) else "unowned"
            elif kind in ("dock_latch", "undock", "fire"):
                ack.update(status="accepted", reason=kind)
                actions.append({"kind": kind, "session": session, "seq": msg["seq"]})
            elif kind == "cruise_skip":
                ack.update(status="accepted", reason="cruise_skip")
                actions.append({"kind": "cruise_skip", "session": session, "seq": msg["seq"], "rate": int(msg["rate"])})
            elif kind == "select_berth":
                ack.update(status="accepted", reason="select_berth")
                actions.append({"kind": "select_berth", "session": session, "seq": msg["seq"], "berth_id": msg["berth_id"]})
            elif kind == "contract":
                ack.update(status="accepted", reason="contract")
                actions.append({"kind": "contract", "session": session, "seq": msg["seq"], "contract_id": msg["contract_id"]})
            elif kind == "theater_jump":
                ack.update(status="accepted", reason="theater_jump")
                actions.append({"kind": "theater_jump", "session": session, "seq": msg["seq"], "sector_id": msg["sector_id"]})
            elif kind == "sas":
                ack.update(status="accepted", reason="sas")
                actions.append({"kind": "sas", "session": session, "seq": msg["seq"], "enabled": bool(msg["enabled"])})
            elif kind == "tether":
                ack.update(status="accepted", reason="tether")
                actions.append({"kind": "tether", "session": session, "seq": msg["seq"],
                                "action": msg["action"], "target_id": msg["target_id"]})
            else:
                helm_batch.append((msg, ack))

        self._resolve_helm_batch(tick, helm_batch, expired, event, actions, docked_latched)
        return acks, events, actions

    def _resolve_seat_cmd(self, tick, session, msg, ack, helm_batch, vacate_seat, event, actions, expired):
        kind = msg["type"]
        seat = msg["seat"]
        if seat not in self.seats:
            ack["reason"] = "unknown_seat"
            return

        if kind == "claim":
            if self.seats[seat] is not None:
                ack["reason"] = "occupied"
            elif not self.solo_mode and self.held_seats(session):
                ack["reason"] = "already_seated"
            else:
                self.grants[seat] += 1
                self.seats[seat] = session
                if seat in self.command_overrides:
                    self.command_overrides[seat] = False
                if seat == "helm":
                    self.latch(tick, "cut")
                    self.last_applied_seq = msg["seq"]
                elif seat == "engineering":
                    actions.append({"kind": "eng_claimed", "session": session})
                actions.append({"kind": "seat_claimed", "seat": seat, "session": session})
                ack.update(status="accepted", reason="claimed")
                event("claimed", session=session, seat=seat)
        elif kind == "switch_seat":
            if not self.solo_mode:
                ack["reason"] = "crew_mode_no_switch"
            elif self.seats[seat] is not None and self.seats[seat] != session:
                ack["reason"] = "occupied"
            else:
                for old_seat in list(self.held_seats(session)):
                    if old_seat != seat:
                        vacate_seat(old_seat, "released")
                self.grants[seat] += 1
                self.seats[seat] = session
                if seat in self.command_overrides:
                    self.command_overrides[seat] = False
                if seat == "helm":
                    self.latch(tick, "cut")
                    self.last_applied_seq = msg["seq"]
                elif seat == "engineering":
                    actions.append({"kind": "eng_claimed", "session": session})
                actions.append({"kind": "seat_claimed", "seat": seat, "session": session})
                ack.update(status="accepted", reason="claimed")
                event("claimed", session=session, seat=seat)
        elif kind == "release":
            if self.seats[seat] != session:
                ack["reason"] = "unowned"
            else:
                if seat == "helm":
                    self._resolve_helm_batch(tick, helm_batch, expired, event, actions, False)
                    for prev, reply in helm_batch:
                        if prev["type"] in ("input", "assist") and reply["status"] == "accepted":
                            reply.update(status="superseded", reason="released")
                    helm_batch.clear()
                vacate_seat(seat, "released", seq_override=msg["seq"])
                ack.update(status="accepted", reason="released")
        elif kind == "handoff_offer":
            if self.seats[seat] != session:
                ack["reason"] = "unowned"
            else:
                self.handoff_offers[seat] = (session, msg["to_session"])
                ack.update(status="accepted", reason="handoff_offered")
                event("handoff_offered", session=session, seat=seat, extra={"to_session": msg["to_session"]})
        elif kind == "handoff_accept":
            offer = self.handoff_offers.get(seat)
            if not offer or offer[1] != session or self.seats[seat] != offer[0]:
                ack["reason"] = "no_handoff_offer"
            elif not self.solo_mode and self.held_seats(session):
                ack["reason"] = "already_seated"
            else:
                self.handoff_offers.pop(seat, None)
                self.grants[seat] += 1
                self.seats[seat] = session
                if seat in self.command_overrides:
                    self.command_overrides[seat] = False
                if seat == "helm":
                    self.latch(tick, "cut")
                    self.last_applied_seq = msg["seq"]
                    actions.append({"kind": "abort_assist", "reason": "handoff"})
                elif seat == "engineering":
                    actions.append({"kind": "eng_claimed", "session": session})
                actions.append({"kind": "seat_claimed", "seat": seat, "session": session})
                ack.update(status="accepted", reason="handoff_accepted")
                event("handoff_accepted", session=session, seat=seat)

    def _resolve_shipos(self, tick, session, msg, ack, helm_batch, vacate_seat, event, acks, actions, expired, docked_latched):
        try:
            cmd_kind, params, req_seat = parse_line(msg["line"])
        except ValueError as err:
            ack["reason"] = str(err)
            return

        if cmd_kind in ("help", "status", "alerts", "theater"):
            ack.update(status="accepted", reason="shipos")
            actions.append({"kind": f"shipos_{cmd_kind}", "session": session, "seq": msg["seq"]})
            return

        if cmd_kind == "ack":
            if not self.held_seats(session):
                ack["reason"] = "unowned"
            else:
                ack.update(status="accepted", reason="alert_ack")
                actions.append({"kind": "alert_ack", "session": session, "seq": msg["seq"], "target": params["target"]})
            return

        if cmd_kind in ("claim", "release", "switch_seat"):
            synth = dict(msg, type=cmd_kind, seat=params["seat"])
            self._resolve_seat_cmd(tick, session, synth, ack, helm_batch, vacate_seat, event, actions, expired)
            return

        if cmd_kind == "chat":
            held = self.held_seats(session)
            seat = held[0] if held else "observer"
            ack.update(status="accepted", reason="chat")
            actions.append({"kind": "chat", "session": session, "seq": msg["seq"],
                            "seat": seat, "text": params["text"]})
            return

        if cmd_kind == "eng_policy":
            if not self.can_set_eng_policy(session):
                ack["reason"] = "wrong_seat" if self.held_seats(session) else "unowned"
            else:
                seat = "engineering" if self.seats.get("engineering") == session else "helm"
                ack.update(status="accepted", reason="eng_policy")
                actions.append({"kind": "eng_policy", "session": session, "seq": msg["seq"],
                                "seat": seat, "policy": params["policy"]})
            return

        if cmd_kind == "phrase_draft":
            ack.update(status="accepted", reason="phrase_draft")
            actions.append({"kind": "phrase_draft", "session": session, "seq": msg["seq"],
                            "line": params["line"], "use_nl": bool(params.get("use_nl", False))})
            return

        if cmd_kind == "phrase_confirm":
            ack.update(status="accepted", reason="phrase_confirm")
            actions.append({"kind": "phrase_confirm", "session": session, "seq": msg["seq"],
                            "draft_id": None, "accept": bool(params["accept"])})
            return

        if cmd_kind == "service":
            if not self.can_set_eng_policy(session):
                ack["reason"] = "wrong_seat" if self.held_seats(session) else "unowned"
            else:
                seat = "engineering" if self.seats.get("engineering") == session else "helm"
                ack.update(status="accepted", reason="service")
                actions.append({"kind": "service", "session": session, "seq": msg["seq"],
                                "seat": seat, "action": params["action"], "params": params["params"]})
            return

        if cmd_kind == "sector_save":
            if not self.held_seats(session):
                ack["reason"] = "unowned"
            else:
                ack.update(status="accepted", reason="sector_save")
                actions.append({"kind": "sector_save", "session": session, "seq": msg["seq"]})
            return

        if cmd_kind == "loadout":
            if not self.can_set_eng_policy(session):
                ack["reason"] = "wrong_seat" if self.held_seats(session) else "unowned"
            else:
                seat = "engineering" if self.seats.get("engineering") == session else "helm"
                ack.update(status="accepted", reason="loadout")
                actions.append({"kind": "loadout", "session": session, "seq": msg["seq"],
                                "seat": seat, "loadout_id": params["loadout_id"]})
            return

        if cmd_kind == "engineering" and params.get("action") in ("inject_juice", "bridge_shutter", "cam_wall_mode"):
            if not self.held_seats(session):
                ack["reason"] = "unowned"
            else:
                ack.update(status="accepted", reason="engineering")
                actions.append({"kind": "engineering", "session": session, "seq": msg["seq"], **params})
            return

        if cmd_kind == "watch_officer":
            ok_wo, err_wo = self.can_configure_watch(session, params["seat"])
            if not ok_wo:
                ack["reason"] = err_wo
            else:
                ack.update(status="accepted", reason="watch_officer")
                actions.append({"kind": "watch_officer", "session": session, "seq": msg["seq"], **params})
            return

        if cmd_kind == "c2_order":
            cmd_holder = self.seats.get("command")
            allowed = (cmd_holder == session) if cmd_holder is not None else (self.seats.get("helm") == session)
            if not allowed:
                ack["reason"] = "wrong_seat" if self.held_seats(session) else "unowned"
            else:
                ack.update(status="accepted", reason="c2_order")
                actions.append({
                    "kind": "c2_order", "session": session, "seq": msg["seq"],
                    "seat": "command" if cmd_holder == session else "helm", "payload": params,
                })
            return

        if cmd_kind == "c2_response":
            held = self.held_seats(session)
            allowed_seat = next((s for s in ("helm", "ops", "command") if s in held), None)
            if allowed_seat is None:
                ack["reason"] = "wrong_seat" if held else "unowned"
            else:
                ack.update(status="accepted", reason="c2_response")
                actions.append({"kind": "c2_response", "session": session, "seq": msg["seq"], "seat": allowed_seat, **params})
            return

        if cmd_kind == "hail_reply":
            held = self.held_seats(session)
            allowed_seat = next((s for s in ("command", "ops", "helm") if s in held), None)
            if allowed_seat is None:
                ack["reason"] = "wrong_seat" if held else "unowned"
            else:
                ack.update(status="accepted", reason="hail_reply")
                actions.append({"kind": "hail_reply", "session": session, "seq": msg["seq"], "seat": allowed_seat, **params})
            return

        if cmd_kind == "tactical":
            self._queue_tactical(session, dict(msg, **params), ack, actions)
            return

        if cmd_kind == "tactical_status":
            ack.update(status="accepted", reason="shipos")
            actions.append({"kind": "tactical_status", "session": session, "seq": msg["seq"]})
            return

        if cmd_kind == "shakedown":
            ack.update(status="accepted", reason="shakedown")
            actions.append({"kind": "shakedown", "session": session, "seq": msg["seq"], **params})
            return

        if cmd_kind == "cic_pin":
            held = self.held_seats(session)
            if not held:
                ack["reason"] = "unowned"
            else:
                ack.update(status="accepted", reason="cic_pin")
                actions.append({
                    "kind": "cic_pin", "session": session, "seq": msg["seq"],
                    "seat": held[0], "payload": dict(params),
                })
            return

        if cmd_kind == "tether" and params.get("action") in ("reel", "payout", "hold"):
            if self.seats.get("helm") != session and not self._has_seat_or_override(session, "engineering"):
                ack["reason"] = "wrong_seat" if self.held_seats(session) else "unowned"
            else:
                seat = "engineering" if self.seats.get("engineering") == session else "helm"
                ack.update(status="accepted", reason="tether")
                actions.append({"kind": "tether", "session": session, "seq": msg["seq"], "seat": seat, **params})
            return

        if req_seat in ("engineering", "ops") and self._has_seat_or_override(session, req_seat):
            if cmd_kind == "service":
                ack.update(status="accepted", reason="service")
                actions.append({"kind": "service", "session": session, "seq": msg["seq"],
                                "seat": req_seat, "action": params["action"], "params": params["params"]})
                return
            if cmd_kind == "loadout":
                ack.update(status="accepted", reason="loadout")
                actions.append({"kind": "loadout", "session": session, "seq": msg["seq"],
                                "seat": req_seat, "loadout_id": params["loadout_id"]})
                return
            if cmd_kind in ("engineering", "ops"):
                ack.update(status="accepted", reason=cmd_kind)
                actions.append({"kind": cmd_kind, "session": session, "seq": msg["seq"], **params})
                return

        eff_seat = self._effective_seat(req_seat)
        if self.seats.get(eff_seat) != session:
            ack["reason"] = "wrong_seat" if self.held_seats(session) else "unowned"
            return

        if cmd_kind == "cut":
            helm_batch.append((dict(msg, type="cut"), ack))
        elif cmd_kind == "arm_neutral":
            synth = dict(msg, type="arm", throttle=0.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])
            helm_batch.append((synth, ack))
        elif cmd_kind in ("assist", "abort_assist", "set_heading", "plot_course"):
            synth = dict(msg, type=cmd_kind, **params)
            helm_batch.append((synth, ack))
        elif cmd_kind == "plot_course_exec":
            if docked_latched:
                ack["reason"] = "docked_latched"
            elif not self.armed:
                ack["reason"] = "cut"
            else:
                self.last_applied_seq = msg["seq"]
                self.last_refresh_tick = tick
                ack.update(status="accepted", reason="plot_course_exec")
                actions.append({"kind": "plot_course_exec", "session": session, "seq": msg["seq"]})
        elif cmd_kind in ("plot_course_addwpt", "plot_course_avoid", "plot_course_clearwpt"):
            self.last_applied_seq = msg["seq"]
            ack.update(status="accepted", reason=cmd_kind)
            actions.append({"kind": cmd_kind, "session": session, "seq": msg["seq"], **params})
        elif cmd_kind in ("dock_latch", "undock", "fire"):
            ack.update(status="accepted", reason=cmd_kind)
            actions.append({"kind": cmd_kind, "session": session, "seq": msg["seq"]})
        elif cmd_kind in ("cruise_skip", "select_berth", "contract", "theater_jump"):
            ack.update(status="accepted", reason=cmd_kind)
            actions.append({"kind": cmd_kind, "session": session, "seq": msg["seq"], **params})
        elif cmd_kind in ("sas", "tether"):
            ack.update(status="accepted", reason=cmd_kind)
            actions.append({"kind": cmd_kind, "session": session, "seq": msg["seq"], **params})
        elif cmd_kind == "engineering":
            ack.update(status="accepted", reason="engineering")
            actions.append({"kind": "engineering", "session": session, "seq": msg["seq"], **params})
        elif cmd_kind == "ops":
            ack.update(status="accepted", reason="ops")
            actions.append({"kind": "ops", "session": session, "seq": msg["seq"], **params})
        elif cmd_kind == "command":
            ack.update(status="accepted", reason="command")
            actions.append({"kind": "command", "session": session, "seq": msg["seq"], **params})

    def _resolve_helm_batch(self, tick, batch, expired, event, actions, docked_latched):
        cuts = [msg for msg, _ in batch if msg["type"] == "cut"]
        if cuts:
            for msg, ack in batch:
                if msg["type"] == "cut":
                    ack.update(status="accepted", reason="cut")
                    self.last_applied_seq = msg["seq"]
                else:
                    ack.update(status="superseded", reason="cut")
            self.latch(tick, "cut")
            actions.append({"kind": "abort_assist", "reason": "cut"})
            event("cut", session=self.owner, seat="helm")
            return

        candidate = None
        saw_non_neutral_input = False
        arm_conflict = any(msg["type"] == "input" and not neutral(msg) for msg, _ in batch)
        for msg, ack in batch:
            kind = msg["type"]
            if kind == "plot_course" and not msg["execute"]:
                self.last_applied_seq = msg["seq"]
                ack.update(status="accepted", reason="plot_course")
                actions.append({
                    "kind": "plot_course", "session": self.owner, "seq": msg["seq"],
                    "destination": msg["destination"], "target_id": msg["target_id"],
                    "via": msg.get("via"),
                    "max_throttle": float(msg["max_throttle"]),
                    "arrival_mode": str(msg["arrival_mode"]).upper(),
                    "execute": False,
                })
                continue
            if expired:
                ack["reason"] = "expired"
            elif msg["seen_tick"] < self.barrier_tick or self.barrier_tick == tick:
                ack["reason"] = "before_barrier"
            elif kind == "arm":
                if docked_latched:
                    ack["reason"] = "docked_latched"
                elif self.armed:
                    ack["reason"] = "already_armed"
                elif arm_conflict or not neutral(msg):
                    ack["reason"] = "nonneutral"
                elif self.neutral_tick is None or self.neutral_tick >= tick:
                    ack["reason"] = "neutral_required"
                else:
                    self.armed = True
                    self.barrier_tick = self.last_refresh_tick = tick
                    self.neutral_tick = None
                    self.last_applied_seq = msg["seq"]
                    self.reason = ""
                    ack.update(status="accepted", reason="armed")
                    event("armed", session=self.owner, seat="helm")
            elif kind == "assist":
                if docked_latched:
                    ack["reason"] = "docked_latched"
                elif not self.armed:
                    ack["reason"] = "cut"
                else:
                    self.last_applied_seq = msg["seq"]
                    self.last_refresh_tick = tick
                    ack.update(status="accepted", reason="assist")
                    act_a = {"kind": "assist", "session": self.owner, "mode": msg["mode"], "target_id": msg["target_id"], "seq": msg["seq"]}
                    if msg.get("countdown_s") is not None:
                        act_a["countdown_s"] = float(msg["countdown_s"])
                    actions.append(act_a)
            elif kind == "set_heading":
                if docked_latched:
                    ack["reason"] = "docked_latched"
                elif not self.armed:
                    ack["reason"] = "cut"
                else:
                    self.last_applied_seq = msg["seq"]
                    self.last_refresh_tick = tick
                    ack.update(status="accepted", reason="set_heading")
                    actions.append({
                        "kind": "set_heading", "session": self.owner, "seq": msg["seq"],
                        "heading_deg": float(msg["heading_deg"]),
                        "pitch_deg": float(msg["pitch_deg"]),
                        "roll_deg": float(msg["roll_deg"]),
                    })
            elif kind == "plot_course":
                if docked_latched:
                    ack["reason"] = "docked_latched"
                elif not self.armed:
                    ack["reason"] = "cut"
                else:
                    self.last_applied_seq = msg["seq"]
                    self.last_refresh_tick = tick
                    ack.update(status="accepted", reason="plot_course")
                    actions.append({
                        "kind": "plot_course", "session": self.owner, "seq": msg["seq"],
                        "destination": msg["destination"], "target_id": msg["target_id"],
                        "via": msg.get("via"),
                        "max_throttle": float(msg["max_throttle"]),
                        "arrival_mode": str(msg["arrival_mode"]).upper(),
                        "execute": True,
                    })
            elif kind == "abort_assist":
                self.last_applied_seq = msg["seq"]
                ack.update(status="accepted", reason="abort_assist")
                actions.append({"kind": "abort_assist", "reason": "manual_abort"})
            elif not self.armed and not neutral(msg):
                if candidate:
                    candidate[1].update(status="superseded", reason="newer_input")
                    candidate = None
                self.neutral_tick = None
                ack["reason"] = "docked_latched" if docked_latched else "cut"
            else:
                if docked_latched and not neutral(msg):
                    ack["reason"] = "docked_latched"
                    continue
                if self.armed and not neutral(msg):
                    saw_non_neutral_input = True
                if candidate:
                    candidate[1].update(status="superseded", reason="newer_input")
                candidate = (msg, ack)

        if candidate:
            msg, ack = candidate
            if self.barrier_tick == tick:
                ack["reason"] = "before_barrier"
                return
            self.last_applied_seq = msg["seq"]
            ack.update(status="accepted", reason="input" if self.armed else "neutral")
            if self.armed:
                self.throttle = msg["throttle"]
                self.translation = bounded(msg["translation"])
                self.rate = bounded(msg["rate"])
                self.last_refresh_tick = tick
                if saw_non_neutral_input or not neutral(msg):
                    self.tick_had_manual_input = True
                    actions.append({"kind": "manual_input_takeover"})
            else:
                self.neutral_tick = tick
