# Sprint 0 evidence ledger

Planning review only. [Pinned V2 source](https://github.com/flaxos/Flaxos-Spaceshi_-Sim_0.01/tree/de20f5e777775e86283725200f261bc6d743c078) for every V2 row is `de20f5e777775e86283725200f261bc6d743c078`. No V3 build SHA exists in this workspace. Missing exit, time or trace means no local run.

## Read-only preflight

- [V3 repository](https://github.com/flaxos/spaceship-sim-v3) reported public and empty via GitHub. Local planning folder and sibling `spaceship-sim` both returned “not a git repository” from Git. Clean checkout status is **unverified**. The pasted plan matched the local file by byte comparison before drafting. No branch, checkout, installation or listener created.
- `df -B1 .` showed 3,081,318,400 bytes available (2.87 GiB, 98% used). Local versions from version commands were Python 3.12.3, Godot 4.4.1.stable.official.49a5bc7b6 and Git 2.43.0. These are workspace observations, not a hardware inventory.
- Proposed future envelope: 256 MiB selected objects and working files, 128 MiB isolated environment, 128 MiB caches, 64 MiB logs, leave 2 GiB free (2,624 MiB required). Recheck actual free space and tree sizes before writing. Stop if estimates exceed budget, dependencies need installation or a filtered fetch would fall back to full history. Use a separate detached reference, verify HEAD and clean status before and after. Never follow the runbook’s old branch setup.
- Candidate paths already inspected include the rendezvous script, tutorial YAML, simulator, ship, runner, crew wrapper, runbook and tests in the [matrix](SALVAGE_MATRIX.md). Confirm the complete import/data allowlist against the pinned tree before any future checkout. No baseline execution approval inferred from the pasted bootstrap.

## Historical automation

[Shared ship checks run 37083455718](https://github.com/flaxos/Flaxos-Spaceshi_-Sim_0.01/actions/runs/37083455718) reported the exact SHA above. Job metadata and [workflow](https://github.com/flaxos/Flaxos-Spaceshi_-Sim_0.01/blob/de20f5e777775e86283725200f261bc6d743c078/.github/workflows/shared-ship.yml) inspected. Both jobs started 2026-10-03 00:46:28 UTC on ubuntu-latest. Suite inputs, no single scenario or seed, no human pilot or device. GitHub reports success, individual process exit codes were not retrieved.

| Status and evidence | Entry and commands in order | Elapsed and scope |
|---|---|---|
| [PASS · python](https://github.com/flaxos/Flaxos-Spaceshi_-Sim_0.01/actions/runs/37083455718/job/111088743409) | Python 3.12, repository root. `python -m pip install -r requirements.txt pytest`, `python -m pytest tests/ -q` | 208 s. Historical suite only. |
| [PASS · svelte](https://github.com/flaxos/Flaxos-Spaceshi_-Sim_0.01/actions/runs/37083455718/job/111088743598) | Node 24, in `gui-svelte` unless marked root. `npm ci`, root `node node_modules/playwright/cli.js install --with-deps chromium`, `npm test`, root `node --test tools/tests/gui_crew_smoke.test.js`, `npm run check`, `npm run build` | 48 s. Includes tests of the smoke runner. No live two-seat result inferred. |

## Local V2 probes

All three are **NOT RUN** under planning-only scope. No seed override specified, no exit code, elapsed time, result metrics or evidence files. Commands below are prospective. Keep any future logs private and use a fresh evidence directory per run.

| Scenario and participant | Entry and intended command | Evidence needed |
|---|---|---|
| Tutorial intercept · automated Python, no device | Isolated Python with existing dependencies. `timeout -k 5s 120s python tools/test_rendezvous.py --max-ticks 15000`. Default balanced, player at rest at origin, target_station stationary at (400000,150000,0) m, dt 0.1 s, scale 1, 20 sensor warmup ticks. | Capture stdout/stderr, wall time, exit, phase, tick, range and relative speed. Require reported success below 50 m and 1 m/s together. Timeout is inconclusive for arrival. Despite the station name this scenario has no latch proof. |
| 07_docking_test · scripted Helm and Engineering in two Chromium contexts | Requires existing Playwright, Chromium, Svelte and Python environment. Verify loopback 8765, 8081 and 3100 free first. Ports and dependencies unchecked. Scale 1, reactor 30%, thrust zero. `node tools/gui_smoke_check.js --crew --start-stack --python <isolated-python> --evidence-dir <new-directory>` | Save correlated JSON, native replies and UI polls. Check contention, scope, observer reconnect, explicit rejoin, actual 20% then 0%, owned stack cleanup. |
| 07_docking_test · two humans, separate browser sessions | No participants arranged. Follow [two-person runbook](https://github.com/flaxos/Flaxos-Spaceshi_-Sim_0.01/blob/de20f5e777775e86283725200f261bc6d743c078/docs/SHARED_SHIP_PLAYTEST.md) using isolated Python `tools/start_gui_stack.py --rcon-password <private-local-value>` on free loopback ports. | Record devices, both roles, approach, latch state, actual thrust and fuel samples before and after docking. Keep credentials out of logs. |

## Sprint 1 evidence ledger

All Sprint 1 rows below ran against `HEAD` `9ecc29f48955a7c2959ca3673de02b5752ba5aca` (`9ecc29f`) with a **dirty working tree** (`GDD.md`, `INPUT_AND_ASSIST.md`, `README.md`, `SIM_CONTRACT.md`, `SPRINT_01_MANUAL_FLIGHT.md`, `TEST_EVIDENCE.md` modified; `Makefile`, `flight_lab/launch.py`, `cockpit/*`, `tools/*` untracked) on `flax-lab` (`Python 3.12.3`, `Godot 4.4.1.stable.official.49a5bc7b6`, `flight_lab_01`, `seed 0`). Provisional finish gates (`25 m`, `< 0.5 m/s`, `180` ticks dwell) await human playtesting.

| Check and input source | Command and status | Outcome, timing and evidence path |
|---|---|---|
| Automated Python · scripted `unittest` | `make flight-test` · **PASS** | `24` tests in `0.26 s`: analytic drive/cap/cut/coast, yaw coast, partial reserves, benchmark route (finish tick `10952`, range `3.15e-10 m`, speed `1.7e-14 m/s`), authority/expiry/backlog, wire framing/flood/stall, replay rejection. |
| Native integration (headless) · injected keyboard (`KeyScript`) | `make flight-smoke` · **PASS** | `reference.log` (`test_cockpit.gd`), `controls` (`249` replayed ticks at `ceiling=0.3`: RCS/rotation signs, `60%` wanted / `30%` delivered `300 N`, `Space` cut `T167->T168` zero thrust & unchanged reserves, focus loss cut `T180->T181`, disconnect/rejoin, `Backspace` release), `playback-30`/`120` parity + observer reconnect (`249` ticks matched headless vs `30` FPS [`82` displays] vs `120` FPS [`83` displays]), `latency` (`100` transitions, `p95 17.99 ms`, `max 50.74 ms`), `link-loss` (`71` ticks, backlog revocation tick `30`, `STALE` visible), `restart` (`F5`, `71` + `68` ticks, fresh epoch `20593f87` -> `bfa57a93`, reset to `0.0 m/s`, fresh observer session). Evidence: `build/flight-20261207-232326-255405/summary.json`. |
| Native integration (graphical) · injected keyboard on `DISPLAY=:0.0` (RTX 3060) | `make flight-smoke ARGS="--approach --graphical"` · **FAIL** (blocked on `approach`; non-approach checks passed) | Passed in same run: `reference.log`, `controls` (`381` ticks + [helm.png](build/flight-20261207-232408-567753/controls/helm.png)), `playback-30`/`120` (`381` ticks, `131`/`135` displays), `latency` (`100` transitions, `p95 18.46 ms`, `max 51.06 ms`), `link-loss` (`131` ticks, backlog revocation tick `34`), `restart` (`71` + `68` ticks, `085670c0` -> `4314b109`). `approach` **FAILED** at tick `11603` (`range 2510.54 m`, `speed 6.88 m/s`): X11 `DISPLAY=:0.0` repeatedly lost window focus starting at `38.54 s` (`T2314`), triggering the required `"Window focus lost"` safety cutoff (`armed=False`, `delivered_n=0`). Evidence: `build/flight-20261207-232408-567753/`. |
| Timed approach targeted retry (headless) · injected keyboard (`KeyScript`) | `make flight-smoke ARGS="--approach-only"` · **PASS** (after earlier `23:28` host-stall failure) | `18,256` replayed ticks, `step_p99 0.307 ms`, `max_debt 7.65 ms`, `backlog_ticks 0`; finished at tick `10980` (`range 4.60 m`, `speed 0.26 m/s`). Evidence: `build/flight-20261208-075009-429719/summary.json`. Earlier blocked run `build/flight-20261207-232844-881522/` (`11474` ticks, `143–375 ms` host stalls when `/` hit `600 MiB` free) retained for diagnostics. |
| Physical HOTAS · actual stick and throttle | `make cockpit ARGS="-- --device-profile <path>"` · **NOT RUN / PENDING** | No physical stick or throttle tested on `flax-lab`. Software `Pilot.calibrate` and device-loss fallback are covered in `test_cockpit.gd` only. |
| Human keyboard UAT · one human pilot | `make cockpit` · **NOT RUN / PENDING** | Automated injected key scripts do not substitute for human flight feel, readability and provisional threshold sign-off. |

## Sprint 2 evidence ledger (`flight_lab_02`)

| Check and input source | Command and status | Outcome, timing and evidence path |
|---|---|---|
| Automated Python (S1+S2) · scripted `unittest` | `make flight-test` · **PASS** | `33` tests in `0.98 s`: `flight_lab_01` invariants + dynamic mass/propellant conservation, thermal derate/trip/cooldown/reset, power bus limits, `GOTO_TARGET` full arrival, `KILL_VELOCITY`, manual takeover, same-tick cut priority, fault emissions (`insufficient_fuel`, `target_lost`), `v=2` strict wire checks, ShipOS parser & CLI authority parity + replay. |
| Native integration (S1+S2, headless) · injected keyboard & ShipOS (`KeyScript`, `ShipOSClient`) | `make flight-smoke` · **PASS** | Sprint 1 regressions (`251` ticks parity, latency `p95 22.79 ms`, link-loss, F5 restart) + Sprint 2 (`72` ticks on `flight_lab_02`: `G` `GOTO_TARGET` burn depleting mass to `999.88 kg`, `A` manual takeover, ShipOS `power 50` & `hold`, `Space` cut, `killvel`, 30/120 FPS + headless parity `72` ticks with observer reconnect, standalone `ShipOSClient` `153` replayed ticks). Evidence: `build/flight-20261208-080418-421342/summary.json`. |
| Human keyboard UAT (`flight_lab_02`) | `make cockpit ARGS="--scenario flight_lab_02"` · **NOT RUN / PENDING** | Requires human pilot sign-off on assist readability, manual takeover feel, thermal/power warning legibility, and ShipOS drawer usability. |

## Sprint 3 evidence ledger (`last_berth_01`)

| Check and input source | Command and status | Outcome, timing and evidence path |
|---|---|---|
| Automated Python (S1–S3) · scripted `unittest` | `make flight-test` · **PASS** | `38` tests in `2.66 s`: adds `test_stations` (token auth, crew contention, cross-seat `wrong_seat`, Engineering cap affecting Helm `available`, disconnect seat release, `handoff_offer`/`handoff_accept` cut), `test_docking` (corridor capture, `HARD_LATCH` zero thrust & frozen fuel across 60 ticks, `collar_impact`, `undock`), and `test_last_berth` (both crew `DOCKED` with `COOL_PURGE` + `DOCK_ALIGN` + `dock_latch` and solo `ABORTED_SAFE`). |
| Native two-client crew smoke (headless) · two real Godot processes (`helm` + `engineering`) | `make crew-smoke` · **PASS** | `131` replayed ticks on `last_berth_01` with `--crew --join-token`: verified token auth, `occupied` & `wrong_seat` denials, Engineering setting `COOL_PURGE` & `reactor_cap 0.4` limiting Helm burn, Engineering disconnect -> observer reconnect -> reclaim -> restore `1.0`, `25` shared displayed revisions bit-for-bit identical between Helm and Engineering, and `30/120 FPS` + headless replay parity (`131` ticks). Evidence: `build/crew-20261208-080808-899416/summary.json`. |
| Human solo UAT (`last_berth_01`) | `make cockpit ARGS="--scenario last_berth_01"` · **NOT RUN / PENDING** | Requires solo human playthrough using `F3`/`F6` Engineering panel or ShipOS to complete dock or safe abort. |
| Human two-player UAT (`last_berth_01`, two devices) | Server `--scenario last_berth_01 --crew --bind <ip> --join-token <token>` + `helm` & `engineering` stations · **NOT RUN / PENDING** | Requires two humans on two devices confirming role handoff, state agreement, and post-flight debrief of what each changed. |

## Sprint 4 evidence ledger (`tutorial_01`, HUD-out & calibration polish)

| Check and input source | Command and status | Outcome, timing and evidence path |
|---|---|---|
| Automated Python & Godot native checks (S1–S4) · scripted `unittest` & `test_cockpit.gd` | `make flight-test` + `test_cockpit.gd` · **PASS** | `39` Python tests (`2.79 s`, adds `test_polish_s4` `tutorial_01` full completion + HUD-out ShipOS recovery) plus `test_cockpit.gd` HOTAS missing-device fallback, curve/deadzone tuning persistence, and keyboard neutral recovery check. |
| Native integration (S1+S2+S4, headless) · injected keyboard & ShipOS (`KeyScript`) | `make flight-smoke` · **PASS** | S1 (`247` ticks parity, latency `p95 17.91 ms`, link-loss, F5 restart) + S2 (`67` ticks + 30/120 FPS parity + ShipOS CLI `336` ticks) + S4 (`67` ticks on `tutorial_01`: `V` declutter cycles, `breaker hud trip` blackout `T33`, ShipOS `status` `T36` & `cut` `T37` while HUD offline, `breaker hud reset` `T40`, `replay --summary` timeline verified). Evidence: `build/flight-20261208-081241-962874/summary.json`. |
| Physical HOTAS hot-unplug/replug under load | `make cockpit ARGS="-- --device-profile <path>"` · **NOT RUN / PENDING** | Requires actual USB stick & throttle hardware on `flax-lab`. |
| Uncoached 5-min onboarding & 10–15 min mission UAT | `make cockpit ARGS="--scenario tutorial_01"` & `last_berth_01` · **NOT RUN / PENDING** | Requires uncoached human cold-start flight and human *Last Berth* session with `saw / felt / blocked` triage. |

### Historical pre-handoff traces (reference only)

- `build/approach-dev/summary.json` recorded an earlier dirty `a65e43c` graphical `--approach-only` run (`18,442` ticks, `finish_tick 11086`, `range 2.04 m`, `speed 0.0167 m/s`, `step_p99 0.177 ms`, `max_debt 10.25 ms`, `backlog_ticks 0`) prior to `9ecc29f`. Retained as diagnostic baseline only; not claimed for `9ecc29f`.
- `build/native-dev/` holds partial pre-`9ecc29f` traces (`controls`, `latency`, `link-loss`, `restart`) predating `test_cockpit.gd` and `tools/check_playback.py`.
