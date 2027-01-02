# Spaceship Sim V3

Fly a hard-sci-fi ship in 3D, take a bridge seat with friends, or build a persistent career in Sol. Python owns the simulation and pilot authority. Godot, the web cockpit and ShipOS send intents and display server state.

[Documentation index](docs/README.md) · [Current Living Sol sprint status and A3 handoff](docs/persistent/LIVING_SOL_ADVENTURES_ROADMAP.md#current-sprint-status)

## Play the game (Main Menu & Mission Select)

From this folder with Python 3.12, Godot 4.4.1 and Make available, start the game cleanly into the live 3D **Main Menu & Mission Select**:

```sh
make play
# or directly:
./play.sh
```

From the Main Menu you can select any **Campaign Mission (`M1–M14`, *Iron in the Dust*)**, **Living Belt Sandbox (`sector_sandbox_v2`)**, **Skirmish & Training Drills** (including `tutorial_01` and `squadron_2v2_01`), **Persistent Universe (`/universe` & native Godot `OrbitalTransferPanel` parity: Simple/Advanced Mode, Active Mission Card with Story fallback, Local-First Job Board, Live Burn & Refinery Meters + Synthesized Bridge Audio, My Fleet Overview & 1-Click Bridge Switch, Visual Shipyard & Sol Range Calculator, Interactive Faction Story Arcs, and `fire_solution` Tactical HUD)**, **Creation Suite (`/creator` & in-game Creator Workspace)**, **Multiplayer Join**, **Drydock 2.0** (drag-orbit 3D outfitting), graphical Dual-VKB **HOTAS Wizard 2.0**, **Settings** (`DEFAULT`/`HIGH_CONTRAST`/`TRITANOPIA`, UI font scale, 5 audio buses), `Solo` vs `Multi-Crew` mode, `Rookie | Spacer | Belter Hardcore` difficulty, or open any saved `server.jsonl` trace in **Replay Studio 2.0**. Clicking **LAUNCH SORTIE** automatically starts the local Python simulation server over Wire `v=3` and drops you straight into the cockpit; press **`ESC`** (or click **`MENU`** on the CIC dock) in-game at any time to **Resume**, **Restart Mission (`F5`)**, **Return to Main Menu**, or **Quit**.

For direct CLI flight-lab launches (bypassing the Main Menu), run:

```sh
make cockpit
make cockpit ARGS="--rendering-driver vulkan --scenario tutorial_01"
```

The CLI launcher opens a private loopback server on an OS-assigned port and starts the cockpit (`--single-window` on desktop Linux X11; pass `ARGS="--rendering-driver vulkan"` if NVIDIA OpenGL triggers XCB queue aborts). Press **Enter** to claim the seat, release the key, then press **Enter** again when the helm invites you to arm. Press **Space** for an immediate latched cut. Ordinary idle (**0**) lets you rotate and use RCS while you coast. **F5** restarts the exercise with a fresh ship and session. Closing the window ends the local run. Use `GODOT=/path/to/godot` to select an executable.

## First approach

Run `make cockpit ARGS="--scenario flight_lab_01"` to start this exercise. The amber diamond marks the beacon. The reticle marks your nose. The cyan velocity marker shows how the ship is actually moving relative to the beacon. A marker at the window edge points toward an off-screen direction. Signed closing speed becomes positive as range falls. Finish within **25 m**, moving below **0.5 m/s** for **3 s**. These are provisional playtest thresholds.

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
| G / H / K / J / I / X | Engage `GOTO_TARGET` / `HOLD_ATTITUDE` / `KILL_VELOCITY` / `ORBIT_HOLD` (`J`) / `DOCK_ALIGN` (`I`), abort assist (`flight_lab_02`+) |
| B / N / P / `/` | RCS `FLIP_RETROGRADE` (`B`), RCS `ALIGN_TARGET` lead lock (`N`), fire fixed forward railgun (`P`, 0° gimbal), launch guided torpedo (`/` ops) |
| L / U | Hard-latch docking collar / undock (`last_berth_01`, `orbital_skirmish_01`) |
| Y / T / M / ; | Toggle `SAS` (`Y`), attach/detach tow tether (`T`), launch countermeasure (`M` ops), ack all alerts (`;`) |
| `~` / F1 | Toggle ShipOS command, crew chat (`say ...`), standby & phrase-plan (`plan ...` / `[ENTER]` / `[ESC]`) drawer |
| F3 / F6, F4 / F7, F11 | Claim/release `Engineering` (`F3`) & `Ops` (`F4`); toggle non-overlapping CIC drawers `Engineering` (`F6` gauges & hull-node patch schematic) / `Ops` (`F7` holomap pick, contact roster & subsystem targeting) / `CIC Helm Nav/Plot` (`F11`; drag 3D holotable to orbit, left-click target/coord, Shift/right-click `via` waypoint, burn timeline, docking scope inside `250 m`) |
| F8, V, C, Z, O | HOTAS Dual-VKB role binding & curves (`F8`), cycle HUD declutter (`V`), cycle camera (`HELM`/`CONSOLE_LOOK`/`ORBIT`/`TARGET`), cycle 3D map zoom (`Z`), cycle orbital frame (`O`) |
| Tab, `,`/`.`, F9, F10 | Cycle locked target (`Tab`), step safe cruise `1x/4x/8x` (`,`/`.`), quick save checkpoint (`F9`), cycle fleet ship (`F10`) |
| F2, F5 | Select configured stick or keyboard (`F2`), restart server and cockpit (`F5`) |

To try the capped variant, run `make cockpit CEILING=0.3`. Press **]** six times from idle. The drive panel should show 60% wanted, 30% delivered and 300 N. Use the uncapped fixture for the timed approach.

