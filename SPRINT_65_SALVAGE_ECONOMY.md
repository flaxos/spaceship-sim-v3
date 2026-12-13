# Sprint 65 — Salvage Rights, Recovery Jobs & Economy (proposed `ADR-069`)

**Phase:** 15 (Grappling, salvage and acceptance)

**Contract:** [Tactical Operations Master Design](TACTICAL_OPERATIONS_MASTER_DESIGN.md) §§7, 8–9 · `ADR-069` is a candidate only. Confirm at activation.

**Status:** Approved planning direction — awaiting Sprint 51 completion

---

## 1. Goal & Scope

Turn a wreck into a full recovery job with survivors, uncertain ownership, transport costs and a final settlement. Reward lawful delivery while preserving the option to walk away.

**Entry gate.** Review [Sprint 64](SPRINT_64_INDUSTRIAL_GRAPPLING.md) against the [roadmap](ROADMAP.md). Require repeatable physical recovery, release and berth receipt. Reuse Drydock inventory identity and faction permissions.

## 2. Architecture & Deliverables

### 2.1 Claims, custody and settlement

Ops records condition, survivors and claimant evidence. Command prioritises rescue, then verifies title and the right to move property. Present disputed, permitted, expired and abandoned jobs. Engineering compares a tow with a salvage pod or cargo transfer under real capacity limits.

Show the estimated and settled values separately. Itemise condition adjustment, accepted share, fees, liabilities, credits and reputation. Tie one receipt to each delivered item and job. Apply licence rules even when the crew owns the recovered part.

### 2.2 *Finders Keepers* · `finders_keepers_01`

1. Survey a wreck with a competing claim. Rescue the survivors independently of the property dispute.
2. Obtain permission, await adjudication or decline. In the authorised branch choose a feasible recovery method and deliver at the named berth.
3. Compare a full receipt with a partial delivery and a rejected destination. Restore before settlement and request the receipt again.

## 3. Acceptance Matrix

| Gate | Required proof |
|---|---|
| Rights | A competing or expired claim prevents unauthorised settlement. The crew can still complete the rescue and receive its separate outcome. |
| Custody | One object cannot exist simultaneously at the wreck, in a pod and in inventory. A rejected handoff leaves an identified custodian. |
| Economy | Reconcile gross and net amounts, fees, remaining work and reputation. Duplicate claims, reconnect and replay cannot pay twice. |
| Persistence | A recovered restricted part retains provenance and access conditions. A human can explain the difference between the estimate and final payment. |

**Verification status.** Planned, unrun. Apply the master design §9 evidence rows separately for each exact commit, scenario and crew configuration.
