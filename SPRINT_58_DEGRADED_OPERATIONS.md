# Sprint 58 — Degraded Operations & Recovery (proposed `ADR-062`)

**Phase:** 13 (Engineering, stealth and electronic operations)

**Contract:** [Tactical Operations Master Design](TACTICAL_OPERATIONS_MASTER_DESIGN.md) §§5, 8–9 · `ADR-062` is a candidate only. Confirm at activation.

**Status:** Approved planning direction — awaiting Sprint 51 completion

---

## 1. Goal & Scope

Keep a short-handed ship understandable under degraded conditions. Let the crew distinguish a physical service constraint, an outdated instrument and an unavailable watch officer.

**Entry gate.** Review [Sprint 57](SPRINT_57_EW_ECW_AND_COUNTERMEASURES.md) against the [roadmap](ROADMAP.md). Require repeatable thermal recovery and electronic incident expiry. Preserve the Sprint 50 windowless bridge fallback.

## 2. Architecture & Deliverables

### 2.1 Degraded station and relief workflow

Expose last confirmed revision, age, stale reason and an independent service summary. Preserve historical values as labelled history and disable requests that need a fresh view. Separate alarm acknowledgement, service availability and refreshed presentation.

Engineering prioritises essential services. Command records relief or abandonment. A deterministic watch officer may cover a vacant role under the scenario policy and must yield on a human claim. Reconcile pending work when ownership changes.

### 2.2 *Running on Reserve* · `reserve_watch_01`

1. Start aboard a windowless ship with a service restriction and a delayed station feed. Compare the remaining display with the crew summary.
2. Let a watch officer cover a vacancy. Rejoin during recovery, accept a human claim and inspect outstanding work.
3. Resolve a constrained return, a partial relief or a declared abandonment. Review crew condition and which services recovered.

## 3. Acceptance Matrix

| Gate | Required proof |
|---|---|
| Fault isolation | Exercise a stale display with healthy service and fresh data with degraded service. Each case has different text and permitted actions. |
| Handoff | No previous owner or watch officer retains a pending input after takeover. Committed costs survive. |
| Recovery | Acknowledge before recovery, restore mid-event and reconnect after recovery. Compare actual service, view freshness and crew readiness separately. |
| Phase exit | Review the incident with two players. Both can explain remaining limitations, outcome and ownership before fitting work begins. |

**Verification status.** Planned, unrun. Apply the master design §9 evidence rows separately for each exact commit, scenario and crew configuration.
