# Spaceship Sim V3: bridge and gameplay sprint runway

**Status:** Proposed delivery plan, 14 December 2026. This is planning, not completed work. It supersedes the earlier proposed sequence that put more arrival work, live two-person testing and HOTAS ahead of the bridge and gameplay. It does not change Sprint 69 or the active roadmap.

## Direction

Make the ship readable and rewarding to operate before adding complexity. The cockpit should feel like a working ship from an Expanse-inspired setting, using original in-universe language. The Engineering and Tactical stations need meaningful player decisions, not just more switches or more effects. Salvage is still on the runway and should prove one complete job before a larger economy or equipment catalogue.

### Starting point and open evidence

- The canonical checkout is `~/games/spaceship-sim-v3`. GitHub cockpit PR #1 was merged. Local commits `1edadf9` and `67abf83` consolidate the readout/docking work and first terminology pass. Recheck remote and local commits before work; local commit does not imply publication.
- The first pass touched training, native Helm and browser Helm. A full copy audit is still open. Engineering, Ops, Tactical, Command/CIC, campaign text, equipment menus and Replay Studio are explicit gaps. See [the tutorial clarity inventory](TUTORIAL_CLARITY_PASS.md).
- Earlier headless checks established behaviour and text fit in selected views. They did not prove visual readability from the player's normal seat. Prior human docking success is evidence for the old experience, not approval of the newer presentation.
- [Guided Shakedown](../SPRINT_69_GUIDED_SHAKEDOWN.md) is the active predecessor. Preserve its live lesson feedback and do not run a competing editor.
- Docking already has an honest distinction between estimated coast time and the staged rendezvous total/flip offset. A live flip countdown or separate max-thrust ETA is not part of this runway's baseline. Reopen only if a playtest shows it blocks flying and the sim can provide a trustworthy estimate.

## 70 — Readable bridge: CIC, holotable and holo HUDs

**Player outcome:** In a busy scene, the player can find own ship, selected contact and the newest meaningful alert at a glance. They can read the essential values without leaning in or opening a second panel.

1. Capture before screenshots using the same fixture, camera, event state, UI scale and graphics preset at 1920×1080 and 1280×760. Include CIC, a holo/HUD view, Engineering, Tactical and Helm; include one browser layout where the same information appears. Capture a quiet view and a busy view, such as several contacts plus an active alert. Keep proof separate from marketing shots.
2. Start with CIC. Give own ship its own distinct shape and visual weight. Use a quiet grid, restrained trails and less simultaneous labelling. Make the selected contact obvious without relying on colour alone. Anchor its details to a stable side panel rather than covering the map. Preserve the player's orientation when details or alerts open. Separate normal, selected, uncertain/stale and warning states with consistent labels or shapes as well as colour.
3. Keep translucent glass as a visual finish; use a dark or nearly opaque surface behind critical text. Reduce glow on text and icons. Increase critical type and give critical values, units and trend room to breathe. Treat roughly 18 px critical and 14–16 px supporting type at 1080p as starting trials, not guarantees; check actual rendered output. At the compact viewport collapse low-priority details before shrinking critical text. Do not change sensor truth or suggest certainty the sim does not have.
4. Use a shared visual hierarchy: current action or warning first, live state second, diagnostic/detail on demand. Audit scope, drawers, inset and alert stack together. Ensure focus and selections do not disappear behind overlays. After captures, write down what was removed or demoted and why.
5. Finish the player-facing copy inventory across native and browser Helm, Engineering, Ops, Tactical, Command/CIC, ShipOS help, Studio, tutorials/Spotlight, alerts, menus/settings, mission briefs/debriefs, drydock and Replay Studio. Audit by screen, not a global string replacement. For each ambiguous label record old → new, purpose, and where native/browser wording must match. Keep real controls, command syntax, protocol fields, IDs, saves, thresholds and bindings intact. Prefer display-only names. Mark every surface changed, checked as already clear, or explicitly deferred with a reason; don't call it complete with silent gaps.

**Copy rules:** Plain verbs for an action, plain words for what happened, original ship terminology for flavour. Spell out a necessary abbreviation where first useful. Example: “Ship heading” and “Direction of travel” instead of using “nose” or “drift” for both. A lesson should say what to do, identify the control or menu, then show what marks success and how to recover if blocked. “Move 8 m without turning the ship, then slow to 0.35 m/s or less. Keep the main drive at 0%.” Preserve any separate hold requirement where the lesson needs it.

**Exit gate:** Matched before/after captures at both sizes, screenshots from actual rendered scenes, no clipped essential labels or obscured controls in the checked layouts, and a brief normal-seat check in the busy scene. The player can name own ship, selected contact and newest alert and read the next action without coaching. Visual proof and screenshot-level inspection are not a substitute for that human check. Inventory shows actual coverage of the copy pass.

**First regression to pin down: scaled HUD text and its backing.** Read-only inspection of the consolidated checkout found the status badge measuring at 14 px while the draw helper scales that same string to about 20 px at 1.45×. The legacy tutorial key pill also measures at fixed sizes. Recheck which prompt path is active once Sprint 69 lands. Measure, position, size the backing and draw from the same effective font metrics; check height and neighbouring panels as well as width. Capture the badge and one active critical prompt at 1.0× and 1.45× for both viewport sizes using the same scene. Verify no clipping or overlap separately from the normal-seat readability check. Keep the existing native/browser palette and symbol conventions.

