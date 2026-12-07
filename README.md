# Spaceship Sim V3

A hard-sci-fi 3D spaceship sim: fly by hand, delegate routine work to the ship computer, or crew the same ship with friends. The authoritative Python simulation lives behind a thin Godot cockpit with in-universe panels. ShipOS is the backup interface.

This folder is a planning workspace. The [V3 repository](https://github.com/flaxos/spaceship-sim-v3) was empty at planning review. This folder contains no engine or client.

1. [GDD and long-horizon roadmap](GDD.md) — what we're building and what V2 taught us.
2. [Sprint 0: Foundation and evidence](SPRINT_00_FOUNDATION.md) — V2 baseline, salvage, decisions and contracts.
3. [Sprint 1: First manual flight](SPRINT_01_MANUAL_FLIGHT.md) — thin Godot cockpit and Python flight lab, with separate physical HOTAS verification.
4. [Implementation guardrails](AGENTS.md) — handoff rules and model guidance.

Sprint 0 review materials include the [salvage matrix](SALVAGE_MATRIX.md), [simulation contract](SIM_CONTRACT.md), [pilot controls](INPUT_AND_ASSIST.md) and [evidence ledger](TEST_EVIDENCE.md). The [decision log](GDD.md#sprint-0-decision-log--planning-review) separates proposals from observations.

Start with Sprint 0. Review its output before starting the Sprint 1 implementation. Later milestones remain on the roadmap; they do not belong in either first sprint.
