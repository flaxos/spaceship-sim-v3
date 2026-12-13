# Sprint 56 — Stealth Contracts & Signature History (proposed `ADR-060`)

**Phase:** 13 (Engineering, stealth and electronic operations)

**Contract:** [Tactical Operations Master Design](TACTICAL_OPERATIONS_MASTER_DESIGN.md) §§5, 8–9 · `ADR-060` is a candidate only. Confirm at activation.

**Status:** Approved planning direction — awaiting Sprint 51 completion

---

## 1. Goal & Scope

Make stealth a legible civilian inspection contract. Give the crew its own emissions history and a reason to discuss an exception. Keep outcomes tied to authored game events.

**Entry gate.** Review [Sprint 55](SPRINT_55_LINKED_THERMAL_SYSTEMS.md) against the [roadmap](ROADMAP.md). Require one reliable thermal history and shared resource record. Check the existing Sprint 19 `sensor_ping` label and cost.

## 2. Architecture & Deliverables

### 2.1 Signature events and inspection record

Engineering presents a time-aligned heat trend and labelled ship events. Ops owns the agreement and the inspector’s report. Command accepts or declines an exception. A visible signature spike can be inspected by tick, source, recorded cost and contract status.

Use LIDAR as the existing display name and LADAR as a searchable alias in help. Both refer to one game event. Limit the review to the vessel’s own history and the authored contract response.

### 2.2 *Quiet Passage* · `quiet_passage_01`

1. Read the passage terms at departure and identify which station can explain the ship history.
2. Review an instructor-supplied signature event. Compare its label and timestamp on the Engineering chart and Ops timeline.
3. Complete separate compliant, authorised-exception and breach branches. Review the inspector’s decision and any fee.

## 3. Acceptance Matrix

| Gate | Required proof |
|---|---|
| History | A single `sensor_ping` produces one labelled event and cost across both views. Alias lookup never repeats the event. |
| Contract | A declared exception carries its decision maker and reason. An unresolved request at expiry yields an explicit verdict. |
| Continuity | Reconnect during inspection and compare the restored timeline, heat record and fee with replay. No private third-party state appears. |
| Human | A player explains the marked spike, contract consequence and distinction between heat and event history using the inspector. |

**Verification status.** Planned, unrun. Apply the master design §9 evidence rows separately for each exact commit, scenario and crew configuration.
