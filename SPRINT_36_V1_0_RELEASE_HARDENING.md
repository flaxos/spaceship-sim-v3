# Sprint 36 · Release Candidate `v1.0.0` Hardening, Profiling, Packaging & Astra Audit (`ADR-040`)

Status: **APPROVED V1.0 PLAN — NOT YET IMPLEMENTED (`ADR-040`; executes performance profiling, 24-hour multi-crew soak determinism, standalone Linux/Windows client+dedicated-server packaging, and independent GPT-6.2 Astra release audit for `v1.0.0`).**

## 1. Outcome & Scope
Ship a crisp, deterministic, stable **Version 1.0.0** release cleanly separating production runtime from development harnesses:

- **Performance & Soak Profiling (`tools/soak_benchmark.py`):**
  1. Sustain `>= 120 FPS` (`<= 8.3 ms` frame time) on RTX 3060 (`Vulkan Forward+`, `1080p`) during dense 6-ship + asteroid-ring + PDC/torpedo battles, and keep Python server tick overhead `<= 8 ms` (`p99`) with full multi-crew telemetry enabled.
  2. Pass a continuous 24-hour equivalent accelerated determinism/memory soak with zero Wire `v=3` backpressure stalls, memory leaks, or orphaned child servers.
- **Standalone Release Builds & Independent Astra Sign-Off:**
  1. Build clean standalone desktop distributions (Linux & Windows bundles with embedded server + GUI launcher + headless `--dedicated-server` mode, keeping `build/`, `.godot/`, and `.venv/` excluded from Git).
  2. Complete independent **GPT-6.2 Astra xhigh** audit spanning physics conservation, multi-ship FOW anti-cheat isolation, Wire `v=3` safety, campaign/save sanitization, and authority boundaries (`ADR-022`..`ADR-040`).
  3. Finalize `v1.0.0` verification ledger in `TEST_EVIDENCE.md` and tag `v1.0.0`.

## 2. Acceptance Matrix
| Gate | Required Proof |
|---|---|
| Zero-failure soak, benchmark & full automated suites | `make flight-test`, `test_cockpit.gd`, all native smokes, RTX 3060 `120 FPS` benchmark, and accelerated soak pass on clean RC commit. |
| Independent Astra audit & clean-room launch test | Standalone Linux/Windows launch + clean-room LAN dedicated server test pass; Astra sign-off and `v1.0.0` tag recorded in `TEST_EVIDENCE.md`. |
