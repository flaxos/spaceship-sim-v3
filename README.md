# Spaceship Sim V3

Fly one ship to a stationary beacon using a keyboard and an original Godot helm. Python owns motion, pilot authority, thrust and the flight clock. Godot sends input and draws the view from snapshots.

## Launch the flight lab

From this folder with Python 3.12, Godot 4.4 and Make available, run:

```sh
make cockpit
```

The launcher opens a private loopback server on an OS-assigned port and starts the cockpit. Press **Enter** to claim the seat, release the key, then press **Enter** again when the helm invites you to arm. Press **Space** for an immediate latched cut. Ordinary idle (**0**) lets you rotate and use RCS while you coast. **F5** restarts the exercise with a fresh ship and session. Closing the window ends the local run. Use `GODOT=/path/to/godot` to select an executable.

## First approach

The amber diamond marks the beacon. The reticle marks your nose. The cyan velocity marker shows how the ship is actually moving relative to the beacon. A marker at the window edge points toward an off-screen direction. Signed closing speed becomes positive as range falls. Finish within **25 m**, moving below **0.5 m/s** for **3 s**. These are provisional playtest thresholds.

1. Take about 15 seconds to find the beacon and controls. Hold **A** for 5 s, coast for 5 s, then hold **D** for 5 s. This moves the ship about 5 m left and cancels the lateral drift.
2. Press **1** for full drive. At roughly **30 m/s** (30 s), press **0**. The ship continues toward the beacon.
3. During the coast, hold **←** for about **6 s** to turn through 180°. Watch the velocity marker and range while the beacon moves aft. The coast lasts about 90 s in total.
4. With the nose pointing against your travel, press **1** when range reaches about **450 m**. Watch relative speed fall. Press **Space** as it approaches zero. If a correction is needed, return controls to neutral, re-arm and use short RCS taps. The helm confirms arrival after the dwell.

| Control | Action |
|---|---|
| ↑ / ↓, ← / →, E / Q | Pitch up/down, yaw left/right, roll right/left |
| W / S, A / D, R / F | Translate forward/aft, left/right, up/down |
| ] / [, 1 / 0 | Raise/lower throttle by 10 points, full/idle |
| Space, Enter, Backspace | Cut, claim or neutral re-arm, release |
| F2, F5 | Select configured stick or keyboard, restart |

To try the capped variant, run `make cockpit CEILING=0.3`. Press **]** six times from idle. The drive panel should show 60% wanted, 30% delivered and 300 N. Use the uncapped fixture for the timed approach.

## Verification

```sh
make flight-test
make flight-smoke
make flight-smoke ARGS="--approach --graphical"
```

The Python suite exercises analytic motion and control boundaries. The native smoke launches the real scene, injects keyboard events, replays recorded boundaries and measures key-to-drawn-telemetry latency. The extended run adds a timed keyboard approach and 18,000 attached simulation ticks. Graphical mode needs a local display. Each smoke invocation writes a new directory under `build/` with server, cockpit, timing and replay evidence. To record a pilot session, create a fresh directory and run:

```sh
mkdir -p build/pilot
make cockpit ARGS="--server-trace build/pilot/server.jsonl --stats build/pilot/timing.json -- --trace $PWD/build/pilot/cockpit.jsonl"
python3 -m flight_lab.replay build/pilot/server.jsonl
```

Record the build from `git rev-parse HEAD`, input source, first finish time and pilot observations alongside the trace. The [evidence ledger](TEST_EVIDENCE.md) separates automated, native, hardware and human results. See the [control and device guide](INPUT_AND_ASSIST.md), [physics and protocol](SIM_CONTRACT.md), [Sprint 1 brief](SPRINT_01_MANUAL_FLIGHT.md), [Sprint 0 baseline](SPRINT_00_FOUNDATION.md) and [game design](GDD.md).
