# Manual pilot · Sprint 1 controls

One keyboard, one local pilot, no device setup required. Python is authoritative. Godot sends complete demands, never changes pose or infers ownership. See [flight lab](SIM_CONTRACT.md) for axes, limits and fixture.

| Action | Keyboard | Body intent |
|---|---|---|
| Claim / release | Enter / Backspace | Explicit session action |
| Pitch up / down | ↑ / ↓ | −Y / +Y rate |
| Yaw left / right | ← / → | +Z / −Z rate |
| Roll right / left | E / Q | +X / −X rate |
| Translate forward / aft | W / S | +X / −X RCS |
| Translate left / right | A / D | +Y / −Y RCS |
| Translate up / down | R / F | +Z / −Z RCS |
| Throttle | ] / [ | ±10 percentage points per press, ignore key repeat |
| Full / idle | 1 / 0 | Set 100% / 0%. Idle preserves rotation and RCS |
| Hard cut / arm | Space / Enter while claimed and neutral | Latched zero on all outputs / separate deliberate arm |

Opposite keys cancel. Release zeros that axis. Normalize combined vectors above unit length on both sides. Throttle holds its selected setting while refreshed. Claim and arm require distinct presses. Start with Enter, release, verify PILOT and neutral, press Enter again. Use the [timed exercise](SIM_CONTRACT.md) with A, D, 1, 0, left arrow, 1, Space. Show nose, velocity, beacon direction, range, relative speed, signed closing, mode, requested/available/actual output, reserve and reason together. Verify each sign with a fresh backend transition and displayed response.

## Server arbitration

- Connect as observer. Claim only an empty seat. Deny occupied claims and unowned control. Bind to connection, session and epoch. Release or disconnect clears held demand, latches cut and relinquishes the seat. Reconnect starts unassigned. Restart invalidates all prior sessions.
- Use strictly increasing positive integer sequences per connection. Reject stale epoch, wrong session, replay, future seen_tick or input older than 15 ticks. An authenticated fresh-sequence cut from the owner may use an old snapshot. Validate finite throttle in [0,1] and axis components in [−1,1]. Reject malformed values without refreshing held demand. Return explicit reasons. Record every sequence at most once as applied.
- Drain in receive order each boundary. Owner cut wins over arm and input for that boundary, even if throttle arrived later. Otherwise apply the newest valid complete input, acknowledging displaced inputs as superseded. Reject simultaneous arm and nonzero input. Every new claim, release, cut or expiry invalidates neutral readiness. Require a neutral input referencing a snapshot at or after that event, applied on a later boundary, then a fresh neutral arm packet on a subsequent boundary. Only apply motion on ticks after arm with seen_tick at least the current arm tick. Deny earlier samples even with a new sequence. Never restore a pre-cut setting. Cut sets delivered drive, translation and commanded rates to zero at the accepting boundary and stops both debits. Preserve velocity. Retain the original request in the event log.
- Send on change and refresh at 20 Hz even when neutral. While armed, start the watchdog on arm and reset it only on valid applied input. For the last refresh at k, expire at the start of k+15 or after 250 ms monotonic silence, whichever comes first. Evaluate expiry before new packets. Deny arm and motion on that boundary. Expiry latches cut and clears demand. An expired stream cannot re-arm itself. Log wall-triggered events for deterministic replay. A neutral input while cut may establish readiness but cannot move the ship.
- Focus loss, device removal or stale telemetry (250 ms without a newer revision) clears local demand and sends cut immediately if connected. Show STALE and freeze on loss of telemetry. Stop refresh until fresh state and neutral controls return. Lost links fall back to server expiry. Suppress held keys and non-neutral hardware on return. Require deliberate re-arm and a new claim if ownership was lost.

## Review cases

Inject duplicate sequence, wrong epoch, observer throttle, non-finite axis, 1.01 throttle, same-tick cut and full thrust, 14 vs 15 silent ticks, blocked reader, reconnect and restart. Check ack reason, ownership, delivered force, velocity and reserve through recovery. Reject a stale throttle even after re-arm. Compare a neutral coast with a cut during rotation.

Physical spike is separate. Record stick and throttle model, OS and Godot detection, raw extrema, centres, inversion, configurable deadzone/curve, low/mid/full throttle, idle drift and unplug under load. Map to the same signed demands. No automatic device takeover. Keyboard remains usable after neutral recovery. Cockpit owner revisits defaults after actual device measurements.

Manual only. Future assist must use the same seat, expiry, limits and cutoff. Before adding it, Flax must choose takeover semantics and test manual interruption, lost target and visible timeout. No assist, crew controller or ShipOS implementation here.

## Device profile

Pass a JSON profile by absolute path, for example `make cockpit ARGS="-- --device-profile /path/to/stick.json"`. F2 explicitly selects the available profile. The controls panel shows mapping and raw activity. Each axis can name a different Godot device, so a separate throttle or pedals can use the same input path. Supported channels are `roll`, `pitch`, `yaw`, `forward`, `left`, `up` and `throttle`. Missing channels request zero. The following values illustrate the format. Replace device names and axis indices with the ones measured on your own devices.

```json
{
  "roll": {"device": "Your stick", "axis": 0, "center": 0.02, "deadzone": 0.08, "curve": 1.3},
  "pitch": {"device": "Your stick", "axis": 1, "invert": true},
  "yaw": {"device": "Your pedals", "axis": 0},
  "throttle": {"device": "Your throttle", "axis": 2, "min": -1, "max": 1, "invert": true, "guid": "<optional-guid>", "role": "throttle"}
}
```

Axis bindings accept a unique Godot device name, numeric ID, or optional persistent hardware `"guid"` + `"role"` (`"flight_stick"` | `"throttle"`). Signed channels use a calibrated centre between min and max. Throttle uses its idle and full endpoints. Missing or ambiguous devices leave the keyboard available; when duplicate sticks share names/GUIDs after reconnect, `resolve_devices()` flags `needs_role_confirm` and prompts `F8` (`NEXT FLT`, `NEXT THR`, `SWAP ROLES`, `DUAL VKB PRESET`, `CONFIRM ROLES`) rather than guessing. With a real stick and throttle, record each model, raw axis extrema, centre, idle, low/mid/full thrust and the unplug/replug result before accepting the profile.

## Phase 2 Expanse RCS, Bridge & Fixed Forward Weapons (`flight_lab_02`–`expanse_transit_01`)

- **Propulsion split:** In `expanse_v1` scenarios (`expanse_transit_01`, `encounter_01`), the main torch drive pushes strictly forward along hull `+X`. RCS thrusters handle 3-axis fine translation positioning (`W/S/A/D/R/F`) and rigid-body rotational torque (`↑/↓/←/→/Q/E`) with `SAS` rate damping (`Y`). Any manual flight input during assist exits cleanly to `MANUAL` (`manual_takeover`).
- **Expanse flip-and-burn & nose alignment:**
  - `B` (`FLIP_RETROGRADE` / ShipOS `flip`): Uses RCS torque only to flip nose 180° opposite relative velocity so the pilot can light the main drive on manual throttle to decelerate.
  - `N` (`ALIGN_TARGET` / ShipOS `align [target]`): Uses RCS torque only against public `tracks` bearing to point the nose onto the selected contact.
  - `G` (`GOTO_TARGET`), `H` (`HOLD_ATTITUDE`), `K` (`KILL_VELOCITY`), `X` (`abort_assist`), `L` / `U` (`dock_latch` / `undock`), `T` (`tether`).
- **Fixed forward guns / railgun & torpedo tubes (`0°` gimbal):** Offensive spinal weapons (`weapon_mount: FIXED_FORWARD`, `weapon_gimbal_deg: 0.0`) are bolted strictly along nose `+X` with zero turret gimbaling. Press `P` (or ShipOS `fire` / Ops `FIRE RAIL`) to launch kinetic slugs straight along nose orientation with Newtonian `-X` recoil; `ENGAGE_AUTHORIZED` refuses to shoot when off boresight (`off_boresight_align_nose`) until Helm rotates nose onto target (`boresight_err_deg <= ~2.6°`). When holding `Ops`, press `/` (or ShipOS `torpedo [target]` / Ops `FIRE TORP`) to cold-eject forward guided torpedoes onto non-occluded locked tracks (counterable by target `DEFEND_POINT` PD and `CM` decoy flares).
- **Bridge cameras, CIC Helm panels, Dual-VKB Roles, Active PING, Subsystem Targeting, Engineering Standby, Field Recovery, G-LOC, Wingmen, Antigravity SDK & ShipOS:** Toggle flanking **CIC Heading/Attitude (`Navball`)** and **3D Spatial Course Plot (`SpatialPlot3D`)** wings via `F11` (left-drag `< 5 px` clicks pick a 3D contact target or ecliptic plane `CUSTOM XYZ`, Shift-click or right-click drops a `via` waypoint, drag to orbit `ORB`, scroll wheel to zoom `AUTO/1..250 km`, preview `ACCEL/FLIP/BRAKE` + `dV` budget in `BurnTimeline`, click `PING` to emit a 3s `1.0 MJ` active LIDAR pulse wave resolving `BEARING_ONLY` contacts, click `ADD WPT`/`AVOID`/`CLR WPT` for up to 4 multi-leg waypoints & planetoid hazard bypass, plus top 360° compass tape with bearing ticks, `PRO/RET/TGT/HOLD/+NRM/-NRM/KILL V/ABORT`, heading/pitch steppers, `RENDEZVOUS/FLYBY/ORBIT/DOCK` profiles & throttle caps, automatic centered terminal `DockingScope` reticle inside `250 m` / `DOCK_ALIGN`, and clean mutually-exclusive `CIC/ENG/OPS/SHIPOS/HOTAS/CAM/HUD` dock strip); use two-column `Ops` CIC (`F7`) to orbit/pick on `OpsMap3D`, click the **Contact & Threat Roster**, click subsystem target pills (`AUTO/DA/RC/PD/SN/RD/CS`), or issue wingman orders (`WNG ESC`/`WNG DCK`/`WNG MAN`); use two-column `Engineering` CIC (`F6`) for live 5-band `EngMeters` gauges, click-to-patch hull subsystem schematic, Standby policies, and berth services; configure Dual-VKB roles & curves in `F8`; cycle `C` through `HELM_COCKPIT -> CONSOLE_LOOK -> ORBIT_EXTERIOR -> TARGET_TRACK`; cycle `Z` (`5 / 25 / 100 km`) on the 3D `Ops` tactical holomap (`F7`); cycle `O` across `TARGET_REL -> SECTOR_INERTIAL -> BODY_ORBIT` for client-side trajectory/flip visualization (`_motion_panel` computes closing Brachistochrone stopping margin `BRK / FLIP & BRAKE!` from `main_max_n`/`mass_kg`, while `FlightView` flashes `_fx_beam` on weapon/PD events); watch `STRESS` / peripheral G-LOC vignette during sustained burns (`>= 0.99` caps drive availability at `0.25` until `crew_stress <= 0.65`); pass `--ship <ship_id>` on multi-ship fleet scenarios (`fleet_coop_01`, `skirmish_pvp_01`); use `EngineeringPanel` hull schematic or ShipOS `patch <subsys>` for `90`-tick underway repairs (up to `0.75`; `DESTROYED` still requires docked `repair`); use `OpsPanel` `WNG ESC`/`WNG DCK`/`WNG MAN` or ShipOS `wingman <ship> <escort|dock|manual> [target]` to task unowned allied wingmen (auto-yields on human `helm` claim); enable `--nl-provider antigravity --nl-backend gemini|local_openai|litert` cleanly off-tick to preview `[ANTIGRAVITY_SDK]` structured draft banners before confirming; attach an optional TCP AI crewmate on `--seat engineering|ops` via `python3 -m tools.agy_crew_agent` (human chat `"stand down"`, `"release <seat>"`, `"yield <seat>"`, `"i got <seat>"`, or claiming the seat forces immediate release); press `~` / `F1` for ShipOS (`say <msg>`, `plan <phrase>` / `ask <phrase>` + `confirm`/`cancel` or `[ENTER]`/`[ESC]`, `prograde`, `heading <hdg> [pitch] [roll]`, `plot <target|x,y,z> [thr%] [mode]`, `addwpt <x,y,z>`, `avoid`, `clearwpt`, `exec`, `clearplot`, `ping`, `targetsub <auto|subsys>`, `ship <id>`, `standby <manual|thermal|combat|silent|limp>`, `patch <subsys>`, `wingman <ship> <order> [target]`, `cruise <1|4|8>`, `service <refuel|coolant|repair|rearm>`, `berth <id>`, `contract <id>`, `save`).
