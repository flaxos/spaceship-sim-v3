# Spaceship Sim V3 working rules

Use the [documentation index](docs/README.md) to find the [README](README.md), [GDD](GDD.md) and active sprint. The GDD sets direction and the active sprint controls the diff. Separate proposed designs, accepted decisions and observed results.

- V2 source reference: `flaxos/Flaxos-Spaceshi_-Sim_0.01@de20f5e777775e86283725200f261bc6d743c078`. Keep V2 protected, including branches, history, saved evidence and original checked-out files. No tracked dependency or build folders in V3.
- The Python simulation owns state and emits snapshots. Godot, browser clients and ShipOS submit intentions; they never write ship truth. Manual, assisted, and crew intents share the same rules. ShipOS is a backup, not the main cockpit.
- Start with one vertical slice, one ship and one testable play loop. No automatic selection of a new language, wider UI stack, public listener or extra dependencies. Verify disk before clones/builds. Respect the user's scope on branch creation and publishing.
- Log proof per exact commit and scenario: automated simulation, native integration, physical device, and human play are separate rows. State explicitly when a threshold is provisional or a check wasn't run. A snapshot or dashboard is not evidence the ship moved.
- After two bounded attempts on the same symptom, preserve logs, compare against known-good behaviour, and choose repair, rethink or park with an owner. Continue unrelated work rather than tuning blindly.
- Use GPT‑6.2 Astra xhigh for the foundation and scope/contract decisions, GPT‑6.2 Sol high for bounded code and checks, and independent Astra for timing/authority/physics review. Antigravity can take a bounded cockpit or test slice with the same interface and acceptance evidence.

## One checkout, one sprint

- Use `~/games/spaceship-sim-v3` as the only normal checkout and playtest path. A Git branch in that folder is fine; do not create extra directories, clones, or worktrees for routine sprints, tests, or reviews. Ask Flax first if a second checkout is genuinely necessary.
- Run one writing agent at a time. Check status before starting and after handing off. Preserve existing edits and saves. If another agent is editing the same files, wait or hand off; do not solve the conflict by making another folder or silently stashing, resetting, or discarding work.
- Finish small changes before starting the next sprint: run focused checks, commit only the task's changes, and open and merge the PR into main when the existing authorised remote and checks permit. Return the same checkout to current main so Flax can play from the usual folder. Never force a merge past failed checks; do not claim human acceptance without a human run.
- If there is no usable authorised remote, keep the commit and give the exact PR blocker. Never make a first public upload, change visibility or access, or publish unrelated work as part of a routine PR. Keep the working game and any uncommitted files available.
- Existing review folders are temporary. Bring their tested changes back into the normal checkout serially, after active work stops. Remove nothing until the individual changes are accounted for and cleanup is approved.
