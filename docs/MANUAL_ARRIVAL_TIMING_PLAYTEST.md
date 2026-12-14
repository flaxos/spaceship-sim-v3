# Manual arrival timing and latch cue

Native Goal is “Make the next manual arrival action and expected time legible without adding clutter.” This local pass builds on the existing uncommitted docking guidance in `/home/flax/games/spaceship-v3-arrival-review`, branch `codex/arrival-docking-sprint`, base `a51153e`. Flax's successful Last Berth dock is recorded in the previous playtest document. Acceptance of this patch remains pending.

## Display behavior

The original 214 px docking scope now uses an 11 px headline for **[L] LATCH · PRESS L TO DOCK** when fresh simulation readings say `corridor_ok`. Before readiness it displays **[L] LATCH · WHEN READY**, retains the berth name and shows the correction below. Stale readings remove the ready invitation. The existing L command and simulation latch rules are unchanged.

The existing approach panel contains three compact timing lines for a known beacon, berth or station. The tutorial's compact ribbon reuses its existing space for the same readings.

- **Coast estimate** divides range by signed relative closing speed only while closing almost directly toward the navigation object. It explicitly says **no stop**. Stationary, opening, sideways, missing, lost and stale readings cannot produce that estimate.
- **Rendezvous plan total** displays a feasible nominal `RENDEZVOUS` plan for the same object. It is labelled **at staging**. This is the planner's original total, not a countdown from the current manual position.
- **Plan flip +Ns** comes from the same plan's `flip_time_s`, measured from staging. It is shown only for a single-leg plan with a valid flip time. No new flip/brake calculation is performed. Without suitable plan data, the line says timing is unavailable.

**Max-thrust estimate is unavailable.** Snapshots contain one staged plan, with no independent alternate plan or provenance timestamp. The UI cannot safely compare the current manual course with a fresh max-thrust rendezvous. The smallest follow-up is a read-only, simulation-owned alternate projection using the existing planner, tagged with tick, destination, resources and assumptions. A live flip countdown would also need explicit plan origin/progress information. That follow-up is outside this presentation pass.

## Exact checks and evidence

Run from this worktree.

```sh
godot --headless --path cockpit --script res://tests/test_arrival_timing.gd
godot --headless --path cockpit --script res://tests/test_docking_guidance.gd
godot --headless --path cockpit --script res://tests/test_cockpit.gd
```

Focused checks cover actual 1280×760 and 1920×1080 viewports, text widths in the existing panel and scope, readiness, opening/stationary/sideways/stale inputs, moving-beacon relative speed, invalid vectors, ETA distinctions, mismatched/infeasible/hazard plans and multi-leg fallback. Logs are in `build/manual-arrival/`. These checks exercise headless presentation and formatting. They do not establish graphical readability or human acceptance. Earlier DOCKED and ABORTED_SAFE simulation evidence remains in `build/last-berth-arrival/`.

## Human check

Launch `make cockpit ARGS="--scenario last_berth_01"` from this worktree.

1. Claim and arm Helm. Read the approach panel while stationary. It should give no closing estimate. During a direct approach, compare the signed closing speed and coast estimate. Explain why this does not mean arrival stopped at the berth.
2. To inspect a plan without executing it, open ShipOS with `~`, submit `plot berth_alpha 100 rendezvous`, then close ShipOS. Compare the plan total and flip offset, both measured from staging, with the coast estimate. The max-thrust comparison must remain unavailable.
3. Near the berth, press I for the existing docking alignment assistance if desired. Confirm the scope advertises L before readiness but only gives the prominent PRESS L TO DOCK invitation once ready. Press L and verify the existing docked result.
4. Repeat the view at 1280×760 and 1920×1080. Check that all timing lines fit and the latch headline is immediately noticeable. Take manual control with X only when intended. Stop if the distinction between coast estimate and staged plan total is unclear, and record the displayed text.

This pass changes presentation only. It sends no new commands and modifies no simulation state, planner, physics or saves. Changes remain local and uncommitted.
