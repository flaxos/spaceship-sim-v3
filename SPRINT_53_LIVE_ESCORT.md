# Sprint 53 — Live Escort & Crew Consequences (proposed `ADR-057`)

**Phase:** 12 (Tactical station and qualification)

**Contract:** [Tactical Operations Master Design](TACTICAL_OPERATIONS_MASTER_DESIGN.md) §§4, 8–9 · `ADR-057` is a candidate only. Confirm at activation.

**Status:** Approved planning direction — awaiting Sprint 51 completion

---

## 1. Goal & Scope

Prove that the new station earns its place in a live civilian escort. Preserve the qualification hull and PDC system. Budget 10–15 minutes provisionally. This is the second playable gate before more technology enters the loop.

**Entry gate.** Review [Sprint 52](SPRINT_52_TACTICAL_STATION_AND_QUALIFICATION.md) against the [roadmap](ROADMAP.md). Require a complete Mission 0B, including a refused request and a clean rejoin. Carry no range-only privileges or practice costs into the contract.

## 2. Architecture & Deliverables

### 2.1 Civilian contract and outcome record

Give the civilian an identity, crew roster, destination, relief option and independent movement. Track the escort’s service availability and crew welfare separately. Preserve the same incident seed for a solo watch and a two-person split. Let Command or its configured delegate accept withdrawal.

Show objective changes, alerts and the reason a duty is waiting. The report must distinguish the civilian’s arrival, crew condition, contract status, resource changes and any remaining obligation.

### 2.2 *The Long Way Home* · `tactical_escort_01`

1. Depart with the escort agreement visible. Compare the civilian identifier across both stations during an ambiguous report.
2. Let a simulated encounter change service availability or civilian status. The crew can keep the agreement, request relief or withdraw.
3. Resolve the consequences, then play the recovery leg. Compare the actual destination and roster with the contract.

## 3. Acceptance Matrix

| Gate | Required proof |
|---|---|
| Five acts | Replay departure, uncertainty, encounter, consequences and recovery. Each transition follows a recorded event and can resume after a checkpoint. |
| Outcomes | Isolate success, partial relief, declared withdrawal and failure. Confirm precedence for civilian loss, an unmet term and timeout. Exclude kill totals from grading. |
| Crew | Run solo with deterministic support and Godot Helm + paired Web Tactical. Compare the same input record on replay. Both players can explain the final obligation. |
| Decision | Hold the next expansion if either player cannot tell what changed, who acted or why the escort ended. |

**Verification status.** Planned, unrun. Apply the master design §9 evidence rows separately for each exact commit, scenario and crew configuration.