### Scenarios and multi-station hosting

Select any validated scenario via `ARGS="--scenario <id>"`:
- `flight_lab_01` — Sprint 1 manual flight & wire v1 baseline
- `flight_lab_02` — Sprint 2 coupled mass/power/thermal systems, flight assist & ShipOS
- `tutorial_01` — Sprint 4 5-minute guided onboarding (move, burn, brake, `~` ShipOS)
- `last_berth_01` — Sprint 3 two-seat degraded-bank approach, hard latch or safe abort
- `rescue_01` — Sprint 5/6 moving-target intercept, rescue dwell, and physical salvage/tow tether
- `encounter_01` — Sprint 5/6 three-seat (`helm`, `engineering`, `ops`) contested transit with sensor tracks, countermeasures, stealth radiators, and subsystem mission-kills
- `expanse_transit_01` — Sprint 6 rigid-body rotational inertia + `SAS`, `60 km` `1.2G` brachistochrone torch flip-and-burn, retractable radiator heatsink, and G-stress
- `sector_01` — Sprint 8 connected multi-station Belt Sector (`tycho_depot`, `ceres_relay`, `pallas_refinery`, `dead_rock_salvage`, `raider_patrol`) with localized `ceres_rock` orbital gravity, safe `4x`/`8x` cruise compression, timed dock services, contracts, `--hull <lab_courier|heavy_tug|corvette_escort>`, and `--sector-save`/`--load-save` checkpoints
- `orbital_skirmish_01` — Sprint 12 Ceres orbital skirmish featuring a `gravity_bound` orbiting station (`ceres_orbit_hub`), friendly PD escort wingman (`escort_wingman`), and maneuvering Expanse AI raider (`raider_corsair`) with CM flares & subsystem-coupled thrust
- `fleet_coop_01` — Sprint 9 two-ship cooperative response (`vanguard` `corvette_escort` + `mule_tug` `heavy_tug` vs `raider_corvette`, continuous mid-burn save)
- `skirmish_pvp_01` — Sprint 9 two-ship Fog-of-War duel (`rocinante` vs `opfor_corvette`) using identical `ShipActor` rules, cold-running radiator stealth, `ALIGN_TARGET`, and fixed 0°-gimbal forward railguns (`--ship <ship_id>`)

