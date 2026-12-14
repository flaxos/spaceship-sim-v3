# Last Berth arrival and docking evidence gate

Native Goal registered for “Make one end-to-end, five-minute arrival and docking run in Last Berth readable and ready for human playtest.” Local worktree is `/home/flax/games/spaceship-v3-arrival-review`, branch `codex/arrival-docking-sprint`, based on `a51153e`. Changes are uncommitted.

## Player journey and the small patch

Identify `berth_alpha`, approach with assistance, read the docking scope, press X to take manual control, correct drift and alignment, then press L when ready. A safe alternative is an assisted return to `abort_buoy`. Space cuts thrust but does not remove existing velocity.

The existing scope previously showed `FREE` when latching was blocked. Its bottom status line now names the next correction and the limit being exceeded. It checks relative closing speed, sideways drift, nose angle, roll, lateral offset and range. The ready cue requires the simulation's `corridor_ok`. Missing readings request telemetry. Latch and undock remain L and U. This patch changes only `cockpit/docking_scope.gd`, with presentation tests in `cockpit/tests/test_docking_guidance.gd`. Existing state, controls, physics and fixture are unchanged.

## Automated evidence

Run from this worktree.

```sh
godot --headless --path cockpit --script res://tests/test_docking_guidance.gd
godot --headless --path cockpit --script res://tests/test_cockpit.gd
python3 -m unittest discover -v -s tests -p 'test_last_berth.py'
python3 -m unittest discover -v -s tests -p 'test_docking.py'
```

Guidance checks passed at actual 1280×760 and 1920×1080 viewports, including fitting each hint into the existing 214 px scope. Cockpit reference checks passed. The original Last Berth test completed from the original spawn with **DOCKED at 113.933 simulation seconds** and **ABORTED_SAFE at 122.000 simulation seconds**. Its docking route uses Helm plus Engineering coolant purge. Docking unit checks passed for refused early latch, hard-latch thrust cutoff, frozen fuel use, undock and fast collar impact. Those unit checks position the ship directly to isolate the corridor rules.

Logs are in `build/last-berth-arrival/`. `outcomes.json` records fixture seed 0, exact base revision, final position, velocity, fuel, docking metrics and outcome. `capture_fixture.py` reruns the existing test and captures those observations. These are automated simulation and headless presentation results. Manual takeover, visual readability and physical controls have not been human tested. No graphical capture is claimed.

## Five-minute human test

Launch exactly with `make cockpit ARGS="--scenario last_berth_01"` from this worktree. Use default solo mode and normal simulation speed.

1. In the first minute, press Enter to claim Helm, release it, then Enter to arm with neutral controls. Open F6, claim Engineering as well, choose PURGE, and close F6. Confirm the coolant mode changed. Open ShipOS with `~`, submit `goto berth_alpha`, and close it. This uses the existing typed route for a repeatable approach.
2. During the next two minutes, identify the berth and read closing speed and alignment. Near 80 m, with speed below 2 m/s, press X to stop assist. Confirm the assist banner clears. Keep controls neutral and read the scope's blocking reason. For a bounded handoff check, press I to resume docking alignment toward the berth.
3. During the final two minutes, follow the scope. A player may use short RCS corrections after X, or retain docking alignment assistance. Press L only when the scope says ready. Confirm DOCKED and zero delivered thrust. Stop the clock and explain which condition last blocked latching.
4. If margins look unsafe, X stops assist. Use `goto abort_buoy` in ShipOS for the existing safe-abort route. Space alone is not a safe-abort outcome. Confirm ABORTED_SAFE before calling that branch complete.

Human result is **PENDING**. Five minutes is the test window, not a verified completion time for a new player. If the player cannot identify the next correction, record the displayed hint and what was unclear. Automated tests do not establish a manual five-minute docking result. Stop at this evidence gate before widening scope.

## Subsequent player report

Flax reports personally docking successfully in Last Berth. The exact revision and input path were not supplied. This records that successful play report separately from acceptance of the pending latch and timing changes. See [manual arrival timing follow-up](MANUAL_ARRIVAL_TIMING_PLAYTEST.md) for this patch's checks and playtest.
