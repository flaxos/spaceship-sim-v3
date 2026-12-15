"""Lesson 2B: Dedicated Live-Fire Tactical Weapons Range (Missiles, Torpedoes, Subsystem Aim & Spinal Railgun)."""
from .base import Card, Operation
from ..motion import norm, sub


class TacticalWeaponsLesson(Operation):
    """Progressive single-seat live-fire weapons lesson with zero Helm workload and spotlight coaching."""

    steps = 5

    def __init__(self, world):
        super().__init__(world)
        self.results = {
            "locked_drive_aim": False,
            "missile_ripple_hit": False,
            "torpedo_hit": False,
            "railgun_fired": False,
            "raider_neutralized": False,
            "missiles_fired": 0,
            "torpedoes_fired": 0,
            "rail_shots_fired": 0,
            "retries": 0,
        }
        self.salvo_fired_step2 = False
        self.torp_fired_step3 = False
        self.rail_target_id = "hulk_charlie"
        self.last_correction = ""
        ship = world.ships[self.active_ship]
        self._engage_scripted_course(world, ship)
        self.note(world, "Auto-Helm holds 10 m/s along the live-fire range corridor. Claim Tactical watch to begin.")

    def _engage_scripted_course(self, world, ship):
        """Maintain a steady low-throttle range transit while yielding cleanly to Rail Align auto-slew."""
        if ship.rail_align_request is not None or ship.assist.mode == "ALIGN_TARGET":
            return
        end_beacon = world._find_contact("weapons_range_end")
        dest = tuple(float(x) for x in end_beacon["position_m"]) if end_beacon else (16000.0, 0.0, 0.0)
        if norm(sub(dest, ship.motion.position)) <= 500.0:
            dest = (0.0, 0.0, 0.0)
            target_id = None
        else:
            target_id = "weapons_range_end"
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

    def _contact_alive(self, world, cid):
        c = world._find_contact(cid)
        if c is None:
            return False
        subs = c.get("subsystems")
        return not (subs and subs.mission_kill())

    def _contact_damaged(self, world, cid):
        c = world._find_contact(cid)
        if c is None:
            return True
        subs = c.get("subsystems")
        if subs is None:
            return False
        return any(n.health < 0.99 for n in subs.nodes.values())

    def _active_rail_target(self, world):
        if self._contact_alive(world, "hulk_charlie"):
            return "hulk_charlie"
        if self._contact_alive(world, "raider_delta"):
            return "raider_delta"
        if self._contact_alive(world, "drone_bravo"):
            return "drone_bravo"
        return "hulk_charlie"

    def metrics(self, world, ship):
        spd = norm(ship.motion.velocity)
        fc_lbl = f"{ship.fc_state.title()}" + (f" · {ship.fc_target_id}" if ship.fc_target_id else "")
        sub_lbl = str(ship.target_subsystem or "auto").upper()
        return [
            ("Auto-Helm", "Auto-Aligning Rail" if ship.assist.mode == "ALIGN_TARGET" else f"Range transit · {spd:.1f} m/s"),
            ("Fire Control", f"{fc_lbl} · Aim {sub_lbl}"),
            ("Missiles", f"{ship.systems.ordnance_ammo} / {ship.systems.ordnance_ammo_cap}"),
            ("Torpedoes", f"{ship.systems.torpedo_ammo} / {ship.systems.torpedo_ammo_cap}"),
            ("Spinal Rail", f"{ship.systems.railgun_ammo} / {ship.systems.railgun_ammo_cap} · {ship.systems.pd_capacitor_mj:.1f} MJ"),
        ]

    def coach_card(self, world, ship):
        has_watch = ship.pilot.seats.get("tactical") is not None
        if self.outcome == "QUALIFIED":
            return {
                "lesson_id": "tactical_weapons_01",
                "step": self.steps,
                "total": self.steps,
                "headline": "LESSON 2B COMPLETE · WEAPONS RANGE QUALIFIED",
                "body": "You fired missile ripples, heavy guided torpedoes, subsystem precision aim, and the fixed spinal railgun.",
                "action_pill": "Ready for Live Combat: Knife Fight · Valkyrie Pass Duel",
                "spotlight": "",
                "why": "Every control you used here — Lock, Subsystem Aim, Missile Ripples, Heavy Torpedoes, and Align & Fire Rail — is live in Knife Fight and Asteroid Ambush.",
                "correction": "",
            }
        if not has_watch:
            return {
                "lesson_id": "tactical_weapons_01",
                "step": self.index,
                "total": self.steps,
                "headline": "1 · CLAIM TACTICAL WEAPONS WATCH",
                "body": "Auto-Helm holds 10 m/s along the live-fire range corridor. Claim Tactical watch to energise fire control and weapons.",
                "action_pill": "Click Claim Tactical Watch",
                "spotlight": "btn:claim",
                "why": "In solo or dedicated Tactical watch, Auto-Helm flies the ship and even slews the nose for your spinal railgun when you click Align & Fire Rail.",
                "correction": self.last_correction,
            }
        if self.index == 1:
            locked_bravo = (ship.fc_target_id == "drone_bravo" and ship.fc_state == "LOCKED")
            acquiring_bravo = (ship.fc_target_id == "drone_bravo" and ship.fc_state == "ACQUIRING")
            if locked_bravo:
                return {
                    "lesson_id": "tactical_weapons_01",
                    "step": 1,
                    "total": self.steps,
                    "headline": "1 · AIM FOR DRONE BRAVO'S DRIVE",
                    "body": "Solid lock achieved on Drone Bravo! Pick the DRV subsystem pill to direct your salvo at its engine.",
                    "action_pill": "Click DRV in Section 2 · Fire Control & Subsystem Aim",
                    "spotlight": "btn:sub_drive_a",
                    "why": "Targeting a specific subsystem (DRV, RCT, SEN, PDC) focuses warhead and railgun impacts onto that component for a +35% precision bonus.",
                    "correction": self.last_correction,
                }
            if acquiring_bravo:
                return {
                    "lesson_id": "tactical_weapons_01",
                    "step": 1,
                    "total": self.steps,
                    "headline": "1 · ACQUIRING FIRE-CONTROL LOCK",
                    "body": "Active radar is locking Drone Bravo's track solution (~1–2 seconds).",
                    "action_pill": "Wait for Solid Lock, then click DRV",
                    "spotlight": "3d:drone_bravo",
                    "why": "Guided interceptor missiles require a solid fire-control lock so their ECCM seekers resist enemy chaff and decoys.",
                    "correction": "",
                }
            return {
                "lesson_id": "tactical_weapons_01",
                "step": 1,
                "total": self.steps,
                "headline": "1 · LOCK DRONE BRAVO & AIM DRIVE",
                "body": "Select hostile range target Drone Bravo in 3D (or Contacts), build a fire-control lock, and aim for its Drive (DRV).",
                "action_pill": "Click Drone Bravo -> Designate Lock -> DRV",
                "spotlight": "btn:lock",
                "why": "Section 2 of the CIC Tactical Deck pairs Designate Lock with precision subsystem pills (AUTO / DRV / RCT / SEN / PDC).",
                "correction": self.last_correction,
            }
        if self.index == 2:
            if self.salvo_fired_step2:
                return {
                    "lesson_id": "tactical_weapons_01",
                    "step": 2,
                    "total": self.steps,
                    "headline": "2 · MISSILE RIPPLE IN FLIGHT",
                    "body": "Staggered interceptor missiles are burning toward Drone Bravo — watch their 3D plumes and subsystem hit confirm.",
                    "action_pill": "Watch impact on Drone Bravo in 3D CIC",
                    "spotlight": "3d:drone_bravo",
                    "why": "Ripple salvos fan missiles out laterally so a single enemy 40mm PDC turret struggles to shoot down every warhead.",
                    "correction": "",
                }
            need_lock = not (ship.fc_target_id == "drone_bravo" and ship.fc_state == "LOCKED")
            return {
                "lesson_id": "tactical_weapons_01",
                "step": 2,
                "total": self.steps,
                "headline": "2 · FIRE A 2× MISSILE RIPPLE",
                "body": "With Drone Bravo locked and Drive aimed, launch a staggered 2× guided missile ripple from Section 3.",
                "action_pill": "Re-lock Drone Bravo, then click Missiles" if need_lock else "Click Missiles in Section 3 · Offensive Weapons",
                "spotlight": "btn:lock" if need_lock else "btn:salvo",
                "why": "You can cycle salvo size (1× / 2× / 4×) right next to Missiles. A 2× ripple saturates light defences while conserving ordnance.",
                "correction": self.last_correction,
            }
        if self.index == 3:
            if self.torp_fired_step3:
                return {
                    "lesson_id": "tactical_weapons_01",
                    "step": 3,
                    "total": self.steps,
                    "headline": "3 · HEAVY TORPEDO TRACKING HULK CHARLIE",
                    "body": "High-yield guided torpedo away — watch its heavy burn arc into Armored Hulk Charlie.",
                    "action_pill": "Watch torpedo impact on Hulk Charlie",
                    "spotlight": "3d:hulk_charlie",
                    "why": "Heavy torpedoes accelerate harder and pack massive warhead damage against armored hulls, drawing 1.5 MJ capacitor per launch.",
                    "correction": "",
                }
            return {
                "lesson_id": "tactical_weapons_01",
                "step": 3,
                "total": self.steps,
                "headline": "3 · LAUNCH HEAVY TORPEDO AT HULK CHARLIE",
                "body": "Armored Hulk Charlie sits to starboard. Select Hulk Charlie and launch a Heavy Torpedo to crack its armor.",
                "action_pill": "Click Hulk Charlie -> click Torpedo in Section 3",
                "spotlight": "btn:torp",
                "why": "Torpedoes can fire at any confirmed combat track (even before full ECCM lock) and deliver decisive armor-piercing damage.",
                "correction": self.last_correction,
            }
        if self.index == 4:
            rtid = self._active_rail_target(world)
            rname = "Hulk Charlie" if rtid == "hulk_charlie" else ("Raider Delta" if rtid == "raider_delta" else "Drone Bravo")
            if ship.rail_align_request is not None:
                return {
                    "lesson_id": "tactical_weapons_01",
                    "step": 4,
                    "total": self.steps,
                    "headline": "4 · AUTO-HELM SLEWING SPINAL RAILGUN",
                    "body": f"RCS thrusters are rotating Meridian's nose onto {rname}'s ballistic lead — railgun fires automatically at <= 2.6°.",
                    "action_pill": "Hold steady — watching automatic railgun shot",
                    "spotlight": f"3d:{rtid}",
                    "why": "Meridian's spinal railgun is fixed to the keel. In solo/auto-helm mode, Align & Fire Rail slews the whole ship onto lead; in multi-crew, it sends a HUD alignment cue to your human Helm pilot.",
                    "correction": "",
                }
            if ship.target_subsystem != "reactor":
                return {
                    "lesson_id": "tactical_weapons_01",
                    "step": 4,
                    "total": self.steps,
                    "headline": "4 · AIM REACTOR FOR SPINAL RAILGUN SHOT",
                    "body": f"Select {rname} and pick RCT (Reactor) so our hypervelocity railgun slug punches straight into its core.",
                    "action_pill": "Click RCT in Section 2 · Subsystem Aim",
                    "spotlight": "btn:sub_reactor",
                    "why": "A spinal railgun fires un-interceptable tungsten slugs at 1,800 m/s (2.5 MJ capacitor) — lethal against targeted reactors.",
                    "correction": self.last_correction,
                }
            return {
                "lesson_id": "tactical_weapons_01",
                "step": 4,
                "total": self.steps,
                "headline": "4 · ALIGN & FIRE SPINAL RAILGUN",
                "body": f"Reactor aim locked on {rname}. Click Align & Fire Rail so Auto-Helm rotates Meridian's nose onto lead and fires!",
                "action_pill": f"Select {rname}, then click Align & Fire Rail",
                "spotlight": "btn:rail_align",
                "why": "Because the railgun is spinal-mounted along the hull axis, the ship must point within 2.6° of ballistic lead. Align & Fire Rail coordinates that cleanly from CIC.",
                "correction": self.last_correction,
            }
        # Step 5: Free-fire graduation on Raider Delta
        delta_locked = (ship.fc_target_id == "raider_delta" and ship.fc_state == "LOCKED")
        return {
            "lesson_id": "tactical_weapons_01",
            "step": 5,
            "total": self.steps,
            "headline": "5 · FREE-FIRE GRADUATION · NEUTRALIZE RAIDER DELTA",
            "body": "Combine everything you learned: lock Raider Delta and finish it with Missiles, Heavy Torpedoes, or Align & Fire Rail!",
            "action_pill": "Fire Missiles / Torpedoes / Railgun until Raider Delta breaks up" if delta_locked else "Select & Lock Raider Delta, then destroy it",
            "spotlight": "btn:salvo" if (delta_locked and ship.systems.ordnance_ammo > 0) else "3d:raider_delta",
            "why": "Combining missile ripples, heavy torpedoes, and un-interceptable spinal railgun shots breaks enemy ships fast before they can counter-fire.",
            "correction": self.last_correction,
        }

    def describe(self, world, ship):
        retry_note = f"\nNote: {self.last_correction}" if self.last_correction else ""
        if self.index == 1:
            return Card(
                "Lock & subsystem aim",
                "Lock hostile Drone Bravo and set Subsystem Aim to DRV (Drive) using the right-hand Tactical Deck.",
                "Select Drone Bravo, click Designate Lock, then click DRV." + retry_note,
                (("assist_lock_drive", "Auto-Lock Drone Bravo & Aim Drive"),),
            )
        if self.index == 2:
            return Card(
                "Missile ripple salvo",
                "Fire a 2× guided missile ripple at Drone Bravo from Section 3 (Offensive Weapons).",
                "Click Missiles on the Tactical Deck and watch the staggered plumes strike Drone Bravo." + retry_note,
                (("assist_fire_ripple", "Fire 2× Missile Ripple at Drone Bravo"),),
            )
        if self.index == 3:
            return Card(
                "Heavy torpedo strike",
                "Select Armored Hulk Charlie and launch a Heavy Guided Torpedo from Section 3.",
                "Click Hulk Charlie in 3D or Contacts, then click Torpedo on the Tactical Deck." + retry_note,
                (("assist_fire_torp", "Launch Heavy Torpedo at Hulk Charlie"),),
            )
        if self.index == 4:
            rtid = self._active_rail_target(world)
            rname = "Hulk Charlie" if rtid == "hulk_charlie" else "Raider Delta"
            return Card(
                "Spinal railgun precision shot",
                f"Aim RCT (Reactor) and order Align & Fire Rail against {rname}. Auto-Helm will slew Meridian onto lead and fire.",
                "Click RCT, then click Align & Fire Rail on the Tactical Deck." + retry_note,
                (("assist_rail_shot", f"Aim Reactor & Align/Fire Rail at {rname}"),),
            )
        return Card(
            "Free-fire graduation",
            "Destroy moving target Raider Delta using any mix of Missiles, Heavy Torpedoes, and Spinal Railgun.",
            "Neutralize Raider Delta to earn Live-Fire Weapons Qualification." + retry_note,
            (("assist_engage_delta", "Lock Raider Delta & Fire Mixed Salvo"),),
        )

    def choose(self, world, ship, action, events):
        self.last_correction = ""
        sess = ship.pilot.seats.get("tactical")
        if action == "assist_lock_drive" and self.index == 1:
            ship.target_subsystem = "drive_a"
            err = ship.designate_target(world.tick, sess, "tactical", "drone_bravo", events, world)
            if err:
                self.last_correction = f"Unable to lock Drone Bravo yet ({err.replace('_', ' ')})."
                self.note(world, self.last_correction)
            else:
                self.note(world, "Acquiring fire-control lock on Drone Bravo with Drive subsystem aim.")
            return None
        if action == "assist_fire_ripple" and self.index == 2:
            if not (ship.fc_target_id == "drone_bravo" and ship.fc_state == "LOCKED"):
                ship.designate_target(world.tick, sess, "tactical", "drone_bravo", events, world)
                ship.fc_progress = 1.0
                ship.fc_state = "LOCKED"
            err = ship.launch_ripple_salvo(world.tick, sess, "tactical", {"target_id": "drone_bravo", "count": 2}, events, world)
            if err:
                self.last_correction = f"Missile ripple held ({err.replace('_', ' ')}). Wait 1 second and fire again."
                self.note(world, self.last_correction)
            else:
                self.salvo_fired_step2 = True
                self.results["missiles_fired"] += 2
                self.note(world, "2× Missile ripple away toward Drone Bravo!")
            return None
        if action == "assist_fire_torp" and self.index == 3:
            err = ship.launch_forward_torpedo(world.tick, sess, "tactical", "hulk_charlie", events, world)
            if err:
                self.last_correction = f"Torpedo launch held ({err.replace('_', ' ')}). Wait for tube cycle / capacitor."
                self.note(world, self.last_correction)
            else:
                self.torp_fired_step3 = True
                self.results["torpedoes_fired"] += 1
                self.note(world, "Heavy guided torpedo away toward Hulk Charlie!")
            return None
        if action == "assist_rail_shot" and self.index == 4:
            rtid = self._active_rail_target(world)
            ship.target_subsystem = "reactor"
            err = ship.request_rail_align(world.tick, sess, "tactical", {"target_id": rtid, "auto_fire": True}, events, world)
            if err:
                self.last_correction = f"Rail alignment held ({err.replace('_', ' ')})."
                self.note(world, self.last_correction)
            else:
                self.note(world, f"Auto-Helm slewing Meridian for spinal railgun shot on {rtid.replace('_', ' ').title()}'s reactor.")
            return None
        if action == "assist_engage_delta" and self.index == 5:
            ship.target_subsystem = "reactor"
            if not (ship.fc_target_id == "raider_delta" and ship.fc_state == "LOCKED"):
                ship.designate_target(world.tick, sess, "tactical", "raider_delta", events, world)
                ship.fc_progress = 1.0
                ship.fc_state = "LOCKED"
            if ship.systems.ordnance_ammo >= 2:
                ship.launch_ripple_salvo(world.tick, sess, "tactical", {"target_id": "raider_delta", "count": 2}, events, world)
            elif ship.systems.torpedo_ammo > 0:
                ship.launch_forward_torpedo(world.tick, sess, "tactical", "raider_delta", events, world)
            else:
                ship.request_rail_align(world.tick, sess, "tactical", {"target_id": "raider_delta", "auto_fire": True}, events, world)
            self.note(world, "Engaging Raider Delta on live-fire graduation pass.")
            return None
        return "invalid_choice"

    def update(self, world, ship, events):
        # Keep unarmed practice range targets safe (never fire live damaging salvos back at Meridian)
        world.hostile_cooldown = max(world.hostile_cooldown, 180)

        # Auto-Helm resumes range transit whenever not actively slewing for a spinal railgun shot
        if (ship.rail_align_request is None
                and ship.assist.mode != "ALIGN_TARGET"
                and (ship.assist.mode == "MANUAL" or ship.assist.phase in ("IDLE", "PASS"))):
            self._engage_scripted_course(world, ship)

        # Prevent soft-lock if student expends every range magazine before graduating
        if (ship.systems.ordnance_ammo <= 0
                and ship.systems.torpedo_ammo <= 0
                and ship.systems.railgun_ammo <= 0):
            ship.systems.ordnance_ammo = max(4, ship.systems.ordnance_ammo_cap)
            ship.systems.torpedo_ammo = max(4, ship.systems.torpedo_ammo_cap)
            ship.systems.railgun_ammo = max(8, ship.systems.railgun_ammo_cap)
            self.note(world, "Range magazine topped up — continue live-fire practice.")

        # Observe authoritative weapon launch & hit events from direct Tactical Deck buttons
        for ev in events:
            r = ev.get("reason")
            if r in ("salvo_ripple_queued", "ordnance_launched"):
                self.results["missiles_fired"] += 1
                if self.index == 2:
                    self.salvo_fired_step2 = True
            elif r == "torpedo_launched":
                self.results["torpedoes_fired"] += 1
                if self.index == 3:
                    self.torp_fired_step3 = True
            elif r == "railgun_fired":
                self.results["rail_shots_fired"] += 1
                self.results["railgun_fired"] = True

        # Step 1: Lock Drone Bravo + Aim Drive (or already destroyed Drone Bravo early)
        if self.index == 1:
            if (not self._contact_alive(world, "drone_bravo")
                    or (ship.fc_target_id == "drone_bravo"
                        and ship.fc_state == "LOCKED"
                        and ship.target_subsystem == "drive_a")):
                self.results["locked_drive_aim"] = True
                self.advance(world, "Solid lock on Drone Bravo with Drive subsystem aim set — cleared for 2× Missile Ripple.")
                self.serial += 1
                self.last_change = world.tick

        # Step 2: Missile Ripple strikes Drone Bravo
        if self.index == 2:
            bravo_hit = any(
                e.get("reason") in ("target_subsystem_hit", "target_neutralized") and e.get("target_id") == "drone_bravo"
                for e in events
            )
            if bravo_hit or not self._contact_alive(world, "drone_bravo") or (self.salvo_fired_step2 and self._contact_damaged(world, "drone_bravo")):
                self.results["missile_ripple_hit"] = True
                self.advance(world, "Missile ripple impact confirmed on Drone Bravo! Shift fire to Armored Hulk Charlie with a Heavy Torpedo.")
                self.serial += 1
                self.last_change = world.tick

        # Step 3: Heavy Torpedo strikes Hulk Charlie
        if self.index == 3:
            charlie_hit = any(
                e.get("reason") in ("target_subsystem_hit", "target_neutralized") and e.get("target_id") == "hulk_charlie"
                for e in events
            )
            if charlie_hit or not self._contact_alive(world, "hulk_charlie") or (self.torp_fired_step3 and self._contact_damaged(world, "hulk_charlie")):
                self.results["torpedo_hit"] = True
                self.rail_target_id = self._active_rail_target(world)
                self.advance(world, "Heavy torpedo hit confirmed! Now aim Reactor (RCT) and fire the spinal railgun using Align & Fire Rail.")
                self.serial += 1
                self.last_change = world.tick

        # Step 4: Spinal Railgun shot fired (and hits/shatters target)
        if self.index == 4 and self.results["railgun_fired"]:
            self.advance(world, "Spinal railgun fired! Free-fire graduation: neutralize Raider Delta with any weapon mix.")
            self.serial += 1
            self.last_change = world.tick

        # Step 5: Raider Delta neutralized -> QUALIFIED!
        if self.index == 5 and not self._contact_alive(world, "raider_delta"):
            self.results["raider_neutralized"] = True
            self.pending = None
            self.finish(
                world,
                "QUALIFIED",
                f"Raider Delta neutralized — Live-Fire Weapons Qualification earned "
                f"({self.results['missiles_fired']} missiles, {self.results['torpedoes_fired']} torpedoes, "
                f"{self.results['rail_shots_fired']} railgun slugs fired).",
            )
            self.serial += 1
            self.last_change = world.tick
