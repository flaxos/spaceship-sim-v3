"""Dedicated Tactical Lesson: one station, slow scripted course, progressive systems."""
from .base import Card, Operation
from ..motion import ZERO, add, clamp, norm, normalize, rotate, scale, sub


class TacticalLesson(Operation):
    """Progressive single-seat Tactical lesson using real sensors, PDC, capacitor, CM, and threats."""

    steps = 6

    def __init__(self, world):
        super().__init__(world)
        self.results = {
            "watched_picture": False,
            "probed_flare": False,
            "identified_drone": False,
            "armed_defence": False,
            "threat_handled": False,
            "resolution_method": "",
            "retries": 0,
            "passes_run": 0,
            "shots_fired": 0,
            "decoys_fired": 0,
        }
        self.active_threat_id = ""
        self.threat_state = "NONE"  # NONE | ARMED | INBOUND | INTERCEPTED | DECOYED | MISSED
        self.last_correction = ""
        ship = world.ships[self.active_ship]
        self._engage_scripted_course(world, ship)
        self.note(world, "Automated Helm holds 8 m/s on the range corridor. Claim Tactical watch to begin.")

    def _engage_scripted_course(self, world, ship):
        """Maintain a steady low-throttle scripted range transit without user Helm claims."""
        end_beacon = world._find_contact("range_end")
        dest = tuple(float(x) for x in end_beacon["position_m"]) if end_beacon else (6000.0, 0.0, 0.0)
        if norm(sub(dest, ship.motion.position)) <= 450.0:
            dest = (0.0, 0.0, 0.0)
            target_id = None
        else:
            target_id = "range_end"
        tr = ship.tracks.get(target_id) if target_id else None
        plan = ship.assist.compute_course_plan(
            ship.motion, ship.systems,
            destination_m=list(dest),
            target_id=target_id,
            target_state=tr,
            max_throttle=0.015,
            arrival_mode="FLYBY",
            gravity_sources=world.gravity_sources,
            dt=1.0 / 60.0,
        )
        ship.assist.stage_course(plan, execute=True)

    def _drone_track(self, ship):
        return ship.tracks.get("drone_target_alpha") or {}

    def _track_label(self, tr):
        if not tr:
            return "No track"
        if tr.get("occluded"):
            return "Occluded"
        if tr.get("bearing_only"):
            return "Bearing only (no range)"
        lq = str(tr.get("lock_quality", "COARSE")).upper()
        if lq == "LOCKED":
            return "Solid track"
        return lq.capitalize()

    def _spawn_training_threat(self, world, ship, events):
        drone = world._find_contact("drone_target_alpha")
        src_pos = tuple(drone["position_m"]) if drone else add(ship.motion.position, (2200.0, -320.0, 80.0))
        rel_dir = normalize(sub(ship.motion.position, src_pos), fallback=(-1.0, 0.0, 0.0))
        world.salvo_seq += 1
        self.results["passes_run"] += 1
        tid = f"sim_threat_{self.results['passes_run']}"
        self.active_threat_id = tid
        self.threat_state = "INBOUND"
        salvo = {
            "id": tid,
            "kind": "missile",
            "variant": "training",
            "guided": True,
            "pdc_hp": 1,
            "cm_spoof_radius_m": 380.0,
            "arm_ticks": 30,
            "max_closing": 220.0,
            "max_accel": 24.0,
            "damage": 0.0,
            "owner_ship": "drone_target_alpha",
            "target_id": ship.ship_id,
            "position_m": [round(x, 2) for x in src_pos],
            "velocity_mps": [round(x, 2) for x in add(ship.motion.velocity, scale(rel_dir, 180.0))],
            "ttl": 1200,
            "active": True,
        }
        ship.salvos.append(salvo)
        ship.add_alert(world.tick, "WARNING", "incoming_salvo", f"Training threat {tid.upper()} inbound from Drone Alpha (~220 m/s)")
        events.append(ship.event(world.tick, "incoming_salvo", extra={"salvo_id": tid, "source": "drone_target_alpha"}))
        return tid

    def metrics(self, world, ship):
        spd = norm(ship.motion.velocity)
        drone_tr = self._drone_track(ship)
        ping_s = ship.sensors.ping_active_ticks / 60.0
        sensor_str = f"{ship.sensors.mode.title()}" + (f" · LIDAR sweep {ping_s:.1f}s" if ping_s > 0.0 else "")
        fc_txt = f"{ship.fc_state.title()}" if ship.fc_target_id == "drone_target_alpha" else "Unlocked"
        cap = ship.systems.pd_capacitor_mj
        cap_max = ship.systems.pd_capacitor_max_mj
        pdc_str = f"{ship.pdc.mode.title()} · {ship.systems.pd_ammo} rds"
        out = [
            ("Auto-Helm", f"On range course · {spd:.1f} m/s"),
            ("Sensors", sensor_str),
            ("Drone Alpha", f"{self._track_label(drone_tr)} · FC {fc_txt}"),
            ("40mm PDC", f"{pdc_str} · {cap:.1f}/{cap_max:.1f} MJ"),
            ("Decoys", f"{ship.systems.cm_ammo} / {ship.systems.cm_ammo_cap}"),
        ]
        active = [s for s in ship.salvos if s.get("active", True)]
        if active:
            s0 = active[0]
            rng = norm(sub(tuple(s0["position_m"]), ship.motion.position))
            rel_v = norm(sub(tuple(s0["velocity_mps"]), ship.motion.velocity))
            tti = rng / max(1.0, rel_v)
            out.append(("Inbound", f"{s0['id'].upper()} · {rng:.0f} m (impact in {tti:.1f} s)"))
        return out

    def describe(self, world, ship):
        drone_tr = self._drone_track(ship)
        drone_lbl = self._track_label(drone_tr)
        cap = ship.systems.pd_capacitor_mj
        cap_max = ship.systems.pd_capacitor_max_mj
        retry_note = f"\nCorrection: {self.last_correction}" if self.last_correction else ""

        if self.index == 1:
            return Card(
                "CIC watch handover",
                "Meridian is cruising at 8 m/s on an automated range course. Drag Left-Mouse to orbit the 3D CIC space, Right-Mouse to pan, Wheel to zoom, and press R to recenter on Meridian.",
                "LOOK AT: Own ship in the 3D CIC overview, top watch ribbon, and contact groups on the left.\n"
                "DO: Click Claim Tactical (if open), try orbiting the CIC view, then select Check in for Tactical watch.\n"
                "CONFIRM: Watch status reads Your watch and the Contact Picture drill opens.",
                (("check_in", "Check in for Tactical watch"),),
            )
        if self.index == 2:
            flare_note = " An unconfirmed distant heat flare also flashes beyond tracking range — broad bearing only, no ID or distance." if ship.sensors.flares else ""
            return Card(
                "Contact picture",
                f"Inspect the confirmed tracks in CIC. Range End is a fixed buoy, Shadow Probe 01 sits below the reference plane, Freighter Vesper is cruising alongside, and Drone Alpha is a faint uncertain return.{flare_note}",
                "LOOK AT: Contact shapes, elevation stems, velocity arrows, and the right-hand Contact Inspector.\n"
                "DO: Click contacts in 3D or the list to inspect them, then report the moving corridor vessel (Freighter Vesper).\n"
                "CONFIRM: Correct identification opens Target Sensor Lock; picking a buoy gives guidance to retry." + retry_note,
                (
                    ("pick_vesper", "Report Freighter Vesper (moving corridor ship)"),
                    ("pick_relay", "Report Range End (navigation buoy)"),
                ),
            )
        if self.index == 3:
            ping_s = ship.sensors.ping_active_ticks / 60.0
            if self.pending:
                return Card(
                    "Uncertain returns & LIDAR",
                    "Active LIDAR sweep underway — resolving Drone Alpha's exact range, velocity vector, and fire-control solution.",
                    "Wait 1–2 seconds as radar converts the uncertain passive return into a solid track.",
                    (),
                )
            if drone_tr.get("lock_quality") == "LOCKED" and ship.fc_target_id == "drone_target_alpha" and ship.fc_state == "LOCKED":
                return Card(
                    "Uncertain returns & LIDAR",
                    f"Drone Alpha is now locked cleanly on radar ({drone_tr.get('range_m', 0.0):.0f} m, hull Scout).",
                    "LOOK AT: Drone Alpha readout now showing Solid track, range, and why the picture updated.\n"
                    "DO: Confirm locked target to inspect a lost track and check Defensive Status.",
                    (("confirm_lock", "Confirm Drone Alpha lock & continue"),),
                )
            return Card(
                "Uncertain returns & LIDAR",
                f"Drone Alpha runs cold thermally and currently shows '{drone_lbl}'. Passive sensors cannot lock its exact range or hull class yet — just like distant thermal flares beyond tracking range.",
                f"LOOK AT: Sensor mode ({ship.sensors.mode.title()}), Drone Alpha uncertainty ({drone_lbl}), and the distant amber Heat Flare cone.\n"
                f"DO: Pulse Active LIDAR (uses 1.0 MJ capacitor for a 3.0 s sweep; {cap:.1f} MJ ready) to resolve and lock Drone Alpha.\n"
                "CONFIRM: Track upgrades to Solid track and fire-control reaches Solid Lock." + retry_note,
                (
                    ("scan_and_lock", "Pulse LIDAR & lock Drone Alpha (1.0 MJ)"),
                    ("report_unverified", "Log Drone Alpha while still passive"),
                ),
            )
        if self.index == 4:
            pdc_mode = ship.pdc.mode.title()
            probe_tr = ship.tracks.get("shadow_probe_01") or {}
            probe_note = " Notice Shadow Probe 01 just went cold — its fading LAST KNOWN ghost stays frozen where last observed while the real hull keeps drifting unseen." if probe_tr.get("lost") else ""
            return Card(
                "Lost track & defensive status",
                f"Before the range target launches a simulated threat, review both the sensor change and Meridian's defences:{probe_note} 40mm PDCs are on {pdc_mode} (safe — won't auto-fire), capacitor holds {cap:.1f} / {cap_max:.1f} MJ, {ship.systems.pd_ammo} rounds and {ship.systems.cm_ammo} decoys loaded.",
                "LOOK AT: Shadow Probe 01's frozen LAST KNOWN marker in CIC, Recent Changes log, and 40mm PDC / capacitor status.\n"
                "DO: Arm 40mm PDC to Intercept so turrets automatically track inbound ordnance inside 900 m.\n"
                "CONFIRM: PDC Mode updates to Intercept and the Range Warning begins." + retry_note,
                (
                    ("arm_pdc_intercept", "Arm 40mm PDC to Intercept"),
                    ("stay_pdc_hold", "Keep 40mm PDC on Hold"),
                    ("weapons_free_now", "Set Weapons Free on all tracks"),
                ),
            )
        if self.index == 5:
            return Card(
                "Threat warning",
                "Range Safety alert: Drone Alpha is spinning up a harmless training seeker head (~220 m/s slow profile from ~2.2 km). Your 40mm PDCs are armed on Intercept.",
                "LOOK AT: Threat readiness metrics (PDC Intercept armed, capacitor MJ, Decoy count).\n"
                "DO: Acknowledge the range warning when ready to receive SIM THREAT 1.\n"
                "CONFIRM: The practice seeker launches and displays inbound range & time-to-impact." + retry_note,
                (("start_threat_pass", "Acknowledge warning & begin threat pass"),),
            )

        if self.threat_state == "MISSED":
            return Card(
                "Threat defense · retry",
                "The practice seeker crossed Meridian's minimum range unintercepted (no damage taken on the training round).",
                "LOOK AT: 40mm PDC mode and capacitor charge.\n"
                "DO: Re-arm PDC to Intercept and run another practice pass — no restart needed." + retry_note,
                (("retry_threat_pass", "Re-arm Intercept & retry threat pass"),),
            )

        active = [s for s in ship.salvos if s.get("active", True)]
        if active:
            rng = norm(sub(tuple(active[0]["position_m"]), ship.motion.position))
            rel_v = norm(sub(tuple(active[0]["velocity_mps"]), ship.motion.velocity))
            tti = rng / max(1.0, rel_v)
            rng_note = f"Currently {rng:.0f} m away (impact in ~{tti:.1f} s)."
        else:
            rng_note = "Evaluating intercept telemetry..."
        pd_mw = ship.systems.bus_mw("pd")
        rechg = ""
        if cap < 1.2:
            need_s = (1.2 - cap) / max(0.05, pd_mw) if pd_mw > 0.05 else 99.0
            rechg = f" Defence capacitor low ({cap:.1f} MJ) — recharging, burst ready in ~{need_s:.1f} s."
        return Card(
            "Threat defense",
            f"Simulated threat inbound! {rng_note}{rechg}",
            "LOOK AT: Inbound Threat range / impact timer, 40mm PDC status, and Decoy count.\n"
            "DO: Launch a Countermeasure decoy now to spoof its seeker, order a manual 40mm burst inside 900 m, or monitor automatic Intercept.\n"
            "CONFIRM: Activity log confirms Threat intercepted or Decoy spoofed." + retry_note,
            (
                ("launch_decoy", f"Launch Countermeasure decoy ({ship.systems.cm_ammo} ready)"),
                ("manual_pdc_burst", "Fire 40mm PDC burst (1.2 MJ)"),
                ("monitor_auto_pdc", "Let armed 40mm PDC auto-intercept (<= 900 m)"),
            ),
        )

    def choose(self, world, ship, action, events):
        self.last_correction = ""
        r = self.results

        if action == "check_in" and self.index == 1:
            self.advance(world, "Tactical watch active. Automated Helm continues steady range transit.")
            return None

        if self.index == 2:
            if action == "pick_vesper":
                r["watched_picture"] = True
                self.advance(world, "Contact picture confirmed: Freighter Vesper tracked cleanly with moving corridor vector.")
                return None
            self.results["retries"] += 1
            msg = "Range End is a stationary navigation buoy (0 m/s). Compare its fixed marker with Freighter Vesper's velocity vector and try again."
            self.last_correction = msg
            self.note(world, msg)
            return None

        if self.index == 3:
            drone_tr = self._drone_track(ship)
            if action == "confirm_lock" and drone_tr.get("lock_quality") == "LOCKED" and ship.fc_state == "LOCKED":
                r["identified_drone"] = True
                self._cold_soak_shadow_probe(world, ship, events)
                self.advance(world, "Drone Alpha locked on radar — Shadow Probe 01 went cold and holds its frozen last-known fix.")
                return None
            if action == "scan_and_lock":
                if ship.systems.pd_capacitor_mj < 1.0:
                    pd_mw = max(0.05, ship.systems.bus_mw("pd"))
                    ready_s = (1.0 - ship.systems.pd_capacitor_mj) / pd_mw
                    msg = f"LIDAR capacitor is recharging ({ship.systems.pd_capacitor_mj:.1f} MJ). Ready in {ready_s:.1f} s."
                    self.last_correction = msg
                    self.note(world, msg)
                    return None
                if ship.sensors.ping_cooldown_ticks > 0 and ship.sensors.ping_active_ticks == 0 and ship.sensors.mode != "ACTIVE":
                    ship.sensors.set_mode("ACTIVE")
                if ship.sensors.ping_cooldown_ticks == 0 and ship.sensors.ping_active_ticks == 0:
                    ship.systems.pd_capacitor_mj -= 1.0
                    ship.sensors.start_ping(180, 300)
                ship.refresh_tracks(world.tick, world.contacts, world.ships.values(), world.countermeasures, world.gravity_sources)
                err = ship.designate_target(world.tick, ship.pilot.seats.get("tactical"), "tactical", "drone_target_alpha", events, world)
                if err:
                    self.results["retries"] += 1
                    msg = f"Unable to designate Drone Alpha yet ({err.replace('_', ' ')}). Try pulsing LIDAR again."
                    self.last_correction = msg
                    self.note(world, msg)
                    return None
                self.defer(world, "scan_and_lock", 90, "Active LIDAR sweeping — acquiring fire-control lock on Drone Alpha...")
                return None
            self.results["retries"] += 1
            msg = f"Drone Alpha track is still {self._track_label(drone_tr)} on passive IR — pulse Active LIDAR first so radar locks range and hull identity."
            self.last_correction = msg
            self.note(world, msg)
            return None

        if self.index == 4:
            if action == "arm_pdc_intercept":
                ship.pdc.set_mode("INTERCEPT")
                if ship.policy.policy == "SILENT_COAST":
                    ship.policy.policy = "DEFEND_POINT"
                r["armed_defence"] = True
                self.advance(world, f"40mm PDC set to Intercept ({ship.systems.pd_ammo} rounds ready, {ship.systems.pd_capacitor_mj:.1f} MJ capacitor).")
                return None
            self.results["retries"] += 1
            if action == "weapons_free_now":
                msg = "Weapons Free authorizes offensive fire near civilian Freighter Vesper. Arm 40mm PDC to Intercept (defensive fire only) for this test."
            else:
                msg = "On Hold, 40mm turrets are safed and will not shoot inbound missiles. Switch PDC to Intercept before the range target launches."
            self.last_correction = msg
            self.note(world, msg)
            return None

        if self.index == 5 and action == "start_threat_pass":
            tid = self._spawn_training_threat(world, ship, events)
            self.advance(world, f"{tid.upper()} inbound from Drone Alpha (~220 m/s). Defend with PDC Intercept or a Countermeasure decoy.")
            return None

        if self.index == 6:
            if action == "retry_threat_pass" and self.threat_state == "MISSED":
                ship.pdc.set_mode("INTERCEPT")
                if ship.policy.policy == "SILENT_COAST":
                    ship.policy.policy = "DEFEND_POINT"
                tid = self._spawn_training_threat(world, ship, events)
                self.note(world, f"PDC Intercept re-armed. {tid.upper()} inbound on practice pass.")
                return None
            if action == "launch_decoy":
                if ship.systems.cm_ammo <= 0:
                    msg = "Countermeasure rack is empty — rely on 40mm PDC Intercept inside 900 m."
                    self.last_correction = msg
                    self.note(world, msg)
                    return None
                ship.systems.cm_ammo -= 1
                r["decoys_fired"] += 1
                world.cm_seq += 1
                lateral = rotate(ship.motion.q, (0.0, 1.0, 0.2))
                vel = add(ship.motion.velocity, scale(normalize(lateral), 14.0))
                world.countermeasures.append({
                    "id": f"cm_{world.cm_seq}",
                    "owner_ship": ship.ship_id,
                    "faction": ship.faction,
                    "position_m": list(ship.motion.position),
                    "velocity_mps": list(vel),
                    "ttl": 720,
                    "active": True,
                })
                events.append(ship.event(world.tick, "cm_launched", session=ship.pilot.seats.get("tactical"), seat="tactical",
                                         extra={"cm_ammo": ship.systems.cm_ammo}))
                self.note(world, f"Countermeasure decoy deployed ({ship.systems.cm_ammo} remaining). Watch decoy pull seeker off course.")
                return None
            if action == "manual_pdc_burst":
                if ship.policy.policy == "SILENT_COAST":
                    msg = "PDCs are inhibited while Silent Hold is active — switch Weapons Policy or use a Countermeasure decoy."
                    self.last_correction = msg
                    self.note(world, msg)
                    return None
                if ship.systems.pd_ammo < 2:
                    msg = "40mm PDC magazine is dry — launch a Countermeasure decoy [C] instead."
                    self.last_correction = msg
                    self.note(world, msg)
                    return None
                if ship.systems.pd_capacitor_mj < 1.2:
                    pd_mw = max(0.05, ship.systems.bus_mw("pd"))
                    ready_s = (1.2 - ship.systems.pd_capacitor_mj) / pd_mw
                    msg = f"Defence batteries are recharging ({ship.systems.pd_capacitor_mj:.1f} / 1.2 MJ). Ready in {ready_s:.1f} s."
                    self.last_correction = msg
                    self.note(world, msg)
                    return None
                active = [s for s in ship.salvos if s.get("active", True)]
                if active:
                    rng = norm(sub(tuple(active[0]["position_m"]), ship.motion.position))
                    if rng > 920.0:
                        self.results["retries"] += 1
                        msg = f"{active[0]['id'].upper()} is still {rng:.0f} m out — beyond effective 900 m 40mm range. Hold until <= 900 m or fire a decoy now."
                        self.last_correction = msg
                        self.note(world, msg)
                        return None
                ship.pdc.request_manual_burst(self.active_threat_id or None)
                r["shots_fired"] += 1
                self.note(world, "Manual 40mm PDC burst ordered — tracking inbound seeker.")
                return None
            if action == "monitor_auto_pdc":
                if ship.pdc.mode == "HOLD":
                    self.results["retries"] += 1
                    ship.pdc.set_mode("INTERCEPT")
                    msg = "40mm PDC was switched back to Hold — re-armed to Intercept now."
                    self.last_correction = msg
                    self.note(world, msg)
                else:
                    self.note(world, "Automatic 40mm Intercept armed — tracking seeker inside 900 m.")
                return None
        return "invalid_choice"

    def _cold_soak_shadow_probe(self, world, ship, events):
        """Shut down Shadow Probe 01's radiators so the authoritative SensorSuite drops it into a real frozen LAST KNOWN marker."""
        probe = world._find_contact("shadow_probe_01")
        if probe is not None and float(probe.get("emission", 1.0)) > 0.08:
            probe["emission"] = 0.04
            probe["base_emission"] = 0.04
            ship.refresh_tracks(world.tick, world.contacts, world.ships.values(), world.countermeasures, world.gravity_sources, events=events)

    def resolve(self, world, ship, action, events):
        if action == "scan_and_lock":
            ship.refresh_tracks(world.tick, world.contacts, world.ships.values(), world.countermeasures, world.gravity_sources, events=events)
            if ship.fc_target_id == "drone_target_alpha" and ship.fc_progress < 1.0:
                ship.fc_progress = 1.0
                ship.fc_state = "LOCKED"
            self.results["identified_drone"] = True
            self._cold_soak_shadow_probe(world, ship, events)
            self.advance(world, "LIDAR sweep complete: Drone Alpha locked. Shadow Probe 01 went cold — holding frozen last-known fix.")

    def coach_card(self, world, ship):
        """Low-text, large-type top-center Coach Strip + visual spotlight target for Lesson 2A."""
        has_watch = ship.pilot.seats.get("tactical") is not None
        if self.outcome == "QUALIFIED":
            return {
                "lesson_id": "tactical_lesson_01",
                "step": self.steps,
                "total": self.steps,
                "headline": "LESSON 2A COMPLETE · SENSORS & DEFENCES QUALIFIED",
                "body": "You mastered CIC camera control, recon probes, LIDAR locking, frozen last-known tracks, and missile defence.",
                "action_pill": "Ready for Lesson 2B · Tactical Weapons Range",
                "spotlight": "",
                "why": "Next up in Lesson 2B you will fire live missile ripples, heavy guided torpedoes, subsystem precision aim, and the fixed spinal railgun.",
                "correction": "",
            }
        if not has_watch:
            return {
                "lesson_id": "tactical_lesson_01",
                "step": self.index,
                "total": self.steps,
                "headline": "1 · CLAIM TACTICAL WATCH",
                "body": "Auto-Helm holds 8 m/s along the range corridor. Claim the Tactical seat to take sensor and defence control.",
                "action_pill": "Click Claim Tactical Watch",
                "spotlight": "btn:claim",
                "why": "CIC inherits your current station permissions. Opening or orbiting CIC never steals Helm control or fires thrusters.",
                "correction": self.last_correction,
            }
        if self.index == 1:
            return {
                "lesson_id": "tactical_lesson_01",
                "step": 1,
                "total": self.steps,
                "headline": "1 · EXPLORE THE 3D CIC SPACE",
                "body": "Drag Left-Mouse to orbit, Right-Mouse to pan, Scroll to zoom, and press R to recenter on Meridian.",
                "action_pill": "Try orbiting the 3D view, then click Check In",
                "spotlight": "3d:own",
                "why": "The 3D CIC view keeps your own ship at the center of the reference plane with elevation stems and velocity arrows so you can read 3D space at a glance.",
                "correction": self.last_correction,
            }
        if self.index == 2:
            has_flare = bool(ship.sensors.flares)
            probed = bool(self.results.get("probed_flare")) or any(
                p.get("owner_ship") == ship.ship_id for p in getattr(world, "probes", ())
            )
            if has_flare and not probed and ship.systems.probe_ammo > 0:
                return {
                    "lesson_id": "tactical_lesson_01",
                    "step": 2,
                    "total": self.steps,
                    "headline": "2 · INSPECT CONTACTS & LAUNCH A RECON PROBE",
                    "body": "Notice the amber Heat Flare wedge — no range or ID yet. Launch a Recon Probe toward it, or inspect and report moving Freighter Vesper.",
                    "action_pill": "Try Launch Probe (or right-click -> Probe Here), then report Freighter Vesper",
                    "spotlight": "btn:probe",
                    "why": "Distant drive flares only show a rough bearing wedge until you close range or launch a ballistic Recon Probe (3.5 km remote sensor bubble + 5.5 km one-shot pulse).",
                    "correction": self.last_correction,
                }
            return {
                "lesson_id": "tactical_lesson_01",
                "step": 2,
                "total": self.steps,
                "headline": "2 · IDENTIFY THE MOVING CORRIDOR SHIP",
                "body": "Range End is a stationary buoy (0 m/s). Freighter Vesper carries a live velocity arrow moving alongside Meridian.",
                "action_pill": "Inspect Freighter Vesper in 3D, then click Report Freighter Vesper",
                "spotlight": "3d:vesper_freighter",
                "why": "Solid contact symbols show exact range and velocity arrows; stationary nav buoys show zero velocity while moving ships project directional vectors.",
                "correction": self.last_correction,
            }
        if self.index == 3:
            drone_tr = self._drone_track(ship)
            if self.pending:
                return {
                    "lesson_id": "tactical_lesson_01",
                    "step": 3,
                    "total": self.steps,
                    "headline": "3 · LIDAR SWEEP IN PROGRESS",
                    "body": "Active LIDAR is painting Drone Alpha and building a solid fire-control lock.",
                    "action_pill": "Hold steady (1–2 s) while lock completes",
                    "spotlight": "3d:drone_target_alpha",
                    "why": "Active LIDAR pulses consume 1.0 MJ from the defence capacitor for a 3-second high-resolution sweep that resolves cold targets cleanly.",
                    "correction": "",
                }
            if drone_tr.get("lock_quality") == "LOCKED" and ship.fc_target_id == "drone_target_alpha" and ship.fc_state == "LOCKED":
                return {
                    "lesson_id": "tactical_lesson_01",
                    "step": 3,
                    "total": self.steps,
                    "headline": "3 · SOLID LOCK CONFIRMED",
                    "body": "Drone Alpha upgraded from coarse passive return to a solid track with exact range and hull class.",
                    "action_pill": "Click Confirm Drone Alpha Lock",
                    "spotlight": "3d:drone_target_alpha",
                    "why": "A solid fire-control lock feeds live target velocity and subsystem telemetry to missiles, torpedoes, and your boresight solution.",
                    "correction": self.last_correction,
                }
            lit = (ship.sensors.ping_active_ticks > 0 or ship.sensors.mode == "ACTIVE")
            return {
                "lesson_id": "tactical_lesson_01",
                "step": 3,
                "total": self.steps,
                "headline": "3 · RESOLVE & LOCK COLD TARGET",
                "body": "Drone Alpha runs cold thermally — passive sensors only see a fuzzy return. Pulse LIDAR and lock it.",
                "action_pill": "Click Designate Lock (or Pulse LIDAR & Lock below)" if lit else "Click LIDAR Ping on the Tactical Deck (or Pulse LIDAR below)",
                "spotlight": "btn:lock" if lit else "btn:ping",
                "why": "Passive IR keeps Meridian quiet, but cold targets stay coarse and unlockable until you pulse Active LIDAR (1.0 MJ) or switch Sensors to Active.",
                "correction": self.last_correction,
            }
        if self.index == 4:
            return {
                "lesson_id": "tactical_lesson_01",
                "step": 4,
                "total": self.steps,
                "headline": "4 · SPOT LOST TRACK & ARM 40mm PDC",
                "body": "Shadow Probe 01 went cold — its frozen Last Known ghost stays where last seen. Arm your 40mm PDCs from Hold to Intercept.",
                "action_pill": "Click PDC: Hold -> Intercept on the Tactical Deck",
                "spotlight": "btn:pdc_mode",
                "why": "Last Known markers never secretly follow a ship once sensors lose it. Intercept mode lets 40mm turrets shoot inbound missiles inside 900 m without firing on neutral ships.",
                "correction": self.last_correction,
            }
        if self.index == 5:
            return {
                "lesson_id": "tactical_lesson_01",
                "step": 5,
                "total": self.steps,
                "headline": "5 · PREPARE FOR PRACTICE THREAT",
                "body": "Drone Alpha is launching a harmless slow training seeker (~220 m/s from 2.2 km). Your 40mm PDCs are armed.",
                "action_pill": "Click Acknowledge & Begin Threat Pass",
                "spotlight": "3d:drone_target_alpha",
                "why": "Watch the inbound threat's time-to-impact (T-minus) and the 900 m cyan PDC ring around Meridian.",
                "correction": self.last_correction,
            }
        if self.threat_state == "MISSED":
            return {
                "lesson_id": "tactical_lesson_01",
                "step": 6,
                "total": self.steps,
                "headline": "6 · RETRY PRACTICE INTERCEPT",
                "body": "The harmless practice seeker slipped past unintercepted. Re-arm Intercept and try another pass.",
                "action_pill": "Click Re-Arm Intercept & Retry Threat Pass",
                "spotlight": "btn:pdc_mode",
                "why": "No restart required — re-arming 40mm PDC to Intercept brings turrets back online for automatic missile defense inside 900 m.",
                "correction": self.last_correction,
            }
        return {
            "lesson_id": "tactical_lesson_01",
            "step": 6,
            "total": self.steps,
            "headline": "6 · DEFEND AGAINST INBOUND SEEKER",
            "body": "Practice seeker inbound! Pop a Decoy now to spoof its guidance, or watch armed 40mm PDCs shoot it down inside 900 m.",
            "action_pill": "Click Launch Decoy OR monitor 40mm PDC Intercept",
            "spotlight": "btn:decoy",
            "why": "Countermeasure decoys spoof guided seekers early before they enter 40mm range, conserving capacitor and PDC rounds for heavy salvos.",
            "correction": self.last_correction,
        }

    def update(self, world, ship, events):
        if ship.assist.mode == "MANUAL" or ship.assist.phase in ("IDLE", "PASS"):
            self._engage_scripted_course(world, ship)

        if any(e.get("reason") == "probe_launched" for e in events):
            self.results["probed_flare"] = True
            self.note(world, "Recon Probe deployed — remote 3.5 km sensor bubble tracking outbound.")

        if self.index == 3 and not self.pending and (ship.sensors.mode == "ACTIVE" or ship.sensors.ping_active_ticks > 0):
            tr = self._drone_track(ship)
            if tr.get("lock_quality") == "LOCKED" and ship.fc_target_id == "drone_target_alpha" and ship.fc_state == "LOCKED":
                self.results["identified_drone"] = True
                self._cold_soak_shadow_probe(world, ship, events)
                self.advance(world, "Drone Alpha locked via direct sensor control. Shadow Probe 01 went cold — holding frozen last-known fix.")
                self.serial += 1
                self.last_change = world.tick

        if self.index == 4 and not self.pending and ship.pdc.mode == "INTERCEPT":
            if ship.policy.policy == "SILENT_COAST":
                ship.policy.policy = "DEFEND_POINT"
            self.results["armed_defence"] = True
            self.advance(world, f"40mm PDC armed to Intercept via Tactical Deck ({ship.systems.pd_ammo} rounds ready).")
            self.serial += 1
            self.last_change = world.tick

        if self.index == 6 and self.threat_state == "INBOUND":
            ev_intercept = any(
                e.get("reason") == "pd_intercept" and e.get("salvo_id") == self.active_threat_id
                for e in events
            )
            ev_spoof = any(
                e.get("reason") == "cm_spoof" and e.get("salvo_id") == self.active_threat_id
                for e in events
            )
            ev_missed = any(
                e.get("reason") == "training_threat_missed" and e.get("salvo_id") == self.active_threat_id
                for e in events
            )
            still_alive = any(s.get("id") == self.active_threat_id and s.get("active", True) for s in ship.salvos)
            if ev_intercept or (ship.policy.intercepts > 0 and not still_alive and not ev_spoof and not ev_missed):
                self.threat_state = "INTERCEPTED"
                self.results["threat_handled"] = True
                self.results["resolution_method"] = "pdc_intercept"
                self.pending = None
                self.finish(
                    world,
                    "QUALIFIED",
                    f"Simulated threat destroyed by 40mm PDC Intercept ({ship.systems.pd_ammo} rounds, "
                    f"{ship.systems.pd_capacitor_mj:.1f} MJ capacitor, {ship.systems.cm_ammo} decoys remaining).",
                )
                self.serial += 1
                self.last_change = world.tick
            elif ev_spoof:
                self.threat_state = "DECOYED"
                self.results["threat_handled"] = True
                self.results["resolution_method"] = "countermeasure_decoy"
                self.pending = None
                self.finish(
                    world,
                    "QUALIFIED",
                    f"Simulated threat spoofed cleanly by Countermeasure decoy ({ship.systems.cm_ammo} decoys, "
                    f"{ship.systems.pd_ammo} rounds, {ship.systems.pd_capacitor_mj:.1f} MJ capacitor remaining).",
                )
                self.serial += 1
                self.last_change = world.tick
            elif ev_missed or not still_alive:
                self.threat_state = "MISSED"
                self.results["retries"] += 1
                self.last_correction = "Training seeker slipped past without intercept or decoy. Arm PDC to Intercept and run another pass."
                self.note(world, self.last_correction)
                self.serial += 1
                self.last_change = world.tick