Run a local or token-authenticated LAN host (optionally with Horizon Wire `v=3` compression `--wire-v3`, ship binding `--ship <id>`, or opt-in loopback/Antigravity LLM advisor `--nl-endpoint http://127.0.0.1:11434/api/chat --nl-model llama3.2` or `--nl-provider antigravity --nl-backend gemini|local_openai|litert`) and optionally attach an external AI crewmate over standard TCP (`--seat engineering|ops`, never `helm`):

```sh
python3 -m flight_lab.dedicated --scenario squadron_2v2_01 --crew --difficulty spacer --join-token local-crew-secret --ready-file build/ded_ready.json --web-gateway --web-port 8765
python3 -m flight_lab.host --scenario encounter_01 --crew --wire-v3 --difficulty spacer --join-token local-crew-secret --web-gateway
python3 -m flight_lab.api_gateway --sim-host 127.0.0.1 --sim-port <port> --sim-token local-crew-secret --web-bind 127.0.0.1 --web-port 8765
python3 -m flight_lab.shipos_cli --host 127.0.0.1 --port <port> [--ship <ship_id>] --token local-crew-secret
python3 -m tools.agy_crew_agent --host 127.0.0.1 --port <port> --seat engineering [--ship <ship_id>] --token local-crew-secret
python3 -m tools.hw_panel_bridge --host 127.0.0.1 --port 8765 --token <web_token> --ship rocinante --claim-seats engineering --emit-leds
```