## 71 — Engineering that's worth playing

**Player outcome:** See what is failing, understand the tradeoff, make one useful intervention, and see the consequence on Engineering and Helm.

- Pick one existing under-load incident using already modelled systems. Audit exactly which pressures, limits, trends and outcomes the sim actually produces before designing anything new. Run a baseline with no intervention.
- Use the clearer bridge to give Engineering a simple loop: notice the symptom → identify what's causing it → choose what to preserve or shed → communicate impact → verify recovery. Surface reserve/headroom and trends where the data supports them. Make it clear when a control is unavailable or a change hasn't taken effect.
- Compare two valid responses in the same fixture. Each should have a recognisable tradeoff; neither should be a mandatory sequence with a single magic button. E.g., preserve cooling margin at the expense of another available service, if the current simulation supports that tradeoff. Log what Helm can still do and for how long in game terms, and what Engineering sees improving. Keep costs and failure consequences legible.
- Prefer fixes to feedback and existing relationships before adding subsystems or controls. If the current model cannot support a meaningful choice, document the smallest missing relationship and keep it separate from UI work.

**Exit gate:** The same incident produces distinguishable outcomes across the two choices, state agrees in both clients, and a player can explain what they gave up, what they protected, and whether it helped. Capture the moment of decision and its feedback, not just the recovery state.

## 72 — Tactical gameplay worth replaying

**Player outcome:** In one existing fictional encounter, the player can tell what changed, make a meaningful decision under pressure, and understand the outcome without deciphering status jargon.

- Keep the scenario and equipment fixed for the first pass. Walk it from the player's view: initial briefing, first noticeable change, the decision, immediate feedback, and the result. Fix information order, pace, differentiation between safe/uncertain/urgent states, and weak feedback before adding complexity.
- Design for choices such as stay versus withdraw, or protecting another objective versus preserving your own ship condition. Show why the choice matters in the game and give readable feedback when the situation changes. Don't add gear or mechanical complexity to compensate for a flat or confusing loop.
- Emulate crew locally: native Helm plus two browser consoles connected to the same ship, with distinct sessions for Tactical and Engineering or Ops. Use independent browser profiles or isolated browser contexts, not two tabs that share session storage. The existing encounter_01 with loopback Engineering and Ops consoles is a candidate; verify the chosen fixture and supported seat routing before scheduling the run. Exercise seat claim, occupied-seat feedback, action acknowledgement, shared alerts, handoff, disconnect/rejoin, and authoritative state agreement. Record which surfaces were checked. Keep network scope local; no need to wait for another human or a hosted session.
- Do two short runs from the same start, change one decision, and compare the feedback and consequence. A scripted multi-client run can prove the workflow; Flax's playthrough is the fun check. If both runs feel the same, document the weak choice and improve it before moving on.

**Exit gate:** The decision is visible, considering both options is worthwhile, results differ for a clear reason, and the player can explain that reason. Native and browser stations agree on the result. No new feature until the existing encounter feels worth running again.

## 73 — Salvage as one complete job

**Player outcome:** Accept a job, recover and tow the cargo, return it to the right berth, get a readable receipt and see a lasting result.

- Audit live coverage first: industrial grapple/winch, allowed berth/collar, custody, receipt and save/reload. Mark each step proven, implemented but unproven, or missing. Implement the missing links needed for one complete authored job; reuse the existing simulation and UI where they work.
- Tell the player what they're collecting, who receives it and how they'll be paid or credited. Make attach, haul, deliver and receipt distinct milestones with clear status. Include one recoverable complication such as approaching the wrong receiving berth; explain why handover did not happen and where to go instead.
- Keep it a single job, one ship/route, one cargo piece and one payment or credit outcome. No new salvage tiers, gear families, economy overhaul or campaign expansion required for this pass.

**Exit gate:** Positive run from job start through receipt, negative wrong-berth case that can be recovered, and cold save/reload showing preserved custody/credit and no duplicate receipt. A short human run confirms the job reads as a job rather than a component demo.

## Evidence and working rules

- One checkout and one writing agent. Start each sprint from the previous verified result and an explicit lock on scope. Keep unrelated dirty changes intact. Record the exact commit, fixture, client, resolution and test outcomes; distinguish simulation tests, browser/native integration, rendered visual evidence and human play.
- Close each slice with focused checks, before/after evidence when visual, a scoped commit, then PR/merge under the existing project workflow. No claimed release or human sign-off without evidence. Don't delete temporary worktrees until unique work has been accounted for.
- Park physical joysticks/HOTAS and live friend coordination. Keyboard and local multi-client emulation cover the next workflow gates. A broader feature push, new hardware targets and additional system complexity stay parked until the bridge, Engineering and Tactical are enjoyable.
- Model budget: Sol Medium for bounded edits, copy and tests. Reserve Astra for a specific difficult sim/authority question or a high-impact review, not for inventory or routine tuning.
