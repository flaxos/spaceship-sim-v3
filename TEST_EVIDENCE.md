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

## Sprint 1 ledger reserved

All rows **NOT RUN**. No build, commands executed, elapsed times, exit codes or traces. Proposed targets do not yet exist. Use `flight_lab_01`, seed 0, and record the exact build SHA, fixture variant, launch flags and evidence path per attempt.

| Check | Proposed entry | Required observation |
|---|---|---|
| Automated Python | `make flight-test` · scripted | Analytic cases, full tick traces, deadline and first divergence |
| Native integration | `make flight-smoke` · Python and Godot, injected input | Basis conversion, 30/120 FPS parity, link loss and correlated displayed change |
| Physical device | `make cockpit` · actual stick and throttle | Model-specific detection, calibration, idle, unplug and recovery |
| Human flight | `make cockpit` · one keyboard pilot | Timed approach, dwell, readability and pilot notes |

A keyboard route is calculated in the [contract](SIM_CONTRACT.md). No movement, latency, physical compatibility or human completion has been observed here.
