# Tutorial and cockpit clarity

From the canonical checkout, launch **Ship Shakedown** from Skirmish & Training Drills.

```sh
cd /home/flax/games/spaceship-sim-v3 && make play
```

Choose **First Flight · Approach a beacon** in the same menu for the shorter exercise. Use keyboard and solo mode for the first pass.

## Walkthrough

| Lesson | Action and visible result |
|---|---|
| Start and calibrate | Press Enter to claim Helm. Release flight controls and press Enter again to arm. Turn 5° with an arrow key or use the calibration button. The turning lesson opens. |
| Turn and settle | Turn 20°. Switch attitude hold off with Y for 1.5 s, then switch it back on. Release turn input and wait for the ship to settle. |
| Slide without turning | Press 0 and move 8 m with the maneuvering keys. Apply the opposite key to slow. Watch the drift hold stay at 0.35 m/s or less for 1.5 s. Space cuts and requires a new arm. |
| Build speed and coast | Accelerate toward Buoy Alpha to 28 m/s, then press 0. Hold at least 25 m/s for four seconds. Turn 35° from travel while coasting above 20 m/s to see the nose marker separate from the travel arrow. |
| Brake and match motion | Turn toward the coral X and apply thrust only after aligning. Stop near Alpha, then match the moving Buoy Beta. Check speed relative to Beta. |
| Manage heat and find the marker | Use Engineering F6 for radiator and purge controls. Use Ops F7 to claim the watch if open, ping for Drift 03 and return to Passive. Wait for the ping to end. |
| Dock and recover the display | At Drydock Collar 02, use the scope to read position, alignment and speed. Press L when ready. The next drill releases the latch and switches off the HUD. Press F1 and enter `hud on`. Return to Helm and slow the drift. K cancels drift while armed. X cancels assist. |
| First Flight | Claim and arm, then press G to approach the beacon or fly manually. X gives manual control during assist. Hold inside 25 m below 0.5 m/s for two seconds and look for Approach Complete. |

The Spotlight uses the lesson's plain title, action, confirmation and recovery hint. Shakedown's progress counts passed lessons separately from skipped lessons. Docking uses the authoritative latch cue. The approach panel distinguishes estimated coast time from a staged rendezvous plan.

## Surface inventory

| Surface | Coverage |
|---|---|
| Native Helm and navigation | Readout consolidation covers destinations, assist modes, course labels, the orientation inset and alert placement. This pass adds action-first First Flight prompts and player-facing completion time. |
| Mission 0 and Spotlight | Twelve lesson titles and instructions, live progress, cooling and blackout alerts, and when the main-drive readout opens. |
| Menus and briefings | Renamed the two training choices. Campaign briefings, equipment menus and Replay Studio were outside this pass. |
| Docking and Last Berth | Consolidated explicit latch readiness, blocking reasons and manual approach timing. |
| Browser Helm | Assist buttons and status, arrival mode choices and the docking readout. |
| Other browser stations | Reviewed the shared shell and station entry points. Ops uses abbreviated tracking and approach terms. Engineering uses breaker and bus labels. Command and Tactical expose watch language. ShipOS uses literal command names, and Studio reuses the station widgets. This pass kept those interfaces outside the edit. |

## Verification and human check

Run the headless cockpit suite with `godot --headless --path cockpit --script res://tests/test_cockpit.gd` and the simulation suite with `python3 -m unittest discover -v -s tests -p 'test_s4[89]*.py'`. Browser evidence and local keyboard-launch traces are in `build/tutorial-clarity/`. The Shakedown launch reached the turning lesson by keyboard. First Flight accepted assist, returned control to Helm on X, then completed the beacon hold after assist resumed. Both traces replayed exactly. The default headless player window logged polygon rendering errors at its small dummy size. The dedicated cockpit checks at the supported sizes passed separately.

For acceptance, start cold at 1280×760 and again at 1920×1080. Ask the player to name the key to start each lesson, explain where the ship points versus where it travels, recover from a premature cut and describe the sign that each action worked. Record where text was clipped or a choice needed coaching. Human play, physical controls and native graphical presentation remain pending for this patch.
