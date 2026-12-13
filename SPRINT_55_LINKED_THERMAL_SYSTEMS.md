# Sprint 55 — Linked Thermal Systems & Engineering (proposed `ADR-059`)

**Phase:** 13 (Engineering, stealth and electronic operations)

**Contract:** [Tactical Operations Master Design](TACTICAL_OPERATIONS_MASTER_DESIGN.md) §§5, 8–9 · `ADR-059` is a candidate only. Confirm at activation.

**Status:** Approved planning direction — awaiting Sprint 51 completion

---

## 1. Goal & Scope

Give Engineering one coherent picture of stored heat, cooling capacity and competing service requests. Make a temporary restriction understandable on the requesting station. Avoid changing the flight model or introducing stealth rules here.

**Entry gate.** Review [Sprint 54](SPRINT_54_ADVANCED_TACTICAL_INTERACTION.md) against the [roadmap](ROADMAP.md). Compare existing drive and sink accounting with compartment events. Establish whether the conditional `thermal_load` path contributes to the active state before extending it.

## 2. Architecture & Deliverables

### 2.1 Shared heat and resource record

Inventory propulsion, power, electronics, Tactical services, habitation and compartment events. Assign units, owner, tick and destination for each contribution. Separate heat transfer, heat exported, power draw and coolant consumption. Define numeric tolerance before measuring.

Present source contributions, total capacity, trend, cooling margin, affected services and recovery conditions. Engineering can grant, defer or decline a request. Show the delivered amount and limiting reason to the requester. Keep crew welfare visible throughout.

### 2.2 *Heat Debt* · `thermal_debt_01`

1. Record a quiet baseline. Add one scripted service demand, then a second competing request and a compartment event.
2. Review the joint trend, protect essential services and observe the consequences of deferral. Compare what Tactical sees with the Engineering record.
3. Restore from the constrained period. Follow the recovery trend and reconcile opening and closing totals.

## 3. Acceptance Matrix

| Gate | Required proof |
|---|---|
| Conservation | Account for opening heat, additions, exports and closing heat. Internal transfers cancel. Compare single and overlapping events to catch double counting. |
| Shared limits | A declined request adds no load. Partial delivery incurs only its actual cost. Acknowledging an alarm leaves the condition intact. |
| Restore | Mid-recovery reload and continuous play reach the same state and event order at 30/60/120 render FPS. |
| Human | An engineer explains the dominant contributor and a second player identifies the constraint and its release. Keep thresholds provisional. |

**Verification status.** Planned, unrun. Apply the master design §9 evidence rows separately for each exact commit, scenario and crew configuration.
