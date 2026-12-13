# Sprint 54 — Advanced Tactical Interaction & Handoff (proposed `ADR-058`)

**Phase:** 12 (Tactical station and qualification)

**Contract:** [Tactical Operations Master Design](TACTICAL_OPERATIONS_MASTER_DESIGN.md) §§4, 8–9 · `ADR-058` is a candidate only. Confirm at activation.

**Status:** Approved planning direction — awaiting Sprint 51 completion

---

## 1. Goal & Scope

Offer optional hands-on arcade interaction without increasing the authority, equipment or rewards available to a player. Keep the officer path fully playable.

**Entry gate.** Review [Sprint 53](SPRINT_53_LIVE_ESCORT.md) against the [roadmap](ROADMAP.md). Require the civilian escort debrief and a demonstrated two-person handoff. Reuse the qualification drill for controlled comparisons.

## 2. Architecture & Deliverables

### 2.1 Watch transfer and replay

Present a focused interaction view for keyboard/mouse, controller and touch. Preserve the vessel, selected record and current restrictions when moving between views. Display the active operator and pending transfer before accepting input.

Add time-stamped crew requests, replies and annotations linked to existing shared pins. A Replay Studio bookmark opens the original incident with the permitted view and a clear distinction between a request, its reply and its result.

### 2.2 *Taking the Watch* · `tactical_watch_01`

1. Begin with a watch officer on duty. Inspect an annotated event, take the post and complete a short practice interaction.
2. Switch presentation while a crew request is pending. Acknowledge it, hand back the watch and repeat with an interruption during transfer.
3. Review both transfers and the final cost in Replay Studio. Repeat entirely in officer mode.

## 3. Acceptance Matrix

| Gate | Required proof |
|---|---|
| Parity | Equivalent accepted intentions give the same results and cost across views. The delegated route reaches the same ending. |
| Relief | A release, simultaneous claim or disconnected controller cannot cause overlapping owners or a repeated action. Show the terminal transfer reason. |
| Review | Open a bookmark after reconnect and replay. Originator, pin visibility and tick agree. Viewing the record causes no new event. |
| Access | Complete with keyboard only and through a paired touch view. Check focus return, captions and non-colour role cues. |

**Verification status.** Planned, unrun. Apply the master design §9 evidence rows separately for each exact commit, scenario and crew configuration.
