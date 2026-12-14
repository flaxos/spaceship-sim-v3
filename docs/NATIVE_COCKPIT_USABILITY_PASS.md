# Native cockpit usability pass

This local pass starts from `b852b3e107afaf9f936bcbb2214d4ccfe2a97c0c` and is isolated from unrelated edits in the original checkout. It changes cockpit presentation in `project.godot`, `helm.gd` and `instruments.gd`, adds `tests/test_native_usability.gd`, and settles the headless window size before the existing cockpit suite creates controls. Prior work remains in the original checkout and is not included in this branch.

## Observed and changed

The actual root viewport reported 1280×760 for both a 1280×760 window and a 1920×1080 window with the existing `canvas_items` setting. Native sizing now gives the rail solver the full window dimensions. The compact layout keeps its original pixel dimensions and text sizes. Existing font-scale settings remain available.

`tutorial_01` and `shakedown_00` open with a compact range, speed and thrust ribbon and closed CIC wings. The existing progressive Mission 0 gates remain. V or the HUD button expands the readings in one action. The CIC button opens the available navigation panels. Later telemetry preserves these choices until a new sortie epoch.

At 1280×760, ShipOS occupies the left rail. Helm Nav hides while the terminal covers it and returns when the terminal closes. At 1920×1080, the existing solver puts ShipOS beside Helm Nav and both remain visible.

## Focused verification

Run from the repository root.

```sh
godot --headless --path cockpit --script res://tests/test_native_usability.gd
godot --headless --path cockpit --script res://tests/test_cockpit.gd
```

The focused test passed using the actual root viewport at both sizes. It checked tutorial defaults, one-action expansion, retained player choices, terminal overlap and restoration, and ordinary sortie defaults. The original pass's logs and viewport probe are under `build/native-usability/` in the original checkout.

The cockpit suite passed after its headless startup was updated to settle at 1280×760 before creating controls. Native headless windows initially report 100×100. Creating the full cockpit at that size produced polygon errors, recorded in `cockpit.log`. The prior canvas configuration and a settled native viewport both ran without those errors. The original pass's final run is in `cockpit-final.log`.

No display connection was available in this shell, so matched graphical captures, visual text readability, high-DPI/4K behavior and physical controls were not tested.

## Human acceptance check

Launch `make cockpit ARGS="--scenario tutorial_01"`. At 1280×760 and 1920×1080, read the opening ribbon, expand HUD and CIC once, then open and close ShipOS. Confirm legible text, useful extra space at 1080p, unobscured terminal controls and restored navigation after closing the terminal.