When `--web-gateway` is enabled (loopback `127.0.0.1:8765` by default; pass `--web-bind 0.0.0.0` explicitly for LAN tablets), open `http://127.0.0.1:8765/` (or scan the QR / 6-digit Pairing PIN from **PAIR / AUTH**) to access the zero-build Multi-Station Web Cockpit: **`/`** (Station Hub), **`/term`** (ShipOS Terminal), **`/engineering`** (6-Deck DC Tablet), **`/ops`** (Tactical Holomap & Fire Control), **`/helm`** (Astrogation & Guarded Master CUT), **`/command`** (Captain's Pad & Squadron C2), and **`/studio`** (Drag-and-Drop Custom MFD Wallboard Composer), backed by `/api/v1/openapi.json` and `/api/v1/asyncapi.json`.

## Persistent Universe & Built-In Creation Suite

Start a local Sol Persistent Universe (`PU-00..PU-51` + Track G `F-01..F-04`: 5-beat career opener, cockpit radio chatter & payoff cards, running-cold stealth/faction heat/port amnesty, and 6 faction story arcs with persisted unlocks; `3`-ship starter fleet, Wire `v=4` `/ws/v2/stream`, `/universe` Web cockpit, and 3-context native Godot shell) or open the zero-build `/creator` Creation Suite (`CS-01` Shipyard Studio, `CS-02` Visual Mission Editor, `CS-03` Story & Campaign Graph Editor, `CS-04` Boss-Mode Live Director, `CS-05` Attribute, AI & Economy Data Studio, `CS-06` Star System & Celestial Catalogue Builder, `CS-07` 3D Kitbash, Hardpoint Socket Gizmos & Audio/VFX Tweaker, and `CS-08` Proving Grounds, Replay Director & `.ssv3pack` Mod Manager):

```sh
make universe ARGS="--catalogue sol"  # Quickstart Sol when creating a fresh save
make universe-stop     # Graceful checkpoint & stop
make universe-spawn    # Spawn additional player ship or upgrade legacy DBs (--ensure-starter-fleet)
make universe-wipe     # Admin pre-wipe backup & clean reset
make creator           # Launch standalone Creation Suite (/creator & #suite=cs01..cs08, all 8 tabs LIVE)
make android-apk       # Build & verify signed Android ARM64 PU Companion APK (build/release/)
python3 -m flight_lab.creation_cli duel --alpha bastion_gunship --beta corvette_escort --seeds 16
python3 -m flight_lab.creation_cli pack --pack-id my_mod_01 --version 1.0.0
```

Quickstart reuses the save in its state directory. See the [operations runbook](docs/persistent/PU_OPERATIONS_RUNBOOK.md#3-running-stopping--monitoring-the-server) to choose a separate directory and port for a fresh world.

To join an existing service from `./play.sh`, open **Persistent Universe**, enter its **Server URL** (including the port) and matching **Account Token**, then click **Connect Persistent Universe**. The menu restores the connection next time. **Start & Enter Local Ceres Universe** is available at the default loopback endpoint. If quickstart reports a held save lock, use the running service's URL to connect.

Track H (`G-01..G-03`, `ADR-160..ADR-162`) and **Living Sol Civilian Expansion Phases 1–6 (`ADR-163..ADR-168`)** add opt-in browser alerts & 6-DOF/tow trim on `/universe`, unified `/api/v1/*` + `/ws/v1/stream` bridge station access directly on `:8770` (`/hub`, `/helm`, `/ops`, `/engineering`, `/tactical`, `/command`, `/studio`, `/term`), living industry & multi-stage station development, named crew watches/provisions/conserved dockyard maintenance, zero-sum shipping companies & multi-vessel fleet routes, certified passenger hab berths & scheduled crew rotations, native and mobile civilian coverage with invite redemption, and the landscape-first Android ARM64 Godot `4.4.1` **3D PU Companion APK** (`build/release/spaceship-sim-v3-1.1.0-android-arm64-vc4.apk`, kept untracked in git; AVD & physical ZeroTier device UAT tracked separately in [TEST_EVIDENCE.md](TEST_EVIDENCE.md)).

In the landscape Android cockpit, tap **Orbital** for the live map. Drag to pan, pinch to zoom, and tap a map marker or use the station picker. **Plan route** opens **Voyage**, where you can choose a berth, compute a transfer, approve a profile, adjust standing orders (`AUTO-DOCK`, `FUEL RESERVE`, `MAX TEMP`), and send light-delayed hails. Open **Pages** to find Voyage, Trade, Mining, Service, Career, Events, Connect, **Report Bug / UAT**, and **Sound**. **Trade** opens the active mission card (including 1-tap matching return loads, passenger rotations, and authored journey banners), watch brief & berth bookings, freight board with coaching, custom-quantity spot market, and hub bulletin. **Mining** offers live deposit survey, hold/temp status, editable extraction quantity, and 1-tap asteroid rendezvous. **Service** provides fuel/repair, Drydock cabin/loadout refit, Shipyard purchasing & Sol Range Calculator, crew watches/hiring & subsystem/hull overhauls, science sample delivery/65% transmit, radiation treatment, orbital tender refuel/offload, slingshot racing, convoy escort posting/acceptance, editable hangar transfers, and multi-batch refinery orders. **Career** includes wallet transfers, recent receipts, shipping company founding (editable capital) & fleet routes, charters, fleet switching, and story arcs. **Events** handles interactive incoming hails, civilian encounters, black-box decoding, ambient Sol events, and sector crises. **Connect** supports token show/hide, invite-code redemption, signed-in role readout, and explicit stream reconnect. Read-only `OBSERVER` tokens lock write controls across Cockpit and decks alongside authoritative server RBAC. Tap **Cockpit** or use Android Back to return to the flight controls. **Claim Helm**, then **Arm**, and **Undock** when docked. Tap **Fly** to enable the flight pads. Drag to steer and translate, use **Roll / lift** to switch axes, and drag up on the thrust pad while holding it. Lift each finger to return its input to neutral. **Zero** clears all held input, **Hard Cut** disarms, and **Release** gives up the Helm seat. **Cam View** returns to camera gestures. The [A6M Android parity plan](docs/persistent/ANDROID_FLIGHT_PARITY_PLAN.md) and [evidence ledger](TEST_EVIDENCE.md#android-touch-flight-a6m) list the few remaining admin/workstation-only tools.

For each sideload update, increment `version/code` and change `version/name` in `cockpit/export_presets.cfg`. Match `application/config/version` in `cockpit/project.godot` to the Android version name. Run `make android-apk ARGS='--upgrade-from /path/to/previous-delivered.apk'` to compare against the previous APK. The exporter checks the signing certificate, opens Orbital and Events & Comms with synthetic touch from the packaged Helm scene in headless Godot, and verifies the cockpit version label. For this candidate, install over the existing app and confirm **Android 1.3.0** on Connect and Cockpit. Physical handset acceptance is tracked in the evidence ledger.

See [PU_OPERATIONS_RUNBOOK.md](docs/persistent/PU_OPERATIONS_RUNBOOK.md), [FLEET_ROLES_AND_SHIP_CLASSES.md](docs/FLEET_ROLES_AND_SHIP_CLASSES.md), [TRACK_F_HARDENING_AUDIT.md](docs/TRACK_F_HARDENING_AUDIT.md), [FLIGHT_AUDIT_3692872.md](docs/FLIGHT_AUDIT_3692872.md), [openapi_v2.json](docs/openapi_v2.json), and [asyncapi_v2.json](docs/asyncapi_v2.json) for operations, the 16-hull fleet taxonomy & mapped systems (`ADR-169`), opt-in `--public-hardening` / `create-invite` / `backup-rotate` / `upgrade-check`, flight-dynamics invariants (`ADR-097`), and Wire `v=4` / REST `v2` schemas.

## Verification and release hardening

```sh
make flight-test
make flight-smoke
make flight-smoke ARGS="--approach --graphical"
make crew-smoke
make scenario-smoke
make expanse-smoke
make bridge-smoke
make sector-smoke
make fleet-smoke
make web-smoke
python3 -m tools.verify_assets_hd
python3 -m tools.balance_benchmark
python3 -m tools.soak_benchmark --ticks 36000 --gpu-bench
python3 -m tools.package_release --verify-clean-room
python3 -m flight_lab.replay --summary build/pilot/server.jsonl
godot --headless --path cockpit --script res://tests/test_cockpit.gd
```

Human & Dual-VKB acceptance steps are documented in [UAT_PLAYBOOK.md](UAT_PLAYBOOK.md). [GitHub Actions CI](.github/workflows/ci.yml) runs `lint_lore_copy`, strict 50-scenario audits, and stdlib Python suites on every PR. Use the **Click-to-Pin feedback overlay** (`Alt+F12` / `Ctrl+Shift+F` / `BUG / PIN`) and **Guided UAT Checklist drawer** (`Alt+F11` / `--uat` / `?uat=1` / `UAT` button) during playtests, inspect filed pins via `make uat-inbox`, and check player-facing copy against [docs/LORE_AND_COPY_GUIDE.md](docs/LORE_AND_COPY_GUIDE.md) with `make copy-lint`.

The Python suite exercises analytic motion, systems conservation, assist takeover, `ORBIT_HOLD` circularization & gravity surface impact safety, Hill orbital rendezvous/docking (`g_rel` in `GOTO_TARGET`/`DOCK_ALIGN`), planetoid solid-body LOS occlusion (`gravity.py`, `sensors.py`, `ai.py`), gravity-curved railgun projectiles + tidal lead solver, deterministic NPC tactical AI (`raider_expanse` / `escort_friendly`), active decoy CM sensor spoofing, symmetric ship/NPC forward-ejected guided torpedoes with CM/PD counterplay, underway Engineering `field_patch` (`0.75` cap & checkpoint parity), Expanse high-G `crew_stress` / `g_loc_active` hysteresis & `0.25` drive cap, opt-in same-faction `fleet_order` wingman autonomy & human claim yield, opt-in lazy-imported `google-antigravity` SDK `nl_bridge` structured drafts + external TCP `Engineering`/`Ops` AI crewmate sidecar (`agy_bridge.py`, `tools/agy_crew_agent.py`, `test_agy_sdk_bridge.py`), `gravity_bound` Keplerian stations, docking, sensors, Command Policy, Engineering Standby, ShipOS chat/phrase confirmation, Expanse RCS flip-and-burn, fixed-forward (0° gimbal) `6000 m/s` ballistic railgun lead & LOS angular-rate tracking, declarative hull capability checks, symplectic Velocity Verlet gravity, Belt Sector contracts/cruise/checkpoints, multi-ship Fog-of-War isolation, symmetric ship-to-ship tow tethers, continuous mid-burn checkpoints, Horizon Wire `v=3` lossless keyframe/delta streaming, non-blocking async local-LLM `nl_bridge` translation, and wire framing. `flight-smoke` covers Sprint 1, Sprint 2 (`flight_lab_02`), and Sprint 4 (`tutorial_01` + HUD-out ShipOS drill) with 30/120 FPS replay parity; `crew-smoke` runs two live Godot clients (`helm` + `engineering`) on `last_berth_01`; `scenario-smoke` verifies `rescue_01` and three-seat `encounter_01` via `flight_lab.host`; `expanse-smoke` verifies rigid RCS inertia, radiator thermal stealth, countermeasures, subsystem mission-kills, and `orbital_skirmish_01` (`ORBIT_HOLD`, `[O]` `BODY_ORBIT`, `[Tab]`, maneuvering Expanse AI, decoy CM sensor spoofing, escort PD, 30/120 FPS parity); `bridge-smoke` verifies enclosed 3D `SubViewport` console monitors (`CONSOLE_LOOK`), 3D `Ops` holomap zoom, standby policies & human claim yield, crew chat/phrase confirmation, Expanse `FLIP_RETROGRADE`, and zero-gimbal fixed-forward railgun engagement with 30/120 FPS parity; `sector-smoke` verifies three-seat `sector_01`, declarative hulls, Velocity Verlet gravity, `4x` safe cruise skip with alert/input drop, berth services, contracts, checkpoints, and 30/120 FPS parity; `fleet-smoke` verifies both two-ship `skirmish_pvp_01` (`rocinante` + `--ship opfor_corvette`) and two-ship cooperative `fleet_coop_01` (`vanguard` + `--ship mule_tug`) over Wire `v=3` keyframe/delta streaming (`--wire-v3`), Fog-of-War isolation, wire compression ratios, and 30/120 FPS parity (`test_cockpit.gd` additionally verifies `[O]` orbital HUD prediction frames, ballistic lead pipper, `OpsPanel` target lock preservation / `TRP` ammo / `[OCCLUDED]` / sector actions / wingman order controls, `EngineeringPanel` berth services & `field_patch` countdowns, `ShipOSPanel` unread alert counters & draft advisor badge `[ANTIGRAVITY_SDK]`, `OpsMap3D` target highlight & clamping, HUD alerts/subsystem pills/altitude cautions/G-LOC vignette/`BRK` flip margin, hull-specific 3D silhouettes, planetoid/SOI visuals, 6-DOF RCS plumes, transient 3D weapon/PD beam flash, 3D tow cable, oriented berth collar, and CM flare spheres). Graphical mode needs a local display. Each smoke invocation writes a new directory under `build/` with server, cockpit, timing and replay evidence. To record a pilot session, create a fresh directory and run:

```sh
mkdir -p build/pilot
make cockpit ARGS="--server-trace build/pilot/server.jsonl --stats build/pilot/timing.json -- --trace $PWD/build/pilot/cockpit.jsonl"
python3 -m flight_lab.replay build/pilot/server.jsonl
```

Record the build from `git rev-parse HEAD`, input source, first finish time and pilot observations alongside the trace. The [evidence ledger](TEST_EVIDENCE.md) separates automated, native, hardware and human results. See the [control and device guide](INPUT_AND_ASSIST.md), [physics and protocol](SIM_CONTRACT.md), [roadmap](ROADMAP.md), [decisions](DECISIONS.md), [Sprint 0 baseline](SPRINT_00_FOUNDATION.md) and [game design](GDD.md).
