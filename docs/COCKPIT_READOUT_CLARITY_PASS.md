# Cockpit readout clarity

Local presentation patch based on `a51153e` on `codex/cockpit-readout-clarity` in `/home/flax/games/spaceship-v3-cockpit-review`.

Helm now spells out heading and pitch, names the turn and drift controls, and explains the stability button by tooltip. Navigation destinations, reference frames, assist modes and phases, course arrival modes and hazard names use display labels. The footer shows a mission title and readable hull/loadout names. The internal tick counter is omitted from that footer. Commands, identifiers, snapshots and saves retain their original values.

The existing alert stack moves below the orientation inset when their rectangles intersect. Hiding the inset restores the original alert position. No additional panel was added.

## Checks

```sh
godot --headless --path cockpit --script res://tests/test_readout_clarity.gd
godot --headless --path cockpit --script res://tests/test_cockpit.gd
```

Run from this worktree. Focused checks covered actual 1280×760 and 1920×1080 root viewports, readable labels, compact navigation width and alert/inset separation. Logs are in `build/readout-clarity/`. Existing cockpit expectations were updated for the two changed display strings. Generated `.uid` and `.import` files remain outside the deliverables.

## Human playtest

Pending. Launch `make cockpit ARGS="--scenario tutorial_01"`, open CIC and the orientation inset, then compare both window sizes. Without referring to command names, identify the current heading, destination and assist phase. Confirm that a new alert remains readable beside the flight view and never covers the inset. No graphical capture or human readability result is claimed from the headless checks.
