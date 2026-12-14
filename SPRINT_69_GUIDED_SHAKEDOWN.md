# Sprint 69 — One clear next action in Ship Shakedown

**Phase 17 · Player onboarding**

**Scope** follows the [tutorial clarity pass](docs/TUTORIAL_CLARITY_PASS.md) and the existing [Shakedown](SPRINT_48_MISSION0_SHAKEDOWN_AND_PROGRESSIVE_HUD.md) and [Spotlight](SPRINT_49_CONTEXTUAL_GUIDE_GHOSTS_AND_INSPECTOR.md) contracts. This is a follow-up to Flax's report of confusing training steps and technical language. Human acceptance is open.

## Player outcome

From **Skirmish & Drills**, find Ship Shakedown and First Flight together, understand which to try, and see what to do after launch. In Shakedown, the current instruction changes as each part of the lesson succeeds. The guide explains a visible instrument. If a required control is unavailable, the player learns what to do next.

## Boundaries

- Use existing lesson trackers and live readings. Keep the existing snapshot fields, input bindings, seat rules, mission IDs, checkpoints, thresholds and physics.
- Keep the first screen quiet. Give the current action priority over the lesson summary and advanced readings. Retain the existing detail, hint and instrument controls.
- Keep the sprint to native training, shared mission selection copy and read-only lesson text. Other stations, combat, new assists and settings are outside this pass.

## Acceptance

1. Launch with `cd /home/flax/games/spaceship-sim-v3 && make play`. Compare both training summaries and launch Ship Shakedown in solo mode.
2. Claim Helm, arm, check the display, turn and settle, slide and stop, build speed, then coast and turn away from travel. The same step must appear on the strip and guide. Check the early cut, early hold reset, premature map request and an occupied seat.
3. Check that later prompts distinguish the selected destination from the lesson destination, wait for a real latch clearance and explain display recovery. Preserve all 12 certification checks, including skip, retry, overshoot and blackout.
4. Check compact 1280×760 and wide 1920×1080. Record simulation, native integration, rendered evidence, hardware and human results separately in [the ledger](TEST_EVIDENCE.md).

## What to try

Start in **Cadet**. The amber line is the next action. The line below shows progress or the reason you need to wait. The guide on the side explains the instrument for this lesson. Press **?** to inspect a reading or **V** to see more detail. **F11** toggles navigation once it becomes available.

For the first human check, launch **Mission 0 · Ship Shakedown** with a new pilot. Let them fly through the slide and coast without coaching. During the coast, ask them to point out which marker shows where the ship faces and which shows where it is moving. Record the first instruction they cannot follow, the lesson number and what the display says at that moment. Do not count a skipped lesson as passed.

## Repeatable checks

Run from this checkout. The two smoke runs use the native menu, simulated key presses and an isolated local game session. They finish only after the simulation reports the expected outcome. Engineering and Ops actions and the ShipOS command use the existing script interface. Button use, typing and physical controls still need a person.

```sh
python3 -m unittest discover -v -s tests -p 'test_s69*.py'
python3 -m unittest discover -v -s tests -p 'test_s4[89]*.py'
godot --headless --path cockpit --script res://tests/test_guided_shakedown.gd
python3 -m tools.training_smoke tutorial_01
python3 -m tools.training_smoke shakedown_00
```

Add `--trace` to a smoke run to keep the complete sequence of displayed snapshots, key events and acknowledgements under `build/training-*/`. Shakedown checks all 12 individual lesson results, including the assisted turn, transfer from Buoy Alpha to Buoy Beta, docking and display restoration. First Flight checks assist takeover and the two-second hold at the beacon.
